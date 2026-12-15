"""Tests for `WrittenRelation` (`writers/relation.py`): both writers report one
query's columns identically, as the query types them."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from exporters._emit_fixtures import build_test_emit
from fabulexa_forge.exporters.query_spec import TableKeys
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.writers.csv import write_csv
from fabulexa_forge.writers.duckdb import write_duckdb

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(
    "keys",
    [{}, {"dim_entity": TableKeys(primary_key=("record_id",), unique=())}],
    ids=["created", "keyed"],
)
def test_both_writers_report_the_query_s_columns(
    tmp_path: Path, keys: dict[str, TableKeys]
) -> None:
    sql = (
        "SELECT fork_path, record_id, record_index, active,"
        ' CAST(record_index AS DECIMAL(9,2)) AS cost FROM "records__entity"'
        " ORDER BY record_id"
    )
    with open_emit(build_test_emit(tmp_path)) as emit:
        types = emit.query_typed(sql, ()).types
        from_csv = write_csv(emit, "dim_entity", (sql,), tmp_path)
        from_duckdb = write_duckdb(
            emit, {"dim_entity": (sql,)}, tmp_path / "out.duckdb", keys
        )["dim_entity"]

    assert from_csv == from_duckdb
    assert from_csv.columns == types
    assert types == (
        ("fork_path", "VARCHAR"),
        ("record_id", "VARCHAR"),
        ("record_index", "BIGINT"),
        ("active", "BOOLEAN"),
        ("cost", "DECIMAL(9,2)"),
    )
