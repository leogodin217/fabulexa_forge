"""Tests for the one fixture-emit authority: the column and key constructors and
`write_emit` over type, lifecycle and engine-kind declarations.

Every `write_emit` assertion reads the written `base.json` and `run.duckdb`
directly — never through the reader — so the builder is checked against the
contract, not against the code it feeds.
"""

from __future__ import annotations

import ast
import dataclasses
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import duckdb
import jsonschema
import pytest

from _support import sidecar_builder
from _support.conformant import assert_conformant
from _support.duckdb_introspect import constraint_types
from _support.emit_rows import history_row, member_columns, membership_row
from _support.sidecar_builder import (
    UNSUPPORTED_VERSION_SENTINEL,
    Defect,
    EngineKindDecl,
    LifecycleDecl,
    OriginDecl,
    RoleDecl,
    StateDecl,
    TypeDecl,
    any_kind_reference_columns,
    contract_engine_kinds,
    decision_cells,
    decision_columns,
    enum_options,
    identity_column,
    key_space,
    partition_key,
    prop_column,
    reference_columns,
    write_emit,
)
from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from _support.sidecar_builder import KeySpaceClass, TemporalClass

_REPO = Path(__file__).resolve().parents[2]
_SCHEMA_PATH = _REPO / "contract" / "base-format.schema.json"
_BUILDER_PATH = _REPO / "tests" / "_support" / "sidecar_builder.py"

_RECORDS_PREFIX = [
    "fork_path",
    "record_id",
    "created_sim_time",
    "active",
    "deactivated_at",
    "last_mutation_sim_time",
    "record_index",
    "origin",
    "origin_number",
]
_MEMBERSHIP_PREFIX = [
    ("fork_path", "VARCHAR"),
    ("record_id", "VARCHAR"),
    ("joined_sim_time", "BIGINT"),
    ("left_sim_time", "BIGINT"),
    ("join_index", "BIGINT"),
]
_HISTORY_COLUMNS = [
    ("fork_path", "VARCHAR"),
    ("kind", "VARCHAR"),
    ("record_id", "VARCHAR"),
    ("property", "VARCHAR"),
    ("sim_time", "BIGINT"),
    ("value", "VARCHAR"),
]
_QUEUE = {"discipline": "fifo", "on_full": "queue"}

_LISTED = OriginDecl("listed", "listed")

_FULFILMENT = LifecycleDecl(
    name="fulfilment",
    initial_state="placed",
    states=(
        StateDecl("placed", description="Taken, not yet packed."),
        StateDecl("packing", occupies=True),
        StateDecl("delivered", terminal=True, deactivates_record=True),
    ),
    roles=(),
)

