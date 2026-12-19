"""Defense-in-depth SQL safety validator powered by sqlglot AST parsing."""

from __future__ import annotations

import re
import sqlglot
from sqlglot import exp

from metricmind.database import get_physical_tables

DISALLOWED_KEYWORDS_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|COPY|ATTACH|DETACH|INSTALL|LOAD|PRAGMA|EXPORT|IMPORT|TRUNCATE|MERGE|GRANT|REVOKE|VACUUM|CHECKPOINT|CALL|EXECUTE|PREPARE|SET)\b",
    re.IGNORECASE,
)

DISALLOWED_FUNCTIONS = {
    "read_csv",
    "read_csv_auto",
    "read_parquet",
    "parquet_scan",
    "read_json",
    "read_json_auto",
    "read_ndjson",
    "read_text",
    "read_blob",
    "glob",
    "sniff_csv",
    "sqlite_scan",
    "sqlite_attach",
    "postgres_scan",
    "postgres_attach",
    "mysql_scan",
    "duckdb_secrets",
    "duckdb_settings",
    "duckdb_extensions",
    "duckdb_databases",
    "pragma_database_list",
    "http_get",
    "iceberg_scan",
    "delta_scan",
}


class SQLValidationError(ValueError):
    pass


def validate_sql(sql: str, allowed_tables: set[str] | None = None) -> str:
    """Validate that SQL is a single safe read-only SELECT referencing only allowlisted tables.

    Returns cleaned SQL string on success; raises SQLValidationError otherwise.
    """
    cleaned = (sql or "").strip()
    if not cleaned:
        raise SQLValidationError("Generated SQL is empty.")

    # Strip optional markdown code fences if an LLM ever wraps output
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:sql)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned).strip()

    # Reject disallowed DDL/DML/admin statements at lexical level as defense-in-depth
    kw_match = DISALLOWED_KEYWORDS_RE.search(cleaned)
    if kw_match:
        raise SQLValidationError(f"Disallowed SQL keyword detected: {kw_match.group(1).upper()}")

    try:
        parsed_statements = sqlglot.parse(cleaned, read="duckdb")
    except Exception as exc:
        raise SQLValidationError(f"SQL syntax error (DuckDB parser): {exc}") from exc

    statements = [s for s in parsed_statements if s is not None]
    if len(statements) != 1:
        raise SQLValidationError(f"Exactly one SELECT statement is allowed (found {len(statements)}).")

    stmt = statements[0]
    if not isinstance(stmt, (exp.Select, exp.Union)):
        raise SQLValidationError(f"Only SELECT queries are permitted (got {type(stmt).__name__}).")

    # Reject any nested DML/DDL expressions anywhere in the AST
    forbidden_node_types = (
        exp.Insert,
        exp.Update,
        exp.Delete,
        exp.Drop,
        exp.Alter,
        exp.Create,
        exp.Copy,
        exp.Command,
        exp.Pragma,
        exp.Set,
    )
    for node in stmt.walk():
        if isinstance(node, forbidden_node_types):
            raise SQLValidationError(f"Forbidden SQL operation in AST: {type(node).__name__}")
        if isinstance(node, exp.Anonymous):
            fname = (node.name or "").lower()
            if fname in DISALLOWED_FUNCTIONS:
                raise SQLValidationError(f"Disallowed function call: {fname}")
        if isinstance(node, exp.Func):
            fname = (node.sql_name() or "").lower()
            if fname in DISALLOWED_FUNCTIONS:
                raise SQLValidationError(f"Disallowed function call: {fname}")

    # Collect CTE names so they are not confused with physical tables
    cte_names: set[str] = set()
    for cte in stmt.find_all(exp.CTE):
        alias = cte.alias
        if alias:
            cte_names.add(alias.lower())

    valid_tables = {t.lower() for t in (allowed_tables or set(get_physical_tables()))}

    # Check every table reference against allowlist
    for table in stmt.find_all(exp.Table):
        tname = (table.name or "").lower()
        if not tname:
            continue
        if tname in cte_names:
            continue
        if table.db or table.catalog:
            raise SQLValidationError(f"Cross-schema/catalog table access is not permitted: {table.sql()}")
        if tname not in valid_tables:
            raise SQLValidationError(f"Table '{tname}' is not in the allowlisted NovaMetrics warehouse schema.")

    # Reject string literals that look like external file paths inside table functions
    for literal in stmt.find_all(exp.Literal):
        if literal.is_string:
            val = str(literal.this).lower()
            if val.startswith(("http://", "https://", "s3://", "file://", "/etc/", "/workspace/")):
                raise SQLValidationError("External file or network URI access is not permitted.")

    return cleaned
