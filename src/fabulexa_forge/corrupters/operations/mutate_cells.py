"""`mutate_cells`: wrong-value injection over a sampled set of value cells.

See `docs/architecture/corrupters.md` § What mutate_cells does, § mutate_cells'
impact rule: mirroring C6 and C16 for the per-kind transform table
and the anchor-participation / round-trip impact rule this handler
implements.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from fabulexa_forge.config.models import (
    MutateCells,
    MutationOutOfDomain,
    MutationResample,
    MutationSentinel,
)
from fabulexa_forge.corrupters.manifest import DefectRecord
from fabulexa_forge.corrupters.mirrors import (
    anchors_by_series,
    round_trip_failures,
    series_anchors,
    series_key_set,
    series_table,
)
from fabulexa_forge.corrupters.operations._impact import (
    PooledCells,
    branch_slice_at,
    cell_locator,
    current_value,
    enum_value_undeclared,
    placement_populations,
    property_name_for_prop_column,
    resolve_pooled_populations,
    row_category_for_table,
    series_key,
    unit_row_weights,
    write_back_written_cells,
)
from fabulexa_forge.corrupters.operations._mutations import (
    resample_donor_pool,
    sentinel_cast_cache,
    transform,
)
from fabulexa_forge.corrupters.selection import (
    derive_row_weights,
    draw_sample,
    draw_weighted_sample,
    match_column_entries,
    resolve_target_tables,
)
from fabulexa_forge.corrupters.state import OperationOutcome
from fabulexa_forge.corrupters.validate import mutation_eligible_columns

if TYPE_CHECKING:
    import random
    from collections.abc import Iterable, Mapping, Sequence

    import pyarrow as pa

    from fabulexa_forge.config.models import CorruptOperation, MutationSpec
    from fabulexa_forge.corrupters.manifest import ImpactCode
    from fabulexa_forge.corrupters.operations._impact import (
        SeriesKey,
        TablePopulation,
    )
    from fabulexa_forge.corrupters.state import CorruptState
    from fabulexa_forge.reader.sidecar import Sidecar, TableSpec


_DEFECT_CLASS: dict[str, str] = {
    "sentinel": "sentinel_value",
    "typo": "typo_value",
    "case": "case_drift",
    "whitespace": "whitespace_pad",
    "truncate": "truncated_value",
    "precision_drop": "precision_drop",
    "scale": "scaled_value",
    "mojibake": "mojibake_value",
    "format_dirt": "format_dirt",
    "resample": "resampled_value",
    "out_of_domain": "out_of_domain_value",
}
"""One `defect_class` per mutation kind (§ Family-wide rules)."""

_SERIES_COLUMNS = ("kind", "property", "record_id")
"""A `history` row's series identity columns."""

_SEEDED_MUTATION_KINDS: frozenset[str] = frozenset(
    {"typo", "resample", "out_of_domain"}
)
"""RNG slot-(3): the mutation kinds that draw one `rng.random()` per selected
unit (edit position / donor index / candidate rotation). The other eight
kinds are deterministic transforms and draw nothing."""


class _Mutation(NamedTuple):
    """One performed cell rewrite: which pooled unit, its pre-mutation row
    content (for the locator/record_id), and the value it was rewritten to."""

    table_idx: int
    row_pos: int
    column: str
    pre_row: dict[str, object]
    post_value: object


def _history_value_series(
    population: "TablePopulation", column: str, row_pos: int
) -> tuple[str, str] | None:
    """`resample`'s `(kind, property)` narrowing key for a `history.value`
    cell -- the pool is the same series' value population, never mixed
    across properties.

    Args:
        population: The cell's resolved table population.
        column: The cell's resolved column.
        row_pos: The cell's canonical-order row position in
            `population.content`.

    Returns:
        `(kind, property)`, or None when `column` is not `history.value`.
    """
    if column != "value" or population.working_table.spec.category != "fixed":
        return None
    kind = population.content.column("kind")[row_pos].as_py()
    property_name = population.content.column("property")[row_pos].as_py()
    assert isinstance(kind, str)
    assert isinstance(property_name, str)
    return kind, property_name


def _domain_for_column(
    column: str, table_spec: "TableSpec", sidecar: "Sidecar"
) -> "frozenset[str]":
    """`out_of_domain`'s declared domain values for one `prop__<p>` column.
    Presence is guaranteed by `mutation_eligible_columns`' enum-domain gate."""
    kind = table_spec.record_kind
    assert kind is not None
    property_name = property_name_for_prop_column(column)
    return frozenset(sidecar.enum_domains()[kind][property_name])


