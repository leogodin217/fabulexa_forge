"""Tests for typed carriage (`reader/carriage.py`): which types Arrow loses,
how their columns are carried, and the SELECT that restores them."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import duckdb
import pyarrow as pa
import pytest
from _support.typed_rows import (
    ALL_VERSIONS,
    TYPED_COLUMNS,
    UUID_COLUMN,
    typed_schema,
    typed_select,
    typed_texts,
)

from fabulexa_forge._sql import cast_predicate_element
from fabulexa_forge.reader import open_emit
from fabulexa_forge.reader.carriage import (
    DUCKDB_TYPE_KEY,
    CarriedTable,
    carry_query,
    carry_query_batches,
    is_text_carried,
    survives_arrow,
    typed_relation,
)
from fabulexa_forge.reader.errors import RunDatabaseError, SidecarStructureError

from ._emit_helpers import write_minimal_emit

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

_PLAIN_SQL = (
    "SELECT 1::BIGINT AS id, 'a' AS name, 1.5::DOUBLE AS price,"
    " DATE '2024-01-01' AS due, 1.25::DECIMAL(5,2) AS cost"
)
"""A SELECT whose every type Arrow returns as itself."""


class _SpyConnection:
    """A DuckDB connection recording each statement it runs."""

    def __init__(self, inner: duckdb.DuckDBPyConnection) -> None:
        self.inner = inner
        self.statements: list[str] = []

    def execute(self, sql: str, parameters: list[object]) -> duckdb.DuckDBPyConnection:
        self.statements.append(sql)
        return self.inner.execute(sql, parameters)


@pytest.fixture
def conn() -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect(":memory:") as connection:
        yield connection


def _entries(table: pa.Table) -> dict[str, str]:
    """Each field's `duckdb_type` entry, for the fields that have one."""
    return {
        field.name: field.metadata[DUCKDB_TYPE_KEY.encode()].decode()
        for field in table.schema
        if is_text_carried(field)
    }


def _restore(
    conn: duckdb.DuckDBPyConnection, carried: CarriedTable
) -> tuple[list[tuple[str, str]], list[tuple[object, ...]]]:
    """The restored relation's (name, type) pairs and its rows."""
    conn.register("carried", carried.data)
    restoring = carried.restoring_select("carried")
    described = conn.execute(f"DESCRIBE {restoring}").fetchall()
    return [(row[0], row[1]) for row in described], conn.execute(restoring).fetchall()


# ---------------------------------------------------------------------------
# survives_arrow
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql_type",
    [
        "BIGINT",
        "VARCHAR",
        "DOUBLE",
        "DECIMAL(38,0)",
        "TIMESTAMP WITH TIME ZONE",
        "INTERVAL",
        "BLOB",
        "DECIMAL(5,2)[]",
        "INTEGER[3]",
        "UNION(n BIGINT, s VARCHAR)",
        "STRUCT(u UNION(n BIGINT, s VARCHAR))",
    ],
)
def test_type_arrow_returns_survives(sql_type: str) -> None:
    assert survives_arrow(sql_type) is True


@pytest.mark.parametrize("sql_type", [column.sql_type for column in TYPED_COLUMNS])
def test_type_arrow_changes_does_not_survive(sql_type: str) -> None:
    assert survives_arrow(sql_type) is False


@pytest.mark.parametrize(
    "sql_type",
    [
        "UHUGEINT",
        "VARINT",
        "UHUGEINT[]",
        "UHUGEINT[][]",
        "UHUGEINT[3]",
        "STRUCT(n BIGINT, u UHUGEINT)",
        "MAP(VARCHAR, UHUGEINT)",
        "MAP(UHUGEINT, VARCHAR)",
    ],
)
def test_type_arrow_holds_as_duckdb_bytes_does_not_survive(sql_type: str) -> None:
    """DuckDB reads such a column back as its own type, but no other reader
    can read its values, so it is carried as text."""
    assert survives_arrow(sql_type) is False


@pytest.mark.parametrize(
    "sql_type",
    [
        "UNION(n HUGEINT, s VARCHAR)",
        "UNION(n UHUGEINT, s VARCHAR)",
        "UNION(n HUGEINT, s VARCHAR)[]",
        "STRUCT(u UNION(n HUGEINT, s VARCHAR))",
        "STRUCT(u UNION(n BIGINT, s VARCHAR), h HUGEINT)",
        "MAP(VARCHAR, UNION(n HUGEINT, s VARCHAR))",
    ],
)
def test_lost_type_holding_a_union_is_refused(sql_type: str) -> None:
    with pytest.raises(SidecarStructureError) as caught:
        survives_arrow(sql_type)
    message = str(caught.value)
    assert repr(sql_type) in message
    assert "UNION, whose text does not say which member a value is" in message


