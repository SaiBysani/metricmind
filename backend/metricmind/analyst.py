"""Side-by-side AI Analyst comparison orchestrator with replay and ground-truth verification."""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from metricmind.business_rules import (
    METRIC_DEFINITIONS,
    METRIC_SOURCES,
    build_comparison_insight,
    check_sql_rules,
    detect_metric,
)
from metricmind.config import get_settings
from metricmind.database import get_physical_schema_prompt
from metricmind.formatting import detect_unit, format_difference, format_value
from metricmind.knowledge import compute_knowledge_version, load_all_knowledge
from metricmind.llm import LLMNotConfiguredError, generate_sql_structured
from metricmind.outcomes import _values_match, classify_arm  # noqa: F401
from metricmind.prompts import build_user_prompt
from metricmind.query_normalizer import normalize_query
from metricmind.retrieval import retrieve_for_analyst
from metricmind.retrieval_queries import plan_retrieval_queries
from metricmind.schemas import AnalystArmResult, CompareResponse, RetrievalHit
from metricmind.sql_executor import execute_validated_sql
from metricmind.temporal_context import (
    build_temporal_context_prompt,
    get_temporal_coverage,
    validate_reporting_period,
)


def active_customers_version() -> int:
    try:
        import yaml
        path = get_settings().knowledge_dir / "metrics" / "active_customers.yml"
        return int((yaml.safe_load(path.read_text()) or {}).get("version", 1))
    except Exception:
        return 1


def _format_arm_answer(arm_exec: Any, unit: str) -> str | None:
    if arm_exec is None or not arm_exec.success:
        return None
    if arm_exec.row_count == 0:
        return "No rows returned"
    if len(arm_exec.columns) == 1 and arm_exec.row_count == 1:
        return format_value(arm_exec.primary_value, unit)
    return arm_exec.formatted_answer


