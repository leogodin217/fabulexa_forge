#!/usr/bin/env python
"""
Demo: `state` on the dimensional records grain.

On the two-lifecycle spanning fixture (`order` runs `fulfilment`: o01 placed 5
/ dispatched 30 / delivered 60, o02 placed 25 / dispatched 30, o03 created 20
with no state until placed at 50; parcels p01 and p03 ship o01, p02 ships o02):

1. A type-1 dim `dim_open_order` (`state: {fulfilment: {not_in: [delivered]}}`)
   holds o02 and o03 at the tape's end; `fact_parcel`'s FK into it is NULL
   for p01 and p03 (their order o01 is delivered) and set for p02.
2. The windowing reading classifies the dim `snapshot`; the same config under
   the incremental driver at the cutoffs 41 and 61: o01 is in the dim at 41
   (dispatched) and has moved out at 61 (delivered at 60), and p01's FK
   follows it from set to NULL.
3. `where: {prop__state__fulfilment: …}` is refused, naming the `state` form.

Exits non-zero on any step that does not hold.

Sprint: lifecycle-selection
Phase: 2

Run from the worktree root:
    uv run python \
        docs/sprints/lifecycle-selection/demos/phase_2_dimensional_records_state.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import duckdb
import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.notices import discard_notice_sink  # noqa: E402
from _support.spanning import write_spanning  # noqa: E402

from fabulexa_forge.config.models import ExportConfig  # noqa: E402
from fabulexa_forge.errors import StateColumnAsWhereKey  # noqa: E402
from fabulexa_forge.exporters.dimensional.engine import (  # noqa: E402
    export_dimensional,
)
from fabulexa_forge.exporters.dimensional.windowing import (  # noqa: E402
    window_delivery_class,
)
from fabulexa_forge.incremental.driver import export_window  # noqa: E402
from fabulexa_forge.incremental.windows import Window  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

OPEN_ORDER_CONFIG = """
mode: dimensional
dimensional:
  tables:
    - name: dim_open_order
      role: dim
      scd: type1
      source:
        grain: records
        kind: order
        state: {fulfilment: {not_in: [delivered]}}
      key: [order_id]
      columns:
        - {name: order_id, from: record_id}
    - name: fact_parcel
      role: fact
      source: {grain: records, kind: parcel}
      key: [parcel_id]
      columns:
        - {name: parcel_id, from: record_id}
        - name: open_order_id
          fk: {to: dim_open_order, via: reference, path: [prop__shipment]}
"""

WHERE_CONFIG = """
mode: dimensional
dimensional:
  tables:
    - name: dim_open_order
      role: dim
      scd: type1
      source:
        grain: records
        kind: order
        where: {prop__state__fulfilment: {not_in: [delivered]}}
      key: [order_id]
      columns:
        - {name: order_id, from: record_id}
"""

_Tables = dict[str, dict[str, str | None]]
"""Exported tables by name: the first column's value -> the second's (None
when the table has one column)."""


def _config(text: str) -> ExportConfig:
    """An embedded YAML config, validated."""
    return ExportConfig.model_validate(yaml.safe_load(text))


def _read(path: Path) -> _Tables:
    """Each table of the written DuckDB file, keyed by its first column."""
    with duckdb.connect(str(path), read_only=True) as conn:
        dim = conn.execute('SELECT * FROM "dim_open_order"').fetchall()
        fact = conn.execute('SELECT * FROM "fact_parcel"').fetchall()
    return {
        "dim_open_order": {str(row[0]): None for row in dim},
        "fact_parcel": {str(row[0]): row[1] for row in fact},
    }


def _export(emit_dir: Path, out: Path) -> _Tables:
    """The one-shot export at the tape's end."""
    with open_emit(emit_dir) as emit:
        export_dimensional(
            emit,
            _config(OPEN_ORDER_CONFIG),
            out,
            "duckdb",
            None,
            discard_notice_sink,
            None,
            supplements=(),
        )
    return _read(out)


def _window(emit_dir: Path, out: Path, start: int, end: int) -> _Tables:
    """The incremental driver's explicit range window [start, end)."""
    with open_emit(emit_dir) as emit:
        export_window(
            emit,
            _config(OPEN_ORDER_CONFIG),
            out,
            "duckdb",
            None,
            Window(index=None, start_ns=start, end_ns=end, label=""),
            None,
            discard_notice_sink,
            None,
            (),
        )
    return _read(out)


def _show(label: str, tables: _Tables) -> None:
    """Print one export's dim members and fact FKs."""
    print(f"{label}: dim_open_order={sorted(tables['dim_open_order'])}")
    print(f"{label}: fact_parcel.open_order_id={tables['fact_parcel']}")


def main() -> int:
    """Run the three steps; 0 when every one holds."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        emit_dir = root / "emit"
        emit_dir.mkdir()
        write_spanning(emit_dir, None)

        print("== 1. tape's end ==")
        end = _export(emit_dir, root / "end.duckdb")
        _show("tape's end", end)
        ok = sorted(end["dim_open_order"]) == ["o02", "o03"]
        ok &= end["fact_parcel"] == {"p01": None, "p02": "o02", "p03": None}

        print("== 2. the incremental driver at two cutoffs ==")
        config = _config(OPEN_ORDER_CONFIG)
        assert config.dimensional is not None
        with open_emit(emit_dir) as emit:
            delivery = window_delivery_class(
                config.dimensional.tables[0], config.dimensional, emit.sidecar
            )
        print(f"dim_open_order delivery class: {delivery}")
        ok &= delivery == "snapshot"
        at_41 = _window(emit_dir, root / "w41.duckdb", 0, 41)
        at_61 = _window(emit_dir, root / "w61.duckdb", 41, 61)
        _show("window [0, 41)", at_41)
        _show("window [41, 61)", at_61)
        moved = (
            "o01" in at_41["dim_open_order"] and "o01" not in at_61["dim_open_order"]
        )
        print(f"o01 moved out of dim_open_order between the cutoffs: {moved}")
        ok &= moved
        ok &= at_41["fact_parcel"]["p01"] == "o01"
        ok &= "p01" in at_61["fact_parcel"] and at_61["fact_parcel"]["p01"] is None

        print("== 3. a state column as a where key ==")
        try:
            with open_emit(emit_dir) as emit:
                export_dimensional(
                    emit,
                    _config(WHERE_CONFIG),
                    root / "refused.duckdb",
                    "duckdb",
                    None,
                    discard_notice_sink,
                    None,
                    supplements=(),
                )
        except StateColumnAsWhereKey as exc:
            print(f"{type(exc).__name__}: {exc}")
            ok &= "`state: {fulfilment: …}`" in str(exc)
        else:
            print("FAIL: the where key was not refused")
            ok = False

    if not ok:
        print("FAIL: a step did not hold")
        return 1
    print("SUCCESS: the records grain holds the records selected at its horizon")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
