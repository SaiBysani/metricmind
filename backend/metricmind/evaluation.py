"""Benchmark evaluation suite for MetricMind (Retrieval-only + End-to-End LLM).

Evaluates held-out questions from evaluation/questions.yml against live Qdrant
and DuckDB ground truth, saving timestamped JSON & CSV reports in evaluation/results/.
"""

from __future__ import annotations

import argparse
import csv
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import yaml

from metricmind.analyst import _values_match
from metricmind.config import get_settings
from metricmind.database import get_physical_schema_prompt
from metricmind.knowledge import compute_knowledge_version, load_all_knowledge
from metricmind.llm import LLMNotConfiguredError, generate_sql_structured
from metricmind.prompts import build_user_prompt
from metricmind.retrieval import (
    retrieve_for_analyst,
    search_dense,
    search_hybrid,
    search_sparse,
)
from metricmind.schemas import RetrievalFilter
from metricmind.sql_executor import execute_validated_sql


def load_eval_questions(eval_path: Path | None = None) -> list[dict[str, Any]]:
    settings = get_settings()
    path = eval_path or (settings.evaluation_dir / "questions.yml")
    data = yaml.safe_load(path.read_text()) or {}
    return list(data.get("questions", []))


def build_ground_truth_lookup() -> dict[str, tuple[Any, str]]:
    """Compute ground-truth answers from DuckDB for held-out questions."""
    lookup: dict[str, tuple[Any, str]] = {}
    for q in load_eval_questions():
        _, _, res = execute_validated_sql(q["ground_truth_sql"])
        if res.success:
            lookup[q["question"].strip().lower()] = (res.primary_value, q.get("explanation", ""))
    return lookup


def compute_recall_at_k(retrieved_ids: list[str], expected_ids: list[str], k: int = 5) -> float:
    if not expected_ids:
        return 0.0
    top_k = set(retrieved_ids[:k])
    hits = sum(1 for eid in expected_ids if eid in top_k)
    return hits / len(expected_ids)


def compute_mrr(retrieved_ids: list[str], expected_ids: list[str]) -> float:
    exp_set = set(expected_ids)
    for idx, doc_id in enumerate(retrieved_ids, start=1):
        if doc_id in exp_set:
            return 1.0 / idx
    return 0.0


def run_retrieval_benchmark(questions: list[dict[str, Any]] | None = None, top_k: int = 5) -> dict[str, Any]:
    """Run retrieval-only evaluation across Dense, BM25 Sparse, and Hybrid RRF (filtered & unfiltered)."""
    qs = questions or load_eval_questions()
    strategies = [
        ("dense_filtered", "Dense (MiniLM) + Metadata Filter", "dense", RetrievalFilter(verified_only=True, active_only=True)),
        ("sparse_filtered", "BM25 Sparse + Metadata Filter", "sparse", RetrievalFilter(verified_only=True, active_only=True)),
        ("hybrid_filtered", "Hybrid RRF + Metadata Filter", "hybrid", RetrievalFilter(verified_only=True, active_only=True)),
        ("hybrid_unfiltered", "Hybrid RRF (No Metadata Filter)", "hybrid", RetrievalFilter(verified_only=False, active_only=False)),
    ]

    summary: list[dict[str, Any]] = []
    per_question: list[dict[str, Any]] = []

    for key, label, method, flt in strategies:
        recalls: list[float] = []
        mrrs: list[float] = []
        latencies: list[float] = []
        untrusted_hits = 0
        total_hits = 0

        for q in qs:
            if method == "dense":
                hits, ms = search_dense(q["question"], flt, top_k=top_k)
            elif method == "sparse":
                hits, ms = search_sparse(q["question"], flt, top_k=top_k)
            else:
                hits, ms = search_hybrid(q["question"], flt, top_k=top_k)

            ret_ids = [h.document_id for h in hits]
            rec = compute_recall_at_k(ret_ids, q["expected_doc_ids"], k=top_k)
            mrr = compute_mrr(ret_ids, q["expected_doc_ids"])
            untrusted = sum(1 for h in hits if (not h.verified or h.status != "active"))

            recalls.append(rec)
            mrrs.append(mrr)
            latencies.append(ms)
            untrusted_hits += untrusted
            total_hits += len(hits)

            per_question.append(
                {
                    "strategy": key,
                    "eval_id": q["eval_id"],
                    "question": q["question"],
                    "category": q["category"],
                    "recall_at_5": round(rec, 4),
                    "mrr": round(mrr, 4),
                    "latency_ms": ms,
                    "retrieved_ids": ret_ids,
                    "expected_ids": q["expected_doc_ids"],
                    "untrusted_count": untrusted,
                }
            )

        summary.append(
            {
                "strategy": key,
                "label": label,
                "recall_at_5": round(sum(recalls) / max(1, len(recalls)), 4),
                "mrr": round(sum(mrrs) / max(1, len(mrrs)), 4),
                "avg_latency_ms": round(sum(latencies) / max(1, len(latencies)), 2),
                "untrusted_leakage_pct": round(100.0 * untrusted_hits / max(1, total_hits), 2),
                "questions_evaluated": len(qs),
            }
        )

    return {"summary": summary, "per_question": per_question}


