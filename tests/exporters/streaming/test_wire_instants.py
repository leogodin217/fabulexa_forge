"""Every instant a stream carries prints in the form of the event's `ts`.

`_write_visits` is the world: one `visit`, v0, created at `_CREATED` in an emit
sliced a day later. Its `day` DATE, `at` TIME, `seen` TIMESTAMP and `due`
TIMESTAMP WITH TIME ZONE are tracked and written twice, at creation and an hour
later; `fine` TIMESTAMP_NS and `born`, a BIGINT sim-instant, are constant.

- A declared temporal column prints as Python's `isoformat` does, from creation
  to the closing event, and a seek prints it alike.
- On a marked bundle a `history` text that is neither the type's own nor the
  wire's goes out as it is and is counted; on an unmarked one only a text the
  type cannot read does.
- An elected `timestamptz` and `created_sim_time` print the characters `ts` has
  for the same instant, whatever the zone's offset, the clock's grain and the
  instant's fraction or sign.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

import pytest
from _support.corrupted_marker import mark_bundle
from _support.emit_rows import history_row, structural_row
from _support.notices import (
    RecordingNoticeSink,
    discard_notice_sink,
    sent_as_text_counts,
)
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column, write_emit

from fabulexa_forge.anchor import EffectiveAnchor, render_ts
from fabulexa_forge.config.models import StreamConfig
from fabulexa_forge.exporters.streaming.engine import iter_stream_events
from fabulexa_forge.playback.stream import open_stream_playback
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from fabulexa_forge.anchor import TemporalGrain
    from fabulexa_forge.exporters.streaming.types import StreamEvent
    from fabulexa_forge.notices import Notice

_HOUR = 3_600 * 10**9
_CREATED = 90 * 60 * 10**9 + 123_456_789
"""v0's creation: an hour and a half in, with a fraction finer than a µs."""

_CHANGED = _CREATED + _HOUR
_SLICE_AT = _CREATED + 24 * _HOUR

_TRACKED = {
    "day": "DATE",
    "at": "TIME",
    "seen": "TIMESTAMP",
    "due": "TIMESTAMP WITH TIME ZONE",
}
_TEXTS = {
    "day": ("2026-01-05", "2026-01-06"),
    "at": ("08:00:00", "08:00:00.5"),
    "seen": ("2026-01-05 08:00:00", "1960-02-29 23:59:59.000001"),
    "due": ("2026-01-05 08:00:00+00", "2026-07-05 08:00:00.25+00"),
}
"""Each tracked property's two `history` texts, as DuckDB writes them in UTC."""

_FINE = "2026-01-05 08:00:00.123456789"


def _write_visits(
    dest: Path,
    *,
    texts: Mapping[str, tuple[str, str]] = _TEXTS,
    born: int = 0,
) -> Path:
    """Write the visit world (module docstring) into `dest`, created here.
    Conformant whatever `texts` are: C6 compares no temporal column.

    Args:
        dest: The emit directory.
        texts: Each tracked property's two `history` texts; the records cells
            hold `_TEXTS`' second values whatever these are.
        born: v0's `born`.

    Returns:
        `dest`.
    """
    dest.mkdir()
    constant = {"fine": "TIMESTAMP_NS", "born": "BIGINT"}
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="visit",
                role="fact",
                origins=(OriginDecl("listed", "listed"),),
                properties=(
                    *(
                        prop_column(
                            f"prop__{name}",
                            sql_type,
                            history_tracked=True,
                            temporal_class="tracked",
                        )
                        for name, sql_type in _TRACKED.items()
                    ),
                    *(
                        prop_column(
                            f"prop__{name}",
                            sql_type,
                            history_tracked=False,
                            temporal_class="constant",
                        )
                        for name, sql_type in constant.items()
                    ),
                ),
            ),
        ),
        branches=[
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": _SLICE_AT,
                "replication": "",
            }
        ],
        rows={
            "records__visit": [
                {
                    **structural_row("v0", 0, _CREATED, _CHANGED, "listed", None),
                    **{f"prop__{name}": pair[1] for name, pair in _TEXTS.items()},
                    "prop__fine": _FINE,
                    "prop__born": born,
                }
            ],
            "history": [
                history_row("visit", "v0", name, at, text)
                for name, pair in texts.items()
                for at, text in zip((_CREATED, _CHANGED), pair, strict=True)
            ],
        },
    )
    return dest


def _anchor(
    zone: str, start: datetime, grain: TemporalGrain | None = None
) -> EffectiveAnchor:
    """The clock whose sim time 0 is `start`, read in `zone`."""
    return EffectiveAnchor(
        start_instant=start.astimezone(ZoneInfo(zone)),
        timezone=ZoneInfo(zone),
        grain=grain,
    )


_KOLKATA = _anchor("Asia/Kolkata", datetime(2026, 1, 1, tzinfo=timezone.utc))


