"""Stream-export driver: ties the playback seam (head + render) to a sink for one run.

Re-seamed over the tier-2 playback surfaces: `stream_export` opens a
`StreamPlayback` head and resolves a `StreamRender` (both from
`fabulexa_forge.playback`); the head's eager pass delivers its notices to the
`notice_sink` the caller supplies, and the render's repeat of that pass is
discarded, so each notice reaches the caller once;
consumes the head's whole-tape events, paces them when realtime, and
dispatches to a sink. The line-based sinks (stdout/file) share one
callable-driven writer, `write_line_stream`; the Kafka sink is driven by the
render's own `render_bytes` / `render_key_bytes` / `timestamp_ms` callables.
Layer-direction invariant: imports playback, engine (`build_topic_set` only),
output_target (the file sink's target rule), notices (`record_notice`), config,
anchor, errors — never CLI. The playback
imports are deferred inside
`stream_export` (not module-level): `playback/__init__.py`'s own import of
`stream.py` / `stream_render.py` reaches back into `exporters.streaming.engine`,
which — as a submodule of this package — forces this package's `__init__.py`
(and therefore this module) to finish importing first; a module-level import
of playback here would be a genuine circular import.
"""

from __future__ import annotations

import sys
import time
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from fabulexa_forge.errors import (
    ExportError,
    ExportRuntimeError,
    KafkaBootstrapUnresolvable,
)
from fabulexa_forge.exporters.output_target import (
    create_output_directories,
    refuse_blocked_directories,
    refuse_existing_files,
)
from fabulexa_forge.exporters.streaming.engine import build_topic_set
from fabulexa_forge.exporters.streaming.types import StreamOutcome
from fabulexa_forge.notices import record_notice

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import StreamConfig
    from fabulexa_forge.exporters.streaming.pacer import ResolvedClock
    from fabulexa_forge.exporters.streaming.types import StreamEvent
    from fabulexa_forge.notices import Notice, NoticeSink
    from fabulexa_forge.reader.emit import Emit

_KAFKA_REQUIRES_ANCHOR_MSG = (
    "sink 'kafka' requires a resolved effective anchor"
    " (set rebase.base_date / rebase.timezone, or rely on the sidecar runtime anchor);"
    " the Kafka record timestamp must be epoch-milliseconds"
)


def _topic_file(out: Path, topic: str) -> Path:
    """The file the file sink writes `topic` to."""
    return out / f"{topic}.jsonl"


