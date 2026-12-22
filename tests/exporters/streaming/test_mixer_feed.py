"""The mixer's feed (Decisions 11 and 26): the seed primes a feed and holds no
event but its head; advance fills the buffers up to the frontier before it
releases; schedule_releases ends when the feed and the buffers are empty; an
engine error during a fill fails the run through serve's failure path, and
serve closes the feed at shutdown; `backlog` counts held-back events only.
"""

from __future__ import annotations

import asyncio
import inspect
import random
from collections.abc import Generator
from itertools import islice
from typing import TYPE_CHECKING

import pytest
from _support.emit_rows import structural_row
from _support.notices import discard_notice_sink
from _support.sidecar_builder import (
    OriginDecl,
    TypeDecl,
    key_space,
    partition_key,
    prop_column,
    write_emit,
)

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import KindStream, StreamConfig
from fabulexa_forge.errors import ElectedKeyDuplicate, ExportError
from fabulexa_forge.exporters.streaming.engine import iter_stream_events
from fabulexa_forge.exporters.streaming.mixer import MixerFeed, advance, fill_buffers
from fabulexa_forge.exporters.streaming.mixer import scheduler as scheduler_module
from fabulexa_forge.exporters.streaming.mixer.app import derive_meters
from fabulexa_forge.exporters.streaming.mixer.run_state import MixerRunState
from fabulexa_forge.exporters.streaming.mixer.scheduler import schedule_releases
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import RunDatabaseError

from ._golden_scenarios import (
    EMPTY_TOPIC,
    SCENARIOS,
    build_golden_emit,
    scenario_config,
)
from .mixer.test_mixer_serve import (
    _call_serve_mixer,
    _FakeServer,
    _FakeSink,
    _install_fake_sink,
    _install_fake_uvicorn,
)
from .test_mixer_golden import (
    MIXER_SCENARIO,
    TICK_SCRIPT,
    Operation,
    Step,
    play_tick_script,
    seed_paused_run,
)

if TYPE_CHECKING:
    from collections import deque
    from pathlib import Path

    from fabulexa_forge.exporters.streaming.mixer import ControlState, FrontierState
    from fabulexa_forge.exporters.streaming.types import StreamEvent
    from fabulexa_forge.reader.emit import Emit

_SECOND = 1_000_000_000
"""One second of sim time, in nanoseconds."""

_SCRIPTS_PER_SCENARIO = 34
"""Randomized tick scripts per golden scenario: 34 x 6 scenarios = 204."""

_SCRIPT_SEED = 20_261_204
"""The fixed seed the randomized tick scripts derive from."""

_OPERATIONS: tuple[Operation, ...] = (
    "play",
    "pause",
    "lag",
    "rate",
    "mute",
    "unmute",
    "tick",
    "tick",
    "tick",
)
"""The randomized scripts' operation pool; `tick` is weighted three to one."""

_CORRUPT_CONFIG = StreamConfig.model_validate(
    {
        "content": "state-changes",
        "keys": {"beta": "presentation_id"},
        "streams": [
            {"name": "alphas", "kind": "alpha", "properties": ["site"]},
            {"name": "betas", "kind": "beta", "properties": ["site"]},
        ],
    }
)
"""Two kind streams over the corrupted emit; `beta` elects its repeated key."""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _engine_events(emit: Emit, config: StreamConfig) -> list[StreamEvent]:
    """The whole tape the engine yields for `config` over `emit`."""
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), config.rebase, None, None)
    return list(iter_stream_events(emit, config, anchor, discard_notice_sink))


def _assert_frontier_bound(
    feed: MixerFeed, buffers: dict[str, deque[StreamEvent]], frontier: FrontierState
) -> None:
    """Every buffered event is at or before the frontier, and every feed event
    at or before it has been moved into a buffer (the feed is in event-time
    order, so its head being later than the frontier covers the rest)."""
    at = frontier.frontier_sim_time
    buffered = [event for buffer in buffers.values() for event in buffer]
    if at is None:
        assert buffered == []
    else:
        assert all(event.event_sim_time <= at for event in buffered)
        assert feed.head is None or feed.head.event_sim_time > at


def _random_script(rng: random.Random, topics: list[str]) -> list[Step]:
    """A tick script that starts playing, then applies random operator actions.

    Args:
        rng: The script's random source.
        topics: The run's topics, for the per-topic actions.

    Returns:
        The steps; the first plays with a zero delta.
    """
    steps: list[Step] = [("play", None, 0, 0.0)]
    for _ in range(rng.randint(5, 25)):
        operation = rng.choice(_OPERATIONS)
        value = (
            float(rng.randint(0, 60_000)) if operation == "lag" else rng.uniform(0, 4)
        )
        steps.append((operation, rng.choice(topics), value, rng.uniform(0, 15)))
    return steps


