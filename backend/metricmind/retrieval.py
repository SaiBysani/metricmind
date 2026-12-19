"""Dense, Sparse BM25, and Native Qdrant Hybrid (RRF) retrieval engine."""

from __future__ import annotations

import time
from typing import Literal
from qdrant_client import QdrantClient, models

from metricmind.config import get_settings
from metricmind.embeddings import get_embedding_service
from metricmind.knowledge import normalize_identifiers_for_sparse
from metricmind.qdrant_store import get_qdrant_client
from metricmind.schemas import RetrievalCompareResponse, RetrievalFilter, RetrievalHit


def build_qdrant_filter(flt: RetrievalFilter) -> models.Filter | None:
    """Translate structured metadata filters into a Qdrant Filter object."""
    must: list[models.Condition] = []
    if flt.verified_only:
        must.append(models.FieldCondition(key="verified", match=models.MatchValue(value=True)))
    if flt.active_only:
        must.append(models.FieldCondition(key="status", match=models.MatchValue(value="active")))
    if flt.team:
        must.append(models.FieldCondition(key="team", match=models.MatchValue(value=flt.team.lower())))
    if flt.domain:
        must.append(models.FieldCondition(key="domain", match=models.MatchValue(value=flt.domain.lower())))
    if flt.document_types:
        must.append(
            models.FieldCondition(
                key="document_type",
                match=models.MatchAny(any=flt.document_types),
            )
        )
    return models.Filter(must=must) if must else None


def _point_to_hit(pt: models.ScoredPoint, rank: int, score_type: str) -> RetrievalHit:
    p = pt.payload or {}
    content = str(p.get("content", ""))
    excerpt = content[:360] + ("..." if len(content) > 360 else "")
    return RetrievalHit(
        rank=rank,
        document_id=str(p.get("document_id", pt.id)),
        document_type=str(p.get("document_type", "")),
        title=str(p.get("title", "")),
        source_file=str(p.get("source_file", "")),
        verified=bool(p.get("verified", False)),
        status=str(p.get("status", "")),
        team=str(p.get("team", "")),
        domain=str(p.get("domain", "")),
        version=int(p.get("version", 1)),
        score=round(float(pt.score), 6),
        score_type=score_type,
        excerpt=excerpt,
        sql=p.get("sql"),
        referenced_tables=list(p.get("referenced_tables") or []),
    )


