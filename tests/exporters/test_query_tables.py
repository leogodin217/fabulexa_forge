"""Query tables in a full export (`exporters.query_tables`), on the small shop.

What the owner's page calls good, each on its own query: visits from actions; what
each customer ordered in a month less what came back, and the average per region
from that; and whoever runs the config's query on the published tables gets the
published table. Beside them the uses that are no summary: a wide table, a bridge
table, the latest row for each thing.

Then what must hold of every one (the order of its rows, a key that is counted and
not declared, links that are counted, one run per query) and each refusal, which
names the table, speaks of the author's own lines and leaves nothing written.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import duckdb
import pytest
from _support.conformant import assert_conformant
from _support.notices import discard_notice_sink
from _support.shop_world import DAY, TAPE_END, build_shop_emit, export_shop, shop_config

from exporters.dimensional.test_journey_grain import (
    _config,
    _journey_table,
    write_journey_world,
)
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config import models
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.errors import (
    ExportError,
    QueryTableRefused,
    ReadmeOverlayUnknownTable,
)
from fabulexa_forge.exporters import query_tables
from fabulexa_forge.exporters.companion.overlay import ReadmeOverlay
from fabulexa_forge.exporters.dimensional.export import export_dimensional
from fabulexa_forge.exporters.dimensional.warehouse import Warehouse
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.query_spec import query_spec_arrow
from fabulexa_forge.exporters.supplements import load_supplements
from fabulexa_forge.incremental.driver import export_incremental_next, export_window
from fabulexa_forge.incremental.windows import parse_range
from fabulexa_forge.playback.refusal import PlaybackRefused
from fabulexa_forge.playback.shaped import open_shaped_playback
from fabulexa_forge.query_text import QueryText
from fabulexa_forge.reader import staging
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import RunDatabaseError

if TYPE_CHECKING:
    from fabulexa_forge.reader.staging import StagedRelation

Format = Literal["csv", "duckdb"]
Rows = list[tuple[object, ...]]

_SESSION = {
    "name": "fact_session",
    "description": "One row per visit to the shop.",
    "key": ["visit"],
    "references": {"customer_id": "dim_customer.customer_id"},
    "query": """
        SELECT visit,
               min(customer_id) AS customer_id,
               min(occurred_at) AS started_at,
               count(*) FILTER (WHERE action = 'view')     AS product_views,
               count(*) FILTER (WHERE action = 'purchase') AS lines_bought
        FROM fact_action
        GROUP BY visit
    """,
}
_REVENUE = {
    "name": "customer_month",
    "key": ["customer_id", "month"],
    "query": """
        WITH moved AS (
          SELECT customer_id, ordered_at AS moved_at, cents FROM fact_order
          UNION ALL
          SELECT customer_id, returned_at, -cents FROM fact_return
        )
        SELECT customer_id, date_trunc('month', moved_at)::DATE AS month,
               CAST(sum(cents) AS BIGINT) AS cents
        FROM moved GROUP BY ALL
    """,
}
_REGION = {
    "name": "region_month",
    "key": ["region", "month"],
    "query": """
        SELECT region, month, round(avg(cents), 2) AS mean_cents
        FROM customer_month JOIN dim_customer USING (customer_id)
        GROUP BY ALL
    """,
}
_WIDE = {
    "name": "order_wide",
    "key": ["order_id"],
    "query": """
        SELECT o.*, c.* EXCLUDE (customer_id), d.month_name
        FROM fact_order o
        JOIN dim_customer c USING (customer_id)
        JOIN dim_date d USING (date_key)
    """,
}
_BRIDGE = {
    "name": "customer_did",
    "key": ["customer_id", "action"],
    "query": "SELECT DISTINCT customer_id, action FROM fact_action",
}
_LATEST = {
    "name": "last_action",
    "key": ["customer_id"],
    "query": """
        SELECT customer_id, action, occurred_at FROM fact_action
        QUALIFY row_number() OVER (PARTITION BY customer_id ORDER BY occurred_at DESC) = 1
    """,
}
_LATEST_ON = {
    "name": "last_visit",
    "key": ["customer_id"],
    "query": """
        SELECT DISTINCT ON (customer_id) customer_id, visit
        FROM fact_action ORDER BY customer_id, occurred_at DESC
    """,
}
# The one on top stands first: the config's order is free.
_ALL = (_REGION, _SESSION, _REVENUE, _WIDE, _BRIDGE, _LATEST, _LATEST_ON)


@pytest.fixture(scope="module")
def shop(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_shop_emit(tmp_path_factory.mktemp("shop") / "emit")


def _target(tmp_path: Path, fmt: Format, name: str = "out") -> Path:
    return tmp_path / (name if fmt == "csv" else f"{name}.duckdb")


def _published(out: Path) -> duckdb.DuckDBPyConnection:
    """The export's tables under their names, as a learner opens them."""
    if out.suffix == ".duckdb":
        return duckdb.connect(str(out), read_only=True)
    conn = duckdb.connect()
    for file in out.glob("*.csv"):
        conn.execute(
            f"CREATE TABLE \"{file.stem}\" AS FROM read_csv('{file}', header = true,"
            " allow_quoted_nulls = false)"
        )
    return conn


def _rows(emit_dir: Path, config: ExportConfig, tmp_path: Path, table: str) -> Rows:
    """One table's rows, in file order, of a fresh DuckDB export."""
    out = _target(tmp_path, "duckdb")
    export_shop(emit_dir, config, out, "duckdb")
    with _published(out) as conn:
        return conn.execute(f'FROM "{table}"').fetchall()


