"""The contract-rule oracle: which drafts no check declares still break a
rule the contract states and its conformance procedure does not check (R1
to R8), so declare `contract-only` rather than `none`.

Each rule's subject and read set follow the checks' participation model: a
history series (R1 to R3), a records identity (R4), a table's index sequence
(R5), a cell (R6, R8), a membership row (R7), or an engine-written column
entry (R8). Each is evaluated on the post-operation state for the subjects
the candidates' acts reach, in one statement per table and rule family; no
statement when none is reached. See
`docs/architecture/corrupters.md` § The impact
vocabulary.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import pyarrow as pa

from fabulexa_forge._sql import quote_identifier
from fabulexa_forge.corrupters.impact.drafts import ColumnAct
from fabulexa_forge.corrupters.impact.groups import (
    GROUP_ROWS,
    dense_order_sql,
    group_drafts,
)
from fabulexa_forge.corrupters.impact.oracles_rows import (
    IDENTITY_COLUMNS,
    SAME_FORK,
    RowClause,
    quoted,
    row_clause_drafts,
    touched_tables,
)
from fabulexa_forge.corrupters.impact.touched import (
    HISTORY_TABLE,
    IDENTITY_SCHEMA,
    REACH_HISTORY,
    SERIES_KEYS,
    act_identities,
    act_images,
    column_is,
    constant_column,
    draft_acts,
    holder_naming,
    series_reach,
    written_specs,
)
from fabulexa_forge.reader.conformance import (
    _PS_ENGINE_RUN_COLUMN,
    _PS_LIFECYCLE_ENGINE_KINDS,
    _PS_PARENT_LINK,
    _PS_ROLE_COLLECTIONS,
    _PS_ROLE_RUN_COLUMN,
    _normalize_type,
    _records_by_kind,
)
from fabulexa_forge.reader.records_columns import REF_INDEX_PREFIX

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fabulexa_forge.corrupters.impact.drafts import ResolutionScope
    from fabulexa_forge.reader.sidecar import ColumnSpec, TableSpec

_ENGINE_TAG_CONTRACT: dict[str, tuple[str, bool]] = {
    "lifecycle_state": ("VARCHAR", False),
    "lifecycle_run": ("BIGINT", True),
    "lifecycle_entered": ("BIGINT", False),
}
"""§ Engine-written columns: a lifecycle column's type and whether its
emitted values are never NULL, by its `engine_written` tag (its name carries
the lifecycle)."""

_ENGINE_COLUMN_CONTRACT: dict[str, tuple[str, bool]] = {
    "prop__capacity__units": ("BIGINT", True),
    "prop__capacity__allocated": ("BIGINT", True),
    "prop__capacity__retiring": ("BOOLEAN", True),
    "prop__capacity__open": ("BOOLEAN", True),
    "prop__capacity__queue": ("VARCHAR", True),
    "ref_index__capacity__queue": ("BIGINT", True),
    "prop__booking__slot_interval": ("BIGINT", True),
    "prop__booking__horizon": ("BIGINT", True),
    "prop__booking__min_lead": ("BIGINT", False),
    "prop__booking__discipline": ("VARCHAR", True),
    "prop__booking__window": ("VARCHAR", False),
    "prop__booking__next_opening": ("BIGINT", True),
    "prop__booking__retiring": ("BOOLEAN", True),
}
"""§ Engine-written columns: each capacity and booking-supply column's type
and whether its emitted values are never NULL."""

_RUN_KINDS = frozenset(kind for kind, _ in _PS_LIFECYCLE_ENGINE_KINDS)
"""The engine kinds whose `prop__run` names a lifecycle run (C18's run
cast)."""

_INDEX_COLUMNS = frozenset({"fork_path", "record_index", "created_sim_time"})
"""The records cells R5 reads: the index sequence and the creation order it
follows."""

_IDENTITY_KEYS = ("fork_path", "record_id")
"""A records identity's key within its table (R4's group)."""


def engine_column_contract(
    table: "TableSpec", column: "ColumnSpec"
) -> tuple[str, bool] | None:
    """The contract type of an engine-written column and whether its values
    are never NULL (§ Engine-written columns).

    A roles binding's `elem__run` and an `engine__decision` or
    `engine__waiter` row's `prop__run` carry no `engine_written` tag; each
    holds a `run__<L>` value (§ Lifecycle columns), so it takes that
    column's type. Its values are C18's to hold, so no never-NULL contract.

    Args:
        table: The column's table entry.
        column: A column entry of `table`.

    Returns:
        `(type, never NULL)`, or None for a column the table does not cover
        (an author column, or a renamed capacity or booking column).
    """
    run_type = _ENGINE_TAG_CONTRACT["lifecycle_run"][0]
    if (
        table.category == "membership"
        and table.property in _PS_ROLE_COLLECTIONS
        and column.name == _PS_ROLE_RUN_COLUMN
    ) or (
        table.category == "records"
        and table.record_kind in _RUN_KINDS
        and column.name == _PS_ENGINE_RUN_COLUMN
    ):
        return run_type, False
    tag = column.engine_written
    if tag is None:
        return None
    if tag in _ENGINE_TAG_CONTRACT:
        return _ENGINE_TAG_CONTRACT[tag]
    if tag == _PS_PARENT_LINK:
        linked = "BIGINT" if column.name.startswith(REF_INDEX_PREFIX) else "VARCHAR"
        return linked, False
    return _ENGINE_COLUMN_CONTRACT.get(column.name)


def _series_drafts(scope: "ResolutionScope") -> frozenset[int]:
    """R1 to R3: a series a `history` act touches whose `sim_time` ties, two
    consecutive rows of which hold the same value, or a row of which lies
    past `slice_at`, after the operation."""
    reach = series_reach(scope)
    reach = reach.filter(pa.array(column_is(reach, "reach", REACH_HISTORY)))
    if reach.num_rows == 0 or HISTORY_TABLE not in scope.state.tables:
        return frozenset()
    touches = [
        (draft, tuple(key))
        for draft, *key in zip(
            *(reach.column(name).to_pylist() for name in ("draft", *SERIES_KEYS))
        )
    ]
    series = ", ".join(quote_identifier(key) for key in SERIES_KEYS)
    return group_drafts(
        scope.state,
        scope.state.tables[HISTORY_TABLE].data,
        SERIES_KEYS,
        touches,
        f"SELECT DISTINCT {series} FROM ("
        f"  SELECT {series}, sim_time, value, ROW_NUMBER() OVER w AS position,"
        f"    LAG(sim_time) OVER w AS previous_time,"
        f"    LAG(value) OVER w AS previous_value"
        f"  FROM {GROUP_ROWS}"
        f"  WINDOW w AS (PARTITION BY {series} ORDER BY sim_time, value)"
        f") WHERE sim_time > ? OR (position > 1 AND (sim_time = previous_time"
        f" OR value IS NOT DISTINCT FROM previous_value))",
        (scope.slice_at,),
    )


def _records_drafts(
    scope: "ResolutionScope", records: "Mapping[str, TableSpec]"
) -> frozenset[int]:
    """R4 and R5 per records table: an identity an act touches that more
    than one row carries; an index sequence (per fork_path) an act touches
    (a row added or removed, or its index, creation time or fork_path
    written) whose record_index does not run 0..n-1 or does not follow
    creation order (`created_sim_time` decreasing as it rises)."""
    identities = act_identities(
        scope, added=True, removed=True, columns=IDENTITY_COLUMNS
    )
    identity_touches = list(
        zip(*(identities.column(name).to_pylist() for name in IDENTITY_SCHEMA.names))
    )
    declaring: set[int] = set()
    keys = ", ".join(quote_identifier(key) for key in _IDENTITY_KEYS)
    for kind, spec in records.items():
        data = scope.state.tables[spec.name].data
        declaring |= group_drafts(
            scope.state,
            data,
            _IDENTITY_KEYS,
            [
                (draft, (fork_path, record_id))
                for draft, touched_kind, fork_path, record_id in identity_touches
                if touched_kind == kind
            ],
            f"SELECT {keys} FROM {GROUP_ROWS} GROUP BY {keys} HAVING count(*) > 1",
        )
        declaring |= group_drafts(
            scope.state,
            data,
            ("fork_path",),
            [
                (draft, (image["fork_path"],))
                for draft, image in act_images(
                    scope, spec.name, added=True, removed=True, columns=_INDEX_COLUMNS
                )
            ],
            dense_order_sql(("fork_path",), "record_index", "created_sim_time"),
        )
    return frozenset(declaring)


def cell_clauses(spec: "TableSpec") -> tuple[RowClause, ...]:
    """R6 and R8's cell clauses on one table: a column declaring `required`
    holds NULL, or a value (read as DOUBLE) below its `min` or above its
    `max`; a never-NULL engine-written column holds NULL.

    Args:
        spec: A working-set table's post-operation spec.

    Returns:
        One clause per column carrying a declaration or a never-NULL
        contract.
    """
    clauses: list[RowClause] = []
    for column in spec.columns:
        cell = quoted(column.name)
        contract = engine_column_contract(spec, column)
        terms: list[str] = []
        params: list[object] = []
        if column.required is True or (contract is not None and contract[1]):
            terms.append(f"{cell} IS NULL")
        for bound, operator in ((column.min, "<"), (column.max, ">")):
            if bound is not None:
                terms.append(f"TRY_CAST({cell} AS DOUBLE) {operator} ?")
                params.append(bound)
        if terms:
            clauses.append(
                RowClause(
                    columns=(column.name,),
                    failing_sql=" OR ".join(terms),
                    params=tuple(params),
                    reads=(),
                )
            )
    return tuple(clauses)


def _cell_drafts(scope: "ResolutionScope") -> frozenset[int]:
    """R6 and R8's cells: an act writing a declared or never-NULL cell (a
    copy counting only the cells it transformed) that fails after the
    operation."""
    declaring: set[int] = set()
    for table in touched_tables(scope):
        clauses = cell_clauses(scope.state.tables[table].spec)
        if clauses:
            declaring |= row_clause_drafts(scope, table, clauses, {})
    return frozenset(declaring)


def _owner_drafts(
    scope: "ResolutionScope", records: "Mapping[str, TableSpec]"
) -> frozenset[int]:
    """R7: a membership row with no records row of its owner on its
    fork_path, reached through its owner cells or by an act on the owner's
    identity (a removed or re-keyed records row)."""
    declaring: set[int] = set()
    for spec in written_specs(scope):
        owner = records.get(str(spec.record_kind))
        if spec.category != "membership" or owner is None:
            continue
        working = scope.state.tables[spec.name]
        clause = RowClause(
            columns=tuple(sorted(IDENTITY_COLUMNS)),
            failing_sql=(
                f"NOT EXISTS (SELECT 1 FROM {{0}} AS o WHERE"
                f' {SAME_FORK.format(alias="o")} AND o."record_id" = m."record_id")'
            ),
            params=(),
            reads=(owner.name,),
        )
        naming = holder_naming(
            scope,
            working,
            constant_column(str(owner.record_kind), working.data.num_rows),
            working.data.column("record_id"),
            IDENTITY_COLUMNS,
        )
        declaring |= row_clause_drafts(scope, spec.name, (clause,), naming)
    return frozenset(declaring)


def _retype_drafts(scope: "ResolutionScope") -> frozenset[int]:
    """R8's column entries: a column act leaving an engine-written column
    with a type other than its contract type. Reads the post-operation
    specs; no statement."""
    declaring: set[int] = set()
    for draft, act in draft_acts(scope, ColumnAct):
        if act.column_after is None:
            continue
        spec = scope.state.tables[act.table].spec
        (column,) = (c for c in spec.columns if c.name == act.column_after)
        contract = engine_column_contract(spec, column)
        if contract is not None and _normalize_type(column.type) != contract[0]:
            declaring.add(draft)
    return frozenset(declaring)


def contract_rule_drafts(
    scope: "ResolutionScope", candidates: frozenset[int]
) -> frozenset[int]:
    """The candidate drafts that break a contract rule (R1 to R8).

    Args:
        scope: The operation's resolution scope.
        candidates: The drafts no check oracle declared.

    Returns:
        The subset of candidates whose acts participate in a broken rule's
        subject on the post-operation state; the rest of the candidates
        declare `none`.
    """
    if not candidates:
        return frozenset()
    order = sorted(candidates)
    narrowed = replace(scope, drafts=tuple(scope.drafts[i] for i in order))
    records = _records_by_kind(written_specs(narrowed))
    breaking = (
        _series_drafts(narrowed)
        | _records_drafts(narrowed, records)
        | _cell_drafts(narrowed)
        | _owner_drafts(narrowed, records)
        | _retype_drafts(narrowed)
    )
    return frozenset(order[i] for i in breaking)
