"""Required notice_sink on the stream entry points.

Covers the signature change itself — `iter_stream_events`, `stream_export`,
and `seed_mixer_run` all require a trailing/positional notice_sink argument,
and thread it through without altering the event set — and the re-seamed
verb's declared double-pass notice cost: `stream_export` now opens a head and
resolves a render, each running the eager business-rule pass over the same
sink, so a notice the pass emits arrives twice.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.sidecar_builder import enum_options, identity_column

from fabulexa_forge.config.models import KindStream, StreamConfig
from fabulexa_forge.exporters.streaming.driver import stream_export
from fabulexa_forge.exporters.streaming.engine import iter_stream_events
from fabulexa_forge.exporters.streaming.mixer.scheduler import (
    Transport,
    fill_buffers,
    seed_mixer_run,
)
from fabulexa_forge.reader.emit import open_emit

from ._helpers import make_anchor, write_positional_emit

_RECORD_COLS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
    {
        "name": "prop__status",
        "type": "VARCHAR",
        "history_tracked": False,
        "temporal_class": "constant",
    },
]


def _build_single_record_emit(
    tmp_path: Path, extra: dict[str, object] | None = None
) -> Path:
    """Build a minimal one-kind, one-record emit: a single 'c' event."""
    return write_positional_emit(
        tmp_path,
        records={
            "widget": (_RECORD_COLS, [("trunk", "w1", 0, True, None, 0, 0, "pending")])
        },
        extra=extra,
    )


_ENUM_DOMAINS: dict[str, object] = {"widget": {"status": enum_options("pending")}}


def _build_where_notice_emit(tmp_path: Path) -> Path:
    """Build the single-record emit with a declared `status` domain, so a
    `where` value outside it draws exactly one out-of-domain notice."""
    return _build_single_record_emit(tmp_path, extra={"enum_domains": _ENUM_DOMAINS})


def _where_config() -> StreamConfig:
    """A StreamConfig whose `where` names a value outside the declared domain."""
    return StreamConfig(
        content="state-changes",
        streams=[
            KindStream(
                name="widgets",
                kind="widget",
                properties=["status"],
                where={"prop__status": "missing"},
            )
        ],
    )


@pytest.fixture
def emit_dir(tmp_path: Path) -> Path:
    return _build_single_record_emit(tmp_path)


@pytest.fixture
def config() -> StreamConfig:
    return StreamConfig(
        content="state-changes",
        streams=[KindStream(name="widgets", kind="widget", properties=["status"])],
    )


def test_iter_stream_events_requires_notice_sink(
    emit_dir: Path, config: StreamConfig
) -> None:
    """notice_sink is a required parameter — omitting it is a TypeError."""
    with open_emit(emit_dir) as emit:
        anchor = make_anchor()
        with pytest.raises(TypeError):
            iter_stream_events(emit, config, anchor)  # type: ignore[call-arg]


def test_iter_stream_events_threads_notice_sink(
    emit_dir: Path, config: StreamConfig
) -> None:
    """The supplied sink receives no notices today; the event set is unchanged."""
    with open_emit(emit_dir) as emit:
        anchor = make_anchor()
        sink = RecordingNoticeSink()
        events = list(iter_stream_events(emit, config, anchor, sink))

    assert sink.notices == []
    assert [e.op for e in events] == ["c"]


def test_stream_export_requires_notice_sink(
    emit_dir: Path, config: StreamConfig
) -> None:
    """notice_sink is a required parameter — omitting it is a TypeError."""
    with open_emit(emit_dir) as emit:
        anchor = make_anchor()
        with pytest.raises(TypeError):
            stream_export(emit, config, "jsonl", "stdout", None, anchor)  # type: ignore[call-arg]


def test_stream_export_threads_notice_sink(
    emit_dir: Path, config: StreamConfig, capsys: pytest.CaptureFixture[str]
) -> None:
    """A discarding sink runs stream_export end to end with the event count unchanged."""
    with open_emit(emit_dir) as emit:
        anchor = make_anchor()
        outcome = stream_export(
            emit, config, "jsonl", "stdout", None, anchor, discard_notice_sink
        )

    assert outcome.events_per_topic == {"widgets": 1}


def test_seed_mixer_run_requires_notice_sink(
    emit_dir: Path, config: StreamConfig
) -> None:
    """notice_sink is a required parameter — omitting it is a TypeError."""
    with open_emit(emit_dir) as emit:
        anchor = make_anchor()
        transport = Transport(playing=False, speed=1.0)
        with pytest.raises(TypeError):
            seed_mixer_run(  # type: ignore[call-arg]
                emit, config, anchor, transport
            )


def test_seed_mixer_run_threads_notice_sink(
    emit_dir: Path, config: StreamConfig
) -> None:
    """A discarding sink seeds the mixer with the same event set iter_stream_events yields."""
    with open_emit(emit_dir) as emit:
        anchor = make_anchor()
        transport = Transport(playing=False, speed=1.0)
        feed, buffers, _control, _frontier = seed_mixer_run(
            emit, config, anchor, transport, discard_notice_sink
        )
        assert all(not buffer for buffer in buffers.values())
        fill_buffers(feed, buffers, 2**63 - 1)

    assert [e.op for e in buffers["widgets"]] == ["c"]


def test_stream_export_emits_eager_pass_notices_twice(tmp_path: Path) -> None:
    """The re-seamed verb opens a head and resolves a render over one sink,
    each running the eager business-rule pass — so a notice the pass emits
    arrives twice, the declared double-pass cost of the re-seam."""
    emit_dir = _build_where_notice_emit(tmp_path)
    config = _where_config()
    sink = RecordingNoticeSink()
    with open_emit(emit_dir) as emit:
        anchor = make_anchor()
        stream_export(emit, config, "jsonl", "stdout", None, anchor, sink)

    assert len(sink.notices) == 2
    assert sink.notices[0] == sink.notices[1]
    assert sink.notices[0].code == "predicate-value-outside-domain"
