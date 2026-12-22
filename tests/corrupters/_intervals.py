"""The declaration-backed interval emits `distort_intervals` is tested on.

`build_interval_timelines` is Decision 20's conformant interval emit: one owner
per member-timeline edge case. `build_join_order_pair` is claim 34's emit: one
owner holding one member at `join_index` 0 and 1. Both are written through
`_support.sidecar_builder.write_emit`, the one fixture authority, and share
one declaration set:

- `crew`: a unit-capacity owner type, one records row per owner of a hold and
  one `engine__queue` row of the same name; its `capacity__holders` collection
  carries a nullable `elem__claim` and a `member__subject__*` pair.
- `worker`: the member type; every member a holder row names is a
  `records__worker` row created before its first join.

`build_run_intervals` is C26's emit: holders, waiters and `engine__waiter`
requests of members that each run a lifecycle, over a declaration set of its
own (`ward`, `patient`, `engine__queue`, `engine__waiter`).

Every interval is closed with `left_sim_time > joined_sim_time` or open
(NULL), every timing value is at most `slice_at` = 100, and `join_index` is
dense per owner in join order (contract § Join order).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

from _support.emit_rows import (
    history_row,
    member_columns,
    membership_row,
    role_elements,
    structural_row,
)
from _support.sidecar_builder import (
    EngineKindDecl,
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    any_kind_reference_columns,
    prop_column,
    write_emit,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

INTERVAL_TABLE = "membership__crew__capacity__holders"
"""The emits' one membership table."""

SLICE_AT = 100
"""The sole trunk branch's slice boundary."""

_CREW = TypeDecl(
    name="crew",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    capacity="units",
    queue={"discipline": "fifo", "on_full": "queue"},
    element_columns={
        "capacity__holders": (
            {"name": "elem__claim", "type": "VARCHAR"},
            *member_columns("subject", ("worker",)),
        )
    },
    temporal_overrides={"capacity__allocated": (False, "slice_only")},
)

_WORKER = TypeDecl(
    name="worker",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(
        prop_column(
            "prop__name", "VARCHAR", history_tracked=False, temporal_class="constant"
        ),
    ),
)

_QUEUE = EngineKindDecl(
    name="engine__queue",
    role="dimension",
    description="A wait line; declared because capacity__queue references it.",
    columns=(),
)

_WORKERS: tuple[tuple[str, str], ...] = (("w001", "Ada"), ("w002", "Bo"))
"""Each member's (record_id, name), in record_index order."""


def _worker_rows() -> list[dict[str, object]]:
    """The member records, each created at 1, before every join."""
    return [
        {**structural_row(record_id, index, 1, 1, "listed", None), "prop__name": name}
        for index, (record_id, name) in enumerate(_WORKERS)
    ]


def _hold(
    owner: str,
    worker: str,
    claim: str | None,
    joined: int,
    left: int | None,
    join_index: int,
) -> dict[str, object]:
    """One holder interval of `worker` under `owner`, claiming `claim`."""
    return membership_row(
        owner,
        joined,
        left,
        join_index,
        {
            "elem__claim": claim,
            "member__subject__kind": "worker",
            "member__subject__id": worker,
        },
    )


_BRANCHES: tuple[dict[str, object], ...] = (
    {"fork_path": "trunk", "parent": None, "slice_at": SLICE_AT, "replication": ""},
)
"""The emits' sole trunk branch."""


def _capacity_row(
    owner: str, index: int, units: int, allocated: int
) -> dict[str, object]:
    """A unit-capacity owner created at 0, on the queue of its own name and index."""
    return {
        **structural_row(owner, index, 0, 0, "listed", None),
        "prop__capacity__units": units,
        "prop__capacity__allocated": allocated,
        "prop__capacity__retiring": False,
        "prop__capacity__queue": owner,
        "ref_index__capacity__queue": index,
    }


def _queue_rows(owners: Sequence[str]) -> list[dict[str, object]]:
    """One queue per owner, of the owner's name and index."""
    return [
        structural_row(owner, index, 0, 0, "engine", None)
        for index, owner in enumerate(owners)
    ]


