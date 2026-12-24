"""Guard test: the invariants every committed example world holds.

Covers every world under docs/examples/ (a child directory holding at least
one `.yaml`). No rule needs the world's bundle/ (gitignored, absent from
most checkouts): each reads the committed configs only, so every check runs
everywhere.

Rules, each a function from a world directory to violation strings that name
the file and the offence (`[]` when clean; a world the rule does not apply to
returns `[]`):
- R1 every YAML is a known shape and loads (which is how `sub_types` and any
  other unknown field is refused). The data files (demo.yaml,
  expected-empty.yaml, labels.yaml) are skipped by name.
- R2 no output name is kind vocabulary (`_support.kind_vocabulary`).
- R3 base excludes nothing.
- R4 base names an engine kind in the domain's words iff it has rows.
- R5 the calendar covers the emit's span (pinned per world, fdd34de09).
- R6 the world's READMEs (README.md and every README-*.md overlay) name what
  its configs declare: every prose `table.column` token names a table some
  config of the world publishes (a file name such as `defects.json`, a stream
  topic and a sidecar-shaped `records__x.prop__y` are not tables), and a
  column that table declares when its columns are declared (dimensional,
  the calendar, a supplement); every ```sql block opens with the export it
  runs on, `-- on the <config> export`, naming a config file of the world.
  The SQL itself runs on the real export in the merge-gate matrix
  (`tools/qa/readme_sql.py`), which needs a bundle.
- R7 every export opens with an authored overview (its config names an overlay
  whose `## overview` has text), and neither an overlay nor a description holds
  a word of how the data was made (`MAKING_WORD`).
- R8 every ```sql block of the world's READMEs states its answer: it expects
  no rows, or prints its result in a table under `Result:`. A result printed for
  the corrupted extract stands beside that answer, never in its place, and only
  in a world with a `corrupt.yaml`. The numbers are compared where the SQL runs.
- R9 no export or stream config ships `origin` or `origin_number`, under any
  name: neither is named anywhere in it outside a `where` (which selects rows
  and shows no column), and no base config sets `include_origin`
  (docs/architecture/origin-columns.md).

Each rule has a negative test that builds one violation in a copy of a real
world under tmp_path, so every run proves the rule non-vacuous.
"""

from __future__ import annotations

import re
import shutil
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
import yaml
from _support.kind_vocabulary import ENGINE_PREFIX, kind_vocabulary_violation
from qa._gate_runs import load_tool

from fabulexa_forge.config.loader import (
    load_corrupt_config,
    load_export_config,
    load_stream_config,
)
from fabulexa_forge.errors import ConfigError
from fabulexa_forge.exporters.companion import load_readme_overlay
from fabulexa_forge.exporters.date_dimension import (
    DATE_DIMENSION_COLUMNS,
    DATE_DIMENSION_TABLE_NAME,
)
from fabulexa_forge.exporters.streaming.engine import build_topic_set

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from fabulexa_forge.config.models import ExportConfig, StreamConfig

_EXAMPLES_ROOT = Path(__file__).parent.parent.parent / "docs" / "examples"

#: Data files a world carries beside its configs; no loader reads them.
_DATA_FILES = frozenset({"demo.yaml", "expected-empty.yaml", "labels.yaml"})

#: Each config shape's top-level key and the loader that shape names.
_SHAPE_LOADERS: dict[str, Callable[[Path], object]] = {
    "mode": load_export_config,
    "streams": load_stream_config,
    "operations": load_corrupt_config,
}

#: The allowlist of a world's empty kinds, per mode section.
_EXPECTED_EMPTY = "expected-empty.yaml"

#: The sidecar's flat records table of a kind: `records__<kind>`.
_RECORDS_PREFIX = "records__"

#: A dimensional table name's star prefix, removed before the vocabulary test.
_STAR_PREFIX = re.compile(r"^(?:dim|fact)_")

