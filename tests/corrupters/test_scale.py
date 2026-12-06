"""The corrupter's scale tests: cost grows with neither the drawn count nor the
population.

The ratio test: `drop_events` on a 50,000-row `history` at `count: 10` and at
`count: 1000`, each arm a `corrupt_emit` run in its own subprocess. The large arm
runs under a timeout of `RATIO_BOUND` times the small arm's wall time and passes
when it finishes within it; a run whose cost grows with the drawn count times out
in seconds instead of running for minutes.

Claim 4: every operation but `schema_drift` (which samples nothing), applied at a
uniform `count: 1` to a synthetic working set whose target tables hold
`SMALL_POPULATION` and then `LARGE_POPULATION` rows, peaks under
`PEAK_RATIO_BOUND` times as much traced Python memory on the larger. tracemalloc
traces Python allocations only, not Arrow buffers, so the peak counts the
per-unit and per-row Python objects an operation builds.
"""

from __future__ import annotations

import gc
import os
import random
import signal
import subprocess
import sys
import time
import tracemalloc
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pyarrow as pa
import pytest
from _support.emit_rows import history_row, structural_row
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column, write_emit

from fabulexa_forge.config.models import (
    Amount,
    DangleReference,
    DeleteRows,
    DistortIntervals,
    DropEvents,
    DuplicateRows,
    FreezeSeries,
    InsertRows,
    MispointReference,
    MutateCells,
    MutationTypo,
    NullCells,
    ShiftCollide,
    ShiftSimTime,
    Target,
)
from fabulexa_forge.corrupters.operations import CORRUPTER_REGISTRY
from fabulexa_forge.corrupters.state import CorruptState, WorkingTable
from fabulexa_forge.reader.sidecar import BranchEntry

from ._helpers import column_spec, sidecar, table_spec

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from fabulexa_forge.config.models import CorruptOperation
    from fabulexa_forge.corrupters.impact.drafts import AppliedOperation
    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar

RECORDS = 1_000
"""Records of the one tracked kind."""

EVENTS_PER_RECORD = 50
"""History events per record: RECORDS * EVENTS_PER_RECORD = 50,000 rows."""

SMALL_COUNT = 10
LARGE_COUNT = 1_000

RATIO_BOUND = 4.0
"""The large arm's timeout, in multiples of the small arm's wall time."""

_TRUNK: tuple[dict[str, object], ...] = (
    {
        "fork_path": "trunk",
        "parent": None,
        "slice_at": EVENTS_PER_RECORD,
        "replication": "",
    },
)

_ARM_PROGRAM = """
import sys
from pathlib import Path

from fabulexa_forge.config.models import Amount, CorruptConfig, DropEvents, Target
from fabulexa_forge.corrupters.engine import corrupt_emit
from fabulexa_forge.reader.emit import open_emit

emit_dir, out_dir, count = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3])
config = CorruptConfig(
    seed=7,
    operations=[
        DropEvents(
            kind="drop_events",
            target=Target(table="history"),
            amount=Amount(count=count),
        )
    ],
)
with open_emit(emit_dir) as emit:
    corrupt_emit(emit, config, out_dir)
"""
"""A child process's whole run: open the emit, drop `count` events, write."""


def build_scale_emit(dest: Path) -> None:
    """Write the emit: one tracked kind `item`, a 50,000-row `history`.

    Each record's `prop__level` series has EVENTS_PER_RECORD events at ticks
    1..EVENTS_PER_RECORD, the last at slice_at; its records cell is the last.

    Args:
        dest: The emit directory; created when absent.
    """
    dest.mkdir(parents=True, exist_ok=True)
    item = TypeDecl(
        name="item",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__level", "VARCHAR", history_tracked=True, temporal_class="tracked"
            ),
        ),
    )
    record_ids = [f"i{index:05d}" for index in range(RECORDS)]
    history = [
        history_row("item", record_id, "level", tick, f"{record_id}-{tick}")
        for record_id in record_ids
        for tick in range(1, EVENTS_PER_RECORD + 1)
    ]
    records = [
        {
            **structural_row(record_id, index, 1, EVENTS_PER_RECORD, "listed", None),
            "prop__level": f"{record_id}-{EVENTS_PER_RECORD}",
        }
        for index, record_id in enumerate(record_ids)
    ]
    write_emit(
        dest,
        types=[item],
        rows={"history": history, "records__item": records},
        branches=_TRUNK,
    )