def stream_export(
    emit: "Emit",
    config: "StreamConfig",
    fmt: Literal["jsonl", "debezium"],
    sink: Literal["stdout", "file", "kafka"],
    out: Path | None,
    anchor: "EffectiveAnchor | None",
    notice_sink: "NoticeSink",
    clock: "ResolvedClock | None" = None,
    bootstrap_servers: str | None = None,
) -> StreamOutcome:
    """Run a stream end to end: head -> render -> (pace when realtime) -> sink.

    Opens a `StreamPlayback` head (`open_stream_playback`) and resolves a
    `StreamRender` (`resolve_stream_render`) over the same (emit, config,
    anchor) — the eager business-rule pass therefore runs twice, the
    accepted double-pass cost of the re-seam. The head's pass delivers its
    notices to `notice_sink`; the render's pass, the same pure function of
    (sidecar, config), gets a discarding sink once its notices are asserted
    a subset of the head's, so each eager-pass notice reaches `notice_sink`
    exactly once.
    Consumes `head.events(None, None)` (the whole tape), paces it when
    `clock` is not None, then dispatches: 'stdout'/'file' through
    `write_line_stream` driven by `render.render_bytes`; 'kafka' through
    `write_kafka_stream` driven by `render.render_bytes` /
    `render.render_key_bytes` / `render.timestamp_ms`.

    Args:
        emit: The open emit.
        config: The validated streaming configuration.
        fmt: 'jsonl' or 'debezium'.
        sink: 'stdout', 'file', or 'kafka'.
        out: The output directory for the file sink; None for stdout and kafka.
            Created, parents included, when missing; refused when it already
            holds one of the run's topic files.
        anchor: The resolved effective anchor, or None.
        notice_sink: The caller-supplied notice receiver for the head's open
            (required — a caller wanting silence passes a discarding sink).
        clock: The resolved realtime pacing policy, or None for unpaced delivery.
        bootstrap_servers: The resolved bootstrap-servers string; non-None for
            sink='kafka', None (ignored) otherwise.

    Returns:
        The StreamOutcome (total and per-topic counts) — independent of pacing.

    Raises:
        ExportError: fmt='debezium' with no resolved anchor or no debezium block;
            sink='kafka' with no resolved anchor (KafkaRequiresAnchor); a single-branch,
            config-resolvability, or business-rule failure from the eager pass.
        OutputTargetExists: sink='file' and `out` already holds a
            `<topic>.jsonl` of the run's topic set; raised before the head opens.
        ExportRuntimeError: an unsupported fmt, a sink/out mismatch, or
            sink='file' with an `out` that is not a directory (raised before the
            head opens) or cannot be created.
        KafkaDeliveryError: sink='kafka' and a connection, topic-creation, produce, or
            flush failure (a child of ExportRuntimeError).
        KafkaClientUnavailable: sink='kafka' and confluent-kafka is not installed.
    """
    if fmt not in ("jsonl", "debezium"):
        raise ExportRuntimeError(
            f"unsupported format: {fmt!r}; supported formats are 'jsonl', 'debezium'"
        )

    # Defensive preconditions — mirrored in write_line_stream
    if sink == "file" and out is None:
        raise ExportRuntimeError(
            "sink='file' requires an output directory (out must not be None)"
        )
    if sink == "stdout" and out is not None:
        raise ExportRuntimeError(
            "sink='stdout' requires out=None (no output directory)"
        )

    topic_set = build_topic_set(config)
    topic_files = (
        tuple(_topic_file(out, topic) for topic in topic_set) if out is not None else ()
    )
    if sink == "file":
        refuse_blocked_directories(topic_files)
        refuse_existing_files(topic_files)

    # Business rule: KafkaRequiresAnchor — checked before the head opens or the
    # render resolves, so a kafka run with no anchor fails before any topic is
    # created.
    if sink == "kafka" and anchor is None:
        raise ExportError(_KAFKA_REQUIRES_ANCHOR_MSG)

    from fabulexa_forge.playback.stream import open_stream_playback
    from fabulexa_forge.playback.stream_render import resolve_stream_render

    head_notices: list[Notice] = []
    head = open_stream_playback(
        emit, config, anchor, partial(record_notice, head_notices, notice_sink)
    )
    render_notices: list[Notice] = []
    render = resolve_stream_render(emit, config, fmt, anchor, render_notices.append)
    if not set(render_notices) <= set(head_notices):
        # An explicit raise, not `assert`: the guard must survive `python -O`.
        raise AssertionError("the render pass's notices are the head pass's")

    raw_events = head.events(None, None)
    paced = clock is not None
    if paced:
        from fabulexa_forge.exporters.streaming.pacer import pace_events

        events = pace_events(raw_events, clock, time.sleep, time.monotonic)  # type: ignore[arg-type]
    else:
        events = raw_events

    if sink == "kafka":
        if bootstrap_servers is None:
            raise KafkaBootstrapUnresolvable(
                "bootstrap_servers must be resolved before stream_export is called"
                " with sink='kafka'"
            )
        from fabulexa_forge.exporters.streaming.kafka_sink import write_kafka_stream

        return write_kafka_stream(
            events,
            render.render_bytes,
            render.render_key_bytes,
            render.timestamp_ms,
            bootstrap_servers,
            topic_set,
            paced=paced,
        )

    if sink == "file":
        create_output_directories(topic_files)
    outcome = write_line_stream(
        events, render.render_bytes, sink, out, topic_set=topic_set, paced=paced
    )
    return _merge_outcome(outcome, topic_set, sink, out)


def _write_line_stdout_paced(
    events: "Iterable[StreamEvent]",
    render_value: "Callable[[StreamEvent], bytes]",
    events_per_topic: dict[str, int],
) -> int:
    """Write rendered lines to stdout with per-line flush (paced mode).

    Args:
        events: The ordered events to write.
        render_value: Per-event unframed message-body bytes.
        events_per_topic: Mutable dict updated with per-topic counts.

    Returns:
        Total events written.
    """
    total_events = 0
    for event in events:
        sys.stdout.buffer.write(render_value(event) + b"\n")
        sys.stdout.buffer.flush()
        events_per_topic[event.topic] = events_per_topic.get(event.topic, 0) + 1
        total_events += 1
    return total_events


