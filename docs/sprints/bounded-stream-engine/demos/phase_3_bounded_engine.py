#!/usr/bin/env python
"""
Demo: the engine's batched, merged, selected and bounded live phase.

Builds the plant world emit (the golden scenario emit) and shows:

  1. every golden scenario's stdout (both formats) and the seek answer at
     `_BATCH_ROWS` 1 and at the default, each sha256 beside its golden's;
  2. the EXPLAIN of one stream query, with its single ORDER_BY operator;
  3. opening a stream head over a config with `where` under a counting
     wrapper: zero statements run against run.duckdb;
  4. a bounded `events(start, end)`: the fold rows read in batches after the
     batch holding the first row at or past `end` (none), and the events
     equal to the whole-tape slice.

Sprint: bounded-stream-engine
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/bounded-stream-engine/demos/phase_3_bounded_engine.py
"""

from __future__ import annotations

import hashlib
import re
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, cast

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.notices import discard_notice_sink  # noqa: E402

from exporters.streaming._golden_scenarios import (  # noqa: E402
    FORMATS,
    SCENARIOS,
    SEEK_AT,
    SEEK_GOLDEN,
    SEEK_SCENARIO,
    build_golden_emit,
    capture_seek,
    capture_stdout,
    scenario_config,
    stdout_golden,
)
from fabulexa_forge.exporters.streaming import engine  # noqa: E402
from fabulexa_forge.playback.stream import open_stream_playback  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

if TYPE_CHECKING:
    from fabulexa_forge.exporters.streaming.types import StreamEvent
    from fabulexa_forge.playback.stream import StreamPlayback
    from fabulexa_forge.reader.emit import Emit

_SECOND = 1_000_000_000
BOUNDED_START = 10 * _SECOND
BOUNDED_END = 40 * _SECOND


class CountingEmit:
    """Delegates to an open emit, recording every statement it runs and,
    per batched answer, whether a batch was read after the batch holding
    the first row at or past `end`."""

    def __init__(self, emit: Emit, end: int | None) -> None:
        self._emit = emit
        self._end = end
        self.statements: list[tuple[str, str]] = []
        self.rows_after_end = 0

    def __getattr__(self, name: str) -> object:
        return getattr(self._emit, name)

    def query(self, sql: str, parameters: tuple[object, ...]) -> object:
        self.statements.append(("query", sql))
        return self._emit.query(sql, parameters)

    def query_arrow(self, sql: str, parameters: tuple[object, ...]) -> object:
        self.statements.append(("query_arrow", sql))
        return self._emit.query_arrow(sql, parameters)

    def query_batches(
        self, sql: str, parameters: tuple[object, ...], batch_rows: int
    ) -> Iterator[list[tuple[object, ...]]]:
        self.statements.append(("query_batches", sql))
        return self._count(self._emit.query_batches(sql, parameters, batch_rows))

    def _count(
        self, batches: Iterator[list[tuple[object, ...]]]
    ) -> Iterator[list[tuple[object, ...]]]:
        past_end = False
        for batch in batches:
            if past_end:
                self.rows_after_end += len(batch)
            if self._end is not None and any(
                cast(int, row[1]) >= self._end for row in batch
            ):
                past_end = True
            yield batch


def digest(data: bytes) -> str:
    """The sha256 prefix the demo prints."""
    return hashlib.sha256(data).hexdigest()[:16]


def goldens_at(batch_rows: int, emit_dir: Path) -> bool:
    """Run every scenario at `batch_rows`; True when every run equals its golden."""
    engine._BATCH_ROWS = batch_rows
    all_equal = True
    print(f"\n_BATCH_ROWS = {batch_rows}")
    runs = [
        (
            f"{scenario} ({fmt})",
            capture_stdout(emit_dir, scenario_config(scenario), fmt),
            stdout_golden(scenario, fmt).read_bytes(),
        )
        for scenario in SCENARIOS
        for fmt in FORMATS
    ]
    runs.append(
        (
            f"{SEEK_SCENARIO} seek",
            capture_seek(emit_dir, scenario_config(SEEK_SCENARIO), SEEK_AT),
            SEEK_GOLDEN.read_bytes(),
        )
    )
    for label, actual, golden in runs:
        equal = actual == golden
        all_equal &= equal
        print(
            f"  {label:<28} engine {digest(actual)}  golden {digest(golden)}"
            f"  {'EQUAL' if equal else 'DIFFERS'}"
        )
    return all_equal


def head_over(counting: CountingEmit, scenario: str) -> StreamPlayback:
    """Open a stream head over the counting wrapper."""
    return open_stream_playback(
        cast("Emit", counting), scenario_config(scenario), None, discard_notice_sink
    )


def main() -> int:
    """Run the four demonstrations."""
    default_batch_rows = engine._BATCH_ROWS
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        emit_dir = build_golden_emit(Path(tmp) / "plant")

        print("1. Goldens at _BATCH_ROWS 1 and the default")
        ok &= goldens_at(1, emit_dir)
        ok &= goldens_at(default_batch_rows, emit_dir)
        engine._BATCH_ROWS = default_batch_rows

        with open_emit(emit_dir) as emit:
            print("\n2. EXPLAIN of one stream query (kind_where: sensors.north)")
            counting = CountingEmit(emit, None)
            head = head_over(counting, "kind_where")
            events = head.events(None, None)
            list(events)
            stream_sql = next(
                sql for op, sql in counting.statements if op == "query_batches"
            )
            plan = "\n".join(
                str(row[1]) for row in emit.query(f"EXPLAIN {stream_sql}", ())
            )
            operators = re.findall(r"│\s*([A-Z][A-Z_]+)\s*│", plan)
            print("plan operators, root first: " + " > ".join(operators))
            order_bys = operators.count("ORDER_BY")
            print(f"ORDER_BY operators: {order_bys}")
            ok &= order_bys == 1

            print("\n3. Opening a head with `where` under a counting wrapper")
            counting = CountingEmit(emit, None)
            head_over(counting, "kind_where")
            print(f"statements run at open: {len(counting.statements)}")
            ok &= not counting.statements

            print(
                f"\n4. Bounded events({BOUNDED_START}, {BOUNDED_END}) at _BATCH_ROWS 1"
            )
            engine._BATCH_ROWS = 1
            whole: list[StreamEvent] = list(
                head_over(CountingEmit(emit, None), "state_changes").events(None, None)
            )
            counting = CountingEmit(emit, BOUNDED_END)
            bounded: list[StreamEvent] = list(
                head_over(counting, "state_changes").events(BOUNDED_START, BOUNDED_END)
            )
            engine._BATCH_ROWS = default_batch_rows
            expected = [
                e for e in whole if BOUNDED_START <= e.event_sim_time < BOUNDED_END
            ]
            print(
                f"events: {len(bounded)} (whole-tape slice: {len(expected)}),"
                f" first seq {bounded[0].seq}"
            )
            after_end = counting.rows_after_end
            print(f"fold rows read after the batch holding `end`: {after_end}")
            ok &= bounded == expected and counting.rows_after_end == 0

    if not ok:
        print("FAILURE: a check above did not hold")
        return 1
    print(
        "\nSUCCESS: goldens byte-identical at both batch sizes, one ORDER_BY,"
        " a sidecar-only open, and a bounded ask that stops at `end`"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
