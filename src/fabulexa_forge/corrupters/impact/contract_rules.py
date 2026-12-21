"""The contract-rule oracle: which rules the contract states and its
conformance procedure does not check each draft breaks, by `ContractRule`
name.

Each rule's subject and read set follow the checks' participation model: a
cell (a declared value, a never-NULL engine-written column), or a holders or
waiters interval (`interval_rule`). Each is evaluated on the post-operation
state for the subjects the drafts' acts reach, in one statement per table and
rule; no statement when none is reached. See `docs/architecture/corrupters.md`
§ The impact vocabulary.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fabulexa_forge.corrupters.impact.drafts import ContractRule
from fabulexa_forge.corrupters.impact.interval_rule import interval_rule_drafts
from fabulexa_forge.corrupters.impact.oracles_rows import (
    RowClause,
    quoted,
    row_clause_drafts,
    touched_tables,
)
from fabulexa_forge.reader.conformance import engine_column_contract

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from fabulexa_forge.corrupters.impact.drafts import ResolutionScope
    from fabulexa_forge.reader.sidecar import TableSpec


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
    drafts = {
        ContractRule.DECLARED_VALUE_HOLDS: _cell_drafts(scope, declared_value_clauses),
        ContractRule.ENGINE_COLUMN_HOLDS_TYPE: _cell_drafts(scope, never_null_clauses),
        ContractRule.INTERVAL_WITHIN_HOLDER: interval_rule_drafts(scope),
    }
    broken: dict[int, tuple[ContractRule, ...]] = {}
    for rule in ContractRule:
        for draft in drafts.get(rule, frozenset()):
            broken[draft] = (*broken.get(draft, ()), rule)
    return broken
