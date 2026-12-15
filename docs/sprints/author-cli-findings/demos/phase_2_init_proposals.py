#!/usr/bin/env python
"""
Demo: `init`'s streaming and dimensional proposals run unedited, and propose no
empty topic and no dimension that versions the engine's own bookkeeping.

Drives the `fabulexa-forge` command line over the spanning fixture emit:

1. `init --mode streaming`, streamed unedited to files: every topic holds
   events, and the one kind with no rows is commented out under its note.
2. `init --mode dimensional`, exported unedited to DuckDB: `courier` and `depot`,
   tracked only through the engine's capacity and booking columns, are type-1
   with one row per record.
3. The supply timelines the proposal offers instead, as commented candidates.

Exits non-zero on any step that does not hold.

Sprint: author-cli-findings
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/author-cli-findings/demos/phase_2_init_proposals.py
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

import duckdb
import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.spanning import write_spanning  # noqa: E402

FORGE = Path(sys.executable).parent / "fabulexa-forge"

EMPTY_KIND = "engine__pairing"

SUPPLY_COLUMNS = [
    "capacity__units",
    "capacity__allocated",
    "booking__next_opening",
]


def forge(*args: str | Path) -> None:
    """Run one `fabulexa-forge` command; raise when it fails."""
    subprocess.run(
        [FORGE, *map(str, args)], check=True, stdout=subprocess.DEVNULL, timeout=300
    )


def check(label: str, holds: bool) -> None:
    """Print one step's result; exit 1 when it does not hold."""
    print(f"  {'ok  ' if holds else 'FAIL'} {label}")
    if not holds:
        raise SystemExit(1)


def show_streaming(emit: Path, work: Path) -> None:
    """Step 1: the streaming proposal, streamed unedited."""
    print("1. init --mode streaming, streamed unedited")
    proposal = work / "stream.yaml"
    topics = work / "topics"
    forge("init", "--mode", "streaming", emit, proposal)
    forge(
        *("stream", emit, proposal, "--fmt", "jsonl", "--sink", "file"),
        *("--out", topics, "--fast"),
    )
    events = {
        path.stem: len(path.read_text(encoding="utf-8").splitlines())
        for path in sorted(topics.glob("*.jsonl"))
    }
    for topic, count in events.items():
        print(f"       {topic}: {count} events")
    check("every topic holds events", bool(events) and all(events.values()))
    check(f"no topic for {EMPTY_KIND}", EMPTY_KIND not in events)

    lines = proposal.read_text(encoding="utf-8").splitlines()
    entry = lines.index(f"    # - name: {EMPTY_KIND}")
    notes = [
        i for i, line in enumerate(lines[:entry]) if "no rows in this emit" in line
    ]
    check(f"{EMPTY_KIND} is commented out under its note", bool(notes))
    for line in lines[notes[-1] : entry + 3]:
        print(f"       {line.strip()}")


def show_dimensional(emit: Path, work: Path) -> None:
    """Steps 2 and 3: the dimensional proposal, exported unedited."""
    print("2. init --mode dimensional, exported unedited")
    proposal = work / "dimensional.yaml"
    out = work / "out.duckdb"
    forge("init", "--mode", "dimensional", emit, proposal)
    forge("export", emit, proposal, out, "--fmt", "duckdb")
    text = proposal.read_text(encoding="utf-8")
    tables = yaml.safe_load(text)["dimensional"]["tables"]
    scd = {t["name"]: t["scd"] for t in tables if t["role"] == "dim"}
    with duckdb.connect(str(out), read_only=True) as conn:
        for name in ("dim_courier", "dim_depot"):
            row = conn.execute(
                f'SELECT count(*), count(DISTINCT id) FROM "{name}"'
            ).fetchone()
            assert row is not None
            print(f"       {name}: {scd[name]}, {row[0]} rows, {row[1]} records")
            check(
                f"{name} is type-1, one row per record",
                scd[name] == "type1" and row[0] == row[1],
            )

    print("3. the supply timelines, offered as candidates")
    offered = [line.strip() for line in text.splitlines() if "supply timeline" in line]
    for line in offered:
        print(f"       {line}")
    check(
        "each tracked supply column is a commented candidate",
        [line.split("name: ")[1].split(",")[0] for line in offered] == SUPPLY_COLUMNS,
    )


def main() -> int:
    """Run the demonstration."""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        emit = work / "emit"
        emit.mkdir()
        write_spanning(emit, None)
        show_streaming(emit, work)
        show_dimensional(emit, work)
    print("SUCCESS: both proposals ran unedited")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
