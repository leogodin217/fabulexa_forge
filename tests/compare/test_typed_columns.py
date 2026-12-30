"""Tests for `compare` over columns of types Arrow cannot carry: a typed
export equals itself, its CSV export and a text copy; one changed value is
found; a nested type is refused. Also over temporal values Python cannot hold."""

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
    wanted = "integer" if column.sql_type in {"HUGEINT", "UHUGEINT"} else "text"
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


def test_blob_export_equals_its_csv_export(tmp_path: Path) -> None:
    """A BLOB's CSV text is the hex `compare` reads; another byte is found."""
    select = "SELECT * FROM (VALUES (0, '{}'::BLOB), (1, NULL)) AS t(k, v)"
    same, changed = select.format("\\xAB\\x00z"), select.format("\\xAB\\x01z")
    expected, csv_dir = tmp_path / "expected.duckdb", tmp_path / "csv"
    csv_dir.mkdir()
    with open_emit(build_test_emit(tmp_path)) as emit:
        write_duckdb(emit, {"t": (same,)}, expected, {})
        write_csv(emit, "t", (same,), csv_dir)
        result = compare_datasets(expected, csv_dir)
        assert result.equal, result
        write_csv(emit, "t", (changed,), csv_dir)
    (table,) = compare_datasets(expected, csv_dir).tables
    assert table.rows is not None
    assert table.rows.missing == (("0", "ab007a"),)
    assert table.rows.extra == (("0", "ab017a"),)


@pytest.mark.parametrize(
    "select",
    [
        "SELECT * FROM (VALUES (0, '', ''::BLOB), (1, NULL, NULL), (2, 'x', 'z'::BLOB))"
        " AS t(k, a_text, a_blob)",
        "SELECT * FROM (VALUES ('a' || chr(13) || 'b'), (chr(13) || chr(10)),"
        " (chr(10)), (chr(13)), ('a' || chr(13) || chr(10) || 'b')) AS t(a_text)",
        "SELECT * FROM (VALUES (''), (NULL), ('x'), (NULL)) AS t(a_text)",
        "SELECT * FROM (VALUES (INTERVAL '109 days 09:52:07.299783'), (NULL),"
        " (INTERVAL '-3 days -1 hours'), (INTERVAL '1 day' - INTERVAL '1 second'),"
        " (INTERVAL '14 months 2 days'), (INTERVAL '30 hours')) AS t(a_length)",
        "SELECT k % 2 AS k, sum(k) AS total FROM range(5) AS r(k) GROUP BY 1",
        "SELECT sum(v) AS total FROM (VALUES (9223372036854775807::BIGINT),"
        " (9223372036854775807::BIGINT)) AS t(v)",
    ],
    ids=[
        "empty-values",
        "line-ends",
        "one-column",
        "lengths",
        "sums",
        "sum-past-bigint",
    ],
)
def test_csv_and_duckdb_exports_of_one_table_are_equal(
    tmp_path: Path, select: str
) -> None:
    """Empty texts and BLOBs, line ends inside a text, a missing value alone in its row, lengths with
    days or months and a sum (HUGEINT): neither format loses a value."""
    expected, csv_dir = tmp_path / "expected.duckdb", tmp_path / "csv"
    csv_dir.mkdir()
    with open_emit(build_test_emit(tmp_path)) as emit:
        write_duckdb(emit, {"t": (select,)}, expected, {})
        written = write_csv(emit, "t", (select,), csv_dir)
    result = compare_datasets(expected, csv_dir)
    assert result.equal, result
    assert result.tables[0].actual_rows == written.row_count


