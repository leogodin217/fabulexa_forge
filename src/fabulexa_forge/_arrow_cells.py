"""Arrow cells as Python values, none of them changed on the way.

Python's date and time types do not reach every value DuckDB stores: a
`TIMESTAMP_NS` between two microseconds, `infinity`, a year outside 1 to 9999,
the time 24:00:00. The readers of carried Arrow columns (the corrupter, the CSV
writer, `compare`) convert through here, so such a value is neither refused nor
read as another one.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pyarrow as pa

if TYPE_CHECKING:
    from collections.abc import Iterator

from fabulexa_forge._sql import sql_literal


def held_types(arrow_type: pa.DataType) -> Iterator[pa.DataType]:
    """An Arrow type and every type nested in it, outermost first."""
    yield arrow_type
    for position in range(arrow_type.num_fields):
        yield from held_types(arrow_type.field(position).type)


def cell_value(cell: pa.Scalar) -> object:
    """One Arrow cell as the Python value equal to it.

    A cell Python has no equal value for stays the Arrow scalar, which equals
    its own value alone and is written back exactly.

    Args:
        cell: A cell of an Arrow column.

    Returns:
        The Python value, None for NULL; `cell` itself when no Python value
        is equal to it.
    """
    try:
        value: object = cell.as_py()
    except (ValueError, OverflowError):
        return cell
    if (
        value is not None
        and pa.types.is_temporal(cell.type)
        and pa.scalar(value, type=cell.type) != cell
    ):
        return cell
    return value


def column_values(column: pa.ChunkedArray) -> list[object]:
    """Each cell of a column as `cell_value` returns it, in row order.

    Args:
        column: The column.

    Returns:
        The values.
    """
    values = _converted_at_once(column)
    return [cell_value(cell) for cell in column] if values is None else values


def column_values_or_text(column: pa.ChunkedArray) -> list[object]:
    """Each cell of a column as the Python value equal to it, or as DuckDB's
    text of it when there is none, in row order.

    Args:
        column: The column.

    Returns:
        The values; None for NULL.
    """
    values = _converted_at_once(column)
    if values is not None:
        return values
    values = [cell_value(cell) for cell in column]
    kept = [row for row, value in enumerate(values) if isinstance(value, pa.Scalar)]
    for row, text in zip(kept, duckdb_texts(column.take(pa.array(kept))), strict=True):
        values[row] = text
    return values


def _converted_at_once(column: pa.ChunkedArray) -> list[object] | None:
    """The column's Python values, or None when some cell has no equal one."""
    try:
        values = cast("list[object]", column.to_pylist())
    except (ValueError, OverflowError):
        return None
    # An Arrow interval's Python value holds each of its fields as it is.
    if pa.types.is_temporal(column.type) and not pa.types.is_interval(column.type):
        returned = pa.chunked_array([pa.array(values, type=column.type)])
        if not returned.equals(column):
            return None
    return values


def duckdb_texts(column: pa.ChunkedArray) -> list[str | None]:
    """DuckDB's text of each cell, in row order; an instant's, nested or not, in the
    column's own zone, the one zone of the session it was read in.

    Args:
        column: The column.

    Returns:
        The texts; None for NULL.
    """
    import duckdb

    zones = [
        held.tz
        for held in held_types(column.type)
        if pa.types.is_timestamp(held) and held.tz is not None
    ]
    with duckdb.connect(":memory:") as conn:
        if zones:
            conn.execute(f"SET TimeZone = {sql_literal(zones[0])}")
        conn.register("cells", pa.table({"cell": column}))
        rows = conn.execute("SELECT CAST(cell AS VARCHAR) FROM cells").fetchall()
    return [cast("str | None", text) for (text,) in rows]
