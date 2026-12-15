"""Write-back and act building shared by the operations: each writes its
tables back and returns the operation-start content of the tables it
replaced (`AppliedOperation.before`), and the cell rewriters build one
`CellAct` per written cell. See
`docs/architecture/corrupters.md` § The impact
model.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pyarrow as pa

from fabulexa_forge.corrupters._shapes import cell_value
from fabulexa_forge.corrupters.impact.drafts import CellAct
from fabulexa_forge.corrupters.operations._units import (
    current_value,
    write_back_written_cells,
)
from fabulexa_forge.corrupters.state import WorkingTable

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from fabulexa_forge.corrupters.operations._units import TablePopulation
    from fabulexa_forge.corrupters.state import CorruptState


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
