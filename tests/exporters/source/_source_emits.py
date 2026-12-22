"""The builder scaffold of the source exporter's tests: declared-type emits.

Each builder writes one emit through `_support.sidecar_builder.write_emit`
only and returns the emit directory. Every emit stands on a trunk with a UTC
`runtime` anchor from 2024-01-01 (absent only where `build_source_test_emit` is
asked for none). Every kind is a listed-origin dimension type with no lifecycle.

What the base-format contract asks of every scenario:

- Every records row carries `origin` (`listed`) and `origin_number` (NULL),
  and the sidecar carries the `types` registry the builder derives; every
  emit carries a `history` table, empty where the scenario writes none.
- A type's only collections are engine-written, so each scenario's one
  collection (visit `team`, ticket `watchers`, worker `ward`) is its owner's
  `booking__free_list` (`MEMBERS_PROPERTY`), with its own element columns;
  `booking__supply_modulations` is empty. Every booking scalar is
  `slice_only` (`booking__next_opening` overridden) and NULL, so the owner's
  projected and audited columns are unchanged — the omitted booking columns
  draw `slice-only-column-omitted` notices.
- Every membership row carries `join_index`, numbering each owner's rows
  from 0 in join order.
- Every reference target is a declared kind, so the suppressed-update
  scenario declares the `agent` type its tickets' `assignee_id` names, with
  no rows.
- A kind carries `presentation_id` iff `presentation_keys` claims it, so
  `build_source_test_emit`'s `visit` gains a counter claim from 1001 and
  `build_windowed_source_test_emit`'s from 2001.
- Every membership member names a record of a declared kind, so
  `build_windowed_source_test_emit` declares the `actor` type its team
  members name, with act001 and act002 created at 50ms.
- The election emit's mixed-kind member field (`party`, naming a device
  or an order) is the `order` type's `MEMBERS_PROPERTY` (whose member
  field may name two kinds) in place of the old `watchers` collection.
- The value-election events emit's `tags` collection (element `weight`)
  is the `widget` type's `MEMBERS_PROPERTY`.
- The election emit's `order` type carries the same `slice_only`, NULL
  booking scalars as the scenarios above, so its omitted booking columns
  draw `slice-only-column-omitted` notices (7 for `order`) where the old
  fixture drew none; no election test asserts the notice count.

`build_declared_targets_emit` carries the any-kind references (an engine
kind's, the only place the contract writes them) and member fields whose
declared targets the claim tests of referencing columns read.

The value-election events emit's two offset constants
(`_WIDGET_EVENTS_OFFSET_NO_US`, `_WIDGET_EVENTS_OFFSET_WITH_US`) are
module-private: no test imports them.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from _support.emit_rows import (
    history_row,
    member_columns,
    membership_row,
    structural_row,
)
from _support.sidecar_builder import (
    Defect,
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    any_kind_reference_columns,
    key_space,
    partition_key,
    prop_column,
    reference_columns,
    write_emit,
)

from fabulexa_forge.incremental.windows import Window

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    import duckdb
    from _support.sidecar_builder import TemporalClass

MS = 1_000_000  # one "tick" — 1 millisecond in sim-time nanoseconds.

DAY_NS = 86_400 * 1_000_000_000  # one civil day, in sim-time nanoseconds.

MEMBERS_PROPERTY = "booking__free_list"
"""The collection each scenario's membership table is: its owner's
`booking__free_list` (`membership__<owner>__booking__free_list`)."""


def _runtime_anchor(timezone: str) -> dict[str, object]:
    """The `runtime` anchor block: a 2024-01-01 UTC start in `timezone`."""
    return {"timezone": timezone, "start_datetime": "2024-01-01T00:00:00+00:00"}


_RUNTIME = _runtime_anchor("UTC")

LISTED = OriginDecl("listed", "listed")

_BOOKING_SCALARS: dict[str, object] = {
    "prop__booking__slot_interval": 30,
    "prop__booking__horizon": 240,
    "prop__booking__min_lead": None,
    "prop__booking__discipline": "fifo",
    "prop__booking__window": None,
    "prop__booking__next_opening": 60,
    "prop__booking__retiring": False,
}
"""A booking owner's seven booking scalars: the five the contract marks never
NULL set (C24), `min_lead` and `window` NULL."""

_SUPPLY_MODULATION_ELEMENTS: tuple[dict[str, object], ...] = (
    {"name": "elem__at", "type": "BIGINT"},
    {"name": "elem__delta", "type": "BIGINT"},
)


def prop(
    name: str, duckdb_type: str, temporal_class: TemporalClass
) -> dict[str, object]:
    """One `prop__<name>` column; `tracked` alone is history-tracked."""
    return prop_column(
        f"prop__{name}",
        duckdb_type,
        history_tracked=temporal_class == "tracked",
        temporal_class=temporal_class,
    )


def listed_type(
    kind: str,
    properties: Sequence[dict[str, object]],
    *,
    members: Sequence[dict[str, object]] | None = None,
    presentation_id_type: str | None = None,
) -> TypeDecl:
    """One listed-origin dimension type with no lifecycle.

    Args:
        kind: The type name.
        properties: Its author property columns, in declared order.
        members: The element columns of its one collection, or None for a
            type with none. A type with a collection is a booking owner whose
            `MEMBERS_PROPERTY` carries them and whose every booking scalar is
            `slice_only`.
        presentation_id_type: The `presentation_id` type, or None for none.

    Returns:
        The type declaration.
    """
    decl = TypeDecl(
        name=kind,
        role="dimension",
        origins=(LISTED,),
        properties=tuple(properties),
        presentation_id_type=presentation_id_type,
    )
    if members is None:
        return decl
    return replace(
        decl,
        capacity="booking",
        element_columns={
            MEMBERS_PROPERTY: tuple(members),
            "booking__supply_modulations": _SUPPLY_MODULATION_ELEMENTS,
        },
        temporal_overrides={"booking__next_opening": (False, "slice_only")},
    )


def listed_row(
    record_id: str,
    record_index: int,
    created: int,
    last_mutation: int,
    values: Mapping[str, object],
    *,
    deactivated_at: int | None = None,
    presentation_id: object = None,
    booking: bool = False,
) -> dict[str, object]:
    """One listed-origin records row on the trunk.

    Args:
        record_id: `record_id`.
        record_index: `record_index`.
        created: `created_sim_time`.
        last_mutation: `last_mutation_sim_time`.
        values: Every author value column (`prop__<p>`, `ref_index__<p>`).
        deactivated_at: `deactivated_at`; a value also sets `active` False.
        presentation_id: `presentation_id`; the column is written iff not None.
        booking: Whether the row's type is a booking owner (`listed_type`
            with `members`), adding its booking scalars.

    Returns:
        The row mapping, keyed by column name.
    """
    row = {
        **structural_row(
            record_id, record_index, created, last_mutation, LISTED.origin_id, None
        ),
        **values,
    }
    if booking:
        row.update(_BOOKING_SCALARS)
    if deactivated_at is not None:
        row.update(active=False, deactivated_at=deactivated_at)
    if presentation_id is not None:
        row["presentation_id"] = presentation_id
    return row


def members_table(owner: str) -> str:
    """The membership table name of `owner`'s one collection."""
    return f"membership__{owner}__{MEMBERS_PROPERTY}"


def write_source_emit(
    dest: Path,
    types: Sequence[TypeDecl],
    rows: Mapping[str, Sequence[Mapping[str, object]]],
    slice_at: int,
    *,
    with_runtime: bool = True,
    timezone: str = "UTC",
    presentation_keys: Mapping[str, object] | None = None,
    defect: Defect | None = None,
) -> Path:
    """Write the emit on a trunk sliced at `slice_at`.

    Args:
        dest: The emit directory.
        types: The declared types.
        rows: Table name -> rows.
        slice_at: The trunk's `slice_at`.
        with_runtime: Whether the sidecar carries the `runtime` anchor.
        timezone: The anchor's timezone.
        presentation_keys: The sidecar `presentation_keys` block, or None for
            none.
        defect: A named defect applied to the written emit, or None.

    Returns:
        dest.
    """
    extra: dict[str, object] = {}
    if with_runtime:
        extra["runtime"] = _runtime_anchor(timezone)
    if presentation_keys is not None:
        extra["presentation_keys"] = presentation_keys
    write_emit(
        dest,
        types=types,
        rows=rows,
        branches=(
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": slice_at,
                "replication": "",
            },
        ),
        extra=extra,
        defect=defect,
    )
    return dest


