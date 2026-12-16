"""Tests for windowed companion-artifact threading (incremental/driver.py
Phase 4): placement, whole-state rewrite, drained untouched, range's null
`next_window_index`, and an SCD-2 dim's view-named manifest entry.

Uses tmp_path for all IO. Builds minimal declared-type emits inline (each old
kind a listed-origin dimension type); base-mode fixtures reuse
`exporters.base._base_emits`, as `tests/incremental/test_driver.py` already
does for its base-mode dispatch tests.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Literal

import duckdb
import pytest
import yaml
from _support.computed_columns import (
    COMPUTED_DOCS,
    computed_columns_config,
    manifest_column_docs,
    readme_column_docs,
    readme_text,
)
from _support.emit_rows import history_row, structural_row
from _support.notices import discard_notice_sink
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column, write_emit
from _support.spanning import write_spanning

from exporters.base._base_emits import DAY_NS, build_base_test_emit
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import (
    ColumnDecl,
    DerivedSpec,
    DimensionalConfig,
    ExportConfig,
    IncrementalConfig,
    SourceDecl,
    TableDecl,
)
from fabulexa_forge.errors import IncrementalFingerprintMismatch
from fabulexa_forge.exporters.base.engine import export_base
from fabulexa_forge.exporters.companion.overlay import ReadmeOverlay
from fabulexa_forge.exporters.dimensional.engine import export_dimensional
from fabulexa_forge.incremental.driver import (
    IncrementalOutcome,
    export_incremental_next,
    export_window,
)
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.reader.emit import open_emit

# ---------------------------------------------------------------------------
# Config builders
# ---------------------------------------------------------------------------


def _base_config(sim_period_ns: int) -> ExportConfig:
    """A mode='base' config with a sim-time-regime incremental block."""
    return ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "base",
            "incremental": {"sim_period_ns": sim_period_ns},
        }
    )


def _type1_dim_config(sim_period_ns: int) -> ExportConfig:
    """A one-table type-1 dim dimensional config with a sim-time incremental
    block, over `_build_gap_window_emit`'s `entity` kind."""
    return ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "dimensional",
            "incremental": {"sim_period_ns": sim_period_ns},
            "dimensional": {
                "tables": [
                    {
                        "name": "dim_entity",
                        "role": "dim",
                        "scd": "type1",
                        "source": {"grain": "records", "kind": "entity"},
                        "key": ["id"],
                        "columns": [
                            {"name": "id", "from": "record_id"},
                            {"name": "name", "from": "prop__name"},
                        ],
                    }
                ]
            },
        }
    )


def _scd2_config(sim_period_ns: int) -> ExportConfig:
    """A one-table SCD-2 (with valid_to) dimensional config over
    `_build_scd2_emit`'s `actor` kind."""
    return ExportConfig(
        title="Test export",
        mode="dimensional",
        incremental=IncrementalConfig(sim_period_ns=sim_period_ns),
        dimensional=DimensionalConfig(
            tables=[
                TableDecl(
                    name="dim_actor",
                    role="dim",
                    scd="type2",
                    source=SourceDecl(grain="records", kind="actor"),
                    key=["id", "valid_from"],
                    columns=[
                        ColumnDecl(name="id", **{"from": "record_id"}),
                        ColumnDecl(name="status", **{"from": "prop__status"}),
                        ColumnDecl(
                            name="valid_from",
                            derived=DerivedSpec(scd_window="valid_from"),
                        ),
                        ColumnDecl(
                            name="valid_to",
                            derived=DerivedSpec(scd_window="valid_to"),
                        ),
                    ],
                )
            ]
        ),
    )


# ---------------------------------------------------------------------------
# Emit builders
# ---------------------------------------------------------------------------

_LISTED = OriginDecl("listed", "listed")

_ENTITY = TypeDecl(
    name="entity",
    role="dimension",
    origins=(_LISTED,),
    properties=(
        prop_column(
            "prop__name", "VARCHAR", history_tracked=False, temporal_class="constant"
        ),
    ),
)

_ACTOR = TypeDecl(
    name="actor",
    role="dimension",
    origins=(_LISTED,),
    properties=(
        prop_column(
            "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
        ),
    ),
)


def _trunk(slice_at: int) -> tuple[dict[str, object], ...]:
    """The single trunk branch, sliced at `slice_at`."""
    return (
        {"fork_path": "trunk", "parent": None, "slice_at": slice_at, "replication": ""},
    )