def _one(name: str, key: str, query: str, **rest: object) -> dict[str, object]:
    return {"name": name, "key": [key], "query": query, **rest}


def _texts(rows: Rows) -> list[tuple[str, ...]]:
    return [tuple(map(str, row)) for row in rows]


# ---------------------------------------------------------------------------
# What it is for
# ---------------------------------------------------------------------------


def test_the_shop_is_a_conforming_bundle(shop: Path) -> None:
    assert_conformant(shop)


_EXPECTED: dict[str, list[tuple[str, ...]]] = {
    "fact_session": [
        ("s01", "c001", "2024-01-06 00:00:00", "2", "1"),
        ("s02", "c002", "2024-01-30 00:00:00", "1", "0"),
        ("s03", "c002", "2024-02-08 00:00:00", "1", "1"),
        ("s04", "c003", "2024-03-03 00:00:00", "0", "0"),
    ],
    # c001 returned something in February and ordered nothing.
    "customer_month": [
        ("c001", "2024-01-01", "1500"),
        ("c001", "2024-02-01", "-1000"),
        ("c002", "2024-02-01", "2000"),
        ("c003", "2024-02-01", "700"),
    ],
    "region_month": [
        ("north", "2024-01-01", "1500.0"),
        ("north", "2024-02-01", "-150.0"),
        ("south", "2024-02-01", "2000.0"),
    ],
    "customer_did": [
        ("c001", "cart"),
        ("c001", "purchase"),
        ("c001", "view"),
        ("c002", "cart"),
        ("c002", "purchase"),
        ("c002", "view"),
        ("c003", "cart"),
    ],
    "last_action": [
        ("c001", "purchase", "2024-01-06 03:00:00"),
        ("c002", "purchase", "2024-02-08 01:00:00"),
        ("c003", "cart", "2024-03-03 00:00:00"),
    ],
    "last_visit": [("c001", "s01"), ("c002", "s03"), ("c003", "s04")],
}


@pytest.mark.parametrize("fmt", ["csv", "duckdb"])
def test_each_use_gives_its_table(shop: Path, tmp_path: Path, fmt: Format) -> None:
    """Sums, a table on top of another, a bridge, the latest row: the rows, traced by
    hand from the shop, in both formats and in the order of their keys. The wide
    table has every column of the fact, then the customer's, then the month's name."""
    out = _target(tmp_path, fmt)
    report = export_shop(shop, shop_config(_ALL), out, fmt)
    assert [t.name for t in report.tables][-len(_ALL) :] == [q["name"] for q in _ALL]
    with _published(out) as conn:
        found = {
            name: _texts(conn.execute(f"FROM {name}").fetchall()) for name in _EXPECTED
        }
        wide = conn.execute("FROM order_wide")
        columns = [column[0] for column in wide.description]
        first = tuple(map(str, wide.fetchall()[0]))
    assert found == _EXPECTED
    assert columns == [
        *("order_id", "customer_id", "cents", "ordered_at", "date_key"),
        *("customer_name", "region", "group", "month_name"),
    ]
    assert first == (
        *("o001", "c001", "1000", "2024-01-06 00:00:00", "20240106"),
        *("Ann", "north", "retail", "January"),
    )


@pytest.mark.parametrize("fmt", ["csv", "duckdb"])
def test_the_manifests_query_gives_the_published_table(
    shop: Path, tmp_path: Path, fmt: Format
) -> None:
    """A learner runs the query that the manifest shows on the tables they were
    given, and gets the table they were given."""
    out = _target(tmp_path, fmt)
    export_shop(shop, shop_config(_ALL), out, fmt)
    where = out if fmt == "csv" else tmp_path
    (manifest,) = where.glob("*manifest.json")
    tables = json.loads(manifest.read_text(encoding="utf-8"))["tables"]
    queries = {t["name"]: t["query"]["sql"] for t in tables if "query" in t}
    assert queries.keys() == {q["name"] for q in _ALL}
    with _published(out) as conn:
        for name, sql in queries.items():
            published = conn.execute(f"FROM {name} ORDER BY ALL").fetchall()
            assert published
            by_hand = conn.execute(f"FROM ({sql}) ORDER BY ALL").fetchall()
            assert by_hand == published, name


# ---------------------------------------------------------------------------
# What holds of every one
# ---------------------------------------------------------------------------


def test_rows_stand_in_the_authors_order_or_the_keys(
    shop: Path, tmp_path: Path
) -> None:
    """The query's own order at its end counts, the config's key where there is
    none; an order inside a WITH is none."""
    ordered = "SELECT order_id, cents FROM fact_order ORDER BY cents DESC, order_id"
    config = shop_config(
        [
            _one("top_two", "order_id", f"{ordered} LIMIT 2"),
            _one("by_cents", "order_id", f"{ordered}; -- the dearest first"),
            _one("by_key", "order_id", f"WITH o AS ({ordered}) FROM o"),
        ]
    )
    out = _target(tmp_path, "duckdb")
    export_shop(shop, config, out, "duckdb")
    with _published(out) as conn:
        found = {
            name: [row[0] for row in conn.execute(f"FROM {name}").fetchall()]
            for name in ("top_two", "by_cents", "by_key")
        }
    assert found == {
        "top_two": ["o003", "o001"],
        "by_cents": ["o003", "o001", "o004", "o002"],
        "by_key": ["o001", "o002", "o003", "o004"],
    }


