"""Tests for `exporters.output_target`: the one rule for where a run writes.

The functions on their own, then the rule around real full exports of each mode:
two configs sharing one target, and a failed export leaving nothing of its own.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.duckdb_introspect import canonical_tables
from _support.spanning import write_spanning

import fabulexa_forge.writers.csv as csv_writer
import fabulexa_forge.writers.duckdb as duckdb_writer
from fabulexa_forge.cli import cmd_export
from fabulexa_forge.errors import ExportRuntimeError, OutputTargetExists
from fabulexa_forge.exporters.output_target import (
    create_output_directories,
    fresh_output_target,
    full_export_files,
    refuse_blocked_directories,
    refuse_existing_files,
    refuse_existing_outputs,
    refuse_existing_tables,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Literal

    from fabulexa_forge.writers.relation import WrittenRelation

_MODES = ("dimensional", "source", "base")
_FORMATS = ("csv", "duckdb")


@pytest.fixture(scope="module")
def spanning(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The spanning emit, written once: every mode exports customer and courier."""
    dest = tmp_path_factory.mktemp("spanning")
    write_spanning(dest, None)
    return dest


def _config_text(mode: str, prefix: str) -> str:
    """A `mode` config writing `<prefix>_customer` and `<prefix>_courier`."""
    if mode == "dimensional":
        tables = "".join(
            f"  - name: {prefix}_{kind}\n    role: dim\n    scd: type1\n"
            f"    source: {{grain: records, kind: {kind}}}\n    key: [id]\n"
            "    columns: [{name: id, from: record_id}]\n"
            for kind in ("customer", "courier")
        )
        return (
            f"title: Test export\nmode: dimensional\ndimensional:\n  tables:\n{tables}"
        )
    if mode == "source":
        return (
            "title: Test export\nmode: source\nsource:\n  tables:\n"
            f"  - {{name: {prefix}_customer, kind: customer}}\n"
            f"  - {{name: {prefix}_courier, kind: courier}}\n"
        )
    return (
        "title: Test export\nmode: base\nbase:\n"
        "  exclude: [depot, engine__decision, engine__pairing, engine__queue,"
        " order, parcel]\n"
        "  rename:\n"
        f"  - {{table: records__customer, name: {prefix}_customer}}\n"
        f"  - {{table: records__courier, name: {prefix}_courier}}\n"
    )


def _export(emit_dir: Path, work: Path, mode: str, prefix: str, out: Path) -> int:
    """Export through the CLI, the format following `out`'s suffix."""
    config_path = work / f"{mode}_{prefix}.yaml"
    config_path.write_text(_config_text(mode, prefix), encoding="utf-8")
    return cmd_export(emit_dir, config_path, out, _format_of(out))


def _format_of(out: Path) -> Literal["csv", "duckdb"]:
    return "duckdb" if out.suffix == ".duckdb" else "csv"


def _target(work: Path, fmt: str) -> Path:
    """An export target inside its own directory, so `_files` sees only it."""
    (work / "out").mkdir()
    return work / "out" / "wh.duckdb" if fmt == "duckdb" else work / "out"


def _files(directory: Path) -> dict[str, bytes]:
    """Every file under `directory` with its bytes."""
    return {
        str(path.relative_to(directory)): path.read_bytes()
        for path in sorted(directory.rglob("*"))
        if path.is_file()
    }


def _write_duckdb(path: Path, *statements: str) -> None:
    """Run `statements` on the DuckDB file at `path`."""
    with duckdb.connect(str(path)) as conn:
        for statement in statements:
            conn.execute(statement)


# ---------------------------------------------------------------------------
# The functions on their own
# ---------------------------------------------------------------------------


def test_full_export_files_csv_lists_tables_then_companions(tmp_path: Path) -> None:
    """CSV: one file per table in plan order, then README and manifest."""
    assert full_export_files(tmp_path, ["b", "a"], "base", "csv") == (
        tmp_path / "b.csv",
        tmp_path / "a.csv",
        tmp_path / "base-readme.md",
        tmp_path / "base-manifest.json",
    )


