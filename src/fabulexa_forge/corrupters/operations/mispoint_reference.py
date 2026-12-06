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
from fabulexa_forge.corrupters.mirrors import (
    latest_rows_by_record,
    record_series,
    round_trip_failures,
    series_anchors,
    series_key_set,
    series_table,
)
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
    resolve_pooled_populations,
    row_category_for_table,
    row_dict,
    with_ordinal_column,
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
    from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence

    from fabulexa_forge.config.models import CorruptOperation
    from fabulexa_forge.corrupters.manifest import ImpactCode
    from fabulexa_forge.corrupters.operations._impact import (
        SeriesKey,
        TablePopulation,
    )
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


def _position_among(ids: "pa.Array | pa.ChunkedArray", record_id: str) -> int | None:
    """`record_id`'s position in the ascending `ids`, or None when absent."""
    position = bisect_left(ids, record_id, key=_AS_PY)
    if position < len(ids) and ids[position].as_py() == record_id:
        return position
    return None


def donor_pool_size(
    universe: DonorUniverse, current_id: str, minimum_created_sim_time: int | None
) -> int:
    """The size of one reference cell's donor pool, by binary search over the
    universe, without building the pool (`donor_at` indexes it).

    Args:
        universe: The cell's target kind's donor universe.
        current_id: The cell's current stored id (excluded from the pool).
        minimum_created_sim_time: None for the unconstrained mode; otherwise
            the cell's write anchor -- an exclusive lower bound on donor
            creation time.

    Returns:
        The number of donors the cell's pool holds.
    """
    position = _position_among(universe.donors.column("id"), current_id)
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


def donor_at(
    universe: DonorUniverse,
    current_id: str,
    minimum_created_sim_time: int | None,
    ordinal: int,
) -> str:
    """The donor at `ordinal` in one reference cell's sorted donor pool.

    The pool is the universe's ids, excluding `current_id`, optionally
    restricted to donors whose creation time is strictly greater than
    `minimum_created_sim_time`; lexicographically ascending -- the seeded
    donor draw indexes this order. Resolved in Arrow, no statement: the
    unconstrained pool is the universe itself, the constrained one a filter
    of it; `current_id` is skipped by position.

    Args:
        universe: The cell's target kind's donor universe.
        current_id: The cell's current stored id (excluded from the pool).
        minimum_created_sim_time: None for the unconstrained mode; otherwise
            the cell's write anchor -- an exclusive lower bound on donor
            creation time.
        ordinal: The donor's 0-based position in the pool, below
            `donor_pool_size(universe, current_id, minimum_created_sim_time)`.

    Returns:
        The donor id.
    """
    ids = universe.donors.column("id")
    if minimum_created_sim_time is not None:
        created = universe.donors.column("created").to_numpy()
        ids = ids.filter(pa.array(created > minimum_created_sim_time))
    position = _position_among(ids, current_id)
    if position is not None and ordinal >= position:
        ordinal += 1
    donor = ids[ordinal].as_py()
    assert isinstance(donor, str)
    return donor


def donor_record_indices(
    state: "CorruptState", kind: str, donor_ids: "Collection[str]"
) -> dict[str, int]:
    """Each donor's `record_index`, read from the same operation-start working
    state `load_donor_universe` read the donors from -- the sibling
    `ref_index__` cell's co-point value. One statement: each donor's first
    `records__<kind>` row in physical order.

    Args:
        state: The shared working set; no table this operation writes has
            been written back yet, so this read sees the operation-start
            state regardless of self-reference.
        kind: The donors' records kind.
        donor_ids: The donors' `record_id`s, as drawn from donor pools.

    Returns:
        `{donor_id: record_index}` for every donor of `donor_ids`.

    Raises:
        CorruptError: `records__<kind>` is absent from the working set, or
            carries no row for some donor -- an engine-invariant breach (each
            donor was drawn from this same table), not a config error.
    """
    working = state.tables.get(f"records__{kind}")
    if working is None:
        raise CorruptError(
            f"donor_record_indices: working set carries no records__{kind} table"
        )
    tagged = with_ordinal_column(working.data, _DONOR_POSITION_COLUMN)
    ids = pa.table({"id": pa.array(sorted(donor_ids), type=pa.string())})
    with (
        state.register_relation(tagged) as relation,
        state.register_relation(ids) as ids_relation,
    ):
        sql = (
            f'SELECT "record_id", arg_min("record_index", "{_DONOR_POSITION_COLUMN}")'
            f' FROM {relation} WHERE "record_id" IN (SELECT "id" FROM {ids_relation})'
            ' GROUP BY "record_id"'
        )
        indices: dict[str, int] = dict(state.connection.execute(sql).fetchall())
    missing = sorted(set(donor_ids) - indices.keys())
    if missing:
        raise CorruptError(
            f"donor_record_indices: no row for donor(s) {missing!r} in records__{kind}"
        )
    return indices


