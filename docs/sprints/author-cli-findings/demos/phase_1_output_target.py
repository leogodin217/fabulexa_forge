#!/usr/bin/env python
"""
Demo: a run creates its directories and never writes over an earlier one.

Drives the `fabulexa-forge` command line over the spanning fixture emit:

1. A CSV export into a directory that does not exist, then the same again:
   exit 1 naming a file, every byte on disk unchanged.
2. The same under DuckDB: the refusal names the table.
3. A second config into the same `.duckdb` file: both configs' tables are there.
4. A file stream into a missing directory, then the same again: refused.
5. `stream --sink stdout`: every stdout line parses as JSON, the counts are on
   stderr.

Exits non-zero on any step that does not hold.

Sprint: author-cli-findings
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/author-cli-findings/demos/phase_1_output_target.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import duckdb

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.spanning import write_spanning  # noqa: E402

FORGE = Path(sys.executable).parent / "fabulexa-forge"

DIMENSION = """
mode: dimensional
dimensional:
  tables:
    - name: {table}
      role: dim
      scd: type1
      source: {{grain: records, kind: {kind}}}
      key: [id]
      columns: [{{name: id, from: record_id}}]
"""

STREAM = """
content: state-changes
streams:
  - {name: customers, kind: customer, properties: [segment]}
  - {name: couriers, kind: courier, properties: [name]}
"""


def _forge(*args: object) -> subprocess.CompletedProcess[str]:
    """Run one `fabulexa-forge` command."""
    return subprocess.run(
        [str(FORGE), *map(str, args)], capture_output=True, text=True, check=False
    )


def _check(held: bool, text: str) -> bool:
    print(f"  {'ok  ' if held else 'FAIL'} {text}")
    return held


def _files(directory: Path) -> dict[str, bytes]:
    """Every file in `directory` with its bytes."""
    return {path.name: path.read_bytes() for path in directory.iterdir()}


def once_then_refused_step(
    args: tuple[object, ...], directory: Path, named: str
) -> bool:
    """Run a command into a missing `directory`, then again: refused, unchanged."""
    first = _forge(*args)
    if not _check(first.returncode == 0, f"created {directory.name}/ and wrote it"):
        print(first.stderr)
        return False
    before = _files(directory)
    second = _forge(*args)
    print(f"       {second.stderr.strip()}")
    ok = _check(second.returncode == 1 and named in second.stderr, f"names {named}")
    return ok & _check(_files(directory) == before, "every byte unchanged")


def shared_duckdb_step(emit: Path, config: Path, out: Path) -> bool:
    """A second config adds its table to the same `.duckdb` file."""
    second = _forge("export", emit, config, out, "--fmt", "duckdb")
    with duckdb.connect(str(out), read_only=True) as conn:
        tables = {str(row[0]) for row in conn.execute("SHOW TABLES").fetchall()}
    return _check(
        second.returncode == 0 and tables == {"dim_customer", "dim_courier"},
        f"one file holds {sorted(tables)}",
    )


def stdout_step(emit: Path, config: Path) -> bool:
    """Every stdout line is an event; the counts are on stderr."""
    run = _forge("stream", emit, config, "--fmt", "jsonl", "--sink", "stdout")
    events = [json.loads(line) for line in run.stdout.splitlines()]
    print(f"       stderr: {run.stderr.split()}")
    ok = _check(run.returncode == 0 and len(events) > 0, f"{len(events)} JSON lines")
    return ok & _check("customers: " in run.stderr, "counts on stderr")


def main() -> int:
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        emit = work / "emit"
        emit.mkdir()
        write_spanning(emit, None)
        customers, couriers = work / "customers.yaml", work / "couriers.yaml"
        customers.write_text(DIMENSION.format(table="dim_customer", kind="customer"))
        couriers.write_text(DIMENSION.format(table="dim_courier", kind="courier"))
        stream = work / "stream.yaml"
        stream.write_text(STREAM)

        print("1. CSV export, twice")
        csv_dir = work / "new" / "csv"
        ok = once_then_refused_step(
            ("export", emit, customers, csv_dir, "--fmt", "csv"),
            csv_dir,
            "dimensional-readme.md",
        )
        print("2. DuckDB export, twice")
        warehouse = work / "new" / "duckdb" / "warehouse.duckdb"
        ok &= once_then_refused_step(
            ("export", emit, customers, warehouse, "--fmt", "duckdb"),
            warehouse.parent,
            "dim_customer",
        )
        print("3. A second config into the same DuckDB file")
        ok &= shared_duckdb_step(emit, couriers, warehouse)
        print("4. File stream, twice")
        topics = work / "new" / "topics"
        ok &= once_then_refused_step(
            ("stream", emit, stream, "--fmt=jsonl", "--sink=file", "--out", topics),
            topics,
            "customers.jsonl",
        )
        print("5. Stdout stream through json.loads")
        ok &= stdout_step(emit, stream)
    if not ok:
        print("FAIL: a step did not hold")
        return 1
    print("SUCCESS: directories made, earlier runs kept, stdout is pure JSON lines")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
