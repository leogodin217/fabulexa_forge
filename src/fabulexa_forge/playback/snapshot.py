"""Point-in-time playback answers: PlaybackSnapshot, PlaybackPosition.

`PlaybackSnapshot` composes the state-at fold (record populations) and the
membership-state-at fold (membership populations) at horizon `at_sim_time +
1`, projected and restricted to the head's selection at its own outermost
SELECT (the instance axis: a semi-join on record_id, the ids bound as one
parameter), and appends `_ts` wallclock siblings when the head's anchor
resolves. `PlaybackPosition` composes a snapshot with the tail of the event
stream — the consistency algebra's two halves.

Layer-direction invariant: imports the reader, the derivations state-at
folds, `fabulexa_forge.anchor`, `fabulexa_forge.playback.*`, and stdlib.
Never imports exporters.* or config.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Iterator, cast

from fabulexa_forge.derivations.membership_events import (
    JOIN_INDEX_COLUMN,
    resolve_membership_columns,
)
from fabulexa_forge.derivations.membership_state_at import (
    MEMBERSHIP_STATE_AT_COLUMNS,
    build_membership_state_at_sql,
)
from fabulexa_forge.derivations.row_state_events import (
    RECORD_IDENTITY_COLUMNS,
    build_record_id_repeat_sql,
    resolve_stream_columns,
)
from fabulexa_forge.derivations.state_at import STATE_AT_COLUMNS, build_state_at_sql
from fabulexa_forge.playback.errors import PlaybackError
from fabulexa_forge.playback.events import (
    PlaybackEvent,
    iter_playback_events,
    scope_restriction,
    varchar_nulls_first_order,
)
from fabulexa_forge.playback.refusal import refuses, refusing_iter

if TYPE_CHECKING:
    import pyarrow

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.playback.selection import (
        ResolvedMembershipSelection,
        ResolvedRecordSelection,
        ResolvedSelection,
    )
    from fabulexa_forge.reader.emit import Emit

#: The raw-ns lifecycle columns on a record snapshot table that gain a
#: '_ts' sibling when the head's anchor resolves, in that sibling order.
_RECORD_TS_COLUMNS: tuple[str, ...] = (STATE_AT_COLUMNS[1], STATE_AT_COLUMNS[3])

#: The raw-ns lifecycle column on a membership snapshot table that gains a
#: '_ts' sibling when the head's anchor resolves.
_MEMBERSHIP_TS_COLUMNS: tuple[str, ...] = (MEMBERSHIP_STATE_AT_COLUMNS[1],)


def _find_resolved_record(
    resolved: "ResolvedSelection", kind: str
) -> "ResolvedRecordSelection":
    """Locate kind's ResolvedRecordSelection, or raise PlaybackError."""
    for record_sel in resolved.records:
        if record_sel.kind == kind:
            return record_sel
    raise PlaybackError(f"kind {kind!r} is not in the head's selection")


def _find_resolved_membership(
    resolved: "ResolvedSelection", owner_kind: str, property_name: str
) -> "ResolvedMembershipSelection":
    """Locate the (owner_kind, property_name) ResolvedMembershipSelection, or
    raise PlaybackError."""
    for membership_sel in resolved.memberships:
        if (
            membership_sel.owner_kind == owner_kind
            and membership_sel.property_name == property_name
        ):
            return membership_sel
    raise PlaybackError(
        f"membership {owner_kind!r}.{property_name!r} is not in the head's selection"
    )


def _append_ts_siblings(
    table: "pyarrow.Table",
    anchor: "EffectiveAnchor | None",
    raw_columns: tuple[str, ...],
) -> "pyarrow.Table":
    """Append a '<name>_ts' sibling per raw-ns lifecycle column, in order.

    A no-op when the head carries no anchor — no sibling columns exist.

    Args:
        table: The table carrying each raw-ns column in raw_columns.
        anchor: The resolved effective anchor, or None.
        raw_columns: The raw-ns lifecycle column names, in sibling order.

    Returns:
        table with one '<name>_ts' column appended per raw_columns entry,
        unchanged when anchor is None.
    """
    if anchor is None:
        return table

    import pyarrow as pa

    from fabulexa_forge.anchor import render_ts

    for name in raw_columns:
        raw_values = table.column(name).to_pylist()
        ts_values = [
            None if value is None else render_ts(value, anchor) for value in raw_values
        ]
        table = table.append_column(f"{name}_ts", pa.array(ts_values, type=pa.string()))
    return table


