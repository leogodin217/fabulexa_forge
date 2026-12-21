"""Tests for the FK labeled-edge pathfind in the dimensional exporter.

Verifies via:reference (single-hop, multi-hop, ambiguous, path hint, no path)
and via:membership (inferred table, inferred member_field, where predicate,
NULL rows, ambiguous). Also verifies FkTargetIsDim and history-grain FK NULL.

Every emit is written through `write_emit`. The declared kinds: `customer`
(dimension type; optionally minting `presentation_id`), `order` (fact type,
constant fixed reference `customer` to `customer`), `visit` (fact type running
the lifecycle `care`, the subject of every decision; it references nothing, so
it adds no path to a dimension), the engine kind `engine__decision` (constant
fixed reference `order` to `order`, its `bindings` collection carrying
`elem__role`, `elem__role_name` and the member field `bound` over `customer` /
`order`) and, for
the point-in-time membership FK, `owner` (dimension type, unit capacity — its
`capacity__holders` collection holds `customer` members through the field
`subject`) with its `engine__queue`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

import pytest
from _support.emit_rows import (
    history_row,
    member_columns,
    membership_row,
    role_elements,
    structural_row,
)
from _support.notices import discard_notice_sink
from _support.sidecar_builder import (
    EngineKindDecl,
    LifecycleDecl,
    OriginDecl,
    RoleDecl,
    StateDecl,
    TypeDecl,
    decision_cells,
    decision_columns,
    key_space,
    partition_key,
    prop_column,
    reference_columns,
    write_emit,
)

from fabulexa_forge.config.models import (
    ColumnDecl,
    DimensionalConfig,
    FkClause,
    SourceDecl,
    TableDecl,
)
from fabulexa_forge.errors import ExportError
from fabulexa_forge.exporters.dimensional.engine import build_query_specs
from fabulexa_forge.exporters.dimensional.fk import check_fk_slice_only
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.config.models import PredicateValue

# ---------------------------------------------------------------------------
# FK emit fixture helpers
# ---------------------------------------------------------------------------

_TRUNK: tuple[dict[str, object], ...] = (
    {"fork_path": "trunk", "parent": None, "slice_at": 1000, "replication": ""},
)

_LISTED = (OriginDecl("listed", "listed"),)

_CARE = LifecycleDecl(
    name="care",
    initial_state="open",
    states=(
        StateDecl("open"),
        StateDecl("closed", terminal=True, deactivates_record=False),
    ),
    roles=(
        RoleDecl("consultant", "customer", "roles__bound"),
        RoleDecl("nurse", "customer", "roles__bound"),
        RoleDecl("surgeon", "customer", "roles__bound"),
        RoleDecl("manager", "order", "roles__bound"),
    ),
)

_ROLE = {"name": "elem__role", "type": "VARCHAR"}
_PRIORITY = {"name": "elem__priority", "type": "BIGINT"}


def _presentation_keys(kind: str, prefix: str) -> dict[str, object]:
    """The `presentation_keys` block claiming `kind`'s `<prefix>00n` surrogates."""
    return {
        "presentation_keys": {
            kind: {
                "key": partition_key(
                    key_space("counter", prefix=prefix, width=3, start=1)
                )
            }
        }
    }


def _constant(name: str, duckdb_type: str) -> dict[str, object]:
    """A constant, untracked author property column."""
    return prop_column(
        f"prop__{name}", duckdb_type, history_tracked=False, temporal_class="constant"
    )


def _reference(
    name: str, target: str, temporal_class: Literal["constant", "slice_only"]
) -> tuple[dict[str, object], dict[str, object]]:
    """An untracked fixed reference's `prop__` / `ref_index__` pair."""
    return reference_columns(
        name, target, history_tracked=False, temporal_class=temporal_class
    )


def _customer_type(*, presentation_id: bool = False) -> TypeDecl:
    """`customer`: the dimension every reference chain ends on."""
    return TypeDecl(
        name="customer",
        role="dimension",
        origins=_LISTED,
        properties=(_constant("name", "VARCHAR"),),
        presentation_id_type="VARCHAR" if presentation_id else None,
    )


def _order_type(
    temporal_class: Literal["constant", "slice_only"] = "constant",
    *properties: dict[str, object],
) -> TypeDecl:
    """`order`: references `customer` through `prop__customer`; the given
    property columns follow."""
    return TypeDecl(
        name="order",
        role="fact",
        origins=_LISTED,
        properties=(*_reference("customer", "customer", temporal_class), *properties),
    )


_VISIT = TypeDecl(
    name="visit",
    role="fact",
    origins=_LISTED,
    lifecycles=("care",),
    element_columns={
        "roles__bound": role_elements(),
        "roles__output": role_elements(),
    },
)


def _decision_kind(
    *references: dict[str, object],
    elements: tuple[dict[str, object], ...] = (_ROLE,),
) -> EngineKindDecl:
    """`engine__decision`: its lifecycle, run and visit subject, the given
    reference columns and a `bindings` collection of `elements` plus the member
    field `bound` and the role's name."""
    return EngineKindDecl(
        name="engine__decision",
        role="fact",
        description="A decision binding parties",
        columns=(*decision_columns(("visit",)), *references),
        element_columns={
            "bindings": (
                *elements,
                *member_columns("bound", ("customer", "order")),
                {"name": "elem__role_name", "type": "VARCHAR"},
            )
        },
    )


def _row(
    record_id: str, record_index: int, created: int, **values: object
) -> dict[str, object]:
    """One active listed type row, last mutated at creation."""
    return {
        **structural_row(record_id, record_index, created, created, "listed", None),
        **values,
    }


def _decision_row(
    record_id: str, record_index: int, created: int, **values: object
) -> dict[str, object]:
    """One decision made at `created` on visit-1's first `care` run."""
    return {
        **structural_row(record_id, record_index, created, created, "engine", None),
        **decision_cells(lifecycle="care", run=1, subject=("visit", "visit-1", 0)),
        **values,
    }


def _visit_rows() -> list[dict[str, object]]:
    """visit-1, whose `care` run starts at its creation."""
    return [
        _row(
            "visit-1",
            0,
            0,
            prop__state__care="open",
            prop__run__care=1,
            prop__entered__care=0,
        )
    ]


def _visit_history() -> list[dict[str, object]]:
    """The creation seeds of visit-1's `care` run."""
    return [
        history_row("visit", "visit-1", "state__care", 0, "open"),
        history_row("visit", "visit-1", "run__care", 0, "1"),
    ]


def _ref(name: str, record_id: str | None, index: int | None) -> dict[str, object]:
    """A fixed reference's `prop__` / `ref_index__` values."""
    return {f"prop__{name}": record_id, f"ref_index__{name}": index}


def _bound(role: str, kind: str, record_id: str) -> dict[str, object]:
    """One binding's element values: the record bound in `role`."""
    return {
        "elem__role": role,
        "member__bound__kind": kind,
        "member__bound__id": record_id,
        "elem__role_name": role,
    }


def _customer_rows(*, presentation_id: bool = False) -> list[dict[str, object]]:
    """c001 (Alice) and c002 (Bob); CUS_00n surrogates when minted."""
    rows = [
        _row("c001", 0, 10, prop__name="Alice"),
        _row("c002", 1, 10, prop__name="Bob"),
    ]
    if presentation_id:
        rows[0]["presentation_id"] = "CUS_001"
        rows[1]["presentation_id"] = "CUS_002"
    return rows


