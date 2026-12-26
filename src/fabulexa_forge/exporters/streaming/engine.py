"""Streaming engine: validation pass, per-stream batched fold reads, lazy k-way merge.

Produces StreamEvent objects in the canonical total order with seq stamped and
ts rendered from the EffectiveAnchor. Reads one query per declared stream
(not per kind/table) in batches through `Emit.query_batches`, each stream
sorted once at its query's outermost SELECT, and merges them lazily (design
doc § Bounded memory in the streaming engine). A kind-shaped stream's
change scope decides its events: its `only`, its audited properties minus
`ignore`, or by default every audited property. Its projection, the declared
properties, decides what an event shows, and adds or removes no event with one
exception: a write that alters only keys a property's `json_keys.keep` leaves
out is no change to that property. Every stream's rows merge under a
canonical key whose source-identity component is the declared stream name.
Also resolves the message-key election (`exporters.election`) and renders the
elected key and after-image identity through it (design doc § Message-key
election). A declared stream's `render` map (`decimal` / `duration` /
`bool_parse` / `json_keys` / payload `instant`) applies at the render seam — the select
list `_render_select_list` composes at the stream query's outermost SELECT, ahead
of the after-image assembly. The folds carry every value as codec text; the
seam reads each number, boolean and instant back in its wire type (`wire.py`),
beside one companion column per typed or elected column holding the text its type
cannot carry or, on a marked bundle, its `decimal` cannot hold, which goes out as
it is; the pre-pass has refused an unmarked bundle's value a `duration` or
`bool_parse` cannot publish (`_refuse_unpublishable_values`). Elections render
through the same `fabulexa_forge._sql` / `fabulexa_forge.anchor` rendering
authorities the table modes compose; every instant prints in the form `ts` has
(`render_wire_instant_expr`). A kind stream's `created_sim_time` field publishes
the event's own records row's creation instant, rendered at the same seam.
Naming, wire types and vocabulary — after-image output keys and types,
member-kind values, the envelope entity value — resolve through `presentation.py`,
the single naming authority also read by the driver's Debezium value-schema
builders (design doc § Output-name resolution, § Kind vocabulary). Row
selection (`where`) resolves through `selection.py`'s
`resolve_stream_selection`, once per stream in the eager pass, to the
selection spine's SQL; the engine composes it into the stream's query as a
`record_id IN (spine)` semi-join, so the eager pass reads no rows (Decision
6). Layer-direction invariant: imports derivations, config, reader, anchor,
`fabulexa_forge._sql`, the mode-neutral election and json_keys modules, the
sibling presentation / selection modules, and errors — never writers or CLI.
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass, replace
from operator import itemgetter
from typing import TYPE_CHECKING, Iterator, Literal, Sequence, TypeGuard, cast

from fabulexa_forge._sql import (
    INSTANT_DENOTED_TYPE,
    decimal_unfit_sql,
    is_varchar_type,
    render_decimal_expr,
    render_json_keys_expr,
    render_wire_instant_expr,
    sql_literal,
)
from fabulexa_forge.anchor import (
    anchor_temporal_expr,
    is_counted,
    rebase_hint,
    render_ts,
    requires_anchor,
)
from fabulexa_forge.config.models import (
    DecimalElection,
    InstantElection,
    JsonKeysElection,
    KindStream,
    MembershipStream,
    PartialElection,
)
from fabulexa_forge.derivations.guard import branch_slice_at, require_single_branch
from fabulexa_forge.derivations.membership_events import (
    MEMBERSHIP_EVENT_COLUMNS,
    build_membership_events_sql,
    field_resolves,
)
from fabulexa_forge.derivations.membership_events import (
    fold_row_column_names as membership_fold_row_column_names,
)
from fabulexa_forge.derivations.properties import (
    fold_property_exprs,
    has_presentation_id,
    read_history_value,
    text_not_carried_sql,
)
from fabulexa_forge.derivations.row_state_events import (
    COPY_RANK_COLUMN,
    ROW_ORDINAL_COLUMN,
    TIE_ORDINAL_COLUMN,
    TapeEndReconciliation,
    build_copy_rank_sql,
    build_copy_ranked_row_state_events_sql,
    build_records_row_ordinal_sql,
    build_row_state_events_sql,
    record_id_repeats,
    resolve_stream_columns,
)
from fabulexa_forge.derivations.row_state_events import (
    fold_row_column_names as record_fold_row_column_names,
)
from fabulexa_forge.derivations.state_at import STATE_AT_COLUMNS, build_state_at_sql
from fabulexa_forge.derivations.state_selection import build_state_selected_at_sql
from fabulexa_forge.derivations.translated_order import least_key_relation_sql
from fabulexa_forge.derivations.unreadable_history import text_carried_properties
from fabulexa_forge.errors import (
    DecimalSourceIsDouble,
    ExportError,
    InstantSourceIsBigint,
    JsonKeysSourceIsVarchar,
    RenderKeyResolves,
    StreamChangeScopeUnresolvable,
    StreamIdentityMissingElected,
    StreamIdentityUnavailable,
    StreamKindFieldRequired,
    StreamOutputNameCollision,
    StreamPropertyNotAddressable,
    StreamRenameUnresolvable,
    TemporalRenderRequiresAnchor,
)
from fabulexa_forge.exporters.election import (
    _identity_relation_end_sql,
    check_elected_key_unique,
    check_surface_declared,
    resolve_election,
    surface_type,
)
from fabulexa_forge.exporters.instant_formats import (
    is_marked_instant,
    refuse_missing_formats,
    render_step,
)
from fabulexa_forge.exporters.json_keys import (
    JsonKeysRead,
    emit_unseen_json_keys,
    kept_keys_by_property,
    render_map_reads,
)
from fabulexa_forge.exporters.partial_elections import (
    check_partial_source_not_reference,
    check_partial_source_type,
    election_gate_types,
    on_unpublishable,
    render_partial_expr,
    unpublishable_reason,
    unpublishable_sql,
)
from fabulexa_forge.exporters.selection_spine import membership_event_semi_join
from fabulexa_forge.exporters.slice_only import is_slice_only
from fabulexa_forge.exporters.streaming.presentation import (
    CREATED_COLUMN,
    KEY_SURFACE_NAMES,
    IdentityProjection,
    OutputEntry,
    apply_kind_vocabulary,
    column_elections,
    property_elections,
    resolve_identity_output_key,
    resolve_membership_output_columns,
    resolve_stream_envelope_kind,
    resolve_stream_kind_vocabulary,
    resolve_stream_output_columns,
)
from fabulexa_forge.exporters.streaming.routing import (
    kind_any_kind_references,
    kind_reference_targets,
    membership_route_attributes,
    route_attributes,
)
from fabulexa_forge.exporters.streaming.selection import resolve_stream_selection
from fabulexa_forge.exporters.streaming.types import StreamEvent
from fabulexa_forge.exporters.streaming.wire import (
    STRING_WIRE,
    WireType,
    encode_wire_value,
    typed_cell_sql,
    wire_type_for_surface,
    wire_value_text,
)
from fabulexa_forge.notices import (
    CONTRIBUTES_NO_UPDATE,
    ENTRY_DROPPED,
    OMITTED_FROM_OUTPUT,
    STREAM_VALUE_SENT_AS_TEXT,
    BundleTableSites,
    Notice,
)
from fabulexa_forge.reader.emit import pin_session_timezone
from fabulexa_forge.reader.errors import TableNotFoundError
from fabulexa_forge.reader.records_columns import (
    PROP_PREFIX,
    RECORDS_TABLE_PREFIX,
    REF_KIND_PREFIX,
)
from fabulexa_forge.reader.relations import build_orphan_key_relation_sql
from fabulexa_forge.reader.sidecar import membership_reference_fields

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping

    from fabulexa_forge.anchor import EffectiveAnchor, TemporalRender
    from fabulexa_forge.config.models import (
        KeySurface,
        PredicateValue,
        StreamConfig,
        StreamRenderElection,
    )
    from fabulexa_forge.exporters.election import Election
    from fabulexa_forge.exporters.streaming.encoding import WireValue
    from fabulexa_forge.exporters.streaming.selection import StreamSelection
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import Sidecar

# Indices into the fold output tuple (state-changes and membership-events)
_IDX_RECORD_ID = 0
_IDX_EVENT_SIM_TIME = 1
_IDX_EVENT_CLASS = 2
_IDX_OP = 3
# The membership-events fold's join_index: its first column after the prefix.
_IDX_JOIN_INDEX = len(MEMBERSHIP_EVENT_COLUMNS)
# The first after-image column of the rows an after-image order tail reads: the
# seek snapshot's state-at row and a membership stream's fold, whose fixed
# prefixes (STATE_AT_COLUMNS, MEMBERSHIP_EVENT_COLUMNS) are equally long.
_ORDER_TAIL_START = len(STATE_AT_COLUMNS)

# Indices into the state-at fold's row (STATE_AT_COLUMNS): the record's creation
# instant and the seek snapshot phase's liveness flag.
_IDX_STATE_CREATED = 1
_IDX_STATE_ACTIVE = 2

#: The live phase's per-stream order key (streaming.md § Bounded reading) — a
#: kind stream's, then a membership stream's, which adds the row key's
#: join_index (the engine's join order) — and the seek snapshot's
#: (stream-playback.md § Seek), as fold column indices; an `_OrderTail`
#: follows any of them when composed.
_STREAM_ORDER_KEY = (_IDX_EVENT_SIM_TIME, _IDX_EVENT_CLASS, _IDX_RECORD_ID)
_MEMBERSHIP_ORDER_KEY = (*_STREAM_ORDER_KEY, _IDX_JOIN_INDEX)
_SNAPSHOT_ORDER_KEY = (_IDX_RECORD_ID,)

#: What follows a fold query's order key: each after-image column as VARCHAR
#: NULLS FIRST; a record fold's tie_ordinal; the copy-ranked fold's
#: (copy_rank, row_ordinal, tie_ordinal); or nothing.
_OrderTail = Literal["after_image", "tie", "copy_rank"] | None

_BATCH_ROWS = 8192
"""Rows per batch for every engine read through Emit.query_batches. An internal
constant, not a knob: output does not depend on it (streaming.md § Bounded
reading). Tests patch it."""

#: The alias of a stream query's fold relation at its outermost SELECT —
#: the render elections, the selection semi-join and the order key all
#: address the fold's own (pre-render) columns through it.
_STREAM_FOLD_ALIAS = "_render"

# The canonical merge key: (event_sim_time, event_class, stream_name, record_id).
_MergeKey = tuple[int, int, str, str]
_MergeRow = tuple[_MergeKey, tuple[object, ...], str]

#: A kind's sidecar column order for identity surfaces — `record_id`, then
#: `presentation_id`, then `record_index` (the contract's own positions). A
#: stream's `identity` declaration order never reaches output; the
#: published set renders in this order.
_IDENTITY_SURFACE_ORDER: "tuple[KeySurface, ...]" = (
    "record_id",
    "presentation_id",
    "record_index",
)


def _check_stream_properties_slice_only(
    sidecar: "Sidecar",
    name: str,
    kind: str,
    properties: Sequence[str],
    noun: str = "property",
) -> None:
    """Enforce StreamPropertySliceOnly over one kind-shaped stream's entries.

    No entry may resolve to a slice_only prop__<p> column of
    records__<kind>. Refuse-only; emits nothing. Shared by the `properties`
    projection check and the `only` / `ignore` change-scope check
    (`noun` names which surface, for the message).

    Args:
        sidecar: The open emit's sidecar.
        name: The declaring stream's name.
        kind: The record kind owning the selected properties.
        properties: The selected property names (bare, prop__ stripped).
        noun: The message's noun for one entry — 'property', or 'only
            entry' / 'ignore entry' for the change-scope surface.

    Raises:
        ExportError: A selected property resolves to a slice_only
            column. Message leads with the stream name.
        TemporalClassUnavailableError: Propagated.
    """
    for prop in properties:
        column_name = f"prop__{prop}"
        if is_slice_only(sidecar, kind, column_name):
            raise ExportError(
                f"stream '{name}': stream kind '{kind}': {noun} '{prop}'"
                " is temporal_class: slice_only; it cannot ride the"
                " state-changes after-image"
            )


def _check_stream_change_scope(
    sidecar: "Sidecar",
    name: str,
    kind: str,
    sidecar_prop_names: "set[str]",
    only: "Sequence[str] | None",
    ignore: "Sequence[str] | None",
) -> None:
    """Enforce StreamChangeScopeUnresolvable and the slice_only refusal over
    one kind-shaped stream's `only` / `ignore` change-scope narrowing.

    Args:
        sidecar: The open emit's sidecar.
        name: The declaring stream's name.
        kind: The record kind owning the audited property set.
        sidecar_prop_names: Every bare prop__ name declared on
            records__<kind> (the stream's already-resolved column set).
        only: The stream's declared `only` entries, or None.
        ignore: The stream's declared `ignore` entries, or None.

    Raises:
        StreamChangeScopeUnresolvable: An entry names no prop__ column of
            kind.
        ExportError: An entry names a slice_only column
            (StreamPropertySliceOnly's extended shape).
        TemporalClassUnavailableError: Propagated.
    """
    entries, field = (only, "only") if only is not None else (ignore, "ignore")
    if entries is None:
        return
    for prop in entries:
        if prop not in sidecar_prop_names:
            raise StreamChangeScopeUnresolvable(
                f"stream '{name}': {field} entry '{prop}' has no"
                f" prop__{prop} column on kind '{kind}'"
            )
    _check_stream_properties_slice_only(
        sidecar, name, kind, entries, noun=f"{field} entry"
    )


#: Per streaming election kind but the partial ones
#: (`check_partial_source_type`): the required declared source type and the
#: error class its gate raises — streaming's own addressing of the decimal /
#: instant / json_keys source-type gates (design doc § Streaming attach).
_STREAM_RENDER_SOURCE_GATES: dict[type, tuple[str, type[ExportError], str]] = {
    DecimalElection: (
        "DOUBLE",
        DecimalSourceIsDouble,
        "decimal rendering requires a DOUBLE source",
    ),
    InstantElection: (
        "BIGINT",
        InstantSourceIsBigint,
        "instant rendering requires a BIGINT sim-time source",
    ),
    JsonKeysElection: (
        "VARCHAR",
        JsonKeysSourceIsVarchar,
        "json_keys requires a VARCHAR JSON column",
    ),
}


def _verify_stream_render_source_type(
    stream_name: str,
    key: str,
    column_name: str,
    election: "StreamRenderElection",
    col_types: "Mapping[str, str]",
) -> None:
    """Enforce one stream render entry's source-type gate.

    Args:
        stream_name: The declaring stream's name, for the error.
        key: The render-map key (bare property or element-schema field name).
        column_name: The resolved after-image column (`prop__<key>` /
            `elem__<key>`) whose declared type is checked.
        election: The elected form.
        col_types: The addressed table's column name -> declared DuckDB type.

    Raises:
        DecimalSourceIsDouble, InstantSourceIsBigint,
            DurationSourceIsInteger, BoolParseSourceIsVarchar,
            JsonKeysSourceIsVarchar: `column_name`'s declared
            type fails the election's source-type gate.
    """
    sql_type = col_types.get(column_name)
    if isinstance(election, PartialElection):
        check_partial_source_type(
            f"render key '{key}' on stream '{stream_name}'", election, sql_type
        )
        return
    expected_type, error_cls, reason = _STREAM_RENDER_SOURCE_GATES[type(election)]
    if sql_type is None or sql_type.upper() != expected_type:
        got = sql_type if sql_type is not None else "no declared type"
        raise error_cls(
            f"render key '{key}' on stream '{stream_name}': {reason} (got {got})"
        )


def _verify_stream_render_key_in_projection(
    stream_name: str, key: str, projected: "frozenset[str]", noun: str
) -> None:
    """Enforce RenderKeyResolves' streaming domain: a render key names a
    member of the stream's own projection.

    Args:
        stream_name: The declaring stream's name.
        key: The render-map key (bare property or element-schema field name).
        projected: The stream's declared projection (`properties` /
            `fields`), as a set.
        noun: 'property' or 'field', for the message.

    Raises:
        RenderKeyResolves: `key` is not a member of `projected`.
    """
    if key not in projected:
        raise RenderKeyResolves(
            f"stream '{stream_name}': render key '{key}' does not name a"
            f" declared {noun} of the stream's projection"
        )


def _validate_kind_stream_render(
    sidecar: "Sidecar", stream: "KindStream", col_types: dict[str, str]
) -> None:
    """Run the streaming render-map business rules for one kind-shaped
    stream's property entries (`property_elections`).

    Args:
        sidecar: The open emit's sidecar.
        stream: The kind-shaped stream declaration.
        col_types: records__<kind>'s column name -> declared DuckDB type.

    Raises:
        RenderKeyResolves: A render key is not a member of `stream.properties`.
        DecimalSourceIsDouble, InstantSourceIsBigint,
            DurationSourceIsInteger, BoolParseSourceIsVarchar,
            JsonKeysSourceIsVarchar: The election's source-type
            gate fails, or a `bool_parse` or `json_keys` names a reference
            property.
    """
    properties = frozenset(stream.properties)
    source_table = f"records__{stream.kind}"
    for key, election in property_elections(stream).items():
        _verify_stream_render_key_in_projection(
            stream.name, key, properties, "property"
        )
        column = f"prop__{key}"
        gate_types = election_gate_types(
            sidecar, source_table, column, election, col_types
        )
        _verify_stream_render_source_type(
            stream.name, key, column, election, gate_types
        )
        if isinstance(election, PartialElection):
            check_partial_source_not_reference(
                f"render key '{key}' on stream '{stream.name}'",
                election,
                sidecar,
                source_table,
                column,
            )


def _validate_membership_stream_render(
    stream: "MembershipStream", col_types: dict[str, str], col_names: "set[str]"
) -> None:
    """Run the streaming render-map business rules for one membership stream.

    Args:
        stream: The membership-shaped stream declaration.
        col_types: The membership table's column name -> declared DuckDB type.
        col_names: The membership table's column names.

    Raises:
        RenderKeyResolves: A render key is not a member of `stream.fields`,
            or names a reference field (outside the typed-election domain —
            reference identity is key election's surface).
        DecimalSourceIsDouble, InstantSourceIsBigint,
            DurationSourceIsInteger, BoolParseSourceIsVarchar,
            JsonKeysSourceIsVarchar: The election's source-type
            gate fails.
    """
    if not stream.render:
        return
    fields = frozenset(stream.fields)
    for key, election in stream.render.items():
        _verify_stream_render_key_in_projection(stream.name, key, fields, "field")
        if f"member__{key}__kind" in col_names:
            raise RenderKeyResolves(
                f"stream '{stream.name}': render key '{key}' names a"
                " reference field; typed elections require a scalar"
                " elem__ column"
            )
        _verify_stream_render_source_type(
            stream.name, key, f"elem__{key}", election, col_types
        )


def _check_stream_render_anchor(
    config: "StreamConfig", anchor: "EffectiveAnchor | None"
) -> None:
    """Enforce TemporalRenderRequiresAnchor's streaming shape.

    A published instant never falls back to raw integers (the explicit-
    election posture) — a stream with a `created_sim_time` field, or a render
    map carrying an `instant` entry, refuses at the eager pass with no
    resolved anchor, before any fold materializes. A config with neither
    requires no anchor, nor does either under the raw count.

    Args:
        config: The validated streaming configuration.
        anchor: The resolved effective anchor, or None.

    Raises:
        TemporalRenderRequiresAnchor: `anchor` is None and a stream sets
            `created_sim_time` or declares an `instant` render entry.
    """
    if anchor is not None:
        return
    for stream in config.streams:
        if isinstance(stream, KindStream) and stream.created_sim_time is not None:
            created = column_elections(stream)[CREATED_COLUMN]
            assert isinstance(created, str), "the creation instant's form is bare"
            if not requires_anchor(created):
                continue
            raise TemporalRenderRequiresAnchor(
                f"created_sim_time on stream '{stream.name}': a wall-clock"
                " creation instant requires a resolved anchor; this emit"
                " declares no runtime calendar and none was supplied"
                f"{rebase_hint(created)}"
            )
    instant_entries = [
        (stream.name, key, election.instant)
        for stream in config.streams
        for key, election in (stream.render or {}).items()
        if isinstance(election, InstantElection) and requires_anchor(election.instant)
    ]
    if instant_entries:
        name, key, render = instant_entries[0]
        raise TemporalRenderRequiresAnchor(
            f"render key '{key}' on stream '{name}': temporal rendering"
            " requires a resolved anchor; this emit declares no runtime"
            f" calendar and none was supplied{rebase_hint(render)}"
        )


def _unformatted_instants(
    sidecar: "Sidecar", stream: "KindStream | MembershipStream"
) -> list[str]:
    """The refusal's lines for one stream: a property or field the sidecar marks
    an instant and the stream's `render` leaves out.

    Args:
        sidecar: The open emit's sidecar view.
        stream: The stream as resolved over this bundle.

    Returns:
        One line per such name, after-image order.
    """
    if isinstance(stream, KindStream):
        noun, prefix, names = "property", "prop__", stream.properties
        columns = sidecar.columns(f"records__{stream.kind}")
    else:
        noun, prefix, names = "field", "elem__", stream.fields
        membership = stream.membership
        columns = sidecar.membership_table(membership.kind, membership.property).columns
    marked = {column.name for column in columns if is_marked_instant(column)}
    return [
        f"stream '{stream.name}' {noun} '{name}': "
        + render_step(name, "timestamp", f"stream '{stream.name}'")
        for name in names
        if f"{prefix}{name}" in marked and name not in (stream.render or {})
    ]


def _listed(names: "tuple[str, ...] | None") -> "list[str] | None":
    """A name-list site's resolved names in the config model's list form.

    Args:
        names: The resolved names, or None when the field is absent.

    Returns:
        `names` as a list; None when `names` is.
    """
    return None if names is None else list(names)


def _present_render_entries(
    sites: BundleTableSites, stream: "KindStream"
) -> "dict[str, StreamRenderElection | TemporalRender] | None":
    """A kind stream's `render` map less its dropped property entries.

    The creation instant's entry is no property's, so it is never dropped: no
    corrupter operation removes that column.

    Args:
        sites: The stream's records table and its present property names.
        stream: The kind-shaped stream declaration.

    Returns:
        The kept entries, `render` map order; None when the field is absent.
    """
    if stream.render is None:
        return None
    dropped = sites.drop(property_elections(stream), "render", ENTRY_DROPPED)
    return {
        key: election for key, election in stream.render.items() if key not in dropped
    }


def _resolve_kind_stream_names(
    sites: BundleTableSites, stream: "KindStream"
) -> "KindStream":
    """One kind stream's column sites as this bundle resolves them (Decision 25).

    On a bundle `corrupt` marked, each name of `properties` the records table
    lacks is omitted from the after-image, each such `only` / `ignore` entry
    contributes no update, and each such `render` / `rename` key's entry is
    dropped (never the creation instant's, `_present_render_entries`): one
    `column_absent_notice` apiece, in that site order. Every
    other name, and every name on an unmarked bundle, is kept, so the
    stream's own checks then raise for it exactly as before.

    Args:
        sites: The stream's records table, its present names in the bare
            spelling the sites use (identity surface names included: no
            operation removes one).
        stream: The kind-shaped stream declaration.

    Returns:
        A copy of `stream` less its dropped names; equal to `stream` when
        none is dropped.
    """
    return stream.model_copy(
        update={
            "properties": _listed(
                sites.drop_names(stream.properties, "properties", OMITTED_FROM_OUTPUT)
            ),
            "only": _listed(
                sites.drop_names(stream.only, "only", CONTRIBUTES_NO_UPDATE)
            ),
            "ignore": _listed(
                sites.drop_names(stream.ignore, "ignore", CONTRIBUTES_NO_UPDATE)
            ),
            "render": _present_render_entries(sites, stream),
            "rename": sites.drop_keys(stream.rename, "rename"),
        }
    )


def _resolve_membership_stream_names(
    sites: BundleTableSites, stream: "MembershipStream"
) -> "MembershipStream":
    """One membership stream's column sites as this bundle resolves them
    (Decision 25).

    On a bundle `corrupt` marked, each name of `fields` the membership table
    lacks is omitted from the after-image, and each such `render` / `rename`
    key's entry is dropped: one `column_absent_notice` apiece, in that site
    order. Every other name, and every name on an unmarked bundle, is kept,
    so the stream's own checks then raise for it exactly as before.

    Args:
        sites: The stream's membership table, its resolvable field names
            and the identity surface names (a `rename` key may name an
            owner surface; no operation removes one).
        stream: The membership-shaped stream declaration.

    Returns:
        A copy of `stream` less its dropped names; equal to `stream` when
        none is dropped.
    """
    return stream.model_copy(
        update={
            "fields": _listed(
                sites.drop_names(stream.fields, "fields", OMITTED_FROM_OUTPUT)
            ),
            "render": sites.drop_keys(stream.render, "render"),
            "rename": sites.drop_keys(stream.rename, "rename"),
        }
    )


def _membership_field_names(col_names: "set[str]") -> frozenset[str]:
    """Every element-schema field a membership table's columns resolve.

    Args:
        col_names: The membership table's sidecar column names.

    Returns:
        Each bare field name `field_resolves` admits: a scalar `elem__<f>`
        or a reference `member__<f>__kind` / `member__<f>__id` pair.
    """
    candidates = {
        name[len("elem__") :] for name in col_names if name.startswith("elem__")
    } | {
        name[len("member__") : -len("__kind")]
        for name in col_names
        if name.startswith("member__") and name.endswith("__kind")
    }
    return frozenset(field for field in candidates if field_resolves(col_names, field))


def _validate_kind_stream(
    sidecar: "Sidecar", stream: "KindStream", notice_sink: "NoticeSink"
) -> "KindStream":
    """Resolve one kind stream's column sites, then run StreamKindResolvable
    through the change-scope gates over the resolved stream.

    Args:
        sidecar: The open emit's sidecar view.
        stream: The kind-shaped stream declaration.
        notice_sink: Receiver for the absent-column notices.

    Returns:
        The stream as resolved (`_resolve_kind_stream_names`).

    Raises:
        ExportError: StreamKindResolvable, StreamPropertyResolvable, or
            StreamPropertySliceOnly (over `properties` or an `only` /
            `ignore` entry) fails. Message leads with the stream name.
        StreamChangeScopeUnresolvable: An `only` / `ignore` entry names no
            prop__ column of the stream's kind.
        RenderKeyResolves: A `render` key is not a member of
            `stream.properties`.
        DecimalSourceIsDouble, InstantSourceIsBigint,
            DurationSourceIsInteger, BoolParseSourceIsVarchar,
            JsonKeysSourceIsVarchar: A `render`
            entry's source-type gate fails.
        TemporalClassUnavailableError: Propagated from the slice_only check.
    """
    kind = stream.kind
    table_name = f"records__{kind}"
    try:
        cols = sidecar.columns(table_name)
    except TableNotFoundError:
        raise ExportError(
            f"stream '{stream.name}': kind '{kind}' has no records__{kind} table"
        ) from None

    sidecar_prop_names = {
        c.name[len("prop__") :] for c in cols if c.name.startswith("prop__")
    }
    stream = _resolve_kind_stream_names(
        BundleTableSites(
            sidecar,
            notice_sink,
            f"stream '{stream.name}'",
            table_name,
            sidecar_prop_names | KEY_SURFACE_NAMES,
        ),
        stream,
    )
    for prop in stream.properties:
        if prop in KEY_SURFACE_NAMES:
            raise StreamPropertyNotAddressable(
                f"stream '{stream.name}': '{prop}' is an identity surface —"
                " declare it in identity, not properties"
            )
        if prop not in sidecar_prop_names:
            raise ExportError(
                f"stream '{stream.name}': property '{prop}'"
                f" has no prop__{prop} column on kind '{kind}'"
            )

    _check_stream_properties_slice_only(sidecar, stream.name, kind, stream.properties)
    _check_stream_change_scope(
        sidecar, stream.name, kind, sidecar_prop_names, stream.only, stream.ignore
    )
    col_types = {c.name: c.type for c in cols}
    _validate_kind_stream_render(sidecar, stream, col_types)
    return stream


def _validate_membership_stream(
    sidecar: "Sidecar", stream: "MembershipStream", notice_sink: "NoticeSink"
) -> "MembershipStream":
    """Resolve one membership stream's column sites, then run
    MembershipResolvable and MembershipFieldResolvable over the resolved
    stream.

    Args:
        sidecar: The open emit's sidecar view.
        stream: The membership-shaped stream declaration.
        notice_sink: Receiver for the absent-column notices.

    Returns:
        The stream as resolved (`_resolve_membership_stream_names`).

    Raises:
        ExportError: MembershipResolvable or MembershipFieldResolvable
            fails. Message leads with the stream name.
        RenderKeyResolves: A `render` key is not a member of `stream.fields`,
            or names a reference field.
        DecimalSourceIsDouble, InstantSourceIsBigint,
            DurationSourceIsInteger, BoolParseSourceIsVarchar,
            JsonKeysSourceIsVarchar: A `render`
            entry's source-type gate fails.
    """
    kind = stream.membership.kind
    property_name = stream.membership.property
    try:
        table = sidecar.membership_table(kind, property_name)
    except TableNotFoundError:
        raise ExportError(
            f"stream '{stream.name}': membership '{kind}.{property_name}'"
            " has no membership table in this emit"
        ) from None

    cols = table.columns
    col_names = {c.name for c in cols}
    stream = _resolve_membership_stream_names(
        BundleTableSites(
            sidecar,
            notice_sink,
            f"stream '{stream.name}'",
            table.name,
            _membership_field_names(col_names) | KEY_SURFACE_NAMES,
        ),
        stream,
    )
    if stream.fields:
        for field in stream.fields:
            if not field_resolves(col_names, field):
                raise ExportError(
                    f"stream '{stream.name}': field '{field}'"
                    " has no elem__/member__ column"
                )

    col_types = {c.name: c.type for c in cols}
    _validate_membership_stream_render(stream, col_types, col_names)
    return stream


def _resolve_published_surfaces(
    stream_name: str,
    elected: "KeySurface",
    declared: "Sequence[KeySurface] | None",
) -> "tuple[KeySurface, ...]":
    """Order one stream's declared identity set into sidecar column order.

    Args:
        stream_name: The declaring stream's name, for the error.
        elected: The stream's gated uniform elected surface.
        declared: The stream's `identity` list, or None for the elected
            surface alone.

    Returns:
        `(elected,)` when `declared` is None; otherwise `declared` restricted
        to sidecar column order (record_id, presentation_id, record_index) —
        a declaration's list order never reaches output.

    Raises:
        StreamIdentityMissingElected: `declared` omits `elected`.
    """
    if declared is None:
        return (elected,)
    published_set = frozenset(declared)
    if elected not in published_set:
        raise StreamIdentityMissingElected(
            f"stream '{stream_name}': identity omits the elected surface"
            f" '{elected}'; a topic must publish its own key"
        )
    return tuple(s for s in _IDENTITY_SURFACE_ORDER if s in published_set)


def resolve_identity_projection(
    sidecar: "Sidecar",
    stream_name: str,
    kind: str,
    declared: "Sequence[KeySurface] | None",
    election: "Election",
) -> IdentityProjection:
    """Resolve and gate one stream's identity projection.

    Runs the election's presentation-claim gate (`check_surface_declared`)
    over every published surface, not only the elected one. The elected
    surface is resolved first (it is the message key), then the declared set
    is validated to contain it.

    Args:
        sidecar: The typed sidecar.
        stream_name: The declaring stream's name, leading every message.
        kind: The stream's records kind — the owner kind for a membership
            stream.
        declared: The stream's `identity` list, or None for the elected
            surface alone.
        election: The resolved cross-mode election view.

    Returns:
        The gated projection, `published` in sidecar column order.

    Raises:
        StreamIdentityMissingElected: `declared` omits the elected surface.
        StreamIdentityUnavailable: presentation_id is published on a kind
            that mints no surrogate.
        ElectionPresentationUndeclared: presentation_id is published on a
            kind with no presentation_keys claim.
    """
    elected = election.surface_for(kind)
    published = _resolve_published_surfaces(stream_name, elected, declared)

    if "presentation_id" in published and not has_presentation_id(sidecar, kind):
        raise StreamIdentityUnavailable(
            f"stream '{stream_name}': the kind '{kind}' mints no presentation_id"
        )

    for surface in published:
        check_surface_declared(
            sidecar,
            kind,
            surface,
            f"stream '{stream_name}': identity surface '{surface}'",
        )

    return IdentityProjection(elected=elected, published=published)


def resolve_stream_identities(
    sidecar: "Sidecar",
    election: "Election",
    config: "StreamConfig",
) -> dict[str, IdentityProjection]:
    """Resolve and gate every declared stream's identity projection.

    A pure function of (sidecar, election, config) — called by the engine's
    own eager validation pass and again by the driver's Debezium value-schema
    builder; both computations are the same pure function, so they cannot
    disagree (the shared recompute-not-thread posture).

    Args:
        sidecar: The open emit's sidecar view.
        election: The resolved election.
        config: The validated streaming configuration.

    Returns:
        Declaring stream name -> the stream's gated identity projection.

    Raises:
        StreamIdentityMissingElected: A stream's declared `identity` omits
            its elected surface.
        StreamIdentityUnavailable: A stream publishes presentation_id on a
            kind that mints no surrogate.
        ElectionPresentationUndeclared: A stream publishes presentation_id
            on a kind with no presentation_keys claim.
    """
    identities: dict[str, IdentityProjection] = {}
    for stream in config.streams:
        kind = stream.kind if isinstance(stream, KindStream) else stream.membership.kind
        identities[stream.name] = resolve_identity_projection(
            sidecar, stream.name, kind, stream.identity, election
        )
    return identities


_KeyedSurface = Literal["record_index", "presentation_id"]
"""An identity surface the streaming identity index renders (never record_id)."""

_CELL_PREFIX = "_cell__"
"""A kind stream's own identity cell column: `_cell__<surface>`, carried on the
stream query beside the fold's columns and never published. The creation
instant's cell is not prefixed (`_cell_column`)."""

_TEXT_PREFIX = "_text__"
"""A stream query's companion column: `_text__<column>`, after the fold's
columns, holding the text the column's wire type cannot carry."""


@dataclass(frozen=True)
class StreamIdentity:
    """Every identity rendering a resolved stream set needs, built once
    before the first event.

    Attributes:
        keys: For each (kind, non-record_id surface) the streams render, the
            record_id -> key map of the translated order, each key in the
            surface's wire type: each record's least key
            (`least_key_relation_sql` over the end-of-tape relation; None when
            every key of the record is NULL, so a reference to it streams
            null), then each recorded orphan key of the kind in that surface
            (`build_orphan_key_relation_sql`) whose record_id names no record.
            A lookup that misses renders the raw record_id, a string (step 4:
            a stream can carry the id whatever its field's type).
    """

    keys: "Mapping[tuple[str, str], Mapping[str, WireValue]]"


def _add_keyed_surfaces(
    pairs: "set[tuple[str, _KeyedSurface]]",
    kind: str,
    surfaces: "Sequence[KeySurface]",
) -> None:
    """Record every non-record_id surface of `surfaces` on `kind`.

    Args:
        pairs: The accumulating (kind, surface) set.
        kind: The rendered kind.
        surfaces: The surfaces it renders in.
    """
    for surface in surfaces:
        if surface != "record_id":
            pairs.add((kind, surface))


def _add_target_surfaces(
    pairs: "set[tuple[str, _KeyedSurface]]",
    election: "Election",
    target_kinds: "Sequence[str]",
    known_kinds: frozenset[str],
) -> None:
    """Record each reference target kind's elected surface.

    A target with no records table carries no election and renders its id
    verbatim, so it is skipped.

    Args:
        pairs: The accumulating (kind, surface) set.
        election: The resolved election.
        target_kinds: A reference's declared target kinds.
        known_kinds: Every kind with a declared records table in the emit.
    """
    for target in target_kinds:
        if target in known_kinds:
            _add_keyed_surfaces(pairs, target, (election.surface_for(target),))


def _stream_identity_pairs(
    sidecar: "Sidecar", resolution: "StreamResolution"
) -> "list[tuple[str, _KeyedSurface]]":
    """Every (kind, non-record_id surface) the resolved streams render.

    Static over `resolution`: a kind stream's published identity surfaces
    (the elected one included), each fixed reference's target and each
    any-kind reference's declared targets in their elected surfaces; a
    membership stream's owner identity surfaces and each selected field's
    `member__<f>__kind` declared targets (`references_kinds`) in their
    elected surfaces.

    Args:
        sidecar: The open emit's sidecar.
        resolution: The pair's own eager-pass result.

    Returns:
        The pairs, sorted.
    """
    known_kinds = frozenset(sidecar.record_kinds())
    election = resolution.election
    pairs: set[tuple[str, _KeyedSurface]] = set()
    for stream in resolution.streams:
        published = resolution.identity_by_stream[stream.name].published
        if isinstance(stream, KindStream):
            kind = stream.kind
            _add_keyed_surfaces(pairs, kind, published)
            targets = kind_reference_targets(
                sidecar, kind, stream.properties, known_kinds
            )
            _add_target_surfaces(pairs, election, tuple(targets.values()), known_kinds)
            for prop in kind_any_kind_references(sidecar, kind, stream.properties):
                column = sidecar.column(
                    f"{RECORDS_TABLE_PREFIX}{kind}", f"{PROP_PREFIX}{prop}"
                )
                _add_target_surfaces(
                    pairs, election, column.references_kinds or (), known_kinds
                )
            continue
        owner_kind = stream.membership.kind
        _add_keyed_surfaces(pairs, owner_kind, published)
        table = sidecar.membership_table(owner_kind, stream.membership.property)
        columns = {column.name: column for column in table.columns}
        for field in stream.fields:
            kind_column = columns.get(f"member__{field}__kind")
            if kind_column is not None and kind_column.references_kinds is not None:
                _add_target_surfaces(
                    pairs, election, kind_column.references_kinds, known_kinds
                )
    return sorted(pairs)


def _identity_index_sql(
    sidecar: "Sidecar", fork_path: str, kind: str, surface: _KeyedSurface
) -> str:
    """The relation one kind's identity index is read from.

    Each record's least key, then each recorded orphan key whose record_id
    names no record (`build_elected_identity_index`). An id it does not hold is
    one no step of the translated order resolves.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        kind: The records kind.
        surface: 'record_index' or 'presentation_id'.

    Returns:
        A SELECT of `record_id` and `key`, the key in the surface's wire type.

    Raises:
        SidecarStructureError: The marker's orphan keys are malformed, or the
            surface's declared type is not a type name.
    """
    least_sql = least_key_relation_sql(
        _identity_relation_end_sql(sidecar, fork_path, kind, surface), surface
    )
    wire = wire_type_for_surface(sidecar, kind, surface)
    least_key = typed_cell_sql(f'CAST("_least"."{surface}" AS VARCHAR)', wire)
    sql = (
        f'SELECT "_least"."record_id" AS "record_id", {least_key} AS "key"'
        f' FROM ({least_sql}) AS "_least"'
    )
    orphan_sql = build_orphan_key_relation_sql(sidecar, kind, surface)
    if orphan_sql is None:
        return sql
    orphan_key = typed_cell_sql(f'CAST("_orphan"."{surface}" AS VARCHAR)', wire)
    return (
        f'{sql} UNION ALL SELECT "_orphan"."record_id", {orphan_key}'
        f' FROM ({orphan_sql}) AS "_orphan"'
        f' WHERE NOT EXISTS (SELECT 1 FROM ({least_sql}) AS "_rec"'
        ' WHERE "_rec"."record_id" = "_orphan"."record_id")'
    )


def build_elected_identity_index(
    emit: "Emit",
    fork_path: str,
    kind: str,
    surface: _KeyedSurface,
) -> "dict[str, WireValue]":
    """record_id -> one kind's surface value, in the translated order.

    Each record's least key over the end-of-tape identity relation
    (`least_key_relation_sql`; None for a record whose every key is NULL, so
    a reference to it streams null, as base's edge render answers), then
    each orphan key a corrupt run recorded for the kind in `surface`
    (`build_orphan_key_relation_sql`) whose record_id names no record. Every
    value is in the surface's wire type (`wire_type_for_surface`), as the
    render seam reads a records cell. Runs no guard.

    Args:
        emit: The open emit.
        fork_path: The sole branch, from `require_single_branch`.
        kind: The records kind.
        surface: 'record_index' or 'presentation_id'.

    Returns:
        The identity map; None is a NULL least key.

    Raises:
        RunDatabaseError: The query fails.
        SidecarStructureError: The marker's orphan keys are malformed, or the
            surface's declared type is not a type name.
    """
    sidecar = emit.sidecar
    wire = wire_type_for_surface(sidecar, kind, surface)
    return {
        str(row[0]): encode_wire_value(row[1], None, wire)
        for row in emit.query(
            _identity_index_sql(sidecar, fork_path, kind, surface), ()
        )
    }


def build_stream_identity(
    emit: "Emit",
    resolution: "StreamResolution",
    notice_sink: "NoticeSink",
) -> StreamIdentity:
    """The streaming pre-pass: guard and build every identity index.

    Collects, statically from `resolution`, every (kind, surface) with a
    non-record_id surface that any resolved stream renders: a kind stream's
    elected and published identity surfaces, each fixed or any-kind
    reference's target kinds' surfaces, each membership stream's owner and
    member-field kinds' surfaces. For each, in sorted order, runs
    `check_elected_key_unique` over the kind's end-of-tape DISTINCT relation
    (notice on a marked bundle, raise on an unmarked one), then builds its
    index. Then reports each key a stream's `json_keys` election names and no
    value of the emit has (`emit_unseen_json_keys`), refuses an unmarked
    bundle's value an election cannot publish (`_refuse_unpublishable_values`), and
    reports each field whose events carry a value as text
    (`deliver_text_carried_values`). Runs SQL, so it is never part of the sidecar-only
    open.

    Args:
        emit: The open emit.
        resolution: The pair's own eager-pass result.
        notice_sink: Receiver for the `elected-key-duplicate` notices, then
            the `json-key-unseen` ones, then the `stream-value-sent-as-text`
            ones.

    Returns:
        The identity every resolved iterator renders through.

    Raises:
        ElectedKeyDuplicate: As the guard, before any event is produced.
        DurationNotWhole, BoolTextUnmatched: As `_refuse_unpublishable_values`,
            likewise.
        RunDatabaseError: A query fails.
    """
    sidecar = emit.sidecar
    fork_path = resolution.fork_path
    keys: dict[tuple[str, str], dict[str, WireValue]] = {}
    for kind, surface in _stream_identity_pairs(sidecar, resolution):
        check_elected_key_unique(
            emit,
            _identity_relation_end_sql(sidecar, fork_path, kind, surface),
            kind,
            surface,
            f"kind '{kind}'",
            notice_sink,
        )
        keys[(kind, surface)] = build_elected_identity_index(
            emit, fork_path, kind, surface
        )
    emit_unseen_json_keys(
        emit,
        [
            read
            for stream in resolution.streams
            for read in _stream_json_keys_reads(sidecar, stream)
        ],
        notice_sink,
    )
    _refuse_unpublishable_values(emit, resolution)
    deliver_text_carried_values(emit, resolution, notice_sink)
    return StreamIdentity(keys=keys)


def _stream_json_keys_reads(
    sidecar: "Sidecar", stream: "KindStream | MembershipStream"
) -> list[JsonKeysRead]:
    """One stream's properties or fields published under `json_keys`.

    Args:
        sidecar: The open emit's sidecar.
        stream: The resolved stream.

    Returns:
        The reads, `render` map order; empty when the stream has none.
    """
    if stream.render is None:
        return []
    if isinstance(stream, KindStream):
        source_table = f"{RECORDS_TABLE_PREFIX}{stream.kind}"
    else:
        ref = stream.membership
        source_table = sidecar.membership_table(ref.kind, ref.property).name
    return render_map_reads(
        sidecar, stream.name, source_table, column_elections(stream).items()
    )


def _translated_key(
    identity: StreamIdentity,
    kind: str,
    surface: "KeySurface",
    record_id: str,
    wire: WireType,
) -> "WireValue":
    """One id rendered through its kind's identity index.

    Args:
        identity: The prebuilt stream identity.
        kind: The kind the id names.
        surface: That kind's surface.
        record_id: The raw id.
        wire: The field's wire type.

    Returns:
        The id under `record_id`; else its index entry (None for a record
        whose every key is NULL), as text in a string field, whose declared
        kinds may elect surfaces of different types; else (a miss, or a
        pair no stream declares, such as a kind outside a column's declared
        targets) the raw id, a string whatever the field's type.
    """
    if surface == "record_id":
        return record_id
    key = identity.keys.get((kind, surface), {}).get(record_id, record_id)
    return wire_value_text(key) if wire.json == "string" else key


def _indexed_identity_values(
    record_id: str,
    published: "Sequence[KeySurface]",
    kind: str,
    identity: StreamIdentity,
    wires: "Mapping[str, WireType]",
) -> "dict[str, WireValue]":
    """A membership row's owner value for every published identity surface,
    through the identity index.

    Args:
        record_id: The owner's record_id.
        published: The stream's published surfaces, sidecar column order.
        kind: The owner kind.
        identity: The prebuilt stream identity.
        wires: Each published surface's wire type (`_entry_wires`).

    Returns:
        Every published surface's value for this row.
    """
    return {
        surface: _translated_key(identity, kind, surface, record_id, wires[surface])
        for surface in published
    }


def _cell_column(column: str) -> str:
    """The stream query's column carrying a row's own `column` cell.

    An identity surface's is prefixed, since the fold may carry the surface
    itself. The creation instant keeps its own name, which no event fold
    carries and the seek's state-at row also gives it.
    """
    return column if column == CREATED_COLUMN else f"{_CELL_PREFIX}{column}"


def _cell_surfaces(published: "Sequence[KeySurface]") -> "tuple[_KeyedSurface, ...]":
    """A kind stream's published surfaces read from the row's own cells."""
    return tuple(surface for surface in published if surface != "record_id")


def _carried_identity(published: "Sequence[KeySurface]") -> tuple[str, ...]:
    """The record identity a kind stream's fold carries: `record_index` when
    the stream publishes it, so a copy's own cell rides (and ranks with)
    the after-image as `presentation_id` already does."""
    return ("record_index",) if "record_index" in published else ()


def _cells_select_sql(row_alias: str, columns: "Sequence[str]") -> str:
    """The select-list items reading a records row's own cells as VARCHAR.

    Args:
        row_alias: What qualifies each column, its dot included; "" for none.
        columns: The records columns to project.

    Returns:
        One `CAST(... AS VARCHAR) AS "<_cell_column>"` per column.
    """
    return ", ".join(
        f'CAST({row_alias}"{column}" AS VARCHAR) AS "{_cell_column(column)}"'
        for column in columns
    )


def _records_cells_sql(fork_path: str, kind: str, columns: "Sequence[str]") -> str:
    """Each records row's own cells, keyed by record_id.

    For a kind whose records table repeats no record_id, so the join on
    record_id meets one row.

    Args:
        fork_path: The sole branch.
        kind: The records kind.
        columns: The cells to project.

    Returns:
        A SELECT of record_id and one VARCHAR `_cell_column` per column.
    """
    cells = _cells_select_sql("", columns)
    return (
        f'SELECT "record_id", {cells} FROM "{RECORDS_TABLE_PREFIX}{kind}"'
        f' WHERE "fork_path" = {sql_literal(fork_path)}'
    )


def _copy_cells_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    record_identity: tuple[str, ...],
    surfaces: "Sequence[_KeyedSurface]",
) -> str:
    """Each copy's own identity cells, keyed by (record_id, copy_rank).

    The copy rank (`build_copy_rank_sql`, over the same properties and
    carried identity as the copy-ranked fold) joined to its records row on
    the row ordinal. Copies sharing a rank agree on every ranked column, the
    identity cells included, so DISTINCT leaves one row per key.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        kind: The records kind.
        properties: The copy-ranked fold's property set.
        record_identity: The fold's carried identity.
        surfaces: The cells to project.

    Returns:
        A SELECT of record_id, copy_rank and one `_cell__<surface>` VARCHAR
        per surface.
    """
    rank_sql = build_copy_rank_sql(
        sidecar, fork_path, kind, properties, record_identity
    )
    rows_sql = build_records_row_ordinal_sql(sidecar, fork_path, kind, {})
    cells = _cells_select_sql('"_row".', surfaces)
    return (
        f'SELECT DISTINCT "_rank"."record_id", "_rank"."{COPY_RANK_COLUMN}", {cells}'
        f' FROM ({rank_sql}) AS "_rank" JOIN ({rows_sql}) AS "_row"'
        ' ON "_row"."record_id" = "_rank"."record_id"'
        f' AND "_row"."{ROW_ORDINAL_COLUMN}" = "_rank"."{ROW_ORDINAL_COLUMN}"'
    )


def _row_cells_sql(
    sidecar: "Sidecar", fork_path: str, kind: str, columns: "Sequence[str]"
) -> str:
    """Each records row's own cells, keyed by (record_id, row_ordinal).

    For a repeating kind whose stream publishes the creation instant: copies
    sharing a copy rank may differ in that cell, which the rank does not read,
    so only the row ordinal names one copy.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        kind: The records kind.
        columns: The cells to project.

    Returns:
        A SELECT of record_id, row_ordinal and one VARCHAR `_cell_column` per
        column.
    """
    rows_sql = build_records_row_ordinal_sql(sidecar, fork_path, kind, {})
    cells = _cells_select_sql('"_row".', columns)
    return (
        f'SELECT "_row"."record_id", "_row"."{ROW_ORDINAL_COLUMN}", {cells}'
        f' FROM ({rows_sql}) AS "_row"'
    )


def _with_records_cells(
    fold: "_StreamFold",
    cells_sql: str,
    join_columns: "Sequence[str]",
    columns: "Sequence[str]",
) -> "_StreamFold":
    """A kind stream's fold with each event row's own records cells appended.

    A LEFT JOIN on `join_columns` that meets exactly one cells row per fold
    row, so it neither drops nor fans out an event; the cells follow the
    fold's columns and never enter the order key. An identity cell reaches the
    after-image only through `_cell_identity_values`; the creation instant is
    payload, read by its column name.

    Args:
        fold: The stream's fold.
        cells_sql: `_records_cells_sql`, `_copy_cells_sql` or
            `_row_cells_sql`.
        join_columns: The cells relation's key columns.
        columns: The cells to append.

    Returns:
        The fold with the cell columns appended to its SQL and column names.
    """
    names = [_cell_column(column) for column in columns]
    cells = ", ".join(f'"_cell"."{name}"' for name in names)
    on = " AND ".join(f'"_cell"."{col}" = "_ev"."{col}"' for col in join_columns)
    return replace(
        fold,
        sql=(
            f'SELECT "_ev".*, {cells} FROM ({fold.sql}) AS "_ev"'
            f' LEFT JOIN ({cells_sql}) AS "_cell" ON {on}'
        ),
        col_names=[*fold.col_names, *names],
    )


def _entry_wires(
    output_columns: "Sequence[OutputEntry]",
    source_kind: 'Literal["identity", "payload"]',
) -> dict[str, WireType]:
    """The wire types of a stream's identity or payload entries, by source.

    Args:
        output_columns: The stream's resolved OutputEntry list.
        source_kind: Which entries.

    Returns:
        Surface name or fold column name -> wire type, entry order.
    """
    return {
        entry.source: entry.wire
        for entry in output_columns
        if entry.source_kind == source_kind
    }


@dataclass(frozen=True)
class _WireCell:
    """Where one published value sits in a rendered row, and its wire type."""

    index: int
    """The column's index in the row."""
    text_index: int | None
    """Its companion column's index (`_sent_as_text_sql`), or None when it has
    none."""
    wire: WireType
    """The column's wire type."""


def _read_wire_cell(row: tuple[object, ...], cell: _WireCell) -> "WireValue":
    """One rendered row's value of one published column.

    Args:
        row: The stream query row.
        cell: The column's place and wire type.

    Returns:
        The encoded value; the cell itself when the seam passed it as it is
        (text, a reference's raw id, a membership's typed join_index).
    """
    value = row[cell.index]
    if cell.wire.read_as is None:
        return cast("WireValue", value)
    text = None if cell.text_index is None else row[cell.text_index]
    return encode_wire_value(value, cast("str | None", text), cell.wire)


def _cell_identity_values(
    row: tuple[object, ...],
    record_id: str,
    published: "Sequence[KeySurface]",
    cells: "Mapping[str, _WireCell]",
) -> "dict[str, WireValue]":
    """A kind stream row's value for every published identity surface: the
    row's own records cells.

    Args:
        row: The stream query row.
        record_id: The row's own record_id.
        published: The stream's published surfaces, sidecar column order.
        cells: Each non-record_id published surface's cell in `row`.

    Returns:
        `record_id` verbatim under record_id; else the row's own cell in its
        wire type, None when the cell is NULL.
    """
    return {
        surface: record_id
        if surface == "record_id"
        else _read_wire_cell(row, cells[surface])
        for surface in published
    }


def _apply_output_columns(
    after: "dict[str, WireValue] | None",
    output_columns: "Sequence[OutputEntry]",
    identity_values: "Mapping[str, WireValue]",
) -> "dict[str, WireValue] | None":
    """Rekey a raw after-image dict to its resolved output keys.

    The per-row analog of `presentation.resolve_stream_output_columns` /
    `resolve_membership_output_columns`: the naming authority's one consumer
    at render time. Every identity entry's value comes from
    `identity_values`, keyed by surface name — never from the raw after-image
    dict, and never from a `ref_index__` column (the election's standing
    rule). Every payload entry's value is read verbatim off the raw dict by
    its fold column name; a kind cell the stream does not publish stays there.

    Args:
        after: The raw after-image dict, keyed by fold column name
            (`_build_after_image`), its references translated, or None on a
            delete.
        output_columns: The resolved OutputEntry list.
        identity_values: This row's rendered value for every published
            identity surface (`_cell_identity_values` /
            `_indexed_identity_values`).

    Returns:
        The output-keyed after-image, or None when `after` is None.
    """
    if after is None:
        return None
    return {
        entry.output_key: identity_values[entry.source]
        if entry.source_kind == "identity"
        else after[entry.source]
        for entry in output_columns
    }


def _apply_kind_vocabulary_to_member_fields(
    after: "dict[str, WireValue]",
    reference_fields: frozenset[str],
    kind_vocabulary: "Mapping[str, str]",
) -> "dict[str, WireValue]":
    """Map every reference field's member__<f>__kind value through the vocabulary.

    Applied before output-key renaming (the value-election attach point),
    so `apply_kind_vocabulary`'s identity fall-through sees the raw kind
    name. `rename` and `kind_labels` therefore never interact.

    Args:
        after: The after-image dict (post reference translation), keyed by fold
            column names.
        reference_fields: The stream's selected reference-valued field names.
        kind_vocabulary: The resolved config-level kind -> label mapping.

    Returns:
        `after` with every reference field's `member__<f>__kind` entry
        mapped through `apply_kind_vocabulary`; unchanged when
        `reference_fields` is empty.
    """
    if not reference_fields:
        return after
    result = dict(after)
    for field in reference_fields:
        kind_col = f"member__{field}__kind"
        value = result.get(kind_col)
        if value is not None:
            result[kind_col] = apply_kind_vocabulary(str(value), kind_vocabulary)
    return result


def _translate_reference_columns(
    after: "dict[str, WireValue] | None",
    reference_targets: dict[str, str],
    election: "Election",
    identity: StreamIdentity,
    wires: "Mapping[str, WireType]",
) -> "dict[str, WireValue] | None":
    """Translate every reference-valued after-image entry to its target's surface.

    Args:
        after: The after-image dict, or None.
        reference_targets: `prop__<p>` bare property name -> target kind, for
            the stream's selected reference properties.
        election: The resolved election.
        identity: The prebuilt stream identity (`_translated_key`).
        wires: The payload entries' wire types by fold column.

    Returns:
        `after` with every reference-valued entry translated; None unchanged;
        `after` unchanged when `reference_targets` is empty. A NULL reference
        value is never translated (stays NULL).
    """
    if after is None or not reference_targets:
        return after
    result = dict(after)
    for prop, target_kind in reference_targets.items():
        column = f"prop__{prop}"
        raw_value = result.get(column)
        if raw_value is not None:
            result[column] = _translated_key(
                identity,
                target_kind,
                election.surface_for(target_kind),
                str(raw_value),
                wires[column],
            )
    return result


def _translate_any_kind_references(
    after: "dict[str, WireValue] | None",
    any_kind_references: "Sequence[str]",
    known_kinds: frozenset[str],
    election: "Election",
    kind_vocabulary: "Mapping[str, str]",
    identity: StreamIdentity,
    wires: "Mapping[str, WireType]",
) -> "dict[str, WireValue] | None":
    """Translate every any-kind `<p>` / `<p>_kind` pair of one after-image.

    The target kind varies per row: `prop__<p>` is rendered in the elected
    surface of the kind `ref_kind__<p>` names when both are non-null (a kind
    with no records table, or an id with no identity-index entry, renders
    verbatim — a defect surfaces, never masked; `_translated_key`).
    `ref_kind__<p>` is then
    mapped through the config-level kind vocabulary (identity fall-through;
    a per-stream `kind_label` never applies).

    Args:
        after: The after-image dict, keyed by fold column names, or None.
        any_kind_references: The stream's selected any-kind property names.
        known_kinds: Every kind with a declared records table in the emit.
        election: The resolved election.
        kind_vocabulary: The resolved config-level kind -> label mapping.
        identity: The prebuilt stream identity.
        wires: The payload entries' wire types by fold column.

    Returns:
        `after` with every pair translated; None unchanged; `after`
        unchanged when `any_kind_references` is empty.
    """
    if after is None or not any_kind_references:
        return after
    result = dict(after)
    for prop in any_kind_references:
        id_col = f"{PROP_PREFIX}{prop}"
        kind_col = f"{REF_KIND_PREFIX}{prop}"
        raw_id = result[id_col]
        target_kind = result[kind_col]
        if raw_id is None or target_kind is None:
            continue
        if str(target_kind) in known_kinds:
            result[id_col] = _translated_key(
                identity,
                str(target_kind),
                election.surface_for(str(target_kind)),
                str(raw_id),
                wires[id_col],
            )
        result[kind_col] = apply_kind_vocabulary(str(target_kind), kind_vocabulary)
    return result


def _translate_membership_member_fields(
    after: "dict[str, WireValue]",
    reference_fields: frozenset[str],
    election: "Election",
    identity: StreamIdentity,
    known_kinds: frozenset[str],
    wires: "Mapping[str, WireType]",
) -> "dict[str, WireValue]":
    """Translate every membership reference field to its member row's kind's surface.

    The target kind varies per row: it is read from the sibling
    `member__<f>__kind` entry the same after-image already carries (the
    junction-member analog of `_translate_reference_columns`).

    Args:
        after: The after-image dict.
        reference_fields: The stream's selected reference-valued field names.
        election: The resolved election.
        identity: The prebuilt stream identity.
        known_kinds: Every kind with a declared records table in the emit; a
            member kind outside it renders its id verbatim.
        wires: The payload entries' wire types by fold column.

    Returns:
        `after` with every reference field's `member__<f>__id` entry
        translated; unchanged when `reference_fields` is empty.
    """
    if not reference_fields:
        return after
    result = dict(after)
    for field in reference_fields:
        kind_col = f"member__{field}__kind"
        id_col = f"member__{field}__id"
        target_kind = result.get(kind_col)
        raw_id = result.get(id_col)
        if target_kind is not None and raw_id is not None:
            if str(target_kind) in known_kinds:
                result[id_col] = _translated_key(
                    identity,
                    str(target_kind),
                    election.surface_for(str(target_kind)),
                    str(raw_id),
                    wires[id_col],
                )
    return result


def _validate_stream_naming(
    sidecar: "Sidecar",
    streams: "Sequence[KindStream | MembershipStream]",
    identity_by_stream: dict[str, IdentityProjection],
    election: "Election",
) -> None:
    """Run the naming eager gates (StreamRenameUnresolvable,
    StreamKindFieldRequired, StreamOutputNameCollision) over every declared stream.

    Recomputes each stream's output-column resolution — a pure function of
    (sidecar, stream, identity, election) — purely for its gate side effects; the
    result is discarded here and recomputed again at render time (the
    `resolve_stream_identities` recompute-not-thread posture, extended to
    naming).

    Args:
        sidecar: The open emit's sidecar view.
        streams: Every declared stream, as resolved.
        identity_by_stream: Every stream's gated identity projection.
        election: The resolved key election.

    Raises:
        StreamRenameUnresolvable: A rename key names no selected property /
            field of its stream, or an unpublished surface, or its
            `{id, kind}` entry no reference pair. Message leads with the
            stream name.
        StreamKindFieldRequired: A rename drops the kind field of a reference
            that may name more than one kind. Message leads with the stream
            name.
        StreamOutputNameCollision: Two of a stream's output keys collide, or
            one collides with a reserved name. Message leads with the
            stream name.
    """
    for stream in streams:
        identity = identity_by_stream[stream.name]
        try:
            if isinstance(stream, KindStream):
                resolve_stream_output_columns(
                    sidecar,
                    stream.kind,
                    stream.properties,
                    stream.rename,
                    identity,
                    stream.created_sim_time,
                    column_elections(stream),
                    election,
                )
            else:
                resolve_membership_output_columns(
                    sidecar,
                    stream.membership,
                    stream.fields,
                    stream.rename,
                    identity,
                    column_elections(stream),
                    election,
                )
        except (
            StreamRenameUnresolvable,
            StreamKindFieldRequired,
            StreamOutputNameCollision,
        ) as exc:
            raise type(exc)(f"stream '{stream.name}': {exc}") from exc


@dataclass(frozen=True)
class StreamResolution:
    """The eager business-rule pass's resolved outputs for one (emit, config).

    Produced by resolve_streams; consumed by the engine's resolved iterators
    and by the playback seam's head and render. A pure function of
    (emit sidecar, config): the pass reads no emit rows — two resolutions of
    one pair are equal.
    """

    fork_path: str
    """The resolved single branch's fork_path."""
    streams: "tuple[KindStream | MembershipStream, ...]"
    """Every declared stream as this bundle resolves it, declaration order:
    on a bundle `corrupt` marked, less the names its tables lack (Decision
    25); otherwise equal to the declarations. Every reader of a stream's
    projection, change scope, render or rename reads these, never the
    config's."""
    election: "Election"
    """The resolved message-key election."""
    identity_by_stream: "Mapping[str, IdentityProjection]"
    """Every stream's gated identity projection, by stream name."""
    kind_vocabulary: "Mapping[str, str]"
    """The resolved config-level kind -> label map."""
    selection_by_stream: "Mapping[str, StreamSelection | None]"
    """Every stream's resolved selection (its selection-spine SELECT —
    record_id over the subject kind, owner kind for a membership stream —
    and a membership stream's kept membership rows, composed by the engine
    as semi-joins; a kind stream's checked `state`, which its fold
    classifies against); None when the stream declares neither `where` nor
    `state`."""


def resolve_streams(
    emit: "Emit",
    config: "StreamConfig",
    anchor: "EffectiveAnchor | None",
    notice_sink: "NoticeSink",
) -> StreamResolution:
    """Run the eager business-rule validation pass over every declared stream.

    Pins the session zone to the anchor's when one resolves, as every
    table-mode invocation does: a zoned value prints in it, a `where` element
    without an offset is read in it, and the temporal renderer's grain
    truncation reads its wall clock. Then checks the single-branch guard, then
    each stream's rules, in declaration order: kind-shaped streams run
    StreamKindResolvable / StreamPropertyResolvable / StreamPropertySliceOnly /
    StreamPropertyNotAddressable / StreamChangeScopeUnresolvable (`only` /
    `ignore`);
    membership-shaped streams run MembershipResolvable /
    MembershipFieldResolvable, each over the stream as this bundle resolves
    its column sites (on a bundle `corrupt` marked, a `properties` / `fields`
    name its table lacks is omitted from the after-image, an `only` /
    `ignore` entry contributes no update, and a `render` / `rename` entry is
    dropped, one `column_absent_notice` apiece through `notice_sink`); then
    every stream resolves its row selection
    (`resolve_stream_selection`, the `StreamWhere*` gates, the shared value
    check (`PredicateValue*` errors)) to its spine's SQL, reading
    no rows. Then refuses every marked instant a stream sends without a format,
    all streams' at once (`_unformatted_instants`), resolves the election
    and runs the identity-projection gates over every published surface
    (`resolve_stream_identities`), the naming gates
    (`_validate_stream_naming`), and the kind-vocabulary gates
    (`resolve_stream_kind_vocabulary`).

    Args:
        emit: The open emit (reader + connection).
        config: The validated streaming configuration.
        anchor: The resolved effective anchor, or None — the input of the
            published-instant gate (`_check_stream_render_anchor`) and the
            session-zone pin's; None leaves the session's zone. The same
            anchor the resolved streams are later iterated under.
        notice_sink: The caller-supplied sink the absent-column notices flow
            through.

    Returns:
        The StreamResolution the pass resolves.

    Raises:
        ExportError: The single-branch guard fails, or any per-stream business
            rule fails — message leading with the offending stream's name.
        TemporalClassUnavailableError: Propagated from the slice_only check.
        StreamWhereNotConstant, StreamWhereColumnUnresolved,
            PredicateValueUncastable, PredicateValueOutsideDomain,
            PredicateSelectsNothing: A stream's `where` resolution fails.
        StreamChangeScopeUnresolvable: A stream's `only` / `ignore` entry
            names no prop__ column of the stream's kind.
        StreamPropertyNotAddressable: A kind-shaped stream's `properties`
            names an identity surface.
        ElectionKindUnknown: A `keys` entry names no declared records kind.
        ElectionPresentationUndeclared: A kind elects or a stream publishes
            presentation_id without a presentation_keys claim.
        StreamIdentityMissingElected: A stream's declared `identity` omits
            its elected surface.
        StreamIdentityUnavailable: A stream publishes presentation_id on a
            kind that mints no surrogate.
        StreamRenameUnresolvable: A stream's rename key names no selected
            property / field, or its `{id, kind}` entry no reference pair.
        StreamKindFieldRequired: A stream's rename drops the kind field of a
            reference that may name more than one kind.
        StreamOutputNameCollision: Two of a stream's output keys collide, or
            one collides with a reserved name.
        StreamKindLabelUnknown: A `kind_labels` key names no sidecar kind.
        StreamKindLabelCollision: A label or a per-stream `kind_label`
            equals a different kind's rendered name.
        TemporalRenderRequiresAnchor: No anchor resolved, and a stream sets
            `created_sim_time` or declares an `instant` render entry.
        InstantFormatMissing: A stream publishes a property or field the
            sidecar marks an instant with no `render` entry.
    """
    if anchor is not None:
        pin_session_timezone(emit, anchor)
    sidecar = emit.sidecar
    fork_path = require_single_branch(sidecar)
    _check_stream_render_anchor(config, anchor)
    unformatted: list[str] = []
    streams: list[KindStream | MembershipStream] = []
    selection_by_stream: dict[str, StreamSelection | None] = {}
    for stream in config.streams:
        if isinstance(stream, KindStream):
            streams.append(_validate_kind_stream(sidecar, stream, notice_sink))
        else:
            streams.append(_validate_membership_stream(sidecar, stream, notice_sink))
        selection_by_stream[stream.name] = resolve_stream_selection(
            sidecar, fork_path, stream, notice_sink
        )
        unformatted += _unformatted_instants(sidecar, streams[-1])
    refuse_missing_formats(unformatted, dated=anchor is not None)
    election = resolve_election(sidecar, config.keys)
    identity_by_stream = resolve_stream_identities(sidecar, election, config)
    _validate_stream_naming(sidecar, streams, identity_by_stream, election)
    kind_vocabulary = resolve_stream_kind_vocabulary(config, sidecar)
    return StreamResolution(
        fork_path=fork_path,
        streams=tuple(streams),
        election=election,
        identity_by_stream=identity_by_stream,
        kind_vocabulary=kind_vocabulary,
        selection_by_stream=selection_by_stream,
    )


def _kind_audited_property_names(sidecar: "Sidecar", kind: str) -> frozenset[str]:
    """Every audited (tracked- or constant-class) property name on kind's
    records table.

    The default change-scope set for a kind-shaped stream's fold (design doc
    § Change scope): every `prop__` column minus the slice_only
    population — history-untracked, contributing no change points, so
    excluding it leaves the narrowed default's event set byte-identical to
    the shipped full-property-set invocation. Read directly off the sidecar
    — a full-population fact, not an author-declared value; `only` / `ignore`
    narrow it further per the declaring stream.

    Args:
        sidecar: The open emit's sidecar view.
        kind: The record kind.

    Returns:
        Every prop__<p> column's bare name on records__<kind> whose class is
        not slice_only.

    Raises:
        TableNotFoundError: records__<kind> is not in the sidecar.
        TemporalClassUnavailableError: Propagated from the slice_only check.
    """
    cols = sidecar.columns(f"records__{kind}")
    return frozenset(
        col.name[len("prop__") :]
        for col in cols
        if col.name.startswith("prop__") and not is_slice_only(sidecar, kind, col.name)
    )


def _resolve_kind_change_scope(
    audited: "frozenset[str]",
    only: "Sequence[str] | None",
    ignore: "Sequence[str] | None",
) -> frozenset[str]:
    """Narrow a kind-shaped stream's audited change scope by `only` / `ignore`.

    Args:
        audited: The kind's audited property set
            (`_kind_audited_property_names`).
        only: The stream's declared `only` entries, or None.
        ignore: The stream's declared `ignore` entries, or None.

    Returns:
        `only` verbatim (as a set) when declared; `audited` minus `ignore`
        when declared; `audited` otherwise — today's byte-identical default
        (design doc § Change scope).
    """
    if only is not None:
        return frozenset(only)
    if ignore is not None:
        return audited - frozenset(ignore)
    return audited


def _selection_predicates(selection: "StreamSelection | None") -> tuple[str, ...]:
    """The predicates composing a stream's selection as semi-joins.

    Addresses the fold relation through `_STREAM_FOLD_ALIAS`. Semi-join
    semantics remove rows and never multiply them, even where a spine
    repeats a record_id (streaming.md § Row selection); dropped rows consume no `seq`.

    Args:
        selection: The stream's resolved selection, or None when the
            stream declares no `where`.

    Returns:
        `"<alias>"."record_id" IN (<spine>)` when the spine restricts, then
        the membership row-key semi-join (`membership_event_semi_join`) when
        a membership stream's element / member entries restrict; () when
        `selection` is None.
    """
    if selection is None:
        return ()
    alias = f'"{_STREAM_FOLD_ALIAS}"'
    predicates: list[str] = []
    if selection.spine_sql is not None:
        predicates.append(f'{alias}."record_id" IN ({selection.spine_sql})')
    if selection.membership_rows_sql is not None:
        predicates.append(
            membership_event_semi_join(alias, selection.membership_rows_sql)
        )
    return tuple(predicates)


def _stream_order_by_sql(
    col_names: "Sequence[str]",
    key_indices: "Sequence[int]",
    tail: _OrderTail,
) -> str:
    """A fold query's ORDER BY list, over the fold's pre-render values.

    The fold columns at `key_indices`, then the tail: under "after_image",
    each after-image column not already in the key, in fold column order,
    compared as VARCHAR, NULLS FIRST (Decisions 5, 8); under "tie", the record
    fold's TIE_ORDINAL_COLUMN, which plays an instant's sub-events in tie
    order; under "copy_rank", the copy-ranked fold's
    (COPY_RANK_COLUMN, ROW_ORDINAL_COLUMN, TIE_ORDINAL_COLUMN)
    (`build_copy_ranked_row_state_events_sql`): copies in the order the
    after-image tail would give them, each copy's sub-events contiguous. The
    live phase's key is `_STREAM_ORDER_KEY` (`_MEMBERSHIP_ORDER_KEY` for a
    membership stream), the seek snapshot's `_SNAPSHOT_ORDER_KEY`. A kind
    stream's live query always takes a tail ending in tie_ordinal — copy_rank
    when its records table repeats a record_id (streaming.md § Bounded
    reading), else tie; a snapshot takes the after-image tail only over a
    repeating records table; a membership stream always takes the after-image
    tail — its fold's own key, join_index (as BIGINT) before the field tail.
    Neither ordinal is in the select list, so neither reaches an after-image.

    Args:
        col_names: The fold row's column names, in emission order.
        key_indices: The order key's leading fold column indices.
        tail: What follows the order key, or None for nothing.

    Returns:
        The comma-separated ORDER BY terms, each qualified by
        `_STREAM_FOLD_ALIAS`.
    """
    terms = [f'"{_STREAM_FOLD_ALIAS}"."{col_names[i]}"' for i in key_indices]
    if tail == "after_image":
        terms.extend(
            f'CAST("{_STREAM_FOLD_ALIAS}"."{col_names[i]}" AS VARCHAR) NULLS FIRST'
            for i in range(_ORDER_TAIL_START, len(col_names))
            if i not in key_indices
        )
    elif tail == "tie":
        terms.append(f'"{_STREAM_FOLD_ALIAS}"."{TIE_ORDINAL_COLUMN}"')
    elif tail == "copy_rank":
        terms.extend(
            f'"{_STREAM_FOLD_ALIAS}"."{name}"'
            for name in (COPY_RANK_COLUMN, ROW_ORDINAL_COLUMN, TIE_ORDINAL_COLUMN)
        )
    return ", ".join(terms)


def _instant_wire_sql(
    anchor: "EffectiveAnchor | None", ns_expr: str, render: "TemporalRender"
) -> str:
    """A sim-instant's wire value in its elected rendering: its text as `ts`
    prints it, or a counted rendering's whole number.

    The sim-time is floored to the microsecond first, as `render_ts` does: the
    temporal renderer's own division cuts toward zero, a microsecond later for
    an instant before the anchor.

    Args:
        anchor: The resolved effective anchor; None only for the raw count.
        ns_expr: The sim-time (ns) expression, integer or its text.
        render: The elected rendering.

    Returns:
        A VARCHAR SQL expression; a BIGINT one for a counted rendering.
    """
    if is_counted(render):
        return anchor_temporal_expr(anchor, ns_expr, render)
    ns = f"CAST({ns_expr} AS BIGINT)"
    floored = f"({ns} - (({ns} % 1000) + 1000) % 1000)"
    return render_wire_instant_expr(
        anchor_temporal_expr(anchor, floored, render), INSTANT_DENOTED_TYPE[render]
    )


@dataclass(frozen=True)
class _RenderSeam:
    """What one stream's render seam reads: how each fold column reaches the
    wire."""

    stream_name: str
    """The declaring stream's name, for guard attribution."""
    anchor: "EffectiveAnchor | None"
    """The resolved effective anchor — never None when `elections` carries an
    `instant` entry or a bare rendering that reads one
    (`_check_stream_render_anchor`'s guarantee), save in a seam that only counts
    companions and renders nothing (`_kind_text_sites`)."""
    elections: "Mapping[str, StreamRenderElection | TemporalRender]"
    """The stream's elections by fold column (`column_elections`)."""
    wires: "Mapping[str, WireType]"
    """Each published fold column's wire type; a column without one passes
    through."""
    marked: bool
    """The bundle carries `forge_corruption`."""


def _stream_output_columns(
    sidecar: "Sidecar",
    stream: "KindStream | MembershipStream",
    resolution: StreamResolution,
) -> list[OutputEntry]:
    """One resolved stream's after-image entries, from the naming authority.

    Args:
        sidecar: The open emit's sidecar.
        stream: The resolved stream.
        resolution: The pair's own eager-pass result.

    Returns:
        The entries, after-image order.
    """
    projection = resolution.identity_by_stream[stream.name]
    if isinstance(stream, MembershipStream):
        return resolve_membership_output_columns(
            sidecar,
            stream.membership,
            stream.fields,
            stream.rename,
            projection,
            column_elections(stream),
            resolution.election,
        )
    return resolve_stream_output_columns(
        sidecar,
        stream.kind,
        stream.properties,
        stream.rename,
        projection,
        stream.created_sim_time,
        column_elections(stream),
        resolution.election,
    )


def _build_render_seam(
    sidecar: "Sidecar",
    stream: "KindStream | MembershipStream",
    anchor: "EffectiveAnchor | None",
    output_columns: "Sequence[OutputEntry]",
    surface_columns: "Mapping[str, str]",
) -> _RenderSeam:
    """One stream's render seam, from its resolved output entries.

    Args:
        sidecar: The open emit's sidecar.
        stream: The resolved stream.
        anchor: The resolved effective anchor, or None.
        output_columns: The stream's resolved OutputEntry list.
        surface_columns: The fold column carrying each identity surface the
            stream reads from its own row; empty for a membership stream, whose
            owner surfaces come from the identity index.

    Returns:
        The seam.
    """
    surfaces = _entry_wires(output_columns, "identity")
    return _RenderSeam(
        stream_name=stream.name,
        anchor=anchor,
        elections=column_elections(stream),
        wires={
            **_entry_wires(output_columns, "payload"),
            **{column: surfaces[name] for name, column in surface_columns.items()},
        },
        marked=bool(sidecar.forge_corruption),
    )


def _sends_unpublishable(
    election: object, marked: bool
) -> "TypeGuard[PartialElection | DecimalElection]":
    """Whether a field sends as text a value its election reads but cannot
    publish.

    Args:
        election: The field's election, or None.
        marked: The bundle carries `forge_corruption`.

    Returns:
        True for a `duration` or `bool_parse`, whose values on an unmarked bundle
        the pre-pass has refused, and on a marked bundle for a `decimal`; on an
        unmarked one its render refuses such a value.
    """
    return isinstance(election, PartialElection) or (
        marked and isinstance(election, DecimalElection)
    )


def _sent_as_text_sql(seam: _RenderSeam, column: str) -> str | None:
    """One fold column's companion: the text its wire type cannot carry.

    The one place the companion is built, so a count over it and the rendered
    stream agree. An elected column is held only to its source type's reading:
    a readable text renders by the election however it is spelled, on a marked
    bundle too. A value the election cannot publish (`_sends_unpublishable`) is no
    value of the field, so its text is one.

    Args:
        seam: The stream's render seam.
        column: The fold column, read from `_STREAM_FOLD_ALIAS`.

    Returns:
        A VARCHAR expression, NULL where the wire type carries the value; None
        when the column passes as it is, so no value of it can need one.

    Raises:
        SidecarStructureError: The column's declared type is not a type name.
    """
    wire = seam.wires.get(column, STRING_WIRE)
    if wire.read_as is None:
        return None
    text = f'"{_STREAM_FOLD_ALIAS}"."{column}"'
    election = seam.elections.get(column)
    if _sends_unpublishable(election, seam.marked):
        value = read_history_value(text, wire.read_as)
        unpublishable = (
            decimal_unfit_sql(value.expr, *election.decimal)
            if isinstance(election, DecimalElection)
            else unpublishable_sql(value.expr, election)
        )
        return f"CASE WHEN {value.unreadable} OR {unpublishable} THEN {text} END"
    return text_not_carried_sql(
        text,
        wire.read_as,
        seam.marked and column not in seam.elections,
    )


def _companion_columns(seam: _RenderSeam, col_names: "Sequence[str]") -> list[str]:
    """The fold columns that have a companion, in fold column order: the order
    the companions follow the fold's columns in."""
    return [name for name in col_names if _sent_as_text_sql(seam, name) is not None]


def _wire_cells(
    seam: _RenderSeam, col_names: "Sequence[str]", columns: "Mapping[str, str]"
) -> dict[str, _WireCell]:
    """Where a rendered row carries each published value.

    Args:
        seam: The stream's render seam.
        col_names: The fold row's column names, in emission order.
        columns: Source name -> the fold column carrying it.

    Returns:
        Source name -> its cell, `columns` order.
    """
    companions = _companion_columns(seam, col_names)
    return {
        source: _WireCell(
            index=col_names.index(column),
            text_index=len(col_names) + companions.index(column)
            if column in companions
            else None,
            wire=seam.wires.get(column, STRING_WIRE),
        )
        for source, column in columns.items()
    }


def _is_reference_kind_column(column: str) -> bool:
    """True for the fold column naming a reference's kind: `ref_kind__<p>` or
    `member__<f>__kind`."""
    return column.startswith(REF_KIND_PREFIX) or (
        column.startswith("member__") and column.endswith("__kind")
    )


def _payload_cells(
    seam: _RenderSeam,
    col_names: "Sequence[str]",
    output_columns: "Sequence[OutputEntry]",
) -> dict[str, _WireCell]:
    """Every cell the after-image assembly reads, by its fold column name.

    The payload entries' cells, and every reference's kind cell: a reference's
    id resolves through its row's kind whether or not the stream publishes it.

    Args:
        seam: The stream's render seam.
        col_names: The fold row's column names, in emission order.
        output_columns: The stream's resolved OutputEntry list.

    Returns:
        Fold column name -> its cell (`_wire_cells`).
    """
    published = _entry_wires(output_columns, "payload")
    kinds = [name for name in col_names if _is_reference_kind_column(name)]
    return _wire_cells(
        seam, col_names, {source: source for source in (*published, *kinds)}
    )


def _render_column_sql(seam: _RenderSeam, column: str) -> str:
    """One fold column as the render seam reads it.

    A `decimal`, `duration`, `bool_parse` or `instant` entry reads the text as its
    source type and renders through the shared authority, NULL where the type cannot
    read it or the election cannot publish it (the companion then carries the text),
    but that an unmarked bundle's value a `decimal` cannot hold fails the query; the
    creation instant, elected by a bare rendering, renders through the same temporal
    renderer; `json_keys` renders the text; a column with a wire type is read back in it
    (`typed_cell_sql`); every other column passes through.

    Args:
        seam: The stream's render seam.
        column: The fold column, read from `_STREAM_FOLD_ALIAS`.

    Returns:
        A SQL expression, without its alias.

    Raises:
        SidecarStructureError: The column's declared type is not a type name.
    """
    qualified = f'"{_STREAM_FOLD_ALIAS}"."{column}"'
    election = seam.elections.get(column)
    if election is None:
        return typed_cell_sql(qualified, seam.wires.get(column, STRING_WIRE))
    if isinstance(election, str):
        return _instant_wire_sql(seam.anchor, qualified, election)
    if isinstance(election, DecimalElection):
        precision, scale = election.decimal
        return render_decimal_expr(
            read_history_value(qualified, "DOUBLE").expr,
            precision,
            scale,
            column,
            seam.stream_name,
            "null" if seam.marked else "error",
        )
    if isinstance(election, PartialElection):
        read_as = seam.wires[column].read_as
        assert read_as is not None, "a partial election's text is read as its source"
        return render_partial_expr(
            read_history_value(qualified, read_as).expr,
            election,
            "null",
            seam.stream_name,
            column,
        )
    if isinstance(election, InstantElection):
        return _instant_wire_sql(
            seam.anchor, read_history_value(qualified, "BIGINT").expr, election.instant
        )
    return render_json_keys_expr(
        qualified,
        election.json_keys.keep,
        election.json_keys.round or {},
        column,
        seam.stream_name,
    )


def _render_select_list(seam: _RenderSeam, col_names: "Sequence[str]") -> str:
    """The select list of a stream query's outermost SELECT: the render seam
    (design doc § Streaming attach).

    The folds carry codec text; here each column is read as its wire type or
    rendered by its election (`_render_column_sql`), upstream of the after-image
    assembly. After the fold's columns comes one companion per column whose
    type may not carry its text (`_sent_as_text_sql`).

    Args:
        seam: The stream's render seam.
        col_names: The fold row's column names, in emission order; each is read
            from the fold relation `_STREAM_FOLD_ALIAS`.

    Returns:
        The comma-separated select list: one item per fold column, named as it,
        then one `_text__<column>` per companion.
    """
    rendered = [f'{_render_column_sql(seam, name)} AS "{name}"' for name in col_names]
    companions = [
        f'{_sent_as_text_sql(seam, name)} AS "{_TEXT_PREFIX}{name}"'
        for name in _companion_columns(seam, col_names)
    ]
    return ", ".join([*rendered, *companions])


def _compose_fold_query(
    fold_sql: str,
    col_names: "Sequence[str]",
    seam: _RenderSeam,
    predicates: "Sequence[str]",
    order_by: str,
) -> str:
    """Wrap a fold in a stream's render, filters and order, at one SELECT.

    The shared shape of the live phase's per-stream query and the seek
    snapshot's per-stream query: the fold (built with ordered=False) under
    `_STREAM_FOLD_ALIAS`, the render seam as the select list
    (`_render_select_list`), the predicates ANDed into one WHERE, and the
    ORDER BY at the outermost SELECT — so the fold is sorted exactly once.

    Args:
        fold_sql: The fold's own SELECT, without its ORDER BY.
        col_names: The fold row's column names, in emission order.
        seam: The stream's render seam.
        predicates: Row filters over the fold's columns; none composes no
            WHERE.
        order_by: The ORDER BY terms (`_stream_order_by_sql`).

    Returns:
        The single SELECT.
    """
    select_list = _render_select_list(seam, col_names)
    return (
        f'SELECT {select_list} FROM ({fold_sql}) AS "{_STREAM_FOLD_ALIAS}"'
        f"{_where_sql(predicates)} ORDER BY {order_by}"
    )


def _where_sql(predicates: "Sequence[str]") -> str:
    """A fold query's WHERE clause: `predicates` ANDed, or "" when none."""
    return f" WHERE {' AND '.join(predicates)}" if predicates else ""


@dataclass(frozen=True)
class _StreamFold:
    """One declared stream's fold and selection: the relation its events are
    read from, before any render list or ORDER BY."""

    sql: str
    """The fold's own SELECT, built with ordered=False."""
    col_names: list[str]
    """The fold row's column names, in emission order."""
    predicates: tuple[str, ...]
    """The stream's selection predicates (`_selection_predicates`)."""
    order_key: tuple[int, ...]
    """The live phase's order key: `_STREAM_ORDER_KEY` for a kind stream,
    `_MEMBERSHIP_ORDER_KEY` for a membership stream."""


def _build_stream_fold(
    sidecar: "Sidecar",
    stream: "KindStream | MembershipStream",
    resolution: StreamResolution,
) -> _StreamFold:
    """Build one declared stream's fold and selection (design doc § The
    per-stream query).

    The one per-stream builder both readers of a stream's events compose
    from: the event path (`_compose_stream_query`) and the existence path
    (`_compose_existence_query`). A kind-shaped stream's fold is the
    row-state-events fold over its declared properties, with change scope =
    its `only` / audited-minus-`ignore` / audited property set (§ Change
    scope), comparing a property its `render` publishes under
    `json_keys.keep` by its kept text (`_stream_kept_keys`), closing with an
    'r' at the tape's end for each disagreeing live
    records row (`_stream_reconciliation`); a membership-shaped stream's is
    the membership-events fold over its declared fields. The selection is
    the stream's spine as a `record_id IN (spine)` semi-join
    (§ Row selection); a kind stream's `state` is the fold's own selection
    (`_stream_state`), so the fold emits its enter 'c' and exit 'd'
    (state-selection.md). Reads no emit rows.

    Args:
        sidecar: The open emit's sidecar view.
        stream: The declared stream.
        resolution: The pair's own eager-pass result.

    Returns:
        The stream's fold (ordered=False), its column names, its selection
        predicates and its order key.
    """
    selection = resolution.selection_by_stream[stream.name]
    predicates = _selection_predicates(selection)
    fork_path = resolution.fork_path
    if isinstance(stream, MembershipStream):
        owner_kind = stream.membership.kind
        property_name = stream.membership.property
        return _StreamFold(
            build_membership_events_sql(
                sidecar,
                fork_path,
                owner_kind,
                property_name,
                stream.fields,
                ordered=False,
            ),
            membership_fold_row_column_names(
                sidecar, owner_kind, property_name, stream.fields
            ),
            predicates,
            _MEMBERSHIP_ORDER_KEY,
        )
    properties = frozenset(stream.properties)
    return _StreamFold(
        build_row_state_events_sql(
            sidecar,
            fork_path,
            stream.kind,
            properties,
            change_scope=_kind_change_scope(sidecar, stream),
            ordered=False,
            with_row_ordinal=False,
            record_identity=(),
            reconcile=_stream_reconciliation(sidecar, fork_path),
            selection=_stream_state(selection),
            kept_keys=_stream_kept_keys(stream),
        ),
        record_fold_row_column_names(sidecar, stream.kind, properties, ()),
        predicates,
        _STREAM_ORDER_KEY,
    )


def _stream_reconciliation(sidecar: "Sidecar", fork_path: str) -> TapeEndReconciliation:
    """A kind stream fold's closing reconciliation: an 'r' at the tape's end
    (the sole branch's `slice_at`, from the physical sidecar) for every live
    records row whose cells disagree with `history` there. Live rows only: the
    stream already delivered every deactivated row's 'd'.

    Args:
        sidecar: The open emit's (physical) sidecar.
        fork_path: The sole branch's fork_path.

    Returns:
        The reconciliation both kind folds (plain and copy-ranked) pass.
    """
    return TapeEndReconciliation(
        branch_slice_at(sidecar, fork_path), live_rows_only=True
    )


def _stream_state(
    selection: "StreamSelection | None",
) -> "dict[str, PredicateValue] | None":
    """A kind stream's checked `state` as its fold's selection.

    Args:
        selection: The stream's resolved selection, or None.

    Returns:
        Lifecycle -> value, `state` declaration order; None when the stream
        selects no state (absent, or emptied by a marked bundle's absent
        column, whose spine already matches no row).
    """
    if selection is None or not selection.state:
        return None
    return dict(selection.state)


def _stream_kept_keys(stream: KindStream) -> dict[str, tuple[str, ...]]:
    """The properties a kind stream publishes under `json_keys.keep`.

    A property in the change scope that the stream does not project has no
    `render` entry, so it has none here and compares raw.

    Args:
        stream: The resolved kind stream.

    Returns:
        Property -> its `keep`, as both kind folds (plain and copy-ranked)
        take it; empty when the stream has no `render` map.
    """
    if stream.render is None:
        return {}
    return kept_keys_by_property(stream.render.items())


def _kind_change_scope(sidecar: "Sidecar", stream: KindStream) -> frozenset[str]:
    """A kind stream's change scope: its `only` / audited-minus-`ignore` /
    audited property set (§ Change scope).

    Args:
        sidecar: The open emit's sidecar view.
        stream: The declared kind stream.

    Returns:
        The property names whose history-tracked subset drives 'u' events.
    """
    return _resolve_kind_change_scope(
        _kind_audited_property_names(sidecar, stream.kind), stream.only, stream.ignore
    )


def _compose_stream_query(
    fold: _StreamFold,
    seam: _RenderSeam,
    tail: _OrderTail,
) -> str:
    """Compose one declared stream's query (design doc § The per-stream query).

    Built in this order: the stream's fold and selection
    (`_build_stream_fold`); its render seam (`_render_select_list`); an
    ORDER BY of the fold's order key (`_stream_order_by_sql`) at the outermost
    SELECT, over the fold's values before rendering — so the stream is sorted
    exactly once.

    Args:
        fold: The stream's fold and selection.
        seam: The stream's render seam.
        tail: What follows the order key (`_stream_order_by_sql`).

    Returns:
        The stream's single SELECT.
    """
    return _compose_fold_query(
        fold.sql,
        fold.col_names,
        seam,
        fold.predicates,
        _stream_order_by_sql(fold.col_names, fold.order_key, tail),
    )


def _compose_existence_query(fold: _StreamFold) -> str:
    """Compose one declared stream's existence statement.

    The `--consumer` gating set (mixer-control-plane.md § Launch lifecycle).

    `SELECT EXISTS (SELECT 1 FROM (<fold>) WHERE <selection>)`: the relation
    the stream's events are read from, with no render list and no ORDER BY,
    so no event row reaches Python and nothing is sorted.

    Args:
        fold: The stream's fold and selection (`_build_stream_fold`).

    Returns:
        A single-row, single-column SELECT: whether the stream has an event.
    """
    return (
        f'SELECT EXISTS (SELECT 1 FROM ({fold.sql}) AS "{_STREAM_FOLD_ALIAS}"'
        f"{_where_sql(fold.predicates)})"
    )


def _compose_snapshot_query(
    state_sql: str,
    col_names: "Sequence[str]",
    seam: _RenderSeam,
    selection: "StreamSelection | None",
    state_selected_sql: str | None,
    tail: _OrderTail,
) -> str:
    """Compose one kind stream's seek-snapshot query (stream-playback.md § Seek).

    The state-at fold at horizon T + 1 (the caller builds it with
    ordered=False), wrapped by the stream's render seam exactly as the
    live fold's are, filtered to the rows active at T, to `record_id IN
    (spine)` and, under a `state` selector, to `record_id IN` the records
    selected at T, ordered by `_SNAPSHOT_ORDER_KEY` (record_id) and `tail`,
    then, under a tail, by the creation instant when it is published (copies
    may differ in it alone, and it sits before the columns the tail reads) —
    so the 'r' image renders as a 'c'/'u' image does and the snapshot is
    sorted exactly once.

    Args:
        state_sql: The state-at fold's SELECT, without its ORDER BY.
        col_names: The state-at row's column names (STATE_AT_COLUMNS, then
            the after-image columns).
        seam: The stream's render seam.
        selection: The stream's resolved selection, or None.
        state_selected_sql: The records the stream's `state` selects at T
            (`build_state_selected_at_sql`), or None when it selects none.
        tail: What follows the order key (`_stream_order_by_sql`): the
            after-image tail when the kind's records table repeats a
            record_id, else None.

    Returns:
        The snapshot's single SELECT for this stream.
    """
    alias = f'"{_STREAM_FOLD_ALIAS}"'
    active = f'{alias}."{col_names[_IDX_STATE_ACTIVE]}"'
    state_selected = (
        ()
        if state_selected_sql is None
        else (f'{alias}."record_id" IN ({state_selected_sql})',)
    )
    order_by = _stream_order_by_sql(col_names, _SNAPSHOT_ORDER_KEY, tail)
    if tail is not None and CREATED_COLUMN in seam.elections:
        order_by += f', {alias}."{col_names[_IDX_STATE_CREATED]}"'
    return _compose_fold_query(
        state_sql,
        col_names,
        seam,
        (active, *_selection_predicates(selection), *state_selected),
        order_by,
    )


def _iter_query_rows(
    emit: "Emit", sql: str
) -> "Generator[tuple[object, ...], None, None]":
    """Read one engine query's rows in batches, in its result order.

    The query runs through Emit.query_batches at `_BATCH_ROWS`, on the
    cursor this generator alone holds: nothing executes before the first
    pull, and closing the generator releases the cursor.

    Args:
        emit: The open emit.
        sql: A composed stream or snapshot query.

    Yields:
        Each row, in the query's result order.
    """
    for batch in emit.query_batches(sql, (), _BATCH_ROWS):
        yield from batch


def _iter_keyed_stream_rows(
    emit: "Emit", sql: str, stream_name: str
) -> "Generator[_MergeRow, None, None]":
    """Read one stream's query in batches, pairing each row with its merge key.

    The canonical total order is (event_sim_time, event_class, stream_name,
    record_id) — the source-identity component is the declared stream name
    (design doc § Merge order): unique by the stream_names_unique validator,
    so the inter-stream tiebreak stays deterministic. Reads through
    `_iter_query_rows`: nothing executes before the first pull, and closing
    the generator releases the cursor.

    Args:
        emit: The open emit.
        sql: The stream's composed query (`_compose_stream_query`).
        stream_name: The declaring stream's name.

    Yields:
        (merge_key, row, stream_name), in the query's result order.
    """
    for row in _iter_query_rows(emit, sql):
        merge_key = (
            cast(int, row[_IDX_EVENT_SIM_TIME]),
            cast(int, row[_IDX_EVENT_CLASS]),
            stream_name,
            cast(str, row[_IDX_RECORD_ID]),
        )
        yield (merge_key, row, stream_name)


def _merge_stream_rows(
    emit: "Emit", sql_by_stream: "Mapping[str, str]", end: int | None
) -> Iterator[_MergeRow]:
    """Merge the streams' batched reads lazily, stopping at `end`.

    streaming.md § Bounded reading.

    Python's stable heapq.merge on the canonical merge key: no two streams
    tie (stream names are unique), and within a stream the merge keeps the
    stream's own order. Every cursor opens at the first pull. Reading stops
    at the first row with event_sim_time >= end, and every stream's cursor
    is released when the merge stops, is exhausted, or is closed.

    Args:
        emit: The open emit.
        sql_by_stream: Every declared stream's composed query, by name.
        end: Exclusive upper bound on event_sim_time, or None for tape end.

    Yields:
        (merge_key, row, stream_name), in canonical order.
    """
    stream_rows = [
        _iter_keyed_stream_rows(emit, sql, name) for name, sql in sql_by_stream.items()
    ]
    try:
        for merge_row in heapq.merge(*stream_rows, key=itemgetter(0)):
            if end is not None and merge_row[0][0] >= end:
                return
            yield merge_row
    finally:
        for rows in stream_rows:
            rows.close()


def _build_after_image(
    row: tuple[object, ...], cells: "Mapping[str, _WireCell]"
) -> "dict[str, WireValue]":
    """Build the raw after-image dict of one rendered row.

    The one assembly of every stream row: a kind fold's 'c'/'u'/'r', the seek
    snapshot's state-at 'r' and a membership fold's 'join'/'leave'. An
    intermediate value: its references are still raw ids, and
    `_apply_output_columns` re-keys it to the published, output-named
    after-image.

    Args:
        row: The stream query row.
        cells: Every cell the assembly reads, by fold column name
            (`_payload_cells`).

    Returns:
        Fold column name -> value, in its wire type, `cells` order.
    """
    return {column: _read_wire_cell(row, cell) for column, cell in cells.items()}


def _kind_stream_fold(
    emit: "Emit",
    stream: KindStream,
    resolution: StreamResolution,
) -> "tuple[_StreamFold, _OrderTail]":
    """One kind stream's fold as its live query reads it, with its order tail.

    The stream's fold (`_build_stream_fold`, tail tie), read through the
    copy-ranked fold (`build_copy_ranked_row_state_events_sql`, tail
    copy_rank) only when the one-row repeat check (`build_record_id_repeat_sql`, through
    Emit.query) is positive. The rank reads exactly what the stream's
    after-image renders off a records row — presentation_id when minted,
    record_index when published (`_carried_identity`), then the projected
    current-value properties — so copy_rank orders copies as the
    after-image tail would. When the stream publishes a non-record_id
    surface or the creation instant, each row's own cells are appended
    (`_with_records_cells`): keyed by record_id over the records table; over
    the copies, by (record_id, copy_rank) (`_copy_cells_sql`), or by
    (record_id, row_ordinal) (`_row_cells_sql`) with the creation instant,
    which the rank does not read.

    Args:
        emit: The open emit.
        stream: The resolved kind stream.
        resolution: The pair's own eager-pass result.

    Returns:
        The fold and its order tail ("tie" or "copy_rank").
    """
    sidecar = emit.sidecar
    fork_path = resolution.fork_path
    kind = stream.kind
    properties = frozenset(stream.properties)
    published = resolution.identity_by_stream[stream.name].published
    surfaces = _cell_surfaces(published)
    created = () if stream.created_sim_time is None else (CREATED_COLUMN,)
    cells = (*surfaces, *created)
    fold = _build_stream_fold(sidecar, stream, resolution)
    if not record_id_repeats(emit, fork_path, kind):
        if not cells:
            return fold, "tie"
        cells_sql = _records_cells_sql(fork_path, kind, cells)
        return _with_records_cells(fold, cells_sql, ("record_id",), cells), "tie"
    record_identity = _carried_identity(published)
    fold = replace(
        fold,
        sql=build_copy_ranked_row_state_events_sql(
            sidecar,
            fork_path,
            kind,
            properties,
            change_scope=_kind_change_scope(sidecar, stream),
            record_identity=record_identity,
            reconcile=_stream_reconciliation(sidecar, fork_path),
            selection=_stream_state(resolution.selection_by_stream[stream.name]),
            kept_keys=_stream_kept_keys(stream),
        ),
        col_names=record_fold_row_column_names(
            sidecar, kind, properties, record_identity
        ),
    )
    if created:
        cells_sql = _row_cells_sql(sidecar, fork_path, kind, cells)
        fold = _with_records_cells(
            fold, cells_sql, ("record_id", ROW_ORDINAL_COLUMN), cells
        )
    elif surfaces:
        cells_sql = _copy_cells_sql(
            sidecar, fork_path, kind, properties, record_identity, surfaces
        )
        fold = _with_records_cells(
            fold, cells_sql, ("record_id", COPY_RANK_COLUMN), surfaces
        )
    return fold, "copy_rank"


@dataclass(frozen=True)
class _TextSite:
    """One after-image field that may carry a value as text its type cannot
    hold."""

    field: str
    """The field's output key."""
    sent_as_text: str
    """A boolean SQL, never NULL, over a row of `_STREAM_FOLD_ALIAS`: the event
    carries such a value here."""
    carried: str
    """The site's own wording for the notice, after "<n> event(s) carry": what
    such an event carries, naming the source and its type, and what that means
    to a consumer."""
    tracked: tuple[str, str] | None
    """A value field's (kind, property), which `text_carried_properties`
    decides; None for a site `values_sql` decides."""
    values_sql: str | None
    """Every value a reference or key field, or one whose election may not
    publish a value it reads (`_sends_unpublishable`), has in the emit, a SELECT
    of the fold columns `sent_as_text` reads; None for any other value field."""


_NumericIds = dict[tuple[str, _KeyedSurface], str]
"""(kind, surface) -> a SELECT of the record_ids the identity index resolves,
for each pair the streams render whose keys are numbers."""


def _numeric_index_ids(sidecar: "Sidecar", resolution: StreamResolution) -> _NumericIds:
    """The ids that go out as a number, by the pair that keys them.

    Args:
        sidecar: The open emit's sidecar.
        resolution: The pair's own eager-pass result.

    Returns:
        The pairs whose surface is no string, each with its index's ids.
    """
    return {
        (kind, surface): (
            'SELECT "record_id" FROM ('
            f"{_identity_index_sql(sidecar, resolution.fork_path, kind, surface)}"
            ') AS "_index" WHERE "record_id" IS NOT NULL'
        )
        for kind, surface in _stream_identity_pairs(sidecar, resolution)
        if wire_type_for_surface(sidecar, kind, surface).json != "string"
    }


def _id_sent_raw_sql(id_column: str, ids_sql: str) -> str:
    """The predicate that an id of one fixed kind goes out raw.

    Args:
        id_column: The fold column carrying the id.
        ids_sql: The ids the kind's index resolves (`_numeric_index_ids`).

    Returns:
        A boolean SQL over `_STREAM_FOLD_ALIAS`, never NULL.
    """
    id_expr = f'"{_STREAM_FOLD_ALIAS}"."{id_column}"'
    return f"({id_expr} IS NOT NULL AND {id_expr} NOT IN ({ids_sql}))"


def _paired_id_sent_raw_sql(
    id_column: str, kind_column: str, numeric_ids: _NumericIds, election: "Election"
) -> str:
    """The predicate that an id whose kind its own row names goes out raw.

    True for an id beside a NULL kind, a kind no numeric index covers, or an id
    that kind's index does not hold (`_translated_key`).

    Args:
        id_column: The fold column carrying the id.
        kind_column: The fold column naming its kind.
        numeric_ids: The ids each numeric index resolves.
        election: The resolved election.

    Returns:
        A boolean SQL over `_STREAM_FOLD_ALIAS`, never NULL.
    """
    id_expr = f'"{_STREAM_FOLD_ALIAS}"."{id_column}"'
    kind_expr = f'"{_STREAM_FOLD_ALIAS}"."{kind_column}"'
    resolved = " OR ".join(
        f"({kind_expr} = {sql_literal(kind)} AND {id_expr} IN ({ids_sql}))"
        for (kind, surface), ids_sql in numeric_ids.items()
        if election.surface_for(kind) == surface
    )
    return f"({id_expr} IS NOT NULL AND NOT COALESCE({resolved}, FALSE))"


_TEXT_IN_TYPED_FIELD = (
    "sent as the text it is. The field is a number or a boolean, so a consumer may"
    " refuse the text, or read it as 0 or false as Kafka Connect's JSON converter does"
)
"""What a text in a number or boolean field means to a consumer."""


def _value_wording(source: str, sql_type: str, wire: WireType, *, elected: bool) -> str:
    """A value site's wording (`_TextSite.carried`).

    An election renders every text its source type reads, however it is
    spelled, so its texts are no value of the type at all. A string field
    accepts the text, which stands where the rendered instant would.

    Args:
        source: The property, `<kind>.<property>`.
        sql_type: Its declared type.
        wire: The field's wire type.
        elected: The stream's `render` elects the property.

    Returns:
        The wording.
    """
    failing = "is not" if elected else "is not written as"
    value = f"a value of {source} that {failing} a {sql_type}"
    if wire.json == "string":
        return (
            f"{value}, sent as the text it is. The field is a string, so a consumer"
            " gets the raw text in place of the instant"
        )
    return f"{value}, {_TEXT_IN_TYPED_FIELD}"


def _unpublishable_wording(
    source: str, sql_type: str, election: PartialElection | DecimalElection
) -> str:
    """The wording (`_TextSite.carried`) of a site whose election may not publish
    a value it reads (`_sends_unpublishable`).

    Args:
        source: The payload column, `<kind>.<property>`, a membership field
            `<kind>.<property>.<field>`.
        sql_type: Its declared type.
        election: The election.

    Returns:
        The wording, true of a value the election cannot publish and, where the
        type is not text, of a text that is no value of the type.
    """
    unreadable = "" if is_varchar_type(sql_type) else f"not a {sql_type} or "
    if isinstance(election, DecimalElection):
        precision, scale = election.decimal
        reason = f"does not fit DECIMAL({precision},{scale})"
    else:
        reason = unpublishable_reason(election)
    return f"a value of {source} that is {unreadable}{reason}, {_TEXT_IN_TYPED_FIELD}"


def _raw_id_wording(source: str, key_type: str) -> str:
    """A reference or key site's wording (`_TextSite.carried`).

    Args:
        source: The id's column, `<kind>.<name>`.
        key_type: The type of the key the field carries.

    Returns:
        The wording, true of an id that is no record and of one whose row names
        no usable kind.
    """
    return (
        f"an id of {source} that resolves to no {key_type} key through its row,"
        f" {_TEXT_IN_TYPED_FIELD}"
    )


def _elected_type(sidecar: "Sidecar", election: "Election", kind: str) -> str:
    """The declared type of a kind's elected surface."""
    return surface_type(sidecar, kind, election.surface_for(kind))


def _property_values_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    column: str,
) -> str:
    """Every value one property holds: its cells, and its `history` values when
    it is tracked.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        kind: The kind owning the property.
        column: Its `prop__<p>` column.

    Returns:
        A SELECT of the property's fold columns (`fold_property_exprs`).
    """
    spec = sidecar.column(f"{RECORDS_TABLE_PREFIX}{kind}", column)
    branch = f'"fork_path" = {sql_literal(fork_path)}'
    cells = ", ".join(
        f'{sql} AS "{name}"' for sql, name in fold_property_exprs(spec, None)
    )
    cells_sql = (
        f'SELECT {cells} FROM main."{RECORDS_TABLE_PREFIX}{kind}" AS "_rec"'
        f" WHERE {branch}"
    )
    if spec.history_tracked is not True:
        return cells_sql
    texts = ", ".join(
        f'{sql} AS "{name}"'
        for sql, name in fold_property_exprs(spec, 'CAST("value" AS VARCHAR)')
    )
    return (
        f'{cells_sql} UNION ALL SELECT {texts} FROM main."history" WHERE {branch}'
        f' AND "kind" = {sql_literal(kind)}'
        f' AND "property" = {sql_literal(column[len(PROP_PREFIX) :])}'
    )


def _kind_text_sites(
    sidecar: "Sidecar",
    stream: KindStream,
    resolution: StreamResolution,
    numeric_ids: _NumericIds,
) -> list[_TextSite]:
    """One kind stream's fields that may carry a value as text.

    A tracked property with a companion (`_sent_as_text_sql`), any property whose
    election may not publish a value it reads (`_sends_unpublishable`), and a
    reference typed as a number. Any other constant property and the stream's own
    identity are records cells of their declared type, which it always carries.

    Args:
        sidecar: The open emit's sidecar.
        stream: The resolved stream.
        resolution: The pair's own eager-pass result.
        numeric_ids: The ids each numeric index resolves.

    Returns:
        The sites, after-image order.
    """
    kind = stream.kind
    election = resolution.election
    output_columns = _stream_output_columns(sidecar, stream, resolution)
    seam = _build_render_seam(sidecar, stream, None, output_columns, {})
    targets = kind_reference_targets(
        sidecar, kind, stream.properties, frozenset(sidecar.record_kinds())
    )
    any_kind = kind_any_kind_references(sidecar, kind, stream.properties)
    sites: list[_TextSite] = []
    for entry in output_columns:
        if entry.source_kind == "identity" or not entry.source.startswith(PROP_PREFIX):
            continue
        prop = entry.source[len(PROP_PREFIX) :]
        spec = sidecar.column(f"{RECORDS_TABLE_PREFIX}{kind}", entry.source)
        companion = _sent_as_text_sql(seam, entry.source)
        elected = seam.elections.get(entry.source)
        if _sends_unpublishable(elected, seam.marked):
            sites.append(
                _TextSite(
                    field=entry.output_key,
                    sent_as_text=f"(({companion}) IS NOT NULL)",
                    carried=_unpublishable_wording(
                        f"{kind}.{prop}", spec.type, elected
                    ),
                    tracked=None,
                    values_sql=_property_values_sql(
                        sidecar, resolution.fork_path, kind, entry.source
                    ),
                )
            )
            continue
        if companion is not None:
            if spec.history_tracked is True:
                sites.append(
                    _TextSite(
                        field=entry.output_key,
                        sent_as_text=f"(({companion}) IS NOT NULL)",
                        carried=_value_wording(
                            f"{kind}.{prop}",
                            spec.type,
                            entry.wire,
                            elected=elected is not None,
                        ),
                        tracked=(kind, prop),
                        values_sql=None,
                    )
                )
            continue
        if entry.wire.json == "string":
            continue
        if prop in any_kind:
            assert spec.references_kinds, "a numeric any-kind id has declared kinds"
            key_type = _elected_type(sidecar, election, spec.references_kinds[0])
            sent_raw = _paired_id_sent_raw_sql(
                entry.source, f"{REF_KIND_PREFIX}{prop}", numeric_ids, election
            )
        else:
            target = targets[prop]
            key_type = _elected_type(sidecar, election, target)
            surface = cast(_KeyedSurface, election.surface_for(target))
            sent_raw = _id_sent_raw_sql(entry.source, numeric_ids[(target, surface)])
        sites.append(
            _TextSite(
                field=entry.output_key,
                sent_as_text=sent_raw,
                carried=_raw_id_wording(f"{kind}.{prop}", key_type),
                tracked=None,
                values_sql=_property_values_sql(
                    sidecar, resolution.fork_path, kind, entry.source
                ),
            )
        )
    return sites


def _membership_text_sites(
    sidecar: "Sidecar",
    stream: MembershipStream,
    resolution: StreamResolution,
    numeric_ids: _NumericIds,
) -> list[_TextSite]:
    """One membership stream's fields that may carry a value as text.

    The owner's identity and each member id, where typed as a number, and each
    element field whose election may not publish a value it reads
    (`_sends_unpublishable`). Any other element field is a cell of its
    declared type, which it always carries.

    Args:
        sidecar: The open emit's sidecar.
        stream: The resolved stream.
        resolution: The pair's own eager-pass result.
        numeric_ids: The ids each numeric index resolves.

    Returns:
        The sites, after-image order; none when no index is numeric and no
        field has such an election.
    """
    marked = bool(sidecar.forge_corruption)
    if not numeric_ids and not any(
        _sends_unpublishable(election, marked)
        for election in column_elections(stream).values()
    ):
        return []
    owner = stream.membership.kind
    election = resolution.election
    table = sidecar.membership_table(owner, stream.membership.property)
    columns = {column.name: column for column in table.columns}
    rows_sql = (
        f'SELECT * FROM main."{table.name}"'
        f' WHERE "fork_path" = {sql_literal(resolution.fork_path)}'
    )
    member_ids = {
        f"member__{field}__id": field
        for field in membership_reference_fields(table)
        if field in stream.fields
    }
    output_columns = _stream_output_columns(sidecar, stream, resolution)
    seam = _build_render_seam(sidecar, stream, None, output_columns, {})
    sites: list[_TextSite] = []
    for entry in output_columns:
        if entry.wire.json == "string":
            continue
        elected = seam.elections.get(entry.source)
        if _sends_unpublishable(elected, marked):
            field = entry.source.removeprefix("elem__")
            sent_raw = f"(({_sent_as_text_sql(seam, entry.source)}) IS NOT NULL)"
            carried = _unpublishable_wording(
                f"{owner}.{stream.membership.property}.{field}",
                columns[entry.source].type,
                elected,
            )
        elif entry.source_kind == "identity":
            surface = cast(_KeyedSurface, entry.source)
            key_type = surface_type(sidecar, owner, surface)
            sent_raw = _id_sent_raw_sql("record_id", numeric_ids[(owner, surface)])
            carried = _raw_id_wording(f"{owner}.record_id", key_type)
        elif entry.source in member_ids:
            field = member_ids[entry.source]
            kind_column = f"member__{field}__kind"
            kinds = columns[kind_column].references_kinds
            assert kinds, "a numeric member id has declared kinds"
            key_type = _elected_type(sidecar, election, kinds[0])
            sent_raw = _paired_id_sent_raw_sql(
                entry.source, kind_column, numeric_ids, election
            )
            carried = _raw_id_wording(
                f"{owner}.{stream.membership.property}.{field}", key_type
            )
        else:
            continue
        sites.append(
            _TextSite(
                field=entry.output_key,
                sent_as_text=sent_raw,
                carried=carried,
                tracked=None,
                values_sql=rows_sql,
            )
        )
    return sites


def _sites_to_count(
    emit: "Emit",
    sites: "Sequence[_TextSite]",
    text_carried: "frozenset[tuple[str, str]]",
) -> list[_TextSite]:
    """The sites the emit holds a value for that goes out as text.

    A reference or key site, and one whose election may not publish a value it
    reads, is decided by its values, wherever they stand and whatever the stream
    selects, in one statement; any other value site by `text_carried`.

    Args:
        emit: The open emit.
        sites: One stream's sites.
        text_carried: `text_carried_properties`' answer.

    Returns:
        The sites whose count may be positive, order kept.
    """
    probed = [site for site in sites if site.values_sql is not None]
    holding: set[str] = set()
    if probed:
        exists = ", ".join(
            f'EXISTS (SELECT 1 FROM ({site.values_sql}) AS "{_STREAM_FOLD_ALIAS}"'
            f" WHERE {site.sent_as_text})"
            for site in probed
        )
        found = emit.query(f"SELECT {exists}", ())[0]
        holding = {site.field for site, hit in zip(probed, found, strict=True) if hit}
    return [
        site for site in sites if site.tracked in text_carried or site.field in holding
    ]


def _compose_text_count_query(fold: _StreamFold, sites: "Sequence[_TextSite]") -> str:
    """Compose one stream's count of the events carrying a value as text.

    Over the relation and selection the stream's events are read from. A 'd'
    carries no after-image, so it is left out.

    Args:
        fold: The stream's fold and selection.
        sites: The sites to count.

    Returns:
        A single-row SELECT of one count per site, `sites` order.
    """
    flags = ", ".join(
        f'{site.sent_as_text} AS "_site{index}"' for index, site in enumerate(sites)
    )
    counts = ", ".join(
        f'COUNT(*) FILTER (WHERE "_site{index}")' for index in range(len(sites))
    )
    has_image = f'"{_STREAM_FOLD_ALIAS}"."{fold.col_names[_IDX_OP]}" <> \'d\''
    return (
        f"SELECT {counts} FROM (SELECT {flags}"
        f' FROM ({fold.sql}) AS "{_STREAM_FOLD_ALIAS}"'
        f'{_where_sql((has_image, *fold.predicates))}) AS "_flags"'
    )


def _sent_as_text_message(stream_name: str, site: _TextSite, count: int) -> str:
    """The `stream-value-sent-as-text` notice text for one site.

    Args:
        stream_name: The declaring stream's name.
        site: The site.
        count: The events carrying such a value (positive).

    Returns:
        The rendered message.
    """
    return (
        f"stream '{stream_name}' field '{site.field}': {count} event(s) carry"
        f" {site.carried}"
    )


def _elected_values_sql(
    sidecar: "Sidecar",
    stream: "KindStream | MembershipStream",
    resolution: StreamResolution,
    column: str,
) -> str:
    """Every value of one elected column a stream may show, at any seek position.

    Read off the stream's own fold and selection. A kind stream's has the
    property as its whole change scope, whatever `only` / `ignore` say: each
    write while the record is selected is then an event, so a value a seek
    shows between two of the stream's events is among them. A value held only
    outside the selection is in none; a 'd' carries NULL.

    Args:
        sidecar: The open emit's sidecar.
        stream: The resolved stream.
        resolution: The pair's own eager-pass result.
        column: The fold column.

    Returns:
        A SELECT carrying `column`: the rows of that fold the stream selects.
    """
    if isinstance(stream, KindStream):
        prop = column[len(PROP_PREFIX) :]
        stream = stream.model_copy(
            update={"properties": [prop], "only": [prop], "ignore": None}
        )
    fold = _build_stream_fold(sidecar, stream, resolution)
    return (
        f'SELECT * FROM ({fold.sql}) AS "{_STREAM_FOLD_ALIAS}"'
        f"{_where_sql(fold.predicates)}"
    )


def _refuse_unpublishable_values(emit: "Emit", resolution: StreamResolution) -> None:
    """Refuse an unmarked bundle holding a value a stream's `duration` or
    `bool_parse` election cannot publish and the stream may show.

    Runs in the identity pre-pass, so no event precedes the refusal whatever
    entry the stream is read through. One statement per elected field, over
    `_elected_values_sql`; it raises for the field's least such value.

    Args:
        emit: The open emit.
        resolution: The eager pass's resolution.

    Raises:
        DurationNotWhole, BoolTextUnmatched: Naming the stream, the field, the
            value and the unit or the two texts; the first such field, stream
            declaration then after-image order.
        RunDatabaseError: A query fails.
    """
    sidecar = emit.sidecar
    if on_unpublishable(sidecar) == "null":
        return
    for stream in resolution.streams:
        elections = column_elections(stream)
        for entry in _stream_output_columns(sidecar, stream, resolution):
            election = elections.get(entry.source)
            if not isinstance(election, PartialElection):
                continue
            assert entry.wire.read_as is not None, "read as its source type"
            value = read_history_value(
                f'"{_STREAM_FOLD_ALIAS}"."{entry.source}"', entry.wire.read_as
            ).expr
            values_sql = _elected_values_sql(sidecar, stream, resolution, entry.source)
            rendered = render_partial_expr(
                '"_least"."value"', election, "error", stream.name, entry.output_key
            )
            emit.query(
                f'SELECT {rendered} FROM (SELECT MIN({value}) AS "value"'
                f' FROM ({values_sql}) AS "{_STREAM_FOLD_ALIAS}"'
                f" WHERE {unpublishable_sql(value, election)})"
                ' AS "_least"',
                (),
            )


def deliver_text_carried_values(
    emit: "Emit",
    resolution: StreamResolution,
    notice_sink: "NoticeSink",
) -> None:
    """Deliver one `stream-value-sent-as-text` notice per (stream, field)
    whose events carry a value as text its field's type cannot hold.

    The count is of such events over the whole tape, a closing 'r' included,
    in stream declaration then column order. Runs in the identity pre-pass (it
    reads rows), so a playback head delivers it once, at the first pull. Counts
    the render seam's own companion expressions (`_sent_as_text_sql`), and the
    ids the identity index does not hold, over the stream's own fold and
    selection. Runs no counting query for a stream none of whose fields can
    hold such a value: one scan of `history` (`text_carried_properties`) and,
    for a stream with fields whose election may not publish a value it reads
    (`_sends_unpublishable`) or with references or keys typed as numbers,
    one statement over their values decide that first, so a conformant emit counts
    nothing.

    Args:
        emit: The open emit.
        resolution: The eager pass's resolution.
        notice_sink: Where the notices go.

    Raises:
        SidecarStructureError: A declared type is not a type name.
        RunDatabaseError: A query fails.
    """
    sidecar = emit.sidecar
    numeric_ids = _numeric_index_ids(sidecar, resolution)
    planned = [
        (
            stream,
            _kind_text_sites(sidecar, stream, resolution, numeric_ids)
            if isinstance(stream, KindStream)
            else _membership_text_sites(sidecar, stream, resolution, numeric_ids),
        )
        for stream in resolution.streams
    ]
    text_carried: frozenset[tuple[str, str]] = frozenset()
    if any(site.tracked is not None for _, sites in planned for site in sites):
        text_carried = text_carried_properties(emit, resolution.fork_path)
    for stream, sites in planned:
        counted = _sites_to_count(emit, sites, text_carried)
        if not counted:
            continue
        fold = (
            _kind_stream_fold(emit, stream, resolution)[0]
            if isinstance(stream, KindStream)
            else _build_stream_fold(sidecar, stream, resolution)
        )
        counts = emit.query(_compose_text_count_query(fold, counted), ())[0]
        for site, count in zip(counted, counts, strict=True):
            if count:
                notice_sink(
                    Notice(
                        code=STREAM_VALUE_SENT_AS_TEXT,
                        message=_sent_as_text_message(
                            stream.name, site, cast(int, count)
                        ),
                    )
                )


def _iter_kind_streams_inner(
    emit: "Emit",
    anchor: "EffectiveAnchor | None",
    resolution: StreamResolution,
    identity: StreamIdentity,
    start: int | None,
    end: int | None,
) -> Iterator[StreamEvent]:
    """Read one query per kind-shaped stream, merge lazily, and yield StreamEvents.

    Called only after the eager validation pass has succeeded, for
    content='state-changes'. Nothing runs before the first pull. Each
    stream's fold runs with change_scope = its `only` /
    audited-minus-`ignore` / audited change scope (§ Change scope —
    independent of the stream's own `properties` selection,
    `properties` remains the fold's projection) and projection = the
    stream's declared properties, composed by `_compose_stream_query`: its
    render elections, its `where` as a semi-join (§ Row selection), and its
    order key, then tie_ordinal — after copy_rank and row_ordinal over the
    copy-ranked fold (`build_copy_ranked_row_state_events_sql`) only when the
    one-row repeat check (`build_record_id_repeat_sql`, through Emit.query) is
    positive
    (`_kind_stream_fold`). The message key and every published identity
    surface render the event row's own records-row identity cell (NULL when
    the cell is NULL; `_cell_identity_values`); every reference entry renders
    through `identity` (§ Message-key election, § Identity projection);
    absent `keys`, every surface is 'record_id' and rendering is unchanged. The
    after-image's payload keys and the envelope entity value resolve through the
    kind vocabulary and each stream's own `rename` / `kind_label`
    (§ Output-name resolution, § Kind vocabulary); route_table is
    unaffected.

    Args:
        emit: The open emit (reader + connection).
        anchor: The resolved effective anchor, or None for raw-ns timestamps.
        resolution: The pair's own eager-pass result; its resolved streams
            are the ones read.
        identity: The prebuilt stream identity (`build_stream_identity`).
        start: Inclusive lower bound (ns), or None for tape start.
        end: Exclusive upper bound (ns), or None for tape end.

    Returns:
        An iterator of StreamEvent in global seq order.
    """
    sidecar = emit.sidecar
    sql_by_stream: dict[str, str] = {}
    identity_cells_by_stream: dict[str, dict[str, _WireCell]] = {}
    payload_cells_by_stream: dict[str, dict[str, _WireCell]] = {}
    payload_wires_by_stream: dict[str, dict[str, WireType]] = {}
    kind_by_stream: dict[str, str] = {}
    reference_targets_by_stream: dict[str, dict[str, str]] = {}
    any_kind_references_by_stream: dict[str, tuple[str, ...]] = {}
    output_columns_by_stream: dict[str, list[OutputEntry]] = {}
    key_output_key_by_stream: dict[str, str] = {}
    envelope_kind_by_stream: dict[str, str] = {}
    known_kinds = frozenset(sidecar.record_kinds())

    for stream in resolution.streams:
        assert isinstance(stream, KindStream)
        kind = stream.kind
        fold, tail = _kind_stream_fold(emit, stream, resolution)
        kind_by_stream[stream.name] = kind
        reference_targets_by_stream[stream.name] = kind_reference_targets(
            sidecar, kind, stream.properties, known_kinds
        )
        any_kind_references_by_stream[stream.name] = kind_any_kind_references(
            sidecar, kind, stream.properties
        )
        projection = resolution.identity_by_stream[stream.name]
        output_columns = _stream_output_columns(sidecar, stream, resolution)
        output_columns_by_stream[stream.name] = output_columns
        surface_columns: dict[str, str] = {
            surface: _cell_column(surface)
            for surface in _cell_surfaces(projection.published)
        }
        seam = _build_render_seam(
            sidecar, stream, anchor, output_columns, surface_columns
        )
        sql_by_stream[stream.name] = _compose_stream_query(fold, seam, tail)
        identity_cells_by_stream[stream.name] = _wire_cells(
            seam, fold.col_names, surface_columns
        )
        payload_cells_by_stream[stream.name] = _payload_cells(
            seam, fold.col_names, output_columns
        )
        payload_wires_by_stream[stream.name] = _entry_wires(output_columns, "payload")
        key_output_key_by_stream[stream.name] = resolve_identity_output_key(
            stream.rename, projection.elected
        )
        envelope_kind_by_stream[stream.name] = resolve_stream_envelope_kind(
            stream.kind_label, resolution.kind_vocabulary, kind
        )

    seq = 0
    for _merge_key, row, stream_name in _merge_stream_rows(emit, sql_by_stream, end):
        seq += 1

        op = str(row[_IDX_OP])
        record_id = str(row[_IDX_RECORD_ID])
        event_sim_time = cast(int, row[_IDX_EVENT_SIM_TIME])
        kind = kind_by_stream[stream_name]
        wires = payload_wires_by_stream[stream_name]

        projection = resolution.identity_by_stream[stream_name]
        identity_values = _cell_identity_values(
            row, record_id, projection.published, identity_cells_by_stream[stream_name]
        )
        key_value = identity_values[projection.elected]

        after = (
            None
            if op == "d"
            else _build_after_image(row, payload_cells_by_stream[stream_name])
        )
        after = _translate_reference_columns(
            after,
            reference_targets_by_stream[stream_name],
            resolution.election,
            identity,
            wires,
        )
        after = _translate_any_kind_references(
            after,
            any_kind_references_by_stream[stream_name],
            known_kinds,
            resolution.election,
            resolution.kind_vocabulary,
            identity,
            wires,
        )
        after = _apply_output_columns(
            after, output_columns_by_stream[stream_name], identity_values
        )
        if start is not None and event_sim_time < start:
            continue
        ts = render_ts(event_sim_time, anchor)

        attrs = route_attributes(kind)

        yield StreamEvent(
            seq=seq,
            op=op,  # type: ignore[arg-type]
            kind=envelope_kind_by_stream[stream_name],
            record_id=record_id,
            event_sim_time=event_sim_time,
            ts=ts,
            after=after,
            topic=stream_name,
            route_table=attrs["route_table"],
            key_column=key_output_key_by_stream[stream_name],
            key_value=key_value,
        )


def _iter_membership_streams_inner(
    emit: "Emit",
    anchor: "EffectiveAnchor | None",
    resolution: StreamResolution,
    identity: StreamIdentity,
    start: int | None,
    end: int | None,
) -> Iterator[StreamEvent]:
    """Read one query per membership-shaped stream, merge lazily, and yield events.

    Called only after the eager validation pass has succeeded, for
    content='membership-events'. Nothing runs before the first pull. Each
    stream's query is composed by `_compose_stream_query`: its render
    elections, its owner `where` as a semi-join (§ Row selection) — every
    `join`/`leave` of a non-satisfying owner's collection is absent — and
    the membership fold's own order key, join_index before the field tail. Renders the
    owner's elected key and every published owner identity surface, and
    translates every reference-valued member field to its member row's own
    kind's elected surface, through `identity` and the resolution's
    election (§ Message-key election, § Identity projection); absent
    `keys`, every surface is 'record_id' and rendering is unchanged. The
    after-image's payload keys, its `<f>_kind` values, and the envelope
    entity value resolve through the kind vocabulary and each stream's own
    `rename` / `kind_label` (§ Output-name resolution, § Kind vocabulary);
    route_table is unaffected.

    Args:
        emit: The open emit (reader + connection).
        anchor: The resolved effective anchor, or None for raw-ns timestamps.
        resolution: The pair's own eager-pass result; its resolved streams
            are the ones read.
        identity: The prebuilt stream identity (`build_stream_identity`).
        start: Inclusive lower bound (ns), or None for tape start.
        end: Exclusive upper bound (ns), or None for tape end.

    Returns:
        An iterator of StreamEvent in global seq order.
    """
    sidecar = emit.sidecar
    known_kinds = frozenset(sidecar.record_kinds())
    sql_by_stream: dict[str, str] = {}
    payload_cells_by_stream: dict[str, dict[str, _WireCell]] = {}
    payload_wires_by_stream: dict[str, dict[str, WireType]] = {}
    identity_wires_by_stream: dict[str, dict[str, WireType]] = {}
    owner_kind_by_stream: dict[str, str] = {}
    property_by_stream: dict[str, str] = {}
    reference_fields_by_stream: dict[str, frozenset[str]] = {}
    output_columns_by_stream: dict[str, list[OutputEntry]] = {}
    key_output_key_by_stream: dict[str, str] = {}
    envelope_kind_by_stream: dict[str, str] = {}

    for stream in resolution.streams:
        assert isinstance(stream, MembershipStream)
        owner_kind = stream.membership.kind
        property_name = stream.membership.property
        fold = _build_stream_fold(sidecar, stream, resolution)
        owner_kind_by_stream[stream.name] = owner_kind
        property_by_stream[stream.name] = property_name
        reference_fields_by_stream[stream.name] = frozenset(
            membership_reference_fields(
                sidecar.membership_table(owner_kind, property_name)
            )
        ) & set(stream.fields)
        owner_identity = resolution.identity_by_stream[stream.name]
        output_columns = _stream_output_columns(sidecar, stream, resolution)
        output_columns_by_stream[stream.name] = output_columns
        seam = _build_render_seam(sidecar, stream, anchor, output_columns, {})
        sql_by_stream[stream.name] = _compose_stream_query(fold, seam, "after_image")
        payload_cells_by_stream[stream.name] = _payload_cells(
            seam, fold.col_names, output_columns
        )
        payload_wires_by_stream[stream.name] = _entry_wires(output_columns, "payload")
        identity_wires_by_stream[stream.name] = _entry_wires(output_columns, "identity")
        key_output_key_by_stream[stream.name] = resolve_identity_output_key(
            stream.rename, owner_identity.elected
        )
        envelope_kind_by_stream[stream.name] = resolve_stream_envelope_kind(
            stream.kind_label, resolution.kind_vocabulary, owner_kind
        )

    seq = 0
    for _merge_key, row, stream_name in _merge_stream_rows(emit, sql_by_stream, end):
        seq += 1

        op = str(row[_IDX_OP])
        record_id = str(row[_IDX_RECORD_ID])
        event_sim_time = cast(int, row[_IDX_EVENT_SIM_TIME])
        owner_kind = owner_kind_by_stream[stream_name]
        property_name = property_by_stream[stream_name]

        owner_identity = resolution.identity_by_stream[stream_name]
        identity_values = _indexed_identity_values(
            record_id,
            owner_identity.published,
            owner_kind,
            identity,
            identity_wires_by_stream[stream_name],
        )
        key_value = identity_values[owner_identity.elected]

        after = _build_after_image(row, payload_cells_by_stream[stream_name])
        reference_fields = reference_fields_by_stream[stream_name]
        after = _translate_membership_member_fields(
            after,
            reference_fields,
            resolution.election,
            identity,
            known_kinds,
            payload_wires_by_stream[stream_name],
        )
        after = _apply_kind_vocabulary_to_member_fields(
            after, reference_fields, resolution.kind_vocabulary
        )
        published = _apply_output_columns(
            after, output_columns_by_stream[stream_name], identity_values
        )
        if start is not None and event_sim_time < start:
            continue
        ts = render_ts(event_sim_time, anchor)

        attrs = membership_route_attributes(owner_kind, property_name)

        yield StreamEvent(
            seq=seq,
            op=op,  # type: ignore[arg-type]
            kind=envelope_kind_by_stream[stream_name],
            record_id=record_id,
            event_sim_time=event_sim_time,
            ts=ts,
            after=published,
            topic=stream_name,
            route_table=attrs["route_table"],
            key_column=key_output_key_by_stream[stream_name],
            key_value=key_value,
        )


def iter_stream_events(
    emit: "Emit",
    config: "StreamConfig",
    anchor: "EffectiveAnchor | None",
    notice_sink: "NoticeSink",
) -> Iterator[StreamEvent]:
    """Yield the stream's events in canonical total order with seq stamped.

    Split into two phases: an eager validation pass that runs at call time
    (before the first next()) and reads no emit rows, then an inner
    generator that reads lazily, in batches: one query per declared stream
    (kind-shaped: change scope = its `only` / audited-minus-`ignore` /
    audited property set — the audited default, unset, is byte-identical to
    the shipped full-property-set invocation; projection = the stream's
    declared properties; membership-shaped: unchanged), its `where` / owner
    selection a semi-join (§ Row selection), its order stated once at its
    outermost SELECT, each read through Emit.query_batches; then lazily
    k-way-merges under (event_sim_time, event_class, stream_name, record_id),
    stamps seq, renders ts, stamps topic = the declaring stream's name and
    route_table = the per-event leaf, and yields StreamEvents. Between the
    two, at call time, the streaming pre-pass (`build_stream_identity`)
    guards and builds every identity index with `notice_sink`, so a broken
    elected key notices (marked bundle) or refuses (unmarked) before the
    first event, a value a `duration` or `bool_parse` cannot publish refuses an
    unmarked bundle, and a `json_keys` key no value has and a field whose events carry a
    value as text are noticed there too.

    See § Ordering and `seq`, § Timestamp rendering, § Business Rules,
    § Message-key election.

    Args:
        emit: The open emit (reader + connection).
        config: The validated streaming configuration.
        anchor: The resolved effective anchor, or None.
        notice_sink: The caller-supplied notice receiver (required — a caller
            wanting silence passes a discarding sink).

    Returns:
        An iterator of StreamEvent in global seq order.

    Raises:
        ExportError: An eager business rule failed — message leads with the
            offending stream's name. Raised at call time, before the first
            next().
        TemporalClassUnavailableError: Propagated from the slice_only check.
        ElectionKindUnknown: A `keys` entry names no declared records kind.
        ElectionPresentationUndeclared: A kind elects or a stream publishes
            presentation_id without a presentation_keys claim.
        StreamIdentityMissingElected: A stream's declared `identity` omits
            its elected surface.
        StreamIdentityUnavailable: A stream publishes presentation_id on a
            kind that mints no surrogate.
        StreamPropertyNotAddressable: A kind-shaped stream's `properties`
            names an identity surface.
        StreamRenameUnresolvable: A stream's rename key names no selected
            property / field, or its `{id, kind}` entry no reference pair.
        StreamKindFieldRequired: A stream's rename drops the kind field of a
            reference that may name more than one kind.
        StreamOutputNameCollision: Two of a stream's output keys collide, or
            one collides with a reserved name.
        StreamKindLabelUnknown: A `kind_labels` key names no sidecar kind.
        StreamKindLabelCollision: A label or a per-stream `kind_label`
            equals a different kind's rendered name.
        StreamWhereNotConstant, StreamWhereColumnUnresolved,
            PredicateValueUncastable, PredicateValueOutsideDomain,
            PredicateSelectsNothing: A stream's `where` resolution fails.
        ElectedKeyDuplicate: An elected key the streams render is not a
            bijection on record_id, and the bundle is unmarked.
        DurationNotWhole, BoolTextUnmatched: A stream's `duration` or
            `bool_parse` cannot publish a value it can show, and the bundle is
            unmarked.
        RunDatabaseError: A pre-pass query fails.
    """
    resolution = resolve_streams(emit, config, anchor, notice_sink)
    identity = build_stream_identity(emit, resolution, notice_sink)
    return iter_resolved_stream_events(
        emit, config, anchor, resolution, identity, None, None
    )


def iter_resolved_stream_events(
    emit: "Emit",
    config: "StreamConfig",
    anchor: "EffectiveAnchor | None",
    resolution: StreamResolution,
    identity: StreamIdentity,
    start: int | None,
    end: int | None,
) -> Iterator[StreamEvent]:
    """Yield bounded events under a pre-resolved eager pass, reading lazily.

    The post-pass half of iter_stream_events. Each declared stream is one
    query, built in this order: its fold with ordered=False; its render
    elections; its selection as `record_id IN (spine)`; an ORDER BY of the
    stream's order key at the outermost SELECT, over the fold's values
    before rendering (`_compose_stream_query`). Kind stream key:
    (event_sim_time, event_class, record_id), then, only when the kind's
    one-row repeat check (`build_record_id_repeat_sql`) is positive,
    copy_rank — the fold read through
    `build_copy_ranked_row_state_events_sql` over the stream's projected
    properties and no identity column, ordering copies
    exactly as each after-image column in fold column order as VARCHAR
    NULLS FIRST would. Membership stream key: the membership fold's own
    key, (event_sim_time, event_class, record_id, join_index), then the
    field tail. Each query is read through
    Emit.query_batches(sql, (), _BATCH_ROWS). The streams merge with
    heapq.merge on (event_sim_time, event_class, stream_name, record_id),
    stable within a stream; seq is stamped 1, 2, … over the in-scope events.
    Pure row selection by [start, end): every surviving event, seq included,
    is byte-identical to its (None, None) self; the first event of a
    bounded ask carries seq = 1 + N, N = the in-scope events strictly before
    start. Reading stops at the first event with event_sim_time >= end, and
    every cursor the answer opened is released when it stops, is exhausted,
    or is closed. No cursor opens before the first pull. Bounds are total:
    any int pair is a legal selection (start > end selects nothing); the
    seam's PlaybackError bound check is the head's, not the engine's. Emits
    no notices, re-runs no gates and builds no identity index; `resolution`
    must be resolve_streams(emit, config, ...) for this same pair, and
    `identity` build_stream_identity over it — threading a foreign one is a
    caller error the engine does not detect (streaming.md § Bounded
    reading).

    Args:
        emit: The open emit.
        config: The validated streaming configuration.
        anchor: The resolved effective anchor, or None (raw-ns ts).
        resolution: The pair's own eager-pass result.
        identity: The pair's prebuilt stream identity (`build_stream_identity`).
        start: Inclusive lower bound (ns), or None for tape start.
        end: Exclusive upper bound (ns), or None for tape end.

    Returns:
        An iterator of StreamEvent in canonical order.

    Raises:
        RunDatabaseError: A stream's query fails, raised from the pull that
            ran it.
    """
    if config.content == "membership-events":
        return _iter_membership_streams_inner(
            emit, anchor, resolution, identity, start, end
        )
    return _iter_kind_streams_inner(emit, anchor, resolution, identity, start, end)


def streams_with_events(
    emit: "Emit",
    config: "StreamConfig",
    anchor: "EffectiveAnchor | None",
    notice_sink: "NoticeSink",
) -> frozenset[str]:
    """Return the names of the declared streams that carry at least one event.

    Runs streaming's eager pass (`resolve_streams`, which reads no emit rows),
    then one statement per declared stream, in declaration order, through
    `Emit.query`: `SELECT EXISTS (SELECT 1 FROM (<fold>) WHERE <selection>)`,
    where <fold> is the stream's fold built with ordered=False and <selection>
    its selection predicates, from the same per-stream builder
    `iter_resolved_stream_events` composes its event query from. No render list,
    no ORDER BY, no `Emit.query_batches`: no event row reaches Python. Answers
    over the whole tape (the (None, None) bounds): a stream is in the answer iff
    `iter_stream_events(emit, config, anchor, ...)` yields an event whose topic
    is its name.

    Args:
        emit: The open emit.
        config: The validated streaming configuration.
        anchor: The resolved effective anchor, or None.
        notice_sink: Receives the eager pass's notices (a caller that already
            ran the pass passes a discarding sink).

    Returns:
        The stream names (= topics) with at least one event.

    Raises:
        ExportError: An eager business rule failed, exactly as
            iter_stream_events raises it at call time.
        RunDatabaseError: A stream's existence statement failed.
    """
    resolution = resolve_streams(emit, config, anchor, notice_sink)
    sidecar = emit.sidecar
    return frozenset(
        stream.name
        for stream in resolution.streams
        if emit.query(
            _compose_existence_query(_build_stream_fold(sidecar, stream, resolution)),
            (),
        )[0][0]
    )


def _snapshot_state_selected_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    state: "Mapping[str, PredicateValue] | None",
    at_sim_time: int,
) -> str | None:
    """The records a kind stream's `state` selects at the seek position T.

    Read where the snapshot's state-at fold reads (`build_state_at_sql` at
    T + 1): the `history` as-of winner at T, or the records cells once T
    reaches the sole branch's slice_at, where the live fold's closing 'r'
    classifies against the cells — so snapshot plus later events equals the
    unseeked stream.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        kind: The stream's kind.
        state: The stream's checked `state` (`_stream_state`), or None.
        at_sim_time: The seek position T (ns), inclusive.

    Returns:
        `build_state_selected_at_sql`'s SELECT, or None when `state` is.
    """
    if state is None:
        return None
    horizon = (
        None if at_sim_time >= branch_slice_at(sidecar, fork_path) else at_sim_time
    )
    return build_state_selected_at_sql(sidecar, fork_path, kind, state, horizon=horizon)


