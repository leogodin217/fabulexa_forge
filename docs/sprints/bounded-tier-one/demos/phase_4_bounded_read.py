#!/usr/bin/env python
"""
Demo: tier 1's bounded read.

Runs the scale test's two arms (claim 3: the synthetic kind at 1x and 4x the
tape) and prints each arm's tracemalloc peak and their ratio (about 1.0 with
the bounded read; about 4 before it). Then spies on Emit.query_batches for one
bounded events(S, E) on the golden scenario and prints the rows it saw, every
one in [S, E) (claim 4). Last, captures every golden case from the bounded
read and prints whether it equals the committed golden.

Sprint: bounded-tier-one
Phase: 4

Run from the worktree root:
    uv run python docs/sprints/bounded-tier-one/demos/phase_4_bounded_read.py
"""

from __future__ import annotations

import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "tests"))

from playback._golden_cases import (  # noqa: E402
    CASES,
    EVERY_ATOM,
    FIXTURES,
    GoldenCase,
    capture_case,
    files_digest,
    golden_files,
    golden_instants,
    open_case_playback,
)
from playback.test_bounded_read import (  # noqa: E402
    SPY_FIXTURES,
    bounded_pairs,
    measure_peak_ratio,
)

from fabulexa_forge.reader.emit import Emit  # noqa: E402

FOLD_SIM_TIME_INDEX = 1
"""A fold row's event_sim_time position (the folds' fixed prefix)."""


def print_peak_ratio() -> None:
    """Run the scale test's two arms and print their peaks and ratio."""
    with tempfile.TemporaryDirectory() as tmp:
        measured = measure_peak_ratio(Path(tmp))
    for scale, arm in (("1x", measured.one_x), ("4x", measured.four_x)):
        print(
            f"events(None, None) at {scale}: {arm.events} events, "
            f"tracemalloc peak {arm.peak_bytes / 2**20:.1f} MiB"
        )
    print(f"peak ratio 4x / 1x: {measured.ratio:.2f}")


def print_spied_rows() -> bool:
    """Spy one bounded events(S, E); True when every row read is in range."""
    fixture = SPY_FIXTURES[0]
    case = GoldenCase(fixture, EVERY_ATOM)
    start, end = bounded_pairs(golden_instants(fixture))[0]
    seen: list[tuple[object, ...]] = []
    query_batches = Emit.query_batches

    def spied_query_batches(
        self: Emit, sql: str, parameters: tuple[object, ...], batch_rows: int
    ) -> Iterator[list[tuple[object, ...]]]:
        for batch in query_batches(self, sql, parameters, batch_rows):
            seen.extend(batch)
            yield batch

    with tempfile.TemporaryDirectory() as tmp:
        emit_dir = fixture.build(Path(tmp) / fixture.name)
        Emit.query_batches = spied_query_batches  # type: ignore[method-assign]
        try:
            with open_case_playback(emit_dir, case) as (playback, _selection):
                events = list(playback.events(start, end))
        finally:
            Emit.query_batches = query_batches  # type: ignore[method-assign]
    times = [row[FOLD_SIM_TIME_INDEX] for row in seen]
    in_range = all(start <= time < end for time in times)  # type: ignore[operator]
    print(f"{case.case_id} events({start}, {end}): {len(events)} events")
    print(f"query_batches yielded {len(seen)} rows at sim times {sorted(set(times))}")
    print(f"every row in [{start}, {end}): {in_range}; first seq {events[0].seq}")
    return in_range and len(seen) == len(events)


def print_goldens() -> bool:
    """Print each golden case's equality; True when every case is equal."""
    all_equal = True
    with tempfile.TemporaryDirectory() as tmp:
        emit_dirs = {
            fixture.name: fixture.build(Path(tmp) / fixture.name)
            for fixture in FIXTURES
        }
        for case in CASES:
            equal = files_digest(
                capture_case(emit_dirs[case.fixture.name], case)
            ) == files_digest(golden_files(case))
            all_equal = all_equal and equal
            print(f"golden {case.case_id}: {'equal' if equal else 'DIFFERENT'}")
    return all_equal


def main() -> int:
    print_peak_ratio()
    if not print_spied_rows():
        print("FAIL: the bounded read saw a row outside [S, E)")
        return 1
    if not print_goldens():
        print("FAIL: the bounded read differs from a golden")
        return 1
    print("SUCCESS: bounded peak, in-range reads, every golden equal")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
