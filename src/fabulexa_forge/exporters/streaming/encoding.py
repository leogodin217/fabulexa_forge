"""Shared pinned JSON encoder for all streaming sinks.

A single byte-stable serializer used by every streaming sink (stdout, file, kafka)
so that a given (event, fmt, anchor, schema) yields byte-identical message bodies
across all sinks.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from operator import add


@dataclass(frozen=True)
class ExactNumber:
    """A decimal number written as its own digits, never through a float."""

    text: str
    """The number's fixed-point text, e.g. '12.50'."""


WireValue = str | int | float | bool | ExactNumber | None
"""One after-image or key value, as the encoder writes it."""

_EXACT_PLACE = '[""]'
"""The text that holds an ExactNumber's place in the encoder's output. No string
can contain it, its quotes being escaped there, and no object forge encodes has a
list of one empty string."""


class _SetAside(threading.local):
    """The ExactNumber texts of the object the calling thread is encoding."""

    def __init__(self) -> None:
        self.texts: list[str] = []
        """In output order; `encode_pinned` empties it before each object."""


_SET_ASIDE = _SetAside()


def _set_aside(value: object) -> list[str]:
    """Keep an ExactNumber's text in `_SET_ASIDE` and encode `_EXACT_PLACE` for
    it: `json` writes no custom number.

    Args:
        value: The value `json` has no form for.

    Returns:
        The list whose JSON text is `_EXACT_PLACE`.

    Raises:
        TypeError: `value` is no ExactNumber.
    """
    if not isinstance(value, ExactNumber):
        raise TypeError(f"{type(value).__name__} is not a JSON value")
    _SET_ASIDE.texts.append(value.text)
    return [""]


_ENCODER = json.JSONEncoder(
    separators=(",", ":"),
    ensure_ascii=False,
    sort_keys=False,
    allow_nan=False,
    default=_set_aside,
)
"""The one encoder: `encode_pinned`'s settings."""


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
        TypeError: A leaf is no JSON value and no ExactNumber.
    """
    texts = _SET_ASIDE.texts
    texts.clear()
    encoded = _ENCODER.encode(obj)
    if not texts:
        return encoded
    first, *rest = encoded.split(_EXACT_PLACE)
    return first + "".join(map(add, texts, rest))
