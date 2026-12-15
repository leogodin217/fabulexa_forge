"""`mistype_reference`: almost-right reference ids over a sampled set of cells.

See `docs/architecture/corrupters.md` § Reference pairs: one edge, two encodings
and § Orphan keys. Only a reference that resolves is misspelt. Each rewritten
cell is one defect whose draft carries a `CellAct` per cell it wrote (the id and
its `ref_index__` sibling; a `ref_kind__` is kept) and names the (kind, id) it
orphans; `history` is never touched; the engine resolves the impact.
"""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING, Final

import pyarrow as pa
import pyarrow.compute as pc

from fabulexa_forge.config.models import MistypeReference
from fabulexa_forge.corrupters._shapes import with_ordinal_column
from fabulexa_forge.corrupters.impact.drafts import AppliedOperation
from fabulexa_forge.corrupters.operations._units import (
    draw_eligible_units,
    is_membership_id_column,
    membership_partner_column,
    placement_populations,
    records_reference_kind_column,
    reference_target_kind,
    resolve_pooled_populations,
)
from fabulexa_forge.corrupters.operations.dangle_reference import (
    OrphanedCell,
    reference_cells,
    write_orphaned_edges,
)
from fabulexa_forge.corrupters.orphan_slips import (
    MistypedId,
    misspelt_ids,
    slip_orphan_key,
)
from fabulexa_forge.corrupters.selection import (
    derive_row_weights,
    resolve_target_tables,
)

if TYPE_CHECKING:
    import random
    from collections.abc import Iterator, Sequence

    from fabulexa_forge.config.models import CorruptOperation
    from fabulexa_forge.corrupters.operations._units import (
        PooledCells,
        TablePopulation,
    )
    from fabulexa_forge.corrupters.state import CorruptState
    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar

_CLASS_BY_MUTATION: Final[dict[str, str]] = {
    "typo": "mistyped_reference",
    "case": "case_drift_reference",
    "whitespace": "whitespace_pad_reference",
}
"""The defect class of each mutation kind."""

_ORDINAL_COLUMN: Final = "__ordinal__"


def resolving_cells(
    state: "CorruptState",
    population: "TablePopulation",
    column: str,
    col_spec: "ColumnSpec",
) -> "pa.BooleanArray":
    """Whether each population row's reference cell is one `mistype_reference`
    may draw.

    Args:
        state: The working set at the operation's start.
        population: The resolved table's population.
        column: The reference column.
        col_spec: Its current ColumnSpec.

    Returns:
        One boolean per row, in population order, held in Arrow: the id is
        non-NULL, its kind is known and has a records table, and the id names a
        live record of it. One statement per target kind the column names.
    """
    content = population.content
    kind_column = (
        membership_partner_column(column)
        if is_membership_id_column(column)
        else records_reference_kind_column(col_spec)
    )
    if kind_column is None:
        assert col_spec.references is not None
        kinds = [col_spec.references]
        cells = content.select([column])
    else:
        kinds = sorted(content.column(kind_column).unique().drop_null().to_pylist())
        cells = content.select([column, kind_column])
    cells = with_ordinal_column(cells, _ORDINAL_COLUMN)
    resolving = pa.repeat(pa.scalar(False), content.num_rows)
    for kind in kinds:
        target = state.tables.get(f"records__{kind}")
        if target is None:
            continue
        of_kind = "" if kind_column is None else f' AND "{kind_column}" = ?'
        with (
            state.register_relation(cells) as relation,
            state.register_relation(target.data) as live,
        ):
            named = state.connection.execute(
                f'SELECT COALESCE("{column}" IN (SELECT "record_id" FROM {live})'
                f'{of_kind}, FALSE) AS "named" FROM {relation}'
                f' ORDER BY "{_ORDINAL_COLUMN}"',
                [] if kind_column is None else [kind],
            ).fetch_arrow_table()
        resolving = pc.or_(  # type: ignore[attr-defined]
            resolving, named.column("named").combine_chunks()
        )
    return resolving


