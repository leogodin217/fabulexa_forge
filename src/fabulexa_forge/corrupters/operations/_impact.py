"""Shared working-state helpers used by every operation handler.

Canonical-order population resolution paired with each row's physical index
(so a handler can mutate the exact working row it selected), pooled
multi-table population resolution and the positional unit pools (canonical
table order for the sampling handlers), the shared additive delta-draw
primitive, RowRef/locator construction from a working row, history-series
lookup (whether a records `prop__` has a tracked series in the working
`history` table), C7 group-shape recognition (`member__<f>__kind`/`__id`
pairs, `deactivated_at`), pinned-id membership, and the C6-mirror oracle
(anchor resolution, round-trip evaluation, series-unit enumeration) family C's
three handlers share. See
`docs/architecture/corrupters.md` § What each operation breaks, and the impact it
declares, § Locators, `RowRef`, and `impact`, § The pooled population and unit
enumeration, and § Family-C's impact rule: mirroring C6.
"""

from __future__ import annotations

from dataclasses import dataclass
from operator import itemgetter
from typing import TYPE_CHECKING, TypeVar

import pyarrow as pa

from fabulexa_forge._sql import render_typed_literal
from fabulexa_forge.corrupters.manifest import (
    CellLocator,
    ColumnLocator,
    RowLocator,
    RowRef,
)
from fabulexa_forge.corrupters.selection import (
    build_canonical_order_clause,
    build_predicate_clause,
    derive_row_weights,
    draw_sample,
    draw_weighted_sample,
)
from fabulexa_forge.corrupters.state import WorkingTable
from fabulexa_forge.errors import CorruptError
from fabulexa_forge.reader.conformance import _ROUND_TRIPPABLE_TYPES, to_csv_text
from fabulexa_forge.reader.records_columns import ref_index_sibling

if TYPE_CHECKING:
    import random
    from collections.abc import Callable, Collection, Iterable, Mapping, Sequence

    from fabulexa_forge.config.models import Amount, Distribution, Placement
    from fabulexa_forge.corrupters.manifest import ImpactCode, RowCategory
    from fabulexa_forge.corrupters.state import CorruptState
    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar, TableSpec

    _PooledUnit = tuple[int, int, *tuple[object, ...]]
    """A pooled unit's shape: `(table_index, row_pos)`, optionally followed by
    `column` (cell units) and each operation's own per-unit fields
    (`dangle_reference`'s and `mispoint_reference`'s eligible units) --
    `unit_row_weights` only ever looks at the leading pair."""

_EligibleUnit = TypeVar("_EligibleUnit", bound="_PooledUnit")

_ROW_ID_COLUMN = "__rowid__"

_ROW_REF_KEYS: dict[str, tuple[str, ...]] = {
    "records": ("fork_path", "record_id"),
    "history": ("fork_path", "kind", "record_id", "property", "sim_time"),
    "membership": ("fork_path", "record_id", "joined_sim_time"),
}

_HISTORY_CONTRACT_COLUMNS: tuple[str, ...] = (
    *_ROW_REF_KEYS["history"],
    "value",
)
"""The six contract-pinned `history` columns (base-format.md § history)."""

SeriesKey = tuple[str, str, str]
"""A series' `(kind, property, record_id)` identity triple -- the parameter
order `resolve_c6_anchor` / `series_round_trip_fails` take, so a key unpacks
directly into either call. Shared by `drop_events` and `shift_sim_time`."""

PairKey = tuple[str, str]
"""A `(kind, property)` pair identity -- C11's converse grain, coarser than
`SeriesKey` (no `record_id`). Shared by `drop_events`' emptied-series clause."""


def is_round_trippable_type(type_string: str) -> bool:
    """Whether `type_string` names a C6 round-trippable column type.

    The one normalization every C6-mirroring gate shares — `.upper().strip()`
    against `_ROUND_TRIPPABLE_TYPES`, exactly the real `_check_c6`'s own
    comparison. A `schema_drift` retype stores the author's raw type literal
    verbatim on the working spec, so incidental whitespace must not change
    the verdict.

    Args:
        type_string: A DuckDB type literal, as carried on a ColumnSpec or an
            author's `retype_to` value.

    Returns:
        True iff the normalized type is one C6 round-trips.
    """
    return type_string.upper().strip() in _ROUND_TRIPPABLE_TYPES


def series_key(row: "Mapping[str, object]") -> SeriesKey:
    """A history row's series identity, for anchor/round-trip/timeline lookups."""
    kind = row["kind"]
    property_name = row["property"]
    record_id = row["record_id"]
    assert isinstance(kind, str)
    assert isinstance(property_name, str)
    assert isinstance(record_id, str)
    return (kind, property_name, record_id)


def draw_delta(distribution: "Distribution", rng: "random.Random") -> float:
    """One additive perturbation delta, drawn per `distribution`'s shape.

    Shared by `duplicate_rows`' near-duplicate jitter and `shift_sim_time`'s
    `offset` shift -- `Distribution`'s two consumers (design doc §
    Affected Subsystems).

    Args:
        distribution: The delta's shape (`uniform` or `normal`).
        rng: The operation's deterministic RNG sub-stream.

    Returns:
        One raw delta draw, in `distribution`'s units.
    """
    if distribution.shape == "uniform":
        assert distribution.low is not None and distribution.high is not None
        return rng.uniform(distribution.low, distribution.high)
    assert distribution.mean is not None and distribution.stddev is not None
    return rng.gauss(distribution.mean, distribution.stddev)


def row_category_for_table(spec: "TableSpec") -> "RowCategory":
    """The RowRef category `spec`'s rows use.

    Args:
        spec: The table's current (evolving) TableSpec.

    Returns:
        "records" / "membership" for those categories; "history" for a
        `fixed`-category table (the base contract's sole fixed-category table).
    """
    if spec.category == "records":
        return "records"
    if spec.category == "membership":
        return "membership"
    return "history"


def with_ordinal_column(table: pa.Table, name: str) -> pa.Table:
    """`table` with column `name` appended, holding each row's 0-based
    position -- the physical-index tag a statement carries through its
    filters and sorts. Built in Arrow, never as a Python list.

    Args:
        table: The Arrow table to tag.
        name: The appended column's name.

    Returns:
        `table` plus the BIGINT ordinal column.
    """
    return table.append_column(name, pa.array(range(table.num_rows), type=pa.int64()))


