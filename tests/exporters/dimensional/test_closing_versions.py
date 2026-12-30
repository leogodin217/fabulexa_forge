"""SCD-2 closing versions in the dimensional exporter (design doc
`docs/architecture/derivations.md` § The tape's end and reconciliation;
the S5 design's Decision 23, Claims 17 and 19; sprint decisions 4, 5).

The bundles are the spanning fixture (`slice_at` 100) and its corrupt runs in
`derivations._tape_end_bundles`: customer k01 (`member@0, gold@40`, segment
`retail`) with its loyalty cell mutated to `lost`, copied exactly, or copied
with the copy's loyalty and segment cells `lost`; order o03 whose non-latest
BIGINT `run__fulfilment` value `0@20` reads `x` (read beneath the SCD-2
render, see its test); engine queue q02 whose middle any-kind `head` value
`order:o03@20` reads `x`. `_CONFIG` versions customer, order and the queue in
SCD-2 dimensions and carries a `history_interval` fact over k01's
loyalty; its drip runs the sim-time regime at 20 ns, windows [0, 20), …,
[100, 120).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
import yaml
from _support.dimensional_export import export_dimensional_tables
from _support.duckdb_introspect import canonical_tables
from _support.notices import RecordingNoticeSink, discard_notice_sink
from derivations._tape_end_bundles import MUTATED_CELL, SLICE_AT, write_tape_end_bundles

from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.derivations import open_truncated_tape
from fabulexa_forge.derivations.guard import branch_slice_at
from fabulexa_forge.derivations.tape_end import build_tape_end_disagreement_sql
from fabulexa_forge.derivations.versioned_intervals import (
    build_versioned_intervals_sql,
)
from fabulexa_forge.exporters.base_relations import shadow_base_relations
from fabulexa_forge.exporters.dimensional.engine import (
    build_query_specs,
)
from fabulexa_forge.exporters.dimensional.export import export_dimensional
from fabulexa_forge.incremental.driver import export_incremental_next
from fabulexa_forge.playback.shaped import open_shaped_playback
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.config.models import DimensionalConfig
    from fabulexa_forge.derivations import TruncatedTape
    from fabulexa_forge.incremental.windows import Window
    from fabulexa_forge.reader.emit import Emit

_PERIOD_NS = 20
"""The drip's sim-time period."""

_MAX_WINDOWS = 30
"""A bound on the drip; reaching it fails the test."""

