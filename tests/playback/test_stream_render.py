"""Tests for playback/stream_render.py: resolve_stream_render, StreamRender.

Materialized against the shared `_scenario.build_full_scenario` emit (two
kind-shaped streams over room/van, two membership-shaped streams over
room.capacity__holders / van.capacity__holders). Covers byte parity
against the still-shipped `stream_export` + `write_jsonl_stream` / `write_debezium_stream` path (the
oracle for every op the shipped formats emit today — 'r' is new this sprint
and has no shipped oracle, so it is exercised in `test_jsonl.py` /
`test_debezium.py` instead), key-bytes and timestamp parity,
`value_schema_for`'s table-identity cases including the (topic, leaf)
schema keying, `value_schemas`' run-level enumeration (one key per declared
stream, agreeing key-for-key with the per-event answer), the resolve-time gates (self-vetting, anchor/config
requirements), the envelope's entity field, and render purity.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Literal

import pytest
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.sidecar_builder import enum_options, identity_column, prop_column

from fabulexa_forge.config.models import (
    DebeziumConfig,
    DebeziumSourceIdentity,
    StreamConfig,
    StreamEnvelope,
)
from fabulexa_forge.errors import ExportError, PredicateValueOutsideDomain
from fabulexa_forge.exporters.streaming.debezium import rebased_epoch_ms
from fabulexa_forge.exporters.streaming.driver import stream_export
from fabulexa_forge.exporters.streaming.encoding import encode_pinned
from fabulexa_forge.exporters.streaming.types import StreamEvent
from fabulexa_forge.playback.stream import open_stream_playback
from fabulexa_forge.playback.stream_render import resolve_stream_render
from fabulexa_forge.reader.emit import open_emit

from ._data_fixtures import RecordSpec, build_data_emit
from ._scenario import build_full_scenario, make_anchor
from ._stream_config import kind_stream, membership_stream

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.anchor import EffectiveAnchor

# ---------------------------------------------------------------------------
# Config / scenario helpers
# ---------------------------------------------------------------------------


def _debezium_source() -> DebeziumSourceIdentity:
    """A minimal masquerade source identity for debezium-format tests."""
    return DebeziumSourceIdentity(
        connector="postgresql",
        name="fabulexa",
        db="fabulexa",
        **{"schema": "public"},
        version="2.5.0.Final",
    )


def _debezium_config(
    table_identity: Literal["source_table", "topic"] = "source_table",
    schemas_enable: bool = True,
) -> DebeziumConfig:
    """A DebeziumConfig block over `_debezium_source`."""
    return DebeziumConfig(
        source=_debezium_source(),
        table_identity=table_identity,
        schemas_enable=schemas_enable,
    )


def _state_config() -> StreamConfig:
    """Two kind-shaped streams (room, van) with a debezium block —
    ignored under fmt='jsonl', read under fmt='debezium'."""
    return StreamConfig(
        content="state-changes",
        streams=[
            kind_stream("patients", "room", ["status"]),
            kind_stream("widgets", "van", ["count"]),
        ],
        debezium=_debezium_config(),
    )


def _membership_config() -> StreamConfig:
    """Two membership-shaped streams (room and van
    capacity__holders) with a debezium block."""
    return StreamConfig(
        content="membership-events",
        streams=[
            membership_stream("team_events", "room", "capacity__holders", []),
            membership_stream("tag_events", "van", "capacity__holders", []),
        ],
        debezium=_debezium_config(),
    )


def _enum_where_scenario(tmp_path: "Path") -> "Path":
    """One emit, kind 'item', prop__status carries an enum_domains entry
    ('open', 'closed') so a `where` value outside the domain is refused
    by the eager pass's load-time domain check."""
    cols = [
        identity_column("fork_path", "VARCHAR"),
        identity_column("record_id", "VARCHAR"),
        {"name": "created_sim_time", "type": "BIGINT"},
        {"name": "active", "type": "BOOLEAN"},
        {"name": "deactivated_at", "type": "BIGINT"},
        {"name": "last_mutation_sim_time", "type": "BIGINT"},
        identity_column("record_index", "BIGINT"),
        prop_column(
            "prop__status", "VARCHAR", history_tracked=False, temporal_class="constant"
        ),
    ]
    return build_data_emit(
        tmp_path,
        records=[
            RecordSpec("item", cols, [("trunk", "i1", 10, True, None, 10, 0, "open")])
        ],
        extra={"enum_domains": {"item": {"status": enum_options("open", "closed")}}},
    )


