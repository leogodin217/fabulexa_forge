"""Message-key election end-to-end tests: the engine's key-election render
sites (key map, tombstones, after-image identity re-key, `rename` addressing
the elected surface, reference/member-field translation, static gates, the
elected-key uniqueness guard, ordering invariance, and the
never-schema-wrapped key rule) exercised through `iter_stream_events` /
`stream_export` against one combined emit
(`_election_fixtures.build_election_emit`).

Every stream publishes its elected surface exactly once, as the identity
entry — there is no auto-published surrogate: a kind's own `presentation_id`
column never rides the after-image unless it is itself the elected surface.
Absent `keys`, the elected surface is 'record_id', so a stream's after-image
carries record_id and its selected properties only.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from _support.notices import discard_notice_sink

from fabulexa_forge.anchor import EffectiveAnchor
from fabulexa_forge.config.models import (
    DebeziumConfig,
    DebeziumSourceIdentity,
    KindStream,
    MembershipRef,
    MembershipStream,
    StreamConfig,
)
from fabulexa_forge.errors import (
    ElectedKeyDuplicate,
    ElectionKindUnknown,
    ElectionPresentationUndeclared,
)
from fabulexa_forge.exporters.streaming.debezium import (
    build_debezium_value_schema,
    rebased_epoch_ms,
    render_debezium_message,
)
from fabulexa_forge.exporters.streaming.driver import stream_export
from fabulexa_forge.exporters.streaming.encoding import encode_pinned
from fabulexa_forge.exporters.streaming.engine import iter_stream_events
from fabulexa_forge.exporters.streaming.jsonl import render_jsonl_object
from fabulexa_forge.exporters.streaming.types import StreamEvent
from fabulexa_forge.reader.emit import open_emit

from ._election_fixtures import FULL_REGISTRY, build_election_emit
from ._helpers import make_anchor

# ---------------------------------------------------------------------------
# Config builder helpers
# ---------------------------------------------------------------------------


def _kind_config(
    name: str,
    kind: str,
    properties: list[str],
    keys: dict[str, object] | None = None,
    debezium: DebeziumConfig | None = None,
) -> StreamConfig:
    """Build a single-KindStream content='state-changes' StreamConfig."""
    return StreamConfig(
        content="state-changes",
        streams=[KindStream(name=name, kind=kind, properties=properties)],
        keys=keys,
        debezium=debezium,
    )


def _membership_config(
    streams: list[MembershipStream],
    keys: dict[str, object] | None = None,
) -> StreamConfig:
    """Build a content='membership-events' StreamConfig."""
    return StreamConfig(content="membership-events", streams=streams, keys=keys)


def _events_by_op(events: list[StreamEvent], record_id: str) -> dict[str, StreamEvent]:
    """Index a record's events by op (assumes one event per op)."""
    return {e.op: e for e in events if e.record_id == record_id}


_DEBEZIUM_SOURCE = DebeziumSourceIdentity.model_validate(
    {
        "connector": "postgresql",
        "name": "fabulexa",
        "db": "fabulexa",
        "schema": "public",
        "version": "2.5.0.Final",
    }
)


# ---------------------------------------------------------------------------
# No keys -> byte-identical to the pre-election (phase 2) rendering
# ---------------------------------------------------------------------------


class TestDefaultByteIdentity:
    """Absent `keys`, every render site is the byte-identical default."""

    def test_key_column_is_record_id_and_key_value_is_record_id(
        self, tmp_path: Path
    ) -> None:
        """key_column == 'record_id' and key_value == record_id on every event."""
        emit_dir = build_election_emit(tmp_path, presentation_keys=FULL_REGISTRY)
        config = _kind_config("widgets", "widget", ["status"])
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        assert len(events) == 4
        for event in events:
            assert event.key_column == "record_id"
            assert event.key_value == event.record_id

    def test_golden_jsonl_rendering_pinned(self, tmp_path: Path) -> None:
        """The rendered JSONL objects carry only the elected identity
        (record_id, absent `keys`) and selected properties — the kind's own
        presentation_id column never auto-publishes."""
        emit_dir = build_election_emit(tmp_path, presentation_keys=FULL_REGISTRY)
        config = _kind_config("widgets", "widget", ["status"])
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        by_op = _events_by_op(events, "w1")
        assert render_jsonl_object(by_op["c"], "entity") == {
            "seq": 1,
            "op": "c",
            "ts": 0,
            "entity": "widget",
            "key": {"record_id": "w1"},
            "after": {
                "record_id": "w1",
                "status": "new",
            },
        }
        assert render_jsonl_object(by_op["u"], "entity") == {
            "seq": 3,
            "op": "u",
            "ts": 100,
            "entity": "widget",
            "key": {"record_id": "w1"},
            "after": {
                "record_id": "w1",
                "status": "active",
            },
        }

        w2_delete = _events_by_op(events, "w2")["d"]
        assert render_jsonl_object(w2_delete, "entity") == {
            "seq": 4,
            "op": "d",
            "ts": 200,
            "entity": "widget",
            "key": {"record_id": "w2"},
            "after": None,
        }


