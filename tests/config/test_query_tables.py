"""Tests for query-table declarations: QueryTableDecl and
ExportConfig.query_tables."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from fabulexa_forge.config.loader import load_export_config
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.errors import ConfigError

_PAGE_EXAMPLE = """\
  - name: fact_session
    description: "One row per visit to the shop."
    key: [session_key]
    query: |
      SELECT session_key,
             min(occurred_at) AS started_at,
             count(*) FILTER (WHERE action_type = 'product_view') AS product_views,
             count(*) FILTER (WHERE action_type = 'purchase')     AS lines_bought
      FROM fact_customer_action
      GROUP BY session_key
"""


def _config(*query_tables: dict[str, object], **more: object) -> dict[str, object]:
    """A dimensional config with the table `fact_customer_action`."""
    return {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {
            "tables": [
                {
                    "name": "fact_customer_action",
                    "role": "fact",
                    "source": {"grain": "records", "kind": "action"},
                    "key": ["id"],
                    "columns": [{"name": "id", "from": "record_id"}],
                }
            ]
        },
        "query_tables": list(query_tables),
        **more,
    }


def _query_table(**overrides: object) -> dict[str, object]:
    return {
        "name": "fact_session",
        "key": ["id"],
        "query": "SELECT id FROM fact_customer_action",
        **overrides,
    }


def _refusal(config: dict[str, object]) -> str:
    with pytest.raises(ValidationError) as caught:
        ExportConfig.model_validate(config)
    return str(caught.value)


_SUPPLEMENT = {
    "name": "region",
    "columns": {"code": "VARCHAR"},
    "rows": [{"code": "US"}],
}
_CALENDAR = {"from": "2024-01-01", "to": "2024-12-31"}


def test_the_pages_example_loads(tmp_path: Path) -> None:
    """The example of the owner's page, as an author's file."""
    base = _config()
    del base["query_tables"]
    path = tmp_path / "warehouse.yaml"
    path.write_text(yaml.safe_dump(base) + f"query_tables:\n{_PAGE_EXAMPLE}")
    config = load_export_config(path)
    assert config.query_tables is not None
    (decl,) = config.query_tables
    assert (decl.name, decl.key) == ("fact_session", ["session_key"])
    assert decl.query.startswith("SELECT session_key,\n")
    assert decl.query.endswith("GROUP BY session_key\n")


def test_a_refused_text_names_its_table(tmp_path: Path) -> None:
    """The loader's own error, with the table's name and the author's line."""
    path = tmp_path / "warehouse.yaml"
    path.write_text(
        yaml.safe_dump(_config(_query_table(), _query_table(name="b", query="SELEC")))
    )
    with pytest.raises(ConfigError, match="query table 'b': line 1: syntax error"):
        load_export_config(path)


def test_a_text_nested_too_deeply_names_its_table(tmp_path: Path) -> None:
    """Would catch a bare `RecursionError` from the loader."""
    path = tmp_path / "warehouse.yaml"
    long = " UNION ALL ".join(["SELECT 1 AS id"] * 600)
    path.write_text(yaml.safe_dump(_config(_query_table(query=long))))
    with pytest.raises(ConfigError, match="'fact_session': the query is nested too"):
        load_export_config(path)


def test_a_query_cannot_choose_between_a_table_and_a_supplement() -> None:
    """`region` and `Region` may both be declared today; no query may guess."""
    supplements = [_SUPPLEMENT, {**_SUPPLEMENT, "name": "Region"}]
    reads = _query_table(query="SELECT code AS id FROM region")
    assert "query table 'fact_session': reads 'region', which could be" in _refusal(
        _config(reads, supplements=supplements)
    )
    ExportConfig.model_validate(_config(_query_table(), supplements=supplements))


def test_a_query_reads_every_part_of_the_warehouse_in_any_order() -> None:
    """A declared table, the calendar, a supplement, and a query table that stands
    further down."""
    reads_all = _query_table(
        name="everything",
        query="SELECT 1 AS id FROM fact_customer_action, dim_date, region, fact_session",
    )
    ExportConfig.model_validate(
        _config(
            reads_all,
            _query_table(),
            supplements=[_SUPPLEMENT],
            date_dimension=_CALENDAR,
        )
    )


def test_dim_date_is_a_table_only_with_the_calendar() -> None:
    reads_calendar = _query_table(query="SELECT date_key AS id FROM dim_date")
    ExportConfig.model_validate(_config(reads_calendar, date_dimension=_CALENDAR))
    assert "reads 'dim_date'" in _refusal(_config(reads_calendar))


