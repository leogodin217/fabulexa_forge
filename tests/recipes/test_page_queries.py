"""The queries the mode pages and the export-config skill print under
§ An emptied value, run on the pathway world, where a patient leaves her ward
and her `ward` is emptied.

Each page's section carries the config it runs on, as a ```yaml block opening
with `# <config>` (`# dimensional.yaml`). The configs are exported (dimensional
and source to DuckDB, the stream to JSONL loaded into DuckDB one table per
topic), and every ```sql block of each section runs through the README SQL check
(`tools/qa/readme_sql.py`) on the export it names, its printed result compared.
The section's `# corrupt.yaml` block corrupts the world, and the dimensional and
source configs export the corrupted bundle too, for the results printed on the
corrupted extract.
"""

from __future__ import annotations

import contextlib
import io
import re
from typing import TYPE_CHECKING

import duckdb
import pytest
from qa._gate_runs import REPO_ROOT, load_tool

from fabulexa_forge.cli import main

if TYPE_CHECKING:
    from pathlib import Path

    from ._harness import RecipeWorld

readme_sql = load_tool("tools/qa/readme_sql.py", "qa_readme_sql")

_SECTION = "### An emptied value"

_CONFIG_PAGES = (
    REPO_ROOT / "docs" / "architecture" / "dimensional.md",
    REPO_ROOT / "docs" / "architecture" / "source.md",
    REPO_ROOT / "docs" / "architecture" / "streaming.md",
)
"""The pages whose section carries a config the queries run on."""

_PAGES = (
    *_CONFIG_PAGES,
    REPO_ROOT / ".claude" / "skills" / "export-config" / "SKILL.md",
)

_CONFIG_BLOCK = re.compile(r"^```yaml\n# (\S+\.yaml)\n(.*?)^```$", re.M | re.S)


def section(page: Path, heading: str) -> str:
    """The text of `page` from the line `heading` to the next heading of its
    level or above outside a fence, exclusive.

    Raises:
        ValueError: The page has no line `heading`.
    """
    lines = page.read_text(encoding="utf-8").splitlines(keepends=True)
    start = lines.index(heading + "\n")
    closing = re.compile(rf"#{{1,{len(heading.split(' ', 1)[0])}}} ")
    fenced = False
    for index in range(start + 1, len(lines)):
        if lines[index].lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced and closing.match(lines[index]):
            return "".join(lines[start:index])
    return "".join(lines[start:])


def section_configs(text: str) -> dict[str, str]:
    """Each ```yaml block of `text` opening with `# <config>`: config -> its YAML."""
    return dict(_CONFIG_BLOCK.findall(text))


def run_cli(argv: list[str]) -> None:
    """Run the CLI quietly.

    Raises:
        AssertionError: It exits non-zero; the message holds what it printed.
    """
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
        exit_code = main(argv)
    assert exit_code == 0, printed.getvalue()


def stream_dataset(jsonl_dir: Path, dest: Path) -> Path:
    """`dest`, a DuckDB file holding each `<topic>.jsonl` of `jsonl_dir` as the
    table `<topic>`, read as a page tells its reader to."""
    with duckdb.connect(str(dest)) as con:
        for topic in sorted(jsonl_dir.glob("*.jsonl")):
            con.execute(
                f'create table "{topic.stem}" as from read_json(?)', [str(topic)]
            )
    return dest


def export_config(emit_dir: Path, name: str, config: str, work: Path) -> Path:
    """The DuckDB dataset of `config` (named `name`) over `emit_dir`.

    A `content:` config is a stream: written as JSONL, then loaded per topic.
    """
    config_path = work / name
    config_path.write_text(config, encoding="utf-8")
    dataset = work / f"{config_path.stem}.duckdb"
    if config.startswith("content:"):
        jsonl_dir = work / config_path.stem
        run_cli(
            ["stream", str(emit_dir), str(config_path), "--fmt", "jsonl"]
            + ["--sink", "file", "--out", str(jsonl_dir), "--fast"]
        )
        return stream_dataset(jsonl_dir, dataset)
    run_cli(
        ["export", str(emit_dir), str(config_path), str(dataset), "--fmt", "duckdb"]
    )
    return dataset


@pytest.fixture(scope="module")
def page_configs() -> dict[str, str]:
    """Each config of the pages' sections, by config name."""
    configs = {
        name: body
        for page in _CONFIG_PAGES
        for name, body in section_configs(section(page, _SECTION)).items()
    }
    assert set(configs) == {
        "corrupt.yaml",
        "dimensional.yaml",
        "source.yaml",
        "stream.yaml",
    }
    return configs


@pytest.fixture(scope="module")
def datasets(
    recipe_emit_dirs: dict[RecipeWorld, Path],
    page_configs: dict[str, str],
    tmp_path_factory: pytest.TempPathFactory,
) -> dict[str, Path]:
    """Each page export config's dataset over the pathway world, by config name."""
    work = tmp_path_factory.mktemp("page_configs")
    return {
        name: export_config(recipe_emit_dirs["pathway"], name, page_configs[name], work)
        for name in ("dimensional.yaml", "source.yaml", "stream.yaml")
    }


@pytest.fixture(scope="module")
def corrupted_datasets(
    recipe_emit_dirs: dict[RecipeWorld, Path],
    page_configs: dict[str, str],
    tmp_path_factory: pytest.TempPathFactory,
) -> dict[str, Path]:
    """The dimensional and source datasets over the pathway world corrupted by
    the pages' `corrupt.yaml`, by config name."""
    work = tmp_path_factory.mktemp("page_configs_corrupted")
    corrupt_path = work / "corrupt.yaml"
    corrupt_path.write_text(page_configs["corrupt.yaml"], encoding="utf-8")
    bundle = work / "bundle"
    run_cli(
        ["corrupt", str(recipe_emit_dirs["pathway"])]
        + ["--config", str(corrupt_path), "--out", str(bundle)]
    )
    return {
        name: export_config(bundle, name, page_configs[name], work)
        for name in ("dimensional.yaml", "source.yaml")
    }


@pytest.mark.parametrize("page", _PAGES, ids=lambda page: page.name)
def test_every_emptied_value_query_prints_its_result(
    page: Path,
    datasets: dict[str, Path],
    corrupted_datasets: dict[str, Path],
    tmp_path: Path,
) -> None:
    """Every query of the page's section runs on the export it names and returns
    the result printed below it, clean and corrupted; its prose names only
    columns those exports carry."""
    readme = tmp_path / page.name
    readme.write_text(section(page, _SECTION), encoding="utf-8")
    blocks = readme_sql.extract_sql_blocks(readme.read_text(encoding="utf-8"))

    with contextlib.ExitStack() as stack:
        cons, corrupted = (
            {
                name: stack.enter_context(duckdb.connect(str(path), read_only=True))
                for name, path in paths.items()
            }
            for paths in (datasets, corrupted_datasets)
        )
        report = readme_sql.check_readme_on(cons, corrupted, [], readme)

    assert report.findings == ()
    assert blocks
    assert report.blocks == len(blocks)
    assert report.results == sum(len(block.results) for block in blocks)
    assert report.skipped == 0
