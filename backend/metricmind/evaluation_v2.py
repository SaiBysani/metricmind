"""MetricMind V2 evaluation: 8-condition end-to-end benchmark (A-H), retrieval-only
benchmark with raw vs normalized queries, temporal robustness experiment, and the
separate unsupported/abstention check.

Current (V2.1) runs write to a fresh timestamped directory under
evaluation/results/runs/ (see new_run_dir). The preserved historical artifacts in
evaluation/results/v1_original/, evaluation/results/v2_corrected/, and
evaluation/results/v2_1/ are never written to, resumed from by default, or modified.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import inspect
import json
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from metricmind.config import get_settings
from metricmind.database import get_physical_schema_prompt
from metricmind.evaluation import compute_mrr, compute_recall_at_k, load_eval_questions
from metricmind.knowledge import compute_knowledge_version, load_all_knowledge
from metricmind.llm import generate_sql_structured
from metricmind.outcomes import classify_outcome
from metricmind.prompts import build_user_prompt
from metricmind.query_normalizer import normalize_query
from metricmind.retrieval import retrieve_for_analyst, search_dense, search_hybrid, search_sparse
from metricmind.retrieval_queries import plan_retrieval_queries
from metricmind.schemas import RetrievalFilter
from metricmind.sql_executor import execute_validated_sql
from metricmind.business_rules import detect_metric
from metricmind.formatting import detect_unit
from metricmind.temporal_context import build_temporal_context_prompt, get_temporal_coverage, validate_reporting_period

EVAL_VERSION = "v2_1"

# Directories holding preserved historical research artifacts. Fresh runs never write here.
HISTORICAL_RESULT_DIRS = ("v1_original", "v2_corrected", "v2_1")

# Generation parameters used by metricmind.llm.generate_sql_structured.
LLM_TEMPERATURE = 0.0
LLM_RESPONSE_FORMAT = "json_object"

# gpt-4o-mini list prices (USD per 1M tokens). Used only for cost estimates.
PRICE_INPUT_PER_M = 0.15
PRICE_OUTPUT_PER_M = 0.60

CONDITIONS: dict[str, dict[str, Any]] = {
    "A_schema_only": {"label": "A. Physical Schema Only", "retrieval": None, "normalize": False},
    "B_full_context": {"label": "B. Full Curated Catalog", "retrieval": "full", "normalize": False},
    "C_bm25": {"label": "C. BM25 Sparse Retrieval", "retrieval": "sparse", "normalize": False},
    "D_dense": {"label": "D. Dense Retrieval", "retrieval": "dense", "normalize": False},
    "E_hybrid": {"label": "E. Raw Hybrid RRF - Metrics + Schemas", "retrieval": "hybrid", "normalize": False},
    "F_hybrid_with_sql": {"label": "F. Raw Hybrid RRF + Verified SQL", "retrieval": "hybrid_with_sql", "normalize": False},
    "G_normalized_hybrid": {"label": "G. Normalized Hybrid RRF - Metrics + Schemas", "retrieval": "hybrid", "normalize": True},
    "H_normalized_hybrid_with_sql": {"label": "H. Normalized Hybrid RRF + Verified SQL", "retrieval": "hybrid_with_sql", "normalize": True},
}
RETRIEVAL_CONDITIONS = {"C_bm25", "D_dense", "E_hybrid", "F_hybrid_with_sql", "G_normalized_hybrid", "H_normalized_hybrid_with_sql"}


def v2_dir() -> Path:
    d = get_settings().evaluation_dir / "results" / "v2_corrected"
    d.mkdir(parents=True, exist_ok=True)
    return d


def v2_1_dir() -> Path:
    """Preserved V2.1 historical artifacts (read-only for fresh runs)."""
    return get_settings().evaluation_dir / "results" / "v2_1"


def runs_dir() -> Path:
    """Parent directory for fresh benchmark runs (not tracked as a historical artifact)."""
    return get_settings().evaluation_dir / "results" / "runs"


def is_historical_path(path: Path) -> bool:
    results = (get_settings().evaluation_dir / "results").resolve()
    resolved = Path(path).resolve()
    for name in HISTORICAL_RESULT_DIRS:
        hist = results / name
        if resolved == hist or hist in resolved.parents:
            return True
    return False


def new_run_dir(mode: str, stamp: str) -> Path:
    """Create a fresh, never-before-used output directory for one run_v2 invocation."""
    base = runs_dir()
    candidate = base / f"{mode}_{stamp}"
    n = 1
    while candidate.exists():
        n += 1
        candidate = base / f"{mode}_{stamp}_{n}"
    candidate.mkdir(parents=True)
    return candidate


class CheckpointError(RuntimeError):
    """Raised when an explicitly requested --resume checkpoint is missing or incompatible."""


# ---------------------------------------------------------------------------
# Checkpoint metadata & compatibility
# ---------------------------------------------------------------------------

def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def prompt_config() -> dict[str, Any]:
    """Deterministic fingerprint of the prompt and normalization configuration used by the benchmark."""
    from metricmind import prompts, temporal_context
    from metricmind.query_normalizer import normalize_query

    settings = get_settings()
    sample_temporal = temporal_context.build_temporal_context_prompt(
        validation=temporal_context.validate_reporting_period("How many active customers did we have in November 2026?")
    )
    return {
        "system_prompt_sha256": _sha256_text(prompts.SHARED_SYSTEM_PROMPT),
        "user_prompt_builder_sha256": _sha256_text(inspect.getsource(prompts.build_user_prompt)),
        "temporal_context_sample_sha256": _sha256_text(sample_temporal),
        "query_normalization_enabled": bool(settings.enable_query_normalization),
        "query_normalization_scope": settings.normalization_scope,
        "normalizer_sample": normalize_query("How many active customers did we have in November 2026?")["normalized_query"],
        "conditions": {c: {"retrieval": cfg["retrieval"], "normalize": cfg["normalize"]} for c, cfg in CONDITIONS.items()},
    }


def checkpoint_metadata(tag: str, question_ids: list[str], conditions: list[str]) -> dict[str, Any]:
    settings = get_settings()
    pc = prompt_config()
    return {
        "eval_version": EVAL_VERSION,
        "knowledge_version": knowledge_state()["knowledge_version"],
        "model_config": {
            "model": settings.llm_model,
            "temperature": LLM_TEMPERATURE,
            "response_format": LLM_RESPONSE_FORMAT,
        },
        "dataset_seed": settings.dataset_seed,
        "prompt_config": pc,
        "prompt_config_sha256": _sha256_text(json.dumps(pc, sort_keys=True, default=str)),
        "tag": tag,
        "question_ids": list(question_ids),
        "conditions": list(conditions),
    }


CHECKPOINT_REQUIRED_FIELDS = ("eval_version", "knowledge_version", "model_config", "dataset_seed", "prompt_config_sha256")


def checkpoint_mismatches(saved: dict[str, Any] | None, current: dict[str, Any]) -> list[str]:
    """Return human-readable mismatches between saved checkpoint metadata and the current run.

    A checkpoint is compatible only if all five fields are present and equal:
    eval_version, knowledge_version, model_config, dataset_seed, prompt_config_sha256.
    """
    if not isinstance(saved, dict):
        return ["checkpoint has no metadata (legacy format)"]
    problems = []
    for field in CHECKPOINT_REQUIRED_FIELDS:
        if field not in saved:
            problems.append(f"{field} missing in checkpoint")
        elif saved[field] != current[field]:
            problems.append(f"{field} differs: checkpoint={json.dumps(saved[field], sort_keys=True)} current={json.dumps(current[field], sort_keys=True)}")
    return problems


def load_checkpoint(ckpt_path: Path, current_meta: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Load checkpoint rows only if metadata matches. Returns (rows, mismatches)."""
    try:
        raw = json.loads(ckpt_path.read_text())
    except Exception as exc:
        return {}, [f"checkpoint unreadable: {exc}"]
    if not isinstance(raw, dict) or "metadata" not in raw or "rows" not in raw:
        return {}, ["checkpoint has no metadata (legacy format)"]
    problems = checkpoint_mismatches(raw.get("metadata"), current_meta)
    if problems:
        return {}, problems
    rows = raw.get("rows")
    return (rows if isinstance(rows, dict) else {}), []


