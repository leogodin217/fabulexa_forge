"""The recipe index (docs/recipes/README.md) lists every recipe folder once, and
every row links to the recipe it names."""

from __future__ import annotations

import re
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_RECIPES_ROOT = _REPO_ROOT / "examples" / "recipes"
_INDEX = _REPO_ROOT / "docs" / "recipes" / "README.md"

# A row's first cell: | [`name`](link) |
_ROW = re.compile(r"^\| \[`([^`]+)`\]\(([^)]+)\) \|", re.MULTILINE)


def recipe_names() -> list[str]:
    """Every folder under examples/recipes holding a config.yaml, at any depth, as
    its path from there (`fact-from-history`, `source/source-ignore`), sorted."""
    return sorted(
        config.parent.relative_to(_RECIPES_ROOT).as_posix()
        for config in _RECIPES_ROOT.rglob("config.yaml")
    )


def index_rows() -> list[tuple[str, Path]]:
    """Every index row's recipe name and the file its link resolves to."""
    _, index = _INDEX.read_text(encoding="utf-8").split("\n## Recipe index\n")
    return [
        (name, (_INDEX.parent / link).resolve()) for name, link in _ROW.findall(index)
    ]


def test_every_recipe_folder_has_one_index_row() -> None:
    """No recipe is missing from the index or listed twice."""
    listed = [name for name, _ in index_rows()]
    recipes = recipe_names()

    assert recipes, "no recipe folders found"
    assert {name: listed.count(name) for name in recipes} == dict.fromkeys(recipes, 1)


def test_every_index_row_links_to_the_recipe_it_names() -> None:
    """Every row's link is the config.yaml of an existing folder of its name."""
    recipes = set(recipe_names())
    broken = [
        (name, str(target))
        for name, target in index_rows()
        if name not in recipes or target != _RECIPES_ROOT / name / "config.yaml"
    ]

    assert broken == []
