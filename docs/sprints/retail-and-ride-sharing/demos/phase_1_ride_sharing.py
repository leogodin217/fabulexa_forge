#!/usr/bin/env python
"""
Demo: every ride-sharing example for base format 15, checked against its config.

  (a) Loads dimensional.yaml with `load_export_config` and prints each output
      table with its grain, kind and property.
  (b) No table is named after the base layer's kind vocabulary or starts with
      `engine__`, and the YAML carries no `sub_types` or `exclude` key.
  (c) A table at `membership` grain reads `engine__queue.waiters` (the wait
      fact), and `fact_trip` reaches its rider, pickup zone and driver through
      `trip.roles__bound`, each fk narrowed to its role.
  (d) `date_dimension` is 2026-01-05..2026-01-12, the emit's span.
  (e) expected-empty.yaml's `dimensional:` section names only declared tables.
  (f) Loads source.yaml and base.yaml with `load_export_config` and
      stream.yaml with `load_stream_config`, and prints each one's tables or
      topics.
  (g) No source table, base table (bar base's empty engine kinds) or topic is
      named after kind vocabulary or starts with `engine__`; no config carries
      `sub_types` or `exclude`.
  (h) source.yaml ships a table over `engine__queue` and a junction over its
      `waiters`, and no table, events source or stream ignores
      `capacity__queue`.
  (i) expected-empty.yaml's `source:` names only declared tables, and its
      `base:` keys are exactly `engine__pairing`.
  (j) Every demo.yaml join resolves against `build_topic_set`, and the joins
      equal the pinned list (none: a read-back preset).
  (k) Every table and `table.column` token in README.md is a declared table
      (or dim_date) or a declared column of one, every topic token is a
      declared topic, and every SQL block's FROM and JOIN targets are tables
      of the config the block names.

Needs no bundle. Exit 0 only when every claim holds. The module-level checks
take a loaded config or a path, so the later phase demos import them.

With `--exports DIR` (DIR holding dimensional.duckdb, source.duckdb and
base.duckdb, the three real exports) it runs part (k) against the exports
instead: every name is looked up in `duckdb_columns()`, and every SQL block
runs on the export of the config it names and prints its result.

Sprint: retail-and-ride-sharing
Phase: 1

Run from the worktree root (an optional argument names another examples
directory, which is how a mutated copy is checked):
    timeout 300 uv run python \
        docs/sprints/retail-and-ride-sharing/demos/phase_1_ride_sharing.py \
        [EXAMPLES_DIR] [--exports DIR]
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

import duckdb
import yaml

from fabulexa_forge.config.loader import load_export_config, load_stream_config
from fabulexa_forge.config.models import KindStream
from fabulexa_forge.exporters.date_dimension import DATE_DIMENSION_TABLE_NAME
from fabulexa_forge.exporters.streaming.engine import build_topic_set

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fabulexa_forge.config.models import (
        ExportConfig,
        SourceTableDecl,
        StreamConfig,
        TableDecl,
    )

REPO = Path(__file__).resolve().parents[4]
RIDE_SHARING = REPO / "docs" / "examples" / "ride-sharing"

#: The base layer's kind vocabulary, with the bare nouns of the engine kinds
#: (export-config skill, Naming): no table or topic is named after one.
KIND_VOCABULARY = (
    "actor",
    "entity",
    "resource",
    "journey_instance",
    "tick_decision",
    "queue",
    "decision",
    "pairing",
    "id",
)

#: Grammar keys no config of these worlds may carry.
FORBIDDEN_KEYS = ("sub_types", "exclude")

#: Table-name prefixes a warehouse puts before the noun.
_TABLE_PREFIXES = ("dim_", "fact_", "bridge_")

#: The roles `fact_trip` binds through trip.roles__bound.
TRIP_ROLES = ("rider", "pickup_zone", "driver")

#: The emit's span: runtime.start_datetime to start + slice_at.
CALENDAR = (date(2026, 1, 5), date(2026, 1, 12))

#: The export configs, by file name; the stream config and preset beside them.
EXPORT_CONFIGS = ("dimensional.yaml", "source.yaml", "base.yaml")
STREAM_CONFIG = "stream.yaml"
PRESET = "demo.yaml"

#: The base tables that ship empty under their contract name.
BASE_EMPTY_KINDS = frozenset({"engine__pairing"})

#: The pinned mixer joins: none, the preset is read-back.
PINNED_JOINS: list[dict[str, str]] = []

#: The queue source ships, and the reference to it no config may ignore.
QUEUE_KIND = "engine__queue"
QUEUE_WAITERS = "waiters"
QUEUE_REFERENCE = "capacity__queue"

#: File suffixes a `name.suffix` token in a README carries (not table.column).
_FILE_SUFFIXES = frozenset({"yaml", "md", "duckdb", "json", "jsonl", "sh", "py"})

_TABLE_TOKEN = re.compile(r"\b(?:dim|fact|bridge)_[a-z0-9_]+")
_DOTTED_TOKEN = re.compile(r"(?<![\w$.])([a-z_][a-z0-9_]*)\.([a-z_][a-z0-9_]*)\b")
_SQL_BLOCK = re.compile(r"```sql\n(.*?)```", re.DOTALL)
_SQL_TARGET = re.compile(r"-- on the (\S+\.yaml) export")
_FROM_JOIN = re.compile(r"\b(?:from|join)\s+([a-z_][a-z0-9_]*)")


def name_stem(name: str) -> str:
    """The noun a table or topic name gives: its namespace and prefix dropped."""
    stem = name.rsplit(".", 1)[-1]
    for prefix in _TABLE_PREFIXES:
        if stem.startswith(prefix):
            return stem[len(prefix) :]
    return stem


def _forms(word: str) -> set[str]:
    """A vocabulary word, its plural and its `-ies` plural."""
    forms = {word, f"{word}s"}
    if word.endswith("y"):
        forms.add(f"{word[:-1]}ies")
    return forms


def check_vocabulary(names: Iterable[str]) -> list[str]:
    """No name's stem is a kind-vocabulary word; none starts with `engine__`."""
    failures: list[str] = []
    for name in names:
        stem = name_stem(name)
        hits = [w for w in KIND_VOCABULARY if stem in _forms(w)]
        if hits:
            failures.append(f"{name} is named after kind vocabulary {hits[0]!r}")
        if stem.startswith("engine__"):
            failures.append(f"{name} starts with engine__")
    return failures


