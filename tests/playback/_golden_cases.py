"""The tier-1 golden cases: three conformant emits, three selections each, and
the canonical renderings their goldens are stored in.

A case is one (fixture, selection). Its golden directory
(`golden/<fixture>/<selection>/`) holds the full play `events(None, None)` as
`events.jsonl` (one `PlaybackEvent` per line, every field, `atom` as its
dataclass fields) and `snapshot(T)`'s tables at the fixture's snapshot
instants, one file per table (`snapshot.<T>.record.<kind>.jsonl`,
`snapshot.<T>.membership.<owner>.<property>.jsonl`): a header line of column
names and Arrow types, then one row per line in the table's own row order.

Every bounded answer derives from the full play (sprint decision 1):
`events(S, E)` is the full play filtered to `S <= event_sim_time < E` with
`seq` kept, and `seek(T).events()` is the full play after `T`.

Rendering is canonical: compact separators, keys in the dataclass's field
order and an after-image's keys in the order the code emits them (the
after-image's column order is contract, so sorting would hide a change to it),
ints and strings as JSON ints and strings, a trailing newline per line.
"""

from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import TYPE_CHECKING

from _support.notices import discard_notice_sink
from _support.spanning import write_spanning
from recipes._recipe_fixture import build_recipe_emit

from exporters.streaming._helpers import HOLDERS
from fabulexa_forge.playback import (
    MembershipAtom,
    MembershipAtomSelection,
    PlaybackSelection,
    RecordAtom,
    RecordAtomSelection,
    open_emit,
    open_playback,
    resolve_effective_anchor,
)

from ._scenario import build_full_scenario

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping

    import pyarrow

    from fabulexa_forge.playback import Playback, PlaybackEvent, PlaybackSnapshot
    from fabulexa_forge.reader.sidecar import Sidecar

_Row = dict[str, object]
_Key = str | tuple[str, str | None]
_State = dict[RecordAtom | MembershipAtom, dict[_Key, _Row]]

_RECORD_LIFECYCLE = frozenset({"created_sim_time", "active", "deactivated_at"})
_MEMBERSHIP_LIFECYCLE = frozenset({"joined_sim_time"})

DEACTIVATED_TRACKED_CELL = ("records__room", "p1", "prop__status")
"""(table, record_id, column) of the golden scenario's room p1, deactivated
at 25, and its tracked `status` cell (`checked-in`, its series' last value):
a corrupted cell there reconciles a deactivated row."""

GOLDEN_DIR = Path(__file__).parent / "golden"
"""The committed golden tree, one directory per case."""

EVENTS_FILE = "events.jsonl"
"""The full play's file name inside a case directory."""

EVERY_ATOM = "every_atom"
ONE_KIND = "one_kind"
INSTANCE_RESTRICTED = "instance_restricted"
SELECTION_NAMES = (EVERY_ATOM, ONE_KIND, INSTANCE_RESTRICTED)
"""Each fixture's selections, by golden directory name."""


def _build_golden_scenario(dest: Path) -> Path:
    """Build the recast golden scenario into dest (created if absent)."""
    dest.mkdir(parents=True, exist_ok=True)
    return build_full_scenario(dest)


def _build_spanning(dest: Path) -> Path:
    """Build the spanning fixture (no defect) into dest (created if absent)."""
    dest.mkdir(parents=True, exist_ok=True)
    write_spanning(dest, None)
    return dest


def _build_bed_world(dest: Path) -> Path:
    """Build the recipe fixture emit (the bed world) into dest."""
    build_recipe_emit(dest)
    return dest


@dataclass(frozen=True)
class GoldenFixture:
    """One golden emit and the selections and positions its goldens cover.

    every_instant_snapshots: snapshot(T) is captured at every event instant
        (True) or at the instants nearest 1/4, 1/2, 3/4 of the last (False).
    all_bound_pairs: events(S, E) is asserted for every (S, E) over the bound
        points (True) or for every S with E None and every E with S None.
    """

    name: str
    build: Callable[[Path], Path]
    every_instant_snapshots: bool
    all_bound_pairs: bool
    one_kind: str
    restricted_kind: str
    restricted_record_ids: frozenset[str]
    restricted_owner_kind: str
    restricted_owner_record_ids: frozenset[str]