#: Each world's emit span: runtime start to start + `slice_at`, in UTC days
#: (fdd34de09; retail of 140088cdf). A regenerated emit updates these with the
#: configs.
CALENDAR_SPANS: dict[str, tuple[date, date]] = {
    "cascade-coffee-supply": (date(2025, 10, 1), date(2027, 1, 1)),
    "nhs": (date(2023, 1, 1), date(2025, 12, 31)),
    "retail": (date(2022, 3, 1), date(2025, 1, 1)),
    "ride-sharing": (date(2026, 1, 5), date(2026, 1, 12)),
    "ride-sharing-marketplace": (date(2026, 1, 9), date(2026, 2, 8)),
    "saas-billing": (date(2026, 1, 1), date(2030, 12, 31)),
    "security-logs": (date(2026, 1, 5), date(2026, 4, 5)),
}


def example_worlds(examples: Path) -> list[Path]:
    """Every world directory: a child of `examples` holding a `.yaml`."""
    return sorted(d for d in examples.iterdir() if d.is_dir() and any(d.glob("*.yaml")))


def _label(path: Path) -> str:
    """A config file's name in a violation: `<world>/<file>`."""
    return f"{path.parent.name}/{path.name}"


def config_files(world: Path) -> list[Path]:
    """The world's top-level `.yaml` files, data files excluded."""
    return sorted(p for p in world.glob("*.yaml") if p.name not in _DATA_FILES)


def config_shapes(path: Path) -> list[str]:
    """The shape keys (`_SHAPE_LOADERS`) the file's top-level mapping carries."""
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        return []
    return [shape for shape in _SHAPE_LOADERS if shape in document]


def export_configs(world: Path) -> list[tuple[Path, ExportConfig]]:
    """Every export config of the world, loaded."""
    return [
        (path, load_export_config(path))
        for path in config_files(world)
        if config_shapes(path) == ["mode"]
    ]


def stream_configs(world: Path) -> list[tuple[Path, StreamConfig]]:
    """Every stream config of the world, loaded."""
    return [
        (path, load_stream_config(path))
        for path in config_files(world)
        if config_shapes(path) == ["streams"]
    ]


def check_known_shapes_load(world: Path) -> list[str]:
    """R1: every config file is exactly one known shape and loads through its loader."""
    violations: list[str] = []
    for path in config_files(world):
        shapes = config_shapes(path)
        if len(shapes) != 1:
            violations.append(
                f"{_label(path)}: unknown shape (top-level keys name"
                f" {shapes or 'none'} of {sorted(_SHAPE_LOADERS)})"
            )
            continue
        try:
            _SHAPE_LOADERS[shapes[0]](path)
        except ConfigError as exc:
            violations.append(f"{_label(path)}: does not load: {exc}")
    return violations


def export_output_names(config: ExportConfig) -> list[str]:
    """The table names an export config publishes in the domain's words.

    Dimensional tables, source tables and the source events log, and base
    `rename` names. Base's unrenamed tables keep their contract names (R4's
    concern), so they are not listed.
    """
    names: list[str] = []
    if config.dimensional is not None:
        names += [table.name for table in config.dimensional.tables]
    if config.source is not None:
        names += [table.name for table in config.source.tables]
        if config.source.events is not None:
            names.append(config.source.events.name)
    if config.base is not None and config.base.rename is not None:
        names += [entry.name for entry in config.base.rename if entry.name]
    return names


def check_no_kind_vocabulary_names(world: Path) -> list[str]:
    """R2: no output table name or topic word is kind vocabulary."""
    violations: list[str] = []
    for path, config in export_configs(world):
        for name in export_output_names(config):
            reason = kind_vocabulary_violation(_STAR_PREFIX.sub("", name))
            if reason is not None:
                violations.append(f"{_label(path)}: table '{name}' {reason}")
    for path, stream in stream_configs(world):
        for topic in build_topic_set(stream):
            reason = kind_vocabulary_violation(topic.rsplit(".", 1)[-1])
            if reason is not None:
                violations.append(f"{_label(path)}: topic '{topic}' {reason}")
    return violations


def check_base_excludes_nothing(world: Path) -> list[str]:
    """R3: no base config sets `exclude`; base ships every kind."""
    return [
        f"{_label(path)}: base excludes {config.base.exclude}"
        for path, config in export_configs(world)
        if config.base is not None and config.base.exclude is not None
    ]


def expected_empty_base_kinds(world: Path) -> set[str]:
    """The kinds expected-empty.yaml's `base:` section lists (none when absent)."""
    path = world / _EXPECTED_EMPTY
    if not path.exists():
        return set()
    document: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return set(document.get("base") or {})


