"""The seeded selector surface shared by every corrupter operation.

The five-way table-selector resolution (`resolve_target_tables`), the
`target.columns` exact-or-pattern matcher (`match_column_entries`), canonical
content order, `target.where` evaluation (the predicate grammar of every export
mode's `where`, rendered by the same function and run by DuckDB over the
registered *working* Arrow), the one lookup of the tracked property a `where`
over `history` selects, and the seeded, without-replacement unit sampler
`draw_sample`. See
`docs/architecture/corrupters.md` § Table-selector resolution, § Column entries: exact
names and patterns, and § Selection is faithful; sampling is deterministic.
"""

from __future__ import annotations

import fnmatch
import heapq
import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

from fabulexa_forge._sql import (
    render_expression_predicate,
    render_predicate_condition,
    render_typed_literal,
)
from fabulexa_forge.config.models import ClusteredTemporal, Correlated, EntityScoped
from fabulexa_forge.derivations.properties import read_history_value
from fabulexa_forge.errors import CorruptValidationError
from fabulexa_forge.predicate_values import predicate_elements
from fabulexa_forge.reader.carriage import carry_query
from fabulexa_forge.reader.records_columns import PROP_PREFIX, RECORDS_TABLE_PREFIX

if TYPE_CHECKING:
    import random
    from collections.abc import Mapping, Sequence

    import pyarrow

    from fabulexa_forge.config.models import Amount, PredicateValue, Target
    from fabulexa_forge.corrupters.state import CorruptState, WorkingTable
    from fabulexa_forge.reader.sidecar import Sidecar

_ROW_INDEX_COLUMN = "__placement_row_index__"


def resolve_target_tables(target: "Target", sidecar: "Sidecar") -> list[str]:
    """Resolve a target's table selector to concrete table names, canonically
    ordered.

    Reads only sidecar table metadata (name, category, record_kind). The
    result is lexicographically ascending by table name — the canonical
    table order for pooling, unit enumeration, and defect emission.

    Args:
        target: The operation's target (exactly one selector field set,
            guaranteed at parse time).
        sidecar: The source emit's typed sidecar.

    Returns:
        The resolved table names, lexicographically ascending, non-empty.

    Raises:
        CorruptValidationError: The selector resolves to zero tables, or a
            `tables` entry names a table absent from the sidecar.
    """
    tables = sidecar.tables()
    if target.table is not None:
        if not any(t.name == target.table for t in tables):
            raise CorruptValidationError(f"table {target.table!r} is not in this emit")
        return [target.table]
    if target.tables is not None:
        known = {t.name for t in tables}
        for name in target.tables:
            if name not in known:
                raise CorruptValidationError(
                    f"tables entry {name!r} is not in this emit"
                )
        return sorted(target.tables)
    if target.glob is not None:
        matched = sorted(
            t.name for t in tables if fnmatch.fnmatchcase(t.name, target.glob)
        )
        if not matched:
            raise CorruptValidationError(
                f"glob {target.glob!r} matches no table in this emit"
            )
        return matched
    if target.category is not None:
        matched = sorted(t.name for t in tables if t.category == target.category)
        if not matched:
            raise CorruptValidationError(
                f"category {target.category!r} matches no table in this emit"
            )
        return matched
    assert target.record_kind is not None
    matched = sorted(t.name for t in tables if t.record_kind == target.record_kind)
    if not matched:
        raise CorruptValidationError(
            f"record_kind {target.record_kind!r} matches no table in this emit"
        )
    return matched


def match_column_entries(
    entries: "Sequence[str]", eligible_columns: "Sequence[str]"
) -> list[str]:
    """Resolve target.columns entries against one table's eligible columns.

    Each entry is an fnmatch pattern (entries without wildcard characters
    match exactly). Result order: entries in list order, each entry's
    matches in eligible-column order, deduplicated at first match. Pure and
    schema-agnostic — callers supply the operation's eligible-column list
    for the table's current (working or simulated) schema.

    Args:
        entries: The target.columns entries, exact or pattern.
        eligible_columns: The operation-eligible columns of one table, in
            working-schema column order.

    Returns:
        The matched column names for this table; possibly empty (a table
        where no entry matches contributes no units — the all-tables-empty
        case is rejected at validate time, not here).

    Raises:
        Nothing. Pure matching; the dead-entry case is `ColumnEntriesMatch`'s
        validate-time rule, not this function's.
    """
    matched: list[str] = []
    seen: set[str] = set()
    for entry in entries:
        for column in eligible_columns:
            if column in seen:
                continue
            if fnmatch.fnmatchcase(column, entry):
                matched.append(column)
                seen.add(column)
    return matched


