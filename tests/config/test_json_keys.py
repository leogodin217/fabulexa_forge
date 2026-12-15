"""Parse rules of the `json_keys` election, in every place that takes one: a
source table's and a base table's `render`, a dimensional column's `derived`
and both stream forms' `render`.

Each case is the YAML text an author writes after `json_keys:`, so a key
written with no value reaches the model exactly as YAML delivers it.
"""

from __future__ import annotations

import pytest
import yaml
from pydantic import ValidationError

from fabulexa_forge.config.models import ExportConfig, JsonKeys, StreamConfig

_SOURCE = """
title: Test export
mode: source
source:
  tables:
    - {name: sessions, kind: session, render: {prop__context: {@ELECTION@}}}
"""

_BASE = """
title: Test export
mode: base
base:
  render:
    - {table: records__session, render: {prop__context: {@ELECTION@}}}
"""

_DIMENSIONAL = """
title: Test export
mode: dimensional
dimensional:
  tables:
    - name: sessions
      role: dim
      scd: type1
      source: {grain: records, kind: session}
      key: [id]
      columns:
        - {name: id, from: record_id}
        - {name: details, derived: {@ELECTION@}}
"""

_KIND_STREAM = """
content: state-changes
streams:
  - name: sessions
    kind: session
    properties: [context]
    render: {context: {@ELECTION@}}
"""

_MEMBERSHIP_STREAM = """
content: membership-events
streams:
  - name: waits
    membership: {kind: engine__queue, property: waiters}
    fields: [payload]
    render: {payload: {@ELECTION@}}
"""

_PLACES = {
    "source": _SOURCE,
    "base": _BASE,
    "dimensional": _DIMENSIONAL,
    "kind-stream": _KIND_STREAM,
    "membership-stream": _MEMBERSHIP_STREAM,
}


def _parse(place: str, name: str, fields: str) -> ExportConfig | StreamConfig:
    """Parse `place`'s config with the election `name: {fields}`, the
    dimensional form beside its `from`."""
    if place == "dimensional":
        fields = f"from: prop__context, {fields}"
    text = _PLACES[place].replace("@ELECTION@", f"{name}: {{{fields}}}")
    model = StreamConfig if place.endswith("stream") else ExportConfig
    return model.model_validate(yaml.safe_load(text))


def _elected(config: ExportConfig | StreamConfig) -> JsonKeys:
    """The one election the config carries, wherever it sits."""
    if isinstance(config, StreamConfig):
        render = config.streams[0].render
    elif config.source is not None:
        render = config.source.tables[0].render
    elif config.base is not None:
        assert config.base.render is not None
        render = config.base.render[0].render
    else:
        assert config.dimensional is not None
        derived = config.dimensional.tables[0].columns[1].derived
        assert derived is not None and derived.json_keys is not None
        return derived.json_keys
    assert render is not None
    (election,) = render.values()
    keys = getattr(election, "json_keys")
    assert isinstance(keys, JsonKeys)
    return keys


@pytest.mark.parametrize("place", _PLACES)
@pytest.mark.parametrize(
    ("fields", "keep", "digits"),
    [
        ("keep: [bytes, host]", ["bytes", "host"], None),
        ("round: {bytes: 0, ms: 12}", None, {"bytes": 0, "ms": 12}),
        ("keep: [bytes, host], round: {bytes: 0}", ["bytes", "host"], {"bytes": 0}),
    ],
    ids=["keep", "round", "both"],
)
def test_keep_round_or_both_parse(
    place: str, fields: str, keep: list[str] | None, digits: dict[str, int] | None
) -> None:
    """Either field alone and the two together parse as written; a field not
    written is absent, so `round` alone publishes every key."""
    elected = _elected(_parse(place, "json_keys", fields))

    assert (elected.keep, elected.round) == (keep, digits)


_REFUSED = [
    pytest.param("", "json_keys must set 'keep', 'round' or both", id="neither"),
    pytest.param(
        "keep: []",
        "json_keys.keep must name at least one key"
        " (to publish none, leave the column out)",
        id="empty-keep",
    ),
    pytest.param(
        "keep: [bytes, '']",
        "json_keys.keep: key '' must be non-empty",
        id="empty-key-in-keep",
    ),
    pytest.param(
        "keep: [bytes, host, bytes]",
        "json_keys.keep names 'bytes' more than once",
        id="repeated-key",
    ),
    pytest.param(
        "round: {}", "json_keys.round: leaf map must not be empty", id="empty-round"
    ),
    pytest.param(
        "round: {'': 2}",
        "json_keys.round: keys must be non-empty",
        id="empty-key-in-round",
    ),
    pytest.param(
        "round: {bytes: 13}",
        "json_keys.round: digits for key 'bytes' must be 0..12 (got 13)",
        id="too-many-digits",
    ),
    pytest.param(
        "round: {bytes: -1}",
        "json_keys.round: digits for key 'bytes' must be 0..12 (got -1)",
        id="negative-digits",
    ),
    pytest.param(
        "keep: [bytes], round: {Bytes: 0}",
        "json_keys.round names 'Bytes', which keep leaves out",
        id="round-outside-keep",
    ),
    *(
        pytest.param(
            fields,
            f"json_keys.{field} has no value: name its keys, or remove the field",
            id=case,
        )
        for field, fields, case in (
            ("keep", "keep: , round: {bytes: 0}", "keep-with-no-value"),
            ("keep", "keep: null, round: {bytes: 0}", "null-keep"),
            ("round", "keep: [bytes], round: ", "round-with-no-value"),
            ("round", "keep: [bytes], round: null", "null-round"),
        )
    ),
]


@pytest.mark.parametrize("place", _PLACES)
@pytest.mark.parametrize(("fields", "message"), _REFUSED)
def test_malformed_election_refused(place: str, fields: str, message: str) -> None:
    """Each malformed election is refused with its message in every place; a
    `keep` or `round` with no value is not read as absent."""
    with pytest.raises(ValidationError) as excinfo:
        _parse(place, "json_keys", fields)

    messages = [error["msg"] for error in excinfo.value.errors()]
    assert f"Value error, {message}" in messages


@pytest.mark.parametrize("place", _PLACES)
def test_json_precision_is_an_unknown_key(place: str) -> None:
    """`json_precision` is no name of the election: every place refuses it as
    an extra key."""
    with pytest.raises(ValidationError) as excinfo:
        _parse(place, "json_precision", "bytes: 0")

    refused = [
        error["loc"][-1]
        for error in excinfo.value.errors()
        if error["type"] == "extra_forbidden"
    ]
    assert "json_precision" in refused