def _status_history(
    kind: str, seeds: Sequence[tuple[str, int, str, int]]
) -> list[dict[str, object]]:
    """The creation-seed `status` / `priority` history of each record.

    Args:
        kind: The records kind.
        seeds: (record_id, sim_time, status, priority) per record.

    Returns:
        Two history rows per record: its status, then its priority.
    """
    return [
        row
        for record_id, sim_time, status, priority in seeds
        for row in (
            history_row(kind, record_id, "status", sim_time, status),
            history_row(kind, record_id, "priority", sim_time, str(priority)),
        )
    ]


# ---------------------------------------------------------------------------
# The spanning source scenario
# ---------------------------------------------------------------------------

_TEAM_MEMBERS: tuple[dict[str, object], ...] = (
    {"name": "elem__role_name", "type": "VARCHAR"},
    *member_columns("actor", ("actor",)),
)

_VISIT = listed_type(
    "visit",
    (prop("status", "VARCHAR", "tracked"), prop("priority", "BIGINT", "tracked")),
    members=_TEAM_MEMBERS,
    presentation_id_type="BIGINT",
)
_SHIFT = listed_type(
    "shift",
    (prop("shift_type", "VARCHAR", "constant"), prop("status", "VARCHAR", "tracked")),
)
_LOCATION = listed_type(
    "location",
    (prop("name", "VARCHAR", "constant"), prop("region", "VARCHAR", "constant")),
)
_ORDER = listed_type(
    "order",
    (
        *reference_columns(
            "location_id", "location", history_tracked=False, temporal_class="constant"
        ),
        prop("amount", "DOUBLE", "constant"),
    ),
)
_ACTOR = listed_type(
    "actor",
    (prop("actor_type", "VARCHAR", "constant"), prop("name", "VARCHAR", "constant")),
)

_VISIT_COUNTER_KEYS: dict[str, object] = {
    "visit": {
        "key": partition_key(key_space("counter", prefix="", width=4, start=1001))
    }
}


def _visit_row(
    record_id: str,
    record_index: int,
    last_mutation: int,
    status: str,
    priority: int,
    *,
    deactivated_at: int | None = None,
) -> dict[str, object]:
    """One visit, created at 100ms, `presentation_id` 1001 + record_index."""
    return listed_row(
        record_id,
        record_index,
        100 * MS,
        last_mutation,
        {"prop__status": status, "prop__priority": priority},
        deactivated_at=deactivated_at,
        presentation_id=1001 + record_index,
        booking=True,
    )


def _order_row(
    record_id: str, record_index: int, created: int, amount: float
) -> dict[str, object]:
    """One order, never changed after `created`, naming loc001."""
    return listed_row(
        record_id,
        record_index,
        created,
        created,
        {
            "prop__location_id": "loc001",
            "ref_index__location_id": 0,
            "prop__amount": amount,
        },
    )


def _actor_rows(created: int) -> list[dict[str, object]]:
    """act001 (consultant, Dr. Lee) and act002 (nurse, Nurse Kim), both
    created at `created`."""
    return [
        listed_row(
            "act001",
            0,
            created,
            created,
            {"prop__actor_type": "consultant", "prop__name": "Dr. Lee"},
        ),
        listed_row(
            "act002",
            1,
            created,
            created,
            {"prop__actor_type": "nurse", "prop__name": "Nurse Kim"},
        ),
    ]


def _team_row(
    owner: str,
    interval: tuple[int, int | None],
    join_index: int,
    role_name: str,
    actor_id: str,
) -> dict[str, object]:
    """One visit team row; `interval` is (joined, left or None while open)."""
    joined, left = interval
    return membership_row(
        owner,
        joined,
        left,
        join_index,
        {
            "elem__role_name": role_name,
            "member__actor__kind": "actor",
            "member__actor__id": actor_id,
        },
    )


def build_source_test_emit(tmp_path: Path, with_runtime: bool = True) -> Path:
    """Build the spanning source-mode test emit.

    Scenario (kind -> the declared-table shape a `tables` entry over it takes):
      - visit: tracked (status, priority) -> one `state` table.
          v001: created only (one 'c' event).
          v002: created, then a coincident status+priority change at 150ms.
          v003: created, then deactivated at 200ms with no property change.
      - shift: tracked, with an untracked constant `shift_type`; sh001
          created at 80ms, deactivated at 130ms.
      - location: untracked; loc001 active, loc002 deactivated at 120ms.
      - order: untracked; ord001 carries the constant reference
          `location_id` -> loc001.
      - actor: untracked, a constant `actor_type` (consultant / nurse).
      - visit's `MEMBERS_PROPERTY` (the team): v001's `lead` act001 from
          100ms to 150ms, then `support` act002 from 160ms, open.

    The trunk is sliced at 300ms.

    Args:
        tmp_path: Directory to write the emit artifacts into.
        with_runtime: Whether the sidecar carries a `runtime` anchor block
            (False builds the SourceAnchorRequired fixture).

    Returns:
        tmp_path (the emit directory).
    """
    rows: dict[str, list[dict[str, object]]] = {
        "records__visit": [
            _visit_row("v001", 0, 100 * MS, "open", 1),
            _visit_row("v002", 1, 150 * MS, "closed", 5),
            _visit_row("v003", 2, 200 * MS, "closed", 9, deactivated_at=200 * MS),
        ],
        "records__shift": [
            listed_row(
                "sh001",
                0,
                80 * MS,
                130 * MS,
                {"prop__shift_type": "day", "prop__status": "closed"},
                deactivated_at=130 * MS,
            ),
        ],
        "records__location": [
            listed_row(
                "loc001",
                0,
                50 * MS,
                50 * MS,
                {"prop__name": "Ward A", "prop__region": "North"},
            ),
            listed_row(
                "loc002",
                1,
                50 * MS,
                120 * MS,
                {"prop__name": "Ward B", "prop__region": "South"},
                deactivated_at=120 * MS,
            ),
        ],
        "records__order": [
            _order_row("ord001", 0, 60 * MS, 250.5),
        ],
        "records__actor": _actor_rows(70 * MS),
        "history": [
            *_status_history(
                "visit",
                (
                    ("v001", 100 * MS, "open", 1),
                    ("v002", 100 * MS, "open", 1),
                    ("v003", 100 * MS, "closed", 9),
                ),
            ),
            history_row("visit", "v002", "status", 150 * MS, "closed"),
            history_row("visit", "v002", "priority", 150 * MS, "5"),
            history_row("shift", "sh001", "status", 80 * MS, "closed"),
        ],
        members_table("visit"): [
            _team_row("v001", (100 * MS, 150 * MS), 0, "lead", "act001"),
            _team_row("v001", (160 * MS, None), 1, "support", "act002"),
        ],
    }
    return write_source_emit(
        tmp_path,
        (_VISIT, _SHIFT, _LOCATION, _ORDER, _ACTOR),
        rows,
        300 * MS,
        with_runtime=with_runtime,
        presentation_keys=_VISIT_COUNTER_KEYS,
    )


def build_empty_source_emit(tmp_path: Path) -> Path:
    """Build a single-type emit (`location`) that materializes zero rows,
    sliced at 100ms. With no row, the trunk appears in no table (C8's one
    finding on this emit, as on the old one).

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory).
    """
    return write_source_emit(tmp_path, (_LOCATION,), {}, 100 * MS)


