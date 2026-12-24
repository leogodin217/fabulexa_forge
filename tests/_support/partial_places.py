"""The places a partial election (`duration`, `bool_parse`) delivers a gadget
property's values to, over the typed world (`_support.typed_world`): what the
tests of the two share.

- `Elected` is one election on one property, spelled for each surface; the
  config functions publish it under the election's `output` name, the event log
  under the property's own.
- A `Place` is a config, its run and the read of what it delivered: a source
  table and window, the event log, each kind of dimensional table and a stream.
- `debezium_field` reads one field of a Debezium stream; `null_notices` and `sent_as_text` read what a run said of the values it could
  not publish; `compile_config` runs a config in process.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from _support.notices import discard_notice_sink
from _support.typed_places import (
    WEEK_TWO,
    read_log,
    read_stream,
    read_table,
    run_export,
    run_stream,
)
from _support.typed_world import GADGET_IDS
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.cli import main
from fabulexa_forge.config.models import ExportConfig, StreamConfig
from fabulexa_forge.exporters.dimensional.engine import export_dimensional
from fabulexa_forge.exporters.source.engine import export_source
from fabulexa_forge.exporters.streaming.encoding import ExactNumber
from fabulexa_forge.exporters.streaming.engine import iter_stream_events
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from _support.typed_places import Config, Values

    Shown = int | bool | str | None
    """A published number or truth value, a raw text, or NULL."""


@dataclass(frozen=True)
class Elected:
    """One election on one gadget property."""

    prop: str
    """The property, bare name."""
    output: str
    """The name its published values go out under, but in the event log."""
    render: Config
    """The entry of a `render` map."""
    kind: str
    """The election's key in `derived`."""
    options: Config
    """What `derived` holds beside `from`."""

    def derived(self, read: str) -> Config:
        """The `derived` spec reading the grain column `read`."""
        return {self.kind: {"from": read, **self.options}}


# ---------------------------------------------------------------------------
# The configs
# ---------------------------------------------------------------------------


def source_config(elected: Elected, **more: object) -> Config:
    """A source state table `gadgets`, with `more` of the source block."""
    column = f"prop__{elected.prop}"
    table = {
        "name": "gadgets",
        "kind": "gadget",
        "rename": {column: elected.output},
        "render": {column: elected.render},
    }
    return {
        "title": "Test export",
        "mode": "source",
        "incremental": {"period": "week"},
        "source": {"tables": [table], **more},
    }


def log_config(elected: Elected) -> Config:
    """The event log `log` alone, its source electing."""
    source = {
        "kind": "gadget",
        "render": {elected.prop: elected.render},
    }
    return {
        "title": "Test export",
        "mode": "source",
        "incremental": {"period": "week"},
        "source": {"events": {"name": "log", "sources": [source]}},
    }


