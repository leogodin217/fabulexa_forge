"""Row selection: `where` (both stream shapes) and a kind stream's `state`,
over the promoted mode-neutral selection spine
(`exporters.selection_spine`). Streaming never imports `exporters.source` —
its own `_resolve_stream_where` gate walk mirrors source's
`_resolve_where_selection` over the one shared key rule (`is_where_key`,
`where_gate_column`, in `exporters.selection_spine`) deliberately, not as a
parametrized reuse: each mode keeps its own error classes and wording, and
sharing the walk would entangle them.

A membership stream's owner keys resolve through the spine's owner-kind
parent lookup; its `elem__<f>` / `member__<f>__kind` / `member__<f>__id`
keys read the membership row itself, ungated (row-predicates.md). An
owner key naming a lifecycle's state column is refused
(`refuse_state_column_where_key`); a kind stream's `state` is checked by
`check_state_selection` and read by the fold itself (state-selection.md), not as a
semi-join.
Resolution reads the sidecar only: it returns a `StreamSelection` — the
spine's SQL, the kept membership rows' SQL and the checked `state` entries —
which the engine composes into each stream's query. On a bundle `corrupt`
marked, a `where` key or a `state` entry's `prop__state__<L>` the table it
reads lacks is dropped with one `column_absent_notice` and the selection
matches no row (Decision 25); the stream's topic stays declared, with no
events.

Layer-direction invariant: imports the reader's sidecar (TYPE_CHECKING
only), config.models (`MembershipStream` at runtime for the shape
`isinstance` dispatch; `KindStream` / `PredicateValue` TYPE_CHECKING only),
the mode-neutral `exporters.selection_spine` (`WhereEntry`,
`build_selection_spine_sql`, `build_membership_row_selection_sql`,
`resolve_where_entry`, `split_membership_where`, `is_membership_row_key`,
`is_where_key`, `where_gate_column`, `matching_no_row_sql`,
`check_state_selection`, `refuse_state_column_where_key`), the reader's
`lifecycle_state_column`, `errors`, and
`notices` (`BundleTableSites`, `MATCHES_NO_ROW`; `NoticeSink`
TYPE_CHECKING only). Never imports `exporters.source.*`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fabulexa_forge.config.models import KindStream, PredicateValue, StateSelection
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader.sidecar import Sidecar, TableSpec

from fabulexa_forge.config.models import MembershipStream
from fabulexa_forge.errors import (
    StreamWhereColumnUnresolved,
    StreamWhereNotConstant,
)
from fabulexa_forge.exporters.selection_spine import (
    WhereEntry,
    build_membership_row_selection_sql,
    build_selection_spine_sql,
    check_state_selection,
    is_membership_row_key,
    is_where_key,
    matching_no_row_sql,
    refuse_state_column_where_key,
    resolve_where_entry,
    split_membership_where,
    where_gate_column,
)
from fabulexa_forge.notices import MATCHES_NO_ROW, BundleTableSites
from fabulexa_forge.reader.records_columns import lifecycle_state_column


@dataclass(frozen=True)
class StreamSelection:
    """One stream's resolved `where`, as the engine composes it."""

    spine_sql: str | None
    """The selection spine's `SELECT "record_id" …` over the subject kind
    (the owner kind on a membership stream), a `record_id` SELECT that yields
    no row when a marked bundle lacks a key; None when no owner entry
    restricts."""
    membership_rows_sql: str | None
    """A membership stream's kept membership rows
    (`build_membership_row_selection_sql`), the row-key semi-join's input;
    None when no element / member entry restricts."""
    state: "tuple[tuple[str, PredicateValue], ...]"
    """A kind stream's checked lifecycle selector (`check_state_selection`),
    (lifecycle, value) pairs in `state` declaration order, which the fold
    classifies its events against (state-selection.md); empty when `state` is absent
    or a marked bundle's absent state column already empties the stream."""


