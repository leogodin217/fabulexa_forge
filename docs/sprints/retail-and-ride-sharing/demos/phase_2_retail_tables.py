#!/usr/bin/env python
"""
Demo: the retail warehouse, extract and answer key, checked against their configs.

  (a) Loads dimensional.yaml with `load_export_config` and prints each output
      table with its grain, kind and property.
  (b) No table is named after the base layer's kind vocabulary or starts with
      `engine__`, and the YAML carries no `sub_types` or `exclude` key.
  (c) The clickstream reads `engine__decision` at records grain, the
      comparisons read `engine__decision.bindings` at membership grain, and the
      storefront dim is Type 2 over the host's `status` and `error_rate`.
  (d) `date_dimension` is 2022-03-01..2025-01-01, the emit's span.
  (e) expected-empty.yaml's `dimensional:` section names only declared tables.
  (f) Loads source.yaml and base.yaml with `load_export_config` and prints each
      one's tables.
  (g) No source table, and no base table bar base's empty engine kinds, is
      named after kind vocabulary or starts with `engine__`; neither config
      carries `sub_types` or `exclude`.
  (h) Base names every kind source ships with source's table word, the
      clickstream's engine kind included; each empty engine kind keeps its
      contract name; and base elects the same keys as source.
  (i) expected-empty.yaml's `source:` names only declared tables, and its
      `base:` keys are exactly `engine__pairing`.

The vocabulary, forbidden-key, membership-grain, calendar, allowlist and
declared-table checks are the phase 1 demo's, imported from it.

Needs no bundle. Exit 0 only when every claim holds.

Sprint: retail-and-ride-sharing
Phase: 2

Run from the worktree root (an optional argument names another examples
directory, which is how a mutated copy is checked):
    timeout 300 uv run python \
        docs/sprints/retail-and-ride-sharing/demos/phase_2_retail_tables.py \
        [EXAMPLES_DIR]
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

from phase_1_ride_sharing import (
    BASE_EMPTY_KINDS,
    REPO,
    base_declared,
    check_calendar,
    check_expected_empty,
    check_expected_keys,
    check_forbidden_keys,
    check_membership_grain,
    check_vocabulary,
    dimensional_tables,
    source_declared,
)

from fabulexa_forge.config.loader import load_export_config
from fabulexa_forge.exporters.date_dimension import DATE_DIMENSION_TABLE_NAME

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fabulexa_forge.config.models import ExportConfig, TableDecl

RETAIL = REPO / "docs" / "examples" / "retail"

#: The emit's span: runtime.start_datetime to start + slice_at.
CALENDAR = (date(2022, 3, 1), date(2025, 1, 1))

#: The engine kind whose records are the clickstream, and its collection.
ACTION_KIND = "engine__decision"
ACTION_BINDINGS = "bindings"

#: The storefront host's kind and the tracked columns its Type-2 dim versions.
STOREFRONT_KIND = "infrastructure"
STOREFRONT_TRACKED = ("prop__status", "prop__error_rate")


def check_records_grain(tables: list[TableDecl], kind: str) -> list[str]:
    """Some table reads `kind` at records grain."""
    readers = [
        t.name for t in tables if t.source.grain == "records" and t.source.kind == kind
    ]
    print(f"    records grain over {kind}: {readers or 'none'}")
    return [] if readers else [f"no table at records grain over {kind}"]


def check_type2_over(
    tables: list[TableDecl], kind: str, tracked: Iterable[str]
) -> list[str]:
    """Some Type-2 dim over `kind` projects every column of `tracked`."""
    wanted = set(tracked)
    dims = [
        t.name
        for t in tables
        if t.scd == "type2"
        and t.source.kind == kind
        and wanted <= {c.from_ for c in t.columns}
    ]
    print(f"    Type-2 dims over {kind} carrying {sorted(wanted)}: {dims or 'none'}")
    return [] if dims else [f"no Type-2 dim over {kind} carrying {sorted(wanted)}"]


def check_warehouse(examples: Path) -> list[str]:
    """Parts (a) to (e) on `examples`/dimensional.yaml and expected-empty.yaml."""
    path = examples / "dimensional.yaml"
    config = load_export_config(path)
    tables = dimensional_tables(config)
    print(f"(a) {path.name}: {len(tables)} tables and {DATE_DIMENSION_TABLE_NAME}")
    for t in tables:
        read = f"{t.source.kind}.{t.source.property}"
        print(f"    {t.name:24} {t.source.grain:16} {t.scd or '':6} {read}")
    names = [t.name for t in tables]
    print("(b) vocabulary and forbidden keys")
    failures = check_vocabulary(names) + check_forbidden_keys(path)
    print("(c) the clickstream, the comparisons and the incident timeline")
    failures += check_records_grain(tables, ACTION_KIND)
    failures += check_membership_grain(tables, ACTION_KIND, ACTION_BINDINGS)
    failures += check_type2_over(tables, STOREFRONT_KIND, STOREFRONT_TRACKED)
    print("(d) the calendar")
    failures += check_calendar(config, CALENDAR)
    print("(e) the zero-row allowlist")
    failures += check_expected_empty(
        examples / "expected-empty.yaml",
        "dimensional",
        [*names, DATE_DIMENSION_TABLE_NAME],
    )
    return failures


def base_names_by_kind(base: ExportConfig) -> dict[str, str | None]:
    """Each kind base renames, with its table name (None keeps the contract name)."""
    assert base.base is not None
    return {r.table.removeprefix("records__"): r.name for r in base.base.rename or ()}


def source_names_by_kind(source: ExportConfig) -> dict[str, str]:
    """Each kind source ships a state table over, with that table's name."""
    assert source.source is not None
    return {t.kind: t.name for t in source.source.tables if t.kind is not None}


