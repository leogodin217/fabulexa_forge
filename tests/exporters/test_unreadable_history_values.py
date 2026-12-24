"""A `history` text its property's declared type cannot hold, through every
mode, over the typed world (`_support.typed_world`).

One text per type (BIGINT, DOUBLE, DATE, UUID, BOOLEAN, HUGEINT) is written
over one gadget's value at the change while its records cell stays right:

- No export fails. The typed places show NULL, the log and a stream the text,
  and every other gadget's value is untouched: in a stream, a JSON number or
  boolean where the property's type is one.
- Under a `decimal` or `instant` election the log and a stream show the text,
  and a typed place NULL; a readable value too large for the elected DECIMAL
  still fails.
- A type-2 table shows a NULL version per unreadable text, then the closing
  version with the cell's value.
- An interval whose lifecycle run cannot be read is no journey row, and an
  `elapsed` over an unreadable bound is NULL.
- A drip drains to its one-shot export.
"""

from __future__ import annotations

import json
from functools import partial
from typing import TYPE_CHECKING

import pytest
from _support.duckdb_introspect import canonical_tables
from _support.notices import discard_notice_sink
from _support.typed_places import (
    BASE,
    DAMAGE,
    DRIP_WINDOW,
    ELECTIONS,
    EVENT_LOG,
    HORIZON,
    SOURCE_WINDOW,
    STREAM,
    TYPE2,
    Place,
    execute,
    grouped,
    read_table,
    run_export,
    run_exports,
    run_one_shot,
    source_config,
    text_rows,
    type2_config,
    write_bundle,
)
from _support.typed_world import (
    CHANGED_AT,
    DAY_NS,
    GADGET_IDS,
    TRACKED_PROPERTIES,
)

