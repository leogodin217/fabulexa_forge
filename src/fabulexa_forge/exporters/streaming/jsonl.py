"""JSONL format renderer for the streaming exporter.

Renders StreamEvents as the S1 plain-JSONL object; framing and sink delivery
live in the driver's format-agnostic write_line_stream.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from fabulexa_forge.config.models import StreamEnvelope
    from fabulexa_forge.exporters.streaming.types import StreamEvent


_ENTITY_FIELD: Final = "entity"
"""The format's published name for the field that carries the kind label."""


def resolve_entity_field(envelope: "StreamEnvelope | None") -> str | None:
    """Resolve the run's envelope entity field name.

    Args:
        envelope: The config's `envelope` block, or None when it declares none.

    Returns:
        The declared name; the published name `entity` when no block is
        declared; None when the block drops the field.
    """
    if envelope is None:
        return _ENTITY_FIELD
    return None if envelope.entity is False else envelope.entity


def render_jsonl_object(
    event: "StreamEvent", entity_field: str | None
) -> dict[str, object]:
    """Render one event as the S1 plain-JSONL object.

    Shape: {seq, op, ts, <entity_field>, key: {<key_column>: <key_value>},
    after} — keys inserted in exactly that order, which is the serialized
    order (the sink does not sort). The entity field carries `event.kind`;
    with entity_field None it is absent: {seq, op, ts, key, after}. The key is
    the event's elected surface — {record_id} under no election (§ Keying), or
    one entry keyed by the elected surface's contract column name. `after` is
    the reconstructed row map (each value a number, boolean or string by its
    wire type, or null) on c/u/r and null on d.
    On 'r' (the snapshot-read op) `after` is the record's full published
    image: on a seek's snapshot 'r', at the snapshot position — `seq` is the
    shared snapshot position N and `ts` renders its read position T; on a
    closing tape's-end 'r', the row's cells at slice_at — `seq` is ordinary
    and `ts` renders slice_at.

    Args:
        event: The event to render.
        entity_field: The resolved envelope field name, or None when the
            config drops the field (`resolve_entity_field`).

    Returns:
        A JSON-serializable dict for one newline-delimited record (str / int /
        float / bool / ExactNumber / null leaves only — no native DECIMAL or
        DATE), for `encode_pinned`.
    """
    return {
        "seq": event.seq,
        "op": event.op,
        "ts": event.ts,
        **({} if entity_field is None else {entity_field: event.kind}),
        "key": {event.key_column: event.key_value},
        "after": event.after,
    }
