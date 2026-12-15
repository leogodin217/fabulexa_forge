#!/usr/bin/env python
"""
Demo: a `history` text its property's type cannot hold fails no export.

The typed world with one unreadable text per type (BIGINT, DOUBLE, DATE, UUID,
BOOLEAN, HUGEINT), each written at day 10 while the records cell keeps its
value, and one unreadable lifecycle run:

1. The typed places show NULL: base below `slice_at`, and a type-2 version,
   followed by the closing version that restores the cell's value.
2. The text places show the text: the event log, a stream, a history-grain
   fact.
3. Elections: in the log and in a stream `decimal` and `instant` show the text;
   in base at a horizon they show NULL, and a readable 32.535 still rounds to
   32.53 there.
4. The interval whose run cannot be read is no journey row; the record's other
   interval is. An `elapsed` over an unreadable history value is NULL.
5. Source, base and dimensional drips drain to their one-shot exports.

Exits non-zero on any step that does not hold.

Sprint: declared-types
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/declared-types/demos/phase_2_unreadable_values.py
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

import duckdb

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.typed_world import (  # noqa: E402
    CHANGED_AT,
    DAY_NS,
    GADGET_IDS,
    TRACKED_PROPERTIES,
    write_typed_emit,
)

from fabulexa_forge import cli  # noqa: E402

UNREADABLE = {
    ("g0", "qty"): "twelve",
    ("g1", "price"): "n/a",
    ("g2", "due"): "2024-13-45",
    ("g3", "tag"): "not-a-uuid",
    ("g0", "ok"): "maybe",
    ("g1", "big"): "lots",
}
"""(gadget, property) -> the text written over its day-10 `history` value."""

HISTORY_TEXTS = {
    **{(gadget, prop, CHANGED_AT): text for (gadget, prop), text in UNREADABLE.items()},
    ("g3", "price", CHANGED_AT): "32.535",
    ("g0", "run__sale", CHANGED_AT): "one",
}

BASE_CONFIG = f"""
mode: base
base:
  slice_at: {12 * DAY_NS}
"""

BASE_ELECTED_CONFIG = f"""
mode: base
base:
  slice_at: {12 * DAY_NS}
  render:
    - table: records__gadget
      render:
        prop__price: {{decimal: [10, 2]}}
        prop__qty: {{instant: timestamp}}
"""

TYPE2_TABLE = """
    - name: dim_gadget
      role: dim
      scd: type2
      source: {grain: records, kind: gadget}
      key: [gadget_id, valid_from]
      columns:
        - {name: gadget_id, from: record_id}
        - {name: qty, from: prop__qty}
        - {name: price, from: prop__price}
        - {name: due, from: prop__due}
        - {name: tag, from: prop__tag}
        - {name: ok, from: prop__ok}
        - {name: big, from: prop__big}
        - {name: valid_from, derived: {scd_window: valid_from}}
"""

TYPE2_CONFIG = f"""
mode: dimensional
dimensional:
  tables:{TYPE2_TABLE}"""

FACT_CONFIG = """
mode: dimensional
dimensional:
  tables:
""" + "".join(
    f"""
    - name: fact_{prop}
      role: fact
      source: {{grain: {grain}, kind: gadget, property: {prop}}}
      key: [gadget_id, at_ns]
      columns:
        - {{name: gadget_id, from: record_id}}
        - {{name: at_ns, from: sim_time}}
        - {{name: value, from: value}}
"""
    for prop, grain in zip(
        TRACKED_PROPERTIES, ("history_point", "history_interval") * 3, strict=True
    )
)

JOURNEY_CONFIG = """
mode: dimensional
dimensional:
  tables:
    - name: fact_sale
      role: fact
      source: {grain: journey, kind: gadget, lifecycles: [sale]}
      key: [gadget_id, at_ns]
      columns:
        - {name: gadget_id, from: record_id}
        - {name: run, from: run}
        - {name: state, from: state}
        - {name: at_ns, from: sim_time}
    - name: fact_elapsed
      role: fact
      source: {grain: history_point, kind: gadget, property: qty}
      key: [gadget_id, at_ns]
      columns:
        - {name: gadget_id, from: record_id}
        - {name: at_ns, from: sim_time}
        - name: since_creation
          derived:
            elapsed:
              correlate_on: record_id
              other_where: {property: qty}
              start_source: sim_time
              end_source: value
              as: interval
"""

LOG_CONFIG = """
mode: source
source:
  events:
    name: versions
    sources:
      - {kind: gadget}
"""

LOG_ELECTED_CONFIG = """
mode: source
source:
  tables:
    - name: gadgets
      kind: gadget
      render:
        prop__price: {decimal: [10, 2]}
        prop__qty: {instant: timestamp}
  events:
    name: versions
    sources:
      - {kind: gadget}
"""

STREAM_CONFIG = """
content: state-changes
streams:
  - {name: gadgets, kind: gadget, properties: [qty, price, due, tag, ok, big]}
