"""Tests for the shared exporter shape (`exporters/query_spec.py`):
`query_spec_output_name` and the `write_query_specs` dispatch, including its
DuckDB-arm key flattening.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Literal

import duckdb
import pytest
from _support.duckdb_introspect import constraint_types
from _support.table_shapes import bare_shape

from exporters._emit_fixtures import build_test_emit
from fabulexa_forge.errors import MultiPartQuery
from fabulexa_forge.exporters.date_dimension import CalendarSource
from fabulexa_forge.exporters.query_spec import (
    ColumnProvenance,
    ColumnReference,
    KindValueEntry,
    QuerySpec,
    TableKeys,
    write_query_specs,
)
from fabulexa_forge.exporters.query_tables import QuerySource
from fabulexa_forge.reader.documentation import ColumnDoc
from fabulexa_forge.reader.emit import open_emit

_CALENDAR = CalendarSource(from_=date(2024, 1, 1), to=date(2024, 1, 31))
_REFERENCES = {
    "event_date_key": (ColumnReference("dim_date", "date_key", None, False),)
}


def test_write_query_specs_duckdb_arm_lands_keyed_constraints(tmp_path: Path) -> None:
    """A keyed spec's constraints land in the DuckDB output via the shared
    dispatch's flattening of `spec.keys` into `write_duckdb`'s `keys` mapping."""
    emit_dir = build_test_emit(tmp_path)
    out_path = tmp_path / "out.duckdb"

    specs = [
        QuerySpec(
            table_name="dim_entity",
            parts=('SELECT record_id FROM "records__entity" ORDER BY record_id',),
            write_mode="create",
            shape=bare_shape("dimension"),
            keys=TableKeys(primary_key=("record_id",), unique=()),
        ),
        QuerySpec(
            table_name="dim_history",
            parts=('SELECT record_id FROM "history" ORDER BY record_id',),
            write_mode="create",
            shape=bare_shape("dimension_other"),
        ),
    ]

    with open_emit(emit_dir) as emit:
        report = write_query_specs(emit, specs, out_path, "duckdb")

    row_counts = {table.name: table.row_count for table in report.tables}
    # 7 = the fixture's five creation seeds for j001 (state, run, capacity units,
    # allocated, queue at 5) plus its two state writes (in_progress 15, completed 25).
    assert row_counts == {"dim_entity": 2, "dim_history": 7}
    assert "PRIMARY KEY" in constraint_types(out_path, "dim_entity")
    assert constraint_types(out_path, "dim_history") == []


def test_write_query_specs_csv_arm_ignores_keys(tmp_path: Path) -> None:
    """The CSV arm writes data unaffected by `spec.keys` — no constraint
    surface to declare, no notice emitted at this layer."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "csv_out"
    out_dir.mkdir()

    specs = [
        QuerySpec(
            table_name="dim_entity",
            parts=('SELECT record_id FROM "records__entity" ORDER BY record_id',),
            write_mode="create",
            shape=bare_shape("dimension"),
            keys=TableKeys(primary_key=("record_id",), unique=()),
        ),
    ]

    with open_emit(emit_dir) as emit:
        report = write_query_specs(emit, specs, out_dir, "csv")

    row_counts = {table.name: table.row_count for table in report.tables}
    assert row_counts == {"dim_entity": 2}
    assert (out_dir / "dim_entity.csv").exists()


def test_write_query_specs_duckdb_arm_forwards_provenance_verbatim(
    tmp_path: Path,
) -> None:
    """`write_query_specs` forwards a spec's `provenance`, `kind_values`, and
    `author_descriptions` onto the matching `TableReport` unchanged, under
    the DuckDB arm."""
    emit_dir = build_test_emit(tmp_path)
    out_path = tmp_path / "out.duckdb"

    provenance = {
        "id": ColumnProvenance(
            source_table="records__entity", source_column="record_id"
        )
    }
    kind_values = {
        "item_type": (
            KindValueEntry(
                label="Entity", source_kind="entity", author_description=None
            ),
        )
    }
    author_descriptions = {"id": "The entity's stable identifier."}
    spec = QuerySpec(
        table_name="dim_entity",
        parts=('SELECT record_id FROM "records__entity" ORDER BY record_id',),
        write_mode="create",
        shape=bare_shape("dimension"),
        provenance=provenance,
        kind_values=kind_values,
        author_descriptions=author_descriptions,
    )

    with open_emit(emit_dir) as emit:
        report = write_query_specs(emit, [spec], out_path, "duckdb")

    table = report.tables[0]
    assert table.provenance == provenance
    assert table.kind_values == kind_values
    assert table.author_descriptions == author_descriptions


