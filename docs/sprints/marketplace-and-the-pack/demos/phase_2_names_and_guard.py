#!/usr/bin/env python
"""
Demo: the answer keys in the domain's words, the security-logs tiers inside
the exports, and the example guard over every world.

  (a) Prints nhs's and security-logs' base table names (from `rename`) beside
      the engine kind or type each one names, and asserts the base names:
      nhs clinical_events, appointments, specialty_queues (engine__pairing
      and engine__waiter keep their contract names); security-logs hosts,
      accounts, servers, firewall_rules, security_events (engine__pairing
      keeps its contract name).
  (b) security-logs' overlays: source.yaml names README-hunt.md,
      dimensional.yaml and base.yaml name README-evaluate.md; each overlay
      parses with an `## overview` slot and no table slot; README-hunt.md
      holds no token of labels.yaml as a word.
  (c) Every table and `table.column` token in the security-logs README is a
      declared table or column of its configs, and every topic token a
      declared topic.
  (d) Every guard rule of tests/recipes/test_example_configs.py runs over
      every world (each `docs/examples/*/` holding a `.yaml`) and prints its
      verdict; every base name of (a) passes `kind_vocabulary_violation`.

The base-name and README checks are the earlier sprint's demos', imported
from them. Part (d) imports the guard from the test suite, which runs it on
every pytest run; the demo prints what it finds.

Needs no bundle. Exit 0 only when every claim holds.

Sprint: marketplace-and-the-pack
Phase: 2

Run from the worktree root (an optional argument names another examples
directory, which is how a mutated copy is checked):
    timeout 300 uv run python \
        docs/sprints/marketplace-and-the-pack/demos/phase_2_names_and_guard.py \
        [EXAMPLES_DIR]
"""

from __future__ import annotations

import argparse
import importlib
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

from fabulexa_forge.config.loader import load_export_config, load_stream_config
from fabulexa_forge.exporters.companion.overlay import load_readme_overlay
from fabulexa_forge.exporters.streaming.engine import build_topic_set

if TYPE_CHECKING:
    from fabulexa_forge.config.models import ExportConfig

#: The earlier sprint's demos, whose checks this demo reuses.
_PRIOR_DEMOS = Path(__file__).resolve().parents[2] / "retail-and-ride-sharing" / "demos"
sys.path.insert(0, str(_PRIOR_DEMOS))
ride = importlib.import_module("phase_1_ride_sharing")
retail = importlib.import_module("phase_2_retail_tables")

EXAMPLES = ride.REPO / "docs" / "examples"

#: The test suite's root, the import root of its `_support` and `recipes`.
TESTS = ride.REPO / "tests"

#: Each world's base name per kind; None keeps the contract name (no rows).
BASE_NAMES: dict[str, dict[str, str | None]] = {
    "nhs": {
        "engine__decision": "clinical_events",
        "engine__booking": "appointments",
        "engine__queue": "specialty_queues",
        "engine__pairing": None,
        "engine__waiter": None,
    },
    "security-logs": {
        "host": "hosts",
        "account": "accounts",
        "server": "servers",
        "fw_rule": "firewall_rules",
        "engine__decision": "security_events",
        "engine__pairing": None,
    },
}

SECURITY_LOGS = "security-logs"

#: Each security-logs config's overlay: the hunt handout or the warning.
OVERLAYS = {
    "source.yaml": "README-hunt.md",
    "dimensional.yaml": "README-evaluate.md",
    "base.yaml": "README-evaluate.md",
}
HUNT_OVERLAY = "README-hunt.md"
LABELS = "labels.yaml"

#: A source state table's default structural columns (docs/architecture/source.md).
STATE_TABLE_DEFAULTS = frozenset(
    {"created_at", "updated_at", "active", "deactivated_at"}
)

_WORD = re.compile(r"[A-Za-z0-9_]+")

#: A table-name pattern in prose: a prefix, then `<placeholder>` or `*`.
_TABLE_PATTERN = re.compile(r"\b((?:dim|fact|bridge)_[a-z0-9_]*_)(?:<[a-z_]+>|\*)")


def check_base_names(world: Path, expected: dict[str, str | None]) -> list[str]:
    """base.yaml names every kind of `expected` as it says, and prints each."""
    got = retail.base_names_by_kind(load_export_config(world / "base.yaml"))
    failures: list[str] = []
    for kind in sorted(set(got) | set(expected)):
        print(f"    {kind:18} base {got.get(kind) or kind}")
    for kind, name in expected.items():
        if got.get(kind) != name:
            failures.append(
                f"{world.name} base names {kind} {got.get(kind)!r}, not {name!r}"
            )
    return failures


def check_overlay_lines(world: Path) -> list[str]:
    """Each config names its overlay; each overlay is an overview, no table slot."""
    failures: list[str] = []
    for config, overlay in OVERLAYS.items():
        named = load_export_config(world / config).readme_overlay
        print(f"    {config:17} readme_overlay {named}")
        if named != overlay:
            failures.append(f"{config} names overlay {named!r}, not {overlay!r}")
    for overlay in sorted(set(OVERLAYS.values())):
        parsed = load_readme_overlay(world / overlay)
        print(
            f"    {overlay:19} overview {parsed.overview is not None},"
            f" table slots {sorted(parsed.table_notes)}"
        )
        if parsed.overview is None or parsed.table_notes:
            failures.append(f"{overlay} is not an overview-only overlay")
    return failures


