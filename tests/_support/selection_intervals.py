"""The selection-intervals oracle: per records row, the maximal spans during
which a `state` selector selects it (state-selection.md).

The selection-aware fold classifies its events per sub-event, never from
intervals, so the spans are a test oracle only: the fold tests check the
fold's moves and the as-of selection against them. `selection_spans` reads
the spans of the Evidence world's `patient`; `spanned_at` reads the records a
set of spans holds at one instant.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.evidence_world import FORK, KIND
from fabulexa_forge._sql import sql_literal
from fabulexa_forge.derivations.properties import build_tracked_carry_sql
from fabulexa_forge.derivations.row_state_events import (
    build_records_row_ordinal_sql,
)
from fabulexa_forge.derivations.state_selection import (
    selected_state_properties,
    state_selected_condition_sql,
)
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.records_columns import (
    STATE_SQL_TYPE,
    lifecycle_state_column,
    lifecycle_state_property,
)

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from fabulexa_forge.config.models import PredicateValue
    from fabulexa_forge.reader.sidecar import Sidecar

#: The per-record state relation's alias the selector's conditions qualify.
_STATES_ALIAS = '"_sel"'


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
    prop_list = ", ".join(sql_literal(prop) for prop in sorted(state_props))
    no_rank = "CAST(NULL AS BIGINT)"
    history_bound = "" if reconcile_at is None else f' AND "sim_time" <= {reconcile_at}'
    instants = (
        'SELECT DISTINCT "record_id", "sim_time" FROM "history"'
        f' WHERE "fork_path" = {sql_literal(fork_path)}'
        f' AND "kind" = {sql_literal(kind)}'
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
    sidecar: Sidecar,
    fork_path: str,
    kind: str,
    selection: Mapping[str, PredicateValue],
    *,
    reconcile_at: int | None,
) -> str:
    """Per records row of `kind`, the maximal spans during which it is selected
    (state-selection.md).

    A record is selected at t when every entry admits its tie-order as-of state
    at t (NULL = never started), compiled through render_predicate_condition
    over that state as VARCHAR, so not_in is the exact complement and a state
    a defect put outside L's states is held by a not_in and by no positive
    value (Claim 30). With `reconcile_at` set, the records cells override
    `history` at that instant (the tape's-end reconciliation, state-selection.md) and no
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


def selection_spans(
    emit_dir: Path, selection: Mapping[str, PredicateValue], reconcile_at: int | None
) -> list[tuple[str, int, int | None]]:
    """Each (record_id, selected_from, selected_to) span of `patient`, sorted."""
    with open_emit(emit_dir) as emit:
        sql = build_state_selection_intervals_sql(
            emit.sidecar, FORK, KIND, selection, reconcile_at=reconcile_at
        )
        return sorted(
            (
                str(row[0]),
                int(str(row[2])),
                None if row[3] is None else int(str(row[3])),
            )
            for row in emit.query(sql, ())
        )


def spanned_at(spans: list[tuple[str, int, int | None]], at: int) -> list[str]:
    """The record ids with a span holding instant `at`, sorted."""
    return sorted(
        record_id
        for record_id, start, end in spans
        if start <= at and (end is None or at < end)
    )
