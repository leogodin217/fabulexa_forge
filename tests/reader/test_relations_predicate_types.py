"""Predicate-column typing in reader/relations.py.

A predicate column renders against its sidecar type; a column the table does
not declare has no type to render against and is refused with
ColumnNotFoundError naming the column and the table, never typed VARCHAR.
Plan-time validation keeps such a column from reaching the builders (rejected
on a clean bundle, dropped with a notice on a marked one); these tests pin the
builders' own refusal.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column, write_emit
from derivations._fixtures import QUEUE_KIND, WAITERS, build_membership_emit

from fabulexa_forge.derivations.row_state_events import build_records_row_ordinal_sql
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import ColumnNotFoundError
from fabulexa_forge.reader.relations import (
    build_membership_relation_sql,
    build_records_relation_sql,
    predicate_conditions,
)

if TYPE_CHECKING:
    from pathlib import Path


def _records_row(record_id: str, record_index: int, count: int) -> dict[str, object]:
    """One records__thing row carrying `prop__count`."""
    return {
        "fork_path": "trunk",
        "record_id": record_id,
        "created_sim_time": 0,
        "active": True,
        "deactivated_at": None,
        "last_mutation_sim_time": None,
        "record_index": record_index,
        "origin": "listed",
        "origin_number": record_index,
        "prop__count": count,
    }


def write_counted_emit(dest: Path) -> Path:
    """Write an emit whose records__thing carries a BIGINT `prop__count`.

    Args:
        dest: An existing, empty directory.

    Returns:
        dest.
    """
    thing = TypeDecl(
        name="thing",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__count",
                "BIGINT",
                history_tracked=False,
                temporal_class="constant",
            ),
        ),
    )
    write_emit(
        dest,
        types=(thing,),
        rows={"records__thing": [_records_row("t1", 0, 3), _records_row("t2", 1, 7)]},
    )
    return dest


def test_present_column_renders_against_its_sidecar_type(tmp_path: Path) -> None:
    """A declared BIGINT predicate column renders a BIGINT-cast literal and the
    relation selects the matching row."""
    emit_dir = write_counted_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        sql = build_records_relation_sql(
            emit.sidecar, "trunk", "thing", {"prop__count": "7"}
        )
        rows = emit.query(f'SELECT "record_id" FROM ({sql}) AS r', ())
    assert "\"prop__count\" = CAST('7' AS BIGINT)" in sql
    assert rows == [("t2",)]


def test_absent_column_raises_column_not_found(tmp_path: Path) -> None:
    """predicate_conditions refuses a column the table does not declare,
    naming the column and the table — no VARCHAR fallback."""
    emit_dir = write_counted_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        columns = emit.sidecar.columns("records__thing")
    with pytest.raises(
        ColumnNotFoundError,
        match=r"no column named 'prop__missing' on table 'records__thing'",
    ):
        predicate_conditions("records__thing", columns, {"prop__missing": "x"})


def test_records_relation_refuses_absent_column(tmp_path: Path) -> None:
    """build_records_relation_sql raises ColumnNotFoundError for an
    undeclared predicate column."""
    emit_dir = write_counted_emit(tmp_path)
    with open_emit(emit_dir) as emit, pytest.raises(ColumnNotFoundError):
        build_records_relation_sql(
            emit.sidecar, "trunk", "thing", {"prop__missing": "x"}
        )


def test_row_ordinal_relation_refuses_absent_column(tmp_path: Path) -> None:
    """build_records_row_ordinal_sql raises ColumnNotFoundError for an
    undeclared filter column."""
    emit_dir = write_counted_emit(tmp_path)
    with open_emit(emit_dir) as emit, pytest.raises(ColumnNotFoundError):
        build_records_row_ordinal_sql(
            emit.sidecar, "trunk", "thing", {"prop__missing": "x"}
        )


def test_membership_relation_refuses_absent_column(tmp_path: Path) -> None:
    """build_membership_relation_sql raises ColumnNotFoundError naming the
    membership table for an undeclared predicate column."""
    emit_dir = build_membership_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        table_name = emit.sidecar.membership_table(QUEUE_KIND, WAITERS).name
        with pytest.raises(
            ColumnNotFoundError,
            match=f"no column named 'elem__missing' on table '{table_name}'",
        ):
            build_membership_relation_sql(
                emit.sidecar, "trunk", QUEUE_KIND, WAITERS, {"elem__missing": "x"}
            )
