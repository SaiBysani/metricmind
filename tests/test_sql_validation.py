"""Tests for defense-in-depth sqlglot SQL safety validator."""

from __future__ import annotations

import pytest

from metricmind.sql_validator import SQLValidationError, validate_sql


@pytest.mark.parametrize(
    "valid_sql",
    [
        "SELECT COUNT(DISTINCT customer_id) FROM customer_snapshot WHERE snapshot_date = DATE '2026-11-30'",
        """
        WITH active AS (
            SELECT customer_id FROM customer_snapshot WHERE snapshot_date = DATE '2026-11-30'
        )
        SELECT COUNT(*) FROM active
        """,
        "SELECT c.segment, SUM(cs.mrr_usd) FROM customer_snapshot cs JOIN customers c ON cs.customer_id = c.customer_id GROUP BY 1",
    ],
)
def test_valid_analytical_sql_accepted(valid_sql: str):
    cleaned = validate_sql(valid_sql)
    assert cleaned


@pytest.mark.parametrize(
    "unsafe_sql",
    [
        "",
        "DROP TABLE customers",
        "DELETE FROM customers WHERE customer_id = 1",
        "INSERT INTO customers (customer_id) VALUES (999999)",
        "UPDATE customers SET status = 'active'",
        "CREATE TABLE evil (id INT)",
        "ALTER TABLE customers ADD COLUMN x INT",
        "COPY customers TO '/tmp/out.csv'",
        "ATTACH '/tmp/other.db' AS other",
        "INSTALL httpfs",
        "LOAD httpfs",
        "PRAGMA database_list",
        "SELECT 1; DROP TABLE customers;",
        "SELECT * FROM read_csv_auto('/etc/passwd')",
        "SELECT * FROM read_parquet('https://example.com/data.parquet')",
        "SELECT * FROM nonexistent_secret_table",
        "SELECT * FROM main.customers",
    ],
)
def test_unsafe_sql_rejected(unsafe_sql: str):
    with pytest.raises(SQLValidationError):
        validate_sql(unsafe_sql)
