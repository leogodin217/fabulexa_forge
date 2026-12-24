"""Tests for the streaming attach (design doc § Streaming attach): a
declared stream's own `render:` map (`decimal` / `json_keys` only),
validated against the stream's own projection and sidecar column types, and
applied at the codec seam upstream of after-image assembly.

Every scenario runs the full `iter_stream_events` engine over a minimal
in-process emit — the eager validation pass and the after-image render both
live inside the engine, so there is no shallower seam to test against (the
same posture the phase-6 demo,
`docs/sprints/value-rendering-elections/demos/phase_6_streaming_render.py`,
exercises end to end)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from _support.notices import discard_notice_sink
from _support.sidecar_builder import identity_column, prop_column

from fabulexa_forge.anchor import EffectiveAnchor
from fabulexa_forge.config.models import (
    DecimalElection,
    InstantElection,
    JsonKeys,
    JsonKeysElection,
    KindStream,
    MembershipStream,
    StreamConfig,
)
from fabulexa_forge.errors import (
    DecimalSourceIsDouble,
    InstantSourceIsBigint,
    JsonKeysSourceIsVarchar,
    RenderKeyResolves,
    TemporalRenderRequiresAnchor,
)
from fabulexa_forge.exporters.streaming.debezium import build_debezium_value_schema
from fabulexa_forge.exporters.streaming.encoding import ExactNumber
from fabulexa_forge.exporters.streaming.engine import iter_stream_events
from fabulexa_forge.exporters.streaming.types import StreamEvent
from fabulexa_forge.exporters.streaming.wire import (
    STRING_WIRE,
    wire_type_for_declared,
    wire_type_for_election,
)
from fabulexa_forge.reader.emit import open_emit

from ._helpers import QUEUE_KIND, WAITERS, write_positional_emit

_MS = 1_000_000  # one sim-time "tick", in nanoseconds
_HOUR_NS = 3_600_000_000_000  # one hour of sim time, in nanoseconds


def _utc_anchor() -> "EffectiveAnchor":
    """A resolved UTC anchor: sim_time 0 = 2024-01-15 12:00:00 UTC, default
    (µs) grain — one hour of sim offset renders as 13:00:00."""
    return EffectiveAnchor(
        start_instant=datetime(2024, 1, 15, 12, 0, 0, tzinfo=timezone.utc),
        timezone=ZoneInfo("UTC"),
    )


# ---------------------------------------------------------------------------
# Kind-shaped fixture: one `widget` kind, a tracked DOUBLE and a constant
# VARCHAR (JSON-payload) property.
# ---------------------------------------------------------------------------

_KIND_RENDER_COLS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
    prop_column(
        "prop__volume", "DOUBLE", history_tracked=True, temporal_class="tracked"
    ),
    prop_column(
        "prop__context", "VARCHAR", history_tracked=False, temporal_class="constant"
    ),
    prop_column(
        "prop__stamped_at",
        "BIGINT",
        history_tracked=False,
        temporal_class="constant",
        unit="ns since scenario start",
    ),
]


def _build_kind_render_emit(tmp_path: Path) -> Path:
    """One `widget` kind, two records: `w1` is created then updated (a
    `c`/`u` pair over a changing `prop__volume`); `w2` is created then
    deactivated (a `d` tombstone). `prop__context` is constant, so it never
    changes value across `w1`'s events."""
    return write_positional_emit(
        tmp_path,
        records={
            "widget": (
                _KIND_RENDER_COLS,
                [
                    (
                        "trunk",
                        "w1",
                        0,
                        True,
                        None,
                        5 * _MS,
                        0,
                        8.2564,
                        '{"pct": 0.1234}',
                        _HOUR_NS,
                    ),
                    (
                        "trunk",
                        "w2",
                        0,
                        False,
                        10 * _MS,
                        10 * _MS,
                        1,
                        3.5001,
                        '{"pct": 0.6789}',
                        None,
                    ),
                ],
            )
        },
        history=[
            ("trunk", "widget", "w1", "volume", 0, "5.1111"),
            ("trunk", "widget", "w1", "volume", 5 * _MS, "8.2564"),
            ("trunk", "widget", "w2", "volume", 0, "3.5001"),
        ],
        branches=[{"fork_path": "trunk", "parent": None, "slice_at": 100 * _MS}],
    )