def table_config(
    table: Config, elected: Elected, *more: Config, read: str | None = None
) -> Config:
    """One dimensional table: `table` with the record's id, the elected column
    from `read` (its records column when None) and the columns `more`."""
    source = f"prop__{elected.prop}" if read is None else read
    columns = [
        {"name": "id", "from": "record_id"},
        {"name": elected.output, "derived": elected.derived(source)},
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


def type2_config(elected: Elected, *more: Config) -> Config:
    """The type-2 dimension `dim_gadget`, with the columns `more`."""
    return table_config(TYPE2_TABLE, elected, VERSION_START, *more)


def fact_table(grain: str, prop: str) -> Config:
    """A fact `fact` over one property's history."""
    return {
        "name": "fact",
        "role": "fact",
        "source": {"grain": grain, "kind": "gadget", "property": prop},
        "key": ["id", "at"],
    }


def fact_config(grain: str, elected: Elected) -> Config:
    """The fact over the property's history, the election reading `value`."""
    table = fact_table(grain, elected.prop)
    return table_config(table, elected, CHANGE_TIME, read="value")


def stream_config(elected: Elected, **more: object) -> Config:
    """A state-change stream `gadgets`, with `more` of its declaration."""
    stream = {
        "name": "gadgets",
        "kind": "gadget",
        "properties": [elected.prop],
        "rename": {elected.prop: elected.output},
        "render": {elected.prop: elected.render},
        **more,
    }
    return {"content": "state-changes", "streams": [stream]}


def electing(elected: Elected, kind: str, column: str) -> dict[str, Config]:
    """Per surface, a config that elects for one records column of a kind."""
    bare = column.removeprefix("prop__")
    records: Config = {**TYPE1_TABLE, "source": {"grain": "records", "kind": kind}}
    table = {"name": "t", "kind": kind, "render": {column: elected.render}}
    source = {"kind": kind, "render": {bare: elected.render}}
    events = {"name": "log", "sources": [source]}
    stream = {
        "name": "s",
        "kind": kind,
        "properties": ["qty"] if bare == column else [bare],
        "render": {bare: elected.render},
    }
    return {
        "table": {"title": "T", "mode": "source", "source": {"tables": [table]}},
        "events": {"title": "T", "mode": "source", "source": {"events": events}},
        "dimensional": table_config(records, elected, read=column),
        "stream": {"content": "state-changes", "streams": [stream]},
    }


# ---------------------------------------------------------------------------
# The places
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Place:
    """One way an elected property is delivered."""

    config: Callable[[Elected], Config]
    """The election -> the config an author writes."""
    name: str
    """The output table or stream."""
    read: Callable[[Path, str], Values]
    """(output, column) -> each gadget's delivered values."""
    flags: tuple[str, ...] = ()
    """The flags of its `export`; not read for a stream."""
    kind: str = "table"
    """`table`, `log` or `stream`."""
    from_creation: bool = True
    """Shows the value from creation before the changed one."""

    def column(self, elected: Elected) -> str:
        """The field the place delivers the property in."""
        return elected.prop if self.kind == "log" else elected.output

    def run(self, bundle: Path, elected: Elected, out: Path) -> int:
        """Run the place's command into `out`; the exit code."""
        config = self.config(elected)
        if self.kind == "stream":
            return run_stream(bundle, config, out)
        return run_export(bundle, json.dumps(config), out, *self.flags)

    def delivered(self, bundle: Path, elected: Elected, out: Path) -> Values:
        """Each gadget's values, the run exiting 0."""
        assert self.run(bundle, elected, out) == 0
        return self.read(out, self.column(elected))

    def shown(self, value: Shown) -> object:
        """A value as `read` returns it: in a stream a JSON number, boolean or
        string, elsewhere its text."""
        if value is None:
            return None
        if isinstance(value, bool):
            return value if self.kind == "stream" else str(value).lower()
        if self.kind == "stream" and isinstance(value, int):
            return ExactNumber(str(value))
        return str(value)

    def expected(self, created: Sequence[Shown], changed: Sequence[Shown]) -> Values:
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
EVENT_LOG = Place(log_config, "log", read_log, kind="log")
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

PLACES = {
    "source": SOURCE,
    "source-window": SOURCE_WINDOW,
    "event-log": EVENT_LOG,
    "type1": TYPE1,
    "type2": TYPE2,
    "point-fact": POINT_FACT,
    "interval-fact": INTERVAL_FACT,
    "stream": STREAM,
}
"""Every place, by its test id."""

DRIPPED = ("source", "event-log", "type1", "type2", "point-fact")
"""The places a drip delivers."""


# ---------------------------------------------------------------------------
# What a run says and leaves
# ---------------------------------------------------------------------------

_TABLE_NOTICE = re.compile(
    r"notice: table '(\w+)' column '(\w+)': (\d+) (?:reconstructed )?value\(s\) of"
    r" (\S+) are (.+), so they render NULL\."
    r" The event log and a stream carry the (nanoseconds|text)"
)


def null_notices(err: str) -> list[tuple[str, str, str, str, int]]:
    """(table, column, source, what the values are, count) per notice of NULLs,
    each saying that the log and a stream carry the text, a length's nanoseconds."""
    matches = [m for line in err.splitlines() if (m := _TABLE_NOTICE.fullmatch(line))]
    for match in matches:
        is_length = "whole number" in match[5]
        assert match[6] == ("nanoseconds" if is_length else "text")
    return [(m[1], m[2], m[4], m[5], int(m[3])) for m in matches]


def sent_as_text(err: str, stream: str, field: str) -> list[int]:
    """The event count of each notice of texts sent in one stream's field."""
    counts = re.findall(rf"stream '{stream}' field '{field}': (\d+) event", err)
    return [int(count) for count in counts]


def debezium_field(
    bundle: Path, config: Config, out: Path, field: str
) -> tuple[Config, object]:
    """A stream field over Debezium: its schema entry, and its value in the last
    message's after-image. Runs into the directory `out`."""
    identity = {
        "connector": "postgresql",
        "name": "shop",
        "db": "shop",
        "schema": "public",
        "version": "1",
    }
    config_path = out.with_suffix(".yaml")
    config_path.write_text(json.dumps({**config, "debezium": {"source": identity}}))
    out.mkdir()
    sink = ["--fmt", "debezium", "--sink", "file", "--out", str(out), "--fast"]
    assert main(["stream", str(bundle), str(config_path), *sink]) == 0
    (wire,) = files_in(out)
    message = json.loads(wire.read_text(encoding="utf-8").splitlines()[-1])
    (after,) = (f for f in message["schema"]["fields"] if f["field"] == "after")
    (entry,) = (f for f in after["fields"] if f["field"] == field)
    return entry, message["payload"]["after"][field]


def files_in(out: Path) -> list[Path]:
    """Every file a run left at or under `out`."""
    return [path for path in (out, *out.rglob("*")) if path.is_file()]


def compile_config(bundle: Path, config: Config, out: Path) -> None:
    """Export a config into `out`, or pull a stream's first event."""
    with open_emit(bundle) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        sink = discard_notice_sink
        if "streams" in config:
            stream = StreamConfig.model_validate(config)
            next(iter_stream_events(emit, stream, anchor, sink))
            return
        export = ExportConfig.model_validate(config)
        if config["mode"] == "source":
            export_source(emit, export, out, "duckdb", anchor, sink, None)
        else:
            export_dimensional(emit, export, out, "duckdb", anchor, sink, None, ())
