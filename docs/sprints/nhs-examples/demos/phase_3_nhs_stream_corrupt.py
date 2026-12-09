#!/usr/bin/env python
"""
Demo: the nhs live feed, its mixer preset and the corrupted extract.

  (a) Loads docs/examples/nhs/stream.yaml with `load_stream_config` and prints
      `build_topic_set`. No topic is named after the base layer's kind
      vocabulary or an engine kind (phase 1's check), the config declares no
      `sub_types` (phase 2's check), and the stream over kind consultant
      ignores `capacity__queue`.
  (b) Every demo.yaml join's fact and dim is in that topic set, and the join
      list equals the pinned one.
  (c) Loads docs/examples/nhs/corrupt.yaml with `load_corrupt_config` and
      prints its operations. Every target table is one of the 5f64ab82 nhs
      sidecar's 28 table names (listed below, so the demo runs without the
      emit) and none is a format-13 name; a `where: {kind: ...}` on a history
      target names a format-15 kind.

Needs no bundle. Exit 0 only when every claim holds.

Sprint: nhs-examples
Phase: 3

Run from the worktree root, under `timeout 300`:
    uv run python docs/sprints/nhs-examples/demos/phase_3_nhs_stream_corrupt.py
"""

from __future__ import annotations

import fnmatch
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

from phase_1_nhs_warehouse import NHS, check_vocabulary  # noqa: E402
from phase_2_nhs_source_base import check_no_sub_types  # noqa: E402

from fabulexa_forge.config.loader import (  # noqa: E402
    load_corrupt_config,
    load_stream_config,
)
from fabulexa_forge.config.models import KindStream  # noqa: E402
from fabulexa_forge.errors import ConfigError  # noqa: E402
from fabulexa_forge.exporters.streaming.engine import build_topic_set  # noqa: E402

if TYPE_CHECKING:
    from fabulexa_forge.config.models import StreamConfig, Target

#: The joins demo.yaml must declare: each fact topic naming a patient -> nhs.patient.
PINNED_JOINS = [
    {"fact": "nhs.appointment", "dim": "nhs.patient"},
    {"fact": "nhs.clinical_event", "dim": "nhs.patient"},
]

#: The 5f64ab82 nhs sidecar's table names (base.json `tables[].name`).
SIDECAR_TABLES = frozenset(
    {
        "history",
        "membership__cancer_clinic__booking__free_list",
        "membership__cancer_clinic__booking__supply_modulations",
        "membership__consultant__capacity__holders",
        "membership__engine__decision__bindings",
        "membership__engine__queue__waiters",
        "membership__engine__waiter__priority_map",
        "membership__operating_list__booking__free_list",
        "membership__operating_list__booking__supply_modulations",
        "membership__outpatient_clinic__booking__free_list",
        "membership__outpatient_clinic__booking__supply_modulations",
        "membership__patient__roles__bound",
        "membership__patient__roles__output",
        "records__cancer_clinic",
        "records__consultant",
        "records__diagnostic",
        "records__engine__booking",
        "records__engine__decision",
        "records__engine__pairing",
        "records__engine__queue",
        "records__engine__waiter",
        "records__medication",
        "records__operating_list",
        "records__outpatient_clinic",
        "records__patient",
        "records__procedure",
        "records__theatre",
        "records__ward",
    }
)

#: The kinds the format-13 nhs configs read (git 87a6f59's source.yaml).
FORMAT_13_KINDS = (
    "actor",
    "booking",
    "diary",
    "entity",
    "journey_instance",
    "resource",
    "tick_decision",
)
FORMAT_13_TABLES = frozenset(f"records__{kind}" for kind in FORMAT_13_KINDS)

#: The format-15 kinds: every records table's kind.
SIDECAR_KINDS = frozenset(
    name.removeprefix("records__")
    for name in SIDECAR_TABLES
    if name.startswith("records__")
)


def check_stream(path: Path) -> tuple[tuple[str, ...], list[str]]:
    """Part (a): the topic set, its names, and the consultant stream's ignore."""
    config: StreamConfig = load_stream_config(path)
    topics = build_topic_set(config)
    print(f"(a) build_topic_set({path.name}): {list(topics)}")
    failures = check_no_sub_types(path)
    failures += check_vocabulary({topic: [] for topic in topics})
    consultant = [
        s
        for s in config.streams
        if isinstance(s, KindStream) and s.kind == "consultant"
    ]
    for stream in consultant:
        ignored = stream.ignore or []
        print(f"    {stream.name} (consultant) ignores {ignored}")
        if "capacity__queue" not in ignored:
            failures.append(f"{stream.name} does not ignore capacity__queue")
    if not consultant:
        failures.append("no stream over kind consultant")
    return topics, failures


def check_joins(path: Path, topics: tuple[str, ...]) -> list[str]:
    """Part (b): every join resolves against the topic set and matches the pin."""
    joins = yaml.safe_load(path.read_text(encoding="utf-8")).get("joins") or []
    print(f"(b) {path.name} joins: {joins}")
    failures = [
        f"join {side} {entry[side]!r} is not a topic"
        for entry in joins
        for side in ("fact", "dim")
        if entry[side] not in topics
    ]
    if joins != PINNED_JOINS:
        failures.append(f"joins {joins} are not the pinned {PINNED_JOINS}")
    return failures


def target_tables(target: Target) -> list[str]:
    """The table names a target addresses: named, globbed, or by record kind."""
    names = [target.table] if target.table else list(target.tables or [])
    if target.glob:
        names += sorted(fnmatch.filter(SIDECAR_TABLES, target.glob)) or [target.glob]
    if target.record_kind:
        names.append(f"records__{target.record_kind}")
    return names


def check_target(target: Target) -> list[str]:
    """One target's tables, and a history target's `where: {kind}`, are format 15."""
    failures: list[str] = []
    for name in target_tables(target):
        if name in FORMAT_13_TABLES:
            failures.append(f"target {name} is a format-13 table")
        elif name not in SIDECAR_TABLES:
            failures.append(f"target {name} is not a 5f64ab82 sidecar table")
    where_kind = (target.where or {}).get("kind")
    if where_kind is not None and where_kind not in SIDECAR_KINDS:
        failures.append(f"where kind {where_kind!r} is not a format-15 kind")
    return failures


def check_corrupt(path: Path) -> list[str]:
    """Part (c): the operations load, and every target is a format-15 table."""
    try:
        config = load_corrupt_config(path)
    except ConfigError as exc:
        print(f"(c) {path.name} does not load: {str(exc).splitlines()[0]}")
        return [f"{path.name} does not load"]
    print(f"(c) {path.name}: seed {config.seed}, {len(config.operations)} operations")
    failures: list[str] = []
    for op in config.operations:
        print(f"    {op.kind} {op.name}: {op.target.model_dump(exclude_none=True)}")
        failures += check_target(op.target)
    return failures


def main() -> int:
    topics, failures = check_stream(NHS / "stream.yaml")
    failures += check_joins(NHS / "demo.yaml", topics)
    failures += check_corrupt(NHS / "corrupt.yaml")
    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print(
        "SUCCESS: the feed's topics are domain-named with the consultant queue"
        " ignored; demo.yaml's joins resolve and match the pin; every corrupt"
        " target is a 5f64ab82 table, none format 13"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