def resolve_population_with_indices(
    state: "CorruptState",
    working_table: "WorkingTable",
    fork_path: str,
    where: "Mapping[str, str] | None",
) -> tuple[pa.Table, pa.Int64Array]:
    """Resolve the current, filtered population in canonical content order,
    paired with each row's physical index into `working_table.data`.

    Registers the working table's *current* Arrow (tagged with a synthetic
    row-id column) on the run's working connection and evaluates the
    fork_path + `where` predicate and the canonical ORDER BY there, exactly as
    `selection.resolve_population` does — but also returns the physical row
    index of each population row, so a handler can mutate the exact working
    row it selected rather than a byte-identical tie.

    Args:
        state: The run's working set, whose connection runs the statement.
        working_table: The table to select over, as currently mutated.
        fork_path: The sole branch's fork_path from the single-branch guard.
        where: The equality row filter, or None for all rows on fork_path.

    Returns:
        The filtered, canonically-ordered population content (matching
        `resolve_population`'s columns exactly), and the parallel Arrow array
        of each row's 0-based physical index into `working_table.data`.
    """
    tagged = with_ordinal_column(working_table.data, _ROW_ID_COLUMN)
    predicate_clause = build_predicate_clause(working_table, fork_path, where)
    order_clause = build_canonical_order_clause(working_table)
    with state.register_relation(tagged) as relation:
        sql = f"SELECT * FROM {relation} {predicate_clause} {order_clause}"
        result = state.connection.execute(sql).fetch_arrow_table()
    indices = result.column(_ROW_ID_COLUMN).combine_chunks()
    content = result.drop_columns([_ROW_ID_COLUMN])
    return content, indices


def series_timeline(
    state: "CorruptState",
    history_table: "WorkingTable",
    fork_path: str,
    kind: str,
    record_id: str,
    property_name: str,
) -> tuple[pa.Table, pa.Int64Array]:
    """A series' full timeline -- ordered by sim_time ascending, ties by
    canonical content order -- and each row's physical index into
    `history_table.data`. Narrowed to `fork_path` and the series triple only,
    never by `target.where` (timeline locality is series-scoped, per § The
    impact rule). Shared by `freeze_series` and `shift_sim_time`.

    Args:
        state: The run's working set, whose connection runs the statement.
        history_table: The working `history` table, as of the operation's
            start.
        fork_path: The sole branch's fork_path.
        kind: The series' record kind.
        record_id: The series' record id.
        property_name: The series' property.

    Returns:
        The timeline content and each row's physical index into
        `history_table.data`, both in timeline order.
    """
    where = {"kind": kind, "record_id": record_id, "property": property_name}
    return resolve_population_with_indices(state, history_table, fork_path, where)


@dataclass(frozen=True)
class TablePopulation:
    """One resolved table's canonically-ordered, filtered population.

    Pairs `resolve_population_with_indices`' result with the table name and
    working table it came from, so pooled unit enumeration and per-table
    write-back can address the resolved set by index.
    """

    table_name: str
    """The resolved table's name, as `resolve_target_tables` returned it."""
    working_table: "WorkingTable"
    """The table's working state as of this operation's start."""
    content: pa.Table
    """The table's filtered, canonically-ordered population content."""
    physical_indices: pa.Int64Array
    """`content`'s rows' physical indices into `working_table.data`; never a
    Python list."""

    def physical_row(self, row_pos: int) -> int:
        """The physical index into `working_table.data` of population row
        `row_pos`."""
        physical: int = self.physical_indices[row_pos].as_py()
        return physical


def resolve_pooled_populations(
    state: "CorruptState",
    table_names: "Sequence[str]",
    fork_path: str,
    where: "Mapping[str, str] | None",
) -> list[TablePopulation]:
    """Resolve one filtered, canonically-ordered population per resolved table.

    Args:
        state: The engine's current working set.
        table_names: The operation's resolved table names, canonical
            (lexicographic) order.
        fork_path: The sole branch's fork_path from the single-branch guard.
        where: The operation's target.where, or None for all rows.

    A table missing one of `where`'s keys contributes zero units (§ The pooled
    population and unit enumeration): it is never queried (a `where` key
    absent from a table's schema would fail the equality predicate, not
    silently pass), so its population is the empty table of its own schema.

    Returns:
        One `TablePopulation` per `table_names` entry, in the same order.
    """
    populations: list[TablePopulation] = []
    for name in table_names:
        working_table = state.tables[name]
        column_names = {col.name for col in working_table.spec.columns}
        if where is not None and not set(where).issubset(column_names):
            content = working_table.data.schema.empty_table()
            physical_indices = pa.array([], type=pa.int64())
        else:
            content, physical_indices = resolve_population_with_indices(
                state, working_table, fork_path, where
            )
        populations.append(
            TablePopulation(name, working_table, content, physical_indices)
        )
    return populations


@dataclass(frozen=True)
class PooledCells:
    """Cell units in canonical table -> row -> column order, addressed by
    arithmetic over per-table population sizes and resolved-column counts --
    never a list of the units themselves."""

    populations: tuple[TablePopulation, ...]
    """The operation's resolved-table populations, canonical table order."""
    columns: tuple[tuple[str, ...], ...]
    """Each population's matched columns, parallel to `populations`, in
    resolved-column order."""

    def __len__(self) -> int:
        """The pooled unit count, N."""
        return sum(
            population.content.num_rows * len(columns)
            for population, columns in zip(self.populations, self.columns)
        )

    def locate(self, unit: int) -> tuple[int, int, str]:
        """`(table_index, row_pos, column)` of pooled cell unit `unit`.

        Raises:
            IndexError: `unit` is not below `len(self)`.
        """
        offset = unit
        for table_idx, (population, columns) in enumerate(
            zip(self.populations, self.columns)
        ):
            size = population.content.num_rows * len(columns)
            if offset < size:
                row_pos, column_pos = divmod(offset, len(columns))
                return table_idx, row_pos, columns[column_pos]
            offset -= size
        raise IndexError(f"cell unit {unit} is outside the pool")


