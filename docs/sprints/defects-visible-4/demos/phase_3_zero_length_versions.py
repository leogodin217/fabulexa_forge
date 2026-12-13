#!/usr/bin/env python
"""
Demo: same-instant ties as zero-length versions in dimensional output, and a
drip of a marked tied bundle through the `window-key-duplicate` fallback.

Over the spanning fixture with `collide_history("customer", "k01",
"state__loyalty", "gold")` (k01 becomes `member@0, gold@0`),
`collide_history("order", "o01", "state__fulfilment", "delivered")` (o01
becomes `placed@5, dispatched@30, delivered@30`) and
`duplicate_history_row("order", "o02", "state__fulfilment", "dispatched")`
(o02's `dispatched@30` row written twice), checks:

- the SCD-2 customer dimension shows k01 `member` valid 0-0, then `gold`
  from 0, and has no `tie_ordinal` column;
- a `history_interval` fact on `state__fulfilment` shows o01 `dispatched`
  30-30, then `delivered` from 30;
- the SCD-2 order dimension shows o02 with no extra version (the duplicate
  tick merges away) while the `history_interval` fact shows its zero-length
  `dispatched` 30-30;
- a sim-time drip of the marked bundle delivers each window whose state
  repeats a key as a snapshot with one `window-key-duplicate` notice per
  repeating table, and the drained warehouse equals the one-shot export;
- the bundle's unmarked twin refuses the drip with `WindowKeyDuplicate`.

Exits 1 when any of that does not hold.

Sprint: defects-visible-4
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/defects-visible-4/demos/phase_3_zero_length_versions.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import duckdb
import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.corrupt_runs import (  # noqa: E402
    collide_history,
    duplicate_history_row,
    run_corrupt,
    spanning_dir,
)
from _support.duckdb_introspect import canonical_tables  # noqa: E402
from _support.notices import (  # noqa: E402
    RecordingNoticeSink,
    discard_notice_sink,
)

from exporters._corrupted_bundles import unmarked_copy  # noqa: E402
from fabulexa_forge.config.models import ExportConfig  # noqa: E402
from fabulexa_forge.errors import ExportError  # noqa: E402
from fabulexa_forge.exporters.dimensional.engine import (  # noqa: E402
    export_dimensional,
)
from fabulexa_forge.incremental.driver import export_incremental_next  # noqa: E402
from fabulexa_forge.notices import WINDOW_KEY_DUPLICATE  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

_SEED = 1
_PERIOD_NS = 20
_MAX_WINDOWS = 30

SAMPLE_CONFIG = f"""
mode: dimensional
incremental: {{sim_period_ns: {_PERIOD_NS}}}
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
        - {{name: valid_from, derived: {{scd_window: valid_from}}}}
        - {{name: valid_to, derived: {{scd_window: valid_to}}}}
    - name: dim_order
      role: dim
      scd: type2
      source: {{grain: records, kind: order}}
      key: [order_id, valid_from]
      columns:
        - {{name: order_id, from: record_id}}
        - {{name: fulfilment, from: prop__state__fulfilment}}
        - {{name: valid_from, derived: {{scd_window: valid_from}}}}
        - {{name: valid_to, derived: {{scd_window: valid_to}}}}
    - name: fact_fulfilment
      role: fact
      source: {{grain: history_interval, kind: order, property: state__fulfilment}}
      key: [order_id, valid_from]
      columns:
        - {{name: order_id, from: record_id}}
        - {{name: fulfilment, from: value}}
        - {{name: valid_from, from: sim_time}}
        - {{name: valid_to, from: lead_sim_time}}
