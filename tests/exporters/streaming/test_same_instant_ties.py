"""Same-instant ties in a stream (Claims 12 and 14).

The derivations doc (`docs/architecture/derivations.md` § Same-instant ties
and `docs/architecture/streaming.md` § Cross-stream merge and global `seq`) gives the rule: an instant
where a change-scope property has k `history` rows yields k `u` events in tie
order with consecutive `seq`, the last carrying the as-of winner; a
duplicated record's copy plays all its sub-events before the next copy; no
line and no Debezium schema publishes `tie_ordinal` (or `row_ordinal`); and k
is taken over the change scope, so the projection never adds an event
(Decision 19).

The bundles are corrupt runs over the spanning fixture
(`SPANNING_TIE_BUNDLES`): `collide_o01` (o01 `placed@5, dispatched@30,
delivered@30`), `run_tie_o03` (o03's `run__fulfilment` `1` moved onto 20, a
tie on `run__fulfilment` alone) and `copy_then_collide_o01` (o01's records row
copied exactly, then the collide). On a bundle this small the fold hands its
sub-events on already in tie order, so the tie-order tests also run with the
stream's fold handing its rows on in reverse tie order (`ties_reversed_fold`).
"""

from __future__ import annotations

import dataclasses
import json
from typing import TYPE_CHECKING, Any, cast

import pytest
import yaml
from _support.corrupt_runs import write_spanning_tie_bundles
from _support.fold_order import ties_reversed_fold
from _support.notices import discard_notice_sink

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import StreamConfig
from fabulexa_forge.derivations.row_state_events import (
    ROW_ORDINAL_COLUMN,
    TIE_ORDINAL_COLUMN,
)
from fabulexa_forge.exporters.streaming import engine
from fabulexa_forge.exporters.streaming.driver import stream_export
from fabulexa_forge.exporters.streaming.types import StreamEvent
from fabulexa_forge.playback.stream import open_stream_playback
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path
    from typing import Literal


_SEED = 1
_TIE_INSTANT = 30
_STATE = "state__fulfilment"
_RUN = "run__fulfilment"
_ORDINALS = (TIE_ORDINAL_COLUMN, ROW_ORDINAL_COLUMN)

_DEBEZIUM = """
debezium:
  schemas_enable: true
  source:
    connector: postgres
    name: shop
    db: shop
    schema: public
    version: 2.5.0.Final
"""


def stream_config(properties: tuple[str, ...]) -> StreamConfig:
    """One `order` stream projecting `properties`, with a Debezium block."""
    text = f"""
content: state-changes
streams:
  - name: order
    kind: order
    properties: [{", ".join(properties)}]
{_DEBEZIUM}"""
    return StreamConfig.model_validate(yaml.safe_load(text))


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The spanning fixture's collide, run-tie and copy-then-collide bundles."""
    return write_spanning_tie_bundles(
        tmp_path_factory.mktemp("streaming_ties"),
        ("collide_o01", "run_tie_o03", "copy_then_collide_o01"),
        _SEED,
    )


