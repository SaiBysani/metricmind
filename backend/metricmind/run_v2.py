"""CLI for the MetricMind V2 evaluation suite.

python -m metricmind.run_v2 retrieval
python -m metricmind.run_v2 temporal
python -m metricmind.run_v2 smoke
python -m metricmind.run_v2 full
python -m metricmind.run_v2 unsupported
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone

from metricmind.config import get_settings
from metricmind.evaluation import load_eval_questions
from metricmind.evaluation_v2 import (
    CONDITIONS,
    EVAL_VERSION,
    knowledge_state,
    run_llm_benchmark_v2,
    run_retrieval_benchmark_v2,
    run_unsupported_eval,
    save_json,
    v2_dir,
)
from metricmind.temporal_context import get_temporal_coverage
from metricmind.temporal_robustness import run_temporal_robustness

ALL = list(CONDITIONS)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["retrieval", "temporal", "smoke", "full", "unsupported"])
    ap.add_argument("--no-resume", action="store_true")
    args = ap.parse_args()
    ts = datetime.now(timezone.utc)
    stamp = ts.strftime("%Y%m%d_%H%M%S")
    ks = knowledge_state()
    print("knowledge state:", json.dumps(ks))
    settings = get_settings()

    if args.mode == "retrieval":
        res = run_retrieval_benchmark_v2()
        res["knowledge_state"] = ks
        res["timestamp"] = ts.isoformat()
        p = save_json(f"retrieval_v2_{stamp}.json", res)
        for s in res["summary"]:
            print(f"  {s['label']:34s} top1={s['top_1_expected_hit']['display']:16s} R@5={s['recall_at_5']:.3f} MRR={s['mrr']:.3f} leak/doc={s['untrusted_leakage_per_doc']['display']}")
        for t in res["per_document_type"]:
            print(f"  {t['document_type']:13s} {t['method']:7s} {t['query_mode']:10s} top1={t['top_1']['display']:14s} R@3={t['recall_at_3']['display']:14s} MRR={t['mrr']}")
        print("saved", p)
    elif args.mode == "temporal":
        res = run_temporal_robustness()
        p = save_json(f"temporal_robustness_{stamp}.json", res)
        print("saved", p)
    elif args.mode in ("smoke", "full"):
        qs = load_eval_questions()
        if args.mode == "smoke":
            qs = [q for q in qs if q["eval_id"] in ("eval_01_active_customers_nov", "eval_04_trial_conversion_all", "eval_15_exact_col_subscription_status")]
            conds = ALL
            tag = "smoke"
        else:
            conds = ALL
            tag = "full"
        res = run_llm_benchmark_v2(qs, conds, tag=tag, resume=not args.no_resume)
        payload = {
            "eval_version": EVAL_VERSION,
            "mode": args.mode,
            "timestamp": ts.isoformat(),
            "model": settings.llm_model,
            "dataset_seed": settings.dataset_seed,
            "knowledge_state": ks,
            "temporal_coverage": get_temporal_coverage(),
            "query_normalization": {"enabled_for": ["G_normalized_hybrid", "H_normalized_hybrid_with_sql"], "scope": "metrics only (schema docs and verified SQL use the raw question)"},
            "shared_prompt": "Identical system prompt, physical schema, temporal context and reporting-period line for every condition.",
            "conditions": {c: CONDITIONS[c]["label"] for c in conds},
            "question_ids": [q["eval_id"] for q in qs],
            "llm_benchmark": res,
        }
        p = save_json(f"benchmark_v2_{args.mode}_{stamp}.json", payload)
        for s in res["summary"]:
            print(f"  {s['label']:46s} acc={s['end_to_end_accuracy']['display']:16s} silent={s['silent_wrong_answers']['count']} clar={s['clarification_rate']['display']:14s} in_tok={s['tokens']['avg_input']}")
        print("tokens", res["tokens"], "est cost $", res["estimated_cost_usd"])
        print("saved", p)
    elif args.mode == "unsupported":
        res = run_unsupported_eval(["A_schema_only", "B_full_context", "F_hybrid_with_sql", "H_normalized_hybrid_with_sql"])
        res["timestamp"] = ts.isoformat()
        res["knowledge_state"] = ks
        res["model"] = settings.llm_model
        p = save_json(f"unsupported_abstention_{stamp}.json", res)
        for s in res["summary"]:
            print(f"  {s['label']:46s} appropriate={s['appropriate_clarification']['display']} confident={s['confident_answers']} errors={s['errors']}")
        print("tokens", res["tokens"], "est cost $", res["estimated_cost_usd"])
        print("saved", p)


if __name__ == "__main__":
    main()