def _run_single_arm(
    arm: str,
    label: str,
    question: str,
    physical_schema: str,
    retrieved_hits: list[RetrievalHit],
    retrieval_latency_ms: float,
    retrieval_method: str | None,
    ground_truth_val: Any = None,
    ground_truth_available: bool = False,
    reporting_period: str | None = None,
    temporal_context: str | None = None,
    temporal_validation: dict[str, Any] | None = None,
    metric: dict[str, Any] | None = None,
    retrieval_error: str | None = None,
) -> AnalystArmResult:
    t_total = time.perf_counter()

    # Deterministic rejection when the requested reporting period is outside DuckDB coverage.
    if temporal_validation and temporal_validation.get("requested_period_supported") is False:
        req_p = temporal_validation.get("requested_period") or "the requested period"
        ds_start = temporal_validation.get("dataset_start")
        ds_end = temporal_validation.get("dataset_end")
        cq = (
            f"The requested reporting period ({req_p}) is outside the available dataset "
            f"coverage ({ds_start} through {ds_end}). Please specify a reporting period within that range."
        )
        return AnalystArmResult(
            arm=arm,  # type: ignore[arg-type]
            label=label,
            llm_available=True,
            sql="",
            explanation=temporal_validation.get("reason") or cq,
            assumptions=[
                f"Deterministic reporting-period validation checked {req_p} against warehouse coverage ({ds_start}..{ds_end})."
            ],
            referenced_tables=[],
            cited_document_ids=[],
            validated_citations=[],
            needs_clarification=True,
            clarification_question=cq,
            safety_passed=False,
            retrieval_method=retrieval_method,
            retrieval_latency_ms=retrieval_latency_ms,
            generation_latency_ms=0.0,
            total_latency_ms=round(retrieval_latency_ms, 2),
            input_tokens=0,
            output_tokens=0,
            retrieved_documents=retrieved_hits,
            verified_sql_count=sum(1 for h in retrieved_hits if h.document_type == "verified_sql"),
            ground_truth_match=None,
            ground_truth_value=ground_truth_val,
        )

    prompt = build_user_prompt(
        question=question,
        physical_schema=physical_schema,
        retrieved_hits=retrieved_hits if retrieved_hits else None,
        temporal_context=temporal_context,
        reporting_period=reporting_period,
    )

    try:
        llm_res = generate_sql_structured(prompt)
    except LLMNotConfiguredError as exc:
        return AnalystArmResult(
            arm=arm,  # type: ignore[arg-type]
            label=label,
            llm_available=False,
            retrieval_method=retrieval_method,
            retrieval_latency_ms=retrieval_latency_ms,
            retrieved_documents=retrieved_hits,
            verified_sql_count=sum(1 for h in retrieved_hits if h.document_type == "verified_sql"),
            total_latency_ms=round(retrieval_latency_ms, 2),
            error=str(exc),
        )
    except Exception as exc:
        return AnalystArmResult(
            arm=arm,  # type: ignore[arg-type]
            label=label,
            llm_available=True,
            retrieval_method=retrieval_method,
            retrieval_latency_ms=retrieval_latency_ms,
            retrieved_documents=retrieved_hits,
            verified_sql_count=sum(1 for h in retrieved_hits if h.document_type == "verified_sql"),
            total_latency_ms=round((time.perf_counter() - t_total) * 1000.0 + retrieval_latency_ms, 2),
            error=f"LLM generation error: {exc}",
        )

    out = llm_res.output
    retrieved_ids = {h.document_id for h in retrieved_hits}
    validated_citations = [cid for cid in out.cited_document_ids if cid in retrieved_ids]

    safety_passed = False
    safety_error = None
    exec_result = None

    if not out.needs_clarification and out.sql:
        safety_passed, safety_error, exec_result = execute_validated_sql(out.sql)

    total_ms = round((time.perf_counter() - t_total) * 1000.0 + retrieval_latency_ms, 2)
    return AnalystArmResult(
        arm=arm,  # type: ignore[arg-type]
        label=label,
        llm_available=True,
        sql=out.sql,
        explanation=out.explanation,
        assumptions=out.assumptions,
        referenced_tables=out.referenced_tables,
        cited_document_ids=out.cited_document_ids,
        validated_citations=validated_citations,
        needs_clarification=out.needs_clarification,
        clarification_question=out.clarification_question,
        safety_passed=safety_passed,
        safety_error=safety_error,
        execution=exec_result,
        retrieval_method=retrieval_method,
        retrieval_latency_ms=retrieval_latency_ms,
        generation_latency_ms=llm_res.latency_ms,
        total_latency_ms=total_ms,
        input_tokens=llm_res.input_tokens,
        output_tokens=llm_res.output_tokens,
        retrieved_documents=retrieved_hits,
        verified_sql_count=sum(1 for h in retrieved_hits if h.document_type == "verified_sql"),
        ground_truth_match=None,
        ground_truth_value=ground_truth_val,
    )


def annotate_arm(
    arm: AnalystArmResult,
    ground_truth_available: bool,
    ground_truth_val: Any,
    metric: dict[str, Any] | None,
    unit_hint: str | None = None,
) -> AnalystArmResult:
    ex = arm.execution
    cols = list(ex.columns) if ex else []
    unit = unit_hint or detect_unit(cols, metric["metric_id"] if metric else None)
    if metric is None and unit == "number" and ex and isinstance(ex.primary_value, int):
        unit = "count"
    arm.value_unit = unit
    arm.formatted_answer = _format_arm_answer(ex, unit)

    data = arm.model_dump()
    outcome = classify_arm(data, ground_truth_available, ground_truth_val, unit=unit, metric=metric)
    arm.outcome = outcome
    arm.ground_truth_match = outcome.get("answer_correct")

    retrieved_ids = {h.document_id for h in arm.retrieved_documents}
    by_id = {h.document_id: h for h in arm.retrieved_documents}
    arm.cited_documents = [
        {"document_id": cid, "title": by_id[cid].title, "document_type": by_id[cid].document_type, "source_file": by_id[cid].source_file}
        for cid in arm.cited_document_ids if cid in retrieved_ids
    ]
    arm.invalid_cited_document_ids = [cid for cid in arm.cited_document_ids if cid not in retrieved_ids]
    arm.validated_citations = [c["document_id"] for c in arm.cited_documents]
    if arm.needs_clarification or not (arm.sql or "").strip():
        arm.business_rules = {
            "metric_id": metric["metric_id"] if metric else None,
            "version": metric["version"] if metric else None,
            "rules": [],
            "note": "No SQL was generated." if arm.llm_available else "LLM not configured.",
        }
    else:
        arm.business_rules = check_sql_rules(arm.sql, metric)
    return arm


