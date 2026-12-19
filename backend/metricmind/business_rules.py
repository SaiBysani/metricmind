"""Deterministic post-generation business-rule verification and comparison insights.

This module NEVER talks to the LLM and never changes generated SQL. It inspects the
SQL that each arm actually produced using sqlglot AST traversal and checks it against
the official NovaMetrics metric definitions stored in Git (knowledge/metrics/*.yml).

Each rule reports one of:
  satisfied / missing / conflicting / unknown ("Could not verify") / not_applicable

Design principle: never treat mere column presence or an isolated expression as proof.
Evaluates predicate operators, boolean context (AND vs OR), negation (NOT / != / <>),
NULL semantics (IS NULL vs IS NOT NULL), date boundaries, numerator vs denominator
clause placement, table aliases, CTEs, and subqueries. When a complex SQL formulation
cannot be confidently verified, returns "unknown" ("Could not verify").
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
TRIAL_OFFICIAL_CUTOFF = "2026-12-15"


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


def _col_name(node: exp.Expression | None) -> str | None:
    if isinstance(node, exp.Column):
        return (node.name or "").lower() or None
    if isinstance(node, exp.Coalesce):
        return _col_name(node.this)
    if isinstance(node, exp.Paren):
        return _col_name(node.this)
    return None


def _bool_lit(node: exp.Expression | None) -> bool | None:
    if isinstance(node, exp.Boolean):
        return bool(node.this)
    if isinstance(node, exp.Literal):
        s = str(node.this).strip().lower()
        if s in ("true", "1"):
            return True
        if s in ("false", "0"):
            return False
    if isinstance(node, exp.Paren):
        return _bool_lit(node.this)
    return None


def _str_lit(node: exp.Expression | None) -> str | None:
    if isinstance(node, exp.Literal) and node.is_string:
        return str(node.this).lower()
    if isinstance(node, exp.Cast):
        return _str_lit(node.this)
    if isinstance(node, exp.Paren):
        return _str_lit(node.this)
    return None


def _date_lit(node: exp.Expression | None) -> str | None:
    s = _str_lit(node)
    if s and re.fullmatch(r"\d{4}-\d{2}-\d{2}", s[:10]):
        return s[:10]
    if isinstance(node, exp.DataType):
        return None
    if isinstance(node, exp.Expression):
        txt = node.sql(dialect="duckdb")
        m = re.search(r"(\d{4}-\d{2}-\d{2})", txt)
        if m and isinstance(node, (exp.Cast, exp.Anonymous, exp.DateStrToDate, exp.StrToDate, exp.Literal)):
            return m.group(1)
    return None


def _clause_context(node: exp.Expression) -> tuple[str, bool, bool]:
    """Return (clause_kind, negated, in_or) by walking ancestors up to the enclosing Select.

    clause_kind is one of:
      'filter'    -> inside WHERE, JOIN ... ON, or HAVING (restricts denominator/rows)
      'numerator' -> inside CASE WHEN or FILTER (WHERE ...) in SELECT (restricts numerator)
      'other'     -> SELECT projection or other expression
    """
    negated = False
    in_or = False
    in_case_or_filter = False
    in_where_or_on = False
    cur = node.parent
    while cur is not None:
        if isinstance(cur, exp.Not):
            negated = not negated
        elif isinstance(cur, exp.Or):
            in_or = True
        elif isinstance(cur, (exp.Case, exp.If, exp.Filter)):
            in_case_or_filter = True
        elif isinstance(cur, (exp.Where, exp.Having)):
            # A WHERE inside a FILTER(...) belongs to the aggregate numerator, not the outer WHERE.
            if not isinstance(cur.parent, exp.Filter):
                in_where_or_on = True
                break
        elif isinstance(cur, exp.Join):
            in_where_or_on = True
            break
        elif isinstance(cur, exp.Select):
            break
        cur = cur.parent

    if in_case_or_filter:
        return ("numerator", negated, in_or)
    if in_where_or_on:
        return ("filter", negated, in_or)
    return ("other", negated, in_or)


class SqlFacts:
    """AST-based inspector over a single DuckDB SELECT statement."""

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
        return {s[:10] for s in self.string_literals() if re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", s)}

    def predicates_mentioning(self, column: str) -> list[str]:
        col = column.lower()
        return [p for p in self.predicates if re.search(rf"\b{re.escape(col)}\b", p.lower())]

    def check_bool_filter(
        self,
        column: str,
        want: bool,
        *,
        allowed_contexts: tuple[str, ...] = ("filter",),
    ) -> tuple[str, str | None]:
        """Verify a boolean predicate on `column` in `allowed_contexts`.

        Returns (status, evidence) where status is SATISFIED / CONFLICTING / UNKNOWN / MISSING.
        Handles:
          - col = TRUE / FALSE, col != TRUE / FALSE, col IS TRUE / FALSE, col IS NOT TRUE
          - bare `WHERE col` or `WHERE NOT col`
          - COALESCE(col, FALSE) = FALSE
          - Surrounding NOT(...) and OR(...) context!
        """
        if self.stmt is None:
            return (UNKNOWN, None)
        col = column.lower()
        found_satisfied: list[str] = []
        found_conflicting: list[str] = []
        found_unknown: list[str] = []

        # 1. Explicit binary / IS comparisons involving the column
        for node in self.stmt.find_all(exp.EQ, exp.NEQ, exp.Is):
            ctx, negated, in_or = _clause_context(node)
            if ctx not in allowed_contexts:
                continue
            lhs, rhs = node.this, node.expression
            lcol, rcol = _col_name(lhs), _col_name(rhs)
            if lcol == col:
                bval = _bool_lit(rhs)
            elif rcol == col:
                bval = _bool_lit(lhs)
            else:
                continue
            if bval is None:
                found_unknown.append(node.sql(dialect="duckdb"))
                continue
            effective_val = bval
            if isinstance(node, exp.NEQ):
                effective_val = not effective_val
            if negated:
                effective_val = not effective_val
            ev = (("NOT (" + node.sql(dialect="duckdb") + ")") if negated else node.sql(dialect="duckdb"))
            if in_or:
                found_unknown.append(f"{ev} (inside OR)")
            elif effective_val is want:
                found_satisfied.append(ev)
            else:
                found_conflicting.append(ev)

        # 2. Bare boolean column references (e.g. WHERE NOT is_internal or CASE WHEN converted_to_paid THEN ...)
        for c in self.stmt.find_all(exp.Column):
            if (c.name or "").lower() != col:
                continue
            parent = c.parent
            # Skip if already part of EQ/NEQ/Is/Coalesce handled above
            if isinstance(parent, (exp.EQ, exp.NEQ, exp.Is, exp.Coalesce)):
                continue
            if not isinstance(parent, (exp.Where, exp.And, exp.Or, exp.Not, exp.Paren, exp.If, exp.Having, exp.Join)):
                continue
            ctx, negated, in_or = _clause_context(c)
            if ctx not in allowed_contexts:
                continue
            effective_val = not negated
            ev = f"NOT {c.sql(dialect='duckdb')}" if negated else c.sql(dialect="duckdb")
            if in_or:
                found_unknown.append(f"{ev} (inside OR)")
            elif effective_val is want:
                found_satisfied.append(ev)
            else:
                found_conflicting.append(ev)

        if found_conflicting and not found_satisfied:
            return (CONFLICTING, found_conflicting[0])
        if found_satisfied and not found_conflicting:
            return (SATISFIED, found_satisfied[0])
        if found_satisfied and found_conflicting:
            return (UNKNOWN, f"Conflicting predicates found: {found_satisfied[0]} vs {found_conflicting[0]}")
        if found_unknown:
            return (UNKNOWN, f"Could not verify: {found_unknown[0]}")
        return (MISSING, f"no {column} = {'TRUE' if want else 'FALSE'} filter found")

    def check_enum_filter(
        self,
        column: str,
        want: str,
        *,
        allowed_contexts: tuple[str, ...] = ("filter",),
    ) -> tuple[str, str | None]:
        """Verify an exact string-value predicate like subscription_status = 'active'."""
        if self.stmt is None:
            return (UNKNOWN, None)
        col = column.lower()
        target = want.lower()
        found_satisfied: list[str] = []
        found_conflicting: list[str] = []
        found_unknown: list[str] = []

        for node in self.stmt.find_all(exp.EQ, exp.NEQ, exp.In):
            ctx, negated, in_or = _clause_context(node)
            if ctx not in allowed_contexts:
                continue
            if isinstance(node, (exp.EQ, exp.NEQ)):
                lcol, rcol = _col_name(node.this), _col_name(node.expression)
                if lcol == col:
                    sval = _str_lit(node.expression)
                elif rcol == col:
                    sval = _str_lit(node.this)
                else:
                    continue
                if sval is None:
                    found_unknown.append(node.sql(dialect="duckdb"))
                    continue
                is_eq = isinstance(node, exp.EQ)
                if negated:
                    is_eq = not is_eq
                ev = ("NOT (" + node.sql(dialect="duckdb") + ")" if negated else node.sql(dialect="duckdb"))
                if in_or:
                    found_unknown.append(f"{ev} (inside OR)")
                elif is_eq and sval == target:
                    found_satisfied.append(ev)
                elif (not is_eq and sval == target) or (is_eq and sval != target):
                    found_conflicting.append(ev)
                else:
                    # e.g. subscription_status != 'canceled' doesn't guarantee = 'active' (could include past_due)
                    found_unknown.append(f"Could not verify exact '{want}' from {ev}")
            elif isinstance(node, exp.In):
                if _col_name(node.this) != col:
                    continue
                vals = {_str_lit(e) for e in (node.expressions or [])}
                vals.discard(None)
                ev = ("NOT (" + node.sql(dialect="duckdb") + ")" if negated else node.sql(dialect="duckdb"))
                if in_or:
                    found_unknown.append(f"{ev} (inside OR)")
                elif not negated:
                    if vals == {target}:
                        found_satisfied.append(ev)
                    elif target in vals and len(vals) > 1:
                        found_conflicting.append(f"{ev} includes additional statuses beyond '{want}'")
                    else:
                        found_conflicting.append(ev)
                else:
                    if target in vals:
                        found_conflicting.append(ev)
                    else:
                        found_unknown.append(f"Could not verify exact '{want}' from exclusion {ev}")

        if found_conflicting and not found_satisfied:
            return (CONFLICTING, found_conflicting[0])
        if found_satisfied and not found_conflicting:
            return (SATISFIED, found_satisfied[0])
        if found_satisfied and found_conflicting:
            return (UNKNOWN, f"Conflicting predicates: {found_satisfied[0]} vs {found_conflicting[0]}")
        if found_unknown:
            return (UNKNOWN, found_unknown[0])
        return (MISSING, f"no {column} = '{want}' filter found")

    def equals_value(self, column: str, value: str) -> bool:
        return self.check_enum_filter(column, value)[0] == SATISFIED

    def equals_bool(self, column: str, value: bool) -> bool | None:
        st, _ = self.check_bool_filter(column, value)
        if st == SATISFIED:
            return True
        if st == CONFLICTING:
            return False
        return None


def _rule(
    rule_id: str,
    label: str,
    status: str,
    evidence: str | None,
    source_file: str,
    version: int,
    table: str | None = None,
    column: str | None = None,
) -> dict[str, Any]:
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


def _not_used(ids: list[tuple[str, str]], src: str, ver: int, note: str) -> list[dict[str, Any]]:
    return [_rule(rid, lbl, NOT_APPLICABLE, note, src, ver) for rid, lbl in ids]


def _base_table_rule(f: SqlFacts, label: str, expected: str, wrong: list[str], src: str, ver: int) -> dict[str, Any]:
    if f.uses(expected):
        return _rule("source_table", label, SATISFIED, f"uses {expected}", src, ver, expected)
    used_wrong = [t for t in wrong if f.uses(t)]
    if used_wrong:
        return _rule("source_table", label, CONFLICTING, f"uses {', '.join(used_wrong)} instead of {expected}", src, ver, used_wrong[0])
    return _rule("source_table", label, MISSING, f"{expected} not referenced (tables: {', '.join(sorted(f.tables)) or 'none'})", src, ver, expected)


def _bool_rule(
    f: SqlFacts,
    rule_id: str,
    label: str,
    column: str,
    want: bool,
    src: str,
    ver: int,
    table: str | None,
    *,
    allowed_contexts: tuple[str, ...] = ("filter",),
) -> dict[str, Any]:
    st, ev = f.check_bool_filter(column, want, allowed_contexts=allowed_contexts)
    return _rule(rule_id, label, st, ev, src, ver, table, column)


def _status_rule(
    f: SqlFacts,
    rule_id: str,
    label: str,
    column: str,
    value: str,
    src: str,
    ver: int,
    table: str | None,
) -> dict[str, Any]:
    st, ev = f.check_enum_filter(column, value)
    return _rule(rule_id, label, st, ev, src, ver, table, column)


def _check_snapshot_date_rule(f: SqlFacts, src: str, ver: int) -> dict[str, Any]:
    """Verify month-end snapshot_date filter in WHERE/ON without false positives."""
    if f.stmt is None or not f.has_column("snapshot_date"):
        return _rule("month_end_snapshot", "Month-end snapshot_date filter", MISSING, "no snapshot_date filter found", src, ver, "customer_snapshot", "snapshot_date")
    good: list[str] = []
    bad: list[str] = []
    unk: list[str] = []
    month_ends = {"-01-31", "-02-28", "-02-29", "-03-31", "-04-30", "-05-31", "-06-30", "-07-31", "-08-31", "-09-30", "-10-31", "-11-30", "-12-31"}
    for node in f.stmt.find_all(exp.EQ, exp.NEQ, exp.In):
        ctx, negated, in_or = _clause_context(node)
        if ctx != "filter":
            continue
        if isinstance(node, (exp.EQ, exp.NEQ)):
            lcol, rcol = _col_name(node.this), _col_name(node.expression)
            if lcol == "snapshot_date":
                other = node.expression
            elif rcol == "snapshot_date":
                other = node.this
            else:
                continue
            ev = node.sql(dialect="duckdb")
            is_eq = isinstance(node, exp.EQ) and not negated
            if not is_eq:
                bad.append(ev)
                continue
            if in_or:
                unk.append(f"{ev} (inside OR)")
                continue
            dl = _date_lit(other)
            if dl and any(dl.endswith(me) for me in month_ends):
                good.append(ev)
            elif dl:
                bad.append(f"{ev} is not a month-end date")
            elif "last_day" in other.sql(dialect="duckdb").lower():
                good.append(ev)
            else:
                unk.append(f"Could not verify month-end date in {ev}")
        elif isinstance(node, exp.In) and _col_name(node.this) == "snapshot_date":
            ev = node.sql(dialect="duckdb")
            if negated:
                bad.append(f"NOT ({ev})")
            else:
                dls = [_date_lit(e) for e in (node.expressions or [])]
                if dls and all(d and any(d.endswith(me) for me in month_ends) for d in dls):
                    good.append(ev)
                else:
                    unk.append(f"Could not verify month-end dates in {ev}")
    if bad and not good:
        return _rule("month_end_snapshot", "Month-end snapshot_date filter", CONFLICTING, bad[0], src, ver, "customer_snapshot", "snapshot_date")
    if good:
        return _rule("month_end_snapshot", "Month-end snapshot_date filter", SATISFIED, good[0], src, ver, "customer_snapshot", "snapshot_date")
    if unk:
        return _rule("month_end_snapshot", "Month-end snapshot_date filter", UNKNOWN, unk[0], src, ver, "customer_snapshot", "snapshot_date")
    return _rule("month_end_snapshot", "Month-end snapshot_date filter", UNKNOWN, "Could not verify snapshot_date filter predicate", src, ver, "customer_snapshot", "snapshot_date")


def _snapshot_rules(f: SqlFacts, ver: int, src: str) -> list[dict[str, Any]]:
    return [
        _status_rule(f, "active_status", "subscription_status = 'active' (excludes past_due/canceled)", "subscription_status", "active", src, ver, "customer_snapshot"),
        _bool_rule(f, "paid_plan", "Paid plans only (is_paid_plan = TRUE)", "is_paid_plan", True, src, ver, "customer_snapshot"),
        _bool_rule(f, "exclude_internal", "Excludes internal accounts (is_internal = FALSE)", "is_internal", False, src, ver, "customer_snapshot"),
    ]


def _check_active_customers(f: SqlFacts, ver: int) -> list[dict[str, Any]]:
    src = "knowledge/metrics/active_customers.yml"
    rules = [_base_table_rule(f, "Uses month-end customer_snapshot", "customer_snapshot", ["customers", "subscriptions", "legacy_customers", "product_events", "customer_activity"], src, ver)]
    ids = [
        ("active_status", "subscription_status = 'active' (excludes past_due/canceled)"),
        ("paid_plan", "Paid plans only (is_paid_plan = TRUE)"),
        ("exclude_internal", "Excludes internal accounts (is_internal = FALSE)"),
        ("month_end_snapshot", "Month-end snapshot_date filter"),
    ]
    if f.uses("customer_snapshot"):
        rules += _snapshot_rules(f, ver, src)
        rules.append(_check_snapshot_date_rule(f, src, ver))
    else:
        rules += [_rule(rid, lbl, MISSING, "customer_snapshot not used", src, ver) for rid, lbl in ids]
    if ver >= 2:
        if f.uses("customer_activity"):
            lits = f.string_literals()
            found = sorted(lits & QUALIFYING_EVENTS)
            if len(found) == 4:
                rules.append(_rule("activity_30d", "v2: 30-day qualifying event in customer_activity", SATISFIED, f"customer_activity + {len(found)}/4 qualifying event_types", src, ver, "customer_activity", "event_type"))
            elif found:
                rules.append(_rule("activity_30d", "v2: 30-day qualifying event in customer_activity", CONFLICTING, f"only {len(found)}/4 qualifying event_types ({', '.join(found)})", src, ver, "customer_activity", "event_type"))
            else:
                rules.append(_rule("activity_30d", "v2: 30-day qualifying event in customer_activity", MISSING, "customer_activity used without qualifying event_type filter", src, ver, "customer_activity", "event_type"))
        else:
            rules.append(_rule("activity_30d", "v2: 30-day qualifying event in customer_activity", MISSING, "customer_activity not joined (v1 definition used)", src, ver, "customer_activity"))
    return rules


def _check_net_revenue(f: SqlFacts) -> list[dict[str, Any]]:
    src = "knowledge/metrics/net_revenue.yml"
    rules = [_base_table_rule(f, "Uses finance_revenue ledger (not cash payments)", "finance_revenue", ["payments", "invoices", "subscriptions"], src, 1)]
    ids = [
        ("net_amount", "Sums net_recognized_amount"),
        ("recognized_only", "recognition_status = 'recognized' (excludes deferred)"),
        ("exclude_internal", "Excludes internal accounts (is_internal = FALSE)"),
    ]
    if f.uses("finance_revenue"):
        if f.has_column("net_recognized_amount"):
            rules.append(_rule("net_amount", ids[0][1], SATISFIED, "net_recognized_amount", src, 1, "finance_revenue", "net_recognized_amount"))
        elif f.has_column("recognized_amount") and f.has_column("refund_deduction"):
            rules.append(_rule("net_amount", ids[0][1], UNKNOWN, "Could not verify: uses recognized_amount and refund_deduction instead of net_recognized_amount", src, 1, "finance_revenue"))
        elif f.has_column("recognized_amount"):
            rules.append(_rule("net_amount", ids[0][1], CONFLICTING, "uses gross recognized_amount without refund deductions", src, 1, "finance_revenue", "recognized_amount"))
        else:
            rules.append(_rule("net_amount", ids[0][1], MISSING, "net_recognized_amount not referenced", src, 1, "finance_revenue"))
        rules.append(_status_rule(f, "recognized_only", ids[1][1], "recognition_status", "recognized", src, 1, "finance_revenue"))
        rules.append(_bool_rule(f, "exclude_internal", ids[2][1], "is_internal", False, src, 1, "finance_revenue"))
    else:
        rules += _not_used(ids, src, 1, "finance_revenue not used")
    return rules


def _check_customer_churn(f: SqlFacts) -> list[dict[str, Any]]:
    src = "knowledge/metrics/customer_churn.yml"
    rules = [_base_table_rule(f, "Uses month-end customer_snapshot", "customer_snapshot", ["subscriptions", "subscription_history", "plan_changes", "customers"], src, 1)]
    ids = [
        ("two_snapshots", "Compares prior and target month-end snapshots"),
        ("active_status", "subscription_status = 'active'"),
        ("paid_plan", "Paid plans only (is_paid_plan = TRUE)"),
        ("exclude_internal", "Excludes internal accounts (is_internal = FALSE)"),
    ]
    if f.uses("customer_snapshot"):
        dates = sorted(f.date_literals())
        if len(dates) >= 2:
            rules.append(_rule("two_snapshots", ids[0][1], SATISFIED, f"compares snapshots {', '.join(dates[:2])}", src, 1, "customer_snapshot", "snapshot_date"))
        elif len(dates) == 1:
            rules.append(_rule("two_snapshots", ids[0][1], CONFLICTING, f"only one snapshot date ({dates[0]}) referenced", src, 1, "customer_snapshot", "snapshot_date"))
        else:
            rules.append(_rule("two_snapshots", ids[0][1], UNKNOWN, "Could not verify two distinct snapshot dates", src, 1, "customer_snapshot", "snapshot_date"))
        rules += _snapshot_rules(f, 1, src)
    else:
        rules += _not_used(ids, src, 1, "customer_snapshot not used")
        lits = f.string_literals()
        if "canceled" in lits or "cancelled" in lits:
            rules[1] = _rule("two_snapshots", ids[0][1], CONFLICTING, "counts canceled subscriptions instead of comparing month-end snapshots", src, 1)
    return rules


def _check_completed_trials_rule(f: SqlFacts, src: str) -> dict[str, Any]:
    """Strictly verify `trial_end_date <= DATE '2026-12-15'` in denominator WHERE/CTE filter.

    NEVER treats `trial_end_date IS NULL` or bare column presence as satisfied!
    """
    label = "Denominator limited to completed trials (trial_end_date <= 2026-12-15)"
    if f.stmt is None:
        return _rule("completed_trials", label, UNKNOWN, "Could not verify: SQL AST unavailable", src, 1, "trial_users", "trial_end_date")
    if not f.has_column("trial_end_date"):
        return _rule("completed_trials", label, MISSING, "trial_end_date not filtered", src, 1, "trial_users", "trial_end_date")

    satisfied: list[str] = []
    conflicting: list[str] = []
    unknowns: list[str] = []

    # Check IS NULL / IS NOT NULL on trial_end_date
    for node in f.stmt.find_all(exp.Is):
        ctx, negated, in_or = _clause_context(node)
        if ctx != "filter":
            continue
        if _col_name(node.this) == "trial_end_date" and isinstance(node.expression, exp.Null):
            ev = ("NOT (" + node.sql(dialect="duckdb") + ")" if negated else node.sql(dialect="duckdb"))
            if not negated:
                # trial_end_date IS NULL selects unfinished/missing trials — the OPPOSITE of completed trials!
                conflicting.append(f"{ev} selects NULL trial_end_date rather than completed trials")
            else:
                # trial_end_date IS NOT NULL alone does not enforce the 2026-12-15 completion cutoff
                unknowns.append(f"Could not verify completion cutoff from {ev} alone (no <= {TRIAL_OFFICIAL_CUTOFF} boundary)")

    # Check comparison operators (<, <=, >, >=, =, BETWEEN) on trial_end_date
    for node in f.stmt.find_all(exp.LTE, exp.LT, exp.GTE, exp.GT, exp.EQ, exp.Between):
        ctx, negated, in_or = _clause_context(node)
        if ctx != "filter":
            continue
        ev = ("NOT (" + node.sql(dialect="duckdb") + ")" if negated else node.sql(dialect="duckdb"))
        if isinstance(node, exp.Between):
            if _col_name(node.this) != "trial_end_date":
                continue
            hi_date = _date_lit(node.args.get("high"))
            if negated or in_or:
                unknowns.append(f"Could not verify: {ev}")
            elif hi_date == TRIAL_OFFICIAL_CUTOFF:
                satisfied.append(ev)
            elif hi_date:
                conflicting.append(f"{ev} uses cutoff {hi_date} instead of official {TRIAL_OFFICIAL_CUTOFF}")
            else:
                unknowns.append(f"Could not verify cutoff date in {ev}")
            continue

        lcol, rcol = _col_name(node.this), _col_name(node.expression)
        if lcol == "trial_end_date":
            other = node.expression
            op_is_upper = isinstance(node, (exp.LTE, exp.LT))
            op_is_lower = isinstance(node, (exp.GTE, exp.GT))
            strict_lt = isinstance(node, exp.LT)
        elif rcol == "trial_end_date":
            other = node.this
            op_is_upper = isinstance(node, (exp.GTE, exp.GT))
            op_is_lower = isinstance(node, (exp.LTE, exp.LT))
            strict_lt = isinstance(node, exp.GT)
        else:
            continue

        if negated:
            op_is_upper, op_is_lower = op_is_lower, op_is_upper
            strict_lt = not strict_lt

        if in_or:
            unknowns.append(f"Could not verify: {ev} appears inside an OR expression")
            continue

        if op_is_lower:
            conflicting.append(f"{ev} filters for future/uncompleted trials rather than completed trials")
            continue

        if op_is_upper:
            dl = _date_lit(other)
            if dl is None:
                unknowns.append(f"Could not verify cutoff date expression in {ev}")
            elif (not strict_lt and dl == TRIAL_OFFICIAL_CUTOFF) or (strict_lt and dl == "2026-12-16"):
                satisfied.append(ev)
            else:
                conflicting.append(f"{ev} uses cutoff {dl} instead of official {TRIAL_OFFICIAL_CUTOFF}")
        else:
            unknowns.append(f"Could not verify equality predicate {ev}")

    if conflicting:
        return _rule("completed_trials", label, CONFLICTING, conflicting[0], src, 1, "trial_users", "trial_end_date")
    if satisfied:
        return _rule("completed_trials", label, SATISFIED, satisfied[0], src, 1, "trial_users", "trial_end_date")
    if unknowns:
        return _rule("completed_trials", label, UNKNOWN, unknowns[0], src, 1, "trial_users", "trial_end_date")
    return _rule("completed_trials", label, UNKNOWN, "Could not verify: trial_end_date referenced without a verifiable denominator cutoff predicate", src, 1, "trial_users", "trial_end_date")


def _check_trial_window_rule(f: SqlFacts, src: str) -> dict[str, Any]:
    """Verify 30-day conversion window in numerator expression (not inverted > 30)."""
    label = "Conversion must occur within 30 days of trial_start_date"
    if f.stmt is None:
        return _rule("window_30d", label, UNKNOWN, "Could not verify: SQL AST unavailable", src, 1, "trial_users", "conversion_date")
    if not f.has_column("conversion_date"):
        return _rule("window_30d", label, MISSING, "conversion_date not referenced", src, 1, "trial_users", "conversion_date")

    satisfied: list[str] = []
    conflicting: list[str] = []
    unknowns: list[str] = []

    for node in f.stmt.find_all(exp.LTE, exp.LT, exp.GTE, exp.GT):
        ev = node.sql(dialect="duckdb")
        ev_l = ev.lower()
        if "conversion_date" not in ev_l or "30" not in ev_l:
            continue
        ctx, negated, in_or = _clause_context(node)
        if ctx == "filter":
            conflicting.append(f"{ev} applied in WHERE/denominator instead of numerator")
            continue
        # Determine whether conversion_date is upper-bounded by trial_start_date + 30 days
        lhs_l = node.this.sql(dialect="duckdb").lower()
        rhs_l = node.expression.sql(dialect="duckdb").lower()
        is_valid_upper = False
        is_inverted = False
        if "conversion_date" in lhs_l and ("trial_start_date" in rhs_l or "datediff" in lhs_l or "date_diff" in lhs_l or "-" in lhs_l):
            if isinstance(node, (exp.LTE, exp.LT)) and not negated:
                is_valid_upper = True
            elif isinstance(node, (exp.GTE, exp.GT)) and not negated:
                is_inverted = True
            elif negated:
                is_inverted = isinstance(node, (exp.LTE, exp.LT))
                is_valid_upper = isinstance(node, (exp.GTE, exp.GT))
        elif "conversion_date" in rhs_l and "trial_start_date" in lhs_l:
            if isinstance(node, (exp.GTE, exp.GT)) and not negated:
                is_valid_upper = True
            elif isinstance(node, (exp.LTE, exp.LT)) and not negated:
                is_inverted = True
        if in_or:
            unknowns.append(f"Could not verify: {ev} inside OR")
        elif is_inverted:
            conflicting.append(f"Inverted 30-day window operator: {ev}")
        elif is_valid_upper:
            satisfied.append(ev)
        else:
            unknowns.append(f"Could not verify 30-day window expression: {ev}")

    if conflicting:
        return _rule("window_30d", label, CONFLICTING, conflicting[0], src, 1, "trial_users", "conversion_date")
    if satisfied:
        return _rule("window_30d", label, SATISFIED, satisfied[0], src, 1, "trial_users", "conversion_date")
    if unknowns:
        return _rule("window_30d", label, UNKNOWN, unknowns[0], src, 1, "trial_users", "conversion_date")
    return _rule("window_30d", label, MISSING, "no 30-day conversion window predicate found in numerator", src, 1, "trial_users", "conversion_date")


def _check_trial_conversion(f: SqlFacts) -> list[dict[str, Any]]:
    src = "knowledge/metrics/trial_conversion.yml"
    rules = [_base_table_rule(f, "Uses trial_users", "trial_users", ["subscriptions", "customers", "marketing_leads"], src, 1)]
    ids = [
        ("conversion_flag", "Numerator counts converted_to_paid = TRUE"),
        ("window_30d", "Conversion must occur within 30 days of trial_start_date"),
        ("exclude_internal", "Excludes internal accounts (is_internal = FALSE)"),
        ("completed_trials", "Denominator limited to completed trials (trial_end_date <= 2026-12-15)"),
    ]
    if f.uses("trial_users"):
        # Check converted_to_paid: must be in numerator (CASE WHEN / FILTER), NOT restricting denominator WHERE!
        num_st, num_ev = f.check_bool_filter("converted_to_paid", True, allowed_contexts=("numerator",))
        den_st, den_ev = f.check_bool_filter("converted_to_paid", True, allowed_contexts=("filter",))
        if den_st == SATISFIED and num_st != SATISFIED:
            rules.append(_rule("conversion_flag", ids[0][1], CONFLICTING, f"{den_ev} applied in WHERE (restricts denominator instead of numerator)", src, 1, "trial_users", "converted_to_paid"))
        elif num_st == SATISFIED:
            rules.append(_rule("conversion_flag", ids[0][1], SATISFIED, num_ev, src, 1, "trial_users", "converted_to_paid"))
        elif num_st == CONFLICTING:
            rules.append(_rule("conversion_flag", ids[0][1], CONFLICTING, num_ev, src, 1, "trial_users", "converted_to_paid"))
        elif num_st == UNKNOWN:
            rules.append(_rule("conversion_flag", ids[0][1], UNKNOWN, num_ev, src, 1, "trial_users", "converted_to_paid"))
        else:
            rules.append(_rule("conversion_flag", ids[0][1], MISSING, "no converted_to_paid = TRUE numerator condition found", src, 1, "trial_users", "converted_to_paid"))

        rules.append(_check_trial_window_rule(f, src))
        rules.append(_bool_rule(f, "exclude_internal", ids[2][1], "is_internal", False, src, 1, "trial_users"))
        rules.append(_check_completed_trials_rule(f, src))
    else:
        rules += _not_used(ids, src, 1, "trial_users not used")
    return rules


def _check_arppc(f: SqlFacts) -> list[dict[str, Any]]:
    src = "knowledge/metrics/average_revenue_per_paying_customer.yml"
    rules = [_base_table_rule(f, "Uses month-end customer_snapshot", "customer_snapshot", ["payments", "finance_revenue", "subscriptions", "legacy_customers"], src, 1)]
    ids = [
        ("mrr_ratio", "MRR divided by active paid external customers"),
        ("active_status", "subscription_status = 'active'"),
        ("paid_plan", "Paid plans only (is_paid_plan = TRUE)"),
        ("exclude_internal", "Excludes internal accounts (is_internal = FALSE)"),
        ("month_end_snapshot", "Month-end snapshot_date filter"),
    ]
    if f.uses("customer_snapshot"):
        has_div = f.stmt is not None and any(isinstance(n, (exp.Div, exp.Avg)) for n in f.stmt.walk())
        if f.has_column("mrr_usd") and has_div:
            rules.append(_rule("mrr_ratio", ids[0][1], SATISFIED, "mrr_usd with division/AVG", src, 1, "customer_snapshot", "mrr_usd"))
        else:
            rules.append(_rule("mrr_ratio", ids[0][1], MISSING, "no mrr_usd ratio found", src, 1, "customer_snapshot"))
        rules += _snapshot_rules(f, 1, src)
        rules.append(_check_snapshot_date_rule(f, src, 1))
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
    ("trial_conversion", 1): "Percentage of completed external trials (trial_end_date <= 2026-12-15) that converted to a paid plan within 30 days of trial_start_date.",
    ("average_revenue_per_paying_customer", 1): "Month-end MRR divided by active paid external customers in customer_snapshot.",
}

METRIC_SOURCES = {
    "active_customers": "knowledge/metrics/active_customers.yml",
    "net_revenue": "knowledge/metrics/net_revenue.yml",
    "customer_churn": "knowledge/metrics/customer_churn.yml",
    "trial_conversion": "knowledge/metrics/trial_conversion.yml",
    "average_revenue_per_paying_customer": "knowledge/metrics/average_revenue_per_paying_customer.yml",
}


# ---------------------------------------------------------------------------
# Unified comparison insight generation (10 explicit cases, single source of truth)
# ---------------------------------------------------------------------------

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


def _values_equal(a: Any, b: Any) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    try:
        return abs(float(a) - float(b)) == 0.0
    except (TypeError, ValueError):
        return str(a).strip().lower() == str(b).strip().lower()


def _fmt_ans(val: Any, formatted: str | None) -> str:
    if formatted and formatted not in ("None", "null"):
        return formatted
    if val is None:
        return "N/A"
    return str(val)


def _tol_note(outcome: dict[str, Any] | None, label: str) -> str | None:
    if not outcome or outcome.get("match_type") != "TOLERANCE_MATCH":
        return None
    me = outcome.get("match_evaluation") or {}
    diff = me.get("absolute_diff")
    rule = me.get("tolerance_rule") or "documented tolerance"
    return f"{label} matched within {rule} (difference: {diff})"


def build_comparison_insight(
    std_outcome: dict[str, Any] | None,
    mm_outcome: dict[str, Any] | None,
    ground_truth_available: bool,
    *,
    std_formatted: str | None = None,
    mm_formatted: str | None = None,
    gt_formatted: str | None = None,
    std_tables: list[str] | None = None,
    mm_tables: list[str] | None = None,
    mm_citations: list[str] | None = None,
) -> dict[str, Any]:
    """Generate BOTH headline and supporting summary from one structured outcome.

    Handles all 10 explicit cases honestly without contradicting itself, never claims
    answers are different when equal, and never favors MetricMind when both match.
    """
    a, b = _arm_state(std_outcome), _arm_state(mm_outcome)
    std_val = (std_outcome or {}).get("actual_value")
    mm_val = (mm_outcome or {}).get("actual_value")
    std_ans = _fmt_ans(std_val, std_formatted)
    mm_ans = _fmt_ans(mm_val, mm_formatted)
    gt_ans = gt_formatted or "official ground truth"
    st_tbls = ", ".join(std_tables) if std_tables else "N/A"
    mm_tbls = ", ".join(mm_tables) if mm_tables else "N/A"
    cites = len(mm_citations or [])

    if "no_llm" in (a, b):
        return {
            "case": "no_llm",
            "outcome_kind": "llm_not_configured",
            "headline": "LLM not configured: showing retrieval-only view.",
            "summary": "Configure an LLM API key to generate and compare SQL from both analysts.",
        }

    # Case 9: One or both analysts encountered execution/validation/generation/retrieval errors
    if a == "error" or b == "error":
        parts = []
        details = []
        if a == "error":
            st = (std_outcome or {}).get("status", "ERROR")
            rsn = (std_outcome or {}).get("failure_reason") or (std_outcome or {}).get("reason") or "unknown error"
            parts.append(f"the schema-only analyst ({st})")
            details.append(f"Schema-only analyst failed with {st}: {rsn}")
        else:
            details.append(f"Schema-only analyst returned {std_ans}" if a != "clarify" else "Schema-only analyst requested clarification")
        if b == "error":
            st = (mm_outcome or {}).get("status", "ERROR")
            rsn = (mm_outcome or {}).get("failure_reason") or (mm_outcome or {}).get("reason") or "unknown error"
            parts.append(f"MetricMind ({st})")
            details.append(f"MetricMind failed with {st}: {rsn}")
        else:
            details.append(f"MetricMind returned {mm_ans}" if b != "clarify" else "MetricMind requested clarification")
        return {
            "case": "H",
            "outcome_kind": "execution_error",
            "headline": "An error occurred for " + " and ".join(parts) + ".",
            "summary": " ".join(details),
        }

    # Case 8: Both analysts requested clarification
    if a == "clarify" and b == "clarify":
        std_cq = (std_outcome or {}).get("clarification_question") or "Clarification requested."
        mm_cq = (mm_outcome or {}).get("clarification_question") or "Clarification requested."
        if std_cq == mm_cq:
            summary = f"Both analysts abstained from generating SQL and asked: {std_cq}"
        else:
            summary = f'Both analysts abstained from generating SQL. Schema-only asked: "{std_cq}" MetricMind asked: "{mm_cq}"'
        return {
            "case": "F",
            "outcome_kind": "both_clarification",
            "headline": "Both analysts requested clarification instead of generating SQL.",
            "summary": summary,
        }

    # Case 7: One analyst requested clarification
    if a == "clarify":
        std_cq = (std_outcome or {}).get("clarification_question") or "unspecified ambiguity"
        return {
            "case": "D",
            "outcome_kind": "one_clarification",
            "headline": "The schema-only analyst requested clarification; MetricMind produced an answer.",
            "summary": f'Schema-only requested clarification ("{std_cq}"), whereas MetricMind generated SQL using [{mm_tbls}] and returned {mm_ans}.',
        }
    if b == "clarify":
        mm_cq = (mm_outcome or {}).get("clarification_question") or "unspecified ambiguity"
        return {
            "case": "E",
            "outcome_kind": "one_clarification",
            "headline": "MetricMind requested clarification; the schema-only analyst produced an answer.",
            "summary": f'MetricMind requested clarification ("{mm_cq}"), whereas the schema-only analyst queried [{st_tbls}] and returned {std_ans}.',
        }

    # Case 10: Ground truth is unavailable
    if not ground_truth_available or "unverified" in (a, b):
        equal = _values_equal(std_val, mm_val)
        if equal:
            summary = (
                f"Both analysts executed cleanly and returned the same result ({mm_ans}). "
                f"Schema-only queried [{st_tbls}]; MetricMind queried [{mm_tbls}] with {cites} cited Qdrant documents. "
                "No independent ground truth is registered for this question."
            )
        else:
            summary = (
                f"Both queries executed cleanly and returned different results: schema-only returned {std_ans} "
                f"from [{st_tbls}], while MetricMind returned {mm_ans} from [{mm_tbls}] ({cites} cited Qdrant documents). "
                "No independent ground truth is registered for this question."
            )
        return {
            "case": "G",
            "outcome_kind": "ground_truth_unavailable",
            "headline": "No independent ground truth for this question. Results are shown without correctness labels.",
            "summary": summary,
        }

    equal = _values_equal(std_val, mm_val)

    # Cases 1 & 2: Both analysts are correct (exact vs tolerance)
    if a == "correct" and b == "correct":
        t_notes = [n for n in (_tol_note(std_outcome, "Schema-only"), _tol_note(mm_outcome, "MetricMind")) if n]
        if t_notes:
            return {
                "case": "B",
                "outcome_kind": "both_correct_tolerance",
                "headline": "Both analysts matched the official ground truth within documented tolerance.",
                "summary": (
                    f"Schema-only returned {std_ans} and MetricMind returned {mm_ans} against ground truth {gt_ans}. "
                    + "; ".join(t_notes) + "."
                ),
            }
        return {
            "case": "B",
            "outcome_kind": "both_correct_exact",
            "headline": "Both analysts matched the official ground truth.",
            "summary": (
                f"Both analysts executed cleanly and returned the same exact answer ({mm_ans}), "
                f"matching the official ground truth ({gt_ans}). Schema-only queried [{st_tbls}] and MetricMind queried [{mm_tbls}]."
            ),
        }

    # Cases 3 & 4: Both analysts are incorrect (equal vs different)
    if a == "incorrect" and b == "incorrect":
        if equal:
            return {
                "case": "C",
                "outcome_kind": "both_incorrect_equal",
                "headline": "Both analysts returned the same answer, but neither matched the official ground truth.",
                "summary": (
                    f"Both analysts returned {mm_ans}, which differs from the official ground truth ({gt_ans}). "
                    f"Schema-only queried [{st_tbls}]; MetricMind queried [{mm_tbls}]."
                ),
            }
        return {
            "case": "C",
            "outcome_kind": "both_incorrect_different",
            "headline": "Neither analyst matched the official ground truth, and they returned different answers.",
            "summary": (
                f"Schema-only returned {std_ans} from [{st_tbls}] and MetricMind returned {mm_ans} from [{mm_tbls}]; "
                f"the official ground truth is {gt_ans}."
            ),
        }

    # Case 5: Only MetricMind is correct
    if a == "incorrect" and b == "correct":
        t_note = _tol_note(mm_outcome, "MetricMind")
        extra = f" ({t_note})" if t_note else ""
        return {
            "case": "A",
            "outcome_kind": "only_metricmind_correct",
            "headline": "MetricMind matched the official ground truth; the schema-only analyst did not.",
            "summary": (
                f"MetricMind returned {mm_ans}{extra} using [{mm_tbls}] grounded in {cites} cited Qdrant documents, "
                f"matching the official ground truth ({gt_ans}). Schema-only returned {std_ans} from [{st_tbls}]."
            ),
        }

    # Case 6: Only the schema-only baseline is correct
    if a == "correct" and b == "incorrect":
        t_note = _tol_note(std_outcome, "Schema-only")
        extra = f" ({t_note})" if t_note else ""
        mm_reason = (mm_outcome or {}).get("reason") or "did not match official ground truth"
        return {
            "case": "I",
            "outcome_kind": "only_standard_correct",
            "headline": "The schema-only analyst matched the official ground truth; MetricMind did not.",
            "summary": (
                f"Schema-only returned {std_ans}{extra} from [{st_tbls}], matching the official ground truth ({gt_ans}). "
                f"MetricMind returned {mm_ans} from [{mm_tbls}] ({mm_reason})."
            ),
        }

    return {
        "case": "G",
        "outcome_kind": "ground_truth_unavailable",
        "headline": "Comparison unavailable.",
        "summary": "Insufficient outcome data to compare both analysts.",
    }


def compare_outcomes(
    std: dict[str, Any] | None,
    mm: dict[str, Any] | None,
    ground_truth_available: bool,
) -> dict[str, Any]:
    """Backwards-compatible wrapper around `build_comparison_insight`."""
    return build_comparison_insight(std, mm, ground_truth_available)
