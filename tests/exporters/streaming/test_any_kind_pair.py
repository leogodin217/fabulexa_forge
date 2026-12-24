"""Tests for the reference pair (claims 19-23 pair half, Decision 4).

An any-kind `prop__<p>` publishes `<p>` then `<p>_kind`, adjacent: the id
rendered per row in the elected surface of the kind its row names, then that
kind through the config-level `kind_labels` (a per-stream `kind_label` stays
envelope-only), in JSONL, Debezium and seek `r` images. A `PairRename` names
the two fields of an any-kind property or a membership member, or drops the
kind field, through which the id still resolves. Every emit but the
collision builder emit is the spanning fixture (`_support.spanning`), written
through `write_emit` only.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, Literal

import pytest
from _support.notices import (
    RecordingNoticeSink,
    discard_notice_sink,
    sent_as_text_counts,
)
from _support.sidecar_builder import (
    Defect,
    any_kind_reference_columns,
    identity_column,
    prop_column,
)
from _support.spanning import declare_customer_heads, write_spanning

from fabulexa_forge.config.models import (
    DebeziumConfig,
    DebeziumSourceIdentity,
    KindStream,
    MembershipRef,
    MembershipStream,
    PairRename,
    StreamConfig,
)
from fabulexa_forge.errors import (
    StreamKindFieldRequired,
    StreamOutputNameCollision,
    StreamRenameUnresolvable,
)
from fabulexa_forge.exporters.streaming.driver import stream_export
from fabulexa_forge.playback.stream import open_stream_playback
from fabulexa_forge.playback.stream_render import resolve_stream_render
from fabulexa_forge.reader.emit import open_emit

from ._helpers import (
    HOLDERS,
    QUEUE_KIND,
    WAITERS,
    collect_events,
    make_anchor,
    write_positional_emit,
)

if TYPE_CHECKING:
    from pathlib import Path

    import duckdb

    from fabulexa_forge.config.models import KeySurface, PredicateValue
    from fabulexa_forge.exporters.streaming.types import StreamEvent

_DEBEZIUM = DebeziumConfig(
    source=DebeziumSourceIdentity(
        connector="postgresql", name="src", db="d", schema="s", version="1.0"
    )
)

_DECISION = "engine__decision"


def _ghost_x02_subject(conn: duckdb.DuckDBPyConnection) -> None:
    """Rewrite x02's `ref_kind__subject` to `ghost`, a kind with no records table."""
    conn.execute(
        'UPDATE "records__engine__decision" SET "ref_kind__subject" = \'ghost\''
        " WHERE \"record_id\" = 'x02'"
    )


_GHOST_X02_SUBJECT = Defect(name="ghost_x02_subject", database=_ghost_x02_subject)
"""x02's subject names kind `ghost`, which has no records table (a corrupted emit:
`ref_kind__subject` outside the column's `references_kinds`)."""


_CUSTOMER_HEADS = Defect(name="customer_heads", sidecar=declare_customer_heads)
"""`head` declares `customer` alone, while q02's head is order o03 from 20 to 60:
a recorded kind outside the declared one, as a corrupted emit holds."""


