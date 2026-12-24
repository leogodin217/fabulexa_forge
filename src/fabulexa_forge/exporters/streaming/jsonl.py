"""JSONL format renderer for the streaming exporter.

Renders StreamEvents as the S1 plain-JSONL object; framing and sink delivery
live in the driver's format-agnostic write_line_stream.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fabulexa_forge.exporters.streaming.types import StreamEvent


def render_jsonl_object(event: "StreamEvent") -> dict[str, object]:
    """Render one event as the S1 plain-JSONL object.

    Shape: {seq, op, ts, kind, key: {<key_column>: <key_value>}, after} — keys
    inserted in exactly that order, which is the serialized order (the sink
    does not sort). The key is the event's elected
    surface — {record_id} under no election (§ Keying), or one entry keyed by
    the elected surface's contract column name. `after` is the reconstructed
    row map (each value a number, boolean or string by its wire type, or null)
    on c/u/r and null on d.
    On 'r' (the snapshot-read op) `after` is the record's full published
    image: on a seek's snapshot 'r', at the snapshot position — `seq` is the
    shared snapshot position N and `ts` renders its read position T; on a
    closing tape's-end 'r', the row's cells at slice_at — `seq` is ordinary
    and `ts` renders slice_at.

    Args:
        event: The event to render.

    Returns:
        A JSON-serializable dict for one newline-delimited record (str / int /
        float / bool / ExactNumber / null leaves only — no native DECIMAL or
        DATE), for `encode_pinned`.
    """
    return {
        "seq": event.seq,
        "op": event.op,
        "ts": event.ts,
        "kind": event.kind,
        "key": {event.key_column: event.key_value},
        "after": event.after,
    }
