"""The unpaced file sink writes each line as its event arrives (Decision 27).

`write_line_stream`'s unpaced `file` sink writes through the paced path's
per-topic handles — opened on a topic's first event, closed in a `finally` —
and skips only the per-line flush. A recording `open` and a recording event
iterator show the order of pulls and writes (Claim 49); the files equal the
streaming goldens in both formats, and a declared topic with no events still
gets its empty file.
"""

from __future__ import annotations

import builtins
from functools import partial
from typing import IO, TYPE_CHECKING

import pytest
from _support.golden import assert_matches_golden_dir
from _support.notices import discard_notice_sink

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.exporters.streaming import driver
from fabulexa_forge.exporters.streaming.driver import write_line_stream
from fabulexa_forge.playback.stream import open_stream_playback
from fabulexa_forge.playback.stream_render import resolve_stream_render
from fabulexa_forge.reader.emit import open_emit

from ._golden_scenarios import (
    EMPTY_TOPIC,
    FORMATS,
    build_golden_emit,
    capture_file_sink,
    file_sink_golden_dir,
    scenario_config,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from pathlib import Path

    from fabulexa_forge.exporters.streaming.types import StreamEvent

    from ._golden_scenarios import Format

_SCENARIO = "state_changes"
"""The recorded run's scenario: several topics, every one carrying events."""

_Log = list[tuple[str, object]]


class _SinkAbort(RuntimeError):
    """Raised by the recorded event iterator to abort a run mid-stream."""


class _RecordingFile:
    """A file handle that logs `("write", name)` for every write it takes."""

    def __init__(self, handle: IO[bytes], name: str, log: _Log) -> None:
        self.handle = handle
        self.name = name
        self.log = log

    def write(self, data: bytes) -> int:
        self.log.append(("write", self.name))
        return self.handle.write(data)

    def flush(self) -> None:
        self.log.append(("flush", self.name))
        self.handle.flush()

    def close(self) -> None:
        self.handle.close()

    @property
    def closed(self) -> bool:
        return self.handle.closed


def _recording_open(
    log: _Log, opened: list[_RecordingFile], file: Path, mode: str
) -> _RecordingFile:
    """`open` for the driver: the real handle, wrapped to log its writes."""
    handle = _RecordingFile(builtins.open(file, mode), file.name, log)
    opened.append(handle)
    return handle


def _recorded_pulls(
    events: Iterable[StreamEvent], log: _Log, abort_after: int | None
) -> Iterator[StreamEvent]:
    """Yield `events`, logging `("pull", seq)` as each is pulled; raise
    `_SinkAbort` instead of pulling past `abort_after` events."""
    for count, event in enumerate(events):
        if count == abort_after:
            raise _SinkAbort(f"aborted after {count} events")
        log.append(("pull", event.seq))
        yield event


@pytest.fixture(scope="module")
def plant_emit(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The streaming goldens' plant world."""
    return build_golden_emit(tmp_path_factory.mktemp("plant"))


def _record_unpaced_run(
    emit_dir: Path,
    fmt: Format,
    out: Path,
    monkeypatch: pytest.MonkeyPatch,
    abort_after: int | None,
    log: _Log,
    opened: list[_RecordingFile],
) -> None:
    """Run the scenario's whole tape through the unpaced file sink under a
    recording `open` and a recording event iterator, logging into `log` and
    collecting every handle the sink opens into `opened`."""
    monkeypatch.setattr(
        driver, "open", partial(_recording_open, log, opened), raising=False
    )
    config = scenario_config(_SCENARIO)
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(
            emit.sidecar.runtime(), config.rebase, None, None
        )
        head = open_stream_playback(emit, config, anchor, discard_notice_sink)
        render = resolve_stream_render(emit, config, fmt, anchor, discard_notice_sink)
        events = _recorded_pulls(head.events(None, None), log, abort_after)
        write_line_stream(
            events, render.render_bytes, "file", out, topic_set=head.topics()
        )


@pytest.mark.parametrize("fmt", FORMATS)
def test_unpaced_file_sink_writes_before_the_next_pull(
    plant_emit: Path, fmt: Format, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first line is written before the second event is pulled, no line
    is flushed, every handle is closed, and the files equal the goldens
    (Claim 49)."""
    log: _Log = []
    opened: list[_RecordingFile] = []
    _record_unpaced_run(plant_emit, fmt, tmp_path, monkeypatch, None, log, opened)

    assert log[:3] == [("pull", 1), ("write", log[1][1]), ("pull", 2)]
    assert [entry for entry in log if entry[0] == "flush"] == []
    assert opened
    assert all(handle.closed for handle in opened)
    assert_matches_golden_dir(
        file_sink_golden_dir(_SCENARIO, fmt),
        {path.name: path.read_bytes() for path in tmp_path.iterdir()},
    )


def test_unpaced_abort_closes_every_handle(
    plant_emit: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An event source failing mid-run propagates, and the `finally` closes
    every per-topic handle the unpaced sink opened."""
    log: _Log = []
    opened: list[_RecordingFile] = []
    with pytest.raises(_SinkAbort):
        _record_unpaced_run(plant_emit, "jsonl", tmp_path, monkeypatch, 3, log, opened)
    assert opened
    assert all(handle.closed for handle in opened)
    written = [path.read_bytes() for path in tmp_path.iterdir()]
    assert sum(len(content.splitlines()) for content in written) == 3


@pytest.mark.parametrize("fmt", FORMATS)
def test_declared_topic_with_no_events_gets_an_empty_file(
    plant_emit: Path, fmt: Format, tmp_path: Path
) -> None:
    """The unpaced file sink still writes a declared-but-empty topic's empty
    file."""
    scenario, topic = EMPTY_TOPIC
    files = capture_file_sink(plant_emit, scenario_config(scenario), fmt, tmp_path)
    assert files[f"{topic}.jsonl"] == b""
