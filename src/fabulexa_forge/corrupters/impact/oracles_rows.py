"""The oracles for the row-grain checks: C7, C9, C10, C16 and C24.

C7, C10, C16 and C24 are row-local: each evaluates its clauses on the rows
the acts touched (`touched.act_cells`, a copy counting only the cells it
transformed), with one statement per touched table mirroring `validate`'s SQL;
a column act on a clause's column reaches every row of its table, and one on
a records column every `history` row of its property that C24 holds. C9 is
cross-row: it reads every records row carrying a pinned id the acts touched,
in Arrow, with no statement. See
`docs/architecture/corrupters.md` § The impact
model.
"""

from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pyarrow as pa

from fabulexa_forge._sql import quote_identifier
from fabulexa_forge.corrupters.impact.drafts import ColumnAct
from fabulexa_forge.corrupters.impact.touched import (
    HISTORY_TABLE,
    act_cells,
    act_identities,
    column_is,
    constant_column,
    draft_acts,
    edge_table,
    identity_keys,
    naming_rows,
    written_specs,
)
from fabulexa_forge.reader.conformance import (
    bound_misplaced,
    history_rule_sql,
    history_value_rules,
    never_null_columns,
    records_by_kind,
    reference_groups,
    value_breaks_sql,
)
from fabulexa_forge.reader.records_columns import PROP_PREFIX

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping, Sequence, Set

    from fabulexa_forge.corrupters.impact.drafts import CheckCode, ResolutionScope
    from fabulexa_forge.corrupters.state import CorruptState, WorkingTable
    from fabulexa_forge.reader.conformance import HistoryRule
    from fabulexa_forge.reader.sidecar import TableSpec

ROW_ALIAS = "m"
"""The alias a row clause's SQL reads its table's row through."""

SAME_FORK = '{alias}."fork_path" = m."fork_path"'
"""A row of alias `{alias}` on the clause row's fork_path."""

TIMING_COLUMNS = ("joined_sim_time", "left_sim_time")
"""A membership row's timing cells, which C10's interval clause and the
interval rule read."""

_PIN_COLUMNS = frozenset({"fork_path", "record_id", "created_sim_time"})
"""The records cells C9 reads of a pinned id's rows."""

_HISTORY_RULE_COLUMNS = ("kind", "property", "value")
"""The `history` cells C24's clause on a records column's history reads."""

IDENTITY_COLUMNS = frozenset({"fork_path", "record_id"})
"""The records cells a member pair and an owner resolve against (C10), and the
membership cells that name the owner."""


@dataclass(frozen=True)
class RowClause:
    """One row-local clause a check evaluates on each row of a table."""

    columns: tuple[str, ...]
    """The row's cells the clause reads: an act on one of them participates."""
    failing_sql: str
    """A boolean SQL expression over alias `m`, TRUE when the row fails; may
    name the relations of `reads` as `{0}`, `{1}`, ..."""
    params: tuple[object, ...]
    """The expression's parameters, in order."""
    reads: tuple[str, ...]
    """Other working-set tables the expression reads."""


def quoted(column: str) -> str:
    """`column` on the row alias, quoted."""
    return f"{ROW_ALIAS}.{quote_identifier(column)}"


def null_group_clause(columns: "Sequence[str]") -> RowClause:
    """C7's NULL all-or-none clause over `columns` (`_check_null_group`)."""
    all_null = " AND ".join(f"{quoted(c)} IS NULL" for c in columns)
    all_set = " AND ".join(f"{quoted(c)} IS NOT NULL" for c in columns)
    return RowClause(
        columns=tuple(columns),
        failing_sql=f"NOT (({all_null}) OR ({all_set}))",
        params=(),
        reads=(),
    )


def member_pairs(names: "Iterable[str]") -> list[tuple[str, str]]:
    """The member pairs among `names`.

    Args:
        names: A membership table's column names.

    Returns:
        Each `(member__<f>__kind, member__<f>__id)` pair, sorted by kind
        column, with both columns present.
    """
    present = set(names)
    pairs: list[tuple[str, str]] = []
    for name in sorted(present):
        if name.startswith("member__") and name.endswith("__kind"):
            id_column = name[: -len("__kind")] + "__id"
            if id_column in present:
                pairs.append((name, id_column))
    return pairs


