"""Row selection: `where` (both stream shapes), over the promoted
mode-neutral selection spine
(`exporters.selection_spine`). Streaming never imports `exporters.source` —
its own `_resolve_stream_where` gate walk mirrors source's
`_resolve_where_selection` over the one shared key rule (`is_where_key`,
`where_gate_column`, in `exporters.selection_spine`) deliberately, not as a
parametrized reuse: each mode keeps its own error classes and wording, and
sharing the walk would entangle them.

A membership stream's `where` resolves through the spine's owner-kind
parent lookup. Resolution reads the sidecar only: it returns the spine's
SQL, which the engine composes into each stream's query as a semi-join. On a
bundle `corrupt` marked, a key the subject kind's records table lacks is
dropped with one `column_absent_notice` and the selection matches no row
(Decision 25); the stream's topic stays declared, with no events.

Layer-direction invariant: imports the reader's sidecar (TYPE_CHECKING
only), config.models (`MembershipStream` at runtime for the shape
`isinstance` dispatch; `KindStream` / `PredicateValue` TYPE_CHECKING only),
`fabulexa_forge._sql` (`cast_predicate_element`), the mode-neutral
`exporters.selection_spine` (`WhereEntry`, `build_selection_spine_sql`,
`check_where_values_declared`, `is_where_key`, `where_gate_column`,
`where_predicate_elements`, `matching_no_row_sql`), `errors`, and
`exporters.notices` (`BundleTableSites`, `MATCHES_NO_ROW`; `NoticeSink`
TYPE_CHECKING only). Never imports `exporters.source.*`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fabulexa_forge.config.models import KindStream, PredicateValue
    from fabulexa_forge.exporters.notices import NoticeSink
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge._sql import cast_predicate_element
from fabulexa_forge.config.models import MembershipStream
from fabulexa_forge.errors import (
    StreamWhereColumnUnresolved,
    StreamWhereNotConstant,
    StreamWhereValueUncastable,
)
from fabulexa_forge.exporters.notices import MATCHES_NO_ROW, BundleTableSites
from fabulexa_forge.exporters.selection_spine import (
    WhereEntry,
    build_selection_spine_sql,
    check_where_values_declared,
    is_where_key,
    matching_no_row_sql,
    where_gate_column,
    where_predicate_elements,
)


def _resolve_stream_where(
    sidecar: "Sidecar",
    where: "Mapping[str, PredicateValue]",
    subject_kind: str,
    col_types: "Mapping[str, str]",
    stream_name: str,
) -> tuple[WhereEntry, ...]:
    """The streaming-local constant-column gate walk over the shared
    where-key rule (`is_where_key`, `where_gate_column`): each key is a base
    column name of the subject kind's records table, its gating column
    constant; this design's `stream '{name}'` messages and `StreamWhere*`
    classes.

    Args:
        sidecar: The open emit's sidecar.
        where: The stream's `where` mapping (callers skip the call when the
            field is absent).
        subject_kind: The stream's subject kind — the declared kind for a
            kind stream, the owner kind for a membership stream.
        col_types: The subject kind's records table: column name ->
            sidecar-declared type.
        stream_name: The declaring stream's name, for messages.

    Returns:
        The resolved entries, `where` declaration order.

    Raises:
        StreamWhereColumnUnresolved: A key is not a records column of the
            subject kind, or `is_where_key` refuses it.
        StreamWhereNotConstant: The key's gating column is tracked or
            slice_only.
        StreamWhereValueUncastable: An element fails its column's
            sidecar-declared cast.
    """
    label = f"stream '{stream_name}'"
    table_name = f"records__{subject_kind}"

    entries: list[WhereEntry] = []
    for key, value in where.items():
        if key not in col_types or not is_where_key(key):
            raise StreamWhereColumnUnresolved(
                f"{label}: where key '{key}' is not a records column of kind"
                f" '{subject_kind}' that row selection can read"
            )
        gate_column = where_gate_column(key)
        if gate_column is not None:
            temporal_class = sidecar.temporal_class(table_name, gate_column)
            if temporal_class != "constant":
                raise StreamWhereNotConstant(
                    f"{label}: where key '{key}' is not creation-constant"
                    f" ({temporal_class})"
                )

        sql_type = col_types[key]
        elements = where_predicate_elements(value)
        typed_values: list[object] = []
        for element in elements:
            try:
                typed_values.append(cast_predicate_element(element, sql_type))
            except ValueError as exc:
                raise StreamWhereValueUncastable(
                    f"{label}: where value '{element}' does not cast to"
                    f" {sql_type} for '{key}'"
                ) from exc

        entries.append(
            WhereEntry(
                key=key,
                source_column=key,
                sql_type=sql_type,
                value=value,
                typed_values=tuple(typed_values),
            )
        )
    return tuple(entries)


def _where_outside_domain_message(
    stream_name: str, key: str, element: str, wholly_outside: bool
) -> str:
    """Render one stream `where`-value-outside-domain notice's message.

    The shared two-case wording with this design's stream nouns: a
    wholly-outside entry states the declared-but-empty topic; a partly-outside
    entry states only that this element contributes no events.

    Args:
        stream_name: The declaring stream's name.
        key: The `where` key as written.
        element: The element outside the declared domain.
        wholly_outside: Whether no element of the entry's value is in the
            declared domain.

    Returns:
        The notice message text.
    """
    label = f"stream '{stream_name}'"
    if wholly_outside:
        return (
            f"{label}: where value '{element}' for '{key}' is outside the"
            " declared domain; the topic will be empty"
        )
    return (
        f"{label}: where value '{element}' for '{key}' is outside the"
        " declared domain; it contributes no events"
    )


def resolve_stream_selection(
    sidecar: "Sidecar",
    fork_path: str,
    stream: "KindStream | MembershipStream",
    notice_sink: "NoticeSink",
) -> str | None:
    """Resolve one stream's `where` to its selection-spine SQL.

    Each key is a base column name of the subject kind (the owner kind on a
    membership stream) that `is_where_key` admits and that the subject kind's
    records table carries: `prop__<p>` of class constant, `origin`,
    `origin_number`, or `ref_kind__<p>` beside a constant any-kind `<p>`. The
    entry's `source_column` is the key itself. Each element is cast to the
    column's sidecar type at resolution time (`origin` and `ref_kind__<p>`
    VARCHAR, `origin_number` BIGINT). An element outside the column's
    declared domain (`declared_domain`: a type's origin ids, `("engine",)`
    for an engine kind, `references_kinds`, `enum_domains`) draws one
    `predicate-value-outside-domain` notice, keys in config order, elements in
    declared order; never an error. On a bundle `corrupt` marked, a key the
    subject kind's records table lacks draws one `column_absent_notice`
    (`MATCHES_NO_ROW`, site `stream '{name}' (where)`) first, the remaining
    keys resolve as above, and the selection matches no row; the marker is
    read only when some key is absent. Reads the sidecar only.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch's fork_path.
        stream: One declared stream.
        notice_sink: Receiver for the absent-column and out-of-domain
            notices.

    Returns:
        The spine's `SELECT "record_id" …`; a `record_id` SELECT that yields
        no row when a marked bundle lacks a key; None when the stream
        declares no `where`.

    Raises:
        StreamWhereColumnUnresolved: A key is not a column of the subject
            kind's records table (on an unmarked bundle), or `is_where_key`
            refuses it (a bare property
            name, `<p>_kind`, `record_id`, an element field, any other
            structural column). Message: "stream '{name}': where key '{key}'
            is not a records column of kind '{kind}' that row selection can
            read".
        StreamWhereNotConstant: The gating column's class is tracked or
            slice_only. Message: "stream '{name}': where key '{key}' is not
            creation-constant ({class})".
        StreamWhereValueUncastable: An element does not cast to the column's
            sidecar type.
    """
    if not stream.where:
        return None
    subject_kind = (
        stream.membership.kind if isinstance(stream, MembershipStream) else stream.kind
    )

    table_name = f"records__{subject_kind}"
    col_types = {c.name: c.type for c in sidecar.columns(table_name)}
    dropped = BundleTableSites(
        sidecar, notice_sink, f"stream '{stream.name}'", table_name, col_types
    ).drop(stream.where, "where", MATCHES_NO_ROW)
    entries = _resolve_stream_where(
        sidecar,
        {key: value for key, value in stream.where.items() if key not in dropped},
        subject_kind,
        col_types,
        stream.name,
    )
    check_where_values_declared(
        sidecar,
        entries,
        subject_kind,
        notice_sink,
        lambda key, element, wholly: _where_outside_domain_message(
            stream.name, key, element, wholly
        ),
    )
    if dropped:
        return matching_no_row_sql(f'SELECT "record_id" FROM "{table_name}"')
    return build_selection_spine_sql(sidecar, fork_path, subject_kind, entries)
