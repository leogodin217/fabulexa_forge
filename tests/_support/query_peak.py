"""One compiled table's DuckDB peak buffer memory, on one thread.

`measure_query_peak` runs a compiled table's ordered parts (`QuerySpec.parts`)
over a fresh read-only connection to an emit's `run.duckdb` with DuckDB's JSON
profiler reporting `SYSTEM_PEAK_BUFFER_MEMORY` — the fold memory test's method
(`derivations/_fold_emits.py::measure_fold_peak`), generalised to any compiled
spec. Each part runs as its own query, as every executor runs it, under the
staging lifecycle `Emit` runs it under (`reader.staging.StagingStore`): the
staged relations the compile registered are registered on this connection, and
each part builds the ones it reads before it runs. The table's peak is the
largest statement's — every build statement and every part. One thread keeps
the number a property of the query, not the machine; the connection registers
the render functions `open_emit` registers, so an anchor render resolves
identically.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, cast

import duckdb

from fabulexa_forge._sql import register_render_functions
from fabulexa_forge.reader.staging import StagingStore

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from fabulexa_forge.reader.staging import StagedRelation


class _ProfiledConnection:
    """A connection whose `execute` records the largest profiled peak of every
    statement run through it (the staging store's builds and drops)."""

    def __init__(self, conn: duckdb.DuckDBPyConnection, profile_path: Path) -> None:
        self._conn = conn
        self._profile_path = profile_path
        self.peak = 0

    def execute(self, sql: str) -> duckdb.DuckDBPyConnection:
        result = self._conn.execute(sql)
        self.record()
        return result

    def record(self) -> None:
        """Fold the last profiled statement's peak into `peak`."""
        profile = json.loads(self._profile_path.read_text())
        self.peak = max(self.peak, int(profile["system_peak_buffer_memory"]))


def measure_query_peak(
    emit_dir: Path,
    parts: tuple[str, ...],
    staged: Iterable[StagedRelation],
    profile_path: Path,
) -> tuple[int, int]:
    """Run a compiled table's parts on one thread and read DuckDB's peak
    buffer memory.

    Executes each part, in order, over one fresh read-only connection to
    `emit_dir/run.duckdb` with `threads=1` and JSON profiling
    (`SYSTEM_PEAK_BUFFER_MEMORY`) written to `profile_path` after each
    statement, with the session settings `open_emit` applies (so anchor
    renders resolve identically) — `measure_fold_peak`'s method, generalised
    to any compiled spec. `staged` is registered on the connection's own
    `StagingStore`, so each part builds, holds and drops the staged relations
    it reads exactly as `Emit.query` would.

    Args:
        emit_dir: The emit directory.
        parts: A compiled table's ordered SELECTs (`QuerySpec.parts`).
        staged: The staged relations the compile registered on its emit
            (`Emit.register_staged`); empty when the parts read none.
        profile_path: Where DuckDB writes each statement's query profile.

    Returns:
        (the largest statement's system_peak_buffer_memory in bytes, build
        statements included; the parts' row count summed).
    """
    conn = duckdb.connect(
        str(emit_dir / "run.duckdb"), read_only=True, config={"threads": 1}
    )
    profiled = _ProfiledConnection(conn, profile_path)
    store = StagingStore()
    store.register(conn, staged)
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
            with store.reading(
                cast("duckdb.DuckDBPyConnection", profiled), part, consumes=True
            ):
                rows += len(conn.execute(part).fetchall())
                profiled.record()
    finally:
        conn.close()
    return profiled.peak, rows
