"""Fixture builder for base-reader conformance tests.

`build_spanning` declares types, lifecycles and engine kinds and writes the
spanning positive emit through `_support.sidecar_builder.write_emit` only;
`build_spanning_variant` writes it with one `SpanningVariant`'s defect applied
and `build_all_fixtures` builds the spanning emit plus every variant.
`build_history_series` writes the corrupter fixture through the same builder
and stays out of `build_all_fixtures`, as does `build_level_series`, one
record's series of given values.

All builder functions are module-level so they can be tested independently.
"""

from __future__ import annotations

from dataclasses import replace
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
    RoleDecl,
    StateDecl,
    TypeDecl,
    any_kind_reference_columns,
    enum_options,
    key_space,
    partition_key,
    prop_column,
    reference_columns,
    write_emit,
)

from ._spanning_variants import SPANNING_VARIANTS

if TYPE_CHECKING:
    from pathlib import Path

    from _support.sidecar_builder import Defect

    from ._spanning_variants import SpanningVariant


# ---------------------------------------------------------------------------
# The spanning positive fixture (declared types, through the builder)
# ---------------------------------------------------------------------------

_SPANNING_TRUNK: tuple[dict[str, object], ...] = (
    {"fork_path": "trunk", "parent": None, "slice_at": 100, "replication": ""},
)

# The care lifecycle: a non-terminal initial state, an occupying state and a
# terminal state a finished run can start again from.
_CARE = LifecycleDecl(
    name="care",
    initial_state="waiting",
    states=(
        StateDecl("waiting"),
        StateDecl("admitted", occupies=True),
        StateDecl("discharged", terminal=True, deactivates_record=False),
    ),
    roles=(
        RoleDecl("placement", "ward", "roles__bound"),
        RoleDecl("newborn", "patient", "roles__output"),
    ),
    description="A patient's stay",
)


def _spanning_types() -> tuple[TypeDecl, ...]:
    """The spanning fixture's declared types.

    `ward`: a dimension type with unit capacity and its fifo queue, its
    presentation_id minted, its rows listed. `patient`: a fact type running
    `care`, whose origins are a listed, a named generated, an arrives and a
    made_by entry (parent `patient`, link `mother`, a copies map).
    """
    ward = TypeDecl(
        name="ward",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__name",
                "VARCHAR",
                history_tracked=False,
                temporal_class="constant",
            ),
        ),
        capacity="units",
        queue={"discipline": "fifo", "on_full": "queue"},
        presentation_id_type="VARCHAR",
        element_columns={
            "capacity__holders": (
                *member_columns("subject", ("patient",)),
                {"name": "elem__claim", "type": "VARCHAR"},
            ),
        },
        description="A hospital ward",
    )
    patient = TypeDecl(
        name="patient",
        role="fact",
        origins=(
            OriginDecl("listed", "listed"),
            OriginDecl("generated:intake", "generated", name="intake"),
            OriginDecl("arrives:walkins", "arrives", name="walkins"),
            OriginDecl(
                "made_by:patient.deliver",
                "made_by",
                parent="patient",
                link="mother",
                step="care.admitted.deliver",
                copies={"ward": "mother.ward"},
            ),
        ),
        properties=reference_columns(
            "ward", "ward", history_tracked=False, temporal_class="constant"
        ),
        lifecycles=("care",),
        element_columns={
            "roles__bound": role_elements(),
            "roles__output": role_elements(),
            "presence__claims": ({"name": "elem__claim", "type": "VARCHAR"},),
        },
    )
    return (ward, patient)