def _write_corrupted_emit(dest: Path) -> Path:
    """An emit whose `beta` kind repeats its presentation_id and is first used
    mid-tape: alpha a1 at 0 s and a2 at 20 s, beta b1 at 30 s and b2 at 40 s,
    both betas presenting as `B1`."""
    listed = OriginDecl("listed", "listed")
    site = prop_column(
        "prop__site", "VARCHAR", history_tracked=False, temporal_class="constant"
    )
    kinds = ("alpha", "beta")
    rows = {
        f"records__{kind}": [
            {
                **structural_row(
                    record_id, index, at * _SECOND, at * _SECOND, "listed", None
                ),
                "presentation_id": presented,
                "prop__site": "north",
            }
            for index, (record_id, at, presented) in enumerate(records)
        ]
        for kind, records in (
            ("alpha", (("a1", 0, "A1"), ("a2", 20, "A2"))),
            ("beta", (("b1", 30, "B1"), ("b2", 40, "B1"))),
        )
    }
    write_emit(
        dest,
        types=tuple(
            TypeDecl(
                name=kind,
                role="dimension",
                origins=(listed,),
                presentation_id_type="VARCHAR",
                properties=(site,),
            )
            for kind in kinds
        ),
        rows={"history": [], **rows},
        branches=[
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": 100 * _SECOND,
                "replication": "",
            }
        ],
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            },
            "presentation_keys": {
                kind: {
                    "key": partition_key(
                        key_space("counter", prefix=kind[0], width=1, start=1)
                    )
                }
                for kind in kinds
            },
        },
    )
    return dest


def _events_then_raise(
    events: Generator[StreamEvent, None, None], count: int, error: Exception
) -> Generator[StreamEvent, None, None]:
    """Yield `count` of `events`, then raise `error` (a failing batch read);
    `events` is closed either way."""
    try:
        yield from islice(events, count)
        raise error
    finally:
        events.close()


class _SteppingClock:
    """A fake monotonic clock that advances `step` seconds on every reading."""

    def __init__(self, step: float) -> None:
        self.now = 0.0
        self.step = step

    def __call__(self) -> float:
        self.now += self.step
        return self.now


class _Collected:
    """An async sink that keeps every event delivered to it."""

    def __init__(self) -> None:
        self.events: list[StreamEvent] = []

    async def __call__(self, event: StreamEvent) -> None:
        self.events.append(event)


class _BudgetSleep:
    """A fake sleep that fails the run once it has slept `budget` ticks, so a
    loop that never terminates fails instead of hanging."""

    def __init__(self, budget: int) -> None:
        self.budget = budget

    async def __call__(self, seconds: float) -> None:
        self.budget -= 1
        assert self.budget > 0, "schedule_releases did not terminate"


def _schedule(
    feed: MixerFeed,
    buffers: dict[str, deque[StreamEvent]],
    control: ControlState,
    frontier: FrontierState,
) -> list[StreamEvent]:
    """Run schedule_releases to its return on a fake clock ten seconds a tick.

    Returns:
        Every released event, in release order.
    """
    sink = _Collected()
    asyncio.run(
        schedule_releases(
            feed,
            buffers,
            control,
            frontier,
            sink,
            _BudgetSleep(1_000),
            _SteppingClock(10.0),
            0.1,
        )
    )
    return sink.events


def _run_state(emit: Emit, config: StreamConfig, playing: bool) -> MixerRunState:
    """A mixer run over `emit`, seeded and set `playing`, on a clock that
    advances ten seconds a reading (serve's fake server ticks about ten
    times)."""
    feed, buffers, control, frontier = seed_paused_run(emit, config)
    control.transport.playing = playing
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), config.rebase, None, None)
    assert anchor is not None
    return MixerRunState(
        control=control,
        frontier=frontier,
        buffers=buffers,
        anchor=anchor,
        monotonic=_SteppingClock(10.0),
        play_origin_monotonic=None,
        feed=feed,
    )


