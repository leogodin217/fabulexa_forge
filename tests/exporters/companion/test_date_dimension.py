"""Tests for the generated calendar's companion surface: manifest format
version 5's `tables[].calendar` / `columns[].references`, and the
forge-pinned `dim_date` / `date_ref` dictionary and README prose."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from _support.computed_columns import exported_column_docs
from _support.emit_rows import structural_row
from _support.sidecar_builder import (
    OriginDecl,
    TypeDecl,
    prop_column,
    reference_columns,
    write_emit,
)
from _support.spanning import write_spanning
from _support.table_shapes import bare_shape

from exporters.companion._fixtures import (
    titled_config,
    write_documented_emit,
    write_minimal_emit,
)
from fabulexa_forge import cli
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.companion import dictionary as dictionary_module
from fabulexa_forge.exporters.companion.dictionary import (
    resolve_column_doc,
    resolve_column_enum_options,
    resolve_table_description,
)
from fabulexa_forge.exporters.companion.manifest import (
    build_manifest_document,
    render_manifest_bytes,
)
from fabulexa_forge.exporters.companion.readme import render_readme
from fabulexa_forge.exporters.date_dimension import (
    DATE_DIMENSION_COLUMNS,
    DATE_DIMENSION_TABLE_NAME,
    CalendarSource,
)
from fabulexa_forge.exporters.query_spec import (
    ColumnProvenance,
    ColumnReference,
    ExportReport,
    TableReport,
)
from fabulexa_forge.reader.documentation import ColumnDoc
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fabulexa_forge.reader.documentation import Documentation

_CALENDAR_FROM = date(1985, 1, 1)
_CALENDAR_TO = date(2024, 12, 31)
_DATE_REF_SOURCE_TABLE = "records__actor"
_CALENDAR_KEY = ColumnReference(
    table=DATE_DIMENSION_TABLE_NAME, column="date_key", when=None, partial=False
)
_CALENDAR_KEY_JSON = {
    "table": "dim_date",
    "column": "date_key",
    "when": None,
    "partial": False,
}


def _dim_date_table_report(*, row_count: int | None = 14610) -> TableReport:
    """The generated calendar's own `TableReport`, over the pinned columns
    and a declared range."""
    return TableReport(
        name=DATE_DIMENSION_TABLE_NAME,
        columns=DATE_DIMENSION_COLUMNS,
        row_count=row_count,
        keys=None,
        write_mode="create",
        shape=bare_shape("calendar"),
        upsert_key=None,
        provenance={},
        kind_values={},
        author_descriptions={},
        author_table_description=None,
        supplement=None,
        calendar=CalendarSource(from_=_CALENDAR_FROM, to=_CALENDAR_TO),
        references={},
        window_bounds={},
        computed_docs={},
        counted_instants={},
        counted_changes=(),
    )


def _fk_and_date_ref_table_report(
    *, author_descriptions: "Mapping[str, str] | None" = None
) -> TableReport:
    """One dimensional table carrying a plain carried column, an instant-shape
    `date_ref` column (sourced from `created_sim_time`), and an `fk` column
    (`doctor_fk` -> `dim_doctor`)."""
    return TableReport(
        name="dim_patient",
        columns=(
            ("full_name", "VARCHAR"),
            ("event_date_key", "INTEGER"),
            ("doctor_fk", "VARCHAR"),
        ),
        row_count=1,
        keys=None,
        write_mode="create",
        shape=bare_shape("dimension"),
        upsert_key=None,
        provenance={
            "full_name": ColumnProvenance(_DATE_REF_SOURCE_TABLE, "prop__full_name"),
            "event_date_key": ColumnProvenance(
                _DATE_REF_SOURCE_TABLE, "created_sim_time"
            ),
            "doctor_fk": ColumnProvenance(_DATE_REF_SOURCE_TABLE, "prop__team_id"),
        },
        kind_values={},
        author_descriptions=author_descriptions or {},
        author_table_description=None,
        supplement=None,
        calendar=None,
        references={
            "event_date_key": (_CALENDAR_KEY,),
            "doctor_fk": (ColumnReference("dim_doctor", "doctor_id", None, False),),
        },
        window_bounds={},
        computed_docs={},
        counted_instants={},
        counted_changes=(),
    )


def _dim_doctor_table_report() -> TableReport:
    """The dimension `_fk_and_date_ref_table_report`'s `doctor_fk` points at."""
    return TableReport(
        name="dim_doctor",
        columns=(("doctor_id", "VARCHAR"),),
        row_count=1,
        keys=None,
        write_mode="create",
        shape=bare_shape("dimension"),
        upsert_key=None,
        provenance={},
        kind_values={},
        author_descriptions={},
        author_table_description=None,
        supplement=None,
        calendar=None,
        references={},
        window_bounds={},
        computed_docs={},
        counted_instants={},
        counted_changes=(),
    )


