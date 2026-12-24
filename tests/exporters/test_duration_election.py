"""The `duration` election over the typed world (`_support.typed_world`), its
`qty` a length of time in nanoseconds: whole days, hours or minutes in a source
table, the event log, every dimensional table and a stream.

- Every place gives one length one whole number: BIGINT in a table, the digits
  in the log's `changes`, a JSON integer (`int64` in Debezium) in a stream. A
  negative whole length and NULL are themselves.
- A length that is not whole refuses an unmarked bundle in every mode, naming
  the place, the column, the value and the unit, and leaves no output behind.
- On a bundle `corrupt` marked it is NULL in a table and the nanoseconds' text
  in the log and a stream. Every NULL and text a run delivers is counted by one
  notice, an unreadable text by its own.
- A drip window and a shaped `state` hold the full export's values.
- A source that is no integer payload column is refused before any output.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Literal

import duckdb
import pytest
from _support.corrupted_marker import mark_bundle
from _support.edited_emit import execute_recounted
from _support.notices import (
    RecordingNoticeSink,
    discard_notice_sink,
)
from _support.typed_places import (
    HORIZON,
    WEEK_TWO,
    execute,
    grouped,
    read_log,
    read_stream,
    read_table,
    run_export,
    run_stream,
    write_bundle,
)
from _support.typed_world import (
    CHANGED_AT,
    DAY_NS,
    GADGET_IDS,
    PAIRS_TABLE,
    write_typed_pairs_emit,
)

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.cli import main
from fabulexa_forge.config.models import ExportConfig, StreamConfig
from fabulexa_forge.errors import (
    DurationNotWhole,
    DurationSourceIsInteger,
    ExportRuntimeError,
    RenderKeyResolves,
    SourceColumnUnresolved,
)
from fabulexa_forge.exporters.dimensional.engine import export_dimensional
from fabulexa_forge.exporters.source.engine import export_source
from fabulexa_forge.exporters.streaming.encoding import ExactNumber
from fabulexa_forge.exporters.streaming.engine import iter_stream_events
from fabulexa_forge.playback.refusal import PlaybackRefused
from fabulexa_forge.playback.shaped import open_shaped_playback
from fabulexa_forge.playback.stream import open_stream_playback
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from _support.typed_places import Config, Values

# ---------------------------------------------------------------------------
# The bundles
# ---------------------------------------------------------------------------

UNIT_NS = {"days": 86_400 * 10**9, "hours": 3_600 * 10**9, "minutes": 60 * 10**9}
"""Each unit's length in nanoseconds."""

CREATED = (4, -3, 0, 1)
"""Each gadget's whole units from creation, `GADGET_IDS` order."""

CHANGED = (10, -10, None, 7)
"""Each gadget's whole units from the change."""

INEXACT = "90000000000000"
"""25 hours: no whole number of days."""


def write_lengths(
    root: Path, created: Sequence[str | None], changed: Sequence[str | None]
) -> Path:
    """The typed world with these `qty` texts, `GADGET_IDS` order, in a new
    directory of `root`; its records cells hold `changed`."""
    lengths = {
        (gadget, "qty", instant): text
        for instant, texts in ((0, created), (CHANGED_AT, changed))
        for gadget, text in zip(GADGET_IDS, texts, strict=True)
    }
    bundle = write_bundle(root, {key: text or "" for key, text in lengths.items()})
    execute(
        bundle,
        "UPDATE history SET value = NULL WHERE property = 'qty' AND value = ''",
        "UPDATE records__gadget SET prop__qty = (SELECT CAST(value AS BIGINT)"
        " FROM history WHERE property = 'qty' AND kind = 'gadget'"
        " AND history.record_id = records__gadget.record_id"
        f" AND sim_time = {CHANGED_AT})",
    )
    return bundle


def nanoseconds(counts: Sequence[int | None], unit: str) -> list[str | None]:
    """Whole units as the text of their nanoseconds."""
    return [None if count is None else str(count * UNIT_NS[unit]) for count in counts]


