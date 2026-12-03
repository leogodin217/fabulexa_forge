#!/usr/bin/env python
"""
Demo: the any-kind pair in both folds, and streaming's skip.
Sprint: any-kind-folds-and-trail
Phase: 3

Writes the spanning fixture (tests/_support/spanning.py) and prints q01 and
q02's state-at rows at horizon 40 and at the tape's end, and q02's
row-state-events rows, with prop__head / ref_kind__head; then x01 / x02's
constant subject pair. Streams engine__queue (properties head, courier) to JSONL
and prints its lines and the Debezium value schema's after-field names.
Succeeds on (o03, order) at 40, (k02, customer) at the end, head o03 then k02
in the stream and no ref_kind-derived key anywhere. Exits non-zero otherwise.

Run from the repo root: uv run python
docs/sprints/any-kind-folds-and-trail/demos/phase_3_any_kind_pair.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "tests"))

from _support.notices import discard_notice_sink
from _support.spanning import write_spanning

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import (
    DebeziumConfig,
    DebeziumSourceIdentity,
    KindStream,
    StreamConfig,
)
from fabulexa_forge.derivations.row_state_events import build_row_state_events_sql
from fabulexa_forge.derivations.state_at import (
    build_state_at_end_sql,
    build_state_at_sql,
)
from fabulexa_forge.exporters.streaming.driver import stream_export
from fabulexa_forge.playback.stream_render import resolve_stream_render
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from fabulexa_forge.reader.emit import Emit

FORK_PATH = "trunk"
HEAD = frozenset({"head"})

STREAM_CONFIG = StreamConfig(
    content="state-changes",
    streams=[
        KindStream(name="queue", kind="engine__queue", properties=["head", "courier"])
    ],
    debezium=DebeziumConfig(
        source=DebeziumSourceIdentity(
            connector="postgresql", name="demo", db="d", schema="s", version="1.0"
        )
    ),
)


def _head_pairs(emit: Emit, sql: str) -> dict[str, tuple[object, object]]:
    """record_id -> (prop__head, ref_kind__head) of a state-at relation."""
    rows = emit.query(
        f'SELECT "record_id", "prop__head", "ref_kind__head" FROM ({sql})', ()
    )
    return {str(rid): (value, kind) for rid, value, kind in rows}


def _folds(emit: Emit) -> bool:
    """Print the queue's state-at and row-state-events pairs; check q02's."""
    sidecar = emit.sidecar
    at_40 = _head_pairs(
        emit, build_state_at_sql(sidecar, FORK_PATH, "engine__queue", HEAD, 40)
    )
    at_end = _head_pairs(
        emit, build_state_at_end_sql(sidecar, FORK_PATH, "engine__queue", HEAD)
    )
    for rid in ("q01", "q02"):
        print(f"state-at {rid}: at 40 {at_40[rid]}, at the end {at_end[rid]}")
    events = emit.query(
        'SELECT "event_sim_time", "op", "prop__head", "ref_kind__head" FROM ('
        + build_row_state_events_sql(sidecar, FORK_PATH, "engine__queue", HEAD, HEAD)
        + ") WHERE \"record_id\" = 'q02'",
        (),
    )
    for event in events:
        print(f"row-state-events q02: {event}")
    subject = emit.query(
        'SELECT "record_id", "prop__subject", "ref_kind__subject" FROM ('
        + build_state_at_end_sql(
            sidecar, FORK_PATH, "engine__decision", frozenset({"subject"})
        )
        + ")",
        (),
    )
    for row in subject:
        print(f"constant subject: {row}")
    return (
        at_40["q02"] == ("o03", "order")
        and at_end["q02"] == ("k02", "customer")
        and at_40["q01"] == at_end["q01"] == (None, None)
    )


def _stream(emit: Emit, out: Path) -> bool:
    """Stream engine__queue to JSONL and build its Debezium value schema;
    print both and check head and the absence of any ref_kind key."""
    stream_export(emit, STREAM_CONFIG, "jsonl", "file", out, None, discard_notice_sink)
    lines = (out / "queue.jsonl").read_text().splitlines()
    for line in lines:
        print(f"jsonl: {line}")
    afters = [json.loads(line)["after"] for line in lines]
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    render = resolve_stream_render(
        emit, STREAM_CONFIG, "debezium", anchor, discard_notice_sink
    )
    (schema,) = render.value_schemas().values()
    fields = schema["fields"]
    assert isinstance(fields, list)
    (after_schema,) = [field for field in fields if field["field"] == "after"]
    names = [str(field["field"]) for field in after_schema["fields"]]
    print(f"debezium value schema after-fields: {names}")
    keys = {key for after in afters for key in after} | set(names)
    return [after["head"] for after in afters if after["head"] is not None] == [
        "o03",
        "k02",
    ] and keys == {"record_id", "courier", "head"}


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        emit_dir, out = Path(tmp) / "emit", Path(tmp) / "out"
        emit_dir.mkdir()
        out.mkdir()
        write_spanning(emit_dir, None)
        with open_emit(emit_dir) as emit:
            ok = _folds(emit)
            ok = _stream(emit, out) and ok
    if not ok:
        print("FAILURE: an any-kind pair or the stream's keys disagree")
        return 1
    print(
        "SUCCESS: both folds carry the any-kind pair; the stream publishes the id alone"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