def _parse_shape_date_ref_table_report() -> TableReport:
    """One table with a parse-shape `date_ref` column sourced from a
    `prop__` string column."""
    return TableReport(
        name="dim_patient",
        columns=(("birth_date_key", "INTEGER"),),
        row_count=1,
        keys=None,
        write_mode="create",
        shape=bare_shape("dimension"),
        upsert_key=None,
        provenance={
            "birth_date_key": ColumnProvenance(_DATE_REF_SOURCE_TABLE, "prop__dob")
        },
        kind_values={},
        author_descriptions={},
        author_table_description=None,
        supplement=None,
        calendar=None,
        references={"birth_date_key": (_CALENDAR_KEY,)},
        window_bounds={},
        computed_docs={},
        counted_instants={},
        counted_changes=(),
    )


def _bound_shape_date_ref_table_report(
    *,
    bound: "Literal['valid_from', 'valid_to']",
    author_descriptions: "Mapping[str, str] | None" = None,
) -> TableReport:
    """One type-2 dim's bound-shape `date_ref` column report: the column
    carries no provenance entry (it reads no base column) and a
    `window_bounds` entry naming `bound`."""
    column_name = f"{bound}_key"
    return TableReport(
        name="dim_patient_scd",
        columns=((column_name, "INTEGER"),),
        row_count=1,
        keys=None,
        write_mode="create",
        shape=bare_shape("dimension_history"),
        upsert_key=None,
        provenance={},
        kind_values={},
        author_descriptions=author_descriptions or {},
        author_table_description=None,
        supplement=None,
        calendar=None,
        references={column_name: (_CALENDAR_KEY,)},
        window_bounds={column_name: bound},
        computed_docs={},
        counted_instants={},
        counted_changes=(),
    )


def _minimal_documentation(tmp_path: Path) -> "Documentation":
    """A bare `Documentation` view over a minimal one-table emit -- no
    dictionary rule under test here reads any of its declared content."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_minimal_emit(emit_dir)
    with open_emit(emit_dir) as emit:
        return emit.sidecar.documentation()


# ---------------------------------------------------------------------------
# Dictionary: the pinned `dim_date` table + column prose
# ---------------------------------------------------------------------------


def test_dim_date_table_description_is_pinned(tmp_path: Path) -> None:
    """`dim_date`'s table description resolves to the forge-pinned prose."""
    doc = _minimal_documentation(tmp_path)

    description = resolve_table_description(doc, _dim_date_table_report())

    assert description == dictionary_module._DATE_DIMENSION_TABLE_DESCRIPTION


def test_dim_date_columns_resolve_pinned_forge_prose_with_no_unit(
    tmp_path: Path,
) -> None:
    """Every one of `dim_date`'s 13 columns resolves to its pinned prose,
    origin "forge", no unit, no enum options."""
    doc = _minimal_documentation(tmp_path)
    table = _dim_date_table_report()

    for name, type_text in DATE_DIMENSION_COLUMNS:
        column_doc = resolve_column_doc(doc, table, name, type_text)
        assert column_doc is not None
        assert (
            column_doc.description
            == (dictionary_module._DATE_DIMENSION_COLUMN_DESCRIPTIONS[name])
        )
        assert column_doc.origin == "forge"
        assert column_doc.unit is None
        assert resolve_column_enum_options(doc, table, name) == ()


