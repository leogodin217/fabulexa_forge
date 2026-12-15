#!/usr/bin/env python
"""
Demo: the `history-value-uncastable` notice counts the NULLs a reader finds.

The typed world with four unreadable texts written at day 10 (`qty` of g0 and
g1, `price` of g1, `due` of g2), each record's cell keeping its value:

1. Base below `slice_at`, a source state table and a type-1 table in a drip's
   second window, a type-2 table and an `elapsed` over a history grain's
   `value` each draw one notice per affected column, in column order, its
   count the NULLs a query over the written table finds. A `decimal` and a
   `value_map` over a property are columns of their own.
2. The clean world draws none, in any of those exports.
3. A table whose `where` leaves the affected records out draws none; one that
   keeps one of two counts one.
4. At the tape's end base, a source state table and a type-1 table read the
   records cells and draw none.

Exits non-zero on any step that does not hold.

Sprint: declared-types
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/declared-types/demos/phase_3_notice.py
"""

from __future__ import annotations

import contextlib
import io
import re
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

HISTORY_TEXTS = {
    ("g0", "qty", CHANGED_AT): "twelve",
    ("g1", "qty", CHANGED_AT): "lots",
    ("g1", "price", CHANGED_AT): "n/a",
    ("g2", "due", CHANGED_AT): "2024-13-45",
}
"""(gadget, property, instant) -> the text written over its `history` value."""

BASE_AT_END = """
mode: base
base:
  render:
    - table: records__gadget
      render:
        prop__price: {decimal: [10, 2]}
"""

BASE = f"""{BASE_AT_END}
  slice_at: {12 * DAY_NS}
"""

SOURCE = """
mode: source
source:
  tables:
    - name: gadgets
      kind: gadget
      render:
        prop__price: {decimal: [10, 2]}
"""

GADGET_COLUMNS = """
        - {name: gadget_id, from: record_id}
        - {name: qty, from: prop__qty}
        - {name: price, from: prop__price}
        - {name: price_2dp, derived: {decimal: {from: prop__price, as: [10, 2]}}}
        - {name: due, from: prop__due}
        - name: size
          derived:
            value_map:
              from: prop__qty
              map: {"5": low, "6": low, "7": low, "8": low, "17": high, "18": high}
"""

TYPE1 = f"""
mode: dimensional
dimensional:
  tables:
    - name: dim_gadget
      role: dim
      scd: type1
      source: {{grain: records, kind: gadget}}
      key: [gadget_id]
      columns:{GADGET_COLUMNS}"""


def type2_config(where: str) -> str:
    """The type-2 table, its source narrowed by `where` (a YAML mapping)."""
    return f"""
mode: dimensional
dimensional:
  tables:
    - name: dim_gadget
      role: dim
      scd: type2
      source: {{grain: records, kind: gadget, where: {where}}}
      key: [gadget_id, valid_from]
      columns:{GADGET_COLUMNS}
        - {{name: valid_from, derived: {{scd_window: valid_from}}}}
"""


TYPE2 = type2_config("{record_id: [g0, g1, g2, g3]}")

ELAPSED = "\n".join(
    [
        """
mode: dimensional
dimensional:
  tables:""",
        *(
            f"""
    - name: fact_{grain}
      role: fact
      source: {{grain: {grain}, kind: gadget, property: qty}}
      key: [gadget_id, at_ns]
      columns:
        - {{name: gadget_id, from: record_id}}
        - {{name: at_ns, from: sim_time}}
        - {{name: value, from: value}}
        - name: since
          derived:
            elapsed:
              correlate_on: record_id
              other_where: {{property: qty}}
              start_source: sim_time
              end_source: value
              unit: seconds
"""
            for grain in ("history_point", "history_interval")
        ),
    ]
)

DRIP = "\nincremental: {period: week}\n"

EXPORTS = {
    "base": (
        BASE,
        1,
        {
            ("gadget", c): n
            for c, n in (("prop__qty", 2), ("prop__price", 1), ("prop__due", 1))
        },
    ),
    "source_drip": (
        SOURCE + DRIP,
        2,
        {("gadgets", c): n for c, n in (("qty", 2), ("price", 1), ("due", 1))},
    ),
    "type1_drip": (
        TYPE1 + DRIP,
        2,
        {
            ("dim_gadget", c): n
            for c, n in (
                ("qty", 2),
                ("price", 1),
                ("price_2dp", 1),
                ("due", 1),
                ("size", 2),
            )
        },
    ),
    "type2": (
        TYPE2,
        1,
        {
            ("dim_gadget", c): n
            for c, n in (
                ("qty", 2),
                ("price", 1),
                ("price_2dp", 1),
                ("due", 1),
                ("size", 2),
            )
        },
    ),
    "elapsed": (
        ELAPSED,
        1,
        {("fact_history_point", "since"): 2, ("fact_history_interval", "since"): 2},
    ),
}
"""Export -> (config, runs, (table, column) -> the last run's count)."""

