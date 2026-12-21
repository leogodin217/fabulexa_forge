"""The spanning fixture: one declared emit giving every dimensional rule, both
folds and the recorded trail live input, written through
`_support.sidecar_builder.write_emit` only.

The trunk is sliced at the run's end (`slice_at` 100); the `runtime` anchor is
UTC from 2024-01-01. Record ids, names and the rows that witness each input:

- `customer` (dimension type; lifecycle `loyalty`: `member` initial, `gold`,
  `lapsed` terminal; author property `segment`, constant, with the author
  `enum_domains` entry `retail` / `business`):
  k01 (`listed`, record_index 0, segment `retail`) changes state, `member`
  at 0 then `gold` at 40; k02 (`arrives:signup` number 0, record_index 1,
  segment `business`) is `member` from 15 and re-enters `member` at 70 — a
  lifecycle re-entry that writes only the `slice_only` `entered__loyalty`
  (70) and `last_mutation_sim_time` (70), with no history row, so its
  recorded trail stays 15.
- `courier` (dimension type; unit capacity, fifo queue; author property
  `name`): r01 (`listed`, record_index 0, queue q01) and r02
  (`arrives:agency` number 0, record_index 1, queue q02). r01's
  `capacity__holders` (member field `subject`, member kind `order`): o02 at
  `join_index` 0 with `elem__claim` `route:west` and o01 at `join_index` 1
  with `route:east`, both joining at 30 (o01 leaves at 60) — `elem__claim`
  sorts against `join_index`, so the old element order and the new disagree.
- `depot` (dimension type; booking capacity; author property `name`): d01
  (`listed`); its `booking__free_list` holds one open row (joined 0) and its
  `booking__supply_modulations` none; both membership entries carry
  `engine_written: booking_supply`; `booking__next_opening` moves 0 -> 60 at 50.
- `order` (fact type; lifecycle `fulfilment`: `placed` initial, `dispatched`,
  `delivered` terminal; constant fixed references `customer` and `courier`):
  record_index follows creation order (o01 0, o03 1, o02 2). o01
  (`arrives:web` 0; k01, r01) placed 5, dispatched 30, delivered 60; o03
  (`arrives:web` 1; k01, r02 — so couriers of both origins are named) is
  created at 20 before its lifecycle starts (state NULL, run 0) and placed at
  50 — its first state interval has state NULL; o02 (`arrives:phone` 0; k02,
  r01) placed 25, dispatched 30.
- `parcel` (fact type; origin `made_by:order.pack` with parent `order`, link
  `shipment`, a constant fixed reference to the fact-role `order`): p01
  (o01, number 0), p02 (o02, number 0), p03 (o01, number 1), all at 30.
- `engine__decision` (fact engine kind; constant `lifecycle`, `run` and
  any-kind `subject` over `customer` and `order`): x01 names customer k01
  (`loyalty` run 1, at 40), x02 names order o03 (`fulfilment` run 1, at 50).
- `engine__queue` (dimension engine kind; constant fixed reference `courier`;
  tracked any-kind reference `head` over `customer` and `order`): q01 (r01,
  head NULL throughout) and q02 (r02): q02's head history names `order:o03`
  at 20 then `customer:k02` at 60. Its `waiters` collection's member field
  `subject` lists the dimension-role `customer` (and `order`): o03 waits on
  q02 from 20 to 60, with no claim (its lifecycle had not started when it
  joined); k02 waits from 60, open, claiming `loyalty:member:upgrade`.
- `engine__pairing` (fact engine kind; no value columns): zero rows. Its
  `pairs` collection's member field `partner` lists `courier`;
  `membership__engine__pairing__pairs` has zero rows too.

History spans sim times 0, 5, 10, 15, 20, 25, 30, 40, 50 and 60.

`DUPLICATED_K01_ROW` is the fixture's named row-duplication defect: one exact
extra copy of customer k01's records row, so `records__customer` holds three
rows over two record ids. `CONFLICTING_K01_ROW` is its conflicting-key
sibling: the extra copy carries record_index 7, so k01's rows carry 0 and 7.
"""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING, Literal