def _kind_stream_render(
    name: str,
    properties: list[str],
    render: dict[str, object] | None = None,
) -> KindStream:
    """Build one `widget`-kind KindStream declaration."""
    return KindStream(name=name, kind="widget", properties=properties, render=render)


def _state_changes_config(streams: list[KindStream]) -> StreamConfig:
    return StreamConfig(content="state-changes", streams=streams)


# ---------------------------------------------------------------------------
# Membership-shaped fixture: one `engine__queue.waiters` membership, a DOUBLE scalar
# field, a VARCHAR (JSON-payload) scalar field, and a reference field.
# ---------------------------------------------------------------------------

_MEMBERSHIP_RENDER_COLS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "joined_sim_time", "type": "BIGINT"},
    {"name": "left_sim_time", "type": "BIGINT"},
    {"name": "elem__amount", "type": "DOUBLE"},
    {"name": "elem__payload", "type": "VARCHAR"},
    {"name": "elem__stamped", "type": "BIGINT"},
    {"name": "member__subject__kind", "type": "VARCHAR"},
    {"name": "member__subject__id", "type": "VARCHAR"},
]

_OWNER_RECORD_COLS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
]


def _build_membership_render_emit(tmp_path: Path) -> Path:
    """One `membership__engine__queue__waiters` table, one closed-interval
    member (a `join`/`leave` pair), the queue row that owns it and the
    record it names."""
    return write_positional_emit(
        tmp_path,
        records={
            QUEUE_KIND: (
                _OWNER_RECORD_COLS,
                [("trunk", "m1", 0, True, None, 300, 0)],
            ),
            "owner_kind": (
                _OWNER_RECORD_COLS,
                [("trunk", "o1", 0, True, None, 0, 0)],
            ),
        },
        memberships={
            (QUEUE_KIND, WAITERS): (
                _MEMBERSHIP_RENDER_COLS,
                [
                    (
                        "trunk",
                        "m1",
                        100,
                        300,
                        8.2564,
                        '{"pct": 0.4321}',
                        2 * _HOUR_NS,
                        "owner_kind",
                        "o1",
                    )
                ],
            )
        },
    )


def _membership_stream_render(
    name: str,
    fields: list[str],
    render: dict[str, object] | None = None,
) -> MembershipStream:
    """Build one `engine__queue.waiters` MembershipStream declaration."""
    return MembershipStream(
        name=name,
        membership={"kind": QUEUE_KIND, "property": WAITERS},
        fields=fields,
        render=render,
    )


def _membership_events_config(streams: list[MembershipStream]) -> StreamConfig:
    return StreamConfig(content="membership-events", streams=streams)


# ---------------------------------------------------------------------------
# Result helpers
# ---------------------------------------------------------------------------


def _events_by_op(events: list[StreamEvent], record_id: str) -> dict[str, StreamEvent]:
    """Index a record's events by op (one event per op, these fixtures)."""
    return {e.op: e for e in events if e.record_id == record_id}


def _scoped_dir(tmp_path: Path, label: str) -> Path:
    """A fresh subdirectory of `tmp_path` for one emit build.

    A scenario comparing an elected run against a silent control run builds
    two emits under the same `tmp_path` fixture; each needs its own
    directory (a bare `run.duckdb` collides on the second build).
    """
    scoped = tmp_path / label
    scoped.mkdir()
    return scoped


def _non_after_fields(event: StreamEvent) -> tuple[Any, ...]:
    """Every StreamEvent field except `after` — the routing/ordering
    identity a render election must leave untouched."""
    return (
        event.seq,
        event.op,
        event.kind,
        event.record_id,
        event.event_sim_time,
        event.ts,
        event.topic,
        event.route_table,
        event.key_column,
        event.key_value,
    )


# ---------------------------------------------------------------------------
# KindStream render validation — RenderKeyResolves / source-type gates
# ---------------------------------------------------------------------------


