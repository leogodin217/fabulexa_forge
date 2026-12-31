"""Emit I/O layer for fabulexa_forge.reader.

Provides open_emit (file-location, JSON-parse, Sidecar.from_raw delegation,
read-only DuckDB open), the Emit handle (query, probe, probe_author_query, query_typed,
query_typed_batches, query_batches, register_staged, close, context manager),
and configured_connection (any other DuckDB database under the emit connection's
resource settings).
"""

from __future__ import annotations

import atexit
import dataclasses
import hashlib
import itertools
import json
import os
import re
import shutil
import tempfile
from contextlib import ExitStack, contextmanager, nullcontext
from pathlib import Path
from typing import TYPE_CHECKING, Final, cast

if TYPE_CHECKING:
    from collections.abc import Generator, Iterable, Iterator

    import duckdb as _duckdb
    import pyarrow

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.reader.staging import StagedRelation

from fabulexa_forge._sql import (
    BOOL_TEXT_UNMATCHED_MARK,
    DURATION_NOT_WHOLE_MARK,
    register_render_functions,
)
from fabulexa_forge.errors import (
    BoolTextUnmatched,
    DurationNotWhole,
    ExportRuntimeError,
)
from fabulexa_forge.reader.carriage import (
    CarriedBatches,
    CarriedTable,
    carry_query,
    carry_query_batches,
)
from fabulexa_forge.reader.errors import (
    EmitNotFoundError,
    RunDatabaseError,
    RuntimeEnvironmentError,
    SidecarParseError,
)
from fabulexa_forge.reader.sidecar import Sidecar
from fabulexa_forge.reader.staging import (
    STAGED_SCHEMA_PREFIX,
    StagingStore,
    author_setting,
)

_BASE_JSON = "base.json"
_RUN_DUCKDB = "run.duckdb"
_DUCKDB_THREADS_ENV = "FABULEXA_FORGE_DUCKDB_THREADS"
_DEFAULT_DUCKDB_THREADS = 4
_DUCKDB_MEMORY_LIMIT_ENV = "FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT"
_DEFAULT_DUCKDB_MEMORY_LIMIT = "3GiB"
"""The highest rung (3GiB) at which every measured run on both real emits peaked
under 4 GiB, at the default thread cap under THP `madvise`, measured 2026-12-04."""
_DUCKDB_TEMP_DIR_ENV = "FABULEXA_FORGE_DUCKDB_TEMP_DIR"
_DUCKDB_TEMP_DIR_PREFIX = "fabulexa-forge-duckdb-"
_CONNECTION_SPILL_PREFIX = "conn-"
_QUERY_BATCHES_FAILED = "query_batches failed"
_QUERY_TYPED_BATCHES_FAILED = "query_typed_batches failed"
_OUT_OF_MEMORY_SENTENCE = (
    f"DuckDB could not finish within its memory limit; set "
    f"{_DUCKDB_MEMORY_LIMIT_ENV} to a larger DuckDB size string."
)

_PYTHON_TRACE_RE = re.compile(r"\n\nAt:\n(?:  .+\(\d+\): .+\n)+\Z")
"""The trace DuckDB ends its message with when a registered Python function raises:
`At:`, then one `<path>(<line>): <function>` line per frame."""

_VALUE_REFUSALS: "dict[str, type[DurationNotWhole] | type[BoolTextUnmatched]]" = {
    f"Invalid Input Error: {DURATION_NOT_WHOLE_MARK}": DurationNotWhole,
    f"Invalid Input Error: {BOOL_TEXT_UNMATCHED_MARK}": BoolTextUnmatched,
}
"""How DuckDB's message of an error a rendering raises to refuse a value starts
(`render_duration_expr`, `render_bool_parse_expr`), and the author's error it is."""

# Per-process spill directories already scheduled for removal at exit.
_REMOVE_AT_EXIT: set[Path] = set()

# The spill subdirectories of the configured connections open now: one entry per
# open `configured_connection`, removed (from disk and here) when it closes, and
# whatever remains removed at exit by one hook (`_remove_live_spill_dirs`).
_LIVE_SPILL_DIRS: set[Path] = set()
_live_spill_hook_registered = False

# Numbers each configured connection's spill subdirectory, per process.
_CONNECTION_NUMBERS = itertools.count(1)


def _locate_artifacts(emit_dir: Path) -> tuple[Path, Path]:
    """Locate base.json and run.duckdb within emit_dir.

    Args:
        emit_dir: Directory expected to contain the two artifacts.

    Returns:
        A (base_json_path, run_duckdb_path) pair.

    Raises:
        EmitNotFoundError: emit_dir, base.json, or run.duckdb is absent.
    """
    if not emit_dir.exists():
        raise EmitNotFoundError(f"emit directory not found: {emit_dir}")

    base_json_path = emit_dir / _BASE_JSON
    if not base_json_path.exists():
        raise EmitNotFoundError(f"base.json not found in emit directory: {emit_dir}")

    run_duckdb_path = emit_dir / _RUN_DUCKDB
    if not run_duckdb_path.exists():
        raise EmitNotFoundError(f"run.duckdb not found in emit directory: {emit_dir}")

    return base_json_path, run_duckdb_path


