"""Three small conformant worlds for the gated-capacity, `rate_per` origin and
shared-queue surfaces, each written through `_support.sidecar_builder.write_emit`
only. No world is a real scenario.

Every world is one trunk sliced at minute 100 with a UTC `runtime` anchor
from 2024-01-01. Every instant below is in minutes (`MINUTE` sim-time units,
nanoseconds). Record ids and the rows each area test asserts against:

`write_gated_world`:

- `server` (dimension type; lifecycle `shift`: `off` initial, `on`; unit
  capacity, fifo queue, `open_when` {shift: [on]}, `on_close` finish/stay):
  s01 (`listed`, record_index 0, queue q01) runs `shift` from 0 in `off`,
  enters `on` at 20 and `off` again at 60, so its `capacity__open` history is
  false at 0, true at 20, false at 60; s02 (`listed`, record_index 1, queue
  q02) stays `off` and its `capacity__open` is false throughout (one history
  row, at 0).
- `desk` (dimension type; ungated unit capacity, fifo queue): d01 (`listed`,
  record_index 0, two units, queue q03).
- `job` (fact type; `arrives:jobs`; constant fixed reference `server`): j01
  (number 0, at 30, server s01).
- `engine__queue`: q01, q02, q03, one per capacity row, created at 0.

`write_rate_per_world`:

- `rider` (dimension type; `listed`; constant `name`): ra (record_index 0,
  `A`) and rb (record_index 1, `B`), both at 0.
- `trip` (fact type; one `rate_per` entry `rate_per:trip_requests`, stream
  `trip_requests`, parent `rider`, link `rider`, `while` null, `scale_by`
  []): in creation order t01 (ra, number 0, at 10), t02 (rb, 0, at 15), t03
  (ra, 1, at 20), t04 (rb, 1, at 25), t05 (ra, 2, at 30).

`write_shared_queue_world`:

- `nurse` and `doctor` (dimension types; unit capacity sharing one fifo queue
  by `shared_by` ["zone", "skill"]; constant `zone` and `skill`): n01 and
  dr01 (`listed`, record_index 0 each, zone `north`, skill `triage`), both on
  queue q01.
- `patient` (fact type; `arrives:patients`): p01 (number 0, at 10) and p02
  (number 1, at 20).
- `engine__queue`: q01 (created 0) with `prop__shared__zone` `north` and
  `prop__shared__skill` `triage`. Its `waiters` (member field `subject` over
  `patient`, `elem__priority`, `elem__acquired_delay` and a NULL
  `elem__on_acquired_rule`): p01 waits from 10 to
  30 with acquired_delay 5 minutes; p02 waits from 20, open, with
  acquired_delay 0.
"""

from __future__ import annotations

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
    reference_columns,
    write_emit,
)
from _support.spanning import constant_property

if TYPE_CHECKING:
    from pathlib import Path

MINUTE = 60_000_000_000
"""One minute in sim-time units (nanoseconds); every world instant is a multiple."""

_TRUNK: tuple[dict[str, object], ...] = (
    {"fork_path": "trunk", "parent": None, "slice_at": 100 * MINUTE, "replication": ""},
)

_RUNTIME: dict[str, object] = {
    "runtime": {"timezone": "UTC", "start_datetime": "2024-01-01T00:00:00+00:00"}
}

_T1 = 20 * MINUTE
_T2 = 60 * MINUTE
"""The gated server s01 opens at t1 and closes at t2."""

_FIFO_QUEUE: dict[str, object] = {"discipline": "fifo", "on_full": "queue"}

_SHIFT = LifecycleDecl(
    name="shift",
    initial_state="off",
    states=(StateDecl("off"), StateDecl("on")),
    roles=(),
)


def _units_row(
    structural: dict[str, object], units: int, queue: tuple[str, int]
) -> dict[str, object]:
    """A unit-capacity row's capacity block, nothing allocated; `queue` is
    (record_id, record_index) of its engine__queue row."""
    return {
        **structural,
        "prop__capacity__units": units,
        "prop__capacity__allocated": 0,
        "prop__capacity__retiring": False,
        "prop__capacity__queue": queue[0],
        "ref_index__capacity__queue": queue[1],
    }


def _units_history(
    kind: str, record_id: str, created: int, units: int, queue: str
) -> list[dict[str, object]]:
    """The creation seeds of a unit-capacity row's tracked capacity columns."""
    return [
        history_row(kind, record_id, "capacity__units", created, str(units)),
        history_row(kind, record_id, "capacity__allocated", created, "0"),
        history_row(kind, record_id, "capacity__queue", created, queue),
    ]


def _queue_row(record_id: str, record_index: int) -> dict[str, object]:
    """One engine__queue row's structural prefix, created at 0."""
    return structural_row(record_id, record_index, 0, 0, "engine", None)


