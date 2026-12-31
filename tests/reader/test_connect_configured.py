"""Tests for `configured_connection` and the reader's public out-of-memory translation.

Verifies: a configured connection's `threads` and `memory_limit` equal the emit
connection's, unset and set, and its `temp_directory` is a fresh `conn-<n>-*`
subdirectory of the emit connection's (the process spill directory), never shared
by two connections and removed when its connection closes; what the process keeps is
bounded by the connections open (many open/close cycles leave no subdirectory, the
registry as it was before them and one exit hook, which removes the subdirectories of connections
still open; so do many uses whose block raises or whose open fails, each
propagating its exception); a spill subdirectory that
cannot be created is refused naming FABULEXA_FORGE_DUCKDB_TEMP_DIR; an environment
value `open_emit` refuses is refused with the same error and message; a database file
is created and opened read-write; `run_database_error` appends the sentence the
emit connection's out-of-memory error carries; the DuckDB writers' and the
incremental cursor's connections are opened by `configured_connection` and carry
the emit connection's settings, and an open failure keeps each site's message;
a file the process already holds open under DuckDB's defaults is opened beside that
connection, whose settings stay as they were, by every one of those sites.
"""

from __future__ import annotations

import atexit
import os
import re
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import duckdb
import pytest
from _support.duckdb_introspect import emit_resource_settings, resource_settings

from fabulexa_forge.errors import ExportRuntimeError, IncrementalCursorInvalid
from fabulexa_forge.incremental.cursor import read_cursor
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.reader import (
    RunDatabaseError,
    RuntimeEnvironmentError,
    configured_connection,
    open_emit,
    run_database_error,
)
from fabulexa_forge.reader import emit as emit_module
from fabulexa_forge.reader.emit import _OUT_OF_MEMORY_SENTENCE
from fabulexa_forge.writers import duckdb as duckdb_writer
from fabulexa_forge.writers.duckdb import write_duckdb, write_duckdb_window

from ._emit_helpers import write_minimal_emit

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from fabulexa_forge.reader import Emit

MEMORY_LIMIT_ENV = "FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT"
TEMP_DIR_ENV = "FABULEXA_FORGE_DUCKDB_TEMP_DIR"
THREADS_ENV = "FABULEXA_FORGE_DUCKDB_THREADS"

LARGE_SORT_SQL = (
    "SELECT range, md5(CAST(range AS VARCHAR)) AS h FROM range(400000) ORDER BY h"
)
"""A sort of some 16 MiB of rows, larger than the 1 MiB limit the OOM test sets."""


class _Registration(NamedTuple):
    """One `atexit.register` call."""

    func: Callable[..., object]
    args: tuple[object, ...]
    kwargs: dict[str, object]


class _ExitRegistrations:
    """An `atexit.register` stand-in recording each registration."""

    def __init__(self) -> None:
        self.calls: list[_Registration] = []

    def __call__(
        self, func: Callable[..., object], *args: object, **kwargs: object
    ) -> Callable[..., object]:
        self.calls.append(_Registration(func, args, kwargs))
        return func


@pytest.fixture
def exit_registrations(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[_ExitRegistrations]:
    """Record `atexit.register` calls for the test, then hand each to the real
    `atexit.register` so the process still removes what it created."""
    real_register = atexit.register
    recorder = _ExitRegistrations()
    monkeypatch.setattr(atexit, "register", recorder)
    yield recorder
    for call in recorder.calls:
        real_register(call.func, *call.args, **call.kwargs)


def set_environment(
    monkeypatch: pytest.MonkeyPatch, values: dict[str, str | None]
) -> None:
    """Set each variable in `values`, or unset it where the value is None."""
    for name, value in values.items():
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)