def run_arm(emit_dir: Path, out_dir: Path, count: int, timeout: float | None) -> float:
    """Run one arm's `corrupt_emit` in a subprocess and time it.

    The child leads its own process group; on timeout the whole group is
    killed and reaped before the exception propagates.

    Args:
        emit_dir: The source emit.
        out_dir: The arm's output directory (absent).
        count: The `drop_events` count.
        timeout: Seconds the arm may run; None waits for it.

    Returns:
        The arm's wall time in seconds.

    Raises:
        subprocess.TimeoutExpired: The arm outran `timeout`.
        subprocess.CalledProcessError: The arm exited non-zero.
    """
    argv = [sys.executable, "-c", _ARM_PROGRAM, str(emit_dir), str(out_dir), str(count)]
    start = time.perf_counter()
    child = subprocess.Popen(argv, stderr=subprocess.PIPE, start_new_session=True)
    try:
        _, stderr = child.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(child.pid, signal.SIGKILL)
        child.communicate()
        raise
    elapsed = time.perf_counter() - start
    if child.returncode != 0:
        raise subprocess.CalledProcessError(child.returncode, argv, stderr=stderr)
    return elapsed


def test_drop_events_cost_does_not_scale_with_count(tmp_path: Path) -> None:
    """The count-1000 arm finishes within RATIO_BOUND times the count-10 arm."""
    # Arrange
    emit_dir = tmp_path / "emit"
    build_scale_emit(emit_dir)
    small = run_arm(emit_dir, tmp_path / "small", SMALL_COUNT, None)
    bound = RATIO_BOUND * small

    # Act
    try:
        run_arm(emit_dir, tmp_path / "large", LARGE_COUNT, bound)
    except subprocess.TimeoutExpired:
        finished = False
    else:
        finished = True

    # Assert
    assert finished, (
        f"count={LARGE_COUNT} outran {bound:.1f} s "
        f"({RATIO_BOUND:g} x the count={SMALL_COUNT} arm's {small:.1f} s)"
    )


SMALL_POPULATION = 20_000
LARGE_POPULATION = 200_000
"""Rows in every operation's target table, per size."""

PEAK_RATIO_BOUND = 1.5
"""The large population's tracemalloc peak, in multiples of the small one's."""

SERIES_EVENTS = 4
"""History events per `item.level` series, at ticks 1..SERIES_EVENTS."""

INTERVALS_PER_TIMELINE = 2
"""Membership intervals per member timeline: one adjacent pair."""

ITEMS_PER_OWNER = 10
"""`item` records per `owner` record, the reference columns' target kind."""

_FORK_PATH = "trunk"
_ITEMS = "records__item"
_MEMBERSHIP = "membership__item__crew"
_ONE = Amount(count=1)

OPERATIONS: dict[str, CorruptOperation] = {
    "null_cells": NullCells(
        kind="null_cells",
        target=Target(table=_ITEMS, columns=["prop__name"]),
        amount=_ONE,
    ),
    "mutate_cells": MutateCells(
        kind="mutate_cells",
        target=Target(table=_ITEMS, columns=["prop__name"]),
        amount=_ONE,
        mutation=MutationTypo(kind="typo"),
    ),
    "dangle_reference": DangleReference(
        kind="dangle_reference",
        target=Target(table=_ITEMS, columns=["prop__owner"]),
        amount=_ONE,
    ),
    "mispoint_reference": MispointReference(
        kind="mispoint_reference",
        target=Target(table=_ITEMS, columns=["prop__owner"]),
        amount=_ONE,
    ),
    "duplicate_rows": DuplicateRows(
        kind="duplicate_rows", target=Target(table=_ITEMS), amount=_ONE
    ),
    "delete_rows": DeleteRows(
        kind="delete_rows", target=Target(table=_ITEMS), amount=_ONE
    ),
    "insert_rows": InsertRows(
        kind="insert_rows", target=Target(table=_ITEMS), amount=_ONE
    ),
    "drop_events": DropEvents(
        kind="drop_events", target=Target(table="history"), amount=_ONE
    ),
    "freeze_series": FreezeSeries(
        kind="freeze_series",
        target=Target(table="history"),
        amount=_ONE,
        cut="after_first",
    ),
    "shift_sim_time": ShiftSimTime(
        kind="shift_sim_time",
        target=Target(table="history"),
        amount=_ONE,
        shift=ShiftCollide(kind="collide"),
    ),
    "distort_intervals": DistortIntervals(
        kind="distort_intervals",
        target=Target(table=_MEMBERSHIP),
        amount=_ONE,
        mode="overlap",
    ),
}
"""Each sampling operation at a uniform `count: 1`, keyed by kind."""


@dataclass(frozen=True)
class World:
    """One size's source tables and sidecar. Each measurement wraps the tables
    in a fresh `CorruptState`, so no operation sees another's writes."""

    tables: dict[str, WorkingTable]
    sidecar: Sidecar