def _parse_base_json(base_json_path: Path) -> dict[str, object]:
    """Parse base.json from disk into a raw mapping.

    Args:
        base_json_path: Path to base.json.

    Returns:
        The parsed JSON object as a dict.

    Raises:
        SidecarParseError: base.json is not valid JSON.
    """
    try:
        text = base_json_path.read_text(encoding="utf-8")
        result = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SidecarParseError(f"base.json is not valid JSON: {exc}") from exc
    return cast(dict[str, object], result)


def _duckdb_threads() -> int:
    """Return the DuckDB thread count for the emit connection.

    `_DEFAULT_DUCKDB_THREADS` unless `FABULEXA_FORGE_DUCKDB_THREADS` is set. Peak
    memory grows with DuckDB's thread count, and DuckDB's own default is the
    machine's core count, so the cap keeps an export's peak a property of the
    export rather than of the machine. Output does not depend on it.

    Returns:
        A positive thread count.

    Raises:
        RuntimeEnvironmentError: The variable is set to anything but a positive
            decimal integer.
    """
    raw = os.environ.get(_DUCKDB_THREADS_ENV)
    if raw is None:
        return _DEFAULT_DUCKDB_THREADS
    if not (raw.isascii() and raw.isdigit() and int(raw) >= 1):
        raise RuntimeEnvironmentError(
            f"{_DUCKDB_THREADS_ENV} must be a positive integer, got {raw!r}"
        )
    return int(raw)


def _duckdb_memory_limit() -> str:
    """Return the DuckDB memory limit for the emit connection.

    `FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT` when set, else
    `_DEFAULT_DUCKDB_MEMORY_LIMIT` (3GiB, the measured rung: every measured run
    on both real emits peaked under 4 GiB under THP `madvise`, 2026-12-04). The
    value is a DuckDB size string, passed through verbatim. Read at every open,
    like the thread cap.

    Returns:
        The size string to pass as `memory_limit`.
    """
    return os.environ.get(_DUCKDB_MEMORY_LIMIT_ENV, _DEFAULT_DUCKDB_MEMORY_LIMIT)


def _duckdb_temp_dir() -> Path:
    """Return the DuckDB spill directory for the emit connection.

    `FABULEXA_FORGE_DUCKDB_TEMP_DIR` when set (created if absent), else
    `<tempfile.gettempdir()>/fabulexa-forge-duckdb-<pid>`, created on the
    process's first open and removed at process exit (one `atexit`
    registration per process). Never beside the emit.

    Returns:
        An existing directory.

    Raises:
        RuntimeEnvironmentError: The directory cannot be created, or the
            variable is set to the empty string.
    """
    raw = os.environ.get(_DUCKDB_TEMP_DIR_ENV)
    if raw == "":
        raise RuntimeEnvironmentError(f"{_DUCKDB_TEMP_DIR_ENV} must name a directory")
    if raw is None:
        path = Path(tempfile.gettempdir()) / f"{_DUCKDB_TEMP_DIR_PREFIX}{os.getpid()}"
    else:
        path = Path(raw)
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RuntimeEnvironmentError(
            f"DuckDB spill directory {str(path)!r} could not be created "
            f"(set {_DUCKDB_TEMP_DIR_ENV} to a writable directory): {exc}"
        ) from exc
    if raw is None and path not in _REMOVE_AT_EXIT:
        atexit.register(shutil.rmtree, path, ignore_errors=True)
        _REMOVE_AT_EXIT.add(path)
    return path


_NO_EXTENSIONS: Final = {
    "autoinstall_known_extensions": False,
    "autoload_known_extensions": False,
}
"""DuckDB's own default downloads and loads an extension as soon as a statement names
something of it: the result would depend on the machine's home folder and its internet
connection. What DuckDB's Python package has built in (JSON, time zones) is no such
extension."""


@dataclasses.dataclass(frozen=True)
class _DuckDBSettings:
    """The three resource settings every reader-opened DuckDB connection carries."""

    threads: int
    memory_limit: str
    temp_directory: Path

    def config(self) -> dict[str, str | int | bool]:
        """The settings as a `duckdb.connect` config mapping, `_NO_EXTENSIONS` with
        them."""
        return {
            **_NO_EXTENSIONS,
            "threads": self.threads,
            "temp_directory": str(self.temp_directory),
            "memory_limit": self.memory_limit,
        }