def _keys(node: object) -> Iterable[str]:
    """Every mapping key at any depth of a parsed YAML document."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield str(key)
            yield from _keys(value)
    elif isinstance(node, list):
        for item in node:
            yield from _keys(item)


def check_forbidden_keys(path: Path) -> list[str]:
    """The YAML file carries no `sub_types` or `exclude` key at any depth."""
    found = set(_keys(yaml.safe_load(path.read_text(encoding="utf-8"))))
    return [f"{path.name} carries {k!r}" for k in FORBIDDEN_KEYS if k in found]


def dimensional_tables(config: ExportConfig) -> list[TableDecl]:
    """The declared tables of a dimensional config."""
    assert config.dimensional is not None
    return config.dimensional.tables


def check_membership_grain(tables: list[TableDecl], kind: str, prop: str) -> list[str]:
    """Some table reads the collection `(kind, prop)` at membership grain."""
    readers = [
        t.name
        for t in tables
        if t.source.grain == "membership"
        and t.source.kind == kind
        and t.source.property == prop
    ]
    print(f"    membership grain over {kind}.{prop}: {readers or 'none'}")
    return [] if readers else [f"no table at membership grain over {kind}.{prop}"]


def check_role_fks(table: TableDecl, prop: str, roles: Iterable[str]) -> list[str]:
    """Each role has one membership fk over `prop` narrowed to that role."""
    bound: dict[str, str] = {}
    for column in table.columns:
        fk = column.fk
        if fk is None or fk.property != prop or fk.where is None:
            continue
        role = fk.where.get("elem__role_name")
        if fk.via == "membership" and isinstance(role, str):
            bound[role] = column.name
    print(f"    {table.name} fks over {prop}: {bound}")
    return [
        f"{table.name} has no fk over {prop} where elem__role_name = {role!r}"
        for role in roles
        if role not in bound
    ]


def check_calendar(config: ExportConfig, span: tuple[date, date]) -> list[str]:
    """`date_dimension` covers exactly `span`."""
    calendar = config.date_dimension
    got = None if calendar is None else (calendar.from_, calendar.to)
    print(f"    date_dimension: {got}")
    return [] if got == span else [f"date_dimension is {got}, expected {span}"]


def check_expected_empty(path: Path, mode: str, declared: Iterable[str]) -> list[str]:
    """expected-empty.yaml's `mode` section is present and names only `declared`."""
    allow = yaml.safe_load(path.read_text(encoding="utf-8"))
    if mode not in allow:
        return [f"{path.name} has no {mode}: section"]
    names = set(declared)
    print(f"    {path.name} {mode}: {sorted(allow[mode]) or '{}'}")
    return [
        f"{path.name} {mode}: names undeclared table {t}"
        for t in allow[mode]
        if t not in names
    ]


