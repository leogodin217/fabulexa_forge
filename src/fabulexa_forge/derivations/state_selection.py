"""State-selection derivation: the records a `state` selector selects.

A record is selected at an instant when, for every entry `L: X` of the
selector, X admits its state in lifecycle L as of that instant (state-selection.md): at
the tape's end the records cell `prop__state__<L>`, before it the as-of winner
of its `state__<L>` series in `history` (NULL when none: never started). The
admission test is the rendering authority's condition over that state as
VARCHAR, so `not_in` is the exact complement. The records selected at one
horizon (`build_state_selected_at_sql`) are the table renders' semi-join;
`selected_state_properties` and `state_selected_condition_sql` are the pieces
the selection-aware fold (row_state_events.py) classifies its events with.

Layer-direction invariant: imports only the reader, `fabulexa_forge._sql`,
the derivations layer's own helpers, and stdlib. Never imports exporters.* or
config (`PredicateValue` TYPE_CHECKING only).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fabulexa_forge.config.models import PredicateValue
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge._sql import render_predicate_condition, sql_literal
from fabulexa_forge.derivations.properties import build_history_asof_join
from fabulexa_forge.reader.errors import ColumnNotFoundError
from fabulexa_forge.reader.records_columns import (
    RECORDS_TABLE_PREFIX,
    STATE_SQL_TYPE,
    lifecycle_state_column,
    lifecycle_state_property,
)

#: The records relation's alias (the as-of join's ON clause reads it).
_RECORDS_ALIAS = "_rec"
#: The per-record state relation's alias the selector's conditions qualify.
_STATES_ALIAS = '"_sel"'


def _state_expr_and_join(
    fork_path: str, kind: str, lifecycle: str, ordinal: int, horizon: int | None
) -> tuple[str, str]:
    """One lifecycle's state expression as VARCHAR, and its supporting join.

    Args:
        fork_path: The sole branch.
        kind: The record kind.
        lifecycle: The lifecycle name.
        ordinal: The entry's position, naming its join alias.
        horizon: The inclusive instant, or None for the records cell.

    Returns:
        (the state expression, the LEFT JOIN clause with a leading space;
        empty when the cell is read).
    """
    if horizon is None:
        cell = f'"{_RECORDS_ALIAS}"."{lifecycle_state_column(lifecycle)}"'
        return f"CAST({cell} AS {STATE_SQL_TYPE})", ""
    join_sql, value_expr = build_history_asof_join(
        fork_path,
        kind,
        lifecycle_state_property(lifecycle),
        f"_state_{ordinal}",
        horizon,
        inclusive=True,
    )
    return value_expr, join_sql


def selected_state_properties(
    sidecar: "Sidecar", kind: str, selection: Mapping[str, "PredicateValue"]
) -> list[str]:
    """Each selected lifecycle's state property `state__<L>`, selection order.

    Args:
        sidecar: The emit's sidecar.
        kind: A declared type.
        selection: Lifecycle -> checked `state` value.

    Returns:
        The `history` property of each entry's lifecycle.

    Raises:
        ColumnNotFoundError: a `prop__state__<L>` column is absent (the caller
            applies the absent-key rule first on a marked bundle).
    """
    table_name = f"{RECORDS_TABLE_PREFIX}{kind}"
    present = {col.name for col in sidecar.columns(table_name)}
    for lifecycle in selection:
        column = lifecycle_state_column(lifecycle)
        if column not in present:
            raise ColumnNotFoundError(
                f"no column named '{column}' on table '{table_name}'"
            )
    return [lifecycle_state_property(lifecycle) for lifecycle in selection]


def _selection_conditions(
    selection: Mapping[str, "PredicateValue"], alias: str
) -> list[str]:
    """Each entry's admission condition over `<alias>."state__<L>"` (VARCHAR).

    Args:
        selection: Lifecycle -> checked `state` value.
        alias: The quoted alias of a relation carrying one `state__<L>`
            column per entry.

    Returns:
        One condition per entry, selection order.
    """
    return [
        render_predicate_condition(
            lifecycle_state_property(lifecycle), value, STATE_SQL_TYPE, alias
        )
        for lifecycle, value in selection.items()
    ]


def state_selected_condition_sql(
    selection: Mapping[str, "PredicateValue"], alias: str
) -> str:
    """Whether a state row is selected: a non-NULL BOOLEAN.

    Every entry's condition (render_predicate_condition over the state as
    VARCHAR) AND-joined, TRUE only when the conjunction is TRUE; a NULL
    state (never started) is admitted only by a value that admits NULL.

    Args:
        selection: Lifecycle -> checked `state` value.
        alias: The quoted alias of a relation carrying one `state__<L>`
            column per entry.

    Returns:
        A BOOLEAN SQL expression, never NULL.
    """
    return f"({' AND '.join(_selection_conditions(selection, alias))}) IS TRUE"


def build_state_selected_at_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    selection: Mapping[str, "PredicateValue"],
    *,
    horizon: int | None,
) -> str:
    """The record ids selected at one horizon: the table renders' semi-join
    (state-selection.md).

    A record is selected when, for every entry L: X, X admits its state in L,
    compiled by render_predicate_condition over that state as VARCHAR. With
    `horizon` None the state is the records cell `prop__state__<L>` (the
    tape's end); otherwise the tie-order as-of winner of `state__<L>` in
    `history` at or before `horizon` (NULL when none: never started). Reads
    `history` and `records__<kind>` only, so a caller that shadows base tables
    with a truncated tape gets the selection at that tape.

    Args:
        sidecar: The emit's sidecar.
        fork_path: The sole branch.
        kind: A declared type running every lifecycle in `selection`.
        selection: Lifecycle -> checked `state` value.
        horizon: The instant, or None for the records cells.

    Returns:
        A SELECT of distinct `record_id`; fan-out-free; no ORDER BY.

    Raises:
        ColumnNotFoundError: a `prop__state__<L>` column is absent (the caller
            applies the absent-key rule first on a marked bundle).
    """
    table_name = f"{RECORDS_TABLE_PREFIX}{kind}"
    state_names = selected_state_properties(sidecar, kind, selection)
    state_parts: list[str] = []
    joins: list[str] = []
    for ordinal, (lifecycle, state_name) in enumerate(
        zip(selection, state_names, strict=True)
    ):
        state_expr, join_sql = _state_expr_and_join(
            fork_path, kind, lifecycle, ordinal, horizon
        )
        state_parts.append(f'{state_expr} AS "{state_name}"')
        joins.append(join_sql)
    conditions = _selection_conditions(selection, _STATES_ALIAS)
    created_bound = (
        ""
        if horizon is None
        else f' AND "{_RECORDS_ALIAS}"."created_sim_time" <= {horizon}'
    )
    states_sql = (
        f'SELECT "{_RECORDS_ALIAS}"."record_id", {", ".join(state_parts)}'
        f' FROM "{table_name}" AS "{_RECORDS_ALIAS}"{"".join(joins)}'
        f' WHERE "{_RECORDS_ALIAS}"."fork_path" = {sql_literal(fork_path)}'
        f"{created_bound}"
    )
    return (
        f'SELECT DISTINCT {_STATES_ALIAS}."record_id" FROM ({states_sql})'
        f" AS {_STATES_ALIAS} WHERE {' AND '.join(conditions)}"
    )
