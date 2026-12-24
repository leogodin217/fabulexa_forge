"""Which lengths a stream's `duration` election refuses under a `state` selector.

The typed world (`_support.typed_world`), its `qty` a length of time: g0 is
created `listed` and `sold` from `CHANGED_AT`, g2 stays `listed`. On an unmarked
bundle a length that is not whole refuses the stream before its first event
when an event or a seek snapshot can show it: when the record holds it while
the selector selects the record. A length held only outside the selection
streams nothing and refuses nothing. A membership stream shows every interval's.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pytest
from _support.corrupted_marker import mark_bundle
from _support.edited_emit import execute_recounted
from _support.notices import discard_notice_sink
from _support.typed_places import execute, write_bundle
from _support.typed_world import (
    CHANGED_AT,
    DAY_NS,
    GADGET_IDS,
    PAIRS_TABLE,
    TYPED_SLICE_AT,
    write_typed_pairs_emit,
)

from fabulexa_forge.config.models import StreamConfig
from fabulexa_forge.errors import DurationNotWhole
from fabulexa_forge.playback.refusal import PlaybackRefused
from fabulexa_forge.playback.stream import open_stream_playback
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from _pytest.mark.structures import ParameterSet

INEXACT = str(DAY_NS + 1)
"""One nanosecond over a day."""

BETWEEN = CHANGED_AT + 2 * DAY_NS
"""An instant between the change and the tape's end."""

SEEKS = (0, CHANGED_AT - DAY_NS, CHANGED_AT, BETWEEN, TYPED_SLICE_AT)
"""Seek positions: every instant a case writes at but the last whole one, and the
tape's end."""

WHOLE_CREATED = 1
"""Every gadget's days from creation, unless a test writes another."""

WHOLE_CHANGED = 2
"""Every gadget's days from the change, unless a test writes another."""


def _write_days(root: Path, texts: dict[tuple[str, int], str | None]) -> Path:
    """The typed world with whole-day lengths but for `texts` ((gadget, instant)
    -> nanoseconds, or None for no write there), each records cell holding its
    gadget's last one."""
    lengths: dict[tuple[str, int], str | None] = {
        (gadget, instant): str(days * DAY_NS)
        for gadget in GADGET_IDS
        for instant, days in ((0, WHOLE_CREATED), (CHANGED_AT, WHOLE_CHANGED))
    } | texts
    bundle = write_bundle(
        root,
        {
            (gadget, "qty", instant): text or ""
            for (gadget, instant), text in lengths.items()
        },
    )
    execute_recounted(
        bundle,
        "DELETE FROM history WHERE property = 'qty' AND value = ''",
        "UPDATE records__gadget SET prop__qty = (SELECT CAST(arg_max(value, sim_time)"
        " AS BIGINT) FROM history WHERE property = 'qty' AND kind = 'gadget'"
        " AND history.record_id = records__gadget.record_id)",
    )
    return bundle


def _config(state: str, scope: dict[str, list[str]]) -> StreamConfig:
    """`qty` in days, over the gadgets whose `sale` is `state`."""
    return StreamConfig.model_validate(
        {
            "content": "state-changes",
            "streams": [
                {
                    "name": "lengths",
                    "kind": "gadget",
                    "properties": ["qty"],
                    "state": {"sale": state},
                    "render": {"qty": {"duration": "days"}},
                    **scope,
                }
            ],
        }
    )


def _shown(bundle: Path, config: StreamConfig) -> dict[str, list[object]]:
    """Every `qty` the stream shows: `events` over the whole tape, `seeks` in
    the snapshots at `SEEKS`."""
    with open_emit(bundle) as emit:
        head = open_stream_playback(emit, config, None, discard_notice_sink)
        played = {
            "events": list(head.events(None, None)),
            "seeks": [event for at in SEEKS for event in head.seek(at, at + 1)],
        }
    return {
        entry: [event.after["qty"] for event in events if event.after is not None]
        for entry, events in played.items()
    }


@dataclass(frozen=True)
class Case:
    """One placing of `INEXACT`, and where the stream shows it."""

    state: str
    """The `sale` state the stream selects."""
    texts: dict[tuple[str, int], str | None]
    """`_write_days`' texts."""
    shown_in: set[str]
    """The entries of `_shown` that hold `INEXACT`; empty refuses nothing."""
    scope: dict[str, list[str]] = field(default_factory=dict)
    """The stream's `only` / `ignore`."""
    cell_of: str | None = None
    """The gadget whose records cell alone is `INEXACT`."""

    def write(self, root: Path) -> Path:
        """The unmarked bundle."""
        bundle = _write_days(root, self.texts)
        if self.cell_of is not None:
            execute(
                bundle,
                f"UPDATE records__gadget SET prop__qty = {INEXACT}"
                f" WHERE record_id = '{self.cell_of}'",
            )
        return bundle


_WHOLE_AGAIN: dict[tuple[str, int], str | None] = {
    ("g0", BETWEEN): INEXACT,
    ("g0", BETWEEN + DAY_NS): str(3 * DAY_NS),
}
"""g0's length not whole for one day between the change and the tape's end."""