def c7_clauses(working: "WorkingTable") -> tuple[RowClause, ...]:
    """C7's groups on one table, as `_check_c7` reads them: on a records
    table `deactivated_at` NULL iff `active` (both columns present) and each
    reference group with at least two columns present; on a membership
    table each member pair.

    Args:
        working: A working-set table, as of after the operation.

    Returns:
        The table's clauses; empty for any other category.
    """
    names = set(working.data.schema.names)
    spec = working.spec
    if spec.category == "membership":
        return tuple(null_group_clause(pair) for pair in member_pairs(names))
    if spec.category != "records":
        return ()
    clauses: list[RowClause] = []
    if {"active", "deactivated_at"} <= names:
        active, deactivated = quoted("active"), quoted("deactivated_at")
        clauses.append(
            RowClause(
                columns=("active", "deactivated_at"),
                failing_sql=(
                    f"NOT (({active} IS TRUE AND {deactivated} IS NULL) OR"
                    f" ({active} IS FALSE AND {deactivated} IS NOT NULL))"
                ),
                params=(),
                reads=(),
            )
        )
    for group in reference_groups(spec):
        present = [column for column in group if column in names]
        if len(present) >= 2:
            clauses.append(null_group_clause(present))
    return tuple(clauses)


def c16_clauses(
    working: "WorkingTable", enum_domains: "Mapping[str, Mapping[str, Sequence[str]]]"
) -> tuple[RowClause, ...]:
    """C16's domain closure on one records table, as `_check_c16_pair`: per
    enum-domained `prop__<property>` the table carries, a non-NULL value whose
    VARCHAR cast is outside the declared options fails.

    Args:
        working: A working-set table, as of after the operation.
        enum_domains: The source sidecar's enum_domains registry.

    Returns:
        One clause per enum-domained column present; empty when the table is
        not a records table or its kind has no entry.
    """
    kind = working.spec.record_kind
    if working.spec.category != "records" or kind is None:
        return ()
    names = set(working.data.schema.names)
    clauses: list[RowClause] = []
    for property_name, options in enum_domains.get(kind, {}).items():
        column = PROP_PREFIX + property_name
        if column not in names:
            continue
        cell = quoted(column)
        clauses.append(
            RowClause(
                columns=(column,),
                failing_sql=(
                    f"{cell} IS NOT NULL AND"
                    f" NOT list_contains(?::VARCHAR[], CAST({cell} AS VARCHAR))"
                ),
                params=(list(options),),
                reads=(),
            )
        )
    return tuple(clauses)


def carries(working: "WorkingTable", columns: "Iterable[str]") -> bool:
    """Whether `working` carries every one of `columns`: the working-set
    mirror of a check's catalog probe (`_catalog_ready`), which skips a table
    lacking a column it reads.

    Args:
        working: A working-set table, as of after the operation.
        columns: The columns a check reads.

    Returns:
        True iff the check reads the table.
    """
    return set(columns) <= set(working.data.schema.names)


def _resolvable_kinds(state: "CorruptState") -> list[str]:
    """The kinds whose `records__<kind>` table `_check_c10` resolves member
    ids against: present, with `record_id` and `fork_path` columns."""
    return sorted(
        name[len("records__") :]
        for name, working in state.tables.items()
        if name.startswith("records__") and carries(working, IDENTITY_COLUMNS)
    )


def c10_clause(working: "WorkingTable", state: "CorruptState") -> RowClause | None:
    """C10's interval and reference clauses on one membership row, as
    `_check_c10_rows` and `_check_c10_member`: `left_sim_time` not after
    `joined_sim_time` (both columns present), or a member pair with a
    non-NULL id whose kind has a resolvable records table but no row of that
    table carries the id on the row's `fork_path`.

    Args:
        working: A membership-category working-set table, after the operation.
        state: The working set, for the member kinds' records tables.

    Returns:
        The row's clause, or None when it reads nothing.
    """
    names = set(working.data.schema.names)
    columns: list[str] = []
    failing: list[str] = []
    params: list[object] = []
    if set(TIMING_COLUMNS) <= names:
        columns.extend(TIMING_COLUMNS)
        joined, left = (quoted(c) for c in TIMING_COLUMNS)
        failing.append(f"({left} IS NOT NULL AND {left} <= {joined})")
    kinds = _resolvable_kinds(state)
    for kind_column, id_column in member_pairs(names):
        columns.extend((kind_column, id_column))
        member_kind, member_id = quoted(kind_column), quoted(id_column)
        for position, kind in enumerate(kinds):
            failing.append(
                f"({member_kind} = ? AND {member_id} IS NOT NULL AND NOT EXISTS"
                f" (SELECT 1 FROM {{{position}}} AS r WHERE"
                f' r."fork_path" = {ROW_ALIAS}."fork_path"'
                f' AND r."record_id" = {member_id}))'
            )
            params.append(kind)
    if not failing:
        return None
    return RowClause(
        columns=tuple(columns),
        failing_sql=" OR ".join(failing),
        params=tuple(params),
        reads=tuple(f"records__{kind}" for kind in kinds),
    )