def check_warehouse(examples: Path) -> list[str]:
    """Parts (a) to (e) on `examples`/dimensional.yaml and expected-empty.yaml."""
    path = examples / "dimensional.yaml"
    config = load_export_config(path)
    tables = dimensional_tables(config)
    print(f"(a) {path.name}: {len(tables)} tables and {DATE_DIMENSION_TABLE_NAME}")
    for t in tables:
        read = f"{t.source.kind}.{t.source.property}"
        print(f"    {t.name:24} {t.source.grain:16} {read}")
    by_name = {t.name: t for t in tables}
    print("(b) vocabulary and forbidden keys")
    failures = check_vocabulary(by_name) + check_forbidden_keys(path)
    print("(c) the wait fact and the trip's role fks")
    failures += check_membership_grain(tables, "engine__queue", "waiters")
    if "fact_trip" in by_name:
        failures += check_role_fks(by_name["fact_trip"], "roles__bound", TRIP_ROLES)
    else:
        failures.append("no fact_trip table")
    print("(d) the calendar")
    failures += check_calendar(config, CALENDAR)
    print("(e) the zero-row allowlist")
    declared = [*by_name, DATE_DIMENSION_TABLE_NAME]
    failures += check_expected_empty(
        examples / "expected-empty.yaml", "dimensional", declared
    )
    return failures


def source_columns(table: SourceTableDecl) -> set[str]:
    """The output columns a source table's config itself names.

    A state table's identity renders as `id` (the mode's published idiom);
    every `columns:` entry ships under its rename; every rename target is an
    output column. A default-projection column the config never names is not
    counted: the README cites only the names the config declares.
    """
    names = {table.rename.get(c, c) for c in table.columns or ()}
    names |= set(table.rename.values())
    if table.kind is not None:
        names.add("id")
    return names


def source_declared(config: ExportConfig) -> dict[str, set[str]]:
    """Every source table (and the events log) with its declared columns."""
    assert config.source is not None
    tables = {t.name: source_columns(t) for t in config.source.tables}
    if config.source.events is not None:
        tables[config.source.events.name] = set()
    return tables


def base_declared(config: ExportConfig) -> dict[str, set[str]]:
    """Every base table the config renames, with its renamed columns."""
    assert config.base is not None
    return {
        r.name or r.table.removeprefix("records__"): set(r.columns.values())
        for r in config.base.rename
    }


def dimensional_declared(config: ExportConfig) -> dict[str, set[str]]:
    """Every dimensional table with its declared columns, and dim_date."""
    tables = {t.name: {c.name for c in t.columns} for t in dimensional_tables(config)}
    tables[DATE_DIMENSION_TABLE_NAME] = set()
    return tables


def check_queue_shipped(config: ExportConfig) -> list[str]:
    """Source ships the queue and a junction over its waiters."""
    assert config.source is not None
    tables = config.source.tables
    queue = [t.name for t in tables if t.kind == QUEUE_KIND]
    waits = [
        t.name
        for t in tables
        if t.membership is not None
        and (t.membership.kind, t.membership.property) == (QUEUE_KIND, QUEUE_WAITERS)
    ]
    print(f"    table over {QUEUE_KIND}: {queue or 'none'}")
    print(f"    junction over {QUEUE_KIND}.{QUEUE_WAITERS}: {waits or 'none'}")
    failures = [] if queue else [f"source ships no table over {QUEUE_KIND}"]
    if not waits:
        failures.append(f"source ships no junction over {QUEUE_KIND}.{QUEUE_WAITERS}")
    return failures


