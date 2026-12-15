"""Tests for the emit connection's DuckDB memory limit and spill directory.

Verifies (Claim 53): FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT reaches the connection
and a query_batches cursor, and unset the measured default does;
FABULEXA_FORGE_DUCKDB_TEMP_DIR is the connection's temp_directory, and unset it
is the per-process directory under the system temp directory; two emits opened on one database in one process both
open and render alike; an invalid size and an uncreatable directory raise
RuntimeEnvironmentError. Then two DuckDB-metric tests: under a 10 MiB limit a
sort larger than the limit spills to the directory and reads through
query_batches equal to `query`; under a 1 MiB limit it fails with a
RunDatabaseError naming the memory-limit variable, on every read surface.

Each case opens its own database path: DuckDB refuses a second connection to
one database under a different configuration.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from _support.duckdb_introspect import reported_memory_limit

from fabulexa_forge.reader.emit import _DEFAULT_DUCKDB_MEMORY_LIMIT, Emit, open_emit
from fabulexa_forge.reader.errors import RunDatabaseError, RuntimeEnvironmentError

from ._emit_helpers import write_minimal_emit

if TYPE_CHECKING:
    from collections.abc import Callable

MEMORY_LIMIT_ENV = "FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT"
TEMP_DIR_ENV = "FABULEXA_FORGE_DUCKDB_TEMP_DIR"
THREADS_ENV = "FABULEXA_FORGE_DUCKDB_THREADS"

SETTINGS_SQL = (
    "SELECT current_setting('memory_limit'), current_setting('temp_directory')"
)
"""The two settings under test, as one row."""

LARGE_SORT_SQL = (
    "SELECT range, md5(CAST(range AS VARCHAR)) AS h FROM range(400000) ORDER BY h"
)
"""A sort of some 16 MiB of rows, larger than the limits these tests set."""

RENDER_SQL = (
    "SELECT forge_json_precision('{\"amount\": 1.005}', '{\"amount\": 2}',"
    " 'amount', 't')"
)
"""A call of the registered render function."""


def open_under(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    memory_limit: str | None,
    temp_dir: Path | None,
) -> Emit:
    """Open a fresh minimal emit under the given DuckDB environment.

    Args:
        tmp_path: The test's own directory; the emit is written beneath it.
        monkeypatch: Sets or clears the two variables.
        memory_limit: FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT, or None to unset it.
        temp_dir: FABULEXA_FORGE_DUCKDB_TEMP_DIR, or None to unset it.

    Returns:
        The open emit.
    """
    for name, value in ((MEMORY_LIMIT_ENV, memory_limit), (TEMP_DIR_ENV, temp_dir)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, str(value))
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    return open_emit(write_minimal_emit(emit_dir))


def settings(emit: Emit) -> tuple[tuple[object, ...], tuple[object, ...]]:
    """The settings row on the connection and on a query_batches cursor."""
    (connection,) = emit.query(SETTINGS_SQL, ())
    ((cursor,),) = emit.query_batches(SETTINGS_SQL, (), 1)
    return connection, cursor


def test_memory_limit_reaches_connection_and_cursor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The set limit is the connection's and a batched cursor's memory_limit."""
    with open_under(
        tmp_path, monkeypatch, memory_limit="20MiB", temp_dir=tmp_path / "spill"
    ) as emit:
        connection, cursor = settings(emit)
    expected = reported_memory_limit("20MiB")
    assert connection[0] == expected
    assert cursor[0] == expected


def test_unset_memory_limit_is_the_measured_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unset, the measured default is the connection's and a batched cursor's
    memory_limit."""
    with open_under(
        tmp_path, monkeypatch, memory_limit=None, temp_dir=tmp_path / "spill"
    ) as emit:
        connection, cursor = settings(emit)
    expected = reported_memory_limit(_DEFAULT_DUCKDB_MEMORY_LIMIT)
    assert connection[0] == expected
    assert cursor[0] == expected


def test_temp_dir_override_is_the_temp_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A set directory, absent before the open, is created and is the
    connection's and a batched cursor's temp_directory."""
    spill = tmp_path / "spill" / "nested"
    with open_under(tmp_path, monkeypatch, memory_limit=None, temp_dir=spill) as emit:
        connection, cursor = settings(emit)
    assert connection[1] == cursor[1] == str(spill)
    assert spill.is_dir()


