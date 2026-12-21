"""Shared fixture builder for recipe integration tests: the bed world.

Builds a rich-but-tiny deterministic emit (run.duckdb + base.json) into a
caller-supplied directory, through `_support.sidecar_builder.write_emit` only.
The Fabulexa producer is never invoked. All values are fixed; no randomness,
no clock calls. Every kind but `engine__queue` is a listed-origin type with no
lifecycle; every records row carries `origin` (`listed`, `engine` on
`engine__queue`) and `origin_number` (NULL).

The world is a ward's beds: the unit-capacity type `bed` carries both of a
unit-capacity type's engine-written collections -- its holders (service) and
the waiters of the queue that serves it (queueing) -- so the two tell one
story about the patients p001 and p002.

  - records__bed       : dimension with a constant ``prop__ward`` (b001
                         "north", b002 "south"), both created at 50. Unit
                         capacity (one unit each, served by queue q002);
                         ``capacity__allocated`` and ``capacity__retiring`` are
                         both ``slice_only`` -- 0 and False on both beds (the
                         count at ``slice_at``, after b001's release).
  - records__patient   : history-tracked ``prop__status`` (type-2 capable)
                         + non-tracked ``prop__name`` (type-1)
                         + non-tracked ``prop__dob`` (type-1, an ISO date
                           string minted upstream -- the declared-date-parse
                           source: p001 "1990-05-14", p002 "1985-11-02")
                         + ``prop__doctor_id`` (references doctor)
                         + ``prop__primary_staff_id`` / ``prop__backup_staff_id``
                           (both reference staff -- two edges to one kind, so a
                           patient->staff pathfind is ambiguous without a hint)
                         No capacity: a patient is a member, never an owner.
  - records__doctor    : type-1 dimension (no history tracking)
  - records__staff     : type-1 dimension with a non-tracked ``prop__staff_type``
                         (s001 nurse, s002 physician) -- a plain column a
                         ``source.where`` can split the kind on
  - records__admission : fact type with one type-1 ``prop__ward``, no history
                         and no lifecycle (the recipes read only its record
                         lifecycle columns). a001 active (create only); a002
                         deactivated at 2*DAY (create then delete). Exercises
                         the streaming lifecycle (c / d) and the after-only
                         delete tombstone.
  - records__team      : dimension with a non-tracked ``prop__team_type`` (t001
                         surgical, t002 nursing), then a history-tracked BIGINT
                         ``prop__headcount`` (t001 6, t002 3) and two
                         history-tracked VARCHARs -- ``prop__status`` and
                         ``prop__shift`` -- so a stream's change scope
                         (``only`` / ``ignore``) has more than one audited
                         property to narrow. Unit capacity (one unit each,
                         queue q001). Two records: t001 "Alpha", t002 "Bravo".
  - records__engine__queue : the engine kind; q001 (record_index 0, serves
                         team) and q002 (record_index 1, serves bed), both
                         created at 50.
  - membership__bed__capacity__holders : one stay -- b001 held by patient
                         p001, claim "inpatient", joined@2*DAY, left@3*DAY,
                         join_index 0. b002 is never held.
  - membership__engine__queue__waiters : two waiter intervals on owner q002 --
                         p001 priority "2" closed (joined@1*DAY, left@2*DAY,
                         join_index 0), p002 priority "1" open (joined@2*DAY,
                         left NULL, join_index 1). A closed interval yields a
                         join then a leave, an open one a join only; both
                         queue for the claim "inpatient" p001 then holds; the
                         coincident join (p002) / leave (p001) at 2*DAY
                         exercises the join-before-leave order.
  - membership__team__capacity__holders : three intervals -- t001 holds
                         s002 with claim "lead" (open, join_index 0); t002
                         holds s001 with claim "float" twice: [2*DAY,
                         2*DAY + 12h) at join_index 0 and [2*DAY + 18h, 3*DAY)
                         at join_index 1 (the float nurse released for six
                         hours and rostered back -- one member held twice
                         under one owner with equal elements, the pair
                         ``distort_intervals`` ``overlap`` takes). The owner
                         kind has two records, so a membership stream's owner
                         ``where`` selects a proper subset.
  - history            : 21 rows -- point-grain property changes:
                         p001 status: pending@1*DAY, active@2*DAY, discharged@3*DAY
                         p002 status: pending@2*DAY
                         t001 status: forming@1*DAY, active@2*DAY
                         t001 shift:  day@1*DAY, night@3*DAY
                         t001 headcount: 4@1*DAY, 6@2*DAY
                         t002 status: forming@2*DAY
                         t002 shift:  day@2*DAY
                         t002 headcount: 3@2*DAY
                         plus the creation seeds of the always-tracked
                         ``capacity__units`` ("1") and ``capacity__queue`` of
                         b001@50, b002@50 (q002), t001@1*DAY, t002@2*DAY (q001).
                         Records carry the current (latest) value of each tracked
                         property: p001.prop__status='discharged' (latest at 3*DAY),
                         p002.prop__status='pending' (latest at 2*DAY),
                         t001 status='active' / shift='night' / headcount=6,
                         t002 status='forming' / shift='day' / headcount=3. The
                         status and shift changes fall at *different* timestamps,
                         so narrowing a stream's change scope to one of them
                         drops a visible subset of `u` events; headcount changes
                         only at an instant where status already changes, so it
                         adds no change instant.
  - pinned_ids         : {patient: {alice: p001}}
  - enum_domains       : {patient: {status: [active, discharged, pending]},
                          team: {status: [active, forming],
                                 shift: [day, night]},
                          engine__queue: {serves: [bed, team]}}
  - runtime            : timezone=UTC, start_datetime=2024-01-01T00:00:00+00:00

The p001 timeline is coherent across tables: ``pending`` while it waits on
q002, ``active`` from 2*DAY when it leaves the queue and takes b001,
``discharged`` at 3*DAY when it releases the bed.

Every collection's member pair is ``member__subject__kind`` /
``member__subject__id`` -- the engine's own element field name -- with
``elem__claim`` on the holders and, on the waiters, ``elem__priority`` and
``elem__on_acquired_rule`` (the claim the wait is for), so a recipe's
``member_field: subject`` works unchanged on a real emit. Only the element
fields the recipes or the contract's checks read are declared. Both ``slice_only`` capacity
columns write no history, so the fixture carries no occupancy series the
holders table already holds. Each ``ref_index__<p>`` holds the referenced
record's ``record_index``. The trunk is sliced at 3*DAY (the tape's end); C9
holds the pinned p001 to ``created_sim_time <= slice_at``.

Time constants (nanosecond offsets from the runtime anchor 2024-01-01T00:00:00Z):
  DAY = 86_400_000_000_000  ns  -> one whole day
  HOUR = DAY // 24
  1*DAY = 86400000000000    -> 2024-01-02
  2*DAY = 172800000000000   -> 2024-01-03
  3*DAY = 259200000000000   -> 2024-01-04
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.emit_rows import (
    history_row,
    member_columns,
    membership_row,
    structural_row,
)
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    enum_options,
    prop_column,
    reference_columns,
    write_emit,
)

if TYPE_CHECKING:
    from pathlib import Path

    from _support.sidecar_builder import Defect, TemporalClass

# One whole day in nanoseconds (sim_time unit = ns offset from runtime anchor).
# 1*DAY → 2024-01-02, 2*DAY → 2024-01-03, 3*DAY → 2024-01-04.
DAY: int = 86_400_000_000_000
HOUR: int = DAY // 24

_LISTED = OriginDecl("listed", "listed")

_QUEUE_POLICY = {"discipline": "fifo", "on_full": "queue"}


def _constant(name: str, duckdb_type: str) -> dict[str, object]:
    """An untracked, constant-class property column."""
    return prop_column(
        f"prop__{name}", duckdb_type, history_tracked=False, temporal_class="constant"
    )


def _tracked(name: str, duckdb_type: str) -> dict[str, object]:
    """A history-tracked property column."""
    return prop_column(
        f"prop__{name}", duckdb_type, history_tracked=True, temporal_class="tracked"
    )


def _fixed_reference(name: str, target: str) -> tuple[dict[str, object], ...]:
    """A constant fixed reference's `prop__` / `ref_index__` pair."""
    return reference_columns(
        name, target, history_tracked=False, temporal_class="constant"
    )


