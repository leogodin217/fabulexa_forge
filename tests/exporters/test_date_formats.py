"""Every date an export ships has a named format (docs/architecture/date-formats.md):
epoch time and the raw count, one number in every mode, and the refusal of a
marked date without a format.

Every test reads the marked-times world (`_support.marked_times_world`) through
the CLI, or its unmarked twin, over which nothing is asked.
"""

from __future__ import annotations

import csv
import json
import shutil
from collections.abc import Callable
from pathlib import Path

import duckdb
import pytest
import yaml
from _support.corrupt_runs import run_corrupt
from _support.marked_times_world import DAY, write_marked_times_emit
from _support.notices import discard_notice_sink

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.cli import main
from fabulexa_forge.config.models import ExportConfig, StreamConfig
from fabulexa_forge.errors import InstantFormatMissing
from fabulexa_forge.playback import open_stream_playback
from fabulexa_forge.playback.shaped import open_shaped_playback
from fabulexa_forge.reader.emit import open_emit

Config = dict[str, object]
Refuse = Callable[[Path, Config], list[str]]
"""`refuse`: a config that must be refused, for its message's lines."""

_FORMATS = (
    "timestamp, date, time, timestamptz, epoch_seconds, epoch_milliseconds,"
    " epoch_microseconds, nanoseconds_from_start"
)
_NAME_ONE = (
    f"Name one of {_FORMATS} (nanoseconds_from_start is that count, from the start"
    " of the data)."
)
_REBASE = "add rebase: {base_date: <YYYY-MM-DD>, timezone: <zone>}"
_QUEUE: Config = {"kind": "engine__queue", "property": "waiters"}
_INVOICE: Config = {"grain": "records", "kind": "invoice"}
_WAITS: Config = {"grain": "membership", **_QUEUE}
_DUE_HISTORY: Config = {
    "grain": "history_point",
    "kind": "invoice",
    "property": "due_on",
}


