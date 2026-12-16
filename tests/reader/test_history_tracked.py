"""Tests for ColumnSpec.history_tracked, Sidecar.history_tracked_available, and C11."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from _support.emit_rows import structural_row
from _support.sidecar_builder import (
    Defect,
    OriginDecl,
    TypeDecl,
    prop_column,
    write_emit,
)

from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    import duckdb


def _tracked_prop(name: str, history_tracked: bool) -> dict[str, object]:
    """A VARCHAR prop__ column with the temporal pair its SCD flag implies."""
    return prop_column(
        f"prop__{name}",
        "VARCHAR",
        history_tracked=history_tracked,
        temporal_class="tracked" if history_tracked else "constant",
    )


def _kind(name: str, *properties: dict[str, object]) -> TypeDecl:
    """A listed dimension type carrying the given prop__ columns."""
    return TypeDecl(
        name=name,
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=properties,
    )


def _history_row(kind: str, prop: str, sim_time: int, value: str) -> dict[str, object]:
    """One trunk history row for (kind, prop) on record r001."""
    return {
        "fork_path": "trunk",
        "kind": kind,
        "record_id": "r001",
        "property": prop,
        "sim_time": sim_time,
        "value": value,
    }


def _record_row(last_mutation: int = 10, **values: object) -> dict[str, object]:
    """The listed record r001, created at 10, with the given prop__ cells."""
    return {**structural_row("r001", 0, 10, last_mutation, "listed", None), **values}


_TRUNK = ({"fork_path": "trunk", "parent": None, "slice_at": 20, "replication": ""},)
"""The single trunk branch, sliced at the last row's sim_time."""


def _strip_history_tracked(sidecar: dict[str, object]) -> dict[str, object]:
    """Drop history_tracked from every column: an emit predating the flag."""
    tables = sidecar["tables"]
    assert isinstance(tables, list)
    for table in tables:
        for column in table["columns"]:
            column.pop("history_tracked", None)
    return sidecar


_HISTORY_TRACKED_ABSENT = Defect(
    name="history_tracked_absent", sidecar=_strip_history_tracked
)
"""No column carries history_tracked — the flag predates this emit."""


def _drop_history_from_sidecar(sidecar: dict[str, object]) -> dict[str, object]:
    """Remove the history table from the sidecar's table list."""
    tables = sidecar["tables"]
    assert isinstance(tables, list)
    sidecar["tables"] = [t for t in tables if t["name"] != "history"]
    return sidecar


def _drop_history_from_database(conn: duckdb.DuckDBPyConnection) -> None:
    """Drop the history table from run.duckdb."""
    conn.execute("DROP TABLE history")


_HISTORY_TABLE_ABSENT = Defect(
    name="history_table_absent",
    sidecar=_drop_history_from_sidecar,
    database=_drop_history_from_database,
)
"""Neither the sidecar nor run.duckdb carries the history table."""


def _write_patient_emit(
    dest: Path,
    *,
    history_tracked: bool,
    history: list[dict[str, object]] | None = None,
    defect: Defect | None = None,
) -> Path:
    """Write an emit whose records__patient table carries prop__status.

    Args:
        dest: The emit directory.
        history_tracked: prop__status's SCD flag.
        history: The history rows; None writes no history rows and no record.
            Given, record r001 is written too, its prop__status `active`.
        defect: The one named defect to apply, if any.

    Returns:
        dest.
    """
    write_emit(
        dest,
        types=(_kind("patient", _tracked_prop("status", history_tracked)),),
        rows={}
        if history is None
        else {
            "records__patient": [_record_row(prop__status="active")],
            "history": history,
        },
        branches=_TRUNK,
        defect=defect,
    )
    return dest


def test_column_spec_history_tracked_true(tmp_path: Path) -> None:
    """ColumnSpec.history_tracked is True when the column declares history_tracked: true."""
    emit_dir = _write_patient_emit(tmp_path, history_tracked=True)
    with open_emit(emit_dir) as emit:
        cols = emit.sidecar.columns("records__patient")
        prop_col = next(c for c in cols if c.name == "prop__status")
        assert prop_col.history_tracked is True


def test_column_spec_history_tracked_false(tmp_path: Path) -> None:
    """ColumnSpec.history_tracked is False when the column declares history_tracked: false."""
    emit_dir = _write_patient_emit(tmp_path, history_tracked=False)
    with open_emit(emit_dir) as emit:
        cols = emit.sidecar.columns("records__patient")
        prop_col_spec = next(c for c in cols if c.name == "prop__status")
        assert prop_col_spec.history_tracked is False