@pytest.fixture
def whole(tmp_path: Path) -> Path:
    """`CREATED` then `CHANGED`, in days."""
    return write_lengths(
        tmp_path, nanoseconds(CREATED, "days"), nanoseconds(CHANGED, "days")
    )


@pytest.fixture
def inexact(tmp_path: Path) -> Path:
    """`whole`, but for g0's length from the change: `INEXACT`."""
    changed = [INEXACT, *nanoseconds(CHANGED[1:], "days")]
    return write_lengths(tmp_path, nanoseconds(CREATED, "days"), changed)


@pytest.fixture
def damaged(tmp_path: Path) -> Path:
    """A marked bundle: g0 and g3 not whole from the change, g1's creation
    unreadable, g3's an untidy three days."""
    created = [str(4 * DAY_NS), "twelve", "0", f" {3 * DAY_NS}"]
    changed = [INEXACT, str(DAY_NS), str(2 * DAY_NS), f"-{INEXACT}"]
    return mark_bundle(write_lengths(tmp_path, created, changed))


# ---------------------------------------------------------------------------
# The configs, each publishing `qty` as `length`
# ---------------------------------------------------------------------------


def source_config(unit: str, **more: object) -> Config:
    """A source state table `gadgets`, with `more` of the source block."""
    table = {
        "name": "gadgets",
        "kind": "gadget",
        "rename": {"prop__qty": "length"},
        "render": {"prop__qty": {"duration": unit}},
    }
    return {
        "title": "Test export",
        "mode": "source",
        "incremental": {"period": "week"},
        "source": {"tables": [table], **more},
    }


def log_config(unit: str) -> Config:
    """The event log `log` alone, its source electing the unit."""
    source = {"kind": "gadget", "render": {"qty": {"duration": unit}}}
    return {
        "title": "Test export",
        "mode": "source",
        "incremental": {"period": "week"},
        "source": {"events": {"name": "log", "sources": [source]}},
    }


def table_config(
    table: Config, unit: str, *more: Config, read: str = "prop__qty"
) -> Config:
    """One dimensional table: `table` with the record's id, `length` from `read`
    and the columns `more`."""
    derived = {"duration": {"from": read, "unit": unit}}
    columns = [
        {"name": "id", "from": "record_id"},
        {"name": "length", "derived": derived},
        *more,
    ]
    return {
        "title": "Test export",
        "mode": "dimensional",
        "incremental": {"period": "week"},
        "dimensional": {"tables": [{**table, "columns": columns}]},
    }


TYPE1_TABLE: Config = {
    "name": "gadget_now",
    "role": "dim",
    "source": {"grain": "records", "kind": "gadget"},
    "key": ["id"],
}

TYPE2_TABLE: Config = {
    "name": "dim_gadget",
    "role": "dim",
    "scd": "type2",
    "source": {"grain": "records", "kind": "gadget"},
    "key": ["id", "at"],
}

VERSION_START: Config = {"name": "at", "derived": {"scd_window": "valid_from"}}
"""A type-2 version's start."""

CHANGE_TIME: Config = {"name": "at", "from": "sim_time"}
"""A history fact's instant."""


def type2_config(unit: str, *more: Config) -> Config:
    """The type-2 dimension `dim_gadget`, with the columns `more`."""
    return table_config(TYPE2_TABLE, unit, VERSION_START, *more)


def fact_table(grain: str, prop: str = "qty") -> Config:
    """A fact `fact` over one property's history."""
    return {
        "name": "fact",
        "role": "fact",
        "source": {"grain": grain, "kind": "gadget", "property": prop},
        "key": ["id", "at"],
    }


def fact_config(grain: str, unit: str) -> Config:
    """The fact over `qty`'s history, its length read from `value`."""
    return table_config(fact_table(grain), unit, CHANGE_TIME, read="value")