def _config(properties: Sequence[str], **options: object) -> StreamConfig:
    """One stream `visits` of `properties`."""
    stream = {
        "name": "visits",
        "kind": "visit",
        "properties": list(properties),
        **options,
    }
    return StreamConfig.model_validate(
        {"content": "state-changes", "streams": [stream]}
    )


def _played(
    bundle: Path, config: StreamConfig, anchor: EffectiveAnchor
) -> tuple[list[StreamEvent], list[Notice]]:
    """Every event of `config` over `bundle` and the notices delivered."""
    sink = RecordingNoticeSink()
    with open_emit(bundle) as emit:
        return list(iter_stream_events(emit, config, anchor, sink)), sink.notices


def _images(events: Sequence[StreamEvent]) -> list[tuple[str, dict[str, object]]]:
    """Each event's (op, after-image less its identity)."""
    return [
        (event.op, {k: v for k, v in event.after.items() if k != "record_id"})
        for event in events
        if event.after is not None
    ]


# ---------------------------------------------------------------------------
# Declared temporal columns
# ---------------------------------------------------------------------------

_CREATED_IMAGE = {
    "day": "2026-01-05",
    "at": "08:00:00",
    "seen": "2026-01-05T08:00:00",
    "due": "2026-01-05T13:30:00+05:30",
}
_CHANGED_IMAGE = {
    "day": "2026-01-06",
    "at": "08:00:00.500000",
    "seen": "1960-02-29T23:59:59.000001",
    "due": "2026-07-05T13:30:00.250000+05:30",
}
"""`_TEXTS` on the wire, `due` in Kolkata."""


@pytest.mark.parametrize("marked", [False, True])
def test_declared_temporal_columns_print_the_iso_form(
    tmp_path: Path, marked: bool
) -> None:
    """A `c`, a `u` and a seek's `r` print each declared temporal type in its
    ISO form, a nanosecond type as DuckDB's text with a `T`; no text of the
    type's own is counted, on a marked bundle either."""
    bundle = _write_visits(tmp_path / "emit")
    if marked:
        mark_bundle(bundle)
    config = _config([*_TRACKED, "fine"])

    events, notices = _played(bundle, config, _KOLKATA)
    with open_emit(bundle) as emit:
        head = open_stream_playback(emit, config, _KOLKATA, discard_notice_sink)
        seeded = list(head.seek(_CHANGED, _CHANGED + 1))

    fine = {"fine": "2026-01-05T08:00:00.123456789"}
    assert _images(events) == [
        ("c", _CREATED_IMAGE | fine),
        ("u", _CHANGED_IMAGE | fine),
    ]
    assert _images(seeded) == [("r", _CHANGED_IMAGE | fine)]
    assert notices == []


def test_marked_bundle_sends_an_untidy_temporal_text(tmp_path: Path) -> None:
    """On a marked bundle a date of another spelling, a text that is no date and
    a fraction DuckDB does not write go out as they are, each counted; the
    closing `r` restores the cells."""
    texts = {
        **_TEXTS,
        "day": ("2026-1-5", "garbage"),
        "at": ("08:00", "08:00:00.5"),
        "seen": ("2026-01-05 08:00:00.000", "never"),
        "due": ("soon", _TEXTS["due"][1]),
    }
    bundle = mark_bundle(_write_visits(tmp_path / "emit", texts=texts))

    events, notices = _played(bundle, _config(list(_TRACKED)), _KOLKATA)

    assert _images(events) == [
        (
            "c",
            {
                "day": "2026-1-5",
                "at": "08:00",
                "seen": "2026-01-05 08:00:00.000",
                "due": "soon",
            },
        ),
        ("u", _CHANGED_IMAGE | {"day": "garbage", "seen": "never"}),
        ("r", _CHANGED_IMAGE),
    ]
    assert sent_as_text_counts(notices) == [
        ("visits", "day", 2),
        ("visits", "at", 1),
        ("visits", "seen", 2),
        ("visits", "due", 1),
    ]
    assert notices[0].message == (
        "stream 'visits' field 'day': 2 event(s) carry a value of visit.day that is"
        " not written as a DATE, sent as the text it is. The field is a string, so a"
        " consumer gets the raw text in place of the instant"
    )


def test_unmarked_bundle_formats_every_text_the_type_reads(tmp_path: Path) -> None:
    """Without the mark a producer may spell a date its own way; a text that is
    no date is still sent, and alone counted."""
    texts = {**_TEXTS, "day": ("2026-1-5", "garbage")}
    bundle = _write_visits(tmp_path / "emit", texts=texts)

    events, notices = _played(bundle, _config(["day"]), _KOLKATA)

    assert [image["day"] for _, image in _images(events)][:2] == [
        "2026-01-05",
        "garbage",
    ]
    assert sent_as_text_counts(notices) == [("visits", "day", 1)]


