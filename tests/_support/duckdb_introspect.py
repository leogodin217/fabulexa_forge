"""DuckDB introspection helpers shared by tests.

Reads DuckDB's own system functions (`duckdb_constraints()`,
`current_setting`) so assertions never re-derive DuckDB state by hand.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import duckdb

if TYPE_CHECKING:
    from fabulexa_forge.reader import Emit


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


def canonical_tables(
    db_path: Path,
) -> dict[str, tuple[list[str], list[tuple[object, ...]]]]:
    """Each author table of a warehouse, bookkeeping (`_export*`) excluded.

    Args:
        db_path: The DuckDB file to open read-only.

    Returns:
        Table name (sorted) -> (its columns, its rows in canonical order —
        `ORDER BY ALL`).
    """
    with duckdb.connect(str(db_path), read_only=True) as conn:
        names = sorted(
            str(row[0])
            for row in conn.execute(
                "SELECT table_name FROM information_schema.tables"
                " WHERE table_type = 'BASE TABLE'"
            ).fetchall()
            if not str(row[0]).startswith("_export")
        )
        tables: dict[str, tuple[list[str], list[tuple[object, ...]]]] = {}
        for name in names:
            relation = conn.execute(f'SELECT * FROM "{name}" ORDER BY ALL')
            columns = [str(column[0]) for column in relation.description or ()]
            tables[name] = (columns, relation.fetchall())
    return tables


RESOURCE_SETTINGS_SQL = (
    "SELECT current_setting('threads'), current_setting('memory_limit'),"
    " current_setting('temp_directory')"
)
"""The reader's three resource settings, as one row."""


def resource_settings(conn: duckdb.DuckDBPyConnection) -> tuple[int, str, Path]:
    """The `threads`, `memory_limit` and `temp_directory` `conn` reports.

    Args:
        conn: An open connection.

    Returns:
        The thread count, DuckDB's rendering of the memory limit, and the
        spill directory.
    """
    row = conn.execute(RESOURCE_SETTINGS_SQL).fetchone()
    assert row is not None
    threads, memory_limit, temp_directory = row
    return int(threads), str(memory_limit), Path(temp_directory)


def emit_resource_settings(emit: Emit) -> tuple[int, str, Path]:
    """The `threads`, `memory_limit` and `temp_directory` the emit connection
    reports.

    Args:
        emit: An open emit.

    Returns:
        As `resource_settings`.
    """
    ((threads, memory_limit, temp_directory),) = emit.query(RESOURCE_SETTINGS_SQL, ())
    return int(str(threads)), str(memory_limit), Path(str(temp_directory))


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