def _spanning_engine_kinds() -> tuple[EngineKindDecl, ...]:
    """The spanning fixture's engine kinds.

    `engine__decision`: a lifecycle, a run and an any-kind subject, all
    constant. `engine__queue`: a fixed reference to its ward, an any-kind
    tracked head, the kind it serves, and waiters whose `elem__eligible`
    holds ids of the kind named in the owning row's `prop__serves`.
    """
    decision = EngineKindDecl(
        name="engine__decision",
        role="fact",
        description="A decision made on a record's lifecycle run",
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
                "subject",
                ("patient", "ward"),
                history_tracked=False,
                temporal_class="constant",
            ),
        ),
    )
    eligible: dict[str, object] = {
        "name": "elem__eligible",
        "type": "VARCHAR",
        "ids_of_kind_in": "prop__serves",
        "references_kinds": ["ward"],
    }
    queue = EngineKindDecl(
        name="engine__queue",
        role="dimension",
        description="A ward's admission queue",
        columns=(
            *reference_columns(
                "ward", "ward", history_tracked=False, temporal_class="constant"
            ),
            *any_kind_reference_columns(
                "head",
                ("patient", "ward"),
                history_tracked=True,
                temporal_class="tracked",
            ),
            prop_column(
                "prop__serves",
                "VARCHAR",
                history_tracked=False,
                temporal_class="constant",
            ),
        ),
        element_columns={
            "waiters": (
                *member_columns("subject", ("patient",)),
                eligible,
                {"name": "elem__on_acquired_rule", "type": "VARCHAR"},
            )
        },
    )
    return (decision, queue)


def _ward_row(
    record_id: str,
    record_index: int,
    presentation_id: str,
    units: int,
    allocated: int,
    queue: str,
    name: str,
    last_mutation: int,
) -> dict[str, object]:
    """One listed ward row; its queue row shares its record_index."""
    return {
        **structural_row(record_id, record_index, 0, last_mutation, "listed", None),
        "presentation_id": presentation_id,
        "prop__capacity__units": units,
        "prop__capacity__allocated": allocated,
        "prop__capacity__retiring": False,
        "prop__capacity__queue": queue,
        "ref_index__capacity__queue": record_index,
        "prop__name": name,
    }


def _patient_row(
    structural: dict[str, object],
    care: tuple[str | None, int, int | None],
    mother: tuple[str, int] | None,
) -> dict[str, object]:
    """One patient row in ward b01; `care` is (state, run, entered)."""
    state, run, entered = care
    return {
        **structural,
        "prop__state__care": state,
        "prop__run__care": run,
        "prop__entered__care": entered,
        "prop__mother": mother[0] if mother is not None else None,
        "ref_index__mother": mother[1] if mother is not None else None,
        "prop__ward": "b01",
        "ref_index__ward": 0,
    }


def _queue_row(
    record_id: str,
    record_index: int,
    ward: str,
    head: tuple[str, str, int] | None,
    last_mutation: int,
) -> dict[str, object]:
    """One engine__queue row serving wards; `head` is (kind, id, index) or None."""
    return {
        **structural_row(record_id, record_index, 0, last_mutation, "engine", None),
        "prop__ward": ward,
        "ref_index__ward": record_index,
        "prop__head": head[1] if head is not None else None,
        "ref_kind__head": head[0] if head is not None else None,
        "ref_index__head": head[2] if head is not None else None,
        "prop__serves": "ward",
    }


def _spanning_records() -> dict[str, list[dict[str, object]]]:
    """The records rows: two listed wards, four patients, two queues, one decision.

    a01 is listed and never started care (state NULL, run 0); a02 is a named
    generated row admitted at 15; a03 arrived, was admitted at 15, discharged
    at 22 and re-started at 30 (run 2); a04 was made by a02 (link `mother`,
    ward copied) and is discharged. The decision d01 was made on a03's care
    run 2 at 30.
    """
    return {
        "records__ward": [
            _ward_row("b01", 0, "W001", 2, 1, "c01", "North", 22),
            _ward_row("b02", 1, "W002", 1, 0, "c02", "South", 0),
        ],
        "records__patient": [
            _patient_row(
                structural_row("a01", 0, 0, 0, "listed", None), (None, 0, None), None
            ),
            _patient_row(
                structural_row("a02", 1, 5, 20, "generated:intake", 0),
                ("admitted", 1, 15),
                None,
            ),
            _patient_row(
                structural_row("a03", 2, 8, 30, "arrives:walkins", 0),
                ("waiting", 2, 30),
                None,
            ),
            _patient_row(
                structural_row("a04", 3, 20, 25, "made_by:patient.deliver", 0),
                ("discharged", 1, 25),
                ("a02", 1),
            ),
        ],
        "records__engine__queue": [
            _queue_row("c01", 0, "b01", ("patient", "a03", 2), 30),
            _queue_row("c02", 1, "b02", None, 0),
        ],
        "records__engine__decision": [
            {
                **structural_row("d01", 0, 30, 30, "engine", None),
                "prop__lifecycle": "care",
                "prop__run": 2,
                "prop__subject": "a03",
                "ref_kind__subject": "patient",
                "ref_index__subject": 2,
            },
        ],
    }