from _support.emit_rows import (
    history_row,
    member_columns,
    membership_row,
    role_elements,
    structural_row,
)
from _support.sidecar_builder import (
    Defect,
    EngineKindDecl,
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    any_kind_reference_columns,
    decision_cells,
    decision_columns,
    enum_options,
    key_space,
    partition_key,
    prop_column,
    reference_columns,
    write_emit,
)

if TYPE_CHECKING:
    from pathlib import Path

    import duckdb

_TRUNK: tuple[dict[str, object], ...] = (
    {"fork_path": "trunk", "parent": None, "slice_at": 100, "replication": ""},
)

_LOYALTY = LifecycleDecl(
    name="loyalty",
    initial_state="member",
    states=(
        StateDecl("member"),
        StateDecl("gold"),
        StateDecl("lapsed", terminal=True, deactivates_record=False),
    ),
    roles=(),
)

_FULFILMENT = LifecycleDecl(
    name="fulfilment",
    initial_state="placed",
    states=(
        StateDecl("placed"),
        StateDecl("dispatched"),
        StateDecl("delivered", terminal=True, deactivates_record=False),
    ),
    roles=(),
)


def declare_customer_heads(raw: dict[str, object]) -> dict[str, object]:
    """A `Defect.sidecar` edit: `engine__queue`'s tracked any-kind `head`
    declares `customer` alone."""
    tables = raw["tables"]
    assert isinstance(tables, list)
    queue = next(t for t in tables if t["name"] == "records__engine__queue")
    head = next(c for c in queue["columns"] if c["name"] == "prop__head")
    head["references_kinds"] = ["customer"]
    return raw


def constant_property(name: str, duckdb_type: str) -> dict[str, object]:
    """An untracked, constant-class author property column."""
    return prop_column(
        f"prop__{name}", duckdb_type, history_tracked=False, temporal_class="constant"
    )


def _spanning_types() -> tuple[TypeDecl, ...]:
    """The declared types: customer, courier, depot, order, parcel."""
    roles = {"roles__bound": role_elements(), "roles__output": role_elements()}
    customer = TypeDecl(
        name="customer",
        role="dimension",
        origins=(
            OriginDecl("listed", "listed"),
            OriginDecl("arrives:signup", "arrives", name="signup"),
        ),
        properties=(constant_property("segment", "VARCHAR"),),
        lifecycles=("loyalty",),
        element_columns=roles,
    )
    courier = TypeDecl(
        name="courier",
        role="dimension",
        origins=(
            OriginDecl("listed", "listed"),
            OriginDecl("arrives:agency", "arrives", name="agency"),
        ),
        properties=(constant_property("name", "VARCHAR"),),
        capacity="units",
        queue={"discipline": "fifo", "on_full": "queue"},
        element_columns={
            "capacity__holders": (
                *member_columns("subject", ("order",)),
                {"name": "elem__claim", "type": "VARCHAR"},
            ),
        },
    )
    depot = TypeDecl(
        name="depot",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(constant_property("name", "VARCHAR"),),
        capacity="booking",
        element_columns={
            "booking__free_list": (
                {"name": "elem__slot_start", "type": "BIGINT"},
                {"name": "elem__slot_end", "type": "BIGINT"},
            ),
            "booking__supply_modulations": (
                {"name": "elem__at", "type": "BIGINT"},
                {"name": "elem__delta", "type": "BIGINT"},
            ),
        },
    )
    order = TypeDecl(
        name="order",
        role="fact",
        origins=(
            OriginDecl("arrives:web", "arrives", name="web"),
            OriginDecl("arrives:phone", "arrives", name="phone"),
        ),
        properties=(
            *reference_columns(
                "customer", "customer", history_tracked=False, temporal_class="constant"
            ),
            *reference_columns(
                "courier", "courier", history_tracked=False, temporal_class="constant"
            ),
        ),
        lifecycles=("fulfilment",),
        element_columns=roles,
    )
    parcel = TypeDecl(
        name="parcel",
        role="fact",
        origins=(
            OriginDecl(
                "made_by:order.pack",
                "made_by",
                parent="order",
                link="shipment",
                step="fulfilment.dispatched.pack",
            ),
        ),
    )
    return (customer, courier, depot, order, parcel)