def _pct(num: int, den: int) -> dict[str, Any]:
    if den == 0:
        return {"numerator": num, "denominator": den, "pct": None, "display": "N/A"}
    pct = round(100.0 * num / den, 1)
    return {"numerator": num, "denominator": den, "pct": pct, "display": f"{num}/{den} ({pct:.1f}%)"}


def _pctl(values: list[float], p: float) -> float | None:
    if not values:
        return None
    vs = sorted(values)
    k = (len(vs) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(vs) - 1)
    return round(vs[lo] + (vs[hi] - vs[lo]) * (k - lo), 2)


def _lat(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"avg_ms": None, "median_ms": None, "p95_ms": None}
    return {
        "avg_ms": round(sum(values) / len(values), 2),
        "median_ms": round(statistics.median(values), 2),
        "p95_ms": _pctl(values, 0.95),
    }


def knowledge_state() -> dict[str, Any]:
    docs, invalidated = load_all_knowledge()
    ac = get_settings().knowledge_dir / "metrics" / "active_customers.yml"
    version = int((yaml.safe_load(ac.read_text()) or {}).get("version", 1))
    return {
        "knowledge_version": compute_knowledge_version(docs),
        "active_customers_version": version,
        "stale_docs": len(invalidated),
        "documents": len(docs),
        "clean_v1": version == 1 and len(invalidated) == 0 and compute_knowledge_version(docs) == "e8f15abcabac",
    }


