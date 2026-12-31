"""Query tables on a shaped-playback head: at every moment one is its query over the
other tables of the same answer.

The oracle runs each query by hand, in a database that holds nothing but the answer's
own tables; a second one is the full export of the bundle a producer would have
written at that moment (`_support.slice_emit`), and of the whole one. Both on the
small shop (`_support.shop_world`), where rows leave as well as arrive, and on the
recipe.

Then what is playback's own: the list of tables at open, and every mistake that the
columns show refused there without reading data; an ask whose answer does not depend
on what else is asked, before or beside it; a refusal that harms no later ask.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any

import duckdb
import pytest
from _support.corrupted_marker import mark_bundle
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.shop_world import DAY, TAPE_END, build_shop_emit, export_shop, shop_config
from _support.slice_emit import slice_emit
from recipes._recipe_fixture import build_recipe_emit

from exporters.dimensional.test_journey_grain import (
    _config,
    _journey_table,
    write_journey_world,
)
from exporters.test_query_tables import _ALL, _FROM_COLUMNS, _SESSION
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.loader import load_export_config
from fabulexa_forge.config.models import ColumnDecl, ExportConfig
from fabulexa_forge.errors import DateRefOutOfRange, ExportError, QueryTableRefused
from fabulexa_forge.exporters import date_dimension, query_tables
from fabulexa_forge.exporters.dimensional import engine, warehouse
from fabulexa_forge.notices import COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE
from fabulexa_forge.playback.refusal import PlaybackRefused
from fabulexa_forge.playback.shaped import open_shaped_playback
from fabulexa_forge.reader import staging
from fabulexa_forge.reader.carriage import carry_query
from fabulexa_forge.reader.emit import Emit, open_emit

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    import pyarrow as pa

    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.playback.shaped import ShapedPlayback, ShapedTable
    from fabulexa_forge.reader.staging import StagedRelation

_RECIPE = Path(__file__).parents[2] / "examples/recipes/query-tables/config.yaml"

# Its rows leave: s02 is one at the end of January and none a week later.
_OPEN_CART = {
    "name": "open_cart",
    "key": ["visit"],
    "query": """
        SELECT visit, max(occurred_at) AS last_at FROM fact_action
        GROUP BY visit
        HAVING bool_or(action = 'cart') AND NOT bool_or(action = 'purchase')
           AND max(occurred_at) > (SELECT max(occurred_at) - INTERVAL 7 DAY
                                   FROM fact_action)
    """,
}
_EVERY = (*_ALL, _OPEN_CART)
_MOMENTS = (0, 6 * DAY, 31 * DAY - 1, 40 * DAY, TAPE_END)


@pytest.fixture(scope="module")
def shop(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_shop_emit(tmp_path_factory.mktemp("shop") / "emit")


@pytest.fixture
def emit(shop: Path) -> Iterator[Emit]:
    with open_emit(shop) as opened:
        yield opened


def _head(
    emit: Emit, config: ExportConfig, sink: NoticeSink = discard_notice_sink
) -> ShapedPlayback:
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    return open_shaped_playback(emit, config, anchor, sink)


def _tables(answer: Sequence[ShapedTable]) -> dict[str, pa.Table]:
    return {table.name: table.table for table in answer}


def _by_hand(answer: dict[str, pa.Table], config: ExportConfig) -> dict[str, pa.Table]:
    """Each query table as its query gives it over the answer's other tables, in the
    order of the answer's own rows."""
    texts = config.query_texts()
    made: dict[str, pa.Table] = {}
    with duckdb.connect(config={"threads": 1}) as conn:
        for name, table in answer.items():
            if name not in texts:
                conn.register("_arrow", table)
                conn.execute(f'CREATE TABLE "{name}" AS FROM _arrow')
        keys = {decl.name: decl.key for decl in config.query_tables or []}
        for name, text in texts.items():
            order = "" if text.ordered else f" ORDER BY {', '.join(keys[name])}"
            conn.execute(f'CREATE TABLE "{name}" AS FROM (\n{text.select}){order}')
            made[name] = carry_query(conn, f'FROM "{name}"', ()).data
    return made