def run_llm_benchmark(
    questions: list[dict[str, Any]],
    arms: list[str] | None = None,
) -> dict[str, Any]:
    """Run controlled end-to-end LLM benchmark across Conditions A-F."""
    settings = get_settings()
    if not settings.llm_configured:
        return {
            "llm_available": False,
            "reason": "LLM API key not configured. Only retrieval-only metrics were computed.",
            "summary": [],
            "per_question": [],
            "failures": [],
        }

    physical_schema = get_physical_schema_prompt()
    docs, _ = load_all_knowledge()
    active_metric_schema_docs = [
        d for d in docs if d.verified and d.status == "active" and d.document_type in ("metric", "schema")
    ]

    # Pre-compute ground truth for every question
    gt_values: dict[str, Any] = {}
    for q in questions:
        _, _, gt_res = execute_validated_sql(q["ground_truth_sql"])
        assert gt_res.success, f"Ground truth SQL failed for {q['eval_id']}: {gt_res.error}"
        gt_values[q["eval_id"]] = gt_res.primary_value

    all_arms = arms or [
        "A_schema_only",
        "B_full_context",
        "C_bm25",
        "D_dense",
        "E_hybrid",
        "F_hybrid_with_sql",
    ]
    arm_labels = {
        "A_schema_only": "A. Schema Only (No Retrieval)",
        "B_full_context": "B. Full Curated Catalog (No Retrieval)",
        "C_bm25": "C. BM25 Sparse Retrieval",
        "D_dense": "D. Dense Retrieval (MiniLM)",
        "E_hybrid": "E. Hybrid RRF (Metrics + Schemas)",
        "F_hybrid_with_sql": "F. Hybrid RRF + Verified SQL",
    }

    summary_rows: list[dict[str, Any]] = []
    per_question_rows: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []

    for arm in all_arms:
        correct_count = 0
        exec_success_count = 0
        silent_wrong_count = 0
        clarification_count = 0
        ret_latencies: list[float] = []
        gen_latencies: list[float] = []
        total_latencies: list[float] = []
        recalls: list[float] = []
        mrrs: list[float] = []
        in_tokens_list: list[int] = []
        out_tokens_list: list[int] = []

        for q in questions:
            t0 = time.perf_counter()
            ret_hits = []
            ret_ms = 0.0
            full_docs = None

            if arm == "A_schema_only":
                pass
            elif arm == "B_full_context":
                full_docs = active_metric_schema_docs
            elif arm == "C_bm25":
                ret_hits, ret_ms = retrieve_for_analyst(q["question"], mode="sparse", top_k_metrics=3, top_k_schemas=2, top_k_sql=0)
            elif arm == "D_dense":
                ret_hits, ret_ms = retrieve_for_analyst(q["question"], mode="dense", top_k_metrics=3, top_k_schemas=2, top_k_sql=0)
            elif arm == "E_hybrid":
                ret_hits, ret_ms = retrieve_for_analyst(q["question"], mode="hybrid", top_k_metrics=3, top_k_schemas=2, top_k_sql=0)
            elif arm == "F_hybrid_with_sql":
                ret_hits, ret_ms = retrieve_for_analyst(q["question"], mode="hybrid_with_sql", top_k_metrics=2, top_k_schemas=2, top_k_sql=2)

            prompt = build_user_prompt(
                question=q["question"],
                physical_schema=physical_schema,
                retrieved_hits=ret_hits if ret_hits else None,
                full_context_docs=full_docs,
            )

            try:
                llm_res = generate_sql_structured(prompt)
                out = llm_res.output
                gen_ms = llm_res.latency_ms
                in_tok = llm_res.input_tokens or 0
                out_tok = llm_res.output_tokens or 0
            except Exception as exc:
                gen_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                per_question_rows.append(
                    {
                        "arm": arm,
                        "eval_id": q["eval_id"],
                        "question": q["question"],
                        "category": q["category"],
                        "correct": False,
                        "exec_success": False,
                        "error": str(exc),
                    }
                )
                continue

            total_ms = round(ret_ms + gen_ms, 2)
            ret_latencies.append(ret_ms)
            gen_latencies.append(gen_ms)
            total_latencies.append(total_ms)
            in_tokens_list.append(in_tok)
            out_tokens_list.append(out_tok)

            ret_ids = [h.document_id for h in ret_hits]
            if ret_hits:
                recalls.append(compute_recall_at_k(ret_ids, q["expected_doc_ids"], k=5))
                mrrs.append(compute_mrr(ret_ids, q["expected_doc_ids"]))

            exec_ok = False
            correct = False
            actual_val = None
            exec_err = None

            if out.needs_clarification:
                clarification_count += 1
            elif out.sql:
                safety_ok, safety_err, exec_res = execute_validated_sql(out.sql)
                exec_ok = safety_ok and exec_res.success
                actual_val = exec_res.primary_value if exec_ok else None
                exec_err = safety_err or exec_res.error
                if exec_ok:
                    exec_success_count += 1
                    correct = _values_match(actual_val, gt_values[q["eval_id"]])
                    if correct:
                        correct_count += 1
                    else:
                        silent_wrong_count += 1

            row = {
                "arm": arm,
                "eval_id": q["eval_id"],
                "question": q["question"],
                "category": q["category"],
                "difficulty": q["difficulty"],
                "ground_truth_value": gt_values[q["eval_id"]],
                "actual_value": actual_val,
                "correct": correct,
                "exec_success": exec_ok,
                "needs_clarification": out.needs_clarification,
                "sql": out.sql,
                "retrieved_ids": ret_ids,
                "expected_ids": q["expected_doc_ids"],
                "retrieval_latency_ms": ret_ms,
                "generation_latency_ms": gen_ms,
                "total_latency_ms": total_ms,
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "error": exec_err,
            }
            per_question_rows.append(row)

            if not correct:
                # Determine honest root cause
                exp_set = set(q["expected_doc_ids"])
                if arm in ("C_bm25", "D_dense", "E_hybrid", "F_hybrid_with_sql") and not (exp_set & set(ret_ids)):
                    root_cause = "Retrieval missed expected authoritative definition"
                elif not exec_ok:
                    root_cause = f"SQL execution/validation failed: {exec_err}"
                elif arm == "A_schema_only":
                    root_cause = "Schema-only LLM lacked business rules/exclusions and chose plausible but non-authoritative table or filters"
                else:
                    root_cause = "Relevant context retrieved, but LLM SQL logic/filtering diverged from exact ground truth"

                failures.append(
                    {
                        "arm": arm,
                        "eval_id": q["eval_id"],
                        "question": q["question"],
                        "retrieved_ids": ret_ids,
                        "generated_sql": out.sql,
                        "ground_truth_sql": q["ground_truth_sql"].strip(),
                        "actual_value": actual_val,
                        "expected_value": gt_values[q["eval_id"]],
                        "root_cause": root_cause,
                    }
                )

        n = max(1, len(questions))
        summary_rows.append(
            {
                "arm": arm,
                "label": arm_labels[arm],
                "questions_evaluated": len(questions),
                "accuracy_pct": round(100.0 * correct_count / n, 1),
                "exec_success_pct": round(100.0 * exec_success_count / n, 1),
                "silent_wrong_count": silent_wrong_count,
                "clarifications": clarification_count,
                "recall_at_5": round(sum(recalls) / len(recalls), 4) if recalls else None,
                "mrr": round(sum(mrrs) / len(mrrs), 4) if mrrs else None,
                "avg_retrieval_ms": round(sum(ret_latencies) / max(1, len(ret_latencies)), 2),
                "avg_generation_ms": round(sum(gen_latencies) / max(1, len(gen_latencies)), 1),
                "avg_total_ms": round(sum(total_latencies) / max(1, len(total_latencies)), 1),
                "avg_input_tokens": round(sum(in_tokens_list) / max(1, len(in_tokens_list)), 1),
                "avg_output_tokens": round(sum(out_tokens_list) / max(1, len(out_tokens_list)), 1),
            }
        )

    return {
        "llm_available": True,
        "summary": summary_rows,
        "per_question": per_question_rows,
        "failures": failures,
    }


