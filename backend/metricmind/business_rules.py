"""Deterministic post-generation business-rule comparison using sqlglot AST inspection.

This module NEVER talks to the LLM and never changes generated SQL. It inspects the
SQL that each arm actually produced and checks it against the official NovaMetrics
metric definitions stored in Git (knowledge/metrics/*.yml). Each rule reports
satisfied / missing / conflicting / unknown / not_applicable with SQL evidence.

It is deliberately conservative: constructs it cannot interpret return "unknown"
("Could not verify") rather than guessing.
"""

from __future__ import annotations

import re
from typing import Any

import sqlglot
from sqlglot import exp

SATISFIED = "satisfied"
MISSING = "missing"
CONFLICTING = "conflicting"
UNKNOWN = "unknown"
NOT_APPLICABLE = "not_applicable"

QUALIFYING_EVENTS = {"dashboard_view", "query_run", "report_export", "api_call"}


def detect_metric(question: str, active_customers_version: int = 1) -> dict[str, Any] | None:
    q = question.lower()
    if re.search(r"average revenue per (paying )?customer|\barppc\b|\barpu\b", q):
        return {"metric_id": "average_revenue_per_paying_customer", "version": 1}
    if re.search(r"\bnet revenue\b|revenue after refunds", q):
        return {"metric_id": "net_revenue", "version": 1}
    if re.search(r"trial.*conver|conver.*trial", q):
        return {"metric_id": "trial_conversion", "version": 1}
    if re.search(r"retention", q):
        return None
    if re.search(r"churn|stopped paying", q):
        return {"metric_id": "customer_churn", "version": 1}
    if re.search(r"monthly active users|\bmau\b", q):
        return None
    if re.search(r"active (paying |paid )?(customers|subscribers|users|accounts)", q):
        return {"metric_id": "active_customers", "version": active_customers_version}
    return None