def _iter_kind_snapshot_events(
    emit: "Emit",
    config: "StreamConfig",
    anchor: "EffectiveAnchor | None",
    resolution: StreamResolution,
    identity: StreamIdentity,
    at_sim_time: int,
) -> Iterator[StreamEvent]:
    """Read the seek snapshot phase for content='state-changes', lazily.

    One 'r' event per record live at T (created_sim_time <= T, not
    deactivated at any instant <= T — compaction semantics) per covering
    stream, ordered (stream_name ASC, record_id ASC). Per stream, in
    stream-name order, one query (`_compose_snapshot_query`): the state-at
    fold (`build_state_at_sql`, ordered=False) at the exclusive horizon
    T + 1 — which renders T's own creation, history, and deactivation
    points inclusive — wrapped by the stream's render seam, filtered
    in SQL to the rows active at T, to the selection spine and, under a
    `state` selector, to the records selected at T
    (`_snapshot_state_selected_sql`), ordered by
    record_id (the after-image tail, then a published creation instant, only
    when the kind's one-row repeat check, `build_record_id_repeat_sql`, is
    positive), read
    through Emit.query_batches. The fold carries `record_index` when the
    stream publishes it (`_carried_identity`), so every published identity
    surface renders the row's own records cell, as a live event's does; the
    state-at row itself carries the creation instant. Each
    row then runs the same
    reference-translation / output-column / identity-rendering pipeline a
    'c'/'u' after-image runs, so the image is identical to a same-instant
    change event's, render included (stream-playback.md § Seek). seq is shared by the
    whole phase: the count of in-scope events with event_sim_time <= T (0
    when the phase precedes every event), read by draining the engine's
    own bounded resolved iterator over (None, T + 1) — the same
    seq-stamping pass, never re-derived — whose cursors are released
    before the first snapshot row is read. Called only for
    content='state-changes'; iter_resolved_snapshot_events short-circuits
    membership-events to empty.

    Args:
        emit: The open emit.
        config: The validated streaming configuration.
        anchor: The resolved effective anchor, or None.
        resolution: The pair's own eager-pass result (resolve_streams).
        identity: The pair's prebuilt stream identity.
        at_sim_time: The snapshot position T (ns), inclusive.

    Returns:
        An iterator of 'r' StreamEvents, possibly empty.
    """
    sidecar = emit.sidecar
    fork_path = resolution.fork_path
    election = resolution.election
    known_kinds = frozenset(sidecar.record_kinds())
    horizon_ns = at_sim_time + 1

    seq = sum(
        1
        for _ in iter_resolved_stream_events(
            emit, config, anchor, resolution, identity, None, horizon_ns
        )
    )
    ts = render_ts(at_sim_time, anchor)

    for stream in sorted(resolution.streams, key=lambda s: s.name):
        assert isinstance(stream, KindStream)
        kind = stream.kind
        properties = frozenset(stream.properties)
        projection = resolution.identity_by_stream[stream.name]
        record_identity = _carried_identity(projection.published)

        after_image_cols = resolve_stream_columns(
            sidecar, kind, properties, record_identity
        )
        col_names = list(STATE_AT_COLUMNS) + after_image_cols[1:]
        output_columns = _stream_output_columns(sidecar, stream, resolution)
        surface_columns: dict[str, str] = {
            surface: surface for surface in _cell_surfaces(projection.published)
        }
        seam = _build_render_seam(
            sidecar, stream, anchor, output_columns, surface_columns
        )
        identity_cells = _wire_cells(seam, col_names, surface_columns)
        payload_cells = _payload_cells(seam, col_names, output_columns)
        wires = _entry_wires(output_columns, "payload")

        state_sql = build_state_at_sql(
            sidecar,
            fork_path,
            kind,
            properties,
            horizon_ns,
            ordered=False,
            record_identity=record_identity,
        )
        selection = resolution.selection_by_stream[stream.name]
        sql = _compose_snapshot_query(
            state_sql,
            col_names,
            seam,
            selection,
            _snapshot_state_selected_sql(
                sidecar, fork_path, kind, _stream_state(selection), at_sim_time
            ),
            "after_image" if record_id_repeats(emit, fork_path, kind) else None,
        )

        reference_targets = kind_reference_targets(
            sidecar, kind, stream.properties, known_kinds
        )
        any_kind_references = kind_any_kind_references(sidecar, kind, stream.properties)
        key_output_key = resolve_identity_output_key(stream.rename, projection.elected)
        envelope_kind = resolve_stream_envelope_kind(
            stream.kind_label, resolution.kind_vocabulary, kind
        )
        route_table = route_attributes(kind)["route_table"]

        for row in _iter_query_rows(emit, sql):
            record_id = str(row[_IDX_RECORD_ID])
            identity_values = _cell_identity_values(
                row, record_id, projection.published, identity_cells
            )
            key_value = identity_values[projection.elected]

            after = _translate_reference_columns(
                _build_after_image(row, payload_cells),
                reference_targets,
                election,
                identity,
                wires,
            )
            after = _translate_any_kind_references(
                after,
                any_kind_references,
                known_kinds,
                election,
                resolution.kind_vocabulary,
                identity,
                wires,
            )
            after = _apply_output_columns(after, output_columns, identity_values)

            yield StreamEvent(
                seq=seq,
                op="r",
                kind=envelope_kind,
                record_id=record_id,
                event_sim_time=at_sim_time,
                ts=ts,
                after=after,
                topic=stream.name,
                route_table=route_table,
                key_column=key_output_key,
                key_value=key_value,
            )