def _lines_by_topic(
    out_dir: "Path", topics: "tuple[str, ...]"
) -> dict[str, list[bytes]]:
    """Read each topic's file, split into per-line bytes without the
    trailing newline."""
    result: dict[str, list[bytes]] = {}
    for topic in topics:
        raw = (out_dir / f"{topic}.jsonl").read_bytes()
        lines = raw.split(b"\n")
        if lines and lines[-1] == b"":
            lines = lines[:-1]
        result[topic] = lines
    return result


def _events_by_topic(
    events: "list[StreamEvent]",
) -> dict[str, list["StreamEvent"]]:
    """Group events by topic, preserving seq order within each topic."""
    grouped: dict[str, list[StreamEvent]] = {}
    for event in events:
        grouped.setdefault(event.topic, []).append(event)
    return grouped


# ---------------------------------------------------------------------------
# Byte parity — render_bytes vs. the shipped driver/format path
# ---------------------------------------------------------------------------


class TestByteParity:
    """render_bytes equals the shipped driver/format path's per-line bytes
    for every op the shipped formats emit today (c/u/d/join/leave)."""

    def test_state_changes_jsonl(self, tmp_path: "Path") -> None:
        self._assert_parity(tmp_path, _state_config(), "jsonl", None)

    def test_state_changes_debezium(self, tmp_path: "Path") -> None:
        self._assert_parity(tmp_path, _state_config(), "debezium", make_anchor())

    def test_membership_events_jsonl(self, tmp_path: "Path") -> None:
        self._assert_parity(tmp_path, _membership_config(), "jsonl", None)

    def test_membership_events_debezium(self, tmp_path: "Path") -> None:
        self._assert_parity(tmp_path, _membership_config(), "debezium", make_anchor())

    @staticmethod
    def _assert_parity(
        tmp_path: "Path",
        config: StreamConfig,
        fmt: Literal["jsonl", "debezium"],
        anchor: "EffectiveAnchor | None",
    ) -> None:
        emit_dir = build_full_scenario(tmp_path)
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        with open_emit(emit_dir) as emit:
            outcome = stream_export(
                emit, config, fmt, "file", out_dir, anchor, discard_notice_sink
            )
        with open_emit(emit_dir) as emit:
            render = resolve_stream_render(
                emit, config, fmt, anchor, discard_notice_sink
            )
            head = open_stream_playback(emit, config, anchor, discard_notice_sink)
            events = list(head.events(None, None))
        lines = _lines_by_topic(out_dir, tuple(outcome.events_per_topic))
        grouped = _events_by_topic(events)
        assert set(grouped) <= set(lines)
        for topic, topic_events in grouped.items():
            topic_lines = lines[topic]
            assert len(topic_events) == len(topic_lines)
            for event, line in zip(topic_events, topic_lines):
                assert render.render_bytes(event) == line


# ---------------------------------------------------------------------------
# envelope — the JSONL entity field, on every sink's line
# ---------------------------------------------------------------------------


def _entity_config(envelope: StreamEnvelope | None) -> StreamConfig:
    """Three streams, one per source of the entity value: a `kind_label`, a
    `kind_labels` entry, and the bare kind name."""
    room = kind_stream("patients", "room", ["status"])
    return StreamConfig(
        content="state-changes",
        streams=[
            room.model_copy(update={"kind_label": "ward_room"}),
            kind_stream("rooms", "room", ["status"]),
            kind_stream("widgets", "van", ["count"]),
        ],
        kind_labels={"room": "chamber"},
        debezium=_debezium_config(),
        envelope=envelope,
    )


def _file_and_stdout(
    emit_dir: "Path",
    out_dir: "Path",
    config: StreamConfig,
    fmt: Literal["jsonl", "debezium"],
    capsys: "pytest.CaptureFixture[str]",
) -> tuple[dict[str, bytes], str]:
    """One export's file-sink bytes by file name, and its stdout-sink text."""
    out_dir.mkdir()
    capsys.readouterr()
    with open_emit(emit_dir) as emit:
        stream_export(
            emit, config, fmt, "file", out_dir, make_anchor(), discard_notice_sink
        )
        stream_export(
            emit, config, fmt, "stdout", None, make_anchor(), discard_notice_sink
        )
    files = {path.name: path.read_bytes() for path in sorted(out_dir.iterdir())}
    return files, capsys.readouterr().out


