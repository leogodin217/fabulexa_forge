"""A stream's `decimal` election over a readable DOUBLE its DECIMAL cannot hold:
NaN, an infinity, an overflow.

On a bundle `corrupt` marked the value goes out as the text it is, whatever way
the stream is read, and one notice counts the events that carry it. An unmarked
bundle is refused.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.corrupted_marker import mark_bundle
from _support.notices import (
    RecordingNoticeSink,
    discard_notice_sink,
    sent_as_text_counts,
)
from _support.partial_places import sent_as_text
from _support.typed_places import (
    execute,
    read_stream,
    retype,
    run_stream,
    write_bundle,
)
from _support.typed_world import (
    CHANGED_AT,
    DAY_NS,
    PAIRS_TABLE,
    TYPED_SLICE_AT,
    write_typed_pairs_emit,
)

from fabulexa_forge.config.models import StreamConfig
from fabulexa_forge.exporters.streaming.encoding import ExactNumber
from fabulexa_forge.exporters.streaming.engine import iter_stream_events
from fabulexa_forge.playback.stream import open_stream_playback
from fabulexa_forge.reader import RunDatabaseError
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from _support.typed_places import Config

    from fabulexa_forge.exporters.streaming.types import StreamEvent

MONEY = {"decimal": [10, 2]}

UNFIT = {"g0": "nan", "g1": "inf", "g2": "1e40"}
"""Each gadget's `price` from the change, in `history`; g3 keeps its 4.75."""

CELL = "-inf"
"""g2's records cell, which its last `history` value disagrees with."""

_unfit = pytest.mark.nonconformant_emit(
    checks={"C6"}, reason="a cell its history disagrees with draws the closing r"
)

PRICES: Config = {
    "content": "state-changes",
    "streams": [
        {
            "name": "gadgets",
            "kind": "gadget",
            "properties": ["price"],
            "render": {"price": MONEY},
        }
    ],
}


def _write_prices(root: Path) -> Path:
    """The typed world with `UNFIT` and `CELL`, unmarked."""
    bundle = write_bundle(
        root, {(gadget, "price", CHANGED_AT): text for gadget, text in UNFIT.items()}
    )
    cells = {**UNFIT, "g2": CELL}
    execute(
        bundle,
        *(
            f"UPDATE records__gadget SET prop__price = '{text}'"
            f" WHERE record_id = '{gadget}'"
            for gadget, text in cells.items()
        ),
    )
    return bundle


def _images(events: Iterable[StreamEvent], field: str) -> list[tuple[str, object]]:
    """(record, its value of `field`) per after-image, by record."""
    return sorted(
        (event.record_id, event.after[field])
        for event in events
        if event.after is not None
    )


@_unfit
def test_a_kind_stream_sends_the_text_however_it_is_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The export, a bounded play, a seek and the closing `r` carry the same
    text, and the notice counts the export's four events that do."""
    bundle = mark_bundle(_write_prices(tmp_path))
    changed: list[tuple[str, object]] = [*UNFIT.items(), ("g3", ExactNumber("4.75"))]

    assert run_stream(bundle, PRICES, tmp_path / "out") == 0

    assert read_stream(tmp_path / "out", "price") == {
        "g0": [ExactNumber("1.50"), "nan"],
        "g1": [ExactNumber("2.50"), "inf"],
        "g2": [ExactNumber("3.50"), "1e40", CELL],
        "g3": [ExactNumber("4.50"), ExactNumber("4.75")],
    }
    err = capsys.readouterr().err
    assert sent_as_text(err, "gadgets", "price") == [4]
    assert "a value of gadget.price that is not a DOUBLE or does not fit" in err
    assert "DECIMAL(10,2), sent as the text it is" in err
    config = StreamConfig.model_validate(PRICES)
    with open_emit(bundle) as emit:
        head = open_stream_playback(emit, config, None, discard_notice_sink)
        bounded = _images(head.events(CHANGED_AT, CHANGED_AT + 1), "price")
        seek = _images(head.seek(CHANGED_AT, CHANGED_AT + 1), "price")
        closing = _images(head.events(TYPED_SLICE_AT, None), "price")
    assert (bounded, seek, closing) == (changed, changed, [("g2", CELL)])


def test_a_constant_property_sends_the_text(tmp_path: Path) -> None:
    """A property with no `history` is sent and counted from its cells."""
    bundle = write_bundle(tmp_path, {})
    retype(bundle, "records__owner", "prop__name", "DOUBLE")
    execute(
        bundle,
        "UPDATE records__owner SET prop__name ="
        " CASE record_id WHEN 'own01' THEN 'nan'::DOUBLE WHEN 'own02' THEN 2.5 END",
    )
    mark_bundle(bundle)
    stream = {
        "name": "owners",
        "kind": "owner",
        "properties": ["name"],
        "render": {"name": MONEY},
    }
    config = StreamConfig.model_validate({**PRICES, "streams": [stream]})
    sink = RecordingNoticeSink()

    with open_emit(bundle) as emit:
        events = list(iter_stream_events(emit, config, None, sink))

    assert _images(events, "name") == [
        ("own01", "nan"),
        ("own02", ExactNumber("2.50")),
        ("own03", None),
    ]
    assert sent_as_text_counts(sink.notices) == [("owners", "name", 1)]


def test_a_membership_stream_sends_the_text(tmp_path: Path) -> None:
    """A DOUBLE element of one closed interval: its `join` and its `leave` carry
    the text, after a seek between them too, and the notice counts the two
    events."""
    bundle = write_typed_pairs_emit(tmp_path)
    retype(bundle, PAIRS_TABLE, "elem__stake", "DOUBLE")
    execute(
        bundle,
        f"UPDATE {PAIRS_TABLE} SET elem__stake = CASE WHEN record_id = 'x01'"
        " AND join_index = 0 THEN 'inf'::DOUBLE ELSE 1.5 END",
    )
    mark_bundle(bundle)
    stream = {
        "name": "pairs",
        "membership": {"kind": "engine__pairing", "property": "pairs"},
        "fields": ["stake"],
        "render": {"stake": MONEY},
    }
    config = StreamConfig.model_validate(
        {"content": "membership-events", "streams": [stream]}
    )
    sink = RecordingNoticeSink()

    with open_emit(bundle) as emit:
        head = open_stream_playback(emit, config, None, sink)
        events = list(head.events(None, None))
        seek = _images(head.seek(DAY_NS, 3 * DAY_NS + 1), "stake")

    sent = [event.after["stake"] for event in events if event.after is not None]
    assert sent == ["inf", ExactNumber("1.50"), "inf", *[ExactNumber("1.50")] * 6]
    assert seek == [("x01", "inf"), ("x02", ExactNumber("1.50"))]
    assert sent_as_text_counts(sink.notices) == [("pairs", "stake", 2)]


@_unfit
def test_an_unmarked_bundle_is_refused(tmp_path: Path) -> None:
    """The refusal names the stream, the column and the type."""
    config = StreamConfig.model_validate(PRICES)

    with (
        open_emit(_write_prices(tmp_path)) as emit,
        pytest.raises(RunDatabaseError, match=r"'prop__price' on 'gadgets'.*DECIMAL"),
    ):
        list(iter_stream_events(emit, config, None, discard_notice_sink))
