"""Corrupted-bundle marking for tests that need a still-emitted plan notice.

`mark_bundle` adds the `forge_corruption` marker a corrupt run writes to an
emit's base.json. On a marked bundle, a `where` element naming a column no
bundle table carries (`ABSENT_WHERE`) draws one
'column-absent-from-corrupted-bundle' plan notice per plan build — the notice
tests use to observe notice delivery, dedup, ordering, and sink threading.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.config.models import DimensionalConfig

FORGE_CORRUPTION: list[dict[str, object]] = [
    {"code_version": "0.1.0", "config_fingerprint": "a" * 64}
]
"""The `forge_corruption` marker a corrupt run writes."""

ABSENT_WHERE: dict[str, object] = {"prop__absent": "x"}
"""A `where` element naming a column no bundle table carries: on a marked
bundle, one 'column-absent-from-corrupted-bundle' plan notice per plan build."""


def mark_bundle(emit_dir: "Path") -> "Path":
    """Add the `forge_corruption` marker to `emit_dir`'s base.json.

    Args:
        emit_dir: An emit directory carrying base.json.

    Returns:
        `emit_dir`, now a marked bundle.
    """
    sidecar_path = emit_dir / "base.json"
    sidecar = json.loads(sidecar_path.read_text())
    sidecar["forge_corruption"] = FORGE_CORRUPTION
    sidecar_path.write_text(json.dumps(sidecar))
    return emit_dir


def with_absent_where(
    dimensional: "DimensionalConfig", *names: str
) -> "DimensionalConfig":
    """`dimensional` with each named table's `where` also naming
    `ABSENT_WHERE`'s column.

    Args:
        dimensional: A dimensional config whose named tables each carry a
            `where`.
        *names: The tables whose `where` gains the absent column.

    Returns:
        The updated config.
    """
    tables = []
    for table in dimensional.tables:
        if table.name in names:
            assert table.source.where is not None
            source = table.source.model_copy(
                update={"where": {**table.source.where, **ABSENT_WHERE}}
            )
            table = table.model_copy(update={"source": source})
        tables.append(table)
    return dimensional.model_copy(update={"tables": tables})
