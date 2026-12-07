"""Tier-1 identical-output goldens: today's full play and snapshots pinned,
and every bounded answer checked against the pinned full play.

Each case (`_golden_cases.CASES`: three conformant emits, three selections
each) compares today's capture to its golden directory through
`_support.golden` (`FORGE_REGENERATE_GOLDENS=1` rewrites and fails). The
bounded answers derive from the golden full play: `events(S, E)` is it
filtered to `S <= event_sim_time < E` with `seq` unchanged; `seek(T).events()`
is it after `T`; `seek(T).snapshot()` renders as `snapshot(T)`'s golden
tables wherever those are captured. Every golden comparison runs at a tier-1
batch of 1 row, of 2 rows and of the default `_BATCH_ROWS` (monkeypatched): no
output depends on the batch.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from _support.conformant import assert_conformant
from _support.golden import assert_matches_golden_dir

from fabulexa_forge.playback import events as playback_events

from ._golden_cases import (
    CASES,
    EVERY_ATOM,
    FIXTURES,
    GoldenCase,
    GoldenFixture,
    bound_pairs,
    capture_case,
    golden_event_lines,
    golden_files,
    golden_instants,
    line_sim_time,
    open_case_playback,
    render_event,
    snapshot_files,
    snapshot_instants,
)

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(scope="module")
def emit_dirs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Each fixture's emit, built once for the module, by fixture name."""
    return {
        fixture.name: fixture.build(tmp_path_factory.mktemp(fixture.name))
        for fixture in FIXTURES
    }


BATCH_ROWS = (1, 2, playback_events._BATCH_ROWS)
"""The tier-1 batch sizes every golden comparison runs at: one row, two rows,
and the default."""


@pytest.fixture(params=BATCH_ROWS, ids=("batch_rows=1", "batch_rows=2", "default"))
def batch_rows(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Set tier 1's rows per batch to the parameter for one test."""
    monkeypatch.setattr(playback_events, "_BATCH_ROWS", request.param)


def _fixture_id(fixture: GoldenFixture) -> str:
    return fixture.name


def _case_id(case: GoldenCase) -> str:
    return case.case_id


@pytest.mark.parametrize("fixture", FIXTURES, ids=_fixture_id)
def test_fixture_emit_is_conformant(
    emit_dirs: dict[str, Path], fixture: GoldenFixture
) -> None:
    """Every golden emit passes every conformance check."""
    assert_conformant(emit_dirs[fixture.name])


@pytest.mark.parametrize("fixture", FIXTURES, ids=_fixture_id)
def test_instance_restriction_is_strict_subset(fixture: GoldenFixture) -> None:
    """The instance-restricted selection names a strict, non-empty subset of
    the restricted kind's and of the owner kind's records in the full play."""
    lines = golden_event_lines(GoldenCase(fixture, EVERY_ATOM))
    ids_by_kind: dict[str, set[str]] = {}
    for line in lines:
        event = json.loads(line)
        if "kind" in event["atom"]:
            ids_by_kind.setdefault(event["atom"]["kind"], set()).add(event["record_id"])
    for kind, ids in (
        (fixture.restricted_kind, fixture.restricted_record_ids),
        (fixture.restricted_owner_kind, fixture.restricted_owner_record_ids),
    ):
        assert ids, kind
        assert ids < ids_by_kind[kind], kind


@pytest.mark.usefixtures("batch_rows")
@pytest.mark.parametrize("case", CASES, ids=_case_id)
def test_capture_matches_golden(emit_dirs: dict[str, Path], case: GoldenCase) -> None:
    """Today's full play and snapshot tables equal the case's golden files."""
    assert_matches_golden_dir(
        case.directory, capture_case(emit_dirs[case.fixture.name], case)
    )


@pytest.mark.usefixtures("batch_rows")
@pytest.mark.parametrize("case", CASES, ids=_case_id)
def test_bounded_events_are_the_filtered_full_play(
    emit_dirs: dict[str, Path], case: GoldenCase
) -> None:
    """events(S, E) is the golden full play filtered to S <= t < E, seq kept."""
    golden = golden_event_lines(case)
    pairs = bound_pairs(case.fixture, golden_instants(case.fixture))
    with open_case_playback(emit_dirs[case.fixture.name], case) as (playback, _):
        for start, end in pairs:
            expected = [
                line
                for line in golden
                if (start is None or start <= line_sim_time(line))
                and (end is None or line_sim_time(line) < end)
            ]
            actual = [render_event(event) for event in playback.events(start, end)]
            assert actual == expected, f"events({start}, {end})"


@pytest.mark.usefixtures("batch_rows")
@pytest.mark.parametrize("case", CASES, ids=_case_id)
def test_seek_is_the_golden_tail_and_snapshot(
    emit_dirs: dict[str, Path], case: GoldenCase
) -> None:
    """seek(T).events() is the golden full play after T; seek(T).snapshot()
    renders as snapshot(T)'s golden tables where captured."""
    golden = golden_event_lines(case)
    instants = golden_instants(case.fixture)
    captured = set(snapshot_instants(case.fixture, instants))
    expected_files = golden_files(case)
    with open_case_playback(emit_dirs[case.fixture.name], case) as (
        playback,
        selection,
    ):
        for at in instants:
            position = playback.seek(at)
            tail = [line for line in golden if line_sim_time(line) > at]
            assert [render_event(event) for event in position.events()] == tail, (
                f"seek({at}).events()"
            )
            if at in captured:
                tables = snapshot_files(position.snapshot(), selection)
                assert tables == {name: expected_files[name] for name in tables}, (
                    f"seek({at}).snapshot()"
                )
