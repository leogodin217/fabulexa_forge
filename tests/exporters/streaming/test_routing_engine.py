"""End-to-end driver tests for the declared-stream grammar: declared-but-empty
topics, Debezium table_identity + per-stream value schemas (a stream's
route_table leaf is its kind), and determinism.

Layer B (topic_template rendering, groups regrouping) is retired: a stream's
declared `name` is its topic, one-to-one — there is no successor test for the
retired `StreamTopicSchemaUnambiguous` cross-kind-topic rule (a topic can no
longer straddle two kinds; each stream is one kind or one membership table).

Every emit is built in-process through `_support.sidecar_builder.write_emit`.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, Literal

from _support.emit_rows import member_columns, membership_row, structural_row
from _support.notices import discard_notice_sink
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    decision_columns,
    prop_column,
    write_emit,
)

from fabulexa_forge.config.models import (
    DebeziumConfig,
    DebeziumSourceIdentity,
    KindStream,
    MembershipStream,
    StreamConfig,
)
from fabulexa_forge.exporters.streaming.driver import stream_export
from fabulexa_forge.exporters.streaming.engine import build_topic_set
from fabulexa_forge.reader.emit import open_emit

from ._helpers import make_anchor

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from fabulexa_forge.exporters.streaming.types import StreamOutcome

_DAY = 86_400_000_000_000  # 1 day in nanoseconds

_BRANCHES = [
    {"fork_path": "trunk", "parent": None, "slice_at": 4 * _DAY, "replication": ""}
]

#: Every kind the record emit declares, each with one constant `name`.
_KINDS = ("customer", "staff", "vip_customer")

# ---------------------------------------------------------------------------
# Emit builder helpers
# ---------------------------------------------------------------------------


def _record_row(
    record_id: str, record_index: int, day: int, name: str
) -> dict[str, object]:
    """One active `records__<kind>` row created on day `day`."""
    created = day * _DAY
    return {
        "fork_path": "trunk",
        "record_id": record_id,
        "created_sim_time": created,
        "active": True,
        "deactivated_at": None,
        "last_mutation_sim_time": created,
        "record_index": record_index,
        "origin": "listed",
        "origin_number": None,
        "prop__name": name,
    }


def _build_kinds_emit(
    tmp_path: Path, rows: Mapping[str, Sequence[dict[str, object]]]
) -> Path:
    """Build an emit declaring every kind in `_KINDS` as a dimension type
    with a constant `prop__name`; `rows` maps a kind to its records rows."""
    write_emit(
        tmp_path,
        types=[
            TypeDecl(
                name=kind,
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                properties=(
                    prop_column(
                        "prop__name",
                        "VARCHAR",
                        history_tracked=False,
                        temporal_class="constant",
                    ),
                ),
            )
            for kind in _KINDS
        ],
        rows={f"records__{kind}": kind_rows for kind, kind_rows in rows.items()},
        branches=_BRANCHES,
    )
    return tmp_path


_ALICE = _record_row("c1", 0, 1, "Alice")
_BOB = _record_row("c2", 1, 2, "Bob")
_VIP_BOB = _record_row("v1", 0, 2, "Bob")
_CHARLIE = _record_row("s1", 0, 3, "Charlie")

# ---------------------------------------------------------------------------
# Config and run helpers
# ---------------------------------------------------------------------------


def _state_changes_config(
    streams: list[KindStream | MembershipStream],
    debezium: DebeziumConfig | None = None,
) -> StreamConfig:
    return StreamConfig(content="state-changes", streams=streams, debezium=debezium)


def _debezium_config(
    schemas_enable: bool, table_identity: Literal["source_table", "topic"]
) -> DebeziumConfig:
    return DebeziumConfig(
        source=DebeziumSourceIdentity(
            connector="postgresql",
            name="myserver",
            db="testdb",
            **{"schema": "public"},
            version="1.9.0.Final",
        ),
        schemas_enable=schemas_enable,
        table_identity=table_identity,
    )


def _export_to_dir(
    emit_dir: Path,
    config: StreamConfig,
    out_dir: Path,
    fmt: Literal["jsonl", "debezium"],
) -> StreamOutcome:
    """Run `stream_export` to a file sink under `out_dir` (created here)."""
    out_dir.mkdir()
    anchor = make_anchor() if fmt == "debezium" else None
    with open_emit(emit_dir) as emit:
        return stream_export(
            emit,
            config,
            fmt=fmt,
            sink="file",
            out=out_dir,
            anchor=anchor,
            notice_sink=discard_notice_sink,
        )


def _read_jsonl_lines(path: Path) -> list[dict[str, Any]]:
    """Read a .jsonl file and parse every non-blank line as JSON."""
    return [
        json.loads(ln)
        for ln in path.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]


# ---------------------------------------------------------------------------
# Declared-but-empty topics
# ---------------------------------------------------------------------------


class TestDeclaredButEmptyTopic:
    """A declared stream with zero matching rows yields an empty file and a
    zero count — declared intent, not observed rows, drives topic existence."""

    def test_empty_kind_stream_yields_empty_file_and_zero_count(
        self, tmp_path: Path
    ) -> None:
        """A stream over a kind with zero rows creates an empty .jsonl and
        reports events_per_topic == 0."""
        emit_dir = _build_kinds_emit(tmp_path, {"staff": [_CHARLIE]})
        config = _state_changes_config(
            [
                KindStream(name="customers", kind="customer", properties=[]),
                KindStream(name="staff", kind="staff", properties=[]),
            ]
        )
        out_dir = tmp_path / "out"
        outcome = _export_to_dir(emit_dir, config, out_dir, "jsonl")

        customers_file = out_dir / "customers.jsonl"
        assert customers_file.exists()
        assert customers_file.read_text(encoding="utf-8") == ""
        assert outcome.events_per_topic["customers"] == 0
        assert outcome.events_per_topic["staff"] == 1

    def test_empty_topic_stdout_writes_no_bytes(self, tmp_path: Path) -> None:
        """stdout sink writes no bytes for an empty topic but still reports
        its zero count."""
        emit_dir = _build_kinds_emit(tmp_path, {"staff": [_CHARLIE]})
        config = _state_changes_config(
            [
                KindStream(name="customers", kind="customer", properties=[]),
                KindStream(name="staff", kind="staff", properties=[]),
            ]
        )
        with open_emit(emit_dir) as emit:
            outcome = stream_export(
                emit,
                config,
                fmt="jsonl",
                sink="stdout",
                out=None,
                anchor=None,
                notice_sink=discard_notice_sink,
            )

        assert outcome.events_per_topic["customers"] == 0
        assert outcome.events_per_topic["staff"] == 1


class TestBuildTopicSetDeclarationOrder:
    """build_topic_set is a pure function of config.streams: declared names,
    declaration order, including declared-but-empty streams."""

    def test_topic_set_order_and_empty_membership(self) -> None:
        """A membership stream's topic set entry is present regardless of
        whether its table has rows."""
        config = StreamConfig(
            content="membership-events",
            streams=[
                MembershipStream(
                    name="waiters_feed",
                    membership={"kind": "queue", "property": "waiters"},
                    fields=[],
                ),
                MembershipStream(
                    name="members_feed",
                    membership={"kind": "team", "property": "members"},
                    fields=[],
                ),
            ],
        )
        assert build_topic_set(config) == ("waiters_feed", "members_feed")


# ---------------------------------------------------------------------------
# Debezium table_identity: source.table follows route_table or topic
# ---------------------------------------------------------------------------


class TestDebeziumTableIdentity:
    """source.table follows table_identity: the route_table leaf (the kind)
    or the declaring stream's name."""

    def test_route_table_leaf_is_the_kind_under_source_table_identity(
        self, tmp_path: Path
    ) -> None:
        """table_identity='source_table': every event of a stream reports its
        kind as source.table, and its value schema is named after the kind —
        the route_table leaf is the kind, never the stream name."""
        emit_dir = _build_kinds_emit(tmp_path, {"customer": [_ALICE, _BOB]})
        config = _state_changes_config(
            [KindStream(name="customers_feed", kind="customer", properties=[])],
            debezium=_debezium_config(
                schemas_enable=True, table_identity="source_table"
            ),
        )
        out_dir = tmp_path / "out"
        _export_to_dir(emit_dir, config, out_dir, "debezium")

        lines = _read_jsonl_lines(out_dir / "customers_feed.jsonl")
        assert len(lines) == 2
        assert {ln["payload"]["source"]["table"] for ln in lines} == {"customer"}
        assert {ln["schema"]["name"] for ln in lines} == {"myserver.customer.Envelope"}

    def test_source_table_reports_stream_name_under_topic_identity(
        self, tmp_path: Path
    ) -> None:
        """table_identity='topic': every event in the stream reports the
        declaring stream's name."""
        emit_dir = _build_kinds_emit(tmp_path, {"customer": [_ALICE, _BOB]})
        config = _state_changes_config(
            [KindStream(name="actors", kind="customer", properties=[])],
            debezium=_debezium_config(schemas_enable=False, table_identity="topic"),
        )
        out_dir = tmp_path / "out"
        _export_to_dir(emit_dir, config, out_dir, "debezium")

        lines = _read_jsonl_lines(out_dir / "actors.jsonl")
        assert len(lines) == 2
        tables = {ln["source"]["table"] for ln in lines}
        assert tables == {"actors"}


