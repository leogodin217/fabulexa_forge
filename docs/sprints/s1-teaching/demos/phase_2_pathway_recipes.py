#!/usr/bin/env python
"""
Demo: the pathway world and the five recipes that run on it.

Builds the pathway world (three patients moving through an emergency department
and onto wards) and, through the CLI:

1. Validates it: every conformance check passes.
2. Exports the four table recipes to DuckDB and prints each table.
3. Streams the fifth to JSONL and prints each topic's events.

Each recipe's output is held to its own `expect.yaml`. Exits non-zero on any
step that does not hold.

Sprint: s1-teaching
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/s1-teaching/demos/phase_2_pathway_recipes.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import duckdb

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from recipes._harness import (  # noqa: E402
    assert_recipe_output,
    assert_stream_output,
    load_expectation,
    load_stream_expectation,
)
from recipes._pathway_fixture import build_pathway_emit  # noqa: E402

from fabulexa_forge.cli import main as forge_main  # noqa: E402

_RECIPES_ROOT = _REPO_ROOT / "examples" / "recipes"

TABLE_RECIPES = (
    "dim-type1-state-split",
    "fact-from-journey",
    "fact-fk-via-value",
    "source/source-state-split",
)
STREAM_RECIPE = "streaming/stream-state-split"


def _run_cli(*args: str) -> None:
    """Run one forge command, refusing any exit but 0."""
    code = forge_main(list(args))
    if code != 0:
        raise AssertionError(f"`fabulexa-forge {args[0]}` exited {code}")


def _print_tables(warehouse: Path) -> None:
    """Print every table of an export, in the order its rows were written."""
    with duckdb.connect(str(warehouse), read_only=True) as conn:
        for (table,) in conn.execute("SHOW TABLES").fetchall():
            result = conn.execute(f'SELECT * FROM "{table}"')
            columns = [column[0] for column in result.description]
            rows = result.fetchall()
            print(f"-- {table}: {len(rows)} rows ({', '.join(columns)})")
            for row in rows:
                print("  ", row)


def _print_topics(out_dir: Path) -> None:
    """Print every topic of a stream, one line per event."""
    for topic in sorted(out_dir.glob("*.jsonl")):
        events = [
            json.loads(line) for line in topic.read_text(encoding="utf-8").splitlines()
        ]
        print(f"-- {topic.stem}: {len(events)} events (seq op id after)")
        for event in events:
            record_id = event["key"]["record_id"]
            print("  ", event["seq"], event["op"], record_id, event["after"])


def _run_table_recipe(name: str, emit_dir: Path, out_dir: Path) -> None:
    """Export one table recipe, print its tables, hold them to its expect.yaml."""
    print(f"\n== {name} ==")
    folder = _RECIPES_ROOT / name
    out_dir.mkdir(parents=True)
    warehouse = out_dir / "warehouse.duckdb"
    config = str(folder / "config.yaml")
    _run_cli("export", str(emit_dir), config, str(warehouse), "--fmt", "duckdb")
    _print_tables(warehouse)
    assert_recipe_output(load_expectation(folder / "expect.yaml"), warehouse)


def _run_stream_recipe(name: str, emit_dir: Path, out_dir: Path) -> None:
    """Stream one recipe, print its topics, hold them to its expect.yaml."""
    print(f"\n== {name} ==")
    folder = _RECIPES_ROOT / name
    out_dir.mkdir(parents=True)
    sink = ("--fmt", "jsonl", "--sink", "file", "--out", str(out_dir))
    _run_cli("stream", str(emit_dir), str(folder / "config.yaml"), *sink)
    _print_topics(out_dir)
    assert_stream_output(load_stream_expectation(folder / "expect.yaml"), out_dir)


def main() -> int:
    """Run the steps; 0 when every one holds."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        emit_dir = root / "emit"
        build_pathway_emit(emit_dir)
        try:
            print("== the pathway world ==")
            _run_cli("validate", str(emit_dir))
            for name in TABLE_RECIPES:
                _run_table_recipe(name, emit_dir, root / name)
            _run_stream_recipe(STREAM_RECIPE, emit_dir, root / STREAM_RECIPE)
        except AssertionError as failure:
            print(f"FAIL: {failure}")
            return 1
    print("\nSUCCESS: the five recipes produce what their expect.yaml declares")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
