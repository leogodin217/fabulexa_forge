#!/usr/bin/env python
"""
Demo: membership feeds carry the engine's join order.

A synthetic emit (the derivations membership scaffold) whose queue q1 gains two
waiters at one instant (t=100): join_index 0 holds staff e1 / priority "low",
join_index 1 holds customer p1 / priority "high" — element values that sort the
other way (customer < staff, "high" < "low"). The demo prints, and checks:

1. the JSONL stream: every event's `after` carries `join_index` as digit text,
   after the owner identity and before the fields; the pair comes 0 then 1;
2. the Debezium value schema: its `after` fields equal the event's `after` keys,
   `join_index` a string field at that position;
3. the source event log: each membership `create` / `destroy` carries
   `join_index` first in `changes`, and `id` numbers the pair in join order;
4. playback tier 1: `events` and `snapshot` answer the pair in join order.

Sprint: small-builds
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/small-builds/demos/phase_1_join_order.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "tests"))

from derivations._fixtures import (  # noqa: E402
    QUEUE_KIND,
    WAITERS,
    build_membership_emit,
    waiter,
)

from fabulexa_forge.playback import (  # noqa: E402
    MembershipAtomSelection,
    PlaybackSelection,
    open_emit,
    open_playback,
)

CLI = Path(sys.executable).parent / "fabulexa-forge"

WAITERS_ROWS = (
    waiter("q1", 100, 200, 0, ("staff", "e1"), "low"),
    waiter("q1", 100, None, 1, ("customer", "p1"), "high"),
    waiter("q2", 120, 260, 0, ("customer", "p3"), "high"),
)
"""q1 gains e1 (join_index 0) and p1 (join_index 1) at 100; e1 leaves at 200."""

STREAM_CONFIG = """\
content: membership-events
streams:
  - name: queue.waiters
    membership: {kind: engine__queue, property: waiters}
    fields: [subject, priority]
debezium:
  schemas_enable: true
  source:
    connector: postgresql
    name: demo
    db: demo
    schema: public
    version: 2.5.0.Final
"""

SOURCE_CONFIG = """\
mode: source
source:
  tables:
    - name: queues
      kind: engine__queue
  events:
    name: log
    sources:
      - membership: {kind: engine__queue, property: waiters}
"""


def run_cli(*args: str) -> str:
    """Run the forge CLI; its stdout. Exits the demo on a non-zero status."""
    result = subprocess.run(
        [str(CLI), *args], capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        print(result.stderr)
        raise SystemExit(f"FAILED: fabulexa-forge {args[0]} exited {result.returncode}")
    return result.stdout


def message_lines(stdout: str) -> list[str]:
    """The stream's message lines, without the run summary that follows them."""
    return [line for line in stdout.splitlines() if line.startswith("{")]


def check(condition: bool, message: str) -> None:
    """Exit the demo with `message` when `condition` is false."""
    if not condition:
        raise SystemExit(f"FAILED: {message}")


def show_jsonl(emit_dir: Path, config: Path) -> None:
    """Section 1: the JSONL stream."""
    print("== 1. JSONL membership stream ==")
    lines = run_cli(
        "stream",
        str(emit_dir),
        str(config),
        "--fmt",
        "jsonl",
        "--sink",
        "stdout",
        "--fast",
    )
    events = [json.loads(line) for line in message_lines(lines)]
    for event in events:
        print(f"  seq={event['seq']} op={event['op']} after={event['after']}")
    for event in events:
        keys = list(event["after"])
        check(keys[:2] == ["record_id", "join_index"], f"after keys {keys}")
        check(event["after"]["join_index"].isdigit(), "join_index is digit text")
    q1_joins = [
        e["after"]["join_index"]
        for e in events
        if e["op"] == "join" and e["after"]["record_id"] == "q1"
    ]
    check(q1_joins == ["0", "1"], f"q1's joins in join order, got {q1_joins}")
    print("  q1's same-instant joins: join_index 0 (staff e1) then 1 (customer p1)")


