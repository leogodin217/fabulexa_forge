"""Tests for how the README and the manifest describe a query table, on
hand-built reports: a report says "made by this query from these tables", and
both files describe it in full."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any, Literal, cast

import pytest
from _support.table_reports import plain_table_report

from exporters.companion._fixtures import (
    ACTOR_TABLE_DESCRIPTION,
    column_lines,
    documented_actor_table_report,
    titled_config,
    write_documented_emit,
)
from fabulexa_forge.exporters.companion.artifacts import WindowedArtifactState
from fabulexa_forge.exporters.companion.manifest import build_manifest_document
from fabulexa_forge.exporters.companion.readme import render_readme
from fabulexa_forge.exporters.query_spec import ColumnReference, ExportReport
from fabulexa_forge.exporters.query_tables import QuerySource
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.exporters.query_spec import TableReport

    Format = Literal["csv", "duckdb"]

_SQL = """\
-- one row per person
SELECT full_name, min(day_key) AS first_day, count(*) AS shifts
FROM fact_shift JOIN dim_actor USING (full_name)
GROUP BY full_name
"""

_MANIFEST = "dimensional-manifest.json"

_MADE_FROM = (
    f"Made from `fact_shift` and `dim_actor` by a query, which is in `{_MANIFEST}`."
)
_READ_ALL = (
    "The query read every row there was by the end of this period, not only the rows"
    " new or changed in it."
)
_WHOLE = "Holds every row, as it stood at the end of this period."
_NEWEST_FOLDER = "Each folder holds this table whole: use the newest one."
_PARAGRAPH = (
    "**Query tables** hold the answer to a query, such as several tables joined into"
    " one, the latest row for each thing, or the number of orders per customer. Where"
    " the query read other tables of this dataset, the table's section names them."
)
_EMPTY_TEXTS = (
    'In the CSV files `""` is an empty text, and an empty field is NULL. DuckDB reads'
    " both as NULL unless `read_csv` is given `allow_quoted_nulls = false`."
)

_NEXT = WindowedArtifactState(
    regime="calendar", label="w", next_window_index=1, start_ns=0, end_ns=1
)
_RANGE = replace(_NEXT, next_window_index=None)

_CALENDAR = plain_table_report("dim_date", (("date_key", "INTEGER"),), "calendar")
_ACTORS = replace(documented_actor_table_report(), name="dim_actor")


@pytest.fixture(scope="module")
def emit_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An emit that describes its staff table and that table's columns."""
    path = tmp_path_factory.mktemp("query_tables") / "emit"
    path.mkdir()
    write_documented_emit(path)
    return path


def _shifts(*tables: str) -> TableReport:
    """The report of a query table that reads `tables`: `full_name` linked and
    described by nobody, `first_day` a link to the calendar, `shifts` described."""
    return replace(
        plain_table_report(
            "shifts_per_actor",
            (("full_name", "VARCHAR"), ("first_day", "INTEGER"), ("shifts", "BIGINT")),
            "query_table",
        ),
        author_table_description="How often each person worked.",
        author_descriptions={"shifts": "Shifts begun."},
        references={
            "full_name": (ColumnReference("dim_actor", "full_name", None, False),),
            "first_day": (ColumnReference("dim_date", "date_key", None, False),),
        },
        query=QuerySource(sql=_SQL, tables=tables),
    )


_SHIFTS = _shifts("fact_shift", "dim_actor")


def _readme(
    emit_dir: Path,
    query_table: TableReport,
    fmt: Format,
    windowed: WindowedArtifactState | None,
) -> str:
    """The README of a dimensional export that ends in `query_table`."""
    with open_emit(emit_dir) as emit:
        return render_readme(
            titled_config("dimensional"),
            emit,
            fmt,
            ExportReport(tables=(_ACTORS, _CALENDAR, query_table)),
            None,
            None,
            windowed,
            _MANIFEST,
        )


