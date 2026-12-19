"""Comprehensive V2.1 regression tests for Items 1-5:
1. Deterministic temporal validation
2. Transparent metric-specific evaluation rules & Trial Conversion accuracy
3. Unified 10-case comparison insights (no contradictory explanations)
4. sqlglot AST business-rule verification (operators, NULL, negation, OR, numerator vs denominator)
5. Public demo safeguards (Render safe-by-default 403, presenter token 401/200, /api/compare rate limit 429)
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from metricmind.analyst import _run_single_arm
from metricmind.business_rules import (
    CONFLICTING,
    MISSING,
    SATISFIED,
    UNKNOWN,
    build_comparison_insight,
    check_sql_rules,
)
from metricmind.config import get_settings
from metricmind.main import app, reset_rate_limiter
from metricmind.outcomes import MatchType, classify_outcome, evaluate_answer_match
from metricmind.temporal_context import build_temporal_context_prompt, validate_reporting_period


# ---------------------------------------------------------------------------
# 1. Deterministic Temporal Validation
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "question,expected_start,expected_end_excl",
    [
        ("How many active customers did we have in September 2026?", "2026-09-01", "2026-10-01"),
        ("How many customers churned in October 2026?", "2026-10-01", "2026-11-01"),
        ("What was our net revenue in November 2026?", "2026-11-01", "2026-12-01"),
        ("What was our MRR in December 2026?", "2026-12-01", "2027-01-01"),
    ],
)
def test_temporal_validation_supported_months(question, expected_start, expected_end_excl):
    v = validate_reporting_period(question)
    assert v["requested_period_supported"] is True
    assert v["period_start"] == expected_start
    assert v["period_end_exclusive"] == expected_end_excl
    assert v["dataset_start"] == "2025-01-01"
    assert v["dataset_end"] == "2026-12-31"
    prompt = build_temporal_context_prompt(validation=v)
    assert "The requested reporting period has already been validated by the application." in prompt
    assert '"requested_period_supported": true' in prompt


def test_temporal_validation_outside_dataset():
    v = validate_reporting_period("How many active customers did we have in January 2030?")
    assert v["requested_period_supported"] is False
    assert v["period_start"] == "2030-01-01"
    assert v["period_end_exclusive"] == "2030-02-01"
    assert "outside" in v["reason"].lower()

    # Verify deterministic rejection in _run_single_arm without calling LLM
    arm = _run_single_arm(
        arm="standard",
        label="Standard",
        question="How many active customers did we have in January 2030?",
        physical_schema="schema",
        retrieved_hits=[],
        retrieval_latency_ms=0.0,
        retrieval_method=None,
        temporal_validation=v,
    )
    assert arm.needs_clarification is True
    assert arm.sql == ""
    assert "outside" in (arm.clarification_question or "").lower()
    assert "2025-01-01" in (arm.clarification_question or "")
    assert "2026-12-31" in (arm.clarification_question or "")


def test_temporal_validation_no_period_and_rolling_30d():
    v_none = validate_reporting_period("What percentage of trial users converted to paid plans?")
    assert v_none["requested_period"] is None
    assert v_none["requested_period_supported"] is None

    v_ambig = validate_reporting_period("What was our revenue?")
    assert v_ambig["requested_period"] is None
    assert v_ambig["requested_period_supported"] is None

    v_roll = validate_reporting_period("How many active customers had a rolling 30-day qualifying event?")
    assert v_roll["requested_period"] is None
    assert v_roll["requested_period_supported"] is None


# ---------------------------------------------------------------------------
# 2. Transparent Metric-Specific Evaluation Rules & Trial Conversion
# ---------------------------------------------------------------------------

def test_integer_count_exact_match_only():
    exact = evaluate_answer_match(708, 708, unit="count")
    assert exact["matched"] is True
    assert exact["match_type"] == MatchType.EXACT_MATCH.value

    off_by_one = evaluate_answer_match(707, 708, unit="count")
    assert off_by_one["matched"] is False
    assert off_by_one["match_type"] == MatchType.INCORRECT.value
    assert off_by_one["accepted_tolerance"] == 0.0


def test_currency_precision_and_float_noise():
    noise = evaluate_answer_match(24866.039999999986, 24866.04, unit="currency")
    assert noise["matched"] is True
    assert noise["match_type"] == MatchType.TOLERANCE_MATCH.value
    assert noise["accepted_tolerance"] == 0.01

    arppc_internal_bug = evaluate_answer_match(
        186.615283,
        187.08,
        unit="currency",
        metric={"metric_id": "average_revenue_per_paying_customer", "version": 1},
        sql="SELECT AVG(mrr_usd) FROM customer_snapshot WHERE snapshot_date = '2026-11-30' AND is_paid_plan = TRUE AND subscription_status = 'active'",
    )
    assert arppc_internal_bug["matched"] is False
    assert arppc_internal_bug["match_type"] == MatchType.SEMANTIC_MISMATCH.value


def test_trial_conversion_54_16_vs_54_18_rejected():
    bad_cutoff_sql = (
        "SELECT ROUND(100.0 * SUM(CASE WHEN converted_to_paid = TRUE "
        "AND conversion_date IS NOT NULL AND conversion_date <= trial_start_date + INTERVAL 30 DAY "
        "THEN 1 ELSE 0 END) / COUNT(*), 2) AS trial_conversion_rate_pct "
        "FROM trial_users WHERE is_internal = FALSE AND trial_end_date <= DATE '2026-12-14'"
    )
    ev = evaluate_answer_match(
        54.16,
        54.18,
        unit="percent",
        metric={"metric_id": "trial_conversion", "version": 1},
        sql=bad_cutoff_sql,
    )
    assert ev["matched"] is False
    assert ev["match_type"] == MatchType.SEMANTIC_MISMATCH.value
    assert ev["absolute_diff"] == pytest.approx(0.02, abs=1e-6)

    good = evaluate_answer_match(54.18, 54.18, unit="percent")
    assert good["matched"] is True
    assert good["match_type"] == MatchType.EXACT_MATCH.value


# ---------------------------------------------------------------------------
# 3. Unified 10-Case Comparison Insights (No Contradictions)
# ---------------------------------------------------------------------------

def _mk_outcome(status: str, val=None, match_type="EXACT_MATCH", cq=None, err=None, diff=0.0):
    return {
        "status": status,
        "match_type": match_type,
        "match_evaluation": (
            {"absolute_diff": diff, "tolerance_rule": "currency_2dp (abs_tol <= $0.01)"}
            if match_type == "TOLERANCE_MATCH"
            else None
        ),
        "actual_value": val,
        "clarification_question": cq,
        "failure_reason": err,
        "reason": err or "",
    }


def test_comparison_insights_all_10_cases():
    # 1. Both correct and equal (the exact past_due=708 bug!)
    c1 = build_comparison_insight(
        _mk_outcome("CORRECT", 708, "EXACT_MATCH"),
        _mk_outcome("CORRECT", 708, "EXACT_MATCH"),
        True,
        std_formatted="708",
        mm_formatted="708",
        gt_formatted="708",
        std_tables=["customer_snapshot"],
        mm_tables=["customer_snapshot"],
    )
    assert c1["outcome_kind"] == "both_correct_exact"
    assert "different answers" not in c1["summary"].lower()
    assert "708" in c1["summary"]

    # 2. Both correct within tolerance
    c2 = build_comparison_insight(
        _mk_outcome("CORRECT", 24866.03999, "TOLERANCE_MATCH", diff=0.00001),
        _mk_outcome("CORRECT", 24866.04, "EXACT_MATCH"),
        True,
        std_formatted="$24,866.04",
        mm_formatted="$24,866.04",
        gt_formatted="$24,866.04",
    )
    assert c2["outcome_kind"] == "both_correct_tolerance"
    assert "tolerance" in c2["headline"].lower()
    assert "difference:" in c2["summary"].lower()

    # 3. Both equal but incorrect
    c3 = build_comparison_insight(
        _mk_outcome("INCORRECT", 500, "INCORRECT"),
        _mk_outcome("INCORRECT", 500, "INCORRECT"),
        True,
        std_formatted="500",
        mm_formatted="500",
        gt_formatted="708",
    )
    assert c3["outcome_kind"] == "both_incorrect_equal"
    assert "same answer" in c3["headline"].lower()
    assert "different" not in c3["summary"].lower()

    # 4. Both different and incorrect
    c4 = build_comparison_insight(
        _mk_outcome("INCORRECT", 500, "INCORRECT"),
        _mk_outcome("INCORRECT", 600, "INCORRECT"),
        True,
        std_formatted="500",
        mm_formatted="600",
        gt_formatted="708",
    )
    assert c4["outcome_kind"] == "both_incorrect_different"
    assert "500" in c4["summary"] and "600" in c4["summary"]

    # 5. Only MetricMind correct
    c5 = build_comparison_insight(
        _mk_outcome("INCORRECT", 9164, "INCORRECT"),
        _mk_outcome("CORRECT", 6278, "EXACT_MATCH"),
        True,
        std_formatted="9,164",
        mm_formatted="6,278",
        gt_formatted="6,278",
    )
    assert c5["outcome_kind"] == "only_metricmind_correct"
    assert "MetricMind matched" in c5["headline"]

    # 6. Only baseline correct
    c6 = build_comparison_insight(
        _mk_outcome("CORRECT", 54.18, "EXACT_MATCH"),
        _mk_outcome("INCORRECT", 54.16, "SEMANTIC_MISMATCH"),
        True,
        std_formatted="54.18%",
        mm_formatted="54.16%",
        gt_formatted="54.18%",
    )
    assert c6["outcome_kind"] == "only_standard_correct"
    assert "schema-only analyst matched" in c6["headline"].lower()

    # 7. One analyst requests clarification
    c7 = build_comparison_insight(
        _mk_outcome("CLARIFICATION_REQUESTED", None, "UNVERIFIED", cq="Which revenue?"),
        _mk_outcome("CORRECT", 1176279.69, "EXACT_MATCH"),
        True,
        mm_formatted="$1,176,279.69",
    )
    assert c7["outcome_kind"] == "one_clarification"
    assert "requested clarification" in c7["headline"].lower()

    # 8. Both analysts request clarification
    c8 = build_comparison_insight(
        _mk_outcome("CLARIFICATION_REQUESTED", None, "UNVERIFIED", cq="Outside range"),
        _mk_outcome("CLARIFICATION_REQUESTED", None, "UNVERIFIED", cq="Outside range"),
        False,
    )
    assert c8["outcome_kind"] == "both_clarification"
    assert "Both analysts requested clarification" in c8["headline"]

    # 9. Execution error
    c9 = build_comparison_insight(
        _mk_outcome("EXECUTION_ERROR", None, "UNVERIFIED", err="column foo not found"),
        _mk_outcome("CORRECT", 708, "EXACT_MATCH"),
        True,
        mm_formatted="708",
    )
    assert c9["outcome_kind"] == "execution_error"
    assert "error occurred" in c9["headline"].lower()

    # 10. Ground truth unavailable (equal and different)
    c10_eq = build_comparison_insight(
        _mk_outcome("EXECUTED_UNVERIFIED", 42, "UNVERIFIED"),
        _mk_outcome("EXECUTED_UNVERIFIED", 42, "UNVERIFIED"),
        False,
        std_formatted="42",
        mm_formatted="42",
    )
    assert c10_eq["outcome_kind"] == "ground_truth_unavailable"
    assert "same result" in c10_eq["summary"].lower()

    c10_diff = build_comparison_insight(
        _mk_outcome("EXECUTED_UNVERIFIED", 42, "UNVERIFIED"),
        _mk_outcome("EXECUTED_UNVERIFIED", 99, "UNVERIFIED"),
        False,
        std_formatted="42",
        mm_formatted="99",
    )
    assert c10_diff["outcome_kind"] == "ground_truth_unavailable"
    assert "different results" in c10_diff["summary"].lower()


# ---------------------------------------------------------------------------
# 4. sqlglot Business Rule Verification
# ---------------------------------------------------------------------------

def _statuses(res: dict) -> dict[str, str]:
    return {r["rule_id"]: r["status"] for r in res["rules"]}


def test_trial_conversion_is_null_is_conflicting_not_satisfied():
    m = {"metric_id": "trial_conversion", "version": 1}
    sql_is_null = (
        "SELECT ROUND(100.0 * SUM(CASE WHEN converted_to_paid = TRUE "
        "AND conversion_date <= trial_start_date + INTERVAL 30 DAY THEN 1 ELSE 0 END) / COUNT(*), 2) "
        "FROM trial_users WHERE is_internal = FALSE AND trial_end_date IS NULL"
    )
    st = _statuses(check_sql_rules(sql_is_null, m))
    assert st["completed_trials"] == CONFLICTING

    sql_is_not_null = sql_is_null.replace("trial_end_date IS NULL", "trial_end_date IS NOT NULL")
    st2 = _statuses(check_sql_rules(sql_is_not_null, m))
    assert st2["completed_trials"] == UNKNOWN  # no 2026-12-15 cutoff verified

    sql_wrong_cutoff = sql_is_null.replace("trial_end_date IS NULL", "trial_end_date <= DATE '2026-12-14'")
    st3 = _statuses(check_sql_rules(sql_wrong_cutoff, m))
    assert st3["completed_trials"] == CONFLICTING

    sql_good = sql_is_null.replace("trial_end_date IS NULL", "trial_end_date <= DATE '2026-12-15'")
    st4 = _statuses(check_sql_rules(sql_good, m))
    assert st4["completed_trials"] == SATISFIED
    assert st4["conversion_flag"] == SATISFIED
    assert st4["window_30d"] == SATISFIED
    assert st4["exclude_internal"] == SATISFIED


def test_trial_conversion_inverted_window_and_denominator_filter():
    m = {"metric_id": "trial_conversion", "version": 1}
    sql_inverted = (
        "SELECT ROUND(100.0 * SUM(CASE WHEN converted_to_paid = TRUE "
        "AND conversion_date > trial_start_date + INTERVAL 30 DAY THEN 1 ELSE 0 END) / COUNT(*), 2) "
        "FROM trial_users WHERE is_internal = FALSE AND trial_end_date <= DATE '2026-12-15'"
    )
    st = _statuses(check_sql_rules(sql_inverted, m))
    assert st["window_30d"] == CONFLICTING

    sql_denom_filter = (
        "SELECT COUNT(*) FROM trial_users "
        "WHERE converted_to_paid = TRUE AND is_internal = FALSE AND trial_end_date <= DATE '2026-12-15'"
    )
    st2 = _statuses(check_sql_rules(sql_denom_filter, m))
    assert st2["conversion_flag"] == CONFLICTING


def test_or_context_returns_unknown_not_satisfied():
    m = {"metric_id": "active_customers", "version": 1}
    sql_or = (
        "SELECT COUNT(DISTINCT customer_id) FROM customer_snapshot "
        "WHERE snapshot_date = DATE '2026-11-30' "
        "AND (subscription_status = 'active' OR subscription_status = 'past_due') "
        "AND (is_paid_plan = TRUE OR is_internal = FALSE)"
    )
    st = _statuses(check_sql_rules(sql_or, m))
    assert st["active_status"] == UNKNOWN
    assert st["paid_plan"] == UNKNOWN
    assert st["exclude_internal"] == UNKNOWN
    assert st["month_end_snapshot"] == SATISFIED


def test_not_negation_and_non_month_end_snapshot():
    m = {"metric_id": "active_customers", "version": 1}
    sql_neg = (
        "SELECT COUNT(DISTINCT customer_id) FROM customer_snapshot "
        "WHERE snapshot_date = DATE '2026-11-15' "
        "AND NOT (subscription_status = 'active') "
        "AND is_paid_plan != TRUE AND NOT is_internal"
    )
    st = _statuses(check_sql_rules(sql_neg, m))
    assert st["month_end_snapshot"] == CONFLICTING
    assert st["active_status"] == CONFLICTING
    assert st["paid_plan"] == CONFLICTING
    assert st["exclude_internal"] == SATISFIED


# ---------------------------------------------------------------------------
# 5. Public Demo Safeguards (Isolated FastAPI TestClient)
# ---------------------------------------------------------------------------

def test_public_demo_read_only_blocks_all_write_and_benchmark_endpoints(monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.delenv("METRICMIND_READ_ONLY_PUBLIC", raising=False)
    monkeypatch.delenv("METRICMIND_ADMIN_TOKEN", raising=False)
    get_settings.cache_clear()
    try:
        client = TestClient(app)
        health = client.get("/api/health").json()
        assert health["read_only_public"] is True
        assert health["admin_protection_enabled"] is True
        assert health["demo_write_enabled"] is False

        assert client.put("/api/knowledge/metrics/active_customers", json={"yaml_content": "metric_id: active_customers"}).status_code == 403
        assert client.post("/api/knowledge/sync").status_code == 403
        assert client.post("/api/knowledge/restore-demo").status_code == 403
        assert client.post("/api/benchmarks/run?mode=retrieval").status_code == 403
        assert client.post("/api/benchmarks/run?mode=smoke").status_code == 403
        assert client.post("/api/benchmarks/run?mode=full").status_code == 403
        # Public read endpoints remain accessible
        assert client.get("/api/benchmarks/v2").status_code == 200
        assert client.get("/api/replays").status_code == 200
    finally:
        get_settings.cache_clear()


def test_presenter_token_unlocks_and_compare_rate_limiter_enforces_429(monkeypatch):
    monkeypatch.setenv("METRICMIND_ADMIN_TOKEN", "presenter-secret-test")
    monkeypatch.setenv("METRICMIND_COMPARE_RATE_LIMIT_PER_MIN", "2")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    get_settings.cache_clear()
    reset_rate_limiter()
    try:
        client = TestClient(app)
        assert client.post("/api/admin/verify").status_code == 401
        assert client.post("/api/admin/verify", headers={"X-Admin-Token": "wrong"}).status_code == 401
        assert client.post("/api/admin/verify", headers={"X-Admin-Token": "presenter-secret-test"}).status_code == 200

        # Anonymous /api/compare allowed up to limit (2), then 429 on 3rd
        r1 = client.post("/api/compare", json={"question": "What was our net revenue in November 2026?"})
        r2 = client.post("/api/compare", json={"question": "What was our net revenue in November 2026?"})
        r3 = client.post("/api/compare", json={"question": "What was our net revenue in November 2026?"})
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert r3.status_code == 429
        assert "Retry-After" in r3.headers

        # Presenter token bypasses public rate limit
        r4 = client.post(
            "/api/compare",
            json={"question": "What was our net revenue in November 2026?"},
            headers={"X-Admin-Token": "presenter-secret-test"},
        )
        assert r4.status_code == 200
    finally:
        reset_rate_limiter()
        get_settings.cache_clear()
