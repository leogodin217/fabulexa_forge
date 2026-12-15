"""Which rows a corrupt operation's `where` selects, form by form.

Every form of a predicate value (`FORMS`) at `rate: 1.0` removes exactly the
rows an export's `where` over the same column selects from the clean bundle:

- A records column of type VARCHAR, BIGINT, DATE and UUID, against a source
  table.
- `history.value` of one property, against a dimensional history-grain fact:
  compared in the property's declared type, a text the type cannot hold being
  NULL. Over several properties, or none named, the text is compared.

Beside them: a membership's open intervals, a zoned element without an offset,
and the one draw over several properties' rows.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.corrupt_runs import run_corrupt
from _support.emit_rows import structural_row
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column, write_emit
from _support.typed_places import (
    DAMAGE,
    execute,
    run_one_shot,
    text_rows,
    write_bundle,
)
from _support.typed_world import (
    CHANGED_AT,
    DAY_NS,
    GADGET_IDS,
    PAIR_INTERVALS,
    PAIRS_TABLE,
    typed_uuid,
    write_typed_pairs_emit,
)

from fabulexa_forge.config.models import Amount
from fabulexa_forge.corrupters.selection import draw_sample

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from _support.typed_places import Config

    Row = tuple[str | None, ...]
    """A row's key, as text."""

SEED = 11


@dataclass(frozen=True)
class Cells:
    """Two elements an author writes over one column, and the rows they, and
    NULL, are the value of."""

    first: str
    second: str
    every: frozenset[Row]
    holding_first: frozenset[Row]
    holding_second: frozenset[Row]
    holding_null: frozenset[Row]


@dataclass(frozen=True)
class Form:
    """One form of a predicate value over two elements."""

    value: Callable[[Cells], object]
    """What the author writes."""
    selected: Callable[[Cells], frozenset[Row]]
    """The rows it selects."""


FORMS = {
    "scalar": Form(lambda c: c.first, lambda c: c.holding_first),
    "list": Form(
        lambda c: [c.first, c.second], lambda c: c.holding_first | c.holding_second
    ),
    "null": Form(lambda c: [None], lambda c: c.holding_null),
    "list-with-null": Form(
        lambda c: [c.first, None], lambda c: c.holding_first | c.holding_null
    ),
    "not-in": Form(
        lambda c: {"not_in": [c.first]}, lambda c: c.every - c.holding_first
    ),
    "not-in-with-null": Form(
        lambda c: {"not_in": [c.first, None]},
        lambda c: c.every - c.holding_first - c.holding_null,
    ),
}


def removed_rows(
    source: Path,
    kind: str,
    table: str,
    where: Mapping[str, object],
    key: tuple[str, ...],
    out: Path,
) -> set[Row]:
    """The `key` of every row of `table` an operation of `kind` at `rate: 1.0`
    under `where` removes."""
    operation = {
        "kind": kind,
        "target": {"table": table, "where": where},
        "amount": {"rate": 1.0},
    }
    run_corrupt(source, [operation], out, SEED)
    before = text_rows(source / "run.duckdb", table, key)
    after = text_rows(out / "run.duckdb", table, key)
    assert len(set(before)) == len(before), "the key tells the rows apart"
    return set(before) - set(after)


# ---------------------------------------------------------------------------
# A records column, beside a source table
# ---------------------------------------------------------------------------

ITEM_IDS = ("i0", "i1", "i2", "i3", "i4")

ITEM_VALUES: dict[str, tuple[str, tuple[str | None, ...]]] = {
    "label": ("VARCHAR", ("it's red", "blue", "it's red", None, "green")),
    "size": ("BIGINT", ("5", "6", "5", None, "7")),
    "made": (
        "DATE",
        ("2024-01-05", "2024-01-06", "2024-01-05", None, "2024-01-07"),
    ),
    "batch": (
        "UUID",
        (typed_uuid(1), typed_uuid(2), typed_uuid(1), None, typed_uuid(3)),
    ),
    "seen": (
        "TIMESTAMP WITH TIME ZONE",
        (
            "2024-01-05 00:00:00+00",
            "2024-01-05 05:00:00+00",
            "2024-01-06 00:00:00+00",
            None,
            "2024-01-07 00:00:00+00",
        ),
    ),
}
"""Each constant property of an item: its type and its values, `ITEM_IDS`
order. `seen` holds midnight of one day in UTC and in New York."""