def test_full_export_files_duckdb_is_the_file_and_its_companions(
    tmp_path: Path,
) -> None:
    """DuckDB: the one file, then the README and manifest beside it."""
    assert full_export_files(tmp_path / "wh.duckdb", ["a"], "base", "duckdb") == (
        tmp_path / "wh.duckdb",
        tmp_path / "wh-base-readme.md",
        tmp_path / "wh-base-manifest.json",
    )


def test_refuse_existing_files_names_five_sorted_and_counts_the_rest(
    tmp_path: Path,
) -> None:
    """Seven files in the way: the first five named in order, two counted."""
    files = [tmp_path / f"t{index}.csv" for index in (6, 3, 1, 0, 2, 5, 4)]
    for file in files:
        file.touch()

    with pytest.raises(OutputTargetExists) as refusal:
        refuse_existing_files([*files, tmp_path / "absent.csv"])

    named = ", ".join(str(tmp_path / f"t{index}.csv") for index in range(5))
    assert f"{named} and 2 more" in str(refusal.value)
    assert "new path" in str(refusal.value)
    assert "absent" not in str(refusal.value)


@pytest.mark.parametrize("obstacle", ["directory", "dangling link"])
def test_refuse_existing_files_counts_directories_and_links(
    tmp_path: Path, obstacle: str
) -> None:
    """A directory or a link of the file's name is in the way too."""
    file = tmp_path / "t.csv"
    if obstacle == "directory":
        file.mkdir()
    else:
        file.symlink_to(tmp_path / "nowhere")

    with pytest.raises(OutputTargetExists, match="t.csv"):
        refuse_existing_files([file])


def test_refuse_existing_tables_passes_a_missing_file_and_creates_nothing(
    tmp_path: Path,
) -> None:
    """No `.duckdb` file: nothing to refuse, and none is made."""
    refuse_existing_tables(tmp_path / "wh.duckdb", ["a"])
    assert _files(tmp_path) == {}


@pytest.mark.parametrize(
    "statement",
    ["CREATE TABLE Dim_A (x INTEGER)", "CREATE VIEW dim_a AS SELECT 1 AS x"],
)
def test_refuse_existing_tables_ignores_case_and_counts_views(
    tmp_path: Path, statement: str
) -> None:
    """A name differing only in case, and a view, are refused; bytes stay."""
    out = tmp_path / "wh.duckdb"
    _write_duckdb(out, statement)
    before = _files(tmp_path)

    with pytest.raises(OutputTargetExists, match="(?i)dim_a") as refusal:
        refuse_existing_tables(out, ["dim_a", "dim_b"])

    assert str(out) in str(refusal.value)
    assert "dim_b" not in str(refusal.value)
    assert _files(tmp_path) == before


def test_refuse_existing_tables_allows_what_duckdb_keeps_apart(
    tmp_path: Path,
) -> None:
    """Names DuckDB holds side by side are no collision: another table, another
    schema's, and one differing in a non-ASCII letter's case."""
    out = tmp_path / "wh.duckdb"
    _write_duckdb(
        out,
        "CREATE TABLE other (x INTEGER)",
        'CREATE TABLE "É" (x INTEGER)',
        "CREATE SCHEMA s",
        "CREATE TABLE s.dim_a (x INTEGER)",
    )
    refuse_existing_tables(out, ["dim_a", "é"])


def test_refuse_existing_tables_refuses_a_directory(tmp_path: Path) -> None:
    """`out` is a directory: refused by name, with no table name known yet."""
    with pytest.raises(OutputTargetExists, match="is a directory") as refusal:
        refuse_existing_tables(tmp_path, ())
    assert str(tmp_path) in str(refusal.value)


def test_refuse_existing_tables_refuses_a_file_that_is_not_duckdb(
    tmp_path: Path,
) -> None:
    """A file that is not DuckDB is refused by name and kept as it was."""
    out = tmp_path / "wh.duckdb"
    out.write_text("not a database", encoding="utf-8")

    with pytest.raises(ExportRuntimeError, match="as a DuckDB file") as refusal:
        refuse_existing_tables(out, ())

    assert str(out) in str(refusal.value)
    assert _files(tmp_path) == {"wh.duckdb": b"not a database"}