def owner_clause(owner: "TableSpec") -> RowClause:
    """C10's owner clause on one membership row, as `_check_c10_rows`: no row
    of `owner`, the owning kind's records table, carries the row's `record_id`
    on its `fork_path`."""
    return RowClause(
        columns=tuple(sorted(IDENTITY_COLUMNS)),
        failing_sql=(
            f"NOT EXISTS (SELECT 1 FROM {{0}} AS o WHERE"
            f' {SAME_FORK.format(alias="o")} AND o."record_id" = m."record_id")'
        ),
        params=(),
        reads=(owner.name,),
    )


def failing_rows(
    state: "CorruptState",
    table: str,
    clauses: "Sequence[RowClause]",
    touched: pa.Table | None,
) -> dict[tuple[object, ...], frozenset[int]]:
    """The rows of `table` failing a clause, with the indices of the clauses
    each fails, in one statement.

    Args:
        state: The working set, as of after the operation.
        table: The table the clauses read.
        clauses: The table's clauses; non-empty.
        touched: The row identities to evaluate (the table's RowRef identity
            columns), or None to evaluate every row.

    Returns:
        Each failing row's RowRef identity -> the indices of its failing
        clauses.
    """
    working = state.tables[table]
    keys = identity_keys(working)
    key_list = ", ".join(quoted(key) for key in keys)
    with ExitStack() as stack:
        relation = stack.enter_context(state.register_relation(working.data))
        flags: list[str] = []
        params: list[object] = []
        for index, clause in enumerate(clauses):
            reads = [
                stack.enter_context(state.register_relation(state.tables[name].data))
                for name in clause.reads
            ]
            flags.append(
                f"COALESCE({clause.failing_sql.format(*reads)}, FALSE) AS f{index}"
            )
            params.extend(clause.params)
        restriction = ""
        if touched is not None:
            touched_relation = stack.enter_context(
                state.register_relation(touched.select(list(keys)))
            )
            match = " AND ".join(
                f"t.{quote_identifier(key)} = {quoted(key)}" for key in keys
            )
            restriction = (
                f" WHERE EXISTS (SELECT 1 FROM {touched_relation} AS t WHERE {match})"
            )
        any_flag = " OR ".join(f"f{index}" for index in range(len(clauses)))
        sql = (
            f"SELECT * FROM (SELECT {key_list}, {', '.join(flags)}"
            f" FROM {relation} AS {ROW_ALIAS}{restriction}) WHERE {any_flag}"
        )
        rows = state.connection.execute(sql, params).fetchall()
    return {
        tuple(row[: len(keys)]): frozenset(
            index for index, flag in enumerate(row[len(keys) :]) if flag
        )
        for row in rows
    }


def identity_table(
    working: "WorkingTable", identities: "Iterable[tuple[object, ...]]"
) -> pa.Table:
    """Row identities of `working` as an Arrow table typed as its data.

    Args:
        working: A working-set table.
        identities: RowRef identities of its rows.

    Returns:
        One row per identity, over the table's RowRef identity columns.
    """
    keys = identity_keys(working)
    return pa.Table.from_pylist(
        [dict(zip(keys, identity)) for identity in identities],
        schema=pa.schema([working.data.schema.field(key) for key in keys]),
    )


def cell_touches(
    scope: "ResolutionScope", table: str, read: "Collection[str]"
) -> list[tuple[int, tuple[object, ...], str]]:
    """The cells of `read` the acts write on `table` (`act_cells`' rows).

    Args:
        scope: The operation's resolution scope.
        table: A working-set table name.
        read: The columns a subject reads.

    Returns:
        `(draft, row identity, column)` per written cell.
    """
    cells = act_cells(scope, table)
    keys = identity_keys(scope.state.tables[table])
    touches = zip(
        cells.column("draft").to_pylist(),
        zip(*(cells.column(key).to_pylist() for key in keys)),
        cells.column("column").to_pylist(),
    )
    return [touch for touch in touches if touch[2] in read]


