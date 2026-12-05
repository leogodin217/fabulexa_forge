"""Tests for the any-kind reference pair (claims 19-23 pair half, Decision 4).

An any-kind `prop__<p>` publishes `<p>` then `<p>_kind`, adjacent: the id
rendered per row in the elected surface of the kind its row names, then that
kind through the config-level `kind_labels` (a per-stream `kind_label` stays
envelope-only), in JSONL, Debezium and seek `r` images. Every emit but the
collision builder emit is the spanning fixture (`_support.spanning`), written
through `write_emit` only.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, Literal

import pytest
from _support.notices import discard_notice_sink
from _support.sidecar_builder import (
    Defect,
    any_kind_reference_columns,
    identity_column,
    prop_column,
)
from _support.spanning import write_spanning

from fabulexa_forge.config.models import (
    DebeziumConfig,
    DebeziumSourceIdentity,
    KindStream,
    StreamConfig,
)
from fabulexa_forge.errors import StreamOutputNameCollision, StreamRenameUnresolvable
from fabulexa_forge.exporters.streaming.driver import stream_export
from fabulexa_forge.playback.stream import open_stream_playback
from fabulexa_forge.playback.stream_render import resolve_stream_render
from fabulexa_forge.reader.emit import open_emit

from ._helpers import QUEUE_KIND, collect_events, make_anchor, write_positional_emit

if TYPE_CHECKING:
    from pathlib import Path

    import duckdb

    from fabulexa_forge.config.models import KeySurface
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


@pytest.fixture(scope="module")
def spanning(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The positive spanning fixture, written once for the module."""
    dest = tmp_path_factory.mktemp("spanning")
    write_spanning(dest, None)
    return dest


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
    rename: dict[str, str] | None = None,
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
            )
        ],
        keys=keys,
        kind_labels=kind_labels,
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
    x01's subject as k01's record_index (`"0"`) and x02's as o03's (`"1"`),
    each through the kind its row names."""
    events = collect_events(
        spanning,
        _config(_DECISION, ["subject"], keys=record_index_keys),
        discard_notice_sink,
    )
    afters = _afters_by_record(events)
    assert _pair(afters["x01"], "subject") == ("0", "customer")
    assert _pair(afters["x02"], "subject") == ("1", "order")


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
    """Claim 21: a per-stream `kind_label` sets the envelope `kind` only;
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
    before 40, translated under a `record_index` election (o03 -> `"1"`)."""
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
    assert _pair(q02.after, "head") == ("1", "order")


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
    assert _pair(afters["x01"], "subject") == ("0", "customer")
