"""CSV writer for the dimensional exporter.

Streams a QuerySpec's ordered parts to a CSV file in a directory, a DuckDB
record batch at a time (`Emit.query_typed_batches`), each batch written to the
file as it is rendered. A batch's columns of the common types render in Arrow
(`_rows_text`); every other column renders through the pinned per-type Python
forms (`_format_column`); the bytes are those `csv.writer` writes over
`_format_column` for every column.
"""

from __future__ import annotations

import csv
import datetime as _datetime
from pathlib import Path
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from decimal import Decimal
    from typing import Any

    import pyarrow as pa

    from fabulexa_forge.reader.emit import Emit

from fabulexa_forge._arrow_cells import column_values_or_text, duckdb_texts
from fabulexa_forge.errors import ExportRuntimeError
from fabulexa_forge.writers.relation import WrittenRelation

_ROWS_PER_CHUNK = 65_536
"""Rows fetched from DuckDB and rendered at a time, bounding what one batch
holds (its Arrow rows and their rendered text)."""

_CSV_QUOTED = '[,"\\r\\n]'
"""The characters for which `csv.writer` (QUOTE_MINIMAL, `,`, `"`, `\\r\\n`)
quotes a field, as a regular expression."""

_EPOCH = _datetime.date(1970, 1, 1)
_FIRST_ARROW_DAY = (_datetime.date(1000, 1, 1) - _EPOCH).days
_LAST_ARROW_DAY = (_datetime.date(9999, 12, 31) - _EPOCH).days
_US_PER_DAY = 86_400 * 1_000_000
"""Arrow renders a date or a local wall clock whose year has four digits
(1000 to 9999) as the Python forms do; any other renders the Python way."""


def write_csv(
    emit: "Emit",
    table_name: str,
    parts: tuple[str, ...],
    output_dir: Path,
) -> WrittenRelation:
    """Stream a table's ordered parts to one CSV file with a header row.

    Each part runs on its own (`emit.query_typed_batches(part, (),
    _ROWS_PER_CHUNK)`, on the emit's connection, so a part reading staged
    relations reads them as `query_typed` does) and its typed Arrow batches are
    rendered to `output_dir / f"{table_name}.csv"` after the previous part's,
    each batch written as it is fetched: one batch of one part is held at a
    time. A zero-row result writes a **header-only file** (the first part's
    Arrow schema supplies the header), mirroring the DuckDB writer's
    empty-typed-table rule — the declared table is always present.

    Args:
        emit: The open (read-only) emit; queried via Emit.query_typed_batches.
        table_name: Output filename stem (table_name.csv).
        parts: The table's ordered SELECTs (`QuerySpec.parts`).
        output_dir: Directory for the CSV.

    Returns:
        The written relation: row count summed over the parts (0 for a
        header-only file) and the first part's (column, type-text) pairs
        (`CarriedBatches.types`).

    Raises:
        ExportRuntimeError: Query execution or file write fails.
    """
    (out_path,) = csv_output_paths(output_dir, (table_name,), None)

    row_count = 0
    columns: tuple[tuple[str, str], ...] = ()
    try:
        with out_path.open("w", encoding="utf-8") as out:
            for index, part in enumerate(parts):
                with emit.query_typed_batches(part, (), _ROWS_PER_CHUNK) as carried:
                    if index == 0:
                        columns = carried.types
                        csv.writer(out).writerow(carried.schema.names)
                    for batch in carried.batches:
                        if batch.num_rows:
                            out.write(_rows_text(batch))
                            row_count += batch.num_rows
    except Exception as exc:
        raise ExportRuntimeError(
            f"failed to write CSV for table '{table_name}' to {out_path}: {exc}"
        ) from exc

    return WrittenRelation(row_count=row_count, columns=columns)


def _rows_text(batch: "pa.RecordBatch") -> str:
    """A non-empty batch's rows as `csv.writer` writes them over
    `_format_column` (QUOTE_MINIMAL, `,` between fields, `\\r\\n` after each
    row), rendered in Arrow.

    A field holding `,`, `"`, `\\r` or `\\n` is quoted, its `"` doubled; a
    NULL is the empty field; a row of one empty field is `""`.

    Args:
        batch: A record batch of at least one row and one column.

    Returns:
        The rows' CSV text.
    """
    import pyarrow as pa

    pc = _compute()

    fields = [_quoted(_column_texts(column)) for column in batch.columns]
    if len(fields) == 1:
        (only,) = fields
        lines = pc.if_else(pc.equal(only, ""), '""', only)
    else:
        lines = pc.binary_join_element_wise(*fields, ",")
    rows = pa.ListArray.from_arrays(pa.array([0, len(lines)], pa.int32()), lines)
    return cast(str, pc.binary_join(rows, "\r\n")[0].as_py()) + "\r\n"