_LIFECYCLE_COLUMNS = ("joined_sim_time", "last_mutation_sim_time")
"""The contract-pinned lifecycle columns a write anchor falls back to."""


def _lifecycle_cells(content: pa.Table, row_pos: int) -> dict[str, object]:
    """One population row's `_LIFECYCLE_COLUMNS` cells, those its table
    carries -- all `resolve_reference_write_anchor` reads of the row."""
    return {
        name: content.column(name)[row_pos].as_py()
        for name in _LIFECYCLE_COLUMNS
        if name in content.schema.names
    }


def _row_sim_time(row: "Mapping[str, object]", key: str) -> int:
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


def is_tracked_reference(table_spec: "TableSpec", column_spec: "ColumnSpec") -> bool:
    """Whether a reference column's cells have a `history` series: a records
    `prop__` reference, `history_tracked`, on a `record_kind`-bearing table
    -- never a membership `member__<f>__id`."""
    return (
        not is_membership_id_column(column_spec.name)
        and table_spec.record_kind is not None
        and bool(column_spec.history_tracked)
    )


def _pooled_column_specs(pool: PooledCells) -> "Iterator[tuple[int, ColumnSpec]]":
    """Each pooled `(table_index, column spec)`, canonical pool order."""
    for table_idx, (population, columns) in enumerate(
        zip(pool.populations, pool.columns)
    ):
        specs = {col.name: col for col in population.working_table.spec.columns}
        for column in columns:
            yield table_idx, specs[column]


def tracked_reference_anchors(
    state: "CorruptState", pool: PooledCells, fork_path: str, slice_at: int
) -> dict[tuple[int, str], pa.Array]:
    """The C6 anchor sim_time of every pooled tracked reference cell's series,
    as of the operation's start -- one `series_anchors` call for the whole
    pool, never one scan per cell.

    Args:
        state: The shared working set, as of the operation's start.
        pool: The operation's pooled reference cells.
        fork_path: The sole branch's fork_path.
        slice_at: The sole branch's slice_at (sidecar-sourced).

    Returns:
        For each pooled `(table_index, column)` that `is_tracked_reference`
        and has rows, the anchor sim_times aligned to the population's rows
        (NULL for a row whose series has no row at or before slice_at). Empty
        when the working set carries no `history` table.
    """
    history_working = state.tables.get("history")
    if history_working is None:
        return {}
    tracked: list[tuple[int, str, str, str]] = []
    for table_idx, col_spec in _pooled_column_specs(pool):
        population = pool.populations[table_idx]
        kind = population.working_table.spec.record_kind
        if (
            is_tracked_reference(population.working_table.spec, col_spec)
            and population.content.num_rows > 0
        ):
            assert kind is not None
            tracked.append(
                (
                    table_idx,
                    col_spec.name,
                    kind,
                    property_name_for_prop_column(col_spec.name),
                )
            )
    if not tracked:
        return {}
    record_ids = {
        table_idx: pool.populations[table_idx].content.column("record_id")
        for table_idx, _column, _kind, _property in tracked
    }
    anchors = series_anchors(
        state.connection,
        history_working.data,
        fork_path,
        slice_at,
        pa.concat_tables(
            record_series(kind, property_name, record_ids[table_idx])
            for table_idx, _column, kind, property_name in tracked
        ),
    )
    return {
        (table_idx, column): latest_rows_by_record(
            anchors, kind, property_name, record_ids[table_idx]
        )
        .column("sim_time")
        .combine_chunks()
        for table_idx, column, kind, property_name in tracked
    }