def _capacity_history(
    kind: str, owners: Sequence[str], units: int
) -> list[dict[str, object]]:
    """The creation seeds of the owners' tracked capacity columns."""
    return [
        row
        for owner in owners
        for row in (
            history_row(kind, owner, "capacity__units", 0, str(units)),
            history_row(kind, owner, "capacity__queue", 0, owner),
        )
    ]


_CREW_UNITS = 2
"""Every crew's units: no owner holds more than two workers at one instant."""


def _write_intervals(dest: Path, holds: Sequence[dict[str, object]]) -> None:
    """Write the crew/worker emit with `holds` as its holder intervals, one crew
    per owner they name."""
    dest.mkdir(parents=True, exist_ok=True)
    crews = list(dict.fromkeys(str(hold["record_id"]) for hold in holds))
    still_held = Counter(
        hold["record_id"] for hold in holds if hold["left_sim_time"] is None
    )
    write_emit(
        dest,
        types=(_CREW, _WORKER),
        engine_kinds=(_QUEUE,),
        rows={
            "records__crew": [
                _capacity_row(crew, index, _CREW_UNITS, still_held[crew])
                for index, crew in enumerate(crews)
            ],
            "records__worker": _worker_rows(),
            "records__engine__queue": _queue_rows(crews),
            INTERVAL_TABLE: list(holds),
            "history": _capacity_history("crew", crews, _CREW_UNITS),
        },
        branches=_BRANCHES,
    )


def _timeline_holds() -> list[dict[str, object]]:
    """Every member-timeline edge case, one owner each.

    c001 (claim 33): w001 held twice with equal elements, [10, 20) then
    [30, 40) -- one timeline, one `overlap` pair (B's span 10).
    c002: a closed then an open interval of one member -- B's boundary reads
    as `slice_at`. c003: a lone closed interval of span 5 -- in the `gap` and
    `left_before_join` populations. c004: a lone open interval -- in no
    population. c005: co-joining siblings, w001 and w002 joining at 20 -- two
    timelines. c006: a NULL versus a non-NULL `elem__claim` at one instant --
    two timelines. c007: one member's two holds joining at 12 and 60, on
    either side of a `where` on `joined_sim_time` (a non-identity column).
    """
    return [
        _hold("c001", "w001", "day", 10, 20, 0),
        _hold("c001", "w001", "day", 30, 40, 1),
        _hold("c002", "w001", "night", 10, 20, 0),
        _hold("c002", "w001", "night", 30, None, 1),
        _hold("c003", "w001", "single", 10, 15, 0),
        _hold("c004", "w001", "lone", 50, None, 0),
        _hold("c005", "w001", "pair", 20, 30, 0),
        _hold("c005", "w002", "pair", 20, 30, 1),
        _hold("c006", "w001", None, 40, 45, 0),
        _hold("c006", "w001", "present", 40, 45, 1),
        _hold("c007", "w002", "split", 12, 20, 0),
        _hold("c007", "w002", "split", 60, 80, 1),
    ]


def build_interval_timelines(dest: Path) -> None:
    """Build the conformant, declaration-backed interval emit (Decision 20).

    Written through `write_emit`, so the sidecar's registries and declarations come from
    the one fixture authority. One owner per edge case, every interval with
    `left_sim_time > joined_sim_time` or NULL, `join_index` dense per owner in join
    order, every member a records row:
    - claim 33's shape: one owner holding one member twice with the same element values
      (`join_index` 0 and 1, both closed, B's span >= 2): one timeline, one `overlap`
      pair;
    - a closed then an open interval of one member (B's boundary reads as `slice_at`);
    - a lone closed interval of span >= 2 (`gap` and `left_before_join` populations);
    - a lone open interval (in no population);
    - co-joining siblings: two members joining one owner at one instant (two timelines);
    - a NULL versus a non-NULL element value (two timelines);
    - a pair whose rows fall on either side of a `where` boundary on a non-identity
      column.
    `validate` reports no failing check.

    Args:
        dest: The emit directory; created when absent.
    """
    _write_intervals(dest, _timeline_holds())


