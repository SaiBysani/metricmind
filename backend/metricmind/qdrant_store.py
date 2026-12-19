"""Direct official Qdrant Python client management for metricmind_knowledge."""

from __future__ import annotations

from qdrant_client import QdrantClient, models

from metricmind.config import get_settings
from metricmind.embeddings import get_embedding_service
from metricmind.schemas import KnowledgeDocument


def get_qdrant_client() -> QdrantClient:
    settings = get_settings()
    # Qdrant Cloud requires an API key; local Docker / binary Qdrant runs without one.
    if settings.qdrant_api_key:
        return QdrantClient(url=settings.qdrant_url, api_key=settings.qdrant_api_key, timeout=15.0)
    return QdrantClient(url=settings.qdrant_url, timeout=15.0)


def ensure_collection(client: QdrantClient | None = None, recreate: bool = False) -> None:
    """Create the metricmind_knowledge collection with named dense + BM25 sparse vectors and payload indexes."""
    settings = get_settings()
    qc = client or get_qdrant_client()
    collection = settings.qdrant_collection

    exists = qc.collection_exists(collection)
    if recreate and exists:
        qc.delete_collection(collection)
        exists = False

    if not exists:
        qc.create_collection(
            collection_name=collection,
            vectors_config={
                "dense": models.VectorParams(
                    size=settings.dense_vector_dim,
                    distance=models.Distance.COSINE,
                )
            },
            sparse_vectors_config={
                "sparse": models.SparseVectorParams(
                    # Qdrant applies IDF server-side for BM25 so IDF is applied exactly once.
                    modifier=models.Modifier.IDF,
                )
            },
        )

    # Create keyword & boolean payload indexes for fast metadata filtering
    index_specs = [
        ("document_type", models.PayloadSchemaType.KEYWORD),
        ("team", models.PayloadSchemaType.KEYWORD),
        ("domain", models.PayloadSchemaType.KEYWORD),
        ("status", models.PayloadSchemaType.KEYWORD),
        ("verified", models.PayloadSchemaType.BOOL),
    ]
    for field_name, field_schema in index_specs:
        qc.create_payload_index(
            collection_name=collection,
            field_name=field_name,
            field_schema=field_schema,
        )


def upsert_documents(
    docs: list[KnowledgeDocument],
    client: QdrantClient | None = None,
) -> tuple[int, int]:
    """Idempotently upsert documents using deterministic UUID5 point IDs and prune removed docs."""
    settings = get_settings()
    qc = client or get_qdrant_client()
    collection = settings.qdrant_collection
    embedder = get_embedding_service()

    # Fetch existing point IDs and content hashes to avoid unnecessary re-embedding and detect deletions
    existing_hashes: dict[str, str] = {}
    next_offset = None
    while True:
        points, next_offset = qc.scroll(
            collection_name=collection,
            limit=250,
            offset=next_offset,
            with_payload=["content_hash"],
            with_vectors=False,
        )
        for pt in points:
            existing_hashes[str(pt.id)] = str((pt.payload or {}).get("content_hash", ""))
        if next_offset is None:
            break

    current_ids = {d.point_id for d in docs}
    stale_ids = [pid for pid in existing_hashes if pid not in current_ids]
    deleted_count = 0
    if stale_ids:
        qc.delete(
            collection_name=collection,
            points_selector=models.PointIdsList(points=stale_ids),
        )
        deleted_count = len(stale_ids)

    to_upsert = [d for d in docs if existing_hashes.get(d.point_id) != d.content_hash]
    if not to_upsert:
        return 0, deleted_count

    dense_vecs = embedder.embed_dense_documents([d.dense_text for d in to_upsert])
    sparse_vecs = embedder.embed_sparse_documents([d.sparse_text for d in to_upsert])

    points_batch: list[models.PointStruct] = []
    for doc, dvec, svec in zip(to_upsert, dense_vecs, sparse_vecs):
        payload = {
            "document_id": doc.document_id,
            "document_type": doc.document_type,
            "title": doc.title,
            "content": doc.content,
            "team": doc.team,
            "domain": doc.domain,
            "owner": doc.owner,
            "verified": doc.verified,
            "status": doc.status,
            "version": doc.version,
            "source_file": doc.source_file,
            "content_hash": doc.content_hash,
            "referenced_tables": doc.referenced_tables,
            "referenced_metrics": doc.referenced_metrics,
            "sql": doc.sql,
            "updated_at": doc.updated_at,
            "stale_reason": doc.stale_reason,
        }
        points_batch.append(
            models.PointStruct(
                id=doc.point_id,
                vector={"dense": dvec, "sparse": svec},
                payload=payload,
            )
        )

    qc.upsert(collection_name=collection, points=points_batch, wait=True)
    return len(points_batch), deleted_count


def get_collection_stats(client: QdrantClient | None = None) -> dict[str, int | bool | str]:
    settings = get_settings()
    qc = client or get_qdrant_client()
    try:
        info = qc.get_collection(settings.qdrant_collection)
        return {
            "connected": True,
            "collection": settings.qdrant_collection,
            "points_count": int(info.points_count or 0),
            "status": str(info.status),
        }
    except Exception as exc:
        return {
            "connected": False,
            "collection": settings.qdrant_collection,
            "points_count": 0,
            "status": str(exc),
        }
