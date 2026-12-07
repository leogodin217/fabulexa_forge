"""The playback event stream: canonical total order, seq, atom identity.

`PlaybackEvent` plus the pull-only bounded read behind `events(S, E)` (design
doc § Tier-1 bounded reading): one SELECT per selected atom over its unordered
fold, restricted in SQL to the selection's instances and to the bounds, with
the atom's canonical order stated at its outermost SELECT, read in batches on
a cursor of its own and k-way merged lazily into the seam's canonical total
order. `seq` continues the whole-tape numbering from a per-atom SQL count of
the in-scope events before the lower bound, so no row outside the bounds
reaches Python. `ts` renders through the shared anchor renderer.

Layer-direction invariant: imports the reader, the derivations event folds,
`fabulexa_forge.anchor`, `fabulexa_forge.playback.*`, and stdlib. Never
imports exporters.* or config.
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass
from functools import partial
from operator import itemgetter
from typing import TYPE_CHECKING, Callable, Final, Generator, Iterator, Literal, cast

from fabulexa_forge.anchor import render_ts
from fabulexa_forge.derivations.membership_events import (
    build_membership_events_sql,
)
from fabulexa_forge.derivations.membership_events import (
    fold_row_column_names as membership_fold_row_column_names,
)
from fabulexa_forge.derivations.row_state_events import (
    build_row_state_events_sql,
)
from fabulexa_forge.derivations.row_state_events import (
    fold_row_column_names as record_fold_row_column_names,
)
from fabulexa_forge.playback.types import MembershipAtom, RecordAtom

if TYPE_CHECKING:
    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.playback.selection import (
        ResolvedMembershipSelection,
        ResolvedRecordSelection,
        ResolvedSelection,
    )
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import Sidecar

_BATCH_ROWS: Final[int] = 8192
"""Rows per batch of a tier-1 atom query: the stream engine's figure. Not a knob; no
output depends on it (the goldens are met at 1, 2 and this value)."""

# Indices into a fold output row (record and membership folds share this
# fixed four-column prefix): record_id, event_sim_time, event_class, op.
_IDX_RECORD_ID = 0
_IDX_EVENT_SIM_TIME = 1
_IDX_EVENT_CLASS = 2
_IDX_OP = 3

# Family rank: record events precede membership events on a class tie.
_FAMILY_RECORD = 0
_FAMILY_MEMBERSHIP = 1

#: An atom's own canonical-order prefix, shared by both families.
_ATOM_ORDER_PREFIX: Final[tuple[str, ...]] = (
    '"event_sim_time"',
    '"event_class"',
    '"record_id"',
)

#: The canonical merge key: (event_sim_time, event_class, family, identity,
#: record_id). identity is a same-arity tuple within a family — (kind,) for
#: record events, (owner_kind, property_name) for membership events — so
#: family already discriminates before identity is ever compared, and no
#: string-flattening of the membership identity risks colliding with a kind.
_EventKey = tuple[int, int, int, "tuple[str, ...]", str]

#: One merged-stream row, pre-built up to (not including) its final seq.
_EventRow = tuple[
    _EventKey,
    Literal["c", "u", "d", "join", "leave"],
    "RecordAtom | MembershipAtom",
    str,
    str | None,
    int,
    str | int,
    "dict[str, str | None] | None",
]


@dataclass(frozen=True)
class PlaybackEvent:
    """One ordered change event on the seam's canonical event-time line.

    seq: 1-based position in the canonical total order over the whole in-scope
        stream — a pure function of (tape, selection), entry-point-invariant.
    op: 'c'/'u'/'d' for record events; 'join'/'leave' for membership events.
    atom: the population the event belongs to.
    record_id: the changed record's natural id, or the membership owner's id;
        the event key.
    presentation_id: the record's surrogate when the kind carries one; always
        None for membership events. Never the key.
    event_sim_time: the raw event-time key (ns).
    ts: offset-bearing ISO-8601 str when the head's anchor resolves, else the
        raw event_sim_time int.
    after: the full after-image / payload keyed by the canonical column names,
        every value codec VARCHAR (str) or None; None on a 'd' event.
    """

    seq: int
    op: Literal["c", "u", "d", "join", "leave"]
    atom: "RecordAtom | MembershipAtom"
    record_id: str
    presentation_id: str | None
    event_sim_time: int
    ts: str | int
    after: dict[str, str | None] | None


def _build_record_after_image(
    row: "tuple[object, ...]",
    col_names: list[str],
    op: str,
    identity: tuple[str, ...],
    selected_properties: tuple[str, ...],
) -> dict[str, str | None] | None:
    """Build one record event's after-image, projected to identity + properties.

    None on a 'd' event. Otherwise record_id, then presentation_id when it is
    a published identity surface (resolve_selection guarantees it is minted
    whenever published), then one prop__<p> per selected property, in
    col_names order (the kind's sidecar declaration order, since
    selected_properties is always a subset of the full set the fold row was
    built from).

    Args:
        row: The fold output row.
        col_names: Column names parallel to the row tuple
            (record_fold_row_column_names' order, over the full property set).
        op: The event op ('c', 'u', or 'd').
        identity: The resolved selection's published identity surfaces.
        selected_properties: The resolved selection's effective property set.

    Returns:
        The projected after-image dict, or None on 'd'.
    """
    if op == "d":
        return None

    publish_presentation_id = "presentation_id" in identity
    selected = frozenset(selected_properties)
    after: dict[str, str | None] = {"record_id": str(row[_IDX_RECORD_ID])}
    for idx in range(4, len(col_names)):
        name = col_names[idx]
        if name == "presentation_id":
            if not publish_presentation_id:
                continue
            value = row[idx]
            after[name] = None if value is None else str(value)
            continue
        prop = name[len("prop__") :]
        if prop not in selected:
            continue
        value = row[idx]
        after[name] = None if value is None else str(value)
    return after


def _membership_field_name(column_name: str) -> str:
    """Recover the bare element-schema field name from a payload column.

    Args:
        column_name: 'elem__<f>', 'member__<f>__kind', or 'member__<f>__id'.

    Returns:
        The bare field name 'f'.
    """
    if column_name.startswith("member__") and column_name.endswith("__kind"):
        return column_name[len("member__") : -len("__kind")]
    if column_name.startswith("member__") and column_name.endswith("__id"):
        return column_name[len("member__") : -len("__id")]
    return column_name[len("elem__") :]


def _build_membership_after_image(
    row: "tuple[object, ...]",
    col_names: list[str],
    selected_fields: tuple[str, ...],
) -> dict[str, str | None]:
    """Build one membership event's after-image, projected to selected fields.

    Always non-None (both join and leave carry the full payload).

    Args:
        row: The fold output row.
        col_names: Column names parallel to the row tuple
            (membership_fold_row_column_names' order, over the full field set).
        selected_fields: The resolved selection's effective field set.

    Returns:
        The projected after-image dict.
    """
    selected = frozenset(selected_fields)
    after: dict[str, str | None] = {"record_id": str(row[_IDX_RECORD_ID])}
    for idx in range(4, len(col_names)):
        name = col_names[idx]
        if _membership_field_name(name) not in selected:
            continue
        value = row[idx]
        after[name] = None if value is None else str(value)
    return after


@dataclass(frozen=True)
class _AtomRead:
    """One selected atom's bounded read, built from the sidecar alone.

    count_fold: the fold the seq count reads (unordered).
    fold: the fold the answer reads (unordered).
    order_by: the atom's canonical order, stated at the outermost SELECT.
    instance_ids: the selection's (owner) record ids, or None for every one.
    to_event_row: builds one canonically-keyed event row from a fold row.
    """

    count_fold: str
    fold: str
    order_by: tuple[str, ...]
    instance_ids: frozenset[str] | None
    to_event_row: Callable[[tuple[object, ...]], _EventRow]


def _build_record_event_row(
    row: "tuple[object, ...]",
    col_names: list[str],
    presentation_idx: int | None,
    resolved_record: "ResolvedRecordSelection",
    anchor: "EffectiveAnchor | None",
) -> _EventRow:
    """Key one record fold row canonically and build its event payload.

    Args:
        row: The fold output row (over the kind's full property set).
        col_names: Column names parallel to the row tuple.
        presentation_idx: presentation_id's index in the row when the kind
            mints one, else None.
        resolved_record: The atom's resolved RecordAtomSelection.
        anchor: The resolved effective anchor, or None for raw-ns ts.

    Returns:
        The canonically-keyed event row.
    """
    record_id = str(row[_IDX_RECORD_ID])
    event_sim_time = cast(int, row[_IDX_EVENT_SIM_TIME])
    event_class = cast(int, row[_IDX_EVENT_CLASS])
    op = cast(Literal["c", "u", "d"], row[_IDX_OP])
    presentation_id: str | None = None
    if presentation_idx is not None:
        raw_pid = row[presentation_idx]
        presentation_id = None if raw_pid is None else str(raw_pid)
    kind = resolved_record.kind
    return (
        (event_sim_time, event_class, _FAMILY_RECORD, (kind,), record_id),
        op,
        RecordAtom(kind=kind),
        record_id,
        presentation_id,
        event_sim_time,
        render_ts(event_sim_time, anchor),
        _build_record_after_image(
            row, col_names, op, resolved_record.identity, resolved_record.properties
        ),
    )


def _build_membership_event_row(
    row: "tuple[object, ...]",
    col_names: list[str],
    resolved_membership: "ResolvedMembershipSelection",
    anchor: "EffectiveAnchor | None",
) -> _EventRow:
    """Key one membership fold row canonically and build its event payload.

    Args:
        row: The fold output row (over the table's full field set).
        col_names: Column names parallel to the row tuple.
        resolved_membership: The atom's resolved MembershipAtomSelection.
        anchor: The resolved effective anchor, or None for raw-ns ts.

    Returns:
        The canonically-keyed event row.
    """
    record_id = str(row[_IDX_RECORD_ID])
    event_sim_time = cast(int, row[_IDX_EVENT_SIM_TIME])
    event_class = cast(int, row[_IDX_EVENT_CLASS])
    owner_kind = resolved_membership.owner_kind
    property_name = resolved_membership.property_name
    return (
        (
            event_sim_time,
            event_class,
            _FAMILY_MEMBERSHIP,
            (owner_kind, property_name),
            record_id,
        ),
        cast(Literal["join", "leave"], row[_IDX_OP]),
        MembershipAtom(owner_kind=owner_kind, property_name=property_name),
        record_id,
        None,
        event_sim_time,
        render_ts(event_sim_time, anchor),
        _build_membership_after_image(row, col_names, resolved_membership.fields),
    )


def _record_atom_read(
    sidecar: "Sidecar",
    fork_path: str,
    resolved_record: "ResolvedRecordSelection",
    anchor: "EffectiveAnchor | None",
) -> _AtomRead:
    """Build one record atom's bounded read.

    The answer reads the fold over the kind's full fold-invocation property
    set (row set and seq independent of `properties`; the `properties`
    projection applies to the after-image only). The count reads the same
    fold with no after-image: `properties` empty, `change_scope` the full
    property set — its event set depends only on the change scope (doc
    decision 18). Order: (event_sim_time, event_class, record_id).

    Args:
        sidecar: The emit's sidecar.
        fork_path: The sole branch's fork_path.
        resolved_record: One resolved RecordAtomSelection.
        anchor: The resolved effective anchor, or None for raw-ns ts.

    Returns:
        The atom's bounded read.
    """
    kind = resolved_record.kind
    full_properties = frozenset(resolved_record.full_properties)
    col_names = record_fold_row_column_names(sidecar, kind, full_properties)
    presentation_idx = (
        col_names.index("presentation_id")
        if resolved_record.has_presentation_id
        else None
    )
    return _AtomRead(
        count_fold=build_row_state_events_sql(
            sidecar,
            fork_path,
            kind,
            frozenset(),
            change_scope=full_properties,
            ordered=False,
            with_row_ordinal=False,
        ),
        fold=build_row_state_events_sql(
            sidecar,
            fork_path,
            kind,
            full_properties,
            change_scope=full_properties,
            ordered=False,
            with_row_ordinal=False,
        ),
        order_by=_ATOM_ORDER_PREFIX,
        instance_ids=resolved_record.record_ids,
        to_event_row=partial(
            _build_record_event_row,
            col_names=col_names,
            presentation_idx=presentation_idx,
            resolved_record=resolved_record,
            anchor=anchor,
        ),
    )


def _membership_atom_read(
    sidecar: "Sidecar",
    fork_path: str,
    resolved_membership: "ResolvedMembershipSelection",
    anchor: "EffectiveAnchor | None",
) -> _AtomRead:
    """Build one membership atom's bounded read.

    The answer and the count read one fold, over the table's full
    element-schema field set (the order's field tail, and therefore seq,
    independent of `fields`; the `fields` projection applies to the
    after-image only). Order: the fold's declared key — (event_sim_time,
    event_class, record_id, then each field column in
    resolve_membership_columns order as CAST(... AS VARCHAR) NULLS FIRST).

    Args:
        sidecar: The emit's sidecar.
        fork_path: The sole branch's fork_path.
        resolved_membership: One resolved MembershipAtomSelection.
        anchor: The resolved effective anchor, or None for raw-ns ts.

    Returns:
        The atom's bounded read.
    """
    owner_kind = resolved_membership.owner_kind
    property_name = resolved_membership.property_name
    full_fields = resolved_membership.full_fields
    fold = build_membership_events_sql(
        sidecar, fork_path, owner_kind, property_name, full_fields, ordered=False
    )
    col_names = membership_fold_row_column_names(
        sidecar, owner_kind, property_name, full_fields
    )
    field_order = tuple(
        f'CAST("{name}" AS VARCHAR) NULLS FIRST' for name in col_names[4:]
    )
    return _AtomRead(
        count_fold=fold,
        fold=fold,
        order_by=_ATOM_ORDER_PREFIX + field_order,
        instance_ids=resolved_membership.owner_record_ids,
        to_event_row=partial(
            _build_membership_event_row,
            col_names=col_names,
            resolved_membership=resolved_membership,
            anchor=anchor,
        ),
    )


def _restriction(
    instance_ids: frozenset[str] | None,
    start_sim_time: int | None,
    end_sim_time: int | None,
) -> tuple[str, tuple[object, ...]]:
    """The WHERE clause and its parameters restricting a fold to the scope.

    The instance axis is a semi-join on record_id with the ids bound as one
    sorted list parameter (never spliced into SQL text, so the statement is
    independent of the id count); the bounds are start <= event_sim_time <
    end, each side omitted when None.

    Args:
        instance_ids: The (owner) record ids in scope, or None for every one.
        start_sim_time: Inclusive lower bound (ns), or None.
        end_sim_time: Exclusive upper bound (ns), or None.

    Returns:
        The clause (with its leading ' WHERE ', or '' when unrestricted) and
        its positional parameters.
    """
    predicates: list[str] = []
    parameters: list[object] = []
    if instance_ids is not None:
        predicates.append('"record_id" IN (SELECT unnest(CAST(? AS VARCHAR[])))')
        parameters.append(sorted(instance_ids))
    if start_sim_time is not None:
        predicates.append('"event_sim_time" >= ?')
        parameters.append(start_sim_time)
    if end_sim_time is not None:
        predicates.append('"event_sim_time" < ?')
        parameters.append(end_sim_time)
    if not predicates:
        return "", ()
    return " WHERE " + " AND ".join(predicates), tuple(parameters)


def _count_before(emit: "Emit", atom: _AtomRead, start_sim_time: int) -> int:
    """Count the atom's in-scope fold rows with event_sim_time < start_sim_time.

    One aggregate statement through Emit.query, instance axis applied.

    Args:
        emit: The open emit.
        atom: The atom's bounded read.
        start_sim_time: The answer's inclusive lower bound (ns).

    Returns:
        The atom's in-scope event count before start_sim_time.
    """
    where, parameters = _restriction(atom.instance_ids, None, start_sim_time)
    rows = emit.query(
        f'SELECT count(*) FROM ({atom.count_fold}) AS "_atom"{where}', parameters
    )
    return cast(int, rows[0][0])


def _iter_atom_event_rows(
    emit: "Emit",
    atom: _AtomRead,
    start_sim_time: int | None,
    end_sim_time: int | None,
) -> Generator[_EventRow, None, None]:
    """Yield the atom's in-range event rows in its canonical order, batched.

    One SELECT over the atom's unordered fold, restricted to its scope and
    the bounds, ordered at its outermost SELECT, read through
    Emit.query_batches on a cursor of its own (opened at the first pull). The
    answer is closed explicitly, releasing its cursor, when it is exhausted or
    when this generator is closed or collected.

    Args:
        emit: The open emit.
        atom: The atom's bounded read.
        start_sim_time: Inclusive lower bound (ns), or None.
        end_sim_time: Exclusive upper bound (ns), or None.

    Yields:
        The atom's canonically-keyed event rows.
    """
    where, parameters = _restriction(atom.instance_ids, start_sim_time, end_sim_time)
    sql = (
        f'SELECT * FROM ({atom.fold}) AS "_atom"{where} '
        f"ORDER BY {', '.join(atom.order_by)}"
    )
    # query_batches' answer is closeable by contract (closing it releases the
    # cursor); its declared type is the wider Iterator.
    batches = cast(
        "Generator[list[tuple[object, ...]], None, None]",
        emit.query_batches(sql, parameters, _BATCH_ROWS),
    )
    try:
        for batch in batches:
            for row in batch:
                yield atom.to_event_row(row)
    finally:
        batches.close()


def iter_playback_events(
    emit: "Emit",
    resolved: "ResolvedSelection",
    anchor: "EffectiveAnchor | None",
    fork_path: str,
    start_sim_time: int | None,
    end_sim_time: int | None,
) -> Iterator[PlaybackEvent]:
    """Yield in-scope PlaybackEvents in canonical order, seq entry-point-invariant.

    A generator: no statement runs until the first next(). At the first pull, when
    start_sim_time and end_sim_time are both given and equal, it returns at once and
    runs no statement. Otherwise, in order:

    1. When start_sim_time is given: one aggregate statement per selected atom
       through Emit.query counts the atom's in-scope fold rows with
       event_sim_time < start_sim_time (instance axis applied). A record atom's count
       reads the fold built with properties=frozenset() and change_scope = the full
       property set (no after-image; doc decision 18); a membership atom's count reads
       its fold as the answer builds it. N is their sum. Every count runs before any
       batch cursor opens.
    2. Per atom: one SELECT over the fold built with ordered=False, restricted by
       a semi-join on record_id to record_ids / owner_record_ids (bound as one list
       parameter, never spliced into SQL text) and by start <= event_sim_time < end
       (each side omitted when None), with its canonical order stated at its
       outermost SELECT:
       - record atom: (event_sim_time, event_class, record_id);
       - membership atom: the fold's own declared key, (event_sim_time,
         event_class, record_id, then each field column in resolve_membership_columns
         order as CAST(... AS VARCHAR) NULLS FIRST).
       Each SELECT is read through Emit.query_batches(sql, params, _BATCH_ROWS), on
       its own cursor.
    3. The atoms merge lazily (heapq.merge, stable) on the cross-atom key
       (event_sim_time, event_class, family, source_identity, record_id); the first
       event yielded carries seq = N + 1.

    Python holds at most one batch per atom plus the event being yielded. An
    exhausted atom's cursor is released at once; closing or collecting the
    generator releases every open cursor. Two generators over one emit hold
    disjoint cursors and never invalidate each other.

    Args:
        emit: The open emit.
        resolved: The selection resolved against the sidecar at open.
        anchor: The resolved effective anchor, or None for raw-ns ts.
        fork_path: The sole branch's fork_path.
        start_sim_time: Inclusive lower bound (ns), or None for tape start.
        end_sim_time: Exclusive upper bound (ns), or None for tape end.

    Yields:
        PlaybackEvents with start <= event_sim_time < end; seq continues the
        whole-tape numbering.

    Raises:
        RunDatabaseError: A statement fails (from the pull that ran it).
    """
    if start_sim_time is not None and start_sim_time == end_sim_time:
        return

    sidecar = emit.sidecar
    atoms = [
        _record_atom_read(sidecar, fork_path, record_sel, anchor)
        for record_sel in resolved.records
    ] + [
        _membership_atom_read(sidecar, fork_path, membership_sel, anchor)
        for membership_sel in resolved.memberships
    ]

    seq = 0
    if start_sim_time is not None:
        seq = sum(_count_before(emit, atom, start_sim_time) for atom in atoms)

    streams = [
        _iter_atom_event_rows(emit, atom, start_sim_time, end_sim_time)
        for atom in atoms
    ]
    try:
        for (
            _merge_key,
            op,
            atom,
            record_id,
            presentation_id,
            event_sim_time,
            ts,
            after,
        ) in heapq.merge(*streams, key=itemgetter(0)):
            seq += 1
            yield PlaybackEvent(
                seq=seq,
                op=op,
                atom=atom,
                record_id=record_id,
                presentation_id=presentation_id,
                event_sim_time=event_sim_time,
                ts=ts,
                after=after,
            )
    finally:
        for stream in streams:
            stream.close()
