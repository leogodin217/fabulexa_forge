#!/usr/bin/env python
"""
Demo: closing versions in SCD-2.

Writes the spanning fixture (`slice_at` 100; customer k01's `state__loyalty`
series `member@0, gold@40`) and one corrupt run over it: `mutate_cells` sets
k01's `prop__state__loyalty` records cell to `lost`, so the cell disagrees with
the history's as-of value (`gold`) at the tape's end.

Exports both bundles dimensionally with an SCD-2 customer dimension versioned
by `state__loyalty` and a `history_interval` fact over the same property, and
prints k01's rows of each:

- the dimension: `gold` from 40 closes at 100, and a closing version carries
  the mutated cell `lost` from 100, open-ended;
- the `history_interval` fact: no closing interval (`gold` from 40 stays
  open-ended);
- a drip (`sim_period_ns: 20`) whose last window passes 100 drains to the
  one-shot export;
- the clean fixture carries no closing version: its dimension equals the
  compile without a bound (`build_scd2_sql(..., reconcile_at=None)`).

Sprint: defects-visible-5
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/defects-visible-5/demos/phase_3_closing_versions.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import duckdb
import yaml

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "tests"))

from _support.corrupt_runs import mutate_cell, run_corrupt, spanning_dir  # noqa: E402
from _support.duckdb_introspect import canonical_tables  # noqa: E402
from _support.notices import RecordingNoticeSink, discard_notice_sink  # noqa: E402

from fabulexa_forge.config.models import ExportConfig  # noqa: E402
from fabulexa_forge.derivations import require_single_branch  # noqa: E402
from fabulexa_forge.exporters.dimensional.engine import (  # noqa: E402
    export_dimensional,
)
from fabulexa_forge.exporters.dimensional.scd import build_scd2_sql  # noqa: E402
from fabulexa_forge.incremental.driver import export_incremental_next  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

KIND = "customer"
RECORD_ID = "k01"
COLUMN = "prop__state__loyalty"
MUTATED = "lost"
SLICE_AT = 100
PERIOD_NS = 20
MAX_WINDOWS = 30
SEED = 7

EXPORT_YAML = f"""
mode: dimensional
incremental: {{sim_period_ns: {PERIOD_NS}}}
dimensional:
  tables:
    - name: dim_customer
      role: dim
      scd: type2
      source: {{grain: records, kind: customer}}
      key: [customer_id, valid_from]
      columns:
        - {{name: customer_id, from: record_id}}
        - {{name: loyalty, from: prop__state__loyalty}}
        - {{name: segment, from: prop__segment}}
        - {{name: valid_from, derived: {{scd_window: valid_from}}}}
        - {{name: valid_to, derived: {{scd_window: valid_to}}}}
    - name: fact_loyalty
      role: fact
      source: {{grain: history_interval, kind: customer, property: state__loyalty}}
      key: [customer_id, valid_from]
      columns:
        - {{name: customer_id, from: record_id}}
        - {{name: loyalty, from: value}}
        - {{name: valid_from, from: sim_time}}
        - {{name: valid_to, from: lead_sim_time}}
"""
"""An SCD-2 customer dimension and a `history_interval` fact over its
versioning property."""

CONFIG = ExportConfig.model_validate(yaml.safe_load(EXPORT_YAML))

Row = tuple[object, ...]


def one_shot(bundle: Path, out: Path) -> None:
    """Export CONFIG over `bundle` into the DuckDB file `out`."""
    with open_emit(bundle) as emit:
        export_dimensional(
            emit, CONFIG, out, "duckdb", None, discard_notice_sink, None, ()
        )


def drip(bundle: Path, warehouse: Path) -> int:
    """`--next` over `bundle` into `warehouse` until drained; the window count."""
    windows = 0
    with open_emit(bundle) as emit:
        for _ in range(MAX_WINDOWS):
            outcome = export_incremental_next(
                emit,
                CONFIG,
                warehouse,
                "duckdb",
                None,
                RecordingNoticeSink(),
                None,
                supplements=(),
            )
            if outcome.status == "drained":
                return windows
            windows += 1
    raise RuntimeError(f"the drip did not drain within {MAX_WINDOWS} windows")


def k01_rows(warehouse: Path, table: str) -> list[Row]:
    """k01's (loyalty, valid_from, valid_to) rows of `table`, by valid_from."""
    with duckdb.connect(str(warehouse), read_only=True) as conn:
        return conn.execute(
            f'SELECT loyalty, valid_from, valid_to FROM "{table}"'
            " WHERE customer_id = ? ORDER BY valid_from",
            [RECORD_ID],
        ).fetchall()


def unbounded_dimension(bundle: Path) -> list[Row]:
    """dim_customer compiled without a bound (`reconcile_at=None`), sorted."""
    dimensional = CONFIG.dimensional
    assert dimensional is not None
    decl = next(t for t in dimensional.tables if t.name == "dim_customer")
    with open_emit(bundle) as emit:
        sql = build_scd2_sql(
            decl,
            f"records__{KIND}",
            emit.sidecar,
            None,
            require_single_branch(emit.sidecar),
            reconcile_at=None,
        )
        rows = emit.query(sql, ())
    return sorted(rows, key=repr)


def main() -> int:
    failures: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        clean = spanning_dir(root / "clean")
        mutated = run_corrupt(
            clean,
            (
                mutate_cell(
                    f"records__{KIND}",
                    RECORD_ID,
                    COLUMN,
                    {"kind": "sentinel", "value": MUTATED},
                ),
            ),
            root / "mutated",
            SEED,
        )

        for name, bundle in {"clean": clean, "mutated": mutated}.items():
            shot = root / f"{name}_one_shot.duckdb"
            warehouse = root / f"{name}_drip.duckdb"
            one_shot(bundle, shot)
            windows = drip(bundle, warehouse)
            dim = k01_rows(shot, "dim_customer")
            fact = k01_rows(shot, "fact_loyalty")
            drained = canonical_tables(warehouse) == canonical_tables(shot)

            print(f"== {name}")
            print(f"  dim_customer {RECORD_ID} (loyalty, valid_from, valid_to):")
            for row in dim:
                print(f"    {row}")
            print(f"  fact_loyalty {RECORD_ID} (loyalty, valid_from, valid_to):")
            for row in fact:
                print(f"    {row}")
            print(f"  drip of {windows} windows equals the one-shot: {drained}")

            if not drained:
                failures.append(f"{name}: the drip differs from the one-shot")
            if fact != [("member", 0, 40), ("gold", 40, None)]:
                failures.append(f"{name}: fact_loyalty shows {fact}")
            if name == "clean":
                if dim != [("member", 0, 40), ("gold", 40, None)]:
                    failures.append(f"clean: dim_customer shows {dim}")
                with duckdb.connect(str(shot), read_only=True) as conn:
                    exported = sorted(
                        conn.execute('SELECT * FROM "dim_customer"').fetchall(),
                        key=repr,
                    )
                unchanged = exported == unbounded_dimension(bundle)
                print(f"  dimension equals the unbounded compile: {unchanged}")
                if not unchanged:
                    failures.append("clean: a closing version appeared")
            else:
                expected = [
                    ("member", 0, 40),
                    ("gold", 40, SLICE_AT),
                    (MUTATED, SLICE_AT, None),
                ]
                if dim != expected:
                    failures.append(f"mutated: dim_customer shows {dim}")

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    print(
        "\nSUCCESS: the mutated cell closes k01's gold version at 100 with a"
        " closing version, the history_interval fact shows none, the drip drains"
        " to the one-shot, and the clean fixture carries no closing version"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
