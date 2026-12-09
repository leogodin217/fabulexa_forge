#!/usr/bin/env python
"""
Demo: every DuckDB connection a corrupt run opens carries the reader's settings.

Builds the `history_series` fixture, sets FABULEXA_FORGE_DUCKDB_THREADS=2 and
FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT=1GiB, and corrupts the fixture with the
embedded config while recording every `duckdb.connect` the run makes. Prints
each connection's `threads`, `memory_limit` and `temp_directory`: two
connections (the working connection and the output database), both at 2
threads and 1 GiB, each spilling into its own `conn-<n>-<random>` subdirectory of
the process spill directory.

Sprint: corrupt-at-scale
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/corrupt-at-scale/demos/phase_2_working_connection.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import duckdb

sys.path.insert(0, str(Path.cwd() / "tests"))

from reader._fixtures_build import build_history_series  # noqa: E402

from fabulexa_forge.config.loader import load_corrupt_config  # noqa: E402
from fabulexa_forge.corrupters.engine import corrupt_emit  # noqa: E402
from fabulexa_forge.reader import open_emit  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Callable

SAMPLE_CONFIG = """
seed: 7
operations:
  - kind: null_cells
    target:
      table: records__actor
      columns: [prop__name]
    amount: {count: 1}
    placement:
      kind: entity_scoped
      entities: {count: 1}
  - kind: drop_events
    target:
      table: history
    amount: {count: 2}
    placement:
      kind: clustered_temporal
      column: sim_time
      width: 20
      clusters: 1
"""

THREADS = "2"
MEMORY_LIMIT = "1GiB"
EXPECTED_MEMORY_LIMIT = "1.0 GiB"
"""DuckDB's own rendering of MEMORY_LIMIT."""


@dataclass(frozen=True)
class OpenedConnection:
    """One `duckdb.connect` call the run made, and the settings it reports."""

    database: str
    threads: int
    memory_limit: str
    temp_directory: str


def recording_connect(
    real_connect: Callable[..., duckdb.DuckDBPyConnection],
    opened: list[OpenedConnection],
) -> Callable[..., duckdb.DuckDBPyConnection]:
    """A `duckdb.connect` stand-in that records each connection's settings."""

    def connect(database: str, *args: object, **kwargs: object) -> object:
        conn = real_connect(database, *args, **kwargs)
        row = conn.execute(
            "SELECT current_setting('threads'), current_setting('memory_limit'),"
            " current_setting('temp_directory')"
        ).fetchone()
        assert row is not None
        opened.append(OpenedConnection(database, int(row[0]), row[1], row[2]))
        return conn

    return connect


def run_corrupt(root: Path) -> list[OpenedConnection]:
    """Corrupt the history_series fixture, recording every connection opened."""
    emit_dir = root / "history_series"
    build_history_series(emit_dir)
    config_path = root / "corrupt.yaml"
    config_path.write_text(SAMPLE_CONFIG, encoding="utf-8")
    config = load_corrupt_config(config_path)

    opened: list[OpenedConnection] = []
    real_connect = duckdb.connect
    with open_emit(emit_dir) as emit:
        duckdb.connect = recording_connect(real_connect, opened)  # type: ignore[assignment]
        try:
            report = corrupt_emit(emit, config, root / "out")
        finally:
            duckdb.connect = real_connect
    for outcome in report.outcomes:
        print(
            f"{outcome.kind}: {outcome.units_selected} selected,"
            f" {len(outcome.defects)} defects"
        )
    return opened


def main() -> int:
    os.environ["FABULEXA_FORGE_DUCKDB_THREADS"] = THREADS
    os.environ["FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT"] = MEMORY_LIMIT
    with tempfile.TemporaryDirectory() as scratch:
        opened = run_corrupt(Path(scratch))

    print(f"{len(opened)} DuckDB connections opened by the run:")
    for conn in opened:
        print(
            f"  {conn.database}: threads={conn.threads}"
            f" memory_limit={conn.memory_limit} temp_directory={conn.temp_directory}"
        )

    spill_dirs = [Path(conn.temp_directory) for conn in opened]
    failures = []
    if len(opened) != 2:
        failures.append(f"expected 2 connections, got {len(opened)}")
    if any(conn.threads != int(THREADS) for conn in opened):
        failures.append(f"a connection does not run {THREADS} threads")
    if any(conn.memory_limit != EXPECTED_MEMORY_LIMIT for conn in opened):
        failures.append(f"a connection's memory limit is not {EXPECTED_MEMORY_LIMIT}")
    if len(set(spill_dirs)) != len(spill_dirs):
        failures.append("two connections share a spill directory")
    if any(not path.name.startswith("conn-") for path in spill_dirs):
        failures.append("a connection spills outside a conn-<n>-<random> subdirectory")
    if len({path.parent for path in spill_dirs}) != 1:
        failures.append("the subdirectories do not share one process spill directory")
    if failures:
        for failure in failures:
            print(f"FAILURE: {failure}")
        return 1
    print(
        "SUCCESS: the working and output connections both run under the reader's"
        " settings, each in its own conn-<n>-<random> spill subdirectory"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