def base_engine_kind_names(config: ExportConfig) -> dict[str, str | None]:
    """Every engine kind a base config names (in `keys` or `rename`), with its
    `rename` name (None when it keeps its contract name)."""
    kinds: dict[str, str | None] = {
        kind: None for kind in config.keys or {} if kind.startswith(ENGINE_PREFIX)
    }
    if config.base is not None and config.base.rename is not None:
        for entry in config.base.rename:
            kind = entry.table.removeprefix(_RECORDS_PREFIX)
            if kind.startswith(ENGINE_PREFIX):
                kinds[kind] = entry.name
    return kinds


def check_engine_kinds_named_iff_rows(world: Path) -> list[str]:
    """R4: base renames an engine kind iff expected-empty.yaml does not list it."""
    empty = expected_empty_base_kinds(world)
    violations: list[str] = []
    for path, config in export_configs(world):
        if config.mode != "base":
            continue
        for kind, name in sorted(base_engine_kind_names(config).items()):
            if kind in empty and name is not None:
                violations.append(
                    f"{_label(path)}: engine kind '{kind}' is listed empty in"
                    f" {_EXPECTED_EMPTY} but named '{name}'"
                )
            elif kind not in empty and name is None:
                violations.append(
                    f"{_label(path)}: engine kind '{kind}' has rows but no rename name"
                )
    return violations


def check_calendar_covers_span(world: Path) -> list[str]:
    """R5: each dimensional config's `date_dimension` covers the world's pinned span."""
    violations: list[str] = []
    for path, config in export_configs(world):
        if config.mode != "dimensional":
            continue
        label = _label(path)
        span = CALENDAR_SPANS.get(world.name)
        if span is None:
            violations.append(f"{label}: world '{world.name}' has no pinned span")
            continue
        calendar = config.date_dimension
        if calendar is None:
            violations.append(f"{label}: declares no date_dimension")
            continue
        start, end = span
        if calendar.from_ > start:
            violations.append(
                f"{label}: date_dimension.from {calendar.from_} is after the"
                f" span start {start}"
            )
        if calendar.to < end:
            violations.append(
                f"{label}: date_dimension.to {calendar.to} is before the span end {end}"
            )
    return violations


#: readme_sql's block and prose-token parsers, shared with the SQL check.
_README_SQL = load_tool("tools/qa/readme_sql.py", "qa_readme_sql")

#: A sidecar-shaped name (`records__x`, `prop__y`) carries this mark.
_SIDECAR_MARK = "__"


def world_readmes(world: Path) -> list[Path]:
    """The world's README.md and README-*.md overlays."""
    return sorted(world.glob("README*.md"))


def declared_tables(world: Path) -> dict[str, frozenset[str] | None]:
    """Every table the world's export configs publish -> its declared columns,
    or None when its columns come from the sidecar (source, base)."""
    tables: dict[str, frozenset[str] | None] = {}
    for _, config in export_configs(world):
        if config.dimensional is not None:
            for table in config.dimensional.tables:
                tables[table.name] = frozenset(c.name for c in table.columns)
        if config.date_dimension is not None:
            tables[DATE_DIMENSION_TABLE_NAME] = frozenset(
                name for name, _ in DATE_DIMENSION_COLUMNS
            )
        for supplement in config.supplements or ():
            tables[supplement.name] = frozenset(supplement.columns)
        for name in export_output_names(config):
            tables.setdefault(name, None)
    return tables


def check_readme_names(world: Path) -> list[str]:
    """R6: the world's READMEs name the tables and columns its configs declare,
    and each SQL block names a config of the world as its export."""
    tables = declared_tables(world)
    topics = {
        topic
        for _, stream in stream_configs(world)
        for topic in build_topic_set(stream)
    }
    configs = {path.name for path in config_files(world)}
    violations: list[str] = []
    for readme in world_readmes(world):
        markdown = readme.read_text(encoding="utf-8")
        where = f"{world.name}/{readme.name}"
        for line, table, column in _README_SQL.prose_tokens(markdown):
            token = f"{table}.{column}"
            if token in topics or _SIDECAR_MARK in table:
                continue
            if table not in tables:
                violations.append(
                    f"{where}:{line}: `{token}` names table '{table}',"
                    " which no config of this world publishes"
                )
                continue
            declared = tables[table]
            if declared is not None and column not in declared:
                violations.append(
                    f"{where}:{line}: `{token}` names column '{column}',"
                    f" which '{table}' does not declare"
                )
        for block in _README_SQL.extract_sql_blocks(markdown):
            if block.export is None:
                violations.append(
                    f"{where}:{block.line}: sql block names no export"
                    " (open it with `-- on the <config> export`)"
                )
            elif block.export not in configs:
                violations.append(
                    f"{where}:{block.line}: sql block runs on '{block.export}',"
                    " which is not a config of this world"
                )
    return violations


