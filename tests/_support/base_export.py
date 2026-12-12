"""Read one base-mode output table through the engine's compile, with the
`reference-unrenderable` notices that compile delivered.

The reference-rendering tests (base's unresolved references, its reference
keys and its any-kind references) read a table the way an export composes it:
`build_base_query_specs` over an author-shaped config, at the tape's end, a
`slice_at` or an incremental window.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.base.engine import build_base_query_specs
from fabulexa_forge.notices import REFERENCE_UNRENDERABLE
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from fabulexa_forge.incremental.windows import Window
    from fabulexa_forge.notices import Notice


@dataclass(frozen=True)
class BaseTable:
    """One compiled base table, read back.

    Attributes:
        types: Output column name -> DuckDB type, in SELECT order.
        rows: Each output row as {column -> value}, in the render's order.
        unrenderable: The compile's `reference-unrenderable` notices, in
            delivery order.
    """

    types: dict[str, str]
    rows: list[dict[str, object]]
    unrenderable: list[Notice]

    def column(self, name: str) -> dict[object, object]:
        """`id` -> the named column's value, one entry per row.

        Args:
            name: The output column name.

        Returns:
            {id -> value}.
        """
        return {row["id"]: row[name] for row in self.rows}


def export_base_table(
    emit_dir: Path,
    config: Mapping[str, object],
    table: str,
    window: Window | None = None,
) -> BaseTable:
    """Compile `emit_dir` in base under `config` (as an author writes it) and
    read back the output table `table`.

    Args:
        emit_dir: The bundle to export.
        config: The export config's mapping (`mode: base` included).
        table: The output table name.
        window: The incremental window to compile at, or None.

    Returns:
        The table, read back, with the compile's `reference-unrenderable`
        notices.
    """
    notices: list[Notice] = []
    with open_emit(emit_dir) as emit:
        specs = build_base_query_specs(
            emit, ExportConfig.model_validate(config), None, window, notices.append
        )
        sql = next(spec.sql for spec in specs if spec.table_name == table)
        types = {str(row[0]): str(row[1]) for row in emit.query(f"DESCRIBE {sql}", ())}
        rows = [dict(zip(types, row)) for row in emit.query(sql, ())]
    unrenderable = [n for n in notices if n.code == REFERENCE_UNRENDERABLE]
    return BaseTable(types=types, rows=rows, unrenderable=unrenderable)