def _working_table(
    name: str,
    category: str,
    columns: Sequence[tuple[ColumnSpec, pa.Array]],
    *,
    record_kind: str | None = None,
    property_: str | None = None,
) -> WorkingTable:
    """A WorkingTable whose spec and Arrow content are `columns`' pairs."""
    spec = table_spec(
        name,
        category,
        tuple(column for column, _ in columns),
        record_kind=record_kind,
        property_=property_,
    )
    data = pa.table({column.name: array for column, array in columns})
    return WorkingTable(spec=spec, data=data)


def _records_table(
    kind: str,
    record_ids: list[str],
    props: Sequence[tuple[ColumnSpec, pa.Array]],
) -> WorkingTable:
    """`records__<kind>`: every record active on the trunk, then `props`."""
    rows = len(record_ids)
    structural = (
        (column_spec("fork_path", "VARCHAR"), pa.array([_FORK_PATH] * rows)),
        (column_spec("record_id", "VARCHAR"), pa.array(record_ids)),
        (column_spec("created_sim_time", "BIGINT"), pa.array([1] * rows, pa.int64())),
        (column_spec("active", "BOOLEAN"), pa.array([True] * rows)),
        (column_spec("deactivated_at", "BIGINT"), pa.nulls(rows, pa.int64())),
        (
            column_spec("last_mutation_sim_time", "BIGINT"),
            pa.array([SERIES_EVENTS] * rows, pa.int64()),
        ),
        (column_spec("record_index", "BIGINT"), pa.array(range(rows), pa.int64())),
        (column_spec("origin", "VARCHAR"), pa.array(["listed"] * rows)),
    )
    return _working_table(
        f"records__{kind}", "records", (*structural, *props), record_kind=kind
    )


