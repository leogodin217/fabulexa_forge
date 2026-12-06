"""Tests for `connect_configured` and the reader's public out-of-memory translation.

Verifies: a configured connection's `threads` and `memory_limit` equal the emit
connection's, unset and set, and its `temp_directory` is a fresh `conn-<n>-*`
subdirectory of the emit connection's (the process spill directory), never shared
by two connections and registered for removal at exit; a spill subdirectory that
cannot be created is refused naming FABULEXA_FORGE_DUCKDB_TEMP_DIR; an environment
value `open_emit` refuses is refused with the same error and message; a database file
is created and opened read-write; `run_database_error` appends the sentence the
emit connection's out-of-memory error carries.
"""

from __future__ import annotations

import atexit
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import duckdb
import pytest
from _support.duckdb_introspect import emit_resource_settings, resource_settings

from fabulexa_forge.reader import (
    RunDatabaseError,
    RuntimeEnvironmentError,
    connect_configured,
    open_emit,
    run_database_error,
)
from fabulexa_forge.reader.emit import _OUT_OF_MEMORY_SENTENCE

from ._emit_helpers import write_minimal_emit

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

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
    exit_registrations: _ExitRegistrations,
    environment: dict[str, str | None],
) -> None:
    """`threads` and `memory_limit` equal the emit connection's, and the spill
    directory is a `conn-<n>-*` subdirectory of the emit connection's."""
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
    conn = connect_configured(":memory:")
    try:
        threads, memory_limit, spill_dir = resource_settings(conn)
    finally:
        conn.close()
    assert (threads, memory_limit) == (emit_threads, emit_memory_limit)
    assert spill_dir.parent == process_spill_dir
    assert spill_dir.name.startswith("conn-")
    if threads_variable is not None:
        assert threads == int(threads_variable)
    for call in exit_registrations.calls:
        if call.args == (spill_dir,):
            call.func(*call.args, **call.kwargs)


def test_each_connection_gets_a_fresh_subdirectory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two configured connections open each in its own, newly created
    subdirectory of the process spill directory, never the same one."""
    spill = tmp_path / "spill"
    monkeypatch.setenv(TEMP_DIR_ENV, str(spill))
    first = connect_configured(":memory:")
    second = connect_configured(":memory:")
    try:
        first_dir = resource_settings(first)[2]
        second_dir = resource_settings(second)[2]
    finally:
        first.close()
        second.close()
    assert first_dir != second_dir
    assert first_dir.parent == second_dir.parent == spill
    assert first_dir.is_dir()
    assert second_dir.is_dir()
    assert sorted(spill.iterdir()) == sorted([first_dir, second_dir])


def test_subdirectory_is_registered_for_removal_at_exit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    exit_registrations: _ExitRegistrations,
) -> None:
    """The open registers exactly one exit hook; running it removes the
    connection's subdirectory and leaves the user's spill directory in place."""
    spill = tmp_path / "spill"
    spill.mkdir()
    monkeypatch.setenv(TEMP_DIR_ENV, str(spill))
    conn = connect_configured(":memory:")
    try:
        spill_dir = resource_settings(conn)[2]
    finally:
        conn.close()
    (registration,) = exit_registrations.calls
    assert spill_dir.is_dir()
    registration.func(*registration.args, **registration.kwargs)
    assert not spill_dir.exists()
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
        with pytest.raises(RuntimeEnvironmentError) as excinfo:
            connect_configured(":memory:")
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
    the same message, from `connect_configured`."""
    if name != TEMP_DIR_ENV:
        monkeypatch.setenv(TEMP_DIR_ENV, str(tmp_path / "spill"))
    monkeypatch.setenv(name, value if isinstance(value, str) else value(tmp_path))
    with pytest.raises(RuntimeEnvironmentError) as from_open_emit:
        open_minimal_emit(tmp_path)
    with pytest.raises(RuntimeEnvironmentError) as from_configured:
        connect_configured(":memory:")
    assert str(from_configured.value) == str(from_open_emit.value)
    assert name in str(from_configured.value)


def test_database_file_is_created_read_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An absent database path is created, written to, and holds what was
    written once closed."""
    monkeypatch.setenv(TEMP_DIR_ENV, str(tmp_path / "spill"))
    db_path = tmp_path / "out.duckdb"
    conn = connect_configured(str(db_path))
    try:
        conn.execute("CREATE TABLE t AS SELECT 7 AS x")
    finally:
        conn.close()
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
    conn = connect_configured(":memory:")
    try:
        with pytest.raises(duckdb.OutOfMemoryException) as out_of_memory:
            conn.execute(LARGE_SORT_SQL).fetchall()
    finally:
        conn.close()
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