def stream_config(unit: str) -> Config:
    """A state-change stream `gadgets`."""
    stream = {
        "name": "gadgets",
        "kind": "gadget",
        "properties": ["qty"],
        "rename": {"qty": "length"},
        "render": {"qty": {"duration": unit}},
    }
    return {"content": "state-changes", "streams": [stream]}


# ---------------------------------------------------------------------------
# The places
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Place:
    """One way a length is delivered."""

    config: Callable[[str], Config]
    """The unit -> the config an author writes."""
    name: str
    """The output table or stream."""
    read: Callable[[Path, str], Values]
    """(output, column) -> each gadget's delivered values."""
    flags: tuple[str, ...] = ()
    """The flags of its `export`; not read for a stream."""
    column: str = "length"
    """The field the length is delivered in."""
    kind: str = "table"
    """`table`, `log` or `stream`."""
    from_creation: bool = True
    """Shows the value from creation before the changed one."""

    def run(self, bundle: Path, unit: str, out: Path) -> int:
        """Run the place's command into `out`; the exit code."""
        config = self.config(unit)
        if self.kind == "stream":
            return run_stream(bundle, config, out)
        return run_export(bundle, json.dumps(config), out, *self.flags)

    def delivered(self, bundle: Path, unit: str, out: Path) -> Values:
        """Each gadget's values, the run exiting 0."""
        assert self.run(bundle, unit, out) == 0
        return self.read(out, self.column)

    def shown(self, value: int | str | None) -> object:
        """A whole number, a raw text or NULL as `read` returns it."""
        if self.kind == "stream" and isinstance(value, int):
            return ExactNumber(str(value))
        return None if value is None else str(value)

    def expected(
        self, created: Sequence[int | str | None], changed: Sequence[int | str | None]
    ) -> Values:
        """What the place shows of these values, `GADGET_IDS` order."""
        shown = (created, changed) if self.from_creation else (changed,)
        return {
            gadget: [self.shown(value) for value in values]
            for gadget, *values in zip(GADGET_IDS, *shown, strict=True)
        }


SOURCE = Place(
    source_config,
    "gadgets",
    partial(read_table, "gadgets", "{}", "id"),
    from_creation=False,
)
SOURCE_WINDOW = Place(
    source_config, "gadgets", SOURCE.read, flags=WEEK_TWO, from_creation=False
)
EVENT_LOG = Place(log_config, "log", read_log, column="qty", kind="log")
TYPE1 = Place(
    partial(table_config, TYPE1_TABLE),
    "gadget_now",
    partial(read_table, "gadget_now", "{}", "id"),
    from_creation=False,
)
TYPE2 = Place(
    type2_config,
    "dim_gadget",
    partial(read_table, "dim_gadget", "{}", "at"),
)
POINT_FACT, INTERVAL_FACT = (
    Place(
        partial(fact_config, grain),
        "fact",
        partial(read_table, "fact", "{}", "at"),
    )
    for grain in ("history_point", "history_interval")
)
STREAM = Place(stream_config, "gadgets", read_stream, kind="stream")

_PLACES = [
    pytest.param(SOURCE, id="source"),
    pytest.param(SOURCE_WINDOW, id="source-window"),
    pytest.param(EVENT_LOG, id="event-log"),
    pytest.param(TYPE1, id="type1"),
    pytest.param(TYPE2, id="type2"),
    pytest.param(POINT_FACT, id="point-fact"),
    pytest.param(INTERVAL_FACT, id="interval-fact"),
    pytest.param(STREAM, id="stream"),
]


def not_whole(place: Place) -> str:
    """The refusal of `INEXACT` days in a place."""
    return (
        f"column '{place.column}' on '{place.name}': value {INEXACT} ns is not a"
        " whole number of days"
    )


def files_in(out: Path) -> list[Path]:
    """Every file a run left at or under `out`."""
    return [path for path in (out, *out.rglob("*")) if path.is_file()]


