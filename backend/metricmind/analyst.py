"""Side-by-side AI Analyst comparison orchestrator with replay and ground-truth verification."""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from metricmind.config import get_settings
from metricmind.database import get_physical_schema_prompt
from metricmind.knowledge import compute_knowledge_version, load_all_knowledge
from metricmind.llm import LLMNotConfiguredError, generate_sql_structured
from metricmind.prompts import build_user_prompt
from metricmind.retrieval import retrieve_for_analyst
from metricmind.schemas import AnalystArmResult, CompareResponse, RetrievalHit
from metricmind.sql_executor import execute_validated_sql


def _values_match(actual: Any, expected: Any, rel_tol: float = 0.005, abs_tol: float = 0.05) -> bool:
    if actual is None or expected is None:
        return False
    try:
        a = float(actual)
        e = float(expected)
        if abs(a - e) <= abs_tol:
            return True
        if e != 0 and abs(a - e) / abs(e) <= rel_tol:
            return True
        return False
    except (TypeError, ValueError):
        return str(actual).strip().lower() == str(expected).strip().lower()


def _build_truthful_difference_summary(
    std: AnalystArmResult,
    mm: AnalystArmResult,
    numeric_diff: float | None,
) -> str | None:
    if not std.llm_available or not mm.llm_available:
        return "LLM API key is not configured. Retrieval-only context was fetched from Qdrant."
    if std.execution and mm.execution and std.execution.success and mm.execution.success:
        if numeric_diff is not None and abs(numeric_diff) < 0.01:
            return (
                "Both approaches returned the same numerical answer. "
                f"Standard used tables ({', '.join(std.referenced_tables) or 'n/a'}); "
                f"MetricMind grounded its query in {len(mm.validated_citations)} cited Qdrant knowledge documents."
            )
        std_tables = ", ".join(std.referenced_tables) if std.referenced_tables else "unspecified tables"
        mm_tables = ", ".join(mm.referenced_tables) if mm.referenced_tables else "unspecified tables"
        diff_str = f" (difference: {abs(numeric_diff):,.2f})" if numeric_diff is not None else ""
        return (
            f"Both queries executed cleanly against DuckDB, but returned different answers{diff_str}. "
            f"Standard schema-only SQL queried [{std_tables}], whereas MetricMind queried [{mm_tables}] "
            f"using retrieved definitions ({', '.join(mm.validated_citations[:3]) or 'Qdrant context'})."
        )
    if mm.execution and mm.execution.success and (not std.execution or not std.execution.success):
        return "MetricMind executed successfully while the schema-only baseline encountered an execution or validation error."
    if std.execution and std.execution.success and (not mm.execution or not mm.execution.success):
        return "The schema-only baseline executed while MetricMind encountered an execution error or requested clarification."
    return None


def _run_single_arm(
    arm: str,
    label: str,
    question: str,
    physical_schema: str,
    retrieved_hits: list[RetrievalHit],
    retrieval_latency_ms: float,
    retrieval_method: str | None,
    ground_truth_val: Any = None,
) -> AnalystArmResult:
    t_total = time.perf_counter()
    prompt = build_user_prompt(
        question=question,
        physical_schema=physical_schema,
        retrieved_hits=retrieved_hits if retrieved_hits else None,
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
    gt_match = None

    if not out.needs_clarification and out.sql:
        safety_passed, safety_error, exec_result = execute_validated_sql(out.sql)
        if exec_result.success and ground_truth_val is not None:
            gt_match = _values_match(exec_result.primary_value, ground_truth_val)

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
        ground_truth_match=gt_match,
        ground_truth_value=ground_truth_val,
    )


def compare_analysts(
    question: str,
    top_k: int = 6,
    save_replay: bool = False,
    ground_truth_lookup: dict[str, tuple[Any, str]] | None = None,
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

    # Allocate type-balanced context budget
    k_metrics = max(1, top_k // 3)
    k_schemas = max(1, top_k // 3)
    k_sql = max(1, top_k - k_metrics - k_schemas)

    mm_hits, mm_ret_ms = retrieve_for_analyst(
        query=question,
        mode="hybrid_with_sql",
        top_k_metrics=k_metrics,
        top_k_schemas=k_schemas,
        top_k_sql=k_sql,
    )

    std_arm = _run_single_arm(
        arm="standard",
        label="Standard AI Analyst (Schema-Only)",
        question=question,
        physical_schema=physical_schema,
        retrieved_hits=[],
        retrieval_latency_ms=0.0,
        retrieval_method=None,
        ground_truth_val=gt_val,
    )

    mm_arm = _run_single_arm(
        arm="metricmind",
        label="MetricMind (Qdrant Hybrid RRF)",
        question=question,
        physical_schema=physical_schema,
        retrieved_hits=mm_hits,
        retrieval_latency_ms=mm_ret_ms,
        retrieval_method="qdrant_hybrid_rrf_type_balanced",
        ground_truth_val=gt_val,
    )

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
            numeric_diff = round(s_v - m_v, 2)
        except (TypeError, ValueError):
            numeric_diff = None

    diff_summary = _build_truthful_difference_summary(std_arm, mm_arm, numeric_diff)

    resp = CompareResponse(
        question=question,
        timestamp=datetime.now(timezone.utc).isoformat(),
        model=settings.llm_model,
        knowledge_version=k_ver,
        is_replay=False,
        standard=std_arm,
        metricmind=mm_arm,
        numeric_difference=numeric_diff,
        difference_summary=diff_summary,
        ground_truth_available=gt_val is not None,
        ground_truth_value=gt_val,
        ground_truth_explanation=gt_expl,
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
    if resp.knowledge_version != current_ver:
        resp.replay_warning = (
            f"Recorded under knowledge version {resp.knowledge_version}, "
            f"but current active knowledge version is {current_ver}."
        )
    return resp
