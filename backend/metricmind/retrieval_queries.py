"""Decide which query text each document-type retrieval call receives.

Measured on the 18 held-out questions (V1 knowledge, top-10 per document type):
separating the reporting period helped METRIC retrieval (hybrid Top-1 15/18 -> 16/18,
BM25 Top-1 13/18 -> 16/18) but hurt SCHEMA retrieval (hybrid Recall@3 15/18 -> 11/18)
and did not help VERIFIED SQL retrieval. Default scope is therefore "metrics":
metric definitions are retrieved with the normalized query, schema docs and verified
SQL examples with the original question.
"""

from __future__ import annotations

from typing import Any

from metricmind.config import get_settings
from metricmind.query_normalizer import normalize_query


def plan_retrieval_queries(question: str, normalize: bool | None = None, scope: str | None = None) -> dict[str, Any]:
    settings = get_settings()
    enabled = settings.enable_query_normalization if normalize is None else normalize
    scope = (scope or settings.normalization_scope or "metrics").lower()
    info = normalize_query(question)
    normalized = info["normalized_query"] if (enabled and info["was_normalized"]) else question
    metric_q = normalized
    other_q = normalized if scope == "all" else question
    return {
        "normalization_enabled": bool(enabled),
        "scope": scope,
        "query_understanding": info,
        "metric_query": metric_q,
        "schema_query": other_q,
        "sql_query": other_q,
        "applied": metric_q != question,
    }