@dataclass(frozen=True)
class PooledRows:
    """Row units in canonical table -> row order over the included tables,
    addressed by arithmetic over per-table population sizes."""

    populations: tuple[TablePopulation, ...]
    """The operation's resolved-table populations, canonical table order."""
    included: tuple[bool, ...]
    """Whether each population contributes row units, parallel to
    `populations`."""

    def __len__(self) -> int:
        """The pooled unit count, N."""
        return sum(
            population.content.num_rows
            for population, included in zip(self.populations, self.included)
            if included
        )

    def locate(self, unit: int) -> tuple[int, int]:
        """`(table_index, row_pos)` of pooled row unit `unit`.

        Raises:
            IndexError: `unit` is not below `len(self)`.
        """
        offset = unit
        for table_idx, (population, included) in enumerate(
            zip(self.populations, self.included)
        ):
            if not included:
                continue
            if offset < population.content.num_rows:
                return table_idx, offset
            offset -= population.content.num_rows
        raise IndexError(f"row unit {unit} is outside the pool")


@dataclass(frozen=True)
class PooledSeries:
    """`freeze_series`' series units, distinct `(kind, record_id, property)`
    in canonical order, held as one Arrow table."""

    series: pa.Table
    """One row per series unit: `kind`, `record_id`, `property`."""

    def __len__(self) -> int:
        """The pooled unit count, N."""
        rows: int = self.series.num_rows
        return rows

    def locate(self, unit: int) -> tuple[str, str, str]:
        """`(kind, record_id, property)` of series unit `unit`."""
        kind = self.series.column("kind")[unit].as_py()
        record_id = self.series.column("record_id")[unit].as_py()
        property_name = self.series.column("property")[unit].as_py()
        assert isinstance(kind, str)
        assert isinstance(record_id, str)
        assert isinstance(property_name, str)
        return kind, record_id, property_name


def splice_cells(
    values: pa.ChunkedArray, cells: "Sequence[tuple[int, object]]"
) -> pa.Array:
    """`values` with each `(physical_row, value)` of `cells` (ascending
    physical row) written in, every other value carried as it is.

    Args:
        values: One working column.
        cells: The values to write, by physical row, ascending.

    Returns:
        The rewritten column, one contiguous Arrow array of `values`' type.
    """
    pieces: list[pa.Array] = []
    start = 0
    for physical_row, value in cells:
        pieces.extend(values.slice(start, physical_row - start).chunks)
        pieces.append(pa.array([value], type=values.type))
        start = physical_row + 1
    pieces.extend(values.slice(start).chunks)
    return pa.chunked_array(pieces, type=values.type).combine_chunks()


def write_back_written_cells(
    state: "CorruptState",
    populations: "Sequence[TablePopulation]",
    written_by_table: "Sequence[Mapping[tuple[int, str], object]]",
) -> None:
    """Write each population's written cells back into `state.tables`.

    Each written column is rebuilt in Arrow: the written cells' values replace
    the column's values at their physical rows, spliced between zero-copy
    slices of the column that carry every other value as it is.

    Args:
        state: The engine's current working set, mutated in place.
        populations: The operation's resolved-table populations, canonical
            table order.
        written_by_table: Each population's `{(row_pos, column): value}`
            writes, parallel to `populations`. A table with no writes is left
            untouched.
    """
    for population, written in zip(populations, written_by_table):
        if not written:
            continue
        new_data = population.working_table.data
        for column in dict.fromkeys(column for _row_pos, column in written):
            cells = sorted(
                (
                    (population.physical_row(row_pos), value)
                    for (row_pos, written_column), value in written.items()
                    if written_column == column
                ),
                key=itemgetter(0),
            )
            field_index = new_data.schema.get_field_index(column)
            new_data = new_data.set_column(
                field_index,
                column,
                splice_cells(new_data.column(field_index), cells),
            )
        state.tables[population.table_name] = WorkingTable(
            spec=population.working_table.spec, data=new_data
        )


def without_physical_rows(data: pa.Table, physical_rows: "Iterable[int]") -> pa.Table:
    """`data` with the rows at `physical_rows` removed, every other row kept in
    physical order.

    Built from zero-copy slices of `data` between the removed rows, so no
    Python object per kept row is ever made.

    Args:
        data: One working table's Arrow content.
        physical_rows: The physical indices to remove; repeats allowed.

    Returns:
        The surviving rows, one contiguous chunk per column.
    """
    pieces: list[pa.Table] = []
    start = 0
    for physical_row in sorted(set(physical_rows)):
        pieces.append(data.slice(start, physical_row - start))
        start = physical_row + 1
    pieces.append(data.slice(start))
    return pa.concat_tables(pieces).combine_chunks()


def draw_pooled_rows(
    state: "CorruptState",
    pool: PooledRows,
    placement: "Placement | None",
    amount: "Amount",
    rng: "random.Random",
) -> list[tuple[int, int]]:
    """Draw row units from `pool`, uniform or placed.

    A placed draw first derives every population's row weights (consuming
    `rng` before the unit draw) and weighs each pooled unit by its row's
    weight -- one float per unit, Decision 2's one allowed per-unit list.

    Args:
        state: The run's working set, whose connection evaluates placement.
        pool: The operation's row units.
        placement: The operation's placement config, or None for a uniform
            draw.
        amount: The quantity rule (rate or count).
        rng: The operation's RNG sub-stream.

    Returns:
        Each drawn unit's `(table_index, row_pos)`, ascending unit order.
    """
    if placement is None:
        drawn = draw_sample(len(pool), amount, rng)
    else:
        row_weights = derive_row_weights(
            state, placement, placement_populations(pool.populations), rng
        )
        weights = [
            weight
            for included, table_weights in zip(pool.included, row_weights)
            if included
            for weight in table_weights
        ]
        drawn = draw_weighted_sample(weights, amount, rng)
    return [pool.locate(unit) for unit in sorted(drawn)]


