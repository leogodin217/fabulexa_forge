#!/usr/bin/env python
"""
Demo: a TIMESTAMP WITH TIME ZONE value has one offset in every output.

Writes one synthetic emit in America/New_York whose one visit has a constant
(`seen`) and a tracked (`due`) zoned property, both 2024-07-05 12:00 UTC at
creation. Prints that instant as it stands in the base CSV, the source event
log, a history fact, a stream, and tier-1 playback's events and snapshot, and
asserts each is 08:00 at New York's summer offset.

Sprint: typoed-references
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/typoed-references/demos/phase_1_zones.py
"""

from __future__ import annotations

import csv
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.emit_rows import history_row, structural_row  # noqa: E402
from _support.notices import discard_notice_sink  # noqa: E402
from _support.sidecar_builder import (  # noqa: E402
    OriginDecl,
    TypeDecl,
    prop_column,
    write_emit,
)

from fabulexa_forge import cli  # noqa: E402
from fabulexa_forge.anchor import resolve_effective_anchor  # noqa: E402
from fabulexa_forge.playback import (  # noqa: E402
    PlaybackSelection,
    RecordAtomSelection,
    open_playback,
)
from fabulexa_forge.reader import open_emit  # noqa: E402

BASE_CONFIG = "mode: base\ntitle: Demo export\n"

SOURCE_CONFIG = """
mode: source
title: Demo export
source:
  tables:
    - {name: visits, kind: visit}
  events:
    name: log
    sources:
      - {kind: visit}
"""

FACT_CONFIG = """
mode: dimensional
title: Demo export
dimensional:
  tables:
    - name: fact_due
      role: fact
      key: [visit, at]
      source: {kind: visit, grain: history_point, property: due}
      columns:
        - {name: visit, from: record_id}
        - {name: at, from: sim_time}
        - {name: due, from: value}
"""

STREAM_CONFIG = """
content: state-changes
streams:
  - {name: visits, kind: visit, properties: [seen, due]}
"""

DAY = 86_400 * 10**9
INSTANT = "2024-07-05 12:00:00+00"
ZONED = "TIMESTAMP WITH TIME ZONE"

AS_TEXT = "2024-07-05 08:00:00-04"
AS_CELL = "2024-07-05 08:00:00.000000-04:00"


def write_visit(dest: Path) -> None:
    """One visit that never changes after its creation."""
    dest.mkdir()
    row = structural_row("v0", 0, 0, 0, "listed", None)
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="visit",
                role="fact",
                origins=(OriginDecl("listed", "listed"),),
                properties=(
                    prop_column(
                        "prop__seen",
                        ZONED,
                        history_tracked=False,
                        temporal_class="constant",
                    ),
                    prop_column(
                        "prop__due",
                        ZONED,
                        history_tracked=True,
                        temporal_class="tracked",
                    ),
                ),
            ),
        ),
        branches=[
            {"fork_path": "trunk", "parent": None, "slice_at": DAY, "replication": ""}
        ],
        rows={
            "records__visit": [{**row, "prop__seen": INSTANT, "prop__due": INSTANT}],
            "history": [history_row("visit", "v0", "due", 0, INSTANT)],
        },
        extra={
            "runtime": {
                "timezone": "America/New_York",
                "start_datetime": "2024-01-01T00:00:00-05:00",
            }
        },
    )


def run(work: Path, command: str, name: str, config: str, flags: list[str]) -> Path:
    """One CLI run of `config` over the emit; returns its output directory."""
    config_path = work / f"{name}.yaml"
    config_path.write_text(config, encoding="utf-8")
    out = work / name
    out.mkdir()
    argv = [command, str(work / "emit"), str(config_path)]
    argv += [str(out), "--fmt", "csv"] if command == "export" else ["--out", str(out)]
    code = cli.main([*argv, *flags])
    assert code == 0, f"{name} exited {code}"
    return out


def only_row(path: Path) -> dict[str, str]:
    """The one row of an exported CSV."""
    with path.open(encoding="utf-8", newline="") as handle:
        (row,) = csv.DictReader(handle)
    return row


def printed_values(work: Path) -> dict[str, tuple[list[object], str]]:
    """Output -> (`seen` then `due` as that output prints them, what each must
    be); a history fact holds `due` alone."""
    table = only_row(run(work, "export", "base", BASE_CONFIG, []) / "visit.csv")
    source = run(work, "export", "source", SOURCE_CONFIG, [])
    changes = json.loads(only_row(source / "log.csv")["changes"])
    fact = only_row(run(work, "export", "fact", FACT_CONFIG, []) / "fact_due.csv")
    sink = ["--fmt", "jsonl", "--sink", "file", "--fast"]
    (stream,) = run(work, "stream", "stream", STREAM_CONFIG, sink).rglob("*.jsonl")
    image = json.loads(stream.read_text(encoding="utf-8"))["after"]

    atom = RecordAtomSelection(kind="visit", properties=None, record_ids=None)
    selection = PlaybackSelection(records=(atom,), memberships=())
    with open_emit(work / "emit") as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        playback = open_playback(emit, selection, anchor, discard_notice_sink)
        (event,) = playback.events(None, None)
        (state,) = playback.snapshot(DAY).record_state("visit").to_pylist()
    assert event.after is not None

    seen, due = "prop__seen", "prop__due"
    return {
        "base CSV": ([table[seen], table[due]], AS_CELL),
        "event log changes": ([changes["seen"][1], changes["due"][1]], AS_TEXT),
        "history fact": ([fact["due"]], AS_TEXT),
        "stream after-image": ([image["seen"], image["due"]], AS_TEXT),
        "tier-1 event": ([event.after[seen], event.after[due]], AS_TEXT),
        "tier-1 snapshot": ([state[seen], state[due]], AS_TEXT),
    }


def main() -> int:
    """Print every output's two values and check their offset."""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        write_visit(work / "emit")
        values = printed_values(work)

    print(f"stored: {INSTANT}; anchor: America/New_York")
    for output, (shown, expected) in values.items():
        print(f"{output:<20} {'  '.join(map(str, shown))}")
        assert set(shown) == {expected}, output
    print("SUCCESS: one offset for one instant in every output")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