def test_dim_date_pinned_column_key_set_matches_date_dimension_columns() -> None:
    """The pinned per-column prose names exactly `DATE_DIMENSION_COLUMNS`'
    column names -- no more, no fewer."""
    pinned_names = set(dictionary_module._DATE_DIMENSION_COLUMN_DESCRIPTIONS)
    declared_names = {name for name, _type_text in DATE_DIMENSION_COLUMNS}

    assert pinned_names == declared_names


# ---------------------------------------------------------------------------
# Dictionary: `date_ref` column prose, origin, and the unit-None rule
# ---------------------------------------------------------------------------


def test_date_ref_without_author_description_uses_pinned_forge_prose(
    tmp_path: Path,
) -> None:
    """A `date_ref` column with no author override resolves to forge's
    text, origin "forge", no unit; no other column of this table delivers the
    same source, so it names none."""
    doc = _minimal_documentation(tmp_path)
    table = _fk_and_date_ref_table_report()

    column_doc = resolve_column_doc(doc, table, "event_date_key", "INTEGER")

    assert column_doc is not None
    assert column_doc.description == "A day, as `yyyymmdd`."
    assert column_doc.origin == "forge"
    assert column_doc.unit is None


def test_date_ref_with_author_description_drops_unit_despite_ns_source(
    tmp_path: Path,
) -> None:
    """An author override on a `date_ref` column renders the author's prose
    at origin "author" with no unit -- even though the source is a raw-`ns`
    column (`created_sim_time`) and the output type is `INTEGER`, an
    unremarkable integer render that would otherwise keep a carried "ns"
    unit."""
    doc = _minimal_documentation(tmp_path)
    table = _fk_and_date_ref_table_report(
        author_descriptions={"event_date_key": "When the status change happened."}
    )

    column_doc = resolve_column_doc(doc, table, "event_date_key", "INTEGER")

    assert column_doc is not None
    assert column_doc.description == "When the status change happened."
    assert column_doc.origin == "author"
    assert column_doc.unit is None


def test_date_ref_parse_shape_never_names_its_source_column(
    tmp_path: Path,
) -> None:
    """The parse shape reads as the instant shape does: the emit's `prop__`
    column is not named in a table that does not deliver it."""
    doc = _minimal_documentation(tmp_path)
    table = _parse_shape_date_ref_table_report()

    column_doc = resolve_column_doc(doc, table, "birth_date_key", "INTEGER")

    assert column_doc is not None
    assert column_doc.description == "A day, as `yyyymmdd`."
    assert column_doc.origin == "forge"
    assert column_doc.unit is None


# ---------------------------------------------------------------------------
# Dictionary: the bound-shape `date_ref` column's pinned prose
# ---------------------------------------------------------------------------


def test_bound_shape_valid_from_uses_pinned_bound_prose(tmp_path: Path) -> None:
    """A bound-shape column with no author override resolves to the
    text of its `window_bounds` bound, origin "forge", no unit."""
    doc = _minimal_documentation(tmp_path)
    table = _bound_shape_date_ref_table_report(bound="valid_from")

    column_doc = resolve_column_doc(doc, table, "valid_from_key", "INTEGER")

    assert column_doc is not None
    assert column_doc.description == "The day this version began, as `yyyymmdd`."
    assert column_doc.origin == "forge"
    assert column_doc.unit is None


def test_bound_shape_valid_to_uses_pinned_bound_prose(tmp_path: Path) -> None:
    """The `valid_to` bound has its own text."""
    doc = _minimal_documentation(tmp_path)
    table = _bound_shape_date_ref_table_report(bound="valid_to")

    column_doc = resolve_column_doc(doc, table, "valid_to_key", "INTEGER")

    assert column_doc is not None
    assert column_doc.description == (
        "The day this version ended, as `yyyymmdd`; NULL on the latest."
    )
    assert column_doc.origin == "forge"
    assert column_doc.unit is None


