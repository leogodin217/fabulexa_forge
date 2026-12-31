"""Query tables in monthly portions and in a range, on the small shop.

The check never asks forge what a query should give. For each moment it exports the
bundle cut off there, without the query tables, and runs the author's query on those
tables by hand, as a learner would; the query table of the portion or range that ends
there must hold the same rows. One of the queries loses rows on the way: the carts
left open in the last seven days.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import duckdb
import pytest
from _support.notices import discard_notice_sink
from _support.shop_world import (
    DAY,
    TAPE_END,
    build_shop_emit,
    export_shop,
    shop_config,
)
from _support.slice_emit import slice_emit

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.compare.engine import compare_datasets
from fabulexa_forge.compare.render import render_comparison_text
from fabulexa_forge.errors import DateRefOutOfRange, QueryTableRefused
from fabulexa_forge.exporters.supplements import load_supplements
from fabulexa_forge.incremental.driver import export_incremental_next, export_window
from fabulexa_forge.incremental.windows import parse_range
from fabulexa_forge.reader import staging
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fabulexa_forge.config.models import ExportConfig
    from fabulexa_forge.exporters.query_spec import ExportReport

Format = Literal["csv", "duckdb"]
Rows = list[tuple[object, ...]]

_MONTH_ENDS = (31 * DAY, 60 * DAY, TAPE_END + 1)
_MONTHS = ("2024-01", "2024-02", "2024-03")

_QUERIES: tuple[dict[str, object], ...] = (
    {
        "name": "visits_per_month",
        "key": ["month"],
        "query": """
            SELECT date_trunc('month', started_at)::DATE AS month, count(*) AS visits
            FROM fact_session GROUP BY month
        """,
    },
    {
        "name": "fact_session",
        "key": ["visit"],
        "references": {"customer_id": "dim_customer.customer_id"},
        "query": """
            SELECT visit, min(customer_id) AS customer_id, min(occurred_at) AS started_at,
                   count(*) FILTER (WHERE action = 'view') AS views,
                   count(*) FILTER (WHERE action = 'purchase') AS lines_bought
            FROM fact_action GROUP BY visit
        """,
    },
    {
        "name": "open_cart",
        "key": ["visit"],
        "query": """
            SELECT visit, max(occurred_at) AS last_seen FROM fact_action GROUP BY visit
            HAVING bool_or(action = 'cart') AND NOT bool_or(action = 'purchase')
               AND last_seen > (SELECT max(occurred_at) FROM fact_action) - INTERVAL 7 DAY
        """,
    },
    {
        "name": "order_wide",
        "key": ["order_id"],
        "query": """
            SELECT o.*, c.* EXCLUDE (customer_id)
            FROM fact_order o JOIN dim_customer c USING (customer_id)
        """,
    },
    {
        "name": "customer_did",
        "key": ["customer_id", "action"],
        "query": "SELECT DISTINCT customer_id, action FROM fact_action",
    },
    {
        "name": "last_action",
        "key": ["customer_id"],
        "query": """
            SELECT customer_id, action, occurred_at FROM fact_action
            QUALIFY row_number() OVER (PARTITION BY customer_id ORDER BY occurred_at DESC)
                    = 1
        """,
    },
    {
        "name": "last_visit",
        "key": ["customer_id"],
        "query": """
            SELECT DISTINCT ON (customer_id) customer_id, visit
            FROM fact_action ORDER BY customer_id, occurred_at DESC
        """,
    },
    {
        "name": "taken",
        "key": ["cents"],
        "query": "SELECT CAST(sum(cents) AS BIGINT) AS cents FROM fact_order",
    },
)


@pytest.fixture(scope="module")
def shop(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_shop_emit(tmp_path_factory.mktemp("shop") / "emit")


@pytest.fixture(scope="module")
def by_hand(
    shop: Path, tmp_path_factory: pytest.TempPathFactory
) -> dict[int, dict[str, Rows]]:
    """By month end, what each query gives on the plain export of the bundle cut off
    there."""
    answers: dict[int, dict[str, Rows]] = {}
    for end in _MONTH_ENDS:
        base = tmp_path_factory.mktemp("cut")
        cut = slice_emit(shop, base / "emit", end - 1)
        export_shop(cut, shop_config(), base / "plain.duckdb", "duckdb")
        answers[end] = {}
        with duckdb.connect(str(base / "plain.duckdb")) as conn:
            for query in (_QUERIES[1], _QUERIES[0], *_QUERIES[2:]):
                name = str(query["name"])
                conn.execute(f"CREATE TABLE {name} AS ({query['query']})")
                found = conn.execute(f"FROM {name} ORDER BY ALL").fetchall()
                answers[end][name] = found
    return answers


def _next(
    emit_dir: Path, config: ExportConfig, out: Path, fmt: Format
) -> ExportReport | None:
    """One `--next`: the portion's report, or None when there is no more."""
    with open_emit(emit_dir) as emit:
        return export_incremental_next(
            emit,
            config,
            out,
            fmt,
            resolve_effective_anchor(emit.sidecar.runtime(), None, None, None),
            discard_notice_sink,
            None,
            load_supplements(config, Path()),
        ).report