def _spanning_engine_kinds() -> tuple[EngineKindDecl, ...]:
    """The engine kinds: engine__decision, engine__queue and engine__pairing."""
    decision = EngineKindDecl(
        name="engine__decision",
        role="fact",
        description="A decision made on a record's lifecycle run",
        columns=decision_columns(("customer", "order")),
    )
    queue = EngineKindDecl(
        name="engine__queue",
        role="dimension",
        description="A courier's request queue",
        columns=(
            *reference_columns(
                "courier", "courier", history_tracked=False, temporal_class="constant"
            ),
            *any_kind_reference_columns(
                "head",
                ("customer", "order"),
                history_tracked=True,
                temporal_class="tracked",
            ),
        ),
        element_columns={
            "waiters": (
                *member_columns("subject", ("customer", "order")),
                {"name": "elem__on_acquired_rule", "type": "VARCHAR"},
            )
        },
    )
    pairing = EngineKindDecl(
        name="engine__pairing",
        role="fact",
        description="A pairing of couriers; never written in this run",
        columns=(),
        element_columns={"pairs": member_columns("partner", ("courier",))},
    )
    return (decision, queue, pairing)


def _customer_row(
    structural: dict[str, object], state: str, entered: int, segment: str
) -> dict[str, object]:
    """One customer row on its first loyalty run."""
    return {
        **structural,
        "prop__state__loyalty": state,
        "prop__run__loyalty": 1,
        "prop__entered__loyalty": entered,
        "prop__segment": segment,
    }


def _courier_row(
    structural: dict[str, object], units: int, allocated: int, queue: str, name: str
) -> dict[str, object]:
    """One courier row; its queue row shares its record_index."""
    return {
        **structural,
        "prop__capacity__units": units,
        "prop__capacity__allocated": allocated,
        "prop__capacity__retiring": False,
        "prop__capacity__queue": queue,
        "ref_index__capacity__queue": structural["record_index"],
        "prop__name": name,
    }


def _order_row(
    structural: dict[str, object],
    fulfilment: tuple[str, int],
    customer: tuple[str, int],
    courier: tuple[str, int],
) -> dict[str, object]:
    """One order row on its first fulfilment run; `fulfilment` is (state, entered),
    `customer` and `courier` are (record_id, record_index)."""
    state, entered = fulfilment
    return {
        **structural,
        "prop__state__fulfilment": state,
        "prop__run__fulfilment": 1,
        "prop__entered__fulfilment": entered,
        "prop__customer": customer[0],
        "ref_index__customer": customer[1],
        "prop__courier": courier[0],
        "ref_index__courier": courier[1],
    }


def _parcel_row(
    record_id: str, record_index: int, number: int, shipment: tuple[str, int]
) -> dict[str, object]:
    """One parcel made at 30 by the order `shipment` (record_id, record_index)."""
    return {
        **structural_row(record_id, record_index, 30, 30, "made_by:order.pack", number),
        "prop__shipment": shipment[0],
        "ref_index__shipment": shipment[1],
    }


def _queue_row(
    record_id: str,
    record_index: int,
    created: int,
    last_mutation: int,
    courier: str,
    head: tuple[str, str, int] | None,
) -> dict[str, object]:
    """One engine__queue row for `courier`, which shares its record_index;
    `head` is (kind, record_id, record_index) or None."""
    return {
        **structural_row(
            record_id, record_index, created, last_mutation, "engine", None
        ),
        "prop__courier": courier,
        "ref_index__courier": record_index,
        "prop__head": head[1] if head is not None else None,
        "ref_kind__head": head[0] if head is not None else None,
        "ref_index__head": head[2] if head is not None else None,
    }


def _decision_row(
    record_id: str,
    record_index: int,
    created: int,
    lifecycle: str,
    subject: tuple[str, str, int],
) -> dict[str, object]:
    """One engine__decision row on run 1; `subject` is (kind, record_id,
    record_index)."""
    return {
        **structural_row(record_id, record_index, created, created, "engine", None),
        **decision_cells(lifecycle=lifecycle, run=1, subject=subject),
    }