def row_clause_drafts(
    scope: "ResolutionScope",
    table: str,
    clauses: "Sequence[RowClause]",
    naming: "Mapping[tuple[object, ...], Set[int]]",
    table_reach: "Set[int]" = frozenset(),
) -> frozenset[int]:
    """The drafts participating in a failing row of `table`: an act writing a
    cell a clause reads on a row failing that clause, a column act on a
    column a failing clause reads (every row), a draft `naming` maps a
    failing row to, or a draft of `table_reach` when any row fails. No
    statement when no act reaches the clauses' rows.

    Args:
        scope: The operation's resolution scope.
        table: A working-set table name.
        clauses: The table's clauses for one check.
        naming: Further rows each draft reaches as a whole (row identity ->
            drafts), whatever the clause it fails.
        table_reach: Drafts reaching every row of `table` through another
            table a clause reads (a column act on a column it reads there).

    Returns:
        Indices into scope.drafts.
    """
    read = {column for clause in clauses for column in clause.columns}
    touches = cell_touches(scope, table, read)
    columns = [
        (draft, act.column_after)
        for draft, act in draft_acts(scope, ColumnAct)
        if act.table == table and act.column_after in read
    ]
    if not touches and not columns and not naming and not table_reach:
        return frozenset()
    touched = (
        None
        if columns or table_reach
        else identity_table(
            scope.state.tables[table],
            {identity for _draft, identity, _column in touches} | naming.keys(),
        )
    )
    failing = failing_rows(scope.state, table, clauses, touched)
    declaring = {
        draft
        for draft, identity, column in touches
        if any(column in clauses[i].columns for i in failing.get(identity, ()))
    }
    failing_columns = {
        column
        for indices in failing.values()
        for i in indices
        for column in clauses[i].columns
    }
    declaring.update(draft for draft, column in columns if column in failing_columns)
    for identity, drafts in naming.items():
        if identity in failing:
            declaring.update(drafts)
    if failing:
        declaring.update(table_reach)
    return frozenset(declaring)


def touched_tables(scope: "ResolutionScope") -> list[str]:
    """Every working-set table an act of scope.drafts names, sorted."""
    return sorted(
        {act.table for draft in scope.drafts for act in draft.acts}
        & scope.state.tables.keys()
    )


def c7_declaring_drafts(scope: "ResolutionScope") -> frozenset[int]:
    """The drafts declaring C7: an act on a cell of a row's NULL group that
    fails on the post-operation state.

    Args:
        scope: The operation's resolution scope.

    Returns:
        Indices into scope.drafts.
    """
    declaring: set[int] = set()
    for table in touched_tables(scope):
        clauses = c7_clauses(scope.state.tables[table])
        if clauses:
            declaring |= row_clause_drafts(scope, table, clauses, {})
    return frozenset(declaring)


def c16_declaring_drafts(scope: "ResolutionScope") -> frozenset[int]:
    """The drafts declaring C16: an act on an enum-domained records cell
    whose value falls outside its declared options after the operation.

    Args:
        scope: The operation's resolution scope.

    Returns:
        Indices into scope.drafts.
    """
    enum_domains = scope.sidecar.enum_domains()
    declaring: set[int] = set()
    for table in touched_tables(scope):
        clauses = c16_clauses(scope.state.tables[table], enum_domains)
        if clauses:
            declaring |= row_clause_drafts(scope, table, clauses, {})
    return frozenset(declaring)


def history_rule_clause(rule: HistoryRule) -> RowClause:
    """C24's clause on a `history` row of one rule's property
    (`history_rule_sql`)."""
    return RowClause(
        columns=_HISTORY_RULE_COLUMNS,
        failing_sql=history_rule_sql(
            quoted("kind"), quoted("property"), quoted("value"), rule
        ),
        params=(),
        reads=(),
    )