def search_dense(
    query: str,
    flt: RetrievalFilter,
    top_k: int = 5,
    client: QdrantClient | None = None,
) -> tuple[list[RetrievalHit], float]:
    settings = get_settings()
    qc = client or get_qdrant_client()
    embedder = get_embedding_service()

    t0 = time.perf_counter()
    dense_vec = embedder.embed_dense_query(query)
    q_filter = build_qdrant_filter(flt)
    res = qc.query_points(
        collection_name=settings.qdrant_collection,
        query=dense_vec,
        using="dense",
        query_filter=q_filter,
        limit=top_k,
        with_payload=True,
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    hits = [_point_to_hit(pt, i + 1, "cosine") for i, pt in enumerate(res.points)]
    return hits, round(elapsed_ms, 2)


def search_sparse(
    query: str,
    flt: RetrievalFilter,
    top_k: int = 5,
    client: QdrantClient | None = None,
) -> tuple[list[RetrievalHit], float]:
    settings = get_settings()
    qc = client or get_qdrant_client()
    embedder = get_embedding_service()

    t0 = time.perf_counter()
    sparse_query = normalize_identifiers_for_sparse(query)
    sparse_vec = embedder.embed_sparse_query(sparse_query)
    q_filter = build_qdrant_filter(flt)
    res = qc.query_points(
        collection_name=settings.qdrant_collection,
        query=sparse_vec,
        using="sparse",
        query_filter=q_filter,
        limit=top_k,
        with_payload=True,
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    hits = [_point_to_hit(pt, i + 1, "bm25") for i, pt in enumerate(res.points)]
    return hits, round(elapsed_ms, 2)


def search_hybrid(
    query: str,
    flt: RetrievalFilter,
    top_k: int = 5,
    dense_limit: int = 20,
    sparse_limit: int = 20,
    client: QdrantClient | None = None,
) -> tuple[list[RetrievalHit], float]:
    """Native Qdrant Hybrid Search using Prefetch (dense + BM25 sparse) and FusionQuery(RRF).

    Both prefetch branches receive the exact same metadata eligibility filter so
    unverified, deprecated, or stale documents are excluded before fusion.
    """
    settings = get_settings()
    qc = client or get_qdrant_client()
    embedder = get_embedding_service()

    t0 = time.perf_counter()
    dense_vec = embedder.embed_dense_query(query)
    sparse_vec = embedder.embed_sparse_query(normalize_identifiers_for_sparse(query))
    q_filter = build_qdrant_filter(flt)

    res = qc.query_points(
        collection_name=settings.qdrant_collection,
        prefetch=[
            models.Prefetch(
                query=dense_vec,
                using="dense",
                filter=q_filter,
                limit=dense_limit,
            ),
            models.Prefetch(
                query=sparse_vec,
                using="sparse",
                filter=q_filter,
                limit=sparse_limit,
            ),
        ],
        query=models.FusionQuery(fusion=models.Fusion.RRF),
        limit=top_k,
        with_payload=True,
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    hits = [_point_to_hit(pt, i + 1, "rrf") for i, pt in enumerate(res.points)]
    return hits, round(elapsed_ms, 2)


def retrieve_for_analyst(
    query: str,
    mode: Literal["dense", "sparse", "hybrid", "hybrid_with_sql"] = "hybrid_with_sql",
    top_k_metrics: int = 2,
    top_k_schemas: int = 2,
    top_k_sql: int = 2,
    client: QdrantClient | None = None,
    metric_query: str | None = None,
    schema_query: str | None = None,
    sql_query: str | None = None,
) -> tuple[list[RetrievalHit], float]:
    """Type-balanced retrieval for SQL generation under a fixed context budget.

    Uses separate metadata-filtered Qdrant calls per document_type so the LLM
    consistently receives authoritative metric definitions, relevant schema docs,
    and (when enabled) verified SQL examples without one document type crowding
    out the others.
    """
    qc = client or get_qdrant_client()
    search_fn = {
        "dense": lambda q, f, k: search_dense(q, f, top_k=k, client=qc),
        "sparse": lambda q, f, k: search_sparse(q, f, top_k=k, client=qc),
        "hybrid": lambda q, f, k: search_hybrid(q, f, top_k=k, client=qc),
        "hybrid_with_sql": lambda q, f, k: search_hybrid(q, f, top_k=k, client=qc),
    }[mode]

    all_hits: list[RetrievalHit] = []
    total_ms = 0.0

    m_hits, m_ms = search_fn(
        metric_query or query,
        RetrievalFilter(verified_only=True, active_only=True, document_types=["metric"]),
        top_k_metrics,
    )
    all_hits.extend(m_hits)
    total_ms += m_ms

    s_hits, s_ms = search_fn(
        schema_query or query,
        RetrievalFilter(verified_only=True, active_only=True, document_types=["schema"]),
        top_k_schemas,
    )
    all_hits.extend(s_hits)
    total_ms += s_ms

    if mode == "hybrid_with_sql":
        q_hits, q_ms = search_fn(
            sql_query or query,
            RetrievalFilter(verified_only=True, active_only=True, document_types=["verified_sql"]),
            top_k_sql,
        )
        all_hits.extend(q_hits)
        total_ms += q_ms

    # Re-number sequential rank for display while preserving original score & score_type
    for idx, hit in enumerate(all_hits, start=1):
        hit.rank = idx

    return all_hits, round(total_ms, 2)


def compare_retrieval_methods(
    query: str,
    flt: RetrievalFilter,
    top_k: int = 5,
    dense_limit: int = 20,
    sparse_limit: int = 20,
    client: QdrantClient | None = None,
) -> RetrievalCompareResponse:
    """Run dense, sparse BM25, and hybrid RRF side by side and annotate cross-method ranks."""
    qc = client or get_qdrant_client()

    dense_hits, dense_ms = search_dense(query, flt, top_k=top_k, client=qc)
    sparse_hits, sparse_ms = search_sparse(query, flt, top_k=top_k, client=qc)
    hybrid_hits, hybrid_ms = search_hybrid(
        query,
        flt,
        top_k=top_k,
        dense_limit=dense_limit,
        sparse_limit=sparse_limit,
        client=qc,
    )

    dense_rank_map = {h.document_id: h.rank for h in dense_hits}
    sparse_rank_map = {h.document_id: h.rank for h in sparse_hits}
    overlap = sorted(set(dense_rank_map) & set(sparse_rank_map))

    for hit in hybrid_hits:
        hit.dense_rank = dense_rank_map.get(hit.document_id)
        hit.sparse_rank = sparse_rank_map.get(hit.document_id)
        hit.in_both_dense_and_sparse = hit.document_id in overlap

    for hit in dense_hits:
        hit.dense_rank = hit.rank
        hit.sparse_rank = sparse_rank_map.get(hit.document_id)
        hit.in_both_dense_and_sparse = hit.document_id in overlap

    for hit in sparse_hits:
        hit.dense_rank = dense_rank_map.get(hit.document_id)
        hit.sparse_rank = hit.rank
        hit.in_both_dense_and_sparse = hit.document_id in overlap

    return RetrievalCompareResponse(
        query=query,
        filters_applied=flt.model_dump(),
        dense_latency_ms=dense_ms,
        sparse_latency_ms=sparse_ms,
        hybrid_latency_ms=hybrid_ms,
        dense_results=dense_hits,
        sparse_results=sparse_hits,
        hybrid_results=hybrid_hits,
        overlap_doc_ids=overlap,
    )


HYBRID_CODE_SNIPPET = """from qdrant_client import QdrantClient, models

# Both prefetch branches share the same metadata eligibility filter
eligibility_filter = models.Filter(
    must=[
        models.FieldCondition(key="verified", match=models.MatchValue(value=True)),
        models.FieldCondition(key="status", match=models.MatchValue(value="active")),
    ]
)

results = client.query_points(
    collection_name="metricmind_knowledge",
    prefetch=[
        models.Prefetch(
            query=dense_query_vector,   # all-MiniLM-L6-v2 (384-dim cosine)
            using="dense",
            filter=eligibility_filter,
            limit=20,
        ),
        models.Prefetch(
            query=bm25_sparse_vector,   # Qdrant/bm25 (IDF applied server-side)
            using="sparse",
            filter=eligibility_filter,
            limit=20,
        ),
    ],
    query=models.FusionQuery(fusion=models.Fusion.RRF),
    limit=5,
    with_payload=True,
)"""