def _build_gap_window_emit(tmp_path: Path) -> Path:
    """Build a type-1-dim emit whose window 1 (`[100, 200)`) carries no
    mutations: e001 mutates at 10, e002 at 210."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_emit(
        emit_dir,
        types=(_ENTITY,),
        rows={
            "records__entity": [
                {
                    **structural_row("e001", 0, 10, 10, "listed", None),
                    "prop__name": "Alice",
                },
                {
                    **structural_row("e002", 1, 210, 210, "listed", None),
                    "prop__name": "Carol",
                },
            ]
        },
        branches=_trunk(300),
    )
    return emit_dir


def _build_scd2_emit(tmp_path: Path) -> Path:
    """Build an SCD-2 actor emit: 3 status changes (sim_time 10/20/30)."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_emit(
        emit_dir,
        types=(_ACTOR,),
        rows={
            "records__actor": [
                {
                    **structural_row("a001", 0, 0, 30, "listed", None),
                    "prop__status": "discharged",
                }
            ],
            "history": [
                history_row("actor", "a001", "status", sim_time, state)
                for sim_time, state in [
                    (10, "admitted"),
                    (20, "under_treatment"),
                    (30, "discharged"),
                ]
            ],
        },
        branches=_trunk(100),
    )
    return emit_dir


# ---------------------------------------------------------------------------
# Shared assertions
# ---------------------------------------------------------------------------


def _read_json(path: Path) -> dict[str, object]:
    """Parse a JSON artifact file."""
    return json.loads(path.read_text(encoding="utf-8"))


def _assert_row_counts_are_none(manifest: dict[str, object]) -> None:
    """Every `tables` entry in a windowed manifest carries `row_count: null`."""
    entries = manifest["tables"]
    assert isinstance(entries, list)
    assert entries
    for entry in entries:
        assert entry["row_count"] is None


# ---------------------------------------------------------------------------
# --next window 0: artifacts at the output root, never in the drop dir
# ---------------------------------------------------------------------------


def test_next_csv_window0_artifacts_at_root_not_in_drop_dir(tmp_path: Path) -> None:
    emit_dir = build_base_test_emit(tmp_path)
    config = _base_config(sim_period_ns=2 * DAY_NS)
    out = tmp_path / "drops"

    with open_emit(emit_dir) as emit:
        outcome = export_incremental_next(
            emit,
            config,
            out,
            "csv",
            None,
            discard_notice_sink,
            overlay=None,
            supplements=(),
        )

    assert outcome.status == "emitted"
    assert outcome.window is not None
    label = outcome.window.label

    assert (out / "base-readme.md").exists()
    assert (out / "base-manifest.json").exists()
    assert not (out / label / "base-readme.md").exists()
    assert not (out / label / "base-manifest.json").exists()

    manifest = _read_json(out / "base-manifest.json")
    assert manifest["incremental"] == {
        "regime": "sim_time",
        "label": label,
        "next_window_index": 1,
    }
    _assert_row_counts_are_none(manifest)


# ---------------------------------------------------------------------------
# Second --next: whole-state rewrite, next_window_index advances
# ---------------------------------------------------------------------------


def test_second_next_rewrites_artifacts_whole_state(tmp_path: Path) -> None:
    """The manifest's `next_window_index` advances, and an overlay note added
    only on the second call proves the README rewrite is whole-state, not
    incremental."""
    emit_dir = build_base_test_emit(tmp_path)
    config = _base_config(sim_period_ns=2 * DAY_NS)
    out = tmp_path / "drops"
    overlay = ReadmeOverlay(overview=None, table_notes={"patient": "Added mid-drip."})

    with open_emit(emit_dir) as emit:
        export_incremental_next(
            emit,
            config,
            out,
            "csv",
            None,
            discard_notice_sink,
            overlay=None,
            supplements=(),
        )
        manifest0_bytes = (out / "base-manifest.json").read_bytes()
        readme0_bytes = (out / "base-readme.md").read_bytes()

        outcome1 = export_incremental_next(
            emit,
            config,
            out,
            "csv",
            None,
            discard_notice_sink,
            overlay=overlay,
            supplements=(),
        )

    assert outcome1.status == "emitted"
    manifest1 = _read_json(out / "base-manifest.json")
    assert manifest1["incremental"]["next_window_index"] == 2
    assert (out / "base-manifest.json").read_bytes() != manifest0_bytes

    readme1_bytes = (out / "base-readme.md").read_bytes()
    assert readme1_bytes != readme0_bytes
    assert "Added mid-drip." in readme1_bytes.decode("utf-8")


