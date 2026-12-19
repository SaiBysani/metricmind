"""Assemble the Benchmark Lab view from saved result files (no LLM calls).

Preserves V1 original, V2 corrected, and V2.1 artifacts separately without overwriting any prior run.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from metricmind.config import get_settings


def _latest(directory: Path, pattern: str) -> tuple[dict[str, Any] | None, str | None]:
    if not directory.exists():
        return None, None
    files = sorted(directory.glob(pattern))
    if not files:
        return None, None
    return json.loads(files[-1].read_text()), files[-1].name


def _v1_view() -> dict[str, Any] | None:
    settings = get_settings()
    d = settings.evaluation_dir / "results" / "v1_original"
    data, name = _latest(d, "benchmark_full_*.json")
    if not data:
        return None
    meta = json.loads((d / "metadata.json").read_text()) if (d / "metadata.json").exists() else {}
    rows = []
    for s in data["llm_benchmark"]["summary"]:
        n = s["questions_evaluated"]
        acc = round(s["accuracy_pct"] * n / 100.0)
        rows.append({
            "arm": s["arm"],
            "label": s["label"],
            "accuracy": {"numerator": acc, "denominator": n, "pct": s["accuracy_pct"], "display": f"{acc}/{n} ({s['accuracy_pct']:.1f}%)"},
            "silent_wrong_count": s["silent_wrong_count"],
            "clarifications": s["clarifications"],
            "avg_input_tokens": s["avg_input_tokens"],
            "recall_at_5": s["recall_at_5"],
            "mrr": s["mrr"],
        })
    failures = []
    for f in data["llm_benchmark"]["failures"]:
        reason = f.get("root_cause", "")
        if reason.startswith("SQL execution/validation failed: None"):
            reason = "Model requested clarification or returned no SQL (V1 label was imprecise: 'SQL execution/validation failed: None')."
        failures.append({**f, "root_cause": reason, "condition": f["arm"]})
    return {
        "file": f"evaluation/results/v1_original/{name}",
        "metadata": meta,
        "timestamp": data.get("timestamp"),
        "summary": rows,
        "retrieval_summary": data["retrieval_benchmark"]["summary"],
        "failures": failures,
        "per_question": [
            {k: r.get(k) for k in ("arm", "eval_id", "question", "correct", "exec_success", "needs_clarification", "actual_value", "ground_truth_value", "sql", "retrieved_ids")}
            for r in data["llm_benchmark"]["per_question"]
        ],
    }


def build_v2_view() -> dict[str, Any]:
    settings = get_settings()
    d_v2 = settings.evaluation_dir / "results" / "v2_corrected"
    d_v2_1 = settings.evaluation_dir / "results" / "v2_1"
    v2_1_full, v2_1_name = _latest(d_v2_1, "benchmark_v2_1_full_*.json")
    v2_full, v2_name = _latest(d_v2, "benchmark_v2_full_*.json")
    retr, retr_name = _latest(d_v2, "retrieval_v2_*.json")
    temporal, temporal_name = _latest(d_v2, "temporal_robustness_*.json")
    unsupported, unsup_name = _latest(d_v2, "unsupported_abstention_*.json")

    primary = v2_1_full or v2_full
    primary_file = (
        f"evaluation/results/v2_1/{v2_1_name}"
        if v2_1_full
        else (f"evaluation/results/v2_corrected/{v2_name}" if v2_name else None)
    )
    latest_version = "v2.1" if v2_1_full else "v2"

    if temporal:
        temporal = {k: v for k, v in temporal.items() if k != "per_query"} | {
            "per_query_sample": [
                {k: r[k] for k in ("group", "metric", "question", "normalized_query", "results")}
                for r in temporal.get("per_query", [])
                if r["period"] in ("in November 2026",)
            ]
        }
    if retr:
        retr = {k: v for k, v in retr.items() if k != "per_question"}
    return {
        "available": primary is not None,
        "latest_version": latest_version,
        "v2": primary,
        "v2_file": primary_file,
        "v2_archived": v2_full if v2_1_full else None,
        "v2_archived_file": f"evaluation/results/v2_corrected/{v2_name}" if (v2_1_full and v2_name) else None,
        "v1_original": _v1_view(),
        "retrieval_v2": retr,
        "retrieval_file": retr_name,
        "temporal_robustness": temporal,
        "temporal_file": f"evaluation/results/v2_corrected/{temporal_name}" if temporal_name else None,
        "unsupported": unsupported,
        "unsupported_file": unsup_name,
    }
