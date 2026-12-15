"""Tests for `fabulexa-forge export` CLI verb.

Covers:
- fmt not in {csv,duckdb}: non-zero + usage message on stderr, before emit opens
- --fmt jsonl -> usage error, exit 1, before the emit opens
- valid config + emit: writes star schema, returns 0
- ReaderError (bad emit dir): non-zero + message on stderr
- ExportError (multi-branch emit): non-zero + message on stderr
- main(["export", ...]) dispatches correctly
- --base-date + --timezone rebase end-to-end (exit 0, expected values)
- --base-date / --timezone override a config rebase block
- tz-aware --base-date -> RebaseDateNotNaive (exit 1)
- malformed --base-date -> argparse usage error (exit 1 after catch)
- bogus --timezone -> RebaseUnknownTimezone (exit 1)
- rebase: {} -> ConfigError (exit 1)
- mode: cdc config -> ConfigError (exit 1), rejected at load time
- the remaining incremental CLI error funnel: IncrementalAnchorRequired,
  IncrementalPeriodRegimeMismatch, IncrementalCursorInvalid, and
  IncrementalRangeInvalid each surface through cmd_export as exit 1
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import duckdb
import pytest
import yaml
from _support.emit_rows import structural_row
from _support.sidecar_builder import Defect, OriginDecl, TypeDecl, prop_column
from _support.sidecar_builder import write_emit as _write_sidecar
from _support.spanning import write_spanning

import fabulexa_forge.cli
from exporters.base._base_emits import build_base_test_emit
from exporters.source._source_emits import (
    build_day_scale_source_emit,
    build_source_test_emit,
)
from fabulexa_forge.cli import cmd_export, main
from fabulexa_forge.config.models import (
    ColumnDecl,
    DimensionalConfig,
    ExportConfig,
    SourceDecl,
    SupplementDecl,
    TableDecl,
)
from fabulexa_forge.errors import ExportRuntimeError

# ---------------------------------------------------------------------------
# Emit builder helpers
# ---------------------------------------------------------------------------


def _drop_runtime(sidecar: dict[str, object]) -> dict[str, object]:
    """Remove the sidecar's `runtime` anchor (an emit with no anchor)."""
    del sidecar["runtime"]
    return sidecar


def _add_second_branch(sidecar: dict[str, object]) -> dict[str, object]:
    """Append a forked branch, so the emit trips the single-branch rule."""
    branches = sidecar["branches"]
    assert isinstance(branches, list)
    branches.append(
        {
            "fork_path": "trunk@branch_a",
            "parent": "trunk",
            "slice_at": 50,
            "replication": "",
        }
    )
    return sidecar


_NO_RUNTIME = Defect("no_runtime", sidecar=_drop_runtime)
# The vendored schema pins branches to exactly one entry; the multi-branch
# guard fixture is schema-invalid by construction.
_TWO_BRANCHES = Defect("two_branches", sidecar=_add_second_branch, schema_valid=False)


def build_spanning_emit(dest: Path, defect: Defect | None = None) -> Path:
    """Write the spanning dimensional fixture (UTC `runtime` anchor from
    2024-01-01; customers k01, k02) into a fresh `dest`, optionally varied by
    one defect.
    """
    dest.mkdir(parents=True)
    write_spanning(dest, defect)
    return dest