@pytest.mark.parametrize("sql_type", ["NOSUCHTYPE", "BIGINT) AS x, (SELECT 1"])
def test_string_that_names_no_type_is_refused(sql_type: str) -> None:
    with pytest.raises(SidecarStructureError, match="is not a DuckDB type name"):
        survives_arrow(sql_type)


def test_a_type_of_an_extension_is_refused_on_every_machine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DuckDB is asked with a file of the extension's name in the home folder, over
    which it would stumble if it tried to load it; also where a config's text is cast to
    a column's type. Would catch: a sidecar's type that passes where somebody has installed `inet`."""
    platform = duckdb.sql("PRAGMA platform").fetchall()[0][0]
    folder = tmp_path / ".duckdb/extensions" / f"v{duckdb.__version__}" / platform
    folder.mkdir(parents=True)
    (folder / "inet.duckdb_extension").write_text("a stand-in")
    monkeypatch.setenv("HOME", str(tmp_path))
    with pytest.raises(SidecarStructureError, match='"INET" is not in the catalog'):
        survives_arrow("INET")
    with pytest.raises(ValueError, match="does not cast to INET") as caught:
        cast_predicate_element("10.0.0.1", "INET", "UTC")
    assert '"INET" is not in the catalog' in str(caught.value.__cause__)


def test_each_type_is_asked_once() -> None:
    survives_arrow.cache_clear()
    for _ in range(3):
        survives_arrow("UUID")
        survives_arrow("BIGINT")
    assert survives_arrow.cache_info().misses == 2


# ---------------------------------------------------------------------------
# carry_query and restoring_select
# ---------------------------------------------------------------------------


def test_plain_query_runs_its_own_text_with_no_entry(
    conn: duckdb.DuckDBPyConnection,
) -> None:
    spy = _SpyConnection(conn)
    carried = carry_query(cast("duckdb.DuckDBPyConnection", spy), _PLAIN_SQL, ())
    assert spy.statements == [f"DESCRIBE {_PLAIN_SQL}", _PLAIN_SQL]
    assert [field.metadata for field in carried.data.schema] == [None] * 5
    assert carried.data.schema.equals(
        conn.execute(_PLAIN_SQL).fetch_arrow_table().schema, check_metadata=True
    )
    assert carried.restoring_select("carried") == "SELECT * FROM carried"


def test_lost_columns_are_text_naming_their_type(
    conn: duckdb.DuckDBPyConnection,
) -> None:
    carried = carry_query(conn, typed_select(TYPED_COLUMNS, ALL_VERSIONS), ())
    assert carried.types == typed_schema(TYPED_COLUMNS)
    assert _entries(carried.data) == {c.name: c.sql_type for c in TYPED_COLUMNS}
    for column in TYPED_COLUMNS:
        assert str(carried.data.schema.field(column.name).type) == "string"
        assert carried.data.column(column.name).to_pylist() == list(column.texts)


def test_restoring_select_returns_types_and_values(
    conn: duckdb.DuckDBPyConnection,
) -> None:
    sql = typed_select(TYPED_COLUMNS, ALL_VERSIONS)
    types, rows = _restore(conn, carry_query(conn, sql, ()))
    assert tuple(types) == typed_schema(TYPED_COLUMNS)
    assert rows == conn.execute(sql).fetchall()


def test_empty_result_keeps_its_types(conn: duckdb.DuckDBPyConnection) -> None:
    carried = carry_query(conn, typed_select(TYPED_COLUMNS, {}), ())
    assert carried.data.num_rows == 0
    assert _entries(carried.data) == {c.name: c.sql_type for c in TYPED_COLUMNS}
    types, rows = _restore(conn, carried)
    assert tuple(types) == typed_schema(TYPED_COLUMNS)
    assert rows == []


def test_union_of_surviving_members_keeps_each_value_s_member(
    conn: duckdb.DuckDBPyConnection,
) -> None:
    """Beside a text-carried column too, the union itself is not text."""
    union = "UNION(n BIGINT, s VARCHAR)"
    carried = carry_query(
        conn,
        f"SELECT CAST(x AS {union}) AS u, CAST(NULL AS UUID) AS lost"
        f" FROM (SELECT union_value(n := 5::BIGINT)::{union} AS x"
        f" UNION ALL SELECT union_value(s := '5')::{union})",
        (),
    )
    assert _entries(carried.data) == {"lost": "UUID"}
    conn.register("carried", carried.data)
    tags = conn.execute(
        f"SELECT union_tag(u)::VARCHAR FROM ({carried.restoring_select('carried')})"
    ).fetchall()
    assert tags == [("n",), ("s",)]


def test_columns_of_equal_names_stay_distinct(
    conn: duckdb.DuckDBPyConnection,
) -> None:
    first, second, *_ = UUID_COLUMN.texts
    sql = f"SELECT '{first}'::UUID AS id, '{second}'::UUID AS \"ID\", 7 AS id"
    carried = carry_query(conn, sql, ())
    assert carried.types == (("id", "UUID"), ("ID", "UUID"), ("id", "INTEGER"))
    assert carried.data.schema.names == ["id", "ID", "id"]
    assert [column.to_pylist() for column in carried.data.columns] == [
        [first],
        [second],
        [7],
    ]


def test_parameters_and_a_closing_comment(conn: duckdb.DuckDBPyConnection) -> None:
    text = UUID_COLUMN.texts[0]
    carried = carry_query(conn, "SELECT CAST(? AS UUID) AS id -- the key", (text,))
    assert carried.data.column("id").to_pylist() == [text]


def test_many_ordered_rows_keep_their_order(conn: duckdb.DuckDBPyConnection) -> None:
    count = 200_000
    sql = (
        "SELECT (i * 7919) % 200000 AS n, CAST((i * 7919) % 200000 AS HUGEINT) AS big"
        f" FROM range({count}) AS r(i) ORDER BY n DESC"
    )
    carried = carry_query(conn, sql, ())
    assert _entries(carried.data) == {"big": "HUGEINT"}
    assert carried.data.column("n").to_pylist() == list(range(count - 1, -1, -1))


# ---------------------------------------------------------------------------
# Emit.query_typed
# ---------------------------------------------------------------------------


def test_query_typed_carries_the_emit_s_query(tmp_path: Path) -> None:
    with open_emit(write_minimal_emit(tmp_path)) as emit:
        carried = emit.query_typed(typed_select(TYPED_COLUMNS, ALL_VERSIONS), ())
    assert carried.types == typed_schema(TYPED_COLUMNS)
    rows = zip(*(column.to_pylist() for column in carried.data.columns), strict=True)
    assert [(str(k), *rest) for k, *rest in rows] == typed_texts(
        TYPED_COLUMNS, ALL_VERSIONS
    )


@pytest.mark.parametrize(
    "sql",
    ["CREATE TABLE x (a INTEGER)", "SELECT no_such_column", "SELECT error('late')"],
)
def test_query_typed_failure_is_a_run_database_error(tmp_path: Path, sql: str) -> None:
    with open_emit(write_minimal_emit(tmp_path)) as emit:
        with pytest.raises(RunDatabaseError, match="query_typed failed"):
            emit.query_typed(sql, ())


def test_query_typed_names_a_type_it_cannot_carry(tmp_path: Path) -> None:
    union = "UNION(n HUGEINT, s VARCHAR)"
    with open_emit(write_minimal_emit(tmp_path)) as emit:
        with pytest.raises(RunDatabaseError) as caught:
            emit.query_typed(f"SELECT CAST(NULL AS {union}) AS u", ())
    assert union in str(caught.value)
    assert "which member a value is" in str(caught.value)


# ---------------------------------------------------------------------------
# typed_relation
# ---------------------------------------------------------------------------


def _relations(conn: duckdb.DuckDBPyConnection) -> list[tuple[object, ...]]:
    """Every table and view on `conn` that DuckDB did not make."""
    return conn.execute(
        "SELECT view_name FROM duckdb_views() WHERE NOT internal"
        " UNION ALL SELECT table_name FROM duckdb_tables() WHERE NOT internal"
    ).fetchall()


def _text_naming(sql_type: str) -> pa.Table:
    """One text-carried column `x` whose field names `sql_type`."""
    import pyarrow as pa

    field = pa.field("x", pa.string(), metadata={DUCKDB_TYPE_KEY: sql_type})
    return pa.table([pa.array(["1"])], schema=pa.schema([field]))


_RELATION_QUERIES = [
    pytest.param(_PLAIN_SQL, id="plain"),
    pytest.param(typed_select(TYPED_COLUMNS, ALL_VERSIONS), id="typed"),
]


@pytest.mark.parametrize("sql", _RELATION_QUERIES)
def test_typed_relation_has_each_column_s_own_type(
    conn: duckdb.DuckDBPyConnection, sql: str
) -> None:
    carried = carry_query(conn, sql, ())

    with typed_relation(conn, "rel", carried.data):
        described = conn.execute("DESCRIBE rel").fetchall()
        rows = conn.execute("SELECT * FROM rel").fetchall()

    assert tuple((row[0], row[1]) for row in described) == carried.types
    assert rows == conn.execute(sql).fetchall()


@pytest.mark.parametrize("sql", _RELATION_QUERIES)
def test_typed_relation_is_gone_after_its_block(
    conn: duckdb.DuckDBPyConnection, sql: str
) -> None:
    """Nothing stays on the connection, so the name can be taken again."""
    data = carry_query(conn, sql, ()).data

    for _ in range(2):
        with typed_relation(conn, "rel", data):
            assert ("rel",) in _relations(conn)
        assert _relations(conn) == []


@pytest.mark.parametrize("sql", _RELATION_QUERIES)
def test_typed_relation_is_gone_after_an_exception(
    conn: duckdb.DuckDBPyConnection, sql: str
) -> None:
    data = carry_query(conn, sql, ()).data

    with pytest.raises(KeyError), typed_relation(conn, "rel", data):
        raise KeyError("inside the block")

    assert _relations(conn) == []


@pytest.mark.parametrize(
    ("sql_type", "error"),
    [
        pytest.param("UUID); DROP", SidecarStructureError, id="not-a-name"),
        pytest.param("NOPE", duckdb.CatalogException, id="no-such-type"),
    ],
)
def test_typed_relation_of_a_bad_type_name_leaves_nothing(
    conn: duckdb.DuckDBPyConnection, sql_type: str, error: type[Exception]
) -> None:
    """The block does not run, and the rows are not left registered."""
    entered = False

    with pytest.raises(error), typed_relation(conn, "rel", _text_naming(sql_type)):
        entered = True

    assert not entered
    assert _relations(conn) == []


# ---------------------------------------------------------------------------
# carry_query_batches
# ---------------------------------------------------------------------------


def test_batches_carry_what_carry_query_carries(
    conn: duckdb.DuckDBPyConnection,
) -> None:
    """The batches hold carry_query's rows in order, under its schema (the
    text-carried entries included), each at most `batch_rows` rows."""
    sql = (
        "SELECT i AS n, CAST(i AS HUGEINT) AS big FROM range(10000) AS r(i)"
        " ORDER BY n DESC"
    )
    whole = carry_query(conn, sql, ())
    with carry_query_batches(conn, sql, (), 2048) as carried:
        batches = list(carried.batches)
    assert carried.types == whole.types
    assert carried.schema.equals(whole.data.schema, check_metadata=True)
    assert len(batches) > 1
    assert all(batch.num_rows <= 2048 for batch in batches)
    assert all(
        batch.schema.equals(carried.schema, check_metadata=True) for batch in batches
    )
    assert pa.Table.from_batches(batches, schema=carried.schema).equals(whole.data)


def test_batches_of_a_plain_query_have_no_entry(
    conn: duckdb.DuckDBPyConnection,
) -> None:
    with carry_query_batches(conn, _PLAIN_SQL, (), 10) as carried:
        rows = [batch.to_pylist() for batch in carried.batches]
    assert [field.metadata for field in carried.schema] == [None] * 5
    assert [row for batch in rows for row in batch] == carry_query(
        conn, _PLAIN_SQL, ()
    ).data.to_pylist()


def test_batches_read_the_connection_s_temporary_tables(
    conn: duckdb.DuckDBPyConnection,
) -> None:
    """The statement runs on the connection itself, so it reads its temp tables."""
    conn.execute("CREATE TEMP TABLE staged AS SELECT 3 AS x")
    with carry_query_batches(conn, "SELECT x FROM temp.staged", (), 10) as carried:
        assert [b.to_pylist() for b in carried.batches] == [[{"x": 3}]]


def test_connection_is_free_after_the_body(conn: duckdb.DuckDBPyConnection) -> None:
    """Leaving the body part-read closes the result; the connection runs on."""
    sql = "SELECT i FROM range(100000) AS r(i)"
    with carry_query_batches(conn, sql, (), 2048) as carried:
        next(carried.batches)
    assert conn.execute("SELECT 1").fetchall() == [(1,)]
