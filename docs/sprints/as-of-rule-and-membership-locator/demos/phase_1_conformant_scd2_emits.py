#!/usr/bin/env python
"""
Demo: the SCD-2 tests' emits rebuilt to conform — a patient emit with
creation seeds validates clean (C1–C20), and its versioned intervals and
type-2 dimension rows print as test_scd.py / test_versioned_intervals.py
assert them.
Sprint: as-of-rule-and-membership-locator
Phase: 1

Run from the repo root:
    uv run python \
        docs/sprints/as-of-rule-and-membership-locator/demos/phase_1_conformant_scd2_emits.py
"""

from __future__ import annotations

import csv
import sys
import tempfile
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.emit_rows import history_row, structural_row  # noqa: E402
from _support.sidecar_builder import (  # noqa: E402
    OriginDecl,
    TypeDecl,
    prop_column,
    write_emit,
)

from fabulexa_forge.cli import main  # noqa: E402
from fabulexa_forge.derivations.versioned_intervals import (  # noqa: E402
    build_versioned_intervals_sql,
)
from fabulexa_forge.reader.conformance import validate  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

SAMPLE_CONFIG = """
mode: dimensional

dimensional:
  tables:
    - name: dim_patient
      role: dim
      scd: type2
      source:
        grain: records
        kind: patient
      key: [patient_id, valid_from]
      columns:
        - name: patient_id
          from: record_id
        - name: name
          from: prop__name
        - name: status
          from: prop__status
        - name: admission_count
          from: prop__admission_count
        - name: valid_from
          derived:
            scd_window: valid_from
        - name: valid_to
          derived:
            scd_window: valid_to
"""

_PATIENT = TypeDecl(
    name="patient",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(
        prop_column(
            "prop__name", "VARCHAR", history_tracked=False, temporal_class="constant"
        ),
        prop_column(
            "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
        ),
        prop_column(
            "prop__admission_count",
            "BIGINT",
            history_tracked=True,
            temporal_class="tracked",
        ),
    ),
)

# a001 is test_n_versions_from_n_change_points' scenario: created at its first
# status instant (10), where admission_count gets its creation seed.
_EXPECTED_INTERVALS = [
    ("a001", 10, 20, "admitted", "3"),
    ("a001", 20, 30, "under_treatment", "3"),
    ("a001", 30, None, "discharged", "3"),
    ("a002", 15, None, "admitted", "1"),
]
_EXPECTED_DIM = [
    ["a001", "Alice", "admitted", "3", "10", "20"],
    ["a001", "Alice", "under_treatment", "3", "20", "30"],
    ["a001", "Alice", "discharged", "3", "30", ""],
    ["a002", "Bob", "admitted", "1", "15", ""],
]


def _patient_row(
    record_id: str, index: int, created: int, last: int, name: str, status: str, n: int
) -> dict[str, object]:
    """One listed, active records__patient row on the trunk."""
    return {
        **structural_row(record_id, index, created, last, "listed", None),
        "prop__name": name,
        "prop__status": status,
        "prop__admission_count": n,
    }


def _write_patient_emit(emit_dir: Path) -> Path:
    """The rebuilt SCD-2 emit: every tracked property seeded at creation."""
    write_emit(
        emit_dir,
        types=[_PATIENT],
        rows={
            "records__patient": [
                _patient_row("a001", 0, 10, 30, "Alice", "discharged", 3),
                _patient_row("a002", 1, 15, 15, "Bob", "admitted", 1),
            ],
            "history": [
                history_row("patient", "a001", "status", 10, "admitted"),
                history_row("patient", "a001", "admission_count", 10, "3"),
                history_row("patient", "a001", "status", 20, "under_treatment"),
                history_row("patient", "a001", "status", 30, "discharged"),
                history_row("patient", "a002", "status", 15, "admitted"),
                history_row("patient", "a002", "admission_count", 15, "1"),
            ],
        },
        branches=[
            {"fork_path": "trunk", "parent": None, "slice_at": 1000, "replication": ""}
        ],
    )
    return emit_dir


def _validate_and_intervals(emit_dir: Path) -> tuple[list[str], list[tuple]]:
    """The failing checks, and the versioned intervals over both tracked props."""
    with open_emit(emit_dir) as emit:
        report = validate(emit)
        sql = build_versioned_intervals_sql(
            emit.sidecar,
            "trunk",
            "patient",
            frozenset({"status", "admission_count"}),
            {},
        )
        intervals = emit.query(sql, ())
    failing = [r.check for r in report.results if not r.passed]
    print(f"== conformance: {len(report.results)} checks, failing: {failing or 'none'}")
    print("\n== versioned intervals (record_id, start, end, status, admission_count)")
    for row in intervals:
        print("  " + repr(row))
    return failing, [tuple(row) for row in intervals]


def _export_dim(emit_dir: Path, root: Path) -> list[list[str]] | None:
    """Export dim_patient to CSV; its data rows, or None when export fails."""
    config_path = root / "dimensional.yaml"
    config_path.write_text(SAMPLE_CONFIG)
    out = root / "out"
    out.mkdir()
    code = main(["export", str(emit_dir), str(config_path), str(out), "--fmt", "csv"])
    if code != 0:
        print(f"FAIL: export exited {code}")
        return None
    with (out / "dim_patient.csv").open(newline="") as handle:
        header, *rows = list(csv.reader(handle))
    print(f"\n== dim_patient.csv ({len(rows)} rows)\n  " + ", ".join(header))
    for row in rows:
        print("  " + ", ".join(row))
    return rows


def main_demo() -> int:
    """Build the seeded emit, validate it, and print its SCD-2 reconstructions."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "emit").mkdir()
        emit_dir = _write_patient_emit(root / "emit")
        failing, intervals = _validate_and_intervals(emit_dir)
        dim_rows = _export_dim(emit_dir, root)

    if failing:
        print(f"FAIL: the rebuilt emit fails {failing}")
        return 1
    if intervals != _EXPECTED_INTERVALS:
        print(f"FAIL: intervals {intervals} != {_EXPECTED_INTERVALS}")
        return 1
    if dim_rows != _EXPECTED_DIM:
        print(f"FAIL: dim_patient rows {dim_rows} != {_EXPECTED_DIM}")
        return 1
    print(
        "\nSUCCESS: the seeded SCD-2 emit passes C1–C20; a001 reconstructs to"
        " 3 versions (10, 20, 30) as the tests assert"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main_demo())