def build_world(population: int) -> World:
    """Build the working set whose target tables each hold `population` rows.

    `records__item` (`population` rows) carries a tracked `prop__level`, a
    `prop__name` and a `prop__owner` reference to `records__owner` (one owner
    per ITEMS_PER_OWNER items) with its `ref_index__owner` sibling. `history`
    (`population` rows) holds the `level` series of the first
    `population // SERIES_EVENTS` items. `membership__item__crew` (`population`
    rows) holds one timeline of INTERVALS_PER_TIMELINE closed intervals per
    item of its first `population // INTERVALS_PER_TIMELINE`.

    Args:
        population: Rows of each target table.

    Returns:
        The tables and a sidecar declaring them on one trunk branch.
    """
    item_ids = [f"i{index:07d}" for index in range(population)]
    owner_ids = [f"o{index:07d}" for index in range(population // ITEMS_PER_OWNER)]
    owner_index = [index % len(owner_ids) for index in range(population)]
    items = _records_table(
        "item",
        item_ids,
        (
            (
                column_spec(
                    "prop__level",
                    "VARCHAR",
                    history_tracked=True,
                    temporal_class="tracked",
                ),
                pa.array([f"{item}-{SERIES_EVENTS}" for item in item_ids]),
            ),
            (
                column_spec(
                    "prop__name",
                    "VARCHAR",
                    history_tracked=False,
                    temporal_class="slice_only",
                ),
                pa.array([f"name {item}" for item in item_ids]),
            ),
            (
                column_spec(
                    "prop__owner",
                    "VARCHAR",
                    references="owner",
                    history_tracked=False,
                    temporal_class="slice_only",
                ),
                pa.array([owner_ids[index] for index in owner_index]),
            ),
            (
                column_spec("ref_index__owner", "BIGINT"),
                pa.array(owner_index, pa.int64()),
            ),
        ),
    )
    owners = _records_table("owner", owner_ids, ())
    series_items = [item_ids[row // SERIES_EVENTS] for row in range(population)]
    ticks = [row % SERIES_EVENTS + 1 for row in range(population)]
    history = _working_table(
        "history",
        "fixed",
        (
            (column_spec("fork_path", "VARCHAR"), pa.array([_FORK_PATH] * population)),
            (column_spec("kind", "VARCHAR"), pa.array(["item"] * population)),
            (column_spec("record_id", "VARCHAR"), pa.array(series_items)),
            (column_spec("property", "VARCHAR"), pa.array(["level"] * population)),
            (column_spec("sim_time", "BIGINT"), pa.array(ticks, pa.int64())),
            (
                column_spec("value", "VARCHAR"),
                pa.array([f"{item}-{tick}" for item, tick in zip(series_items, ticks)]),
            ),
        ),
    )
    timeline_items = [
        item_ids[row // INTERVALS_PER_TIMELINE] for row in range(population)
    ]
    joined = [
        10 * (2 * (row % INTERVALS_PER_TIMELINE) + 1) for row in range(population)
    ]
    membership = _working_table(
        _MEMBERSHIP,
        "membership",
        (
            (column_spec("fork_path", "VARCHAR"), pa.array([_FORK_PATH] * population)),
            (column_spec("record_id", "VARCHAR"), pa.array(timeline_items)),
            (
                column_spec("join_index", "BIGINT"),
                pa.array(
                    [row % INTERVALS_PER_TIMELINE for row in range(population)],
                    pa.int64(),
                ),
            ),
            (column_spec("joined_sim_time", "BIGINT"), pa.array(joined, pa.int64())),
            (
                column_spec("left_sim_time", "BIGINT"),
                pa.array([tick + 10 for tick in joined], pa.int64()),
            ),
            (column_spec("elem__role", "VARCHAR"), pa.array(["crew"] * population)),
            (
                column_spec("member__owner__kind", "VARCHAR"),
                pa.array(["owner"] * population),
            ),
            (
                column_spec("member__owner__id", "VARCHAR"),
                pa.array(
                    [
                        owner_ids[(row // INTERVALS_PER_TIMELINE) % len(owner_ids)]
                        for row in range(population)
                    ]
                ),
            ),
        ),
        record_kind="item",
        property_="crew",
    )
    tables = {table.spec.name: table for table in (items, owners, history, membership)}
    trunk = BranchEntry(fork_path=_FORK_PATH, parent=None, slice_at=SERIES_EVENTS)
    return World(
        tables=tables,
        sidecar=sidecar(
            tuple(table.spec for table in tables.values()), branches=(trunk,)
        ),
    )


def measure_peak(
    world: World, operation: CorruptOperation
) -> tuple[int, AppliedOperation]:
    """Apply `operation` to a fresh state over `world` and trace its peak.

    The state, RNG and rule label are built before tracing starts; only the
    `apply` call runs inside the traced window.

    Args:
        world: The source tables and sidecar.
        operation: The operation to apply.

    Returns:
        The traced Python peak in bytes, and the applied operation.
    """
    state = CorruptState(tables=dict(world.tables))
    handler = CORRUPTER_REGISTRY[operation.kind]
    rng = random.Random(7)
    rule = f"{operation.kind}#0"
    gc.collect()
    tracemalloc.start()
    try:
        outcome = handler.apply(state, operation, rule, rng, _FORK_PATH, world.sidecar)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
        state.close()
    return peak, outcome


def warm_up(worlds: Sequence[World], operation: CorruptOperation) -> int:
    """Apply `operation` once to a fresh state over each of `worlds`, outside
    any measured window, so its one-time setup (lazy imports, first-call
    caches on the defect path) is done before a peak is traced.

    Each world draws the unit the measured run on it will draw, so a warm-up
    over every measured world exercises every path a measurement takes.

    Args:
        worlds: The working sets the measured runs will use.
        operation: The operation to warm.

    Returns:
        The defects the warm-up runs drafted, in total.
    """
    return sum(len(measure_peak(world, operation)[1].drafts) for world in worlds)


@pytest.fixture(scope="module")
def small_world() -> World:
    """The SMALL_POPULATION working set."""
    return build_world(SMALL_POPULATION)


@pytest.fixture(scope="module")
def large_world() -> World:
    """The LARGE_POPULATION working set."""
    return build_world(LARGE_POPULATION)


@pytest.mark.parametrize(
    "kind", sorted(kind for kind in CORRUPTER_REGISTRY if kind != "schema_drift")
)
def test_operation_peak_does_not_scale_with_population(
    kind: str, small_world: World, large_world: World
) -> None:
    """The LARGE_POPULATION peak is under PEAK_RATIO_BOUND x the small one's."""
    # Arrange
    operation = OPERATIONS[kind]
    assert warm_up((small_world, large_world), operation) >= 1, (
        f"{kind}: the warm-up declared no defect, so the defect path's one-time"
        " setup would land in a measured window"
    )

    # Act
    small_peak, small_outcome = measure_peak(small_world, operation)
    large_peak, large_outcome = measure_peak(large_world, operation)

    # Assert
    assert small_outcome.units_selected == large_outcome.units_selected == 1
    assert large_peak < PEAK_RATIO_BOUND * small_peak, (
        f"{kind}: peak {large_peak / 1024:.0f} KiB at {LARGE_POPULATION} rows is"
        f" {large_peak / small_peak:.2f} x the {small_peak / 1024:.0f} KiB at"
        f" {SMALL_POPULATION} (bound {PEAK_RATIO_BOUND:g})"
    )