def _holders(kind: str) -> dict[str, tuple[dict[str, object], ...]]:
    """The `capacity__holders` element columns, holding records of `kind`."""
    return {
        "capacity__holders": (
            *member_columns("subject", (kind,)),
            {"name": "elem__claim", "type": "VARCHAR"},
        )
    }


def _types() -> tuple[TypeDecl, ...]:
    """The declared types: admission, bed, doctor, patient, staff, team."""
    # `capacity__retiring` is `slice_only` by default; `capacity__allocated`
    # is moved to `slice_only` so neither writes an occupancy series.
    allocated_slice_only: dict[str, tuple[bool, TemporalClass]] = {
        "capacity__allocated": (False, "slice_only")
    }
    return (
        TypeDecl(
            name="admission",
            role="fact",
            origins=(_LISTED,),
            properties=(_constant("ward", "VARCHAR"),),
        ),
        TypeDecl(
            name="bed",
            role="dimension",
            origins=(_LISTED,),
            properties=(_constant("ward", "VARCHAR"),),
            capacity="units",
            queue=_QUEUE_POLICY,
            element_columns=_holders("patient"),
            temporal_overrides=allocated_slice_only,
        ),
        TypeDecl(
            name="doctor",
            role="dimension",
            origins=(_LISTED,),
            properties=(_constant("name", "VARCHAR"),),
        ),
        TypeDecl(
            name="patient",
            role="dimension",
            origins=(_LISTED,),
            properties=(
                _tracked("status", "VARCHAR"),
                _constant("name", "VARCHAR"),
                # An ISO date string minted upstream (never sniffed).
                _constant("dob", "VARCHAR"),
                *_fixed_reference("doctor_id", "doctor"),
                # Two references to the SAME kind (staff) — an ambiguous
                # patient→staff pathfind an fk/lookup must disambiguate.
                *_fixed_reference("primary_staff_id", "staff"),
                *_fixed_reference("backup_staff_id", "staff"),
            ),
        ),
        TypeDecl(
            name="staff",
            role="dimension",
            origins=(_LISTED,),
            properties=(
                _constant("name", "VARCHAR"),
                _constant("staff_type", "VARCHAR"),
            ),
        ),
        # Team: two tracked properties, changing at different timestamps, give
        # a stream's change scope (`only` / `ignore`) something to narrow; a
        # tracked number changes only where `status` already does.
        TypeDecl(
            name="team",
            role="dimension",
            origins=(_LISTED,),
            properties=(
                _constant("name", "VARCHAR"),
                _constant("team_type", "VARCHAR"),
                _tracked("headcount", "BIGINT"),
                _tracked("status", "VARCHAR"),
                _tracked("shift", "VARCHAR"),
            ),
            capacity="units",
            queue=_QUEUE_POLICY,
            element_columns=_holders("staff"),
            temporal_overrides=allocated_slice_only,
        ),
    )


