"""FastAPI application for MetricMind."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
import hmac
import time
from collections import defaultdict, deque
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from metricmind.analyst import compare_analysts, list_replay_runs, load_replay_run
from metricmind.bootstrap import get_bootstrap_state, start_bootstrap_in_background
from metricmind.config import get_settings
from metricmind.database import get_table_row_counts
from metricmind.embeddings import get_embedding_service
from metricmind.evaluation import (
    build_ground_truth_lookup,
    execute_and_save_benchmark,
    load_eval_questions,
    load_latest_benchmark,
)
from metricmind.knowledge import (
    ACTIVE_CUSTOMERS_V1_YAML,
    ACTIVE_CUSTOMERS_V2_YAML,
    compute_knowledge_version,
    load_all_knowledge,
    validate_metric_yaml,
)
from metricmind.qdrant_store import get_collection_stats
from metricmind.retrieval import HYBRID_CODE_SNIPPET, compare_retrieval_methods
from metricmind.schemas import (
    CompareRequest,
    CompareResponse,
    MetricUpdateRequest,
    RetrievalCompareRequest,
    RetrievalCompareResponse,
    RetrievalFilter,
    SyncReport,
)
from metricmind.sync import restore_active_customers_v1, sync_knowledge

logging.basicConfig(level=logging.INFO, format="%(levelname)s [%(name)s] %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Generates DuckDB if missing and indexes Qdrant if the collection is missing/empty.
    # Runs in the background and never raises, so startup is not blocked by Qdrant.
    start_bootstrap_in_background()
    yield


app = FastAPI(
    lifespan=lifespan,
    title="MetricMind API",
    description="Business-aware AI analytics powered by Qdrant hybrid retrieval",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:8000", "http://127.0.0.1:8000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_GT_LOOKUP: dict[str, tuple[Any, str]] = {}


def _get_gt_lookup() -> dict[str, tuple[Any, str]]:
    global _GT_LOOKUP
    if not _GT_LOOKUP:
        try:
            _GT_LOOKUP = build_ground_truth_lookup()
        except Exception:
            _GT_LOOKUP = {}
    return _GT_LOOKUP


def _admin_required() -> bool:
    settings = get_settings()
    return bool(settings.admin_token) or settings.read_only_public


def require_admin(x_admin_token: str | None = Header(default=None, alias="X-Admin-Token")) -> None:
    """Protect write endpoints and paid benchmark runs on public deployments.

    - METRICMIND_ADMIN_TOKEN set: requests must send a matching X-Admin-Token header.
    - METRICMIND_READ_ONLY_PUBLIC=true without a token: writes are disabled entirely.
    - Neither set (local development / presenter laptop): writes are allowed.
    The token value is never returned by any endpoint.
    """
    settings = get_settings()
    token = settings.admin_token
    if token:
        if x_admin_token and hmac.compare_digest(x_admin_token, token):
            return
        raise HTTPException(status_code=401, detail="Presenter token required for this action on the public demo.")
    if settings.read_only_public:
        raise HTTPException(status_code=403, detail="This public demo is read-only; write actions are disabled.")


_COMPARE_RATE_BUCKETS: dict[str, deque[float]] = defaultdict(deque)


def reset_rate_limiter() -> None:
    """Clear in-memory rate-limit state (used by automated tests)."""
    _COMPARE_RATE_BUCKETS.clear()


def _enforce_compare_rate_limit(request: Request, x_admin_token: str | None) -> None:
    settings = get_settings()
    limit = settings.compare_rate_limit_per_min
    if limit <= 0:
        return
    # Presenter with valid admin token bypasses public rate limit.
    if settings.admin_token and x_admin_token and hmac.compare_digest(x_admin_token, settings.admin_token):
        return
    forwarded = request.headers.get("x-forwarded-for", "")
    client_ip = (forwarded.split(",")[0].strip() if forwarded else None) or (request.client.host if request.client else "unknown")
    now = time.monotonic()
    bucket = _COMPARE_RATE_BUCKETS[client_ip]
    cutoff = now - 60.0
    while bucket and bucket[0] < cutoff:
        bucket.popleft()
    if len(bucket) >= limit:
        retry_after = max(1, int(60 - (now - bucket[0])))
        raise HTTPException(
            status_code=429,
            detail=f"Public demo rate limit reached ({limit} comparisons/minute). Please retry in {retry_after}s.",
            headers={"Retry-After": str(retry_after)},
        )
    bucket.append(now)


@app.get("/api/health")
def health_check() -> dict[str, Any]:
    """Verify real connectivity across Qdrant, DuckDB, FastEmbed, and LLM config."""
    settings = get_settings()
    qdrant_stats = get_collection_stats()

    duckdb_ready = False
    table_count = 0
    total_rows = 0
    try:
        counts = get_table_row_counts()
        duckdb_ready = len(counts) > 0
        table_count = len(counts)
        total_rows = sum(counts.values())
    except Exception:
        duckdb_ready = False

    embedder_loaded = False
    try:
        get_embedding_service()
        embedder_loaded = True
    except Exception:
        embedder_loaded = False

    docs, invalidated = load_all_knowledge()
    k_ver = compute_knowledge_version(docs)

    return {
        "qdrant_connected": qdrant_stats["connected"],
        "qdrant_collection": qdrant_stats["collection"],
        "indexed_documents": qdrant_stats["points_count"],
        "duckdb_ready": duckdb_ready,
        "physical_tables": table_count,
        "total_warehouse_rows": total_rows,
        "embedding_model_loaded": embedder_loaded,
        "dense_model": settings.dense_model_name,
        "sparse_model": settings.sparse_model_name,
        "llm_configured": settings.llm_configured,
        "llm_model": settings.llm_model if settings.llm_configured else "Not configured",
        "knowledge_version": k_ver,
        "bootstrap": get_bootstrap_state(),
        "active_verified_docs": sum(1 for d in docs if d.verified and d.status == "active"),
        "stale_docs": len(invalidated),
        "admin_protection_enabled": _admin_required(),
        "read_only_public": settings.read_only_public and not settings.admin_token,
        "demo_write_enabled": not _admin_required(),
        "compare_rate_limit_per_min": settings.compare_rate_limit_per_min,
        "query_normalization_enabled": settings.enable_query_normalization,
        "query_normalization_scope": settings.normalization_scope,
        "dataset_temporal_coverage": _temporal_coverage_safe(),
    }


def _temporal_coverage_safe() -> dict[str, Any] | None:
    try:
        from metricmind.temporal_context import get_temporal_coverage
        return get_temporal_coverage()
    except Exception:
        return None


@app.post("/api/compare", response_model=CompareResponse)
def api_compare(
    req: CompareRequest,
    request: Request,
    x_admin_token: str | None = Header(default=None, alias="X-Admin-Token"),
) -> CompareResponse:
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="Question cannot be empty.")
    _enforce_compare_rate_limit(request, x_admin_token)
    return compare_analysts(
        question=req.question.strip(),
        top_k=req.top_k,
        save_replay=req.save_replay,
        ground_truth_lookup=_get_gt_lookup(),
        normalize=req.normalize_query,
    )


@app.post("/api/retrieval/compare", response_model=RetrievalCompareResponse)
def api_retrieval_compare(req: RetrievalCompareRequest) -> RetrievalCompareResponse:
    if not req.query.strip():
        raise HTTPException(status_code=400, detail="Query cannot be empty.")
    flt = RetrievalFilter(
        verified_only=req.verified_only,
        active_only=req.active_only,
        team=req.team or None,
        document_types=[req.document_type] if req.document_type else None,
    )
    from metricmind.query_normalizer import normalize_query

    raw_query = req.query.strip()
    qu = normalize_query(raw_query)
    kwargs = dict(flt=flt, top_k=req.top_k, dense_limit=req.dense_limit, sparse_limit=req.sparse_limit)
    raw_resp = compare_retrieval_methods(query=raw_query, **kwargs)
    use_norm = bool(req.normalize_query and qu["was_normalized"])
    resp = compare_retrieval_methods(query=qu["normalized_query"], **kwargs) if use_norm else raw_resp
    resp.query = raw_query
    resp.retrieval_query = qu["normalized_query"] if use_norm else raw_query
    resp.query_understanding = qu
    resp.normalization_applied = use_norm
    if qu["was_normalized"]:
        resp.raw_results = {
            "dense": raw_resp.dense_results,
            "sparse": raw_resp.sparse_results,
            "hybrid": raw_resp.hybrid_results,
        }
        changes: dict[str, list[dict[str, Any]]] = {}
        for key, raw_hits, new_hits in (
            ("dense", raw_resp.dense_results, resp.dense_results),
            ("sparse", raw_resp.sparse_results, resp.sparse_results),
            ("hybrid", raw_resp.hybrid_results, resp.hybrid_results),
        ):
            raw_rank = {h.document_id: h.rank for h in raw_hits}
            new_rank = {h.document_id: h.rank for h in new_hits}
            items = []
            for doc_id in list(dict.fromkeys(list(new_rank) + list(raw_rank))):
                rr, nr = raw_rank.get(doc_id), new_rank.get(doc_id)
                if rr == nr:
                    change = "unchanged"
                elif rr is None:
                    change = "entered"
                elif nr is None:
                    change = "dropped"
                else:
                    change = "improved" if nr < rr else "degraded"
                items.append({"document_id": doc_id, "raw_rank": rr, "normalized_rank": nr, "change": change})
            changes[key] = items
        resp.rank_changes = changes
    return resp


@app.get("/api/retrieval/code")
def api_retrieval_code() -> dict[str, str]:
    return {"language": "python", "code": HYBRID_CODE_SNIPPET}


@app.get("/api/knowledge/documents")
def api_knowledge_documents() -> dict[str, Any]:
    docs, invalidated = load_all_knowledge()
    k_ver = compute_knowledge_version(docs)
    return {
        "knowledge_version": k_ver,
        "total": len(docs),
        "invalidated_queries": invalidated,
        "documents": [
            {
                "document_id": d.document_id,
                "document_type": d.document_type,
                "title": d.title,
                "owner": d.owner,
                "team": d.team,
                "domain": d.domain,
                "verified": d.verified,
                "status": d.status,
                "version": d.version,
                "source_file": d.source_file,
                "content_hash": d.content_hash,
                "referenced_tables": d.referenced_tables,
                "referenced_metrics": d.referenced_metrics,
                "stale_reason": d.stale_reason,
                "content": d.content,
            }
            for d in docs
        ],
    }


@app.get("/api/knowledge/metrics/active_customers")
def api_get_active_customers_yaml() -> dict[str, Any]:
    settings = get_settings()
    path = settings.knowledge_dir / "metrics" / "active_customers.yml"
    return {
        "source_file": "knowledge/metrics/active_customers.yml",
        "yaml_content": path.read_text(),
        "v1_preset": ACTIVE_CUSTOMERS_V1_YAML,
        "v2_preset": ACTIVE_CUSTOMERS_V2_YAML,
    }


@app.put("/api/knowledge/metrics/active_customers", response_model=SyncReport)
def api_update_active_customers(req: MetricUpdateRequest, _: None = Depends(require_admin)) -> SyncReport:
    settings = get_settings()
    try:
        parsed = validate_metric_yaml(req.yaml_content)
        if parsed.get("metric_id") != "active_customers":
            raise ValueError("Controlled demo editor only supports metric_id: active_customers.")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    target = settings.knowledge_dir / "metrics" / "active_customers.yml"
    target.write_text(req.yaml_content.strip() + "\n")
    report = sync_knowledge(recreate=False)
    report.steps.insert(0, "Definition updated in knowledge/metrics/active_customers.yml")
    return report


@app.post("/api/knowledge/sync", response_model=SyncReport)
def api_sync_knowledge(_: None = Depends(require_admin)) -> SyncReport:
    return sync_knowledge(recreate=False)


@app.post("/api/knowledge/restore-demo", response_model=SyncReport)
def api_restore_demo(_: None = Depends(require_admin)) -> SyncReport:
    restore_active_customers_v1()
    report = sync_knowledge(recreate=False)
    report.steps.insert(0, "Restored active_customers.yml to Version 1")
    return report


@app.get("/api/benchmarks/latest")
def api_benchmarks_latest() -> dict[str, Any]:
    latest = load_latest_benchmark()
    if latest is None:
        latest = execute_and_save_benchmark(mode="retrieval")
    return latest


@app.post("/api/benchmarks/run")
def api_benchmarks_run(mode: str = "retrieval", _: None = Depends(require_admin)) -> dict[str, Any]:
    if mode not in ("retrieval", "smoke", "full"):
        raise HTTPException(status_code=400, detail="mode must be 'retrieval', 'smoke', or 'full'")
    return execute_and_save_benchmark(mode=mode)


@app.post("/api/admin/verify")
def api_admin_verify(_: None = Depends(require_admin)) -> dict[str, Any]:
    """Presenter unlock check. Returns ok only when the supplied token is accepted."""
    return {"ok": True, "protection_enabled": _admin_required()}


@app.get("/api/benchmarks/v2")
def api_benchmarks_v2() -> dict[str, Any]:
    """Latest V2 corrected benchmark plus V1 original summary, retrieval and temporal robustness results."""
    from metricmind.benchmark_views import build_v2_view
    return build_v2_view()


@app.get("/api/query/normalize")
def api_query_normalize(q: str) -> dict[str, Any]:
    from metricmind.query_normalizer import normalize_query
    return normalize_query(q)


@app.get("/api/benchmarks/questions")
def api_benchmarks_questions() -> dict[str, Any]:
    return {"questions": load_eval_questions()}


@app.get("/api/replays")
def api_list_replays() -> dict[str, Any]:
    return {"replays": list_replay_runs()}


@app.get("/api/replays/{filename}", response_model=CompareResponse)
def api_get_replay(filename: str) -> CompareResponse:
    try:
        return load_replay_run(filename)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# Serve built React frontend if frontend/dist exists
_FRONTEND_DIST = get_settings().repo_root / "frontend" / "dist"
if _FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=_FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str) -> FileResponse:
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found")
        candidate = _FRONTEND_DIST / full_path
        if candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(_FRONTEND_DIST / "index.html")