def test_column_spec_history_tracked_none_when_absent(tmp_path: Path) -> None:
    """ColumnSpec.history_tracked is None when the column does not declare the field."""
    emit_dir = _write_patient_emit(
        tmp_path, history_tracked=True, defect=_HISTORY_TRACKED_ABSENT
    )
    with open_emit(emit_dir) as emit:
        cols = emit.sidecar.columns("records__patient")
        prop_col = next(c for c in cols if c.name == "prop__status")
        assert prop_col.history_tracked is None


def test_history_tracked_available_true_when_any_column_has_flag(
    tmp_path: Path,
) -> None:
    """Sidecar.history_tracked_available() returns True when any column carries the flag."""
    emit_dir = _write_patient_emit(tmp_path, history_tracked=True)
    with open_emit(emit_dir) as emit:
        assert emit.sidecar.history_tracked_available() is True


def test_history_tracked_available_false_when_no_column_has_flag(
    tmp_path: Path,
) -> None:
    """Sidecar.history_tracked_available() returns False when no column carries the flag."""
    emit_dir = _write_patient_emit(
        tmp_path, history_tracked=True, defect=_HISTORY_TRACKED_ABSENT
    )
    with open_emit(emit_dir) as emit:
        assert emit.sidecar.history_tracked_available() is False


def test_history_tracked_passes_validate_c1(tmp_path: Path) -> None:
    """A sidecar with history_tracked columns passes C1 conformance (re-vendored schema)."""
    from fabulexa_forge.reader.conformance import validate

    emit_dir = _write_patient_emit(tmp_path, history_tracked=True)
    with open_emit(emit_dir) as emit:
        report = validate(emit)
    check_map = {r.check: r for r in report.results}
    assert check_map["C1"].passed, str(check_map["C1"].messages)


# ---------------------------------------------------------------------------
# C11: Column SCD class consistency
# ---------------------------------------------------------------------------


def test_c11_positive_tracked_col_with_history_row_passes(tmp_path: Path) -> None:
    """C11 passes when history row (kind, property) has prop__ col with history_tracked=True."""
    from fabulexa_forge.reader.conformance import run_check

    # A history row for (patient, status) → prop__status must have history_tracked=True
    emit_dir = _write_patient_emit(
        tmp_path,
        history_tracked=True,
        history=[_history_row("patient", "status", 10, "active")],
    )

    with open_emit(emit_dir) as emit:
        result = run_check(emit, "C11")
    assert result.passed, f"C11 should pass; messages={result.messages}"
    assert result.messages == ()


def test_c11_no_skip_guard_without_history_tracked_flags(tmp_path: Path) -> None:
    """C11 has no skip guard: a history row whose prop__ column lacks
    history_tracked fails the forward clause, with no skip recorded."""
    from fabulexa_forge.reader.conformance import run_check

    emit_dir = _write_patient_emit(
        tmp_path,
        history_tracked=True,
        history=[_history_row("patient", "status", 10, "active")],
        defect=_HISTORY_TRACKED_ABSENT,
    )

    with open_emit(emit_dir) as emit:
        result = run_check(emit, "C11")
    assert not result.passed
    assert any("status" in m for m in result.messages), str(result.messages)
    assert result.skips == ()


@pytest.mark.nonconformant_emit(
    checks={"C11"}, reason="a history series names a property with no column"
)
def test_c11_negative_absent_prop_column(tmp_path: Path) -> None:
    """C11 fails when history has (kind, property) but prop__ column absent from sidecar."""
    from fabulexa_forge.reader.conformance import run_check

    # Build a sidecar with prop__status tracked, but history will have a different prop
    # A history row for (patient, name) — prop__name is NOT in the sidecar
    emit_dir = _write_patient_emit(
        tmp_path,
        history_tracked=True,
        history=[
            _history_row("patient", "status", 10, "active"),
            _history_row("patient", "name", 10, "Alice"),
        ],
    )

    with open_emit(emit_dir) as emit:
        result = run_check(emit, "C11")
    assert not result.passed, "C11 should fail — prop__name absent from sidecar"
    assert any("name" in m for m in result.messages), str(result.messages)


@pytest.mark.nonconformant_emit(
    checks={"C11"}, reason="a history series names an untracked column"
)
def test_c11_negative_flagged_false(tmp_path: Path) -> None:
    """C11 fails when history row references a prop__ column with history_tracked=False."""
    from fabulexa_forge.reader.conformance import run_check

    # prop__status has history_tracked=False but appears in history
    emit_dir = _write_patient_emit(
        tmp_path,
        history_tracked=False,
        history=[_history_row("patient", "status", 10, "active")],
    )

    with open_emit(emit_dir) as emit:
        result = run_check(emit, "C11")
    assert not result.passed, (
        "C11 should fail — history_tracked=False but history row exists"
    )
    assert any("status" in m for m in result.messages), str(result.messages)