_ENGINE_QUEUE = EngineKindDecl(
    name="engine__queue",
    role="dimension",
    description="A unit-capacity type's request queue",
    columns=(_constant("serves", "VARCHAR"),),
    element_columns={
        "waiters": (
            *member_columns("subject", ("patient",)),
            {"name": "elem__priority", "type": "VARCHAR"},
            {"name": "elem__on_acquired_rule", "type": "VARCHAR"},
        )
    },
)


def _record(
    record_id: str,
    record_index: int,
    created: int,
    last_mutation: int,
    **values: object,
) -> dict[str, object]:
    """One listed-origin, active records row on the trunk."""
    return {
        **structural_row(
            record_id, record_index, created, last_mutation, "listed", None
        ),
        **values,
    }


def _capacity(allocated: int, queue: str, queue_index: int) -> dict[str, object]:
    """A one-unit capacity block's values."""
    return {
        "prop__capacity__units": 1,
        "prop__capacity__allocated": allocated,
        "prop__capacity__retiring": False,
        "prop__capacity__queue": queue,
        "ref_index__capacity__queue": queue_index,
    }


def _records() -> dict[str, list[dict[str, object]]]:
    """Every records table's rows (see the module docstring)."""
    a002 = _record("a002", 1, DAY, 2 * DAY, prop__ward="south")
    a002.update(active=False, deactivated_at=2 * DAY)
    return {
        "records__bed": [
            _record("b001", 0, 50, 50, **_capacity(0, "q002", 1), prop__ward="north"),
            _record("b002", 1, 50, 50, **_capacity(0, "q002", 1), prop__ward="south"),
        ],
        "records__patient": [
            _record(
                "p001",
                0,
                DAY,
                3 * DAY,
                prop__status="discharged",
                prop__name="Alice",
                prop__dob="1990-05-14",
                prop__doctor_id="d001",
                ref_index__doctor_id=0,
                prop__primary_staff_id="s001",
                ref_index__primary_staff_id=0,
                prop__backup_staff_id="s002",
                ref_index__backup_staff_id=1,
            ),
            _record(
                "p002",
                1,
                2 * DAY,
                2 * DAY,
                prop__status="pending",
                prop__name="Bob",
                prop__dob="1985-11-02",
                prop__doctor_id="d001",
                ref_index__doctor_id=0,
                prop__primary_staff_id="s002",
                ref_index__primary_staff_id=1,
                prop__backup_staff_id=None,
                ref_index__backup_staff_id=None,
            ),
        ],
        "records__doctor": [_record("d001", 0, 50, 50, prop__name="Dr. Carter")],
        "records__staff": [
            _record(
                "s001", 0, 50, 50, prop__name="Nora Vega", prop__staff_type="nurse"
            ),
            _record(
                "s002", 1, 50, 50, prop__name="Owen Reed", prop__staff_type="physician"
            ),
        ],
        "records__admission": [
            _record("a001", 0, DAY, DAY, prop__ward="north"),
            a002,
        ],
        "records__team": [
            _record(
                "t001",
                0,
                DAY,
                3 * DAY,
                **_capacity(1, "q001", 0),
                prop__name="Alpha",
                prop__team_type="surgical",
                prop__headcount=6,
                prop__status="active",
                prop__shift="night",
            ),
            _record(
                "t002",
                1,
                2 * DAY,
                2 * DAY,
                **_capacity(0, "q001", 0),
                prop__name="Bravo",
                prop__team_type="nursing",
                prop__headcount=3,
                prop__status="forming",
                prop__shift="day",
            ),
        ],
        "records__engine__queue": [
            {
                **structural_row("q001", 0, 50, 50, "engine", None),
                "prop__serves": "team",
            },
            {
                **structural_row("q002", 1, 50, 50, "engine", None),
                "prop__serves": "bed",
            },
        ],
    }


