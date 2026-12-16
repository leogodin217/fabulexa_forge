"""CSV writer for the dimensional exporter.

Materializes a QuerySpec's ordered parts to a CSV file in a directory via the
Arrow path.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    import datetime as _datetime
    from collections.abc import Callable, Sequence
    from decimal import Decimal
    from typing import Any

    import pyarrow as pa

    from fabulexa_forge.reader.emit import Emit

from fabulexa_forge._arrow_cells import _duckdb_texts, column_values_or_text
from fabulexa_forge.errors import ExportRuntimeError
from fabulexa_forge.writers.relation import WrittenRelation

_ROWS_PER_CHUNK = 65_536
"""Rows converted to Python values at a time, bounding the converted lists'
memory (a DuckDB Arrow batch can hold about a million rows)."""


def write_csv(
    emit: "Emit",
    table_name: str,
    parts: tuple[str, ...],
    output_dir: Path,
) -> WrittenRelation:
    """Materialize a table's ordered parts and write them as one CSV file
    with a header row.

    Each part runs on its own (`emit.query_typed(part, ())`) and its typed
    Arrow rows are rendered to `output_dir / f"{table_name}.csv"` after the
    previous part's, so one part's result is held at a time. A zero-row
    result writes a **header-only file** (the first part's Arrow schema
    supplies the header), mirroring the DuckDB writer's empty-typed-table
    rule — the declared table is always present.

    Args:
        emit: The open (read-only) emit; queried via Emit.query_typed.
        table_name: Output filename stem (table_name.csv).
        parts: The table's ordered SELECTs (`QuerySpec.parts`).
        output_dir: Directory for the CSV.

    Returns:
        The written relation: row count summed over the parts (0 for a
        header-only file) and the first part's (column, type-text) pairs
        (`CarriedTable.types`).

    Raises:
        ExportRuntimeError: Query execution or file write fails.
    """
    (out_path,) = csv_output_paths(output_dir, (table_name,), None)

    row_count = 0
    columns: tuple[tuple[str, str], ...] = ()
    try:
        with out_path.open("w", encoding="utf-8") as out:
            for index, part in enumerate(parts):
                carried = emit.query_typed(part, ())
                buf = io.StringIO()
                writer = csv.writer(buf)
                if index == 0:
                    columns = carried.types
                    writer.writerow(carried.data.schema.names)
                for batch in carried.data.to_batches(max_chunksize=_ROWS_PER_CHUNK):
                    writer.writerows(
                        zip(*(_format_column(column) for column in batch.columns))
                    )
                out.write(buf.getvalue())
                row_count += cast(int, carried.data.num_rows)
    except Exception as exc:
        raise ExportRuntimeError(
            f"failed to write CSV for table '{table_name}' to {out_path}: {exc}"
        ) from exc

    return WrittenRelation(row_count=row_count, columns=columns)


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
    sign = "-" if offset.total_seconds() < 0 else "+"
    offset_minutes = int(abs(offset).total_seconds()) // 60
    offset_hours, offset_minutes = divmod(offset_minutes, 60)
    wall_clock = value.strftime("%Y-%m-%d %H:%M:%S.%f")
    return f"{wall_clock}{sign}{offset_hours:02d}:{offset_minutes:02d}"


def _format_interval(value: "pa.MonthDayNano") -> str:
    """Render an INTERVAL value in the pinned CSV text form.

    Assumes the mode-definitional shape of every INTERVAL this codebase
    renders (`build_elapsed_expr`'s `interval` branch): a pure microsecond
    duration with no month/day calendar components.

    Args:
        value: The materialized month/day/nanosecond interval.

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
    pinned per-type text forms (§ Serialization). A nested type (list,
    struct, map) is DuckDB's text of the whole cell in the session's zone,
    which casts back to the type: no pinned form applies inside it. Every
    other type is its `.as_py()` representation, the DuckDB text of a type
    Arrow cannot carry. A value no Python value equals (a `TIMESTAMP_NS` between two
    microseconds, `infinity`, the time 24:00:00) is its DuckDB text. The
    column's formatter is chosen once by its type, not per cell.

    Args:
        column: One column of an Arrow record batch.

    Returns:
        The column's values in row order (None for null).
    """
    import pyarrow as pa

    cells = pa.chunked_array([column])
    if pa.types.is_nested(column.type):
        return _duckdb_texts(cells)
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
    if pa.types.is_interval(arrow_type):
        return _format_interval
    if pa.types.is_decimal(arrow_type):
        return _format_decimal
    if pa.types.is_binary(arrow_type):
        return _format_blob
    return None
