#!/usr/bin/env python
"""
Demo: drop_events' cost does not grow with its defect count.

Builds the ratio test's emit (`tests/corrupters/test_scale.py`: one tracked kind,
a 50,000-row `history`) and runs its two arms in-process: the embedded config --
`drop_events` on `history` -- at `count: 10` and at `count: 1000`, each through
`corrupt_emit`. Counts every statement the run issues on its working connection
and prints, per arm, the wall time, the statement count and the defect count.
The impact predicates are answered by the set-based mirrors, one statement set
per operation, so both arms issue the same number of statements and the
1,000-defect arm takes well under 4 times the 10-defect arm's wall time.

Sprint: corrupt-at-scale
Phase: 4

Run from the worktree root:
    uv run python docs/sprints/corrupt-at-scale/demos/phase_4_history_mirrors.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING
from unittest import mock

sys.path.insert(0, str(Path.cwd() / "tests"))

from corrupters.test_scale import (  # noqa: E402
    LARGE_COUNT,
    RATIO_BOUND,
    SMALL_COUNT,
    build_scale_emit,
)

from fabulexa_forge.config.loader import load_corrupt_config  # noqa: E402
from fabulexa_forge.corrupters.engine import corrupt_emit  # noqa: E402
from fabulexa_forge.reader.emit import configured_connection, open_emit  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Iterator

    import duckdb

SAMPLE_CONFIG = """
seed: 7
operations:
  - kind: drop_events
    target:
      table: history
    amount: {{count: {count}}}
"""


class CountingConnection:
    """Delegates to a DuckDB connection, counting its `execute` calls."""

    def __init__(self, connection: "duckdb.DuckDBPyConnection") -> None:
        self._connection = connection
        self.statements = 0

    def execute(self, *args: object) -> object:
        self.statements += 1
        return self._connection.execute(*args)

    def __getattr__(self, name: str) -> object:
        return getattr(self._connection, name)


def run_arm(emit_dir: Path, scratch: Path, count: int) -> tuple[float, int, int]:
    """One arm: corrupt the emit at `count`, returning the wall time, the
    working connection's statement count and the declared defect count."""
    config_path = scratch / f"corrupt-{count}.yaml"
    config_path.write_text(SAMPLE_CONFIG.format(count=count), encoding="utf-8")
    config = load_corrupt_config(config_path)
    out_dir = scratch / f"out-{count}"
    working: list[CountingConnection] = []

    @contextmanager
    def counting_connect(path: str) -> "Iterator[CountingConnection]":
        with configured_connection(path) as real:
            connection = CountingConnection(real)
            working.append(connection)
            yield connection

    with (
        mock.patch(
            "fabulexa_forge.corrupters.state.configured_connection", counting_connect
        ),
        open_emit(emit_dir) as emit,
    ):
        start = time.perf_counter()
        corrupt_emit(emit, config, out_dir)
        wall = time.perf_counter() - start
    defects = json.loads((out_dir / "defects.json").read_text(encoding="utf-8"))
    return wall, working[0].statements, len(defects["defects"])


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        emit_dir = scratch / "emit"
        build_scale_emit(emit_dir)
        (scratch / "warm").mkdir()
        run_arm(emit_dir, scratch / "warm", SMALL_COUNT)
        results = {}
        for count in (SMALL_COUNT, LARGE_COUNT):
            results[count] = run_arm(emit_dir, scratch, count)
            wall, statements, defects = results[count]
            print(
                f"count {count}: {wall:.2f} s, {statements} statements on the"
                f" working connection, {defects} defects"
            )

    small_wall, small_statements, _ = results[SMALL_COUNT]
    large_wall, large_statements, large_defects = results[LARGE_COUNT]
    ratio = large_wall / small_wall
    print(f"wall-time ratio {ratio:.2f} (bound {RATIO_BOUND:g})")
    if small_statements != large_statements:
        print("FAIL: the arms issue different statement counts")
        return 1
    if large_defects != LARGE_COUNT:
        print(f"FAIL: {large_defects} defects declared, expected {LARGE_COUNT}")
        return 1
    if ratio >= RATIO_BOUND:
        print(f"FAIL: ratio at or over {RATIO_BOUND:g}")
        return 1
    print(
        f"SUCCESS: equal statement counts ({large_statements}),"
        f" ratio {ratio:.2f} under {RATIO_BOUND:g}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
