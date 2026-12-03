#!/usr/bin/env python
"""
Demo: the base tests rebuilt on the builder.
Sprint: base-over-declared-types
Phase: 1

Builds `build_base_test_emit` (tests/exporters/base/_base_emits.py) and the
spanning fixture (tests/_support/spanning.py), exports each with `mode: base`
to DuckDB through `cmd_export`, and prints each exported table's row count.
Succeeds when the patient emit exports `patient: 3 rows`, the spanning export
carries `engine__pairing` with 0 rows, and tests/port_ledger.yaml has no
`base:` area. Exits non-zero otherwise.

Run from the repo root: uv run python
docs/sprints/base-over-declared-types/demos/phase_1_base_tests_on_builder.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "tests"))

import duckdb
import yaml
from _support.spanning import write_spanning

from exporters.base._base_emits import build_base_test_emit
from fabulexa_forge.cli import cmd_export

_REPO = Path(__file__).resolve().parents[4]

SAMPLE_CONFIG = """
mode: base
"""


def export_row_counts(emit_dir: Path, work: Path) -> dict[str, int]:
    """Export an emit with the sample config to DuckDB through `cmd_export`.

    Args:
        emit_dir: The emit directory.
        work: A scratch directory for the config and the dataset.

    Returns:
        Exported table name -> row count.

    Raises:
        SystemExit: The export exited non-zero.
    """
    config = work / "base.yaml"
    config.write_text(SAMPLE_CONFIG, encoding="utf-8")
    dataset = work / "base.duckdb"
    exit_code = cmd_export(emit_dir, config, dataset, "duckdb")
    if exit_code != 0:
        raise SystemExit(f"FAIL: cmd_export exited {exit_code} on {emit_dir}")
    conn = duckdb.connect(str(dataset), read_only=True)
    try:
        names = [row[0] for row in conn.execute("SHOW TABLES").fetchall()]
        counts: dict[str, int] = {}
        for name in names:
            (count,) = conn.execute(f'SELECT count(*) FROM "{name}"').fetchall()[0]
            counts[name] = count
        return counts
    finally:
        conn.close()


def print_counts(label: str, counts: dict[str, int]) -> None:
    """Print one export's per-table row counts."""
    print(f"-- {label}")
    for name, count in counts.items():
        print(f"   {name}: {count} rows")


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        patient_emit = root / "patient_emit"
        patient_emit.mkdir()
        build_base_test_emit(patient_emit)
        (root / "patient_out").mkdir()
        patient = export_row_counts(patient_emit, root / "patient_out")

        spanning_emit = root / "spanning_emit"
        spanning_emit.mkdir()
        write_spanning(spanning_emit, None)
        (root / "spanning_out").mkdir()
        spanning = export_row_counts(spanning_emit, root / "spanning_out")

    print_counts("build_base_test_emit", patient)
    print_counts("spanning fixture", spanning)

    ledger = yaml.safe_load((_REPO / "tests" / "port_ledger.yaml").read_text())
    print(f"-- ledger areas: {sorted(ledger)}")

    if patient.get("patient") != 3:
        print("FAIL: patient did not export 3 rows")
        return 1
    if spanning.get("engine__pairing") != 0:
        print("FAIL: engine__pairing is not an emitted empty table")
        return 1
    if "base" in ledger:
        print("FAIL: tests/port_ledger.yaml still has a base area")
        return 1
    print("SUCCESS: base exports from builder emits; the base ledger area is gone")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