@pytest.fixture(scope="module")
def marked(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The marked twin."""
    return write_marked_times_emit(tmp_path_factory.mktemp("formats") / "marked")


@pytest.fixture(scope="module")
def unmarked(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The unmarked twin."""
    return write_marked_times_emit(
        tmp_path_factory.mktemp("formats") / "unmarked", marked=False
    )


@pytest.fixture(scope="module")
def undated(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The marked twin over an emit that names no start date."""
    emit = write_marked_times_emit(tmp_path_factory.mktemp("formats") / "undated")
    sidecar = json.loads((emit / "base.json").read_text(encoding="utf-8"))
    del sidecar["runtime"]
    (emit / "base.json").write_text(json.dumps(sidecar), encoding="utf-8")
    return emit


def _issued(emit: Path, dest: Path, nanoseconds: int) -> Path:
    """A copy of `emit` whose one invoice was issued at `nanoseconds`."""
    shutil.copytree(emit, dest)
    with duckdb.connect(str(dest / "run.duckdb")) as conn:
        conn.execute("UPDATE records__invoice SET prop__issued_on = ?", [nanoseconds])
    return dest


def _instant(form: str) -> dict[str, str]:
    """A payload date's election."""
    return {"instant": form}


def _source(tables: list[Config], events: Config | None = None) -> Config:
    """A source config over `tables`, with a log when `events` is given."""
    section: Config = {"tables": tables}
    if events is not None:
        section["events"] = events
    return {"title": "T", "mode": "source", "source": section}


def _warehouse(grain: Config, columns: list[Config], **table: object) -> Config:
    """A dimensional config of one table `facts`, its key `id`."""
    decl: Config = {
        "name": "facts",
        "role": "fact",
        "source": grain,
        "key": ["id"],
        "columns": [{"name": "id", "from": "record_id"}, *columns],
        **table,
    }
    return {"title": "T", "mode": "dimensional", "dimensional": {"tables": [decl]}}


def _streams(*streams: Config) -> Config:
    """A stream config of kind streams."""
    return {"content": "state-changes", "streams": list(streams)}


def _run(emit: Path, config: Config, tmp_path: Path) -> tuple[int, Path]:
    """Export `config` as CSV, or stream it to a file; (exit code, the directory)."""
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    out = tmp_path / "out"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    verb = (
        ["stream", "--fmt", "jsonl", "--sink", "file", "--out", str(out), "--fast"]
        if "streams" in config
        else ["export", "--fmt", "csv"]
    )
    args = [str(emit), str(path)] + ([] if "streams" in config else [str(out)])
    return main([*verb, *args]), out


def _export(emit: Path, config: Config, tmp_path: Path) -> Path:
    """`_run`, which must succeed; the output directory."""
    code, out = _run(emit, config, tmp_path)
    assert code == 0
    return out


def _cells(out: Path, table: str, column: str) -> list[str]:
    """One column of an exported CSV table."""
    with (out / f"{table}.csv").open(encoding="utf-8", newline="") as handle:
        return [row[column] for row in csv.DictReader(handle)]


def _first_after(out: Path, stream: str) -> dict[str, object]:
    """The first event's after-image in a streamed file."""
    line = (out / f"{stream}.jsonl").read_text(encoding="utf-8").splitlines()[0]
    after = json.loads(line)["after"]
    assert isinstance(after, dict)
    return after


def _issued_everywhere(
    emit: Path, form: str, rebase: Config, tmp_path: Path
) -> dict[str, object]:
    """The invoice's `issued_on` under one format, in every place that ships it."""
    render = {"prop__issued_on": _instant(form)}
    columns = ["prop__issued_on"]
    table: Config = {"name": "bills", "kind": "invoice", "columns": columns}
    log: Config = {
        "name": "log",
        "sources": [{"kind": "invoice", "only": ["issued_on"]}],
    }
    timestamp = {"source": "prop__issued_on", "as": form}
    column: Config = {"name": "issued_on", "derived": {"timestamp": timestamp}}
    looked_up: Config = {
        "name": "issued_on",
        "lookup": {"property": "issued_on", "as": form},
    }
    stream: Config = {
        "name": "bills",
        "kind": "invoice",
        "properties": ["issued_on"],
        "render": {"issued_on": _instant(form)},
    }
    base = {"render": [{"table": "records__invoice", "render": render}]}

    def ship(config: Config) -> Path:
        return _export(emit, {**config, "rebase": rebase}, tmp_path)

    out = ship(_source([{**table, "render": render}], log))
    found: dict[str, object] = {
        "source": _cells(out, "bills", "issued_on")[0],
        "log": json.loads(_cells(out, "log", "changes")[0])["issued_on"][1],
    }
    out = ship({"title": "T", "mode": "base", "base": base})
    found["base"] = _cells(out, "invoice", "prop__issued_on")[0]
    out = ship(_warehouse(_INVOICE, [column]))
    found["warehouse"] = _cells(out, "facts", "issued_on")[0]
    out = ship(_warehouse(_DUE_HISTORY, [looked_up]))
    found["lookup"] = _cells(out, "facts", "issued_on")[0]
    found["stream"] = _first_after(ship(_streams(stream)), "bills")["issued_on"]
    return found


_FROM_1970: Config = {"base_date": "1970-01-01", "timezone": "UTC"}
_FROM_2024: Config = {"base_date": "2024-01-01", "timezone": "UTC"}


class TestNumbers:
    @pytest.mark.parametrize(
        ("nanoseconds", "rebase", "form", "number"),
        [
            (22 * DAY, _FROM_2024, "epoch_seconds", 1705968000),
            (22 * DAY + 1_999_999_999, _FROM_2024, "epoch_seconds", 1705968001),
            (
                22 * DAY + 1_999_999_999,
                _FROM_2024,
                "epoch_milliseconds",
                1705968001999,
            ),
            (
                22 * DAY + 1_999_999_999,
                _FROM_2024,
                "epoch_microseconds",
                1705968001999999,
            ),
            (-1, _FROM_1970, "epoch_seconds", -1),
            (-1, _FROM_1970, "epoch_microseconds", -1),
            (-500_000_000, _FROM_1970, "epoch_seconds", -1),
            (-500_000_000, _FROM_1970, "epoch_milliseconds", -500),
            (-1, _FROM_1970, "nanoseconds_from_start", -1),
            (22 * DAY + 1, _FROM_2024, "nanoseconds_from_start", 22 * DAY + 1),
        ],
    )
    def test_one_number_in_every_place(
        self,
        marked: Path,
        tmp_path: Path,
        nanoseconds: int,
        rebase: Config,
        form: str,
        number: int,
    ) -> None:
        """Rounded down to the unit, before 1970 and before the start too: text
        in a file and in the log's `changes`, a JSON integer on a stream."""
        emit = _issued(marked, tmp_path / "emit", nanoseconds)

        assert _issued_everywhere(emit, form, rebase, tmp_path) == {
            **dict.fromkeys(
                ("source", "log", "base", "warehouse", "lookup"), str(number)
            ),
            "stream": number,
        }

    def test_a_zone_moves_no_epoch_and_a_start_date_does(
        self, marked: Path, tmp_path: Path
    ) -> None:
        def seconds(rebase: Config) -> str:
            table: Config = {
                "name": "bills",
                "kind": "invoice",
                "columns": ["prop__due_on"],
                "render": {"prop__due_on": _instant("epoch_seconds")},
            }
            out = _export(marked, {**_source([table]), "rebase": rebase}, tmp_path)
            return _cells(out, "bills", "due_on")[0]

        assert seconds({"timezone": "Asia/Tokyo"}) == "1705968000"
        assert seconds(_FROM_1970) == str(22 * 86_400)

    def test_a_grain_cuts_epoch_time_and_not_the_raw_count(
        self, marked: Path, tmp_path: Path
    ) -> None:
        nanoseconds = 90 * 1_000_000_000
        emit = _issued(marked, tmp_path / "emit", nanoseconds)
        rebase: Config = {**_FROM_1970, "grain": "minute"}

        found = _issued_everywhere(emit, "epoch_seconds", rebase, tmp_path)
        assert set(map(str, found.values())) == {"60"}
        found = _issued_everywhere(emit, "nanoseconds_from_start", rebase, tmp_path)
        assert set(map(str, found.values())) == {str(nanoseconds)}

    def test_structural_times_take_them(self, marked: Path, tmp_path: Path) -> None:
        """A table's `created_at`, a log's `occurred_at`, a type-2 dimension's
        window and a stream's creation instant."""
        log: Config = {
            "name": "log",
            "sources": [{"kind": "invoice", "only": ["amount"]}],
            "render": {"event_sim_time": "epoch_seconds"},
        }
        table: Config = {
            "name": "bills",
            "kind": "invoice",
            "columns": ["created_sim_time"],
            "render": {"created_sim_time": "epoch_milliseconds"},
        }
        out = _export(marked, _source([table], log), tmp_path)
        assert _cells(out, "bills", "created_at") == ["1704153600000"]
        assert _cells(out, "log", "occurred_at")[0] == "1704153600"
        readme = (out / "source-readme.md").read_text(encoding="utf-8")
        assert "in whole milliseconds since 1970-01-01 00:00 UTC, rounded down" in (
            next(line for line in readme.splitlines() if "`created_at`" in line)
        )
        assert "in whole seconds since 1970-01-01 00:00 UTC, rounded down" in (
            next(line for line in readme.splitlines() if "`occurred_at` (" in line)
        )

        window = {"scd_window": {"bound": "valid_from", "as": "epoch_seconds"}}
        renews = {"timestamp": {"source": "prop__renews_on", "as": "date"}}
        config = _warehouse(
            {"grain": "records", "kind": "plan"},
            [
                {"name": "valid_from", "derived": window},
                {"name": "renews_on", "derived": renews},
            ],
            role="dim",
            scd="type2",
            key=["id", "valid_from"],
        )
        out = _export(marked, config, tmp_path)
        assert _cells(out, "facts", "valid_from") == ["1704067200", "1704931200"]

        stream: Config = {
            "name": "bills",
            "kind": "invoice",
            "properties": [],
            "created_sim_time": "raised_at",
            "render": {"created_sim_time": "epoch_seconds"},
        }
        after = _first_after(_export(marked, _streams(stream), tmp_path), "bills")
        assert after["raised_at"] == 1704153600

    def test_a_debezium_schema_types_it_as_a_whole_number(
        self, marked: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        stream: Config = {
            "name": "bills",
            "kind": "invoice",
            "properties": ["due_on"],
            "render": {"due_on": _instant("epoch_milliseconds")},
        }
        config: Config = {
            **_streams(stream),
            "debezium": {
                "table_identity": "topic",
                "source": {
                    "connector": "postgresql",
                    "name": "shop",
                    "db": "shop",
                    "schema": "public",
                    "version": "2.5.0.Final",
                },
            },
        }
        path = tmp_path / "config.yaml"
        path.write_text(yaml.safe_dump(config), encoding="utf-8")
        capsys.readouterr()
        verb = ["stream", "--fmt", "debezium", "--sink", "stdout", "--fast"]
        assert main([*verb, str(marked), str(path)]) == 0

        event = json.loads(capsys.readouterr().out.splitlines()[0])
        after = next(f for f in event["schema"]["fields"] if f["field"] == "after")
        due_on = next(f for f in after["fields"] if f["field"] == "due_on")
        assert due_on["type"] == "int64"
        assert event["payload"]["after"]["due_on"] == 1705363200000


class TestRefusal:
    @pytest.fixture
    def refuse(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Refuse:
        """Run a config that must be refused before anything is written."""

        def _refuse(emit: Path, config: Config) -> list[str]:
            capsys.readouterr()
            code, out = _run(emit, config, tmp_path)
            assert code == 1
            assert list(out.iterdir()) == []
            err = capsys.readouterr().err
            return err[err.index("ERROR: ") :].removeprefix("ERROR: ").splitlines()

        return _refuse

    def test_every_table_and_the_log_at_once(
        self, marked: Path, refuse: Refuse
    ) -> None:
        """One line per date, a property the log audits too named once; no line
        for a length or for `grace`, which the data does not mark."""
        config = _source(
            [
                {"name": "bills", "kind": "invoice"},
                {"name": "waits", "membership": _QUEUE},
            ],
            {
                "name": "log",
                "sources": [{"kind": "invoice"}, {"kind": "plan"}],
            },
        )
        assert refuse(marked, config) == [
            "5 dates have no format, and would ship as bare counts of nanoseconds."
            f" {_NAME_ONE}",
            "  table 'bills' column 'issued_on', in the changes entries of events"
            " 'log' too: add prop__issued_on: {instant: epoch_seconds} to the render"
            " of table 'bills'",
            "  table 'bills' column 'due_on', in the changes entries of events 'log'"
            " too: add prop__due_on: {instant: epoch_seconds} to the render of table"
            " 'bills'",
            "  table 'waits' column 'enqueued_at': add elem__enqueued_at: {instant:"
            " epoch_seconds} to the render of table 'waits'",
            "  events 'log' property 'opened_on': add opened_on: {instant:"
            " epoch_seconds} to the render of events source #2 (kind 'plan')",
            "  events 'log' property 'renews_on': add renews_on: {instant:"
            " epoch_seconds} to the render of events source #2 (kind 'plan')",
        ]

    def test_the_lines_followed_export(self, marked: Path, tmp_path: Path) -> None:
        """The settings the refusal above names are all it takes."""
        epoch = _instant("epoch_seconds")
        config = _source(
            [
                {
                    "name": "bills",
                    "kind": "invoice",
                    "render": {"prop__issued_on": epoch, "prop__due_on": epoch},
                },
                {
                    "name": "waits",
                    "membership": _QUEUE,
                    "render": {"elem__enqueued_at": epoch},
                },
            ],
            {
                "name": "log",
                "sources": [
                    {"kind": "invoice"},
                    {
                        "kind": "plan",
                        "render": {"opened_on": epoch, "renews_on": epoch},
                    },
                ],
            },
        )
        out = _export(marked, config, tmp_path)
        assert _cells(out, "waits", "enqueued_at") == ["1704240000"]

    def test_a_silent_table_is_told_the_format_beside_it(
        self, marked: Path, refuse: Refuse
    ) -> None:
        """A log takes one rendering per property, so the line names the one the
        other table has, and comes before the log's own refusal of the pair."""
        columns = ["prop__due_on"]
        dated: Config = {
            "name": "dated",
            "kind": "invoice",
            "columns": columns,
            "render": {"prop__due_on": _instant("date")},
        }
        renamed: Config = {
            "name": "dues",
            "kind": "invoice",
            "columns": columns,
            "rename": {"prop__due_on": "pay_by"},
        }
        log: Config = {
            "name": "log",
            "sources": [{"kind": "invoice", "only": ["due_on"]}],
        }
        assert refuse(marked, _source([dated, renamed], log)) == [
            "1 date has no format, and would ship as a bare count of nanoseconds."
            f" {_NAME_ONE}",
            "  table 'dues' column 'pay_by', in the changes entries of events 'log'"
            " too: add prop__due_on: {instant: date} to the render of table 'dues'",
        ]

    @pytest.mark.parametrize("beside", ["table", "source"])
    def test_a_silent_table_beside_another_election(
        self, marked: Path, tmp_path: Path, refuse: Refuse, beside: str
    ) -> None:
        """A date given as a number of days: no format in the line would agree
        with it in the log, so the line says to repeat it, and that exports."""
        days = {"duration": "days"}
        columns = ["prop__due_on"]
        silent: Config = {"name": "dues", "kind": "invoice", "columns": columns}
        counted: Config = {
            "name": "counted",
            "kind": "invoice",
            "columns": columns,
            "render": {"prop__due_on": days},
        }
        source: Config = {"kind": "invoice", "only": ["due_on"]}
        if beside == "source":
            source["render"] = {"due_on": days}
        tables = [counted, silent] if beside == "table" else [silent]
        log: Config = {"name": "log", "sources": [source]}
        assert refuse(marked, _source(tables, log))[1:] == [
            "  table 'dues' column 'due_on', in the changes entries of events 'log'"
            " too: give prop__due_on in the render of table 'dues' the entry it has"
            " elsewhere in this config, since a log takes one rendering per property"
        ]
        silent["render"] = {"prop__due_on": days}
        out = _export(marked, _source(tables, log), tmp_path)
        assert _cells(out, "dues", "due_on") == ["22"]

    def test_a_log_alone_names_a_membership_source(
        self, marked: Path, refuse: Refuse
    ) -> None:
        log: Config = {"name": "log", "sources": [{"membership": _QUEUE}]}
        assert refuse(marked, _source([], log))[1:] == [
            "  events 'log' property 'enqueued_at': add enqueued_at: {instant:"
            " epoch_seconds} to the render of events source #1 (kind"
            " 'engine__queue.waiters')"
        ]

    def test_a_warehouse(self, marked: Path, refuse: Refuse) -> None:
        """Every table of the config, whatever the column's mode."""

        def table(name: str, grain: Config, *columns: Config) -> Config:
            identity: Config = {"name": "id", "from": "record_id"}
            return {
                "name": name,
                "role": "fact",
                "source": grain,
                "key": ["id"],
                "columns": [identity, *columns],
            }

        tables = [
            table(
                "bills",
                _INVOICE,
                {"name": "issued_on", "from": "prop__issued_on"},
                {"name": "due_on", "correlation": "prop__due_on"},
                {"name": "terms", "from": "prop__terms"},
            ),
            table(
                "changes",
                _DUE_HISTORY,
                {"name": "due_on", "from": "value"},
                {"name": "issued_on", "lookup": {"property": "issued_on"}},
            ),
            table("waits", _WAITS, {"name": "since", "from": "elem__enqueued_at"}),
        ]
        config: Config = {
            "title": "T",
            "mode": "dimensional",
            "dimensional": {"tables": tables},
        }
        written = "write derived: {timestamp: {source: "
        assert refuse(marked, config)[1:] == [
            f"  table 'bills' column 'issued_on': {written}prop__issued_on}}}} in"
            " place of from: prop__issued_on",
            f"  table 'bills' column 'due_on': {written}prop__due_on}}}} in place of"
            " correlation: prop__due_on",
            f"  table 'changes' column 'due_on': {written}value}}}} in place of"
            " from: value",
            "  table 'changes' column 'issued_on': add as: timestamp to its lookup",
            f"  table 'waits' column 'since': {written}elem__enqueued_at}}}} in place"
            " of from: elem__enqueued_at",
        ]

    def test_a_history_of_an_unknown_kind_is_refused_as_before(
        self, marked: Path, refuse: Refuse
    ) -> None:
        """Looking for the marks leaves the compile's own refusal to speak."""
        grain: Config = {"grain": "history_point", "kind": "nosuch", "property": "x"}
        assert refuse(marked, _warehouse(grain, [{"name": "v", "from": "value"}])) == [
            "history value of 'x': source table 'records__nosuch' not found in sidecar"
        ]

    def test_every_stream_at_once(self, marked: Path, refuse: Refuse) -> None:
        config = _streams(
            {
                "name": "bills",
                "kind": "invoice",
                "properties": ["issued_on", "due_on", "terms"],
                "render": {"due_on": _instant("date")},
            },
            {"name": "plans", "kind": "plan", "properties": ["renews_on"]},
        )
        assert refuse(marked, config)[1:] == [
            "  stream 'bills' property 'issued_on': add issued_on: {instant:"
            " timestamp} to the render of stream 'bills'",
            "  stream 'plans' property 'renews_on': add renews_on: {instant:"
            " timestamp} to the render of stream 'plans'",
        ]
        waits: Config = {"name": "waits", "membership": _QUEUE}
        config = {
            "content": "membership-events",
            "streams": [{**waits, "fields": ["enqueued_at"]}],
        }
        assert refuse(marked, config)[1:] == [
            "  stream 'waits' field 'enqueued_at': add enqueued_at: {instant:"
            " timestamp} to the render of stream 'waits'"
        ]

    def test_base_asks_for_the_dates_its_config_names(
        self, marked: Path, tmp_path: Path, refuse: Refuse
    ) -> None:
        """A renamed or described one; the other tables' dates, and this one's
        when the config leaves it alone, ship as the raw layer holds them."""
        bare: Config = {"title": "T", "mode": "base"}
        out = _export(marked, bare, tmp_path)
        assert _cells(out, "invoice", "prop__due_on") == [str(22 * DAY)]

        invoice = "records__invoice"
        named: Config = {
            "table": invoice,
            "columns": {"prop__due_on": "due_on"},
            "descriptions": {"prop__issued_on": "The day it was sent."},
        }
        step = "to the render of records__invoice under base.render"
        assert refuse(marked, {**bare, "base": {"rename": [named]}})[1:] == [
            f"  table 'invoice' column 'prop__issued_on': add prop__issued_on:"
            f" {{instant: timestamp}} {step}",
            f"  table 'invoice' column 'due_on': add prop__due_on: {{instant:"
            f" timestamp}} {step}",
        ]
        other: Config = {"table": invoice, "columns": {"prop__amount": "amount"}}
        _export(marked, {**bare, "base": {"rename": [other]}}, tmp_path)

    def test_without_a_start_date(self, undated: Path, refuse: Refuse) -> None:
        """A missing format, a format that needs the date and a timestamp that
        would fall back to the raw integer each name `rebase`."""
        stream: Config = {"name": "b", "kind": "invoice", "properties": ["due_on"]}
        first = refuse(undated, _streams(stream))[0]
        assert first.endswith(
            " This data names no start date, which every format but"
            f" nanoseconds_from_start needs: {_REBASE} too."
        )

        elected = {**stream, "render": {"due_on": _instant("epoch_seconds")}}
        assert refuse(undated, _streams(elected)) == [
            "render key 'due_on' on stream 'b': temporal rendering requires a"
            " resolved anchor; this emit declares no runtime calendar and none was"
            f" supplied; {_REBASE}"
        ]

        timestamp = {"timestamp": {"source": "prop__due_on"}}
        column: Config = {"name": "due_on", "derived": timestamp}
        assert refuse(undated, _warehouse(_INVOICE, [column])) == [
            "a timestamp needs a start date, and this data names none:"
            f" {_REBASE}, or ship the count from the start of the data",
            "  table 'facts' column 'due_on': add as: nanoseconds_from_start to its"
            " timestamp",
        ]
        looked_up: Config = {
            "name": "issued_on",
            "lookup": {"property": "issued_on", "as": "epoch_seconds"},
        }
        assert refuse(undated, _warehouse(_DUE_HISTORY, [looked_up])) == [
            "column 'issued_on': temporal rendering 'epoch_seconds' requires a"
            " resolved anchor; this emit declares no runtime calendar and none was"
            f" supplied; {_REBASE}"
        ]

    def test_the_raw_count_needs_no_start_date(
        self, undated: Path, tmp_path: Path
    ) -> None:
        raw = "nanoseconds_from_start"
        stream: Config = {
            "name": "bills",
            "kind": "invoice",
            "properties": ["due_on"],
            "created_sim_time": "raised_at",
            "render": {"due_on": _instant(raw), "created_sim_time": raw},
        }
        after = _first_after(_export(undated, _streams(stream), tmp_path), "bills")
        assert after == {"record_id": "i1", "raised_at": DAY, "due_on": 15 * DAY}

        timestamp = {"timestamp": {"source": "prop__due_on", "as": raw}}
        column: Config = {"name": "due_on", "derived": timestamp}
        out = _export(undated, _warehouse(_INVOICE, [column]), tmp_path)
        assert _cells(out, "facts", "due_on") == [str(22 * DAY)]

        render = {"prop__due_on": _instant(raw)}
        base = {"render": [{"table": "records__invoice", "render": render}]}
        _export(undated, {"title": "T", "mode": "base", "base": base}, tmp_path)

    @pytest.mark.parametrize("mode", ["source", "dimensional"])
    def test_a_window_and_a_playback_head(
        self,
        marked: Path,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        mode: str,
    ) -> None:
        """Refused before a window is delivered, and as a head opens."""
        config = (
            _source([{"name": "bills", "kind": "invoice"}])
            if mode == "source"
            else _warehouse(_INVOICE, [{"name": "due_on", "from": "prop__due_on"}])
        )
        config["incremental"] = {"period": "day"}
        path = tmp_path / "config.yaml"
        path.write_text(yaml.safe_dump(config), encoding="utf-8")
        out = tmp_path / "out.duckdb"
        verb = ["export", "--fmt", "duckdb", "--next"]
        assert main([*verb, str(marked), str(path), str(out)]) == 1
        assert "no format" in capsys.readouterr().err
        assert not out.exists()

        del config["incremental"]
        with open_emit(marked) as emit, pytest.raises(InstantFormatMissing):
            open_shaped_playback(
                emit,
                ExportConfig.model_validate(config),
                resolve_effective_anchor(emit.sidecar.runtime(), None, None, None),
                discard_notice_sink,
            )

    def test_a_stream_head_refuses_and_seeks_in_the_format(self, marked: Path) -> None:
        """What loom reads: refused as it opens; a seek's snapshot carries the
        number its events do."""
        stream: Config = {
            "name": "bills",
            "kind": "invoice",
            "properties": ["due_on"],
        }
        elected = {**stream, "render": {"due_on": _instant("epoch_seconds")}}
        with open_emit(marked) as emit:
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            with pytest.raises(InstantFormatMissing):
                open_stream_playback(
                    emit,
                    StreamConfig.model_validate(_streams(stream)),
                    anchor,
                    discard_notice_sink,
                )
            head = open_stream_playback(
                emit,
                StreamConfig.model_validate(_streams(elected)),
                anchor,
                discard_notice_sink,
            )
            events = [*head.events(None, None), *head.seek(5 * DAY)]
        assert [(e.op, (e.after or {})["due_on"]) for e in events] == [
            ("c", 1705363200),
            ("u", 1705968000),
            ("r", 1705968000),
        ]

    def test_data_without_marks_is_asked_for_nothing(
        self, unmarked: Path, undated: Path, tmp_path: Path
    ) -> None:
        """The same silent configs, over the twin whose sidecar says nothing."""
        tables: list[Config] = [
            {"name": "bills", "kind": "invoice"},
            {"name": "waits", "membership": _QUEUE},
        ]
        log: Config = {"name": "log", "sources": [{"kind": "invoice"}]}
        out = _export(unmarked, _source(tables, log), tmp_path)
        assert _cells(out, "bills", "due_on") == [str(22 * DAY)]
        columns: list[Config] = [
            {"name": "due_on", "from": "value"},
            {"name": "issued_on", "lookup": {"property": "issued_on"}},
        ]
        _export(unmarked, _warehouse(_DUE_HISTORY, columns), tmp_path)
        stream: Config = {"name": "b", "kind": "invoice", "properties": ["due_on"]}
        _export(unmarked, _streams(stream), tmp_path)

        structural: Config = {
            "name": "created_at",
            "derived": {"timestamp": {"source": "created_sim_time"}},
        }
        out = _export(undated, _warehouse(_INVOICE, [structural]), tmp_path)
        assert _cells(out, "facts", "created_at") == [str(DAY)]


class TestWarehouseColumns:
    """The three columns that took no format before the rule asked for one."""

    def test_each_takes_a_format(self, marked: Path, tmp_path: Path) -> None:
        def derived(name: str, source: str, form: str) -> Config:
            spec = {"timestamp": {"source": source, "as": form}}
            return {"name": name, "derived": spec}

        looked_up: Config = {
            "name": "issued_on",
            "lookup": {"property": "issued_on", "as": "date"},
        }
        columns = [derived("due_on", "value", "date"), looked_up]
        out = _export(marked, _warehouse(_DUE_HISTORY, columns), tmp_path)
        assert _cells(out, "facts", "due_on") == ["2024-01-16", "2024-01-23"]
        assert _cells(out, "facts", "issued_on") == ["2024-01-02"] * 2

        columns = [derived("since", "elem__enqueued_at", "timestamp")]
        out = _export(marked, _warehouse(_WAITS, columns), tmp_path)
        assert _cells(out, "facts", "since") == ["2024-01-03 00:00:00"]

    def test_a_field_that_is_no_whole_number_is_refused(
        self, marked: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        spec = {"timestamp": {"source": "elem__on_acquired_rule"}}
        config = _warehouse(_WAITS, [{"name": "at", "derived": spec}])
        assert _run(marked, config, tmp_path)[0] == 1
        assert (
            "timestamp column 'at' on 'facts': instant rendering requires a BIGINT"
            " sim-time source (got VARCHAR)"
        ) in capsys.readouterr().err

    def test_a_damaged_value_is_null_and_counted(
        self, marked: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A corrupted copy whose property lost its column still dates the
        history's texts it can read, and says how many it cannot."""
        drop: Config = {
            "kind": "schema_drift",
            "target": {"table": "records__invoice"},
            "drop": ["prop__due_on"],
        }
        corrupted = run_corrupt(marked, [drop], tmp_path / "corrupted", 7)
        with duckdb.connect(str(corrupted / "run.duckdb")) as conn:
            conn.execute(
                "UPDATE history SET value = 'soon' WHERE property = 'due_on' AND"
                " sim_time = (SELECT min(sim_time) FROM history WHERE property ="
                " 'due_on')"
            )
        spec = {"timestamp": {"source": "value", "as": "epoch_seconds"}}
        config = _warehouse(_DUE_HISTORY, [{"name": "due_on", "derived": spec}])
        capsys.readouterr()
        out = _export(corrupted, config, tmp_path)

        assert _cells(out, "facts", "due_on") == ["", "1705968000"]
        assert (
            "table 'facts' column 'due_on': 1 reconstructed value(s) of"
            " invoice.due_on are not a BIGINT, so they render NULL"
        ) in capsys.readouterr().err


class TestCompanions:
    def _companions(self, out: Path) -> tuple[str, dict[str, dict[str, object]]]:
        """An export's README and its first table's manifest columns by name."""
        readme = (out / "source-readme.md").read_text(encoding="utf-8")
        manifest = json.loads((out / "source-manifest.json").read_text("utf-8"))
        return readme, {c["name"]: c for c in manifest["tables"][0]["columns"]}

    def test_an_epoch_column_says_what_it_counts_and_from_when(
        self, marked: Path, tmp_path: Path
    ) -> None:
        """Beside a raw count, whose sentence then speaks for itself alone."""
        table: Config = {
            "name": "bills",
            "kind": "invoice",
            "columns": ["prop__issued_on", "prop__due_on"],
            "render": {
                "prop__issued_on": _instant("nanoseconds_from_start"),
                "prop__due_on": _instant("epoch_seconds"),
            },
        }
        readme, columns = self._companions(_export(marked, _source([table]), tmp_path))
        assert (
            "- `due_on` (BIGINT): When it is due. [a moment, in whole seconds since"
            " 1970-01-01 00:00 UTC, rounded down]\n"
        ) in readme
        assert (
            "- `issued_on` (BIGINT): When it was raised. [a moment, in nanoseconds"
            " from the start of the data]\n"
        ) in readme
        assert (
            "A time given as a whole number counts nanoseconds from the start of the"
            " data, unless this file says that it counts from 1970."
        ) in readme
        due, issued = columns["due_on"], columns["issued_on"]
        assert (due["unit"], due["time"], due["since"]) == (
            "seconds",
            "instant",
            "1970-01-01T00:00:00Z",
        )
        assert (issued["unit"], issued["time"]) == ("ns", "instant")
        assert "since" not in issued

    def test_a_log_says_what_its_dates_count(
        self, marked: Path, tmp_path: Path
    ) -> None:
        """No column carries them, so the log's paragraph speaks for its entries."""
        render = {
            "due_on": _instant("epoch_seconds"),
            "issued_on": _instant("nanoseconds_from_start"),
        }
        source: Config = {
            "kind": "invoice",
            "only": ["due_on", "issued_on"],
            "render": render,
            "rename": {"due_on": "pay_by"},
        }
        table: Config = {
            "name": "bills",
            "kind": "invoice",
            "columns": ["created_sim_time"],
            "render": {"created_sim_time": "nanoseconds_from_start"},
        }
        log: Config = {"name": "log", "sources": [source]}
        out = _export(marked, _source([table], log), tmp_path)
        readme = (out / "source-readme.md").read_text(encoding="utf-8")
        assert (
            "Some dates in `log.changes` are whole numbers: `issued_on` of `invoice`"
            " counts nanoseconds from the start of the data; `pay_by` of `invoice`"
            " counts whole seconds since 1970-01-01 00:00 UTC, rounded down."
        ) in readme
        assert "unless this file says that it counts from 1970." in readme

    def test_a_lookup_without_a_format_stays_out_of_the_manifest(
        self, unmarked: Path, tmp_path: Path
    ) -> None:
        """The manifest embeds the config, which says nothing it did not."""
        looked_up: Config = {"name": "day", "lookup": {"property": "issued_on"}}
        out = _export(unmarked, _warehouse(_DUE_HISTORY, [looked_up]), tmp_path)
        (manifest,) = out.glob("*manifest.json")
        table = json.loads(manifest.read_text("utf-8"))["config"]["dimensional"]
        assert table["tables"][0]["columns"][1]["lookup"] == {
            "property": "issued_on",
            "to": None,
            "path": None,
        }

    def test_epoch_alone_is_no_count_from_the_start(
        self, unmarked: Path, tmp_path: Path
    ) -> None:
        """On a column the data does not mark, the author's word is enough."""
        table: Config = {
            "name": "bills",
            "kind": "invoice",
            "columns": ["prop__due_on"],
            "render": {"prop__due_on": _instant("epoch_milliseconds")},
        }
        readme, columns = self._companions(
            _export(unmarked, _source([table]), tmp_path)
        )
        assert "in whole milliseconds since 1970-01-01" in readme
        assert "from the start of the data" not in readme
        assert columns["due_on"]["unit"] == "milliseconds"
