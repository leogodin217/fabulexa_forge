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
`PEAK_RATIO_BOUND` times as much traced Python memory on the larger. Each
operation is measured in its own subprocess, so nothing else is traced. tracemalloc
traces Python allocations only, not Arrow buffers, so the peak counts the
per-unit and per-row Python objects an operation builds.
"""

from __future__ import annotations

import gc
import json
import os
import pickle
import random
import signal
import subprocess
import sys
import time
import tracemalloc
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pyarrow as pa
import pytest
from _support.emit_rows import history_row, member_columns, structural_row
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    prop_column,
    reference_columns,
    write_emit,
)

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
from fabulexa_forge.reader.sidecar import Sidecar

from ._helpers import declared_sidecar

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from types import FrameType

    from fabulexa_forge.config.models import CorruptOperation
    from fabulexa_forge.corrupters.impact.drafts import AppliedOperation
    from fabulexa_forge.reader.sidecar import TableSpec

    TraceFunction = Callable[[FrameType, str, object], "TraceFunction"]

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


def run_child(
    program: str, args: Sequence[str], timeout: float | None
) -> tuple[str, float]:
    """Run a program in a Python process of its own and time it.

    The child leads its own process group; on timeout the whole group is
    killed and reaped before the exception propagates.

    Args:
        program: The child's source text.
        args: Its arguments.
        timeout: Seconds the child may run; None waits for it.

    Returns:
        Its standard output and its wall time in seconds.

    Raises:
        subprocess.TimeoutExpired: The child outran `timeout`.
        RuntimeError: The child exited non-zero; names its standard error.
    """
    start = time.perf_counter()
    child = subprocess.Popen(
        [sys.executable, "-c", program, *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
        text=True,
    )
    try:
        stdout, stderr = child.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(child.pid, signal.SIGKILL)
        child.communicate()
        raise
    elapsed = time.perf_counter() - start
    if child.returncode != 0:
        raise RuntimeError(f"the child exited {child.returncode}:\n{stderr}")
    return stdout, elapsed


def run_arm(emit_dir: Path, out_dir: Path, count: int, timeout: float | None) -> float:
    """Run one arm's `corrupt_emit` in a process of its own.

    Args:
        emit_dir: The source emit.
        out_dir: The arm's output directory (absent).
        count: The `drop_events` count.
        timeout: Seconds the arm may run; None waits for it.

    Returns:
        The arm's wall time in seconds.

    Raises:
        subprocess.TimeoutExpired: The arm outran `timeout`.
    """
    args = (str(emit_dir), str(out_dir), str(count))
    return run_child(_ARM_PROGRAM, args, timeout)[1]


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

LARGEST_SHOWN = 5
"""Allocating source lines named when an operation breaks the bound."""

_TESTS_DIR = str(Path(__file__).parents[1])

_PEAK_PROGRAM = """
import sys

sys.path.insert(0, sys.argv[1])

from corrupters.test_scale import print_peak_report

print_peak_report(*sys.argv[2:])
"""
"""A child process's whole run: measure one operation's two peaks."""

SERIES_EVENTS = 4
"""History events per `item.level` series, at ticks 1..SERIES_EVENTS."""

INTERVALS_PER_TIMELINE = 2
"""Membership intervals per member timeline: one adjacent pair."""

ITEMS_PER_OWNER = 10
"""`item` records per `owner` record, the reference columns' target kind."""

_FORK_PATH = "trunk"
_ITEMS = "records__item"
_MEMBERSHIP = "membership__item__capacity__holders"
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


_QUEUE = EngineKindDecl(
    name="engine__queue",
    role="dimension",
    description="The wait line `item`'s unit capacity names.",
    columns=(),
)
"""The engine kind `prop__capacity__queue` references; no records."""

_OWNER = TypeDecl(
    name="owner", role="dimension", origins=(OriginDecl("listed", "listed"),)
)

