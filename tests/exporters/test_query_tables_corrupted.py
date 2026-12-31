"""Query tables on a bundle that `corrupt` broke, on the small shop.

The queries read the damaged tables. A key that repeats and a link that leads nowhere
are notices, and README and manifest are those of the clean bundle but for the row
counts. A table, a column or a type that is gone leaves out the query tables that need
it, with a notice: the same ones in a full export, in every portion, in a range and in
playback. A value that a query cannot take is refused, and the message says what to
write.

The bundles are real `corrupt` runs; the same bundle without its mark is refused as a
clean one is.
"""

from __future__ import annotations

import json
import re
from functools import partial
from typing import TYPE_CHECKING, Any, Literal

import duckdb
import pytest
from _support.corrupt_runs import copy_record, delete_record, run_corrupt
from _support.notices import RecordingNoticeSink
from _support.shop_world import (
    DAY,
    TAPE_END,
    build_shop_emit,
    export_shop,
    shop_config,
)

from exporters._corrupted_bundles import unmarked_copy
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.compare.engine import compare_datasets
from fabulexa_forge.compare.render import render_comparison_text
from fabulexa_forge.errors import (
    DateRefOutOfRange,
    ExportRuntimeError,
    QueryTableRefused,
    ReadmeOverlayUnknownTable,
)
from fabulexa_forge.exporters.companion.overlay import ReadmeOverlay
from fabulexa_forge.incremental.driver import export_incremental_next, export_window
from fabulexa_forge.incremental.windows import parse_range
from fabulexa_forge.notices import (
    QUERY_TABLE_ENTRY_DROPPED,
    QUERY_TABLE_KEY_DUPLICATE,
    QUERY_TABLE_LEFT_OUT,
    QUERY_TABLE_LINK_BROKEN,
)
from fabulexa_forge.playback.errors import PlaybackError
from fabulexa_forge.playback.refusal import PlaybackRefused
from fabulexa_forge.playback.shaped import open_shaped_playback
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import RunDatabaseError

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from fabulexa_forge.config.models import ExportConfig
    from fabulexa_forge.exporters.query_spec import ExportReport
    from fabulexa_forge.notices import Notice

Format = Literal["csv", "duckdb"]
Told = list[tuple[str, str]]

_WRITTEN = "; the table is written all the same, since the bundle is corrupted"
_LEFT_OUT = "; the table is left out of this corrupted bundle's export"
_DROPPED = "; the entry is dropped, since the bundle is corrupted"


