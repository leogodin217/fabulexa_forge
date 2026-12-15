"""The journey derivation: a record's (state, run) intervals over its lifecycles.

One row per interval during which a record of one kind holds one (state, run)
pair of one lifecycle with run >= 1 (dimensional.md). Per lifecycle L the
versioned-intervals derivation runs over the two tracked properties
`state__<L>` and `run__<L>`, so a run change opens an interval even when the
state value repeats; the run-0 span (never started) is narrowed away; each arm
is labelled with L. The relation is the arms' concatenation, kept as one
SELECT per lifecycle so a consumer runs them one at a time: one query over
every arm holds every lifecycle's interval operators at once. Ties and the
tape's-end closing rule are the versioned-intervals derivation's (derivations.md).

Layer-direction invariant: imports only the reader, `fabulexa_forge._sql`,
sibling derivations residents, and stdlib. Never imports exporters.* or config.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge._sql import sql_literal
from fabulexa_forge.derivations.properties import read_history_value
from fabulexa_forge.derivations.versioned_intervals import (
    build_versioned_intervals_sql,
)
from fabulexa_forge.reader.records_columns import (
    PROP_PREFIX,
    lifecycle_run_property,
    lifecycle_state_property,
)

#: The journey relation's columns, in order.
JOURNEY_COLUMNS: tuple[str, ...] = (
    "fork_path",
    "record_id",
    "lifecycle",
    "state",
    "run",
    "sim_time",
    "lead_sim_time",
)


def _journey_arm_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    lifecycle: str,
    *,
    reconcile_at: int | None,
) -> str:
    """One lifecycle's arm of the journey relation.

    The versioned intervals over `state__<L>` and `run__<L>`, the run read
    as BIGINT (read_history_value) and narrowed to run >= 1, labelled with the
    lifecycle's name. An interval whose run cannot be read is no row.

    Args:
        sidecar: The emit's sidecar.
        fork_path: The sole branch.
        kind: A declared type running `lifecycle`.
        lifecycle: The lifecycle the arm reads.
        reconcile_at: As build_versioned_intervals_sql takes it.

    Returns:
        A SELECT of JOURNEY_COLUMNS. No ORDER BY.
    """
    state_column = f'"{PROP_PREFIX}{lifecycle_state_property(lifecycle)}"'
    run = read_history_value(
        f'"{PROP_PREFIX}{lifecycle_run_property(lifecycle)}"', "BIGINT"
    ).expr
    intervals_sql = build_versioned_intervals_sql(
        sidecar=sidecar,
        fork_path=fork_path,
        kind=kind,
        tracked_properties=frozenset(
            {lifecycle_state_property(lifecycle), lifecycle_run_property(lifecycle)}
        ),
        records_filter={},
        reconcile_at=reconcile_at,
    )
    return (
        f'SELECT {sql_literal(fork_path)} AS "fork_path", "record_id",'
        f' {sql_literal(lifecycle)} AS "lifecycle",'
        f' {state_column} AS "state", {run} AS "run",'
        ' "version_start" AS "sim_time", "version_end" AS "lead_sim_time"'
        f' FROM ({intervals_sql}) AS "_intervals" WHERE {run} >= 1'
    )


def build_journey_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    lifecycles: tuple[str, ...],
    *,
    reconcile_at: int | None,
) -> tuple[str, ...]:
    """The journey relation: one row per (record, lifecycle, constant
    (state, run)) interval with run >= 1 (dimensional.md), as one SELECT
    per lifecycle.

    Per lifecycle, build_versioned_intervals_sql over `state__<L>` and
    `run__<L>` (run read as BIGINT), narrowed to run >= 1 and labelled with
    the lifecycle's name, an interval whose run cannot be read left out; the relation is
    the arms' concatenation. A run change opens a row even when the state value repeats;
    a lifecycle a record never started yields no row; the tie rule and the tape's-end
    closing rule are the versioned-intervals derivation's (derivations.md).

    Args:
        sidecar: The emit's sidecar.
        fork_path: The sole branch.
        kind: A declared type.
        lifecycles: Lifecycles of `kind`, in registry order.
        reconcile_at: As build_versioned_intervals_sql takes it.

    Returns:
        One SELECT of (fork_path, record_id, lifecycle, state, run, sim_time,
        lead_sim_time) per lifecycle, in `lifecycles` order. No ORDER BY.
    """
    return tuple(
        _journey_arm_sql(sidecar, fork_path, kind, lifecycle, reconcile_at=reconcile_at)
        for lifecycle in lifecycles
    )
