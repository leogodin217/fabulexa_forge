"""`duplicate_rows`: exact, near-duplicate, or conflicting-duplicate row injection.

See `docs/architecture/corrupters.md` § What each operation breaks, and the
impact it declares, and § `duplicate_rows` -- the `mutation` mode, for the
impact rules and perturbation semantics this handler implements.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

import pyarrow as pa

from fabulexa_forge.config.models import (
    DuplicateRows,
    MutationOutOfDomain,
    MutationResample,
    MutationSentinel,
    MutationTypo,
)
from fabulexa_forge.corrupters.manifest import DefectRecord
from fabulexa_forge.corrupters.mirrors import (
    anchors_by_series,
    present_series_keys,
    series_anchors,
    series_table,
)
from fabulexa_forge.corrupters.operations._impact import (
    PooledRows,
    branch_slice_at,
    draw_delta,
    draw_pooled_rows,
    enum_value_undeclared,
    is_pinned_record_id,
    property_name_for_prop_column,
    resolve_pooled_populations,
    row_category_for_table,
    row_dict,
    row_locator,
)
from fabulexa_forge.corrupters.operations._mutations import (
    resample_donor_pool,
    sentinel_cast_cache,
    transform,
)
from fabulexa_forge.corrupters.selection import (
    match_column_entries,
    resolve_target_tables,
)
from fabulexa_forge.corrupters.state import OperationOutcome, WorkingTable
from fabulexa_forge.corrupters.validate import (
    conflict_eligible_columns,
    is_jitter_eligible,
)
from fabulexa_forge.reader.conformance import _ROUND_TRIPPABLE_TYPES

if TYPE_CHECKING:
    import random
    from collections.abc import Iterable, Mapping, Sequence

    from fabulexa_forge.config.models import (
        CorruptOperation,
        Distribution,
        MutationSpec,
    )
    from fabulexa_forge.corrupters.manifest import ImpactCode
    from fabulexa_forge.corrupters.operations._impact import (
        SeriesKey,
        TablePopulation,
    )
    from fabulexa_forge.corrupters.state import CorruptState
    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar, TableSpec


def _perturb_value(value: object, delta: float, duckdb_type: str) -> object:
    """Apply one jitter delta to a non-NULL numeric payload cell.

    A DOUBLE cell stores `value + delta` as-is; a BIGINT cell stores
    `round(value + delta)` (round-half-to-even) back in the integer type, so
    the column keeps its type. A delta may vanish in the store (|delta| < 0.5
    on BIGINT, or float absorption on DOUBLE) — the caller still injects the
    copy; only the declared impact follows the actual-divergence rule.
    """
    if duckdb_type.upper() == "BIGINT":
        assert isinstance(value, int)
        return round(value + delta)
    assert isinstance(value, (int, float))
    return float(value) + delta


def _exact_duplicate_impact(
    table_spec: "TableSpec", sidecar: "Sidecar", record_id: str
) -> tuple["ImpactCode", ...]:
    """C9 iff the target is a `records__<kind>` table and `record_id` is
    pinned; beyond-c1-c12 otherwise (duplicating a membership/history row, or
    a non-pinned records row, can never trip C9)."""
    if (
        table_spec.category == "records"
        and table_spec.record_kind is not None
        and is_pinned_record_id(sidecar, table_spec.record_kind, record_id)
    ):
        return ("C9",)
    return ("beyond-c1-c12",)


class _Copy(NamedTuple):
    """One drawn copy: its resolved table, the copy's content, the source
    row's record_id, and each transformed column's `(original, stored)`."""

    table_idx: int
    new_row: dict[str, object]
    record_id: str
    changed: dict[str, tuple[object, object]]


def _changed_prop_series(
    table_spec: "TableSpec",
    record_id: str,
    changed: "Mapping[str, tuple[object, object]]",
) -> "Iterable[SeriesKey]":
    """The `(kind, property, record_id)` series of each `prop__` column the
    copy actually changed (`original != stored`) -- the series whose C6
    verdict the near / conflict rules consult."""
    kind = table_spec.record_kind
    if kind is None:
        return
    for column, (original, stored) in changed.items():
        if column.startswith("prop__") and original != stored:
            yield (kind, property_name_for_prop_column(column), record_id)


def _near_duplicate_impact(
    table_spec: "TableSpec",
    sidecar: "Sidecar",
    record_id: str,
    present: "set[SeriesKey]",
    perturbed: "Mapping[str, tuple[object, object]]",
) -> tuple["ImpactCode", ...]:
    """Recompute the firing set for a near-duplicate (never inherits the
    exact case's codes): C9 iff pinned (the same rule as exact), unioned with
    C6 iff a perturbed records `prop__` has a history series for its property
    (in `present`) and the perturbation actually changed the stored value
    (actual-divergence rule — a vanished delta never declares C6).
    beyond-c1-c12 iff that union is empty.
    """
    codes: set["ImpactCode"] = set()
    if (
        table_spec.category == "records"
        and table_spec.record_kind is not None
        and is_pinned_record_id(sidecar, table_spec.record_kind, record_id)
    ):
        codes.add("C9")
    if any(
        key in present for key in _changed_prop_series(table_spec, record_id, perturbed)
    ):
        codes.add("C6")
    if not codes:
        return ("beyond-c1-c12",)
    return tuple(sorted(codes))


def _conflict_c6_eligible(col_spec: "ColumnSpec") -> bool:
    """Whether `col_spec` is `history_tracked` with a round-trippable current
    type -- the C6 oracle's own gates, stated explicitly here because
    `mutation`'s any-type kinds (unlike numeric `jitter`) can target a
    non-round-trippable tracked column."""
    return bool(col_spec.history_tracked) and (
        col_spec.type.upper().strip() in _ROUND_TRIPPABLE_TYPES
    )


def _conflict_duplicate_impact(
    table_spec: "TableSpec",
    sidecar: "Sidecar",
    record_id: str,
    anchored: "set[SeriesKey]",
    mutated: "Mapping[str, tuple[object, object]]",
) -> tuple["ImpactCode", ...]:
    """Recompute the firing set for a conflicting duplicate (never inherits
    the exact/near cases' codes): C9 iff pinned (the shipped exact/near
    rule), unioned with C6 iff a mutated records `prop__` is
    `_conflict_c6_eligible` and the copy's record has a non-empty C6 view
    for that series (in `anchored`, the series with a C6 anchor) and the
    mutation actually changed the stored value, unioned with C16 iff a mutated
    enum-domained `prop__` takes a value outside its declared options
    (`enum_value_undeclared`). beyond-c1-c12 iff that union is empty.
    """
    codes: set["ImpactCode"] = set()
    if (
        table_spec.category == "records"
        and table_spec.record_kind is not None
        and is_pinned_record_id(sidecar, table_spec.record_kind, record_id)
    ):
        codes.add("C9")
    kind = table_spec.record_kind
    columns_by_name = {col.name: col for col in table_spec.columns}
    for column, (original, stored) in mutated.items():
        if not column.startswith("prop__") or original == stored:
            continue
        if (
            kind is not None
            and _conflict_c6_eligible(columns_by_name[column])
            and (kind, property_name_for_prop_column(column), record_id) in anchored
        ):
            codes.add("C6")
        if kind is not None and enum_value_undeclared(sidecar, kind, column, stored):
            codes.add("C16")
    if not codes:
        return ("beyond-c1-c12",)
    return tuple(sorted(codes))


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


def _series_verdicts(
    state: "CorruptState",
    sidecar: "Sidecar",
    populations: "Sequence[TablePopulation]",
    copies: "Sequence[_Copy]",
    fork_path: str,
    jitter: "Distribution | None",
    mutation: "MutationSpec | None",
) -> set["SeriesKey"]:
    """The C6 series verdicts the copies' impact rules consult, for every
    changed `prop__` series of every copy at once, against the working
    `history` as of the operation's start: near-duplicates (`jitter`) --
    the series `history` carries (one `series_present` call); conflicting
    duplicates (`mutation`) -- the series with a C6 anchor (one
    `series_anchors` call; none without a `history` table); exact
    duplicates consult none.

    Args:
        state: The working set, as of the operation's start.
        sidecar: The source sidecar, for the conflict mode's slice_at.
        populations: The operation's resolved-table populations.
        copies: The drawn copies, with their changed columns.
        fork_path: The sole branch's fork_path.
        jitter: The near-duplicate jitter, or None.
        mutation: The conflicting-duplicate mutation, or None.

    Returns:
        The series satisfying the mode's C6 predicate.
    """
    touched = [
        key
        for copy in copies
        for key in _changed_prop_series(
            populations[copy.table_idx].working_table.spec,
            copy.record_id,
            copy.changed,
        )
    ]
    if jitter is not None:
        return present_series_keys(state, fork_path, touched)
    history_working = state.tables.get("history")
    if mutation is None or history_working is None:
        return set()
    # Only the mutation-mode C6 gate needs slice_at; exact/near modes never
    # call branch_slice_at, so their tests need no branches entry.
    anchors = series_anchors(
        state.connection,
        history_working.data,
        fork_path,
        branch_slice_at(sidecar, fork_path),
        series_table(sorted(set(touched))),
    )
    return set(anchors_by_series(anchors))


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
    ) -> OperationOutcome:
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

        copies: list[_Copy] = []
        for table_idx, row_pos in drawn:
            population = populations[table_idx]
            columns_by_name = {
                col.name: col for col in population.working_table.spec.columns
            }
            original = row_dict(population.content, row_pos)
            record_id = original["record_id"]
            assert isinstance(record_id, str)
            new_row = dict(original)
            changed: dict[str, tuple[object, object]] = {}
            if jitter is not None:
                for column in per_table_columns[table_idx]:
                    value = original[column]
                    if value is None:
                        continue
                    delta = draw_delta(jitter, rng)
                    stored = _perturb_value(value, delta, columns_by_name[column].type)
                    new_row[column] = stored
                    changed[column] = (value, stored)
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
                    changed[column] = (value, stored)
            copies.append(_Copy(table_idx, new_row, record_id, changed))

        verdicts = _series_verdicts(
            state, sidecar, populations, copies, fork_path, jitter, mutation
        )
        new_rows_by_table: list[list[dict[str, object]]] = [[] for _ in populations]
        defects: list[DefectRecord] = []
        for copy in copies:
            population = populations[copy.table_idx]
            table_spec = population.working_table.spec
            if jitter is not None:
                impact = _near_duplicate_impact(
                    table_spec, sidecar, copy.record_id, verdicts, copy.changed
                )
            elif mutation is not None:
                impact = _conflict_duplicate_impact(
                    table_spec, sidecar, copy.record_id, verdicts, copy.changed
                )
            else:
                impact = _exact_duplicate_impact(table_spec, sidecar, copy.record_id)
            new_rows_by_table[copy.table_idx].append(copy.new_row)
            row_category = row_category_for_table(table_spec)
            defects.append(
                DefectRecord.model_validate(
                    {
                        "class": defect_class,
                        "rule": rule,
                        "impact": impact,
                        "location": row_locator(
                            population.table_name,
                            row_category,
                            table_spec,
                            copy.new_row,
                        ),
                    }
                )
            )

        for table_idx, population in enumerate(populations):
            new_rows = new_rows_by_table[table_idx]
            if not new_rows:
                continue
            schema = population.working_table.data.schema
            new_rows_table = pa.Table.from_pylist(new_rows, schema=schema)
            new_data = pa.concat_tables([population.working_table.data, new_rows_table])
            state.tables[population.table_name] = WorkingTable(
                spec=population.working_table.spec, data=new_data
            )

        return OperationOutcome(
            kind="duplicate_rows",
            tables=tuple(table_names),
            units_selected=units_selected,
            units_affected=len(defects),
            defects=tuple(defects),
        )