FIXTURES = (
    GoldenFixture(
        name="golden_scenario",
        build=_build_golden_scenario,
        every_instant_snapshots=True,
        all_bound_pairs=True,
        one_kind="room",
        restricted_kind="room",
        restricted_record_ids=frozenset({"p1"}),
        restricted_owner_kind="room",
        restricted_owner_record_ids=frozenset({"p2"}),
    ),
    GoldenFixture(
        name="spanning",
        build=_build_spanning,
        every_instant_snapshots=False,
        all_bound_pairs=True,
        one_kind="order",
        restricted_kind="order",
        restricted_record_ids=frozenset({"o01", "o03"}),
        restricted_owner_kind="courier",
        restricted_owner_record_ids=frozenset({"r01"}),
    ),
    GoldenFixture(
        name="bed_world",
        build=_build_bed_world,
        every_instant_snapshots=False,
        all_bound_pairs=False,
        one_kind="patient",
        restricted_kind="patient",
        restricted_record_ids=frozenset({"p001"}),
        restricted_owner_kind="team",
        restricted_owner_record_ids=frozenset({"t002"}),
    ),
)


@dataclass(frozen=True)
class GoldenCase:
    """One (fixture, selection) golden."""

    fixture: GoldenFixture
    selection_name: str

    @property
    def case_id(self) -> str:
        """The pytest id and the demo's label: `<fixture>-<selection>`."""
        return f"{self.fixture.name}-{self.selection_name}"

    @property
    def directory(self) -> Path:
        """The case's golden directory."""
        return GOLDEN_DIR / self.fixture.name / self.selection_name


CASES = tuple(
    GoldenCase(fixture, selection_name)
    for fixture in FIXTURES
    for selection_name in SELECTION_NAMES
)


def every_atom_selection(sidecar: Sidecar) -> PlaybackSelection:
    """Every record kind and every membership table, full projections, no
    instance restriction, in sidecar order."""
    kinds = sidecar.record_kinds()
    memberships: list[MembershipAtomSelection] = []
    for kind in kinds:
        for table in sidecar.membership_tables(kind):
            assert table.property is not None, "membership table must name its property"
            memberships.append(
                MembershipAtomSelection(
                    owner_kind=kind,
                    property_name=table.property,
                    fields=None,
                    owner_record_ids=None,
                )
            )
    return PlaybackSelection(
        records=tuple(
            RecordAtomSelection(kind=kind, properties=None, record_ids=None)
            for kind in kinds
        ),
        memberships=tuple(memberships),
    )


def case_selection(case: GoldenCase, sidecar: Sidecar) -> PlaybackSelection:
    """The case's selection over the emit described by `sidecar`."""
    fixture = case.fixture
    if case.selection_name == EVERY_ATOM:
        return every_atom_selection(sidecar)
    if case.selection_name == ONE_KIND:
        return PlaybackSelection(
            records=(
                RecordAtomSelection(
                    kind=fixture.one_kind, properties=None, record_ids=None
                ),
            ),
            memberships=(),
        )
    return PlaybackSelection(
        records=(
            RecordAtomSelection(
                kind=fixture.restricted_kind,
                properties=None,
                record_ids=fixture.restricted_record_ids,
            ),
        ),
        memberships=(
            MembershipAtomSelection(
                owner_kind=fixture.restricted_owner_kind,
                property_name=HOLDERS,
                fields=None,
                owner_record_ids=fixture.restricted_owner_record_ids,
            ),
        ),
    )


@contextmanager
def open_case_playback(
    emit_dir: Path, case: GoldenCase
) -> Iterator[tuple[Playback, PlaybackSelection]]:
    """Open the emit and bind a head to the case's selection, anchored by the
    sidecar's own `runtime` (raw sim-time ints when it declares none).

    Yields:
        The head and the selection it is bound to.
    """
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        selection = case_selection(case, emit.sidecar)
        yield open_playback(emit, selection, anchor, discard_notice_sink), selection


def render_event(event: PlaybackEvent) -> str:
    """One event as one canonical JSON line (no newline)."""
    record = {field.name: getattr(event, field.name) for field in fields(event)}
    record["atom"] = asdict(event.atom)
    return json.dumps(record, separators=(",", ":"))


def render_lines(lines: Iterable[str]) -> bytes:
    """Lines joined as JSONL bytes, a newline after each."""
    return "".join(f"{line}\n" for line in lines).encode()


