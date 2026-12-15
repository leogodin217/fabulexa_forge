#!/usr/bin/env python
"""
Demo: the recipe index against the recipe folders.

Prints every recipe folder under examples/recipes beside its row in
docs/recipes/README.md, then any row that names no folder. Exits non-zero when a
folder has no row or a row has no folder.

Sprint: s1-teaching
Phase: 4

Run from the worktree root:
    uv run python docs/sprints/s1-teaching/demos/phase_4_index.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "tests"))

from recipes.test_recipe_index import index_rows, recipe_names  # noqa: E402


def main() -> int:
    """Print both sides; 0 when they agree."""
    recipes = recipe_names()
    rows = index_rows()
    linked = {name for name, target in rows if target.is_file()}

    for name in recipes:
        print(f"{'row' if name in linked else 'NO ROW':<7} {name}")
    dangling = [name for name, _ in rows if name not in recipes]
    for name in dangling:
        print(f"NO FOLDER {name}")
    unlisted = [name for name in recipes if name not in linked]

    print(f"\n{len(recipes)} recipe folders, {len(rows)} index rows")
    if unlisted or dangling:
        print(f"FAIL: {len(unlisted)} without a row, {len(dangling)} without a folder")
        return 1
    print("SUCCESS: every recipe folder has a row and every row names a folder")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