# ---------------------------------------------------------------------------
# Whole lengths
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("unit", UNIT_NS)
@pytest.mark.parametrize("place", _PLACES)
def test_whole_lengths_are_their_count_of_units(
    tmp_path: Path, place: Place, unit: str
) -> None:
    """Positive, negative, zero and NULL lengths, in each unit, everywhere."""
    bundle = write_lengths(
        tmp_path, nanoseconds(CREATED, unit), nanoseconds(CHANGED, unit)
    )

    values = place.delivered(bundle, unit, tmp_path / "out")

    assert values == place.expected(CREATED, CHANGED)


def test_the_four_places_agree_on_ten_days(tmp_path: Path) -> None:
    """864,000,000,000,000 ns is a BIGINT 10 in a source table and a dimension,
    `"10"` in the `changes` of a log that takes the table's election, and the
    integer 10 in a stream, `int64` in its Debezium schema."""
    ten_days = ["864000000000000"] * 4
    bundle = write_lengths(tmp_path, nanoseconds(CREATED, "days"), ten_days)
    events = {"name": "log", "sources": [{"kind": "gadget"}]}
    stream = stream_config("days")
    identity = {
        "connector": "postgresql",
        "name": "shop",
        "db": "shop",
        "schema": "public",
        "version": "1",
    }
    exports = {
        "source": source_config("days", events=events),
        "dimensional": table_config(TYPE1_TABLE, "days"),
    }
    for name, config in exports.items():
        assert run_export(bundle, json.dumps(config), tmp_path / name) == 0
    assert run_stream(bundle, stream, tmp_path / "stream") == 0
    debezium_config = tmp_path / "debezium.yaml"
    debezium_config.write_text(json.dumps({**stream, "debezium": {"source": identity}}))
    debezium = tmp_path / "debezium"
    debezium.mkdir()
    sink = ["--fmt", "debezium", "--sink", "file", "--out", str(debezium), "--fast"]
    assert main(["stream", str(bundle), str(debezium_config), *sink]) == 0

    typed = 'SELECT DISTINCT "length", typeof("length") FROM'
    with duckdb.connect(str(tmp_path / "source"), read_only=True) as conn:
        assert conn.execute(f"{typed} gadgets").fetchall() == [(10, "BIGINT")]
        log = conn.execute("SELECT changes FROM log WHERE id > 4").fetchall()
    with duckdb.connect(str(tmp_path / "dimensional"), read_only=True) as conn:
        assert conn.execute(f"{typed} gadget_now").fetchall() == [(10, "BIGINT")]
    assert [json.loads(changes)["qty"][1] for (changes,) in log] == ["10"] * 4
    (jsonl,) = files_in(tmp_path / "stream")
    lines = jsonl.read_text(encoding="utf-8").splitlines()
    sent = [json.loads(line)["after"]["length"] for line in lines[4:]]
    assert [(type(value), value) for value in sent] == [(int, 10)] * 4
    (wire,) = files_in(debezium)
    message = json.loads(wire.read_text(encoding="utf-8").splitlines()[-1])
    (after,) = (f for f in message["schema"]["fields"] if f["field"] == "after")
    assert {"field": "length", "type": "int64", "optional": True} in after["fields"]
    assert message["payload"]["after"]["length"] == 10


# ---------------------------------------------------------------------------
# A length that is not whole, on an unmarked bundle
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("place", _PLACES)
def test_inexact_length_refuses_an_unmarked_bundle(
    inexact: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], place: Place
) -> None:
    """Exit 1 naming the place, the column, the value and the unit, and no file:
    a stream's whole events before the change are not written either."""
    out = tmp_path / "out"

    assert place.run(inexact, "days", out) == 1

    assert not_whole(place) in capsys.readouterr().err
    assert files_in(out) == []


