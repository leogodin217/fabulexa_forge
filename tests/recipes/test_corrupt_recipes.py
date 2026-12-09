"""Corrupt recipe corpus gate tests.

The corrupter sibling of test_recipes.py / test_stream_recipes.py. The corpus lives
under ``examples/recipes/corrupt/``; each recipe is a ``config.yaml`` (a
CorruptConfig whose header comment teaches the lesson) plus an ``expect.yaml`` (a
CorruptRecipeExpectation over the emitted defects.json). Every recipe runs on the
bed world, the ``recipe_emit_dir`` fixture the other recipe suites use.

Five gates:
1. config-load    : load_corrupt_config succeeds for every corrupt recipe.
2. run-and-assert : open emit -> load config -> corrupt_emit -> assert_corrupt_output
                    over defects.json (exact defect counts by class, exact impact
                    union, the lesson's defects named by record with their
                    impacts).
3. corpus guard   : corpus is non-empty; every folder contains exactly the two
                    expected files.
4. set equality   : validate's whole failing set, structural checks included,
                    == manifest impact union minus the sentinels ('contract-only',
                    'none') -- the recipes are curated so every declared code fires
                    (no heals, no skip-guard cases), and no structural check but
                    C3 and C12 may fail. Containment alone is asserted more broadly
                    in tests/corrupters/test_agreement.py.
5. source export  : the corrupted bundle goes through the CLI's source ``init``
                    proposal and an unedited ``export`` of it, both exit 0 -- a
                    corrupted bundle exports as well as it can.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from fabulexa_forge.cli import main
from fabulexa_forge.config.loader import load_corrupt_config
from fabulexa_forge.corrupters.engine import corrupt_emit
from fabulexa_forge.reader.emit import open_emit

from ._harness import (
    IMPACT_SENTINELS,
    RecipeFolder,
    assert_corrupt_output,
    discover_recipes,
    failing_and_declared,
    load_corrupt_expectation,
)

_CORRUPT_RECIPES_ROOT = (
    Path(__file__).parent.parent.parent / "examples" / "recipes" / "corrupt"
)

# Collect once at module import so parametrize IDs are stable.
_ALL_CORRUPT_RECIPES: list[RecipeFolder] = discover_recipes(_CORRUPT_RECIPES_ROOT)


def _corrupt(recipe: RecipeFolder, emit_dir: Path, out_dir: Path) -> Path:
    """Corrupt the emit with the recipe's config into out_dir.

    Returns:
        out_dir, now holding the corrupted bundle and its defects.json.
    """
    config = load_corrupt_config(recipe.config_path)
    with open_emit(emit_dir) as emit:
        corrupt_emit(emit, config, out_dir)
    return out_dir


# ---------------------------------------------------------------------------
# Gate 1 — config load
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("recipe", _ALL_CORRUPT_RECIPES, ids=lambda r: r.name)
def test_corrupt_recipe_config_loads(recipe: RecipeFolder) -> None:
    """load_corrupt_config raises no ConfigError for a valid corrupt recipe."""
    load_corrupt_config(recipe.config_path)  # raises ConfigError on failure


# ---------------------------------------------------------------------------
# Gate 2 — run-and-assert
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("recipe", _ALL_CORRUPT_RECIPES, ids=lambda r: r.name)
def test_corrupt_recipe_run_and_assert(
    recipe: RecipeFolder, recipe_emit_dir: Path, tmp_path: Path
) -> None:
    """Full round-trip: corrupt the recipe emit and assert against expect.yaml."""
    expectation = load_corrupt_expectation(recipe.expect_path)

    out_dir = _corrupt(recipe, recipe_emit_dir, tmp_path / recipe.name)

    assert_corrupt_output(expectation, out_dir / "defects.json")


# ---------------------------------------------------------------------------
# Gate 3 — corpus guard
# ---------------------------------------------------------------------------


def test_corrupt_recipe_corpus_nonempty() -> None:
    """The corrupt recipe corpus contains at least one recipe."""
    assert _ALL_CORRUPT_RECIPES, (
        f"No corrupt recipes found under {_CORRUPT_RECIPES_ROOT}. "
        "Add at least one recipe folder with config.yaml and expect.yaml."
    )


@pytest.mark.parametrize("recipe", _ALL_CORRUPT_RECIPES, ids=lambda r: r.name)
def test_corrupt_recipe_folder_well_formed(recipe: RecipeFolder) -> None:
    """Each corrupt recipe folder contains exactly {config.yaml, expect.yaml}."""
    folder = recipe.config_path.parent
    actual_names = {p.name for p in folder.iterdir() if not p.name.startswith(".")}
    expected_names = {"config.yaml", "expect.yaml"}
    assert actual_names == expected_names, (
        f"Corrupt recipe folder '{recipe.name}' must contain exactly"
        f" {{config.yaml, expect.yaml}}; found: {sorted(actual_names)}"
    )


# ---------------------------------------------------------------------------
# Gate 4 — manifest / validate agreement, set equality
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("recipe", _ALL_CORRUPT_RECIPES, ids=lambda r: r.name)
def test_corrupt_recipe_agreement_set_equality(
    recipe: RecipeFolder, recipe_emit_dir: Path, tmp_path: Path
) -> None:
    """validate's whole failing set == manifest impact union minus the sentinels.

    Curated recipes avoid heals and skip-guard cases, so containment tightens to
    strict set equality here.
    """
    out_dir = _corrupt(recipe, recipe_emit_dir, tmp_path / f"{recipe.name}_agreement")

    failing, declared = failing_and_declared(out_dir)
    assert failing == declared - IMPACT_SENTINELS


# ---------------------------------------------------------------------------
# Gate 5 — the corrupted bundle exports through its source proposal
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("recipe", _ALL_CORRUPT_RECIPES, ids=lambda r: r.name)
def test_corrupt_recipe_exports_through_source_proposal(
    recipe: RecipeFolder,
    recipe_emit_dir: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The corrupted bundle's source ``init`` proposal, exported unedited, exits 0.

    The owner ruling: a corrupted bundle exports as well as it can. ``init``
    proposes over the corrupted bundle's own sidecar, and ``export`` reads that
    bundle, so a defect the recipe declares never stops the export.
    """
    corrupted = _corrupt(recipe, recipe_emit_dir, tmp_path / "corrupted")
    proposal = tmp_path / "source.yaml"
    exported = tmp_path / "export"
    exported.mkdir()

    init_code = main(["init", "--mode", "source", str(corrupted), str(proposal)])
    assert init_code == 0, f"init exited {init_code}: {capsys.readouterr().err}"
    export_code = main(
        ["export", str(corrupted), str(proposal), str(exported), "--fmt", "csv"]
    )
    assert export_code == 0, f"export exited {export_code}: {capsys.readouterr().err}"
    assert any(exported.iterdir()), "the source export wrote no file"