def iter_resolved_snapshot_events(
    emit: "Emit",
    config: "StreamConfig",
    anchor: "EffectiveAnchor | None",
    resolution: StreamResolution,
    identity: StreamIdentity,
    at_sim_time: int,
) -> Iterator[StreamEvent]:
    """Yield the seek snapshot phase: one 'r' event per record live at T
    per covering stream, ordered (stream_name ASC, record_id ASC).

    state-changes content: a record is live iff created_sim_time <= T and
    not deactivated at any instant <= T (compaction semantics). Each 'r'
    carries op='r', seq = N (the internal count of in-scope events with
    event_sim_time <= T; 0 when the phase precedes every event; shared by
    the whole phase), event_sim_time = T, ts = T rendered under `anchor`,
    and after = the record's full published image at T — the state fold
    over the kind's full tracked + constant property set, projected through
    the stream's identity projection, properties, renames, vocabulary,
    codec and render elections exactly as a 'c'/'u' image (stream-playback.md § Seek).
    Change scope does not narrow the 'r' set or image. Per stream, in
    stream-name order, one state-at query at horizon T + 1, filtered in SQL
    to the rows active at T, to the selection spine and, under a `state`
    selector, to the records selected at T, ordered by record_id
    (then, only when the kind's records table repeats a record_id, each
    after-image column as VARCHAR NULLS FIRST and a published creation
    instant), read through
    Emit.query_batches; the `seq` count's cursors are released before the
    first snapshot row is read. membership-events content: yields nothing
    (an append-only fact log has no per-key state), so the head's seek is
    content-uniform: chain(this, events(T + 1, end)). Total over any int T
    (T < 0 selects nothing); the PlaybackError check is the head's.
    Lazy; no notices.

    Args:
        emit: The open emit.
        config: The validated streaming configuration.
        anchor: The resolved effective anchor, or None.
        resolution: The pair's own eager-pass result (resolve_streams).
        identity: The pair's prebuilt stream identity (`build_stream_identity`).
        at_sim_time: The snapshot position T (ns), inclusive.

    Returns:
        An iterator of 'r' StreamEvents, possibly empty.

    Raises:
        RunDatabaseError: A query fails, raised from the pull that ran it.
    """
    if config.content == "membership-events":
        return iter(())
    return _iter_kind_snapshot_events(
        emit, config, anchor, resolution, identity, at_sim_time
    )


def build_topic_set(config: "StreamConfig") -> tuple[str, ...]:
    """The run's topic set: the declared stream names, in declaration order.

    Pure function of the config — declared intent, not observed rows, drives
    topic existence (the declared-but-empty guarantee is keyed on this set).
    Names are unique by the stream_names_unique validator, so the tuple is
    duplicate-free by construction.

    Args:
        config: The validated streaming configuration.

    Returns:
        Each stream's `name`, config order.
    """
    return tuple(stream.name for stream in config.streams)