# ---------------------------------------------------------------------------
# Windowed and day-scale scenarios
# ---------------------------------------------------------------------------


def windowed_test_windows() -> tuple[Window, Window, Window]:
    """The three sim-time windows `build_windowed_source_test_emit`'s activity
    is split across: [0, 100ms), [100ms, 200ms), [200ms, 300ms).
    """
    return (
        Window(index=0, start_ns=0, end_ns=100 * MS, label="w00000"),
        Window(index=1, start_ns=100 * MS, end_ns=200 * MS, label="w00001"),
        Window(index=2, start_ns=200 * MS, end_ns=300 * MS, label="w00002"),
    )


def build_windowed_source_test_emit(tmp_path: Path) -> Path:
    """Build a source-mode test emit spanning the three `windowed_test_windows`,
    sliced at 300ms.

    Scenario, one tracked type, one untracked referencing type, one plain
    untracked type, plus a junction, activity split across all three
    windows:
      - visit (tracked -> `state`; `presentation_id` 2001 + record_index):
          v001 created in w0 (50ms), status 'closed' in w1 (120ms) ('c' then
          'u'); v002 created in w1 (150ms), deactivated in w2 (250ms) ('c'
          then 'd'); v003 created in w2 (220ms) only ('c').
      - order (untracked -> `state`): one row's last_mutation_sim_time
          lands in each window (ord001 60ms, ord002 130ms, ord003 240ms),
          each naming loc001.
      - location (untracked -> `state`): always a full snapshot regardless
          of window; loc001 created at 50ms, loc002 created at 150ms and
          deactivated at 220ms.
      - actor: act001 and act002, created at 50ms — the team's members.
      - visit's `MEMBERS_PROPERTY` (the team, extract-on-change): v001's
          `lead` act001 joins in w0 (60ms) and leaves in w1 (130ms); v002's
          `support` act001 joins in w0 (60ms) and never leaves; v003's
          `temp` act002 joins and leaves within w2 (220ms, 260ms).

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory).
    """
    rows = {
        "records__visit": [
            listed_row(
                "v001",
                0,
                50 * MS,
                120 * MS,
                {"prop__status": "closed", "prop__priority": 1},
                presentation_id=2001,
                booking=True,
            ),
            listed_row(
                "v002",
                1,
                150 * MS,
                250 * MS,
                {"prop__status": "open", "prop__priority": 3},
                deactivated_at=250 * MS,
                presentation_id=2002,
                booking=True,
            ),
            listed_row(
                "v003",
                2,
                220 * MS,
                220 * MS,
                {"prop__status": "pending", "prop__priority": 9},
                presentation_id=2003,
                booking=True,
            ),
        ],
        "records__order": [
            _order_row("ord001", 0, 60 * MS, 100.0),
            _order_row("ord002", 1, 130 * MS, 200.0),
            _order_row("ord003", 2, 240 * MS, 300.0),
        ],
        "records__location": [
            listed_row(
                "loc001",
                0,
                50 * MS,
                50 * MS,
                {"prop__name": "Ward A", "prop__region": "North"},
            ),
            listed_row(
                "loc002",
                1,
                150 * MS,
                220 * MS,
                {"prop__name": "Ward B", "prop__region": "South"},
                deactivated_at=220 * MS,
            ),
        ],
        "records__actor": _actor_rows(50 * MS),
        "history": [
            *_status_history(
                "visit",
                (
                    ("v001", 50 * MS, "open", 1),
                    ("v002", 150 * MS, "open", 3),
                    ("v003", 220 * MS, "pending", 9),
                ),
            ),
            history_row("visit", "v001", "status", 120 * MS, "closed"),
        ],
        members_table("visit"): [
            _team_row("v001", (60 * MS, 130 * MS), 0, "lead", "act001"),
            _team_row("v003", (220 * MS, 260 * MS), 0, "temp", "act002"),
            _team_row("v002", (60 * MS, None), 0, "support", "act001"),
        ],
    }
    return write_source_emit(
        tmp_path,
        (_VISIT, _ORDER, _LOCATION, _ACTOR),
        rows,
        300 * MS,
        presentation_keys={
            "visit": {
                "key": partition_key(
                    key_space("counter", prefix="", width=4, start=2001)
                )
            }
        },
    )


def build_day_scale_source_emit(tmp_path: Path) -> Path:
    """Build a `mode: source` emit spanning three calendar-day windows.

    One tracked type, `widget` (a `state` table), anchored at
    2024-01-01T00:00:00 UTC: w001 created day 0 (name 'alpha'), w002 created
    day 1 ('beta'), w001's name changes day 2 ('alpha2'). `slice_at` sits
    exactly on the day-3 boundary, so window index 3 is an empty emitted
    window and index 4 drains.

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory).
    """
    tmp_path.mkdir(parents=True, exist_ok=True)
    widget = listed_type("widget", (prop("name", "VARCHAR", "tracked"),))
    rows = {
        "records__widget": [
            listed_row("w001", 0, 0, 2 * DAY_NS, {"prop__name": "alpha2"}),
            listed_row("w002", 1, DAY_NS, DAY_NS, {"prop__name": "beta"}),
        ],
        "history": [
            history_row("widget", "w001", "name", 0, "alpha"),
            history_row("widget", "w001", "name", 2 * DAY_NS, "alpha2"),
            history_row("widget", "w002", "name", DAY_NS, "beta"),
        ],
    }
    return write_source_emit(tmp_path, (widget,), rows, 3 * DAY_NS)


# ---------------------------------------------------------------------------
# slice_only scenarios
# ---------------------------------------------------------------------------


def build_slice_only_source_emit(tmp_path: Path) -> Path:
    """Build an emit whose sole tracked type (`patient`) carries one
    non-exempt `slice_only` property (`loyalty_tier`) beside a tracked one
    (`status`) — the column-projection-only invariance fixture.

    Scenario: p001 created at 100ms only ('c'); p002 created at 100ms, its
    status changing to 'closed' at 150ms ('c' then 'u'). Both carry a
    `loyalty_tier` set at creation (gold / silver). Sliced at 300ms.

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory).
    """
    patient = listed_type(
        "patient",
        (
            prop("status", "VARCHAR", "tracked"),
            prop("loyalty_tier", "VARCHAR", "slice_only"),
        ),
    )
    rows = {
        "records__patient": [
            listed_row(
                "p001",
                0,
                100 * MS,
                100 * MS,
                {"prop__status": "open", "prop__loyalty_tier": "gold"},
            ),
            listed_row(
                "p002",
                1,
                100 * MS,
                150 * MS,
                {"prop__status": "closed", "prop__loyalty_tier": "silver"},
            ),
        ],
        "history": [
            history_row("patient", "p001", "status", 100 * MS, "open"),
            history_row("patient", "p002", "status", 100 * MS, "open"),
            history_row("patient", "p002", "status", 150 * MS, "closed"),
        ],
    }
    return write_source_emit(tmp_path, (patient,), rows, 300 * MS)


def build_degenerate_slice_only_source_emit(tmp_path: Path) -> Path:
    """Build an emit whose sole untracked type (`member`)'s every property is
    a non-exempt `slice_only` column (`tier`) — the degenerate-unit fixture:
    mem001, created at 10ms, tier bronze; sliced at 20ms.

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory).
    """
    member = listed_type("member", (prop("tier", "VARCHAR", "slice_only"),))
    rows = {
        "records__member": [
            listed_row("mem001", 0, 10 * MS, 10 * MS, {"prop__tier": "bronze"}),
        ],
    }
    return write_source_emit(tmp_path, (member,), rows, 20 * MS)


# ---------------------------------------------------------------------------
# declare_keys scenario
# ---------------------------------------------------------------------------


