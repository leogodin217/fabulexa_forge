"""Tests for streaming's skip of the folds' any-kind kind column (claim 8).

The row-state-events fold carries `ref_kind__<p>` after every selected
any-kind `prop__<p>`; until the streaming port decides that column's
presentation (streaming.md § Output names and `rename`), a stream publishes the id alone — no after-image
key and no Debezium value-schema field derives from `ref_kind__<p>`. Every emit
is the spanning fixture (`_support.spanning`), written through `write_emit`
only.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from _support.notices import discard_notice_sink
from _support.spanning import write_spanning

from fabulexa_forge.config.models import (
    DebeziumConfig,
    DebeziumSourceIdentity,
    KindStream,
    StreamConfig,
)
from fabulexa_forge.exporters.streaming.driver import stream_export
from fabulexa_forge.playback.stream_render import resolve_stream_render
from fabulexa_forge.reader.emit import open_emit

from ._helpers import make_anchor

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(scope="module")
def spanning(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The positive spanning fixture, written once for the module."""
    dest = tmp_path_factory.mktemp("spanning")
    write_spanning(dest, None)
    return dest


def _config(kind: str, properties: list[str]) -> StreamConfig:
    """One kind stream named `stream` over `kind`, with a Debezium block."""
    return StreamConfig(
        content="state-changes",
        streams=[KindStream(name="stream", kind=kind, properties=properties)],
        debezium=DebeziumConfig(
            source=DebeziumSourceIdentity(
                connector="postgresql", name="src", db="d", schema="s", version="1.0"
            )
        ),
    )


def _jsonl_afters(
    emit_dir: Path, out: Path, kind: str, properties: list[str]
) -> list[dict[str, object]]:
    """Every published `after` of a JSONL file-sink stream, in line order."""
    with open_emit(emit_dir) as emit:
        stream_export(
            emit,
            _config(kind, properties),
            "jsonl",
            "file",
            out,
            None,
            discard_notice_sink,
        )
    lines = (out / "stream.jsonl").read_text().splitlines()
    return [json.loads(line)["after"] for line in lines]


def _after_schema_fields(emit_dir: Path, kind: str, properties: list[str]) -> list[str]:
    """The Debezium value schema's `after` struct field names for the stream."""
    with open_emit(emit_dir) as emit:
        render = resolve_stream_render(
            emit,
            _config(kind, properties),
            "debezium",
            make_anchor(),
            discard_notice_sink,
        )
        (schema,) = render.value_schemas().values()
    fields = schema["fields"]
    assert isinstance(fields, list)
    (after,) = [field for field in fields if field["field"] == "after"]
    return [str(field["field"]) for field in after["fields"]]


def test_queue_stream_publishes_head_id_alone(spanning: Path, tmp_path: Path) -> None:
    """Claim 8: the engine__queue stream publishes `head` null, null, o03, k02
    in order, and every `after` carries exactly the identity and the two
    selected properties — no key containing `kind`, none derived from
    ref_kind__head."""
    afters = _jsonl_afters(spanning, tmp_path, "engine__queue", ["head", "courier"])
    assert [after["head"] for after in afters] == [None, None, "o03", "k02"]
    assert not [key for after in afters for key in after if "kind" in key]
    assert {tuple(after) for after in afters} == {("record_id", "courier", "head")}


def test_queue_value_schema_has_no_kind_field(spanning: Path) -> None:
    """Claim 8: the Debezium value schema lists no field derived from
    ref_kind__head."""
    fields = _after_schema_fields(spanning, "engine__queue", ["head", "courier"])
    assert fields == ["record_id", "courier", "head"]


def test_decision_stream_publishes_subject_id_alone(
    spanning: Path, tmp_path: Path
) -> None:
    """Claim 8: the engine__decision stream publishes `subject` k01 then o03
    and no kind key; its value schema has no kind field."""
    afters = _jsonl_afters(spanning, tmp_path, "engine__decision", ["subject"])
    assert [after["subject"] for after in afters] == ["k01", "o03"]
    assert not [key for after in afters for key in after if "kind" in key]
    assert {tuple(after) for after in afters} == {("record_id", "subject")}
    assert _after_schema_fields(spanning, "engine__decision", ["subject"]) == [
        "record_id",
        "subject",
    ]