def build_canonical_order_clause(working_table: "WorkingTable") -> str:
    """Build the ORDER BY clause imposing canonical content order.

    Orders by every column of the working table's *current* schema, ascending,
    NULLS FIRST, in schema column order — a pure function of row content (not
    physical position), so selection is deterministic regardless of DuckDB scan
    order and independent of Arrow input order.

    Args:
        working_table: The table whose current schema to order by.

    Returns:
        A SQL ORDER BY clause fragment, e.g. 'ORDER BY "a" ASC NULLS FIRST, ...'.
    """
    parts = [f'"{col.name}" ASC NULLS FIRST' for col in working_table.spec.columns]
    return "ORDER BY " + ", ".join(parts)


@dataclass(frozen=True)
class TrackedProperty:
    """One property the source's `history` records the changes of."""

    kind: str
    name: str
    """The bare property name, as `history.property` holds it."""
    sql_type: str
    """The declared type of its records column in the source."""


def _admits(value: "PredicateValue | None", text: str) -> bool:
    """Whether a `where` entry over a non-NULL text column selects `text`;
    an absent entry (None) selects every text."""
    if value is None:
        return True
    elements, complement = predicate_elements(value)
    return (text in elements) != complement


def selected_kinds(
    where: "Mapping[str, PredicateValue]", sidecar: "Sidecar"
) -> tuple[str, ...]:
    """The kinds a `where` over `history` selects by its `kind` entry.

    Args:
        where: The operation's entries.
        sidecar: The source's sidecar.

    Returns:
        The kinds with a records table the entry selects, sidecar order;
        every one when there is no `kind` entry.
    """
    return tuple(k for k in sidecar.record_kinds() if _admits(where.get("kind"), k))


def tracked_properties(
    sidecar: "Sidecar", kinds: "Sequence[str]"
) -> tuple[TrackedProperty, ...]:
    """The history-tracked properties of some kinds, kinds in the order given,
    each kind's in column order.

    Args:
        sidecar: The source's sidecar.
        kinds: Kinds with a records table.

    Returns:
        One entry per tracked `prop__` column.
    """
    return tuple(
        TrackedProperty(kind, col.name.removeprefix(PROP_PREFIX), col.type)
        for kind in kinds
        for col in sidecar.columns(f"{RECORDS_TABLE_PREFIX}{kind}")
        if col.name.startswith(PROP_PREFIX) and col.history_tracked is True
    )


def single_tracked_property(
    where: "Mapping[str, PredicateValue]", sidecar: "Sidecar"
) -> TrackedProperty | None:
    """The one tracked property the `history` rows a `where` selects are of.

    The one lookup the condition over `value` and its load check share. The
    source's declaration holds for the whole run: a `schema_drift` changes a
    records column, never the `history` text.

    Args:
        where: The operation's entries over `history`.
        sidecar: The source's sidecar.

    Returns:
        The property, when the `kind` and `property` entries leave exactly one
        tracked (kind, property) pair; None when they leave several or none.
    """
    selected = [
        tracked
        for tracked in tracked_properties(sidecar, selected_kinds(where, sidecar))
        if _admits(where.get("property"), tracked.name)
    ]
    return selected[0] if len(selected) == 1 else None


def build_predicate_clause(
    working_table: "WorkingTable",
    fork_path: str,
    where: "Mapping[str, PredicateValue] | None",
    history_value_type: str | None,
) -> str:
    """Build the WHERE clause narrowing a table to the sole fork_path and `where`.

    Every base table carries a `fork_path` column, so the fork_path equality is
    unconditional; each `target.where` entry is rendered by
    `render_predicate_condition`, typed per the working table's *current*
    column type, and the conditions are conjoined with AND. A `history` value
    of one known property is read in that property's type first
    (`read_history_value`), as an export's history grain reads it: a text the
    type cannot hold is NULL.

    Args:
        working_table: The table to filter, as currently mutated.
        fork_path: The sole branch's fork_path from the single-branch guard.
        where: The row filter, or None for no additional filter.
        history_value_type: Over `history`, the declared type of the one
            property the rows are of (`single_tracked_property`); None compares
            `value` as text. None for every other table.

    Returns:
        A SQL WHERE-clause fragment (including the WHERE keyword).

    Raises:
        SidecarStructureError: A column's type is not a type name.
    """
    column_types = {col.name: col.type for col in working_table.spec.columns}
    predicates = [
        f'"fork_path" = {render_typed_literal(fork_path, column_types["fork_path"])}'
    ]
    for column, value in (where or {}).items():
        if column == "value" and history_value_type is not None:
            typed = read_history_value('"value"', history_value_type).expr
            predicates.append(
                render_expression_predicate(typed, value, history_value_type)
            )
        else:
            predicates.append(
                render_predicate_condition(column, value, column_types[column], None)
            )
    return "WHERE " + " AND ".join(predicates)