_ITEM = TypeDecl(
    name="item",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(
        prop_column(
            "prop__level", "VARCHAR", history_tracked=True, temporal_class="tracked"
        ),
        prop_column(
            "prop__name", "VARCHAR", history_tracked=False, temporal_class="slice_only"
        ),
        *reference_columns(
            "owner", "owner", history_tracked=False, temporal_class="slice_only"
        ),
    ),
    capacity="units",
    queue={"discipline": "fifo", "on_full": "queue"},
    element_columns={
        "capacity__holders": (
            {"name": "elem__role", "type": "VARCHAR"},
            *member_columns("owner", ("owner",)),
        )
    },
)
"""`item` declares unit capacity so its `capacity__holders` collection is the
interval table `distort_intervals` targets; its capacity columns are NULL."""


def _working_table(spec: TableSpec, arrays: Mapping[str, pa.Array]) -> WorkingTable:
    """A WorkingTable over `spec` whose columns are `arrays`, in spec order;
    `arrays` names exactly `spec`'s columns."""
    assert set(arrays) == {column.name for column in spec.columns}, spec.name
    data = pa.table({column.name: arrays[column.name] for column in spec.columns})
    return WorkingTable(spec=spec, data=data)


def _structural(record_ids: list[str]) -> dict[str, pa.Array]:
    """The records structural columns: every record active on the trunk."""
    rows = len(record_ids)
    return {
        "fork_path": pa.array([_FORK_PATH] * rows, pa.string()),
        "record_id": pa.array(record_ids, pa.string()),
        "created_sim_time": pa.array([1] * rows, pa.int64()),
        "active": pa.array([True] * rows, pa.bool_()),
        "deactivated_at": pa.nulls(rows, pa.int64()),
        "last_mutation_sim_time": pa.array([SERIES_EVENTS] * rows, pa.int64()),
        "record_index": pa.array(range(rows), pa.int64()),
        "origin": pa.array(["listed"] * rows, pa.string()),
        "origin_number": pa.nulls(rows, pa.int64()),
    }


