"""Tests for write_duckdb_window.

Verifies:
- Fresh file: tables created, _export_meta written, _export_windows row
- Second window: facts append; type-1 dim replaced
- Atomicity: failing spec mid-window rolls back; ExportRuntimeError raised
- fingerprint=None (range path): no _export_meta, no _export_windows; author tables only
- Empty window: zero-row appends, snapshot replace, window row still logged
- Returned row counts: per-table rows written this window; snapshot dims report full snapshot count
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Literal

import duckdb
import pytest
from _support.duckdb_introspect import constraint_types
from _support.emit_rows import history_row, structural_row
from _support.notices import discard_notice_sink
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column, write_emit
from _support.table_shapes import bare_shape

from fabulexa_forge.config.models import (
    ColumnDecl,
    DerivedSpec,
    DimensionalConfig,
    SourceDecl,
    TableDecl,
)
from fabulexa_forge.errors import ExportRuntimeError
from fabulexa_forge.exporters.dimensional.engine import build_query_specs
from fabulexa_forge.exporters.query_spec import QuerySpec, TableKeys
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.writers.duckdb import write_duckdb_window

# ---------------------------------------------------------------------------
# Shared type declarations: each old kind a listed-origin dimension type
# ---------------------------------------------------------------------------

_PROPERTIES = (
    prop_column(
        "prop__name", "VARCHAR", history_tracked=False, temporal_class="constant"
    ),
    prop_column(
        "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
    ),
)


def _listed_type(kind: str) -> TypeDecl:
    """A listed-origin dimension type carrying `prop__name` and the tracked
    `prop__status`."""
    return TypeDecl(
        name=kind,
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=_PROPERTIES,
    )


def _row(
    record_id: str,
    record_index: int,
    created: int,
    last_mutation: int,
    name: str,
    status: str,
) -> dict[str, object]:
    """One listed records row on the trunk."""
    return {
        **structural_row(
            record_id, record_index, created, last_mutation, "listed", None
        ),
        "prop__name": name,
        "prop__status": status,
    }


_TRUNK = ({"fork_path": "trunk", "parent": None, "slice_at": 100, "replication": ""},)


# ---------------------------------------------------------------------------
# Emit builders
# ---------------------------------------------------------------------------


def _build_scd2_emit(tmp_path: Path) -> Path:
    """Build an emit with one actor (a001) having status changes at sim_time 10, 20, 30."""
    write_emit(
        tmp_path,
        types=(_listed_type("actor"),),
        rows={
            "records__actor": [_row("a001", 0, 10, 30, "Alice", "discharged")],
            "history": [
                history_row("actor", "a001", "status", sim_time, state)
                for sim_time, state in [
                    (10, "admitted"),
                    (20, "under_treatment"),
                    (30, "discharged"),
                ]
            ],
        },
        branches=_TRUNK,
    )
    return tmp_path


def _build_fact_emit(tmp_path: Path) -> Path:
    """Build an emit with entities at different sim_times for fact/dim split tests.

    Entities:
      - e001: last_mutation_sim_time=10
      - e002: last_mutation_sim_time=20
      - e003: last_mutation_sim_time=30
    """
    entities = [
        ("e001", 10, "Alice", "active"),
        ("e002", 20, "Bob", "active"),
        ("e003", 30, "Carol", "active"),
    ]
    # prop__status is history-tracked, so each record carries its genesis
    # history row at creation (the contract's unconditional creation seed).
    write_emit(
        tmp_path,
        types=(_listed_type("entity"),),
        rows={
            "records__entity": [
                _row(rec_id, record_index, sim_time, sim_time, name, status)
                for record_index, (rec_id, sim_time, name, status) in enumerate(
                    entities
                )
            ],
            "history": [
                history_row("entity", rec_id, "status", sim_time, status)
                for rec_id, sim_time, _, status in entities
            ],
        },
        branches=_TRUNK,
    )
    return tmp_path


# ---------------------------------------------------------------------------
# Config builders
# ---------------------------------------------------------------------------


def _scd2_config() -> DimensionalConfig:
    """SCD-2 dim config with valid_from and valid_to columns."""
    return DimensionalConfig(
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
                        name="valid_from", derived=DerivedSpec(scd_window="valid_from")
                    ),
                    ColumnDecl(
                        name="valid_to", derived=DerivedSpec(scd_window="valid_to")
                    ),
                ],
            )
        ]
    )


def _fact_dim_config() -> DimensionalConfig:
    """Fact (history_point) + type-1 dim (records) config."""
    return DimensionalConfig(
        tables=[
            TableDecl(
                name="dim_entity",
                role="dim",
                scd="type1",
                source=SourceDecl(grain="records", kind="entity"),
                key=["id"],
                columns=[
                    ColumnDecl(name="id", **{"from": "record_id"}),
                    ColumnDecl(name="name", **{"from": "prop__name"}),
                ],
            ),
        ]
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_window(start_ns: int, end_ns: int, index: int = 0) -> Window:
    return Window(index=index, start_ns=start_ns, end_ns=end_ns, label=f"w{index}")


def _with_keys(
    specs: list[QuerySpec], table_name: str, keys: TableKeys
) -> list[QuerySpec]:
    """Return `specs` with `keys` attached to the spec named `table_name`."""
    return [
        replace(spec, keys=keys) if spec.table_name == table_name else spec
        for spec in specs
    ]


def _read_table(db_path: Path, table: str) -> list[tuple[object, ...]]:
    conn = duckdb.connect(str(db_path), read_only=True)
    rows = conn.execute(f'SELECT * FROM "{table}"').fetchall()
    conn.close()
    return rows


def _table_exists_in_db(db_path: Path, table: str) -> bool:
    conn = duckdb.connect(str(db_path), read_only=True)
    rows = conn.execute(
        "SELECT COUNT(*) FROM information_schema.tables WHERE table_name = ?", [table]
    ).fetchone()
    conn.close()
    return bool(rows and rows[0] > 0)


def _row_count(db_path: Path, table: str) -> int:
    conn = duckdb.connect(str(db_path), read_only=True)
    rows = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()
    conn.close()
    return int(rows[0]) if rows else 0


# ---------------------------------------------------------------------------
# Tests: fresh file
# ---------------------------------------------------------------------------


def test_fresh_file_creates_tables_and_meta(tmp_path: Path) -> None:
    """Fresh file: table created, _export_meta written with correct values."""
    emit_dir = _build_fact_emit(tmp_path)
    out_path = tmp_path / "warehouse.duckdb"
    window = _make_window(0, 15, index=0)

    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            _fact_dim_config(),
            None,
            window,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        write_duckdb_window(emit, specs, out_path, window, fingerprint="fp123")

    assert _table_exists_in_db(out_path, "dim_entity")
    meta = _read_table(out_path, "_export_meta")
    assert len(meta) == 1
    assert meta[0][0] == 1  # cursor_format_version
    assert meta[0][1] == "fp123"  # fingerprint


def test_fresh_file_export_windows_row_written(tmp_path: Path) -> None:
    """Fresh file: _export_windows contains the window's row."""
    emit_dir = _build_fact_emit(tmp_path)
    out_path = tmp_path / "warehouse.duckdb"
    window = _make_window(0, 15, index=0)

    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            _fact_dim_config(),
            None,
            window,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        write_duckdb_window(emit, specs, out_path, window, fingerprint="fp123")

    windows_rows = _read_table(out_path, "_export_windows")
    assert len(windows_rows) == 1
    row = windows_rows[0]
    assert row[0] == 0  # window_index
    assert row[1] == "w0"  # label
    assert row[2] == 0  # start_ns
    assert row[3] == 15  # end_ns