JOIN_ORDER_ROW_0: tuple[int, int] = (10, 30)
"""`build_join_order_pair`'s row 0 (`joined_sim_time`, `left_sim_time` L)."""


def build_join_order_pair(dest: Path, row_1_joined: int) -> None:
    """Build claim 34's emit: one owner, one member, rows at `join_index` 0 and 1.

    Row 0 is closed with `left_sim_time` L; row 1 joins at `row_1_joined` (> row 0's
    join). `row_1_joined < L` makes `left_before_join` on row 0 raise its join above
    row 1's (C20 beside C10); `row_1_joined > L` keeps C10 alone. Conformant either way.

    Row 0 is `JOIN_ORDER_ROW_0`; row 1 is open. Both hold w001 with one claim.

    Args:
        dest: The emit directory; created when absent.
        row_1_joined: Row 1's `joined_sim_time`.
    """
    joined, left = JOIN_ORDER_ROW_0
    _write_intervals(
        dest,
        [
            _hold("c001", "w001", "day", joined, left, 0),
            _hold("c001", "w001", "day", row_1_joined, None, 1),
        ],
    )


@dataclass(frozen=True)
class RunCollection:
    """One of `build_run_intervals`' two collections of the same intervals."""

    table: str
    claim: str
    """The column naming the transition that took the hold or queued the wait."""
    member_kind: str
    member_id: str


RUN_HOLDERS = RunCollection(
    table="membership__ward__capacity__holders",
    claim="elem__claim",
    member_kind="member__subject__kind",
    member_id="member__subject__id",
)
"""The wards' holders."""

RUN_WAITERS = RunCollection(
    table="membership__engine__queue__waiters",
    claim="elem__on_acquired_rule",
    member_kind="member__subject__kind",
    member_id="member__subject__id",
)
"""The queues' waiters."""

RUN_CLAIM = "care:waiting:admit"
"""Every interval's claim: a transition of the patients' lifecycle."""

_WARD = TypeDecl(
    name="ward",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    capacity="units",
    queue={"discipline": "fifo", "on_full": "queue"},
    element_columns={
        "capacity__holders": (
            {"name": RUN_HOLDERS.claim, "type": "VARCHAR"},
            *member_columns("subject", ("patient",)),
        )
    },
    temporal_overrides={"capacity__allocated": (False, "slice_only")},
)

_PATIENT = TypeDecl(
    name="patient",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    lifecycles=("care",),
    element_columns={
        "roles__bound": role_elements(),
        "roles__output": role_elements(),
    },
    properties=(
        prop_column(
            "prop__acuity",
            "BIGINT",
            history_tracked=False,
            temporal_class="constant",
            min=1,
            max=5,
        ),
    ),
)

_CARE = LifecycleDecl(
    name="care",
    initial_state="waiting",
    states=(
        StateDecl("waiting"),
        StateDecl("discharged", terminal=True, deactivates_record=False),
    ),
    roles=(),
)

_WAIT_LINE = EngineKindDecl(
    name="engine__queue",
    role="dimension",
    description="A wait line, with its waiters.",
    columns=(),
    element_columns={
        "waiters": (
            {"name": RUN_WAITERS.claim, "type": "VARCHAR"},
            *member_columns("subject", ("patient",)),
        )
    },
)

REQUESTS_TABLE = "records__engine__waiter"
"""The `engine__waiter` requests' table."""

REQUEST_RULE = "care:waiting:book"
"""The `book_rule` of every request that names one."""

_REQUEST = EngineKindDecl(
    name="engine__waiter",
    role="fact",
    description="A request waiting for a booking.",
    columns=(
        prop_column(
            "prop__lifecycle",
            "VARCHAR",
            history_tracked=False,
            temporal_class="constant",
        ),
        prop_column(
            "prop__run", "BIGINT", history_tracked=False, temporal_class="constant"
        ),
        *any_kind_reference_columns(
            "subject", ("patient",), history_tracked=False, temporal_class="constant"
        ),
        prop_column(
            "prop__requested_at",
            "BIGINT",
            history_tracked=False,
            temporal_class="constant",
        ),
        prop_column(
            "prop__book_rule",
            "VARCHAR",
            history_tracked=False,
            temporal_class="constant",
        ),
        prop_column(
            "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
        ),
    ),
)

