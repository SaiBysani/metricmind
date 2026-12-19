"""Tests for deterministic NovaMetrics DuckDB generation, integrity, and verified SQL."""

from __future__ import annotations

from pathlib import Path
import duckdb
import yaml

from metricmind.config import get_settings
from metricmind.database import get_physical_tables, get_readonly_connection, get_table_row_counts
from metricmind.generate_data import PHYSICAL_TABLES, generate_warehouse
from metricmind.sql_executor import execute_validated_sql


def test_physical_tables_and_row_counts():
    tables = get_physical_tables()
    assert set(PHYSICAL_TABLES) == set(tables)
    counts = get_table_row_counts()
    assert counts["customers"] == 15_000
    assert counts["payments"] >= 50_000
    assert counts["customer_snapshot"] >= 100_000


def test_deterministic_generation(tmp_path: Path):
    db1 = tmp_path / "seed1.duckdb"
    db2 = tmp_path / "seed2.duckdb"
    c1 = generate_warehouse(db_path=db1, seed=42)
    c2 = generate_warehouse(db_path=db2, seed=42)
    assert c1 == c2

    q = "SELECT COUNT(DISTINCT customer_id), ROUND(SUM(mrr_usd), 2) FROM customer_snapshot WHERE snapshot_date = DATE '2026-11-30' AND subscription_status = 'active' AND is_paid_plan = TRUE AND is_internal = FALSE"
    r1 = duckdb.connect(str(db1), read_only=True).execute(q).fetchone()
    r2 = duckdb.connect(str(db2), read_only=True).execute(q).fetchone()
    assert r1 == r2


def test_relational_consistency():
    con = get_readonly_connection()
    try:
        # No orphaned foreign keys
        assert con.execute("SELECT COUNT(*) FROM subscriptions s LEFT JOIN customers c ON s.customer_id = c.customer_id WHERE c.customer_id IS NULL").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM payments p LEFT JOIN invoices i ON p.invoice_id = i.invoice_id WHERE i.invoice_id IS NULL").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM refunds r LEFT JOIN payments p ON r.payment_id = p.payment_id WHERE p.payment_id IS NULL").fetchone()[0] == 0
        # No refund exceeding gross payment or occurring before payment
        assert con.execute("SELECT COUNT(*) FROM refunds r JOIN payments p ON r.payment_id = p.payment_id WHERE r.refund_amount > p.gross_amount + 0.01 OR r.refund_date < p.payment_date").fetchone()[0] == 0
        # No duplicate customer primary keys
        assert con.execute("SELECT COUNT(*) - COUNT(DISTINCT customer_id) FROM customers").fetchone()[0] == 0
    finally:
        con.close()


def test_all_verified_sql_examples_execute_cleanly():
    settings = get_settings()
    meta = yaml.safe_load((settings.knowledge_dir / "metadata" / "verified_queries.yml").read_text())
    entries = meta["verified_queries"]
    assert len(entries) >= 15
    for entry in entries:
        sql_path = settings.repo_root / entry["sql_file"]
        assert sql_path.exists(), f"Missing SQL file: {sql_path}"
        sql = sql_path.read_text()
        safe, err, res = execute_validated_sql(sql)
        assert safe, f"SQL validation failed for {entry['query_id']}: {err}"
        assert res.success, f"SQL execution failed for {entry['query_id']}: {res.error}"
        assert res.row_count >= 1