CASES = {
    "never-selected": Case(
        "sold", {("g2", 0): INEXACT, ("g2", BETWEEN): INEXACT}, set()
    ),
    "never-selected-cell": Case("sold", {}, set(), cell_of="g2"),
    "held-before-entering": Case("sold", {("g0", 0): INEXACT}, set()),
    "written-by-the-leaving-instant": Case(
        "listed", {("g0", CHANGED_AT): INEXACT}, set()
    ),
    "written-after-leaving": Case("listed", {("g0", BETWEEN): INEXACT}, set()),
    "shown-on-entering": Case(
        "sold", {("g0", CHANGED_AT): INEXACT}, {"events", "seeks"}
    ),
    "held-from-before-entering": Case(
        "sold",
        {("g0", CHANGED_AT - DAY_NS): INEXACT, ("g0", CHANGED_AT): None},
        {"events", "seeks"},
    ),
    "written-while-selected": Case("sold", _WHOLE_AGAIN, {"events", "seeks"}),
    "held-until-leaving": Case("listed", {("g0", 0): INEXACT}, {"events", "seeks"}),
    "outside-only": Case("sold", _WHOLE_AGAIN, {"seeks"}, {"only": ["price"]}),
    "ignored": Case("sold", _WHOLE_AGAIN, {"seeks"}, {"ignore": ["qty"]}),
    "closing-r": Case("sold", {}, {"events", "seeks"}, cell_of="g0"),
}
"""Every way a selected stream meets a length that is not whole."""


def _params(names: Iterable[str]) -> list[ParameterSet]:
    """These `CASES`; one whose cell alone is changed disagrees with its
    `history`, as its marker says."""
    cell_alone = pytest.mark.nonconformant_emit(
        reason="a records cell alone holds the length, for the closing r to show",
        checks=frozenset({"C6"}),
    )
    return [
        pytest.param(
            CASES[name], id=name, marks=[cell_alone] if CASES[name].cell_of else []
        )
        for name in names
    ]


@pytest.mark.parametrize("case", _params(CASES))
def test_a_marked_bundle_shows_the_length_where_the_case_says(
    case: Case, tmp_path: Path
) -> None:
    """On the case's bundle marked by `corrupt`, which refuses nothing, the
    nanoseconds go out as text in exactly the entries the case names."""
    shown = _shown(mark_bundle(case.write(tmp_path)), _config(case.state, case.scope))

    assert {entry for entry, days in shown.items() if INEXACT in days} == case.shown_in


@pytest.mark.parametrize(
    "case", _params(name for name, case in CASES.items() if case.shown_in)
)
def test_a_length_the_stream_can_show_refuses_before_the_first_event(
    case: Case, tmp_path: Path
) -> None:
    """A whole play, a play bounded before the length is written and a seek each
    raise at the first pull, naming the stream, field, value and unit."""
    with open_emit(case.write(tmp_path)) as emit:
        config = _config(case.state, case.scope)
        head = open_stream_playback(emit, config, None, discard_notice_sink)
        for pulled in (head.events(None, None), head.events(0, 1), head.seek(0)):
            with pytest.raises(PlaybackRefused) as refused:
                next(pulled)
            cause = refused.value.__cause__
            assert isinstance(cause, DurationNotWhole)
            for named in ("lengths", "qty", INEXACT, "days"):
                assert named in str(cause)


@pytest.mark.parametrize(
    "case", _params(name for name, case in CASES.items() if not case.shown_in)
)
def test_a_length_the_stream_never_shows_refuses_nothing(
    case: Case, tmp_path: Path
) -> None:
    """The whole play and the seeks deliver the selected gadgets' whole days, and
    nothing else."""
    shown = _shown(case.write(tmp_path), _config(case.state, case.scope))

    held = {"sold": {WHOLE_CHANGED}, "listed": {WHOLE_CREATED, WHOLE_CHANGED}}
    assert {entry: set(days) for entry, days in shown.items()} == {
        "events": held[case.state],
        "seeks": held[case.state],
    }


def test_a_membership_streams_length_refuses_before_the_first_event(
    tmp_path: Path,
) -> None:
    """Whole days in every pairing interval but the last to be joined: each way of
    reading the stream raises at its first pull, naming the stream, field, value
    and unit."""
    bundle = write_typed_pairs_emit(tmp_path)
    execute(
        bundle,
        f"UPDATE {PAIRS_TABLE} SET elem__stake = CASE WHEN joined_sim_time ="
        f" (SELECT MAX(joined_sim_time) FROM {PAIRS_TABLE})"
        f" THEN {INEXACT} ELSE {DAY_NS} END",
    )
    stream = {
        "name": "pairs",
        "membership": {"kind": "engine__pairing", "property": "pairs"},
        "fields": ["stake"],
        "render": {"stake": {"duration": "days"}},
    }
    config = StreamConfig.model_validate(
        {"content": "membership-events", "streams": [stream]}
    )
    with open_emit(bundle) as emit:
        head = open_stream_playback(emit, config, None, discard_notice_sink)
        for pulled in (head.events(None, None), head.events(0, 1), head.seek(0)):
            with pytest.raises(PlaybackRefused) as refused:
                next(pulled)
            cause = refused.value.__cause__
            assert isinstance(cause, DurationNotWhole)
            assert str(cause) == (
                f"column 'stake' on 'pairs': value {INEXACT} ns is not a whole"
                " number of days"
            )
