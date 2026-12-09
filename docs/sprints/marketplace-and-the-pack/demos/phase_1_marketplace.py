#!/usr/bin/env python
"""
Demo: the marketplace's warehouse, extract, answer key and corrupted extract,
checked against their configs.

  (a) Loads dimensional.yaml, source.yaml and base.yaml with
      `load_export_config` and corrupt.yaml with `load_corrupt_config`, and
      prints each one's tables.
  (b) No table outside base (and no base table bar the empty
      `engine__decision`) is named after the base layer's kind vocabulary or
      starts with `engine__`, and no config carries `exclude` or `sub_types`.
  (c) source.yaml's tables include riders, drivers, zones and matches, each
      declaring its key column (rider_id, driver_id, zone_id, match_id).
  (d) base.yaml names rider, driver, zone_market and engine__pairing riders,
      drivers, zones and matches, and leaves engine__decision under its
      contract name; expected-empty.yaml's `base:` keys are exactly
      engine__decision, and its `dimensional:` and `source:` sections name
      only declared tables.
  (e) `date_dimension` is 2026-01-09..2026-02-08, the emit's span.
  (f) Every corrupt operation names its tables, each one of the 5f64ab82
      marketplace sidecar's table names and none a format-13 kind's table.
  (g) Every table and `table.column` token in README.md is a declared table
      (or dim_date) or a declared column of one, every topic token is a
      declared topic, and every SQL block's FROM and JOIN targets are tables
      of the config the block names.

The vocabulary, forbidden-key, calendar, allowlist, declared-table, base-name
and README checks are the retail-and-ride-sharing demos', imported from them.

Needs no bundle. Exit 0 only when every claim holds.

With `--exports DIR` (DIR holding dimensional.duckdb, source.duckdb and
base.duckdb, the three real exports) it runs part (g) against the exports
instead: every name is looked up in `duckdb_columns()`, and every SQL block
runs on the export of the config it names and prints its result.

Sprint: marketplace-and-the-pack
Phase: 1

Run from the worktree root (an optional argument names another examples
directory, which is how a mutated copy is checked):
    timeout 300 uv run python \
        docs/sprints/marketplace-and-the-pack/demos/phase_1_marketplace.py \
        [EXAMPLES_DIR] [--exports DIR]
"""

from __future__ import annotations

import argparse
import importlib
import sys
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

from fabulexa_forge.config.loader import (
    load_corrupt_config,
    load_export_config,
    load_stream_config,
)
from fabulexa_forge.exporters.streaming.engine import build_topic_set

if TYPE_CHECKING:
    from fabulexa_forge.config.models import CorruptConfig, ExportConfig

#: The earlier sprint's demos, whose checks this demo reuses.
_PRIOR_DEMOS = Path(__file__).resolve().parents[2] / "retail-and-ride-sharing" / "demos"
sys.path.insert(0, str(_PRIOR_DEMOS))
ride = importlib.import_module("phase_1_ride_sharing")
retail = importlib.import_module("phase_2_retail_tables")
feeds = importlib.import_module("phase_3_feeds_presets_corrupt")

MARKETPLACE = ride.REPO / "docs" / "examples" / "ride-sharing-marketplace"

#: The emit's span: runtime.start_datetime to start + slice_at.
CALENDAR = (date(2026, 1, 9), date(2026, 2, 8))

#: Source's tables (the live feed's words) with each one's key column.
SOURCE_KEYS = {
    "riders": "rider_id",
    "drivers": "driver_id",
    "zones": "zone_id",
    "matches": "match_id",
}

#: Base's name for each non-empty kind: source's word for the same rows.
BASE_NAMES = {
    "rider": "riders",
    "driver": "drivers",
    "zone_market": "zones",
    "engine__pairing": "matches",
}

#: The base tables that ship empty under their contract name.
BASE_EMPTY_KINDS = frozenset({"engine__decision"})

#: Every table name of the 5f64ab82 marketplace sidecar (base.json `tables`).
MARKETPLACE_SIDECAR_TABLES = frozenset(
    {
        "history",
        "records__rider",
        "records__driver",
        "records__zone_market",
        "records__engine__decision",
        "records__engine__pairing",
        "membership__rider__roles__bound",
        "membership__rider__roles__output",
        "membership__driver__roles__bound",
        "membership__driver__roles__output",
        "membership__engine__decision__bindings",
    }
)

EXPORT_CONFIGS = ("dimensional.yaml", "source.yaml", "base.yaml")
CORRUPT_CONFIG = "corrupt.yaml"