_NOTICE = re.compile(
    r"^notice: table '(\w+)' column '(\w+)': (\d+) reconstructed value\(s\) of"
    r" gadget\.\w+ are not a \w+, so they render NULL\. The event log, a stream and"
    r" a history-grain fact carry the text$"
)


def _check(held: bool, label: str) -> bool:
    """Print one step's outcome; return whether it held."""
    print(f"  [{'ok' if held else 'FAIL'}] {label}")
    return held


def _export(
    bundle: Path, config: str, out: Path, runs: int
) -> list[tuple[tuple[str, str], int]] | None:
    """Export a config (each run a `--next` under a drip); the last run's
    notices as ((table, column), count), or None when a run fails."""
    config_path = out.with_suffix(".yaml")
    config_path.write_text(config, encoding="utf-8")
    flags = ["--next"] if "incremental:" in config else []
    args = ["export", str(bundle), str(config_path), str(out), "--fmt", "duckdb"]
    stderr = io.StringIO()
    for _ in range(runs):
        stderr = io.StringIO()
        with (
            contextlib.redirect_stderr(stderr),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            if cli.main([*args, *flags]) != 0:
                print(stderr.getvalue())
                return None
    matches = map(_NOTICE.match, stderr.getvalue().splitlines())
    return [((m[1], m[2]), int(m[3])) for m in matches if m is not None]


def _nulls(database: Path, table: str, column: str) -> int:
    """The NULLs of one column of a written export."""
    with duckdb.connect(str(database), read_only=True) as conn:
        row = conn.execute(
            f'SELECT count(*) FROM "{table}" WHERE "{column}" IS NULL'
        ).fetchone()
    assert row is not None
    return int(row[0])


def counted_step(work: Path, bundle: Path) -> bool:
    """Step 1: one notice per affected column, its count the NULLs found."""
    print("1. One notice per affected column")
    ok = True
    for name, (config, runs, wanted) in EXPORTS.items():
        out = work / f"{name}.duckdb"
        notices = _export(bundle, config, out, runs)
        ok &= _check(notices == list(wanted.items()), f"{name}: {notices}")
        # 15 and 16 have no `size`, so the closing versions are NULL there too.
        found = {
            (table, column): _nulls(out, table, column)
            for table, column in wanted
            if column != "size"
        }
        ok &= _check(
            all(wanted[site] == count for site, count in found.items()),
            f"{name}: NULLs in the table {list(found.values())}",
        )
    return ok


def clean_step(work: Path, clean: Path) -> bool:
    """Step 2: no notice on a conformant emit."""
    print("2. The clean world draws none")
    ok = True
    for name, (config, runs, _) in EXPORTS.items():
        notices = _export(clean, config, work / f"clean_{name}.duckdb", runs)
        ok &= _check(notices == [], f"{name}: {notices}")
    return ok


def selection_step(work: Path, bundle: Path) -> bool:
    """Step 3: the count is of the rows the table's selection keeps."""
    print("3. The table's own selection")
    left_out = _export(
        bundle, type2_config("{record_id: g3}"), work / "left_out.duckdb", 1
    )
    ok = _check(left_out == [], f"every affected record left out: {left_out}")
    kept = _export(bundle, type2_config("{record_id: g0}"), work / "kept.duckdb", 1)
    wanted = [(("dim_gadget", "qty"), 1), (("dim_gadget", "size"), 1)]
    return ok & _check(kept == wanted, f"one of two kept: {kept}")


def tape_end_step(work: Path, bundle: Path) -> bool:
    """Step 4: the places that read the records cells draw none."""
    print("4. At the tape's end the cells are read")
    ok = True
    for name, config in (
        ("base", BASE_AT_END),
        ("source", SOURCE),
        ("type1", TYPE1),
    ):
        notices = _export(bundle, config, work / f"end_{name}.duckdb", 1)
        ok &= _check(notices == [], f"{name}: {notices}")
    return ok


def main() -> int:
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        bundle, clean = work / "bundle", work / "clean"
        for dest, texts in ((bundle, HISTORY_TEXTS), (clean, {})):
            dest.mkdir()
            write_typed_emit(dest, presentation_id_type=None, history_texts=texts)
        ok = counted_step(work, bundle)
        ok &= clean_step(work, clean)
        ok &= selection_step(work, bundle)
        ok &= tape_end_step(work, bundle)
    if not ok:
        print("FAIL: a step did not hold")
        return 1
    print("SUCCESS: each notice counts the NULLs its table shows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