def _seed_inputs(
    state: "CorruptState",
    mutation: "MutationSpec",
    population: "TablePopulation",
    column: str,
    table_idx: int,
    row_pos: int,
    fork_path: str,
    sidecar: "Sidecar",
    domain_cache: dict[tuple[int, str], "frozenset[str]"],
    donor_cache: dict[tuple[int, str, str, str], list[object]],
) -> tuple["frozenset[str] | None", list[object] | None]:
    """The per-unit `(domain, donor_pool)` inputs `transform` needs for the
    seeded kinds, computed once per (table, column[, series]) key and cached
    in `domain_cache` / `donor_cache`.

    Args:
        state: The run's working set, whose connection runs its statements.
        mutation: The operation's mutation spec.
        population: The cell's resolved table population.
        column: The cell's resolved column.
        table_idx: The cell's resolved-table index (the cache key's table half).
        row_pos: The cell's canonical-order row position, for `history.value`'s
            per-series donor-pool narrowing.
        fork_path: The sole branch's fork_path.
        sidecar: The source emit's sidecar.
        domain_cache: `out_of_domain`'s domain cache, mutated in place.
        donor_cache: `resample`'s donor-pool cache, keyed by
            `(table_idx, column, kind, property)` -- `kind`/`property` are
            empty strings for every column but `history.value`; mutated in
            place.

    Returns:
        `(domain, None)` for `out_of_domain`, `(None, donor_pool)` for
        `resample`, `(None, None)` for every other kind.
    """
    key_domain = (table_idx, column)
    if isinstance(mutation, MutationOutOfDomain):
        if key_domain not in domain_cache:
            domain_cache[key_domain] = _domain_for_column(
                column, population.working_table.spec, sidecar
            )
        return domain_cache[key_domain], None
    if isinstance(mutation, MutationResample):
        series = _history_value_series(population, column, row_pos)
        kind, property_name = series if series is not None else ("", "")
        key_donor = (table_idx, column, kind, property_name)
        if key_donor not in donor_cache:
            donor_cache[key_donor] = resample_donor_pool(
                state, population.working_table, fork_path, column, series
            )
        return None, donor_cache[key_donor]
    return None, None


def _cell_series(
    population: "TablePopulation", row_pos: int, column: str
) -> "SeriesKey | None":
    """The `(kind, property, record_id)` series whose C6 verdict a cell's
    impact rule consults: a `history.value` row's own series, or a records
    `prop__<p>` cell's; None for any other column. Read from the population
    content: the identity columns are never mutated."""
    table_spec = population.working_table.spec
    content = population.content
    if table_spec.category == "fixed":
        return series_key(
            {name: content.column(name)[row_pos].as_py() for name in _SERIES_COLUMNS}
        )
    if not column.startswith("prop__"):
        return None
    kind = table_spec.record_kind
    assert kind is not None  # MutableColumns confines prop__ to records tables
    record_id = content.column("record_id")[row_pos].as_py()
    assert isinstance(record_id, str)
    return (kind, property_name_for_prop_column(column), record_id)


class _SeriesVerdicts(NamedTuple):
    """The mirrors' answers for every series an operation's drawn cells touch."""

    round_trip_fails: "set[SeriesKey]"
    """The series whose C6 round-trip fails on the post-operation state."""
    pre_anchor: "Mapping[SeriesKey, tuple[int, str]]"
    """Each mutated `history.value` series' C6 anchor at operation start."""
    post_anchor: "Mapping[SeriesKey, tuple[int, str]]"
    """Each mutated `history.value` series' C6 anchor after the writes."""


