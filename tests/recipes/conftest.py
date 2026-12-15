"""Shared pytest fixtures for the recipe integration tests."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from ._harness import WORLD_BUILDERS

if TYPE_CHECKING:
    from pathlib import Path

    from ._harness import RecipeWorld


@pytest.fixture(scope="session")
def recipe_emit_dirs(
    tmp_path_factory: pytest.TempPathFactory,
) -> dict[RecipeWorld, Path]:
    """Every recipe world's emit directory, each built once for all recipe tests.

    Returns:
        World -> the emit directory containing its run.duckdb and base.json.
    """
    dirs: dict[RecipeWorld, Path] = {}
    for world, build in WORLD_BUILDERS.items():
        dirs[world] = tmp_path_factory.mktemp(f"{world}_emit")
        build(dirs[world])
    return dirs


@pytest.fixture(scope="session")
def recipe_emit_dir(recipe_emit_dirs: dict[RecipeWorld, Path]) -> Path:
    """The bed world's emit directory."""
    return recipe_emit_dirs["bed"]
