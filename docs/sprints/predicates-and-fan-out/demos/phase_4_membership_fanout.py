#!/usr/bin/env python
"""
Demo: the membership edge yields one row per (owner, member).

On the probe's fixture emit (`engine__team` owners over `person` members,
element `elem__role`): t01 holds lead p001 twice and coach p002 twice, t02
holds two distinct leads, t03 holds three lead rows of two members (p003,
p001, p003) and coach p001, t04 holds none. Exported in dimensional under
the embedded YAML (`_support/fanout_emit.FANOUT_CONFIG`):

1. The one-edge fact `fact_lead` drops from 8 rows (one per membership row)
   to 6; the two-edge fact `fact_lead_coach` from 10 to 6. No FK value
   changes: the kept rows are the old rows' distinct rows.
2. t03's leads arrive in first-join order: p003 before p001.
3. The records-grain dimension `dim_team` over the coach edge no longer
   repeats t01's key.
4. The point-in-time membership FK yields at most one row per person.

Exits non-zero on any step that does not hold.

Sprint: predicates-and-fan-out
Phase: 4

Run from the worktree root:
    uv run python \
        docs/sprints/predicates-and-fan-out/demos/phase_4_membership_fanout.py
"""

from __future__ import annotations

import sys
import tempfile
from collections import Counter
from pathlib import Path

import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.dimensional_export import (  # noqa: E402
    DimensionalTables,
    export_dimensional_tables,
)
from _support.fanout_emit import FANOUT_CONFIG, write_fanout_emit  # noqa: E402

#: The rows one per membership row (the edge before this phase) delivered.
_BEFORE = {
    "fact_lead": [
        ("t01", "p001"),
        ("t01", "p001"),
        ("t02", "p001"),
        ("t02", "p002"),
        ("t03", "p003"),
        ("t03", "p001"),
        ("t03", "p003"),
        ("t04", None),
    ],
    "fact_lead_coach": [
        *[("t01", "p001", "p002")] * 4,
        ("t02", "p001", None),
        ("t02", "p002", None),
        ("t03", "p003", "p001"),
        ("t03", "p001", "p001"),
        ("t03", "p003", "p001"),
        ("t04", None, None),
    ],
}


def values(tables: DimensionalTables, table: str) -> list[tuple[object, ...]]:
    """`table`'s rows as value tuples, in delivery order."""
    return [tuple(row.values()) for row in tables.rows[table]]


def check(condition: bool, message: str) -> None:
    """Print `message` as OK, or exit with it as FAIL."""
    if not condition:
        raise SystemExit(f"FAIL: {message}")
    print(f"OK: {message}")


def counts_step(tables: DimensionalTables) -> None:
    """Step 1: 8 -> 6 and 10 -> 6, the kept rows the old distinct rows."""
    for table, before in _BEFORE.items():
        after = values(tables, table)
        check(
            len(after) == 6 and set(after) == set(before) and len(set(after)) == 6,
            f"{table}: {len(before)} -> {len(after)} rows, each old distinct row once",
        )


def order_step(tables: DimensionalTables) -> None:
    """Step 2: t03's leads in first-join order."""
    t03 = [lead for team, lead in values(tables, "fact_lead") if team == "t03"]
    check(t03 == ["p003", "p001"], f"t03's leads in first-join order: {t03}")


def dimension_step(tables: DimensionalTables) -> None:
    """Step 3: the fanned dimension's key no longer repeats."""
    keys = Counter(row["team_id"] for row in tables.rows["dim_team"])
    check(
        set(keys.values()) == {1},
        f"dim_team keys unique ({dict(keys)}; t01 was twice)",
    )


def point_in_time_step(tables: DimensionalTables) -> None:
    """Step 4: the as_of FK yields at most one row per grain row."""
    rows = values(tables, "fact_person_team")
    check(
        rows == [("p001", "t01"), ("p002", "t02"), ("p003", None)],
        f"fact_person_team one row per person: {rows}",
    )


def main() -> int:
    print(FANOUT_CONFIG)
    with tempfile.TemporaryDirectory() as tmp:
        emit_dir = Path(tmp) / "emit"
        emit_dir.mkdir()
        write_fanout_emit(emit_dir)
        tables = export_dimensional_tables(emit_dir, yaml.safe_load(FANOUT_CONFIG))
    counts_step(tables)
    order_step(tables)
    dimension_step(tables)
    point_in_time_step(tables)
    print("SUCCESS: the membership edge is one row per (owner, member)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