def test_refuse_existing_outputs_before_the_compile(tmp_path: Path) -> None:
    """With no table name yet, a companion blocks under csv and not under duckdb."""
    (tmp_path / "base-readme.md").touch()
    (tmp_path / "wh-base-readme.md").touch()

    with pytest.raises(OutputTargetExists, match="base-readme.md"):
        refuse_existing_outputs(tmp_path, (), "base", "csv")
    refuse_existing_outputs(tmp_path, (), "source", "csv")
    refuse_existing_outputs(tmp_path / "wh.duckdb", (), "base", "duckdb")


def test_refuse_blocked_directories_creates_nothing(tmp_path: Path) -> None:
    """A missing or existing directory passes and nothing is made; a regular file
    or a dangling link in a directory's place is refused by name."""
    missing = tmp_path / "missing"
    refuse_blocked_directories([missing / "a.csv", tmp_path / "b.csv"])
    assert not missing.exists()

    blocked = tmp_path / "blocked"
    blocked.write_text("mine", encoding="utf-8")
    link = tmp_path / "link"
    link.symlink_to(tmp_path / "nowhere")
    for directory in (blocked, link):
        with pytest.raises(ExportRuntimeError, match=f"{directory} exists and is not"):
            refuse_blocked_directories([directory / "a.csv"])


def test_create_output_directories_creates_parents_and_accepts_existing(
    tmp_path: Path,
) -> None:
    """Missing parents are created at any depth; an existing one is fine."""
    files = [tmp_path / "a" / "b" / "x.csv", tmp_path / "y.csv"]
    create_output_directories(files)
    create_output_directories(files)
    assert (tmp_path / "a" / "b").is_dir()


@pytest.mark.parametrize("below", ["", "deeper"])
def test_create_output_directories_names_a_file_in_the_way(
    tmp_path: Path, below: str
) -> None:
    """A parent, or a parent's parent, that is a regular file is refused by name."""
    blocker = tmp_path / "blocker"
    blocker.touch()
    directory = blocker / below

    with pytest.raises(ExportRuntimeError, match="(?i)not a directory") as refusal:
        create_output_directories([directory / "x.csv"])
    assert str(directory) in str(refusal.value)


def test_fresh_output_target_undoes_nothing_on_an_interrupt(tmp_path: Path) -> None:
    """`KeyboardInterrupt` is not a failure to undo."""
    with pytest.raises(KeyboardInterrupt):
        with fresh_output_target(tmp_path, ["t"], "base", "csv"):
            (tmp_path / "t.csv").write_text("x", encoding="utf-8")
            raise KeyboardInterrupt
    assert (tmp_path / "t.csv").exists()


def test_fresh_output_target_notes_an_undo_that_fails(tmp_path: Path) -> None:
    """The body's own error is raised, the failed undo noted on it, and the
    remaining files are still removed."""
    body_error = ExportRuntimeError("the body failed")
    with pytest.raises(ExportRuntimeError) as raised:
        with fresh_output_target(tmp_path, ["t", "u"], "base", "csv"):
            (tmp_path / "t.csv").mkdir()
            (tmp_path / "u.csv").touch()
            raise body_error

    assert raised.value is body_error
    assert len(body_error.__notes__) == 1
    assert f"may have left {tmp_path / 't.csv'}: " in body_error.__notes__[0]
    assert not (tmp_path / "u.csv").exists()


