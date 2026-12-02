#!/usr/bin/env python
"""
Demo: the spanning positive fixture and its phase-1 negative variants, built
in a temp dir and run through `validate`; each emit's failing-check set is
printed beside its expectation, and the spanning fixture must be `ok`.
Sprint: conformance-c1-c20
Phase: 1

Every emit is built by `tests/reader/_fixtures_build.build_all_fixtures` —
the spanning fixture plus one emit per `SPANNING_VARIANTS` entry (a named
`Defect` of the spanning fixture, its broken clause and exactly the checks it
fails), all written through the test tree's one fixture-emit authority
(`tests/_support/sidecar_builder.write_emit`).
Run from the repo root:
    uv run python docs/sprints/conformance-c1-c20/demos/phase_1_changed_checks.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

_REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO / "tests"))

from reader._fixtures_build import build_all_fixtures  # noqa: E402
from reader._spanning_variants import SPANNING_VARIANTS  # noqa: E402

from fabulexa_forge.reader import open_emit  # noqa: E402
from fabulexa_forge.reader.conformance import validate  # noqa: E402


def _failing(path: Path) -> tuple[bool, frozenset[str]]:
    """The emit's report verdict and the ids of the checks it fails."""
    with open_emit(path) as emit:
        report = validate(emit)
    return report.ok, frozenset(r.check for r in report.results if not r.passed)


def _render(checks: frozenset[str]) -> str:
    """A check-id set in check order, e.g. {C1, C15}."""
    return "{" + ", ".join(sorted(checks, key=lambda c: int(c[1:]))) + "}"


def main() -> int:
    expected = {"spanning": frozenset[str]()} | {
        v.defect.name: v.fails for v in SPANNING_VARIANTS
    }
    mismatches: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        built = build_all_fixtures(Path(tmp))
        print(f"built {len(built)} emits: spanning + {len(built) - 1} variants")
        spanning_ok = False
        for name, path in built.items():
            ok, failing = _failing(path)
            if name == "spanning":
                spanning_ok = ok
            mark = "ok " if failing == expected[name] else "BAD"
            print(
                f"  {mark} {name:<40} fails {_render(failing):<12} "
                f"expected {_render(expected[name])}"
            )
            if failing != expected[name]:
                mismatches.append(name)

    if not spanning_ok:
        print("FAIL: the spanning fixture's report is not ok")
        return 1
    if mismatches:
        print(f"FAIL: {len(mismatches)} emits fail other checks than expected")
        return 1
    print("SUCCESS: spanning passes every check; each variant fails exactly its set")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