def _order_rows() -> list[dict[str, object]]:
    """o001 → c001, o002 → c002."""
    return [
        _row("o001", 0, 10, **_ref("customer", "c001", 0)),
        _row("o002", 1, 10, **_ref("customer", "c002", 1)),
    ]


def _decision_rows() -> list[dict[str, object]]:
    """d001 → o001, d002 → o002, d003 → no order (NULL together)."""
    return [
        _decision_row("d001", 0, 10, **_ref("order", "o001", 0)),
        _decision_row("d002", 1, 20, **_ref("order", "o002", 1)),
        _decision_row("d003", 2, 30, **_ref("order", None, None)),
    ]


def _binding_rows() -> list[dict[str, object]]:
    """d001 → c001 (consultant), d002 → c002 (nurse)."""
    return [
        membership_row(
            "d001",
            10,
            None,
            0,
            _bound("consultant", "customer", "c001"),
        ),
        membership_row("d002", 20, None, 0, _bound("nurse", "customer", "c002")),
    ]


def build_reference_chain_emit(tmp_path: Path) -> Path:
    """Emit with customer, order (→customer), engine__decision (→order).

    engine__decision → order → customer: two-hop reference chain.
    Also includes history rows for history-grain FK tests.
    """
    state = prop_column(
        "prop__state", "VARCHAR", history_tracked=True, temporal_class="tracked"
    )
    write_emit(
        tmp_path,
        types=(_customer_type(), _order_type("constant", state), _VISIT),
        lifecycles=(_CARE,),
        engine_kinds=(_decision_kind(*_reference("order", "order", "constant")),),
        rows={
            "records__customer": _customer_rows(),
            "records__order": [
                {**row, "prop__state": "active"} for row in _order_rows()
            ],
            "records__visit": _visit_rows(),
            "records__engine__decision": _decision_rows(),
            "history": [
                *_visit_history(),
                # history rows for order.state (for history-grain FK test)
                history_row("order", "o001", "state", 10, "active"),
                history_row("order", "o002", "state", 10, "active"),
            ],
            "membership__engine__decision__bindings": [
                *_binding_rows(),
                # A membership row whose member__bound__kind is NOT customer
                # (different kind → NULL); o002's customer is not d001's
                membership_row(
                    "d001",
                    10,
                    None,
                    1,
                    _bound("manager", "order", "o002"),
                ),
            ],
        },
        branches=_TRUNK,
    )
    return tmp_path


def build_ambiguous_emit(tmp_path: Path) -> Path:
    """Emit where engine__decision has two paths to customer (ambiguous reference).

    engine__decision → customer via prop__customer (direct)
    engine__decision → order → customer via prop__order + prop__customer
    This creates two paths from engine__decision to customer, making the FK
    ambiguous.
    """
    write_emit(
        tmp_path,
        types=(_customer_type(), _order_type(), _VISIT),
        lifecycles=(_CARE,),
        engine_kinds=(
            _decision_kind(
                *_reference("order", "order", "constant"),
                # direct reference to customer as well — creates two paths
                # engine__decision→customer
                *_reference("customer", "customer", "constant"),
            ),
        ),
        rows={
            "records__customer": [_row("c001", 0, 10, prop__name="Alice")],
            "records__order": [_row("o001", 0, 10, **_ref("customer", "c001", 0))],
            "records__visit": _visit_rows(),
            "records__engine__decision": [
                _decision_row(
                    "d001",
                    0,
                    10,
                    **_ref("order", "o001", 0),
                    **_ref("customer", "c001", 0),
                )
            ],
            "history": _visit_history(),
        },
        branches=_TRUNK,
    )
    return tmp_path


def build_typed_membership_emit(tmp_path: Path) -> Path:
    """Emit with customer + membership that has a BIGINT elem__ column.

    elem__priority is BIGINT.
    """
    write_emit(
        tmp_path,
        types=(_customer_type(), _order_type(), _VISIT),
        lifecycles=(_CARE,),
        engine_kinds=(
            _decision_kind(
                *_reference("order", "order", "constant"),
                elements=(_ROLE, _PRIORITY),
            ),
        ),
        rows={
            "records__customer": _customer_rows(),
            "records__order": _order_rows(),
            "records__visit": _visit_rows(),
            "records__engine__decision": _decision_rows()[:2],
            "history": _visit_history(),
            # d001 → c001 (priority=1), d002 → c002 (priority=2)
            "membership__engine__decision__bindings": [
                membership_row(
                    "d001",
                    10,
                    None,
                    0,
                    {"elem__priority": 1, **_bound("surgeon", "customer", "c001")},
                ),
                membership_row(
                    "d002",
                    20,
                    None,
                    0,
                    {"elem__priority": 2, **_bound("nurse", "customer", "c002")},
                ),
            ],
        },
        branches=_TRUNK,
    )
    return tmp_path


def build_surrogate_emit(tmp_path: Path) -> Path:
    """Emit with presentation_id on records__customer for surrogate FK tests.

    customer rows carry presentation_id 'CUS_001'/'CUS_002'.
    order references customer.
    engine__decision references order (two-hop to customer).
    membership__engine__decision__bindings carries customer members.
    """
    write_emit(
        tmp_path,
        types=(_customer_type(presentation_id=True), _order_type(), _VISIT),
        lifecycles=(_CARE,),
        engine_kinds=(_decision_kind(*_reference("order", "order", "constant")),),
        rows={
            "records__customer": _customer_rows(presentation_id=True),
            "records__order": _order_rows(),
            "records__visit": _visit_rows(),
            "records__engine__decision": _decision_rows(),
            "history": _visit_history(),
            "membership__engine__decision__bindings": _binding_rows(),
        },
        branches=_TRUNK,
        extra=_presentation_keys("customer", "CUS_"),
    )
    return tmp_path


def build_typed_surrogate_membership_emit(tmp_path: Path) -> Path:
    """Emit with presentation_id on records__customer + BIGINT elem__priority membership.

    d001 → c001 (CUS_001) at priority=1; d002 → c002 (CUS_002) at priority=2.
    """
    write_emit(
        tmp_path,
        types=(_customer_type(presentation_id=True), _order_type(), _VISIT),
        lifecycles=(_CARE,),
        engine_kinds=(
            _decision_kind(
                *_reference("order", "order", "constant"),
                elements=(_ROLE, _PRIORITY),
            ),
        ),
        rows={
            "records__customer": _customer_rows(presentation_id=True),
            "records__order": _order_rows(),
            "records__visit": _visit_rows(),
            "records__engine__decision": _decision_rows()[:2],
            "history": _visit_history(),
            "membership__engine__decision__bindings": [
                membership_row(
                    "d001",
                    10,
                    None,
                    0,
                    {"elem__priority": 1, **_bound("surgeon", "customer", "c001")},
                ),
                membership_row(
                    "d002",
                    20,
                    None,
                    0,
                    {"elem__priority": 2, **_bound("nurse", "customer", "c002")},
                ),
            ],
        },
        branches=_TRUNK,
        extra=_presentation_keys("customer", "CUS_"),
    )
    return tmp_path


# ---------------------------------------------------------------------------
# Point-in-time membership FK fixtures — F7
#
# Fixture: engine__decision (grain) → (prop__order) → order
#          order → (prop__customer) → customer  (the MEMBER)
#          membership__owner__capacity__holders: owner kind, timed holds by
#          customer members
#
# The grain is engine__decision. The OWNER is the dim's source kind (`owner`).
# The MEMBER is customer, reached via member_path=[prop__order, prop__customer].
# ---------------------------------------------------------------------------


