#!/usr/bin/env python
"""
Demo: the streaming goldens reproduce from today's engine.

Builds the plant world emit (the golden scenario emit), runs every golden
scenario through the engine in both formats, and prints each run's event
count, topic set and stdout sha256 next to the committed golden's; then the
same for the mid-tape seek answer. Every pair must be equal.

Sprint: bounded-stream-engine
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/bounded-stream-engine/demos/phase_1_goldens.py
"""

from __future__ import annotations

import hashlib
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tests"))

from exporters.streaming._golden_scenarios import (  # noqa: E402
    FORMATS,
    SCENARIOS,
    SEEK_AT,
    SEEK_GOLDEN,
    SEEK_SCENARIO,
    build_golden_emit,
    capture_file_sink,
    capture_seek,
    capture_stdout,
    file_sink_golden_dir,
    scenario_config,
    stdout_golden,
)


def summary(stdout: bytes, topics: list[str]) -> tuple[int, str, str]:
    """(event count, topic set, sha256 prefix) of one run's output."""
    return (
        len(stdout.splitlines()),
        ",".join(sorted(topics)),
        hashlib.sha256(stdout).hexdigest()[:16],
    )


def report(
    label: str, actual: tuple[int, str, str], golden: tuple[int, str, str]
) -> bool:
    """Print one run next to its golden; True when they are equal."""
    equal = actual == golden
    print(f"{label:<28} {'EQUAL' if equal else 'DIFFERS'}")
    for source, (events, topics, digest) in (("engine", actual), ("golden", golden)):
        print(f"    {source}: {events:>3} events  topics [{topics}]  sha256 {digest}")
    return equal


def main() -> int:
    """Run every golden scenario and compare it to its golden."""
    all_equal = True
    with tempfile.TemporaryDirectory() as tmp:
        emit_dir = build_golden_emit(Path(tmp) / "plant")
        for scenario in SCENARIOS:
            config = scenario_config(scenario)
            for fmt in FORMATS:
                out = Path(tmp) / f"{scenario}-{fmt}"
                out.mkdir()
                topics = [
                    name.removesuffix(".jsonl")
                    for name in capture_file_sink(emit_dir, config, fmt, out)
                ]
                golden_topics = [
                    path.stem for path in file_sink_golden_dir(scenario, fmt).iterdir()
                ]
                all_equal &= report(
                    f"{scenario} ({fmt})",
                    summary(capture_stdout(emit_dir, config, fmt), topics),
                    summary(stdout_golden(scenario, fmt).read_bytes(), golden_topics),
                )
        seek = capture_seek(emit_dir, scenario_config(SEEK_SCENARIO), SEEK_AT)
        all_equal &= report(
            f"{SEEK_SCENARIO} seek at {SEEK_AT}",
            summary(seek, []),
            summary(SEEK_GOLDEN.read_bytes(), []),
        )
    if not all_equal:
        print("FAILURE: an engine run differs from its golden")
        return 1
    print("SUCCESS: every scenario's events, topics and bytes equal its golden")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