def _duckdb_settings() -> _DuckDBSettings:
    """Build the emit connection's DuckDB settings from the environment.

    The one settings builder: `_open_duckdb_readonly` and `configured_connection`
    both read through it, so every reader-opened connection carries the same
    thread cap, memory limit and spill directory, with the same refusals.

    Returns:
        The thread cap, the memory limit and the process spill directory.

    Raises:
        RuntimeEnvironmentError: FABULEXA_FORGE_DUCKDB_THREADS is set but is not
            a positive integer; FABULEXA_FORGE_DUCKDB_TEMP_DIR is set to the
            empty string; or the spill directory cannot be created.
    """
    return _DuckDBSettings(
        threads=_duckdb_threads(),
        memory_limit=_duckdb_memory_limit(),
        temp_directory=_duckdb_temp_dir(),
    )


def _connection_spill_dir(process_spill_dir: Path) -> Path:
    """Create the next configured connection's own spill subdirectory.

    `<process_spill_dir>/conn-<n>-<random>`, `n` a per-process counter, created
    atomically now (`tempfile.mkdtemp`, so a name is never shared, even with another
    process spilling into the same user-set directory) and entered in
    `_LIVE_SPILL_DIRS` until `_release_spill_dir`. The process's first call
    registers `_remove_live_spill_dirs` at exit, its only registration.

    Args:
        process_spill_dir: The process spill directory (`_duckdb_temp_dir`).

    Returns:
        The created subdirectory.

    Raises:
        RuntimeEnvironmentError: The subdirectory cannot be created.
    """
    global _live_spill_hook_registered
    prefix = f"{_CONNECTION_SPILL_PREFIX}{next(_CONNECTION_NUMBERS)}-"
    try:
        path = Path(tempfile.mkdtemp(prefix=prefix, dir=process_spill_dir))
    except OSError as exc:
        raise RuntimeEnvironmentError(
            f"DuckDB spill subdirectory {prefix}* under {str(process_spill_dir)!r} "
            "could not be created "
            f"(set {_DUCKDB_TEMP_DIR_ENV} to a writable directory): {exc}"
        ) from exc
    if not _live_spill_hook_registered:
        atexit.register(_remove_live_spill_dirs)
        _live_spill_hook_registered = True
    _LIVE_SPILL_DIRS.add(path)
    return path


def _release_spill_dir(path: Path) -> None:
    """Remove a configured connection's spill subdirectory from disk and from
    `_LIVE_SPILL_DIRS`."""
    shutil.rmtree(path, ignore_errors=True)
    _LIVE_SPILL_DIRS.discard(path)


def _remove_live_spill_dirs() -> None:
    """Release every spill subdirectory still live (the exit hook)."""
    for path in sorted(_LIVE_SPILL_DIRS):
        _release_spill_dir(path)


def _memory_limit_refused(memory_limit: str) -> bool:
    """Report whether DuckDB refuses `memory_limit` as a size string.

    Probed on a throwaway in-memory database, so a refused limit is told
    apart from an unreadable database file without parsing DuckDB's messages.

    Args:
        memory_limit: The size string in force (the variable or the default).

    Returns:
        True when DuckDB refuses the string.
    """
    import duckdb

    try:
        duckdb.connect(":memory:", config={"memory_limit": memory_limit}).close()
    except duckdb.Error:
        return True
    return False


def _raise_if_memory_limit_refused(memory_limit: str, exc: Exception) -> None:
    """Raise the refusal of FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT when it caused `exc`.

    Args:
        memory_limit: The size string the failed connect carried.
        exc: The connect failure.

    Raises:
        RuntimeEnvironmentError: DuckDB refuses `memory_limit` as a size string.
    """
    if _memory_limit_refused(memory_limit):
        raise RuntimeEnvironmentError(
            f"{_DUCKDB_MEMORY_LIMIT_ENV} must be a DuckDB size string, "
            f"got {memory_limit!r}"
        ) from exc


def run_database_error(
    prefix: str, exc: Exception
) -> RunDatabaseError | DurationNotWhole | BoolTextUnmatched:
    """Build the error for a failed DuckDB statement or fetch.

    The reader's one translation of a DuckDB failure: an out-of-memory error
    carries one appended sentence naming FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT, and
    an error raised in a registered Python function loses the trace of local
    paths DuckDB appends to it (the chained `exc` still holds it). An error a
    rendering raises to refuse a value (`_VALUE_REFUSALS`) is the author's, in its
    own words, without the prefix. Public
    so a connection opened by `configured_connection` reports running out of memory
    exactly as the emit connection does.

    Args:
        prefix: The failing surface, leading the message.
        exc: The DuckDB failure.

    Returns:
        The error to raise from `exc`.
    """
    import duckdb

    for start, refusal in _VALUE_REFUSALS.items():
        if str(exc).startswith(start):
            return refusal(str(exc).removeprefix(start))
    message = f"{prefix}: {_PYTHON_TRACE_RE.sub('', str(exc))}"
    if isinstance(exc, duckdb.OutOfMemoryException):
        message = f"{message}\n{_OUT_OF_MEMORY_SENTENCE}"
    return RunDatabaseError(message)


