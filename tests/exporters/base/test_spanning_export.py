"""Tests for a base export of the spanning fixture (claims 55, 56, 57, 59, 75).

Every emit is the spanning fixture (`_support.spanning`), or the fixture with
its `DUPLICATED_K01_ROW` defect, written through `write_emit` only; its module
docstring names every record cited here. Exports run through `export_base`
(full) or `export_window` (an explicit range); the exported DuckDB is read
back as the dataset, the emit through the reader.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.spanning import DUPLICATED_K01_ROW, write_spanning

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import BaseConfig, ExportConfig
from fabulexa_forge.derivations.state_at import build_state_at_end_sql
from fabulexa_forge.exporters.base.engine import export_base
from fabulexa_forge.incremental.driver import export_window
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path
    from typing import Literal

    from fabulexa_forge.notices import Notice

#: The `slice_at` every sliced case uses: after o03's creation (20) and before
#: its lifecycle starts (50) and q02's head moves to k02 (60).
_SLICE_AT = 40

#: Every records kind the spanning fixture declares, in sidecar order.
_KINDS = (
    "courier",
    "customer",
    "depot",
    "engine__decision",
    "engine__pairing",
    "engine__queue",
    "order",
    "parcel",
)


@pytest.fixture(scope="module")
def spanning(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The positive spanning fixture, written once for the module."""
    dest = tmp_path_factory.mktemp("spanning")
    write_spanning(dest, None)
    return dest


def _base_config(slice_at: int | None, include_origin: bool = False) -> ExportConfig:
    """`mode: base`, sliced at `slice_at` when not None, with the origin
    columns under `include_origin`."""
    if slice_at is None and not include_origin:
        return ExportConfig(title="Test export", mode="base")
    return ExportConfig(
        title="Test export",
        mode="base",
        base=BaseConfig(slice_at=slice_at, include_origin=include_origin or None),
    )


def _export_duckdb(
    emit_dir: Path, out: Path, slice_at: int | None, include_origin: bool = False
) -> Path:
    """Export `emit_dir` in base mode to the DuckDB file `out`."""
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        export_base(
            emit,
            _base_config(slice_at, include_origin),
            out,
            "duckdb",
            anchor,
            discard_notice_sink,
            None,
        )
    return out


def _read_table(
    dataset: Path, table: str, columns: tuple[str, ...]
) -> list[tuple[object, ...]]:
    """The named columns of one exported table, in stored row order."""
    select = ", ".join(f'"{column}"' for column in columns)
    conn = duckdb.connect(str(dataset), read_only=True)
    try:
        return conn.execute(f'SELECT {select} FROM "{table}"').fetchall()
    finally:
        conn.close()


def _column_names(dataset: Path, table: str) -> list[str]:
    """One exported table's column names, in order."""
    conn = duckdb.connect(str(dataset), read_only=True)
    try:
        return [str(row[0]) for row in conn.execute(f'DESCRIBE "{table}"').fetchall()]
    finally:
        conn.close()


def _records_origins(emit_dir: Path, kind: str) -> dict[object, tuple[object, ...]]:
    """`record_id` -> (`origin`, `origin_number`) from `records__<kind>`."""
    with open_emit(emit_dir) as emit:
        rows = emit.query(
            'SELECT DISTINCT "record_id", "origin", "origin_number"'
            f' FROM "records__{kind}"',
            (),
        )
    return {row[0]: tuple(row[1:]) for row in rows}


@pytest.mark.parametrize("slice_at", [None, _SLICE_AT], ids=["end", "sliced"])
@pytest.mark.parametrize("kind", _KINDS)
def test_origin_columns_follow_deactivated_at_equal_records(
    spanning: Path, tmp_path: Path, kind: str, slice_at: int | None
) -> None:
    """Claim 56: under `include_origin` every base table carries `origin` then
    `origin_number` immediately after `deactivated_at`, equal to the records
    values, at the tape's end and under `slice_at`."""
    dataset = _export_duckdb(spanning, tmp_path / "base.duckdb", slice_at, True)

    names = _column_names(dataset, kind)
    after = names.index("deactivated_at") + 1
    assert names[after : after + 2] == ["origin", "origin_number"]
    exported = {
        row[0]: tuple(row[1:])
        for row in _read_table(dataset, kind, ("id", "origin", "origin_number"))
    }
    records = _records_origins(spanning, kind)
    assert exported == {rid: records[rid] for rid in exported}


@pytest.mark.parametrize("slice_at", [None, _SLICE_AT], ids=["end", "sliced"])
@pytest.mark.parametrize("kind", _KINDS)
def test_without_include_origin_only_the_origin_columns_leave(
    spanning: Path, tmp_path: Path, kind: str, slice_at: int | None
) -> None:
    """By default no table has `origin` or `origin_number`, and every other
    column and row is the export under `include_origin` without them, in the
    same order."""
    shown = _export_duckdb(spanning, tmp_path / "on.duckdb", slice_at, True)
    left_out = _export_duckdb(spanning, tmp_path / "off.duckdb", slice_at)

    kept = tuple(
        name
        for name in _column_names(shown, kind)
        if name not in ("origin", "origin_number")
    )
    assert _column_names(left_out, kind) == list(kept)
    assert _read_table(left_out, kind, kept) == _read_table(shown, kind, kept)


