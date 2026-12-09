#!/usr/bin/env python
"""
Demo: the nhs operational extract and answer key for base format 15.

Loads docs/examples/nhs/source.yaml and base.yaml with `load_export_config`
and prints their tables. It asserts:

  (a) source.yaml carries no `sub_types` key anywhere;
  (b) the source table over kind consultant ignores `prop__capacity__queue`
      and the consultant `versions` source ignores `capacity__queue`
      (decision 5), and no source table or events source reads
      `engine__queue`;
  (c) base.yaml loads and declares no `exclude`;
  (d) no source table is named after the base layer's kind vocabulary or
      starts with `engine__` (phase 1's check, reused);
  (e) expected-empty.yaml's `base:` keys are exactly engine__pairing and
      engine__waiter, each reason naming the 0-row census.

Needs no bundle. Exit 0 only when every claim holds.

Sprint: nhs-examples
Phase: 2

Run from the worktree root:
    timeout 300 uv run python docs/sprints/nhs-examples/demos/phase_2_nhs_source_base.py
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

from phase_1_nhs_warehouse import NHS, check_vocabulary  # noqa: E402

from fabulexa_forge.config.loader import load_export_config  # noqa: E402
from fabulexa_forge.errors import ConfigError  # noqa: E402

if TYPE_CHECKING:
    from fabulexa_forge.config.models import (
        SourceConfig,
        SourceEventSourceDecl,
        SourceTableDecl,
    )

#: The engine kind decision 5 keeps out of the extract.
QUEUE_KIND = "engine__queue"

#: The kinds base ships empty (decision 11), and the census words each reason names.
EMPTY_BASE_KINDS = {"engine__pairing", "engine__waiter"}
CENSUS_WORDS = "0 rows"


def yaml_keys(node: object) -> set[str]:
    """Every mapping key anywhere in a parsed YAML document."""
    if isinstance(node, dict):
        keys = {str(k) for k in node}
        for value in node.values():
            keys |= yaml_keys(value)
        return keys
    if isinstance(node, list):
        return set().union(*(yaml_keys(item) for item in node))
    return set()


def check_no_sub_types(path: Path) -> list[str]:
    """Part (a): the raw config carries no `sub_types` key."""
    found = "sub_types" in yaml_keys(yaml.safe_load(path.read_text(encoding="utf-8")))
    print(f"(a) sub_types in {path.name}: {'yes' if found else 'no'}")
    return [f"{path.name} declares sub_types"] if found else []


def check_queue_posture(source: SourceConfig) -> list[str]:
    """Part (b): decision 5's two `ignore:` entries, and no reader of the queue."""
    failures: list[str] = []
    consultant_tables = [t for t in source.tables if t.kind == "consultant"]
    for table in consultant_tables:
        ignored = table.ignore or ()
        print(f"(b) table {table.name} (consultant) ignores {list(ignored)}")
        if "prop__capacity__queue" not in ignored:
            failures.append(f"{table.name} does not ignore prop__capacity__queue")
    if not consultant_tables:
        failures.append("no source table reads kind consultant")
    assert source.events is not None
    consultant_sources = [s for s in source.events.sources if s.kind == "consultant"]
    for event_source in consultant_sources:
        ignored = event_source.ignore or ()
        print(f"    {source.events.name} source consultant ignores {list(ignored)}")
        if "capacity__queue" not in ignored:
            failures.append("the consultant versions source keeps capacity__queue")
    if not consultant_sources:
        failures.append("the versions log audits no consultant")
    readers = [t.name for t in source.tables if QUEUE_KIND in _kinds_read(t)]
    readers += [
        f"{source.events.name} source"
        for s in source.events.sources
        if QUEUE_KIND in _kinds_read(s)
    ]
    print(f"    readers of {QUEUE_KIND}: {readers or 'none'}")
    return failures + [f"{r} reads {QUEUE_KIND}" for r in readers]


def _kinds_read(decl: SourceTableDecl | SourceEventSourceDecl) -> set[str | None]:
    """The kind a table or events source reads, directly or as a membership owner."""
    return {decl.kind, decl.membership.kind if decl.membership else None}


def check_base(path: Path) -> list[str]:
    """Part (c): base.yaml loads and declares no `exclude`."""
    try:
        config = load_export_config(path)
    except ConfigError as exc:
        print(f"(c) {path.name} does not load: {str(exc).splitlines()[0]}")
        return [f"{path.name} does not load as a format-15 base config"]
    base = config.base
    renames = [(r.table, r.name) for r in (base.rename or [])] if base else []
    print(f"(c) base: every kind ships; table renames {renames or 'none'}")
    if base is not None and base.exclude is not None:
        return [f"{path.name} excludes {base.exclude}"]
    return []


def check_expected_empty(path: Path) -> list[str]:
    """Part (e): the `base:` allowlist is the two empty kinds, census named."""
    allowlist = yaml.safe_load(path.read_text(encoding="utf-8"))
    base = allowlist.get("base") or {}
    print(f"(e) expected-empty base: {sorted(base)}")
    failures: list[str] = []
    if set(base) != EMPTY_BASE_KINDS:
        failures.append(f"base keys {sorted(base)} are not {sorted(EMPTY_BASE_KINDS)}")
    failures += [
        f"base reason for {k} does not name the census ({CENSUS_WORDS!r})"
        for k, reason in base.items()
        if CENSUS_WORDS not in reason
    ]
    return failures


def main() -> int:
    source_path = NHS / "source.yaml"
    source = load_export_config(source_path).source
    assert source is not None
    names: dict[str, list[str]] = {t.name: [] for t in source.tables}
    if source.events is not None:
        names[source.events.name] = []
    print(f"source tables ({len(names)}): {', '.join(names)}")
    failures = (
        check_no_sub_types(source_path)
        + check_queue_posture(source)
        + check_base(NHS / "base.yaml")
        + check_vocabulary(names)
        + check_expected_empty(NHS / "expected-empty.yaml")
    )
    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print(
        "SUCCESS: source declares no sub_types and no kind-vocabulary table,"
        " keeps decision 5's ignores and reads no engine__queue; base excludes"
        " nothing; the base allowlist is the two 0-row kinds"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
