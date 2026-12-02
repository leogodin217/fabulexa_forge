#!/usr/bin/env python
"""
Demo: any-kind references on the truncated tape, over the spanning fixture.
The tape is opened before 20 (T=15), at two horizons between 20 and 60 (T=30,
T=50) and at the slice; records__engine__decision shows ref_kind__subject /
ref_index__subject beside the constant subject, and records__engine__queue
shows q02's tracked head split from `order:o03` at T=30 and `customer:k02` at
the slice. At each horizon each relation's column list equals the truncated
sidecar's.
Sprint: dimensional-reference-edges
Phase: 1

Run from the worktree root with `uv run python <this file>`.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

_TESTS = Path(__file__).resolve().parents[4] / "tests"
sys.path.insert(0, str(_TESTS))

from exporters.dimensional._spanning import write_dimensional_spanning  # noqa: E402
from fabulexa_forge.derivations.guard import require_single_branch  # noqa: E402
from fabulexa_forge.derivations.truncated_tape import open_truncated_tape  # noqa: E402
from fabulexa_forge.exporters.base_relations import (  # noqa: E402
    shadow_base_relations,
)
from fabulexa_forge.reader import open_emit  # noqa: E402

#: The horizons shown: before 20, two between 20 and 60, and the slice (100).
HORIZONS: tuple[int, ...] = (15, 30, 50, 100)
TABLES: tuple[str, ...] = ("records__engine__decision", "records__engine__queue")


def _show(emit_dir: Path, at_sim_time: int) -> bool:
    """Print both tables at one horizon; True iff column lists agree."""
    agree = True
    with open_emit(emit_dir) as emit:
        fork_path = require_single_branch(emit.sidecar)
        tape = open_truncated_tape(emit.sidecar, fork_path, at_sim_time)
        print(f"\n=== T = {at_sim_time} ===")
        for table in TABLES:
            expected = [c.name for c in tape.sidecar.columns(table)]
            shown = [
                c
                for c in expected
                if c == "record_id" or c.startswith(("prop__", "ref_"))
            ]
            sql = shadow_base_relations(f'SELECT * FROM "{table}"', tape.base_relations)
            described = emit.query(f"DESCRIBE {sql}", ())
            actual = [str(row[0]) for row in described]
            projection = ", ".join(f'"{c}"' for c in shown)
            rows = emit.query(
                f'SELECT {projection} FROM ({sql}) ORDER BY "record_id"', ()
            )
            print(f"{table}: {', '.join(shown)}")
            for row in rows:
                print("   ", row)
            match = actual == expected
            agree = agree and match
            print(f"    column list equals truncated sidecar: {match}")
    return agree


def main() -> int:
    """Run the demonstration."""
    with tempfile.TemporaryDirectory() as tmp:
        emit_dir = Path(tmp)
        write_dimensional_spanning(emit_dir, None)
        results = [_show(emit_dir, t) for t in HORIZONS]
    if not all(results):
        print("FAILURE: a relation's column list differs from the truncated sidecar")
        return 1
    print("\nSUCCESS: the truncated tape carries any-kind references")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
