#!/usr/bin/env python
"""
Demo: a write to a key the export leaves out is not a change.

One declaration of devices is written twice: once with the `stage` key in every
payload, once without it. In the second, a write that changes only `stage` does
not exist.

1. Both emits go through an event log, a type-2 dimension and a stream that keep
   `bytes` alone. Each pair of outputs is the same.
2. The same three outputs without `keep`. The first emit's hold extra rows, and
   those rows are printed.

Sprint: json-key-selection
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/json-key-selection/demos/phase_2_twin.py
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.conformant import assert_conformant  # noqa: E402
from _support.emit_rows import history_row, structural_row  # noqa: E402
from _support.sidecar_builder import (  # noqa: E402
    OriginDecl,
    TypeDecl,
    prop_column,
    write_emit,
)

from fabulexa_forge.cli import main as forge  # noqa: E402

KEEP = "keep: [bytes], round: {bytes: 0}"
ROUND_ONLY = "round: {bytes: 0}"

SOURCE_CONFIG = """
title: "Devices: application database"
mode: source
source:
  tables:
    - name: devices
      kind: device
      columns: [created_sim_time, prop__details, prop__port]
      render: {prop__details: {json_keys: {@ELECTION@}}}
  events:
    name: versions
    sources: [{kind: device}]
"""

DIMENSIONAL_CONFIG = """
title: "Devices: data warehouse"
mode: dimensional
dimensional:
  tables:
    - name: dim_device
      role: dim
      scd: type2
      source: {grain: records, kind: device}
      key: [device_id, valid_from]
      columns:
        - {name: device_id, from: record_id}
        - name: details
          derived: {json_keys: {from: prop__details, @ELECTION@}}
        - {name: port, from: prop__port}
        - {name: valid_from, derived: {scd_window: valid_from}}
        - {name: valid_to, derived: {scd_window: valid_to}}
"""

STREAM_CONFIG = """
content: state-changes
streams:
  - name: devices
    kind: device
    properties: [details, port]
    render: {details: {json_keys: {@ELECTION@}}}
"""

ORIGIN = "arrives:listed"
SECOND = 1_000_000_000
TAPE_END = 100 * SECOND

Write = tuple[int, str, float | None, int]

WRITES: dict[str, tuple[Write, ...]] = {
    "d1": (
        (0, "idle", 10.0, 1),
        (10, "moving", 10.0, 1),  # only the left-out key
        (20, "moving", 25.5, 1),  # the kept key
        (30, "staging", 25.5, 9),  # the left-out key, beside another property
        (40, "staging", 25.6, 9),  # a kept change that rounds away
        (50, "done", 25.6, 9),  # only the left-out key, and the last write
    ),
    "d2": (
        (0, "idle", None, 1),
        (60, "done", None, 1),  # this record's every later write is hidden
    ),
}
"""Device -> its writes: second, `stage`, `bytes`, `port`."""

Output = list[str]


def payload(stage: str, count: float | None, *, hidden: bool) -> str:
    """One write's JSON text, with or without the `stage` key."""
    members: dict[str, object] = {"stage": stage} if hidden else {}
    if count is not None:
        members["bytes"] = count
    return json.dumps(members, separators=(",", ":"))


def write_devices(dest: Path, *, hidden: bool) -> Path:
    """Write one half of the twin: a history row only where a value changes."""
    dest.mkdir()
    records, history = [], []
    for index, (device, writes) in enumerate(WRITES.items()):
        current: dict[str, str] = {}
        last_write = 0
        for second, stage, count, port in writes:
            values = {
                "details": payload(stage, count, hidden=hidden),
                "port": str(port),
            }
            for prop, value in values.items():
                if current.get(prop) != value:
                    last_write = second * SECOND
                    history.append(
                        history_row("device", device, prop, last_write, value)
                    )
            current = values
        row = structural_row(device, index, 0, last_write, ORIGIN, index)
        cells = {
            "prop__details": current["details"],
            "prop__port": int(current["port"]),
        }
        records.append(row | cells)
    properties = tuple(
        prop_column(name, sql_type, history_tracked=True, temporal_class="tracked")
        for name, sql_type in (("prop__details", "VARCHAR"), ("prop__port", "BIGINT"))
    )
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="device",
                role="dimension",
                origins=(OriginDecl(ORIGIN, "arrives", name="listed"),),
                properties=properties,
            ),
        ),
        rows={"records__device": records, "history": history},
        branches=[
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": TAPE_END,
                "replication": "",
            }
        ],
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            }
        },
    )
    assert_conformant(dest)
    return dest