#: A word that says how the data was made, in any inflection; published prose
#: may not use one.
MAKING_WORD = re.compile(
    r"\b(?:(?:horizon|tape|spine)s?|simulat\w+|emit(?:s|ted|ting)?)\b", re.IGNORECASE
)

#: The config keys whose values are descriptions a README carries: one text, or
#: a mapping of texts.
_DESCRIPTION_KEYS = frozenset({"description", "descriptions"})


def description_texts(node: object, described: bool = False) -> Iterator[str]:
    """Every description in a parsed config, at any depth (`described`: the
    node is under a description key)."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield from description_texts(value, described or key in _DESCRIPTION_KEYS)
    elif isinstance(node, list):
        for value in node:
            yield from description_texts(value, described)
    elif described and isinstance(node, str):
        yield node


def _making_word_violations(where: str, text: str) -> list[str]:
    """One violation per match of `MAKING_WORD` in `text`."""
    return [
        f"{where}: holds '{word.lower()}': {' '.join(text.split())[:60]!r}"
        for word in MAKING_WORD.findall(text)
    ]


def check_readme_prose(world: Path) -> list[str]:
    """R7: every export config names an overlay with a non-empty overview, and
    no overlay, no title and no description holds a `MAKING_WORD`."""
    violations: list[str] = []
    overlays: set[str] = set()
    for path, config in export_configs(world):
        if config.readme_overlay is None:
            violations.append(f"{_label(path)}: names no readme_overlay")
        else:
            overlays.add(config.readme_overlay)
            if not load_readme_overlay(world / config.readme_overlay).overview:
                violations.append(
                    f"{_label(path)}: {config.readme_overlay} has no overview"
                )
        document = yaml.safe_load(path.read_text("utf-8"))
        for text in (config.title, *description_texts(document)):
            violations += _making_word_violations(_label(path), text)
    for name in sorted(overlays):
        for line in (world / name).read_text(encoding="utf-8").splitlines():
            violations += _making_word_violations(f"{world.name}/{name}", line)
    return violations


#: The config that writes a world's corrupted extract.
_CORRUPT_CONFIG = "corrupt.yaml"


def check_queries_state_their_answer(world: Path) -> list[str]:
    """R8: every SQL block of the world's READMEs expects no rows or prints its
    result, and a corrupted result stands only in a world that corrupts. A
    caption with no table below it prints nothing."""
    corrupts = (world / _CORRUPT_CONFIG).exists()
    blocks = [
        (f"{_label(readme)}:{block.line}", block)
        for readme in world_readmes(world)
        for block in _README_SQL.extract_sql_blocks(readme.read_text(encoding="utf-8"))
    ]
    violations: list[str] = []
    for where, block in blocks:
        printed = {result.corrupted for result in block.results if result.columns}
        if not block.expect_no_rows and False not in printed:
            only = " but the corrupted extract's" if printed else ""
            violations.append(
                f"{where}: sql block prints no result{only} (add a table under"
                f" `{_README_SQL.RESULT_CAPTION}`, or open the block with"
                f" `{_README_SQL.EXPECT_NO_ROWS}`)"
            )
        if True in printed and not corrupts:
            violations.append(
                f"{where}: sql block prints a result on the corrupted extract,"
                f" but the world has no {_CORRUPT_CONFIG}"
            )
    return violations


#: The contract's columns saying which step of the simulation made a row.
_ORIGIN_COLUMNS = frozenset({"origin", "origin_number"})


def origin_mentions(node: object, at: str) -> Iterator[str]:
    """Every place in a parsed config that names an origin column, outside a
    `where`: a key, or a scalar (a `from:`, a `columns` entry), as its path."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "where":
                continue
            if key in _ORIGIN_COLUMNS:
                yield f"{at}.{key}"
            yield from origin_mentions(value, f"{at}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from origin_mentions(value, f"{at}[{index}]")
    elif node in _ORIGIN_COLUMNS:
        yield at


def check_ships_no_origin(world: Path) -> list[str]:
    """R9: no export or stream config ships an origin column under any name."""
    violations: list[str] = []
    for path in config_files(world):
        if config_shapes(path) not in (["mode"], ["streams"]):
            continue
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        violations += [
            f"{_label(path)}: names {where.lstrip('.')}, an origin column"
            for where in origin_mentions(document, "")
        ]
        if (document.get("base") or {}).get("include_origin"):
            violations.append(f"{_label(path)}: sets base.include_origin")
    return violations


RULES: dict[str, Callable[[Path], list[str]]] = {
    "R1": check_known_shapes_load,
    "R2": check_no_kind_vocabulary_names,
    "R3": check_base_excludes_nothing,
    "R4": check_engine_kinds_named_iff_rows,
    "R5": check_calendar_covers_span,
    "R6": check_readme_names,
    "R7": check_readme_prose,
    "R8": check_queries_state_their_answer,
    "R9": check_ships_no_origin,
}


def copy_world(name: str, dest: Path) -> Path:
    """Copy a committed world's `.yaml` and README `.md` files to `dest/<name>`
    (no bundle)."""
    world = dest / name
    world.mkdir()
    for path in (
        *(_EXAMPLES_ROOT / name).glob("*.yaml"),
        *world_readmes(_EXAMPLES_ROOT / name),
    ):
        shutil.copy(path, world / path.name)
    return world


def edit_yaml(path: Path, edit: Callable[[dict[str, Any]], None]) -> None:
    """Rewrite a YAML file with `edit` applied to its parsed document."""
    document: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    edit(document)
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")


def _rename_entry(document: dict[str, Any], table: str) -> dict[str, Any]:
    """The base `rename` entry targeting `table`."""
    entries: list[dict[str, Any]] = document["base"]["rename"]
    return next(entry for entry in entries if entry["table"] == table)


@pytest.mark.parametrize("rule", sorted(RULES))
@pytest.mark.parametrize(
    "world", example_worlds(_EXAMPLES_ROOT), ids=lambda world: world.name
)
def test_example_world_holds_rule(world: Path, rule: str) -> None:
    """Every committed world passes every guard rule. Needs no bundle."""
    assert RULES[rule](world) == []


def test_known_shapes_refuses_sub_types(tmp_path: Path) -> None:
    """R1: a source table carrying `sub_types:` does not load, naming the field."""
    world = copy_world("nhs", tmp_path)
    edit_yaml(
        world / "source.yaml",
        lambda doc: doc["source"]["tables"][0].update(sub_types=["outpatient"]),
    )

    violations = check_known_shapes_load(world)

    assert len(violations) == 1
    assert violations[0].startswith("nhs/source.yaml: does not load:")
    assert "sub_types" in violations[0]


def test_known_shapes_refuses_unknown_shape(tmp_path: Path) -> None:
    """R1: a YAML file with none of the known top-level keys is an unknown shape."""
    world = copy_world("nhs", tmp_path)
    (world / "notes.yaml").write_text("title: ward notes\n", encoding="utf-8")

    violations = check_known_shapes_load(world)

    assert len(violations) == 1
    assert violations[0].startswith("nhs/notes.yaml: unknown shape")


def test_no_kind_vocabulary_refuses_fact_pairing(tmp_path: Path) -> None:
    """R2: a dimensional fact table named `fact_pairing` is kind vocabulary."""
    world = copy_world("retail", tmp_path)

    def rename_fact(doc: dict[str, Any]) -> None:
        table = next(
            t for t in doc["dimensional"]["tables"] if t["name"].startswith("fact_")
        )
        table["name"] = "fact_pairing"

    edit_yaml(world / "dimensional.yaml", rename_fact)

    violations = check_no_kind_vocabulary_names(world)

    assert violations == [
        "retail/dimensional.yaml: table 'fact_pairing' is the kind vocabulary"
        " word 'pairing'"
    ]


def test_no_kind_vocabulary_refuses_engine_stream(tmp_path: Path) -> None:
    """R2: a stream named `engine__pairing` publishes an engine-kind topic."""
    world = copy_world("security-logs", tmp_path)
    edit_yaml(
        world / "stream.yaml",
        lambda doc: doc["streams"][0].update(name="engine__pairing"),
    )

    violations = check_no_kind_vocabulary_names(world)

    assert len(violations) == 1
    assert violations[0].startswith("security-logs/stream.yaml: topic '")
    assert "engine__pairing' starts with the engine prefix" in violations[0]


def test_base_excludes_nothing_refuses_exclude(tmp_path: Path) -> None:
    """R3: a base config excluding a kind is refused, naming the kinds."""
    world = copy_world("security-logs", tmp_path)
    edit_yaml(
        world / "base.yaml",
        lambda doc: doc["base"].update(exclude=["engine__pairing"]),
    )

    violations = check_base_excludes_nothing(world)

    assert violations == ["security-logs/base.yaml: base excludes ['engine__pairing']"]


def test_engine_kinds_refuses_unnamed_kind_with_rows(tmp_path: Path) -> None:
    """R4: nhs base without the `clinical_events` name leaves a kind with rows unnamed."""
    world = copy_world("nhs", tmp_path)
    edit_yaml(
        world / "base.yaml",
        lambda doc: _rename_entry(doc, "records__engine__decision").pop("name"),
    )

    violations = check_engine_kinds_named_iff_rows(world)

    assert violations == [
        "nhs/base.yaml: engine kind 'engine__decision' has rows but no rename name"
    ]


def test_engine_kinds_refuses_named_empty_kind(tmp_path: Path) -> None:
    """R4: security-logs base naming the empty `engine__pairing` is refused."""
    world = copy_world("security-logs", tmp_path)
    edit_yaml(
        world / "base.yaml",
        lambda doc: doc["base"]["rename"].append(
            {"table": "records__engine__pairing", "name": "host_pairings"}
        ),
    )

    violations = check_engine_kinds_named_iff_rows(world)

    assert violations == [
        "security-logs/base.yaml: engine kind 'engine__pairing' is listed empty"
        " in expected-empty.yaml but named 'host_pairings'"
    ]


def test_calendar_refuses_one_day_short(tmp_path: Path) -> None:
    """R5: a calendar ending one day before the span end does not cover it."""
    world = copy_world("nhs", tmp_path)
    edit_yaml(
        world / "dimensional.yaml",
        lambda doc: doc["date_dimension"].update(to="2025-12-30"),
    )

    violations = check_calendar_covers_span(world)

    assert violations == [
        "nhs/dimensional.yaml: date_dimension.to 2025-12-30 is before the span"
        " end 2025-12-31"
    ]


def _replace_in(path: Path, old: str, new: str) -> None:
    """Replace the one occurrence of `old` in the file `path` with `new`."""
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, old
    path.write_text(text.replace(old, new), encoding="utf-8")


def test_readme_names_refuse_a_renamed_table(tmp_path: Path) -> None:
    """R6: ride-sharing's `fact_trip` renamed in its config leaves the README's
    `fact_trip.*` tokens naming a table no config publishes."""
    world = copy_world("ride-sharing", tmp_path)
    edit_yaml(
        world / "dimensional.yaml",
        lambda doc: next(
            t for t in doc["dimensional"]["tables"] if t["name"] == "fact_trip"
        ).update(name="fact_ride"),
    )

    violations = check_readme_names(world)

    assert violations
    assert all("names table 'fact_trip'" in v for v in violations), violations


def test_readme_names_refuse_an_undeclared_column(tmp_path: Path) -> None:
    """R6: a prose token naming a column the dimensional table does not declare
    is refused, naming the line."""
    world = copy_world("retail", tmp_path)
    _replace_in(
        world / "README.md",
        "`dim_customer.acquisition_source`",
        "`dim_customer.signup_channel`",
    )

    violations = check_readme_names(world)

    assert len(violations) == 1, violations
    assert violations[0].startswith("retail/README.md:")
    assert (
        "names column 'signup_channel', which 'dim_customer' does not declare"
        in (violations[0])
    )


def test_readme_names_refuse_a_block_without_an_export(tmp_path: Path) -> None:
    """R6: a SQL block whose export line is gone names no export."""
    world = copy_world("retail", tmp_path)
    readme = world / "README.md"
    text = readme.read_text(encoding="utf-8")
    readme.write_text(
        text.replace("```sql\n-- on the dimensional.yaml export\n", "```sql\n", 1),
        encoding="utf-8",
    )

    violations = check_readme_names(world)

    assert len(violations) == 1, violations
    assert violations[0].endswith(
        "sql block names no export (open it with `-- on the <config> export`)"
    )


def test_readme_names_refuse_a_block_on_a_missing_config(tmp_path: Path) -> None:
    """R6: a SQL block naming a config the world does not hold is refused."""
    world = copy_world("retail", tmp_path)
    readme = world / "README.md"
    text = readme.read_text(encoding="utf-8")
    readme.write_text(
        text.replace(
            "-- on the dimensional.yaml export", "-- on the warehouse.yaml export", 1
        ),
        encoding="utf-8",
    )

    violations = check_readme_names(world)

    assert len(violations) == 1, violations
    assert (
        "runs on 'warehouse.yaml', which is not a config of this world"
        in (violations[0])
    )


def test_readme_prose_refuses_an_export_without_an_overview(tmp_path: Path) -> None:
    """R7: a config naming no overlay, and one whose overlay's overview is
    empty, are refused, each by name."""
    world = copy_world("retail", tmp_path)
    edit_yaml(world / "source.yaml", lambda doc: doc.pop("readme_overlay"))
    (world / "README-blank.md").write_text("## overview\n", encoding="utf-8")
    edit_yaml(
        world / "base.yaml", lambda doc: doc.update(readme_overlay="README-blank.md")
    )

    violations = check_readme_prose(world)

    assert violations == [
        "retail/base.yaml: README-blank.md has no overview",
        "retail/source.yaml: names no readme_overlay",
    ]


def test_readme_prose_refuses_a_word_of_how_the_data_was_made(tmp_path: Path) -> None:
    """R7: "simulated" in a title, "horizon" in a column's description, and
    "tape" and the inflections of "emit" and "simulate" in an overlay, are
    refused, each naming its file and the word; "simultaneous" and "remit" are
    not."""
    world = copy_world("retail", tmp_path)

    def plant(doc: dict[str, Any]) -> None:
        doc["title"] = "Simulated shop: app database"
        table = doc["source"]["tables"][0]
        table["descriptions"]["prop__tier"] = "The tier at the horizon."

    edit_yaml(world / "source.yaml", plant)
    overlay = world / "README-overview.md"
    overlay.write_text(
        overlay.read_text(encoding="utf-8")
        + "\nRead it to the tape's end.\n"
        + "Emitted rows, as it emits or is emitting them.\n"
        + "It simulates a shop; simulating two needs simulations.\n"
        + "Simultaneous orders are within its remit.\n",
        encoding="utf-8",
    )

    violations = check_readme_prose(world)

    assert violations == [
        "retail/source.yaml: holds 'simulated': 'Simulated shop: app database'",
        "retail/source.yaml: holds 'horizon': 'The tier at the horizon.'",
        "retail/README-overview.md: holds 'tape': \"Read it to the tape's end.\"",
        *(
            f"retail/README-overview.md: holds '{word}':"
            " 'Emitted rows, as it emits or is emitting them.'"
            for word in ("emitted", "emits", "emitting")
        ),
        *(
            f"retail/README-overview.md: holds '{word}':"
            " 'It simulates a shop; simulating two needs simulations.'"
            for word in ("simulates", "simulating", "simulations")
        ),
    ]


#: A query as a page writes it, with no result below it.
_PLANTED_QUERY = "```sql\n-- on the dimensional.yaml export\nselect 1 as one;\n```\n"

_PLANTED_TABLE = "\n| one |\n|---:|\n| 1 |\n"


def _plant_query(world: Path, answer: str, page: str = "README.md") -> str:
    """Append `_PLANTED_QUERY` and `answer` to the world's `page`; the
    `<world>/<page>:<line>` a violation of that block opens with."""
    readme = world / page
    text = readme.read_text(encoding="utf-8") + "\n"
    readme.write_text(text + _PLANTED_QUERY + answer, encoding="utf-8")
    return f"{world.name}/{page}:{len(text.splitlines()) + 1}"


@pytest.mark.parametrize(
    "answer",
    ["", "\nOne row: 1.\n", "\nResult:\n\nOne row.\n", f"\nResults:\n{_PLANTED_TABLE}"],
    ids=["nothing", "prose", "caption-without-a-table", "another-caption"],
)
def test_queries_refuse_a_block_without_an_answer(tmp_path: Path, answer: str) -> None:
    """R8: a SQL block that neither expects no rows nor prints a captioned
    result is refused, naming its line."""
    world = copy_world("retail", tmp_path)
    where = _plant_query(world, answer)

    violations = check_queries_state_their_answer(world)

    assert violations == [
        f"{where}: sql block prints no result (add a table under `Result:`, or"
        " open the block with `-- expect: no rows`)"
    ]


def test_queries_refuse_an_overlay_block_without_an_answer(tmp_path: Path) -> None:
    """R8: an overlay's SQL block is held to the rule as the README.md's are,
    named by the overlay's file and line."""
    world = copy_world("nhs", tmp_path)
    where = _plant_query(world, "\nOne row: 1.\n", "README-overlay.md")

    violations = check_queries_state_their_answer(world)

    assert violations == [
        f"{where}: sql block prints no result (add a table under `Result:`, or"
        " open the block with `-- expect: no rows`)"
    ]


def test_queries_refuse_only_a_corrupted_result(tmp_path: Path) -> None:
    """R8: a result printed only for the corrupted extract leaves the query
    without its clean answer."""
    world = copy_world("retail", tmp_path)
    where = _plant_query(world, f"\nResult on the corrupted extract:\n{_PLANTED_TABLE}")

    violations = check_queries_state_their_answer(world)

    assert violations == [
        f"{where}: sql block prints no result but the corrupted extract's (add a"
        " table under `Result:`, or open the block with `-- expect: no rows`)"
    ]


def test_queries_refuse_a_corrupted_result_in_a_world_that_corrupts_nothing(
    tmp_path: Path,
) -> None:
    """R8: ride-sharing has no `corrupt.yaml`, so no page of it prints a result
    on a corrupted extract."""
    world = copy_world("ride-sharing", tmp_path)
    where = _plant_query(
        world,
        f"\nResult:\n{_PLANTED_TABLE}"
        f"\nResult on the corrupted extract:\n{_PLANTED_TABLE}",
    )

    violations = check_queries_state_their_answer(world)

    assert violations == [
        f"{where}: sql block prints a result on the corrupted extract, but the"
        " world has no corrupt.yaml"
    ]


def test_ships_no_origin_refuses_every_way_to_ship_it(tmp_path: Path) -> None:
    """R9: a dimensional column reading `origin_number`, a source `columns`
    entry and `rename` key naming it, and base's `include_origin` are each
    refused by place; security-logs' `where: {origin: ...}` splits are not."""
    world = copy_world("security-logs", tmp_path)

    def widen_dim_host(doc: dict[str, Any]) -> None:
        table = next(t for t in doc["dimensional"]["tables"] if t["name"] == "dim_host")
        table["columns"].append({"name": "fleet_number", "from": "origin_number"})

    def widen_fleet_hosts(doc: dict[str, Any]) -> None:
        table = next(t for t in doc["source"]["tables"] if t["name"] == "fleet_hosts")
        table["columns"].append("origin_number")
        table["rename"]["origin_number"] = "fleet_number"

    edit_yaml(world / "dimensional.yaml", widen_dim_host)
    edit_yaml(world / "source.yaml", widen_fleet_hosts)
    edit_yaml(world / "base.yaml", lambda doc: doc["base"].update(include_origin=True))

    violations = check_ships_no_origin(world)

    assert violations == [
        "security-logs/base.yaml: sets base.include_origin",
        "security-logs/dimensional.yaml: names dimensional.tables[0].columns[6].from,"
        " an origin column",
        "security-logs/source.yaml: names source.tables[1].columns[8], an origin"
        " column",
        "security-logs/source.yaml: names source.tables[1].rename.origin_number,"
        " an origin column",
    ]