_INITIAL_ZONE_SQL: Final = "SET TimeZone = 'UTC'"
"""The zone every connection of the reader starts in. DuckDB's own default is the
host's, which would make a TIMESTAMPTZ's text, and the instant a text without an
offset names, differ by machine."""


def _open_duckdb_readonly(run_duckdb_path: Path) -> "_duckdb.DuckDBPyConnection":
    """Open run.duckdb read-only under the emit connection's DuckDB settings.

    The connect config carries the capped thread count, the spill directory,
    and the memory limit (`_duckdb_settings`), and lets DuckDB neither install nor
    load an extension (`_NO_EXTENSIONS`). The session starts in UTC
    (`_INITIAL_ZONE_SQL`).

    Args:
        run_duckdb_path: Path to run.duckdb.

    Returns:
        An open read-only DuckDB connection.

    Raises:
        RuntimeEnvironmentError: FABULEXA_FORGE_DUCKDB_THREADS is set but is not
            a positive integer; FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT is set to a
            size string DuckDB refuses; or the spill directory cannot be
            created.
        RunDatabaseError: run.duckdb is present but not a readable DuckDB database.
    """
    import duckdb

    settings = _duckdb_settings()
    try:
        conn = duckdb.connect(
            str(run_duckdb_path), read_only=True, config=settings.config()
        )
        conn.execute(_INITIAL_ZONE_SQL)
    except Exception as exc:
        _raise_if_memory_limit_refused(settings.memory_limit, exc)
        raise RunDatabaseError(
            f"run.duckdb could not be opened as a DuckDB database: {exc}"
        ) from exc
    return conn


def _connect_read_write(
    database: str, settings: _DuckDBSettings
) -> "_duckdb.DuckDBPyConnection":
    """Connect to a database under `settings`, or beside this process's own
    open connection to the same file.

    DuckDB shares one instance per file within a process and refuses a second
    connection whose configuration differs from the instance's. A caller that
    holds the file open under DuckDB's defaults set its resources: forge joins
    that instance as it is, changing none of its settings.

    Args:
        database: ":memory:" or a database file's path.
        settings: The settings an instance this call opens carries.

    Returns:
        An open read-write connection.

    Raises:
        duckdb.Error: The database cannot be opened, or the process holds it
            open under a configuration of its own, or read-only.
    """
    import duckdb

    try:
        return duckdb.connect(database, config=settings.config())
    except duckdb.ConnectionException:
        return duckdb.connect(database)


@contextmanager
def configured_connection(
    database: str,
) -> "Iterator[_duckdb.DuckDBPyConnection]":
    """Open a DuckDB database under the reader's three resource settings, for
    the length of the `with` block.

    The thread cap, memory limit and spill directory `open_emit` applies to the
    emit connection, read from the same environment variables, with the same
    defaults and the same refusals (one shared builder; `_open_duckdb_readonly`
    uses it too). The connection spills into its own subdirectory of the
    process spill directory (`conn-<n>-<random>`, `n` a per-process counter),
    created atomically on open, so two configured connections never share spill
    files. On leaving the block the connection is closed and its subdirectory
    removed, so what the process keeps is bounded by the connections open at
    once; one exit hook removes those still open at process exit. No setting
    changes what a statement returns. As on the emit connection, DuckDB neither
    installs nor loads an extension (`_NO_EXTENSIONS`). The session starts in UTC
    (`_INITIAL_ZONE_SQL`).

    A file this process already holds open under DuckDB's defaults is opened
    beside that connection, under its resources and not the reader's
    (`_connect_read_write`).

    Args:
        database: ":memory:" for an in-memory instance, or the path of a
            database file to create or open read-write.

    Yields:
        An open connection with `threads`, `memory_limit` and `temp_directory`
        set, unless the process already held the file open.

    Raises:
        RuntimeEnvironmentError: An environment variable carries a value
            `open_emit` would refuse, or the subdirectory cannot be created.
        ExportRuntimeError: The database file cannot be created or opened;
            DuckDB's error is its cause.
    """
    settings = _duckdb_settings()
    spill_dir = _connection_spill_dir(settings.temp_directory)
    try:
        settings = dataclasses.replace(settings, temp_directory=spill_dir)
        try:
            conn = _connect_read_write(database, settings)
            conn.execute(_INITIAL_ZONE_SQL)
        except Exception as exc:
            _raise_if_memory_limit_refused(settings.memory_limit, exc)
            raise ExportRuntimeError(
                f"failed to open DuckDB database at {database}: {exc}"
            ) from exc
        try:
            yield conn
        finally:
            conn.close()
    finally:
        _release_spill_dir(spill_dir)


