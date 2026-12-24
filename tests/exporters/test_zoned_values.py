"""A `TIMESTAMP WITH TIME ZONE` value prints in the anchor's zone everywhere.

One emit in America/New_York holds two visits, one with summer instants and one
with winter instants. `seen` is constant; `due` is tracked and changes once, a
day in. The producer's `history` texts are in UTC.

- Base, source and type-2 tables, the history facts, the event log, a stream and
  tier-1 playback give each instant New York's offset for its date. A history
  fact's `value` is typed: it prints as the property's records cell does.
- A stream's zone does not depend on an `instant` election on another column.
- Replaying tier-1 events gives the snapshot's text; with no anchor both are UTC.
- A `where` element without an offset is read in the anchor's zone.
- A `history` text the type cannot read is shown as it is in every text place
  and is NULL in every typed place, a history fact's `value` among them.
"""

from __future__ import annotations

import csv
import json
from typing import TYPE_CHECKING

import pytest
from _support.emit_rows import history_row, structural_row
from _support.notices import discard_notice_sink
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column, write_emit
from _support.typed_places import execute, run_stream

from fabulexa_forge import cli
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.playback import (
    PlaybackSelection,
    RecordAtomSelection,
    open_playback,
)
from fabulexa_forge.reader import open_emit

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.reader.emit import Emit

    Config = dict[str, object]
    Cells = dict[str, list[str | None]]
    """Each visit's printed values, tape order."""

_DAY = 86_400 * 10**9
_CHANGE = _DAY
_SLICE_AT = 2 * _DAY

_STORED = {
    "a0": ("2024-07-05 12:00:00+00", "2024-07-06 12:00:00+00"),
    "a1": ("2024-01-05 12:00:00+00", "2024-01-06 12:00:00+00"),
}
"""Each visit's `seen`, which is its first `due` too, and its changed `due`."""

_SEEN_TEXT = {"a0": "2024-07-05 08:00:00-04", "a1": "2024-01-05 07:00:00-05"}
_DUE_TEXT = {"a0": "2024-07-06 08:00:00-04", "a1": "2024-01-06 07:00:00-05"}
"""`_STORED` as the event log and tier-1 playback print it in New York."""

_SEEN_WIRE = {"a0": "2024-07-05T08:00:00-04:00", "a1": "2024-01-05T07:00:00-05:00"}
_DUE_WIRE = {"a0": "2024-07-06T08:00:00-04:00", "a1": "2024-01-06T07:00:00-05:00"}
"""`_STORED` as a stream prints it in New York."""

_SEEN_CELL = {
    "a0": "2024-07-05 08:00:00.000000-04:00",
    "a1": "2024-01-05 07:00:00.000000-05:00",
}
_DUE_CELL = {
    "a0": "2024-07-06 08:00:00.000000-04:00",
    "a1": "2024-01-06 07:00:00.000000-05:00",
}
"""`_STORED` as a CSV prints a typed column in New York."""

_DUE_CELLS: Cells = {visit: [_SEEN_CELL[visit], _DUE_CELL[visit]] for visit in _STORED}
"""`due` from creation, then from the change, as a CSV prints a typed column."""