def placement_populations(
    populations: "Sequence[TablePopulation]",
) -> list[tuple[WorkingTable, pa.Table]]:
    """Adapt resolved-table populations to `derive_row_weights`' pair form.

    Args:
        populations: The operation's resolved-table populations, canonical
            table order.

    Returns:
        Each population's `(working_table, content)` pair, parallel order —
        `derive_row_weights`' `populations` parameter shape.
    """
    return [
        (population.working_table, population.content) for population in populations
    ]


def unit_row_weights(
    units: "Iterable[_PooledUnit]",
    row_weights: "Sequence[Sequence[float]]",
) -> list[float]:
    """Expand per-table, per-row placement weights to one weight per pooled unit.

    A cell unit inherits its row's weight (§ Placement: weights over units,
    normative): the weight looks only at each unit's leading
    `(table_index, row_pos)` pair, so cell units, row units, and
    `dangle_reference`'s `(table_index, row_pos, column, target_kind)`
    eligible units all share this one expansion.

    Args:
        units: The pooled units in canonical order (a pool's `locate` over
            its indices, or a filtered pass over them); each entry's first two
            elements are `(table_index, row_pos)`.
        row_weights: `derive_row_weights`' result — one weight list per
            resolved table, each parallel to that table's population rows.

    Returns:
        One weight per unit, parallel to `units`.
    """
    return [row_weights[table_idx][row_pos] for table_idx, row_pos, *_ in units]


def draw_eligible_units(
    eligible_units: "Callable[[], Iterable[_EligibleUnit]]",
    row_weights: "Sequence[Sequence[float]] | None",
    amount: "Amount",
    rng: "random.Random",
) -> list[_EligibleUnit]:
    """Draw over a filtered pool without holding the filtered units.

    One pass over `eligible_units()` counts them (uniform) or weighs them
    (placed); the draw picks ordinals among them exactly as a draw over the
    list of them would; a second pass keeps the drawn ones. Python memory is
    O(selected), plus one weight per eligible unit for a placed draw.

    Args:
        eligible_units: Produces the eligible units in canonical pooled order;
            called twice, yielding the same units each time.
        row_weights: `derive_row_weights`' result for a placed draw (already
            drawn from `rng`), or None for a uniform draw.
        amount: The quantity rule (rate or count).
        rng: The operation's RNG sub-stream.

    Returns:
        The drawn units, ascending eligible-ordinal order.
    """
    if row_weights is None:
        drawn = draw_sample(sum(1 for _ in eligible_units()), amount, rng)
    else:
        weights = unit_row_weights(eligible_units(), row_weights)
        drawn = draw_weighted_sample(weights, amount, rng)
    chosen = frozenset(drawn)
    return [unit for ordinal, unit in enumerate(eligible_units()) if ordinal in chosen]


def current_value(
    content: pa.Table,
    written: "Mapping[tuple[int, str], object]",
    row_pos: int,
    column: str,
) -> object:
    """A column's value as of this point in one operation's apply pass.

    The value this pass already wrote at `(row_pos, column)` if any (so a
    later cell in the same operation sees an earlier rewrite in the same row),
    else the population cell. Shared by `null_cells` and `mutate_cells`.

    Args:
        content: The table's filtered, canonically-ordered population content.
        written: The cells this pass wrote to this table so far, keyed by
            `(row_pos, column)` -- O(selected), never a whole column.
        row_pos: The cell's canonical-order row position in `content`.
        column: The cell's column.

    Returns:
        The column's current value at this cell.
    """
    if (row_pos, column) in written:
        return written[(row_pos, column)]
    return content.column(column)[row_pos].as_py()


def row_dict(content: "pa.Table", row_pos: int) -> dict[str, object]:
    """One canonical-order row of `content`, as a `{column: value}` dict.

    Args:
        content: A population table (from `resolve_population_with_indices`).
        row_pos: The row's 0-based canonical-order position.

    Returns:
        A dict mapping every column of `content` to its value at `row_pos`.
    """
    return {
        name: content.column(name)[row_pos].as_py() for name in content.schema.names
    }


def build_row_ref(
    category: "RowCategory", spec: "TableSpec", row: "Mapping[str, object]"
) -> RowRef:
    """Build a `RowRef` for `row`'s structural identity prefix.

    Args:
        category: The row-identity scheme ("records" / "history" / "membership").
        spec: The table's current (evolving) TableSpec, for each key column's
            DuckDB type (the C6 text codec is type-directed).
        row: The row's `{column: value}` content, at minimum covering the
            category's identity-prefix columns.

    Returns:
        A RowRef carrying the category's fixed identity prefix, codec-rendered.
    """
    columns_by_name = {col.name: col for col in spec.columns}
    keys = tuple(
        (name, to_csv_text(row[name], columns_by_name[name].type))
        for name in _ROW_REF_KEYS[category]
    )
    return RowRef(category=category, keys=keys)


def cell_locator(
    table: str,
    category: "RowCategory",
    spec: "TableSpec",
    row: "Mapping[str, object]",
    column: str,
) -> CellLocator:
    """Build a `CellLocator` naming `column` on `row` of `table`."""
    return CellLocator(
        kind="cell", table=table, row=build_row_ref(category, spec, row), column=column
    )


def row_locator(
    table: str, category: "RowCategory", spec: "TableSpec", row: "Mapping[str, object]"
) -> RowLocator:
    """Build a `RowLocator` naming `row` of `table`."""
    return RowLocator(kind="row", table=table, row=build_row_ref(category, spec, row))


def column_locator(table: str, column: str) -> ColumnLocator:
    """Build a `ColumnLocator` naming `column` of `table` (no `RowRef`)."""
    return ColumnLocator(kind="column", table=table, column=column)


def is_membership_ref_column(name: str) -> bool:
    """Whether `name` is one half of a membership reference pair
    (`member__<f>__kind` / `member__<f>__id`)."""
    return name.startswith("member__") and (
        name.endswith("__kind") or name.endswith("__id")
    )


def is_membership_id_column(column: str) -> bool:
    """Whether `column` is a membership `member__<f>__id` reference column.

    Shared by `dangle_reference` and `mispoint_reference` -- both operations'
    population filters (1)+(2) and impact rules branch on this same test.
    """
    return column.startswith("member__") and column.endswith("__id")