def execute_and_save_benchmark(mode: str = "retrieval") -> dict[str, Any]:
    """Run benchmark in 'retrieval', 'smoke' (3 questions), or 'full' (all 18 questions) mode and persist results."""
    settings = get_settings()
    all_questions = load_eval_questions()
    docs, _ = load_all_knowledge()
    k_ver = compute_knowledge_version(docs)

    retrieval_report = run_retrieval_benchmark(all_questions, top_k=5)

    if mode == "retrieval":
        llm_report: dict[str, Any] = {
            "llm_available": settings.llm_configured,
            "reason": "Retrieval-only mode selected.",
            "summary": [],
            "per_question": [],
            "failures": [],
        }
        q_ids = [q["eval_id"] for q in all_questions]
    elif mode == "smoke":
        smoke_qs = all_questions[:3]
        llm_report = run_llm_benchmark(
            smoke_qs,
            arms=["A_schema_only", "D_dense", "E_hybrid", "F_hybrid_with_sql"],
        )
        q_ids = [q["eval_id"] for q in smoke_qs]
    else:
        llm_report = run_llm_benchmark(all_questions)
        q_ids = [q["eval_id"] for q in all_questions]

    ts = datetime.now(timezone.utc)
    payload = {
        "mode": mode,
        "timestamp": ts.isoformat(),
        "disclaimer": (
            "Small, synthetic exploratory evaluation on the NovaMetrics warehouse (18 held-out questions). "
            "Results illustrate retrieval trade-offs and are not general claims across all enterprise warehouses."
        ),
        "config": {
            "model": settings.llm_model,
            "dataset_seed": settings.dataset_seed,
            "knowledge_version": k_ver,
            "question_ids": q_ids,
            "dense_model": settings.dense_model_name,
            "sparse_model": settings.sparse_model_name,
            "dense_candidate_limit": settings.dense_candidate_limit,
            "sparse_candidate_limit": settings.sparse_candidate_limit,
            "top_k": 5,
        },
        "retrieval_benchmark": retrieval_report,
        "llm_benchmark": llm_report,
    }

    results_dir = settings.evaluation_dir / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    stamp = ts.strftime("%Y%m%d_%H%M%S")
    json_path = results_dir / f"benchmark_{mode}_{stamp}.json"
    json_path.write_text(json.dumps(payload, indent=2))

    # Also write a clean summary CSV for easy inspection
    csv_path = results_dir / f"benchmark_{mode}_{stamp}.csv"
    rows_to_csv = llm_report["summary"] if llm_report.get("summary") else retrieval_report["summary"]
    if rows_to_csv:
        with open(csv_path, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows_to_csv[0].keys()))
            writer.writeheader()
            writer.writerows(rows_to_csv)

    payload["saved_json"] = str(json_path.relative_to(settings.repo_root))
    payload["saved_csv"] = str(csv_path.relative_to(settings.repo_root))
    return payload