@pytest.fixture
def emit_dir(tmp_path: Path) -> Path:
    """The two visits, in an emit whose calendar is New York's."""
    zoned = "TIMESTAMP WITH TIME ZONE"
    rows: list[dict[str, object]] = []
    history: list[dict[str, object]] = []
    for index, (visit, (first, changed)) in enumerate(_STORED.items()):
        row = structural_row(visit, index, 0, _CHANGE, "listed", None)
        rows.append(
            {**row, "prop__seen": first, "prop__due": changed, "prop__lag": 10**9}
        )
        history.append(history_row("visit", visit, "due", 0, first))
        history.append(history_row("visit", visit, "due", _CHANGE, changed))
    dest = tmp_path / "emit"
    dest.mkdir()
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="visit",
                role="fact",
                origins=(OriginDecl("listed", "listed"),),
                properties=(
                    prop_column(
                        "prop__seen",
                        zoned,
                        history_tracked=False,
                        temporal_class="constant",
                    ),
                    prop_column(
                        "prop__due",
                        zoned,
                        history_tracked=True,
                        temporal_class="tracked",
                    ),
                    prop_column(
                        "prop__lag",
                        "BIGINT",
                        history_tracked=False,
                        temporal_class="constant",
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
        rows={"records__visit": rows, "history": history},
        extra={
            "runtime": {
                "timezone": "America/New_York",
                "start_datetime": "2024-01-01T00:00:00-05:00",
            }
        },
    )
    return dest


def _export(
    emit_dir: Path, config: Config, out: Path
) -> dict[str, list[dict[str, str]]]:
    """Every table of a CSV export, by name, as rows of printed cells."""
    config_path = out.with_suffix(".yaml")
    config_path.write_text(json.dumps(config), encoding="utf-8")
    out.mkdir()
    assert (
        cli.main(["export", str(emit_dir), str(config_path), str(out), "--fmt", "csv"])
        == 0
    )
    tables = {}
    for path in out.glob("*.csv"):
        with path.open(encoding="utf-8", newline="") as handle:
            tables[path.stem] = list(csv.DictReader(handle))
    return tables


def _stream(**options: object) -> Config:
    """One state-change stream declaration over every visit property."""
    return {"name": "visits", "kind": "visit", "properties": ["seen", "due", "lag"]} | (
        options
    )


def _images(
    emit_dir: Path, streams: list[Config], out: Path
) -> dict[str, list[tuple[str, dict[str, str | int | None]]]]:
    """Each stream's (op, after-image) pairs, by stream name, in `seq` order."""
    config: Config = {"content": "state-changes", "streams": streams}
    assert run_stream(emit_dir, config, out) == 0
    images = {}
    for path in out.rglob("*.jsonl"):
        events = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
        images[path.stem] = [(event["op"], event["after"]) for event in events]
    return images


def _source(*, where: dict[str, str] | None) -> Config:
    """A source table `visits`, selected by `where`, and the event log `log`."""
    table: Config = {"name": "visits", "kind": "visit"}
    if where is not None:
        table["where"] = where
    events = {"name": "log", "sources": [{"kind": "visit"}]}
    return {
        "title": "Test export",
        "mode": "source",
        "source": {"tables": [table], "events": events},
    }


def _dimensional(table: Config) -> Config:
    """A dimensional export of one table."""
    return {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {"tables": [table]},
    }


def _history_fact(grain: str, where: dict[str, str] | None) -> Config:
    """A fact over `due`'s changes."""
    source: Config = {"kind": "visit", "grain": grain, "property": "due"}
    if where is not None:
        source["where"] = where
    return _dimensional(
        {
            "name": "fact_due",
            "role": "fact",
            "key": ["id", "at"],
            "source": source,
            "columns": [
                {"name": "id", "from": "record_id"},
                {"name": "at", "from": "sim_time"},
                {"name": "due", "from": "value"},
            ],
        }
    )


def _by_visit(rows: list[dict[str, str]], column: str) -> Cells:
    """A table's `column` per visit, in row order."""
    cells: Cells = {}
    for row in rows:
        cells.setdefault(row["id"], []).append(row[column])
    return cells


def _log_changes(rows: list[dict[str, str]]) -> dict[str, list[dict[str, object]]]:
    """Each visit's `changes` in the event log, in `id` order."""
    changes: dict[str, list[dict[str, object]]] = {}
    for row in rows:
        changes.setdefault(row["item_id"], []).append(json.loads(row["changes"]))
    return changes


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("config", "table", "prefix"),
    [
        pytest.param(
            {"title": "Test export", "mode": "base"}, "visit", "prop__", id="base"
        ),
        pytest.param(_source(where=None), "visits", "", id="source"),
    ],
)
def test_a_table_prints_the_zone(
    emit_dir: Path, tmp_path: Path, config: Config, table: str, prefix: str
) -> None:
    """A base and a source table print both properties in New York's time."""
    rows = _export(emit_dir, config, tmp_path / "out")[table]

    assert _by_visit(rows, f"{prefix}seen") == {v: [_SEEN_CELL[v]] for v in _STORED}
    assert _by_visit(rows, f"{prefix}due") == {v: [_DUE_CELL[v]] for v in _STORED}


def test_a_type2_version_prints_the_zone(emit_dir: Path, tmp_path: Path) -> None:
    """Every version of a type-2 dimension prints both properties in it."""
    config = _dimensional(
        {
            "name": "dim_visit",
            "role": "dim",
            "scd": "type2",
            "key": ["id", "at"],
            "source": {"kind": "visit", "grain": "records"},
            "columns": [
                {"name": "id", "from": "record_id"},
                {"name": "at", "derived": {"scd_window": "valid_from"}},
                {"name": "seen", "from": "prop__seen"},
                {"name": "due", "from": "prop__due"},
            ],
        }
    )

    rows = _export(emit_dir, config, tmp_path / "out")["dim_visit"]

    assert _by_visit(rows, "seen") == {v: [_SEEN_CELL[v]] * 2 for v in _STORED}
    assert _by_visit(rows, "due") == {v: [_SEEN_CELL[v], _DUE_CELL[v]] for v in _STORED}


@pytest.mark.parametrize("grain", ["history_point", "history_interval"])
def test_a_history_fact_prints_the_zone(
    emit_dir: Path, tmp_path: Path, grain: str
) -> None:
    """A history fact's `value` is the instant the records cell holds, printed
    as the records cell is: in New York, not as the producer wrote it."""
    rows = _export(emit_dir, _history_fact(grain, None), tmp_path / "out")["fact_due"]

    assert _by_visit(rows, "due") == _DUE_CELLS


