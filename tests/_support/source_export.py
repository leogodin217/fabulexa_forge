"""Read source-mode output tables, with the `reference-unrenderable` notices
the compile delivered, at the one-shot export or at a horizon compile.

The source reference-rendering tests (its unresolved references, its declared
targets) read tables the way the mode delivers them: `export_source` to a
DuckDB file (the one-shot export, the notice delivered before any data), the
windowed compile (`build_windowed_source_query_specs`, a drip window) or the
horizon compile (`build_source_horizon_specs`, shaped `state(T)`'s compile).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import duckdb

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.source.engine import (
    build_source_horizon_specs,
    build_windowed_source_query_specs,
    export_source,
)
from fabulexa_forge.notices import REFERENCE_UNRENDERABLE
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.exporters.query_spec import QuerySpec
    from fabulexa_forge.incremental.windows import Window
    from fabulexa_forge.notices import Notice
    from fabulexa_forge.reader.emit import Emit


@dataclass(frozen=True)
class SourceTables:
    """One source compile's output tables, read back.

    Attributes:
        types: Output table -> {column -> DuckDB type}, SELECT order.
        rows: Output table -> each row as {column -> value}, delivery order.
        unrenderable: The compile's `reference-unrenderable` notices, in
            delivery order.
        notices: Every notice the compile delivered, in delivery order.
    """

    types: dict[str, dict[str, str]]
    rows: dict[str, list[dict[str, object]]]
    unrenderable: list[Notice]
    notices: list[Notice]


def _anchor(emit: Emit) -> EffectiveAnchor:
    """The emit's own `runtime` anchor (source requires one)."""
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    assert anchor is not None
    return anchor


def _read_specs(
    emit: Emit, specs: list[QuerySpec]
) -> tuple[dict[str, dict[str, str]], dict[str, list[dict[str, object]]]]:
    """Each spec's (column -> type) and rows, run against the open emit."""
    types: dict[str, dict[str, str]] = {}
    rows: dict[str, list[dict[str, object]]] = {}
    for spec in specs:
        described = emit.query(f"DESCRIBE {spec.sql}", ())
        types[spec.table_name] = {str(row[0]): str(row[1]) for row in described}
        rows[spec.table_name] = [
            dict(zip(types[spec.table_name], row, strict=True))
            for row in emit.query(spec.sql, ())
        ]
    return types, rows


def _tables(
    types: dict[str, dict[str, str]],
    rows: dict[str, list[dict[str, object]]],
    notices: list[Notice],
) -> SourceTables:
    """The read-back tables with the compile's notices."""
    unrenderable = [n for n in notices if n.code == REFERENCE_UNRENDERABLE]
    return SourceTables(
        types=types, rows=rows, unrenderable=unrenderable, notices=notices
    )


def export_source_tables(
    emit_dir: Path, config: Mapping[str, object], out: Path
) -> SourceTables:
    """Export `emit_dir` in source under `config` (as an author writes it) to
    the DuckDB file `out` and read every written table back.

    Args:
        emit_dir: The bundle to export.
        config: The export config's mapping (`mode: source` included).
        out: The DuckDB file to write (must not exist).

    Returns:
        The written tables, with the export's `reference-unrenderable`
        notices.
    """
    notices: list[Notice] = []
    with open_emit(emit_dir) as emit:
        export_source(
            emit,
            ExportConfig.model_validate(config),
            out,
            "duckdb",
            _anchor(emit),
            notices.append,
            None,
        )
    types: dict[str, dict[str, str]] = {}
    rows: dict[str, list[dict[str, object]]] = {}
    with duckdb.connect(str(out), read_only=True) as conn:
        for (name,) in conn.execute("SHOW TABLES").fetchall():
            described = conn.execute(f'DESCRIBE "{name}"').fetchall()
            types[name] = {str(row[0]): str(row[1]) for row in described}
            rows[name] = [
                dict(zip(types[name], row, strict=True))
                for row in conn.execute(f'SELECT * FROM "{name}"').fetchall()
            ]
    return _tables(types, rows, notices)


def compile_source_window(
    emit_dir: Path, config: Mapping[str, object], window: Window
) -> SourceTables:
    """Compile `emit_dir` in source under `config` for the drip `window`
    (`build_windowed_source_query_specs`) and read every table back.

    Args:
        emit_dir: The bundle to compile.
        config: The export config's mapping (`mode: source` included).
        window: The half-open window.

    Returns:
        The window's tables, with its compile's `reference-unrenderable`
        notices.
    """
    notices: list[Notice] = []
    parsed = ExportConfig.model_validate(config)
    with open_emit(emit_dir) as emit:
        specs = build_windowed_source_query_specs(
            emit,
            parsed,
            _anchor(emit),
            resolve_election(emit.sidecar, parsed.keys),
            window,
            notices.append,
            tables=None,
        )
        types, rows = _read_specs(emit, specs)
    return _tables(types, rows, notices)


def compile_source_horizon(
    emit_dir: Path, config: Mapping[str, object], at_sim_time: int
) -> SourceTables:
    """Compile `emit_dir` in source under `config` at the inclusive position
    `at_sim_time`, the log kept from 0 (`build_source_horizon_specs`, shaped
    `state(T)`'s compile), and read every table back.

    Args:
        emit_dir: The bundle to compile.
        config: The export config's mapping (`mode: source` included).
        at_sim_time: The inclusive truncation position.

    Returns:
        The compile's tables, with its `reference-unrenderable` notices.
    """
    notices: list[Notice] = []
    parsed = ExportConfig.model_validate(config)
    with open_emit(emit_dir) as emit:
        specs = build_source_horizon_specs(
            emit,
            parsed,
            _anchor(emit),
            resolve_election(emit.sidecar, parsed.keys),
            at_sim_time,
            0,
            notices.append,
            tables=None,
        )
        types, rows = _read_specs(emit, specs)
    return _tables(types, rows, notices)