def _open_batch_cursor(
    conn: "_duckdb.DuckDBPyConnection",
    sql: str,
    parameters: tuple[object, ...],
) -> "_duckdb.DuckDBPyConnection":
    """Open a cursor on `conn`'s database, copy the session zone, execute `sql`.

    A DuckDB cursor does not inherit its connection's session settings, so the
    connection's `TimeZone` is read and set on the cursor before executing
    (reader.md § The session-zone pin).

    Args:
        conn: The emit's connection.
        sql: A read-only SELECT against run.duckdb.
        parameters: Positional bind parameters.

    Returns:
        The cursor, its statement executed and ready to fetch.

    Raises:
        RunDatabaseError: The connection is closed or the statement fails.
    """
    try:
        zone_row = conn.execute("SELECT current_setting('TimeZone')").fetchone()
        cursor = conn.cursor()
    except Exception as exc:
        raise run_database_error(_QUERY_BATCHES_FAILED, exc) from exc
    try:
        cursor.execute(f"SET TimeZone = '{cast(tuple[str], zone_row)[0]}'")
        cursor.execute(sql, list(parameters))
    except Exception as exc:
        cursor.close()
        raise run_database_error(_QUERY_BATCHES_FAILED, exc) from exc
    return cursor


def _iter_batches(
    conn: "_duckdb.DuckDBPyConnection",
    sql: str,
    parameters: tuple[object, ...],
    batch_rows: int,
) -> "Generator[list[tuple[object, ...]], None, None]":
    """Yield `sql`'s rows in non-empty batches from a cursor of its own.

    Nothing runs until the first pull. The cursor is closed on exhaustion,
    on the generator's close, or at its collection.

    Args:
        conn: The emit's connection.
        sql: A read-only SELECT against run.duckdb.
        parameters: Positional bind parameters.
        batch_rows: The most rows per batch.

    Yields:
        Row batches of at most `batch_rows` tuples.

    Raises:
        RunDatabaseError: The statement or a fetch fails, or the connection
            was closed before the pull.
    """
    cursor = _open_batch_cursor(conn, sql, parameters)
    try:
        while True:
            try:
                batch = cursor.fetchmany(batch_rows)
            except Exception as exc:
                raise run_database_error(_QUERY_BATCHES_FAILED, exc) from exc
            if not batch:
                return
            yield cast(list[tuple[object, ...]], batch)
    finally:
        cursor.close()


def _fetched_batches(
    batches: "Iterator[pyarrow.RecordBatch]",
) -> "Generator[pyarrow.RecordBatch, None, None]":
    """`batches`, a fetch that fails raised as RunDatabaseError."""
    try:
        yield from batches
    except Exception as exc:
        raise run_database_error(_QUERY_TYPED_BATCHES_FAILED, exc) from exc