"""

STREAM_ELECTED_CONFIG = """
content: state-changes
streams:
  - name: gadgets
    kind: gadget
    properties: [qty, price]
    render:
      price: {decimal: [10, 2]}
      qty: {instant: timestamp}
"""

DRIP_CONFIGS = {
    "source": """
mode: source
source:
  tables:
    - {name: gadgets, kind: gadget}
  events:
    name: versions
    sources:
      - {kind: gadget}
""",
    "base": """
mode: base
base:
  exclude: [owner]
""",
    "dimensional": TYPE2_CONFIG,
}
"""One config per export mode; a drip adds `incremental`."""


def _check(held: bool, label: str) -> bool:
    """Print one step's outcome; return whether it held."""
    print(f"  [{'ok' if held else 'FAIL'}] {label}")
    return held


def _cli(args: list[str]) -> tuple[int, str]:
    """Run the CLI in process; return (exit code, stderr)."""
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
        code = cli.main(args)
    return code, stderr.getvalue()


def _export(bundle: Path, config: str, out: Path, *flags: str) -> bool:
    """`fabulexa-forge export --fmt duckdb` of a config text; whether it exits 0."""
    config_path = out.with_suffix(".yaml")
    config_path.write_text(config, encoding="utf-8")
    code, stderr = _cli(
        ["export", str(bundle), str(config_path), str(out), "--fmt", "duckdb", *flags]
    )
    label = " ".join((out.stem, *flags))
    return _check(code == 0, f"{label} exits 0{'' if code == 0 else ' ' + stderr}")


def _stream(bundle: Path, config: str, out: Path) -> list[dict[str, Any]]:
    """Every event of `fabulexa-forge stream` of a config text; empty if it fails."""
    out.mkdir()
    config_path = out.with_suffix(".yaml")
    config_path.write_text(config, encoding="utf-8")
    args = ["--fmt", "jsonl", "--sink", "file", "--out", str(out), "--fast"]
    code, stderr = _cli(["stream", str(bundle), str(config_path), *args])
    _check(code == 0, f"{out.name} exits 0{'' if code == 0 else ' ' + stderr}")
    return [
        json.loads(line)
        for path in sorted(out.rglob("*.jsonl"))
        for line in path.read_text(encoding="utf-8").splitlines()
    ]


def _rows(database: Path, sql: str) -> list[tuple[Any, ...]]:
    """A query's rows over a written DuckDB export; empty if none was written."""
    if not database.exists():
        return []
    with duckdb.connect(str(database), read_only=True) as conn:
        return conn.execute(sql).fetchall()


def _cell(prop: str, gadget: str) -> str:
    """The text of a gadget's records cell."""
    return TRACKED_PROPERTIES[prop].changed[GADGET_IDS.index(gadget)]


def _created(prop: str, gadget: str) -> str:
    """The text of a gadget's value from creation."""
    return TRACKED_PROPERTIES[prop].created[GADGET_IDS.index(gadget)]


def typed_step(work: Path, bundle: Path) -> bool:
    """Step 1: base at a horizon and a type-2 version show NULL."""
    print("1. Typed places show NULL")
    ok = _export(bundle, BASE_CONFIG, work / "base.duckdb")
    for gadget, prop in UNREADABLE:
        rows = _rows(
            work / "base.duckdb",
            f"SELECT id, prop__{prop}::VARCHAR FROM gadget ORDER BY id",
        )
        others = [row for row in rows if row[0] != gadget and row[1] is None]
        ok &= _check((gadget, None) in rows and not others, f"base {prop}: {rows}")

    ok &= _export(bundle, TYPE2_CONFIG, work / "type2.duckdb")
    for gadget, prop in UNREADABLE:
        versions = _rows(
            work / "type2.duckdb",
            f"SELECT {prop}::VARCHAR FROM dim_gadget"
            f" WHERE gadget_id = '{gadget}' ORDER BY valid_from",
        )
        wanted = [(_created(prop, gadget),), (None,), (_cell(prop, gadget),)]
        ok &= _check(versions == wanted, f"type-2 {prop}: {versions}")
    return ok


def _logged(database: Path, gadget: str, prop: str) -> list[object]:
    """Every value the log's `changes` gives a gadget's property, log order."""
    changes = _rows(
        database, f"SELECT changes FROM versions WHERE item_id = '{gadget}' ORDER BY id"
    )
    documents = [json.loads(row[0]) for row in changes]
    return [document[prop][1] for document in documents if prop in document]


def _streamed(events: list[dict[str, Any]], gadget: str, prop: str) -> list[object]:
    """Every value a stream's after-images give a gadget's property."""
    return [e["after"][prop] for e in events if e["key"]["record_id"] == gadget]