def _series_verdicts(
    state: "CorruptState",
    populations: "Sequence[TablePopulation]",
    cells: "Iterable[tuple[int, int, str]]",
    fork_path: str,
    slice_at: int,
) -> _SeriesVerdicts:
    """One `round_trip_failures` call for every drawn cell's series and, when
    `history.value` cells were drawn, one `series_anchors` call each for
    their series before and after the writes. Every drawn cell counts,
    mutated or not (a NULL or a no-op transform), so the statements issued
    follow the draw's columns, never its outcome.

    Args:
        state: The working set, after this operation's write-back.
        populations: The operation's resolved-table populations, whose
            working tables are the operation-start state.
        cells: The drawn `(table_index, row_pos, column)` cells.
        fork_path: The sole branch's fork_path.
        slice_at: The sole branch's slice_at.

    Returns:
        The verdicts.

    Raises:
        CorruptError: A series was touched but the working `history` table
            is absent from `state` -- an engine-invariant breach.
    """
    touched: set[SeriesKey] = set()
    history_keys: set[SeriesKey] = set()
    pre_history: pa.Table | None = None
    for table_idx, row_pos, column in cells:
        population = populations[table_idx]
        key = _cell_series(population, row_pos, column)
        if key is None:
            continue
        touched.add(key)
        if population.working_table.spec.category == "fixed":
            history_keys.add(key)
            pre_history = population.working_table.data
    if not touched:
        return _SeriesVerdicts(set(), {}, {})
    conn = state.connection
    fails = series_key_set(
        round_trip_failures(
            conn, state, fork_path, slice_at, series_table(sorted(touched))
        )
    )
    if pre_history is None:
        return _SeriesVerdicts(fails, {}, {})
    history_series = series_table(sorted(history_keys))
    pre_anchor = anchors_by_series(
        series_anchors(conn, pre_history, fork_path, slice_at, history_series)
    )
    post_anchor = anchors_by_series(
        series_anchors(
            conn, state.tables["history"].data, fork_path, slice_at, history_series
        )
    )
    return _SeriesVerdicts(fails, pre_anchor, post_anchor)


def _cell_impact(
    column: str,
    table_spec: "TableSpec",
    post_value: object,
    sidecar: "Sidecar",
    round_trip_fails: bool,
) -> tuple["ImpactCode", ...]:
    """The impact rule for one mutated records/membership cell, against the
    post-operation working state (§ The impact rule). Never called for
    `history.value`; see `_history_value_impact`.

    records `prop__<p>`: `C6` iff the series' post-operation round-trip
    fails (`round_trip_fails`); `C16` iff `enum_value_undeclared`; the union
    of whichever hold. `presentation_id` / `elem__*`: never.
    """
    if not column.startswith("prop__"):
        return ("beyond-c1-c12",)
    kind = table_spec.record_kind
    assert kind is not None  # MutableColumns confines prop__ to records tables
    codes: list["ImpactCode"] = []
    if round_trip_fails:
        codes.append("C6")
    if enum_value_undeclared(sidecar, kind, column, post_value):
        codes.append("C16")
    return tuple(codes) if codes else ("beyond-c1-c12",)


def _history_value_impact(
    pre_row: dict[str, object],
    post_value: object,
    round_trip_fails: bool,
    pre_anchor: "tuple[int, str] | None",
    post_anchor: "tuple[int, str] | None",
) -> tuple["ImpactCode", ...]:
    """The impact rule for one mutated `history.value` cell (§ The impact rule).

    `C6` iff the mutated row held the series' anchor in the
    operation-start state (`pre_anchor`), or its post-mutation
    `(sim_time, value)` pair equals the post-operation anchor (`post_anchor`)
    -- and the post-operation round-trip fails for that series;
    `beyond-c1-c12` otherwise. A post-`slice_at` row can never satisfy either
    participation clause (an anchor is never past `slice_at`), so it always
    declares `beyond-c1-c12`. `history.value` never declares C12.

    Args:
        pre_row: The mutated row's pre-mutation content (at minimum kind,
            property, record_id, sim_time, value).
        post_value: The cell's post-mutation stored value.
        round_trip_fails: Whether the series' post-operation C6 round-trip
            fails.
        pre_anchor: The series' `(sim_time, value)` C6 anchor at operation
            start, or None when its C6 view was empty.
        post_anchor: The series' C6 anchor after this operation's writes, or
            None.

    Returns:
        `("C6",)` or `("beyond-c1-c12",)`.
    """
    sim_time = pre_row["sim_time"]
    assert isinstance(sim_time, int)
    assert isinstance(post_value, str)
    if not round_trip_fails:
        return ("beyond-c1-c12",)
    was_anchor = pre_anchor == (sim_time, pre_row["value"])
    becomes_anchor = post_anchor == (sim_time, post_value)
    if was_anchor or becomes_anchor:
        return ("C6",)
    return ("beyond-c1-c12",)


