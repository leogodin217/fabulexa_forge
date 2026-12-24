"""One elected `decimal` gives one number in every mode, over the typed world
(`_support.typed_world`).

A DOUBLE and the text it is written as can round to different DECIMALs (32.535
is 32.53 from the DOUBLE, 32.54 from the text), so every mode rounds the typed
value:

- base, source, dimensional and a stream agree, at a horizon and at the tape's
  end, with a `CAST` of the unrounded column to the same DECIMAL;
- base reads the same DOUBLE from the `history` text as from the records cell;
- a value the property's type cannot hold is NULL in base at a horizon, and one
  the DECIMAL cannot hold fails by name in base at either;
- an election over a VARCHAR property names its column when it refuses a value.
"""

from __future__ import annotations

import json
from functools import partial
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.typed_places import (
    BASE,
    DRIP_WINDOW,
    EVENT_LOG,
    HORIZON,
    SOURCE_WINDOW,
    STREAM,
    TYPE2,
    Place,
    read_table,
    renders,
    run_export,
    run_one_shot,
    stream_value,
    type2_config,
    write_bundle,
)
from _support.typed_world import CHANGED_AT, GADGET_IDS

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from _support.typed_places import Config

ROUNDED: dict[str | None, str | None] = {
    "32.535": "32.53",
    "-32.535": "-32.53",
    "1.005": "1.00",
    "8.165": "8.16",
    "2.675": "2.68",
    "32.525": "32.53",
    "0.125": "0.13",
    None: None,
}
"""A `price` -> its DECIMAL(10,2). The text of each of the first four rounds
to the next cent away from zero."""


def price_bundle(
    root: Path, history: Sequence[str | None], cells: Sequence[str | None]
) -> Path:
    """The typed world with each gadget's `price` from the change written as
    `history` text and as a records cell, `GADGET_IDS` order."""
    bundle = write_bundle(root, {})
    with duckdb.connect(str(bundle / "run.duckdb")) as conn:
        for gadget, text, cell in zip(GADGET_IDS, history, cells, strict=True):
            conn.execute(
                'UPDATE "history" SET "value" = ? WHERE "record_id" = ?'
                ' AND "property" = \'price\' AND "sim_time" = ?',
                [text, gadget, CHANGED_AT],
            )
            conn.execute(
                'UPDATE "records__gadget" SET "prop__price" = CAST(? AS DOUBLE)'
                ' WHERE "record_id" = ?',
                [cell, gadget],
            )
    return bundle


def base_end_config(props: Sequence[str], *, elected: bool) -> Config:
    """`BASE`'s config with no horizon."""
    if not elected:
        return {"title": "Test export", "mode": "base"}
    render = [{"table": "records__gadget", "render": renders(props)}]
    return {"title": "Test export", "mode": "base", "base": {"render": render}}


def type1_config(props: Sequence[str], *, elected: bool) -> Config:
    """A type-1 dimension `dim_gadget` over `props`: the records cells."""
    config = type2_config(props, elected=elected)
    dimensional = config["dimensional"]
    assert isinstance(dimensional, dict)
    (table,) = dimensional["tables"]
    type1 = {
        **table,
        "scd": "type1",
        "key": ["id"],
        "columns": [column for column in table["columns"] if column["name"] != "at"],
    }
    return {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {"tables": [type1]},
    }


BASE_END = Place(
    base_end_config,
    run_one_shot,
    BASE.read,
    typed=True,
    from_creation=False,
    closes=True,
)
SOURCE_END = Place(
    SOURCE_WINDOW.config,
    run_one_shot,
    SOURCE_WINDOW.read,
    typed=True,
    from_creation=False,
    closes=True,
)
TYPE1_END = Place(
    type1_config,
    run_one_shot,
    partial(read_table, "dim_gadget", "{}", "id"),
    typed=True,
    from_creation=False,
    closes=True,
)

_BASE_PLACES = [
    pytest.param(BASE, id="base-horizon"),
    pytest.param(BASE_END, id="base-end"),
]

_HORIZON_PLACES = [
    pytest.param(BASE, id="base-horizon"),
    pytest.param(SOURCE_WINDOW, id="source-horizon"),
    pytest.param(DRIP_WINDOW, id="type2-horizon"),
]

_END_PLACES = [
    pytest.param(BASE_END, id="base-end"),
    pytest.param(SOURCE_END, id="source-end"),
    pytest.param(TYPE1_END, id="type1-end"),
    pytest.param(TYPE2, id="type2-end"),
    pytest.param(STREAM, id="stream"),
]


_UNREADABLE_TEXT = pytest.mark.nonconformant_emit(
    checks={"C6"},
    reason="g0's price history is the text 'n/a' over a DOUBLE cell: what a place "
    "shows of an unreadable value is the subject",
)


def shown(place: Place, rounded: Sequence[str | None]) -> list[object]:
    """DECIMAL(10,2) texts as the place shows them: a stream carries each as a
    JSON number of the same digits, every other place is read as text."""
    if place is not STREAM:
        return list(rounded)
    return [stream_value("price", text) for text in rounded]


def last_values(
    place: Place, bundle: Path, out: Path, *, elected: bool
) -> list[object]:
    """The last `price` the place shows of each gadget, `GADGET_IDS` order."""
    values = place.delivered(bundle, "price", out, elected=elected)
    return [values[gadget][-1] for gadget in GADGET_IDS]


