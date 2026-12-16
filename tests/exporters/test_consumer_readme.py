"""Whole READMEs of real exports, read against the datasets beside them: every
name a README gives is there, every sentence it carries is the export's own,
and nothing an author or a defect adds changes more than it should."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import duckdb
import pytest
import yaml
from _support.corrupt_runs import delete_record, presentation_dir, run_corrupt
from _support.word_guard import guarded_words
from qa._gate_runs import REPO_ROOT, load_tool
from recipes._harness import WORLD_BUILDERS, discover_recipes, load_expectation

from exporters._corrupted_bundles import KEYED_ON_PAYLOAD, build_bed_bundles
from exporters.companion._fixtures import column_lines
from fabulexa_forge.cli import main
from fabulexa_forge.exporters.companion.artifacts import companion_artifact_paths

if TYPE_CHECKING:
    from collections.abc import Mapping

    from recipes._harness import RecipeWorld

readme_sql = load_tool("tools/qa/readme_sql.py", "qa_readme_sql")

Mode = Literal["dimensional", "source", "base"]

MODES: tuple[Mode, ...] = ("dimensional", "source", "base")

_DIMENSIONAL = """
title: "Parcel shop: warehouse"
mode: dimensional
date_dimension: {from: "2024-01-01", to: "2024-01-31"}
supplements:
  - name: segment_names
    description: "The name each customer segment goes by."
    columns: {segment: VARCHAR, title: VARCHAR}
    rows:
      - {segment: retail, title: Shoppers}
      - {segment: business, title: Firms}
dimensional:
  tables:
    - name: dim_customer
      role: dim
      scd: type2
      source: {grain: records, kind: customer}
      key: [customer_id, valid_from]
      columns:
        - {name: customer_id, from: record_id}
        - {name: segment, from: prop__segment}
        - {name: loyalty, from: prop__state__loyalty}
        - {name: valid_from, derived: {scd_window: valid_from}}
        - {name: valid_to, derived: {scd_window: valid_to}}
    - name: dim_courier
      role: dim
      scd: type1
      source: {grain: records, kind: courier}
      key: [courier_id]
      columns:
        - {name: courier_id, from: record_id}
        - {name: courier_name, from: prop__name}
    - name: fact_order
      role: fact
      source: {grain: records, kind: order}
      key: [order_id]
      columns:
        - {name: order_id, from: record_id}
        - name: customer_id
          fk: {to: dim_customer, via: reference, path: [prop__customer]}
        - name: courier_id
          fk: {to: dim_courier, via: reference, path: [prop__courier]}
        - {name: placed_at, derived: {timestamp: {source: created_sim_time}}}
        - {name: placed_key, date_ref: {source: created_sim_time}}
    - name: fact_order_state
      role: fact
      source: {grain: history_interval, kind: order, property: state__fulfilment}
      key: [order_id, entered]
      columns:
        - {name: order_id, from: record_id}
        - {name: entered, from: sim_time}
        - {name: left, from: lead_sim_time}
        - {name: state, from: value}
"""

_SOURCE = """
title: "Parcel shop: app database"
mode: source
source:
  declare_keys: true
  tables:
    - {name: customers, kind: customer}
    - {name: couriers, kind: courier, rename: {prop__name: courier_name}}
    - {name: orders, kind: order, rename: {record_id: order_no}}
    - {name: delivered_orders, kind: order, state: {fulfilment: delivered}}
    - {name: choices, kind: engine__decision, description: "A choice made."}
    - {name: queues, kind: engine__queue}
    - {name: courier_orders, membership: {kind: courier, property: capacity__holders}}
  events:
    name: change_log
    sources:
      - {kind: customer}
      - {kind: order}
"""

_BASE = """
title: "Parcel shop: every record"
mode: base
keys: {customer: record_index, courier: record_id}
base:
  rename:
    - {table: records__engine__decision, name: choices, description: "A choice made."}
    - {table: records__courier, columns: {prop__name: courier_name}}
"""

_CONFIGS: Mapping[Mode, str] = {
    "dimensional": _DIMENSIONAL,
    "source": _SOURCE,
    "base": _BASE,
}
"""One config per mode over the spanning world; the one description of that
world's own that uses a guarded word is replaced."""

_RAW_TIMES_NOTE = (
    "A time given as a whole number counts nanoseconds from the start of the data."
)
_RECORD_NUMBERS = (
    "Every record has a number. A link to another record carries that record's number"
    " and, where the other table also has an id, the id as well: each is marked"
    ' "joins", and either one works. Both are NULL when there is no link.'
)


