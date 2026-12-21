"""A membership stream publishes the engine's join order.

Over the membership scaffold's `engine__queue.waiters` with q1's same-instant
pair (`derivations.test_membership_join_order.SAME_INSTANT_WAITERS`:
`join_index` 0 holds element values that sort after `join_index` 1's): the
JSONL after-image carries `join_index` as digit text between the owner
identity and the fields, the pair comes in join order, `rename` renames it, an
element field named `join_index` collides until renamed, the Debezium value
schema equals the after keys, and the stream-playback render equals the
driver's bytes. Playback tier 1 (`events`, `snapshot`, `seek`) answers the
same pair in join order; it lives here, beside the stream, because the pair
and its expectations are the stream's.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Literal

import pytest
from _support.notices import discard_notice_sink
from derivations._fixtures import build_membership_emit
from derivations.test_membership_join_order import (
    JOINED,
    LEFT,
    SAME_INSTANT_WAITERS,
)

from fabulexa_forge.config.models import (
    DebeziumConfig,
    DebeziumSourceIdentity,
    MembershipRef,
    MembershipStream,
    StreamConfig,
)
from fabulexa_forge.errors import StreamOutputNameCollision
from fabulexa_forge.exporters.streaming.driver import stream_export
from fabulexa_forge.playback import (
    MembershipAtomSelection,
    PlaybackSelection,
    open_emit,
    open_playback,
)
from fabulexa_forge.playback.stream import open_stream_playback
from fabulexa_forge.playback.stream_render import resolve_stream_render

from ._helpers import (
    QUEUE_KIND,
    WAITERS,
    collect_events,
    make_anchor,
    write_positional_emit,
)

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.anchor import EffectiveAnchor

STREAM = "waiters_feed"

_FIELDS = ["subject", "priority"]

_AFTER_KEYS = ["record_id", "join_index", "subject_kind", "subject_id", "priority"]
"""The after-image: owner identity, join_index, then the fields' entries."""

_JOIN_ORDER = [("join", "0", "p2"), ("join", "1", "p1"), ("leave", "0", "p2")]
"""(op, join_index, subject_id) of q1's events, in stream order."""

_DEBEZIUM = DebeziumConfig(
    source=DebeziumSourceIdentity(
        connector="postgresql",
        name="fabulexa",
        db="fabulexa",
        **{"schema": "public"},
        version="2.5.0.Final",
    ),
    schemas_enable=True,
)

_LEAD_COLUMNS = (
    {"name": "fork_path", "type": "VARCHAR"},
    {"name": "record_id", "type": "VARCHAR"},
    {"name": "joined_sim_time", "type": "BIGINT"},
    {"name": "left_sim_time", "type": "BIGINT"},
)


_QUEUE_COLUMNS = (
    {"name": "fork_path", "type": "VARCHAR"},
    {"name": "record_id", "type": "VARCHAR"},
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    {"name": "record_index", "type": "BIGINT"},
)


def _config(fields: list[str], rename: dict[str, str] | None = None) -> StreamConfig:
    """One waiters membership stream with the Debezium block."""
    return StreamConfig(
        content="membership-events",
        streams=[
            MembershipStream(
                name=STREAM,
                membership=MembershipRef(kind=QUEUE_KIND, property=WAITERS),
                fields=fields,
                rename=rename,
            )
        ],
        debezium=_DEBEZIUM,
    )


@pytest.fixture
def pair_dir(tmp_path: Path) -> Path:
    """The scaffold with q1's waiters the same-instant pair."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    return build_membership_emit(emit_dir, waiters=SAME_INSTANT_WAITERS)


def build_element_join_index_emit(tmp_path: Path) -> Path:
    """One waiter of queue q1 whose element schema declares a scalar field `join_index`,
    valued "front"; written under `tmp_path / "emit"`."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    return write_positional_emit(
        emit_dir,
        records={
            QUEUE_KIND: (
                _QUEUE_COLUMNS,
                [("trunk", "q1", JOINED, True, None, JOINED, 0)],
            )
        },
        memberships={
            (QUEUE_KIND, WAITERS): (
                (*_LEAD_COLUMNS, {"name": "elem__join_index", "type": "VARCHAR"}),
                [("trunk", "q1", JOINED, None, "front")],
            )
        },
    )


def _export_lines(
    emit_dir: Path,
    out_dir: Path,
    config: StreamConfig,
    fmt: Literal["jsonl", "debezium"],
    anchor: EffectiveAnchor | None,
) -> list[bytes]:
    """The driver's file-sink lines for the stream, trailing newline dropped."""
    out_dir.mkdir()
    with open_emit(emit_dir) as emit:
        stream_export(emit, config, fmt, "file", out_dir, anchor, discard_notice_sink)
    return (out_dir / f"{STREAM}.jsonl").read_bytes().splitlines()


# ---------------------------------------------------------------------------
# JSONL
# ---------------------------------------------------------------------------


def test_jsonl_after_carries_join_index_digit_text_in_join_order(
    pair_dir: Path, tmp_path: Path
) -> None:
    """Every after-image has join_index as digit text after record_id and
    before the fields; the same-instant joins come 0 (p2) then 1 (p1)."""
    lines = _export_lines(pair_dir, tmp_path / "out", _config(_FIELDS), "jsonl", None)
    afters = [json.loads(line)["after"] for line in lines]
    assert [list(after) for after in afters] == [_AFTER_KEYS] * 3
    assert [json.loads(line)["op"] for line in lines] == [o for o, _, _ in _JOIN_ORDER]
    assert [(a["join_index"], a["subject_id"]) for a in afters] == [
        (index, subject) for _, index, subject in _JOIN_ORDER
    ]


