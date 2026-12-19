"""Local FastEmbed dense (MiniLM-L6-v2) and sparse (Qdrant/bm25) embedders."""

from __future__ import annotations

from functools import lru_cache
from fastembed import SparseTextEmbedding, TextEmbedding
from qdrant_client import models

from metricmind.config import get_settings


class EmbeddingService:
    """Manages local dense and BM25 sparse embedding models.

    IDF handling note:
    FastEmbed's Qdrant/bm25 emits term-frequency weighted sparse vectors.
    The Qdrant collection configures SparseVectorParams(modifier=Modifier.IDF)
    so Qdrant computes corpus-level IDF server-side exactly once (no double IDF).
    """

    def __init__(self, dense_model_name: str, sparse_model_name: str) -> None:
        self.dense_model_name = dense_model_name
        self.sparse_model_name = sparse_model_name
        self._dense = TextEmbedding(model_name=dense_model_name)
        self._sparse = SparseTextEmbedding(model_name=sparse_model_name)

    def embed_dense_documents(self, texts: list[str]) -> list[list[float]]:
        return [vec.tolist() for vec in self._dense.embed(texts)]

    def embed_dense_query(self, query: str) -> list[float]:
        return next(self._dense.query_embed([query])).tolist()

    def embed_sparse_documents(self, texts: list[str]) -> list[models.SparseVector]:
        results: list[models.SparseVector] = []
        for svec in self._sparse.embed(texts):
            results.append(
                models.SparseVector(
                    indices=svec.indices.tolist(),
                    values=svec.values.tolist(),
                )
            )
        return results

    def embed_sparse_query(self, query: str) -> models.SparseVector:
        svec = next(self._sparse.query_embed([query]))
        return models.SparseVector(
            indices=svec.indices.tolist(),
            values=svec.values.tolist(),
        )


@lru_cache(maxsize=1)
def get_embedding_service() -> EmbeddingService:
    settings = get_settings()
    return EmbeddingService(
        dense_model_name=settings.dense_model_name,
        sparse_model_name=settings.sparse_model_name,
    )
