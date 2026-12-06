"""`delete_rows`: row removal from records / membership tables -- the wake.

See `docs/architecture/corrupters.md` § `delete_rows` for the population/unit,
tombstone, and wake-impact rule this handler implements.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fabulexa_forge.config.models import DeleteRows
from fabulexa_forge.corrupters.manifest import DefectRecord
from fabulexa_forge.corrupters.mirrors import (
    round_trip_failures,
    series_key_set,
    series_table,
)
from fabulexa_forge.corrupters.operations._impact import (
    PooledRows,
    branch_slice_at,
    column_values_among,
    draw_pooled_rows,
    is_pinned_record_id,
    membership_referenced_ids,
    property_name_for_prop_column,
    resolve_pooled_populations,
    row_category_for_table,
    row_dict,
    row_locator,
    without_physical_rows,
)
from fabulexa_forge.corrupters.selection import resolve_target_tables
from fabulexa_forge.corrupters.state import OperationOutcome, WorkingTable

if TYPE_CHECKING:
    import random
    from collections.abc import Iterable, Sequence

    from fabulexa_forge.config.models import CorruptOperation
    from fabulexa_forge.corrupters.manifest import ImpactCode
    from fabulexa_forge.corrupters.operations._impact import TablePopulation
    from fabulexa_forge.corrupters.state import CorruptState
    from fabulexa_forge.reader.sidecar import Sidecar

_SelectedRow = tuple[int, int, dict[str, object]]
"""One drawn row: `(table_index, physical_row, row)`, in canonical pooled order."""


def _select_rows(
    populations: "Sequence[TablePopulation]",
    drawn: "Sequence[tuple[int, int]]",
) -> list[_SelectedRow]:
    """The drawn rows, resolved to their table index, physical index, and
    pre-removal content, in canonical pooled order.

    Args:
        populations: The operation's resolved-table populations, canonical
            table order.
        drawn: The drawn `(table_index, row_pos)` row units, ascending unit
            order.

    Returns:
        One entry per drawn unit, canonical-order (ascending unit index).
    """
    selected: list[_SelectedRow] = []
    for table_idx, row_pos in drawn:
        population = populations[table_idx]
        physical_row = population.physical_row(row_pos)
        row = row_dict(population.content, row_pos)
        selected.append((table_idx, physical_row, row))
    return selected


def _record_tombstones(
    state: "CorruptState",
    populations: "Sequence[TablePopulation]",
    selected: "Sequence[_SelectedRow]",
) -> None:
    """Write each removed `records__<K>` row's `record_id` into
    `state.deleted_record_ids[K]`. Membership removals record nothing.

    Args:
        state: The working set, mutated in place.
        populations: The operation's resolved-table populations, canonical
            table order.
        selected: The drawn rows, canonical pooled order.
    """
    for table_idx, _physical_row, row in selected:
        table_spec = populations[table_idx].working_table.spec
        if table_spec.category != "records":
            continue
        kind = table_spec.record_kind
        assert kind is not None
        record_id = row["record_id"]
        assert isinstance(record_id, str)
        state.deleted_record_ids.setdefault(kind, set()).add(record_id)


def _remove_selected_rows(
    state: "CorruptState",
    populations: "Sequence[TablePopulation]",
    selected: "Sequence[_SelectedRow]",
) -> None:
    """Remove every drawn row from its working table, as one simultaneous set
    per table.

    Args:
        state: The working set, mutated in place.
        populations: The operation's resolved-table populations, canonical
            table order.
        selected: The drawn rows, canonical pooled order.
    """
    drop_positions_by_table: dict[int, set[int]] = {}
    for table_idx, physical_row, _row in selected:
        drop_positions_by_table.setdefault(table_idx, set()).add(physical_row)
    for table_idx, positions in drop_positions_by_table.items():
        working_table = populations[table_idx].working_table
        new_data = without_physical_rows(working_table.data, positions)
        state.tables[populations[table_idx].table_name] = WorkingTable(
            spec=working_table.spec, data=new_data
        )


def _round_trip_broken_records(
    state: "CorruptState",
    fork_path: str,
    slice_at: int,
    gone: "Iterable[tuple[str, str]]",
) -> set[tuple[str, str]]:
    """The `(kind, record_id)` records of `gone` some series of which C6 fails
    on the post-operation working state -- one `round_trip_failures` call.

    A series can fail only through a `prop__<property>` column of
    `records__<kind>`'s current spec (a `history` property without one never
    fails, and a column without `history` rows has no anchor), so the series
    checked are each record's spec properties.

    Args:
        state: The working set, after this operation's removals.
        fork_path: The sole branch's fork_path.
        slice_at: The sole branch's slice_at.
        gone: The deleted records no `records__<K>` row carries any more, as
            `(kind, record_id)`.

    Returns:
        The records of `gone` whose removal breaks a series' C6 round-trip.
    """
    if "history" not in state.tables:
        return set()
    keys: list[tuple[str, str, str]] = []
    for kind, record_id in sorted(gone):
        records_working = state.tables.get(f"records__{kind}")
        if records_working is None:
            continue
        keys.extend(
            (kind, property_name_for_prop_column(col.name), record_id)
            for col in records_working.spec.columns
            if col.name.startswith("prop__")
        )
    failures = round_trip_failures(
        state.connection, state, fork_path, slice_at, series_table(keys)
    )
    return {
        (kind, record_id) for kind, _property, record_id in series_key_set(failures)
    }


def _delete_wake_impact(
    state: "CorruptState",
    sidecar: "Sidecar",
    table_name: str,
    kind: str,
    record_id: str,
    zero_survivors: bool,
    membership_referenced: bool,
    round_trip_broken: bool,
) -> tuple["ImpactCode", ...]:
    """The wake impact for one deleted `records__<K>` row, evaluated against
    the post-operation working state (design doc § Semantics, `delete_rows` --
    the wake).

    Args:
        state: The working set, after this operation's removals.
        sidecar: The source sidecar, for the pinned-id lookup.
        table_name: The deleted row's `records__<K>` table name.
        kind: The deleted row's record kind (`K`).
        record_id: The deleted row's record id (`R`).
        zero_survivors: Whether no `records__<K>` row carries `R`,
            post-operation.
        membership_referenced: Whether a surviving membership row's member
            pair resolves to `(K, R)`, post-operation.
        round_trip_broken: Whether some series of `(K, R)` fails C6's
            round-trip, post-operation.

    Returns:
        The union of tripped codes, or the lone `beyond-c1-c12` sentinel when
        the union is empty.
    """
    records_working = state.tables[table_name]
    codes: set["ImpactCode"] = set()
    if (
        zero_survivors
        and records_working.data.num_rows > 0
        and is_pinned_record_id(sidecar, kind, record_id)
    ):
        codes.add("C9")
    if zero_survivors and round_trip_broken:
        codes.add("C6")
    if zero_survivors and membership_referenced:
        codes.add("C10")
    if not codes:
        return ("beyond-c1-c12",)
    return tuple(sorted(codes))


def _deleted_ids_by_table(
    populations: "Sequence[TablePopulation]", selected: "Sequence[_SelectedRow]"
) -> dict[int, set[str]]:
    """Each records-category table's removed `record_id`s, by table index --
    O(selected); membership removals contribute nothing.

    Args:
        populations: The operation's resolved-table populations, canonical
            table order.
        selected: The drawn rows, canonical pooled order.

    Returns:
        `{table_index: removed record ids}` for every records table a drawn
        row came from.
    """
    deleted: dict[int, set[str]] = {}
    for table_idx, _physical_row, row in selected:
        if populations[table_idx].working_table.spec.category != "records":
            continue
        record_id = row["record_id"]
        assert isinstance(record_id, str)
        deleted.setdefault(table_idx, set()).add(record_id)
    return deleted


def _build_defects(
    state: "CorruptState",
    sidecar: "Sidecar",
    fork_path: str,
    populations: "Sequence[TablePopulation]",
    selected: "Sequence[_SelectedRow]",
    rule: str,
) -> list[DefectRecord]:
    """One `deleted_row` defect per removed row, source-coordinate locator,
    wake impact evaluated against the post-operation state.

    Args:
        state: The working set, after this operation's removals.
        sidecar: The source sidecar, for the wake's pinned-id lookup.
        fork_path: The sole branch's fork_path.
        populations: The operation's resolved-table populations, canonical
            table order.
        selected: The drawn rows, canonical pooled order.
        rule: The label to stamp on each emitted DefectRecord.

    Returns:
        One `DefectRecord` per entry of `selected`, in the same order.
    """
    slice_at = branch_slice_at(sidecar, fork_path)
    survivors: dict[int, set[str]] = {}
    referenced: dict[int, set[str]] = {}
    gone: set[tuple[str, str]] = set()
    for table_idx, ids in _deleted_ids_by_table(populations, selected).items():
        population = populations[table_idx]
        kind = population.working_table.spec.record_kind
        assert kind is not None
        survivors[table_idx] = column_values_among(
            state, state.tables[population.table_name], "record_id", ids
        )
        referenced[table_idx] = membership_referenced_ids(state, kind, ids)
        gone.update((kind, record_id) for record_id in ids - survivors[table_idx])
    round_trip_broken = _round_trip_broken_records(state, fork_path, slice_at, gone)
    defects: list[DefectRecord] = []
    for table_idx, _physical_row, row in selected:
        population = populations[table_idx]
        table_spec = population.working_table.spec
        row_category = row_category_for_table(table_spec)
        if table_spec.category == "records":
            kind = table_spec.record_kind
            assert kind is not None
            record_id = row["record_id"]
            assert isinstance(record_id, str)
            impact = _delete_wake_impact(
                state,
                sidecar,
                population.table_name,
                kind,
                record_id,
                record_id not in survivors[table_idx],
                record_id in referenced[table_idx],
                (kind, record_id) in round_trip_broken,
            )
        else:
            impact = ("beyond-c1-c12",)
        defects.append(
            DefectRecord.model_validate(
                {
                    "class": "deleted_row",
                    "rule": rule,
                    "impact": impact,
                    "location": row_locator(
                        population.table_name, row_category, table_spec, row
                    ),
                }
            )
        )
    return defects


class DeleteRowsCorrupter:
    """Corrupter for `kind: delete_rows` -- removes sampled rows from records
    / membership tables, declaring each removal's wake impact."""

    def apply(
        self,
        state: "CorruptState",
        operation: "CorruptOperation",
        rule: str,
        rng: "random.Random",
        fork_path: str,
        sidecar: "Sidecar",
    ) -> OperationOutcome:
        assert isinstance(operation, DeleteRows)
        table_names = resolve_target_tables(operation.target, sidecar)
        populations = resolve_pooled_populations(
            state, table_names, fork_path, operation.target.where
        )
        pool = PooledRows(tuple(populations), tuple(True for _ in populations))
        drawn = draw_pooled_rows(
            state, pool, operation.placement, operation.amount, rng
        )
        units_selected = len(drawn)
        if not drawn:
            return OperationOutcome(
                kind="delete_rows",
                tables=tuple(table_names),
                units_selected=0,
                units_affected=0,
                defects=(),
            )

        selected = _select_rows(populations, drawn)
        _record_tombstones(state, populations, selected)
        _remove_selected_rows(state, populations, selected)
        defects = _build_defects(state, sidecar, fork_path, populations, selected, rule)

        return OperationOutcome(
            kind="delete_rows",
            tables=tuple(table_names),
            units_selected=units_selected,
            units_affected=len(defects),
            defects=tuple(defects),
        )
