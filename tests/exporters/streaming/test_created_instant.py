"""A kind stream's `created_sim_time` field: the record's creation instant on
the wire, against source's own column, at every cutoff and seek, and on
corrupted bundles.

The worlds are the spanning fixture (every kind) and the Evidence world (states,
a deactivation, closing `r`s). Both count sim time in single nanoseconds, which
every rendering shows as one instant, so `_stretched` rewrites a copy with each
tick `TICK_NS` long: a creation at tick 20 is 2 h 02 min after the anchor, with
microseconds.
"""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING

import pytest
from _support.copy_order import write_reversed_twin
from _support.corrupt_runs import hand_edited, spanning_dir
from _support.corrupted_marker import mark_bundle
from _support.evidence_world import build_split_bundles, every_horizon
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.sidecar_builder import identity_column, prop_column
from _support.source_export import compile_source_window
from _support.state_split_compare import materialize_topic

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.compare import compare_datasets
from fabulexa_forge.config.models import ExportConfig, StreamConfig
from fabulexa_forge.errors import (
    StreamOutputNameCollision,
    TemporalRenderRequiresAnchor,
)
from fabulexa_forge.exporters.source.engine import export_source
from fabulexa_forge.exporters.streaming import engine
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.playback.stream import open_stream_playback
from fabulexa_forge.playback.stream_render import resolve_stream_render
from fabulexa_forge.reader.emit import open_emit, pin_session_timezone

from ._helpers import write_positional_emit

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence
    from pathlib import Path
    from typing import Literal

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.exporters.streaming.types import StreamEvent
    from fabulexa_forge.reader.emit import Emit

TICK_NS = 367_123_456_000
"""One stretched tick: 6 min 7.123456 s."""

SLICE_TICK = 100
"""Both worlds' `slice_at`, in ticks."""

CREATED = "placed_at"
"""The author's name for the column, here and in the source configs."""

_SIM_TIME_COLUMNS = (
    "created_sim_time",
    "deactivated_at",
    "last_mutation_sim_time",
    "sim_time",
    "joined_sim_time",
    "left_sim_time",
)

DEBEZIUM: dict[str, object] = {
    "source": {
        "connector": "postgresql",
        "name": "src",
        "db": "d",
        "schema": "s",
        "version": "1.0",
    }
}
"""A debezium block with its defaults: schemas on, `source_table`."""


def _stretched(bundle: Path, out: Path) -> Path:
    """Copy `bundle` to `out`, every sim time and `slice_at` times `TICK_NS`.

    Returns:
        `out`.
    """
    sidecar = json.loads((bundle / "base.json").read_text(encoding="utf-8"))
    updates = [
        f'UPDATE "{table["name"]}" SET "{column["name"]}" ='
        f' "{column["name"]}" * {TICK_NS}'
        for table in sidecar["tables"]
        for column in table["columns"]
        if column["name"] in _SIM_TIME_COLUMNS
    ]
    hand_edited(bundle, out, updates)
    for branch in sidecar["branches"]:
        branch["slice_at"] *= TICK_NS
    (out / "base.json").write_text(json.dumps(sidecar), encoding="utf-8")
    return out