def _section(readme: str) -> list[str]:
    """The blocks of the query table's section, its heading and columns aside."""
    section = readme.split("\n### shifts_per_actor\n", 1)[1]
    return section.split("\n- `full_name`", 1)[0].strip().split("\n\n")


def _manifest_tables(emit_dir: Path, *tables: TableReport) -> list[dict[str, Any]]:
    """The manifest's table entries for a full DuckDB export of `tables`."""
    with open_emit(emit_dir) as emit:
        document = build_manifest_document(
            emit=emit,
            config=titled_config("dimensional"),
            fmt="duckdb",
            anchor=None,
            report=ExportReport(tables=tables),
            windowed=None,
            overlay=None,
        )
    return cast("list[dict[str, Any]]", document["tables"])


# ---------------------------------------------------------------------------
# The README
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fmt", "windowed", "lines"),
    [
        pytest.param("csv", None, [_MADE_FROM], id="full-csv"),
        pytest.param("duckdb", None, [_MADE_FROM], id="full-duckdb"),
        pytest.param("csv", _NEXT, [_MADE_FROM, _NEWEST_FOLDER], id="portion-csv"),
        pytest.param("duckdb", _NEXT, [_MADE_FROM], id="portion-duckdb"),
        pytest.param(
            "csv", _RANGE, [f"{_MADE_FROM} {_READ_ALL}", _WHOLE], id="range-csv"
        ),
        pytest.param(
            "duckdb", _RANGE, [f"{_MADE_FROM} {_READ_ALL}", _WHOLE], id="range-duckdb"
        ),
    ],
)
def test_readme_section_says_what_the_table_is_made_from(
    emit_dir: Path,
    fmt: Format,
    windowed: WindowedArtifactState | None,
    lines: list[str],
) -> None:
    """The author's description, then the source tables and where the query
    stands. Only a range adds that the query read more than the export holds."""
    table = replace(_SHIFTS, write_mode="create" if windowed is None else "replace")

    assert _section(_readme(emit_dir, table, fmt, windowed)) == [
        "How often each person worked.",
        *lines,
    ]


@pytest.mark.parametrize(("windowed", "lines"), [(None, []), (_RANGE, [_WHOLE])])
def test_readme_names_no_source_for_a_query_that_reads_no_table(
    emit_dir: Path, windowed: WindowedArtifactState | None, lines: list[str]
) -> None:
    """Fixed rows come from no table, so none is named and none "read"."""
    assert _section(_readme(emit_dir, _shifts(), "duckdb", windowed)) == [
        "How often each person worked.",
        f"Made by a query, which is in `{_MANIFEST}`.",
        *lines,
    ]


def test_readme_labels_and_explains_the_table(emit_dir: Path) -> None:
    """Its own label in the index, and its paragraph once, after those of the
    other tables."""
    readme = _readme(emit_dir, _SHIFTS, "duckdb", None)

    assert "| [`shifts_per_actor`](#shifts_per_actor) | Query table | 1 |" in readme
    guide = readme.split("## How to read these tables\n\n", 1)[1].split("\n\n## ", 1)[0]
    paragraphs = guide.split("\n\n")
    assert paragraphs.count(_PARAGRAPH) == 1
    before = paragraphs[paragraphs.index(_PARAGRAPH) - 1]
    assert before.startswith("**The calendar** (`dim_date`)")


def test_readme_never_prints_the_query(emit_dir: Path) -> None:
    """An exercise that ships the table as its check does not print the answer:
    no line of the query is in the README."""
    readme = _readme(emit_dir, _SHIFTS, "csv", _RANGE)

    assert [line for line in _SQL.splitlines() if line in readme] == []


