"""Shared dataset temporal context and deterministic reporting-period validation.

Derived directly from DuckDB metadata and passed identically to EVERY comparison arm
(Schema-Only baseline, Full Catalog, and Qdrant retrieval arms) so comparisons stay
fair and models never falsely reject supported historical dates.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from functools import lru_cache
from typing import Any

from metricmind.database import get_readonly_connection
from metricmind.query_normalizer import normalize_query

DATE_COLUMNS = [
    ("customers", "signup_date"),
    ("customer_snapshot", "snapshot_date"),
    ("customer_activity", "event_date"),
    ("payments", "payment_date"),
    ("refunds", "refund_date"),
    ("invoices", "invoice_date"),
    ("finance_revenue", "revenue_month"),
    ("trial_users", "trial_start_date"),
    ("plan_changes", "change_date"),
]

# Documented reference date for relative expressions ("last month", "current month").
REFERENCE_DATE = date(2026, 12, 31)

# Primary reporting window for monthly KPI tables (customer_snapshot starts 2025-01-31).
REPORTING_START_FALLBACK = "2025-01-01"


@lru_cache(maxsize=1)
def get_temporal_coverage() -> dict[str, Any]:
    con = get_readonly_connection()
    tables: dict[str, dict[str, str]] = {}
    try:
        for table, col in DATE_COLUMNS:
            lo, hi = con.execute(f'SELECT MIN("{col}"), MAX("{col}") FROM "{table}"').fetchone()
            tables[table] = {"date_column": col, "min": str(lo), "max": str(hi)}
        te_lo, te_hi = con.execute('SELECT MIN("trial_end_date"), MAX("trial_end_date") FROM "trial_users"').fetchone()
        tables["trial_users"]["trial_end_date_min"] = str(te_lo)
        tables["trial_users"]["trial_end_date_max"] = str(te_hi)
    finally:
        con.close()
    start = min(v["min"] for v in tables.values())
    end = max(v["max"] for v in tables.values())
    # Effective reporting-period coverage starts on the first day of the earliest snapshot month
    # (2025-01-01) through the latest warehouse date (2026-12-31), while signup/trial history
    # extends back to 2023-06-04.
    snap_min = tables.get("customer_snapshot", {}).get("min", REPORTING_START_FALLBACK)
    reporting_start = f"{snap_min[:7]}-01" if len(snap_min) >= 7 else REPORTING_START_FALLBACK
    return {
        "start_date": start,
        "end_date": end,
        "reporting_start_date": reporting_start,
        "reporting_end_date": end,
        "reference_date": REFERENCE_DATE.isoformat(),
        "tables": tables,
    }


def validate_reporting_period(
    question: str,
    coverage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministically validate any explicit reporting period in `question` against DuckDB metadata.

    Returns a structured dict:
      {
        "requested_period": str | None,
        "period_start": str | None,
        "period_end_exclusive": str | None,
        "dataset_start": str,
        "dataset_end": str,
        "requested_period_supported": bool | None,
        "reason": str,
      }

    - `requested_period_supported` is True when the parsed period falls within the warehouse
      reporting window (`dataset_start` .. `dataset_end`).
    - `requested_period_supported` is False when an explicit reporting period falls outside
      the dataset coverage (e.g. January 2030 or 2020).
    - `requested_period_supported` is None when no explicit calendar reporting period was
      specified (e.g. all-time metrics, rolling 30-day metrics, or unqualified questions).
    """
    cov = coverage or get_temporal_coverage()
    ds_start = cov.get("reporting_start_date") or cov["start_date"]
    ds_end = cov.get("reporting_end_date") or cov["end_date"]
    ds_start_date = date.fromisoformat(ds_start)
    ds_end_date = date.fromisoformat(ds_end)

    qu = normalize_query(question)
    req_period = qu.get("reporting_period")
    p_start = qu.get("start_date")
    p_end_excl = qu.get("end_date_exclusive")

    if not req_period or not p_start or not p_end_excl:
        return {
            "requested_period": None,
            "period_start": None,
            "period_end_exclusive": None,
            "dataset_start": ds_start,
            "dataset_end": ds_end,
            "requested_period_supported": None,
            "reason": (
                f"No explicit calendar reporting period was detected. Warehouse reporting "
                f"coverage is {ds_start} through {ds_end} (signup/trial history starts {cov['start_date']})."
            ),
        }

    start_d = date.fromisoformat(p_start)
    end_excl_d = date.fromisoformat(p_end_excl)
    end_incl_d = end_excl_d - timedelta(days=1)

    # A requested period is supported if it falls inside [dataset_start, dataset_end].
    # (Historical cohorts before 2025-01-01 back to warehouse start_date are also valid
    # when querying signup/trial history, so check against earliest warehouse start_date
    # for lower bound only if the question explicitly asks about trials/signups.)
    q_low = (question or "").lower()
    effective_lower = (
        date.fromisoformat(cov["start_date"])
        if any(tok in q_low for tok in ("trial", "signup", "sign-up", "signed up"))
        else ds_start_date
    )
    supported = start_d >= effective_lower and end_incl_d <= ds_end_date

    if supported:
        reason = (
            f"Validated: requested reporting period '{req_period}' ({p_start} to {end_incl_d.isoformat()}) "
            f"is inside the warehouse dataset coverage ({ds_start} through {ds_end})."
        )
    else:
        reason = (
            f"Unsupported reporting period: '{req_period}' ({p_start} to {end_incl_d.isoformat()}) "
            f"is outside the available dataset coverage ({ds_start} through {ds_end})."
        )

    return {
        "requested_period": req_period,
        "period_start": p_start,
        "period_end_exclusive": p_end_excl,
        "dataset_start": ds_start,
        "dataset_end": ds_end,
        "requested_period_supported": supported,
        "reason": reason,
    }


