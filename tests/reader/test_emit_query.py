"""Tests for Emit.query, Emit.close, and the context manager."""

from __future__ import annotations

from pathlib import Path

import pytest
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column, write_emit

from fabulexa_forge._sql import render_bool_parse_expr, render_duration_expr
from fabulexa_forge.config.models import BoolTexts
from fabulexa_forge.errors import BoolTextUnmatched, DurationNotWhole
from fabulexa_forge.reader import RunDatabaseError, open_emit

from ._emit_helpers import write_minimal_emit


def _patient_row(
    record_id: str, record_index: int, active: bool, age: int, score: float
) -> dict[str, object]:
    """One listed records__patient row on the trunk; an inactive one ended at 0."""
    ended_at = None if active else 0
    return {
        "fork_path": "trunk",
        "record_id": record_id,
        "created_sim_time": 0,
        "active": active,
        "deactivated_at": ended_at,
        "last_mutation_sim_time": ended_at or 0,
        "record_index": record_index,
        "origin": "listed",
        "origin_number": None,
        "prop__age": age,
        "prop__score": score,
    }


def _emit_with_data(tmp_path: Path) -> Path:
    """Write an emit whose records__patient table holds two rows of typed data."""
    patient = TypeDecl(
        name="patient",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__age",
                "BIGINT",
                history_tracked=False,
                temporal_class="constant",
            ),
            prop_column(
                "prop__score",
                "DOUBLE",
                history_tracked=False,
                temporal_class="constant",
            ),
        ),
    )
    write_emit(
        tmp_path,
        types=(patient,),
        rows={
            "records__patient": [
                _patient_row("p1", 0, True, 30, 0.75),
                _patient_row("p2", 1, False, 45, 0.5),
            ]
        },
    )
    return tmp_path


# ---------------------------------------------------------------------------
# Query returns rows as tuples
# ---------------------------------------------------------------------------


def test_query_returns_rows_as_tuples(tmp_path: Path) -> None:
    """query returns rows as tuples in ORDER BY order."""
    _emit_with_data(tmp_path)
    with open_emit(tmp_path) as emit:
        rows = emit.query(
            "SELECT record_id, prop__age FROM records__patient ORDER BY prop__age", ()
        )
    assert rows == [("p1", 30), ("p2", 45)]


def test_query_native_types_are_preserved(tmp_path: Path) -> None:
    """DuckDB-native Python types come back untransformed."""
    _emit_with_data(tmp_path)
    with open_emit(tmp_path) as emit:
        rows = emit.query(
            "SELECT record_id, prop__age, prop__score, active "
            "FROM records__patient ORDER BY record_id",
            (),
        )
    assert rows[0] == ("p1", 30, 0.75, True)
    assert isinstance(rows[0][0], str)
    assert isinstance(rows[0][1], int)
    assert isinstance(rows[0][2], float)
    assert isinstance(rows[0][3], bool)


# ---------------------------------------------------------------------------
# Bound parameters
# ---------------------------------------------------------------------------


def test_query_bound_parameter(tmp_path: Path) -> None:
    """A bound parameter is passed through parameters and not string-interpolated."""
    _emit_with_data(tmp_path)
    with open_emit(tmp_path) as emit:
        rows = emit.query(
            "SELECT record_id FROM records__patient WHERE prop__age = ?", (30,)
        )
    assert rows == [("p1",)]


# ---------------------------------------------------------------------------
# Read-only: DML/DDL raises RunDatabaseError
# ---------------------------------------------------------------------------


def test_create_table_raises_run_database_error(tmp_path: Path) -> None:
    """A CREATE TABLE statement raises RunDatabaseError (connection is read-only)."""
    write_minimal_emit(tmp_path)
    with open_emit(tmp_path) as emit:
        with pytest.raises(RunDatabaseError):
            emit.query("CREATE TABLE forbidden (x INT)", ())


def test_insert_raises_run_database_error(tmp_path: Path) -> None:
    """An INSERT statement raises RunDatabaseError (connection is read-only)."""
    _emit_with_data(tmp_path)
    with open_emit(tmp_path) as emit:
        with pytest.raises(RunDatabaseError):
            emit.query(
                "INSERT INTO records__patient VALUES "
                "('trunk', 'p3', 0, true, NULL, 0, 2, 'listed', NULL, 50, 0.9)",
                (),
            )


# ---------------------------------------------------------------------------
# A rendering's own refusal
# ---------------------------------------------------------------------------


def test_length_that_is_not_whole_raises_duration_not_whole(tmp_path: Path) -> None:
    """The error `render_duration_expr` raises surfaces as DurationNotWhole, its
    message the refusal alone, from the row and the typed read."""
    write_minimal_emit(tmp_path)
    expr = render_duration_expr("1", "days", "error", "orders", "terms")
    message = "column 'terms' on 'orders': value 1 ns is not a whole number of days"
    with open_emit(tmp_path) as emit:
        with pytest.raises(DurationNotWhole) as rows:
            emit.query(f"SELECT {expr}", ())
        with pytest.raises(DurationNotWhole) as typed:
            emit.query_typed(f"SELECT {expr}", ())
    assert (str(rows.value), str(typed.value)) == (message, message)


def test_text_that_is_neither_raises_bool_text_unmatched(tmp_path: Path) -> None:
    """The error `render_bool_parse_expr` raises surfaces as BoolTextUnmatched, its
    message the refusal alone, the text's own line breaks kept."""
    write_minimal_emit(tmp_path)
    texts = BoolTexts(true="yes", false="no")
    value = "'may' || chr(10) || 'be'"
    expr = render_bool_parse_expr(f"({value})", texts, "error", "orders", "paid")
    with open_emit(tmp_path) as emit:
        with pytest.raises(BoolTextUnmatched) as refused:
            emit.query(f"SELECT {expr}", ())
    assert str(refused.value) == (
        "column 'paid' on 'orders': value 'may\nbe' is neither 'yes' nor 'no'"
    )


# ---------------------------------------------------------------------------
# close is idempotent
# ---------------------------------------------------------------------------


def test_close_is_idempotent(tmp_path: Path) -> None:
    """Two calls to close() produce no error."""
    write_minimal_emit(tmp_path)
    emit = open_emit(tmp_path)
    emit.close()
    emit.close()  # second call must not raise


# ---------------------------------------------------------------------------
# query after close raises RunDatabaseError
# ---------------------------------------------------------------------------


def test_query_after_close_raises_run_database_error(tmp_path: Path) -> None:
    """query() on a closed Emit raises RunDatabaseError, not a bare duckdb error."""
    _emit_with_data(tmp_path)
    emit = open_emit(tmp_path)
    emit.close()
    with pytest.raises(RunDatabaseError, match="query failed"):
        emit.query("SELECT record_id FROM records__patient", ())


# ---------------------------------------------------------------------------
# Context manager closes on exit
# ---------------------------------------------------------------------------


def test_context_manager_closes_on_exit(tmp_path: Path) -> None:
    """with open_emit(...) as emit: closes on exit without error."""
    write_minimal_emit(tmp_path)
    with open_emit(tmp_path) as emit:
        assert emit.emit_dir == tmp_path
    # After the with block, a second close must still be idempotent
    emit.close()