_CONFIG_MAPPING: dict[str, Any] = yaml.safe_load(
    f"""
title: Test export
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
        - {{name: segment, from: prop__segment}}
        - {{name: valid_from, derived: {{scd_window: valid_from}}}}
        - {{name: valid_to, derived: {{scd_window: valid_to}}}}
    - name: dim_order
      role: dim
      scd: type2
      source: {{grain: records, kind: order}}
      key: [order_id, valid_from]
      columns:
        - {{name: order_id, from: record_id}}
        - {{name: state, from: prop__state__fulfilment}}
        - {{name: run, from: prop__run__fulfilment}}
        - {{name: valid_from, derived: {{scd_window: valid_from}}}}
        - {{name: valid_to, derived: {{scd_window: valid_to}}}}
    - name: dim_queue
      role: dim
      scd: type2
      source: {{grain: records, kind: engine__queue}}
      key: [queue_id, valid_from]
      columns:
        - {{name: queue_id, from: record_id}}
        - {{name: head, from: prop__head}}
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
)
"""SCD-2 customer, order and engine queue dimensions and a `history_interval`
fact over customer `state__loyalty`, as an author writes them."""

_CONFIG = ExportConfig.model_validate(_CONFIG_MAPPING)


def _dimensional() -> DimensionalConfig:
    """`_CONFIG`'s dimensional section."""
    assert _CONFIG.dimensional is not None
    return _CONFIG.dimensional


_DIMENSIONS = {
    "dim_customer": "customer_id",
    "dim_order": "order_id",
    "dim_queue": "queue_id",
}
"""The SCD-2 tables -> their id column."""

_K01_HISTORY = [("member", 0, 40), ("gold", 40, None)]
"""k01's loyalty intervals as `history` holds them (no closing version)."""

_K01_CLOSED = [
    ("member", 0, 40),
    ("gold", 40, SLICE_AT),
    (MUTATED_CELL, SLICE_AT, None),
]
"""k01's loyalty versions with the closing version from `SLICE_AT`."""


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The clean spanning fixture and its closing-version bundles."""
    return write_tape_end_bundles(
        tmp_path_factory.mktemp("closing_versions"),
        [
            "k01_mutated",
            "k01_copied",
            "k01_copy_differs",
            "q02_head_unreadable",
            "o03_run_uncastable",
        ],
    )


def k01_rows(rows: list[dict[str, object]], *columns: str) -> list[tuple[object, ...]]:
    """k01's rows of a customer table, delivery order: `columns`, then
    valid_from and valid_to."""
    return [
        (*(row[column] for column in columns), row["valid_from"], row["valid_to"])
        for row in rows
        if row["customer_id"] == "k01"
    ]


def one_shot_tables(bundle: Path) -> dict[str, list[dict[str, object]]]:
    """The one-shot dimensional compile of `_CONFIG` over `bundle`, read back."""
    return export_dimensional_tables(bundle, _CONFIG_MAPPING).rows


def drip(bundle: Path, warehouse: Path) -> list[Window]:
    """`--next` over `bundle` into the DuckDB `warehouse` until drained; each
    emitting invocation's window."""
    windows: list[Window] = []
    with open_emit(bundle) as emit:
        for _ in range(_MAX_WINDOWS):
            outcome = export_incremental_next(
                emit,
                _CONFIG,
                warehouse,
                "duckdb",
                None,
                RecordingNoticeSink(),
                None,
                supplements=(),
            )
            if outcome.status == "drained":
                return windows
            assert outcome.window is not None
            windows.append(outcome.window)
    pytest.fail(f"the drip did not drain within {_MAX_WINDOWS} windows")


def one_shot(bundle: Path, out: Path) -> None:
    """Export `_CONFIG` over `bundle` into the DuckDB file `out`."""
    with open_emit(bundle) as emit:
        export_dimensional(
            emit, _CONFIG, out, "duckdb", None, discard_notice_sink, None, ()
        )


def closing_versions(rows: dict[str, list[dict[str, object]]]) -> list[object]:
    """The SCD-2 rows starting at `SLICE_AT` (only a closing version starts
    there on these bundles): each row's id, dimension order."""
    return [
        row[id_column]
        for table, id_column in _DIMENSIONS.items()
        for row in rows[table]
        if row["valid_from"] == SLICE_AT
    ]


# ---------------------------------------------------------------------------
# Claim 17: the SCD-2 dimension per records row
# ---------------------------------------------------------------------------


def test_each_copy_carries_its_own_untracked_columns(
    bundles: dict[str, Path],
) -> None:
    """k01's copy holding `lost` (loyalty and segment) gets the closing
    version; each copy's versions carry its own segment, never the other's
    (the static join keys `(record_id, row_ordinal)`), adjacent per version."""
    rows = one_shot_tables(bundles["k01_copy_differs"])["dim_customer"]
    assert k01_rows(rows, "loyalty", "segment") == [
        ("member", "retail", 0, 40),
        ("member", MUTATED_CELL, 0, 40),
        ("gold", "retail", 40, None),
        ("gold", MUTATED_CELL, 40, SLICE_AT),
        (MUTATED_CELL, MUTATED_CELL, SLICE_AT, None),
    ]


def test_merge_never_merges_across_copies(bundles: dict[str, Path]) -> None:
    """Two exact copies of k01 each keep both versions: a copy's version
    repeats the other copy's, never its own previous one."""
    rows = one_shot_tables(bundles["k01_copied"])["dim_customer"]
    assert k01_rows(rows, "loyalty") == [
        ("member", 0, 40),
        ("member", 0, 40),
        ("gold", 40, None),
        ("gold", 40, None),
    ]


def test_mutated_cell_closes_the_dimension_not_the_history_fact(
    bundles: dict[str, Path],
) -> None:
    """k01's `lost` cell closes `gold` at 100 in the SCD-2 dimension; the
    `history_interval` fact over the same property is the series' own
    intervals, with no closing interval."""
    tables = one_shot_tables(bundles["k01_mutated"])
    assert k01_rows(tables["dim_customer"], "loyalty") == _K01_CLOSED
    assert k01_rows(tables["fact_loyalty"], "loyalty") == _K01_HISTORY


# ---------------------------------------------------------------------------
# Claim 19: the dimensional drip
# ---------------------------------------------------------------------------


_CLOSED_PAST_SLICE = {"k01_mutated": ["k01"], "q02_head_unreadable": []}
"""Bundle -> the ids whose closing version the window past `slice_at`
delivers. q02's unreadable `x@20` presents as a NULL cell from 20 to 60,
which would disagree with it (Decision 10) if a window below `slice_at`
reconciled (sprint decision 5); at 100 its as-of `customer:k02@60` equals
its cell, so no window closes q02."""


@pytest.mark.parametrize("bundle", list(_CLOSED_PAST_SLICE))
def test_drip_equals_the_one_shot(
    bundle: str, bundles: dict[str, Path], tmp_path: Path
) -> None:
    """A drip to drained leaves the one-shot's tables."""
    drip(bundles[bundle], tmp_path / "drip.duckdb")
    one_shot(bundles[bundle], tmp_path / "one_shot.duckdb")
    assert canonical_tables(tmp_path / "drip.duckdb") == canonical_tables(
        tmp_path / "one_shot.duckdb"
    )


@pytest.mark.parametrize("bundle", list(_CLOSED_PAST_SLICE))
def test_only_the_window_past_slice_at_carries_the_closing_version(
    bundle: str, bundles: dict[str, Path], tmp_path: Path
) -> None:
    """Each window ending at or before `slice_at` delivers no closing
    version, over the unreadable non-latest value too; the window past it
    delivers k01's."""
    delivered = {
        window.end_ns: closing_versions(
            export_dimensional_tables(bundles[bundle], _CONFIG_MAPPING, window).rows
        )
        for window in drip(bundles[bundle], tmp_path / "drip.duckdb")
    }
    assert max(delivered) > SLICE_AT
    assert delivered == {
        end: _CLOSED_PAST_SLICE[bundle] if end > SLICE_AT else [] for end in delivered
    }


def window_reconciles(bundle: Path, window: Window) -> bool:
    """Whether `window`'s compiled `dim_customer` composes the disagreement
    relation (`build_tape_end_disagreement_sql` over its loyalty at
    `SLICE_AT`, on the tape at the window's horizon)."""
    with open_emit(bundle) as emit:
        tape = open_truncated_tape(emit.sidecar, "trunk", window.end_ns - 1)
        disagreement = build_tape_end_disagreement_sql(
            tape.sidecar,
            "trunk",
            "customer",
            ["state__loyalty"],
            SLICE_AT,
            kept_keys={},
        )
        (spec,) = build_query_specs(
            emit,
            _dimensional(),
            None,
            window,
            discard_notice_sink,
            None,
            tables=["dim_customer"],
        )
    return disagreement in spec.sql


def test_only_the_window_past_slice_at_composes_the_reconciliation(
    bundles: dict[str, Path], tmp_path: Path
) -> None:
    """Each window ending at or before `slice_at` compiles its SCD-2 table
    with no reconciliation (its tape's end is None, sprint decision 5); the
    window past it reconciles at `slice_at`. Composition, not rows: below
    `slice_at` a reconciliation at the physical `slice_at` reads the
    truncated `history` and presented cells, which agree except on a value
    the declared type cannot read, and that one either refuses at the SCD-2
    CAST or (an any-kind pair) its closing version repeats the version
    carrying it and merges away (`q02_head_unreadable` above)."""
    bundle = bundles["k01_mutated"]
    composed = {
        window.end_ns: window_reconciles(bundle, window)
        for window in drip(bundle, tmp_path / "drip.duckdb")
    }
    assert composed == {end: end > SLICE_AT for end in composed}


def o03_closing_versions(
    emit: Emit, tape: TruncatedTape, reconcile_at: int | None
) -> list[tuple[Any, ...]]:
    """o03's versions starting at `SLICE_AT` in the order versions over
    every tracked property, read through `tape`'s relations."""
    properties = frozenset({"state__fulfilment", "run__fulfilment"})
    sql = build_versioned_intervals_sql(
        tape.sidecar, "trunk", "order", properties, {}, reconcile_at=reconcile_at
    )
    return [
        row
        for row in emit.query(shadow_base_relations(sql, tape.base_relations), ())
        if row[0] == "o03" and row[1] == SLICE_AT
    ]


def test_uncastable_non_latest_value_closes_nothing_below_slice_at(
    bundles: dict[str, Path],
) -> None:
    """Sprint decision 5's corner: o03's `run__fulfilment` `0@20` reads `x`,
    which BIGINT cannot read, so the tape below `slice_at` presents o03's
    cell NULL from 20 to 50. At each drip window's horizon below `slice_at`
    the tape's end is None and the versions the dimensional compile composes
    carry no closing version; the presented sidecar's `slice_at` (the lost
    option) would close o03 in the window [20, 40).

    Read at the derivation: an SCD-2 table projecting a tracked column whose
    `history` holds a value its declared type cannot read refuses at every
    compile (its CAST, at 3b65eba too), so the corner is reachable only
    beneath the render."""
    closed_by_presented_bound = []
    with open_emit(bundles["o03_run_uncastable"]) as emit:
        for end in range(_PERIOD_NS, SLICE_AT + 1, _PERIOD_NS):
            tape = open_truncated_tape(emit.sidecar, "trunk", end - 1)
            emit.register_staged(tape.staged)
            assert tape.tape_end is None
            assert o03_closing_versions(emit, tape, tape.tape_end) == []
            presented = branch_slice_at(tape.sidecar, "trunk")
            if o03_closing_versions(emit, tape, presented):
                closed_by_presented_bound.append(end)
    assert closed_by_presented_bound == [2 * _PERIOD_NS]


# ---------------------------------------------------------------------------
# Tier 2: a dimensional shape's state(T)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("at_sim_time", "expected"),
    [(SLICE_AT - 1, _K01_HISTORY), (SLICE_AT, _K01_CLOSED), (150, _K01_CLOSED)],
)
def test_state_carries_the_closing_version_from_slice_at(
    bundles: dict[str, Path], at_sim_time: int, expected: list[tuple[object, ...]]
) -> None:
    """`state(T)` below `slice_at` carries no closing version; at and past
    it, k01's (the tape's `tape_end`)."""
    with open_emit(bundles["k01_mutated"]) as emit:
        head = open_shaped_playback(emit, _CONFIG, None, discard_notice_sink)
        (table,) = head.state(at_sim_time, tables=["dim_customer"])
    assert k01_rows(table.table.to_pylist(), "loyalty") == expected