class MutateCellsCorrupter:
    """Corrupter for `kind: mutate_cells` -- rewrites a sampled set of value
    cells with one type-preserving mutation."""

    def apply(
        self,
        state: "CorruptState",
        operation: "CorruptOperation",
        rule: str,
        rng: "random.Random",
        fork_path: str,
        sidecar: "Sidecar",
    ) -> OperationOutcome:
        assert isinstance(operation, MutateCells)
        entries = operation.target.columns
        assert entries is not None
        table_names = resolve_target_tables(operation.target, sidecar)
        populations = resolve_pooled_populations(
            state, table_names, fork_path, operation.target.where
        )
        per_table_columns = tuple(
            tuple(
                match_column_entries(
                    entries,
                    mutation_eligible_columns(
                        operation.mutation, population.working_table.spec, sidecar
                    ),
                )
            )
            for population in populations
        )

        sentinel_cache: dict[tuple[str, str], object] = {}
        if isinstance(operation.mutation, MutationSentinel):
            sentinel_cache = sentinel_cast_cache(
                state,
                operation.mutation,
                populations,
                per_table_columns,
                rule,
                "mutate_cells",
            )

        pool = PooledCells(tuple(populations), per_table_columns)
        if operation.placement is not None:
            row_weights = derive_row_weights(
                state, operation.placement, placement_populations(populations), rng
            )
            weights = unit_row_weights(map(pool.locate, range(len(pool))), row_weights)
            drawn = draw_weighted_sample(weights, operation.amount, rng)
        else:
            drawn = draw_sample(len(pool), operation.amount, rng)
        units_selected = len(drawn)

        is_seeded = operation.mutation.kind in _SEEDED_MUTATION_KINDS
        domain_cache: dict[tuple[int, str], "frozenset[str]"] = {}
        donor_cache: dict[tuple[int, str, str, str], list[object]] = {}
        written_by_table: list[dict[tuple[int, str], object]] = [
            {} for _ in populations
        ]
        mutations: list[_Mutation] = []
        for unit_index in sorted(drawn):
            table_idx, row_pos, column = pool.locate(unit_index)
            population = populations[table_idx]
            # Slot (3): one mode draw per selected unit for the seeded kinds,
            # consumed before the no-mutation gate (a fixed function of the
            # selected-unit count).
            seed = rng.random() if is_seeded else None
            content = population.content
            written = written_by_table[table_idx]
            current = current_value(content, written, row_pos, column)
            if current is None:
                continue  # NULL-invariance: never mutated

            domain, donor_pool = _seed_inputs(
                state,
                operation.mutation,
                population,
                column,
                table_idx,
                row_pos,
                fork_path,
                sidecar,
                domain_cache,
                donor_cache,
            )
            post_value = transform(
                operation.mutation,
                current,
                population.table_name,
                column,
                sentinel_cache,
                seed,
                domain,
                donor_pool,
            )
            if post_value == current:
                continue  # no-mutation unit: not counted, no defect

            pre_row = {
                name: current_value(content, written, row_pos, name)
                for name in content.schema.names
            }
            mutations.append(_Mutation(table_idx, row_pos, column, pre_row, post_value))
            written[(row_pos, column)] = post_value

        write_back_written_cells(state, populations, written_by_table)

        slice_at = branch_slice_at(sidecar, fork_path)
        verdicts = _series_verdicts(
            state, populations, map(pool.locate, drawn), fork_path, slice_at
        )
        defect_class = _DEFECT_CLASS[operation.mutation.kind]
        defects: list[DefectRecord] = []
        for mutation in mutations:
            population = populations[mutation.table_idx]
            table_spec = population.working_table.spec
            key = _cell_series(population, mutation.row_pos, mutation.column)
            fails = key in verdicts.round_trip_fails
            if table_spec.category == "fixed":
                assert key is not None
                impact = _history_value_impact(
                    mutation.pre_row,
                    mutation.post_value,
                    fails,
                    verdicts.pre_anchor.get(key),
                    verdicts.post_anchor.get(key),
                )
            else:
                impact = _cell_impact(
                    mutation.column, table_spec, mutation.post_value, sidecar, fails
                )
            defects.append(
                DefectRecord.model_validate(
                    {
                        "class": defect_class,
                        "rule": rule,
                        "impact": impact,
                        "location": cell_locator(
                            population.table_name,
                            row_category_for_table(table_spec),
                            table_spec,
                            mutation.pre_row,
                            mutation.column,
                        ),
                    }
                )
            )

        return OperationOutcome(
            kind="mutate_cells",
            tables=tuple(table_names),
            units_selected=units_selected,
            units_affected=len(defects),
            defects=tuple(defects),
        )
