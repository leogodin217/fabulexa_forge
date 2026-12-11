#!/usr/bin/env python
"""
Demo: forge reads gated unit capacity, `rate_per` origins and list `shared_by`
queues, holds `prop__capacity__open` in C12, and carries every one of those
surfaces through validate, export, init and corrupt.

Builds the three feature worlds of `tests/_support/capacity_origin_worlds.py`
in a temp dir and validates each. Two copies of the gated world are edited so
C12 fails: one with `prop__capacity__open` removed from the gated `server`, one
with the column added to the ungated `desk`; the demo prints C12's message for
each. It prints the gated server's open/closed series from a source-mode
`versions` event log and from a dimensional SCD-2 `dim_server`; rider A's and
B's `origin_number`s from a base-mode export of the rate_per world and the
`init` FK proposal for `trip.rider`; the two `shared__` columns of
`engine__queue` from a base-mode export of the shared-queue world, and its
`waiters` rows with `elem__acquired_delay` from a source-mode junction (base
mode emits no membership table); and the declared impact `defects.json` gives
`null_cells` on `prop__capacity__open`.

Exits 0 when every expectation holds.

Sprint: format-19-reader
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/format-19-reader/demos/phase_2_capacity_and_origins.py
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.capacity_origin_worlds import (  # noqa: E402
    MINUTE,
    write_gated_world,
    write_rate_per_world,
    write_shared_queue_world,
)

from fabulexa_forge.reader.conformance import validate  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

BASE_CONFIG = """
mode: base
"""

VERSIONS_CONFIG = """
mode: source
source:
  events:
    name: versions
    sources:
      - kind: server
"""

SCD2_CONFIG = """
mode: dimensional
dimensional:
  tables:
    - name: dim_server
      role: dim
      scd: type2
      source: {grain: records, kind: server}
      key: [server_id, valid_from]
      columns:
        - {name: server_id, from: record_id}
        - {name: open, from: prop__capacity__open}
        - {name: valid_from, derived: {scd_window: valid_from}}
        - {name: valid_to, derived: {scd_window: valid_to}}
"""

WAITS_CONFIG = """
mode: source
source:
  tables:
    - name: waits
      membership: {kind: engine__queue, property: waiters}
"""

CORRUPT_CONFIG = """
seed: 2
operations:
  - kind: null_cells
    name: null_open
    target:
      category: records
      columns: [prop__capacity__open]
    amount: { rate: 1.0 }
"""

_CLI_ENTRY = (
    "import sys; from fabulexa_forge.cli import main; "
    "raise SystemExit(main(sys.argv[1:]))"
)

_OPEN = "prop__capacity__open"


def failing(emit_dir: Path) -> dict[str, tuple[str, ...]]:
    """Each failing check's id -> its messages."""
    with open_emit(emit_dir) as emit:
        report = validate(emit)
    return {r.check: r.messages for r in report.results if not r.passed}


