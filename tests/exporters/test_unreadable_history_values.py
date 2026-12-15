"""A `history` text its property's declared type cannot hold, through every
mode, over the typed world (`_support.typed_world`).

One text per type (BIGINT, DOUBLE, DATE, UUID, BOOLEAN, HUGEINT) is written
over one gadget's value at the change while its records cell stays right:

- No export fails. The typed places show NULL, the text places the text, and
  every other gadget's value is untouched.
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
import re
from collections import defaultdict
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.duckdb_introspect import canonical_tables
from _support.notices import discard_notice_sink
from _support.typed_world import (
    CHANGED_AT,
    DAY_NS,
    GADGET_IDS,
    TRACKED_PROPERTIES,
    write_typed_emit,
)

from fabulexa_forge.cli import main
from fabulexa_forge.playback import (
    PlaybackSelection,
    RecordAtomSelection,
    open_emit,
    open_playback,
)

from .test_declared_types import run_export, text_rows

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence
    from pathlib import Path

    Config = dict[str, object]
    Values = dict[str, list[str | None]]
    """Each gadget's delivered values of one property, tape order, as text."""


@dataclass(frozen=True)
class Damage:
    """One gadget's unreadable text and another one the type cannot hold."""

    gadget: str
    text: str
    other_text: str


DAMAGE: dict[str, Damage] = {
    "qty": Damage("g0", "twelve", "dozen"),
    "price": Damage("g1", "n/a", "free"),
    "due": Damage("g2", "2024-13-45", "soon"),
    "tag": Damage("g3", "not-a-uuid", "lost"),
    "ok": Damage("g0", "maybe", "perhaps"),
    "big": Damage("g1", "lots", "many"),
}
"""Property -> what its type cannot hold, and whose value it overwrites."""

HORIZON = 12 * DAY_NS
"""A horizon between the change and the tape's end."""

WEEK_TWO = ("--from", "2024-01-08", "--to", "2024-01-15")
"""The window the change falls in, ending before the tape does."""

ELECTIONS: dict[str, dict[str, object]] = {
    "price": {"decimal": [10, 2]},
    "qty": {"instant": "timestamp"},
}
"""The election each property's type takes."""

DERIVED_ELECTIONS: dict[str, dict[str, object]] = {
    "price": {"decimal": {"from": "prop__price", "as": [10, 2]}},
    "qty": {"timestamp": {"source": "prop__qty", "as": "timestamp"}},
}
"""`ELECTIONS` in dimensional's spelling."""


def damaged_text(prop: str) -> dict[tuple[str, str, int], str]:
    """The `history_texts` entry of one property's damage."""
    damage = DAMAGE[prop]
    return {(damage.gadget, prop, CHANGED_AT): damage.text}


def write_bundle(root: Path, texts: dict[tuple[str, str, int], str]) -> Path:
    """The typed world with `texts` written over it, in a new directory."""
    bundle = root / "bundle"
    bundle.mkdir()
    return write_typed_emit(bundle, presentation_id_type=None, history_texts=texts)


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Property -> a bundle in which only its text is unreadable."""
    return {
        prop: write_bundle(tmp_path_factory.mktemp(prop), damaged_text(prop))
        for prop in DAMAGE
    }


# ---------------------------------------------------------------------------
# The places a value is delivered to
# ---------------------------------------------------------------------------


def renders(props: Sequence[str]) -> dict[str, object]:
    """The `render` map electing every one of `props`, by column name."""
    return {f"prop__{prop}": ELECTIONS[prop] for prop in props}


def base_config(props: Sequence[str], *, elected: bool) -> Config:
    """Base at `HORIZON`."""
    base: dict[str, object] = {"slice_at": HORIZON}
    if elected:
        base["render"] = [{"table": "records__gadget", "render": renders(props)}]
    return {"mode": "base", "base": base}


def source_config(props: Sequence[str], *, elected: bool) -> Config:
    """A source state table `gadgets` and the event log `log`."""
    table: dict[str, object] = {"name": "gadgets", "kind": "gadget"}
    if elected:
        table["render"] = renders(props)
    return {
        "mode": "source",
        "incremental": {"period": "week"},
        "source": {
            "tables": [table],
            "events": {"name": "log", "sources": [{"kind": "gadget"}]},
        },
    }


def type2_config(props: Sequence[str], *, elected: bool) -> Config:
    """A type-2 dimension `dim_gadget` over `props`."""
    values = [
        {"name": prop, "derived": DERIVED_ELECTIONS[prop]}
        if elected
        else {"name": prop, "from": f"prop__{prop}"}
        for prop in props
    ]
    table = {
        "name": "dim_gadget",
        "role": "dim",
        "scd": "type2",
        "source": {"grain": "records", "kind": "gadget"},
        "key": ["id", "at"],
        "columns": [
            {"name": "id", "from": "record_id"},
            {"name": "at", "derived": {"scd_window": "valid_from"}},
            *values,
        ],
    }
    return {
        "mode": "dimensional",
        "incremental": {"period": "week"},
        "dimensional": {"tables": [table]},
    }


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
    return {"mode": "dimensional", "dimensional": {"tables": [fact]}}


def stream_config(props: Sequence[str], *, elected: bool) -> Config:
    """A state-change stream `gadgets` carrying `props`."""
    stream: dict[str, object] = {
        "name": "gadgets",
        "kind": "gadget",
        "properties": list(props),
    }
    if elected:
        stream["render"] = {prop: ELECTIONS[prop] for prop in props}
    return {"content": "state-changes", "streams": [stream]}


def run_exports(
    runs: Sequence[tuple[str, ...]], bundle: Path, config: Config, out: Path
) -> int:
    """One `export` into `out` per flag tuple; the first failing exit code, or
    0."""
    codes = (run_export(bundle, json.dumps(config), out, *flags) for flags in runs)
    return next((code for code in codes if code != 0), 0)


def run_stream(bundle: Path, config: Config, out: Path) -> int:
    """`stream --sink file` of a config into the directory `out`; the exit
    code."""
    config_path = out.with_suffix(".yaml")
    config_path.write_text(json.dumps(config), encoding="utf-8")
    out.mkdir()
    sink = ["--fmt", "jsonl", "--sink", "file", "--out", str(out), "--fast"]
    return main(["stream", str(bundle), str(config_path), *sink])


def grouped(pairs: Iterable[tuple[str, str | None]]) -> Values:
    """(gadget, value) pairs as each gadget's values, in order."""
    values: Values = defaultdict(list)
    for gadget, value in pairs:
        values[gadget].append(value)
    return dict(values)


