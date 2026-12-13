"""A whole-tape stream closes with an `r` per live records row whose cells
disagree with `history` at the tape's end (design doc
`docs/architecture/pending/defects-visible-in-every-mode.md` § Mechanism 3,
Reconciliation; Claim 16, streaming; Claim 2 (S5), streaming).

Both kind folds (the plain stream fold and the copy-ranked one) pass
`TapeEndReconciliation(slice_at, live_rows_only=True)`: the stream already
delivered a deactivated row's `d`, so only live rows reconcile. Each `r`
carries the row's cells as its after-image, `event_sim_time` = `slice_at` and
an ordinary consecutive `seq` after every event at or before `slice_at`; JSONL
and Debezium render it as they render a seek's snapshot `r`. A seek at
`T >= slice_at` reads the cell and counts the `r`; a bounded head ending past
`slice_at` includes it.

Bundles: the spanning fixture (`slice_at` 100) corrupted on order o01's
`state__fulfilment` (`derivations._tape_end_bundles`), `copied_null`'s
physically reversed twin (`_support.copy_order`), and the golden scenario with
its deactivated room p1's tracked `status` cell nulled
(`playback._golden_cases`).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Literal

import pytest
import yaml
from _support.copy_order import write_reversed_twin
from _support.corrupt_runs import null_cell, run_corrupt, write_spanning_bundles
from _support.notices import discard_notice_sink
from derivations._tape_end_bundles import (
    MUTATED_CELL,
    SLICE_AT,
    STATE,
    TAPE_END_BUNDLES,
)
from playback._golden_cases import DEACTIVATED_TRACKED_CELL, FIXTURES

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import StreamConfig
from fabulexa_forge.exporters.streaming.init import generate_stream_init_config
from fabulexa_forge.playback.stream import open_stream_playback
from fabulexa_forge.playback.stream_render import resolve_stream_render
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.exporters.streaming.types import StreamEvent

_SEED = 5

_RECORD = "o01"
"""The spanning order every corrupted spanning bundle reconciles."""

_ORDER_PROPERTIES = [
    STATE,
    "run__fulfilment",
    "customer",
    "courier",
]
"""Every `order` property a state-changes after-image carries (not the
`slice_only` `entered__fulfilment`): the full after-image."""

_UNCORRUPTED_PROPERTIES = ["customer", "courier"]
"""A projection of `order` that excludes the corrupted `STATE`."""

_NULL_POST_SLICE = "null_post_slice"
"""o01's cell nulled and its `dispatched`@30 moved to 110: its `r` at 100
precedes a post-slice `u`."""

_COPIED_REVERSED = "copied_null_reversed"
"""`copied_null` with every records table in reverse physical order."""

_GOLDEN_NULL = "golden_null"
"""The golden scenario with deactivated room p1's tracked `status` nulled."""

_SPANNING_BUNDLES = {
    name: TAPE_END_BUNDLES[name] for name in ("mutated", "copied_null")
} | {_NULL_POST_SLICE: TAPE_END_BUNDLES["null"] + TAPE_END_BUNDLES["post_slice"]}
"""The corrupted spanning bundles streamed here, by name."""

_RECONCILED: dict[str, list[str]] = {
    "clean": [],
    "mutated": [_RECORD],
    _NULL_POST_SLICE: [_RECORD],
    "copied_null": [_RECORD, _RECORD],
    _COPIED_REVERSED: [_RECORD, _RECORD],
}
"""Spanning bundle -> its `order` stream's `r` record_ids, in stream order:
both o01 copies in `copied_null`, each disagreeing its own way."""

_DEBEZIUM_BLOCK = {
    "schemas_enable": True,
    "source": {
        "connector": "postgresql",
        "name": "spanning",
        "db": "spanning",
        "schema": "public",
        "version": "1.9.0.Final",
    },
}
"""The source identity `debezium` rendering requires."""


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Every spanning `_RECONCILED` bundle and the golden scenario's clean and
    `_GOLDEN_NULL` bundles, by name."""
    root = tmp_path_factory.mktemp("stream_reconciliation")
    written = write_spanning_bundles(root, _SPANNING_BUNDLES, _SEED)
    written[_COPIED_REVERSED] = write_reversed_twin(
        written["copied_null"], root / _COPIED_REVERSED, ("records__order",)
    )
    golden = FIXTURES[0].build(root / "golden_clean")
    written["golden_clean"] = golden
    written[_GOLDEN_NULL] = run_corrupt(
        golden, [null_cell(*DEACTIVATED_TRACKED_CELL)], root / _GOLDEN_NULL, _SEED
    )
    return written


def kind_config(kind: str, properties: list[str]) -> StreamConfig:
    """One state-changes stream over `kind` projecting `properties`, with a
    Debezium block."""
    return StreamConfig.model_validate(
        {
            "content": "state-changes",
            "streams": [{"name": kind, "kind": kind, "properties": properties}],
            "debezium": _DEBEZIUM_BLOCK,
        }
    )


def head_events(
    emit_dir: Path,
    config: StreamConfig,
    seek_at: int | None,
    end: int | None,
) -> list[StreamEvent]:
    """A fresh stream head's seek to `seek_at` (when given) or its play
    `[tape start, end)`, anchored by the emit's runtime anchor."""
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        head = open_stream_playback(emit, config, anchor, discard_notice_sink)
        if seek_at is not None:
            return list(head.seek(seek_at))
        return list(head.events(None, end))