def test_drip_keeps_the_windows_before_the_refused_one(
    inexact: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The window the change falls in is refused, the delivered one stands."""
    out = tmp_path / "out"
    config = json.dumps(TYPE2.config("days"))

    assert run_export(inexact, config, out, "--next") == 0
    assert run_export(inexact, config, out, "--next") == 1

    assert not_whole(TYPE2) in capsys.readouterr().err
    assert TYPE2.read(out, "length") == SOURCE.expected((), CREATED)


@pytest.mark.parametrize("fmt", ["csv", "duckdb"])
def test_a_writer_raises_over_duration_not_whole(
    inexact: Path, tmp_path: Path, fmt: Literal["csv", "duckdb"]
) -> None:
    """The refusal is the cause of the writer's ExportRuntimeError."""
    out = tmp_path / "out"
    with open_emit(inexact) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        with pytest.raises(ExportRuntimeError) as source:
            config = ExportConfig.model_validate(SOURCE.config("days"))
            export_source(emit, config, out, fmt, anchor, discard_notice_sink, None)
        with pytest.raises(ExportRuntimeError) as dimensional:
            config = ExportConfig.model_validate(TYPE1.config("days"))
            export_dimensional(
                emit, config, out, fmt, anchor, discard_notice_sink, None, ()
            )
    for raised, place in ((source, SOURCE), (dimensional, TYPE1)):
        cause = raised.value.__cause__
        assert isinstance(cause, DurationNotWhole)
        assert str(cause) == not_whole(place)


def test_a_stream_is_refused_before_its_first_event(inexact: Path) -> None:
    """The first pull raises, though four whole events precede the length: from
    the iterator the refusal itself, from a playback head as the cause of its
    own, wherever the head starts."""
    config = StreamConfig.model_validate(stream_config("days"))
    with open_emit(inexact) as emit:
        with pytest.raises(DurationNotWhole) as bare:
            next(iter_stream_events(emit, config, None, discard_notice_sink))
        assert str(bare.value) == not_whole(STREAM)
        head = open_stream_playback(emit, config, None, discard_notice_sink)
        for pulled in (
            head.events(None, None),
            head.events(0, 1),
            head.seek(DAY_NS),
        ):
            with pytest.raises(PlaybackRefused) as refused:
                next(pulled)
            assert isinstance(refused.value.__cause__, DurationNotWhole)


# ---------------------------------------------------------------------------
# A length that is not whole, on a marked bundle
# ---------------------------------------------------------------------------

_TABLE_NOTICE = re.compile(
    r"notice: table '(\w+)' column '(\w+)': (\d+) (?:reconstructed )?value\(s\) of"
    r" (\S+) are not a (BIGINT|whole number of days), so they render NULL\. .+"
)


def null_notices(err: str) -> list[tuple[str, str, str, str, int]]:
    """(table, column, source, what the values are not, count) per notice of
    NULLs."""
    matches = [m for line in err.splitlines() if (m := _TABLE_NOTICE.fullmatch(line))]
    return [(m[1], m[2], m[4], m[5], int(m[3])) for m in matches]


@pytest.mark.parametrize("place", _PLACES)
def test_marked_bundle_counts_every_value_once(
    damaged: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], place: Place
) -> None:
    """The unreadable text and the two lengths that are not whole are NULL in a
    table and themselves in the log and a stream; the untidy text renders. A
    table's two notices split its NULLs, a stream's one counts its texts, and
    the log has none."""
    values = place.delivered(damaged, "days", tmp_path / "out")
    err = capsys.readouterr().err

    is_table = place.kind == "table"
    unreadable, positive, negative = (
        (None, None, None) if is_table else ("twelve", INEXACT, f"-{INEXACT}")
    )
    assert values == place.expected((4, unreadable, 0, 3), (positive, 1, 2, negative))
    nulls = Counter(
        "BIGINT" if gadget == "g1" else "whole number of days"
        for gadget, shown in values.items()
        for value in shown
        if value is None
    )
    assert null_notices(err) == [
        (place.name, "length", "gadget.qty", reason, nulls[reason])
        for reason in ("BIGINT", "whole number of days")
        if nulls[reason]
    ]
    texts = sum(isinstance(v, str) for shown in values.values() for v in shown)
    sent = re.findall(r"stream 'gadgets' field 'length': (\d+) event", err)
    assert sent == ([str(texts)] if place.kind == "stream" else [])


