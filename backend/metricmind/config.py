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

def _locate_repo_root() -> Path:
    """Find the project root that holds knowledge/ and evaluation/.

    Works for source checkouts (backend/metricmind/config.py -> repo root), for
    containers where the package is pip-installed into site-packages but the
    data lives in the working directory (/app), and via METRICMIND_ROOT override.
    """
    override = os.getenv("METRICMIND_ROOT")
    if override:
        return Path(override).resolve()
    candidates = [Path(__file__).resolve().parents[2], Path.cwd().resolve()]
    for cand in candidates:
        if (cand / "knowledge").is_dir():
            return cand
    return candidates[0]


REPO_ROOT = _locate_repo_root()
load_dotenv(REPO_ROOT / ".env", override=False)


class Settings(BaseModel):
    repo_root: Path = REPO_ROOT
    qdrant_url: str = os.getenv("QDRANT_URL", "http://127.0.0.1:6333")
    qdrant_collection: str = os.getenv("QDRANT_COLLECTION", "metricmind_knowledge")

    # Auto-bootstrap on FastAPI startup (generate DuckDB / index Qdrant if missing).
    auto_bootstrap: bool = os.getenv("METRICMIND_AUTO_BOOTSTRAP", "true").strip().lower() not in ("0", "false", "no", "off")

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

    # V2: deterministic reporting-period normalization for metric-definition retrieval
    @property
    def enable_query_normalization(self) -> bool:
        return os.getenv("ENABLE_QUERY_NORMALIZATION", "true").strip().lower() not in ("0", "false", "no", "off")

    @property
    def normalization_scope(self) -> str:
        """'metrics' (default, measured best) or 'all' document types."""
        return os.getenv("QUERY_NORMALIZATION_SCOPE", "metrics").strip().lower()

    # Public demo safeguards
    @property
    def is_render_deployment(self) -> bool:
        return os.getenv("RENDER", "").strip().lower() in ("1", "true", "yes", "on")

    @property
    def admin_token(self) -> str | None:
        tok = os.getenv("METRICMIND_ADMIN_TOKEN")
        return tok.strip() if tok and tok.strip() else None

    @property
    def read_only_public(self) -> bool:
        raw = os.getenv("METRICMIND_READ_ONLY_PUBLIC")
        if raw is not None and raw.strip() != "":
            return raw.strip().lower() in ("1", "true", "yes", "on")
        # Safe-by-default on Render public deployments unless explicitly overridden.
        return self.is_render_deployment

    @property
    def compare_rate_limit_per_min(self) -> int:
        raw = os.getenv("METRICMIND_COMPARE_RATE_LIMIT_PER_MIN")
        if raw is not None and raw.strip() != "":
            try:
                return max(0, int(raw.strip()))
            except ValueError:
                return 0
        # Default 20 req/min per IP on public/Render deployments; disabled locally.
        return 20 if (self.is_render_deployment or self.read_only_public) else 0

    # Retrieval defaults
    dense_candidate_limit: int = 20
    sparse_candidate_limit: int = 20
    default_top_k: int = 5

    # SQL execution safety limits
    sql_max_rows: int = 500
    sql_timeout_seconds: float = 10.0

    @property
    def qdrant_api_key(self) -> str | None:
        """Optional Qdrant Cloud API key (never logged or returned by the API)."""
        key = os.getenv("QDRANT_API_KEY")
        return key.strip() if key and key.strip() else None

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