def build_source_keys_emit(tmp_path: Path) -> Path:
    """Build a `declare_keys` engine-test emit spanning a tracked type, an
    untracked type, and a junction, sliced at 300ms.

    - visit: tracked `status`; a `record_index`-class `presentation_keys`
        claim (v001, presentation_id 1001, created at 100ms); its
        `MEMBERS_PROPERTY` (a `junction` table, never keyed) holds act001
        from 100ms, open.
    - actor: untracked constant `actor_type`; a `record_index`-class claim
        (act001 2001 consultant, act002 2002 nurse, created at 70ms).

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory).
    """
    visit = listed_type(
        "visit",
        (prop("status", "VARCHAR", "tracked"),),
        members=member_columns("actor", ("actor",)),
        presentation_id_type="BIGINT",
    )
    actor = listed_type(
        "actor",
        (prop("actor_type", "VARCHAR", "constant"),),
        presentation_id_type="BIGINT",
    )
    rows = {
        "records__visit": [
            listed_row(
                "v001",
                0,
                100 * MS,
                100 * MS,
                {"prop__status": "open"},
                presentation_id=1001,
                booking=True,
            ),
        ],
        "records__actor": [
            listed_row(
                "act001",
                0,
                70 * MS,
                70 * MS,
                {"prop__actor_type": "consultant"},
                presentation_id=2001,
            ),
            listed_row(
                "act002",
                1,
                70 * MS,
                70 * MS,
                {"prop__actor_type": "nurse"},
                presentation_id=2002,
            ),
        ],
        "history": [history_row("visit", "v001", "status", 100 * MS, "open")],
        members_table("visit"): [
            membership_row(
                "v001",
                100 * MS,
                None,
                0,
                {"member__actor__kind": "actor", "member__actor__id": "act001"},
            ),
        ],
    }
    record_index_claim = {
        "key": partition_key(key_space("record_index", prefix="", width=4, start=1))
    }
    return write_source_emit(
        tmp_path,
        (visit, actor),
        rows,
        300 * MS,
        presentation_keys={"actor": record_index_claim, "visit": record_index_claim},
    )


# ---------------------------------------------------------------------------
# Junction owner selection
# ---------------------------------------------------------------------------


def build_source_junction_selection_emit(tmp_path: Path) -> Path:
    """Build an emit for junction owner selection: two `worker` owners
    differing by constant `worker_type` and `region`, each with one interval
    of its `MEMBERS_PROPERTY` (the ward, element `desk`), sliced at 300ms.

    - w1 (day, region=east, created at 50ms): desk A, joined 60ms, left
        120ms.
    - w2 (night, region=west, created at 50ms): desk B, joined 130ms, open.

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory).
    """
    worker = listed_type(
        "worker",
        (
            prop("worker_type", "VARCHAR", "constant"),
            prop("region", "VARCHAR", "constant"),
        ),
        members=({"name": "elem__desk", "type": "VARCHAR"},),
    )
    rows = {
        "records__worker": [
            listed_row(
                "w1",
                0,
                50 * MS,
                50 * MS,
                {"prop__worker_type": "day", "prop__region": "east"},
                booking=True,
            ),
            listed_row(
                "w2",
                1,
                50 * MS,
                50 * MS,
                {"prop__worker_type": "night", "prop__region": "west"},
                booking=True,
            ),
        ],
        members_table("worker"): [
            membership_row("w1", 60 * MS, 120 * MS, 0, {"elem__desk": "A"}),
            membership_row("w2", 130 * MS, None, 0, {"elem__desk": "B"}),
        ],
    }
    return write_source_emit(tmp_path, (worker,), rows, 300 * MS)


# ---------------------------------------------------------------------------
# Event-log scenarios
# ---------------------------------------------------------------------------

_TICKET_PROPERTIES: tuple[dict[str, object], ...] = (
    prop("ticket_type", "VARCHAR", "constant"),
    prop("status", "VARCHAR", "tracked"),
    prop("priority", "BIGINT", "tracked"),
    *reference_columns(
        "assignee_id", "agent", history_tracked=False, temporal_class="constant"
    ),
)
_TICKET = listed_type("ticket", _TICKET_PROPERTIES)
_AGENT = listed_type("agent", (prop("name", "VARCHAR", "constant"),))


def _ticket_row(
    record_id: str,
    record_index: int,
    created: int,
    last_mutation: int,
    values: tuple[str, str, int, str | None, int | None],
    *,
    deactivated_at: int | None = None,
    booking: bool = False,
) -> dict[str, object]:
    """One ticket row.

    Args:
        record_id: `record_id`.
        record_index: `record_index`.
        created: `created_sim_time`.
        last_mutation: `last_mutation_sim_time`.
        values: (ticket_type, status, priority, assignee_id,
            ref_index__assignee_id).
        deactivated_at: `deactivated_at`, or None while active.
        booking: Whether the ticket type is the watchers' booking owner.

    Returns:
        The row mapping.
    """
    ticket_type, status, priority, assignee, assignee_index = values
    return listed_row(
        record_id,
        record_index,
        created,
        last_mutation,
        {
            "prop__ticket_type": ticket_type,
            "prop__status": status,
            "prop__priority": priority,
            "prop__assignee_id": assignee,
            "ref_index__assignee_id": assignee_index,
        },
        deactivated_at=deactivated_at,
        booking=booking,
    )


def _agent_row(record_id: str, record_index: int, name: str) -> dict[str, object]:
    """One agent, created at 50ms."""
    return listed_row(record_id, record_index, 50 * MS, 50 * MS, {"prop__name": name})


def build_events_test_emit(tmp_path: Path) -> Path:
    """Build the event-log render test emit (`events.py`), sliced at 300ms.

    - ticket: tracked, a constant `ticket_type` (bug/feature), a constant
        reference `assignee_id` -> agent:
          t001 (bug): created@100ms status=open priority=1 assignee=agent_a;
              status-only update @150ms ("closed"), then priority-only update
              @200ms (5) — two independent update markers.
          t002 (bug): created@100ms status=open priority=2 assignee=agent_b;
              no further changes; deactivated@180ms.
          t003 (feature): created@120ms status=pending priority=9,
              assignee=NULL; never changes; stays active.
    - agent: untracked: agent_a (record_index 0, 'Alice'), agent_b
        (record_index 1, 'Bob') — the reference-property and member-field
        translation target.
    - ticket's `MEMBERS_PROPERTY` (the watchers): t001's closed interval
        (agent_a, joined 110ms / left 170ms, note 'urgent') and still-open
        interval (agent_b, joined 180ms, note 'fyi') — a scalar (`note`) and
        a reference (`party`) field.

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory).
    """
    ticket = listed_type(
        "ticket",
        _TICKET_PROPERTIES,
        members=(
            {"name": "elem__note", "type": "VARCHAR"},
            *member_columns("party", ("agent",)),
        ),
    )
    rows = {
        "records__ticket": [
            _ticket_row(
                "t001",
                0,
                100 * MS,
                200 * MS,
                ("bug", "closed", 5, "agent_a", 0),
                booking=True,
            ),
            _ticket_row(
                "t002",
                1,
                100 * MS,
                180 * MS,
                ("bug", "open", 2, "agent_b", 1),
                deactivated_at=180 * MS,
                booking=True,
            ),
            _ticket_row(
                "t003",
                2,
                120 * MS,
                120 * MS,
                ("feature", "pending", 9, None, None),
                booking=True,
            ),
        ],
        "records__agent": [
            _agent_row("agent_a", 0, "Alice"),
            _agent_row("agent_b", 1, "Bob"),
        ],
        "history": [
            *_status_history(
                "ticket",
                (
                    ("t001", 100 * MS, "open", 1),
                    ("t002", 100 * MS, "open", 2),
                    ("t003", 120 * MS, "pending", 9),
                ),
            ),
            history_row("ticket", "t001", "status", 150 * MS, "closed"),
            history_row("ticket", "t001", "priority", 200 * MS, "5"),
        ],
        members_table("ticket"): [
            membership_row(
                "t001",
                110 * MS,
                170 * MS,
                0,
                {
                    "elem__note": "urgent",
                    "member__party__kind": "agent",
                    "member__party__id": "agent_a",
                },
            ),
            membership_row(
                "t001",
                180 * MS,
                None,
                1,
                {
                    "elem__note": "fyi",
                    "member__party__kind": "agent",
                    "member__party__id": "agent_b",
                },
            ),
        ],
    }
    return write_source_emit(tmp_path, (ticket, _AGENT), rows, 300 * MS)