def open_minimal_emit(tmp_path: Path) -> None:
    """Open a fresh minimal emit beneath `tmp_path` and close it again."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    open_emit(write_minimal_emit(emit_dir)).close()


@pytest.mark.parametrize(
    "environment",
    [
        pytest.param(
            {THREADS_ENV: None, MEMORY_LIMIT_ENV: None, TEMP_DIR_ENV: None},
            id="unset",
        ),
        pytest.param(
            {THREADS_ENV: "2", MEMORY_LIMIT_ENV: "20MiB", TEMP_DIR_ENV: "spill"},
            id="set",
        ),
    ],
)
def test_settings_equal_the_emit_connection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    environment: dict[str, str | None],
) -> None:
    """`threads` and `memory_limit` equal the emit connection's, and the spill
    directory is a `conn-<n>-*` subdirectory of the emit connection's, removed
    when the connection closes."""
    if environment[TEMP_DIR_ENV] is not None:
        environment = {**environment, TEMP_DIR_ENV: str(tmp_path / "spill")}
    set_environment(monkeypatch, environment)
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    with open_emit(write_minimal_emit(emit_dir)) as emit:
        emit_threads, emit_memory_limit, process_spill_dir = emit_resource_settings(
            emit
        )
    threads_variable = environment[THREADS_ENV]
    with configured_connection(":memory:") as conn:
        threads, memory_limit, spill_dir = resource_settings(conn)
        assert spill_dir.is_dir()
    assert (threads, memory_limit) == (emit_threads, emit_memory_limit)
    assert spill_dir.parent == process_spill_dir
    assert spill_dir.name.startswith("conn-")
    assert not spill_dir.exists()
    if threads_variable is not None:
        assert threads == int(threads_variable)


def test_each_connection_gets_a_fresh_subdirectory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two configured connections open each in its own, newly created
    subdirectory of the process spill directory, never the same one."""
    spill = tmp_path / "spill"
    monkeypatch.setenv(TEMP_DIR_ENV, str(spill))
    with (
        configured_connection(":memory:") as first,
        configured_connection(":memory:") as second,
    ):
        first_dir = resource_settings(first)[2]
        second_dir = resource_settings(second)[2]
        assert first_dir.is_dir()
        assert second_dir.is_dir()
        assert sorted(spill.iterdir()) == sorted([first_dir, second_dir])
    assert first_dir != second_dir
    assert first_dir.parent == second_dir.parent == spill


def test_open_close_cycles_keep_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    exit_registrations: _ExitRegistrations,
) -> None:
    """The bound: what configured connections keep is bounded by the connections
    open. 50 open/close cycles leave no subdirectory on disk and the live registry
    empty (holding only the open connection's entry while it is open), and
    register one exit hook in all."""
    spill = tmp_path / "spill"
    monkeypatch.setenv(TEMP_DIR_ENV, str(spill))
    monkeypatch.setattr(emit_module, "_live_spill_hook_registered", False)
    monkeypatch.setattr(emit_module, "_LIVE_SPILL_DIRS", set())
    for _ in range(50):
        with configured_connection(":memory:") as conn:
            spill_dir = resource_settings(conn)[2]
            assert emit_module._LIVE_SPILL_DIRS == {spill_dir}
        assert list(spill.iterdir()) == []
        assert emit_module._LIVE_SPILL_DIRS == set()
    assert [call.func for call in exit_registrations.calls] == [
        emit_module._remove_live_spill_dirs
    ]


class _BlockFailure(Exception):
    """An exception raised inside a configured connection's block."""


def test_raise_inside_block_cycles_keep_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bound holds when the block raises: after each of 50 uses whose block
    raises, the exception propagates unchanged, the spill directory is empty and
    the live registry is empty."""
    spill = tmp_path / "spill"
    monkeypatch.setenv(TEMP_DIR_ENV, str(spill))
    monkeypatch.setattr(emit_module, "_LIVE_SPILL_DIRS", set())
    for index in range(50):
        failure = _BlockFailure(index)
        with (
            pytest.raises(_BlockFailure) as excinfo,
            configured_connection(":memory:"),
        ):
            raise failure
        assert excinfo.value is failure
        assert list(spill.iterdir()) == []
        assert emit_module._LIVE_SPILL_DIRS == set()


def test_failed_open_cycles_keep_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bound holds when the open fails: after each of 50 opens of a file
    that is not a database, the ExportRuntimeError chained to DuckDB's error
    propagates, the spill directory is empty and the live registry is empty."""
    spill = tmp_path / "spill"
    monkeypatch.setenv(TEMP_DIR_ENV, str(spill))
    not_a_database = tmp_path / "not.duckdb"
    not_a_database.write_text("not a database")
    monkeypatch.setattr(emit_module, "_LIVE_SPILL_DIRS", set())
    for _ in range(50):
        with (
            pytest.raises(ExportRuntimeError) as excinfo,
            configured_connection(str(not_a_database)),
        ):
            pass
        assert isinstance(excinfo.value.__cause__, duckdb.Error)
        assert str(excinfo.value) == (
            f"failed to open DuckDB database at {not_a_database}:"
            f" {excinfo.value.__cause__}"
        )
        assert list(spill.iterdir()) == []
        assert emit_module._LIVE_SPILL_DIRS == set()


