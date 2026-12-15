#!/usr/bin/env python
"""
Demo: a corrupt run that removes every row is an ordinary run.

The bed world through the CLI:

1. `corrupt` with four operations removes every record, every waiter, every
   holder and every event: exit 0, one defect per removed row.
2. `validate`'s report on the empty bundle passes C8.
3. `export` in source mode, one-shot and as three `--next` windows: exit 0,
   every declared table is there with its columns and no row.

Exits non-zero on any step that does not hold.

Sprint: corrupter-grammar
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/corrupter-grammar/demos/phase_1_empty_bundle.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.duckdb_introspect import canonical_tables  # noqa: E402
from recipes._recipe_fixture import build_recipe_emit  # noqa: E402

from fabulexa_forge.cli import main as forge  # noqa: E402
from fabulexa_forge.reader import open_emit, validate  # noqa: E402

CORRUPT_CONFIG = """
seed: 7
operations:
  - kind: delete_rows
    name: no_records
    target: {category: records}
    amount: {rate: 1.0}
  - kind: delete_rows
    name: no_waiters
    target: {table: membership__engine__queue__waiters}
    amount: {rate: 1.0}
  - kind: delete_rows
    name: no_holders
    target:
      tables:
        - membership__bed__capacity__holders
        - membership__team__capacity__holders
    amount: {rate: 1.0}
  - kind: drop_events
    name: no_events
    target: {table: history}
    amount: {rate: 1.0}
"""

SOURCE_CONFIG = """
mode: source
source:
  tables:
    - {name: patient, kind: patient}
    - {name: bed, kind: bed}
    - {name: team, kind: team}
    - {name: queue, kind: engine__queue}
    - {name: bed_waits, membership: {kind: engine__queue, property: waiters}}
  events:
    name: versions
    sources:
      - {kind: patient}
      - {kind: team}
incremental: {period: day}
"""

SOURCE_TABLES = ["bed", "bed_waits", "patient", "queue", "team", "versions"]


def check(holds: bool, claim: str) -> None:
    """Print a claim's verdict; raise SystemExit(1) when it does not hold."""
    print(f"  [{'ok' if holds else 'FAILED'}] {claim}")
    if not holds:
        raise SystemExit(1)


def erase(root: Path) -> Path:
    """Section 1: corrupt the bed world down to no row; the bundle."""
    print("\n1. corrupt: four operations over the bed world")
    clean, bundle = root / "clean", root / "empty"
    build_recipe_emit(clean)
    config = root / "corrupt.yaml"
    config.write_text(CORRUPT_CONFIG, encoding="utf-8")
    rc = forge(["corrupt", str(clean), "--config", str(config), "--out", str(bundle)])
    check(rc == 0, "corrupt exits 0")

    with open_emit(clean) as emit:
        removed = sum(spec.rows for spec in emit.sidecar.tables())
    defects = json.loads((bundle / "defects.json").read_text())["defects"]
    check(len(defects) == removed, f"{len(defects)} defects for {removed} source rows")
    return bundle


def check_conformance(bundle: Path) -> None:
    """Section 2: the empty bundle passes C8."""
    print("\n2. validate: the empty bundle")
    with open_emit(bundle) as emit:
        tables = emit.sidecar.tables()
        results = {result.check: result for result in validate(emit).results}
    check(
        all(spec.rows == 0 for spec in tables), f"{len(tables)} tables, none has a row"
    )
    check(results["C8"].passed, "C8 passes")


def check_warehouse(warehouse: Path) -> None:
    """Every declared source table is there with columns and no row."""
    tables = canonical_tables(warehouse)
    check(sorted(tables) == SOURCE_TABLES, f"tables: {', '.join(tables)}")
    for name, (columns, rows) in tables.items():
        check(bool(columns) and not rows, f"{name}: {len(columns)} columns, 0 rows")


def export(root: Path, bundle: Path) -> None:
    """Section 3: the source export, one-shot and dripped."""
    print("\n3. export: source mode")
    config = root / "source.yaml"
    config.write_text(SOURCE_CONFIG, encoding="utf-8")
    one_shot = root / "one_shot.duckdb"
    args = ["export", str(bundle), str(config)]
    check(forge([*args, str(one_shot), "--fmt", "duckdb"]) == 0, "export exits 0")
    check_warehouse(one_shot)

    drip = root / "drip.duckdb"
    for window in range(3):
        rc = forge([*args, str(drip), "--fmt", "duckdb", "--next"])
        check(rc == 0, f"--next window {window} exits 0")
    check_warehouse(drip)


def main() -> int:
    """Run the three sections over one temporary directory."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bundle = erase(root)
        check_conformance(bundle)
        export(root, bundle)
    print("\nSUCCESS: an empty bundle is written, conforms to C8 and exports")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
