"""V2 review improvements: normalization, outcomes, business rules, formatting,
benchmark metric math, safeguards, and the isolated Knowledge Studio V1->V2->V1 workflow."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from metricmind.business_rules import check_sql_rules, compare_outcomes, detect_metric
from metricmind.config import REPO_ROOT, get_settings
from metricmind.evaluation_v2 import _pct, knowledge_state, summarize_condition
from metricmind.formatting import (
    detect_unit,
    format_currency,
    format_difference,
    format_latency,
    format_tokens,
)
from metricmind.outcomes import OutcomeStatus, classify_outcome
from metricmind.query_normalizer import normalize_query
from metricmind.retrieval_queries import plan_retrieval_queries
from metricmind.temporal_context import build_temporal_context_prompt, get_temporal_coverage


# ---------------------------------------------------------------------------
# Query normalization
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "question,period,expected",
    [
        ("How many active customers did we have in November 2026?", "November 2026", "How many active customers did we have?"),
        ("What was net revenue in September 2026?", "September 2026", "What was net revenue?"),
        ("What was refund rate during January 2026?", "January 2026", "What was refund rate?"),
        ("How many customers signed up on November 30, 2026?", "2026-11-30", "How many customers signed up?"),
        ("How many external customers had subscription_status = 'past_due' on 2026-11-30?", "2026-11-30",
         "How many external customers had subscription_status = 'past_due'?"),
        ("Active customers in Q3 2026", "Q3 2026", "Active customers"),
        ("How many subscribed accounts stopped paying between October and November 2026?", "October to November 2026",
         "How many subscribed accounts stopped paying?"),
    ],
)
def test_normalizer_separates_reporting_periods(question, period, expected):
    n = normalize_query(question)
    assert n["was_normalized"] is True
    assert n["reporting_period"] == period
    assert n["normalized_query"] == expected
    assert n["original_question"] == question
    for key in ("start_date", "end_date_exclusive", "month_end", "preserved_temporal_terms"):
        assert key in n


def test_normalizer_month_boundaries():
    n = normalize_query("How many active customers did we have in November 2026?")
    assert (n["start_date"], n["end_date_exclusive"], n["month_end"]) == ("2026-11-01", "2026-12-01", "2026-11-30")
    q = normalize_query("What was churn in Q3 2026?")
    assert (q["start_date"], q["end_date_exclusive"], q["month_end"]) == ("2026-07-01", "2026-10-01", "2026-09-30")


@pytest.mark.parametrize(
    "question",
    [
        "How many active customers did we have in the last 30 days?",
        "What was rolling 90-day retention in Q3 2026?",
        "How many monthly active users in October 2026?",
        "What was our Monthly Recurring Revenue in November 2026?",
        "What was our annual recurring revenue in November 2026?",
        "What was year-over-year growth in December 2026?",
        "trials converted within 30 days in September 2026",
        "What was our monthly customer retention rate in November 2026?",
    ],
)
def test_normalizer_preserves_metric_defining_temporal_terms(question):
    n = normalize_query(question)
    for term in n["preserved_temporal_terms"]:
        assert term.lower() in n["normalized_query"].lower()
    assert n["preserved_temporal_terms"], "expected at least one preserved temporal term"


def test_normalizer_falls_back_when_uncertain():
    multi = normalize_query("Compare active customers in October 2026 vs November 2026")
    assert multi["was_normalized"] is False
    assert multi["normalized_query"] == multi["original_question"]
    short = normalize_query("Revenue as of 2026-11-30")
    assert short["was_normalized"] is False
    none = normalize_query("What percentage of trial users converted to paid plans?")
    assert none["was_normalized"] is False and none["reporting_period"] is None


def test_normalization_scope_metrics_only_by_default():
    plan = plan_retrieval_queries("How many active customers did we have in November 2026?", normalize=True)
    assert plan["metric_query"] == "How many active customers did we have?"
    assert plan["schema_query"] == "How many active customers did we have in November 2026?"
    assert plan["sql_query"] == plan["schema_query"]
    raw = plan_retrieval_queries("How many active customers did we have in November 2026?", normalize=False)
    assert raw["metric_query"] == "How many active customers did we have in November 2026?"
    assert raw["applied"] is False


def test_retrieval_compare_endpoint_normalization_toggle():
    from metricmind.main import app
    client = TestClient(app)
    q = "How many active customers did we have in November 2026?"
    raw = client.post("/api/retrieval/compare", json={"query": q, "top_k": 5}).json()
    norm = client.post("/api/retrieval/compare", json={"query": q, "top_k": 5, "normalize_query": True}).json()
    assert raw["normalization_applied"] is False
    assert norm["normalization_applied"] is True
    assert norm["retrieval_query"] == "How many active customers did we have?"
    assert norm["query"] == q
    assert norm["rank_changes"] and set(norm["rank_changes"]) == {"dense", "sparse", "hybrid"}
    for items in norm["rank_changes"].values():
        for it in items:
            assert it["change"] in {"improved", "degraded", "unchanged", "entered", "dropped"}


# ---------------------------------------------------------------------------
# Temporal context
# ---------------------------------------------------------------------------

def test_temporal_context_from_duckdb():
    cov = get_temporal_coverage()
    assert cov["start_date"] <= "2023-06-04" or cov["start_date"]
    assert cov["end_date"] == "2026-12-31"
    text = build_temporal_context_prompt()
    assert cov["start_date"] in text and cov["end_date"] in text
    assert "future" in text
    assert "outside the dataset coverage" in text


def test_shared_prompt_identical_temporal_context_for_all_conditions():
    from metricmind.prompts import build_user_prompt
    tc = build_temporal_context_prompt()
    a = build_user_prompt("Q?", "SCHEMA", temporal_context=tc, reporting_period="November 2026")
    b = build_user_prompt("Q?", "SCHEMA", retrieved_hits=[], temporal_context=tc, reporting_period="November 2026")
    assert tc in a and tc in b
    assert "Business Question:\nQ?" in a  # complete original question always passed


# ---------------------------------------------------------------------------
# Outcomes
# ---------------------------------------------------------------------------

def _exec(value, rows=None, success=True, error=None):
    rows = rows if rows is not None else [[value]]
    return {"success": success, "columns": ["v"], "rows": rows, "row_count": len(rows), "primary_value": value, "error": error}


def test_outcome_correct_and_incorrect():
    ok = classify_outcome(sql="SELECT 1", safety_passed=True, execution=_exec(6684), ground_truth_available=True, ground_truth_value=6684)
    assert ok["status"] == OutcomeStatus.CORRECT.value and ok["answer_correct"] is True
    bad = classify_outcome(sql="SELECT 1", safety_passed=True, execution=_exec(12286), ground_truth_available=True, ground_truth_value=6684)
    assert bad["status"] == OutcomeStatus.INCORRECT.value and bad["answer_correct"] is False
    assert "12286" in bad["failure_reason"]


def test_outcome_clarification_is_not_an_error():
    c = classify_outcome(needs_clarification=True, clarification_question="Which revenue?", sql="", ground_truth_available=True, ground_truth_value=1)
    assert c["status"] == OutcomeStatus.CLARIFICATION_REQUESTED.value
    assert c["clarification"] is True
    assert "None" not in (c["failure_reason"] or "")
    assert "clarification" in c["failure_reason"].lower()
    assert c["execution_attempted"] is False and c["validation_attempted"] is False


def test_outcome_error_types_have_specific_reasons():
    g = classify_outcome(generation_error="timeout", ground_truth_available=True, ground_truth_value=1)
    assert g["status"] == "GENERATION_ERROR" and "timeout" in g["failure_reason"]
    empty = classify_outcome(sql="", ground_truth_available=True, ground_truth_value=1)
    assert empty["status"] == "GENERATION_ERROR" and empty["failure_reason"]
    v = classify_outcome(sql="DROP TABLE x", safety_passed=False, safety_error="Only SELECT allowed", ground_truth_available=True, ground_truth_value=1)
    assert v["status"] == "VALIDATION_ERROR" and "Only SELECT allowed" in v["failure_reason"]
    e = classify_outcome(sql="SELECT bad", safety_passed=True, execution=_exec(None, rows=[], success=False, error="Binder Error: x"), ground_truth_available=True, ground_truth_value=1)
    assert e["status"] == "EXECUTION_ERROR" and "Binder Error" in e["failure_reason"]
    r = classify_outcome(retrieval_error="qdrant down", ground_truth_available=True, ground_truth_value=1)
    assert r["status"] == "RETRIEVAL_ERROR"
    for o in (g, empty, v, e, r):
        assert o["failure_reason"] and not o["failure_reason"].endswith("None")


def test_outcome_zero_and_null_are_valid_answers():
    z = classify_outcome(sql="SELECT 0", safety_passed=True, execution=_exec(0), ground_truth_available=True, ground_truth_value=0)
    assert z["status"] == "CORRECT"
    n = classify_outcome(sql="SELECT SUM(x)", safety_passed=True, execution=_exec(None, rows=[[None]]), ground_truth_available=True, ground_truth_value=None)
    assert n["status"] == "CORRECT"
    n2 = classify_outcome(sql="SELECT SUM(x)", safety_passed=True, execution=_exec(None, rows=[[None]]), ground_truth_available=True, ground_truth_value=5)
    assert n2["status"] == "INCORRECT"


def test_outcome_executed_without_ground_truth_is_unverified():
    u = classify_outcome(sql="SELECT 1", safety_passed=True, execution=_exec(42), ground_truth_available=False)
    assert u["status"] == "EXECUTED_UNVERIFIED"
    assert u["answer_correct"] is None


# ---------------------------------------------------------------------------
# Business rules (sqlglot)
# ---------------------------------------------------------------------------

AC_V1 = ("SELECT COUNT(DISTINCT customer_id) AS active_customers FROM customer_snapshot WHERE snapshot_date = DATE '2026-11-30' "
         "AND subscription_status = 'active' AND is_paid_plan = TRUE AND is_internal = FALSE")
AC_ACTIVITY = ("SELECT COUNT(DISTINCT customer_id) AS active_customers FROM customer_activity "
               "WHERE event_date >= '2026-11-01' AND event_date < '2026-12-01'")


def _statuses(res):
    return {r["rule_id"]: r["status"] for r in res["rules"]}


def test_business_rules_active_customers_v1():
    m = detect_metric("How many active customers did we have in November 2026?")
    assert m == {"metric_id": "active_customers", "version": 1}
    good = _statuses(check_sql_rules(AC_V1, m))
    assert all(v == "satisfied" for v in good.values()), good
    bad = _statuses(check_sql_rules(AC_ACTIVITY, m))
    assert bad["source_table"] == "conflicting"
    assert bad["paid_plan"] == "missing"


def test_business_rules_alias_cte_and_equivalent_boolean():
    m = {"metric_id": "active_customers", "version": 1}
    sql = ("WITH s AS (SELECT cs.customer_id FROM customer_snapshot cs WHERE cs.snapshot_date = '2026-11-30' "
           "AND cs.subscription_status = 'active' AND cs.is_paid_plan AND NOT cs.is_internal) "
           "SELECT COUNT(DISTINCT customer_id) FROM s")
    st = _statuses(check_sql_rules(sql, m))
    assert st["source_table"] == "satisfied"
    assert st["paid_plan"] == "satisfied"
    assert st["exclude_internal"] == "satisfied"


def test_business_rules_qualified_alias_and_conflict():
    m = {"metric_id": "net_revenue", "version": 1}
    sql = ("SELECT SUM(fr.net_recognized_amount) FROM finance_revenue AS fr "
           "WHERE fr.revenue_month = '2026-11-01' AND fr.recognition_status <> 'recognized' AND fr.is_internal = TRUE")
    st = _statuses(check_sql_rules(sql, m))
    assert st["source_table"] == "satisfied"
    assert st["net_amount"] == "satisfied"
    assert st["recognized_only"] == "conflicting"
    assert st["exclude_internal"] == "conflicting"


def test_business_rules_active_customers_v2_requires_activity():
    m = {"metric_id": "active_customers", "version": 2}
    st = _statuses(check_sql_rules(AC_V1, m))
    assert st["activity_30d"] == "missing"
    v2 = ("SELECT COUNT(DISTINCT cs.customer_id) FROM customer_snapshot cs JOIN customer_activity ca ON ca.customer_id = cs.customer_id "
          "WHERE cs.snapshot_date = DATE '2026-11-30' AND cs.subscription_status = 'active' AND cs.is_paid_plan = TRUE AND cs.is_internal = FALSE "
          "AND ca.event_type IN ('dashboard_view', 'query_run', 'report_export', 'api_call') "
          "AND ca.event_date > DATE '2026-11-30' - INTERVAL 29 DAY AND ca.event_date <= DATE '2026-11-30'")
    assert _statuses(check_sql_rules(v2, m))["activity_30d"] == "satisfied"


def test_business_rules_unknown_on_complex_or_unparseable():
    m = {"metric_id": "customer_churn", "version": 1}
    res = check_sql_rules("SELECT 1 FROM customer_snapshot UNION ALL SELECT 2 FROM customer_snapshot", m)
    assert res["rules"] == [] and "Could not verify" in res["note"]
    res2 = check_sql_rules("SELEC FROM WHERE ((", m)
    assert res2["rules"] == [] and res2["note"]
    assert check_sql_rules(None, m)["note"] == "No SQL was generated."


def test_business_rules_churn_trial_arppc():
    churn = ("WITH a AS (SELECT customer_id FROM customer_snapshot WHERE snapshot_date = '2026-09-30' AND subscription_status='active' AND is_paid_plan=TRUE AND is_internal=FALSE), "
             "b AS (SELECT customer_id FROM customer_snapshot WHERE snapshot_date = '2026-10-31' AND subscription_status='active' AND is_paid_plan=TRUE AND is_internal=FALSE) "
             "SELECT COUNT(*) FROM a WHERE customer_id NOT IN (SELECT customer_id FROM b)")
    assert all(v == "satisfied" for v in _statuses(check_sql_rules(churn, {"metric_id": "customer_churn", "version": 1})).values())
    trial = ("SELECT 100.0 * SUM(CASE WHEN converted_to_paid AND conversion_date <= trial_start_date + INTERVAL 30 DAY THEN 1 ELSE 0 END) / COUNT(*) "
             "FROM trial_users WHERE is_internal = FALSE AND trial_end_date <= DATE '2026-12-15'")
    assert all(v == "satisfied" for v in _statuses(check_sql_rules(trial, {"metric_id": "trial_conversion", "version": 1})).values())
    arppc = ("SELECT SUM(mrr_usd) / COUNT(DISTINCT customer_id) FROM customer_snapshot WHERE snapshot_date = '2026-11-30' "
             "AND subscription_status = 'active' AND is_paid_plan = TRUE AND is_internal = FALSE")
    assert all(v == "satisfied" for v in _statuses(check_sql_rules(arppc, {"metric_id": "average_revenue_per_paying_customer", "version": 1})).values())


@pytest.mark.parametrize(
    "std,mm,gt,case",
    [
        ("INCORRECT", "CORRECT", True, "A"),
        ("CORRECT", "CORRECT", True, "B"),
        ("INCORRECT", "INCORRECT", True, "C"),
        ("CLARIFICATION_REQUESTED", "CORRECT", True, "D"),
        ("CORRECT", "CLARIFICATION_REQUESTED", True, "E"),
        ("CLARIFICATION_REQUESTED", "CLARIFICATION_REQUESTED", True, "F"),
        ("EXECUTED_UNVERIFIED", "EXECUTED_UNVERIFIED", False, "G"),
        ("EXECUTION_ERROR", "CORRECT", True, "H"),
        ("CORRECT", "INCORRECT", True, "I"),
    ],
)
def test_comparison_cases_a_to_i(std, mm, gt, case):
    assert compare_outcomes({"status": std}, {"status": mm}, gt)["case"] == case


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------

def test_formatting_units_and_differences():
    assert format_currency(1176279.6800000002) == "$1,176,279.68"
    assert format_difference(54.18, 53.66, "percent")["absolute_formatted"] == "0.52 percentage points"
    assert format_difference(54.18, 53.66, "percent")["relative_pct"] is None
    assert format_difference(10, 0, "count")["relative_formatted"] == "N/A"
    assert format_latency(45.51) == "45.51 ms"
    assert format_latency(3240) == "3.24 s"
    assert format_tokens(2034) == "2,034"
    assert detect_unit(["trial_conversion_rate_pct"]) == "percent"
    assert detect_unit(["net_revenue_usd"]) == "currency"


# ---------------------------------------------------------------------------
# Benchmark metric math
# ---------------------------------------------------------------------------

def test_pct_denominator_and_na():
    assert _pct(16, 18)["display"] == "16/18 (88.9%)"
    assert _pct(0, 0)["display"] == "N/A"
    assert _pct(0, 0)["pct"] is None


def test_summarize_condition_counts_statuses():
    def row(status, **kw):
        base = {"status": status, "sql_generated": True, "clarification": status == "CLARIFICATION_REQUESTED",
                "execution_attempted": status in ("CORRECT", "INCORRECT"), "execution_success": status in ("CORRECT", "INCORRECT"),
                "validation_attempted": status in ("CORRECT", "INCORRECT")}
        base.update(kw)
        return {"eval_id": "q", "outcome": base, "retrieved_ids": [], "retrieved_documents": [], "retrieval_latency_ms": 0.0,
                "generation_latency_ms": 1.0, "sql_execution_latency_ms": 1.0, "total_latency_ms": 2.0, "input_tokens": 10, "output_tokens": 2}
    rows = [row("CORRECT"), row("INCORRECT"), row("CLARIFICATION_REQUESTED", sql_generated=False)]
    s = summarize_condition("A_schema_only", rows, {})
    assert s["end_to_end_accuracy"]["display"] == "1/3 (33.3%)"
    assert s["silent_wrong_answers"]["count"] == 1
    assert s["clarification_rate"]["display"] == "1/3 (33.3%)"
    assert s["conditional_execution_success"]["display"] == "2/2 (100.0%)"
    assert s["retrieval_recall_at_k"] is None


# ---------------------------------------------------------------------------
# Unsupported set & V1 artifact immutability
# ---------------------------------------------------------------------------

def test_unsupported_set_has_seven_questions_and_is_separate():
    from metricmind.evaluation import load_eval_questions
    from metricmind.evaluation_v2 import load_unsupported_questions
    u = load_unsupported_questions()
    assert len(u) == 7
    answerable = {q["question"].strip().lower() for q in load_eval_questions()}
    assert len(answerable) == 18
    assert not ({q["question"].strip().lower() for q in u} & answerable)


def test_v1_original_artifacts_unchanged():
    d = REPO_ROOT / "evaluation" / "results" / "v1_original"
    meta = json.loads((d / "metadata.json").read_text())
    assert meta["git_commit"] == "d91d2b01177f5a2d95dd66ef3a711a3f28977898"
    assert meta["knowledge_version"] == "e8f15abcabac"
    for name, digest in meta["files"].items():
        assert hashlib.sha256((d / name).read_bytes()).hexdigest() == digest


# ---------------------------------------------------------------------------
# Public demo safeguards
# ---------------------------------------------------------------------------

def test_admin_token_protects_writes(monkeypatch):
    from metricmind.main import app
    monkeypatch.setenv("METRICMIND_ADMIN_TOKEN", "test-presenter-token")
    client = TestClient(app)
    assert client.post("/api/knowledge/sync").status_code == 401
    assert client.post("/api/knowledge/restore-demo", headers={"X-Admin-Token": "wrong"}).status_code == 401
    assert client.post("/api/benchmarks/run?mode=full").status_code == 401
    ok = client.post("/api/knowledge/sync", headers={"X-Admin-Token": "test-presenter-token"})
    assert ok.status_code == 200
    assert "test-presenter-token" not in json.dumps(client.get("/api/health").json())
    assert client.get("/api/health").json()["admin_protection_enabled"] is True


def test_read_only_public_blocks_writes(monkeypatch):
    from metricmind.main import app
    monkeypatch.delenv("METRICMIND_ADMIN_TOKEN", raising=False)
    monkeypatch.setenv("METRICMIND_READ_ONLY_PUBLIC", "true")
    client = TestClient(app)
    assert client.post("/api/knowledge/restore-demo").status_code == 403


def test_replay_annotations_and_stale_label():
    from metricmind.analyst import list_replay_runs, load_replay_run
    items = list_replay_runs()
    assert items
    resp = load_replay_run(items[0]["filename"])
    assert resp.is_replay is True
    assert resp.why_answers_differ is not None
    assert resp.standard.outcome and resp.metricmind.outcome
    if not items[0]["version_matches_current"]:
        assert resp.replay_warning


# ---------------------------------------------------------------------------
# Knowledge Studio V1 -> V2 -> V1 isolated workflow
# ---------------------------------------------------------------------------

def _point_payload(document_id: str):
    from metricmind.qdrant_store import get_qdrant_client
    qc = get_qdrant_client()
    pts, _ = qc.scroll(collection_name=get_settings().qdrant_collection, limit=500, with_payload=True)
    for p in pts:
        if (p.payload or {}).get("document_id") == document_id:
            return p.payload
    return None


def test_knowledge_studio_v1_v2_v1_isolated_workflow():
    from metricmind.knowledge import ACTIVE_CUSTOMERS_V1_YAML, ACTIVE_CUSTOMERS_V2_YAML
    from metricmind.sql_executor import execute_validated_sql
    from metricmind.sync import restore_active_customers_v1, sync_knowledge

    settings = get_settings()
    target = settings.knowledge_dir / "metrics" / "active_customers.yml"
    original = target.read_text()
    v1_state = knowledge_state()
    assert v1_state["clean_v1"], v1_state
    try:
        # --- V1 baseline
        p1 = _point_payload("metric_active_customers")
        assert p1 and int(p1["version"]) == 1
        _, _, r1 = execute_validated_sql(
            "SELECT COUNT(DISTINCT customer_id) FROM customer_snapshot WHERE snapshot_date = DATE '2026-11-30' "
            "AND subscription_status = 'active' AND is_paid_plan = TRUE AND is_internal = FALSE")
        assert r1.primary_value == 6684

        # --- switch to V2 through the same code path as Knowledge Studio save
        target.write_text(ACTIVE_CUSTOMERS_V2_YAML.strip() + "\n")
        rep = sync_knowledge(recreate=False)
        assert rep.upserted_points >= 1
        assert rep.stale_invalidated >= 1
        assert "vq_active_customers_sep_2026" in rep.invalidated_queries
        p2 = _point_payload("metric_active_customers")
        assert int(p2["version"]) == 2
        assert p2["content_hash"] != p1["content_hash"]
        stale = _point_payload("vq_active_customers_sep_2026")
        assert stale["status"] == "stale"
        assert int(yaml.safe_load(target.read_text())["version"]) == 2

        # v2 ground truth: active paid external customers with qualifying activity in the prior 30 days
        from metricmind.knowledge import load_all_knowledge
        docs, _ = load_all_knowledge()
        v2_sql = [d for d in docs if d.document_type == "verified_sql" and "active_customers" in d.document_id and d.status == "active"]
        assert v2_sql, "expected a v2 verified SQL example"
        _, _, r2 = execute_validated_sql(
            "SELECT COUNT(DISTINCT cs.customer_id) FROM customer_snapshot cs WHERE cs.snapshot_date = DATE '2026-11-30' "
            "AND cs.subscription_status = 'active' AND cs.is_paid_plan = TRUE AND cs.is_internal = FALSE "
            "AND cs.customer_id IN (SELECT customer_id FROM customer_activity WHERE event_date > DATE '2026-11-30' - INTERVAL 30 DAY "
            "AND event_date <= DATE '2026-11-30' AND event_type IN ('dashboard_view','query_run','report_export','api_call'))")
        assert r2.success and r2.primary_value != 6684
    finally:
        restore_active_customers_v1()
        sync_knowledge(recreate=False)
        if target.read_text() != original:
            target.write_text(original)
            sync_knowledge(recreate=False)

    # --- clean V1 restored
    after = knowledge_state()
    assert after["clean_v1"], after
    assert after["knowledge_version"] == v1_state["knowledge_version"]
    p3 = _point_payload("metric_active_customers")
    assert int(p3["version"]) == 1
    assert _point_payload("vq_active_customers_sep_2026")["status"] == "active"
    assert ACTIVE_CUSTOMERS_V1_YAML.strip() == target.read_text().strip()