def _published_record_identity(
    resolved_record: "ResolvedRecordSelection",
) -> tuple[str, ...]:
    """The RECORD_IDENTITY_COLUMNS members the resolved selection publishes, in
    contract order: the identity record_state's state-at fold carries.

    Args:
        resolved_record: The resolved RecordAtomSelection for this kind.

    Returns:
        The published identity columns, in contract order.
    """
    return tuple(
        name for name in RECORD_IDENTITY_COLUMNS if name in resolved_record.identity
    )


def _record_state_columns(
    emit: "Emit", resolved_record: "ResolvedRecordSelection"
) -> tuple[str, ...]:
    """The record state table's columns, in contract order, named at its
    outermost SELECT.

    record_id, presentation_id (when published), created_sim_time, active,
    deactivated_at, the published RECORD_IDENTITY_COLUMNS members, then the
    selected prop__<p> in sidecar order, each any-kind one followed by its
    ref_kind__<p> (the after-image order resolve_stream_columns states).

    Args:
        emit: The open emit.
        resolved_record: The resolved RecordAtomSelection for this kind.

    Returns:
        The column names, in contract order.
    """
    after_image = resolve_stream_columns(
        emit.sidecar,
        resolved_record.kind,
        frozenset(resolved_record.properties),
        _published_record_identity(resolved_record),
    )
    return (
        "record_id",
        *(
            ("presentation_id",)
            if "presentation_id" in resolved_record.identity
            else ()
        ),
        *STATE_AT_COLUMNS[1:],
        *(name for name in after_image[1:] if name != "presentation_id"),
    )


def _record_state_order(
    emit: "Emit",
    fork_path: str,
    kind: str,
    columns: tuple[str, ...],
) -> tuple[str, ...]:
    """The record state table's order, stated at its outermost SELECT.

    (created_sim_time, record_id); when the kind's one-row repeat check is
    positive, then every other column the table publishes, in table order, as
    VARCHAR NULLS FIRST, the _ts siblings excluded (playback.md § Snapshot).

    Args:
        emit: The open emit.
        fork_path: The sole branch's fork_path.
        kind: The record kind.
        columns: The table's columns, in table order (_record_state_columns).

    Returns:
        The ORDER BY terms.
    """
    order = ('"created_sim_time"', '"record_id"')
    repeats = emit.query(build_record_id_repeat_sql(fork_path, kind), ())
    if cast(int, repeats[0][0]) == 0:
        return order
    return order + varchar_nulls_first_order(
        [name for name in columns if name not in ("created_sim_time", "record_id")]
    )


def _query_state_table(
    emit: "Emit",
    state_at: str,
    columns: tuple[str, ...],
    instance_ids: frozenset[str] | None,
    order: tuple[str, ...],
) -> "pyarrow.Table":
    """Materialize one unordered state-at fold, its columns named, its instance
    axis applied and its order stated at the outermost SELECT.

    Args:
        emit: The open emit.
        state_at: The unordered state-at fold.
        columns: The column names to select, in table order.
        instance_ids: The (owner) record ids in scope, or None for every one
            (a semi-join on record_id, the ids bound as one parameter).
        order: The ORDER BY terms.

    Returns:
        The materialized table; a column of a type Arrow cannot carry holds
        its DuckDB text, its field naming the type (`CarriedTable.data`).
    """
    where, parameters = scope_restriction(instance_ids, None, None)
    names = ", ".join(f'"{name}"' for name in columns)
    return emit.query_typed(
        f'SELECT {names} FROM ({state_at}) AS "_state"{where} '
        f"ORDER BY {', '.join(order)}",
        parameters,
    ).data


