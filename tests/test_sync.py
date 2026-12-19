"""Tests for idempotent knowledge sync, live YAML update, stale SQL invalidation, and restore."""

from __future__ import annotations

from metricmind.config import get_settings
from metricmind.knowledge import ACTIVE_CUSTOMERS_V1_YAML, ACTIVE_CUSTOMERS_V2_YAML
from metricmind.qdrant_store import get_collection_stats
from metricmind.retrieval import search_hybrid
from metricmind.schemas import RetrievalFilter
from metricmind.sync import restore_active_customers_v1, sync_knowledge


def test_repeated_sync_is_idempotent():
    r1 = sync_knowledge(recreate=False)
    c1 = get_collection_stats()["points_count"]
    r2 = sync_knowledge(recreate=False)
    c2 = get_collection_stats()["points_count"]
    assert c1 == c2
    assert r2.upserted_points == 0
    assert r2.deleted_points == 0


def test_metric_update_invalidates_stale_sql_and_restores_cleanly():
    settings = get_settings()
    target = settings.knowledge_dir / "metrics" / "active_customers.yml"
    try:
        # Update active_customers to Version 2
        target.write_text(ACTIVE_CUSTOMERS_V2_YAML.strip() + "\n")
        rep_v2 = sync_knowledge(recreate=False)
        assert rep_v2.stale_invalidated >= 2
        assert "vq_active_customers_sep_2026" in rep_v2.invalidated_queries

        # Stale SQL must be excluded from active+verified retrieval
        hits, _ = search_hybrid(
            "How many active customers did we have in September 2026?",
            RetrievalFilter(verified_only=True, active_only=True, document_types=["verified_sql"]),
            top_k=10,
        )
        assert "vq_active_customers_sep_2026" not in [h.document_id for h in hits]
    finally:
        # Always restore v1 cleanly
        restore_active_customers_v1()
        rep_v1 = sync_knowledge(recreate=False)
        assert rep_v1.stale_invalidated == 0
        assert target.read_text().strip() == ACTIVE_CUSTOMERS_V1_YAML.strip()


def test_deleted_knowledge_file_is_removed_from_qdrant():
    settings = get_settings()
    temp_metric = settings.knowledge_dir / "metrics" / "_tmp_test_metric.yml"
    try:
        temp_metric.write_text(
            """metric_id: _tmp_test_metric
name: Temporary Test Metric
owner: Data
team: data
domain: test
description: Temporary metric used solely for deletion sync verification.
source_table: customers
referenced_tables: [customers]
date_column: signup_date
verified: true
version: 1
status: active
"""
        )
        r_add = sync_knowledge(recreate=False)
        assert r_add.upserted_points >= 1
        count_with = get_collection_stats()["points_count"]

        temp_metric.unlink()
        r_del = sync_knowledge(recreate=False)
        assert r_del.deleted_points >= 1
        count_without = get_collection_stats()["points_count"]
        assert count_without == count_with - 1
    finally:
        if temp_metric.exists():
            temp_metric.unlink()
            sync_knowledge(recreate=False)