def _quoted(texts: "pa.Array") -> "pa.Array":
    """Each text as its CSV field (`_rows_text`'s quoting); a NULL is empty."""
    pc = _compute()

    escaped = pc.replace_substring(texts, '"', '""')
    quoted = pc.binary_join_element_wise('"', escaped, '"', "")
    needs = pc.match_substring_regex(texts, _CSV_QUOTED)
    return pc.fill_null(pc.if_else(needs, quoted, texts), "")


def _column_texts(column: "pa.Array") -> "pa.Array":
    """One column's texts as `csv.writer` renders `_format_column`'s values,
    NULL for NULL.

    String, integer and boolean columns, a date column and a TIMESTAMPTZ (µs)
    column in a fixed-offset zone render in Arrow when every date or local wall
    clock in the column has a four-digit year (`_in_arrow_years`); any other
    column is `_format_column`'s values as text (`_python_texts`).

    Args:
        column: One column of an Arrow record batch.

    Returns:
        A string array, one text per row.
    """
    import pyarrow as pa

    pc = _compute()

    arrow_type = column.type
    if pa.types.is_string(arrow_type) or pa.types.is_large_string(arrow_type):
        return column.cast(pa.string())
    if pa.types.is_integer(arrow_type):
        return column.cast(pa.string())
    if pa.types.is_boolean(arrow_type):
        return pc.if_else(column, "True", "False")
    if pa.types.is_date32(arrow_type) and _in_arrow_years(
        column.cast(pa.int32()), 0, 1
    ):
        return column.cast(pa.string())
    if (
        pa.types.is_timestamp(arrow_type)
        and arrow_type.tz is not None
        and arrow_type.unit == "us"
    ):
        zone = pa.scalar(0, type=arrow_type).as_py().tzinfo
        offset = zone.utcoffset(None)
        if offset is not None:
            offset_us = offset // _datetime.timedelta(microseconds=1)
            instants = column.cast(pa.int64())
            if _in_arrow_years(instants, offset_us, _US_PER_DAY):
                wall = pc.add(instants, offset_us).cast(pa.timestamp("us"))
                return pc.binary_join_element_wise(
                    pc.strftime(wall, format="%Y-%m-%d %H:%M:%S"),
                    _offset_text(offset),
                    "",
                )
    return _python_texts(column)


def _compute() -> "Any":
    """`pyarrow.compute`, typed `Any`: its kernels are generated at import, so
    mypy sees none of them."""
    import pyarrow.compute

    return pyarrow.compute


def _in_arrow_years(values: "pa.Array", shift: int, per_day: int) -> bool:
    """Whether every non-NULL `values + shift`, counted in `per_day` units a
    day from the epoch, falls on a day with a four-digit year.

    Args:
        values: Days (`per_day` 1) or microseconds (`per_day` `_US_PER_DAY`)
            from the epoch, as an integer array.
        shift: Added to each value first (a zone's offset in microseconds).
        per_day: Units per day.

    Returns:
        True when all are in range (or every value is NULL).
    """
    pc = _compute()

    bounds = pc.min_max(values).as_py()
    if bounds["min"] is None:
        return True
    first = _FIRST_ARROW_DAY * per_day
    last = (_LAST_ARROW_DAY + 1) * per_day - 1
    return bool(first <= bounds["min"] + shift and bounds["max"] + shift <= last)


def _python_texts(column: "pa.Array") -> "pa.Array":
    """`_format_column`'s values as the texts `csv.writer` writes for them
    (`str` of each, a float's being its `repr`), NULL for None."""
    import pyarrow as pa

    return pa.array(
        [
            value if value is None or isinstance(value, str) else str(value)
            for value in _format_column(column)
        ],
        type=pa.string(),
    )


def csv_output_paths(
    out: Path,
    table_names: "Sequence[str]",
    window_label: str | None,
) -> tuple[Path, ...]:
    """Every data file a CSV write of `table_names` lands.

    Args:
        out: The output directory.
        table_names: The output tables, in plan order.
        window_label: The `--next` window's label, or None for a full export
            or an explicit range (whose drop is `out` itself).

    Returns:
        `<out>/<table>.csv` per table, or `<out>/<window_label>/<table>.csv`
        under `--next`, in `table_names` order.
    """
    base = out if window_label is None else out / window_label
    return tuple(base / f"{name}.csv" for name in table_names)


def _format_date(value: "_datetime.date") -> str:
    """Render a DATE value in the pinned CSV text form.

    Args:
        value: The materialized date.

    Returns:
        `YYYY-MM-DD`.
    """
    return value.isoformat()


def _format_time(value: "_datetime.time") -> str:
    """Render a TIME value in the pinned CSV text form.

    Args:
        value: The materialized time-of-day.

    Returns:
        `HH:MM:SS.ffffff` — fixed six-digit microsecond field.
    """
    return value.strftime("%H:%M:%S.%f")