def test_exit_hook_removes_open_connections_subdirectories(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    exit_registrations: _ExitRegistrations,
) -> None:
    """The one exit hook removes the subdirectory of a connection still open and
    leaves the user's spill directory in place."""
    spill = tmp_path / "spill"
    spill.mkdir()
    monkeypatch.setenv(TEMP_DIR_ENV, str(spill))
    monkeypatch.setattr(emit_module, "_live_spill_hook_registered", False)
    monkeypatch.setattr(emit_module, "_LIVE_SPILL_DIRS", set())
    with configured_connection(":memory:") as conn:
        spill_dir = resource_settings(conn)[2]
        (registration,) = exit_registrations.calls
        assert spill_dir.is_dir()
        assert emit_module._LIVE_SPILL_DIRS == {spill_dir}
        registration.func(*registration.args, **registration.kwargs)
        assert not spill_dir.exists()
        assert emit_module._LIVE_SPILL_DIRS == set()
    assert spill.is_dir()


@pytest.mark.skipif(
    os.geteuid() == 0, reason="root creates entries in a read-only directory"
)
def test_uncreatable_spill_subdirectory_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A process spill directory that exists but admits no new entry refuses
    the connection's own spill subdirectory with a RuntimeEnvironmentError
    naming the subdirectory, the directory, and FABULEXA_FORGE_DUCKDB_TEMP_DIR."""
    spill = tmp_path / "spill"
    spill.mkdir()
    monkeypatch.setenv(TEMP_DIR_ENV, str(spill))
    spill.chmod(0o500)
    try:
        with (
            pytest.raises(RuntimeEnvironmentError) as excinfo,
            configured_connection(":memory:"),
        ):
            pass
    finally:
        spill.chmod(0o700)
    assert re.fullmatch(
        rf"DuckDB spill subdirectory conn-\d+-\* under {re.escape(repr(str(spill)))}"
        rf" could not be created \(set {TEMP_DIR_ENV} to a writable directory\):"
        r" \[Errno 13\] Permission denied: .+",
        str(excinfo.value),
    )
    assert isinstance(excinfo.value.__cause__, PermissionError)
    assert list(spill.iterdir()) == []


def blocked_temp_dir(tmp_path: Path) -> str:
    """A spill directory beneath a regular file, which cannot be created."""
    blocker = tmp_path / "a-file"
    blocker.write_text("")
    return str(blocker / "spill")


@pytest.mark.parametrize(
    ("name", "value"),
    [
        *((THREADS_ENV, value) for value in ["0", "-2", "", "four", "2.5", " 2"]),
        (MEMORY_LIMIT_ENV, "not-a-size"),
        (TEMP_DIR_ENV, ""),
        (TEMP_DIR_ENV, blocked_temp_dir),
    ],
)
def test_refused_value_raises_as_open_emit_does(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    value: str | Callable[[Path], str],
) -> None:
    """A value `open_emit` refuses raises the same RuntimeEnvironmentError, with
    the same message, from `configured_connection`."""
    if name != TEMP_DIR_ENV:
        monkeypatch.setenv(TEMP_DIR_ENV, str(tmp_path / "spill"))
    monkeypatch.setenv(name, value if isinstance(value, str) else value(tmp_path))
    with pytest.raises(RuntimeEnvironmentError) as from_open_emit:
        open_minimal_emit(tmp_path)
    with (
        pytest.raises(RuntimeEnvironmentError) as from_configured,
        configured_connection(":memory:"),
    ):
        pass
    assert str(from_configured.value) == str(from_open_emit.value)
    assert name in str(from_configured.value)


def test_database_file_is_created_read_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An absent database path is created, written to, and holds what was
    written once closed."""
    monkeypatch.setenv(TEMP_DIR_ENV, str(tmp_path / "spill"))
    db_path = tmp_path / "out.duckdb"
    with configured_connection(str(db_path)) as conn:
        conn.execute("CREATE TABLE t AS SELECT 7 AS x")
    assert db_path.is_file()
    reread = duckdb.connect(str(db_path), read_only=True)
    try:
        assert reread.execute("SELECT x FROM t").fetchall() == [(7,)]
    finally:
        reread.close()


