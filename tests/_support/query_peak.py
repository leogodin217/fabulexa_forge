"""One compiled table's DuckDB peak buffer memory, on one thread.

`measure_query_peak` runs a compiled table's ordered parts (`QuerySpec.parts`)
over a fresh read-only connection to an emit's `run.duckdb` with DuckDB's JSON
profiler reporting `SYSTEM_PEAK_BUFFER_MEMORY` — the fold memory test's method
(`derivations/_fold_emits.py::measure_fold_peak`), generalised to any compiled
spec. Each part runs as its own query, as every executor runs it, and the
table's peak is the largest part's. One thread keeps the number a property of
the query, not the machine; the connection registers the render functions
`open_emit` registers, so an anchor render resolves identically.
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
    parts: tuple[str, ...],
    profile_path: Path,
) -> tuple[int, int]:
    """Run a compiled table's parts on one thread and read DuckDB's peak
    buffer memory.

    Executes each part, in order, over one fresh read-only connection to
    `emit_dir/run.duckdb` with `threads=1` and JSON profiling
    (`SYSTEM_PEAK_BUFFER_MEMORY`) written to `profile_path` after each, with
    the session settings `open_emit` applies (so anchor renders resolve
    identically) — `measure_fold_peak`'s method, generalised to any compiled
    spec.

    Args:
        emit_dir: The emit directory.
        parts: A compiled table's ordered SELECTs (`QuerySpec.parts`).
        profile_path: Where DuckDB writes each part's query profile.

    Returns:
        (the largest part's system_peak_buffer_memory in bytes, the parts'
        row count summed).
    """
    conn = duckdb.connect(
        str(emit_dir / "run.duckdb"), read_only=True, config={"threads": 1}
    )
    peak = 0
    rows = 0
    try:
        register_render_functions(conn)
        conn.execute("PRAGMA enable_profiling = 'json'")
        conn.execute(f"SET profiling_output = '{profile_path}'")
        conn.execute(
            "SET custom_profiling_settings = "
            """'{"SYSTEM_PEAK_BUFFER_MEMORY": "true"}'"""
        )
        for part in parts:
            rows += len(conn.execute(part).fetchall())
            profile = json.loads(profile_path.read_text())
            peak = max(peak, int(profile["system_peak_buffer_memory"]))
    finally:
        conn.close()
    return peak, rows