# ---------------------------------------------------------------------------
# A title changed mid-drip: presentation only, carried by the next window
# ---------------------------------------------------------------------------


def _next_titled(
    emit_dir: Path, out: Path, fmt: Literal["csv", "duckdb"], title: str, table: str
) -> IncrementalOutcome:
    """One `--next` of the type-1 dim config under `title`, its table named
    `table`."""
    config = _type1_dim_config(sim_period_ns=100).model_copy(update={"title": title})
    assert config.dimensional is not None
    config.dimensional.tables[0].name = table
    with open_emit(emit_dir) as emit:
        return export_incremental_next(
            emit,
            config,
            out,
            fmt,
            None,
            discard_notice_sink,
            overlay=None,
            supplements=(),
        )


@pytest.mark.parametrize(
    ("fmt", "out_name", "companion_stem"),
    [("csv", "drops", "drops/dimensional"), ("duckdb", "wh.duckdb", "wh-dimensional")],
)
def test_title_changed_between_windows_is_carried_and_never_a_mismatch(
    tmp_path: Path,
    fmt: Literal["csv", "duckdb"],
    out_name: str,
    companion_stem: str,
) -> None:
    """The second window runs under the new title and both companions carry
    it; a changed table name beside a new title is still a mismatch, and
    leaves the companions as they were."""
    emit_dir = _build_gap_window_emit(tmp_path)
    out = tmp_path / out_name

    def companion_titles() -> tuple[str, object]:
        readme = (tmp_path / f"{companion_stem}-readme.md").read_text(encoding="utf-8")
        manifest = _read_json(tmp_path / f"{companion_stem}-manifest.json")
        return readme.splitlines()[0], manifest["title"]

    first = _next_titled(emit_dir, out, fmt, "First name", "dim_entity")
    assert first.status == "emitted"
    assert companion_titles() == ("# First name", "First name")

    second = _next_titled(emit_dir, out, fmt, "Second name", "dim_entity")
    assert second.status == "emitted"
    assert companion_titles() == ("# Second name", "Second name")

    with pytest.raises(IncrementalFingerprintMismatch):
        _next_titled(emit_dir, out, fmt, "Third name", "dim_renamed")
    assert companion_titles() == ("# Second name", "Second name")


# ---------------------------------------------------------------------------
# Empty window: artifacts rewritten like any emitting window
# ---------------------------------------------------------------------------


def test_empty_window_artifacts_still_rewritten(tmp_path: Path) -> None:
    """Window 1 ([100, 200)) carries no mutations, yet is emitted and its
    artifacts are rewritten -- the incremental block alone changes."""
    emit_dir = _build_gap_window_emit(tmp_path)
    config = _type1_dim_config(sim_period_ns=100)
    db_path = tmp_path / "wh.duckdb"

    with open_emit(emit_dir) as emit:
        o0 = export_incremental_next(
            emit,
            config,
            db_path,
            "duckdb",
            None,
            discard_notice_sink,
            overlay=None,
            supplements=(),
        )
        manifest0_bytes = (tmp_path / "wh-dimensional-manifest.json").read_bytes()

        o1 = export_incremental_next(
            emit,
            config,
            db_path,
            "duckdb",
            None,
            discard_notice_sink,
            overlay=None,
            supplements=(),
        )

    assert o0.status == "emitted"
    assert o1.status == "emitted"
    assert o1.window is not None and o1.window.index == 1

    manifest1 = _read_json(tmp_path / "wh-dimensional-manifest.json")
    assert manifest1["incremental"]["next_window_index"] == 2
    assert (tmp_path / "wh-dimensional-manifest.json").read_bytes() != manifest0_bytes


# ---------------------------------------------------------------------------
# Drained: exit path untouched
# ---------------------------------------------------------------------------


def test_drained_leaves_both_artifacts_untouched(tmp_path: Path) -> None:
    emit_dir = build_base_test_emit(tmp_path)
    config = _base_config(sim_period_ns=2 * DAY_NS)
    db_path = tmp_path / "wh.duckdb"

    with open_emit(emit_dir) as emit:
        while True:
            outcome = export_incremental_next(
                emit,
                config,
                db_path,
                "duckdb",
                None,
                discard_notice_sink,
                overlay=None,
                supplements=(),
            )
            if outcome.status == "drained":
                break

        manifest_before = (tmp_path / "wh-base-manifest.json").read_bytes()
        readme_before = (tmp_path / "wh-base-readme.md").read_bytes()

        drained_again = export_incremental_next(
            emit,
            config,
            db_path,
            "duckdb",
            None,
            discard_notice_sink,
            overlay=None,
            supplements=(),
        )

    assert drained_again.status == "drained"
    assert drained_again.window is None
    assert drained_again.report is None
    assert (tmp_path / "wh-base-manifest.json").read_bytes() == manifest_before
    assert (tmp_path / "wh-base-readme.md").read_bytes() == readme_before