def test_rename_renames_join_index(pair_dir: Path) -> None:
    """`rename: {join_index: queue_position}` publishes it as queue_position,
    at join_index's position."""
    events = collect_events(
        pair_dir,
        _config(["priority"], {"join_index": "queue_position"}),
        discard_notice_sink,
    )
    assert [list(e.after or {}) for e in events] == [
        ["record_id", "queue_position", "priority"]
    ] * 3
    assert [(e.after or {})["queue_position"] for e in events] == ["0", "1", "0"]


def test_element_field_named_join_index_collides(tmp_path: Path) -> None:
    """A selected element field `join_index` without a rename is refused by
    the stream's naming authority."""
    emit_dir = build_element_join_index_emit(tmp_path)
    with pytest.raises(StreamOutputNameCollision, match="join_index"):
        collect_events(emit_dir, _config(["join_index"]), discard_notice_sink)


def test_renaming_the_element_field_resolves_the_collision(tmp_path: Path) -> None:
    """With the field selected, `rename: {join_index: label}` names the
    field; the contract column keeps join_index."""
    emit_dir = build_element_join_index_emit(tmp_path)
    (event,) = collect_events(
        emit_dir, _config(["join_index"], {"join_index": "label"}), discard_notice_sink
    )
    assert event.after == {"record_id": "q1", "join_index": "0", "label": "front"}


# ---------------------------------------------------------------------------
# Debezium and the stream-playback render
# ---------------------------------------------------------------------------


def test_debezium_value_schema_equals_after_keys(
    pair_dir: Path, tmp_path: Path
) -> None:
    """The value schema's after fields equal each payload's after keys,
    join_index a string field after record_id."""
    lines = _export_lines(
        pair_dir, tmp_path / "out", _config(_FIELDS), "debezium", make_anchor()
    )
    for line in lines:
        message = json.loads(line)
        after_schema = next(
            f for f in message["schema"]["fields"] if f["field"] == "after"
        )
        fields = after_schema["fields"]
        assert [f["field"] for f in fields] == ["event", *_AFTER_KEYS]
        assert list(message["payload"]["after"]) == ["event", *_AFTER_KEYS]
        assert fields[2]["field"] == "join_index"
        assert fields[2]["type"] == "string"


@pytest.mark.parametrize("fmt", ["jsonl", "debezium"])
def test_stream_playback_render_equals_driver_bytes(
    pair_dir: Path, tmp_path: Path, fmt: Literal["jsonl", "debezium"]
) -> None:
    """The stream-playback render of each event equals the driver's line."""
    config = _config(_FIELDS)
    anchor = make_anchor()
    lines = _export_lines(pair_dir, tmp_path / "out", config, fmt, anchor)
    with open_emit(pair_dir) as emit:
        render = resolve_stream_render(emit, config, fmt, anchor, discard_notice_sink)
        head = open_stream_playback(emit, config, anchor, discard_notice_sink)
        rendered = [render.render_bytes(event) for event in head.events(None, None)]
    assert rendered == lines
    assert len(lines) == len(_JOIN_ORDER)


# ---------------------------------------------------------------------------
# Playback tier 1
# ---------------------------------------------------------------------------

_WAITERS_SELECTION = PlaybackSelection(
    records=(),
    memberships=(
        MembershipAtomSelection(
            owner_kind=QUEUE_KIND,
            property_name=WAITERS,
            fields=None,
            owner_record_ids=None,
        ),
    ),
)


def test_playback_events_and_snapshot_answer_in_join_order(pair_dir: Path) -> None:
    """events and snapshot(JOINED) list join_index 0 (p2) before 1 (p1)."""
    with open_emit(pair_dir) as emit:
        playback = open_playback(emit, _WAITERS_SELECTION, None, discard_notice_sink)
        events = list(playback.events(None, None))
        rows = playback.snapshot(JOINED).membership_state(QUEUE_KIND, WAITERS)
    assert [
        (e.op, str(e.join_index), (e.after or {})["member__subject__id"])
        for e in events
    ] == _JOIN_ORDER
    assert [
        (row["join_index"], row["member__subject__id"]) for row in rows.to_pylist()
    ] == [(0, "p2"), (1, "p1")]


def test_playback_seek_agrees_with_one_events_pass(pair_dir: Path) -> None:
    """seek(JOINED)'s snapshot lists the joins one events pass makes up to
    JOINED, in its order; its events are that pass's after JOINED."""
    with open_emit(pair_dir) as emit:
        playback = open_playback(emit, _WAITERS_SELECTION, None, discard_notice_sink)
        one_pass = list(playback.events(None, None))
        position = playback.seek(JOINED)
        rows = position.snapshot().membership_state(QUEUE_KIND, WAITERS).to_pylist()
        tail = list(position.events())
    assert [row["join_index"] for row in rows] == [
        e.join_index for e in one_pass if e.event_sim_time <= JOINED
    ]
    assert [(e.event_sim_time, e.op, e.join_index) for e in tail] == [
        (e.event_sim_time, e.op, e.join_index)
        for e in one_pass
        if e.event_sim_time > JOINED
    ]
    assert [e.event_sim_time for e in tail] == [LEFT]