def cli(*args: str) -> subprocess.CompletedProcess[str]:
    """Run the fabulexa-forge CLI under this interpreter; exit on failure."""
    result = subprocess.run(
        [sys.executable, "-c", _CLI_ENTRY, *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise SystemExit(f"{args[0]} failed: {result.stderr}")
    return result


def export(root: Path, emit_dir: Path, name: str, config: str) -> Path:
    """Export `emit_dir` under `config` to a DuckDB file; return its path."""
    config_path = root / f"{name}.yaml"
    config_path.write_text(config, encoding="utf-8")
    out = root / f"{name}-export"
    out.mkdir()
    cli(
        "export",
        str(emit_dir),
        str(config_path),
        str(out / "out.duckdb"),
        "--fmt",
        "duckdb",
    )
    return out / "out.duckdb"


def query(db: Path, sql: str) -> list[tuple[object, ...]]:
    """Run one query against an exported DuckDB file."""
    conn = duckdb.connect(str(db), read_only=True)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def edit_open_column(emit_dir: Path, table: str, add: bool) -> None:
    """Remove `prop__capacity__open` from `table` (sidecar and data), or add it
    after `prop__capacity__retiring` as the builder writes it, `false` on
    every row."""
    sidecar_path = emit_dir / "base.json"
    sidecar = json.loads(sidecar_path.read_text("utf-8"))
    entry = next(t for t in sidecar["tables"] if t["name"] == table)
    columns = entry["columns"]
    conn = duckdb.connect(str(emit_dir / "run.duckdb"))
    try:
        if add:
            at = 1 + next(
                i
                for i, c in enumerate(columns)
                if c["name"] == "prop__capacity__retiring"
            )
            column = {
                "name": _OPEN,
                "type": "BOOLEAN",
                "engine_written": "capacity",
                "history_tracked": True,
                "temporal_class": "tracked",
            }
            columns.insert(at, column)
            conn.execute(f'ALTER TABLE "{table}" ADD COLUMN "{_OPEN}" BOOLEAN')
            conn.execute(f'UPDATE "{table}" SET "{_OPEN}" = false')
        else:
            entry["columns"] = [c for c in columns if c["name"] != _OPEN]
            conn.execute(f'ALTER TABLE "{table}" DROP COLUMN "{_OPEN}"')
    finally:
        conn.close()
    sidecar_path.write_text(json.dumps(sidecar, sort_keys=True), "utf-8")


def show_c12(root: Path, gated: Path, name: str, table: str, add: bool) -> bool:
    """Copy the gated world, edit its open column, print C12's messages."""
    emit_dir = root / name
    shutil.copytree(gated, emit_dir)
    edit_open_column(emit_dir, table, add)
    messages = failing(emit_dir).get("C12", ())
    print(f"validate {name}: C12 messages:")
    for message in messages:
        print(f"  {message}")
    return any(_OPEN in message for message in messages)


def main() -> int:
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        gated, rate, shared = root / "gated", root / "rate_per", root / "shared"
        for emit_dir, writer in (
            (gated, write_gated_world),
            (rate, write_rate_per_world),
            (shared, write_shared_queue_world),
        ):
            emit_dir.mkdir()
            writer(emit_dir)
            fails = failing(emit_dir)
            print(f"validate {emit_dir.name}: failing={sorted(fails)}")
            ok &= not fails

        ok &= show_c12(root, gated, "gated-open-removed", "records__server", False)
        ok &= show_c12(root, gated, "ungated-open-added", "records__desk", True)

        print("source versions log (server):")
        versions = query(
            export(root, gated, "versions", VERSIONS_CONFIG),
            "SELECT item_id, event, occurred_at, json_extract(changes, "
            "'$.capacity__open') FROM versions ORDER BY id",
        )
        for row in versions:
            print(f"  {row}")
        s01 = [str(r[3]) for r in versions if r[0] == "s01"]
        ok &= s01 == ['[null,"false"]', '["false","true"]', '["true","false"]']
        ok &= len([r for r in versions if r[0] == "s02"]) == 1

        print("dimensional dim_server (SCD-2):")
        scd = query(
            export(root, gated, "scd2", SCD2_CONFIG),
            "SELECT * FROM dim_server ORDER BY server_id, valid_from",
        )
        for row in scd:
            print(f"  {row}")
        ok &= [r[1] for r in scd if r[0] == "s01"] == [False, True, False]

        print("base trip origin_numbers by rider:")
        trips = query(
            export(root, rate, "rate-base", BASE_CONFIG),
            "SELECT prop__rider, list(origin_number ORDER BY origin_number) "
            "FROM trip GROUP BY prop__rider ORDER BY prop__rider",
        )
        for row in trips:
            print(f"  {row}")
        ok &= trips == [("ra", [0, 1, 2]), ("rb", [0, 1])]

        proposal = cli("init", "--mode", "dimensional", str(rate)).stdout
        fk = [line.strip() for line in proposal.splitlines() if "prop__rider" in line]
        print("init FK proposal for trip.rider:")
        for line in fk:
            print(f"  {line}")
        ok &= any("fk: {to: dim_rider" in line for line in fk)

        print("base engine__queue shared columns:")
        queues = query(
            export(root, shared, "shared-base", BASE_CONFIG),
            'SELECT id, prop__shared__zone, prop__shared__skill FROM "engine__queue"',
        )
        print(f"  {queues}")
        ok &= queues == [("q01", "north", "triage")]

        print("source junction waits (engine__queue waiters):")
        waits = query(
            export(root, shared, "waits", WAITS_CONFIG),
            "SELECT * FROM waits ORDER BY join_index",
        )
        for row in waits:
            print(f"  {row}")
        columns = query(
            root / "waits-export" / "out.duckdb",
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'waits' ORDER BY ordinal_position",
        )
        print(f"  columns: {[c[0] for c in columns]}")
        delay_at = [c[0] for c in columns].index("acquired_delay")
        ok &= {row[delay_at] for row in waits} == {0, 5 * MINUTE}

        corrupt_config = root / "corrupt.yaml"
        corrupt_config.write_text(CORRUPT_CONFIG, encoding="utf-8")
        corrupted = root / "gated-corrupt"
        cli(
            "corrupt",
            "--config",
            str(corrupt_config),
            "--out",
            str(corrupted),
            str(gated),
        )
        defects = json.loads((corrupted / "defects.json").read_text("utf-8"))
        impacts = sorted(
            {(d["location"]["column"], tuple(d["impact"])) for d in defects["defects"]}
        )
        print(f"corrupt null_cells on {_OPEN}: declared impact {impacts}")
        ok &= impacts == [(_OPEN, ("C6",))]

    if not ok:
        print("FAIL: an expectation did not hold")
        return 1
    print("SUCCESS: gated capacity, rate_per origins and shared queues pass through")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