def test_out_of_memory_translation_carries_the_reader_sentence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Under a 1 MiB limit, a configured connection's out-of-memory error
    translates to a RunDatabaseError ending in the sentence the emit
    connection's own out-of-memory error ends in."""
    monkeypatch.setenv(TEMP_DIR_ENV, str(tmp_path / "spill"))
    monkeypatch.setenv(MEMORY_LIMIT_ENV, "1MiB")
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    with open_emit(write_minimal_emit(emit_dir)) as emit:
        with pytest.raises(RunDatabaseError) as from_emit:
            emit.query(LARGE_SORT_SQL, ())
    with (
        configured_connection(":memory:") as conn,
        pytest.raises(duckdb.OutOfMemoryException) as out_of_memory,
    ):
        conn.execute(LARGE_SORT_SQL).fetchall()
    translated = run_database_error("corrupt failed", out_of_memory.value)
    assert isinstance(translated, RunDatabaseError)
    assert str(translated) == (
        f"corrupt failed: {out_of_memory.value}\n{_OUT_OF_MEMORY_SENTENCE}"
    )
    assert str(from_emit.value).splitlines()[-1] == _OUT_OF_MEMORY_SENTENCE
    assert MEMORY_LIMIT_ENV in _OUT_OF_MEMORY_SENTENCE


def test_other_failures_translate_without_the_sentence() -> None:
    """A DuckDB failure other than out-of-memory carries only its prefix and
    DuckDB's message."""
    failure = duckdb.CatalogException("no such table")
    assert str(run_database_error("query failed", failure)) == (
        "query failed: no such table"
    )


class _OpenedSettings:
    """A `configured_connection` stand-in: opens through the real one and records
    each opened connection's resource settings while it is open."""

    def __init__(self) -> None:
        self.opened: list[tuple[int, str, Path]] = []

    @contextmanager
    def __call__(self, database: str) -> Iterator[duckdb.DuckDBPyConnection]:
        with configured_connection(database) as conn:
            self.opened.append(resource_settings(conn))
            yield conn


def write_empty_export(emit: Emit, out: Path) -> None:
    """Write `out` through `write_duckdb` with no tables."""
    write_duckdb(emit, {}, out, {})


def write_empty_window(emit: Emit, out: Path) -> None:
    """Apply one empty window to the warehouse `out` under a fingerprint."""
    write_duckdb_window(
        emit, [], out, Window(index=0, start_ns=0, end_ns=1, label="w0"), "fp"
    )


def read_warehouse_cursor(emit: Emit, out: Path) -> None:
    """Write a one-window warehouse at `out`, then read its cursor back."""
    write_empty_window(emit, out)
    assert read_cursor(out, "duckdb", "w0") is not None


def read_cursor_of(emit: Emit, out: Path) -> None:
    """Read the cursor of `out` (the emit is unused)."""
    read_cursor(out, "duckdb", "w0")


