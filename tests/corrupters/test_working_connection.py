"""Tests for the corrupt run's working connection and output connection.

Verifies (claim 3): every DuckDB connection a `corrupt_emit` run opens reports the
reader's `threads` and `memory_limit` -- the working and the output connection
spilling into their own subdirectories of the process spill directory, the
self-check's `open_emit` of the output into that directory itself, as the emit
connection does -- and FABULEXA_FORGE_DUCKDB_THREADS reaches the working
connection, the output connection and the self-check's read of the output; no
`duckdb.connect(` call remains in the corrupters package; relations registered on
the working connection never collide and are unregistered after use;
`CorruptState.close` is idempotent and `corrupt_emit` closes the state when an
operation raises; an out-of-memory error in the base-emit writer, or in a
`sentinel` / `schema_drift` retype cast, surfaces as a RunDatabaseError carrying
the reader's sentence.
"""

from __future__ import annotations

import gc
import weakref
from contextlib import contextmanager
from functools import partialmethod
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import duckdb
import pyarrow as pa
import pytest
from _support.duckdb_introspect import emit_resource_settings, resource_settings
from reader._fixtures_build import build_history_series

import fabulexa_forge.corrupters
from fabulexa_forge.config.models import (
    Amount,
    CorruptConfig,
    DropEvents,
    EntityScoped,
    MutateCells,
    MutationSentinel,
    NullCells,
    SchemaDrift,
    Target,
)
from fabulexa_forge.corrupters import base_writer
from fabulexa_forge.corrupters import state as state_module
from fabulexa_forge.corrupters.engine import corrupt_emit
from fabulexa_forge.corrupters.operations import CORRUPTER_REGISTRY
from fabulexa_forge.corrupters.state import CorruptState
from fabulexa_forge.errors import CorruptValidationError
from fabulexa_forge.reader import RunDatabaseError, configured_connection, open_emit
from fabulexa_forge.reader.carriage import survives_arrow
from fabulexa_forge.reader.emit import _OUT_OF_MEMORY_SENTENCE

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from contextlib import AbstractContextManager

    from fabulexa_forge.corrupters.impact.drafts import AppliedOperation
    from fabulexa_forge.corrupters.operations import Corrupter
    from fabulexa_forge.reader import Emit

TEMP_DIR_ENV = "FABULEXA_FORGE_DUCKDB_TEMP_DIR"
THREADS_ENV = "FABULEXA_FORGE_DUCKDB_THREADS"
MEMORY_LIMIT_ENV = "FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT"

CONFIG = CorruptConfig(
    seed=7,
    operations=[
        NullCells(
            kind="null_cells",
            target=Target(table="records__actor", columns=["prop__name"]),
            amount=Amount(count=1),
            placement=EntityScoped(kind="entity_scoped", entities=Amount(count=1)),
        ),
        DropEvents(
            kind="drop_events",
            target=Target(table="history"),
            amount=Amount(count=2),
        ),
    ],
)
"""Two operations over the history_series fixture: a records cell and history
rows."""


class OpenedConnection(NamedTuple):
    """One `duckdb.connect` call and the resource settings its connection reports."""

    database: str
    threads: int
    memory_limit: str
    temp_directory: Path


class RecordingConnect:
    """A `duckdb.connect` stand-in recording each connection's settings."""

    def __init__(self, real_connect: Callable[..., duckdb.DuckDBPyConnection]) -> None:
        self.real_connect = real_connect
        self.opened: list[OpenedConnection] = []

    def __call__(
        self, database: str, *args: object, **kwargs: object
    ) -> duckdb.DuckDBPyConnection:
        conn = self.real_connect(database, *args, **kwargs)
        self.opened.append(OpenedConnection(database, *resource_settings(conn)))
        return conn


class RunRecord(NamedTuple):
    """What a recorded corrupt run opened, beside the emit connection's settings."""

    opened: list[OpenedConnection]
    emit_settings: tuple[int, str, Path]
    out_dir: Path


def ask_column_types(emit: Emit) -> None:
    """Ask `survives_arrow` for every column type of `emit`. The first question
    per type and process opens a `:memory:` connection of its own, which a
    `duckdb.connect` stand-in installed afterwards does not see."""
    for table in emit.sidecar.tables():
        for column in table.columns:
            survives_arrow(column.type)


