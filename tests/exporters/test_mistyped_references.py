"""Every mode's rendering of a mistyped reference, under every key style.

Each bundle is the mistyped world (`_support.mistyped_world`): desk d01's two
constant and two tracked references and its one visitor, all misspelling owner
`own02` as `OWN02`, beside the untouched d02. A cell site is read at the
tape's end; a translated site at `_AT`, before it, or on a membership row.

- An untracked reference and a member id carry the misspelling's key wherever
  they show: at the tape's end and before it alike.
- A tracked one keeps its clean trail (`own01`, then `own02`) before the
  tape's end and carries the misspelling's key at it: in a state table, a fk,
  a closing version of a type-2 table and one closing `r` of a stream.
- The key is the one the corrupt run recorded (`STYLES`). Where it recorded
  none, a typed column is NULL and counted by `reference-unrenderable`, and
  the event log and a stream show the misspelt id, which
  `stream-value-sent-as-text` counts in a stream's number field.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, cast

import pytest
from _support.base_export import export_base_table
from _support.dimensional_export import export_dimensional_tables
from _support.mistyped_world import (
    CHANGED_AT,
    COMMITMENT_KIND,
    CONSTANT_REFERENCES,
    D01_MISTYPED,
    DEACTIVATED_AT,
    JOINED_AT,
    LEFT_AT,
    ORPHAN_ID,
    ORPHAN_INDEX,
    REFERENCES,
    SLICE_AT,
    STYLES,
    TRACKED_REFERENCES,
    as_text,
    base_config,
    elected,
    emit_anchor,
    mistype,
    source_config,
    warehouse_config,
    write_mistyped_bundle,
    write_style_bundles,
)
from _support.notices import RecordingNoticeSink, sent_as_text_counts
from _support.source_export import (
    compile_source_horizon,
    compile_source_window,
    export_source_tables,
)

from fabulexa_forge.config.models import ExportConfig, StreamConfig
from fabulexa_forge.exporters.base.engine import export_base
from fabulexa_forge.exporters.dimensional.engine import export_dimensional
from fabulexa_forge.exporters.source.engine import export_source
from fabulexa_forge.exporters.streaming.engine import iter_stream_events
from fabulexa_forge.exporters.streaming.jsonl import render_jsonl_object
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.notices import (
    COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE,
    REFERENCE_UNRENDERABLE,
)
from fabulexa_forge.playback import (
    PlaybackSelection,
    RecordAtomSelection,
    open_playback,
)
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from _support.mistyped_world import KeyStyle
    from _support.source_export import SourceTables

    from fabulexa_forge.notices import Notice

_AT = DEACTIVATED_AT
"""An instant after every change, before the tape's end."""

_BEFORE_END = Window(index=0, start_ns=0, end_ns=_AT + 1, label="w0")
"""The window that reads the tape up to `_AT`."""

_PAST_END = Window(index=0, start_ns=0, end_ns=SLICE_AT + 1, label="w0")
"""The window whose end passes `slice_at`."""

_NO_KEY = "none_recorded"
"""The style under which the misspelling has no key to show."""

_SURFACE_TYPES = {"record_id": "VARCHAR", "record_index": "BIGINT"}
"""Each surface's column type; `presentation_id`'s is the style's own."""

_KEY_DUPLICATE = "elected-key-duplicate"
"""The notice code for an elected key that two rows share."""

_every_style = pytest.mark.parametrize("style_name", list(STYLES))


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The mistyped world per key style, by style name."""
    return write_style_bundles(tmp_path_factory.mktemp("mistyped"))


def _references(style: KeyStyle, *, at_end: bool) -> dict[str, object]:
    """d01's rendered references, at the tape's end or before it."""
    tracked = style.orphan if at_end else style.clean
    return {
        name: tracked if name in TRACKED_REFERENCES else style.orphan
        for name in REFERENCES
    }


def _unkeyed(style_name: str, columns: list[str]) -> list[tuple[str, str]]:
    """The (column, row count) of each `reference-unrenderable` notice: one
    per column that holds d01's misspelling where it has no key, else none."""
    return [(column, "1") for column in columns] if style_name == _NO_KEY else []


def _counted(notices: list[Notice]) -> list[tuple[str, str]]:
    """Each notice's `<table>.<column>` and row count, delivery order."""
    counted = []
    for notice in notices:
        head, rest = notice.message.split(": ", 1)
        _table, table, _column, column = head.replace("'", "").split(" ")
        counted.append((f"{table}.{column}", rest.split(" ", 1)[0]))
    return counted


# ---------------------------------------------------------------------------
# Source
# ---------------------------------------------------------------------------