def _server_row(
    structural: dict[str, object], entered: int, queue: tuple[str, int]
) -> dict[str, object]:
    """One server row at the slice: `shift` run 1 in `off`, entered at
    `entered`, closed."""
    return {
        **_units_row(structural, 1, queue),
        "prop__state__shift": "off",
        "prop__run__shift": 1,
        "prop__entered__shift": entered,
        "prop__capacity__open": False,
    }


def _gated_types() -> tuple[TypeDecl, ...]:
    """server (gated), desk (ungated) and job."""
    server = TypeDecl(
        name="server",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        lifecycles=("shift",),
        capacity="units",
        queue=_FIFO_QUEUE,
        open_when={"lifecycle": "shift", "states": ["on"]},
        on_close={"in_hand": "finish", "waiting": "stay"},
        element_columns={
            "roles__bound": role_elements(),
            "roles__output": role_elements(),
            "capacity__holders": member_columns("subject", ("job",)),
        },
    )
    desk = TypeDecl(
        name="desk",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        capacity="units",
        queue=_FIFO_QUEUE,
        element_columns={"capacity__holders": member_columns("subject", ("job",))},
    )
    job = TypeDecl(
        name="job",
        role="fact",
        origins=(OriginDecl("arrives:jobs", "arrives", name="jobs"),),
        properties=reference_columns(
            "server", "server", history_tracked=False, temporal_class="constant"
        ),
    )
    return (server, desk, job)


def _gated_history() -> list[dict[str, object]]:
    """Every tracked series of the gated world, creation seeds included."""
    return [
        *_units_history("desk", "d01", 0, 2, "q03"),
        *_units_history("server", "s01", 0, 1, "q01"),
        history_row("server", "s01", "capacity__open", 0, "false"),
        history_row("server", "s01", "capacity__open", _T1, "true"),
        history_row("server", "s01", "capacity__open", _T2, "false"),
        history_row("server", "s01", "state__shift", 0, "off"),
        history_row("server", "s01", "run__shift", 0, "1"),
        history_row("server", "s01", "state__shift", _T1, "on"),
        history_row("server", "s01", "state__shift", _T2, "off"),
        *_units_history("server", "s02", 0, 1, "q02"),
        history_row("server", "s02", "capacity__open", 0, "false"),
        history_row("server", "s02", "state__shift", 0, "off"),
        history_row("server", "s02", "run__shift", 0, "1"),
    ]


def write_gated_world(dest: Path) -> None:
    """A gated unit-capacity type (`server`, lifecycle `shift` with states
    `off` / `on`, open_when {shift: [on]}, on_close finish/stay) and a job type.
    Two servers: one opens at t1 and closes at t2 (history rows for
    capacity__open false -> true -> false), one never opens. Plus one ungated
    unit-capacity type, so C12 sees both shapes in one emit.

    t1 is minute 20 and t2 minute 60; the module docstring lists every row.

    Args:
        dest: An existing, empty directory.
    """
    write_emit(
        dest,
        types=_gated_types(),
        lifecycles=(_SHIFT,),
        engine_kinds=(
            EngineKindDecl(
                name="engine__queue",
                role="dimension",
                description="A capacity row's request queue",
                columns=(),
            ),
        ),
        rows={
            "history": _gated_history(),
            "records__server": [
                _server_row(
                    structural_row("s01", 0, 0, _T2, "listed", None), _T2, ("q01", 0)
                ),
                _server_row(
                    structural_row("s02", 1, 0, 0, "listed", None), 0, ("q02", 1)
                ),
            ],
            "records__desk": [
                _units_row(
                    structural_row("d01", 0, 0, 0, "listed", None), 2, ("q03", 2)
                ),
            ],
            "records__job": [
                {
                    **structural_row(
                        "j01", 0, 30 * MINUTE, 30 * MINUTE, "arrives:jobs", 0
                    ),
                    "prop__server": "s01",
                    "ref_index__server": 0,
                },
            ],
            "records__engine__queue": [
                _queue_row("q01", 0),
                _queue_row("q02", 1),
                _queue_row("q03", 2),
            ],
        },
        branches=_TRUNK,
        extra=_RUNTIME,
    )


def _trip_row(
    record_id: str, record_index: int, created: int, number: int, rider: tuple[str, int]
) -> dict[str, object]:
    """One trip made at minute `created` by `rider` (record_id, record_index)."""
    return {
        **structural_row(
            record_id,
            record_index,
            created * MINUTE,
            created * MINUTE,
            "rate_per:trip_requests",
            number,
        ),
        "prop__rider": rider[0],
        "ref_index__rider": rider[1],
    }