def _spanning_memberships() -> dict[str, list[dict[str, object]]]:
    """The membership rows; a02 and a03 join b01's holders at one instant (15).

    a03 binds ward b01 as `placement` on its care run 2, and a02's care run 1 puts
    out its `newborn` a04 at 20, when a04 is made; a03 waits on c01, eligible for
    ward b01 only.
    """
    return {
        "membership__ward__capacity__holders": [
            membership_row(
                "b01",
                15,
                None,
                0,
                {
                    "member__subject__kind": "patient",
                    "member__subject__id": "a02",
                    "elem__claim": "care:waiting:admit",
                },
            ),
            membership_row(
                "b01",
                15,
                22,
                1,
                {
                    "member__subject__kind": "patient",
                    "member__subject__id": "a03",
                    "elem__claim": "care:waiting:admit",
                },
            ),
        ],
        "membership__patient__roles__bound": [
            membership_row(
                "a03",
                30,
                None,
                0,
                {
                    "elem__lifecycle": "care",
                    "elem__run": 2,
                    "elem__role_name": "placement",
                    "member__bound__kind": "ward",
                    "member__bound__id": "b01",
                },
            ),
        ],
        "membership__patient__roles__output": [
            membership_row(
                "a02",
                20,
                None,
                0,
                {
                    "elem__lifecycle": "care",
                    "elem__run": 1,
                    "elem__role_name": "newborn",
                    "member__bound__kind": "patient",
                    "member__bound__id": "a04",
                },
            ),
        ],
        "membership__patient__presence__claims": [
            membership_row("a02", 15, None, 0, {"elem__claim": "care:admitted:occupy"}),
            membership_row("a03", 15, 22, 0, {"elem__claim": "care:admitted:occupy"}),
        ],
        "membership__engine__queue__waiters": [
            membership_row(
                "c01",
                30,
                None,
                0,
                {
                    "member__subject__kind": "patient",
                    "member__subject__id": "a03",
                    "elem__eligible": "b01",
                    "elem__on_acquired_rule": "care:waiting:admit",
                },
            ),
        ],
    }


def _spanning_history() -> list[dict[str, object]]:
    """Every tracked series, creation-seed rows included."""
    return [
        history_row("engine__queue", "c01", "head", 0, None),
        history_row("engine__queue", "c01", "head", 30, "patient:a03"),
        history_row("engine__queue", "c02", "head", 0, None),
        history_row("patient", "a01", "state__care", 0, None),
        history_row("patient", "a01", "run__care", 0, "0"),
        history_row("patient", "a02", "state__care", 5, "waiting"),
        history_row("patient", "a02", "run__care", 5, "1"),
        history_row("patient", "a02", "state__care", 15, "admitted"),
        history_row("patient", "a03", "state__care", 8, "waiting"),
        history_row("patient", "a03", "run__care", 8, "1"),
        history_row("patient", "a03", "state__care", 15, "admitted"),
        history_row("patient", "a03", "state__care", 22, "discharged"),
        history_row("patient", "a03", "state__care", 30, "waiting"),
        history_row("patient", "a03", "run__care", 30, "2"),
        history_row("patient", "a04", "state__care", 20, "waiting"),
        history_row("patient", "a04", "run__care", 20, "1"),
        history_row("patient", "a04", "state__care", 25, "discharged"),
        history_row("ward", "b01", "capacity__units", 0, "2"),
        history_row("ward", "b01", "capacity__allocated", 0, "0"),
        history_row("ward", "b01", "capacity__allocated", 15, "2"),
        history_row("ward", "b01", "capacity__allocated", 22, "1"),
        history_row("ward", "b01", "capacity__queue", 0, "c01"),
        history_row("ward", "b02", "capacity__units", 0, "1"),
        history_row("ward", "b02", "capacity__allocated", 0, "0"),
        history_row("ward", "b02", "capacity__queue", 0, "c02"),
    ]