_ENGINE_QUEUE = EngineKindDecl(
    name="engine__queue",
    role="dimension",
    description="A wait line in front of a capacity row.",
    columns=(),
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _elements(*collections: str) -> dict[str, tuple[dict[str, object], ...]]:
    """One plain element column per named collection."""
    return {name: ({"name": "elem__value", "type": "VARCHAR"},) for name in collections}


def _dimension(name: str, **fields: Any) -> TypeDecl:
    """A dimension type (one `listed` origin unless `origins` is given) with the
    given further declaration fields."""
    fields.setdefault("origins", (_LISTED,))
    return TypeDecl(name=name, role="dimension", **fields)


def _lifecycle(name: str, *, occupying: bool = False) -> LifecycleDecl:
    """A two-state lifecycle; its second state occupies when `occupying`."""
    return LifecycleDecl(
        name=name,
        initial_state="open",
        states=(StateDecl("open"), StateDecl("closed", occupies=occupying)),
        roles=(),
    )


def _read_sidecar(dest: Path) -> dict[str, Any]:
    """The written `base.json`."""
    sidecar: dict[str, Any] = json.loads(
        (dest / "base.json").read_text(encoding="utf-8")
    )
    return sidecar


def _write(dest: Path, **arguments: Any) -> dict[str, Any]:
    """Call `write_emit` (rows defaulting to none) and return the written sidecar."""
    arguments.setdefault("rows", {})
    write_emit(dest, **arguments)
    return _read_sidecar(dest)


def _table(sidecar: Mapping[str, Any], name: str) -> dict[str, Any]:
    """The sidecar table entry named `name`."""
    found: list[dict[str, Any]] = [t for t in sidecar["tables"] if t["name"] == name]
    assert len(found) == 1, name
    return found[0]


def _column_names(table: Mapping[str, Any]) -> list[str]:
    """A sidecar table's column names, in order."""
    return [column["name"] for column in table["columns"]]


def _column(table: Mapping[str, Any], name: str) -> dict[str, Any]:
    """One sidecar column entry by name."""
    found: list[dict[str, Any]] = [c for c in table["columns"] if c["name"] == name]
    assert len(found) == 1, name
    return found[0]


def _db_columns(dest: Path, table: str) -> list[tuple[str, str]]:
    """The DuckDB catalog's (name, type) columns of `table`, in order."""
    conn = duckdb.connect(str(dest / "run.duckdb"), read_only=True)
    try:
        described = conn.execute(f'DESCRIBE "{table}"').fetchall()
    finally:
        conn.close()
    return [(str(row[0]), str(row[1])) for row in described]


def _db_rows(dest: Path, table: str) -> list[tuple[Any, ...]]:
    """Every row of `table` in insertion order."""
    conn = duckdb.connect(str(dest / "run.duckdb"), read_only=True)
    try:
        return conn.execute(f'SELECT * FROM "{table}"').fetchall()
    finally:
        conn.close()


def _db_tables(dest: Path) -> set[str]:
    """Every table name in the written database."""
    conn = duckdb.connect(str(dest / "run.duckdb"), read_only=True)
    try:
        rows = conn.execute("SELECT table_name FROM duckdb_tables()").fetchall()
    finally:
        conn.close()
    return {str(row[0]) for row in rows}


def _assert_files_agree(dest: Path, sidecar: Mapping[str, Any]) -> None:
    """DuckDB holds exactly the sidecar's tables, each with the sidecar's
    columns and types in order, its row count, and no constraints."""
    assert _db_tables(dest) == {t["name"] for t in sidecar["tables"]}
    for table in sidecar["tables"]:
        expected = [(c["name"], c["type"]) for c in table["columns"]]
        assert _db_columns(dest, table["name"]) == expected
        assert len(_db_rows(dest, table["name"])) == table["rows"]
        assert constraint_types(dest / "run.duckdb", table["name"]) == []


def _records_row(
    record_id: str, *, origin: str = "listed", **values: object
) -> dict[str, object]:
    """One live trunk records row; structural values fixed, the rest given."""
    return {
        "fork_path": "trunk",
        "record_id": record_id,
        "created_sim_time": 0,
        "active": True,
        "deactivated_at": None,
        "last_mutation_sim_time": 0,
        "record_index": 0,
        "origin": origin,
        "origin_number": None,
        **values,
    }


def _units_type(name: str, **fields: Any) -> TypeDecl:
    """A listed unit-capacity dimension type with its holders collection."""
    elements = _elements("capacity__holders")
    elements.update(fields.pop("element_columns", {}))
    return _dimension(
        name, capacity="units", queue=_QUEUE, element_columns=elements, **fields
    )


def _spanning(dest: Path) -> dict[str, Any]:
    """An emit carrying every engine-written column of the default-pair table:
    `order` (lifecycle `fulfilment`, units, a `made_by` parent link to `shop`)
    and `slot` (booking)."""
    shop = _dimension("shop")
    order = _units_type(
        "order",
        origins=(
            OriginDecl(
                "made_by:shop.open",
                "made_by",
                step="life.state.step",
                parent="shop",
                link="shop_ref",
            ),
        ),
        lifecycles=("fulfilment",),
        element_columns=_elements("roles__bound", "roles__output", "presence__claims"),
    )
    slot = _dimension(
        "slot",
        capacity="booking",
        element_columns=_elements("booking__free_list", "booking__supply_modulations"),
    )
    return _write(
        dest,
        types=[shop, order, slot],
        lifecycles=[_FULFILMENT],
        engine_kinds=[_ENGINE_QUEUE],
    )


# ---------------------------------------------------------------------------
# write_emit: both files
# ---------------------------------------------------------------------------


def test_minimal_emit_writes_agreeing_valid_files(tmp_path: Path) -> None:
    """A one-type, one-property, one-row emit: the sidecar validates, DuckDB
    agrees with it table by table, and the derived top-level members hold."""
    customer = _dimension(
        "customer",
        properties=(
            prop_column(
                "prop__name",
                "VARCHAR",
                history_tracked=False,
                temporal_class="constant",
            ),
        ),
    )
    sidecar = _write(
        tmp_path,
        types=[customer],
        rows={"records__customer": [_records_row("c0", prop__name="Ada")]},
    )

    jsonschema.validate(sidecar, json.loads(_SCHEMA_PATH.read_text(encoding="utf-8")))
    assert [t["name"] for t in sidecar["tables"]] == ["history", "records__customer"]
    _assert_files_agree(tmp_path, sidecar)
    assert _table(sidecar, "records__customer")["rows"] == 1
    assert _table(sidecar, "history")["rows"] == 0
    assert _db_columns(tmp_path, "history") == _HISTORY_COLUMNS
    assert sidecar["base_format_version"] == SUPPORTED_BASE_FORMAT_VERSION
    assert sidecar["surface"] == "published"
    assert sidecar["branches"] == [
        {
            "fork_path": "trunk",
            "parent": None,
            "forked_at": None,
            "slice_at": 0,
            "replication": "",
        }
    ]


def test_non_root_branch_without_forked_at_raises(tmp_path: Path) -> None:
    """A non-root branch that omits forked_at is refused with ValueError
    naming it: the builder never picks a non-root branch's start."""
    branch = {
        "fork_path": "trunk@surge",
        "parent": "trunk",
        "slice_at": 1000,
        "replication": "",
    }
    with pytest.raises(ValueError, match="'trunk@surge'.*forked_at"):
        write_emit(tmp_path, types=(), rows={}, branches=[branch])


def test_presentation_id_without_its_entry_raises(tmp_path: Path) -> None:
    """A type minting a presentation_id that presentation_keys gives no entry is
    refused naming the type: the builder never guesses a key (C25)."""
    keyed = TypeDecl(
        name="ward",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        presentation_id_type="VARCHAR",
    )
    with pytest.raises(ValueError, match="'ward'.*presentation_keys"):
        write_emit(tmp_path, types=(keyed,), rows={})


def test_root_branch_without_forked_at_is_written_null(tmp_path: Path) -> None:
    """A root branch passed without forked_at is written with forked_at null,
    the one value the contract allows a root branch."""
    branch = {"fork_path": "trunk", "parent": None, "slice_at": 7, "replication": ""}
    write_emit(tmp_path, types=(), rows={}, branches=[branch])

    sidecar = json.loads((tmp_path / "base.json").read_text(encoding="utf-8"))
    assert sidecar["branches"] == [{**branch, "forked_at": None}]


def test_format_15_emit_spanning_declarations_writes_agreeing_files(
    tmp_path: Path,
) -> None:
    """A lifecycle, a unit capacity, a `made_by` origin and an engine kind with
    an any-kind reference, through `write_emit` alone: the sidecar validates and
    DuckDB agrees with it on columns, types and row counts for every table."""
    order = _units_type(
        "order",
        origins=(
            OriginDecl(
                "made_by:shop.open",
                "made_by",
                step="life.state.step",
                parent="shop",
                link="shop_ref",
            ),
        ),
        lifecycles=("fulfilment",),
        element_columns=_elements("roles__bound", "roles__output", "presence__claims"),
    )
    queue = EngineKindDecl(
        name="engine__queue",
        role="dimension",
        description="A wait line.",
        columns=any_kind_reference_columns(
            "head", ["order", "shop"], history_tracked=True, temporal_class="tracked"
        ),
    )
    sidecar = _write(
        tmp_path,
        types=[_dimension("shop"), order],
        lifecycles=[_FULFILMENT],
        engine_kinds=[queue],
        rows={
            "records__shop": [_records_row("s0")],
            "records__order": [
                _records_row(
                    "o0",
                    origin="made_by:shop.open",
                    origin_number=0,
                    prop__state__fulfilment="placed",
                    prop__run__fulfilment=1,
                    prop__entered__fulfilment=0,
                    prop__capacity__units=2,
                    prop__capacity__allocated=0,
                    prop__capacity__retiring=False,
                    prop__capacity__queue="q0",
                    ref_index__capacity__queue=0,
                    prop__shop_ref="s0",
                    ref_index__shop_ref=0,
                )
            ],
            "records__engine__queue": [
                _records_row(
                    "q0",
                    origin="engine",
                    prop__head="o0",
                    ref_kind__head="order",
                    ref_index__head=0,
                )
            ],
            "history": [
                history_row("order", "o0", "state__fulfilment", 0, "placed"),
                history_row("order", "o0", "run__fulfilment", 0, "1"),
                history_row("order", "o0", "capacity__units", 0, "2"),
                history_row("order", "o0", "capacity__allocated", 0, "0"),
                history_row("order", "o0", "capacity__queue", 0, "q0"),
                history_row("engine__queue", "q0", "head", 0, "order:o0"),
            ],
        },
    )

    assert sidecar["base_format_version"] == SUPPORTED_BASE_FORMAT_VERSION
    jsonschema.validate(sidecar, json.loads(_SCHEMA_PATH.read_text(encoding="utf-8")))
    assert {
        "records__shop",
        "records__order",
        "records__engine__queue",
        "membership__order__capacity__holders",
    } <= {t["name"] for t in sidecar["tables"]}
    _assert_files_agree(tmp_path, sidecar)
    assert [
        _table(sidecar, name)["rows"]
        for name in ("records__shop", "records__order", "records__engine__queue")
    ] == [1, 1, 1]


def test_records_columns_follow_contract_schema_order(tmp_path: Path) -> None:
    """Prefix, lifecycle blocks in the `lifecycles` argument's order, the
    capacity block, parent links by origin position, then the properties."""
    order = _units_type(
        "order",
        origins=(
            OriginDecl(
                "made_by:shop.z",
                "made_by",
                step="life.state.step",
                parent="shop",
                link="shop_ref",
            ),
            OriginDecl(
                "made_by:buyer.a",
                "made_by",
                step="life.state.step",
                parent="buyer",
                link="buyer_ref",
            ),
        ),
        lifecycles=("shipping", "billing"),
        properties=(
            prop_column(
                "prop__note",
                "VARCHAR",
                history_tracked=False,
                temporal_class="constant",
            ),
            *reference_columns(
                "payer", "buyer", history_tracked=True, temporal_class="tracked"
            ),
        ),
        element_columns=_elements("roles__bound", "roles__output"),
    )
    sidecar = _write(
        tmp_path,
        types=[_dimension("shop"), _dimension("buyer"), order],
        lifecycles=[_lifecycle("shipping"), _lifecycle("billing")],
        engine_kinds=[_ENGINE_QUEUE],
    )

    assert _column_names(_table(sidecar, "records__order")) == [
        *_RECORDS_PREFIX,
        "prop__state__shipping",
        "prop__run__shipping",
        "prop__entered__shipping",
        "prop__state__billing",
        "prop__run__billing",
        "prop__entered__billing",
        "prop__capacity__units",
        "prop__capacity__allocated",
        "prop__capacity__retiring",
        "prop__capacity__queue",
        "ref_index__capacity__queue",
        "prop__shop_ref",
        "ref_index__shop_ref",
        "prop__buyer_ref",
        "ref_index__buyer_ref",
        "prop__note",
        "prop__payer",
        "ref_index__payer",
    ]
    assert sidecar["types"]["order"]["lifecycles"] == ["shipping", "billing"]


def test_presentation_id_takes_slot_three(tmp_path: Path) -> None:
    """`presentation_id_type` puts `presentation_id` between `record_id` and
    `created_sim_time`, with the declared type."""
    entry = partition_key(key_space("record_id"))
    sidecar = _write(
        tmp_path,
        types=[_dimension("ward", presentation_id_type="VARCHAR")],
        extra={"presentation_keys": {"ward": {"key": entry}}},
    )

    table = _table(sidecar, "records__ward")
    assert _column_names(table)[:4] == [
        "fork_path",
        "record_id",
        "presentation_id",
        "created_sim_time",
    ]
    assert _column(table, "presentation_id") == {
        "name": "presentation_id",
        "type": "VARCHAR",
    }


def test_booking_capacity_renders_booking_block(tmp_path: Path) -> None:
    """Booking capacity: the seven booking columns in contract order, each with
    its default pair and `engine_written: "booking_supply"`."""
    sidecar = _spanning(tmp_path)

    booking = _table(sidecar, "records__slot")["columns"][len(_RECORDS_PREFIX) :]
    assert [
        (c["name"], c["type"], c["history_tracked"], c["temporal_class"])
        for c in booking
    ] == [
        ("prop__booking__slot_interval", "BIGINT", False, "slice_only"),
        ("prop__booking__horizon", "BIGINT", False, "slice_only"),
        ("prop__booking__min_lead", "BIGINT", False, "slice_only"),
        ("prop__booking__discipline", "VARCHAR", False, "slice_only"),
        ("prop__booking__window", "VARCHAR", False, "slice_only"),
        ("prop__booking__next_opening", "BIGINT", True, "tracked"),
        ("prop__booking__retiring", "BOOLEAN", False, "slice_only"),
    ]
    assert {c["engine_written"] for c in booking} == {"booking_supply"}


_OPEN_WHEN = {"lifecycle": "shift", "states": ["on"]}
_ON_CLOSE = {"in_hand": "finish", "waiting": "stay"}


def test_gated_units_capacity_renders_open_after_retiring(tmp_path: Path) -> None:
    """A gated unit-capacity type carries `prop__capacity__open` (BOOLEAN,
    engine_written "capacity", tracked) directly after
    `prop__capacity__retiring`, and its capacity entry carries `open_when` and
    `on_close` verbatim; an ungated one carries neither."""
    sidecar = _write(
        tmp_path,
        types=[
            _units_type("server", open_when=_OPEN_WHEN, on_close=_ON_CLOSE),
            _units_type("desk"),
        ],
        engine_kinds=[_ENGINE_QUEUE],
    )

    server = _table(sidecar, "records__server")
    assert _column_names(server)[len(_RECORDS_PREFIX) :] == [
        "prop__capacity__units",
        "prop__capacity__allocated",
        "prop__capacity__retiring",
        "prop__capacity__open",
        "prop__capacity__queue",
        "ref_index__capacity__queue",
    ]
    assert _column(server, "prop__capacity__open") == {
        "name": "prop__capacity__open",
        "type": "BOOLEAN",
        "engine_written": "capacity",
        "history_tracked": True,
        "temporal_class": "tracked",
        "required": True,
    }
    assert sidecar["types"]["server"]["capacity"] == {
        "form": "units",
        "queue": _QUEUE,
        "open_when": _OPEN_WHEN,
        "on_close": _ON_CLOSE,
    }
    assert "prop__capacity__open" not in _column_names(_table(sidecar, "records__desk"))
    assert sidecar["types"]["desk"]["capacity"] == {"form": "units", "queue": _QUEUE}


def _rate_per(**fields: Any) -> OriginDecl:
    """A `rate_per` origin of stream `requests` filling link `shop_ref` from
    parent `shop`, with the given further fields."""
    return OriginDecl(
        "rate_per:requests",
        "rate_per",
        name="requests",
        parent="shop",
        link="shop_ref",
        **fields,
    )


@pytest.mark.parametrize(
    ("origin", "expected_while", "expected_scale_by"),
    [
        pytest.param(_rate_per(), None, [], id="defaults"),
        pytest.param(
            _rate_per(rate_while=("shift.on",), scale_by=("size", "weight")),
            ["shift.on"],
            ["size", "weight"],
            id="given",
        ),
    ],
)
def test_rate_per_origin_writes_while_scale_by_and_its_link(
    tmp_path: Path,
    origin: OriginDecl,
    expected_while: list[str] | None,
    expected_scale_by: list[str],
) -> None:
    """A `rate_per` entry always writes `while` (null when not given) and
    `scale_by`, beside its name, parent and link; its link gets
    `prop__<link>` + `ref_index__<link>` (engine_written "parent_link")."""
    sidecar = _write(
        tmp_path, types=[_dimension("shop"), _dimension("trip", origins=(origin,))]
    )

    assert sidecar["types"]["trip"]["origins"]["rate_per:requests"] == {
        "form": "rate_per",
        "position": 0,
        "name": "requests",
        "parent": "shop",
        "link": "shop_ref",
        "while": expected_while,
        "scale_by": expected_scale_by,
    }
    trip = _table(sidecar, "records__trip")
    assert _column_names(trip)[len(_RECORDS_PREFIX) :] == [
        "prop__shop_ref",
        "ref_index__shop_ref",
    ]
    assert {
        _column(trip, name)["engine_written"]
        for name in ("prop__shop_ref", "ref_index__shop_ref")
    } == {"parent_link"}


@pytest.mark.parametrize(
    ("table", "expected"),
    [
        (
            "records__order",
            {
                "name": "prop__state__fulfilment",
                "type": "VARCHAR",
                "history_tracked": True,
                "temporal_class": "tracked",
                "engine_written": "lifecycle_state",
            },
        ),
        (
            "records__order",
            {
                "name": "prop__run__fulfilment",
                "type": "BIGINT",
                "history_tracked": True,
                "temporal_class": "tracked",
                "required": True,
                "engine_written": "lifecycle_run",
            },
        ),
        (
            "records__order",
            {
                "name": "prop__entered__fulfilment",
                "type": "BIGINT",
                "history_tracked": False,
                "temporal_class": "slice_only",
                "engine_written": "lifecycle_entered",
            },
        ),
        (
            "records__order",
            {
                "name": "prop__shop_ref",
                "type": "VARCHAR",
                "history_tracked": False,
                "temporal_class": "constant",
                "references": "shop",
                "immutable": True,
                "required": True,
                "engine_written": "parent_link",
            },
        ),
        (
            "records__order",
            {
                "name": "prop__capacity__units",
                "type": "BIGINT",
                "history_tracked": True,
                "temporal_class": "tracked",
                "required": True,
                "engine_written": "capacity",
            },
        ),
        (
            "records__order",
            {
                "name": "prop__capacity__queue",
                "type": "VARCHAR",
                "history_tracked": True,
                "temporal_class": "tracked",
                "references": "engine__queue",
                "required": True,
                "engine_written": "capacity",
            },
        ),
        (
            "records__order",
            {
                "name": "prop__capacity__allocated",
                "type": "BIGINT",
                "history_tracked": True,
                "temporal_class": "tracked",
                "required": True,
                "engine_written": "capacity",
            },
        ),
        (
            "records__order",
            {
                "name": "prop__capacity__retiring",
                "type": "BOOLEAN",
                "history_tracked": False,
                "temporal_class": "slice_only",
                "required": True,
                "engine_written": "capacity",
            },
        ),
        (
            "records__slot",
            {
                "name": "prop__booking__next_opening",
                "type": "BIGINT",
                "history_tracked": True,
                "temporal_class": "tracked",
                "required": True,
                "engine_written": "booking_supply",
            },
        ),
        (
            "records__slot",
            {
                "name": "prop__booking__horizon",
                "type": "BIGINT",
                "history_tracked": False,
                "temporal_class": "slice_only",
                "required": True,
                "engine_written": "booking_supply",
            },
        ),
    ],
    ids=lambda value: value if isinstance(value, str) else value["name"],
)
def test_default_temporal_pair_as_written(
    tmp_path: Path, table: str, expected: dict[str, object]
) -> None:
    """Each row of the default temporal-pair table lands in the sidecar with
    the attributes the contract fixes for that column."""
    sidecar = _spanning(tmp_path)

    assert _column(_table(sidecar, table), str(expected["name"])) == expected


@pytest.mark.parametrize("link", ["shop_ref", "capacity__queue"])
def test_engine_written_reference_sibling_carries_engine_written(
    tmp_path: Path, link: str
) -> None:
    """The `ref_index__` sibling of an engine-written reference carries the
    sibling's `engine_written` and nothing else beyond name and type."""
    sidecar = _spanning(tmp_path)
    table = _table(sidecar, "records__order")

    sibling = _column(table, f"ref_index__{link}")
    assert sibling == {
        "name": f"ref_index__{link}",
        "type": "BIGINT",
        "engine_written": _column(table, f"prop__{link}")["engine_written"],
    }


# ---------------------------------------------------------------------------
# temporal_overrides
# ---------------------------------------------------------------------------


def _override_emit(
    dest: Path, overrides: Mapping[str, tuple[bool, TemporalClass]]
) -> None:
    """Write `_spanning`'s `order` type with the given temporal overrides."""
    order = _units_type(
        "order",
        origins=(
            OriginDecl(
                "made_by:shop.open",
                "made_by",
                step="life.state.step",
                parent="shop",
                link="shop_ref",
            ),
        ),
        lifecycles=("fulfilment",),
        properties=(
            prop_column(
                "prop__note",
                "VARCHAR",
                history_tracked=False,
                temporal_class="constant",
            ),
        ),
        element_columns=_elements("roles__bound", "roles__output", "presence__claims"),
        temporal_overrides=overrides,
    )
    write_emit(
        dest,
        types=[_dimension("shop"), order],
        lifecycles=[_FULFILMENT],
        engine_kinds=[_ENGINE_QUEUE],
        rows={},
    )


def test_temporal_overrides_replace_overridable_pairs(tmp_path: Path) -> None:
    """An overridable column's default pair is replaced; a parent link may
    change its flag within `constant`."""
    _override_emit(
        tmp_path,
        {
            "entered__fulfilment": (True, "tracked"),
            "capacity__allocated": (False, "constant"),
            "shop_ref": (True, "constant"),
        },
    )
    table = _table(_read_sidecar(tmp_path), "records__order")

    pairs = {
        name: (
            _column(table, f"prop__{name}")["history_tracked"],
            _column(table, f"prop__{name}")["temporal_class"],
        )
        for name in ("entered__fulfilment", "capacity__allocated", "shop_ref")
    }
    assert pairs == {
        "entered__fulfilment": (True, "tracked"),
        "capacity__allocated": (False, "constant"),
        "shop_ref": (True, "constant"),
    }


@pytest.mark.parametrize(
    ("property", "pair"),
    [
        ("state__fulfilment", (True, "tracked")),
        ("run__fulfilment", (True, "tracked")),
        ("capacity__units", (True, "tracked")),
        ("capacity__queue", (True, "tracked")),
        ("shop_ref", (True, "tracked")),
        ("unknown", (False, "constant")),
        ("note", (False, "constant")),
        ("entered__fulfilment", (False, "tracked")),
    ],
    ids=[
        "state",
        "run",
        "capacity_units",
        "capacity_queue",
        "parent_link_tracked",
        "unknown",
        "author_property",
        "implication",
    ],
)
def test_temporal_overrides_refused(
    tmp_path: Path, property: str, pair: tuple[bool, TemporalClass]
) -> None:
    """A fixed column, a parent link off `constant`, a non-engine-written key and
    an implication-breaking pair are refused, naming the property."""
    with pytest.raises(ValueError, match=property):
        _override_emit(tmp_path, {property: pair})


# ---------------------------------------------------------------------------
# Engine kinds and reference constructors
# ---------------------------------------------------------------------------


def test_engine_kind_records_table(tmp_path: Path) -> None:
    """Prefix then the declared columns in order; `engine_owned: true` with its
    description; no `engine_written` on any of its tables or columns."""
    columns = (
        prop_column(
            "prop__depth", "BIGINT", history_tracked=True, temporal_class="tracked"
        ),
        *any_kind_reference_columns(
            "head", ["order"], history_tracked=True, temporal_class="tracked"
        ),
    )
    queue = EngineKindDecl(
        name="engine__queue",
        role="dimension",
        description="A wait line.",
        columns=columns,
        element_columns=_elements("waiters"),
    )
    order = _dimension("order")
    sidecar = _write(tmp_path, types=[order], engine_kinds=[queue])

    records = _table(sidecar, "records__engine__queue")
    assert records["columns"][len(_RECORDS_PREFIX) :] == list(columns)
    assert _column_names(records)[: len(_RECORDS_PREFIX)] == _RECORDS_PREFIX
    assert records["engine_owned"] is True
    assert records["description"] == "A wait line."
    assert _table(sidecar, "records__order")["engine_owned"] is False
    membership = _table(sidecar, "membership__engine__queue__waiters")
    assert membership["engine_owned"] is True
    for table in (records, membership):
        assert "engine_written" not in table
        assert all("engine_written" not in c for c in table["columns"])


_CONTRACT_ENGINE_KINDS = (
    "engine__booking",
    "engine__waiter",
    "engine__queue",
    "engine__pairing",
    "engine__decision",
    "engine__timetable_version",
    "engine__service",
    "engine__occurrence",
    "engine__enrollment",
    "engine__commitment",
)
"""The contract's closed engine-kind list (§ Engine kinds), as of this vendoring."""


def test_contract_engine_kinds_reads_the_ten_listed() -> None:
    """The list read from the vendored `base-format.md` is exactly the ten
    kinds the contract names, in its order."""
    assert contract_engine_kinds() == _CONTRACT_ENGINE_KINDS


def test_contract_engine_kinds_agree_with_the_schema() -> None:
    """The prose list and the JSON Schema's `engine_kinds` names are one set."""
    schema = json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))
    names = schema["properties"]["engine_kinds"]["propertyNames"]["enum"]
    assert sorted(contract_engine_kinds()) == sorted(names)


