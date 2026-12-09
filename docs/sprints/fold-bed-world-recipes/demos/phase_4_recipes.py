#!/usr/bin/env python
"""
Demo: the 27 corrupt recipes on the bed world, and the reference refusal
(Decision 9).

1. The recipes. Builds the bed world and runs every recipe under
   `examples/recipes/corrupt/` through the CLI: `corrupt`, then `validate`'s
   whole failing set on the corrupted bundle, then the source `init` proposal
   and an unedited `export` of it (exit 0). Prints each recipe's header
   **Teaches** line, its declared defect classes (count and impacts) and
   validate's failing set. A recipe fails when its header has no Teaches
   part, a command exits non-zero, or validate's failing set is not the
   manifest's impact union minus the sentinels.
2. The refusals. A `target.columns` entry that matches no eligible column but
   a reference column is refused by name, with what to use instead, at each
   of the four gates: `mutate_cells` (an engine-written reference,
   `records__bed.prop__capacity__queue`), `duplicate_rows` jitter and conflict
   mutation (fixed references), `insert_rows` resample (an any-kind
   reference, on the conformance spanning fixture). A non-reference unmatched
   entry keeps its old text, and a glob reaching a payload column and a
   reference column is still accepted.

Exits non-zero on any step that does not hold.

Sprint: fold-bed-world-recipes
Phase: 4

Run from the worktree root:
    uv run python docs/sprints/fold-bed-world-recipes/demos/phase_4_recipes.py
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from reader._fixtures_build import build_spanning  # noqa: E402
from recipes._harness import IMPACT_SENTINELS, failing_and_declared  # noqa: E402
from recipes._recipe_fixture import build_recipe_emit  # noqa: E402

from fabulexa_forge.config.models import CorruptConfig  # noqa: E402
from fabulexa_forge.corrupters.validate import validate_corrupt_config  # noqa: E402
from fabulexa_forge.errors import CorruptValidationError  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402
from fabulexa_forge.reader.sidecar import Sidecar  # noqa: E402

_RECIPES_ROOT = _REPO_ROOT / "examples" / "recipes" / "corrupt"
_CLI = Path(sys.executable).parent / "fabulexa-forge"

_TEACHES = re.compile(r"^#\s*\**Teaches\**\s*[:.—-]*\s*(?P<text>.*)$")
_HEADER_PART = re.compile(
    r"^#\s*\**(validate|defects\.json|In an export)\**", re.IGNORECASE
)

_REFERENCE_TEXT = "a value operation never rewrites a reference id"

# Each refusal: (what it shows, the world, the operation as YAML, the text
# the refusal must contain).
_REFUSALS: tuple[tuple[str, str, str, str], ...] = (
    (
        "mutate_cells, an engine-written reference",
        "bed",
        """
kind: mutate_cells
target: { table: records__bed, columns: [prop__capacity__queue] }
amount: { rate: 0.5 }
mutation: { kind: typo }
""",
        "'records__bed.prop__capacity__queue'",
    ),
    (
        "duplicate_rows jitter, a fixed reference",
        "bed",
        """
kind: duplicate_rows
target: { table: records__patient, columns: [prop__doctor_id] }
amount: { count: 1 }
jitter: { shape: uniform, low: -1.0, high: 1.0 }
""",
        "'records__patient.prop__doctor_id'",
    ),
    (
        "duplicate_rows conflict mutation, a fixed reference",
        "bed",
        """
kind: duplicate_rows
target: { table: records__patient, columns: [prop__primary_staff_id] }
amount: { count: 1 }
mutation: { kind: sentinel, value: SENTINEL }
""",
        "'records__patient.prop__primary_staff_id'",
    ),
    (
        "insert_rows resample, an any-kind reference",
        "spanning",
        """
kind: insert_rows
target: { table: records__engine__decision, columns: [prop__subject] }
amount: { rate: 0.5 }
""",
        "'records__engine__decision.prop__subject'",
    ),
    (
        "mutate_cells, a non-reference entry (old text)",
        "bed",
        """
kind: mutate_cells
target: { table: records__patient, columns: [prop__nonexistent] }
amount: { rate: 0.5 }
mutation: { kind: typo }
""",
        "operation 0 (mutate_cells): columns entry 'prop__nonexistent' matches"
        " no typo-eligible column in any resolved table",
    ),
)

_ACCEPTED_GLOB = """
kind: mutate_cells
target: { table: records__patient, columns: ["prop__*"] }
amount: { rate: 0.5 }
mutation: { kind: typo }
"""
"""A glob reaching payload columns and the patient's three references: accepted."""


def _config(operation_yaml: str) -> CorruptConfig:
    """A one-operation CorruptConfig from an operation's YAML."""
    return CorruptConfig.model_validate(
        {"seed": 1, "operations": [yaml.safe_load(operation_yaml)]}
    )


def _sidecar(emit_dir: Path) -> Sidecar:
    """The emit's sidecar."""
    with open_emit(emit_dir) as emit:
        return emit.sidecar


def _run(*args: str | Path) -> subprocess.CompletedProcess[str]:
    """One CLI invocation, captured."""
    return subprocess.run(
        [str(_CLI), *map(str, args)], capture_output=True, text=True, check=False
    )


