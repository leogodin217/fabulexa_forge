"""`duplicate_rows`: exact, near-duplicate, or conflicting-duplicate row injection.

Each copy is reported as one draft of one `RowAddedAct` naming the columns its
jitter or mutation changed; the engine resolves its impact. See
`docs/architecture/corrupters.md` § `duplicate_rows` -- the `mutation` mode,
for the perturbation semantics this handler implements.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fabulexa_forge.config.models import (
    DuplicateRows,
    MutationOutOfDomain,
    MutationResample,
    MutationSentinel,
    MutationTypo,
)
from fabulexa_forge.corrupters._shapes import row_category_for_table
from fabulexa_forge.corrupters.impact.drafts import (
    AppliedOperation,
    DefectDraft,
    RowAddedAct,
)
from fabulexa_forge.corrupters.operations._acts import append_rows
from fabulexa_forge.corrupters.operations._mutations import (
    resample_donor_pool,
    sentinel_cast_cache,
    transform,
)
from fabulexa_forge.corrupters.operations._units import (
    PooledRows,
    draw_delta,
    draw_pooled_rows,
    property_name_for_prop_column,
    resolve_pooled_populations,
    row_dict,
    row_locator,
)
from fabulexa_forge.corrupters.selection import (
    match_column_entries,
    resolve_target_tables,
)
from fabulexa_forge.corrupters.validate import (
    conflict_eligible_columns,
    is_jitter_eligible,
)

if TYPE_CHECKING:
    import random

    from fabulexa_forge.config.models import CorruptOperation, MutationSpec
    from fabulexa_forge.corrupters.operations._units import TablePopulation
    from fabulexa_forge.corrupters.state import CorruptState
    from fabulexa_forge.reader.sidecar import Sidecar, TableSpec


def _perturb_value(value: object, delta: float, duckdb_type: str) -> object:
    """Apply one jitter delta to a non-NULL numeric payload cell.

    A DOUBLE cell stores `value + delta` as-is; a BIGINT cell stores
    `round(value + delta)` (round-half-to-even) back in the integer type, so
    the column keeps its type. A delta may vanish in the store (|delta| < 0.5
    on BIGINT, or float absorption on DOUBLE) — the caller still injects the
    copy; only the copy's transformed columns follow the actual-divergence
    rule.
    """
    if duckdb_type.upper() == "BIGINT":
        assert isinstance(value, int)
        return round(value + delta)
    assert isinstance(value, (int, float))
    return float(value) + delta


def _duplicate_domain_for_column(
    column: str, table_spec: "TableSpec", sidecar: "Sidecar"
) -> "frozenset[str]":
    """`out_of_domain`'s declared domain values for one conflict-eligible
    `prop__<p>` column. Presence is guaranteed by `conflict_eligible_columns`'
    enum-domain gate."""
    kind = table_spec.record_kind
    assert kind is not None
    property_name = property_name_for_prop_column(column)
    return frozenset(sidecar.enum_domains()[kind][property_name])


def _duplicate_seed_inputs(
    state: "CorruptState",
    mutation: "MutationSpec",
    population: "TablePopulation",
    column: str,
    table_idx: int,
    fork_path: str,
    sidecar: "Sidecar",
    domain_cache: dict[tuple[int, str], "frozenset[str]"],
    donor_cache: dict[tuple[int, str], list[object]],
) -> tuple["frozenset[str] | None", list[object] | None]:
    """The per-column `(domain, donor_pool)` inputs `transform` needs for the
    seeded kinds, computed once per (table, column) and cached. Never
    narrowed to a history series -- `conflict_eligible_columns` excludes
    fixed-category tables, so `duplicate_rows.mutation` never targets
    `history.value`.

    Args:
        state: The run's working set, whose connection runs its statements.
        mutation: The operation's mutation spec.
        population: The row's resolved table population.
        column: The matched column.
        table_idx: The row's resolved-table index (the cache key's table half).
        fork_path: The sole branch's fork_path.
        sidecar: The source emit's sidecar.
        domain_cache: `out_of_domain`'s domain cache, mutated in place.
        donor_cache: `resample`'s donor-pool cache, mutated in place.

    Returns:
        `(domain, None)` for `out_of_domain`, `(None, donor_pool)` for
        `resample`, `(None, None)` for every other kind.
    """
    key = (table_idx, column)
    if isinstance(mutation, MutationOutOfDomain):
        if key not in domain_cache:
            domain_cache[key] = _duplicate_domain_for_column(
                column, population.working_table.spec, sidecar
            )
        return domain_cache[key], None
    if isinstance(mutation, MutationResample):
        if key not in donor_cache:
            donor_cache[key] = resample_donor_pool(
                state, population.working_table, fork_path, column, None
            )
        return None, donor_cache[key]
    return None, None


class DuplicateRowsCorrupter:
    """Corrupter for `kind: duplicate_rows` — exact, near-duplicate, or
    conflicting-duplicate injection."""

    def apply(
        self,
        state: "CorruptState",
        operation: "CorruptOperation",
        rule: str,
        rng: "random.Random",
        fork_path: str,
        sidecar: "Sidecar",
    ) -> AppliedOperation:
        assert isinstance(operation, DuplicateRows)
        table_names = resolve_target_tables(operation.target, sidecar)
        populations = resolve_pooled_populations(
            state, table_names, fork_path, operation.target.where
        )
        jitter = operation.jitter
        mutation = operation.mutation
        if jitter is not None:
            entries = operation.target.columns
            assert entries is not None
            per_table_columns = [
                match_column_entries(
                    entries,
                    [
                        col.name
                        for col in population.working_table.spec.columns
                        if is_jitter_eligible(col)
                    ],
                )
                for population in populations
            ]
            table_included = [len(columns) > 0 for columns in per_table_columns]
        elif mutation is not None:
            entries = operation.target.columns
            assert entries is not None
            per_table_columns = [
                match_column_entries(
                    entries,
                    conflict_eligible_columns(
                        mutation, population.working_table.spec, sidecar
                    ),
                )
                for population in populations
            ]
            table_included = [len(columns) > 0 for columns in per_table_columns]
        else:
            per_table_columns = [[] for _ in populations]
            table_included = [True for _ in populations]

        pool = PooledRows(tuple(populations), tuple(table_included))
        drawn = draw_pooled_rows(
            state, pool, operation.placement, operation.amount, rng
        )
        units_selected = len(drawn)

        sentinel_cache: dict[tuple[str, str], object] = {}
        if isinstance(mutation, MutationSentinel):
            sentinel_cache = sentinel_cast_cache(
                state, mutation, populations, per_table_columns, rule, "duplicate_rows"
            )
        is_seeded = isinstance(
            mutation, MutationTypo | MutationResample | MutationOutOfDomain
        )
        domain_cache: dict[tuple[int, str], "frozenset[str]"] = {}
        donor_cache: dict[tuple[int, str], list[object]] = {}

        if mutation is not None:
            defect_class = "conflicting_duplicate_row"
        elif jitter is not None:
            defect_class = "near_duplicate_row"
        else:
            defect_class = "duplicate_row"

        new_rows_by_table: list[list[dict[str, object]]] = [[] for _ in populations]
        drafts: list[DefectDraft] = []
        for table_idx, row_pos in drawn:
            population = populations[table_idx]
            columns_by_name = {
                col.name: col for col in population.working_table.spec.columns
            }
            original = row_dict(population.content, row_pos)
            new_row = dict(original)
            if jitter is not None:
                for column in per_table_columns[table_idx]:
                    value = original[column]
                    if value is None:
                        continue
                    delta = draw_delta(jitter, rng)
                    new_row[column] = _perturb_value(
                        value, delta, columns_by_name[column].type
                    )
            elif mutation is not None:
                for column in per_table_columns[table_idx]:
                    seed = rng.random() if is_seeded else None
                    value = original[column]
                    if value is None:
                        continue
                    domain, donor_pool = _duplicate_seed_inputs(
                        state,
                        mutation,
                        population,
                        column,
                        table_idx,
                        fork_path,
                        sidecar,
                        domain_cache,
                        donor_cache,
                    )
                    stored = transform(
                        mutation,
                        value,
                        population.table_name,
                        column,
                        sentinel_cache,
                        seed,
                        domain,
                        donor_pool,
                    )
                    if stored == value:
                        continue
                    new_row[column] = stored
            new_rows_by_table[table_idx].append(new_row)
            table_spec = population.working_table.spec
            drafts.append(
                DefectDraft(
                    defect_class=defect_class,
                    rule=rule,
                    location=row_locator(
                        population.table_name,
                        row_category_for_table(table_spec),
                        table_spec,
                        new_row,
                    ),
                    acts=(
                        RowAddedAct(
                            table=population.table_name,
                            row=new_row,
                            transformed=tuple(
                                column
                                for column in per_table_columns[table_idx]
                                if new_row[column] != original[column]
                            ),
                        ),
                    ),
                )
            )

        before = append_rows(state, populations, new_rows_by_table)

        return AppliedOperation(
            kind="duplicate_rows",
            tables=tuple(table_names),
            units_selected=units_selected,
            units_affected=len(drafts),
            drafts=tuple(drafts),
            before=before,
        )
