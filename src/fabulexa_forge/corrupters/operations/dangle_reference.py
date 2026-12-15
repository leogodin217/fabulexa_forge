"""`dangle_reference`: referential breakage over a sampled set of reference cells.

See `docs/architecture/corrupters.md` § What each operation breaks, § Reference
pairs: one edge, two encodings for the three-filter population, per-row
target-kind resolution, and sentinel-value rule this handler implements. Each
dangled cell is one defect whose draft carries a `CellAct` per cell it wrote
(the id and its co-written `ref_index__` sibling; an any-kind reference's
`ref_kind__` is kept, so the edge names a real kind and an absent id) and names
the (kind, sentinel) it orphans; the engine resolves its impact. The edge write
and its drafts (`write_orphaned_edges`) and the pool of reference cells
(`reference_cells`) serve `mistype_reference` too.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from fabulexa_forge._sql import (
    cast_to_declared_type,
    is_signed_integer_type,
    is_varchar_type,
    render_typed_literal,
)
from fabulexa_forge.config.models import DangleReference
from fabulexa_forge.corrupters._shapes import row_category_for_table
from fabulexa_forge.corrupters.eligibility import is_reference_column
from fabulexa_forge.corrupters.impact.drafts import AppliedOperation, DefectDraft
from fabulexa_forge.corrupters.operations._acts import (
    write_back_cells,
    written_cell_acts,
)
from fabulexa_forge.corrupters.operations._units import (
    PooledCells,
    cell_locator,
    draw_eligible_units,
    placement_populations,
    records_reference_sibling,
    reference_target_kind,
    resolve_pooled_populations,
    row_dict,
)
from fabulexa_forge.corrupters.orphan_slips import recorded_keys
from fabulexa_forge.corrupters.selection import (
    derive_row_weights,
    match_column_entries,
    resolve_target_tables,
)
from fabulexa_forge.reader.records_columns import presentation_id_type
from fabulexa_forge.reader.sidecar import OrphanKey

if TYPE_CHECKING:
    import random
    from collections.abc import Iterator, Mapping, Sequence

    import pyarrow

    from fabulexa_forge.config.models import CorruptOperation
    from fabulexa_forge.corrupters.operations._units import TablePopulation
    from fabulexa_forge.corrupters.state import CorruptState, WorkingTable
    from fabulexa_forge.reader.sidecar import Sidecar

DANGLING_ID_PREFIX = "__dangling__"
"""Fixed sentinel prefix a dangled reference id is rewritten to."""


def reference_cells(
    populations: "Sequence[TablePopulation]", entries: "Sequence[str]"
) -> PooledCells:
    """Every cell of the reference columns `entries` match.

    Args:
        populations: The operation's resolved-table populations, canonical
            table order.
        entries: The operation's `target.columns` entries.

    Returns:
        The cell units, canonical table -> row -> column order.
    """
    return PooledCells(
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
) -> tuple[tuple[DefectDraft, ...], "dict[str, pyarrow.Table]"]:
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


def _eligible_cells(
    state: "CorruptState", pool: PooledCells
) -> "Iterator[tuple[int, int, str, str]]":
    """The pool's eligible cell units, `(table_index, row_pos, column,
    target_kind)`, in canonical table -> row -> column order (§ Selection is
    faithful): population filters (1)+(2) via `reference_target_kind`, and (3)
    the target `records__<kind>` table present in the working set."""
    for unit in range(len(pool)):
        table_idx, row_pos, column = pool.locate(unit)
        population = pool.populations[table_idx]
        col_spec = next(
            col for col in population.working_table.spec.columns if col.name == column
        )
        target_kind = reference_target_kind(
            column, col_spec, population.content, row_pos
        )
        if target_kind is None or f"records__{target_kind}" not in state.tables:
            continue
        yield table_idx, row_pos, column, target_kind


def _held_values(
    state: "CorruptState", target: "WorkingTable", column: str, where: str
) -> set[object]:
    """The distinct non-NULL `column` values of `target`'s rows matching
    `where` -- the held values a mint could collide with.

    Args:
        state: The working set.
        target: The working `records__<kind>` table.
        column: The column to read.
        where: A SQL predicate over `column`.

    Returns:
        The matching values, as DuckDB fetches them.
    """
    with state.register_relation(target.data) as relation:
        rows = state.connection.execute(
            f'SELECT DISTINCT "{column}" FROM {relation} WHERE {where}'
        ).fetchall()
    return {row[0] for row in rows}


def _presentation_mint(
    state: "CorruptState", presentation_type: str | None, n: int
) -> str | int | None:
    """The presentation key a dangle with suffix `n` mints (sprint decision 5):
    `__dangling__<n>` under a VARCHAR `presentation_id`, `-(n+1)` under a
    signed integer one that can represent it (TRY_CAST succeeds), else None.

    Args:
        state: The working set (its connection evaluates the TRY_CAST).
        presentation_type: The target kind's `presentation_id` type, or None
            when its records table carries none.
        n: The sentinel suffix.

    Returns:
        The minted key, or None when the type admits none.
    """
    if presentation_type is None:
        return None
    if is_varchar_type(presentation_type):
        return f"{DANGLING_ID_PREFIX}{n}"
    if not is_signed_integer_type(presentation_type):
        return None
    row = state.connection.execute(
        f"SELECT {cast_to_declared_type('?', presentation_type, try_cast=True)}",
        [-(n + 1)],
    ).fetchone()
    assert row is not None
    return None if row[0] is None else -(n + 1)


def _held_presentation_mints(
    state: "CorruptState", target: "WorkingTable", presentation_type: str | None
) -> set[object]:
    """The working `presentation_id` values of `target` a presentation mint
    could equal: the `__dangling__`-prefixed ones under a VARCHAR column, the
    negative ones under a signed integer column, none otherwise.

    Args:
        state: The working set.
        target: The working `records__<kind>` table.
        presentation_type: Its `presentation_id` type, or None.

    Returns:
        The held candidate values.
    """
    if presentation_type is None:
        return set()
    if is_varchar_type(presentation_type):
        prefix = render_typed_literal(DANGLING_ID_PREFIX, presentation_type)
        return _held_values(
            state,
            target,
            "presentation_id",
            f'starts_with("presentation_id", {prefix})',
        )
    if is_signed_integer_type(presentation_type):
        return _held_values(state, target, "presentation_id", '"presentation_id" < 0')
    return set()


def _mint_orphan_key(
    state: "CorruptState",
    kind: str,
    earlier: "Mapping[tuple[str, str], OrphanKey]",
) -> OrphanKey:
    """The sentinel and keys a dangle toward `kind` writes in this operation
    (`docs/architecture/corrupters.md` § Orphan keys; defects-visible-2 sprint
    decision 5; the S5 design's Decision 22 as amended by defects-visible-3
    sprint decision 2).

    n is the smallest non-negative integer such that `__dangling__<n>` is
    absent from the working `records__<kind>` record_id column, its
    presentation mint (`_presentation_mint`), when there is one, is absent from
    the working `presentation_id` column, and neither of them, nor the index
    -(n+1), is one recorded for `kind`: for a record this run deleted, for an
    earlier run's orphan, or for an orphan this run made by another route than
    a dangle's.

    Args:
        state: The working set at the operation's start.
        kind: The target kind.
        earlier: The source sidecar's `orphan_keys` (earlier runs' orphans).

    Returns:
        OrphanKey(kind, "__dangling__<n>", -(n+1), the presentation mint or
        None). The caller writes the sentinel and its -(n+1) sibling and
        records the key in `state.minted_orphans`.
    """
    target = state.tables[f"records__{kind}"]
    recorded = [
        key
        for record_id, key in recorded_keys(state, kind, earlier).items()
        if state.orphan_routes.get((kind, record_id)) != "dangled"
    ]
    id_type = next(col.type for col in target.spec.columns if col.name == "record_id")
    id_prefix = render_typed_literal(DANGLING_ID_PREFIX, id_type)
    held_ids = _held_values(
        state, target, "record_id", f'starts_with("record_id", {id_prefix})'
    ) | {key.record_id for key in recorded}
    held_indexes = {key.record_index for key in recorded}
    presentation = presentation_id_type(target.spec)
    held_keys = _held_presentation_mints(state, target, presentation) | {
        key.presentation_id for key in recorded if key.presentation_id is not None
    }
    n = 0
    while True:
        sentinel = f"{DANGLING_ID_PREFIX}{n}"
        minted = _presentation_mint(state, presentation, n)
        if (
            sentinel not in held_ids
            and -(n + 1) not in held_indexes
            and (minted is None or minted not in held_keys)
        ):
            return OrphanKey(kind, sentinel, -(n + 1), minted)
        n += 1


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
            state, table_names, fork_path, operation.target.where, sidecar
        )
        pool = reference_cells(populations, entries)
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

        orphan_by_kind: dict[str, OrphanKey] = {}
        earlier = sidecar.orphan_keys
        for kind in sorted({target_kind for _t, _r, _c, target_kind in drawn}):
            orphan = _mint_orphan_key(state, kind, earlier)
            state.minted_orphans.setdefault((kind, orphan.record_id), orphan)
            state.orphan_routes[(kind, orphan.record_id)] = "dangled"
            orphan_by_kind[kind] = orphan

        drafts, before = write_orphaned_edges(
            state,
            populations,
            [
                OrphanedCell(table_idx, row_pos, column, orphan_by_kind[target_kind])
                for table_idx, row_pos, column, target_kind in drawn
            ],
            "dangling_reference",
            rule,
        )

        return AppliedOperation(
            kind="dangle_reference",
            tables=tuple(table_names),
            units_selected=len(drawn),
            units_affected=len(drafts),
            drafts=drafts,
            before=before,
        )