def whole_tape(emit_dir: Path, config: StreamConfig) -> list[StreamEvent]:
    """The stream's whole-tape events, `seq` order."""
    return head_events(emit_dir, config, None, None)


def rendered(
    emit_dir: Path,
    config: StreamConfig,
    fmt: Literal["jsonl", "debezium"],
    events: list[StreamEvent],
) -> list[dict[str, object]]:
    """`events` rendered in `fmt` as the stream driver renders them, parsed."""
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        render = resolve_stream_render(emit, config, fmt, anchor, discard_notice_sink)
        return [json.loads(render.render_bytes(event)) for event in events]


def r_events(events: list[StreamEvent]) -> list[StreamEvent]:
    """The `r` events, in stream order."""
    return [event for event in events if event.op == "r"]


def closing_r(emit_dir: Path, config: StreamConfig) -> StreamEvent:
    """The whole-tape stream's one `r`, o01's."""
    (event,) = r_events(whole_tape(emit_dir, config))
    assert event.record_id == _RECORD
    return event


def seek_r(emit_dir: Path, config: StreamConfig, at: int) -> StreamEvent:
    """o01's `r` of a seek at `at`."""
    (event,) = [
        event
        for event in head_events(emit_dir, config, at, None)
        if event.op == "r" and event.record_id == _RECORD
    ]
    return event


@pytest.mark.parametrize("bundle", sorted(_RECONCILED))
def test_one_r_per_disagreeing_live_row(bundles: dict[str, Path], bundle: str) -> None:
    """The `order` stream's `r` events are exactly one per disagreeing live
    records row, each at `slice_at`, after every event at or before
    `slice_at`, and every `seq` is its ordinary position 1..N."""
    events = whole_tape(bundles[bundle], kind_config("order", [STATE]))
    reconciled = r_events(events)
    at_or_before = sum(
        1 for event in events if event.op != "r" and event.event_sim_time <= SLICE_AT
    )

    assert [event.record_id for event in reconciled] == _RECONCILED[bundle]
    assert {event.event_sim_time for event in reconciled} <= {SLICE_AT}
    assert [event.seq for event in events] == list(range(1, len(events) + 1))
    assert [event.seq for event in reconciled] == list(
        range(at_or_before + 1, at_or_before + len(reconciled) + 1)
    )


def test_r_after_image_is_the_cells(bundles: dict[str, Path]) -> None:
    """o01's `r` carries its records cells: the nulled `STATE` cell, though
    `history` ends on `delivered` at `slice_at`; a later `u` follows it."""
    events = whole_tape(bundles[_NULL_POST_SLICE], kind_config("order", [STATE]))
    (event,) = r_events(events)

    assert event.after == {"record_id": _RECORD, STATE: None}
    assert events[-1].event_sim_time > SLICE_AT
    assert events[-1].op == "u"


def test_deactivated_row_streams_no_r(bundles: dict[str, Path]) -> None:
    """The golden scenario's room p1, deactivated at 25, with its tracked
    `status` cell corrupted gets no `r` in streaming (tier 1 has it): its `d`
    is already delivered."""
    events = whole_tape(bundles[_GOLDEN_NULL], kind_config("room", ["status"]))

    assert [event.op for event in events if event.record_id == "p1"][-1] == "d"
    assert r_events(events) == []


