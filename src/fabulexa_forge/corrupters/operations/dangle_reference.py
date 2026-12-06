"""`dangle_reference`: referential breakage over a sampled set of reference cells.

See `docs/architecture/corrupters.md` § What each operation breaks, § Reference
pairs: one edge, two encodings for the three-filter population, per-row
target-kind resolution, and sentinel-value rule this handler implements. Each
dangled cell is one defect whose draft carries a `CellAct` per cell it wrote
(the id and its co-written `ref_index__` sibling); the engine resolves its
impact.
"""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

import pyarrow as pa

from fabulexa_forge._sql import render_typed_literal
from fabulexa_forge.config.models import DangleReference
from fabulexa_forge.corrupters._shapes import row_category_for_table
from fabulexa_forge.corrupters.impact.drafts import AppliedOperation, DefectDraft
from fabulexa_forge.corrupters.operations._acts import (
    write_back_cells,
    written_cell_acts,
)
from fabulexa_forge.corrupters.operations._units import (
    PooledCells,
    cell_locator,
    draw_eligible_units,
    is_membership_id_column,
    membership_partner_column,
    placement_populations,
    records_reference_sibling,
    resolve_pooled_populations,
    row_dict,
)
from fabulexa_forge.corrupters.selection import (
    derive_row_weights,
    match_column_entries,
    resolve_target_tables,
)
from fabulexa_forge.corrupters.validate import is_reference_column

if TYPE_CHECKING:
    import random
    from collections.abc import Iterator

    from fabulexa_forge.config.models import CorruptOperation
    from fabulexa_forge.corrupters.state import CorruptState
    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar

DANGLING_ID_PREFIX = "__dangling__"
"""Fixed sentinel prefix a dangled reference id is rewritten to."""


def _resolve_target_kind(
    column: str, col_spec: "ColumnSpec", content: pa.Table, row_pos: int
) -> str | None:
    """The reference target kind for one row's cell, or None to filter it out.

    Population filters (1) and (2): None when the id itself is NULL (an
    absent reference cannot be dangled), or — for a membership id column —
    when its partner `member__<f>__kind` is also NULL (an earlier null_cells
    may have emptied it; the target kind is then unknown).

    Args:
        column: The reference column's current name.
        col_spec: The column's current ColumnSpec.
        content: The canonically-ordered population content.
        row_pos: The row's 0-based canonical-order position.

    Returns:
        The row's target records kind, or None when population-filtered.
    """
    id_value = content.column(column)[row_pos].as_py()
    if id_value is None:
        return None
    if is_membership_id_column(column):
        partner = membership_partner_column(column)
        kind_value = content.column(partner)[row_pos].as_py()
        if kind_value is None:
            return None
        assert isinstance(kind_value, str)
        return kind_value
    assert col_spec.references is not None
    return col_spec.references


def _eligible_cells(
    state: "CorruptState", pool: PooledCells
) -> "Iterator[tuple[int, int, str, str]]":
    """The pool's eligible cell units, `(table_index, row_pos, column,
    target_kind)`, in canonical table -> row -> column order (§ Selection is
    faithful): population filters (1)+(2) via `_resolve_target_kind`, and (3)
    the target `records__<kind>` table present in the working set."""
    for unit in range(len(pool)):
        table_idx, row_pos, column = pool.locate(unit)
        population = pool.populations[table_idx]
        col_spec = next(
            col for col in population.working_table.spec.columns if col.name == column
        )
        target_kind = _resolve_target_kind(
            column, col_spec, population.content, row_pos
        )
        if target_kind is None or f"records__{target_kind}" not in state.tables:
            continue
        yield table_idx, row_pos, column, target_kind


def _taken_sentinels(state: "CorruptState", kind: str) -> set[str]:
    """The `__dangling__`-prefixed `record_id`s currently in the working
    `records__<kind>` table -- the only ids a sentinel can collide with."""
    target = state.tables[f"records__{kind}"]
    id_type = next(col.type for col in target.spec.columns if col.name == "record_id")
    prefix = render_typed_literal(DANGLING_ID_PREFIX, id_type)
    with state.register_relation(target.data) as relation:
        sql = (
            f'SELECT "record_id" FROM {relation}'
            f' WHERE starts_with("record_id", {prefix})'
        )
        rows = state.connection.execute(sql).fetchall()
    return {row[0] for row in rows}