def build_world(population: int, dest: Path) -> World:
    """Build the working set whose target tables each hold `population` rows.

    `records__item` (`population` rows) carries a tracked `prop__level`, a
    `prop__name` and a `prop__owner` reference to `records__owner` (one owner
    per ITEMS_PER_OWNER items) with its `ref_index__owner` sibling. `history`
    (`population` rows) holds the `level` series of the first
    `population // SERIES_EVENTS` items. `membership__item__capacity__holders`
    (`population` rows) holds one timeline of INTERVALS_PER_TIMELINE closed
    intervals per item of its first `population // INTERVALS_PER_TIMELINE`.

    Args:
        population: Rows of each target table.
        dest: An empty directory the declared sidecar's emit is written into.

    Returns:
        The tables and a sidecar declaring them on one trunk branch whose
        slice_at is SERIES_EVENTS.
    """
    world_sidecar = declared_sidecar(
        dest,
        types=(_ITEM, _OWNER),
        lifecycles=(),
        engine_kinds=(_QUEUE,),
        extra=None,
        slice_at=SERIES_EVENTS,
    )
    item_ids = [f"i{index:07d}" for index in range(population)]
    owner_ids = [f"o{index:07d}" for index in range(population // ITEMS_PER_OWNER)]
    owner_index = [index % len(owner_ids) for index in range(population)]
    series_items = [item_ids[row // SERIES_EVENTS] for row in range(population)]
    ticks = [row % SERIES_EVENTS + 1 for row in range(population)]
    timeline_items = [
        item_ids[row // INTERVALS_PER_TIMELINE] for row in range(population)
    ]
    joined = [
        10 * (2 * (row % INTERVALS_PER_TIMELINE) + 1) for row in range(population)
    ]
    arrays: dict[str, Mapping[str, pa.Array]] = {
        "history": {
            "fork_path": pa.array([_FORK_PATH] * population, pa.string()),
            "kind": pa.array(["item"] * population, pa.string()),
            "record_id": pa.array(series_items, pa.string()),
            "property": pa.array(["level"] * population, pa.string()),
            "sim_time": pa.array(ticks, pa.int64()),
            "value": pa.array(
                [f"{item}-{tick}" for item, tick in zip(series_items, ticks)],
                pa.string(),
            ),
        },
        "records__engine__queue": _structural([]),
        _ITEMS: {
            **_structural(item_ids),
            "prop__capacity__units": pa.nulls(population, pa.int64()),
            "prop__capacity__allocated": pa.nulls(population, pa.int64()),
            "prop__capacity__retiring": pa.nulls(population, pa.bool_()),
            "prop__capacity__queue": pa.nulls(population, pa.string()),
            "ref_index__capacity__queue": pa.nulls(population, pa.int64()),
            "prop__level": pa.array(
                [f"{item}-{SERIES_EVENTS}" for item in item_ids], pa.string()
            ),
            "prop__name": pa.array([f"name {item}" for item in item_ids], pa.string()),
            "prop__owner": pa.array(
                [owner_ids[index] for index in owner_index], pa.string()
            ),
            "ref_index__owner": pa.array(owner_index, pa.int64()),
        },
        "records__owner": _structural(owner_ids),
        _MEMBERSHIP: {
            "fork_path": pa.array([_FORK_PATH] * population, pa.string()),
            "record_id": pa.array(timeline_items, pa.string()),
            "joined_sim_time": pa.array(joined, pa.int64()),
            "left_sim_time": pa.array([tick + 10 for tick in joined], pa.int64()),
            "join_index": pa.array(
                [row % INTERVALS_PER_TIMELINE for row in range(population)],
                pa.int64(),
            ),
            "elem__role": pa.array(["crew"] * population, pa.string()),
            "member__owner__kind": pa.array(["owner"] * population, pa.string()),
            "member__owner__id": pa.array(
                [
                    owner_ids[(row // INTERVALS_PER_TIMELINE) % len(owner_ids)]
                    for row in range(population)
                ],
                pa.string(),
            ),
        },
    }
    tables = {
        spec.name: _working_table(spec, arrays[spec.name])
        for spec in world_sidecar.tables()
    }
    return World(tables=tables, sidecar=world_sidecar)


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


class HalfPeakSnapshot:
    """A trace function taking one snapshot, at the first source line where half
    of `peak` is traced; `snapshot` stays None when no line sees that much."""

    def __init__(self, peak: int) -> None:
        self.peak = peak
        self.snapshot: tracemalloc.Snapshot | None = None

    def __call__(self, _frame: FrameType, _event: str, _arg: object) -> TraceFunction:
        if self.snapshot is None and tracemalloc.get_traced_memory()[0] > self.peak / 2:
            self.snapshot = tracemalloc.take_snapshot()
        return self


def largest_allocations(
    world: World, operation: CorruptOperation, peak: int
) -> list[str]:
    """The source lines holding the most Python memory on the way to the peak.

    Args:
        world: The source tables and sidecar.
        operation: The operation to apply once more.
        peak: The peak it measured.

    Returns:
        Up to LARGEST_SHOWN lines, the largest first, each with its size;
        empty when half of `peak` is only ever held within one statement.
    """
    trace = HalfPeakSnapshot(peak)
    previous = sys.gettrace()
    sys.settrace(trace)
    try:
        measure_peak(world, operation)
    finally:
        sys.settrace(previous)
    if trace.snapshot is None:
        return []
    return [
        f"{stat.traceback}: {stat.size / 1024:.0f} KiB in {stat.count} blocks"
        for stat in trace.snapshot.statistics("lineno")[:LARGEST_SHOWN]
    ]


@dataclass(frozen=True)
class PeakReport:
    """What one operation's child process measured."""

    warm_up_defects: int
    small_peak: int
    large_peak: int
    units_selected: tuple[int, int]
    """Units the measured runs selected, on the small and the large world."""
    largest: list[str]
    """`largest_allocations` on the large world; empty within the bound."""


def print_peak_report(kind: str, small_path: str, large_path: str) -> None:
    """Measure one operation on both worlds and print its PeakReport as JSON.

    Runs in the operation's own process, so nothing else is traced.

    Args:
        kind: The operation's kind.
        small_path: The pickled SMALL_POPULATION working set.
        large_path: The pickled LARGE_POPULATION working set.
    """
    operation = OPERATIONS[kind]
    small, large = (
        pickle.loads(Path(path).read_bytes()) for path in (small_path, large_path)
    )
    warm_up_defects = warm_up((small, large), operation)
    small_peak, small_outcome = measure_peak(small, operation)
    large_peak, large_outcome = measure_peak(large, operation)
    within = large_peak < PEAK_RATIO_BOUND * small_peak
    report = PeakReport(
        warm_up_defects=warm_up_defects,
        small_peak=small_peak,
        large_peak=large_peak,
        units_selected=(small_outcome.units_selected, large_outcome.units_selected),
        largest=[] if within else largest_allocations(large, operation, large_peak),
    )
    print(json.dumps(asdict(report)))


def assert_peak_within_bound(kind: str, report: PeakReport) -> None:
    """Fail, naming both peaks and the largest lines, when the bound is broken."""
    small_peak, large_peak = report.small_peak, report.large_peak
    largest = "\n  ".join(report.largest)
    assert large_peak < PEAK_RATIO_BOUND * small_peak, (
        f"{kind}: peak {large_peak / 1024:.0f} KiB at {LARGE_POPULATION} rows is"
        f" {large_peak / small_peak:.2f} x the {small_peak / 1024:.0f} KiB at"
        f" {SMALL_POPULATION} (bound {PEAK_RATIO_BOUND:g}); largest lines at half"
        f" the peak:\n  {largest}"
    )


@pytest.fixture(scope="module")
def world_paths(tmp_path_factory: pytest.TempPathFactory) -> tuple[str, str]:
    """The SMALL_POPULATION and LARGE_POPULATION working sets, each pickled."""
    directory = tmp_path_factory.mktemp("worlds")
    paths = []
    for population in (SMALL_POPULATION, LARGE_POPULATION):
        emit_dir = directory / str(population)
        emit_dir.mkdir()
        path = directory / f"{population}.pickle"
        path.write_bytes(pickle.dumps(build_world(population, emit_dir), protocol=5))
        paths.append(str(path))
    return paths[0], paths[1]


@pytest.mark.parametrize(
    "kind", sorted(kind for kind in CORRUPTER_REGISTRY if kind != "schema_drift")
)
def test_operation_peak_does_not_scale_with_population(
    kind: str, world_paths: tuple[str, str]
) -> None:
    """The LARGE_POPULATION peak is under PEAK_RATIO_BOUND x the small one's."""
    # Act
    stdout, _ = run_child(_PEAK_PROGRAM, (_TESTS_DIR, kind, *world_paths), None)
    report = PeakReport(**json.loads(stdout))

    # Assert
    assert report.warm_up_defects >= 1, (
        f"{kind}: the warm-up declared no defect, so the defect path's one-time"
        " setup would land in a measured window"
    )
    assert list(report.units_selected) == [1, 1]
    assert_peak_within_bound(kind, report)


def test_a_broken_bound_reports_both_peaks_and_the_largest_lines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two equal small worlds under a bound no operation meets."""
    # Arrange
    (tmp_path / "emit").mkdir()
    world = tmp_path / "world.pickle"
    world.write_bytes(pickle.dumps(build_world(200, tmp_path / "emit")))
    monkeypatch.setattr(sys.modules[__name__], "PEAK_RATIO_BOUND", 0.1)

    # Act
    print_peak_report("drop_events", str(world), str(world))
    report = PeakReport(**json.loads(capsys.readouterr().out))
    with pytest.raises(AssertionError) as caught:
        assert_peak_within_bound("drop_events", report)

    # Assert
    message = str(caught.value)
    assert f"peak {report.large_peak / 1024:.0f} KiB" in message
    assert f"the {report.small_peak / 1024:.0f} KiB" in message
    assert report.largest and all(line in message for line in report.largest)
