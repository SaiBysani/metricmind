"""Explicit structured outcome classification for SQL generation results.

Every outcome is classified from explicit signals (LLM error, clarification flag,
validation result, execution result, ground-truth comparison) rather than inferred
from null values. A clarification request is never reported as an execution error,
and valid 0 / NULL answers are never treated as missing.
"""

from __future__ import annotations

from enum import Enum
from typing import Any



def _values_match(actual: Any, expected: Any, rel_tol: float = 0.005, abs_tol: float = 0.05) -> bool:
    if actual is None or expected is None:
        return False
    try:
        a = float(actual)
        e = float(expected)
        if abs(a - e) <= abs_tol:
            return True
        if e != 0 and abs(a - e) / abs(e) <= rel_tol:
            return True
        return False
    except (TypeError, ValueError):
        return str(actual).strip().lower() == str(expected).strip().lower()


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
) -> dict[str, Any]:
    sql_generated = bool(sql and sql.strip())
    validation_attempted = False
    execution_attempted = False
    execution_success = False
    answer_correct: bool | None = None
    actual_value: Any = None
    error: str | None = None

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
                    reason = "SQL executed successfully; no independent ground truth is available for this question."
                elif null_result:
                    if ground_truth_value is None:
                        status, answer_correct = OutcomeStatus.CORRECT, True
                        reason = "Query returned NULL/no rows, matching the ground truth."
                    else:
                        status, answer_correct = OutcomeStatus.INCORRECT, False
                        reason = f"Query returned NULL or no rows; ground truth is {ground_truth_value}."
                elif ground_truth_value is None:
                    status, answer_correct = OutcomeStatus.INCORRECT, False
                    reason = f"Query returned {actual_value}; ground truth is NULL."
                elif _values_match(actual_value, ground_truth_value):
                    status, answer_correct = OutcomeStatus.CORRECT, True
                    reason = "Executed result matches independent ground truth."
                else:
                    status, answer_correct = OutcomeStatus.INCORRECT, False
                    reason = f"Executed successfully but returned {actual_value}; ground truth is {ground_truth_value}."

    return {
        "status": status.value,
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


def classify_arm(arm: dict[str, Any], ground_truth_available: bool, ground_truth_value: Any = None) -> dict[str, Any]:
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
    )
