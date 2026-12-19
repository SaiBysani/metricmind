"""Tests for cloud deployment support: Qdrant API key, startup auto-bootstrap, tracked replays."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from metricmind import bootstrap, qdrant_store
from metricmind.config import Settings, get_settings


def test_qdrant_client_receives_api_key_when_set(monkeypatch):
    captured: dict[str, object] = {}

    def fake_client(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(qdrant_store, "QdrantClient", fake_client)

    monkeypatch.setenv("QDRANT_API_KEY", "test-cloud-key")
    qdrant_store.get_qdrant_client()
    assert captured.get("api_key") == "test-cloud-key"

    captured.clear()
    monkeypatch.delenv("QDRANT_API_KEY", raising=False)
    qdrant_store.get_qdrant_client()
    assert "api_key" not in captured


def test_settings_reads_qdrant_api_key(monkeypatch):
    monkeypatch.setenv("QDRANT_API_KEY", "  abc  ")
    assert Settings().qdrant_api_key == "abc"
    monkeypatch.setenv("QDRANT_API_KEY", "")
    assert Settings().qdrant_api_key is None


def test_bootstrap_generates_missing_duckdb_and_indexes_empty_qdrant(tmp_path: Path, monkeypatch):
    db = tmp_path / "fresh.duckdb"
    fresh = Settings().model_copy(update={"duckdb_path": db})
    monkeypatch.setattr(bootstrap, "get_settings", lambda: fresh)
    assert not db.exists()
    assert bootstrap.ensure_duckdb() == "generated"
    assert db.exists()
    assert bootstrap.ensure_duckdb() == "ready"

    # Live Qdrant on this box is already indexed -> bootstrap must be a no-op "ready".
    assert bootstrap.ensure_qdrant_index() == "ready"


def test_bootstrap_survives_unreachable_qdrant(monkeypatch):
    def boom():
        raise ConnectionError("simulated Qdrant outage")

    monkeypatch.setattr(bootstrap, "ensure_qdrant_index", boom)
    monkeypatch.setattr(bootstrap, "ensure_duckdb", lambda: "ready")
    state = bootstrap.run_bootstrap(max_qdrant_attempts=2, retry_delay_seconds=0.01)
    assert state["status"] == "degraded"
    assert state["qdrant"] == "unreachable"
    assert state["attempts"] == 2


def test_health_reports_bootstrap_and_replays_are_shipped():
    from metricmind.main import app

    with TestClient(app) as client:
        body = client.get("/api/health").json()
        assert "bootstrap" in body
        replays = client.get("/api/replays").json()["replays"]
    shipped = list((get_settings().repo_root / "data" / "replays").glob("*.json"))
    assert len(shipped) >= 5
    assert len(replays) >= 5
