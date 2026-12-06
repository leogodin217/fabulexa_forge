"""`mispoint_reference`: referential mis-pointing over a sampled set of
reference cells -- rewrite each selected cell's id to a wrong-but-real donor
drawn from the same target table, so the cell keeps resolving (green RI) while
pointing at the wrong row.

See `docs/architecture/corrupters.md` § What each operation breaks, and the
impact it declares (`mispoint_reference`: its four filters, donor pool, draw and
impact), § Reference pairs: one edge, two encodings for the population
filters, donor-pool resolution, RNG discipline, and impact rule this handler
implements. Structurally a
`dangle_reference` sibling (filters 1-3 verbatim); the membership-id-column
test the two share lives in `_impact.py` as `is_membership_id_column`.
`_resolve_target_kind_and_id` below is this module's own -- it pairs the
target kind with the cell's current id, which `dangle_reference`'s
`_resolve_target_kind` does not need.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from functools import partial
from operator import methodcaller
from typing import TYPE_CHECKING, NamedTuple

import pyarrow as pa

from fabulexa_forge._sql import render_typed_literal
from fabulexa_forge.config.models import MispointReference
from fabulexa_forge.corrupters.manifest import DefectRecord
from fabulexa_forge.corrupters.operations._impact import (
    PooledCells,
    branch_slice_at,
    cell_locator,
    draw_eligible_units,
    is_membership_id_column,
    membership_partner_column,
    placement_populations,
    property_name_for_prop_column,
    records_reference_sibling,
    resolve_c6_anchor,
    resolve_pooled_populations,
    row_category_for_table,
    row_dict,
    series_round_trip_fails,
    write_back_written_cells,
)
from fabulexa_forge.corrupters.selection import (
    derive_row_weights,
    match_column_entries,
    resolve_target_tables,
)
from fabulexa_forge.corrupters.state import OperationOutcome
from fabulexa_forge.corrupters.validate import is_reference_column
from fabulexa_forge.errors import CorruptError

if TYPE_CHECKING:
    import random
    from collections.abc import Iterator

    from fabulexa_forge.config.models import CorruptOperation
    from fabulexa_forge.corrupters.manifest import ImpactCode
    from fabulexa_forge.corrupters.state import CorruptState
    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar, TableSpec


def _resolve_target_kind_and_id(
    column: str, col_spec: "ColumnSpec", content: "pa.Table", row_pos: int
) -> tuple[str, str] | None:
    """Population filters (1)+(2), paired with the cell's current stored id.

    Args:
        column: The reference column's current name.
        col_spec: The column's current ColumnSpec.
        content: The canonically-ordered population content.
        row_pos: The row's 0-based canonical-order position.

    Returns:
        `(target_kind, current_id)`, or None when population-filtered: the
        id itself is NULL (filter 1), or -- for a membership id column --
        its partner `member__<f>__kind` is also NULL (filter 2).
    """
    id_value = content.column(column)[row_pos].as_py()
    if id_value is None:
        return None
    assert isinstance(id_value, str)
    if is_membership_id_column(column):
        partner = membership_partner_column(column)
        kind_value = content.column(partner)[row_pos].as_py()
        if kind_value is None:
            return None
        assert isinstance(kind_value, str)
        return kind_value, id_value
    assert col_spec.references is not None
    return col_spec.references, id_value


_AS_PY = methodcaller("as_py")
"""An Arrow scalar's Python value -- the `bisect` key over an Arrow array."""


_DONOR_POSITION_COLUMN = "__donor_position__"


@dataclass(frozen=True)
class DonorUniverse:
    """One target kind's donor universe, held in Arrow: every distinct
    `record_id` of the working `records__<kind>` table on `fork_path`,
    ascending, and (for the constrained mode) each one's creation time."""

    donors: pa.Table
    """One row per distinct record id, ascending by `id`: `id`, its
    0-based position, and (constrained mode only) `created`, the id's
    minimum `created_sim_time` among its rows on `fork_path`."""
    created_ascending: pa.Array | None
    """The `created` column, sorted ascending; None for the unconstrained
    mode."""
    id_type: str
    """The `record_id` column's declared type, for typed id literals."""


