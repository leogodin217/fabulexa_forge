"""`insert_rows`: phantom-row injection into records-category tables.

See `docs/architecture/corrupters.md` § `insert_rows` for the population/unit,
id-universe, phantom-assembly, and impact rule this handler implements.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from functools import partial
from itertools import islice
from typing import TYPE_CHECKING

import pyarrow as pa

from fabulexa_forge.config.models import InsertRows
from fabulexa_forge.corrupters.manifest import DefectRecord
from fabulexa_forge.corrupters.operations._impact import (
    PooledRows,
    column_values_among,
    draw_pooled_rows,
    kind_has_tracked_genesis_property,
    membership_referenced_ids,
    resolve_pooled_populations,
    row_category_for_table,
    row_dict,
    row_locator,
    with_c13,
)
from fabulexa_forge.corrupters.operations._mutations import (
    apply_resample,
    resample_donor_pool,
    rotation,
    swap_adjacent,
)
from fabulexa_forge.corrupters.selection import (
    match_column_entries,
    resolve_target_tables,
)
from fabulexa_forge.corrupters.state import OperationOutcome, WorkingTable
from fabulexa_forge.corrupters.validate import insert_eligible_columns

if TYPE_CHECKING:
    import random
    from collections.abc import Callable, Collection, Iterator, Sequence

    from fabulexa_forge.config.models import CorruptOperation
    from fabulexa_forge.corrupters.operations._impact import TablePopulation
    from fabulexa_forge.corrupters.state import CorruptState
    from fabulexa_forge.reader.sidecar import Sidecar


@dataclass
class _KnownIds:
    """What one operation knows of a kind's id universe (design doc §
    Semantics, `insert_rows` -- the id universe): the ids it has looked up,
    and which of those -- or of its own phantoms -- are taken. O(selected)."""

    looked_up: set[str]
    """Every id checked against the universe so far, phantoms included."""
    taken: set[str]
    """The looked-up ids in the universe, plus every phantom assigned."""


def _taken_ids(
    state: "CorruptState", sidecar: "Sidecar", kind: str, candidates: "Collection[str]"
) -> set[str]:
    """The `candidates` in kind K's id universe at the operation's start: the
    working `records__<K>` ids, `history.record_id` values for K, non-NULL
    `member__<f>__id` cells whose partner kind cell is K, non-NULL cells of
    every records `prop__` column whose `references` target is K, the
    sidecar's pinned ids for K, and K's working tombstones.

    Args:
        state: The working set, as of this operation's start.
        sidecar: The source emit's sidecar.
        kind: The donor's own records kind (K).
        candidates: The ids to look up.

    Returns:
        The subset of `candidates` the universe holds.
    """
    taken: set[str] = set()
    records_table = state.tables.get(f"records__{kind}")
    if records_table is not None:
        taken |= column_values_among(state, records_table, "record_id", candidates)
    history_table = state.tables.get("history")
    if history_table is not None:
        taken |= column_values_among(
            state, history_table, "record_id", candidates, ("kind", kind)
        )
    taken |= membership_referenced_ids(state, kind, candidates)
    for working_table in state.tables.values():
        if working_table.spec.category != "records":
            continue
        for col in working_table.spec.columns:
            if col.name.startswith("prop__") and col.references == kind:
                taken |= column_values_among(state, working_table, col.name, candidates)
    pinned = set(sidecar.pinned_ids().get(kind, {}).values())
    tombstones = state.deleted_record_ids.get(kind, set())
    taken.update(id_ for id_ in candidates if id_ in pinned or id_ in tombstones)
    return taken


def _known_ids_by_kind(
    state: "CorruptState",
    sidecar: "Sidecar",
    populations: "Sequence[TablePopulation]",
    drawn: "Sequence[tuple[int, int]]",
) -> dict[str, _KnownIds]:
    """Each drawn donor kind's universe, looked up at once for every
    candidate `_derive_phantom_id` can reach without colliding with the
    universe: every transposition of every drawn donor's id, and as many of
    its fallback ids as the id is drawn -- one statement set per kind.

    Args:
        state: The working set, as of this operation's start.
        sidecar: The source emit's sidecar.
        populations: The operation's resolved-table populations, canonical
            table order.
        drawn: The drawn `(table_index, row_pos)` donor units.

    Returns:
        `{kind: _KnownIds}` for every kind a drawn donor belongs to.
    """
    draws_by_kind: dict[str, Counter[str]] = {}
    for table_idx, row_pos in drawn:
        population = populations[table_idx]
        kind = population.working_table.spec.record_kind
        assert kind is not None  # RecordsCategoryTarget confines to records
        donor_id = population.content.column("record_id")[row_pos].as_py()
        assert isinstance(donor_id, str)
        draws_by_kind.setdefault(kind, Counter())[donor_id] += 1
    candidates_by_kind: dict[str, set[str]] = {}
    for kind, draws in draws_by_kind.items():
        candidates = candidates_by_kind.setdefault(kind, set())
        for donor_id, times in draws.items():
            candidates.update(
                swap_adjacent(donor_id, pos) for pos in range(len(donor_id) - 1)
            )
            candidates.update(islice(_fallback_ids(donor_id), times))
    return {
        kind: _KnownIds(
            looked_up=candidates, taken=_taken_ids(state, sidecar, kind, candidates)
        )
        for kind, candidates in candidates_by_kind.items()
    }


def _is_taken(
    state: "CorruptState",
    sidecar: "Sidecar",
    kind: str,
    known: _KnownIds,
    candidate: str,
) -> bool:
    """Whether `candidate` is in kind K's id universe, looking it up on the
    working set the first time it is asked.

    Args:
        state: The working set, as of this operation's start.
        sidecar: The source emit's sidecar.
        kind: The donor's own records kind (K).
        known: K's looked-up ids, mutated in place.
        candidate: The id to check.

    Returns:
        True iff `candidate` is taken.
    """
    if candidate not in known.looked_up:
        known.taken |= _taken_ids(state, sidecar, kind, (candidate,))
        known.looked_up.add(candidate)
    return candidate in known.taken


def _fallback_ids(donor_id: str) -> "Iterator[str]":
    """`donor_id` with its final character (or `"0"`, when `donor_id` is
    empty) appended once, twice, ... -- the phantom id's total fallback."""
    filler = donor_id[-1] if donor_id else "0"
    candidate = donor_id
    while True:
        candidate += filler
        yield candidate