class TestKindStreamRenderValidation:
    def test_render_key_not_in_properties_raises(self, tmp_path: Path) -> None:
        """A render key naming no declared property raises RenderKeyResolves."""
        emit_dir = _build_kind_render_emit(tmp_path)
        config = _state_changes_config(
            [
                _kind_stream_render(
                    "widgets",
                    ["volume"],
                    render={"other": DecimalElection(decimal=(6, 3))},
                )
            ]
        )
        with open_emit(emit_dir) as emit, pytest.raises(RenderKeyResolves):
            iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)

    def test_decimal_on_non_double_property_raises(self, tmp_path: Path) -> None:
        """`decimal` elected on a VARCHAR property raises DecimalSourceIsDouble."""
        emit_dir = _build_kind_render_emit(tmp_path)
        config = _state_changes_config(
            [
                _kind_stream_render(
                    "widgets",
                    ["context"],
                    render={"context": DecimalElection(decimal=(6, 3))},
                )
            ]
        )
        with open_emit(emit_dir) as emit, pytest.raises(DecimalSourceIsDouble):
            iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)

    def test_json_keys_on_non_varchar_property_raises(self, tmp_path: Path) -> None:
        """`json_keys` elected on a DOUBLE property raises
        JsonKeysSourceIsVarchar."""
        emit_dir = _build_kind_render_emit(tmp_path)
        config = _state_changes_config(
            [
                _kind_stream_render(
                    "widgets",
                    ["volume"],
                    render={
                        "volume": JsonKeysElection(json_keys=JsonKeys(round={"x": 2}))
                    },
                )
            ]
        )
        with open_emit(emit_dir) as emit, pytest.raises(JsonKeysSourceIsVarchar):
            iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)

    def test_instant_on_non_bigint_property_raises(self, tmp_path: Path) -> None:
        """`instant` elected on a VARCHAR property raises
        InstantSourceIsBigint — the sim-instant assertion is checkable only
        against an integer sim-offset column, so a non-sim-instant property
        refuses the election."""
        emit_dir = _build_kind_render_emit(tmp_path)
        config = _state_changes_config(
            [
                _kind_stream_render(
                    "widgets",
                    ["context"],
                    render={"context": InstantElection(instant="timestamp")},
                )
            ]
        )
        with open_emit(emit_dir) as emit, pytest.raises(InstantSourceIsBigint):
            iter_stream_events(
                emit, config, _utc_anchor(), notice_sink=discard_notice_sink
            )

    def test_instant_without_anchor_raises(self, tmp_path: Path) -> None:
        """An `instant` render entry with no resolved anchor raises
        TemporalRenderRequiresAnchor at the eager pass — an elected rendering
        never falls back to raw integers."""
        emit_dir = _build_kind_render_emit(tmp_path)
        config = _state_changes_config(
            [
                _kind_stream_render(
                    "widgets",
                    ["stamped_at"],
                    render={"stamped_at": InstantElection(instant="timestamp")},
                )
            ]
        )
        with open_emit(emit_dir) as emit, pytest.raises(TemporalRenderRequiresAnchor):
            iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)


# ---------------------------------------------------------------------------
# MembershipStream render validation — RenderKeyResolves / source-type gates
# ---------------------------------------------------------------------------


