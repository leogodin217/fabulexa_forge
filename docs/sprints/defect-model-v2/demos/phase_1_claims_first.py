#!/usr/bin/env python
"""
Demo: C18 reads a retyped run column through TRY_CAST AS BIGINT.

Builds two copies of the conformance spanning fixture with
`records__patient.prop__run__care` retyped to VARCHAR (in `run.duckdb` and in
`base.json`) — before this phase `validate` raised `RunDatabaseError` on such
an emit. On the first copy every value casts and C18 passes; on the second
patient a03's run is made non-numeric and C18 fails at that row, naming the
column.

Then lists the port-ledger entries phase 1 added (the `test_claim_<n>_...`
tests under `corrupters`), each with the claim it decides, and runs them with
`--runxfail` to show each fails on today's code.

Sprint: defect-model-v2
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/defect-model-v2/demos/phase_1_claims_first.py
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

sys.path.insert(0, str(Path.cwd() / "tests"))

from reader._fixtures_build import build_spanning_variant  # noqa: E402
from reader._spanning_variants import SpanningVariant, _retype_defect  # noqa: E402
from reader.test_conformance_run_cast import _non_numeric_defect  # noqa: E402

from fabulexa_forge.reader import CheckResult, open_emit, validate  # noqa: E402

if TYPE_CHECKING:
    from _support.sidecar_builder import Defect

_TABLE = "records__patient"
_COLUMN = "prop__run__care"
_ROW = "a03"
_LEDGER = Path("tests/port_ledger.yaml")
_CLAIM_TEST = re.compile(r"::test_claim_(\d+)_")
_FAILED = re.compile(r"^FAILED (\S+)", re.MULTILINE)


def _c18_on(root: Path, defect: Defect) -> CheckResult:
    """Build the spanning fixture with `defect` under root, validate it and
    return C18's result."""
    dest = root / defect.name
    dest.mkdir()
    build_spanning_variant(
        dest, SpanningVariant(defect=defect, clause=defect.name, fails=frozenset())
    )
    with open_emit(dest) as emit:
        report = validate(emit)
    return next(r for r in report.results if r.check == "C18")


def _show(title: str, result: CheckResult) -> None:
    """Print C18's verdict and messages under `title`."""
    print(f"--- {title}")
    print(f"C18 {'PASS' if result.passed else 'FAIL'}")
    for message in result.messages:
        print(f"  {message}")


def _claim_entries() -> dict[str, int]:
    """The ledger's `corrupters` claim-test entries, each with its claim."""
    ledger = yaml.safe_load(_LEDGER.read_text(encoding="utf-8"))
    entries: dict[str, int] = {}
    for node_id in ledger["corrupters"]:
        match = _CLAIM_TEST.search(node_id)
        if match is not None:
            entries[node_id] = int(match.group(1))
    return entries


def _failing_under_runxfail(node_ids: list[str]) -> set[str]:
    """The node ids pytest reports FAILED when run with `--runxfail`."""
    completed = subprocess.run(
        [sys.executable, "-m", "pytest", "--runxfail", "-q", "-rf", *node_ids],
        capture_output=True,
        text=True,
        check=False,
    )
    print(completed.stdout.strip().splitlines()[-1])
    return set(_FAILED.findall(completed.stdout))


def _show_ledger() -> int:
    """List phase 1's ledger entries by claim, run them, and return the count
    that did not fail."""
    entries = _claim_entries()
    print(f"--- {len(entries)} ledger entries phase 1 added")
    for node_id, claim in sorted(entries.items(), key=lambda item: item[::-1]):
        print(f"  claim {claim:>2}: {node_id.split('::', 1)[1]}")
    failing = _failing_under_runxfail(list(entries))
    not_failing = sorted(set(entries) - failing)
    for node_id in not_failing:
        print(f"  does not fail today: {node_id}")
    return len(not_failing)


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        casting = _c18_on(
            root, _retype_defect("varchar_casting", _TABLE, _COLUMN, "VARCHAR")
        )
        _show(f"{_TABLE}.{_COLUMN} retyped VARCHAR, every value casts", casting)
        broken = _c18_on(root, _non_numeric_defect(_TABLE, _COLUMN, _ROW))
        _show(f"{_TABLE}.{_COLUMN} VARCHAR, {_ROW}'s run made 'two'", broken)

    if not casting.passed:
        print("FAIL: C18 should pass while every run value casts")
        return 1
    expected = (
        f"table {_TABLE!r} record_id {_ROW!r}: {_COLUMN} 'two' does not cast to BIGINT"
    )
    if broken.passed or not any(expected in m for m in broken.messages):
        print(f"FAIL: C18 should fail with {expected!r}")
        return 1
    if _show_ledger():
        print("FAIL: every phase-1 ledger entry should fail today")
        return 1
    print("SUCCESS: validate returns on a VARCHAR run column; C18 passes while")
    print("every value casts and fails at the one non-numeric row; every phase-1")
    print("ledger entry fails today under --runxfail.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
