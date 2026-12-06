"""`freeze_series`: suppress a series' timeline tail so its value sticks.

See `docs/architecture/corrupters.md` § What freeze_series, drop_events, and
shift_sim_time do, § Placement: weights over units, § Family-C's impact rule:
mirroring C6 for the cut semantics, the terminal-row placement-weight rule, and
the anchor-participant impact rule this handler implements.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pyarrow as pa

from fabulexa_forge.config.models import FreezeSeries
from fabulexa_forge.corrupters.manifest import DefectRecord
from fabulexa_forge.corrupters.operations._impact import (
    PooledSeries,
    SeriesKey,
    anchor_participant_impact,
    branch_slice_at,
    pool_series_units,
    resolve_c6_anchor,
    resolve_pooled_populations,
    row_category_for_table,
    row_dict,
    row_locator,
    series_key,
    series_round_trip_fails,
    series_timeline,
    with_ordinal_column,
    without_physical_rows,
)
from fabulexa_forge.corrupters.selection import (
    build_predicate_clause,
    derive_row_weights,
    draw_sample,
    draw_weighted_sample,
    resolve_target_tables,
)
from fabulexa_forge.corrupters.state import OperationOutcome, WorkingTable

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
shared `SeriesKey` order (`_impact.py`) for the anchor/round-trip calls."""


_UNIT_COLUMN = "__unit__"
_RANK_COLUMN = "__rank__"
"""`_series_terminal_rows`' scratch columns: each unit's ordinal and each row's
rank within its series under reversed canonical order."""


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
    canonical content order (`series_timeline`'s order): the first under that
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
    predicate = build_predicate_clause(history_table, fork_path, None)
    units = with_ordinal_column(pool.series, _UNIT_COLUMN)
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
            f" WHERE h.{_RANK_COLUMN} = 1 ORDER BY u.{_UNIT_COLUMN}"
        )
        terminal_rows = state.connection.execute(sql).fetch_arrow_table()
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
    ) -> OperationOutcome:
        assert isinstance(operation, FreezeSeries)
        table_names = resolve_target_tables(operation.target, sidecar)
        populations = resolve_pooled_populations(
            state, table_names, fork_path, operation.target.where
        )
        history_population = populations[0]
        history_table = history_population.working_table

        pool = pool_series_units(
            state, history_population.content, history_table.data, fork_path
        )
        if operation.placement is not None:
            terminal_rows = _series_terminal_rows(state, history_table, fork_path, pool)
            weights_by_table = derive_row_weights(
                state, operation.placement, [(history_table, terminal_rows)], rng
            )
            drawn = draw_weighted_sample(weights_by_table[0], operation.amount, rng)
        else:
            drawn = draw_sample(len(pool), operation.amount, rng)
        units_selected = len(drawn)
        if not drawn:
            return OperationOutcome(
                kind="freeze_series",
                tables=tuple(table_names),
                units_selected=0,
                units_affected=0,
                defects=(),
            )

        slice_at = branch_slice_at(sidecar, fork_path)
        selected_units = [pool.locate(i) for i in sorted(drawn)]
        selected_keys = [_series_key(unit) for unit in selected_units]

        pre_anchor: dict[SeriesKey, tuple[int, str] | None] = {}
        timelines: dict[SeriesKey, tuple[pa.Table, pa.Int64Array]] = {}
        for unit, key in zip(selected_units, selected_keys):
            kind, record_id, property_name = unit
            pre_anchor[key] = resolve_c6_anchor(
                history_table.data, fork_path, slice_at, *key
            )
            timelines[key] = series_timeline(
                state, history_table, fork_path, kind, record_id, property_name
            )

        removed: list[tuple[int, dict[str, object]]] = []
        for key in selected_keys:
            timeline, indices = timelines[key]
            n = timeline.num_rows
            cut = 1 if operation.cut == "after_first" else rng.randrange(1, n)
            for row_pos in range(cut, n):
                removed.append((indices[row_pos].as_py(), row_dict(timeline, row_pos)))

        new_data = without_physical_rows(
            history_table.data, (physical_row for physical_row, _row in removed)
        )
        state.tables["history"] = WorkingTable(spec=history_table.spec, data=new_data)

        round_trip_fails = {
            key: series_round_trip_fails(state, fork_path, slice_at, *key)
            for key in selected_keys
        }

        row_category = row_category_for_table(history_table.spec)
        defects: list[DefectRecord] = []
        for _physical_row, row in removed:
            key = series_key(row)
            impact = anchor_participant_impact(
                row, pre_anchor[key], round_trip_fails[key]
            )
            defects.append(
                DefectRecord.model_validate(
                    {
                        "class": "frozen_series_event",
                        "rule": rule,
                        "impact": impact,
                        "location": row_locator(
                            history_population.table_name,
                            row_category,
                            history_table.spec,
                            row,
                        ),
                    }
                )
            )

        return OperationOutcome(
            kind="freeze_series",
            tables=tuple(table_names),
            units_selected=units_selected,
            units_affected=units_selected,
            defects=tuple(defects),
        )
