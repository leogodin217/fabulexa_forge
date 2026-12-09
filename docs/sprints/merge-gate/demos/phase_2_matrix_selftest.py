#!/usr/bin/env python
"""
Demo: the merge-gate matrix runs end to end on a synthetic world.

  (a) The bed world (`tests/recipes/_recipe_fixture.py`) is built into a temp
      examples root beside one curated config (a dimensional star, below).
  (b) `tools/merge_gate.py` runs over that root with no wrap: validate, the
      curated dimensional row, the `init` source and stream rows, the bare
      base row, `corrupt-every-op` and `corrupted-source`. Its exit is 0, the
      committed-format table is printed, every row of `matrix.tsv` is clean,
      every export and stream has a profile page, `corrupt-every-op`
      injected defects from twelve of twelve operations (all twelve
      targeted), and the source and base rows' scd2 and refs cells read
      none-declared.
  (c) One row re-run through `run_row` with a peak bound of 0.001 GiB is not
      clean, and its cause names the peak.

Exit 0 only when every claim holds.

Sprint: merge-gate
Phase: 2

Run from the worktree root:
  uv run python docs/sprints/merge-gate/demos/phase_2_matrix_selftest.py
"""

from __future__ import annotations

import csv
import importlib.util
import subprocess
import sys
import tempfile
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "tests"))

from recipes._recipe_fixture import build_recipe_emit  # noqa: E402

WORLD = "bed"

#: The world's one curated config: a type-1 doctor dimension over the bed
#: world.
CURATED_DIMENSIONAL = """\
mode: dimensional

dimensional:
  tables:
    - name: dim_doctor
      role: dim
      scd: type1
      source:
        grain: records
        kind: doctor
      key: [doctor_id]
      columns:
        - name: doctor_id
          from: record_id
        - name: name
          from: prop__name
"""

EXPECTED_ROWS = [
    ("validate", "none"),
    ("dimensional", "curated"),
    ("source", "init"),
    ("base", "bare"),
    ("stream", "init"),
    ("corrupt-every-op", "generated"),
    ("corrupted-source", "init"),
]
PROFILED_ROWS = {"dimensional", "source", "base", "stream", "corrupted-source"}
#: The scd2 and refs cells of a row whose config declares nothing they check.
NOTHING_DECLARED = "PASS(none-declared)"
TOOL = ROOT / "tools" / "merge_gate.py"


def load_runner() -> ModuleType:
    """`tools/merge_gate.py` as a module (tools/ is not a package)."""
    spec = importlib.util.spec_from_file_location("merge_gate", TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["merge_gate"] = module
    spec.loader.exec_module(module)
    return module


def build_examples(root: Path) -> Path:
    """A temp examples root holding the bed world and its curated config."""
    world = root / "examples" / WORLD
    build_recipe_emit(world / "bundle")
    (world / "dimensional.yaml").write_text(CURATED_DIMENSIONAL, encoding="utf-8")
    return root / "examples"


def check_matrix(report: Path) -> list[str]:
    """Every failed claim about the committed table."""
    with (report / "matrix.tsv").open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    failures: list[str] = []
    found = [(r["row"], r["config_kind"]) for r in rows]
    if found != EXPECTED_ROWS:
        failures.append(f"rows {found} != {EXPECTED_ROWS}")
    for r in rows:
        if r["clean"] != "yes":
            failures.append(f"{r['world']}/{r['row']} is not clean: {r}")
        if r["row"] in PROFILED_ROWS and not (report / r["profile"]).is_file():
            failures.append(f"{r['row']}: no profile page at {r['profile']}")
    every_op = [r for r in rows if r["row"] == "corrupt-every-op"]
    full = "coverage: 12/12 injected (12 targeted)"
    if not every_op or full not in every_op[0]["notes"]:
        failures.append(f"corrupt-every-op did not inject from 12 of 12: {every_op}")
    for r in rows:
        if r["row"] in ("source", "base"):
            cells = dict(cell.split("=", 1) for cell in r["gates"].split())
            if {cells["scd2"], cells["refs"]} != {NOTHING_DECLARED}:
                failures.append(f"{r['row']}: scd2/refs not none-declared: {cells}")
    return failures


def check_peak_bound(runner: ModuleType, work: Path, report: Path) -> list[str]:
    """Re-run the validate row with a 0.001 GiB bound; it must not be clean."""
    row = runner.MatrixRow(WORLD, "validate", "none", None, ())
    result = runner.run_row(row, work, report, [], 0.001, runner.STEP_TIMEOUT_S)
    causes = runner.causes(result, 0.001)
    print(f"  validate at a 0.001 GiB bound: peak {result.peak_gib:.3f} GiB, {causes}")
    if runner.clean(result, 0.001):
        return ["validate is clean under a 0.001 GiB bound"]
    if not any("peak" in cause for cause in causes):
        return [f"the cause names no peak: {causes}"]
    return []


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        examples = build_examples(root)
        work, report = root / "work", root / "report"
        print("== merge_gate.py over the bed world (no wrap)")
        proc = subprocess.run(
            [sys.executable, str(TOOL), "--work", str(work), "--report", str(report)]
            + ["--examples", str(examples)],
            capture_output=True,
            text=True,
            check=False,
        )
        print(proc.stdout)
        failures = [] if proc.returncode == 0 else [f"exit {proc.returncode}"]
        failures += check_matrix(report)
        print("== one row re-run with a peak bound of 0.001 GiB")
        failures += check_peak_bound(load_runner(), work, report)
    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print(
        "SUCCESS: every row clean, 12 of 12 operations injected, scd2/refs"
        " none-declared off the dimensional row, the peak bound bites"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