def _range(
    emit_dir: Path, config: ExportConfig, out: Path, fmt: Format, start: str, end: str
) -> ExportReport:
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        return export_window(
            emit,
            config,
            out,
            fmt,
            anchor,
            parse_range(start, end, anchor),
            None,
            discard_notice_sink,
            None,
            load_supplements(config, Path()),
        ).report


def _tables(where: Path, names: Sequence[str]) -> dict[str, Rows]:
    """Each table's rows of a DuckDB file or a folder of CSV files."""
    with duckdb.connect() as conn:
        if where.suffix == ".duckdb":
            conn.execute(f"ATTACH '{where}' AS o (READ_ONLY)")
            sources = {name: f'o."{name}"' for name in names}
        else:
            sources = {
                name: f"read_csv('{where / name}.csv', header = true,"
                " allow_quoted_nulls = false)"
                for name in names
            }
        return {
            name: conn.execute(f"FROM {source} ORDER BY ALL").fetchall()
            for name, source in sources.items()
        }


def _names(queries: Sequence[dict[str, object]] = _QUERIES) -> list[str]:
    return [str(query["name"]) for query in queries]


def _out(tmp_path: Path, fmt: Format, name: str = "out") -> Path:
    return tmp_path / (name if fmt == "csv" else f"{name}.duckdb")


@pytest.mark.parametrize("fmt", ["csv", "duckdb"])
def test_each_portion_holds_the_query_over_the_whole_tables(
    shop: Path, by_hand: dict[int, dict[str, Rows]], tmp_path: Path, fmt: Format
) -> None:
    """After every portion, not only at the end; a DuckDB table is replaced, and each
    CSV folder has the whole table. The last portion is the full export."""
    config, out = shop_config(_QUERIES), _out(tmp_path, fmt)
    for month, end in zip(_MONTHS, _MONTH_ENDS, strict=True):
        report = _next(shop, config, out, fmt)
        assert report is not None
        modes = {t.name: t.write_mode for t in report.tables}
        assert all(modes[name] == "replace" for name in _names())
        where = out if fmt == "duckdb" else next(out.glob(f"*{month}*"))
        assert _tables(where, _names()) == by_hand[end], month
    assert _next(shop, config, out, fmt) is None

    full = _out(tmp_path, "duckdb", "full")
    export_shop(shop, config, full, "duckdb")
    result = compare_datasets(full, out if fmt == "duckdb" else where, tables=_names())
    assert result.equal, render_comparison_text(result)