def test_a_csv_length_counts_a_day_as_24_hours(tmp_path: Path) -> None:
    """`1 day 02:00:00` equals 26 hours; another day more is found."""
    expected = build_duckdb(
        tmp_path / "e.duckdb", ["CREATE TABLE t AS SELECT INTERVAL '26 hours' AS v"]
    )
    csv_dir = tmp_path / "csv"
    csv_dir.mkdir()
    with open_emit(build_test_emit(tmp_path)) as emit:
        write_csv(emit, "t", ("SELECT INTERVAL '1 day 2 hours' AS v",), csv_dir)
        assert compare_datasets(expected, csv_dir).equal
        write_csv(emit, "t", ("SELECT INTERVAL '2 days 2 hours' AS v",), csv_dir)
    (table,) = compare_datasets(expected, csv_dir).tables
    assert table.rows is not None
    assert table.rows.missing == (("26:00:00.000000",),)
    assert table.rows.extra == (("50:00:00.000000",),)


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


_TEMPORAL_SELECT = (
    "SELECT CAST('{ns}' AS TIMESTAMP_NS) AS ns, CAST('{ts}' AS TIMESTAMP) AS ts,"
    " CAST('{tz}' AS TIMESTAMPTZ) AS tz, CAST('{d}' AS DATE) AS d,"
    " CAST('{t}' AS TIME) AS t"
)
_TEMPORAL_TEXTS = {
    "ns": "1960-01-01 00:00:00.123456789",
    "ts": "infinity",
    "tz": "-infinity",
    "d": "infinity",
    "t": "24:00:00",
}
"""A value per temporal type that no Python value equals."""


def test_temporal_values_python_cannot_hold_equal_themselves(tmp_path: Path) -> None:
    """In a DuckDB copy and in the CSV export, a nanosecond part included."""
    select = _TEMPORAL_SELECT.format(**_TEMPORAL_TEXTS)
    expected = build_duckdb(tmp_path / "e.duckdb", [f"CREATE TABLE t AS {select}"])
    csv_dir = tmp_path / "csv"
    csv_dir.mkdir()
    with open_emit(build_test_emit(tmp_path)) as emit:
        write_csv(emit, "t", (select,), csv_dir)
    for actual in (shutil.copy(expected, tmp_path / "copy.duckdb"), csv_dir):
        result = compare_datasets(expected, actual)
        assert result.equal, result


@pytest.mark.parametrize(
    ("column", "text", "missing", "extra"),
    [
        (
            "ns",
            "1960-01-01 00:00:00.123455789",
            "1960-01-01 00:00:00.123456",
            "1960-01-01 00:00:00.123455",
        ),
        ("ts", "-infinity", "infinity", "-infinity"),
        ("tz", "infinity", "-infinity", "infinity"),
        ("d", "2024-01-01", "infinity", "2024-01-01"),
        ("t", "00:00:00", "24:00:00", "00:00:00.000000"),
    ],
)
def test_changed_temporal_value_is_found(
    tmp_path: Path, column: str, text: str, missing: str, extra: str
) -> None:
    expected, actual = (
        build_duckdb(
            tmp_path / name,
            [
                f"CREATE TABLE t AS SELECT {column} FROM"
                f" ({_TEMPORAL_SELECT.format(**{**_TEMPORAL_TEXTS, column: value})})"
            ],
        )
        for name, value in (
            ("e.duckdb", _TEMPORAL_TEXTS[column]),
            ("a.duckdb", text),
        )
    )
    (table,) = compare_datasets(expected, actual).tables
    assert table.rows is not None
    assert (table.rows.missing, table.rows.extra) == (((missing,),), ((extra,),))


def test_timestamps_compare_at_microsecond_precision(tmp_path: Path) -> None:
    """A nanosecond part alone is no difference, whichever side holds it."""
    paths = [
        build_duckdb(
            tmp_path / f"{index}.duckdb",
            [f"CREATE TABLE t AS SELECT CAST('{text}' AS {sql_type}) AS v"],
        )
        for index, (text, sql_type) in enumerate(
            [
                ("2024-01-01 00:00:00.123456789", "TIMESTAMP_NS"),
                ("2024-01-01 00:00:00.123456", "TIMESTAMP"),
            ]
        )
    ]
    assert compare_datasets(paths[0], paths[1]).equal
    assert compare_datasets(paths[1], paths[0]).equal