def load_donor_universe(
    state: "CorruptState", fork_path: str, target_kind: str, constrained: bool
) -> DonorUniverse:
    """Read one target kind's donor universe from the working set.

    Args:
        state: The shared working set, as of the operation's start.
        fork_path: The sole branch's fork_path; the donor universe and
            creation times read only rows carrying it. (Single-branch stage:
            every working row does, so the narrowing is definitionally a
            no-op -- stated so the contract says what the values mean.)
        target_kind: The resolved target records kind.
        constrained: Whether to read creation times (the
            `created_after_reference` mode).

    Returns:
        The kind's donor universe.

    Raises:
        CorruptError: `records__<target_kind>` is absent from the working
            set -- an engine-invariant breach (filter 3 excludes such cells
            before this resolver runs), not a config error.
    """
    table_name = f"records__{target_kind}"
    working = state.tables.get(table_name)
    if working is None:
        raise CorruptError(
            f"load_donor_universe: working set carries no {table_name!r} table"
        )
    column_types = {col.name: col.type for col in working.spec.columns}
    fork_literal = render_typed_literal(fork_path, column_types["fork_path"])
    created_select = ', min("created_sim_time") AS created' if constrained else ""
    with state.register_relation(working.data) as relation:
        sql = (
            f'SELECT "record_id" AS id{created_select} FROM {relation}'
            f' WHERE "fork_path" = {fork_literal} GROUP BY "record_id"'
        )
        donors = state.connection.execute(sql).fetch_arrow_table().sort_by("id")
    donors = donors.append_column(
        _DONOR_POSITION_COLUMN, pa.array(range(donors.num_rows), type=pa.int64())
    )
    created_ascending = donors.column("created").sort() if constrained else None
    return DonorUniverse(
        donors=donors,
        created_ascending=created_ascending,
        id_type=column_types["record_id"],
    )


def _universe_position(universe: DonorUniverse, record_id: str) -> int | None:
    """`record_id`'s position in the universe's ascending ids, or None when
    absent."""
    ids = universe.donors.column("id")
    position = bisect_left(ids, record_id, key=_AS_PY)
    if position < len(ids) and ids[position].as_py() == record_id:
        return position
    return None


def donor_pool_size(
    universe: DonorUniverse, current_id: str, minimum_created_sim_time: int | None
) -> int:
    """The size of one reference cell's donor pool, by binary search over the
    universe -- `len(resolve_donor_pool(...))` without building the pool.

    Args:
        universe: The cell's target kind's donor universe.
        current_id: The cell's current stored id (excluded from the pool).
        minimum_created_sim_time: None for the unconstrained mode; otherwise
            the cell's write anchor -- an exclusive lower bound on donor
            creation time.

    Returns:
        The number of donors the cell's pool holds.
    """
    position = _universe_position(universe, current_id)
    if minimum_created_sim_time is None:
        donor_count: int = universe.donors.num_rows
        return donor_count - (position is not None)
    created_ascending = universe.created_ascending
    assert created_ascending is not None
    created_after = len(created_ascending) - bisect_right(
        created_ascending, minimum_created_sim_time, key=_AS_PY
    )
    current_counted = (
        position is not None
        and universe.donors.column("created")[position].as_py()
        > minimum_created_sim_time
    )
    return created_after - current_counted


def resolve_donor_pool(
    state: "CorruptState",
    universe: DonorUniverse,
    current_id: str,
    minimum_created_sim_time: int | None,
) -> pa.Array:
    """The sorted donor pool for one reference cell.

    The universe's ids, excluding `current_id`, optionally restricted to
    donors whose creation time is strictly greater than
    `minimum_created_sim_time`. Lexicographically ascending -- the seeded
    donor draw indexes this order.

    Args:
        state: The run's working set, whose connection runs the filter.
        universe: The cell's target kind's donor universe.
        current_id: The cell's current stored id (excluded from the pool).
        minimum_created_sim_time: None for the unconstrained mode; otherwise
            the cell's write anchor -- an exclusive lower bound on donor
            creation time.

    Returns:
        The sorted donor ids, as an Arrow array; empty when no donor
        qualifies (the cell is then population-filtered, never an error).
    """
    predicate = f'"id" <> {render_typed_literal(current_id, universe.id_type)}'
    if minimum_created_sim_time is not None:
        predicate += f' AND "created" > {minimum_created_sim_time:d}'
    with state.register_relation(universe.donors) as relation:
        sql = (
            f'SELECT "id" FROM {relation} WHERE {predicate}'
            f' ORDER BY "{_DONOR_POSITION_COLUMN}"'
        )
        pool = state.connection.execute(sql).fetch_arrow_table()
    return pool.column("id").combine_chunks()


