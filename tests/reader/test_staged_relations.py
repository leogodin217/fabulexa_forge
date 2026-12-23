"""Tests for staged relations on the emit's connection (`reader/staging.py`,
`Emit.register_staged`, `Emit.query_batches`'s refusal).

Verifies, over the spanning fixture: registering builds nothing, and a
relation is built the first time a `query` or `query_typed` statement names
it, and only then, a relation's own staged reads before it; registration and
built tables are shared by every
`with_sidecar` view; re-registering the same statements does nothing (the
built table is not rebuilt); the two most recently used horizons are held, a
third evicting every relation of the least recently used one, never a horizon
the running statement reads; a single-read relation is dropped once the first
statement that reads it completes, a DESCRIBE excluded; `query_batches`
refuses a statement naming a staged relation before it runs; the staged
tables go with the connection at `close`, the bundle untouched; a statement
over a staged relation returns the rows, in order, of the same statement over
its recipe; a failing build statement raises RunDatabaseError and leaves no
table; a build interrupted between its statements leaves no table and the
relation unbuilt, so the next read rebuilds it; a statement naming an
unregistered staged name builds nothing and fails in DuckDB.

Which staged tables exist is read from DuckDB's catalog through the emit.
"""

from __future__ import annotations

import hashlib
from functools import partial
from typing import TYPE_CHECKING, cast

import duckdb
import pytest
from _support.spanning import write_spanning