@dataclass(frozen=True)
class Export:
    """One successful export: its dataset, its README and what the command said."""

    out: Path
    readme_path: Path
    stderr: str

    @property
    def readme(self) -> str:
        """The README's text."""
        return self.readme_path.read_text(encoding="utf-8")


def _export(
    emit_dir: Path, config: Path, out: Path, fmt: Literal["csv", "duckdb"] = "duckdb"
) -> Export:
    """Run `forge export`, which must exit 0."""
    mode = yaml.safe_load(config.read_text(encoding="utf-8"))["mode"]
    argv = ["export", str(emit_dir), str(config), str(out), "--fmt", fmt]
    stderr = io.StringIO()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
        exit_code = main(argv)
    assert exit_code == 0, stderr.getvalue()
    readme_path, _manifest = companion_artifact_paths(out, mode, fmt)
    return Export(out, readme_path, stderr.getvalue())


def _export_text(emit_dir: Path, config: str, work: Path) -> Export:
    """Export a config given as text to `work/shop.duckdb`."""
    work.mkdir()
    path = work / "config.yaml"
    path.write_text(config, encoding="utf-8")
    return _export(emit_dir, path, work / "shop.duckdb")


def _dataset_columns(dataset: Path) -> dict[str, list[str]]:
    """Every table of a DuckDB export, with its columns in order."""
    with duckdb.connect(str(dataset), read_only=True) as conn:
        rows = conn.execute(
            "SELECT table_name, column_name FROM information_schema.columns"
            " WHERE table_schema = 'main' ORDER BY table_name, ordinal_position"
        ).fetchall()
    columns: dict[str, list[str]] = {}
    for table, column in rows:
        columns.setdefault(table, []).append(column)
    return columns


def _described_columns(readme: str) -> dict[str, list[str]]:
    """Every table a README has a section for, with the columns it lists."""
    columns: dict[str, list[str]] = {}
    for section in readme.split("\n### ")[1:]:
        table, _, body = section.partition("\n")
        columns[table] = re.findall(r"^- `([^`]+)` \(", body, re.MULTILINE)
    return columns


def _assert_names_are_in_the_dataset(export: Export) -> None:
    """The README's index, sections and columns are the dataset's, and every
    column its tables join or point at is there."""
    readme, delivered = export.readme, _dataset_columns(export.out)
    assert _described_columns(readme) == delivered
    assert sorted(re.findall(r"^\| \[`([^`]+)`\]", readme, re.M)) == sorted(delivered)
    for line in readme.splitlines():
        if line.startswith(("- `", "  - when `")):
            facts = line.split("): ")[0]  # the description may name anything
            for table, column in re.findall(r"`([^`.]+)\.([^`.]+)`", facts):
                assert column in delivered[table]
    assert set(re.findall(r"points at `([^`]+)`", readme)) <= set(delivered)
    assert _unknown_names(export) == []


def _unknown_names(export: Export) -> list[str]:
    """What the README check finds in an export's own README."""
    findings = readme_sql.check_readme(
        {"config.yaml": export.out}, {}, export.readme_path
    )
    return [finding.cause for finding in findings]


@pytest.fixture(scope="module")
def emit_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The spanning emit whose customers and couriers have a reference code."""
    return presentation_dir(tmp_path_factory.mktemp("consumer") / "emit")


@pytest.fixture(scope="module")
def exports(
    emit_dir: Path, tmp_path_factory: pytest.TempPathFactory
) -> dict[Mode, Export]:
    """One export per mode of the spanning emit."""
    root = tmp_path_factory.mktemp("exports")
    return {
        mode: _export_text(emit_dir, text, root / mode)
        for mode, text in _CONFIGS.items()
    }


@pytest.fixture(scope="module")
def worlds(tmp_path_factory: pytest.TempPathFactory) -> dict[RecipeWorld, Path]:
    """The recipe worlds' emits."""
    dirs: dict[RecipeWorld, Path] = {}
    for world, build in WORLD_BUILDERS.items():
        dirs[world] = tmp_path_factory.mktemp(world)
        build(dirs[world])
    return dirs


# ---------------------------------------------------------------------------
# What base says of numbers and links
# ---------------------------------------------------------------------------