@pytest.mark.parametrize("grain", ["history_point", "history_interval"])
def test_a_history_fact_selects_by_the_typed_value(
    emit_dir: Path, tmp_path: Path, grain: str
) -> None:
    """`where: {value}` compares instants, whatever offset the element has."""
    config = _history_fact(grain, {"value": "2024-07-06 21:00:00+09"})

    rows = _export(emit_dir, config, tmp_path / "out")["fact_due"]

    assert _by_visit(rows, "due") == {"a0": [_DUE_CELL["a0"]]}


# ---------------------------------------------------------------------------
# The event log and streams
# ---------------------------------------------------------------------------


def test_the_event_log_prints_one_zone(emit_dir: Path, tmp_path: Path) -> None:
    """A create's and an update's `changes` print both properties in it."""
    rows = _export(emit_dir, _source(where=None), tmp_path / "out")["log"]

    assert _log_changes(rows) == {
        visit: [
            {
                "seen": [None, _SEEN_TEXT[visit]],
                "due": [None, _SEEN_TEXT[visit]],
                "lag": [None, "1000000000"],
            },
            {"due": [_SEEN_TEXT[visit], _DUE_TEXT[visit]]},
        ]
        for visit in _STORED
    }


def test_a_stream_prints_one_zone_from_creation_to_the_closing_event(
    emit_dir: Path, tmp_path: Path
) -> None:
    """A `c`, a `u` and the closing `r`, whose value is the records cell."""
    execute(
        emit_dir,
        "UPDATE records__visit SET prop__due = '2024-07-07 12:00:00+00'"
        " WHERE record_id = 'a0'",
    )

    images = _images(emit_dir, [_stream()], tmp_path / "out")["visits"]

    seen = [
        (op, image["record_id"], image["seen"], image["due"]) for op, image in images
    ]
    first, changed = _SEEN_WIRE, _DUE_WIRE
    assert seen == [
        ("c", "a0", first["a0"], first["a0"]),
        ("c", "a1", first["a1"], first["a1"]),
        ("u", "a0", first["a0"], changed["a0"]),
        ("u", "a1", first["a1"], changed["a1"]),
        ("r", "a0", first["a0"], "2024-07-07T08:00:00-04:00"),
    ]


def test_an_election_on_another_column_does_not_change_the_zone(
    emit_dir: Path, tmp_path: Path
) -> None:
    """Two runs, with and without an `instant` election on `lag`, print the same
    `seen` and `due`."""
    plain = _images(emit_dir, [_stream()], tmp_path / "plain")["visits"]
    electing = _stream(render={"lag": {"instant": "timestamp"}})
    elected = _images(emit_dir, [electing], tmp_path / "elected")["visits"]

    assert {image["lag"] for _, image in plain} == {1000000000}
    assert {image["lag"] for _, image in elected} == {"2024-01-01T00:00:01"}
    for images in (plain, elected):
        assert [(image["seen"], image["due"]) for _, image in images] == [
            (_SEEN_WIRE["a0"], _SEEN_WIRE["a0"]),
            (_SEEN_WIRE["a1"], _SEEN_WIRE["a1"]),
            (_SEEN_WIRE["a0"], _DUE_WIRE["a0"]),
            (_SEEN_WIRE["a1"], _DUE_WIRE["a1"]),
        ]


@pytest.mark.parametrize(
    ("element", "selected"),
    [
        pytest.param("2024-07-05 08:00:00", {"a0"}, id="new-york-wall-clock"),
        pytest.param("2024-07-05 12:00:00", set(), id="utc-wall-clock"),
        pytest.param("2024-07-05 12:00:00+00", {"a0"}, id="with-an-offset"),
    ],
)
def test_a_stream_selects_what_a_source_export_selects(
    emit_dir: Path, tmp_path: Path, element: str, selected: set[str]
) -> None:
    """A `where` element without an offset is the anchor's wall clock in both."""
    where = {"prop__seen": element}

    images = _images(emit_dir, [_stream(where=where)], tmp_path / "stream")
    rows = _export(emit_dir, _source(where=where), tmp_path / "source")["visits"]

    streamed = {image["record_id"] for events in images.values() for _, image in events}
    assert streamed == selected
    assert {row["id"] for row in rows} == selected


# ---------------------------------------------------------------------------
# Tier-1 playback
# ---------------------------------------------------------------------------

_SELECTION = PlaybackSelection(
    records=(RecordAtomSelection(kind="visit", properties=None, record_ids=None),),
    memberships=(),
)