def test_two_exports_give_the_same_bytes(shop: Path, tmp_path: Path) -> None:
    config = shop_config(_ALL)
    outs = [_target(tmp_path, "csv", name) for name in ("a", "b")]
    for out in outs:
        export_shop(shop, config, out, "csv")
    a, b = ({f.name: f.read_bytes() for f in out.iterdir()} for out in outs)
    assert a == b
    assert "customer_month.csv" in a


def test_the_key_is_no_primary_key(shop: Path, tmp_path: Path) -> None:
    """A repeated key has to be writable on a corrupted bundle."""
    out = _target(tmp_path, "duckdb")
    report = export_shop(shop, shop_config([_SESSION]), out, "duckdb")
    assert report.tables[-1].keys is None
    with _published(out) as conn:
        query = "SELECT count(*) FROM duckdb_constraints() WHERE table_name = ?"
        assert conn.execute(query, ["fact_session"]).fetchall() == [(0,)]


def test_a_query_runs_once_and_on_one_thread(
    shop: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The key count, the links, a query on top and the writer all read its answer."""
    built: list[StagedRelation] = []
    build = staging._build

    def recording(conn: duckdb.DuckDBPyConnection, relation: StagedRelation) -> None:
        built.append(relation)
        build(conn, relation)

    monkeypatch.setattr(staging, "_build", recording)
    export_shop(shop, shop_config(_ALL), _target(tmp_path, "csv"), "csv")
    for query in _ALL:
        text = str(query["query"]).strip()
        (relation,) = [r for r in built if text in r.statements[0]]
        assert relation.author_query
    # Nor is any table that a query reads built twice.
    assert len({relation.name for relation in built}) == len(built)


def test_one_query_table_alone_is_what_it_is_among_all(shop: Path) -> None:
    """What it reads and links to is made and not handed out."""
    config = shop_config(_ALL)
    with open_emit(shop) as emit:
        warehouse = Warehouse(
            emit,
            config,
            resolve_effective_anchor(emit.sidecar.runtime(), None, None, None),
            resolve_election(emit.sidecar, None),
            discard_notice_sink,
            lambda: (),
        )
        at = 60 * DAY
        every = {s.table_name: s for s in warehouse.state(at, None)}
        for name in ("region_month", "fact_session"):
            (alone,) = warehouse.state(at, frozenset({name}))
            assert alone.table_name == name
            rows = query_spec_arrow(emit, alone)
            assert rows.num_rows > 0
            assert rows == query_spec_arrow(emit, every[name])


def test_an_export_without_query_tables_runs_none_of_this(
    shop: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("_described", "_result_columns", "_made", "_check_link"):
        monkeypatch.setattr(query_tables, name, None)
    export_shop(shop, shop_config(), _target(tmp_path, "csv"), "csv")


# ---------------------------------------------------------------------------
# Names and types
# ---------------------------------------------------------------------------


def test_names_are_found_in_any_case_and_told_as_the_export_spells_them(
    shop: Path, tmp_path: Path
) -> None:
    """As in DuckDB. README and manifest look names up as they are written there."""
    query = _one(
        "fact_session",
        "VISIT",
        "SELECT Visit, min(Customer_ID) AS buyer FROM Fact_Action GROUP BY ALL",
        references={"Buyer": "DIM_Customer.CUSTOMER_id"},
        descriptions={"BUYER": "Who came."},
    )
    out = _target(tmp_path, "csv")
    report = export_shop(shop, shop_config([query]), out, "csv")
    table = report.tables[-1]
    assert table.query is not None and table.query.tables == ("fact_action",)
    ((column, (reference,)),) = table.references.items()
    assert (column, reference.table, reference.column) == (
        *("buyer", "dim_customer", "customer_id"),
    )
    assert table.author_descriptions == {"buyer": "Who came."}
    readme = (out / "dimensional-readme.md").read_text(encoding="utf-8")
    assert "- `buyer` (VARCHAR, joins `dim_customer.customer_id`): Who came." in readme


def test_a_with_name_may_be_a_bundles_tables(shop: Path, tmp_path: Path) -> None:
    """`history` is no table of the export: the query reads its own, here one that
    repeats itself."""
    query = (
        "WITH RECURSIVE history AS (SELECT max(cents) AS cents FROM fact_return"
        " UNION ALL SELECT cents - 500 FROM history WHERE cents > 0)"
        " SELECT cents FROM history"
    )
    config = shop_config([_one("countdown", "cents", query)])
    assert _rows(shop, config, tmp_path, "countdown") == [(0,), (500,), (1000,)]


def test_a_query_reads_supplements_or_no_table(shop: Path, tmp_path: Path) -> None:
    """Fixed rows, and an author's own table, an empty text told from a missing one."""
    note = {
        "name": "note",
        "columns": {"id": "BIGINT", "text": "VARCHAR"},
        "rows": [{"id": 1, "text": ""}, {"id": 2, "text": None}],
    }
    config = shop_config(
        [
            _one("fixed", "n", "SELECT * FROM (VALUES (2, 'b'), (1, 'a')) AS v(n, t)"),
            _one("noted", "id", "SELECT id, text IS NULL AS missing FROM note"),
        ],
        supplements=[note],
    )
    out = _target(tmp_path, "duckdb")
    report = export_shop(shop, config, out, "duckdb")
    assert report.tables[-2].query is not None
    assert report.tables[-2].query.tables == ()
    with _published(out) as conn:
        assert conn.execute("FROM fixed").fetchall() == [(1, "a"), (2, "b")]
        assert conn.execute("FROM noted").fetchall() == [(1, False), (2, True)]


@pytest.mark.parametrize("fmt", ["csv", "duckdb"])
def test_unusual_types_come_through(shop: Path, tmp_path: Path, fmt: Format) -> None:
    """A HUGEINT sum, a length of days, a list, an ENUM and a missing column."""
    query = _one(
        "odd",
        "customer_id",
        "SELECT customer_id, sum(cents) AS total, max(ordered_at) - min(ordered_at)"
        " AS span, list(cents ORDER BY cents) AS each, 'a'::ENUM('a', 'b''c') AS kind,"
        " NULL AS nothing FROM fact_order GROUP BY ALL",
    )
    on_top = _one("odd_again", "customer_id", "SELECT * FROM odd")
    out = _target(tmp_path, fmt)
    report = export_shop(shop, shop_config([on_top, query]), out, fmt)
    types = ["VARCHAR", "HUGEINT", "INTERVAL", "BIGINT[]", "ENUM('a', 'b''c')"]
    for table in report.tables[-2:]:
        assert [t for _, t in table.columns] == [*types, "INTEGER"]
    if fmt == "csv":
        for name in ("odd", "odd_again"):
            lines = (out / f"{name}.csv").read_text(encoding="utf-8").splitlines()
            assert lines[1] == 'c001,1500,15 days,"[500, 1000]",a,'


_HISTORY = {
    "name": "history",
    "role": "dim",
    "scd": "type1",
    "source": {"grain": "records", "kind": "customer"},
    "key": ["id"],
    "columns": [{"name": "id", "from": "record_id"}],
}


def test_a_warehouse_table_called_history_hides_nothing(
    shop: Path, tmp_path: Path
) -> None:
    """The query reads the warehouse's `history`; the bundle's own is what it was for
    whatever reads it on the same connection afterwards."""
    config = shop_config(
        [_one("seen", "id", "SELECT id FROM history")],
        dimensional={"tables": [_HISTORY]},
    )
    with open_emit(shop) as emit:
        before = emit.query("SELECT count(*) FROM history", ())
        queries = query_tables.read_query_tables(config)
        finished = {"history": _finished(emit, "SELECT 'x' AS id")}
        plan = query_tables.plan_query_tables(
            emit,
            queries,
            {"history": [("id", "VARCHAR")]},
            "create",
            discard_notice_sink,
        )
        made = query_tables.compile_query_tables(
            emit, plan, finished, discard_notice_sink
        )
        assert emit.query(made["seen"].sql, ()) == [("x",)]
        assert emit.query("SELECT count(*) FROM history", ()) == before
    assert _rows(shop, config, tmp_path, "seen") == [("c001",), ("c002",), ("c003",)]


def _everywhere(emit_dir: Path, config: ExportConfig, tmp_path: Path) -> list[Rows]:
    """The first query table of `config` at the bundle's end, as each kind of export
    gives it: in full, after the last portion, in a range, and on a playback head by
    `state` and by `window`."""
    (name, *_) = [decl.name for decl in config.query_tables or []]
    supplements = load_supplements(config, Path())
    given = (discard_notice_sink, None, supplements)
    full, drip, ranged = (tmp_path / f"{n}.duckdb" for n in ("full", "drip", "range"))
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(
            emit.sidecar.runtime(), None, datetime(2024, 1, 1), "UTC"
        )
        span = parse_range("2024-01-01", "2024-04-01", anchor)
        export_dimensional(emit, config, full, "duckdb", anchor, *given)
        while export_incremental_next(
            emit, config, drip, "duckdb", anchor, *given
        ).report:
            pass
        export_window(emit, config, ranged, "duckdb", anchor, span, None, *given)
        head = open_shaped_playback(emit, config, anchor, discard_notice_sink)
        asked = (*head.state(TAPE_END, [name]), *head.window(10, TAPE_END, [name]))
    answers = [[tuple(row.values()) for row in t.table.to_pylist()] for t in asked]
    for out in (full, drip, ranged):
        with _published(out) as conn:
            answers.append(conn.execute(f'FROM "{name}"').fetchall())
    return answers


def test_what_a_query_reads_comes_from_the_bundle_in_every_export(
    shop: Path, tmp_path: Path
) -> None:
    """DuckDB finds nothing of the bundle while it runs a query; the tables that the
    query reads are made from it all the same: declared ones, one of them called as a
    table of the bundle is, one in two parts, a supplement, the calendar, another query
    table. Would catch: an input that is built only when the query asks for it."""
    note = {"name": "note", "columns": {"n": "BIGINT"}, "rows": [{"n": 7}]}
    own = _one("own", "id", "SELECT id, n FROM history, note")
    top = _one(
        "top",
        "id",
        "SELECT id, n, min(day_name) AS first FROM own, dim_date"
        " WHERE date = DATE '2024-01-01' GROUP BY ALL",
    )
    config = shop_config(
        [top, own], dimensional={"tables": [_HISTORY]}, supplements=[note]
    )
    first_day = [(f"c00{i}", 7, "Monday") for i in (1, 2, 3)]
    assert _everywhere(shop, config, tmp_path) == [first_day] * 5

    journey = tmp_path / "journey"
    journey.mkdir()
    write_journey_world(journey)
    parts = {
        **_config(_journey_table()),
        "query_tables": [
            _one(
                "longest",
                "state",
                "SELECT state, count(*) AS n FROM fact_journey GROUP BY state",
            )
        ],
        "incremental": {"period": "day"},
    }
    answers = _everywhere(journey, ExportConfig.model_validate(parts), tmp_path / "j")
    assert answers == [answers[0]] * 5
    assert len(answers[0]) == 4


_SLIPPED = ("history", "main.history", "records__customer")


def _slips_through(monkeypatch: pytest.MonkeyPatch, table: str) -> ExportConfig:
    """A config whose query `q` reads a table of the bundle, as if the text check had
    taken its name for one of the query's own."""
    text = f"SELECT DISTINCT record_id FROM {table}"
    slipped = QueryText(reads=(), ordered=False, select=text)
    monkeypatch.setattr(models, "read_query", lambda _text, _finished: slipped)
    return shop_config([_one("q", "record_id", text)])


@pytest.mark.parametrize("step", ["described", "run"])
@pytest.mark.parametrize("table", _SLIPPED)
def test_a_query_past_the_text_check_does_not_find_the_bundle(
    shop: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, table: str, step: str
) -> None:
    """Would catch: raw rows in a published table where a newer DuckDB reads a name in
    another way than the check does. The path that keeps them out is set for the
    description, and, should that ever let one pass, for the run."""
    config = _slips_through(monkeypatch, table)
    if step == "run":
        monkeypatch.setattr(
            query_tables, "_result_columns", lambda *_: [("record_id", "VARCHAR")]
        )
    message = _refusal(shop, tmp_path, config, QueryTableRefused)
    name = table.removeprefix("main.")
    assert message.startswith(
        f"query table 'q': Catalog Error: Table with name {name} does not exist!"
    )


def test_a_query_leaves_the_connection_as_it_was(shop: Path) -> None:
    """After a good query, one refused by its columns and one that fails on a value,
    whoever reads the bundle next finds it, on the threads that were asked for."""
    setting = (
        "SELECT current_setting('threads'), current_setting('search_path'),"
        " (SELECT count(*) FROM history), (SELECT count(*) FROM main.records__order)"
    )
    with open_emit(shop) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)

        def last(query: str) -> Any:
            config = shop_config([_one("q", "visit", query)])
            head = open_shaped_playback(emit, config, anchor, discard_notice_sink)
            return head.state(TAPE_END, ["q"])[0].table.num_rows

        before = emit.query(setting, ())
        assert before[0][0] != 1
        assert last("SELECT DISTINCT visit FROM fact_action") == 4
        assert emit.query(setting, ()) == before
        for error, query in (
            (QueryTableRefused, "SELECT nope AS visit FROM fact_action"),
            (PlaybackRefused, "SELECT visit::BIGINT AS visit FROM fact_action"),
        ):
            with pytest.raises(error, match="query table 'q'"):
                last(query)
            assert emit.query(setting, ()) == before