class TestMembershipStreamRenderValidation:
    def test_render_key_not_in_fields_raises(self, tmp_path: Path) -> None:
        """A render key naming no declared field raises RenderKeyResolves."""
        emit_dir = _build_membership_render_emit(tmp_path)
        config = _membership_events_config(
            [
                _membership_stream_render(
                    "waiters",
                    ["amount"],
                    render={"other": DecimalElection(decimal=(6, 3))},
                )
            ]
        )
        with open_emit(emit_dir) as emit, pytest.raises(RenderKeyResolves):
            iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)

    def test_decimal_on_non_double_field_raises(self, tmp_path: Path) -> None:
        """`decimal` elected on a VARCHAR field raises DecimalSourceIsDouble."""
        emit_dir = _build_membership_render_emit(tmp_path)
        config = _membership_events_config(
            [
                _membership_stream_render(
                    "waiters",
                    ["payload"],
                    render={"payload": DecimalElection(decimal=(6, 3))},
                )
            ]
        )
        with open_emit(emit_dir) as emit, pytest.raises(DecimalSourceIsDouble):
            iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)

    def test_json_keys_on_non_varchar_field_raises(self, tmp_path: Path) -> None:
        """`json_keys` elected on a DOUBLE field raises
        JsonKeysSourceIsVarchar."""
        emit_dir = _build_membership_render_emit(tmp_path)
        config = _membership_events_config(
            [
                _membership_stream_render(
                    "waiters",
                    ["amount"],
                    render={
                        "amount": JsonKeysElection(json_keys=JsonKeys(round={"x": 2}))
                    },
                )
            ]
        )
        with open_emit(emit_dir) as emit, pytest.raises(JsonKeysSourceIsVarchar):
            iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)

    def test_render_key_naming_reference_field_raises(self, tmp_path: Path) -> None:
        """A render key naming a reference field (member__<key>__kind) is
        outside the typed-election domain — reference identity is key
        election's surface."""
        emit_dir = _build_membership_render_emit(tmp_path)
        config = _membership_events_config(
            [
                _membership_stream_render(
                    "waiters",
                    ["subject"],
                    render={"subject": DecimalElection(decimal=(6, 3))},
                )
            ]
        )
        with (
            open_emit(emit_dir) as emit,
            pytest.raises(RenderKeyResolves, match="reference field"),
        ):
            iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)

    def test_instant_on_non_bigint_field_raises(self, tmp_path: Path) -> None:
        """`instant` elected on a DOUBLE field raises InstantSourceIsBigint."""
        emit_dir = _build_membership_render_emit(tmp_path)
        config = _membership_events_config(
            [
                _membership_stream_render(
                    "waiters",
                    ["amount"],
                    render={"amount": InstantElection(instant="timestamp")},
                )
            ]
        )
        with open_emit(emit_dir) as emit, pytest.raises(InstantSourceIsBigint):
            iter_stream_events(
                emit, config, _utc_anchor(), notice_sink=discard_notice_sink
            )


# ---------------------------------------------------------------------------
# KindStream render events — elected after-image values, unaffected surfaces
# ---------------------------------------------------------------------------


class TestKindStreamRenderEvents:
    def _elect(self, tmp_path: Path) -> list[StreamEvent]:
        emit_dir = _build_kind_render_emit(_scoped_dir(tmp_path, "elect"))
        config = _state_changes_config(
            [
                _kind_stream_render(
                    "widgets",
                    ["volume", "context"],
                    render={
                        "volume": DecimalElection(decimal=(6, 3)),
                        "context": JsonKeysElection(
                            json_keys=JsonKeys(round={"pct": 2})
                        ),
                    },
                )
            ]
        )
        with open_emit(emit_dir) as emit:
            return list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

    def _silent(self, tmp_path: Path) -> list[StreamEvent]:
        emit_dir = _build_kind_render_emit(_scoped_dir(tmp_path, "silent"))
        config = _state_changes_config(
            [_kind_stream_render("widgets", ["volume", "context"])]
        )
        with open_emit(emit_dir) as emit:
            return list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

    def test_create_after_image_carries_elected_values(self, tmp_path: Path) -> None:
        """The 'c' after-image's elected columns carry the rendered values —
        the decimal an exact number, the json_keys payload a string — with
        the digits and text of the table modes' render of the same source
        values."""
        events = self._elect(tmp_path)
        c = _events_by_op(events, "w1")["c"]
        assert c.after is not None
        assert c.after["volume"] == ExactNumber("5.111")
        assert c.after["context"] == '{"pct": 0.12}'

    def test_update_after_image_carries_elected_values(self, tmp_path: Path) -> None:
        """The 'u' after-image's elected columns carry the rendered values too."""
        events = self._elect(tmp_path)
        u = _events_by_op(events, "w1")["u"]
        assert u.after is not None
        assert u.after["volume"] == ExactNumber("8.256")
        assert u.after["context"] == '{"pct": 0.12}'

    def test_delete_tombstone_unaffected(self, tmp_path: Path) -> None:
        """A 'd' tombstone carries no after-image to elect — unaffected."""
        events = self._elect(tmp_path)
        d = _events_by_op(events, "w2")["d"]
        assert d.after is None

    def test_debezium_value_schema_unaffected(self) -> None:
        """The Debezium value schema types a DOUBLE as float64 and a VARCHAR
        as string with or without the `decimal` and `json_keys` elections —
        they change the value only, never the field's Connect type."""
        elected = {
            "prop__volume": wire_type_for_election(DecimalElection(decimal=(6, 3))),
            "prop__context": wire_type_for_election(
                JsonKeysElection(json_keys=JsonKeys(round={"pct": 2}))
            ),
        }
        silent = {
            "prop__volume": wire_type_for_declared("DOUBLE"),
            "prop__context": wire_type_for_declared("VARCHAR"),
        }
        for wires in (elected, silent):
            schema = build_debezium_value_schema(
                table="widget",
                columns=[
                    ("record_id", STRING_WIRE.connect),
                    *((name, wire.connect) for name, wire in wires.items()),
                ],
                source_name="fabulexa",
                connector="postgresql",
            )
            after_struct = next(f for f in schema["fields"] if f["field"] == "after")
            value_types = {f["field"]: f["type"] for f in after_struct["fields"]}
            assert value_types == {
                "record_id": "string",
                "prop__volume": "float64",
                "prop__context": "string",
            }

    def test_non_after_fields_unchanged_with_elections_on(self, tmp_path: Path) -> None:
        """Message key, merge order, seq, and ts are unchanged whether or not
        elections apply — only after-image values differ."""
        elected = self._elect(tmp_path)
        silent = self._silent(tmp_path)
        assert [_non_after_fields(e) for e in elected] == [
            _non_after_fields(e) for e in silent
        ]

    def test_no_election_stream_after_image_unrendered(self, tmp_path: Path) -> None:
        """A stream declaring no render map carries each value by its
        declared type — the DOUBLE a number, unrounded, the VARCHAR its own
        text, unrendered."""
        events = self._silent(tmp_path)
        c = _events_by_op(events, "w1")["c"]
        assert c.after is not None
        assert c.after["volume"] == 5.1111
        assert c.after["context"] == '{"pct": 0.1234}'