def test_contract_engine_kinds_without_the_sentence_fails_loudly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A contract without the closing sentence is refused, never read as an
    empty list."""
    spec = tmp_path / "base-format.md"
    spec.write_text("# Base format\n\nNo engine kinds here.\n", encoding="utf-8")
    monkeypatch.setattr(sidecar_builder, "_SPEC_PATH", spec)
    contract_engine_kinds.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="no engine-kind list found"):
            contract_engine_kinds()
    finally:
        contract_engine_kinds.cache_clear()


@pytest.mark.parametrize("name", _CONTRACT_ENGINE_KINDS)
def test_listed_engine_kind_accepted(name: str) -> None:
    """Every kind the contract lists is declarable."""
    assert EngineKindDecl(name, "fact", "A kind.", ()).name == name


def test_unlisted_engine_kind_refused() -> None:
    """A kind the contract does not list is refused, its name and the list in
    the message."""
    with pytest.raises(ValueError, match="'engine__team'.*engine__booking"):
        EngineKindDecl("engine__team", "fact", "A team.", ())


def test_any_kind_reference_columns() -> None:
    """`prop__` / `ref_kind__` / `ref_index__`, the value column naming its kind
    column and the sorted kinds."""
    value, kind, index = any_kind_reference_columns(
        "head", ["visit", "order"], history_tracked=True, temporal_class="tracked"
    )

    assert value == {
        "name": "prop__head",
        "type": "VARCHAR",
        "history_tracked": True,
        "temporal_class": "tracked",
        "references_kind_column": "ref_kind__head",
        "references_kinds": ["order", "visit"],
    }
    assert kind == {"name": "ref_kind__head", "type": "VARCHAR"}
    assert index == {"name": "ref_index__head", "type": "BIGINT"}


def test_reference_columns() -> None:
    """`prop__<name>` referencing the target, then its `ref_index__` sibling."""
    assert reference_columns(
        "payer", "buyer", history_tracked=False, temporal_class="constant"
    ) == (
        {
            "name": "prop__payer",
            "type": "VARCHAR",
            "history_tracked": False,
            "temporal_class": "constant",
            "references": "buyer",
        },
        {"name": "ref_index__payer", "type": "BIGINT"},
    )


@pytest.mark.parametrize(
    ("history_tracked", "temporal_class"),
    [(False, "tracked"), (True, "slice_only")],
)
def test_reference_constructors_refuse_broken_implication(
    history_tracked: bool, temporal_class: TemporalClass
) -> None:
    """Both reference constructors refuse a pair breaking an implication."""
    with pytest.raises(ValueError, match=temporal_class):
        reference_columns(
            "payer",
            "buyer",
            history_tracked=history_tracked,
            temporal_class=temporal_class,
        )
    with pytest.raises(ValueError, match=temporal_class):
        any_kind_reference_columns(
            "head",
            ["order"],
            history_tracked=history_tracked,
            temporal_class=temporal_class,
        )


def test_decision_columns_are_the_contracts_constant_columns() -> None:
    """The lifecycle, its run and the any-kind subject with its siblings, in that
    order; every value column constant and untracked."""
    columns = decision_columns(("visit", "patient"))

    assert [(column["name"], column["type"]) for column in columns] == [
        ("prop__lifecycle", "VARCHAR"),
        ("prop__run", "BIGINT"),
        ("prop__subject", "VARCHAR"),
        ("ref_kind__subject", "VARCHAR"),
        ("ref_index__subject", "BIGINT"),
    ]
    assert [
        (column["history_tracked"], column["temporal_class"]) for column in columns[:3]
    ] == [(False, "constant")] * 3
    assert columns[2]["references_kinds"] == ["patient", "visit"]


def test_decision_cells_are_null_unless_given() -> None:
    """Every declared column has a cell: NULL by default, the given value otherwise."""
    names = [column["name"] for column in decision_columns(("visit",))]

    assert decision_cells() == dict.fromkeys(names)
    assert decision_cells(lifecycle="care", run=2, subject=("visit", "visit-1", 4)) == {
        "prop__lifecycle": "care",
        "prop__run": 2,
        "prop__subject": "visit-1",
        "ref_kind__subject": "visit",
        "ref_index__subject": 4,
    }


def test_decision_declared_with_the_helpers_conforms(tmp_path: Path) -> None:
    """An `engine__decision` row on a type's lifecycle run, declared and filled
    through the two helpers, passes C1-C25 (C18 among them)."""
    write_emit(
        tmp_path,
        types=[
            _dimension(
                "ticket",
                lifecycles=("life",),
                element_columns=_elements("roles__bound", "roles__output"),
            )
        ],
        lifecycles=[_lifecycle("life")],
        engine_kinds=[
            EngineKindDecl(
                name="engine__decision",
                role="fact",
                description="A decision made on a run.",
                columns=decision_columns(("ticket",)),
            )
        ],
        rows={
            "records__ticket": [
                _records_row(
                    "t0",
                    prop__state__life="open",
                    prop__run__life=1,
                    prop__entered__life=0,
                )
            ],
            "records__engine__decision": [
                _records_row(
                    "x0",
                    origin="engine",
                    **decision_cells(
                        lifecycle="life", run=1, subject=("ticket", "t0", 0)
                    ),
                )
            ],
            "history": [
                history_row("ticket", "t0", "state__life", 0, "open"),
                history_row("ticket", "t0", "run__life", 0, "1"),
            ],
        },
    )

    assert_conformant(tmp_path)


# ---------------------------------------------------------------------------
# Registries, collections, enum_domains
# ---------------------------------------------------------------------------


def _key_order_violations(value: object) -> list[list[str]]:
    """Every object in a parsed JSON value whose keys are not sorted."""
    if isinstance(value, dict):
        keys = list(value)
        own = [keys] if keys != sorted(keys) else []
        return own + [v for item in value.values() for v in _key_order_violations(item)]
    if isinstance(value, list):
        return [v for item in value for v in _key_order_violations(item)]
    return []


def test_registries(tmp_path: Path) -> None:
    """`types`, `lifecycles` and `engine_kinds` entries are derived from the
    declarations; every object in the written file has sorted keys."""
    shop = _dimension("shop", description="Where orders start.")
    order = _units_type(
        "order",
        origins=(
            OriginDecl(
                "made_by:shop.z",
                "made_by",
                parent="shop",
                link="shop_ref",
                step="fulfilment.placed.open",
                copies={"note": "parent.note"},
            ),
            OriginDecl("arrives:walkin", "arrives", name="walkin"),
        ),
        lifecycles=("fulfilment",),
        element_columns=_elements("roles__bound", "roles__output", "presence__claims"),
    )
    queue = EngineKindDecl(
        name="engine__queue",
        role="fact",
        description="A wait line.",
        columns=(),
        element_columns=_elements("waiters", "leavers"),
    )
    fulfilment = dataclasses.replace(_FULFILMENT, description="An order's journey.")
    sidecar = _write(
        tmp_path, types=[shop, order], lifecycles=[fulfilment], engine_kinds=[queue]
    )

    assert sidecar["types"] == {
        "shop": {
            "role": "dimension",
            "lifecycles": [],
            "collections": [],
            "origins": {"listed": {"form": "listed", "position": 0}},
            "capacity": None,
            "description": "Where orders start.",
        },
        "order": {
            "role": "dimension",
            "lifecycles": ["fulfilment"],
            "collections": [
                "roles__bound",
                "roles__output",
                "capacity__holders",
                "presence__claims",
            ],
            "origins": {
                "made_by:shop.z": {
                    "form": "made_by",
                    "position": 0,
                    "parent": "shop",
                    "link": "shop_ref",
                    "step": "fulfilment.placed.open",
                    "copies": {"note": "parent.note"},
                },
                "arrives:walkin": {"form": "arrives", "position": 1, "name": "walkin"},
            },
            "capacity": {"form": "units", "queue": _QUEUE},
        },
    }
    assert sidecar["lifecycles"] == {
        "fulfilment": {
            "subject": "order",
            "initial_state": "placed",
            "states": [
                {
                    "name": "placed",
                    "terminal": False,
                    "occupies": False,
                    "description": "Taken, not yet packed.",
                },
                {"name": "packing", "terminal": False, "occupies": True},
                {
                    "name": "delivered",
                    "terminal": True,
                    "occupies": False,
                    "deactivates_record": True,
                },
            ],
            "roles": {},
            "description": "An order's journey.",
        }
    }
    assert sidecar["engine_kinds"] == {
        "engine__queue": {
            "role": "fact",
            "machinery": False,
            "collections": ["waiters", "leavers"],
            "description": "A wait line.",
        }
    }
    raw = json.loads((tmp_path / "base.json").read_text(encoding="utf-8"))
    assert _key_order_violations(raw) == []


@pytest.mark.parametrize(
    ("capacity", "expected"),
    [
        (
            "units",
            [
                ("roles__bound", "roles"),
                ("roles__output", "roles"),
                ("capacity__holders", "capacity"),
                ("presence__claims", "presence"),
            ],
        ),
        (
            "booking",
            [
                ("roles__bound", "roles"),
                ("roles__output", "roles"),
                ("booking__free_list", "booking_supply"),
                ("booking__supply_modulations", "booking_supply"),
                ("presence__claims", "presence"),
            ],
        ),
    ],
    ids=["units", "booking"],
)
def test_type_collections_and_membership_tables(
    tmp_path: Path,
    capacity: Literal["units", "booking"],
    expected: Sequence[tuple[str, str]],
) -> None:
    """The derived collections in schema order, each with a membership table:
    the five-column prefix, then its element columns, and its attributes. A role
    collection's element columns end with the role's, which the test leaves out."""
    declared = _dimension(
        "desk",
        lifecycles=("visit",),
        capacity=capacity,
        queue=_QUEUE if capacity == "units" else None,
        element_columns={
            name: ({"name": f"elem__{name}", "type": "BIGINT"},) for name, _ in expected
        },
    )
    sidecar = _write(
        tmp_path,
        types=[declared],
        lifecycles=[_lifecycle("visit", occupying=True)],
        engine_kinds=[_ENGINE_QUEUE],
    )

    assert sidecar["types"]["desk"]["collections"] == [name for name, _ in expected]
    memberships = [t for t in sidecar["tables"] if t["category"] == "membership"]
    assert [t["name"] for t in memberships] == [
        f"membership__desk__{name}" for name, _ in expected
    ]
    role_columns = [
        ("elem__lifecycle", "VARCHAR"),
        ("elem__run", "BIGINT"),
        ("elem__role_name", "VARCHAR"),
        ("member__bound__kind", "VARCHAR"),
        ("member__bound__id", "VARCHAR"),
    ]
    for table, (name, block) in zip(memberships, expected, strict=True):
        columns = [
            *_MEMBERSHIP_PREFIX,
            (f"elem__{name}", "BIGINT"),
            *(role_columns if block == "roles" else ()),
        ]
        assert table == {
            "name": f"membership__desk__{name}",
            "category": "membership",
            "record_kind": "desk",
            "property": name,
            "engine_owned": False,
            "engine_written": block,
            "columns": [
                {"name": n, "type": t, "references_kinds": []}
                if n == "member__bound__kind"
                else {"name": n, "type": t}
                for n, t in columns
            ],
            "rows": 0,
        }
        assert _db_columns(tmp_path, table["name"]) == columns


def _enum_type() -> TypeDecl:
    """A dimension type with lifecycle `fulfilment` and an author `prop__tier`."""
    return _dimension(
        "order",
        lifecycles=("fulfilment",),
        properties=(
            prop_column(
                "prop__tier",
                "VARCHAR",
                history_tracked=False,
                temporal_class="constant",
            ),
        ),
        element_columns=_elements("roles__bound", "roles__output", "presence__claims"),
    )


def test_enum_domains_derived_and_merged(tmp_path: Path) -> None:
    """The derived `state__<L>` entry lists the states in order, merged with a
    supplied entry for another property of the same kind."""
    tiers = enum_options("gold", "silver")
    sidecar = _write(
        tmp_path,
        types=[_enum_type()],
        lifecycles=[_FULFILMENT],
        extra={"enum_domains": {"order": {"prop__tier": tiers}}},
    )

    assert sidecar["enum_domains"] == {
        "order": {
            "state__fulfilment": [
                {"value": "placed", "description": "Taken, not yet packed."},
                {"value": "packing"},
                {"value": "delivered"},
            ],
            "prop__tier": tiers,
        }
    }


def test_enum_domains_supplied_derived_pair_refused(tmp_path: Path) -> None:
    """A supplied entry for the derived `(type, state__<L>)` pair is refused."""
    with pytest.raises(ValueError, match="state__fulfilment"):
        write_emit(
            tmp_path,
            types=[_enum_type()],
            lifecycles=[_FULFILMENT],
            rows={},
            extra={"enum_domains": {"order": {"state__fulfilment": enum_options("x")}}},
        )


def test_extra_blocks_carried_verbatim(tmp_path: Path) -> None:
    """A constructor-built `presentation_keys` block is carried verbatim."""
    entry = partition_key(
        key_space("record_index", prefix="WARD_", width=3, start=1, gaps=(0.1, 2))
    )
    sidecar = _write(
        tmp_path,
        types=[_dimension("ward", presentation_id_type="VARCHAR")],
        extra={"presentation_keys": {"ward": {"key": entry}}},
    )

    assert sidecar["presentation_keys"] == {"ward": {"key": entry}}


# ---------------------------------------------------------------------------
# Row values
# ---------------------------------------------------------------------------


@pytest.mark.nonconformant_emit(
    checks={"C11", "C17", "C19", "C21", "C23"},
    reason="values the builder must not correct: an untracked property's history, a "
    "reference to no ward, an origin the type does not declare",
)
def test_row_values_stored_exactly_as_given(tmp_path: Path) -> None:
    """Structural values — `record_index`, `origin`, `ref_index__` — and history
    rows are stored as given, in the order given; nothing is derived."""
    visit = TypeDecl(
        name="visit",
        role="fact",
        origins=(OriginDecl("generated:walk", "generated", name="walk"),),
        properties=reference_columns(
            "ward", "ward", history_tracked=False, temporal_class="constant"
        ),
    )
    rows: dict[str, list[dict[str, object]]] = {
        "records__visit": [
            _records_row(
                "r9",
                origin="not-an-origin-id",
                record_index=7,
                origin_number=41,
                prop__ward="w3",
                ref_index__ward=42,
            ),
            _records_row("r1", prop__ward=None, ref_index__ward=None),
        ],
        "history": [
            {
                "fork_path": "trunk",
                "kind": "visit",
                "record_id": "r9",
                "property": "ward",
                "sim_time": 5,
                "value": "w3",
            }
        ],
    }
    write_emit(tmp_path, types=[_dimension("ward"), visit], rows=rows)

    columns = [name for name, _ in _db_columns(tmp_path, "records__visit")]
    stored = [
        dict(zip(columns, row, strict=True))
        for row in _db_rows(tmp_path, "records__visit")
    ]
    assert stored == rows["records__visit"]
    assert _db_rows(tmp_path, "history") == [("trunk", "visit", "r9", "ward", 5, "w3")]
    assert _db_rows(tmp_path, "records__ward") == []


# ---------------------------------------------------------------------------
# Construction nets
# ---------------------------------------------------------------------------


def test_net_missing_column(tmp_path: Path) -> None:
    """A row omitting a column is refused, naming the table and the column."""
    row = _records_row("w0")
    del row["origin_number"]
    with pytest.raises(ValueError, match=r"records__ward.*origin_number"):
        write_emit(tmp_path, types=[_dimension("ward")], rows={"records__ward": [row]})


def test_net_unknown_column(tmp_path: Path) -> None:
    """A row naming an unknown column is refused, naming the table and column."""
    row = _records_row("w0", prop__ghost=1)
    with pytest.raises(ValueError, match=r"records__ward.*prop__ghost"):
        write_emit(tmp_path, types=[_dimension("ward")], rows={"records__ward": [row]})


def test_net_undeclared_table(tmp_path: Path) -> None:
    """Rows for a table no declaration derives are refused, naming it."""
    with pytest.raises(ValueError, match="records__bed"):
        write_emit(
            tmp_path,
            types=[_dimension("ward")],
            rows={"records__bed": [_records_row("b0")]},
        )


@pytest.mark.parametrize(
    ("types", "lifecycles", "named"),
    [
        ([_dimension("Ward")], [], "Ward"),
        (
            [
                _dimension(
                    "ward",
                    lifecycles=("Stay",),
                    element_columns=_elements("roles__bound", "roles__output"),
                )
            ],
            [_lifecycle("Stay")],
            "Stay",
        ),
    ],
    ids=["type", "lifecycle"],
)
def test_net_name_outside_author_pattern(
    tmp_path: Path,
    types: Sequence[TypeDecl],
    lifecycles: Sequence[LifecycleDecl],
    named: str,
) -> None:
    """A type or lifecycle name outside the author pattern is refused."""
    with pytest.raises(ValueError, match=f"{named}.*author pattern"):
        write_emit(tmp_path, types=types, lifecycles=lifecycles, rows={})


def test_net_lifecycle_listed_by_no_type(tmp_path: Path) -> None:
    """A lifecycle no type lists is refused, naming it."""
    with pytest.raises(ValueError, match="stay.*no type"):
        write_emit(
            tmp_path,
            types=[_dimension("ward")],
            lifecycles=[_lifecycle("stay")],
            rows={},
        )


def test_net_lifecycle_listed_by_two_types(tmp_path: Path) -> None:
    """A lifecycle two types list is refused, naming it and both types."""
    roles = _elements("roles__bound", "roles__output")
    with pytest.raises(ValueError, match="stay.*'ward'.*'bed'"):
        write_emit(
            tmp_path,
            types=[
                _dimension("ward", lifecycles=("stay",), element_columns=roles),
                _dimension("bed", lifecycles=("stay",), element_columns=roles),
            ],
            lifecycles=[_lifecycle("stay")],
            rows={},
        )


def test_net_type_lists_undeclared_lifecycle(tmp_path: Path) -> None:
    """A type listing a lifecycle not declared is refused, naming both."""
    ward = _dimension(
        "ward",
        lifecycles=("stay",),
        element_columns=_elements("roles__bound", "roles__output"),
    )
    with pytest.raises(ValueError, match="'ward'.*'stay'.*not declared"):
        write_emit(tmp_path, types=[ward], lifecycles=[], rows={})


def test_net_type_lifecycles_out_of_order(tmp_path: Path) -> None:
    """`TypeDecl.lifecycles` out of the argument's relative order is refused."""
    ward = _dimension(
        "ward",
        lifecycles=("billing", "stay"),
        element_columns=_elements("roles__bound", "roles__output"),
    )
    with pytest.raises(ValueError, match="ward.*order"):
        write_emit(
            tmp_path,
            types=[ward],
            lifecycles=[_lifecycle("stay"), _lifecycle("billing")],
            rows={},
        )


