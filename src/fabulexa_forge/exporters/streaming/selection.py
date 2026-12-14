"""Row selection: `where` (both stream shapes), over the promoted
mode-neutral selection spine
(`exporters.selection_spine`). Streaming never imports `exporters.source` —
its own `_resolve_stream_where` gate walk mirrors source's
`_resolve_where_selection` over the one shared key rule (`is_where_key`,
`where_gate_column`, in `exporters.selection_spine`) deliberately, not as a
parametrized reuse: each mode keeps its own error classes and wording, and
sharing the walk would entangle them.

A membership stream's owner keys resolve through the spine's owner-kind
parent lookup; its `elem__<f>` / `member__<f>__kind` / `member__<f>__id`
keys read the membership row itself, ungated (doc § 2, Decision 18).
Resolution reads the sidecar only: it returns a `StreamSelection` — the
spine's SQL and the kept membership rows' SQL — which the engine composes
into each stream's query as semi-joins. On a bundle `corrupt` marked, a key
the table it reads lacks is dropped with one `column_absent_notice` and the
selection matches no row (Decision 25); the stream's topic stays declared,
with no events.

Layer-direction invariant: imports the reader's sidecar (TYPE_CHECKING
only), config.models (`MembershipStream` at runtime for the shape
`isinstance` dispatch; `KindStream` / `PredicateValue` TYPE_CHECKING only),
the mode-neutral `exporters.selection_spine` (`WhereEntry`,
`build_selection_spine_sql`, `build_membership_row_selection_sql`,
`resolve_where_entry`, `split_membership_where`, `is_membership_row_key`,
`is_where_key`, `where_gate_column`, `matching_no_row_sql`), `errors`, and
`notices` (`BundleTableSites`, `MATCHES_NO_ROW`; `NoticeSink`
TYPE_CHECKING only). Never imports `exporters.source.*`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fabulexa_forge.config.models import KindStream, PredicateValue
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
    is_membership_row_key,
    is_where_key,
    matching_no_row_sql,
    resolve_where_entry,
    split_membership_where,
    where_gate_column,
)
from fabulexa_forge.notices import MATCHES_NO_ROW, BundleTableSites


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


def _resolve_stream_where(
    sidecar: "Sidecar",
    where: "Mapping[str, PredicateValue]",
    subject_kind: str,
    records_table: "TableSpec",
    col_types: "Mapping[str, str]",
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
        col_types: The subject kind's records table: column name ->
            sidecar-declared type.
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
        if key not in col_types or not is_where_key(key):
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


def resolve_stream_selection(
    sidecar: "Sidecar",
    fork_path: str,
    stream: "KindStream | MembershipStream",
    notice_sink: "NoticeSink",
) -> StreamSelection | None:
    """Resolve one stream's `where` to its selection SQL.

    On a membership stream an `elem__<f>` / `member__<f>__kind` /
    `member__<f>__id` key names a column of the membership table, ungated
    (doc § 2); its entries select the stream's membership rows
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
    read only when some key is absent. Reads the sidecar only.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch's fork_path.
        stream: One declared stream.
        notice_sink: Receiver for the absent-column notices.

    Returns:
        The stream's selection (its spine replaced by a `record_id` SELECT
        that yields no row when a marked bundle lacks a key); None when the
        stream declares no `where`.

    Raises:
        StreamWhereColumnUnresolved: A key is not a column of the subject
            kind's records table (on an unmarked bundle), or `is_where_key`
            refuses it (a bare property
            name, `<p>_kind`, `record_id`, an element key on a kind stream,
            any other structural column); or an element / member key the
            membership table lacks (on an unmarked bundle). Message: "stream
            '{name}': where key '{key}' is not a records column of kind
            '{kind}' that row selection can read"; for the membership-table
            case: "stream '{name}': where key '{key}' is not a column of
            membership table '{table}' that row selection can read".
        StreamWhereNotConstant: The gating column's class is tracked or
            slice_only. Message: "stream '{name}': where key '{key}' is not
            creation-constant ({class})".
        PredicateValueUncastable, PredicateValueOutsideDomain,
            PredicateSelectsNothing: A value fails the shared value check.
    """
    if not stream.where:
        return None
    if isinstance(stream, MembershipStream):
        subject_kind = stream.membership.kind
        membership: TableSpec | None = sidecar.membership_table(
            subject_kind, stream.membership.property
        )
    else:
        subject_kind = stream.kind
        membership = None
    membership_where, owner_where = (
        split_membership_where(stream.where)
        if membership is not None
        else ({}, stream.where)
    )

    label = f"stream '{stream.name}'"
    records_table = sidecar.table(f"records__{subject_kind}")
    table_name = records_table.name
    col_types = {c.name: c.type for c in records_table.columns}
    dropped = BundleTableSites(sidecar, notice_sink, label, table_name, col_types).drop(
        owner_where, "where", MATCHES_NO_ROW
    )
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
        {key: value for key, value in stream.where.items() if key not in dropped},
        subject_kind,
        records_table,
        col_types,
        membership,
        stream.name,
    )
    if dropped:
        return StreamSelection(
            matching_no_row_sql(f'SELECT "record_id" FROM "{table_name}"'), None
        )
    return StreamSelection(
        build_selection_spine_sql(sidecar, fork_path, subject_kind, entries),
        build_membership_row_selection_sql(
            sidecar, fork_path, subject_kind, stream.membership.property, entries
        )
        if isinstance(stream, MembershipStream)
        else None,
    )
