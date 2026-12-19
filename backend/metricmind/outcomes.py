"""Explicit structured outcome classification and metric-specific answer evaluation.

Every outcome is classified from explicit signals (LLM error, clarification flag,
validation result, execution result, ground-truth comparison) rather than inferred
from null values. A clarification request is never reported as an execution error,
and valid 0 / NULL answers are never treated as missing.

Evaluation rules (V2.1 transparent metric-specific tolerances):
- Integer counts: exact match required (abs_tol = 0).
- Currency: exact at 2-decimal currency precision (EXACT_MATCH if diff == 0;
  TOLERANCE_MATCH if 0 < abs_diff <= 0.01 for currency rounding / IEEE-754 noise).
- Percentages: exact at 2-decimal reporting precision (EXACT_MATCH if diff == 0;
  TOLERANCE_MATCH if 0 < abs_diff <= 0.005 pp for 2-decimal rounding / IEEE-754 noise).
- General floats: EXACT_MATCH if diff == 0; TOLERANCE_MATCH if 0 < abs_diff <= 0.005.
- Semantic mismatch: when a reliably established business-rule violation is detected
  (e.g., wrong trial completion cutoff date or missing internal-account exclusion),
  classify as SEMANTIC_MISMATCH even if the numbers are close.
"""

from __future__ import annotations

from enum import Enum
from typing import Any


class OutcomeStatus(str, Enum):
    CORRECT = "CORRECT"
    INCORRECT = "INCORRECT"
    CLARIFICATION_REQUESTED = "CLARIFICATION_REQUESTED"
    GENERATION_ERROR = "GENERATION_ERROR"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    EXECUTION_ERROR = "EXECUTION_ERROR"
    EXECUTED_UNVERIFIED = "EXECUTED_UNVERIFIED"
    RETRIEVAL_ERROR = "RETRIEVAL_ERROR"
    LLM_NOT_CONFIGURED = "LLM_NOT_CONFIGURED"


class MatchType(str, Enum):
    EXACT_MATCH = "EXACT_MATCH"
    TOLERANCE_MATCH = "TOLERANCE_MATCH"
    SEMANTIC_MISMATCH = "SEMANTIC_MISMATCH"
    INCORRECT = "INCORRECT"
    UNVERIFIED = "UNVERIFIED"


CURRENCY_METRICS = {
    "net_revenue",
    "gross_revenue",
    "mrr",
    "enterprise_mrr",
    "expansion_mrr",
    "deferred_revenue",
    "completed_refunds",
    "average_revenue_per_paying_customer",
    "arppc",
}

PERCENT_METRICS = {
    "trial_conversion",
    "refund_rate",
    "customer_retention",
    "retention_rate",
}

COUNT_METRICS = {
    "active_customers",
    "customer_churn",
    "mau",
    "paying_customers",
    "subscription_upgrades",
    "past_due_accounts",
}


def infer_evaluation_unit(
    expected: Any,
    *,
    unit: str | None = None,
    metric_id: str | None = None,
    columns: list[str] | None = None,
) -> str:
    """Infer the metric evaluation unit: 'count', 'currency', 'percent', or 'number'."""
    if unit in ("count", "currency", "percent", "number"):
        return unit
    if metric_id:
        mid = metric_id.lower()
        if mid in CURRENCY_METRICS:
            return "currency"
        if mid in PERCENT_METRICS:
            return "percent"
        if mid in COUNT_METRICS:
            return "count"
    if columns:
        joined = " ".join(c.lower() for c in columns)
        if any(k in joined for k in ("pct", "rate", "percent", "ratio")):
            return "percent"
        if any(k in joined for k in ("usd", "revenue", "mrr", "arr", "arppc", "refund", "amount", "dollars")):
            return "currency"
        if any(k in joined for k in ("count", "customers", "users", "churn", "upgrades", "accounts")):
            return "count"
    if isinstance(expected, int) and not isinstance(expected, bool):
        return "count"
    return "number"


