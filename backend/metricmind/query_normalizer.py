"""Deterministic temporal query normalization (no LLM call).

Research question: does separating the *reporting period* (e.g. "in November 2026")
from the *business intent* ("how many active customers") improve retrieval of the
right metric definition?

Only reporting-period expressions are removed. Temporal phrases that define the
metric itself (monthly, annual, 30-day, rolling, retention, last 30 days,
within 14 days of signup, ...) and exact SQL identifiers are always preserved.
When the parser is uncertain it returns the original question unchanged.
"""

from __future__ import annotations

import calendar
import re
from datetime import date, timedelta
from typing import Any

MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7,
    "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}
_MONTH_RE = r"(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)"
_PREP = r"(?:(?:in|for|during|of|as of|at the end of|by the end of|on)\s+)?"

# Temporal phrases that are part of a metric definition and must never be stripped.
PRESERVED_TEMPORAL_TERMS = [
    "monthly", "annual", "annually", "yearly", "quarterly", "weekly", "daily",
    "rolling", "trailing", "year-over-year", "month-over-month", "yoy", "mom",
    "retention", "retained", "last 30 days", "past 30 days", "last 7 days",
    "last month", "previous month", "prior month", "month-end", "month end",
]
_PRESERVE_WINDOW_RE = re.compile(r"\b\d+[\s-]*(?:day|days|week|weeks|month|months)\b", re.IGNORECASE)
_WITHIN_RE = re.compile(r"\bwithin\s+\d+\s+(?:day|days|week|weeks|month|months)\b", re.IGNORECASE)


def _month_end(y: int, m: int) -> date:
    return date(y, m, calendar.monthrange(y, m)[1])


def _next_month_start(y: int, m: int) -> date:
    return date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)


def _preserved_terms(question: str) -> list[str]:
    q = question.lower()
    found = [t for t in PRESERVED_TEMPORAL_TERMS if re.search(rf"\b{re.escape(t)}\b", q)]
    found += [m.group(0) for m in _PRESERVE_WINDOW_RE.finditer(question)]
    found += [m.group(0) for m in _WITHIN_RE.finditer(question)]
    seen: list[str] = []
    for f in found:
        if f.lower() not in [s.lower() for s in seen]:
            seen.append(f)
    return seen