def test_duplicated_row_carried_as_often_as_state_at(tmp_path: Path) -> None:
    """Claim 57: with `DUPLICATED_K01_ROW`, `customer` carries k01 exactly as
    many times as state-at does; the origin join adds no rows."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_spanning(emit_dir, DUPLICATED_K01_ROW)
    with open_emit(emit_dir) as emit:
        sql = build_state_at_end_sql(
            emit.sidecar,
            "trunk",
            "customer",
            frozenset(),
            record_identity=(),
            index_cells=False,
        )
        state_at = emit.query(
            f"SELECT count(*) FROM ({sql}) WHERE \"record_id\" = 'k01'", ()
        )[0][0]
    for include_origin in (False, True):
        dataset = _export_duckdb(
            emit_dir, tmp_path / f"base-{include_origin}.duckdb", None, include_origin
        )
        exported = [
            row for row in _read_table(dataset, "customer", ("id",)) if row[0] == "k01"
        ]
        assert len(exported) == state_at


@pytest.mark.parametrize(
    ("slice_at", "expected"),
    [(_SLICE_AT, ("o03", "order", 1)), (None, ("k02", "customer", 1))],
    ids=["sliced", "end"],
)
def test_tracked_head_reflects_as_of_value(
    spanning: Path, tmp_path: Path, slice_at: int | None, expected: tuple[object, ...]
) -> None:
    """Claim 59 (spanning half): q02's tracked `head` pair and key reflect the
    as-of value — (o03, order, o03's key 1) at `slice_at` 40, (k02,
    customer, k02's key 1) at the tape's end."""
    dataset = _export_duckdb(spanning, tmp_path / "base.duckdb", slice_at)

    rows = _read_table(
        dataset, "engine__queue", ("id", "prop__head", "ref_kind__head", "head_key")
    )
    assert {row[0]: tuple(row[1:]) for row in rows}["q02"] == expected


def test_never_started_lifecycle_state_null_run_zero(
    spanning: Path, tmp_path: Path
) -> None:
    """Claim 55 (base half): under `slice_at` 40, o03 — created at 20, placed
    at 50 — shows `prop__state__fulfilment` NULL and `prop__run__fulfilment` 0."""
    dataset = _export_duckdb(spanning, tmp_path / "base.duckdb", _SLICE_AT)

    rows = _read_table(
        dataset, "order", ("id", "prop__state__fulfilment", "prop__run__fulfilment")
    )
    assert {row[0]: tuple(row[1:]) for row in rows}["o03"] == (None, 0)


def _export_once(
    emit_dir: Path, out: Path, fmt: Literal["csv", "duckdb"], windowed: bool
) -> list[Notice]:
    """One base export of `emit_dir` to `out` — full through `export_base`, or
    the explicit range [0, `_SLICE_AT`) through `export_window` — returning
    its notice sequence. A full CSV export writes into an existing directory;
    a range creates its own."""
    if fmt == "csv" and not windowed:
        out.mkdir()
    sink = RecordingNoticeSink()
    config = _base_config(None)
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        if windowed:
            window = Window(index=None, start_ns=0, end_ns=_SLICE_AT, label="range")
            export_window(emit, config, out, fmt, anchor, window, None, sink, None, ())
        else:
            export_base(emit, config, out, fmt, anchor, sink, None)
    return sink.notices


def _csv_contents(out: Path) -> dict[str, bytes]:
    """Every CSV file under `out`, by relative path -> bytes."""
    return {
        str(path.relative_to(out)): path.read_bytes()
        for path in sorted(out.rglob("*.csv"))
    }


def _duckdb_contents(dataset: Path) -> dict[str, tuple[object, ...]]:
    """Every table of `dataset` -> (its DESCRIBE rows, its rows in stored order)."""
    conn = duckdb.connect(str(dataset), read_only=True)
    try:
        tables = sorted(str(row[0]) for row in conn.execute("SHOW TABLES").fetchall())
        return {
            table: (
                conn.execute(f'DESCRIBE "{table}"').fetchall(),
                conn.execute(f'SELECT * FROM "{table}"').fetchall(),
            )
            for table in tables
        }
    finally:
        conn.close()


@pytest.mark.parametrize("windowed", [False, True], ids=["full", "windowed"])
def test_two_csv_exports_byte_identical(
    spanning: Path, tmp_path: Path, windowed: bool
) -> None:
    """Claim 75 (base half): two CSV exports of one config are byte-identical,
    with identical notice sequences."""
    first, second = tmp_path / "first", tmp_path / "second"
    notices = [_export_once(spanning, out, "csv", windowed) for out in (first, second)]

    assert _csv_contents(first)
    assert _csv_contents(first) == _csv_contents(second)
    assert notices[0] == notices[1]


@pytest.mark.parametrize("windowed", [False, True], ids=["full", "windowed"])
def test_two_duckdb_exports_content_identical(
    spanning: Path, tmp_path: Path, windowed: bool
) -> None:
    """Claim 75 (base half): two DuckDB exports of one config are
    content-identical (tables, columns, types, ordered rows), with identical
    notice sequences."""
    first, second = tmp_path / "first.duckdb", tmp_path / "second.duckdb"
    notices = [
        _export_once(spanning, out, "duckdb", windowed) for out in (first, second)
    ]

    assert _duckdb_contents(first)
    assert _duckdb_contents(first) == _duckdb_contents(second)
    assert notices[0] == notices[1]