_ROLE_ELEMENTS: tuple[dict[str, object], ...] = (
    *member_columns("bound", ()),
    {"name": "elem__role_name", "type": "VARCHAR"},
    {"name": "elem__lifecycle", "type": "VARCHAR"},
)
"""A role collection's element columns, the bound kinds left to the builder."""


def _write_roles(
    dest: Path,
    *roles: RoleDecl,
    rows: Mapping[str, Sequence[Mapping[str, object]]],
) -> dict[str, Any]:
    """Write a `ward` running `stay`, which declares `roles`, and `billing`, which
    declares the bound role `payer`, beside `engine__decision`."""
    stay = dataclasses.replace(_lifecycle("stay"), roles=roles)
    billing = dataclasses.replace(
        _lifecycle("billing"), roles=(RoleDecl("payer", "nurse", "roles__bound"),)
    )
    ward = _dimension(
        "ward",
        lifecycles=("stay", "billing"),
        element_columns={
            "roles__bound": _ROLE_ELEMENTS,
            "roles__output": _ROLE_ELEMENTS,
        },
    )
    decision = EngineKindDecl(
        name="engine__decision",
        role="fact",
        description="A decision made on a run.",
        columns=decision_columns(("ward",)),
        element_columns={"bindings": _ROLE_ELEMENTS[:3]},
    )
    return _write(
        dest,
        types=[_dimension("nurse"), ward],
        lifecycles=[stay, billing],
        engine_kinds=[decision],
        rows=rows,
    )


