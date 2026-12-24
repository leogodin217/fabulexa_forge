"""Tier-2 render surface: pure per-event StreamEvent -> bytes/timestamp/schema.

`resolve_stream_render` is self-vetting: it runs the same eager
business-rule pass `open_stream_playback` runs (`resolve_streams`), so a
render resolves with no head open, then enforces the format's own
resolve-time gates (`debezium` requires a resolved anchor and a declared
`debezium` block) and builds the per-stream naming/schema state once.
`StreamRender` is thereafter a pure per-event function: `render_bytes`,
`render_key_bytes`, `timestamp_ms`, `value_schema_for` — plus the one
run-level accessor, `value_schemas`, the declared-domain schema map itself
(for a registry-registering adapter that pre-registers what the messages
embed before the first event is pulled).

Builds the `(topic, table-identity value)` schema map from `debezium.py`'s
pure builders — schemas are keyed by `(topic, leaf)` so overlapping streams
sharing one leaf embed distinct schemas. Every leaf is config-derived (the
kind, or a membership's `<owner>__<property>`), so the map is total over the
head's events.

Layer-direction invariant: tier-2 sibling of `shaped.py` / `stream.py` —
imports `config` and streaming's pure surfaces only (`engine`'s
`resolve_streams`, `build_topic_set`; `presentation`; `wire`; `jsonl`;
`debezium`; `encoding`),
never `driver`, `kafka_sink`, `pacer`.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import TYPE_CHECKING, Literal

from fabulexa_forge.config.models import KindStream, MembershipStream
from fabulexa_forge.errors import ExportError
from fabulexa_forge.exporters.streaming.debezium import (
    build_debezium_value_schema,
    rebased_epoch_ms,
    render_debezium_message,
    resolve_table_identity,
)
from fabulexa_forge.exporters.streaming.encoding import encode_pinned
from fabulexa_forge.exporters.streaming.engine import StreamResolution, resolve_streams
from fabulexa_forge.exporters.streaming.jsonl import (
    render_jsonl_object,
    resolve_entity_field,
)
from fabulexa_forge.exporters.streaming.presentation import (
    column_elections,
    resolve_membership_output_columns,
    resolve_stream_output_columns,
)
from fabulexa_forge.exporters.streaming.routing import (
    membership_route_attributes,
    route_attributes,
)
from fabulexa_forge.exporters.streaming.wire import STRING_WIRE

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import DebeziumSourceIdentity, StreamConfig
    from fabulexa_forge.exporters.streaming.types import StreamEvent
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader.emit import Emit

_DEBEZIUM_REQUIRES_CONFIG_MSG = (
    "format 'debezium' requires a 'debezium' config block with a 'source' identity"
    " (connector, name, db, schema, version)"
)

_DEBEZIUM_REQUIRES_ANCHOR_MSG = (
    "format 'debezium' requires a resolved effective anchor"
    " (set rebase.base_date / rebase.timezone, or rely on the sidecar runtime anchor);"
    " ts_ms must be epoch-milliseconds"
)

_TIMESTAMP_MS_REQUIRES_ANCHOR_MSG = (
    "timestamp_ms requires a render resolved with a resolved effective anchor"
    " (the render-scoped anchor rule); jsonl is the only anchorless render"
)

_SchemaKey = tuple[str, str]
"""A (topic, table-identity value) pair — the schema map's key."""


def _build_schema_map_kinds(
    emit: "Emit",
    resolution: StreamResolution,
    streams: "list[KindStream]",
    source_identity: "DebeziumSourceIdentity",
    table_identity: str,
) -> dict[_SchemaKey, dict[str, object]]:
    """Build the (topic, leaf) -> value schema map for state-changes content.

    Args:
        emit: The open emit.
        resolution: The pair's own eager-pass result.
        streams: The kind-shaped streams, as the eager pass resolved them.
        source_identity: The masquerade source identity.
        table_identity: 'source_table' or 'topic'.

    Returns:
        Mapping (topic, table-identity value) -> value_schema dict; one
        entry per declared stream.
    """
    schema_map: dict[_SchemaKey, dict[str, object]] = {}
    for stream in streams:
        identity = resolution.identity_by_stream[stream.name]
        columns = [
            (entry.output_key, entry.wire.connect)
            for entry in resolve_stream_output_columns(
                emit.sidecar,
                stream.kind,
                stream.properties,
                stream.rename,
                identity,
                stream.created_sim_time,
                column_elections(stream),
                resolution.election,
            )
        ]
        leaf = (
            stream.name
            if table_identity == "topic"
            else route_attributes(stream.kind)["route_table"]
        )
        schema_map[(stream.name, leaf)] = build_debezium_value_schema(
            table=leaf,
            columns=columns,
            source_name=source_identity.name,
            connector=source_identity.connector,
        )
    return schema_map