def check_source_keys(declared: dict[str, set[str]]) -> list[str]:
    """Source ships each of SOURCE_KEYS' tables declaring its key column."""
    failures: list[str] = []
    for table, key in SOURCE_KEYS.items():
        columns = declared.get(table)
        declared_key = columns is not None and key in columns
        print(f"    {table:8} key {key:10} declared: {declared_key}")
        if columns is None:
            failures.append(f"source ships no table {table}")
        elif key not in columns:
            failures.append(f"source table {table} declares no {key} column")
    return failures


def check_base_names(base: ExportConfig) -> list[str]:
    """Base names each kind as BASE_NAMES says; the empty kinds keep theirs."""
    got = retail.base_names_by_kind(base)
    failures: list[str] = []
    for kind, name in BASE_NAMES.items():
        print(f"    {kind:18} base {got.get(kind)}")
        if got.get(kind) != name:
            failures.append(f"base names {kind} {got.get(kind)!r}, not {name!r}")
    for kind in sorted(BASE_EMPTY_KINDS):
        print(f"    {kind:18} empty: renamed to {got.get(kind)}")
        if got.get(kind) is not None:
            failures.append(f"base renames empty {kind}; it keeps its contract name")
    return failures


def check_corrupt_targets(config: CorruptConfig) -> list[str]:
    """Every operation names its tables, each a sidecar table and none format 13."""
    failures: list[str] = []
    for op, (name, tables) in zip(
        config.operations, feeds.operation_tables(config), strict=True
    ):
        print(f"    {name:36} {op.kind:16} {tables} where {op.target.where}")
        if not tables:
            failures.append(f"{name} selects no table by name")
        for table in tables:
            if table not in MARKETPLACE_SIDECAR_TABLES:
                failures.append(f"{name} targets {table}, not a marketplace table")
            old = [k for k in feeds.FORMAT_13_KINDS if k in table.split("__")]
            if old:
                failures.append(f"{name} targets {table}, a format-13 {old[0]} table")
    return failures


def check_marketplace(examples: Path, exports: Path | None) -> list[str]:
    """Parts (a) to (g) on `examples`' configs, allowlist and README."""
    configs = {name: load_export_config(examples / name) for name in EXPORT_CONFIGS}
    corrupt = load_corrupt_config(examples / CORRUPT_CONFIG)
    declared = {
        "dimensional.yaml": ride.dimensional_declared(configs["dimensional.yaml"]),
        "source.yaml": ride.source_declared(configs["source.yaml"]),
        "base.yaml": ride.base_declared(configs["base.yaml"]),
    }
    print("(a) the configs")
    for name, tables in declared.items():
        print(f"    {name}: {', '.join(tables)}")
    targets = sorted({t for _, ts in feeds.operation_tables(corrupt) for t in ts})
    print(f"    {CORRUPT_CONFIG}: {', '.join(targets)}")
    print("(b) vocabulary and forbidden keys")
    named = [*declared["dimensional.yaml"], *declared["source.yaml"]]
    named += [t for t in declared["base.yaml"] if t not in BASE_EMPTY_KINDS]
    failures = ride.check_vocabulary(named)
    for name in (*EXPORT_CONFIGS, CORRUPT_CONFIG):
        failures += ride.check_forbidden_keys(examples / name)
    print("(c) source's tables and keys")
    failures += check_source_keys(declared["source.yaml"])
    print("(d) base's names and the zero-row allowlist")
    failures += check_base_names(configs["base.yaml"])
    allow = examples / "expected-empty.yaml"
    failures += ride.check_expected_keys(allow, "base", BASE_EMPTY_KINDS)
    for mode in ("dimensional", "source"):
        failures += ride.check_expected_empty(allow, mode, declared[f"{mode}.yaml"])
    print("(e) the calendar")
    failures += ride.check_calendar(configs["dimensional.yaml"], CALENDAR)
    print(f"(f) {CORRUPT_CONFIG}: {len(corrupt.operations)} operations")
    failures += check_corrupt_targets(corrupt)
    print("(g) the README")
    topics = set(build_topic_set(load_stream_config(examples / ride.STREAM_CONFIG)))
    return failures + ride.check_readme(
        examples / "README.md", declared, topics, exports
    )


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 2)[1])
    parser.add_argument("examples", nargs="?", type=Path, default=MARKETPLACE)
    parser.add_argument("--exports", type=Path, default=None)
    args = parser.parse_args(argv[1:])
    failures = check_marketplace(args.examples, args.exports)
    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print(
        "SUCCESS: no marketplace table uses kind vocabulary, sub_types or exclude"
        " (base's empty engine__decision aside); source ships riders, drivers,"
        " zones and matches keyed rider_id, driver_id, zone_id and match_id;"
        " base names them alike and keeps engine__decision, the one base"
        " allowlist entry; dim_date 2026-01-09..2026-02-08; every corrupt target"
        " is a marketplace sidecar table, none format 13; every README name and"
        " SQL target is declared"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
