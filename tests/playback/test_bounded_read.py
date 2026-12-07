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

The read's cursor discipline, through the same spies: `events(T, T)` runs no
statement; an atom with no rows in range contributes nothing and its cursor is
released at the first pull; closing a generator closes every answer it holds
(the spies hold them all, so none is freed instead) and collecting one releases
them; and answers outstanding together on one emit (two `events` generators,
`seek`'s two halves) advance independently.
"""

from __future__ import annotations

import gc
import json
import subprocess
import sys
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from functools import partialmethod
from itertools import islice
from pathlib import Path
from typing import TYPE_CHECKING, cast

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
from fabulexa_forge.playback import events as playback_events
from fabulexa_forge.reader.emit import Emit

from ._golden_cases import (
    EVERY_ATOM,
    FIXTURES,
    INSTANCE_RESTRICTED,
    GoldenCase,
    GoldenFixture,
    golden_event_lines,
    golden_instants,
    line_sim_time,
    open_case_playback,
    snapshot_files,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterator, Sequence

    from fabulexa_forge.playback import PlaybackEvent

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
class BatchAnswer:
    """One `Emit.query_batches` answer the spy saw pulled: its batches read and
    whether it was released (exhausted, closed or collected)."""

    batches: int = 0
    released: bool = False


@dataclass
class ReadSpy:
    """What the spies saw: every row `Emit.query_batches` yielded, every
    batched answer pulled, and every statement `Emit.query` ran. It holds every
    answer `Emit.query_batches` returned, so no answer is released by being
    freed while the spy lives: only an explicit close (or exhaustion) is."""

    batch_rows: list[tuple[object, ...]] = field(default_factory=list)
    answers: list[BatchAnswer] = field(default_factory=list)
    query_statements: list[str] = field(default_factory=list)
    held: list[Iterator[list[tuple[object, ...]]]] = field(default_factory=list)

    def open_answers(self) -> list[BatchAnswer]:
        """The pulled answers not yet released: their cursors are open."""
        return [answer for answer in self.answers if not answer.released]

    def clear(self) -> None:
        """Forget everything seen so far."""
        self.batch_rows.clear()
        self.answers.clear()
        self.query_statements.clear()
        self.held.clear()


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


def spied_query(
    self: Emit,
    spy: ReadSpy,
    query: Callable[[Emit, str, tuple[object, ...]], list[tuple[object, ...]]],
    sql: str,
    parameters: tuple[object, ...],
) -> list[tuple[object, ...]]:
    """`Emit.query`, recording the statement."""
    spy.query_statements.append(sql)
    return query(self, sql, parameters)


def spied_query_batches(
    self: Emit,
    spy: ReadSpy,
    query_batches: Callable[
        [Emit, str, tuple[object, ...], int], Iterator[list[tuple[object, ...]]]
    ],
    sql: str,
    parameters: tuple[object, ...],
    batch_rows: int,
) -> Iterator[list[tuple[object, ...]]]:
    """`Emit.query_batches`, returning a spied answer the spy holds."""
    answer = spied_answer(
        spy,
        cast(
            "Generator[list[tuple[object, ...]], None, None]",
            query_batches(self, sql, parameters, batch_rows),
        ),
    )
    spy.held.append(answer)
    return answer


def spied_answer(
    spy: ReadSpy, batches: Generator[list[tuple[object, ...]], None, None]
) -> Generator[list[tuple[object, ...]], None, None]:
    """One `Emit.query_batches` answer, recording its pull, its rows, and its
    release; releasing this answer closes the reader's (its cursor)."""
    answer = BatchAnswer()
    spy.answers.append(answer)
    try:
        for batch in batches:
            answer.batches += 1
            spy.batch_rows.extend(batch)
            yield batch
    finally:
        batches.close()
        answer.released = True


@pytest.fixture
def read_spy(monkeypatch: pytest.MonkeyPatch) -> ReadSpy:
    """Spy on Emit.query and Emit.query_batches, passing every answer through."""
    spy = ReadSpy()
    monkeypatch.setattr(Emit, "query", partialmethod(spied_query, spy, Emit.query))
    monkeypatch.setattr(
        Emit,
        "query_batches",
        partialmethod(spied_query_batches, spy, Emit.query_batches),
    )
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
                read_spy.clear()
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


GOLDEN_SCENARIO = SPY_FIXTURES[0]
"""The golden scenario: the cursor-discipline tests' emit."""


def atom_label(atom: dict[str, object]) -> str:
    """An atom's fields as one comparable string."""
    return json.dumps(atom, sort_keys=True)


def atoms_by_instant(lines: list[str]) -> dict[int, set[str]]:
    """Each event instant of a rendered full play and the atoms with an event
    at it."""
    atoms: dict[int, set[str]] = {}
    for line in lines:
        atoms.setdefault(line_sim_time(line), set()).add(
            atom_label(json.loads(line)["atom"])
        )
    return atoms


def event_atom_label(event: PlaybackEvent) -> str:
    """The event's atom as `atom_label` renders it."""
    return atom_label(asdict(event.atom))


def drain_interleaved(
    streams: Sequence[Iterator[PlaybackEvent]],
) -> list[list[PlaybackEvent]]:
    """Pull the streams in turns, the i-th taking i + 1 events per turn, until
    every one is exhausted; each stream's events in pull order."""
    drained: list[list[PlaybackEvent]] = [[] for _stream in streams]
    live = list(range(len(streams)))
    while live:
        for index in tuple(live):
            taken = list(islice(streams[index], index + 1))
            drained[index].extend(taken)
            if len(taken) < index + 1:
                live.remove(index)
    return drained


def test_equal_bounds_run_no_statement(
    golden_emit_dirs: dict[str, Path], read_spy: ReadSpy
) -> None:
    """events(T, T) is empty and runs no statement, at every event instant."""
    case = GoldenCase(GOLDEN_SCENARIO, EVERY_ATOM)
    with open_case_playback(golden_emit_dirs[GOLDEN_SCENARIO.name], case) as (
        playback,
        _selection,
    ):
        for at in (0, *golden_instants(GOLDEN_SCENARIO)):
            assert list(playback.events(at, at)) == [], f"events({at}, {at})"

    assert read_spy.query_statements == []
    assert read_spy.answers == []


def test_atom_without_rows_in_range_is_released_at_first_pull(
    golden_emit_dirs: dict[str, Path], read_spy: ReadSpy
) -> None:
    """An atom with no row in [T, T + 1) yields nothing, and its cursor is
    released by the first pull while every other atom's stays open."""
    case = GoldenCase(GOLDEN_SCENARIO, EVERY_ATOM)
    at_instant = atoms_by_instant(golden_event_lines(case))
    with open_case_playback(golden_emit_dirs[GOLDEN_SCENARIO.name], case) as (
        playback,
        selection,
    ):
        selected = len(selection.records) + len(selection.memberships)
        at, present = next(
            (at, atoms)
            for at, atoms in sorted(at_instant.items())
            if len(atoms) < selected
        )
        events = playback.events(at, at + 1)
        first = next(events)

        assert len(read_spy.answers) == selected
        released = [answer for answer in read_spy.answers if answer.released]
        assert len(released) == selected - len(present)
        assert all(answer.batches == 0 for answer in released)
        assert all(answer.batches == 1 for answer in read_spy.open_answers())
        assert {event_atom_label(event) for event in (first, *events)} == present
        assert read_spy.open_answers() == []


def test_closed_generator_releases_its_cursors(
    golden_emit_dirs: dict[str, Path],
    read_spy: ReadSpy,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A generator closed before exhaustion closes every answer it opened,
    explicitly: the spy holds every answer and every per-atom row stream, so
    none is released by being freed."""
    atom_streams: list[Iterator[object]] = []
    iter_atom_event_rows = cast(
        "Callable[..., Iterator[object]]", playback_events._iter_atom_event_rows
    )

    def held_atom_event_rows(*args: object) -> Iterator[object]:
        stream = iter_atom_event_rows(*args)
        atom_streams.append(stream)
        return stream

    monkeypatch.setattr(playback_events, "_iter_atom_event_rows", held_atom_event_rows)
    case = GoldenCase(GOLDEN_SCENARIO, EVERY_ATOM)
    with open_case_playback(golden_emit_dirs[GOLDEN_SCENARIO.name], case) as (
        playback,
        _selection,
    ):
        events = cast(
            "Generator[PlaybackEvent, None, None]", playback.events(None, None)
        )
        next(events)
        assert read_spy.open_answers()

        events.close()

        assert atom_streams
        assert len(read_spy.held) == len(read_spy.answers) == len(atom_streams)
        assert read_spy.open_answers() == []


def test_collected_generator_releases_its_cursors(
    golden_emit_dirs: dict[str, Path], read_spy: ReadSpy
) -> None:
    """A generator collected before exhaustion releases every cursor it
    opened."""
    case = GoldenCase(GOLDEN_SCENARIO, EVERY_ATOM)
    with open_case_playback(golden_emit_dirs[GOLDEN_SCENARIO.name], case) as (
        playback,
        _selection,
    ):
        events = cast(
            "Generator[PlaybackEvent, None, None]", playback.events(None, None)
        )
        next(events)
        assert read_spy.open_answers()

        del events
        gc.collect()

        assert read_spy.answers
        assert read_spy.open_answers() == []


@pytest.mark.parametrize("fixture", SPY_FIXTURES, ids=lambda fixture: fixture.name)
def test_outstanding_answers_advance_independently(
    golden_emit_dirs: dict[str, Path],
    read_spy: ReadSpy,
    monkeypatch: pytest.MonkeyPatch,
    fixture: GoldenFixture,
) -> None:
    """Two events generators and seek's two halves, outstanding together on
    one emit at one row per batch, pulled interleaved, answer as each does
    alone."""
    monkeypatch.setattr(playback_events, "_BATCH_ROWS", 1)
    case = GoldenCase(fixture, EVERY_ATOM)
    instants = golden_instants(fixture)
    start, at = instants[len(instants) // 4], instants[len(instants) // 2]
    with open_case_playback(golden_emit_dirs[fixture.name], case) as (
        playback,
        selection,
    ):
        position = playback.seek(at)
        streams = (
            playback.events(None, None),
            playback.events(start, None),
            position.events(),
        )
        heads = [list(islice(stream, 1)) for stream in streams]
        assert len(read_spy.open_answers()) > len(selection.records) + len(
            selection.memberships
        )
        tables = snapshot_files(position.snapshot(), selection)
        interleaved = [
            head + rest
            for head, rest in zip(heads, drain_interleaved(streams), strict=True)
        ]

        assert interleaved == [
            list(playback.events(None, None)),
            list(playback.events(start, None)),
            list(playback.seek(at).events()),
        ]
        assert tables == snapshot_files(playback.snapshot(at), selection)


if __name__ == "__main__":
    arm_dest, arm_scale = Path(sys.argv[1]), int(sys.argv[2])
    print(json.dumps(asdict(consume_events(write_scaled_emit(arm_dest, arm_scale)))))
