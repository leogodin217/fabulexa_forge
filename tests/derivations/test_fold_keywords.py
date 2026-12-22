"""The fold keywords switched on (`record_identity`), and join_index on the
membership folds.

`record_identity` on the record folds (`build_row_state_events_sql`,
`build_state_at_sql`, the copy-ranked fold): the identity columns sit after
presentation_id in contract order whatever the order given — VARCHAR, NULL on a
`d` row, on the row-state fold; raw on the state-at fold — the name lists name
exactly the emitted columns, the event and row sets are the `()` fold's, and a
name outside RECORD_IDENTITY_COLUMNS or one records__<kind> does not declare is
an ExportError. The copy-ranked fold carries what it ranks and ranks by it.

join_index on the membership-events and membership-state-at folds: the column's
place and type, its value, its place in the order right after record_id, before
the field tail (an owner holding two equal rows at one instant, written
join_index 1 first), and membership-state-at's `ordered=False` text.

Worlds: the spanning fixture (its `CONFLICTING_K01_ROW` variant, and a variant
whose sidecar drops records__order's origin_number); a one-type `_fold_emits`
emit minting presentation_id with a deactivated record; the membership scaffold.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

import pytest
from _support.emit_rows import history_row
from _support.sidecar_builder import Defect
from _support.spanning import CONFLICTING_K01_ROW

from fabulexa_forge.derivations import (
    COPY_RANK_COLUMN,
    JOIN_INDEX_COLUMN,
    MEMBERSHIP_EVENT_COLUMNS,
    RECORD_IDENTITY_COLUMNS,
    ROW_STATE_EVENT_COLUMNS,
    build_copy_ranked_row_state_events_sql,
    build_membership_events_sql,
    build_row_state_events_sql,
)
from fabulexa_forge.derivations import membership_events as membership_events_mod
from fabulexa_forge.derivations.membership_state_at import (
    MEMBERSHIP_STATE_AT_COLUMNS,
    build_membership_state_at_sql,
)
from fabulexa_forge.derivations.row_state_events import (
    ROW_ORDINAL_COLUMN,
    fold_row_column_names,
    resolve_stream_columns,
)
from fabulexa_forge.derivations.state_at import STATE_AT_COLUMNS, build_state_at_sql
from fabulexa_forge.errors import ExportError
from fabulexa_forge.reader.emit import open_emit

from ._copy_variants import REPEATED, write_variants
from ._fixtures import DESK_KIND, HOLDERS, build_membership_emit, holder
from ._fold_emits import NAME, fold_type, record_row, write_fold_emit

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import Sidecar

FORK_PATH = "trunk"

ITEM = "item"
"""The `_fold_emits` world's one kind: presentation_id, a tracked `name`."""

ORDER = "order"
"""The spanning kind whose records rows carry all three identity columns."""

CUSTOMER = "customer"
"""The spanning kind `CONFLICTING_K01_ROW` repeats."""

COURIER = "courier"
"""The spanning owner of `capacity__holders`."""

COURIER_FIELDS = ("subject", "claim")
"""`courier.capacity__holders`' element fields, in column order."""

ITEM_PROPERTIES = frozenset({"name"})
CUSTOMER_PROPERTIES = frozenset({"state__loyalty", "run__loyalty", "segment"})

HORIZON = 9999
"""A state-at horizon past every world's last event."""

ORIGIN_THEN_INDEX = ("origin", "record_index")
"""Two identity columns, given against contract order."""


def _drop_order_origin_number(raw: dict[str, object]) -> dict[str, object]:
    """The sidecar with origin_number dropped from records__order's columns."""
    for entry in cast("list[dict[str, Any]]", raw["tables"]):
        if entry["name"] == f"records__{ORDER}":
            entry["columns"] = [
                c for c in entry["columns"] if c["name"] != "origin_number"
            ]
    return raw


UNDECLARED_ORIGIN_NUMBER = Defect(
    name="undeclared_origin_number",
    sidecar=_drop_order_origin_number,
    schema_valid=False,
)
"""records__order's sidecar entry no longer declares origin_number."""


