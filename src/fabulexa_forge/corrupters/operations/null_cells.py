"""`null_cells`: missing-value injection over a sampled set of value cells.

See `docs/architecture/corrupters.md` § What each operation breaks, and the
impact it declares (its C7-groups-are-structural rule) for the impact rule
this handler implements.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fabulexa_forge.config.models import NullCells
from fabulexa_forge.corrupters.manifest import DefectRecord
from fabulexa_forge.corrupters.mirrors import present_series_keys
from fabulexa_forge.corrupters.operations._impact import (
    PooledCells,
    cell_locator,
    current_value,
    is_deactivated_at_column,
    is_membership_ref_column,
    is_round_trippable_type,
    membership_partner_column,
    placement_populations,
    property_name_for_prop_column,
    records_reference_sibling,
    resolve_pooled_populations,
    row_category_for_table,
    unit_row_weights,
    write_back_written_cells,
)
from fabulexa_forge.corrupters.selection import (
    derive_row_weights,
    draw_sample,
    draw_weighted_sample,
    match_column_entries,
    resolve_target_tables,
)
from fabulexa_forge.corrupters.state import OperationOutcome
from fabulexa_forge.corrupters.validate import is_nullable_column

if TYPE_CHECKING:
    import random
    from collections.abc import Iterable

    import pyarrow as pa

    from fabulexa_forge.config.models import CorruptOperation
    from fabulexa_forge.corrupters.manifest import ImpactCode
    from fabulexa_forge.corrupters.operations._impact import SeriesKey
    from fabulexa_forge.corrupters.state import CorruptState
    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar, TableSpec


def _tracked_series(
    column_spec: "ColumnSpec", table_spec: "TableSpec", record_id: str
) -> "SeriesKey | None":
    """A nulled cell's `(kind, property, record_id)` series when its column is
    a history_tracked, round-trippable records `prop__` -- the only cells
    whose C6 verdict needs a `history` lookup; None otherwise."""
    if (
        column_spec.name.startswith("prop__")
        and column_spec.history_tracked
        and is_round_trippable_type(column_spec.type)
        and table_spec.record_kind is not None
    ):
        return (
            table_spec.record_kind,
            property_name_for_prop_column(column_spec.name),
            record_id,
        )
    return None


def _present_series(
    state: "CorruptState",
    fork_path: str,
    pool: PooledCells,
    units: "Iterable[int]",
) -> set["SeriesKey"]:
    """The drawn tracked cells' series that the working `history` carries --
    one `series_present` call for every drawn unit.

    Args:
        state: The working set, as of the operation's start.
        fork_path: The sole branch's fork_path.
        pool: The operation's pooled cells.
        units: The drawn pooled units.

    Returns:
        The present series, as `SeriesKey`s.
    """
    keys: list[SeriesKey] = []
    for unit in units:
        table_idx, row_pos, column = pool.locate(unit)
        population = pool.populations[table_idx]
        table_spec = population.working_table.spec
        column_spec = next(col for col in table_spec.columns if col.name == column)
        record_id = population.content.column("record_id")[row_pos].as_py()
        assert isinstance(record_id, str)
        key = _tracked_series(column_spec, table_spec, record_id)
        if key is not None:
            keys.append(key)
    return present_series_keys(state, fork_path, keys)


def _cell_impact(
    column: str,
    column_spec: "ColumnSpec",
    table_spec: "TableSpec",
    record_id: str,
    present: "set[SeriesKey]",
    written: dict[tuple[int, str], object],
    content: "pa.Table",
    row_pos: int,
) -> tuple["ImpactCode", ...]:
    """The impact rule for one nulled cell, against the current working state.

    records `prop__`: C6 iff round-trippable-typed and its (kind, record_id,
    property) has a history series (in `present`). Membership
    `member__<f>__kind`/`__id`: C7 iff the null leaves the partner cell
    non-NULL (partly populated); beyond-c1-c12 iff the partner is also NULL
    (completes an all-NULL pair, healing C7). `deactivated_at`: always C7 (a
    non-NULL value marks an inactive row; nulling it violates
    NULL-iff-active). Any other value column: beyond-c1-c12.
    """
    if column.startswith("prop__"):
        if _tracked_series(column_spec, table_spec, record_id) in present:
            return ("C6",)
        return ("beyond-c1-c12",)
    if is_membership_ref_column(column):
        partner = membership_partner_column(column)
        partner_value = current_value(content, written, row_pos, partner)
        if partner_value is None:
            return ("beyond-c1-c12",)
        return ("C7",)
    if is_deactivated_at_column(column):
        return ("C7",)
    return ("beyond-c1-c12",)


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
    ) -> OperationOutcome:
        assert isinstance(operation, NullCells)
        entries = operation.target.columns
        assert entries is not None
        table_names = resolve_target_tables(operation.target, sidecar)
        populations = resolve_pooled_populations(
            state, table_names, fork_path, operation.target.where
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

        present = _present_series(state, fork_path, pool, drawn)

        written_by_table: list[dict[tuple[int, str], object]] = [
            {} for _ in populations
        ]
        defects: list[DefectRecord] = []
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

            record_id = content.column("record_id")[row_pos].as_py()
            assert isinstance(record_id, str)
            impact = _cell_impact(
                column,
                columns_by_name[column],
                table_spec,
                record_id,
                present,
                written,
                content,
                row_pos,
            )
            row = {
                name: current_value(content, written, row_pos, name)
                for name in content.schema.names
            }
            row_category = row_category_for_table(table_spec)
            defects.append(
                DefectRecord.model_validate(
                    {
                        "class": "missing_value",
                        "rule": rule,
                        "impact": impact,
                        "location": cell_locator(
                            population.table_name, row_category, table_spec, row, column
                        ),
                    }
                )
            )
            written[(row_pos, column)] = None
            sibling = records_reference_sibling(column, columns_by_name[column])
            if sibling is not None:
                written[(row_pos, sibling)] = None

        write_back_written_cells(state, populations, written_by_table)

        return OperationOutcome(
            kind="null_cells",
            tables=tuple(table_names),
            units_selected=units_selected,
            units_affected=len(defects),
            defects=tuple(defects),
        )