def resolve_reference_write_anchor(
    column_spec: "ColumnSpec", row: "Mapping[str, object]", tracked_anchor: int | None
) -> int:
    """An upper bound on the sim_time at which this reference cell was written.

    Membership id column: the row's `joined_sim_time`. A tracked records
    reference (`is_tracked_reference`) whose series has a C6 anchor
    (`tracked_anchor`, from `tracked_reference_anchors`): that anchor's
    sim_time -- the exact write time of the current value. Any other records
    reference (untracked, no `record_kind`, or empty C6 view): the row's
    `last_mutation_sim_time` -- no property write postdates it, so the
    point-in-time label stays sound.

    Args:
        column_spec: The reference column's current ColumnSpec.
        row: The referencing row's cells (canonical population content), at
            minimum its lifecycle columns.
        tracked_anchor: The cell's series' C6 anchor sim_time, or None when
            the cell is not a tracked reference or its C6 view is empty.

    Returns:
        The write anchor in sim_time ns.

    Raises:
        CorruptError: A contract-pinned lifecycle column is missing from
            `row` -- an engine-invariant breach, not a config error.
    """
    if is_membership_id_column(column_spec.name):
        return _row_sim_time(row, "joined_sim_time")
    if tracked_anchor is not None:
        return tracked_anchor
    return _row_sim_time(row, "last_mutation_sim_time")


def mispoint_impact(
    column: str,
    col_spec: "ColumnSpec",
    table_spec: "TableSpec",
    round_trip_fails: bool,
) -> tuple["ImpactCode", ...]:
    """The impact rule for one mis-pointed reference cell.

    A membership `member__<f>__id` declares ("beyond-c1-c12",) -- the donor
    resolves by construction. A records `prop__` reference declares ("C6",)
    iff the column is history_tracked, the table has a record_kind, and its
    series' C6 round-trip fails on the post-write state (the
    actual-divergence stance); ("beyond-c1-c12",) otherwise.

    Args:
        column: The reference column's current name.
        col_spec: The column's current ColumnSpec.
        table_spec: The referencing table's current working spec.
        round_trip_fails: Whether the cell's series fails C6's round-trip on
            the post-write state (`round_trip_failures`).

    Returns:
        The normalized impact tuple -- ("C6",) or ("beyond-c1-c12",).
    """
    if is_membership_id_column(column):
        return ("beyond-c1-c12",)
    if (
        col_spec.history_tracked
        and table_spec.record_kind is not None
        and round_trip_fails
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
    anchors: "Mapping[tuple[int, str], pa.Array] | None",
) -> "Iterator[_EligibleCell]":
    """The pool's eligible cell units in canonical table -> row -> column
    order (§ Selection is faithful).

    Population filters (1)+(2) via `_resolve_target_kind_and_id`, (3): the
    target `records__<kind>` table present in the working set, (4): the
    cell's donor pool non-empty -- sized by `donor_pool_size` against the
    kind's universe, loaded once per kind into `universes` and never built
    per cell.

    `anchors` is `tracked_reference_anchors`' answer in the constrained mode
    (each cell's write anchor bounds its donors), None in the unconstrained.

    Raises:
        CorruptError: A constrained tracked reference cell is eligible but
            the working set carries no `history` table -- an engine-invariant
            breach, not a config error.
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
        if anchors is not None:
            tracked_anchor: int | None = None
            if is_tracked_reference(population.working_table.spec, col_spec):
                if (table_idx, column) not in anchors:
                    raise CorruptError(
                        "mispoint_reference: working set carries no 'history' table"
                    )
                tracked_anchor = anchors[(table_idx, column)][row_pos].as_py()
            minimum_created_sim_time = resolve_reference_write_anchor(
                col_spec, _lifecycle_cells(population.content, row_pos), tracked_anchor
            )
        if target_kind not in universes:
            universes[target_kind] = load_donor_universe(
                state, fork_path, target_kind, anchors is not None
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
    """One drawn cell rewrite: its pool position, its target kind and its
    drawn donor."""

    table_idx: int
    row_pos: int
    column: str
    target_kind: str
    donor: str


def _draw_donors(
    drawn: "Iterable[_EligibleCell]",
    universes: "Mapping[str, DonorUniverse]",
    rng: "random.Random",
) -> list[_Mispoint]:
    """Slot (3): one donor draw per selected unit, ascending selected-unit
    order, indexing the unit's sorted donor pool (sized by
    `donor_pool_size`, read by `donor_at`)."""
    mispoints: list[_Mispoint] = []
    for cell in drawn:
        universe = universes[cell.target_kind]
        size = donor_pool_size(universe, cell.current_id, cell.minimum_created_sim_time)
        donor = donor_at(
            universe,
            cell.current_id,
            cell.minimum_created_sim_time,
            rng.randrange(size),
        )
        mispoints.append(
            _Mispoint(
                cell.table_idx, cell.row_pos, cell.column, cell.target_kind, donor
            )
        )
    return mispoints


def _write_mispoints(
    state: "CorruptState",
    populations: "Sequence[TablePopulation]",
    mispoints: "Sequence[_Mispoint]",
) -> None:
    """Write each mispoint's donor -- and, for a records reference, its
    sibling `ref_index__` cell the donor's `record_index` (one
    `donor_record_indices` statement per target kind) -- back into
    `state.tables`."""
    donors_by_kind: dict[str, set[str]] = {}
    written_by_table: list[dict[tuple[int, str], object]] = [{} for _ in populations]
    for mispoint in mispoints:
        written_by_table[mispoint.table_idx][(mispoint.row_pos, mispoint.column)] = (
            mispoint.donor
        )
        if _sibling(populations, mispoint) is not None:
            donors_by_kind.setdefault(mispoint.target_kind, set()).add(mispoint.donor)
    record_indices = {
        kind: donor_record_indices(state, kind, donors)
        for kind, donors in sorted(donors_by_kind.items())
    }
    for mispoint in mispoints:
        sibling = _sibling(populations, mispoint)
        if sibling is not None:
            written_by_table[mispoint.table_idx][(mispoint.row_pos, sibling)] = (
                record_indices[mispoint.target_kind][mispoint.donor]
            )
    write_back_written_cells(state, populations, written_by_table)


def _column_spec(
    populations: "Sequence[TablePopulation]", mispoint: _Mispoint
) -> "ColumnSpec":
    """The mispointed column's current ColumnSpec."""
    spec = populations[mispoint.table_idx].working_table.spec
    return next(col for col in spec.columns if col.name == mispoint.column)