def build_event_tie_test_emit(tmp_path: Path) -> Path:
    """Build an emit whose sole ticket's update and deactivation coincide,
    sliced at 300ms.

    The event-log render derives each before-image from a per-record LAG over
    the row-state-events fold; a record that changes and is deactivated at
    the SAME sim_time yields two fold events at one instant, so the lag
    window's ORDER BY must break the tie on `event_class`.

    - ticket: t900 (bug), created@100ms status=open priority=1
        assignee=agent_a; status changes to 'closed' @150ms; deactivated
        @150ms — the tie.
    - agent: agent_a, the reference target of `assignee_id`.

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory).
    """
    rows = {
        "records__ticket": [
            _ticket_row(
                "t900",
                0,
                100 * MS,
                150 * MS,
                ("bug", "closed", 1, "agent_a", 0),
                deactivated_at=150 * MS,
            ),
        ],
        "records__agent": [_agent_row("agent_a", 0, "Alice")],
        "history": [
            history_row("ticket", "t900", "status", 100 * MS, "open"),
            history_row("ticket", "t900", "priority", 100 * MS, "1"),
            history_row("ticket", "t900", "status", 150 * MS, "closed"),
        ],
    }
    return write_source_emit(tmp_path, (_TICKET, _AGENT), rows, 300 * MS)


def build_event_log_suppressed_update_test_emit(tmp_path: Path) -> Path:
    """Build an emit whose sole audited property is once reasserted at its
    current value — a genuine no-op history write — sliced at 300ms.

    - ticket: t600 (bug), created@100ms status=open priority=1; status
        changes to 'closed'@150ms (kept); status reasserted 'closed'@180ms
        (no-op, dropped); deactivated@250ms. t601 (bug): created@120ms
        status=pending priority=9; never changes; stays active. Neither
        names an assignee.
    - agent: declared, no rows (the `assignee_id` target).

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory).
    """
    rows = {
        "records__ticket": [
            _ticket_row(
                "t600",
                0,
                100 * MS,
                180 * MS,
                ("bug", "closed", 1, None, None),
                deactivated_at=250 * MS,
            ),
            _ticket_row(
                "t601", 1, 120 * MS, 120 * MS, ("bug", "pending", 9, None, None)
            ),
        ],
        "history": [
            *_status_history("ticket", (("t600", 100 * MS, "open", 1),)),
            history_row("ticket", "t600", "status", 150 * MS, "closed"),
            history_row("ticket", "t600", "status", 180 * MS, "closed"),
            *_status_history("ticket", (("t601", 120 * MS, "pending", 9),)),
        ],
    }
    return write_source_emit(tmp_path, (_TICKET, _AGENT), rows, 300 * MS)


GAUGE_KIND = "gauge"
"""The listed type whose tracked DOUBLE `amount` a `decimal` election
renders."""


def build_elected_amount_emit(tmp_path: Path) -> Path:
    """Build an emit whose one tracked DOUBLE property changes twice, sliced
    at 300ms — the records arm's elected-`changes` scenario.

    - gauge: g01 created@100ms amount=12.3456; updated@150ms 45.6789;
        updated@200ms 45.6791 (a raw change rounding to the same
        `decimal: [6, 3]` text, "45.679", as the prior value).

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory).
    """
    gauge = listed_type(GAUGE_KIND, (prop("amount", "DOUBLE", "tracked"),))
    rows = {
        f"records__{GAUGE_KIND}": [
            listed_row("g01", 0, 100 * MS, 200 * MS, {"prop__amount": 45.6791})
        ],
        "history": [
            history_row(GAUGE_KIND, "g01", "amount", sim_time, value)
            for sim_time, value in (
                (100 * MS, "12.3456"),
                (150 * MS, "45.6789"),
                (200 * MS, "45.6791"),
            )
        ],
    }
    return write_source_emit(tmp_path, (gauge,), rows, 300 * MS)


# ---------------------------------------------------------------------------
# Referencing columns over declared targets
# ---------------------------------------------------------------------------

PAIRING_KIND = "engine__pairing"
"""The engine kind whose any-kind references and `slots` member fields the
declared-targets emit exercises."""

PAIRING_SLOTS_TABLE = f"membership__{PAIRING_KIND}__slots"
"""The `engine__pairing` `slots` collection's membership table."""

_ALPHA = listed_type("alpha", (prop("name", "VARCHAR", "constant"),))
_BETA = listed_type("beta", (prop("name", "VARCHAR", "constant"),))

_PAIRING = EngineKindDecl(
    name=PAIRING_KIND,
    role="fact",
    description="A pairing naming alphas and betas",
    columns=(
        *any_kind_reference_columns(
            "pick", ("alpha", "beta"), history_tracked=False, temporal_class="constant"
        ),
        *any_kind_reference_columns(
            "solo", ("alpha",), history_tracked=False, temporal_class="constant"
        ),
        *any_kind_reference_columns(
            "none", (), history_tracked=False, temporal_class="constant"
        ),
    ),
    element_columns={
        "slots": (
            *member_columns("one", ("alpha",)),
            *member_columns("mixed", ("alpha", "beta")),
        )
    },
)


def _link_reference(
    name: str, target: tuple[str, str, int] | None
) -> dict[str, object]:
    """One any-kind reference's three cells; `target` is (kind, record_id,
    record_index) or None."""
    if target is None:
        return {
            f"prop__{name}": None,
            f"ref_kind__{name}": None,
            f"ref_index__{name}": None,
        }
    kind, record_id, record_index = target
    return {
        f"prop__{name}": record_id,
        f"ref_kind__{name}": kind,
        f"ref_index__{name}": record_index,
    }


def _link_row(
    record_id: str,
    record_index: int,
    pick: tuple[str, str, int] | None,
    solo: tuple[str, str, int] | None,
) -> dict[str, object]:
    """One engine__pairing row created at 10ms; `none` is always NULL."""
    return {
        **structural_row(record_id, record_index, 10 * MS, 10 * MS, "engine", None),
        **_link_reference("pick", pick),
        **_link_reference("solo", solo),
        **_link_reference("none", None),
    }


def _slot_row(
    owner: str,
    join_index: int,
    one: tuple[str, str],
    mixed: tuple[str, str],
) -> dict[str, object]:
    """One open `slots` row joined at 20ms; `one` / `mixed` are (kind,
    record_id)."""
    return membership_row(
        owner,
        20 * MS,
        None,
        join_index,
        {
            "member__one__kind": one[0],
            "member__one__id": one[1],
            "member__mixed__kind": mixed[0],
            "member__mixed__id": mixed[1],
        },
    )


def _undeclared_kind_cells(conn: duckdb.DuckDBPyConnection) -> None:
    """Write kind cells naming a kind outside each column's declared targets."""
    conn.execute(
        f'UPDATE "records__{PAIRING_KIND}" SET "ref_kind__pick" = \'gamma\','
        " \"prop__pick\" = 'g01', \"ref_kind__solo\" = 'beta',"
        " \"prop__solo\" = 'b01', \"ref_kind__none\" = 'alpha',"
        " \"prop__none\" = 'a01' WHERE \"record_id\" = 'l02'"
    )
    conn.execute(
        f'UPDATE "{PAIRING_SLOTS_TABLE}" SET "member__one__kind" = \'beta\','
        " \"member__one__id\" = 'b01', \"member__mixed__kind\" = 'gamma',"
        " \"member__mixed__id\" = 'g01'"
        ' WHERE "record_id" = \'l01\' AND "join_index" = 0'
    )