def _spanning_records() -> dict[str, list[dict[str, object]]]:
    """Every records table's rows (see the module docstring)."""
    return {
        "records__customer": [
            _customer_row(
                structural_row("k01", 0, 0, 40, "listed", None), "gold", 40, "retail"
            ),
            _customer_row(
                structural_row("k02", 1, 15, 70, "arrives:signup", 0),
                "member",
                70,
                "business",
            ),
        ],
        "records__courier": [
            _courier_row(
                structural_row("r01", 0, 0, 60, "listed", None), 2, 1, "q01", "Ada"
            ),
            _courier_row(
                structural_row("r02", 1, 10, 10, "arrives:agency", 0),
                1,
                0,
                "q02",
                "Bo",
            ),
        ],
        "records__depot": [
            {
                **structural_row("d01", 0, 0, 50, "listed", None),
                "prop__booking__slot_interval": 30,
                "prop__booking__horizon": 240,
                "prop__booking__min_lead": None,
                "prop__booking__discipline": "fifo",
                "prop__booking__window": None,
                "prop__booking__next_opening": 60,
                "prop__booking__retiring": False,
                "prop__name": "Harbour",
            },
        ],
        "records__order": [
            _order_row(
                structural_row("o01", 0, 5, 60, "arrives:web", 0),
                ("delivered", 60),
                ("k01", 0),
                ("r01", 0),
            ),
            _order_row(
                structural_row("o03", 1, 20, 50, "arrives:web", 1),
                ("placed", 50),
                ("k01", 0),
                ("r02", 1),
            ),
            _order_row(
                structural_row("o02", 2, 25, 30, "arrives:phone", 0),
                ("dispatched", 30),
                ("k02", 1),
                ("r01", 0),
            ),
        ],
        "records__parcel": [
            _parcel_row("p01", 0, 0, ("o01", 0)),
            _parcel_row("p02", 1, 0, ("o02", 2)),
            _parcel_row("p03", 2, 1, ("o01", 0)),
        ],
        "records__engine__decision": [
            _decision_row("x01", 0, 40, "loyalty", ("customer", "k01", 0)),
            _decision_row("x02", 1, 50, "fulfilment", ("order", "o03", 1)),
        ],
        "records__engine__queue": [
            _queue_row("q01", 0, 0, 0, "r01", None),
            _queue_row("q02", 1, 10, 60, "r02", ("customer", "k02", 1)),
        ],
    }


def _spanning_memberships() -> dict[str, list[dict[str, object]]]:
    """Every non-empty membership table's rows (see the module docstring)."""
    return {
        "membership__courier__capacity__holders": [
            membership_row(
                "r01",
                30,
                None,
                0,
                {
                    "member__subject__kind": "order",
                    "member__subject__id": "o02",
                    "elem__claim": "route:west",
                },
            ),
            membership_row(
                "r01",
                30,
                60,
                1,
                {
                    "member__subject__kind": "order",
                    "member__subject__id": "o01",
                    "elem__claim": "route:east",
                },
            ),
        ],
        "membership__depot__booking__free_list": [
            membership_row(
                "d01", 0, None, 0, {"elem__slot_start": 60, "elem__slot_end": 90}
            ),
        ],
        "membership__engine__queue__waiters": [
            membership_row(
                "q02",
                20,
                60,
                0,
                {
                    "member__subject__kind": "order",
                    "member__subject__id": "o03",
                    "elem__on_acquired_rule": None,
                },
            ),
            membership_row(
                "q02",
                60,
                None,
                1,
                {
                    "member__subject__kind": "customer",
                    "member__subject__id": "k02",
                    "elem__on_acquired_rule": "loyalty:member:upgrade",
                },
            ),
        ],
    }


