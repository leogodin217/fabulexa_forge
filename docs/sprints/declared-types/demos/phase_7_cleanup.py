#!/usr/bin/env python
"""
Demo: a history grain's `where` compares the typed value, and a `value_map`
output may hold a quote.

The typed world (four gadgets), exported by `fabulexa-forge export`:

1. A `history_point` fact under `where: {value: ...}` selects its row for a
   DATE written 2024-1-5, an upper-case UUID and a BIGINT written 05.
2. A dimension whose `value_map` output is "driver's" exports it as written.

Exits non-zero on any step that does not hold.

Sprint: declared-types
Phase: 7

Run from the worktree root:
    uv run python docs/sprints/declared-types/demos/phase_7_cleanup.py
"""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
from pathlib import Path

import duckdb

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.typed_world import (  # noqa: E402
    TRACKED_PROPERTIES,
    write_typed_emit,
)

from fabulexa_forge import cli  # noqa: E402

FACT_CONFIG = """
mode: dimensional
dimensional:
  tables:
    - name: out
      role: fact
      source:
        grain: history_point
        kind: gadget
        property: {prop}
        where: {{value: "{spelling}"}}
      key: [id, at]
      columns:
        - {{name: id, from: record_id}}
        - {{name: at, from: sim_time}}
        - {{name: value, from: value}}
"""

VALUE_MAP_CONFIG = """
mode: dimensional
dimensional:
  tables:
    - name: out
      role: dim
      scd: type1
      source: {grain: records, kind: gadget}
      key: [id]
      columns:
        - {name: id, from: record_id}
        - name: value
          derived:
            value_map:
              from: prop__made
              map: {"2024-3-1": "driver's"}
"""

TAG = TRACKED_PROPERTIES["tag"].created[1]

SPELLINGS = [
    ("due", "2024-1-5", [("g0", "2024-01-05")]),
    ("tag", TAG.upper(), [("g1", TAG)]),
    ("qty", "05", [("g0", "5")]),
]
"""Each property, the spelling in the config, and the row it must select."""


def exported(bundle: Path, config: str, out: Path) -> list[tuple[str, str]] | None:
    """The (id, value) rows of the exported table `out` with a value; None if
    the export fails."""
    config_path = out.with_suffix(".yaml")
    config_path.write_text(config, encoding="utf-8")
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
        code = cli.main(
            ["export", str(bundle), str(config_path), str(out), "--fmt", "duckdb"]
        )
    if code != 0:
        print(stderr.getvalue())
        return None
    with duckdb.connect(str(out), read_only=True) as conn:
        return conn.execute(
            'SELECT id, value FROM "out" WHERE value IS NOT NULL ORDER BY id'
        ).fetchall()


def check(label: str, rows: object, wanted: object) -> bool:
    """Print one export's rows; whether they are the wanted ones."""
    held = rows == wanted
    print(f"  [{'ok' if held else 'FAIL'}] {label}: {rows}")
    return held


def main() -> int:
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        bundle = work / "bundle"
        bundle.mkdir()
        write_typed_emit(bundle, presentation_id_type=None, history_texts={})

        print("1. A history grain's `where` in another spelling")
        ok = True
        for prop, spelling, wanted in SPELLINGS:
            config = FACT_CONFIG.format(prop=prop, spelling=spelling)
            rows = exported(bundle, config, work / f"{prop}.duckdb")
            ok &= check(f"{prop} = {spelling}", rows, wanted)

        print("2. A value_map output holding a quote")
        rows = exported(bundle, VALUE_MAP_CONFIG, work / "map.duckdb")
        ok &= check("label", rows, [("g2", "driver's")])
    if not ok:
        print("FAIL: an export differs from what its config says")
        return 1
    print("SUCCESS: each spelling selects its row, and the quote survives")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
