"""The C26 oracle: no hold or wait outlives its record, the lifecycle run
that took it, or, for a wait, its record's stay in the state its claim names.

The subjects are the rows of each type's `capacity__holders` collection, of
`engine__queue`'s `waiters` and of `engine__waiter`, read as `validate` reads
them (`reader.conformance.hold_table`). Each is evaluated on the
post-operation state for the rows the drafts' acts reach, with `validate`'s
statement (`hold_breaks_sql`); a table lacking a column C26 reads fails as a
table entry. See `docs/architecture/corrupters.md` § The impact vocabulary.
"""

from __future__ import annotations

from contextlib import ExitStack
from typing import TYPE_CHECKING

import pyarrow as pa

from fabulexa_forge._sql import quote_identifier
from fabulexa_forge.corrupters.impact.drafts import ColumnAct
from fabulexa_forge.corrupters.impact.oracles_rows import (
    carries,
    cell_touches,
    identity_table,
)
from fabulexa_forge.corrupters.impact.touched import (
    HISTORY_TABLE,
    IDENTITY_SCHEMA,
    act_identities,
    act_images,
    column_act_drafts,
    draft_acts,
    edge_table,
    identity_keys,
    naming_rows,
    written_specs,
)
from fabulexa_forge.corrupters.manifest import ROW_REF_KEYS
from fabulexa_forge.reader.conformance import (
    PS_WAITER_STATUS,
    hold_breaks_sql,
    hold_lifecycles,
    hold_rows_sql,
    hold_table,
    holder_records_sql,
    records_by_kind,
)
from fabulexa_forge.reader.records_columns import (
    LIFECYCLE_RUN_PREFIX,
    LIFECYCLE_STATE_PREFIX,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fabulexa_forge.corrupters.impact.drafts import CheckCode, ResolutionScope
    from fabulexa_forge.corrupters.state import WorkingTable
    from fabulexa_forge.reader.conformance import HoldTable

_HISTORY_COLUMNS = frozenset({*ROW_REF_KEYS["history"], "value"})
"""Every `history` cell: a write to any of them rewrites a series row."""


def _touches(rows: list[dict[str, object]]) -> pa.Table:
    """`IDENTITY_SCHEMA` rows as a table."""
    return pa.Table.from_pylist(rows, schema=IDENTITY_SCHEMA)


def _series_touches(
    scope: "ResolutionScope",
) -> tuple[dict[str, pa.Table], pa.Table]:
    """The records whose `history` an act adds, removes or rewrites a row
    of, as `IDENTITY_SCHEMA` rows: per lifecycle L, those of a `state__<L>`
    or `run__<L>` series; and those of a `status` series."""
    lifecycles: dict[str, list[dict[str, object]]] = {}
    statuses: list[dict[str, object]] = []
    for draft, image in act_images(
        scope, HISTORY_TABLE, added=True, removed=True, columns=_HISTORY_COLUMNS
    ):
        identity = {
            "draft": draft,
            "kind": image["kind"],
            "fork_path": image["fork_path"],
            "record_id": image["record_id"],
        }
        series = str(image["property"])
        if series == PS_WAITER_STATUS:
            statuses.append(identity)
        for prefix in (LIFECYCLE_STATE_PREFIX, LIFECYCLE_RUN_PREFIX):
            if series.startswith(prefix):
                lifecycles.setdefault(series[len(prefix) :], []).append(identity)
    return (
        {lifecycle: _touches(rows) for lifecycle, rows in lifecycles.items()},
        _touches(statuses),
    )


def _claiming_rows(data: pa.Table, claim: str) -> dict[str, list[int]]:
    """The positions of `data`'s rows per lifecycle their claim names."""
    positions: dict[str, list[int]] = {}
    for position, value in enumerate(data.column(claim).to_pylist()):
        if value is not None:
            positions.setdefault(str(value).split(":", 1)[0], []).append(position)
    return positions


def _hold_reach(
    scope: "ResolutionScope",
    working: "WorkingTable",
    hold: "HoldTable",
    records_touched: pa.Table,
    series_touched: "tuple[Mapping[str, pa.Table], pa.Table]",
) -> dict[tuple[object, ...], set[int]]:
    """The rows of one table the acts reach, with the drafts reaching each;
    no statement.

    Args:
        scope: The operation's resolution scope.
        working: A holders, waiters or `engine__waiter` working-set table
            carrying every column C26 reads.
        hold: Its reading.
        records_touched: The records whose `deactivated_at` an act writes,
            or whose records row it adds (`act_identities` rows).
        series_touched: `_series_touches`' result.

    Returns:
        Each reached row's RowRef identity -> the drafts reaching it.
    """
    reach: dict[tuple[object, ...], set[int]] = {}
    for draft, identity, _column in cell_touches(scope, working.spec.name, hold.read):
        reach.setdefault(identity, set()).add(draft)
    data, keys = working.data, identity_keys(working)
    lifecycles, statuses = series_touched
    claiming = _claiming_rows(data, hold.claim)
    named = [(data, records_touched)] + [
        (data.take(claiming[lifecycle]), records)
        for lifecycle, records in lifecycles.items()
        if lifecycle in claiming
    ]
    edges = [
        (edge_table(rows, keys, rows.column(hold.kind), rows.column(hold.subject)), ids)
        for rows, ids in named
    ]
    if hold.left is None:
        own_kind = pa.array([working.spec.record_kind] * data.num_rows, pa.string())
        edges.append(
            (edge_table(data, keys, own_kind, data.column("record_id")), statuses)
        )
    for edge, ids in edges:
        for identity, drafts in naming_rows([edge], keys, ids).items():
            reach.setdefault(identity, set()).update(drafts)
    return reach


def _broken_holds(
    scope: "ResolutionScope",
    working: "WorkingTable",
    hold: "HoldTable",
    reached: "Mapping[tuple[object, ...], set[int]] | None",
) -> set[tuple[object, ...]]:
    """The rows of one table that break C26 after the operation, in one
    statement.

    Args:
        scope: The operation's resolution scope.
        working: A working-set table `hold` reads.
        hold: Its reading.
        reached: RowRef identities of the rows to evaluate; None for every
            row.

    Returns:
        The broken rows' RowRef identities.
    """
    state = scope.state
    records = records_by_kind(written_specs(scope))
    named = {
        str(kind)
        for kind in working.data.column(hold.kind).unique().to_pylist()
        if kind is not None
    }
    kinds = sorted(named & records.keys())
    if not kinds:
        return set()
    keys = [quote_identifier(key) for key in identity_keys(working)]
    with ExitStack() as stack:
        intervals, history = (
            stack.enter_context(state.register_relation(data))
            for data in (working.data, state.tables[HISTORY_TABLE].data)
        )
        holders = holder_records_sql(
            [
                (
                    kind,
                    stack.enter_context(
                        state.register_relation(state.tables[records[kind].name].data)
                    ),
                )
                for kind in kinds
            ]
        )
        relation = intervals
        if reached is not None:
            touched = stack.enter_context(
                state.register_relation(identity_table(working, reached))
            )
            match = " AND ".join(f"r.{key} = m.{key}" for key in keys)
            relation = (
                f"(SELECT * FROM {intervals} AS m WHERE EXISTS "
                f"(SELECT 1 FROM {touched} AS r WHERE {match}))"
            )
        rows = hold_rows_sql(relation, hold, str(working.spec.record_kind), history)
        found = state.connection.execute(
            f"SELECT DISTINCT {', '.join(keys)} "
            f"FROM ({hold_breaks_sql(rows, holders, history)})",
            [hold_lifecycles(scope.sidecar.types(), scope.sidecar.lifecycles(), kinds)],
        ).fetchall()
    return {tuple(row) for row in found}


def _retyping_drafts(
    scope: "ResolutionScope", table: str, hold: "HoldTable"
) -> set[int]:
    """The drafts retyping a column C26 reads on `table`: they reach every
    row, whose cells are read through a cast."""
    return {
        draft
        for draft, act in draft_acts(scope, ColumnAct)
        if act.table == table
        and act.change == "retype"
        and act.column_after in hold.read
    }


def c26_declaring_drafts(scope: "ResolutionScope") -> frozenset[int]:
    """The drafts declaring C26 (`_check_c26`).

    Reads, on the post-operation state: each holders, waiters and
    `engine__waiter` row, the `deactivated_at` of the record it names, that
    record's `state__<L>` and `run__<L>` series (L from the claim), and an
    `engine__waiter` row's `status` series. A draft takes part when an act
    writes a cell C26 reads of a row that breaks it (in a copy, only the
    cells the operation transformed), retypes such a column, writes the
    record's `deactivated_at` or adds its records row, or adds, removes or
    rewrites a row of those series. A table with rows lacking a column C26
    reads fails as an entry: every column act on such a column takes part.

    Args:
        scope: The operation's resolution scope.

    Returns:
        Indices into scope.drafts. No statement when no act reaches a hold
        or a wait; otherwise one per such table, whatever the draft count.
    """
    tables = [
        (spec, hold)
        for spec in written_specs(scope)
        if (hold := hold_table(spec)) is not None
    ]
    if not tables:
        return frozenset()
    records_touched = act_identities(
        scope, added=True, removed=False, columns={"deactivated_at"}
    )
    series_touched = _series_touches(scope)
    declaring: set[int] = set()
    for spec, hold in tables:
        working = scope.state.tables[spec.name]
        if not carries(working, hold.read):
            if working.data.num_rows > 0:
                declaring |= column_act_drafts(scope, spec.name, hold.read)
            continue
        retyping = _retyping_drafts(scope, spec.name, hold)
        reach = _hold_reach(scope, working, hold, records_touched, series_touched)
        if not retyping and not reach:
            continue
        broken = _broken_holds(scope, working, hold, None if retyping else reach)
        if broken:
            declaring |= retyping
        for identity in broken:
            declaring |= reach.get(identity, set())
    return frozenset(declaring)


class C26Oracle:
    """C26: holder intervals, per hold or wait."""

    code: "CheckCode" = "C26"

    def declaring_drafts(self, scope: "ResolutionScope") -> frozenset[int]:
        """See `c26_declaring_drafts`."""
        return c26_declaring_drafts(scope)
