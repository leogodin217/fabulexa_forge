#!/usr/bin/env python
"""
Demo: the dimensional export compiles and runs on a builder emit, deterministically.
`fabulexa-forge export` runs on the spanning fixture with a config carrying a
type-2 dimension with `scd_window` and `date_ref` columns, an inline
supplement and a rebase block, to CSV and to DuckDB in temp dirs, twice each.
Each CSV pair is compared file by file and each DuckDB pair table by table;
both must be byte-identical (DuckDB: identical rows in stored order).
Sprint: dimensional-membership-and-domain
Phase: 4

Run from the worktree root with `uv run python <this file>`.
"""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
from pathlib import Path

import duckdb

_TESTS = Path(__file__).resolve().parents[4] / "tests"
sys.path.insert(0, str(_TESTS))

from exporters.dimensional._spanning import write_dimensional_spanning  # noqa: E402
from fabulexa_forge.cli import main as cli_main  # noqa: E402

SAMPLE_CONFIG = """
mode: dimensional
rebase:
  base_date: "2025-03-01T00:00:00"
  timezone: Europe/London
date_dimension:
  from: "2025-01-01"
  to: "2025-12-31"
dimensional:
  tables:
    - name: dim_customer
      role: dim
      scd: type2
      source:
        grain: records
        kind: customer
      key: [customer_id, valid_from]
      columns:
        - {name: customer_id, from: record_id}
        - {name: segment, from: prop__segment}
        - {name: loyalty_state, from: prop__state__loyalty}
        - {name: valid_from, derived: {scd_window: valid_from}}
        - {name: valid_from_date_key, date_ref: {scd_window: valid_from}}
        - {name: valid_to, derived: {scd_window: valid_to}}
        - {name: valid_to_date_key, date_ref: {scd_window: valid_to}}
supplements:
  - name: segment_label
    columns: {segment: VARCHAR, label: VARCHAR}
    rows:
      - {segment: retail, label: Retail}
      - {segment: business, label: Business}
"""


def _export(emit: Path, config: Path, out: Path, fmt: str) -> None:
    """Run the `export` verb through the CLI; raise on a non-zero exit."""
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = cli_main(["export", str(emit), str(config), str(out), "--fmt", fmt])
    if code != 0:
        raise SystemExit(f"FAIL: export --fmt {fmt} exited {code}: {stderr.getvalue()}")
    print(stdout.getvalue().rstrip())


def _csv_identical(left: Path, right: Path) -> bool:
    """Compare two CSV export directories file by file, byte for byte."""
    names = sorted(p.name for p in left.iterdir())
    if names != sorted(p.name for p in right.iterdir()):
        return False
    for name in names:
        same = (left / name).read_bytes() == (right / name).read_bytes()
        print(f"  {name}: {'identical' if same else 'DIFFERS'}")
        if not same:
            return False
    return True


def _duckdb_tables(db: Path) -> dict[str, list[tuple[object, ...]]]:
    """Every table of a DuckDB export, its rows in stored order."""
    conn = duckdb.connect(str(db), read_only=True)
    try:
        names = [row[0] for row in conn.execute("SHOW TABLES").fetchall()]
        return {
            name: conn.execute(f'SELECT * FROM "{name}"').fetchall()
            for name in sorted(names)
        }
    finally:
        conn.close()


def _duckdb_identical(left: Path, right: Path) -> bool:
    """Compare two DuckDB exports table by table."""
    left_tables, right_tables = _duckdb_tables(left), _duckdb_tables(right)
    if sorted(left_tables) != sorted(right_tables):
        return False
    for name, rows in left_tables.items():
        same = rows == right_tables[name]
        print(f"  {name}: {len(rows)} rows, {'identical' if same else 'DIFFERS'}")
        if not same:
            return False
    return True


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        emit = root / "emit"
        emit.mkdir()
        write_dimensional_spanning(emit, None)
        config = root / "config.yaml"
        config.write_text(SAMPLE_CONFIG, encoding="utf-8")

        csv_runs = [root / "csv_a", root / "csv_b"]
        for out in csv_runs:
            out.mkdir()
            _export(emit, config, out, "csv")
        print("CSV pair:")
        if not _csv_identical(*csv_runs):
            print("FAIL: the two CSV exports differ")
            return 1

        db_runs = [root / "a.duckdb", root / "b.duckdb"]
        for out in db_runs:
            _export(emit, config, out, "duckdb")
        print("DuckDB pair:")
        if not _duckdb_identical(*db_runs):
            print("FAIL: the two DuckDB exports differ")
            return 1

    print("SUCCESS: CSV and DuckDB exports of the spanning fixture are byte-identical")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
