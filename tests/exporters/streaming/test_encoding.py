"""Tests for the shared pinned encoder (encode_pinned)."""

from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

from fabulexa_forge.exporters.streaming.encoding import ExactNumber, encode_pinned

# ---------------------------------------------------------------------------
# encode_pinned — unit tests
# ---------------------------------------------------------------------------


def test_encode_pinned_compact_separators() -> None:
    """encode_pinned uses compact separators with no inter-token whitespace."""
    result = encode_pinned({"a": 1, "b": 2})
    assert result == '{"a":1,"b":2}'


def test_encode_pinned_no_trailing_newline() -> None:
    """encode_pinned returns no trailing newline."""
    result = encode_pinned({"x": "y"})
    assert not result.endswith("\n")


def test_encode_pinned_ensure_ascii_false() -> None:
    """Non-ASCII characters survive unescaped."""
    result = encode_pinned({"name": "José"})
    assert "José" in result
    assert "\\u" not in result


def test_encode_pinned_construction_order_preserved() -> None:
    """Keys appear in construction (insertion) order, not sorted."""
    obj = {"z": 1, "a": 2, "m": 3}
    result = encode_pinned(obj)
    keys = [k for k in json.loads(result)]
    assert keys == ["z", "a", "m"]


def test_encode_pinned_null_value() -> None:
    """None serializes as JSON null."""
    result = encode_pinned({"after": None})
    assert result == '{"after":null}'


def test_encode_pinned_nested_dict() -> None:
    """Nested dicts are compactly serialized."""
    result = encode_pinned({"key": {"record_id": "abc"}})
    assert result == '{"key":{"record_id":"abc"}}'


def test_encode_pinned_exact_numbers_beside_look_alike_strings() -> None:
    """Each ExactNumber is its own digits in its own place, at any depth, and a
    string that reads like the encoder's placeholder is itself."""
    obj: dict[str, object] = {
        "schema": {"fields": [{"field": "a"}, {"field": ""}]},
        "after": {
            "a": ExactNumber("12.50"),
            "text": '[""]',
            '[""]': "[",
            "empty": "",
            "b": ExactNumber("-0.00"),
        },
        "last": ExactNumber("3"),
    }
    assert encode_pinned(obj) == (
        '{"schema":{"fields":[{"field":"a"},{"field":""}]},'
        '"after":{"a":12.50,"text":"[\\"\\"]","[\\"\\"]":"[","empty":"",'
        '"b":-0.00},"last":3}'
    )


def test_encode_pinned_refuses_a_value_json_has_no_form_for() -> None:
    """A leaf that is no wire value raises, beside an ExactNumber too."""
    with pytest.raises(TypeError):
        encode_pinned({"a": ExactNumber("1"), "b": object()})


def test_encode_pinned_keeps_nothing_of_an_object_it_refused() -> None:
    """The number set aside before the refusal does not reach the next object."""
    with pytest.raises(TypeError):
        encode_pinned({"a": ExactNumber("1"), "b": object()})

    assert encode_pinned({"a": ExactNumber("2")}) == '{"a":2}'


def test_encode_pinned_threads_keep_their_own_numbers() -> None:
    """Objects encoded at the same time each carry their own digits."""

    def encoded(worker: int) -> set[str]:
        leaves = {f"k{index}": ExactNumber(str(worker)) for index in range(20)}
        return {encode_pinned({**leaves}) for _ in range(300)}

    interval = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(encoded, range(4)))
    finally:
        sys.setswitchinterval(interval)

    for worker, texts in enumerate(results):
        assert [set(json.loads(text).values()) for text in texts] == [{worker}]
