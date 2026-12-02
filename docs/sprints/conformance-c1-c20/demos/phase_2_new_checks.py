#!/usr/bin/env python
"""
Demo: the five new checks (C12, C17, C18, C19, C20). Builds the spanning
positive fixture and the phase-2 negative variants in a temp dir, prints the
nineteen-check report for spanning (ids C1..C13 then C15..C20, every one
passing), then each variant's failing-check set beside its expectation.
Sprint: conformance-c1-c20
Phase: 2

Every emit is built by `tests/reader/_fixtures_build` — the spanning fixture
plus one emit per phase-2 `SPANNING_VARIANTS` entry (a named `Defect` of the
spanning fixture whose name starts with the check it breaks), all written
through the test tree's one fixture-emit authority
(`tests/_support/sidecar_builder.write_emit`).
Run from the repo root:
    uv run python docs/sprints/conformance-c1-c20/demos/phase_2_new_checks.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

_REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO / "tests"))

from reader._fixtures_build import (  # noqa: E402
    build_spanning,
    build_spanning_variant,
)
from reader._spanning_variants import SPANNING_VARIANTS  # noqa: E402

from fabulexa_forge.reader import open_emit  # noqa: E402
from fabulexa_forge.reader.conformance import ConformanceReport, validate  # noqa: E402

# The procedure's clause ids: C1..C13, then C15..C20 (C14 is vacant).
EXPECTED_IDS = tuple(f"C{n}" for n in (*range(1, 14), *range(15, 21)))

# The variant-name prefixes of the checks this phase adds.
NEW_CHECK_PREFIXES = ("c12_", "c17_", "c18_", "c19_", "c20_")


def _report(path: Path) -> ConformanceReport:
    """The emit's conformance report."""
    with open_emit(path) as emit:
        return validate(emit)


def _render(checks: frozenset[str]) -> str:
    """A check-id set in check order, e.g. {C1, C12}."""
    return "{" + ", ".join(sorted(checks, key=lambda c: int(c[1:]))) + "}"


def _spanning_ok(root: Path) -> bool:
    """Build spanning, print its nineteen-check report, and judge it."""
    spanning = root / "spanning"
    spanning.mkdir()
    build_spanning(spanning)
    report = _report(spanning)
    print("spanning fixture report:")
    for result in report.results:
        verdict = "pass" if result.passed else "FAIL"
        print(f"  {result.check:<4} {verdict}  skips={len(result.skips)}")
    ids = tuple(result.check for result in report.results)
    if ids != EXPECTED_IDS:
        print(f"FAIL: report ids {ids} != {EXPECTED_IDS}")
        return False
    if not report.ok:
        print("FAIL: the spanning fixture's report is not ok")
        return False
    return True


def main() -> int:
    variants = [
        v for v in SPANNING_VARIANTS if v.defect.name.startswith(NEW_CHECK_PREFIXES)
    ]
    mismatches: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        if not _spanning_ok(root):
            return 1
        print(f"\n{len(variants)} phase-2 variants:")
        for variant in variants:
            path = root / variant.defect.name
            path.mkdir()
            build_spanning_variant(path, variant)
            failing = frozenset(r.check for r in _report(path).results if not r.passed)
            mark = "ok " if failing == variant.fails else "BAD"
            print(
                f"  {mark} {variant.defect.name:<44} fails {_render(failing):<12} "
                f"expected {_render(variant.fails)}"
            )
            if failing != variant.fails:
                mismatches.append(variant.defect.name)

    if mismatches:
        print(f"FAIL: {len(mismatches)} variants fail other checks than expected")
        return 1
    print(
        "SUCCESS: spanning passes all nineteen checks; each phase-2 variant "
        "fails exactly its set"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
