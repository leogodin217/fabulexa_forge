#!/usr/bin/env python
"""
Demo: Source row selection and the event log.
Sprint: source-columns-and-selection
Phase: 4

Writes the spanning fixture (tests/_support/spanning.py) and exports one
source config to DuckDB through `export_source`:

- two state tables over `customer`, split by `where: {origin: listed}` (k01)
  and `where: {origin: [arrives:signup]}` (k02) — `where` keys are source
  column names, `origin` included;
- a `versions` log with two disjoint `customer` events sources split the same
  way, an `engine__queue` source (its tracked any-kind `head` audits as the
  pair `head` / `head_kind`) and an `order` source.

Prints both tables, q02's `update` changesets (`head` / `head_kind` as split
ids and kinds, never `<kind>:<id>`), o03's `create` (no `state__fulfilment`
entry: its lifecycle starts later, so the value is NULL and the entry drops)
and the customer events of each split. Then plans `where: {origin:
elsewhere}` and prints the `predicate-value-outside-domain` notice. Exits
non-zero when any of those differs.

Run from the repo root: uv run python
docs/sprints/source-columns-and-selection/demos/phase_4_selection_and_event_log.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "tests"))

import duckdb
import yaml
from _support.spanning import write_spanning

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.notices import Notice
from fabulexa_forge.exporters.source.engine import export_source
from fabulexa_forge.exporters.source.plan import build_source_plan
from fabulexa_forge.reader.emit import open_emit

SAMPLE_CONFIG = """
mode: source
source:
  tables:
    - name: listed_customers
      kind: customer
      where: {origin: listed}
    - name: signup_customers
      kind: customer
      where: {origin: [arrives:signup]}
  events:
    name: versions
    sources:
      - kind: customer
        where: {origin: listed}
      - kind: customer
        where: {origin: [arrives:signup]}
      - kind: engine__queue
      - kind: order
"""

OUTSIDE_DOMAIN_CONFIG = """
mode: source
source:
  tables:
    - name: nowhere_customers
      kind: customer
      where: {origin: elsewhere}
"""


def export(emit_dir: Path, out: Path) -> None:
    """Plan and export `SAMPLE_CONFIG` over one emit to a DuckDB file.

    Args:
        emit_dir: The emit directory.
        out: The .duckdb file to create.
    """
    config = ExportConfig.model_validate(yaml.safe_load(SAMPLE_CONFIG))
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        export_source(emit, config, out, "duckdb", anchor, lambda _notice: None, None)


def outside_domain_notices(emit_dir: Path) -> list[Notice]:
    """Plan `OUTSIDE_DOMAIN_CONFIG` and collect its notices.

    Args:
        emit_dir: The emit directory.

    Returns:
        The plan's `predicate-value-outside-domain` notices.
    """
    config = ExportConfig.model_validate(yaml.safe_load(OUTSIDE_DOMAIN_CONFIG))
    notices: list[Notice] = []
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        election = resolve_election(emit.sidecar, config.keys)
        build_source_plan(emit, config, anchor, election, notices.append)
    return [n for n in notices if n.code == "predicate-value-outside-domain"]


def query(out: Path, sql: str) -> list[tuple[object, ...]]:
    """Run one read-only query against an exported DuckDB file."""
    conn = duckdb.connect(str(out), read_only=True)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        emit_dir = root / "spanning"
        emit_dir.mkdir()
        write_spanning(emit_dir, None)
        out = root / "selection.duckdb"
        export(emit_dir, out)

        listed = query(out, 'SELECT * FROM "listed_customers"')
        signup = query(out, 'SELECT * FROM "signup_customers"')
        q02_updates = [
            json.loads(str(row[0]))
            for row in query(
                out,
                'SELECT "changes" FROM "versions" WHERE "item_type" ='
                " 'engine__queue' AND \"item_id\" = 'q02' AND \"event\" = 'update'"
                ' ORDER BY "id"',
            )
        ]
        o03_create = json.loads(
            str(
                query(
                    out,
                    'SELECT "changes" FROM "versions" WHERE "item_type" = \'order\''
                    " AND \"item_id\" = 'o03' AND \"event\" = 'create'",
                )[0][0]
            )
        )
        customer_events = query(
            out,
            'SELECT "item_id", "event" FROM "versions"'
            ' WHERE "item_type" = \'customer\' ORDER BY "id"',
        )
        notices = outside_domain_notices(emit_dir)

    print("-- listed_customers (where origin: listed)")
    for row in listed:
        print(f"   {row}")
    print("-- signup_customers (where origin: [arrives:signup])")
    for row in signup:
        print(f"   {row}")
    print("-- q02 update changesets")
    for changes in q02_updates:
        print(f"   {changes}")
    print(f"-- o03 create changeset: {o03_create}")
    print(f"-- customer events (item_id, event): {customer_events}")
    print("-- planning where: {origin: elsewhere}")
    for notice in notices:
        print(f"   {notice.code}: {notice.message}")

    head_pairs = [
        (changes["head"], changes["head_kind"])
        for changes in q02_updates
        if "head" in changes
    ]
    checks = [
        ([row[0] for row in listed] == ["k01"], "listed_customers holds k01 alone"),
        ([row[0] for row in signup] == ["k02"], "signup_customers holds k02 alone"),
        (
            head_pairs
            == [
                ([None, "o03"], [None, "order"]),
                (["o03", "k02"], ["order", "customer"]),
            ],
            "q02's head updates carry split ids and kinds",
        ),
        (
            "state__fulfilment" not in o03_create,
            "o03's create carries no state__fulfilment entry",
        ),
        (
            {row[0] for row in customer_events} == {"k01", "k02"},
            "the split customer sources together log both customers",
        ),
        (
            len(notices) == 1 and "renders no rows" in notices[0].message,
            "origin: elsewhere draws one predicate-value-outside-domain notice",
        ),
    ]
    failed = [label for ok, label in checks if not ok]
    for label in failed:
        print(f"FAIL: {label}")
    if failed:
        return 1
    print("SUCCESS: source selects rows on source columns; the log splits pairs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