# ---------------------------------------------------------------------------
# presentation_id election: key map, tombstone, after-image re-key + absorb
# ---------------------------------------------------------------------------


class TestPresentationIdElection:
    """`keys: {widget: presentation_id}` renders through every site."""

    def _events(
        self, tmp_path: Path, rename: dict[str, str] | None = None
    ) -> list[StreamEvent]:
        emit_dir = build_election_emit(tmp_path, presentation_keys=FULL_REGISTRY)
        config = StreamConfig(
            content="state-changes",
            streams=[
                KindStream(
                    name="widgets",
                    kind="widget",
                    properties=["status"],
                    rename=rename,
                )
            ],
            keys={"widget": "presentation_id"},
        )
        with open_emit(emit_dir) as emit:
            return list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

    def test_key_map_is_presentation_id_on_every_op(self, tmp_path: Path) -> None:
        """Every op's key map is {"presentation_id": <elected value>}."""
        events = self._events(tmp_path)
        by_op = _events_by_op(events, "w1")
        assert render_jsonl_object(by_op["c"], "entity")["key"] == {
            "presentation_id": "W_001"
        }
        assert render_jsonl_object(by_op["u"], "entity")["key"] == {
            "presentation_id": "W_001"
        }
        w2_delete = _events_by_op(events, "w2")["d"]
        assert render_jsonl_object(w2_delete, "entity")["key"] == {
            "presentation_id": "W_002"
        }

    def test_tombstone_and_debezium_before_carry_the_same_one_entry(
        self, tmp_path: Path
    ) -> None:
        """The 'd' tombstone key map and the Debezium key-only before-image
        carry the identical single entry."""
        events = self._events(tmp_path)
        w2_delete = _events_by_op(events, "w2")["d"]

        jsonl_key = render_jsonl_object(w2_delete, "entity")["key"]
        anchor = make_anchor()
        ts_ms = rebased_epoch_ms(w2_delete.event_sim_time, anchor)
        envelope = render_debezium_message(
            w2_delete, ts_ms, _DEBEZIUM_SOURCE, "widget", None
        )

        assert jsonl_key == {"presentation_id": "W_002"}
        assert envelope["before"] == jsonl_key
        assert envelope["after"] is None

    def test_after_image_identity_entry_rekeyed(self, tmp_path: Path) -> None:
        """The after-image's leading record_id entry is renamed to
        'presentation_id' carrying the record's own elected value."""
        events = self._events(tmp_path)
        create = _events_by_op(events, "w1")["c"]
        assert create.after is not None
        assert list(create.after.keys())[0] == "presentation_id"
        assert create.after["presentation_id"] == "W_001"

    def test_elected_presentation_id_published_exactly_once(
        self, tmp_path: Path
    ) -> None:
        """The elected presentation_id publishes as the one identity entry —
        no duplicate column, no separate raw entry alongside it."""
        events = self._events(tmp_path)
        create = _events_by_op(events, "w1")["c"]
        assert create.after is not None
        assert list(create.after.keys()) == ["presentation_id", "status"]

    def test_rename_addresses_the_elected_presentation_id_surface(
        self, tmp_path: Path
    ) -> None:
        """`rename: {presentation_id: id}` retargets the elected identity
        entry's wire name at every render site (key map, after-image); the
        elected value is unchanged."""
        events = self._events(tmp_path, rename={"presentation_id": "id"})
        by_op = _events_by_op(events, "w1")

        create = by_op["c"]
        assert create.key_column == "id"
        assert create.key_value == "W_001"
        assert create.after is not None
        assert list(create.after.keys()) == ["id", "status"]
        assert create.after["id"] == "W_001"

        jsonl_key = render_jsonl_object(create, "entity")["key"]
        assert jsonl_key == {"id": "W_001"}

    def test_debezium_value_schema_follows_elect_after_image_columns(
        self, tmp_path: Path
    ) -> None:
        """schemas_enable's after schema field list equals
        elect_after_image_columns' output — the declared schema and the
        rendered after-image are the same list by construction."""
        emit_dir = build_election_emit(tmp_path, presentation_keys=FULL_REGISTRY)
        config = _kind_config(
            "widgets",
            "widget",
            ["status"],
            keys={"widget": "presentation_id"},
            debezium=DebeziumConfig(source=_DEBEZIUM_SOURCE, schemas_enable=True),
        )
        anchor = EffectiveAnchor(
            start_instant=datetime(2026, 1, 1, tzinfo=timezone.utc),
            timezone=ZoneInfo("UTC"),
        )
        out = tmp_path / "out"
        out.mkdir()
        with open_emit(emit_dir) as emit:
            stream_export(
                emit,
                config,
                fmt="debezium",
                sink="file",
                out=out,
                anchor=anchor,
                notice_sink=discard_notice_sink,
            )

        lines = (out / "widgets.jsonl").read_text(encoding="utf-8").splitlines()
        msg = json.loads(lines[0])
        after_field = next(f for f in msg["schema"]["fields"] if f["field"] == "after")
        after_columns = [f["field"] for f in after_field["fields"]]
        assert after_columns == ["presentation_id", "status"]
        assert list(msg["payload"]["after"].keys()) == after_columns


