"""`shift_sim_time`: rewrite sampled history events' sim_time -- skew,
collide, or reorder.

See `docs/architecture/corrupters.md` § What freeze_series, drop_events, and
shift_sim_time do for the offset / collide / swap semantics, the family
no-mutation rule and the chained-swap skip rule this handler implements. Each
rewritten row is one defect whose draft carries its `sim_time` `CellAct`; the
engine resolves its impact.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from fabulexa_forge.config.models import (
    ShiftCollide,
    ShiftOffset,
    ShiftSimTime,
    ShiftSwap,
)
from fabulexa_forge.corrupters._shapes import (
    row_category_for_table,
    with_ordinal_column,
)
from fabulexa_forge.corrupters.impact.drafts import (
    AppliedOperation,
    CellAct,
    DefectDraft,
)
from fabulexa_forge.corrupters.mirrors import timelines_by_series
from fabulexa_forge.corrupters.operations._units import (
    PooledRows,
    TablePopulation,
    draw_delta,
    draw_pooled_rows,
    resolve_pooled_populations,
    row_dict,
    row_locator,
    series_key,
    splice_cells,
)
from fabulexa_forge.corrupters.selection import (
    build_predicate_clause,
    resolve_target_tables,
)
from fabulexa_forge.corrupters.state import WorkingTable

if TYPE_CHECKING:
    import random
    from collections.abc import Mapping

    import pyarrow as pa

    from fabulexa_forge.config.models import CorruptOperation
    from fabulexa_forge.corrupters._shapes import SeriesKey
    from fabulexa_forge.corrupters.state import CorruptState
    from fabulexa_forge.reader.sidecar import Sidecar


_POSITION_COLUMN = "__position__"
"""`_filter_predecessor_population`'s scratch column: each population row's
canonical-order position."""


class _Mutation(NamedTuple):
    """One performed sim_time rewrite: the physical row touched, its content
    before and after, and the defect class its draft carries."""

    physical_row: int
    pre_row: dict[str, object]
    post_row: dict[str, object]
    defect_class: str


def _predecessor_tick(timeline_sim_times: list[int], sim_time: int) -> int | None:
    """The greatest tick strictly less than `sim_time` among
    `timeline_sim_times`, or None when `sim_time` is the series' minimum
    (tied minima included)."""
    candidates = [t for t in timeline_sim_times if t < sim_time]
    return max(candidates) if candidates else None


def _filter_predecessor_population(
    state: "CorruptState",
    history_table: "WorkingTable",
    fork_path: str,
    population: TablePopulation,
) -> TablePopulation:
    """Narrow `population` to rows whose series carries a strict predecessor
    tick -- the `collide` / `swap` population (§ Populations and units): a
    row's sim_time exceeds its series' least tick on `fork_path`. One
    statement on the working connection; canonical order is kept.

    Args:
        state: The run's working set, whose connection runs the statement.
        history_table: The working `history` table, as of the operation's
            start (the series' full timelines, never where-narrowed).
        fork_path: The sole branch's fork_path.
        population: The fork- and where-narrowed history population.

    Returns:
        The rows of `population` with a strict predecessor tick, in its order.
    """
    series = '"kind", "record_id", "property"'
    predicate = build_predicate_clause(history_table, fork_path, None, None)
    tagged = with_ordinal_column(population.content, _POSITION_COLUMN)
    with (
        state.register_relation(tagged) as rows,
        state.register_relation(history_table.data) as history,
    ):
        sql = (
            f"SELECT p.{_POSITION_COLUMN} FROM {rows} AS p JOIN"
            f' (SELECT {series}, min("sim_time") AS least_tick FROM {history}'
            f" {predicate} GROUP BY {series}) AS s"
            f" USING ({series})"
            f' WHERE p."sim_time" > s.least_tick ORDER BY p.{_POSITION_COLUMN}'
        )
        positions = (
            state.connection.execute(sql)
            .fetch_arrow_table()
            .column(_POSITION_COLUMN)
            .combine_chunks()
        )
    return TablePopulation(
        table_name=population.table_name,
        working_table=population.working_table,
        content=population.content.take(positions),
        physical_indices=population.physical_indices.take(positions),
        history_value_type=population.history_value_type,
    )


def _resolve_offset(
    shift: ShiftOffset,
    selected_rows: list[tuple[int, dict[str, object]]],
    rng: "random.Random",
) -> list[_Mutation]:
    """One delta per selected event, in ascending selected-unit order,
    round-half-to-even to BIGINT. A zero-rounded delta leaves the row
    unchanged -- no mutation is recorded, but the draw is still consumed."""
    mutations: list[_Mutation] = []
    for physical_row, row in selected_rows:
        delta = draw_delta(shift.distribution, rng)
        rounded = round(delta)
        if rounded == 0:
            continue
        sim_time = row["sim_time"]
        assert isinstance(sim_time, int)
        post_row = dict(row)
        post_row["sim_time"] = sim_time + rounded
        mutations.append(_Mutation(physical_row, row, post_row, "shifted_event_time"))
    return mutations


def _series_sim_times(
    timelines: "Mapping[SeriesKey, tuple[pa.Table, pa.Int64Array]]",
    converted: "dict[SeriesKey, list[int]]",
    key: "SeriesKey",
) -> list[int]:
    """`key`'s timeline sim_times as Python ints, converted once per
    operation (`converted` holds them) rather than once per selected event."""
    if key not in converted:
        timeline, _indices = timelines[key]
        converted[key] = timeline.column("sim_time").to_pylist()
    return converted[key]


def _resolve_collide(
    selected_rows: list[tuple[int, dict[str, object]]],
    timelines: "Mapping[SeriesKey, tuple[pa.Table, pa.Int64Array]]",
) -> list[_Mutation]:
    """Every selected event's sim_time becomes its predecessor tick -- a real
    mutation (the predecessor tick is strictly less than the event's own tick,
    per the population's pre-filter) -- in ascending selected-unit order. A
    chained collide, one whose predecessor tick this operation already emptied
    (every row there moved), is skipped -- no rewrite, no defect, unit not
    counted, per the family no-mutation rule -- since it would land alone on
    the vacated tick. Selected units ascend in canonical content order, so
    within a series they ascend in sim_time and a chain is always met at its
    later event: every declared tick holds two or more rows."""
    mutations: list[_Mutation] = []
    moved_physical_rows: set[int] = set()
    converted: dict[SeriesKey, list[int]] = {}
    for physical_row, row in selected_rows:
        key = series_key(row)
        _timeline, indices = timelines[key]
        sim_time = row["sim_time"]
        assert isinstance(sim_time, int)
        sim_times = _series_sim_times(timelines, converted, key)
        predecessor = _predecessor_tick(sim_times, sim_time)
        assert predecessor is not None  # the population was pre-filtered
        at_predecessor = (
            indices[position].as_py()
            for position, tick in enumerate(sim_times)
            if tick == predecessor
        )
        if all(landing in moved_physical_rows for landing in at_predecessor):
            continue  # chained collide: skip
        post_row = dict(row)
        post_row["sim_time"] = predecessor
        mutations.append(_Mutation(physical_row, row, post_row, "tick_collision"))
        moved_physical_rows.add(physical_row)
    return mutations


def _resolve_swap(
    selected_rows: list[tuple[int, dict[str, object]]],
    timelines: "Mapping[SeriesKey, tuple[pa.Table, pa.Int64Array]]",
) -> list[_Mutation]:
    """Exchange each selected event's sim_time with its predecessor-tick
    partner's, in ascending selected-unit order. An equal-value pair (the
    multiset is unchanged) or a chained pair (either row already rewritten
    this operation) is skipped -- no rewrite, no defects, per the family
    no-mutation rule."""
    mutations: list[_Mutation] = []
    used_physical_rows: set[int] = set()
    converted: dict[SeriesKey, list[int]] = {}
    for physical_row, row in selected_rows:
        key = series_key(row)
        timeline, indices = timelines[key]
        sim_time = row["sim_time"]
        assert isinstance(sim_time, int)
        sim_times = _series_sim_times(timelines, converted, key)
        predecessor = _predecessor_tick(sim_times, sim_time)
        assert predecessor is not None  # the population was pre-filtered
        partner_pos = sim_times.index(predecessor)
        partner_physical_row = indices[partner_pos].as_py()
        if (
            physical_row in used_physical_rows
            or partner_physical_row in used_physical_rows
        ):
            continue  # chained swap: skip
        partner_row = row_dict(timeline, partner_pos)
        if row["value"] == partner_row["value"]:
            continue  # equal-value swap: no rewrite

        event_post = dict(row)
        event_post["sim_time"] = partner_row["sim_time"]
        partner_post = dict(partner_row)
        partner_post["sim_time"] = sim_time

        mutations.append(_Mutation(physical_row, row, event_post, "reordered_event"))
        mutations.append(
            _Mutation(
                partner_physical_row, partner_row, partner_post, "reordered_event"
            )
        )
        used_physical_rows.add(physical_row)
        used_physical_rows.add(partner_physical_row)
    return mutations


def _apply_mutations(
    history_table: "WorkingTable", mutations: list[_Mutation]
) -> WorkingTable:
    """Apply every mutation's sim_time rewrite as one atomic set (§
    Simultaneous rewrite). Builds the whole rewritten `sim_time` column
    before replacing it, so a BIGINT-overflowing sum fails loudly (an Arrow
    OverflowError) before any table is written -- never a silent wrap."""
    new_sim_times: dict[int, object] = {}
    for mutation in mutations:
        new_sim_time = mutation.post_row["sim_time"]
        assert isinstance(new_sim_time, int)
        new_sim_times[mutation.physical_row] = new_sim_time
    field_index = history_table.data.schema.get_field_index("sim_time")
    new_data = history_table.data.set_column(
        field_index,
        "sim_time",
        splice_cells(
            history_table.data.column(field_index), sorted(new_sim_times.items())
        ),
    )
    return WorkingTable(spec=history_table.spec, data=new_data)


class ShiftSimTimeCorrupter:
    """Corrupter for `kind: shift_sim_time` -- rewrites sampled history
    events' sim_time: additive skew (offset), predecessor-tick collision
    (collide), or a predecessor-tick value exchange (swap)."""

    def apply(
        self,
        state: "CorruptState",
        operation: "CorruptOperation",
        rule: str,
        rng: "random.Random",
        fork_path: str,
        sidecar: "Sidecar",
    ) -> AppliedOperation:
        assert isinstance(operation, ShiftSimTime)
        table_names = resolve_target_tables(operation.target, sidecar)
        populations = resolve_pooled_populations(
            state, table_names, fork_path, operation.target.where, sidecar
        )
        history_population = populations[0]
        history_table = history_population.working_table
        shift = operation.shift

        if isinstance(shift, ShiftOffset):
            unit_population = history_population
        else:
            unit_population = _filter_predecessor_population(
                state, history_table, fork_path, history_population
            )

        drawn = draw_pooled_rows(
            state,
            PooledRows((unit_population,), (True,)),
            operation.placement,
            operation.amount,
            rng,
        )
        units_selected = len(drawn)
        if not drawn:
            return AppliedOperation(
                kind="shift_sim_time",
                tables=tuple(table_names),
                units_selected=0,
                units_affected=0,
                drafts=(),
                before={},
            )

        selected_rows = [
            (
                unit_population.physical_row(row_pos),
                row_dict(unit_population.content, row_pos),
            )
            for _table_idx, row_pos in drawn
        ]

        if isinstance(shift, ShiftOffset):
            mutations = _resolve_offset(shift, selected_rows, rng)
        else:
            timelines = timelines_by_series(
                state.connection,
                history_table,
                fork_path,
                sorted({series_key(row) for _physical_row, row in selected_rows}),
            )
            if isinstance(shift, ShiftCollide):
                mutations = _resolve_collide(selected_rows, timelines)
            else:
                assert isinstance(shift, ShiftSwap)
                mutations = _resolve_swap(selected_rows, timelines)

        if not mutations:
            return AppliedOperation(
                kind="shift_sim_time",
                tables=tuple(table_names),
                units_selected=units_selected,
                units_affected=0,
                drafts=(),
                before={},
            )

        state.tables["history"] = _apply_mutations(history_table, mutations)

        row_category = row_category_for_table(history_table.spec)
        drafts = tuple(
            DefectDraft(
                defect_class=mutation.defect_class,
                rule=rule,
                location=row_locator(
                    history_population.table_name,
                    row_category,
                    history_table.spec,
                    mutation.post_row,
                ),
                acts=(
                    CellAct(
                        table=history_population.table_name,
                        row=mutation.post_row,
                        column="sim_time",
                        before=mutation.pre_row["sim_time"],
                        after=mutation.post_row["sim_time"],
                    ),
                ),
            )
            for mutation in mutations
        )

        units_affected = (
            len(mutations) // 2 if isinstance(shift, ShiftSwap) else len(mutations)
        )

        return AppliedOperation(
            kind="shift_sim_time",
            tables=tuple(table_names),
            units_selected=units_selected,
            units_affected=units_affected,
            drafts=drafts,
            before={"history": history_table.data},
        )