def _read_source(
    reading: str, bundle: Path, config: dict[str, object], out: Path
) -> SourceTables:
    """The source tables at one of `_SOURCE_READINGS`."""
    if reading == "one_shot":
        return export_source_tables(bundle, config, out)
    if reading == "horizon":
        return compile_source_horizon(bundle, config, _AT)
    window = _PAST_END if reading == "window_past_end" else _BEFORE_END
    return compile_source_window(bundle, config, window)


_SOURCE_READINGS = {
    "one_shot": True,
    "window_past_end": True,
    "window": False,
    "horizon": False,
}
"""How source is read -> whether it reads the tape's end."""


@pytest.mark.parametrize("reading", list(_SOURCE_READINGS))
@_every_style
def test_source_tables_render_the_key(
    bundles: dict[str, Path], tmp_path: Path, style_name: str, reading: str
) -> None:
    """The state table's four references and the junction's member, each in
    the elected surface's type; d02 keeps own02's key in every one."""
    style = STYLES[style_name]
    at_end = _SOURCE_READINGS[reading]

    tables = _read_source(
        reading, bundles[style_name], source_config(style), tmp_path / "out.duckdb"
    )

    desks = {
        row["id"]: {name: row[name] for name in REFERENCES}
        for row in tables.rows["desks"]
    }
    visits = {
        row[f"{COMMITMENT_KIND}_id"]: row["visitor_id"] for row in tables.rows["visits"]
    }
    assert desks["d01"] == _references(style, at_end=at_end)
    assert desks["d02"] == dict.fromkeys(REFERENCES, style.clean)
    assert visits == {"d01": style.orphan, "d02": style.clean}

    column_type = _SURFACE_TYPES.get(style.surface, style.presentation)
    assert {tables.types["desks"][name] for name in REFERENCES} == {column_type}
    assert tables.types["visits"]["visitor_id"] == column_type

    shown = REFERENCES if at_end else ("maker", "subject")
    assert _counted(tables.unrenderable) == _unkeyed(
        style_name, [*(f"desks.{name}" for name in shown), "visits.visitor_id"]
    )


@_every_style
def test_event_log_renders_the_key(
    bundles: dict[str, Path], tmp_path: Path, style_name: str
) -> None:
    """d01's log: the constant references' entries at `create` and the
    visitor's on its join and its leave carry the key as text. The tracked
    references log the writes `history` holds, so no entry of theirs carries
    it, and the log has no event for the tape's end."""
    style = STYLES[style_name]
    first, clean = as_text(style.first), as_text(style.clean)
    orphan = style.orphan_text

    tables = export_source_tables(
        bundles[style_name], source_config(style), tmp_path / "out.duckdb"
    )

    logged = [
        (row["item_type"], row["event"], json.loads(str(row["changes"])))
        for row in tables.rows["log"]
        if row["item_id"] == "d01"
    ]
    assert logged == [
        (
            COMMITMENT_KIND,
            "create",
            {
                "maker": [None, orphan],
                "holder": [None, first],
                "subject": [None, orphan],
                "subject_kind": [None, "owner"],
                "head": [None, first],
                "head_kind": [None, "owner"],
            },
        ),
        (
            f"{COMMITMENT_KIND}.visitors",
            "create",
            {
                "join_index": [None, "0"],
                "visitor_kind": [None, "owner"],
                "visitor_id": [None, orphan],
            },
        ),
        (
            COMMITMENT_KIND,
            "update",
            {
                "holder": [first, clean],
                "head": [first, clean],
                "head_kind": ["owner", "owner"],
            },
        ),
        (
            f"{COMMITMENT_KIND}.visitors",
            "destroy",
            {
                "join_index": ["0", None],
                "visitor_kind": ["owner", None],
                "visitor_id": [orphan, None],
            },
        ),
    ]


# ---------------------------------------------------------------------------
# Dimensional
# ---------------------------------------------------------------------------

_WAREHOUSE_READINGS = (
    pytest.param(None, True, id="one_shot"),
    pytest.param(_PAST_END, True, id="window_past_end"),
    pytest.param(_BEFORE_END, False, id="window"),
)
"""The window dimensional is compiled for, and whether it reads the tape's
end."""