def _format_timestamptz(value: "_datetime.datetime") -> str:
    """Render a TIMESTAMPTZ value in the pinned CSV text form.

    The value already carries the pinned session zone as its `tzinfo` (the
    session-zone pin, § Serialization) — `value`'s wall-clock fields are
    already local to the anchor zone; only the offset needs formatting.

    Args:
        value: The materialized zone-aware instant.

    Returns:
        `YYYY-MM-DD HH:MM:SS.ffffff±HH:MM` — local wall clock in the
        value-attached zone, that instant's UTC offset, fixed six-digit
        microsecond field.
    """
    offset = value.utcoffset()
    assert offset is not None, "a TIMESTAMPTZ value always carries an offset"
    return value.strftime("%Y-%m-%d %H:%M:%S.%f") + _offset_text(offset)


def _offset_text(offset: "_datetime.timedelta") -> str:
    """A UTC offset in the pinned TIMESTAMPTZ text form.

    Args:
        offset: The instant's UTC offset.

    Returns:
        `±HH:MM`, the offset's whole minutes.
    """
    sign = "-" if offset.total_seconds() < 0 else "+"
    offset_minutes = int(abs(offset).total_seconds()) // 60
    offset_hours, offset_minutes = divmod(offset_minutes, 60)
    return f"{sign}{offset_hours:02d}:{offset_minutes:02d}"


def _format_interval(value: "pa.MonthDayNano") -> str:
    """Render an INTERVAL value without months or days in the pinned CSV text
    form.

    Args:
        value: The materialized interval; its months and days are 0.

    Returns:
        The signed microsecond delta as `[-]H:MM:SS.ffffff` — unbounded
        hours, fixed six-digit microsecond field, no calendar components.
    """
    sign = "-" if value.nanoseconds < 0 else ""
    total_us = abs(value.nanoseconds) // 1000
    total_seconds, microseconds = divmod(total_us, 1_000_000)
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{sign}{hours}:{minutes:02d}:{seconds:02d}.{microseconds:06d}"


def _interval_texts(cells: "pa.ChunkedArray") -> list[str | None]:
    """An INTERVAL column's CSV texts: `_format_interval`'s form, or DuckDB's
    text (`109 days 09:52:07.299783`) of a value with months or days, which
    have no fixed number of hours.

    Args:
        cells: The column.

    Returns:
        The texts in row order; None for NULL.
    """
    values = cells.to_pylist()
    if not any(value is not None and (value.months or value.days) for value in values):
        return [None if value is None else _format_interval(value) for value in values]
    return [
        text if value is None or value.months or value.days else _format_interval(value)
        for value, text in zip(values, duckdb_texts(cells), strict=True)
    ]


def _format_decimal(value: "Decimal") -> str:
    """Render a DECIMAL(p, s) value in the pinned CSV text form.

    Args:
        value: The materialized decimal, already scaled to the column's
            declared `s` by Arrow (§ decimal election).

    Returns:
        Plain fixed-point decimal text — never exponent notation.
    """
    return format(value, "f")


def _format_blob(value: bytes) -> str:
    """Render a BLOB value in the pinned CSV text form.

    Args:
        value: The materialized bytes.

    Returns:
        Lowercase hex, two digits per byte — the form `compare` reads.
    """
    return value.hex()


def _format_column(column: "pa.Array") -> "Sequence[object]":
    """Convert one Arrow column to the Python values CSV writing renders.

    DATE / TIME / TIMESTAMPTZ / INTERVAL / DECIMAL / BLOB format by the
    pinned per-type text forms (§ Serialization), an INTERVAL with months or
    days as DuckDB's text of it (`_interval_texts`). A nested type (list,
    struct, map) is DuckDB's text of the whole cell in the session's zone,
    which casts back to the type: no pinned form applies inside it. Every
    other type is its `.as_py()` representation, the DuckDB text of a type
    Arrow cannot carry. A value no Python value equals (a `TIMESTAMP_NS`
    between two microseconds, `infinity`, the time 24:00:00) is its DuckDB
    text. The column's formatter is chosen once by its type, not per cell.

    Args:
        column: One column of an Arrow record batch.

    Returns:
        The column's values in row order (None for null).
    """
    import pyarrow as pa

    cells = pa.chunked_array([column])
    if pa.types.is_nested(column.type):
        return duckdb_texts(cells)
    if pa.types.is_interval(column.type):
        return _interval_texts(cells)
    values = column_values_or_text(cells)
    formatter = _formatter(column.type)
    if formatter is None:
        return values
    return [
        value if value is None or isinstance(value, str) else formatter(value)
        for value in values
    ]


def _formatter(arrow_type: "pa.DataType") -> "Callable[[Any], str] | None":
    """The pinned text form for `arrow_type`, or None for `.as_py()` as is.

    Args:
        arrow_type: The column's Arrow type.

    Returns:
        The per-type formatter, or None.
    """
    import pyarrow as pa

    if pa.types.is_date(arrow_type):
        return _format_date
    if pa.types.is_time(arrow_type):
        return _format_time
    if pa.types.is_timestamp(arrow_type) and arrow_type.tz is not None:
        return _format_timestamptz
    if pa.types.is_decimal(arrow_type):
        return _format_decimal
    if pa.types.is_binary(arrow_type):
        return _format_blob
    return None