def _journey(bundle: Path) -> ExportConfig:
    """Write the journey world into `bundle`; its warehouse is a fact of two parts, a
    query table over it, and a fact that no query reads."""
    bundle.mkdir()
    write_journey_world(bundle)
    run = {
        "name": "longest",
        "key": ["lifecycle", "state"],
        "query": "SELECT lifecycle, state, max(left_sim_time - entered_sim_time) AS stayed"
        " FROM fact_journey GROUP BY ALL",
    }
    decision = {
        "name": "fact_decision",
        "role": "fact",
        "source": {"grain": "records", "kind": "engine__decision"},
        "key": ["decision_id"],
        "columns": [{"name": "decision_id", "from": "record_id"}],
    }
    return ExportConfig.model_validate(
        {**_config(_journey_table(), decision), "query_tables": [run]}
    )


def _exported(path: Path, names: Sequence[str]) -> dict[str, pa.Table]:
    with duckdb.connect(str(path), read_only=True) as conn:
        return {name: carry_query(conn, f'FROM "{name}"', ()).data for name in names}


# ---------------------------------------------------------------------------
# What a moment holds
# ---------------------------------------------------------------------------


def test_the_list_ends_in_the_query_tables(emit: Emit) -> None:
    """After the supplements, in the config's order, each delivered whole."""
    note = {"name": "note", "columns": {"id": "BIGINT"}, "rows": [{"id": 1}]}
    head = _head(emit, shop_config(_EVERY, supplements=[note]))
    declared = [(table.name, table.window_delivery) for table in head.tables()]
    assert declared[4:] == [
        ("dim_date", "snapshot"),
        ("note", "snapshot"),
        *((str(query["name"]), "snapshot") for query in _EVERY),
    ]


def test_each_moment_is_the_query_over_its_own_answer(emit: Emit) -> None:
    config = shop_config(_EVERY)
    head = _head(emit, config)
    names = [table.name for table in head.tables()]
    open_carts = []
    for at in _MOMENTS:
        answer = head.state(at)
        assert [table.name for table in answer] == names
        assert {table.delivery for table in answer} == {"snapshot"}
        tables = _tables(answer)
        by_hand = _by_hand(tables, config)
        assert by_hand.keys() == {query["name"] for query in _EVERY}
        for name, expected in by_hand.items():
            assert tables[name].equals(expected), (at, name)
        open_carts.append(tables["open_cart"].column("visit").to_pylist())
    assert open_carts == [[], [], ["s02"], [], ["s04"]]


@pytest.mark.parametrize("at", _MOMENTS)
def test_a_moment_equals_the_full_export_of_that_day(
    shop: Path, tmp_path: Path, at: int
) -> None:
    """Of the bundle as it would have been written then; the last one is the bundle."""
    config = shop_config(_EVERY)
    sliced = slice_emit(shop, tmp_path / "sliced", at)
    export_shop(sliced, config, tmp_path / "out.duckdb", "duckdb")
    with open_emit(shop) as emit:
        tables = _tables(_head(emit, config).state(at))
    exported = _exported(tmp_path / "out.duckdb", list(tables))
    for name in config.query_texts():
        assert tables[name].equals(exported[name]), name


def test_a_window_gives_the_table_whole_as_its_end_leaves_it(emit: Emit) -> None:
    """The declared fact holds the window's own rows only; the query saw them all."""
    head = _head(emit, shop_config(_EVERY))
    for start, end in (
        (0, 0),
        (0, 31 * DAY),
        (31 * DAY, 45 * DAY),
        (62 * DAY, DAY * 64),
    ):
        window = {table.name: table for table in head.window(start, end)}
        state = _tables(head.state(max(0, end - 1)))
        for query in _EVERY:
            name = str(query["name"])
            assert window[name].delivery == "snapshot"
            if end:
                assert window[name].table.equals(state[name]), (start, name)
            else:
                assert window[name].table.num_rows == 0
                assert window[name].table.schema.equals(state[name].schema)
    assert window["fact_action"].table.num_rows == 1
    assert window["fact_session"].table.num_rows == 4


def test_the_recipe_plays(tmp_path: Path) -> None:
    config = load_export_config(_RECIPE)
    build_recipe_emit(tmp_path / "raw")
    rows = []
    with open_emit(tmp_path / "raw") as emit:
        head = _head(emit, config)
        for day in range(5):
            tables = _tables(head.state(day * DAY))
            for name, expected in _by_hand(tables, config).items():
                assert tables[name].equals(expected), (day, name)
            rows.append(tables["patient_now"].column("status").to_pylist())
    assert rows == [
        [],
        ["pending"],
        ["active", "pending"],
        *([["discharged", "pending"]] * 2),
    ]


