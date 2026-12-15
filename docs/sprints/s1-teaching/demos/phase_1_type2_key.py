#!/usr/bin/env python
"""
Demo: a foreign key into a type-2 dimension names the entity, and the readme
each dimensional export ships says how to pick one of its versions.

On the bed world (patient p001 goes pending, active, discharged; p002 stays
pending), through the CLI: `dim_patient` is type 2 on `status` and
`fact_status_change` carries its key on each of the 4 status changes.

1. The exported readme says the key names the entity and gives both conditions.
2. The key alone joins the 4 facts to 10 rows, one per version.
3. With `valid_to IS NULL`, 4 rows, each on the patient's current version.
4. With the validity interval, 4 rows, each on the version of the fact's time.

Exits non-zero on any step that does not hold.

Sprint: s1-teaching
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/s1-teaching/demos/phase_1_type2_key.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import duckdb

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from recipes._recipe_fixture import build_recipe_emit  # noqa: E402

from fabulexa_forge.cli import main as forge_main  # noqa: E402

CONFIG = """
mode: dimensional
dimensional:
  tables:
    - name: dim_patient
      role: dim
      scd: type2
      source: {grain: records, kind: patient}
      key: [patient_id, valid_from]
      columns:
        - {name: patient_id, from: record_id}
        - {name: status, from: prop__status}
        - {name: valid_from, derived: {scd_window: valid_from}}
        - {name: valid_to, derived: {scd_window: valid_to}}
    - name: fact_status_change
      role: fact
      source: {grain: history_point, kind: patient, property: status}
      key: [patient_id, changed_at]
      columns:
        - {name: patient_id, fk: {to: dim_patient, via: reference}}
        - {name: changed_at, derived: {timestamp: {source: sim_time}}}
        - {name: status, from: value}
"""

README_SAYS = (
    "A foreign key into an SCD-2 dimension names the entity, not one of its versions",
    "`valid_to IS NULL` for the entity's current attributes",
    "validity-interval join above for its attributes as of the fact",
)

JOIN = """
SELECT f.patient_id, f.status AS fact_status, d.status AS dim_status
FROM fact_status_change AS f
JOIN dim_patient AS d
  ON d.patient_id = f.patient_id {condition}
ORDER BY f.patient_id, f.changed_at, d.valid_from
"""

CURRENT = "AND d.valid_to IS NULL"

AS_OF_FACT = """
 AND d.valid_from <= f.changed_at
 AND (f.changed_at < d.valid_to OR d.valid_to IS NULL)"""

KEY_ALONE_ROWS = [
    ("p001", "pending", "pending"),
    ("p001", "pending", "active"),
    ("p001", "pending", "discharged"),
    ("p001", "active", "pending"),
    ("p001", "active", "active"),
    ("p001", "active", "discharged"),
    ("p001", "discharged", "pending"),
    ("p001", "discharged", "active"),
    ("p001", "discharged", "discharged"),
    ("p002", "pending", "pending"),
]

CURRENT_ROWS = [
    ("p001", "pending", "discharged"),
    ("p001", "active", "discharged"),
    ("p001", "discharged", "discharged"),
    ("p002", "pending", "pending"),
]

AS_OF_FACT_ROWS = [
    ("p001", "pending", "pending"),
    ("p001", "active", "active"),
    ("p001", "discharged", "discharged"),
    ("p002", "pending", "pending"),
]


def _readme_holds(readme: Path) -> bool:
    """Print each sentence looked for in `readme`; whether all are there."""
    print("== 1. what the readme says ==")
    text = " ".join(readme.read_text(encoding="utf-8").split())
    for sentence in README_SAYS:
        print(f"   {'found' if sentence in text else 'MISSING'}: {sentence}")
    return all(sentence in text for sentence in README_SAYS)


def _join_holds(
    title: str, warehouse: Path, condition: str, expected: list[tuple[str, str, str]]
) -> bool:
    """Print the facts joined to the dimension on the key and `condition`;
    whether the rows are `expected`."""
    with duckdb.connect(str(warehouse), read_only=True) as conn:
        rows = conn.execute(JOIN.format(condition=condition)).fetchall()
    print(f"== {title}: {len(rows)} rows ==")
    print("   (patient, status on the fact, status on the dimension)")
    for row in rows:
        print("  ", row)
    return rows == expected


def main() -> int:
    """Run the steps; 0 when every one holds."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        emit_dir = root / "emit"
        emit_dir.mkdir()
        build_recipe_emit(emit_dir)
        config_path = root / "dimensional.yaml"
        config_path.write_text(CONFIG, encoding="utf-8")
        warehouse = root / "ward.duckdb"
        args = [str(emit_dir), str(config_path), str(warehouse), "--fmt", "duckdb"]
        if forge_main(["export", *args]) != 0:
            print("FAIL: the export was refused")
            return 1

        ok = _readme_holds(root / "ward-dimensional-readme.md")
        ok &= _join_holds("2. the key alone", warehouse, "", KEY_ALONE_ROWS)
        ok &= _join_holds("3. the current version", warehouse, CURRENT, CURRENT_ROWS)
        ok &= _join_holds(
            "4. the version as of the fact", warehouse, AS_OF_FACT, AS_OF_FACT_ROWS
        )

    if not ok:
        print("FAIL: a step did not hold")
        return 1
    print("SUCCESS: each join the readme gives returns one row per fact")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