# ---------------------------------------------------------------------------
# record_index election: integer values, surrogate ships verbatim
# ---------------------------------------------------------------------------


class TestRecordIndexElection:
    """`keys: {widget: record_index}` renders integer values; the kind's
    own presentation_id column never rides the after-image — it is not the
    elected surface."""

    def _events(
        self, tmp_path: Path, rename: dict[str, str] | None = None
    ) -> list[StreamEvent]:
        emit_dir = build_election_emit(tmp_path, presentation_keys=FULL_REGISTRY)
        config = StreamConfig(
            content="state-changes",
            streams=[
                KindStream(
                    name="widgets",
                    kind="widget",
                    properties=["status"],
                    rename=rename,
                )
            ],
            keys={"widget": "record_index"},
        )
        with open_emit(emit_dir) as emit:
            return list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

    def test_key_value_is_integer_record_index(self, tmp_path: Path) -> None:
        """The elected key value is the record_index, as an integer."""
        events = self._events(tmp_path)
        w1_create = _events_by_op(events, "w1")["c"]
        w2_create = _events_by_op(events, "w2")["c"]
        assert w1_create.key_column == "record_index"
        assert w1_create.key_value == 0
        assert w2_create.key_value == 1

    def test_unelected_surrogate_never_rides_the_after_image(
        self, tmp_path: Path
    ) -> None:
        """presentation_id does not appear in the after-image under a
        record_index election, even though the kind mints one."""
        events = self._events(tmp_path)
        create = _events_by_op(events, "w1")["c"]
        assert create.after is not None
        assert list(create.after.keys()) == ["record_index", "status"]
        assert create.after["record_index"] == 0

    def test_debezium_value_schema_follows_elect_after_image_columns(
        self, tmp_path: Path
    ) -> None:
        """schemas_enable's after schema field list equals
        elect_after_image_columns' output under a record_index election too —
        the declared schema and the rendered after-image stay the same list
        by construction (the non-'presentation_id' return path)."""
        emit_dir = build_election_emit(tmp_path, presentation_keys=FULL_REGISTRY)
        config = _kind_config(
            "widgets",
            "widget",
            ["status"],
            keys={"widget": "record_index"},
            debezium=DebeziumConfig(source=_DEBEZIUM_SOURCE, schemas_enable=True),
        )
        anchor = EffectiveAnchor(
            start_instant=datetime(2026, 1, 1, tzinfo=timezone.utc),
            timezone=ZoneInfo("UTC"),
        )
        out = tmp_path / "out"
        out.mkdir()
        with open_emit(emit_dir) as emit:
            stream_export(
                emit,
                config,
                fmt="debezium",
                sink="file",
                out=out,
                anchor=anchor,
                notice_sink=discard_notice_sink,
            )

        lines = (out / "widgets.jsonl").read_text(encoding="utf-8").splitlines()
        msg = json.loads(lines[0])
        after_field = next(f for f in msg["schema"]["fields"] if f["field"] == "after")
        after_columns = [f["field"] for f in after_field["fields"]]
        assert after_columns == ["record_index", "status"]
        assert list(msg["payload"]["after"].keys()) == after_columns