def _anchor(emit: Emit) -> EffectiveAnchor:
    """The emit's own calendar."""
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    assert anchor is not None
    return anchor


def _printed(image: Mapping[str, object]) -> dict[str, object]:
    """The two zoned properties of an after-image or a snapshot row."""
    return {name: image[name] for name in ("prop__seen", "prop__due")}


@pytest.mark.parametrize("anchored", [True, False], ids=["anchor", "none"])
def test_tier1_prints_the_anchor_zone_or_utc(emit_dir: Path, anchored: bool) -> None:
    """Events and the snapshot print in the anchor's zone; with no anchor, in
    the UTC a freshly opened emit has."""
    with open_emit(emit_dir) as emit:
        anchor = _anchor(emit) if anchored else None
        playback = open_playback(emit, _SELECTION, anchor, discard_notice_sink)
        images = [event.after or {} for event in playback.events(None, None)]
        snapshot = playback.snapshot(_SLICE_AT).record_state("visit").to_pylist()

    if anchored:
        first, changed = _SEEN_TEXT, _DUE_TEXT
    else:
        first = {visit: texts[0] for visit, texts in _STORED.items()}
        changed = {visit: texts[1] for visit, texts in _STORED.items()}
    assert [
        (image["record_id"], image["prop__seen"], image["prop__due"])
        for image in images
    ] == [
        ("a0", first["a0"], first["a0"]),
        ("a1", first["a1"], first["a1"]),
        ("a0", first["a0"], changed["a0"]),
        ("a1", first["a1"], changed["a1"]),
    ]
    assert {
        row["record_id"]: (row["prop__seen"], row["prop__due"]) for row in snapshot
    } == {visit: (first[visit], changed[visit]) for visit in _STORED}


@pytest.mark.parametrize(
    "at", [_CHANGE // 2, _CHANGE, _SLICE_AT], ids=["middle", "change", "end"]
)
@pytest.mark.parametrize("anchored", [True, False], ids=["anchor", "none"])
def test_tier1_replay_equals_the_snapshot(
    emit_dir: Path, anchored: bool, at: int
) -> None:
    """The last after-image up to a position has the snapshot's text there."""
    with open_emit(emit_dir) as emit:
        anchor = _anchor(emit) if anchored else None
        playback = open_playback(emit, _SELECTION, anchor, discard_notice_sink)
        replayed = {
            event.record_id: _printed(event.after)
            for event in playback.events(None, at + 1)
            if event.after is not None
        }
        snapshot = playback.snapshot(at).record_state("visit").to_pylist()

    assert set(replayed) == set(_STORED)
    assert replayed == {row["record_id"]: _printed(row) for row in snapshot}


# ---------------------------------------------------------------------------
# Unreadable texts
# ---------------------------------------------------------------------------


def test_an_unreadable_text_is_itself_in_text_and_null_when_typed(
    emit_dir: Path, tmp_path: Path
) -> None:
    """The stream, the log and tier 1 show the text; a history fact and base at
    a horizon show NULL. The closing event shows the records cell."""
    execute(
        emit_dir,
        "UPDATE history SET value = 'soon'"
        f" WHERE record_id = 'a0' AND sim_time = {_CHANGE}",
    )

    images = _images(emit_dir, [_stream()], tmp_path / "stream")["visits"]
    log = _export(emit_dir, _source(where=None), tmp_path / "source")["log"]
    fact = _export(emit_dir, _history_fact("history_point", None), tmp_path / "fact")
    horizon = {
        "title": "Test export",
        "mode": "base",
        "base": {"slice_at": _CHANGE + 1},
    }
    base = _export(emit_dir, horizon, tmp_path / "base")["visit"]
    with open_emit(emit_dir) as emit:
        playback = open_playback(emit, _SELECTION, _anchor(emit), discard_notice_sink)
        played = [event.after or {} for event in playback.events(None, None)]
        snapshot = playback.snapshot(_CHANGE).record_state("visit").to_pylist()

    streamed = [i["due"] for _, i in images if i["record_id"] == "a0"]
    assert streamed == [_SEEN_WIRE["a0"], "soon", _DUE_WIRE["a0"]]
    shown = [_SEEN_TEXT["a0"], "soon", _DUE_TEXT["a0"]]
    assert [i["prop__due"] for i in played if i["record_id"] == "a0"] == shown
    assert _log_changes(log)["a0"][1] == {"due": [_SEEN_TEXT["a0"], "soon"]}
    assert _by_visit(fact["fact_due"], "due")["a0"] == [_SEEN_CELL["a0"], ""]
    assert {row["record_id"]: row["prop__due"] for row in snapshot} == {
        "a0": "soon",
        "a1": _DUE_TEXT["a1"],
    }
    assert _by_visit(base, "prop__due") == {"a0": [""], "a1": [_DUE_CELL["a1"]]}
