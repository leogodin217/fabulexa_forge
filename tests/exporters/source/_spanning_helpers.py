"""Config, anchor, window and DuckDB-output helpers shared by the source
tests over the spanning fixture (`_support/spanning.py`):
`test_spanning_export.py` and `test_elected_key_notice.py`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import duckdb

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig, SourceConfig
from fabulexa_forge.incremental.windows import Window

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import (
        KeySurface,
        SourceEventsDecl,
        SourceTableDecl,
    )
    from fabulexa_forge.reader.emit import Emit


def source_config(
    *tables: SourceTableDecl,
    keys: "dict[str, KeySurface] | None" = None,
    kind_labels: "dict[str, str] | None" = None,
    events: SourceEventsDecl | None = None,
) -> ExportConfig:
    """A `mode: source` config over `tables` and the event log `events`."""
    return ExportConfig(
        title="Test export",
        mode="source",
        source=SourceConfig(tables=tables, events=events, kind_labels=kind_labels),
        keys=keys,
    )


def resolved_anchor(emit: Emit) -> EffectiveAnchor:
    """The emit's own `runtime` anchor, resolved the way the engine does."""
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    assert anchor is not None, "the spanning fixture declares a runtime block"
    return anchor


def window_from_zero(end_ns: int) -> Window:
    """The half-open window [0, end_ns)."""
    return Window(index=None, start_ns=0, end_ns=end_ns, label="")


def final_window(emit: Emit) -> Window:
    """The final window: from 0 to just past the trunk's `slice_at`."""
    slice_at = emit.sidecar.branches()[0].slice_at
    assert slice_at is not None, "the spanning trunk is sliced"
    return window_from_zero(slice_at + 1)


DuckDBTable = tuple[str, list[tuple[str, str]], list[tuple[object, ...]]]
"""One output table: its name, (column, type) pairs, and rows in stored order."""


def duckdb_content(path: Path) -> list[DuckDBTable]:
    """Every table of a DuckDB export: name, columns and types, stored rows."""
    with duckdb.connect(str(path), read_only=True) as conn:
        names = [
            str(row[0])
            for row in conn.execute(
                "SELECT table_name FROM information_schema.tables ORDER BY table_name"
            ).fetchall()
        ]
        return [
            (
                name,
                [
                    (str(row[0]), str(row[1]))
                    for row in conn.execute(f'DESCRIBE "{name}"').fetchall()
                ],
                conn.execute(f'SELECT * FROM "{name}"').fetchall(),
            )
            for name in names
        ]
