"""The end-to-end harness the claim tests share.

A claim test builds a fixture, runs `corrupt_emit` with the operations the claim
names, and reads the written `defects.json` and `validate`'s report on the
corrupted emit.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from _support.spanning import write_spanning

from fabulexa_forge.config.models import Amount, CorruptConfig, NullCells, Target
from fabulexa_forge.corrupters.engine import corrupt_emit
from fabulexa_forge.reader import open_emit, validate

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from fabulexa_forge.config.models import CorruptOperation
    from fabulexa_forge.reader import ConformanceReport


@dataclass(frozen=True)
class Corrupted:
    """One corrupt run's declared defects and its output's verdict."""

    defects: tuple[dict[str, Any], ...]
    report: ConformanceReport
    out_dir: Path

    @property
    def failing(self) -> frozenset[str]:
        """The checks `validate` fails on the corrupted emit."""
        return frozenset(r.check for r in self.report.results if not r.passed)

    @property
    def impacts(self) -> list[list[str]]:
        """Every defect's impact, in manifest order."""
        return [defect["impact"] for defect in self.defects]


def corrupt_and_validate(
    tmp_path: Path,
    build: Callable[[Path], None],
    *operations: CorruptOperation,
) -> Corrupted:
    """Build a fixture, corrupt it with `operations` and read the result.

    Args:
        tmp_path: A per-test scratch directory.
        build: Writes the source emit into the directory it is given.
        *operations: The corrupt config's operations, in order.

    Returns:
        The manifest's defects and `validate`'s report on the output.
    """
    source = tmp_path / "source"
    source.mkdir()
    build(source)
    out_dir = tmp_path / "out"
    config = CorruptConfig(seed=1, operations=list(operations))
    with open_emit(source) as emit:
        corrupt_emit(emit, config, out_dir)
    with open_emit(out_dir) as corrupted:
        report = validate(corrupted)
    manifest = json.loads((out_dir / "defects.json").read_text(encoding="utf-8"))
    return Corrupted(tuple(manifest["defects"]), report, out_dir)


def rows_where(table: str, **where: object) -> Target:
    """A table target, narrowed by column equality when `where` is given."""
    return Target(
        table=table, where={k: str(v) for k, v in where.items()} if where else None
    )


def null_every(table: str, column: str, *, name: str | None = None) -> NullCells:
    """`null_cells` of every cell of one column."""
    return NullCells(
        kind="null_cells",
        name=name,
        target=Target(table=table, columns=[column]),
        amount=Amount(rate=1.0),
    )


def write_dimensional_spanning(dest: Path) -> None:
    """The dimensional spanning fixture, with no defect."""
    write_spanning(dest, None)
