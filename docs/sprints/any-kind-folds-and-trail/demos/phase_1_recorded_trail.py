#!/usr/bin/env python
"""
Demo: the recorded-trail resident over the shared spanning fixture.
Sprint: any-kind-folds-and-trail
Phase: 1

Writes the spanning fixture (tests/_support/spanning.py) and prints, per
customer, created_sim_time, the physical last_mutation_sim_time and the
end-of-tape recorded trail (k02: 15, 70, 15). Composes the end entry point over
the truncated tape at T = 45 and checks it equals the horizoned entry point at
45 and the truncated records relation's last_mutation_sim_time. On
DUPLICATED_K01_ROW, checks both entry points hold one row per record_id while
records__customer holds three rows. Exits non-zero on any mismatch.

Run from the repo root: uv run python
docs/sprints/any-kind-folds-and-trail/demos/phase_1_recorded_trail.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "tests"))

from _support.spanning import DUPLICATED_K01_ROW, write_spanning

from fabulexa_forge.derivations import (
    build_recorded_trail_at_sql,
    build_recorded_trail_end_sql,
    open_truncated_tape,
)
from fabulexa_forge.exporters.base_relations import shadow_base_relations
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from fabulexa_forge.reader.emit import Emit

FORK_PATH = "trunk"
AT = 45
EXPECTED_CUSTOMERS = {"k01": (0, 40, 40), "k02": (15, 70, 15)}


def _rows(emit: Emit, sql: str) -> list[tuple[object, ...]]:
    """`sql`'s rows, sorted."""
    return sorted(emit.query(sql, ()), key=repr)


def _customer_table(emit: Emit) -> dict[str, tuple[object, object, object]]:
    """record_id -> (created, physical last_mutation, end trail) per customer."""
    trail = dict(_rows(emit, build_recorded_trail_end_sql(FORK_PATH, "customer")))
    physical = _rows(
        emit,
        "SELECT record_id, created_sim_time, last_mutation_sim_time"
        ' FROM "records__customer"',
    )
    return {str(rid): (created, last, trail[rid]) for rid, created, last in physical}


def _truncation_agrees(emit: Emit) -> bool:
    """Print and check the three trail readings at T = AT for customer."""
    tape = open_truncated_tape(emit.sidecar, FORK_PATH, AT)
    end_over_tape = _rows(
        emit,
        shadow_base_relations(
            build_recorded_trail_end_sql(FORK_PATH, "customer"), tape.base_relations
        ),
    )
    at = _rows(emit, build_recorded_trail_at_sql(FORK_PATH, "customer", AT))
    truncated = _rows(
        emit,
        shadow_base_relations(
            'SELECT record_id, last_mutation_sim_time FROM "records__customer"',
            tape.base_relations,
        ),
    )
    print(f"T = {AT}: end-over-truncated {end_over_tape}")
    print(f"T = {AT}: at entry point     {at}")
    print(f"T = {AT}: truncated records  {truncated}")
    return end_over_tape == at == truncated


def _duplicated_agrees(emit_dir: Path) -> bool:
    """Print and check both entry points on the row-duplicated emit."""
    with open_emit(emit_dir) as emit:
        physical = _rows(emit, 'SELECT count(*) FROM "records__customer"')
        end = _rows(emit, build_recorded_trail_end_sql(FORK_PATH, "customer"))
        at = _rows(emit, build_recorded_trail_at_sql(FORK_PATH, "customer", 100))
    print(f"DUPLICATED_K01_ROW: records__customer rows {physical[0][0]}")
    print(f"DUPLICATED_K01_ROW: end {end}, at 100 {at}")
    return physical == [(3,)] and end == at == [("k01", 40), ("k02", 15)]


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        positive, duplicated = Path(tmp) / "positive", Path(tmp) / "duplicated"
        positive.mkdir()
        duplicated.mkdir()
        write_spanning(positive, None)
        write_spanning(duplicated, DUPLICATED_K01_ROW)
        with open_emit(positive) as emit:
            customers = _customer_table(emit)
            print("customer: created, physical last_mutation, end trail")
            for rid, values in sorted(customers.items()):
                print(f"  {rid}: {values}")
            ok = customers == EXPECTED_CUSTOMERS
            ok = _truncation_agrees(emit) and ok
        ok = _duplicated_agrees(duplicated) and ok
    if not ok:
        print("FAILURE: a recorded-trail reading disagrees")
        return 1
    print("SUCCESS: the recorded trail agrees across entry points and the tape")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