def _eligible_cells(
    pool: "PooledCells", resolving: "Sequence[Sequence[pa.BooleanArray]]"
) -> "Iterator[tuple[int, int, str]]":
    """The pool's eligible cell units, `(table_index, row_pos, column)`, in
    canonical table -> row -> column order.

    Args:
        pool: The operation's reference cells.
        resolving: Each population's `resolving_cells`, one per pooled column.

    Yields:
        Each unit whose reference resolves.
    """
    for table_idx, (columns, masks) in enumerate(
        zip(pool.columns, resolving, strict=True)
    ):
        for row_pos, row in enumerate(zip(*masks, strict=True)):
            for column, cell in zip(columns, row, strict=True):
                if cell.as_py():
                    yield table_idx, row_pos, column


class MistypeReferenceCorrupter:
    """Corrupter for `kind: mistype_reference` -- rewrites a resolving
    reference's id to a misspelling that names no record, and its `ref_index__`
    sibling to the orphan's recorded index. One draw per selected unit after the
    unit draw, whatever the mutation; a unit whose one candidate is not
    acceptable (a `case` mutation of an all-digit id) changes nothing."""

    def apply(
        self,
        state: "CorruptState",
        operation: "CorruptOperation",
        rule: str,
        rng: "random.Random",
        fork_path: str,
        sidecar: "Sidecar",
    ) -> AppliedOperation:
        assert isinstance(operation, MistypeReference)
        entries = operation.target.columns
        assert entries is not None
        table_names = resolve_target_tables(operation.target, sidecar)
        populations = resolve_pooled_populations(
            state, table_names, fork_path, operation.target.where, sidecar
        )
        pool = reference_cells(populations, entries)
        specs = [
            {col.name: col for col in population.working_table.spec.columns}
            for population in populations
        ]
        resolving = [
            [
                resolving_cells(state, population, column, columns_by_name[column])
                for column in columns
            ]
            for population, columns, columns_by_name in zip(
                populations, pool.columns, specs, strict=True
            )
        ]
        row_weights = (
            derive_row_weights(
                state, operation.placement, placement_populations(populations), rng
            )
            if operation.placement is not None
            else None
        )
        drawn = draw_eligible_units(
            partial(_eligible_cells, pool, resolving),
            row_weights,
            operation.amount,
            rng,
        )

        seeds = [rng.random() for _ in drawn]
        units_by_kind: dict[str, list[int]] = {}
        for unit, (table_idx, row_pos, column) in enumerate(drawn):
            kind = reference_target_kind(
                column,
                specs[table_idx][column],
                populations[table_idx].content,
                row_pos,
            )
            assert kind is not None  # an eligible cell's kind is known
            units_by_kind.setdefault(kind, []).append(unit)

        earlier = sidecar.orphan_keys
        cells: dict[int, OrphanedCell] = {}
        for kind, units in sorted(units_by_kind.items()):
            ids = [
                populations[table_idx].content.column(column)[row_pos].as_py()
                for table_idx, row_pos, column in (drawn[unit] for unit in units)
            ]
            new_ids = misspelt_ids(
                state,
                kind,
                [(old, seeds[unit]) for unit, old in zip(units, ids, strict=True)],
                operation.mutation,
                sidecar,
            )
            misspelt = [
                (unit, MistypedId(new, old, operation.mutation, seeds[unit]))
                for unit, old, new in zip(units, ids, new_ids, strict=True)
                if new is not None
            ]
            keys = slip_orphan_key(
                state, kind, [orphan for _unit, orphan in misspelt], earlier
            )
            for (unit, _orphan), key in zip(misspelt, keys, strict=True):
                state.orphan_routes[(kind, key.record_id)] = "mistyped"
                cells[unit] = OrphanedCell(*drawn[unit], key)

        drafts, before = write_orphaned_edges(
            state,
            populations,
            [cells[unit] for unit in sorted(cells)],
            _CLASS_BY_MUTATION[operation.mutation.kind],
            rule,
        )
        return AppliedOperation(
            kind="mistype_reference",
            tables=tuple(table_names),
            units_selected=len(drawn),
            units_affected=len(drafts),
            drafts=drafts,
            before=before,
        )