# ---------------------------------------------------------------------------
# rename addresses the elected surface
# ---------------------------------------------------------------------------


class TestRenameAddressesElectedSurface:
    """`rename: {record_index: id}` under a `record_index` election retargets
    the elected identity entry's wire name at every render site — message
    key map, after-image entry, Debezium `d` before-image, and Debezium
    value schema — while every rendered value is identical to the unrenamed
    run (presentation invariance)."""

    def _run(
        self, tmp_path: Path, rename: dict[str, str] | None
    ) -> tuple[list[StreamEvent], Path]:
        emit_root = tmp_path / f"emit_{rename is not None}"
        emit_root.mkdir()
        emit_dir = build_election_emit(emit_root, presentation_keys=FULL_REGISTRY)
        config = StreamConfig(
            content="state-changes",
            streams=[
                KindStream(
                    name="widgets",
                    kind="widget",
                    properties=["status"],
                    rename=rename,
                )
            ],
            keys={"widget": "record_index"},
            debezium=DebeziumConfig(source=_DEBEZIUM_SOURCE, schemas_enable=True),
        )
        anchor = EffectiveAnchor(
            start_instant=datetime(2026, 1, 1, tzinfo=timezone.utc),
            timezone=ZoneInfo("UTC"),
        )
        out = tmp_path / f"out_{rename is not None}"
        out.mkdir()
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )
            stream_export(
                emit,
                config,
                fmt="debezium",
                sink="file",
                out=out,
                anchor=anchor,
                notice_sink=discard_notice_sink,
            )
        return events, out

    def test_key_map_after_image_and_debezium_carry_the_renamed_key(
        self, tmp_path: Path
    ) -> None:
        """The key map, after-image entry, Debezium 'd' before-image, and
        Debezium value schema all carry 'id'; values match the unrenamed
        run."""
        renamed_events, renamed_out = self._run(tmp_path, {"record_index": "id"})
        default_events, _ = self._run(tmp_path, None)

        renamed_create = _events_by_op(renamed_events, "w1")["c"]
        default_create = _events_by_op(default_events, "w1")["c"]

        assert renamed_create.key_column == "id"
        assert renamed_create.key_value == default_create.key_value
        assert renamed_create.after is not None
        assert list(renamed_create.after.keys()) == ["id", "status"]
        assert renamed_create.after["id"] == default_create.after["record_index"]
        assert renamed_create.after["status"] == default_create.after["status"]

        jsonl_key = render_jsonl_object(renamed_create, "entity")["key"]
        assert jsonl_key == {"id": renamed_create.key_value}

        w2_delete = _events_by_op(renamed_events, "w2")["d"]
        lines = (renamed_out / "widgets.jsonl").read_text(encoding="utf-8").splitlines()
        delete_msg = next(
            json.loads(line)
            for line in lines
            if json.loads(line)["payload"]["op"] == "d"
        )
        assert delete_msg["payload"]["before"] == {"id": w2_delete.key_value}

        create_msg = next(
            json.loads(line)
            for line in lines
            if json.loads(line)["payload"]["op"] == "c"
        )
        after_field = next(
            f for f in create_msg["schema"]["fields"] if f["field"] == "after"
        )
        after_columns = [f["field"] for f in after_field["fields"]]
        assert after_columns == ["id", "status"]


# ---------------------------------------------------------------------------
# Reference translation: prop__ entries render the target's elected surface
# ---------------------------------------------------------------------------