def test_unset_temp_dir_is_the_per_process_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unset, the temp directory is `<gettempdir>/fabulexa-forge-duckdb-<pid>`
    and exists."""
    expected = Path(tempfile.gettempdir()) / f"fabulexa-forge-duckdb-{os.getpid()}"
    with open_under(tmp_path, monkeypatch, memory_limit=None, temp_dir=None) as emit:
        connection, _ = settings(emit)
    assert connection[1] == str(expected)
    assert expected.is_dir()


def test_two_emits_on_one_database_both_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second emit opened on the same database while the first is open
    opens, and both render the registered function alike."""
    with open_under(
        tmp_path, monkeypatch, memory_limit=None, temp_dir=tmp_path / "spill"
    ) as first:
        with open_emit(tmp_path / "emit") as second:
            assert first.query(RENDER_SQL, ()) == second.query(RENDER_SQL, ())


def test_invalid_memory_limit_raises_runtime_environment_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A size string DuckDB refuses raises RuntimeEnvironmentError naming the
    variable."""
    with pytest.raises(RuntimeEnvironmentError, match=MEMORY_LIMIT_ENV):
        open_under(
            tmp_path,
            monkeypatch,
            memory_limit="not-a-size",
            temp_dir=tmp_path / "spill",
        )


def test_uncreatable_temp_dir_raises_runtime_environment_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A directory beneath a regular file cannot be created and raises
    RuntimeEnvironmentError naming the variable."""
    blocker = tmp_path / "a-file"
    blocker.write_text("")
    with pytest.raises(RuntimeEnvironmentError, match=TEMP_DIR_ENV):
        open_under(tmp_path, monkeypatch, memory_limit=None, temp_dir=blocker / "spill")


def test_empty_temp_dir_raises_runtime_environment_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The variable set to the empty string raises RuntimeEnvironmentError
    naming the variable."""
    monkeypatch.setenv(TEMP_DIR_ENV, "")
    with pytest.raises(RuntimeEnvironmentError, match=f"{TEMP_DIR_ENV} must name"):
        open_emit(write_minimal_emit(tmp_path))


def test_sort_larger_than_the_limit_spills_and_completes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Under a 10 MiB limit, a larger sort read through query_batches spills
    files into the temp directory during the read and returns `query`'s rows.
    One DuckDB thread keeps the sort's working set within the limit."""
    monkeypatch.setenv(THREADS_ENV, "1")
    spill = tmp_path / "spill"
    with open_under(
        tmp_path, monkeypatch, memory_limit="10MiB", temp_dir=spill
    ) as emit:
        answer = emit.query_batches(LARGE_SORT_SQL, (), 1_000)
        batched = next(answer)
        spilled = list(spill.iterdir())
        batched.extend(row for batch in answer for row in batch)
        whole = emit.query(LARGE_SORT_SQL, ())
    assert spilled
    assert batched == whole


def read_by_query(emit: Emit, sql: str) -> object:
    """Read `sql` whole through `query`."""
    return emit.query(sql, ())


def read_by_query_arrow(emit: Emit, sql: str) -> object:
    """Read `sql` whole through `query_arrow`."""
    return emit.query_arrow(sql, ())


def read_by_query_typed(emit: Emit, sql: str) -> object:
    """Read `sql` whole through `query_typed`."""
    return emit.query_typed(sql, ())


def read_by_query_batches(emit: Emit, sql: str) -> object:
    """Pull the first batch of `sql` through `query_batches`."""
    return next(emit.query_batches(sql, (), 10_000))


@pytest.mark.parametrize(
    "read",
    [read_by_query, read_by_query_arrow, read_by_query_typed, read_by_query_batches],
)
def test_out_of_memory_names_the_memory_limit_variable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    read: Callable[[Emit, str], object],
) -> None:
    """Under a 1 MiB limit the sort fails on every read surface with a
    RunDatabaseError whose message names FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT."""
    with open_under(
        tmp_path, monkeypatch, memory_limit="1MiB", temp_dir=tmp_path / "spill"
    ) as emit:
        with pytest.raises(RunDatabaseError, match=MEMORY_LIMIT_ENV):
            read(emit, LARGE_SORT_SQL)