def build_temporal_context_prompt(
    validation: dict[str, Any] | None = None,
    question: str | None = None,
) -> str:
    """Build the shared temporal context prompt injected identically into every arm."""
    cov = get_temporal_coverage()
    if validation is None and question is not None:
        validation = validate_reporting_period(question, cov)

    lines = [
        "Dataset Temporal Context (identical for every analyst):",
        f"- This is a synthetic historical data warehouse covering reporting periods {cov['reporting_start_date']} through {cov['reporting_end_date']} (earliest customer/trial history starts {cov['start_date']}).",
        "- Treat every date inside that window (including all of 2025 and 2026) as historical data that exists in the warehouse, regardless of any training-data cutoff.",
        "- The requested reporting period has already been validated by the application. Do not reject a supported reporting period based on your assumptions about the current date or dataset coverage (do not reject valid 2025/2026 dates as future).",
        "- If a supported reporting period is requested for a topic that does not exist in the warehouse schema (for example, employee satisfaction), explain that the warehouse has no tables or columns for that topic — NEVER claim the reporting period is outside dataset coverage.",
        "- If the requested reporting period is outside the dataset coverage, explain that and request clarification instead of inventing data.",
        f"- The documented reference date for RELATIVE expressions only (such as 'last month' or 'current month') is {cov['reference_date']}.",
        "- If the Business Question does not state any reporting period, do NOT restrict the query to the reference month or to any single month; cover all available data, subject only to eligibility rules in the official definition (for example, excluding trials that have not yet completed per the official cutoff date).",
        "- When an authoritative metric definition specifies an explicit cutoff date (such as trial_end_date <= DATE '2026-12-15'), use that exact official cutoff date rather than substituting another column's max date.",
        "- Use the exact reporting period stated in the Business Question. Month-end snapshots use the last calendar day of the month (e.g. 2026-11-30); monthly ledgers keyed by revenue_month use the first day (e.g. 2026-11-01).",
        "- Table date coverage: "
        + "; ".join(
            f"{t}.{v['date_column']} {v['min']}..{v['max']}"
            + (
                f" (trial_end_date {v['trial_end_date_min']}..{v['trial_end_date_max']})"
                if "trial_end_date_max" in v
                else ""
            )
            for t, v in cov["tables"].items()
        ),
    ]
    if validation is not None:
        payload = {
            "requested_period": validation.get("requested_period"),
            "period_start": validation.get("period_start"),
            "period_end_exclusive": validation.get("period_end_exclusive"),
            "dataset_start": validation.get("dataset_start"),
            "dataset_end": validation.get("dataset_end"),
            "requested_period_supported": validation.get("requested_period_supported"),
        }
        lines.append("- Application-Validated Reporting Period:")
        lines.append(json.dumps(payload, indent=2))
    return "\n".join(lines)