@pytest.fixture(scope="module")
def worlds(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The stretched worlds: `spanning`; `evidence`; `closing`, the Evidence
    bundle whose tape's-end cells disagree with `history`; and `copies`, the
    spanning world with order o01 three times (one copy differing in
    `created_sim_time` alone, one also in `record_index`), marked, with its
    physically reversed twin `copies_reversed`."""
    root = tmp_path_factory.mktemp("created_instant")
    evidence_root = root / "evidence_ticks"
    evidence_root.mkdir()
    evidence = build_split_bundles(evidence_root)
    spanning = _stretched(spanning_dir(root / "spanning_ticks"), root / "spanning")
    copies = mark_bundle(
        hand_edited(
            spanning,
            root / "copies",
            [
                'INSERT INTO "records__order" SELECT * REPLACE'
                f' ({created * TICK_NS} AS "created_sim_time", {index} AS'
                ' "record_index") FROM "records__order"'
                f' WHERE "record_id" = \'o01\' AND "created_sim_time" = {5 * TICK_NS}'
                for created, index in ((3, 0), (2, 7))
            ],
        )
    )
    return {
        "spanning": spanning,
        "evidence": _stretched(evidence["clean"], root / "evidence"),
        "closing": _stretched(evidence["corrupted"], root / "closing"),
        "copies": copies,
        "copies_reversed": write_reversed_twin(
            copies, root / "copies_reversed", ["records__order"]
        ),
    }


def _config(streams: Sequence[Mapping[str, object]], **blocks: object) -> StreamConfig:
    """A state-changes config of `streams` and top-level `blocks`."""
    return StreamConfig.model_validate(
        {"content": "state-changes", "streams": list(streams), **blocks}
    )


def _patients(**fields: object) -> dict[str, object]:
    """The Evidence world's `patient` stream projecting `bed`, with `fields`."""
    return {
        "name": "patients",
        "kind": "patient",
        "created_sim_time": CREATED,
        "properties": ["bed"],
        **fields,
    }


def _orders(**fields: object) -> dict[str, object]:
    """The `copies` world's `order` stream, both identity surfaces published."""
    return {
        "name": "orders",
        "kind": "order",
        "identity": ["record_id", "record_index"],
        "created_sim_time": CREATED,
        "properties": ["state__fulfilment"],
        **fields,
    }


def _without_field(stream: Mapping[str, object]) -> dict[str, object]:
    """`stream` with its `created_sim_time` field removed."""
    return {key: value for key, value in stream.items() if key != "created_sim_time"}


def _anchor(emit: Emit, config: StreamConfig | ExportConfig) -> EffectiveAnchor:
    """The effective anchor of `config` over `emit`."""
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), config.rebase, None, None)
    assert anchor is not None
    return anchor


def _events(
    bundle: Path, config: StreamConfig, start: int | None, end: int | None
) -> list[StreamEvent]:
    """The stream head's events over [start, end)."""
    with open_emit(bundle) as emit:
        head = open_stream_playback(
            emit, config, _anchor(emit, config), discard_notice_sink
        )
        return list(head.events(start, end))


def _snapshot(
    bundle: Path, config: StreamConfig, at_sim_time: int
) -> list[StreamEvent]:
    """The `r`s `seek(at_sim_time)` starts with, none of the events after."""
    with open_emit(bundle) as emit:
        head = open_stream_playback(
            emit, config, _anchor(emit, config), discard_notice_sink
        )
        return list(head.seek(at_sim_time, at_sim_time + 1))


def _rendered(
    bundle: Path,
    config: StreamConfig,
    fmt: Literal["jsonl", "debezium"],
    events: Iterable[StreamEvent],
) -> list[bytes]:
    """Each event's message bytes in `fmt`."""
    with open_emit(bundle) as emit:
        render = resolve_stream_render(
            emit, config, fmt, _anchor(emit, config), discard_notice_sink
        )
        return [render.render_bytes(event) for event in events]


def _after(event: StreamEvent) -> dict[str, object]:
    """The after-image of an event that has one."""
    assert event.after is not None
    return dict(event.after)