def write_minimal_config(config_path: Path) -> None:
    """Write a minimal valid export config YAML."""
    config = ExportConfig(
        title="Test export",
        mode="dimensional",
        dimensional=DimensionalConfig(
            tables=[
                TableDecl(
                    name="dim_customer",
                    role="dim",
                    scd="type1",
                    source=SourceDecl(grain="records", kind="customer"),
                    key=["id"],
                    columns=[ColumnDecl(name="id", **{"from": "record_id"})],
                )
            ]
        ),
    )
    config_path.write_text(
        yaml.dump(json.loads(config.model_dump_json()), allow_unicode=True),
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# Tests — fmt validation (must happen before emit is opened)
# ---------------------------------------------------------------------------


def test_cmd_export_bad_fmt_nonzero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """cmd_export with unknown fmt returns non-zero with a usage message on stderr."""
    # The emit dir does not exist — fmt is checked first, so this still fails on fmt
    missing_emit = tmp_path / "no_such_emit"
    config_path = tmp_path / "config.yaml"
    config_path.write_text("title: Test export\nmode: dimensional\n", encoding="utf-8")
    out = tmp_path / "out"

    exit_code = cmd_export(missing_emit, config_path, out, "parquet")
    captured = capsys.readouterr()
    assert exit_code != 0
    assert "fmt" in captured.err.lower() or "parquet" in captured.err


def test_cmd_export_bad_fmt_missing_emit_still_fails_on_fmt(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A missing emit dir with a bad fmt still fails on fmt first (not on missing dir)."""
    missing_emit = tmp_path / "does_not_exist"
    config_path = tmp_path / "config.yaml"
    config_path.write_text("title: Test export\nmode: dimensional\n", encoding="utf-8")
    out = tmp_path / "out"

    exit_code = cmd_export(missing_emit, config_path, out, "json")
    captured = capsys.readouterr()
    assert exit_code != 0
    # Error must mention fmt, not the missing directory
    assert "fmt" in captured.err.lower() or "json" in captured.err
    assert "not found" not in captured.err.lower()


# ---------------------------------------------------------------------------
# Tests — valid export
# ---------------------------------------------------------------------------


def test_cmd_export_csv_success(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """cmd_export with valid config + emit writes CSV and returns 0."""
    emit_dir = build_spanning_emit(tmp_path / "emit")
    config_path = tmp_path / "config.yaml"
    write_minimal_config(config_path)
    out_dir = tmp_path / "out_csv"
    out_dir.mkdir()

    exit_code = cmd_export(emit_dir, config_path, out_dir, "csv")
    assert exit_code == 0
    assert (out_dir / "dim_customer.csv").exists()


def test_cmd_export_duckdb_success(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """cmd_export with valid config + emit writes DuckDB and returns 0."""
    emit_dir = build_spanning_emit(tmp_path / "emit")
    config_path = tmp_path / "config.yaml"
    write_minimal_config(config_path)
    out_db = tmp_path / "out.duckdb"

    exit_code = cmd_export(emit_dir, config_path, out_db, "duckdb")
    assert exit_code == 0
    assert out_db.exists()


# ---------------------------------------------------------------------------
# Tests — session-zone pin
# ---------------------------------------------------------------------------


def test_cmd_export_pins_session_when_anchor_resolves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """cmd_export pins the session zone when a sidecar runtime anchor resolves."""
    calls: list[object] = []
    real_pin = fabulexa_forge.cli.pin_session_timezone

    def _recording_pin(emit: object, anchor: object) -> None:
        calls.append(anchor)
        real_pin(emit, anchor)  # type: ignore[arg-type]

    monkeypatch.setattr(fabulexa_forge.cli, "pin_session_timezone", _recording_pin)

    emit_dir = build_spanning_emit(tmp_path / "emit")
    config_path = tmp_path / "config.yaml"
    write_minimal_config(config_path)
    out_dir = tmp_path / "out_csv"
    out_dir.mkdir()

    exit_code = cmd_export(emit_dir, config_path, out_dir, "csv")
    assert exit_code == 0
    assert len(calls) == 1


def test_cmd_export_does_not_pin_when_anchor_is_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """cmd_export never touches session state when no anchor resolves."""
    calls: list[object] = []
    monkeypatch.setattr(
        fabulexa_forge.cli,
        "pin_session_timezone",
        lambda emit, anchor: calls.append(anchor),
    )

    emit_dir = build_spanning_emit(tmp_path / "emit", _NO_RUNTIME)
    config_path = tmp_path / "config.yaml"
    write_minimal_config(config_path)
    out_dir = tmp_path / "out_csv"
    out_dir.mkdir()

    exit_code = cmd_export(emit_dir, config_path, out_dir, "csv")
    assert exit_code == 0
    assert calls == []


# ---------------------------------------------------------------------------
# Tests — error surfaces
# ---------------------------------------------------------------------------


def test_cmd_export_reader_error_surfaces(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """cmd_export surfaces a ReaderError (bad emit) to stderr with a non-zero exit."""
    missing_emit = tmp_path / "no_emit"
    config_path = tmp_path / "config.yaml"
    config_path.write_text("title: Test export\nmode: dimensional\n", encoding="utf-8")
    out = tmp_path / "out"

    exit_code = cmd_export(missing_emit, config_path, out, "csv")
    captured = capsys.readouterr()
    assert exit_code != 0
    assert "error" in captured.err.lower() or "not found" in captured.err.lower()


def test_cmd_export_export_error_surfaces(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """cmd_export surfaces an ExportError (multi-branch emit) to stderr with non-zero exit."""
    emit_dir = build_spanning_emit(tmp_path / "emit", _TWO_BRANCHES)
    config_path = tmp_path / "config.yaml"
    write_minimal_config(config_path)
    out_dir = tmp_path / "out_csv"
    out_dir.mkdir()

    exit_code = cmd_export(emit_dir, config_path, out_dir, "csv")
    captured = capsys.readouterr()
    assert exit_code != 0
    assert captured.err.strip() != ""


# ---------------------------------------------------------------------------
# Tests — main dispatch
# ---------------------------------------------------------------------------


def test_main_export_dispatches(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """main(['export', ...]) dispatches to cmd_export correctly."""
    emit_dir = build_spanning_emit(tmp_path / "emit")
    config_path = tmp_path / "config.yaml"
    write_minimal_config(config_path)
    out_dir = tmp_path / "out_csv"
    out_dir.mkdir()

    exit_code = main(
        ["export", str(emit_dir), str(config_path), str(out_dir), "--fmt", "csv"]
    )
    assert exit_code == 0


def test_main_unknown_verb_rejected(capsys: pytest.CaptureFixture[str]) -> None:
    """main with unknown verb returns non-zero."""
    exit_code = main(["foobar"])
    captured = capsys.readouterr()
    assert exit_code != 0
    assert "unknown" in captured.err.lower() or "foobar" in captured.err


# ---------------------------------------------------------------------------
# Helpers for rebase CLI tests
# ---------------------------------------------------------------------------


def write_timestamp_config(
    config_path: Path, rebase_block: dict[str, object] | None = None
) -> None:
    """Write a config with a derived: timestamp column, optionally with a rebase block.

    Args:
        config_path: Path to write the YAML config to.
        rebase_block: Optional rebase dict to include; omitted when None.
    """
    config_dict: dict[str, object] = {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {
            "tables": [
                {
                    "name": "dim_customer",
                    "role": "dim",
                    "scd": "type1",
                    "source": {"grain": "records", "kind": "customer"},
                    "key": ["id"],
                    "columns": [
                        {"name": "id", "from": "record_id"},
                        {
                            "name": "ts",
                            "derived": {
                                "timestamp": {"source": "last_mutation_sim_time"}
                            },
                        },
                    ],
                }
            ]
        },
    }
    if rebase_block is not None:
        config_dict["rebase"] = rebase_block
    config_path.write_text(yaml.dump(config_dict, allow_unicode=True), encoding="utf-8")


def _read_ts_column(db_path: Path) -> list[object]:
    """Read the ts column of dim_customer in a DuckDB output file, by id."""
    conn = duckdb.connect(str(db_path), read_only=True)
    rows = conn.execute('SELECT "ts" FROM "dim_customer" ORDER BY "id"').fetchall()
    conn.close()
    return [r[0] for r in rows]


# ---------------------------------------------------------------------------
# Tests — --base-date + --timezone rebase end-to-end
# ---------------------------------------------------------------------------


def test_cmd_export_rebase_flags_exit_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--base-date + --timezone rebase end-to-end returns exit 0."""
    emit_dir = build_spanning_emit(tmp_path / "emit")
    config_path = tmp_path / "config.yaml"
    write_timestamp_config(config_path)
    out_db = tmp_path / "out.duckdb"

    exit_code = cmd_export(
        emit_dir,
        config_path,
        out_db,
        "duckdb",
        cli_base_date=datetime(2024, 6, 1, 0, 0, 0),
        cli_timezone="UTC",
    )
    assert exit_code == 0
    assert out_db.exists()


def test_cmd_export_rebase_flags_shift_timestamp(tmp_path: Path) -> None:
    """--base-date shifts the rendered timestamp by exactly the origin delta."""
    emit_dir = build_spanning_emit(tmp_path / "emit")
    config_path = tmp_path / "config.yaml"
    write_timestamp_config(config_path)
    out_identity = tmp_path / "identity.duckdb"
    out_rebased = tmp_path / "rebased.duckdb"

    # Identity run
    exit_code = cmd_export(emit_dir, config_path, out_identity, "duckdb")
    assert exit_code == 0

    # Rebased run: 31 days later
    exit_code = cmd_export(
        emit_dir,
        config_path,
        out_rebased,
        "duckdb",
        cli_base_date=datetime(2024, 2, 1, 0, 0, 0),
        cli_timezone="UTC",
    )
    assert exit_code == 0

    ts_identity = _read_ts_column(out_identity)
    ts_rebased = _read_ts_column(out_rebased)
    assert len(ts_identity) == len(ts_rebased) == 2

    for orig, reb in zip(ts_identity, ts_rebased, strict=True):
        orig_wall = datetime.fromisoformat(str(orig)).replace(tzinfo=None)
        reb_wall = datetime.fromisoformat(str(reb)).replace(tzinfo=None)
        delta = reb_wall - orig_wall
        assert abs(delta - timedelta(days=31)) < timedelta(seconds=1), (
            f"Expected 31-day shift, got {delta}"
        )


def test_cmd_export_cli_overrides_config_rebase(tmp_path: Path) -> None:
    """--base-date / --timezone override a config rebase block."""
    emit_dir = build_spanning_emit(tmp_path / "emit")
    config_path = tmp_path / "config.yaml"
    # Config has a rebase to March 1; CLI overrides to June 1
    write_timestamp_config(
        config_path,
        rebase_block={"base_date": "2024-03-01T00:00:00", "timezone": "UTC"},
    )
    out_cli = tmp_path / "cli_wins.duckdb"

    exit_code = cmd_export(
        emit_dir,
        config_path,
        out_cli,
        "duckdb",
        cli_base_date=datetime(2024, 6, 1, 0, 0, 0),
        cli_timezone="UTC",
    )
    assert exit_code == 0

    ts_rows = _read_ts_column(out_cli)
    assert len(ts_rows) == 2
    # Each row reflects the June origin (CLI wins), not March
    for ts in ts_rows:
        assert "2024-06" in str(ts), f"Expected June origin (CLI wins), got {ts}"


# ---------------------------------------------------------------------------
# Tests — fail-fast error cases
# ---------------------------------------------------------------------------


def test_cmd_export_tz_aware_base_date_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """tz-aware --base-date -> RebaseDateNotNaive (exit 1)."""
    emit_dir = build_spanning_emit(tmp_path / "emit")
    config_path = tmp_path / "config.yaml"
    write_timestamp_config(config_path)
    out_db = tmp_path / "out.duckdb"

    tz_aware_date = datetime(2024, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    exit_code = cmd_export(
        emit_dir, config_path, out_db, "duckdb", cli_base_date=tz_aware_date
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert (
        "naive" in captured.err.lower()
        or "tzinfo" in captured.err.lower()
        or "ERROR" in captured.err
    )


def test_main_malformed_base_date_argparse_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """malformed --base-date -> argparse usage error (exit 2)."""
    emit_dir = build_spanning_emit(tmp_path / "emit")
    config_path = tmp_path / "config.yaml"
    write_timestamp_config(config_path)
    out_db = tmp_path / "out.duckdb"

    exit_code = main(
        [
            "export",
            str(emit_dir),
            str(config_path),
            str(out_db),
            "--fmt",
            "duckdb",
            "--base-date",
            "not-a-date",
        ]
    )
    assert exit_code == 2


def test_cmd_export_bogus_timezone_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """bogus --timezone -> RebaseUnknownTimezone (exit 1)."""
    emit_dir = build_spanning_emit(tmp_path / "emit")
    config_path = tmp_path / "config.yaml"
    write_timestamp_config(config_path)
    out_db = tmp_path / "out.duckdb"

    exit_code = cmd_export(
        emit_dir, config_path, out_db, "duckdb", cli_timezone="Not/AReal/Zone"
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "ERROR" in captured.err or "timezone" in captured.err.lower()


def test_cmd_export_empty_rebase_block_config_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """rebase: {} -> ConfigError (exit 1)."""
    emit_dir = build_spanning_emit(tmp_path / "emit")
    config_path = tmp_path / "config.yaml"
    # Write a YAML config with an empty rebase block
    config_path.write_text(
        "title: Test export\nmode: dimensional\n"
        "rebase: {}\n"
        "dimensional:\n"
        "  tables:\n"
        "  - name: dim_customer\n"
        "    role: dim\n"
        "    scd: type1\n"
        "    source:\n"
        "      grain: records\n"
        "      kind: customer\n"
        "    key: [id]\n"
        "    columns:\n"
        "    - name: id\n"
        "      from: record_id\n",
        encoding="utf-8",
    )
    out_db = tmp_path / "out.duckdb"

    exit_code = cmd_export(emit_dir, config_path, out_db, "duckdb")
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "ERROR" in captured.err


# ---------------------------------------------------------------------------
# Phase 5: --next, --from/--to, drained exit code
# ---------------------------------------------------------------------------

_INCR_ENTITY = TypeDecl(
    name="entity",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(
        prop_column(
            "prop__name", "VARCHAR", history_tracked=False, temporal_class="constant"
        ),
    ),
)

_INCR_PERIOD_NS = 100


def build_incremental_emit(tmp_path: Path, slice_at: int = 250) -> Path:
    """Build a minimal emit with three entities at sim_times 10, 110, 210.

    Args:
        tmp_path: Directory for the emit artifacts.
        slice_at: The branch's slice_at value.

    Returns:
        tmp_path (the emit directory).
    """
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir(parents=True, exist_ok=True)
    _write_sidecar(
        emit_dir,
        types=(_INCR_ENTITY,),
        rows={
            "records__entity": [
                {
                    **structural_row(
                        entity_id,
                        record_index,
                        mutation_time,
                        mutation_time,
                        "listed",
                        None,
                    ),
                    "prop__name": name,
                }
                for record_index, (entity_id, name, mutation_time) in enumerate(
                    [
                        ("e001", "Alice", 10),
                        ("e002", "Bob", 110),
                        ("e003", "Carol", 210),
                    ]
                )
            ]
        },
        branches=(
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": slice_at,
                "replication": "",
            },
        ),
    )
    return emit_dir


def write_incremental_config(
    config_path: Path, sim_period_ns: int = _INCR_PERIOD_NS
) -> None:
    """Write a minimal config with an incremental block (sim_period_ns).

    Args:
        config_path: Path to write the YAML config to.
        sim_period_ns: Window size in nanoseconds.
    """
    config_dict: dict[str, object] = {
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
    config_path.write_text(yaml.dump(config_dict, allow_unicode=True), encoding="utf-8")


def write_no_incremental_config(config_path: Path) -> None:
    """Write a minimal config WITHOUT an incremental block.

    Args:
        config_path: Path to write the YAML config to.
    """
    config_dict: dict[str, object] = {
        "title": "Test export",
        "mode": "dimensional",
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
    config_path.write_text(yaml.dump(config_dict, allow_unicode=True), encoding="utf-8")


# --next flag combination errors (must not open the emit)


def test_next_with_from_to_is_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--next combined with --from/--to returns exit 1, usage error on stderr."""
    missing_emit = tmp_path / "no_emit"
    config_path = tmp_path / "config.yaml"
    config_path.write_text("title: Test export\nmode: dimensional\n", encoding="utf-8")
    out = tmp_path / "out"

    exit_code = cmd_export(
        missing_emit,
        config_path,
        out,
        "duckdb",
        next_window=True,
        range_from="2020-01-01",
        range_to="2020-01-02",
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "usage" in captured.err.lower() or "--next" in captured.err


def test_from_without_to_is_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--from without --to returns exit 1."""
    missing_emit = tmp_path / "no_emit"
    config_path = tmp_path / "config.yaml"
    config_path.write_text("title: Test export\nmode: dimensional\n", encoding="utf-8")
    out = tmp_path / "out"

    exit_code = cmd_export(
        missing_emit, config_path, out, "duckdb", range_from="2020-01-01"
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "usage" in captured.err.lower() or "--from" in captured.err


def test_to_without_from_is_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--to without --from returns exit 1."""
    missing_emit = tmp_path / "no_emit"
    config_path = tmp_path / "config.yaml"
    config_path.write_text("title: Test export\nmode: dimensional\n", encoding="utf-8")
    out = tmp_path / "out"

    exit_code = cmd_export(
        missing_emit, config_path, out, "duckdb", range_to="2020-01-02"
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "usage" in captured.err.lower() or "--to" in captured.err


# --next without incremental block


def test_next_without_incremental_block_exit_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--next without an incremental block exits 1 with IncrementalConfigMissing on stderr."""
    emit_dir = build_incremental_emit(tmp_path)
    config_path = tmp_path / "config.yaml"
    write_no_incremental_config(config_path)
    out = tmp_path / "wh.duckdb"

    exit_code = cmd_export(emit_dir, config_path, out, "duckdb", next_window=True)
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "ERROR" in captured.err


# --next drip via cmd_export: windows, labels, drained exit code


def test_next_drip_duckdb_to_drained(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--next drip exits 0 each window (label-prefixed row counts), exits 3 when drained."""
    emit_dir = build_incremental_emit(tmp_path, slice_at=250)
    config_path = tmp_path / "config.yaml"
    write_incremental_config(config_path)
    out = tmp_path / "wh.duckdb"

    exit_codes: list[int] = []
    all_stdout: list[str] = []
    for _ in range(6):  # enough iterations to drain
        code = cmd_export(emit_dir, config_path, out, "duckdb", next_window=True)
        captured = capsys.readouterr()
        exit_codes.append(code)
        all_stdout.append(captured.out)
        if code == 3:
            break

    assert exit_codes[-1] == 3, f"Expected drained (3), got {exit_codes}"
    assert all(c == 0 for c in exit_codes[:-1]), (
        f"Expected 0 before drain, got {exit_codes}"
    )

    # Each 0-exit window printed a label-prefixed row-count line: the
    # windowed manifest's own row_count stays None, but stdout restores the
    # real per-table count (sourced from the writer's WrittenRelation).
    for stdout in all_stdout[:-1]:
        assert "[w" in stdout, f"Expected label-prefix in: {stdout!r}"
        assert " rows" in stdout, f"Expected row count in: {stdout!r}"

    # Drained message on stdout
    last_stdout = all_stdout[-1]
    assert "drained" in last_stdout.lower()


def test_next_drip_csv_to_drained(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--next CSV drip exits 0 per window and 3 when drained."""
    emit_dir = build_incremental_emit(tmp_path, slice_at=150)
    config_path = tmp_path / "config.yaml"
    write_incremental_config(config_path)
    out = tmp_path / "drops"

    exit_codes: list[int] = []
    for _ in range(5):
        code = cmd_export(emit_dir, config_path, out, "csv", next_window=True)
        capsys.readouterr()
        exit_codes.append(code)
        if code == 3:
            break

    assert exit_codes[-1] == 3
    assert all(c == 0 for c in exit_codes[:-1])


# --next via main() (argparse path)


def test_main_next_drip_duckdb(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """main(['export', ..., '--next']) drips and drains via the argparse path."""
    emit_dir = build_incremental_emit(tmp_path, slice_at=150)
    config_path = tmp_path / "config.yaml"
    write_incremental_config(config_path)
    out = tmp_path / "wh.duckdb"

    exit_codes: list[int] = []
    for _ in range(5):
        code = main(
            [
                "export",
                str(emit_dir),
                str(config_path),
                str(out),
                "--fmt",
                "duckdb",
                "--next",
            ]
        )
        capsys.readouterr()
        exit_codes.append(code)
        if code == 3:
            break

    assert exit_codes[-1] == 3
    assert all(c == 0 for c in exit_codes[:-1])


# --from/--to range export


def test_from_to_fresh_target_exit_0(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--from/--to to a fresh target exits 0 with label-prefixed row counts."""
    emit_dir = build_incremental_emit(tmp_path, slice_at=250)
    config_path = tmp_path / "config.yaml"
    write_incremental_config(config_path)
    out = tmp_path / "range_out.duckdb"

    exit_code = cmd_export(
        emit_dir,
        config_path,
        out,
        "duckdb",
        range_from="0",
        range_to="200",
    )
    captured = capsys.readouterr()
    assert exit_code == 0
    assert out.exists()
    assert "[r_ns0_ns200]" in captured.out
    # A windowed export restores per-table row counts on stdout (the
    # windowed manifest's own row_count stays None; this is presentation
    # only, sourced from the writer's WrittenRelation).
    assert " rows" in captured.out


def test_from_to_existing_target_exit_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--from/--to to an existing target exits 1 (IncrementalRangeTargetExists)."""
    emit_dir = build_incremental_emit(tmp_path, slice_at=250)
    config_path = tmp_path / "config.yaml"
    write_incremental_config(config_path)
    out = tmp_path / "range_out.duckdb"
    out.write_bytes(b"")  # pre-create

    exit_code = cmd_export(
        emit_dir,
        config_path,
        out,
        "duckdb",
        range_from="0",
        range_to="200",
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "ERROR" in captured.err


# No new flags: existing full export unchanged


def test_no_incremental_flags_full_export_unchanged(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without --next/--from/--to the existing full export path is unchanged."""
    emit_dir = build_spanning_emit(tmp_path / "emit")
    config_path = tmp_path / "config.yaml"
    write_minimal_config(config_path)
    out = tmp_path / "full.duckdb"

    exit_code = cmd_export(emit_dir, config_path, out, "duckdb")
    captured = capsys.readouterr()
    assert exit_code == 0
    assert out.exists()
    # Full export does not print label prefix
    assert "[" not in captured.out


# Remaining incremental error funnel: anchor/regime/cursor/range errors


def write_calendar_incremental_config(config_path: Path) -> None:
    """Write a minimal dimensional config with a calendar incremental block.

    Args:
        config_path: Path to write the YAML config to.
    """
    config_dict: dict[str, object] = {
        "title": "Test export",
        "mode": "dimensional",
        "incremental": {"period": "day"},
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
    config_path.write_text(yaml.dump(config_dict, allow_unicode=True), encoding="utf-8")


def test_next_period_without_anchor_exit_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--next with a calendar `period` but no resolvable anchor exits 1
    (IncrementalAnchorRequired via the funnel)."""
    emit_dir = build_incremental_emit(tmp_path)  # no runtime block
    config_path = tmp_path / "config.yaml"
    write_calendar_incremental_config(config_path)
    out = tmp_path / "wh.duckdb"

    exit_code = cmd_export(emit_dir, config_path, out, "duckdb", next_window=True)
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "ERROR" in captured.err
    assert "anchor" in captured.err.lower()
    assert not out.exists()


def test_next_sim_period_with_anchor_exit_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--next with `sim_period_ns` while an anchor resolves (CLI --base-date)
    exits 1 (IncrementalPeriodRegimeMismatch via the funnel)."""
    emit_dir = build_incremental_emit(tmp_path)
    config_path = tmp_path / "config.yaml"
    write_incremental_config(config_path)  # sim_period_ns regime
    out = tmp_path / "wh.duckdb"

    exit_code = cmd_export(
        emit_dir,
        config_path,
        out,
        "duckdb",
        cli_base_date=datetime(2024, 1, 1, 0, 0, 0),
        cli_timezone="UTC",
        next_window=True,
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "ERROR" in captured.err
    assert "sim_period_ns" in captured.err
    assert not out.exists()


def test_next_foreign_warehouse_exit_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--next into a non-empty warehouse without _export_meta exits 1
    (IncrementalCursorInvalid via the funnel)."""
    emit_dir = build_incremental_emit(tmp_path)
    config_path = tmp_path / "config.yaml"
    write_incremental_config(config_path)
    out = tmp_path / "wh.duckdb"

    # A warehouse not created by --next: non-empty catalog, no _export_meta.
    conn = duckdb.connect(str(out))
    conn.execute("CREATE TABLE stray (x INTEGER)")
    conn.close()

    exit_code = cmd_export(emit_dir, config_path, out, "duckdb", next_window=True)
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "ERROR" in captured.err
    assert "_export_meta" in captured.err


def test_from_to_unparseable_sim_offset_exit_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--from that is not an integer ns offset (no anchor resolves) exits 1
    (IncrementalRangeInvalid via the funnel)."""
    emit_dir = build_incremental_emit(tmp_path)  # no runtime block
    config_path = tmp_path / "config.yaml"
    write_incremental_config(config_path)
    out = tmp_path / "range_out.duckdb"

    exit_code = cmd_export(
        emit_dir,
        config_path,
        out,
        "duckdb",
        range_from="not-a-number",
        range_to="200",
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "ERROR" in captured.err
    assert "integer ns offset" in captured.err
    assert not out.exists()


def test_from_to_reversed_order_exit_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--from >= --to exits 1 (IncrementalRangeInvalid via the funnel)."""
    emit_dir = build_incremental_emit(tmp_path)
    config_path = tmp_path / "config.yaml"
    write_incremental_config(config_path)
    out = tmp_path / "range_out.duckdb"

    exit_code = cmd_export(
        emit_dir,
        config_path,
        out,
        "duckdb",
        range_from="200",
        range_to="100",
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "ERROR" in captured.err
    assert "strictly before" in captured.err
    assert not out.exists()


# ---------------------------------------------------------------------------
# CDC/JSONL rejection tests
# ---------------------------------------------------------------------------


def test_fmt_jsonl_rejected_before_emit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--fmt jsonl -> usage error, exit 1, before the emit opens."""
    missing_emit = tmp_path / "no_emit"
    config_path = tmp_path / "config.yaml"
    config_path.write_text("title: Test export\nmode: dimensional\n", encoding="utf-8")
    out = tmp_path / "out"

    exit_code = cmd_export(missing_emit, config_path, out, "jsonl")
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "jsonl" in captured.err or "fmt" in captured.err.lower()
    assert "not found" not in captured.err.lower()


def test_mode_cdc_config_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """mode: cdc config is rejected at load time (exit 1, ERROR on stderr)."""
    emit_dir = build_spanning_emit(tmp_path / "emit")
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        "title: Test export\nmode: cdc\ncdc:\n  table: change_events\n",
        encoding="utf-8",
    )
    out = tmp_path / "out"

    exit_code = cmd_export(emit_dir, config_path, out, "csv")
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "ERROR" in captured.err
    assert "input_value='cdc'" in captured.err


# ---------------------------------------------------------------------------
# Phase 4: mode: source dispatch + incremental-flag guard
# ---------------------------------------------------------------------------


def write_source_config(config_path: Path) -> None:
    """Write a `mode: source` export config declaring one `state` table over
    the `location` kind.

    Args:
        config_path: Path to write the YAML config to.
    """
    config_path.write_text(
        "title: Test export\nmode: source\nsource:\n  tables:\n  - name: location\n    kind: location\n",
        encoding="utf-8",
    )


def test_cmd_export_source_mode_csv_success(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """mode: source dispatches to export_source and writes CSV."""
    emit_subdir = tmp_path / "emit"
    emit_subdir.mkdir()
    emit_dir = build_source_test_emit(emit_subdir)
    config_path = tmp_path / "config.yaml"
    write_source_config(config_path)
    out_dir = tmp_path / "out_csv"
    out_dir.mkdir()

    exit_code = cmd_export(emit_dir, config_path, out_dir, "csv")
    assert exit_code == 0
    assert (out_dir / "location.csv").exists()


def test_cmd_export_source_mode_duckdb_success(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """mode: source dispatches to export_source and writes DuckDB."""
    emit_subdir = tmp_path / "emit"
    emit_subdir.mkdir()
    emit_dir = build_source_test_emit(emit_subdir)
    config_path = tmp_path / "config.yaml"
    write_source_config(config_path)
    out_db = tmp_path / "out.duckdb"

    exit_code = cmd_export(emit_dir, config_path, out_db, "duckdb")
    assert exit_code == 0
    assert out_db.exists()


def write_source_incremental_config(config_path: Path, kind: str = "location") -> None:
    """Write a `mode: source` config with a calendar-day incremental block,
    declaring one `state` table over `kind`.

    Source mode always requires a resolved anchor, so its incremental block
    must use the calendar regime (`period`), not `sim_period_ns`.

    Args:
        config_path: Path to write the YAML config to.
        kind: The records kind to declare the sole `state` table over.
    """
    config_path.write_text(
        "title: Test export\nmode: source\nincremental:\n  period: day\nsource:\n"
        f"  tables:\n  - name: {kind}\n    kind: {kind}\n",
        encoding="utf-8",
    )


def test_cmd_export_source_mode_next_supported(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """mode: source + --next is supported (the incremental flags are no
    longer source-mode-rejected)."""
    emit_subdir = tmp_path / "emit"
    emit_subdir.mkdir()
    emit_dir = build_source_test_emit(emit_subdir)
    config_path = tmp_path / "config.yaml"
    write_source_incremental_config(config_path)
    out = tmp_path / "wh.duckdb"

    exit_code = cmd_export(emit_dir, config_path, out, "duckdb", next_window=True)
    captured = capsys.readouterr()
    assert exit_code == 0
    assert "[w" in captured.out


def test_cmd_export_source_mode_from_to_supported(tmp_path: Path) -> None:
    """mode: source + --from/--to is supported (the incremental flags are no
    longer source-mode-rejected)."""
    emit_subdir = tmp_path / "emit"
    emit_subdir.mkdir()
    emit_dir = build_source_test_emit(emit_subdir)
    config_path = tmp_path / "config.yaml"
    write_source_config(config_path)
    out = tmp_path / "range.duckdb"

    exit_code = cmd_export(
        emit_dir,
        config_path,
        out,
        "duckdb",
        range_from="2024-01-01",
        range_to="2024-01-02",
    )
    assert exit_code == 0
    assert out.exists()


def write_base_config(config_path: Path) -> None:
    """Write a bare `mode: base` export config (no exclude/rename/slice_at).

    Args:
        config_path: Path to write the YAML config to.
    """
    config_path.write_text("title: Test export\nmode: base\n", encoding="utf-8")


def test_cmd_export_base_mode_duckdb_success(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """mode: base dispatches to export_base and prints per-table counts."""
    emit_subdir = tmp_path / "emit"
    emit_subdir.mkdir()
    emit_dir = build_base_test_emit(emit_subdir)
    config_path = tmp_path / "config.yaml"
    write_base_config(config_path)
    out_db = tmp_path / "out.duckdb"

    exit_code = cmd_export(emit_dir, config_path, out_db, "duckdb")
    captured = capsys.readouterr()
    assert exit_code == 0
    assert out_db.exists()
    assert "patient: 3 rows" in captured.out


def test_cmd_export_base_mode_from_to_supported(tmp_path: Path) -> None:
    """mode: base + --from/--to writes a standalone range export."""
    emit_subdir = tmp_path / "emit"
    emit_subdir.mkdir()
    emit_dir = build_base_test_emit(emit_subdir)
    config_path = tmp_path / "config.yaml"
    write_base_config(config_path)
    out = tmp_path / "range.duckdb"

    exit_code = cmd_export(
        emit_dir,
        config_path,
        out,
        "duckdb",
        range_from="2024-01-01",
        range_to="2024-01-03",
    )
    assert exit_code == 0
    assert out.exists()


def test_cmd_export_source_mode_no_anchor_surfaces_source_anchor_required(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """mode: source with no resolvable anchor -> SourceAnchorRequired, exit 1."""
    emit_subdir = tmp_path / "emit"
    emit_subdir.mkdir()
    emit_dir = build_source_test_emit(emit_subdir, with_runtime=False)
    config_path = tmp_path / "config.yaml"
    write_source_config(config_path)
    out = tmp_path / "out"

    exit_code = cmd_export(emit_dir, config_path, out, "csv")
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "ERROR" in captured.err
    assert "anchor" in captured.err.lower()


def test_cmd_export_source_mode_cli_flags_reach_anchor(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--base-date/--timezone reach the source anchor with no sidecar runtime."""
    emit_subdir = tmp_path / "emit"
    emit_subdir.mkdir()
    emit_dir = build_source_test_emit(emit_subdir, with_runtime=False)
    config_path = tmp_path / "config.yaml"
    write_source_config(config_path)
    out_dir = tmp_path / "out_csv"
    out_dir.mkdir()

    exit_code = cmd_export(
        emit_dir,
        config_path,
        out_dir,
        "csv",
        cli_base_date=datetime(2024, 6, 1, 0, 0, 0),
        cli_timezone="UTC",
    )
    assert exit_code == 0
    assert (out_dir / "location.csv").exists()


def test_cmd_export_source_mode_next_drip_to_drained(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A multi-window --next drip over mode: source exits 0 per calendar-day
    window (label-prefixed counts), then exits 3 once drained."""
    emit_dir = build_day_scale_source_emit(tmp_path / "emit")
    config_path = tmp_path / "config.yaml"
    write_source_incremental_config(config_path, kind="widget")
    out = tmp_path / "wh.duckdb"

    exit_codes: list[int] = []
    all_stdout: list[str] = []
    for _ in range(6):  # enough iterations to drain
        code = cmd_export(emit_dir, config_path, out, "duckdb", next_window=True)
        captured = capsys.readouterr()
        exit_codes.append(code)
        all_stdout.append(captured.out)
        if code == 3:
            break

    assert exit_codes[-1] == 3, f"Expected drained (3), got {exit_codes}"
    assert all(c == 0 for c in exit_codes[:-1]), (
        f"Expected 0 before drain, got {exit_codes}"
    )
    assert len(exit_codes) == 5, f"Expected 4 windows then drained, got {exit_codes}"

    for stdout in all_stdout[:-1]:
        assert "[w" in stdout, f"Expected label-prefix in: {stdout!r}"
        assert "widget" in stdout

    assert "drained" in all_stdout[-1].lower()


def test_main_export_source_mode_dispatches(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """main(['export', ...]) dispatches mode: source through the argparse path."""
    emit_subdir = tmp_path / "emit"
    emit_subdir.mkdir()
    emit_dir = build_source_test_emit(emit_subdir)
    config_path = tmp_path / "config.yaml"
    write_source_config(config_path)
    out_dir = tmp_path / "out_csv"
    out_dir.mkdir()

    exit_code = main(
        ["export", str(emit_dir), str(config_path), str(out_dir), "--fmt", "csv"]
    )
    assert exit_code == 0
    assert (out_dir / "location.csv").exists()


# ---------------------------------------------------------------------------
# Tests — full export with supplements (supplementary-tables sprint, Phase 2)
# ---------------------------------------------------------------------------

_REGION_CODE_CSV_TEXT = "code,label\nUS,United States\n"


def write_config_with_supplements(config_path: Path) -> None:
    """Write a `mode: dimensional` config declaring dim_customer plus a file
    supplement (`region_code.csv`, resolved beside `config_path`) and an
    inline supplement (`rate_tier`).

    Args:
        config_path: Path to write the YAML config to.
    """
    config = ExportConfig(
        title="Test export",
        mode="dimensional",
        dimensional=DimensionalConfig(
            tables=[
                TableDecl(
                    name="dim_customer",
                    role="dim",
                    scd="type1",
                    source=SourceDecl(grain="records", kind="customer"),
                    key=["id"],
                    columns=[ColumnDecl(name="id", **{"from": "record_id"})],
                )
            ]
        ),
        supplements=[
            SupplementDecl(
                name="region_code",
                file="region_code.csv",
                columns={"code": "VARCHAR", "label": "VARCHAR"},
            ),
            SupplementDecl(
                name="rate_tier",
                columns={"tier": "VARCHAR", "capacity": "BIGINT"},
                rows=[{"tier": "standard", "capacity": 10}],
            ),
        ],
    )
    config_path.write_text(
        yaml.dump(json.loads(config.model_dump_json()), allow_unicode=True),
        encoding="utf-8",
    )


def test_cmd_export_full_export_with_supplements_csv(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A file + inline supplement export end-to-end under CSV, exit 0, counts printed."""
    emit_dir = build_spanning_emit(tmp_path / "emit")
    config_path = tmp_path / "config.yaml"
    write_config_with_supplements(config_path)
    (config_path.parent / "region_code.csv").write_text(
        _REGION_CODE_CSV_TEXT, encoding="utf-8"
    )
    out_dir = tmp_path / "out_csv"
    out_dir.mkdir()

    exit_code = cmd_export(emit_dir, config_path, out_dir, "csv")
    captured = capsys.readouterr()
    assert exit_code == 0
    assert (out_dir / "dim_customer.csv").exists()
    assert (out_dir / "region_code.csv").exists()
    assert (out_dir / "rate_tier.csv").exists()
    assert "region_code: 1 rows" in captured.out
    assert "rate_tier: 1 rows" in captured.out


def test_cmd_export_full_export_with_supplements_duckdb(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A file + inline supplement export end-to-end under DuckDB, exit 0, counts printed."""
    emit_dir = build_spanning_emit(tmp_path / "emit")
    config_path = tmp_path / "config.yaml"
    write_config_with_supplements(config_path)
    (config_path.parent / "region_code.csv").write_text(
        _REGION_CODE_CSV_TEXT, encoding="utf-8"
    )
    out_db = tmp_path / "out.duckdb"

    exit_code = cmd_export(emit_dir, config_path, out_db, "duckdb")
    captured = capsys.readouterr()
    assert exit_code == 0
    assert out_db.exists()
    assert "region_code: 1 rows" in captured.out
    assert "rate_tier: 1 rows" in captured.out


def test_cmd_export_supplement_file_missing_exits_1_no_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A missing supplement file exits 1 with 'file not found' and writes nothing."""
    emit_dir = build_spanning_emit(tmp_path / "emit")
    config_path = tmp_path / "config.yaml"
    write_config_with_supplements(config_path)
    # region_code.csv is deliberately not written
    out_dir = tmp_path / "out_csv"
    out_dir.mkdir()

    exit_code = cmd_export(emit_dir, config_path, out_dir, "csv")
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "ERROR" in captured.err
    assert "supplement 'region_code'" in captured.err
    assert "file not found" in captured.err
    assert list(out_dir.iterdir()) == []


def test_cmd_export_supplement_source_is_output_exits_1_target_empty(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A supplement source sitting inside the CSV output dir exits 1, no export
    output written (the pre-existing source file itself is untouched)."""
    emit_dir = build_spanning_emit(tmp_path / "emit")
    out_dir = tmp_path / "out_csv"
    out_dir.mkdir()
    config_path = out_dir / "config.yaml"
    write_config_with_supplements(config_path)
    (out_dir / "region_code.csv").write_text(_REGION_CODE_CSV_TEXT, encoding="utf-8")

    exit_code = cmd_export(emit_dir, config_path, out_dir, "csv")
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "ERROR" in captured.err
    assert not (out_dir / "dim_customer.csv").exists()
    assert not (out_dir / "rate_tier.csv").exists()
    assert not (out_dir / "dimensional-readme.md").exists()
    assert not (out_dir / "dimensional-manifest.json").exists()


def test_cmd_export_supplements_under_source_mode_exits_1_at_load(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`supplements` under `mode: source` is refused at config load, exit 1."""
    missing_emit = tmp_path / "no_such_emit"
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        "title: Test export\nmode: source\n"
        "source:\n  tables:\n  - name: location\n    kind: location\n"
        "supplements:\n  - name: region_code\n    file: region_code.csv\n"
        "    columns: {code: VARCHAR}\n",
        encoding="utf-8",
    )
    out = tmp_path / "out"

    exit_code = cmd_export(missing_emit, config_path, out, "csv")
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "ERROR" in captured.err
    assert "supplements" in captured.err.lower()
    assert not out.exists()


# ---------------------------------------------------------------------------
# Tests — incremental delivery with supplements (supplementary-tables
# sprint, Phase 3)
# ---------------------------------------------------------------------------


def write_incremental_config_with_supplements(
    config_path: Path, sim_period_ns: int = _INCR_PERIOD_NS
) -> None:
    """Write an incremental `dim_entity` config (matching
    `build_incremental_emit`) declaring a file supplement (`region_code.csv`,
    resolved beside `config_path`) and an inline supplement (`rate_tier`).

    Args:
        config_path: Path to write the YAML config to.
        sim_period_ns: Window size in nanoseconds.
    """
    config_dict: dict[str, object] = {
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
        "supplements": [
            {
                "name": "region_code",
                "file": "region_code.csv",
                "columns": {"code": "VARCHAR", "label": "VARCHAR"},
            },
            {
                "name": "rate_tier",
                "columns": {"tier": "VARCHAR", "capacity": "BIGINT"},
                "rows": [{"tier": "standard", "capacity": 10}],
            },
        ],
    }
    config_path.write_text(yaml.dump(config_dict, allow_unicode=True), encoding="utf-8")


def test_cmd_export_next_csv_with_supplement_prints_supplement_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--next` CSV with a supplement exits 0 and prints its row-count line."""
    emit_dir = build_incremental_emit(tmp_path, slice_at=250)
    config_path = tmp_path / "config.yaml"
    write_incremental_config_with_supplements(config_path)
    (config_path.parent / "region_code.csv").write_text(
        _REGION_CODE_CSV_TEXT, encoding="utf-8"
    )
    out = tmp_path / "drops"

    exit_code = cmd_export(emit_dir, config_path, out, "csv", next_window=True)
    captured = capsys.readouterr()
    assert exit_code == 0
    assert "region_code: 1 rows" in captured.out
    assert "rate_tier: 1 rows" in captured.out


def test_cmd_export_next_duckdb_with_supplement_prints_supplement_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--next` DuckDB with a supplement exits 0 and prints its row-count line."""
    emit_dir = build_incremental_emit(tmp_path, slice_at=250)
    config_path = tmp_path / "config.yaml"
    write_incremental_config_with_supplements(config_path)
    (config_path.parent / "region_code.csv").write_text(
        _REGION_CODE_CSV_TEXT, encoding="utf-8"
    )
    out = tmp_path / "wh.duckdb"

    exit_code = cmd_export(emit_dir, config_path, out, "duckdb", next_window=True)
    captured = capsys.readouterr()
    assert exit_code == 0
    assert "region_code: 1 rows" in captured.out
    assert "rate_tier: 1 rows" in captured.out


def test_cmd_export_range_with_supplement_prints_supplement_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--from`/`--to` with a supplement exits 0 and prints its row-count line."""
    emit_dir = build_incremental_emit(tmp_path, slice_at=250)
    config_path = tmp_path / "config.yaml"
    write_incremental_config_with_supplements(config_path)
    (config_path.parent / "region_code.csv").write_text(
        _REGION_CODE_CSV_TEXT, encoding="utf-8"
    )
    out = tmp_path / "range_out.duckdb"

    exit_code = cmd_export(
        emit_dir, config_path, out, "duckdb", range_from="0", range_to="200"
    )
    captured = capsys.readouterr()
    assert exit_code == 0
    assert "region_code: 1 rows" in captured.out
    assert "rate_tier: 1 rows" in captured.out


def test_cmd_export_next_csv_mid_drip_supplement_edit_exits_1_fingerprint(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A `--next` CSV drip whose supplement source is edited between calls
    exits 1 on the next call, with the fingerprint mismatch message."""
    emit_dir = build_incremental_emit(tmp_path, slice_at=250)
    config_path = tmp_path / "config.yaml"
    write_incremental_config_with_supplements(config_path)
    region_path = config_path.parent / "region_code.csv"
    region_path.write_text(_REGION_CODE_CSV_TEXT, encoding="utf-8")
    out = tmp_path / "drops"

    first = cmd_export(emit_dir, config_path, out, "csv", next_window=True)
    capsys.readouterr()
    assert first == 0

    region_path.write_text("code,label\nUS,United States (edited)\n", encoding="utf-8")

    second = cmd_export(emit_dir, config_path, out, "csv", next_window=True)
    captured = capsys.readouterr()
    assert second == 1
    assert "ERROR" in captured.err
    assert "fingerprint" in captured.err.lower()


# ---------------------------------------------------------------------------
# Output target: directories created, an earlier run never written over
# ---------------------------------------------------------------------------

_TARGET_CASES = [
    (mode, fmt)
    for mode in ("dimensional", "source", "base")
    for fmt in ("csv", "duckdb")
]


def _target_case(tmp_path: Path, mode: str) -> tuple[Path, Path, str]:
    """One mode's (emit directory, config path, output table name)."""
    emit_dir, config_path = tmp_path / "emit", tmp_path / "config.yaml"
    if mode == "dimensional":
        build_spanning_emit(emit_dir)
        write_minimal_config(config_path)
        return emit_dir, config_path, "dim_customer"
    emit_dir.mkdir()
    if mode == "source":
        build_source_test_emit(emit_dir)
        write_source_config(config_path)
        return emit_dir, config_path, "location"
    build_base_test_emit(emit_dir)
    write_base_config(config_path)
    return emit_dir, config_path, "patient"


def _target_files(directory: Path) -> dict[str, bytes]:
    """Every entry of `directory` with its bytes."""
    return {path.name: path.read_bytes() for path in directory.iterdir()}


@pytest.mark.parametrize(("mode", "fmt"), _TARGET_CASES)
def test_cmd_export_creates_directories_and_refuses_a_second_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], mode: str, fmt: str
) -> None:
    """A missing nested directory is created; the same command again exits 1
    naming the file (csv) or the table (duckdb), every byte unchanged."""
    emit_dir, config_path, table = _target_case(tmp_path, mode)
    directory = tmp_path / "not" / "there"
    out = directory if fmt == "csv" else directory / "wh.duckdb"

    assert cmd_export(emit_dir, config_path, out, fmt) == 0
    before = _target_files(directory)
    capsys.readouterr()

    assert cmd_export(emit_dir, config_path, out, fmt) == 1
    captured = capsys.readouterr()
    in_the_way = str(out / f"{mode}-readme.md") if fmt == "csv" else table
    assert in_the_way in captured.err
    assert str(out) in captured.err
    assert captured.out == ""
    assert _target_files(directory) == before


_COMPILE_STEPS = [
    ("dimensional", "dimensional.engine.build_query_specs"),
    ("source", "source.engine.build_source_plan"),
    ("base", "base.engine.build_base_query_specs"),
]


def _forbid_compile(monkeypatch: pytest.MonkeyPatch, compile_step: str) -> None:
    """Fail the test when the mode's compile is reached."""

    def _no_compile(*_args: object, **_kwargs: object) -> None:
        pytest.fail("the compile ran before the target was checked")

    monkeypatch.setattr(f"fabulexa_forge.exporters.{compile_step}", _no_compile)


@pytest.mark.parametrize(("mode", "compile_step"), _COMPILE_STEPS)
def test_cmd_export_csv_re_run_is_refused_before_the_compile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, compile_step: str
) -> None:
    """The README and manifest of the earlier run are enough to refuse."""
    emit_dir, config_path, _table = _target_case(tmp_path, mode)
    out = tmp_path / "out"
    assert cmd_export(emit_dir, config_path, out, "csv") == 0

    _forbid_compile(monkeypatch, compile_step)
    assert cmd_export(emit_dir, config_path, out, "csv") == 1


@pytest.mark.parametrize(("mode", "compile_step"), _COMPILE_STEPS)
def test_cmd_export_csv_onto_a_file_is_refused_before_the_compile(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    mode: str,
    compile_step: str,
) -> None:
    """A regular file where the CSV directory goes is refused by name, unchanged."""
    emit_dir, config_path, _table = _target_case(tmp_path, mode)
    out = tmp_path / "out"
    out.write_bytes(b"mine")

    _forbid_compile(monkeypatch, compile_step)
    assert cmd_export(emit_dir, config_path, out, "csv") == 1
    assert f"{out} exists and is not a directory" in capsys.readouterr().err
    assert out.read_bytes() == b"mine"


@pytest.mark.parametrize(("mode", "fmt"), _TARGET_CASES)
def test_cmd_export_refuses_a_target_of_the_wrong_sort(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], mode: str, fmt: str
) -> None:
    """`out` is a regular file under csv, or a directory under duckdb: exit 1
    naming it, and it stays as it was."""
    emit_dir, config_path, _table = _target_case(tmp_path, mode)
    out = tmp_path / "target"
    if fmt == "csv":
        out.write_text("mine", encoding="utf-8")
    else:
        out.mkdir()

    assert cmd_export(emit_dir, config_path, out, fmt) == 1
    assert str(out) in capsys.readouterr().err
    if fmt == "csv":
        assert out.read_text(encoding="utf-8") == "mine"
    else:
        assert list(out.iterdir()) == []


@pytest.mark.parametrize("fmt", ["csv", "duckdb"])
def test_cmd_export_prints_what_a_failed_undo_left(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fmt: str,
) -> None:
    """An export that fails and cannot be undone exits 1: stderr holds the error,
    then one line naming what was left and where."""
    emit_dir, config_path, table = _target_case(tmp_path, "dimensional")
    out = tmp_path / "out" if fmt == "csv" else tmp_path / "wh.duckdb"
    table_file = out / f"{table}.csv"

    def _fail_beyond_undo(*_args: object, **_kwargs: object) -> None:
        """Put something the undo cannot remove in the table's place, and fail."""
        if fmt == "csv":
            table_file.unlink()
            table_file.mkdir()
        else:
            with duckdb.connect(str(out)) as conn:
                conn.execute(f"DROP TABLE {table}")
                conn.execute(f"CREATE VIEW {table} AS SELECT 1 AS id")
        raise ExportRuntimeError("simulated failure")

    monkeypatch.setattr(
        "fabulexa_forge.exporters.dimensional.engine.write_companion_artifacts",
        _fail_beyond_undo,
    )
    assert cmd_export(emit_dir, config_path, out, fmt) == 1

    captured = capsys.readouterr()
    error, note = captured.err.splitlines()[-2:]
    assert error == "ERROR: simulated failure"
    left = str(table_file) if fmt == "csv" else f"tables in {out} ({table})"
    assert f"may have left {left}: " in note
    assert captured.out == ""
