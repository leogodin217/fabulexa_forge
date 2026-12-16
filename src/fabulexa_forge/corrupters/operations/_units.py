"""Shared working-state helpers used by every operation handler.

Canonical-order population resolution paired with each row's physical index
(so a handler can mutate the exact working row it selected), pooled
multi-table population resolution and the positional unit pools (canonical
table order for the sampling handlers), the shared additive delta-draw
primitive, RowRef/locator construction from a working row, and C7 group-shape
recognition (`member__<f>__kind`/`__id` pairs). The shape facts the mirrors
and impact oracles share with the handlers live in `corrupters/_shapes.py`.
See `docs/architecture/corrupters.md` § Locators, `RowRef`, and `impact`, and
§ The pooled population and unit enumeration.
"""

from __future__ import annotations

from dataclasses import dataclass
from operator import itemgetter
from typing import TYPE_CHECKING, TypeVar

import pyarrow as pa

from fabulexa_forge._arrow_cells import cell_value
from fabulexa_forge._sql import render_typed_literal
from fabulexa_forge.corrupters._shapes import (
    require_history_columns,
    with_ordinal_column,
)
from fabulexa_forge.corrupters.eligibility import (
    is_records_reference,
    is_reference_column,
)
from fabulexa_forge.corrupters.manifest import (
    ROW_REF_KEYS,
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
    match_column_entries,
)
from fabulexa_forge.corrupters.state import WorkingTable
from fabulexa_forge.predicate_values import single_tracked_property
from fabulexa_forge.reader.carriage import carry_query
from fabulexa_forge.reader.conformance import to_csv_text
from fabulexa_forge.reader.records_columns import ref_index_sibling

if TYPE_CHECKING:
    import random
    from collections.abc import Callable, Collection, Iterable, Mapping, Sequence

    from fabulexa_forge.config.models import (
        Amount,
        Distribution,
        Placement,
        PredicateValue,
    )
    from fabulexa_forge.corrupters._shapes import SeriesKey
    from fabulexa_forge.corrupters.manifest import RowCategory
    from fabulexa_forge.corrupters.state import CorruptState
    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar, TableSpec

    _PooledUnit = tuple[int, int, *tuple[object, ...]]
    """A pooled unit's shape: `(table_index, row_pos)`, optionally followed by
    `column` (cell units) and each operation's own per-unit fields --
    `unit_row_weights` only ever looks at the leading pair."""

_EligibleUnit = TypeVar("_EligibleUnit", bound="_PooledUnit")

_ROW_ID_COLUMN = "__rowid__"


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


def resolve_population_with_indices(
    state: "CorruptState",
    working_table: "WorkingTable",
    fork_path: str,
    where: "Mapping[str, PredicateValue] | None",
    history_value_type: str | None,
) -> tuple[pa.Table, pa.Int64Array]:
    """Resolve the current, filtered population in canonical content order,
    paired with each row's physical index into `working_table.data`.

    Registers the working table's *current* Arrow (tagged with a synthetic
    row-id column) on the run's working connection and evaluates the
    fork_path + `where` predicate and the canonical ORDER BY there — so
    selection composes with mutations already applied to `working_table`
    (never re-reads the immutable source), and the row order is a pure function
    of content. The physical row index of each population row lets a handler
    mutate the exact working row it selected rather than a byte-identical tie.

    Args:
        state: The run's working set, whose connection runs the statement.
        working_table: The table to select over, as currently mutated.
        fork_path: The sole branch's fork_path from the single-branch guard.
        where: The row filter, or None for all rows on fork_path.
        history_value_type: As `build_predicate_clause` takes it.

    Returns:
        The filtered, canonically-ordered population content (the working
        table's own columns), and the parallel Arrow array
        of each row's 0-based physical index into `working_table.data`.
    """
    tagged = with_ordinal_column(working_table.data, _ROW_ID_COLUMN)
    predicate_clause = build_predicate_clause(
        working_table, fork_path, where, history_value_type
    )
    order_clause = build_canonical_order_clause(working_table)
    with state.register_relation(tagged) as relation:
        sql = f"SELECT * FROM {relation} {predicate_clause} {order_clause}"
        result = carry_query(state.connection, sql, ()).data
    indices = result.column(_ROW_ID_COLUMN).combine_chunks()
    content = result.drop_columns([_ROW_ID_COLUMN])
    return content, indices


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
    history_value_type: str | None
    """The type a condition over `history`'s `value` compares in, as
    `build_predicate_clause` takes it."""

    def physical_row(self, row_pos: int) -> int:
        """The physical index into `working_table.data` of population row
        `row_pos`."""
        physical: int = self.physical_indices[row_pos].as_py()
        return physical


