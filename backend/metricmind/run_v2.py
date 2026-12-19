"""CLI for the MetricMind V2.1 evaluation suite.

python -m metricmind.run_v2 retrieval
python -m metricmind.run_v2 temporal
python -m metricmind.run_v2 smoke
python -m metricmind.run_v2 full
python -m metricmind.run_v2 unsupported

Every invocation is fresh by default and writes to a new timestamped directory under
evaluation/results/runs/<mode>_<timestamp>/ so the preserved historical artifacts in
evaluation/results/v1_original/, v2_corrected/, and v2_1/ are never modified.

To continue an interrupted LLM run, pass --resume <run directory or checkpoint file>.
Resume is accepted only if the checkpoint metadata matches the current evaluation
version, knowledge version, model configuration, dataset seed, and prompt configuration.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone

from metricmind.config import get_settings
from metricmind.evaluation import load_eval_questions
from metricmind.evaluation_v2 import (
    CONDITIONS,
    EVAL_VERSION,
    CheckpointError,
    checkpoint_metadata,
    is_historical_path,
    knowledge_state,
    new_run_dir,
    run_llm_benchmark_v2,
    run_retrieval_benchmark_v2,
    run_unsupported_eval,
    save_json,
)
from metricmind.temporal_context import get_temporal_coverage
from metricmind.temporal_robustness import run_temporal_robustness

ALL = list(CONDITIONS)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="MetricMind V2.1 evaluation suite (fresh runs by default).")
    ap.add_argument("mode", choices=["retrieval", "temporal", "smoke", "full", "unsupported"])
    ap.add_argument(
        "--resume",
        metavar="RUN_DIR_OR_CHECKPOINT",
        default=None,
        help="Continue an interrupted smoke/full run from a compatible checkpoint in a previous "
             "evaluation/results/runs/ directory. Incompatible or legacy checkpoints are refused.",
    )
    ap.add_argument("--no-resume", action="store_true", help="Deprecated no-op: runs are fresh by default.")
    args = ap.parse_args(argv)
    ts = datetime.now(timezone.utc)
    stamp = ts.strftime("%Y%m%d_%H%M%S")
    ks = knowledge_state()
    print("evaluation version:", EVAL_VERSION)
    print("knowledge state:", json.dumps(ks))
    settings = get_settings()

    if args.resume and args.mode not in ("smoke", "full"):
        ap.error("--resume is only supported for smoke and full modes")
    if args.resume and is_historical_path(args.resume):
        print(f"error: refusing to resume from preserved historical artifact: {args.resume}", file=sys.stderr)
        raise SystemExit(2)

    out_dir = new_run_dir(args.mode, stamp)
    print("output directory:", out_dir)

    if args.mode == "retrieval":
        res = run_retrieval_benchmark_v2()
        res["eval_version"] = EVAL_VERSION
        res["knowledge_state"] = ks
        res["timestamp"] = ts.isoformat()
        p = save_json(f"retrieval_v2_{stamp}.json", res, out_dir=out_dir)
        for s in res["summary"]:
            print(f"  {s['label']:34s} top1={s['top_1_expected_hit']['display']:16s} R@5={s['recall_at_5']:.3f} MRR={s['mrr']:.3f} leak/doc={s['untrusted_leakage_per_doc']['display']}")
        for t in res["per_document_type"]:
            print(f"  {t['document_type']:13s} {t['method']:7s} {t['query_mode']:10s} top1={t['top_1']['display']:14s} R@3={t['recall_at_3']['display']:14s} MRR={t['mrr']}")
        print("saved", p)
    elif args.mode == "temporal":
        res = run_temporal_robustness()
        p = save_json(f"temporal_robustness_{stamp}.json", res, out_dir=out_dir)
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
        try:
            res = run_llm_benchmark_v2(
                qs, conds, tag=tag, resume=bool(args.resume), out_dir=out_dir,
                resume_from=args.resume,
            )
        except CheckpointError as exc:
            print(f"error: {exc}", file=sys.stderr)
            try:
                out_dir.rmdir()
            except OSError:
                pass
            raise SystemExit(2)
        payload = {
            "eval_version": EVAL_VERSION,
            "mode": args.mode,
            "timestamp": ts.isoformat(),
            "model": settings.llm_model,
            "dataset_seed": settings.dataset_seed,
            "knowledge_state": ks,
            "checkpoint_metadata": checkpoint_metadata(tag, [q["eval_id"] for q in qs], conds),
            "resumed_from": args.resume,
            "temporal_coverage": get_temporal_coverage(),
            "query_normalization": {"enabled_for": ["G_normalized_hybrid", "H_normalized_hybrid_with_sql"], "scope": "metrics only (schema docs and verified SQL use the raw question)"},
            "shared_prompt": "Identical system prompt, physical schema, temporal context and reporting-period line for every condition.",
            "conditions": {c: CONDITIONS[c]["label"] for c in conds},
            "question_ids": [q["eval_id"] for q in qs],
            "llm_benchmark": res,
        }
        p = save_json(f"benchmark_{EVAL_VERSION}_{args.mode}_{stamp}.json", payload, out_dir=out_dir)
        for s in res["summary"]:
            print(f"  {s['label']:46s} acc={s['end_to_end_accuracy']['display']:16s} silent={s['silent_wrong_answers']['count']} clar={s['clarification_rate']['display']:14s} in_tok={s['tokens']['avg_input']}")
        print("tokens", res["tokens"], "est cost $", res["estimated_cost_usd"])
        print("saved", p)
    elif args.mode == "unsupported":
        res = run_unsupported_eval(["A_schema_only", "B_full_context", "F_hybrid_with_sql", "H_normalized_hybrid_with_sql"])
        res["timestamp"] = ts.isoformat()
        res["knowledge_state"] = ks
        res["model"] = settings.llm_model
        p = save_json(f"unsupported_abstention_{stamp}.json", res, out_dir=out_dir)
        for s in res["summary"]:
            print(f"  {s['label']:46s} appropriate={s['appropriate_clarification']['display']} confident={s['confident_answers']} errors={s['errors']}")
        print("tokens", res["tokens"], "est cost $", res["estimated_cost_usd"])
        print("saved", p)


if __name__ == "__main__":
    main()