UNDECLARED_KIND_CELLS = Defect(
    name="undeclared_kind_cells", database=_undeclared_kind_cells
)
"""The declared-targets emit's undeclared-kind defect: l02's `pick` names
`gamma:g01`, its one-target `solo` names `beta:b01`, its empty-target `none`
names `alpha:a01`; l01's `slots` row at `join_index` 0 names `beta:b01` in
`one` (declared `alpha`) and `gamma:g01` in `mixed`."""


def build_declared_targets_emit(tmp_path: Path, defect: Defect | None = None) -> Path:
    """Build an emit of referencing columns over declared targets.

    - alpha: a01 (record_index 0), a02 (1); beta: b01 (0); listed, created
      at 0.
    - engine__pairing (fact engine kind, created at 10ms): any-kind `pick` over
      alpha and beta, any-kind `solo` over alpha alone, any-kind `none` with
      empty `references_kinds` (NULL on every row). l01 picks alpha:a02,
      solo alpha:a01; l02 picks beta:b01, solo NULL; l03 picks alpha:a01,
      solo alpha:a02.
    - `slots` (member field `one` over alpha, `mixed` over alpha and beta),
      every row joined at 20ms and open: l01 at `join_index` 0 (one
      alpha:a01, mixed beta:b01) and 1 (one alpha:a02, mixed alpha:a02);
      l03 eleven identical rows (one and mixed alpha:a01) at `join_index`
      0..10, which as text sorts 10 before 2.

    Sliced at 100ms, with the UTC `runtime` anchor.

    Args:
        tmp_path: Directory to write the emit artifacts into.
        defect: A named defect (`UNDECLARED_KIND_CELLS`), or None.

    Returns:
        tmp_path (the emit directory).
    """
    rows = {
        "records__alpha": [
            listed_row("a01", 0, 0, 0, {"prop__name": "first"}),
            listed_row("a02", 1, 0, 0, {"prop__name": "second"}),
        ],
        "records__beta": [listed_row("b01", 0, 0, 0, {"prop__name": "only"})],
        f"records__{PAIRING_KIND}": [
            _link_row("l01", 0, ("alpha", "a02", 1), ("alpha", "a01", 0)),
            _link_row("l02", 1, ("beta", "b01", 0), None),
            _link_row("l03", 2, ("alpha", "a01", 0), ("alpha", "a02", 1)),
        ],
        PAIRING_SLOTS_TABLE: [
            _slot_row("l01", 0, ("alpha", "a01"), ("beta", "b01")),
            _slot_row("l01", 1, ("alpha", "a02"), ("alpha", "a02")),
            *(
                _slot_row("l03", join_index, ("alpha", "a01"), ("alpha", "a01"))
                for join_index in range(11)
            ),
        ],
    }
    write_emit(
        tmp_path,
        types=(_ALPHA, _BETA),
        engine_kinds=(_PAIRING,),
        rows=rows,
        branches=(
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": 100 * MS,
                "replication": "",
            },
        ),
        extra={"runtime": _RUNTIME},
        defect=defect,
    )
    return tmp_path


REBOOKING_KIND = "engine__booking"
"""The engine kind whose any-kind `rebooked_to` is slice_only."""

_REBOOKING = EngineKindDecl(
    name=REBOOKING_KIND,
    role="fact",
    description="A booking a rebooking can redirect",
    columns=any_kind_reference_columns(
        "rebooked_to", ("alpha",), history_tracked=False, temporal_class="slice_only"
    ),
)


def build_slice_only_kind_column_emit(tmp_path: Path) -> Path:
    """Build an emit whose one engine kind carries a slice_only any-kind
    reference: `engine__booking.rebooked_to` over `alpha` (the contract's
    rebooking column), so its `ref_kind__rebooked_to` sits beside a
    slice_only sibling. No rows; the UTC `runtime` anchor.

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory).
    """
    write_emit(
        tmp_path,
        types=(_ALPHA,),
        engine_kinds=(_REBOOKING,),
        rows={},
        extra={"runtime": _RUNTIME},
    )
    return tmp_path


# ---------------------------------------------------------------------------
# The event log's any-kind pairs and null-valued entries
# ---------------------------------------------------------------------------

OCCURRENCE_KIND = "engine__occurrence"
"""The engine kind whose tracked any-kind `at` changes kind under one id
text."""

_OCCURRENCE = EngineKindDecl(
    name=OCCURRENCE_KIND,
    role="fact",
    description="An occurrence between alphas and betas",
    columns=(
        *any_kind_reference_columns(
            "at", ("alpha", "beta"), history_tracked=True, temporal_class="tracked"
        ),
        prop("note", "VARCHAR", "tracked"),
    ),
)


def build_kind_change_emit(tmp_path: Path) -> Path:
    """Build an emit whose any-kind reference changes kind but not id text.

    - alpha: x01 (record_index 0); beta: x01 (record_index 0) — one id text
      in two kinds; listed, created at 0.
    - engine__occurrence (fact engine kind, created at 10ms): tracked any-kind `at`
      over alpha and beta, tracked `note`. h01's `at` names `alpha:x01` at
      10ms then `beta:x01` at 20ms (the kind changes, the id text does
      not); its `note` is `a` at 10ms and `b` at 30ms (an update changing
      neither half of `at`).

    Sliced at 100ms, with the UTC `runtime` anchor.

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory).
    """
    rows = {
        "records__alpha": [listed_row("x01", 0, 0, 0, {"prop__name": "alpha x"})],
        "records__beta": [listed_row("x01", 0, 0, 0, {"prop__name": "beta x"})],
        f"records__{OCCURRENCE_KIND}": [
            {
                **structural_row("h01", 0, 10 * MS, 30 * MS, "engine", None),
                "prop__at": "x01",
                "ref_kind__at": "beta",
                "ref_index__at": 0,
                "prop__note": "b",
            }
        ],
        "history": [
            history_row(OCCURRENCE_KIND, "h01", "at", 10 * MS, "alpha:x01"),
            history_row(OCCURRENCE_KIND, "h01", "note", 10 * MS, "a"),
            history_row(OCCURRENCE_KIND, "h01", "at", 20 * MS, "beta:x01"),
            history_row(OCCURRENCE_KIND, "h01", "note", 30 * MS, "b"),
        ],
    }
    write_emit(
        tmp_path,
        types=(_ALPHA, _BETA),
        engine_kinds=(_OCCURRENCE,),
        rows=rows,
        branches=(
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": 100 * MS,
                "replication": "",
            },
        ),
        extra={"runtime": _RUNTIME},
    )
    return tmp_path


_GUEST = listed_type(
    "guest",
    (
        prop("name", "VARCHAR", "constant"),
        prop("nickname", "VARCHAR", "constant"),
        prop("status", "VARCHAR", "tracked"),
    ),
    members=({"name": "elem__note", "type": "VARCHAR"},),
)


def build_null_audited_emit(tmp_path: Path) -> Path:
    """Build an emit with a null-valued audited property and null-valued
    membership fields, sliced at 100ms.

    - guest (listed type; constant `name` and `nickname`, tracked
      `status`): g01 (created 10ms, nickname NULL) `in` then `out` at
      30ms; g02 (created 20ms, nickname `gee`) `in`, never changing.
    - guest's `MEMBERS_PROPERTY` (scalar field `note`): g01 joins at 15ms
      with note NULL and leaves at 40ms; g01 joins at 25ms with note `vip`,
      open — a join and a leave of a NULL field beside a valued one.

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory).
    """
    rows = {
        "records__guest": [
            listed_row(
                "g01",
                0,
                10 * MS,
                30 * MS,
                {"prop__name": "Ann", "prop__nickname": None, "prop__status": "out"},
                booking=True,
            ),
            listed_row(
                "g02",
                1,
                20 * MS,
                20 * MS,
                {"prop__name": "Gil", "prop__nickname": "gee", "prop__status": "in"},
                booking=True,
            ),
        ],
        "history": [
            history_row("guest", "g01", "status", 10 * MS, "in"),
            history_row("guest", "g01", "status", 30 * MS, "out"),
            history_row("guest", "g02", "status", 20 * MS, "in"),
        ],
        members_table("guest"): [
            membership_row("g01", 15 * MS, 40 * MS, 0, {"elem__note": None}),
            membership_row("g01", 25 * MS, None, 1, {"elem__note": "vip"}),
        ],
    }
    return write_source_emit(tmp_path, (_GUEST,), rows, 100 * MS)