def _detect_semantic_mismatch(
    sql: str | None,
    metric: dict[str, Any] | None,
) -> str | None:
    """Return a concise explanation if sqlglot reliably establishes a population/rule mismatch."""
    if not sql or not sql.strip() or not metric:
        return None
    try:
        from metricmind.business_rules import CONFLICTING, MISSING, check_sql_rules
        checked = check_sql_rules(sql, metric)
        rules = checked.get("rules") or []
        bad = [
            r for r in rules
            if r.get("status") in (CONFLICTING, MISSING)
            and r.get("rule_id") in ("completed_trials", "exclude_internal", "source_table", "window_30d", "recognized_only")
        ]
        if bad:
            parts = [
                f"{r['label']} ({r['status']}: {r.get('evidence') or 'missing'})"
                for r in bad[:2]
            ]
            return "Business-rule / population mismatch: " + "; ".join(parts)
    except Exception:
        return None
    return None


def evaluate_answer_match(
    actual: Any,
    expected: Any,
    *,
    unit: str | None = None,
    metric_id: str | None = None,
    metric: dict[str, Any] | None = None,
    columns: list[str] | None = None,
    sql: str | None = None,
) -> dict[str, Any]:
    """Compare actual vs expected using transparent metric-specific evaluation rules."""
    resolved_metric_id = metric_id or (metric.get("metric_id") if metric else None)
    eval_unit = infer_evaluation_unit(
        expected,
        unit=unit,
        metric_id=resolved_metric_id,
        columns=columns,
    )

    if actual is None and expected is None:
        return {
            "matched": True,
            "match_type": MatchType.EXACT_MATCH.value,
            "actual_value": actual,
            "expected_value": expected,
            "absolute_diff": 0.0,
            "relative_diff_pct": 0.0,
            "accepted_tolerance": 0.0,
            "tolerance_rule": "exact_null",
            "unit": eval_unit,
            "reason": "Both actual and ground truth are NULL/empty.",
        }

    if actual is None or expected is None:
        return {
            "matched": False,
            "match_type": MatchType.INCORRECT.value,
            "actual_value": actual,
            "expected_value": expected,
            "absolute_diff": None,
            "relative_diff_pct": None,
            "accepted_tolerance": 0.0,
            "tolerance_rule": f"{eval_unit}_non_null_required",
            "unit": eval_unit,
            "reason": f"Returned {actual}; ground truth is {expected}.",
        }

    try:
        a = float(actual)
        e = float(expected)
    except (TypeError, ValueError):
        eq = str(actual).strip().lower() == str(expected).strip().lower()
        return {
            "matched": eq,
            "match_type": MatchType.EXACT_MATCH.value if eq else MatchType.INCORRECT.value,
            "actual_value": actual,
            "expected_value": expected,
            "absolute_diff": None,
            "relative_diff_pct": None,
            "accepted_tolerance": 0.0,
            "tolerance_rule": "exact_string",
            "unit": "text",
            "reason": "Exact string match." if eq else f"Returned '{actual}'; ground truth is '{expected}'.",
        }

    abs_diff = abs(a - e)
    rel_diff_pct = (100.0 * abs_diff / abs(e)) if e != 0 else (0.0 if abs_diff == 0 else None)

    if eval_unit == "count":
        tol = 0.0
        tol_rule = "integer_exact (abs_tol = 0)"
    elif eval_unit == "currency":
        tol = 0.01
        tol_rule = "currency_2dp (abs_tol <= $0.01)"
    elif eval_unit == "percent":
        tol = 0.005
        tol_rule = "percent_2dp_rounding (abs_tol <= 0.005 pp)"
    else:
        tol = 0.005
        tol_rule = "numeric_rounding (abs_tol <= 0.005)"

    semantic_issue = _detect_semantic_mismatch(sql, metric)

    if abs_diff == 0.0:
        # Even if numbers happen to match identically, surface semantic mismatch only when
        # numbers actually differ or a conflicting business rule is unambiguously present.
        return {
            "matched": True,
            "match_type": MatchType.EXACT_MATCH.value,
            "actual_value": actual,
            "expected_value": expected,
            "absolute_diff": 0.0,
            "relative_diff_pct": 0.0,
            "accepted_tolerance": tol,
            "tolerance_rule": tol_rule,
            "unit": eval_unit,
            "reason": f"Exact match with ground truth ({expected}).",
        }

    if abs_diff <= tol:
        # If there is a reliably established population mismatch (not pure IEEE-754 float noise),
        # classify as SEMANTIC_MISMATCH rather than silently passing on tolerance.
        if semantic_issue and abs_diff > 1e-6:
            return {
                "matched": False,
                "match_type": MatchType.SEMANTIC_MISMATCH.value,
                "actual_value": actual,
                "expected_value": expected,
                "absolute_diff": round(abs_diff, 6),
                "relative_diff_pct": round(rel_diff_pct, 4) if rel_diff_pct is not None else None,
                "accepted_tolerance": tol,
                "tolerance_rule": tol_rule,
                "unit": eval_unit,
                "reason": f"Numerically within {tol_rule} (diff={abs_diff:.6g}), but rejected as semantic mismatch: {semantic_issue}",
            }
        noise_note = " (IEEE-754 floating-point noise)" if abs_diff <= 1e-6 else ""
        return {
            "matched": True,
            "match_type": MatchType.TOLERANCE_MATCH.value,
            "actual_value": actual,
            "expected_value": expected,
            "absolute_diff": abs_diff if abs_diff <= 1e-6 else round(abs_diff, 6),
            "relative_diff_pct": round(rel_diff_pct, 6) if rel_diff_pct is not None else None,
            "accepted_tolerance": tol,
            "tolerance_rule": tol_rule,
            "unit": eval_unit,
            "reason": (
                f"Matched within documented tolerance {tol_rule}: "
                f"actual={actual}, expected={expected}, diff={abs_diff:.6g}{noise_note}."
            ),
        }

    if semantic_issue:
        return {
            "matched": False,
            "match_type": MatchType.SEMANTIC_MISMATCH.value,
            "actual_value": actual,
            "expected_value": expected,
            "absolute_diff": round(abs_diff, 6),
            "relative_diff_pct": round(rel_diff_pct, 4) if rel_diff_pct is not None else None,
            "accepted_tolerance": tol,
            "tolerance_rule": tol_rule,
            "unit": eval_unit,
            "reason": (
                f"Returned {actual} vs ground truth {expected} (diff={abs_diff:.6g}, "
                f"exceeds {tol_rule}). {semantic_issue}"
            ),
        }

    return {
        "matched": False,
        "match_type": MatchType.INCORRECT.value,
        "actual_value": actual,
        "expected_value": expected,
        "absolute_diff": round(abs_diff, 6),
        "relative_diff_pct": round(rel_diff_pct, 4) if rel_diff_pct is not None else None,
        "accepted_tolerance": tol,
        "tolerance_rule": tol_rule,
        "unit": eval_unit,
        "reason": (
            f"Returned {actual}; ground truth is {expected} "
            f"(diff={abs_diff:.6g}, accepted tolerance: {tol_rule})."
        ),
    }


