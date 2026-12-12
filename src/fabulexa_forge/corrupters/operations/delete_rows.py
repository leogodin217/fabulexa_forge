"""`delete_rows`: row removal from records / membership tables -- the wake.

Each removed row is reported as one draft of one `RowRemovedAct`; the engine
resolves its wake's impact. See `docs/architecture/corrupters.md` §
`delete_rows` for the population/unit and tombstone rules this handler
implements; each removed records row's keys are kept in
`CorruptState.deleted_records` for the run's orphan keys, and its draft names
the (kind, record_id) it may orphan.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pyarrow as pa

from fabulexa_forge._sql import is_integer_type
from fabulexa_forge.config.models import DeleteRows
from fabulexa_forge.corrupters._shapes import row_category_for_table
from fabulexa_forge.corrupters.impact.drafts import (
    AppliedOperation,
    DefectDraft,
    RowRemovedAct,
)
from fabulexa_forge.corrupters.operations._units import (
    PooledRows,
    draw_pooled_rows,
    resolve_pooled_populations,
    row_dict,
    row_locator,
    without_physical_rows,
)
from fabulexa_forge.corrupters.selection import resolve_target_tables
from fabulexa_forge.corrupters.state import WorkingTable
from fabulexa_forge.reader.records_columns import (
    cast_to_declared_type,
    presentation_id_type,
)
from fabulexa_forge.reader.sidecar import OrphanKey

if TYPE_CHECKING:
    import random
    from collections.abc import Mapping, Sequence

    from fabulexa_forge.config.models import CorruptOperation
    from fabulexa_forge.corrupters.operations._units import TablePopulation
    from fabulexa_forge.corrupters.state import CorruptState
    from fabulexa_forge.reader.sidecar import Sidecar, TableSpec

_SelectedRow = tuple[int, int, dict[str, object]]
"""One drawn row: `(table_index, physical_row, row)`, in canonical pooled order."""


def _select_rows(
    populations: "Sequence[TablePopulation]",
    drawn: "Sequence[tuple[int, int]]",
) -> list[_SelectedRow]:
    """The drawn rows, resolved to their table index, physical index, and
    pre-removal content, in canonical pooled order.

    Args:
        populations: The operation's resolved-table populations, canonical
            table order.
        drawn: The drawn `(table_index, row_pos)` row units, ascending unit
            order.

    Returns:
        One entry per drawn unit, canonical-order (ascending unit index).
    """
    selected: list[_SelectedRow] = []
    for table_idx, row_pos in drawn:
        population = populations[table_idx]
        physical_row = population.physical_row(row_pos)
        row = row_dict(population.content, row_pos)
        selected.append((table_idx, physical_row, row))
    return selected


def _least_keys(
    state: "CorruptState",
    kind: str,
    removed: "pa.Table",
    prior: "Mapping[str, OrphanKey]",
    presentation: str | None,
) -> list[OrphanKey]:
    """Per removed `record_id`, the least keys over this operation's removed
    copies and the keys earlier operations recorded for it: the least
    `record_index`, and the least non-NULL `presentation_id` in the column's
    type order, rendered per OrphanKey (an int under an integer type, DuckDB's
    `CAST(... AS VARCHAR)` text otherwise).

    Args:
        state: The working set (its connection runs the statement).
        kind: The records kind.
        removed: The removed rows, operation-start content.
        prior: `state.deleted_records[kind]` before this operation.
        presentation: The kind's `presentation_id` type, or None.

    Returns:
        One OrphanKey per distinct removed `record_id`.
    """
    removed_ids = set(removed.column("record_id").to_pylist())
    earlier = [key for record_id, key in prior.items() if record_id in removed_ids]
    earlier_rows = pa.table(
        {
            "record_id": pa.array([key.record_id for key in earlier], pa.string()),
            "record_index": pa.array([key.record_index for key in earlier], pa.int64()),
            "presentation_id": pa.array(
                [
                    None if key.presentation_id is None else str(key.presentation_id)
                    for key in earlier
                ],
                pa.string(),
            ),
        }
    )
    if presentation is None:
        removed_key = earlier_key = "NULL"
    else:
        removed_key = '"presentation_id"'
        earlier_key = cast_to_declared_type(
            '"presentation_id"', presentation, try_cast=False
        )
    least_key = (
        "MIN(p)"
        if presentation is not None and is_integer_type(presentation)
        else "CAST(MIN(p) AS VARCHAR)"
    )
    with (
        state.register_relation(removed) as removed_relation,
        state.register_relation(earlier_rows) as earlier_relation,
    ):
        rows = state.connection.execute(
            f'SELECT "record_id", MIN("record_index"), {least_key} FROM ('
            f'SELECT "record_id", "record_index", {removed_key} AS p'
            f" FROM {removed_relation}"
            f' UNION ALL SELECT "record_id", "record_index", {earlier_key} AS p'
            f" FROM {earlier_relation}"
            ') GROUP BY "record_id"'
        ).fetchall()
    return [OrphanKey(kind, row[0], row[1], row[2]) for row in rows]


def _record_deleted_keys(
    state: "CorruptState",
    populations: "Sequence[TablePopulation]",
    selected: "Sequence[_SelectedRow]",
) -> None:
    """Merge each removed `records__<K>` row's keys into
    `state.deleted_records[K]` (`_least_keys`). Membership removals record
    nothing. Runs before the rows leave their working tables.

    Args:
        state: The working set, mutated in place.
        populations: The operation's resolved-table populations, canonical
            table order.
        selected: The drawn rows, canonical pooled order.
    """
    physical_rows_by_table: dict[int, list[int]] = {}
    for table_idx, physical_row, _row in selected:
        if populations[table_idx].working_table.spec.category == "records":
            physical_rows_by_table.setdefault(table_idx, []).append(physical_row)
    for table_idx, physical_rows in physical_rows_by_table.items():
        working_table = populations[table_idx].working_table
        kind = working_table.spec.record_kind
        assert kind is not None
        deleted = state.deleted_records.setdefault(kind, {})
        for key in _least_keys(
            state,
            kind,
            working_table.data.take(physical_rows),
            deleted,
            presentation_id_type(working_table.spec),
        ):
            deleted[key.record_id] = key


def _orphaned_pair(
    spec: "TableSpec", row: "Mapping[str, object]"
) -> tuple[str, str] | None:
    """The `(kind, record_id)` a removed row may orphan: a records row's kind
    and id; None for a membership row (it orphans nothing).

    Args:
        spec: The removed row's table spec.
        row: The removed row's content.

    Returns:
        The pair, or None.
    """
    if spec.category != "records":
        return None
    assert spec.record_kind is not None
    record_id = row["record_id"]
    assert isinstance(record_id, str)
    return (spec.record_kind, record_id)


def _remove_selected_rows(
    state: "CorruptState",
    populations: "Sequence[TablePopulation]",
    selected: "Sequence[_SelectedRow]",
) -> dict[str, "pa.Table"]:
    """Remove every drawn row from its working table, as one simultaneous set
    per table.

    Args:
        state: The working set, mutated in place.
        populations: The operation's resolved-table populations, canonical
            table order.
        selected: The drawn rows, canonical pooled order.

    Returns:
        `{table name: operation-start Arrow table}` for each table a row
        left.
    """
    drop_positions_by_table: dict[int, set[int]] = {}
    for table_idx, physical_row, _row in selected:
        drop_positions_by_table.setdefault(table_idx, set()).add(physical_row)
    before: dict[str, pa.Table] = {}
    for table_idx, positions in drop_positions_by_table.items():
        table_name = populations[table_idx].table_name
        working_table = populations[table_idx].working_table
        new_data = without_physical_rows(working_table.data, positions)
        state.tables[table_name] = WorkingTable(spec=working_table.spec, data=new_data)
        before[table_name] = working_table.data
    return before


class DeleteRowsCorrupter:
    """Corrupter for `kind: delete_rows` -- removes sampled rows from records
    / membership tables, reporting each removal as a draft."""

    def apply(
        self,
        state: "CorruptState",
        operation: "CorruptOperation",
        rule: str,
        rng: "random.Random",
        fork_path: str,
        sidecar: "Sidecar",
    ) -> AppliedOperation:
        assert isinstance(operation, DeleteRows)
        table_names = resolve_target_tables(operation.target, sidecar)
        populations = resolve_pooled_populations(
            state, table_names, fork_path, operation.target.where
        )
        pool = PooledRows(tuple(populations), tuple(True for _ in populations))
        drawn = draw_pooled_rows(
            state, pool, operation.placement, operation.amount, rng
        )
        units_selected = len(drawn)
        if not drawn:
            return AppliedOperation(
                kind="delete_rows",
                tables=tuple(table_names),
                units_selected=0,
                units_affected=0,
                drafts=(),
                before={},
            )

        selected = _select_rows(populations, drawn)
        _record_deleted_keys(state, populations, selected)
        before = _remove_selected_rows(state, populations, selected)
        drafts: list[DefectDraft] = []
        for table_idx, _physical_row, row in selected:
            population = populations[table_idx]
            table_spec = population.working_table.spec
            drafts.append(
                DefectDraft(
                    defect_class="deleted_row",
                    rule=rule,
                    location=row_locator(
                        population.table_name,
                        row_category_for_table(table_spec),
                        table_spec,
                        row,
                    ),
                    acts=(RowRemovedAct(table=population.table_name, row=row),),
                    orphaned=_orphaned_pair(table_spec, row),
                )
            )

        return AppliedOperation(
            kind="delete_rows",
            tables=tuple(table_names),
            units_selected=units_selected,
            units_affected=len(drafts),
            drafts=tuple(drafts),
            before=before,
        )