def _serve(
    state: MixerRunState, server: _FakeServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run serve_mixer over `state` with `server` and a fake sink; however it
    ends, assert the feed's iterator is a closed generator.

    Raises:
        Whatever serve_mixer re-raises.
    """
    _install_fake_uvicorn(monkeypatch, server)
    _install_fake_sink(monkeypatch, _FakeSink())
    try:
        asyncio.run(_call_serve_mixer(state, server))
    finally:
        assert inspect.getgeneratorstate(state.feed.events) == inspect.GEN_CLOSED


def _forbidden_advance(*args: object) -> list[StreamEvent]:
    """Stands in for advance where the loop must not call it."""
    raise AssertionError("advance was called")


# ---------------------------------------------------------------------------
# Claim 14: the seed primes the feed and holds no event but its head
# ---------------------------------------------------------------------------


def test_seed_buffers_empty_and_head_is_engine_first_event(tmp_path: Path) -> None:
    """The seed's buffers are empty and its feed's head is the engine's first event."""
    config = scenario_config(MIXER_SCENARIO)
    with open_emit(build_golden_emit(tmp_path)) as emit:
        feed, buffers, _, _ = seed_paused_run(emit, config)
        tape = _engine_events(emit, config)
    assert {topic: len(buffer) for topic, buffer in buffers.items()} == {
        "sensors": 0,
        "assets.valves": 0,
    }
    assert feed.head == tape[0]


def test_seed_eager_pass_error_raises_unchanged(tmp_path: Path) -> None:
    """An eager-pass error raises from seed_mixer_run as the engine raises it."""
    config = StreamConfig(
        content="state-changes",
        streams=[KindStream(name="ghosts", kind="ghost", properties=["status"])],
    )
    with open_emit(build_golden_emit(tmp_path)) as emit:
        with pytest.raises(ExportError) as from_engine:
            _engine_events(emit, config)
        with pytest.raises(ExportError) as from_seed:
            seed_paused_run(emit, config)
    assert type(from_seed.value) is type(from_engine.value)
    assert str(from_seed.value) == str(from_engine.value)


# ---------------------------------------------------------------------------
# Claim 16: the buffers hold only events at or before the frontier
# ---------------------------------------------------------------------------


def test_fill_buffers_moves_through_the_bound_and_keeps_the_next_head(
    tmp_path: Path,
) -> None:
    """fill_buffers moves the events at or before its bound into their topics'
    buffers in feed order and leaves the first later event as the head."""
    config = scenario_config(MIXER_SCENARIO)
    with open_emit(build_golden_emit(tmp_path)) as emit:
        feed, buffers, _, _ = seed_paused_run(emit, config)
        tape = _engine_events(emit, config)
        fill_buffers(feed, buffers, 20 * _SECOND)
    moved = [event for event in tape if event.event_sim_time <= 20 * _SECOND]
    for topic, buffer in buffers.items():
        assert list(buffer) == [event for event in moved if event.topic == topic]
    assert feed.head == tape[len(moved)]


def test_golden_tick_script_buffers_only_through_the_frontier(
    tmp_path: Path,
) -> None:
    """After every tick of the golden script, the buffers hold only events at
    or before the frontier and the feed holds none of them."""
    with open_emit(build_golden_emit(tmp_path)) as emit:
        run = seed_paused_run(emit, scenario_config(MIXER_SCENARIO))
        _assert_frontier_bound(run[0], run[1], run[3])
        for _ in play_tick_script(*run, TICK_SCRIPT):
            _assert_frontier_bound(run[0], run[1], run[3])


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_random_tick_scripts_buffer_only_through_the_frontier(
    tmp_path: Path, scenario: str
) -> None:
    """Over seeded random tick scripts on every golden scenario, the buffers
    hold only events at or before the frontier after every tick."""
    rng = random.Random(f"{_SCRIPT_SEED}:{scenario}")
    config = scenario_config(scenario)
    with open_emit(build_golden_emit(tmp_path)) as emit:
        for _ in range(_SCRIPTS_PER_SCENARIO):
            run = seed_paused_run(emit, config)
            script = _random_script(rng, list(run[1]))
            for _ in play_tick_script(*run, script):
                _assert_frontier_bound(run[0], run[1], run[3])


# ---------------------------------------------------------------------------
# Claim 17: termination and the failure path
# ---------------------------------------------------------------------------


def test_schedule_releases_returns_once_feed_and_buffers_are_empty(
    tmp_path: Path,
) -> None:
    """schedule_releases plays the whole tape from the feed and returns once
    the feed is exhausted and every buffer is empty."""
    config = scenario_config(MIXER_SCENARIO)
    with open_emit(build_golden_emit(tmp_path)) as emit:
        feed, buffers, control, frontier = seed_paused_run(emit, config)
        control.transport.playing = True
        released = _schedule(feed, buffers, control, frontier)
        tape = _engine_events(emit, config)
    assert sorted(released, key=lambda event: event.seq) == tape
    assert feed.head is None
    assert not any(buffers.values())


def test_schedule_releases_zero_event_emit_returns_before_advance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On a zero-event emit the feed is exhausted at seed, and the loop returns
    before it calls advance."""
    scenario, topic = EMPTY_TOPIC
    full = scenario_config(scenario)
    config = full.model_copy(
        update={"streams": [s for s in full.streams if s.name == topic]}
    )
    monkeypatch.setattr(scheduler_module, "advance", _forbidden_advance)
    with open_emit(build_golden_emit(tmp_path)) as emit:
        feed, buffers, control, frontier = seed_paused_run(emit, config)
        control.transport.playing = True
        assert feed.head is None
        assert _schedule(feed, buffers, control, frontier) == []


def test_serve_closes_the_feed_at_shutdown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run stopped mid-tape leaves no error, and serve closes the feed's
    engine iterator at shutdown."""
    with open_emit(build_golden_emit(tmp_path)) as emit:
        state = _run_state(emit, scenario_config(MIXER_SCENARIO), playing=False)
        _serve(state, _FakeServer(), monkeypatch)
    assert state.feed.head is not None


def test_fill_run_database_error_fails_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A batch read failing during a fill fails the release task; serve shuts
    down and re-raises it."""
    error = RunDatabaseError("simulated batch read failure")
    server = _FakeServer()
    with open_emit(build_golden_emit(tmp_path)) as emit:
        state = _run_state(emit, scenario_config(MIXER_SCENARIO), playing=True)
        state.feed.events = _events_then_raise(state.feed.events, 3, error)
        with pytest.raises(RunDatabaseError) as raised:
            _serve(state, server, monkeypatch)
    assert raised.value is error
    assert server.should_exit


@pytest.mark.nonconformant_emit(
    checks={"C25"},
    reason="the repeated elected key is the guard's subject",
)
def test_elected_key_duplicate_fails_the_run_before_any_event_is_released(
    tmp_path: Path,
) -> None:
    """On an unmarked emit whose repeated elected key is on a kind first used
    mid-tape, the run fails at its seed, before any event is released: the
    streaming guard is a pre-pass before the first event (design doc
    `docs/architecture/key-election.md` § The elected-key uniqueness guard;
    spec decision 11), so the seed raises ElectedKeyDuplicate where it opens
    the engine, and no feed, frontier or delivery edge ever exists."""
    with open_emit(_write_corrupted_emit(tmp_path)) as emit:
        with pytest.raises(ElectedKeyDuplicate):
            seed_paused_run(emit, _CORRUPT_CONFIG)
        with pytest.raises(ElectedKeyDuplicate):
            iter_stream_events(emit, _CORRUPT_CONFIG, None, discard_notice_sink)


# ---------------------------------------------------------------------------
# Claim 18: backlog counts held-back events only
# ---------------------------------------------------------------------------


def test_backlog_zero_before_first_play_tick_and_after_drain(tmp_path: Path) -> None:
    """Every topic's backlog is 0 while launched paused and after the drain."""
    config = scenario_config(MIXER_SCENARIO)
    with open_emit(build_golden_emit(tmp_path)) as emit:
        state = _run_state(emit, config, playing=False)
        advance(state.feed, state.buffers, state.control, state.frontier, 10.0)
        assert [t.backlog for t in derive_meters(state).topics] == [0, 0]
        state.control.transport.playing = True
        _schedule(state.feed, state.buffers, state.control, state.frontier)
    assert [t.backlog for t in derive_meters(state).topics] == [0, 0]


def test_backlog_of_muted_topic_is_its_events_between_edge_and_frontier(
    tmp_path: Path,
) -> None:
    """A muted topic's backlog is its events in (edge, frontier], never the
    rest of the run."""
    config = scenario_config(MIXER_SCENARIO)
    with open_emit(build_golden_emit(tmp_path)) as emit:
        state = _run_state(emit, config, playing=True)
        tape = _engine_events(emit, config)
        run = (state.feed, state.buffers, state.control, state.frontier)
        script: list[Step] = [
            ("tick", None, 0, 0.0),
            ("mute", "sensors", 0, 10.0),
            ("tick", None, 0, 15.0),
        ]
        for _ in play_tick_script(*run, script):
            pass
    edge = state.frontier.edges["sensors"]
    at = state.frontier.frontier_sim_time
    assert edge is not None and at is not None
    held = [e for e in tape if e.topic == "sensors" and edge < e.event_sim_time <= at]
    later = [e for e in tape if e.topic == "sensors" and e.event_sim_time > at]
    backlog = {t.topic: t.backlog for t in derive_meters(state).topics}
    assert held and later
    assert backlog["sensors"] == len(held)
