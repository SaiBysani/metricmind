"""Tests for FastEmbed dimensions, Qdrant dense/sparse/hybrid retrieval, and metadata filtering."""

from __future__ import annotations

from metricmind.embeddings import get_embedding_service
from metricmind.retrieval import (
    compare_retrieval_methods,
    search_dense,
    search_hybrid,
    search_sparse,
)
from metricmind.schemas import RetrievalFilter


def test_embedding_dimensions_and_sparse():
    emb = get_embedding_service()
    vec = emb.embed_dense_query("active paying customers")
    assert len(vec) == 384
    svec = emb.embed_sparse_query("subscription_status customer_snapshot")
    assert len(svec.indices) > 0
    assert len(svec.indices) == len(svec.values)


def test_dense_sparse_hybrid_return_real_results():
    flt = RetrievalFilter(verified_only=True, active_only=True)
    d_hits, d_ms = search_dense("How many active customers did we have?", flt, top_k=5)
    s_hits, s_ms = search_sparse("subscription_status is_paid_plan", flt, top_k=5)
    h_hits, h_ms = search_hybrid("How many active paying customers do we have?", flt, top_k=5)

    assert len(d_hits) == 5 and d_ms >= 0
    assert len(s_hits) > 0 and s_ms >= 0
    assert len(h_hits) == 5 and h_ms >= 0
    assert any("active_customers" in h.document_id for h in h_hits)


def test_metadata_filters_exclude_deprecated_and_unverified():
    strict_flt = RetrievalFilter(verified_only=True, active_only=True)
    strict_hits, _ = search_hybrid("legacy_customers deprecated_mrr active customers", strict_flt, top_k=10)
    assert all(h.verified and h.status == "active" for h in strict_hits)

    open_flt = RetrievalFilter(verified_only=False, active_only=False)
    open_hits, _ = search_hybrid("DEPRECATED legacy_customers deprecated_mrr", open_flt, top_k=10)
    assert any((not h.verified or h.status != "active") for h in open_hits)


def test_compare_retrieval_methods_annotates_ranks():
    resp = compare_retrieval_methods(
        "revenue after refunds net_recognized_amount",
        RetrievalFilter(verified_only=True, active_only=True),
        top_k=5,
    )
    assert len(resp.dense_results) == 5
    assert len(resp.sparse_results) > 0
    assert len(resp.hybrid_results) == 5
    assert any(h.dense_rank is not None or h.sparse_rank is not None for h in resp.hybrid_results)
