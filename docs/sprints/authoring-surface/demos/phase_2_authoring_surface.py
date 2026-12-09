#!/usr/bin/env python
"""
Demo: the authoring surface after phase 2 — no tracked format-9 bundle folders,
the renamed and new recipes run, and both authoring skills speak format 15.

(a) `git ls-files examples` lists only `examples/recipes/**`.
(b) Builds the recipe fixture in a temp dir, exports `dim-type1-filter-split`
    and `source/source-ignore` through the CLI (`--fmt duckdb`, each under
    `timeout 300`) and prints every table they write.
(c) Scans the export-config and corrupt-config skills for format-13
    vocabulary (`record_roles`, `sub_type_columns`, `sub_type`, `sub-type`,
    `journey_instance`, `tick_decision`, and `actor` / `entity` used as kind
    names); any hit fails.
(d) Checks every recipe path the export-config skill names exists, and every
    model class it names (a backticked CamelCase token) is an attribute of
    `fabulexa_forge.config.models`.
(e) Proves (c) and (d) bite: both run on a two-line string carrying one bad
    token, one missing recipe path and one unknown model class, and each must
    report it.

Exit 0 only when (a), (c) and (d) find nothing on the repo, (b) exports both
recipes, and (e) sees every planted defect reported.

Sprint: authoring-surface
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/authoring-surface/demos/phase_2_authoring_surface.py
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import duckdb

import fabulexa_forge.config.models as config_models

if TYPE_CHECKING:
    from collections.abc import Sequence

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "tests"))

from recipes._recipe_fixture import build_recipe_emit  # noqa: E402

FORGE = Path(sys.executable).parent / "fabulexa-forge"
SUBPROCESS_LIMIT_S = "300"
RECIPES = REPO / "examples" / "recipes"
EXPORT_SKILL = REPO / ".claude" / "skills" / "export-config" / "SKILL.md"
CORRUPT_SKILL = REPO / ".claude" / "skills" / "corrupt-config" / "SKILL.md"
DEMO_RECIPES = ("dim-type1-filter-split", "source/source-ignore")

_KIND_NOUN = r"(?:actor|entity)"
FORMAT13_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("record_roles", re.compile(r"record_roles")),
    ("sub-type vocabulary", re.compile(r"sub[_-]?types?", re.IGNORECASE)),
    ("journey_instance", re.compile(r"journey_instance")),
    ("tick_decision", re.compile(r"tick_decision")),
    (
        "actor / entity as a kind name",
        re.compile(
            rf"`{_KIND_NOUN}`"
            rf"|(?:records|membership)__{_KIND_NOUN}(?![a-z])"
            rf"|\b(?:kind|record_kind|to):\s*{_KIND_NOUN}(?![a-z_-])"
            rf"|\b{_KIND_NOUN}\.[a-z_]+"
            rf"|prop__{_KIND_NOUN}(?![a-z])"
        ),
    ),
)
RECIPE_PATH = re.compile(r"examples/recipes/[A-Za-z0-9_./-]*")
RECIPE_FAMILY_NAME = re.compile(r"`((?:source|base|streaming|corrupt)/[a-z0-9-]+)`")
MODEL_CLASS = re.compile(r"`([A-Z][a-z0-9]+(?:[A-Z][a-z0-9]*)+)`")

BAD_SAMPLE = (
    "Split each `sub_type` into its own dimension.\n"
    "Copy `examples/recipes/no-such-recipe/config.yaml` and read `NoSuchDecl`.\n"
)


def tracked_outside_recipes() -> list[str]:
    """Tracked paths under `examples/` that are not under `examples/recipes/`."""
    listed = subprocess.run(
        ["git", "ls-files", "examples"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    return [path for path in listed if not path.startswith("examples/recipes/")]


def export_recipe(fixture: Path, recipe: str, out: Path) -> None:
    """Export one recipe against the fixture to `out` (DuckDB); raise on failure."""
    done = subprocess.run(
        [
            "timeout",
            SUBPROCESS_LIMIT_S,
            str(FORGE),
            "export",
            str(fixture),
            str(RECIPES / recipe / "config.yaml"),
            str(out),
            "--fmt",
            "duckdb",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        print(done.stdout, done.stderr, sep="\n")
        raise SystemExit(f"export of {recipe} failed (rc {done.returncode})")


def print_tables(dataset: Path) -> None:
    """Print every table of a DuckDB dataset: its columns, then its rows."""
    conn = duckdb.connect(str(dataset), read_only=True)
    try:
        for (table,) in conn.execute(
            "select table_name from information_schema.tables order by 1"
        ).fetchall():
            cursor = conn.execute(f'select * from "{table}" order by all')
            print(f"    {table}: {[col[0] for col in cursor.description]}")
            for row in cursor.fetchall():
                print(f"      {row}")
    finally:
        conn.close()


def format13_hits(text: str) -> list[tuple[int, str, str]]:
    """Every format-13 vocabulary hit in `text`: (line number, pattern label, match)."""
    return [
        (lineno, label, match.group(0))
        for lineno, line in enumerate(text.splitlines(), start=1)
        for label, pattern in FORMAT13_PATTERNS
        for match in pattern.finditer(line)
    ]


def named_recipe_paths(text: str) -> set[str]:
    """Recipe paths `text` names, as `examples/recipes/...` or `family/name`."""
    paths = {match.rstrip("./") for match in RECIPE_PATH.findall(text)}
    paths |= {f"examples/recipes/{name}" for name in RECIPE_FAMILY_NAME.findall(text)}
    return paths


def missing_recipe_paths(text: str) -> list[str]:
    """The recipe paths `text` names that do not exist in the repo."""
    return sorted(
        path for path in named_recipe_paths(text) if not (REPO / path).exists()
    )


def unknown_model_classes(text: str) -> list[str]:
    """Backticked CamelCase names in `text` that `config.models` does not define."""
    return sorted(
        {name for name in MODEL_CLASS.findall(text) if not hasattr(config_models, name)}
    )


def report(label: str, findings: Sequence[object]) -> bool:
    """Print one check's findings; True when there are none."""
    print(f"  {label}: {'none' if not findings else ''}")
    for finding in findings:
        print(f"    {finding}")
    return not findings