@pytest.fixture(scope="module")
def priced(
    tmp_path_factory: pytest.TempPathFactory,
) -> list[tuple[Path, list[str | None]]]:
    """Every `ROUNDED` value in a clean bundle, four to each, with the numbers
    its gadgets round to."""
    prices = list(ROUNDED)
    batches = [prices[i : i + 4] for i in range(0, len(prices), 4)]
    return [
        (
            price_bundle(tmp_path_factory.mktemp("priced"), batch, batch),
            [ROUNDED[price] for price in batch],
        )
        for batch in batches
    ]


@pytest.mark.parametrize(
    "place", [*_HORIZON_PLACES, *_END_PLACES, pytest.param(EVENT_LOG, id="event-log")]
)
def test_elected_decimal_is_one_number_in_every_mode(
    priced: list[tuple[Path, list[str | None]]], tmp_path: Path, place: Place
) -> None:
    """Every place shows each price as the same DECIMAL(10,2)."""
    for index, (bundle, rounded) in enumerate(priced):
        out = tmp_path / f"out{index}"
        values = last_values(place, bundle, out, elected=True)
        assert values == shown(place, rounded)


@pytest.mark.parametrize("place", _BASE_PLACES)
def test_elected_decimal_is_the_cast_of_the_unrounded_column(
    priced: list[tuple[Path, list[str | None]]], tmp_path: Path, place: Place
) -> None:
    """Casting base's unelected DOUBLE column to DECIMAL(10,2) gives the
    number its election gives."""
    for index, (bundle, rounded) in enumerate(priced):
        out = tmp_path / f"out{index}"
        assert place.run(bundle, place.config(["price"], elected=False), out) == 0
        with duckdb.connect(str(out), read_only=True) as conn:
            cast = conn.execute(
                'SELECT CAST(CAST("prop__price" AS DECIMAL(10,2)) AS VARCHAR)'
                ' FROM "gadget" ORDER BY "id"'
            ).fetchall()
        assert [row[0] for row in cast] == rounded


@pytest.mark.parametrize("place", _BASE_PLACES)
def test_base_reads_one_double_from_the_text_and_from_the_cell(
    tmp_path: Path, place: Place
) -> None:
    """The text a DOUBLE is written as gives back that DOUBLE at a horizon,
    the records cell's own at the tape's end."""
    doubles = [0.1 + 0.2, 32.535, 1e-07, 123456789.12345678]
    texts = [repr(value) for value in doubles]
    bundle = price_bundle(tmp_path, texts, texts)
    out = tmp_path / "out"

    assert place.run(bundle, place.config(["price"], elected=False), out) == 0

    with duckdb.connect(str(out), read_only=True) as conn:
        rows = conn.execute('SELECT "prop__price" FROM "gadget" ORDER BY "id"')
        assert [row[0] for row in rows.fetchall()] == doubles


@_UNREADABLE_TEXT
@pytest.mark.parametrize("place", _HORIZON_PLACES)
def test_unreadable_price_is_null_at_a_horizon(tmp_path: Path, place: Place) -> None:
    """A text that is no DOUBLE is NULL beside rounded neighbours."""
    cells = ["32.535", "32.535", "1.005", "0.125"]
    bundle = price_bundle(tmp_path, ["n/a", *cells[1:]], cells)

    values = last_values(place, bundle, tmp_path / "out", elected=True)

    assert values == [None, "32.53", "1.00", "0.13"]


@_UNREADABLE_TEXT
@pytest.mark.parametrize("place", _END_PLACES)
def test_tape_end_rounds_the_cell_behind_an_unreadable_text(
    tmp_path: Path, place: Place
) -> None:
    """At the tape's end the records cell is rounded, whatever its `history`
    text."""
    cells = ["32.535", "32.535", "1.005", "0.125"]
    bundle = price_bundle(tmp_path, ["n/a", *cells[1:]], cells)

    values = last_values(place, bundle, tmp_path / "out", elected=True)

    assert values == shown(place, ["32.53", "32.53", "1.00", "0.13"])


@pytest.mark.parametrize("place", [*_HORIZON_PLACES, *_END_PLACES])
def test_price_over_the_elected_decimal_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], place: Place
) -> None:
    """A price DECIMAL(10,2) cannot hold is refused by name."""
    prices = ["32.535", "123456789.5", "1.005", "0.125"]
    bundle = price_bundle(tmp_path, prices, prices)

    assert place.run(bundle, place.config(["price"], elected=True), tmp_path / "o") == 1

    assert "value 123456789.5 does not fit DECIMAL(10,2)" in capsys.readouterr().err


@pytest.mark.parametrize(
    "horizon",
    [pytest.param({"slice_at": HORIZON}, id="horizon"), pytest.param({}, id="end")],
)
def test_base_date_parse_names_its_column(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], horizon: dict[str, int]
) -> None:
    """A refused `date_parse` value names the table and the source column at a
    horizon as at the tape's end."""
    render = {"prop__state__sale": {"date_parse": "%Y-%m-%d"}}
    base = {**horizon, "render": [{"table": "records__gadget", "render": render}]}
    config = json.dumps({"title": "Test export", "mode": "base", "base": base})

    assert run_export(write_bundle(tmp_path, {}), config, tmp_path / "out") == 1

    err = capsys.readouterr().err
    assert "date_parse on 'gadget.prop__state__sale': value '" in err