def test_bound_shape_with_author_description_wins_over_pinned_prose(
    tmp_path: Path,
) -> None:
    """An author override on a bound-shape column renders the author's
    prose at origin "author" with no unit -- the pinned bound prose never
    renders beside it."""
    doc = _minimal_documentation(tmp_path)
    table = _bound_shape_date_ref_table_report(
        bound="valid_to",
        author_descriptions={"valid_to_key": "When this version stopped applying."},
    )

    column_doc = resolve_column_doc(doc, table, "valid_to_key", "INTEGER")

    assert column_doc is not None
    assert column_doc.description == "When this version stopped applying."
    assert column_doc.origin == "author"
    assert column_doc.unit is None


def test_date_ref_column_keeps_its_description_beside_an_fk(tmp_path: Path) -> None:
    """The calendar's pinned prose goes to the column whose reference names
    `dim_date.date_key`, and to no other: an `fk` column, and one pointing at
    an author's own table of that name, resolve as any column does."""
    doc = _minimal_documentation(tmp_path)
    fk_doc = ColumnDoc(description="Which one.", unit=None, origin="forge")
    table = replace(
        _fk_and_date_ref_table_report(),
        columns=(
            ("event_date_key", "INTEGER"),
            ("doctor_fk", "VARCHAR"),
            ("own_fk", "VARCHAR"),
        ),
        provenance={
            "event_date_key": ColumnProvenance(
                _DATE_REF_SOURCE_TABLE, "created_sim_time"
            )
        },
        references={
            "event_date_key": (_CALENDAR_KEY,),
            "doctor_fk": (ColumnReference("dim_doctor", "doctor_id", None, False),),
            "own_fk": (ColumnReference("dim_date", "id", None, False),),
        },
        computed_docs={"doctor_fk": fk_doc, "own_fk": fk_doc},
        counted_instants={},
        counted_changes=(),
    )

    docs = {
        name: resolve_column_doc(doc, table, name, type_text)
        for name, type_text in table.columns
    }

    assert docs["event_date_key"] == ColumnDoc(
        description="A day, as `yyyymmdd`.", unit=None, origin="forge"
    )
    assert docs["doctor_fk"] == fk_doc
    assert docs["own_fk"] == fk_doc


# ---------------------------------------------------------------------------
# The calendar keys of an export, README and manifest alike
# ---------------------------------------------------------------------------


def _calendar_keys_config(*, placed_key: "Mapping[str, str]") -> "dict[str, object]":
    """A type-2 dimension with a key per bound, and a fact with one key whose
    instant it delivers renamed, after the key, and one whose instant it does
    not deliver. `placed_key` is added to the first key's declaration."""
    return {
        "title": "Test export",
        "mode": "dimensional",
        "date_dimension": {"from": "2024-01-01", "to": "2024-01-02"},
        "dimensional": {
            "tables": [
                {
                    "name": "dim_customer",
                    "role": "dim",
                    "scd": "type2",
                    "source": {"grain": "records", "kind": "customer"},
                    "key": ["customer_id", "began"],
                    "columns": [
                        {"name": "customer_id", "from": "record_id"},
                        {"name": "loyalty", "from": "prop__state__loyalty"},
                        {"name": "began", "derived": {"scd_window": "valid_from"}},
                        {"name": "began_key", "date_ref": {"scd_window": "valid_from"}},
                        {"name": "ended_key", "date_ref": {"scd_window": "valid_to"}},
                    ],
                },
                {
                    "name": "fact_order",
                    "role": "fact",
                    "source": {"grain": "records", "kind": "order"},
                    "key": ["order_id"],
                    "columns": [
                        {"name": "order_id", "from": "record_id"},
                        {
                            "name": "placed_key",
                            "date_ref": {"source": "created_sim_time"},
                            **placed_key,
                        },
                        {
                            "name": "placed_key_again",
                            "date_ref": {"source": "created_sim_time"},
                        },
                        {
                            "name": "placed_on",
                            "derived": {
                                "timestamp": {
                                    "source": "created_sim_time",
                                    "as": "date",
                                }
                            },
                        },
                        {
                            "name": "closed_key",
                            "date_ref": {"source": "deactivated_at"},
                        },
                    ],
                },
            ]
        },
    }