def membership_partner_column(name: str) -> str:
    """The other half of `name`'s `member__<f>__kind` / `member__<f>__id` pair.

    Args:
        name: A `member__<f>__kind` or `member__<f>__id` column name.

    Returns:
        The partner column name.

    Raises:
        ValueError: `name` is neither a `__kind` nor a `__id` member column.
    """
    if name.endswith("__kind"):
        return name[: -len("__kind")] + "__id"
    if name.endswith("__id"):
        return name[: -len("__id")] + "__kind"
    raise ValueError(f"{name!r} is not a member__<f>__kind/__id column")


def records_reference_sibling(column: str, col_spec: "ColumnSpec") -> str | None:
    """The `ref_index__<name>` sibling column for a records reference
    `prop__` cell -- the pair-write target `null_cells`, `dangle_reference`,
    and `mispoint_reference` share whenever they rewrite a reference cell (an
    operation that rewrites a reference rewrites the edge, not a column).

    Args:
        column: The reference column's current name.
        col_spec: The column's current ColumnSpec.

    Returns:
        The paired `ref_index__<name>` column name when `column` is a
        records `prop__` reference (its `references` is set); None for a
        membership `member__<f>__id` reference or any non-reference column --
        neither carries a `ref_index__` analog.
    """
    if not column.startswith("prop__") or col_spec.references is None:
        return None
    return ref_index_sibling(column)


def column_values_among(
    state: "CorruptState",
    working_table: "WorkingTable",
    column: str,
    candidates: "Collection[str]",
    kind_filter: tuple[str, str] | None = None,
) -> set[str]:
    """The `candidates` some row of `working_table` carries in `column` --
    restricted to rows whose kind column holds the kind, when `kind_filter`
    names them.
    One statement on the working connection; Python memory is O(candidates).

    Args:
        state: The run's working set, whose connection runs the statement.
        working_table: The table to search, as currently mutated.
        column: The id-bearing column.
        candidates: The ids to look for.
        kind_filter: `(kind_column, kind)` narrowing the search to rows of
            one kind, or None for every row.

    Returns:
        The subset of `candidates` present in `column`.
    """
    if not candidates:
        return set()
    kind_clause = ""
    if kind_filter is not None:
        kind_column, kind = kind_filter
        kind_type = next(
            col.type for col in working_table.spec.columns if col.name == kind_column
        )
        kind_clause = f' AND "{kind_column}" = {render_typed_literal(kind, kind_type)}'
    ids = pa.table({"id": pa.array(sorted(candidates), type=pa.string())})
    with (
        state.register_relation(working_table.data) as relation,
        state.register_relation(ids) as ids_relation,
    ):
        sql = (
            f'SELECT DISTINCT "{column}" FROM {relation}'
            f' WHERE "{column}" IN (SELECT "id" FROM {ids_relation}){kind_clause}'
        )
        rows = state.connection.execute(sql).fetchall()
    return {row[0] for row in rows}


def membership_referenced_ids(
    state: "CorruptState", kind: str, ids: "Collection[str]"
) -> set[str]:
    """The `ids` that some non-NULL membership member pair `(kind, id)`
    carries, across every working membership-category table.

    Shared by `delete_rows` (the wake's C10 membership-reference test) and
    `insert_rows` (the id universe's membership-reference contribution). A
    `__kind` column whose partner `__id` column is absent from the table's
    current schema contributes nothing.

    Args:
        state: The working set, as of the point this is called.
        kind: The member kind the pair's `__kind` half must equal.
        ids: The ids to look for.

    Returns:
        The subset of `ids` some working membership row references as `kind`.
    """
    found: set[str] = set()
    for working_table in state.tables.values():
        if working_table.spec.category != "membership":
            continue
        column_names = set(working_table.data.schema.names)
        for kind_column in sorted(column_names):
            if not (
                kind_column.startswith("member__") and kind_column.endswith("__kind")
            ):
                continue
            id_column = membership_partner_column(kind_column)
            if id_column not in column_names:
                continue
            found |= column_values_among(
                state, working_table, id_column, ids, (kind_column, kind)
            )
    return found


def is_deactivated_at_column(name: str) -> bool:
    """Whether `name` is the C7-gated records `deactivated_at` column."""
    return name == "deactivated_at"


def property_name_for_prop_column(name: str) -> str:
    """The history `property` value backing a records `prop__<property>` column."""
    return name[len("prop__") :]


def history_series_exists(
    history_data: "pa.Table | None",
    fork_path: str,
    kind: str,
    record_id: str,
    property_name: str,
) -> bool:
    """Whether the working `history` table carries any row for this series.

    Existence only — not bounded by `slice_at` (a handler declares C6 even for
    a series with no history row at or before slice_at; that is a sound
    over-declaration, see § The impact rule).

    Args:
        history_data: The working `history` table's current Arrow, or None
            when the emit carries no `history` table.
        fork_path: The sole branch's fork_path.
        kind: The owning record's kind.
        record_id: The owning record's id.
        property_name: The tracked property name.

    Returns:
        True iff at least one working `history` row matches
        (fork_path, kind, record_id, property).
    """
    if history_data is None or history_data.num_rows == 0:
        return False
    fork_paths = history_data.column("fork_path")
    kinds = history_data.column("kind")
    record_ids = history_data.column("record_id")
    properties = history_data.column("property")
    for i in range(history_data.num_rows):
        if (
            fork_paths[i].as_py() == fork_path
            and kinds[i].as_py() == kind
            and record_ids[i].as_py() == record_id
            and properties[i].as_py() == property_name
        ):
            return True
    return False


def is_pinned_record_id(sidecar: "Sidecar", kind: str, record_id: str) -> bool:
    """Whether `record_id` is one of `kind`'s pinned ids in `sidecar`."""
    return record_id in sidecar.pinned_ids().get(kind, {}).values()


def _require_history_columns(table: pa.Table) -> None:
    """Raise unless `table` carries every contract-pinned `history` column.

    Args:
        table: A `history`-shaped Arrow table.

    Raises:
        CorruptError: `table` lacks one or more of the six contract-pinned
            history columns — an engine-invariant breach, not a config error.
    """
    present = set(table.schema.names)
    missing = [c for c in _HISTORY_CONTRACT_COLUMNS if c not in present]
    if missing:
        raise CorruptError(
            f"history table missing contract-pinned column(s): {', '.join(missing)}"
        )