def _spanning_extra() -> dict[str, object]:
    """runtime, pinned_ids (a01 listed with a row, a0f listed with none),
    presentation_keys for `ward` alone, and the author enum_domains of
    `engine__queue.serves` and `engine__decision.lifecycle`."""
    return {
        "runtime": {
            "timezone": "UTC",
            "start_datetime": "2024-01-01T00:00:00+00:00",
        },
        "pinned_ids": {
            "patient": {"first": "a01", "ghost": "a0f"},
            "ward": {"north": "b01", "south": "b02"},
        },
        "presentation_keys": {
            "ward": {
                "key": partition_key(key_space("counter", prefix="W", width=3, start=1))
            },
        },
        "enum_domains": {
            "engine__decision": {"lifecycle": enum_options("care")},
            "engine__queue": {"serves": enum_options("ward")},
        },
    }


def build_spanning(dest: Path) -> None:
    """Build the spanning positive fixture into dest, through
    `_support.sidecar_builder.write_emit` only (no literal writes).

    Covers, with live rows, every input the doc's § The fixture builder → "The
    spanning fixture" lists: a dimension type (`ward`) and a fact type
    (`patient`); the `care` lifecycle with a terminal, a non-terminal and an
    occupying state and a role in each collection, one record never started
    (a01) and one re-started (a03); `patient`'s made_by origin, its parent link
    `mother` and a copies map beside listed, generated and arrives entries; the
    unit-capacity `ward` with its queue and holders; a `roles__bound` row (a03,
    care run 2) and a `roles__output` row (a02, care run 1); `engine__queue`
    with a fixed reference, an any-kind tracked reference, `prop__serves` and a
    waiters `elem__eligible` column carrying `ids_of_kind_in`;
    `engine__decision` with an any-kind subject, a lifecycle and a run, one row
    on a03's care run 2; author enum_domains for `engine__queue.serves` and
    `engine__decision.lifecycle`; holders joining at one instant; pinned_ids
    including a listed id with no row (a0f); presentation_keys for `ward`.
    Deterministic: building twice writes byte-identical base.json and identical
    row sets.

    Args:
        dest: An existing, empty directory.
    """
    _write_spanning(dest, None)


def build_spanning_variant(dest: Path, variant: SpanningVariant) -> None:
    """Write the spanning fixture's declarations and rows into dest with the
    variant's defect applied (sidecar transform before writing, database
    transform after). A defect that changes row counts updates the sidecar's
    `rows` so only its named clause breaks.

    Args:
        dest: An existing, empty directory.
        variant: The negative variant to write.
    """
    _write_spanning(dest, variant.defect)


def _bindings_declared() -> tuple[
    tuple[EngineKindDecl, ...], dict[str, list[dict[str, object]]]
]:
    """The spanning engine kinds with `engine__decision`'s `bindings`, and the
    one binding row: d01 was made with ward b01 as `placement`."""
    decision, queue = _spanning_engine_kinds()
    bindings = (
        {"name": "elem__role_name", "type": "VARCHAR"},
        *member_columns("bound", ("patient", "ward")),
    )
    binding = {
        "elem__role_name": "placement",
        "member__bound__kind": "ward",
        "member__bound__id": "b01",
    }
    return (
        (replace(decision, element_columns={"bindings": bindings}), queue),
        {
            "membership__engine__decision__bindings": [
                membership_row("d01", 30, None, 0, binding)
            ]
        },
    )


