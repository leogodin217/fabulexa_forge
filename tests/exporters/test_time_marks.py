"""What a sidecar's `time` marks change (`instant` / `duration` on a `prop__` or
`elem__` column): the `init` proposals, the README and manifest of an export, and
a corrupted copy, which keeps them. What an export without a format for a marked
date gets is `test_date_formats.py`'s.

Every test reads the marked-times world (`_support.marked_times_world`) through
the CLI. Its unmarked twin has the same rows and says nothing of its times:
over it each surface is what it is for an emit made before the attribute.
"""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pytest
import yaml
from _support.corrupt_runs import run_corrupt
from _support.marked_times_world import DAY, MARKS, write_marked_times_emit

from fabulexa_forge.cli import main

_MODES = ("source", "dimensional", "streaming")

_OWN_TIMES = {
    "created_sim_time": "epoch_seconds",
    "deactivated_at": "epoch_seconds",
    "last_mutation_sim_time": "epoch_seconds",
}
"""What a source proposal gives every table's own times."""

_RAW = {"instant": "nanoseconds_from_start"}

_RAW_TABLES: list[dict[str, object]] = [
    {
        "name": "invoices",
        "kind": "invoice",
        "render": {"prop__issued_on": _RAW, "prop__due_on": _RAW},
    },
    {
        "name": "plans",
        "kind": "plan",
        "render": {"prop__opened_on": _RAW, "prop__renews_on": _RAW},
    },
    {
        "name": "waits",
        "membership": {"kind": "engine__queue", "property": "waiters"},
        "render": {"elem__enqueued_at": _RAW},
    },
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
    """Export every table and a log, each date as its raw count and each length as
    it is; returns the directory that holds the companions."""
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
        """A table's `render` elects each marked instant, in the format its own
        times have, and offers each marked length commented; `grace`, unmarked, is
        not named."""
        text = _init(marked, "source", tmp_path / "source.yaml")

        tables = {t["name"]: t for t in yaml.safe_load(text)["source"]["tables"]}
        assert tables["invoice"]["render"] == {
            **_OWN_TIMES,
            "prop__issued_on": {"instant": "epoch_seconds"},
            "prop__due_on": {"instant": "epoch_seconds"},
        }
        assert tables["plan"]["render"] == {
            **_OWN_TIMES,
            "prop__opened_on": {"instant": "epoch_seconds"},
            "prop__renews_on": {"instant": "epoch_seconds"},
        }
        assert tables["queue"]["render"] == _OWN_TIMES
        assert "\n        # prop__terms: {duration: minutes}  # a length" in text
        assert "\n        # prop__notice: {duration: minutes}  # a length" in text
        assert "grace" not in text
        assert (
            "    #   render:\n"
            "    #     joined_sim_time: epoch_seconds\n"
            "    #     left_sim_time: epoch_seconds\n"
            "    #     elem__enqueued_at: {instant: epoch_seconds}\n"
            "    #     # elem__acquired_delay: {duration: minutes}  # a length"
        ) in text

    @pytest.mark.parametrize("mode", _MODES)
    def test_an_emit_without_marks_gets_neither(
        self, unmarked: Path, tmp_path: Path, mode: str
    ) -> None:
        """`unit: ns` alone proposes nothing: it says neither. A source table's own
        times need no mark."""
        text = _init(unmarked, mode, tmp_path / "config.yaml")

        assert "duration" not in text
        if mode == "source":
            for table in yaml.safe_load(text)["source"]["tables"]:
                assert table["render"] == _OWN_TIMES
        else:
            assert "render:" not in text
        assert "derived: {timestamp" not in text

    def test_unedited_tables_show_dates_and_raw_lengths(
        self, marked: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The source and the dimensional proposal export unedited: the due date
        is epoch time in one and a time in the other, the terms nanoseconds."""
        for mode, table, due in (
            ("source", "invoice", ("1705968000", "BIGINT")),
            ("dimensional", "fact_invoice", ("2024-01-23 00:00:00", "TIMESTAMP")),
        ):
            config = tmp_path / f"{mode}.yaml"
            _init(marked, mode, config)
            out = _export(marked, config, tmp_path / f"{mode}.duckdb")

            assert _rows(
                out,
                f"SELECT due_on::VARCHAR, typeof(due_on), terms FROM {table}",
            ) == [(*due, 14 * DAY)]
            if mode == "source":
                assert _rows(
                    out,
                    "SELECT i.created_at, v.occurred_at, v.changes->'due_on'->>1"
                    " FROM invoice i JOIN versions v ON v.item_type = 'invoice'"
                    " AND v.item_id = i.id AND v.event = 'create'",
                ) == [(1704153600, 1704153600, "1705363200")]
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

    def test_without_a_start_date_the_raw_count_is_proposed(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Any other format would refuse the unedited proposal; the comment says
        what it takes."""
        emit = _undated(tmp_path / "undated")
        config = tmp_path / "stream.yaml"
        text = _init(emit, "streaming", config)
        capsys.readouterr()

        assert (
            "      render:\n"
            "        # dates: nanoseconds_from_start counts from the start of the data,"
            " which names no start date; with `rebase:` a date can also be timestamp,"
        ) in text
        assert _stream(emit, config) == 0
        after = _last_after(capsys.readouterr().out, "invoice")
        assert after["due_on"] == 22 * DAY

        config = tmp_path / "dimensional.yaml"
        text = _init(emit, "dimensional", config)
        assert "as: nanoseconds_from_start}}}  # When it is due." in text
        out = _export(emit, config, tmp_path / "out.duckdb")
        assert _rows(out, "SELECT due_on FROM fact_invoice") == [(22 * DAY,)]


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


def _undated(dest: Path) -> Path:
    """The marked twin over an emit that names no start date."""
    emit = write_marked_times_emit(dest)
    sidecar = json.loads((emit / "base.json").read_text(encoding="utf-8"))
    del sidecar["runtime"]
    (emit / "base.json").write_text(json.dumps(sidecar), encoding="utf-8")
    return emit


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
        """A history grain's `value` in nanoseconds: the column's line and, for a
        moment, the closing note, though `history.value` itself carries no mark. A
        moment ships so by name alone, which speaks for the unmarked twin too. The
        table's one other time is rendered, so nothing else calls for the note."""
        by_name = "moment" in line
        kind = "invoice" if prop == "due_on" else "plan"
        source: dict[str, object] = {"grain": grain, "kind": kind, "property": prop}
        raw = {"timestamp": {"source": "value", "as": "nanoseconds_from_start"}}
        was: dict[str, object] = {"derived": raw} if by_name else {"from": "value"}
        columns = [_CHANGED_AT, {"name": "was", **was}]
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
        assert (note in readmes["marked"]) == by_name
        unmarked_line = f" {line}" if by_name else ""
        assert (
            f"- `was` (BIGINT): The value that took effect.{unmarked_line}\n"
            in readmes["unmarked"]
        )
        assert (note in readmes["unmarked"]) == by_name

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
        source: dict[str, object] = {
            "grain": "history_point",
            "kind": "invoice",
            "property": "due_on",
        }
        columns: list[dict[str, object]] = [
            _CHANGED_AT,
            {"name": "was", "from": "value"},
        ]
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
        """The proposal with its dates as timestamps and its lengths in days:
        neither file says nanoseconds of a column that no longer holds them."""
        config = tmp_path / "source.yaml"
        text = _uncommented(_init(marked, "source", config), "days")
        text = text.replace("epoch_seconds", "timestamp")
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
        manifests but for the sidecar's digest and the lengths' marks: a date's
        `time` comes with the format the config names, marked or not."""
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
        found, elected = (
            {
                (table["name"], column["name"]): column.pop("time")
                for table in manifests[name]["tables"]
                for column in table["columns"]
                if "time" in column
            }
            for name in ("marked", "unmarked")
        )
        output = {
            "records__invoice": "invoices",
            "records__plan": "plans",
            "membership__engine__queue__waiters": "waits",
        }
        assert found == {
            (output[table], column.split("__", 1)[1]): mark
            for (table, column), mark in MARKS.items()
        }
        assert elected == {
            place: mark for place, mark in found.items() if mark == "instant"
        }
        for manifest in manifests.values():
            del manifest["emit"]["sidecar_sha256"]
        assert manifests["marked"] == manifests["unmarked"]


def test_a_corrupted_copy_keeps_the_marks(
    marked: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Under a new name and under a new type too. The retyped instant takes no
    `instant` rendering, so `init` proposes none, no export asks for one, and the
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

    config.write_text(
        yaml.safe_dump(
            {"title": "T", "mode": "source"}
            | {"source": {"tables": [{"name": "invoices", "kind": "invoice"}]}}
        ),
        encoding="utf-8",
    )
    capsys.readouterr()
    args = ["export", "--fmt", "duckdb", str(corrupted), str(config)]
    assert main([*args, str(tmp_path / "raw.duckdb")]) == 1
    err = capsys.readouterr().err
    assert "column 'due_on'" in err
    assert "issued_on" not in err