def test_write_query_specs_csv_arm_forwards_provenance_verbatim(
    tmp_path: Path,
) -> None:
    """`write_query_specs` forwards a spec's `provenance`, `kind_values`, and
    `author_descriptions` onto the matching `TableReport` unchanged, under
    the CSV arm."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "csv_out"
    out_dir.mkdir()

    provenance = {
        "id": ColumnProvenance(
            source_table="records__entity", source_column="record_id"
        )
    }
    kind_values = {
        "item_type": (
            KindValueEntry(
                label="Entity", source_kind="entity", author_description=None
            ),
        )
    }
    author_descriptions = {"id": "The entity's stable identifier."}
    spec = QuerySpec(
        table_name="dim_entity",
        parts=('SELECT record_id FROM "records__entity" ORDER BY record_id',),
        write_mode="create",
        shape=bare_shape("dimension"),
        provenance=provenance,
        kind_values=kind_values,
        author_descriptions=author_descriptions,
    )

    with open_emit(emit_dir) as emit:
        report = write_query_specs(emit, [spec], out_dir, "csv")

    table = report.tables[0]
    assert table.provenance == provenance
    assert table.kind_values == kind_values
    assert table.author_descriptions == author_descriptions


def test_write_query_specs_duckdb_arm_forwards_table_description_verbatim(
    tmp_path: Path,
) -> None:
    """`write_query_specs` forwards a spec's `author_table_description` and
    `shape` onto the matching `TableReport` unchanged, under the DuckDB
    arm."""
    emit_dir = build_test_emit(tmp_path)
    out_path = tmp_path / "out.duckdb"

    spec = QuerySpec(
        table_name="dim_entity",
        parts=('SELECT record_id FROM "records__entity" ORDER BY record_id',),
        write_mode="create",
        shape=bare_shape("change_log"),
        author_table_description="The entity dimension.",
    )

    with open_emit(emit_dir) as emit:
        report = write_query_specs(emit, [spec], out_path, "duckdb")

    table = report.tables[0]
    assert table.author_table_description == "The entity dimension."
    assert table.shape == bare_shape("change_log")


def test_write_query_specs_csv_arm_forwards_table_description_verbatim(
    tmp_path: Path,
) -> None:
    """`write_query_specs` forwards a spec's `author_table_description` and
    `shape` onto the matching `TableReport` unchanged, under the CSV
    arm."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "csv_out"
    out_dir.mkdir()

    spec = QuerySpec(
        table_name="dim_entity",
        parts=('SELECT record_id FROM "records__entity" ORDER BY record_id',),
        write_mode="create",
        shape=bare_shape("change_log"),
        author_table_description="The entity dimension.",
    )

    with open_emit(emit_dir) as emit:
        report = write_query_specs(emit, [spec], out_dir, "csv")

    table = report.tables[0]
    assert table.author_table_description == "The entity dimension."
    assert table.shape == bare_shape("change_log")


def test_write_query_specs_duckdb_arm_forwards_calendar_and_references_verbatim(
    tmp_path: Path,
) -> None:
    """`write_query_specs` forwards a spec's `calendar` and `references`
    onto the matching `TableReport` unchanged, under the DuckDB arm."""
    emit_dir = build_test_emit(tmp_path)
    out_path = tmp_path / "out.duckdb"

    spec = QuerySpec(
        table_name="dim_date",
        parts=('SELECT record_id FROM "records__entity" ORDER BY record_id',),
        write_mode="create",
        shape=bare_shape("calendar"),
        calendar=_CALENDAR,
        references=_REFERENCES,
    )

    with open_emit(emit_dir) as emit:
        report = write_query_specs(emit, [spec], out_path, "duckdb")

    table = report.tables[0]
    assert table.write_mode == "create"
    assert table.calendar == _CALENDAR
    assert table.references == _REFERENCES