def test_type2_notice_counts_version_rows(
    inexact: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A version another property opens repeats the length that is not whole: one
    value, NULL in two rows, counted twice."""
    execute_recounted(
        inexact,
        "INSERT INTO history SELECT * REPLACE"
        f" ({15 * DAY_NS} AS sim_time, '9.5' AS value) FROM history"
        " WHERE record_id = 'g0' AND property = 'price' AND sim_time = 0",
        "UPDATE records__gadget SET prop__price = 9.5,"
        f" last_mutation_sim_time = {15 * DAY_NS} WHERE record_id = 'g0'",
    )
    mark_bundle(inexact)
    price: Config = {"name": "price", "from": "prop__price"}
    out = tmp_path / "out"

    config = type2_config("days", price)
    assert run_export(inexact, json.dumps(config), out) == 0

    values = TYPE2.read(out, "length")
    assert values["g0"] == ["4", None, None]
    assert null_notices(capsys.readouterr().err) == [
        ("dim_gadget", "length", "gadget.qty", "whole number of days", 2)
    ]


# ---------------------------------------------------------------------------
# A membership's element field
# ---------------------------------------------------------------------------

_STAKES = (("x01", 0), ("x01", 1), ("x01", 2), ("x02", 0), ("x02", 1))
"""(owner, join_index) of every pairing interval."""


@pytest.mark.parametrize("marked", [False, True])
def test_element_field_renders_in_every_place(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], marked: bool
) -> None:
    """A HUGEINT `stake` is whole days in a junction table, a membership fact,
    the log and a stream; on a marked bundle the one that is not whole is NULL
    or its text, counted per delivered row or event."""
    bundle = write_typed_pairs_emit(tmp_path)
    second = INEXACT if marked else str(-2 * DAY_NS)
    lengths = (str(DAY_NS), second, "NULL", str(60 * DAY_NS), str(2 * DAY_NS))
    execute(
        bundle,
        *(
            f"UPDATE {PAIRS_TABLE} SET elem__stake = {length}"
            f" WHERE record_id = '{owner}' AND join_index = {index}"
            for (owner, index), length in zip(_STAKES, lengths, strict=True)
        ),
    )
    if marked:
        mark_bundle(bundle)
    collection = {"kind": "engine__pairing", "property": "pairs"}
    junction = {
        "name": "pairs",
        "membership": collection,
        "rename": {"elem__stake": "length"},
        "render": {"elem__stake": {"duration": "days"}},
    }
    log = {"name": "log", "sources": [{"membership": collection}]}
    source: Config = {
        "title": "Test export",
        "mode": "source",
        "source": {"tables": [junction], "events": log},
    }
    fact: Config = {
        "name": "fact",
        "role": "fact",
        "source": {"grain": "membership", **collection},
        "key": ["id", "at"],
    }
    joined_at: Config = {"name": "at", "from": "joined_sim_time"}
    stream = {
        "name": "pairs",
        "membership": collection,
        "fields": ["stake"],
        "render": {"stake": {"duration": "days"}},
    }

    capsys.readouterr()
    assert run_export(bundle, json.dumps(source), tmp_path / "source") == 0
    dimensional = table_config(fact, "days", joined_at, read="elem__stake")
    assert run_export(bundle, json.dumps(dimensional), tmp_path / "fact") == 0
    streams: Config = {"content": "membership-events", "streams": [stream]}
    assert run_stream(bundle, streams, tmp_path / "stream") == 0
    err = capsys.readouterr().err

    in_table = None if marked else -2
    rows = 'SELECT "length", typeof("length") FROM'
    with duckdb.connect(str(tmp_path / "source"), read_only=True) as conn:
        tables = [conn.execute(f"{rows} pairs").fetchall()]
        changes = conn.execute("SELECT changes FROM log").fetchall()
    with duckdb.connect(str(tmp_path / "fact"), read_only=True) as conn:
        tables.append(conn.execute(f"{rows} fact").fetchall())
    expected = Counter((v, "BIGINT") for v in (1, in_table, None, 60, 2))
    assert [Counter(table) for table in tables] == [expected, expected]
    in_text = INEXACT if marked else "-2"
    stakes = [json.loads(text).get("stake", [None, None]) for (text,) in changes]
    joined = Counter(new for _, new in stakes if new is not None)
    assert joined == Counter(["1", in_text, "60", "2"])
    (path,) = files_in(tmp_path / "stream")
    lines = path.read_text(encoding="utf-8").splitlines()
    sent = [json.loads(line)["after"]["stake"] for line in lines]
    assert set(sent) == {1, INEXACT if marked else -2, None, 60, 2}
    where = "engine__pairing.pairs.stake"
    assert null_notices(err) == [
        (table, "length", where, "whole number of days", 1)
        for table in ("pairs", "fact")
        if marked
    ]
    counted = re.findall(r"stream 'pairs' field 'stake': (\d+) event", err)
    assert counted == ([str(sent.count(INEXACT))] if marked else [])


# ---------------------------------------------------------------------------
# A drip window and a shaped state
# ---------------------------------------------------------------------------

_DRIPPED = [
    pytest.param(SOURCE, id="source"),
    pytest.param(EVENT_LOG, id="event-log"),
    pytest.param(TYPE1, id="type1"),
    pytest.param(TYPE2, id="type2"),
    pytest.param(POINT_FACT, id="point-fact"),
]


@pytest.mark.parametrize("place", _DRIPPED)
def test_drip_windows_hold_the_full_exports_values(
    whole: Path, tmp_path: Path, place: Place
) -> None:
    """The first week holds the lengths from creation; after the second, the
    change's, the drip and the full export hold the same."""
    full = place.delivered(whole, "days", tmp_path / "full")
    drip = tmp_path / "drip"
    config = json.dumps(place.config("days"))

    assert run_export(whole, config, drip, "--next") == 0
    assert place.read(drip, place.column) == SOURCE.expected((), CREATED)
    assert run_export(whole, config, drip, "--next") == 0
    assert place.read(drip, place.column) == full


@pytest.mark.parametrize(
    "place", [param for param in _DRIPPED if param.id != "event-log"]
)
def test_shaped_state_holds_the_full_exports_values(
    whole: Path, tmp_path: Path, place: Place
) -> None:
    """`state` before the change holds the lengths from creation, and past it
    the full export's, both BIGINT."""
    full = place.delivered(whole, "days", tmp_path / "full")

    states: list[Values] = []
    with open_emit(whole) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        config = ExportConfig.model_validate(place.config("days"))
        head = open_shaped_playback(emit, config, anchor, discard_notice_sink)
        for at_sim_time in (5 * DAY_NS, HORIZON):
            (shaped,) = head.state(at_sim_time)
            assert str(shaped.table.schema.field("length").type) == "int64"
            rows = shaped.table.to_pylist()
            rows.sort(key=lambda row: (row["id"], row.get("at", 0)))
            states.append(grouped((r["id"], place.shown(r["length"])) for r in rows))

    assert states == [SOURCE.expected((), CREATED), full]


def test_marked_state_notices_count_its_own_rows(damaged: Path) -> None:
    """A state before the change shows the unreadable text alone, one past it
    the two lengths that are not whole as well."""
    counts: list[list[tuple[str, str]]] = []
    with open_emit(damaged) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        config = ExportConfig.model_validate(TYPE2.config("days"))
        sink = RecordingNoticeSink()
        head = open_shaped_playback(emit, config, anchor, sink)
        for at_sim_time in (5 * DAY_NS, HORIZON):
            sink.notices.clear()
            (shaped,) = head.state(at_sim_time)
            nulls = shaped.table.column("length").null_count
            found = null_notices(
                "\n".join(f"notice: {n.message}" for n in sink.notices)
            )
            assert sum(count for *_, count in found) == nulls
            counts.append([(reason, str(count)) for *_, reason, count in found])
    assert counts == [
        [("BIGINT", "1")],
        [("BIGINT", "1"), ("whole number of days", "2")],
    ]


# ---------------------------------------------------------------------------
# Sources that are no length
# ---------------------------------------------------------------------------


def electing(kind: str, column: str) -> dict[str, Config]:
    """Per surface, a config that elects days for one records column of a
    kind."""
    election = {"duration": "days"}
    bare = column.removeprefix("prop__")
    records: Config = {**TYPE1_TABLE, "source": {"grain": "records", "kind": kind}}
    table = {"name": "t", "kind": kind, "render": {column: election}}
    events = {"name": "log", "sources": [{"kind": kind, "render": {bare: election}}]}
    stream = {
        "name": "s",
        "kind": kind,
        "properties": ["qty"] if bare == column else [bare],
        "render": {bare: election},
    }
    return {
        "table": {"title": "T", "mode": "source", "source": {"tables": [table]}},
        "events": {"title": "T", "mode": "source", "source": {"events": events}},
        "dimensional": table_config(records, "days", read=column),
        "stream": {"content": "state-changes", "streams": [stream]},
    }


def compile_config(bundle: Path, config: Config, out: Path) -> None:
    """Export a config into `out`, or pull a stream's first event."""
    with open_emit(bundle) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        sink = discard_notice_sink
        if "streams" in config:
            next(
                iter_stream_events(
                    emit, StreamConfig.model_validate(config), anchor, sink
                )
            )
            return
        export = ExportConfig.model_validate(config)
        if config["mode"] == "source":
            export_source(emit, export, out, "duckdb", anchor, sink, None)
        else:
            export_dimensional(emit, export, out, "duckdb", anchor, sink, None, ())


_STRUCTURAL_REFUSALS: dict[str, type[Exception]] = {
    "table": RenderKeyResolves,
    "events": SourceColumnUnresolved,
    "dimensional": DurationSourceIsInteger,
    "stream": RenderKeyResolves,
}
"""Surface -> what refuses a structural column under an election: an events
source and a stream name properties, which a structural column is not."""


@pytest.mark.parametrize("surface", _STRUCTURAL_REFUSALS)
@pytest.mark.parametrize(
    ("kind", "column", "got"),
    [
        pytest.param("gadget", "prop__price", "DOUBLE", id="double"),
        pytest.param("owner", "prop__name", "VARCHAR", id="varchar"),
        pytest.param("gadget", "created_sim_time", None, id="instant"),
    ],
)
def test_source_that_is_no_integer_payload_is_refused(
    whole: Path, tmp_path: Path, surface: str, kind: str, column: str, got: str | None
) -> None:
    """A DOUBLE and a VARCHAR are refused by their type, a structural instant by
    its place, before any output."""
    config = electing(kind, column)[surface]
    refusal: type[Exception] = DurationSourceIsInteger
    if got is None:
        refusal = _STRUCTURAL_REFUSALS[surface]
    message = re.escape(column if got is None else f"nanoseconds (got {got})")

    with pytest.raises(refusal, match=message):
        compile_config(whole, config, tmp_path / "out")

    assert files_in(tmp_path / "out") == []


@pytest.mark.parametrize("read", ["value", "sim_time"])
def test_history_fact_source_that_is_no_length_is_refused(
    whole: Path, tmp_path: Path, read: str
) -> None:
    """A DOUBLE property's `value` and the change's own instant."""
    fact = fact_table("history_point", "price")
    config = table_config(fact, "days", CHANGE_TIME, read=read)

    with pytest.raises(DurationSourceIsInteger, match="integer payload column"):
        compile_config(whole, config, tmp_path / "out")