def donor_record_index(state: "CorruptState", kind: str, donor_id: str) -> int:
    """The donor's `record_index`, read from the same operation-start working
    state `load_donor_universe` read the donors from -- the sibling
    `ref_index__` cell's co-point value.

    Args:
        state: The shared working set; no table this operation writes has
            been written back yet, so this read sees the operation-start
            state regardless of self-reference.
        kind: The donor's records kind.
        donor_id: The donor's `record_id`, as drawn from the donor pool.

    Returns:
        The donor row's `record_index`.

    Raises:
        CorruptError: `records__<kind>` is absent from the working set, or
            carries no row for `donor_id` -- an engine-invariant breach (the
            donor was drawn from this same table), not a config error.
    """
    working = state.tables.get(f"records__{kind}")
    if working is None:
        raise CorruptError(
            f"donor_record_index: working set carries no records__{kind} table"
        )
    data = working.data
    record_ids = data.column("record_id")
    record_indices = data.column("record_index")
    for i in range(data.num_rows):
        if record_ids[i].as_py() == donor_id:
            value = record_indices[i].as_py()
            assert isinstance(value, int)
            return value
    raise CorruptError(
        f"donor_record_index: no row for donor {donor_id!r} in records__{kind}"
    )


def _row_sim_time(row: dict[str, object], key: str) -> int:
    """A contract-pinned lifecycle `sim_time` column's value from `row`.

    Args:
        row: The referencing row (canonical population content).
        key: The lifecycle column's name (`joined_sim_time` or
            `last_mutation_sim_time`).

    Returns:
        The column's value.

    Raises:
        CorruptError: `row` carries no `key` column -- an engine-invariant
            breach (the base contract pins this column on every row of its
            category), not a config error.
    """
    if key not in row:
        raise CorruptError(
            f"resolve_reference_write_anchor: row missing contract-pinned"
            f" column {key!r}"
        )
    value = row[key]
    assert isinstance(value, int)
    return value


def resolve_reference_write_anchor(
    state: "CorruptState",
    fork_path: str,
    slice_at: int,
    table_spec: "TableSpec",
    column_spec: "ColumnSpec",
    row: dict[str, object],
) -> int:
    """An upper bound on the sim_time at which this reference cell was written.

    Membership id column: the row's `joined_sim_time`. Records `prop__`
    reference on a `record_kind`-bearing table, `history_tracked`, with a
    resolvable C6 anchor in the working history (`resolve_c6_anchor`
    non-None): that anchor's sim_time -- the exact write time of the current
    value. Any other records reference (untracked, no `record_kind`, no
    series, or empty C6 view): the row's `last_mutation_sim_time` -- no
    property write postdates it, so the point-in-time label stays sound.

    Args:
        state: The shared working set, as of the operation's start.
        fork_path: The sole branch's fork_path.
        slice_at: The sole branch's slice_at (sidecar-sourced).
        table_spec: The referencing table's current working spec.
        column_spec: The reference column's current ColumnSpec.
        row: The referencing row (canonical population content).

    Returns:
        The write anchor in sim_time ns.

    Raises:
        CorruptError: The tracked-reference path -- the only path that reads
            `history` -- finds the working history table absent from the
            state, or a contract-pinned lifecycle column is missing from
            `row` -- engine-invariant breaches, not config errors. The
            membership and `last_mutation_sim_time` fallback paths never
            read `history` and cannot raise the first.
    """
    if is_membership_id_column(column_spec.name):
        return _row_sim_time(row, "joined_sim_time")

    if table_spec.record_kind is not None and column_spec.history_tracked:
        history_working = state.tables.get("history")
        if history_working is None:
            raise CorruptError(
                "resolve_reference_write_anchor: working set carries no 'history' table"
            )
        record_id = row["record_id"]
        assert isinstance(record_id, str)
        anchor = resolve_c6_anchor(
            history_working.data,
            fork_path,
            slice_at,
            table_spec.record_kind,
            property_name_for_prop_column(column_spec.name),
            record_id,
        )
        if anchor is not None:
            return anchor[0]

    return _row_sim_time(row, "last_mutation_sim_time")