def _unit_for_question(std: AnalystArmResult, mm: AnalystArmResult, metric: dict[str, Any] | None) -> str:
    cols: list[str] = []
    for a in (mm, std):
        if a.execution and a.execution.columns:
            cols += list(a.execution.columns)
    unit = detect_unit(cols, metric["metric_id"] if metric else None)
    if unit == "number":
        vals = [a.execution.primary_value for a in (mm, std) if a.execution and a.execution.success]
        if vals and all(isinstance(v, int) for v in vals):
            unit = "count"
    return unit


def build_why_answers_differ(
    question: str,
    std: AnalystArmResult,
    mm: AnalystArmResult,
    gt_available: bool,
    gt_val: Any,
    metric: dict[str, Any] | None,
) -> dict[str, Any]:
    unit = _unit_for_question(std, mm, metric)
    std_ok = bool(std.execution and std.execution.success and not std.needs_clarification)
    mm_ok = bool(mm.execution and mm.execution.success and not mm.needs_clarification)
    gt_formatted = format_value(gt_val, unit) if gt_available and gt_val is not None else ("NULL" if gt_available else None)

    insight = build_comparison_insight(
        std.outcome,
        mm.outcome,
        gt_available,
        std_formatted=std.formatted_answer if std_ok else None,
        mm_formatted=mm.formatted_answer if mm_ok else None,
        gt_formatted=gt_formatted,
        std_tables=std.referenced_tables,
        mm_tables=mm.referenced_tables,
        mm_citations=mm.validated_citations,
    )

    diff = None
    if std_ok and mm_ok:
        diff = format_difference(std.execution.primary_value, mm.execution.primary_value, unit)
        diff["reference"] = "relative to the MetricMind answer"

    std_rules = {r["rule_id"]: r for r in (std.business_rules or {}).get("rules", [])}
    mm_rules = {r["rule_id"]: r for r in (mm.business_rules or {}).get("rules", [])}
    order: list[str] = []
    for rid in list(std_rules) + list(mm_rules):
        if rid not in order:
            order.append(rid)
    checklist = []
    for rid in order:
        sr, mr = std_rules.get(rid), mm_rules.get(rid)
        base = sr or mr
        checklist.append({
            "rule_id": rid,
            "label": base["label"],
            "source_file": base["source_file"],
            "metric_version": base["metric_version"],
            "standard": {"status": sr["status"] if sr else "not_applicable", "evidence": sr["evidence"] if sr else None},
            "metricmind": {"status": mr["status"] if mr else "not_applicable", "evidence": mr["evidence"] if mr else None},
        })
    definition = None
    source = None
    if metric:
        key = (metric["metric_id"], int(metric["version"]))
        definition = METRIC_DEFINITIONS.get(key) or METRIC_DEFINITIONS.get((metric["metric_id"], 1))
        source = METRIC_SOURCES.get(metric["metric_id"])
    mm_candidates = [h.document_id for h in mm.retrieved_documents]
    cited = [c["document_id"] for c in mm.cited_documents]
    support_note = None
    if mm.llm_available and mm.retrieved_documents and not cited and not mm.needs_clarification:
        support_note = "The LLM did not cite any of the retrieved candidate documents as support for its SQL."
    if mm.needs_clarification and mm.retrieved_documents:
        support_note = "MetricMind requested clarification; none of the retrieved candidates was cited as establishing the requested metric."

    return {
        "case": insight["case"],
        "outcome_kind": insight["outcome_kind"],
        "headline": insight["headline"],
        "summary": insight["summary"],
        "unit": unit,
        "standard_answer": std.formatted_answer if std_ok else None,
        "metricmind_answer": mm.formatted_answer if mm_ok else None,
        "difference": diff,
        "ground_truth_formatted": gt_formatted,
        "metric": metric,
        "official_definition": definition,
        "definition_source": source,
        "checklist": checklist,
        "checklist_note": (std.business_rules or {}).get("note") or (mm.business_rules or {}).get("note"),
        "retrieved_candidate_ids": mm_candidates,
        "cited_document_ids": cited,
        "invalid_cited_document_ids": mm.invalid_cited_document_ids,
        "support_note": support_note,
        "method_note": "Business-rule checks are deterministic sqlglot AST inspection of the generated SQL, performed after generation; they are never sent to the LLM.",
    }


