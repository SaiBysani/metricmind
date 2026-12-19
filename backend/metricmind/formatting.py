"""Consistent number, unit, and latency formatting helpers."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any


def _round(value: float, places: int) -> Decimal:
    q = Decimal(1).scaleb(-places)
    return Decimal(str(value)).quantize(q, rounding=ROUND_HALF_UP)


def format_count(value: Any) -> str:
    return f"{int(round(float(value))):,d}"


def format_currency(value: Any) -> str:
    v = _round(float(value), 2)
    sign = "-" if v < 0 else ""
    return f"{sign}${abs(v):,.2f}"


def format_percent(value: Any) -> str:
    return f"{_round(float(value), 2):,.2f}%"


def format_number(value: Any) -> str:
    f = float(value)
    if f.is_integer():
        return f"{int(f):,d}"
    return f"{_round(f, 2):,.2f}"


def detect_unit(columns: list[str], metric_id: str | None = None) -> str:
    """Return 'percent', 'currency', 'count', or 'number'."""
    text = " ".join(columns).lower() + " " + (metric_id or "").lower()
    if any(t in text for t in ["pct", "percent", "rate", "share", "conversion", "retention"]):
        return "percent"
    if any(t in text for t in ["usd", "revenue", "mrr", "arr", "amount", "arppc", "arpu", "refund", "volume", "balance"]):
        return "currency"
    if any(t in text for t in ["count", "customers", "users", "accounts", "upgrades", "signups", "churned"]):
        return "count"
    return "number"


def format_value(value: Any, unit: str) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return str(value)
    try:
        if unit == "percent":
            return format_percent(value)
        if unit == "currency":
            return format_currency(value)
        if unit == "count":
            return format_count(value)
        return format_number(value)
    except (TypeError, ValueError):
        return str(value)


def format_difference(a: Any, b: Any, unit: str) -> dict[str, Any]:
    """Absolute difference between two answers; relative % only for non-rate units.

    For percentages the difference is expressed in percentage points, never as a relative %.
    """
    try:
        fa, fb = float(a), float(b)
    except (TypeError, ValueError):
        return {"absolute": None, "absolute_formatted": "N/A", "relative_pct": None, "relative_formatted": "N/A", "unit": unit}
    diff = abs(fa - fb)
    if unit == "percent":
        abs_fmt = f"{_round(diff, 2)} percentage points"
    elif unit == "currency":
        abs_fmt = format_currency(diff)
    elif unit == "count":
        abs_fmt = format_count(diff)
    else:
        abs_fmt = format_number(diff)
    rel = None
    rel_fmt = "N/A"
    if unit != "percent" and fb != 0:
        rel = round(diff / abs(fb) * 100.0, 2)
        rel_fmt = f"{_round(rel, 1)}%"
    return {
        "absolute": round(diff, 4),
        "absolute_formatted": abs_fmt,
        "relative_pct": rel,
        "relative_formatted": rel_fmt,
        "unit": unit,
    }


def format_latency(ms: float | None) -> str:
    if ms is None:
        return "N/A"
    if ms >= 1000:
        return f"{_round(ms / 1000.0, 2)} s"
    return f"{_round(ms, 2)} ms"


def format_tokens(n: int | float | None) -> str:
    if n is None:
        return "N/A"
    return f"{int(round(n)):,d}"
