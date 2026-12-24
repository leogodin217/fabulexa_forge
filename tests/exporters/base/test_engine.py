"""Tests for build_base_query_specs and export_base.

Full-export cases (`window=None`, no `slice_at`) pass every spec
write_mode='create' with no companion view. `slice_at` cases confirm the
horizon threaded to the render is `slice_at + 1`; windowed cases confirm the
horizon is `window.end_ns` and every spec is write_mode='replace'. Multi-kind
cases confirm deterministic sidecar-declaration order and that a 0-row kind
is still compiled and written, never dropped.
"""

from __future__ import annotations

import csv
from pathlib import Path

import duckdb
import pytest
from _support.duckdb_introspect import constraint_types
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.spanning import write_spanning

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import BaseConfig, BaseRenderDecl, ExportConfig
from fabulexa_forge.derivations.guard import require_single_branch
from fabulexa_forge.errors import TemporalRenderRequiresAnchor
from fabulexa_forge.exporters.base.engine import build_base_query_specs, export_base
from fabulexa_forge.exporters.base.plan import build_base_plan
from fabulexa_forge.exporters.base.renders import build_base_render_sql
from fabulexa_forge.exporters.query_spec import (
    NOTICE_KEYS_NOT_DECLARABLE_CSV,
    QuerySpec,
)
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.reader.emit import open_emit

from ._base_emits import (
    DAY_NS,
    build_base_keys_emit,
    build_base_render_election_emit,
    build_base_test_emit,
    build_multi_kind_base_emit,
)

_BASE_CONFIG = ExportConfig(title="Test export", mode="base")


# ---------------------------------------------------------------------------
# Full export (window=None, no slice_at)
# ---------------------------------------------------------------------------


def test_build_base_query_specs_full_export_write_mode(tmp_path: Path) -> None:
    """Every full-export spec is write_mode='create' with no companion view."""
    emit_dir = build_base_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        specs = build_base_query_specs(
            emit, _BASE_CONFIG, None, None, notice_sink=discard_notice_sink
        )

    assert specs
    for spec in specs:
        assert isinstance(spec, QuerySpec)
        assert spec.write_mode == "create"


def test_export_base_anchor_none_succeeds(tmp_path: Path) -> None:
    """export_base with anchor=None succeeds — base has no anchor-required gate."""
    emit_dir = build_base_test_emit(tmp_path)
    out_path = tmp_path / "out.duckdb"
    with open_emit(emit_dir) as emit:
        report = export_base(
            emit,
            _BASE_CONFIG,
            out_path,
            "duckdb",
            None,
            notice_sink=discard_notice_sink,
            overlay=None,
        )

    assert {t.name: t.row_count for t in report.tables} == {"patient": 3}


# ---------------------------------------------------------------------------
# slice_at: horizon = slice_at + 1
# ---------------------------------------------------------------------------


def test_build_base_query_specs_slice_at_horizon_is_slice_at_plus_one(
    tmp_path: Path,
) -> None:
    """slice_at: T with window=None renders at horizon T + 1."""
    emit_dir = build_base_test_emit(tmp_path)
    config = ExportConfig(
        title="Test export", mode="base", base=BaseConfig(slice_at=2 * DAY_NS)
    )
    with open_emit(emit_dir) as emit:
        specs = build_base_query_specs(
            emit, config, None, None, notice_sink=discard_notice_sink
        )

        fork_path = require_single_branch(emit.sidecar)
        plan = build_base_plan(
            emit.sidecar, config.base, notice_sink=discard_notice_sink
        )
        spec = next(t for t in plan.tables if t.kind == "patient")
        expected_sql = build_base_render_sql(
            emit.sidecar, fork_path, spec, None, 2 * DAY_NS + 1, copied=False
        )

    by_table = {s.table_name: s for s in specs}
    assert by_table["patient"].sql == expected_sql
    assert by_table["patient"].write_mode == "create"


# ---------------------------------------------------------------------------
# window set: horizon = window.end_ns, write_mode='replace'
# ---------------------------------------------------------------------------