def compare_analysts(
    question: str,
    top_k: int = 6,
    save_replay: bool = False,
    ground_truth_lookup: dict[str, tuple[Any, str]] | None = None,
    normalize: bool | None = None,
) -> CompareResponse:
    """Run Standard Schema-Only vs MetricMind Qdrant-Powered side by side."""
    settings = get_settings()
    physical_schema = get_physical_schema_prompt()
    docs, _ = load_all_knowledge()
    k_ver = compute_knowledge_version(docs)

    gt_val = None
    gt_expl = None
    if ground_truth_lookup:
        norm_q = question.strip().lower()
        if norm_q in ground_truth_lookup:
            gt_val, gt_expl = ground_truth_lookup[norm_q]

    k_metrics = max(1, top_k // 3)
    k_schemas = max(1, top_k // 3)
    k_sql = max(1, top_k - k_metrics - k_schemas)

    plan = plan_retrieval_queries(question, normalize=normalize)
    qu = plan["query_understanding"]
    reporting_period = qu.get("reporting_period")
    cov = get_temporal_coverage()
    temporal_validation = validate_reporting_period(question, cov)
    temporal_context = build_temporal_context_prompt(validation=temporal_validation)

    retrieval_error = None
    mm_hits: list[RetrievalHit] = []
    mm_ret_ms = 0.0
    try:
        mm_hits, mm_ret_ms = retrieve_for_analyst(
            query=question,
            mode="hybrid_with_sql",
            top_k_metrics=k_metrics,
            top_k_schemas=k_schemas,
            top_k_sql=k_sql,
            metric_query=plan["metric_query"],
            schema_query=plan["schema_query"],
            sql_query=plan["sql_query"],
        )
    except Exception as exc:
        retrieval_error = f"Retrieval failed: {exc}"
    metric = detect_metric(question, active_customers_version())

    std_arm = _run_single_arm(
        arm="standard",
        label="Standard AI Analyst (Schema-Only)",
        question=question,
        physical_schema=physical_schema,
        retrieved_hits=[],
        retrieval_latency_ms=0.0,
        retrieval_method=None,
        ground_truth_val=gt_val,
        reporting_period=reporting_period,
        temporal_context=temporal_context,
        temporal_validation=temporal_validation,
        metric=metric,
    )

    mm_arm = _run_single_arm(
        arm="metricmind",
        label="MetricMind (Qdrant Hybrid RRF)",
        question=question,
        physical_schema=physical_schema,
        retrieved_hits=mm_hits,
        retrieval_latency_ms=mm_ret_ms,
        retrieval_method=("qdrant_hybrid_rrf_type_balanced_normalized_metrics" if plan["applied"] else "qdrant_hybrid_rrf_type_balanced"),
        ground_truth_val=gt_val,
        reporting_period=reporting_period,
        temporal_context=temporal_context,
        temporal_validation=temporal_validation,
        metric=metric,
    )
    if retrieval_error:
        mm_arm.error = retrieval_error

    unit = _unit_for_question(std_arm, mm_arm, metric)
    gt_available = gt_val is not None
    annotate_arm(std_arm, gt_available, gt_val, metric, unit)
    annotate_arm(mm_arm, gt_available, gt_val, metric, unit)

    numeric_diff: float | None = None
    if (
        std_arm.execution
        and mm_arm.execution
        and std_arm.execution.success
        and mm_arm.execution.success
    ):
        try:
            s_v = float(std_arm.execution.primary_value)
            m_v = float(mm_arm.execution.primary_value)
            numeric_diff = round(s_v - m_v, 4)
        except (TypeError, ValueError):
            numeric_diff = None

    why = build_why_answers_differ(question, std_arm, mm_arm, gt_available, gt_val, metric)

    resp = CompareResponse(
        question=question,
        timestamp=datetime.now(timezone.utc).isoformat(),
        model=settings.llm_model,
        knowledge_version=k_ver,
        is_replay=False,
        standard=std_arm,
        metricmind=mm_arm,
        numeric_difference=numeric_diff,
        difference_summary=why["summary"],
        ground_truth_available=gt_val is not None,
        ground_truth_value=gt_val,
        ground_truth_explanation=gt_expl,
        query_understanding=qu,
        retrieval_queries={k: plan[k] for k in ("normalization_enabled", "scope", "metric_query", "schema_query", "sql_query", "applied")},
        temporal_coverage=cov,
        temporal_validation=temporal_validation,
        why_answers_differ=why,
    )

    if save_replay and std_arm.llm_available:
        save_replay_run(resp)

    return resp


def save_replay_run(resp: CompareResponse) -> Path:
    settings = get_settings()
    settings.replays_dir.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "_", resp.question.lower()).strip("_")[:48]
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    out_path = settings.replays_dir / f"{ts}_{slug}.json"
    out_path.write_text(resp.model_dump_json(indent=2))
    return out_path


def list_replay_runs() -> list[dict[str, Any]]:
    settings = get_settings()
    if not settings.replays_dir.exists():
        return []
    docs, _ = load_all_knowledge()
    current_ver = compute_knowledge_version(docs)
    items = []
    for p in sorted(settings.replays_dir.glob("*.json"), reverse=True):
        try:
            data = json.loads(p.read_text())
            items.append(
                {
                    "filename": p.name,
                    "question": data.get("question", ""),
                    "timestamp": data.get("timestamp", ""),
                    "model": data.get("model", ""),
                    "knowledge_version": data.get("knowledge_version", ""),
                    "version_matches_current": data.get("knowledge_version") == current_ver,
                }
            )
        except Exception:
            continue
    return items


def load_replay_run(filename: str) -> CompareResponse:
    settings = get_settings()
    safe_name = Path(filename).name
    target = settings.replays_dir / safe_name
    if not target.exists():
        raise FileNotFoundError(f"Replay file not found: {safe_name}")
    data = json.loads(target.read_text())
    docs, _ = load_all_knowledge()
    current_ver = compute_knowledge_version(docs)
    resp = CompareResponse.model_validate(data)
    resp.is_replay = True
    resp.replay_recorded_at = data.get("timestamp")
    gt_available = resp.ground_truth_available
    metric = detect_metric(resp.question, 1)
    unit = _unit_for_question(resp.standard, resp.metricmind, metric)
    annotate_arm(resp.standard, gt_available, resp.ground_truth_value, metric, unit)
    annotate_arm(resp.metricmind, gt_available, resp.ground_truth_value, metric, unit)
    if resp.query_understanding is None:
        resp.query_understanding = normalize_query(resp.question)
    resp.temporal_validation = validate_reporting_period(resp.question)
    why = build_why_answers_differ(resp.question, resp.standard, resp.metricmind, gt_available, resp.ground_truth_value, metric)
    resp.why_answers_differ = why
    resp.difference_summary = why["summary"]
    if resp.knowledge_version != current_ver:
        resp.replay_warning = (
            f"Recorded under knowledge version {resp.knowledge_version}, "
            f"but current active knowledge version is {current_ver}."
        )
    return resp
