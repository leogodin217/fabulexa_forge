"""Tests for staged relations on the emit's connection (`reader/staging.py`,
`Emit.register_staged`, `Emit.query_batches`'s refusal).

Verifies, over the spanning fixture: registering builds nothing, and a
relation is built the first time a `query` or `query_typed` statement names
it, and only then, a relation's own staged reads before it; registration and
built tables are shared by every
`with_sidecar` view; re-registering the same statements does nothing (the
built table is not rebuilt); the two most recently used horizons are held, a
third (registered or read) evicting every relation of the least recently used
one and forgetting its registrations, never a horizon the running statement
reads or the registration names; registered and built counts stay flat over
many horizons; a single-read relation is dropped and forgotten once the first
statement that reads it completes, a DESCRIBE excluded; `query_batches`
refuses a statement naming a staged relation before it runs; the staged
tables go with the connection at `close`, the bundle untouched; a statement
over a staged relation returns the rows, in order, of the same statement over
its recipe; a failing build statement raises RunDatabaseError and leaves no
table; a build interrupted between its statements leaves no table and the
relation unbuilt, so the next read rebuilds it; an author's query runs on one
thread and finds no table of the bundle, and the connection has its own setting
again afterwards, whether it finished, failed or was interrupted; a statement naming an
unregistered staged name (never registered, evicted, or read once already) is
refused before it runs, building nothing.

Which staged tables exist is read from DuckDB's catalog through the emit.
"""

from __future__ import annotations

import hashlib
from functools import partial
from typing import TYPE_CHECKING, cast

import duckdb
import pytest
from _support.spanning import write_spanning

from fabulexa_forge.derivations import open_truncated_tape, require_single_branch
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
    """Registering a third horizon drops every relation of the least recently
    used horizon and forgets its registrations, reading a horizon making it
    the most recently used."""
    h10 = _horizon_relation(_history_at(10), 10)
    o10 = _horizon_relation(_orders_at(10), 10)
    h20 = _horizon_relation(_history_at(20), 20)
    h30 = _horizon_relation(_history_at(30), 30)
    emit.register_staged([h10, o10])
    _read(emit, h10, o10)
    emit.register_staged([h20])
    _read(emit, h20)
    _read(emit, h10)
    assert _staged_tables(emit) == _names(h10, o10, h20)
    emit.register_staged([h30])
    assert _staged_tables(emit) == _names(h10, o10)
    assert sorted(emit._staging.registered) == _names(h10, o10, h30)
    _read(emit, h30)
    assert _staged_tables(emit) == _names(h10, o10, h30)
    emit.register_staged([h20])
    _read(emit, h20)
    assert _staged_tables(emit) == _names(h20, h30)


