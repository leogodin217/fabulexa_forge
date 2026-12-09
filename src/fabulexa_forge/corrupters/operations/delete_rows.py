"""`delete_rows`: row removal from records / membership tables -- the wake.

Each removed row is reported as one draft of one `RowRemovedAct`; the engine
resolves its wake's impact. See `docs/architecture/corrupters.md` §
`delete_rows` for the population/unit and tombstone rules this handler
implements.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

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

if TYPE_CHECKING:
    import random
    from collections.abc import Sequence

    import pyarrow as pa

    from fabulexa_forge.config.models import CorruptOperation
    from fabulexa_forge.corrupters.operations._units import TablePopulation
    from fabulexa_forge.corrupters.state import CorruptState
    from fabulexa_forge.reader.sidecar import Sidecar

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


def _record_tombstones(
    state: "CorruptState",
    populations: "Sequence[TablePopulation]",
    selected: "Sequence[_SelectedRow]",
) -> None:
    """Write each removed `records__<K>` row's `record_id` into
    `state.deleted_record_ids[K]`. Membership removals record nothing.

    Args:
        state: The working set, mutated in place.
        populations: The operation's resolved-table populations, canonical
            table order.
        selected: The drawn rows, canonical pooled order.
    """
    for table_idx, _physical_row, row in selected:
        table_spec = populations[table_idx].working_table.spec
        if table_spec.category != "records":
            continue
        kind = table_spec.record_kind
        assert kind is not None
        record_id = row["record_id"]
        assert isinstance(record_id, str)
        state.deleted_record_ids.setdefault(kind, set()).add(record_id)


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
        _record_tombstones(state, populations, selected)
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