class Emit:
    """An open base-layer emit: a typed Sidecar plus a read-only DuckDB connection.

    The single sanctioned path to run.duckdb and base.json. A context manager;
    closing releases the connection. Read-only — the reader never mutates the emit.
    Every read reports a failed statement through `run_database_error`: a
    RunDatabaseError, or the DurationNotWhole or BoolTextUnmatched the statement
    itself raised.
    """

    def __init__(
        self,
        sidecar: Sidecar,
        emit_dir: Path,
        conn: "_duckdb.DuckDBPyConnection",
    ) -> None:
        self._sidecar = sidecar
        self._emit_dir = emit_dir
        self._conn = conn
        self._closed = False
        self._staging = StagingStore()

    @property
    def sidecar(self) -> Sidecar:
        """The typed sidecar for this emit."""
        return self._sidecar

    @property
    def emit_dir(self) -> Path:
        """The directory this emit was opened from."""
        return self._emit_dir

    def query(
        self,
        sql: str,
        parameters: tuple[object, ...],
    ) -> list[tuple[object, ...]]:
        """Execute a read-only SQL query against run.duckdb and return all rows.

        The sanctioned execution surface over the emit's DuckDB. Values are returned
        exactly as the DuckDB Python client yields them — no type transformation.

        Args:
            sql: A read-only SQL statement (SELECT / catalog introspection).
            parameters: Positional bind parameters; the empty tuple when none.

        Returns:
            All result rows as tuples, in the query's result order.

        Raises:
            RunDatabaseError: The statement fails to execute against run.duckdb.
                The connection is read-only, so a non-read statement (DML/DDL) is
                rejected by DuckDB and surfaces here. DuckDB's out-of-memory
                error carries one appended sentence naming
                FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT. Refused before it runs when
                it names a staged relation not registered (`register_staged`).
        """
        return self._rows(sql, parameters, consumes=True)

    def probe(
        self,
        sql: str,
        parameters: tuple[object, ...],
    ) -> list[tuple[object, ...]]:
        """Execute a read-only SQL query as `query` does, without consuming what
        it reads.

        A single-read relation the statement reads is built if it is not yet and
        kept for the statement that consumes it (as a DESCRIBE keeps it): the
        range guard aggregates a staged guarded part this way before the write
        that reads it (`exporters.date_dimension.check_date_refs_in_range`).

        Args:
            sql: A read-only SQL statement.
            parameters: Positional bind parameters; the empty tuple when none.

        Returns:
            All result rows as tuples, in the query's result order.

        Raises:
            RunDatabaseError: As `query`.
        """
        return self._rows(sql, parameters, consumes=False)

    def probe_author_query(self, sql: str) -> list[tuple[object, ...]]:
        """Execute a statement that holds an author's query, as `probe` does, on one
        thread and with the bundle's tables out of its reach (`author_setting`).

        For what is asked of the query beside its answer, such as a DESCRIBE; the
        answer itself is a staged relation (`StagedRelation.author_query`).

        Args:
            sql: A read-only SQL statement.

        Returns:
            All result rows as tuples, in the statement's result order.

        Raises:
            RunDatabaseError: As `query`; also when `sql` names a table of the bundle.
        """
        return self._rows(sql, (), consumes=False, author_query=True)

    def _rows(
        self,
        sql: str,
        parameters: tuple[object, ...],
        consumes: bool,
        author_query: bool = False,
    ) -> list[tuple[object, ...]]:
        """The one body of `query`, `probe` and `probe_author_query`: run `sql` under
        the staging store's read (`StagingStore.reading`, `consumes` as given), fetch
        every row. `author_setting` holds for `sql` alone, not for what it reads, which
        is built before."""
        try:
            with (
                self._staging.reading(self._conn, sql, consumes),
                author_setting(self._conn) if author_query else nullcontext(),
            ):
                rows = self._conn.execute(sql, list(parameters)).fetchall()
        except Exception as exc:
            raise run_database_error("query failed", exc) from exc
        return cast(list[tuple[object, ...]], rows)

    def query_typed(
        self,
        sql: str,
        parameters: tuple[object, ...],
    ) -> CarriedTable:
        """Execute a read-only SELECT and return its result with each column's
        DuckDB type (`carry_query` on the emit's connection).

        The sanctioned columnar read surface over the emit's DuckDB, alongside
        the row-tuple `query`.

        Args:
            sql: A read-only SELECT against run.duckdb.
            parameters: Positional bind parameters; the empty tuple when none.

        Returns:
            The result, typed at zero rows. A column of a type Arrow cannot
            return holds its DuckDB text, its field naming the type.

        Raises:
            RunDatabaseError: The statement fails, DuckDB refuses to describe
                it, or a column's type cannot be carried (`survives_arrow`).
                DuckDB's out-of-memory error carries one appended sentence
                naming FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT. Refused before it
                runs when it names a staged relation not registered
                (`register_staged`).
        """
        try:
            with self._staging.reading(self._conn, sql, consumes=True):
                return carry_query(self._conn, sql, parameters)
        except Exception as exc:
            raise run_database_error("query_typed failed", exc) from exc

    @contextmanager
    def query_typed_batches(
        self,
        sql: str,
        parameters: tuple[object, ...],
        batch_rows: int,
    ) -> "Generator[CarriedBatches, None, None]":
        """Execute a read-only SELECT and stream its result as typed Arrow record
        batches (`carry_query_batches` on the emit's connection).

        `query_typed`, a batch at a time: the same columns, types and rows in
        the same order, at most `batch_rows` rows per batch, one batch held at a
        time. Unlike `query_batches` the statement runs on the emit's own
        connection under the staging store's read (`StagingStore.reading`), so
        it reads staged relations as `query_typed` does; a single-read relation
        it reads is dropped once the body exits. The emit's connection is busy
        until then: no other statement may run on this emit (or a
        `with_sidecar` view of it) inside the body.

        Args:
            sql: A read-only SELECT against run.duckdb.
            parameters: Positional bind parameters; the empty tuple when none.
            batch_rows: The most rows per batch; a positive integer.

        Yields:
            The carried batches.

        Raises:
            RunDatabaseError: As `query_typed`, at entry; a fetch that fails
                raises it from the pull.
        """
        with ExitStack() as stack:
            try:
                stack.enter_context(
                    self._staging.reading(self._conn, sql, consumes=True)
                )
                carried = stack.enter_context(
                    carry_query_batches(self._conn, sql, parameters, batch_rows)
                )
            except Exception as exc:
                raise run_database_error(_QUERY_TYPED_BATCHES_FAILED, exc) from exc
            yield dataclasses.replace(
                carried, batches=_fetched_batches(carried.batches)
            )

    def query_batches(
        self,
        sql: str,
        parameters: tuple[object, ...],
        batch_rows: int,
    ) -> "Generator[list[tuple[object, ...]], None, None]":
        """Execute a read-only SELECT and yield its rows in batches, on its own cursor.

        The batched read surface over the emit's DuckDB, beside the row-tuple
        `query` and the columnar `query_typed`. Lazy: nothing executes until
        the first batch is pulled. The statement then
        runs on a cursor opened for this call alone on the emit's database, so
        several batched answers read concurrently and the emit's own
        connection stays free for `query`. Rows
        and values are exactly what `query` returns for the same statement, in the
        statement's result order, at most `batch_rows` per batch; the last batch
        may be shorter and no batch is empty. The cursor opens at the first pull
        and runs under the emit connection's session state as it stands then:
        the registered render functions, and the connection's session zone,
        which this call copies onto the cursor (`SET TimeZone`) before executing
        (a DuckDB cursor does not inherit session settings; reader.md § The
        session-zone pin). The
        cursor is closed when the answer is exhausted, when the iterator is
        closed, or when it is collected; closing or collecting an answer after
        the emit was closed does nothing and raises nothing.

        Args:
            sql: A read-only SELECT against run.duckdb.
            parameters: Positional bind parameters; the empty tuple when none.
            batch_rows: The most rows per batch; a positive integer.

        Returns:
            A generator of row batches, each a non-empty list of tuples;
            closing it releases the cursor.

        Raises:
            RunDatabaseError: The statement fails to execute or a fetch fails
                (raised from the pull that failed), or the emit was closed
                before that pull. DuckDB's out-of-memory error carries one
                appended sentence naming FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT.
                Refused before it runs, at this call, when `sql` names a staged
                relation: a batched cursor is its own connection and cannot see
                the emit connection's temporary tables (no shipped caller does;
                the streaming engine and tier-1 playback read physical tables).
        """
        if STAGED_SCHEMA_PREFIX in sql:
            raise RunDatabaseError(
                f"{_QUERY_BATCHES_FAILED}: a batched read cannot see a staged "
                "relation (a temporary table of the emit's own connection)"
            )
        return _iter_batches(self._conn, sql, parameters, batch_rows)

    def with_sidecar(self, sidecar: Sidecar) -> "Emit":
        """Present `sidecar` over this emit's open connection.

        The reader's one composition for a derived sidecar view (the
        derivations layer's truncated tape): the view shares this emit's
        connection and lifetime — read from, never closed by its holder —
        and its staged relations (`register_staged`): a relation registered or
        built through either is so for both.

        Args:
            sidecar: The sidecar the view presents.

        Returns:
            An Emit over the same connection with `sidecar` as its sidecar.
        """
        view = Emit(sidecar=sidecar, emit_dir=self._emit_dir, conn=self._conn)
        view._staging = self._staging
        return view

    def register_staged(self, relations: "Iterable[StagedRelation]") -> None:
        """Make relations stageable on this emit's connection; build none of them yet.

        A registered relation is built (its statements run, in order) the first time a
        statement run through `query` or `query_typed` names it, and only then: a
        compile that wraps every base table names only those its query reads, so an ask
        builds only what it reads. A relation whose statements name other registered
        relations (the event log's arms over a horizon's) is built after them.
        Registration is shared with every `with_sidecar` view of this emit. Registering
        a name already registered with the same statements does nothing but use its
        horizon.

        Registrations live and die with their horizon. Registering or reading a horizon
        relation uses its horizon (the most recently used). A registration holds the
        two most recently used horizons besides every horizon it names, evicting the
        others; a statement evicts nothing, so it never loses a horizon it reads.
        Evicting a horizon drops its built tables and forgets its registrations (and
        every registered relation whose statements read one). A single-read relation
        is dropped and forgotten once the first statement that reads it has completed
        (a DESCRIBE and a `probe` excluded). A relation with neither a horizon nor a
        single read is kept until `close`: it is the same at every moment, so there is
        one of it however many asks read it. So what is registered and built is
        bounded by the held horizons, never by the number of asks. Every staged
        table is temporary to this connection and goes with it at `close`. No
        setting changes what a statement returns: a statement over staged relations
        returns exactly the rows, in exactly the order, of the same statement over
        their recipes.

        Held SQL: a statement naming a staged relation that is not registered now (its
        horizon evicted, or a single-read relation already read) is refused by `query`
        and `query_typed` before it runs, with RunDatabaseError naming the relation. A
        held compiled spec is answered by running it, since every site that runs a
        spec's statements registers the relations they read first (`QuerySpec.staged`);
        raw held SQL is answered by registering its relations again first.

        Args:
            relations: The relations to register.

        Raises:
            RunDatabaseError: A relation's build statement fails (raised from the
                `query` or `query_typed` that needed it); DuckDB's out-of-memory error
                carries the FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT sentence as every query's
                does.
        """
        self._staging.register(self._conn, relations)

    def close(self) -> None:
        """Close the DuckDB connection. Idempotent."""
        if not self._closed:
            self._conn.close()
            self._closed = True

    def __enter__(self) -> "Emit":
        """Return self for `with open_emit(...) as emit:` use."""
        return self

    def __exit__(self, *exc: object) -> None:
        """Close the connection on context exit."""
        self.close()


