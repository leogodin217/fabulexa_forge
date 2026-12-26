"""What a sidecar's `time` marks change (`instant` / `duration` on a `prop__` or
`elem__` column): the `init` proposals, the raw-instant notice, the README and
manifest of an export, and a corrupted copy, which keeps them.

Every test reads the marked-times world (`_support.marked_times_world`) through
the CLI. Its unmarked twin has the same rows and says nothing of its times:
over it each surface is what it is for an emit made before the attribute.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import duckdb
import pytest
import yaml
from _support.corrupt_runs import run_corrupt
from _support.marked_times_world import DAY, MARKS, write_marked_times_emit

from fabulexa_forge.cli import main

if TYPE_CHECKING:
    from pathlib import Path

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
        emit = write_marked_times_emit(tmp_path / "undated")
        sidecar = json.loads((emit / "base.json").read_text(encoding="utf-8"))
        del sidecar["runtime"]
        (emit / "base.json").write_text(json.dumps(sidecar), encoding="utf-8")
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


class TestNotice:
    def test_each_marked_instant_left_raw_is_named_with_its_setting(
        self, marked: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """An invoice's two dates and a waiter's; never a length."""
        _export_raw(marked, tmp_path)

        notices = [
            line
            for line in capsys.readouterr().err.splitlines()
            if "is an instant and no render elects it" in line
        ]
        assert [line.split("property ")[1].split(" is ")[0] for line in notices] == [
            "'issued_on'",
            "'due_on'",
            "'enqueued_at'",
        ]
        assert notices[1] == (
            "notice: events 'versions', events source #1 (kind 'invoice'): property"
            " 'due_on' is an instant and no render elects it, so its changes entries"
            " are raw nanoseconds since the tape began; add render: {prop__due_on:"
            " {instant: timestamp}} to table 'invoices'"
        )
        assert "(kind 'engine__queue.waiters')" in notices[2]
        assert notices[2].endswith(
            "add render: {elem__enqueued_at: {instant: timestamp}} to table 'waits'"
        )

    def test_an_emit_without_marks_draws_none(
        self, unmarked: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        _export_raw(unmarked, tmp_path)

        assert "notice:" not in capsys.readouterr().err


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
    assert "'due_on' is an instant" in err
    assert "'issued_on' is an instant" not in err
