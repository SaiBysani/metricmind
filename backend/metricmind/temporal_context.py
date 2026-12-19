"""Shared dataset temporal context derived directly from DuckDB.

The same text is injected into the SQL-generation prompt of EVERY comparison arm
(Schema-Only baseline included) so the comparison stays fair. It tells the model
that the warehouse is synthetic and historical, so dates such as November 2026
must not be rejected as "future" relative to a training cutoff.
"""

from __future__ import annotations

from datetime import date
from functools import lru_cache
from typing import Any

from metricmind.database import get_readonly_connection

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


@lru_cache(maxsize=1)
def get_temporal_coverage() -> dict[str, Any]:
    con = get_readonly_connection()
    tables: dict[str, dict[str, str]] = {}
    try:
        for table, col in DATE_COLUMNS:
            lo, hi = con.execute(f'SELECT MIN("{col}"), MAX("{col}") FROM "{table}"').fetchone()
            tables[table] = {"date_column": col, "min": str(lo), "max": str(hi)}
    finally:
        con.close()
    start = min(v["min"] for v in tables.values())
    end = max(v["max"] for v in tables.values())
    return {
        "start_date": start,
        "end_date": end,
        "reference_date": REFERENCE_DATE.isoformat(),
        "tables": tables,
    }


def build_temporal_context_prompt() -> str:
    cov = get_temporal_coverage()
    lines = [
        "Dataset Temporal Context (identical for every analyst):",
        f"- This is a synthetic historical data warehouse covering {cov['start_date']} through {cov['end_date']}.",
        "- Treat every date inside that window (including all of 2025 and 2026) as historical data that exists in the warehouse, regardless of any training-data cutoff.",
        "- Do NOT reject, refuse, or ask for clarification about a requested period merely because it appears to be in the future.",
        f"- The documented reference date for RELATIVE expressions only (such as 'last month' or 'current month') is {cov['reference_date']}.",
        "- If the Business Question does not state any reporting period, do NOT restrict the query to the reference month or to any single month; cover all available data, subject only to eligibility rules in the official definition (for example, excluding trials that have not yet completed).",
        "- If the requested reporting period is outside the dataset coverage, explain that and request clarification instead of inventing data.",
        "- Use the exact reporting period stated in the Business Question. Month-end snapshots use the last calendar day of the month (e.g. 2026-11-30); monthly ledgers keyed by revenue_month use the first day (e.g. 2026-11-01).",
        "- Table date coverage: "
        + "; ".join(f"{t}.{v['date_column']} {v['min']}..{v['max']}" for t, v in cov["tables"].items()),
    ]
    return "\n".join(lines)
