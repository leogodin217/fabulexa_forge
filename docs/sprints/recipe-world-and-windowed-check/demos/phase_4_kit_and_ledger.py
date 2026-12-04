#!/usr/bin/env python
"""
Demo: the real-emit kit is complete for control, and the sprint's ledger areas
are empty.

1. `tests/port_ledger.yaml` has no `incremental`, `exporters`, `writers` or
   `derivations` key, and none of the 23 in-scope `recipes` ids.
2. Every kit file exists under
   `~/.claude/handoffs/shared-surfaces-and-windowed-export/real-emit/`.
3. Every kit export config loads through `load_export_config`.
4. Each drip config equals its one-shot config with only `incremental` added
   (YAML-parsed), at the world's cadence (security-logs `week`, nhs `month`).
5. Each zero-row allowlist parses as mode -> {table: non-empty reason}.

Prints the kit's tree and the remaining ledger area counts; exits non-zero on
any miss.

Sprint: recipe-world-and-windowed-check
Phase: 4

Run from the worktree root:
    uv run python \
        docs/sprints/recipe-world-and-windowed-check/demos/phase_4_kit_and_ledger.py
"""

from __future__ import annotations

from pathlib import Path

import yaml

from fabulexa_forge.config.loader import load_export_config

REPO = Path.cwd()
LEDGER = REPO / "tests" / "port_ledger.yaml"
KIT = Path.home() / ".claude/handoffs/shared-surfaces-and-windowed-export/real-emit"
SECURITY_LOGS = REPO / "docs/examples/security-logs"

EMPTIED_AREAS = ("incremental", "exporters", "writers", "derivations")

IN_SCOPE_RECIPE_IDS = (
    "tests/recipes/test_recipes.py::test_recipe_run_and_assert[fact-fk-via-membership]",
    "tests/recipes/test_recipes.py::test_recipe_run_and_assert[fact-from-membership]",
    "tests/recipes/test_recipes.py::test_recipe_run_and_assert[fact-identity-via-thin-dim]",
    "tests/recipes/test_source_recipes.py::test_source_recipe_run_and_assert[source-descriptions]",
    "tests/recipes/test_source_recipes.py::test_source_recipe_run_and_assert[source-domain-vocabulary]",
    "tests/recipes/test_source_recipes.py::test_source_recipe_run_and_assert[source-junction-from-membership]",
    "tests/recipes/test_source_recipes.py::test_source_recipe_run_and_assert[source-log-only]",
    "tests/recipes/test_source_recipes.py::test_source_recipe_run_and_assert[source-state-tables]",
    "tests/recipes/test_base_recipes.py::test_base_recipe_run_and_assert[base-current-state]",
    "tests/recipes/test_base_recipes.py::test_base_recipe_run_and_assert[base-exclude-kind]",
    "tests/recipes/test_base_recipes.py::test_base_recipe_run_and_assert[base-rename-descriptions]",
    "tests/recipes/test_base_recipes.py::test_base_recipe_run_and_assert[base-rename-table]",
    "tests/recipes/test_base_recipes.py::test_base_recipe_run_and_assert[base-render-election]",
    "tests/recipes/test_base_recipes.py::test_base_recipe_run_and_assert[base-slice-at]",
    "tests/recipes/test_determinism.py::test_recipe_export_is_deterministic[base-base-exclude-kind]",
    "tests/recipes/test_determinism.py::test_recipe_export_is_deterministic[base-base-rename-descriptions]",
    "tests/recipes/test_determinism.py::test_recipe_export_is_deterministic[base-base-rename-table]",
    "tests/recipes/test_determinism.py::test_recipe_export_is_deterministic[dimensional-fact-fk-via-membership]",
    "tests/recipes/test_determinism.py::test_recipe_export_is_deterministic[dimensional-fact-from-membership]",
    "tests/recipes/test_determinism.py::test_recipe_export_is_deterministic[dimensional-fact-identity-via-thin-dim]",
    "tests/recipes/test_determinism.py::test_recipe_export_is_deterministic[source-source-domain-vocabulary]",
    "tests/recipes/test_determinism.py::test_recipe_export_is_deterministic[source-source-junction-from-membership]",
    "tests/recipes/test_determinism.py::test_recipe_export_is_deterministic[source-source-log-only]",
)

MODES = ("dimensional", "source", "base")

