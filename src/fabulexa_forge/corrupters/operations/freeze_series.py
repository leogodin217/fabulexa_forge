"""`freeze_series`: suppress a series' timeline tail so its value sticks.

See `docs/architecture/corrupters.md` § What freeze_series, drop_events, and
shift_sim_time do, § Placement: weights over units for the cut semantics and
the terminal-row placement-weight rule this handler implements. Each removed
row is one defect whose draft carries its `RowRemovedAct`; the engine
resolves its impact.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pyarrow as pa

from fabulexa_forge.config.models import FreezeSeries
from fabulexa_forge.corrupters._shapes import (
    SeriesKey,
    row_category_for_table,
    with_ordinal_column,
)
from fabulexa_forge.corrupters.impact.drafts import (
    AppliedOperation,
    DefectDraft,
    RowRemovedAct,
)
from fabulexa_forge.corrupters.mirrors import UNIT_COLUMN, timelines_by_series
from fabulexa_forge.corrupters.operations._units import (
    PooledSeries,
    pool_series_units,
    resolve_pooled_populations,
    row_dict,
    row_locator,
    without_physical_rows,
)
from fabulexa_forge.corrupters.selection import (
    build_predicate_clause,
    derive_row_weights,
    draw_sample,
    draw_weighted_sample,
    resolve_target_tables,
)
from fabulexa_forge.corrupters.state import WorkingTable
from fabulexa_forge.reader.carriage import carry_query

if TYPE_CHECKING:
    import random

    from fabulexa_forge.config.models import CorruptOperation
    from fabulexa_forge.corrupters.state import CorruptState
    from fabulexa_forge.reader.sidecar import Sidecar

_SeriesUnit = tuple[str, str, str]
"""A series unit key, `(kind, record_id, property)` -- `PooledSeries.locate`'s
tuple order, the canonical order the series-unit draw, placement weights, and
mode draws all index against. Scoped to population/enumeration bookkeeping
only; `_series_key` is the sole boundary that reorders a unit into the
shared `SeriesKey` order (`_units.py`) for the timeline lookup."""


_RANK_COLUMN = "__rank__"
"""`_series_terminal_rows`' scratch column: each row's rank within its series
under reversed canonical order."""


def _series_key(unit: _SeriesUnit) -> SeriesKey:
    """Reorder a `PooledSeries.locate`-order unit `(kind, record_id,
    property)` into the shared `SeriesKey` order `(kind, property,
    record_id)` -- the sole place the two orders cross, so no call site
    positionally unpacks one order into the other."""
    kind, record_id, property_name = unit
    return (kind, property_name, record_id)


def _series_terminal_rows(
    state: "CorruptState",
    history_table: "WorkingTable",
    fork_path: str,
    pool: PooledSeries,
) -> pa.Table:
    """Each series' terminal row, one per unit of `pool`, in unit order -- the
    population a placement weight derivation runs over (§ Placement over the
    new units). A series' terminal row is its timeline's last row in
    canonical content order (`series_timelines`' order): the first under that
    order reversed. One statement on the working connection.

    Args:
        state: The run's working set, whose connection runs the statement.
        history_table: The working `history` table, as of the operation's
            start.
        fork_path: The sole branch's fork_path.
        pool: The series universe, in canonical series order.

    Returns:
        One row per unit of `pool`, `history_table`'s schema, unit order.
    """
    series = '"kind", "record_id", "property"'
    reversed_order = ", ".join(
        f'"{col.name}" DESC NULLS LAST' for col in history_table.spec.columns
    )
    columns = ", ".join(f'h."{name}"' for name in history_table.data.schema.names)
    predicate = build_predicate_clause(history_table, fork_path, None, None)
    units = with_ordinal_column(pool.series, UNIT_COLUMN)
    with (
        state.register_relation(history_table.data) as history,
        state.register_relation(units) as unit_relation,
    ):
        sql = (
            f"SELECT {columns} FROM (SELECT *, row_number() OVER"
            f" (PARTITION BY {series} ORDER BY {reversed_order}) AS {_RANK_COLUMN}"
            f" FROM {history} {predicate}) AS h"
            f" JOIN {unit_relation} AS u ON h.kind = u.kind"
            " AND h.record_id = u.record_id AND h.property = u.property"
            f" WHERE h.{_RANK_COLUMN} = 1 ORDER BY u.{UNIT_COLUMN}"
        )
        terminal_rows = carry_query(state.connection, sql, ()).data
    return terminal_rows.cast(history_table.data.schema)


class FreezeSeriesCorrupter:
    """Corrupter for `kind: freeze_series` -- suppresses each selected
    series' timeline tail so its value sticks."""

    def apply(
        self,
        state: "CorruptState",
        operation: "CorruptOperation",
        rule: str,
        rng: "random.Random",
        fork_path: str,
        sidecar: "Sidecar",
    ) -> AppliedOperation:
        assert isinstance(operation, FreezeSeries)
        table_names = resolve_target_tables(operation.target, sidecar)
        populations = resolve_pooled_populations(
            state, table_names, fork_path, operation.target.where, sidecar
        )
        history_population = populations[0]
        history_table = history_population.working_table

        pool = pool_series_units(
            state, history_population.content, history_table.data, fork_path
        )
        if operation.placement is not None:
            terminal_rows = _series_terminal_rows(state, history_table, fork_path, pool)
            weights_by_table = derive_row_weights(
                state,
                operation.placement,
                [(history_table, terminal_rows, history_population.history_value_type)],
                rng,
            )
            drawn = draw_weighted_sample(weights_by_table[0], operation.amount, rng)
        else:
            drawn = draw_sample(len(pool), operation.amount, rng)
        units_selected = len(drawn)
        if not drawn:
            return AppliedOperation(
                kind="freeze_series",
                tables=tuple(table_names),
                units_selected=0,
                units_affected=0,
                drafts=(),
                before={},
            )

        selected_keys = [_series_key(pool.locate(i)) for i in sorted(drawn)]
        timelines = timelines_by_series(
            state.connection, history_table, fork_path, selected_keys
        )

        row_category = row_category_for_table(history_table.spec)
        physical_rows: list[int] = []
        drafts: list[DefectDraft] = []
        for key in selected_keys:
            timeline, indices = timelines[key]
            n = timeline.num_rows
            cut = 1 if operation.cut == "after_first" else rng.randrange(1, n)
            for row_pos in range(cut, n):
                physical_rows.append(indices[row_pos].as_py())
                row = row_dict(timeline, row_pos)
                drafts.append(
                    DefectDraft(
                        defect_class="frozen_series_event",
                        rule=rule,
                        location=row_locator(
                            history_population.table_name,
                            row_category,
                            history_table.spec,
                            row,
                        ),
                        acts=(
                            RowRemovedAct(table=history_population.table_name, row=row),
                        ),
                    )
                )

        state.tables["history"] = WorkingTable(
            spec=history_table.spec,
            data=without_physical_rows(history_table.data, physical_rows),
        )

        return AppliedOperation(
            kind="freeze_series",
            tables=tuple(table_names),
            units_selected=units_selected,
            units_affected=units_selected,
            drafts=tuple(drafts),
            before={"history": history_table.data},
        )
