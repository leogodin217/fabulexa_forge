"""Shared pinned JSON encoder for all streaming sinks.

A single byte-stable serializer used by every streaming sink (stdout, file, kafka)
so that a given (event, fmt, anchor, schema) yields byte-identical message bodies
across all sinks.
"""

from __future__ import annotations

import json
from dataclasses import dataclass


@dataclass(frozen=True)
class ExactNumber:
    """A decimal number written as its own digits, never through a float."""

    text: str
    """The number's fixed-point text, e.g. '12.50'."""


WireValue = str | int | float | bool | ExactNumber | None
"""One after-image or key value, as the encoder writes it."""

_ENCODER = json.JSONEncoder(
    separators=(",", ":"), ensure_ascii=False, sort_keys=False, allow_nan=False
)
"""The pinned settings."""


def _encode(value: object) -> str:
    """One JSON value's text, an ExactNumber leaf written as its own digits.

    `json` writes no custom number, so an object holding an ExactNumber is
    written member by member, and only the members holding one are; every other
    value is the encoder's own text.
    """
    if isinstance(value, ExactNumber):
        return value.text
    try:
        return _ENCODER.encode(value)
    except TypeError:
        if not isinstance(value, dict):
            raise
    members = (f"{_ENCODER.encode(key)}:{_encode(item)}" for key, item in value.items())
    return "{" + ",".join(members) + "}"


def encode_pinned(obj: dict[str, object]) -> str:
    """Serialize one JSON object with the pinned deterministic encoder settings.

    The single byte-stable JSON encoder shared by every streaming sink: UTF-8 source
    text, compact separators (',', ':') with no inter-token whitespace,
    ensure_ascii=False, keys left in construction order (sort_keys=False), no trailing
    newline, and no BOM. The jsonl and debezium file/stdout sinks append a single '\\n'
    to frame each record; the kafka sink UTF-8-encodes the returned string as the
    message value (and key) with no framing. Extracting this primitive is what makes a
    given (event, fmt, anchor, schema) yield byte-identical message bodies across the
    stdout, file, and kafka sinks.

    An ExactNumber leaf, at any depth of nested objects, is written as its
    `text`, unquoted. Every other leaf is written as `json.dumps` writes it; a
    float's token is `repr(float)`, which equals DuckDB's text of the DOUBLE.

    Args:
        obj: The rendered event dict (render_jsonl_object / render_debezium_message
            output, or a key object like {"record_id": ...}).

    Returns:
        The compact JSON string for obj, with no trailing newline.

    Raises:
        ValueError: A float leaf is not finite (`encode_wire_value` turns
            non-finite floats into strings, so one reaching here is a forge
            defect).
    """
    return _encode(obj)