def compute_sidecar_sha256(emit: Emit) -> str:
    """SHA-256 hex digest of the emit's base.json bytes.

    The one sidecar-hash authority: every surface identifying an emit by its
    sidecar's exact bytes (the incremental fingerprint, the companion
    manifest's emit-identity block) reads through this function.

    Args:
        emit: The open emit.

    Returns:
        64-char lowercase hex digest.
    """
    data = (emit.emit_dir / _BASE_JSON).read_bytes()
    return hashlib.sha256(data).hexdigest()


def pin_session_timezone(emit: Emit, anchor: "EffectiveAnchor") -> None:
    """Pin the materialization session's time zone to the anchor zone for
    this invocation.

    Called wherever an anchor resolves, before any relation materializes: the
    export driver in cli.py, the streaming engine's `resolve_streams`, and
    tier-1 (`open_playback`) and tier-2 shaped playback's opens. An open emit
    has one zone: the last anchor pinned on it, for every head and stream that
    reads it. Connection-scoped: covers `query` and `query_typed`, and
    `query_batches` copies it onto each cursor. A pure
    function of the resolved anchor — same anchor -> same
    session state -> byte-identical zone-bearing text forms on any machine.
    Never called by an export mode or a writer. With no resolved anchor there
    is no call, and the session keeps the UTC it opened with. Drops what is
    staged on the emit (`StagingStore.drop_built`): a table built under another
    zone may hold what that zone made of a text, so its next read builds it again.

    Args:
        emit: The open emit whose materialization session is pinned.
        anchor: The resolved effective anchor supplying the IANA zone.
    """
    zone = str(anchor.timezone)
    emit._conn.execute(f"SET TimeZone = '{zone}'")
    emit._staging.drop_built(emit._conn)


