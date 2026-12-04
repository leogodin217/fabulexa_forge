"""Shared fixture builder for recipe integration tests: a declared-type emit.

Builds a rich-but-tiny deterministic emit (run.duckdb + base.json) into a
caller-supplied directory, through `_support.sidecar_builder.write_emit` only.
The Fabulexa producer is never invoked. All values are fixed; no randomness,
no clock calls. Every kind but `engine__queue` is a listed-origin type with no
lifecycle; every records row carries `origin` (`listed`, `engine` on
`engine__queue`) and `origin_number` (NULL).

The fixture world:
  - records__patient   : history-tracked ``prop__status`` (type-2 capable)
                         + non-tracked ``prop__name`` (type-1)
                         + non-tracked ``prop__dob`` (type-1, an ISO date
                           string minted upstream -- the declared-date-parse
                           source: p001 "1990-05-14", p002 "1985-11-02")
                         + ``prop__doctor_id`` (references doctor)
                         + ``prop__primary_staff_id`` / ``prop__backup_staff_id``
                           (both reference staff — two edges to one kind, so a
                           patient→staff pathfind is ambiguous without a hint)
                         Unit capacity (one unit each, queue q002) — it owns
                         the holders that replace the old ``visits``.
  - records__doctor    : type-1 dimension (no history tracking)
  - records__staff     : type-1 dimension with a non-tracked ``prop__staff_type``
                         (s001 nurse, s002 physician) — a plain column a
                         ``source.filter`` can split the kind on
  - records__admission : fact type with one type-1 ``prop__ward``, no history
                         and no lifecycle (the recipes read only its record
                         lifecycle columns). a001 active (create only); a002
                         deactivated at 2*DAY (create then delete). Exercises
                         the streaming lifecycle (c / d) and the after-only
                         delete tombstone.
  - history            : 18 rows — point-grain property changes:
                         p001 status: pending@1*DAY, active@2*DAY, discharged@3*DAY
                         p002 status: pending@2*DAY
                         t001 status: forming@1*DAY, active@2*DAY
                         t001 shift:  day@1*DAY, night@3*DAY
                         t002 status: forming@2*DAY
                         t002 shift:  day@2*DAY
                         plus the creation seeds of the always-tracked
                         ``capacity__units`` ("1") and ``capacity__queue`` of
                         p001@1*DAY, p002@2*DAY (q002), t001@1*DAY, t002@2*DAY
                         (q001).
                         Records carry the current (latest) value of each tracked
                         property: p001.prop__status='discharged' (latest at 3*DAY),
                         p002.prop__status='pending' (latest at 2*DAY),
                         t001 status='active' / shift='night', t002 status='forming'
                         / shift='day'. The two team properties change at
                         *different* timestamps, so narrowing a stream's change
                         scope to one of them drops a visible subset of `u` events.
  - membership__patient__capacity__holders : one holder interval on patient
                         p001 — doctor d001, claim "morning", joined@2*DAY,
                         open (left_sim_time NULL).
  - records__team      : dimension with a non-tracked ``prop__team_type`` (t001
                         surgical, t002 nursing) carrying TWO history-tracked
                         properties — ``prop__status`` and ``prop__shift`` — so a
                         stream's change scope (``only`` / ``ignore``) has more
                         than one audited property to narrow. Unit capacity (one
                         unit each, queue q001). Two records: t001 "Alpha",
                         t002 "Bravo".
  - membership__team__capacity__holders : one interval per team — t001 holds
                         s002 with claim "lead" (open), t002 holds s001 with
                         claim "float" (closed @3*DAY). The owner kind has two
                         records, so a membership stream's owner ``where``
                         selects a proper subset.
  - records__engine__queue : the engine kind; q001 (record_index 0, serves
                         team) and q002 (record_index 1, serves patient), both
                         created at 50.
  - membership__engine__queue__waiters : two waiter intervals on owner q001 —
                         p001 priority "2" closed (joined@1*DAY, left@2*DAY),
                         p002 priority "1" open (joined@2*DAY, left NULL).
                         Drives the streaming membership-events unpivot: a closed
                         interval yields a join then a leave, an open interval a
                         join only, and the coincident join (p002) / leave (p001)
                         at 2*DAY exercises the join-before-leave order.
  - pinned_ids         : {patient: {alice: p001}}
  - enum_domains       : {patient: {status: [active, discharged, pending]},
                          team: {status: [active, forming],
                                 shift: [day, night]},
                          engine__queue: {serves: [patient, team]}}
  - runtime            : timezone=UTC, start_datetime=2024-01-01T00:00:00+00:00

Where the base-format contract forces a difference from the format-13 world:

- Author-declared membership collections no longer exist, so each maps to
  the nearest engine-written one: ``team.members`` becomes the unit-capacity
  ``team``'s ``capacity__holders`` (member field ``holder``; the old
  ``elem__role`` value rides ``elem__claim``); ``patient.visits`` becomes the
  unit-capacity ``patient``'s ``capacity__holders`` (holder ``doctor``; the old
  ``elem__slot`` value rides ``elem__claim``); ``queue.waiters`` becomes the
  engine kind ``engine__queue``'s ``waiters`` (member field ``waiter``, the old
  ``elem__priority`` kept as an element column). The author ``queue`` kind is
  gone: q001 lives in ``records__engine__queue`` and its ``prop__name``
  ("Triage") is dropped for the contract's ``prop__serves``.
- A unit-capacity type carries the capacity block. ``capacity__units`` and
  ``capacity__queue`` are always tracked, so each owner gains their creation
  seeds; ``capacity__allocated`` is declared ``slice_only`` (its open-holder
  count, never written to history), ``capacity__retiring`` is False.
- Each ``ref_index__<p>`` holds the referenced record's ``record_index``.
- The trunk is sliced at 3*DAY (the tape's end), where the old fixture's
  ``slice_at`` was 1000: C9 holds the pinned p001 to ``created_sim_time <=
  slice_at``.

Time constants (nanosecond offsets from the runtime anchor 2024-01-01T00:00:00Z):
  DAY = 86_400_000_000_000  ns  → one whole day
  1*DAY = 86400000000000    → 2024-01-02
  2*DAY = 172800000000000   → 2024-01-03
  3*DAY = 259200000000000   → 2024-01-04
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

# One whole day in nanoseconds (sim_time unit = ns offset from runtime anchor).
# 1*DAY → 2024-01-02, 2*DAY → 2024-01-03, 3*DAY → 2024-01-04.
DAY: int = 86_400_000_000_000

_LISTED = OriginDecl("listed", "listed")

_QUEUE_POLICY = {"discipline": "fifo", "on_full": "queue"}


def _constant(name: str, duckdb_type: str) -> dict[str, object]:
    """An untracked, constant-class property column."""
    return prop_column(
        f"prop__{name}", duckdb_type, history_tracked=False, temporal_class="constant"
    )


def _tracked(name: str) -> dict[str, object]:
    """A history-tracked VARCHAR property column."""
    return prop_column(
        f"prop__{name}", "VARCHAR", history_tracked=True, temporal_class="tracked"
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
            *member_columns("holder", (kind,)),
            {"name": "elem__claim", "type": "VARCHAR"},
        )
    }


def _types() -> tuple[TypeDecl, ...]:
    """The declared types: admission, doctor, patient, staff, team."""
    allocated_slice_only = {"capacity__allocated": (False, "slice_only")}
    return (
        TypeDecl(
            name="admission",
            role="fact",
            origins=(_LISTED,),
            properties=(_constant("ward", "VARCHAR"),),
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
                _tracked("status"),
                _constant("name", "VARCHAR"),
                # An ISO date string minted upstream (never sniffed).
                _constant("dob", "VARCHAR"),
                *_fixed_reference("doctor_id", "doctor"),
                # Two references to the SAME kind (staff) — an ambiguous
                # patient→staff pathfind an fk/lookup must disambiguate.
                *_fixed_reference("primary_staff_id", "staff"),
                *_fixed_reference("backup_staff_id", "staff"),
            ),
            capacity="units",
            queue=_QUEUE_POLICY,
            element_columns=_holders("doctor"),
            temporal_overrides=allocated_slice_only,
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
        # a stream's change scope (`only` / `ignore`) something to narrow.
        TypeDecl(
            name="team",
            role="dimension",
            origins=(_LISTED,),
            properties=(
                _constant("name", "VARCHAR"),
                _constant("team_type", "VARCHAR"),
                _tracked("status"),
                _tracked("shift"),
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
            *member_columns("waiter", ("patient",)),
            {"name": "elem__priority", "type": "VARCHAR"},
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
        "records__patient": [
            _record(
                "p001",
                0,
                DAY,
                3 * DAY,
                **_capacity(1, "q002", 1),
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
                **_capacity(0, "q002", 1),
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
                "prop__serves": "patient",
            },
        ],
    }


def _memberships() -> dict[str, list[dict[str, object]]]:
    """Every membership table's rows (see the module docstring)."""

    def holder(kind: str, record_id: str, claim: str) -> dict[str, object]:
        return {
            "member__holder__kind": kind,
            "member__holder__id": record_id,
            "elem__claim": claim,
        }

    def waiter(record_id: str, priority: str) -> dict[str, object]:
        return {
            "member__waiter__kind": "patient",
            "member__waiter__id": record_id,
            "elem__priority": priority,
        }

    return {
        "membership__patient__capacity__holders": [
            membership_row(
                "p001", 2 * DAY, None, 0, holder("doctor", "d001", "morning")
            ),
        ],
        "membership__team__capacity__holders": [
            membership_row("t001", DAY, None, 0, holder("staff", "s002", "lead")),
            membership_row(
                "t002", 2 * DAY, 3 * DAY, 0, holder("staff", "s001", "float")
            ),
        ],
        # The leave of p001 and the join of p002 coincide at 2*DAY, so the
        # canonical order places the join before the leave.
        "membership__engine__queue__waiters": [
            membership_row("q001", DAY, 2 * DAY, 0, waiter("p001", "2")),
            membership_row("q001", 2 * DAY, None, 1, waiter("p002", "1")),
        ],
    }


def _history() -> list[dict[str, object]]:
    """Every tracked series. The team rows @1*DAY / @2*DAY are the genesis pair
    each team record is created at; the later rows change its two properties
    at different timestamps."""
    capacity_seeds = [
        history_row(kind, record_id, prop, created, value)
        for kind, record_id, created, queue in (
            ("patient", "p001", DAY, "q002"),
            ("patient", "p002", 2 * DAY, "q002"),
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
        history_row("team", "t001", "status", 2 * DAY, "active"),
        history_row("team", "t002", "status", 2 * DAY, "forming"),
        history_row("team", "t002", "shift", 2 * DAY, "day"),
        history_row("team", "t001", "shift", 3 * DAY, "night"),
        *capacity_seeds,
    ]


def build_recipe_emit(dest: Path) -> None:
    """Build the recipe fixture emit into dest.

    Writes run.duckdb + base.json. Fully deterministic (no randomness, no
    clock calls). Valid against the vendored contract: ``open_emit(dest)``
    and ``fabulexa-forge validate`` will pass.

    Args:
        dest: Directory to write the emit artifacts into (created if absent).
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
                "engine__queue": {"serves": enum_options("patient", "team")},
            },
        },
    )
