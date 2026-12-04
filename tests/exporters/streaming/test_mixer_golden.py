"""The mixer golden: a scripted run over two topics -- play, lag, rate, mute,
pause, play again and unmute -- driven tick by tick with a fake clock (each
step's real-time delta is fixed), releases the same `seq` lists per tick as
the engine before the bounded-stream-engine sprint (`golden/mixer_ticks.json`).

Regenerating the golden is explicit and never passes: see `_support.golden`.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Literal

from _support.golden import assert_matches_golden
from _support.notices import discard_notice_sink

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.exporters.streaming.mixer import Transport, advance, seed_mixer_run
from fabulexa_forge.reader.emit import open_emit

from ._golden_scenarios import (
    GOLDEN_DIR,
    build_golden_emit,
    capture_stdout,
    scenario_config,
)

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.exporters.streaming.mixer import ControlState

MIXER_SCENARIO = "state_changes"
"""The scripted run's scenario: two topics, `sensors` and `assets.valves`."""

MIXER_GOLDEN = GOLDEN_DIR / "mixer_ticks.json"
"""The per-tick released `seq` lists' golden."""

Operation = Literal["play", "pause", "lag", "rate", "mute", "unmute", "tick"]

TICK_SCRIPT: tuple[tuple[Operation, str | None, float, float], ...] = (
    ("play", None, 0, 0.0),
    ("tick", None, 0, 10.0),
    ("lag", "sensors", 10_000, 10.0),
    ("rate", "assets.valves", 0.5, 10.0),
    ("mute", "sensors", 0, 10.0),
    ("pause", None, 0, 10.0),
    ("play", None, 0, 10.0),
    ("unmute", "sensors", 0, 10.0),
    ("lag", "sensors", 0, 10.0),
    ("rate", "assets.valves", 1.0, 10.0),
    ("tick", None, 0, 10.0),
    ("tick", None, 0, 10.0),
    ("tick", None, 0, 10.0),
)
"""Each step: (operation, topic, value, real seconds since the previous tick).
The operation is applied to the control state, then one tick advances by the
step's delta; the run launches paused at speed 1."""


def apply_operation(
    control: ControlState, operation: Operation, topic: str | None, value: float
) -> None:
    """Apply one scripted operator action to the control state.

    Args:
        control: The run's mutable operator state.
        operation: The action; `tick` changes nothing.
        topic: The dial's topic, for the per-topic actions.
        value: `lag` milliseconds or `rate` multiplier; unread otherwise.
    """
    dial = next((d for d in control.topics if d.topic == topic), None)
    if operation in ("play", "pause"):
        control.transport.playing = operation == "play"
    elif operation in ("mute", "unmute"):
        assert dial is not None
        dial.mute = operation == "mute"
    elif operation == "lag":
        assert dial is not None
        dial.lag_ms = int(value)
    elif operation == "rate":
        assert dial is not None
        dial.rate = value


def run_tick_script(emit_dir: Path) -> list[tuple[Operation, list[int]]]:
    """Seed a mixer run over MIXER_SCENARIO and play TICK_SCRIPT.

    Args:
        emit_dir: The plant world emit.

    Returns:
        One entry per step: its operation and the `seq` list it released.
    """
    config = scenario_config(MIXER_SCENARIO)
    ticks: list[tuple[Operation, list[int]]] = []
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(
            emit.sidecar.runtime(), config.rebase, None, None
        )
        buffers, control, frontier = seed_mixer_run(
            emit,
            config,
            anchor,
            Transport(playing=False, speed=1.0),
            discard_notice_sink,
        )
        for operation, topic, value, delta in TICK_SCRIPT:
            apply_operation(control, operation, topic, value)
            released = advance(buffers, control, frontier, delta)
            ticks.append((operation, [event.seq for event in released]))
    return ticks


def test_tick_script_releases_every_event_once(tmp_path: Path) -> None:
    """The script plays the tape to its end: every event releases exactly once."""
    emit_dir = build_golden_emit(tmp_path)
    tape = capture_stdout(emit_dir, scenario_config(MIXER_SCENARIO), "jsonl")
    released = [seq for _, seqs in run_tick_script(emit_dir) for seq in seqs]
    assert sorted(released) == list(range(1, len(tape.splitlines()) + 1))


def test_tick_script_releases_match_golden(tmp_path: Path) -> None:
    """Each tick's released `seq` list equals the golden's."""
    ticks = [
        {"step": operation, "released": seqs}
        for operation, seqs in run_tick_script(build_golden_emit(tmp_path))
    ]
    actual = json.dumps({"scenario": MIXER_SCENARIO, "ticks": ticks}, indent=2) + "\n"
    assert_matches_golden(MIXER_GOLDEN, actual.encode())
