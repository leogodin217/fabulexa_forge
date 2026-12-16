#!/usr/bin/env python
"""
Demo: the same export writes the same README, byte for byte.

Exports the spanning fixture once per mode (dimensional, source, base), twice
each into its own directory and under its own string-hash seed, so text that
followed a set's order would differ. Compares the two READMEs of each mode.

Sprint: consumer-readme
Phase: 4

Run from the worktree root:
    uv run python docs/sprints/consumer-readme/demos/phase_4_cleanup.py
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.spanning import write_spanning  # noqa: E402

CONFIGS = {
    "dimensional": """
title: "Parcel shop: data warehouse"
mode: dimensional
date_dimension: {from: "2024-01-01", to: "2024-01-31"}
dimensional:
  tables:
    - name: dim_customer
      role: dim
      scd: type2
      source: {grain: records, kind: customer}
      key: [customer_id, valid_from]
      columns:
        - {name: customer_id, from: record_id}
        - {name: loyalty, from: prop__state__loyalty}
        - {name: valid_from, derived: {scd_window: valid_from}}
        - {name: valid_to, derived: {scd_window: valid_to}}
    - name: fact_order
      role: fact
      source: {grain: records, kind: order}
      key: [order_id]
      columns:
        - {name: order_id, from: record_id}
        - name: customer_id
          fk: {to: dim_customer, via: reference, path: [prop__customer]}
""",
    "source": """
title: "Parcel shop: application database"
mode: source
source:
  tables:
    - {name: customers, kind: customer}
    - {name: orders, kind: order}
    - name: courier_orders
      membership: {kind: courier, property: capacity__holders}
  events:
    name: change_log
    sources:
      - {kind: customer}
      - {kind: order}
""",
    "base": """
title: "Parcel shop: every record"
mode: base
""",
}
"""One export config per mode, by mode."""

HASH_SEEDS = ("1", "2")
"""The string-hash seed of each of a mode's two exports."""


def render(emit: Path, config: Path, mode: str, seed: str) -> bytes:
    """Export once as CSV in a fresh interpreter; the README it wrote."""
    out = config.parent / f"{mode}-{seed}"
    run = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from fabulexa_forge.cli import main; sys.exit(main())",
            *("export", str(emit), str(config), str(out), "--fmt", "csv"),
        ],
        env={**os.environ, "PYTHONHASHSEED": seed},
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, run.stderr
    return (out / f"{mode}-readme.md").read_bytes()


def main() -> int:
    """Render each mode's README twice and compare."""
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        emit = work / "emit"
        emit.mkdir()
        write_spanning(emit, None)
        for mode, text in CONFIGS.items():
            config = work / f"{mode}.yaml"
            config.write_text(text, encoding="utf-8")
            first, second = (render(emit, config, mode, seed) for seed in HASH_SEEDS)
            assert first == second, mode
            title = first.decode("utf-8").splitlines()[0]
            print(f"{mode}: {title!r}, {len(first)} bytes, identical twice")
    print(f"SUCCESS: {len(CONFIGS)} modes, each README the same bytes twice")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
