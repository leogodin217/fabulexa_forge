"""Tests for Emit.query_typed."""

from __future__ import annotations

from pathlib import Path

import pytest
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column, write_emit

from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import RunDatabaseError

from ._emit_helpers import write_minimal_emit


def _emit_with_data(tmp_path: Path) -> Path:
    """Write a minimal emit with a records__thing table containing one row."""
    thing = TypeDecl(
        name="thing",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__name",
                "VARCHAR",
                history_tracked=False,
                temporal_class="constant",
            ),
        ),
    )
    write_emit(
        tmp_path,
        types=(thing,),
        rows={
            "records__thing": [
                {
                    "fork_path": "trunk",
                    "record_id": "id1",
                    "created_sim_time": 0,
                    "active": True,
                    "deactivated_at": None,
                    "last_mutation_sim_time": None,
                    "record_index": 0,
                    "origin": "listed",
                    "origin_number": None,
                    "prop__name": "alpha",
                }
            ]
        },
    )
    return tmp_path


def test_query_typed_carries_pyarrow_table(tmp_path: Path) -> None:
    """query_typed carries a pyarrow.Table with the expected rows."""
    import pyarrow as pa

    emit_dir = _emit_with_data(tmp_path)
    with open_emit(emit_dir) as emit:
        table = emit.query_typed(
            "SELECT fork_path, prop__name FROM records__thing ORDER BY record_id",
            (),
        ).data
    assert isinstance(table, pa.Table)
    assert table.num_rows == 1
    assert table.column("prop__name")[0].as_py() == "alpha"


def test_query_typed_zero_rows_preserves_typed_schema(tmp_path: Path) -> None:
    """A zero-row SELECT still carries the typed schema (not object columns)."""
    import pyarrow as pa

    emit_dir = _emit_with_data(tmp_path)
    with open_emit(emit_dir) as emit:
        table = emit.query_typed(
            "SELECT fork_path, prop__name FROM records__thing WHERE 1=0",
            (),
        ).data
    assert isinstance(table, pa.Table)
    assert table.num_rows == 0
    # Columns must be typed — DuckDB VARCHAR maps to pa.large_utf8() or pa.string()
    assert pa.types.is_string(
        table.schema.field("fork_path").type
    ) or pa.types.is_large_string(table.schema.field("fork_path").type)


def test_query_typed_cast_null_is_typed(tmp_path: Path) -> None:
    """A CAST(NULL AS VARCHAR) column arrives typed, not as an untyped-object column."""
    import pyarrow as pa

    emit_dir = _emit_with_data(tmp_path)
    with open_emit(emit_dir) as emit:
        table = emit.query_typed(
            "SELECT CAST(NULL AS VARCHAR) AS nullcol FROM records__thing",
            (),
        ).data
    assert isinstance(table, pa.Table)
    field = table.schema.field("nullcol")
    # Must be a string type, not null type or object
    assert pa.types.is_string(field.type) or pa.types.is_large_string(field.type), (
        f"expected string type, got {field.type}"
    )


def test_query_typed_non_read_statement_raises(tmp_path: Path) -> None:
    """A non-read statement (DML/DDL) raises RunDatabaseError."""
    emit_dir = write_minimal_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        with pytest.raises(RunDatabaseError):
            emit.query_typed("CREATE TABLE x (a INTEGER)", ()).data


def test_query_typed_after_close_raises_run_database_error(tmp_path: Path) -> None:
    """query_typed() on a closed Emit raises RunDatabaseError, not a bare duckdb error."""
    emit_dir = _emit_with_data(tmp_path)
    emit = open_emit(emit_dir)
    emit.close()
    with pytest.raises(RunDatabaseError, match="query_typed failed"):
        emit.query_typed("SELECT prop__name FROM records__thing", ()).data


def test_query_typed_row_order_matches_query(tmp_path: Path) -> None:
    """query_typed respects the ORDER BY of the SQL."""
    import pyarrow as pa

    emit_dir = _emit_with_data(tmp_path)
    with open_emit(emit_dir) as emit:
        table = emit.query_typed(
            "SELECT prop__name FROM records__thing ORDER BY prop__name DESC",
            (),
        ).data
    assert isinstance(table, pa.Table)
    assert table.num_rows == 1
    assert table.column("prop__name")[0].as_py() == "alpha"