WRITTEN_ELEMENTS = {
    "label": ("it's red", "blue"),
    "size": ("05", "6"),
    "made": ("2024-1-5", "2024-01-06"),
    "batch": (typed_uuid(1).upper(), typed_uuid(2)),
}
"""Each column's two elements: i0's and i2's value, then i1's, the first in
another spelling where the type has one."""

ITEM_CELLS = {
    column: Cells(
        first,
        second,
        every=frozenset((item,) for item in ITEM_IDS),
        holding_first=frozenset({("i0",), ("i2",)}),
        holding_second=frozenset({("i1",)}),
        holding_null=frozenset({("i3",)}),
    )
    for column, (first, second) in WRITTEN_ELEMENTS.items()
}


@pytest.fixture(scope="module")
def items(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Five items over `ITEM_VALUES`, on a New York clock."""
    dest = tmp_path_factory.mktemp("items")
    rows: list[dict[str, object]] = []
    for index, record_id in enumerate(ITEM_IDS):
        row = structural_row(record_id, index, 0, 0, "listed", None)
        for name, (_, values) in ITEM_VALUES.items():
            row[f"prop__{name}"] = values[index]
        rows.append(row)
    item = TypeDecl(
        name="item",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=tuple(
            prop_column(
                f"prop__{name}",
                sql_type,
                history_tracked=False,
                temporal_class="constant",
            )
            for name, (sql_type, _) in ITEM_VALUES.items()
        ),
    )
    write_emit(
        dest,
        types=(item,),
        rows={"records__item": rows, "history": []},
        branches=[
            {"fork_path": "trunk", "parent": None, "slice_at": 1, "replication": ""}
        ],
        extra={
            "runtime": {
                "timezone": "America/New_York",
                "start_datetime": "2024-01-01T00:00:00-05:00",
            }
        },
    )
    return dest


@pytest.mark.parametrize("form", FORMS.values(), ids=FORMS)
@pytest.mark.parametrize("column", ITEM_CELLS)
def test_records_form_removes_what_a_source_table_selects(
    items: Path, tmp_path: Path, column: str, form: Form
) -> None:
    """`delete_rows` removes the records a source table's `where` exports."""
    cells = ITEM_CELLS[column]
    where = {f"prop__{column}": form.value(cells)}
    table = {"name": "items", "kind": "item", "where": where}
    config: Config = {
        "title": "Test export",
        "mode": "source",
        "source": {"tables": [table]},
    }
    exported = tmp_path / "exported"

    removed = removed_rows(
        items, "delete_rows", "records__item", where, ("record_id",), tmp_path / "out"
    )

    assert run_one_shot(items, config, exported) == 0
    assert removed == set(text_rows(exported, "items", ("id",)))
    assert removed == form.selected(cells)


@pytest.mark.parametrize(
    ("element", "item"),
    [
        pytest.param("2024-01-05 00:00:00", "i0", id="no-offset"),
        pytest.param("2024-01-05 00:00:00-05", "i1", id="offset"),
    ],
)
def test_zoned_element_without_an_offset_reads_in_utc(
    items: Path, tmp_path: Path, element: str, item: str
) -> None:
    """Midnight without an offset is UTC's, not the bundle's New York one; an
    offset is read as written."""
    removed = removed_rows(
        items,
        "delete_rows",
        "records__item",
        {"prop__seen": element},
        ("record_id",),
        tmp_path / "out",
    )

    assert removed == {(item,)}


# ---------------------------------------------------------------------------
# A membership's open intervals
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "is_open"),
    [
        pytest.param([None], True, id="open"),
        pytest.param({"not_in": [None]}, False, id="closed"),
    ],
)
def test_null_left_sim_time_selects_the_open_intervals(
    tmp_path: Path, value: object, is_open: bool
) -> None:
    """`left_sim_time: [null]` is every open interval; its `not_in`, every
    closed one."""
    bundle = tmp_path / "pairs"
    bundle.mkdir()
    write_typed_pairs_emit(bundle)

    removed = removed_rows(
        bundle,
        "delete_rows",
        PAIRS_TABLE,
        {"left_sim_time": value},
        ("record_id", "joined_sim_time"),
        tmp_path / "out",
    )

    assert removed == {
        (pair.pairing, str(pair.joined_day * DAY_NS))
        for pair in PAIR_INTERVALS
        if (pair.left_day is None) is is_open
    }


