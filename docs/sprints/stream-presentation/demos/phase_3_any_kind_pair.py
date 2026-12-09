#!/usr/bin/env python
"""
Demo: the any-kind reference pair and engine-written columns.

On the spanning fixture under a `record_index` election of `customer` and
`order` and `kind_labels: {customer: client}`: an `engine__decision` stream
selecting `subject` prints x01's `subject` / `subject_kind` (k01's record_index, the
label `client`) and x02's (o03's record_index, `order`); the Debezium value
schema's `after` field list carries `subject_kind` right after `subject`; a
seek at T = 40 prints q02's `r` image with `head` / `head_kind`; a `customer`
stream prints its engine-written `state__loyalty` / `run__loyalty` payload.

Sprint: stream-presentation
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/stream-presentation/demos/phase_3_any_kind_pair.py
"""

from __future__ import annotations

import sys
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.notices import RecordingNoticeSink  # noqa: E402
from _support.spanning import write_spanning  # noqa: E402

from fabulexa_forge.anchor import EffectiveAnchor  # noqa: E402
from fabulexa_forge.config.loader import load_stream_config  # noqa: E402
from fabulexa_forge.playback.stream import open_stream_playback  # noqa: E402
from fabulexa_forge.playback.stream_render import resolve_stream_render  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

SAMPLE_CONFIG = """
content: state-changes
keys: {customer: record_index, order: record_index}
kind_labels: {customer: client}
streams:
  - name: decisions
    kind: engine__decision
    properties: [subject]
  - name: queues
    kind: engine__queue
    properties: [head]
  - name: customers
    kind: customer
    properties: [state__loyalty, run__loyalty]
debezium:
  source:
    connector: postgresql
    name: demo
    db: shop
    schema: public
    version: "1.0"
"""

EXPECTED_DECISIONS = [
    {"subject": "0", "subject_kind": "client"},
    {"subject": "1", "subject_kind": "order"},
]
EXPECTED_SCHEMA_TAIL = ["subject", "subject_kind"]
EXPECTED_Q02_SEEK = {"head": "1", "head_kind": "order"}
SEEK_AT = 40


def _payload(after: dict[str, object] | None, keys: list[str]) -> dict[str, object]:
    """The named entries of one after-image."""
    assert after is not None
    return {key: after[key] for key in keys}


def main() -> int:
    """Stream, render the schema, seek, and check each against the claim."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        emit_dir = tmp / "emit"
        emit_dir.mkdir()
        write_spanning(emit_dir, None)
        config_path = tmp / "stream.yaml"
        config_path.write_text(SAMPLE_CONFIG, encoding="utf-8")
        config = load_stream_config(config_path)
        anchor = EffectiveAnchor(
            start_instant=datetime(2024, 1, 1, tzinfo=ZoneInfo("UTC")),
            timezone=ZoneInfo("UTC"),
        )

        with open_emit(emit_dir) as emit:
            head = open_stream_playback(emit, config, anchor, RecordingNoticeSink())
            events = list(head.events(None, None))

            decisions = [
                _payload(e.after, ["subject", "subject_kind"])
                for e in events
                if e.topic == "decisions"
            ]
            print("--- decisions (live c images)")
            for line in decisions:
                print(f"  {line}")
            if decisions != EXPECTED_DECISIONS:
                print(f"  FAIL: expected {EXPECTED_DECISIONS}")
                ok = False

            render = resolve_stream_render(
                emit, config, "debezium", anchor, RecordingNoticeSink()
            )
            for schema in render.value_schemas().values():
                fields = schema["fields"]
                assert isinstance(fields, list)
                (after_struct,) = [f for f in fields if f["field"] == "after"]
                names = [str(f["field"]) for f in after_struct["fields"]]
                print(f"--- debezium value schema after fields: {names}")
                if "subject" in names and names[-2:] != EXPECTED_SCHEMA_TAIL:
                    print(f"  FAIL: expected {EXPECTED_SCHEMA_TAIL} adjacent")
                    ok = False

            snapshot = [
                e
                for e in head.seek(SEEK_AT, SEEK_AT + 1)
                if e.op == "r" and e.topic == "queues" and e.record_id == "q02"
            ]
            print(f"--- seek T={SEEK_AT}: q02 r image")
            for event in snapshot:
                print(f"  {event.after}")
            images = [_payload(e.after, ["head", "head_kind"]) for e in snapshot]
            if images != [EXPECTED_Q02_SEEK]:
                print(f"  FAIL: expected {EXPECTED_Q02_SEEK}")
                ok = False

            print("--- customers (engine-written lifecycle columns)")
            customers = [e for e in events if e.topic == "customers"]
            for event in customers:
                print(f"  {event.op} {event.record_id} {event.after}")
            if not customers or any(
                e.after is not None
                and not {"state__loyalty", "run__loyalty"} <= set(e.after)
                for e in customers
            ):
                print("  FAIL: expected state__loyalty / run__loyalty payload")
                ok = False

    if not ok:
        print("FAILURE: an any-kind pair or engine-written column differed")
        return 1
    print(
        "SUCCESS: any-kind references publish <p> / <p>_kind translated per row"
        " in live, seek and Debezium-schema images; kind_labels reach <p>_kind;"
        " engine-written columns publish under their property names"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