def _smallest_absent_sentinel(taken: set[str]) -> str:
    """The smallest-suffix `__dangling__<n>` id absent from `taken`."""
    n = 0
    while f"{DANGLING_ID_PREFIX}{n}" in taken:
        n += 1
    return f"{DANGLING_ID_PREFIX}{n}"


def _sentinel_ref_index(sentinel: str) -> int:
    """The `ref_index__` sibling value paired with a `__dangling__<n>` id
    sentinel: `-(n + 1)` -- negative, hence guaranteed absent from the
    0-based `record_index` domain, and deterministic from the same suffix
    `n` the id sentinel carries.

    Args:
        sentinel: A `__dangling__<n>` id sentinel, as `_smallest_absent_sentinel`
            builds it.

    Returns:
        `-(n + 1)`.
    """
    n = int(sentinel[len(DANGLING_ID_PREFIX) :])
    return -(n + 1)


class DangleReferenceCorrupter:
    """Corrupter for `kind: dangle_reference` — rewrites reference ids to
    values guaranteed absent from their target records table."""

    def apply(
        self,
        state: "CorruptState",
        operation: "CorruptOperation",
        rule: str,
        rng: "random.Random",
        fork_path: str,
        sidecar: "Sidecar",
    ) -> AppliedOperation:
        assert isinstance(operation, DangleReference)
        entries = operation.target.columns
        assert entries is not None
        table_names = resolve_target_tables(operation.target, sidecar)
        populations = resolve_pooled_populations(
            state, table_names, fork_path, operation.target.where
        )
        pool = PooledCells(
            tuple(populations),
            tuple(
                tuple(
                    match_column_entries(
                        entries,
                        [
                            col.name
                            for col in population.working_table.spec.columns
                            if is_reference_column(col)
                        ],
                    )
                )
                for population in populations
            ),
        )
        row_weights = (
            derive_row_weights(
                state, operation.placement, placement_populations(populations), rng
            )
            if operation.placement is not None
            else None
        )
        drawn = draw_eligible_units(
            partial(_eligible_cells, state, pool), row_weights, operation.amount, rng
        )
        units_selected = len(drawn)

        sentinel_by_kind = {
            kind: _smallest_absent_sentinel(_taken_sentinels(state, kind))
            for kind in {target_kind for _t, _r, _c, target_kind in drawn}
        }

        written_by_table: list[dict[tuple[int, str], object]] = [
            {} for _ in populations
        ]
        dangled: list[tuple[int, int, tuple[str, ...]]] = []
        for table_idx, row_pos, column, target_kind in drawn:
            population = populations[table_idx]
            written = written_by_table[table_idx]
            sentinel = sentinel_by_kind[target_kind]

            written[(row_pos, column)] = sentinel
            col_spec = next(
                col
                for col in population.working_table.spec.columns
                if col.name == column
            )
            sibling = records_reference_sibling(column, col_spec)
            if sibling is not None:
                written[(row_pos, sibling)] = _sentinel_ref_index(sentinel)
            dangled.append(
                (
                    table_idx,
                    row_pos,
                    (column,) if sibling is None else (column, sibling),
                )
            )

        before = write_back_cells(state, populations, written_by_table)

        drafts: list[DefectDraft] = []
        for table_idx, row_pos, columns in dangled:
            population = populations[table_idx]
            table_spec = population.working_table.spec
            drafts.append(
                DefectDraft(
                    defect_class="dangling_reference",
                    rule=rule,
                    location=cell_locator(
                        population.table_name,
                        row_category_for_table(table_spec),
                        table_spec,
                        row_dict(population.content, row_pos),
                        columns[0],
                    ),
                    acts=written_cell_acts(
                        population, written_by_table[table_idx], row_pos, columns
                    ),
                )
            )

        return AppliedOperation(
            kind="dangle_reference",
            tables=tuple(table_names),
            units_selected=units_selected,
            units_affected=len(drafts),
            drafts=tuple(drafts),
            before=before,
        )