def test_fresh_output_target_notes_a_duckdb_undo_that_fails(tmp_path: Path) -> None:
    """Tables that cannot be dropped are noted with their file on the body's own
    error, and the README and manifest are still put back."""
    out = tmp_path / "wh.duckdb"
    readme = tmp_path / "wh-base-readme.md"
    readme.write_text("earlier", encoding="utf-8")
    body_error = ExportRuntimeError("the body failed")
    with pytest.raises(ExportRuntimeError) as raised:
        with fresh_output_target(out, ["u", "t"], "base", "duckdb"):
            # DROP TABLE refuses a view.
            _write_duckdb(out, "CREATE VIEW t AS SELECT 1 AS id")
            readme.write_text("this run's", encoding="utf-8")
            (tmp_path / "wh-base-manifest.json").touch()
            raise body_error

    assert raised.value is body_error
    assert len(body_error.__notes__) == 1
    assert f"may have left tables in {out} (t, u): " in body_error.__notes__[0]
    assert readme.read_text(encoding="utf-8") == "earlier"
    assert {path.name for path in tmp_path.iterdir()} == {out.name, readme.name}


@pytest.mark.parametrize("name", ["wh-base-readme.md", "wh-base-manifest.json"])
def test_fresh_output_target_refuses_an_unreadable_companion(
    tmp_path: Path, name: str
) -> None:
    """A README or manifest that cannot be read, so could not be put back, is
    refused by name before the body runs; a directory there is unreadable to root
    too."""
    companion = tmp_path / name
    companion.mkdir()

    with pytest.raises(ExportRuntimeError, match="cannot read") as refusal:
        with fresh_output_target(tmp_path / "wh.duckdb", ["t"], "base", "duckdb"):
            pytest.fail("the body ran")
    assert str(companion) in str(refusal.value)
    assert list(tmp_path.iterdir()) == [companion]