def resolve_population(
    state: "CorruptState",
    working_table: "WorkingTable",
    fork_path: str,
    where: "Mapping[str, PredicateValue] | None",
    history_value_type: str | None,
) -> "pyarrow.Table":
    """Resolve the current, filtered population in canonical content order.

    Registers the working table's *current* Arrow on the run's working
    connection and evaluates the fork_path + `where` predicate and the canonical
    ORDER BY there — so selection composes with mutations already applied to
    `working_table` (never re-reads the immutable source), and the row order is
    a pure function of content.

    Args:
        state: The run's working set, whose connection runs the statement.
        working_table: The table to select over, as currently mutated.
        fork_path: The sole branch's fork_path from the single-branch guard.
        where: The row filter, or None for all rows on fork_path.
        history_value_type: As `build_predicate_clause` takes it.

    Returns:
        The filtered, canonically-ordered population as a pyarrow.Table.
    """
    predicate_clause = build_predicate_clause(
        working_table, fork_path, where, history_value_type
    )
    order_clause = build_canonical_order_clause(working_table)
    with state.register_relation(working_table.data) as relation:
        sql = f"SELECT * FROM {relation} {predicate_clause} {order_clause}"
        return carry_query(state.connection, sql, ()).data


def _amount_k(amount: "Amount", n: int) -> int:
    """The seeded draw's exact size over a population of `n` units.

    Args:
        amount: The quantity rule (rate or count).
        n: The population size the rule applies over.

    Returns:
        floor(rate * n) for `rate`, min(count, n) for `count`.
    """
    if amount.rate is not None:
        return math.floor(amount.rate * n)
    assert amount.count is not None
    return min(amount.count, n)


def draw_sample(
    population_size: int, amount: "Amount", rng: "random.Random"
) -> list[int]:
    """Deterministically choose unit indices from a canonically-ordered population.

    Args:
        population_size: N, the number of units in canonical order.
        amount: The quantity rule (rate or count).
        rng: The operation's RNG sub-stream.

    Returns:
        The chosen 0-based indices, without replacement: floor(rate * N) for
        `rate`, min(count, N) for `count`; the empty list when N == 0.
    """
    if population_size == 0:
        return []
    k = _amount_k(amount, population_size)
    return rng.sample(range(population_size), k)


def draw_weighted_sample(
    weights: "Sequence[float]", amount: "Amount", rng: "random.Random"
) -> list[int]:
    """Deterministically choose unit indices by weighted sampling without
    replacement (Efraimidis-Spirakis).

    k is floor(rate * N) or min(count, N) over N = len(weights) — the full
    pooled population including zero-weight units. Draws one uniform
    (rng.random()) per unit in index order — every unit, zero-weight
    included, so stream consumption depends only on N — keys positive-weight
    units by u ** (1.0 / w), selects the min(k, positive-weight count)
    largest keys, ties broken by lower index. Zero-weight units are never
    chosen. Only the k best keys are held -- a bounded min-heap whose root is
    the worst kept key (the smallest; among equal keys, the higher index) --
    so the draw holds O(k) keys, not one per unit.

    Args:
        weights: Per-unit weights in pooled canonical unit order; >= 0.
        amount: The quantity rule (rate or count).
        rng: The operation's RNG sub-stream, positioned after placement
            setup draws.

    Returns:
        The chosen 0-based pooled unit indices, in ascending index order;
        empty when N == 0 or no unit has positive weight.
    """
    n = len(weights)
    if n == 0:
        return []
    k = _amount_k(amount, n)
    kept: list[tuple[float, int]] = []
    for index, weight in enumerate(weights):
        u = rng.random()
        if weight <= 0 or k == 0:
            continue
        entry = (u ** (1.0 / weight), -index)
        if len(kept) < k:
            heapq.heappush(kept, entry)
        elif entry > kept[0]:
            heapq.heapreplace(kept, entry)
    return sorted(-negated_index for _key, negated_index in kept)


def _project_indexed(
    state: "CorruptState", content: "pyarrow.Table", projection: str
) -> list[object]:
    """Project `projection` per row of `content`, aligned back to `content`'s
    row order via an explicit 0-based row index.

    A fresh DuckDB query over an already-ordered relation is not guaranteed to
    preserve that order absent an ORDER BY (`reader.md` § Determinism); tagging
    `content` with its row index and ordering by it is what recovers the
    alignment.

    Args:
        state: The run's working set, whose connection runs the statement.
        content: A population table (canonically ordered).
        projection: A SQL expression evaluated per row.

    Returns:
        `projection`'s value for each row of `content`, in `content`'s row
        order.
    """
    import pyarrow as pa

    n = content.num_rows
    tagged = content.append_column(
        _ROW_INDEX_COLUMN, pa.array(range(n), type=pa.int64())
    )
    with state.register_relation(tagged) as relation:
        sql = (
            f"SELECT {projection} AS __placement_value__ FROM {relation}"
            f" ORDER BY {_ROW_INDEX_COLUMN}"
        )
        result = state.connection.execute(sql).fetch_arrow_table()
    values: list[object] = result.column("__placement_value__").to_pylist()
    return values


