"""Read-only DuckDB connection and physical schema introspection."""

from __future__ import annotations

from pathlib import Path
import duckdb

from metricmind.config import get_settings


def get_readonly_connection(db_path: Path | None = None) -> duckdb.DuckDBPyConnection:
    """Open a hardened read-only DuckDB connection with external access disabled."""
    settings = get_settings()
    target = Path(db_path) if db_path else settings.duckdb_path
    if not target.exists():
        raise FileNotFoundError(
            f"DuckDB database not found at {target}. Run 'python -m metricmind.generate_data' first."
        )
    con = duckdb.connect(str(target), read_only=True)
    try:
        con.execute("SET enable_external_access = false")
    except Exception:
        pass
    try:
        con.execute("SET memory_limit = '512MB'")
    except Exception:
        pass
    return con


def get_physical_tables(db_path: Path | None = None) -> list[str]:
    con = get_readonly_connection(db_path)
    try:
        rows = con.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main' ORDER BY table_name"
        ).fetchall()
        return [r[0] for r in rows]
    finally:
        con.close()


def get_table_row_counts(db_path: Path | None = None) -> dict[str, int]:
    con = get_readonly_connection(db_path)
    try:
        tables = [
            r[0]
            for r in con.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main' ORDER BY table_name"
            ).fetchall()
        ]
        return {
            t: int(con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0])
            for t in tables
        }
    finally:
        con.close()


def get_physical_schema_prompt(db_path: Path | None = None) -> str:
    """Build a concise, neutral physical schema listing shared identically by both comparison arms."""
    con = get_readonly_connection(db_path)
    try:
        rows = con.execute(
            """
            SELECT table_name, column_name, data_type
            FROM information_schema.columns
            WHERE table_schema = 'main'
            ORDER BY table_name, ordinal_position
            """
        ).fetchall()
    finally:
        con.close()

    by_table: dict[str, list[str]] = {}
    for tname, cname, dtype in rows:
        by_table.setdefault(tname, []).append(f"{cname} ({dtype})")

    lines = ["Physical DuckDB tables and columns (NovaMetrics warehouse):"]
    for tname, cols in by_table.items():
        lines.append(f"- {tname}: {', '.join(cols)}")
    return "\n".join(lines)