def _finished(emit: Any, select: str) -> Any:
    """`select` as a compiled table that is stored whole."""
    from _support.table_shapes import bare_shape

    from fabulexa_forge.exporters.dimensional.whole_tables import WholeTables
    from fabulexa_forge.exporters.query_spec import QuerySpec

    whole = WholeTables(frozenset({"t"}))
    shape = bare_shape("dimension")
    whole.store(
        QuerySpec(table_name="t", parts=(select,), write_mode="create", shape=shape),
        None,
    )
    return whole.specs["t"]


# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------


def _refusal(
    shop: Path, tmp_path: Path, config: ExportConfig, error: type[ExportError]
) -> str:
    """The message with which both formats refuse, nothing left behind."""
    messages = set()
    for fmt in ("csv", "duckdb"):
        here = tmp_path / fmt
        here.mkdir()
        with pytest.raises(error) as refused:
            export_shop(shop, config, _target(here, fmt), fmt)  # type: ignore[arg-type]
        assert list(here.iterdir()) == []
        messages.add(str(refused.value))
    (message,) = messages
    return message


_FROM_COLUMNS: dict[str, tuple[dict[str, Any], str]] = {
    "a column that does not exist": (
        {"query": "SELECT visit,\n       custmer_id\nFROM fact_action"},
        "query table 'q': Binder Error: Referenced column \"custmer_id\" not found in"
        ' FROM clause!\nCandidate bindings: "customer_id"',
    ),
    "a sum of a text": (
        {"query": "SELECT visit, sum(action) AS n FROM fact_action GROUP BY visit"},
        "query table 'q': Binder Error: No function matches",
    ),
    "no name": (
        {"query": "SELECT visit, count(*) FROM fact_action GROUP BY visit"},
        "query table 'q': result column 'count_star()' has no usable name; name it"
        " with AS",
    ),
    "a name declared columns may not have": (
        {"query": 'SELECT visit, 1 AS "a b" FROM fact_action'},
        "result column 'a b' has no usable name",
    ),
    "a reserved name": (
        {"query": "SELECT visit, 1 AS last_mutation_sim_time FROM fact_action"},
        "result column 'last_mutation_sim_time' has a reserved name",
    ),
    "a reserved name, in another case": (
        {"query": "SELECT visit, 1 AS Last_Mutation_Sim_Time FROM fact_action"},
        "result column 'Last_Mutation_Sim_Time' has a reserved name",
    ),
    "a name twice": (
        {
            "query": "SELECT a.*, c.* FROM fact_action a JOIN dim_customer c"
            " USING (customer_id)"
        },
        "two result columns are named 'customer_id'; rename one with AS, or leave it"
        " out: SELECT a.*, b.* EXCLUDE (…)",
    ),
    "a name twice, in another case": (
        {"query": "SELECT visit, 1 AS n, 2 AS N FROM fact_action"},
        "two result columns are named 'n' and 'N'; to DuckDB, upper and lower case are"
        " the same; rename one with AS",
    ),
    "a type no file holds": (
        {"query": "SELECT visit, union_value(a := 1::HUGEINT) AS u FROM fact_action"},
        "result column 'u' is a UNION(a HUGEINT), which cannot be exported",
    ),
    "a key column that does not exist": (
        {"key": ["visits"]},
        "query table 'q': key: the query's result has no column 'visits'; it has"
        " visit, customer_id",
    ),
    "a described column that does not exist": (
        {"descriptions": {"vist": "The visit."}},
        "descriptions: the query's result has no column 'vist'",
    ),
    "a column described twice": (
        {"descriptions": {"visit": "The visit.", "Visit": "A visit."}},
        "descriptions: names column 'visit' twice",
    ),
    "a linking column that does not exist": (
        {"references": {"customer": "dim_customer.customer_id"}},
        "references: the query's result has no column 'customer'",
    ),
    "a link to a table that does not exist": (
        {"references": {"customer_id": "dim_custmer.customer_id"}},
        "references: 'customer_id' links to 'dim_custmer.customer_id', and this export"
        " has no table 'dim_custmer'; it has dim_customer, fact_order",
    ),
    "a link to a column that does not exist": (
        {"references": {"customer_id": "dim_customer.id"}},
        "references: 'customer_id' links to 'dim_customer.id', and 'dim_customer' has"
        " no column 'id'; it has customer_id, customer_name",
    ),
}