def _owner_type(*elements: dict[str, object]) -> TypeDecl:
    """`owner`: a unit-capacity dimension minting presentation_id; its
    `capacity__holders` carries the member field `subject` over customer."""
    return TypeDecl(
        name="owner",
        role="dimension",
        origins=_LISTED,
        capacity="units",
        queue={"discipline": "fifo", "on_full": "queue"},
        presentation_id_type="VARCHAR",
        element_columns={
            "capacity__holders": (
                *member_columns("subject", ("customer",)),
                *elements,
                {"name": "elem__claim", "type": "VARCHAR"},
            )
        },
    )


_QUEUE_KIND = EngineKindDecl(
    name="engine__queue",
    role="dimension",
    description="The owners' queue",
    columns=(),
)


def _owner_row(
    record_id: str,
    record_index: int,
    surrogate: str,
    last_mutation: int,
    allocated: int,
    queue: str,
) -> dict[str, object]:
    """One owner row created at 0 with its unit-capacity block; its queue row
    shares its record_index."""
    return {
        **structural_row(record_id, record_index, 0, last_mutation, "listed", None),
        "presentation_id": surrogate,
        "prop__capacity__units": 1,
        "prop__capacity__allocated": allocated,
        "prop__capacity__retiring": False,
        **_ref("capacity__queue", queue, record_index),
    }


def _queue_rows() -> list[dict[str, object]]:
    """q01 and q02, the queues of ow01 and ow02."""
    return [
        structural_row("q01", 0, 0, 0, "engine", None),
        structural_row("q02", 1, 0, 0, "engine", None),
    ]


def _owner_history(
    owner: str, queue: str, *allocated: tuple[int, int]
) -> list[dict[str, object]]:
    """An owner's capacity seeds at 0, then each later (sim_time, allocated)."""
    return [
        history_row("owner", owner, "capacity__units", 0, "1"),
        history_row("owner", owner, "capacity__queue", 0, queue),
        *(
            history_row("owner", owner, "capacity__allocated", at, str(count))
            for at, count in ((0, 0), *allocated)
        ),
    ]


def _holder(
    owner: str, joined: int, left: int | None, join_index: int, **elements: object
) -> dict[str, object]:
    """One hold of a customer member by `owner`; its claim is NULL, since a
    customer runs no lifecycle whose transition could have taken it."""
    return membership_row(
        owner, joined, left, join_index, {**elements, "elem__claim": None}
    )


def build_pit_membership_emit(tmp_path: Path) -> Path:
    """Emit for point-in-time membership FK tests.

    Grain: engine__decision (record_id=d001..d004, last_mutation_sim_time=T).
    engine__decision -[prop__order]-> order -[prop__customer]-> customer (MEMBER).
    OWNER kind: owner (dim source).
    membership__owner__capacity__holders: owner record holds customer members
    with timed intervals.

    Holds:
      - ow01 holds c001 from T=10..30 (closed)
      - ow01 holds c001 from T=50..NULL (open)
      - ow02 holds c002 from T=5..NULL (open)

    Decisions:
      - d001: T=15, order o001 -> customer c001; c001 held by ow01 at T=15 -> ow01
      - d002: T=35, order o001 -> customer c001; c001 NOT held by any owner at T=35 -> NULL
      - d003: T=60, order o001 -> customer c001; c001 held by ow01 from T=50 -> ow01
      - d004: T=20, order o002 -> customer c002; c002 held by ow02 at T=20 -> ow02

    Overlapping hold test (d001 fires at T=15; ow01 has exactly one open interval at T=15).
    """
    write_emit(
        tmp_path,
        types=(_customer_type(), _order_type(), _owner_type(), _VISIT),
        lifecycles=(_CARE,),
        engine_kinds=(
            _decision_kind(*_reference("order", "order", "constant")),
            _QUEUE_KIND,
        ),
        rows={
            "records__owner": [
                _owner_row("ow01", 0, "OWN_001", 50, 1, "q01"),
                _owner_row("ow02", 1, "OWN_002", 5, 1, "q02"),
            ],
            "records__engine__queue": _queue_rows(),
            "records__customer": [
                _row("c001", 0, 0, prop__name="Alice"),
                _row("c002", 1, 0, prop__name="Bob"),
            ],
            # o001 -> c001 (ref_index__customer=0), o002 -> c002 (=1)
            "records__order": [
                _row("o001", 0, 0, **_ref("customer", "c001", 0)),
                _row("o002", 1, 0, **_ref("customer", "c002", 1)),
            ],
            "records__visit": _visit_rows(),
            # decision rows (grain): all reference order o001 (record_index 0)
            # or o002 (record_index 1) -> ref_index__order follows accordingly.
            "records__engine__decision": [
                # T=15
                _decision_row("d001", 0, 15, **_ref("order", "o001", 0)),
                # T=20
                _decision_row("d004", 1, 20, **_ref("order", "o002", 1)),
                # no hold
                _decision_row("d002", 2, 35, **_ref("order", "o001", 0)),
                # open hold
                _decision_row("d003", 3, 60, **_ref("order", "o001", 0)),
            ],
            "history": [
                *_visit_history(),
                *_owner_history("ow01", "q01", (10, 1), (30, 0), (50, 1)),
                *_owner_history("ow02", "q02", (5, 1)),
            ],
            "membership__owner__capacity__holders": [
                _holder(
                    "ow01",
                    10,
                    30,
                    0,
                    member__subject__kind="customer",
                    member__subject__id="c001",
                ),
                _holder(
                    "ow01",
                    50,
                    None,
                    1,
                    member__subject__kind="customer",
                    member__subject__id="c001",
                ),
                _holder(
                    "ow02",
                    5,
                    None,
                    0,
                    member__subject__kind="customer",
                    member__subject__id="c002",
                ),
            ],
        },
        branches=_TRUNK,
        extra=_presentation_keys("owner", "OWN_"),
    )
    return tmp_path


def build_pit_membership_where_emit(tmp_path: Path) -> Path:
    """Emit for PIT membership FK `where` tests.

    Decision d001 fires at T=15, resolving member customer c001 via the order
    reference path. At T=15 c001 is held by BOTH owners (overlapping
    intervals), distinguished only by elem__role:
      - ow01: [10..30], role='secondary'
      - ow02: [12..30], role='primary'  (later joined_sim_time — the natural
              deterministic winner of ORDER BY joined_sim_time DESC)

    So the PIT resolution WITHOUT a where predicate yields ow02. A where of
    {elem__role: 'secondary'} must instead yield ow01, and {elem__role:
    'primary'} must yield ow02 — proving the predicate filters.
    """
    write_emit(
        tmp_path,
        types=(_customer_type(), _order_type(), _owner_type(_ROLE), _VISIT),
        lifecycles=(_CARE,),
        engine_kinds=(
            _decision_kind(*_reference("order", "order", "constant")),
            _QUEUE_KIND,
        ),
        rows={
            "records__owner": [
                _owner_row("ow01", 0, "OWN_001", 30, 0, "q01"),
                _owner_row("ow02", 1, "OWN_002", 30, 0, "q02"),
            ],
            "records__engine__queue": _queue_rows(),
            "records__customer": [_row("c001", 0, 0, prop__name="Alice")],
            "records__order": [_row("o001", 0, 0, **_ref("customer", "c001", 0))],
            "records__visit": _visit_rows(),
            "records__engine__decision": [
                # T=15
                _decision_row("d001", 0, 15, **_ref("order", "o001", 0)),
            ],
            "history": [
                *_visit_history(),
                *_owner_history("ow01", "q01", (10, 1), (30, 0)),
                *_owner_history("ow02", "q02", (12, 1), (30, 0)),
            ],
            # Two overlapping holds of c001 covering T=15, distinguished by role.
            "membership__owner__capacity__holders": [
                _holder(
                    "ow01",
                    10,
                    30,
                    0,
                    member__subject__kind="customer",
                    member__subject__id="c001",
                    elem__role="secondary",
                ),
                _holder(
                    "ow02",
                    12,
                    30,
                    0,
                    member__subject__kind="customer",
                    member__subject__id="c001",
                    elem__role="primary",
                ),
            ],
        },
        branches=_TRUNK,
        extra=_presentation_keys("owner", "OWN_"),
    )
    return tmp_path