def test_build_base_query_specs_windowed_horizon_and_write_mode(tmp_path: Path) -> None:
    """A windowed compile renders at window.end_ns and tags every spec 'replace'."""
    emit_dir = build_base_test_emit(tmp_path)
    window = Window(index=0, start_ns=0, end_ns=3 * DAY_NS, label="w0")
    with open_emit(emit_dir) as emit:
        specs = build_base_query_specs(
            emit, _BASE_CONFIG, None, window, notice_sink=discard_notice_sink
        )

        fork_path = require_single_branch(emit.sidecar)
        plan = build_base_plan(emit.sidecar, None, notice_sink=discard_notice_sink)
        spec = next(t for t in plan.tables if t.kind == "patient")
        expected_sql = build_base_render_sql(
            emit.sidecar, fork_path, spec, None, 3 * DAY_NS, copied=False
        )

    assert len(specs) == 1
    assert specs[0].sql == expected_sql
    assert specs[0].write_mode == "replace"


# ---------------------------------------------------------------------------
# Multi-kind: deterministic order, 0-row kind still emitted
# ---------------------------------------------------------------------------


def test_build_base_query_specs_deterministic_sidecar_order(tmp_path: Path) -> None:
    """One QuerySpec per surviving kind, in sidecar table-declaration order."""
    emit_dir = build_multi_kind_base_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        specs = build_base_query_specs(
            emit, _BASE_CONFIG, None, None, notice_sink=discard_notice_sink
        )

    assert [spec.table_name for spec in specs] == ["doctor", "patient"]


def test_export_base_zero_row_kind_still_emitted(tmp_path: Path) -> None:
    """A kind whose table materializes no rows is still emitted, never dropped."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_spanning(emit_dir, None)

    duckdb_out = tmp_path / "out.duckdb"
    csv_out = tmp_path / "csv_out"
    csv_out.mkdir()
    with open_emit(emit_dir) as emit:
        duckdb_report = export_base(
            emit,
            _BASE_CONFIG,
            duckdb_out,
            "duckdb",
            None,
            notice_sink=discard_notice_sink,
            overlay=None,
        )
        csv_report = export_base(
            emit,
            _BASE_CONFIG,
            csv_out,
            "csv",
            None,
            notice_sink=discard_notice_sink,
            overlay=None,
        )

    assert {t.name: t.row_count for t in duckdb_report.tables}["engine__pairing"] == 0
    assert {t.name: t.row_count for t in csv_report.tables}["engine__pairing"] == 0

    out_conn = duckdb.connect(str(duckdb_out), read_only=True)
    try:
        assert out_conn.execute(
            'SELECT COUNT(*) FROM "engine__pairing"'
        ).fetchone() == (0,)
    finally:
        out_conn.close()

    pairing_csv = csv_out / "engine__pairing.csv"
    assert pairing_csv.exists()
    with pairing_csv.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
    assert len(rows) == 1  # header row only


# ---------------------------------------------------------------------------
# export_base: duckdb / csv full-format dispatch
# ---------------------------------------------------------------------------


def test_export_base_duckdb_writes_one_table_per_kind(tmp_path: Path) -> None:
    """export_base(fmt='duckdb') writes one table per kind and returns row counts."""
    emit_dir = build_base_test_emit(tmp_path)
    out_path = tmp_path / "out.duckdb"
    with open_emit(emit_dir) as emit:
        report = export_base(
            emit,
            _BASE_CONFIG,
            out_path,
            "duckdb",
            None,
            notice_sink=discard_notice_sink,
            overlay=None,
        )

    assert {t.name: t.row_count for t in report.tables} == {"patient": 3}
    out_conn = duckdb.connect(str(out_path), read_only=True)
    try:
        actual = out_conn.execute('SELECT COUNT(*) FROM "patient"').fetchone()
        assert actual is not None
        assert actual[0] == 3
    finally:
        out_conn.close()


def test_export_base_csv_writes_one_file_per_kind(tmp_path: Path) -> None:
    """export_base(fmt='csv') writes one <table>.csv per output table."""
    emit_dir = build_base_test_emit(tmp_path)
    out_dir = tmp_path / "csv_out"
    out_dir.mkdir()
    with open_emit(emit_dir) as emit:
        report = export_base(
            emit,
            _BASE_CONFIG,
            out_dir,
            "csv",
            None,
            notice_sink=discard_notice_sink,
            overlay=None,
        )

    assert {t.name: t.row_count for t in report.tables} == {"patient": 3}
    csv_path = out_dir / "patient.csv"
    assert csv_path.exists()
    with csv_path.open(newline="", encoding="utf-8") as fh:
        data_rows = list(csv.reader(fh))[1:]  # drop the header row
    assert len(data_rows) == 3


# ---------------------------------------------------------------------------
# declare_keys
# ---------------------------------------------------------------------------


def test_build_base_query_specs_declare_keys_absent_all_unkeyed(
    tmp_path: Path,
) -> None:
    """declare_keys absent -> every spec's keys is None."""
    emit_dir = build_base_keys_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        specs = build_base_query_specs(
            emit, _BASE_CONFIG, None, None, notice_sink=discard_notice_sink
        )
    assert specs
    assert all(spec.keys is None for spec in specs)


