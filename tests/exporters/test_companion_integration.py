"""Cross-mode full-export companion-artifact integration tests.

Exercises `export_dimensional` / `export_source` / `export_base`'s Phase-3
threading end to end -- overlay validation immediately post-compile,
`write_companion_artifacts` after data delivery, and the returned
`ExportReport`'s fidelity to what the companion manifest and README record --
rather than any one mode's own engine-test suite (which keeps its existing
dataset-shape assertions unchanged).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

import duckdb
import pytest
from _support.computed_columns import (
    COMPUTED_DOCS,
    agreed_column_docs,
    computed_columns_config,
)
from _support.notices import discard_notice_sink
from _support.spanning import write_spanning
from recipes._recipe_fixture import build_recipe_emit

from exporters._emit_fixtures import build_test_emit
from exporters.base._base_emits import (
    DAY_NS,
    build_base_keys_emit,
    build_base_test_emit,
)
from exporters.source._source_emits import (
    build_source_keys_emit,
    build_source_test_emit,
)
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import (
    BaseConfig,
    ColumnDecl,
    DimensionalConfig,
    ExportConfig,
    IncrementalConfig,
    SourceConfig,
    SourceDecl,
    SourceTableDecl,
    TableDecl,
)
from fabulexa_forge.errors import ReadmeOverlayUnknownTable
from fabulexa_forge.exporters.base.engine import export_base
from fabulexa_forge.exporters.companion.artifacts import companion_artifact_paths
from fabulexa_forge.exporters.companion.overlay import ReadmeOverlay
from fabulexa_forge.exporters.dimensional.engine import export_dimensional
from fabulexa_forge.exporters.source.engine import export_source
from fabulexa_forge.incremental.driver import export_incremental_next, export_window
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from _support.computed_columns import ColumnKey

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.exporters.query_spec import ExportReport
    from fabulexa_forge.reader.emit import Emit

# ---------------------------------------------------------------------------
# Config builders
# ---------------------------------------------------------------------------


def _dimensional_config(*, readme_overlay: str | None = None) -> ExportConfig:
    """A one-table `dim_entity` dimensional config over `build_test_emit`'s
    `entity` kind."""
    return ExportConfig(
        title="Test export",
        mode="dimensional",
        readme_overlay=readme_overlay,
        dimensional=DimensionalConfig(
            tables=[
                TableDecl(
                    name="dim_entity",
                    role="dim",
                    scd="type1",
                    source=SourceDecl(grain="records", kind="entity"),
                    key=["id"],
                    columns=[ColumnDecl(name="id", **{"from": "record_id"})],
                )
            ]
        ),
    )


def _type2_key_config() -> ExportConfig:
    """`dim_patient`, type 2 on `status`, and a fact over the same property's
    changes keyed into it, over the bed world."""
    return ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "dimensional",
            "dimensional": {
                "tables": [
                    {
                        "name": "dim_patient",
                        "role": "dim",
                        "scd": "type2",
                        "source": {"grain": "records", "kind": "patient"},
                        "key": ["patient_id", "valid_from"],
                        "columns": [
                            {"name": "patient_id", "from": "record_id"},
                            {"name": "status", "from": "prop__status"},
                            {
                                "name": "valid_from",
                                "derived": {"scd_window": "valid_from"},
                            },
                            {
                                "name": "valid_to",
                                "derived": {"scd_window": "valid_to"},
                            },
                        ],
                    },
                    {
                        "name": "fact_status_change",
                        "role": "fact",
                        "source": {
                            "grain": "history_point",
                            "kind": "patient",
                            "property": "status",
                        },
                        "key": ["patient_id", "changed_at"],
                        "columns": [
                            {
                                "name": "patient_id",
                                "fk": {"to": "dim_patient", "via": "reference"},
                            },
                            {
                                "name": "changed_at",
                                "derived": {"timestamp": {"source": "sim_time"}},
                            },
                            {"name": "status", "from": "value"},
                        ],
                    },
                ]
            },
        }
    )


def _source_config(
    *, declare_keys: bool = False, readme_overlay: str | None = None
) -> ExportConfig:
    """A one-table `location` source config over `build_source_test_emit`."""
    return ExportConfig(
        title="Test export",
        mode="source",
        readme_overlay=readme_overlay,
        source=SourceConfig(
            tables=(SourceTableDecl(name="location", kind="location"),),
            declare_keys=declare_keys,
        ),
    )


def _source_keys_config(*, declare_keys: bool) -> ExportConfig:
    """A one-table `visit` source config over `build_source_keys_emit`."""
    return ExportConfig(
        title="Test export",
        mode="source",
        source=SourceConfig(
            tables=(SourceTableDecl(name="visit", kind="visit"),),
            declare_keys=declare_keys,
        ),
    )


def _emit_subdir(tmp_path: Path) -> Path:
    """A freshly created `tmp_path/emit` directory for an emit builder to
    write into (the builders assume an existing directory)."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    return emit_dir