def run_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, config: CorruptConfig = CONFIG
) -> RunRecord:
    """Corrupt the history_series fixture under `config`, recording every
    `duckdb.connect` the run makes (the emit is opened before recording starts).
    """
    emit_dir = tmp_path / "emit"
    build_history_series(emit_dir)
    out_dir = tmp_path / "out"
    recorder = RecordingConnect(duckdb.connect)
    with open_emit(emit_dir) as emit:
        emit_settings = emit_resource_settings(emit)
        ask_column_types(emit)
        monkeypatch.setattr(duckdb, "connect", recorder)
        corrupt_emit(emit, config, out_dir)
        monkeypatch.setattr(duckdb, "connect", recorder.real_connect)
    return RunRecord(recorder.opened, emit_settings, out_dir)


def test_every_connection_carries_the_reader_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run opens the working connection, the output connection and the
    self-check's connection to the written output. The working and the output
    connection report the emit connection's `threads` and `memory_limit` and
    spill into their own subdirectories of the emit connection's spill
    directory; the self-check opens the output through `open_emit`, so its
    connection reports exactly the emit connection's three settings."""
    monkeypatch.delenv(THREADS_ENV, raising=False)
    monkeypatch.delenv(MEMORY_LIMIT_ENV, raising=False)
    monkeypatch.setenv(TEMP_DIR_ENV, str(tmp_path / "spill"))
    record = run_recorded(tmp_path, monkeypatch)
    emit_threads, emit_memory_limit, process_spill_dir = record.emit_settings
    output = str(record.out_dir / "run.duckdb")
    assert [conn.database for conn in record.opened] == [":memory:", output, output]
    working, written, self_check = record.opened
    for conn in (working, written):
        assert (conn.threads, conn.memory_limit) == (emit_threads, emit_memory_limit)
        assert conn.temp_directory.parent == process_spill_dir
    assert working.temp_directory != written.temp_directory
    assert (
        self_check.threads,
        self_check.memory_limit,
        self_check.temp_directory,
    ) == record.emit_settings


