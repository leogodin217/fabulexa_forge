"""Tests for the conversion of Arrow cells to Python values: every value comes
back equal to itself, as a Python value, the Arrow scalar or DuckDB's text."""

from __future__ import annotations

import datetime

import duckdb
import pyarrow as pa
import pytest

from fabulexa_forge._arrow_cells import (
    cell_value,
    column_values,
    column_values_or_text,
    duckdb_texts,
)

BEYOND_PYTHON = [
    ("TIMESTAMP_NS", "2024-01-01 00:00:00.123456789"),
    ("TIMESTAMP_NS", "1960-01-01 00:00:00.123456789"),
    ("TIMESTAMP_NS", "infinity"),
    ("TIMESTAMP", "-infinity"),
    ("TIMESTAMP", "20000-01-01 00:00:00"),
    ("TIMESTAMPTZ", "infinity"),
    ("TIMESTAMPTZ", "20000-07-01 00:00:00-04"),
    ("DATE", "infinity"),
    ("DATE", "0044-03-15 (BC)"),
    ("TIME", "24:00:00"),
]
"""(DuckDB type, the value's DuckDB text in New York) no Python value equals."""

WITHIN_PYTHON = [
    ("TIMESTAMP_NS", "2024-01-01 00:00:00.123456"),
    ("TIMESTAMP", "2024-01-01 00:00:00"),
    ("TIMESTAMPTZ", "2024-11-03 01:30:00-05"),
    ("TIMESTAMPTZ", "1850-01-01 12:00:00+00"),
    ("DATE", "2024-01-01"),
    ("TIME", "23:59:59.999999"),
    ("INTERVAL", "1 month 2 days 00:00:03.000004"),
    ("BIGINT", "7"),
    ("VARCHAR", "infinity"),
]


def _column(sql_type: str, *texts: str | None) -> pa.ChunkedArray:
    """The texts as one Arrow column of `sql_type`, read in New York."""
    with duckdb.connect(":memory:") as conn:
        conn.execute("SET TimeZone = 'America/New_York'")
        rows = ", ".join("(NULL)" if t is None else f"('{t}')" for t in texts)
        table = conn.execute(
            f"SELECT CAST(v AS {sql_type}) AS v FROM (VALUES {rows}) AS r(v)"
        ).fetch_arrow_table()
    return table.column("v")


@pytest.mark.parametrize(("sql_type", "text"), WITHIN_PYTHON)
def test_cell_value_is_the_equal_python_value(sql_type: str, text: str) -> None:
    cell = _column(sql_type, text)[0]
    value = cell_value(cell)
    assert not isinstance(value, pa.Scalar)
    assert pa.scalar(value, type=cell.type) == cell


@pytest.mark.parametrize(("sql_type", "text"), BEYOND_PYTHON)
def test_cell_value_keeps_the_scalar_python_cannot_equal(
    sql_type: str, text: str
) -> None:
    cell = _column(sql_type, text)[0]
    assert cell_value(cell) is cell


def test_cell_value_of_null_is_none() -> None:
    assert cell_value(_column("TIMESTAMP_NS", None)[0]) is None


@pytest.mark.parametrize(("sql_type", "text"), BEYOND_PYTHON + WITHIN_PYTHON)
def test_column_values_are_the_cells_values(sql_type: str, text: str) -> None:
    """Whether or not the column converts at once."""
    column = _column(sql_type, text, None, text)
    assert column_values(column) == [cell_value(cell) for cell in column]


@pytest.mark.parametrize(("sql_type", "text"), BEYOND_PYTHON)
def test_column_values_or_text_is_duckdb_s_text(sql_type: str, text: str) -> None:
    assert column_values_or_text(_column(sql_type, text, None)) == [text, None]


@pytest.mark.parametrize(
    ("sql_type", "text"),
    [
        ("TIMESTAMPTZ[]", "['2024-07-05 08:30:00-04', infinity]"),
        (
            "STRUCT(t TIMESTAMPTZ, n BIGINT)[]",
            "[{'t': '2024-07-05 08:30:00-04', 'n': 1}, {'t': infinity, 'n': 2}]",
        ),
    ],
)
def test_nested_instant_s_text_is_in_the_column_s_zone(
    sql_type: str, text: str
) -> None:
    assert column_values_or_text(_column(sql_type, text.replace("'", "''"))) == [text]


def test_only_the_cell_python_cannot_equal_is_text() -> None:
    column = _column(
        "TIMESTAMP_NS", "2024-01-01 00:00:00.5", "2024-01-01 00:00:00.000000001"
    )
    assert column_values_or_text(column) == [
        datetime.datetime(2024, 1, 1, 0, 0, 0, 500_000),
        "2024-01-01 00:00:00.000000001",
    ]


def test_texts_of_a_nested_column_keep_null_cells() -> None:
    """A NULL cell has no text; a NULL inside a cell is part of the cell's text."""
    column = pa.chunked_array(
        [pa.array([[1, None], None, []], type=pa.list_(pa.int64()))]
    )

    assert duckdb_texts(column) == ["[1, NULL]", None, "[]"]