def _spanning_history() -> list[dict[str, object]]:
    """Every tracked series, creation-seed rows included."""
    return [
        history_row("courier", "r01", "capacity__units", 0, "2"),
        history_row("courier", "r01", "capacity__allocated", 0, "0"),
        history_row("courier", "r01", "capacity__allocated", 30, "2"),
        history_row("courier", "r01", "capacity__allocated", 60, "1"),
        history_row("courier", "r01", "capacity__queue", 0, "q01"),
        history_row("courier", "r02", "capacity__units", 10, "1"),
        history_row("courier", "r02", "capacity__allocated", 10, "0"),
        history_row("courier", "r02", "capacity__queue", 10, "q02"),
        history_row("customer", "k01", "state__loyalty", 0, "member"),
        history_row("customer", "k01", "run__loyalty", 0, "1"),
        history_row("customer", "k01", "state__loyalty", 40, "gold"),
        history_row("customer", "k02", "state__loyalty", 15, "member"),
        history_row("customer", "k02", "run__loyalty", 15, "1"),
        history_row("depot", "d01", "booking__next_opening", 0, "0"),
        history_row("depot", "d01", "booking__next_opening", 50, "60"),
        history_row("engine__queue", "q01", "head", 0, None),
        history_row("engine__queue", "q02", "head", 10, None),
        history_row("engine__queue", "q02", "head", 20, "order:o03"),
        history_row("engine__queue", "q02", "head", 60, "customer:k02"),
        history_row("order", "o01", "state__fulfilment", 5, "placed"),
        history_row("order", "o01", "run__fulfilment", 5, "1"),
        history_row("order", "o01", "state__fulfilment", 30, "dispatched"),
        history_row("order", "o01", "state__fulfilment", 60, "delivered"),
        history_row("order", "o02", "state__fulfilment", 25, "placed"),
        history_row("order", "o02", "run__fulfilment", 25, "1"),
        history_row("order", "o02", "state__fulfilment", 30, "dispatched"),
        history_row("order", "o03", "state__fulfilment", 20, None),
        history_row("order", "o03", "run__fulfilment", 20, "0"),
        history_row("order", "o03", "state__fulfilment", 50, "placed"),
        history_row("order", "o03", "run__fulfilment", 50, "1"),
    ]


def _spanning_extra() -> dict[str, object]:
    """The `runtime` anchor and the author `enum_domains` of `customer.segment`."""
    return {
        "runtime": {
            "timezone": "UTC",
            "start_datetime": "2024-01-01T00:00:00+00:00",
        },
        "enum_domains": {"customer": {"segment": enum_options("retail", "business")}},
    }


def _duplicate_k01_row(conn: duckdb.DuckDBPyConnection) -> None:
    """Insert one exact extra copy of customer k01's records row."""
    conn.execute(
        'INSERT INTO "records__customer"'
        ' SELECT * FROM "records__customer" WHERE "record_id" = \'k01\''
    )


DUPLICATED_K01_ROW = Defect(name="duplicated_k01_row", database=_duplicate_k01_row)
"""One exact extra copy of customer k01's records row (a row-duplicated emit)."""


def _conflict_k01_row(conn: duckdb.DuckDBPyConnection) -> None:
    """Insert one extra copy of customer k01's records row whose record_index is 7."""
    conn.execute(
        'INSERT INTO "records__customer"'
        ' SELECT * REPLACE (7 AS "record_index") FROM "records__customer"'
        " WHERE \"record_id\" = 'k01'"
    )


CONFLICTING_K01_ROW = Defect(name="conflicting_k01_row", database=_conflict_k01_row)
"""One extra copy of customer k01's records row carrying record_index 7 (a record
whose copies conflict on the key)."""