def test_a_portion_and_a_range_need_no_second_moment_held(
    shop: Path,
    by_hand: dict[int, dict[str, Rows]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both read the tape at their end and at their start. Would catch: a query table
    that is checked over tables of the moment which was let go last."""
    monkeypatch.setattr(staging, "_HELD_HORIZONS", 1)
    config, out = shop_config(_QUERIES), _out(tmp_path, "duckdb")
    for end in _MONTH_ENDS:
        assert _next(shop, config, out, "duckdb") is not None
        assert _tables(out, _names()) == by_hand[end]
    february = _out(tmp_path, "duckdb", "february")
    _range(shop, config, february, "duckdb", "2024-02-01", "2024-03-01")
    assert _tables(february, _names()) == by_hand[60 * DAY]


def test_portions_are_written_while_a_notebook_holds_the_warehouse_open(
    shop: Path, by_hand: dict[int, dict[str, Rows]], tmp_path: Path
) -> None:
    """Under DuckDB's defaults, which are not forge's: it lets a query load extensions.
    Would catch: a setting of forge's that keeps the file from being opened twice."""
    config, out = shop_config(_QUERIES), _out(tmp_path, "duckdb")
    assert _next(shop, config, out, "duckdb") is not None
    setting = (
        "SELECT current_setting('threads'), current_setting('search_path'),"
        " current_setting('autoload_known_extensions')"
    )
    with duckdb.connect(str(out)) as notebook:
        before = notebook.execute(setting).fetchall()
        for end in _MONTH_ENDS[1:]:
            assert _next(shop, config, out, "duckdb") is not None
            for name, rows in by_hand[end].items():
                seen = notebook.execute(f"FROM {name} ORDER BY ALL").fetchall()
                assert seen == rows
        assert notebook.execute(setting).fetchall() == before


def test_the_shops_queries_lose_rows_on_the_way(
    by_hand: dict[int, dict[str, Rows]],
) -> None:
    """So the test above would fail on a table that is only added to."""
    left_open = [[row[0] for row in by_hand[end]["open_cart"]] for end in _MONTH_ENDS]
    assert left_open == [["s02"], [], ["s04"]]


@pytest.mark.parametrize("fmt", ["csv", "duckdb"])
def test_a_range_holds_the_query_over_all_rows_so_far(
    shop: Path, by_hand: dict[int, dict[str, Rows]], tmp_path: Path, fmt: Format
) -> None:
    """The file has only February's orders and actions; the query tables have
    January's as well."""
    out = _out(tmp_path, fmt)
    _range(shop, shop_config(_QUERIES), out, fmt, "2024-02-01", "2024-03-01")
    assert _tables(out, _names()) == by_hand[60 * DAY]
    delivered = _tables(out, ["fact_action", "fact_order"])
    assert (len(delivered["fact_action"]), len(delivered["fact_order"])) == (2, 2)
    assert len(_tables(out, ["fact_session"])["fact_session"]) == 3


@pytest.mark.parametrize("fmt", ["csv", "duckdb"])
def test_an_empty_period_has_the_tables_with_their_types(
    shop: Path, tmp_path: Path, fmt: Format
) -> None:
    """No rows, but for a sum over nothing, which is one row and missing."""
    config = shop_config(_QUERIES)
    full = export_shop(shop, config, _out(tmp_path, fmt, "full"), fmt)
    out = _out(tmp_path, fmt)
    report = _range(shop, config, out, fmt, "2023-12-01", "2023-12-31")
    assert [t.columns for t in report.tables] == [t.columns for t in full.tables]
    if fmt == "duckdb":
        empty = {name: [] for name in _names()} | {"taken": [(None,)]}
        assert _tables(out, _names()) == empty
    else:
        assert (out / "fact_session.csv").read_text().count("\n") == 1
        # One column, so a missing value is an empty line.
        assert (out / "taken.csv").read_text() == "cents\n\n"


@pytest.mark.parametrize("fmt", ["csv", "duckdb"])
def test_a_portion_that_fails_leaves_the_earlier_ones_standing(
    shop: Path, tmp_path: Path, fmt: Format
) -> None:
    """A share fails in the first month that divides by nothing. January stands with
    its cursor, and the same portion is refused again."""
    share = {
        "name": "share",
        "key": ["share"],
        "query": """
            SELECT CAST(count(*) FILTER (WHERE action = 'purchase')
                        / count(*) FILTER (WHERE action = 'cart'
                                             AND occurred_at >= last_month)
                        AS DECIMAL(5, 2)) AS share
            FROM fact_action, (SELECT date_trunc('month', max(occurred_at))
                               AS last_month FROM fact_action)
        """,
    }
    config, out = shop_config([share]), _out(tmp_path, fmt)

    def everything() -> dict[str, object]:
        files = {
            str(path.relative_to(tmp_path)): path.read_bytes()
            for path in tmp_path.rglob("*")
            if path.is_file() and path.suffix != ".duckdb"
        }
        if fmt == "csv":
            return dict(files)
        names = ["share", "fact_order", "_export_meta", "_export_windows"]
        return {**files, **_tables(out, names)}

    _next(shop, config, out, fmt)
    january = everything()
    for _ in range(2):
        with pytest.raises(QueryTableRefused, match="^query table 'share': Conversion"):
            _next(shop, config, out, fmt)
        assert everything() == january


# ---------------------------------------------------------------------------
# Links as time passes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", ["csv", "duckdb"])
def test_a_link_into_a_dimension_that_still_grows(
    shop: Path, tmp_path: Path, fmt: Format
) -> None:
    """A supplement's rows are there from the first day, Cy only from February: the
    full export passes, the first portion is refused and writes nothing."""
    note = {
        "name": "note",
        "columns": {"customer": "VARCHAR"},
        "rows": [{"customer": "c001"}, {"customer": "c003"}],
    }
    query = {
        "name": "noted",
        "key": ["customer"],
        "query": "SELECT customer FROM note",
        "references": {"customer": "dim_customer.customer_id"},
    }
    config = shop_config([query], supplements=[note])
    export_shop(shop, config, _out(tmp_path, fmt, "full"), fmt)
    out = _out(tmp_path, fmt)
    with pytest.raises(QueryTableRefused, match=r"1 value\(s\) have no row.*'c003'"):
        _next(shop, config, out, fmt)
    assert not out.exists() or list(out.iterdir()) == []


_ORDER_DAY: dict[str, object] = {
    "name": "order_day",
    "key": ["order_id"],
    "query": "SELECT order_id, month FROM fact_order JOIN dim_date USING (date_key)",
}


@pytest.mark.parametrize("fmt", ["csv", "duckdb"])
def test_a_range_is_refused_whose_query_would_lose_rows_to_the_calendar(
    shop: Path, tmp_path: Path, fmt: Format
) -> None:
    """The calendar covers every order of February, and the query reads January's two
    as well: the join would leave them out without a word. Without the query the range
    is written; so it is where the query only links to the orders, and where it reads
    them all and not the calendar, for then it loses none."""
    calendar = {"from": "2024-02-01", "to": "2024-12-31"}
    february = ("2024-02-01", "2024-03-01")
    config = shop_config([_ORDER_DAY], date_dimension=calendar)
    with pytest.raises(DateRefOutOfRange) as refused:
        _range(shop, config, _out(tmp_path, fmt), fmt, *february)
    assert str(refused.value) == (
        "table 'fact_order' column 'date_key': date key 20240106 lies outside"
        " date_dimension 2024-02-01..2024-12-31; query table 'order_day' reads all its"
        " rows and the calendar, so the range has to cover them"
    )
    assert list(tmp_path.iterdir()) == []

    returned = {
        "name": "returned",
        "key": ["order_id"],
        "query": "SELECT 'o001' AS order_id FROM fact_return",
        "references": {"order_id": "fact_order.order_id"},
    }
    spent = {
        "name": "spent",
        "key": ["customer_id"],
        "query": "SELECT customer_id, CAST(sum(cents) AS BIGINT) AS cents"
        " FROM fact_order GROUP BY customer_id",
    }
    for queries in ([], [returned], [returned, spent]):
        out = _out(tmp_path, fmt, f"with_{len(queries)}")
        config = shop_config(queries, date_dimension=calendar)
        _range(shop, config, out, fmt, *february)
        assert len(_tables(out, ["fact_order"])["fact_order"]) == 2
    totals = [("c001", 1500), ("c002", 2000), ("c003", 700)]
    assert _tables(out, ["spent"]) == {"spent": totals}


def test_a_portion_whose_query_would_lose_rows_is_not_written(
    shop: Path, tmp_path: Path
) -> None:
    """The calendar ends with January: that portion stands, February's is refused."""
    calendar = {"from": "2024-01-01", "to": "2024-01-31"}
    config = shop_config([_ORDER_DAY], date_dimension=calendar)
    out = _out(tmp_path, "duckdb")
    _next(shop, config, out, "duckdb")
    with pytest.raises(DateRefOutOfRange, match="'fact_order' .* 'order_day' reads"):
        _next(shop, config, out, "duckdb")
    orders = [("o001", 1), ("o002", 1)]
    assert _tables(out, ["order_day"]) == {"order_day": orders}


def test_a_link_into_a_table_that_a_range_delivers_in_part(
    shop: Path, tmp_path: Path
) -> None:
    """Counted against the whole table, where every value has its row, and marked for
    whoever has only the period's."""
    query = {
        "name": "first_order",
        "key": ["customer_id"],
        "query": "SELECT customer_id, min(order_id) AS order_id FROM fact_order"
        " GROUP BY ALL",
        "references": {
            "order_id": "fact_order.order_id",
            "customer_id": "dim_customer.customer_id",
        },
    }
    config = shop_config([query])
    report = _range(shop, config, tmp_path / "out", "csv", "2024-02-01", "2024-03-01")
    links = report.tables[-1].references
    assert {column: entry.partial for column, (entry,) in links.items()} == {
        "order_id": True,
        "customer_id": False,
    }


# ---------------------------------------------------------------------------
# Every column can be described
# ---------------------------------------------------------------------------

_DESCRIBED = {
    "order_id": "The order.",
    "customer_id": "Who ordered.",
    "amount": "What it came to, in cents.",
    "ordered_at": "When it was placed.",
    "date_key": "Its day in the calendar.",
    "customer_name": "The name on the account.",
    "region": "Where they live.",
    "group": "How they buy.",
    "euros": "The same in euros.",
}
_DESCRIBED_WIDE = {
    "name": "order_wide",
    "description": "One row per order, with who ordered.",
    "key": ["order_id"],
    "references": {
        "customer_id": "dim_customer.customer_id",
        "date_key": "dim_date.date_key",
    },
    "descriptions": _DESCRIBED,
    "query": """
        SELECT o.* RENAME (cents AS amount), c.* EXCLUDE (customer_id),
               round(o.cents / 100, 2) AS euros
        FROM fact_order o JOIN dim_customer c USING (customer_id)
    """,
}


@pytest.mark.parametrize("fmt", ["csv", "duckdb"])
@pytest.mark.parametrize("kind", ["full", "portion", "range"])
def test_the_author_can_describe_every_column(
    shop: Path, tmp_path: Path, fmt: Format, kind: str
) -> None:
    """Copied, renamed, calculated, in the key, in a link, and one that SQL wants in
    quotes: each text stands at its column, in README and manifest."""
    config, out = shop_config([_DESCRIBED_WIDE]), _out(tmp_path, fmt)
    if kind == "full":
        export_shop(shop, config, out, fmt)
    elif kind == "portion":
        _next(shop, config, out, fmt)
    else:
        _range(shop, config, out, fmt, "2024-02-01", "2024-03-01")
    where = out if fmt == "csv" else tmp_path
    (readme,) = where.glob("*readme.md")
    (manifest,) = where.glob("*manifest.json")

    section = readme.read_text(encoding="utf-8").partition("\n### order_wide\n")[2]
    lines = [line for line in section.splitlines() if line.startswith("- `")]
    assert [line.partition("`: ")[0].split("`")[1] for line in lines] == [*_DESCRIBED]
    for line, text in zip(lines, _DESCRIBED.values(), strict=True):
        assert line.endswith(f": {text}")
    assert "One row per order, with who ordered." in section

    tables = json.loads(manifest.read_text(encoding="utf-8"))["tables"]
    (entry,) = [table for table in tables if table["name"] == "order_wide"]
    assert entry["query"]["tables"] == ["fact_order", "dim_customer"]
    described = {column["name"]: column["description"] for column in entry["columns"]}
    assert described == _DESCRIBED