_REQUESTS: dict[str, tuple[str, int, bool, tuple[tuple[int, str], ...]]] = {
    "r_open": ("steady", 10, True, ((10, "waiting"),)),
    "r_met": ("over", 10, True, ((10, "waiting"), (30, "booked"))),
    "r_ended": ("ended", 10, True, ((10, "waiting"), (55, "cancelled"))),
    "r_cut": ("restart", 60, False, ((60, "waiting"), (95, "booked"))),
}
"""Each request's (patient, `requested_at`, whether it names `REQUEST_RULE`,
`status` series as (sim_time, value)): `r_open` still waits on a patient who
never leaves `waiting`; `r_met` is booked as `over` is discharged; `r_ended`
is cancelled as `ended` is deactivated; `r_cut` names no rule and waits
across `restart`'s discharge at 90."""

REQUEST_IDS: tuple[str, ...] = tuple(_REQUESTS)
"""Every request, in `record_index` order."""

_PATIENT_SERIES: dict[
    str, tuple[tuple[tuple[int, int], ...], tuple[tuple[int, str | None], ...]]
] = {
    "restart": (((0, 1), (50, 2)), ((0, "waiting"), (90, "discharged"))),
    "over": (((0, 1),), ((0, "waiting"), (30, "discharged"))),
    "never": (((0, 0), (70, 1)), ((0, None), (70, "waiting"))),
    "ten": (
        (*((number - 1, number) for number in range(1, 10)), (40, 10)),
        ((0, "waiting"), (20, "discharged"), (40, "waiting"), (60, "discharged")),
    ),
    "dropped": (
        ((0, 1), (40, 2)),
        ((0, "waiting"), (20, "discharged"), (40, "waiting"), (80, "discharged")),
    ),
    "unread": (((0, 1),), ((0, "waiting"), (60, "discharged"))),
    "ended": (((0, 1),), ((0, "waiting"),)),
    "steady": (((0, 1),), ((0, "waiting"),)),
}
"""Each patient's `run__care` and `state__care` series, as (sim_time, value):
`restart` ends run 1 and starts run 2 in one instant, so its state series is
silent there; `ten` restarts each of its first eight runs so."""

RUN_PATIENTS: tuple[str, ...] = tuple(_PATIENT_SERIES)
"""Every patient, in `record_index` order."""

_ENDED_AT = 55
"""When the record of patient `ended` is deactivated, mid-run."""

RUN_SPREAD: tuple[str, ...] = tuple(f"spread_{n:02d}" for n in range(24))
"""Owners each holding `steady` over [35, 60), for a draw over many rows."""

_RUN_INTERVALS: dict[str, tuple[tuple[str, int, int | None], ...]] = {
    "restart_first": (("restart", 10, 40),),
    "restart_second": (("restart", 55, 80),),
    "over_held": (("over", 10, 30),),
    "steady_after": (("steady", 35, 60),),
    "steady_at": (("steady", 30, 60),),
    "steady_long": (("steady", 20, 80),),
    "steady_open": (("steady", 10, None),),
    "ten_ninth": (("ten", 10, 15),),
    "ten_tenth": (("ten", 45, 50),),
    "dropped_second": (("dropped", 45, 70),),
    "unread_held": (("unread", 10, 60),),
    "ended_held": (("ended", 10, 50),),
    "two_runs": (("restart", 10, 50), ("restart", 55, 80)),
    "one_run": (("steady", 10, 20), ("steady", 30, 50)),
    **{owner: (("steady", 35, 60),) for owner in RUN_SPREAD},
}
"""Each owner's intervals, as (patient, joined, left), in join order."""