def resolve_c6_anchor(
    history: pa.Table,
    fork_path: str,
    slice_at: int,
    kind: str,
    property_name: str,
    record_id: str,
) -> tuple[int, str] | None:
    """Resolve the (sim_time, value) pair C6 would select as a series' anchor.

    Mirrors `_check_c6`'s selection exactly: over the given working history
    rows narrowed to `fork_path` and the series triple, restricted to
    `sim_time <= slice_at`, rank by `(sim_time DESC, value DESC)` and return
    the rank-1 row's (sim_time, value) pair. Within a series the other four
    history columns are constant, so the pair is unique even when
    byte-identical duplicate rows tie completely -- which is what makes
    anchor participation (§ The impact rule) content-decidable.

    Args:
        history: A working history Arrow table (pre- or post-mutation state).
        fork_path: The sole branch's fork_path.
        slice_at: The sole branch's slice_at (sidecar-sourced).
        kind: The series' record kind.
        property_name: The series' property.
        record_id: The series' record id.

    Returns:
        The anchor (sim_time, value) pair, or None when the series' C6 view
        is empty (no row at or before slice_at).

    Raises:
        CorruptError: `history` lacks any of the six contract-pinned history
            columns -- an engine-invariant breach, not a config error.
    """
    _require_history_columns(history)
    fork_paths = history.column("fork_path")
    kinds = history.column("kind")
    record_ids = history.column("record_id")
    properties = history.column("property")
    sim_times = history.column("sim_time")
    values = history.column("value")

    best: tuple[int, str] | None = None
    for i in range(history.num_rows):
        if (
            fork_paths[i].as_py() != fork_path
            or kinds[i].as_py() != kind
            or record_ids[i].as_py() != record_id
            or properties[i].as_py() != property_name
        ):
            continue
        sim_time = sim_times[i].as_py()
        if sim_time > slice_at:
            continue
        value = values[i].as_py()
        candidate = (sim_time, value)
        if best is None or candidate > best:
            best = candidate
    return best


def series_round_trip_fails(
    state: "CorruptState",
    fork_path: str,
    slice_at: int,
    kind: str,
    property_name: str,
    record_id: str,
) -> bool:
    """Decide whether C6 would fail this series on the current working state.

    Mirrors `_check_c6` gate-for-gate against the working set: an empty C6
    view, an absent `records__<kind>` working table, an absent or
    non-round-trippable `prop__<property>` column (per the current
    `WorkingTable.spec`, honoring earlier `schema_drift`) cannot fail; a
    missing records row fails; otherwise EVERY records row matching
    (fork_path, record_id) is evaluated — the real check's LEFT JOIN fans the
    anchor out over duplicates (e.g. a `duplicate_rows` conflicting
    duplicate), so one NULL cell or one `to_csv_text(records cell)` mismatch
    (same codec, same `_ROUND_TRIPPABLE_TYPES` gate C6 uses) fails the
    series even when another matching row round-trips.

    Args:
        state: The shared working set, as of after the calling operation.
        fork_path: The sole branch's fork_path.
        slice_at: The sole branch's slice_at (sidecar-sourced).
        kind: The series' record kind.
        property_name: The series' property.
        record_id: The series' record id.

    Returns:
        True iff C6, run on an emit written from this state, would report
        this series as failing.

    Raises:
        CorruptError: The working history table is absent from the state --
            an engine-invariant breach, not a config error.
    """
    history_working = state.tables.get("history")
    if history_working is None:
        raise CorruptError(
            "series_round_trip_fails: working set carries no 'history' table"
        )
    anchor = resolve_c6_anchor(
        history_working.data, fork_path, slice_at, kind, property_name, record_id
    )
    if anchor is None:
        return False

    records_working = state.tables.get(f"records__{kind}")
    if records_working is None:
        return False

    prop_col = f"prop__{property_name}"
    columns_by_name = {col.name: col for col in records_working.spec.columns}
    col_spec = columns_by_name.get(prop_col)
    if col_spec is None:
        return False
    if not is_round_trippable_type(col_spec.type):
        return False

    records_data = records_working.data
    fork_paths = records_data.column("fork_path")
    record_ids = records_data.column("record_id")
    cell_column = records_data.column(prop_col)
    row_found = False
    for i in range(records_data.num_rows):
        if fork_paths[i].as_py() != fork_path or record_ids[i].as_py() != record_id:
            continue
        row_found = True
        cell_value: object = cell_column[i].as_py()
        if cell_value is None:
            return True
        if anchor[1] != to_csv_text(cell_value, col_spec.type):
            return True
    return not row_found


def branch_slice_at(sidecar: "Sidecar", fork_path: str) -> int:
    """The sole branch's `slice_at`, matched by `fork_path`.

    Args:
        sidecar: The source emit's sidecar.
        fork_path: The sole branch's fork_path (single-branch stage).

    Returns:
        That branch's sidecar-declared `slice_at`.
    """
    return next(b.slice_at for b in sidecar.branches() if b.fork_path == fork_path)


def anchor_participant_impact(
    row: "Mapping[str, object]",
    pre_anchor: "tuple[int, str] | None",
    round_trip_fails: bool,
) -> tuple["ImpactCode", ...]:
    """The shared anchor-participant impact rule for one removed history row.

    Used by both `drop_events` (dropped rows) and `freeze_series` (frozen /
    removed tail rows), per § The impact rule (normative). A removed row can
    only satisfy the anchor-participant rule's first disjunct: its (sim_time,
    value) pair equalled its series' anchor *before* this operation. `C6` iff
    that participation holds and the series' C6 round-trip fails on the
    post-operation state; `beyond-c1-c12` otherwise (a mid-series removal, an
    anchor removal whose codec text is unchanged, or a removal that empties
    the series' C6 view entirely).

    Args:
        row: The removed row's `{column: value}` content (at minimum
            `sim_time` and `value`).
        pre_anchor: The series' (sim_time, value) anchor pair *before* this
            operation, or None when the series' C6 view was already empty.
        round_trip_fails: Whether the series' C6 round-trip fails on the
            post-operation working state.

    Returns:
        `("C6",)` when the anchor participated and the round-trip now fails;
        `("beyond-c1-c12",)` otherwise.
    """
    is_anchor_participant = (
        pre_anchor is not None and (row["sim_time"], row["value"]) == pre_anchor
    )
    if is_anchor_participant and round_trip_fails:
        return ("C6",)
    return ("beyond-c1-c12",)


