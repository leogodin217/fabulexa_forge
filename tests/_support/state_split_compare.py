"""Claim 17's comparison, written once (lifecycle-selection sprint decision 7).

Materializing a state-split kind-stream topic up to T (upsert on `c` / `u` /
`r`, delete on `d`) must yield exactly the live records (`active`) of the same
split's source state table at horizon T, read through shaped playback
`state(T)`, each record's materialized after-image equal to its table row
over the columns both carry (doc § 6, "Materialization agrees with the table
render"). The
fixture tests (`tests/exporters/streaming/test_state_split_streams.py`) and the
sprint-end real-emit checker both call `state_split_mismatches`, so the real
run checks the code the fixtures proved.

The stream side is the engine's in-process `StreamEvent`s — the events the
JSONL file sink writes, carrying the raw `event_sim_time` a rendered `ts`
may round away. The source side is a source-mode config that declares no
`keys`, so each state table's `id` is the records' `record_id`, the stream
event's `record_id`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from _support.notices import discard_notice_sink
from fabulexa_forge.playback.shaped import open_shaped_playback

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping, Sequence

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import ExportConfig
    from fabulexa_forge.exporters.streaming.types import StreamEvent
    from fabulexa_forge.playback.shaped import ShapedPlayback
    from fabulexa_forge.reader.emit import Emit

Materialized = dict[str, dict[str, object]]
"""record_id -> its materialized after-image."""


@dataclass(frozen=True)
class SplitMismatch:
    """One (topic, horizon) where the materialized topic and its source split
    table disagree."""

    topic: str
    """The stream topic."""
    table: str
    """The source state table it is compared with."""
    at_sim_time: int
    """The horizon T (ns), inclusive."""
    stream_only: tuple[str, ...]
    """Record ids the materialized topic holds and the table's live rows do
    not, sorted."""
    source_only: tuple[str, ...]
    """Record ids the table's live rows hold and the topic does not, sorted."""
    image_differs: tuple[str, ...]
    """Record ids both hold whose materialized after-image and table row
    differ on a column both carry, sorted."""


def materialize_topic(
    events: Iterable[StreamEvent], topic: str, at_sim_time: int
) -> Materialized:
    """Apply `topic`'s events at or before `at_sim_time`, in order: upsert on
    `c` / `u` / `r`, delete on `d`.

    Args:
        events: Stream events in `seq` order (other topics are skipped).
        topic: The topic to materialize.
        at_sim_time: The horizon T (ns), inclusive.

    Returns:
        record_id -> its after-image at T.
    """
    rows: Materialized = {}
    for event in events:
        if event.topic != topic or event.event_sim_time > at_sim_time:
            continue
        if event.op == "d":
            rows.pop(event.record_id, None)
        else:
            rows[event.record_id] = dict(event.after or {})
    return rows


def source_live_rows(
    playback: ShapedPlayback, at_sim_time: int, tables: Collection[str]
) -> dict[str, Materialized]:
    """Each source state table's live rows at horizon T: the rows of shaped
    playback `state(T)` whose `active` is true.

    Args:
        playback: A shaped head over a source-mode config without `keys`.
        at_sim_time: The horizon T (ns), inclusive.
        tables: The state tables to read.

    Returns:
        Table name -> its live rows, keyed by `id`.
    """
    return {
        shaped.name: {
            str(row["id"]): row for row in shaped.table.to_pylist() if row["active"]
        }
        for shaped in playback.state(at_sim_time, tables=tables)
    }


def source_live_ids(
    playback: ShapedPlayback, at_sim_time: int, tables: Collection[str]
) -> dict[str, set[str]]:
    """Each source state table's live record ids at horizon T
    (`source_live_rows`' keys).

    Args:
        playback: A shaped head over a source-mode config without `keys`.
        at_sim_time: The horizon T (ns), inclusive.
        tables: The state tables to read.

    Returns:
        Table name -> its live `id`s.
    """
    return {
        table: set(rows)
        for table, rows in source_live_rows(playback, at_sim_time, tables).items()
    }


def event_horizons(events: Iterable[StreamEvent], slice_at: int) -> tuple[int, ...]:
    """Every instant an event lands on, and the tape's end, ascending.

    Args:
        events: Stream events.
        slice_at: The sole branch's slice_at.

    Returns:
        The horizons at which a materialized topic can change, plus slice_at.
    """
    return tuple(sorted({event.event_sim_time for event in events} | {slice_at}))


def state_split_mismatches(
    emit: Emit,
    source_config: ExportConfig,
    anchor: EffectiveAnchor,
    events: Sequence[StreamEvent],
    splits: Mapping[str, str],
    horizons: Iterable[int],
) -> list[SplitMismatch]:
    """Compare each split topic, materialized to T, with its source state
    table's live rows at T, at every horizon (Claim 17): the same record ids,
    and each one's after-image equal to its row on every column both the
    topic and the table carry (the topic's columns are every key its
    after-images carry, so an image lacking one reads it as None).

    Args:
        emit: The open emit or bundle both sides read.
        source_config: A source-mode config declaring every table in
            `splits`, without `keys`.
        anchor: The emit's effective anchor (source mode requires one).
        events: The whole-tape stream events, `seq` order.
        splits: Topic -> the source state table of the same split.
        horizons: The horizons T (ns) to compare at.

    Returns:
        One SplitMismatch per (horizon, topic) that disagrees; empty when the
        stream and the tables agree everywhere.
    """
    playback = open_shaped_playback(
        emit, source_config, anchor, discard_notice_sink, supplements=()
    )
    topic_columns = {
        topic: {key for e in events if e.topic == topic for key in e.after or {}}
        for topic in splits
    }
    mismatches: list[SplitMismatch] = []
    for at_sim_time in horizons:
        source = source_live_rows(playback, at_sim_time, splits.values())
        for topic, table in splits.items():
            stream = materialize_topic(events, topic, at_sim_time)
            rows = source[table]
            image_differs = tuple(
                sorted(
                    record_id
                    for record_id in stream.keys() & rows.keys()
                    if any(
                        stream[record_id].get(column) != rows[record_id][column]
                        for column in topic_columns[topic] & rows[record_id].keys()
                    )
                )
            )
            if stream.keys() != rows.keys() or image_differs:
                mismatches.append(
                    SplitMismatch(
                        topic,
                        table,
                        at_sim_time,
                        tuple(sorted(stream.keys() - rows.keys())),
                        tuple(sorted(rows.keys() - stream.keys())),
                        image_differs,
                    )
                )
    return mismatches