def build_spanning_bindings(dest: Path, defect: Defect | None) -> None:
    """Write the spanning fixture into dest with one more collection,
    `engine__decision`'s `bindings`: d01 was made with ward b01 as `placement`.

    Apart from `build_spanning`, whose tables the corrupter's goldens hold.

    Args:
        dest: An existing, empty directory.
        defect: The named defect to apply, or None.
    """
    _write_spanning_with(dest, *_bindings_declared(), defect)


def build_spanning_requests(dest: Path, defect: Defect | None) -> None:
    """Write `build_spanning_bindings`'s emit into dest with one more engine
    kind, `engine__waiter`: e01, made at 30 with no lifecycle, has waited
    since for a03 to be booked out of `waiting` by `care:waiting:admit`.

    Args:
        dest: An existing, empty directory.
        defect: The named defect to apply, or None.
    """
    kinds, rows = _bindings_declared()
    request = EngineKindDecl(
        name="engine__waiter",
        role="fact",
        description="A request waiting for a booking",
        columns=(
            *kinds[0].columns,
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
                "prop__status",
                "VARCHAR",
                history_tracked=True,
                temporal_class="tracked",
            ),
        ),
    )
    row = {
        **structural_row("e01", 0, 30, 30, "engine", None),
        "prop__lifecycle": None,
        "prop__run": None,
        "prop__subject": "a03",
        "ref_kind__subject": "patient",
        "ref_index__subject": 2,
        "prop__requested_at": 30,
        "prop__book_rule": "care:waiting:admit",
        "prop__status": "waiting",
    }
    _write_spanning_with(
        dest,
        (*kinds, request),
        {
            **rows,
            "records__engine__waiter": [row],
            "history": [
                *_spanning_history(),
                history_row("engine__waiter", "e01", "status", 30, "waiting"),
            ],
        },
        defect,
    )


def _write_spanning(dest: Path, defect: Defect | None) -> None:
    """Write the spanning declarations and rows into dest, with `defect` if any."""
    _write_spanning_with(dest, _spanning_engine_kinds(), {}, defect)


def _write_spanning_with(
    dest: Path,
    engine_kinds: tuple[EngineKindDecl, ...],
    further_rows: dict[str, list[dict[str, object]]],
    defect: Defect | None,
) -> None:
    """Write the spanning declarations and rows into dest, with these engine
    kinds, the rows `further_rows` adds and `defect` if any."""
    write_emit(
        dest,
        types=_spanning_types(),
        lifecycles=(_CARE,),
        engine_kinds=engine_kinds,
        rows={
            "history": _spanning_history(),
            **_spanning_records(),
            **_spanning_memberships(),
            **further_rows,
        },
        branches=_SPANNING_TRUNK,
        extra=_spanning_extra(),
        defect=defect,
    )


# ---------------------------------------------------------------------------
# Per-fixture builders
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# The corrupter fixture: history_series
# ---------------------------------------------------------------------------
#
# A pre-format-15 scenario, rewritten onto declarations with the Doc 4/5
# triage mapping rules (docs/sprints/doc4-triage.md decision 1,
# docs/sprints/doc5-triage.md decision 2). Every id, time and value is the old
# scenario's; what the contract forced is:
#
# - `actor` and `doctor` are declared types with one `listed` origin (role
#   dimension); each row carries `origin` `listed`, `origin_number` NULL.
# - Authors can no longer declare collections. The author collection
#   `actor.appointments` becomes `actor`'s `capacity__holders` on a
#   unit-capacity `actor` (one unit, none allocated, not retiring, a declared
#   fifo queue the schema requires but no queue row: `capacity__queue` NULL);
#   its `elem__slot` carries over verbatim, its doctor is the contract's
#   `member__subject__*` pair, and `elem__claim` is NULL. `capacity__queue`
#   references `engine__queue`, so a zero-row `engine__queue` is declared.
# - The capacity block's three tracked columns get a creation-seed history row
#   on a001 at its `created_sim_time` (10): the corrupter refuses a
#   non-conformant source, so this emit must pass C11 and C13.
# - `join_index` is dense per owner by `joined_sim_time`, ties in the order
#   written (contract § Join order).

