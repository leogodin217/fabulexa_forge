"""`drop_events`: history event row removal — lost CDC messages.

See `docs/architecture/corrupters.md` § What freeze_series, drop_events, and
shift_sim_time do for the source-coordinate locator stance this handler
implements. Each removed row is one defect whose draft carries its
`RowRemovedAct`; the engine resolves its impact.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fabulexa_forge.config.models import DropEvents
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

    from fabulexa_forge.config.models import CorruptOperation
    from fabulexa_forge.corrupters.state import CorruptState
    from fabulexa_forge.reader.sidecar import Sidecar


class DropEventsCorrupter:
    """Corrupter for `kind: drop_events` — removes sampled history event rows."""

    def apply(
        self,
        state: "CorruptState",
        operation: "CorruptOperation",
        rule: str,
        rng: "random.Random",
        fork_path: str,
        sidecar: "Sidecar",
    ) -> AppliedOperation:
        assert isinstance(operation, DropEvents)
        table_names = resolve_target_tables(operation.target, sidecar)
        populations = resolve_pooled_populations(
            state, table_names, fork_path, operation.target.where, sidecar
        )
        pool = PooledRows(tuple(populations), tuple(True for _ in populations))
        drawn = draw_pooled_rows(
            state, pool, operation.placement, operation.amount, rng
        )
        if not drawn:
            return AppliedOperation(
                kind="drop_events",
                tables=tuple(table_names),
                units_selected=0,
                units_affected=0,
                drafts=(),
                before={},
            )

        history_population = populations[0]
        history_table = history_population.working_table
        row_category = row_category_for_table(history_table.spec)

        physical_rows: list[int] = []
        drafts: list[DefectDraft] = []
        for table_idx, row_pos in drawn:
            population = populations[table_idx]
            physical_rows.append(population.physical_row(row_pos))
            row = row_dict(population.content, row_pos)
            drafts.append(
                DefectDraft(
                    defect_class="dropped_event",
                    rule=rule,
                    location=row_locator(
                        history_population.table_name,
                        row_category,
                        history_table.spec,
                        row,
                    ),
                    acts=(RowRemovedAct(table=history_population.table_name, row=row),),
                )
            )

        state.tables["history"] = WorkingTable(
            spec=history_table.spec,
            data=without_physical_rows(history_table.data, physical_rows),
        )

        return AppliedOperation(
            kind="drop_events",
            tables=tuple(table_names),
            units_selected=len(drawn),
            units_affected=len(drafts),
            drafts=tuple(drafts),
            before={"history": history_table.data},
        )