@pytest.mark.parametrize("windowed", [None, _NEXT, _RANGE])
def test_readme_says_how_to_read_empty_texts_in_csv_beside_a_query_table(
    emit_dir: Path, windowed: WindowedArtifactState | None
) -> None:
    """The reader of a CSV export with a query table may run the query on the
    files; no other README speaks of `""`."""
    actors_only = plain_table_report("shifts_per_actor", _SHIFTS.columns, "fact")

    assert _EMPTY_TEXTS in _readme(emit_dir, _SHIFTS, "csv", windowed)
    assert '`""`' not in _readme(emit_dir, _SHIFTS, "duckdb", windowed)
    assert '`""`' not in _readme(emit_dir, actors_only, "csv", windowed)


def test_columns_have_type_link_and_the_authors_description_alone(
    emit_dir: Path,
) -> None:
    """A column without a description stays without one, though the bundle
    describes the column it was counted from, and though it is a day's key."""
    readme = _readme(emit_dir, _SHIFTS, "csv", None)

    assert [
        column_lines(readme, "shifts_per_actor", name)
        for name, _type_text in _SHIFTS.columns
    ] == [
        ["- `full_name` (VARCHAR, joins `dim_actor.full_name`)"],
        ["- `first_day` (INTEGER, joins `dim_date.date_key`)"],
        ["- `shifts` (BIGINT): Shifts begun."],
    ]


_STAR = (
    "This is a star schema. Fact tables record what happened; dimension tables describe"
    " who, what and where."
)
_JOINS_A_KEY = (
    'A column marked "joins" holds the key of the table it names: join on the two being'
    " equal."
)
_JOINS_ANY_COLUMN = (
    'A column marked "joins" matches the column it names: join on the two being equal.'
    " Where several rows there hold the same value, the join finds all of them."
)
_ONE_ROW_PER_DAY = "**The calendar** (`dim_date`) holds one row per day."
_JOINS_A_DAY = "A column that joins it holds the key of one day."

_CUSTOMERS = plain_table_report(
    "dim_customer",
    (("customer_id", "VARCHAR"), ("region", "VARCHAR")),
    "dimension_history",
)
_STORES = plain_table_report(
    "dim_store", (("store_key", "INTEGER"), ("region", "VARCHAR")), "dimension"
)
_DAYS = plain_table_report(
    "dim_date",
    (("date_key", "INTEGER"), ("date", "DATE"), ("month", "INTEGER")),
    "calendar",
)
_ORDERS = replace(
    plain_table_report("fact_order", (("store_key", "INTEGER"),), "fact"),
    references={"store_key": (ColumnReference("dim_store", "store_key", None, False),)},
)
_REGIONS = replace(
    plain_table_report("orders_by_region", (("value", "VARCHAR"),), "query_table"),
    query=QuerySource(sql=_SQL, tables=("fact_order",)),
)


def _star_readme(emit_dir: Path, *query_tables: TableReport) -> str:
    """The README of a small star, then `query_tables`."""
    with open_emit(emit_dir) as emit:
        return render_readme(
            titled_config("dimensional"),
            emit,
            "duckdb",
            ExportReport(tables=(_ORDERS, _CUSTOMERS, _STORES, _DAYS, *query_tables)),
            None,
            None,
            None,
            _MANIFEST,
        )


@pytest.mark.parametrize(
    ("table", "column", "type_text", "mark"),
    [
        pytest.param("dim_store", "store_key", "INTEGER", "", id="key"),
        pytest.param("dim_store", "region", "VARCHAR", "", id="shared-value"),
        pytest.param("dim_date", "date_key", "INTEGER", "", id="calendar-key"),
        pytest.param("dim_date", "date", "DATE", "", id="calendar-date"),
        pytest.param("dim_date", "month", "INTEGER", "", id="calendar-month"),
        pytest.param(
            "dim_customer",
            "customer_id",
            "VARCHAR",
            " (one row per version)",
            id="history-id",
        ),
        pytest.param(
            "dim_customer",
            "region",
            "VARCHAR",
            " (one row per version)",
            id="history-shared-value",
        ),
    ],
)
def test_a_link_is_described_as_any_column_may_be(
    emit_dir: Path, table: str, column: str, type_text: str, mark: str
) -> None:
    """A query table may link to a column that several rows share. Read from the
    top down to the column's line, no sentence says that the link leads to a key,
    of a table or of a day; a table with history still says it has versions."""
    linked = replace(
        _REGIONS,
        columns=(("value", type_text),),
        references={"value": (ColumnReference(table, column, None, False),)},
    )

    readme = _star_readme(emit_dir, linked)

    assert f"\n\n{_STAR} {_JOINS_ANY_COLUMN}\n\n" in readme
    assert f"\n\n{_ONE_ROW_PER_DAY}\n\n" in readme
    assert "holds the key" not in readme
    assert column_lines(readme, "orders_by_region", "value") == [
        f"- `value` ({type_text}, joins `{table}.{column}`{mark})"
    ]