def run_forge(argv: list[str]) -> None:
    """Run the CLI, which must exit 0."""
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
        code = forge(argv)
    assert code == 0, printed.getvalue()


def write_config(work: Path, name: str, template: str, election: str) -> str:
    """Write one config with the election filled in; its path."""
    config = work / f"{name}.yaml"
    config.write_text(template.replace("@ELECTION@", election), encoding="utf-8")
    return str(config)


def exported_rows(
    emit: Path, work: Path, template: str, election: str, query: str
) -> Output:
    """Export to DuckDB and read one table's rows, one text per row."""
    out = work / "export.duckdb"
    config = write_config(work, "export", template, election)
    run_forge(["export", str(emit), config, str(out), "--fmt", "duckdb"])
    with duckdb.connect(str(out), read_only=True) as conn:
        rows = conn.execute(query).fetchall()
    out.unlink()
    return [" | ".join(str(value) for value in row) for row in rows]


def streamed_lines(emit: Path, work: Path, election: str) -> Output:
    """Stream to JSONL; the topic's lines."""
    out = work / "stream"
    config = write_config(work, "stream", STREAM_CONFIG, election)
    run_forge(
        ["stream", str(emit), config, "--fmt", "jsonl", "--sink", "file"]
        + ["--out", str(out), "--fast"]
    )
    topic = out / "devices.jsonl"
    lines = topic.read_text(encoding="utf-8").splitlines()
    topic.unlink()
    return lines


def outputs(emit: Path, work: Path, election: str) -> dict[str, Output]:
    """The three outputs a hidden change could show in."""
    log = 'SELECT * FROM "versions" ORDER BY "id"'
    versions = 'SELECT * FROM "dim_device" ORDER BY "device_id", "valid_from"'
    return {
        "event log": exported_rows(emit, work, SOURCE_CONFIG, election, log),
        "type-2 dimension": exported_rows(
            emit, work, DIMENSIONAL_CONFIG, election, versions
        ),
        "stream": streamed_lines(emit, work, election),
    }


def main() -> int:
    """Compare the two emits' outputs with `keep`, then without it."""
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        with_key = write_devices(work / "with", hidden=True)
        without_key = write_devices(work / "without", hidden=False)

        print(f"1. json_keys: {{{KEEP}}}")
        kept = outputs(with_key, work, KEEP)
        kept_twin = outputs(without_key, work, KEEP)
        for name, rows in kept.items():
            same = rows == kept_twin[name]
            print(f"  {name}: {len(rows)} rows from each emit, the same: {same}")
            for row in rows:
                print(f"    {row}")
            assert same, kept_twin[name]

        print(f"2. json_keys: {{{ROUND_ONLY}}}")
        whole = outputs(with_key, work, ROUND_ONLY)
        whole_twin = outputs(without_key, work, ROUND_ONLY)
        for name, rows in whole.items():
            extra = len(rows) - len(whole_twin[name])
            print(f"  {name}: {len(rows)} rows, {extra} more than its twin")
            for row in rows:
                print(f"    {row}")
            assert extra == 3, whole_twin[name]
            assert len(whole_twin[name]) == len(kept[name])
    print("SUCCESS: under keep, a hidden write adds no event, version or message")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
