"""Reproducibility tests for the V2.1 benchmark runner (metricmind.run_v2).

No LLM calls are made: run_arm_once is replaced by a deterministic stub, and any
attempt to reach the real LLM client fails the test.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from metricmind import evaluation_v2 as ev
from metricmind import run_v2
from metricmind.config import get_settings

RESULTS = get_settings().evaluation_dir / "results"
HISTORICAL = [RESULTS / d for d in ev.HISTORICAL_RESULT_DIRS]
LEGACY_CHECKPOINT = RESULTS / "v2_corrected" / "checkpoint_full.json"


def _hash_tree(paths):
    out = {}
    for root in paths:
        for p in sorted(root.rglob("*")):
            if p.is_file():
                out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def _stub_row(cond, question, *args, **kwargs):
    return {
        "condition": cond,
        "question": question,
        "retrieved_ids": [],
        "retrieved_documents": [],
        "retrieval_latency_ms": 0.0,
        "outcome": {
            "status": "CORRECT", "match_type": "EXACT_MATCH", "sql_generated": True,
            "clarification": False, "execution_attempted": True, "execution_success": True,
            "validation_attempted": True, "actual_value": 1,
        },
        "sql": "SELECT 1",
        "cited_document_ids": [], "validated_citations": [],
        "input_tokens": 10, "output_tokens": 5,
        "generation_latency_ms": 1.0, "sql_execution_latency_ms": 1.0, "total_latency_ms": 2.0,
    }


@pytest.fixture
def stub_llm(monkeypatch, tmp_path):
    calls = []

    def arm(cond, question, *a, **k):
        calls.append((cond, question))
        return _stub_row(cond, question)

    def no_llm(*a, **k):
        raise AssertionError("real LLM call attempted in reproducibility test")

    monkeypatch.setattr(ev, "run_arm_once", arm)
    monkeypatch.setattr(ev, "generate_sql_structured", no_llm)
    runs = tmp_path / "runs"
    monkeypatch.setattr(ev, "runs_dir", lambda: runs)
    return calls, runs


def _run_dirs(runs: Path):
    return sorted(p for p in runs.iterdir() if p.is_dir()) if runs.exists() else []


def _payload(run_dir: Path):
    files = list(run_dir.glob("benchmark_*.json"))
    assert len(files) == 1, files
    return files[0], json.loads(files[0].read_text())


# ---------------------------------------------------------------------------
# Fresh execution path
# ---------------------------------------------------------------------------

def test_fresh_full_run_uses_v2_1_and_ignores_legacy_checkpoint(stub_llm):
    calls, runs = stub_llm
    assert LEGACY_CHECKPOINT.exists(), "precondition: committed legacy V2 checkpoint exists"
    before = _hash_tree(HISTORICAL)

    run_v2.main(["full"])

    dirs = _run_dirs(runs)
    assert len(dirs) == 1
    name, payload = _payload(dirs[0])
    assert name.name.startswith("benchmark_v2_1_full_")
    assert payload["eval_version"] == "v2_1"
    assert payload["resumed_from"] is None
    # Every one of the 8 x 18 rows was computed fresh by the current logic.
    assert len(calls) == 8 * 18
    rows = payload["llm_benchmark"]["per_question"]
    assert len(rows) == 144
    assert all(r["sql"] == "SELECT 1" for r in rows), "rows must come from the fresh stub, not a checkpoint"
    # The runner executes the current V2.1 evaluation logic (per-question temporal validation,
    # metric/unit-aware strict outcome classification).
    import inspect
    src = Path(ev.__file__).read_text().split("def run_arm_once")[1].split("\ndef ")[0]
    assert "validate_reporting_period" in src and "unit=unit" in src and "metric=metric" in src
    assert ev.EVAL_VERSION == "v2_1"
    # Historical artifacts untouched; legacy checkpoint not copied into the run dir.
    assert _hash_tree(HISTORICAL) == before
    ckpt = json.loads((dirs[0] / "checkpoint_full.json").read_text())
    assert ckpt["metadata"]["eval_version"] == "v2_1"


def test_fresh_run_ignores_checkpoint_left_in_its_own_output_dir(stub_llm, tmp_path):
    calls, _ = stub_llm
    from metricmind.evaluation import load_eval_questions
    qs = load_eval_questions()[:2]
    out = tmp_path / "explicit"
    out.mkdir()
    legacy = json.loads(LEGACY_CHECKPOINT.read_text())
    (out / "checkpoint_full.json").write_text(json.dumps(legacy))
    ev.run_llm_benchmark_v2(qs, ["A_schema_only"], tag="full", out_dir=out)
    assert len(calls) == 2


def test_default_output_never_lands_in_historical_dirs(stub_llm):
    _, runs = stub_llm
    run_v2.main(["smoke"])
    d = _run_dirs(runs)[0]
    assert not ev.is_historical_path(d)
    for h in HISTORICAL:
        with pytest.raises(ev.CheckpointError):
            ev.run_llm_benchmark_v2([], [], tag="full", out_dir=h)
        with pytest.raises(ev.CheckpointError):
            ev.save_json("x.json", {}, out_dir=h)


def test_two_fresh_runs_get_separate_directories(stub_llm):
    _, runs = stub_llm
    run_v2.main(["smoke"])
    run_v2.main(["smoke"])
    assert len(_run_dirs(runs)) == 2


# ---------------------------------------------------------------------------
# Checkpoint metadata
# ---------------------------------------------------------------------------

def test_checkpoint_metadata_contains_all_five_fields(stub_llm):
    _, runs = stub_llm
    run_v2.main(["smoke"])
    meta = json.loads((_run_dirs(runs)[0] / "checkpoint_smoke.json").read_text())["metadata"]
    assert meta["eval_version"] == "v2_1"
    assert meta["knowledge_version"] == ev.knowledge_state()["knowledge_version"]
    assert meta["model_config"]["model"] == get_settings().llm_model
    assert meta["model_config"]["temperature"] == 0.0
    assert meta["dataset_seed"] == get_settings().dataset_seed
    assert meta["prompt_config_sha256"]
    assert meta["prompt_config"]["system_prompt_sha256"]


def test_legacy_v2_checkpoint_has_no_metadata():
    raw = json.loads(LEGACY_CHECKPOINT.read_text())
    assert "metadata" not in raw and "rows" not in raw
    current = ev.checkpoint_metadata("full", [], [])
    rows, problems = ev.load_checkpoint(LEGACY_CHECKPOINT, current)
    assert rows == {}
    assert problems


# ---------------------------------------------------------------------------
# Resume behaviour
# ---------------------------------------------------------------------------

def _finished_run(runs: Path) -> Path:
    run_v2.main(["smoke"])
    return _run_dirs(runs)[-1]


def test_matching_checkpoint_is_reused_on_explicit_resume(stub_llm):
    calls, runs = stub_llm
    prev = _finished_run(runs)
    n_first = len(calls)
    assert n_first == 8 * 3
    run_v2.main(["smoke", "--resume", str(prev)])
    assert len(calls) == n_first, "compatible checkpoint rows should be reused, no new calls"
    new = _run_dirs(runs)[-1]
    assert new != prev
    _, payload = _payload(new)
    assert payload["resumed_from"] == str(prev)
    assert len(payload["llm_benchmark"]["per_question"]) == 24


def test_partial_matching_checkpoint_resumes_only_missing_rows(stub_llm):
    calls, runs = stub_llm
    prev = _finished_run(runs)
    ck = prev / "checkpoint_smoke.json"
    data = json.loads(ck.read_text())
    removed = list(data["rows"])[:5]
    for k in removed:
        del data["rows"][k]
    ck.write_text(json.dumps(data))
    before = len(calls)
    run_v2.main(["smoke", "--resume", str(ck)])
    assert len(calls) - before == 5


def _mutate(meta, field):
    if field == "eval_version":
        meta["eval_version"] = "v2_corrected"
    elif field == "knowledge_version":
        meta["knowledge_version"] = "0000deadbeef"
    elif field == "model_config":
        meta["model_config"] = dict(meta["model_config"], model="some-other-model")
    elif field == "model_temperature":
        meta["model_config"] = dict(meta["model_config"], temperature=0.7)
    elif field == "dataset_seed":
        meta["dataset_seed"] = 7
    elif field == "prompt_config":
        meta["prompt_config_sha256"] = "ffffffffffffffff"


@pytest.mark.parametrize("field", ["eval_version", "knowledge_version", "model_config", "model_temperature", "dataset_seed", "prompt_config"])
def test_resume_rejects_checkpoint_with_mismatched_field(stub_llm, field):
    calls, runs = stub_llm
    prev = _finished_run(runs)
    ck = prev / "checkpoint_smoke.json"
    data = json.loads(ck.read_text())
    _mutate(data["metadata"], field)
    ck.write_text(json.dumps(data))
    before = len(calls)
    with pytest.raises(SystemExit) as exc:
        run_v2.main(["smoke", "--resume", str(prev)])
    assert exc.value.code == 2
    assert len(calls) == before


@pytest.mark.parametrize("field", ["eval_version", "knowledge_version", "model_config", "dataset_seed", "prompt_config_sha256"])
def test_resume_rejects_checkpoint_missing_field(stub_llm, field):
    calls, runs = stub_llm
    prev = _finished_run(runs)
    ck = prev / "checkpoint_smoke.json"
    data = json.loads(ck.read_text())
    del data["metadata"][field]
    ck.write_text(json.dumps(data))
    before = len(calls)
    with pytest.raises(SystemExit):
        run_v2.main(["smoke", "--resume", str(prev)])
    assert len(calls) == before


def test_resume_rejects_legacy_v2_checkpoint_format(stub_llm, tmp_path):
    calls, runs = stub_llm
    legacy_copy = tmp_path / "legacy" / "checkpoint_smoke.json"
    legacy_copy.parent.mkdir()
    legacy_copy.write_text(LEGACY_CHECKPOINT.read_text())
    with pytest.raises(SystemExit):
        run_v2.main(["smoke", "--resume", str(legacy_copy)])
    assert calls == []


def test_resume_refuses_historical_artifact_path(stub_llm):
    calls, _ = stub_llm
    before = _hash_tree(HISTORICAL)
    with pytest.raises(SystemExit) as exc:
        run_v2.main(["full", "--resume", str(LEGACY_CHECKPOINT)])
    assert exc.value.code == 2
    assert calls == []
    assert _hash_tree(HISTORICAL) == before


def test_resume_missing_checkpoint_errors(stub_llm, tmp_path):
    calls, _ = stub_llm
    with pytest.raises(SystemExit):
        run_v2.main(["smoke", "--resume", str(tmp_path / "nope")])
    assert calls == []


def test_prompt_config_hash_changes_with_normalization_scope(monkeypatch):
    a = ev.checkpoint_metadata("full", [], [])["prompt_config_sha256"]
    monkeypatch.setenv("QUERY_NORMALIZATION_SCOPE", "all")
    b = ev.checkpoint_metadata("full", [], [])["prompt_config_sha256"]
    assert a != b


def test_checkpoint_mismatch_helper_reports_each_field():
    cur = ev.checkpoint_metadata("full", [], [])
    assert ev.checkpoint_mismatches(copy.deepcopy(cur), cur) == []
    for f in ev.CHECKPOINT_REQUIRED_FIELDS:
        m = copy.deepcopy(cur)
        m[f] = "different"
        assert any(p.startswith(f) for p in ev.checkpoint_mismatches(m, cur))