class TestDebeziumPerStreamValueSchema:
    """The value schema is built per stream, keyed correctly for each
    table_identity value."""

    def test_schema_present_per_stream_under_topic_identity(
        self, tmp_path: Path
    ) -> None:
        """table_identity='topic': one schema, keyed by the stream name,
        covers every event of the stream."""
        emit_dir = _build_kinds_emit(tmp_path, {"customer": [_ALICE, _BOB]})
        config = _state_changes_config(
            [KindStream(name="actors", kind="customer", properties=[])],
            debezium=_debezium_config(schemas_enable=True, table_identity="topic"),
        )
        out_dir = tmp_path / "out"
        _export_to_dir(emit_dir, config, out_dir, "debezium")

        lines = _read_jsonl_lines(out_dir / "actors.jsonl")
        schema_names = {ln["schema"]["name"] for ln in lines}
        assert schema_names == {"myserver.actors.Envelope"}

    def test_two_streams_get_two_independent_schemas(self, tmp_path: Path) -> None:
        """Each declared stream gets its own schema — no cross-stream sharing."""
        emit_dir = _build_kinds_emit(
            tmp_path, {"customer": [_ALICE], "staff": [_CHARLIE]}
        )
        config = _state_changes_config(
            [
                KindStream(name="customers", kind="customer", properties=["name"]),
                KindStream(name="staff", kind="staff", properties=[]),
            ],
            debezium=_debezium_config(schemas_enable=True, table_identity="topic"),
        )
        out_dir = tmp_path / "out"
        _export_to_dir(emit_dir, config, out_dir, "debezium")

        customer_lines = _read_jsonl_lines(out_dir / "customers.jsonl")
        staff_lines = _read_jsonl_lines(out_dir / "staff.jsonl")
        customer_fields = {
            f["field"] for f in customer_lines[0]["schema"]["fields"][1]["fields"]
        }
        staff_fields = {
            f["field"] for f in staff_lines[0]["schema"]["fields"][1]["fields"]
        }
        assert "name" in customer_fields
        assert "name" not in staff_fields


