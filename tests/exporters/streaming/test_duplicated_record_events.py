"""A `team` stream over the bed world with `t001` duplicated (claims 38, 39).

The stream's change scope is `only: [status, shift]`. Each copy is folded at
row grain, so `t001` gives 2 `c` and 4 `u` under `properties: [name]` and `[]`.
A repeated record_id ties the copies' events on (event_sim_time, event_class,
record_id), so the stream's order key carries the after-image tail: on the
typo'd copy each tied pair is ordered by its `name`.
"""

from __future__ import annotations

from collections import Counter
from itertools import groupby
from typing import TYPE_CHECKING

import pytest
from _support.notices import discard_notice_sink
from derivations.test_fold_row_grain import (
    DUPLICATED_TEAM,
    TEAM_NAME,
    TEAM_SCOPE,
    build_bed_worlds,
    typo_name,
)

from fabulexa_forge.config.models import KindStream, StreamConfig
from fabulexa_forge.exporters.streaming.engine import iter_stream_events
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.exporters.streaming.types import StreamEvent


def team_events(emit_dir: Path, properties: list[str]) -> list[StreamEvent]:
    """`t001`'s events of a `team` stream projecting `properties`, seq order."""
    config = StreamConfig(
        content="state-changes",
        streams=[
            KindStream(
                name="teams",
                kind="team",
                properties=properties,
                only=sorted(TEAM_SCOPE),
            )
        ],
    )
    with open_emit(emit_dir) as emit:
        return [
            event
            for event in iter_stream_events(
                emit, config, None, notice_sink=discard_notice_sink
            )
            if event.record_id == DUPLICATED_TEAM
        ]


@pytest.fixture(scope="module")
def worlds(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The clean bed world and its duplicated bundles."""
    return build_bed_worlds(tmp_path_factory.mktemp("duplicated_record_events"))


@pytest.mark.parametrize("world", ["exact", "typo"])
@pytest.mark.parametrize("properties", [["name"], []], ids=str)
def test_duplicated_team_gives_two_creates_and_four_updates(
    world: str, properties: list[str], worlds: dict[str, Path]
) -> None:
    """Claim 38: 2 `c` and 4 `u` for `t001`, against 1 and 2 clean."""
    clean = Counter(e.op for e in team_events(worlds["clean"], properties))
    duplicated = Counter(e.op for e in team_events(worlds[world], properties))
    assert clean == Counter({"c": 1, "u": 2})
    assert duplicated == Counter({"c": 2, "u": 4})


def test_tied_copies_order_by_after_image(worlds: dict[str, Path]) -> None:
    """Claim 39: each tied pair of the typo'd copies' events is one event per
    copy, each with its own row's `name`, adjacent in seq and ordered by it."""
    events = team_events(worlds["typo"], ["name"])
    pairs = [
        list(group)
        for _, group in groupby(events, key=lambda e: (e.event_sim_time, e.op))
    ]
    expected = sorted([TEAM_NAME, typo_name(worlds["typo"])])
    assert len(pairs) == 3
    for pair in pairs:
        assert [e.after["name"] for e in pair if e.after is not None] == expected
        assert [e.seq for e in pair] == [pair[0].seq, pair[0].seq + 1]