def _subject(kind: str, record_id: str, **elements: object) -> dict[str, object]:
    """A membership row's `subject` member pair plus its element values."""
    return {
        "member__subject__kind": kind,
        "member__subject__id": record_id,
        **{f"elem__{name}": value for name, value in elements.items()},
    }


def _memberships() -> dict[str, list[dict[str, object]]]:
    """Every membership table's rows (see the module docstring)."""
    return {
        "membership__bed__capacity__holders": [
            membership_row(
                "b001",
                2 * DAY,
                3 * DAY,
                0,
                _subject("patient", "p001", claim="inpatient"),
            ),
        ],
        "membership__team__capacity__holders": [
            membership_row(
                "t001", DAY, None, 0, _subject("staff", "s002", claim="lead")
            ),
            # s001 is released for six hours and rostered back: one member
            # held twice under one owner with equal elements.
            membership_row(
                "t002",
                2 * DAY,
                2 * DAY + 12 * HOUR,
                0,
                _subject("staff", "s001", claim="float"),
            ),
            membership_row(
                "t002",
                2 * DAY + 18 * HOUR,
                3 * DAY,
                1,
                _subject("staff", "s001", claim="float"),
            ),
        ],
        # p001 leaves the queue for b001 at 2*DAY, the instant p002 joins, so
        # the canonical order places the join before the leave.
        "membership__engine__queue__waiters": [
            membership_row(
                "q002",
                DAY,
                2 * DAY,
                0,
                _subject("patient", "p001", priority="2", on_acquired_rule="inpatient"),
            ),
            membership_row(
                "q002",
                2 * DAY,
                None,
                1,
                _subject("patient", "p002", priority="1", on_acquired_rule="inpatient"),
            ),
        ],
    }