def check_reference_kept(source: ExportConfig, stream: StreamConfig) -> list[str]:
    """No source table, events source or stream ignores the queue reference."""
    assert source.source is not None
    ignores: list[tuple[str, Iterable[str]]] = [
        (f"table {t.name}", t.ignore or ()) for t in source.source.tables
    ]
    if source.source.events is not None:
        ignores += [
            (f"events source #{i}", s.ignore or ())
            for i, s in enumerate(source.source.events.sources, 1)
        ]
    ignores += [
        (f"stream {s.name}", s.ignore or ())
        for s in stream.streams
        if isinstance(s, KindStream)
    ]
    hits = [
        where
        for where, names in ignores
        if {QUEUE_REFERENCE, f"prop__{QUEUE_REFERENCE}"} & set(names)
    ]
    print(f"    ignores of {QUEUE_REFERENCE}: {hits or 'none'}")
    return [f"{where} ignores {QUEUE_REFERENCE}" for where in hits]


def check_expected_keys(path: Path, mode: str, expected: frozenset[str]) -> list[str]:
    """expected-empty.yaml's `mode` section names exactly `expected`."""
    got = set(yaml.safe_load(path.read_text(encoding="utf-8")).get(mode) or {})
    print(f"    {path.name} {mode}: {sorted(got)}")
    return [] if got == expected else [f"{path.name} {mode}: is {got}, not {expected}"]


def check_joins(
    preset: Path, topics: set[str], pinned: list[dict[str, str]]
) -> list[str]:
    """Every preset join names declared topics; the joins equal `pinned`."""
    joins = yaml.safe_load(preset.read_text(encoding="utf-8")).get("joins") or []
    print(f"    {preset.name} joins: {joins}")
    failures = [
        f"{preset.name} join {side} {entry[side]!r} is not a topic"
        for entry in joins
        for side in ("fact", "dim")
        if entry[side] not in topics
    ]
    if joins != pinned:
        failures.append(f"{preset.name} joins {joins} != pinned {pinned}")
    return failures


def sql_blocks(text: str) -> list[tuple[str, str]]:
    """Each ```sql block of a README with the config its first line names."""
    blocks: list[tuple[str, str]] = []
    for body in _SQL_BLOCK.findall(text):
        target = _SQL_TARGET.match(body)
        blocks.append((target.group(1) if target else "", body))
    return blocks


def check_readme_names(
    text: str,
    tables: dict[str, dict[str, set[str]]],
    topics: set[str],
) -> list[str]:
    """Every table, table.column and topic token of a README names a real one.

    `tables` maps each config file name to its tables and their columns. A
    `name.suffix` token whose suffix is a file type is a file; one whose head
    is a topic namespace must be a topic; every other is `table.column`,
    looked up in every config's tables. Each SQL block names its config on
    its first line, and its FROM and JOIN targets must be tables of it.
    """
    union: dict[str, set[str]] = {}
    for by_table in tables.values():
        for name, columns in by_table.items():
            union.setdefault(name, set()).update(columns)
    namespaces = {t.split(".", 1)[0] for t in topics if "." in t}
    failures = [
        f"README names undeclared table {t}"
        for t in sorted(set(_TABLE_TOKEN.findall(text)))
        if t not in union
    ]
    dotted = sorted(set(_DOTTED_TOKEN.findall(text)))
    for head, tail in dotted:
        if tail in _FILE_SUFFIXES:
            continue
        if head in namespaces:
            if f"{head}.{tail}" not in topics:
                failures.append(f"README names undeclared topic {head}.{tail}")
        elif head not in union:
            failures.append(f"README names {head}.{tail}: no table {head}")
        elif tail not in union[head]:
            failures.append(f"README names {head}.{tail}, not a column of {head}")
    blocks = sql_blocks(text)
    for i, (target, body) in enumerate(blocks, 1):
        if target not in tables:
            failures.append(f"README SQL block {i} names no known config ({target!r})")
            continue
        failures += [
            f"README SQL block {i} reads {t}, not a table of {target}"
            for t in _FROM_JOIN.findall(body)
            if t not in tables[target]
        ]
    print(
        f"    README: {len(dotted)} dotted tokens, {len(blocks)} SQL blocks,"
        f" {len(union)} tables across {sorted(tables)}"
    )
    return failures


def export_columns(path: Path) -> dict[str, set[str]]:
    """Every table of a DuckDB export with its columns (`duckdb_columns()`)."""
    with duckdb.connect(str(path), read_only=True) as con:
        rows = con.execute(
            "select table_name, column_name from duckdb_columns()"
            " where database_name = current_database()"
        ).fetchall()
    tables: dict[str, set[str]] = {}
    for table, column in rows:
        tables.setdefault(table, set()).add(column)
    return tables