def test_write_query_specs_csv_arm_forwards_calendar_and_references_verbatim(
    tmp_path: Path,
) -> None:
    """`write_query_specs` forwards a spec's `calendar` and `references`
    onto the matching `TableReport` unchanged, under the CSV arm."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "csv_out"
    out_dir.mkdir()

    spec = QuerySpec(
        table_name="dim_date",
        parts=('SELECT record_id FROM "records__entity" ORDER BY record_id',),
        write_mode="create",
        shape=bare_shape("calendar"),
        calendar=_CALENDAR,
        references=_REFERENCES,
    )

    with open_emit(emit_dir) as emit:
        report = write_query_specs(emit, [spec], out_dir, "csv")

    table = report.tables[0]
    assert table.write_mode == "create"
    assert table.calendar == _CALENDAR
    assert table.references == _REFERENCES


def test_write_query_specs_forwards_empty_maps_by_default(tmp_path: Path) -> None:
    """A spec that stamps nothing forwards empty `provenance`, `kind_values`,
    and `author_descriptions` onto its `TableReport` -- absence is not
    silently upgraded."""
    emit_dir = build_test_emit(tmp_path)
    out_path = tmp_path / "out.duckdb"

    spec = QuerySpec(
        table_name="dim_entity",
        parts=('SELECT record_id FROM "records__entity" ORDER BY record_id',),
        write_mode="create",
        shape=bare_shape("dimension"),
    )

    with open_emit(emit_dir) as emit:
        report = write_query_specs(emit, [spec], out_path, "duckdb")

    table = report.tables[0]
    assert table.provenance == {}
    assert table.kind_values == {}
    assert table.author_descriptions == {}
    assert table.author_table_description is None
    assert table.upsert_key is None
    assert table.calendar is None
    assert table.query is None
    assert table.references == {}
    assert table.window_bounds == {}
    assert table.computed_docs == {}


@pytest.mark.parametrize(("fmt", "out"), [("csv", "csv_out"), ("duckdb", "o.duckdb")])
def test_write_query_specs_forwards_computed_docs_verbatim(
    tmp_path: Path, fmt: Literal["csv", "duckdb"], out: str
) -> None:
    """`write_query_specs` forwards a spec's `computed_docs` onto the matching
    `TableReport` unchanged, under either arm."""
    emit_dir = build_test_emit(tmp_path)
    (tmp_path / "csv_out").mkdir()
    computed_docs = {
        "wait": ColumnDoc(description="A wait.", unit="seconds", origin="forge")
    }
    spec = QuerySpec(
        table_name="dim_entity",
        parts=('SELECT record_id FROM "records__entity" ORDER BY record_id',),
        write_mode="create",
        shape=bare_shape("dimension"),
        computed_docs=computed_docs,
    )

    with open_emit(emit_dir) as emit:
        report = write_query_specs(emit, [spec], tmp_path / out, fmt)

    assert report.tables[0].computed_docs == computed_docs


@pytest.mark.parametrize(("fmt", "out"), [("csv", "csv_out"), ("duckdb", "o.duckdb")])
def test_write_query_specs_forwards_the_query_verbatim(
    tmp_path: Path, fmt: Literal["csv", "duckdb"], out: str
) -> None:
    """`write_query_specs` forwards a spec's `query` onto the matching
    `TableReport` unchanged, under either arm: without it README and manifest
    would not say what the table is made from."""
    emit_dir = build_test_emit(tmp_path)
    (tmp_path / "csv_out").mkdir()
    query = QuerySource(sql="SELECT record_id FROM dim_entity", tables=("dim_entity",))
    spec = QuerySpec(
        table_name="entity_list",
        parts=('SELECT record_id FROM "records__entity" ORDER BY record_id',),
        write_mode="create",
        shape=bare_shape("query_table"),
        query=query,
    )

    with open_emit(emit_dir) as emit:
        report = write_query_specs(emit, [spec], tmp_path / out, fmt)

    assert report.tables[0].query == query


_WINDOW_BOUNDS = {"valid_from_key": "valid_from", "valid_to_key": "valid_to"}


def test_write_query_specs_duckdb_arm_forwards_window_bounds_verbatim(
    tmp_path: Path,
) -> None:
    """`write_query_specs` forwards a spec's `window_bounds` onto the
    matching `TableReport` unchanged, under the DuckDB arm."""
    emit_dir = build_test_emit(tmp_path)
    out_path = tmp_path / "out.duckdb"

    spec = QuerySpec(
        table_name="dim_entity",
        parts=('SELECT record_id FROM "records__entity" ORDER BY record_id',),
        write_mode="create",
        shape=bare_shape("dimension"),
        window_bounds=_WINDOW_BOUNDS,
    )

    with open_emit(emit_dir) as emit:
        report = write_query_specs(emit, [spec], out_path, "duckdb")

    assert report.tables[0].window_bounds == _WINDOW_BOUNDS


def test_write_query_specs_csv_arm_forwards_window_bounds_verbatim(
    tmp_path: Path,
) -> None:
    """`write_query_specs` forwards a spec's `window_bounds` onto the
    matching `TableReport` unchanged, under the CSV arm."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "csv_out"
    out_dir.mkdir()

    spec = QuerySpec(
        table_name="dim_entity",
        parts=('SELECT record_id FROM "records__entity" ORDER BY record_id',),
        write_mode="create",
        shape=bare_shape("dimension"),
        window_bounds=_WINDOW_BOUNDS,
    )

    with open_emit(emit_dir) as emit:
        report = write_query_specs(emit, [spec], out_dir, "csv")

    assert report.tables[0].window_bounds == _WINDOW_BOUNDS