@pytest.mark.parametrize(
    ("name", "table"),
    [
        ("Fact_Customer_Action", "fact_customer_action"),
        ("DIM_DATE", "dim_date"),
        ("Region", "region"),
        ("Later", "later"),
        ("FACT_session", "fact_session"),
    ],
)
def test_a_with_may_not_take_the_name_of_any_table(name: str, table: str) -> None:
    """A declared table, the calendar, a supplement, a query table further down and
    the query's own. Would catch a kind of table that the rule does not know."""
    query = f"WITH {name} AS (SELECT 1 AS id) SELECT id FROM {name}"
    message = _refusal(
        _config(
            _query_table(query=query),
            _query_table(name="later"),
            supplements=[_SUPPLEMENT],
            date_dimension=_CALENDAR,
        )
    )
    assert (
        f"query table 'fact_session': WITH {name} takes the name of the finished"
        f" table '{table}'"
    ) in message


def test_a_with_may_take_a_name_that_only_another_export_has() -> None:
    """`dim_date` without a calendar, and the bundle's `history`."""
    for name in ("dim_date", "history"):
        query = f"WITH {name} AS (SELECT 1 AS id) SELECT id FROM {name}"
        ExportConfig.model_validate(_config(_query_table(query=query)))


def test_a_circle_is_refused() -> None:
    message = _refusal(
        _config(
            _query_table(name="a", query="SELECT id FROM B"),
            _query_table(name="b", query="SELECT id FROM a"),
        )
    )
    assert "in a circle: 'a' reads 'b', 'b' reads 'a'" in message


@pytest.mark.parametrize("mode", ["source", "base"])
def test_only_in_a_warehouse(mode: str) -> None:
    config = _config(_query_table(), mode=mode)
    del config["dimensional"]
    if mode == "source":
        config["source"] = {"tables": [{"name": "actions", "kind": "action"}]}
    assert "query_tables requires mode='dimensional'" in _refusal(config)


def test_an_empty_list_is_refused() -> None:
    assert "query_tables must not be empty" in _refusal(_config())


@pytest.mark.parametrize(
    ("name", "owner"),
    [
        ("fact_customer_action", "declared table 'fact_customer_action'"),
        ("Fact_Customer_Action", "declared table 'fact_customer_action'"),
        ("REGION", "supplement 'region'"),
        ("dim_date", "calendar's reserved name 'dim_date'"),
        ("Fact_Session", "query table 'fact_session'"),
    ],
)
def test_a_taken_name_is_refused_in_any_case(name: str, owner: str) -> None:
    """Would catch `Region` beside `region`: one table to DuckDB, two files."""
    message = _refusal(
        _config(
            _query_table(),
            _query_table(name=name),
            supplements=[_SUPPLEMENT],
            date_dimension=_CALENDAR,
        )
    )
    assert f"query table '{name}' collides with" in message
    assert owner in message


def test_dim_date_is_free_without_the_calendar() -> None:
    ExportConfig.model_validate(_config(_query_table(name="dim_date")))


@pytest.mark.parametrize(
    ("overrides", "says"),
    [
        ({"name": "fact session"}, "must be a valid SQL identifier"),
        ({"key": []}, "'key' must not be empty"),
        ({"key": ["id", "ID"]}, "'key' entries must be distinct"),
        ({"description": " "}, "'description' must be non-empty"),
        ({"descriptions": {"id": " "}}, "'descriptions' values must be non-empty"),
        ({"references": {}}, "'references' must be non-empty"),
        ({"references": {"id": "dim_x"}}, "write table.column"),
        ({"references": {"id": "main.dim_x.id"}}, "write table.column"),
        ({"references": {"id": "dim_x."}}, "write table.column"),
        ({"grain": "records"}, "Extra inputs are not permitted"),
    ],
)
def test_a_malformed_declaration_is_refused(
    overrides: dict[str, object], says: str
) -> None:
    assert says in _refusal(_config(_query_table(**overrides)))


@pytest.mark.parametrize("field", ["name", "key", "query"])
def test_name_key_and_query_are_required(field: str) -> None:
    decl = _query_table()
    del decl[field]
    assert f"query_tables.0.{field}" in _refusal(_config(decl))


def test_the_optional_fields_load() -> None:
    config = ExportConfig.model_validate(
        _config(
            _query_table(
                key=["id", "day"],
                description="Prose.",
                descriptions={"id": "The action."},
                references={"id": "fact_customer_action.id"},
            )
        )
    )
    assert config.query_tables is not None
    assert config.query_tables[0].references == {"id": "fact_customer_action.id"}