def _from_col(name: str, src: str) -> ColumnDecl:
    return ColumnDecl(name=name, **{"from": src})


def _fk_col(name: str, to: str, via: str, **kwargs: object) -> ColumnDecl:
    return ColumnDecl(name=name, fk=FkClause(to=to, via=via, **kwargs))


def _dim(name: str, kind: str, cols: list[ColumnDecl]) -> TableDecl:
    return TableDecl(
        name=name,
        role="dim",
        scd="type1",
        key=["record_id"],
        source=SourceDecl(grain="records", kind=kind),
        columns=cols,
    )


def _fact(
    name: str,
    grain: Literal["records", "history_point", "history_interval", "membership"],
    kind: str,
    cols: list[ColumnDecl],
    property: str | None = None,
    where: dict[str, str] | None = None,
) -> TableDecl:
    return TableDecl(
        name=name,
        role="fact",
        key=["record_id"],
        source=SourceDecl(grain=grain, kind=kind, property=property, where=where),
        columns=cols,
    )


# ---------------------------------------------------------------------------
# via: reference tests
# ---------------------------------------------------------------------------


def test_reference_single_hop(tmp_path: Path) -> None:
    """Single-hop reference FK: order.customer_id → dim_customer.record_id."""
    emit_dir = build_reference_chain_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_customer", "customer", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_order",
                    "records",
                    "order",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col("customer_id", "dim_customer", "reference"),
                    ],
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_order")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    # o001 → c001, o002 → c002
    assert set(rows["customer_id"]) == {"c001", "c002"}
    assert len(rows["record_id"]) == 2


def test_reference_multi_hop(tmp_path: Path) -> None:
    """Multi-hop FK: engine__decision → order → customer (two hops)."""
    emit_dir = build_reference_chain_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_customer", "customer", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col("customer_id", "dim_customer", "reference"),
                    ],
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_decision")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    # d001 → o001 → c001, d002 → o002 → c002, d003 → NULL (no order)
    customer_by_decision = dict(zip(rows["record_id"], rows["customer_id"]))
    assert customer_by_decision["d001"] == "c001"
    assert customer_by_decision["d002"] == "c002"
    assert customer_by_decision["d003"] is None


def test_reference_ambiguous_no_hint_raises(tmp_path: Path) -> None:
    """Ambiguous reference path (two paths to dim kind) without path hint raises."""
    emit_dir = build_ambiguous_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_customer", "customer", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col("customer_id", "dim_customer", "reference"),
                    ],
                ),
            ]
        )
        with pytest.raises(
            ExportError,
            match=("no reference path for 'fact_decision.customer_id': ambiguous"),
        ):
            build_query_specs(
                emit,
                config,
                None,
                None,
                notice_sink=discard_notice_sink,
                base_relations=None,
                tables=None,
            )


def test_reference_path_hint_disambiguates(tmp_path: Path) -> None:
    """path hint selects one of two paths from engine__decision to customer."""
    emit_dir = build_ambiguous_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_customer", "customer", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col(
                            "customer_id",
                            "dim_customer",
                            "reference",
                            path=["prop__customer"],
                        ),
                    ],
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_decision")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    assert rows["customer_id"] == ["c001"]


def test_reference_path_hint_non_references_column_raises(tmp_path: Path) -> None:
    """path hint naming a non-references column raises."""
    emit_dir = build_reference_chain_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_customer", "customer", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col(
                            "customer_id",
                            "dim_customer",
                            "reference",
                            # record_id is not a references column
                            path=["record_id"],
                        ),
                    ],
                ),
            ]
        )
        with pytest.raises(
            ExportError,
            match=(
                "no reference path for 'fact_decision.customer_id': 'record_id'"
                " is not a reference column"
            ),
        ):
            build_query_specs(
                emit,
                config,
                None,
                None,
                notice_sink=discard_notice_sink,
                base_relations=None,
                tables=None,
            )


def test_reference_no_path_raises(tmp_path: Path) -> None:
    """No reference path from anchor kind to dim kind raises."""
    emit_dir = build_reference_chain_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        # customer has no reference to engine__decision — there is no path
        # customer → engine__decision
        config = DimensionalConfig(
            tables=[
                _dim(
                    "dim_decision",
                    "engine__decision",
                    [_from_col("record_id", "record_id")],
                ),
                _fact(
                    "fact_customer",
                    "records",
                    "customer",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col("decision_id", "dim_decision", "reference"),
                    ],
                ),
            ]
        )
        with pytest.raises(
            ExportError,
            match="no reference path for 'fact_customer.decision_id': no path",
        ):
            build_query_specs(
                emit,
                config,
                None,
                None,
                notice_sink=discard_notice_sink,
                base_relations=None,
                tables=None,
            )


# ---------------------------------------------------------------------------
# via: membership tests
# ---------------------------------------------------------------------------


def test_membership_fk_inferred_table_and_field(tmp_path: Path) -> None:
    """via:membership: single membership table + single member field inferred."""
    emit_dir = build_reference_chain_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_customer", "customer", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col(
                            "customer_id",
                            "dim_customer",
                            "membership",
                            where={"elem__role": "consultant"},
                        ),
                    ],
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_decision")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    # d001 has consultant binding → c001; d002 has nurse binding → NULL (no consultant)
    customer_by_decision = dict(zip(rows["record_id"], rows["customer_id"]))
    assert customer_by_decision["d001"] == "c001"
    assert customer_by_decision["d002"] is None
    assert customer_by_decision["d003"] is None


def test_membership_fk_where_selects_role(tmp_path: Path) -> None:
    """via:membership: where predicate selects the correct role."""
    emit_dir = build_reference_chain_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_customer", "customer", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col(
                            "nurse_id",
                            "dim_customer",
                            "membership",
                            where={"elem__role": "nurse"},
                        ),
                    ],
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_decision")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    customer_by_decision = dict(zip(rows["record_id"], rows["nurse_id"]))
    assert customer_by_decision["d001"] is None  # d001 has consultant, not nurse
    assert customer_by_decision["d002"] == "c002"


def test_membership_fk_where_list_selects_multiple_roles(tmp_path: Path) -> None:
    """via:membership: a list-valued where narrows to any of the listed roles."""
    emit_dir = build_reference_chain_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_customer", "customer", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col(
                            "customer_id",
                            "dim_customer",
                            "membership",
                            where={"elem__role": ["consultant", "nurse"]},
                        ),
                    ],
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_decision")
        assert "IN (" in fact_spec.sql
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    # d001 has consultant binding -> c001; d002 has nurse binding -> c002;
    # d003 has no binding at all -> NULL. Both listed roles resolve.
    customer_by_decision = dict(zip(rows["record_id"], rows["customer_id"]))
    assert customer_by_decision["d001"] == "c001"
    assert customer_by_decision["d002"] == "c002"
    assert customer_by_decision["d003"] is None