def _history() -> list[dict[str, object]]:
    """Every tracked series. The team rows @1*DAY / @2*DAY are the genesis
    rows each team record is created at; the later rows change status and
    shift at different timestamps, and t001's headcount where its status
    changes."""
    capacity_seeds = [
        history_row(kind, record_id, prop, created, value)
        for kind, record_id, created, queue in (
            ("bed", "b001", 50, "q002"),
            ("bed", "b002", 50, "q002"),
            ("team", "t001", DAY, "q001"),
            ("team", "t002", 2 * DAY, "q001"),
        )
        for prop, value in (("capacity__units", "1"), ("capacity__queue", queue))
    ]
    return [
        history_row("patient", "p001", "status", DAY, "pending"),
        history_row("patient", "p001", "status", 2 * DAY, "active"),
        history_row("patient", "p002", "status", 2 * DAY, "pending"),
        history_row("patient", "p001", "status", 3 * DAY, "discharged"),
        history_row("team", "t001", "status", DAY, "forming"),
        history_row("team", "t001", "shift", DAY, "day"),
        history_row("team", "t001", "headcount", DAY, "4"),
        history_row("team", "t001", "status", 2 * DAY, "active"),
        history_row("team", "t001", "headcount", 2 * DAY, "6"),
        history_row("team", "t002", "status", 2 * DAY, "forming"),
        history_row("team", "t002", "shift", 2 * DAY, "day"),
        history_row("team", "t002", "headcount", 2 * DAY, "3"),
        history_row("team", "t001", "shift", 3 * DAY, "night"),
        *capacity_seeds,
    ]


def build_recipe_emit(dest: Path, defect: Defect | None = None) -> None:
    """Build the recipe fixture emit (the bed world) into dest.

    Writes run.duckdb + base.json. Fully deterministic (no randomness, no
    clock calls). Valid against the vendored contract: ``open_emit(dest)``
    and ``fabulexa-forge validate`` will pass, unless a defect is applied.

    Args:
        dest: Directory to write the emit artifacts into (created if absent).
        defect: A defect `write_emit` applies to the consistent world (a
            corrupted variant), or None for the world as declared.
    """
    dest.mkdir(parents=True, exist_ok=True)
    write_emit(
        dest,
        types=_types(),
        engine_kinds=(_ENGINE_QUEUE,),
        rows={"history": _history(), **_records(), **_memberships()},
        branches=[
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": 3 * DAY,
                "replication": "",
            }
        ],
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            },
            "pinned_ids": {
                "patient": {"alice": "p001"},
            },
            "enum_domains": {
                "patient": {"status": enum_options("active", "discharged", "pending")},
                "team": {
                    "status": enum_options("active", "forming"),
                    "shift": enum_options("day", "night"),
                },
                "engine__queue": {"serves": enum_options("bed", "team")},
            },
        },
        defect=defect,
    )
