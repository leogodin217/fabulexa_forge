"""State-selection derivation: the records a `state` selector selects.

A record is selected at an instant when, for every entry `L: X` of the
selector, X admits its state in lifecycle L as of that instant (doc § 3): at
the tape's end the records cell `prop__state__<L>`, before it the as-of winner
of its `state__<L>` series in `history` (NULL when none: never started). The
admission test is the rendering authority's condition over that state as
VARCHAR, so `not_in` is the exact complement. Two relations read it: the
records selected at one horizon (`build_state_selected_at_sql`, the table
renders' semi-join) and each records row's selection spans
(`build_state_selection_intervals_sql`); `selected_state_properties` and
`state_selected_condition_sql` are the pieces the selection-aware fold
(row_state_events.py) classifies its events with.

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

from fabulexa_forge._sql import _sql_literal, render_predicate_condition
from fabulexa_forge.derivations.properties import (
    build_history_asof_join,
    build_tracked_carry_sql,
)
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
    (doc § 5).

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
        f' WHERE "{_RECORDS_ALIAS}"."fork_path" = {_sql_literal(fork_path)}'
        f"{created_bound}"
    )
    return (
        f'SELECT DISTINCT {_STATES_ALIAS}."record_id" FROM ({states_sql})'
        f" AS {_STATES_ALIAS} WHERE {' AND '.join(conditions)}"
    )


def _interval_probes_sql(
    fork_path: str, kind: str, state_props: list[str], reconcile_at: int | None
) -> str:
    """The instants at which a records row's selection may change.

    Per "_rows" row: its created_sim_time; each later instant at which one of
    `state_props` has a `history` row (at or before `reconcile_at` when set);
    and, under `reconcile_at`, that instant read off the records cells
    ("_cell" TRUE), which overrides a history probe there.

    Args:
        fork_path: The sole branch.
        kind: The record kind.
        state_props: The selected lifecycles' `state__<L>` properties.
        reconcile_at: The tape's-end instant, or None.

    Returns:
        A SELECT of (record_id, row_ordinal, _t, _cell, _tie_rank); the tie
        rank is NULL (each probe reads its instant's as-of winner).
    """
    prop_list = ", ".join(_sql_literal(prop) for prop in sorted(state_props))
    no_rank = "CAST(NULL AS BIGINT)"
    history_bound = "" if reconcile_at is None else f' AND "sim_time" <= {reconcile_at}'
    instants = (
        'SELECT DISTINCT "record_id", "sim_time" FROM "history"'
        f' WHERE "fork_path" = {_sql_literal(fork_path)}'
        f' AND "kind" = {_sql_literal(kind)}'
        f' AND "property" IN ({prop_list}){history_bound}'
    )
    parts = [
        'SELECT "record_id", "row_ordinal", "created_sim_time" AS "_t",'
        f' FALSE AS "_cell", {no_rank} AS "_tie_rank" FROM "_rows"',
        'SELECT "r"."record_id", "r"."row_ordinal", "h"."sim_time", FALSE,'
        f' {no_rank} FROM ({instants}) AS "h"'
        ' JOIN "_rows" AS "r" ON "r"."record_id" = "h"."record_id"'
        ' WHERE "h"."sim_time" > "r"."created_sim_time"',
    ]
    if reconcile_at is not None:
        parts.append(
            'SELECT "record_id", "row_ordinal",'
            f' CAST({reconcile_at} AS BIGINT), TRUE, {no_rank} FROM "_rows"'
            f' WHERE "created_sim_time" <= {reconcile_at}'
        )
    return " UNION ALL ".join(parts)


def build_state_selection_intervals_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    selection: Mapping[str, "PredicateValue"],
    *,
    reconcile_at: int | None,
) -> str:
    """Per records row of `kind`, the maximal spans during which it is selected
    (doc § 3, § 6).

    A record is selected at t when every entry admits its tie-order as-of state
    at t (NULL = never started), compiled through render_predicate_condition
    over that state as VARCHAR, so not_in is the exact complement and a state
    a defect put outside L's states is held by a not_in and by no positive
    value (Claim 30). With `reconcile_at` set, the records cells override
    `history` at that instant (the tape's-end reconciliation, doc § 11) and no
    later history row is read. Reads `history` and `records__<kind>` only.

    The selection is evaluated at the row's created_sim_time and at each later
    instant a selected lifecycle's series changes (each instant's as-of winner,
    the window carry of `build_tracked_carry_sql`); a span opens where it turns
    selected and closes where it turns unselected. Rows are numbered as the
    fold's spine numbers them (`build_records_row_ordinal_sql`).

    Args:
        sidecar: The emit's sidecar.
        fork_path: The sole branch.
        kind: A declared type.
        selection: Lifecycle -> checked `state` value.
        reconcile_at: The tape's-end instant at which the records cells
            override `history`, or None.

    Returns:
        A SELECT of (record_id, row_ordinal, selected_from, selected_to):
        selected_to NULL while still selected; a deactivation ends no span.
        No ORDER BY.

    Raises:
        ColumnNotFoundError: a `prop__state__<L>` column is absent.
    """
    # The row numbering lives beside the fold, which imports this module; the
    # import at the one call keeps the two modules' imports acyclic.
    from fabulexa_forge.derivations.row_state_events import (
        build_records_row_ordinal_sql,
    )

    state_props = selected_state_properties(sidecar, kind, selection)
    carried = build_tracked_carry_sql(
        fork_path,
        kind,
        state_props,
        "_probes",
        "_t",
        "_tie_rank",
        ("record_id", "row_ordinal", "_t", "_cell"),
    )
    state_columns: list[str] = []
    for index, lifecycle in enumerate(selection):
        carried_state = f'"_c"."_v{index}"'
        if reconcile_at is not None:
            cell = (
                f'CAST("_r"."{lifecycle_state_column(lifecycle)}" AS {STATE_SQL_TYPE})'
            )
            carried_state = (
                f'CASE WHEN "_c"."_cell" THEN {cell} ELSE {carried_state} END'
            )
        state_columns.append(
            f'{carried_state} AS "{lifecycle_state_property(lifecycle)}"'
        )
    cell_join = (
        ""
        if reconcile_at is None
        else ' JOIN "_rows" AS "_r" ON "_r"."record_id" = "_c"."record_id"'
        ' AND "_r"."row_ordinal" = "_c"."row_ordinal"'
    )
    states = (
        'SELECT "_c"."record_id", "_c"."row_ordinal", "_c"."_t", "_c"."_cell",'
        f' {", ".join(state_columns)} FROM "_carried" AS "_c"{cell_join}'
    )
    row = '"record_id", "row_ordinal"'
    selected = (
        f'SELECT {row}, "_t",'
        f' {state_selected_condition_sql(selection, _STATES_ALIAS)} AS "_selected"'
        f" FROM ({states}) AS {_STATES_ALIAS}"
        f' QUALIFY row_number() OVER (PARTITION BY {row}, "_t"'
        ' ORDER BY "_cell" DESC) = 1'
    )
    flips = (
        f'SELECT {row}, "_t", "_selected" FROM "_selected"'
        ' QUALIFY "_selected" IS DISTINCT FROM'
        f' COALESCE(lag("_selected") OVER (PARTITION BY {row} ORDER BY "_t"), FALSE)'
    )
    rows = build_records_row_ordinal_sql(sidecar, fork_path, kind, {})
    probes = _interval_probes_sql(fork_path, kind, state_props, reconcile_at)
    return (
        f'WITH "_rows" AS ({rows}),'
        f' "_probes" AS ({probes}),'
        f' "_carried" AS ({carried}),'
        f' "_selected" AS ({selected}),'
        f' "_flips" AS ({flips})'
        f' SELECT {row}, "_t" AS "selected_from",'
        f' lead("_t") OVER (PARTITION BY {row} ORDER BY "_t") AS "selected_to"'
        ' FROM "_flips" QUALIFY "_selected"'
    )