def _binding(record_id: str, role: str, **elements: object) -> dict[str, object]:
    """One open binding of nurse n0 in `role`."""
    return membership_row(
        record_id,
        0,
        None,
        0,
        {
            "member__bound__kind": "nurse",
            "member__bound__id": "n0",
            "elem__role_name": role,
            **elements,
        },
    )


def test_bound_kinds_are_the_roles_kinds(tmp_path: Path) -> None:
    """Each role collection's `member__bound__kind` lists, sorted, the kinds of
    the roles declared in that collection, over every lifecycle of the type."""
    sidecar = _write_roles(
        tmp_path,
        RoleDecl("sister", "ward", "roles__bound"),
        RoleDecl("ruling", "engine__decision", "roles__output"),
        rows={},
    )

    assert sidecar["lifecycles"]["stay"]["roles"] == {
        "sister": {"kind": "ward", "collection": "roles__bound"},
        "ruling": {"kind": "engine__decision", "collection": "roles__output"},
    }
    assert {
        collection: _column(
            _table(sidecar, f"membership__ward__{collection}"), "member__bound__kind"
        )["references_kinds"]
        for collection in ("roles__bound", "roles__output")
    } == {"roles__bound": ["nurse", "ward"], "roles__output": ["engine__decision"]}


@pytest.mark.parametrize(
    ("table", "row"),
    [
        (
            "membership__ward__roles__bound",
            _binding("w0", "porter", elem__lifecycle="stay", elem__run=1),
        ),
        (
            "membership__ward__roles__output",
            _binding("w0", "carer", elem__lifecycle="stay", elem__run=1),
        ),
        (
            "membership__ward__roles__bound",
            _binding("w0", "carer", elem__lifecycle="billing", elem__run=1),
        ),
        ("membership__engine__decision__bindings", _binding("d0", "carer")),
    ],
    ids=["no_lifecycle", "other_collection", "other_lifecycle", "decision"],
)
def test_net_binding_names_an_undeclared_role(
    tmp_path: Path, table: str, row: dict[str, object]
) -> None:
    """A binding row whose role its lifecycle does not declare in that
    collection is refused, naming the table, the row and the role; so is a
    decision's binding of a role the decision's lifecycle does not declare."""
    carer = RoleDecl("carer", "nurse", "roles__bound")
    decided = _records_row("d0", origin="engine", **decision_cells(lifecycle="billing"))
    with pytest.raises(ValueError, match=f"{table}.*row 0.*{row['elem__role_name']}"):
        _write_roles(
            tmp_path,
            carer,
            rows={"records__engine__decision": [decided], table: [row]},
        )