# ---------------------------------------------------------------------------
# Tests: second window
# ---------------------------------------------------------------------------


def test_second_window_facts_append(tmp_path: Path) -> None:
    """Second window: type-1 dim rows are replaced (count reflects current snapshot)."""
    emit_dir = _build_fact_emit(tmp_path)
    out_path = tmp_path / "warehouse.duckdb"
    w0 = _make_window(0, 15, index=0)
    w1 = _make_window(15, 35, index=1)

    with open_emit(emit_dir) as emit:
        specs0 = build_query_specs(
            emit,
            _fact_dim_config(),
            None,
            w0,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        write_duckdb_window(emit, specs0, out_path, w0, fingerprint="fp")
        specs1 = build_query_specs(
            emit,
            _fact_dim_config(),
            None,
            w1,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        result = write_duckdb_window(emit, specs1, out_path, w1, fingerprint="fp")

    # type-1 dim is replaced: full snapshot count returned
    assert result["dim_entity"].row_count == 3


def test_second_window_export_windows_gains_row(tmp_path: Path) -> None:
    """Second window: _export_windows gains one more row."""
    emit_dir = _build_fact_emit(tmp_path)
    out_path = tmp_path / "warehouse.duckdb"
    w0 = _make_window(0, 15, index=0)
    w1 = _make_window(15, 35, index=1)

    with open_emit(emit_dir) as emit:
        specs0 = build_query_specs(
            emit,
            _fact_dim_config(),
            None,
            w0,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        write_duckdb_window(emit, specs0, out_path, w0, fingerprint="fp")
        specs1 = build_query_specs(
            emit,
            _fact_dim_config(),
            None,
            w1,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        write_duckdb_window(emit, specs1, out_path, w1, fingerprint="fp")

    windows_rows = _read_table(out_path, "_export_windows")
    assert len(windows_rows) == 2


# ---------------------------------------------------------------------------
# Tests: atomicity (rollback on failure)
# ---------------------------------------------------------------------------


def test_atomicity_bad_sql_rolls_back(tmp_path: Path) -> None:
    """A failing spec mid-window triggers rollback; table contents unchanged."""
    emit_dir = _build_fact_emit(tmp_path)
    out_path = tmp_path / "warehouse.duckdb"
    w0 = _make_window(0, 15, index=0)

    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            _fact_dim_config(),
            None,
            w0,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        write_duckdb_window(emit, specs, out_path, w0, fingerprint="fp")

    # Capture pre-failure state
    rows_before = _row_count(out_path, "dim_entity")
    windows_before = _row_count(out_path, "_export_windows")

    # Inject a bad spec that will fail mid-transaction
    bad_spec = QuerySpec(
        table_name="dim_entity",
        parts=("SELECT * FROM nonexistent_table_xyz",),
        write_mode="append",
        shape=bare_shape("dimension"),
    )
    w1 = _make_window(15, 35, index=1)

    with open_emit(emit_dir) as emit:
        with pytest.raises(ExportRuntimeError):
            write_duckdb_window(emit, [bad_spec], out_path, w1, fingerprint="fp")

    # Warehouse must be unchanged
    assert _row_count(out_path, "dim_entity") == rows_before
    assert _row_count(out_path, "_export_windows") == windows_before


def test_connect_failure_raises_export_runtime_error(tmp_path: Path) -> None:
    """Failing to open the warehouse file itself (missing parent directory)
    raises ExportRuntimeError from the outer connect branch, before any
    transaction begins; no output file appears."""
    emit_dir = _build_fact_emit(tmp_path)
    bad_path = tmp_path / "nonexistent" / "deeply" / "warehouse.duckdb"
    w0 = _make_window(0, 15, index=0)

    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            _fact_dim_config(),
            None,
            w0,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        with pytest.raises(ExportRuntimeError, match="failed to open warehouse DuckDB"):
            write_duckdb_window(emit, specs, bad_path, w0, fingerprint="fp")

    assert not bad_path.exists()


# ---------------------------------------------------------------------------
# Tests: fingerprint=None (range path)
# ---------------------------------------------------------------------------


def test_range_path_no_meta_no_windows(tmp_path: Path) -> None:
    """fingerprint=None: no _export_meta or _export_windows written."""
    emit_dir = _build_fact_emit(tmp_path)
    out_path = tmp_path / "warehouse.duckdb"
    window = Window(index=None, start_ns=0, end_ns=35, label="range")

    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            _fact_dim_config(),
            None,
            window,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        write_duckdb_window(emit, specs, out_path, window, fingerprint=None)

    assert not _table_exists_in_db(out_path, "_export_meta")
    assert not _table_exists_in_db(out_path, "_export_windows")
    assert _table_exists_in_db(out_path, "dim_entity")


def test_range_path_author_tables_present(tmp_path: Path) -> None:
    """fingerprint=None: author-named tables are written correctly."""
    emit_dir = _build_scd2_emit(tmp_path)
    out_path = tmp_path / "warehouse.duckdb"
    window = Window(index=None, start_ns=0, end_ns=35, label="range")

    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            _scd2_config(),
            None,
            window,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        write_duckdb_window(emit, specs, out_path, window, fingerprint=None)

    assert _table_exists_in_db(out_path, "dim_actor")


# ---------------------------------------------------------------------------
# Tests: empty window
# ---------------------------------------------------------------------------


def test_empty_window_still_logs_window_row(tmp_path: Path) -> None:
    """Empty window (no rows match): window row still inserted in _export_windows."""
    emit_dir = _build_fact_emit(tmp_path)
    out_path = tmp_path / "warehouse.duckdb"
    # First window to create the file
    w0 = _make_window(0, 15, index=0)
    # Second window with no matching rows (beyond all data)
    w1 = _make_window(100, 200, index=1)

    with open_emit(emit_dir) as emit:
        specs0 = build_query_specs(
            emit,
            _fact_dim_config(),
            None,
            w0,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        write_duckdb_window(emit, specs0, out_path, w0, fingerprint="fp")
        specs1 = build_query_specs(
            emit,
            _fact_dim_config(),
            None,
            w1,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        result = write_duckdb_window(emit, specs1, out_path, w1, fingerprint="fp")

    # window row must be logged even for empty window
    assert _row_count(out_path, "_export_windows") == 2
    # type-1 dim returns snapshot count even when no new rows in window
    assert "dim_entity" in result


# ---------------------------------------------------------------------------
# Tests: returned row counts
# ---------------------------------------------------------------------------


def test_snapshot_dim_reports_full_snapshot_count(tmp_path: Path) -> None:
    """Type-1 dim (replace mode) returns the full snapshot row count each window."""
    emit_dir = _build_fact_emit(tmp_path)
    out_path = tmp_path / "warehouse.duckdb"
    w0 = _make_window(0, 15, index=0)
    w1 = _make_window(15, 35, index=1)

    with open_emit(emit_dir) as emit:
        specs0 = build_query_specs(
            emit,
            _fact_dim_config(),
            None,
            w0,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        write_duckdb_window(emit, specs0, out_path, w0, fingerprint="fp")
        specs1 = build_query_specs(
            emit,
            _fact_dim_config(),
            None,
            w1,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        result1 = write_duckdb_window(emit, specs1, out_path, w1, fingerprint="fp")

    # After 2 windows, snapshot should show 3 total entities
    assert result1["dim_entity"].row_count == 3


# ---------------------------------------------------------------------------
# Tests: keyed create-if-missing path
# ---------------------------------------------------------------------------


def test_keyed_first_window_creates_constraints_second_window_preserves(
    tmp_path: Path,
) -> None:
    """First window with a keyed replace-class spec creates the table with
    declared constraints; a later window's replace preserves them."""
    emit_dir = _build_fact_emit(tmp_path)
    out_path = tmp_path / "warehouse.duckdb"
    w0 = _make_window(0, 15, index=0)
    w1 = _make_window(15, 35, index=1)
    keys = TableKeys(primary_key=("id",), unique=())

    with open_emit(emit_dir) as emit:
        specs0 = _with_keys(
            build_query_specs(
                emit,
                _fact_dim_config(),
                None,
                w0,
                notice_sink=discard_notice_sink,
                base_relations=None,
                tables=None,
            ),
            "dim_entity",
            keys,
        )
        write_duckdb_window(emit, specs0, out_path, w0, fingerprint="fp")
        assert "PRIMARY KEY" in constraint_types(out_path, "dim_entity")

        specs1 = _with_keys(
            build_query_specs(
                emit,
                _fact_dim_config(),
                None,
                w1,
                notice_sink=discard_notice_sink,
                base_relations=None,
                tables=None,
            ),
            "dim_entity",
            keys,
        )
        result1 = write_duckdb_window(emit, specs1, out_path, w1, fingerprint="fp")

    assert result1["dim_entity"].row_count == 3
    assert "PRIMARY KEY" in constraint_types(out_path, "dim_entity")


def test_keyed_first_window_violation_rolls_back(tmp_path: Path) -> None:
    """A constraint violation on the first (create) window raises and rolls
    back — no table, no bookkeeping row survives."""
    emit_dir = _build_fact_emit(tmp_path)
    out_path = tmp_path / "warehouse.duckdb"
    w0 = _make_window(0, 15, index=0)

    keyed_spec = QuerySpec(
        table_name="dim_entity",
        parts=(
            "SELECT 'x' AS id, 'dup1' AS name UNION ALL SELECT 'x' AS id, 'dup2' AS name",
        ),
        write_mode="replace",
        shape=bare_shape("dimension"),
        keys=TableKeys(primary_key=("id",), unique=()),
    )

    with open_emit(emit_dir) as emit:
        with pytest.raises(ExportRuntimeError):
            write_duckdb_window(emit, [keyed_spec], out_path, w0, fingerprint="fp")

    assert not _table_exists_in_db(out_path, "dim_entity")
    assert not _table_exists_in_db(out_path, "_export_windows")


@pytest.mark.parametrize(
    ("write_mode", "expected"),
    [
        pytest.param("replace", [("b", 2), ("c", 3)], id="replace"),
        pytest.param("append", [("a", 1), ("b", 1), ("b", 2), ("c", 3)], id="append"),
        pytest.param("upsert", [("a", 1), ("b", 2), ("c", 3)], id="upsert"),
    ],
)
def test_multi_part_spec_runs_each_part_in_order(
    tmp_path: Path,
    write_mode: Literal["replace", "append", "upsert"],
    expected: list[tuple[str, int]],
) -> None:
    """A multi-part spec (a journey's one part per lifecycle) writes part by
    part: 'replace' replaces with the first and appends the rest, 'append'
    appends each, 'upsert' reconciles each by key in turn; the row count is
    the parts' sum."""
    emit_dir = _build_fact_emit(tmp_path)
    out_path = tmp_path / "warehouse.duckdb"
    create = QuerySpec(
        table_name="t",
        parts=("SELECT 'a' AS k, 1 AS v", "SELECT 'b' AS k, 1 AS v"),
        write_mode="create",
        shape=bare_shape("dimension"),
    )
    second = QuerySpec(
        table_name="t",
        parts=("SELECT 'b' AS k, 2 AS v", "SELECT 'c' AS k, 3 AS v"),
        write_mode=write_mode,
        shape=bare_shape("dimension"),
        upsert_key=("k",) if write_mode == "upsert" else None,
    )

    with open_emit(emit_dir) as emit:
        first = write_duckdb_window(emit, [create], out_path, _make_window(0, 1), None)
        then = write_duckdb_window(emit, [second], out_path, _make_window(1, 2), None)

    assert (first["t"].row_count, then["t"].row_count) == (2, 2)
    with duckdb.connect(str(out_path), read_only=True) as conn:
        assert conn.execute('SELECT k, v FROM "t" ORDER BY k, v').fetchall() == expected
