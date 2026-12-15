#!/usr/bin/env python
"""
Demo: a column keeps the type the producer declared, all the way out.

The typed world (`tag` and `batch` UUID, `big` HUGEINT, beside BIGINT, DOUBLE,
DATE and BOOLEAN columns), as one source state table:

1. A DuckDB export gives each column its declared type, plain or with declared
   keys.
2. Shaped playback's `state` at the slice names exactly the lost types, in the
   `duckdb_type` entry of their Arrow fields. Loaded into DuckDB with each
   entry applied, the table has the export's columns and types.
3. `fabulexa-forge compare` of the export with that table says EQUAL, with the
   CSV export too, and finds one changed UUID.

Exits non-zero on any step that does not hold.

Sprint: declared-types
Phase: 4

Run from the worktree root:
    uv run python docs/sprints/declared-types/demos/phase_4_carriage.py
"""

from __future__ import annotations

import contextlib
import io
import shutil
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import duckdb

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.notices import discard_notice_sink  # noqa: E402
from _support.typed_world import (  # noqa: E402
    TYPED_SLICE_AT,
    typed_uuid,
    write_typed_emit,
)

from fabulexa_forge import cli  # noqa: E402
from fabulexa_forge.anchor import resolve_effective_anchor  # noqa: E402
from fabulexa_forge.config.loader import load_export_config  # noqa: E402
from fabulexa_forge.playback.shaped import open_shaped_playback  # noqa: E402
from fabulexa_forge.reader import open_emit  # noqa: E402
from fabulexa_forge.reader.carriage import DUCKDB_TYPE_KEY  # noqa: E402

if TYPE_CHECKING:
    import pyarrow as pa

CONFIG = """
mode: source
source:
  tables:
    - name: gadgets
      kind: gadget
"""

KEYED_CONFIG = f"{CONFIG}  declare_keys: true\n"

LOST_TYPES = {"tag": "UUID", "big": "HUGEINT", "batch": "UUID"}
"""The table's columns Arrow cannot type."""


def _check(held: bool, label: str) -> bool:
    """Print one step's outcome; return whether it held."""
    print(f"  [{'ok' if held else 'FAIL'}] {label}")
    return held


def _run_cli(*args: str) -> tuple[int, str]:
    """Run one forge command; return its exit code and standard output."""
    stdout = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(io.StringIO()):
        code = cli.main(list(args))
    return code, stdout.getvalue()


def _described(database: Path) -> dict[str, str]:
    """The `gadgets` table's columns and types, as DuckDB describes it."""
    with duckdb.connect(str(database), read_only=True) as conn:
        rows = conn.execute("DESCRIBE gadgets").fetchall()
    return {row[0]: row[1] for row in rows}


def _entries(table: pa.Table) -> dict[str, str]:
    """Each field's `duckdb_type` entry, for the fields that have one."""
    key = DUCKDB_TYPE_KEY.encode()
    return {
        field.name: field.metadata[key].decode()
        for field in table.schema
        if field.metadata is not None and key in field.metadata
    }


def _load(table: pa.Table, database: Path) -> None:
    """Load a seam answer as a consumer does: cast each column naming a type."""
    entries = _entries(table)
    columns = ", ".join(
        f'CAST("{name}" AS {entries[name]}) AS "{name}"'
        if name in entries
        else f'"{name}"'
        for name in table.schema.names
    )
    with duckdb.connect(str(database)) as conn:
        conn.register("answer", table)
        conn.execute(f"CREATE TABLE gadgets AS SELECT {columns} FROM answer")


def export_step(work: Path, emit_dir: Path) -> bool:
    """Step 1: the exports, and what DESCRIBE says of them."""
    print("1. A DuckDB export keeps the declared types")
    (work / "csv").mkdir()
    ok = True
    for name, config, fmt in (
        ("export.duckdb", CONFIG, "duckdb"),
        ("keyed.duckdb", KEYED_CONFIG, "duckdb"),
        ("csv", CONFIG, "csv"),
    ):
        config_path = work / f"{name}.yaml"
        config_path.write_text(config, encoding="utf-8")
        out = work / name
        code, _ = _run_cli(
            "export", str(emit_dir), str(config_path), str(out), "--fmt", fmt
        )
        ok &= _check(code == 0, f"{name} written")
    for name in ("export.duckdb", "keyed.duckdb"):
        types = _described(work / name)
        ok &= _check(
            {column: types[column] for column in LOST_TYPES} == LOST_TYPES, name
        )
    for column, sql_type in _described(work / "export.duckdb").items():
        print(f"       {column:15} {sql_type}")
    return ok


def seam_step(work: Path, emit_dir: Path) -> bool:
    """Step 2: shaped `state`, loaded with each entry applied."""
    print("2. Shaped state names the lost types")
    config = load_export_config(work / "export.duckdb.yaml")
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        head = open_shaped_playback(
            emit, config, anchor, discard_notice_sink, supplements=()
        )
        (answer,) = head.state(TYPED_SLICE_AT)
    entries = _entries(answer.table)
    ok = _check(entries == LOST_TYPES, f"duckdb_type entries: {entries}")
    _load(answer.table, work / "state.duckdb")
    return ok & _check(
        _described(work / "state.duckdb") == _described(work / "export.duckdb"),
        "loaded, it has the export's columns and types",
    )


def compare_step(work: Path) -> bool:
    """Step 3: `compare` of the export with the loaded state, the CSV export
    and a copy with one UUID changed."""
    print("3. fabulexa-forge compare")
    changed = work / "changed.duckdb"
    shutil.copy(work / "export.duckdb", changed)
    with duckdb.connect(str(changed)) as conn:
        conn.execute(f"UPDATE gadgets SET batch = '{typed_uuid(999)}' WHERE id = 'g0'")
    ok = True
    for actual, wanted in (("state.duckdb", 0), ("csv", 0), ("changed.duckdb", 1)):
        code, report = _run_cli(
            "compare", str(work / "export.duckdb"), str(work / actual)
        )
        ok &= _check(code == wanted, f"export.duckdb with {actual}: exit {code}")
        print("       " + report.strip().replace("\n", "\n       "))
    return ok


def main() -> int:
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        emit_dir = work / "emit"
        emit_dir.mkdir()
        write_typed_emit(emit_dir, presentation_id_type=None, history_texts={})
        ok = export_step(work, emit_dir)
        ok &= seam_step(work, emit_dir)
        ok &= compare_step(work)
    if not ok:
        print("FAIL: a step did not hold")
        return 1
    print("SUCCESS: every declared type survives the export, the seam and compare")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
