#!/usr/bin/env python
"""
Demo: the self-check -- every failing check on a corrupted emit is declared, or
the run refuses before `defects.json` is written.

First runs one `dangle_reference` (a single C17 defect) on the bed world twice:

  - as shipped: the run succeeds, `defects.json` is written, and `validate`'s
    failing set on the output equals the declared union;
  - through a resolver double that drops C17 from the one draft (declaring
    `none` instead), patched onto the engine's resolver reference inside this
    demo: the run raises `CorruptError` naming C17, `run.duckdb` and `base.json`
    are in `out_dir`, and `defects.json` is not.

Then runs every golden corrupt case (each run now self-checks its output) and
prints, per case, `validate`'s failing set and the declared union. A case whose
self-check refuses is a finding and the demo exits non-zero.

Sprint: defect-model-v2
Phase: 6

Run from the worktree root:
    uv run python docs/sprints/defect-model-v2/demos/phase_6_self_check.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

sys.path.insert(0, str(Path.cwd() / "tests"))

from corrupters._golden_cases import (  # noqa: E402
    BED_WORLD,
    GOLDEN_CASES,
    build_fixture_emits,
)

from fabulexa_forge.config.models import CorruptConfig  # noqa: E402
from fabulexa_forge.corrupters import engine  # noqa: E402
from fabulexa_forge.corrupters.manifest import DefectRecord  # noqa: E402
from fabulexa_forge.errors import CorruptError  # noqa: E402
from fabulexa_forge.reader.conformance import validate  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

if TYPE_CHECKING:
    from fabulexa_forge.corrupters.impact.drafts import ResolutionScope

_ONE_DANGLE = CorruptConfig.model_validate(
    {
        "seed": 7,
        "operations": [
            {
                "kind": "dangle_reference",
                "target": {
                    "table": "records__patient",
                    "columns": ["prop__doctor_id"],
                },
                "amount": {"count": 1},
            }
        ],
    }
)
_DROPPED = "C17"
_SENTINELS = frozenset({"contract-only", "none"})
_REAL_RESOLVE = engine.resolve_impacts
_EXPECTED_MESSAGE = (
    f"corrupted emit fails {_DROPPED} but defects.json would not declare them;"
    " this is a forge defect (run.duckdb and base.json were written to {out_dir},"
    " defects.json was not)"
)


def _failing_and_declared(
    source: Path, config: CorruptConfig, out_dir: Path
) -> tuple[list[str], list[str]]:
    """Corrupt source into out_dir; return validate's failing set on the output
    and the manifest's declared check codes, both in check-number order."""
    with open_emit(source) as emit:
        engine.corrupt_emit(emit, config, out_dir)
    with open_emit(out_dir) as output:
        report = validate(output)
    failing = [result.check for result in report.results if not result.passed]
    defects = json.loads((out_dir / "defects.json").read_text())["defects"]
    codes = {code for defect in defects for code in defect["impact"]} - _SENTINELS
    declared = sorted(codes, key=lambda code: int(code[1:]))
    return failing, declared


def _drop_c17(scope: ResolutionScope) -> list[DefectRecord]:
    """The resolver double: the real resolver's records, C17 dropped from the
    first record that declares it (`none` when nothing else remains)."""
    records = list(_REAL_RESOLVE(scope))
    for index, record in enumerate(records):
        if _DROPPED in record.impact:
            rest = [code for code in record.impact if code != _DROPPED] or ["none"]
            records[index] = DefectRecord.model_validate(
                {**record.model_dump(), "impact": rest}
            )
            break
    return records


def _show_forced_failure(bed_world: Path, root: Path) -> list[str]:
    """Run the single-dangle config through the resolver double; the problems."""
    print("== A resolver double drops C17 from the one draft")
    out_dir = root / "out-forced"
    problems: list[str] = []
    engine.resolve_impacts = _drop_c17
    try:
        with open_emit(bed_world) as emit:
            engine.corrupt_emit(emit, _ONE_DANGLE, out_dir)
        problems.append("forced: the run succeeded; the self-check did not refuse")
    except CorruptError as exc:
        print(f"  CorruptError: {exc}")
        if str(exc) != _EXPECTED_MESSAGE.format(out_dir=out_dir):
            problems.append(f"forced: unexpected message {exc}")
    finally:
        engine.resolve_impacts = _REAL_RESOLVE
    for name, present in (
        ("run.duckdb", True),
        ("base.json", True),
        ("defects.json", False),
    ):
        exists = (out_dir / name).exists()
        print(f"  {name} in out_dir: {exists}")
        if exists != present:
            problems.append(f"forced: {name} present={exists}, expected {present}")
    return problems


def _show_passing(bed_world: Path, root: Path) -> list[str]:
    """Run the single-dangle config as shipped; the problems."""
    print("== The same config, as shipped")
    out_dir = root / "out-passing"
    failing, declared = _failing_and_declared(bed_world, _ONE_DANGLE, out_dir)
    print(f"  validate fails {failing}; defects.json declares {declared}")
    problems = (
        [] if (out_dir / "defects.json").exists() else ["passing: no defects.json"]
    )
    if failing != [_DROPPED]:
        problems.append(f"passing: validate fails {failing}, not [{_DROPPED}]")
    return problems


def _show_matrix(emits: dict[str, Path], root: Path) -> list[str]:
    """Every golden case through the self-checking engine; the refusals."""
    print("== Every golden case: validate's failing set and the declared union")
    problems: list[str] = []
    for case in GOLDEN_CASES:
        out_dir = root / f"out-{case.name}"
        try:
            failing, declared = _failing_and_declared(
                emits[case.fixture], case.config(), out_dir
            )
        except CorruptError as exc:
            print(f"  {case.name}: REFUSED {exc}")
            problems.append(f"{case.name}: {exc}")
            continue
        print(f"  {case.name}: fails {failing}; declares {declared}")
    return problems


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        emits = build_fixture_emits(root)
        bed_world = emits[BED_WORLD]
        problems = _show_passing(bed_world, root)
        problems += _show_forced_failure(bed_world, root)
        problems += _show_matrix(emits, root)
    if problems:
        for problem in problems:
            print(f"FAIL: {problem}")
        return 1
    print(
        "SUCCESS: every corrupt run's failing checks are declared; an undeclared"
        " C17 refuses with run.duckdb and base.json written and no defects.json"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