def show_debezium(emit_dir: Path, config: Path) -> None:
    """Section 2: the Debezium value schema equals the event's keys."""
    print("== 2. Debezium value schema ==")
    lines = run_cli(
        "stream",
        str(emit_dir),
        str(config),
        "--fmt",
        "debezium",
        "--sink",
        "stdout",
        "--fast",
        "--base-date",
        "2024-01-01",
        "--timezone",
        "UTC",
    )
    message = json.loads(message_lines(lines)[0])
    after_struct = next(f for f in message["schema"]["fields"] if f["field"] == "after")
    schema_fields = [(f["field"], f["type"]) for f in after_struct["fields"]]
    print(f"  after schema: {schema_fields}")
    print(f"  after payload: {message['payload']['after']}")
    check(
        [name for name, _ in schema_fields] == list(message["payload"]["after"]),
        "schema fields equal the payload keys",
    )
    check(("join_index", "string") in schema_fields, "join_index is a string field")


def show_source_log(emit_dir: Path, workdir: Path) -> None:
    """Section 3: the source event log's changes and ids."""
    print("== 3. Source event log ==")
    config = workdir / "source.yaml"
    config.write_text(SOURCE_CONFIG, encoding="utf-8")
    out = workdir / "source.duckdb"
    run_cli(
        "export",
        str(emit_dir),
        str(config),
        str(out),
        "--fmt",
        "duckdb",
        "--base-date",
        "2024-01-01",
        "--timezone",
        "UTC",
    )
    with duckdb.connect(str(out), read_only=True) as con:
        rows = con.execute(
            'SELECT "id", "item_id", "event", "changes" FROM "log" ORDER BY "id"'
        ).fetchall()
    for row in rows:
        print(f"  id={row[0]} item_id={row[1]} event={row[2]} changes={row[3]}")
    for _id, _item, _event, changes in rows:
        check(next(iter(json.loads(changes))) == "join_index", "join_index first")
    q1_creates = [
        json.loads(changes)["join_index"][1]
        for _id, item, event, changes in rows
        if item == "q1" and event == "create"
    ]
    check(q1_creates == ["0", "1"], f"ids follow join order, got {q1_creates}")


def show_playback(emit_dir: Path) -> None:
    """Section 4: playback tier-1 events and snapshot."""
    print("== 4. Playback tier 1 ==")
    selection = PlaybackSelection(
        records=(),
        memberships=(
            MembershipAtomSelection(
                owner_kind=QUEUE_KIND,
                property_name=WAITERS,
                fields=("subject", "priority"),
                owner_record_ids=frozenset({"q1"}),
            ),
        ),
    )
    with open_emit(emit_dir) as emit:
        head = open_playback(emit, selection, None, lambda _notice: None)
        events = list(head.events(None, None))
        state = head.snapshot(100).membership_state(QUEUE_KIND, WAITERS)
    for event in events:
        print(
            f"  seq={event.seq} op={event.op} join_index={event.join_index}"
            f" after={event.after}"
        )
    joins = [e.join_index for e in events if e.op == "join"]
    check(joins == [0, 1], f"events in join order, got {joins}")
    held = state.column("join_index").to_pylist()
    print(f"  snapshot(100) join_index order: {held}")
    check(held == [0, 1], f"snapshot in join order, got {held}")


def main() -> int:
    """Build the synthetic emit and run the four sections."""
    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        emit_dir = workdir / "emit"
        emit_dir.mkdir()
        build_membership_emit(emit_dir, waiters=WAITERS_ROWS)
        stream_config = workdir / "stream.yaml"
        stream_config.write_text(STREAM_CONFIG, encoding="utf-8")
        show_jsonl(emit_dir, stream_config)
        show_debezium(emit_dir, stream_config)
        show_source_log(emit_dir, workdir)
        show_playback(emit_dir)
    print(
        "SUCCESS: every membership feed carries join_index and the engine's join order"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
