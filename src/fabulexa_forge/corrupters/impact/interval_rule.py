"""The interval rule: no holders or waiters interval outlives its holder or
its run.

The subject is one row of a type's `capacity__holders` collection or of
`engine__queue`'s `waiters`, whose member pair names a live record of a
declared type, the holder. The interval ends at `left_sim_time`, or is open
when that is NULL. It breaks the rule when it outlives the holder's
`deactivated_at`, or the end of the lifecycle run that took the hold or
queued the wait. See `docs/architecture/corrupters.md` § The impact
vocabulary.
"""

from __future__ import annotations

from contextlib import ExitStack
from typing import TYPE_CHECKING

import pyarrow as pa

from fabulexa_forge._sql import quote_identifier
from fabulexa_forge.corrupters.impact.oracles_rows import (
    TIMING_COLUMNS,
    cell_touches,
    identity_table,
    member_pairs,
    quoted,
)
from fabulexa_forge.corrupters.impact.touched import (
    HISTORY_TABLE,
    IDENTITY_SCHEMA,
    act_identities,
    act_images,
    edge_table,
    identity_keys,
    naming_rows,
    written_specs,
)
from fabulexa_forge.corrupters.manifest import ROW_REF_KEYS
from fabulexa_forge.reader.conformance import records_by_kind, run_sql
from fabulexa_forge.reader.records_columns import (
    LIFECYCLE_RUN_PREFIX,
    LIFECYCLE_STATE_PREFIX,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from fabulexa_forge.corrupters.impact.drafts import ResolutionScope
    from fabulexa_forge.corrupters.state import WorkingTable
    from fabulexa_forge.reader.sidecar import TableSpec

_HOLDERS_PROPERTY = "capacity__holders"
"""A unit-capacity type's holders collection."""

_WAITERS = ("engine__queue", "waiters")
"""The queue's (record kind, collection) of waiters."""

_HOLDER_CLAIM = "elem__claim"
"""The holder cell naming the transition whose seize took the hold."""

_WAITER_CLAIM = "elem__on_acquired_rule"
"""The waiter cell naming the transition whose seize queued the wait."""

_HISTORY_COLUMNS = frozenset({*ROW_REF_KEYS["history"], "value"})
"""Every `history` cell: a write to any of them rewrites a series row."""

_LIFECYCLE_SCHEMA = pa.schema(
    [
        ("kind", pa.string()),
        ("lifecycle", pa.string()),
        ("terminal", pa.list_(pa.string())),
    ]
)
"""Each lifecycle a kind runs, with its terminal states."""

_RUN_NUMBER = (
    "CASE WHEN regexp_full_match(s.value, '\\s*[+-]?[0-9]+\\s*')"
    f" THEN {run_sql('s.value')} END"
)
"""A run series value as an integer; NULL for one that is not (the cast alone
would round a decimal)."""

_SAME_SERIES = (
    "s.fork_path = c.fork_path AND s.kind = c.kind AND s.record_id = c.member"
)
"""A series row of the claimed interval's holder."""


def _claim_column(spec: "TableSpec") -> str | None:
    """The claim column of a holders or waiters table; None for any other."""
    if spec.category != "membership":
        return None
    if spec.property == _HOLDERS_PROPERTY:
        return _HOLDER_CLAIM
    if (spec.record_kind, spec.property) == _WAITERS:
        return _WAITER_CLAIM
    return None


def _series_touches(scope: "ResolutionScope") -> dict[str, pa.Table]:
    """The holders whose `state__<L>` or `run__<L>` series an act adds,
    removes or rewrites a row of, per lifecycle L, as `IDENTITY_SCHEMA`
    rows."""
    touches: dict[str, list[dict[str, object]]] = {}
    for draft, image in act_images(
        scope, HISTORY_TABLE, added=True, removed=True, columns=_HISTORY_COLUMNS
    ):
        series = str(image["property"])
        for prefix in (LIFECYCLE_STATE_PREFIX, LIFECYCLE_RUN_PREFIX):
            if series.startswith(prefix):
                touches.setdefault(series[len(prefix) :], []).append(
                    {
                        "draft": draft,
                        "kind": image["kind"],
                        "fork_path": image["fork_path"],
                        "record_id": image["record_id"],
                    }
                )
    return {
        lifecycle: pa.Table.from_pylist(rows, schema=IDENTITY_SCHEMA)
        for lifecycle, rows in touches.items()
    }


def _claiming_rows(data: pa.Table, claim: str) -> dict[str, list[int]]:
    """The positions of `data`'s rows per lifecycle their claim names."""
    positions: dict[str, list[int]] = {}
    for position, value in enumerate(data.column(claim).to_pylist()):
        if value is not None:
            positions.setdefault(str(value).split(":", 1)[0], []).append(position)
    return positions


def _interval_reach(
    scope: "ResolutionScope",
    working: "WorkingTable",
    claim: str,
    pair: tuple[str, str],
    records_touched: pa.Table,
    series_touched: "Mapping[str, pa.Table]",
) -> dict[tuple[object, ...], set[int]]:
    """The intervals of one table the acts reach, with the drafts reaching
    each; no statement.

    Args:
        scope: The operation's resolution scope.
        working: A holders or waiters working-set table.
        claim: Its claim column, which an earlier drift may have removed.
        pair: Its member pair's kind and id columns.
        records_touched: The holders whose `deactivated_at` an act writes, or
            whose records row it adds (`act_identities` rows).
        series_touched: `_series_touches`' result.

    Returns:
        Each reached row's RowRef identity -> the drafts reaching it.
    """
    reach: dict[tuple[object, ...], set[int]] = {}
    for draft, identity, _column in cell_touches(
        scope, working.spec.name, {*TIMING_COLUMNS, *pair, claim}
    ):
        reach.setdefault(identity, set()).add(draft)
    keys = identity_keys(working)
    touched = [(working.data, records_touched)]
    if series_touched and claim in working.data.schema.names:
        claiming = _claiming_rows(working.data, claim)
        touched.extend(
            (working.data.take(claiming[lifecycle]), holders)
            for lifecycle, holders in series_touched.items()
            if lifecycle in claiming
        )
    kind_column, id_column = pair
    for rows, holders in touched:
        edges = edge_table(rows, keys, rows.column(kind_column), rows.column(id_column))
        for identity, drafts in naming_rows([edges], keys, holders).items():
            reach.setdefault(identity, set()).update(drafts)
    return reach


def _lifecycle_rows(scope: "ResolutionScope", kinds: "Iterable[str]") -> pa.Table:
    """Each lifecycle the declared types `kinds` run, as `_LIFECYCLE_SCHEMA`
    rows."""
    types, lifecycles = scope.sidecar.types(), scope.sidecar.lifecycles()
    return pa.Table.from_pylist(
        [
            {
                "kind": kind,
                "lifecycle": name,
                "terminal": [s.name for s in lifecycles[name].states if s.terminal],
            }
            for kind in kinds
            for name in types[kind].lifecycles
            if name in lifecycles
        ],
        schema=_LIFECYCLE_SCHEMA,
    )


def _broken_sql(
    keys: "Iterable[str]",
    pair: tuple[str, str],
    lifecycle: str,
    relations: "Mapping[str, str]",
    holders: "Iterable[str]",
) -> str:
    """The statement returning the RowRef identity of each reached interval
    that outlives its holder or its run.

    A run is the holder's latest `run__<L>` row at or before the join, when
    its number is at least 1. It ends at the earlier of the first terminal
    `state__<L>` row at or after that row and the first later `run__<L>` row
    of a greater number. The search starts at the run's own row, so a run
    already over at the join has ended. `history` is cut to the claimed
    members' two series before any join on it.

    Args:
        keys: The table's RowRef identity columns.
        pair: Its member pair's kind and id columns.
        lifecycle: The SQL of the lifecycle a row's claim names.
        relations: The registered names of `intervals`, `touched`, `history`
            and `lifecycles`.
        holders: The registered name of each holder kind's records table.

    Returns:
        The SELECT. Its parameters are each holder kind, then `slice_at`
        twice.
    """
    columns = [quote_identifier(key) for key in keys]
    key_list = ", ".join(columns)
    match = " AND ".join(f"t.{column} = m.{column}" for column in columns)
    records = " UNION ALL ".join(
        f"SELECT fork_path, ?::VARCHAR AS kind, record_id, deactivated_at FROM {name}"
        for name in holders
    )
    kind, member = (quoted(column) for column in pair)
    return f"""
        WITH reached AS MATERIALIZED (
            SELECT {", ".join(f"m.{column}" for column in columns)},
                ROW_NUMBER() OVER () AS i, {kind} AS kind, {member} AS member,
                {lifecycle} AS lifecycle, m.joined_sim_time AS joined,
                m.left_sim_time AS departed
            FROM {relations["intervals"]} AS m
            WHERE EXISTS (SELECT 1 FROM {relations["touched"]} AS t WHERE {match})
        ), held AS MATERIALIZED (
            SELECT r.i, min(h.deactivated_at) AS ended
            FROM reached AS r JOIN ({records}) AS h ON h.fork_path = r.fork_path
                AND h.kind = r.kind AND h.record_id = r.member
            GROUP BY r.i
        ), claimed AS MATERIALIZED (
            SELECT r.i, r.fork_path, r.kind, r.member, r.joined, l.terminal,
                '{LIFECYCLE_STATE_PREFIX}' || l.lifecycle AS state_series,
                '{LIFECYCLE_RUN_PREFIX}' || l.lifecycle AS run_series
            FROM reached AS r JOIN held USING (i)
            JOIN {relations["lifecycles"]} AS l
                ON l.kind = r.kind AND l.lifecycle = r.lifecycle
        ), series AS MATERIALIZED (
            SELECT fork_path, kind, record_id, property, sim_time, value
            FROM {relations["history"]} SEMI JOIN (
                SELECT fork_path, kind, member AS record_id,
                    unnest([state_series, run_series]) AS property
                FROM claimed
            ) USING (fork_path, kind, record_id, property)
            WHERE sim_time <= ?
        ), runs AS (
            SELECT c.i, max({{'began': s.sim_time,
                'number': COALESCE({_RUN_NUMBER}, 0)}}) AS run
            FROM claimed AS c JOIN series AS s ON {_SAME_SERIES}
                AND s.property = c.run_series AND s.sim_time <= c.joined
            GROUP BY c.i
        ), run_ends AS (
            SELECT c.i, min(s.sim_time) AS ended
            FROM claimed AS c JOIN runs USING (i) JOIN series AS s ON {_SAME_SERIES}
            WHERE run.number >= 1 AND (
                (s.property = c.state_series AND s.sim_time >= run.began
                    AND list_contains(c.terminal, s.value))
                OR (s.property = c.run_series AND s.sim_time > run.began
                    AND {_RUN_NUMBER} > run.number))
            GROUP BY c.i
        )
        SELECT DISTINCT {key_list}
        FROM reached JOIN held USING (i) LEFT JOIN run_ends USING (i)
        WHERE CASE WHEN departed IS NULL
            THEN LEAST(held.ended, run_ends.ended) <= ?
            ELSE departed > LEAST(held.ended, run_ends.ended) END"""


def _broken_intervals(
    scope: "ResolutionScope",
    working: "WorkingTable",
    claim: str,
    pair: tuple[str, str],
    reached: "Iterable[tuple[object, ...]]",
) -> set[tuple[object, ...]]:
    """The `reached` rows of one table that outlive their holder or run after
    the operation, in one statement.

    Args:
        scope: The operation's resolution scope.
        working: A holders or waiters working-set table.
        claim: Its claim column; absent, no row has a run.
        pair: Its member pair's kind and id columns.
        reached: RowRef identities of the rows to evaluate.

    Returns:
        The broken rows' RowRef identities.
    """
    state = scope.state
    records = records_by_kind(written_specs(scope))
    named = set(working.data.column(pair[0]).unique().to_pylist())
    kinds = [kind for kind in scope.sidecar.types() if kind in named & records.keys()]
    if not kinds:
        return set()
    lifecycle = (
        f"split_part(CAST({quoted(claim)} AS VARCHAR), ':', 1)"
        if claim in working.data.schema.names
        else "NULL::VARCHAR"
    )
    with ExitStack() as stack:
        relations = {
            name: stack.enter_context(state.register_relation(data))
            for name, data in (
                ("intervals", working.data),
                ("touched", identity_table(working, reached)),
                ("history", state.tables[HISTORY_TABLE].data),
                ("lifecycles", _lifecycle_rows(scope, kinds)),
            )
        }
        holders = [
            stack.enter_context(
                state.register_relation(state.tables[records[kind].name].data)
            )
            for kind in kinds
        ]
        rows = state.connection.execute(
            _broken_sql(identity_keys(working), pair, lifecycle, relations, holders),
            [*kinds, scope.slice_at, scope.slice_at],
        ).fetchall()
    return {tuple(row) for row in rows}


def interval_rule_drafts(scope: "ResolutionScope") -> frozenset[int]:
    """The drafts that leave a holders or waiters interval outliving its
    holder or its run.

    Reads, on the post-operation state: each `capacity__holders` collection's
    and `engine__queue`'s `waiters` rows, their holders' `deactivated_at`,
    and the holders' `state__<L>` and `run__<L>` rows of `history` at or
    before `slice_at`, L from the claim column. A draft takes part when an
    act writes the interval's timing, member or claim cells (in a copy, only
    the cells the operation transformed), writes the holder's
    `deactivated_at` or adds its records row, or adds, removes or rewrites a
    row of those two series.

    Args:
        scope: The operation's resolution scope.

    Returns:
        Indices into scope.drafts. No statement when no act reaches an
        interval; otherwise one per such table, whatever the draft count.
    """
    tables = [
        (spec, claim)
        for spec in written_specs(scope)
        if (claim := _claim_column(spec)) is not None
    ]
    if not tables:
        return frozenset()
    records_touched = act_identities(
        scope, added=True, removed=False, columns={"deactivated_at"}
    )
    series_touched = _series_touches(scope)
    declaring: set[int] = set()
    for spec, claim in tables:
        working = scope.state.tables[spec.name]
        for pair in member_pairs(working.data.schema.names):
            reach = _interval_reach(
                scope, working, claim, pair, records_touched, series_touched
            )
            if reach:
                for identity in _broken_intervals(scope, working, claim, pair, reach):
                    declaring |= reach[identity]
    return frozenset(declaring)