def test_build_base_query_specs_declare_keys_false_all_unkeyed(
    tmp_path: Path,
) -> None:
    """declare_keys: false -> every spec's keys is None, same as absent."""
    emit_dir = build_base_keys_emit(tmp_path)
    config = ExportConfig(
        title="Test export", mode="base", base=BaseConfig(declare_keys=False)
    )
    with open_emit(emit_dir) as emit:
        specs = build_base_query_specs(
            emit, config, None, None, notice_sink=discard_notice_sink
        )
    assert specs
    assert all(spec.keys is None for spec in specs)


def test_build_base_query_specs_declare_keys_true_every_spec_keyed(
    tmp_path: Path,
) -> None:
    """declare_keys: true -> every spec carries resolved keys (claimed or
    identity-only)."""
    emit_dir = build_base_keys_emit(tmp_path)
    config = ExportConfig(
        title="Test export", mode="base", base=BaseConfig(declare_keys=True)
    )
    with open_emit(emit_dir) as emit:
        specs = build_base_query_specs(
            emit, config, None, None, notice_sink=discard_notice_sink
        )
    by_table = {spec.table_name: spec for spec in specs}
    assert by_table["patient"].keys is not None
    assert by_table["patient"].keys.unique == (("id",), ("presentation_id",))
    assert by_table["doctor"].keys is not None
    assert by_table["doctor"].keys.unique == (("id",),)


def test_build_base_query_specs_declare_keys_windowed_matches_full(
    tmp_path: Path,
) -> None:
    """A windowed compile's declared keys equal the full-export declaration."""
    emit_dir = build_base_keys_emit(tmp_path)
    config = ExportConfig(
        title="Test export", mode="base", base=BaseConfig(declare_keys=True)
    )
    window = Window(index=0, start_ns=0, end_ns=3 * DAY_NS, label="w0")
    with open_emit(emit_dir) as emit:
        full_specs = build_base_query_specs(
            emit, config, None, None, notice_sink=discard_notice_sink
        )
        windowed_specs = build_base_query_specs(
            emit, config, None, window, notice_sink=discard_notice_sink
        )
    full_keys = {s.table_name: s.keys for s in full_specs}
    windowed_keys = {s.table_name: s.keys for s in windowed_specs}
    assert full_keys == windowed_keys


def test_build_base_query_specs_declare_keys_true_resolves_under_csv(
    tmp_path: Path,
) -> None:
    """Keys are still resolved at compile under a CSV-destined config —
    resolution and the strict accessor run regardless of fmt."""
    emit_dir = build_base_keys_emit(tmp_path)
    config = ExportConfig(
        title="Test export", mode="base", base=BaseConfig(declare_keys=True)
    )
    with open_emit(emit_dir) as emit:
        specs = build_base_query_specs(
            emit, config, None, None, notice_sink=discard_notice_sink
        )
    assert all(spec.keys is not None for spec in specs)


def test_export_base_csv_declare_keys_emits_one_notice_before_data(
    tmp_path: Path,
) -> None:
    """export_base CSV + declare_keys -> exactly one keys-not-declarable-csv
    notice, and the data is written unaffected."""
    emit_dir = build_base_keys_emit(tmp_path)
    out_dir = tmp_path / "csv_out"
    out_dir.mkdir()
    config = ExportConfig(
        title="Test export", mode="base", base=BaseConfig(declare_keys=True)
    )
    sink = RecordingNoticeSink()
    with open_emit(emit_dir) as emit:
        report = export_base(
            emit, config, out_dir, "csv", None, notice_sink=sink, overlay=None
        )

    assert {t.name: t.row_count for t in report.tables} == {"patient": 1, "doctor": 1}
    codes = [n.code for n in sink.notices]
    assert codes.count(NOTICE_KEYS_NOT_DECLARABLE_CSV) == 1
    assert (out_dir / "patient.csv").exists()
    assert (out_dir / "doctor.csv").exists()