class SqlFacts:
    def __init__(self, sql: str) -> None:
        self.sql = sql or ""
        self.ok = False
        self.stmt: exp.Expression | None = None
        self.cte_names: set[str] = set()
        self.tables: set[str] = set()
        self.columns: set[str] = set()
        self.predicates: list[str] = []
        self.complex = False
        try:
            stmts = [s for s in sqlglot.parse(self.sql, read="duckdb") if s is not None]
            if len(stmts) != 1:
                return
            self.stmt = stmts[0]
        except Exception:
            return
        self.ok = True
        stmt = self.stmt
        for cte in stmt.find_all(exp.CTE):
            if cte.alias:
                self.cte_names.add(cte.alias.lower())
        for t in stmt.find_all(exp.Table):
            name = (t.name or "").lower()
            if not name or name in self.cte_names:
                continue
            self.tables.add(name)
        for c in stmt.find_all(exp.Column):
            self.columns.add((c.name or "").lower())
        for node in stmt.walk():
            if isinstance(node, (exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.In, exp.Between, exp.Is)):
                self.predicates.append(node.sql(dialect="duckdb"))
        if any(isinstance(n, exp.Union) for n in stmt.walk()):
            self.complex = True

    def uses(self, table: str) -> bool:
        return table in self.tables

    def has_column(self, column: str) -> bool:
        return column.lower() in self.columns

    def string_literals(self) -> set[str]:
        out: set[str] = set()
        if self.stmt is None:
            return out
        for lit in self.stmt.find_all(exp.Literal):
            if lit.is_string:
                out.add(str(lit.this).lower())
        return out

    def date_literals(self) -> set[str]:
        return {s for s in self.string_literals() if re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", s)}

    def predicates_mentioning(self, column: str) -> list[str]:
        col = column.lower()
        return [p for p in self.predicates if re.search(rf"\b{re.escape(col)}\b", p.lower())]

    def equals_value(self, column: str, value: str) -> bool:
        col = column.lower()
        val = re.escape(value.lower())
        for p in self.predicates_mentioning(col):
            pl = p.lower().replace('"', "")
            if re.search(rf"\b{col}\b\s*=\s*'{val}'", pl):
                return True
            if re.search(rf"'{val}'\s*=\s*(\w+\.)?{col}\b", pl):
                return True
            m = re.search(rf"\b{col}\b\s+in\s*\(([^)]*)\)", pl)
            if m and f"'{value.lower()}'" in m.group(1):
                return True
        return False

    def equals_bool(self, column: str, value: bool) -> bool | None:
        col = column.lower()
        want = "true" if value else "false"
        other = "false" if value else "true"
        if self.stmt is not None:
            for where in self.stmt.find_all(exp.Where, exp.Having, exp.Join):
                for c in where.find_all(exp.Column):
                    if (c.name or "").lower() != col:
                        continue
                    parent = c.parent
                    if isinstance(parent, (exp.Where, exp.And, exp.Or, exp.Paren)):
                        return bool(value)
                    if isinstance(parent, exp.Not):
                        return not value
        preds = self.predicates_mentioning(col)
        if not preds:
            return None
        for p in preds:
            pl = p.lower().replace('"', "")
            if re.search(rf"\b{col}\b\s*(=|is)\s*{want}\b", pl) or re.search(rf"\b{want}\b\s*=\s*(\w+\.)?{col}\b", pl):
                return True
            if re.search(rf"\b{col}\b\s*(=|is)\s*{other}\b", pl) or re.search(rf"\b{col}\b\s*(!=|<>)\s*{want}\b", pl):
                return False
        return None


def _rule(rule_id: str, label: str, status: str, evidence: str | None, source_file: str, version: int,
          table: str | None = None, column: str | None = None) -> dict[str, Any]:
    return {
        "rule_id": rule_id,
        "label": label,
        "status": status,
        "evidence": evidence,
        "table": table,
        "column": column,
        "predicate": evidence,
        "source_file": source_file,
        "metric_version": version,
    }


def _first(preds: list[str]) -> str | None:
    return preds[0] if preds else None


def _base_table_rule(f: SqlFacts, label: str, expected: str, wrong: list[str], src: str, ver: int) -> dict[str, Any]:
    if f.uses(expected):
        return _rule("source_table", label, SATISFIED, f"uses {expected}", src, ver, expected)
    used_wrong = [t for t in wrong if f.uses(t)]
    if used_wrong:
        return _rule("source_table", label, CONFLICTING, f"uses {', '.join(used_wrong)} instead of {expected}", src, ver, used_wrong[0])
    return _rule("source_table", label, MISSING, f"{expected} not referenced (tables: {', '.join(sorted(f.tables)) or 'none'})", src, ver, expected)


def _bool_rule(f: SqlFacts, rule_id: str, label: str, column: str, want: bool, src: str, ver: int, table: str | None) -> dict[str, Any]:
    res = f.equals_bool(column, want)
    want_txt = f"{column} = {'TRUE' if want else 'FALSE'}"
    if res is True:
        return _rule(rule_id, label, SATISFIED, _first(f.predicates_mentioning(column)) or want_txt, src, ver, table, column)
    if res is False:
        return _rule(rule_id, label, CONFLICTING, _first(f.predicates_mentioning(column)), src, ver, table, column)
    return _rule(rule_id, label, MISSING, f"no {want_txt} filter found", src, ver, table, column)


def _status_rule(f: SqlFacts, rule_id: str, label: str, column: str, value: str, src: str, ver: int, table: str | None) -> dict[str, Any]:
    if f.equals_value(column, value):
        hits = [p for p in f.predicates_mentioning(column) if value in p.lower()]
        return _rule(rule_id, label, SATISFIED, _first(hits), src, ver, table, column)
    preds = f.predicates_mentioning(column)
    if preds:
        return _rule(rule_id, label, CONFLICTING, _first(preds), src, ver, table, column)
    return _rule(rule_id, label, MISSING, f"no {column} = '{value}' filter found", src, ver, table, column)


def _snapshot_rules(f: SqlFacts, version: int, src: str) -> list[dict[str, Any]]:
    rules = [
        _status_rule(f, "active_status", "subscription_status = 'active'", "subscription_status", "active", src, version, "customer_snapshot"),
        _bool_rule(f, "paid_plan", "Paid plans only (is_paid_plan = TRUE; excludes free plans and trials)", "is_paid_plan", True, src, version, "customer_snapshot"),
        _bool_rule(f, "exclude_internal", "Excludes internal accounts (is_internal = FALSE)", "is_internal", False, src, version, "customer_snapshot"),
    ]
    return rules


def _not_used(ids: list[tuple[str, str]], src: str, ver: int, why: str) -> list[dict[str, Any]]:
    return [_rule(rid, label, MISSING, why, src, ver) for rid, label in ids]


def _check_active_customers(f: SqlFacts, version: int) -> list[dict[str, Any]]:
    src = "knowledge/metrics/active_customers.yml"
    rules = [_base_table_rule(f, "Uses month-end customer_snapshot", "customer_snapshot",
                              ["customers", "customer_activity", "subscriptions", "product_events", "legacy_customers"], src, version)]
    ids = [("active_status", "subscription_status = 'active'"), ("paid_plan", "Paid plans only (excludes free plans and trials)"),
           ("exclude_internal", "Excludes internal accounts (is_internal = FALSE)")]
    if f.uses("customer_snapshot"):
        rules += _snapshot_rules(f, version, src)
        dates = sorted(f.date_literals())
        if dates and f.has_column("snapshot_date"):
            rules.append(_rule("snapshot_date", "Filters a month-end snapshot_date", SATISFIED, f"dates referenced: {', '.join(dates)}", src, version, "customer_snapshot", "snapshot_date"))
        elif f.has_column("snapshot_date"):
            rules.append(_rule("snapshot_date", "Filters a month-end snapshot_date", UNKNOWN, "snapshot_date referenced without a literal date", src, version, "customer_snapshot", "snapshot_date"))
        else:
            rules.append(_rule("snapshot_date", "Filters a month-end snapshot_date", MISSING, "snapshot_date not filtered", src, version, "customer_snapshot", "snapshot_date"))
    else:
        rules += _not_used(ids, src, version, "customer_snapshot not used")
        if f.equals_bool("is_internal", False) is True:
            rules[3] = _rule("exclude_internal", ids[2][1], SATISFIED, _first(f.predicates_mentioning("is_internal")), src, version, None, "is_internal")
        rules.append(_rule("snapshot_date", "Filters a month-end snapshot_date", MISSING, "customer_snapshot not used", src, version))
    if version >= 2:
        label = "v2: requires qualifying product activity in the 30 days ending on the reporting date"
        if f.uses("customer_activity"):
            lits = f.string_literals()
            sql_l = f.sql.lower()
            has_window = bool(re.search(r"interval\s*'?\s*(29|30)\s*'?\s*day", sql_l) or re.search(r"-\s*(29|30)\b", sql_l))
            if lits & QUALIFYING_EVENTS and has_window:
                rules.append(_rule("activity_30d", label, SATISFIED, (_first(f.predicates_mentioning("event_type")) or "joins customer_activity") + "; 30-day window found", src, version, "customer_activity", "event_type"))
            elif lits & QUALIFYING_EVENTS or has_window:
                rules.append(_rule("activity_30d", label, UNKNOWN, "customer_activity used; qualifying events or 30-day window could not both be verified", src, version, "customer_activity"))
            else:
                rules.append(_rule("activity_30d", label, UNKNOWN, "customer_activity referenced without recognizable event/window filters", src, version, "customer_activity"))
        else:
            rules.append(_rule("activity_30d", label, MISSING, "customer_activity not referenced", src, version, "customer_activity"))
    return rules


def _check_net_revenue(f: SqlFacts) -> list[dict[str, Any]]:
    src = "knowledge/metrics/net_revenue.yml"
    rules = [_base_table_rule(f, "Uses finance_revenue ledger", "finance_revenue", ["payments", "invoices", "legacy_customers", "customer_snapshot"], src, 1)]
    if f.uses("finance_revenue"):
        if f.has_column("net_recognized_amount") or (f.has_column("recognized_amount") and f.has_column("refund_deduction_amount")):
            rules.append(_rule("net_amount", "Sums net_recognized_amount (recognized minus completed refund deductions)", SATISFIED, "net_recognized_amount" if f.has_column("net_recognized_amount") else "recognized_amount - refund_deduction_amount", src, 1, "finance_revenue", "net_recognized_amount"))
        else:
            used = [c for c in ("recognized_amount", "gross_booked_amount", "amount") if f.has_column(c)]
            rules.append(_rule("net_amount", "Sums net_recognized_amount (recognized minus completed refund deductions)", CONFLICTING if used else MISSING, f"uses {', '.join(used)}" if used else "net amount column not found", src, 1, "finance_revenue"))
        rules.append(_status_rule(f, "recognized_only", "recognition_status = 'recognized' (excludes deferred/reversed)", "recognition_status", "recognized", src, 1, "finance_revenue"))
        rules.append(_bool_rule(f, "exclude_internal", "Excludes internal accounts (is_internal = FALSE)", "is_internal", False, src, 1, "finance_revenue"))
    else:
        sql_l = f.sql.lower()
        if f.uses("payments") and f.has_column("amount"):
            rules.append(_rule("net_amount", "Sums net_recognized_amount (recognized minus completed refund deductions)", CONFLICTING, "uses payments amounts instead of net_recognized_amount", src, 1, "payments"))
        else:
            rules.append(_rule("net_amount", "Sums net_recognized_amount (recognized minus completed refund deductions)", MISSING, "finance_revenue not used", src, 1))
        rules.append(_rule("recognized_only", "recognition_status = 'recognized' (excludes deferred/reversed)", MISSING, "finance_revenue not used", src, 1))
        if f.equals_bool("is_internal", False) is True:
            rules.append(_rule("exclude_internal", "Excludes internal accounts (is_internal = FALSE)", SATISFIED, _first(f.predicates_mentioning("is_internal")), src, 1, None, "is_internal"))
        else:
            rules.append(_rule("exclude_internal", "Excludes internal accounts (is_internal = FALSE)", MISSING, "no is_internal = FALSE filter found", src, 1))
        _ = sql_l
    return rules


def _check_customer_churn(f: SqlFacts) -> list[dict[str, Any]]:
    src = "knowledge/metrics/customer_churn.yml"
    rules = [_base_table_rule(f, "Compares month-end cohorts in customer_snapshot", "customer_snapshot",
                              ["subscriptions", "subscription_history", "customers", "legacy_customers"], src, 1)]
    ids = [("two_snapshots", "Uses prior and target month-end snapshots"), ("active_status", "Cohorts restricted to subscription_status = 'active'"),
           ("paid_plan", "Cohorts restricted to paid plans (is_paid_plan = TRUE)"), ("exclude_internal", "Excludes internal accounts (is_internal = FALSE)")]
    if f.uses("customer_snapshot"):
        dates = sorted(f.date_literals())
        if len(dates) >= 2 or len(f.cte_names) >= 2:
            rules.append(_rule("two_snapshots", ids[0][1], SATISFIED, f"snapshot dates: {', '.join(dates) or 'via CTEs'}" + (f"; CTEs: {', '.join(sorted(f.cte_names))}" if f.cte_names else ""), src, 1, "customer_snapshot", "snapshot_date"))
        else:
            rules.append(_rule("two_snapshots", ids[0][1], MISSING, f"snapshot dates found: {', '.join(dates) or 'none'}", src, 1, "customer_snapshot", "snapshot_date"))
        rules += _snapshot_rules(f, 1, src)
    else:
        rules += _not_used(ids, src, 1, "customer_snapshot not used")
        lits = f.string_literals()
        if "canceled" in lits or "cancelled" in lits:
            rules[1] = _rule("two_snapshots", ids[0][1], CONFLICTING, "counts canceled subscriptions instead of comparing month-end snapshots", src, 1)
    return rules


def _check_trial_conversion(f: SqlFacts) -> list[dict[str, Any]]:
    src = "knowledge/metrics/trial_conversion.yml"
    rules = [_base_table_rule(f, "Uses trial_users", "trial_users", ["subscriptions", "customers", "marketing_leads"], src, 1)]
    ids = [("conversion_flag", "Counts trials with converted_to_paid = TRUE"), ("window_30d", "Conversion must occur within 30 days of trial_start_date"),
           ("exclude_internal", "Excludes internal accounts (is_internal = FALSE)"), ("completed_trials", "Denominator limited to completed trials (trial_end_date cutoff)")]
    if f.uses("trial_users"):
        if f.has_column("converted_to_paid"):
            rules.append(_rule("conversion_flag", ids[0][1], SATISFIED, _first(f.predicates_mentioning("converted_to_paid")) or "converted_to_paid referenced", src, 1, "trial_users", "converted_to_paid"))
        else:
            rules.append(_rule("conversion_flag", ids[0][1], MISSING, "converted_to_paid not referenced", src, 1, "trial_users"))
        sql_l = f.sql.lower()
        if re.search(r"interval\s*'?\s*30\s*'?\s*day", sql_l) or f.has_column("conversion_date") and "30" in sql_l:
            rules.append(_rule("window_30d", ids[1][1], SATISFIED, "30-day conversion window found", src, 1, "trial_users", "conversion_date"))
        else:
            rules.append(_rule("window_30d", ids[1][1], MISSING, "no 30-day conversion window found", src, 1, "trial_users"))
        rules.append(_bool_rule(f, "exclude_internal", ids[2][1], "is_internal", False, src, 1, "trial_users"))
        if f.has_column("trial_end_date"):
            preds = f.predicates_mentioning("trial_end_date")
            dates = sorted(f.date_literals())
            rules.append(_rule("completed_trials", ids[3][1], SATISFIED if preds else UNKNOWN, (_first(preds) or "trial_end_date referenced") + (f" [dates: {', '.join(dates)}]" if dates else ""), src, 1, "trial_users", "trial_end_date"))
        else:
            rules.append(_rule("completed_trials", ids[3][1], MISSING, "trial_end_date not filtered", src, 1, "trial_users"))
    else:
        rules += _not_used(ids, src, 1, "trial_users not used")
    return rules


def _check_arppc(f: SqlFacts) -> list[dict[str, Any]]:
    src = "knowledge/metrics/average_revenue_per_paying_customer.yml"
    rules = [_base_table_rule(f, "Uses month-end customer_snapshot", "customer_snapshot", ["payments", "finance_revenue", "subscriptions", "legacy_customers"], src, 1)]
    ids = [("mrr_ratio", "MRR divided by active paid external customers"), ("active_status", "subscription_status = 'active'"),
           ("paid_plan", "Paid plans only (is_paid_plan = TRUE)"), ("exclude_internal", "Excludes internal accounts (is_internal = FALSE)")]
    if f.uses("customer_snapshot"):
        sql_l = f.sql.lower()
        if f.has_column("mrr_usd") and ("/" in sql_l or "avg(" in sql_l):
            rules.append(_rule("mrr_ratio", ids[0][1], SATISFIED, "mrr_usd with division/AVG", src, 1, "customer_snapshot", "mrr_usd"))
        else:
            rules.append(_rule("mrr_ratio", ids[0][1], MISSING, "no mrr_usd ratio found", src, 1, "customer_snapshot"))
        rules += _snapshot_rules(f, 1, src)
    else:
        rules += _not_used(ids, src, 1, "customer_snapshot not used")
    return rules


def check_sql_rules(sql: str | None, metric: dict[str, Any] | None) -> dict[str, Any]:
    if metric is None:
        return {"metric_id": None, "version": None, "rules": [], "note": "No deterministic rule registry entry for this question."}
    if not sql or not sql.strip():
        return {"metric_id": metric["metric_id"], "version": metric["version"], "rules": [], "note": "No SQL was generated."}
    f = SqlFacts(sql)
    if not f.ok:
        return {"metric_id": metric["metric_id"], "version": metric["version"], "rules": [], "note": "Could not verify: SQL could not be parsed."}
    if f.complex:
        return {"metric_id": metric["metric_id"], "version": metric["version"], "rules": [], "note": "Could not verify: query uses UNION or another complex structure."}
    mid, ver = metric["metric_id"], int(metric["version"])
    fn = {
        "active_customers": lambda: _check_active_customers(f, ver),
        "net_revenue": lambda: _check_net_revenue(f),
        "customer_churn": lambda: _check_customer_churn(f),
        "trial_conversion": lambda: _check_trial_conversion(f),
        "average_revenue_per_paying_customer": lambda: _check_arppc(f),
    }.get(mid)
    rules = fn() if fn else []
    summary = {s: sum(1 for r in rules if r["status"] == s) for s in (SATISFIED, MISSING, CONFLICTING, UNKNOWN, NOT_APPLICABLE)}
    return {"metric_id": mid, "version": ver, "rules": rules, "summary": summary, "tables_used": sorted(f.tables), "note": None}


METRIC_DEFINITIONS = {
    ("active_customers", 1): "Distinct external customers with an active paid subscription on the final day of the reporting month, excluding free plans, free trials, past_due subscriptions, and internal accounts.",
    ("active_customers", 2): "Active Customers v2: v1 definition PLUS at least one qualifying product activity event (dashboard_view, query_run, report_export, api_call) during the 30-day period ending on the reporting date.",
    ("net_revenue", 1): "Recognized monthly revenue net of completed refund deductions for external customers from finance_revenue (recognition_status = 'recognized', is_internal = FALSE).",
    ("customer_churn", 1): "External customers who were active paid subscribers at the prior month-end snapshot and are no longer active paid subscribers at the target month-end snapshot.",
    ("trial_conversion", 1): "Percentage of completed external trials that converted to a paid plan within 30 days of trial_start_date.",
    ("average_revenue_per_paying_customer", 1): "Month-end MRR divided by active paid external customers in customer_snapshot.",
}

METRIC_SOURCES = {
    "active_customers": "knowledge/metrics/active_customers.yml",
    "net_revenue": "knowledge/metrics/net_revenue.yml",
    "customer_churn": "knowledge/metrics/customer_churn.yml",
    "trial_conversion": "knowledge/metrics/trial_conversion.yml",
    "average_revenue_per_paying_customer": "knowledge/metrics/average_revenue_per_paying_customer.yml",
}


def _arm_state(outcome: dict[str, Any] | None) -> str:
    if not outcome:
        return "none"
    s = outcome.get("status")
    return {
        "CORRECT": "correct",
        "INCORRECT": "incorrect",
        "CLARIFICATION_REQUESTED": "clarify",
        "EXECUTED_UNVERIFIED": "unverified",
        "LLM_NOT_CONFIGURED": "no_llm",
    }.get(s or "", "error")


def compare_outcomes(std: dict[str, Any] | None, mm: dict[str, Any] | None, ground_truth_available: bool) -> dict[str, Any]:
    """Classify the comparison into cases A-I without favoring MetricMind."""
    a, b = _arm_state(std), _arm_state(mm)
    if "no_llm" in (a, b):
        return {"case": "no_llm", "headline": "LLM not configured: retrieval-only view."}
    if a == "error" or b == "error":
        parts = []
        if a == "error":
            parts.append(f"the schema-only analyst ({(std or {}).get('status')})")
        if b == "error":
            parts.append(f"MetricMind ({(mm or {}).get('status')})")
        return {"case": "H", "headline": "An error occurred for " + " and ".join(parts) + "."}
    if a == "clarify" and b == "clarify":
        return {"case": "F", "headline": "Both analysts requested clarification instead of generating SQL."}
    if a == "clarify":
        return {"case": "D", "headline": "The schema-only analyst requested clarification; MetricMind produced an answer."}
    if b == "clarify":
        return {"case": "E", "headline": "MetricMind requested clarification; the schema-only analyst produced an answer."}
    if not ground_truth_available or "unverified" in (a, b):
        return {"case": "G", "headline": "No independent ground truth for this question. Results are shown without correctness labels."}
    if a == "correct" and b == "correct":
        return {"case": "B", "headline": "Both analysts matched the official ground truth."}
    if a == "incorrect" and b == "incorrect":
        return {"case": "C", "headline": "Neither analyst matched the official ground truth."}
    if a == "incorrect" and b == "correct":
        return {"case": "A", "headline": "MetricMind matched the official definition; the schema-only analyst did not."}
    if a == "correct" and b == "incorrect":
        return {"case": "I", "headline": "The schema-only analyst matched the official ground truth; MetricMind did not."}
    return {"case": "G", "headline": "Comparison unavailable."}