def mispoint_impact(
    state: "CorruptState",
    column: str,
    col_spec: "ColumnSpec",
    table_spec: "TableSpec",
    fork_path: str,
    slice_at: int,
    record_id: str,
) -> tuple["ImpactCode", ...]:
    """The impact rule for one mis-pointed reference cell.

    A membership `member__<f>__id` declares ("beyond-c1-c12",) -- the donor
    resolves by construction. A records `prop__` reference declares ("C6",)
    iff the column is history_tracked, the table has a record_kind, and
    `series_round_trip_fails` holds on the post-write state (the
    actual-divergence stance); ("beyond-c1-c12",) otherwise.

    Args:
        state: The shared working set, after this operation's write-back.
        column: The reference column's current name.
        col_spec: The column's current ColumnSpec.
        table_spec: The referencing table's current working spec.
        fork_path: The sole branch's fork_path.
        slice_at: The sole branch's slice_at (sidecar-sourced).
        record_id: The referencing row's record_id.

    Returns:
        The normalized impact tuple -- ("C6",) or ("beyond-c1-c12",).

    Raises:
        CorruptError: The records tracked path consults
            `series_round_trip_fails` and the working history table is
            absent from the state -- an engine-invariant breach, not a
            config error. The membership path never reads `history` and
            cannot raise.
    """
    if is_membership_id_column(column):
        return ("beyond-c1-c12",)
    if (
        col_spec.history_tracked
        and table_spec.record_kind is not None
        and series_round_trip_fails(
            state,
            fork_path,
            slice_at,
            table_spec.record_kind,
            property_name_for_prop_column(column),
            record_id,
        )
    ):
        return ("C6",)
    return ("beyond-c1-c12",)


class _EligibleCell(NamedTuple):
    """One eligible cell unit: its pool position, its target kind, its
    current stored id and its donor-creation bound (None unconstrained)."""

    table_idx: int
    row_pos: int
    column: str
    target_kind: str
    current_id: str
    minimum_created_sim_time: int | None


def _eligible_cells(
    state: "CorruptState",
    pool: PooledCells,
    universes: dict[str, DonorUniverse],
    fork_path: str,
    slice_at: int,
    constrained: bool,
) -> "Iterator[_EligibleCell]":
    """The pool's eligible cell units in canonical table -> row -> column
    order (§ Selection is faithful).

    Population filters (1)+(2) via `_resolve_target_kind_and_id`, (3): the
    target `records__<kind>` table present in the working set, (4): the
    cell's donor pool non-empty -- sized by `donor_pool_size` against the
    kind's universe, loaded once per kind into `universes` and never built
    per cell.
    """
    for unit in range(len(pool)):
        table_idx, row_pos, column = pool.locate(unit)
        population = pool.populations[table_idx]
        col_spec = next(
            col for col in population.working_table.spec.columns if col.name == column
        )
        resolved = _resolve_target_kind_and_id(
            column, col_spec, population.content, row_pos
        )
        if resolved is None:
            continue
        target_kind, current_id = resolved
        if f"records__{target_kind}" not in state.tables:
            continue
        minimum_created_sim_time: int | None = None
        if constrained:
            minimum_created_sim_time = resolve_reference_write_anchor(
                state,
                fork_path,
                slice_at,
                population.working_table.spec,
                col_spec,
                row_dict(population.content, row_pos),
            )
        if target_kind not in universes:
            universes[target_kind] = load_donor_universe(
                state, fork_path, target_kind, constrained
            )
        universe = universes[target_kind]
        if donor_pool_size(universe, current_id, minimum_created_sim_time) == 0:
            continue
        yield _EligibleCell(
            table_idx,
            row_pos,
            column,
            target_kind,
            current_id,
            minimum_created_sim_time,
        )


class _Mispoint(NamedTuple):
    """One performed cell rewrite: which resolved table, its column, its
    pre-write row content (for the locator/record_id), and its drawn donor."""

    table_idx: int
    column: str
    row: dict[str, object]
    donor: str