# ---------------------------------------------------------------------------
# `history.value`, beside a history-grain fact
# ---------------------------------------------------------------------------

UNREADABLE = ("qty", "due", "tag")
"""The properties given one unreadable text, `DAMAGE`'s."""

DAMAGED_AT = 5 * DAY_NS
"""When the unreadable texts and the NULL state are recorded: between the
creation and the change, so the bundle's records cells still hold."""

CREATED, DAMAGED, CHANGED = "0", str(DAMAGED_AT), str(CHANGED_AT)

_EVERY_CHANGE = frozenset((g, at) for g in GADGET_IDS for at in (CREATED, CHANGED))

HISTORY_CELLS = {
    **{
        prop: Cells(
            first,
            second,
            every=_EVERY_CHANGE | {(DAMAGE[prop].gadget, DAMAGED)},
            holding_first=frozenset({("g0", CREATED)}),
            holding_second=frozenset({("g1", CHANGED)}),
            holding_null=frozenset({(DAMAGE[prop].gadget, DAMAGED)}),
        )
        for prop, first, second in (
            ("qty", "05", "16"),
            ("due", "2024-1-5", "2024-2-6"),
            ("tag", typed_uuid(901).upper(), typed_uuid(912).upper()),
        )
    },
    "state__sale": Cells(
        "listed",
        "sold",
        every=frozenset(
            {
                *((g, CREATED) for g in GADGET_IDS),
                ("g0", DAMAGED),
                ("g0", CHANGED),
                ("g1", CHANGED),
            }
        ),
        holding_first=frozenset((g, CREATED) for g in GADGET_IDS),
        holding_second=frozenset({("g0", CHANGED), ("g1", CHANGED)}),
        holding_null=frozenset({("g0", DAMAGED)}),
    ),
}
"""Property -> its rows, (gadget, instant), by what they hold: BIGINT, DATE,
UUID and VARCHAR. An unreadable text counts as NULL."""