@pytest.mark.parametrize(("window", "at_end"), _WAREHOUSE_READINGS)
@_every_style
def test_foreign_keys_render_the_key(
    bundles: dict[str, Path], style_name: str, window: Window | None, at_end: bool
) -> None:
    """A fk over each reference, a membership fk, a membership fact's fk and
    its raw member id. The history fact reads the untouched trail. No
    `dim_owner` row holds the misspelling's key."""
    style = STYLES[style_name]

    tables = export_dimensional_tables(
        bundles[style_name], warehouse_config(style), window
    )

    fact_desk = {row["id"]: row for row in tables.rows["fact_desk"]}
    expected = {
        **{
            f"{name}_key": key
            for name, key in _references(style, at_end=at_end).items()
        },
        "visitor_key": style.orphan,
    }
    assert fact_desk["d01"] == {"id": "d01", **expected}
    assert fact_desk["d02"] == {"id": "d02", **dict.fromkeys(expected, style.clean)}
    assert tables.rows["fact_visit"] == [
        {
            "id": "d01",
            "position": 0,
            "visitor_id": ORPHAN_ID,
            "visitor_key": style.orphan,
        },
        {
            "id": "d02",
            "position": 0,
            "visitor_id": "own02",
            "visitor_key": style.clean,
        },
    ]
    assert [
        (row["at"], row["owner_key"])
        for row in tables.rows["fact_holder"]
        if row["id"] == "d01"
    ] == [(0, style.first), (CHANGED_AT, style.clean)]
    assert [row["key"] for row in tables.rows["dim_owner"]] == [
        style.first,
        style.clean,
    ]

    shown = REFERENCES if at_end else ("maker", "subject")
    assert _counted(tables.unrenderable) == _unkeyed(
        style_name,
        [
            *(f"fact_desk.{name}_key" for name in shown),
            "fact_desk.visitor_key",
            "fact_visit.visitor_key",
        ],
    )


@pytest.mark.parametrize(("window", "at_end"), _WAREHOUSE_READINGS)
def test_type_2_table_closes_with_the_misspelling(
    bundles: dict[str, Path], window: Window | None, at_end: bool
) -> None:
    """d01's versions follow its trail; one closing version, from `slice_at`,
    carries the misspelt id of both tracked references, and only where the
    tape's end is read. d02 gets none."""
    tables = export_dimensional_tables(
        bundles["record_index"], warehouse_config(STYLES["record_index"]), window
    )

    versions: dict[object, list[tuple[object, ...]]] = {"d01": [], "d02": []}
    for row in tables.rows["dim_desk"]:
        if row["id"] in versions:
            versions[row["id"]].append(
                (row["valid_from"], row["valid_to"], row["holder"], row["head"])
            )
    trail = [(0, CHANGED_AT, "own01", "own01"), (CHANGED_AT, None, "own02", "own02")]
    closed = [
        trail[0],
        (CHANGED_AT, SLICE_AT, "own02", "own02"),
        (SLICE_AT, None, ORPHAN_ID, ORPHAN_ID),
    ]
    assert versions == {"d01": closed if at_end else trail, "d02": trail}


# ---------------------------------------------------------------------------
# Base
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("slice_at", "window", "at_end"),
    [
        pytest.param(None, None, True, id="tape_end"),
        pytest.param(_AT, None, False, id="slice_at"),
        pytest.param(None, _PAST_END, True, id="window_past_end"),
        pytest.param(None, _BEFORE_END, False, id="window"),
    ],
)
@_every_style
def test_base_renders_the_value_and_the_index(
    bundles: dict[str, Path],
    style_name: str,
    slice_at: int | None,
    window: Window | None,
    at_end: bool,
) -> None:
    """`<p>_key` is the misspelling's recorded index under every style;
    `prop__<p>` its key in the elected surface, or absent under
    `record_index`, which `<p>_key` already shows."""
    style = STYLES[style_name]

    table = export_base_table(
        bundles[style_name], base_config(style, slice_at), COMMITMENT_KIND, window
    )

    rows = {row["id"]: row for row in table.rows}
    tracked_index = ORPHAN_INDEX if at_end else 1
    indexes = {
        name: tracked_index if name in TRACKED_REFERENCES else ORPHAN_INDEX
        for name in REFERENCES
    }
    assert {name: rows["d01"][f"{name}_key"] for name in REFERENCES} == indexes
    assert {rows["d02"][f"{name}_key"] for name in REFERENCES} == {1}

    if style.surface == "record_index":
        assert not {f"prop__{name}" for name in REFERENCES} & set(table.types)
    else:
        values = {name: rows["d01"][f"prop__{name}"] for name in REFERENCES}
        assert values == _references(style, at_end=at_end)
        assert {rows["d02"][f"prop__{name}"] for name in REFERENCES} == {style.clean}

    shown = REFERENCES if at_end else ("maker", "subject")
    assert _counted(table.unrenderable) == _unkeyed(
        style_name, [f"{COMMITMENT_KIND}.prop__{name}" for name in shown]
    )