def _has_column(working_table: "WorkingTable", column: str) -> bool:
    """Whether `working_table`'s current schema declares `column`."""
    return any(col.name == column for col in working_table.spec.columns)


def _entity_scoped_weights(
    state: "CorruptState",
    placement: "EntityScoped",
    populations: "Sequence[tuple[WorkingTable, pyarrow.Table]]",
    rng: "random.Random",
) -> list[list[float]]:
    """entity_scoped: weight 1 for rows whose record_id is in a seeded subset
    of the pooled population's distinct record_ids, 0 otherwise."""
    per_table_record_ids: list[list[str]] = [
        cast("list[str]", _project_indexed(state, content, '"record_id"'))
        for _working, content in populations
    ]
    universe = sorted({rid for ids in per_table_record_ids for rid in ids})
    k = _amount_k(placement.entities, len(universe))
    subset = set(rng.sample(universe, k))
    return [
        [1.0 if rid in subset else 0.0 for rid in ids] for ids in per_table_record_ids
    ]


def _clustered_temporal_weights(
    state: "CorruptState",
    placement: "ClusteredTemporal",
    populations: "Sequence[tuple[WorkingTable, pyarrow.Table]]",
    rng: "random.Random",
) -> list[list[float]]:
    """clustered_temporal: weight 1 for rows whose column value falls within
    `width` of a seeded cluster center, 0 otherwise (including NULL values and
    tables lacking the column)."""
    per_table_values: list[list[int | None]] = []
    for working_table, content in populations:
        values: list[int | None]
        if _has_column(working_table, placement.column):
            values = cast(
                "list[int | None]",
                _project_indexed(state, content, f'"{placement.column}"'),
            )
        else:
            values = [None] * content.num_rows
        per_table_values.append(values)
    universe = sorted(
        {v for values in per_table_values for v in values if v is not None}
    )
    centers_count = min(placement.clusters, len(universe))
    centers = rng.sample(universe, centers_count)
    return [
        [
            1.0
            if v is not None and any(abs(v - c) <= placement.width for c in centers)
            else 0.0
            for v in values
        ]
        for values in per_table_values
    ]


def _correlated_weights(
    state: "CorruptState",
    placement: "Correlated",
    populations: "Sequence[tuple[WorkingTable, pyarrow.Table]]",
) -> list[list[float]]:
    """correlated: `weight` where column equals value (typed equality), 1
    otherwise (non-match, NULL, or a table lacking the column). Consumes no
    RNG."""
    result: list[list[float]] = []
    for working_table, content in populations:
        column_spec = next(
            (col for col in working_table.spec.columns if col.name == placement.column),
            None,
        )
        if column_spec is None:
            result.append([1.0] * content.num_rows)
            continue
        literal = render_typed_literal(placement.value, column_spec.type)
        flags = _project_indexed(state, content, f'("{placement.column}" = {literal})')
        result.append([placement.weight if flag else 1.0 for flag in flags])
    return result


def derive_row_weights(
    state: "CorruptState",
    placement: "EntityScoped | ClusteredTemporal | Correlated",
    populations: "Sequence[tuple[WorkingTable, pyarrow.Table]]",
    rng: "random.Random",
) -> list[list[float]]:
    """Derive per-row draw weights for the pooled population.

    Consumes the operation RNG stream first (before any unit draw): the
    entity_scoped subset or the clustered_temporal centers are drawn here via
    rng.sample over the sorted value universe; correlated draws nothing. Value
    comparisons use render_typed_literal's typed-equality oracle against each
    table's current column type, evaluated on the run's working connection
    with an explicit 0-based row index on the canonically-ordered
    population — flags come back ordered by that index, never by DuckDB
    result order. A table lacking the placement column takes the kind's
    absent-column weights (correlated -> 1, clustered_temporal -> 0).

    Args:
        state: The run's working set, whose connection runs the value
            comparisons.
        placement: The operation's placement config.
        populations: Per resolved table, in canonical table order: the
            working table (for its current schema) and its filtered,
            canonically-ordered population.
        rng: The operation's RNG sub-stream.

    Returns:
        One weight list per table, parallel to `populations`, each parallel
        to that population's rows; weights >= 0.
    """
    if isinstance(placement, EntityScoped):
        return _entity_scoped_weights(state, placement, populations, rng)
    if isinstance(placement, ClusteredTemporal):
        return _clustered_temporal_weights(state, placement, populations, rng)
    return _correlated_weights(state, placement, populations)