#: (world, cadence, one-shot config directory) per drip world (Decision 16).
WORLDS = (
    ("security-logs", "week", SECURITY_LOGS),
    ("nhs", "month", KIT / "nhs"),
)

ALLOWLISTS = (KIT / "nhs/expected-empty.yaml", SECURITY_LOGS / "expected-empty.yaml")

KIT_FILES = (
    "nhs/dimensional.yaml",
    "nhs/source.yaml",
    "nhs/base.yaml",
    "nhs/expected-empty.yaml",
    *(f"{world}-{mode}-drip.yaml" for world, _, _ in WORLDS for mode in MODES),
    "COMMANDS.md",
    "diagnosis/REPORT.md",
)


def ledger_misses(ledger: dict[str, list[str]]) -> list[str]:
    """Every emptied area still keyed and every in-scope recipe id still listed."""
    misses = [
        f"ledger still has area {area!r}" for area in EMPTIED_AREAS if area in ledger
    ]
    listed = set(ledger.get("recipes", []))
    misses += [
        f"ledger still lists {test_id}"
        for test_id in IN_SCOPE_RECIPE_IDS
        if test_id in listed
    ]
    return misses


def drip_pairs() -> list[tuple[Path, Path, str]]:
    """Each (one-shot config, drip config, cadence) the kit's drips run."""
    return [
        (one_shot_dir / f"{mode}.yaml", KIT / f"{world}-{mode}-drip.yaml", cadence)
        for world, cadence, one_shot_dir in WORLDS
        for mode in MODES
    ]


def drip_misses(one_shot: Path, drip: Path, cadence: str) -> list[str]:
    """The drip config must be its one-shot config plus `incremental` only."""
    one_shot_doc = yaml.safe_load(one_shot.read_text())
    drip_doc = yaml.safe_load(drip.read_text())
    incremental = drip_doc.pop("incremental", None)
    misses = []
    if "incremental" in one_shot_doc:
        misses.append(f"{one_shot}: one-shot config already carries `incremental`")
    if incremental != {"period": cadence}:
        misses.append(
            f"{drip}: incremental is {incremental!r}, want {{'period': {cadence!r}}}"
        )
    if drip_doc != one_shot_doc:
        misses.append(f"{drip}: differs from {one_shot} beyond `incremental`")
    return misses


def allowlist_misses(path: Path) -> list[str]:
    """The allowlist must parse as mode -> {table: non-empty reason}."""
    doc = yaml.safe_load(path.read_text())
    if not isinstance(doc, dict):
        return [f"{path}: not a mapping of mode -> tables"]
    misses = []
    for mode, tables in doc.items():
        if mode not in MODES or not isinstance(tables, dict):
            misses.append(f"{path}: {mode!r} is not a mode mapped to {{table: reason}}")
            continue
        misses += [
            f"{path}: {mode}.{table} has no reason"
            for table, reason in tables.items()
            if not (isinstance(reason, str) and reason.strip())
        ]
    return misses


def print_tree(root: Path) -> None:
    """The kit's files, caches and run artefacts skipped."""
    print(f"{root}/")
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if path.is_file() and not {"__pycache__", "runs"} & set(rel.parts):
            print(f"  {rel}")


def main() -> int:
    ledger: dict[str, list[str]] = yaml.safe_load(LEDGER.read_text())
    misses = ledger_misses(ledger)
    print("== ledger areas remaining")
    for area, ids in ledger.items():
        print(f"  {area}: {len(ids or [])}")

    misses += [
        f"kit file missing: {KIT / rel}"
        for rel in KIT_FILES
        if not (KIT / rel).is_file()
    ]
    if misses:
        print("\n".join(f"MISS: {m}" for m in misses))
        return 1

    print("== kit configs load")
    pairs = drip_pairs()
    for config in sorted(
        {path for one_shot, drip, _ in pairs for path in (one_shot, drip)}
    ):
        print(f"  {load_export_config(config).mode:<12} {config}")

    for one_shot, drip, cadence in pairs:
        misses += drip_misses(one_shot, drip, cadence)
    for allowlist in ALLOWLISTS:
        misses += allowlist_misses(allowlist)

    print("== kit tree")
    print_tree(KIT)
    if misses:
        print("\n".join(f"MISS: {m}" for m in misses))
        return 1
    print("SUCCESS: ledger areas empty, no in-scope recipe id listed, kit complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