class TestReferenceEdgeTranslation:
    """A kind-shaped stream's reference-valued property translates through
    its target kind's own elected surface."""

    def test_reference_renders_target_presentation_id(self, tmp_path: Path) -> None:
        """gadget.target_id renders widget's elected presentation_id."""
        emit_dir = build_election_emit(tmp_path, presentation_keys=FULL_REGISTRY)
        config = _kind_config(
            "gadgets", "gadget", ["target_id"], keys={"widget": "presentation_id"}
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        by_id = {e.record_id: e for e in events}
        assert by_id["g1"].after is not None
        assert by_id["g1"].after["target_id"] == "W_001"
        assert by_id["g2"].after["target_id"] == "W_002"
        # gadget itself elects no surface — its own message key is unaffected.
        assert by_id["g1"].key_column == "record_id"

    def test_reference_renders_target_record_index(self, tmp_path: Path) -> None:
        """gadget.target_id renders widget's elected record_index as an integer."""
        emit_dir = build_election_emit(tmp_path, presentation_keys=FULL_REGISTRY)
        config = _kind_config(
            "gadgets", "gadget", ["target_id"], keys={"widget": "record_index"}
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        by_id = {e.record_id: e for e in events}
        assert by_id["g1"].after["target_id"] == 0
        assert by_id["g2"].after["target_id"] == 1


# ---------------------------------------------------------------------------
# Membership: owner re-key + member-field translation, format parity
# ---------------------------------------------------------------------------


class TestMembershipOwnerRekeyAndMemberFieldTranslation:
    """The owner's elected identity re-keys the after-image; a reference
    member field translates through its member row's own kind's surface;
    the owner re-key is identical whether the stream carries elem__ (scalar)
    or member__ (reference) fields."""

    def _events(self, tmp_path: Path) -> list[StreamEvent]:
        emit_dir = build_election_emit(tmp_path, presentation_keys=FULL_REGISTRY)
        config = _membership_config(
            [
                MembershipStream(
                    name="holders_priority",
                    membership=MembershipRef(
                        kind="person", property="capacity__holders"
                    ),
                    fields=["priority"],
                ),
                MembershipStream(
                    name="holders_subject",
                    membership=MembershipRef(
                        kind="person", property="capacity__holders"
                    ),
                    fields=["subject"],
                ),
            ],
            keys={"person": "presentation_id", "pet": "record_index"},
        )
        with open_emit(emit_dir) as emit:
            return list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

    def test_member_reference_field_translates_to_member_kind_surface(
        self, tmp_path: Path
    ) -> None:
        """subject_id renders pet's elected record_index as an integer;
        subject_kind ships verbatim."""
        events = self._events(tmp_path)
        subject_join = next(
            e for e in events if e.topic == "holders_subject" and e.op == "join"
        )
        assert subject_join.after is not None
        assert subject_join.after["subject_kind"] == "pet"
        assert subject_join.after["subject_id"] == 0

    def test_owner_rekeys_identically_under_elem_and_member_field_formats(
        self, tmp_path: Path
    ) -> None:
        """The owner's elected 'presentation_id' entry is the same value on
        both the elem__ scalar-only stream and the member__ reference-only
        stream (element-field format parity)."""
        events = self._events(tmp_path)
        priority_join = next(
            e for e in events if e.topic == "holders_priority" and e.op == "join"
        )
        subject_join = next(
            e for e in events if e.topic == "holders_subject" and e.op == "join"
        )
        assert priority_join.after is not None
        assert subject_join.after is not None
        assert priority_join.after["presentation_id"] == "P_001"
        assert subject_join.after["presentation_id"] == "P_001"
        assert priority_join.key_column == "presentation_id"
        assert subject_join.key_column == "presentation_id"
        assert priority_join.key_value == subject_join.key_value == "P_001"


class TestMembershipOwnerRenameAddressesElectedSurface:
    """A membership stream's owner identity entry re-keys the same way a
    kind stream's does: `rename` may retarget the elected owner surface's
    own contract column name, at the key map, after-image, Debezium `d`
    before-image, and Debezium value schema alike."""

    def test_owner_rekey_at_every_render_site(self, tmp_path: Path) -> None:
        emit_dir = build_election_emit(tmp_path, presentation_keys=FULL_REGISTRY)
        config = StreamConfig(
            content="membership-events",
            streams=[
                MembershipStream(
                    name="holders_priority",
                    membership=MembershipRef(
                        kind="person", property="capacity__holders"
                    ),
                    fields=["priority"],
                    rename={"presentation_id": "person_id"},
                )
            ],
            keys={"person": "presentation_id"},
            debezium=DebeziumConfig(source=_DEBEZIUM_SOURCE, schemas_enable=True),
        )
        anchor = EffectiveAnchor(
            start_instant=datetime(2026, 1, 1, tzinfo=timezone.utc),
            timezone=ZoneInfo("UTC"),
        )
        out = tmp_path / "out"
        out.mkdir()
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )
            stream_export(
                emit,
                config,
                fmt="debezium",
                sink="file",
                out=out,
                anchor=anchor,
                notice_sink=discard_notice_sink,
            )

        join = next(e for e in events if e.op == "join")
        assert join.key_column == "person_id"
        assert join.key_value == "P_001"
        assert join.after is not None
        assert join.after["person_id"] == "P_001"

        jsonl_key = render_jsonl_object(join, "entity")["key"]
        assert jsonl_key == {"person_id": "P_001"}

        lines = (
            (out / "holders_priority.jsonl").read_text(encoding="utf-8").splitlines()
        )
        msg = json.loads(lines[0])
        after_field = next(f for f in msg["schema"]["fields"] if f["field"] == "after")
        after_columns = [f["field"] for f in after_field["fields"]]
        assert after_columns == ["event", "person_id", "join_index", "priority"]
        assert list(msg["payload"]["after"].keys()) == after_columns


# ---------------------------------------------------------------------------
# Gates
# ---------------------------------------------------------------------------


class TestGates:
    """Static gates fail before any fold runs."""

    def test_unknown_kind_raises_election_kind_unknown(self, tmp_path: Path) -> None:
        """A `keys` entry naming no declared records kind fails ElectionKindUnknown."""
        emit_dir = build_election_emit(tmp_path, presentation_keys=FULL_REGISTRY)
        config = _kind_config(
            "widgets", "widget", [], keys={"phantom_kind": "record_id"}
        )
        with open_emit(emit_dir) as emit:
            with pytest.raises(ElectionKindUnknown):
                list(
                    iter_stream_events(
                        emit, config, None, notice_sink=discard_notice_sink
                    )
                )

    def test_undeclared_registry_raises_election_presentation_undeclared(
        self, tmp_path: Path
    ) -> None:
        """A presentation_id election over a kind with no registry
        entry fails ElectionPresentationUndeclared."""
        emit_dir = build_election_emit(tmp_path, presentation_keys=FULL_REGISTRY)
        config = _kind_config(
            "widgets", "widget", [], keys={"gadget": "presentation_id"}
        )
        with open_emit(emit_dir) as emit:
            with pytest.raises(ElectionPresentationUndeclared):
                list(
                    iter_stream_events(
                        emit, config, None, notice_sink=discard_notice_sink
                    )
                )


# ---------------------------------------------------------------------------
# The elected-key uniqueness guard
# ---------------------------------------------------------------------------


class TestElectedKeyDuplicateGuard:
    """A duplicated/mutated presentation_id emit fails ElectedKeyDuplicate."""

    @pytest.mark.nonconformant_emit(
        checks={"C25"},
        reason="w1b repeating w1's W_001 is the guard's subject",
    )
    def test_duplicated_presentation_id_raises(self, tmp_path: Path) -> None:
        emit_dir = build_election_emit(
            tmp_path,
            presentation_keys=FULL_REGISTRY,
            duplicate_widget_presentation_id=True,
        )
        config = _kind_config(
            "widgets", "widget", ["status"], keys={"widget": "presentation_id"}
        )
        with open_emit(emit_dir) as emit:
            with pytest.raises(ElectedKeyDuplicate):
                list(
                    iter_stream_events(
                        emit, config, None, notice_sink=discard_notice_sink
                    )
                )


# ---------------------------------------------------------------------------
# Ordering: election never re-sorts
# ---------------------------------------------------------------------------


class TestOrderingInvariance:
    """seq and inter-stream interleave are identical with and without `keys`
    — only key_column/key_value/after change."""

    def test_seq_and_interleave_unchanged_by_election(self, tmp_path: Path) -> None:
        emit_dir = build_election_emit(tmp_path, presentation_keys=FULL_REGISTRY)
        no_keys_config = StreamConfig(
            content="state-changes",
            streams=[
                KindStream(name="widgets", kind="widget", properties=["status"]),
                KindStream(name="gadgets", kind="gadget", properties=["target_id"]),
            ],
        )
        elected_config = StreamConfig(
            content="state-changes",
            streams=[
                KindStream(name="widgets", kind="widget", properties=["status"]),
                KindStream(name="gadgets", kind="gadget", properties=["target_id"]),
            ],
            keys={"widget": "presentation_id"},
        )

        with open_emit(emit_dir) as emit:
            plain_events = list(
                iter_stream_events(
                    emit, no_keys_config, None, notice_sink=discard_notice_sink
                )
            )
        with open_emit(emit_dir) as emit:
            elected_events = list(
                iter_stream_events(
                    emit, elected_config, None, notice_sink=discard_notice_sink
                )
            )

        plain_order = [(e.seq, e.topic, e.record_id, e.op) for e in plain_events]
        elected_order = [(e.seq, e.topic, e.record_id, e.op) for e in elected_events]
        assert plain_order == elected_order


# ---------------------------------------------------------------------------
# Key map never schema-wrapped under schemas_enable
# ---------------------------------------------------------------------------


class TestNeverSchemaWrapped:
    """The elected key never appears schema-wrapped: the Debezium envelope
    (even wrapped {schema, payload}) carries the key only inside `before` on
    a delete, and the Kafka message key (`encode_pinned({key_column:
    key_value})`, per kafka_sink.write_kafka_stream's docstring contract) is
    always the bare one-entry dict, independent of schemas_enable."""

    def test_wrapped_envelope_never_carries_a_top_level_key_field(
        self, tmp_path: Path
    ) -> None:
        """A schema-wrapped 'u' envelope has no top-level 'key' entry."""
        emit_dir = build_election_emit(tmp_path, presentation_keys=FULL_REGISTRY)
        config = _kind_config(
            "widgets", "widget", ["status"], keys={"widget": "presentation_id"}
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )
        update = _events_by_op(events, "w1")["u"]

        anchor = make_anchor()
        ts_ms = rebased_epoch_ms(update.event_sim_time, anchor)
        schema = build_debezium_value_schema(
            "widget",
            [("presentation_id", "string"), ("prop__status", "string")],
            "fabulexa",
            "postgresql",
        )
        wrapped = render_debezium_message(
            update, ts_ms, _DEBEZIUM_SOURCE, "widget", schema
        )
        assert set(wrapped.keys()) == {"schema", "payload"}
        assert "key" not in wrapped
        assert "key" not in wrapped["payload"]  # type: ignore[operator]

    def test_kafka_message_key_is_bare_regardless_of_schemas_enable(
        self, tmp_path: Path
    ) -> None:
        """The kafka_sink key formula is a bare {key_column: key_value} dict —
        never {schema, payload} — whether or not the value carries a schema."""
        emit_dir = build_election_emit(tmp_path, presentation_keys=FULL_REGISTRY)
        config = _kind_config(
            "widgets", "widget", ["status"], keys={"widget": "presentation_id"}
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )
        update = _events_by_op(events, "w1")["u"]

        key_bytes = encode_pinned({update.key_column: update.key_value}).encode("utf-8")
        key_obj = json.loads(key_bytes)
        assert key_obj == {"presentation_id": "W_001"}
        assert "schema" not in key_obj
        assert "payload" not in key_obj


# ---------------------------------------------------------------------------
# Multi-surface `identity` publication
# ---------------------------------------------------------------------------


class TestMultiSurfaceIdentityPublication:
    """`identity: [record_index, presentation_id]` publishes both surfaces
    under their (possibly renamed) wire names, in sidecar column order
    (record_id, presentation_id, record_index) regardless of declaration
    order; only the elected surface ever reaches the message key."""

    def _events(self, tmp_path: Path) -> list[StreamEvent]:
        emit_dir = build_election_emit(tmp_path, presentation_keys=FULL_REGISTRY)
        config = StreamConfig(
            content="state-changes",
            streams=[
                KindStream(
                    name="widgets",
                    kind="widget",
                    properties=["status"],
                    identity=["record_index", "presentation_id"],
                    rename={"record_index": "id", "presentation_id": "nhs_number"},
                )
            ],
            keys={"widget": "presentation_id"},
        )
        with open_emit(emit_dir) as emit:
            return list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

    def test_after_image_carries_both_surfaces_under_renamed_wire_names(
        self, tmp_path: Path
    ) -> None:
        """Sidecar order: presentation_id (as nhs_number) before record_index
        (as id) — the declared `[record_index, presentation_id]` order is
        discarded."""
        events = self._events(tmp_path)
        create = _events_by_op(events, "w1")["c"]
        assert create.after is not None
        assert list(create.after.keys()) == ["nhs_number", "id", "status"]
        assert create.after["nhs_number"] == "W_001"
        assert create.after["id"] == 0

    def test_message_key_carries_only_the_elected_surface(self, tmp_path: Path) -> None:
        """Even though both surfaces publish, the key map carries the
        elected (presentation_id / nhs_number) entry alone — the non-elected
        published surface never reaches the message key."""
        events = self._events(tmp_path)
        create = _events_by_op(events, "w1")["c"]
        assert create.key_column == "nhs_number"
        assert create.key_value == "W_001"
        jsonl_key = render_jsonl_object(create, "entity")["key"]
        assert jsonl_key == {"nhs_number": "W_001"}


class TestElectedKeyDuplicateOnPublishedNonElectedSurface:
    """The render-time uniqueness guard ranges over every published surface,
    not only the elected one: a duplicated presentation_id fails even when
    record_index is elected — the surface's own failure, not the
    election's."""

    @pytest.mark.nonconformant_emit(
        checks={"C25"},
        reason="w1b repeating w1's W_001 is the guard's subject",
    )
    def test_duplicated_presentation_id_raises_under_record_index_election(
        self, tmp_path: Path
    ) -> None:
        emit_dir = build_election_emit(
            tmp_path,
            presentation_keys=FULL_REGISTRY,
            duplicate_widget_presentation_id=True,
        )
        config = StreamConfig(
            content="state-changes",
            streams=[
                KindStream(
                    name="widgets",
                    kind="widget",
                    properties=["status"],
                    identity=["record_index", "presentation_id"],
                )
            ],
            keys={"widget": "record_index"},
        )
        with open_emit(emit_dir) as emit:
            with pytest.raises(ElectedKeyDuplicate, match="presentation_id"):
                list(
                    iter_stream_events(
                        emit, config, None, notice_sink=discard_notice_sink
                    )
                )


# ---------------------------------------------------------------------------
# Membership owner: multi-surface projection ahead of element fields
# ---------------------------------------------------------------------------


class TestMembershipOwnerMultiSurfaceProjection:
    """A membership stream's owner projection admits the same three
    surfaces, resolved against the owner's election, rendered ahead of the
    selected element fields (after Debezium's leading 'event' column)."""

    def test_owner_identity_projection_ahead_of_element_fields(
        self, tmp_path: Path
    ) -> None:
        emit_dir = build_election_emit(tmp_path, presentation_keys=FULL_REGISTRY)
        config = StreamConfig(
            content="membership-events",
            streams=[
                MembershipStream(
                    name="holders_priority",
                    membership=MembershipRef(
                        kind="person", property="capacity__holders"
                    ),
                    fields=["priority"],
                    identity=["record_id", "record_index", "presentation_id"],
                )
            ],
            keys={"person": "presentation_id"},
            debezium=DebeziumConfig(source=_DEBEZIUM_SOURCE, schemas_enable=True),
        )
        anchor = EffectiveAnchor(
            start_instant=datetime(2026, 1, 1, tzinfo=timezone.utc),
            timezone=ZoneInfo("UTC"),
        )
        out = tmp_path / "out"
        out.mkdir()
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )
            stream_export(
                emit,
                config,
                fmt="debezium",
                sink="file",
                out=out,
                anchor=anchor,
                notice_sink=discard_notice_sink,
            )

        join = next(e for e in events if e.op == "join")
        assert join.after is not None
        assert list(join.after.keys()) == [
            "record_id",
            "presentation_id",
            "record_index",
            "join_index",
            "priority",
        ]
        assert join.after["record_id"] == "p1"
        assert join.after["presentation_id"] == "P_001"
        assert join.after["record_index"] == 0
        assert join.key_column == "presentation_id"
        assert join.key_value == "P_001"

        lines = (
            (out / "holders_priority.jsonl").read_text(encoding="utf-8").splitlines()
        )
        msg = json.loads(lines[0])
        after_field = next(f for f in msg["schema"]["fields"] if f["field"] == "after")
        after_columns = [f["field"] for f in after_field["fields"]]
        assert after_columns == [
            "event",
            "record_id",
            "presentation_id",
            "record_index",
            "join_index",
            "priority",
        ]
        assert list(msg["payload"]["after"].keys()) == after_columns
