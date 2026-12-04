"""Row selection: `where` (both stream shapes), over the promoted
mode-neutral selection spine
(`exporters.selection_spine`). Streaming never imports `exporters.source` —
its own `_resolve_stream_where` gate walk mirrors source's
`_resolve_where_selection` semantics deliberately, not as a parametrized
reuse: source's resolver entangles `key_form` / label / error selection in a
way that would make sharing a worse abstraction than repeating this ~50-line
walk (design doc § Row selection).

A membership stream's `where` resolves through the spine's owner-kind
parent lookup. Resolution reads the sidecar only: it returns the spine's
SQL, which the engine composes into each stream's query as a semi-join.

Layer-direction invariant: imports the reader's sidecar (TYPE_CHECKING
only), config.models (`MembershipStream` at runtime for the shape
`isinstance` dispatch; `KindStream` / `PredicateValue` TYPE_CHECKING only),
`fabulexa_forge._sql` (`cast_predicate_element`), the mode-neutral
`exporters.selection_spine` (`WhereEntry`, `build_selection_spine_sql`,
`check_where_values_declared`, `where_predicate_elements`), `errors`, and
`exporters.notices` (TYPE_CHECKING only). Never imports `exporters.source.*`.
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
from fabulexa_forge.exporters.selection_spine import (
    WhereEntry,
    build_selection_spine_sql,
    check_where_values_declared,
    where_predicate_elements,
)

#: Prefix marking a records-table scalar-property column (mirrors
#: `exporters.selection_spine._PROP_PREFIX`; streaming keeps its own copy
#: rather than importing a private module constant).
_PROP_PREFIX = "prop__"


def _resolve_stream_where(
    sidecar: "Sidecar",
    where: "Mapping[str, PredicateValue]",
    subject_kind: str,
    stream_name: str,
) -> tuple[WhereEntry, ...]:
    """The streaming-local constant-column gate walk over the shared
    row-selection primitives (mirrors source's `_resolve_where_selection`
    semantics, this design's `stream '{name}'` messages and `StreamWhere*`
    classes).

    Args:
        sidecar: The open emit's sidecar.
        where: The stream's declared `where` mapping (present and non-empty;
            callers skip the call when the field is absent).
        subject_kind: The stream's subject kind — the declared kind for a
            kind stream, the owner kind for a membership stream.
        stream_name: The declaring stream's name, for messages.

    Returns:
        The resolved entries, `where` declaration order.

    Raises:
        StreamWhereColumnUnresolved: A key resolves to no payload property
            of the subject kind.
        StreamWhereNotConstant: A resolved column's `temporal_class` is not
            `constant`.
        StreamWhereValueUncastable: An element fails its column's
            sidecar-declared cast.
    """
    label = f"stream '{stream_name}'"
    table_name = f"records__{subject_kind}"
    cols = sidecar.columns(table_name)
    bare_names = {
        c.name[len(_PROP_PREFIX) :] for c in cols if c.name.startswith(_PROP_PREFIX)
    }
    col_types = {c.name: c.type for c in cols}

    entries: list[WhereEntry] = []
    for key, value in where.items():
        if key not in bare_names:
            raise StreamWhereColumnUnresolved(
                f"{label}: where key '{key}' is not a payload property"
                f" of kind '{subject_kind}'"
            )
        source_column = f"{_PROP_PREFIX}{key}"

        temporal_class = sidecar.temporal_class(table_name, source_column)
        if temporal_class != "constant":
            raise StreamWhereNotConstant(
                f"{label}: where key '{key}' is not a constant-class property"
                f" of kind '{subject_kind}'"
            )

        sql_type = col_types[source_column]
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
                source_column=source_column,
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

    Today's key form (a bare property name of the subject kind, class
    constant); sprint 2 moves keys to base column names (Decision 13). The
    constant-column gate and the plan-time value casts run first; then the
    per-element `predicate-value-outside-domain` notice fires for each
    `where` element outside its column's declared `enum_domains` entry. The
    predicate compiles through the shared rendering authority against the
    subject kind's records spine (the owner kind's, through the shared
    selection-spine parent lookup, for a membership stream). Reads the
    sidecar only: the engine composes the spine into the stream's query as
    a `record_id IN (spine)` semi-join (Decision 6).

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch's fork_path.
        stream: One declared stream.
        notice_sink: Receiver for the out-of-domain notices.

    Returns:
        The spine's `SELECT "record_id" …`, or None when the stream declares
        no `where`.

    Raises:
        StreamWhereNotConstant: A `where` key names a tracked or
            slice_only property.
        StreamWhereColumnUnresolved: A `where` key resolves to no payload
            property of the subject kind.
        StreamWhereValueUncastable: A value fails its column's cast.
    """
    if not stream.where:
        return None
    subject_kind = (
        stream.membership.kind if isinstance(stream, MembershipStream) else stream.kind
    )

    entries = _resolve_stream_where(sidecar, stream.where, subject_kind, stream.name)
    check_where_values_declared(
        sidecar,
        entries,
        subject_kind,
        notice_sink,
        lambda key, element, wholly: _where_outside_domain_message(
            stream.name, key, element, wholly
        ),
    )
    return build_selection_spine_sql(sidecar, fork_path, subject_kind, entries)