from fabulexa_forge.playback import (
    PlaybackSelection,
    RecordAtomSelection,
    open_emit,
    open_playback,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence
    from pathlib import Path

    from _support.typed_places import Config, Texts, Values


def damaged_text(prop: str) -> Texts:
    """The `history_texts` entry of one property's damage."""
    damage = DAMAGE[prop]
    return {(damage.gadget, prop, CHANGED_AT): damage.text}


@pytest.fixture
def damaged(tmp_path: Path, prop: str) -> Path:
    """A bundle in which only the text of the test's `prop` is unreadable."""
    return write_bundle(tmp_path, damaged_text(prop))


_UNREADABLE = pytest.mark.nonconformant_emit(
    checks={"C6"},
    reason="a history text its property's type cannot hold, over a records cell "
    "that stays right, is the subject",
)

_DAMAGED_PROPS = [
    pytest.param("qty", marks=_UNREADABLE),
    pytest.param("price", marks=_UNREADABLE),
    "due",
    "tag",
    pytest.param("ok", marks=_UNREADABLE),
    "big",
]
"""Every property of `DAMAGE`. C6 compares no DATE, UUID or HUGEINT value, so an
unreadable text of one breaks no check."""


# ---------------------------------------------------------------------------
# The places a value is delivered to
# ---------------------------------------------------------------------------


def history_fact(
    grain: str, prop: str, values: Iterable[dict[str, object]]
) -> dict[str, object]:
    """A fact `fact` over one property's history, with `values` columns."""
    return {
        "name": "fact",
        "role": "fact",
        "source": {"grain": grain, "kind": "gadget", "property": prop},
        "key": ["id", "at"],
        "columns": [
            {"name": "id", "from": "record_id"},
            {"name": "at", "from": "sim_time"},
            *values,
        ],
    }


def fact_config(grain: str, props: Sequence[str], *, elected: bool) -> Config:
    """A history-grain fact showing one property's `value`."""
    assert not elected, "a history grain's value takes no election"
    (prop,) = props
    fact = history_fact(grain, prop, [{"name": prop, "from": "value"}])
    return {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {"tables": [fact]},
    }


POINT_FACT, INTERVAL_FACT = (
    Place(
        partial(fact_config, grain),
        run_one_shot,
        partial(read_table, "fact", "{}", "at"),
        typed=True,
        from_creation=True,
        closes=False,
    )
    for grain in ("history_point", "history_interval")
)

_ELECTING_PLACES = [
    pytest.param(BASE, id="base-horizon"),
    pytest.param(SOURCE_WINDOW, id="source-window"),
    pytest.param(TYPE2, id="type2"),
    pytest.param(DRIP_WINDOW, id="drip-window"),
    pytest.param(EVENT_LOG, id="event-log"),
    pytest.param(STREAM, id="stream"),
]
"""The places whose config can elect a rendering."""

_PLACES = [
    *_ELECTING_PLACES,
    pytest.param(POINT_FACT, id="point-fact"),
    pytest.param(INTERVAL_FACT, id="interval-fact"),
]


_FROM_TEXT: dict[str, Callable[[str], object]] = {
    "qty": int,
    "price": float,
    "ok": json.loads,
}
"""Property -> the number or boolean a stream carries for its text; a stream
carries every other property as text."""


def streamed(prop: str, values: Values) -> dict[str, list[object]]:
    """`values` as a stream carries them: JSON numbers and booleans by the
    property's type, the unreadable text as itself."""
    unreadable = DAMAGE[prop].text
    read = _FROM_TEXT.get(prop, str)
    return {
        gadget: [
            value if value is None or value == unreadable else read(value)
            for value in shown
        ]
        for gadget, shown in values.items()
    }


# ---------------------------------------------------------------------------
# NULL in a typed place, the text in a text place
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("place", _PLACES)
@pytest.mark.parametrize("prop", _DAMAGED_PROPS)
def test_unreadable_value_is_null_when_typed_and_itself_in_text(
    damaged: Path, tmp_path: Path, place: Place, prop: str
) -> None:
    """Every place exits 0 and shows the damaged value as its kind of place
    does, beside every clean value."""
    tracked = TRACKED_PROPERTIES[prop]

    values = place.delivered(damaged, prop, tmp_path / "out", elected=False)

    expected = place.expected(prop, DAMAGE[prop].text, tracked.created, tracked.changed)
    assert values == (streamed(prop, expected) if place is STREAM else expected)


@pytest.mark.parametrize("prop", _DAMAGED_PROPS)
def test_tier1_events_and_snapshot_show_the_text(damaged: Path, prop: str) -> None:
    """Tier-1 playback carries the text in its events, the closing event the
    cell's value, and the text in a snapshot past the change."""
    damage, tracked = DAMAGE[prop], TRACKED_PROPERTIES[prop]
    column = f"prop__{prop}"
    atom = RecordAtomSelection(kind="gadget", properties=(prop,), record_ids=None)
    selection = PlaybackSelection(records=(atom,), memberships=())

    with open_emit(damaged) as emit:
        playback = open_playback(emit, selection, None, discard_notice_sink)
        images = [event.after for event in playback.events(None, None)]
        snapshot = playback.snapshot(HORIZON).record_state("gadget").to_pylist()

    played = grouped(
        (str(image["record_id"]), image[column]) for image in images if image
    )
    assert played == STREAM.expected(
        prop, damage.text, tracked.created, tracked.changed
    )
    assert {row["record_id"]: row[column] for row in snapshot} == {
        gadget: damage.text if gadget == damage.gadget else tracked.changed[index]
        for index, gadget in enumerate(GADGET_IDS)
    }


# ---------------------------------------------------------------------------
# Elections
# ---------------------------------------------------------------------------

_START = ("2024-01-01 00:00:00",) * 4
"""Each gadget's `qty`, a few ns after the start, as an instant."""

_RENDERED = {
    "price": (("1.50", "2.50", "3.50", "4.50"), ("1.75", "2.75", "3.75", "4.75")),
    "qty": (_START, _START),
}
"""Each elected property's rendered values from creation and from the change."""


@_UNREADABLE
@pytest.mark.parametrize("place", _ELECTING_PLACES)
@pytest.mark.parametrize("prop", ELECTIONS)
def test_election_over_an_unreadable_value(
    damaged: Path, tmp_path: Path, place: Place, prop: str
) -> None:
    """`decimal` and `instant` render every readable value; the unreadable one
    is the text in the log and a stream, NULL in a typed place. A stream's
    decimal is a JSON number, its instant a string."""
    created, changed = _RENDERED[prop]

    values = place.delivered(damaged, prop, tmp_path / "out", elected=True)

    expected = place.expected(prop, DAMAGE[prop].text, created, changed)
    is_number = place is STREAM and "decimal" in ELECTIONS[prop]
    assert values == (streamed(prop, expected) if is_number else expected)


@pytest.fixture(scope="module")
def overflowing(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A bundle with a readable `price` no DECIMAL(10,2) holds."""
    bundle = write_bundle(
        tmp_path_factory.mktemp("overflow"),
        {("g1", "price", CHANGED_AT): "123456789.5"},
    )
    execute(
        bundle,
        "UPDATE records__gadget SET prop__price = 123456789.5 WHERE record_id = 'g1'",
    )
    return bundle


@pytest.mark.parametrize("place", _ELECTING_PLACES)
def test_readable_value_over_the_elected_decimal_still_fails(
    overflowing: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    place: Place,
) -> None:
    """A value that reads as DOUBLE but overflows the elected DECIMAL is
    refused by name, not shown as text or NULL."""
    config = place.config(["price"], elected=True)

    assert place.run(overflowing, config, tmp_path / "out") == 1

    assert "value 123456789.5 does not fit DECIMAL(10,2)" in capsys.readouterr().err


def test_base_decimal_at_a_horizon_rounds_the_double(tmp_path: Path) -> None:
    """Base's `decimal` reads the `history` text as its DOUBLE: 32.535 is
    32.53, where the text itself would round to 32.54."""
    bundle = write_bundle(tmp_path, {("g3", "price", CHANGED_AT): "32.535"})
    execute(
        bundle,
        "UPDATE records__gadget SET prop__price = 32.535 WHERE record_id = 'g3'",
    )

    values = BASE.delivered(bundle, "price", tmp_path / "out", elected=True)

    assert values == {"g0": ["1.75"], "g1": ["2.75"], "g2": ["3.75"], "g3": ["32.53"]}


# ---------------------------------------------------------------------------
# Type-2 versions
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("prop", _DAMAGED_PROPS)
def test_two_unreadable_texts_are_two_null_versions_then_the_closing_one(
    tmp_path: Path, prop: str
) -> None:
    """Version boundaries follow the text: two different unreadable texts are
    two NULL versions, and the tape's end restores the cell's value."""
    damage, tracked = DAMAGE[prop], TRACKED_PROPERTIES[prop]
    later = (damage.gadget, prop, 15 * DAY_NS)
    bundle = write_bundle(tmp_path, {**damaged_text(prop), later: damage.other_text})
    out = tmp_path / "out"

    assert TYPE2.run(bundle, type2_config([prop], elected=False), out) == 0

    index = GADGET_IDS.index(damage.gadget)
    versions = [
        row[1:]
        for row in text_rows(out, "dim_gadget", ("id", "at", prop))
        if row[0] == damage.gadget
    ]
    assert versions == [
        ("2024-01-01 00:00:00", tracked.created[index]),
        ("2024-01-11 00:00:00", None),
        ("2024-01-16 00:00:00", None),
        ("2024-01-21 00:00:00", tracked.changed[index]),
    ]


# ---------------------------------------------------------------------------
# The journey run and an `elapsed` bound
# ---------------------------------------------------------------------------


@_UNREADABLE
def test_interval_with_an_unreadable_run_is_no_journey_row(tmp_path: Path) -> None:
    """g0's run reads `one` from the change: its sold interval is no row, its
    listed one and every other gadget's are."""
    bundle = write_bundle(tmp_path, {("g0", "run__sale", CHANGED_AT): "one"})
    table = {
        "name": "fact_sale",
        "role": "fact",
        "source": {"grain": "journey", "kind": "gadget", "lifecycles": ["sale"]},
        "key": ["id", "at"],
        "columns": [
            {"name": "id", "from": "record_id"},
            {"name": "at", "from": "sim_time"},
            {"name": "run", "from": "run"},
            {"name": "state", "from": "state"},
        ],
    }
    config: Config = {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {"tables": [table]},
    }
    out = tmp_path / "out"

    assert run_export(bundle, json.dumps(config), out) == 0

    assert text_rows(out, "fact_sale", ("id", "at", "run", "state")) == [
        ("g0", "0", "1", "listed"),
        ("g1", "0", "1", "listed"),
        ("g1", str(CHANGED_AT), "1", "sold"),
        ("g2", "0", "1", "listed"),
        ("g3", "0", "1", "listed"),
    ]


_ELAPSED_QTY = {
    ("g0", "qty", 0): "1000000000",
    ("g0", "qty", CHANGED_AT): "twelve",
    ("g1", "qty", 0): "none",
    ("g1", "qty", CHANGED_AT): "soon",
    ("g2", "qty", 0): "2000000000",
    ("g2", "qty", CHANGED_AT): "3000000000",
}
"""`qty` as ns instants: g0's second unreadable, both of g1's, none of g2's."""


@_UNREADABLE
@pytest.mark.parametrize(
    ("start_source", "end_source", "seconds"),
    [
        pytest.param(
            "sim_time",
            "value",
            {"g0": ["1.0", None], "g1": [None, None], "g2": ["2.0", "3.0"]},
            id="end",
        ),
        pytest.param(
            "value",
            "sim_time",
            {
                "g0": ["-1.0", "863999.0"],
                "g1": [None, None],
                "g2": ["-2.0", "863998.0"],
            },
            id="start",
        ),
    ],
)
def test_elapsed_over_an_unreadable_bound_is_null(
    tmp_path: Path, start_source: str, end_source: str, seconds: Values
) -> None:
    """An `elapsed` whose bound names `value` is NULL where no text of the
    bound reads as the property's declared type; a start takes the earliest
    that does."""
    bundle = write_bundle(tmp_path, _ELAPSED_QTY)
    execute(
        bundle,
        "UPDATE records__gadget SET prop__qty = 3000000000 WHERE record_id = 'g2'",
    )
    elapsed = {
        "correlate_on": "record_id",
        "other_where": {"property": "qty"},
        "start_source": start_source,
        "end_source": end_source,
        "unit": "seconds",
    }
    column: dict[str, object] = {"name": "seconds", "derived": {"elapsed": elapsed}}
    fact = history_fact("history_point", "qty", [column])
    config: Config = {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {"tables": [fact]},
    }
    out = tmp_path / "out"

    assert run_export(bundle, json.dumps(config), out) == 0

    values = read_table("fact", "seconds", "at", out, "qty")
    assert {gadget: values[gadget] for gadget in seconds} == seconds


@pytest.mark.parametrize(
    ("start_source", "end_source"),
    [
        pytest.param("sim_time", "value", id="end"),
        pytest.param("value", "sim_time", id="start"),
    ],
)
def test_elapsed_over_a_text_property_is_refused(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    start_source: str,
    end_source: str,
) -> None:
    """A VARCHAR property's `history` is text, so a bound over one is the
    author's mistake: refused at load, not NULL."""
    bundle = write_bundle(tmp_path, {})
    elapsed = {
        "correlate_on": "record_id",
        "other_where": {"property": "state__sale"},
        "start_source": start_source,
        "end_source": end_source,
        "unit": "seconds",
    }
    column: dict[str, object] = {"name": "seconds", "derived": {"elapsed": elapsed}}
    fact = history_fact("history_point", "state__sale", [column])
    config: Config = {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {"tables": [fact]},
    }

    assert run_export(bundle, json.dumps(config), tmp_path / "out") == 1

    err = capsys.readouterr().err
    bound = "start_source" if start_source == "value" else "end_source"
    assert f".derived.elapsed.{bound}: 'value' is VARCHAR here" in err


# ---------------------------------------------------------------------------
# Drips
# ---------------------------------------------------------------------------


@_UNREADABLE
@pytest.mark.parametrize(
    ("config", "table", "column"),
    [
        pytest.param(
            source_config(tuple(DAMAGE), elected=False), "gadgets", "{}", id="source"
        ),
        pytest.param(
            {
                "title": "Test export",
                "mode": "base",
                "incremental": {"period": "week"},
                "base": {"exclude": ["owner"]},
            },
            "gadget",
            "prop__{}",
            id="base",
        ),
        pytest.param(
            type2_config(tuple(DAMAGE), elected=False), "dim_gadget", "{}", id="type2"
        ),
    ],
)
def test_drip_over_unreadable_values_drains_to_the_one_shot(
    tmp_path: Path, config: Config, table: str, column: str
) -> None:
    """With every property damaged each `--next` exits 0, the change's week
    holds one NULL per damaged column, and the drained warehouse equals the
    one-shot export."""
    texts = {key: text for prop in DAMAGE for key, text in damaged_text(prop).items()}
    bundle = write_bundle(tmp_path, texts)
    drip, one_shot = tmp_path / "drip", tmp_path / "one_shot"

    assert run_exports((("--next",), ("--next",)), bundle, config, drip) == 0
    columns = tuple(column.format(prop) for prop in DAMAGE)
    week_two = text_rows(drip, table, ("id", *columns))
    assert {
        prop: [row[0] for row in week_two if row[position] is None]
        for position, prop in enumerate(DAMAGE, start=1)
    } == {prop: [damage.gadget] for prop, damage in DAMAGE.items()}

    assert run_exports((("--next",),), bundle, config, drip) == 0
    assert run_exports(((),), bundle, config, one_shot) == 0
    assert canonical_tables(drip) == canonical_tables(one_shot)
