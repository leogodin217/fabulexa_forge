#!/usr/bin/env python
"""
Demo: source init proposes every engine kind active.

Over the spanning fixture (types courier, customer, depot, order, parcel; engine
kinds engine__decision, engine__pairing, engine__queue) the demo runs the CLI
and prints, and checks:

1. the `init --mode source` proposal's excerpt: the three engine-kind state
   tables, active, named without the `engine__` namespace and headed by their
   registry descriptions, and the `versions` sources (engine__queue's tracked
   `head` gives it an active source under `item_type: queue`);
2. the unedited proposal's export: its table list, each state table's row count
   equal to its records table's sidecar row count;
3. a `null_cells` defect on one `records__engine__decision` cell, then the same
   unedited proposal exported over the corrupted emit: the cell is NULL in
   `decision`, and every other table equals the clean export.

Sprint: small-builds
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/small-builds/demos/phase_2_engine_kinds_in_source_init.py
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "tests"))

from _support.spanning import write_spanning  # noqa: E402

from fabulexa_forge.reader import open_emit  # noqa: E402

CLI = Path(sys.executable).parent / "fabulexa-forge"

SAMPLE_CORRUPT_CONFIG = """
seed: 1
operations:
  - kind: null_cells
    name: null_decision_run
    target:
      table: records__engine__decision
      where: {record_id: x02}
      columns: [prop__run]
    amount: { rate: 1.0 }
"""

ENGINE_TABLES = {
    "engine__decision": "decision",
    "engine__pairing": "pairing",
    "engine__queue": "queue",
}
"""The spanning engine kinds and the table names the proposal gives them."""


def _cli(*args: str) -> None:
    """Run the forge CLI, failing loudly on a non-zero exit."""
    result = subprocess.run([str(CLI), *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit(f"FAIL: fabulexa-forge {args[0]}: {result.stderr}")


def _tables(path: Path) -> dict[str, list[tuple[object, ...]]]:
    """Every table of a DuckDB export, its rows in stored order."""
    with duckdb.connect(str(path), read_only=True) as conn:
        names = [
            str(row[0])
            for row in conn.execute(
                "SELECT table_name FROM information_schema.tables ORDER BY table_name"
            ).fetchall()
        ]
        return {
            name: conn.execute(f'SELECT * FROM "{name}"').fetchall() for name in names
        }


def _excerpt(proposal: str) -> list[str]:
    """The engine-kind table stubs and the `versions` block of a proposal."""
    lines = proposal.splitlines()
    first = min(i for i, line in enumerate(lines) if "kind: engine__" in line) - 2
    last = lines.index("      kind: engine__queue")
    events = lines.index("  events:")
    sources = [line for line in lines[events:] if "membership:" not in line]
    return [*lines[first : last + 1], "    ...", *sources]


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        clean = root / "clean"
        clean.mkdir()
        write_spanning(clean, None)
        cfg = root / "candidate.yaml"
        _cli("init", str(clean), str(cfg), "--mode", "source")
        proposal = cfg.read_text(encoding="utf-8")

        print("== 1. init --mode source proposal (excerpt) ==")
        print("\n".join(_excerpt(proposal)))
        for kind, name in ENGINE_TABLES.items():
            assert f"    - name: {name}\n      kind: {kind}\n" in proposal, kind
        assert "      - kind: engine__queue\n        item_type: queue\n" in proposal

        _cli(
            "export",
            str(clean),
            str(cfg),
            str(root / "clean.duckdb"),
            "--fmt",
            "duckdb",
        )
        clean_tables = _tables(root / "clean.duckdb")
        print("\n== 2. unedited export: tables and row counts ==")
        with open_emit(clean) as emit:
            kinds = {**{t: t for t in emit.sidecar.types()}, **ENGINE_TABLES}
            for kind, name in kinds.items():
                census = emit.sidecar.table(f"records__{kind}").rows
                exported = len(clean_tables[name])
                print(f"  {name:<10} {exported:>3} rows  (records__{kind}: {census})")
                assert exported == census, kind
        print(
            f"  {'versions':<10} {len(clean_tables['versions']):>3} rows  (event log)"
        )
        assert sorted(clean_tables) == sorted([*kinds.values(), "versions"])

        corrupt_cfg = root / "corrupt.yaml"
        corrupt_cfg.write_text(SAMPLE_CORRUPT_CONFIG, encoding="utf-8")
        corrupted = root / "corrupted"
        _cli(
            "corrupt", str(clean), "--config", str(corrupt_cfg), "--out", str(corrupted)
        )
        _cli(
            "export",
            str(corrupted),
            str(cfg),
            str(root / "corrupted.duckdb"),
            "--fmt",
            "duckdb",
        )
        corrupted_tables = _tables(root / "corrupted.duckdb")
        print("\n== 3. null_cells on records__engine__decision.prop__run (x02) ==")
        print("  clean     decision:", clean_tables["decision"])
        print("  corrupted decision:", corrupted_tables["decision"])
        changed = [
            name
            for name in clean_tables
            if clean_tables[name] != corrupted_tables[name]
        ]
        print("  tables that differ:", changed)
        assert changed == ["decision"]
        diffs = [
            (b, a)
            for b, a in zip(
                clean_tables["decision"], corrupted_tables["decision"], strict=True
            )
            if b != a
        ]
        ((before, after),) = diffs
        changed_cells = [(x, y) for x, y in zip(before, after, strict=True) if x != y]
        assert len(changed_cells) == 1 and changed_cells[0][1] is None

    print(
        "\nSUCCESS: engine kinds ship active in the source proposal;"
        " the decision defect reaches it"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
