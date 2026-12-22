"""The builder scaffold the fold tests share: one declared type per emit.

`test_state_at.py`, `test_state_at_end.py` and `test_row_state_events.py`
materialize the folds against minimal emits holding one declared type's
`records__<kind>` table and `history`, written through
`_support.sidecar_builder.write_emit` only. The type carries the property
classes the folds distinguish — tracked (a history row per change),
`slice_only` (the current value only) and constant — in the order the caller
declares them, and an optional `presentation_id`. Every row value is the
caller's. `creation_seeds` gives the `history` rows that back a record's
tracked cells at its creation, with the caller's creation values.

`write_wide_fold_emit` builds one wide type (many tracked properties) through
the same scaffold, and `measure_fold_peak` runs the fold over a raw read-only
connection with DuckDB's profiler — the memory test and the sprint demo share
both.
"""

from __future__ import annotations

import json
import random
from typing import TYPE_CHECKING, Any

import duckdb
from _support.emit_rows import history_row
from _support.sidecar_builder import (
    OriginDecl,
    TypeDecl,
    key_space,
    partition_key,
    prop_column,
    write_emit,
)

from fabulexa_forge.derivations.row_state_events import build_row_state_events_sql
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from _support.sidecar_builder import Defect

_TRUNK: tuple[dict[str, object], ...] = (
    {"fork_path": "trunk", "parent": None, "slice_at": 9999, "replication": ""},
)

_LISTED = OriginDecl("listed", "listed")

_COUNTER_KEY = partition_key(key_space("counter", prefix="", width=0, start=1))
"""The `presentation_keys` entry of a `fold_type` that mints a `presentation_id`:
an unprefixed counter, so every value is distinct across the table (C25)."""


def tracked(name: str) -> dict[str, object]:
    """A history-tracked, tracked-class VARCHAR property column, which the run
    may empty."""
    return prop_column(
        f"prop__{name}",
        "VARCHAR",
        history_tracked=True,
        temporal_class="tracked",
        may_be_emptied=True,
    )


def slice_only(name: str) -> dict[str, object]:
    """An untracked, slice_only-class VARCHAR property column."""
    return prop_column(
        f"prop__{name}", "VARCHAR", history_tracked=False, temporal_class="slice_only"
    )


STATUS_SCORE: tuple[dict[str, object], ...] = (tracked("status"), slice_only("score"))
"""A tracked `status`, then a `slice_only` `score`."""

INTERLEAVED: tuple[dict[str, object], ...] = (
    tracked("alpha"),
    slice_only("beta"),
    tracked("gamma"),
)
"""Tracked `alpha`, `slice_only` `beta`, tracked `gamma`: classes interleaved
against declaration order."""

NAME: tuple[dict[str, object], ...] = (tracked("name"),)
"""A single tracked `name`."""


def fold_type(
    kind: str,
    properties: Sequence[dict[str, object]],
    *,
    presentation_id_type: str | None = None,
) -> TypeDecl:
    """One listed-origin dimension type with no lifecycle, capacity or collection.

    Args:
        kind: The type name.
        properties: Its author property columns, in declaration order.
        presentation_id_type: The `presentation_id` DuckDB type when the type
            mints one; None for no `presentation_id` column.

    Returns:
        The type declaration.
    """
    return TypeDecl(
        name=kind,
        role="dimension",
        origins=(_LISTED,),
        properties=tuple(properties),
        presentation_id_type=presentation_id_type,
    )


def record_row(
    record_id: str,
    *,
    created: int,
    last_mutation: int,
    record_index: int,
    props: Mapping[str, object],
    active: bool = True,
    deactivated_at: int | None = None,
    fork_path: str = "trunk",
    presentation_id: int | None = None,
) -> dict[str, object]:
    """One `records__<kind>` row of a `fold_type` type, from the listed origin.

    Args:
        record_id: The record id.
        created: `created_sim_time`.
        last_mutation: `last_mutation_sim_time`.
        record_index: `record_index`.
        props: Property name (without `prop__`) -> value, for every property.
        active: `active`.
        deactivated_at: `deactivated_at`.
        fork_path: `fork_path`.
        presentation_id: `presentation_id`; the column is written iff not None.

    Returns:
        The row mapping, keyed by column name.
    """
    row: dict[str, object] = {
        "fork_path": fork_path,
        "record_id": record_id,
        "created_sim_time": created,
        "active": active,
        "deactivated_at": deactivated_at,
        "last_mutation_sim_time": last_mutation,
        "record_index": record_index,
        "origin": _LISTED.origin_id,
        "origin_number": None,
        **{f"prop__{name}": value for name, value in props.items()},
    }
    if presentation_id is not None:
        row["presentation_id"] = presentation_id
    return row


