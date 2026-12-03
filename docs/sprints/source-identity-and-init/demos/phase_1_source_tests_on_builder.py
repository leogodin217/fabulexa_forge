#!/usr/bin/env python
"""
Demo: S4's source tests rebuilt on the builder — the election emit over
declared types exports through `mode: source`, and the ledger's `source`
area keeps only `test_init.py`'s ids.
Sprint: source-identity-and-init
Phase: 1

Run from the repo root:
    uv run python \
        docs/sprints/source-identity-and-init/demos/phase_1_source_tests_on_builder.py
"""

from __future__ import annotations

import csv
import sys
import tempfile
from pathlib import Path

import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from exporters.source._source_emits import (  # noqa: E402
    MEMBERS_PROPERTY,
    build_source_election_emit,
)
from fabulexa_forge.cli import main  # noqa: E402

SAMPLE_CONFIG = f"""
mode: source
keys:
  device: presentation_id
  order: presentation_id
source:
  tables:
    - name: device
      kind: device
    - name: order
      kind: order
    - name: order_party
      membership: {{kind: order, property: {MEMBERS_PROPERTY}}}
"""

_LEDGER = _REPO_ROOT / "tests" / "port_ledger.yaml"
_EXPECTED_TABLES = ("device", "order", "order_party")


def _print_tables(out: Path) -> None:
    """Print every exported CSV table's header and rows."""
    for name in _EXPECTED_TABLES:
        with (out / f"{name}.csv").open(newline="") as handle:
            rows = list(csv.reader(handle))
        print(f"\n== {name}.csv ({len(rows) - 1} rows)")
        for row in rows:
            print("  " + ", ".join(row))


def _source_ledger_ids() -> list[str]:
    """The ids still listed under the ledger's `source` area."""
    ledger = yaml.safe_load(_LEDGER.read_text())
    return list(ledger.get("source") or [])


def main_demo() -> int:
    """Build the election emit, export it to CSV, and report the ledger."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "emit").mkdir()
        emit_dir = build_source_election_emit(root / "emit")
        config_path = root / "source.yaml"
        config_path.write_text(SAMPLE_CONFIG)
        out = root / "out"
        out.mkdir()
        code = main(
            ["export", str(emit_dir), str(config_path), str(out), "--fmt", "csv"]
        )
        if code != 0:
            print(f"FAIL: export exited {code}")
            return 1
        _print_tables(out)

    ids = _source_ledger_ids()
    print(f"\n== `source:` ids still in the ledger: {len(ids)}")
    for test_id in ids:
        print("  " + test_id)
    stray = [
        i for i in ids if not i.startswith("tests/exporters/source/test_init.py::")
    ]
    if stray:
        print(f"FAIL: {len(stray)} source id(s) outside test_init.py remain")
        return 1
    print(
        "\nSUCCESS: election emit exported over declared types;"
        " only test_init.py's ids remain"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main_demo())