@pytest.fixture(params=["as_built", "ties_reversed"])
def fold_order(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """The stream's fold as built, or handing its rows on in reverse tie order."""
    if request.param == "ties_reversed":
        monkeypatch.setattr(engine, "build_row_state_events_sql", ties_reversed_fold)


def stream_lines(
    emit_dir: Path,
    config: StreamConfig,
    fmt: Literal["jsonl", "debezium"],
    out: Path,
) -> list[dict[str, object]]:
    """The `order` topic's lines of a file-sink stream export, parsed."""
    out.mkdir()
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        stream_export(emit, config, fmt, "file", out, anchor, discard_notice_sink)
    return [json.loads(line) for line in (out / "order.jsonl").read_text().splitlines()]


def head_events(
    emit_dir: Path, config: StreamConfig, start: int | None, end: int | None
) -> list[StreamEvent]:
    """A stream head's bounded answer over [start, end)."""
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        head = open_stream_playback(emit, config, anchor, discard_notice_sink)
        return list(head.events(start, end))


def seek_events(
    emit_dir: Path, config: StreamConfig, at_sim_time: int
) -> list[StreamEvent]:
    """A stream head's seek to `at_sim_time`, to the tape's end."""
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        head = open_stream_playback(emit, config, anchor, discard_notice_sink)
        return list(head.seek(at_sim_time))


def o01_updates(lines: list[dict[str, object]]) -> list[dict[str, object]]:
    """o01's `u` lines, in stream order — on both collided bundles, every one
    is at the tie instant (the collide moved o01's `delivered@60` onto 30)."""
    return [
        line
        for line in lines
        if line["key"] == {"record_id": "o01"} and line["op"] == "u"
    ]


def after_states(lines: list[dict[str, object]]) -> list[object]:
    """Each line's after-image `state__fulfilment`."""
    afters = [line["after"] for line in lines]
    assert all(isinstance(after, dict) for after in afters)
    return [cast("dict[str, object]", after)[_STATE] for after in afters]


def cast_int(value: object) -> int:
    """`value`, asserted an int."""
    assert isinstance(value, int)
    return value


@pytest.mark.usefixtures("fold_order")
def test_collide_streams_two_updates_in_tie_order(
    bundles: dict[str, Path], tmp_path: Path
) -> None:
    """Claim 12: the JSONL stream has two `u` for o01 at 30 with consecutive
    `seq`, after-images `dispatched` then `delivered`."""
    lines = stream_lines(
        bundles["collide_o01"], stream_config((_STATE,)), "jsonl", tmp_path / "out"
    )
    updates = o01_updates(lines)
    assert after_states(updates) == ["dispatched", "delivered"]
    assert updates[1]["seq"] == cast_int(updates[0]["seq"]) + 1


@pytest.mark.parametrize("fmt", ["jsonl", "debezium"])
def test_no_line_or_schema_carries_an_ordinal(
    bundles: dict[str, Path], tmp_path: Path, fmt: Literal["jsonl", "debezium"]
) -> None:
    """No JSONL line and no Debezium envelope or schema field names
    `tie_ordinal` or `row_ordinal`, on the collide and the copied bundle."""
    for name in ("collide_o01", "copy_then_collide_o01"):
        lines = stream_lines(
            bundles[name], stream_config((_STATE,)), fmt, tmp_path / name
        )
        assert lines
        for line in lines:
            text = json.dumps(line)
            assert not [ordinal for ordinal in _ORDINALS if ordinal in text], line


_APPLY_OUTPUT_COLUMNS = engine._apply_output_columns


class RawAfterImageKeys:
    """Stands in for the engine's `_apply_output_columns`, recording every
    key of each raw after-image it re-keys."""

    def __init__(self) -> None:
        self.keys: set[str] = set()

    def __call__(self, after: dict[str, object] | None, *args: Any) -> object:
        self.keys.update(after or {})
        return _APPLY_OUTPUT_COLUMNS(after, *args)


def test_no_raw_after_image_carries_an_ordinal(
    bundles: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The raw after-image every `c`/`u` row builds, before output re-keying
    drops unpublished entries, names neither ordinal: the fold's after-image
    starts past ROW_STATE_EVENT_COLUMNS, on the plain and the copy-ranked
    fold alike. The identity entry is no part of it: re-keying takes that from
    the row's identity values."""
    recorder = RawAfterImageKeys()
    monkeypatch.setattr(engine, "_apply_output_columns", recorder)
    for name in ("collide_o01", "copy_then_collide_o01"):
        assert head_events(bundles[name], stream_config((_STATE,)), None, None)
    assert recorder.keys == {f"prop__{_STATE}"}


def test_stream_event_fields_are_unchanged() -> None:
    """Streaming publishes no ordinal: `StreamEvent`'s fields are exactly
    those it had before ties expanded."""
    assert tuple(field.name for field in dataclasses.fields(StreamEvent)) == (
        "seq",
        "op",
        "kind",
        "record_id",
        "event_sim_time",
        "ts",
        "after",
        "topic",
        "route_table",
        "key_column",
        "key_value",
    )


def test_projection_adds_no_event(bundles: dict[str, Path]) -> None:
    """Decision 19: over the `run__fulfilment` tie, projecting
    `run__fulfilment` too yields the same events (op, record, instant, seq)
    as projecting `state__fulfilment` alone; the tie's last sub-event carries
    the winner (the number 0, the least value)."""
    narrow = head_events(bundles["run_tie_o03"], stream_config((_STATE,)), None, None)
    wide = head_events(
        bundles["run_tie_o03"], stream_config((_STATE, _RUN)), None, None
    )
    assert [(e.seq, e.op, e.record_id, e.event_sim_time) for e in wide] == [
        (e.seq, e.op, e.record_id, e.event_sim_time) for e in narrow
    ]
    o03_at_20 = [
        e.after for e in wide if e.record_id == "o03" and e.event_sim_time == 20
    ]
    assert [(after or {}).get(_RUN) for after in o03_at_20][-1] == 0


def test_copies_stream_contiguously(bundles: dict[str, Path], tmp_path: Path) -> None:
    """Claim 14: with o01 copied and collided, the stream plays copy 1's two
    `u` at 30, then copy 2's two `u`, with consecutive `seq`."""
    lines = stream_lines(
        bundles["copy_then_collide_o01"],
        stream_config((_STATE,)),
        "jsonl",
        tmp_path / "out",
    )
    updates = o01_updates(lines)
    assert after_states(updates) == [
        "dispatched",
        "delivered",
        "dispatched",
        "delivered",
    ]
    seqs = [cast_int(line["seq"]) for line in updates]
    assert seqs == list(range(seqs[0], seqs[0] + 4))


@pytest.mark.parametrize("name", ["collide_o01", "copy_then_collide_o01"])
def test_bounded_heads_and_seek_keep_the_whole_play_seq(
    bundles: dict[str, Path], name: str
) -> None:
    """A bounded head from the tie instant, one past it, and a seek just
    before it give every event the `seq` and after-image the whole play
    gives it."""
    config = stream_config((_STATE,))
    whole = head_events(bundles[name], config, None, None)
    for start in (_TIE_INSTANT, _TIE_INSTANT + 1):
        bounded = head_events(bundles[name], config, start, None)
        assert bounded == [e for e in whole if e.event_sim_time >= start], start
    sought = seek_events(bundles[name], config, _TIE_INSTANT - 1)
    live = [e for e in sought if e.op != "r"]
    assert live == [e for e in whole if e.event_sim_time >= _TIE_INSTANT]
    assert [e.after for e in live if e.record_id == "o01"][:2] == [
        {"record_id": "o01", _STATE: "dispatched"},
        {"record_id": "o01", _STATE: "delivered"},
    ]
