"""Tests for `compare` over columns of types Arrow cannot carry: a typed
export equals itself, its CSV export and a text copy; one changed value is
found; a nested type is refused."""

from __future__ import annotations

import shutil
from typing import TYPE_CHECKING

import pytest
from _support.typed_rows import (
    ALL_VERSIONS,
    SCALAR_COLUMNS,
    TYPED_COLUMNS,
    TypedColumn,
    typed_select,
)

from exporters._emit_fixtures import build_test_emit
from fabulexa_forge._sql import is_integer_type
from fabulexa_forge.compare import compare_datasets
from fabulexa_forge.compare.canonical import family_of
from fabulexa_forge.compare.errors import CompareInputError
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.writers.csv import write_csv
from fabulexa_forge.writers.duckdb import write_duckdb

from ._helpers import build_duckdb

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path


def _export(
    work: Path, name: str, columns: Sequence[TypedColumn], versions: Mapping[int, int]
) -> Path:
    """Export `typed_select` as table `t` of the DuckDB file `name`."""
    emit_dir = work / f"{name}-emit"
    emit_dir.mkdir()
    out = work / name
    with open_emit(build_test_emit(emit_dir)) as emit:
        write_duckdb(emit, {"t": (typed_select(columns, versions),)}, out, {})
    return out


@pytest.mark.parametrize("column", SCALAR_COLUMNS, ids=lambda c: c.name)
def test_family_of_a_type_arrow_cannot_carry(column: TypedColumn) -> None:
    wanted = "integer" if is_integer_type(column.sql_type) else "text"
    assert family_of(column.sql_type) == wanted


def test_typed_export_equals_itself(tmp_path: Path) -> None:
    expected = _export(tmp_path, "expected.duckdb", SCALAR_COLUMNS, ALL_VERSIONS)
    actual = _export(tmp_path, "actual.duckdb", SCALAR_COLUMNS, ALL_VERSIONS)
    result = compare_datasets(expected, actual)
    assert result.equal, result
    assert result.tables[0].expected_rows == 4


def test_typed_export_equals_its_csv_export(tmp_path: Path) -> None:
    expected = _export(tmp_path, "expected.duckdb", SCALAR_COLUMNS, ALL_VERSIONS)
    csv_dir = tmp_path / "csv"
    csv_dir.mkdir()
    with open_emit(tmp_path / "expected.duckdb-emit") as emit:
        write_csv(emit, "t", (typed_select(SCALAR_COLUMNS, ALL_VERSIONS),), csv_dir)
    result = compare_datasets(expected, csv_dir)
    assert result.equal, result


def test_typed_export_equals_a_text_copy(tmp_path: Path) -> None:
    """Either side may hold the text; an integer type stays an integer."""
    columns = [c for c in SCALAR_COLUMNS if not is_integer_type(c.sql_type)]
    typed = _export(tmp_path, "typed.duckdb", columns, ALL_VERSIONS)
    copy = build_duckdb(
        tmp_path / "copy.duckdb",
        [
            "CREATE TABLE t AS SELECT k, CAST(COLUMNS(* EXCLUDE (k)) AS VARCHAR)"
            f" FROM ({typed_select(columns, ALL_VERSIONS)})"
        ],
    )
    for expected, actual in ((typed, copy), (copy, typed)):
        result = compare_datasets(expected, actual)
        assert result.equal, result


@pytest.mark.parametrize("column", SCALAR_COLUMNS, ids=lambda c: c.name)
def test_one_changed_value_is_found(tmp_path: Path, column: TypedColumn) -> None:
    expected = _export(tmp_path, "expected.duckdb", (column,), ALL_VERSIONS)
    actual = _export(tmp_path, "actual.duckdb", (column,), {**ALL_VERSIONS, 0: 1})
    (table,) = compare_datasets(expected, actual).tables
    assert table.schema == ()
    assert table.rows is not None
    assert table.rows.missing == (("0", column.texts[0]),)
    assert table.rows.extra == (("0", column.texts[1]),)


@pytest.mark.parametrize(
    "sql_type",
    [
        "UUID[]",
        "UHUGEINT[]",
        "DECIMAL(5,2)[]",
        "STRUCT(t TIME WITH TIME ZONE)",
    ],
)
def test_nested_type_is_refused_by_name(tmp_path: Path, sql_type: str) -> None:
    dataset = build_duckdb(
        tmp_path / "data.duckdb", [f"CREATE TABLE t (k BIGINT, nested {sql_type})"]
    )
    with pytest.raises(CompareInputError) as caught:
        compare_datasets(dataset, shutil.copy(dataset, tmp_path / "copy.duckdb"))
    assert f"t.nested has unsupported type {sql_type}" in str(caught.value)


def test_nested_typed_export_is_refused(tmp_path: Path) -> None:
    dataset = _export(tmp_path, "nested.duckdb", TYPED_COLUMNS, ALL_VERSIONS)
    with pytest.raises(
        CompareInputError, match=r"t\.uuids has unsupported type UUID\[\]"
    ):
        compare_datasets(dataset, shutil.copy(dataset, tmp_path / "copy.duckdb"))
