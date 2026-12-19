"""Safe read-only DuckDB query executor with row limits and latency tracking."""

from __future__ import annotations

import math
import time
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from metricmind.config import get_settings
from metricmind.database import get_readonly_connection
from metricmind.schemas import ExecutionResult
from metricmind.sql_validator import SQLValidationError, validate_sql


def _serialize_val(v: Any) -> Any:
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    return v


def _format_primary_answer(columns: list[str], rows: list[list[Any]]) -> tuple[Any, str]:
    if not rows:
        return None, "No rows returned"
    if len(rows) == 1 and len(columns) == 1:
        val = rows[0][0]
        if val is None:
            return None, "NULL"
        col_lower = columns[0].lower()
        if isinstance(val, (int, float)):
            if any(tok in col_lower for tok in ["pct", "percent", "rate", "share"]):
                return val, f"{val:,.2f}%"
            if any(tok in col_lower for tok in ["usd", "revenue", "mrr", "arr", "amount", "arppc", "arpu", "volume", "refund"]):
                return val, f"${val:,.2f}"
            if isinstance(val, int) or float(val).is_integer():
                return int(val), f"{int(val):,d}"
            return round(float(val), 2), f"{val:,.2f}"
        return val, str(val)
    # Multi-row or multi-column result: return compact summary
    first_val = rows[0][0]
    return first_val, f"{len(rows)} rows x {len(columns)} cols"


def execute_validated_sql(
    sql: str,
    db_path: Path | None = None,
    max_rows: int | None = None,
) -> tuple[bool, str | None, ExecutionResult]:
    """Validate SQL via sqlglot AST and execute safely against read-only DuckDB."""
    settings = get_settings()
    row_limit = max_rows or settings.sql_max_rows

    try:
        safe_sql = validate_sql(sql)
    except SQLValidationError as exc:
        return (
            False,
            str(exc),
            ExecutionResult(success=False, error=f"Safety validation blocked query: {exc}"),
        )

    con = get_readonly_connection(db_path)
    t0 = time.perf_counter()
    try:
        cursor = con.execute(safe_sql)
        columns = [desc[0] for desc in (cursor.description or [])]
        raw_rows = cursor.fetchmany(row_limit + 1)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        truncated = len(raw_rows) > row_limit
        if truncated:
            raw_rows = raw_rows[:row_limit]

        rows = [[_serialize_val(cell) for cell in r] for r in raw_rows]
        primary_val, formatted = _format_primary_answer(columns, rows)
        return (
            True,
            None,
            ExecutionResult(
                success=True,
                columns=columns,
                rows=rows,
                row_count=len(rows),
                truncated=truncated,
                primary_value=primary_val,
                formatted_answer=formatted,
                execution_time_ms=elapsed_ms,
            ),
        )
    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return (
            True,
            None,
            ExecutionResult(
                success=False,
                execution_time_ms=elapsed_ms,
                error=str(exc),
            ),
        )
    finally:
        con.close()