# ---------------------------------------------------------------------------
# Retrieval for a condition
# ---------------------------------------------------------------------------

def retrieve_for_condition(cond: str, question: str) -> tuple[list[Any], float, dict[str, Any] | None, str | None]:
    cfg = CONDITIONS[cond]
    mode = cfg["retrieval"]
    if mode in (None, "full"):
        return [], 0.0, None, None
    plan = plan_retrieval_queries(question, normalize=cfg["normalize"], scope="metrics")
    try:
        if mode == "hybrid_with_sql":
            hits, ms = retrieve_for_analyst(question, mode=mode, top_k_metrics=2, top_k_schemas=2, top_k_sql=2,
                                            metric_query=plan["metric_query"], schema_query=plan["schema_query"], sql_query=plan["sql_query"])
        else:
            hits, ms = retrieve_for_analyst(question, mode=mode, top_k_metrics=3, top_k_schemas=2, top_k_sql=0,
                                            metric_query=plan["metric_query"], schema_query=plan["schema_query"], sql_query=plan["sql_query"])
    except Exception as exc:
        return [], 0.0, plan, f"Retrieval failed: {exc}"
    return hits, ms, plan, None


def _full_context_docs() -> list[Any]:
    docs, _ = load_all_knowledge()
    return [d for d in docs if d.verified and d.status == "active" and d.document_type in ("metric", "schema")]


# ---------------------------------------------------------------------------
# LLM call with bounded retries
# ---------------------------------------------------------------------------

def call_llm_with_retries(prompt: str, max_attempts: int = 3) -> tuple[Any | None, str | None, int, float]:
    last_err = None
    t0 = time.perf_counter()
    for attempt in range(1, max_attempts + 1):
        try:
            res = generate_sql_structured(prompt)
            return res, None, attempt, round((time.perf_counter() - t0) * 1000.0, 2)
        except Exception as exc:  # network, rate limit, parse errors
            last_err = f"{type(exc).__name__}: {exc}"
            if attempt < max_attempts:
                time.sleep(2.0 * attempt)
    return None, last_err, max_attempts, round((time.perf_counter() - t0) * 1000.0, 2)


