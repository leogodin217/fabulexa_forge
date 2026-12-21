"""The contract-rule oracle: which rules the contract states and its
conformance procedure does not check each draft breaks, by `ContractRule`
name.

Each rule's subject and read set follow the checks' participation model: a
history series (its three rules), a records identity, a table's index
sequence, a cell (a declared value, a never-NULL engine-written column), or a
holders or waiters interval (`interval_rule`). Each is evaluated on the
post-operation state for the subjects the drafts' acts reach, in one statement
per table and rule (one for the three series rules); no statement when none is
reached. See `docs/architecture/corrupters.md` § The impact vocabulary.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pyarrow as pa

from fabulexa_forge._sql import quote_identifier
from fabulexa_forge.corrupters.impact.drafts import ContractRule
from fabulexa_forge.corrupters.impact.groups import (
    GROUP_ROWS,
    dense_order_sql,
    failing_groups,
    group_drafts,
)
from fabulexa_forge.corrupters.impact.interval_rule import interval_rule_drafts
from fabulexa_forge.corrupters.impact.oracles_rows import (
    IDENTITY_COLUMNS,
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
    series_reach,
    written_specs,
)
from fabulexa_forge.reader.conformance import (
    engine_column_contract,
    records_by_kind,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from fabulexa_forge.corrupters.impact.drafts import ResolutionScope
    from fabulexa_forge.reader.sidecar import TableSpec

_INDEX_COLUMNS = frozenset({"fork_path", "record_index", "created_sim_time"})
"""The records cells the index rule reads: the index sequence and the creation order it
follows."""

_IDENTITY_KEYS = ("fork_path", "record_id")
"""A records identity's key within its table."""

_SERIES_RULES = (
    ContractRule.HISTORY_TIME_INCREASES,
    ContractRule.HISTORY_VALUE_CHANGES,
    ContractRule.HISTORY_WITHIN_SLICE,
)
"""The rules of a `history` series, in the order of the series statement's
flags."""


def _series_drafts(
    scope: "ResolutionScope",
) -> dict[ContractRule, frozenset[int]]:
    """The series rules: per rule, the drafts whose `history` act touches a
    series that breaks it after the operation (a tied `sim_time`, two
    consecutive rows of one value, a row past `slice_at`), in one statement
    returning which rules each series breaks."""
    reach = series_reach(scope)
    reach = reach.filter(pa.array(column_is(reach, "reach", REACH_HISTORY)))
    if reach.num_rows == 0 or HISTORY_TABLE not in scope.state.tables:
        return {}
    touches = [
        (draft, tuple(key))
        for draft, *key in zip(
            *(reach.column(name).to_pylist() for name in ("draft", *SERIES_KEYS))
        )
    ]
    series = ", ".join(quote_identifier(key) for key in SERIES_KEYS)
    rows = failing_groups(
        scope.state,
        scope.state.tables[HISTORY_TABLE].data,
        SERIES_KEYS,
        touches,
        f"SELECT {series}, bool_or(tied), bool_or(repeated), bool_or(past) FROM ("
        f"  SELECT {series}, sim_time > ? AS past,"
        f"    position > 1 AND sim_time = previous_time AS tied,"
        f"    position > 1 AND value IS NOT DISTINCT FROM previous_value AS repeated"
        f"  FROM (SELECT {series}, sim_time, value, ROW_NUMBER() OVER w AS position,"
        f"      LAG(sim_time) OVER w AS previous_time,"
        f"      LAG(value) OVER w AS previous_value"
        f"    FROM {GROUP_ROWS}"
        f"    WINDOW w AS (PARTITION BY {series} ORDER BY sim_time, value))"
        f") WHERE tied OR repeated OR past GROUP BY {series}",
        (scope.slice_at,),
        "SELECT * FROM {data}",
    )
    broken = {row[: len(SERIES_KEYS)]: row[len(SERIES_KEYS) :] for row in rows}
    return {
        rule: frozenset(
            draft for draft, key in touches if key in broken and broken[key][flag]
        )
        for flag, rule in enumerate(_SERIES_RULES)
    }