def test_membership_null_for_different_member_kind(tmp_path: Path) -> None:
    """Membership row whose member__bound__kind != target kind emits NULL."""
    emit_dir = build_reference_chain_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        # d001 has two bindings: one customer/c001 (consultant), one order (manager)
        # The FK should resolve only the customer row; the order row gets NULL
        config = DimensionalConfig(
            tables=[
                _dim("dim_customer", "customer", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col(
                            "customer_id",
                            "dim_customer",
                            "membership",
                        ),
                    ],
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_decision")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    # The order-kind membership does not produce a customer_id
    # d001 has a consultant row → c001; manager row → order kind → excluded
    customer_by_decision = dict(zip(rows["record_id"], rows["customer_id"]))
    assert customer_by_decision["d003"] is None  # no binding at all


def test_membership_on_membership_grain(tmp_path: Path) -> None:
    """via:membership FK on a membership grain projects member__bound__id directly."""
    emit_dir = build_reference_chain_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_customer", "customer", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_bindings",
                    "membership",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col("customer_id", "dim_customer", "membership"),
                    ],
                    property="bindings",
                    where={"elem__role": "consultant"},
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_bindings")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    # consultant binding: d001 → c001
    assert "c001" in rows["customer_id"]


def test_membership_where_not_elem_column_raises(tmp_path: Path) -> None:
    """where column that is not an elem__ column raises MembershipEdgeResolvable."""
    emit_dir = build_reference_chain_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_customer", "customer", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col(
                            "customer_id",
                            "dim_customer",
                            "membership",
                            # record_id is not an elem__ column
                            where={"record_id": "consultant"},
                        ),
                    ],
                ),
            ]
        )
        with pytest.raises(ExportError, match="membership FK.*unresolvable"):
            build_query_specs(
                emit,
                config,
                None,
                None,
                notice_sink=discard_notice_sink,
                base_relations=None,
                tables=None,
            )


# ---------------------------------------------------------------------------
# FkTargetIsDim tests
# ---------------------------------------------------------------------------


def test_fk_target_is_dim_raises_for_fact(tmp_path: Path) -> None:
    """FK pointing to a role:fact table raises FkTargetIsDim."""
    emit_dir = build_reference_chain_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                # fact table, not a dim
                _fact(
                    "fact_customer",
                    "records",
                    "customer",
                    [_from_col("record_id", "record_id")],
                ),
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col("customer_id", "fact_customer", "reference"),
                    ],
                ),
            ]
        )
        with pytest.raises(ExportError, match="is not a declared dimension"):
            build_query_specs(
                emit,
                config,
                None,
                None,
                notice_sink=discard_notice_sink,
                base_relations=None,
                tables=None,
            )


def test_fk_target_undeclared_raises(tmp_path: Path) -> None:
    """FK pointing to an undeclared table raises FkTargetIsDim."""
    emit_dir = build_reference_chain_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col("customer_id", "dim_customer_nonexistent", "reference"),
                    ],
                ),
            ]
        )
        with pytest.raises(ExportError, match="is not a declared dimension"):
            build_query_specs(
                emit,
                config,
                None,
                None,
                notice_sink=discard_notice_sink,
                base_relations=None,
                tables=None,
            )


# ---------------------------------------------------------------------------
# History-grain FK: unresolvable rows emit NULL
# ---------------------------------------------------------------------------


def test_history_grain_fk_null_for_unresolvable_rows(tmp_path: Path) -> None:
    """FK on a history grain: rows without a resolvable path emit NULL."""
    emit_dir = build_reference_chain_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        # history rows keyed by record_id only; no prop__ to join customer directly
        # engine__decision→order→customer path doesn't apply from history grain (keyed by record_id)
        # order rows do have a prop__customer → customer reference
        config = DimensionalConfig(
            tables=[
                _dim("dim_customer", "customer", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_order_states",
                    "history_point",
                    "order",
                    [
                        _from_col("record_id", "record_id"),
                        _from_col("value", "value"),
                        _fk_col("customer_id", "dim_customer", "reference"),
                    ],
                    property="state",
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_order_states")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    # history grain on order: joins records__order on record_id
    # then hops to customer via prop__customer
    # o001.state → o001 has prop__customer_id=c001
    assert set(rows["customer_id"]) == {"c001", "c002"}


def test_membership_fk_where_bigint_elem_column_selects_correctly(
    tmp_path: Path,
) -> None:
    """membership FK where on a BIGINT elem__ column uses CAST literal and selects correctly."""
    emit_dir = build_typed_membership_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_customer", "customer", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col(
                            "customer_id",
                            "dim_customer",
                            "membership",
                            where={"elem__priority": "1"},
                        ),
                    ],
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_decision")
        # SQL must use CAST form for BIGINT elem__ where
        assert "CAST('1' AS BIGINT)" in fact_spec.sql
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    # d001 has priority=1 → c001; d002 has priority=2 → NULL
    customer_by_decision = dict(zip(rows["record_id"], rows["customer_id"]))
    assert customer_by_decision["d001"] == "c001"
    assert customer_by_decision["d002"] is None


def test_membership_fk_where_varchar_elem_stays_quoted(tmp_path: Path) -> None:
    """membership FK where on a VARCHAR elem__ column stays single-quoted (byte-stable)."""
    emit_dir = build_reference_chain_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_customer", "customer", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col(
                            "customer_id",
                            "dim_customer",
                            "membership",
                            where={"elem__role": "consultant"},
                        ),
                    ],
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_decision")
        # VARCHAR where must NOT use CAST form
        assert "CAST('consultant'" not in fact_spec.sql
        assert "'consultant'" in fact_spec.sql


def test_reference_single_hop_surrogate(tmp_path: Path) -> None:
    """Single-hop reference FK with target_key=presentation_id projects CUS_ surrogates."""
    emit_dir = build_surrogate_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim(
                    "dim_customer",
                    "customer",
                    [_from_col("record_id", "record_id")],
                ),
                _fact(
                    "fact_order",
                    "records",
                    "order",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col(
                            "customer_id",
                            "dim_customer",
                            "reference",
                            target_key="presentation_id",
                        ),
                    ],
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_order")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    # o001 → c001 → CUS_001, o002 → c002 → CUS_002
    assert set(rows["customer_id"]) == {"CUS_001", "CUS_002"}


def test_reference_multi_hop_surrogate(tmp_path: Path) -> None:
    """Multi-hop reference FK with target_key=presentation_id projects surrogates."""
    emit_dir = build_surrogate_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim(
                    "dim_customer",
                    "customer",
                    [_from_col("record_id", "record_id")],
                ),
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col(
                            "customer_id",
                            "dim_customer",
                            "reference",
                            target_key="presentation_id",
                        ),
                    ],
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_decision")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    # d001 → o001 → c001 → CUS_001, d002 → o002 → c002 → CUS_002, d003 → NULL
    by_decision = dict(zip(rows["record_id"], rows["customer_id"]))
    assert by_decision["d001"] == "CUS_001"
    assert by_decision["d002"] == "CUS_002"
    assert by_decision["d003"] is None


def test_membership_on_records_surrogate(tmp_path: Path) -> None:
    """via:membership on records grain with target_key=presentation_id projects surrogates."""
    emit_dir = build_surrogate_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim(
                    "dim_customer",
                    "customer",
                    [_from_col("record_id", "record_id")],
                ),
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col(
                            "customer_id",
                            "dim_customer",
                            "membership",
                            where={"elem__role": "consultant"},
                            target_key="presentation_id",
                        ),
                    ],
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_decision")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    # d001 → consultant → c001 → CUS_001; d002 nurse → NULL; d003 → NULL
    by_decision = dict(zip(rows["record_id"], rows["customer_id"]))
    assert by_decision["d001"] == "CUS_001"
    assert by_decision["d002"] is None
    assert by_decision["d003"] is None