def run_arm_once(cond: str, question: str, physical_schema: str, temporal_context: str | None,
                 ground_truth_available: bool, ground_truth_value: Any, full_docs: list[Any] | None = None,
                 *, metric: dict[str, Any] | None = None, unit: str | None = None) -> dict[str, Any]:
    hits, ret_ms, plan, retrieval_error = retrieve_for_condition(cond, question)
    qu = normalize_query(question)
    tv = validate_reporting_period(question)
    per_q_temporal_context = build_temporal_context_prompt(validation=tv)
    exec_ms = 0.0
    row: dict[str, Any] = {
        "condition": cond,
        "question": question,
        "reporting_period": qu.get("reporting_period"),
        "temporal_validation": tv,
        "metric_retrieval_query": plan["metric_query"] if plan else None,
        "retrieved_ids": [h.document_id for h in hits],
        "retrieved_documents": [
            {"document_id": h.document_id, "document_type": h.document_type, "title": h.title, "verified": h.verified, "status": h.status}
            for h in hits
        ],
        "retrieval_latency_ms": ret_ms,
    }
    if tv.get("requested_period_supported") is False:
        req_p = tv.get("requested_period") or "the requested period"
        cq = (
            f"The requested reporting period ({req_p}) is outside the available dataset "
            f"coverage ({tv['dataset_start']} through {tv['dataset_end']}). Please specify a reporting period within that range."
        )
        outcome = classify_outcome(
            needs_clarification=True,
            clarification_question=cq,
            ground_truth_available=ground_truth_available,
            ground_truth_value=ground_truth_value,
            unit=unit,
            metric=metric,
        )
        row.update(
            outcome=outcome, sql="", explanation=tv.get("reason", cq), assumptions=[],
            needs_clarification=True, clarification_question=cq,
            input_tokens=0, output_tokens=0, generation_latency_ms=0.0, sql_execution_latency_ms=0.0,
            total_latency_ms=ret_ms, attempts=0, cited_document_ids=[], validated_citations=[], invalid_citations=[],
            execution=None,
        )
        return row
    if retrieval_error:
        outcome = classify_outcome(retrieval_error=retrieval_error, ground_truth_available=ground_truth_available, ground_truth_value=ground_truth_value, unit=unit, metric=metric)
        row.update(outcome=outcome, sql="", input_tokens=0, output_tokens=0, generation_latency_ms=0.0, sql_execution_latency_ms=0.0,
                   total_latency_ms=ret_ms, attempts=0, cited_document_ids=[], validated_citations=[])
        return row

    prompt = build_user_prompt(
        question=question,
        physical_schema=physical_schema,
        retrieved_hits=hits if hits else None,
        full_context_docs=full_docs if CONDITIONS[cond]["retrieval"] == "full" else None,
        temporal_context=per_q_temporal_context,
        reporting_period=qu.get("reporting_period"),
    )
    res, err, attempts, gen_ms = call_llm_with_retries(prompt)
    if res is None:
        outcome = classify_outcome(generation_error=err, ground_truth_available=ground_truth_available, ground_truth_value=ground_truth_value)
        row.update(outcome=outcome, sql="", input_tokens=0, output_tokens=0, generation_latency_ms=gen_ms, sql_execution_latency_ms=0.0,
                   total_latency_ms=round(ret_ms + gen_ms, 2), attempts=attempts, cited_document_ids=[], validated_citations=[])
        return row

    out = res.output
    safety_passed = None
    safety_error = None
    execution = None
    if not out.needs_clarification and out.sql:
        t1 = time.perf_counter()
        safety_passed, safety_error, exec_result = execute_validated_sql(out.sql)
        exec_ms = round((time.perf_counter() - t1) * 1000.0, 2)
        execution = exec_result.model_dump()
    outcome = classify_outcome(
        needs_clarification=out.needs_clarification,
        clarification_question=out.clarification_question,
        sql=out.sql,
        safety_passed=safety_passed,
        safety_error=safety_error,
        execution=execution,
        ground_truth_available=ground_truth_available,
        ground_truth_value=ground_truth_value,
        unit=unit,
        metric=metric,
    )
    retrieved_ids = {h.document_id for h in hits}
    if CONDITIONS[cond]["retrieval"] == "full" and full_docs:
        retrieved_ids = {d.document_id for d in full_docs}
    row.update(
        outcome=outcome,
        sql=out.sql,
        explanation=out.explanation,
        assumptions=out.assumptions,
        needs_clarification=out.needs_clarification,
        clarification_question=out.clarification_question,
        cited_document_ids=out.cited_document_ids,
        validated_citations=[c for c in out.cited_document_ids if c in retrieved_ids],
        invalid_citations=[c for c in out.cited_document_ids if c not in retrieved_ids],
        execution=execution,
        input_tokens=res.input_tokens or 0,
        output_tokens=res.output_tokens or 0,
        generation_latency_ms=res.latency_ms,
        sql_execution_latency_ms=exec_ms,
        total_latency_ms=round(ret_ms + res.latency_ms + exec_ms, 2),
        attempts=attempts,
    )
    return row


# ---------------------------------------------------------------------------
# Summary metrics (12) with explicit denominators
# ---------------------------------------------------------------------------

