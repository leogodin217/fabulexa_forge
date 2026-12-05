#!/usr/bin/env python
"""
Demo: the mixer's feed.

Shows:

  1. a mixer run seeded on the recipe world: every buffer is empty and the
     feed's head is primed with the engine's first event (Decision 11);
  2. the golden tick script (the plant world, state-changes) played through
     the feed: each tick's released `seq` list beside the golden's, with each
     topic's backlog and the number of events buffered after the tick — never
     more than the events at or before the frontier.

Sprint: bounded-stream-engine
Phase: 5

Run from the worktree root:
    uv run python docs/sprints/bounded-stream-engine/demos/phase_5_mixer_feed.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.notices import discard_notice_sink  # noqa: E402
from recipes._recipe_fixture import build_recipe_emit  # noqa: E402

from exporters.streaming._golden_scenarios import (  # noqa: E402
    build_golden_emit,
    scenario_config,
)
from exporters.streaming.test_mixer_golden import (  # noqa: E402
    MIXER_GOLDEN,
    MIXER_SCENARIO,
    TICK_SCRIPT,
    apply_operation,
)
from fabulexa_forge.anchor import resolve_effective_anchor  # noqa: E402
from fabulexa_forge.config.models import StreamConfig  # noqa: E402
from fabulexa_forge.exporters.streaming.mixer import (  # noqa: E402
    Transport,
    advance,
    seed_mixer_run,
)
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

RECIPE_STREAMS = """
content: state-changes
streams:
  - name: teams
    kind: team
    properties: [name, capacity__units]
"""


def show_seed(recipe: Path) -> bool:
    config = StreamConfig.model_validate(yaml.safe_load(RECIPE_STREAMS))
    with open_emit(recipe) as emit:
        anchor = resolve_effective_anchor(
            emit.sidecar.runtime(), config.rebase, None, None
        )
        feed, buffers, _, _ = seed_mixer_run(
            emit,
            config,
            anchor,
            Transport(playing=False, speed=1.0),
            discard_notice_sink,
        )
        head = feed.head
        sizes = {topic: len(buffer) for topic, buffer in buffers.items()}
    print("1. seed on the recipe world")
    print(f"   buffers: {sizes}")
    if head is None:
        print("   head: None")
        return False
    print(
        f"   head: seq {head.seq} {head.topic} {head.record_id} {head.op}"
        f" at {head.event_sim_time}"
    )
    return head.seq == 1 and not any(sizes.values())


def show_tick_script(plant: Path) -> bool:
    config = scenario_config(MIXER_SCENARIO)
    golden = [
        tick["released"] for tick in json.loads(MIXER_GOLDEN.read_text())["ticks"]
    ]
    ok = True
    print("2. the golden tick script through the feed")
    with open_emit(plant) as emit:
        anchor = resolve_effective_anchor(
            emit.sidecar.runtime(), config.rebase, None, None
        )
        feed, buffers, control, frontier = seed_mixer_run(
            emit,
            config,
            anchor,
            Transport(playing=False, speed=1.0),
            discard_notice_sink,
        )
        for (operation, topic, value, delta), expected in zip(TICK_SCRIPT, golden):
            apply_operation(control, operation, topic, value)
            released = [e.seq for e in advance(feed, buffers, control, frontier, delta)]
            backlog = {t: len(buffer) for t, buffer in buffers.items()}
            buffered = sum(backlog.values())
            at = frontier.frontier_sim_time
            bounded = all(
                at is not None and e.event_sim_time <= at
                for buffer in buffers.values()
                for e in buffer
            ) and (feed.head is None or at is None or feed.head.event_sim_time > at)
            ok = ok and released == expected and bounded
            mark = "ok" if released == expected and bounded else "MISMATCH"
            print(
                f"   {operation:<7} released {released!s:<16} golden {expected!s:<16}"
                f" backlog {backlog} buffered {buffered}  {mark}"
            )
        drained = feed.head is None and not any(buffers.values())
    print(f"   feed exhausted and buffers empty: {drained}")
    return ok and drained


def main() -> int:
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        (root / "plant").mkdir()
        plant = build_golden_emit(root / "plant")
        recipe = root / "recipe"
        recipe.mkdir()
        build_recipe_emit(recipe)
        checks = [show_seed(recipe), show_tick_script(plant)]
    if not all(checks):
        print(f"FAILURE: checks {checks}")
        return 1
    print(
        "SUCCESS: the seed holds only the primed head, and every tick releases the"
        " golden's seq list while buffering nothing past the frontier"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