def _resolve_stream_where(
    sidecar: "Sidecar",
    where: "Mapping[str, PredicateValue]",
    subject_kind: str,
    records_table: "TableSpec",
    membership: "TableSpec | None",
    stream_name: str,
) -> tuple[WhereEntry, ...]:
    """The streaming-local constant-column gate walk over the shared
    where-key rule (`is_where_key`, `where_gate_column`): each key is a base
    column name of the subject kind's records table, its gating column
    constant — or, on a membership stream, an element / member key
    (`is_membership_row_key`) the membership table carries, ungated (doc
    § 2); this design's `stream '{name}'` messages and `StreamWhere*`
    classes. Every value takes the shared check (`resolve_where_entry`:
    `check_predicate_value` over the located table's `declared_domain`),
    located `streams[<name>].where.<key>`.

    Args:
        sidecar: The open emit's sidecar.
        where: The stream's `where` mapping (callers skip the call when the
            field is absent).
        subject_kind: The stream's subject kind — the declared kind for a
            kind stream, the owner kind for a membership stream.
        records_table: The subject kind's records table entry.
        membership: A membership stream's table, or None for a kind stream.
        stream_name: The declaring stream's name, for messages.

    Returns:
        The resolved entries, `where` declaration order.

    Raises:
        StreamWhereColumnUnresolved: A key is not a records column of the
            subject kind, or `is_where_key` refuses it; or an element /
            member key the membership table lacks.
        StreamWhereNotConstant: The key's gating column is tracked or
            slice_only.
        PredicateValueUncastable, PredicateValueOutsideDomain,
            PredicateSelectsNothing: A value fails `check_predicate_value`.
    """
    label = f"stream '{stream_name}'"

    entries: list[WhereEntry] = []
    for key, value in where.items():
        location = f"streams[{stream_name}].where.{key}"
        if membership is not None and is_membership_row_key(key):
            if all(col.name != key for col in membership.columns):
                raise StreamWhereColumnUnresolved(
                    f"{label}: where key '{key}' is not a column of membership"
                    f" table '{membership.name}' that row selection can read"
                )
            entries.append(
                resolve_where_entry(
                    sidecar, membership, key, value, "membership", location
                )
            )
            continue
        carried = any(col.name == key for col in records_table.columns)
        if not carried or not is_where_key(key):
            raise StreamWhereColumnUnresolved(
                f"{label}: where key '{key}' is not a records column of kind"
                f" '{subject_kind}' that row selection can read"
            )
        gate_column = where_gate_column(key)
        if gate_column is not None:
            temporal_class = sidecar.temporal_class(records_table.name, gate_column)
            if temporal_class != "constant":
                raise StreamWhereNotConstant(
                    f"{label}: where key '{key}' is not creation-constant"
                    f" ({temporal_class})"
                )
        entries.append(
            resolve_where_entry(sidecar, records_table, key, value, "owner", location)
        )
    return tuple(entries)


def _resolve_stream_state(
    sidecar: "Sidecar",
    state: "StateSelection",
    kind: str,
    sites: BundleTableSites,
    stream_name: str,
) -> tuple[tuple[tuple[str, PredicateValue], ...], bool]:
    """A kind stream's `state`: checked against the lifecycle registry
    (`check_state_selection`, located `streams[<name>].state.<L>`), then the
    absent-key rule applied to each entry's `prop__state__<L>` column (doc
    § 11), as `where` keys take it. Mirrors source's `_resolve_unit_state`
    under this mode's error class and wording (module docstring).

    Args:
        sidecar: The open emit's sidecar.
        state: The stream's `state` mapping.
        kind: The stream's kind.
        sites: The kind's records-table absent-column sites.
        stream_name: The declaring stream's name, for messages.

    Returns:
        (the checked entries over present columns, `state` declaration order;
        whether an entry's column was dropped).

    Raises:
        StateLifecycleUnknown, PredicateValueOutsideDomain,
            PredicateSelectsNothing: Propagated from `check_state_selection`.
        StreamWhereColumnUnresolved: An entry's state column is absent from
            an unmarked bundle.
    """
    check_state_selection(sidecar, kind, state, f"streams[{stream_name}]")
    columns = {lifecycle: lifecycle_state_column(lifecycle) for lifecycle in state}
    dropped = sites.drop(columns.values(), "state", MATCHES_NO_ROW)
    for lifecycle, column in columns.items():
        if column not in sites.present and column not in dropped:
            raise StreamWhereColumnUnresolved(
                f"stream '{stream_name}': state key '{lifecycle}' reads column"
                f" '{column}', which is not a records column of kind '{kind}'"
            )
    entries = tuple(
        (lifecycle, value)
        for lifecycle, value in state.items()
        if columns[lifecycle] not in dropped
    )
    return entries, bool(dropped)