def _resolve_anchor(emit: "Emit") -> "EffectiveAnchor | None":
    """Resolve the effective anchor exactly as `cmd_export` would, with no
    CLI/config overrides."""
    return resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)


# ---------------------------------------------------------------------------
# Shared assertions
# ---------------------------------------------------------------------------


def _read_json(path: Path) -> dict[str, object]:
    return json.loads(path.read_text(encoding="utf-8"))


def _assert_manifest_matches_report(
    manifest: dict[str, object], report: "ExportReport"
) -> None:
    """The manifest's `tables` entries transcribe `report` exactly: name,
    ordered columns, row count, and declared-keys presence/shape."""
    entries = manifest["tables"]
    assert isinstance(entries, list)
    assert len(entries) == len(report.tables)
    for entry, table in zip(entries, report.tables, strict=True):
        assert entry["name"] == table.name
        assert [
            {"name": col["name"], "type": col["type"]} for col in entry["columns"]
        ] == [{"name": name, "type": type_text} for name, type_text in table.columns]
        assert entry["row_count"] == table.row_count
        if table.keys is None:
            assert entry["primary_key"] is None
            assert entry["unique"] is None
        else:
            assert entry["primary_key"] == list(table.keys.primary_key)
            assert entry["unique"] == [list(cols) for cols in table.keys.unique]


# ---------------------------------------------------------------------------
# Each mode x csv: both artifacts written, dataset unchanged
# ---------------------------------------------------------------------------


def test_dimensional_csv_writes_dataset_and_both_artifacts(tmp_path: Path) -> None:
    emit_dir = build_test_emit(_emit_subdir(tmp_path))
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    with open_emit(emit_dir) as emit:
        report = export_dimensional(
            emit,
            _dimensional_config(),
            out_dir,
            "csv",
            None,
            discard_notice_sink,
            overlay=None,
            supplements=(),
        )

    assert (out_dir / "dim_entity.csv").exists()
    assert (out_dir / "dimensional-readme.md").exists()
    assert (out_dir / "dimensional-manifest.json").exists()
    assert {t.name: t.row_count for t in report.tables} == {"dim_entity": 2}
    _assert_manifest_matches_report(
        _read_json(out_dir / "dimensional-manifest.json"), report
    )


def test_source_csv_writes_dataset_and_both_artifacts(tmp_path: Path) -> None:
    emit_dir = build_source_test_emit(_emit_subdir(tmp_path))
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    with open_emit(emit_dir) as emit:
        anchor = _resolve_anchor(emit)
        report = export_source(
            emit,
            _source_config(),
            out_dir,
            "csv",
            anchor,
            discard_notice_sink,
            overlay=None,
        )

    assert (out_dir / "location.csv").exists()
    assert (out_dir / "source-readme.md").exists()
    assert (out_dir / "source-manifest.json").exists()
    _assert_manifest_matches_report(
        _read_json(out_dir / "source-manifest.json"), report
    )


