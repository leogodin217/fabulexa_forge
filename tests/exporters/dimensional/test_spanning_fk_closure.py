"""The FK-validity gate over the spanning dimensional config (Principle #4).

Every non-`NULL` value of every `fk` column of `spanning_dimensional_config()`
is a value of its destination dim's key column — the column projecting the
FK's resolved surface (`target_key`, else the destination kind's `keys`
election, else `record_id`). Checked on the written DuckDB and CSV outputs,
on the compile over the truncated tape at T=30 and at the slice, and the
config's two-window windowed export completes with the engine kind's
truncated relation carrying `ref_kind__subject` at each horizon. Witness rows
are in `_spanning.py`'s module docstring.
"""

from __future__ import annotations

import csv
from typing import TYPE_CHECKING, Literal

import duckdb
import pytest
from _support.notices import discard_notice_sink

from exporters.dimensional._spanning import spanning_dimensional_config
from fabulexa_forge.derivations.guard import require_single_branch
from fabulexa_forge.derivations.truncated_tape import open_truncated_tape
from fabulexa_forge.exporters.dimensional.engine import (
    build_query_specs,
)
from fabulexa_forge.exporters.dimensional.export import export_dimensional
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.incremental.driver import export_window
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.config.models import ExportConfig
    from fabulexa_forge.reader.emit import Emit

_Tables = dict[str, dict[str, list[object]]]
"""Exported tables by name, each by column."""

_ENGINE_TABLE = "records__engine__decision"
"""The engine kind whose any-kind `subject` edge the config follows."""

_FIRST_WINDOW_END = 50
"""The first window is [0, 50); the second runs from 50 through the slice."""

_HORIZON = 30
"""The mid-run truncation horizon of claim 22."""


# ---------------------------------------------------------------------------
# The FK-validity oracle
# ---------------------------------------------------------------------------


def _fk_edges(config: ExportConfig) -> list[tuple[str, str, str, str]]:
    """Every (table, fk column, destination, destination key column) of the
    config: the destination column is the one `from:` the FK's resolved
    surface."""
    assert config.dimensional is not None
    keys = config.keys or {}
    dims = {table.name: table for table in config.dimensional.tables}
    edges = []
    for table in config.dimensional.tables:
        for column in table.columns:
            if column.fk is None:
                continue
            destination = dims[column.fk.to]
            surface = column.fk.target_key or keys.get(
                destination.source.kind, "record_id"
            )
            (key_column,) = (
                c.name
                for c in destination.columns
                if c.from_ == surface and c.name in destination.key
            )
            edges.append((table.name, column.name, destination.name, key_column))
    return edges


def _present(values: list[object]) -> set[str]:
    """The non-NULL values, as text (CSV writes NULL as an empty field)."""
    return {str(value) for value in values if value is not None and value != ""}


def _dangling(tables: _Tables, config: ExportConfig) -> dict[str, set[str]]:
    """Each `table.fk_column`'s non-NULL values absent from its destination's
    key column; empty when every FK closes."""
    dangling = {}
    for table, column, destination, key_column in _fk_edges(config):
        outside = _present(tables[table][column]) - _present(
            tables[destination][key_column]
        )
        if outside:
            dangling[f"{table}.{column}"] = outside
    return dangling


def _resolved(tables: _Tables, config: ExportConfig) -> dict[str, int]:
    """Each `table.fk_column`'s count of non-NULL values."""
    return {
        f"{table}.{column}": len(_present(tables[table][column]))
        for table, column, _destination, _key in _fk_edges(config)
    }


def _by_key(
    rows: dict[str, list[object]], key: str, column: str
) -> dict[object, object]:
    """`column` by the table's `key` column."""
    return dict(zip(rows[key], rows[column], strict=True))


# ---------------------------------------------------------------------------
# Readers
# ---------------------------------------------------------------------------


def _read_duckdb(path: Path) -> _Tables:
    """Every table of the written DuckDB file, by column."""
    with duckdb.connect(str(path), read_only=True) as conn:
        names = [row[0] for row in conn.execute("SHOW TABLES").fetchall()]
        return {
            name: conn.execute(f'SELECT * FROM "{name}"')
            .fetch_arrow_table()
            .to_pydict()
            for name in names
        }


def _read_csv(out_dir: Path) -> _Tables:
    """Every `<table>.csv` of the written directory, by column."""
    tables: _Tables = {}
    for path in sorted(out_dir.glob("*.csv")):
        with path.open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        assert rows, f"{path.name} is empty"
        tables[path.stem] = {name: [row[name] for row in rows] for name in rows[0]}
    return tables


def _slice_at(emit: Emit) -> int:
    """The sole branch's `slice_at`."""
    fork_path = require_single_branch(emit.sidecar)
    (branch,) = (b for b in emit.sidecar.branches() if b.fork_path == fork_path)
    assert branch.slice_at is not None
    return branch.slice_at


def _compile_at(emit_dir: Path, config: ExportConfig, at: int | None) -> _Tables:
    """Compile the config over the truncated tape at `at` (the slice when None)
    and run every table; each by column."""
    assert config.dimensional is not None
    with open_emit(emit_dir) as emit:
        horizon = _slice_at(emit) if at is None else at
        tape = open_truncated_tape(
            emit.sidecar, require_single_branch(emit.sidecar), horizon
        )
        emit.register_staged(tape.staged)
        tape_emit = emit.with_sidecar(tape.sidecar)
        specs = build_query_specs(
            tape_emit,
            config.dimensional,
            None,
            None,
            discard_notice_sink,
            tape.base_relations,
            election=resolve_election(emit.sidecar, config.keys),
            tables=None,
        )
        return {
            spec.table_name: tape_emit.query_typed(spec.sql, ()).data.to_pydict()
            for spec in specs
        }