_ACTOR_TYPES = ("nurse", "patient")
"""`enum_domains["actor"]["actor_type"]`: the values records__actor carries."""

_FIFO = {"discipline": "fifo", "on_full": "queue"}
"""The queue the schema requires of a unit-capacity type (as the Doc 5 adapter)."""

_SERIES_UNIT: dict[str, object] = {
    "prop__capacity__units": 1,
    "prop__capacity__allocated": 0,
    "prop__capacity__retiring": False,
    "prop__capacity__queue": "q001",
    "ref_index__capacity__queue": 0,
}
"""The capacity block of a remapped owner: one unit, none allocated, its
queue q001 (never NULL, C24)."""


def _doctor_member(slot_column: str) -> tuple[dict[str, object], ...]:
    """A remapped holder set's element columns: one scalar, the doctor held,
    then the contract's claim."""
    return (
        {"name": slot_column, "type": "VARCHAR"},
        *member_columns("subject", ("doctor",)),
        {"name": "elem__claim", "type": "VARCHAR"},
    )


def _series_actor() -> TypeDecl:
    """`actor`: four tracked series (name, status, wait_minutes, temperature_c).

    `prop__status` is tracked here (closed domain `active`/`discharged`/
    `pending`). `prop__wait_minutes` (BIGINT) is the fixture's only
    jitter-eligible `prop__` column (`duplicate_rows` with `jitter`);
    `prop__temperature_c` (DOUBLE) is its only `mutate_cells @
    precision_drop`-eligible one. `prop__actor_type` is a constant,
    enum-domained `prop__<kind>_type` column, drift-eligible like any other
    `prop__` column (Decision 17: no `prop__<kind>_type` exclusion from
    `schema_drift`).
    """
    return TypeDecl(
        name="actor",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__name", "VARCHAR", history_tracked=True, temporal_class="tracked"
            ),
            prop_column(
                "prop__status",
                "VARCHAR",
                history_tracked=True,
                temporal_class="tracked",
            ),
            *reference_columns(
                "doctor_id", "doctor", history_tracked=False, temporal_class="constant"
            ),
            prop_column(
                "prop__actor_type",
                "VARCHAR",
                history_tracked=False,
                temporal_class="constant",
            ),
            prop_column(
                "prop__wait_minutes",
                "BIGINT",
                history_tracked=True,
                temporal_class="tracked",
            ),
            prop_column(
                "prop__temperature_c",
                "DOUBLE",
                history_tracked=True,
                temporal_class="tracked",
            ),
        ),
        capacity="units",
        queue=_FIFO,
        element_columns={"capacity__holders": _doctor_member("elem__slot")},
    )


def _series_doctor() -> TypeDecl:
    """`doctor`: `prop__specialty` is its one tracked, genesis-only series.

    `prop__license_number` (constant) holds an all-digit string, the one value
    `mutate_cells @ format_dirt` changes; `prop__notes` (slice_only) holds the
    one non-ASCII value, the one `mutate_cells @ mojibake` changes.
    """
    return TypeDecl(
        name="doctor",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__name",
                "VARCHAR",
                history_tracked=False,
                temporal_class="constant",
            ),
            prop_column(
                "prop__license_number",
                "VARCHAR",
                history_tracked=False,
                temporal_class="constant",
            ),
            prop_column(
                "prop__notes",
                "VARCHAR",
                history_tracked=False,
                temporal_class="slice_only",
            ),
            prop_column(
                "prop__specialty",
                "VARCHAR",
                history_tracked=True,
                temporal_class="tracked",
            ),
        ),
    )