class TestEnvelopeEntityField:
    @pytest.mark.parametrize(
        ("envelope", "field"),
        [
            (None, "entity"),
            (StreamEnvelope(entity="object_type"), "object_type"),
            (StreamEnvelope(entity=False), None),
        ],
        ids=["absent", "named", "dropped"],
    )
    def test_file_and_stdout_lines_carry_the_field(
        self,
        tmp_path: "Path",
        capsys: "pytest.CaptureFixture[str]",
        envelope: StreamEnvelope | None,
        field: str | None,
    ) -> None:
        """The field stands between ts and key under the resolved name, or is
        absent, on both line sinks; its value is the stream's kind label."""
        emit_dir = build_full_scenario(tmp_path)
        files, stdout = _file_and_stdout(
            emit_dir, tmp_path / "out", _entity_config(envelope), "jsonl", capsys
        )
        expected = ["seq", "op", "ts", "key", "after"]
        if field is not None:
            expected.insert(3, field)
        labels = {"patients": "ward_room", "rooms": "chamber", "widgets": "van"}
        assert set(files) == {f"{topic}.jsonl" for topic in labels}
        for topic, label in labels.items():
            lines = [json.loads(ln) for ln in files[f"{topic}.jsonl"].splitlines()]
            assert lines
            assert all(list(line) == expected for line in lines)
            if field is not None:
                assert {line[field] for line in lines} == {label}
        in_files = [ln for raw in files.values() for ln in raw.decode().splitlines()]
        assert sorted(stdout.splitlines()) == sorted(in_files)

    @pytest.mark.parametrize("entity", ["object_type", False])
    def test_debezium_bytes_do_not_move(
        self,
        tmp_path: "Path",
        capsys: "pytest.CaptureFixture[str]",
        entity: "str | Literal[False]",
    ) -> None:
        """Debezium output is byte-identical with and without the block."""
        emit_dir = build_full_scenario(tmp_path)
        without = _file_and_stdout(
            emit_dir, tmp_path / "without", _entity_config(None), "debezium", capsys
        )
        declared = _entity_config(StreamEnvelope(entity=entity))
        with_block = _file_and_stdout(
            emit_dir, tmp_path / "with", declared, "debezium", capsys
        )
        assert without[1]
        assert with_block == without


# ---------------------------------------------------------------------------
# render_key_bytes / timestamp_ms parity
# ---------------------------------------------------------------------------


class TestRenderKeyBytesParity:
    def test_key_bytes_equal_pinned_key_map(self, tmp_path: "Path") -> None:
        emit_dir = build_full_scenario(tmp_path)
        config = _state_config()
        anchor = make_anchor()
        with open_emit(emit_dir) as emit:
            render = resolve_stream_render(
                emit, config, "debezium", anchor, discard_notice_sink
            )
            head = open_stream_playback(emit, config, anchor, discard_notice_sink)
            events = list(head.events(None, None))
        assert events
        for event in events:
            expected = encode_pinned({event.key_column: event.key_value}).encode(
                "utf-8"
            )
            assert render.render_key_bytes(event) == expected


class TestTimestampMs:
    def test_equals_rebased_epoch_ms(self, tmp_path: "Path") -> None:
        emit_dir = build_full_scenario(tmp_path)
        config = _state_config()
        anchor = make_anchor()
        with open_emit(emit_dir) as emit:
            render = resolve_stream_render(
                emit, config, "debezium", anchor, discard_notice_sink
            )
            head = open_stream_playback(emit, config, anchor, discard_notice_sink)
            events = list(head.events(None, None))
        assert events
        for event in events:
            assert render.timestamp_ms(event) == rebased_epoch_ms(
                event.event_sim_time, anchor
            )

    def test_anchorless_render_raises_export_error(self, tmp_path: "Path") -> None:
        emit_dir = build_full_scenario(tmp_path)
        config = _state_config()
        with open_emit(emit_dir) as emit:
            render = resolve_stream_render(
                emit, config, "jsonl", None, discard_notice_sink
            )
            head = open_stream_playback(emit, config, None, discard_notice_sink)
            event = next(iter(head.events(None, None)))
            with pytest.raises(ExportError, match="anchor"):
                render.timestamp_ms(event)

    def test_jsonl_resolves_with_or_without_anchor(self, tmp_path: "Path") -> None:
        emit_dir = build_full_scenario(tmp_path)
        config = _state_config()
        with open_emit(emit_dir) as emit:
            resolve_stream_render(emit, config, "jsonl", None, discard_notice_sink)
            resolve_stream_render(
                emit, config, "jsonl", make_anchor(), discard_notice_sink
            )