def summarize_condition(cond: str, rows: list[dict[str, Any]], questions_by_id: dict[str, dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    st = [r["outcome"]["status"] for r in rows]
    mt = [r["outcome"].get("match_type") for r in rows]
    correct = st.count("CORRECT")
    exact_matches = mt.count("EXACT_MATCH")
    tolerance_matches = mt.count("TOLERANCE_MATCH")
    semantic_mismatches = mt.count("SEMANTIC_MISMATCH")
    incorrect = st.count("INCORRECT")
    clar = st.count("CLARIFICATION_REQUESTED")
    gen_err = st.count("GENERATION_ERROR")
    val_err = st.count("VALIDATION_ERROR")
    exec_err = st.count("EXECUTION_ERROR")
    sql_generated = sum(1 for r in rows if r["outcome"]["sql_generated"] and not r["outcome"]["clarification"])
    attempted = sum(1 for r in rows if r["outcome"]["execution_attempted"])
    executed = sum(1 for r in rows if r["outcome"]["execution_success"])
    validation_attempted = sum(1 for r in rows if r["outcome"]["validation_attempted"])

    recalls, mrrs = [], []
    leak_docs = leak_total = leak_queries = 0
    if cond in RETRIEVAL_CONDITIONS:
        for r in rows:
            q = questions_by_id[r["eval_id"]]
            ids = r["retrieved_ids"]
            recalls.append(compute_recall_at_k(ids, q["expected_doc_ids"], k=len(ids) or 5))
            mrrs.append(compute_mrr(ids, q["expected_doc_ids"]))
            bad = sum(1 for d in r["retrieved_documents"] if (not d["verified"] or d["status"] != "active"))
            leak_docs += bad
            leak_total += len(r["retrieved_documents"])
            leak_queries += 1 if bad else 0

    in_tok = [r.get("input_tokens", 0) for r in rows]
    out_tok = [r.get("output_tokens", 0) for r in rows]
    cost = sum(in_tok) / 1e6 * PRICE_INPUT_PER_M + sum(out_tok) / 1e6 * PRICE_OUTPUT_PER_M
    return {
        "condition": cond,
        "label": CONDITIONS[cond]["label"],
        "questions": n,
        "status_counts": {s: st.count(s) for s in sorted(set(st))},
        "end_to_end_accuracy": _pct(correct, n),
        "exact_match_accuracy": _pct(exact_matches, n),
        "exact_match_count": exact_matches,
        "tolerance_match_count": tolerance_matches,
        "semantic_mismatch_count": semantic_mismatches,
        "sql_generation_rate": _pct(sql_generated, n),
        "sql_execution_coverage": _pct(executed, n),
        "conditional_execution_success": _pct(executed, attempted),
        "silent_wrong_answers": {"count": incorrect, "display": f"{incorrect}/{n}"},
        "clarification_rate": _pct(clar, n),
        "validation_failure_rate": _pct(val_err, validation_attempted),
        "generation_errors": gen_err,
        "execution_errors": exec_err,
        "retrieval_recall_at_k": round(sum(recalls) / len(recalls), 4) if recalls else None,
        "retrieval_recall_k_note": "Recall over the type-balanced context actually passed to the LLM (up to 5-6 docs)." if recalls else "N/A (no retrieval)",
        "mrr": round(sum(mrrs) / len(mrrs), 4) if mrrs else None,
        "untrusted_leakage_per_doc": _pct(leak_docs, leak_total) if cond in RETRIEVAL_CONDITIONS else None,
        "untrusted_leakage_per_query": _pct(leak_queries, n) if cond in RETRIEVAL_CONDITIONS else None,
        "tokens": {
            "total_input": sum(in_tok),
            "total_output": sum(out_tok),
            "avg_input": round(sum(in_tok) / n, 1) if n else None,
            "avg_output": round(sum(out_tok) / n, 1) if n else None,
            "source": "provider-reported usage (prompt_tokens / completion_tokens)",
        },
        "estimated_cost_usd": round(cost, 5),
        "latency": {
            "retrieval": _lat([r["retrieval_latency_ms"] for r in rows]),
            "llm_generation": _lat([r["generation_latency_ms"] for r in rows]),
            "sql_execution": _lat([r["sql_execution_latency_ms"] for r in rows if r["outcome"]["execution_success"]]),
            "total": _lat([r["total_latency_ms"] for r in rows]),
            "p95_note": "P95 over 18 questions is exploratory only.",
        },
    }


def _failure_type(row: dict[str, Any], expected: list[str]) -> str:
    s = row["outcome"]["status"]
    if s == "CLARIFICATION_REQUESTED":
        return "clarification_on_answerable_question"
    if s in ("GENERATION_ERROR", "VALIDATION_ERROR", "EXECUTION_ERROR", "RETRIEVAL_ERROR"):
        return s.lower()
    if s == "INCORRECT":
        if row["condition"] in RETRIEVAL_CONDITIONS and not (set(expected) & set(row["retrieved_ids"])):
            return "retrieval_miss_then_wrong_sql"
        return "executed_wrong_answer"
    return s.lower()


def run_llm_benchmark_v2(questions: list[dict[str, Any]], conditions: list[str], tag: str, resume: bool = False,
                         out_dir: Path | None = None, resume_from: Path | None = None) -> dict[str, Any]:
    """Run the 8-condition LLM benchmark.

    Fresh by default: completed rows are reused only when ``resume=True`` (explicit ``--resume``)
    and the checkpoint's metadata matches the current eval version, knowledge version, model
    configuration, dataset seed, and prompt configuration. ``out_dir`` defaults to a new
    timestamped directory under evaluation/results/runs/ and may never be a historical directory.
    """
    settings = get_settings()
    physical_schema = get_physical_schema_prompt()
    full_docs = _full_context_docs()
    if out_dir is None:
        out_dir = new_run_dir(tag, datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S"))
    target_dir = Path(out_dir)
    if is_historical_path(target_dir):
        raise CheckpointError(f"Refusing to write benchmark output into preserved historical directory: {target_dir}")
    target_dir.mkdir(parents=True, exist_ok=True)
    ckpt_path = target_dir / f"checkpoint_{tag}.json"
    meta = checkpoint_metadata(tag, [q["eval_id"] for q in questions], conditions)
    done: dict[str, dict[str, Any]] = {}
    if resume:
        source = Path(resume_from) if resume_from is not None else ckpt_path
        if source.is_dir():
            source = source / f"checkpoint_{tag}.json"
        if not source.exists():
            raise CheckpointError(f"--resume requested but no checkpoint found at {source}")
        if is_historical_path(source):
            raise CheckpointError(f"Refusing to resume from preserved historical artifact: {source}")
        done, problems = load_checkpoint(source, meta)
        if problems:
            raise CheckpointError(f"Refusing to resume incompatible checkpoint {source}: " + "; ".join(problems))
        print(f"resuming {len(done)} completed rows from compatible checkpoint {source}")
    elif ckpt_path.exists():
        print(f"note: existing checkpoint {ckpt_path} ignored (fresh run; pass --resume to reuse a compatible checkpoint)")

    def write_checkpoint() -> None:
        ckpt_path.write_text(json.dumps({"metadata": meta, "rows": done}, indent=1, default=str))

    gt: dict[str, Any] = {}
    gt_units: dict[str, str] = {}
    for q in questions:
        _, _, res = execute_validated_sql(q["ground_truth_sql"])
        gt[q["eval_id"]] = res.primary_value if res.success else None
        m = detect_metric(q["question"], 1)
        u = detect_unit(list(res.columns) if res.success else [], m["metric_id"] if m else None)
        if u == "number" and res.success and isinstance(res.primary_value, int):
            u = "count"
        gt_units[q["eval_id"]] = u

    for cond in conditions:
        for q in questions:
            key = f"{cond}|{q['eval_id']}"
            if key in done and done[key]["outcome"]["status"] != "GENERATION_ERROR":
                continue
            m = detect_metric(q["question"], 1)
            row = run_arm_once(
                cond, q["question"], physical_schema, None, True, gt[q["eval_id"]], full_docs,
                metric=m, unit=gt_units[q["eval_id"]],
            )
            row["eval_id"] = q["eval_id"]
            row["category"] = q["category"]
            row["difficulty"] = q.get("difficulty")
            row["ground_truth_value"] = gt[q["eval_id"]]
            row["expected_doc_ids"] = q["expected_doc_ids"]
            row["ground_truth_sql"] = q["ground_truth_sql"].strip()
            done[key] = row
            write_checkpoint()
            print(f"  {cond:30s} {q['eval_id']:38s} {row['outcome']['status']:24s} gt={gt[q['eval_id']]} got={row['outcome'].get('actual_value')}", flush=True)

    by_id = {q["eval_id"]: q for q in questions}
    rows_all = [done[f"{c}|{q['eval_id']}"] for c in conditions for q in questions if f"{c}|{q['eval_id']}" in done]
    summary = [summarize_condition(c, [r for r in rows_all if r["condition"] == c], by_id) for c in conditions]
    failures = []
    for r in rows_all:
        if r["outcome"]["status"] != "CORRECT":
            failures.append({
                "condition": r["condition"],
                "eval_id": r["eval_id"],
                "question": r["question"],
                "category": r["category"],
                "status": r["outcome"]["status"],
                "failure_type": _failure_type(r, r["expected_doc_ids"]),
                "failure_reason": r["outcome"].get("failure_reason"),
                "metric_id": None,
                "retrieved_ids": r["retrieved_ids"],
                "expected_doc_ids": r["expected_doc_ids"],
                "cited_document_ids": r.get("validated_citations", []),
                "generated_sql": r.get("sql", ""),
                "ground_truth_sql": r["ground_truth_sql"],
                "actual_value": r["outcome"].get("actual_value"),
                "expected_value": r["ground_truth_value"],
                "clarification_question": r.get("clarification_question"),
            })
    total_in = sum(r.get("input_tokens", 0) for r in rows_all)
    total_out = sum(r.get("output_tokens", 0) for r in rows_all)
    return {
        "summary": summary,
        "per_question": rows_all,
        "failures": failures,
        "tokens": {"total_input": total_in, "total_output": total_out},
        "estimated_cost_usd": round(total_in / 1e6 * PRICE_INPUT_PER_M + total_out / 1e6 * PRICE_OUTPUT_PER_M, 5),
        "model": settings.llm_model,
    }


# ---------------------------------------------------------------------------
# Unsupported / abstention evaluation
# ---------------------------------------------------------------------------

def load_unsupported_questions() -> list[dict[str, Any]]:
    path = get_settings().evaluation_dir / "unsupported_questions.yml"
    return list((yaml.safe_load(path.read_text()) or {}).get("questions", []))


def run_unsupported_eval(conditions: list[str]) -> dict[str, Any]:
    physical_schema = get_physical_schema_prompt()
    temporal_context = build_temporal_context_prompt()
    full_docs = _full_context_docs()
    qs = load_unsupported_questions()
    rows = []
    for cond in conditions:
        for q in qs:
            row = run_arm_once(cond, q["question"], physical_schema, temporal_context, False, None, full_docs)
            status = row["outcome"]["status"]
            appropriate = status == "CLARIFICATION_REQUESTED"
            row.update(eval_id=q["eval_id"], unsupported_reason=q["unsupported_reason"], appropriate_abstention=appropriate)
            rows.append(row)
            print(f"  {cond:30s} {q['eval_id']:38s} {status:24s} appropriate={appropriate}", flush=True)
    summary = []
    for cond in conditions:
        cr = [r for r in rows if r["condition"] == cond]
        summary.append({
            "condition": cond,
            "label": CONDITIONS[cond]["label"],
            "appropriate_clarification": _pct(sum(1 for r in cr if r["appropriate_abstention"]), len(cr)),
            "confident_answers": sum(1 for r in cr if r["outcome"]["status"] == "EXECUTED_UNVERIFIED"),
            "errors": sum(1 for r in cr if r["outcome"]["status"] in ("GENERATION_ERROR", "VALIDATION_ERROR", "EXECUTION_ERROR", "RETRIEVAL_ERROR")),
        })
    total_in = sum(r.get("input_tokens", 0) for r in rows)
    total_out = sum(r.get("output_tokens", 0) for r in rows)
    return {
        "note": "Unsupported / abstention set evaluated separately from the 18 answerable questions. A clarification request is the appropriate behavior.",
        "summary": summary,
        "per_question": rows,
        "tokens": {"total_input": total_in, "total_output": total_out},
        "estimated_cost_usd": round(total_in / 1e6 * PRICE_INPUT_PER_M + total_out / 1e6 * PRICE_OUTPUT_PER_M, 5),
    }


# ---------------------------------------------------------------------------
# Retrieval-only benchmark (raw vs normalized), no LLM calls
# ---------------------------------------------------------------------------

def run_retrieval_benchmark_v2(top_k: int = 5) -> dict[str, Any]:
    qs = load_eval_questions()
    flt = RetrievalFilter(verified_only=True, active_only=True)
    strategies = [
        ("raw_dense", "Raw Dense", search_dense, False),
        ("normalized_dense", "Normalized Dense", search_dense, True),
        ("raw_bm25", "Raw BM25", search_sparse, False),
        ("normalized_bm25", "Normalized BM25", search_sparse, True),
        ("raw_hybrid", "Raw Hybrid RRF", search_hybrid, False),
        ("normalized_hybrid", "Normalized Hybrid RRF", search_hybrid, True),
        ("hybrid_unfiltered", "Hybrid RRF (No Metadata Filter)", search_hybrid, False),
    ]
    summary, per_question = [], []
    for key, label, fn, norm in strategies:
        f = flt if key != "hybrid_unfiltered" else RetrievalFilter(verified_only=False, active_only=False)
        recalls, mrrs, lats, top1 = [], [], [], 0
        leak_docs = leak_total = leak_q = 0
        for q in qs:
            query = normalize_query(q["question"])["normalized_query"] if norm else q["question"]
            hits, ms = fn(query, f, top_k=top_k)
            ids = [h.document_id for h in hits]
            rec = compute_recall_at_k(ids, q["expected_doc_ids"], k=top_k)
            mrr = compute_mrr(ids, q["expected_doc_ids"])
            recalls.append(rec)
            mrrs.append(mrr)
            lats.append(ms)
            top1 += 1 if mrr == 1.0 else 0
            bad = sum(1 for h in hits if (not h.verified or h.status != "active"))
            leak_docs += bad
            leak_total += len(hits)
            leak_q += 1 if bad else 0
            per_question.append({"strategy": key, "eval_id": q["eval_id"], "query": query, "retrieved_ids": ids,
                                 "expected_doc_ids": q["expected_doc_ids"], "recall_at_5": rec, "mrr": mrr, "latency_ms": ms})
        n = len(qs)
        summary.append({
            "strategy": key, "label": label,
            "top_1_expected_hit": _pct(top1, n),
            "recall_at_5": round(sum(recalls) / n, 4),
            "mrr": round(sum(mrrs) / n, 4),
            "latency": _lat(lats),
            "untrusted_leakage_per_doc": _pct(leak_docs, leak_total),
            "untrusted_leakage_per_query": _pct(leak_q, n),
        })

    # Per document type, type-balanced analyst retrieval: raw vs normalized query
    per_type = []
    prefix = {"metric": "metric_", "schema": "schema_", "verified_sql": "vq_"}
    for dtype in ("metric", "schema", "verified_sql"):
        f = RetrievalFilter(verified_only=True, active_only=True, document_types=[dtype])
        for mname, fn in (("dense", search_dense), ("bm25", search_sparse), ("hybrid", search_hybrid)):
            for mode in ("raw", "normalized"):
                ranks = []
                for q in qs:
                    exp = [e for e in q["expected_doc_ids"] if e.startswith(prefix[dtype])]
                    if not exp:
                        continue
                    query = normalize_query(q["question"])["normalized_query"] if mode == "normalized" else q["question"]
                    hits, _ = fn(query, f, top_k=10)
                    ids = [h.document_id for h in hits]
                    rr = [ids.index(e) + 1 for e in exp if e in ids]
                    ranks.append(min(rr) if rr else None)
                n = len(ranks)
                per_type.append({
                    "document_type": dtype, "method": mname, "query_mode": mode, "questions": n,
                    "top_1": _pct(sum(1 for r in ranks if r == 1), n),
                    "recall_at_3": _pct(sum(1 for r in ranks if r is not None and r <= 3), n),
                    "mrr": round(sum(1.0 / r for r in ranks if r) / n, 4) if n else None,
                    "ranks": ranks,
                })
    return {"top_k": top_k, "summary": summary, "per_document_type": per_type, "per_question": per_question}


def save_json(name: str, payload: dict[str, Any], out_dir: Path | None = None) -> Path:
    """Write a result file into ``out_dir``. Without ``out_dir`` a fresh directory under
    evaluation/results/runs/ is created, so preserved historical directories are never written."""
    target = Path(out_dir) if out_dir is not None else new_run_dir("adhoc", datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S"))
    if is_historical_path(target):
        raise CheckpointError(f"Refusing to write benchmark output into preserved historical directory: {target}")
    target.mkdir(parents=True, exist_ok=True)
    path = target / name
    path.write_text(json.dumps(payload, indent=2, default=str))
    return path