def resolve_pooled_populations(
    state: "CorruptState",
    table_names: "Sequence[str]",
    fork_path: str,
    where: "Mapping[str, PredicateValue] | None",
    sidecar: "Sidecar",
) -> list[TablePopulation]:
    """Resolve one filtered, canonically-ordered population per resolved table.

    Args:
        state: The engine's current working set.
        table_names: The operation's resolved table names, canonical
            (lexicographic) order.
        fork_path: The sole branch's fork_path from the single-branch guard.
        where: The operation's target.where, or None for all rows.
        sidecar: The source's sidecar, which types a `history` value
            (`single_tracked_property`).

    A table missing one of `where`'s keys contributes zero units (§ The pooled
    population and unit enumeration): it is never queried (a `where` key
    absent from a table's schema would fail the statement, not
    silently pass), so its population is the empty table of its own schema.

    Returns:
        One `TablePopulation` per `table_names` entry, in the same order.
    """
    tracked = single_tracked_property(where or {}, sidecar)
    populations: list[TablePopulation] = []
    for name in table_names:
        working_table = state.tables[name]
        column_names = {col.name for col in working_table.spec.columns}
        history_value_type = (
            tracked.sql_type if name == "history" and tracked is not None else None
        )
        if where is not None and not set(where).issubset(column_names):
            content = working_table.data.schema.empty_table()
            physical_indices = pa.array([], type=pa.int64())
        else:
            content, physical_indices = resolve_population_with_indices(
                state, working_table, fork_path, where, history_value_type
            )
        populations.append(
            TablePopulation(
                name, working_table, content, physical_indices, history_value_type
            )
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


def reference_cells(
    populations: "Sequence[TablePopulation]", entries: "Sequence[str]"
) -> PooledCells:
    """Every cell of the reference columns `entries` match.

    Args:
        populations: The operation's resolved-table populations, canonical
            table order.
        entries: The operation's `target.columns` entries.

    Returns:
        The cell units, canonical table -> row -> column order.
    """
    return PooledCells(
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
    slices of the column that carry every other value as it is. The column
    keeps its Arrow field, so a text-carried one still names its type.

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
                new_data.schema.field(field_index),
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
    weight -- one float per unit, the one allowed per-unit list.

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
) -> list[tuple[WorkingTable, pa.Table, str | None]]:
    """Adapt resolved-table populations to `derive_row_weights`' form.

    Args:
        populations: The operation's resolved-table populations, canonical
            table order.

    Returns:
        Each population's `(working_table, content, history_value_type)`,
        parallel order — `derive_row_weights`' `populations` parameter shape.
    """
    return [
        (population.working_table, population.content, population.history_value_type)
        for population in populations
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
    return cell_value(content.column(column)[row_pos])


def row_dict(content: "pa.Table", row_pos: int) -> dict[str, object]:
    """One canonical-order row of `content`, as a `{column: value}` dict.

    Args:
        content: A population table (from `resolve_population_with_indices`).
        row_pos: The row's 0-based canonical-order position.

    Returns:
        A dict mapping every column of `content` to its value at `row_pos`.
    """
    return {
        name: cell_value(content.column(name)[row_pos]) for name in content.schema.names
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
        for name in ROW_REF_KEYS[category]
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


def is_membership_id_column(column: str) -> bool:
    """Whether `column` is a membership `member__<f>__id` reference column.

    The test every reference operation's population filters (1)+(2) and impact
    rules branch on.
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
    `prop__` cell -- the pair-write target whenever a reference cell is
    rewritten (an operation that rewrites a reference rewrites the edge, not a
    column).

    Args:
        column: The reference column's current name.
        col_spec: The column's current ColumnSpec.

    Returns:
        The paired `ref_index__<name>` column name when `col_spec` is a fixed
        or any-kind records reference (`is_records_reference`); None for a
        membership `member__<f>__id` reference or any non-reference column --
        neither carries a `ref_index__` analog.
    """
    if not is_records_reference(col_spec):
        return None
    return ref_index_sibling(column)


def records_reference_kind_column(col_spec: "ColumnSpec") -> str | None:
    """The `ref_kind__<name>` column of an any-kind reference edge.

    Args:
        col_spec: The reference column's current ColumnSpec.

    Returns:
        `col_spec.references_kind_column` for an any-kind `prop__<name>`; None
        for a fixed reference, a membership column or a non-reference column.
    """
    if not col_spec.name.startswith("prop__"):
        return None
    return col_spec.references_kind_column


def reference_target_kind(
    column: str, col_spec: "ColumnSpec", content: pa.Table, row_pos: int
) -> str | None:
    """The records kind one row's reference cell points into, or None to
    filter it out.

    The one rule for the three edge shapes, shared by every reference
    operation (population filters (1)+(2)). None when the id is NULL. A
    `member__<f>__id` reads its `member__<f>__kind` partner; an any-kind
    `prop__<name>` reads the row's `ref_kind__<name>` value; either is None
    when that kind value is NULL (an edge of no known kind is never drawn). A
    fixed reference returns `col_spec.references`.

    Args:
        column: The reference column's current name.
        col_spec: The column's current ColumnSpec.
        content: The canonically ordered population content.
        row_pos: The row's 0-based canonical-order position.

    Returns:
        The row's target records kind, or None when population-filtered.
    """
    if content.column(column)[row_pos].as_py() is None:
        return None
    kind_column = (
        membership_partner_column(column)
        if is_membership_id_column(column)
        else records_reference_kind_column(col_spec)
    )
    if kind_column is None:
        assert col_spec.references is not None
        return col_spec.references
    kind_value = content.column(kind_column)[row_pos].as_py()
    if kind_value is None:
        return None
    assert isinstance(kind_value, str)
    return kind_value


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


def property_name_for_prop_column(name: str) -> str:
    """The history `property` value backing a records `prop__<property>` column."""
    return name[len("prop__") :]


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
    require_history_columns(population)
    require_history_columns(timeline_source)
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