def test_net_role_declared_twice(tmp_path: Path) -> None:
    """One lifecycle declaring a role name twice is refused, naming both."""
    with pytest.raises(ValueError, match="'stay' role 'carer'.*twice"):
        _write_roles(
            tmp_path,
            RoleDecl("carer", "nurse", "roles__bound"),
            RoleDecl("carer", "ward", "roles__output"),
            rows={},
        )


def test_net_role_kind_undeclared(tmp_path: Path) -> None:
    """A role whose kind is no declared type or engine kind is refused."""
    with pytest.raises(ValueError, match="'stay' role 'carer'.*'porter'"):
        _write_roles(tmp_path, RoleDecl("carer", "porter", "roles__bound"), rows={})


def test_net_made_by_parent_undeclared(tmp_path: Path) -> None:
    """A `made_by` origin naming an undeclared parent is refused, naming it."""
    bed = TypeDecl(
        name="bed",
        role="dimension",
        origins=(
            OriginDecl(
                "made_by:ward.add",
                "made_by",
                step="life.state.step",
                parent="ward",
                link="ward",
            ),
        ),
    )
    with pytest.raises(ValueError, match="made_by:ward.add.*'ward'"):
        write_emit(tmp_path, types=[bed], rows={})


_MADE_BY_SHOP = OriginDecl(
    "made_by:shop.open",
    "made_by",
    step="life.state.step",
    parent="shop",
    link="shop_ref",
)