def test_export_base_duckdb_declare_keys_emits_no_csv_notice(tmp_path: Path) -> None:
    """export_base DuckDB + declare_keys -> no keys-not-declarable-csv notice."""
    emit_dir = build_base_keys_emit(tmp_path)
    out_path = tmp_path / "out.duckdb"
    config = ExportConfig(
        title="Test export", mode="base", base=BaseConfig(declare_keys=True)
    )
    sink = RecordingNoticeSink()
    with open_emit(emit_dir) as emit:
        export_base(
            emit, config, out_path, "duckdb", None, notice_sink=sink, overlay=None
        )

    codes = [n.code for n in sink.notices]
    assert NOTICE_KEYS_NOT_DECLARABLE_CSV not in codes


def _unique_constraint_columns(out_path: Path, table_name: str) -> list[list[str]]:
    """The column lists of every declared UNIQUE constraint on a table
    (excludes the PRIMARY KEY's own implicit UNIQUE row)."""
    conn = duckdb.connect(str(out_path), read_only=True)
    try:
        rows = conn.execute(
            "SELECT constraint_column_names FROM duckdb_constraints()"
            " WHERE table_name = ? AND constraint_type = 'UNIQUE'",
            [table_name],
        ).fetchall()
    finally:
        conn.close()
    return [list(row[0]) for row in rows]


def test_export_base_duckdb_declare_keys_carries_constraints(tmp_path: Path) -> None:
    """An end-to-end DuckDB export carries the resolved constraints: a claimed
    kind's UNIQUE constraint names presentation_id, an unclaimed one declares
    no presentation_id UNIQUE."""
    emit_dir = build_base_keys_emit(tmp_path)
    out_path = tmp_path / "out.duckdb"
    config = ExportConfig(
        title="Test export", mode="base", base=BaseConfig(declare_keys=True)
    )
    with open_emit(emit_dir) as emit:
        export_base(
            emit,
            config,
            out_path,
            "duckdb",
            None,
            notice_sink=discard_notice_sink,
            overlay=None,
        )

    assert "PRIMARY KEY" in constraint_types(out_path, "patient")
    assert ["presentation_id"] in _unique_constraint_columns(out_path, "patient")

    assert "PRIMARY KEY" in constraint_types(out_path, "doctor")
    assert ["presentation_id"] not in _unique_constraint_columns(out_path, "doctor")


# ---------------------------------------------------------------------------
# render: temporal rendering elections thread through the engine
# ---------------------------------------------------------------------------


def test_build_base_query_specs_render_election_threads_anchor_into_plan(
    tmp_path: Path,
) -> None:
    """A render config resolves through build_base_query_specs when an
    anchor is supplied, composing the same SQL build_base_plan(anchor=...)
    would."""
    emit_dir = build_base_render_election_emit(tmp_path)
    config = ExportConfig(
        title="Test export",
        mode="base",
        base=BaseConfig(
            render=[
                BaseRenderDecl(
                    table="records__patient", render={"created_sim_time": "date"}
                )
            ]
        ),
    )
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        specs = build_base_query_specs(
            emit, config, anchor, None, notice_sink=discard_notice_sink
        )

        fork_path = require_single_branch(emit.sidecar)
        plan = build_base_plan(
            emit.sidecar, config.base, notice_sink=discard_notice_sink, anchor=anchor
        )
        spec = next(t for t in plan.tables if t.kind == "patient")
        expected_sql = build_base_render_sql(
            emit.sidecar, fork_path, spec, anchor, None, copied=False
        )

    assert specs[0].sql == expected_sql
    assert 'AS DATE) AS "created_sim_time"' in specs[0].sql


def test_build_base_query_specs_render_election_no_anchor_raises(
    tmp_path: Path,
) -> None:
    """A render election with no resolved anchor is refused at compile time,
    propagated from build_base_plan."""
    emit_dir = build_base_render_election_emit(tmp_path)
    config = ExportConfig(
        title="Test export",
        mode="base",
        base=BaseConfig(
            render=[
                BaseRenderDecl(
                    table="records__patient", render={"created_sim_time": "date"}
                )
            ]
        ),
    )
    with open_emit(emit_dir) as emit:
        with pytest.raises(TemporalRenderRequiresAnchor):
            build_base_query_specs(
                emit, config, None, None, notice_sink=discard_notice_sink
            )