"""

_CONFIG = ExportConfig.model_validate(yaml.safe_load(SAMPLE_CONFIG))

Row = tuple[object, ...]


def _rows_of(out: Path, table: str, rid: str) -> tuple[list[str], list[Row]]:
    """`table`'s header and its rows of `rid`, in the export's row order."""
    with duckdb.connect(str(out), read_only=True) as conn:
        relation = conn.execute(f'SELECT * FROM "{table}"')
        header = [column[0] for column in relation.description]
        rows = [row for row in relation.fetchall() if row[0] == rid]
    return header, rows


def _versions(rows: list[Row]) -> list[tuple[object, ...]]:
    """(value, valid_from, valid_to) of each row, output order."""
    return [(row[1], _as_int(row[2]), _as_int(row[3])) for row in rows]


def _as_int(value: object) -> object:
    """A rendered bound as an int (None stays None)."""
    return None if value is None else int(str(value))


def _one_shot(bundle: Path, out: Path) -> dict[str, tuple[list[str], list[Row]]]:
    """Export `_CONFIG` over `bundle` into the DuckDB file `out`; its tables."""
    with open_emit(bundle) as emit:
        export_dimensional(
            emit, _CONFIG, out, "duckdb", None, discard_notice_sink, None, ()
        )
    return canonical_tables(out)


def _check_versions(out: Path) -> list[str]:
    """k01's, o01's and o02's zero-length versions (or their merge), in the
    one-shot export `out`'s row order."""
    failures: list[str] = []
    checks = [
        ("dim_customer", "k01", [("member", 0, 0), ("gold", 0, None)]),
        (
            "fact_fulfilment",
            "o01",
            [("placed", 5, 30), ("dispatched", 30, 30), ("delivered", 30, None)],
        ),
        ("dim_order", "o02", [("placed", 25, 30), ("dispatched", 30, None)]),
        (
            "fact_fulfilment",
            "o02",
            [("placed", 25, 30), ("dispatched", 30, 30), ("dispatched", 30, None)],
        ),
    ]
    for table, rid, expected in checks:
        header, rows = _rows_of(out, table, rid)
        got = _versions(rows)
        print(f"{table}, {rid}: {got}")
        if got != expected:
            failures.append(f"{table} {rid} versions {got} != {expected}")
        if "tie_ordinal" in header:
            failures.append(f"{table} carries a tie_ordinal column: {header}")
    return failures


def _drip(bundle: Path, warehouse: Path) -> list[tuple[str, list[str]]]:
    """`--next` over `bundle` until drained; per window, its label and the
    `window-key-duplicate` notices it delivered."""
    windows: list[tuple[str, list[str]]] = []
    with open_emit(bundle) as emit:
        for _ in range(_MAX_WINDOWS):
            sink = RecordingNoticeSink()
            outcome = export_incremental_next(
                emit, _CONFIG, warehouse, "duckdb", None, sink, None, supplements=()
            )
            if outcome.status == "drained":
                return windows
            assert outcome.window is not None
            label = f"[{outcome.window.start_ns}, {outcome.window.end_ns})"
            windows.append(
                (
                    label,
                    [n.message for n in sink.notices if n.code == WINDOW_KEY_DUPLICATE],
                )
            )
    raise RuntimeError(f"the drip did not drain within {_MAX_WINDOWS} windows")


def _check_drip(
    bundle: Path,
    root: Path,
    one_shot: dict[str, tuple[list[str], list[Row]]],
) -> list[str]:
    """The marked drip's notices and drained state; the unmarked refusal."""
    failures: list[str] = []
    warehouse = root / "drip.duckdb"
    windows = _drip(bundle, warehouse)
    print("marked drip, window-key-duplicate notices:")
    for label, notices in windows:
        print(f"  {label}: {len(notices)}")
        for message in notices:
            print(f"    {message}")
        tables_named = [m.split("table '")[1].split("'")[0] for m in notices]
        if len(tables_named) != len(set(tables_named)):
            failures.append(f"window {label}: a table drew two notices")
    if not any(notices for _, notices in windows):
        failures.append("the marked drip drew no window-key-duplicate notice")
    if canonical_tables(warehouse) != one_shot:
        failures.append("the drained warehouse differs from the one-shot export")
    else:
        print("marked drip drained to the one-shot export")

    try:
        _drip(unmarked_copy(bundle), root / "unmarked_drip.duckdb")
    except ExportError as error:
        print(f"unmarked twin refuses: {error}")
        if "is not unique at the window horizon" not in str(error):
            failures.append(f"unmarked twin refused with another error: {error}")
    else:
        failures.append("the unmarked twin's drip did not refuse")
    return failures


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        clean = spanning_dir(root / "clean")
        tied = run_corrupt(
            clean,
            [
                collide_history("customer", "k01", "state__loyalty", "gold"),
                collide_history("order", "o01", "state__fulfilment", "delivered"),
                duplicate_history_row(
                    "order", "o02", "state__fulfilment", "dispatched"
                ),
            ],
            root / "tied",
            _SEED,
        )
        one_shot_out = root / "one_shot.duckdb"
        one_shot = _one_shot(tied, one_shot_out)
        failures = _check_versions(one_shot_out) + _check_drip(tied, root, one_shot)
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    print(
        "SUCCESS: k01's and o01's collisions show as zero-length SCD-2 and"
        " history_interval versions; o02's duplicate tick merges away in SCD-2"
        " and shows in the history_interval fact; the marked drip snapshots each"
        " repeating window with one window-key-duplicate notice and drains to"
        " the one-shot; the unmarked twin refuses with WindowKeyDuplicate"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