def test_a_text_already_in_the_wire_form_is_not_counted(tmp_path: Path) -> None:
    """On a marked bundle a `history` text that is the value's own wire form
    reaches the consumer unchanged, which no notice needs to say."""
    texts = {
        **_TEXTS,
        "at": ("08:00:00", "08:00:00.500000"),
        "seen": ("2026-01-05T08:00:00", "1960-02-29T23:59:59.000001"),
    }
    bundle = mark_bundle(_write_visits(tmp_path / "emit", texts=texts))

    events, notices = _played(bundle, _config(["at", "seen"]), _KOLKATA)

    assert [(image["at"], image["seen"]) for _, image in _images(events)] == list(
        zip(texts["at"], texts["seen"], strict=True)
    )
    assert notices == []


@pytest.mark.parametrize("marked", [False, True])
def test_an_offset_with_seconds_keeps_the_instant(tmp_path: Path, marked: bool) -> None:
    """Monrovia's 1960 offset is -00:44:30, which DuckDB's text cuts to
    -00:44: the wire still names the stored instant."""
    texts = {**_TEXTS, "due": ("1960-01-01 00:00:00+00", _TEXTS["due"][1])}
    bundle = _write_visits(tmp_path / "emit", texts=texts)
    if marked:
        mark_bundle(bundle)
    monrovia = _anchor("Africa/Monrovia", datetime(2026, 1, 1, tzinfo=timezone.utc))

    events, notices = _played(bundle, _config(["due"]), monrovia)

    assert _images(events)[0][1]["due"] == "1959-12-31T23:15:30-00:44:30"
    assert notices == []


# ---------------------------------------------------------------------------
# Elected instants and `ts`
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("grain", [None, "second", "minute"])
@pytest.mark.parametrize(
    ("zone", "start"),
    [
        pytest.param("UTC", datetime(2026, 1, 1, tzinfo=timezone.utc), id="utc"),
        pytest.param(
            "Asia/Kolkata", datetime(2026, 1, 1, tzinfo=timezone.utc), id="half-hour"
        ),
        # v0 is created at 01:30 the first time, and changed at 01:30 the second.
        pytest.param(
            "America/New_York",
            datetime(2026, 11, 1, 4, tzinfo=timezone.utc),
            id="fall-back",
        ),
        pytest.param(
            "America/New_York",
            datetime(1960, 5, 1, tzinfo=timezone.utc),
            id="before-1970",
        ),
    ],
)
def test_an_elected_instant_prints_as_ts_does(
    tmp_path: Path, zone: str, start: datetime, grain: TemporalGrain | None
) -> None:
    """`created_sim_time` and a payload instant under `timestamptz` are, for one
    instant, the characters of `ts`, and under `timestamp` those less the
    offset."""
    bundle = _write_visits(tmp_path / "emit", born=_CHANGED)
    anchor = _anchor(zone, start, grain)
    for form in ("timestamptz", "timestamp"):
        config = _config(
            ["born", "day"],
            created_sim_time="opened_at",
            render={"born": {"instant": form}, "created_sim_time": form},
        )
        (created, changed), _ = _played(bundle, config, anchor)
        assert (created.after, changed.after) != (None, None)
        for event in (created, changed):
            assert event.after is not None
            expected = [str(created.ts), str(changed.ts)]
            if form == "timestamp":
                expected = [
                    datetime.fromisoformat(ts).replace(tzinfo=None).isoformat()
                    for ts in expected
                ]
            assert [event.after["opened_at"], event.after["born"]] == expected


def test_the_two_passes_of_a_repeated_hour_differ_by_their_offset(
    tmp_path: Path,
) -> None:
    """Written out: 01:30 in New York on 2026-11-01, before and after the clocks
    go back."""
    bundle = _write_visits(tmp_path / "emit", born=_CHANGED)
    anchor = _anchor("America/New_York", datetime(2026, 11, 1, 4, tzinfo=timezone.utc))
    config = _config(
        ["born"],
        created_sim_time="opened_at",
        render={"born": {"instant": "timestamptz"}, "created_sim_time": "timestamptz"},
    )

    (created, *_), _ = _played(bundle, config, anchor)

    assert _images([created]) == [
        (
            "c",
            {
                "opened_at": "2026-11-01T01:30:00.123456-04:00",
                "born": "2026-11-01T01:30:00.123456-05:00",
            },
        )
    ]


def test_an_instant_before_the_anchor_is_floored_as_ts_is(tmp_path: Path) -> None:
    """A payload instant 1.5 µs before the anchor falls in the microsecond `ts`
    gives it, not the one after."""
    bundle = _write_visits(tmp_path / "emit", born=-1_500)
    config = _config(["born"], render={"born": {"instant": "timestamptz"}})

    (created, *_), _ = _played(bundle, config, _KOLKATA)

    assert _images([created])[0][1]["born"] == "2026-01-01T05:29:59.999998+05:30"
    assert render_ts(-1_500, _KOLKATA) == "2026-01-01T05:29:59.999998+05:30"
