#!/usr/bin/env python
"""
Demo: what the author and the reader are told about a column published by key.

A small emit of network events carries a JSON `context` whose `stage` key names
the answer. Its description, its unit and its list of allowed values name that
key too.

1. A source export with one misspelt key: the notice, and the column's README and
   manifest entries. Neither file holds any of the emit's text about the payload.
2. The same misspelt key in every other mode: the same notice, once per table.
3. `label_free.py` over the source export and the stream: exit 0 with `keep`,
   exit 1 without it.

Sprint: json-key-selection
Phase: 4

Run from the worktree root:
    uv run python docs/sprints/json-key-selection/demos/phase_4_told.py
"""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.conformant import assert_conformant  # noqa: E402
from _support.emit_rows import history_row, structural_row  # noqa: E402
from _support.sidecar_builder import (  # noqa: E402
    OriginDecl,
    TypeDecl,
    enum_options,
    prop_column,
    write_emit,
)

from fabulexa_forge.cli import main as forge  # noqa: E402

KEEP = "keep: [bytes_transferred, bytes_transfered]"
KEEP_SPELT_RIGHT = "keep: [bytes_transferred]"
WHOLE = "round: {bytes_transferred: 0}"
MISSPELT_IN_ROUND = "round: {bytes_transfered: 0}"

SOURCE_CONFIG = """
title: "Network: application database"
mode: source
source:
  tables:
    - name: security_events
      kind: security_event
      columns: [created_sim_time, prop__context]
      rename: {prop__context: details}
      render: {prop__context: {json_keys: {@ELECTION@}}}
"""

BASE_CONFIG = """
title: "Network: records"
mode: base
base:
  render:
    - table: records__security_event
      render: {prop__context: {json_keys: {@ELECTION@}}}
"""

DIMENSIONAL_CONFIG = """
title: "Network: data warehouse"
mode: dimensional
dimensional:
  tables:
    - name: dim_event
      role: dim
      scd: type2
      source: {grain: records, kind: security_event}
      key: [event_id, valid_from]
      columns:
        - {name: event_id, from: record_id}
        - name: details
          derived: {json_keys: {from: prop__context, @ELECTION@}}
        - {name: valid_from, derived: {scd_window: valid_from}}
"""

HISTORY_CONFIG = """
title: "Network: every write"
mode: dimensional
dimensional:
  tables:
    - name: fact_context
      role: fact
      source: {grain: history_point, kind: security_event, property: context}
      key: [event_id, changed_at]
      columns:
        - {name: event_id, from: record_id}
        - {name: changed_at, from: sim_time}
        - name: details
          derived: {json_keys: {from: value, @ELECTION@}}
"""

STREAM_CONFIG = """
content: state-changes
streams:
  - name: security_events
    kind: security_event
    properties: [context]
    render: {context: {json_keys: {@ELECTION@}}}
"""

LABELS = """
tokens:
  stage: "the payload key that names the step of the attack"
  probing: "a step only the attack has"
"""

ORIGIN = "arrives:seen"
SECOND = 1_000_000_000
PAYLOADS = (
    '{"stage":"probing","bytes_transferred":512}',
    '{"stage":"probing"}',
    "{}",
)
HIDDEN_DESCRIPTION = "Context as JSON: the stage of the attack, then the volume"
HIDDEN_UNIT = "bytes per stage"
HIDDEN_TEXTS = ("stage", "probing")


def write_network(dest: Path) -> Path:
    """Write the emit, every text about the payload naming the hidden key."""
    dest.mkdir()
    records, history = [], []
    for index, payload in enumerate(PAYLOADS):
        record_id = f"e{index}"
        row = structural_row(record_id, index, 0, 0, ORIGIN, index)
        records.append(row | {"prop__context": payload})
        history.append(history_row("security_event", record_id, "context", 0, payload))
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="security_event",
                role="fact",
                origins=(OriginDecl(ORIGIN, "arrives", name="seen"),),
                properties=(
                    prop_column(
                        "prop__context",
                        "VARCHAR",
                        history_tracked=True,
                        temporal_class="tracked",
                        description=HIDDEN_DESCRIPTION,
                        unit=HIDDEN_UNIT,
                    ),
                ),
            ),
        ),
        rows={"records__security_event": records, "history": history},
        branches=[
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": 10 * SECOND,
                "replication": "",
            }
        ],
        extra={
            "enum_domains": {"security_event": {"context": enum_options(*PAYLOADS)}},
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            },
        },
    )
    assert_conformant(dest)
    return dest


def run_forge(argv: list[str]) -> list[str]:
    """Run the CLI, which must exit 0; the notices it printed."""
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
        code = forge(argv)
    assert code == 0, printed.getvalue()
    lines = printed.getvalue().splitlines()
    return [line for line in lines if line.startswith("notice: ")]