def text_step(work: Path, bundle: Path) -> bool:
    """Step 2: the log, a stream and a history-grain fact show the text."""
    print("2. Text places show the text")
    ok = _export(bundle, LOG_CONFIG, work / "log.duckdb")
    events = _stream(bundle, STREAM_CONFIG, work / "stream")
    ok &= _export(bundle, FACT_CONFIG, work / "facts.duckdb")
    for (gadget, prop), text in UNREADABLE.items():
        logged = _logged(work / "log.duckdb", gadget, prop)
        ok &= _check(text in logged, f"log {prop}: {logged}")
        streamed = _streamed(events, gadget, prop)
        ok &= _check(text in streamed, f"stream {prop}: {streamed}")
        fact = _rows(
            work / "facts.duckdb",
            f"SELECT value FROM fact_{prop} WHERE gadget_id = '{gadget}'"
            " ORDER BY at_ns",
        )
        ok &= _check((text,) in fact, f"fact {prop}: {fact}")
    return ok


def election_step(work: Path, bundle: Path) -> bool:
    """Step 3: `decimal` and `instant` over an unreadable text."""
    print("3. Elections")
    ok = _export(bundle, LOG_ELECTED_CONFIG, work / "log_elected.duckdb")
    events = _stream(bundle, STREAM_ELECTED_CONFIG, work / "stream_elected")
    for gadget, prop in (("g0", "qty"), ("g1", "price")):
        text = UNREADABLE[gadget, prop]
        logged = _logged(work / "log_elected.duckdb", gadget, prop)
        ok &= _check(text in logged, f"log {prop}: {logged}")
        streamed = _streamed(events, gadget, prop)
        ok &= _check(text in streamed, f"stream {prop}: {streamed}")

    ok &= _export(bundle, BASE_ELECTED_CONFIG, work / "base_elected.duckdb")
    rows = _rows(
        work / "base_elected.duckdb",
        "SELECT id, prop__price::VARCHAR, prop__qty IS NULL FROM gadget ORDER BY id",
    )
    wanted = [
        ("g0", "1.75", True),
        ("g1", None, False),
        ("g2", "3.75", False),
        ("g3", "32.53", False),
    ]
    return ok & _check(rows == wanted, f"base at a horizon: {rows}")


def history_read_step(work: Path, bundle: Path) -> bool:
    """Step 4: an unreadable run is no journey row; an elapsed over it is NULL."""
    print("4. The journey run and an elapsed over a history value")
    ok = _export(bundle, JOURNEY_CONFIG, work / "journey.duckdb")
    rows = _rows(
        work / "journey.duckdb",
        "SELECT gadget_id, run, state, at_ns FROM fact_sale ORDER BY gadget_id, at_ns",
    )
    wanted = [
        ("g0", 1, "listed", 0),
        ("g1", 1, "listed", 0),
        ("g1", 1, "sold", CHANGED_AT),
        ("g2", 1, "listed", 0),
        ("g3", 1, "listed", 0),
    ]
    ok &= _check(rows == wanted, f"journey: {rows}")
    missing = _rows(
        work / "journey.duckdb",
        "SELECT gadget_id, at_ns FROM fact_elapsed WHERE since_creation IS NULL",
    )
    return ok & _check(missing == [("g0", CHANGED_AT)], f"elapsed NULL: {missing}")


def _tables(database: Path) -> dict[str, list[str]]:
    """Every table of a written export and its rows as sorted text."""
    names = _rows(database, "SELECT table_name FROM duckdb_tables() ORDER BY ALL")
    return {
        name: sorted(map(repr, _rows(database, f'SELECT * FROM "{name}"')))
        for (name,) in names
    }


def drip_step(work: Path, bundle: Path) -> bool:
    """Step 5: each mode's drip drains to its one-shot export."""
    print("5. Drips drain to the one-shot export")
    ok = True
    for mode, config in DRIP_CONFIGS.items():
        one_shot = work / f"{mode}_one_shot.duckdb"
        drip = work / f"{mode}_drip.duckdb"
        ok &= _export(bundle, config, one_shot)
        for _ in range(3):
            ok &= _export(
                bundle, f"{config}\nincremental: {{period: week}}\n", drip, "--next"
            )
        wanted, drained = _tables(one_shot), _tables(drip)
        held = bool(wanted) and all(
            drained.get(name) == rows for name, rows in wanted.items()
        )
        ok &= _check(held, f"{mode}: {sorted(wanted)} equal the one-shot's")
    return ok


def main() -> int:
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        bundle = work / "bundle"
        bundle.mkdir()
        write_typed_emit(bundle, presentation_id_type=None, history_texts=HISTORY_TEXTS)
        ok = typed_step(work, bundle)
        ok &= text_step(work, bundle)
        ok &= election_step(work, bundle)
        ok &= history_read_step(work, bundle)
        ok &= drip_step(work, bundle)
    if not ok:
        print("FAIL: a step did not hold")
        return 1
    print("SUCCESS: an unreadable history value is NULL when typed, itself in text")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