def check_a() -> bool:
    """(a) Only recipes are tracked under examples/."""
    print("(a) git ls-files examples, outside examples/recipes/")
    return report("tracked paths", tracked_outside_recipes())


def check_b() -> bool:
    """(b) Both demo recipes export against a freshly built fixture."""
    print("(b) recipes against the recipe fixture")
    with tempfile.TemporaryDirectory() as tmp:
        fixture = Path(tmp) / "recipe-emit"
        build_recipe_emit(fixture)
        for recipe in DEMO_RECIPES:
            out = Path(tmp) / f"{recipe.replace('/', '_')}.duckdb"
            export_recipe(fixture, recipe, out)
            print(f"  {recipe}: exit 0")
            print_tables(out)
    return True


def check_c() -> bool:
    """(c) Neither skill carries format-13 vocabulary."""
    print("(c) format-13 vocabulary in the skills")
    clean = True
    for skill in (EXPORT_SKILL, CORRUPT_SKILL):
        hits = format13_hits(skill.read_text())
        clean &= report(str(skill.relative_to(REPO)), hits)
    return clean


def check_d() -> bool:
    """(d) Every recipe path and model class the export-config skill names exists."""
    print("(d) names in the export-config skill")
    text = EXPORT_SKILL.read_text()
    print(f"  recipe paths named: {len(named_recipe_paths(text))}")
    print(f"  model classes named: {sorted(set(MODEL_CLASS.findall(text)))}")
    paths_ok = report("missing recipe paths", missing_recipe_paths(text))
    classes_ok = report("unknown model classes", unknown_model_classes(text))
    return paths_ok and classes_ok


def check_e() -> bool:
    """(e) (c) and (d) report every defect planted in BAD_SAMPLE."""
    print("(e) self-test on a planted two-line string")
    hits = format13_hits(BAD_SAMPLE)
    missing = missing_recipe_paths(BAD_SAMPLE)
    unknown = unknown_model_classes(BAD_SAMPLE)
    print(f"  (c) on it: {hits}")
    print(f"  (d) on it: missing {missing}, unknown {unknown}")
    bites = (
        [lineno for lineno, _, _ in hits] == [1]
        and missing == ["examples/recipes/no-such-recipe/config.yaml"]
        and unknown == ["NoSuchDecl"]
    )
    print(f"  (c) and (d) bite: {bites}")
    return bites


def main() -> int:
    results = [check() for check in (check_a, check_b, check_c, check_d, check_e)]
    if all(results):
        print("SUCCESS: (a)-(e) hold")
        return 0
    failed = [label for label, ok in zip("abcde", results, strict=True) if not ok]
    print(f"FAIL: {', '.join(failed)}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