def write_rate_per_world(dest: Path) -> None:
    """A parent type (`rider`, two records) and a child type (`trip`) with one
    rate_per origin entry (stream `trip_requests`, link `rider`, while null,
    scale_by []). origin_number restarts per rider: rider A's trips 0, 1, 2;
    rider B's trips 0, 1.

    Args:
        dest: An existing, empty directory.
    """
    rider = TypeDecl(
        name="rider",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(constant_property("name", "VARCHAR"),),
    )
    trip = TypeDecl(
        name="trip",
        role="fact",
        origins=(
            OriginDecl(
                "rate_per:trip_requests",
                "rate_per",
                name="trip_requests",
                parent="rider",
                link="rider",
            ),
        ),
    )
    rider_a, rider_b = ("ra", 0), ("rb", 1)
    write_emit(
        dest,
        types=(rider, trip),
        rows={
            "records__rider": [
                {**structural_row("ra", 0, 0, 0, "listed", None), "prop__name": "A"},
                {**structural_row("rb", 1, 0, 0, "listed", None), "prop__name": "B"},
            ],
            "records__trip": [
                _trip_row("t01", 0, 10, 0, rider_a),
                _trip_row("t02", 1, 15, 0, rider_b),
                _trip_row("t03", 2, 20, 1, rider_a),
                _trip_row("t04", 3, 25, 1, rider_b),
                _trip_row("t05", 4, 30, 2, rider_a),
            ],
        },
        branches=_TRUNK,
        extra=_RUNTIME,
    )


def _shared_member(name: str) -> TypeDecl:
    """A unit-capacity type whose queue is shared by `zone` and `skill`."""
    return TypeDecl(
        name=name,
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            constant_property("zone", "VARCHAR"),
            constant_property("skill", "VARCHAR"),
        ),
        capacity="units",
        queue={**_FIFO_QUEUE, "shared_by": ["zone", "skill"]},
        element_columns={"capacity__holders": member_columns("subject", ("patient",))},
    )


def _shared_member_row(record_id: str) -> dict[str, object]:
    """One north/triage row on queue q01."""
    return {
        **_units_row(structural_row(record_id, 0, 0, 0, "listed", None), 1, ("q01", 0)),
        "prop__zone": "north",
        "prop__skill": "triage",
    }


def _waiter(
    joined: int, left: int | None, join_index: int, patient: str, delay: int
) -> dict[str, object]:
    """One q01 waiters interval at priority 0; instants and delay in minutes. It
    names no claim: a patient runs no lifecycle whose transition queued it."""
    return membership_row(
        "q01",
        joined * MINUTE,
        left * MINUTE if left is not None else None,
        join_index,
        {
            "member__subject__kind": "patient",
            "member__subject__id": patient,
            "elem__priority": 0,
            "elem__acquired_delay": delay * MINUTE,
            "elem__on_acquired_rule": None,
        },
    )


def write_shared_queue_world(dest: Path) -> None:
    """Two unit-capacity types sharing one queue by two properties
    (shared_by ["zone", "skill"]); engine__queue carries prop__shared__zone and
    prop__shared__skill; its `waiters` membership carries the waiter element
    columns including elem__acquired_delay (one waiter with a non-zero delay,
    one with 0).

    Args:
        dest: An existing, empty directory.
    """
    queue = EngineKindDecl(
        name="engine__queue",
        role="dimension",
        description="A request queue shared by zone and skill",
        columns=(
            constant_property("shared__zone", "VARCHAR"),
            constant_property("shared__skill", "VARCHAR"),
        ),
        element_columns={
            "waiters": (
                *member_columns("subject", ("patient",)),
                {"name": "elem__priority", "type": "BIGINT"},
                {"name": "elem__acquired_delay", "type": "BIGINT"},
                {"name": "elem__on_acquired_rule", "type": "VARCHAR"},
            ),
        },
    )
    patient = TypeDecl(
        name="patient",
        role="fact",
        origins=(OriginDecl("arrives:patients", "arrives", name="patients"),),
    )
    write_emit(
        dest,
        types=(_shared_member("doctor"), _shared_member("nurse"), patient),
        engine_kinds=(queue,),
        rows={
            "history": [
                *_units_history("doctor", "dr01", 0, 1, "q01"),
                *_units_history("nurse", "n01", 0, 1, "q01"),
            ],
            "records__doctor": [_shared_member_row("dr01")],
            "records__nurse": [_shared_member_row("n01")],
            "records__patient": [
                structural_row(
                    "p01", 0, 10 * MINUTE, 10 * MINUTE, "arrives:patients", 0
                ),
                structural_row(
                    "p02", 1, 20 * MINUTE, 20 * MINUTE, "arrives:patients", 1
                ),
            ],
            "records__engine__queue": [
                {
                    **_queue_row("q01", 0),
                    "prop__shared__zone": "north",
                    "prop__shared__skill": "triage",
                },
            ],
            "membership__engine__queue__waiters": [
                _waiter(10, 30, 0, "p01", 5),
                _waiter(20, None, 1, "p02", 0),
            ],
        },
        branches=_TRUNK,
        extra=_RUNTIME,
    )
