"""Tests for the shared exporter shape (`exporters/query_spec.py`):
`query_spec_output_name` and the `write_query_specs` dispatch, including its
DuckDB-arm key flattening.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from _support.duckdb_introspect import constraint_types

from exporters._emit_fixtures import build_test_emit
from fabulexa_forge.exporters.date_dimension import CalendarSource
from fabulexa_forge.exporters.query_spec import (
    ColumnProvenance,
    KindValueEntry,
    QuerySpec,
    TableKeys,
    write_query_specs,
)
from fabulexa_forge.reader.emit import open_emit

_CALENDAR = CalendarSource(from_=date(2024, 1, 1), to=date(2024, 1, 31))
_REFERENCES = {"event_date_key": "dim_date"}


def test_write_query_specs_duckdb_arm_lands_keyed_constraints(tmp_path: Path) -> None:
    """A keyed spec's constraints land in the DuckDB output via the shared
    dispatch's flattening of `spec.keys` into `write_duckdb`'s `keys` mapping."""
    emit_dir = build_test_emit(tmp_path)
    out_path = tmp_path / "out.duckdb"

    specs = [
        QuerySpec(
            table_name="dim_entity",
            sql='SELECT record_id FROM "records__entity" ORDER BY record_id',
            write_mode="create",
            keys=TableKeys(primary_key=("record_id",), unique=()),
        ),
        QuerySpec(
            table_name="dim_history",
            sql='SELECT record_id FROM "history" ORDER BY record_id',
            write_mode="create",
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
            sql='SELECT record_id FROM "records__entity" ORDER BY record_id',
            write_mode="create",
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
        sql='SELECT record_id FROM "records__entity" ORDER BY record_id',
        write_mode="create",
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
        sql='SELECT record_id FROM "records__entity" ORDER BY record_id',
        write_mode="create",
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
    `event_log` onto the matching `TableReport` unchanged, under the DuckDB
    arm."""
    emit_dir = build_test_emit(tmp_path)
    out_path = tmp_path / "out.duckdb"

    spec = QuerySpec(
        table_name="dim_entity",
        sql='SELECT record_id FROM "records__entity" ORDER BY record_id',
        write_mode="create",
        author_table_description="The entity dimension.",
        event_log=True,
    )

    with open_emit(emit_dir) as emit:
        report = write_query_specs(emit, [spec], out_path, "duckdb")

    table = report.tables[0]
    assert table.author_table_description == "The entity dimension."
    assert table.event_log is True


def test_write_query_specs_csv_arm_forwards_table_description_verbatim(
    tmp_path: Path,
) -> None:
    """`write_query_specs` forwards a spec's `author_table_description` and
    `event_log` onto the matching `TableReport` unchanged, under the CSV
    arm."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "csv_out"
    out_dir.mkdir()

    spec = QuerySpec(
        table_name="dim_entity",
        sql='SELECT record_id FROM "records__entity" ORDER BY record_id',
        write_mode="create",
        author_table_description="The entity dimension.",
        event_log=True,
    )

    with open_emit(emit_dir) as emit:
        report = write_query_specs(emit, [spec], out_dir, "csv")

    table = report.tables[0]
    assert table.author_table_description == "The entity dimension."
    assert table.event_log is True


def test_write_query_specs_duckdb_arm_forwards_calendar_and_references_verbatim(
    tmp_path: Path,
) -> None:
    """`write_query_specs` forwards a spec's `calendar` and `references`
    onto the matching `TableReport` unchanged, under the DuckDB arm."""
    emit_dir = build_test_emit(tmp_path)
    out_path = tmp_path / "out.duckdb"

    spec = QuerySpec(
        table_name="dim_date",
        sql='SELECT record_id FROM "records__entity" ORDER BY record_id',
        write_mode="create",
        calendar=_CALENDAR,
        references=_REFERENCES,
    )

    with open_emit(emit_dir) as emit:
        report = write_query_specs(emit, [spec], out_path, "duckdb")

    table = report.tables[0]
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
        sql='SELECT record_id FROM "records__entity" ORDER BY record_id',
        write_mode="create",
        calendar=_CALENDAR,
        references=_REFERENCES,
    )

    with open_emit(emit_dir) as emit:
        report = write_query_specs(emit, [spec], out_dir, "csv")

    table = report.tables[0]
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
        sql='SELECT record_id FROM "records__entity" ORDER BY record_id',
        write_mode="create",
    )

    with open_emit(emit_dir) as emit:
        report = write_query_specs(emit, [spec], out_path, "duckdb")

    table = report.tables[0]
    assert table.provenance == {}
    assert table.kind_values == {}
    assert table.author_descriptions == {}
    assert table.author_table_description is None
    assert table.event_log is False
    assert table.calendar is None
    assert table.references == {}
    assert table.window_bounds == {}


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
        sql='SELECT record_id FROM "records__entity" ORDER BY record_id',
        write_mode="create",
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
        sql='SELECT record_id FROM "records__entity" ORDER BY record_id',
        write_mode="create",
        window_bounds=_WINDOW_BOUNDS,
    )

    with open_emit(emit_dir) as emit:
        report = write_query_specs(emit, [spec], out_dir, "csv")

    assert report.tables[0].window_bounds == _WINDOW_BOUNDS