from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import RunDatabaseError
from fabulexa_forge.reader.staging import (
    StagedRelation,
    StagingStore,
    staged_reference,
    staged_relation,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from fabulexa_forge.reader.emit import Emit

_CATALOG_SQL = (
    "SELECT table_name FROM duckdb_tables() "
    "WHERE temporary AND starts_with(table_name, '_forge_staged_') "
    "ORDER BY table_name"
)
"""The staged tables that exist on the emit's connection now."""


def _history_at(at_sim_time: int) -> str:
    """The history rows at or before `at_sim_time`, latest first."""
    return (
        f'SELECT * FROM main."history" WHERE "sim_time" <= {at_sim_time} '
        'ORDER BY "sim_time" DESC, "record_id", "property"'
    )


def _orders_at(at_sim_time: int) -> str:
    """The order records created at or before `at_sim_time`, by record id."""
    return (
        'SELECT "record_id", "created_sim_time" FROM main."records__order" '
        f'WHERE "created_sim_time" <= {at_sim_time} ORDER BY "record_id" DESC'
    )


_ARMS: tuple[str, ...] = (
    'SELECT "record_id", "created_sim_time" FROM main."records__order" '
    'ORDER BY "record_id" DESC',
    'SELECT "record_id", "created_sim_time" FROM main."records__customer" '
    'ORDER BY "record_id" DESC',
)
"""Two arms of a single-read relation, in arm order."""


def _create_from(select: str, quoted_name: str) -> tuple[str, ...]:
    """The one statement staging `select` as `quoted_name`."""
    return (f"CREATE TEMP TABLE {quoted_name} AS {select}",)


def _arms_into(arms: tuple[str, ...], quoted_name: str) -> tuple[str, ...]:
    """Create `quoted_name` from the first arm, insert each later one."""
    return (f"CREATE TEMP TABLE {quoted_name} AS {arms[0]}",) + tuple(
        f"INSERT INTO {quoted_name} {arm}" for arm in arms[1:]
    )


def _horizon_relation(select: str, at_sim_time: int) -> StagedRelation:
    """A horizon relation staging `select` at horizon `at_sim_time`."""
    return staged_relation(partial(_create_from, select), at_sim_time, False)


def _single_read_relation(arms: tuple[str, ...]) -> StagedRelation:
    """A single-read relation, no horizon, built arm by arm."""
    return staged_relation(partial(_arms_into, arms), None, True)


def _staged_tables(emit: Emit) -> list[str]:
    """The names of the staged tables on `emit`'s connection now."""
    return [str(row[0]) for row in emit.query(_CATALOG_SQL, ())]


def _read(emit: Emit, *relations: StagedRelation) -> None:
    """Run one statement through `query` reading every relation given."""
    emit.query(
        " UNION ALL ".join(
            f"SELECT COUNT(*) FROM ({staged_reference(r)})" for r in relations
        ),
        (),
    )


def _names(*relations: StagedRelation) -> list[str]:
    """The relations' names, sorted as the catalog lists them."""
    return sorted(r.name for r in relations)


@pytest.fixture(scope="module")
def spanning_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The spanning fixture (`_support.spanning`), written once per module."""
    dest = tmp_path_factory.mktemp("spanning")
    write_spanning(dest, None)
    return dest


@pytest.fixture()
def emit(spanning_dir: Path) -> Iterator[Emit]:
    """The spanning fixture, opened for one test."""
    with open_emit(spanning_dir) as opened:
        yield opened


def test_registering_builds_nothing(emit: Emit) -> None:
    """register_staged runs no build statement."""
    emit.register_staged([_horizon_relation(_history_at(10), 10)])
    assert _staged_tables(emit) == []


def test_first_read_builds_only_the_relations_it_names(emit: Emit) -> None:
    """A statement naming one registered relation builds that one only; a
    statement naming none builds nothing."""
    history, orders = (
        _horizon_relation(_history_at(10), 10),
        _horizon_relation(_orders_at(10), 10),
    )
    emit.register_staged([history, orders])
    emit.query('SELECT COUNT(*) FROM main."history"', ())
    assert _staged_tables(emit) == []
    _read(emit, orders)
    assert _staged_tables(emit) == [orders.name]


def test_query_typed_builds_what_it_reads(emit: Emit) -> None:
    """A `query_typed` statement builds the relation it names."""
    history = _horizon_relation(_history_at(10), 10)
    emit.register_staged([history])
    emit.query_typed(staged_reference(history), ())
    assert _staged_tables(emit) == [history.name]


def test_a_relation_over_staged_relations_builds_them_first(emit: Emit) -> None:
    """A single-read relation whose arms read two horizon relations: one
    statement reading it builds both horizon relations, then it; once the
    statement completes it is dropped and they are held."""
    history, orders = (
        _horizon_relation(_history_at(10), 10),
        _horizon_relation(_orders_at(10), 10),
    )
    over = _single_read_relation(
        (
            f'SELECT "record_id" FROM ({staged_reference(history)})',
            f'SELECT "record_id" FROM ({staged_reference(orders)})',
        )
    )
    emit.register_staged([over, history, orders])
    _read(emit, over)
    assert _staged_tables(emit) == _names(history, orders)


def test_with_sidecar_views_share_registration_and_tables(emit: Emit) -> None:
    """A relation registered through a view is built by a read through the
    emit, and a table built through the emit is seen through a view."""
    view = emit.with_sidecar(emit.sidecar)
    history, orders = (
        _horizon_relation(_history_at(10), 10),
        _horizon_relation(_orders_at(10), 10),
    )
    view.register_staged([history])
    emit.register_staged([orders])
    _read(emit, history)
    _read(view, orders)
    assert _staged_tables(emit) == _names(history, orders)
    assert _staged_tables(view) == _names(history, orders)


def test_reregistering_same_statements_does_nothing(emit: Emit) -> None:
    """Registering a built relation again neither drops nor rebuilds it."""
    draw = _horizon_relation("SELECT random() AS r", 10)
    emit.register_staged([draw])
    first = emit.query(staged_reference(draw), ())
    emit.register_staged([draw])
    emit.register_staged([_horizon_relation("SELECT random() AS r", 10)])
    assert emit.query(staged_reference(draw), ()) == first
    assert _staged_tables(emit) == [draw.name]


def test_third_horizon_evicts_least_recently_used(emit: Emit) -> None:
    """Building a third horizon drops every relation of the least recently
    used horizon, reading a horizon making it the most recently used."""
    h10 = _horizon_relation(_history_at(10), 10)
    o10 = _horizon_relation(_orders_at(10), 10)
    h20 = _horizon_relation(_history_at(20), 20)
    h30 = _horizon_relation(_history_at(30), 30)
    emit.register_staged([h10, o10, h20, h30])
    _read(emit, h10, o10)
    _read(emit, h20)
    _read(emit, h10)
    assert _staged_tables(emit) == _names(h10, o10, h20)
    _read(emit, h30)
    assert _staged_tables(emit) == _names(h10, o10, h30)
    _read(emit, h20)
    assert _staged_tables(emit) == _names(h20, h30)


def test_eviction_never_drops_a_horizon_the_statement_reads(emit: Emit) -> None:
    """A statement reading a held horizon and a new one evicts the other held
    horizon, not the one it reads, and returns every relation's rows."""
    h10 = _horizon_relation(_history_at(10), 10)
    h20 = _horizon_relation(_history_at(20), 20)
    h30 = _horizon_relation(_history_at(30), 30)
    emit.register_staged([h10, h20, h30])
    _read(emit, h10)
    _read(emit, h20)
    rows = emit.query(
        f"SELECT (SELECT COUNT(*) FROM ({staged_reference(h10)})), "
        f"(SELECT COUNT(*) FROM ({staged_reference(h30)}))",
        (),
    )
    expected = emit.query(
        f"SELECT (SELECT COUNT(*) FROM ({_history_at(10)})), "
        f"(SELECT COUNT(*) FROM ({_history_at(30)}))",
        (),
    )
    assert rows == expected
    assert _staged_tables(emit) == _names(h10, h30)


def test_statement_reading_three_horizons_keeps_them_all(emit: Emit) -> None:
    """A statement reading more horizons than are held builds and keeps every
    one it reads."""
    relations = [_horizon_relation(_history_at(t), t) for t in (10, 20, 30)]
    emit.register_staged(relations)
    _read(emit, *relations)
    assert _staged_tables(emit) == _names(*relations)


def test_single_read_dropped_after_first_reading_statement(emit: Emit) -> None:
    """A single-read relation survives a DESCRIBE of it, and is dropped once
    the first statement that reads it completes, its rows returned."""
    log = _single_read_relation(_ARMS)
    emit.register_staged([log])
    emit.query(f"DESCRIBE {staged_reference(log)}", ())
    assert _staged_tables(emit) == [log.name]
    rows = emit.query(staged_reference(log), ())
    assert rows == emit.query(" UNION ALL ".join(f"({arm})" for arm in _ARMS), ())
    assert _staged_tables(emit) == []


def test_query_batches_refuses_a_staged_relation(emit: Emit) -> None:
    """query_batches refuses a statement naming a staged relation at the call,
    building nothing."""
    history = _horizon_relation(_history_at(10), 10)
    emit.register_staged([history])
    with pytest.raises(RunDatabaseError, match="staged"):
        emit.query_batches(staged_reference(history), (), 10)
    assert _staged_tables(emit) == []


def test_staged_tables_go_with_the_connection(spanning_dir: Path) -> None:
    """After close, a fresh connection sees no staged table, and run.duckdb
    is byte-identical: staging wrote nothing into the bundle."""
    database = spanning_dir / "run.duckdb"
    before = hashlib.sha256(database.read_bytes()).hexdigest()
    history = _horizon_relation(_history_at(10), 10)
    with open_emit(spanning_dir) as first:
        first.register_staged([history])
        _read(first, history)
        assert _staged_tables(first) == [history.name]
    with open_emit(spanning_dir) as second:
        assert _staged_tables(second) == []
    assert hashlib.sha256(database.read_bytes()).hexdigest() == before


@pytest.mark.parametrize("at_sim_time", [-1, 0, 25, 60, 100])
def test_rows_and_order_equal_the_recipe(emit: Emit, at_sim_time: int) -> None:
    """A statement over the staged relation returns the recipe's rows in the
    recipe's order, on first build and on a later read."""
    history = _horizon_relation(_history_at(at_sim_time), at_sim_time)
    emit.register_staged([history])
    recipe = emit.query(_history_at(at_sim_time), ())
    assert emit.query(staged_reference(history), ()) == recipe
    assert emit.query(staged_reference(history), ()) == recipe


def test_failing_build_raises_and_leaves_no_table(emit: Emit) -> None:
    """A build statement that fails raises RunDatabaseError from the query
    that needed it, and no partial table is left."""
    broken = _single_read_relation(
        (_ARMS[0], 'SELECT "record_id" FROM main."no_such_table"')
    )
    emit.register_staged([broken])
    with pytest.raises(RunDatabaseError):
        emit.query(staged_reference(broken), ())
    assert _staged_tables(emit) == []


class _InterruptOnce:
    """A connection whose first statement starting with `prefix` raises
    KeyboardInterrupt instead of running (Ctrl-C between build statements)."""

    def __init__(self, conn: duckdb.DuckDBPyConnection, prefix: str) -> None:
        self.conn = conn
        self.prefix = prefix
        self.fired = False

    def execute(self, statement: str) -> duckdb.DuckDBPyConnection:
        """Raise KeyboardInterrupt the first time `statement` starts with prefix."""
        if not self.fired and statement.startswith(self.prefix):
            self.fired = True
            raise KeyboardInterrupt
        return self.conn.execute(statement)


def test_interrupted_build_leaves_no_table_and_rebuilds_on_next_read() -> None:
    """A KeyboardInterrupt after a relation's CREATE and before its INSERT
    propagates, leaves no table and the relation unbuilt; the next read
    rebuilds it and returns every arm's rows."""
    arms = ("SELECT 1 AS n", "SELECT 2 AS n")
    log = _single_read_relation(arms)
    store = StagingStore()
    store.register([log])
    sql = staged_reference(log)
    with duckdb.connect() as conn:
        interrupting = cast(
            "duckdb.DuckDBPyConnection", _InterruptOnce(conn, "INSERT INTO")
        )
        with pytest.raises(KeyboardInterrupt), store.reading(interrupting, sql):
            pytest.fail("the body ran after an interrupted build")
        assert store.built == {}
        assert conn.execute(_CATALOG_SQL).fetchall() == []
        with store.reading(conn, sql):
            rows = conn.execute(f"{sql} ORDER BY n").fetchall()
    assert rows == [(1,), (2,)]


def test_unregistered_staged_name_builds_nothing_and_fails(emit: Emit) -> None:
    """A statement naming a staged relation never registered builds nothing
    and raises RunDatabaseError from DuckDB (no such table)."""
    unregistered = _horizon_relation(_history_at(10), 10)
    emit.register_staged([_horizon_relation(_orders_at(10), 10)])
    with pytest.raises(RunDatabaseError):
        _read(emit, unregistered)
    assert _staged_tables(emit) == []