def test_base_number_paragraph_holds_where_one_type_has_no_id(
    exports: dict[Mode, Export],
) -> None:
    """Customers deliver their number as their only key, couriers keep their
    id: every table has its number, a link to a customer carries the number
    alone, one to a courier both, every one of them marked and NULL together."""
    readme = exports["base"].readme
    delivered = _dataset_columns(exports["base"].out)

    assert _RECORD_NUMBERS in readme.split("\n\n")
    for table, columns in delivered.items():
        number = "engine__decision_key" if table == "choices" else f"{table}_key"
        assert number in columns
    assert "id" not in delivered["customer"]
    assert "id" in delivered["courier"]
    assert "prop__customer" not in delivered["order"]
    assert column_lines(readme, "order", "customer_key")[0].startswith(
        "- `customer_key` (BIGINT, joins `customer.customer_key`)"
    )
    assert column_lines(readme, "order", "prop__courier") == [
        "- `prop__courier` (VARCHAR, joins `courier.id`)"
    ]
    assert column_lines(readme, "order", "courier_key")[0].startswith(
        "- `courier_key` (BIGINT, joins `courier.courier_key`)"
    )
    with duckdb.connect(str(exports["base"].out), read_only=True) as conn:
        assert conn.execute(
            'SELECT count(*) FROM "order" AS o JOIN customer USING (customer_key)'
            " JOIN courier AS by_id ON by_id.id = o.prop__courier"
            " JOIN courier AS by_number ON by_number.courier_key = o.courier_key"
            " WHERE by_id.id = by_number.id"
        ).fetchall() == [(3,)]
        assert conn.execute(
            "SELECT prop__head IS NULL, head_key IS NULL FROM engine__queue ORDER BY id"
        ).fetchall() == [(True, True), (False, False)]


# ---------------------------------------------------------------------------
# Whole READMEs
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mode", MODES)
def test_whole_readme_holds_no_guarded_word(
    exports: dict[Mode, Export], mode: Mode
) -> None:
    """From a world whose own descriptions are clean, no line of the README
    uses a word its reader would not know."""
    lines = exports[mode].readme.splitlines()

    assert {line: guarded_words(line) for line in lines if guarded_words(line)} == {}


@pytest.mark.parametrize("mode", MODES)
def test_readme_names_only_what_the_dataset_holds(
    exports: dict[Mode, Export], mode: Mode
) -> None:
    """Every table and column the README names is in the dataset, and every one
    of the dataset is in the README."""
    _assert_names_are_in_the_dataset(exports[mode])


_OVERLAY = """\
## overview
A small shop.

```sql
-- every   space\tand tab stays
SELECT count(*)  FROM {table};
```

After the block, two spaces end this line.\x20\x20
Next.

## table: {table}
````markdown
```sql
SELECT 'a block within a block';
```
````
"""


def _with_overlay(config: str, table: str, work: Path) -> Path:
    """Write `config` under another title, with the overlay above on `table`."""
    work.mkdir()
    (work / "overlay.md").write_text(_OVERLAY.format(table=table), encoding="utf-8")
    data = yaml.safe_load(config)
    data.update(title="Another name", readme_overlay="overlay.md")
    path = work / "config.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


def _data_files(out: Path) -> dict[str, bytes]:
    """A CSV export's files, but for its README and manifest."""
    return {
        path.name: path.read_bytes() for path in out.iterdir() if path.suffix == ".csv"
    }


@pytest.mark.parametrize(
    ("mode", "table"),
    [("dimensional", "dim_customer"), ("source", "customers"), ("base", "customer")],
)
def test_title_and_overlay_change_the_words_alone(
    emit_dir: Path, tmp_path: Path, mode: Mode, table: str
) -> None:
    """Two exports that differ in title and overlay both exit 0, with equal data
    files and notices. The plain one's README has no fenced block; the
    other's are the overlay's, byte for byte."""
    (tmp_path / "plain").mkdir()
    plain_config = tmp_path / "plain" / "config.yaml"
    plain_config.write_text(_CONFIGS[mode], encoding="utf-8")
    worded_config = _with_overlay(_CONFIGS[mode], table, tmp_path / "worded")

    plain = _export(emit_dir, plain_config, tmp_path / "plain" / "out", "csv")
    worded = _export(emit_dir, worded_config, tmp_path / "worded" / "out", "csv")

    assert _data_files(plain.out)
    assert _data_files(worded.out) == _data_files(plain.out)
    assert worded.stderr == plain.stderr
    overview, note = re.split(
        rf"\n\n## table: {table}\n", _OVERLAY.format(table=table).rstrip("\n")
    )
    overview = overview.removeprefix("## overview\n")
    assert "```" not in plain.readme
    assert f"\n\n## Overview\n\n{overview}\n\n## How to read" in worded.readme
    assert f"\n\n### {table}\n\n{note}\n\n" in worded.readme
    assert "```" not in worded.readme.replace(overview, "").replace(note, "")