@pytest.mark.parametrize(
    ("decl", "match"),
    [
        pytest.param(
            _units_type("server", open_when=_OPEN_WHEN),
            "'server': open_when and on_close are declared together",
            id="open_when_without_on_close",
        ),
        pytest.param(
            _units_type("server", on_close=_ON_CLOSE),
            "'server': open_when and on_close are declared together",
            id="on_close_without_open_when",
        ),
        pytest.param(
            _dimension(
                "slot",
                capacity="booking",
                open_when=_OPEN_WHEN,
                on_close=_ON_CLOSE,
                element_columns=_elements(
                    "booking__free_list", "booking__supply_modulations"
                ),
            ),
            "'slot': open_when / on_close need capacity 'units', not 'booking'",
            id="open_when_on_booking",
        ),
        pytest.param(
            _dimension(
                "order",
                origins=(dataclasses.replace(_MADE_BY_SHOP, rate_while=("a.b",)),),
            ),
            "'made_by:shop.open': rate_while / scale_by are rate_per members, "
            "not 'made_by'",
            id="rate_while_on_made_by",
        ),
        pytest.param(
            _dimension(
                "order",
                origins=(dataclasses.replace(_MADE_BY_SHOP, scale_by=("size",)),),
            ),
            "'made_by:shop.open': rate_while / scale_by are rate_per members, "
            "not 'made_by'",
            id="scale_by_on_made_by",
        ),
    ],
)
def test_net_capacity_gate_and_rate_members(
    tmp_path: Path, decl: TypeDecl, match: str
) -> None:
    """`open_when` and `on_close` come together and only on a unit-capacity
    type; `rate_while` and `scale_by` only on a `rate_per` origin. Each
    breach is refused, naming the type or origin."""
    with pytest.raises(ValueError, match=re.escape(match)):
        write_emit(
            tmp_path,
            types=[_dimension("shop"), decl],
            engine_kinds=[_ENGINE_QUEUE],
            rows={},
        )


def test_net_reference_target_undeclared(tmp_path: Path) -> None:
    """A reference to an undeclared kind is refused, naming column and target."""
    bed = _dimension(
        "bed",
        properties=reference_columns(
            "ward", "ward", history_tracked=False, temporal_class="constant"
        ),
    )
    with pytest.raises(ValueError, match="prop__ward.*'ward'"):
        write_emit(tmp_path, types=[bed], rows={})


def test_net_element_columns_keys_differ(tmp_path: Path) -> None:
    """`element_columns` keys unequal to the derived collections are refused."""
    ward = _dimension(
        "ward",
        lifecycles=("stay",),
        element_columns=_elements("roles__bound"),
    )
    with pytest.raises(ValueError, match="ward.*element_columns"):
        write_emit(tmp_path, types=[ward], lifecycles=[_lifecycle("stay")], rows={})


@pytest.mark.parametrize(
    "member",
    [
        "base_format_version",
        "surface",
        "branches",
        "tables",
        "types",
        "lifecycles",
        "engine_kinds",
    ],
)
def test_net_reserved_extra_member(tmp_path: Path, member: str) -> None:
    """An `extra` member the builder writes itself is refused, naming it."""
    with pytest.raises(ValueError, match=member):
        write_emit(tmp_path, types=[_dimension("ward")], rows={}, extra={member: None})


# ---------------------------------------------------------------------------
# Defect and the version gate
# ---------------------------------------------------------------------------


def _set_slice_at(sidecar: dict[str, object]) -> dict[str, object]:
    """Sidecar transform: move the trunk's `slice_at` to 5."""
    branches = sidecar["branches"]
    assert isinstance(branches, list)
    branches[0]["slice_at"] = 5
    return sidecar


def _drop_surface(sidecar: dict[str, object]) -> dict[str, object]:
    """Sidecar transform: remove the schema-required `surface`."""
    del sidecar["surface"]
    return sidecar


def _delete_wards(conn: duckdb.DuckDBPyConnection) -> None:
    """Database transform: empty `records__ward`."""
    conn.execute('DELETE FROM "records__ward"')


def test_defect_sidecar_transform_applied_before_writing(tmp_path: Path) -> None:
    """A sidecar transform's result is what is written."""
    sidecar = _write(
        tmp_path,
        types=[_dimension("ward")],
        defect=Defect("late slice", sidecar=_set_slice_at),
    )

    assert sidecar["branches"][0]["slice_at"] == 5


def test_defect_database_transform_applied_after_writing(tmp_path: Path) -> None:
    """A database transform runs on the written rows; the sidecar keeps the
    count of the rows given."""
    sidecar = _write(
        tmp_path,
        types=[_dimension("ward")],
        rows={"records__ward": [_records_row("w0")]},
        defect=Defect("lost row", database=_delete_wards),
    )

    assert _table(sidecar, "records__ward")["rows"] == 1
    assert _db_rows(tmp_path, "records__ward") == []


def test_defect_schema_valid_false_skips_schema_validation(tmp_path: Path) -> None:
    """`schema_valid=False` writes a schema-breaking sidecar."""
    sidecar = _write(
        tmp_path,
        types=[_dimension("ward")],
        defect=Defect("no surface", sidecar=_drop_surface, schema_valid=False),
    )

    assert "surface" not in sidecar


