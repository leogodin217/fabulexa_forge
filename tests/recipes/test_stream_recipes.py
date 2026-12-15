"""Streaming recipe corpus gate tests.

The streaming sibling of test_recipes.py. The corpus lives under
``examples/recipes/streaming/``; each recipe is a ``config.yaml`` (a StreamConfig)
plus an ``expect.yaml`` (a StreamRecipeExpectation over the JSONL output).

Four gates:
1. config-load   : load_stream_config succeeds for every streaming recipe.
2. run-and-assert: open emit -> load config -> resolve anchor -> stream_export
                   (file sink) -> assert_stream_output over the <kind>.jsonl files.
3. corpus guard  : corpus is non-empty; every folder contains exactly the two
                   expected files.
4. names guard   : no topic is named for an engine kind (Claim 36), and every
                   `where` key is a column of the stream's base table, both read
                   from the sidecar of the world the recipe runs on.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from _support.notices import discard_notice_sink

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.loader import load_stream_config
from fabulexa_forge.config.models import KindStream
from fabulexa_forge.exporters.streaming.driver import stream_export
from fabulexa_forge.reader.emit import open_emit

from ._harness import (
    RecipeFolder,
    RecipeWorld,
    assert_stream_output,
    discover_recipes,
    load_stream_expectation,
)

if TYPE_CHECKING:
    from fabulexa_forge.config.models import StreamConfig
    from fabulexa_forge.reader.sidecar import Sidecar

_STREAM_RECIPES_ROOT = (
    Path(__file__).parent.parent.parent / "examples" / "recipes" / "streaming"
)

# Collect once at module import so parametrize IDs are stable.
_ALL_STREAM_RECIPES: list[RecipeFolder] = discover_recipes(_STREAM_RECIPES_ROOT)


# ---------------------------------------------------------------------------
# Gate 1 — config load
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("recipe", _ALL_STREAM_RECIPES, ids=lambda r: r.name)
def test_stream_recipe_config_loads(recipe: RecipeFolder) -> None:
    """load_stream_config raises no ConfigError for a valid streaming recipe."""
    load_stream_config(recipe.config_path)  # raises ConfigError on failure


# ---------------------------------------------------------------------------
# Gate 2 — run-and-assert
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("recipe", _ALL_STREAM_RECIPES, ids=lambda r: r.name)
def test_stream_recipe_run_and_assert(
    recipe: RecipeFolder, recipe_emit_dirs: dict[RecipeWorld, Path], tmp_path: Path
) -> None:
    """Full round-trip: stream the recipe to a file sink and assert against expect.yaml.

    The expectation's ``format`` (default ``jsonl``) selects the renderer, so a
    recipe can exercise the Debezium path by declaring ``format: debezium`` in its
    expect.yaml (the config must then carry a ``debezium`` block and resolve an
    anchor). The sink is always ``file`` — the Kafka sink needs a live broker and so
    is out of the recipe corpus.
    """
    config = load_stream_config(recipe.config_path)
    expectation = load_stream_expectation(recipe.expect_path)

    out_dir = tmp_path / recipe.name
    out_dir.mkdir()

    with open_emit(recipe_emit_dirs[expectation.world]) as emit:
        anchor = resolve_effective_anchor(
            emit.sidecar.runtime(),
            config.rebase,
            None,
            None,
        )
        stream_export(
            emit,
            config,
            expectation.format,
            "file",
            out_dir,
            anchor,
            notice_sink=discard_notice_sink,
        )

    assert_stream_output(expectation, out_dir)


# ---------------------------------------------------------------------------
# Gate 3 — corpus guard
# ---------------------------------------------------------------------------


def test_stream_recipe_corpus_nonempty() -> None:
    """The streaming recipe corpus contains at least one recipe."""
    assert _ALL_STREAM_RECIPES, (
        f"No streaming recipes found under {_STREAM_RECIPES_ROOT}. "
        "Add at least one recipe folder with config.yaml and expect.yaml."
    )


@pytest.mark.parametrize("recipe", _ALL_STREAM_RECIPES, ids=lambda r: r.name)
def test_stream_recipe_folder_well_formed(recipe: RecipeFolder) -> None:
    """Each streaming recipe folder contains exactly {config.yaml, expect.yaml}."""
    folder = recipe.config_path.parent
    actual_names = {p.name for p in folder.iterdir() if not p.name.startswith(".")}
    expected_names = {"config.yaml", "expect.yaml"}
    assert actual_names == expected_names, (
        f"Streaming recipe folder '{recipe.name}' must contain exactly"
        f" {{config.yaml, expect.yaml}}; found: {sorted(actual_names)}"
    )


# ---------------------------------------------------------------------------
# Gate 4 — names guard (Claim 36)
# ---------------------------------------------------------------------------

_ENGINE_KIND_PREFIX = "engine__"


def _records_table_columns(sidecar: Sidecar, kind: str) -> frozenset[str]:
    """The column names of `kind`'s records table, found by its sidecar entry."""
    for table in sidecar.tables():
        if table.category == "records" and table.record_kind == kind:
            return frozenset(column.name for column in table.columns)
    raise AssertionError(f"no records table for kind {kind!r} in the recipe emit")


def stream_name_findings(config: StreamConfig, sidecar: Sidecar) -> list[str]:
    """Every Claim 36 breach in one streaming config, against an emit's sidecar.

    A stream's `name` must not be an engine kind's name nor contain
    ``engine__`` (a topic is a domain name; the engine kind stays on the
    envelope). Each `where` key must be a column of the stream's base table:
    its kind's records table, or, for a membership stream, its owner's.

    Args:
        config: The loaded streaming configuration.
        sidecar: The recipe emit's sidecar.

    Returns:
        One message per breach, in declaration order; empty when none.
    """
    engine_kinds = sidecar.engine_kinds()
    findings: list[str] = []
    for stream in config.streams:
        if stream.name in engine_kinds or _ENGINE_KIND_PREFIX in stream.name:
            findings.append(f"stream {stream.name!r} is named for an engine kind")
        kind = stream.kind if isinstance(stream, KindStream) else stream.membership.kind
        columns = _records_table_columns(sidecar, kind)
        findings.extend(
            f"stream {stream.name!r}: where key {key!r} is not a column of"
            f" kind {kind!r}'s records table"
            for key in stream.where or {}
            if key not in columns
        )
    return findings


@pytest.mark.parametrize("recipe", _ALL_STREAM_RECIPES, ids=lambda r: r.name)
def test_stream_recipe_names_and_where_keys(
    recipe: RecipeFolder, recipe_emit_dirs: dict[RecipeWorld, Path]
) -> None:
    """No topic is named for an engine kind; every `where` key is a base column."""
    config = load_stream_config(recipe.config_path)
    world = load_stream_expectation(recipe.expect_path).world
    with open_emit(recipe_emit_dirs[world]) as emit:
        findings = stream_name_findings(config, emit.sidecar)
    assert not findings, f"recipe {recipe.name!r}: " + "; ".join(findings)
