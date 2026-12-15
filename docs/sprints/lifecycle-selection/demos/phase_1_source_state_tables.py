#!/usr/bin/env python
"""
Demo: `state` on source state tables.

On the two-lifecycle spanning fixture (`customer` runs `loyalty`, `order`
runs `fulfilment`; o01 placed 5 / dispatched 30 / delivered 60, o02 placed 25
/ dispatched 30, o03 created 20 with no state until placed at 50):

1. `placed_orders` (`state: {fulfilment: [placed]}`) and `other_orders`
   (`state: {fulfilment: {not_in: [placed]}}`) export disjoint rows whose
   union is every order, at the tape's end.
2. The same split under the incremental driver's window ending at 26 and at
   41: o02 is placed at 25, so it sits in `placed_orders` at 26 and has moved
   to `other_orders` at 41 (dispatched at 30); each cutoff's split is again
   disjoint and covers the kind.
3. A typo'd state (`dispached`) is refused with the lifecycle's declared
   states and "Did you mean 'dispatched'?" (the fixture's stand-in for the
   spec's `arived`).
4. `where: {prop__state__fulfilment: placed}` is refused, naming the `state`
   form.

Exits non-zero on any step that does not hold.

Sprint: lifecycle-selection
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/lifecycle-selection/demos/phase_1_source_state_tables.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.notices import discard_notice_sink  # noqa: E402
from _support.spanning import write_spanning  # noqa: E402

from fabulexa_forge.anchor import (  # noqa: E402
    EffectiveAnchor,
    resolve_effective_anchor,
)
from fabulexa_forge.config.models import ExportConfig  # noqa: E402
from fabulexa_forge.errors import (  # noqa: E402
    PredicateValueOutsideDomain,
    StateColumnAsWhereKey,
)
from fabulexa_forge.exporters.election import resolve_election  # noqa: E402
from fabulexa_forge.exporters.source.engine import (  # noqa: E402
    build_source_query_specs,
    build_windowed_source_query_specs,
)
from fabulexa_forge.exporters.source.plan import build_source_plan  # noqa: E402
from fabulexa_forge.incremental.windows import Window  # noqa: E402
from fabulexa_forge.reader.emit import Emit, open_emit  # noqa: E402

SPLIT_CONFIG = """
mode: source
source:
  tables:
    - name: placed_orders
      kind: order
      state: {fulfilment: [placed]}
    - name: other_orders
      kind: order
      state: {fulfilment: {not_in: [placed]}}
"""

TYPO_CONFIG = """
mode: source
source:
  tables:
    - name: shipped_orders
      kind: order
      state: {fulfilment: [dispached]}
"""

WHERE_CONFIG = """
mode: source
source:
  tables:
    - name: placed_orders
      kind: order
      where: {prop__state__fulfilment: placed}
"""

ALL_ORDERS = frozenset({"o01", "o02", "o03"})


def _config(text: str) -> ExportConfig:
    """An embedded YAML config, validated."""
    return ExportConfig.model_validate(yaml.safe_load(text))


def _anchor(emit: Emit) -> EffectiveAnchor:
    """The emit's own `runtime` anchor."""
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    assert anchor is not None, "the spanning fixture declares a runtime block"
    return anchor


def _ids(emit: Emit, sql: str) -> list[str]:
    """The first column (the state table's `id`) of every row of `sql`."""
    return [str(row[0]) for row in emit.query(sql, ())]


def _split(emit: Emit, window: Window | None) -> dict[str, list[str]]:
    """The split tables' ids, at the tape's end (`window` None) or the window's
    cutoff."""
    config = _config(SPLIT_CONFIG)
    election = resolve_election(emit.sidecar, config.keys)
    if window is None:
        plan = build_source_plan(
            emit, config, _anchor(emit), election, discard_notice_sink
        )
        specs = build_source_query_specs(plan)
    else:
        specs = tuple(
            build_windowed_source_query_specs(
                emit,
                config,
                _anchor(emit),
                election,
                window,
                discard_notice_sink,
                tables=None,
            )
        )
    return {spec.table_name: _ids(emit, spec.sql) for spec in specs}


def _check_split(label: str, split: dict[str, list[str]]) -> bool:
    """Print one split; True when its tables are disjoint and cover the kind."""
    placed, other = set(split["placed_orders"]), set(split["other_orders"])
    print(f"{label}: placed_orders={sorted(placed)} other_orders={sorted(other)}")
    if placed & other or placed | other != ALL_ORDERS:
        print(f"FAIL: {label}: the split is not a partition of every order")
        return False
    return True


def _refusal(emit: Emit, text: str) -> Exception:
    """The exception planning `text` raises."""
    config = _config(text)
    election = resolve_election(emit.sidecar, config.keys)
    try:
        build_source_plan(emit, config, _anchor(emit), election, discard_notice_sink)
    except Exception as exc:  # noqa: BLE001 - the class is checked by the caller
        return exc
    raise AssertionError("the config planned without a refusal")


def main() -> int:
    """Run the four steps; 0 when every one holds."""
    with tempfile.TemporaryDirectory() as tmp:
        emit_dir = Path(tmp)
        write_spanning(emit_dir, None)
        with open_emit(emit_dir) as emit:
            print("== 1. tape's end ==")
            end = _split(emit, None)
            ok = _check_split("tape's end", end)
            ok &= end["placed_orders"] == ["o03"]

            print("== 2. window cutoffs ==")
            at_26 = _split(emit, Window(index=None, start_ns=0, end_ns=26, label=""))
            at_41 = _split(emit, Window(index=None, start_ns=0, end_ns=41, label=""))
            ok &= _check_split("window [0, 26)", at_26)
            ok &= _check_split("window [0, 41)", at_41)
            moved = "o02" in at_26["placed_orders"] and "o02" in at_41["other_orders"]
            print(f"o02 moved from placed_orders to other_orders: {moved}")
            ok &= moved

            print("== 3. a typo'd state ==")
            typo = _refusal(emit, TYPO_CONFIG)
            print(f"{type(typo).__name__}: {typo}")
            ok &= isinstance(typo, PredicateValueOutsideDomain)
            ok &= "placed, dispatched, delivered" in str(typo)
            ok &= "Did you mean 'dispatched'?" in str(typo)

            print("== 4. a state column as a where key ==")
            where = _refusal(emit, WHERE_CONFIG)
            print(f"{type(where).__name__}: {where}")
            ok &= isinstance(where, StateColumnAsWhereKey)
            ok &= "`state: {fulfilment: …}`" in str(where)

    if not ok:
        print("FAIL: a step did not hold")
        return 1
    print("SUCCESS: state tables hold the records selected at their horizon")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