def run_readme_sql(text: str, exports: dict[str, Path]) -> list[str]:
    """Run every SQL block on the export of the config it names; print results."""
    failures: list[str] = []
    for i, (target, body) in enumerate(sql_blocks(text), 1):
        if target not in exports:
            failures.append(f"README SQL block {i} names no export ({target!r})")
            continue
        with duckdb.connect(str(exports[target]), read_only=True) as con:
            con.execute("set TimeZone = 'UTC'")
            try:
                rows = con.execute(body).fetchall()
            except duckdb.Error as exc:
                failures.append(f"README SQL block {i} on {target} failed: {exc}")
                continue
        print(f"    SQL block {i} on {target}: {rows}")
    return failures


def check_readme(
    readme: Path,
    declared: dict[str, dict[str, set[str]]],
    topics: set[str],
    exports: Path | None,
) -> list[str]:
    """A README's names against the configs, or its names and SQL on exports.

    `declared` maps each export config's file name to its declared tables and
    columns. With `exports` (a directory holding `<config stem>.duckdb` for
    each config), the names are looked up in the exports' `duckdb_columns()`
    instead, and every SQL block runs on the export of the config it names.
    """
    text = readme.read_text(encoding="utf-8")
    if exports is None:
        print(f"    {readme.name} names against the configs")
        return check_readme_names(text, declared, topics)
    print(f"    {readme.name} names and SQL against the exports in {exports}")
    paths = {name: exports / f"{Path(name).stem}.duckdb" for name in declared}
    real = {name: export_columns(path) for name, path in paths.items()}
    return check_readme_names(text, real, topics) + run_readme_sql(text, paths)


def check_examples(examples: Path, exports: Path | None) -> list[str]:
    """Parts (f) to (k) on the source, base, stream, preset and README."""
    dimensional = load_export_config(examples / "dimensional.yaml")
    source = load_export_config(examples / "source.yaml")
    base = load_export_config(examples / "base.yaml")
    stream = load_stream_config(examples / STREAM_CONFIG)
    declared = {
        "dimensional.yaml": dimensional_declared(dimensional),
        "source.yaml": source_declared(source),
        "base.yaml": base_declared(base),
    }
    topics = set(build_topic_set(stream))
    print("(f) the source, base and stream configs")
    for name in ("source.yaml", "base.yaml"):
        print(f"    {name}: {', '.join(declared[name])}")
    print(f"    {STREAM_CONFIG}: {', '.join(sorted(topics))}")
    print("(g) vocabulary and forbidden keys")
    named = [*declared["source.yaml"], *topics]
    named += [t for t in declared["base.yaml"] if t not in BASE_EMPTY_KINDS]
    failures = check_vocabulary(named)
    for name in (*EXPORT_CONFIGS, STREAM_CONFIG, PRESET):
        failures += check_forbidden_keys(examples / name)
    print("(h) the dispatch queue")
    failures += check_queue_shipped(source)
    failures += check_reference_kept(source, stream)
    print("(i) the zero-row allowlist")
    allow = examples / "expected-empty.yaml"
    failures += check_expected_empty(allow, "source", declared["source.yaml"])
    failures += check_expected_keys(allow, "base", BASE_EMPTY_KINDS)
    print("(j) the mixer preset")
    failures += check_joins(examples / PRESET, topics, PINNED_JOINS)
    print("(k) the README")
    return failures + check_readme(examples / "README.md", declared, topics, exports)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 2)[1])
    parser.add_argument("examples", nargs="?", type=Path, default=RIDE_SHARING)
    parser.add_argument("--exports", type=Path, default=None)
    args = parser.parse_args(argv[1:])
    failures = check_warehouse(args.examples) + check_examples(
        args.examples, args.exports
    )
    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print(
        "SUCCESS: no ride-sharing table or topic uses kind vocabulary, sub_types or"
        " exclude (base's empty engine__pairing aside); the warehouse has a"
        " membership-grain wait fact over engine__queue.waiters and role-narrowed"
        " fks over trip.roles__bound, dim_date 2026-01-05..2026-01-12; source ships"
        " the dispatch queue and its waits and ignores no capacity__queue; the"
        " allowlists hold; the preset's joins resolve and match the pin; every"
        " README name and SQL target is declared"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
