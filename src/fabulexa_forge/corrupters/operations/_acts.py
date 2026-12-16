"""Write-back and act building shared by the operations: each writes its
tables back and returns the operation-start content of the tables it
replaced (`AppliedOperation.before`), the cell rewriters build one `CellAct`
per written cell, and those that orphan a reference write its edge and draft
its defect. See `docs/architecture/corrupters.md` § The impact model.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pyarrow as pa

from fabulexa_forge._arrow_cells import cell_value
from fabulexa_forge.corrupters._shapes import row_category_for_table
from fabulexa_forge.corrupters.impact.drafts import CellAct, DefectDraft
from fabulexa_forge.corrupters.operations._units import (
    cell_locator,
    current_value,
    records_reference_sibling,
    row_dict,
    write_back_written_cells,
)
from fabulexa_forge.corrupters.state import WorkingTable

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from fabulexa_forge.corrupters.operations._units import TablePopulation
    from fabulexa_forge.corrupters.state import CorruptState
    from fabulexa_forge.reader.sidecar import OrphanKey


def write_back_cells(
    state: "CorruptState",
    populations: "Sequence[TablePopulation]",
    written_by_table: "Sequence[Mapping[tuple[int, str], object]]",
) -> dict[str, pa.Table]:
    """Write each population's written cells back into `state.tables`
    (`write_back_written_cells`), and return what they replaced.

    Args:
        state: The engine's current working set, mutated in place.
        populations: The operation's populations, resolved at operation start.
        written_by_table: Each population's `{(row_pos, column): value}`
            writes, parallel to `populations`.

    Returns:
        `{table name: operation-start Arrow table}` for each table written.
    """
    write_back_written_cells(state, populations, written_by_table)
    return {
        population.table_name: population.working_table.data
        for population, written in zip(populations, written_by_table)
        if written
    }


def append_rows(
    state: "CorruptState",
    populations: "Sequence[TablePopulation]",
    new_rows_by_table: "Sequence[Sequence[Mapping[str, object]]]",
) -> dict[str, pa.Table]:
    """Append each population's new rows to its working table in
    `state.tables`, and return what they replaced.

    Args:
        state: The engine's current working set, mutated in place.
        populations: The operation's populations, resolved at operation start.
        new_rows_by_table: Each population's new rows, parallel to
            `populations`. A table with no new rows is left untouched.

    Returns:
        `{table name: operation-start Arrow table}` for each table appended to.
    """
    before: dict[str, pa.Table] = {}
    for population, new_rows in zip(populations, new_rows_by_table):
        if not new_rows:
            continue
        data = population.working_table.data
        new_rows_table = pa.Table.from_pylist(list(new_rows), schema=data.schema)
        state.tables[population.table_name] = WorkingTable(
            spec=population.working_table.spec,
            data=pa.concat_tables([data, new_rows_table]),
        )
        before[population.table_name] = data
    return before


def written_cell_acts(
    population: "TablePopulation",
    written: "Mapping[tuple[int, str], object]",
    row_pos: int,
    columns: "Iterable[str]",
) -> tuple[CellAct, ...]:
    """One `CellAct` per written cell of one population row.

    Each act carries the row's content with every write of the operation
    applied, the cell's operation-start value and its written value.

    Args:
        population: The written table's population, as of operation start.
        written: The operation's final `{(row_pos, column): value}` writes to
            this table.
        row_pos: The row's position in `population.content`.
        columns: The row's written columns, in write order.

    Returns:
        The acts, in `columns` order.
    """
    content = population.content
    row = {
        name: current_value(content, written, row_pos, name)
        for name in content.schema.names
    }
    return tuple(
        CellAct(
            table=population.table_name,
            row=row,
            column=column,
            before=cell_value(content.column(column)[row_pos]),
            after=written[(row_pos, column)],
        )
        for column in columns
    )


@dataclass(frozen=True)
class OrphanedCell:
    """One reference cell an operation rewrites to an orphan's id."""

    table_idx: int
    row_pos: int
    column: str
    orphan: OrphanKey


def write_orphaned_edges(
    state: "CorruptState",
    populations: "Sequence[TablePopulation]",
    cells: "Sequence[OrphanedCell]",
    defect_class: str,
    rule: str,
) -> tuple[tuple[DefectDraft, ...], dict[str, pa.Table]]:
    """Write each cell's orphan into its edge, and draft one defect per cell.

    An edge is the id and, for a records reference, its `ref_index__` sibling,
    which takes the orphan's index; a `ref_kind__` sibling is kept.

    Args:
        state: The working set, mutated in place.
        populations: The operation's resolved-table populations, canonical
            table order.
        cells: The cells to rewrite, canonical unit order.
        defect_class: Each draft's class.
        rule: Each draft's rule label.

    Returns:
        The drafts in `cells` order, and `{table name: operation-start Arrow
        table}` for each table written.
    """
    written_by_table: list[dict[tuple[int, str], object]] = [{} for _ in populations]
    edges: list[tuple[str, ...]] = []
    for cell in cells:
        spec = populations[cell.table_idx].working_table.spec
        col_spec = next(col for col in spec.columns if col.name == cell.column)
        sibling = records_reference_sibling(cell.column, col_spec)
        written = written_by_table[cell.table_idx]
        written[(cell.row_pos, cell.column)] = cell.orphan.record_id
        if sibling is not None:
            written[(cell.row_pos, sibling)] = cell.orphan.record_index
        edges.append((cell.column,) if sibling is None else (cell.column, sibling))

    before = write_back_cells(state, populations, written_by_table)

    drafts: list[DefectDraft] = []
    for cell, columns in zip(cells, edges, strict=True):
        population = populations[cell.table_idx]
        table_spec = population.working_table.spec
        drafts.append(
            DefectDraft(
                defect_class=defect_class,
                rule=rule,
                location=cell_locator(
                    population.table_name,
                    row_category_for_table(table_spec),
                    table_spec,
                    row_dict(population.content, cell.row_pos),
                    cell.column,
                ),
                acts=written_cell_acts(
                    population, written_by_table[cell.table_idx], cell.row_pos, columns
                ),
                orphaned=(cell.orphan.kind, cell.orphan.record_id),
            )
        )
    return tuple(drafts), before
