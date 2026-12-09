#!/usr/bin/env python
"""
Demo: retail's live feed, mixer preset, corrupted extract and README, and the
marketplace's live feed and mixer preset, checked.

  (a) Loads retail's stream.yaml with `load_stream_config` and prints
      `build_topic_set`.
  (b) No topic is named after the base layer's kind vocabulary or starts with
      `engine__`; stream.yaml, demo.yaml and corrupt.yaml carry no
      `sub_types` or `exclude` key.
  (c) The customer strip leaves the shopping session's state and run out of
      its change scope, so the feed is the clickstream, not the engine's
      state machine.
  (d) Every demo.yaml join resolves against `build_topic_set`, and the joins
      equal the pinned list (the clickstream onto the customer strip).
  (e) Loads corrupt.yaml with `load_corrupt_config` and prints its
      operations; every operation names its tables, each one of the 5f64ab82
      retail sidecar's table names and none a format-13 kind's table; every
      `drop_events` outage lands on a kind a Type-2 warehouse dim reads, so
      the outage shows in the warehouse.
  (f) Every table and `table.column` token in README.md is a declared table
      (or dim_date) or a declared column of one in the three export configs,
      every topic token is a declared topic, and every SQL block's FROM and
      JOIN targets are tables of the config the block names.
  (g) Loads the marketplace's stream.yaml and prints `build_topic_set`; no
      topic is named after kind vocabulary or starts with `engine__`; neither
      stream.yaml nor demo.yaml carries `sub_types` or `exclude`; the rider
      and driver strips leave their journey's state and run out of their
      change scope; every demo.yaml join resolves, and the joins equal the
      pinned four (rider and driver onto zone, match onto rider and driver).

The vocabulary, forbidden-key, join, declared-table and README checks are the
phase 1 demo's, imported from it.

Needs no bundle. Exit 0 only when every claim holds.

With `--exports DIR` (DIR holding dimensional.duckdb, source.duckdb and
base.duckdb, the three real exports) it runs part (f) against the exports
instead: every name is looked up in `duckdb_columns()`, and every SQL block
runs on the export of the config it names and prints its result.

Sprint: retail-and-ride-sharing
Phase: 3

Run from the worktree root (an optional argument names another retail
examples directory, and `--marketplace` another marketplace one, which is how
a mutated copy is checked):
    timeout 300 uv run python \
        docs/sprints/retail-and-ride-sharing/demos/phase_3_feeds_presets_corrupt.py \
        [EXAMPLES_DIR] [--marketplace DIR] [--exports DIR]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from phase_1_ride_sharing import (
    PRESET,
    REPO,
    STREAM_CONFIG,
    base_declared,
    check_forbidden_keys,
    check_joins,
    check_readme,
    check_vocabulary,
    dimensional_declared,
    dimensional_tables,
    source_declared,
)
from phase_2_retail_tables import RETAIL

from fabulexa_forge.config.loader import (
    load_corrupt_config,
    load_export_config,
    load_stream_config,
)
from fabulexa_forge.config.models import KindStream
from fabulexa_forge.exporters.streaming.engine import build_topic_set

if TYPE_CHECKING:
    from fabulexa_forge.config.models import (
        CorruptConfig,
        ExportConfig,
        StreamConfig,
    )

CORRUPT_CONFIG = "corrupt.yaml"

#: The pinned mixer join: the clickstream enriched with the customer who acted.
PINNED_JOINS = [{"fact": "retail.customer_action", "dim": "retail.customer"}]

#: The marketplace's preset directory.
MARKETPLACE = REPO / "docs" / "examples" / "ride-sharing-marketplace"

#: The marketplace's pinned mixer joins: each account onto its zone, each
#: match onto both sides of the market.
MARKETPLACE_PINNED_JOINS = [
    {"fact": "marketplace.rider", "dim": "marketplace.zone"},
    {"fact": "marketplace.driver", "dim": "marketplace.zone"},
    {"fact": "marketplace.match", "dim": "marketplace.rider"},
    {"fact": "marketplace.match", "dim": "marketplace.driver"},
]

#: Each marketplace account kind, and the journey series its strip leaves out.
MARKETPLACE_JOURNEYS = {
    "rider": frozenset({"state__rider_journey", "run__rider_journey"}),
    "driver": frozenset({"state__driver_journey", "run__driver_journey"}),
}

#: The customer strip, and the session series its change scope leaves out.
CUSTOMER_KIND = "customer"
SESSION_SERIES = frozenset({"state__shopping_session", "run__shopping_session"})

#: Every table name of the 5f64ab82 retail sidecar (base.json `tables`).
RETAIL_SIDECAR_TABLES = frozenset(
    {
        "history",
        "records__customer",
        "records__product",
        "records__infrastructure",
        "records__engine__decision",
        "records__engine__pairing",
        "membership__customer__roles__bound",
        "membership__customer__roles__output",
        "membership__engine__decision__bindings",
        "membership__infrastructure__roles__bound",
        "membership__infrastructure__roles__output",
    }
)

#: The format-13 kinds no format-15 table is named after.
FORMAT_13_KINDS = ("actor", "entity", "resource", "journey_instance", "tick_decision")


def check_change_scope(
    stream: StreamConfig, kind: str, left_out: frozenset[str]
) -> list[str]:
    """Every stream of `kind` keeps the `left_out` series out of its change scope."""
    failures: list[str] = []
    for s in stream.streams:
        if not isinstance(s, KindStream) or s.kind != kind:
            continue
        print(f"    {s.name}: only {s.only}, ignore {s.ignore}")
        if s.only is not None:
            kept = left_out & set(s.only)
        else:
            kept = left_out - set(s.ignore or ())
        failures += [f"{s.name} keeps {name} in its change scope" for name in kept]
    return failures


def operation_tables(config: CorruptConfig) -> list[tuple[str, list[str]]]:
    """Each operation's name with the table names its target selects by name.

    A target that selects by glob, category or record kind names no table:
    its list is empty.
    """
    named: list[tuple[str, list[str]]] = []
    for i, op in enumerate(config.operations):
        target = op.target
        tables = [target.table] if target.table is not None else target.tables or []
        named.append((op.name or f"{op.kind}#{i}", tables))
    return named


def _format_13_kind(table: str) -> str | None:
    """The format-13 kind a table is named after, if any."""
    parts = table.split("__")
    return next((k for k in FORMAT_13_KINDS if k in parts), None)


def check_corrupt_targets(config: CorruptConfig, allowed: frozenset[str]) -> list[str]:
    """Every operation names its tables, each in `allowed` and none format 13."""
    failures: list[str] = []
    for op, (name, tables) in zip(config.operations, operation_tables(config)):
        print(f"    {name:36} {op.kind:16} {tables} where {op.target.where}")
        if not tables:
            failures.append(f"{name} selects no table by name")
        for table in tables:
            if table not in allowed:
                failures.append(f"{name} targets {table}, not a retail sidecar table")
            old = _format_13_kind(table)
            if old is not None:
                failures.append(f"{name} targets {table}, a format-13 {old} table")
    return failures


def check_outage_visible(config: CorruptConfig, warehouse: ExportConfig) -> list[str]:
    """Every `drop_events` names a kind a Type-2 warehouse dim reads."""
    read = {t.source.kind for t in dimensional_tables(warehouse) if t.scd == "type2"}
    print(f"    kinds the Type-2 dims read: {sorted(read)}")
    failures: list[str] = []
    for op in config.operations:
        if op.kind != "drop_events":
            continue
        kind = (op.target.where or {}).get("kind")
        print(f"    {op.name}: drops history of kind {kind}")
        if kind not in read:
            failures.append(f"{op.name} drops history of {kind}, read by no Type-2 dim")
    return failures


def check_retail(examples: Path, exports: Path | None) -> list[str]:
    """Parts (a) to (f) on `examples`' stream, preset, corrupt config and README."""
    stream = load_stream_config(examples / STREAM_CONFIG)
    topics = set(build_topic_set(stream))
    print(f"(a) {STREAM_CONFIG}: {', '.join(sorted(topics))}")
    print("(b) vocabulary and forbidden keys")
    failures = check_vocabulary(topics)
    for name in (STREAM_CONFIG, PRESET, CORRUPT_CONFIG):
        failures += check_forbidden_keys(examples / name)
    print("(c) the customer strip's change scope")
    failures += check_change_scope(stream, CUSTOMER_KIND, SESSION_SERIES)
    print("(d) the mixer preset")
    failures += check_joins(examples / PRESET, topics, PINNED_JOINS)
    dimensional = load_export_config(examples / "dimensional.yaml")
    corrupt = load_corrupt_config(examples / CORRUPT_CONFIG)
    print(f"(e) {CORRUPT_CONFIG}: {len(corrupt.operations)} operations")
    failures += check_corrupt_targets(corrupt, RETAIL_SIDECAR_TABLES)
    failures += check_outage_visible(corrupt, dimensional)
    print("(f) the README")
    declared = {
        "dimensional.yaml": dimensional_declared(dimensional),
        "source.yaml": source_declared(load_export_config(examples / "source.yaml")),
        "base.yaml": base_declared(load_export_config(examples / "base.yaml")),
    }
    return failures + check_readme(examples / "README.md", declared, topics, exports)