def test_exported_calendar_keys_name_the_tables_own_column(tmp_path: Path) -> None:
    """A key names the column of its own table that delivers the same instant,
    under its output name and never another key; without such a column it names
    none; each version bound has its own text."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_spanning(emit_dir, None)

    docs = exported_column_docs(
        emit_dir, _calendar_keys_config(placed_key={}), tmp_path / "out"
    )

    assert {key: doc for key, doc in docs.items() if "_key" in key[1]} == {
        ("dim_customer", "began_key"): (
            "The day this version began, as `yyyymmdd`.",
            None,
        ),
        ("dim_customer", "ended_key"): (
            "The day this version ended, as `yyyymmdd`; NULL on the latest.",
            None,
        ),
        ("fact_order", "placed_key"): ("The day of `placed_on`, as `yyyymmdd`.", None),
        ("fact_order", "placed_key_again"): (
            "The day of `placed_on`, as `yyyymmdd`.",
            None,
        ),
        ("fact_order", "closed_key"): ("A day, as `yyyymmdd`.", None),
        ("dim_date", "date_key"): docs["dim_date", "date_key"],
    }


def test_author_description_wins_on_an_exported_calendar_key(tmp_path: Path) -> None:
    """The author's text replaces forge's on one key; the next keeps forge's."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_spanning(emit_dir, None)
    config = _calendar_keys_config(placed_key={"description": "The order's day."})

    docs = exported_column_docs(emit_dir, config, tmp_path / "out")

    assert docs["fact_order", "placed_key"] == ("The order's day.", None)
    assert docs["fact_order", "placed_key_again"] == (
        "The day of `placed_on`, as `yyyymmdd`.",
        None,
    )


# ---------------------------------------------------------------------------
# Manifest: tables[].calendar / columns[].references
# ---------------------------------------------------------------------------


def _build_document(emit_dir: Path, report: ExportReport) -> "dict[str, object]":
    with open_emit(emit_dir) as emit:
        return build_manifest_document(
            emit=emit,
            overlay=None,
            config=ExportConfig(title="Test export", mode="base"),
            fmt="duckdb",
            anchor=None,
            report=report,
            windowed=None,
        )


def test_manifest_format_version_is_7(tmp_path: Path) -> None:
    """`manifest_format_version` reads 7: the calendar/references fields
    landed in 5, `emit.forked_at` in 6, and the top-level `title` and the
    `references` lists in 7."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_minimal_emit(emit_dir)

    document = _build_document(
        emit_dir, ExportReport(tables=(_dim_date_table_report(),))
    )

    assert document["manifest_format_version"] == 7


def test_calendar_present_on_dim_date_and_null_elsewhere(tmp_path: Path) -> None:
    """`tables[].calendar` carries the declared range on `dim_date`; the key
    is present and null on every other table."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_documented_emit(emit_dir)

    document = _build_document(
        emit_dir,
        ExportReport(
            tables=(_fk_and_date_ref_table_report(), _dim_date_table_report())
        ),
    )

    tables = document["tables"]
    assert isinstance(tables, list)
    by_name = {table["name"]: table for table in tables}
    assert by_name["dim_patient"]["calendar"] is None
    assert by_name[DATE_DIMENSION_TABLE_NAME]["calendar"] == {
        "from": "1985-01-01",
        "to": "2024-12-31",
    }