# ---------------------------------------------------------------------------
# value_schema_for — table-identity cases and the two declared fixes
# ---------------------------------------------------------------------------


class TestValueSchemaFor:
    def test_source_table_identity_uses_route_table_leaf(
        self, tmp_path: "Path"
    ) -> None:
        emit_dir = build_full_scenario(tmp_path)
        config = _state_config()
        anchor = make_anchor()
        with open_emit(emit_dir) as emit:
            render = resolve_stream_render(
                emit, config, "debezium", anchor, discard_notice_sink
            )
            head = open_stream_playback(emit, config, anchor, discard_notice_sink)
            events = list(head.events(None, None))
        assert events
        for event in events:
            schema = render.value_schema_for(event)
            assert schema is not None
            assert schema["name"] == f"fabulexa.{event.route_table}.Envelope"

    def test_topic_identity_degenerate_pair(self, tmp_path: "Path") -> None:
        emit_dir = build_full_scenario(tmp_path)
        config = StreamConfig(
            content="state-changes",
            streams=[kind_stream("patients", "room", ["status"])],
            debezium=_debezium_config(table_identity="topic"),
        )
        anchor = make_anchor()
        with open_emit(emit_dir) as emit:
            render = resolve_stream_render(
                emit, config, "debezium", anchor, discard_notice_sink
            )
            head = open_stream_playback(emit, config, anchor, discard_notice_sink)
            events = list(head.events(None, None))
        assert events
        for event in events:
            schema = render.value_schema_for(event)
            assert schema is not None
            assert schema["name"] == f"fabulexa.{event.topic}.Envelope"

    def test_overlapping_streams_sharing_leaf_embed_distinct_schemas_fix1(
        self, tmp_path: "Path"
    ) -> None:
        """Two streams over the flat 'van' kind share the route_table
        leaf 'van' under source_table identity; each embeds its own
        stream's schema rather than the first-declared stream's."""
        emit_dir = build_full_scenario(tmp_path)
        config = StreamConfig(
            content="state-changes",
            streams=[
                kind_stream("by_label", "van", ["label"]),
                kind_stream("by_count", "van", ["count"]),
            ],
            debezium=_debezium_config(),
        )
        anchor = make_anchor()
        with open_emit(emit_dir) as emit:
            render = resolve_stream_render(
                emit, config, "debezium", anchor, discard_notice_sink
            )
            head = open_stream_playback(emit, config, anchor, discard_notice_sink)
            events = [e for e in head.events(None, None) if e.op == "c"]
        by_topic = {e.topic: e for e in events}
        assert set(by_topic) == {"by_label", "by_count"}
        assert all(e.route_table == "van" for e in by_topic.values())

        schema_label = render.value_schema_for(by_topic["by_label"])
        schema_count = render.value_schema_for(by_topic["by_count"])
        assert schema_label is not None
        assert schema_count is not None
        assert schema_label != schema_count

        fields_label = {f["field"] for f in schema_label["fields"][1]["fields"]}
        fields_count = {f["field"] for f in schema_count["fields"][1]["fields"]}
        assert "label" in fields_label and "label" not in fields_count
        assert "count" in fields_count and "count" not in fields_label

    def test_none_for_jsonl(self, tmp_path: "Path") -> None:
        emit_dir = build_full_scenario(tmp_path)
        config = _state_config()
        with open_emit(emit_dir) as emit:
            render = resolve_stream_render(
                emit, config, "jsonl", None, discard_notice_sink
            )
            head = open_stream_playback(emit, config, None, discard_notice_sink)
            event = next(iter(head.events(None, None)))
        assert render.value_schema_for(event) is None

    def test_none_for_schemas_disabled(self, tmp_path: "Path") -> None:
        emit_dir = build_full_scenario(tmp_path)
        config = StreamConfig(
            content="state-changes",
            streams=[kind_stream("patients", "room", ["status"])],
            debezium=_debezium_config(schemas_enable=False),
        )
        anchor = make_anchor()
        with open_emit(emit_dir) as emit:
            render = resolve_stream_render(
                emit, config, "debezium", anchor, discard_notice_sink
            )
            head = open_stream_playback(emit, config, anchor, discard_notice_sink)
            event = next(iter(head.events(None, None)))
        assert render.value_schema_for(event) is None