def _values_match(
    actual: Any,
    expected: Any,
    *,
    unit: str | None = None,
    metric_id: str | None = None,
    metric: dict[str, Any] | None = None,
    columns: list[str] | None = None,
    sql: str | None = None,
) -> bool:
    """Boolean wrapper around transparent metric-specific evaluation."""
    return bool(
        evaluate_answer_match(
            actual,
            expected,
            unit=unit,
            metric_id=metric_id,
            metric=metric,
            columns=columns,
            sql=sql,
        )["matched"]
    )


def _is_null_result(execution: dict[str, Any] | None) -> bool:
    if not execution:
        return False
    rows = execution.get("rows") or []
    if execution.get("row_count", len(rows)) == 0:
        return True
    if len(rows) == 1 and len(rows[0]) == 1 and rows[0][0] is None:
        return True
    return False


def classify_outcome(
    *,
    llm_available: bool = True,
    generation_error: str | None = None,
    retrieval_error: str | None = None,
    needs_clarification: bool = False,
    clarification_question: str | None = None,
    sql: str | None = None,
    safety_passed: bool | None = None,
    safety_error: str | None = None,
    execution: dict[str, Any] | None = None,
    ground_truth_available: bool = False,
    ground_truth_value: Any = None,
    unit: str | None = None,
    metric_id: str | None = None,
    metric: dict[str, Any] | None = None,
) -> dict[str, Any]:
    sql_generated = bool(sql and sql.strip())
    validation_attempted = False
    execution_attempted = False
    execution_success = False
    answer_correct: bool | None = None
    actual_value: Any = None
    error: str | None = None
    match_type: str = MatchType.UNVERIFIED.value
    match_evaluation: dict[str, Any] | None = None

    if not llm_available:
        status = OutcomeStatus.LLM_NOT_CONFIGURED
        reason = "LLM API key is not configured; no SQL was generated."
    elif retrieval_error:
        status = OutcomeStatus.RETRIEVAL_ERROR
        error = retrieval_error
        reason = f"Retrieval from Qdrant failed: {retrieval_error}"
    elif generation_error:
        status = OutcomeStatus.GENERATION_ERROR
        error = generation_error
        reason = f"The LLM call failed or returned unparseable output: {generation_error}"
    elif needs_clarification:
        status = OutcomeStatus.CLARIFICATION_REQUESTED
        reason = "The model requested clarification instead of generating SQL" + (
            f": {clarification_question}" if clarification_question else "."
        )
    elif not sql_generated:
        status = OutcomeStatus.GENERATION_ERROR
        reason = "The model returned neither SQL nor a clarification request."
    else:
        validation_attempted = True
        if safety_passed is False or safety_error:
            status = OutcomeStatus.VALIDATION_ERROR
            error = safety_error
            reason = f"SQL failed safety validation: {safety_error or 'unknown validation error'}"
        else:
            execution_attempted = execution is not None
            if execution is None:
                status = OutcomeStatus.EXECUTION_ERROR
                reason = "SQL passed validation but was not executed."
            elif not execution.get("success"):
                status = OutcomeStatus.EXECUTION_ERROR
                error = execution.get("error")
                reason = f"SQL failed during database execution: {error or 'unknown database error'}"
            else:
                execution_success = True
                actual_value = execution.get("primary_value")
                null_result = _is_null_result(execution)
                if null_result:
                    actual_value = None
                if not ground_truth_available:
                    status = OutcomeStatus.EXECUTED_UNVERIFIED
                    match_type = MatchType.UNVERIFIED.value
                    reason = "SQL executed successfully; no independent ground truth is available for this question."
                else:
                    cols = list(execution.get("columns") or [])
                    match_evaluation = evaluate_answer_match(
                        actual_value,
                        ground_truth_value,
                        unit=unit,
                        metric_id=metric_id,
                        metric=metric,
                        columns=cols,
                        sql=sql,
                    )
                    match_type = match_evaluation["match_type"]
                    if match_evaluation["matched"]:
                        status, answer_correct = OutcomeStatus.CORRECT, True
                        reason = match_evaluation["reason"]
                    else:
                        status, answer_correct = OutcomeStatus.INCORRECT, False
                        reason = match_evaluation["reason"]

    return {
        "status": status.value,
        "match_type": match_type,
        "match_evaluation": match_evaluation,
        "sql_generated": sql_generated,
        "validation_attempted": validation_attempted,
        "execution_attempted": execution_attempted,
        "execution_success": execution_success,
        "ground_truth_available": ground_truth_available,
        "answer_correct": answer_correct,
        "clarification": bool(needs_clarification),
        "clarification_question": clarification_question if needs_clarification else None,
        "error": error,
        "failure_reason": None if status in (OutcomeStatus.CORRECT, OutcomeStatus.EXECUTED_UNVERIFIED) else reason,
        "reason": reason,
        "actual_value": actual_value,
    }


def classify_arm(
    arm: dict[str, Any],
    ground_truth_available: bool,
    ground_truth_value: Any = None,
    *,
    unit: str | None = None,
    metric: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Classify a serialized AnalystArmResult."""
    err = arm.get("error")
    generation_error = None
    retrieval_error = None
    if err and arm.get("llm_available", True):
        if str(err).startswith("Retrieval"):
            retrieval_error = err
        else:
            generation_error = err
    return classify_outcome(
        llm_available=arm.get("llm_available", True),
        generation_error=generation_error,
        retrieval_error=retrieval_error,
        needs_clarification=bool(arm.get("needs_clarification")),
        clarification_question=arm.get("clarification_question"),
        sql=arm.get("sql"),
        safety_passed=arm.get("safety_passed"),
        safety_error=arm.get("safety_error"),
        execution=arm.get("execution"),
        ground_truth_available=ground_truth_available,
        ground_truth_value=ground_truth_value,
        unit=unit,
        metric=metric,
    )