@pytest.fixture(scope="module")
def damaged(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The typed world with each of `UNREADABLE`'s texts, and a NULL state of
    g0, recorded at `DAMAGED_AT`."""
    texts = {
        (DAMAGE[prop].gadget, prop, DAMAGED_AT): DAMAGE[prop].text
        for prop in UNREADABLE
    }
    texts["g0", "state__sale", DAMAGED_AT] = "listed"
    bundle = write_bundle(tmp_path_factory.mktemp("damaged"), texts)
    execute(
        bundle,
        "UPDATE history SET value = NULL"
        f" WHERE property = 'state__sale' AND sim_time = {DAMAGED_AT}",
    )
    return bundle


@pytest.mark.parametrize("form", FORMS.values(), ids=FORMS)
@pytest.mark.parametrize("prop", HISTORY_CELLS)
def test_history_value_form_removes_what_a_history_fact_selects(
    damaged: Path, tmp_path: Path, prop: str, form: Form
) -> None:
    """Over one property `drop_events` removes the changes a history fact's
    `where: {value}` exports: the typed value is compared, and an unreadable
    text is selected by null and by a `not_in` alone."""
    cells = HISTORY_CELLS[prop]
    value = form.value(cells)
    fact = {
        "name": "fact",
        "role": "fact",
        "source": {
            "grain": "history_point",
            "kind": "gadget",
            "property": prop,
            "where": {"value": value},
        },
        "key": ["id", "at"],
        "columns": [
            {"name": "id", "from": "record_id"},
            {"name": "at", "from": "sim_time"},
        ],
    }
    config: Config = {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {"tables": [fact]},
    }
    exported = tmp_path / "exported"

    removed = removed_rows(
        damaged,
        "drop_events",
        "history",
        {"kind": "gadget", "property": prop, "value": value},
        ("record_id", "sim_time", "property"),
        tmp_path / "out",
    )

    assert run_one_shot(damaged, config, exported) == 0
    assert removed == {
        (*row, prop) for row in text_rows(exported, "fact", ("id", "at"))
    }
    assert removed == {(*row, prop) for row in form.selected(cells)}


@pytest.mark.parametrize(
    ("where", "selected"),
    [
        pytest.param(
            {"property": ["qty", "due"], "value": ["05", "2024-1-5"]},
            set(),
            id="several-other-spelling",
        ),
        pytest.param(
            {"property": ["qty", "due"], "value": ["5", "2024-01-05"]},
            {("g0", CREATED, "qty"), ("g0", CREATED, "due")},
            id="several-stored-spelling",
        ),
        pytest.param(
            {"property": ["qty", "due"], "value": DAMAGE["qty"].text},
            {("g0", DAMAGED, "qty")},
            id="several-unreadable-text",
        ),
        pytest.param(
            {"property": ["qty", "due"], "value": [None]},
            set(),
            id="several-null",
        ),
        pytest.param(
            {"value": ["05", typed_uuid(901).upper()]}, set(), id="none-other-spelling"
        ),
        pytest.param(
            {"value": ["5", typed_uuid(901)]},
            {("g0", CREATED, "qty"), ("g0", CREATED, "tag")},
            id="none-stored-spelling",
        ),
        pytest.param(
            {"value": [None]}, {("g0", DAMAGED, "state__sale")}, id="none-null"
        ),
    ],
)
def test_history_value_of_no_single_property_is_compared_as_text(
    damaged: Path, tmp_path: Path, where: Mapping[str, object], selected: set[Row]
) -> None:
    """With several properties, or none named, `value` is the stored text: one
    spelling, and an unreadable text is itself, not NULL."""
    removed = removed_rows(
        damaged,
        "drop_events",
        "history",
        where,
        ("record_id", "sim_time", "property"),
        tmp_path / "out",
    )

    assert removed == selected


# ---------------------------------------------------------------------------
# Several properties, one draw
# ---------------------------------------------------------------------------


def test_list_of_properties_is_one_draw_over_their_rows(tmp_path: Path) -> None:
    """`count: 7` over three properties draws 7 events in all, those a draw
    over the three's rows in canonical order takes, and each defect names its
    own property's row."""
    bundle = write_bundle(tmp_path, {})
    properties = ["qty", "due", "tag"]
    operation = {
        "kind": "drop_events",
        "target": {"table": "history", "where": {"property": properties}},
        "amount": {"count": 7},
    }
    with duckdb.connect(str(bundle / "run.duckdb"), read_only=True) as conn:
        population = [
            (record_id, str(sim_time), prop)
            for record_id, sim_time, prop in conn.execute(
                "SELECT record_id, sim_time, property FROM"
                " (SELECT * FROM history WHERE property IN ('qty', 'due', 'tag')"
                " ORDER BY ALL)"
            ).fetchall()
        ]
    assert len(population) == len(properties) * len(_EVERY_CHANGE)
    drawn = draw_sample(len(population), Amount(count=7), random.Random(f"{SEED}:0"))

    out = run_corrupt(bundle, [operation], tmp_path / "out", SEED)

    key = ("record_id", "sim_time", "property")
    manifest = json.loads((out / "defects.json").read_text(encoding="utf-8"))
    named = [
        tuple(dict(defect["location"]["row"]["keys"])[column] for column in key)
        for defect in manifest["defects"]
    ]
    expected = {population[index] for index in drawn}
    assert len(named) == 7
    assert set(named) == expected
    assert {prop for _, _, prop in expected} == set(properties)
    before = text_rows(bundle / "run.duckdb", "history", key)
    after = text_rows(out / "run.duckdb", "history", key)
    assert set(before) - set(after) == expected
