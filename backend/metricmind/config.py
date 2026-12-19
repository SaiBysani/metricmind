"""Centralized configuration for MetricMind.

Reads environment variables (and optional .env file) without ever logging or
persisting secret values.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from dotenv import load_dotenv
from pydantic import BaseModel

# Locate repository root (/workspace/metricmind)
REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / ".env", override=False)


class Settings(BaseModel):
    repo_root: Path = REPO_ROOT
    qdrant_url: str = os.getenv("QDRANT_URL", "http://127.0.0.1:6333")
    qdrant_collection: str = os.getenv("QDRANT_COLLECTION", "metricmind_knowledge")

    dense_model_name: str = os.getenv(
        "DENSE_MODEL_NAME", "sentence-transformers/all-MiniLM-L6-v2"
    )
    sparse_model_name: str = os.getenv("SPARSE_MODEL_NAME", "Qdrant/bm25")
    dense_vector_dim: int = 384

    duckdb_path: Path = REPO_ROOT / os.getenv("DUCKDB_PATH", "data/novametrics.duckdb")
    knowledge_dir: Path = REPO_ROOT / os.getenv("KNOWLEDGE_DIR", "knowledge")
    evaluation_dir: Path = REPO_ROOT / "evaluation"
    replays_dir: Path = REPO_ROOT / "data/replays"
    dataset_seed: int = int(os.getenv("DATASET_SEED", "42"))

    # LLM configuration (never serialized into logs or API responses)
    llm_base_url: str = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1")
    llm_model: str = os.getenv("LLM_MODEL", "gpt-4o-mini")
    llm_timeout_seconds: float = float(os.getenv("LLM_TIMEOUT_SECONDS", "45.0"))

    # Retrieval defaults
    dense_candidate_limit: int = 20
    sparse_candidate_limit: int = 20
    default_top_k: int = 5

    # SQL execution safety limits
    sql_max_rows: int = 500
    sql_timeout_seconds: float = 10.0

    @property
    def llm_api_key(self) -> str | None:
        key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
        return key.strip() if key and key.strip() else None

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_api_key)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