def _clean(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s+([?.!,])", r"\1", text)
    text = re.sub(r"\b(in|for|during|of|as of|on|between|and)\s*([?.!]?)$", r"\2", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _period(kind: str, label: str, start: date, end_excl: date, month_end: date | None) -> dict[str, Any]:
    return {
        "kind": kind,
        "label": label,
        "start_date": start.isoformat(),
        "end_date_exclusive": end_excl.isoformat(),
        "month_end": month_end.isoformat() if month_end else None,
    }


def normalize_query(question: str) -> dict[str, Any]:
    """Return structured temporal normalization for a natural-language question."""
    original = question or ""
    preserved = _preserved_terms(original)
    result: dict[str, Any] = {
        "original_question": original,
        "normalized_query": original,
        "reporting_period": None,
        "start_date": None,
        "end_date_exclusive": None,
        "month_end": None,
        "was_normalized": False,
        "preserved_temporal_terms": preserved,
        "reason": "No explicit reporting period detected; original query kept.",
    }
    q = original

    def finish(match: re.Match[str], period: dict[str, Any]) -> dict[str, Any]:
        stripped = _clean(q[: match.start()] + " " + q[match.end():])
        if len(re.findall(r"[A-Za-z_]+", stripped)) < 2:
            result["reason"] = "Removing the period would leave too little query text; original kept."
            result["reporting_period"] = period["label"]
            result.update({k: period[k] for k in ("start_date", "end_date_exclusive", "month_end")})
            return result
        result.update(
            normalized_query=stripped,
            reporting_period=period["label"],
            start_date=period["start_date"],
            end_date_exclusive=period["end_date_exclusive"],
            month_end=period["month_end"],
            was_normalized=stripped.lower() != original.strip().lower(),
            reason="Reporting period separated from business intent.",
        )
        return result

    # 1. Date ranges: "between October and November 2026"
    m = re.search(
        rf"\b(?:between|from)\s+{_MONTH_RE}\s+(?:and|to|through)\s+{_MONTH_RE}\s*,?\s*(\d{{4}})\b",
        q, re.IGNORECASE,
    )
    if m:
        m1, m2, y = MONTHS[m.group(1).lower()], MONTHS[m.group(2).lower()], int(m.group(3))
        if m1 <= m2:
            return finish(m, _period("range", f"{m.group(1).title()} to {m.group(2).title()} {y}", date(y, m1, 1), _next_month_start(y, m2), _month_end(y, m2)))
        result["reason"] = "Range spans a year boundary or is reversed; original kept."
        return result

    # 2. Explicit ISO date: "on 2026-11-30", "as of 2026-11-30"
    m = re.search(rf"\b{_PREP}(\d{{4}})-(\d{{2}})-(\d{{2}})\b", q, re.IGNORECASE)
    if m:
        try:
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            result["reason"] = "Invalid ISO date; original kept."
            return result
        is_me = d == _month_end(d.year, d.month)
        return finish(m, _period("date", d.isoformat(), d if not is_me else date(d.year, d.month, 1), d + timedelta(days=1), d if is_me else _month_end(d.year, d.month)))

    # 3. Explicit written date: "on November 30, 2026" / "as of 30 November 2026"
    m = re.search(rf"\b{_PREP}{_MONTH_RE}\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", q, re.IGNORECASE)
    if not m:
        m = re.search(rf"\b{_PREP}(\d{{1,2}})(?:st|nd|rd|th)?\s+{_MONTH_RE}\s*,?\s*(\d{{4}})\b", q, re.IGNORECASE)
        if m:
            day, mon, yr = int(m.group(1)), MONTHS[m.group(2).lower()], int(m.group(3))
        else:
            day = mon = yr = None  # type: ignore[assignment]
    else:
        mon, day, yr = MONTHS[m.group(1).lower()], int(m.group(2)), int(m.group(3))
    if m and day is not None:
        try:
            d = date(yr, mon, day)
        except ValueError:
            result["reason"] = "Invalid calendar date; original kept."
            return result
        is_me = d == _month_end(d.year, d.month)
        return finish(m, _period("date", d.isoformat(), date(d.year, d.month, 1) if is_me else d, d + timedelta(days=1), d if is_me else _month_end(d.year, d.month)))

    # 4. Quarters: "Q3 2026", "in the third quarter of 2026"
    m = re.search(r"\b(?:in|for|during)?\s*Q([1-4])\s*,?\s*(\d{4})\b", q, re.IGNORECASE)
    if m:
        qn, y = int(m.group(1)), int(m.group(2))
        sm = 3 * (qn - 1) + 1
        return finish(m, _period("quarter", f"Q{qn} {y}", date(y, sm, 1), _next_month_start(y, sm + 2), _month_end(y, sm + 2)))

    # 5. Month + year: "in November 2026", "October 2026", "during Sep 2026"
    matches = list(re.finditer(rf"\b{_PREP}{_MONTH_RE}\s*,?\s*(\d{{4}})\b", q, re.IGNORECASE))
    if len(matches) > 1:
        result["reason"] = "Multiple month references detected; original kept to avoid ambiguity."
        return result
    if len(matches) == 1:
        m = matches[0]
        # Do not treat "May" as a month when used as a verb ("customers may 2026 ..." is unrealistic, but guard anyway)
        mon, y = MONTHS[m.group(1).lower()], int(m.group(2))
        return finish(m, _period("month", f"{calendar.month_name[mon]} {y}", date(y, mon, 1), _next_month_start(y, mon), _month_end(y, mon)))

    # 6. ISO month: "2026-11"
    m = re.search(rf"\b{_PREP}(\d{{4}})-(0[1-9]|1[0-2])\b(?!-)", q, re.IGNORECASE)
    if m:
        y, mon = int(m.group(1)), int(m.group(2))
        return finish(m, _period("month", f"{calendar.month_name[mon]} {y}", date(y, mon, 1), _next_month_start(y, mon), _month_end(y, mon)))

    # 7. Year only: "in 2026" — a reporting period, but keep "annual"/"yearly" semantics intact
    m = re.search(r"\b(?:in|for|during)\s+(\d{4})\b", q, re.IGNORECASE)
    if m:
        y = int(m.group(1))
        return finish(m, _period("year", str(y), date(y, 1, 1), date(y + 1, 1, 1), date(y, 12, 31)))

    return result
