#!/usr/bin/env python
"""
Demo: the bed world -- one story told by the recipe emit's history, its queue
waiters and its bed holders, and four recipes that read it.

1. Builds the recipe emit into a temp dir and prints the p001 / p002 timeline
   across `history` (patient status), `membership__engine__queue__waiters`
   (waiting on q002, the queue that serves `bed`) and
   `membership__bed__capacity__holders` (the stay in b001).
2. Runs `fact-from-membership`, `fact-identity-via-thin-dim`,
   `source-junction-from-membership` and `base-rename-table` through the CLI
   and prints `fact_bed_stay`, `fact_bed_wait`, `bed_waits` and `queues`.

Sprint: recipe-world-and-windowed-check
Phase: 2

Run from the worktree root:
    uv run python \
        docs/sprints/recipe-world-and-windowed-check/demos/phase_2_bed_world.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path.cwd() / "tests"))

from recipes._recipe_fixture import DAY, build_recipe_emit  # noqa: E402

from fabulexa_forge.cli import main as forge  # noqa: E402

RECIPES = Path.cwd() / "examples" / "recipes"

# (recipe folder, the output table the demo prints)
RUNS: tuple[tuple[Path, str], ...] = (
    (RECIPES / "fact-from-membership", "fact_bed_stay"),
    (RECIPES / "fact-identity-via-thin-dim", "fact_bed_wait"),
    (RECIPES / "source" / "source-junction-from-membership", "bed_waits"),
    (RECIPES / "base" / "base-rename-table", "queues"),
)

# Every row of the timeline names a patient's event at a whole-day instant.
TIMELINE_SQL = """
SELECT sim_time, record_id AS patient, 'history' AS source,
       'status = ' || value AS event
FROM history WHERE kind = 'patient'
UNION ALL
SELECT joined_sim_time, member__subject__id, 'waiters',
       'joins ' || record_id || ' (priority ' || elem__priority || ')'
FROM membership__engine__queue__waiters
UNION ALL
SELECT left_sim_time, member__subject__id, 'waiters', 'leaves ' || record_id
FROM membership__engine__queue__waiters WHERE left_sim_time IS NOT NULL
UNION ALL
SELECT joined_sim_time, member__subject__id, 'bed holders',
       'takes ' || record_id || ' (claim ' || elem__claim || ')'
FROM membership__bed__capacity__holders
UNION ALL
SELECT left_sim_time, member__subject__id, 'bed holders',
       'releases ' || record_id
FROM membership__bed__capacity__holders WHERE left_sim_time IS NOT NULL
ORDER BY patient, sim_time, source
"""


def print_rows(title: str, con: duckdb.DuckDBPyConnection, sql: str) -> int:
    """Print a query's columns and rows under a title; return the row count."""
    result = con.execute(sql)
    columns = [d[0] for d in result.description]
    rows = result.fetchall()
    print(f"\n== {title} ({len(rows)} rows)")
    print("  " + " | ".join(columns))
    for row in rows:
        print("  " + " | ".join("NULL" if v is None else str(v) for v in row))
    return len(rows)


def print_timeline(emit_dir: Path) -> None:
    """Print the p001 / p002 timeline, instants in whole days."""
    with duckdb.connect(str(emit_dir / "run.duckdb"), read_only=True) as con:
        result = con.execute(TIMELINE_SQL).fetchall()
    print("== p001 / p002 timeline (sim_time in days)")
    for sim_time, patient, source, event in result:
        print(f"  {patient}  day {sim_time // DAY}  [{source}]  {event}")


def run_recipe(emit_dir: Path, recipe: Path, table: str, out_dir: Path) -> int:
    """Export one recipe to DuckDB and print its table; return the row count."""
    out = out_dir / f"{recipe.name}.duckdb"
    code = forge(
        ["export", str(emit_dir), str(recipe / "config.yaml"), str(out)]
        + ["--fmt", "duckdb"]
    )
    if code != 0:
        raise SystemExit(f"FAIL: {recipe.name} exited {code}")
    with duckdb.connect(str(out), read_only=True) as con:
        return print_rows(
            f"{recipe.name} -> {table}", con, f'SELECT * FROM "{table}" ORDER BY ALL'
        )


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        emit_dir = Path(tmp) / "emit"
        build_recipe_emit(emit_dir)
        print_timeline(emit_dir)
        counts = {
            table: run_recipe(emit_dir, recipe, table, Path(tmp))
            for recipe, table in RUNS
        }
    expected = {"fact_bed_stay": 1, "fact_bed_wait": 2, "bed_waits": 2, "queues": 2}
    if counts != expected:
        print(f"FAIL: row counts {counts}, expected {expected}")
        return 1
    print("\nSUCCESS: the bed world's waiters and holders reach all four exports")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