def test_base_csv_writes_dataset_and_both_artifacts(tmp_path: Path) -> None:
    emit_dir = build_base_test_emit(_emit_subdir(tmp_path))
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    with open_emit(emit_dir) as emit:
        report = export_base(
            emit,
            ExportConfig(title="Test export", mode="base"),
            out_dir,
            "csv",
            None,
            discard_notice_sink,
            overlay=None,
        )

    assert (out_dir / "patient.csv").exists()
    assert (out_dir / "base-readme.md").exists()
    assert (out_dir / "base-manifest.json").exists()
    assert {t.name: t.row_count for t in report.tables} == {"patient": 3}
    _assert_manifest_matches_report(_read_json(out_dir / "base-manifest.json"), report)


# ---------------------------------------------------------------------------
# Duckdb: <db-stem>-<mode>-* siblings
# ---------------------------------------------------------------------------


def test_dimensional_duckdb_writes_db_stem_siblings(tmp_path: Path) -> None:
    emit_dir = build_test_emit(_emit_subdir(tmp_path))
    db_path = tmp_path / "warehouse.duckdb"

    with open_emit(emit_dir) as emit:
        export_dimensional(
            emit,
            _dimensional_config(),
            db_path,
            "duckdb",
            None,
            discard_notice_sink,
            overlay=None,
            supplements=(),
        )

    assert db_path.exists()
    assert (tmp_path / "warehouse-dimensional-readme.md").exists()
    assert (tmp_path / "warehouse-dimensional-manifest.json").exists()


# ---------------------------------------------------------------------------
# The joins the dimensional README gives for a key into a type-2 dimension
# ---------------------------------------------------------------------------


def test_type2_key_joins_one_version_per_fact_under_each_readme_condition(
    tmp_path: Path,
) -> None:
    """The key alone meets every version of the fact's patient; each condition
    the README gives picks one: the current version, or the version holding
    the fact's own status.

    Guards against: the interval's upper bound dropped from the join (a fact
    then meets more than one version)."""
    emit_dir = _emit_subdir(tmp_path)
    build_recipe_emit(emit_dir)
    db_path = tmp_path / "wh.duckdb"
    with open_emit(emit_dir) as emit:
        report = export_dimensional(
            emit,
            _type2_key_config(),
            db_path,
            "duckdb",
            _resolve_anchor(emit),
            discard_notice_sink,
            overlay=None,
            supplements=(),
        )
    on_key = (
        "SELECT f.patient_id, f.status, d.status FROM fact_status_change AS f"
        " JOIN dim_patient AS d ON d.patient_id = f.patient_id"
    )

    with duckdb.connect(str(db_path), read_only=True) as conn:
        key_alone = conn.execute(on_key).fetchall()
        current = conn.execute(f"{on_key} AND d.valid_to IS NULL").fetchall()
        as_of_fact = conn.execute(
            f"{on_key} AND d.valid_from <= f.changed_at"
            " AND (f.changed_at < d.valid_to OR d.valid_to IS NULL)"
        ).fetchall()

    assert {t.name: t.row_count for t in report.tables} == {
        "dim_patient": 4,
        "fact_status_change": 4,
    }
    assert len(key_alone) == 10
    assert sorted(current) == [
        ("p001", "active", "discharged"),
        ("p001", "discharged", "discharged"),
        ("p001", "pending", "discharged"),
        ("p002", "pending", "pending"),
    ]
    assert sorted(as_of_fact) == [
        ("p001", "active", "active"),
        ("p001", "discharged", "discharged"),
        ("p001", "pending", "pending"),
        ("p002", "pending", "pending"),
    ]


# ---------------------------------------------------------------------------
# What the README and manifest say of a computed column
# ---------------------------------------------------------------------------