# ---------------------------------------------------------------------------
# Claim 21: the written outputs
# ---------------------------------------------------------------------------


def _export(emit_dir: Path, out: Path, fmt: Literal["csv", "duckdb"]) -> _Tables:
    """Export the spanning config in `fmt` to `out`; the tables read back."""
    if fmt == "csv":
        out.mkdir()
    with open_emit(emit_dir) as emit:
        export_dimensional(
            emit,
            spanning_dimensional_config(),
            out,
            fmt,
            None,
            discard_notice_sink,
            None,
            supplements=(),
        )
    return _read_csv(out) if fmt == "csv" else _read_duckdb(out)


@pytest.mark.parametrize(
    ("fmt", "out_name"), [("duckdb", "out.duckdb"), ("csv", "out")]
)
def test_written_fk_values_are_destination_keys(
    spanning_dir: Path, tmp_path: Path, fmt: Literal["csv", "duckdb"], out_name: str
) -> None:
    """Claim 21: in the DuckDB and the CSV output, every non-NULL value of
    every FK column is a value of its destination's key column, and every FK
    column resolves at least one row (the check is not vacuous)."""
    config = spanning_dimensional_config()

    tables = _export(spanning_dir, tmp_path / out_name, fmt)

    assert _dangling(tables, config) == {}
    assert all(_resolved(tables, config).values()), _resolved(tables, config)


# ---------------------------------------------------------------------------
# Claim 22: truncated-tape horizons
# ---------------------------------------------------------------------------


def test_fk_values_are_destination_keys_at_each_horizon(spanning_dir: Path) -> None:
    """Claim 22: compiled over the truncated tape at T=30 and at the slice,
    every FK closes over its destination — through the fixed `courier` edge
    (o01/o02 -> staff r01, o03 -> agency r02 at both horizons; k01 is not yet
    gold at 30) and the any-kind `subject` edge (no decision exists at 30;
    x01 -> k01, x02 -> o03 at the slice)."""
    config = spanning_dimensional_config()

    early = _compile_at(spanning_dir, config, _HORIZON)
    late = _compile_at(spanning_dir, config, None)

    for tables in (early, late):
        assert _dangling(tables, config) == {}
        orders = tables["fact_order"]
        assert _by_key(orders, "order_id", "staff_courier_key") == {
            "o01": 0,
            "o02": 0,
            "o03": None,
        }
        assert _by_key(orders, "order_id", "agency_courier_key") == {
            "o01": None,
            "o02": None,
            "o03": 1,
        }
    assert early["fact_order"]["gold_customer_key"] == [None, None, None]
    assert early["fact_decision"]["decision_id"] == []
    decisions = late["fact_decision"]
    assert _by_key(decisions, "decision_id", "customer_key") == {"x01": 0, "x02": None}
    assert _by_key(decisions, "decision_id", "order_id") == {"x01": None, "x02": "o03"}


# ---------------------------------------------------------------------------
# Claim 26: the two-window windowed export
# ---------------------------------------------------------------------------


def _subject_kinds_at(emit: Emit, at: int) -> tuple[list[str], list[object]]:
    """The engine kind's truncated relation at `at`: its sidecar column names
    and the `ref_kind__subject` values the relation itself yields."""
    tape = open_truncated_tape(emit.sidecar, require_single_branch(emit.sidecar), at)
    emit.register_staged(tape.staged)
    columns = [column.name for column in tape.sidecar.columns(_ENGINE_TABLE)]
    relation = tape.base_relations[_ENGINE_TABLE]
    kinds = emit.query_typed(
        f'SELECT "ref_kind__subject" FROM ({relation}) ORDER BY "record_index"', ()
    ).data.to_pydict()["ref_kind__subject"]
    return columns, kinds


def test_two_window_export_carries_subject_kind_at_each_horizon(
    spanning_dir: Path, tmp_path: Path
) -> None:
    """Claim 26: the config's windowed export over [0, 50) and [50, slice]
    completes, and the engine kind's truncated relation at each window's
    horizon carries `ref_kind__subject` (x01's `customer` at 49; x01's and
    x02's `customer`, `order` at the slice)."""
    config = spanning_dimensional_config()
    assert config.dimensional is not None
    declared = {table.name for table in config.dimensional.tables}

    with open_emit(spanning_dir) as emit:
        bounds = ((0, _FIRST_WINDOW_END), (_FIRST_WINDOW_END, _slice_at(emit) + 1))
        horizons = []
        for start, end in bounds:
            window = Window(index=None, start_ns=start, end_ns=end, label=f"w{start}")
            result = export_window(
                emit,
                config,
                tmp_path / f"{window.label}.duckdb",
                "duckdb",
                None,
                window,
                None,
                discard_notice_sink,
                None,
                supplements=(),
            )
            assert set(result.row_counts) == declared
            horizons.append(_subject_kinds_at(emit, end - 1))

    (early_columns, early_kinds), (late_columns, late_kinds) = horizons
    assert "ref_kind__subject" in early_columns
    assert "ref_kind__subject" in late_columns
    assert early_kinds == ["customer"]
    assert late_kinds == ["customer", "order"]