def c24_clauses(
    working: "WorkingTable", rules: "Sequence[HistoryRule]"
) -> tuple[RowClause, ...]:
    """C24's clauses on one table, as `_check_c24` reads them: a never-NULL
    column holding NULL, or a value of a bounded BIGINT or DOUBLE column
    outside its bounds; on `history`, each rule's value clause too.

    Args:
        working: A working-set table, as of after the operation.
        rules: `history_value_rules` of the post-operation specs.

    Returns:
        One clause per column it carries that C24 holds, then one per rule.
    """
    spec = working.spec
    names = set(working.data.schema.names)
    never_null = never_null_columns(spec)
    clauses = [
        RowClause(columns=(column.name,), failing_sql=sql, params=(), reads=())
        for column in spec.columns
        if column.name in names
        and (
            sql := value_breaks_sql(
                quoted(column.name),
                column,
                never_null=column.name in never_null,
                encoded=False,
            )
        )
        is not None
    ]
    if spec.name == HISTORY_TABLE and carries(working, _HISTORY_RULE_COLUMNS):
        clauses.extend(history_rule_clause(rule) for rule in rules)
    return tuple(clauses)


def _misbound_drafts(scope: "ResolutionScope") -> frozenset[int]:
    """The drafts whose column act leaves a bound on a column that is
    neither BIGINT nor DOUBLE (`bound_misplaced`)."""
    specs = {spec.name: spec for spec in written_specs(scope)}
    return frozenset(
        draft
        for draft, act in draft_acts(scope, ColumnAct)
        if act.column_after is not None
        and any(
            column.name == act.column_after and bound_misplaced(column)
            for column in specs[act.table].columns
        )
    )


def _history_rule_drafts(
    scope: "ResolutionScope", rules: "Sequence[HistoryRule]"
) -> frozenset[int]:
    """The drafts whose column act on a records column (its name before or
    after) reaches a rule's property, when a `history` row of it fails; one
    statement over `history` for the rules reached, none when no column act
    reaches a rule."""
    kinds = {
        spec.name: spec.record_kind
        for spec in written_specs(scope)
        if spec.category == "records"
    }
    reached: dict[int, set[int]] = {}
    for draft, act in draft_acts(scope, ColumnAct):
        names = {act.column_before, act.column_after}
        for index, (kind, name, _column) in enumerate(rules):
            if kinds.get(act.table) == kind and PROP_PREFIX + name in names:
                reached.setdefault(index, set()).add(draft)
    if not reached or HISTORY_TABLE not in scope.state.tables:
        return frozenset()
    indices = sorted(reached)
    failing = failing_rows(
        scope.state,
        HISTORY_TABLE,
        [history_rule_clause(rules[index]) for index in indices],
        None,
    )
    failed = {indices[clause] for clauses in failing.values() for clause in clauses}
    return frozenset(draft for index in failed for draft in reached[index])


def c24_declaring_drafts(scope: "ResolutionScope") -> frozenset[int]:
    """The drafts declaring C24 (`_check_c24`): an act on a cell C24 holds
    that fails after the operation, a column act leaving a bound on a type
    that cannot carry one, or a column act on a records column whose
    `history` then fails.

    Args:
        scope: The operation's resolution scope.

    Returns:
        Indices into scope.drafts.
    """
    rules = history_value_rules(written_specs(scope))
    declaring = set(_misbound_drafts(scope) | _history_rule_drafts(scope, rules))
    for table in touched_tables(scope):
        clauses = c24_clauses(scope.state.tables[table], rules)
        if clauses:
            declaring |= row_clause_drafts(scope, table, clauses, {})
    return frozenset(declaring)


def _naming_rows(
    working: "WorkingTable", identities: pa.Table
) -> dict[tuple[object, ...], set[int]]:
    """The membership rows whose owner is, or a member pair of which names, a
    records identity of `identities` on the row's fork_path, with the drafts
    touching it.

    Args:
        working: A membership-category working-set table.
        identities: `act_identities` rows.

    Returns:
        Each naming row's RowRef identity -> the drafts whose identity it names.
    """
    keys = identity_keys(working)
    data = working.data
    owner_kind = constant_column(str(working.spec.record_kind), data.num_rows)
    edges = [edge_table(data, keys, owner_kind, data.column("record_id"))]
    edges.extend(
        edge_table(data, keys, data.column(kind_column), data.column(id_column))
        for kind_column, id_column in member_pairs(data.schema.names)
    )
    return naming_rows(edges, keys, identities)


