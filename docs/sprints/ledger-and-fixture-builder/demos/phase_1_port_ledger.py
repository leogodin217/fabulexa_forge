#!/usr/bin/env python
"""
Demo: the port ledger marks ledgered tests as strict expected failures and refuses
a stale id at collection.
Sprint: ledger-and-fixture-builder
Phase: 1

Run from the repo root:
    uv run python docs/sprints/ledger-and-fixture-builder/demos/phase_1_port_ledger.py
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[4]
LEDGER = REPO / "tests" / "port_ledger.yaml"

SCRATCH_TEST = """
def test_present():
    assert False
"""


def _pytest(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:randomly", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


def show_counts(ledger: dict[str, list[str]]) -> None:
    print("== Ledger entries per area ==")
    for area, ids in ledger.items():
        print(f"  {area:<16} {len(ids)}")
    print(f"  {'total':<16} {sum(len(ids) for ids in ledger.values())}")


def run_ledgered_reader_file(ledger: dict[str, list[str]]) -> bool:
    """Run one ledgered reader module; every ledgered test must report xfailed."""
    reader_ids = ledger["reader"]
    in_reader_dir = [i for i in reader_ids if i.startswith("tests/reader/")]
    module = in_reader_dir[0].partition("::")[0]
    listed = sorted(i for i in reader_ids if i.startswith(f"{module}::"))
    print(f"\n== Running {module} ({len(listed)} ledgered) ==")
    result = _pytest(REPO, "--tb=no", "-q", "-rxX", module)
    xfail_lines = [ln for ln in result.stdout.splitlines() if ln.startswith("XFAIL ")]
    for line in xfail_lines[:5]:
        print(f"  {line}")
    print(f"  ... {len(xfail_lines)} XFAIL lines; exit code {result.returncode}")
    reasoned = all(ln.endswith("- awaits the reader port") for ln in xfail_lines)
    return result.returncode == 0 and len(xfail_lines) == len(listed) and reasoned


def run_stale_ledger() -> bool:
    """Run pytest in a scratch project whose ledger lists a test that does not exist."""
    stale = "tests/test_scratch.py::test_gone"
    print(f"\n== Scratch ledger listing the stale id {stale} ==")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "pytest.ini").write_text("[pytest]\n")
        (root / "tests").mkdir()
        (root / "tests" / "test_scratch.py").write_text(SCRATCH_TEST)
        (root / "tests" / "port_ledger.yaml").write_text(
            yaml.safe_dump({"reader": [stale]})
        )
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-p", "_support.port_ledger", "tests"],
            cwd=root,
            env={**os.environ, "PYTHONPATH": str(REPO / "tests")},
            capture_output=True,
            text=True,
            check=False,
        )
    print(f"  exit code {result.returncode}; stderr: {result.stderr.strip()}")
    return result.returncode == 4 and stale in result.stderr


def main() -> int:
    ledger = yaml.safe_load(LEDGER.read_text())
    show_counts(ledger)
    if not run_ledgered_reader_file(ledger):
        print("FAIL: the ledgered reader tests did not all report xfailed")
        return 1
    if not run_stale_ledger():
        print("FAIL: the stale id was not refused at collection")
        return 1
    print("\nSUCCESS: ledgered tests xfail with their area's reason;")
    print("         a stale id is refused at collection")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