_SERIES_QUEUE = EngineKindDecl(
    name="engine__queue",
    role="dimension",
    description="A wait line; declared because capacity__queue references it.",
    columns=(),
    element_columns={"waiters": ()},
)


def _series_history() -> list[dict[str, object]]:
    """The multi-event history, with a001's capacity seeds.

    a001: `name` (4 events, the last at 90, before slice_at=100), `status`
    (2), `wait_minutes` and `temperature_c` (3 each, a NULL genesis row then
    two ticks), and the capacity block's three seeds. One genesis-only
    `specialty` row per doctor; d001's is the series `hard-deleted-parents`
    orphans. Every series' latest pre-slice value equals its records cell.
    """
    return [
        history_row("actor", "a001", "name", 10, "Alice-v0"),
        history_row("actor", "a001", "name", 30, "Alice-v1"),
        history_row("actor", "a001", "name", 60, "Alice-v2"),
        history_row("actor", "a001", "name", 90, "Alice"),
        history_row("actor", "a001", "status", 10, "pending"),
        history_row("actor", "a001", "status", 40, "active"),
        history_row("actor", "a001", "wait_minutes", 10, None),
        history_row("actor", "a001", "wait_minutes", 20, "5"),
        history_row("actor", "a001", "wait_minutes", 50, "12"),
        history_row("actor", "a001", "temperature_c", 10, None),
        history_row("actor", "a001", "temperature_c", 25, "36.5"),
        history_row("actor", "a001", "temperature_c", 55, "37.256"),
        history_row("actor", "a001", "capacity__units", 10, "1"),
        history_row("actor", "a001", "capacity__allocated", 10, "0"),
        history_row("actor", "a001", "capacity__queue", 10, "q001"),
        history_row("doctor", "d001", "specialty", 5, "cardiology"),
        history_row("doctor", "d002", "specialty", 6, "radiology"),
        history_row("doctor", "d003", "specialty", 50, "surgery"),
    ]


def _doctor_row(
    record_id: str, record_index: int, created: int, values: tuple[str, str, str, str]
) -> dict[str, object]:
    """One listed doctor row; `values` is (name, license_number, notes, specialty)."""
    name, license_number, notes, specialty = values
    return {
        **structural_row(record_id, record_index, created, created, "listed", None),
        "prop__name": name,
        "prop__license_number": license_number,
        "prop__notes": notes,
        "prop__specialty": specialty,
    }


def _series_records() -> dict[str, list[dict[str, object]]]:
    """a001, its queue q001, and three doctors: d001 (referenced), d002 (an
    ordinary donor) and d003 (created at 50, after every reference's write
    anchor and before slice_at, so `mispoint_reference`'s
    `created_after_reference` pool is non-empty)."""
    return {
        "records__actor": [
            {
                **structural_row("a001", 0, 10, 10, "listed", None),
                **_SERIES_UNIT,
                "prop__name": "Alice",
                "prop__status": "active",
                "prop__doctor_id": "d001",
                "ref_index__doctor_id": 0,
                "prop__actor_type": "patient",
                "prop__wait_minutes": 12,
                "prop__temperature_c": 37.256,
            }
        ],
        "records__doctor": [
            _doctor_row("d001", 0, 5, ("Dr. Smith", "48213", "café", "cardiology")),
            _doctor_row("d002", 1, 6, ("Dr. Jones", "77104", "clinic", "radiology")),
            _doctor_row("d003", 2, 50, ("Dr. Patel", "90210", "annex", "surgery")),
        ],
        "records__engine__queue": [structural_row("q001", 0, 10, 10, "engine", None)],
    }


