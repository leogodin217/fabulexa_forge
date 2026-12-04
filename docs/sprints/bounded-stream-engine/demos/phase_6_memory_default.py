#!/usr/bin/env python
"""
Demo: the measured DuckDB memory-limit default.

Prints the measurement kit's report header (the rung table with its THP
column and the chosen default) and its Claim 13 sha256 table, when the report
is on this machine; then opens the recipe world with no override and prints
the connection's `memory_limit` and `temp_directory`.

Sprint: bounded-stream-engine
Phase: 6

Run from the worktree root:
    uv run python docs/sprints/bounded-stream-engine/demos/phase_6_memory_default.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.duckdb_introspect import reported_memory_limit  # noqa: E402
from recipes._recipe_fixture import build_recipe_emit  # noqa: E402

from fabulexa_forge.reader.emit import (  # noqa: E402
    _DEFAULT_DUCKDB_MEMORY_LIMIT,
    open_emit,
)

REPORT = Path(
    "/home/leo/.claude/handoffs/streaming-mixer-and-stream-playback/measure/runs/REPORT.md"
)
CLAIM_13_HEADING = "Claim 13"
SETTINGS_SQL = (
    "SELECT current_setting('memory_limit'), current_setting('temp_directory')"
)


def leading_block_through_first_table(lines: list[str]) -> list[str]:
    """The report's lines from the top through the end of its first table."""
    seen_table = False
    for index, line in enumerate(lines):
        if line.startswith("|"):
            seen_table = True
        elif seen_table:
            return lines[:index]
    return lines


def claim_13_block(lines: list[str]) -> list[str]:
    """The Claim 13 paragraph and its table, or nothing when absent."""
    starts = [i for i, line in enumerate(lines) if line.startswith(CLAIM_13_HEADING)]
    if not starts:
        return []
    return leading_block_through_first_table(lines[starts[0] :])


def show_report() -> None:
    """Print the report header and Claim 13 table, or say the report is absent."""
    if not REPORT.is_file():
        print(f"(the kit report {REPORT} is not on this machine; skipping it)")
        return
    lines = REPORT.read_text(encoding="utf-8").splitlines()
    print("\n".join(leading_block_through_first_table(lines)))
    print()
    print("\n".join(claim_13_block(lines)))


def main() -> int:
    """Print the report, then the recipe world's settings with no override."""
    print("== the measurement kit's report")
    show_report()

    os.environ.pop("FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT", None)
    os.environ.pop("FABULEXA_FORGE_DUCKDB_TEMP_DIR", None)
    with tempfile.TemporaryDirectory() as tmp:
        emit_dir = Path(tmp) / "recipe"
        build_recipe_emit(emit_dir)
        with open_emit(emit_dir) as emit:
            ((memory_limit, temp_directory),) = emit.query(SETTINGS_SQL, ())
            (((cursor_limit, _),),) = emit.query_batches(SETTINGS_SQL, (), 1)

    print(
        f"\n== the recipe world, no override (default {_DEFAULT_DUCKDB_MEMORY_LIMIT})"
    )
    print(f"memory_limit:   {memory_limit}")
    print(f"temp_directory: {temp_directory}")

    expected_limit = reported_memory_limit(_DEFAULT_DUCKDB_MEMORY_LIMIT)
    expected_temp = Path(tempfile.gettempdir()) / f"fabulexa-forge-duckdb-{os.getpid()}"
    if (
        memory_limit != expected_limit
        or cursor_limit != expected_limit
        or temp_directory != str(expected_temp)
    ):
        print("\nFAILURE: the settings are not the measured default and the")
        print("per-process spill directory")
        return 1
    print("\nSUCCESS: unset, the connection and a batched cursor run under the")
    print(f"measured default ({expected_limit}), spilling to the per-process directory")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
