"""Tests for evaluation calculations, ground truth execution, missing API key handling, and FastAPI endpoints."""

from __future__ import annotations

from fastapi.testclient import TestClient

from metricmind.evaluation import (
    compute_mrr,
    compute_recall_at_k,
    load_eval_questions,
    run_retrieval_benchmark,
)
from metricmind.main import app
from metricmind.sql_executor import execute_validated_sql


def test_all_ground_truth_eval_queries_execute():
    qs = load_eval_questions()
    assert len(qs) >= 15
    for q in qs:
        safe, err, res = execute_validated_sql(q["ground_truth_sql"])
        assert safe, f"Ground truth SQL blocked for {q['eval_id']}: {err}"
        assert res.success, f"Ground truth SQL failed for {q['eval_id']}: {res.error}"
        assert res.primary_value is not None


def test_recall_and_mrr_calculations():
    assert compute_recall_at_k(["a", "b", "c", "d", "e"], ["b", "e"], k=5) == 1.0
    assert compute_recall_at_k(["a", "b", "c", "d", "e"], ["b", "z"], k=5) == 0.5
    assert compute_mrr(["x", "b", "c"], ["b", "c"]) == 0.5
    assert compute_mrr(["x", "y"], ["b"]) == 0.0


def test_retrieval_benchmark_runs():
    res = run_retrieval_benchmark(load_eval_questions()[:5], top_k=5)
    assert len(res["summary"]) == 4
    filtered_hybrid = [r for r in res["summary"] if r["strategy"] == "hybrid_filtered"][0]
    assert filtered_hybrid["untrusted_leakage_pct"] == 0.0
    assert filtered_hybrid["recall_at_5"] > 0.0


def test_fastapi_endpoints():
    client = TestClient(app)
    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    body = r_health.json()
    assert body["qdrant_connected"] is True
    assert body["duckdb_ready"] is True
    assert body["indexed_documents"] >= 100

    r_ret = client.post(
        "/api/retrieval/compare",
        json={"query": "How many paying customers do we have?", "top_k": 5},
    )
    assert r_ret.status_code == 200
    assert len(r_ret.json()["hybrid_results"]) == 5

    r_docs = client.get("/api/knowledge/documents")
    assert r_docs.status_code == 200
    assert r_docs.json()["total"] >= 100

    r_code = client.get("/api/retrieval/code")
    assert r_code.status_code == 200
    assert "FusionQuery" in r_code.json()["code"]


def test_missing_api_key_handled_honestly(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    client = TestClient(app)
    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["llm_configured"] is False

    r_cmp = client.post("/api/compare", json={"question": "How many active customers did we have in November 2026?"})
    assert r_cmp.status_code == 200
    data = r_cmp.json()
    assert data["standard"]["llm_available"] is False
    assert data["metricmind"]["llm_available"] is False
    assert len(data["metricmind"]["retrieved_documents"]) > 0
