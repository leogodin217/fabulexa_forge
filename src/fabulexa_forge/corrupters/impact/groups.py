"""Group subjects: a predicate over every row sharing a key (an origin group,
an owner's join order, a history series, a records identity, a table's index
sequence), evaluated on the post-operation state for the keys the acts
touched, in one statement per table.

See `docs/architecture/corrupters.md` § The impact
model.
"""

from __future__ import annotations

from contextlib import ExitStack
from typing import TYPE_CHECKING

import pyarrow as pa

from fabulexa_forge._sql import quote_identifier

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fabulexa_forge.corrupters.state import CorruptState

GROUP_ROWS = "g"
"""The relation a group's failing SQL reads: the rows of the touched groups."""


def dense_order_sql(group: "Sequence[str]", index_column: str, time_column: str) -> str:
    """The failing groups of a dense ordinal (C20's statement): within each
    `group`, `index_column` runs 0..n-1 with no gap or repeat and
    `time_column` does not decrease as it rises.

    Args:
        group: The group's key columns.
        index_column: The ordinal column.
        time_column: The time the ordinal follows.

    Returns:
        A SELECT over `GROUP_ROWS` returning each failing group's key.
    """
    keys = ", ".join(quote_identifier(column) for column in group)
    index, time = quote_identifier(index_column), quote_identifier(time_column)
    return (
        f"SELECT DISTINCT {keys} FROM ("
        f"  SELECT {keys}, {index} AS ordinal, {time} AS stamp, "
        f"    ROW_NUMBER() OVER w - 1 AS position, LAG({time}) OVER w AS previous "
        f"  FROM {GROUP_ROWS}"
        f"  WINDOW w AS (PARTITION BY {keys} ORDER BY {index}, {time})"
        f") WHERE ordinal IS DISTINCT FROM position OR stamp < previous"
    )


def failing_groups(
    state: "CorruptState",
    data: pa.Table,
    keys: "Sequence[str]",
    touches: "Sequence[tuple[int, tuple[object, ...]]]",
    failing_sql: str,
    params: "Sequence[object]",
    projection: str,
) -> list[tuple[object, ...]]:
    """What `failing_sql` returns over the touched groups of `data` on the
    post-operation state, in one statement; nothing, with no statement, when
    nothing is touched.

    Args:
        state: The working set, for its connection.
        data: The table's post-operation content.
        keys: The group key columns, as `projection` names them.
        touches: `(draft, group key)` for every group an act touches.
        failing_sql: A SELECT over `GROUP_ROWS` (the projected rows of the
            touched groups).
        params: The statement's parameters: `projection`'s, then
            `failing_sql`'s.
        projection: A SELECT over `{data}` giving the rows with `keys`.

    Returns:
        The statement's rows.
    """
    if not touches:
        return []
    touched = pa.Table.from_pylist(
        [dict(zip(keys, key)) for key in {key for _draft, key in touches}]
    )
    match = " AND ".join(
        f"t.{quote_identifier(key)} IS NOT DISTINCT FROM p.{quote_identifier(key)}"
        for key in keys
    )
    with ExitStack() as stack:
        relation = stack.enter_context(state.register_relation(data))
        touched_relation = stack.enter_context(state.register_relation(touched))
        sql = (
            f"WITH {GROUP_ROWS} AS (SELECT * FROM ({projection.format(data=relation)})"
            f" AS p WHERE EXISTS (SELECT 1 FROM {touched_relation} AS t"
            f" WHERE {match})) {failing_sql}"
        )
        rows: list[tuple[object, ...]] = state.connection.execute(
            sql, list(params)
        ).fetchall()
    return rows


def group_drafts(
    state: "CorruptState",
    data: pa.Table,
    keys: "Sequence[str]",
    touches: "Sequence[tuple[int, tuple[object, ...]]]",
    failing_sql: str,
    params: "Sequence[object]" = (),
    projection: str = "SELECT * FROM {data}",
) -> frozenset[int]:
    """The drafts touching a group of `data` that fails on the post-operation
    state (`failing_groups`); none when nothing is touched.

    Args:
        state: The working set, for its connection.
        data: The table's post-operation content.
        keys: The group key columns, as `projection` names them.
        touches: `(draft, group key)` for every group an act touches.
        failing_sql: A SELECT over `GROUP_ROWS` returning each failing
            group's key, in `keys` order.
        params: The statement's parameters: `projection`'s, then
            `failing_sql`'s.
        projection: A SELECT over `{data}` giving the rows with `keys`.

    Returns:
        Indices of the drafts touching a failing group.
    """
    failing = set(
        failing_groups(state, data, keys, touches, failing_sql, params, projection)
    )
    return frozenset(draft for draft, key in touches if key in failing)