def open_emit(emit_dir: Path) -> Emit:
    """Open a base-layer emit (run.duckdb + base.json) for reading.

    Parses and version-gates base.json, structurally parses it into a typed
    Sidecar, and opens a read-only DuckDB connection over run.duckdb. The returned
    Emit is the sole sanctioned path to both artifacts; no other module opens
    either file.

    The connection carries three process-environment DuckDB settings, none of
    which changes output: FABULEXA_FORGE_DUCKDB_THREADS (thread cap),
    FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT (memory limit) and
    FABULEXA_FORGE_DUCKDB_TEMP_DIR (spill directory). The latter two must
    hold for the life of the process: DuckDB refuses a second connection to
    one database under a different configuration. Not configurable: DuckDB neither
    installs nor loads an extension by itself, so a statement that needs one fails.

    The session's time zone is UTC until `pin_session_timezone` sets the anchor's,
    so a zone-bearing value reads the same on every machine.

    Opening performs the version gate and a structural parse only — it does NOT
    run conformance (C1–C26). A sidecar may open successfully and still be
    non-conformant; call `validate` to assess conformance.

    Args:
        emit_dir: Directory containing run.duckdb and base.json. Extra entries are
            ignored — the gate checks the two required artifacts are present, not
            that they are the directory's only contents (an emit may sit inside a
            bundle alongside sibling files).

    Returns:
        An open Emit. The caller closes it via Emit.close() or a `with` block.

    Raises:
        EmitNotFoundError: emit_dir, run.duckdb, or base.json is absent.
        SidecarParseError: base.json is not valid JSON.
        UnsupportedBaseFormatVersionError: base_format_version is a present integer
            other than SUPPORTED_BASE_FORMAT_VERSION; carries that integer as
            found_version. No auto-upgrade.
        SidecarStructureError: base.json is valid JSON but malformed for the
            supported version — base_format_version absent or non-integer, or the
            required top-level structure (branches, tables, or a required field of
            either) absent or mis-typed.
        RuntimeEnvironmentError: FABULEXA_FORGE_DUCKDB_THREADS is set but is not
            a positive integer; FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT (the DuckDB
            memory limit, unset for the measured 3GiB default) is set to a size
            string DuckDB refuses; FABULEXA_FORGE_DUCKDB_TEMP_DIR is set to the
            empty string; or the spill directory (FABULEXA_FORGE_DUCKDB_TEMP_DIR,
            else a per-process directory under the system temp directory)
            cannot be created.
        RunDatabaseError: run.duckdb is present but is not a readable DuckDB
            database.
    """
    base_json_path, run_duckdb_path = _locate_artifacts(emit_dir)
    raw = _parse_base_json(base_json_path)
    sidecar = Sidecar.from_raw(raw)
    conn = _open_duckdb_readonly(run_duckdb_path)
    register_render_functions(conn)
    return Emit(sidecar=sidecar, emit_dir=emit_dir, conn=conn)
