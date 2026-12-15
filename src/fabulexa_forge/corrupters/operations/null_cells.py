"""`null_cells`: missing-value injection over a sampled set of value cells.

Each nulled cell (with a records reference's co-nulled edge: its `ref_index__`
sibling and, for an any-kind reference, its `ref_kind__` column) is reported as
one draft of `CellAct`s; the engine resolves its impact. See
`docs/architecture/corrupters.md` § What each operation breaks.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fabulexa_forge.config.models import NullCells
from fabulexa_forge.corrupters._shapes import row_category_for_table
from fabulexa_forge.corrupters.eligibility import is_nullable_column
from fabulexa_forge.corrupters.impact.drafts import AppliedOperation, DefectDraft
from fabulexa_forge.corrupters.operations._acts import (
    write_back_cells,
    written_cell_acts,
)
from fabulexa_forge.corrupters.operations._units import (
    PooledCells,
    cell_locator,
    current_value,
    placement_populations,
    records_reference_kind_column,
    records_reference_sibling,
    resolve_pooled_populations,
    unit_row_weights,
)
from fabulexa_forge.corrupters.selection import (
    derive_row_weights,
    draw_sample,
    draw_weighted_sample,
    match_column_entries,
    resolve_target_tables,
)

if TYPE_CHECKING:
    import random

    from fabulexa_forge.config.models import CorruptOperation
    from fabulexa_forge.corrupters.state import CorruptState
    from fabulexa_forge.reader.sidecar import Sidecar


class NullCellsCorrupter:
    """Corrupter for `kind: null_cells` — nulls a sampled set of value cells."""

    def apply(
        self,
        state: "CorruptState",
        operation: "CorruptOperation",
        rule: str,
        rng: "random.Random",
        fork_path: str,
        sidecar: "Sidecar",
    ) -> AppliedOperation:
        assert isinstance(operation, NullCells)
        entries = operation.target.columns
        assert entries is not None
        table_names = resolve_target_tables(operation.target, sidecar)
        populations = resolve_pooled_populations(
            state, table_names, fork_path, operation.target.where, sidecar
        )
        pool = PooledCells(
            tuple(populations),
            tuple(
                tuple(
                    match_column_entries(
                        entries,
                        [
                            col.name
                            for col in population.working_table.spec.columns
                            if is_nullable_column(col.name)
                        ],
                    )
                )
                for population in populations
            ),
        )
        if operation.placement is not None:
            row_weights = derive_row_weights(
                state, operation.placement, placement_populations(populations), rng
            )
            weights = unit_row_weights(map(pool.locate, range(len(pool))), row_weights)
            drawn = draw_weighted_sample(weights, operation.amount, rng)
        else:
            drawn = draw_sample(len(pool), operation.amount, rng)
        units_selected = len(drawn)

        written_by_table: list[dict[tuple[int, str], object]] = [
            {} for _ in populations
        ]
        drafts: list[DefectDraft] = []
        for unit_index in sorted(drawn):
            table_idx, row_pos, column = pool.locate(unit_index)
            population = populations[table_idx]
            content = population.content
            table_spec = population.working_table.spec
            columns_by_name = {col.name: col for col in table_spec.columns}
            written = written_by_table[table_idx]
            current = current_value(content, written, row_pos, column)
            if current is None:
                continue

            row = {
                name: current_value(content, written, row_pos, name)
                for name in content.schema.names
            }
            location = cell_locator(
                population.table_name,
                row_category_for_table(table_spec),
                table_spec,
                row,
                column,
            )
            col_spec = columns_by_name[column]
            nulled = [column]
            sibling = records_reference_sibling(column, col_spec)
            if sibling is not None:
                nulled.append(sibling)
            kind_column = records_reference_kind_column(col_spec)
            if kind_column is not None:
                nulled.append(kind_column)
            for name in nulled:
                written[(row_pos, name)] = None
            drafts.append(
                DefectDraft(
                    defect_class="missing_value",
                    rule=rule,
                    location=location,
                    acts=written_cell_acts(population, written, row_pos, nulled),
                )
            )

        before = write_back_cells(state, populations, written_by_table)

        return AppliedOperation(
            kind="null_cells",
            tables=tuple(table_names),
            units_selected=units_selected,
            units_affected=len(drafts),
            drafts=tuple(drafts),
            before=before,
        )