def test_references_on_date_ref_and_fk_columns_null_elsewhere(
    tmp_path: Path,
) -> None:
    """`columns[].references` lists `dim_date`'s key on a `date_ref` column,
    the resolved dim's on an `fk` column, and is null on every other column -- the
    key present on all three."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_documented_emit(emit_dir)

    document = _build_document(
        emit_dir, ExportReport(tables=(_fk_and_date_ref_table_report(),))
    )

    tables = document["tables"]
    assert isinstance(tables, list)
    columns = {column["name"]: column for column in tables[0]["columns"]}
    assert columns["full_name"]["references"] is None
    assert columns["event_date_key"]["references"] == [_CALENDAR_KEY_JSON]
    assert columns["doctor_fk"]["references"] == [
        {"table": "dim_doctor", "column": "doctor_id", "when": None, "partial": False}
    ]


def test_dim_date_supplement_primary_key_unique_are_null(tmp_path: Path) -> None:
    """`dim_date` carries no supplement provenance and no declared keys."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_minimal_emit(emit_dir)

    document = _build_document(
        emit_dir, ExportReport(tables=(_dim_date_table_report(),))
    )

    tables = document["tables"]
    assert isinstance(tables, list)
    dim_date_table = tables[0]
    assert dim_date_table["supplement"] is None
    assert dim_date_table["primary_key"] is None
    assert dim_date_table["unique"] is None


def test_bound_shape_column_entry_carries_references_and_pinned_description(
    tmp_path: Path,
) -> None:
    """The bound-shape column's manifest entry references
    `dim_date.date_key` and carries the pinned bound-shape description -- the same key set
    as any instant-shape column entry (no shape-specific field)."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_documented_emit(emit_dir)

    document = _build_document(
        emit_dir,
        ExportReport(
            tables=(
                _fk_and_date_ref_table_report(),
                _bound_shape_date_ref_table_report(bound="valid_to"),
            )
        ),
    )

    tables = document["tables"]
    assert isinstance(tables, list)
    by_name = {table["name"]: table for table in tables}
    instant_column = by_name["dim_patient"]["columns"][1]
    bound_column = by_name["dim_patient_scd"]["columns"][0]
    assert bound_column["references"] == [_CALENDAR_KEY_JSON]
    assert bound_column["description"] == (
        "The day this version ended, as `yyyymmdd`; NULL on the latest."
    )
    assert set(bound_column) == set(instant_column)


def test_manifest_bytes_deterministic_with_calendar_and_references(
    tmp_path: Path,
) -> None:
    """Two renders of a document carrying `calendar`, `references`, and a
    bound-shape `window_bounds` entry are byte-identical."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_documented_emit(emit_dir)
    report = ExportReport(
        tables=(
            _fk_and_date_ref_table_report(),
            _bound_shape_date_ref_table_report(bound="valid_from"),
            _dim_date_table_report(),
        )
    )

    first = render_manifest_bytes(_build_document(emit_dir, report))
    second = render_manifest_bytes(_build_document(emit_dir, report))

    assert first == second


# ---------------------------------------------------------------------------
# README: the `dim_date` section, and unit-free `date_ref` column lines
# ---------------------------------------------------------------------------


def test_readme_renders_dim_date_section_with_pinned_columns(
    tmp_path: Path,
) -> None:
    """A `dim_date` table renders its own section: the pinned table
    description, then its 13 pinned columns in order."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_minimal_emit(emit_dir)

    with open_emit(emit_dir) as emit:
        text = render_readme(
            titled_config("dimensional"),
            emit,
            "csv",
            ExportReport(tables=(_dim_date_table_report(),)),
            None,
            None,
            None,
            "manifest.json",
        )

    assert f"### {DATE_DIMENSION_TABLE_NAME}" in text
    assert dictionary_module._DATE_DIMENSION_TABLE_DESCRIPTION in text
    for name, _type_text in DATE_DIMENSION_COLUMNS:
        assert f"- `{name}` (" in text


def test_readme_date_ref_column_lines_carry_no_unit(tmp_path: Path) -> None:
    """The `date_ref` column line -- pinned or author-described -- renders
    with no `[unit]` suffix."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_documented_emit(emit_dir)

    with open_emit(emit_dir) as emit:
        text = render_readme(
            titled_config("dimensional"),
            emit,
            "csv",
            ExportReport(
                tables=(
                    _fk_and_date_ref_table_report(
                        author_descriptions={
                            "event_date_key": "When the status change happened."
                        }
                    ),
                    _dim_doctor_table_report(),
                    _dim_date_table_report(),
                )
            ),
            None,
            None,
            None,
            "manifest.json",
        )

    expected_line = (
        "- `event_date_key` (INTEGER, joins `dim_date.date_key`): When the status"
        " change happened."
    )
    assert expected_line in text.splitlines()