def render_table(table: pyarrow.Table) -> bytes:
    """A table as canonical JSONL: a header line of [name, Arrow type] pairs,
    then each row as a JSON array in column order."""
    header = json.dumps(
        [[field.name, str(field.type)] for field in table.schema],
        separators=(",", ":"),
    )
    rows = (
        json.dumps(list(row.values()), separators=(",", ":"))
        for row in table.to_pylist()
    )
    return render_lines((header, *rows))


def event_instants(times: Iterable[int]) -> tuple[int, ...]:
    """The distinct event instants, ascending."""
    return tuple(sorted(set(times)))


def _nearest_instant(instants: tuple[int, ...], quarter: int) -> int:
    """The instant nearest `quarter`/4 of the last one; a tie takes the later."""
    target_x4 = instants[-1] * quarter
    return min(instants, key=lambda t: (abs(4 * t - target_x4), -t))


def snapshot_instants(
    fixture: GoldenFixture, instants: tuple[int, ...]
) -> tuple[int, ...]:
    """The instants the fixture's snapshot goldens are captured at."""
    if fixture.every_instant_snapshots:
        return instants
    return event_instants(_nearest_instant(instants, q) for q in (1, 2, 3))


def bound_pairs(
    fixture: GoldenFixture, instants: tuple[int, ...]
) -> tuple[tuple[int | None, int | None], ...]:
    """The (S, E) bounds `events(S, E)` is asserted at.

    The bound points are the event instants, one past the last, and one before
    the first when a non-negative sim time precedes it; None stands for the
    unbounded side. A fixture with `all_bound_pairs` takes every S <= E over
    None and the points; the other every S with E None and every E with S
    None.
    """
    before = (instants[0] - 1,) if instants[0] > 0 else ()
    points = (*before, *instants, instants[-1] + 1)
    if not fixture.all_bound_pairs:
        return (
            *((start, None) for start in points),
            *((None, end) for end in points),
        )
    starts: tuple[int | None, ...] = (None, *points)
    ends: tuple[int | None, ...] = (*points, None)
    return tuple(
        (start, end)
        for start in starts
        for end in ends
        if start is None or end is None or start <= end
    )


def snapshot_files(
    snapshot: PlaybackSnapshot, selection: PlaybackSelection
) -> dict[str, bytes]:
    """Every selected atom's table of `snapshot`, rendered, by golden file name."""
    at = snapshot.at_sim_time
    files = {
        f"snapshot.{at}.record.{record.kind}.jsonl": render_table(
            snapshot.record_state(record.kind)
        )
        for record in selection.records
    }
    for membership in selection.memberships:
        name = (
            f"snapshot.{at}.membership."
            f"{membership.owner_kind}.{membership.property_name}.jsonl"
        )
        files[name] = render_table(
            snapshot.membership_state(membership.owner_kind, membership.property_name)
        )
    return files


def live_instants(emit_dir: Path, fixture: GoldenFixture) -> tuple[int, ...]:
    """The fixture's event instants, from today's every-atom full play."""
    every_atom = GoldenCase(fixture, EVERY_ATOM)
    with open_case_playback(emit_dir, every_atom) as (playback, _selection):
        return event_instants(
            event.event_sim_time for event in playback.events(None, None)
        )


def capture_case(emit_dir: Path, case: GoldenCase) -> dict[str, bytes]:
    """Today's golden files for the case, by file name."""
    snapshot_at = snapshot_instants(case.fixture, live_instants(emit_dir, case.fixture))
    with open_case_playback(emit_dir, case) as (playback, selection):
        files = {
            EVENTS_FILE: render_lines(
                render_event(event) for event in playback.events(None, None)
            )
        }
        for at in snapshot_at:
            files.update(snapshot_files(playback.snapshot(at), selection))
    return files


def golden_event_lines(case: GoldenCase) -> list[str]:
    """The case's golden full play, one rendered event per entry."""
    return (case.directory / EVENTS_FILE).read_text().splitlines()


def line_sim_time(line: str) -> int:
    """A rendered event line's event_sim_time."""
    sim_time: int = json.loads(line)["event_sim_time"]
    return sim_time


def golden_instants(fixture: GoldenFixture) -> tuple[int, ...]:
    """The fixture's event instants, from its golden every-atom full play."""
    lines = golden_event_lines(GoldenCase(fixture, EVERY_ATOM))
    return event_instants(line_sim_time(line) for line in lines)


