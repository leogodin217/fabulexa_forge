#!/usr/bin/env python
"""
Demo: S3's source tests rebuilt on the builder.
Sprint: source-columns-and-selection
Phase: 1

Builds `build_source_test_emit` (tests/exporters/source/_source_emits.py) and
the spanning fixture (tests/_support/spanning.py), plans and exports a source
config with one state table over each to DuckDB through `export_source`, and
prints each exported table's row count. Then prints how many ids of S3's five
rebuilt files remain in tests/port_ledger.yaml, each with the phase that
closes it (`CLOSING_PHASE`; an id the ledger step has not yet triaged prints
as such). Succeeds when the `visits` table exports 3 rows and the
`customers` table 2; exits non-zero otherwise.

Run from the repo root: uv run python
docs/sprints/source-columns-and-selection/demos/phase_1_source_tests_on_builder.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "tests"))

import duckdb
import yaml
from _support.spanning import write_spanning

from exporters.source._source_emits import build_source_test_emit
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.source.engine import export_source
from fabulexa_forge.reader.emit import open_emit

_REPO = Path(__file__).resolve().parents[4]

VISITS_CONFIG = """
mode: source
source:
  tables:
    - name: visits
      kind: visit
"""

CUSTOMERS_CONFIG = """
mode: source
source:
  tables:
    - name: customers
      kind: customer
"""

REBUILT_FILES = (
    "tests/exporters/source/test_plan.py",
    "tests/exporters/source/test_where_plan.py",
    "tests/exporters/source/test_renders.py",
    "tests/exporters/source/test_events_render.py",
    "tests/exporters/source/test_provenance.py",
)

CLOSING_PHASE: dict[str, int] = {}
"""Ledger id -> the phase whose gap it waits on (spec Decision 1)."""


def export_row_counts(emit_dir: Path, config_yaml: str, out: Path) -> dict[str, int]:
    """Plan and export one source config over an emit to DuckDB.

    Args:
        emit_dir: The emit directory.
        config_yaml: The export config, as YAML.
        out: The .duckdb file to create.

    Returns:
        Exported table name -> row count.
    """
    config = ExportConfig.model_validate(yaml.safe_load(config_yaml))
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        export_source(emit, config, out, "duckdb", anchor, lambda _notice: None, None)
    conn = duckdb.connect(str(out), read_only=True)
    try:
        names = [row[0] for row in conn.execute("SHOW TABLES").fetchall()]
        return {
            name: conn.execute(f'SELECT count(*) FROM "{name}"').fetchall()[0][0]
            for name in names
        }
    finally:
        conn.close()


def remaining_ledger_ids() -> list[str]:
    """The ledger's ids of the five rebuilt files, in ledger order."""
    ledger = yaml.safe_load((_REPO / "tests" / "port_ledger.yaml").read_text())
    return [
        node_id
        for ids in ledger.values()
        for node_id in ids
        if node_id.split("::", 1)[0] in REBUILT_FILES
    ]


def print_counts(label: str, counts: dict[str, int]) -> None:
    """Print one export's per-table row counts."""
    print(f"-- {label}")
    for name, count in counts.items():
        print(f"   {name}: {count} rows")


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source_emit = root / "source_emit"
        source_emit.mkdir()
        build_source_test_emit(source_emit)
        visits = export_row_counts(source_emit, VISITS_CONFIG, root / "visits.duckdb")

        spanning_emit = root / "spanning_emit"
        spanning_emit.mkdir()
        write_spanning(spanning_emit, None)
        customers = export_row_counts(
            spanning_emit, CUSTOMERS_CONFIG, root / "customers.duckdb"
        )

    print_counts("build_source_test_emit", visits)
    print_counts("spanning fixture", customers)

    remaining = remaining_ledger_ids()
    print(f"-- ledger ids of the five rebuilt files remaining: {len(remaining)}")
    for node_id in remaining:
        phase = CLOSING_PHASE.get(node_id)
        closer = f"phase {phase}" if phase is not None else "not yet triaged"
        print(f"   {node_id}  ({closer})")

    if visits.get("visits") != 3:
        print("FAIL: visits did not export 3 rows")
        return 1
    if customers.get("customers") != 2:
        print("FAIL: customers did not export 2 rows")
        return 1
    print("SUCCESS: source exports one state table over each builder emit")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