def creation_seeds(
    kind: str,
    records: Sequence[tuple[str, int]],
    values: Mapping[str, str | None],
) -> list[dict[str, object]]:
    """The creation seeds of `kind`'s records: their tracked properties' first rows.

    One `history` row per record per named tracked property, at the record's own
    `created_sim_time`, carrying the creation value the caller gives (scenario
    data — the same value for every record).

    Args:
        kind: The record kind.
        records: (record_id, created_sim_time) per record.
        values: Tracked property name (without `prop__`) -> its creation value.

    Returns:
        The `history` rows, record by record, each record's in `values` order.
    """
    return [
        history_row(kind, record_id, prop, created, value)
        for record_id, created in records
        for prop, value in values.items()
    ]


def write_fold_emit(
    dest: Path,
    decl: TypeDecl,
    records: Sequence[Mapping[str, object]],
    history: Sequence[Mapping[str, object]],
    *,
    defect: Defect | None = None,
) -> Path:
    """Write an emit of `decl` alone, on a trunk sliced at 9999, through `write_emit`.

    Args:
        dest: The emit directory.
        decl: The one declared type, from `fold_type`.
        records: Its `records__<kind>` rows, from `record_row`.
        history: The `history` rows.
        defect: The named defect the rows carry, or None.

    Returns:
        dest.
    """
    write_emit(
        dest,
        types=(decl,),
        rows={f"records__{decl.name}": records, "history": history},
        branches=_TRUNK,
        defect=defect,
        extra=(
            {"presentation_keys": {decl.name: {"key": _COUNTER_KEY}}}
            if decl.presentation_id_type is not None
            else None
        ),
    )
    return dest


def write_wide_fold_emit(
    dest: Path,
    *,
    kind: str,
    records: int,
    tracked_count: int,
    changes_per_property: int,
    seed: int,
) -> frozenset[str]:
    """Write a conformant emit of one kind with many tracked properties.

    `records` records created at 0; `tracked_count` tracked VARCHAR properties
    named p00, p01, ...; each record's series is a genesis row at 0 then
    `changes_per_property` changes at distinct seeded-random instants with
    values differing from their predecessor; every fifth record deactivated
    after its last change. Written through `write_fold_emit` only.

    Returns:
        The property names, for the fold's `properties` / `change_scope`.
    """
    rng = random.Random(seed)
    names = [f"p{i:02d}" for i in range(tracked_count)]
    horizon = changes_per_property * 10
    record_rows: list[dict[str, object]] = []
    history: list[dict[str, object]] = []
    for index in range(records):
        record_id = f"r{index:04d}"
        current: dict[str, object] = {}
        last_mutation = 0
        for name in names:
            history.append(history_row(kind, record_id, name, 0, "v0"))
            instants = sorted(rng.sample(range(1, horizon), changes_per_property))
            for change, instant in enumerate(instants, start=1):
                history.append(
                    history_row(kind, record_id, name, instant, f"v{change}")
                )
            current[name] = f"v{changes_per_property}"
            last_mutation = max(last_mutation, instants[-1])
        deactivated = index % 5 == 4
        record_rows.append(
            record_row(
                record_id,
                created=0,
                last_mutation=last_mutation + 1 if deactivated else last_mutation,
                record_index=index,
                props=current,
                active=not deactivated,
                deactivated_at=last_mutation + 1 if deactivated else None,
            )
        )
    write_fold_emit(
        dest, fold_type(kind, [tracked(n) for n in names]), record_rows, history
    )
    return frozenset(names)


def measure_fold_peak(
    emit_dir: Path,
    profile_path: Path,
    *,
    kind: str,
    properties: frozenset[str],
    change_scope: frozenset[str],
    with_row_ordinal: bool,
) -> tuple[int, list[tuple[Any, ...]]]:
    """Run the fold on one thread and read DuckDB's peak buffer memory for it.

    Builds the fold SQL through the reader, then executes it over a fresh
    read-only connection to `run.duckdb` with `threads=1` and JSON profiling
    (`SYSTEM_PEAK_BUFFER_MEMORY` enabled) written to `profile_path`.

    Args:
        emit_dir: The emit directory.
        profile_path: Where DuckDB writes the query profile.
        kind: The record kind.
        properties: The after-image properties.
        change_scope: The properties driving 'u' membership.
        with_row_ordinal: Passed to the fold builder.

    Returns:
        (system_peak_buffer_memory in bytes, the fold's rows).
    """
    with open_emit(emit_dir) as emit:
        sql = build_row_state_events_sql(
            emit.sidecar,
            "trunk",
            kind,
            properties,
            change_scope,
            ordered=True,
            with_row_ordinal=with_row_ordinal,
            record_identity=(),
            reconcile=None,
            selection=None,
            kept_keys={},
        )
    conn = duckdb.connect(str(emit_dir / "run.duckdb"), read_only=True)
    try:
        conn.execute("SET threads = 1")
        conn.execute("PRAGMA enable_profiling = 'json'")
        conn.execute(f"SET profiling_output = '{profile_path}'")
        conn.execute(
            "SET custom_profiling_settings = "
            """'{"SYSTEM_PEAK_BUFFER_MEMORY": "true"}'"""
        )
        rows = conn.execute(sql).fetchall()
    finally:
        conn.close()
    profile = json.loads(profile_path.read_text())
    return int(profile["system_peak_buffer_memory"]), rows
