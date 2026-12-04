"""DuckDB introspection helpers shared by tests.

Reads DuckDB's own system functions (`duckdb_constraints()`,
`current_setting`) so assertions never re-derive DuckDB state by hand.
"""

from __future__ import annotations

from pathlib import Path

import duckdb


def constraint_types(db_path: Path, table_name: str) -> list[str]:
    """The `constraint_type` values DuckDB records for `table_name`.

    Args:
        db_path: The DuckDB file to open read-only.
        table_name: The table to inspect.

    Returns:
        One entry per declared constraint (e.g. 'PRIMARY KEY', 'UNIQUE').
    """
    conn = duckdb.connect(str(db_path), read_only=True)
    try:
        rows = conn.execute(
            "SELECT constraint_type FROM duckdb_constraints() WHERE table_name = ?",
            [table_name],
        ).fetchall()
    finally:
        conn.close()
    return [str(row[0]) for row in rows]


def reported_memory_limit(size: str) -> object:
    """How DuckDB reports `size` as `memory_limit` on a database of its own.

    Args:
        size: A DuckDB size string.

    Returns:
        `current_setting('memory_limit')` on a throwaway in-memory database
        opened under `size`.
    """
    conn = duckdb.connect(":memory:", config={"memory_limit": size})
    try:
        ((reported,),) = conn.execute(
            "SELECT current_setting('memory_limit')"
        ).fetchall()
    finally:
        conn.close()
    return reported
