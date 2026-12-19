"""Deterministic synthetic SaaS warehouse generator for NovaMetrics.

Generates 16 relationally consistent physical tables in DuckDB using a fixed
random seed, covering historical reporting periods through December 2026.
"""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from pathlib import Path
import duckdb
import numpy as np
import pandas as pd

from metricmind.config import get_settings

PHYSICAL_TABLES = [
    "customer_plans",
    "employees",
    "customers",
    "subscriptions",
    "subscription_history",
    "customer_snapshot",
    "customer_activity",
    "product_events",
    "invoices",
    "payments",
    "refunds",
    "finance_revenue",
    "trial_users",
    "plan_changes",
    "legacy_customers",
    "marketing_leads",
]


def _month_ends(start_year: int, start_month: int, end_year: int, end_month: int) -> list[date]:
    result: list[date] = []
    y, m = start_year, start_month
    while (y, m) <= (end_year, end_month):
        last_day = calendar.monthrange(y, m)[1]
        result.append(date(y, m, last_day))
        m += 1
        if m > 12:
            m = 1
            y += 1
    return result


def generate_warehouse(db_path: Path | None = None, seed: int | None = None) -> dict[str, int]:
    """Generate the complete NovaMetrics DuckDB database deterministically."""
    settings = get_settings()
    target_path = Path(db_path) if db_path else settings.duckdb_path
    rng_seed = settings.dataset_seed if seed is None else seed
    rng = np.random.default_rng(rng_seed)

    target_path.parent.mkdir(parents=True, exist_ok=True)
    if target_path.exists():
        target_path.unlink()
    wal_path = Path(str(target_path) + ".wal")
    if wal_path.exists():
        wal_path.unlink()

    # 1. customer_plans
    plans_df = pd.DataFrame(
        [
            (1, "Free", "free", 0.0, 0.0, False, date(2023, 1, 1)),
            (2, "Starter", "starter", 49.0, 490.0, True, date(2023, 1, 1)),
            (3, "Growth", "growth", 199.0, 1990.0, True, date(2023, 1, 1)),
            (4, "Enterprise", "enterprise", 799.0, 7990.0, True, date(2023, 1, 1)),
        ],
        columns=[
            "plan_id",
            "plan_name",
            "plan_tier",
            "monthly_price_usd",
            "annual_price_usd",
            "is_paid",
            "created_at",
        ],
    )
    plan_price_map = {1: 0.0, 2: 49.0, 3: 199.0, 4: 799.0}
    plan_prices_arr = np.array([0.0, 0.0, 49.0, 199.0, 799.0], dtype=np.float64)

    # 2. employees
    n_emp = 120
    depts = ["Engineering", "Finance", "Sales", "Product", "Customer Success", "Marketing", "Data"]
    roles = ["IC", "Senior", "Staff", "Manager", "Director"]
    emp_hire_offsets = rng.integers(0, 1200, size=n_emp)
    employees_df = pd.DataFrame(
        {
            "employee_id": np.arange(1, n_emp + 1, dtype=np.int64),
            "email": [f"emp{i}@novametrics.io" for i in range(1, n_emp + 1)],
            "department": rng.choice(depts, size=n_emp),
            "role": rng.choice(roles, size=n_emp, p=[0.35, 0.30, 0.15, 0.14, 0.06]),
            "is_active": rng.random(n_emp) < 0.92,
            "hire_date": [date(2023, 1, 1) + timedelta(days=int(d)) for d in emp_hire_offsets],
        }
    )

    # 3. customers (15,000 total, ~350 internal test/QA/employee accounts)
    n_customers = 15_000
    cust_ids = np.arange(1, n_customers + 1, dtype=np.int64)
    is_internal = rng.random(n_customers) < 0.024  # ~360 internal accounts
    segments = rng.choice(["SMB", "Mid-Market", "Enterprise"], size=n_customers, p=[0.62, 0.28, 0.10])
    countries = rng.choice(["US", "CA", "UK", "DE", "FR", "AU", "IN", "SG"], size=n_customers, p=[0.52, 0.09, 0.11, 0.07, 0.05, 0.06, 0.06, 0.04])

    # Signup dates between 2023-06-01 and 2026-12-15 (skewed so ~11k exist by start of 2026)
    base_start = date(2023, 6, 1)
    max_signup_days = (date(2026, 12, 15) - base_start).days
    signup_offsets = (rng.beta(1.6, 1.1, size=n_customers) * max_signup_days).astype(int)
    signup_dates = [base_start + timedelta(days=int(d)) for d in signup_offsets]

    # Assign lifecycle archetypes to each customer:
    # 0: free_only (22%)
    # 1: trial_never_converted (14%)
    # 2: active_paid (44%)
    # 3: churned_paid (15%)
    # 4: past_due_or_paused (5%)
    archetypes = rng.choice([0, 1, 2, 3, 4], size=n_customers, p=[0.22, 0.14, 0.44, 0.15, 0.05])

    # Initial plan per customer based on segment and archetype
    plan_ids = np.ones(n_customers, dtype=np.int64)
    for i in range(n_customers):
        arch = archetypes[i]
        if arch in (0, 1):
            plan_ids[i] = 1
        else:
            seg = segments[i]
            if seg == "SMB":
                plan_ids[i] = rng.choice([2, 3], p=[0.75, 0.25])
            elif seg == "Mid-Market":
                plan_ids[i] = rng.choice([2, 3, 4], p=[0.20, 0.65, 0.15])
            else:
                plan_ids[i] = rng.choice([3, 4], p=[0.30, 0.70])

    # Churn dates for archetype 3 (must be >= signup_date + 35 days and <= 2026-12-20)
    end_horizon = date(2026, 12, 31)
    churn_dates: list[date | None] = [None] * n_customers
    for i in range(n_customers):
        if archetypes[i] == 3:
            min_churn = signup_dates[i] + timedelta(days=35)
            if min_churn >= date(2026, 12, 20):
                # Convert to active_paid if signed up too late to churn
                archetypes[i] = 2
            else:
                span = (date(2026, 12, 20) - min_churn).days
                # Slightly higher density in 2026 for realistic monthly churn
                offset = int((rng.beta(1.8, 1.1)) * span)
                churn_dates[i] = min_churn + timedelta(days=offset)

    # Deliberately make customers.status slightly noisy/ambiguous vs subscription_status
    # (e.g., free users and some trialing users have customers.status = 'active')
    cust_status: list[str] = []
    for i in range(n_customers):
        arch = archetypes[i]
        if arch == 0:
            cust_status.append("active" if rng.random() < 0.75 else "inactive")
        elif arch == 1:
            cust_status.append("trial" if rng.random() < 0.45 else "inactive")
        elif arch == 2:
            cust_status.append("active")
        elif arch == 3:
            cust_status.append("churned")
        else:
            cust_status.append("active" if rng.random() < 0.5 else "suspended")

    customers_df = pd.DataFrame(
        {
            "customer_id": cust_ids,
            "company_name": [
                f"NovaMetrics Internal QA {i}" if is_internal[i - 1] else f"AcmeOrg {i:05d}"
                for i in cust_ids
            ],
            "email": [
                f"qa_acct_{i}@novametrics.io" if is_internal[i - 1] else f"billing{i}@org{i:05d}.com"
                for i in cust_ids
            ],
            "segment": segments,
            "country": countries,
            "status": cust_status,
            "is_internal": is_internal,
            "signup_date": signup_dates,
            "created_at": signup_dates,
        }
    )

    # 4. subscriptions & 5. subscription_history
    sub_rows = []
    hist_rows = []
    sub_id = 1
    hist_id = 1
    cust_primary_sub: dict[int, tuple[int, int, float, str, date, date | None]] = {}

    billing_cycles = rng.choice(["monthly", "annual"], size=n_customers, p=[0.76, 0.24])

    for i in range(n_customers):
        cid = int(cust_ids[i])
        arch = int(archetypes[i])
        sdate = signup_dates[i]
        pid = int(plan_ids[i])
        mrr = plan_price_map[pid]
        bcycle = str(billing_cycles[i])

        if arch == 0:
            # Free plan subscription
            sub_rows.append((sub_id, cid, 1, "active", "monthly", 0.0, sdate, None, None, sdate))
            hist_rows.append((hist_id, sub_id, cid, 1, "active", 0.0, sdate, None, "new"))
            cust_primary_sub[cid] = (sub_id, 1, 0.0, "active", sdate, None)
            sub_id += 1
            hist_id += 1
        elif arch == 1:
            # Trialing or expired trial
            t_end = min(sdate + timedelta(days=14), end_horizon)
            st = "trialing" if t_end >= date(2026, 11, 15) else "canceled"
            sub_rows.append((sub_id, cid, 2, st, "monthly", 0.0, sdate, t_end if st == "canceled" else None, t_end if st == "canceled" else None, sdate))
            hist_rows.append((hist_id, sub_id, cid, 2, st, 0.0, sdate, t_end if st == "canceled" else None, "new"))
            cust_primary_sub[cid] = (sub_id, 2, 0.0, st, sdate, t_end if st == "canceled" else None)
            sub_id += 1
            hist_id += 1
        elif arch == 2:
            # Active paid
            sub_rows.append((sub_id, cid, pid, "active", bcycle, mrr, sdate, None, None, sdate))
            hist_rows.append((hist_id, sub_id, cid, pid, "active", mrr, sdate, None, "new"))
            cust_primary_sub[cid] = (sub_id, pid, mrr, "active", sdate, None)
            sub_id += 1
            hist_id += 1
        elif arch == 3:
            # Churned paid
            cdate = churn_dates[i]
            sub_rows.append((sub_id, cid, pid, "canceled", bcycle, mrr, sdate, cdate, cdate, sdate))
            hist_rows.append((hist_id, sub_id, cid, pid, "active", mrr, sdate, cdate, "new"))
            hist_id += 1
            hist_rows.append((hist_id, sub_id, cid, pid, "canceled", 0.0, cdate, None, "cancel"))
            cust_primary_sub[cid] = (sub_id, pid, mrr, "canceled", sdate, cdate)
            sub_id += 1
            hist_id += 1
        else:
            # past_due or paused
            st = "past_due" if rng.random() < 0.65 else "paused"
            sub_rows.append((sub_id, cid, pid, st, bcycle, mrr, sdate, None, None, sdate))
            hist_rows.append((hist_id, sub_id, cid, pid, st, mrr, sdate, None, "new"))
            cust_primary_sub[cid] = (sub_id, pid, mrr, st, sdate, None)
            sub_id += 1
            hist_id += 1

    subscriptions_df = pd.DataFrame(
        sub_rows,
        columns=[
            "subscription_id",
            "customer_id",
            "plan_id",
            "status",
            "billing_cycle",
            "mrr_usd",
            "start_date",
            "end_date",
            "canceled_at",
            "created_at",
        ],
    )
    subscription_history_df = pd.DataFrame(
        hist_rows,
        columns=[
            "history_id",
            "subscription_id",
            "customer_id",
            "plan_id",
            "status",
            "mrr_usd",
            "effective_from",
            "effective_to",
            "change_reason",
        ],
    )

    # 6. customer_snapshot (monthly month-end snapshots Jan 2025 -> Dec 2026)
    month_ends = _month_ends(2025, 1, 2026, 12)
    snap_dates_list = []
    snap_cids = []
    snap_pids = []
    snap_status = []
    snap_is_paid = []
    snap_is_internal = []
    snap_mrr = []

    signup_arr = np.array(signup_dates)
    churn_arr = np.array([d if d is not None else date(2099, 1, 1) for d in churn_dates])

    for me in month_ends:
        eligible_mask = signup_arr <= me
        idx = np.where(eligible_mask)[0]
        m_n = len(idx)
        snap_dates_list.extend([me] * m_n)
        snap_cids.append(cust_ids[idx])
        snap_pids.append(plan_ids[idx])
        snap_is_internal.append(is_internal[idx])

        arch_sub = archetypes[idx]
        churn_sub = churn_arr[idx]

        # Determine snapshot subscription_status as of month-end me
        st_arr = np.empty(m_n, dtype=object)
        paid_arr = np.zeros(m_n, dtype=bool)
        mrr_arr = np.zeros(m_n, dtype=np.float64)

        # arch 0: free active
        m0 = arch_sub == 0
        st_arr[m0] = "active"
        paid_arr[m0] = False
        mrr_arr[m0] = 0.0

        # arch 1: trialing if signed up within 14 days of me else canceled
        m1 = arch_sub == 1
        s_sub = signup_arr[idx]
        trial_active = m1 & ((me - s_sub) <= timedelta(days=14))
        trial_ended = m1 & (~trial_active)
        st_arr[trial_active] = "trialing"
        st_arr[trial_ended] = "canceled"
        paid_arr[m1] = False
        mrr_arr[m1] = 0.0

        # arch 2: active paid
        m2 = arch_sub == 2
        st_arr[m2] = "active"
        paid_arr[m2] = True
        mrr_arr[m2] = plan_prices_arr[plan_ids[idx][m2]]

        # arch 3: active paid before churn_date, canceled on/after churn_date
        m3_active = (arch_sub == 3) & (me < churn_sub)
        m3_churned = (arch_sub == 3) & (me >= churn_sub)
        st_arr[m3_active] = "active"
        paid_arr[m3_active] = True
        mrr_arr[m3_active] = plan_prices_arr[plan_ids[idx][m3_active]]
        st_arr[m3_churned] = "canceled"
        paid_arr[m3_churned] = False
        mrr_arr[m3_churned] = 0.0

        # arch 4: past_due
        m4 = arch_sub == 4
        st_arr[m4] = "past_due"
        paid_arr[m4] = True
        mrr_arr[m4] = 0.0

        snap_status.append(st_arr)
        snap_is_paid.append(paid_arr)
        snap_mrr.append(mrr_arr)

    customer_snapshot_df = pd.DataFrame(
        {
            "snapshot_date": snap_dates_list,
            "customer_id": np.concatenate(snap_cids),
            "plan_id": np.concatenate(snap_pids),
            "subscription_status": np.concatenate(snap_status),
            "is_paid_plan": np.concatenate(snap_is_paid),
            "is_internal": np.concatenate(snap_is_internal),
            "mrr_usd": np.concatenate(snap_mrr),
        }
    )

    # 7. customer_activity & 8. product_events
    # Focus dense activity across 2026 (especially Sep-Dec 2026) and lighter in 2025
    # Ensure ~78% of active paid customers have qualifying product events in Nov 2026,
    # while many free/trial/internal/churned customers have login or billing_view events.
    act_cids = []
    act_dates = []
    act_types = []
    act_dur = []

    qualifying_events = ["dashboard_view", "query_run", "report_export", "api_call"]
    non_qualifying_events = ["login", "billing_view"]

    for me in _month_ends(2025, 7, 2026, 12):
        month_start = date(me.year, me.month, 1)
        days_in_month = (me - month_start).days + 1
        eligible_idx = np.where(signup_arr <= me)[0]

        # Sample active customers for this month
        for arch_val, prob_qual, prob_nonqual in [
            (2, 0.78, 0.15),  # Active paid: 78% qualifying product activity, 15% login/billing only
            (3, 0.45, 0.25),  # Churned: some activity before/around churn
            (0, 0.55, 0.30),  # Free users: lots of product & login activity (drives MAU > Active Paid!)
            (1, 0.40, 0.30),  # Trial users
            (4, 0.20, 0.35),  # Past due
        ]:
            mask = eligible_idx[archetypes[eligible_idx] == arch_val]
            if len(mask) == 0:
                continue
            r = rng.random(len(mask))
            q_idx = mask[r < prob_qual]
            nq_idx = mask[(r >= prob_qual) & (r < prob_qual + prob_nonqual)]

            if len(q_idx) > 0:
                day_offs = rng.integers(0, days_in_month, size=len(q_idx))
                ev_dates = [
                    max(signup_dates[i], month_start + timedelta(days=int(d)))
                    for i, d in zip(q_idx, day_offs)
                ]
                act_cids.append(cust_ids[q_idx])
                act_dates.extend(ev_dates)
                act_types.append(rng.choice(qualifying_events, size=len(q_idx), p=[0.40, 0.30, 0.15, 0.15]))
                act_dur.append(rng.integers(60, 1800, size=len(q_idx)))

            if len(nq_idx) > 0:
                day_offs = rng.integers(0, days_in_month, size=len(nq_idx))
                ev_dates = [
                    max(signup_dates[i], month_start + timedelta(days=int(d)))
                    for i, d in zip(nq_idx, day_offs)
                ]
                act_cids.append(cust_ids[nq_idx])
                act_dates.extend(ev_dates)
                act_types.append(rng.choice(non_qualifying_events, size=len(nq_idx), p=[0.70, 0.30]))
                act_dur.append(rng.integers(10, 180, size=len(nq_idx)))

    all_act_cids = np.concatenate(act_cids)
    n_act = len(all_act_cids)
    customer_activity_df = pd.DataFrame(
        {
            "activity_id": np.arange(1, n_act + 1, dtype=np.int64),
            "customer_id": all_act_cids,
            "event_date": act_dates,
            "event_type": np.concatenate(act_types),
            "session_duration_sec": np.concatenate(act_dur),
        }
    )

    # product_events (sample 80,000 events derived from customer_activity)
    pe_idx = rng.choice(n_act, size=min(80_000, n_act), replace=False)
    pe_cids = all_act_cids[pe_idx]
    product_events_df = pd.DataFrame(
        {
            "event_id": np.arange(1, len(pe_idx) + 1, dtype=np.int64),
            "customer_id": pe_cids,
            "user_email": [f"user@{c:05d}.com" for c in pe_cids],
            "event_timestamp": [act_dates[i] for i in pe_idx],
            "event_name": customer_activity_df["event_type"].iloc[pe_idx].values,
            "feature_area": rng.choice(["analytics", "sql_editor", "dashboards", "alerts", "billing"], size=len(pe_idx)),
            "platform": rng.choice(["web", "api", "cli"], size=len(pe_idx), p=[0.78, 0.17, 0.05]),
        }
    )

    # 9. invoices, 10. payments, 11. refunds, 12. finance_revenue
    # Generate monthly billing for all paid active periods in 2025-2026
    inv_rows = []
    pay_rows = []
    ref_rows = []
    fin_rows = []
    inv_id = 1
    pay_id = 1
    ref_id = 1
    fin_id = 1

    # Map customer_id -> (sub_id, billing_cycle)
    sub_lookup = dict(zip(subscriptions_df["customer_id"], zip(subscriptions_df["subscription_id"], subscriptions_df["billing_cycle"])))

    # Use active paid snapshots from 2025-07 to 2026-12 to generate ~90k+ invoices & payments
    active_snaps = customer_snapshot_df[
        (customer_snapshot_df["subscription_status"] == "active")
        & (customer_snapshot_df["is_paid_plan"] == True)
        & (customer_snapshot_df["snapshot_date"] >= date(2025, 7, 31))
    ]

    snap_cids_arr = active_snaps["customer_id"].values
    snap_dates_arr = active_snaps["snapshot_date"].values
    snap_mrr_arr = active_snaps["mrr_usd"].values
    snap_int_arr = active_snaps["is_internal"].values
    n_as = len(active_snaps)

    pay_status_draws = rng.choice(["succeeded", "failed", "pending", "disputed"], size=n_as, p=[0.935, 0.04, 0.015, 0.01])
    pay_methods = rng.choice(["card", "ach", "wire", "invoice"], size=n_as, p=[0.72, 0.15, 0.08, 0.05])
    refund_draws = rng.random(n_as)
    refund_status_draws = rng.choice(["completed", "pending", "rejected"], size=n_as, p=[0.78, 0.12, 0.10])
    refund_reasons = rng.choice(["billing_error", "dissatisfied", "duplicate_charge", "plan_downgrade"], size=n_as)
    refund_frac = rng.uniform(0.25, 1.0, size=n_as)
    recog_draws = rng.choice(["recognized", "deferred", "reversed"], size=n_as, p=[0.955, 0.03, 0.015])
    pay_day_offsets = rng.integers(1, 25, size=n_as)

    for k in range(n_as):
        cid = int(snap_cids_arr[k])
        me: date = snap_dates_arr[k]
        mrr = float(snap_mrr_arr[k])
        is_int = bool(snap_int_arr[k])
        sid, bcycle = sub_lookup[cid]

        rev_month = date(me.year, me.month, 1)
        inv_date = date(me.year, me.month, int(min(pay_day_offsets[k], 28)))
        due_date = inv_date + timedelta(days=14)

        # Annual customers only get billed on their anniversary month (creates realistic difference
        # between "Paying Customers in Month" vs "Active Customers at Month-End"!)
        is_billed_this_month = (bcycle == "monthly") or (signup_dates[cid - 1].month == me.month)

        completed_refund_amt = 0.0
        gross_booked = mrr

        if is_billed_this_month:
            bill_amt = round(mrr * 10.0, 2) if bcycle == "annual" else round(mrr, 2)
            pstat = str(pay_status_draws[k])
            tax_amt = round(bill_amt * 0.08, 2)
            net_col = round(bill_amt - tax_amt, 2) if pstat == "succeeded" else 0.0
            inv_status = "paid" if pstat == "succeeded" else ("open" if pstat == "pending" else "uncollectible")

            inv_rows.append((inv_id, cid, sid, inv_date, due_date, bill_amt, bill_amt if pstat == "succeeded" else 0.0, inv_status))
            pay_rows.append((pay_id, inv_id, cid, sid, inv_date, bill_amt, tax_amt, net_col, "USD", pstat, str(pay_methods[k])))

            if pstat == "succeeded" and refund_draws[k] < 0.045:
                rstat = str(refund_status_draws[k])
                ramt = round(bill_amt * float(refund_frac[k]), 2)
                rdate = min(inv_date + timedelta(days=3), me)
                ref_rows.append((ref_id, pay_id, cid, rdate, ramt, rstat, str(refund_reasons[k])))
                if rstat == "completed":
                    # Monthly recognized refund deduction capped at mrr for monthly recognition clarity
                    completed_refund_amt = round(min(ramt, mrr), 2)
                ref_id += 1

            inv_id += 1
            pay_id += 1

        # Finance revenue recognition entry (monthly recognized MRR minus completed refund deductions)
        rstatus = str(recog_draws[k])
        recog_amt = round(mrr, 2)
        net_recog = round(max(0.0, recog_amt - completed_refund_amt), 2)
        fin_rows.append((fin_id, cid, sid, rev_month, gross_booked, recog_amt, completed_refund_amt, net_recog, is_int, rstatus))
        fin_id += 1

    invoices_df = pd.DataFrame(
        inv_rows,
        columns=["invoice_id", "customer_id", "subscription_id", "invoice_date", "due_date", "amount_due", "amount_paid", "invoice_status"],
    )
    payments_df = pd.DataFrame(
        pay_rows,
        columns=["payment_id", "invoice_id", "customer_id", "subscription_id", "payment_date", "gross_amount", "tax_amount", "net_collected_amount", "currency", "payment_status", "payment_method"],
    )
    refunds_df = pd.DataFrame(
        ref_rows,
        columns=["refund_id", "payment_id", "customer_id", "refund_date", "refund_amount", "refund_status", "reason"],
    )
    finance_revenue_df = pd.DataFrame(
        fin_rows,
        columns=["revenue_id", "customer_id", "subscription_id", "revenue_month", "gross_booked_amount", "recognized_amount", "refund_deduction_amount", "net_recognized_amount", "is_internal", "recognition_status"],
    )

    # 13. trial_users (~6,500 trials, ~32% convert within 30 days, ~5% convert after 30 days)
    n_trials = 6_500
    trial_cids = rng.choice(cust_ids, size=n_trials, replace=False)
    trial_rows = []
    trial_sources = rng.choice(["organic", "paid_search", "referral", "partner", "product_hunt"], size=n_trials, p=[0.35, 0.25, 0.18, 0.12, 0.10])
    for t_i, cid in enumerate(trial_cids, start=1):
        c_idx = int(cid) - 1
        t_start = signup_dates[c_idx]
        t_end = t_start + timedelta(days=14)
        is_int = bool(is_internal[c_idx])
        arch = int(archetypes[c_idx])
        if arch in (2, 3, 4) and t_end <= date(2026, 12, 15):
            # Converted
            if rng.random() < 0.85:
                conv_days = int(rng.integers(3, 29))  # Within 30 days
            else:
                conv_days = int(rng.integers(31, 60))  # Outside 30-day window
            conv_date = min(t_start + timedelta(days=conv_days), date(2026, 12, 20))
            converted = True
            conv_plan = int(plan_ids[c_idx]) if int(plan_ids[c_idx]) > 1 else 2
        else:
            converted = False
            conv_date = None
            conv_plan = None
        trial_rows.append((t_i, int(cid), t_start, t_end, converted, conv_date, conv_plan, is_int, str(trial_sources[t_i - 1])))

    trial_users_df = pd.DataFrame(
        trial_rows,
        columns=["trial_id", "customer_id", "trial_start_date", "trial_end_date", "converted_to_paid", "conversion_date", "converted_plan_id", "is_internal", "trial_source"],
    )

    # 14. plan_changes (~5,200 plan change records across 2025-2026)
    n_changes = 5_200
    paid_cids = cust_ids[plan_ids >= 2]
    chg_cids = rng.choice(paid_cids, size=n_changes, replace=True)
    chg_rows = []
    for ch_i, cid in enumerate(chg_cids, start=1):
        c_idx = int(cid) - 1
        sid, _ = sub_lookup[int(cid)]
        min_d = max(signup_dates[c_idx] + timedelta(days=30), date(2025, 1, 15))
        if min_d >= date(2026, 12, 20):
            min_d = date(2026, 11, 15)
        span = max(1, (date(2026, 12, 20) - min_d).days)
        cdate = min_d + timedelta(days=int(rng.integers(0, span)))
        ctype = str(rng.choice(["upgrade", "downgrade", "lateral"], p=[0.62, 0.28, 0.10]))
        if ctype == "upgrade":
            from_p = int(rng.choice([2, 3], p=[0.7, 0.3]))
            to_p = from_p + 1
        elif ctype == "downgrade":
            from_p = int(rng.choice([3, 4], p=[0.7, 0.3]))
            to_p = from_p - 1
        else:
            from_p = int(rng.choice([2, 3, 4]))
            to_p = from_p
        delta = round(plan_price_map[to_p] - plan_price_map[from_p], 2)
        chg_rows.append((ch_i, int(cid), sid, cdate, from_p, to_p, ctype, delta, bool(is_internal[c_idx])))

    plan_changes_df = pd.DataFrame(
        chg_rows,
        columns=["change_id", "customer_id", "subscription_id", "change_date", "from_plan_id", "to_plan_id", "change_type", "mrr_delta_usd", "is_internal"],
    )

    # 15. legacy_customers (~3,200 deprecated pre-2025 migrated accounts)
    legacy_idx = np.where(signup_arr < date(2025, 1, 1))[0][:3200]
    legacy_customers_df = pd.DataFrame(
        {
            "legacy_id": np.arange(1, len(legacy_idx) + 1, dtype=np.int64),
            "customer_id": cust_ids[legacy_idx],
            "account_name": [f"LegacyAcct_{int(c):05d}" for c in cust_ids[legacy_idx]],
            "legacy_status": rng.choice(["active", "migrated", "archived"], size=len(legacy_idx), p=[0.3, 0.5, 0.2]),
            "migrated_at": [date(2024, 12, 15)] * len(legacy_idx),
            "deprecated_mrr": rng.choice([29.0, 99.0, 499.0], size=len(legacy_idx)),
        }
    )

    # 16. marketing_leads (~18,000 leads)
    n_leads = 18_000
    lead_converted = rng.random(n_leads) < 0.35
    lead_cust_ids = [int(rng.choice(cust_ids)) if conv else None for conv in lead_converted]
    lead_offsets = rng.integers(0, max_signup_days, size=n_leads)
    marketing_leads_df = pd.DataFrame(
        {
            "lead_id": np.arange(1, n_leads + 1, dtype=np.int64),
            "email": [f"lead{i}@prospect{i:05d}.io" for i in range(1, n_leads + 1)],
            "company_name": [f"Prospect Co {i:05d}" for i in range(1, n_leads + 1)],
            "channel": rng.choice(["organic", "paid_search", "linkedin", "conference", "referral"], size=n_leads),
            "lead_status": ["converted" if c else str(rng.choice(["new", "qualified", "disqualified"])) for c in lead_converted],
            "created_date": [base_start + timedelta(days=int(d)) for d in lead_offsets],
            "converted_customer_id": lead_cust_ids,
        }
    )

    # Write all 16 tables into DuckDB
    tables = {
        "customer_plans": plans_df,
        "employees": employees_df,
        "customers": customers_df,
        "subscriptions": subscriptions_df,
        "subscription_history": subscription_history_df,
        "customer_snapshot": customer_snapshot_df,
        "customer_activity": customer_activity_df,
        "product_events": product_events_df,
        "invoices": invoices_df,
        "payments": payments_df,
        "refunds": refunds_df,
        "finance_revenue": finance_revenue_df,
        "trial_users": trial_users_df,
        "plan_changes": plan_changes_df,
        "legacy_customers": legacy_customers_df,
        "marketing_leads": marketing_leads_df,
    }

    con = duckdb.connect(str(target_path))
    row_counts: dict[str, int] = {}
    try:
        for tname, df in tables.items():
            con.register("_tmp_df", df)
            con.execute(f"CREATE TABLE {tname} AS SELECT * FROM _tmp_df")
            con.unregister("_tmp_df")
            row_counts[tname] = len(df)
    finally:
        con.close()

    return row_counts


if __name__ == "__main__":
    counts = generate_warehouse()
    print("Generated NovaMetrics DuckDB warehouse:")
    for tbl, cnt in counts.items():
        print(f"  {tbl:24s} {cnt:>10,d} rows")
    print(f"Total tables: {len(counts)}, Total rows: {sum(counts.values()):,d}")