def _build_record_state_table(
    emit: "Emit",
    fork_path: str,
    resolved_record: "ResolvedRecordSelection",
    anchor: "EffectiveAnchor | None",
    at_sim_time: int,
) -> "pyarrow.Table":
    """Materialize one kind's record-state snapshot table at horizon T + 1.

    Args:
        emit: The open emit.
        fork_path: The sole branch's fork_path.
        resolved_record: The resolved RecordAtomSelection for this kind.
        anchor: The resolved effective anchor, or None for raw-ns siblings.
        at_sim_time: The inclusive snapshot position T.

    Returns:
        The state-at fold's relation, its columns named in contract order at
        the outermost SELECT (_record_state_columns), restricted to the
        selection's record_ids when given, in _record_state_order, plus _ts
        siblings when anchor resolves.
    """
    sidecar = emit.sidecar
    kind = resolved_record.kind
    horizon_ns = at_sim_time + 1

    state_at = build_state_at_sql(
        sidecar,
        fork_path,
        kind,
        frozenset(resolved_record.properties),
        horizon_ns,
        ordered=False,
        record_identity=_published_record_identity(resolved_record),
    )
    columns = _record_state_columns(emit, resolved_record)
    order = _record_state_order(emit, fork_path, kind, columns)
    table = _query_state_table(
        emit, state_at, columns, resolved_record.record_ids, order
    )
    return _append_ts_siblings(table, anchor, _RECORD_TS_COLUMNS)


def _build_membership_state_table(
    emit: "Emit",
    fork_path: str,
    resolved_membership: "ResolvedMembershipSelection",
    anchor: "EffectiveAnchor | None",
    at_sim_time: int,
) -> "pyarrow.Table":
    """Materialize one membership table's containment snapshot at horizon T + 1.

    Args:
        emit: The open emit.
        fork_path: The sole branch's fork_path.
        resolved_membership: The resolved MembershipAtomSelection.
        anchor: The resolved effective anchor, or None for raw-ns siblings.
        at_sim_time: The inclusive snapshot position T.

    Returns:
        The membership-state-at fold's record_id, joined_sim_time, join_index
        and selected field columns, named at the outermost SELECT, restricted
        there to the selection's owner_record_ids when given and ordered by
        (joined_sim_time, record_id, join_index, <field tail as VARCHAR NULLS
        FIRST>) — the fold's own order — plus joined_sim_time_ts when anchor
        resolves.
    """
    sidecar = emit.sidecar
    owner_kind = resolved_membership.owner_kind
    property_name = resolved_membership.property_name
    fields = resolved_membership.fields
    horizon_ns = at_sim_time + 1

    state_at = build_membership_state_at_sql(
        sidecar,
        fork_path,
        owner_kind,
        property_name,
        fields,
        horizon_ns,
        ordered=False,
    )
    field_columns = resolve_membership_columns(
        sidecar, owner_kind, property_name, fields
    )[1:]
    order = (
        '"joined_sim_time"',
        '"record_id"',
        f'"{JOIN_INDEX_COLUMN}"',
        *varchar_nulls_first_order(field_columns),
    )
    table = _query_state_table(
        emit,
        state_at,
        (*MEMBERSHIP_STATE_AT_COLUMNS, *field_columns),
        resolved_membership.owner_record_ids,
        order,
    )
    return _append_ts_siblings(table, anchor, _MEMBERSHIP_TS_COLUMNS)


