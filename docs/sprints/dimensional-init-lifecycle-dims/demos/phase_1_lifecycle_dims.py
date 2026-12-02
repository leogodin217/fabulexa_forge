#!/usr/bin/env python
"""
Demo: `init`'s dimension stubs propose no lifecycle column and are type-2 only
over a tracked column they propose. Over the spanning fixture, checks that no
`dim_` stub reads a column the sidecar marks `engine_written`
`lifecycle_state` / `lifecycle_run` / `lifecycle_entered`, that both journey
facts are active, then exports the proposal unedited to DuckDB and prints each
dim's scd, rows, records and versions per record. Succeeds when they match the
spec's "after" column: `dim_customer` type-1 at 2 / 2, `dim_courier` type-2 at
4 / 2, `dim_depot` type-2 at 2 / 1.
Sprint: dimensional-init-lifecycle-dims
Phase: 1

Run from the worktree root with `uv run python <this file>`.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import duckdb
import yaml

_TESTS = Path(__file__).resolve().parents[4] / "tests"
sys.path.insert(0, str(_TESTS))

from exporters.dimensional._spanning import write_dimensional_spanning  # noqa: E402
from fabulexa_forge.config.loader import load_export_config  # noqa: E402
from fabulexa_forge.exporters.dimensional.engine import (  # noqa: E402
    export_dimensional,
)
from fabulexa_forge.exporters.dimensional.init import (  # noqa: E402
    generate_init_config,
)
from fabulexa_forge.reader import open_emit  # noqa: E402

LIFECYCLE_ENGINE_WRITTEN = {"lifecycle_state", "lifecycle_run", "lifecycle_entered"}
JOURNEY_FACTS = ("fact_customer_loyalty", "fact_order_fulfilment")

#: name -> (scd, rows, records): the spec's "after" column.
EXPECTED = {
    "dim_courier": ("type2", 4, 2),
    "dim_customer": ("type1", 2, 2),
    "dim_depot": ("type2", 2, 1),
}


def main() -> int:
    """Propose, check the dim stubs, export, and report versions per record."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        emit_dir = root / "emit"
        emit_dir.mkdir()
        write_dimensional_spanning(emit_dir, None)

        with open_emit(emit_dir) as emit:
            proposal = generate_init_config(emit, lambda _notice: None)
            sidecar = emit.sidecar
            tables = yaml.safe_load(proposal)["dimensional"]["tables"]
            dims = [t for t in tables if t["role"] == "dim"]
            lifecycle_reads = [
                (t["name"], c["from"])
                for t in dims
                for c in t["columns"]
                if str(c.get("from", "")).startswith("prop__")
                and sidecar.column(
                    f"records__{t['source']['kind']}", c["from"]
                ).engine_written
                in LIFECYCLE_ENGINE_WRITTEN
            ]
        print(f"dim stubs: {[t['name'] for t in dims]}")
        print(f"lifecycle columns read by a dim stub: {lifecycle_reads}")
        if lifecycle_reads:
            print("FAIL: a dim stub reads a lifecycle column")
            return 1
        names = [t["name"] for t in tables]
        missing = [name for name in JOURNEY_FACTS if name not in names]
        if missing:
            print(f"FAIL: journey facts not active: {missing}")
            return 1
        print(f"journey facts active: {list(JOURNEY_FACTS)}")

        config_path = root / "dimensional.yaml"
        config_path.write_text(proposal, encoding="utf-8")
        db_path = root / "out.duckdb"
        with open_emit(emit_dir) as emit:
            export_dimensional(
                emit,
                load_export_config(config_path),
                db_path,
                "duckdb",
                None,
                lambda _notice: None,
                None,
                supplements=(),
            )

        measured: dict[str, tuple[str, int, int]] = {}
        with duckdb.connect(str(db_path), read_only=True) as con:
            for table in dims:
                name = table["name"]
                row = con.execute(
                    f'SELECT count(*), count(DISTINCT id) FROM "{name}"'
                ).fetchone()
                assert row is not None
                rows, records = row
                measured[name] = (table["scd"], rows, records)
                print(
                    f"{name}: scd {table['scd']}, {rows} rows / {records} records"
                    f" = {rows / records:.2f} versions per record"
                )
    if measured != EXPECTED:
        print(f"FAIL: expected {EXPECTED}, measured {measured}")
        return 1
    print("SUCCESS: dim stubs omit lifecycle columns; type-2 only over a tracked")
    print("proposed column; the unedited proposal exports the expected versions.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