def with_c13(
    base: tuple["ImpactCode", ...], missing_genesis: bool
) -> tuple["ImpactCode", ...]:
    """Fold a C13 genesis break into a base impact tuple.

    C13 is a real conformance code, so it is mutually exclusive with the
    `beyond-c1-c12` sentinel (`_normalize_impact` rejects the mix): when the
    genesis break joins a base that is only the sentinel, C13 replaces it; when it
    joins real codes, C13 is added alongside. A no-op when `missing_genesis` is
    False. Shared by every operation whose C13 impact composes with another code
    (`schema_drift`'s C11, `shift_sim_time` / `drop_events`' C6, and
    `insert_rows`' sentinel-or-C13 base).

    Args:
        base: The operation's non-C13 impact tuple (real codes or the sentinel).
        missing_genesis: Whether the mutation leaves a record without its
            genesis history row (a C13 break).

    Returns:
        `base` unchanged when `missing_genesis` is False; otherwise `base` with
        the sentinel stripped and `"C13"` appended.
    """
    if not missing_genesis:
        return base
    codes: list[ImpactCode] = [c for c in base if c != "beyond-c1-c12"]
    codes.append("C13")
    return tuple(codes)


def kind_has_tracked_genesis_property(records_working: "WorkingTable") -> bool:
    """Whether `records_working`'s kind carries a C13 genesis obligation.

    True iff some `prop__` column is `history_tracked: true` with a
    round-trippable type -- exactly the flagged-column set `_check_c13_genesis`
    iterates. A record of such a kind that carries no `history` row (an
    `insert_rows` phantom) therefore lacks its genesis row for that property, so
    the phantom breaks C13.

    Args:
        records_working: A working records-category table.

    Returns:
        True iff the kind has at least one history_tracked, round-trippable
        `prop__` column.
    """
    return any(
        col.name.startswith("prop__")
        and col.history_tracked is True
        and is_round_trippable_type(col.type)
        for col in records_working.spec.columns
    )


def _record_created_sim_time(
    records_data: pa.Table, fork_path: str, record_id: str
) -> object | None:
    """`record_id`'s `created_sim_time` on `fork_path`, or None when absent.

    Returns None when the table lacks `record_id`/`created_sim_time` -- the same
    guard `_check_c13_genesis` uses to skip (not fail) a table missing the
    genesis-check columns.
    """
    names = set(records_data.schema.names)
    if "record_id" not in names or "created_sim_time" not in names:
        return None
    fork_paths = records_data.column("fork_path")
    record_ids = records_data.column("record_id")
    created = records_data.column("created_sim_time")
    for i in range(records_data.num_rows):
        if fork_paths[i].as_py() == fork_path and record_ids[i].as_py() == record_id:
            value: object = created[i].as_py()
            return value
    return None


def _history_has_genesis_row(
    history_data: "pa.Table | None",
    fork_path: str,
    kind: str,
    record_id: str,
    property_name: str,
    created_sim_time: object,
) -> bool:
    """Whether working `history` carries a row for this series at
    `created_sim_time` -- the genesis-row match `_check_c13_genesis` makes."""
    if history_data is None:
        return False
    fork_paths = history_data.column("fork_path")
    kinds = history_data.column("kind")
    record_ids = history_data.column("record_id")
    properties = history_data.column("property")
    sim_times = history_data.column("sim_time")
    for i in range(history_data.num_rows):
        if (
            fork_paths[i].as_py() == fork_path
            and kinds[i].as_py() == kind
            and record_ids[i].as_py() == record_id
            and properties[i].as_py() == property_name
            and sim_times[i].as_py() == created_sim_time
        ):
            return True
    return False


def series_missing_genesis_row(
    state: "CorruptState",
    fork_path: str,
    kind: str,
    property_name: str,
    record_id: str,
) -> bool:
    """Decide whether C13's genesis clause would fail this series on the working state.

    Mirrors `_check_c13_genesis` for a single (kind, property, record_id): the
    property must be `history_tracked: true` with a round-trippable type (per the
    current `WorkingTable.spec`, honoring earlier `schema_drift`), the record must
    exist (carry a `created_sim_time`), and working `history` must carry no row
    for the series at that `created_sim_time`. An untracked / non-round-trippable
    property, an absent `records__<kind>` table, or a missing records row cannot
    fail (returns False) -- C13's genesis clause does not apply there. Shared by
    `shift_sim_time` and `drop_events`, the operations that move or remove a
    genesis tick (parameter order matches `SeriesKey`, so a key unpacks directly).

    Args:
        state: The shared working set, as of after the calling operation.
        fork_path: The sole branch's fork_path.
        kind: The series' record kind.
        property_name: The series' property.
        record_id: The series' record id.

    Returns:
        True iff C13, run on an emit written from this state, would report this
        record as lacking its genesis history row for `property_name`.
    """
    records_working = state.tables.get(f"records__{kind}")
    if records_working is None:
        return False
    col_spec = next(
        (c for c in records_working.spec.columns if c.name == f"prop__{property_name}"),
        None,
    )
    if col_spec is None or col_spec.history_tracked is not True:
        return False
    if not is_round_trippable_type(col_spec.type):
        return False
    created = _record_created_sim_time(records_working.data, fork_path, record_id)
    if created is None:
        return False
    history_working = state.tables.get("history")
    history_data = history_working.data if history_working is not None else None
    return not _history_has_genesis_row(
        history_data, fork_path, kind, record_id, property_name, created
    )


