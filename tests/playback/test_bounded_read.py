"""Tier 1's bounded read: the scale and read-spy tests (claims 3 and 4).

Claim 3: the Python-side peak (tracemalloc) of consuming `events(None, None)`
on a synthetic kind (120 records, 20 tracked properties) at 4x the tape is at
most 1.5x the peak at 1x. Each arm builds its emit and plays it in its own
subprocess under `timeout 300` (sprint decision 5): tracemalloc's peak is per
process, and a slow arm fails fast. The two arms run side by side.

Claim 4: a bounded `events(S, E)` reads no fold row outside `[S, E)` into
Python. A spy on `Emit.query_batches` records every row it yields and a spy on
`Emit.query` every statement; every row is in range, the batches carry every
event yielded, and every `Emit.query` statement is a one-row aggregate (the
per-atom `seq` count, or the repeat check).
"""

from __future__ import annotations

import json
import subprocess
import sys
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.emit_rows import history_row
from derivations._fold_emits import fold_type, record_row, tracked, write_fold_emit

from fabulexa_forge.playback import (
    PlaybackSelection,
    RecordAtomSelection,
    open_emit,
    open_playback,
    resolve_effective_anchor,
)
from fabulexa_forge.reader.emit import Emit

from ._golden_cases import (
    EVERY_ATOM,
    FIXTURES,
    INSTANCE_RESTRICTED,
    GoldenCase,
    golden_instants,
    open_case_playback,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

TESTS_DIR = Path(__file__).resolve().parents[1]
"""The test tree's root: the arm subprocess's working directory, so it imports
this module as `playback.test_bounded_read`."""

SCALED_KIND = "host"
"""The synthetic kind's name."""

SCALED_RECORDS = 120
SCALED_PROPERTIES = tuple(f"p{index:02d}" for index in range(20))
"""The synthetic kind's 20 tracked properties."""

CHANGES_PER_RECORD = 250
"""Each record's changes at 1x: 120 creations plus 30,000 changes make the
probe's 30,120 events, and 4x makes its 120,120."""

BATCH_ROWS = 8192
"""The stream engine's batch: the 1x tape must exceed a few of them for the
ratio to separate."""

PEAK_RATIO_LIMIT = 1.5
ARM_TIMEOUT_SECONDS = 300
_FOLD_SIM_TIME_INDEX = 1
"""A fold row's event_sim_time position: the folds' fixed prefix is
(record_id, event_sim_time, event_class, op)."""


@dataclass(frozen=True)
class ArmResult:
    """One claim-3 arm: the events consumed and tracemalloc's peak (bytes)."""

    events: int
    peak_bytes: int


@dataclass(frozen=True)
class PeakRatio:
    """Both claim-3 arms and the 4x peak over the 1x peak."""

    one_x: ArmResult
    four_x: ArmResult

    @property
    def ratio(self) -> float:
        """The 4x arm's peak over the 1x arm's."""
        return self.four_x.peak_bytes / self.one_x.peak_bytes


def write_scaled_emit(dest: Path, scale: int) -> Path:
    """Write the probe's synthetic kind at `scale` times its 1x tape into dest.

    120 records created at 0, each with every property's genesis at 0, then
    `CHANGES_PER_RECORD * scale` changes at instants 1, 2, ..., each changing
    one property (round robin) to a value its predecessor never held: one 'u'
    event per change, no deactivation.
    """
    changes = CHANGES_PER_RECORD * scale
    record_rows: list[dict[str, object]] = []
    history: list[dict[str, object]] = []
    for index in range(SCALED_RECORDS):
        record_id = f"r{index:04d}"
        current = dict.fromkeys(SCALED_PROPERTIES, "v0")
        history.extend(
            history_row(SCALED_KIND, record_id, name, 0, "v0")
            for name in SCALED_PROPERTIES
        )
        for change in range(1, changes + 1):
            name = SCALED_PROPERTIES[change % len(SCALED_PROPERTIES)]
            current[name] = f"v{change}"
            history.append(
                history_row(SCALED_KIND, record_id, name, change, f"v{change}")
            )
        record_rows.append(
            record_row(
                record_id,
                created=0,
                last_mutation=changes,
                record_index=index,
                props=current,
            )
        )
    decl = fold_type(SCALED_KIND, [tracked(name) for name in SCALED_PROPERTIES])
    return write_fold_emit(dest, decl, record_rows, history)


def consume_events(emit_dir: Path) -> ArmResult:
    """Consume the synthetic kind's `events(None, None)` under tracemalloc.

    Tracing starts once the emit is open, so the peak is the head's and the
    play's alone.
    """
    selection = PlaybackSelection(
        records=(
            RecordAtomSelection(kind=SCALED_KIND, properties=None, record_ids=None),
        ),
        memberships=(),
    )
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        tracemalloc.start()
        try:
            playback = open_playback(emit, selection, anchor)
            events = sum(1 for _event in playback.events(None, None))
            _current, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
    return ArmResult(events=events, peak_bytes=peak)


def run_arm(dest: Path, scale: int) -> ArmResult:
    """One arm in a subprocess under `timeout 300`: write the scaled emit into
    dest, then `consume_events` over it."""
    dest.mkdir(parents=True)
    completed = subprocess.run(
        [
            "timeout",
            str(ARM_TIMEOUT_SECONDS),
            sys.executable,
            "-m",
            "playback.test_bounded_read",
            str(dest),
            str(scale),
        ],
        cwd=TESTS_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, (
        f"the {scale}x arm exited {completed.returncode}:\n{completed.stderr}"
    )
    return ArmResult(**json.loads(completed.stdout))


def measure_peak_ratio(dest: Path) -> PeakRatio:
    """Run the 1x and 4x arms side by side, each building its emit under dest."""
    with ThreadPoolExecutor(max_workers=2) as pool:
        one_x = pool.submit(run_arm, dest / "scaled_1x", 1)
        four_x = pool.submit(run_arm, dest / "scaled_4x", 4)
        return PeakRatio(one_x=one_x.result(), four_x=four_x.result())


def test_events_peak_is_bounded_in_the_tape(tmp_path: Path) -> None:
    """Quadrupling the tape leaves events(None, None)'s Python peak within 1.5x."""
    measured = measure_peak_ratio(tmp_path)

    assert measured.one_x.events > 3 * BATCH_ROWS
    assert measured.four_x.events > 3.5 * measured.one_x.events
    assert measured.ratio <= PEAK_RATIO_LIMIT, (
        f"peak {measured.four_x.peak_bytes} B at 4x over "
        f"{measured.one_x.peak_bytes} B at 1x: ratio {measured.ratio:.2f}"
    )


@dataclass
class ReadSpy:
    """What the spies saw: every row `Emit.query_batches` yielded and every
    statement `Emit.query` ran."""

    batch_rows: list[tuple[object, ...]]
    query_statements: list[str]


_AGGREGATES = frozenset(
    name
    for (name,) in duckdb.sql(
        "SELECT DISTINCT function_name FROM duckdb_functions() "
        "WHERE function_type = 'aggregate'"
    ).fetchall()
)
"""DuckDB's aggregate function names, from its own catalog."""


def _is_aggregate_expression(expression: dict[str, object]) -> bool:
    """An aggregate call, or a scalar expression over aggregates and constants."""
    if expression["class"] == "CONSTANT":
        return True
    if expression["class"] == "FUNCTION" and expression["function_name"] in _AGGREGATES:
        return True
    children = expression.get("children", [])
    assert isinstance(children, list)
    return bool(children) and all(_is_aggregate_expression(child) for child in children)


def is_aggregate_statement(sql: str) -> bool:
    """One SELECT, ungrouped and unmodified, every column an aggregate: its
    answer is one row whatever the rows it reads."""
    parsed = json.loads(
        duckdb.execute("SELECT json_serialize_sql(?)", [sql]).fetchone()[0]  # type: ignore[index]
    )
    if parsed["error"] or len(parsed["statements"]) != 1:
        return False
    node = parsed["statements"][0]["node"]
    return (
        node["type"] == "SELECT_NODE"
        and not node["group_expressions"]
        and not node["modifiers"]
        and all(_is_aggregate_expression(column) for column in node["select_list"])
    )


@pytest.fixture
def read_spy(monkeypatch: pytest.MonkeyPatch) -> ReadSpy:
    """Spy on Emit.query and Emit.query_batches, passing every answer through."""
    spy = ReadSpy(batch_rows=[], query_statements=[])
    query = Emit.query
    query_batches = Emit.query_batches

    def spied_query(
        self: Emit, sql: str, parameters: tuple[object, ...]
    ) -> list[tuple[object, ...]]:
        spy.query_statements.append(sql)
        return query(self, sql, parameters)

    def spied_query_batches(
        self: Emit, sql: str, parameters: tuple[object, ...], batch_rows: int
    ) -> Iterator[list[tuple[object, ...]]]:
        for batch in query_batches(self, sql, parameters, batch_rows):
            spy.batch_rows.extend(batch)
            yield batch

    monkeypatch.setattr(Emit, "query", spied_query)
    monkeypatch.setattr(Emit, "query_batches", spied_query_batches)
    return spy


def bounded_pairs(instants: tuple[int, ...]) -> tuple[tuple[int, int], ...]:
    """Three (S, E) over interior event instants, each leaving rows on both
    sides: the middle half, the first half and the second half of the tape."""
    count = len(instants)
    return (
        (instants[count // 4], instants[3 * count // 4]),
        (instants[1], instants[count // 2]),
        (instants[count // 2], instants[-1]),
    )


SPY_FIXTURES = tuple(
    fixture for fixture in FIXTURES if fixture.name in ("golden_scenario", "spanning")
)
"""The golden scenario and the spanning fixture."""


@pytest.fixture(scope="module")
def golden_emit_dirs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """`SPY_FIXTURES`' emits, built once for the module, by fixture name."""
    return {
        fixture.name: fixture.build(tmp_path_factory.mktemp(fixture.name))
        for fixture in SPY_FIXTURES
    }


def test_bounded_events_read_only_in_range_rows(
    golden_emit_dirs: dict[str, Path], read_spy: ReadSpy
) -> None:
    """events(S, E) reads only rows in [S, E) and runs only aggregates via query."""
    for fixture in SPY_FIXTURES:
        for selection_name in (EVERY_ATOM, INSTANCE_RESTRICTED):
            case = GoldenCase(fixture, selection_name)
            for start, end in bounded_pairs(golden_instants(fixture)):
                read_spy.batch_rows.clear()
                read_spy.query_statements.clear()
                with open_case_playback(golden_emit_dirs[fixture.name], case) as (
                    playback,
                    _selection,
                ):
                    events = list(playback.events(start, end))
                label = f"{case.case_id} events({start}, {end})"

                assert events, label
                non_aggregates = [
                    sql
                    for sql in read_spy.query_statements
                    if not is_aggregate_statement(sql)
                ]
                assert not non_aggregates, (
                    f"{label}: Emit.query ran {len(non_aggregates)} non-aggregate "
                    f"statement(s), the first:\n{non_aggregates[0]}"
                )
                out_of_range = [
                    row
                    for row in read_spy.batch_rows
                    if not start <= row[_FOLD_SIM_TIME_INDEX] < end  # type: ignore[operator]
                ]
                assert not out_of_range, (
                    f"{label}: {len(out_of_range)} row(s) read outside [S, E)"
                )
                assert len(read_spy.batch_rows) == len(events), (
                    f"{label}: query_batches yielded {len(read_spy.batch_rows)} "
                    f"row(s) for {len(events)} event(s)"
                )


if __name__ == "__main__":
    arm_dest, arm_scale = Path(sys.argv[1]), int(sys.argv[2])
    print(json.dumps(asdict(consume_events(write_scaled_emit(arm_dest, arm_scale)))))
