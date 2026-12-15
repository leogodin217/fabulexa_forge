"""Stream playback's `seek(T)` under a `state` selector (lifecycle-selection
doc § 6, Claim 19): the snapshot half holds exactly the records each split
selects at T, each with its image at T, and snapshot plus the events after T
equals the unseeked stream.

Reads the split streams over the Evidence world and its corrupted bundle (a
same-instant tie and tape's-end `r`s) from
`exporters.streaming.test_state_split_streams`; the records selected at T are
the source split tables' live rows at T (`_support.state_split_compare`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import yaml
from _support.notices import discard_notice_sink
from _support.state_split_compare import materialize_topic, source_live_ids

from exporters.streaming.test_state_split_streams import (
    SLICE_AT,
    SPLIT_SOURCE,
    SPLIT_STREAMS,
    SPLITS,
    build_split_bundles,
    emit_anchor,
    every_horizon,
)
from fabulexa_forge.config.models import ExportConfig, StreamConfig
from fabulexa_forge.playback.shaped import open_shaped_playback
from fabulexa_forge.playback.stream import open_stream_playback
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.exporters.streaming.types import StreamEvent

SeekAnswer = tuple[list["StreamEvent"], list["StreamEvent"]]
"""One seek(T)'s (snapshot half, event half)."""


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The clean Evidence world and its corrupted bundle."""
    return build_split_bundles(tmp_path_factory.mktemp("stream_seek_state"))


def _seek_everywhere(
    bundle: Path,
) -> tuple[list[StreamEvent], dict[int, SeekAnswer], dict[int, dict[str, set[str]]]]:
    """The split streams over `bundle`: the unseeked events, `seek(T)`'s two
    halves at every horizon, and each source split's live ids there.

    Returns:
        (the unseeked events, T -> (snapshot, events after T), T -> table ->
        the live record ids of the source split at T).
    """
    config = StreamConfig.model_validate(yaml.safe_load(SPLIT_STREAMS))
    source = ExportConfig.model_validate(yaml.safe_load(SPLIT_SOURCE))
    with open_emit(bundle) as emit:
        anchor = emit_anchor(emit)
        head = open_stream_playback(emit, config, anchor, discard_notice_sink)
        shaped = open_shaped_playback(
            emit, source, anchor, discard_notice_sink, supplements=()
        )
        events = list(head.events(None, None))
        answers: dict[int, SeekAnswer] = {}
        selected: dict[int, dict[str, set[str]]] = {}
        for at in every_horizon(events):
            answer = list(head.seek(at))
            answers[at] = (
                [event for event in answer if event.event_sim_time <= at],
                [event for event in answer if event.event_sim_time > at],
            )
            selected[at] = source_live_ids(shaped, at, SPLITS.values())
    return events, answers, selected


@pytest.mark.parametrize("bundle", ["clean", "corrupted"])
def test_seek_snapshot_holds_the_records_selected_at_t(
    bundle: str, bundles: dict[str, Path]
) -> None:
    """At every T the snapshot is all `r`, and per topic its records are
    exactly the split's selected live records at T, each carrying the image
    the unseeked topic materializes to at T (Claim 19)."""
    events, answers, selected = _seek_everywhere(bundles[bundle])

    for at, (snapshot, _) in answers.items():
        assert {event.op for event in snapshot} <= {"r"}, at
        for topic, table in SPLITS.items():
            seeded = {e.record_id: e.after for e in snapshot if e.topic == topic}
            assert set(seeded) == selected[at][table], (at, topic)
            assert seeded == materialize_topic(events, topic, at), (at, topic)


@pytest.mark.parametrize("bundle", ["clean", "corrupted"])
def test_seek_snapshot_plus_tail_equals_the_unseeked_stream(
    bundle: str, bundles: dict[str, Path]
) -> None:
    """At every T the event half is the unseeked stream's events after T, and
    snapshot plus that tail materializes to the unseeked topic at the tape's
    end (Claim 19, the entry-point invariance kept)."""
    events, answers, _ = _seek_everywhere(bundles[bundle])

    for at, (snapshot, tail) in answers.items():
        assert tail == [event for event in events if event.event_sim_time > at], at
        for topic in SPLITS:
            assert materialize_topic(
                snapshot + tail, topic, SLICE_AT
            ) == materialize_topic(events, topic, SLICE_AT), (at, topic)
