#!/usr/bin/env python
"""
Demo: Source tables over declared targets.
Sprint: source-columns-and-selection
Phase: 3

Writes the spanning fixture (tests/_support/spanning.py) and its
`DUPLICATED_K01_ROW` variant, then exports one source config to DuckDB through
`export_source` with `keys: {customer: record_index}`:

- `customers` over `customer`, `columns` naming `origin` and `origin_number`
  (opt-in identity labels, projected in records order);
- `decisions` over `engine__decision`, whose any-kind `subject` renders the
  per-row elected surface of the kind each row names, beside `subject_kind`;
- `holders` over courier's `capacity__holders`, carrying `join_index` and
  ordered by `(record_id, join_index)`.

Prints `decisions` (x01 `subject` `0` / `subject_kind` `customer`, x02 `o03`
/ `order`) and the `subject` column type (`VARCHAR`: customer elects
`record_index`, order `record_id`), `holders` in order with `join_index`,
k02's `updated_at` and the sim time it renders — the recorded trail the
`customers` render joins (15), not the physical `last_mutation_sim_time`
(70); the fixture's sim times are nanoseconds, so both render as the same
wallclock instant and the demo reads the trail relation the render composes
to show the sim time — and the duplicated emit's `customers` row count (3).
Exits non-zero when any of those differs.

Run from the repo root: uv run python
docs/sprints/source-columns-and-selection/demos/phase_3_tables_over_declared_targets.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "tests"))

import duckdb
import yaml
from _support.spanning import DUPLICATED_K01_ROW, write_spanning

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.derivations.recorded_trail import build_recorded_trail_end_sql
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.source.engine import (
    build_source_query_specs,
    export_source,
)
from fabulexa_forge.exporters.source.plan import build_source_plan
from fabulexa_forge.reader.emit import open_emit

SAMPLE_CONFIG = """
mode: source
keys:
  customer: record_index
source:
  tables:
    - name: customers
      kind: customer
      columns: [origin, origin_number, created_sim_time, last_mutation_sim_time]
    - name: decisions
      kind: engine__decision
    - name: holders
      membership:
        kind: courier
        property: capacity__holders
"""


def export(emit_dir: Path, out: Path) -> None:
    """Plan and export `SAMPLE_CONFIG` over one emit to a DuckDB file.

    Args:
        emit_dir: The emit directory.
        out: The .duckdb file to create.
    """
    config = ExportConfig.model_validate(yaml.safe_load(SAMPLE_CONFIG))
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        export_source(emit, config, out, "duckdb", anchor, lambda _notice: None, None)


def k02_sim_times(emit_dir: Path) -> tuple[int, int, bool]:
    """k02's recorded trail and physical `last_mutation_sim_time`, and whether
    the `customers` render composes the trail.

    Args:
        emit_dir: The emit directory.

    Returns:
        (trail sim time, physical sim time, render joins the trail).
    """
    config = ExportConfig.model_validate(yaml.safe_load(SAMPLE_CONFIG))
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        election = resolve_election(emit.sidecar, config.keys)
        plan = build_source_plan(emit, config, anchor, election, lambda _notice: None)
        customers_sql = next(
            spec.sql
            for spec in build_source_query_specs(plan)
            if spec.table_name == "customers"
        )
        trail_sql = build_recorded_trail_end_sql(plan.fork_path, "customer")
        trail = emit.query(
            f'SELECT "recorded_trail" FROM ({trail_sql}) WHERE "record_id" = ?',
            ["k02"],
        )[0][0]
        physical = emit.query(
            'SELECT "last_mutation_sim_time" FROM "records__customer"'
            ' WHERE "record_id" = ?',
            ["k02"],
        )[0][0]
    return trail, physical, trail_sql in customers_sql


def query(out: Path, sql: str) -> list[tuple[object, ...]]:
    """Run one read-only query against an exported DuckDB file."""
    conn = duckdb.connect(str(out), read_only=True)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        clean_emit = root / "spanning"
        clean_emit.mkdir()
        write_spanning(clean_emit, None)
        clean_out = root / "clean.duckdb"
        export(clean_emit, clean_out)

        duplicated_emit = root / "duplicated"
        duplicated_emit.mkdir()
        write_spanning(duplicated_emit, DUPLICATED_K01_ROW)
        duplicated_out = root / "duplicated.duckdb"
        export(duplicated_emit, duplicated_out)

        customer_columns = [
            row[0]
            for row in query(
                clean_out,
                "SELECT column_name FROM information_schema.columns"
                " WHERE table_name = 'customers' ORDER BY ordinal_position",
            )
        ]
        decisions = query(
            clean_out, 'SELECT "id", "subject", "subject_kind" FROM "decisions"'
        )
        subject_type = query(
            clean_out,
            "SELECT data_type FROM information_schema.columns"
            " WHERE table_name = 'decisions' AND column_name = 'subject'",
        )[0][0]
        holders = query(clean_out, 'SELECT * FROM "holders"')
        holder_columns = [
            row[0]
            for row in query(
                clean_out,
                "SELECT column_name FROM information_schema.columns"
                " WHERE table_name = 'holders' ORDER BY ordinal_position",
            )
        ]
        k02 = query(
            clean_out,
            'SELECT "created_at", "updated_at" FROM "customers" WHERE "id" = 1',
        )[0]
        duplicated_count = query(duplicated_out, 'SELECT count(*) FROM "customers"')[0][
            0
        ]
        trail, physical, joins_trail = k02_sim_times(clean_emit)

    print(f"-- customers columns: {customer_columns}")
    print(f"-- decisions (id, subject, subject_kind); subject is {subject_type}")
    for row in decisions:
        print(f"   {row}")
    print(f"-- holders {holder_columns}")
    for row in holders:
        print(f"   {row}")
    print(
        f"-- k02 updated_at {k02[1]}: renders its recorded trail, sim {trail}"
        f" (physical last_mutation_sim_time {physical}; render joins the trail:"
        f" {joins_trail})"
    )
    print(f"-- duplicated emit customers: {duplicated_count} rows")

    checks = [
        (
            customer_columns
            == ["id", "created_at", "updated_at", "origin", "origin_number"],
            "customers projects origin / origin_number in records order",
        ),
        (
            [row[1:] for row in decisions] == [("0", "customer"), ("o03", "order")],
            "decisions renders subject per row beside subject_kind",
        ),
        (subject_type == "VARCHAR", "subject is VARCHAR over differing surfaces"),
        ("join_index" in holder_columns, "holders carries join_index"),
        (
            [row[holder_columns.index("holder_id")] for row in holders]
            == ["o02", "o01"],
            "holders orders r01's o02 (join_index 0) before o01",
        ),
        (
            (trail, physical, joins_trail) == (15, 70, True),
            "k02's updated_at renders its recorded trail (15), not 70",
        ),
        (duplicated_count == 3, "the duplicated emit's customers has 3 rows"),
    ]
    failed = [label for ok, label in checks if not ok]
    for label in failed:
        print(f"FAIL: {label}")
    if failed:
        return 1
    print("SUCCESS: source tables render over declared targets")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
