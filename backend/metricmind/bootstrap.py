"""Startup auto-bootstrap for fresh containers (Railway / Render + Qdrant Cloud).

On startup MetricMind ensures:
1. The DuckDB warehouse exists (generated deterministically from the fixed seed if missing).
2. The Qdrant collection exists and has points (created + indexed from Git knowledge if missing or empty).

Bootstrap runs in a background thread so the HTTP port opens immediately and platform
health checks on /api/health pass while data is being prepared. If Qdrant is temporarily
unreachable, the failure is logged clearly and retried a few times; the app never crashes.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

from metricmind.config import get_settings

logger = logging.getLogger("metricmind.bootstrap")

_state_lock = threading.Lock()
_state: dict[str, Any] = {
    "status": "not_started",  # not_started | running | ready | degraded | disabled
    "duckdb": "unknown",
    "qdrant": "unknown",
    "attempts": 0,
    "last_error": None,
}


def get_bootstrap_state() -> dict[str, Any]:
    with _state_lock:
        return dict(_state)


def _set_state(**kwargs: Any) -> None:
    with _state_lock:
        _state.update(kwargs)


def ensure_duckdb() -> str:
    settings = get_settings()
    if settings.duckdb_path.exists():
        _set_state(duckdb="ready")
        return "ready"
    from metricmind.generate_data import generate_warehouse

    logger.info("Bootstrap: DuckDB warehouse missing at %s; generating deterministic seed data...", settings.duckdb_path)
    t0 = time.perf_counter()
    counts = generate_warehouse(db_path=settings.duckdb_path)
    logger.info(
        "Bootstrap: generated DuckDB warehouse (%d tables, %s rows) in %.1fs",
        len(counts),
        f"{sum(counts.values()):,}",
        time.perf_counter() - t0,
    )
    _set_state(duckdb="generated")
    return "generated"


def ensure_qdrant_index() -> str:
    from metricmind.qdrant_store import get_qdrant_client
    from metricmind.sync import sync_knowledge

    settings = get_settings()
    qc = get_qdrant_client()
    collection = settings.qdrant_collection
    if qc.collection_exists(collection):
        points = int(qc.count(collection_name=collection, exact=True).count)
        if points > 0:
            logger.info("Bootstrap: Qdrant collection '%s' already indexed (%d points).", collection, points)
            _set_state(qdrant="ready")
            return "ready"
        logger.info("Bootstrap: Qdrant collection '%s' exists but is empty; indexing knowledge...", collection)
    else:
        logger.info("Bootstrap: Qdrant collection '%s' missing; creating and indexing knowledge...", collection)

    report = sync_knowledge(recreate=False)
    points = int(qc.count(collection_name=collection, exact=True).count)
    logger.info(
        "Bootstrap: indexed %d knowledge documents into '%s' (%d points, version %s).",
        report.total_loaded,
        collection,
        points,
        report.knowledge_version,
    )
    _set_state(qdrant="indexed")
    return "indexed"


def run_bootstrap(max_qdrant_attempts: int = 5, retry_delay_seconds: float = 6.0) -> dict[str, Any]:
    """Prepare DuckDB and Qdrant. Never raises; records outcome in bootstrap state."""
    _set_state(status="running", last_error=None)
    try:
        ensure_duckdb()
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("Bootstrap: DuckDB generation failed: %s", exc)
        _set_state(duckdb="failed", last_error=f"duckdb: {exc}")

    for attempt in range(1, max_qdrant_attempts + 1):
        _set_state(attempts=attempt)
        try:
            ensure_qdrant_index()
            break
        except Exception as exc:
            logger.warning(
                "Bootstrap: Qdrant not ready (attempt %d/%d): %s",
                attempt,
                max_qdrant_attempts,
                exc,
            )
            _set_state(qdrant="unreachable", last_error=f"qdrant: {exc}")
            if attempt < max_qdrant_attempts:
                time.sleep(retry_delay_seconds)

    state = get_bootstrap_state()
    if state["duckdb"] in ("ready", "generated") and state["qdrant"] in ("ready", "indexed"):
        _set_state(status="ready")
        logger.info("Bootstrap: complete; MetricMind is ready.")
    else:
        _set_state(status="degraded")
        logger.warning(
            "Bootstrap: finished in degraded state (duckdb=%s, qdrant=%s). "
            "Check QDRANT_URL / QDRANT_API_KEY, then call POST /api/knowledge/sync.",
            state["duckdb"],
            state["qdrant"],
        )
    return get_bootstrap_state()


def start_bootstrap_in_background() -> threading.Thread | None:
    settings = get_settings()
    if not settings.auto_bootstrap:
        _set_state(status="disabled")
        logger.info("Bootstrap: disabled via METRICMIND_AUTO_BOOTSTRAP.")
        return None
    thread = threading.Thread(target=run_bootstrap, name="metricmind-bootstrap", daemon=True)
    thread.start()
    return thread