def test_readme_is_the_same_bytes_under_two_hash_seeds(
    emit_dir: Path, tmp_path: Path
) -> None:
    """Two processes that hash strings differently write the same README, so
    none of its text follows a set's order."""
    config = _with_overlay(_DIMENSIONAL, "dim_customer", tmp_path / "config")
    readmes: list[bytes] = []
    for seed in ("1", "2"):
        out = tmp_path / seed
        run = subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys; from fabulexa_forge.cli import main; sys.exit(main())",
                *("export", str(emit_dir), str(config), str(out), "--fmt", "csv"),
            ],
            env={**os.environ, "PYTHONHASHSEED": seed},
            capture_output=True,
            text=True,
            check=False,
        )
        assert run.returncode == 0, run.stderr
        readme_path, _manifest = companion_artifact_paths(out, "dimensional", "csv")
        readmes.append(readme_path.read_bytes())

    assert readmes[0] == readmes[1]


# ---------------------------------------------------------------------------
# The README check over every README forge can write
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mode", MODES)
def test_readme_check_passes_an_export_and_fails_a_planted_name(
    exports: dict[Mode, Export], tmp_path: Path, mode: Mode
) -> None:
    """The check reads the README's own names, finds nothing, and finds one
    unknown column planted in a copy."""
    export = exports[mode]
    table = next(iter(_dataset_columns(export.out)))
    planted = tmp_path / "README.md"
    planted.write_text(f"{export.readme}\nSee `{table}.nowhere`.\n", encoding="utf-8")

    assert readme_sql.prose_tokens(export.readme) != []
    assert _unknown_names(export) == []
    assert [
        finding.cause
        for finding in readme_sql.check_readme({"config.yaml": export.out}, {}, planted)
    ] == [f"unknown column {table}.nowhere"]


@pytest.mark.parametrize("mode", ["dimensional", "source"])
@pytest.mark.parametrize("world", ["spanning", *WORLD_BUILDERS])
def test_proposal_s_readme_names_only_its_dataset(
    emit_dir: Path,
    worlds: dict[RecipeWorld, Path],
    tmp_path: Path,
    world: RecipeWorld | Literal["spanning"],
    mode: str,
) -> None:
    """The README of each `init` proposal, exported as it stands."""
    source = emit_dir if world == "spanning" else worlds[world]
    proposal = tmp_path / "proposal.yaml"
    with contextlib.redirect_stderr(io.StringIO()):
        assert main(["init", "--mode", mode, str(source), str(proposal)]) == 0

    export = _export(source, proposal, tmp_path / "out.duckdb")

    _assert_names_are_in_the_dataset(export)


_RECIPES = [
    recipe
    for family in ("", "source", "base")
    for recipe in discover_recipes(REPO_ROOT / "examples" / "recipes" / family)
]


def test_every_recipe_s_readme_names_only_its_dataset(
    worlds: dict[RecipeWorld, Path], tmp_path: Path
) -> None:
    """The README of each export recipe over its own world."""
    assert _RECIPES
    for recipe in _RECIPES:
        world = load_expectation(recipe.expect_path).world
        export = _export(
            worlds[world], recipe.config_path, tmp_path / f"{recipe.name}.duckdb"
        )
        _assert_names_are_in_the_dataset(export)