def _identity_drafts(
    scope: "ResolutionScope", records: "Mapping[str, TableSpec]"
) -> frozenset[int]:
    """The drafts touching a records identity that more than one row of its
    table carries."""
    identities = act_identities(
        scope, added=True, removed=True, columns=IDENTITY_COLUMNS
    )
    touches = list(
        zip(*(identities.column(name).to_pylist() for name in IDENTITY_SCHEMA.names))
    )
    keys = ", ".join(quote_identifier(key) for key in _IDENTITY_KEYS)
    declaring: set[int] = set()
    for kind, spec in records.items():
        declaring |= group_drafts(
            scope.state,
            scope.state.tables[spec.name].data,
            _IDENTITY_KEYS,
            [
                (draft, (fork_path, record_id))
                for draft, touched_kind, fork_path, record_id in touches
                if touched_kind == kind
            ],
            f"SELECT {keys} FROM {GROUP_ROWS} GROUP BY {keys} HAVING count(*) > 1",
        )
    return frozenset(declaring)


def _index_drafts(
    scope: "ResolutionScope", records: "Mapping[str, TableSpec]"
) -> frozenset[int]:
    """The drafts touching a records table's index sequence, per fork_path (a
    row added or removed, or its index, creation time or fork_path written),
    whose record_index does not run 0..n-1 or does not follow creation order
    (`created_sim_time` decreasing as it rises)."""
    declaring: set[int] = set()
    for spec in records.values():
        declaring |= group_drafts(
            scope.state,
            scope.state.tables[spec.name].data,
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


def declared_value_clauses(spec: "TableSpec") -> tuple[RowClause, ...]:
    """The declared-value clauses on one table: a column declaring `required`
    holds NULL, or a value (read as DOUBLE) below its `min` or above its
    `max`.

    Args:
        spec: A working-set table's post-operation spec.

    Returns:
        One clause per column carrying a declaration.
    """
    clauses: list[RowClause] = []
    for column in spec.columns:
        cell = quoted(column.name)
        terms = [f"{cell} IS NULL"] if column.required is True else []
        params: list[object] = []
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


def never_null_clauses(spec: "TableSpec") -> tuple[RowClause, ...]:
    """The engine-written cell clauses on one table: a column whose contract
    says its values are never NULL holds NULL.

    Args:
        spec: A working-set table's post-operation spec.

    Returns:
        One clause per never-NULL engine-written column.
    """
    return tuple(
        RowClause(
            columns=(column.name,),
            failing_sql=f"{quoted(column.name)} IS NULL",
            params=(),
            reads=(),
        )
        for column in spec.columns
        if (contract := engine_column_contract(column)) is not None and contract[1]
    )


def _cell_drafts(
    scope: "ResolutionScope",
    clauses_of: "Callable[[TableSpec], tuple[RowClause, ...]]",
) -> frozenset[int]:
    """The drafts writing a cell `clauses_of` its table holds to a clause (a
    copy counting only the cells it transformed) that fails after the
    operation."""
    declaring: set[int] = set()
    for table in touched_tables(scope):
        clauses = clauses_of(scope.state.tables[table].spec)
        if clauses:
            declaring |= row_clause_drafts(scope, table, clauses, {})
    return frozenset(declaring)


def contract_rules_broken(
    scope: "ResolutionScope",
) -> "Mapping[int, tuple[ContractRule, ...]]":
    """Every contract rule each draft of one operation breaks.

    Args:
        scope: The operation's resolution scope.

    Returns:
        Draft index to rule names in ContractRule order; a draft that breaks
        none is absent. A fixed number of statements per touched table and
        rule, whatever the draft count.
    """
    records = records_by_kind(written_specs(scope))
    drafts = {
        **_series_drafts(scope),
        ContractRule.ONE_ROW_PER_RECORD: _identity_drafts(scope, records),
        ContractRule.RECORD_INDEX_DENSE: _index_drafts(scope, records),
        ContractRule.DECLARED_VALUE_HOLDS: _cell_drafts(scope, declared_value_clauses),
        ContractRule.ENGINE_COLUMN_HOLDS_TYPE: _cell_drafts(scope, never_null_clauses),
        ContractRule.INTERVAL_WITHIN_HOLDER: interval_rule_drafts(scope),
    }
    broken: dict[int, tuple[ContractRule, ...]] = {}
    for rule in ContractRule:
        for draft in drafts.get(rule, frozenset()):
            broken[draft] = (*broken.get(draft, ()), rule)
    return broken
