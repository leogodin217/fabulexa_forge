"""What a sidecar's `time` marks change (`instant` / `duration` on a `prop__` or
`elem__` column): the `init` proposals, the raw-instant notice, the README and
manifest of an export, and a corrupted copy, which keeps them.

Every test reads the marked-times world (`_support.marked_times_world`) through
the CLI. Its unmarked twin has the same rows and says nothing of its times:
over it each surface is what it is for an emit made before the attribute.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import duckdb
import pytest
import yaml
from _support.corrupt_runs import run_corrupt
from _support.marked_times_world import DAY, MARKS, write_marked_times_emit

from fabulexa_forge.cli import main

Run = Callable[[Path, dict[str, object]], list[str]]
"""`TestNotice.run`: export or stream a config over an emit, for its notices."""

_MODES = ("source", "dimensional", "streaming")

_RAW_TABLES: list[dict[str, object]] = [
    {"name": "invoices", "kind": "invoice"},
    {"name": "plans", "kind": "plan"},
    {"name": "waits", "membership": {"kind": "engine__queue", "property": "waiters"}},
]
_RAW_LOG: dict[str, object] = {
    "name": "versions",
    "sources": [
        {"kind": "invoice"},
        {"membership": {"kind": "engine__queue", "property": "waiters"}},
    ],
}


@pytest.fixture(scope="module")
def marked(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The marked twin."""
    return write_marked_times_emit(tmp_path_factory.mktemp("marks") / "marked")


