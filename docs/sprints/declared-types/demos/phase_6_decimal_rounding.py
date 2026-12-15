#!/usr/bin/env python
"""
Demo: an elected `decimal` over one DOUBLE is one number in every mode.

The typed world with one clean `price` of 32.535, in `history` from day 10 and
in the records cell, under `decimal: [10, 2]`. The DOUBLE rounds to 32.53; its
text would round to 32.54.

1. At a horizon: base, a source window, and a type-2 version show 32.53.
2. At the tape's end: base, source, a type-1 dimension and a stream's last
   after-image show 32.53.
3. Casting base's unrounded DOUBLE column to DECIMAL(10,2) gives 32.53.

Exits non-zero on any step that does not hold.

Sprint: declared-types
Phase: 6

Run from the worktree root:
    uv run python docs/sprints/declared-types/demos/phase_6_decimal_rounding.py
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path

import duckdb

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.typed_world import (  # noqa: E402
    CHANGED_AT,
    DAY_NS,
    write_typed_emit,
)

from fabulexa_forge import cli  # noqa: E402

GADGET = "g3"
PRICE = "32.535"
WANTED = "32.53"

BASE_HORIZON_CONFIG = f"""
mode: base
base:
  slice_at: {12 * DAY_NS}
  render:
    - table: records__gadget
      render:
        prop__price: {{decimal: [10, 2]}}
"""

BASE_END_CONFIG = """
mode: base
base:
  render:
    - table: records__gadget
      render:
        prop__price: {decimal: [10, 2]}
"""

BASE_UNROUNDED_CONFIG = """
mode: base
"""

SOURCE_CONFIG = """
mode: source
incremental: {period: week}
source:
  tables:
    - name: gadget
      kind: gadget
      render:
        prop__price: {decimal: [10, 2]}
"""

TYPE2_CONFIG = """
mode: dimensional
dimensional:
  tables:
    - name: gadget
      role: dim
      scd: type2
      source: {grain: records, kind: gadget}
      key: [id, valid_from]
      columns:
        - {name: id, from: record_id}
        - {name: valid_from, derived: {scd_window: valid_from}}
        - {name: price, derived: {decimal: {from: prop__price, as: [10, 2]}}}
"""

TYPE1_CONFIG = """
mode: dimensional
dimensional:
  tables:
    - name: gadget
      role: dim
      scd: type1
      source: {grain: records, kind: gadget}
      key: [id]
      columns:
        - {name: id, from: record_id}
        - {name: price, derived: {decimal: {from: prop__price, as: [10, 2]}}}
"""

STREAM_CONFIG = """
content: state-changes
streams:
  - name: gadgets
    kind: gadget
    properties: [price]
    render:
      price: {decimal: [10, 2]}
"""

WEEK_TWO = ("--from", "2024-01-08", "--to", "2024-01-15")
"""The window the change falls in, ending before the tape does."""


def write_bundle(work: Path) -> Path:
    """The typed world with `GADGET`'s price 32.535 from day 10 on."""
    bundle = work / "bundle"
    bundle.mkdir()
    texts = {(GADGET, "price", CHANGED_AT): PRICE}
    write_typed_emit(bundle, presentation_id_type=None, history_texts=texts)
    with duckdb.connect(str(bundle / "run.duckdb")) as conn:
        conn.execute(
            'UPDATE "records__gadget" SET "prop__price" = CAST(? AS DOUBLE)'
            ' WHERE "record_id" = ?',
            [PRICE, GADGET],
        )
    return bundle


def run_cli(args: list[str]) -> bool:
    """Run the CLI in process; whether it exits 0, its stderr printed if not."""
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
        code = cli.main(args)
    if code != 0:
        print(stderr.getvalue())
    return code == 0


def exported(
    bundle: Path, config: str, out: Path, price_sql: str, *flags: str
) -> str | None:
    """`GADGET`'s last price in an export of a config text (row order), as text; None if
    the export fails."""
    config_path = out.with_suffix(".yaml")
    config_path.write_text(config, encoding="utf-8")
    args = ["export", str(bundle), str(config_path), str(out), "--fmt", "duckdb"]
    if not run_cli([*args, *flags]):
        return None
    with duckdb.connect(str(out), read_only=True) as conn:
        rows = conn.execute(
            f"SELECT CAST({price_sql} AS VARCHAR) FROM gadget"
            " WHERE id = ? ORDER BY rowid",
            [GADGET],
        ).fetchall()
    return str(rows[-1][0])


def streamed(bundle: Path, out: Path) -> str | None:
    """`GADGET`'s price in the stream's last after-image; None if it fails."""
    out.mkdir()
    config_path = out.with_suffix(".yaml")
    config_path.write_text(STREAM_CONFIG, encoding="utf-8")
    sink = ["--fmt", "jsonl", "--sink", "file", "--out", str(out), "--fast"]
    if not run_cli(["stream", str(bundle), str(config_path), *sink]):
        return None
    (path,) = out.rglob("*.jsonl")
    events = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
    prices = [e["after"]["price"] for e in events if e["key"]["record_id"] == GADGET]
    return str(prices[-1])


def check(label: str, number: str | None) -> bool:
    """Print one place's number; whether it is the wanted one."""
    held = number == WANTED
    print(f"  [{'ok' if held else 'FAIL'}] {label}: {number}")
    return held


def main() -> int:
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        bundle = write_bundle(work)

        print(f"1. {PRICE} at a horizon")
        base = exported(
            bundle, BASE_HORIZON_CONFIG, work / "base.duckdb", "prop__price"
        )
        ok = check("base", base)
        source = exported(
            bundle, SOURCE_CONFIG, work / "source.duckdb", "price", *WEEK_TWO
        )
        ok &= check("source window", source)
        type2 = exported(bundle, TYPE2_CONFIG, work / "type2.duckdb", "price")
        ok &= check("type-2 version", type2)

        print(f"2. {PRICE} at the tape's end")
        base = exported(
            bundle, BASE_END_CONFIG, work / "base_end.duckdb", "prop__price"
        )
        ok &= check("base", base)
        source = exported(bundle, SOURCE_CONFIG, work / "source_end.duckdb", "price")
        ok &= check("source", source)
        type1 = exported(bundle, TYPE1_CONFIG, work / "type1.duckdb", "price")
        ok &= check("type-1 dimension", type1)
        ok &= check("stream", streamed(bundle, work / "stream"))

        print("3. The unrounded column cast in SQL")
        cast = exported(
            bundle,
            BASE_UNROUNDED_CONFIG,
            work / "unrounded.duckdb",
            "CAST(prop__price AS DECIMAL(10, 2))",
        )
        ok &= check("CAST(prop__price AS DECIMAL(10,2))", cast)
    if not ok:
        print("FAIL: a place shows another number")
        return 1
    print(f"SUCCESS: {PRICE} under decimal: [10, 2] is {WANTED} everywhere")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