# ---------------------------------------------------------------------------
# Key-election scenario
# ---------------------------------------------------------------------------


def _election_order_row(
    record_id: str,
    record_index: int,
    presentation_id: str,
    device: tuple[str, int],
) -> dict[str, object]:
    """One order created at 20ms; `device` is (record_id, record_index)."""
    return listed_row(
        record_id,
        record_index,
        20 * MS,
        20 * MS,
        {"prop__device_id": device[0], "ref_index__device_id": device[1]},
        presentation_id=presentation_id,
        booking=True,
    )


def _party_row(owner: str, member: tuple[str, str]) -> dict[str, object]:
    """One open `party` row joined at 25ms; `member` is (kind, record_id)."""
    return membership_row(
        owner,
        25 * MS,
        None,
        0,
        {"member__party__kind": member[0], "member__party__id": member[1]},
    )


def _share_ord_a_presentation_id(conn: duckdb.DuckDBPyConnection) -> None:
    """Give ord_b ord_a's presentation_id."""
    conn.execute(
        'UPDATE "records__order" SET "presentation_id" = \'ORD_001\''
        " WHERE \"record_id\" = 'ord_b'"
    )


SHARED_ORDER_PRESENTATION_ID = Defect(
    name="shared_order_presentation_id", database=_share_ord_a_presentation_id
)
"""The election emit's shared-key defect: ord_b carries ord_a's
presentation_id `ORD_001`, so one value is shared by two orders."""


def _null_ord_b_presentation_id(conn: duckdb.DuckDBPyConnection) -> None:
    """Set ord_b's presentation_id NULL."""
    conn.execute(
        'UPDATE "records__order" SET "presentation_id" = NULL'
        " WHERE \"record_id\" = 'ord_b'"
    )


NULL_ORDER_PRESENTATION_ID = Defect(
    name="null_order_presentation_id", database=_null_ord_b_presentation_id
)
"""The election emit's NULL-key defect: ord_b's presentation_id is NULL."""


def build_source_election_emit(tmp_path: Path, defect: Defect | None = None) -> Path:
    """Build the key-election render/engine test emit, sliced at 50ms: a
    tracked type (`device`, one `state` table), an untracked type referencing
    it (`order`, one `state` table), and `order`'s `MEMBERS_PROPERTY` (a
    junction) whose member field `party` admits both kinds. Both types carry
    a counter `presentation_keys` claim (`DEV_` / `ORD_`, width 3, from 1).

    - device (constant `device_type`, tracked `status` 'open' from 10ms):
        dev_day (active, presentation_id 'DAY_001'), dev_night
        (presentation_id 'NIGHT_001', deactivated at 40ms — its own
        event-log export renders a 'd' event, exercising the
        identity-populated-on-d-rows case).
    - order (created at 20ms): ord_a ('ORD_001') references dev_day, ord_b
        ('ORD_002') references dev_night — `prop__device_id`'s edge resolves
        ord_b's edge to dev_night's elected value despite dev_night's
        deactivation (never through device's fold, which device carries
        independent of this edge).
    - order's `MEMBERS_PROPERTY` (joined at 25ms, open): ord_a's member is
        dev_day (kind 'device'), ord_b's is ord_a (kind 'order') — a
        mixed-kind member field for the `<f>_kind` disambiguator and
        mixed-column type rule tests.

    Args:
        tmp_path: Directory to write the emit artifacts into.
        defect: A named defect (`SHARED_ORDER_PRESENTATION_ID`,
            `NULL_ORDER_PRESENTATION_ID`), or None.

    Returns:
        tmp_path (the emit directory).
    """
    device = listed_type(
        "device",
        (
            prop("device_type", "VARCHAR", "constant"),
            prop("status", "VARCHAR", "tracked"),
        ),
        presentation_id_type="VARCHAR",
    )
    order = listed_type(
        "order",
        reference_columns(
            "device_id", "device", history_tracked=False, temporal_class="constant"
        ),
        members=member_columns("party", ("device", "order")),
        presentation_id_type="VARCHAR",
    )
    rows = {
        "records__device": [
            listed_row(
                "dev_day",
                0,
                10 * MS,
                10 * MS,
                {"prop__device_type": "day", "prop__status": "open"},
                presentation_id="DAY_001",
            ),
            listed_row(
                "dev_night",
                1,
                10 * MS,
                40 * MS,
                {"prop__device_type": "night", "prop__status": "open"},
                deactivated_at=40 * MS,
                presentation_id="NIGHT_001",
            ),
        ],
        "records__order": [
            _election_order_row("ord_a", 0, "ORD_001", ("dev_day", 0)),
            _election_order_row("ord_b", 1, "ORD_002", ("dev_night", 1)),
        ],
        "history": [
            history_row("device", record_id, "status", 10 * MS, "open")
            for record_id in ("dev_day", "dev_night")
        ],
        members_table("order"): [
            _party_row("ord_a", ("device", "dev_day")),
            _party_row("ord_b", ("order", "ord_a")),
        ],
    }
    return write_source_emit(
        tmp_path,
        (device, order),
        rows,
        50 * MS,
        presentation_keys={
            kind: {
                "key": partition_key(
                    key_space("counter", prefix=prefix, width=3, start=1)
                )
            }
            for kind, prefix in (("device", "DEV_"), ("order", "ORD_"))
        },
        defect=defect,
    )


# ---------------------------------------------------------------------------
# Value-rendering election scenarios
# ---------------------------------------------------------------------------

_VALUE_ELECTION_WIDGET_OFFSET_NS = 5 * 3600 * MS
"""`prop__requested_offset_ns` is set to the same raw ns offset as
`created_sim_time` (`instant` renders identically to a structural instant of
the same value)."""


def build_value_election_source_emit(tmp_path: Path) -> Path:
    """Build the value-rendering-election render fixture: one `widget` type,
    one row (w001, created at `_VALUE_ELECTION_WIDGET_OFFSET_NS`, where the
    trunk is sliced), carrying one constant payload column per election kind —
    `error_rate` 12.3456 (`decimal`), `requested_offset_ns` (`instant`),
    `opened_at` '2024-02-01' (`date_parse`), `context`
    `{"discount_pct": 0.125, "note": "vip"}` (`json_keys`) — alongside the
    structural `created_sim_time` the `instant` election's identical-value
    comparison needs.

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory).
    """
    widget = listed_type(
        "widget",
        (
            prop("error_rate", "DOUBLE", "constant"),
            prop("requested_offset_ns", "BIGINT", "constant"),
            prop("opened_at", "VARCHAR", "constant"),
            prop("context", "VARCHAR", "constant"),
        ),
    )
    rows = {
        "records__widget": [
            listed_row(
                "w001",
                0,
                _VALUE_ELECTION_WIDGET_OFFSET_NS,
                _VALUE_ELECTION_WIDGET_OFFSET_NS,
                {
                    "prop__error_rate": 12.3456,
                    "prop__requested_offset_ns": _VALUE_ELECTION_WIDGET_OFFSET_NS,
                    "prop__opened_at": "2024-02-01",
                    "prop__context": '{"discount_pct": 0.125, "note": "vip"}',
                },
            ),
        ],
    }
    return write_source_emit(
        tmp_path, (widget,), rows, _VALUE_ELECTION_WIDGET_OFFSET_NS
    )