def _export_computed_columns(
    tmp_path: Path, config: ExportConfig, *, anchored: bool
) -> "dict[ColumnKey, tuple[str | None, str | None]]":
    """Export the computed-columns config over the spanning fixture as CSV and
    return the manifest's column docs, having checked the README states the
    same text for every column."""
    emit_dir = _emit_subdir(tmp_path)
    write_spanning(emit_dir, None)
    out_dir = tmp_path / "out"
    with open_emit(emit_dir) as emit:
        export_dimensional(
            emit,
            config,
            out_dir,
            "csv",
            _resolve_anchor(emit) if anchored else None,
            discard_notice_sink,
            overlay=None,
            supplements=(),
        )
    return agreed_column_docs(out_dir, "dimensional")


def test_computed_columns_carry_the_same_description_in_readme_and_manifest(
    tmp_path: Path,
) -> None:
    """Every fk, ordinal, elapsed and scd_window column is described; an
    elapsed's unit is its `unit`, none as an interval, and a raw bound's `ns`.
    A carried column keeps its source's text and a `null:` column has none."""
    docs = _export_computed_columns(tmp_path, computed_columns_config(), anchored=False)

    assert {key: docs[key] for key in COMPUTED_DOCS} == COMPUTED_DOCS
    assert docs[("fact_order_state", "changed")] == (
        "When the value took effect. It holds until the next change.",
        "ns",
    )
    assert docs[("fact_order_state", "note")] == (None, None)


def test_rendered_window_bounds_carry_no_unit(tmp_path: Path) -> None:
    """A bound rendered as a timestamp or as a date keeps its description and
    drops the raw instant's `ns`."""
    config = computed_columns_config()
    assert config.dimensional is not None
    config.dimensional.tables[0].columns.append(
        ColumnDecl.model_validate(
            {
                "name": "valid_to_day",
                "derived": {"scd_window": {"bound": "valid_to", "as": "date"}},
            }
        )
    )

    docs = _export_computed_columns(tmp_path, config, anchored=True)

    valid_to = COMPUTED_DOCS[("dim_customer", "valid_to")][0]
    assert docs[("dim_customer", "valid_from")] == (
        COMPUTED_DOCS[("dim_customer", "valid_from")][0],
        None,
    )
    assert docs[("dim_customer", "valid_to")] == (valid_to, None)
    assert docs[("dim_customer", "valid_to_day")] == (valid_to, None)


def test_author_description_wins_on_a_computed_column_and_the_unit_stays(
    tmp_path: Path,
) -> None:
    """The author's text replaces forge's on every computed mode; the unit of
    an elapsed and of a raw bound rides along."""
    authored = {key: f"The author's words on {key[1]}." for key in COMPUTED_DOCS}

    docs = _export_computed_columns(
        tmp_path, computed_columns_config(descriptions=authored), anchored=False
    )

    assert {key: docs[key] for key in COMPUTED_DOCS} == {
        key: (authored[key], unit) for key, (_, unit) in COMPUTED_DOCS.items()
    }


def test_date_ref_columns_keep_their_calendar_key_description(tmp_path: Path) -> None:
    """A `date_ref` beside computed columns, of an instant and of a version's
    bound, still reads as a calendar key and is no computed column."""
    data = computed_columns_config().model_dump(by_alias=True, exclude_none=True)
    data["date_dimension"] = {"from": "2024-01-01", "to": "2024-01-02"}
    tables = data["dimensional"]["tables"]
    tables[0]["columns"].append(
        {"name": "from_key", "date_ref": {"scd_window": "valid_from"}}
    )
    tables[2]["columns"].append(
        {"name": "changed_key", "date_ref": {"source": "sim_time"}}
    )

    docs = _export_computed_columns(
        tmp_path, ExportConfig.model_validate(data), anchored=True
    )

    assert docs[("dim_customer", "from_key")] == (
        "The day this version began, as `yyyymmdd`.",
        None,
    )
    assert docs[("fact_order_state", "changed_key")] == (
        "The day of `changed`, as `yyyymmdd`.",
        None,
    )