def records_missing_genesis_for_property(
    history_data: "pa.Table | None",
    records_data: pa.Table,
    fork_path: str,
    kind: str,
    property_name: str,
) -> bool:
    """Whether any record of `kind` lacks its genesis history row for
    `property_name` -- C13's genesis clause over a whole (kind, property).

    Explicit-table form (records + history Arrow, no `state` spec lookup) for
    `schema_drift`, whose rename evolves the spec after this is computed: a
    tracked column renamed to a fresh `prop__<property_name>` has no matching
    history rows (history keeps the old property name), so every record loses its
    genesis -> C13. The caller applies the flagged-column gate (history_tracked +
    round-trippable) before calling.

    Args:
        history_data: The working `history` Arrow, or None.
        records_data: The working records Arrow for `kind` (carries `record_id`
            and `created_sim_time`).
        fork_path: The sole branch's fork_path.
        kind: The record kind.
        property_name: The property name (without its `prop__` prefix).

    Returns:
        True iff at least one `fork_path` record of `kind` has no history row for
        `property_name` at its own `created_sim_time`. False when the records
        table lacks `record_id`/`created_sim_time` -- the guard
        `_check_c13_genesis` uses to skip (not fail) the genesis check.
    """
    names = set(records_data.schema.names)
    if "record_id" not in names or "created_sim_time" not in names:
        return False
    fork_paths = records_data.column("fork_path")
    record_ids = records_data.column("record_id")
    created = records_data.column("created_sim_time")
    for i in range(records_data.num_rows):
        if fork_paths[i].as_py() != fork_path:
            continue
        if not _history_has_genesis_row(
            history_data,
            fork_path,
            kind,
            record_ids[i].as_py(),
            property_name,
            created[i].as_py(),
        ):
            return True
    return False


def history_pair_row_count(
    history_data: pa.Table, kind: str, property_name: str
) -> int:
    """The number of `history` rows for a `(kind, property)` pair.

    Args:
        history_data: A working `history` table's current Arrow.
        kind: The pair's record kind.
        property_name: The pair's property.

    Returns:
        The count of rows matching (kind, property), across every record_id and
        fork_path -- C11's converse grain (no series/fork narrowing).
    """
    kinds = history_data.column("kind")
    properties = history_data.column("property")
    return sum(
        1
        for i in range(history_data.num_rows)
        if kinds[i].as_py() == kind and properties[i].as_py() == property_name
    )


def c11_converse_broken(
    state: "CorruptState", history_data: pa.Table, kind: str, property_name: str
) -> bool:
    """Whether removing rows emptied a `(kind, property)` pair's C11 converse.

    True iff `history_data` (the post-removal working `history` Arrow) carries
    zero rows for `(kind, property)` while `records__<kind>` still has at least
    one row -- the emptied-series clause's grain (§ Corrupters — behavioral
    contracts, `drop_events` emptied-series clause). C11's converse is scoped to
    the whole `(kind, property)` pair, coarser than `SeriesKey`: emptying one
    record's series while a sibling keeps rows is not this clause.

    Args:
        state: The engine's current working set (records tables untouched by
            `drop_events`, so their row counts are pre- and post-removal alike).
        history_data: The post-removal working `history` Arrow.
        kind: The pair's record kind.
        property_name: The pair's property.

    Returns:
        True iff the emptied-series clause applies to this pair.
    """
    records_working = state.tables.get(f"records__{kind}")
    if records_working is None or records_working.data.num_rows == 0:
        return False
    return history_pair_row_count(history_data, kind, property_name) == 0


def pool_series_units(
    state: "CorruptState",
    population: pa.Table,
    timeline_source: pa.Table,
    fork_path: str,
) -> PooledSeries:
    """Pool `freeze_series`' series units.

    A series (kind, record_id, property) qualifies when it appears among the
    narrowed population rows and its full timeline (all rows of
    `timeline_source` on `fork_path` with that triple) has at least two rows.
    Ordered lexicographically ascending by (kind, record_id, property) -- the
    canonical series order the unit draw, placement weights, and mode draws
    all index against. One statement on the working connection.

    Args:
        state: The run's working set, whose connection runs the statement.
        population: The fork- and where-narrowed working history rows, in
            canonical content order.
        timeline_source: The full working history table; narrowed to
            `fork_path` here when counting timelines.
        fork_path: The sole branch's fork_path.

    Returns:
        The series units; empty when no series qualifies.

    Raises:
        CorruptError: Either table lacks any of the six contract-pinned
            history columns -- an engine-invariant breach, not a config error.
    """
    _require_history_columns(population)
    _require_history_columns(timeline_source)
    keys = '"kind", "record_id", "property"'
    with (
        state.register_relation(population) as narrowed,
        state.register_relation(timeline_source) as source,
    ):
        sql = (
            f"SELECT {keys} FROM (SELECT DISTINCT {keys} FROM {narrowed})"
            f' JOIN (SELECT {keys} FROM {source} WHERE "fork_path" = ?'
            f" GROUP BY {keys} HAVING count(*) >= 2) USING (kind, record_id, property)"
            f" ORDER BY {keys}"
        )
        series = state.connection.execute(sql, [fork_path]).fetch_arrow_table()
    return PooledSeries(series)


def enum_value_undeclared(
    sidecar: "Sidecar", kind: str, column: str, post_value: object
) -> bool:
    """The C16 predicate for one mutated records cell.

    Mirrors `_check_c16`'s domain-closure clause: True iff `column` is a
    prop__<p> whose (kind, <p>) has an enum_domains entry and `post_value` is
    a non-NULL string outside the declared option list. False when
    enum_domains is absent, the (kind, property) is unregistered, the value is
    None, or the value is not a string (the registry declares string domains;
    a non-string post value on a registered column is unreachable through the
    type-preserving transforms).

    Args:
        sidecar: The source emit's sidecar.
        kind: The mutated cell's records kind.
        column: The mutated cell's column name (prop__-prefixed).
        post_value: The cell's post-mutation stored value.

    Returns:
        True iff C16, run on an emit written from this state, would report
        this value as outside its declared domain.
    """
    if not column.startswith("prop__") or not isinstance(post_value, str):
        return False
    options = (
        sidecar.enum_domains().get(kind, {}).get(property_name_for_prop_column(column))
    )
    return options is not None and post_value not in options