def test_eviction_never_drops_a_horizon_the_statement_reads(emit: Emit) -> None:
    """A registration naming a held horizon and a new one evicts the other held
    horizon, not the one it names, and the statement reading both returns every
    relation's rows."""
    h10 = _horizon_relation(_history_at(10), 10)
    h20 = _horizon_relation(_history_at(20), 20)
    h30 = _horizon_relation(_history_at(30), 30)
    emit.register_staged([h10])
    _read(emit, h10)
    emit.register_staged([h20])
    _read(emit, h20)
    emit.register_staged([h10, h30])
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
    one it reads, all three registered at once; a later horizon trims the
    store back to those held."""
    relations = [_horizon_relation(_history_at(t), t) for t in (10, 20, 30)]
    emit.register_staged(relations)
    _read(emit, *relations)
    assert _staged_tables(emit) == _names(*relations)
    h40 = _horizon_relation(_history_at(40), 40)
    emit.register_staged([h40])
    assert sorted(emit._staging.registered) == _names(relations[2], h40)
    assert emit._staging.recency == [30, 40]


def test_counts_stay_flat_over_many_truncated_tape_horizons(emit: Emit) -> None:
    """Registering and reading a truncated tape at 60 horizons in turn keeps
    the registered and built relations at two horizons' worth, and the recency
    list at two.

    Guards against: registrations accumulating one tape per ask, never
    forgotten when their horizon's tables are evicted.
    """
    fork_path = require_single_branch(emit.sidecar)
    per_horizon = len(emit.sidecar.tables())
    for at_sim_time in range(-1, 119, 2):
        tape = open_truncated_tape(emit.sidecar, fork_path, at_sim_time)
        emit.register_staged(tape.staged)
        _read(emit, *tape.staged)
        assert len(emit._staging.registered) <= 2 * per_horizon
        assert len(emit._staging.built) <= 2 * per_horizon
        assert len(emit._staging.recency) <= 2
    assert len(emit._staging.registered) == 2 * per_horizon
    assert len(_staged_tables(emit)) == 2 * per_horizon


def test_evicting_a_horizon_forgets_a_relation_over_it(emit: Emit) -> None:
    """A single-read relation over a horizon's relation, registered and never
    read, is forgotten when that horizon is evicted."""
    h10 = _horizon_relation(_history_at(10), 10)
    over = _single_read_relation(
        (f'SELECT "record_id" FROM ({staged_reference(h10)})',)
    )
    emit.register_staged([h10, over])
    emit.register_staged([_horizon_relation(_history_at(20), 20)])
    emit.register_staged([_horizon_relation(_history_at(30), 30)])
    assert h10.name not in emit._staging.registered
    assert over.name not in emit._staging.registered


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
    assert log.name not in emit._staging.registered


def test_probe_builds_and_keeps_a_single_read_relation(emit: Emit) -> None:
    """A probe builds a single-read relation once and keeps it, however many
    probes read it; the first `query` then consumes it."""
    log = _single_read_relation(_ARMS)
    emit.register_staged([log])
    count = f"SELECT COUNT(*) FROM ({staged_reference(log)})"
    expected = emit.query(
        "SELECT COUNT(*) FROM ("
        + " UNION ALL ".join(f"({arm})" for arm in _ARMS)
        + ")",
        (),
    )
    assert [emit.probe(count, ()) for _ in range(3)] == [expected] * 3
    assert _staged_tables(emit) == [log.name]
    emit.query(staged_reference(log), ())
    assert _staged_tables(emit) == []
    assert log.name not in emit._staging.registered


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
    sql = staged_reference(log)
    with duckdb.connect() as conn:
        store.register(conn, [log])
        interrupting = cast(
            "duckdb.DuckDBPyConnection", _InterruptOnce(conn, "INSERT INTO")
        )
        with (
            pytest.raises(KeyboardInterrupt),
            store.reading(interrupting, sql, consumes=True),
        ):
            pytest.fail("the body ran after an interrupted build")
        assert store.built == {}
        assert conn.execute(_CATALOG_SQL).fetchall() == []
        with store.reading(conn, sql, consumes=True):
            rows = conn.execute(f"{sql} ORDER BY n").fetchall()
    assert rows == [(1,), (2,)]


_SETTING_SQL = (
    "SELECT current_setting('threads') AS threads,"
    " current_setting('search_path') AS path"
)
"""What `author_setting` changes."""


def test_an_authors_query_has_a_setting_of_its_own(emit: Emit) -> None:
    """Built as a relation or asked beside its answer, it runs on one thread and finds
    no table of the bundle, while a relation it reads is built from the bundle under
    the setting the emit was opened with; that holds again afterwards."""
    before = emit.query(_SETTING_SQL, ())
    assert before != [(1, "")]
    orders = 'main."records__order"'
    count = emit.query(f"SELECT count(*) FROM {orders}", ())[0][0]
    inner = staged_relation(
        partial(
            _create_from,
            f"SELECT *, (SELECT count(*) FROM {orders}) FROM ({_SETTING_SQL})",
        ),
        10,
        False,
    )
    over = f"SELECT * FROM ({staged_reference(inner)}), ({_SETTING_SQL})"
    answer = staged_relation(partial(_create_from, over), 10, False, author_query=True)
    own = (1, "temp.main")

    emit.register_staged([inner, answer])
    assert emit.probe_author_query(over) == [(*before[0], count, *own)]
    emit._staging.drop_built(emit._conn)
    assert emit.query(staged_reference(answer), ()) == [(*before[0], count, *own)]
    assert emit.query(_SETTING_SQL, ()) == before

    for table in ("history", "main.history", '"records__order"', orders):
        reading = f"SELECT count(*) AS n FROM {table}"
        lost = staged_relation(
            partial(_create_from, reading), 10, False, author_query=True
        )
        emit.register_staged([lost])
        for refused in (
            partial(emit.probe_author_query, reading),
            partial(emit.probe_author_query, f"DESCRIBE {reading}"),
            partial(emit.query, staged_reference(lost), ()),
        ):
            with pytest.raises(RunDatabaseError, match="does not exist"):
                refused()
            assert emit.query(_SETTING_SQL, ()) == before
        assert emit.query(reading, ()) != [(0,)]


_ENDINGS = {
    "a value fails": None,
    "interrupted between two statements": "INSERT INTO",
    "interrupted before the path is set": "SET search_path = 'temp'",
    "interrupted while the threads are put back": "SET threads = '3'",
    "interrupted while the path is put back": "SET search_path = ''",
}
"""How a build ends early: the statement that Ctrl-C hits, None for a value that does
not cast."""


@pytest.mark.parametrize("ending", _ENDINGS)
def test_an_authors_query_that_ends_early_gives_the_setting_back(ending: str) -> None:
    """The error comes through, no table is left, and both settings are put back. Would
    catch: an emit that finds no table of the bundle any more after one Ctrl-C."""
    hit = _ENDINGS[ending]
    arms = ("SELECT 1 AS n", "SELECT CAST('x' AS INTEGER) AS n")
    relation = staged_relation(partial(_arms_into, arms), 10, False, author_query=True)
    store = StagingStore()
    with duckdb.connect(config={"threads": 3}) as conn:
        store.register(conn, [relation])
        building = (
            conn
            if hit is None
            else cast("duckdb.DuckDBPyConnection", _InterruptOnce(conn, hit))
        )
        with (
            pytest.raises(
                duckdb.ConversionException if hit is None else KeyboardInterrupt
            ),
            store.reading(building, staged_reference(relation), consumes=True),
        ):
            pytest.fail("the body ran after a build that ended early")
        assert conn.execute(_SETTING_SQL).fetchall() == [(3, "")]
        assert store.built == {}
        assert conn.execute(_CATALOG_SQL).fetchall() == []


def test_an_authors_query_mends_a_path_that_was_left(emit: Emit) -> None:
    """Should an interrupt ever leave it, the next one does not keep it for good."""
    before = emit.query(_SETTING_SQL, ())
    emit.query("SET search_path = 'temp'", ())
    emit.probe_author_query("SELECT 1")
    assert emit.query(_SETTING_SQL, ()) == before


_REFUSAL = (
    "reads staged relation {name}, which is not registered on this emit: its"
    " horizon was evicted or it was read once already; run the spec it came from"
    " again (which registers it) or register it first"
)
"""The refusal of a statement naming an unregistered staged relation."""


class _RecordingConnection:
    """A connection recording every statement it is asked to execute."""

    def __init__(self, conn: duckdb.DuckDBPyConnection) -> None:
        self.conn = conn
        self.statements: list[str] = []

    def execute(
        self, statement: str, parameters: object = None
    ) -> duckdb.DuckDBPyConnection:
        """Record `statement`, then run it."""
        self.statements.append(statement)
        return self.conn.execute(statement, parameters)


def test_unregistered_staged_name_is_refused_building_nothing(emit: Emit) -> None:
    """A statement naming a staged relation never registered builds nothing
    and is refused with RunDatabaseError naming the relation, before DuckDB
    runs it."""
    unregistered = _horizon_relation(_history_at(10), 10)
    orders = _horizon_relation(_orders_at(10), 10)
    emit.register_staged([orders])
    recording = _RecordingConnection(emit._conn)
    emit._conn = cast("duckdb.DuckDBPyConnection", recording)
    sql = f"{staged_reference(orders)} UNION ALL {staged_reference(unregistered)}"
    with pytest.raises(RunDatabaseError) as raised:
        emit.query(sql, ())
    with pytest.raises(RunDatabaseError):
        emit.query_typed(sql, ())
    emit._conn = recording.conn
    assert str(raised.value) == "query failed: " + _REFUSAL.format(
        name=unregistered.name
    )
    assert recording.statements == []
    assert _staged_tables(emit) == []


def test_sql_held_past_eviction_is_refused_then_answers_reregistered(
    emit: Emit,
) -> None:
    """Raw SQL over a horizon held while two later horizons evict it is
    refused before it runs, naming the evicted relation; registering the
    relation again answers it with the recipe's rows."""
    h10 = _horizon_relation(_history_at(10), 10)
    emit.register_staged([h10])
    held = staged_reference(h10)
    first = emit.query(held, ())
    for at_sim_time in (20, 30):
        later = _horizon_relation(_history_at(at_sim_time), at_sim_time)
        emit.register_staged([later])
        _read(emit, later)
    with pytest.raises(RunDatabaseError) as raised:
        emit.query_typed(held, ())
    assert str(raised.value) == "query_typed failed: " + _REFUSAL.format(name=h10.name)
    emit.register_staged([h10])
    assert emit.query(held, ()) == first


def test_single_read_relation_read_again_is_refused(emit: Emit) -> None:
    """A single-read relation's second read is refused (it was forgotten with
    its read), until it is registered again."""
    log = _single_read_relation(_ARMS)
    emit.register_staged([log])
    rows = emit.query(staged_reference(log), ())
    with pytest.raises(RunDatabaseError, match=f"reads staged relation {log.name}"):
        emit.query(staged_reference(log), ())
    emit.register_staged([log])
    assert emit.query(staged_reference(log), ()) == rows