def _build_schema_map_membership(
    emit: "Emit",
    resolution: StreamResolution,
    streams: "list[MembershipStream]",
    source_identity: "DebeziumSourceIdentity",
    table_identity: str,
) -> dict[_SchemaKey, dict[str, object]]:
    """Build the (topic, leaf) -> value schema map for membership-events content.

    Each schema's columns are `event` (a string), then the naming authority's
    entries, each its output key and Connect type — the owner identity entries,
    `join_index`, the selected fields — so the schema equals the after-image
    the engine renders.

    Args:
        emit: The open emit.
        resolution: The pair's own eager-pass result.
        streams: The membership-shaped streams, as the eager pass resolved
            them.
        source_identity: The masquerade source identity.
        table_identity: 'source_table' or 'topic'.

    Returns:
        Mapping (topic, table-identity value) -> value_schema dict; one
        entry per declared stream.
    """
    schema_map: dict[_SchemaKey, dict[str, object]] = {}
    for stream in streams:
        owner_identity = resolution.identity_by_stream[stream.name]
        attrs = membership_route_attributes(
            stream.membership.kind, stream.membership.property
        )
        leaf = stream.name if table_identity == "topic" else attrs["route_table"]
        payload_columns = [
            (entry.output_key, entry.wire.connect)
            for entry in resolve_membership_output_columns(
                emit.sidecar,
                stream.membership,
                stream.fields,
                stream.rename,
                owner_identity,
                column_elections(stream),
                resolution.election,
            )
        ]
        columns = [("event", STRING_WIRE.connect), *payload_columns]
        schema_map[(stream.name, leaf)] = build_debezium_value_schema(
            table=leaf,
            columns=columns,
            source_name=source_identity.name,
            connector=source_identity.connector,
        )
    return schema_map


def _build_schema_map(
    emit: "Emit",
    config: "StreamConfig",
    resolution: StreamResolution,
    source_identity: "DebeziumSourceIdentity",
    table_identity: str,
) -> dict[_SchemaKey, dict[str, object]]:
    """Build the run's full (topic, table-identity value) schema map.

    Dispatches on `config.content`; either content builds one entry per
    declared stream, over the resolution's resolved streams (so a column a
    marked bundle lacks is in no schema, as in no after-image) — the
    (topic, leaf) keying that keeps overlapping streams sharing one leaf from
    colliding.

    Args:
        emit: The open emit.
        config: The validated streaming configuration.
        resolution: The pair's own eager-pass result (resolve_streams).
        source_identity: The masquerade source identity.
        table_identity: 'source_table' or 'topic'.

    Returns:
        Mapping (topic, table-identity value) -> value_schema dict.
    """
    if config.content == "membership-events":
        membership_streams = [
            stream
            for stream in resolution.streams
            if isinstance(stream, MembershipStream)
        ]
        return _build_schema_map_membership(
            emit, resolution, membership_streams, source_identity, table_identity
        )
    kind_streams = [
        stream for stream in resolution.streams if isinstance(stream, KindStream)
    ]
    return _build_schema_map_kinds(
        emit, resolution, kind_streams, source_identity, table_identity
    )