# ---------------------------------------------------------------------------
# value_schemas — the run-level enumeration
# ---------------------------------------------------------------------------


class TestValueSchemas:
    def test_topic_identity_degenerate_keys(self, tmp_path: "Path") -> None:
        emit_dir = build_full_scenario(tmp_path)
        config = StreamConfig(
            content="state-changes",
            streams=[
                kind_stream("patients", "room", ["status"]),
                kind_stream("widgets", "van", ["label"]),
            ],
            debezium=_debezium_config(table_identity="topic"),
        )
        with open_emit(emit_dir) as emit:
            render = resolve_stream_render(
                emit, config, "debezium", make_anchor(), discard_notice_sink
            )
        assert list(render.value_schemas()) == [
            ("patients", "patients"),
            ("widgets", "widgets"),
        ]

    def test_overlapping_streams_sharing_leaf_enumerate_distinct_keys(
        self, tmp_path: "Path"
    ) -> None:
        emit_dir = build_full_scenario(tmp_path)
        config = StreamConfig(
            content="state-changes",
            streams=[
                kind_stream("by_label", "van", ["label"]),
                kind_stream("by_count", "van", ["count"]),
            ],
            debezium=_debezium_config(),
        )
        with open_emit(emit_dir) as emit:
            render = resolve_stream_render(
                emit, config, "debezium", make_anchor(), discard_notice_sink
            )
        schemas = render.value_schemas()
        assert list(schemas) == [("by_label", "van"), ("by_count", "van")]
        assert schemas[("by_label", "van")] != schemas[("by_count", "van")]

    def test_membership_content_enumerates_one_key_per_stream(
        self, tmp_path: "Path"
    ) -> None:
        emit_dir = build_full_scenario(tmp_path)
        config = StreamConfig(
            content="membership-events",
            streams=[
                membership_stream("team_events", "room", "capacity__holders", ["role"]),
                membership_stream("tag_events", "van", "capacity__holders", ["tag"]),
            ],
            debezium=_debezium_config(),
        )
        with open_emit(emit_dir) as emit:
            render = resolve_stream_render(
                emit, config, "debezium", make_anchor(), discard_notice_sink
            )
            head = open_stream_playback(
                emit, config, make_anchor(), discard_notice_sink
            )
            leaves = {e.topic: e.route_table for e in head.events(None, None)}
        assert list(render.value_schemas()) == [
            ("team_events", leaves["team_events"]),
            ("tag_events", leaves["tag_events"]),
        ]

    def test_enumeration_agrees_with_per_event_answer(self, tmp_path: "Path") -> None:
        """Every in-domain event's value_schema_for is the enumerated entry
        under its own (topic, table-identity) key, by identity."""
        emit_dir = build_full_scenario(tmp_path)
        config = _state_config()
        anchor = make_anchor()
        with open_emit(emit_dir) as emit:
            render = resolve_stream_render(
                emit, config, "debezium", anchor, discard_notice_sink
            )
            head = open_stream_playback(emit, config, anchor, discard_notice_sink)
            events = list(head.events(None, None))
        schemas = render.value_schemas()
        assert events
        for event in events:
            assert (
                render.value_schema_for(event)
                is schemas[(event.topic, event.route_table)]
            )

    def test_read_only_view(self, tmp_path: "Path") -> None:
        emit_dir = build_full_scenario(tmp_path)
        with open_emit(emit_dir) as emit:
            render = resolve_stream_render(
                emit, _state_config(), "debezium", make_anchor(), discard_notice_sink
            )
        schemas = render.value_schemas()
        with pytest.raises(TypeError):
            schemas[("x", "y")] = {}  # type: ignore[index]

    def test_empty_for_jsonl(self, tmp_path: "Path") -> None:
        emit_dir = build_full_scenario(tmp_path)
        with open_emit(emit_dir) as emit:
            render = resolve_stream_render(
                emit, _state_config(), "jsonl", None, discard_notice_sink
            )
        assert dict(render.value_schemas()) == {}

    def test_empty_for_schemas_disabled(self, tmp_path: "Path") -> None:
        emit_dir = build_full_scenario(tmp_path)
        config = StreamConfig(
            content="state-changes",
            streams=[kind_stream("patients", "room", ["status"])],
            debezium=_debezium_config(schemas_enable=False),
        )
        with open_emit(emit_dir) as emit:
            render = resolve_stream_render(
                emit, config, "debezium", make_anchor(), discard_notice_sink
            )
        assert dict(render.value_schemas()) == {}


