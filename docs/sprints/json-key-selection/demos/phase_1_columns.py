#!/usr/bin/env python
"""
Demo: one JSON column, published by the keys its author names.

1. One small emit goes through a source, a base and a dimensional export and a
   stream, all under the same election: `bytes` kept and rounded, `stage` left
   out. The four texts are printed for each record and are the same.
2. One cell of the column becomes text that is not a JSON object. The export is
   refused and its message does not show that text; the same export without
   `keep` shows it.

Sprint: json-key-selection
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/json-key-selection/demos/phase_1_columns.py
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.emit_rows import structural_row  # noqa: E402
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
title: "Network sessions: application database"
mode: source
source:
  tables:
    - name: sessions
      kind: session
      rename: {prop__context: details}
      render: {prop__context: {json_keys: {@ELECTION@}}}
"""

BASE_CONFIG = """
title: "Network sessions: every record"
mode: base
base:
  rename:
    - table: records__session
      name: sessions
      columns: {prop__context: details}
  render:
    - table: records__session
      render: {prop__context: {json_keys: {@ELECTION@}}}
"""

DIMENSIONAL_CONFIG = """
title: "Network sessions: data warehouse"
mode: dimensional
dimensional:
  tables:
    - name: sessions
      role: dim
      scd: type1
      source: {grain: records, kind: session}
      key: [id]
      columns:
        - {name: id, from: record_id}
        - name: details
          derived: {json_keys: {from: prop__context, @ELECTION@}}
"""

STREAM_CONFIG = """
content: state-changes
streams:
  - name: sessions
    kind: session
    properties: [context]
    rename: {context: details}
    render: {context: {json_keys: {@ELECTION@}}}
"""

EXPORT_CONFIGS = {
    "source": SOURCE_CONFIG,
    "base": BASE_CONFIG,
    "dimensional": DIMENSIONAL_CONFIG,
}

ORIGIN = "arrives:login"
NOT_AN_OBJECT = "stage=exfiltration"

PAYLOADS: dict[str, str | None] = {
    "s1": '{"stage":"moving","bytes":856146.9777669674}',
    "s2": '{"bytes":60210.5,"stage":"idle"}',
    "s3": '{"stage":"auth_failed"}',
    "s4": "{}",
    "s5": None,
}
EXPECTED: dict[str, str | None] = {
    "s1": '{"bytes":856147}',
    "s2": '{"bytes":60211}',
    "s3": "{}",
    "s4": "{}",
    "s5": None,
}


def write_sessions(dest: Path, payloads: dict[str, str | None]) -> Path:
    """Write an emit of one `session` type with a constant JSON property."""
    dest.mkdir()
    rows = []
    for index, (record_id, payload) in enumerate(payloads.items()):
        row = structural_row(record_id, index, index, index, ORIGIN, index)
        rows.append(row | {"prop__context": payload})
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="session",
                role="fact",
                origins=(OriginDecl(ORIGIN, "arrives", name="login"),),
                properties=(
                    prop_column(
                        "prop__context",
                        "VARCHAR",
                        history_tracked=False,
                        temporal_class="constant",
                    ),
                ),
            ),
        ),
        rows={"records__session": rows},
        branches=[
            {"fork_path": "trunk", "parent": None, "slice_at": 100, "replication": ""}
        ],
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            }
        },
    )
    return dest


def run_forge(argv: Sequence[str]) -> tuple[int, str]:
    """Run the CLI; its exit code and everything it printed."""
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
        code = forge(list(argv))
    return code, printed.getvalue()


def write_config(work: Path, name: str, template: str, election: str) -> Path:
    """Write one config with the election filled in."""
    config = work / f"{name}.yaml"
    config.write_text(template.replace("@ELECTION@", election), encoding="utf-8")
    return config


def exported_details(emit: Path, work: Path, mode: str) -> dict[str, str | None]:
    """Export `mode`'s config to DuckDB; record id -> its `details` text."""
    config = write_config(work, mode, EXPORT_CONFIGS[mode], KEEP)
    out = work / f"{mode}.duckdb"
    code, printed = run_forge(
        ["export", str(emit), str(config), str(out), "--fmt", "duckdb"]
    )
    assert code == 0, printed
    with duckdb.connect(str(out), read_only=True) as conn:
        return dict(conn.execute("SELECT id, details FROM sessions").fetchall())


def streamed_details(emit: Path, work: Path) -> dict[str, str | None]:
    """Stream the config to JSONL; record id -> its `details` text."""
    config = write_config(work, "stream", STREAM_CONFIG, KEEP)
    out = work / "stream"
    code, printed = run_forge(
        ["stream", str(emit), str(config), "--fmt", "jsonl", "--sink", "file"]
        + ["--out", str(out), "--fast"]
    )
    assert code == 0, printed
    lines = (out / "sessions.jsonl").read_text(encoding="utf-8").splitlines()
    images = [json.loads(line)["after"] for line in lines]
    return {image["record_id"]: image["details"] for image in images}


def show_four_texts(emit: Path, work: Path) -> None:
    """The same election in every mode, side by side with the emit's text."""
    shown = {mode: exported_details(emit, work, mode) for mode in EXPORT_CONFIGS}
    shown["stream"] = streamed_details(emit, work)
    for record_id, payload in PAYLOADS.items():
        print(f"  {record_id}  {'emit':<12} {payload}")
        for mode, details in shown.items():
            print(f"      {mode:<12} {details[record_id]}")
    for mode, details in shown.items():
        assert details == EXPECTED, (mode, details)


def show_refusal(work: Path) -> None:
    """A cell that is not a JSON object, with and without `keep`."""
    emit = write_sessions(work / "broken", PAYLOADS | {"s6": NOT_AN_OBJECT})
    for label, election in (("with keep", KEEP), ("round alone", ROUND_ONLY)):
        config = write_config(work, "refused", SOURCE_CONFIG, election)
        out = work / "refused.duckdb"
        code, printed = run_forge(
            ["export", str(emit), str(config), str(out), "--fmt", "duckdb"]
        )
        message = next(line for line in printed.splitlines() if "json_keys" in line)
        print(f"  {label}: exit {code}")
        print(f"    {message}")
        assert code != 0
        assert (NOT_AN_OBJECT in printed) == (election == ROUND_ONLY)


def main() -> int:
    """Export the emit in four modes, then refuse the broken one."""
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        emit = write_sessions(work / "emit", PAYLOADS)
        print(f"1. one election in four modes: json_keys: {{{KEEP}}}")
        show_four_texts(emit, work)
        print("2. a cell that is not a JSON object")
        show_refusal(work)
    print("SUCCESS: every mode publishes the named key and nothing else")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