# ---------------------------------------------------------------------------
# --from/--to range: artifacts written with next_window_index: null
# ---------------------------------------------------------------------------


def test_range_writes_null_next_window_index(tmp_path: Path) -> None:
    emit_dir = build_base_test_emit(tmp_path)
    config = ExportConfig(title="Test export", mode="base")
    out = tmp_path / "range_out"
    window = Window(index=None, start_ns=0, end_ns=DAY_NS, label="r_ns0_dayNS")

    with open_emit(emit_dir) as emit:
        windowed_export = export_window(
            emit,
            config,
            out,
            "csv",
            None,
            window,
            None,
            discard_notice_sink,
            overlay=None,
            supplements=(),
        )

    assert "patient" in {t.name for t in windowed_export.report.tables}
    manifest = _read_json(out / "base-manifest.json")
    assert manifest["incremental"] == {
        "regime": "sim_time",
        "label": "r_ns0_dayNS",
        "next_window_index": None,
    }
    _assert_row_counts_are_none(manifest)


# ---------------------------------------------------------------------------
# What a windowed export's README says of its period and its folders
# ---------------------------------------------------------------------------

_FOLDERS_NOTE = (
    "The data comes in one folder per period, in the order of the folders' names."
    " Each table says below how to put its folders together."
)
_DELIVERY_RECORDS_NOTE = (
    "The tables `_export_meta` and `_export_windows` only record the deliveries."
)


def _assert_windowed_readme(
    path: Path, coverage: str, notes: set[str], under_heading: str
) -> None:
    """The README's coverage line, which of the two `--next` notes it holds, an
    index without counts, and what stands between the table's heading and its
    first column."""
    readme = path.read_text(encoding="utf-8")
    blocks = readme.split("\n\n")
    assert blocks[1] == f"{coverage} 1 table, listed under [Tables](#tables)."
    assert {_FOLDERS_NOTE, _DELIVERY_RECORDS_NOTE} & set(blocks) == notes
    assert (
        "\n\n| Table | Type |\n| --- | --- |\n"
        "| [`patient`](#patient) | Every record |\n\n"
        f"### patient\n\n{under_heading}- `patient_key` (BIGINT)"
    ) in readme


@pytest.mark.parametrize(
    ("fmt", "out_name", "readme_name", "note", "under_heading"),
    [
        pytest.param(
            "csv",
            "drops",
            "drops/base-readme.md",
            _FOLDERS_NOTE,
            "Each folder holds this table whole: use the newest one.\n\n",
            id="csv",
        ),
        pytest.param(
            "duckdb",
            "wh.duckdb",
            "wh-base-readme.md",
            _DELIVERY_RECORDS_NOTE,
            "",
            id="duckdb",
        ),
    ],
)
def test_next_readme_tells_what_the_target_holds_so_far(
    tmp_path: Path,
    fmt: Literal["csv", "duckdb"],
    out_name: str,
    readme_name: str,
    note: str,
    under_heading: str,
) -> None:
    """After two daily windows of a five-day emit the README covers both, from
    the start of the data. CSV tells how to put the folders together; DuckDB
    names its two delivery tables instead."""
    emit_dir = build_base_test_emit(tmp_path)
    config = ExportConfig(
        title="Test export", mode="base", incremental=IncrementalConfig(period="day")
    )

    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        for _window in range(2):
            export_incremental_next(
                emit,
                config,
                tmp_path / out_name,
                fmt,
                anchor,
                discard_notice_sink,
                overlay=None,
                supplements=(),
            )

    _assert_windowed_readme(
        tmp_path / readme_name,
        "Covers 2024-01-01 00:00 to 2024-01-03 00:00 so far (UTC).",
        {note},
        under_heading,
    )


