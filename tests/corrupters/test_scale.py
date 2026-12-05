"""The ratio test: a corrupt run's cost does not grow with the drawn count.

`drop_events` on a 50,000-row `history` at `count: 10` and at `count: 1000`,
each arm a `corrupt_emit` run in its own subprocess. The large arm runs under a
timeout of `RATIO_BOUND` times the small arm's wall time and passes when it
finishes within it; a run whose cost grows with the drawn count times out in
seconds instead of running for minutes.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from typing import TYPE_CHECKING

from _support.emit_rows import history_row, structural_row
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column, write_emit

if TYPE_CHECKING:
    from pathlib import Path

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