def test_c11_kind_without_records_needs_no_history_rows(tmp_path: Path) -> None:
    """C11 passes when a kind with a tracked column has no records and no history
    rows: the converse clause holds only a kind with at least one record."""
    from fabulexa_forge.reader.conformance import run_check

    # No history rows → the forward clause has nothing to check; no patient
    # records → neither has the converse
    emit_dir = _write_patient_emit(tmp_path, history_tracked=True)

    with open_emit(emit_dir) as emit:
        result = run_check(emit, "C11")
    assert result.passed, f"C11 should pass; messages={result.messages}"
    assert result.messages == ()


def test_c11_skip_when_history_table_absent(tmp_path: Path) -> None:
    """C11 records a SKIP when the history table is absent from the emit catalog.

    Even though the sidecar declares history_tracked columns, C11 cannot run
    without a history table and must SKIP (not fail) per conformance.py:1403-1407.
    """
    from fabulexa_forge.reader.conformance import run_check

    # Neither the sidecar nor the DuckDB has history
    emit_dir = _write_patient_emit(
        tmp_path, history_tracked=True, defect=_HISTORY_TABLE_ABSENT
    )
    with open_emit(emit_dir) as emit:
        result = run_check(emit, "C11")

    # C11 must PASS (skip), not fail — no history table means no data to check
    assert result.passed, f"C11 should pass (skip); messages={result.messages}"
    # At least one skip reason must mention the history table being absent
    assert any("history" in s for s in result.skips), (
        f"Expected skip mentioning history table; skips={result.skips}"
    )


@pytest.mark.nonconformant_emit(
    checks={"C11"}, reason="one kind's history names a property with no column"
)
def test_c11_multiple_kinds_partial_failure(tmp_path: Path) -> None:
    """C11 fails and names the offending kind when one kind violates and another passes.

    Two kinds:
    - patient: prop__status has history_tracked=True and a matching history row → passes
    - nurse: history row references prop__score which is absent from the sidecar → fails
    C11 must fail overall and the message must name 'score' (the offending property).
    """
    from fabulexa_forge.reader.conformance import run_check

    write_emit(
        tmp_path,
        types=(
            # prop__status is tracked and will have a matching history row
            _kind("patient", _tracked_prop("status", True)),
            # prop__name is tracked; history will also reference prop__score (absent)
            _kind("nurse", _tracked_prop("name", True)),
        ),
        rows={
            "records__patient": [_record_row(prop__status="active")],
            "records__nurse": [_record_row(prop__name="Nina")],
            "history": [
                # patient.status passes: prop__status is in sidecar with history_tracked=True
                _history_row("patient", "status", 10, "active"),
                # nurse.name passes: prop__name is tracked
                _history_row("nurse", "name", 10, "Nina"),
                # nurse.score fails: prop__score is absent from the sidecar for records__nurse
                _history_row("nurse", "score", 10, "95"),
            ],
        },
        branches=_TRUNK,
    )

    with open_emit(tmp_path) as emit:
        result = run_check(emit, "C11")

    # C11 must fail overall — the nurse kind has a violation
    assert not result.passed, "C11 should fail — nurse.score absent from sidecar"
    # The failure message must name the offending property
    assert any("score" in m for m in result.messages), (
        f"Expected 'score' in messages; messages={result.messages}"
    )
    # The passing kind (patient) must NOT produce a message
    assert not any("status" in m for m in result.messages), (
        f"patient.status passes C11; should not appear in messages; messages={result.messages}"
    )


@pytest.mark.nonconformant_emit(
    checks={"C11"}, reason="two history series name properties with no column"
)
def test_c11_message_order_deterministic(tmp_path: Path) -> None:
    """C11 emits failure messages in sorted (kind, property) order."""
    from fabulexa_forge.reader.conformance import run_check

    # Only prop__z_prop declared; two failing history rows: b_prop and a_prop
    # both absent from sidecar
    write_emit(
        tmp_path,
        types=(_kind("patient", _tracked_prop("z_prop", True)),),
        rows={
            "records__patient": [_record_row(last_mutation=20, prop__z_prop="z")],
            "history": [
                _history_row("patient", "z_prop", 10, "z"),
                _history_row("patient", "b_prop", 10, "x"),
                _history_row("patient", "a_prop", 20, "y"),
            ],
        },
        branches=_TRUNK,
    )

    with open_emit(tmp_path) as emit:
        result = run_check(emit, "C11")
    assert not result.passed
    # Messages should mention a_prop before b_prop (sorted order)
    a_idx = next(i for i, m in enumerate(result.messages) if "a_prop" in m)
    b_idx = next(i for i, m in enumerate(result.messages) if "b_prop" in m)
    assert a_idx < b_idx, f"Expected a_prop before b_prop; messages={result.messages}"
