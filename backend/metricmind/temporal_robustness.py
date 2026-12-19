"""Retrieval-only Temporal Robustness experiment (no LLM calls).

Research question: "Does separating reporting dates from business intent improve
retrieval relevance for AI data analysts?"

Each business intent is phrased once and repeated across several reporting periods
(plus paraphrases). Negative controls contain temporal phrases that are part of the
metric definition itself (monthly active users, 30-day, rolling retention, ...);
for those the normalizer must leave the metric-defining phrase intact.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

from metricmind.evaluation_v2 import _lat, _pct, knowledge_state, save_json
from metricmind.query_normalizer import normalize_query
from metricmind.retrieval import search_dense, search_hybrid, search_hybrid as _h, search_sparse
from metricmind.schemas import RetrievalFilter

PERIODS = [
    "in January 2026", "in March 2026", "in June 2026", "in September 2026", "in October 2026",
    "in November 2026", "in December 2026", "for Q3 2026", "as of 2026-11-30", "on November 30, 2026",
]

INTENTS: list[dict[str, Any]] = [
    {"metric": "active_customers", "relevant": ["metric_active_customers"],
     "templates": ["How many active customers did we have {p}?", "What was the number of active paying customers {p}?"]},
    {"metric": "net_revenue", "relevant": ["metric_net_revenue"],
     "templates": ["What was our net revenue {p}?", "How much net revenue did we recognize {p}?"]},
    {"metric": "gross_revenue", "relevant": ["metric_gross_revenue"],
     "templates": ["How much gross cash revenue did we collect {p}?", "What was gross revenue {p}?"]},
    {"metric": "mrr", "relevant": ["metric_monthly_recurring_revenue"],
     "templates": ["What was our Monthly Recurring Revenue {p}?", "What was our MRR {p}?"]},
    {"metric": "customer_churn", "relevant": ["metric_customer_churn"],
     "templates": ["How many customers churned {p}?", "How many active paid customers did we lose {p}?"]},
    {"metric": "customer_retention", "relevant": ["metric_customer_retention"],
     "templates": ["What was our monthly customer retention rate {p}?", "What was customer retention {p}?"]},
    {"metric": "refund_rate", "relevant": ["metric_refund_rate"],
     "templates": ["What was our refund rate {p}?", "What percentage of payments were refunded {p}?"]},
    {"metric": "arppc", "relevant": ["metric_average_revenue_per_paying_customer"],
     "templates": ["What was our average revenue per paying customer {p}?", "What was ARPPC {p}?"]},
]

NEGATIVE_CONTROLS: list[dict[str, Any]] = [
    {"metric": "monthly_active_users", "relevant": ["metric_monthly_active_users"],
     "templates": ["How many monthly active users did we have {p}?", "What was our MAU {p}?"]},
    {"metric": "active_customers_30_day", "relevant": ["metric_active_customers"],
     "templates": ["How many active customers had product activity in the last 30 days as of {d}?",
                   "How many 30-day active customers were there {p}?"]},
    {"metric": "rolling_retention", "relevant": ["metric_customer_retention"],
     "templates": ["What was our rolling retention {p}?", "What was trailing retention {p}?"]},
    {"metric": "annual_recurring_revenue", "relevant": ["metric_annual_recurring_revenue"],
     "templates": ["What was our annual recurring revenue {p}?", "What was ARR {p}?"]},
    {"metric": "trial_conversion_30d", "relevant": ["metric_trial_conversion"],
     "templates": ["What percentage of trials converted within 30 days {p}?", "What was the 30-day trial conversion rate {p}?"]},
]

METHODS = {"dense": search_dense, "bm25": search_sparse, "hybrid": search_hybrid}
TOP_K = 10


def build_cases() -> list[dict[str, Any]]:
    cases = []
    for group, intents in (("intent", INTENTS), ("negative_control", NEGATIVE_CONTROLS)):
        for it in intents:
            for ti, tmpl in enumerate(it["templates"]):
                for p in PERIODS:
                    if "{d}" in tmpl:
                        d = p.replace("as of ", "").replace("on ", "").replace("in ", "").replace("for ", "")
                        q = tmpl.replace("{d}", d)
                    else:
                        q = tmpl.replace("{p}", p)
                    cases.append({"group": group, "metric": it["metric"], "relevant": it["relevant"],
                                  "template_index": ti, "period": p, "question": q})
    return cases


def _rank(ids: list[str], relevant: list[str]) -> int | None:
    rr = [ids.index(r) + 1 for r in relevant if r in ids]
    return min(rr) if rr else None


def run_temporal_robustness() -> dict[str, Any]:
    flt = RetrievalFilter(verified_only=True, active_only=True, document_types=["metric"])
    cases = build_cases()
    rows = []
    for c in cases:
        nq = normalize_query(c["question"])
        row = dict(c)
        row["normalized_query"] = nq["normalized_query"]
        row["was_normalized"] = nq["was_normalized"]
        row["preserved_temporal_terms"] = nq["preserved_temporal_terms"]
        row["results"] = {}
        for mname, fn in METHODS.items():
            for mode, query in (("raw", c["question"]), ("normalized", nq["normalized_query"])):
                hits, ms = fn(query, flt, top_k=TOP_K)
                ids = [h.document_id for h in hits]
                row["results"][f"{mode}_{mname}"] = {"rank": _rank(ids, c["relevant"]), "top_ids": ids[:5], "latency_ms": ms}
        rows.append(row)

    configs = [f"{mode}_{m}" for m in METHODS for mode in ("raw", "normalized")]

    def agg(sub: list[dict[str, Any]]) -> dict[str, Any]:
        out = {}
        for cfg in configs:
            ranks = [r["results"][cfg]["rank"] for r in sub]
            n = len(ranks)
            out[cfg] = {
                "queries": n,
                "top_1": _pct(sum(1 for x in ranks if x == 1), n),
                "recall_at_3": _pct(sum(1 for x in ranks if x is not None and x <= 3), n),
                "recall_at_5": _pct(sum(1 for x in ranks if x is not None and x <= 5), n),
                "mrr": round(sum(1.0 / x for x in ranks if x) / n, 4) if n else None,
                "not_found_in_top_10": sum(1 for x in ranks if x is None),
                "latency": _lat([r["results"][cfg]["latency_ms"] for r in sub]),
            }
        for m in METHODS:
            imp = unc = deg = 0
            for r in sub:
                a, b = r["results"][f"raw_{m}"]["rank"], r["results"][f"normalized_{m}"]["rank"]
                a_v = a if a is not None else TOP_K + 1
                b_v = b if b is not None else TOP_K + 1
                if b_v < a_v:
                    imp += 1
                elif b_v > a_v:
                    deg += 1
                else:
                    unc += 1
            out[f"change_{m}"] = {"improved": imp, "unchanged": unc, "degraded": deg}
        return out

    def consistency(sub: list[dict[str, Any]]) -> dict[str, Any]:
        """Share of (metric, template) groups whose relevant rank is identical across all reporting periods."""
        out = {}
        groups: dict[tuple[str, int], list[dict[str, Any]]] = {}
        for r in sub:
            groups.setdefault((r["metric"], r["template_index"]), []).append(r)
        for cfg in configs:
            same = 0
            for g in groups.values():
                if len({x["results"][cfg]["rank"] for x in g}) == 1:
                    same += 1
            out[cfg] = _pct(same, len(groups))
        return out

    intents = [r for r in rows if r["group"] == "intent"]
    controls = [r for r in rows if r["group"] == "negative_control"]
    per_metric = {}
    for m in sorted({r["metric"] for r in rows}):
        sub = [r for r in rows if r["metric"] == m]
        per_metric[m] = {"group": sub[0]["group"], **agg(sub), "rank_consistency": consistency(sub)}

    preserved_ok = all(
        all(t.lower() in r["normalized_query"].lower() for t in r["preserved_temporal_terms"]) for r in controls
    )
    return {
        "experiment": "temporal_robustness",
        "research_question": "Does separating reporting dates from business intent improve retrieval relevance for AI data analysts?",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "knowledge_state": knowledge_state(),
        "setup": {
            "retrieval_scope": "metric documents only (document_type=metric, verified=true, status=active)",
            "top_k": TOP_K,
            "periods": PERIODS,
            "intent_metrics": [i["metric"] for i in INTENTS],
            "negative_controls": [i["metric"] for i in NEGATIVE_CONTROLS],
            "llm_calls": 0,
        },
        "counts": {"total_queries": len(rows), "intent_queries": len(intents), "negative_control_queries": len(controls)},
        "aggregate_all": agg(rows),
        "aggregate_intents": agg(intents),
        "aggregate_negative_controls": agg(controls),
        "rank_consistency_intents": consistency(intents),
        "rank_consistency_negative_controls": consistency(controls),
        "negative_controls_preserved_terms_intact": preserved_ok,
        "per_metric": per_metric,
        "per_query": rows,
    }