@pytest.mark.parametrize(
    "query_tables",
    [pytest.param((), id="no-query-table"), pytest.param((_REGIONS,), id="no-link")],
)
def test_without_a_query_tables_link_a_join_leads_to_a_key(
    emit_dir: Path, query_tables: tuple[TableReport, ...]
) -> None:
    """Every link of a declared table does, and a query table without one
    changes nothing about it."""
    readme = _star_readme(emit_dir, *query_tables)

    assert f"\n\n{_STAR} {_JOINS_A_KEY}\n\n" in readme
    assert f"\n\n{_ONE_ROW_PER_DAY} {_JOINS_A_DAY}\n\n" in readme


def test_a_calendar_link_keeps_the_authors_description(emit_dir: Path) -> None:
    """A described link to the calendar carries the author's words."""
    table = replace(_SHIFTS, author_descriptions={"first_day": "The first shift."})

    readme = _readme(emit_dir, table, "csv", None)

    assert column_lines(readme, "shifts_per_actor", "first_day") == [
        "- `first_day` (INTEGER, joins `dim_date.date_key`): The first shift."
    ]


def test_an_undescribed_query_table_has_no_description(emit_dir: Path) -> None:
    """Nothing is taken over from the one table it reads."""
    table = replace(_shifts("dim_actor"), author_table_description=None)

    readme = _readme(emit_dir, table, "duckdb", None)
    (entry,) = _manifest_tables(emit_dir, table)

    assert _section(readme) == [
        f"Made from `dim_actor` by a query, which is in `{_MANIFEST}`."
    ]
    assert ACTOR_TABLE_DESCRIPTION in readme
    assert entry["description"] is None


# ---------------------------------------------------------------------------
# The manifest
# ---------------------------------------------------------------------------


def test_manifest_holds_the_query_as_written_and_its_tables(emit_dir: Path) -> None:
    """Comment and line ends included; the rest of the entry is any table's."""
    (entry,) = _manifest_tables(emit_dir, _SHIFTS)

    assert entry["query"] == {"sql": _SQL, "tables": ["fact_shift", "dim_actor"]}
    assert entry["description"] == "How often each person worked."
    assert entry["supplement"] is None
    assert entry["calendar"] is None
    assert [column["description"] for column in entry["columns"]] == [
        None,
        None,
        "Shifts begun.",
    ]
    assert entry["columns"][1]["references"] == [
        {"table": "dim_date", "column": "date_key", "when": None, "partial": False}
    ]


def test_manifest_lists_no_table_for_a_query_that_reads_none(emit_dir: Path) -> None:
    """The query is there all the same."""
    (entry,) = _manifest_tables(emit_dir, _shifts())

    assert entry["query"] == {"sql": _SQL, "tables": []}


def test_only_a_query_tables_entry_has_the_key_query(emit_dir: Path) -> None:
    """Every other table's entry is what it was before there were any."""
    actors, calendar, shifts = _manifest_tables(emit_dir, _ACTORS, _CALENDAR, _SHIFTS)

    assert "query" not in actors
    assert "query" not in calendar
    assert set(shifts) == set(actors) | {"query"}
