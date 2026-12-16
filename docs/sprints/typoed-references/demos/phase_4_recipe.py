#!/usr/bin/env python
"""
Demo: the recipe `mistyped-reference`, read as a student reads it.

Writes the recipes' bed world, corrupts it with the published recipe and exports
it twice: with `doctor` keyed by number, then by `record_id`. Prints both
patients' doctor key beside the doctor's own, and asserts that the one misspelt
doctor is one orphan with one key, joining nothing in either export.

Sprint: typoed-references
Phase: 4

Run from the worktree root:
    uv run python docs/sprints/typoed-references/demos/phase_4_recipe.py
"""

from __future__ import annotations

import csv
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tests"))

from recipes._recipe_fixture import build_recipe_emit  # noqa: E402

from fabulexa_forge import cli  # noqa: E402

RECIPE = Path("examples/recipes/corrupt/mistyped-reference/config.yaml")

EXPORT_CONFIG = """
title: "Ward database"
mode: source
keys: {{doctor: {key}, patient: record_index, staff: record_index}}
source:
  tables:
    - {{name: doctor, kind: doctor}}
    - {{name: patient, kind: patient}}
    - {{name: staff, kind: staff}}
"""

DOCTOR_KEYS = {"record_index": "10", "record_id": "D001"}
"""Each key `doctor` takes here, and the misspelt doctor's value under it."""


def read_csv(path: Path) -> list[dict[str, str]]:
    """One exported table's rows."""
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def show_orphan(corrupted: Path) -> None:
    """Print the doctor's defects and check they share one orphan key."""
    manifest = json.loads((corrupted / "defects.json").read_text(encoding="utf-8"))
    doctors = [d for d in manifest["defects"] if d["rule"] == "upper_case_doctor"]
    print("\ndefects.json, the misspelt doctor:")
    for defect in doctors:
        patient = dict(defect["location"]["row"]["keys"])["record_id"]
        print(f"  {patient}  {defect['class']}  {defect['orphan_key']}")
    assert len(doctors) == 2
    assert doctors[0]["orphan_key"] == doctors[1]["orphan_key"]


def show_export(corrupted: Path, scratch: Path, key: str) -> None:
    """Export with `doctor` keyed by `key`, print the join and check it."""
    config = scratch / f"{key}.yaml"
    config.write_text(EXPORT_CONFIG.format(key=key), encoding="utf-8")
    out = scratch / key
    out.mkdir()
    code = cli.main(["export", str(corrupted), str(config), str(out), "--fmt", "csv"])
    assert code == 0

    held = {row["id"]: row["name"] for row in read_csv(out / "doctor.csv")}
    print(f"\nkeys: {{doctor: {key}}}")
    print(f"  doctor.csv   {held}")
    for row in read_csv(out / "patient.csv"):
        named = row["doctor_id"]
        print(
            f"  patient.csv  {row['name']:6} doctor_id={named}  joins {held.get(named)}"
        )
        assert named == DOCTOR_KEYS[key]
        assert named not in held


def main() -> int:
    """Run the demonstration."""
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        emit = scratch / "emit"
        build_recipe_emit(emit)
        corrupted = scratch / "corrupted"
        code = cli.main(
            ["corrupt", str(emit), "--config", str(RECIPE), "--out", str(corrupted)]
        )
        assert code == 0
        show_orphan(corrupted)
        for key in DOCTOR_KEYS:
            show_export(corrupted, scratch, key)
    print("\nSUCCESS: two patients, one misspelt doctor, one shared key")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
