#!/usr/bin/env python
"""
Demo: base over declared targets.
Sprint: base-over-declared-types
Phase: 2

Writes the spanning fixture (tests/_support/spanning.py), exports it with
`mode: base` and `exclude: [engine__pairing]` (no `keys:` block, so every
kind elects `record_id`) to DuckDB through `cmd_export`, then prints and
asserts:

- `engine__queue` q02: `prop__head` k02, `ref_kind__head` customer,
  `head_key` 1;
- `engine__decision` x01: customer / k01 / key 0; x02: order / o03 / key 1;
- `customer`'s `origin` / `origin_number` (k01 listed / NULL, k02
  arrives:signup / 0);
- no `engine__pairing` table.

It also prints `column_target_kinds` for `engine__decision.prop__subject`,
`order.prop__customer`, the `waiters` member id column and
`order.created_sim_time`. Exits non-zero on any mismatch.

Run from the repo root: uv run python
docs/sprints/base-over-declared-types/demos/phase_2_base_over_declared_targets.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "tests"))

import duckdb
from _support.spanning import write_spanning

from fabulexa_forge.cli import cmd_export
from fabulexa_forge.derivations.reference_resolution import column_target_kinds
from fabulexa_forge.reader.emit import open_emit

SAMPLE_CONFIG = """
mode: base
base:
  exclude: [engine__pairing]
"""

_TARGET_COLUMNS = (
    ("records__engine__decision", "prop__subject", ("customer", "order")),
    ("records__order", "prop__customer", ("customer",)),
    ("membership__engine__queue__waiters", "member__waiter__id", ("customer", "order")),
    ("records__order", "created_sim_time", None),
)

_EXPECTED_ROWS: dict[str, dict[str, tuple[object, ...]]] = {
    "engine__queue": {"q02": ("k02", "customer", 1)},
    "engine__decision": {"x01": ("k01", "customer", 0), "x02": ("o03", "order", 1)},
}

_REFERENCE_COLUMNS = {
    "engine__queue": ("prop__head", "ref_kind__head", "head_key"),
    "engine__decision": ("prop__subject", "ref_kind__subject", "subject_key"),
}

_EXPECTED_ORIGINS = {"k01": ("listed", None), "k02": ("arrives:signup", 0)}


def read_rows(
    conn: duckdb.DuckDBPyConnection, table: str, columns: tuple[str, ...]
) -> dict[str, tuple[object, ...]]:
    """`id` -> the named columns, for every row of one exported table."""
    select = ", ".join(f'"{column}"' for column in ("id", *columns))
    return {
        row[0]: tuple(row[1:])
        for row in conn.execute(f'SELECT {select} FROM "{table}"').fetchall()
    }


def main() -> int:
    failures: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        emit_dir = root / "emit"
        emit_dir.mkdir()
        write_spanning(emit_dir, None)

        print("-- column_target_kinds")
        with open_emit(emit_dir) as emit:
            for table, column, expected in _TARGET_COLUMNS:
                got = column_target_kinds(emit.sidecar, table, column)
                print(f"   {table}.{column}: {got}")
                if got != expected:
                    failures.append(f"{table}.{column}: {got} != {expected}")

        config = root / "base.yaml"
        config.write_text(SAMPLE_CONFIG, encoding="utf-8")
        dataset = root / "base.duckdb"
        exit_code = cmd_export(emit_dir, config, dataset, "duckdb")
        if exit_code != 0:
            print(f"FAIL: cmd_export exited {exit_code}")
            return 1

        conn = duckdb.connect(str(dataset), read_only=True)
        try:
            tables = {row[0] for row in conn.execute("SHOW TABLES").fetchall()}
            print(f"-- tables: {sorted(tables)}")
            if "engine__pairing" in tables:
                failures.append("engine__pairing was exported")

            for table, expected_rows in _EXPECTED_ROWS.items():
                columns = _REFERENCE_COLUMNS[table]
                rows = read_rows(conn, table, columns)
                print(f"-- {table} {columns}")
                for record_id, values in rows.items():
                    print(f"   {record_id}: {values}")
                for record_id, expected in expected_rows.items():
                    if rows.get(record_id) != expected:
                        failures.append(
                            f"{table} {record_id}: {rows.get(record_id)} != {expected}"
                        )

            origins = read_rows(conn, "customer", ("origin", "origin_number"))
            print("-- customer (origin, origin_number)")
            for record_id, values in origins.items():
                print(f"   {record_id}: {values}")
            if origins != _EXPECTED_ORIGINS:
                failures.append(f"customer origins {origins} != {_EXPECTED_ORIGINS}")
        finally:
            conn.close()

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    print(
        "SUCCESS: base carries origin columns and readable any-kind references"
        " over declared targets; engine__pairing excluded"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