def test_range_readme_tells_of_its_own_period(tmp_path: Path) -> None:
    """A range's README gives the range's own bounds and says its table is whole
    at the period's end, with neither `--next` note."""
    emit_dir = build_base_test_emit(tmp_path)
    out = tmp_path / "range_out"

    with open_emit(emit_dir) as emit:
        export_window(
            emit,
            ExportConfig(title="Test export", mode="base"),
            out,
            "csv",
            resolve_effective_anchor(emit.sidecar.runtime(), None, None, None),
            Window(index=None, start_ns=DAY_NS, end_ns=2 * DAY_NS, label="r"),
            None,
            discard_notice_sink,
            overlay=None,
            supplements=(),
        )

    _assert_windowed_readme(
        out / "base-readme.md",
        "Holds one period, 2024-01-02 00:00 to 2024-01-03 00:00 (UTC).",
        set(),
        "Holds every row, as it stood at the end of this period.\n\n",
    )


def test_next_duckdb_file_holds_the_delivery_tables_its_readme_names(
    tmp_path: Path,
) -> None:
    """The note on the delivery tables names the two the file holds beside the
    export's own."""
    emit_dir = build_base_test_emit(tmp_path)
    db_path = tmp_path / "wh.duckdb"

    with open_emit(emit_dir) as emit:
        export_incremental_next(
            emit,
            _base_config(sim_period_ns=2 * DAY_NS),
            db_path,
            "duckdb",
            None,
            discard_notice_sink,
            overlay=None,
            supplements=(),
        )

    readme = (tmp_path / "wh-base-readme.md").read_text(encoding="utf-8")
    (note,) = re.findall(r"^The tables .* only record the deliveries\.$", readme, re.M)
    with duckdb.connect(str(db_path), read_only=True) as conn:
        held = {name for (name,) in conn.execute("SHOW TABLES").fetchall()}
    assert held - {"patient"} == set(re.findall(r"`([^`]+)`", note))


_DRIP_DIMENSIONAL = """
title: Test export
mode: dimensional
incremental: {sim_period_ns: 40}
dimensional:
  tables:
    - name: dim_customer
      role: dim
      scd: type2
      source: {grain: records, kind: customer}
      key: [customer_id, valid_from]
      columns:
        - {name: customer_id, from: record_id}
        - {name: loyalty, from: prop__state__loyalty}
        - {name: valid_from, derived: {scd_window: valid_from}}
        - {name: valid_to, derived: {scd_window: valid_to}}
    - name: dim_courier
      role: dim
      scd: type1
      source: {grain: records, kind: courier}
      key: [courier_id]
      columns:
        - {name: courier_id, from: record_id}
    - name: fact_parcel
      role: fact
      source: {grain: records, kind: parcel}
      key: [parcel_id]
      columns:
        - {name: parcel_id, from: record_id}
"""
_DRIP_SOURCE = """
title: Test export
mode: source
incremental: {period: day}
source:
  tables:
    - {name: customers, kind: customer}
  events: {name: changes, sources: [{kind: customer}]}
"""