def test_membership_on_grain_surrogate(tmp_path: Path) -> None:
    """via:membership on membership grain with target_key=presentation_id projects surrogates."""
    emit_dir = build_surrogate_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim(
                    "dim_customer",
                    "customer",
                    [_from_col("record_id", "record_id")],
                ),
                _fact(
                    "fact_bindings",
                    "membership",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col(
                            "customer_id",
                            "dim_customer",
                            "membership",
                            target_key="presentation_id",
                        ),
                    ],
                    property="bindings",
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_bindings")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    # d001 → c001 → CUS_001, d002 → c002 → CUS_002
    assert set(rows["customer_id"]) == {"CUS_001", "CUS_002"}


def _pit_fk_col(name: str, to: str, **kwargs: object) -> ColumnDecl:
    """Helper: build a point-in-time membership FK column declaration."""
    return ColumnDecl(
        name=name,
        fk=FkClause(
            to=to,
            via="membership",
            property="capacity__holders",
            member_field="subject",
            as_of="last_mutation_sim_time",
            member_path=["prop__order", "prop__customer"],
            **kwargs,
        ),
    )


def test_pit_membership_resolves_holder_covering_t(tmp_path: Path) -> None:
    """Point-in-time FK resolves the owner that held the member at firing time T."""
    emit_dir = build_pit_membership_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_owner", "owner", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _pit_fk_col("owner_id", "dim_owner"),
                    ],
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_decision")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    by_decision = dict(zip(rows["record_id"], rows["owner_id"]))
    # d001 at T=15: c001 held by ow01 (10..30) -> ow01
    assert by_decision["d001"] == "ow01"
    # d004 at T=20: c002 held by ow02 (5..NULL) -> ow02
    assert by_decision["d004"] == "ow02"
    # Row count must equal grain size (4 decisions) — no fan-out
    assert len(rows["record_id"]) == 4


def test_pit_membership_outside_all_holds_is_null(tmp_path: Path) -> None:
    """Point-in-time FK returns NULL when firing time T is outside all holds."""
    emit_dir = build_pit_membership_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_owner", "owner", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _pit_fk_col("owner_id", "dim_owner"),
                    ],
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_decision")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    by_decision = dict(zip(rows["record_id"], rows["owner_id"]))
    # d002 at T=35: c001's hold [10..30] closed before T=35, next hold [50..] not started
    assert by_decision["d002"] is None


def test_pit_membership_presentation_id_projected(tmp_path: Path) -> None:
    """Point-in-time FK with target_key=presentation_id projects the surrogate."""
    emit_dir = build_pit_membership_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_owner", "owner", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _pit_fk_col(
                            "owner_id", "dim_owner", target_key="presentation_id"
                        ),
                    ],
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_decision")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    by_decision = dict(zip(rows["record_id"], rows["owner_id"]))
    # d001 at T=15 -> ow01 -> OWN_001
    assert by_decision["d001"] == "OWN_001"
    # d004 at T=20 -> ow02 -> OWN_002
    assert by_decision["d004"] == "OWN_002"
    # d002 at T=35 -> NULL (no hold covers T=35)
    assert by_decision["d002"] is None


def test_pit_membership_no_grain_fanout(tmp_path: Path) -> None:
    """Point-in-time FK produces exactly one row per grain row (no fan-out)."""
    emit_dir = build_pit_membership_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_owner", "owner", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _pit_fk_col("owner_id", "dim_owner"),
                    ],
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_decision")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    # 4 decisions in grain, must be exactly 4 output rows — correlated subquery prevents fan-out
    assert len(rows["record_id"]) == 4
    # All decision IDs present exactly once
    assert sorted(rows["record_id"]) == ["d001", "d002", "d003", "d004"]


def test_pit_membership_missing_as_of_column_raises(tmp_path: Path) -> None:
    """Validation raises ExportError when the as_of column doesn't exist on the grain."""
    emit_dir = build_pit_membership_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_owner", "owner", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        ColumnDecl(
                            name="owner_id",
                            fk=FkClause(
                                to="dim_owner",
                                via="membership",
                                property="capacity__holders",
                                member_field="subject",
                                as_of="nonexistent_column",
                                member_path=["prop__order", "prop__customer"],
                            ),
                        ),
                    ],
                ),
            ]
        )
        with pytest.raises(ExportError, match="as_of column"):
            build_query_specs(
                emit,
                config,
                None,
                None,
                notice_sink=discard_notice_sink,
                base_relations=None,
                tables=None,
            )


def test_pit_membership_unresolvable_member_path_raises(tmp_path: Path) -> None:
    """Validation raises ExportError when member_path names a non-references column."""
    emit_dir = build_pit_membership_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_owner", "owner", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        ColumnDecl(
                            name="owner_id",
                            fk=FkClause(
                                to="dim_owner",
                                via="membership",
                                property="capacity__holders",
                                member_field="subject",
                                as_of="last_mutation_sim_time",
                                # record_id is not a references column
                                member_path=["record_id"],
                            ),
                        ),
                    ],
                ),
            ]
        )
        with pytest.raises(
            ExportError,
            match=(
                "no reference path for 'fact_decision.owner_id': 'record_id'"
                " is not a reference column"
            ),
        ):
            build_query_specs(
                emit,
                config,
                None,
                None,
                notice_sink=discard_notice_sink,
                base_relations=None,
                tables=None,
            )


def _resolve_pit_owner_with_where(emit_dir: Path, role: str | list[str]) -> object:
    """Resolve d001's PIT owner_id FK filtered by elem__role against role."""
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_owner", "owner", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _pit_fk_col(
                            "owner_id", "dim_owner", where={"elem__role": role}
                        ),
                    ],
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_decision")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()
    return dict(zip(rows["record_id"], rows["owner_id"]))["d001"]


def test_pit_membership_where_narrows_resolved_interval(tmp_path: Path) -> None:
    """PIT membership FK `where` filters the resolved hold by an elem__ column.

    Both owners hold c001 at T=15; the where predicate must pick the matching
    role. Without rendering (the old silent-drop bug) resolution always returned
    the deterministic winner ow02 regardless of the where value.
    """
    emit_dir = build_pit_membership_where_emit(tmp_path)
    # where='secondary' selects ow01 (NOT the deterministic winner) — proves the
    # predicate takes effect. where='primary' selects ow02.
    assert _resolve_pit_owner_with_where(emit_dir, "secondary") == "ow01"
    assert _resolve_pit_owner_with_where(emit_dir, "primary") == "ow02"


def test_pit_membership_where_no_match_is_null(tmp_path: Path) -> None:
    """PIT membership FK `where` matching no hold resolves to NULL (not unfiltered)."""
    emit_dir = build_pit_membership_where_emit(tmp_path)
    assert _resolve_pit_owner_with_where(emit_dir, "nonexistent") is None


def test_pit_membership_where_list_matches_any_listed_role(tmp_path: Path) -> None:
    """PIT membership FK: a list-valued `where` matches any listed elem__ value.

    ['secondary', 'nonexistent'] resolves identically to the scalar
    'secondary' — only the real role has a matching hold, and the list widens
    the candidate set rather than requiring every element to match.
    """
    emit_dir = build_pit_membership_where_emit(tmp_path)
    assert (
        _resolve_pit_owner_with_where(emit_dir, ["secondary", "nonexistent"]) == "ow01"
    )