@pytest.fixture(scope="module")
def shop(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_shop_emit(tmp_path_factory.mktemp("shop") / "emit")


@pytest.fixture(scope="module")
def dirty(shop: Path) -> Path:
    """One action twice, and Cy (c003) deleted, whose action and order remain."""
    return run_corrupt(
        shop,
        [
            copy_record("records__action", "a001"),
            delete_record("records__customer", "c003"),
        ],
        shop.parent / "dirty",
        seed=1,
    )


@pytest.fixture(scope="module")
def drifted(shop: Path) -> Path:
    """The customers' region is gone, and the cents of an order are a text."""
    drifts = (
        ("records__customer", {"drop": ["prop__region"]}),
        ("records__order", {"retype_to": {"prop__cents": "VARCHAR"}}),
    )
    return run_corrupt(
        shop,
        [
            {"kind": "schema_drift", "target": {"table": table}, **drift}
            for table, drift in drifts
        ],
        shop.parent / "drifted",
        seed=1,
    )


def _query(name: str, key: str, query: str, **rest: object) -> dict[str, object]:
    return {"name": name, "key": [key], "query": query, **rest}


def _told(notices: Sequence[Notice]) -> Told:
    """The notices of the query tables."""
    return [(n.code, n.message) for n in notices if n.code.startswith("query-table-")]


def _full(bundle: Path, config: ExportConfig, out: Path) -> tuple[ExportReport, Told]:
    sink = RecordingNoticeSink()
    fmt: Format = "duckdb" if out.suffix else "csv"
    report = export_shop(bundle, config, out, fmt, notice_sink=sink)
    return report, _told(sink.notices)


def _portion(
    bundle: Path, config: ExportConfig, out: Path
) -> tuple[ExportReport | None, Told]:
    """One `--next`."""
    sink = RecordingNoticeSink()
    fmt: Format = "duckdb" if out.suffix else "csv"
    with open_emit(bundle) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        report = export_incremental_next(
            emit, config, out, fmt, anchor, sink, None, ()
        ).report
    return report, _told(sink.notices)


def _february(
    bundle: Path, config: ExportConfig, out: Path
) -> tuple[ExportReport, Told]:
    """February as a range."""
    sink = RecordingNoticeSink()
    fmt: Format = "duckdb" if out.suffix else "csv"
    with open_emit(bundle) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        span = parse_range("2024-02-01", "2024-03-01", anchor)
        report = export_window(
            emit, config, out, fmt, anchor, span, None, sink, None, ()
        ).report
    return report, _told(sink.notices)


def _names(report: ExportReport) -> list[str]:
    return [table.name for table in report.tables]


def _rows(out: Path, query: str) -> list[tuple[Any, ...]]:
    with duckdb.connect(str(out), read_only=True) as conn:
        return conn.execute(query).fetchall()


# ---------------------------------------------------------------------------
# The rows
# ---------------------------------------------------------------------------

_SESSION = _query(
    "fact_session",
    "visit",
    """SELECT visit, min(customer_id) AS customer_id,
              count(*) FILTER (WHERE action = 'view') AS views
       FROM fact_action GROUP BY visit""",
    references={"customer_id": "dim_customer.customer_id"},
)
_ACTION = _query(
    "action_wide",
    "action_id",
    "SELECT * FROM fact_action LEFT JOIN dim_customer USING (customer_id)",
    descriptions={"region": "Where the customer lives."},
    references={"visit": "fact_session.visit"},
)
_DIRTY_NOTICES = [
    (
        QUERY_TABLE_KEY_DUPLICATE,
        "query table 'action_wide': key (action_id) does not name one row: 1 value(s)"
        f" repeat, such as ('a001'){_WRITTEN}",
    ),
    (
        QUERY_TABLE_LINK_BROKEN,
        "query table 'fact_session': references: 'customer_id' links to"
        " 'dim_customer.customer_id', but 1 value(s) have no row there, such as"
        f" 'c003'{_WRITTEN}",
    ),
]


@pytest.mark.parametrize("fmt", ["csv", "duckdb"])
def test_the_damage_is_in_the_table_and_not_in_the_readme(
    shop: Path, dirty: Path, tmp_path: Path, fmt: Format
) -> None:
    """The doubled view is counted. Would catch: a README that gives the defect away,
    by a link that is gone or marked as leading nowhere."""
    config = shop_config([_ACTION, _SESSION])
    texts = []
    for name, bundle in (("clean", shop), ("dirty", dirty)):
        where = tmp_path / name
        where.mkdir()
        out = where / ("out" if fmt == "csv" else "out.duckdb")
        report, told = _full(bundle, config, out)
        assert told == ([] if name == "clean" else _DIRTY_NOTICES)
        counts = {table.name: table.row_count for table in report.tables}
        assert counts["action_wide"] == counts["fact_action"]
        assert counts["action_wide"] == (9 if name == "clean" else 10)
        folder = out if fmt == "csv" else where
        (readme,) = folder.glob("*readme.md")
        (manifest,) = folder.glob("*manifest.json")
        entries = json.loads(manifest.read_text(encoding="utf-8"))["tables"]
        texts.append(
            (
                re.sub(r"\| \d+ \|\n", "|\n", readme.read_text(encoding="utf-8")),
                [{**entry, "row_count": None} for entry in entries],
            )
        )
        if fmt == "duckdb":
            views = _rows(out, "SELECT views FROM fact_session WHERE visit = 's01'")
            assert views == [(2 if name == "clean" else 3,)]
    assert texts[0] == texts[1]


def test_portions_end_at_the_full_export(dirty: Path, tmp_path: Path) -> None:
    """Though a key repeats: nothing of a query table is matched by its key."""
    config = shop_config([_ACTION, _SESSION])
    full, drip = tmp_path / "full.duckdb", tmp_path / "drip.duckdb"
    report, _ = _full(dirty, config, full)
    told = [_portion(dirty, config, drip)[1] for _ in range(3)]
    # Cy's action is in the last month.
    assert told == [_DIRTY_NOTICES[:1], _DIRTY_NOTICES[:1], _DIRTY_NOTICES]
    assert _portion(dirty, config, drip)[0] is None
    result = compare_datasets(full, drip, tables=_names(report))
    assert result.equal, render_comparison_text(result)


def test_rows_with_one_key_stand_in_a_fixed_order(dirty: Path, tmp_path: Path) -> None:
    """By the key, then by every other column, whatever order the query leaves them
    in; an order that the query ends in stays."""
    inner = "SELECT visit, action_id, action FROM fact_action ORDER BY action_id DESC"
    config = shop_config(
        [
            _query("by_key", "visit", f"FROM ({inner} LIMIT 100)"),
            _query("by_author", "visit", inner),
        ]
    )
    out = tmp_path / "out.duckdb"
    _, told = _full(dirty, config, out)
    assert [code for code, _ in told] == [QUERY_TABLE_KEY_DUPLICATE] * 2
    rows = _rows(out, "FROM by_key")
    assert rows == sorted(rows)
    actions = [row[1] for row in _rows(out, "FROM by_author")]
    assert actions == sorted(actions, reverse=True)


def test_a_link_that_cannot_be_compared_is_a_notice(
    dirty: Path, tmp_path: Path
) -> None:
    """A damaged number may be too large for the other column's type; the table is as
    good as with any other broken link."""
    big = "SELECT 100000000000000000000000000000000000000::HUGEINT AS id"
    config = shop_config(
        [
            _query("q", "id", big, references={"id": "tenth.t"}),
            _query("tenth", "t", "SELECT 0.1 AS t"),
        ]
    )
    report, ((code, message),) = _full(dirty, config, tmp_path / "out.duckdb")
    assert code == QUERY_TABLE_LINK_BROKEN
    assert "'id' links to 'tenth.t', but they cannot be compared: Conv" in message
    assert message.endswith(_WRITTEN)
    assert _names(report)[-2:] == ["q", "tenth"]


# ---------------------------------------------------------------------------
# The columns
# ---------------------------------------------------------------------------

_LOST = {
    "name": "history",
    "role": "dim",
    "scd": "type1",
    "source": {"grain": "records", "kind": "customer"},
    "key": ["value"],
    "columns": [{"name": "value", "from": "prop__region"}],
}
"""Keyed on the region, so a drifted bundle's export has no such table. The bundle has
one of that name, with such a column: a query must not find that instead."""

_NEEDY: tuple[dict[str, object], ...] = (
    _query("lost_on_top", "n", "SELECT count(*) AS n FROM lost_type"),
    _query("lost_table", "value", "SELECT DISTINCT value FROM history"),
    _query("lost_column", "region", "SELECT DISTINCT\n  region FROM dim_customer"),
    _query("lost_type", "cents", "SELECT sum(cents) AS cents FROM fact_order"),
    _query("lost_key", "region", "SELECT DISTINCT * FROM dim_customer"),
    _query(
        "kept",
        "customer_id",
        "FROM dim_customer",
        descriptions={"region": "Where they live.", "group": "What they are."},
        references={
            "region": "dim_customer.region",
            "customer_name": "dim_customer.customer_name",
            "customer_id": "kept_too.customer_id",
        },
    ),
    _query(
        "kept_too",
        "customer_id",
        "SELECT customer_id, 1 AS one, 'north' AS region FROM kept",
        references={"one": "lost_type.cents", "region": "dim_customer.region"},
    ),
)
_KEPT = ["dim_customer", "fact_order", "fact_return", "fact_action", "dim_date"]
_KEPT += ["kept", "kept_too"]

_HAS = "has no column 'region'; it has customer_id, customer_name, group"
_LEFT_OUT_FOR = {
    "table": "it reads 'history', which this export does not have",
    "on_top": "it reads 'lost_type', which this export does not have",
    "column": 'Binder Error: Referenced column "region" not found in FROM clause',
    "type": "Binder Error: No function matches the given name and argument types"
    " 'sum(VARCHAR)'. You might need to add explicit type casts",
    "key": f"key: the query's result {_HAS}",
}
_DROPPED_FROM = (
    ("kept", f"descriptions: the query's result {_HAS}"),
    ("kept", f"references: the query's result {_HAS}"),
    (
        "kept_too",
        "references: 'one' links to 'lost_type.cents', and this export does not have"
        " 'lost_type'",
    ),
    (
        "kept_too",
        f"references: 'region' links to 'dim_customer.region', and 'dim_customer' {_HAS}",
    ),
)
_DRIFT_NOTICES = sorted(
    [
        (QUERY_TABLE_LEFT_OUT, f"query table 'lost_{name}': {reason}{_LEFT_OUT}")
        for name, reason in _LEFT_OUT_FOR.items()
    ]
    + [
        (QUERY_TABLE_ENTRY_DROPPED, f"query table '{name}': {reason}{_DROPPED}")
        for name, reason in _DROPPED_FROM
    ]
)


def _declared() -> list[dict[str, Any]]:
    """The shop's declared tables, as an author writes them."""
    config = shop_config().model_dump(mode="json", by_alias=True, exclude_none=True)
    tables: list[dict[str, Any]] = config["dimensional"]["tables"]
    return tables


def _needy_config() -> ExportConfig:
    return shop_config(_NEEDY, dimensional={"tables": [*_declared(), _LOST]})


@pytest.mark.parametrize("fmt", ["csv", "duckdb"])
def test_the_same_tables_are_missing_in_every_export(
    drifted: Path, tmp_path: Path, fmt: Format
) -> None:
    """Full, each of three portions, a range: the tables and the notices are the same.
    Would catch: a table that stands in January and is not replaced in February."""
    config = _needy_config()
    full, drip, ranged = (
        tmp_path / (name if fmt == "csv" else f"{name}.duckdb")
        for name in ("full", "drip", "range")
    )
    report, told = _full(drifted, config, full)
    assert _names(report) == _KEPT
    assert sorted(told) == _DRIFT_NOTICES
    kept, kept_too = report.tables[-2:]
    assert kept.author_descriptions == {"group": "What they are."}
    assert kept.references.keys() == {"customer_name", "customer_id"}
    assert not kept_too.references

    for export, out in ((_portion, drip),) * 3 + ((_february, ranged),):
        part, said = export(drifted, config, out)
        assert part is not None
        assert _names(part) == _KEPT
        assert said == told
    if fmt == "duckdb":
        result = compare_datasets(full, drip, tables=_KEPT)
        assert result.equal, render_comparison_text(result)


def test_playback_lists_and_gives_the_same_tables(drifted: Path) -> None:
    """Each ask tells what it is about, and an ask for one table no more than that."""
    sink = RecordingNoticeSink()
    with open_emit(drifted) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        head = open_shaped_playback(emit, _needy_config(), anchor, sink)
        assert [table.name for table in head.tables()] == _KEPT
        assert sorted(_told(sink.notices)) == _DRIFT_NOTICES
        for ask in (
            partial(head.state, 10 * DAY),
            partial(head.window, 10 * DAY, TAPE_END),
        ):
            sink.notices.clear()
            assert [table.name for table in ask()] == _KEPT
            assert sorted(_told(sink.notices)) == _DRIFT_NOTICES
        sink.notices.clear()
        (alone,) = head.state(TAPE_END, ["fact_action"])
        assert alone.table.num_rows == 9
        assert _told(sink.notices) == []
        with pytest.raises(PlaybackError, match="no declared output table: lost_type"):
            head.state(TAPE_END, ["lost_type"])


def test_a_query_that_needs_an_extension_is_left_out(
    drifted: Path, tmp_path: Path
) -> None:
    """Like every mistake that the columns show, in one line without DuckDB's advice
    to install it, and so is a query that reads it."""
    query = "SELECT customer_id, customer_name::INET AS x FROM dim_customer"
    customer = _declared()[0]
    config = shop_config(
        [
            _query("q", "customer_id", query),
            _query("on_top", "customer_id", "SELECT customer_id FROM q"),
        ],
        dimensional={"tables": [customer]},
    )
    report, told = _full(drifted, config, tmp_path / "out")
    assert _names(report) == ["dim_customer", "dim_date"]
    assert told == [
        (
            QUERY_TABLE_LEFT_OUT,
            "query table 'q': the type INET belongs to DuckDB's extension 'inet', and a"
            f" query can use only what DuckDB has built in; keep the value as text{_LEFT_OUT}",
        ),
        (
            QUERY_TABLE_LEFT_OUT,
            "query table 'on_top': it reads 'q', which this export does not have"
            f"{_LEFT_OUT}",
        ),
    ]


def test_without_the_mark_each_is_refused(drifted: Path, tmp_path: Path) -> None:
    """The mark alone makes the difference. Would catch: a clean bundle whose
    misspelt query is left out with a line that nobody reads. The declared tables are
    as an author would write them for a bundle without regions."""
    bundle = _unmarked(drifted)
    customer, *facts = _declared()
    customer["columns"] = [c for c in customer["columns"] if c["name"] != "region"]
    by_name = {str(query["name"]): query for query in _NEEDY}
    for name in ("lost_column", "lost_type", "lost_key", "kept"):
        query = {**by_name[name]}
        if name == "kept":
            query["references"] = {"region": "dim_customer.region"}
        config = shop_config([query], dimensional={"tables": [customer, *facts]})
        with pytest.raises(QueryTableRefused, match=f"^query table '{name}': "):
            export_shop(bundle, config, tmp_path / name, "csv")


def test_a_note_for_a_table_left_out_is_refused_as_for_a_declared_one(
    drifted: Path, tmp_path: Path
) -> None:
    for name in ("history", "lost_type"):
        slot = ReadmeOverlay(overview=None, table_notes={name: "Start here."})
        with pytest.raises(ReadmeOverlayUnknownTable, match=f"'table: {name}'"):
            export_shop(drifted, _needy_config(), tmp_path / name, "csv", slot)
    assert list(tmp_path.iterdir()) == []


def test_only_a_query_that_is_there_holds_a_table_to_the_calendar(
    drifted: Path, tmp_path: Path
) -> None:
    """In February's range, January's orders lie outside the calendar. A query that
    joins them to it is refused, on a corrupted bundle too; one that is left out loses
    no row, so the range is exported."""
    joined = "SELECT order_id, {} FROM fact_order JOIN dim_date USING (date_key)"
    calendar = {"from": "2024-02-01", "to": "2024-12-31"}
    there, gone = (
        shop_config(
            [_query("q", "order_id", joined.format(column))], date_dimension=calendar
        )
        for column in ("month_name", "abs(cents) AS cents")
    )
    with pytest.raises(DateRefOutOfRange, match="query table 'q' reads all its rows"):
        _february(drifted, there, tmp_path / "there")
    report, _ = _february(drifted, gone, tmp_path / "gone")
    assert "q" not in _names(report)


# ---------------------------------------------------------------------------
# A value
# ---------------------------------------------------------------------------

_HINT = (
    "\nThis bundle is corrupted: TRY(…) directly around the cast or function that fails"
    " on a damaged value makes it a missing one, as in sum(TRY(CAST(x AS BIGINT)))"
)


@pytest.mark.parametrize(
    "value",
    [
        "CAST(visit AS INTEGER)",
        "json_extract_string(visit, '$.a')",
        "strptime(visit, '%Y')",
    ],
)
def test_a_damaged_value_is_refused_and_try_lets_it_pass(
    dirty: Path, tmp_path: Path, value: str
) -> None:
    """In a portion and an ask as well, and nothing of it is written. Would catch:
    advice that does not help, as `TRY_CAST` for a text that is no JSON."""
    base = "SELECT DISTINCT action_id, {} AS n FROM fact_action"
    bare = shop_config([_query("q", "action_id", base.format(value))])
    exports: tuple[Callable[..., object], ...] = (_full, _portion, _february)
    for export in exports:
        with pytest.raises(QueryTableRefused, match="^query table 'q': ") as error:
            export(dirty, bare, tmp_path / "out")
        assert str(error.value).endswith(_HINT)
        assert list(tmp_path.iterdir()) == []
    with open_emit(dirty) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        head = open_shaped_playback(emit, bare, anchor, RecordingNoticeSink())
        with pytest.raises(PlaybackRefused, match=r"TRY\(…\)"):
            head.state(TAPE_END)

    tried = shop_config([_query("q", "action_id", base.format(f"TRY({value})"))])
    out = tmp_path / "tried.duckdb"
    _full(dirty, tried, out)
    assert _rows(out, "SELECT count(*), count(n) FROM q") == [(9, 0)]


def test_a_clean_bundles_refusal_says_nothing_of_try(
    shop: Path, tmp_path: Path
) -> None:
    """There the value is as it was made, and the query is what has to change."""
    query = _query("q", "n", "SELECT CAST(visit AS INTEGER) AS n FROM fact_action")
    with pytest.raises(QueryTableRefused) as error:
        export_shop(shop, shop_config([query]), tmp_path / "out", "csv")
    assert "TRY(" not in str(error.value)


@pytest.mark.parametrize("marked", [True, False])
def test_a_subquery_over_a_doubled_row_is_told_to_join(
    shop: Path, dirty: Path, tmp_path: Path, marked: bool
) -> None:
    """No value is damaged, and DuckDB takes no TRY around a subquery: with that advice
    the table would be left out. The JOIN gives the doubled row twice."""
    one = "SELECT a.visit FROM fact_action a WHERE a.action_id = o.action_id"
    asked = f"SELECT DISTINCT action_id, ({one}) AS visit FROM fact_action o"
    config = shop_config([_query("q", "action_id", asked)])
    assert _full(shop, config, tmp_path / "clean.duckdb")[1] == []
    bundle = dirty if marked else _unmarked(dirty)
    with pytest.raises(QueryTableRefused) as error:
        _full(bundle, config, tmp_path / "out.duckdb")
    assert str(error.value) == (
        "query table 'q': Invalid Input Error: More than one row returned by a subquery"
        " used as an expression - scalar subqueries can only return a single row."
        "\nRead them with a JOIN instead of the subquery: it takes every row it finds"
    )
    joined = (
        "SELECT o.action_id, a.visit FROM fact_action o"
        " JOIN (SELECT DISTINCT action_id, visit FROM fact_action) a USING (action_id)"
    )
    if marked:
        _, told = _full(
            bundle,
            shop_config([_query("q", "action_id", joined)]),
            tmp_path / "joined.duckdb",
        )
        assert [code for code, _ in told] == [QUERY_TABLE_KEY_DUPLICATE]


def _unmarked(bundle: Path) -> Path:
    """The bundle without its mark, made once."""
    copy = bundle.with_name(f"{bundle.name}-unmarked")
    return copy if copy.exists() else unmarked_copy(bundle)


# ---------------------------------------------------------------------------
# A value in a declared column
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("marked", [True, False])
@pytest.mark.parametrize("use", ["read", "linked"])
def test_a_damaged_declared_date_is_its_own_tables_failure(
    shop: Path,
    tmp_path: Path,
    use: str,
    marked: bool,
) -> None:
    """One customer's name is no date any more. Would catch: a query table that is
    blamed for it, advice on a query that is right, and a sound link called broken by an
    ask that then succeeds."""
    names = [
        {
            "kind": "mutate_cells",
            "target": {
                "table": "records__customer",
                "where": {"record_id": record_id},
                "columns": ["prop__name"],
            },
            "amount": {"count": 1},
            "mutation": {"kind": "sentinel", "value": value},
        }
        for record_id, value in (
            ("c001", "2001-02-03"),
            ("c002", "31/31/19"),
            ("c003", "2001-02-03"),
        )
    ]
    bundle = run_corrupt(shop, names, tmp_path / "bundle", seed=1)
    if not marked:
        bundle = unmarked_copy(bundle)
    customer, *facts = _declared()
    parsed = {"date_parse": {"from": "prop__name", "format": "%Y-%m-%d"}}
    customer["columns"].append({"name": "born", "derived": parsed})
    query = (
        _query("q", "n", "SELECT count(*) AS n FROM dim_customer")
        if use == "read"
        else _query(
            "q",
            "customer_id",
            "SELECT DISTINCT customer_id FROM fact_order",
            references={"customer_id": "dim_customer.customer_id"},
        )
    )
    tables = {"tables": [customer, *facts]}
    plain, config = (
        shop_config(queries, dimensional=tables) for queries in ([], [query])
    )
    said = (
        "Invalid Input Error: date_parse on 'dim_customer.prop__name': value '31/31/19'"
        " does not match format '%Y-%m-%d'"
    )
    (tmp_path / "plain").mkdir()
    before = set(tmp_path.iterdir())
    for name in ("out", "out.duckdb"):
        out = tmp_path / name
        with pytest.raises(ExportRuntimeError) as without:
            _full(bundle, plain, tmp_path / "plain" / name)
        assert str(without.value).endswith(said)
        for export in (_full, _february):
            with pytest.raises(RunDatabaseError) as error:
                export(bundle, config, out)
            assert str(error.value) == f"table 'dim_customer': query failed: {said}"
    assert set(tmp_path.iterdir()) == before

    sink = RecordingNoticeSink()
    with open_emit(bundle) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        head = open_shaped_playback(emit, config, anchor, sink)
        # Ben, whose name it is, arrives on day 10.
        assert [table.name for table in head.state(9 * DAY, ["q"])] == ["q"]
        for ask in (
            partial(head.state, TAPE_END, ["q"]),
            partial(head.window, 0, TAPE_END, ["q"]),
        ):
            with pytest.raises(PlaybackRefused) as refused:
                ask()
            assert str(refused.value) == f"table 'dim_customer': query failed: {said}"
        # A table that needs it not is given.
        assert head.state(TAPE_END, ["fact_order"])[0].table.num_rows == 4
    assert _told(sink.notices) == []
