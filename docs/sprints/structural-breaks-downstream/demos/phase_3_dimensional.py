#!/usr/bin/env python
"""
Demo: dimensional on a marked bundle.

1. The spanning fixture's dimensional proposal (`fabulexa-forge init`) exports
   each drifted spanning bundle (decision 18's five, written by a real
   `corrupt` run, so each carries `forge_corruption`) with exit 0: one notice
   per vanished column the proposal names, in the spec's exact text, and the
   output lacks the column. The same proposal on each unmarked copy prints
   today's error exactly (the identity baseline's recorded message).
2. On the bed world with `patient.prop__name` dropped, a dim keyed on that
   payload column is omitted with its foreign key (cascade notice); a dim
   filtered on it is empty; every fk value left in the export names a row of
   its target dim (no dangling reference).
3. On the bed world with `patient.prop__status` dropped, the type-2
   `dim_patient` keeps its declared columns and key, one version per patient
   from its creation, open-ended.
4. The identity harness compares equal to the committed baseline.

Exits non-zero on any step that does not hold.

Sprint: structural-breaks-downstream
Phase: 3

Run from the worktree root:
    uv run python \
        docs/sprints/structural-breaks-downstream/demos/phase_3_dimensional.py
"""

from __future__ import annotations

import contextlib
import csv
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import duckdb

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))
sys.path.insert(0, str(_REPO_ROOT / "tests" / "exporters"))

from _corrupted_bundles import (  # noqa: E402
    build_bed_bundles,
    build_spanning_bundles,
    unmarked_copy,
)

from fabulexa_forge import cli  # noqa: E402

_SPRINT_DIR = _REPO_ROOT / "docs" / "sprints" / "structural-breaks-downstream"
_BASELINE = _SPRINT_DIR / "demos" / "identity_baseline.json"
_TIMEOUT_SECONDS = 600

NOTICE = (
    "notice: table '{table}': column '{column}' is named by {site} but is absent"
    " from this corrupted bundle (base.json carries forge_corruption: a corrupt"
    " run dropped or renamed it, or the config misspells it); {result}"
)
"""The spec's notice text, as the CLI prints it."""

SPANNING_EXPECTED: dict[str, list[tuple[str, str, str, str]]] = {
    "customer_loyalty_renamed": [],
    "order_fulfilment_run_dropped": [
        ("records__order", "prop__run__fulfilment", "fact_order", "run__fulfilment")
    ],
    "courier_capacity_units_dropped": [
        ("records__courier", "prop__capacity__units", "dim_courier", "capacity__units")
    ],
    "depot_booking_horizon_renamed": [],
    "courier_name_renamed": [("records__courier", "prop__name", "dim_courier", "name")],
}
"""Per drifted bundle: (bundle table, vanished column, output table, output
column) the proposal names — a proposal naming no vanished column exports with
no notice."""

KEYED_ON_PAYLOAD = """
mode: dimensional
dimensional:
  tables:
    - name: dim_patient_by_name
      role: dim
      scd: type1
      source: {grain: records, kind: patient}
      key: [patient_name]
      columns:
        - {name: patient_name, from: prop__name}
        - {name: patient_id, from: record_id}
    - name: dim_named
      role: dim
      scd: type1
      source: {grain: records, kind: patient, filter: {prop__name: Alice}}
      key: [patient_id]
      columns:
        - {name: patient_id, from: record_id}
    - name: dim_patient
      role: dim
      scd: type1
      source: {grain: records, kind: patient}
      key: [patient_id]
      columns:
        - {name: patient_id, from: record_id}
        - {name: dob, from: prop__dob}
    - name: dim_bed
      role: dim
      scd: type1
      source: {grain: records, kind: bed}
      key: [bed_id]
      columns:
        - {name: bed_id, from: record_id}
        - {name: ward, from: prop__ward}
        - name: by_name_fk
          fk: {to: dim_patient_by_name, via: membership, property: capacity__holders}
        - name: named_fk
          fk: {to: dim_named, via: membership, property: capacity__holders}
        - name: patient_fk
          fk: {to: dim_patient, via: membership, property: capacity__holders}
"""
"""A dim keyed on the payload column `prop__name`, a dim filtered on it, and a
dim whose foreign keys point into each and into an intact dim."""

FK_TARGETS = {
    "by_name_fk": ("dim_patient_by_name", "patient_name"),
    "named_fk": ("dim_named", "patient_id"),
    "patient_fk": ("dim_patient", "patient_id"),
}
"""dim_bed's fk columns -> (target dim, its key column)."""


def _cli(args: list[str]) -> tuple[int, list[str]]:
    """Run the CLI in process; return (exit code, stderr lines)."""
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
        code = cli.main(args)
    return code, stderr.getvalue().splitlines()


def _export(bundle: Path, config: Path, out: Path) -> tuple[int, list[str]]:
    """`fabulexa-forge export --fmt csv`."""
    out.mkdir(parents=True)
    return _cli(["export", str(bundle), str(config), str(out), "--fmt", "csv"])


def _rows(path: Path) -> list[dict[str, str]]:
    """A CSV's rows."""
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _header(path: Path) -> list[str]:
    """A CSV's header."""
    with path.open(encoding="utf-8", newline="") as handle:
        return next(csv.reader(handle))


def _check(condition: bool, message: str) -> bool:
    """Print `message` as a pass or a failure; return `condition`."""
    print(f"  {'ok' if condition else 'FAIL'}: {message}")
    return condition