def export(
    emit: Path, dest: Path, template: str, election: str
) -> tuple[list[str], Path]:
    """Export to a DuckDB file in its own directory; the notices and the file."""
    dest.mkdir()
    config = dest / "config.yaml"
    config.write_text(template.replace("@ELECTION@", election), encoding="utf-8")
    out = dest / "out" / "data.duckdb"
    out.parent.mkdir()
    notices = run_forge(["export", str(emit), str(config), str(out), "--fmt", "duckdb"])
    return notices, out


def stream(emit: Path, dest: Path, election: str) -> tuple[list[str], Path]:
    """Stream to JSONL files; the notices and the directory."""
    dest.mkdir()
    config = dest / "config.yaml"
    config.write_text(STREAM_CONFIG.replace("@ELECTION@", election), encoding="utf-8")
    out = dest / "out"
    notices = run_forge(
        ["stream", str(emit), str(config), "--fmt", "jsonl", "--sink", "file"]
        + ["--out", str(out), "--fast"]
    )
    return notices, out


def companions(out: Path) -> tuple[str, str, dict[str, object]]:
    """The README and manifest texts, and the manifest's `details` entry."""
    readme = next(out.parent.glob("*readme.md")).read_text(encoding="utf-8")
    text = next(out.parent.glob("*manifest.json")).read_text(encoding="utf-8")
    (table,) = json.loads(text)["tables"]
    entry = next(col for col in table["columns"] if col["name"] == "details")
    return readme, text, entry


def label_exit(labels: Path, target: list[str]) -> int:
    """`label_free.py`'s exit code over one target."""
    return subprocess.run(
        [sys.executable, "tools/qa/label_free.py", "--labels", str(labels), *target],
        capture_output=True,
        check=False,
    ).returncode


def show_source(emit: Path, work: Path) -> None:
    """Step 1: the notice, then what the reader is told with and without `keep`."""
    print(f"1. A source export with json_keys: {{{KEEP}}}")
    notices, out = export(emit, work / "told", SOURCE_CONFIG, KEEP)
    print("\n".join(f"  {notice}" for notice in notices))
    assert len(notices) == 1 and "'bytes_transfered'" in notices[0]

    _, out = export(emit, work / "kept", SOURCE_CONFIG, KEEP_SPELT_RIGHT)
    _, whole_out = export(emit, work / "whole", SOURCE_CONFIG, WHOLE)
    for label, path in (("with keep", out), ("without keep", whole_out)):
        readme, manifest, entry = companions(path)
        print(f"  README, {label}:")
        for line in readme.splitlines():
            if "details" in line or any(text in line for text in HIDDEN_TEXTS):
                print(f"    {line}")
        print(f"  manifest, {label}: {json.dumps(entry)}")
        found = [text for text in HIDDEN_TEXTS if text in readme + manifest]
        assert found == ([] if path is out else list(HIDDEN_TEXTS)), found


def show_modes(emit: Path, work: Path) -> None:
    """Step 2: the notice of every other mode."""
    print("2. The same misspelt key in the other modes")
    for name, template, election in (
        ("base", BASE_CONFIG, KEEP),
        ("type-2 dimension", DIMENSIONAL_CONFIG, KEEP),
        ("history fact, round", HISTORY_CONFIG, MISSPELT_IN_ROUND),
    ):
        notices, _ = export(emit, work / name.split(",")[0], template, election)
        print("\n".join(f"  {name}: {notice}" for notice in notices))
        assert len(notices) == 1 and "'prop__context'" in notices[0]
    notices, _ = stream(emit, work / "stream", KEEP)
    print("\n".join(f"  stream: {notice}" for notice in notices))
    assert len(notices) == 1


def show_label_check(emit: Path, work: Path) -> None:
    """Step 3: the label check over both surfaces."""
    print("3. label_free.py")
    labels = work / "labels.yaml"
    labels.write_text(LABELS, encoding="utf-8")
    for election, expected in ((KEEP_SPELT_RIGHT, 0), (WHOLE, 1)):
        _, topics = stream(emit, work / f"topics_{expected}", election)
        _, out = export(emit, work / f"checked_{expected}", SOURCE_CONFIG, election)
        codes = (
            label_exit(labels, ["--dataset", str(out)]),
            label_exit(labels, ["--stream-dir", str(topics)]),
        )
        print(f"  {{{election}}}: source exits {codes[0]}, stream exits {codes[1]}")
        assert codes == (expected, expected)


def main() -> int:
    """Run the three steps over one emit."""
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        emit = write_network(work / "emit")
        show_source(emit, work)
        show_modes(emit, work)
        show_label_check(emit, work)
    print("SUCCESS: a misspelt key is noticed; the README names published keys alone")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