def _doctor_interval(
    record_id: str,
    joined: int,
    left: int | None,
    join_index: int,
    slot: tuple[str, str | None],
) -> dict[str, object]:
    """One interval holding d001; `slot` is (element column, its value). Its claim
    is NULL: a doctor runs no lifecycle whose transition could have taken it."""
    column, value = slot
    return membership_row(
        record_id,
        joined,
        left,
        join_index,
        {
            column: value,
            "member__subject__kind": "doctor",
            "member__subject__id": "d001",
            "elem__claim": None,
        },
    )


def _series_extra() -> dict[str, object]:
    """runtime, the `alice` pin on a001 and actor's two closed domains."""
    return {
        "runtime": {
            "timezone": "UTC",
            "start_datetime": "2024-01-01T00:00:00+00:00",
        },
        "pinned_ids": {"actor": {"alice": "a001"}},
        "enum_domains": {
            "actor": {
                "status": enum_options("active", "discharged", "pending"),
                "actor_type": enum_options(*_ACTOR_TYPES),
            },
        },
    }


def _write_series(dest: Path) -> None:
    """Write the history_series emit."""
    dest.mkdir(parents=True, exist_ok=True)
    write_emit(
        dest,
        types=[_series_actor(), _series_doctor()],
        engine_kinds=(_SERIES_QUEUE,),
        rows={
            "history": _series_history(),
            **_series_records(),
            "membership__actor__capacity__holders": [
                _doctor_interval("a001", 10, None, 0, ("elem__slot", "morning"))
            ],
        },
        branches=_SPANNING_TRUNK,
        extra=_series_extra(),
    )


def build_history_series(dest: Path) -> None:
    """Build the conformant emit whose history carries multi-event series.

    At least two series with >= 2 events, one with >= 4 (a real freeze-cut
    range), distinct ticks within each series, no row past slice_at=100,
    two numeric tracked series, one genesis-only
    series per doctor, and every tracked records cell equal to its series'
    latest pre-slice value. The mapping from the pre-format-15 scenario is
    the section comment above.

    Args:
        dest: The emit directory; created when absent.
    """
    _write_series(dest)


def build_level_series(
    dest: Path, values: tuple[str | None, ...], *, marked: bool, defect: Defect | None
) -> None:
    """Build an emit of one `thing` t0, whose tracked `prop__level` takes
    `values` at 0, 10, 20..., the last its records cell.

    Args:
        dest: An existing, empty directory.
        values: The series.
        marked: Whether `prop__level` carries `may_be_emptied`.
        defect: The named defect to write it as, or None.
    """
    level = prop_column(
        "prop__level",
        "VARCHAR",
        history_tracked=True,
        temporal_class="tracked",
        may_be_emptied=True if marked else None,
    )
    thing = TypeDecl(
        name="thing",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(level,),
    )
    last = 10 * (len(values) - 1)
    write_emit(
        dest,
        types=(thing,),
        rows={
            "history": [
                history_row("thing", "t0", "level", 10 * i, value)
                for i, value in enumerate(values)
            ],
            "records__thing": [
                {
                    **structural_row("t0", 0, 0, last, "listed", None),
                    "prop__level": values[-1],
                }
            ],
        },
        branches=_SPANNING_TRUNK,
        defect=defect,
    )


def build_all_fixtures(root: Path) -> dict[str, Path]:
    """Build the spanning fixture ("spanning") and every SPANNING_VARIANTS entry
    (by defect name) into subdirectories of root.

    Args:
        root: Parent directory; each fixture gets its own named subdirectory.

    Returns:
        A mapping of {fixture_name: fixture_path} for all built fixtures.
    """
    root.mkdir(parents=True, exist_ok=True)
    spanning = root / "spanning"
    spanning.mkdir()
    build_spanning(spanning)
    result = {"spanning": spanning}
    for variant in SPANNING_VARIANTS:
        fixture_path = root / variant.defect.name
        fixture_path.mkdir()
        build_spanning_variant(fixture_path, variant)
        result[variant.defect.name] = fixture_path
    return result