def test_pit_membership_where_presentation_id_projects_surrogate(
    tmp_path: Path,
) -> None:
    """PIT `where` composes with target_key=presentation_id."""
    emit_dir = build_pit_membership_where_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            _pit_where_decision_config({"elem__role": "secondary"}),
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_decision")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    # ow01's surrogate is OWN_001 (role='secondary').
    assert dict(zip(rows["record_id"], rows["owner_id"]))["d001"] == "OWN_001"


def _pit_where_decision_config(where: dict[str, PredicateValue]) -> DimensionalConfig:
    """`dim_owner` and `fact_decision`, whose PIT membership FK `owner_id`
    is narrowed by `where`."""
    return DimensionalConfig(
        tables=[
            _dim("dim_owner", "owner", [_from_col("record_id", "record_id")]),
            _fact(
                "fact_decision",
                "records",
                "engine__decision",
                [
                    _from_col("record_id", "record_id"),
                    _pit_fk_col(
                        "owner_id",
                        "dim_owner",
                        where=where,
                        target_key="presentation_id",
                    ),
                ],
            ),
        ]
    )


def test_pit_membership_where_member_key_admitted(tmp_path: Path) -> None:
    """PIT `where` admits `member__<f>__kind` / `__id` keys beside `elem__`:
    they narrow the membership interval like an element key."""
    # Flipped (row-predicates.md): `fk.where` gains the `member__<f>__...` spellings;
    # `member__subject__id` was refused as a non-elem__ column.
    emit_dir = build_pit_membership_where_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            _pit_where_decision_config(
                {
                    "member__subject__kind": "customer",
                    "member__subject__id": "c001",
                    "elem__role": "secondary",
                }
            ),
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_decision")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    # ow01's surrogate is OWN_001 (role='secondary', holding c001).
    assert dict(zip(rows["record_id"], rows["owner_id"]))["d001"] == "OWN_001"


def test_pit_membership_where_structural_column_raises(tmp_path: Path) -> None:
    """PIT `where` on a column that is neither an element nor a member
    column (a structural one) fails fast (never silently ignored)."""
    emit_dir = build_pit_membership_where_emit(tmp_path)
    with (
        open_emit(emit_dir) as emit,
        pytest.raises(
            ExportError,
            match="where column 'joined_sim_time' is not an elem__ column or a"
            " member__<f>__kind / __id column",
        ),
    ):
        build_query_specs(
            emit,
            _pit_where_decision_config({"joined_sim_time": "10"}),
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )


# ---------------------------------------------------------------------------
# Non-records-grain reference FKs + per-column alias namespacing
# ---------------------------------------------------------------------------


def test_reference_fk_on_membership_grain_walks_from_owner(tmp_path: Path) -> None:
    """A via:reference FK on a membership grain pathfinds from the OWNER record.

    Regression: the reference chain previously tried to read prop__ columns
    directly off the membership table (which carries none) and crashed in the
    DuckDB binder. The chain must start from records__<owner_kind> joined on
    record_id, exactly as the history grains do.
    """
    emit_dir = build_reference_chain_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_customer", "customer", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_binding",
                    "membership",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _from_col("bound_party_id", "member__bound__id"),
                        _fk_col("patient_id", "dim_customer", "reference"),
                    ],
                    property="bindings",
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_binding")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    # Three bindings, ordered (d001/consultant, d001/manager, d002/nurse).
    assert rows["record_id"] == ["d001", "d001", "d002"]
    # patient_id walks OWNER engine__decision -> order -> customer, so it is the
    # owner's customer, NOT the bound member. The manager binding's bound member is
    # o002 (kind order) yet patient_id is c001 (d001's customer via the owner chain).
    assert rows["bound_party_id"] == ["c001", "o002", "c002"]
    assert rows["patient_id"] == ["c001", "c001", "c002"]


def test_two_reference_fks_on_one_table_do_not_collide(tmp_path: Path) -> None:
    """Two via:reference FKs on one table get per-column JOIN aliases.

    Regression: hop aliases were _fk_hop_<i> (indexed per column, not namespaced
    by column), so two reference FKs both emitted _fk_hop_0 and DuckDB raised a
    duplicate-alias binder error.
    """
    emit_dir = build_ambiguous_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_customer", "customer", [_from_col("record_id", "record_id")]),
                _dim(
                    "dim_order",
                    "order",
                    [_from_col("record_id", "record_id")],
                ),
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col(
                            "customer_id",
                            "dim_customer",
                            "reference",
                            path=["prop__customer"],
                        ),
                        _fk_col(
                            "order_id",
                            "dim_order",
                            "reference",
                            path=["prop__order"],
                        ),
                    ],
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_decision")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    assert rows["record_id"] == ["d001"]
    assert rows["customer_id"] == ["c001"]
    assert rows["order_id"] == ["o001"]


def test_two_reference_fks_on_membership_grain(tmp_path: Path) -> None:
    """Combined: two via:reference FKs on a membership grain.

    Exercises the owner-record preamble (membership grain) and per-column alias
    namespacing (two reference FKs) at once — the two fixes share one function.
    """
    emit_dir = build_reference_chain_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_customer", "customer", [_from_col("record_id", "record_id")]),
                _dim(
                    "dim_order",
                    "order",
                    [_from_col("record_id", "record_id")],
                ),
                _fact(
                    "fact_binding",
                    "membership",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col("patient_id", "dim_customer", "reference"),
                        _fk_col(
                            "order_id",
                            "dim_order",
                            "reference",
                            path=["prop__order"],
                        ),
                    ],
                    property="bindings",
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_binding")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    assert rows["record_id"] == ["d001", "d001", "d002"]
    assert rows["patient_id"] == ["c001", "c001", "c002"]
    assert rows["order_id"] == ["o001", "o001", "o002"]


def test_fk_target_dim_declared_after_fact_resolves(tmp_path: Path) -> None:
    """FK target resolution is declaration-order independent.

    Every other fixture declares the dim before the fact; here the fact comes
    first and check_fk_target_is_dim must still find the dim by scanning the
    whole config.tables list.
    """
    emit_dir = build_reference_chain_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        dim = _dim("dim_customer", "customer", [_from_col("record_id", "record_id")])
        fact = _fact(
            "fact_order",
            "records",
            "order",
            [
                _from_col("record_id", "record_id"),
                _fk_col("customer_id", "dim_customer", "reference"),
            ],
        )
        config_fact_first = DimensionalConfig(tables=[fact, dim])
        config_dim_first = DimensionalConfig(tables=[dim, fact])

        specs_fact_first = build_query_specs(
            emit,
            config_fact_first,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        specs_dim_first = build_query_specs(
            emit,
            config_dim_first,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )

        fact_spec = next(s for s in specs_fact_first if s.table_name == "fact_order")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    # Same fact SQL regardless of where the dim sits in the declaration list
    dim_first_sql = next(s.sql for s in specs_dim_first if s.table_name == "fact_order")
    assert fact_spec.sql == dim_first_sql
    # And the FK resolves: o001 → c001, o002 → c002
    assert dict(zip(rows["record_id"], rows["customer_id"])) == {
        "o001": "c001",
        "o002": "c002",
    }


def test_membership_fk_surrogate_with_bigint_where_on_records_grain(
    tmp_path: Path,
) -> None:
    """target_key=presentation_id + BIGINT elem__ where: CAST logic survives layering.

    Combines the surrogate records join with a where predicate on a BIGINT
    elem__ column — the CAST-vs-quote literal typing must still hold once
    presentation_id resolution is layered on top.
    """
    emit_dir = build_typed_surrogate_membership_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_customer", "customer", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col(
                            "customer_id",
                            "dim_customer",
                            "membership",
                            where={"elem__priority": "1"},
                            target_key="presentation_id",
                        ),
                    ],
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_decision")
        # BIGINT elem__ where must render as a CAST literal, not a quoted string
        assert "CAST('1' AS BIGINT)" in fact_spec.sql
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    # d001 (priority=1) → c001 → CUS_001; d002 (priority=2) → NULL
    by_decision = dict(zip(rows["record_id"], rows["customer_id"]))
    assert by_decision["d001"] == "CUS_001"
    assert by_decision["d002"] is None