def _sibling(
    populations: "Sequence[TablePopulation]", mispoint: _Mispoint
) -> str | None:
    """The mispointed cell's `ref_index__` sibling column, or None."""
    return records_reference_sibling(
        mispoint.column, _column_spec(populations, mispoint)
    )


def _tracked_series(
    populations: "Sequence[TablePopulation]", mispoint: _Mispoint
) -> "SeriesKey | None":
    """The mispointed cell's `(kind, property, record_id)` series when its
    column `is_tracked_reference`, else None."""
    population = populations[mispoint.table_idx]
    table_spec = population.working_table.spec
    if not is_tracked_reference(table_spec, _column_spec(populations, mispoint)):
        return None
    assert table_spec.record_kind is not None
    record_id = population.content.column("record_id")[mispoint.row_pos].as_py()
    assert isinstance(record_id, str)
    return (
        table_spec.record_kind,
        property_name_for_prop_column(mispoint.column),
        record_id,
    )


def _round_trip_broken(
    state: "CorruptState",
    populations: "Sequence[TablePopulation]",
    mispoints: "Sequence[_Mispoint]",
    fork_path: str,
    slice_at: int,
) -> set["SeriesKey"]:
    """The tracked mispointed cells' series whose C6 round-trip fails on the
    post-write state -- one `round_trip_failures` call.

    Raises:
        CorruptError: A tracked cell was mispointed but the working set
            carries no `history` table -- an engine-invariant breach.
    """
    keys = {
        key
        for mispoint in mispoints
        if (key := _tracked_series(populations, mispoint)) is not None
    }
    if not keys:
        return set()
    return series_key_set(
        round_trip_failures(
            state.connection, state, fork_path, slice_at, series_table(sorted(keys))
        )
    )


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
                (
                    tracked_reference_anchors(state, pool, fork_path, slice_at)
                    if constrained
                    else None
                ),
            ),
            row_weights,
            operation.amount,
            rng,
        )
        units_selected = len(drawn)

        mispoints = _draw_donors(drawn, universes, rng)
        _write_mispoints(state, populations, mispoints)

        defect_class = (
            "point_in_time_dangling_reference"
            if constrained
            else "mispointed_reference"
        )
        round_trip_fails = _round_trip_broken(
            state, populations, mispoints, fork_path, slice_at
        )
        defects: list[DefectRecord] = []
        for mispoint in mispoints:
            population = populations[mispoint.table_idx]
            table_spec = population.working_table.spec
            row = row_dict(population.content, mispoint.row_pos)
            impact = mispoint_impact(
                mispoint.column,
                _column_spec(populations, mispoint),
                table_spec,
                _tracked_series(populations, mispoint) in round_trip_fails,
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
                            row,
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