_TWO_PARTS = (
    "SELECT record_id FROM \"records__entity\" WHERE record_id = 'e002'",
    "SELECT record_id FROM \"records__entity\" WHERE record_id = 'e001'",
)


def test_write_query_specs_writes_a_multi_part_spec_in_part_order(
    tmp_path: Path,
) -> None:
    """Both arms write a multi-part spec's parts in order into one table and
    report the parts' row count summed."""
    emit_dir = build_test_emit(tmp_path)
    spec = QuerySpec(
        table_name="t",
        parts=_TWO_PARTS,
        write_mode="create",
        shape=bare_shape("dimension"),
    )
    csv_dir = tmp_path / "csv"
    csv_dir.mkdir()

    with open_emit(emit_dir) as emit:
        to_csv = write_query_specs(emit, [spec], csv_dir, "csv")
        to_duckdb = write_query_specs(emit, [spec], tmp_path / "out.duckdb", "duckdb")

    assert [t.row_count for t in (*to_csv.tables, *to_duckdb.tables)] == [2, 2]
    assert (csv_dir / "t.csv").read_text(encoding="utf-8").split() == [
        "record_id",
        "e002",
        "e001",
    ]
    with duckdb.connect(str(tmp_path / "out.duckdb"), read_only=True) as conn:
        assert conn.execute('SELECT record_id FROM "t"').fetchall() == [
            ("e002",),
            ("e001",),
        ]


def test_sql_refuses_a_multi_part_spec() -> None:
    """`QuerySpec.sql`, the one-part view, refuses a multi-part spec with
    MultiPartQuery naming the table and its part count."""
    spec = QuerySpec(
        table_name="fact_journey",
        parts=_TWO_PARTS,
        write_mode="create",
        shape=bare_shape("fact_span"),
    )

    with pytest.raises(MultiPartQuery) as excinfo:
        _ = spec.sql

    assert str(excinfo.value) == (
        "table 'fact_journey' compiles to 2 ordered parts; this consumer runs"
        " one query and cannot deliver it"
    )