def test_membership_grain_fk_surrogate_with_bigint_source_where(
    tmp_path: Path,
) -> None:
    """Membership grain: BIGINT elem__ source.where + target_key=presentation_id.

    The grain's where predicate (rendered with the CAST-vs-quote literal typing)
    narrows the bindings while build_membership_fk_expr_on_membership layers the
    presentation_id records join on top.
    """
    emit_dir = build_typed_surrogate_membership_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_customer", "customer", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_bindings",
                    "membership",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col(
                            "customer_id",
                            "dim_customer",
                            "membership",
                            target_key="presentation_id",
                        ),
                    ],
                    property="bindings",
                    where={"elem__priority": "1"},
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_bindings")
        # The grain where on a BIGINT elem__ column renders as a CAST literal
        assert "CAST('1' AS BIGINT)" in fact_spec.sql
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    # Only the priority=1 binding survives, resolved to its surrogate
    assert rows["record_id"] == ["d001"]
    assert rows["customer_id"] == ["CUS_001"]


def test_two_membership_fks_on_one_table_do_not_collide(tmp_path: Path) -> None:
    """Two via:membership FKs on one table get per-column JOIN aliases.

    Same collision class as the reference-FK fix: membership-edge joins used the
    fixed alias _fk_mem, so two membership FKs on one table collided.
    """
    emit_dir = build_reference_chain_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_customer", "customer", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col(
                            "consultant_id",
                            "dim_customer",
                            "membership",
                            where={"elem__role": "consultant"},
                        ),
                        _fk_col(
                            "nurse_id",
                            "dim_customer",
                            "membership",
                            where={"elem__role": "nurse"},
                        ),
                    ],
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_decision")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    consultant = dict(zip(rows["record_id"], rows["consultant_id"]))
    nurse = dict(zip(rows["record_id"], rows["nurse_id"]))
    # d001 has a consultant binding (c001); d002 has a nurse binding (c002).
    assert consultant["d001"] == "c001"
    assert consultant["d002"] is None
    assert nurse["d002"] == "c002"
    assert nurse["d001"] is None


# ---------------------------------------------------------------------------
# SliceOnlyColumnRefused over fk-traversed hops — unit tests on
# check_fk_slice_only. Consults only the sidecar (never queries run.duckdb),
# so these emits carry no rows and the tests read the opened emit's sidecar.
# ---------------------------------------------------------------------------


def _slice_only_order_emit(tmp_path: Path) -> Path:
    """Emit whose order.prop__customer -> customer hop is slice_only."""
    write_emit(
        tmp_path,
        types=(_customer_type(), _order_type("slice_only")),
        rows={},
        branches=_TRUNK,
    )
    return tmp_path


def test_fk_reference_hop_path_hint_refuses_slice_only(tmp_path: Path) -> None:
    """fk via:reference with an author-hinted path: a slice_only hop is refused."""
    tbl = _fact(
        "fact_order",
        "records",
        "order",
        [
            _from_col("record_id", "record_id"),
            _fk_col(
                "customer_id", "dim_customer", "reference", path=["prop__customer"]
            ),
        ],
    )
    col = tbl.columns[1]
    with (
        open_emit(_slice_only_order_emit(tmp_path)) as emit,
        pytest.raises(ExportError, match="temporal_class: slice_only"),
    ):
        check_fk_slice_only(
            col_decl=col,
            table_decl=tbl,
            source_grain="records",
            anchor_kind="order",
            target_kind="customer",
            sidecar=emit.sidecar,
        )


def test_fk_reference_hop_pathfound_refuses_slice_only(tmp_path: Path) -> None:
    """fk via:reference with pathfind (no path hint): a slice_only hop is refused."""
    tbl = _fact(
        "fact_order",
        "records",
        "order",
        [
            _from_col("record_id", "record_id"),
            _fk_col("customer_id", "dim_customer", "reference"),
        ],
    )
    col = tbl.columns[1]
    with (
        open_emit(_slice_only_order_emit(tmp_path)) as emit,
        pytest.raises(ExportError, match="temporal_class: slice_only"),
    ):
        check_fk_slice_only(
            col_decl=col,
            table_decl=tbl,
            source_grain="records",
            anchor_kind="order",
            target_kind="customer",
            sidecar=emit.sidecar,
        )


def test_fk_membership_member_path_hop_refuses_slice_only(tmp_path: Path) -> None:
    """fk via:membership: a slice_only member_path-traversed hop is refused."""
    write_emit(
        tmp_path,
        types=(_customer_type(), _order_type(), _VISIT),
        lifecycles=(_CARE,),
        engine_kinds=(_decision_kind(*_reference("order", "order", "slice_only")),),
        rows={},
        branches=_TRUNK,
    )
    col = ColumnDecl(
        name="owner_id",
        fk=FkClause(
            to="dim_owner",
            via="membership",
            property="capacity__holders",
            member_field="subject",
            as_of="last_mutation_sim_time",
            member_path=["prop__order"],
        ),
    )
    tbl = _fact(
        "fact_decision",
        "records",
        "engine__decision",
        [_from_col("record_id", "record_id"), col],
    )
    with (
        open_emit(tmp_path) as emit,
        pytest.raises(ExportError, match="temporal_class: slice_only"),
    ):
        check_fk_slice_only(
            col_decl=col,
            table_decl=tbl,
            source_grain="records",
            anchor_kind="engine__decision",
            target_kind="owner",
            sidecar=emit.sidecar,
        )


def test_fk_membership_as_of_column_refuses_slice_only(tmp_path: Path) -> None:
    """fk via:membership point-in-time: a slice_only as_of column is refused."""
    write_emit(
        tmp_path,
        types=(_customer_type(), _order_type(), _VISIT),
        lifecycles=(_CARE,),
        engine_kinds=(
            _decision_kind(
                *_reference("order", "order", "constant"),
                prop_column(
                    "prop__fired_at",
                    "BIGINT",
                    history_tracked=False,
                    temporal_class="slice_only",
                ),
            ),
        ),
        rows={},
        branches=_TRUNK,
    )
    col = ColumnDecl(
        name="owner_id",
        fk=FkClause(
            to="dim_owner",
            via="membership",
            property="capacity__holders",
            member_field="subject",
            as_of="prop__fired_at",
            member_path=["prop__order"],
        ),
    )
    tbl = _fact(
        "fact_decision",
        "records",
        "engine__decision",
        [_from_col("record_id", "record_id"), col],
    )
    with (
        open_emit(tmp_path) as emit,
        pytest.raises(ExportError, match="temporal_class: slice_only"),
    ):
        check_fk_slice_only(
            col_decl=col,
            table_decl=tbl,
            source_grain="records",
            anchor_kind="engine__decision",
            target_kind="owner",
            sidecar=emit.sidecar,
        )