def write_spanning(dest: Path, defect: Defect | None) -> None:
    """Write the spanning fixture into dest, through write_emit only.

    One emit giving every dimensional rule live input (docs/architecture/README.md
    § The spanning fixture and its negatives), with the inputs sprints 2 and 3 read too:

    - `customer`: dimension type; origins `listed` (listed) and
      `arrives:signup` (arrives); lifecycle `loyalty`, at least one record
      changing state; author property `segment` (constant, with an author
      `enum_domains` entry); records from both origins.
    - `courier`: dimension type; origins `listed` and `arrives:agency`;
      unit capacity with its queue (`engine__queue`) and holders; a
      `capacity__holders` membership with two rows of one owner joining at
      one instant (distinct `join_index`, element values ordered against
      `join_index`, so the old element order and the new order disagree).
    - `depot`: dimension type with booking capacity (its booking
      collections present, engine_written as the contract gives them).
    - `order`: fact type; origins `arrives:web` and `arrives:phone`;
      lifecycle `fulfilment` with a terminal state; constant fixed references
      `customer` -> customer and `courier` -> courier, naming couriers of
      both origins; one order created before its lifecycle starts (its
      first state interval has state NULL).
    - `parcel`: fact type; a `made_by` origin from `order` with its parent
      link (a constant fixed reference to a fact-role kind).
    - `engine__decision`: an engine kind with a constant any-kind reference
      `subject` whose `references_kinds` are `customer` and `order`, with rows
      naming each kind.
    - `engine__queue`: role dimension, with a tracked any-kind reference
      whose history names two kinds over the run.
    - `engine__pairing`: a zero-row engine kind owning a zero-row
      collection `pairs` whose member field `partner` lists `courier`.
    - a record whose physical `last_mutation_sim_time` exceeds its recorded
      trail: customer k02's `slice_only` lifecycle re-entry at 70.
    - a membership reference field whose `member__<f>__kind` lists a
      dimension-role kind; a `runtime` anchor; history over at least three
      distinct sim times; the trunk branch sliced at the run's end.

    Record ids, names and the rows that witness each input are listed in the
    module docstring, so later sprints' tests can name them. Deterministic:
    building twice writes byte-identical base.json and identical row sets.

    Args:
        dest: An existing, empty directory.
        defect: The one named defect of a negative variant, or None for the
            positive fixture; passed to write_emit verbatim.

    Raises:
        ValueError: From write_emit, if the declarations break a builder net
            (a fixture bug).
    """
    write_emit(
        dest,
        types=_spanning_types(),
        lifecycles=(_LOYALTY, _FULFILMENT),
        engine_kinds=_spanning_engine_kinds(),
        rows={
            "history": _spanning_history(),
            **_spanning_records(),
            **_spanning_memberships(),
        },
        branches=_TRUNK,
        extra=_spanning_extra(),
        defect=defect,
    )


_REJOIN_HOLDER_ROW = membership_row(
    "r01",
    70,
    None,
    2,
    {
        "member__subject__kind": "order",
        "member__subject__id": "o01",
        "elem__claim": "route:east",
    },
)
"""The rejoin variant's one extra row: order o01 rejoins courier r01's
`capacity__holders` at 70 (join_index 2), after leaving at 60 (join_index 1)."""


def write_spanning_rejoin(dest: Path) -> None:
    """The spanning fixture with one clean rejoin: courier r01's
    `capacity__holders` holds order o01 in two rows (join_index 1, leaving at 60;
    join_index 2, rejoining at 70), so a `via: membership` FK over r01 fans out by
    one row, as it does today on a conformant emit (contract § Join order). Every
    other row is `write_spanning(dest, None)`'s. Passes C1-C23 and keeps the
    contract's § history statements (no tie, nothing past slice_at).

    Its `history` rows are written in reverse (a physical order the contract
    leaves free), so an output whose row order leans on the scan order rather
    than a total ORDER BY differs from its golden.

    Args:
        dest: The emit directory to write (`run.duckdb` + `base.json`).
    """
    memberships = _spanning_memberships()
    memberships["membership__courier__capacity__holders"].append(_REJOIN_HOLDER_ROW)
    write_emit(
        dest,
        types=_spanning_types(),
        lifecycles=(_LOYALTY, _FULFILMENT),
        engine_kinds=_spanning_engine_kinds(),
        rows={
            "history": _spanning_history()[::-1],
            **_spanning_records(),
            **memberships,
        },
        branches=_TRUNK,
        extra=_spanning_extra(),
        defect=None,
    )