# ---------------------------------------------------------------------------
# MembershipStream render events — elected after-image values
# ---------------------------------------------------------------------------


class TestMembershipStreamRenderEvents:
    def _elect(self, tmp_path: Path) -> list[StreamEvent]:
        emit_dir = _build_membership_render_emit(_scoped_dir(tmp_path, "elect"))
        config = _membership_events_config(
            [
                _membership_stream_render(
                    "waiters",
                    ["amount", "payload"],
                    render={
                        "amount": DecimalElection(decimal=(6, 3)),
                        "payload": JsonKeysElection(
                            json_keys=JsonKeys(round={"pct": 2})
                        ),
                    },
                )
            ]
        )
        with open_emit(emit_dir) as emit:
            return list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

    def _silent(self, tmp_path: Path) -> list[StreamEvent]:
        emit_dir = _build_membership_render_emit(_scoped_dir(tmp_path, "silent"))
        config = _membership_events_config(
            [_membership_stream_render("waiters", ["amount", "payload"])]
        )
        with open_emit(emit_dir) as emit:
            return list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

    def test_join_and_leave_carry_elected_values(self, tmp_path: Path) -> None:
        """Both the 'join' and 'leave' after-images carry the rendered values —
        the decimal an exact number, the json_keys payload a string — with
        the digits and text of the table modes' render."""
        events = self._elect(tmp_path)
        by_op = _events_by_op(events, "m1")
        for op in ("join", "leave"):
            after = by_op[op].after
            assert after is not None
            assert after["amount"] == ExactNumber("8.256")
            assert after["payload"] == '{"pct": 0.43}'

    def test_non_after_fields_unchanged_with_elections_on(self, tmp_path: Path) -> None:
        """Message key, merge order, seq, and ts are unchanged with the
        election on."""
        elected = self._elect(tmp_path)
        silent = self._silent(tmp_path)
        assert [_non_after_fields(e) for e in elected] == [
            _non_after_fields(e) for e in silent
        ]

    def test_no_election_stream_after_image_unrendered(self, tmp_path: Path) -> None:
        """A stream declaring no render map carries each value by its
        declared type — the DOUBLE a number, unrounded, the VARCHAR its own
        text, unrendered."""
        events = self._silent(tmp_path)
        after = _events_by_op(events, "m1")["join"].after
        assert after is not None
        assert after["amount"] == 8.2564
        assert after["payload"] == '{"pct": 0.4321}'