class StreamRender:
    """The pure per-event format render: StreamEvent -> message body bytes,
    key bytes, and record timestamp.

    One event yields one body byte sequence regardless of sink; the bytes
    equal the shipped sinks' per-message bytes outside the two declared
    schema-identity fixes (line sinks add their one trailing newline; the
    Kafka sink uses them verbatim).
    """

    def __init__(
        self,
        fmt: Literal["jsonl", "debezium"],
        anchor: "EffectiveAnchor | None",
        table_identity: str | None,
        source_identity: "DebeziumSourceIdentity | None",
        schema_map: "dict[_SchemaKey, dict[str, object]] | None",
        entity_field: str | None,
    ) -> None:
        self._fmt = fmt
        self._anchor = anchor
        self._table_identity = table_identity
        self._source_identity = source_identity
        self._schema_map = schema_map
        self._entity_field = entity_field

    def render_bytes(self, event: "StreamEvent") -> bytes:
        """The message body: UTF-8 pinned-encoder JSON of the format's
        rendered object ({seq, op, ts, <entity field>, key, after} for jsonl, the
        entity field as the config names or drops it; the Debezium value
        message, schema-wrapped when enabled, for debezium).

        Args:
            event: The event to render.

        Returns:
            The message body bytes, unframed.
        """
        if self._fmt == "jsonl":
            return encode_pinned(render_jsonl_object(event, self._entity_field)).encode(
                "utf-8"
            )

        assert self._source_identity is not None
        assert self._table_identity is not None
        table = resolve_table_identity(event, self._table_identity)
        ts_ms = self.timestamp_ms(event)
        value_schema = self.value_schema_for(event)
        msg = render_debezium_message(
            event, ts_ms, self._source_identity, table, value_schema
        )
        return encode_pinned(msg).encode("utf-8")

    def render_key_bytes(self, event: "StreamEvent") -> bytes:
        """The message key: UTF-8 pinned-encoder JSON of the one-entry
        elected key map {key_column: key_value}.

        Args:
            event: The event to render.

        Returns:
            The key bytes, unframed.
        """
        return encode_pinned({event.key_column: event.key_value}).encode("utf-8")

    def timestamp_ms(self, event: "StreamEvent") -> int:
        """The Kafka record timestamp: the rebased event instant in epoch
        milliseconds under the render's anchor — the shipped
        integer-truncation rule (anchor start-instant epoch-ns plus
        event_sim_time, floor-divided to ms), byte-for-byte the timestamp
        the shipped Kafka sink stamps today.

        Args:
            event: The event to stamp.

        Returns:
            Epoch-milliseconds (UTC) of the rebased instant.

        Raises:
            ExportError: The render was resolved with anchor=None — the
                render surface's own anchor-requirement rule (jsonl is the
                only anchorless render; the shipped sink- and format-scoped
                identities do not cover a sink-free render).
        """
        if self._anchor is None:
            raise ExportError(_TIMESTAMP_MS_REQUIRES_ANCHOR_MSG)
        return rebased_epoch_ms(event.event_sim_time, self._anchor)

    def value_schema_for(self, event: "StreamEvent") -> dict[str, object] | None:
        """The value schema this event's rendered message embeds, resolved
        from the event's own (topic, table-identity value) pair — the
        stream name under table_identity='topic', the route_table leaf
        under 'source_table'; the topic component disambiguates
        overlapping streams sharing a leaf with distinct properties. None
        when fmt='jsonl' or schemas are disabled. Total over the head's
        events.

        Args:
            event: The event whose message's schema to return.

        Returns:
            The Connect value-schema descriptor, or None.
        """
        if self._fmt == "jsonl" or self._schema_map is None:
            return None
        assert self._table_identity is not None
        table = resolve_table_identity(event, self._table_identity)
        return self._schema_map[(event.topic, table)]

    def value_schemas(self) -> "Mapping[_SchemaKey, dict[str, object]]":
        """The run's declared-domain value schemas, keyed by
        (topic, table-identity value) — every schema `value_schema_for` can
        answer from the declared domain, enumerable before the first event
        is pulled so a registry-registering adapter pre-registers what the
        messages will embed. Insertion order is stream declaration order.
        Under 'source_table' one leaf may appear under several topics.
        Empty when fmt='jsonl' or schemas are disabled (no message embeds
        one).

        Returns:
            A read-only view of the declared-domain schema map.
        """
        if self._schema_map is None:
            return MappingProxyType({})
        return MappingProxyType(self._schema_map)


def resolve_stream_render(
    emit: "Emit",
    config: "StreamConfig",
    fmt: Literal["jsonl", "debezium"],
    anchor: "EffectiveAnchor | None",
    notice_sink: "NoticeSink",
) -> StreamRender:
    """Resolve the pure per-event render for one (emit, config, fmt, anchor).

    Builds the naming/schema state once (for jsonl, the run's envelope
    entity field name; for debezium, the (topic, table-identity)-keyed value
    schemas and the table_identity resolution) and enforces the format's
    business rules. Self-vetting: runs streaming's eager business-rule pass
    exactly as open_stream_playback does (sidecar-only, reading no rows),
    so a render resolves with no head open.
    `anchor` is the same resolved anchor the paired head was opened with
    (one run, one anchor — the caller's contract; the seam does not compare).

    Args:
        emit: The open emit (its sidecar, for the eager pass; no replay).
        config: The validated streaming configuration.
        fmt: The output format.
        anchor: The resolved effective anchor, or None.
        notice_sink: Receiver for the eager pass's notices (required — the
            notice-channel contract; a caller composing head and render
            passes one sink to both).

    Returns:
        A StreamRender whose per-event methods are pure functions.

    Raises:
        ExportError: A streaming business rule failed (the eager pass's
            existing gate identities, including the election subclasses, and
            the single-branch guard); or fmt='debezium' with anchor=None
            (the epoch-milliseconds rule), or with no debezium block
            declared (no invented mapping values — the block carries the
            source identity) — the existing error identities, unchanged.
        TemporalClassUnavailableError: Propagated from the eager pass's
            slice_only check (a reader-domain identity, passed through).
    """
    resolution = resolve_streams(emit, config, anchor, notice_sink)

    if fmt == "jsonl":
        return StreamRender(
            fmt="jsonl",
            anchor=anchor,
            table_identity=None,
            source_identity=None,
            schema_map=None,
            entity_field=resolve_entity_field(config.envelope),
        )

    if config.debezium is None:
        raise ExportError(_DEBEZIUM_REQUIRES_CONFIG_MSG)
    if anchor is None:
        raise ExportError(_DEBEZIUM_REQUIRES_ANCHOR_MSG)

    debezium_cfg = config.debezium
    schema_map = (
        _build_schema_map(
            emit, config, resolution, debezium_cfg.source, debezium_cfg.table_identity
        )
        if debezium_cfg.schemas_enable
        else None
    )
    return StreamRender(
        fmt="debezium",
        anchor=anchor,
        table_identity=debezium_cfg.table_identity,
        source_identity=debezium_cfg.source,
        schema_map=schema_map,
        entity_field=None,
    )