def test_projection_without_the_corrupted_property_still_reconciles(
    bundles: dict[str, Path],
) -> None:
    """A stream projecting only uncorrupted properties still closes with o01's
    `r`; its image is o01's last streamed image, unchanged."""
    events = whole_tape(
        bundles["mutated"], kind_config("order", _UNCORRUPTED_PROPERTIES)
    )
    (event,) = r_events(events)
    previous = [e for e in events if e.record_id == _RECORD and e.op != "r"][-1]

    assert event.record_id == _RECORD
    assert event.after == previous.after
    assert event.after is not None
    assert set(event.after) == {"record_id", *_UNCORRUPTED_PROPERTIES}


def test_duplicated_record_r_order_is_stable(bundles: dict[str, Path]) -> None:
    """o01's two copies differ on `STATE` (one nulled) and both disagree with
    `history`: the copy-ranked fold streams two `r` whose images come in one
    order across two runs and a physically reversed twin."""
    config = kind_config("order", [STATE])
    runs = [
        [event.after for event in r_events(whole_tape(bundles[name], config))]
        for name in ("copied_null", "copied_null", _COPIED_REVERSED)
    ]

    assert runs[0] == runs[1] == runs[2]
    assert sorted(str(after) for after in runs[0]) == sorted(
        str({"record_id": _RECORD, STATE: value}) for value in (None, "delivered")
    )


@pytest.mark.parametrize("fmt", ["jsonl", "debezium"])
def test_closing_r_renders_as_the_seek_r(
    bundles: dict[str, Path], fmt: Literal["jsonl", "debezium"]
) -> None:
    """The whole-tape `r` renders byte-for-byte as the seek at `slice_at`
    renders o01's snapshot `r` (same image, `seq` and time): JSONL `op "r"`
    with the full after-image; Debezium `before` null,
    `source.snapshot` "true", `lsn` = its `seq`."""
    emit_dir = bundles["mutated"]
    config = kind_config("order", _ORDER_PROPERTIES)
    event = closing_r(emit_dir, config)
    whole, seek = rendered(
        emit_dir, config, fmt, [event, seek_r(emit_dir, config, SLICE_AT)]
    )

    assert whole == seek
    if fmt == "jsonl":
        after = whole["after"]
        assert (whole["op"], whole["seq"]) == ("r", event.seq)
    else:
        payload = whole["payload"]
        assert isinstance(payload, dict)
        source = payload["source"]
        after = payload["after"]
        assert (payload["op"], payload["before"]) == ("r", None)
        assert (source["snapshot"], source["lsn"]) == ("true", event.seq)
    assert isinstance(after, dict)
    assert set(after) == {"record_id", *_ORDER_PROPERTIES}
    assert after[STATE] == MUTATED_CELL


@pytest.mark.parametrize("at", [SLICE_AT, SLICE_AT + 50])
def test_seek_at_or_past_slice_at_reads_the_cell(
    bundles: dict[str, Path], at: int
) -> None:
    """A seek at `T >= slice_at` shows o01's mutated cell in its seek `r`, and
    its shared `seq` N counts the whole-tape `r` at or before T."""
    emit_dir = bundles["mutated"]
    config = kind_config("order", [STATE])
    play = whole_tape(emit_dir, config)
    event = seek_r(emit_dir, config, at)

    assert event.after == {"record_id": _RECORD, STATE: MUTATED_CELL}
    assert event.seq == sum(1 for e in play if e.event_sim_time <= at)
    assert event.seq == closing_r(emit_dir, config).seq


def test_bounded_head_past_slice_at_includes_the_r(bundles: dict[str, Path]) -> None:
    """A head bounded at `slice_at + 1` gives the whole tape's events up to
    `slice_at`, the closing `r` last; the post-slice `u` lies beyond it."""
    emit_dir = bundles[_NULL_POST_SLICE]
    config = kind_config("order", [STATE])
    play = whole_tape(emit_dir, config)
    bounded = head_events(emit_dir, config, None, SLICE_AT + 1)

    assert bounded == [event for event in play if event.event_sim_time <= SLICE_AT]
    assert (bounded[-1].op, bounded[-1].record_id) == ("r", _RECORD)


def test_clean_streams_have_no_r(bundles: dict[str, Path]) -> None:
    """Claim 2 (S5): the clean spanning fixture's `init` streaming proposal
    and the clean golden scenario's room stream deliver no `r`."""
    with open_emit(bundles["clean"]) as emit:
        proposal = generate_stream_init_config(emit, discard_notice_sink)
    config = StreamConfig.model_validate(yaml.safe_load(proposal))
    spanning = whole_tape(bundles["clean"], config)
    golden = whole_tape(bundles["golden_clean"], kind_config("room", ["status"]))

    assert spanning
    assert golden
    assert r_events(spanning) == []
    assert r_events(golden) == []