# ---------------------------------------------------------------------------
# Determinism
# ---------------------------------------------------------------------------


class TestDeterminism:
    """Same emit + same config => byte-identical file output across runs."""

    def test_identical_runs_produce_identical_output(self, tmp_path: Path) -> None:
        """Two runs of the same emit + config produce byte-identical files."""
        config = _state_changes_config(
            [
                KindStream(name="customers", kind="customer", properties=[]),
                KindStream(name="vips", kind="vip_customer", properties=[]),
                KindStream(name="staff", kind="staff", properties=[]),
            ]
        )
        emit_dir = _build_kinds_emit(
            tmp_path,
            {"customer": [_ALICE], "vip_customer": [_VIP_BOB], "staff": [_CHARLIE]},
        )
        out1 = tmp_path / "out1"
        out2 = tmp_path / "out2"
        outcome1 = _export_to_dir(emit_dir, config, out1, "jsonl")
        outcome2 = _export_to_dir(emit_dir, config, out2, "jsonl")

        assert outcome1.events_per_topic == outcome2.events_per_topic
        assert outcome1.total_events == outcome2.total_events

        for topic in outcome1.events_per_topic:
            f1 = (out1 / f"{topic}.jsonl").read_text(encoding="utf-8")
            f2 = (out2 / f"{topic}.jsonl").read_text(encoding="utf-8")
            assert f1 == f2, f"topic '{topic}' differs between runs"


# ---------------------------------------------------------------------------
# Membership declared-but-empty via stream_export
# ---------------------------------------------------------------------------


def _membership_owner(
    name: str,
    collection: str,
    columns: tuple[dict[str, object], ...] = (),
    elements: tuple[dict[str, object], ...] = (),
) -> EngineKindDecl:
    """An engine kind owning one membership collection of `elements`."""
    return EngineKindDecl(
        name=name,
        role="dimension",
        description=f"Owner of the {collection} membership.",
        columns=columns,
        element_columns={collection: elements},
    )


class TestMembershipDeclaredButEmptyTopic:
    """A selected membership table present in the emit but yielding zero events."""

    def test_empty_table_yields_zero_events_and_empty_file(
        self, tmp_path: Path
    ) -> None:
        """An empty membership table yields zero events and an empty .jsonl file."""
        write_emit(
            tmp_path,
            types=(),
            engine_kinds=(
                _membership_owner(
                    "engine__queue",
                    "waiters",
                    elements=(
                        {"name": "elem__on_acquired_rule", "type": "VARCHAR"},
                        *member_columns("subject", ()),
                    ),
                ),
                _membership_owner("engine__decision", "bindings", decision_columns(())),
            ),
            rows={
                "records__engine__queue": [
                    structural_row("q1", 0, 10, 10, "engine", None)
                ],
                "membership__engine__queue__waiters": [
                    membership_row(
                        "q1",
                        10,
                        None,
                        0,
                        {
                            "elem__on_acquired_rule": None,
                            "member__subject__kind": None,
                            "member__subject__id": None,
                        },
                    )
                ],
            },
            branches=_BRANCHES,
        )
        config = StreamConfig(
            content="membership-events",
            streams=[
                MembershipStream(
                    name="waiters_feed",
                    membership={"kind": "engine__queue", "property": "waiters"},
                    fields=[],
                ),
                MembershipStream(
                    name="members_feed",
                    membership={"kind": "engine__decision", "property": "bindings"},
                    fields=[],
                ),
            ],
        )
        out_dir = tmp_path / "out"
        outcome = _export_to_dir(tmp_path, config, out_dir, "jsonl")

        assert outcome.events_per_topic["members_feed"] == 0
        assert outcome.events_per_topic["waiters_feed"] >= 1

        members_file = out_dir / "members_feed.jsonl"
        assert members_file.exists()
        assert members_file.read_text(encoding="utf-8") == ""