def teaches(config_text: str) -> str | None:
    """The header's Teaches part, its continuation lines joined, or None."""
    lines = config_text.splitlines()
    for index, line in enumerate(lines):
        found = _TEACHES.match(line)
        if found is None:
            continue
        parts = [found["text"].strip()]
        for follow in lines[index + 1 :]:
            text = follow.removeprefix("#").strip()
            if not follow.startswith("#") or not text or _HEADER_PART.match(follow):
                break
            parts.append(text)
        return " ".join(part for part in parts if part)
    return None


def run_recipe(recipe: Path, bed: Path, scratch: Path) -> list[str]:
    """Run one recipe end to end and print it; return its failures."""
    failures: list[str] = []
    print(f"\n== {recipe.name}")
    lesson = teaches((recipe / "config.yaml").read_text(encoding="utf-8"))
    print(f"   Teaches: {lesson if lesson is not None else '(no Teaches header)'}")
    if lesson is None:
        failures.append("no Teaches header")
    corrupted = scratch / recipe.name / "corrupted"
    corrupt = _run(
        "corrupt", bed, "--config", recipe / "config.yaml", "--out", corrupted
    )
    if corrupt.returncode != 0:
        print(f"   corrupt exited {corrupt.returncode}: {corrupt.stderr.strip()}")
        return [*failures, "corrupt failed"]
    manifest = json.loads((corrupted / "defects.json").read_text(encoding="utf-8"))
    counts: dict[str, int] = defaultdict(int)
    impacts: dict[str, set[str]] = defaultdict(set)
    for defect in manifest["defects"]:
        counts[defect["class"]] += 1
        impacts[defect["class"]].update(defect["impact"])
    for defect_class in sorted(counts):
        print(
            f"   {defect_class} x{counts[defect_class]}"
            f"  impact {sorted(impacts[defect_class])}"
        )
    try:
        failing, declared = failing_and_declared(corrupted)
    except AssertionError as exc:
        print(f"   validate: {exc}")
        return [*failures, "structural check broken"]
    print(f"   validate fails: {sorted(failing) or 'nothing'}")
    if failing != declared - IMPACT_SENTINELS:
        failures.append(
            f"validate fails {sorted(failing)}, declared"
            f" {sorted(declared - IMPACT_SENTINELS)}"
        )
    proposal = scratch / recipe.name / "source.yaml"
    exported = scratch / recipe.name / "export"
    exported.mkdir()
    init = _run("init", "--mode", "source", corrupted, proposal)
    export = _run("export", corrupted, proposal, exported, "--fmt", "csv")
    for step, done in (("init", init), ("export", export)):
        if done.returncode != 0:
            print(f"   {step} exited {done.returncode}: {done.stderr.strip()}")
            failures.append(f"{step} failed")
    if not failures:
        print(f"   source export: {sorted(p.name for p in exported.iterdir())}")
    return failures


def recipes(scratch: Path) -> bool:
    """Step 1: every recipe, end to end. True when all hold."""
    print("== Step 1: the recipes on the bed world")
    bed = scratch / "bed"
    bed.mkdir()
    build_recipe_emit(bed)
    failed: dict[str, list[str]] = {}
    for recipe in sorted(p for p in _RECIPES_ROOT.iterdir() if p.is_dir()):
        failures = run_recipe(recipe, bed, scratch)
        if failures:
            failed[recipe.name] = failures
    print(f"\n{len(failed)} recipe(s) failed")
    for name, failures in failed.items():
        print(f"  FAIL {name}: {'; '.join(failures)}")
    return not failed


def refusals(scratch: Path) -> bool:
    """Step 2: the four reference refusals, the unchanged non-reference one,
    and the accepted glob. True when all hold."""
    print("\n== Step 2: the reference refusal")
    worlds = {"bed": scratch / "refusal_bed", "spanning": scratch / "spanning"}
    worlds["bed"].mkdir()
    build_recipe_emit(worlds["bed"])
    worlds["spanning"].mkdir()
    build_spanning(worlds["spanning"])
    sidecars = {name: _sidecar(path) for name, path in worlds.items()}
    held = True
    for label, world, operation, expected in _REFUSALS:
        try:
            validate_corrupt_config(_config(operation), sidecars[world])
        except CorruptValidationError as exc:
            message = str(exc)
        else:
            message = "(accepted)"
        is_reference = _REFERENCE_TEXT in message
        ok = expected in message and is_reference == ("non-reference" not in label)
        held &= ok
        print(f"\n[{'ok' if ok else 'FAIL'}] {label}\n  {message}")
    try:
        validate_corrupt_config(_config(_ACCEPTED_GLOB), sidecars["bed"])
    except CorruptValidationError as exc:
        held = False
        print(f"\n[FAIL] glob over payload and references refused: {exc}")
    else:
        print(
            "\n[ok] glob 'prop__*' on records__patient (payload + references): accepted"
        )
    return held


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        recipes_hold = recipes(scratch)
        refusals_hold = refusals(scratch)
    print(
        f"\nStep 1 (recipes): {'PASS' if recipes_hold else 'FAIL'}"
        f"\nStep 2 (refusals): {'PASS' if refusals_hold else 'FAIL'}"
    )
    if recipes_hold and refusals_hold:
        print("SUCCESS: every recipe runs and teaches; the refusal names references")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