def _text(tick: int) -> str:
    """`tick` as both worlds' default rendering prints it."""
    instant = datetime(2024, 1, 1) + timedelta(microseconds=tick * TICK_NS // 1000)
    return instant.isoformat()


# ---------------------------------------------------------------------------
# 1, 2: constant over a record's life, and not the `c`'s own instant
# ---------------------------------------------------------------------------


def test_value_is_constant_on_every_image_and_absent_on_a_delete(
    worlds: dict[str, Path],
) -> None:
    """Each patient's `c`, `u`s and closing `r` carry its one creation text;
    a `d` has no after-image and Debezium's `before` is the key alone."""
    config = _config([_patients()], debezium=DEBEZIUM)
    events = _events(worlds["closing"], config, None, None)

    texts: dict[str, set[object]] = defaultdict(set)
    for event in events:
        if event.op != "d":
            texts[event.record_id].add(_after(event)[CREATED])
    assert texts == {
        **{record_id: {_text(0)} for record_id in ("e1", "e2", "e3", "e4")},
        "e5": {_text(10)},
    }
    assert {event.op for event in events} == {"c", "u", "r", "d"}

    deletes = [event for event in events if event.op == "d"]
    for line in _rendered(worlds["closing"], config, "jsonl", deletes):
        assert json.loads(line)["after"] is None
    for line in _rendered(worlds["closing"], config, "debezium", deletes):
        payload = json.loads(line)["payload"]
        assert (payload["before"], payload["after"]) == ({"record_id": "e1"}, None)


def test_reentering_a_state_selection_keeps_the_creation_instant(
    worlds: dict[str, Path],
) -> None:
    """e3 enters `waiting` twice; both `c`s carry its creation, which is the
    first one's `ts` and not the second's."""
    config = _config([_patients(state={"ed": ["waiting"]})])
    events = _events(worlds["evidence"], config, None, None)

    creates = [e for e in events if e.record_id == "e3" and e.op == "c"]
    assert [e.event_sim_time for e in creates] == [0, 40 * TICK_NS]
    assert [_after(e)[CREATED] for e in creates] == [_text(0), _text(0)]
    assert [str(e.ts) for e in creates] == [f"{_text(tick)}+00:00" for tick in (0, 40)]


# ---------------------------------------------------------------------------
# 3, 4: the value is source's cell
# ---------------------------------------------------------------------------


def _source_config(
    kinds: Sequence[str], rebase: Mapping[str, object] | None, **table: object
) -> ExportConfig:
    """A source config of one state table per kind, named as the kind, its
    creation instant renamed as the streams name it."""
    raw: dict[str, object] = {
        "title": "Test export",
        "mode": "source",
        "source": {
            "tables": [
                {
                    "name": kind,
                    "kind": kind,
                    "rename": {"created_sim_time": CREATED},
                    **table,
                }
                for kind in kinds
            ]
        },
    }
    if rebase is not None:
        raw["rebase"] = rebase
    return ExportConfig.model_validate(raw)


def _export_source(
    bundle: Path, config: ExportConfig, out: Path, fmt: Literal["csv", "duckdb"]
) -> Path:
    """Export `bundle` in source mode to `out`, the session zone pinned to the
    anchor's as the CLI pins it.

    Returns:
        `out`.
    """
    with open_emit(bundle) as emit:
        anchor = _anchor(emit, config)
        pin_session_timezone(emit, anchor)
        export_source(emit, config, out, fmt, anchor, discard_notice_sink, None)
    return out


@pytest.mark.parametrize(
    ("form", "rebase"),
    [
        pytest.param(None, None, id="default"),
        pytest.param("date", None, id="date"),
        pytest.param("time", None, id="time"),
        pytest.param("timestamptz", None, id="timestamptz"),
        *(
            pytest.param(
                form,
                {"base_date": base_date, "timezone": "America/New_York"},
                id=f"{season}-{form or 'default'}",
            )
            for season, base_date in (
                ("spring", "2024-03-10T00:00:00"),
                ("autumn", "2024-11-03T00:00:00"),
            )
            for form in (None, "timestamptz")
        ),
        pytest.param(None, {"grain": "second"}, id="grain-second"),
    ],
)
def test_every_kind_agrees_with_source_csv(
    form: str | None,
    rebase: dict[str, object] | None,
    worlds: dict[str, Path],
    tmp_path: Path,
) -> None:
    """For every kind and record, the feed carries the value of source's
    `created_sim_time` CSV cell, in ISO form, under one rendering and clock."""
    bundle = worlds["spanning"]
    with open_emit(bundle) as emit:
        kinds = emit.sidecar.record_kinds()
    render = {} if form is None else {"render": {"created_sim_time": form}}
    blocks = {} if rebase is None else {"rebase": rebase}
    config = _config(
        [
            {
                "name": kind,
                "kind": kind,
                "created_sim_time": CREATED,
                "properties": [],
                **render,
            }
            for kind in kinds
        ],
        **blocks,
    )
    out = _export_source(
        bundle, _source_config(kinds, rebase, **render), tmp_path / "source", "csv"
    )
    readers = {"date": date.fromisoformat, "time": time.fromisoformat}
    read = readers.get(form or "", datetime.fromisoformat)

    events = _events(bundle, config, None, None)
    populated = set()
    for kind in kinds:
        with (out / f"{kind}.csv").open(encoding="utf-8", newline="") as handle:
            expected = {
                row["id"]: read(row[CREATED]).isoformat()
                for row in csv.DictReader(handle)
            }
        streamed = materialize_topic(events, kind, SLICE_TICK * TICK_NS)
        assert {rid: row[CREATED] for rid, row in streamed.items()} == expected, kind
        populated.update({kind} if expected else ())
    assert {"customer", "order", "engine__queue", "engine__decision"} <= populated


@pytest.mark.parametrize("named", [True, False], ids=["with-field", "without-field"])
def test_a_sinks_table_compares_equal_to_source(
    named: bool, worlds: dict[str, Path], tmp_path: Path
) -> None:
    """A table built from each record's last after-image equals source's
    export; without the field it lacks exactly that column."""
    stream = _orders(rename={"record_id": "id"}, identity=["record_id"])
    config = _config([stream if named else _without_field(stream)])
    expected = _export_source(
        worlds["spanning"],
        _source_config(
            ["order"],
            None,
            columns=["created_sim_time", "prop__state__fulfilment"],
        ),
        tmp_path / "source.duckdb",
        "duckdb",
    )
    rows = materialize_topic(
        _events(worlds["spanning"], config, None, None), "orders", SLICE_TICK * TICK_NS
    )
    sink = tmp_path / "sink"
    sink.mkdir()
    with (sink / "order.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows["o01"]))
        writer.writeheader()
        writer.writerows(rows.values())

    result = compare_datasets(expected, sink)

    assert result.equal is named
    (table,) = result.tables
    assert [(d.kind, d.column) for d in table.schema] == (
        [] if named else [("column-missing", CREATED)]
    )


# ---------------------------------------------------------------------------
# 5, 6: bounded asks and the seek
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tick", [0, 5, 10, 45, 50, SLICE_TICK])
def test_bounded_events_agree_with_sources_window(
    tick: int, worlds: dict[str, Path]
) -> None:
    """`events(None, T + 1)` folded to a table holds source's live rows of the
    window ending there, creation instants included, and each bounded event is
    its whole-tape self."""
    at = tick * TICK_NS
    config = _config([_patients()])
    whole = _events(worlds["evidence"], config, None, None)
    bounded = _events(worlds["evidence"], config, None, at + 1)
    window = compile_source_window(
        worlds["evidence"],
        _source_config(["patient"], None).model_dump(mode="json", exclude_none=True),
        Window(index=0, start_ns=0, end_ns=at + 1, label="w"),
    )

    assert bounded == [event for event in whole if event.event_sim_time <= at]
    folded = materialize_topic(bounded, "patients", at)
    assert folded
    assert {rid: row[CREATED] for rid, row in folded.items()} == {
        row["id"]: row[CREATED].isoformat()
        for row in window.rows["patient"]
        if row["active"]
    }


def test_seek_carries_the_value_at_every_horizon(worlds: dict[str, Path]) -> None:
    """At every instant of the tape and past `slice_at`, a seek's `r` images
    are the unseeked topic's materialized images, the column among them."""
    config = _config([_patients(render={"created_sim_time": "timestamptz"})])
    events = _events(worlds["closing"], config, None, None)
    horizons = {
        *(tick * TICK_NS for tick in range(0, SLICE_TICK + 1, 10)),
        *every_horizon(events),
        (SLICE_TICK + 7) * TICK_NS,
    }
    for at in sorted(horizons):
        seeded = {
            e.record_id: _after(e) for e in _snapshot(worlds["closing"], config, at)
        }
        assert seeded == materialize_topic(events, "patients", at), at
        assert seeded, at
        assert all(CREATED in image for image in seeded.values())


@pytest.mark.parametrize("fmt", ["jsonl", "debezium"])
def test_seek_at_the_tapes_end_is_the_closing_r_byte_for_byte(
    fmt: Literal["jsonl", "debezium"], worlds: dict[str, Path]
) -> None:
    """At `slice_at` a seek's `r` and the stream's own closing `r` of one
    record are the same bytes, once the snapshot's shared `seq` is set aside."""
    config = _config([_patients()], debezium=DEBEZIUM)
    end = SLICE_TICK * TICK_NS
    closing = {
        e.record_id: e
        for e in _events(worlds["closing"], config, end, None)
        if e.op == "r"
    }
    seeded = [
        replace(event, seq=closing[event.record_id].seq)
        for event in _snapshot(worlds["closing"], config, end)
        if event.record_id in closing
    ]

    assert closing
    assert len(seeded) == len(closing)
    assert _rendered(worlds["closing"], config, fmt, seeded) == _rendered(
        worlds["closing"], config, fmt, [closing[e.record_id] for e in seeded]
    )


# ---------------------------------------------------------------------------
# 7: envelopes and schemas
# ---------------------------------------------------------------------------

_KEYS = ["record_id", "record_index", CREATED, "bed"]
"""The after-image's keys, in wire order."""


def test_jsonl_after_key_order(worlds: dict[str, Path]) -> None:
    """JSONL writes the column after the identity keys, before the properties."""
    config = _config([_patients(identity=["record_id", "record_index"])])
    events = [e for e in _events(worlds["closing"], config, None, None) if e.op != "d"]
    for line in _rendered(worlds["closing"], config, "jsonl", events):
        assert list(json.loads(line)["after"]) == _KEYS


@pytest.mark.parametrize("table_identity", ["source_table", "topic"])
def test_debezium_schema_lists_the_after_images_keys(
    table_identity: str, worlds: dict[str, Path]
) -> None:
    """With schemas on, every message's `after` schema and `value_schemas()`
    list exactly the after-image's keys, in order."""
    config = _config(
        [_patients(identity=["record_id", "record_index"])],
        debezium={**DEBEZIUM, "table_identity": table_identity},
    )
    events = [e for e in _events(worlds["closing"], config, None, None) if e.op != "d"]
    for line in _rendered(worlds["closing"], config, "debezium", events):
        message = json.loads(line)
        after = next(f for f in message["schema"]["fields"] if f["field"] == "after")
        assert list(message["payload"]["after"]) == _KEYS
        assert [f["field"] for f in after["fields"]] == _KEYS

    with open_emit(worlds["closing"]) as emit:
        schemas = resolve_stream_render(
            emit, config, "debezium", _anchor(emit, config), discard_notice_sink
        ).value_schemas()
    leaf = "patients" if table_identity == "topic" else "patient"
    assert list(schemas) == [("patients", leaf)]
    assert json.loads(line)["schema"] == schemas[("patients", leaf)]


# ---------------------------------------------------------------------------
# 8: a repeated record's copies, and a marked bundle
# ---------------------------------------------------------------------------


def _copy_values(
    events: Iterable[StreamEvent],
) -> list[tuple[int, str, object, object]]:
    """o01's events as (tick, op, record_index, creation text), stream order."""
    return [
        (e.event_sim_time // TICK_NS, e.op, image["record_index"], image[CREATED])
        for e in events
        if e.record_id == "o01"
        for image in (_after(e),)
    ]


@pytest.mark.parametrize("batch_rows", [1, engine._BATCH_ROWS])
@pytest.mark.parametrize("bundle", ["copies", "copies_reversed"])
def test_each_copy_streams_its_own_instant_in_one_order(
    bundle: str,
    batch_rows: int,
    worlds: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Three copies of o01, two differing in `created_sim_time` alone: each
    event carries its own row's instant, and tied copies come in one order
    whatever the batch size and the rows' physical order, live and on a seek."""
    monkeypatch.setattr(engine, "_BATCH_ROWS", batch_rows)
    config = _config([_orders()])

    live = _copy_values(_events(worlds[bundle], config, None, None))
    seeded = _copy_values(_snapshot(worlds[bundle], config, 45 * TICK_NS))

    copies = [(0, _text(3)), (0, _text(5)), (7, _text(2))]
    creates = [
        (2, "c", 7, _text(2)),
        (3, "c", 0, _text(3)),
        (5, "c", 0, _text(5)),
    ]
    assert [move for move in live if move[1] == "c"] == creates
    for tick in (30, 60):
        assert [move for move in live if move[0] == tick] == [
            (tick, "u", *copy) for copy in copies
        ]
    assert seeded == [(45, "r", *copy) for copy in copies]


def test_marked_bundle_keeps_the_render_entry_without_a_notice(
    worlds: dict[str, Path],
) -> None:
    """`render.created_sim_time` names no property, so a marked bundle neither
    drops it nor reports it."""
    config = _config(
        [_orders(identity=["record_id"], render={"created_sim_time": "date"})]
    )
    sink = RecordingNoticeSink()
    with open_emit(worlds["copies"]) as emit:
        head = open_stream_playback(emit, config, _anchor(emit, config), sink)
        events = list(head.events(None, None))

    assert sink.notices == []
    assert {_after(e)[CREATED] for e in events} == {"2024-01-01"}


# ---------------------------------------------------------------------------
# 9: opt-in
# ---------------------------------------------------------------------------


def _less_the_column(events: Iterable[StreamEvent]) -> list[StreamEvent]:
    """`events` with the creation instant removed from each after-image."""
    return [
        event
        if event.after is None
        else replace(
            event, after={k: v for k, v in event.after.items() if k != CREATED}
        )
        for event in events
    ]


@pytest.mark.parametrize(
    ("bundle", "stream"),
    [
        pytest.param("closing", _patients(), id="closing"),
        pytest.param("closing", _patients(state={"ed": ["waiting"]}), id="state"),
        pytest.param("copies", _orders(), id="copies"),
        pytest.param("copies", _orders(identity=["record_id"]), id="copies-id-only"),
    ],
)
def test_the_field_changes_nothing_but_its_own_entry(
    bundle: str, stream: dict[str, object], worlds: dict[str, Path]
) -> None:
    """Less its own entry, the stream with the field is the stream without it:
    events, order, `seq`, `ts`, keys and every other entry, live and on a seek."""
    named, plain = _config([stream]), _config([_without_field(stream)])
    path = worlds[bundle]

    whole = _events(path, named, None, None)
    assert whole != _events(path, plain, None, None)
    assert _less_the_column(whole) == _events(path, plain, None, None)
    for tick in (45, SLICE_TICK):
        assert _less_the_column(_snapshot(path, named, tick * TICK_NS)) == _snapshot(
            path, plain, tick * TICK_NS
        )


def test_a_property_of_that_name_is_unchanged_without_the_field(
    tmp_path: Path,
) -> None:
    """Without the field, `created_sim_time` in `properties`, `rename` and
    `render` addresses the author's `prop__created_sim_time`, live and on a
    seek: its own value, not the record's creation at 0."""
    columns = [
        identity_column("fork_path", "VARCHAR"),
        identity_column("record_id", "VARCHAR"),
        {"name": "created_sim_time", "type": "BIGINT"},
        {"name": "active", "type": "BOOLEAN"},
        {"name": "deactivated_at", "type": "BIGINT"},
        {"name": "last_mutation_sim_time", "type": "BIGINT"},
        identity_column("record_index", "BIGINT"),
        prop_column(
            "prop__created_sim_time",
            "BIGINT",
            history_tracked=False,
            temporal_class="constant",
            unit="ns since scenario start",
        ),
    ]
    row = ("trunk", "w1", 0, True, None, 0, 0, 20 * TICK_NS)
    bundle = write_positional_emit(tmp_path, records={"widget": (columns, [row])})
    stream = {
        "name": "widgets",
        "kind": "widget",
        "properties": ["created_sim_time"],
        "rename": {"created_sim_time": "imported_at"},
        "render": {"created_sim_time": {"instant": "timestamp"}},
    }
    config = _config(
        [stream], rebase={"base_date": "2024-01-01T00:00:00", "timezone": "UTC"}
    )

    for events in (_events(bundle, config, None, None), _snapshot(bundle, config, 0)):
        assert [_after(event) for event in events] == [
            {"record_id": "w1", "imported_at": _text(20)}
        ]


# ---------------------------------------------------------------------------
# 10: the eager pass's refusals
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "render", [{}, {"render": {"created_sim_time": "date"}}], ids=["bare", "render"]
)
def test_no_anchor_is_refused(
    render: dict[str, object], worlds: dict[str, Path]
) -> None:
    """With no anchor the field is refused, naming the stream and the field,
    whether or not a rendering is elected."""
    with open_emit(worlds["evidence"]) as emit:
        with pytest.raises(
            TemporalRenderRequiresAnchor, match="created_sim_time on stream 'patients'"
        ):
            open_stream_playback(
                emit, _config([_patients(**render)]), None, discard_notice_sink
            )


@pytest.mark.parametrize("name", ["bed", "record_id"])
def test_name_collision_is_refused(name: str, worlds: dict[str, Path]) -> None:
    """The author's name colliding with a property or an identity key is
    refused, led by the stream's name."""
    config = _config([_patients(created_sim_time=name)])
    with open_emit(worlds["evidence"]) as emit:
        with pytest.raises(
            StreamOutputNameCollision,
            match=f"^stream 'patients': output name '{name}' collides",
        ):
            open_stream_playback(
                emit, config, _anchor(emit, config), discard_notice_sink
            )