@pytest.mark.parametrize(
    ("act", "opens"),
    [
        pytest.param(write_empty_export, 1, id="write_duckdb"),
        pytest.param(write_empty_window, 1, id="write_duckdb_window"),
        pytest.param(read_warehouse_cursor, 2, id="read_cursor"),
    ],
)
def test_writer_and_cursor_connections_carry_the_settings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    act: Callable[[Emit, Path], None],
    opens: int,
) -> None:
    """The DuckDB writers and the incremental cursor open their database file
    through `configured_connection`: the connection carries the emit
    connection's `threads` and `memory_limit`, spills beneath its spill
    directory, and leaves no subdirectory behind once done."""
    spill = tmp_path / "spill"
    set_environment(
        monkeypatch,
        {THREADS_ENV: "2", MEMORY_LIMIT_ENV: "20MiB", TEMP_DIR_ENV: str(spill)},
    )
    recorder = _OpenedSettings()
    monkeypatch.setattr(duckdb_writer, "configured_connection", recorder)
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    with open_emit(write_minimal_emit(emit_dir)) as emit:
        emit_threads, emit_memory_limit, process_spill_dir = emit_resource_settings(
            emit
        )
        act(emit, tmp_path / "out.duckdb")
    assert len(recorder.opened) == opens
    for threads, memory_limit, spill_dir in recorder.opened:
        assert (threads, memory_limit) == (emit_threads, emit_memory_limit)
        assert threads == 2
        assert spill_dir.parent == process_spill_dir
        assert spill_dir.name.startswith("conn-")
    assert list(spill.iterdir()) == []


@pytest.mark.parametrize(
    "act",
    [
        pytest.param(write_empty_window, id="write_duckdb_window"),
        pytest.param(read_warehouse_cursor, id="read_cursor"),
        pytest.param(write_empty_export, id="write_duckdb"),
    ],
)
def test_sites_open_a_file_the_process_holds_open(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    act: Callable[[Emit, Path], None],
) -> None:
    """A caller's own plain connection refuses none of the sites, keeps its
    resources, session zone and extensions, and stays usable; forge's spill subdirectory
    is still removed."""
    spill = tmp_path / "spill"
    set_environment(
        monkeypatch,
        {THREADS_ENV: "2", MEMORY_LIMIT_ENV: "20MiB", TEMP_DIR_ENV: str(spill)},
    )
    out = tmp_path / "out.duckdb"
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    zone_sql = "SELECT current_setting('TimeZone')"
    extensions_sql = (
        "SELECT current_setting('autoinstall_known_extensions'),"
        " current_setting('autoload_known_extensions')"
    )
    with (
        open_emit(write_minimal_emit(emit_dir)) as emit,
        duckdb.connect(str(out)) as held,
    ):
        held.execute("SET TimeZone = 'Asia/Tokyo'")
        before = resource_settings(held)
        act(emit, out)
        assert resource_settings(held) == before
        assert held.execute(zone_sql).fetchone() == ("Asia/Tokyo",)
        assert held.execute(extensions_sql).fetchone() == (True, True)
    assert list(spill.iterdir()) == []


def test_refused_memory_limit_is_refused_beside_an_open_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A held file does not hide a FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT DuckDB
    refuses."""
    monkeypatch.setenv(TEMP_DIR_ENV, str(tmp_path / "spill"))
    monkeypatch.setenv(MEMORY_LIMIT_ENV, "not-a-size")
    database = str(tmp_path / "out.duckdb")
    with (
        duckdb.connect(database),
        pytest.raises(RuntimeEnvironmentError, match=MEMORY_LIMIT_ENV),
        configured_connection(database),
    ):
        pass


@pytest.mark.parametrize(
    ("act", "error_type", "label"),
    [
        pytest.param(
            write_empty_export, ExportRuntimeError, "output", id="write_duckdb"
        ),
        pytest.param(
            write_empty_window,
            ExportRuntimeError,
            "warehouse",
            id="write_duckdb_window",
        ),
        pytest.param(
            read_cursor_of, IncrementalCursorInvalid, "warehouse", id="read_cursor"
        ),
    ],
)
def test_open_failure_keeps_the_site_message(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    act: Callable[[Emit, Path], None],
    error_type: type[Exception],
    label: str,
) -> None:
    """A file DuckDB cannot open is refused with the site's own message,
    `failed to open <label> DuckDB at <path>: <DuckDB's error>`, chained to
    DuckDB's error."""
    monkeypatch.setenv(TEMP_DIR_ENV, str(tmp_path / "spill"))
    out = tmp_path / "out.duckdb"
    out.write_text("not a database")
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    with (
        open_emit(write_minimal_emit(emit_dir)) as emit,
        pytest.raises(error_type) as excinfo,
    ):
        act(emit, out)
    cause = excinfo.value.__cause__
    assert isinstance(cause, duckdb.Error)
    assert str(excinfo.value) == f"failed to open {label} DuckDB at {out}: {cause}"