# ---------------------------------------------------------------------------
# Streaming
# ---------------------------------------------------------------------------


def _desk_stream(style: KeyStyle) -> StreamConfig:
    """Every reference of the desks."""
    return StreamConfig.model_validate(
        {
            "content": "state-changes",
            "keys": elected(style),
            "streams": [
                {
                    "name": "desks",
                    "kind": COMMITMENT_KIND,
                    "properties": list(REFERENCES),
                }
            ],
        }
    )


def _visitor_stream(style: KeyStyle) -> StreamConfig:
    """The visits' joins and leaves."""
    return StreamConfig.model_validate(
        {
            "content": "membership-events",
            "keys": elected(style),
            "streams": [
                {
                    "name": "visits",
                    "membership": {"kind": COMMITMENT_KIND, "property": "visitors"},
                    "fields": ["visitor"],
                }
            ],
        }
    )


def _streamed(
    bundle: Path, config: StreamConfig, desk: str
) -> tuple[list[tuple[str, int, dict[str, object] | None]], list[Notice]]:
    """`desk`'s events as (op, instant, after-image), tape order, with every
    notice the stream delivered."""
    sink = RecordingNoticeSink()
    with open_emit(bundle) as emit:
        events = [
            (
                event.op,
                event.event_sim_time,
                cast(
                    "dict[str, object] | None",
                    render_jsonl_object(event, "entity")["after"],
                ),
            )
            for event in iter_stream_events(emit, config, None, sink)
            if event.record_id == desk
        ]
    return events, sink.notices


def _streamed_key(key: object) -> object:
    """A key as a stream carries it: an integer one as a number, any other as
    text; None for a NULL key."""
    return key if isinstance(key, int) else as_text(key)


def _streamed_orphan(style: KeyStyle) -> object:
    """The misspelt id's key as a stream carries it; the id itself, a string,
    where no key is recorded."""
    return style.orphan_text if style.orphan is None else _streamed_key(style.orphan)


def _texts_in_number_fields(
    style: KeyStyle,
    stream: str,
    fields: Sequence[str],
    images: Sequence[dict[str, object] | None],
) -> list[tuple[str, str, int]]:
    """(stream, field, events carrying a string) per field that has some, where
    the style's key is a number; empty where it is a string itself."""
    if not isinstance(style.first, int):
        return []
    counts = [
        (stream, field, sum(isinstance(image[field], str) for image in images if image))
        for field in fields
    ]
    return [count for count in counts if count[2]]


def _desk_image(constant: object, tracked: object) -> dict[str, object]:
    """d01's after-image: its constant references' value, its tracked ones'."""
    return {
        "record_id": "d01",
        "maker": constant,
        "holder": tracked,
        "subject": constant,
        "subject_kind": "owner",
        "head": tracked,
        "head_kind": "owner",
    }


@_every_style
def test_stream_carries_the_key_and_closes_once(
    bundles: dict[str, Path], style_name: str
) -> None:
    """Every after-image of d01 carries the constant references' key; the
    tracked ones follow their trail, then one closing `r` at `slice_at`
    carries both at once. d02 closes with none. No `reference-unrenderable`
    notice: a stream carries an id no key is known for as itself, counted over
    every event that carries it, the closing `r` included."""
    style = STYLES[style_name]
    first, clean = _streamed_key(style.first), _streamed_key(style.clean)
    orphan = _streamed_orphan(style)

    events, notices = _streamed(bundles[style_name], _desk_stream(style), "d01")
    untouched, _ = _streamed(bundles[style_name], _desk_stream(style), "d02")

    assert events == [
        ("c", 0, _desk_image(orphan, first)),
        ("u", CHANGED_AT, _desk_image(orphan, clean)),
        ("r", SLICE_AT, _desk_image(orphan, orphan)),
    ]
    assert [op for op, _at, _after in untouched] == ["c", "u"]
    assert REFERENCE_UNRENDERABLE not in {notice.code for notice in notices}
    images = [after for _op, _at, after in events]
    counts = sent_as_text_counts(notices)
    assert counts == _texts_in_number_fields(style, "desks", REFERENCES, images)
    assert bool(counts) == (style_name == "none_recorded")