# ---------------------------------------------------------------------------
# A corrupted bundle against its clean one
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def corrupted_dir(emit_dir: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The spanning emit with the couriers' name dropped and an order deleted."""
    drift = {
        "kind": "schema_drift",
        "target": {"table": "records__courier"},
        "drop": ["prop__name"],
    }
    operations = [drift, delete_record("records__order", "o02")]
    out = tmp_path_factory.mktemp("corrupted") / "bundle"
    return run_corrupt(emit_dir, operations, out, seed=1)


def _without_counts(readme: str) -> list[str]:
    """A README's lines, each index row without its count."""
    return [
        re.sub(r"^(\| \[`.*) \| \d+ \|$", r"\1 |", line) for line in readme.splitlines()
    ]


@pytest.mark.parametrize("mode", MODES)
def test_corrupted_bundle_s_readme_loses_only_what_the_drift_took(
    exports: dict[Mode, Export], corrupted_dir: Path, tmp_path: Path, mode: Mode
) -> None:
    """The text is the clean one's but for row counts and the dropped column's
    line, joins included; it names nothing the dataset lacks."""
    clean = exports[mode].readme
    corrupted = _export_text(corrupted_dir, _CONFIGS[mode], tmp_path / "corrupted")

    dropped = "- `courier_name` (VARCHAR)"
    assert clean.splitlines().count(dropped) == 1
    assert corrupted.readme != clean.replace(f"{dropped}\n", "")  # its counts moved
    assert _without_counts(corrupted.readme) == [
        line for line in _without_counts(clean) if line != dropped
    ]
    _assert_names_are_in_the_dataset(corrupted)


def test_readme_drops_a_table_the_drift_took_and_every_join_into_it(
    tmp_path: Path,
) -> None:
    """A table keyed on a dropped column is gone, with its index row, its
    section and the column that joined it."""
    bundle = build_bed_bundles(tmp_path)["patient_name_dropped"]
    clean = _export_text(tmp_path / "clean", KEYED_ON_PAYLOAD, tmp_path / "before")

    corrupted = _export_text(bundle, KEYED_ON_PAYLOAD, tmp_path / "after")

    assert "joins `dim_patient_by_name.patient_id`" in clean.readme
    assert " 3 tables, listed" in clean.readme
    assert "dim_patient_by_name" not in corrupted.readme
    assert "by_name_fk" not in corrupted.readme
    assert " 2 tables, listed" in corrupted.readme
    _assert_names_are_in_the_dataset(corrupted)


# ---------------------------------------------------------------------------
# Times given as whole numbers
# ---------------------------------------------------------------------------


def _one_dimension(kind: str, scd: str, key: str, columns: str) -> str:
    """A dimensional config of one table."""
    return (
        "title: Test export\nmode: dimensional\ndimensional:\n  tables:\n"
        f"    - {{name: dim_x, role: dim, scd: {scd}, key: [{key}],"
        f" source: {{grain: records, kind: {kind}}},"
        f" columns: [{{name: id, from: record_id}}, {columns}]}}\n"
    )


@pytest.fixture(scope="module")
def unanchored_dir(emit_dir: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The spanning emit with no calendar start, whose depots' next opening is a
    length of time in nanoseconds."""
    out = tmp_path_factory.mktemp("unanchored") / "emit"
    shutil.copytree(emit_dir, out)
    path = out / "base.json"
    sidecar = json.loads(path.read_text(encoding="utf-8"))
    del sidecar["runtime"]
    depot = next(t for t in sidecar["tables"] if t["name"] == "records__depot")
    opening = next(
        column
        for column in depot["columns"]
        if column["name"] == "prop__booking__next_opening"
    )
    opening["unit"] = "ns"
    path.write_text(json.dumps(sidecar), encoding="utf-8")
    return out


@pytest.mark.parametrize(
    ("config", "line", "noted"),
    [
        pytest.param(
            _one_dimension(
                "depot", "type1", "id", "{name: began, from: created_sim_time}"
            ),
            "- `began` (BIGINT): When the record began. It never changes. [ns]",
            True,
            id="lifecycle-column",
        ),
        pytest.param(
            _one_dimension(
                "customer",
                "type2",
                "id, began",
                "{name: loyalty, from: prop__state__loyalty},"
                " {name: began, derived: {scd_window: valid_from}}",
            ),
            "- `began` (BIGINT): When this version took effect. [ns]",
            True,
            id="version-bound",
        ),
        pytest.param(
            _one_dimension(
                "depot",
                "type1",
                "id",
                "{name: began, from: prop__booking__next_opening}",
            ),
            "- `began` (BIGINT): [ns]",
            False,
            id="property-in-nanoseconds",
        ),
    ],
)
def test_whole_number_times_are_explained_only_where_there_is_one(
    unanchored_dir: Path, tmp_path: Path, config: str, line: str, noted: bool
) -> None:
    """The note follows a whole-number moment, not a length of time that
    happens to count nanoseconds too."""
    readme = _export_text(unanchored_dir, config, tmp_path / "export").readme

    assert column_lines(readme, "dim_x", "began") == [line]
    assert (_RAW_TIMES_NOTE in readme.split("\n\n")) is noted