def files_digest(files: Mapping[str, bytes]) -> str:
    """One sha256 over a case's files: each name and content, names sorted."""
    digest = hashlib.sha256()
    for name in sorted(files):
        digest.update(name.encode() + b"\0" + files[name] + b"\0")
    return digest.hexdigest()


def golden_files(case: GoldenCase) -> dict[str, bytes]:
    """The case's committed golden files, by name."""
    return {path.name: path.read_bytes() for path in case.directory.iterdir()}


def _codec_row(row: _Row, lifecycle: frozenset[str]) -> _Row:
    """A snapshot row under the after-image codec: lifecycle columns raw,
    every other value its VARCHAR text or None."""
    return {
        name: value if name in lifecycle or value is None else str(value)
        for name, value in row.items()
    }


def _keyed(
    rows: list[_Row], key: str | tuple[str, str]
) -> tuple[dict[_Key, _Row], set[_Key]]:
    """Rows keyed by one column or a pair of columns, and the keys that
    repeat (left out of the rows)."""
    keyed: dict[_Key, _Row] = {}
    repeats: set[_Key] = set()
    for row in rows:
        row_key: _Key = (
            str(row[key])
            if isinstance(key, str)
            else (str(row[key[0]]), str(row[key[1]]))
        )
        if row_key in keyed or row_key in repeats:
            repeats.add(row_key)
        keyed[row_key] = row
    for row_key in repeats:
        del keyed[row_key]
    return keyed, repeats


def snapshot_state(
    playback: Playback,
    selection: PlaybackSelection,
    at_sim_time: int,
    repeated_records: set[tuple[str, _Key]] | None = None,
) -> _State:
    """Every selected atom's snapshot(T) rows, codec'd and keyed: records by
    record_id, containment rows by (record_id, join_index). A repeated key
    fails, except a repeated record_id (a duplicated record) when
    `repeated_records` is given: it is added there as (kind, record_id) and
    left out of the state."""
    snapshot = playback.snapshot(at_sim_time)
    state: _State = {}
    for record in selection.records:
        rows = snapshot.record_state(record.kind).to_pylist()
        keyed, repeats = _keyed(
            [_codec_row(row, _RECORD_LIFECYCLE) for row in rows], "record_id"
        )
        assert repeated_records is not None or not repeats, f"{repeats!r} repeat"
        if repeated_records is not None:
            repeated_records |= {(record.kind, key) for key in repeats}
        state[RecordAtom(kind=record.kind)] = keyed
    for membership in selection.memberships:
        atom = MembershipAtom(
            owner_kind=membership.owner_kind,
            property_name=membership.property_name,
        )
        rows = snapshot.membership_state(
            membership.owner_kind, membership.property_name
        ).to_pylist()
        keyed, repeats = _keyed(
            [_codec_row(row, _MEMBERSHIP_LIFECYCLE) for row in rows],
            ("record_id", "join_index"),
        )
        assert not repeats, f"{repeats!r} repeat"
        state[atom] = keyed
    return state


def empty_state(selection: PlaybackSelection) -> _State:
    """Every selected atom with no row: the state a replay of the whole tape
    starts from."""
    state: _State = {RecordAtom(kind=record.kind): {} for record in selection.records}
    for membership in selection.memberships:
        atom = MembershipAtom(
            owner_kind=membership.owner_kind,
            property_name=membership.property_name,
        )
        state[atom] = {}
    return state


def apply_event(state: _State, event: PlaybackEvent) -> None:
    """⊕ one event onto the state, in place."""
    rows = state[event.atom]
    after = event.after
    if event.op == "c":
        assert after is not None
        rows[event.record_id] = {
            **after,
            "created_sim_time": event.event_sim_time,
            "active": True,
            "deactivated_at": None,
        }
    elif event.op == "u":
        assert after is not None
        rows[event.record_id].update(after)
    elif event.op == "d":
        rows[event.record_id].update(active=False, deactivated_at=event.event_sim_time)
    elif event.op == "r":
        # The closing reconciliation replaces the row's values with its
        # records cells and keeps its lifecycle (design doc § Mechanism 3).
        assert after is not None
        row = rows[event.record_id]
        rows[event.record_id] = {
            **after,
            **{name: row[name] for name in _RECORD_LIFECYCLE},
        }
    elif event.op == "join":
        assert after is not None
        rows[(event.record_id, after["join_index"])] = {
            **after,
            "joined_sim_time": event.event_sim_time,
        }
    else:  # 'leave'
        assert after is not None
        del rows[(event.record_id, after["join_index"])]