def test_readme_bound_shape_column_line_renders_pinned_bound_prose(
    tmp_path: Path,
) -> None:
    """A bound-shape column's line renders the pinned bound prose, with no
    `[unit]` suffix."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_documented_emit(emit_dir)

    with open_emit(emit_dir) as emit:
        text = render_readme(
            titled_config("dimensional"),
            emit,
            "csv",
            ExportReport(
                tables=(
                    _bound_shape_date_ref_table_report(bound="valid_to"),
                    _dim_date_table_report(),
                )
            ),
            None,
            None,
            None,
            "manifest.json",
        )

    expected_line = (
        "- `valid_to_key` (INTEGER, joins `dim_date.date_key`): The day this"
        " version ended, as `yyyymmdd`; NULL on the latest."
    )
    assert expected_line in text.splitlines()


def test_fk_into_an_author_table_named_dim_date_is_no_calendar_key(
    tmp_path: Path,
) -> None:
    """Without a `date_dimension` block the name `dim_date` is the author's:
    an fk into such a table exports, and its manifest entry is an ordinary
    reference to the table's key, not a calendar key (the nightly review's
    trial found an older forge crash here with a KeyError)."""
    listed = OriginDecl("listed", "listed")
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_emit(
        emit_dir,
        types=(
            TypeDecl(
                name="actor",
                role="dimension",
                origins=(listed,),
                properties=(
                    prop_column(
                        "prop__name",
                        "VARCHAR",
                        history_tracked=False,
                        temporal_class="constant",
                    ),
                ),
            ),
            TypeDecl(
                name="journey",
                role="fact",
                origins=(listed,),
                properties=reference_columns(
                    "actor_id",
                    "actor",
                    history_tracked=False,
                    temporal_class="constant",
                ),
            ),
        ),
        rows={
            "records__actor": [
                {**structural_row("a001", 0, 0, 0, "listed", None), "prop__name": "Ann"}
            ],
            "records__journey": [
                {
                    **structural_row("j001", 0, 10, 10, "listed", None),
                    "prop__actor_id": "a001",
                    "ref_index__actor_id": 0,
                }
            ],
        },
        branches=(
            {"fork_path": "trunk", "parent": None, "slice_at": 100, "replication": ""},
        ),
    )
    config = {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {
            "tables": [
                {
                    "name": DATE_DIMENSION_TABLE_NAME,
                    "role": "dim",
                    "scd": "type1",
                    "source": {"grain": "records", "kind": "actor"},
                    "key": ["id"],
                    "columns": [
                        {"name": "id", "from": "record_id"},
                        {"name": "name", "from": "prop__name"},
                    ],
                },
                {
                    "name": "fact_journey",
                    "role": "fact",
                    "source": {"grain": "records", "kind": "journey"},
                    "key": ["journey_id"],
                    "columns": [
                        {"name": "journey_id", "from": "record_id"},
                        {
                            "name": "actor_fk",
                            "fk": {"to": DATE_DIMENSION_TABLE_NAME, "via": "reference"},
                        },
                    ],
                },
            ]
        },
    }
    config_path = tmp_path / "config.yaml"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    out = tmp_path / "out"
    out.mkdir()

    argv = ["export", str(emit_dir), str(config_path), str(out), "--fmt", "csv"]
    assert cli.main(argv) == 0

    (manifest_path,) = out.glob("*-manifest.json")
    tables = json.loads(manifest_path.read_text(encoding="utf-8"))["tables"]
    (fact,) = (table for table in tables if table["name"] == "fact_journey")
    (actor_fk,) = (column for column in fact["columns"] if column["name"] == "actor_fk")
    assert actor_fk["references"] == [
        {"column": "id", "partial": False, "table": "dim_date", "when": None}
    ]
    assert "Calendar key" not in actor_fk["description"]
    (dim,) = (table for table in tables if table["name"] == DATE_DIMENSION_TABLE_NAME)
    assert dim["calendar"] is None
