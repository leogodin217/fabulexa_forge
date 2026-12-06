"""`drop_events`: history event row removal — lost CDC messages.

See `docs/architecture/corrupters.md` § What freeze_series, drop_events, and
shift_sim_time do, § Family-C's impact rule: mirroring C6 for the
source-coordinate locator stance and the anchor-participant impact rule this
handler implements. A removal that empties a `(kind, property)` pair's
`history` rows entirely (C11's converse grain) takes the emptied-series
clause instead: every row of that pair's removals declares `impact: ("C11",)`
ahead of the anchor-participant rule. Either base impact then folds in `C13`
(via `with_c13`) when the removal drops a series' genesis tick, leaving its
record without a genesis history row.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fabulexa_forge.config.models import DropEvents
from fabulexa_forge.corrupters.manifest import DefectRecord
from fabulexa_forge.corrupters.mirrors import (
    anchors_by_series,
    c11_converse_broken,
    genesis_missing,
    pair_key_set,
    pair_table,
    round_trip_failures,
    series_anchors,
    series_key_set,
    series_table,
)
from fabulexa_forge.corrupters.operations._impact import (
    PairKey,
    PooledRows,
    SeriesKey,
    anchor_participant_impact,
    branch_slice_at,
    draw_pooled_rows,
    resolve_pooled_populations,
    row_category_for_table,
    row_dict,
    row_locator,
    series_key,
    with_c13,
    without_physical_rows,
)
from fabulexa_forge.corrupters.selection import resolve_target_tables
from fabulexa_forge.corrupters.state import OperationOutcome, WorkingTable

if TYPE_CHECKING:
    import random

    from fabulexa_forge.config.models import CorruptOperation
    from fabulexa_forge.corrupters.manifest import ImpactCode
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
    ) -> OperationOutcome:
        assert isinstance(operation, DropEvents)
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
            return OperationOutcome(
                kind="drop_events",
                tables=tuple(table_names),
                units_selected=0,
                units_affected=0,
                defects=(),
            )

        history_population = populations[0]
        history_table = history_population.working_table
        slice_at = branch_slice_at(sidecar, fork_path)

        selected: list[tuple[int, dict[str, object]]] = []
        series_keys: set[SeriesKey] = set()
        for table_idx, row_pos in drawn:
            population = populations[table_idx]
            physical_row = population.physical_row(row_pos)
            row = row_dict(population.content, row_pos)
            selected.append((physical_row, row))
            series_keys.add(series_key(row))

        conn = state.connection
        touched = series_table(sorted(series_keys))
        pre_anchor = anchors_by_series(
            series_anchors(conn, history_table.data, fork_path, slice_at, touched)
        )

        new_data = without_physical_rows(
            history_table.data, (physical_row for physical_row, _row in selected)
        )
        state.tables["history"] = WorkingTable(spec=history_table.spec, data=new_data)

        pair_keys: set[PairKey] = {
            (kind, prop) for kind, prop, _record_id in series_keys
        }
        pairs_emptied = pair_key_set(
            c11_converse_broken(conn, state, new_data, pair_table(sorted(pair_keys)))
        )
        round_trip_fails = series_key_set(
            round_trip_failures(conn, state, fork_path, slice_at, touched)
        )
        # C13: dropping a series' genesis tick (its row at the record's own
        # created_sim_time) leaves that record without a genesis history row.
        missing_genesis = series_key_set(
            genesis_missing(conn, state, fork_path, touched)
        )

        row_category = row_category_for_table(history_table.spec)
        defects: list[DefectRecord] = []
        for _physical_row, row in selected:
            key = series_key(row)
            base: tuple["ImpactCode", ...]
            if (key[0], key[1]) in pairs_emptied:
                base = ("C11",)
            else:
                base = anchor_participant_impact(
                    row, pre_anchor.get(key), key in round_trip_fails
                )
            impact = with_c13(base, key in missing_genesis)
            defects.append(
                DefectRecord.model_validate(
                    {
                        "class": "dropped_event",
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
            kind="drop_events",
            tables=tuple(table_names),
            units_selected=units_selected,
            units_affected=len(defects),
            defects=tuple(defects),
        )