def resolve_stream_selection(
    sidecar: "Sidecar",
    fork_path: str,
    stream: "KindStream | MembershipStream",
    notice_sink: "NoticeSink",
) -> StreamSelection | None:
    """Resolve one stream's `where` and `state` to its selection.

    On a membership stream an `elem__<f>` / `member__<f>__kind` /
    `member__<f>__id` key names a column of the membership table, ungated
    (row-predicates.md); its entries select the stream's membership rows
    (`build_membership_row_selection_sql`). Every other key is a base column
    name of the subject kind (the owner kind on a membership stream) that
    `is_where_key` admits and that the subject kind's records table carries:
    `prop__<p>` of class constant, `origin`,
    `origin_number`, or `ref_kind__<p>` beside a constant any-kind `<p>`. The
    entry's `source_column` is the key itself. Each element is cast to the
    column's sidecar type at resolution time (`origin` and `ref_kind__<p>`
    VARCHAR, `origin_number` BIGINT) and checked against the column's
    declared domain (`declared_domain`), keys in config order. On a bundle
    `corrupt` marked, a key the table it
    reads lacks draws one `column_absent_notice`
    (`MATCHES_NO_ROW`, site `stream '{name}' (where)`) first, the remaining
    keys resolve as above, and the selection matches no row; the marker is
    read only when some key is absent. An owner key naming a lifecycle's
    state column (`prop__state__<L>`) is refused before every other key
    rule. A kind stream's `state` is checked (`check_state_selection`) and
    its state columns take the same absent-key rule. Reads the sidecar only.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch's fork_path.
        stream: One declared stream.
        notice_sink: Receiver for the absent-column notices.

    Returns:
        The stream's selection (its spine replaced by a `record_id` SELECT
        that yields no row when a marked bundle lacks a key); None when the
        stream declares neither `where` nor `state`.

    Raises:
        StateColumnAsWhereKey: An owner key is `prop__state__<L>` of a
            lifecycle the subject kind runs.
        StateLifecycleUnknown: A `state` key is not a lifecycle of the kind.
        StreamWhereColumnUnresolved: A key is not a column of the subject
            kind's records table (on an unmarked bundle), or `is_where_key`
            refuses it (a bare property
            name, `<p>_kind`, `record_id`, an element key on a kind stream,
            any other structural column); or an element / member key the
            membership table lacks (on an unmarked bundle). Message: "stream
            '{name}': where key '{key}' is not a records column of kind
            '{kind}' that row selection can read"; for the membership-table
            case: "stream '{name}': where key '{key}' is not a column of
            membership table '{table}' that row selection can read"; or a
            `state` entry's column the subject kind's records table lacks (on
            an unmarked bundle): "stream '{name}': state key '{L}' reads column
            '{column}', which is not a records column of kind '{kind}'".
        StreamWhereNotConstant: The gating column's class is tracked or
            slice_only. Message: "stream '{name}': where key '{key}' is not
            creation-constant ({class})".
        PredicateValueUncastable, PredicateValueOutsideDomain,
            PredicateSelectsNothing: A value fails the shared value check.
    """
    where = stream.where or {}
    if isinstance(stream, MembershipStream):
        state = None
        subject_kind = stream.membership.kind
        membership: TableSpec | None = sidecar.membership_table(
            subject_kind, stream.membership.property
        )
    else:
        state = stream.state
        subject_kind = stream.kind
        membership = None
    if not where and state is None:
        return None
    membership_where, owner_where = (
        split_membership_where(where) if membership is not None else ({}, where)
    )
    for key in owner_where:
        refuse_state_column_where_key(
            sidecar, subject_kind, key, f"streams[{stream.name}].where.{key}"
        )

    label = f"stream '{stream.name}'"
    records_table = sidecar.table(f"records__{subject_kind}")
    table_name = records_table.name
    col_types = {c.name: c.type for c in records_table.columns}
    owner_sites = BundleTableSites(sidecar, notice_sink, label, table_name, col_types)
    dropped = owner_sites.drop(owner_where, "where", MATCHES_NO_ROW)
    if membership is not None:
        dropped |= BundleTableSites(
            sidecar,
            notice_sink,
            label,
            membership.name,
            {c.name for c in membership.columns},
        ).drop(membership_where, "where", MATCHES_NO_ROW)
    entries = _resolve_stream_where(
        sidecar,
        {key: value for key, value in where.items() if key not in dropped},
        subject_kind,
        records_table,
        membership,
        stream.name,
    )
    state_entries: tuple[tuple[str, PredicateValue], ...] = ()
    state_dropped = False
    if state is not None:
        state_entries, state_dropped = _resolve_stream_state(
            sidecar, state, subject_kind, owner_sites, stream.name
        )
    if dropped or state_dropped:
        return StreamSelection(
            matching_no_row_sql(f'SELECT "record_id" FROM "{table_name}"'), None, ()
        )
    return StreamSelection(
        build_selection_spine_sql(sidecar, fork_path, subject_kind, entries),
        build_membership_row_selection_sql(
            sidecar, fork_path, subject_kind, stream.membership.property, entries
        )
        if isinstance(stream, MembershipStream)
        else None,
        state_entries,
    )
