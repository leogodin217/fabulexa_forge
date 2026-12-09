"""One compiled query's DuckDB peak buffer memory, on one thread.

`measure_query_peak` runs a complete compiled SELECT (a `QuerySpec.sql`) over
a fresh read-only connection to an emit's `run.duckdb` with DuckDB's JSON
profiler reporting `SYSTEM_PEAK_BUFFER_MEMORY` — the fold memory test's method
(`derivations/_fold_emits.py::measure_fold_peak`), generalised to any compiled
spec. One thread keeps the number a property of the query, not the machine;
the connection registers the render functions `open_emit` registers, so an
anchor render resolves identically.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import duckdb

from fabulexa_forge._sql import register_render_functions

if TYPE_CHECKING:
    from pathlib import Path


def measure_query_peak(
    emit_dir: Path,
    sql: str,
    profile_path: Path,
) -> tuple[int, int]:
    """Run one compiled query on one thread and read DuckDB's peak buffer memory.

    Executes `sql` over a fresh read-only connection to `emit_dir/run.duckdb`
    with `threads=1` and JSON profiling (`SYSTEM_PEAK_BUFFER_MEMORY`) written
    to `profile_path`, with the session settings `open_emit` applies (so
    anchor renders resolve identically) — `measure_fold_peak`'s method,
    generalised to any compiled spec.

    Args:
        emit_dir: The emit directory.
        sql: A complete compiled SELECT (a `QuerySpec.sql`).
        profile_path: Where DuckDB writes the query profile.

    Returns:
        (system_peak_buffer_memory in bytes, the query's row count).
    """
    conn = duckdb.connect(
        str(emit_dir / "run.duckdb"), read_only=True, config={"threads": 1}
    )
    try:
        register_render_functions(conn)
        conn.execute("PRAGMA enable_profiling = 'json'")
        conn.execute(f"SET profiling_output = '{profile_path}'")
        conn.execute(
            "SET custom_profiling_settings = "
            """'{"SYSTEM_PEAK_BUFFER_MEMORY": "true"}'"""
        )
        rows = conn.execute(sql).fetchall()
    finally:
        conn.close()
    profile = json.loads(profile_path.read_text())
    return int(profile["system_peak_buffer_memory"]), len(rows)
