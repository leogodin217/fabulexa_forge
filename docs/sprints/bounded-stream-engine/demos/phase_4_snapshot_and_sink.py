#!/usr/bin/env python
"""
Demo: the seek snapshot in SQL and the file sink that writes as it goes.

Shows:

  1. the golden seek case (the plant world, state-changes, T = 30 s): the
     answer's sha256 beside the golden's;
  2. the recipe world's `team` under
     `render: {capacity__units: {instant: timestamptz}}`: t001's `c` image
     and its seek `r` image at the same instant (equal — the snapshot now
     takes the stream's render elections, Decision 8);
  3. the unpaced file sink driven through a recording `open` and a
     recording event iterator: the order of pulls and writes (each line is
     written before the next event is pulled, Decision 27).

Sprint: bounded-stream-engine
Phase: 4

Run from the worktree root:
    uv run python docs/sprints/bounded-stream-engine/demos/phase_4_snapshot_and_sink.py
"""

from __future__ import annotations

import builtins
import hashlib
import sys
import tempfile
from functools import partial
from pathlib import Path
from typing import IO, TYPE_CHECKING

import yaml

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.notices import discard_notice_sink  # noqa: E402
from recipes._recipe_fixture import build_recipe_emit  # noqa: E402

from exporters.streaming._golden_scenarios import (  # noqa: E402
    SEEK_AT,
    SEEK_GOLDEN,
    SEEK_SCENARIO,
    build_golden_emit,
    capture_seek,
    scenario_config,
)
from fabulexa_forge.anchor import resolve_effective_anchor  # noqa: E402
from fabulexa_forge.config.models import StreamConfig  # noqa: E402
from fabulexa_forge.exporters.streaming import driver  # noqa: E402
from fabulexa_forge.playback.stream import open_stream_playback  # noqa: E402
from fabulexa_forge.playback.stream_render import resolve_stream_render  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from fabulexa_forge.exporters.streaming.types import StreamEvent
    from fabulexa_forge.playback.stream import StreamPlayback
    from fabulexa_forge.reader.emit import Emit

TEAM_RENDER = """
content: state-changes
streams:
  - name: teams
    kind: team
    properties: [name, capacity__units]
    render: {capacity__units: {instant: timestamptz}}
"""

SHOWN_STEPS = 8
"""How many pull / write steps of the file-sink run to print."""


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


def _head(emit: Emit, config: StreamConfig) -> StreamPlayback:
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), config.rebase, None, None)
    return open_stream_playback(emit, config, anchor, discard_notice_sink)


def show_golden_seek(plant: Path) -> bool:
    actual = capture_seek(plant, scenario_config(SEEK_SCENARIO), SEEK_AT)
    golden = SEEK_GOLDEN.read_bytes()
    print("1. golden seek case")
    print(f"   seek answer sha256 {_sha(actual)}  golden {_sha(golden)}")
    return actual == golden


def show_render_snapshot(recipe: Path) -> bool:
    config = StreamConfig.model_validate(yaml.safe_load(TEAM_RENDER))
    with open_emit(recipe) as emit:
        head = _head(emit, config)
        created = next(e for e in head.events(None, None) if e.record_id == "t001")
        at = created.event_sim_time
        (snapshot,) = [e for e in head.seek(at, at + 1) if e.record_id == "t001"]
    print("2. recipe world `team` under a render map, t001 at its creation")
    print(f"   {created.op} image: {created.after}")
    print(f"   {snapshot.op} image: {snapshot.after}")
    return snapshot.after == created.after


class RecordingFile:
    """A file handle that logs each write it takes."""

    def __init__(self, handle: IO[bytes], name: str, log: list[str]) -> None:
        self.handle = handle
        self.name = name
        self.log = log

    def write(self, data: bytes) -> int:
        self.log.append(f"write {self.name}")
        return self.handle.write(data)

    def flush(self) -> None:
        self.log.append(f"flush {self.name}")
        self.handle.flush()

    def close(self) -> None:
        self.handle.close()


def recording_open(log: list[str], file: Path, mode: str) -> RecordingFile:
    """`open` for the driver: the real handle, wrapped to log its writes."""
    return RecordingFile(builtins.open(file, mode), file.name, log)


def recorded_pulls(
    events: Iterable[StreamEvent], log: list[str]
) -> Iterator[StreamEvent]:
    for event in events:
        log.append(f"pull  seq {event.seq} ({event.topic})")
        yield event


def show_file_sink(plant: Path, out: Path) -> bool:
    log: list[str] = []
    setattr(driver, "open", partial(recording_open, log))
    try:
        config = scenario_config(SEEK_SCENARIO)
        with open_emit(plant) as emit:
            head = _head(emit, config)
            anchor = resolve_effective_anchor(
                emit.sidecar.runtime(), config.rebase, None, None
            )
            render = resolve_stream_render(
                emit, config, "jsonl", anchor, discard_notice_sink
            )
            driver.write_line_stream(
                recorded_pulls(head.events(None, None), log),
                render.render_bytes,
                "file",
                out,
                topic_set=head.topics(),
            )
    finally:
        delattr(driver, "open")
    print("3. unpaced file sink: the order of pulls and writes")
    for step in log[:SHOWN_STEPS]:
        print(f"   {step}")
    print(f"   ... {len(log)} steps, {sum(s.startswith('flush') for s in log)} flushes")
    pulls = [i for i, step in enumerate(log) if step.startswith("pull")]
    writes = [i for i, step in enumerate(log) if step.startswith("write")]
    return len(pulls) == len(writes) and all(
        pull < write < next_pull
        for pull, write, next_pull in zip(pulls, writes, pulls[1:] + [len(log)])
    )


def main() -> int:
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        (root / "plant").mkdir()
        plant = build_golden_emit(root / "plant")
        recipe = root / "recipe"
        recipe.mkdir()
        build_recipe_emit(recipe)
        out = root / "out"
        out.mkdir()
        checks = [
            show_golden_seek(plant),
            show_render_snapshot(recipe),
            show_file_sink(plant, out),
        ]
    if not all(checks):
        print(f"FAILURE: checks {checks}")
        return 1
    print(
        "SUCCESS: the seek golden is byte-identical, the r image renders as the c"
        " image, and the unpaced file sink writes each line before the next pull"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