def test_defect_schema_valid_false_keeps_construction_nets(tmp_path: Path) -> None:
    """`schema_valid=False` skips schema validation only: a row net still runs."""
    with pytest.raises(ValueError, match="prop__ghost"):
        write_emit(
            tmp_path,
            types=[_dimension("ward")],
            rows={"records__ward": [_records_row("w0", prop__ghost=1)]},
            defect=Defect("no surface", sidecar=_drop_surface, schema_valid=False),
        )


def test_defect_schema_breaking_without_declaration_raises(tmp_path: Path) -> None:
    """A schema-breaking defect not declaring `schema_valid=False` is refused."""
    with pytest.raises(jsonschema.ValidationError, match="surface"):
        write_emit(
            tmp_path,
            types=[_dimension("ward")],
            rows={},
            defect=Defect("no surface", sidecar=_drop_surface),
        )


def test_version_gate_fixture_writes_sentinel(tmp_path: Path) -> None:
    """The version-gate form stamps the sentinel version."""
    sidecar = _write(
        tmp_path,
        types=[_dimension("ward")],
        base_format_version=UNSUPPORTED_VERSION_SENTINEL,
        defect=Defect("unsupported version", schema_valid=False),
    )

    assert sidecar["base_format_version"] == UNSUPPORTED_VERSION_SENTINEL


# ---------------------------------------------------------------------------
# prop_column / identity_column
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("history_tracked", "temporal_class"),
    [(False, "tracked"), (True, "slice_only")],
)
def test_prop_column_refuses_broken_implication(
    history_tracked: bool, temporal_class: TemporalClass
) -> None:
    """'tracked' needs history_tracked True; 'slice_only' needs it False."""
    with pytest.raises(ValueError, match=temporal_class):
        prop_column(
            "prop__status",
            "VARCHAR",
            history_tracked=history_tracked,
            temporal_class=temporal_class,
        )


@pytest.mark.parametrize(
    ("history_tracked", "temporal_class", "required"),
    [(True, "tracked", True), (True, "constant", None), (False, "slice_only", None)],
    ids=["required", "constant", "slice_only"],
)
def test_prop_column_refuses_may_be_emptied(
    history_tracked: bool, temporal_class: TemporalClass, required: Literal[True] | None
) -> None:
    """may_be_emptied stands on no required column and on no class but
    'tracked'."""
    with pytest.raises(ValueError, match="prop__status.*may_be_emptied"):
        prop_column(
            "prop__status",
            "VARCHAR",
            history_tracked=history_tracked,
            temporal_class=temporal_class,
            required=required,
            may_be_emptied=True,
        )


def test_prop_column_builds_conformant_pair() -> None:
    """A valid pairing builds a column carrying both attributes and only the
    optional attributes given."""
    assert prop_column(
        "prop__doctor",
        "VARCHAR",
        history_tracked=True,
        temporal_class="constant",
        references="doctor",
    ) == {
        "name": "prop__doctor",
        "type": "VARCHAR",
        "history_tracked": True,
        "temporal_class": "constant",
        "references": "doctor",
    }


@pytest.mark.parametrize(
    "name",
    [
        "fork_path",
        "record_id",
        "record_index",
        "origin",
        "origin_number",
        "join_index",
        "ref_kind__head",
        "ref_index__head",
    ],
)
def test_identity_column_accepts_identity_names(name: str) -> None:
    """Each of the eight identity names emits exactly {"name", "type"}."""
    assert identity_column(name, "VARCHAR") == {"name": name, "type": "VARCHAR"}


@pytest.mark.parametrize("name", ["prop__x", "created_sim_time", "presentation_id"])
def test_identity_column_refuses_other_names(name: str) -> None:
    """A name outside the identity names is refused, naming it."""
    with pytest.raises(ValueError, match=name):
        identity_column(name, "VARCHAR")


# ---------------------------------------------------------------------------
# key_space / partition_key
# ---------------------------------------------------------------------------


def test_key_space_digit_rendered_without_gaps() -> None:
    """A digit-rendered class carries prefix/width/start and no gaps member."""
    assert key_space("counter", prefix="WARD_", width=3, start=1) == {
        "class": "counter",
        "prefix": "WARD_",
        "width": 3,
        "start": 1,
    }


def test_key_space_digit_rendered_zero_valued_texture_is_present() -> None:
    """Falsy-but-declared texture (empty prefix, width 0, start 0) is rendered."""
    assert key_space("record_index", prefix="", width=0, start=0) == {
        "class": "record_index",
        "prefix": "",
        "width": 0,
        "start": 0,
    }


def test_key_space_digit_rendered_with_gaps() -> None:
    """gaps renders as {"rate", "max"} from the (rate, max) pair."""
    assert key_space("record_index", prefix="", width=4, start=1, gaps=(0.25, 3)) == {
        "class": "record_index",
        "prefix": "",
        "width": 4,
        "start": 1,
        "gaps": {"rate": 0.25, "max": 3},
    }


@pytest.mark.parametrize("space_class", ["uuid", "record_id"])
def test_key_space_non_digit_rendered_is_class_only(space_class: KeySpaceClass) -> None:
    """A non-digit-rendered class renders as {"class": ...} alone."""
    assert key_space(space_class) == {"class": space_class}


@pytest.mark.parametrize("space_class", ["counter", "record_index"])
@pytest.mark.parametrize("missing", ["prefix", "width", "start"])
def test_key_space_digit_rendered_missing_texture_member_raises(
    space_class: KeySpaceClass, missing: str
) -> None:
    """A digit-rendered class missing any of prefix/width/start raises, naming it."""
    texture: dict[str, Any] = {"prefix": "P_", "width": 3, "start": 1}
    del texture[missing]
    with pytest.raises(ValueError, match=missing):
        key_space(space_class, **texture)


@pytest.mark.parametrize("space_class", ["uuid", "record_id"])
@pytest.mark.parametrize(
    "texture",
    [{"prefix": "P_"}, {"width": 3}, {"start": 1}, {"gaps": (0.1, 2)}],
    ids=["prefix", "width", "start", "gaps"],
)
def test_key_space_non_digit_rendered_with_texture_raises(
    space_class: KeySpaceClass, texture: dict[str, Any]
) -> None:
    """A non-digit-rendered class given any texture member raises, naming it."""
    with pytest.raises(ValueError, match=next(iter(texture))):
        key_space(space_class, **texture)


def test_partition_key_counter_derives_emit_unstable_scalars() -> None:
    """'counter' -> emit / branch_stable False / slice_stable False."""
    space = key_space("counter", prefix="", width=0, start=1)
    assert partition_key(space) == {
        "unique_within": "emit",
        "branch_stable": False,
        "slice_stable": False,
        "key_space": space,
    }


def test_partition_key_record_index_derives_branch_unstable_scalars() -> None:
    """'record_index' -> branch / branch_stable False / slice_stable True."""
    space = key_space("record_index", prefix="", width=0, start=1)
    assert partition_key(space) == {
        "unique_within": "branch",
        "branch_stable": False,
        "slice_stable": True,
        "key_space": space,
    }


@pytest.mark.parametrize(
    "space",
    [key_space("uuid"), key_space("record_id")],
    ids=["uuid", "record_id"],
)
def test_partition_key_stable_classes_derive_branch_stable_scalars(
    space: dict[str, object],
) -> None:
    """'uuid' and 'record_id' -> branch / True / True."""
    assert partition_key(space) == {
        "unique_within": "branch",
        "branch_stable": True,
        "slice_stable": True,
        "key_space": space,
    }


@pytest.mark.parametrize("space", [{}, {"class": "bogus"}], ids=["absent", "unknown"])
def test_partition_key_unrecognized_class_raises(space: dict[str, object]) -> None:
    """A key_space with no recognized class raises ValueError."""
    with pytest.raises(ValueError, match="class"):
        partition_key(space)


# ---------------------------------------------------------------------------
# Independence
# ---------------------------------------------------------------------------


def test_builder_imports_only_the_version_literal_from_the_package() -> None:
    """An AST read of the builder finds no `fabulexa_forge` import but
    `SUPPORTED_BASE_FORMAT_VERSION`."""
    tree = ast.parse(_BUILDER_PATH.read_text(encoding="utf-8"))

    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported += [
                alias.name
                for alias in node.names
                if alias.name.startswith("fabulexa_forge")
            ]
        elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith(
            "fabulexa_forge"
        ):
            imported += [f"{node.module}.{alias.name}" for alias in node.names]
    assert imported == ["fabulexa_forge.SUPPORTED_BASE_FORMAT_VERSION"]