def _run_patient_row(index: int, patient: str) -> dict[str, object]:
    """A patient's records row, its lifecycle columns read off its series."""
    runs, states = _PATIENT_SERIES[patient]
    entered = max(runs[-1][0], states[-1][0])
    row = {
        **structural_row(patient, index, 0, entered, "listed", None),
        "prop__state__care": states[-1][1],
        "prop__run__care": runs[-1][1],
        "prop__entered__care": entered,
        "prop__acuity": 3,
    }
    if patient == "ended":
        row |= {
            "active": False,
            "deactivated_at": _ENDED_AT,
            "last_mutation_sim_time": _ENDED_AT,
        }
    return row


def _run_rows(collection: RunCollection) -> list[dict[str, object]]:
    """Every interval of `_RUN_INTERVALS` as a row of `collection`."""
    return [
        membership_row(
            owner,
            joined,
            left,
            join_index,
            {
                collection.claim: RUN_CLAIM,
                collection.member_kind: "patient",
                collection.member_id: patient,
            },
        )
        for owner, intervals in _RUN_INTERVALS.items()
        for join_index, (patient, joined, left) in enumerate(intervals)
    ]


def _request_rows() -> list[dict[str, object]]:
    """The `engine__waiter` rows, each made when it was requested."""
    rows = []
    for index, (request, (patient, requested, ruled, statuses)) in enumerate(
        _REQUESTS.items()
    ):
        rows.append(
            {
                **structural_row(
                    request, index, requested, statuses[-1][0], "engine", None
                ),
                "prop__lifecycle": None,
                "prop__run": None,
                "prop__subject": patient,
                "ref_kind__subject": "patient",
                "ref_index__subject": RUN_PATIENTS.index(patient),
                "prop__requested_at": requested,
                "prop__book_rule": REQUEST_RULE if ruled else None,
                "prop__status": statuses[-1][1],
            }
        )
    return rows


def _run_history() -> list[dict[str, object]]:
    """The patients' lifecycle series, the requests' status series and the
    wards' capacity genesis rows."""
    rows = [
        history_row("engine__waiter", request, "status", at, status)
        for request, (_patient, _requested, _ruled, statuses) in _REQUESTS.items()
        for at, status in statuses
    ]
    for patient, (runs, states) in _PATIENT_SERIES.items():
        rows += [
            history_row("patient", patient, "run__care", at, str(number))
            for at, number in runs
        ]
        rows += [
            history_row("patient", patient, "state__care", at, state)
            for at, state in states
        ]
    return rows + _capacity_history("ward", tuple(_RUN_INTERVALS), 1)


def build_run_intervals(dest: Path) -> None:
    """Build the interval rule's emit: patients running the lifecycle `care`,
    held by wards and waiting in queues.

    Every interval of `_RUN_INTERVALS` is written twice, once in each
    `RunCollection`, under a ward and a queue of the owner's name, and each
    request of `_REQUESTS` once. As written, each ends no later than its
    patient's record, the run that took it and, for a wait, the patient's
    stay in `waiting`, so the emit passes `validate`; one act on an interval,
    a request, a patient or a series makes a case of C26.

    Args:
        dest: The emit directory; created when absent.
    """
    dest.mkdir(parents=True, exist_ok=True)
    write_emit(
        dest,
        types=(_PATIENT, _WARD),
        lifecycles=(_CARE,),
        engine_kinds=(_WAIT_LINE, _REQUEST),
        rows={
            "records__patient": [
                _run_patient_row(index, patient)
                for index, patient in enumerate(RUN_PATIENTS)
            ],
            "records__ward": [
                _capacity_row(owner, index, 1, 0)
                for index, owner in enumerate(_RUN_INTERVALS)
            ],
            "records__engine__queue": _queue_rows(tuple(_RUN_INTERVALS)),
            RUN_HOLDERS.table: _run_rows(RUN_HOLDERS),
            RUN_WAITERS.table: _run_rows(RUN_WAITERS),
            REQUESTS_TABLE: _request_rows(),
            "history": _run_history(),
        },
        branches=_BRANCHES,
    )