@pytest.fixture(scope="module")
def spanning(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The positive spanning fixture and its two variants, written once."""
    return write_variants(
        tmp_path_factory.mktemp("spanning"),
        {
            "positive": None,
            "conflicting": CONFLICTING_K01_ROW,
            "undeclared": UNDECLARED_ORIGIN_NUMBER,
        },
    )


@pytest.fixture(scope="module")
def item_emit(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """`item` minting presentation_id: i1 renamed at 30 and deactivated at 50,
    i2 created at 20 and active."""
    return write_fold_emit(
        tmp_path_factory.mktemp("item"),
        fold_type(ITEM, NAME, presentation_id_type="BIGINT"),
        [
            record_row(
                "i1",
                created=10,
                last_mutation=50,
                record_index=0,
                props={"name": "b"},
                active=False,
                deactivated_at=50,
                presentation_id=11,
            ),
            record_row(
                "i2",
                created=20,
                last_mutation=20,
                record_index=1,
                props={"name": "c"},
                presentation_id=12,
            ),
        ],
        [
            history_row(ITEM, "i1", "name", 10, "a"),
            history_row(ITEM, "i1", "name", 30, "b"),
            history_row(ITEM, "i2", "name", 20, "c"),
        ],
    )


@pytest.fixture(scope="module")
def equal_holders(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The membership scaffold whose d1 holds two equal rows joining at 100,
    join_index 1 written before join_index 0."""
    return build_membership_emit(
        tmp_path_factory.mktemp("equal_holders"),
        holders=[
            holder("d1", 100, None, 1, ("customer", "p1"), "seat"),
            holder("d1", 100, None, 0, ("customer", "p1"), "seat"),
        ],
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def row_state_sql(
    sidecar: Sidecar, kind: str, identity: tuple[str, ...], properties: frozenset[str]
) -> str:
    """The ordered row-state-events fold of `kind` carrying `identity`."""
    return build_row_state_events_sql(
        sidecar,
        FORK_PATH,
        kind,
        properties,
        properties,
        ordered=True,
        with_row_ordinal=False,
        record_identity=identity,
        reconcile=None,
        selection=None,
        kept_keys={},
    )


def state_at_sql(
    sidecar: Sidecar, kind: str, identity: tuple[str, ...], properties: frozenset[str]
) -> str:
    """The ordered state-at fold of `kind` at HORIZON carrying `identity`."""
    return build_state_at_sql(
        sidecar,
        FORK_PATH,
        kind,
        properties,
        HORIZON,
        ordered=True,
        record_identity=identity,
    )


RECORD_FOLDS: dict[
    str, Callable[[Sidecar, str, tuple[str, ...], frozenset[str]], str]
] = {
    "row_state_events": row_state_sql,
    "state_at": state_at_sql,
}
"""The two record folds taking record_identity, by name."""


def described(emit: Emit, sql: str) -> list[tuple[str, str]]:
    """The (name, DuckDB type) of each column `sql` emits, in order."""
    return [(str(row[0]), str(row[1])) for row in emit.query(f"DESCRIBE {sql}", ())]


def keyed_rows(emit: Emit, sql: str) -> list[dict[str, object]]:
    """`sql`'s rows as column name -> value, in result order."""
    names = [name for name, _ in described(emit, sql)]
    return [dict(zip(names, row, strict=True)) for row in emit.query(sql, ())]


def without_identity(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    """`rows` with every RECORD_IDENTITY_COLUMNS entry removed."""
    return [
        {
            name: value
            for name, value in row.items()
            if name not in RECORD_IDENTITY_COLUMNS
        }
        for row in rows
    ]


def records_identity(emit: Emit, kind: str) -> dict[str, tuple[object, ...]]:
    """record_id -> its records row's RECORD_IDENTITY_COLUMNS values (raw)."""
    columns = ", ".join(f'"{name}"' for name in RECORD_IDENTITY_COLUMNS)
    rows = emit.query(f'SELECT "record_id", {columns} FROM "records__{kind}"', ())
    return {str(row[0]): tuple(row[1:]) for row in rows}


def as_codec(values: tuple[object, ...]) -> tuple[str | None, ...]:
    """Each value cast as DuckDB casts to VARCHAR (NULL stays NULL)."""
    return tuple(None if value is None else str(value) for value in values)


def membership_events_sql(
    sidecar: Sidecar, owner: str, prop: str, fields: list[str]
) -> str:
    """The ordered membership-events fold carrying join_index."""
    return build_membership_events_sql(
        sidecar, FORK_PATH, owner, prop, fields, ordered=True
    )


def membership_state_at_sql(
    sidecar: Sidecar, owner: str, prop: str, fields: list[str]
) -> str:
    """The ordered membership-state-at fold at 101 (d1's joins at 100 held)."""
    return build_membership_state_at_sql(
        sidecar, FORK_PATH, owner, prop, tuple(fields), 101, ordered=True
    )


# ---------------------------------------------------------------------------
# record_identity on the record folds
# ---------------------------------------------------------------------------


def test_row_state_identity_columns_follow_presentation_id(item_emit: Path) -> None:
    """("origin", "record_index") emits record_index then origin, VARCHAR,
    after presentation_id and before prop__name; fold_row_column_names and
    resolve_stream_columns name exactly the emitted columns."""
    with open_emit(item_emit) as emit:
        columns = described(
            emit, row_state_sql(emit.sidecar, ITEM, ORIGIN_THEN_INDEX, ITEM_PROPERTIES)
        )
        names = [name for name, _ in columns]
        assert names == [
            *ROW_STATE_EVENT_COLUMNS,
            "presentation_id",
            "record_index",
            "origin",
            "prop__name",
        ]
        assert names == fold_row_column_names(
            emit.sidecar, ITEM, ITEM_PROPERTIES, ORIGIN_THEN_INDEX
        )
        assert ["record_id", *names[len(ROW_STATE_EVENT_COLUMNS) :]] == (
            resolve_stream_columns(
                emit.sidecar, ITEM, ITEM_PROPERTIES, ORIGIN_THEN_INDEX
            )
        )
    assert dict(columns)["record_index"] == "VARCHAR"


@pytest.mark.parametrize("fold", sorted(RECORD_FOLDS))
def test_identity_in_contract_order_whatever_given(fold: str, item_emit: Path) -> None:
    """The text for ("origin", "record_index") is the text for
    ("record_index", "origin")."""
    build = RECORD_FOLDS[fold]
    with open_emit(item_emit) as emit:
        given = build(emit.sidecar, ITEM, ORIGIN_THEN_INDEX, ITEM_PROPERTIES)
        ordered = build(
            emit.sidecar, ITEM, tuple(reversed(ORIGIN_THEN_INDEX)), ITEM_PROPERTIES
        )
    assert given == ordered


@pytest.mark.parametrize(("world", "kind"), [("item", ITEM), ("spanning", ORDER)])
def test_row_state_identity_is_the_records_row_cast_null_on_d(
    world: str, kind: str, item_emit: Path, spanning: dict[str, Path]
) -> None:
    """Every identity column equals the event's records row cast VARCHAR, and is
    NULL on every `d` row; the events and their order are the `()` fold's."""
    emit_dir = item_emit if world == "item" else spanning["positive"]
    with open_emit(emit_dir) as emit:
        carried = keyed_rows(
            emit,
            row_state_sql(emit.sidecar, kind, RECORD_IDENTITY_COLUMNS, frozenset()),
        )
        plain = keyed_rows(emit, row_state_sql(emit.sidecar, kind, (), frozenset()))
        identity = records_identity(emit, kind)
    assert without_identity(carried) == plain
    for row in carried:
        values = tuple(row[name] for name in RECORD_IDENTITY_COLUMNS)
        if row["op"] == "d":
            assert values == (None, None, None)
        else:
            assert values == as_codec(identity[str(row["record_id"])])
    assert any(row["op"] == "d" for row in carried) is (world == "item")


def test_state_at_identity_raw_after_presentation_id(item_emit: Path) -> None:
    """State-at carries the identity columns raw (BIGINT, VARCHAR, BIGINT)
    after deactivated_at and presentation_id, before prop__name."""
    with open_emit(item_emit) as emit:
        columns = described(
            emit,
            state_at_sql(emit.sidecar, ITEM, RECORD_IDENTITY_COLUMNS, ITEM_PROPERTIES),
        )
    assert columns[len(STATE_AT_COLUMNS) :] == [
        ("presentation_id", "VARCHAR"),
        ("record_index", "BIGINT"),
        ("origin", "VARCHAR"),
        ("origin_number", "BIGINT"),
        ("prop__name", "VARCHAR"),
    ]


def test_state_at_identity_is_the_records_row(spanning: dict[str, Path]) -> None:
    """Each order row's identity columns are its records row's, raw; the row
    set is the `()` fold's."""
    with open_emit(spanning["positive"]) as emit:
        carried = keyed_rows(
            emit,
            state_at_sql(emit.sidecar, ORDER, RECORD_IDENTITY_COLUMNS, frozenset()),
        )
        plain = keyed_rows(emit, state_at_sql(emit.sidecar, ORDER, (), frozenset()))
        identity = records_identity(emit, ORDER)
    assert without_identity(carried) == plain
    assert {
        str(row["record_id"]): tuple(row[name] for name in RECORD_IDENTITY_COLUMNS)
        for row in carried
    } == identity


@pytest.mark.parametrize("fold", sorted(RECORD_FOLDS))
@pytest.mark.parametrize(
    ("variant", "name", "message"),
    [
        ("positive", "presentation_id", "is not one of"),
        ("positive", "record_id", "is not one of"),
        ("undeclared", "origin_number", "is not declared by records__order"),
    ],
)
def test_bad_identity_column_raises(
    fold: str, variant: str, name: str, message: str, spanning: dict[str, Path]
) -> None:
    """A name outside RECORD_IDENTITY_COLUMNS, or one records__order does not
    declare, is an ExportError naming it."""
    with open_emit(spanning[variant]) as emit, pytest.raises(ExportError) as excinfo:
        RECORD_FOLDS[fold](emit.sidecar, ORDER, (name,), frozenset())
    assert f"'{name}' {message}" in str(excinfo.value)


# ---------------------------------------------------------------------------
# The copy-ranked fold
# ---------------------------------------------------------------------------


def k01_identity_ranks(
    emit_dir: Path, identity: tuple[str, ...]
) -> tuple[list[str], set[tuple[object, ...]]]:
    """The copy-ranked fold's columns, and k01's (identity..., copy_rank) set."""
    with open_emit(emit_dir) as emit:
        sql = build_copy_ranked_row_state_events_sql(
            emit.sidecar,
            FORK_PATH,
            CUSTOMER,
            CUSTOMER_PROPERTIES,
            CUSTOMER_PROPERTIES,
            identity,
            reconcile=None,
            selection=None,
            kept_keys={},
        )
        rows = keyed_rows(emit, sql)
        names = [name for name, _ in described(emit, sql)]
    return names, {
        (*(row[name] for name in identity), row[COPY_RANK_COLUMN])
        for row in rows
        if row["record_id"] == REPEATED
    }


def test_copy_ranked_fold_carries_and_ranks_identity(spanning: dict[str, Path]) -> None:
    """Over the conflicting copy, all three identity columns are carried and
    k01's record_index 7 copy ranks after its 0 copy."""
    with open_emit(spanning["conflicting"]) as emit:
        expected = fold_row_column_names(
            emit.sidecar, CUSTOMER, CUSTOMER_PROPERTIES, RECORD_IDENTITY_COLUMNS
        )
    names, ranks = k01_identity_ranks(spanning["conflicting"], RECORD_IDENTITY_COLUMNS)
    # The copy-ranked relation keeps row_ordinal for the heads' copy tail.
    assert names == [*expected, ROW_ORDINAL_COLUMN, COPY_RANK_COLUMN]
    assert ranks == {("0", "listed", None, 1), ("7", "listed", None, 2)}


def test_copy_ranked_fold_without_identity_ties(spanning: dict[str, Path]) -> None:
    """With `()`, k01's two copies tie at rank 1."""
    _, ranks = k01_identity_ranks(spanning["conflicting"], ())
    assert ranks == {(1,)}


# ---------------------------------------------------------------------------
# join_index on the membership folds
# ---------------------------------------------------------------------------


def test_join_index_follows_op_as_bigint(spanning: dict[str, Path]) -> None:
    """The fold carries join_index, BIGINT, right after op; the name list
    names exactly the emitted columns; each join carries its row's join_index."""
    fields = list(COURIER_FIELDS)
    with open_emit(spanning["positive"]) as emit:
        sql = membership_events_sql(emit.sidecar, COURIER, "capacity__holders", fields)
        columns = described(emit, sql)
        expected = membership_events_mod.fold_row_column_names(
            emit.sidecar, COURIER, "capacity__holders", fields
        )
        rows = keyed_rows(emit, sql)
    assert columns[len(MEMBERSHIP_EVENT_COLUMNS)] == (JOIN_INDEX_COLUMN, "BIGINT")
    assert [name for name, _ in columns] == expected
    assert {
        str(row["member__subject__id"]): row[JOIN_INDEX_COLUMN]
        for row in rows
        if row["op"] == "join"
    } == {"o02": 0, "o01": 1}


@pytest.mark.parametrize(
    "build",
    [membership_events_sql, membership_state_at_sql],
    ids=["events", "state_at"],
)
def test_join_index_orders_equal_rows(
    build: Callable[[Sidecar, str, str, list[str]], str], equal_holders: Path
) -> None:
    """d1's two equal rows at 100, written join_index 1 first, come out in
    join_index order."""
    with open_emit(equal_holders) as emit:
        rows = keyed_rows(
            emit, build(emit.sidecar, DESK_KIND, HOLDERS, ["subject", "claim"])
        )
    assert [row[JOIN_INDEX_COLUMN] for row in rows if row["record_id"] == "d1"] == [
        0,
        1,
    ]


def test_membership_state_at_lists_o02_before_o01(spanning: dict[str, Path]) -> None:
    """join_index is the third column, BIGINT; just after the joins at 30
    r01's holders list o02 (join_index 0) before o01 (1), though o01 sorts
    first by field value: join_index orders before the field tail."""
    with open_emit(spanning["positive"]) as emit:
        sql = build_membership_state_at_sql(
            emit.sidecar,
            FORK_PATH,
            COURIER,
            "capacity__holders",
            COURIER_FIELDS,
            31,
            ordered=True,
        )
        columns = described(emit, sql)
        rows = emit.query(sql, ())
    assert MEMBERSHIP_STATE_AT_COLUMNS[2] == JOIN_INDEX_COLUMN
    assert columns[2] == (JOIN_INDEX_COLUMN, "BIGINT")
    assert rows == [
        ("r01", 30, 0, "order", "o02", "route:west"),
        ("r01", 30, 1, "order", "o01", "route:east"),
    ]


def test_membership_state_at_unordered_drops_the_order_by(
    spanning: dict[str, Path],
) -> None:
    """The `ordered=False` text is the `ordered=True` text minus its trailing
    ORDER BY, which leads (joined_sim_time, record_id, join_index)."""
    with open_emit(spanning["positive"]) as emit:
        texts = {
            ordered: build_membership_state_at_sql(
                emit.sidecar,
                FORK_PATH,
                COURIER,
                "capacity__holders",
                COURIER_FIELDS,
                31,
                ordered=ordered,
            )
            for ordered in (True, False)
        }
    statement, separator, order_by = texts[True].rpartition(" ORDER BY ")
    assert separator
    assert statement == texts[False]
    assert order_by.startswith(
        f'"joined_sim_time", "record_id", "{JOIN_INDEX_COLUMN}", '
    )