# ---------------------------------------------------------------------------
# Manifest fidelity: dimensional null keys, declared-keys base/source
# ---------------------------------------------------------------------------


def test_dimensional_manifest_entries_carry_null_keys(tmp_path: Path) -> None:
    """Dimensional carries no `declare_keys` field: every manifest entry's
    keys are null, csv or duckdb."""
    emit_dir = build_test_emit(_emit_subdir(tmp_path))
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    db_path = tmp_path / "wh.duckdb"

    with open_emit(emit_dir) as emit:
        export_dimensional(
            emit,
            _dimensional_config(),
            out_dir,
            "csv",
            None,
            discard_notice_sink,
            overlay=None,
            supplements=(),
        )
        export_dimensional(
            emit,
            _dimensional_config(),
            db_path,
            "duckdb",
            None,
            discard_notice_sink,
            overlay=None,
            supplements=(),
        )

    for manifest_path in (
        out_dir / "dimensional-manifest.json",
        tmp_path / "wh-dimensional-manifest.json",
    ):
        manifest = _read_json(manifest_path)
        entries = manifest["tables"]
        assert isinstance(entries, list)
        assert entries
        for entry in entries:
            assert entry["primary_key"] is None
            assert entry["unique"] is None


def test_derived_column_without_a_json_election_has_a_null_one(
    tmp_path: Path,
) -> None:
    """The embedded config spells a `derived` column's unset JSON election
    `json_keys`, null, and has no `json_precision`."""
    _export_computed_columns(tmp_path, computed_columns_config(), anchored=False)

    manifest: Any = _read_json(tmp_path / "out" / "dimensional-manifest.json")
    columns = manifest["config"]["dimensional"]["tables"][0]["columns"]
    (derived,) = (
        column["derived"] for column in columns if column["name"] == "valid_from"
    )
    json_fields = {key: derived[key] for key in derived if key.startswith("json_")}
    assert json_fields == {"json_keys": None}


@pytest.mark.parametrize("delivery", ["full", "next", "range"])
@pytest.mark.parametrize("fmt", ["csv", "duckdb"])
def test_manifest_claims_keys_in_duckdb_and_counts_rows_in_a_full_export(
    tmp_path: Path,
    fmt: Literal["csv", "duckdb"],
    delivery: Literal["full", "next", "range"],
) -> None:
    """Under `declare_keys`, a DuckDB manifest carries every table's keys, and
    a CSV one none, since nothing in a CSV holds them. A full export's manifest
    counts the table's rows; a portion's or a range's never passes its own
    count off as the table's."""
    emit_dir = build_base_keys_emit(_emit_subdir(tmp_path))
    out = tmp_path / ("wh.duckdb" if fmt == "duckdb" else "csv")
    config = ExportConfig(
        title="Test export",
        mode="base",
        base=BaseConfig(declare_keys=True),
        incremental=IncrementalConfig(sim_period_ns=DAY_NS),
    )

    report: ExportReport | None
    with open_emit(emit_dir) as emit:
        if delivery == "full":
            report = export_base(
                emit, config, out, fmt, None, discard_notice_sink, overlay=None
            )
        elif delivery == "next":
            report = export_incremental_next(
                emit, config, out, fmt, None, discard_notice_sink, None, ()
            ).report
        else:
            window = Window(index=None, start_ns=0, end_ns=DAY_NS, label="r")
            report = export_window(
                emit,
                config,
                out,
                fmt,
                None,
                window,
                None,
                discard_notice_sink,
                None,
                (),
            ).report

    assert report is not None
    manifest = _read_json(companion_artifact_paths(out, "base", fmt)[1])
    _assert_manifest_matches_report(manifest, report)
    keys = {
        entry["name"]: entry["primary_key"]
        for entry in cast("list[dict[str, Any]]", manifest["tables"])
    }
    assert keys == (
        {"patient": ["patient_key"], "doctor": ["doctor_key"]}
        if fmt == "duckdb"
        else {"patient": None, "doctor": None}
    )
    count = 1 if delivery == "full" else None
    assert {t.name: t.row_count for t in report.tables} == {
        "patient": count,
        "doctor": count,
    }