@pytest.mark.parametrize(
    ("config_text", "anchored", "deliveries"),
    [
        pytest.param(
            _DRIP_DIMENSIONAL,
            False,
            {
                "dim_customer": (
                    "upsert",
                    "Each folder holds the rows new or changed in its period: for each"
                    " `customer_id` and `valid_from`, keep the rows from the newest"
                    " folder that has it.",
                ),
                "dim_courier": (
                    "replace",
                    "Each folder holds this table whole: use the newest one.",
                ),
                "fact_parcel": (
                    "append",
                    "Each folder holds one period's new rows: read all the folders"
                    " together.",
                ),
            },
            id="dimensional",
        ),
        pytest.param(
            _DRIP_SOURCE,
            True,
            {
                "customers": (
                    "replace",
                    "Each folder holds this table whole: use the newest one.",
                ),
                "changes": (
                    "append",
                    "Each folder holds one period's new rows: read all the folders"
                    " together.",
                ),
            },
            id="source",
        ),
    ],
)
def test_next_csv_readme_tells_how_to_put_each_table_together(
    tmp_path: Path,
    config_text: str,
    anchored: bool,
    deliveries: dict[str, tuple[str, str]],
) -> None:
    """Each table's section carries the one delivery line of the way the window
    was written. Source mode upserts no table."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_spanning(emit_dir, None)
    config = ExportConfig.model_validate(yaml.safe_load(config_text))
    out = tmp_path / "drops"

    with open_emit(emit_dir) as emit:
        runtime = emit.sidecar.runtime()
        outcome = export_incremental_next(
            emit,
            config,
            out,
            "csv",
            resolve_effective_anchor(runtime, None, None, None) if anchored else None,
            discard_notice_sink,
            overlay=None,
            supplements=(),
        )

    assert outcome.report is not None
    modes = {table.name: table.write_mode for table in outcome.report.tables}
    readme = (out / f"{config.mode}-readme.md").read_text(encoding="utf-8")
    sections = (part.split("\n", 1) for part in readme.split("\n### ")[1:])
    assert {
        name: (modes[name], *re.findall(r"^Each folder holds .*$", body, re.M))
        for name, body in sections
    } == deliveries


def test_readme_coverage_line_in_a_rebased_zone_cut_to_the_minute(
    tmp_path: Path,
) -> None:
    """A full export rebased to New York at `grain: minute` gives its period on
    that wall clock, an hour later at the end for the change to summer time
    between, and says how its times are cut."""
    emit_dir = build_base_test_emit(tmp_path)
    out = tmp_path / "out"
    config = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "base",
            "rebase": {
                "base_date": "2024-03-08T00:00:00",
                "timezone": "America/New_York",
                "grain": "minute",
            },
        }
    )

    with open_emit(emit_dir) as emit:
        export_base(
            emit,
            config,
            out,
            "csv",
            resolve_effective_anchor(emit.sidecar.runtime(), config.rebase, None, None),
            discard_notice_sink,
            overlay=None,
        )

    assert (out / "base-readme.md").read_text(encoding="utf-8").split("\n\n")[1] == (
        "Covers 2024-03-08 00:00 to 2024-03-13 01:00 (America/New_York). Times are cut"
        " to the minute. 1 table, listed under [Tables](#tables)."
    )


# ---------------------------------------------------------------------------
# Computed columns: a window's descriptions are the full export's
# ---------------------------------------------------------------------------


def test_windowed_exports_describe_computed_columns_as_the_full_export(
    tmp_path: Path,
) -> None:
    """A `--next` window and a range state every computed column's description
    and unit, in README and manifest, as the full export does."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_spanning(emit_dir, None)
    full, drip, ranged = tmp_path / "full", tmp_path / "drip", tmp_path / "ranged"

    with open_emit(emit_dir) as emit:
        export_dimensional(
            emit,
            computed_columns_config(),
            full,
            "csv",
            None,
            discard_notice_sink,
            overlay=None,
            supplements=(),
        )
        export_incremental_next(
            emit,
            computed_columns_config(sim_period_ns=40),
            drip,
            "csv",
            None,
            discard_notice_sink,
            overlay=None,
            supplements=(),
        )
        export_window(
            emit,
            computed_columns_config(),
            ranged,
            "csv",
            None,
            Window(index=None, start_ns=0, end_ns=50, label="r_ns0_ns50"),
            None,
            discard_notice_sink,
            overlay=None,
            supplements=(),
        )

    expected = manifest_column_docs(full / "dimensional-manifest.json")
    assert {key: expected[key] for key in COMPUTED_DOCS} == COMPUTED_DOCS
    for out in (drip, ranged):
        assert manifest_column_docs(out / "dimensional-manifest.json") == expected
        assert readme_column_docs(out / "dimensional-readme.md") == {
            key: readme_text(*doc) for key, doc in expected.items()
        }


# ---------------------------------------------------------------------------
# Duckdb windowed: <db-stem>-<mode>-* siblings, rewritten per emitting window
# ---------------------------------------------------------------------------


def test_duckdb_windowed_writes_db_stem_siblings_and_rewrites(tmp_path: Path) -> None:
    emit_dir = build_base_test_emit(tmp_path)
    config = _base_config(sim_period_ns=2 * DAY_NS)
    db_path = tmp_path / "wh.duckdb"

    with open_emit(emit_dir) as emit:
        export_incremental_next(
            emit,
            config,
            db_path,
            "duckdb",
            None,
            discard_notice_sink,
            overlay=None,
            supplements=(),
        )
        manifest0_bytes = (tmp_path / "wh-base-manifest.json").read_bytes()

        outcome1 = export_incremental_next(
            emit,
            config,
            db_path,
            "duckdb",
            None,
            discard_notice_sink,
            overlay=None,
            supplements=(),
        )

    assert (tmp_path / "wh-base-readme.md").exists()
    assert (tmp_path / "wh-base-manifest.json").exists()
    assert outcome1.status == "emitted"
    assert (tmp_path / "wh-base-manifest.json").read_bytes() != manifest0_bytes


# ---------------------------------------------------------------------------
# SCD-2 dim under incremental: one manifest entry under the view name
# ---------------------------------------------------------------------------
