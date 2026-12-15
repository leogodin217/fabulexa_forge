"""Working-table shape facts shared across the corrupter layers.

The series and pair identity keys, a table's RowRef category, the C6
round-trippable type gate, the physical-ordinal tag, and the contract-pinned
`history` column guard. The operations, the set-based mirrors
(`corrupters/mirrors.py`) and the impact oracles (`corrupters/impact/`) all
read these; the module imports nothing from `corrupters.operations`, so the
mirrors and oracles load without pulling in the operation handlers.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pyarrow as pa

from fabulexa_forge.corrupters.manifest import ROW_REF_KEYS
from fabulexa_forge.errors import CorruptError
from fabulexa_forge.reader.conformance import ROUND_TRIPPABLE_TYPES

if TYPE_CHECKING:
    from fabulexa_forge.corrupters.manifest import RowCategory
    from fabulexa_forge.reader.sidecar import TableSpec

SeriesKey = tuple[str, str, str]
"""A series' `(kind, property, record_id)` identity triple -- the key the
operations collect their touched series under and the mirrors' series key
tables are built from (`mirrors.series_table`)."""


PairKey = tuple[str, str]
"""A `(kind, property)` pair identity -- C11's converse grain, coarser than
`SeriesKey` (no `record_id`); `mirrors.pair_table` / `pair_key_set`
convert."""


def row_category_for_table(spec: "TableSpec") -> "RowCategory":
    """The RowRef category `spec`'s rows use.

    Args:
        spec: The table's current (evolving) TableSpec.

    Returns:
        "records" / "membership" for those categories; "history" for a
        `fixed`-category table (the base contract's sole fixed-category table).
    """
    if spec.category == "records":
        return "records"
    if spec.category == "membership":
        return "membership"
    return "history"


def is_round_trippable_type(type_string: str) -> bool:
    """Whether `type_string` names a C6 round-trippable column type.

    The one normalization every C6-mirroring gate shares — `.upper().strip()`
    against `ROUND_TRIPPABLE_TYPES`, exactly the real `_check_c6`'s own
    comparison. A `schema_drift` retype stores the author's raw type literal
    verbatim on the working spec, so incidental whitespace must not change
    the verdict.

    Args:
        type_string: A DuckDB type literal, as carried on a ColumnSpec or an
            author's `retype_to` value.

    Returns:
        True iff the normalized type is one C6 round-trips.
    """
    return type_string.upper().strip() in ROUND_TRIPPABLE_TYPES


def with_ordinal_column(table: pa.Table, name: str) -> pa.Table:
    """`table` with column `name` appended, holding each row's 0-based
    position -- the physical-index tag a statement carries through its
    filters and sorts. Built in Arrow, never as a Python list.

    Args:
        table: The Arrow table to tag.
        name: The appended column's name.

    Returns:
        `table` plus the BIGINT ordinal column.
    """
    return table.append_column(name, pa.array(range(table.num_rows), type=pa.int64()))


def cell_value(cell: pa.Scalar) -> object:
    """One Arrow cell as the Python value an operation compares and writes.

    Python's date and time types do not reach every DuckDB value (a
    `TIMESTAMP_NS` between two microseconds, `infinity`, the time 24:00:00).
    Such a cell stays the Arrow scalar, which equals its own value alone and
    is written back exactly.

    Args:
        cell: A cell of a working table, or of a statement's carried result.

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


def require_history_columns(table: pa.Table) -> None:
    """Raise unless `table` carries every contract-pinned `history` column.

    Args:
        table: A `history`-shaped Arrow table.

    Raises:
        CorruptError: `table` lacks one or more of the six contract-pinned
            history columns — an engine-invariant breach, not a config error.
    """
    present = set(table.schema.names)
    missing = [c for c in _HISTORY_CONTRACT_COLUMNS if c not in present]
    if missing:
        raise CorruptError(
            f"history table missing contract-pinned column(s): {', '.join(missing)}"
        )


_HISTORY_CONTRACT_COLUMNS: tuple[str, ...] = (
    *ROW_REF_KEYS["history"],
    "value",
)
"""The six contract-pinned `history` columns (base-format.md § history)."""
