"""Tests for C18's run cast (Decision 26).

C18 reads every run value — a type's `prop__run__<L>`, a roles `elem__run`,
an `engine__decision` row's `prop__run` — through `TRY_CAST AS BIGINT`. Each
case is a copy of the spanning fixture with one engine-written run column
retyped in both `run.duckdb` and `base.json`: `validate` returns a report on
every retype, C18 passes while every value casts, and one value made
non-numeric fails C18 at its row, naming the column.
"""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

import pytest

from fabulexa_forge.reader import ConformanceReport, open_emit, validate

from ._fixtures_build import build_spanning_variant
from ._spanning_variants import (
    SpanningVariant,
    _database_defect,
    _retype_defect,
    _set_column,
)

if TYPE_CHECKING:
    from pathlib import Path

    from _support.sidecar_builder import Defect

# (table, run column, a record_id of a row carrying a run value) — every
# engine-written run column of the spanning fixture.
_RUN_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("records__patient", "prop__run__care", "a03"),
    ("membership__patient__roles__bound", "elem__run", "a03"),
    ("membership__patient__roles__output", "elem__run", "a02"),
    ("records__engine__decision", "prop__run", "d01"),
)

_RETYPES: tuple[str, ...] = ("VARCHAR", "DOUBLE")


def _validate_defect(tmp_path: Path, defect: Defect) -> ConformanceReport:
    """Build the spanning fixture with `defect` into tmp_path and validate it."""
    dest = tmp_path / defect.name
    dest.mkdir()
    build_spanning_variant(
        dest, SpanningVariant(defect=defect, clause=defect.name, fails=frozenset())
    )
    with open_emit(dest) as emit:
        return validate(emit)


def _non_numeric_defect(table: str, column: str, record_id: str) -> Defect:
    """`table`.`column` retyped VARCHAR, its value on `record_id`'s rows made
    non-numeric."""
    return _database_defect(
        f"{table}__{column}__non_numeric",
        (
            f'ALTER TABLE "{table}" ALTER COLUMN "{column}" SET DATA TYPE VARCHAR',
            f'UPDATE "{table}" SET "{column}" = \'two\' '
            f"WHERE \"record_id\" = '{record_id}'",
        ),
        partial(_set_column, table=table, column=column, members={"type": "VARCHAR"}),
    )


def _c18(report: ConformanceReport) -> tuple[bool, tuple[str, ...]]:
    """C18's verdict and messages in `report`."""
    result = next(r for r in report.results if r.check == "C18")
    return result.passed, result.messages


@pytest.mark.parametrize("duckdb_type", _RETYPES)
@pytest.mark.parametrize(
    ("table", "column"), [(table, column) for table, column, _ in _RUN_COLUMNS]
)
def test_retyped_run_column_validates_and_passes_c18(
    tmp_path: Path, table: str, column: str, duckdb_type: str
) -> None:
    """A run column retyped VARCHAR or DOUBLE, every value casting: `validate`
    returns a report and C18 passes."""
    # Arrange
    defect = _retype_defect(
        f"{table}__{column}__{duckdb_type}", table, column, duckdb_type
    )

    # Act
    report = _validate_defect(tmp_path, defect)

    # Assert
    passed, messages = _c18(report)
    assert passed, messages


@pytest.mark.parametrize(("table", "column", "record_id"), _RUN_COLUMNS)
def test_non_numeric_run_value_fails_c18_at_its_row(
    tmp_path: Path, table: str, column: str, record_id: str
) -> None:
    """One run value made non-numeric fails C18 at its row, naming the table,
    the record_id and the column."""
    # Arrange
    defect = _non_numeric_defect(table, column, record_id)

    # Act
    report = _validate_defect(tmp_path, defect)

    # Assert
    passed, messages = _c18(report)
    assert not passed
    assert any(
        f"table {table!r}" in m
        and f"record_id {record_id!r}" in m
        and f"{column} 'two' does not cast to BIGINT" in m
        for m in messages
    ), messages
