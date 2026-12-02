#!/usr/bin/env python
"""
Demo: `init` proposes a dimensional config from the registries, over the
spanning fixture. Prints the proposal, loads it unedited with
`load_export_config`, exports it to DuckDB and to CSV, and prints each
table's row count and the `slice-only-column-omitted` notices. Succeeds when
no active table name contains `__` and both journey facts
(`fact_customer_loyalty`, `fact_order_fulfilment`) are present with rows.
Sprint: dimensional-init-and-gates
Phase: 1

Run from the worktree root with `uv run python <this file>`.
"""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import duckdb

_TESTS = Path(__file__).resolve().parents[4] / "tests"
sys.path.insert(0, str(_TESTS))

from exporters.dimensional._spanning import write_dimensional_spanning  # noqa: E402
from fabulexa_forge.cli import cmd_export  # noqa: E402
from fabulexa_forge.config.loader import load_export_config  # noqa: E402
from fabulexa_forge.exporters.dimensional.init import (  # noqa: E402
    generate_init_config,
)
from fabulexa_forge.reader import open_emit  # noqa: E402

if TYPE_CHECKING:
    from fabulexa_forge.exporters.notices import Notice

JOURNEY_FACTS = ("fact_customer_loyalty", "fact_order_fulfilment")


def main() -> int:
    """Propose, load and export; report row counts and notices."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        emit_dir = root / "emit"
        emit_dir.mkdir()
        write_dimensional_spanning(emit_dir, None)

        notices: list[Notice] = []
        with open_emit(emit_dir) as emit:
            proposal = generate_init_config(emit, notices.append)
        print(proposal)

        config_path = root / "dimensional.yaml"
        config_path.write_text(proposal, encoding="utf-8")
        config = load_export_config(config_path)
        assert config.dimensional is not None
        names = [table.name for table in config.dimensional.tables]
        print(f"active tables: {names}")
        if any("__" in name for name in names):
            print("FAIL: an active table name contains '__'")
            return 1

        db_path = root / "out.duckdb"
        csv_dir = root / "csv"
        csv_dir.mkdir()
        for out, fmt in ((db_path, "duckdb"), (csv_dir, "csv")):
            captured = io.StringIO()
            with contextlib.redirect_stdout(captured):
                code = cmd_export(emit_dir, config_path, out, fmt)
            if code != 0:
                print(f"FAIL: {fmt} export exited {code}")
                return 1
            print(f"{fmt} export: exit 0")

        with duckdb.connect(str(db_path), read_only=True) as con:
            counts = {
                name: con.execute(f'SELECT count(*) FROM "{name}"').fetchone()
                for name in names
            }
        for name, row in counts.items():
            print(f"  {name}: {row[0] if row else 0} rows")
        missing = [name for name in JOURNEY_FACTS if not (counts.get(name) or (0,))[0]]
        if missing:
            print(f"FAIL: journey facts absent or empty: {missing}")
            return 1
        if sorted(p.stem for p in csv_dir.glob("*.csv")) != sorted(names):
            print("FAIL: the CSV export's tables differ from the active tables")
            return 1

        print("slice-only-column-omitted notices:")
        for notice in notices:
            print(f"  [{notice.code}] {notice.message}")

    print("SUCCESS: init's unedited proposal exports to DuckDB and CSV")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