def test_thread_variable_reaches_working_and_output_connections(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Under FABULEXA_FORGE_DUCKDB_THREADS=2 the working connection, the output
    connection and the self-check's connection all run 2 threads."""
    monkeypatch.setenv(THREADS_ENV, "2")
    monkeypatch.setenv(TEMP_DIR_ENV, str(tmp_path / "spill"))
    record = run_recorded(tmp_path, monkeypatch)
    assert [conn.threads for conn in record.opened] == [2, 2, 2]


def test_no_direct_duckdb_connect_in_corrupters() -> None:
    """No module under the corrupters package calls `duckdb.connect(`; every
    connection opens through the reader's `configured_connection`."""
    package_dir = Path(fabulexa_forge.corrupters.__file__).parent
    offenders = [
        str(path.relative_to(package_dir))
        for path in sorted(package_dir.rglob("*.py"))
        if "duckdb.connect(" in path.read_text(encoding="utf-8")
    ]
    assert offenders == []


def read_relation(state: CorruptState, relation: str) -> list[tuple[object, ...]]:
    """Every row of `relation` on the state's working connection."""
    return state.connection.execute(f"SELECT * FROM {relation}").fetchall()


def test_nested_relations_never_collide(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two tables registered at once get distinct names, each reading its own
    rows; after the block neither name resolves, and a later registration
    takes a name not used before."""
    monkeypatch.setenv(TEMP_DIR_ENV, str(tmp_path / "spill"))
    state = CorruptState(tables={})
    try:
        with state.register_relation(pa.table({"x": [1]})) as first:
            with state.register_relation(pa.table({"x": [2]})) as second:
                assert first != second
                assert read_relation(state, first) == [(1,)]
                assert read_relation(state, second) == [(2,)]
        for name in (first, second):
            with pytest.raises(duckdb.CatalogException):
                read_relation(state, name)
        with state.register_relation(pa.table({"x": [3]})) as third:
            assert third not in {first, second}
    finally:
        state.close()


class RelationNames(NamedTuple):
    """The real `CorruptState.register_relation` and every name it yielded."""

    real: Callable[[CorruptState, pa.Table], AbstractContextManager[str]]
    names: list[str]


@contextmanager
def recording_register(
    state: CorruptState, recorder: RelationNames, table: pa.Table
) -> Iterator[str]:
    """`CorruptState.register_relation`, recording the name it yields."""
    with recorder.real(state, table) as name:
        recorder.names.append(name)
        yield name


def test_relations_in_one_run_are_run_unique(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every relation a corrupt run registers carries a name no other
    registration of the run used."""
    monkeypatch.setenv(TEMP_DIR_ENV, str(tmp_path / "spill"))
    recorder = RelationNames(CorruptState.register_relation, [])
    monkeypatch.setattr(
        CorruptState,
        "register_relation",
        partialmethod(recording_register, recorder),
    )
    run_recorded(tmp_path, monkeypatch)
    assert len(recorder.names) > 1
    assert len(set(recorder.names)) == len(recorder.names)


def test_close_is_idempotent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Closing twice raises nothing, and the connection runs no statement after."""
    monkeypatch.setenv(TEMP_DIR_ENV, str(tmp_path / "spill"))
    state = CorruptState(tables={})
    state.close()
    state.close()
    with pytest.raises(duckdb.ConnectionException):
        state.connection.execute("SELECT 1")


class OperationFailed(Exception):
    """The failure `RaisingCorrupter` raises."""


class RaisingCorrupter:
    """A corrupter whose `apply` keeps the state it was handed and raises."""

    def __init__(self) -> None:
        self.states: list[CorruptState] = []

    def apply(self, state: CorruptState, *args: object) -> object:
        self.states.append(state)
        raise OperationFailed


def test_state_closed_when_an_operation_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An operation's failure propagates and leaves the working connection
    closed."""
    monkeypatch.setenv(TEMP_DIR_ENV, str(tmp_path / "spill"))
    raising = RaisingCorrupter()
    monkeypatch.setitem(CORRUPTER_REGISTRY, "null_cells", raising)
    with pytest.raises(OperationFailed):
        run_recorded(tmp_path, monkeypatch)
    (state,) = raising.states
    with pytest.raises(duckdb.ConnectionException):
        state.connection.execute("SELECT 1")


def run_out_of_memory(*args: object) -> None:
    """A `_write_table` stand-in that runs out of memory."""
    raise duckdb.OutOfMemoryException("could not allocate block")


def test_writer_out_of_memory_carries_the_reader_sentence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An out-of-memory error while writing run.duckdb surfaces as a
    RunDatabaseError ending in the reader's sentence, and no partial
    run.duckdb is left."""
    monkeypatch.setenv(TEMP_DIR_ENV, str(tmp_path / "spill"))
    monkeypatch.setattr(base_writer, "_write_table", run_out_of_memory)
    with pytest.raises(RunDatabaseError) as excinfo:
        run_recorded(tmp_path, monkeypatch)
    assert str(excinfo.value).splitlines()[-1] == _OUT_OF_MEMORY_SENTENCE
    assert "could not allocate block" in str(excinfo.value)
    assert not (tmp_path / "out" / "run.duckdb").exists()


class CastOutOfMemoryConnection:
    """A working-connection stand-in whose retype casts run out of memory;
    every other statement, and every other attribute, reaches the real one."""

    def __init__(self, conn: duckdb.DuckDBPyConnection) -> None:
        self._conn = conn

    def __getattr__(self, name: str) -> object:
        return getattr(self._conn, name)

    def execute(self, sql: str, *args: object) -> duckdb.DuckDBPyConnection:
        if sql.startswith("SELECT CAST("):
            raise duckdb.OutOfMemoryException("could not allocate block")
        return self._conn.execute(sql, *args)


def run_cast_out_of_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, config: CorruptConfig
) -> None:
    """Corrupt the history_series fixture under `config`, the working
    connection's retype casts running out of memory."""
    monkeypatch.setenv(TEMP_DIR_ENV, str(tmp_path / "spill"))
    emit_dir = tmp_path / "emit"
    build_history_series(emit_dir)
    real_connect = duckdb.connect

    def connect(database: str, *args: object, **kwargs: object) -> object:
        conn = real_connect(database, *args, **kwargs)
        return CastOutOfMemoryConnection(conn) if database == ":memory:" else conn

    with open_emit(emit_dir) as emit:
        ask_column_types(emit)
        monkeypatch.setattr(duckdb, "connect", connect)
        corrupt_emit(emit, config, tmp_path / "out")


@pytest.mark.parametrize(
    "operation",
    [
        MutateCells(
            kind="mutate_cells",
            target=Target(table="records__actor", columns=["prop__name"]),
            amount=Amount(count=1),
            mutation=MutationSentinel(kind="sentinel", value="UNKNOWN"),
        ),
        SchemaDrift(
            kind="schema_drift",
            target=Target(table="records__actor"),
            retype_to={"prop__name": "VARCHAR(64)"},
        ),
    ],
    ids=["sentinel", "schema_drift"],
)
def test_retype_cast_out_of_memory_carries_the_reader_sentence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    operation: MutateCells | SchemaDrift,
) -> None:
    """An out-of-memory error in a retype cast surfaces as a RunDatabaseError
    ending in the reader's sentence -- never as the cast's
    CorruptValidationError (a config error)."""
    config = CorruptConfig(seed=7, operations=[operation])
    with pytest.raises(RunDatabaseError) as excinfo:
        run_cast_out_of_memory(tmp_path, monkeypatch, config)
    assert not isinstance(excinfo.value, CorruptValidationError)
    assert str(excinfo.value).splitlines()[-1] == _OUT_OF_MEMORY_SENTENCE
    assert "could not allocate block" in str(excinfo.value)


_FLUSH_SETTINGS = (
    "allocator_flush_threshold",
    "allocator_bulk_deallocation_flush_threshold",
)


def flush_thresholds(conn: duckdb.DuckDBPyConnection) -> list[object]:
    """The connection's two allocator flush thresholds, as DuckDB reports them."""
    return [
        conn.execute(f"SELECT current_setting('{name}')").fetchall()[0][0]
        for name in _FLUSH_SETTINGS
    ]


def test_corrupt_connections_lower_the_allocator_thresholds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The working and the output connection open through `corrupt_connection`
    with both flush thresholds lowered; a connection opened after them, by the
    reader or by DuckDB directly, keeps DuckDB's defaults (not process-wide)."""
    monkeypatch.setenv(TEMP_DIR_ENV, str(tmp_path / "spill"))
    defaults = flush_thresholds(duckdb.connect(":memory:"))
    real_connect = state_module.corrupt_connection
    opened: list[tuple[str, list[object]]] = []

    @contextmanager
    def recording_connect(database: str) -> Iterator[duckdb.DuckDBPyConnection]:
        with real_connect(database) as conn:
            opened.append((database, flush_thresholds(conn)))
            yield conn

    monkeypatch.setattr(state_module, "corrupt_connection", recording_connect)
    monkeypatch.setattr(base_writer, "corrupt_connection", recording_connect)
    record = run_recorded(tmp_path, monkeypatch)

    lowered = ["16.0 MiB", "16.0 MiB"]
    output = str(record.out_dir / "run.duckdb")
    assert opened == [(":memory:", lowered), (output, lowered)]
    assert defaults != lowered
    assert flush_thresholds(duckdb.connect(":memory:")) == defaults
    with configured_connection(":memory:") as configured:
        assert flush_thresholds(configured) == defaults


class ReleaseWatch:
    """Wraps a corrupter: records a weak reference to every operation-start
    table it hands back and, as each operation starts, how many recorded
    tables are still alive."""

    def __init__(self, real: Corrupter, watch: list[weakref.ref[pa.Table]]) -> None:
        self.real = real
        self.watch = watch
        self.alive_at_start: list[int] = []

    def apply(self, *args: object) -> AppliedOperation:
        gc.collect()
        self.alive_at_start.append(sum(ref() is not None for ref in self.watch))
        applied = self.real.apply(*args)  # type: ignore[arg-type]
        self.watch.extend(weakref.ref(table) for table in applied.before.values())
        return applied


def test_operation_start_tables_are_released_after_each_operation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Over many operations, the tables an operation replaced are let go once
    its impacts resolve: when any later operation starts, none of the earlier
    operations' operation-start tables is alive (the bound: no kept table,
    whatever the number of operations)."""
    monkeypatch.setenv(TEMP_DIR_ENV, str(tmp_path / "spill"))
    watch: list[weakref.ref[pa.Table]] = []
    watchers = [
        ReleaseWatch(CORRUPTER_REGISTRY[kind], watch)
        for kind in ("null_cells", "drop_events")
    ]
    for watcher, kind in zip(watchers, ("null_cells", "drop_events"), strict=True):
        monkeypatch.setitem(CORRUPTER_REGISTRY, kind, watcher)
    many = CONFIG.model_copy(update={"operations": CONFIG.operations * 10})

    run_recorded(tmp_path, monkeypatch, many)

    alive = [count for watcher in watchers for count in watcher.alive_at_start]
    assert len(alive) == len(many.operations)
    assert len(watch) >= len(many.operations) // 2  # each drop_events replaces history
    assert alive == [0] * len(many.operations)