@pytest.fixture(scope="module")
def unmarked(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The unmarked twin."""
    return write_marked_times_emit(
        tmp_path_factory.mktemp("marks") / "unmarked", marked=False
    )


def _init(emit: Path, mode: str, out: Path) -> str:
    """The proposal `init --mode <mode>` writes for `emit`, also left at `out`."""
    assert main(["init", "--mode", mode, str(emit), str(out)]) == 0
    return out.read_text(encoding="utf-8")


def _export(emit: Path, config: Path, out: Path) -> Path:
    """Export `config` over `emit` to the DuckDB file `out`."""
    assert main(["export", "--fmt", "duckdb", str(emit), str(config), str(out)]) == 0
    return out


def _export_raw(emit: Path, tmp_path: Path) -> Path:
    """Export every table and a log with no rendering set; returns the directory
    that holds the companions."""
    config = tmp_path / "raw.yaml"
    source = {"tables": _RAW_TABLES, "events": _RAW_LOG}
    config.write_text(
        yaml.safe_dump({"title": "T", "mode": "source", "source": source}),
        encoding="utf-8",
    )
    out = tmp_path / "out"
    out.mkdir()
    assert main(["export", "--fmt", "csv", str(emit), str(config), str(out)]) == 0
    return out


def _rows(database: Path, query: str) -> list[tuple[object, ...]]:
    """A query's rows over an exported DuckDB file."""
    with duckdb.connect(str(database), read_only=True) as conn:
        return conn.execute(query).fetchall()


def _uncommented(text: str, unit: str) -> str:
    """The proposal with each offered length elected in `unit`; a dimensional
    stub's raw line, which the candidate takes the place of, is dropped."""
    lines: list[str] = []
    for line in text.splitlines():
        if "a length of time: choose" in line:
            if "in place of the line above" in line:
                lines.pop()
            line = line.replace("# ", "", 1).replace("minutes}", f"{unit}}}")
        lines.append(line)
    return "\n".join(lines) + "\n"


class TestInit:
    def test_source_elects_instants_and_offers_lengths(
        self, marked: Path, tmp_path: Path
    ) -> None:
        """A table's `render` elects each marked instant and offers each marked
        length commented; `grace`, unmarked, is not named."""
        text = _init(marked, "source", tmp_path / "source.yaml")

        tables = {t["name"]: t for t in yaml.safe_load(text)["source"]["tables"]}
        assert tables["invoice"]["render"] == {
            "prop__issued_on": {"instant": "timestamp"},
            "prop__due_on": {"instant": "timestamp"},
        }
        assert tables["plan"]["render"] == {
            "prop__opened_on": {"instant": "timestamp"},
            "prop__renews_on": {"instant": "timestamp"},
        }
        assert "render" not in tables["queue"]
        assert "\n        # prop__terms: {duration: minutes}  # a length" in text
        assert "\n        # prop__notice: {duration: minutes}  # a length" in text
        assert "grace" not in text
        assert (
            "    #   render:\n"
            "    #     elem__enqueued_at: {instant: timestamp}\n"
            "    #     # elem__acquired_delay: {duration: minutes}  # a length"
        ) in text

    @pytest.mark.parametrize("mode", _MODES)
    def test_an_emit_without_marks_gets_neither(
        self, unmarked: Path, tmp_path: Path, mode: str
    ) -> None:
        """`unit: ns` alone proposes nothing: it says neither."""
        text = _init(unmarked, mode, tmp_path / "config.yaml")

        assert "duration" not in text
        assert "render:" not in text.replace("a source's render:", "")
        assert "derived: {timestamp" not in text

    def test_unedited_tables_show_dates_and_raw_lengths(
        self, marked: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The source and the dimensional proposal export unedited, with no
        raw-instant notice: the due date is a time, the terms nanoseconds."""
        for mode, table in (("source", "invoice"), ("dimensional", "fact_invoice")):
            config = tmp_path / f"{mode}.yaml"
            _init(marked, mode, config)
            out = _export(marked, config, tmp_path / f"{mode}.duckdb")

            assert _rows(
                out,
                f"SELECT due_on::VARCHAR, typeof(due_on), terms FROM {table}",
            ) == [("2024-01-23 00:00:00", "TIMESTAMP", 14 * DAY)]
        assert "notice:" not in capsys.readouterr().err

    def test_a_dimension_with_history_dates_each_version(
        self, marked: Path, tmp_path: Path
    ) -> None:
        """A tracked instant is rendered per version on a type-2 stub."""
        config = tmp_path / "dimensional.yaml"
        _init(marked, "dimensional", config)
        out = _export(marked, config, tmp_path / "out.duckdb")

        assert _rows(
            out, "SELECT renews_on::VARCHAR FROM dim_plan ORDER BY valid_from"
        ) == [("2024-01-31 00:00:00",), ("2024-03-01 00:00:00",)]

    @pytest.mark.parametrize(
        ("mode", "tables"),
        [
            ("source", ("invoice", "plan")),
            ("dimensional", ("fact_invoice", "dim_plan")),
        ],
    )
    def test_an_offered_length_uncommented_renders_in_its_unit(
        self, marked: Path, tmp_path: Path, mode: str, tables: tuple[str, str]
    ) -> None:
        config = tmp_path / "config.yaml"
        text = _uncommented(_init(marked, mode, config), "days")
        config.write_text(text, encoding="utf-8")
        out = _export(marked, config, tmp_path / "out.duckdb")

        invoices, plans = tables
        assert _rows(out, f"SELECT DISTINCT terms FROM {invoices}") == [(14,)]
        assert _rows(out, f"SELECT DISTINCT notice FROM {plans}") == [(14,)]

    def test_a_stream_sends_dates(
        self, marked: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        config = tmp_path / "stream.yaml"
        _init(marked, "streaming", config)
        capsys.readouterr()

        assert _stream(marked, config) == 0

        after = _last_after(capsys.readouterr().out, "invoice")
        assert after["due_on"] == "2024-01-23T00:00:00"
        assert after["terms"] == 14 * DAY

    def test_a_stream_of_an_undated_emit_stays_runnable(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """With no start date an elected instant would refuse the stream, so it
        is offered commented, naming what it needs."""
        emit = _undated(tmp_path / "undated")
        config = tmp_path / "stream.yaml"
        text = _init(emit, "streaming", config)
        capsys.readouterr()

        assert (
            "      # render:\n"
            "        # issued_on: {instant: timestamp}  # a moment: needs `rebase:`"
        ) in text
        assert _stream(emit, config) == 0
        after = _last_after(capsys.readouterr().out, "invoice")
        assert after["due_on"] == 22 * DAY


def _stream(emit: Path, config: Path) -> int:
    """Stream `config` over `emit` to stdout as JSONL; the exit code."""
    return main(
        ["stream", "--fmt", "jsonl", "--sink", "stdout", "--fast"]
        + [str(emit), str(config)]
    )


def _last_after(output: str, entity: str) -> dict[str, object]:
    """The last after-image of `entity` in a JSONL stream."""
    events = [json.loads(line) for line in output.splitlines() if line.startswith("{")]
    after = [event for event in events if event["entity"] == entity][-1]["after"]
    assert isinstance(after, dict)
    return after


_RAW = "so it ships as raw nanoseconds since the tape began"
_TIMESTAMP = {"instant": "timestamp"}
_QUEUE = {"kind": "engine__queue", "property": "waiters"}


def _undated(dest: Path) -> Path:
    """The marked twin over an emit that names no start date."""
    emit = write_marked_times_emit(dest)
    sidecar = json.loads((emit / "base.json").read_text(encoding="utf-8"))
    del sidecar["runtime"]
    (emit / "base.json").write_text(json.dumps(sidecar), encoding="utf-8")
    return emit


def _instant_notices(err: str) -> list[str]:
    """The raw-instant notice lines of a run's stderr, `notice: ` cut."""
    return [
        line.removeprefix("notice: ")
        for line in err.splitlines()
        if _RAW in line or "its changes entries are raw nanoseconds" in line
    ]


def _source(tables: list[dict[str, object]], **events: object) -> dict[str, object]:
    """A source config over `tables`, with a log when `events` is given."""
    section: dict[str, object] = {"tables": tables, **events}
    return {"title": "T", "mode": "source", "source": section}


def _warehouse(
    grain: dict[str, object], columns: list[dict[str, object]], **table: object
) -> dict[str, object]:
    """A dimensional config of one table `facts`, its key `id`."""
    decl: dict[str, object] = {
        "name": "facts",
        "role": "fact",
        "source": grain,
        "key": ["id"],
        "columns": [{"name": "id", "from": "record_id"}, *columns],
        **table,
    }
    return {
        "title": "T",
        "mode": "dimensional",
        "dimensional": {"tables": [decl]},
    }


class TestNotice:
    @pytest.fixture
    def run(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Run:
        """Export or stream a config over an emit; its raw-instant notices."""

        def _run(emit: Path, config: dict[str, object]) -> list[str]:
            path = tmp_path / "config.yaml"
            path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
            capsys.readouterr()
            if "streams" in config:
                assert _stream(emit, path) == 0
            else:
                out = tmp_path / "out.duckdb"
                out.unlink(missing_ok=True)
                _export(emit, path, out)
            return _instant_notices(capsys.readouterr().err)

        return _run

    def test_one_line_for_a_table_and_the_log(
        self, marked: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Every marked instant once, never a length or the unmarked `grace`;
        a property of the log says so, one the log does not audit does not."""
        _export_raw(marked, tmp_path)

        notices = _instant_notices(capsys.readouterr().err)
        assert [line.split(" is an instant")[0] for line in notices] == [
            "table 'invoices' column 'issued_on': prop__issued_on",
            "table 'invoices' column 'due_on': prop__due_on",
            "table 'plans' column 'opened_on': prop__opened_on",
            "table 'plans' column 'renews_on': prop__renews_on",
            "table 'waits' column 'enqueued_at': elem__enqueued_at",
        ]
        assert notices[1] == (
            "table 'invoices' column 'due_on': prop__due_on is an instant and no"
            f" render elects it, {_RAW}, in the changes entries of events"
            " 'versions' too; add render: {prop__due_on: {instant: timestamp}} to"
            " table 'invoices'"
        )
        assert "changes entries" not in notices[2]
        assert notices[4].endswith(
            "in the changes entries of events 'versions' too; add render:"
            " {elem__enqueued_at: {instant: timestamp}} to table 'waits'"
        )

    def test_a_log_alone_names_the_source(self, marked: Path, run: Run) -> None:
        """No table publishes the property: the log's own line."""
        notices = run(marked, _source([_RAW_TABLES[1]], events=_RAW_LOG))

        assert (
            "events 'versions', events source #1 (kind 'invoice'): property"
            " 'due_on' is an instant and no render elects it, so its changes"
            " entries are raw nanoseconds since the tape began; add render:"
            " {due_on: {instant: timestamp}} to the source"
        ) in notices

    def test_two_tables_of_a_kind_share_a_line(self, marked: Path, run: Run) -> None:
        """The column is named as the author renamed it, and a table that
        renders the instant is not named."""
        columns = ["prop__due_on"]
        tables: list[dict[str, object]] = [
            {"name": "bills", "kind": "invoice", "columns": columns},
            {
                "name": "dues",
                "kind": "invoice",
                "columns": columns,
                "rename": {"prop__due_on": "pay_by"},
            },
            {
                "name": "dated",
                "kind": "invoice",
                "columns": columns,
                "render": {"prop__due_on": _TIMESTAMP},
            },
        ]

        assert run(marked, _source(tables)) == [
            "table 'bills' column 'due_on' and table 'dues' column 'pay_by':"
            f" prop__due_on is an instant and no render elects it, {_RAW}; add"
            " render: {prop__due_on: {instant: timestamp}} to table 'bills' and"
            " 'dues'"
        ]

    def test_the_named_setting_silences_table_and_log(
        self, marked: Path, run: Run
    ) -> None:
        table = {
            **_RAW_TABLES[0],
            "render": {"prop__issued_on": _TIMESTAMP, "prop__due_on": _TIMESTAMP},
        }
        log: dict[str, object] = {"name": "log", "sources": [{"kind": "invoice"}]}
        assert run(marked, _source([table], events=log)) == []

    @pytest.mark.parametrize("mode", ["source", "dimensional"])
    def test_a_window_says_it_once(
        self,
        marked: Path,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        mode: str,
    ) -> None:
        """A window compiles the config at both of its ends."""
        config = (
            _source([_RAW_TABLES[0]])
            if mode == "source"
            else _warehouse(
                {"grain": "records", "kind": "invoice"},
                [
                    {"name": "issued_on", "from": "prop__issued_on"},
                    {"name": "due_on", "from": "prop__due_on"},
                ],
            )
        )
        path = tmp_path / "config.yaml"
        path.write_text(
            yaml.safe_dump({**config, "incremental": {"period": "day"}}),
            encoding="utf-8",
        )
        out = str(tmp_path / "out.duckdb")
        assert (
            main(["export", "--fmt", "duckdb", "--next", str(marked), str(path), out])
            == 0
        )

        notices = _instant_notices(capsys.readouterr().err)
        assert [line.split("'")[3] for line in notices] == ["issued_on", "due_on"]

    @pytest.mark.parametrize("mode", ["from", "correlation"])
    def test_a_warehouse_column_names_its_rendering(
        self, marked: Path, run: Run, mode: str
    ) -> None:
        grain: dict[str, object] = {"grain": "records", "kind": "invoice"}
        raw = _warehouse(
            grain,
            [
                {"name": "payable_by", mode: "prop__due_on"},
                {"name": "terms", "from": "prop__terms"},
            ],
        )
        assert run(marked, raw) == [
            "table 'facts' column 'payable_by': prop__due_on is an instant and no"
            f" rendering elects it, {_RAW}; write derived: {{timestamp: {{source:"
            f" prop__due_on}}}} in place of {mode}: prop__due_on"
        ]
        rendered = {"timestamp": {"source": "prop__due_on"}}
        column: dict[str, object] = {"name": "payable_by", "derived": rendered}
        assert run(marked, _warehouse(grain, [column])) == []

    @pytest.mark.parametrize(
        ("column", "source"),
        [
            ({"from": "value"}, "prop__due_on"),
            ({"lookup": {"property": "issued_on"}}, "prop__issued_on"),
        ],
    )
    def test_a_column_no_rendering_takes_names_the_table_that_shows_it(
        self, marked: Path, run: Run, column: dict[str, object], source: str
    ) -> None:
        """A history grain's `value` and a looked-up property."""
        grain: dict[str, object] = {
            "grain": "history_point",
            "kind": "invoice",
            "property": "due_on",
        }
        assert run(marked, _warehouse(grain, [{"name": "shown", **column}])) == [
            f"table 'facts' column 'shown': {source} is an instant and no"
            f" rendering elects it, {_RAW}; leave it out here, where no rendering"
            " takes it, and show it in a table at grain records of kind 'invoice',"
            f" with derived: {{timestamp: {{source: {source}}}}}"
        ]

    def test_a_history_of_an_unknown_kind_is_refused_as_before(
        self, marked: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Looking for the mark leaves the compile's own refusal to speak."""
        grain: dict[str, object] = {
            "grain": "history_point",
            "kind": "nosuch",
            "property": "x",
        }
        path = tmp_path / "config.yaml"
        path.write_text(
            yaml.safe_dump(_warehouse(grain, [{"name": "v", "from": "value"}])),
            encoding="utf-8",
        )
        out = str(tmp_path / "out.duckdb")
        assert main(["export", "--fmt", "duckdb", str(marked), str(path), out]) == 1
        assert (
            "history value of 'x': source table 'records__nosuch' not found in sidecar"
        ) in capsys.readouterr().err

    def test_a_warehouse_membership_field_names_the_source_mode(
        self, marked: Path, run: Run
    ) -> None:
        grain: dict[str, object] = {"grain": "membership", **_QUEUE}
        columns: list[dict[str, object]] = [
            {"name": "enqueued_at", "from": "elem__enqueued_at"},
            {"name": "delay", "from": "elem__acquired_delay"},
        ]
        assert run(marked, _warehouse(grain, columns)) == [
            "table 'facts' column 'enqueued_at': elem__enqueued_at is an instant"
            f" and no rendering elects it, {_RAW}; leave it out here, since a"
            " warehouse renders no field of a membership; a source table of"
            " engine__queue.waiters does, with render: {elem__enqueued_at:"
            " {instant: timestamp}}"
        ]

    def test_a_stream_names_its_property_and_field(
        self, marked: Path, run: Run
    ) -> None:
        """Once each, though a stream resolves its config twice; `due_on` is
        rendered and `terms` a length."""
        kinds: dict[str, object] = {
            "content": "state-changes",
            "streams": [
                {
                    "name": "bills",
                    "kind": "invoice",
                    "properties": ["issued_on", "due_on", "terms"],
                    "render": {"due_on": _TIMESTAMP},
                }
            ],
        }
        assert run(marked, kinds) == [
            "stream 'bills': property 'issued_on' is an instant and no render"
            f" elects it, {_RAW}; add render: {{issued_on: {{instant: timestamp}}}}"
            " to the stream"
        ]
        waits: dict[str, object] = {
            "content": "membership-events",
            "streams": [
                {"name": "waits", "membership": _QUEUE, "fields": ["enqueued_at"]}
            ],
        }
        assert run(marked, waits) == [
            "stream 'waits': field 'enqueued_at' is an instant and no render"
            f" elects it, {_RAW}; add render: {{enqueued_at: {{instant:"
            " timestamp}} to the stream"
        ]

    def test_without_a_start_date_the_notice_names_rebase(
        self, tmp_path: Path, run: Run
    ) -> None:
        """An unrendered column needs both settings, a rendered one the start
        date alone; with both there is none."""
        emit = _undated(tmp_path / "undated")
        rebase = "add rebase: {base_date: <YYYY-MM-DD>, timezone: <zone>}"
        config = _warehouse(
            {"grain": "records", "kind": "invoice"},
            [
                {"name": "issued_on", "from": "prop__issued_on"},
                {
                    "name": "due_on",
                    "derived": {"timestamp": {"source": "prop__due_on"}},
                },
            ],
        )
        assert run(emit, config) == [
            "table 'facts' column 'issued_on': prop__issued_on is an instant and no"
            f" rendering elects it and this data names no start date, {_RAW};"
            f" {rebase} and write derived: {{timestamp: {{source:"
            " prop__issued_on}} in place of from: prop__issued_on",
            "table 'facts' column 'due_on': prop__due_on is an instant and this"
            f" data names no start date, {_RAW}; {rebase}",
        ]
        dated = {**config, "rebase": {"base_date": "2024-01-01", "timezone": "UTC"}}
        assert [line.split("'")[3] for line in run(emit, dated)] == ["issued_on"]

        stream: dict[str, object] = {
            "content": "state-changes",
            "streams": [{"name": "bills", "kind": "invoice", "properties": ["due_on"]}],
        }
        assert run(emit, stream) == [
            "stream 'bills': property 'due_on' is an instant and no render elects"
            f" it and this data names no start date, {_RAW}; {rebase} and add"
            " render: {due_on: {instant: timestamp}} to the stream"
        ]

    def test_base_sends_none(self, marked: Path, run: Run) -> None:
        """Base ships the raw layer on purpose; its README words the column."""
        assert run(marked, {"title": "T", "mode": "base"}) == []

    def test_an_emit_without_marks_draws_none(
        self,
        unmarked: Path,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        run: Run,
    ) -> None:
        """The same raw columns in every mode, unmarked."""
        _export_raw(unmarked, tmp_path)
        assert "notice:" not in capsys.readouterr().err

        column: dict[str, object] = {"name": "due_on", "from": "prop__due_on"}
        grain: dict[str, object] = {"grain": "records", "kind": "invoice"}
        assert run(unmarked, _warehouse(grain, [column])) == []
        stream: dict[str, object] = {"name": "b", "kind": "invoice"}
        stream["properties"] = ["due_on"]
        streams = {"content": "state-changes", "streams": [stream]}
        assert run(unmarked, streams) == []


_CHANGED_AT: dict[str, object] = {
    "name": "changed_at",
    "derived": {"timestamp": {"source": "sim_time"}},
}


class TestCompanions:
    def test_the_readme_says_what_the_nanoseconds_measure(
        self, marked: Path, tmp_path: Path
    ) -> None:
        """A moment, a length of time, and `[ns]` where the data does not say."""
        out = _export_raw(marked, tmp_path)
        readme = (out / "source-readme.md").read_text(encoding="utf-8")

        assert (
            "- `due_on` (BIGINT): When it is due."
            " [a moment, in nanoseconds from the start of the data]\n"
        ) in readme
        assert (
            "- `terms` (BIGINT): How long there is to pay."
            " [a length of time, in nanoseconds]\n"
        ) in readme
        assert "- `grace` (BIGINT): The grace of the plan. [ns]\n" in readme
        assert "counts nanoseconds from the start of the data." in readme

    @pytest.mark.parametrize("grain", ["history_point", "history_interval"])
    @pytest.mark.parametrize(
        ("prop", "line"),
        [
            ("due_on", "[a moment, in nanoseconds from the start of the data]"),
            ("renews_on", "[a moment, in nanoseconds from the start of the data]"),
            ("notice", "[a length of time, in nanoseconds]"),
        ],
    )
    def test_a_history_value_says_what_its_property_measures(
        self,
        marked: Path,
        unmarked: Path,
        tmp_path: Path,
        grain: str,
        prop: str,
        line: str,
    ) -> None:
        """A history grain's raw `value`: the column's line and, for a moment,
        the closing note, though `history.value` itself carries no mark. The
        table's one other time is rendered, so nothing else calls for the note."""
        kind = "invoice" if prop == "due_on" else "plan"
        source: dict[str, object] = {"grain": grain, "kind": kind, "property": prop}
        columns = [_CHANGED_AT, {"name": "was", "from": "value"}]
        config = tmp_path / "config.yaml"
        config.write_text(
            yaml.safe_dump(_warehouse(source, columns, key=["id", "changed_at"])),
            encoding="utf-8",
        )
        readmes = {}
        for name, emit in (("marked", marked), ("unmarked", unmarked)):
            (tmp_path / name).mkdir()
            _export(emit, config, tmp_path / name / "out.duckdb")
            (readme,) = (tmp_path / name).glob("*readme.md")
            readmes[name] = readme.read_text(encoding="utf-8")

        note = "counts nanoseconds from the start of the data."
        assert (
            f"- `was` (BIGINT): The value that took effect. {line}\n"
            in (readmes["marked"])
        )
        assert (note in readmes["marked"]) == ("moment" in line)
        assert "- `was` (BIGINT): The value that took effect.\n" in readmes["unmarked"]
        assert note not in readmes["unmarked"]

    def test_a_history_value_of_a_dropped_property_measures_nothing(
        self, marked: Path, tmp_path: Path
    ) -> None:
        """A corrupt run took the property's column, and its mark with it."""
        corrupt = tmp_path / "corrupt.yaml"
        corrupt.write_text(
            "seed: 1\noperations:\n  - kind: schema_drift\n"
            "    target: {table: records__invoice}\n    drop: [prop__due_on]\n",
            encoding="utf-8",
        )
        broken = tmp_path / "broken"
        argv = ["--config", str(corrupt), "--out", str(broken)]
        assert main(["corrupt", str(marked), *argv]) == 0

        config = tmp_path / "config.yaml"
        source = {"grain": "history_point", "kind": "invoice", "property": "due_on"}
        columns = [_CHANGED_AT, {"name": "was", "from": "value"}]
        table = _warehouse(source, columns, key=["id", "changed_at"])
        config.write_text(yaml.safe_dump(table), encoding="utf-8")
        _export(broken, config, tmp_path / "out.duckdb")
        (readme,) = tmp_path.glob("*readme.md")
        assert "- `was` (VARCHAR): The value that took effect.\n" in (
            readme.read_text(encoding="utf-8")
        )

    def test_a_rendered_time_loses_the_mark_with_the_unit(
        self, marked: Path, tmp_path: Path
    ) -> None:
        """The proposal with its lengths in days: neither file says nanoseconds
        of a column that no longer holds them."""
        config = tmp_path / "source.yaml"
        text = _uncommented(_init(marked, "source", config), "days")
        config.write_text(text, encoding="utf-8")
        _export(marked, config, tmp_path / "out.duckdb")

        readme = (tmp_path / "out-source-readme.md").read_text(encoding="utf-8")
        assert "- `due_on` (TIMESTAMP): When it is due.\n" in readme
        assert "- `terms` (BIGINT): How long there is to pay. [days]\n" in readme
        assert '"time"' not in (tmp_path / "out-source-manifest.json").read_text(
            "utf-8"
        )

    def test_the_manifest_has_the_mark_only_where_one_is(
        self, marked: Path, unmarked: Path, tmp_path: Path
    ) -> None:
        """The twins' data files are equal byte for byte, and so are their
        manifests but for the marks and the sidecar's digest."""
        outs = {}
        for name, emit in (("marked", marked), ("unmarked", unmarked)):
            (tmp_path / name).mkdir()
            outs[name] = _export_raw(emit, tmp_path / name)
        data = sorted(path.name for path in outs["marked"].glob("*.csv"))
        assert data == ["invoices.csv", "plans.csv", "versions.csv", "waits.csv"]
        for name in data:
            twins = [(out / name).read_bytes() for out in outs.values()]
            assert twins[0] == twins[1], name

        manifests = {
            name: json.loads((out / "source-manifest.json").read_text("utf-8"))
            for name, out in outs.items()
        }
        found = {
            (table["name"], column["name"]): column.pop("time")
            for table in manifests["marked"]["tables"]
            for column in table["columns"]
            if "time" in column
        }
        output = {
            "records__invoice": "invoices",
            "records__plan": "plans",
            "membership__engine__queue__waiters": "waits",
        }
        assert found == {
            (output[table], column.split("__", 1)[1]): mark
            for (table, column), mark in MARKS.items()
        }
        for manifest in manifests.values():
            del manifest["emit"]["sidecar_sha256"]
        assert manifests["marked"] == manifests["unmarked"]


def test_a_corrupted_copy_keeps_the_marks(
    marked: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Under a new name and under a new type too. The retyped instant takes no
    `instant` rendering, so neither `init` nor the notice proposes one, and the
    proposal exports unedited."""
    drift = {
        "kind": "schema_drift",
        "target": {"table": "records__invoice"},
        "rename_to": {"prop__terms": "prop__days_to_pay"},
        "retype_to": {"prop__issued_on": "DOUBLE"},
    }
    corrupted = run_corrupt(marked, [drift], tmp_path / "corrupted", 7)

    sidecar = json.loads((corrupted / "base.json").read_text(encoding="utf-8"))
    kept = {
        (table["name"], column["name"]): column["time"]
        for table in sidecar["tables"]
        for column in table["columns"]
        if "time" in column
    }
    expected = dict(MARKS)
    expected["records__invoice", "prop__days_to_pay"] = expected.pop(
        ("records__invoice", "prop__terms")
    )
    assert kept == expected

    config = tmp_path / "source.yaml"
    text = _init(corrupted, "source", config)
    assert "issued_on" not in text
    assert "# prop__days_to_pay: {duration: minutes}" in text
    _export(corrupted, config, tmp_path / "out.duckdb")
    capsys.readouterr()
    _export_raw(corrupted, tmp_path)
    err = capsys.readouterr().err
    assert "prop__due_on is an instant" in err
    assert "issued_on is an instant" not in err