# ---------------------------------------------------------------------------
# Resolve-time gates
# ---------------------------------------------------------------------------


class TestResolveTimeGates:
    def test_debezium_without_anchor_refused(self, tmp_path: "Path") -> None:
        emit_dir = build_full_scenario(tmp_path)
        config = StreamConfig(
            content="state-changes",
            streams=[kind_stream("patients", "room", [])],
            debezium=_debezium_config(),
        )
        with open_emit(emit_dir) as emit:
            with pytest.raises(ExportError, match="resolved effective anchor"):
                resolve_stream_render(
                    emit, config, "debezium", None, discard_notice_sink
                )

    def test_debezium_without_config_block_refused(self, tmp_path: "Path") -> None:
        emit_dir = build_full_scenario(tmp_path)
        config = StreamConfig(
            content="state-changes",
            streams=[kind_stream("patients", "room", [])],
        )
        with open_emit(emit_dir) as emit:
            with pytest.raises(ExportError, match="debezium"):
                resolve_stream_render(
                    emit, config, "debezium", make_anchor(), discard_notice_sink
                )

    def test_eager_pass_gate_identity_raised_at_resolve(self, tmp_path: "Path") -> None:
        emit_dir = build_full_scenario(tmp_path)
        config = StreamConfig(
            content="state-changes",
            streams=[kind_stream("ghosts", "ghost", [])],
        )
        with open_emit(emit_dir) as emit:
            with pytest.raises(ExportError, match="records__ghost"):
                resolve_stream_render(emit, config, "jsonl", None, discard_notice_sink)

    def test_out_of_domain_where_refused_at_resolve_self_vetting_no_head_open(
        self, tmp_path: "Path"
    ) -> None:
        emit_dir = _enum_where_scenario(tmp_path)
        config = StreamConfig(
            content="state-changes",
            streams=[
                kind_stream("items", "item", [], where={"prop__status": "archived"})
            ],
        )
        sink = RecordingNoticeSink()
        with open_emit(emit_dir) as emit:
            with pytest.raises(
                PredicateValueOutsideDomain,
                match=r"streams\[items\]\.where\.prop__status",
            ):
                resolve_stream_render(emit, config, "jsonl", None, sink)
        assert sink.notices == []


# ---------------------------------------------------------------------------
# Render purity
# ---------------------------------------------------------------------------


class TestRenderPurity:
    def test_two_renders_of_one_event_are_equal(self, tmp_path: "Path") -> None:
        emit_dir = build_full_scenario(tmp_path)
        config = _state_config()
        anchor = make_anchor()
        with open_emit(emit_dir) as emit:
            render = resolve_stream_render(
                emit, config, "debezium", anchor, discard_notice_sink
            )
            head = open_stream_playback(emit, config, anchor, discard_notice_sink)
            event = next(iter(head.events(None, None)))
            first = render.render_bytes(event)
            second = render.render_bytes(event)
        assert first == second

    def test_renders_resolved_twice_agree(self, tmp_path: "Path") -> None:
        emit_dir = build_full_scenario(tmp_path)
        config = _state_config()
        anchor = make_anchor()
        with open_emit(emit_dir) as emit:
            render_a = resolve_stream_render(
                emit, config, "debezium", anchor, discard_notice_sink
            )
            render_b = resolve_stream_render(
                emit, config, "debezium", anchor, discard_notice_sink
            )
            head = open_stream_playback(emit, config, anchor, discard_notice_sink)
            event = next(iter(head.events(None, None)))
        assert render_a.render_bytes(event) == render_b.render_bytes(event)