def _write_line_file(
    events: "Iterable[StreamEvent]",
    render_value: "Callable[[StreamEvent], bytes]",
    out: Path,
    events_per_topic: dict[str, int],
    paced: bool,
) -> int:
    """Write rendered lines to per-topic files as each event arrives.

    Each topic's handle is opened on its first event, kept open across the
    run, and closed in a finally on completion or abort; every line is
    written as its event arrives, so no topic's lines are held in memory
    (streaming.md § Topics, empty streams, and `route_table`). A zero-event
    topic opens no handle (its empty file is the driver's). Paced delivery
    flushes each line; unpaced delivery skips only that flush.

    Args:
        events: The ordered events to write.
        render_value: Per-event unframed message-body bytes.
        out: The output directory for topic files.
        events_per_topic: Mutable dict updated with per-topic counts.
        paced: True to flush each line as written.

    Returns:
        Total events written.
    """
    import io

    handles: dict[str, io.BufferedWriter] = {}
    total_events = 0
    try:
        for event in events:
            topic = event.topic
            if topic not in handles:
                handles[topic] = open(_topic_file(out, topic), "wb")  # noqa: WPS515
            handles[topic].write(render_value(event) + b"\n")
            if paced:
                handles[topic].flush()
            events_per_topic[topic] = events_per_topic.get(topic, 0) + 1
            total_events += 1
    finally:
        for handle in handles.values():
            handle.close()
    return total_events


def write_line_stream(
    events: "Iterable[StreamEvent]",
    render_value: "Callable[[StreamEvent], bytes]",
    sink: Literal["stdout", "file"],
    out: Path | None,
    topic_set: tuple[str, ...] = (),
    paced: bool = False,
) -> StreamOutcome:
    """Write one framed line per event to the chosen sink, format-agnostic.

    Fully format-agnostic: the message body comes from `render_value` (the
    render surface's `render_bytes`); this writer knows only how to frame it
    (append one '\\n' to the unframed bytes) and where to put it. For
    'stdout', writes every event (all topics interleaved) in arrival (seq)
    order. For 'file', writes one <topic>.jsonl file per topic under `out`,
    each in seq order. A topic with zero events still produces an (empty)
    <topic>.jsonl (guaranteed by the driver via topic_set), and
    events_per_topic records 0 for it; a fully empty stream writes nothing to
    stdout. Either way the run succeeds.

    Args:
        events: The ordered events to write.
        render_value: Per-event unframed message-body bytes (the render
            surface's render_bytes).
        sink: 'stdout' or 'file'.
        out: The output directory for the file sink; must be None for stdout.
        topic_set: Ordered topic set for initializing zero-count entries;
            provided by the driver from build_topic_set.
        paced: True to flush each line as written (incremental delivery); False for
            unflushed delivery. Either way the file sink writes each line as its
            event arrives. Byte output is identical across modes.

    Returns:
        The StreamOutcome (total and per-topic counts).

    Raises:
        ExportRuntimeError: Defensive precondition — the file sink is selected with
            out=None, or stdout with a non-None out. stream_export is the primary guard.
    """
    if sink == "file" and out is None:
        raise ExportRuntimeError(
            "sink='file' requires an output directory (out must not be None)"
        )
    if sink == "stdout" and out is not None:
        raise ExportRuntimeError(
            "sink='stdout' requires out=None (no output directory)"
        )

    events_per_topic: dict[str, int] = {topic: 0 for topic in topic_set}
    total_events = 0

    if sink == "stdout":
        if paced:
            total_events = _write_line_stdout_paced(
                events, render_value, events_per_topic
            )
        else:
            for event in events:
                sys.stdout.buffer.write(render_value(event) + b"\n")
                events_per_topic[event.topic] = events_per_topic.get(event.topic, 0) + 1
                total_events += 1
    else:
        assert out is not None
        total_events = _write_line_file(
            events, render_value, out, events_per_topic, paced
        )

    return StreamOutcome(
        total_events=total_events,
        events_per_topic=events_per_topic,
    )


def _merge_outcome(
    outcome: StreamOutcome,
    topic_set: tuple[str, ...],
    sink: Literal["stdout", "file"],
    out: Path | None,
) -> StreamOutcome:
    """Apply the topic-set zero-count / empty-file guarantee.

    Args:
        outcome: The raw outcome from write_line_stream.
        topic_set: All topics in the run's topic set.
        sink: 'stdout' or 'file'.
        out: The output directory, or None for stdout.

    Returns:
        A StreamOutcome with every topic in topic_set guaranteed present.
    """
    merged_counts: dict[str, int] = {topic: 0 for topic in topic_set}
    merged_counts.update(outcome.events_per_topic)

    # For file sink, create empty files for any topic with zero events
    if sink == "file" and out is not None:
        for topic in topic_set:
            file_path = _topic_file(out, topic)
            if not file_path.exists():
                file_path.write_text("", encoding="utf-8")

    return StreamOutcome(
        total_events=outcome.total_events,
        events_per_topic=merged_counts,
    )