def check_base_names(
    source: ExportConfig, base: ExportConfig, empty: frozenset[str]
) -> list[str]:
    """Base names each source kind with source's word; empty kinds keep theirs."""
    base_names = base_names_by_kind(base)
    failures: list[str] = []
    for kind, name in source_names_by_kind(source).items():
        got = base_names.get(kind)
        print(f"    {kind:18} source {name:20} base {got}")
        if got != name:
            failures.append(f"base names {kind} {got!r}, source {name!r}")
    for kind in sorted(empty):
        got = base_names.get(kind)
        print(f"    {kind:18} empty: base keeps the contract name ({got})")
        if got is not None:
            failures.append(f"base does not keep empty {kind} under its contract name")
    return failures


def check_keys_match(source: ExportConfig, base: ExportConfig) -> list[str]:
    """Base elects the same key surface as source for every kind source keys."""
    source_keys = source.keys or {}
    base_keys = base.keys or {}
    print(f"    source keys {source_keys}")
    return [
        f"base elects {base_keys.get(kind)!r} for {kind}, source {surface!r}"
        for kind, surface in source_keys.items()
        if base_keys.get(kind) != surface
    ]


def check_extract_and_key(examples: Path) -> list[str]:
    """Parts (f) to (i) on source.yaml, base.yaml and expected-empty.yaml."""
    source = load_export_config(examples / "source.yaml")
    base = load_export_config(examples / "base.yaml")
    declared = {
        "source.yaml": source_declared(source),
        "base.yaml": base_declared(base),
    }
    print("(f) the source and base configs")
    for name, tables in declared.items():
        print(f"    {name}: {', '.join(tables)}")
    print("(g) vocabulary and forbidden keys")
    named = [*declared["source.yaml"]]
    named += [t for t in declared["base.yaml"] if t not in BASE_EMPTY_KINDS]
    failures = check_vocabulary(named)
    for name in declared:
        failures += check_forbidden_keys(examples / name)
    print("(h) base's table names and keys")
    failures += check_base_names(source, base, BASE_EMPTY_KINDS)
    failures += check_keys_match(source, base)
    print("(i) the zero-row allowlist")
    allow = examples / "expected-empty.yaml"
    failures += check_expected_empty(allow, "source", declared["source.yaml"])
    return failures + check_expected_keys(allow, "base", BASE_EMPTY_KINDS)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 2)[1])
    parser.add_argument("examples", nargs="?", type=Path, default=RETAIL)
    args = parser.parse_args(argv[1:])
    failures = check_warehouse(args.examples) + check_extract_and_key(args.examples)
    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print(
        "SUCCESS: no retail warehouse table uses kind vocabulary, sub_types or"
        " exclude; the clickstream reads engine__decision, the comparisons its"
        " bindings, dim_storefront is Type 2 over status and error_rate;"
        " dim_date 2022-03-01..2025-01-01; source and base use no kind vocabulary,"
        " base names every kind with source's word (customer_actions included)"
        " and elects source's keys, engine__pairing keeps its contract name; the"
        " allowlists name declared tables and base's is exactly engine__pairing"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