# ---------------------------------------------------------------------------
# Payload `instant` election — elected wallclock text at the codec seam
# ---------------------------------------------------------------------------


class TestKindStreamInstantRenderEvents:
    def _run(
        self, tmp_path: Path, label: str, render: dict[str, object] | None
    ) -> list[StreamEvent]:
        emit_dir = _build_kind_render_emit(_scoped_dir(tmp_path, label))
        config = _state_changes_config(
            [_kind_stream_render("widgets", ["volume", "stamped_at"], render=render)]
        )
        with open_emit(emit_dir) as emit:
            return list(
                iter_stream_events(
                    emit, config, _utc_anchor(), notice_sink=discard_notice_sink
                )
            )

    def _elect(self, tmp_path: Path) -> list[StreamEvent]:
        return self._run(
            tmp_path,
            "elect",
            {"stamped_at": InstantElection(instant="timestamp")},
        )

    def test_after_images_carry_pinned_wallclock_text(self, tmp_path: Path) -> None:
        """An elected sim-instant property's 'c' and 'u' after-image entries
        carry the pinned naive-TIMESTAMP text of the anchor-rendered instant
        — the same text the table modes and the event log's `changes`
        entries carry — in place of the raw ns offset."""
        events = self._elect(tmp_path)
        by_op = _events_by_op(events, "w1")
        for op in ("c", "u"):
            after = by_op[op].after
            assert after is not None
            assert after["stamped_at"] == "2024-01-15 13:00:00"

    def test_null_sim_instant_stays_null(self, tmp_path: Path) -> None:
        """A NULL sim-instant renders NULL under the election — nothing is
        fabricated for a leg still awaiting its stamp."""
        events = self._elect(tmp_path)
        c = _events_by_op(events, "w2")["c"]
        assert c.after is not None
        assert c.after["stamped_at"] is None

    def test_date_rendering_projects_the_wall_clock(self, tmp_path: Path) -> None:
        """A `date` instant rendering carries the pinned DATE text of the
        same local wall clock."""
        events = self._run(
            tmp_path, "date", {"stamped_at": InstantElection(instant="date")}
        )
        c = _events_by_op(events, "w1")["c"]
        assert c.after is not None
        assert c.after["stamped_at"] == "2024-01-15"

    def test_non_after_fields_unchanged_with_election_on(self, tmp_path: Path) -> None:
        """Message key, merge order, seq, and ts are unchanged whether or not
        the instant election applies — only after-image values differ."""
        elected = self._elect(tmp_path)
        silent = self._run(tmp_path, "silent", None)
        assert [_non_after_fields(e) for e in elected] == [
            _non_after_fields(e) for e in silent
        ]

    def test_silent_stream_carries_raw_ns_number(self, tmp_path: Path) -> None:
        """With no election the sim-instant rides the wire as the raw ns
        offset, a number."""
        events = self._run(tmp_path, "silent", None)
        c = _events_by_op(events, "w1")["c"]
        assert c.after is not None
        assert c.after["stamped_at"] == _HOUR_NS


class TestMembershipStreamInstantRenderEvents:
    def test_join_and_leave_carry_pinned_wallclock_text(self, tmp_path: Path) -> None:
        """An elected BIGINT element field renders the pinned wallclock text
        on both interval boundaries."""
        emit_dir = _build_membership_render_emit(_scoped_dir(tmp_path, "elect"))
        config = _membership_events_config(
            [
                _membership_stream_render(
                    "waiters",
                    ["amount", "stamped"],
                    render={"stamped": InstantElection(instant="timestamp")},
                )
            ]
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(
                    emit, config, _utc_anchor(), notice_sink=discard_notice_sink
                )
            )
        by_op = _events_by_op(events, "m1")
        for op in ("join", "leave"):
            after = by_op[op].after
            assert after is not None
            assert after["stamped"] == "2024-01-15 14:00:00"
            assert after["amount"] == 8.2564