def test_source_declare_keys_duckdb_manifest_carries_keys(tmp_path: Path) -> None:
    """A declared-keys source duckdb export's manifest carries the resolved
    keys for the claimed table."""
    emit_dir = build_source_keys_emit(_emit_subdir(tmp_path))
    db_path = tmp_path / "wh.duckdb"

    with open_emit(emit_dir) as emit:
        anchor = _resolve_anchor(emit)
        report = export_source(
            emit,
            _source_keys_config(declare_keys=True),
            db_path,
            "duckdb",
            anchor,
            discard_notice_sink,
            overlay=None,
        )

    assert report.tables[0].keys is not None
    manifest = _read_json(tmp_path / "wh-source-manifest.json")
    _assert_manifest_matches_report(manifest, report)


# ---------------------------------------------------------------------------
# Overlay: note rendering, unknown-table refusal
# ---------------------------------------------------------------------------


def test_overlay_note_renders_into_its_table_section(tmp_path: Path) -> None:
    emit_dir = build_test_emit(_emit_subdir(tmp_path))
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    overlay = ReadmeOverlay(
        overview="Export-level overview.",
        table_notes={"dim_entity": "Custom note for dim_entity."},
    )

    with open_emit(emit_dir) as emit:
        export_dimensional(
            emit,
            _dimensional_config(),
            out_dir,
            "csv",
            None,
            discard_notice_sink,
            overlay=overlay,
            supplements=(),
        )

    readme = (out_dir / "dimensional-readme.md").read_text(encoding="utf-8")
    assert "Export-level overview." in readme
    heading_index = readme.index("### dim_entity")
    note_index = readme.index("Custom note for dim_entity.")
    assert heading_index < note_index


def test_overlay_unknown_table_raises_and_leaves_target_empty(tmp_path: Path) -> None:
    """An overlay `table:` slot naming a table the plan won't produce raises
    before any write -- no dataset, no companion artifacts."""
    emit_dir = build_test_emit(_emit_subdir(tmp_path))
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    overlay = ReadmeOverlay(overview=None, table_notes={"no_such_table": "note"})

    with (
        open_emit(emit_dir) as emit,
        pytest.raises(ReadmeOverlayUnknownTable),
    ):
        export_dimensional(
            emit,
            _dimensional_config(),
            out_dir,
            "csv",
            None,
            discard_notice_sink,
            overlay=overlay,
            supplements=(),
        )

    assert not any(out_dir.iterdir())


# ---------------------------------------------------------------------------
# Re-run byte-identity
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", ["csv", "duckdb"])
def test_rerun_is_byte_identical_for_both_artifacts(tmp_path: Path, fmt: str) -> None:
    emit_dir = build_test_emit(_emit_subdir(tmp_path))
    fmt_lit = cast("Literal['csv', 'duckdb']", fmt)

    def _run(run_dir: Path) -> tuple[bytes, bytes]:
        # A full export refuses a target an earlier run wrote: each run gets its own.
        out = run_dir / ("out" if fmt == "csv" else "wh.duckdb")
        with open_emit(emit_dir) as emit:
            export_dimensional(
                emit,
                _dimensional_config(),
                out,
                fmt_lit,
                None,
                discard_notice_sink,
                overlay=None,
                supplements=(),
            )
        if fmt == "csv":
            readme_path = out / "dimensional-readme.md"
            manifest_path = out / "dimensional-manifest.json"
        else:
            readme_path = run_dir / "wh-dimensional-readme.md"
            manifest_path = run_dir / "wh-dimensional-manifest.json"
        return readme_path.read_bytes(), manifest_path.read_bytes()

    first_readme, first_manifest = _run(tmp_path / "first")
    second_readme, second_manifest = _run(tmp_path / "second")

    assert first_readme == second_readme
    assert first_manifest == second_manifest