class MispointReferenceCorrupter:
    """Corrupter for `kind: mispoint_reference` -- rewrites reference ids to
    wrong-but-real target ids drawn from a per-cell donor pool."""

    def apply(
        self,
        state: "CorruptState",
        operation: "CorruptOperation",
        rule: str,
        rng: "random.Random",
        fork_path: str,
        sidecar: "Sidecar",
    ) -> OperationOutcome:
        """Apply one mispoint_reference operation to the working set.

        Resolves the pooled reference-cell population (four filters), draws
        units (uniform or placed), draws one donor per selected unit, writes
        the donors back, and declares one DefectRecord per unit with the
        post-write impact rule.

        Args:
            state: The shared working set; mutated in place.
            operation: The validated MispointReference model.
            rule: The defect `rule` label ("name" or "mispoint_reference#<i>").
            rng: The operation's seeded RNG sub-stream.
            fork_path: The sole branch's fork_path.
            sidecar: The source sidecar (selector resolution; slice_at).

        Returns:
            OperationOutcome with kind "mispoint_reference",
            units_affected == units_selected == len(defects).

        Raises:
            CorruptError: An engine-invariant breach (absent working
                history, missing contract-pinned columns) -- never a
                data-dependent empty population, which is a no-op.
        """
        assert isinstance(operation, MispointReference)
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
                            if is_reference_column(col)
                        ],
                    )
                )
                for population in populations
            ),
        )
        slice_at = branch_slice_at(sidecar, fork_path)
        constrained = operation.constraint is not None
        universes: dict[str, DonorUniverse] = {}
        row_weights = (
            derive_row_weights(
                state, operation.placement, placement_populations(populations), rng
            )
            if operation.placement is not None
            else None
        )
        drawn = draw_eligible_units(
            partial(
                _eligible_cells,
                state,
                pool,
                universes,
                fork_path,
                slice_at,
                constrained,
            ),
            row_weights,
            operation.amount,
            rng,
        )
        units_selected = len(drawn)

        written_by_table: list[dict[tuple[int, str], object]] = [
            {} for _ in populations
        ]
        mispoints: list[_Mispoint] = []
        for cell in drawn:
            population = populations[cell.table_idx]
            columns_by_name = {
                col.name: col for col in population.working_table.spec.columns
            }
            written = written_by_table[cell.table_idx]
            # Slot (3): one donor draw per selected unit, ascending
            # selected-unit order, indexing the unit's sorted donor pool.
            donor_pool = resolve_donor_pool(
                state,
                universes[cell.target_kind],
                cell.current_id,
                cell.minimum_created_sim_time,
            )
            donor = donor_pool[rng.randrange(len(donor_pool))].as_py()
            assert isinstance(donor, str)

            written[(cell.row_pos, cell.column)] = donor
            sibling = records_reference_sibling(
                cell.column, columns_by_name[cell.column]
            )
            if sibling is not None:
                written[(cell.row_pos, sibling)] = donor_record_index(
                    state, cell.target_kind, donor
                )

            row = row_dict(population.content, cell.row_pos)
            mispoints.append(_Mispoint(cell.table_idx, cell.column, row, donor))

        write_back_written_cells(state, populations, written_by_table)

        defect_class = (
            "point_in_time_dangling_reference"
            if constrained
            else "mispointed_reference"
        )
        defects: list[DefectRecord] = []
        for mispoint in mispoints:
            population = populations[mispoint.table_idx]
            table_spec = population.working_table.spec
            columns_by_name = {col.name: col for col in table_spec.columns}
            record_id = mispoint.row["record_id"]
            assert isinstance(record_id, str)
            impact = mispoint_impact(
                state,
                mispoint.column,
                columns_by_name[mispoint.column],
                table_spec,
                fork_path,
                slice_at,
                record_id,
            )
            row_category = row_category_for_table(table_spec)
            defects.append(
                DefectRecord.model_validate(
                    {
                        "class": defect_class,
                        "rule": rule,
                        "impact": impact,
                        "location": cell_locator(
                            population.table_name,
                            row_category,
                            table_spec,
                            mispoint.row,
                            mispoint.column,
                        ),
                    }
                )
            )

        return OperationOutcome(
            kind="mispoint_reference",
            tables=tuple(table_names),
            units_selected=units_selected,
            units_affected=len(defects),
            defects=tuple(defects),
        )
