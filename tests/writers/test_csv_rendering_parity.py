"""Parity of the CSV writer's Arrow rendering (`writers/csv.py` `_rows_text`).

Verifies, per rendered type (string, integer, boolean, date, TIMESTAMPTZ at
µs) and for the types left to the Python path (floats, decimals, naive
timestamps, a TIMESTAMPTZ in a zone with transitions, dates and wall clocks
outside four-digit years, blobs, intervals): the rendered rows are byte-equal
to `_reference` over `_format_column` — NULL, the empty text, quoting of `,`
`"` `\\r` `\\n`, a lone field, DST offsets, pre-1970 instants, a mixed batch and batches read from
DuckDB in several session zones.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import duckdb
import pyarrow as pa
import pytest

from fabulexa_forge.writers.csv import _format_column, _rows_text

_TRICKY_TEXTS = (
    "plain",
    None,
    "",
    "a,b",
    'say "hi"',
    "cr\rhere",
    "lf\nhere",
    "crlf\r\nhere",
    " leading space",
    "tab\there",
    "\u2028line separator",
    '"',
    ",",
)
"""Every text that is quoted, and some that look as if they might be."""

_ZONES = (
    "UTC",
    "Etc/GMT+3",
    "Asia/Kolkata",
    "Europe/Amsterdam",
    "America/New_York",
    "Australia/Lord_Howe",
)
"""Fixed-offset zones (rendered in Arrow) and zones with transitions, DST and
half-hour shifts included (rendered the Python way)."""

_INSTANTS_US = (
    0,
    None,
    -1,
    -2_208_988_800_000_000,
    -1_000_000_000_123_456,
    1_678_597_200_000_000,
    1_699_160_400_000_001,
    1_711_846_799_999_999,
    1_711_846_800_000_000,
    4_102_444_800_000_000,
)
"""The epoch, NULL, pre-1970 (1900 and 1938), both 2023 US DST edges and both
sides of the 2024 EU spring-forward, and 2100."""


def _reference_field(value: object) -> str:
    """One field: None is nothing, the empty text is `""`, a text holding `,`,
    `"`, `\\r` or `\\n` is quoted with its `"` doubled, any other is bare."""
    if value is None:
        return ""
    text = str(value)
    if text == "" or any(char in text for char in ',"\r\n'):
        return '"' + text.replace('"', '""') + '"'
    return text


def _reference(batch: pa.RecordBatch) -> str:
    """`_format_column`'s values as CSV rows, each ended by `\\r\\n`.

    Not `csv.writer`: it writes None and the empty text alike, and `""` for a
    row of one None.
    """
    rows = zip(*(_format_column(c) for c in batch.columns), strict=True)
    return "".join(",".join(map(_reference_field, row)) + "\r\n" for row in rows)


def _batch(*columns: pa.Array) -> pa.RecordBatch:
    """The columns as one record batch, named c0, c1, …."""
    return pa.RecordBatch.from_arrays(
        list(columns), names=[f"c{i}" for i in range(len(columns))]
    )


def _assert_parity(batch: pa.RecordBatch) -> None:
    """The Arrow rendering of `batch` equals the reference, byte for byte."""
    assert _rows_text(batch) == _reference(batch)


@pytest.mark.parametrize(
    "column",
    [
        pa.array(_TRICKY_TEXTS, pa.string()),
        pa.array(_TRICKY_TEXTS, pa.large_string()),
        pa.array([0, None, -7, 2**63 - 1, -(2**63)], pa.int64()),
        pa.array([0, None, 255], pa.uint8()),
        pa.array([2**64 - 1, None], pa.uint64()),
        pa.array([True, None, False]),
        pa.array([dt.date(1969, 12, 31), None, dt.date(2024, 2, 29)]),
        pa.array([dt.date(1000, 1, 1), dt.date(9999, 12, 31)]),
    ],
    ids=[
        "string",
        "large_string",
        "int64",
        "uint8",
        "uint64",
        "bool",
        "date",
        "date-ends",
    ],
)
def test_each_arrow_type_alone_and_beside_another(column: pa.Array) -> None:
    """A rendered type alone in its row (a lone NULL is an empty line) and
    beside a second column."""
    _assert_parity(_batch(column))
    _assert_parity(_batch(column, pa.array(range(len(column)))))


@pytest.mark.parametrize("zone", _ZONES)
def test_timestamptz_in_each_zone(zone: str) -> None:
    """A µs TIMESTAMPTZ: DST offsets, pre-1970 instants and NULL."""
    column = pa.array(_INSTANTS_US, pa.timestamp("us", zone))
    _assert_parity(_batch(column))
    _assert_parity(_batch(column, pa.array(_TRICKY_TEXTS[: len(column)])))


@pytest.mark.parametrize(
    "column",
    [
        pa.array([0.1, None, 1e300, -0.0, float("inf"), float("nan"), 2.0]),
        pa.array([Decimal("1.50"), None, Decimal("-0.01")], pa.decimal128(5, 2)),
        pa.array([dt.datetime(2024, 1, 1), None, dt.datetime(1960, 5, 6, 7, 8, 9, 10)]),
        pa.array([dt.date(5, 1, 1), dt.date(2024, 1, 1)]),
        pa.array([-62_000_000_000_000_000, 0], pa.timestamp("us", "UTC")),
        pa.array([0, None], pa.timestamp("ms", "UTC")),
        pa.array([[1, 2], None]),
        pa.array(["", None, "a,b"]).dictionary_encode(),
        pa.array([b"", None, b"\xab\x00"]),
        pa.array(
            [(0, 0, 3_600_000_000_000), None, (1, -2, -1000)],
            pa.month_day_nano_interval(),
        ),
    ],
    ids=[
        "float",
        "decimal",
        "timestamp",
        "date-year-5",
        "tz-year-5",
        "tz-ms",
        "list",
        "enum",
        "blob",
        "interval",
    ],
)
def test_python_path_columns_match(column: pa.Array) -> None:
    """A column left to the Python path, alone and beside an Arrow-rendered
    column."""
    _assert_parity(_batch(column))
    _assert_parity(_batch(pa.array(["x,y"] * len(column)), column))


def test_all_null_columns_and_empty_rows() -> None:
    """Rows of NULLs only: an empty line for one column, `,` for two."""
    nulls = pa.array([None, None], pa.string())
    _assert_parity(_batch(nulls))
    _assert_parity(_batch(nulls, pa.array([None, None], pa.int64())))
    _assert_parity(_batch(pa.array([None, None], pa.timestamp("us", "UTC"))))


@pytest.mark.parametrize("zone", ["UTC", "America/New_York", "Etc/GMT-14"])
def test_batches_read_from_duckdb(zone: str) -> None:
    """Every column of a DuckDB result, read as the writer reads it, renders
    as the reference over `_format_column` renders it."""
    with duckdb.connect(":memory:") as conn:
        conn.execute(f"SET TimeZone = '{zone}'")
        reader = conn.execute(
            "SELECT i AS id,"
            " CASE WHEN i % 5 = 0 THEN NULL ELSE 'v,' || i || '\"' END AS label,"
            " i % 2 = 0 AS even,"
            " DATE '1969-01-01' + CAST(i AS INTEGER) AS day,"
            " TIMESTAMPTZ '1969-03-10 01:30:00+00' + i * INTERVAL '37 hours' AS at,"
            " i / 3 AS ratio,"
            " CAST(i AS DECIMAL(9, 2)) AS cost"
            " FROM range(5000) AS r(i) ORDER BY i"
        ).fetch_record_batch(1024)
        for batch in reader:
            _assert_parity(batch)


@pytest.mark.parametrize(
    "column",
    [
        pa.array(_TRICKY_TEXTS),
        pa.array([1, None], pa.int32()),
        pa.array([True, None]),
        pa.array([dt.date(2024, 1, 1), None]),
        pa.array(_INSTANTS_US, pa.timestamp("us", "UTC")),
        pa.array(_INSTANTS_US, pa.timestamp("us", "Etc/GMT+3")),
    ],
    ids=["string", "int32", "bool", "date", "tz-utc", "tz-fixed"],
)
def test_common_types_render_without_the_python_path(
    column: pa.Array, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The common types never reach `_format_column`: they render in Arrow."""
    expected = _reference(_batch(column))

    def _refuse(column: pa.Array) -> object:
        raise AssertionError(f"Python path taken for {column.type}")

    monkeypatch.setattr("fabulexa_forge.writers.csv._format_column", _refuse)
    assert _rows_text(_batch(column)) == expected
