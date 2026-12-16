"""Emit-dependent business rules for a `CorruptConfig`, checked before any read.

`validate_corrupt_config` resolves each operation's table selector once
against the (static) sidecar table set via `resolve_target_tables`, then
simulates the run's catalog evolution statically — the source sidecar's
`TableSpec`s with each `schema_drift`'s rename / retype / drop folded in, in
operation order — and checks every rule (column-pattern matching, `where`-key
existence, the `where` and placement values, and drift-specific rules) against
every resolved table's schema *as of its position*, so a bad config fails
cleanly, before any table is materialized or written. See
`docs/architecture/corrupters.md` § Validation Rules.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from fabulexa_forge.config.models import (
    ClusteredTemporal,
    Correlated,
    DangleReference,
    DeleteRows,
    DistortIntervals,
    DropEvents,
    DuplicateRows,
    EntityScoped,
    FreezeSeries,
    InsertRows,
    MispointReference,
    MistypeReference,
    MutateCells,
    NullCells,
    SchemaDrift,
    ShiftSimTime,
)
from fabulexa_forge.corrupters.eligibility import (
    conflict_eligible_columns,
    insert_eligible_columns,
    is_nullable_column,
    is_records_reference,
    is_reference_column,
    jitter_eligible_columns,
    mutation_eligible_columns,
)
from fabulexa_forge.corrupters.selection import (
    match_column_entries,
    resolve_target_tables,
)
from fabulexa_forge.corrupters.where_checks import (
    check_placement_value,
    check_where_values,
    written_columns,
)
from fabulexa_forge.errors import CorruptValidationError

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from fabulexa_forge.config.models import CorruptConfig, PredicateValue
    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar, TableSpec


def _is_drift_eligible(col: "ColumnSpec") -> bool:
    """DriftColumnsNonStructural: whether `col` is a payload column
    schema_drift may rename/retype/drop.

    Positively enumerated: a records `prop__*` column that is not a reference,
    fixed or any-kind (an enum-domained one included), or a membership `elem__*`
    column. Every other column — the structural prefixes, all `history` columns,
    and every reference column — is ineligible.

    Args:
        col: The column's current (evolved) ColumnSpec.

    Returns:
        True iff `col` is drift-eligible.
    """
    if col.name.startswith("prop__"):
        return not is_records_reference(col)
    return col.name.startswith("elem__")


def _drift_category(name: str) -> str | None:
    """The schema_drift structural category a column name belongs to.

    Args:
        name: A column name.

    Returns:
        "prop__" for a records prop__* column, "elem__" for a membership
        elem__* column, None otherwise.
    """
    if name.startswith("prop__"):
        return "prop__"
    if name.startswith("elem__"):
        return "elem__"
    return None


def _check_columns_exist(
    spec: "TableSpec", columns: "Iterable[str]", op_index: int
) -> None:
    """ColumnsExist: every name in `columns` is a column of `spec` as of this
    operation's position. Retained for `schema_drift`'s exact-name
    rename_to / retype_to / drop maps; `target.columns` existence now goes
    through `ColumnEntriesMatch`.

    Args:
        spec: The table's current (evolved) TableSpec.
        columns: The column names the operation names.
        op_index: The operation's 0-based position, for the error message.

    Raises:
        CorruptValidationError: A name in `columns` is not a current column.
    """
    names = {col.name for col in spec.columns}
    for col in columns:
        if col not in names:
            raise CorruptValidationError(
                f"operation[{op_index}]: table {spec.name!r} has no column {col!r}"
            )


def _check_where_columns_exist(
    resolved_specs: "Sequence[TableSpec]",
    where: "Mapping[str, PredicateValue] | None",
    op_index: int,
) -> None:
    """WhereColumnsExist (generalized): every `target.where` key is a current
    column of >= 1 resolved table.

    Args:
        resolved_specs: The operation's resolved tables' current TableSpecs.
        where: The operation's target.where, or None.
        op_index: The operation's 0-based position, for the error message.

    Raises:
        CorruptValidationError: A `where` key is a column of no resolved table.
    """
    if not where:
        return
    for col in where:
        if not any(col in {c.name for c in spec.columns} for spec in resolved_specs):
            raise CorruptValidationError(
                f"operation[{op_index}]: where names unknown column {col!r}"
                " in any resolved table"
            )


def _check_history_only_target(
    resolved_names: "Sequence[str]", op_index: int, kind: str
) -> None:
    """HistoryOnlyTarget: a family-C operation's target resolves to the
    fixed-category `history` table only.

    Args:
        resolved_names: The operation's resolved table names.
        op_index: The operation's 0-based position, for the error message.
        kind: The operation's `kind` literal, for the error message.

    Raises:
        CorruptValidationError: A resolved table other than `history` is
            present (including the all-history-plus-another-table case).
    """
    if list(resolved_names) != ["history"]:
        raise CorruptValidationError(
            f"operation {op_index} ({kind}): target must resolve to the"
            f" history table only; resolved {list(resolved_names)}"
        )


def _check_non_history_target(
    resolved_specs: "Sequence[TableSpec]", op_index: int
) -> None:
    """NonHistoryTarget: every resolved table of a `delete_rows` operation is
    records- or membership-category — never fixed-category (`history`
    removal is `drop_events`' alone).

    Args:
        resolved_specs: The operation's resolved tables' current TableSpecs.
        op_index: The operation's 0-based position, for the error message.

    Raises:
        CorruptValidationError: A resolved table is fixed-category.
    """
    for spec in resolved_specs:
        if spec.category == "fixed":
            raise CorruptValidationError(
                f"operation[{op_index}]: delete_rows target resolves to"
                f" fixed-category table {spec.name!r}; history removal is"
                " drop_events' alone"
            )


def _check_records_category_target(
    resolved_specs: "Sequence[TableSpec]", op_index: int
) -> None:
    """RecordsCategoryTarget: every resolved table of an `insert_rows`
    operation is records-category.

    Args:
        resolved_specs: The operation's resolved tables' current TableSpecs.
        op_index: The operation's 0-based position, for the error message.

    Raises:
        CorruptValidationError: A resolved table is not records-category.
    """
    for spec in resolved_specs:
        if spec.category != "records":
            raise CorruptValidationError(
                f"operation[{op_index}]: insert_rows target resolves to"
                f" non-records-category table {spec.name!r}"
            )


def _check_membership_only_target(
    resolved_specs: "Sequence[TableSpec]", op_index: int
) -> None:
    """MembershipOnlyTarget: every resolved table of a `distort_intervals`
    operation is membership-category -- `history` and records-category
    tables have no membership intervals.

    Args:
        resolved_specs: The operation's resolved tables' current TableSpecs.
        op_index: The operation's 0-based position, for the error message.

    Raises:
        CorruptValidationError: A resolved table is not membership-category.
    """
    for spec in resolved_specs:
        if spec.category != "membership":
            raise CorruptValidationError(
                f"operation {op_index} (distort_intervals): target must"
                f" resolve to membership-category tables only; got {spec.name!r}"
            )


def _first_unmatched_entry(
    entries: "Sequence[str]", per_table_eligible: "Sequence[Sequence[str]]"
) -> str | None:
    """The first `target.columns` entry matching no eligible column in any
    resolved table.

    Args:
        entries: The operation's `target.columns` entries, exact or pattern.
        per_table_eligible: Each resolved table's eligible columns, in
            resolution order.

    Returns:
        The first dead entry, or None when every entry matches somewhere.
    """
    for entry in entries:
        if not any(
            match_column_entries([entry], eligible) for eligible in per_table_eligible
        ):
            return entry
    return None


def _unmatched_entry_error(
    entry: str,
    operation_label: str,
    eligible_label: str,
    resolved_specs: "Sequence[TableSpec]",
    *,
    unmatched_label: str,
) -> CorruptValidationError:
    """The refusal for a `target.columns` entry no resolved table's eligible
    columns match (decision 9).

    Args:
        entry: The unmatched `target.columns` entry (exact name or pattern).
        operation_label: The reference refusal's prefix,
            `operation <i> (<operation>)`.
        eligible_label: The class's existing wording, e.g. "typo-eligible",
            "eligible", "insert-eligible".
        resolved_specs: The operation's resolved tables' current TableSpecs, in
            resolution order.
        unmatched_label: The class's existing prefix for a non-reference
            entry -- `operation_label` for mutate_cells and conflict
            duplicate_rows, `operation[<i>]` for jitter duplicate_rows and
            insert_rows resample.

    Returns:
        When `entry` matches a reference column (`is_reference_column`) of a
        resolved table: the error naming the first such '<table>.<column>' and
        saying a value operation never rewrites a reference id, with
        dangle_reference / mispoint_reference / mistype_reference /
        null_cells as what to use. Otherwise the class's existing text, unchanged.
    """
    for spec in resolved_specs:
        references = [col.name for col in spec.columns if is_reference_column(col)]
        matched = match_column_entries([entry], references)
        if matched:
            return CorruptValidationError(
                f"{operation_label}: columns entry {entry!r} names reference"
                f" column '{spec.name}.{matched[0]}'; a value operation never"
                " rewrites a reference id (dangle_reference, mispoint_reference or"
                " mistype_reference breaks a reference, null_cells removes one)"
            )
    return CorruptValidationError(
        f"{unmatched_label}: columns entry {entry!r} matches no {eligible_label}"
        " column in any resolved table"
    )


def _check_phantom_resample_columns(
    operation: "InsertRows",
    resolved_specs: "Sequence[TableSpec]",
    op_index: int,
) -> None:
    """PhantomResampleColumns: with `target.columns` present, every entry
    matches >= 1 insert-eligible column in >= 1 resolved table -- a dead
    entry is a misconfiguration.

    Args:
        operation: The parsed insert_rows operation (target.columns present).
        resolved_specs: The operation's resolved tables' current TableSpecs.
        op_index: The operation's 0-based position, for the error message.

    Raises:
        CorruptValidationError: An entry matches zero insert-eligible columns
            in every resolved table.
    """
    entries = operation.target.columns
    assert entries is not None
    per_table_eligible = [insert_eligible_columns(spec) for spec in resolved_specs]
    unmatched = _first_unmatched_entry(entries, per_table_eligible)
    if unmatched is not None:
        raise _unmatched_entry_error(
            unmatched,
            f"operation {op_index} (insert_rows)",
            "insert-eligible",
            resolved_specs,
            unmatched_label=f"operation[{op_index}]",
        )


def _eligible_columns_for_operation(
    operation: "NullCells | DuplicateRows | DangleReference | MispointReference"
    " | MistypeReference",
    spec: "TableSpec",
) -> list[str]:
    """The operation's eligible working columns of `spec` — the match domain
    `ColumnEntriesMatch` matches `target.columns` entries against.

    Args:
        operation: The parsed operation (target.columns present).
        spec: One resolved table's current (evolved) TableSpec.

    Returns:
        NullableColumns for `null_cells`, ReferenceColumns for
        `dangle_reference` / `mispoint_reference` / `mistype_reference`,
        JitterColumnsNumeric for jitter-mode `duplicate_rows` (mutation mode
        routes through `_check_conflict_mutable_columns` instead, never
        reaching here).
    """
    if isinstance(operation, NullCells):
        return [col.name for col in spec.columns if is_nullable_column(col.name)]
    if isinstance(operation, DangleReference | MispointReference | MistypeReference):
        return [col.name for col in spec.columns if is_reference_column(col)]
    assert operation.jitter is not None
    return jitter_eligible_columns(spec)


def _check_column_entries_match(
    operation: "NullCells | DuplicateRows | DangleReference | MispointReference"
    " | MistypeReference",
    resolved_specs: "Sequence[TableSpec]",
    op_index: int,
) -> None:
    """ColumnEntriesMatch: every `target.columns` entry matches >= 1
    operation-eligible column in >= 1 resolved table.

    Args:
        operation: The parsed operation (target.columns present).
        resolved_specs: The operation's resolved tables' current TableSpecs.
        op_index: The operation's 0-based position, for the error message.

    Raises:
        CorruptValidationError: An entry matches zero eligible columns in
            every resolved table.
    """
    entries = operation.target.columns
    assert entries is not None
    per_table_eligible = [
        _eligible_columns_for_operation(operation, spec) for spec in resolved_specs
    ]
    unmatched = _first_unmatched_entry(entries, per_table_eligible)
    if unmatched is None:
        return
    if isinstance(operation, DuplicateRows):
        raise _unmatched_entry_error(
            unmatched,
            f"operation {op_index} (duplicate_rows)",
            "eligible",
            resolved_specs,
            unmatched_label=f"operation[{op_index}]",
        )
    raise CorruptValidationError(
        f"operation[{op_index}]: columns entry {unmatched!r} matches no"
        " eligible column in any resolved table"
    )


def _check_mutable_columns(
    operation: MutateCells,
    resolved_specs: "Sequence[TableSpec]",
    op_index: int,
    sidecar: "Sidecar",
) -> None:
    """MutableColumns: every `target.columns` entry matches >= 1
    mutation-eligible column in >= 1 resolved table.

    Args:
        operation: The parsed mutate_cells operation (target.columns present).
        resolved_specs: The operation's resolved tables' current TableSpecs.
        op_index: The operation's 0-based position, for the error message.
        sidecar: The source sidecar, for the out_of_domain enum-domain gate.

    Raises:
        CorruptValidationError: An entry matches zero eligible columns in
            every resolved table.
    """
    entries = operation.target.columns
    assert entries is not None
    per_table_eligible = [
        mutation_eligible_columns(operation.mutation, spec, sidecar)
        for spec in resolved_specs
    ]
    unmatched = _first_unmatched_entry(entries, per_table_eligible)
    if unmatched is not None:
        operation_label = f"operation {op_index} (mutate_cells)"
        raise _unmatched_entry_error(
            unmatched,
            operation_label,
            f"{operation.mutation.kind}-eligible",
            resolved_specs,
            unmatched_label=operation_label,
        )


def _check_conflict_mutable_columns(
    operation: "DuplicateRows",
    resolved_specs: "Sequence[TableSpec]",
    op_index: int,
    sidecar: "Sidecar",
) -> None:
    """ConflictMutableColumns: with `mutation` present, every `target.columns`
    entry matches >= 1 conflict-eligible column in >= 1 resolved table.

    Args:
        operation: The parsed duplicate_rows operation (mutation present,
            target.columns present).
        resolved_specs: The operation's resolved tables' current TableSpecs.
        op_index: The operation's 0-based position, for the error message.
        sidecar: The source sidecar, for the out_of_domain enum-domain gate.

    Raises:
        CorruptValidationError: An entry matches zero conflict-eligible
            columns in every resolved table.
    """
    entries = operation.target.columns
    assert entries is not None
    mutation = operation.mutation
    assert mutation is not None
    per_table_eligible = [
        conflict_eligible_columns(mutation, spec, sidecar) for spec in resolved_specs
    ]
    unmatched = _first_unmatched_entry(entries, per_table_eligible)
    if unmatched is not None:
        operation_label = f"operation {op_index} (duplicate_rows)"
        raise _unmatched_entry_error(
            unmatched,
            operation_label,
            f"{mutation.kind}-eligible",
            resolved_specs,
            unmatched_label=operation_label,
        )


def _check_placement_column_exists(
    column: str,
    resolved_specs: "Sequence[TableSpec]",
    op_index: int,
    *,
    require_bigint: bool,
) -> None:
    """PlacementColumnExists: `column` (correlated.column /
    clustered_temporal.column) is a current column of >= 1 resolved table;
    when `require_bigint`, it is BIGINT in every resolved table that has it.

    Args:
        column: The placement's condition/sim-time column name.
        resolved_specs: The operation's resolved tables' current TableSpecs.
        op_index: The operation's 0-based position, for the error message.
        require_bigint: Whether `column` must be BIGINT wherever present
            (clustered_temporal only).

    Raises:
        CorruptValidationError: `column` is a column of no resolved table, or
            (when `require_bigint`) is non-BIGINT in a resolved table that
            has it.
    """
    found = False
    for spec in resolved_specs:
        col = next((c for c in spec.columns if c.name == column), None)
        if col is None:
            continue
        found = True
        if require_bigint and col.type.upper() != "BIGINT":
            raise CorruptValidationError(
                f"operation[{op_index}]: placement column {column!r} must be"
                f" BIGINT in table {spec.name!r}; got {col.type!r}"
            )
    if not found:
        raise CorruptValidationError(
            f"operation[{op_index}]: placement column {column!r} is not a"
            " column of any resolved table"
        )


def _check_entity_scoped_record_id(
    resolved_specs: "Sequence[TableSpec]", op_index: int
) -> None:
    """EntityScopedRecordId: with entity_scoped, record_id is a current
    column of every resolved table.

    Args:
        resolved_specs: The operation's resolved tables' current TableSpecs.
        op_index: The operation's 0-based position, for the error message.

    Raises:
        CorruptValidationError: A resolved table lacks record_id.
    """
    for spec in resolved_specs:
        if not any(col.name == "record_id" for col in spec.columns):
            raise CorruptValidationError(
                f"operation[{op_index}]: entity_scoped requires record_id in"
                f" table {spec.name!r}"
            )


def _check_placement(
    placement: "EntityScoped | ClusteredTemporal | Correlated | None",
    resolved_specs: "Sequence[TableSpec]",
    op_index: int,
    where: "Mapping[str, PredicateValue] | None",
    sidecar: "Sidecar",
    written: frozenset[tuple[str, str]],
) -> None:
    """Check the business rules for the operation's `placement`, if present.

    Args:
        placement: The operation's placement config, or None.
        resolved_specs: The operation's resolved tables' current TableSpecs.
        op_index: The operation's 0-based position, for error messages.
        where: The operation's `target.where`.
        sidecar: The source's sidecar.
        written: As `check_where_values` takes it.

    Raises:
        CorruptValidationError: PlacementColumnExists or EntityScopedRecordId
            fails, or a correlated `value` is refused.
        SidecarStructureError: The correlated column's declared type is not a
            type name.
    """
    if placement is None:
        return
    if isinstance(placement, EntityScoped):
        _check_entity_scoped_record_id(resolved_specs, op_index)
        return
    if isinstance(placement, ClusteredTemporal):
        _check_placement_column_exists(
            placement.column, resolved_specs, op_index, require_bigint=True
        )
        return
    _check_placement_column_exists(
        placement.column, resolved_specs, op_index, require_bigint=False
    )
    check_placement_value(
        placement,
        resolved_specs,
        where,
        sidecar,
        written,
        f"operations[{op_index}].placement.value",
    )


def _check_rename_preserves_category(
    rename_to: "Mapping[str, str]", op_index: int
) -> None:
    """DriftRenamePreservesCategory: a rename target keeps the source column's
    structural category (prop__* -> prop__*, elem__* -> elem__*).

    Args:
        rename_to: The schema_drift operation's rename_to map.
        op_index: The operation's 0-based position, for the error message.

    Raises:
        CorruptValidationError: A rename target changes the column's category.
    """
    for old, new in rename_to.items():
        if _drift_category(old) != _drift_category(new):
            raise CorruptValidationError(
                f"operation[{op_index}]: rename target {new!r} changes {old!r}'s"
                " column category; schema_drift preserves C1-C5"
            )


def _apply_drift_to_spec(spec: "TableSpec", operation: SchemaDrift) -> "TableSpec":
    """Fold one schema_drift operation's rename/retype/drop into an evolved spec.

    The rename_to / retype_to / drop maps resolve against `spec` (the
    pre-operation schema) and apply as one atomic, set-semantics transform, so
    their declaration order does not affect the result.

    Args:
        spec: The table's schema before this operation.
        operation: The parsed schema_drift operation.

    Returns:
        The table's schema after this operation.
    """
    rename_to = operation.rename_to or {}
    retype_to = operation.retype_to or {}
    drop = set(operation.drop or [])
    new_columns = tuple(
        replace(
            col,
            name=rename_to.get(col.name, col.name),
            type=retype_to.get(col.name, col.type),
        )
        for col in spec.columns
        if col.name not in drop
    )
    return replace(spec, columns=new_columns)


def _check_drift_no_target_collision(evolved_spec: "TableSpec", op_index: int) -> None:
    """DriftNoTargetCollision: the evolved catalog names no column twice.

    Catches both a rename map with two sources sharing a target name, and a
    rename target that collides with a surviving (untouched) column — either
    would leave the evolved catalog with a duplicate column name. A pure
    function of column names, so it belongs in the evolved-schema simulation;
    `schema_drift.py`'s apply-time check remains as a backstop.

    Args:
        evolved_spec: The table's TableSpec after folding this drift in.
        op_index: The operation's 0-based position, for the error message.

    Raises:
        CorruptValidationError: Two or more columns of `evolved_spec` share a
            name.
    """
    seen: set[str] = set()
    duplicates: set[str] = set()
    for col in evolved_spec.columns:
        if col.name in seen:
            duplicates.add(col.name)
        seen.add(col.name)
    if duplicates:
        raise CorruptValidationError(
            f"operation[{op_index}]: schema_drift rename produces colliding"
            f" column name(s) {sorted(duplicates)!r} in {evolved_spec.name!r}"
        )


def _validate_schema_drift(
    spec: "TableSpec", operation: SchemaDrift, op_index: int
) -> "TableSpec":
    """Check ColumnsExist, DriftColumnsNonStructural,
    DriftRenamePreservesCategory, and DriftNoTargetCollision, then fold the
    drift into the evolved schema.

    Args:
        spec: The table's current (evolved) TableSpec.
        operation: The parsed schema_drift operation.
        op_index: The operation's 0-based position, for error messages.

    Returns:
        The table's evolved TableSpec after this operation's drift.

    Raises:
        CorruptValidationError: ColumnsExist, DriftColumnsNonStructural,
            DriftRenamePreservesCategory, or DriftNoTargetCollision fails.
    """
    rename_to = operation.rename_to or {}
    retype_to = operation.retype_to or {}
    drop = operation.drop or []
    touched = [*rename_to, *retype_to, *drop]
    _check_columns_exist(spec, touched, op_index)
    columns_by_name = {col.name: col for col in spec.columns}
    for col_name in touched:
        if not _is_drift_eligible(columns_by_name[col_name]):
            raise CorruptValidationError(
                f"operation[{op_index}]: {col_name!r} is not a drift-eligible"
                " payload column; schema_drift touches only non-reference"
                " prop__ / elem__ columns"
            )
    _check_rename_preserves_category(rename_to, op_index)
    evolved = _apply_drift_to_spec(spec, operation)
    _check_drift_no_target_collision(evolved, op_index)
    return evolved


def validate_corrupt_config(config: "CorruptConfig", sidecar: "Sidecar") -> None:
    """Check the emit-dependent business rules for every operation; raise on
    first fail.

    Per operation, the selector is resolved once via `resolve_target_tables`
    against the (static) sidecar table set (`SelectorResolves`); every other
    rule then evaluates against the resolved table set's simulated schema —
    the source sidecar's TableSpecs with each schema_drift's rename / retype /
    drop folded in, in operation order (the same spec evolution WorkingTable.
    spec undergoes at apply time, computable without data because drift is
    config-only). `ColumnEntriesMatch` matches target.columns entries (exact
    or fnmatch pattern) against each resolved table's operation-eligible
    columns; `WhereColumnsExist` and `schema_drift`'s exact-name ColumnsExist
    and evolved-catalog `DriftNoTargetCollision` round out the table. Every
    `where` value is checked against its column's type and declared domain
    (`check_where_values`), the columns earlier operations may have written
    (`written_columns`) against their type alone. When
    `placement` is present, `PlacementColumnExists`
    (correlated / clustered_temporal) or `EntityScopedRecordId` checks it
    against the same resolved-table set, and a correlated `value` is checked as
    a `where` value is (`check_placement_value`). A bad config fails cleanly, before
    any table is read or written. The one data-dependent check —
    schema_drift retype validity — cannot be checked here (the cast needs the
    actual data); Corrupter.apply raises for that.

    Args:
        config: The parsed corrupter config.
        sidecar: The open emit's sidecar.

    Raises:
        CorruptValidationError: The first failing business rule, naming the
            operation index, the table/column, and the rule violated.
        SidecarStructureError: The declared type of a `where` or correlated
            placement column is not a type name.
    """
    schema: dict[str, TableSpec] = {table.name: table for table in sidecar.tables()}
    written: frozenset[tuple[str, str]] = frozenset()
    for op_index, operation in enumerate(config.operations):
        try:
            resolved_names = resolve_target_tables(operation.target, sidecar)
        except CorruptValidationError as exc:
            raise CorruptValidationError(f"operation[{op_index}]: {exc}") from exc
        resolved_specs = [schema[name] for name in resolved_names]
        if isinstance(operation, SchemaDrift):
            (spec,) = resolved_specs
            schema[spec.name] = _validate_schema_drift(spec, operation, op_index)
            written = written_columns(operation, resolved_specs, sidecar, written)
            continue
        where = operation.target.where
        _check_where_columns_exist(resolved_specs, where, op_index)
        if where:
            check_where_values(
                resolved_specs,
                where,
                sidecar,
                written,
                f"operations[{op_index}].target.where",
            )
        if isinstance(operation, DropEvents | FreezeSeries | ShiftSimTime):
            _check_history_only_target(resolved_names, op_index, operation.kind)
        elif isinstance(operation, DuplicateRows):
            if operation.mutation is not None:
                _check_conflict_mutable_columns(
                    operation, resolved_specs, op_index, sidecar
                )
            elif operation.jitter is not None:
                _check_column_entries_match(operation, resolved_specs, op_index)
        elif isinstance(operation, MutateCells):
            _check_mutable_columns(operation, resolved_specs, op_index, sidecar)
        elif isinstance(operation, DeleteRows):
            _check_non_history_target(resolved_specs, op_index)
        elif isinstance(operation, InsertRows):
            _check_records_category_target(resolved_specs, op_index)
            if operation.target.columns is not None:
                _check_phantom_resample_columns(operation, resolved_specs, op_index)
        elif isinstance(operation, DistortIntervals):
            _check_membership_only_target(resolved_specs, op_index)
        else:
            _check_column_entries_match(operation, resolved_specs, op_index)
        _check_placement(
            operation.placement, resolved_specs, op_index, where, sidecar, written
        )
        written = written_columns(operation, resolved_specs, sidecar, written)