def load_latest_benchmark() -> dict[str, Any] | None:
    settings = get_settings()
    results_dir = settings.evaluation_dir / "results"
    if not results_dir.exists():
        return None
    files = sorted(results_dir.glob("benchmark_*.json"), reverse=True)
    if not files:
        return None
    # Prefer latest full benchmark if present, otherwise latest available
    full_files = [f for f in files if "benchmark_full_" in f.name]
    chosen = full_files[0] if full_files else files[0]
    return json.loads(chosen.read_text())


def main() -> None:
    parser = argparse.ArgumentParser(description="Run MetricMind benchmark suite.")
    parser.add_argument("--mode", choices=["retrieval", "smoke", "full"], default="retrieval")
    args = parser.parse_args()

    result = execute_and_save_benchmark(mode=args.mode)
    print(f"Benchmark ({args.mode}) saved to {result['saved_json']}")
    print("\nRetrieval Benchmark Summary:")
    for row in result["retrieval_benchmark"]["summary"]:
        print(
            f"  {row['label']:36s} | Recall@5={row['recall_at_5']:.3f} | MRR={row['mrr']:.3f} | "
            f"Latency={row['avg_latency_ms']:.1f}ms | Untrusted={row['untrusted_leakage_pct']:.1f}%"
        )
    if result["llm_benchmark"].get("summary"):
        print("\nEnd-to-End LLM Benchmark Summary:")
        for row in result["llm_benchmark"]["summary"]:
            print(
                f"  {row['label']:38s} | Acc={row['accuracy_pct']:5.1f}% | Exec={row['exec_success_pct']:5.1f}% | "
                f"SilentWrong={row['silent_wrong_count']:2d} | AvgTokens={row['avg_input_tokens']:6.0f} | Total={row['avg_total_ms']:6.0f}ms"
            )


if __name__ == "__main__":
    main()