def read_table(table: str, column: str, order: str, out: Path, prop: str) -> Values:
    """An exported table's `column` (`{}` standing for the property) as text,
    each gadget's rows by `order`."""
    with duckdb.connect(str(out), read_only=True) as conn:
        return grouped(
            conn.execute(
                f'SELECT "id", CAST("{column.format(prop)}" AS VARCHAR)'
                f' FROM "{table}" ORDER BY "id", "{order}"'
            ).fetchall()
        )


def read_log(out: Path, prop: str) -> Values:
    """Every new value the event log's `changes` gives the property."""
    with duckdb.connect(str(out), read_only=True) as conn:
        entries = conn.execute(
            'SELECT "item_id", "changes" FROM "log" ORDER BY "id"'
        ).fetchall()
    changes = [(gadget, json.loads(text)) for gadget, text in entries]
    return grouped((gadget, new[prop][1]) for gadget, new in changes if prop in new)


def read_stream(out: Path, prop: str) -> Values:
    """The property in every after-image of the stream."""
    (path,) = out.rglob("*.jsonl")
    images = [
        json.loads(line)["after"]
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    return grouped((image["record_id"], image[prop]) for image in images)


@dataclass(frozen=True)
class Place:
    """One way a property's values are delivered."""

    config: Callable[..., Config]
    """(properties, elected=) -> the config an author writes."""
    run: Callable[[Path, Config, Path], int]
    """(bundle, config, output) -> the exit code."""
    read: Callable[[Path, str], Values]
    """(output, property) -> the delivered values."""
    typed: bool
    """A column of the property's type: an unreadable text is NULL."""
    from_creation: bool
    """Shows the value from creation before the changed one."""
    closes: bool
    """Ends with the records cell where it disagrees with the last value."""

    def delivered(self, bundle: Path, prop: str, out: Path, *, elected: bool) -> Values:
        """The property's values from `bundle`, the run exiting 0."""
        assert self.run(bundle, self.config([prop], elected=elected), out) == 0
        return self.read(out, prop)

    def expected(
        self, prop: str, text: str, created: Sequence[str], changed: Sequence[str]
    ) -> Values:
        """What the place shows when the damaged gadget's value at the change
        is `text`, the others' values being `created` then `changed`."""
        values: Values = {}
        for index, gadget in enumerate(GADGET_IDS):
            shown: list[str | None] = [created[index]] if self.from_creation else []
            if gadget == DAMAGE[prop].gadget:
                shown.append(None if self.typed else text)
                if self.closes:
                    shown.append(changed[index])
            else:
                shown.append(changed[index])
            values[gadget] = shown
        return values


_ONE_SHOT = partial(run_exports, ((),))

BASE = Place(
    base_config,
    _ONE_SHOT,
    partial(read_table, "gadget", "prop__{}", "id"),
    typed=True,
    from_creation=False,
    closes=False,
)
SOURCE_WINDOW = Place(
    source_config,
    partial(run_exports, (WEEK_TWO,)),
    partial(read_table, "gadgets", "{}", "id"),
    typed=True,
    from_creation=False,
    closes=False,
)
TYPE2 = Place(
    type2_config,
    _ONE_SHOT,
    partial(read_table, "dim_gadget", "{}", "at"),
    typed=True,
    from_creation=True,
    closes=True,
)
DRIP_WINDOW = Place(
    type2_config,
    partial(run_exports, (("--next",), ("--next",))),
    partial(read_table, "dim_gadget", "{}", "at"),
    typed=True,
    from_creation=True,
    closes=False,
)
EVENT_LOG = Place(
    source_config,
    _ONE_SHOT,
    read_log,
    typed=False,
    from_creation=True,
    closes=False,
)
STREAM = Place(
    stream_config,
    run_stream,
    read_stream,
    typed=False,
    from_creation=True,
    closes=True,
)
POINT_FACT, INTERVAL_FACT = (
    Place(
        partial(fact_config, grain),
        _ONE_SHOT,
        partial(read_table, "fact", "{}", "at"),
        typed=False,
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


# ---------------------------------------------------------------------------
# NULL in a typed place, the text in a text place
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("place", _PLACES)
@pytest.mark.parametrize("prop", DAMAGE)
def test_unreadable_value_is_null_when_typed_and_itself_in_text(
    bundles: dict[str, Path], tmp_path: Path, place: Place, prop: str
) -> None:
    """Every place exits 0 and shows the damaged value as its kind of place
    does, beside every clean value."""
    tracked = TRACKED_PROPERTIES[prop]

    values = place.delivered(bundles[prop], prop, tmp_path / "out", elected=False)

    assert values == place.expected(
        prop, DAMAGE[prop].text, tracked.created, tracked.changed
    )


@pytest.mark.parametrize("prop", DAMAGE)
def test_tier1_events_and_snapshot_show_the_text(
    bundles: dict[str, Path], prop: str
) -> None:
    """Tier-1 playback carries the text in its events, the closing event the
    cell's value, and the text in a snapshot past the change."""
    damage, tracked = DAMAGE[prop], TRACKED_PROPERTIES[prop]
    column = f"prop__{prop}"
    atom = RecordAtomSelection(kind="gadget", properties=(prop,), record_ids=None)
    selection = PlaybackSelection(records=(atom,), memberships=())

    with open_emit(bundles[prop]) as emit:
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


@pytest.mark.parametrize("place", _ELECTING_PLACES)
@pytest.mark.parametrize("prop", ELECTIONS)
def test_election_over_an_unreadable_value(
    bundles: dict[str, Path], tmp_path: Path, place: Place, prop: str
) -> None:
    """`decimal` and `instant` render every readable value; the unreadable one
    is the text in the log and a stream, NULL in a typed place."""
    created, changed = _RENDERED[prop]

    values = place.delivered(bundles[prop], prop, tmp_path / "out", elected=True)

    assert values == place.expected(prop, DAMAGE[prop].text, created, changed)


@pytest.fixture(scope="module")
def overflowing(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A bundle with a readable `price` no DECIMAL(10,2) holds."""
    return write_bundle(
        tmp_path_factory.mktemp("overflow"),
        {("g1", "price", CHANGED_AT): "123456789.5"},
    )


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

    values = BASE.delivered(bundle, "price", tmp_path / "out", elected=True)

    assert values == {"g0": ["1.75"], "g1": ["2.75"], "g2": ["3.75"], "g3": ["32.53"]}


# ---------------------------------------------------------------------------
# Type-2 versions
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("prop", DAMAGE)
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
    config: Config = {"mode": "dimensional", "dimensional": {"tables": [table]}}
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
    elapsed = {
        "correlate_on": "record_id",
        "other_where": {"property": "qty"},
        "start_source": start_source,
        "end_source": end_source,
        "unit": "seconds",
    }
    column: dict[str, object] = {"name": "seconds", "derived": {"elapsed": elapsed}}
    fact = history_fact("history_point", "qty", [column])
    config: Config = {"mode": "dimensional", "dimensional": {"tables": [fact]}}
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
def test_elapsed_over_a_text_property_that_is_no_number_fails(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    start_source: str,
    end_source: str,
) -> None:
    """A VARCHAR property's `history` reads as itself, so a bound over one
    holding states is the author's mistake: refused, not NULL."""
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
    config: Config = {"mode": "dimensional", "dimensional": {"tables": [fact]}}

    assert run_export(bundle, json.dumps(config), tmp_path / "out") == 1

    err = capsys.readouterr().err
    assert re.search(r"Could not convert string '(listed|sold)' to INT64", err)


# ---------------------------------------------------------------------------
# Drips
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("config", "table", "column"),
    [
        pytest.param(
            source_config(tuple(DAMAGE), elected=False), "gadgets", "{}", id="source"
        ),
        pytest.param(
            {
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