@pytest.fixture(scope="module")
def customer_heads(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The spanning fixture with `_CUSTOMER_HEADS`."""
    emit_dir = tmp_path_factory.mktemp("customer_heads")
    write_spanning(emit_dir, _CUSTOMER_HEADS)
    return emit_dir


@pytest.fixture(scope="module")
def record_index_keys(spanning: Path) -> dict[str, KeySurface]:
    """`record_index` elected for every records kind of the spanning fixture."""
    with open_emit(spanning) as emit:
        return dict.fromkeys(emit.sidecar.record_kinds(), "record_index")


def _config(
    kind: str,
    properties: list[str],
    *,
    keys: dict[str, KeySurface] | None = None,
    kind_labels: dict[str, str] | None = None,
    kind_label: str | None = None,
    rename: dict[str, str | PairRename] | None = None,
    where: dict[str, PredicateValue] | None = None,
    only: list[str] | None = None,
) -> StreamConfig:
    """One kind stream named `stream` over `kind`, with a Debezium block."""
    return StreamConfig(
        content="state-changes",
        streams=[
            KindStream(
                name="stream",
                kind=kind,
                properties=properties,
                kind_label=kind_label,
                rename=rename,
                where=where,
                only=only,
            )
        ],
        keys=keys,
        kind_labels=kind_labels,
        debezium=_DEBEZIUM,
    )


def _member_config(
    membership: MembershipRef,
    rename: dict[str, str | PairRename],
    keys: dict[str, KeySurface] | None = None,
    where: dict[str, PredicateValue] | None = None,
) -> StreamConfig:
    """One membership stream named `stream` of the `subject` member, with a
    Debezium block."""
    return StreamConfig(
        content="membership-events",
        streams=[
            MembershipStream(
                name="stream",
                membership=membership,
                fields=["subject"],
                rename=rename,
                where=where,
            )
        ],
        keys=keys,
        debezium=_DEBEZIUM,
    )


def _afters_by_record(events: list[StreamEvent]) -> dict[str, dict[str, object]]:
    """Each record's last published after-image, by record id."""
    return {event.record_id: dict(event.after or {}) for event in events}


def _pair(after: dict[str, object], prop: str) -> tuple[object, object]:
    """The (`<prop>`, `<prop>_kind`) values of one after-image."""
    return after[prop], after[f"{prop}_kind"]


def _file_sink_lines(
    emit_dir: Path, config: StreamConfig, fmt: Literal["jsonl", "debezium"], out: Path
) -> list[dict[str, Any]]:
    """Every line of the `stream` topic a file-sink run writes, parsed."""
    with open_emit(emit_dir) as emit:
        stream_export(
            emit, config, fmt, "file", out, make_anchor(), discard_notice_sink
        )
    lines = (out / "stream.jsonl").read_text().splitlines()
    return [json.loads(line) for line in lines]


def _after_schema_fields(emit_dir: Path, config: StreamConfig) -> list[str]:
    """The Debezium value schema's `after` struct field names for the stream."""
    with open_emit(emit_dir) as emit:
        render = resolve_stream_render(
            emit, config, "debezium", make_anchor(), discard_notice_sink
        )
        (schema,) = render.value_schemas().values()
    fields = schema["fields"]
    assert isinstance(fields, list)
    (after,) = [field for field in fields if field["field"] == "after"]
    return [str(field["field"]) for field in after["fields"]]


def test_decision_jsonl_after_publishes_subject_then_subject_kind(
    spanning: Path, tmp_path: Path
) -> None:
    """Claim 19: the JSONL file sink's after-images carry `subject` then
    `subject_kind`, adjacent, with the row's id and kind."""
    lines = _file_sink_lines(
        spanning, _config(_DECISION, ["subject"]), "jsonl", tmp_path
    )
    afters = [line["after"] for line in lines]
    assert afters == [
        {"record_id": "x01", "subject": "k01", "subject_kind": "customer"},
        {"record_id": "x02", "subject": "o03", "subject_kind": "order"},
    ]
    assert {tuple(after) for after in afters} == {
        ("record_id", "subject", "subject_kind")
    }


def test_decision_debezium_schema_and_values_carry_the_pair(
    spanning: Path, tmp_path: Path
) -> None:
    """Claim 19: the Debezium value schema lists `subject` then `subject_kind`
    (from `resolve_stream_render`), and the file sink's payload `after`
    carries both values."""
    config = _config(_DECISION, ["subject"])
    assert _after_schema_fields(spanning, config) == [
        "record_id",
        "subject",
        "subject_kind",
    ]
    lines = _file_sink_lines(spanning, config, "debezium", tmp_path)
    assert [line["payload"]["after"] for line in lines] == [
        {"record_id": "x01", "subject": "k01", "subject_kind": "customer"},
        {"record_id": "x02", "subject": "o03", "subject_kind": "order"},
    ]


def test_queue_null_head_publishes_both_null(spanning: Path) -> None:
    """Claim 19: q01's `head` is NULL throughout, so every q01 image carries
    `head` and `head_kind` both null, adjacent after `courier`."""
    events = collect_events(
        spanning, _config(QUEUE_KIND, ["courier", "head"]), discard_notice_sink
    )
    q01 = [event.after for event in events if event.record_id == "q01"]
    assert q01 == [
        {"record_id": "q01", "courier": "r01", "head": None, "head_kind": None}
    ]


def test_record_index_election_translates_subject_per_row(
    spanning: Path, record_index_keys: dict[str, KeySurface]
) -> None:
    """Claim 20: under a uniform `record_index` election one stream renders
    x01's subject as k01's record_index (`0`) and x02's as o03's (`1`),
    each through the kind its row names."""
    events = collect_events(
        spanning,
        _config(_DECISION, ["subject"], keys=record_index_keys),
        discard_notice_sink,
    )
    afters = _afters_by_record(events)
    assert _pair(afters["x01"], "subject") == (0, "customer")
    assert _pair(afters["x02"], "subject") == (1, "order")


def test_default_election_publishes_base_subject_ids(spanning: Path) -> None:
    """Claim 20: under the default `record_id` election both subjects are
    the base record ids."""
    events = collect_events(
        spanning, _config(_DECISION, ["subject"]), discard_notice_sink
    )
    afters = _afters_by_record(events)
    assert _pair(afters["x01"], "subject") == ("k01", "customer")
    assert _pair(afters["x02"], "subject") == ("o03", "order")


def test_kind_labels_map_subject_kind(spanning: Path) -> None:
    """Claim 21: `kind_labels: {customer: client}` renders x01's
    `subject_kind` as `client`; x02's unmapped `order` falls through."""
    events = collect_events(
        spanning,
        _config(_DECISION, ["subject"], kind_labels={"customer": "client"}),
        discard_notice_sink,
    )
    afters = _afters_by_record(events)
    assert afters["x01"]["subject_kind"] == "client"
    assert afters["x02"]["subject_kind"] == "order"


def test_per_stream_kind_label_leaves_subject_kind(spanning: Path) -> None:
    """Claim 21: a per-stream `kind_label` sets the envelope entity value only;
    x01's `subject_kind` stays `customer`."""
    events = collect_events(
        spanning,
        _config(_DECISION, ["subject"], kind_label="customer_decision"),
        discard_notice_sink,
    )
    assert {event.kind for event in events} == {"customer_decision"}
    assert _afters_by_record(events)["x01"]["subject_kind"] == "customer"


def test_rename_renames_the_pair(spanning: Path) -> None:
    """Claim 22: `rename: {subject: about}` publishes `about` then
    `about_kind`."""
    events = collect_events(
        spanning,
        _config(_DECISION, ["subject"], rename={"subject": "about"}),
        discard_notice_sink,
    )
    assert _afters_by_record(events)["x01"] == {
        "record_id": "x01",
        "about": "k01",
        "about_kind": "customer",
    }


def test_rename_key_subject_kind_is_unresolvable(spanning: Path) -> None:
    """Claim 22: a `rename` key `subject_kind` names no selected property."""
    with pytest.raises(StreamRenameUnresolvable, match="subject_kind"):
        collect_events(
            spanning,
            _config(_DECISION, ["subject"], rename={"subject_kind": "x"}),
            discard_notice_sink,
        )


def test_author_property_subject_kind_collides_with_the_pair(tmp_path: Path) -> None:
    """Claim 22: on a builder emit (schema-valid; no Defect needed) whose
    engine kind carries a property `subject_kind` beside any-kind `subject`,
    selecting both raises StreamOutputNameCollision."""
    layout: list[dict[str, object]] = [
        identity_column("fork_path", "VARCHAR"),
        identity_column("record_id", "VARCHAR"),
        {"name": "created_sim_time", "type": "BIGINT"},
        {"name": "active", "type": "BOOLEAN"},
        {"name": "deactivated_at", "type": "BIGINT"},
        {"name": "last_mutation_sim_time", "type": "BIGINT"},
        identity_column("record_index", "BIGINT"),
        *any_kind_reference_columns(
            "subject", ("person",), history_tracked=False, temporal_class="constant"
        ),
        prop_column(
            "prop__subject_kind",
            "VARCHAR",
            history_tracked=False,
            temporal_class="constant",
        ),
    ]
    emit_dir = write_positional_emit(tmp_path, records={QUEUE_KIND: (layout, ())})
    with pytest.raises(StreamOutputNameCollision, match="subject_kind"):
        collect_events(
            emit_dir,
            _config(QUEUE_KIND, ["subject", "subject_kind"]),
            discard_notice_sink,
        )


def test_seek_r_image_carries_latest_translated_head_pair(
    spanning: Path, record_index_keys: dict[str, KeySurface]
) -> None:
    """Claim 23 (pair half): `seek` at T = 40 gives q02's `r` image whose
    `head` / `head_kind` equal the pair of q02's latest `c`/`u` image at or
    before 40, translated under a `record_index` election (o03 -> `1`)."""
    config = _config(QUEUE_KIND, ["head"], keys=record_index_keys)
    live = [
        event
        for event in collect_events(spanning, config, discard_notice_sink)
        if event.record_id == "q02" and event.event_sim_time <= 40
    ]
    with open_emit(spanning) as emit:
        head = open_stream_playback(emit, config, make_anchor(), discard_notice_sink)
        (q02,) = [event for event in head.seek(40, 41) if event.record_id == "q02"]
    assert q02.op == "r"
    assert q02.after is not None
    assert live[-1].after is not None
    assert _pair(q02.after, "head") == _pair(live[-1].after, "head")
    assert _pair(q02.after, "head") == (1, "order")


def test_unknown_subject_kind_publishes_verbatim(
    tmp_path: Path, record_index_keys: dict[str, KeySurface]
) -> None:
    """Decision 4: x02's `ref_kind__subject` names `ghost`, a kind with no
    records table; under a `record_index` election x02 publishes `subject`
    as the base id and `subject_kind` verbatim, and nothing raises."""
    write_spanning(tmp_path, _GHOST_X02_SUBJECT)
    events = collect_events(
        tmp_path,
        _config(_DECISION, ["subject"], keys=record_index_keys),
        discard_notice_sink,
    )
    afters = _afters_by_record(events)
    assert _pair(afters["x02"], "subject") == ("o03", "ghost")
    assert _pair(afters["x01"], "subject") == (0, "customer")


def test_pair_rename_names_both_fields(spanning: Path, tmp_path: Path) -> None:
    """`{subject: {id: party, kind: party_type}}` publishes `party` then
    `party_type`, adjacent, in the after-image and the Debezium schema; the kind
    values still go through `kind_labels`."""
    config = _config(
        _DECISION,
        ["subject"],
        kind_labels={"customer": "client"},
        rename={"subject": PairRename(id="party", kind="party_type")},
    )
    assert _after_schema_fields(spanning, config) == [
        "record_id",
        "party",
        "party_type",
    ]
    lines = _file_sink_lines(spanning, config, "debezium", tmp_path)
    afters = [line["payload"]["after"] for line in lines]
    assert afters == [
        {"record_id": "x01", "party": "k01", "party_type": "client"},
        {"record_id": "x02", "party": "o03", "party_type": "order"},
    ]
    assert {tuple(after) for after in afters} == {("record_id", "party", "party_type")}


def test_dropped_kind_field_of_two_kinds_is_refused(spanning: Path) -> None:
    """`subject` may name a customer or an order: the refusal names the stream,
    the reference and both kinds. A `where` that keeps one kind's rows does not
    lift it: the declared kinds decide."""
    rename: dict[str, str | PairRename] = {
        "subject": PairRename(id="party", kind=False)
    }
    for where in (None, {"ref_kind__subject": "customer"}):
        with pytest.raises(
            StreamKindFieldRequired,
            match=r"stream 'stream': .*'subject' may name .*\(customer, order\)",
        ):
            collect_events(
                spanning,
                _config(_DECISION, ["subject"], rename=rename, where=where),
                discard_notice_sink,
            )


def test_dropped_kind_field_still_resolves_the_id(
    customer_heads: Path, record_index_keys: dict[str, KeySurface], tmp_path: Path
) -> None:
    """`{head: {id: next_up, kind: false}}` where `head` declares one kind: the
    after-image and the Debezium schema carry `next_up` alone. k02 streams its
    `record_index`; order o03, of a kind `head` does not declare, streams as its
    raw id and counts in the text notice, under the renamed field."""
    config = _config(
        QUEUE_KIND,
        ["head"],
        keys=record_index_keys,
        kind_labels={"customer": "client"},
        rename={"head": PairRename(id="next_up", kind=False)},
    )
    sink = RecordingNoticeSink()
    events = collect_events(customer_heads, config, sink)

    q02 = [
        (event.event_sim_time, event.after)
        for event in events
        if event.record_id == "q02"
    ]
    assert q02 == [
        (10, {"record_index": 1, "next_up": None}),
        (20, {"record_index": 1, "next_up": "o03"}),
        (60, {"record_index": 1, "next_up": 1}),
    ]
    assert sent_as_text_counts(sink.notices) == [("stream", "next_up", 1)]
    assert _after_schema_fields(customer_heads, config) == ["record_index", "next_up"]
    lines = _file_sink_lines(customer_heads, config, "debezium", tmp_path)
    assert [line["payload"]["after"] for line in lines] == [e.after for e in events]


@pytest.mark.parametrize(
    ("where", "only"),
    [(None, None), ({"prop__courier": "r02"}, None), (None, ["head"])],
    ids=["whole", "where", "only"],
)
def test_dropped_kind_field_changes_nothing_else(
    customer_heads: Path,
    record_index_keys: dict[str, KeySurface],
    where: dict[str, PredicateValue] | None,
    only: list[str] | None,
) -> None:
    """Events, order, `seq`, keys and every other field equal the stream that
    publishes `head_kind`, over the whole tape and in a seek."""
    published, dropped = (
        _config(
            QUEUE_KIND,
            ["courier", "head"],
            keys=record_index_keys,
            rename=rename,
            where=where,
            only=only,
        )
        for rename in (None, {"head": PairRename(id="head", kind=False)})
    )
    seen: list[list[tuple[object, ...]]] = []
    for config in (published, dropped):
        with open_emit(customer_heads) as emit:
            head = open_stream_playback(
                emit, config, make_anchor(), discard_notice_sink
            )
            events = [*head.events(None, None), *head.seek(40, 101)]
        seen.append(
            [
                (
                    event.seq,
                    event.op,
                    event.event_sim_time,
                    event.key_value,
                    {k: v for k, v in (event.after or {}).items() if k != "head_kind"},
                )
                for event in events
            ]
        )
        assert any(event.op == "r" for event in events)
        carries = {"head_kind" in event.after for event in events if event.after}
        assert carries == {config is published}
    assert seen[0] == seen[1]


def test_pair_rename_on_a_member_keeps_its_place(spanning: Path) -> None:
    """A member of two kinds: `{id: party_ref, kind: party_type}` names the pair,
    kind first as the pair stands. At 60 k02 joins, then o03 leaves."""
    config = _member_config(
        MembershipRef(kind=QUEUE_KIND, property=WAITERS),
        {"subject": PairRename(id="party_ref", kind="party_type")},
    )
    events = collect_events(spanning, config, discard_notice_sink)
    assert [list((event.after or {}).items()) for event in events] == [
        [
            ("record_id", "q02"),
            ("join_index", index),
            ("party_type", kind),
            ("party_ref", member),
        ]
        for index, kind, member in (
            (0, "order", "o03"),
            (1, "customer", "k02"),
            (0, "order", "o03"),
        )
    ]


def test_dropped_member_kind_field_still_resolves_the_id(
    spanning: Path, record_index_keys: dict[str, KeySurface]
) -> None:
    """A courier's `subject` declares `order` alone: `{id: order_no, kind: false}`
    publishes the orders' `record_index` (o02 is 2, o01 is 0) and no kind, in the
    schema too, whether or not the stream's `where` reads the kind column."""
    for where in (None, {"member__subject__kind": "order"}):
        config = _member_config(
            MembershipRef(kind="courier", property=HOLDERS),
            {"subject": PairRename(id="order_no", kind=False)},
            record_index_keys,
            where,
        )
        events = collect_events(spanning, config, discard_notice_sink)
        assert [(event.op, event.after) for event in events] == [
            ("join", {"record_index": 0, "join_index": 0, "order_no": 2}),
            ("join", {"record_index": 0, "join_index": 1, "order_no": 0}),
            ("leave", {"record_index": 0, "join_index": 1, "order_no": 0}),
        ]
        assert _after_schema_fields(spanning, config) == [
            "event",
            "record_index",
            "join_index",
            "order_no",
        ]


def test_dropped_member_kind_field_of_two_kinds_is_refused(spanning: Path) -> None:
    """A waiter may be a customer or an order: its kind field stays."""
    config = _member_config(
        MembershipRef(kind=QUEUE_KIND, property=WAITERS),
        {"subject": PairRename(id="party", kind=False)},
    )
    with pytest.raises(
        StreamKindFieldRequired,
        match=r"stream 'stream': .*'subject' may name .*\(customer, order\)",
    ):
        collect_events(spanning, config, discard_notice_sink)