def check_marketplace(examples: Path) -> list[str]:
    """Part (g) on `examples`' marketplace stream and preset."""
    stream = load_stream_config(examples / STREAM_CONFIG)
    topics = set(build_topic_set(stream))
    print(f"(g) marketplace {STREAM_CONFIG}: {', '.join(sorted(topics))}")
    failures = check_vocabulary(topics)
    for name in (STREAM_CONFIG, PRESET):
        failures += check_forbidden_keys(examples / name)
    for kind, left_out in MARKETPLACE_JOURNEYS.items():
        failures += check_change_scope(stream, kind, left_out)
    return failures + check_joins(examples / PRESET, topics, MARKETPLACE_PINNED_JOINS)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 2)[1])
    parser.add_argument("examples", nargs="?", type=Path, default=RETAIL)
    parser.add_argument("--marketplace", type=Path, default=MARKETPLACE)
    parser.add_argument("--exports", type=Path, default=None)
    args = parser.parse_args(argv[1:])
    failures = check_retail(args.examples, args.exports)
    failures += check_marketplace(args.marketplace)
    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print(
        "SUCCESS: retail's topics use no kind vocabulary, sub_types or exclude;"
        " the customer strip leaves the session state and run out of scope; the"
        " preset's one join resolves and matches the pin; every corrupt"
        " operation names retail sidecar tables, none format 13, and the outage"
        " lands on a kind a Type-2 dim reads; every README name and SQL target"
        " is declared; the marketplace's topics use no kind vocabulary, its"
        " rider and driver strips leave their journey out of scope, and its"
        " four joins resolve and match the pin"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
