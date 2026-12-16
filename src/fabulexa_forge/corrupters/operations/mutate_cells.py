"""`mutate_cells`: wrong-value injection over a sampled set of value cells.

Each rewritten cell is reported as one draft of one `CellAct`; the engine
resolves its impact. A reference property's `history.value` that no longer names
a record also names the (kind, id) it orphans (`record_history_orphans`). See
`docs/architecture/corrupters.md` § What mutate_cells does for the per-kind
transform table.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from fabulexa_forge.config.models import (
    MutateCells,
    MutationOutOfDomain,
    MutationResample,
    MutationSentinel,
)
from fabulexa_forge.corrupters._shapes import row_category_for_table
from fabulexa_forge.corrupters.eligibility import (
    is_records_reference,
    mutation_eligible_columns,
)
from fabulexa_forge.corrupters.impact.drafts import AppliedOperation, DefectDraft
from fabulexa_forge.corrupters.operations._acts import (
    write_back_cells,
    written_cell_acts,
)
from fabulexa_forge.corrupters.operations._history_references import (
    HistoryRewrite,
    record_history_orphans,
)
from fabulexa_forge.corrupters.operations._mutations import (
    resample_donor_pool,
    sentinel_cast_cache,
    transform,
)
from fabulexa_forge.corrupters.operations._units import (
    PooledCells,
    cell_locator,
    current_value,
    placement_populations,
    property_name_for_prop_column,
    resolve_pooled_populations,
    unit_row_weights,
)
from fabulexa_forge.corrupters.selection import (
    derive_row_weights,
    draw_sample,
    draw_weighted_sample,
    match_column_entries,
    resolve_target_tables,
)

if TYPE_CHECKING:
    import random

    from fabulexa_forge.config.models import CorruptOperation, MutationSpec
    from fabulexa_forge.corrupters.operations._units import TablePopulation
    from fabulexa_forge.corrupters.state import CorruptState
    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar, TableSpec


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

_SEEDED_MUTATION_KINDS: frozenset[str] = frozenset(
    {"typo", "resample", "out_of_domain"}
)
"""RNG slot-(3): the mutation kinds that draw one `rng.random()` per selected
unit (edit position / donor index / candidate rotation). The other eight
kinds are deterministic transforms and draw nothing."""


def _history_value_series(
    population: "TablePopulation", column: str, row_pos: int
) -> tuple[str, str] | None:
    """The `(kind, property)` of a `history.value` cell's row: `resample`'s
    narrowing key (the pool is the same series' value population, never mixed
    across properties), and what tells a reference's value.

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


def _history_reference_column(
    population: "TablePopulation", column: str, row_pos: int, sidecar: "Sidecar"
) -> "ColumnSpec | None":
    """The reference property a `history.value` cell belongs to.

    Args:
        population: The cell's resolved table population.
        column: The cell's resolved column.
        row_pos: The cell's canonical-order row position.
        sidecar: The source emit's sidecar.

    Returns:
        The property's `prop__<p>` column, or None when `column` is not
        `history.value` or the property is not a reference.
    """
    series = _history_value_series(population, column, row_pos)
    if series is None:
        return None
    kind, property_name = series
    col = sidecar.column(f"records__{kind}", f"prop__{property_name}")
    return col if is_records_reference(col) else None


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
    ) -> AppliedOperation:
        assert isinstance(operation, MutateCells)
        entries = operation.target.columns
        assert entries is not None
        table_names = resolve_target_tables(operation.target, sidecar)
        populations = resolve_pooled_populations(
            state, table_names, fork_path, operation.target.where, sidecar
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
        defect_class = _DEFECT_CLASS[operation.mutation.kind]
        drafts: list[DefectDraft] = []
        rewrites: list[HistoryRewrite] = []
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
            written[(row_pos, column)] = post_value
            reference = _history_reference_column(population, column, row_pos, sidecar)
            if reference is not None:
                rewrites.append(
                    HistoryRewrite(
                        draft=len(drafts),
                        column=reference,
                        old_text=str(current),
                        new_text=str(post_value),
                        seed=0.0 if seed is None else seed,
                    )
                )
            table_spec = population.working_table.spec
            drafts.append(
                DefectDraft(
                    defect_class=defect_class,
                    rule=rule,
                    location=cell_locator(
                        population.table_name,
                        row_category_for_table(table_spec),
                        table_spec,
                        pre_row,
                        column,
                    ),
                    acts=written_cell_acts(population, written, row_pos, (column,)),
                )
            )

        before = write_back_cells(state, populations, written_by_table)
        orphaned = record_history_orphans(state, rewrites, operation.mutation, sidecar)
        for index, pair in orphaned.items():
            drafts[index] = replace(drafts[index], orphaned=pair)

        return AppliedOperation(
            kind="mutate_cells",
            tables=tuple(table_names),
            units_selected=units_selected,
            units_affected=len(drafts),
            drafts=tuple(drafts),
            before=before,
        )