_WIDGET_EVENTS_OFFSET_NO_US = 5 * 3600 * 1_000_000_000
"""`prop__offset_ns`'s creation-time raw value: an exact-second offset (5
hours in ns, zero microseconds — the naive-TIMESTAMP pin's omitted-µs
branch)."""

_WIDGET_EVENTS_OFFSET_WITH_US = _WIDGET_EVENTS_OFFSET_NO_US + 500_000
"""`prop__offset_ns`'s update-time raw value: 500 microseconds (500,000 ns)
past the creation offset (the naive-TIMESTAMP pin's shown-µs branch). Both
land at UTC midnight in `America/New_York` (§
`build_value_election_events_emit`), so every elected instant rendering has
a fixed, hand-checkable pinned text."""


def _widget_events_row(
    record_id: str,
    record_index: int,
    last_mutation: int,
    values: tuple[str, float, str, str, int],
) -> dict[str, object]:
    """One widget created at 100ms; `values` is (widget_type, amount,
    payload, opened_at, offset_ns)."""
    widget_type, amount, payload, opened_at, offset_ns = values
    return listed_row(
        record_id,
        record_index,
        100 * MS,
        last_mutation,
        {
            "prop__widget_type": widget_type,
            "prop__amount": amount,
            "prop__payload": payload,
            "prop__opened_at": opened_at,
            "prop__offset_ns": offset_ns,
        },
        booking=True,
    )


def build_value_election_events_emit(tmp_path: Path) -> Path:
    """Build the event-log reach fixture (doc § Event-log and after-image
    reach), sliced at 300ms: one `widget` type, with a constant
    `widget_type` property (safe/risky), carrying one tracked payload column
    per election kind, plus its `MEMBERS_PROPERTY` (the tags, element
    `weight`) for the `elem__<f>` reach test.

    - amount (DOUBLE, `decimal`): w001 created@100ms 12.3456,
        updated@150ms 45.6789 (a real change), updated@200ms 45.6791 (a
        second raw change rounding to the SAME decimal(6,3) text as the
        prior value, "45.679" — the invariance fixture: an "equal-looking"
        `u` pair over a genuine raw change).
    - payload (VARCHAR JSON, `json_keys`): w001 created@100ms
        `{"pct": 0.125, "note": "x"}`, updated@150ms
        `{"pct": 0.25, "note": "y"}`.
    - opened_at (VARCHAR, `date_parse` "%Y-%m-%d"): w001 created@100ms
        "2024-02-01", updated@150ms "2024-03-15".
    - offset_ns (BIGINT, `instant`): w001 created@100ms
        `_WIDGET_EVENTS_OFFSET_NO_US`, updated@150ms
        `_WIDGET_EVENTS_OFFSET_WITH_US`.
    - w002 (widget_type=risky): created@100ms only, amount=9999.99
        (overflows a decimal(4,2) election) and payload=`{"pct": "oops"}`
        (a non-numeric declared leaf) — values a `safe`-selecting `where`
        never reaches, for the export-time-guard-at-the-log-site tests.
    - widget's `MEMBERS_PROPERTY`: one still-open row on w001, joined@110ms,
        `elem__weight`=3.14159 (`decimal`, the junction `elem__<f>` reach
        test).

    Runtime anchor: UTC start, `America/New_York` zone — a fixed -05:00
    offset across every used sim_time (no DST straddled).

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory).
    """
    widget = listed_type(
        "widget",
        (
            prop("widget_type", "VARCHAR", "constant"),
            prop("amount", "DOUBLE", "tracked"),
            prop("payload", "VARCHAR", "tracked"),
            prop("opened_at", "VARCHAR", "tracked"),
            prop("offset_ns", "BIGINT", "tracked"),
        ),
        members=({"name": "elem__weight", "type": "DOUBLE"},),
    )
    w001_history = (
        ("amount", 100 * MS, "12.3456"),
        ("payload", 100 * MS, '{"pct": 0.125, "note": "x"}'),
        ("opened_at", 100 * MS, "2024-02-01"),
        ("offset_ns", 100 * MS, str(_WIDGET_EVENTS_OFFSET_NO_US)),
        ("amount", 150 * MS, "45.6789"),
        ("payload", 150 * MS, '{"pct": 0.25, "note": "y"}'),
        ("opened_at", 150 * MS, "2024-03-15"),
        ("offset_ns", 150 * MS, str(_WIDGET_EVENTS_OFFSET_WITH_US)),
        ("amount", 200 * MS, "45.6791"),
    )
    w002_history = (
        ("amount", "9999.99"),
        ("payload", '{"pct": "oops"}'),
        ("opened_at", "2024-02-01"),
        ("offset_ns", str(_WIDGET_EVENTS_OFFSET_NO_US)),
    )
    rows = {
        "records__widget": [
            _widget_events_row(
                "w001",
                0,
                200 * MS,
                (
                    "safe",
                    45.6791,
                    '{"pct": 0.25, "note": "y"}',
                    "2024-03-15",
                    _WIDGET_EVENTS_OFFSET_WITH_US,
                ),
            ),
            _widget_events_row(
                "w002",
                1,
                100 * MS,
                (
                    "risky",
                    9999.99,
                    '{"pct": "oops"}',
                    "2024-02-01",
                    _WIDGET_EVENTS_OFFSET_NO_US,
                ),
            ),
        ],
        "history": [
            *(
                history_row("widget", "w001", name, sim_time, value)
                for name, sim_time, value in w001_history
            ),
            *(
                history_row("widget", "w002", name, 100 * MS, value)
                for name, value in w002_history
            ),
        ],
        members_table("widget"): [
            membership_row("w001", 110 * MS, None, 0, {"elem__weight": 3.14159}),
        ],
    }
    return write_source_emit(
        tmp_path, (widget,), rows, 300 * MS, timezone="America/New_York"
    )


# ---------------------------------------------------------------------------
# Tracked fixed reference
# ---------------------------------------------------------------------------

TRACKED_REFERENCE_KIND = "ticket"
"""The kind whose tracked fixed reference `owner` names a `customer`."""


def build_tracked_reference_emit(tmp_path: Path) -> Path:
    """Build an emit whose `ticket` carries a tracked fixed reference `owner`
    to `customer`, sliced at 30ms.

    - customer: c01, c02, c03 (record_index 0-2, `presentation_id` 1001-1003
      under a counter claim), created at 0.
    - ticket: t01 (record_index 0) created at 10ms naming c01; its `owner`
      moves to c02 at 20ms (one history row each).

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory).
    """
    tmp_path.mkdir(parents=True, exist_ok=True)
    customer = listed_type(
        "customer",
        (prop("name", "VARCHAR", "constant"),),
        presentation_id_type="BIGINT",
    )
    ticket = listed_type(
        TRACKED_REFERENCE_KIND,
        reference_columns(
            "owner", "customer", history_tracked=True, temporal_class="tracked"
        ),
    )
    rows = {
        "records__customer": [
            listed_row(
                f"c0{index + 1}",
                index,
                0,
                0,
                {"prop__name": f"customer {index + 1}"},
                presentation_id=1001 + index,
            )
            for index in range(3)
        ],
        f"records__{TRACKED_REFERENCE_KIND}": [
            listed_row(
                "t01",
                0,
                10 * MS,
                20 * MS,
                {"prop__owner": "c02", "ref_index__owner": 1},
            ),
        ],
        "history": [
            history_row(TRACKED_REFERENCE_KIND, "t01", "owner", 10 * MS, "c01"),
            history_row(TRACKED_REFERENCE_KIND, "t01", "owner", 20 * MS, "c02"),
        ],
    }
    claim = {"key": partition_key(key_space("counter", prefix="", width=0, start=1001))}
    return write_source_emit(
        tmp_path,
        (customer, ticket),
        rows,
        30 * MS,
        presentation_keys={"customer": claim},
    )