class PlaybackSnapshot:
    """Lazy point-in-time state at one inclusive position.

    at_sim_time: the inclusive position T this snapshot reflects.
    """

    at_sim_time: int

    def __init__(
        self,
        emit: "Emit",
        resolved: "ResolvedSelection",
        anchor: "EffectiveAnchor | None",
        fork_path: str,
        at_sim_time: int,
    ) -> None:
        self.at_sim_time = at_sim_time
        self._emit = emit
        self._resolved = resolved
        self._anchor = anchor
        self._fork_path = fork_path
        self._record_tables: dict[str, "pyarrow.Table"] = {}
        self._membership_tables: dict[tuple[str, str], "pyarrow.Table"] = {}

    @refuses
    def record_state(self, kind: str) -> "pyarrow.Table":
        """The kind's state table at T.

        Columns, in contract order: record_id, presentation_id (when
        published), created_sim_time, active, deactivated_at, the published
        record_index / origin / origin_number, the selected prop__<p> in
        sidecar declaration order (each any-kind one followed by
        ref_kind__<p>), then — when the head's anchor resolves — a
        <name>_ts sibling per raw-ns lifecycle column. Rows restricted to
        the selection's record_ids when given; ordered (created_sim_time,
        record_id), then — when the kind repeats a record_id — every other
        published column in table order (the _ts siblings excluded) as
        VARCHAR NULLS FIRST. Typed at zero rows.

        Args:
            kind: A kind named by the head's selection.

        Returns:
            The materialized table; identical on repeated calls.

        Raises:
            PlaybackError: kind is not in the head's selection.
            PlaybackRefused: Forge cannot answer the ask.
        """
        if kind not in self._record_tables:
            resolved_record = _find_resolved_record(self._resolved, kind)
            self._record_tables[kind] = _build_record_state_table(
                self._emit,
                self._fork_path,
                resolved_record,
                self._anchor,
                self.at_sim_time,
            )
        return self._record_tables[kind]

    @refuses
    def membership_state(
        self,
        owner_kind: str,
        property_name: str,
    ) -> "pyarrow.Table":
        """The membership table's containment rows at T.

        Columns, in contract order: record_id — the owner;
        joined_sim_time; join_index (BIGINT; with record_id, the row's key);
        each selected field's column shape — scalar elem__<f> or the
        reference member__<f>__kind / member__<f>__id pair — in
        element-schema order; and — when the anchor resolves —
        joined_sim_time_ts. Rows restricted to the selection's
        owner_record_ids when given; ordered (joined_sim_time, record_id,
        join_index, <field tail>): one owner's members in the engine's join
        order. left_sim_time is never present. Typed at zero rows.

        Args:
            owner_kind: The owner kind of a selected membership table.
            property_name: Its collection property.

        Returns:
            The materialized table; identical on repeated calls.

        Raises:
            PlaybackError: (owner_kind, property_name) is not in the head's
                selection.
            PlaybackRefused: Forge cannot answer the ask.
        """
        key = (owner_kind, property_name)
        if key not in self._membership_tables:
            resolved_membership = _find_resolved_membership(
                self._resolved, owner_kind, property_name
            )
            self._membership_tables[key] = _build_membership_state_table(
                self._emit,
                self._fork_path,
                resolved_membership,
                self._anchor,
                self.at_sim_time,
            )
        return self._membership_tables[key]


class PlaybackPosition:
    """A seek result: state as of T plus the stream strictly after T.

    at_sim_time: the inclusive position T.
    """

    at_sim_time: int

    def __init__(
        self,
        emit: "Emit",
        resolved: "ResolvedSelection",
        anchor: "EffectiveAnchor | None",
        fork_path: str,
        at_sim_time: int,
    ) -> None:
        self.at_sim_time = at_sim_time
        self._emit = emit
        self._resolved = resolved
        self._anchor = anchor
        self._fork_path = fork_path
        self._snapshot = PlaybackSnapshot(
            emit, resolved, anchor, fork_path, at_sim_time
        )

    def snapshot(self) -> PlaybackSnapshot:
        """The state as of T; equal to Playback.snapshot(at_sim_time).

        Returns:
            The lazy snapshot.
        """
        return self._snapshot

    def events(self) -> Iterator[PlaybackEvent]:
        """The stream strictly after T; equal to
        Playback.events(at_sim_time + 1, None).

        Returns:
            A lazy iterator with entry-point-invariant seq.

        Raises:
            PlaybackRefused: From a pull forge cannot answer.
        """
        return refusing_iter(
            iter_playback_events(
                self._emit,
                self._resolved,
                self._anchor,
                self._fork_path,
                self.at_sim_time + 1,
                None,
            )
        )