@_every_style
def test_member_stream_carries_the_key_on_join_and_leave(
    bundles: dict[str, Path], style_name: str
) -> None:
    """The visitor's join and its leave carry the key."""
    style = STYLES[style_name]

    events, notices = _streamed(bundles[style_name], _visitor_stream(style), "d01")

    image = {
        "record_id": "d01",
        "join_index": 0,
        "visitor_kind": "owner",
        "visitor_id": _streamed_orphan(style),
    }
    assert events == [("join", JOINED_AT, image), ("leave", LEFT_AT, image)]
    assert REFERENCE_UNRENDERABLE not in {notice.code for notice in notices}
    counts = sent_as_text_counts(notices)
    assert counts == _texts_in_number_fields(
        style, "visits", ["visitor_id"], [image, image]
    )
    assert bool(counts) == (style_name == "none_recorded")


def test_stream_sends_nothing_after_a_delete(tmp_path: Path) -> None:
    """d03, deactivated before the tape's end, its every reference mistyped and
    no key recorded: the stream ends with its `d`, which carries no after-image,
    so the ids its constant references send as text count in its `c` and `u`
    alone."""
    style = STYLES["none_recorded"]
    bundle = write_mistyped_bundle(
        tmp_path / "deleted",
        style,
        [
            mistype(f"records__{COMMITMENT_KIND}", "d03", f"prop__{name}")
            for name in REFERENCES
        ],
    )

    events, notices = _streamed(bundle, _desk_stream(style), "d03")

    assert [(op, at) for op, at, _after in events] == [
        ("c", 0),
        ("u", CHANGED_AT),
        ("d", DEACTIVATED_AT),
    ]
    assert sent_as_text_counts(notices) == [
        ("desks", name, 2) for name in CONSTANT_REFERENCES
    ]


# ---------------------------------------------------------------------------
# Two runs
# ---------------------------------------------------------------------------


_ABSENT = ("shelf", "annex")
"""Two properties no desk has: tier 1 leaves each out of a corrupted bundle's
playback with a notice, the only code it delivers."""


def _played(bundle: Path) -> list[Notice]:
    """Every notice a tier-1 playback of the desks delivers: its open, all its
    events and a snapshot at the tape's end."""
    sink = RecordingNoticeSink()
    desks = RecordAtomSelection(
        kind=COMMITMENT_KIND,
        properties=(*REFERENCES, *_ABSENT),
        record_ids=None,
        identity=("record_id",),
    )
    with open_emit(bundle) as emit:
        playback = open_playback(
            emit, PlaybackSelection(records=(desks,), memberships=()), None, sink
        )
        assert list(playback.events(None, None))
        assert playback.snapshot(SLICE_AT).record_state(COMMITMENT_KIND).num_rows
    return sink.notices


def _mode_notices(mode: str, bundle: Path, style: KeyStyle, out: Path) -> list[Notice]:
    """Every notice one run of `mode` over `bundle` delivers."""
    if mode == "streaming":
        return _streamed(bundle, _desk_stream(style), "d01")[1]
    if mode == "tier_1":
        return _played(bundle)
    sink = RecordingNoticeSink()
    anchor = emit_anchor(bundle)
    with open_emit(bundle) as emit:
        if mode == "source":
            config = ExportConfig.model_validate(source_config(style))
            export_source(emit, config, out, "duckdb", anchor, sink, None)
        elif mode == "base":
            config = ExportConfig.model_validate(base_config(style, None))
            export_base(emit, config, out, "duckdb", anchor, sink, None)
        else:
            config = ExportConfig.model_validate(warehouse_config(style))
            export_dimensional(
                emit, config, out, "duckdb", anchor, sink, None, supplements=()
            )
    return sink.notices


@pytest.mark.parametrize(
    ("mode", "codes"),
    [
        ("source", {_KEY_DUPLICATE, REFERENCE_UNRENDERABLE}),
        ("dimensional", {_KEY_DUPLICATE, REFERENCE_UNRENDERABLE}),
        ("base", {_KEY_DUPLICATE, REFERENCE_UNRENDERABLE}),
        ("streaming", {_KEY_DUPLICATE}),
        ("tier_1", {COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE}),
    ],
)
def test_two_runs_deliver_the_same_notices(
    tmp_path: Path, mode: str, codes: set[str]
) -> None:
    """One corrupt config run twice, each bundle read once by `mode`: the
    notices are equal, text and order. own02's key is nulled and the
    misspelling has none, so every mode that renders keys has a notice to
    deliver; tier 1, which renders none, is asked for two absent properties."""
    style = STYLES[_NO_KEY]

    first, second = (
        _mode_notices(
            mode,
            write_mistyped_bundle(tmp_path / run, style, D01_MISTYPED),
            style,
            tmp_path / f"{run}.duckdb",
        )
        for run in ("first", "second")
    )

    assert codes <= {notice.code for notice in first}
    assert first == second