# ---------------------------------------------------------------------------
# Two configs, one target
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("second_mode", ["dimensional", "source"])
def test_two_configs_share_one_duckdb_and_neither_re_runs(
    tmp_path: Path,
    spanning: Path,
    second_mode: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Both configs' tables are there with their rows; a re-run of either is
    refused naming its own tables, every byte unchanged."""
    out = _target(tmp_path, "duckdb")
    assert _export(spanning, tmp_path, "dimensional", "one", out) == 0
    assert _export(spanning, tmp_path, second_mode, "two", out) == 0

    tables = canonical_tables(out)
    assert {name: len(rows) for name, (_, rows) in tables.items()} == {
        "one_customer": 2,
        "one_courier": 2,
        "two_customer": 2,
        "two_courier": 2,
    }

    before = _files(out.parent)
    for mode, prefix in (("dimensional", "one"), (second_mode, "two")):
        capsys.readouterr()
        assert _export(spanning, tmp_path, mode, prefix, out) == 1
        assert f"{prefix}_courier, {prefix}_customer" in capsys.readouterr().err
        assert _files(out.parent) == before


def test_two_modes_share_one_csv_directory(tmp_path: Path, spanning: Path) -> None:
    """Exports of different modes write side by side into one directory."""
    out = _target(tmp_path, "csv")
    assert _export(spanning, tmp_path, "dimensional", "one", out) == 0
    first = _files(out)
    assert _export(spanning, tmp_path, "source", "two", out) == 0

    both = _files(out)
    assert first.items() <= both.items()
    assert {"two_customer.csv", "two_courier.csv", "source-readme.md"} <= set(both)


def test_companions_without_their_duckdb_do_not_block(
    tmp_path: Path, spanning: Path
) -> None:
    """A README and manifest left by a deleted `.duckdb` are rewritten."""
    out = _target(tmp_path, "duckdb")
    readme = out.parent / "wh-base-readme.md"
    readme.write_text("old", encoding="utf-8")
    (out.parent / "wh-base-manifest.json").write_text("old", encoding="utf-8")

    assert _export(spanning, tmp_path, "base", "one", out) == 0
    assert readme.read_text(encoding="utf-8") != "old"


def test_lone_table_csv_is_refused_before_any_write(
    tmp_path: Path, spanning: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A `<table>.csv` with no README beside it is found once names are known."""
    out = _target(tmp_path, "csv")
    (out / "one_courier.csv").write_text("mine", encoding="utf-8")

    assert _export(spanning, tmp_path, "dimensional", "one", out) == 1
    assert "one_courier.csv" in capsys.readouterr().err
    assert _files(out) == {"one_courier.csv": b"mine"}


# ---------------------------------------------------------------------------
# A failed export leaves nothing of its own
# ---------------------------------------------------------------------------


def _failing_after(
    real: Callable[..., WrittenRelation], calls_before: int
) -> Callable[..., WrittenRelation]:
    """`real`, raising once its table is written, after `calls_before` good calls."""
    calls = 0

    def write(*args: object) -> WrittenRelation:
        nonlocal calls
        calls += 1
        written = real(*args)
        if calls > calls_before:
            raise ExportRuntimeError("simulated failure")
        return written

    return write


def _fail_at(monkeypatch: pytest.MonkeyPatch, stage: str) -> None:
    """Make the next export fail at `stage`, having written part of its output."""
    if stage == "second table":
        for module, name in (
            (csv_writer, "write_csv"),
            (duckdb_writer, "_create_from_parts"),
        ):
            monkeypatch.setattr(module, name, _failing_after(getattr(module, name), 1))
        return

    real_write = Path.write_bytes
    failed = False

    def write_bytes(self: Path, data: bytes) -> int:
        nonlocal failed
        if failed or not self.name.endswith("-manifest.json"):
            return real_write(self, data)
        failed = True
        real_write(self, data[:10])
        raise OSError("simulated failure")

    monkeypatch.setattr(Path, "write_bytes", write_bytes)


@pytest.mark.parametrize("stage", ["second table", "manifest"])
@pytest.mark.parametrize("fmt", _FORMATS)
@pytest.mark.parametrize("mode", _MODES)
def test_failed_export_leaves_nothing_and_its_re_run_succeeds(
    tmp_path: Path,
    spanning: Path,
    mode: str,
    fmt: str,
    stage: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """No file of the run is left, the author's own file is untouched, and the
    same export then works."""
    out = _target(tmp_path, fmt)
    (tmp_path / "out" / "notes.txt").write_text("mine", encoding="utf-8")

    with pytest.MonkeyPatch.context() as patch:
        _fail_at(patch, stage)
        assert _export(spanning, tmp_path, mode, "one", out) == 1
    assert "simulated failure" in capsys.readouterr().err
    assert _files(tmp_path / "out") == {"notes.txt": b"mine"}

    assert _export(spanning, tmp_path, mode, "one", out) == 0


@pytest.mark.parametrize("stage", ["second table", "manifest"])
def test_failed_export_keeps_the_authors_own_empty_duckdb(
    tmp_path: Path, spanning: Path, stage: str
) -> None:
    """A `.duckdb` file with no table, there before the run, is still there after
    a failed export, with no table in it; only a file the run created is removed."""
    out = _target(tmp_path, "duckdb")
    _write_duckdb(out)

    with pytest.MonkeyPatch.context() as patch:
        _fail_at(patch, stage)
        assert _export(spanning, tmp_path, "dimensional", "one", out) == 1

    assert list(_files(out.parent)) == [out.name]
    assert canonical_tables(out) == {}

    assert _export(spanning, tmp_path, "dimensional", "one", out) == 0


@pytest.mark.parametrize("stage", ["second table", "manifest"])
def test_failed_second_config_keeps_the_first_in_one_duckdb(
    tmp_path: Path, spanning: Path, stage: str
) -> None:
    """The first config's tables, rows, README and manifest are as they were
    (both configs share that pair); none of the second's tables is left."""
    out = _target(tmp_path, "duckdb")
    assert _export(spanning, tmp_path, "dimensional", "one", out) == 0
    tables = canonical_tables(out)
    companions = {k: v for k, v in _files(out.parent).items() if k != out.name}
    assert len(companions) == 2

    with pytest.MonkeyPatch.context() as patch:
        _fail_at(patch, stage)
        assert _export(spanning, tmp_path, "dimensional", "two", out) == 1

    assert canonical_tables(out) == tables
    after = {k: v for k, v in _files(out.parent).items() if k != out.name}
    assert after == companions

    assert _export(spanning, tmp_path, "dimensional", "two", out) == 0
    assert set(canonical_tables(out)) == {*tables, "two_customer", "two_courier"}