def c10_declaring_drafts(scope: "ResolutionScope") -> frozenset[int]:
    """The drafts declaring C10: those reaching a membership row that fails
    on the post-operation state, through its timing, owner or member pair
    cells, or by removing (or re-keying) the records row of its owner or one
    that a member pair names.

    Args:
        scope: The operation's resolution scope.

    Returns:
        Indices into scope.drafts.
    """
    state = scope.state
    identities = act_identities(
        scope, added=False, removed=True, columns=IDENTITY_COLUMNS
    )
    records = records_by_kind(written_specs(scope))
    membership = [
        name
        for name, working in sorted(state.tables.items())
        if working.spec.category == "membership"
    ]
    declaring: set[int] = set()
    for table in membership:
        working = state.tables[table]
        owner = records.get(str(working.spec.record_kind))
        clauses = [] if owner is None else [owner_clause(owner)]
        clause = c10_clause(working, state)
        if clause is not None:
            clauses.append(clause)
        if clauses:
            naming = _naming_rows(working, identities)
            declaring |= row_clause_drafts(scope, table, clauses, naming)
    return frozenset(declaring)


def c9_declaring_drafts(scope: "ResolutionScope") -> frozenset[int]:
    """The drafts declaring C9: those touching a pinned id's records rows
    (an added row, or a write to a cell C9 reads, never a removal: Decision
    14) where, after the operation, more than one row on the branch carries
    the id or its one row's `created_sim_time` is not an integer at or before
    `slice_at` (`_check_c9`). Read in Arrow; no statement.

    Args:
        scope: The operation's resolution scope.

    Returns:
        Indices into scope.drafts.
    """
    pinned = scope.sidecar.pinned_ids()
    identities = act_identities(scope, added=True, removed=False, columns=_PIN_COLUMNS)
    touches = [
        (draft, (kind, record_id))
        for draft, kind, fork_path, record_id in zip(
            *(identities.column(name).to_pylist() for name in identities.schema.names)
        )
        if fork_path == scope.fork_path and record_id in pinned.get(kind, {}).values()
    ]
    failing = {
        pin for pin in {pin for _draft, pin in touches} if _pin_fails(scope, *pin)
    }
    return frozenset(draft for draft, pin in touches if pin in failing)


def _pin_fails(scope: "ResolutionScope", kind: str, record_id: str) -> bool:
    """`_check_c9`'s verdict for one pinned id on the branch, after the
    operation; a table lacking a column C9 reads is skipped (passes)."""
    data = scope.state.tables[f"records__{kind}"].data
    if not _PIN_COLUMNS <= set(data.schema.names):
        return False
    rows = data.filter(
        pa.array(
            column_is(data, "fork_path", scope.fork_path)
            & column_is(data, "record_id", record_id)
        )
    )
    if rows.num_rows > 1:
        return True
    if rows.num_rows == 0:
        return False
    created = rows.column("created_sim_time")[0].as_py()
    return not isinstance(created, int) or created > scope.slice_at


class C7Oracle:
    """C7: NULL all-or-none, per row and group."""

    code: "CheckCode" = "C7"

    def declaring_drafts(self, scope: "ResolutionScope") -> frozenset[int]:
        """See `c7_declaring_drafts`."""
        return c7_declaring_drafts(scope)


class C9Oracle:
    """C9: pin surface consistency, per pinned id."""

    code: "CheckCode" = "C9"

    def declaring_drafts(self, scope: "ResolutionScope") -> frozenset[int]:
        """See `c9_declaring_drafts`."""
        return c9_declaring_drafts(scope)


class C10Oracle:
    """C10: membership integrity, per membership row."""

    code: "CheckCode" = "C10"

    def declaring_drafts(self, scope: "ResolutionScope") -> frozenset[int]:
        """See `c10_declaring_drafts`."""
        return c10_declaring_drafts(scope)


class C16Oracle:
    """C16: domain closure, per enum-domained records cell."""

    code: "CheckCode" = "C16"

    def declaring_drafts(self, scope: "ResolutionScope") -> frozenset[int]:
        """See `c16_declaring_drafts`."""
        return c16_declaring_drafts(scope)


class C24Oracle:
    """C24: column values, per cell, `history` row and bounded column."""

    code: "CheckCode" = "C24"

    def declaring_drafts(self, scope: "ResolutionScope") -> frozenset[int]:
        """See `c24_declaring_drafts`."""
        return c24_declaring_drafts(scope)