def check_hunt_label_free(world: Path) -> list[str]:
    """README-hunt.md holds no labels.yaml token as a word."""
    labels = yaml.safe_load((world / LABELS).read_text(encoding="utf-8"))["tokens"]
    words = set(_WORD.findall((world / HUNT_OVERLAY).read_text(encoding="utf-8")))
    leaked = sorted(set(labels) & words)
    print(
        f"    {HUNT_OVERLAY}: {len(words)} words, {len(labels)} label tokens,"
        f" leaked {leaked or 'none'}"
    )
    return [f"{HUNT_OVERLAY} names label {token}" for token in leaked]


def source_declared(config: ExportConfig) -> dict[str, set[str]]:
    """Every source table (and the events log) with its declared columns.

    The earlier demo's `source_declared`, for configs whose tables may carry
    no `rename` (its `source_columns` assumes one): a state table's identity
    renders as `id`, every `columns:` entry ships under its rename, and every
    rename target is an output column. A state table without `columns:`
    projects the mode's default set, whose structural columns are published
    names (STATE_TABLE_DEFAULTS); its property columns are the emit's and are
    not counted.
    """
    assert config.source is not None
    tables: dict[str, set[str]] = {}
    for table in config.source.tables:
        rename = table.rename or {}
        names = {rename.get(c, c) for c in table.columns or ()} | set(rename.values())
        if table.kind is not None:
            names.add("id")
            if table.columns is None:
                names |= STATE_TABLE_DEFAULTS
        tables[table.name] = names
    if config.source.events is not None:
        tables[config.source.events.name] = set()
    return tables


def check_security_logs_readme(world: Path) -> list[str]:
    """The README's table, column and topic tokens are declared ones."""
    declared = {
        "dimensional.yaml": ride.dimensional_declared(
            load_export_config(world / "dimensional.yaml")
        ),
        "source.yaml": source_declared(load_export_config(world / "source.yaml")),
        "base.yaml": ride.base_declared(load_export_config(world / "base.yaml")),
    }
    topics = set(build_topic_set(load_stream_config(world / ride.STREAM_CONFIG)))
    text = (world / "README.md").read_text(encoding="utf-8")
    failures = check_table_patterns(text, declared)
    return failures + ride.check_readme_names(
        _TABLE_PATTERN.sub("", text), declared, topics
    )


def check_table_patterns(
    text: str, declared: dict[str, dict[str, set[str]]]
) -> list[str]:
    """Each `prefix_<placeholder>` or `prefix_*` pattern matches a declared table."""
    tables = {name for by_table in declared.values() for name in by_table}
    failures: list[str] = []
    for prefix in sorted(set(_TABLE_PATTERN.findall(text))):
        matches = sorted(t for t in tables if t.startswith(prefix))
        print(f"    pattern {prefix}*: {matches}")
        if not matches:
            failures.append(f"README pattern {prefix}* matches no declared table")
    return failures


def check_guard(examples: Path) -> list[str]:
    """Every guard rule over every world, and the base names' vocabulary."""
    # The guard lives in the test suite; its import root is tests/.
    sys.path.insert(0, str(TESTS))
    from _support.kind_vocabulary import kind_vocabulary_violation
    from recipes.test_example_configs import (
        check_base_excludes_nothing,
        check_calendar_covers_span,
        check_engine_kinds_named_iff_rows,
        check_known_shapes_load,
        check_no_kind_vocabulary_names,
        example_worlds,
    )

    rules = (
        ("R1 known shape, loads", check_known_shapes_load),
        ("R2 no kind vocabulary", check_no_kind_vocabulary_names),
        ("R3 base excludes nothing", check_base_excludes_nothing),
        ("R4 engine kind named iff rows", check_engine_kinds_named_iff_rows),
        ("R5 calendar covers span", check_calendar_covers_span),
    )
    failures: list[str] = []
    for world in example_worlds(examples):
        for label, rule in rules:
            violations = rule(world)
            print(f"    {world.name:26} {label:30} {violations or 'pass'}")
            failures += violations
    for names in BASE_NAMES.values():
        for name in filter(None, names.values()):
            reason = kind_vocabulary_violation(name)
            if reason is not None:
                failures.append(f"base name {name}: {reason}")
    return failures


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 2)[1])
    parser.add_argument("examples", nargs="?", type=Path, default=EXAMPLES)
    examples = parser.parse_args(argv[1:]).examples
    failures: list[str] = []
    print("(a) base names")
    for world, expected in BASE_NAMES.items():
        print(f"  {world}")
        failures += check_base_names(examples / world, expected)
    security_logs = examples / SECURITY_LOGS
    print("(b) the security-logs overlays")
    failures += check_overlay_lines(security_logs)
    failures += check_hunt_label_free(security_logs)
    print("(c) the security-logs README")
    failures += check_security_logs_readme(security_logs)
    print("(d) the guard")
    failures += check_guard(examples)
    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print(
        "SUCCESS: nhs base ships clinical_events, appointments and"
        " specialty_queues, security-logs base hosts, accounts, servers,"
        " firewall_rules and security_events, the empty engine kinds under"
        " their contract names; source.yaml opens its README with the label-free"
        " hunt overlay, dimensional.yaml and base.yaml with the evaluate"
        " overlay; every security-logs README name is declared; every guard"
        " rule passes on every world"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
