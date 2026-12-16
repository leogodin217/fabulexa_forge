"""`distort_intervals`: rewrite sampled membership intervals' timing boundaries.

The two set-based enumeration functions this operation builds on, each one
statement on the run's working connection: member-timeline identity and
within-timeline adjacency (`member_timelines`), and the three modes' unit
populations (`interval_units`); and
`DistortIntervalsCorrupter`, the handler that pools those units across the
resolved membership tables, draws a sample, and rewrites the drawn units'
timing cells, one draft per rewritten unit carrying a `CellAct` per timing
cell it wrote. See `docs/architecture/corrupters.md` § Member timelines and
adjacency, § distort_intervals: modes, populations, and rewrites, § Placement:
weights over units (normative).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

import pyarrow as pa

from fabulexa_forge.config.models import DistortIntervals
from fabulexa_forge.corrupters._shapes import with_ordinal_column
from fabulexa_forge.corrupters.impact.drafts import AppliedOperation, DefectDraft
from fabulexa_forge.corrupters.operations._acts import (
    write_back_cells,
    written_cell_acts,
)
from fabulexa_forge.corrupters.operations._units import (
    PooledRows,
    TablePopulation,
    cell_locator,
    draw_pooled_rows,
    resolve_pooled_populations,
    row_dict,
    row_locator,
)
from fabulexa_forge.corrupters.selection import resolve_target_tables
from fabulexa_forge.derivations.guard import branch_slice_at
from fabulexa_forge.errors import CorruptError

if TYPE_CHECKING:
    import random
    from collections.abc import Sequence

    from fabulexa_forge.config.models import CorruptOperation
    from fabulexa_forge.corrupters.manifest import CellLocator, RowLocator
    from fabulexa_forge.corrupters.state import CorruptState, WorkingTable
    from fabulexa_forge.reader.sidecar import Sidecar, TableSpec

_STRUCTURAL_COLUMNS: tuple[str, ...] = (
    "fork_path",
    "record_id",
    "joined_sim_time",
    "left_sim_time",
    "join_index",
)
"""Every membership table's fixed identity/interval-boundary/join-order columns --
excluded from a member timeline's element-field identity, per § Member
timelines and adjacency."""

_MODES: tuple[str, ...] = ("overlap", "gap", "left_before_join")

_ROW_ID_COLUMN = "__rowid__"
_ORDINAL_COLUMN = "__ordinal__"
"""`member_timelines`' and `interval_units`' scratch columns: each working
row's physical index, and each timeline entry's position in timeline order."""


def _require_membership_columns(working: pa.Table) -> None:
    """Raise unless `working` carries every structural membership column.

    Args:
        working: A membership-shaped Arrow table.

    Raises:
        CorruptError: `working` lacks fork_path, record_id, joined_sim_time,
            left_sim_time, or join_index -- an engine-invariant breach, not a
            config error.
    """
    present = set(working.schema.names)
    missing = [name for name in _STRUCTURAL_COLUMNS if name not in present]
    if missing:
        raise CorruptError(
            "membership table missing structural column(s): " + ", ".join(missing)
        )


def member_timelines(
    state: "CorruptState", working: pa.Table, fork_path: str
) -> pa.Table:
    """Group one working membership table's rows into member timelines.

    A timeline is the rows sharing (record_id, every element-field value) on
    `fork_path` -- element-field columns are all columns other than fork_path,
    record_id, joined_sim_time, left_sim_time, join_index, compared by typed equality on
    working values, NULL grouping with NULL. Within a timeline, rows order by
    joined_sim_time ascending, ties by canonical content order, byte-identical
    ties by physical index. Timelines order by their first row's canonical
    content order, then that row's physical index -- the canonical unit order
    the draw, placement weights, and rewrites all index against. One
    statement on the working connection.

    Args:
        state: The run's working set, whose connection runs the statement.
        working: The full working membership table (never where-narrowed --
            adjacency is a whole-timeline property).
        fork_path: The sole branch's fork_path.

    Returns:
        One row per `fork_path` row of `working`, timeline-major and
        position-minor: `row` (its physical index into `working`), `timeline`
        (its timeline's 0-based ordinal) and `successor` (the physical index
        of the next row of its timeline, NULL for a timeline's last row).

    Raises:
        CorruptError: `working` lacks fork_path, record_id, joined_sim_time,
            left_sim_time, or join_index -- an engine-invariant breach, not a
            config error.
    """
    _require_membership_columns(working)
    names = working.schema.names
    timeline_identity = ", ".join(
        f'"{name}"'
        for name in ("record_id", *(n for n in names if n not in _STRUCTURAL_COLUMNS))
    )
    canonical = ", ".join(f'"{name}" ASC NULLS FIRST' for name in names)
    first_row_canonical = ", ".join(f'f."{name}" ASC NULLS FIRST' for name in names)
    with state.register_relation(
        with_ordinal_column(working, _ROW_ID_COLUMN)
    ) as relation:
        sql = (
            f'WITH fork AS (SELECT * FROM {relation} WHERE "fork_path" = ?),'
            f' placed AS (SELECT "{_ROW_ID_COLUMN}" AS row_index,'
            f' first_value("{_ROW_ID_COLUMN}") OVER w AS first_row,'
            f' lead("{_ROW_ID_COLUMN}") OVER w AS successor,'
            " row_number() OVER w AS position"
            f" FROM fork WINDOW w AS (PARTITION BY {timeline_identity}"
            f' ORDER BY "joined_sim_time" ASC, {canonical}, "{_ROW_ID_COLUMN}" ASC))'
            ' SELECT p.row_index AS "row",'
            f" dense_rank() OVER (ORDER BY {first_row_canonical}, p.first_row) - 1"
            ' AS "timeline", p.successor AS "successor"'
            f' FROM placed AS p JOIN fork AS f ON f."{_ROW_ID_COLUMN}" = p.first_row'
            ' ORDER BY "timeline", p.position'
        )
        return state.connection.execute(sql, [fork_path]).fetch_arrow_table()


_UNIT_PREDICATES: dict[str, str] = {
    "overlap": (
        "t.successor IS NOT NULL"
        ' AND coalesce(b."left_sim_time", $slice_at) - b."joined_sim_time" >= 2'
    ),
    "gap": 'a."left_sim_time" - a."joined_sim_time" >= 2',
    "left_before_join": 'a."left_sim_time" > a."joined_sim_time"',
}
"""Each mode's population filter beyond A's closed interval: `a` is the
mutated row, `b` its successor, `t` the timeline entry."""


def interval_units(
    state: "CorruptState",
    mode: str,
    timelines: pa.Table,
    working: pa.Table,
    population_indices: pa.Int64Array,
    slice_at: int,
) -> pa.Table:
    """One table's mode units over its member timelines.

    A unit is a mutated row and its successor -- the pair's B for `overlap`,
    NULL for `gap` / `left_before_join`. Population filters per mode:
    `overlap` -- A.left_sim_time non-NULL and (B.left_sim_time or slice_at) -
    B.joined_sim_time >= 2; `gap` -- left_sim_time non-NULL and left - joined
    >= 2; `left_before_join` -- left_sim_time non-NULL and left > joined. A
    unit qualifies when its mutated row is in `population_indices` (the fork-
    and where-narrowed rows); adjacency always reads the full timelines. Units
    keep `timelines`' order, timeline-major and position-minor -- the
    canonical unit order. One statement on the working connection.

    Args:
        state: The run's working set, whose connection runs the statement.
        mode: One of "overlap", "gap", "left_before_join".
        timelines: `member_timelines`' result for `working` (its `row` and
            `successor` columns, in timeline order).
        working: The full working membership table the indices point into.
        population_indices: Physical indices surviving the fork_path + where
            narrowing -- `where` decides unit membership, never adjacency.
        slice_at: The sole branch's slice boundary -- the open-interval
            successor bound for `overlap`.

    Returns:
        Columns `mutated` and `successor` (physical indices into `working`),
        one row per unit in canonical unit order; empty when no unit
        qualifies (a data-dependent no-op, never an error).

    Raises:
        CorruptError: `mode` is not one of the three literals -- an engine
            dispatch breach, not a config error (the discriminated union
            already rejected unknown modes at parse time).
    """
    if mode not in _MODES:
        raise CorruptError(f"distort_intervals: unknown mode {mode!r}")
    ordered = with_ordinal_column(
        timelines.select(["row", "successor"]), _ORDINAL_COLUMN
    )
    tagged = with_ordinal_column(working, _ROW_ID_COLUMN)
    population = pa.table({_ROW_ID_COLUMN: population_indices})
    successor = "t.successor" if mode == "overlap" else "NULL::BIGINT"
    with (
        state.register_relation(ordered) as timeline_relation,
        state.register_relation(tagged) as working_relation,
        state.register_relation(population) as population_relation,
    ):
        sql = (
            f'SELECT t."row" AS mutated, {successor} AS successor'
            f" FROM {timeline_relation} AS t"
            f' JOIN {working_relation} AS a ON a."{_ROW_ID_COLUMN}" = t."row"'
            f' LEFT JOIN {working_relation} AS b ON b."{_ROW_ID_COLUMN}" = t.successor'
            f' WHERE t."row" IN (SELECT "{_ROW_ID_COLUMN}" FROM {population_relation})'
            f' AND a."left_sim_time" IS NOT NULL AND {_UNIT_PREDICATES[mode]}'
            f" ORDER BY t.{_ORDINAL_COLUMN}"
        )
        parameters = {"slice_at": slice_at} if mode == "overlap" else None
        return state.connection.execute(sql, parameters).fetch_arrow_table()


_TOUCHED_COLUMNS: dict[str, tuple[str, ...]] = {
    "overlap": ("left_sim_time",),
    "gap": ("left_sim_time",),
    "left_before_join": ("joined_sim_time", "left_sim_time"),
}
"""The timing column(s) each mode's rewrite touches -- overlap/gap change only
left_sim_time; left_before_join swaps both (DD § Invariants introduced #1)."""

_DEFECT_CLASSES: dict[str, str] = {
    "overlap": "overlapping_interval",
    "gap": "interval_gap",
    "left_before_join": "inverted_interval",
}


class _Mutation(NamedTuple):
    """One performed timing rewrite: the pooled table it belongs to, its
    unit's row position in that table's unit population, and the mutated
    row's content before and after."""

    table_idx: int
    row_pos: int
    pre_row: dict[str, object]
    post_row: dict[str, object]


def _unit_population(
    state: "CorruptState",
    population: TablePopulation,
    mode: str,
    fork_path: str,
    slice_at: int,
) -> tuple[TablePopulation, pa.Int64Array]:
    """One resolved table's mode units as a population, over its full working
    table (fork-narrowed adjacency) and its where-narrowed physical indices.

    Each unit's row is its mutated row: the population's content is those
    rows, in canonical unit order, so a row-unit pool draws over the units
    and a placement weight derivation runs over their content (DD §
    Placement: a pair unit takes its earlier row's weight; a single-row unit
    its own).

    Args:
        state: The run's working set, whose connection runs the statement.
        population: The table's fork- and where-narrowed population.
        mode: One of "overlap", "gap", "left_before_join".
        fork_path: The sole branch's fork_path.
        slice_at: The sole branch's slice boundary.

    Returns:
        The unit population, and each unit's successor physical index
        (parallel to its rows; NULL outside `overlap`).
    """
    data = population.working_table.data
    units = interval_units(
        state,
        mode,
        member_timelines(state, data, fork_path),
        data,
        population.physical_indices,
        slice_at,
    )
    mutated = units.column("mutated").combine_chunks()
    unit_population = TablePopulation(
        table_name=population.table_name,
        working_table=population.working_table,
        content=data.take(mutated),
        physical_indices=mutated,
        history_value_type=population.history_value_type,
    )
    return unit_population, units.column("successor").combine_chunks()


def _resolve_mutation(
    mode: str,
    table_idx: int,
    row_pos: int,
    working_table: "WorkingTable",
    mutated_index: int,
    successor_index: int | None,
    slice_at: int,
) -> _Mutation | None:
    """Resolve one drawn unit's rewrite against the operation-start working
    state.

    Returns None for `overlap`'s no-mutation case (the rewrite target already
    equals the row's current value) -- never for `gap` / `left_before_join`,
    whose population filters guarantee a strict change (DD § The no-mutation
    rule).
    """
    pre_row = row_dict(working_table.data, mutated_index)
    post_row = dict(pre_row)
    if mode == "overlap":
        assert successor_index is not None
        b_row = row_dict(working_table.data, successor_index)
        b_joined = b_row["joined_sim_time"]
        b_left = b_row["left_sim_time"]
        assert isinstance(b_joined, int)
        b_end = b_left if b_left is not None else slice_at
        assert isinstance(b_end, int)
        new_left = b_joined + (b_end - b_joined) // 2
        if new_left == pre_row["left_sim_time"]:
            return None
        post_row["left_sim_time"] = new_left
    elif mode == "gap":
        joined = pre_row["joined_sim_time"]
        left = pre_row["left_sim_time"]
        assert isinstance(joined, int)
        assert isinstance(left, int)
        post_row["left_sim_time"] = joined + (left - joined) // 2
    else:
        assert mode == "left_before_join"
        post_row["joined_sim_time"] = pre_row["left_sim_time"]
        post_row["left_sim_time"] = pre_row["joined_sim_time"]
    return _Mutation(table_idx, row_pos, pre_row, post_row)


def _written_cells(
    mode: str, table_count: int, mutations: "Sequence[_Mutation]"
) -> list[dict[tuple[int, str], object]]:
    """Each unit population's `{(row_pos, column): value}` timing writes --
    the cells `write_back_written_cells` splices in. A table with no counted
    mutation writes nothing (left untouched)."""
    written: list[dict[tuple[int, str], object]] = [{} for _ in range(table_count)]
    for mutation in mutations:
        for column in _TOUCHED_COLUMNS[mode]:
            written[mutation.table_idx][(mutation.row_pos, column)] = mutation.post_row[
                column
            ]
    return written


def _location(
    mutation: _Mutation, mode: str, table_name: str, spec: "TableSpec"
) -> "RowLocator | CellLocator":
    """A counted mutation's locator, built from its operation-start row --
    the row's identity (`fork_path`, `record_id`, `join_index`), which no mode
    writes: `left_before_join` at row granularity, `overlap` / `gap` at cell
    granularity on `left_sim_time` (DD § Defects, locators, and impact)."""
    if mode == "left_before_join":
        return row_locator(table_name, "membership", spec, mutation.pre_row)
    return cell_locator(
        table_name, "membership", spec, mutation.pre_row, "left_sim_time"
    )


class DistortIntervalsCorrupter:
    """Corrupter for `kind: distort_intervals` -- rewrites sampled membership
    intervals' timing boundaries: overlap an adjacent pair, open a coverage
    gap, or invert joined/left."""

    def apply(
        self,
        state: "CorruptState",
        operation: "CorruptOperation",
        rule: str,
        rng: "random.Random",
        fork_path: str,
        sidecar: "Sidecar",
    ) -> AppliedOperation:
        """Apply one distort_intervals operation to the working set, in place.

        Resolves member timelines and the mode's unit population over the
        current working membership tables (fork-narrowed; `where` decides
        unit membership, never adjacency), pools units in canonical table
        order, draws from `rng` (placement setup then unit draw; the mode
        step draws nothing), rewrites the drawn units' timing cells as one
        simultaneous set resolved against the operation-start state, and
        returns the applied operation with one DefectDraft per counted unit
        (`overlapping_interval` / `interval_gap` → cell locator on
        `left_sim_time`; `inverted_interval` → row locator; each locator built
        from the operation-start row's identity), carrying a CellAct per
        timing cell the unit's rewrite wrote.

        See also `docs/architecture/corrupters.md` § distort_intervals: modes,
        populations, and rewrites, § Placement: weights over units.

        Args:
            state: The shared working set; the touched entries are replaced.
            operation: The `DistortIntervals` config model.
            rule: The label stamped on each DefectDraft.
            rng: The operation's deterministic RNG sub-stream.
            fork_path: The sole branch's fork_path.
            sidecar: The source sidecar -- `slice_at` (the open-interval
                boundary for `overlap`) and immutable table metadata; current
                schema is read from `WorkingTable.spec`.

        Returns:
            The applied operation: units selected vs affected (the
            no-mutation rule may drop `overlap` units), one draft per counted
            unit, and the operation-start content of every written table.

        Raises:
            CorruptError: A resolved working table lacks a structural
                membership column -- an engine-invariant breach, not a config
                error.
        """
        assert isinstance(operation, DistortIntervals)
        table_names = resolve_target_tables(operation.target, sidecar)
        populations = resolve_pooled_populations(
            state, table_names, fork_path, operation.target.where, sidecar
        )
        slice_at = branch_slice_at(sidecar, fork_path)
        unit_populations: list[TablePopulation] = []
        successors: list[pa.Int64Array] = []
        for population in populations:
            unit_population, unit_successors = _unit_population(
                state, population, operation.mode, fork_path, slice_at
            )
            unit_populations.append(unit_population)
            successors.append(unit_successors)

        drawn = draw_pooled_rows(
            state,
            PooledRows(tuple(unit_populations), tuple(True for _ in unit_populations)),
            operation.placement,
            operation.amount,
            rng,
        )
        units_selected = len(drawn)
        if not drawn:
            return AppliedOperation(
                kind="distort_intervals",
                tables=tuple(table_names),
                units_selected=0,
                units_affected=0,
                drafts=(),
                before={},
            )

        mutations: list[_Mutation] = []
        for table_idx, row_pos in drawn:
            unit_population = unit_populations[table_idx]
            successor_index = successors[table_idx][row_pos].as_py()
            mutation = _resolve_mutation(
                operation.mode,
                table_idx,
                row_pos,
                unit_population.working_table,
                unit_population.physical_row(row_pos),
                successor_index,
                slice_at,
            )
            if mutation is not None:
                mutations.append(mutation)

        if not mutations:
            return AppliedOperation(
                kind="distort_intervals",
                tables=tuple(table_names),
                units_selected=units_selected,
                units_affected=0,
                drafts=(),
                before={},
            )

        written_by_table = _written_cells(
            operation.mode, len(unit_populations), mutations
        )
        before = write_back_cells(state, unit_populations, written_by_table)

        drafts = tuple(
            DefectDraft(
                defect_class=_DEFECT_CLASSES[operation.mode],
                rule=rule,
                location=_location(
                    mutation,
                    operation.mode,
                    populations[mutation.table_idx].table_name,
                    populations[mutation.table_idx].working_table.spec,
                ),
                acts=written_cell_acts(
                    unit_populations[mutation.table_idx],
                    written_by_table[mutation.table_idx],
                    mutation.row_pos,
                    _TOUCHED_COLUMNS[operation.mode],
                ),
            )
            for mutation in mutations
        )

        return AppliedOperation(
            kind="distort_intervals",
            tables=tuple(table_names),
            units_selected=units_selected,
            units_affected=len(mutations),
            drafts=drafts,
            before=before,
        )