def test_a_sum_arrives_as_text_unless_it_is_cast(emit: Emit) -> None:
    """DuckDB sums whole numbers to a HUGEINT, which Arrow has no type for."""
    query = {
        "name": "total",
        "key": ["cents"],
        "query": "SELECT sum(cents) AS cents, CAST(sum(cents) AS BIGINT) AS cast_cents"
        " FROM fact_order",
    }
    (total,) = _head(emit, shop_config([query])).state(TAPE_END, ["total"])
    assert total.table.to_pylist() == [{"cents": "4200", "cast_cents": 4200}]
    assert total.table.schema.field("cents").metadata == {b"duckdb_type": b"HUGEINT"}


# ---------------------------------------------------------------------------
# An ask answers for itself
# ---------------------------------------------------------------------------


def test_an_answer_does_not_depend_on_the_other_asks(shop: Path, emit: Emit) -> None:
    """One table, some and all, at many moments back and forth on one head, against a
    head that is asked nothing else; and what the head keeps stays bounded."""
    config = shop_config(_EVERY)
    head = _head(emit, config)
    names = [table.name for table in head.tables()]
    asks = [[name] for name in names]
    asks += [["region_month", "fact_order"], ["fact_session", "dim_date"], names]
    held = []
    expected = {}
    for at in _MOMENTS:
        with open_emit(shop) as fresh:
            expected[at] = _tables(_head(fresh, config).state(at))
        with open_emit(shop) as fresh:
            window = _head(fresh, config).window(at // 2, at + 1)
            expected[-at - 1] = _tables(window)
    for at in (*_MOMENTS, *reversed(_MOMENTS)):
        for ask in asks:
            for key, answer in (
                (at, head.state(at, ask)),
                (-at - 1, head.window(at // 2, at + 1, ask)),
            ):
                assert [table.name for table in answer] == [
                    n for n in names if n in ask
                ]
                for table in answer:
                    assert table.table.equals(expected[key][table.name]), (key, ask)
        held.append((len(emit._staging.registered), len(emit._staging.recency)))
    assert max(held[5:]) <= max(held[:5])


@pytest.mark.parametrize("world", ["shop", "journey"])
def test_an_answer_does_not_depend_on_how_many_moments_are_held(
    shop: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, world: str
) -> None:
    """A window reads two moments, its end and its start. Holding one of them, an ask
    builds more and says the same. Would catch: SQL that is run or described on the
    luck that what it reads is still there.

    In the shop `dim_customer` is only linked to, and the calendar and a supplement
    are read, which are the same at every moment; the journey's table has two parts.
    Asked for beside a fact that no query reads, the journey is described when the
    window's start is the moment held; delivered itself, counting its key brings the
    end back first."""
    if world == "shop":
        noted = {
            "name": "noted",
            "key": ["id", "month"],
            "query": "SELECT id, month, count(*) AS days FROM note, dim_date GROUP BY ALL",
        }
        note = {"name": "note", "columns": {"id": "BIGINT"}, "rows": [{"id": 1}]}
        bundle, config = shop, shop_config([_SESSION, noted], supplements=[note])
        unread = "fact_order"
        windows = [(0, 31 * DAY), (31 * DAY, 45 * DAY), (20 * DAY, 40 * DAY)]
    else:
        bundle = tmp_path / "raw"
        config = _journey(bundle)
        unread = "fact_decision"
        windows = [(0, 6), (6, 21), (21, 51)]
    queries = list(config.query_texts())
    answers = []
    for held in (2, 1):
        monkeypatch.setattr(staging, "_HELD_HORIZONS", held)
        with open_emit(bundle) as opened:
            head = _head(opened, config)
            answers.append(
                [
                    _tables(answer)
                    for start, end in windows
                    for tables in (None, queries, [*queries, unread])
                    for answer in (head.window(start, end, tables), head.state(end))
                ]
            )
    assert answers[0] == answers[1]
    assert all(answer[name].num_rows for answer in answers[1] for name in queries)


def test_a_window_builds_no_table_twice(
    emit: Emit, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Neither the tape at its two ends nor what is stored whole. Would catch: a
    description that lets go of a moment the window still needs."""
    built: list[str] = []
    build = staging._build

    def recording(conn: duckdb.DuckDBPyConnection, relation: StagedRelation) -> None:
        built.append(relation.name)
        build(conn, relation)

    monkeypatch.setattr(staging, "_build", recording)
    head = _head(emit, shop_config(_EVERY))
    head.state(10 * DAY)
    for window in ((20 * DAY, 40 * DAY), (40 * DAY, 63 * DAY)):
        built.clear()
        head.window(*window)
        assert built
        assert len(set(built)) == len(built)


def test_an_input_that_is_only_read_is_not_held_to_its_delivery(emit: Emit) -> None:
    """`fact_action` keyed by visit repeats its key, which only delivering it by key
    forbids."""
    config = shop_config([_SESSION])
    assert config.dimensional is not None
    for table in config.dimensional.tables:
        if table.name == "fact_action":
            table.key = ["visit"]
            still = {"name": "still_there", "from": "active"}  # what makes it an upsert
            table.columns.append(ColumnDecl.model_validate(still))
    head = _head(emit, config)
    assert {t.name: t.window_delivery for t in head.tables()}["fact_action"] == "upsert"
    with pytest.raises(PlaybackRefused, match="fact_action"):
        head.window(0, 31 * DAY, ["fact_action"])
    (session,) = head.window(0, 31 * DAY, ["fact_session"])
    assert session.table.column("visit").to_pylist() == ["s01", "s02"]


def test_what_a_query_reads_lies_in_the_calendar(
    emit: Emit, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two orders of January lie before the calendar, and a join to it would leave them
    out. The ask for the query table alone is refused as the one beside the fact is,
    in a window that delivers only later orders too. One look at each table."""
    query = {
        "name": "j",
        "key": ["order_id"],
        "query": "SELECT order_id FROM fact_order JOIN dim_date USING (date_key)",
    }
    config = shop_config(
        [query, _SESSION], date_dimension={"from": "2024-02-01", "to": "2024-12-31"}
    )
    head = _head(emit, config)
    probed: list[str] = []
    guard_sql = date_dimension._range_guard_sql

    def recording(*args: Any) -> str:
        probed.append(args[1])
        return guard_sql(*args)

    monkeypatch.setattr(date_dimension, "_range_guard_sql", recording)
    for tables in (["fact_order", "j"], ["j"], None):
        for ask in (
            lambda tables=tables: head.state(TAPE_END, tables),
            lambda tables=tables: head.window(31 * DAY, TAPE_END + 1, tables),
        ):
            probed.clear()
            with pytest.raises(PlaybackRefused) as refused:
                ask()
            assert isinstance(refused.value.__cause__, DateRefOutOfRange)
            assert str(refused.value) == (
                "table 'fact_order' column 'date_key': date key 20240106 lies outside"
                " date_dimension 2024-02-01..2024-12-31; query table 'j' reads all its"
                " rows and the calendar, so the range has to cover them"
            )
            assert len(probed) == 1
    (later,) = head.window(31 * DAY, TAPE_END + 1, ["fact_order"])
    assert later.table.num_rows == 2
    assert head.state(TAPE_END, ["fact_session"])[0].table.num_rows == 4


def test_only_a_query_that_meets_the_calendar_needs_it_to_reach(emit: Emit) -> None:
    """`spent` reads the orders before the calendar and loses none. A query that joins
    what was made of them to the calendar does, and so does one that joins them to what
    was made of the calendar: neither names both."""

    def query(name: str, key: str, text: str) -> dict[str, object]:
        return {"name": name, "key": [key], "query": text}

    config = shop_config(
        [
            query(
                "later",
                "day",
                "SELECT min(date) AS day FROM opened JOIN dim_date USING (date_key)",
            ),
            query("opened", "date_key", "SELECT DISTINCT date_key FROM fact_order"),
            query(
                "of_month",
                "order_id",
                "SELECT order_id, month FROM fact_order"
                " JOIN day_month USING (date_key)",
            ),
            query("day_month", "date_key", "SELECT date_key, month FROM dim_date"),
            query(
                "spent",
                "cents",
                "SELECT CAST(sum(cents) AS BIGINT) AS cents FROM fact_order",
            ),
        ],
        date_dimension={"from": "2024-02-01", "to": "2024-12-31"},
    )
    head = _head(emit, config)
    february = (31 * DAY, 60 * DAY)
    for name, first in (("spent", 4200), ("opened", 20240106), ("day_month", 20240201)):
        for (table,) in (head.state(TAPE_END, [name]), head.window(*february, [name])):
            assert table.table.column(0)[0].as_py() == first
    both = head.window(*february, ["fact_order", "spent", "opened"])
    assert {table.name: table.table.num_rows for table in both} == {
        "fact_order": 2,
        "opened": 4,
        "spent": 1,
    }
    for name in ("later", "of_month"):
        for ask in (
            lambda name=name: head.state(TAPE_END, [name]),
            lambda name=name: head.window(*february, [name, "spent"]),
        ):
            with pytest.raises(PlaybackRefused, match=f"20240106 .* '{name}' reads"):
                ask()


def test_two_heads_on_one_emit_share_the_zone_of_the_last(emit: Emit) -> None:
    """`reader.md`: an open emit has one zone. A day cut from a zoned time follows it."""
    query = {
        "name": "days",
        "key": ["order_id"],
        "query": "SELECT order_id, (ordered_at AT TIME ZONE 'UTC')::DATE AS day"
        " FROM fact_order",
    }
    config = shop_config([query])
    first = _head(emit, config)
    days = [first.state(TAPE_END, ["days"])[0].table.column("day").to_pylist()]
    west = resolve_effective_anchor(
        emit.sidecar.runtime(), None, None, "America/New_York"
    )
    second = open_shaped_playback(emit, config, west, discard_notice_sink)
    for head in (first, second):
        days.append(head.state(TAPE_END, ["days"])[0].table.column("day").to_pylist())
    assert days[0][0].isoformat() == "2024-01-06"
    assert days[1][0].isoformat() == "2024-01-05"
    assert days[1] == days[2]


def test_the_notices_of_what_a_query_reads_are_given(tmp_path: Path) -> None:
    """They speak of values in the answer; those of a table nobody asked for do not."""
    bundle = mark_bundle(build_shop_emit(tmp_path / "emit"))
    config = shop_config([_SESSION])
    assert config.dimensional is not None
    for table in config.dimensional.tables:
        if table.name in ("fact_action", "fact_order"):
            table.source.where = {"prop__gone": "x"}
    sink = RecordingNoticeSink()
    with open_emit(bundle) as emit:
        head = _head(emit, config, sink)
        for ask in (
            lambda: head.state(TAPE_END, ["fact_session"]),
            lambda: head.window(0, TAPE_END, ["fact_session"]),
        ):
            sink.notices.clear()
            (table,) = ask()
            assert table.name == "fact_session"
            (notice,) = sink.notices
            assert notice.code == COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE
            assert "fact_action" in notice.message


def test_a_query_over_the_calendar_opens_no_moment(
    emit: Emit, monkeypatch: pytest.MonkeyPatch
) -> None:
    query = {
        "name": "month_days",
        "key": ["month"],
        "query": "SELECT month, count(*) AS days FROM dim_date GROUP BY month",
    }
    head = _head(emit, shop_config([query, _SESSION]))
    monkeypatch.setattr(engine, "open_truncated_tape", None)
    for answer in (
        head.state(5 * DAY, ["month_days"]),
        head.window(0, 9 * DAY, ["month_days", "dim_date"])[1:],
        head.state(0, ["month_days"]),
    ):
        (table,) = answer
        assert table.table.column("days").to_pylist()[:3] == [31, 29, 31]


# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------


def _damage(bundle: Path) -> None:
    """Overwrite every block of run.duckdb that holds rows, its catalog left whole:
    whatever reads a row of the bundle fails."""
    path = bundle / "run.duckdb"
    blocks: set[int] = set()
    with duckdb.connect(str(path), read_only=True) as conn:
        for (table,) in conn.execute(
            "SELECT table_name FROM duckdb_tables()"
        ).fetchall():
            found = conn.execute(
                "SELECT DISTINCT block_id FROM pragma_storage_info(?) WHERE persistent",
                [table],
            )
            blocks.update(block for (block,) in found.fetchall() if block >= 0)
    assert blocks
    with path.open("r+b") as file:
        for block in blocks:
            file.seek(3 * 4096 + block * 262_144 + 8)
            file.write(b"\xff" * 64)


def test_opening_reads_no_row_and_runs_no_query(
    shop: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle = shutil.copytree(shop, tmp_path / "emit")
    _damage(bundle)
    monkeypatch.setattr(query_tables, "_made", None)
    with open_emit(bundle) as emit:
        head = _head(emit, shop_config(_EVERY))
        assert len(head.tables()) == 5 + len(_EVERY)
        assert not emit._staging.built
        with pytest.raises(PlaybackRefused, match="Corrupt database file"):
            head.state(TAPE_END, ["fact_action"])


@pytest.mark.parametrize("world", ["shop", "recipe", "journey"])
def test_the_types_found_at_open_are_those_of_every_ask(
    shop: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, world: str
) -> None:
    """Else a query could open and then fail on its columns. Open describes each
    table's compiled query over the bundle, an ask its compiled query over that
    moment's tables; the journey's table has two parts."""
    if world == "shop":
        bundle, config, moments = shop, shop_config(_EVERY), _MOMENTS
    elif world == "recipe":
        bundle = tmp_path / "raw"
        build_recipe_emit(bundle)
        config = load_export_config(_RECIPE)
        moments = tuple(day * DAY for day in range(5))
    else:
        bundle = tmp_path / "raw"
        config = _journey(bundle)
        moments = (0, 6, 21, 51, 100)
    found: list[dict[str, list[tuple[str, str]]]] = []
    plan = query_tables.plan_query_tables

    def recording(*args: Any) -> Any:
        planned = plan(*args)
        found.append(dict(planned.columns))
        return planned

    monkeypatch.setattr(warehouse, "plan_query_tables", recording)
    with open_emit(bundle) as opened:
        head = _head(opened, config)
        for at in moments:
            head.state(at)
            head.window(at // 2, at + 1)
    assert len(found) == 1 + 2 * len(moments)
    assert found[0].keys() >= config.query_texts().keys()
    assert all(columns == found[0] for columns in found)


@pytest.mark.parametrize("case", _FROM_COLUMNS)
def test_what_the_columns_show_is_refused_at_open(emit: Emit, case: str) -> None:
    """With the export's own message and error: opening a head is not an ask."""
    update, expected = _FROM_COLUMNS[case]
    query: dict[str, Any] = {
        "name": "q",
        "key": ["visit"],
        "query": "SELECT DISTINCT visit, customer_id FROM fact_action",
        **update,
    }
    with pytest.raises(QueryTableRefused) as refused:
        _head(emit, shop_config([_SESSION, query]))
    assert expected in str(refused.value)


def test_a_bookkeeping_name_is_refused_at_open(emit: Emit) -> None:
    query = {**_SESSION, "name": "_export_meta"}
    with pytest.raises(ExportError, match="reserved bookkeeping table name"):
        _head(emit, shop_config([query]))


def test_what_the_rows_show_refuses_the_ask_and_no_later_one(emit: Emit) -> None:
    """Two customers of the north from day 40 on: the key repeats from then."""
    query = {
        "name": "by_region",
        "key": ["region"],
        "query": "SELECT region, customer_name FROM dim_customer",
    }
    on_top = {
        "name": "regions",
        "key": ["n"],
        "query": "SELECT count(*) AS n FROM by_region",
    }
    head = _head(emit, shop_config([on_top, query, _SESSION]))
    for _ in range(2):
        before = _tables(head.state(39 * DAY))
        assert before["regions"].to_pylist() == [{"n": 2}]
        for refused_ask in (
            lambda: head.state(40 * DAY),
            lambda: head.state(40 * DAY, ["regions"]),
            lambda: head.window(39 * DAY, 40 * DAY + 1, ["by_region"]),
        ):
            with pytest.raises(PlaybackRefused) as refused:
                refused_ask()
            assert isinstance(refused.value.__cause__, QueryTableRefused)
            assert str(refused.value) == (
                "query table 'by_region': key (region) does not name one row: 1"
                " value(s) repeat, such as ('north')"
            )
        (session,) = head.state(40 * DAY, ["fact_session"])
        assert session.table.num_rows == 3