def write_spanning_presentation(
    dest: Path,
    customer_start: int,
    courier_prefix: str,
    courier_width: int,
    courier_start: int,
) -> None:
    """The spanning fixture with presentation_id minted for two kinds:
    `customer` carries a BIGINT presentation_id from a `counter` key space
    (prefix "", width 0, start `customer_start`: k01 the start, k02 the next),
    and `courier` a VARCHAR presentation_id from a `counter` key space
    (prefix `courier_prefix`, width `courier_width`, start `courier_start`:
    r01 the start, r02 the next, rendered). The presentation_keys block
    declares both. Every other row, and the spanning fixture itself, is
    unchanged. Passes C1-C23.

    Sprint 3 reads it with (1001, "CR-", 2, 1). The absence-domain tests pass
    keys that make a record already hold a dangle's mint: customer_start -1
    puts -1 on k01; ("__dangling__", 1, 0) puts "__dangling__0" on r01.

    Args:
        dest: An existing, empty directory.
        customer_start: The customer counter's start.
        courier_prefix: The courier counter's rendering prefix.
        courier_width: The courier counter's zero-pad width.
        courier_start: The courier counter's start.
    """
    presentation_types = {"customer": "BIGINT", "courier": "VARCHAR"}
    types = tuple(
        dataclasses.replace(decl, presentation_id_type=presentation_types[decl.name])
        if decl.name in presentation_types
        else decl
        for decl in _spanning_types()
    )
    records = _spanning_records()
    for offset, row in enumerate(records["records__customer"]):
        row["presentation_id"] = customer_start + offset
    for offset, row in enumerate(records["records__courier"]):
        number = str(courier_start + offset).zfill(courier_width)
        row["presentation_id"] = f"{courier_prefix}{number}"
    presentation_keys = {
        "courier": {
            "key": partition_key(
                key_space(
                    "counter",
                    prefix=courier_prefix,
                    width=courier_width,
                    start=courier_start,
                )
            )
        },
        "customer": {
            "key": partition_key(
                key_space("counter", prefix="", width=0, start=customer_start)
            )
        },
    }
    write_emit(
        dest,
        types=types,
        lifecycles=(_LOYALTY, _FULFILMENT),
        engine_kinds=_spanning_engine_kinds(),
        rows={
            "history": _spanning_history(),
            **records,
            **_spanning_memberships(),
        },
        branches=_TRUNK,
        extra={**_spanning_extra(), "presentation_keys": presentation_keys},
        defect=None,
    )


#: The UUID variant's customer keys: k01's, then k02's.
_CUSTOMER_UUIDS: tuple[str, ...] = (
    "00000000-0000-4000-8000-000000000001",
    "00000000-0000-4000-8000-000000000002",
)


def write_spanning_presentation_typed(
    dest: Path, customer_type: Literal["UBIGINT", "UUID"]
) -> None:
    """The spanning fixture with one presentation kind whose type the dangle
    mint cannot use: `customer` carries a `presentation_id` of
    `customer_type`. UBIGINT: a `counter` key space (prefix "", width 0,
    start 1001), k01 1001, k02 1002. UUID: a `uuid` key space, k01
    '00000000-0000-4000-8000-000000000001', k02 '...-000000000002'. No other
    kind carries one; every other row is `write_spanning(dest, None)`'s.
    Passes C1-C23 (verified at planning for both types, together with a
    `corrupt` run deleting k02 and dangling `records__order.prop__customer`).

    Args:
        dest: An existing, empty directory.
        customer_type: The customer `presentation_id` type.
    """
    types = tuple(
        dataclasses.replace(decl, presentation_id_type=customer_type)
        if decl.name == "customer"
        else decl
        for decl in _spanning_types()
    )
    if customer_type == "UBIGINT":
        keys: tuple[object, ...] = (1001, 1002)
        space = key_space("counter", prefix="", width=0, start=1001)
    else:
        keys = _CUSTOMER_UUIDS
        space = key_space("uuid")
    records = _spanning_records()
    for row, key in zip(records["records__customer"], keys, strict=True):
        row["presentation_id"] = key
    write_emit(
        dest,
        types=types,
        lifecycles=(_LOYALTY, _FULFILMENT),
        engine_kinds=_spanning_engine_kinds(),
        rows={
            "history": _spanning_history(),
            **records,
            **_spanning_memberships(),
        },
        branches=_TRUNK,
        extra={
            **_spanning_extra(),
            "presentation_keys": {"customer": {"key": partition_key(space)}},
        },
        defect=None,
    )