@pytest.mark.parametrize("case", _FROM_COLUMNS)
def test_what_the_columns_show_is_refused_before_a_query_runs(
    shop: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Also before the queries of other tables, though this one stands last."""
    update, expected = _FROM_COLUMNS[case]
    query = {
        "name": "q",
        "key": ["visit"],
        "query": "SELECT DISTINCT visit, customer_id FROM fact_action",
        **update,
    }
    monkeypatch.setattr(query_tables, "_made", None)
    message = _refusal(
        shop, tmp_path, shop_config([_SESSION, query]), QueryTableRefused
    )
    assert expected in message
    assert message.startswith("query table 'q': ")
    assert "_forge" not in message


_NEEDS_EXTENSION = {
    "SELECT visit, ('10.0.0.1'::INET)::VARCHAR AS x FROM fact_action": (
        "the type INET belongs to DuckDB's extension 'inet', and a query can use only"
        " what DuckDB has built in; keep the value as text"
    ),
    "SELECT visit, stem(action, 'english') AS x FROM fact_action": (
        "the function stem() belongs to DuckDB's extension 'fts', and a query can use"
        " only what DuckDB has built in"
    ),
}


@pytest.mark.parametrize("holds", ["nothing", "the extension"])
@pytest.mark.parametrize("query", _NEEDS_EXTENSION)
def test_a_query_that_needs_an_extension_is_refused(
    shop: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, query: str, holds: str
) -> None:
    """Whatever the home folder holds, and nothing is put there. The extension is a
    stand-in, a file of that name in the place where DuckDB looks: DuckDB would stumble
    over it if it tried to load it. Would catch: an export that works on the author's
    computer and on no other, or one that downloads program code."""
    home = tmp_path / "home"
    platform = duckdb.sql("PRAGMA platform").fetchall()[0][0]
    folder = home / ".duckdb/extensions" / f"v{duckdb.__version__}" / platform
    folder.mkdir(parents=True)
    if holds == "the extension":
        for name in ("inet", "fts"):
            (folder / f"{name}.duckdb_extension").write_text("a stand-in")
    before = sorted(home.rglob("*"))
    monkeypatch.setenv("HOME", str(home))

    config = shop_config([_one("q", "visit", query)])
    exports = tmp_path / "exports"
    exports.mkdir()
    message = _refusal(shop, exports, config, QueryTableRefused)
    assert message == f"query table 'q': {_NEEDS_EXTENSION[query]}"
    assert sorted(home.rglob("*")) == before


@pytest.mark.parametrize(
    ("expression", "said"),
    [
        (
            "stemm(action)",
            "Scalar Function with name stemm does not exist!\nDid you mean",
        ),
        ("action::INETT", "Type with name INETT does not exist!"),
    ],
)
def test_a_misspelt_type_or_function_keeps_duckdbs_message(
    shop: Path, tmp_path: Path, expression: str, said: str
) -> None:
    config = shop_config(
        [_one("q", "visit", f"SELECT visit, {expression} AS x FROM fact_action")]
    )
    message = _refusal(shop, tmp_path, config, QueryTableRefused)
    assert message.startswith(f"query table 'q': Catalog Error: {said}")


def test_what_duckdb_has_built_in_goes_on_working(shop: Path, tmp_path: Path) -> None:
    """JSON, time zones and sorting by a language's rules are extensions by name, and
    part of DuckDB's Python package."""
    query = """
        SELECT customer_id,
               json_extract_string(to_json({'n': customer_name}), 'n') AS name,
               TIMESTAMPTZ '2024-01-01 00:00:00+00' AT TIME ZONE 'Asia/Tokyo' AS at,
               ('{"n": 1}'::JSON ->> 'n')::BIGINT AS n
        FROM dim_customer ORDER BY customer_name COLLATE de
    """
    config = shop_config([_one("q", "customer_id", query)])
    assert _rows(shop, config, tmp_path, "q") == [
        (customer, name, datetime(2024, 1, 1, 9), 1)
        for customer, name in (("c001", "Ann"), ("c002", "Ben"), ("c003", "Cy"))
    ]


_FROM_ROWS: dict[str, tuple[dict[str, Any], str]] = {
    "a value that fails": (
        {"query": "SELECT action_id,\n  CAST(visit AS INTEGER) AS n\nFROM fact_action"},
        "query table 'q': Conversion Error: Could not convert string 's01' to INT32",
    ),
    "a key that repeats": (
        {"key": ["visit"]},
        "query table 'q': key (visit) does not name one row: 3 value(s) repeat,"
        " such as ('s01')",
    ),
    "a key of two columns that repeats": (
        {"key": ["visit", "customer_id"]},
        "key (visit, customer_id) does not name one row: 3 value(s) repeat, such as"
        " ('s01', 'c001')",
    ),
    "a missing key twice": (
        {
            "query": "SELECT nullif(action_id, action_id) AS action_id FROM fact_order"
            " RIGHT JOIN fact_action USING (customer_id)"
        },
        "key (action_id) does not name one row: 1 value(s) repeat, such as (NULL)",
    ),
    "a link without a row": (
        {"references": {"visit": "dim_customer.customer_id"}},
        "references: 'visit' links to 'dim_customer.customer_id', but 4 value(s) have"
        " no row there, such as 's01'",
    ),
}


@pytest.mark.parametrize("case", _FROM_ROWS)
def test_what_the_rows_show_is_refused(shop: Path, tmp_path: Path, case: str) -> None:
    update, expected = _FROM_ROWS[case]
    query = {
        "name": "q",
        "key": ["action_id"],
        "query": "SELECT action_id, visit, customer_id FROM fact_action",
        **update,
    }
    message = _refusal(
        shop, tmp_path, shop_config([query, _SESSION]), QueryTableRefused
    )
    assert expected in message


@pytest.mark.parametrize("line", [1, 2, 9, 10, 100])
def test_a_message_quotes_the_authors_own_line(
    shop: Path, tmp_path: Path, line: int
) -> None:
    """With its number in the author's text, and the mark under the same character,
    also where the number is a digit shorter than in forge's statement."""
    text = "SELECT visit FROM fact_action WHERE" + "\n" * (line - 1) + " nope = 1"
    message = _refusal(
        shop, tmp_path, shop_config([_one("q", "visit", text)]), QueryTableRefused
    )
    quoted, mark = message.splitlines()[-2:]
    assert quoted == f"LINE {line}: {text.splitlines()[line - 1]}"
    assert mark.index("^") == quoted.index("nope")


def test_a_bookkeeping_name_is_refused(shop: Path, tmp_path: Path) -> None:
    for number, name in enumerate(("_export_meta", "_Export_Windows")):
        here = tmp_path / str(number)
        here.mkdir()
        config = shop_config([_one(name, "visit", "SELECT visit FROM fact_action")])
        assert _refusal(shop, here, config, ExportError) == (
            f"query table '{name}' collides with a reserved bookkeeping table name"
        )


def test_an_overlay_slot_is_filled_or_refused(shop: Path, tmp_path: Path) -> None:
    out = _target(tmp_path, "csv")
    slot = ReadmeOverlay(overview=None, table_notes={"fact_session": "Start here."})
    export_shop(shop, shop_config([_SESSION]), out, "csv", slot)
    readme = (out / "dimensional-readme.md").read_text(encoding="utf-8")
    assert "Start here." in readme.partition("### fact_session")[2]
    with pytest.raises(ReadmeOverlayUnknownTable, match="fact_session"):
        export_shop(shop, shop_config([_REVENUE]), tmp_path / "other", "csv", slot)


@pytest.mark.parametrize("link", [None, "references: a link"])
@pytest.mark.parametrize(
    "error", [duckdb.OutOfMemoryException("x"), duckdb.IOException("x")]
)
def test_a_full_machine_is_no_refusal_but_names_the_table(
    error: duckdb.Error, link: str | None
) -> None:
    """A join without its condition fills any machine: the author has to know where."""
    with (
        pytest.raises(RunDatabaseError, match="^query table 'q': query failed: x$"),
        query_tables._author_mistakes("q", link),
    ):
        raise RunDatabaseError("query failed: x") from error


# ---------------------------------------------------------------------------
# Links
# ---------------------------------------------------------------------------

_CODE = {
    "name": "code",
    "columns": {"code": "VARCHAR", "customer": "VARCHAR"},
    "rows": [{"code": "20240106", "customer": "c001"}, {"code": "1", "customer": None}],
}

_HELD_LINKS: dict[str, tuple[str, dict[str, str]]] = {
    "a missing value is none": (
        "SELECT code AS id, customer FROM code",
        {"customer": "dim_customer.customer_id"},
    ),
    "to a column that is not unique": (
        "SELECT customer_id AS id, region FROM dim_customer",
        {"region": "dim_customer.region"},
    ),
    "to the calendar's key": (
        "SELECT order_id AS id, date_key FROM fact_order",
        {"date_key": "dim_date.date_key"},
    ),
    "to its own key": (
        "SELECT customer_id AS id, min(customer_id) OVER () AS first FROM dim_customer",
        {"first": "q.id"},
    ),
    "to a query table that stands later": (
        "SELECT DISTINCT visit AS id FROM fact_action",
        {"id": "fact_session.visit"},
    ),
    "to a table that the query does not read": (
        "SELECT 'c001' AS id",
        {"id": "dim_customer.customer_id"},
    ),
    "a text to a number": (
        "SELECT code AS id FROM code WHERE code <> '1'",
        {"id": "dim_date.date_key"},
    ),
    "an instant to a day": (
        "SELECT date + INTERVAL 1 DAY AS id FROM dim_date WHERE month < 3",
        {"id": "dim_date.date"},
    ),
    "a day to an instant": (
        "SELECT ordered_at::DATE AS id FROM fact_order",
        {"id": "fact_order.ordered_at"},
    ),
    "a decimal to a whole number": (
        "SELECT cents * 1.0 AS id FROM fact_order",
        {"id": "fact_order.cents"},
    ),
    "a whole number to a double": (
        "SELECT cents AS id FROM fact_order",
        {"id": "halves.twice"},
    ),
}


@pytest.mark.parametrize("case", _HELD_LINKS)
def test_a_link_that_holds(shop: Path, tmp_path: Path, case: str) -> None:
    query, links = _HELD_LINKS[case]
    halves = _one(
        "halves", "twice", "SELECT DISTINCT cents / 2 * 2 AS twice FROM fact_order"
    )
    config = shop_config(
        [_one("q", "id", query, references=links), _SESSION, halves],
        supplements=[_CODE],
    )
    out = _target(tmp_path, "csv")
    report = export_shop(shop, config, out, "csv")
    (table,) = [t for t in report.tables if t.name == "q"]
    ((column, (reference,)),) = table.references.items()
    assert {column: f"{reference.table}.{reference.column}"} == links
    assert not reference.partial
    # Only a text and a number need the reader's cast; the README says it by the rule
    # by which forge counted.
    (target,) = links.values()
    readme = (out / "dimensional-readme.md").read_text(encoding="utf-8")
    line = readme.partition("\n### q\n")[2].partition("\n###")[0]
    assert f"joins `{target}`" in line
    assert ("(compare as text)" in line) == (case == "a text to a number")


def test_a_link_between_types_is_counted_as_text(shop: Path, tmp_path: Path) -> None:
    """A text that is no number has no row among numbers; it is no failed cast."""
    query = _one(
        "q",
        "id",
        "SELECT code AS id FROM code UNION ALL SELECT 'x'",
        references={"id": "dim_date.date_key"},
    )
    message = _refusal(
        shop, tmp_path, shop_config([query], supplements=[_CODE]), QueryTableRefused
    )
    assert message == (
        "query table 'q': references: 'id' links to 'dim_date.date_key', but 2 value(s)"
        " have no row there, such as '1'; the link leads from VARCHAR to INTEGER,"
        " which are compared as text: cast 'id' to INTEGER in the query"
    )


@pytest.mark.parametrize("target", ["dim_date.date", "fact_order.ordered_at"])
@pytest.mark.parametrize("cast", ["", "::DATE"])
def test_a_link_from_a_zoned_time_needs_a_cast(
    shop: Path, tmp_path: Path, target: str, cast: str
) -> None:
    """In UTC, where forge counts, `=` finds every row; a reader's join in New York
    finds none. The message says why such a value has none, and what to do. Cast, the published column is a day, the same for every reader."""
    query = _one(
        "q",
        "id",
        f"SELECT (ordered_at AT TIME ZONE 'UTC'){cast} AS id FROM fact_order",
        references={"id": target},
    )
    config = shop_config([query])
    if cast:
        assert len(_rows(shop, config, tmp_path, "q")) == 4
        return
    message = _refusal(shop, tmp_path, config, QueryTableRefused)
    to = "DATE" if target == "dim_date.date" else "TIMESTAMP"
    assert message == (
        f"query table 'q': references: 'id' links to '{target}', but 4 value(s) have"
        " no row there, such as '2024-01-06 00:00:00+00'; the link leads from"
        f" TIMESTAMP WITH TIME ZONE to {to}, which are compared as text: cast 'id' to"
        f" {to} in the query"
    )


def test_a_link_that_duckdb_cannot_compare_is_refused(
    shop: Path, tmp_path: Path
) -> None:
    """A join by hand would fail on the same value; no line of forge's is quoted."""
    query = _one(
        "q",
        "id",
        "SELECT 100000000000000000000000000000000000000::HUGEINT AS id",
        references={"id": "tenth.t"},
    )
    tenth = _one("tenth", "t", "SELECT 0.1 AS t")
    message = _refusal(shop, tmp_path, shop_config([query, tenth]), QueryTableRefused)
    assert message.startswith(
        "query table 'q': references: 'id' links to 'tenth.t', but they cannot be"
        " compared: Conversion Error: Could not cast value"
    )
    assert "LINE" not in message