def _derive_phantom_id(
    donor_id: str, seed: float, is_taken: "Callable[[str], bool]"
) -> str:
    """A fresh id derived from `donor_id`, absent from the id universe (design
    doc § Semantics, `insert_rows` -- phantom assembly): the first adjacent-
    character exchange, positions scanned in seeded rotation, absent from
    the universe; failing that, the total fallback of `donor_id` with its
    final character (or `"0"`, when `donor_id` is empty) appended repeatedly.

    Args:
        donor_id: The donor row's record_id.
        seed: The id-derivation rotation's per-phantom draw.
        is_taken: Whether an id is in the kind's universe (donor_id always
            is, so a transposition that reproduces it is never chosen).

    Returns:
        A fresh id, guaranteed absent from the universe.
    """
    for pos in rotation(len(donor_id) - 1, seed):
        candidate = swap_adjacent(donor_id, pos)
        if not is_taken(candidate):
            return candidate
    return next(
        candidate for candidate in _fallback_ids(donor_id) if not is_taken(candidate)
    )


class InsertRowsCorrupter:
    """Corrupter for `kind: insert_rows` -- clones sampled donor rows under
    fresh, plausible record_ids; optionally resamples matched payload cells."""

    def apply(
        self,
        state: "CorruptState",
        operation: "CorruptOperation",
        rule: str,
        rng: "random.Random",
        fork_path: str,
        sidecar: "Sidecar",
    ) -> OperationOutcome:
        assert isinstance(operation, InsertRows)
        table_names = resolve_target_tables(operation.target, sidecar)
        populations = resolve_pooled_populations(
            state, table_names, fork_path, operation.target.where
        )
        entries = operation.target.columns
        if entries is not None:
            per_table_columns: "Sequence[Sequence[str]]" = [
                match_column_entries(
                    entries, insert_eligible_columns(population.working_table.spec)
                )
                for population in populations
            ]
        else:
            per_table_columns = [[] for _ in populations]

        pool = PooledRows(tuple(populations), tuple(True for _ in populations))
        drawn = draw_pooled_rows(
            state, pool, operation.placement, operation.amount, rng
        )
        units_selected = len(drawn)
        if not drawn:
            return OperationOutcome(
                kind="insert_rows",
                tables=tuple(table_names),
                units_selected=0,
                units_affected=0,
                defects=(),
            )

        known_ids = _known_ids_by_kind(state, sidecar, populations, drawn)
        c13_by_kind: dict[str, bool] = {}
        donor_pool_cache: dict[tuple[int, str], list[object]] = {}
        new_rows_by_table: list[list[dict[str, object]]] = [[] for _ in populations]
        defects: list[DefectRecord] = []
        for table_idx, row_pos in drawn:
            population = populations[table_idx]
            table_spec = population.working_table.spec
            kind = table_spec.record_kind
            assert kind is not None  # RecordsCategoryTarget confines to records

            known = known_ids[kind]

            donor = row_dict(population.content, row_pos)
            donor_id = donor["record_id"]
            assert isinstance(donor_id, str)
            # RNG order: one draw for the id-derivation rotation, then one
            # draw per resolved resample column, per phantom.
            id_seed = rng.random()
            phantom_id = _derive_phantom_id(
                donor_id, id_seed, partial(_is_taken, state, sidecar, kind, known)
            )
            known.looked_up.add(phantom_id)
            known.taken.add(phantom_id)

            phantom = dict(donor)
            phantom["record_id"] = phantom_id
            phantom["record_index"] = state.mint_record_index(population.table_name)
            for column in per_table_columns[table_idx]:
                seed = rng.random()
                current = donor[column]
                if current is None:
                    continue  # NULL-invariance: a NULL cloned cell stays NULL
                cache_key = (table_idx, column)
                if cache_key not in donor_pool_cache:
                    donor_pool_cache[cache_key] = resample_donor_pool(
                        state, population.working_table, fork_path, column, None
                    )
                phantom[column] = apply_resample(
                    current, seed, donor_pool_cache[cache_key]
                )

            new_rows_by_table[table_idx].append(phantom)
            # C13: a phantom carries no history, so it lacks its genesis row for
            # every history_tracked, round-trippable prop of its kind. When the
            # kind has no such property the phantom breaks no conformance code.
            if kind not in c13_by_kind:
                c13_by_kind[kind] = kind_has_tracked_genesis_property(
                    population.working_table
                )
            impact = with_c13(("beyond-c1-c12",), c13_by_kind[kind])
            row_category = row_category_for_table(table_spec)
            defects.append(
                DefectRecord.model_validate(
                    {
                        "class": "phantom_row",
                        "rule": rule,
                        "impact": impact,
                        "location": row_locator(
                            population.table_name, row_category, table_spec, phantom
                        ),
                    }
                )
            )

        for table_idx, population in enumerate(populations):
            new_rows = new_rows_by_table[table_idx]
            if not new_rows:
                continue
            schema = population.working_table.data.schema
            new_rows_table = pa.Table.from_pylist(new_rows, schema=schema)
            new_data = pa.concat_tables([population.working_table.data, new_rows_table])
            state.tables[population.table_name] = WorkingTable(
                spec=population.working_table.spec, data=new_data
            )

        return OperationOutcome(
            kind="insert_rows",
            tables=tuple(table_names),
            units_selected=units_selected,
            units_affected=len(defects),
            defects=tuple(defects),
        )
