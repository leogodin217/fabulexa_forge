"""The oracles for the checks that resolve one row against another: C17
(reference resolution) and C18 (lifecycle state).

Each subject is one row: a referencing cell (C17), a lifecycle row, a
`state__<L>` history row, a roles row, an engine row or a decision's binding
(C18). Each evaluates
`validate`'s predicate for its subject as a row clause (`oracles_rows`), one
statement per table and clause family, on the rows the acts reach: through
the subject's own cells (a copy counting only the cells it transformed),
through the identity of a row the predicate resolves to (a target, owner or
subject record: `naming_rows`), or through a column act on a column it reads
there. A sidecar-level C18 failure (a table with rows whose entry lacks a
column C18 reads) is a table-entry subject that any column act on the table
reaches.

The working set carries exactly its specs' columns, so the catalog probes
`validate` makes before reading a table (`_catalog_ready`) skip only where a
column act removed a column C18 reads (`carries`); identity and reference
columns are never column-act targets. See
`docs/architecture/corrupters.md` § The impact
model.
"""

from __future__ import annotations

from contextlib import ExitStack
from typing import TYPE_CHECKING

import pyarrow as pa

from fabulexa_forge._sql import quote_identifier
from fabulexa_forge.corrupters.impact.oracles_rows import (
    IDENTITY_COLUMNS,
    SAME_FORK,
    RowClause,
    carries,
    quoted,
    row_clause_drafts,
)
from fabulexa_forge.corrupters.impact.touched import (
    HISTORY_TABLE,
    act_identities,
    column_act_drafts,
    constant_column,
    edge_table,
    holder_naming,
    identity_keys,
    naming_rows,
    written_specs,
)
from fabulexa_forge.reader.conformance import (
    PS_DECISION_BINDINGS,
    PS_ENGINE_LIFECYCLE_COLUMN,
    PS_ENGINE_RUN_COLUMN,
    PS_ENGINE_SUBJECT_COLUMN,
    PS_ENGINE_SUBJECT_KIND_COLUMN,
    PS_LIFECYCLE_COLUMNS,
    PS_LIFECYCLE_ENGINE_KINDS,
    PS_ROLE_COLLECTIONS,
    PS_ROLE_KIND_COLUMN,
    PS_ROLE_LIFECYCLE_COLUMN,
    PS_ROLE_NAME_COLUMN,
    PS_ROLE_RUN_COLUMN,
    PS_RUN_PREFIX,
    declared_roles,
    records_by_kind,
    run_sql,
    undeclared_role_sql,
)
from fabulexa_forge.reader.records_columns import (
    PROP_PREFIX,
    REF_INDEX_PREFIX,
    REF_KIND_PREFIX,
    lifecycle_state_property,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from fabulexa_forge.corrupters.impact.drafts import CheckCode, ResolutionScope
    from fabulexa_forge.corrupters.state import WorkingTable
    from fabulexa_forge.reader.sidecar import (
        ColumnSpec,
        LifecycleEntry,
        TableSpec,
        TypeEntry,
    )

_TARGET_COLUMNS = frozenset({"fork_path", "record_id", "record_index"})
"""The records cells a reference resolves against (C17): its target identity,
and the `record_index` its `ref_index__<n>` must equal."""


def _resolve_sql(id_expr: str, index_column: str | None, position: int) -> str:
    """A reference value failing `_c17_resolve` against relation
    `{position}`: it resolves to other than exactly one row on the row's
    fork_path, or (with a `ref_index__<n>` sibling) that row's record_index
    is not the sibling's value read as BIGINT."""
    match = (
        f"FROM {{{position}}} AS t WHERE {SAME_FORK.format(alias='t')}"
        f' AND t."record_id" = {id_expr}'
    )
    failing = f"(SELECT count(*) {match}) <> 1"
    if index_column is not None:
        failing += (
            f' OR (SELECT min(t."record_index") {match}) IS DISTINCT FROM'
            f" TRY_CAST({quoted(index_column)} AS BIGINT)"
        )
    return failing


def _resolve_term(
    kind: str,
    records: "Mapping[str, TableSpec]",
    value: str,
    index_column: str | None,
    reads: list[str],
) -> str:
    """The failing term for a reference value naming `kind`: `_resolve_sql`
    against the kind's records table (appended to `reads`), or TRUE when the
    kind has none."""
    target = records.get(kind)
    if target is None:
        return "TRUE"
    reads.append(target.name)
    return _resolve_sql(value, index_column, len(reads) - 1)


def reference_clause(
    spec: "TableSpec", column: ColumnSpec, records: "Mapping[str, TableSpec]"
) -> RowClause:
    """C17 on one records reference cell (`_check_c17_reference`): a
    non-NULL fixed reference resolves to exactly one row of its target (with
    the `ref_index__<n>` sibling, at that row's record_index); an any-kind
    one names a kind of `references_kinds` and resolves in that kind's
    table. A kind with no records table fails every row naming it.

    Args:
        spec: The records table's post-operation spec.
        column: Its `prop__<n>` reference column.
        records: record_kind -> records table entry, first in sidecar order.

    Returns:
        The cell's clause.
    """
    suffix = column.name[len(PROP_PREFIX) :]
    sibling = REF_INDEX_PREFIX + suffix
    index_column = sibling if sibling in {c.name for c in spec.columns} else None
    siblings = (index_column,) if index_column is not None else ()
    value = quoted(column.name)
    reads: list[str] = []
    if column.references_kind_column is None:
        assert column.references is not None
        term = _resolve_term(column.references, records, value, index_column, reads)
        return RowClause(
            columns=(column.name, *siblings),
            failing_sql=f"{value} IS NOT NULL AND ({term})",
            params=(),
            reads=tuple(reads),
        )
    kind_column = REF_KIND_PREFIX + suffix
    kind = quoted(kind_column)
    allowed = list(column.references_kinds or ())
    terms = [f"{kind} IS NULL OR NOT list_contains(?::VARCHAR[], {kind})"]
    terms.extend(
        f"{kind} = ? AND ({_resolve_term(listed, records, value, index_column, reads)})"
        for listed in allowed
    )
    return RowClause(
        columns=(column.name, kind_column, *siblings),
        failing_sql=f"{value} IS NOT NULL AND ({_any(terms)})",
        params=(allowed, *allowed),
        reads=tuple(reads),
    )


def _any(terms: "Sequence[str]") -> str:
    """The disjunction of `terms`, each parenthesised."""
    return " OR ".join(f"({term})" for term in terms)


def _reference_edges(
    working: "WorkingTable", column: ColumnSpec, keys: "Sequence[str]"
) -> pa.Table:
    """Each row's edge through one records reference: the kind it names
    (the fixed target, or the row's `ref_kind__<n>`) and its id."""
    data = working.data
    if column.references_kind_column is None:
        assert column.references is not None
        kinds: pa.Array | pa.ChunkedArray = constant_column(
            column.references, data.num_rows
        )
    else:
        kinds = data.column(REF_KIND_PREFIX + column.name[len(PROP_PREFIX) :])
    return edge_table(data, keys, kinds, data.column(column.name))


def eligible_clause(
    column: ColumnSpec, owner: "TableSpec", records: "Mapping[str, TableSpec]"
) -> RowClause:
    """C17 on one `ids_of_kind_in` element cell (`_check_c17_ids_of_kind_in`):
    a non-NULL element fails when the row has no owning row, or an owning
    row's `ids_of_kind_in` column names no kind of `references_kinds`, a
    kind with no records table, or a kind of whose table some
    comma-separated id is no record_id on the row's fork_path.

    Args:
        column: The membership element column.
        owner: The owning kind's records table entry, carrying the column
            `ids_of_kind_in` names.
        records: record_kind -> records table entry, first in sidecar order.

    Returns:
        The cell's clause; relation `{0}` is the owner table.
    """
    element = quoted(column.name)
    owned = (
        f"FROM {{0}} AS o WHERE {SAME_FORK.format(alias='o')}"
        f' AND o."record_id" = m."record_id"'
    )
    kind = f"o.{quote_identifier(str(column.ids_of_kind_in))}"
    allowed = list(column.references_kinds or ())
    reads = [owner.name]
    terms = [f"{kind} IS NULL OR NOT list_contains(?::VARCHAR[], {kind})"]
    for listed in allowed:
        target = records.get(listed)
        if target is None:
            terms.append(f"{kind} = ?")
            continue
        reads.append(target.name)
        terms.append(
            f"{kind} = ? AND EXISTS (SELECT 1 FROM"
            f" (SELECT unnest(string_split({element}, ',')) AS id) AS x"
            f" WHERE NOT EXISTS (SELECT 1 FROM {{{len(reads) - 1}}} AS t"
            f' WHERE {SAME_FORK.format(alias="t")} AND t."record_id" = x.id))'
        )
    return RowClause(
        columns=(column.name,),
        failing_sql=(
            f"{element} IS NOT NULL AND (NOT EXISTS (SELECT 1 {owned})"
            f" OR EXISTS (SELECT 1 {owned} AND ({_any(terms)})))"
        ),
        params=(allowed, *allowed),
        reads=tuple(reads),
    )


def _eligible_naming(
    scope: "ResolutionScope",
    working: "WorkingTable",
    column: str,
    owner: "WorkingTable",
    kind_column: str,
) -> dict[tuple[object, ...], set[int]]:
    """The element rows one of whose ids names a records identity an act
    touches, in the kind an owning row's `kind_column` names, with the
    drafts touching it: one statement exploding the ids as `validate` does
    (`string_split` on ','), none when no identity is touched."""
    identities = act_identities(
        scope, added=True, removed=True, columns=IDENTITY_COLUMNS
    )
    if identities.num_rows == 0:
        return {}
    keys = identity_keys(working)
    element = quote_identifier(column)
    with ExitStack() as stack:
        rows, owners, touched = (
            stack.enter_context(scope.state.register_relation(data))
            for data in (working.data, owner.data, identities)
        )
        result = scope.state.connection.execute(
            f"SELECT {', '.join(f'm.{quote_identifier(key)}' for key in keys)},"
            f" i.draft FROM (SELECT *, unnest(string_split({element}, ','))"
            f" AS named_id FROM {rows} WHERE {element} IS NOT NULL) AS m"
            f" JOIN {owners} AS o ON {SAME_FORK.format(alias='o')}"
            f' AND o."record_id" = m."record_id" JOIN {touched} AS i'
            f" ON i.kind = CAST(o.{quote_identifier(kind_column)} AS VARCHAR)"
            f' AND i.fork_path = m."fork_path" AND i.record_id = m.named_id'
        ).fetchall()
    naming: dict[tuple[object, ...], set[int]] = {}
    for *identity, draft in result:
        naming.setdefault(tuple(identity), set()).add(draft)
    return naming


def _eligible_drafts(
    scope: "ResolutionScope",
    spec: "TableSpec",
    column: ColumnSpec,
    records: "Mapping[str, TableSpec]",
) -> frozenset[int]:
    """The drafts declaring C17 on one `ids_of_kind_in` element column: an
    act on the element cell, on its owning row (its identity or the named
    column's cell), on a named target identity, or a column act on the
    named column. Skipped, as `validate` skips it, when the column
    `ids_of_kind_in` names is not on the owning kind's records table (C3)."""
    owner = records.get(str(spec.record_kind))
    kind_column = str(column.ids_of_kind_in)
    if owner is None or kind_column not in {c.name for c in owner.columns}:
        return frozenset()
    state = scope.state
    working, owner_working = state.tables[spec.name], state.tables[owner.name]
    naming = holder_naming(
        scope,
        working,
        constant_column(str(owner.record_kind), working.data.num_rows),
        working.data.column("record_id"),
        IDENTITY_COLUMNS | {kind_column},
    )
    eligible = _eligible_naming(scope, working, column.name, owner_working, kind_column)
    for identity, drafts in eligible.items():
        naming.setdefault(identity, set()).update(drafts)
    return row_clause_drafts(
        scope,
        spec.name,
        (eligible_clause(column, owner, records),),
        naming,
        column_act_drafts(scope, owner.name, {kind_column}),
    )


def member_kind_clause(column: ColumnSpec) -> RowClause:
    """C17 on one `member__<f>__kind` cell (`_check_c17_member_kind`): a
    non-NULL value outside the column's `references_kinds` fails."""
    kind = quoted(column.name)
    return RowClause(
        columns=(column.name,),
        failing_sql=f"{kind} IS NOT NULL AND NOT list_contains(?::VARCHAR[], {kind})",
        params=(list(column.references_kinds or ()),),
        reads=(),
    )


def _is_member_kind(column: ColumnSpec) -> bool:
    """Whether a membership column is a member pair's kind column."""
    return column.name.startswith("member__") and column.name.endswith("__kind")


def _is_reference(column: ColumnSpec) -> bool:
    """Whether a records column is a fixed or any-kind reference."""
    return column.name.startswith(PROP_PREFIX) and (
        column.references is not None or column.references_kind_column is not None
    )


def c17_declaring_drafts(scope: "ResolutionScope") -> frozenset[int]:
    """The drafts declaring C17 (`_check_c17`): those reaching a referencing
    cell that fails on the post-operation state. A records reference is
    reached through its cells (`prop__<n>`, `ref_kind__<n>`,
    `ref_index__<n>`) or through any row of the identity it names (added,
    removed, or re-keyed, its record_index included: it must resolve to
    exactly one row); an `ids_of_kind_in` element through its cell, its
    owning row, or a row of an identity it names (at least one row must
    remain, so a copy of a named row breaks only a records reference); a
    member kind through its cell.

    Args:
        scope: The operation's resolution scope.

    Returns:
        Indices into scope.drafts.
    """
    tables = written_specs(scope)
    records = records_by_kind(tables)
    targets = act_identities(scope, added=True, removed=True, columns=_TARGET_COLUMNS)
    declaring: set[int] = set()
    for spec in tables:
        working = scope.state.tables[spec.name]
        keys = identity_keys(working)
        if spec.category == "records":
            for column in spec.columns:
                if _is_reference(column):
                    naming = naming_rows(
                        [_reference_edges(working, column, keys)], keys, targets
                    )
                    declaring |= row_clause_drafts(
                        scope,
                        spec.name,
                        (reference_clause(spec, column, records),),
                        naming,
                    )
        elif spec.category == "membership":
            for column in spec.columns:
                if column.ids_of_kind_in is not None:
                    declaring |= _eligible_drafts(scope, spec, column, records)
            kind_clauses = tuple(
                member_kind_clause(column)
                for column in spec.columns
                if _is_member_kind(column)
            )
            if kind_clauses:
                declaring |= row_clause_drafts(scope, spec.name, kind_clauses, {})
    return frozenset(declaring)


def _bound_sql(
    holder: "TableSpec", type_entry: "TypeEntry", alias: str, lifecycle_expr: str
) -> tuple[str, tuple[object, ...]]:
    """`_run_bound_sql` without the catalog probe: the holder row's
    `prop__run__<L>` for the L `lifecycle_expr` names, read through the
    reader's run cast; NULL for a lifecycle the type does not run or whose
    run column the holder does not declare.

    Args:
        holder: The type's records table entry.
        type_entry: The type.
        alias: The SQL alias of the holder's row.
        lifecycle_expr: The SQL expression naming the lifecycle.

    Returns:
        The expression and its parameters, in order.
    """
    declared = {c.name for c in holder.columns}
    lifecycles = tuple(
        name for name in type_entry.lifecycles if PS_RUN_PREFIX + name in declared
    )
    if not lifecycles:
        return "NULL", ()
    whens = " ".join(
        f"WHEN ? THEN {run_sql(f'{alias}.{quote_identifier(PS_RUN_PREFIX + name)}')}"
        for name in lifecycles
    )
    return f"CASE {lifecycle_expr} {whens} END", lifecycles


def _run_columns(type_entry: "TypeEntry") -> frozenset[str]:
    """A type's `prop__run__<L>` columns, which bound its roles and engine
    rows."""
    return frozenset(PS_RUN_PREFIX + name for name in type_entry.lifecycles)


def _held_run_sql(
    position: int,
    alias: str,
    join: str,
    holder: "TableSpec",
    type_entry: "TypeEntry",
    lifecycle_column: str,
    run_column: str,
) -> tuple[str, tuple[object, ...]]:
    """C18's run-bound clause on a row whose run is held by a record of
    relation `{position}` (`_check_c18_roles`, `_check_c18_engine_rows`): no
    holder row, or a holder row against which the row's lifecycle is NULL or
    not run by the type, its run (cast) is NULL, or the run is outside
    1..the holder's run.

    Args:
        position: The holder relation's position in the clause's reads.
        alias: The holder row's SQL alias.
        join: The condition matching a holder row to the row (over `alias`
            and `m`).
        holder: The holder's records table entry.
        type_entry: The holder's type.
        lifecycle_column: The row's lifecycle column.
        run_column: The row's run column.

    Returns:
        The clause's SQL and its parameters, in order.
    """
    lifecycle = quoted(lifecycle_column)
    run = run_sql(quoted(run_column))
    bound, bound_params = _bound_sql(holder, type_entry, alias, lifecycle)
    held = f"FROM {{{position}}} AS {alias} WHERE {join}"
    sql = (
        f"NOT EXISTS (SELECT 1 {held}) OR EXISTS (SELECT 1 FROM"
        f" (SELECT {bound} AS bound {held}) AS b WHERE {lifecycle} IS NULL"
        f" OR NOT list_contains(?::VARCHAR[], {lifecycle}) OR {run} IS NULL"
        f" OR b.bound IS NULL OR {run} < 1 OR {run} > b.bound)"
    )
    return sql, (*bound_params, list(type_entry.lifecycles))


def lifecycle_clause(lifecycle: "LifecycleEntry") -> RowClause:
    """C18 on one records row's lifecycle block (`_check_c18_lifecycle_rows`):
    its run (cast) is NULL or negative, its state or entered is not NULL
    exactly when the run is 0, or its state is not a state of L."""
    state, run_column, entered = (
        prefix + lifecycle.name for prefix, _ in PS_LIFECYCLE_COLUMNS
    )
    run = run_sql(quoted(run_column))
    state_cell, entered_cell = quoted(state), quoted(entered)
    return RowClause(
        columns=(state, run_column, entered),
        failing_sql=(
            f"{run} IS NULL OR {run} < 0 OR ({state_cell} IS NULL) <> ({run} = 0)"
            f" OR ({entered_cell} IS NULL) <> ({run} = 0) OR ({state_cell} IS NOT"
            f" NULL AND NOT list_contains(?::VARCHAR[], {state_cell}))"
        ),
        params=([s.name for s in lifecycle.states],),
        reads=(),
    )


def history_state_clause(kind: str, lifecycle: "LifecycleEntry") -> RowClause:
    """C18 on one `history` row (`_check_c18_history_states`): a non-NULL
    `state__<L>` value of `kind` that is not a state of L."""
    value = quoted("value")
    return RowClause(
        columns=("kind", "property", "value"),
        failing_sql=(
            f"{quoted('kind')} = ? AND {quoted('property')} = ? AND {value} IS NOT"
            f" NULL AND NOT list_contains(?::VARCHAR[], {value})"
        ),
        params=(
            kind,
            lifecycle_state_property(lifecycle.name),
            [s.name for s in lifecycle.states],
        ),
        reads=(),
    )


def _undeclared_column_drafts(
    scope: "ResolutionScope", working: "WorkingTable"
) -> frozenset[int]:
    """The drafts reaching a table entry that lacks a column C18 reads
    (`_columns_declared`): any column act on a table with rows; none on an
    empty one, which passes."""
    if working.data.num_rows == 0:
        return frozenset()
    return column_act_drafts(scope, working.spec.name, None)


def _lifecycle_drafts(
    scope: "ResolutionScope", records: "Mapping[str, TableSpec]"
) -> set[int]:
    """C18's lifecycle and history clauses, per type and lifecycle the
    registry declares: a records table entry lacking a lifecycle column
    fails as a table entry (`_undeclared_column_drafts`), else its rows are
    held to `lifecycle_clause`; every `history` row to
    `history_state_clause`."""
    types = scope.sidecar.types()
    lifecycles = scope.sidecar.lifecycles()
    declaring: set[int] = set()
    history: list[RowClause] = []
    for kind, spec in records.items():
        type_entry = types.get(kind)
        if type_entry is None:
            continue
        declared = {c.name for c in spec.columns}
        clauses: list[RowClause] = []
        for name in type_entry.lifecycles:
            lifecycle = lifecycles.get(name)
            if lifecycle is None:
                continue
            block = (prefix + name for prefix, _ in PS_LIFECYCLE_COLUMNS)
            if declared.issuperset(block):
                clauses.append(lifecycle_clause(lifecycle))
            else:
                declaring |= _undeclared_column_drafts(
                    scope, scope.state.tables[spec.name]
                )
            history.append(history_state_clause(kind, lifecycle))
        if clauses:
            declaring |= row_clause_drafts(scope, spec.name, clauses, {})
    if history:
        declaring |= row_clause_drafts(scope, HISTORY_TABLE, history, {})
    return declaring


def _roles_drafts(
    scope: "ResolutionScope",
    tables: "Sequence[TableSpec]",
    records: "Mapping[str, TableSpec]",
) -> set[int]:
    """C18's role clauses on each roles__bound / roles__output table of a
    type with a records table: the run bound, reached through the row's
    lifecycle and run cells, its owning record, or a column act on the
    owner's run columns; and the declared role, through the row's lifecycle,
    role name and member kind cells. A table lacking one of those columns
    fails as a table entry (`_undeclared_column_drafts`)."""
    types = scope.sidecar.types()
    lifecycles = scope.sidecar.lifecycles()
    declaring: set[int] = set()
    run_cells = (PS_ROLE_LIFECYCLE_COLUMN, PS_ROLE_RUN_COLUMN)
    role_cells = (PS_ROLE_LIFECYCLE_COLUMN, PS_ROLE_NAME_COLUMN, PS_ROLE_KIND_COLUMN)
    for spec in tables:
        owner = records.get(str(spec.record_kind))
        if (
            spec.category != "membership"
            or spec.property not in PS_ROLE_COLLECTIONS
            or spec.record_kind not in types
            or owner is None
        ):
            continue
        working = scope.state.tables[spec.name]
        if not carries(working, (*run_cells, *role_cells)):
            declaring |= _undeclared_column_drafts(scope, working)
            continue
        type_entry = types[str(spec.record_kind)]
        sql, params = _held_run_sql(
            0,
            "o",
            f'{SAME_FORK.format(alias="o")} AND o."record_id" = m."record_id"',
            owner,
            type_entry,
            PS_ROLE_LIFECYCLE_COLUMN,
            PS_ROLE_RUN_COLUMN,
        )
        undeclared, role_params = undeclared_role_sql(
            quoted(PS_ROLE_LIFECYCLE_COLUMN),
            quoted(PS_ROLE_NAME_COLUMN),
            quoted(PS_ROLE_KIND_COLUMN),
            declared_roles(lifecycles, spec.property),
        )
        run_columns = _run_columns(type_entry)
        naming = holder_naming(
            scope,
            working,
            constant_column(type_entry.name, working.data.num_rows),
            working.data.column("record_id"),
            IDENTITY_COLUMNS | run_columns,
        )
        declaring |= row_clause_drafts(
            scope,
            spec.name,
            (
                RowClause(run_cells, sql, params, (owner.name,)),
                RowClause(role_cells, undeclared, role_params, ()),
            ),
            naming,
            column_act_drafts(scope, owner.name, run_columns),
        )
    return declaring


def _bindings_drafts(
    scope: "ResolutionScope",
    tables: "Sequence[TableSpec]",
    records: "Mapping[str, TableSpec]",
) -> frozenset[int]:
    """C18's clause on the decisions' bindings (`_check_c18_bindings`): the
    role and kind a row holds are none its decision's lifecycle declares, or
    it has no decision. Reached through the row's role name and member kind
    cells, its decision's identity or lifecycle cell, or a column act on that
    lifecycle column; a bindings entry lacking a column fails as a table
    entry, and a decision entry lacking its lifecycle is `_engine_drafts`'."""
    kind, _property = PS_DECISION_BINDINGS
    decisions = records.get(kind)
    spec = next(
        (
            spec
            for spec in tables
            if spec.category == "membership"
            and (spec.record_kind, spec.property) == PS_DECISION_BINDINGS
        ),
        None,
    )
    if spec is None or decisions is None:
        return frozenset()
    working = scope.state.tables[spec.name]
    cells = (PS_ROLE_NAME_COLUMN, PS_ROLE_KIND_COLUMN)
    if not carries(working, cells):
        return _undeclared_column_drafts(scope, working)
    if not carries(scope.state.tables[decisions.name], (PS_ENGINE_LIFECYCLE_COLUMN,)):
        return frozenset()
    undeclared, params = undeclared_role_sql(
        f"d.{quote_identifier(PS_ENGINE_LIFECYCLE_COLUMN)}",
        quoted(PS_ROLE_NAME_COLUMN),
        quoted(PS_ROLE_KIND_COLUMN),
        declared_roles(scope.sidecar.lifecycles(), None),
    )
    held = (
        f"FROM {{0}} AS d WHERE {SAME_FORK.format(alias='d')}"
        f' AND d."record_id" = m."record_id"'
    )
    clause = RowClause(
        columns=cells,
        failing_sql=(
            f"NOT EXISTS (SELECT 1 {held}) OR EXISTS (SELECT 1 {held} AND {undeclared})"
        ),
        params=params,
        reads=(decisions.name,),
    )
    naming = holder_naming(
        scope,
        working,
        constant_column(kind, working.data.num_rows),
        working.data.column("record_id"),
        IDENTITY_COLUMNS | {PS_ENGINE_LIFECYCLE_COLUMN},
    )
    return row_clause_drafts(
        scope,
        spec.name,
        (clause,),
        naming,
        column_act_drafts(scope, decisions.name, {PS_ENGINE_LIFECYCLE_COLUMN}),
    )


_ENGINE_COLUMNS = (
    PS_ENGINE_LIFECYCLE_COLUMN,
    PS_ENGINE_RUN_COLUMN,
    PS_ENGINE_SUBJECT_COLUMN,
    PS_ENGINE_SUBJECT_KIND_COLUMN,
)
"""The columns C18 reads on an engine__decision or engine__waiter table."""


def engine_clause(
    lifecycle_rows_only: bool,
    types: "Mapping[str, TypeEntry]",
    records: "Mapping[str, TableSpec]",
) -> RowClause:
    """C18 on one engine__decision or engine__waiter row
    (`_check_c18_engine_rows`; with `lifecycle_rows_only`, a row with a
    non-NULL lifecycle): its subject kind is not a type, or for a type with
    a records table, `_held_run_sql` against the subject record. A type with
    no records table is skipped, as `validate` skips it.

    Args:
        lifecycle_rows_only: Whether only rows carrying a lifecycle are held.
        types: The `types` registry.
        records: record_kind -> records table entry, first in sidecar order.

    Returns:
        The row's clause; its reads are the subject types' records tables.
    """
    lifecycle_column, run_column, subject_column, kind_column = _ENGINE_COLUMNS
    kind = quoted(kind_column)
    names = sorted(types)
    terms = [f"{kind} IS NULL OR NOT list_contains(?::VARCHAR[], {kind})"]
    params: list[object] = [names]
    reads: list[str] = []
    for name in names:
        subject = records.get(name)
        if subject is None:
            continue
        reads.append(subject.name)
        sql, held_params = _held_run_sql(
            len(reads) - 1,
            "s",
            f'{SAME_FORK.format(alias="s")} AND s."record_id" = '
            f"{quoted(subject_column)}",
            subject,
            types[name],
            lifecycle_column,
            run_column,
        )
        terms.append(f"{kind} = ? AND ({sql})")
        params.extend((name, *held_params))
    failing = _any(terms)
    if lifecycle_rows_only:
        failing = f"{quoted(lifecycle_column)} IS NOT NULL AND ({failing})"
    return RowClause(_ENGINE_COLUMNS, failing, tuple(params), tuple(reads))


def _engine_drafts(
    scope: "ResolutionScope", records: "Mapping[str, TableSpec]"
) -> set[int]:
    """C18's engine clause on each engine__decision / engine__waiter table:
    a table entry lacking a column C18 reads fails as a table entry
    (`_undeclared_column_drafts`); else
    its rows are reached through the cells C18 reads, the subject record, or
    a column act on a subject type's run columns."""
    types = scope.sidecar.types()
    declaring: set[int] = set()
    for kind, lifecycle_rows_only in PS_LIFECYCLE_ENGINE_KINDS:
        spec = records.get(kind)
        if spec is None:
            continue
        working = scope.state.tables[spec.name]
        if not carries(working, _ENGINE_COLUMNS):
            declaring |= _undeclared_column_drafts(scope, working)
            continue
        run_columns = frozenset().union(*map(_run_columns, types.values()))
        naming = holder_naming(
            scope,
            working,
            working.data.column(PS_ENGINE_SUBJECT_KIND_COLUMN),
            working.data.column(PS_ENGINE_SUBJECT_COLUMN),
            IDENTITY_COLUMNS | run_columns,
        )
        reach: set[int] = set()
        for name, type_entry in types.items():
            subject = records.get(name)
            if subject is not None:
                reach |= column_act_drafts(
                    scope, subject.name, _run_columns(type_entry)
                )
        declaring |= row_clause_drafts(
            scope,
            spec.name,
            (engine_clause(lifecycle_rows_only, types, records),),
            naming,
            reach,
        )
    return declaring


def c18_declaring_drafts(scope: "ResolutionScope") -> frozenset[int]:
    """The drafts declaring C18 (`_check_c18`): those reaching a row C18
    reads that fails on the post-operation state (a lifecycle row, a
    `state__<L>` history row, a roles row, an engine row, a decision's
    binding), or a table with rows whose entry lacks a column C18 reads.
    Every run value is read through the reader's run cast (`run_sql`), so a
    value that does not cast fails at its row.

    Args:
        scope: The operation's resolution scope.

    Returns:
        Indices into scope.drafts.
    """
    tables = written_specs(scope)
    records = records_by_kind(tables)
    return frozenset(
        _lifecycle_drafts(scope, records)
        | _roles_drafts(scope, tables, records)
        | _engine_drafts(scope, records)
        | _bindings_drafts(scope, tables, records)
    )


class C17Oracle:
    """C17: reference resolution, per referencing cell."""

    code: "CheckCode" = "C17"

    def declaring_drafts(self, scope: "ResolutionScope") -> frozenset[int]:
        """See `c17_declaring_drafts`."""
        return c17_declaring_drafts(scope)


class C18Oracle:
    """C18: lifecycle state, per row C18 reads."""

    code: "CheckCode" = "C18"

    def declaring_drafts(self, scope: "ResolutionScope") -> frozenset[int]:
        """See `c18_declaring_drafts`."""
        return c18_declaring_drafts(scope)