def spanning_step(work: Path) -> bool:
    """Step 1: the spanning proposal on each drifted bundle, marked and not."""
    print("1. the spanning proposal on each drifted bundle")
    (work / "spanning").mkdir()
    bundles = build_spanning_bundles(work / "spanning")
    proposal = work / "spanning_proposal.yaml"
    code, _ = _cli(["init", str(work / "spanning" / "clean"), str(proposal)])
    ok = _check(code == 0, "init --mode dimensional proposes a config")
    baseline = json.loads(_BASELINE.read_text(encoding="utf-8"))["cases"]
    for name, bundle in bundles.items():
        print(f" {name}")
        out = work / "out" / name
        code, stderr = _export(bundle, proposal, out)
        expected = [
            NOTICE.format(
                table=table,
                column=column,
                site=f"output table '{output}' column '{output_column}' (from)",
                result="omitted from the output",
            )
            for table, column, output, output_column in SPANNING_EXPECTED[name]
        ]
        for line in stderr:
            print(f"    {line}")
        ok &= _check(code == 0, "marked: exit 0")
        absent_lines = [line for line in stderr if "corrupted bundle" in line]
        ok &= _check(absent_lines == expected, f"{len(expected)} notice(s), exact")
        for _, _, output, output_column in SPANNING_EXPECTED[name]:
            ok &= _check(
                output_column not in _header(out / f"{output}.csv"),
                f"{output}.csv has no '{output_column}' column",
            )
        recorded = baseline[f"drifted/{name}/dimensional"]
        code, stderr = _export(
            unmarked_copy(bundle), proposal, out.with_name(f"{name}-u")
        )
        if "raised" in recorded:
            want = [f"ERROR: {recorded['raised'][1]}"]
            print(f"    unmarked: {stderr}")
            ok &= _check(code == 1 and stderr == want, "unmarked: today's error, exact")
        else:
            ok &= _check(code == 0 and stderr == [], "unmarked: exit 0, as today")
    return ok


def cascade_step(work: Path, bundles: dict[str, Path]) -> bool:
    """Step 2: a dim keyed on a dropped payload column, omitted with its fks."""
    print("2. a dim keyed on a dropped payload column (bed, prop__name dropped)")
    config = work / "keyed_on_payload.yaml"
    config.write_text(KEYED_ON_PAYLOAD, encoding="utf-8")
    out = work / "out" / "cascade"
    code, stderr = _export(bundles["patient_name_dropped"], config, out)
    for line in stderr:
        print(f"    {line}")
    ok = _check(code == 0, "exit 0")
    ok &= _check(
        not (out / "dim_patient_by_name.csv").exists(), "dim_patient_by_name omitted"
    )
    ok &= _check(
        any("into omitted table 'dim_patient_by_name'" in line for line in stderr),
        "the cascade notice names the omitted table",
    )
    ok &= _check(_rows(out / "dim_named.csv") == [], "dim_named (filtered) is empty")
    bed_header = _header(out / "dim_bed.csv")
    ok &= _check("by_name_fk" not in bed_header, "dim_bed has no by_name_fk")
    for row in _rows(out / "dim_bed.csv"):
        for fk_column in bed_header:
            if fk_column not in FK_TARGETS or row[fk_column] == "":
                continue
            target, key = FK_TARGETS[fk_column]
            keys = {target_row[key] for target_row in _rows(out / f"{target}.csv")}
            ok &= _check(
                row[fk_column] in keys,
                f"dim_bed {row['bed_id']}.{fk_column}={row[fk_column]} is a"
                f" {target} row",
            )
    return ok


def one_version_step(work: Path, bundles: dict[str, Path]) -> bool:
    """Step 3: dim_patient (type 2) with its versioning column dropped."""
    print("3. dim_patient (type 2) with prop__status dropped (bed proposal)")
    proposal = work / "bed_proposal.yaml"
    code, _ = _cli(["init", str(work / "bed" / "clean"), str(proposal)])
    ok = _check(code == 0, "init --mode dimensional proposes a config")
    bundle = bundles["patient_status_dropped"]
    out = work / "out" / "one_version"
    code, stderr = _export(bundle, proposal, out)
    for line in stderr:
        print(f"    {line}")
    ok &= _check(code == 0, "exit 0")
    ok &= _check(
        any("keeps one version per record" in line for line in stderr),
        "the one-version notice",
    )
    rows = _rows(out / "dim_patient.csv")
    for row in rows:
        print(f"    {row}")
    with duckdb.connect(str(bundle / "run.duckdb"), read_only=True) as conn:
        (patients,) = conn.execute("SELECT count(*) FROM records__patient").fetchone()
    ok &= _check(len(rows) == patients, f"one row per patient ({patients})")
    ok &= _check(
        all(row["valid_to"] == "" for row in rows), "every version is open-ended"
    )
    ok &= _check(
        "valid_from" in _header(out / "dim_patient.csv"), "declared columns kept"
    )
    return ok


def identity_step() -> bool:
    """Step 4: the identity harness compares equal to the baseline."""
    print("4. the identity harness")
    result = subprocess.run(
        [
            sys.executable,
            str(_SPRINT_DIR / "demos" / "identity_harness.py"),
            "compare",
        ],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=_TIMEOUT_SECONDS,
        check=False,
    )
    for line in result.stdout.splitlines():
        print(f"    {line}")
    return _check(result.returncode == 0, "identity compare: no difference")


def main() -> int:
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        ok = spanning_step(work)
        (work / "bed").mkdir()
        bed_bundles = build_bed_bundles(work / "bed")
        ok &= cascade_step(work, bed_bundles)
        ok &= one_version_step(work, bed_bundles)
    ok &= identity_step()
    if not ok:
        print("FAIL: a step did not hold")
        return 1
    print("SUCCESS: dimensional exports every marked bundle as well as it can")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
