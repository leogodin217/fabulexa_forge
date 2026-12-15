"""Misspelt ids and the keys slipped for them.

An operation that changes a reference's text can leave it naming no record. The
misspellings of an id, the ids a misspelling may not take, and the orphan key of
each such id, a slip of the key of the record the text named before, live here.
See `docs/architecture/corrupters.md` § Orphan keys.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from itertools import count, islice
from typing import TYPE_CHECKING

import pyarrow as pa

from fabulexa_forge._sql import cast_to_declared_type, is_integer_type, is_varchar_type
from fabulexa_forge.config.models import MutationCase, MutationTypo, MutationWhitespace
from fabulexa_forge.corrupters.operations._mutations import (
    apply_case,
    apply_whitespace,
    rotation,
    swap_adjacent,
)
from fabulexa_forge.corrupters.operations._units import column_values_among
from fabulexa_forge.reader.records_columns import presentation_id_type
from fabulexa_forge.reader.sidecar import OrphanKey

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence

    from fabulexa_forge.config.models import MutationSpec, ReferenceMutationSpec
    from fabulexa_forge.corrupters.state import CorruptState, WorkingTable
    from fabulexa_forge.reader.sidecar import Sidecar


@dataclass(frozen=True)
class MistypedId:
    """One id an operation made by changing a reference's text, and what its key
    is slipped from."""

    record_id: str
    """The new id; it names no live record of the kind."""
    replaced: str | None
    """The id the changed text named before, when that text named the same
    kind; None otherwise."""
    mutation: "MutationSpec"
    seed: float
    """The unit's draw in [0, 1); 0.0 for a mutation kind that spends none."""


# ---------------------------------------------------------------------------
# Misspellings
# ---------------------------------------------------------------------------


def _exchanges(text: str, seed: float) -> "Iterator[str]":
    """Each exchange of two adjacent characters that changes `text`, positions
    scanned from the seeded start."""
    for pos in rotation(len(text) - 1, seed):
        candidate = swap_adjacent(text, pos)
        if candidate != text:
            yield candidate


def _double_exchanges(text: str, seed: float) -> "Iterator[str]":
    """Each exchange of two adjacent characters after a first one, both
    positions scanned from the seeded start."""
    for once in _exchanges(text, seed):
        yield from _exchanges(once, seed)


def struck_again(text: str) -> "Iterator[str]":
    """`text` with its final character (`"0"` when it is empty) appended once,
    twice, ...; endless."""
    last = text[-1] if text else "0"
    candidate = text
    while True:
        candidate += last
        yield candidate


def _typos(text: str, seed: float) -> "Iterator[str]":
    """The `typo` candidates of `text`: every exchange, then, endless, its last
    character struck again."""
    yield from _exchanges(text, seed)
    yield from struck_again(text)


def id_candidates(
    record_id: str, mutation: "ReferenceMutationSpec", seed: float
) -> "Iterator[str]":
    """The misspellings of one id, best first.

    Args:
        record_id: The id; it names a live record.
        mutation: The operation's mutation.
        seed: The unit's draw in [0, 1).

    Yields:
        Under `typo`, endless: each exchange of two adjacent characters that
        changes the id, positions scanned from the seeded start, then the id
        with its last character struck again, and again. Under `case` and
        `whitespace`, one candidate, which may equal the id.
    """
    if isinstance(mutation, MutationTypo):
        yield from _typos(record_id, seed)
    elif isinstance(mutation, MutationCase):
        yield apply_case(record_id, mutation.form)
    else:
        yield apply_whitespace(record_id, mutation.where)


def _candidate_round(
    candidates: "Iterator[str]", text: str, strikes: int, number: int
) -> "Iterator[str]":
    """The candidates of `text` one lookup round covers.

    Round 0 holds every candidate but the struck ones, and at least `strikes`
    of those; each later round the next `strikes`. Which candidates a round
    holds never depends on the seed, which only orders the exchanges.

    Args:
        candidates: The candidates of `text`, exchanges before struck ones, at
            most one before the exchanges.
        text: The misspelt text.
        strikes: The struck candidates a round adds.
        number: The 0-based round.

    Returns:
        The round's candidates, in order.
    """
    start = 0 if number == 0 else len(text) + strikes * number
    return islice(candidates, start, len(text) + strikes * (number + 1))


# ---------------------------------------------------------------------------
# The ids a misspelling may take
# ---------------------------------------------------------------------------


def recorded_keys(
    state: "CorruptState", kind: str, earlier: "Mapping[tuple[str, str], OrphanKey]"
) -> dict[str, OrphanKey]:
    """Every key recorded for an id of `kind`.

    Args:
        state: The working set.
        kind: The records kind.
        earlier: The source sidecar's recorded orphan keys.

    Returns:
        record_id -> key, over the earlier runs' orphans, the records this run
        deleted, and the orphans this run made.
    """
    return {
        record_id: key
        for orphans in (earlier, state.minted_orphans)
        for (key_kind, record_id), key in orphans.items()
        if key_kind == kind
    } | state.deleted_records.get(kind, {})


def held_ids_among(
    state: "CorruptState", kind: str, candidates: "Collection[str]", sidecar: "Sidecar"
) -> set[str]:
    """The candidates a misspelt id toward `kind` may not take.

    Args:
        state: The working set at the operation's start.
        kind: The target kind; its records table is in the working set.
        candidates: The ids to look up.
        sidecar: The source's sidecar: pins and earlier runs' orphans.

    Returns:
        Those that name a live record, a record this run deleted, a pinned
        record, an earlier run's orphan, or an orphan this run made by another
        route than `mistyped`. One statement.
    """
    held = {
        record_id
        for record_id in recorded_keys(state, kind, sidecar.orphan_keys)
        if state.orphan_routes.get((kind, record_id)) != "mistyped"
    }
    held.update(sidecar.pinned_ids().get(kind, {}).values())
    return column_values_among(
        state, state.tables[f"records__{kind}"], "record_id", candidates
    ) | (held & set(candidates))


def misspelt_ids(
    state: "CorruptState",
    kind: str,
    units: "Sequence[tuple[str, float]]",
    mutation: "ReferenceMutationSpec",
    sidecar: "Sidecar",
) -> list[str | None]:
    """Each unit's misspelt id: its first candidate no id of `kind` holds.

    One statement per candidate round, whatever the unit count.

    Args:
        state: The working set at the operation's start.
        kind: The target kind; its records table is in the working set.
        units: Each unit's (id, draw in [0, 1)).
        mutation: The operation's mutation.
        sidecar: The source's sidecar.

    Returns:
        One id per unit, in order; None where a `case` or `whitespace` mutation
        gives none. Two units may take one id.
    """
    chosen: list[str | None] = [None] * len(units)
    for number in count() if isinstance(mutation, MutationTypo) else range(1):
        waiting = [unit for unit, new_id in enumerate(chosen) if new_id is None]
        if not waiting:
            break
        candidates = {
            candidate
            for record_id in {units[unit][0] for unit in waiting}
            for candidate in _candidate_round(
                id_candidates(record_id, mutation, 0.0), record_id, 1, number
            )
        }
        held = held_ids_among(state, kind, candidates, sidecar)
        for unit in waiting:
            record_id, seed = units[unit]
            offered = _candidate_round(
                id_candidates(record_id, mutation, seed), record_id, 1, number
            )
            chosen[unit] = next((each for each in offered if each not in held), None)
    return chosen


# ---------------------------------------------------------------------------
# Slipped keys
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _KeyReading:
    """One candidate key's text as its column's type reads it."""

    text: str
    """DuckDB's own text of the value."""
    value: int
    """A number equal for exactly the texts of one statement that the type
    reads as equal values."""
    live: bool
    """Whether a live record holds the value."""


def _read_keys(
    state: "CorruptState",
    target: "WorkingTable",
    column: str,
    sql_type: str,
    texts: "Iterable[str]",
) -> dict[str, _KeyReading]:
    """Read candidate keys in their column's type. One statement.

    Args:
        state: The working set.
        target: The working `records__<kind>` table.
        column: Its key column.
        sql_type: The column's declared type.
        texts: The candidates.

    Returns:
        Each text the type can hold, with its reading.

    Raises:
        SidecarStructureError: `sql_type` is not a type name.
    """
    candidates = pa.table({"text": pa.array(sorted(set(texts)), type=pa.string())})
    value = cast_to_declared_type('"text"', sql_type, try_cast=True)
    with (
        state.register_relation(target.data) as live,
        state.register_relation(candidates) as relation,
    ):
        rows = state.connection.execute(
            f'SELECT "text", CAST("value" AS VARCHAR),'
            f' dense_rank() OVER (ORDER BY "value"),'
            f' "value" IN (SELECT "{column}" FROM {live}'
            f' WHERE "{column}" IS NOT NULL)'
            f' FROM (SELECT "text", {value} AS "value" FROM {relation})'
            f' WHERE "value" IS NOT NULL'
        ).fetchall()
    return {row[0]: _KeyReading(row[1], row[2], row[3]) for row in rows}


def _live_keys(
    state: "CorruptState", kind: str, record_ids: "Collection[str]"
) -> dict[str, OrphanKey]:
    """The keys of the live records `record_ids` names. One statement.

    Args:
        state: The working set.
        kind: The records kind.
        record_ids: The ids to look up.

    Returns:
        record_id -> its least `record_index` and, as text, its least non-NULL
        `presentation_id` in the column's type order, over the rows it names.
    """
    target = state.tables[f"records__{kind}"]
    least_key = (
        "NULL"
        if presentation_id_type(target.spec) is None
        else 'CAST(MIN("presentation_id") AS VARCHAR)'
    )
    ids = pa.table({"id": pa.array(sorted(record_ids), type=pa.string())})
    with (
        state.register_relation(target.data) as relation,
        state.register_relation(ids) as ids_relation,
    ):
        rows = state.connection.execute(
            f'SELECT "record_id", MIN("record_index"), {least_key} FROM {relation}'
            f' WHERE "record_id" IN (SELECT "id" FROM {ids_relation})'
            ' GROUP BY "record_id"'
        ).fetchall()
    return {row[0]: OrphanKey(kind, *row) for row in rows}


def _integer_slips(value: int, seed: float) -> "Iterator[int]":
    """The slips of one integer key, best first: each exchange of two adjacent
    digits, then its last digit struck again once, twice, three times (0 takes
    10, 100, 1000). The sign is kept."""
    sign = -1 if value < 0 else 1
    digits = str(abs(value))
    for exchanged in _exchanges(digits, seed):
        yield sign * int(exchanged)
    if value == 0:
        yield from (10, 100, 1000)
        return
    for struck in islice(struck_again(digits), 3):
        yield sign * int(struck)


def _slip_integer_keys(
    state: "CorruptState",
    target: "WorkingTable",
    column: str,
    sql_type: str,
    slips: "Sequence[tuple[int | None, float]]",
    taken: set[int],
) -> list[int | None]:
    """The slipped value of each integer key, in order.

    Each takes its first slip the column's type holds and no live record, no
    taken key and no earlier entry has; failing that, the smallest such integer
    above the column's greatest live value (from 0 when none is live). The live
    values are fixed and the taken ones only grow, so one cursor serves every
    last resort.

    Args:
        state: The working set at the operation's start.
        target: The working `records__<kind>` table.
        column: Its key column.
        sql_type: The column's declared integer type.
        slips: Each entry's (key to slip, or None for the last resort; draw).
        taken: The keys recorded for the kind; each chosen key is added.

    Returns:
        One key per entry; None when the type holds no integer left.

    Raises:
        SidecarStructureError: `sql_type` is not a type name.
    """
    offered = {
        str(slip)
        for value, _seed in slips
        if value is not None
        for slip in _integer_slips(value, 0.0)
    }
    readings = _read_keys(state, target, column, sql_type, offered)
    free = {int(text) for text, reading in readings.items() if not reading.live}
    with state.register_relation(target.data) as relation:
        greatest = state.connection.execute(
            f'SELECT MAX("{column}") FROM {relation}'
        ).fetchone()
    assert greatest is not None
    cursor = 0 if greatest[0] is None else greatest[0] + 1
    chosen: list[int] = []
    for value, seed in slips:
        key = next(
            (
                slip
                for slip in (() if value is None else _integer_slips(value, seed))
                if slip in free and slip not in taken
            ),
            None,
        )
        if key is None:
            while cursor in taken:
                cursor += 1
            key = cursor
        taken.add(key)
        chosen.append(key)
    holdable = _read_keys(state, target, column, sql_type, map(str, chosen))
    return [key if str(key) in holdable else None for key in chosen]


@dataclass(frozen=True)
class _KeyText:
    """One text or other non-integer key to slip."""

    text: str
    mutation: "MutationSpec"
    seed: float


def _text_candidates(key: _KeyText, seed: float) -> "Iterator[str]":
    """The slips of one text key: a `case` or `whitespace` mutation's own
    result, then the `typo` candidates."""
    if isinstance(key.mutation, MutationCase | MutationWhitespace):
        yield from id_candidates(key.text, key.mutation, seed)
    yield from _typos(key.text, seed)


def _key_round(
    key: _KeyText, seed: float, sql_type: str, strikes: int, number: int
) -> "Iterator[str]":
    """The candidates of one non-integer key in one lookup round.

    Args:
        key: The key to slip.
        seed: The draw that orders the candidates.
        sql_type: The column's declared type.
        strikes: The struck candidates a text round adds.
        number: The 0-based round.

    Returns:
        Under a text type, `_candidate_round` of its slips; under any other,
        the key's exchanges in round 0 and its double exchanges in round 1.
    """
    if is_varchar_type(sql_type):
        return _candidate_round(_text_candidates(key, seed), key.text, strikes, number)
    return (_exchanges, _double_exchanges)[number](key.text, seed)


def _slip_key_texts(
    state: "CorruptState",
    target: "WorkingTable",
    sql_type: str,
    keys: "Sequence[_KeyText]",
    taken: "Iterable[str]",
) -> list[str | None]:
    """The slipped `presentation_id` of each key under a text or other
    non-integer type, as DuckDB's text of it.

    A round offers every key still without one its next candidates; each takes,
    in order, the first the type reads as a value no live record, no taken key
    and no other entry has. One statement per round.

    Args:
        state: The working set at the operation's start.
        target: The working `records__<kind>` table.
        sql_type: The column's declared type.
        keys: The keys to slip, in canonical unit order.
        taken: The keys recorded for the kind, as text.

    Returns:
        One key per entry; None when no candidate is left, never so under a
        text type.

    Raises:
        SidecarStructureError: `sql_type` is not a type name.
    """
    chosen: list[str | None] = [None] * len(keys)
    held = list(taken)
    strikes = max(Counter(key.text for key in keys).values(), default=0)
    for number in count() if is_varchar_type(sql_type) else range(2):
        waiting = [entry for entry, text in enumerate(chosen) if text is None]
        if not waiting:
            break
        # Entries sharing a key and a mutation are offered the same candidates.
        distinct = {(keys[e].text, id(keys[e].mutation)): keys[e] for e in waiting}
        offered = {
            candidate
            for key in distinct.values()
            for candidate in _key_round(key, 0.0, sql_type, strikes, number)
        }
        readings = _read_keys(
            state, target, "presentation_id", sql_type, offered.union(held)
        )
        held_values = {readings[text].value for text in held if text in readings}
        for entry in waiting:
            key = keys[entry]
            for candidate in _key_round(key, key.seed, sql_type, strikes, number):
                reading = readings.get(candidate)
                if (
                    reading is not None
                    and not reading.live
                    and reading.value not in held_values
                ):
                    chosen[entry] = reading.text
                    held.append(reading.text)
                    held_values.add(reading.value)
                    break
    return chosen


def _slip_presentation_keys(
    state: "CorruptState",
    target: "WorkingTable",
    orphans: "Sequence[MistypedId]",
    replaced: "Sequence[OrphanKey | None]",
    recorded: "Iterable[OrphanKey]",
) -> "Sequence[str | int | None]":
    """The slipped presentation key of each new orphan.

    Args:
        state: The working set at the operation's start.
        target: The working `records__<kind>` table.
        orphans: The new orphans, in canonical unit order.
        replaced: The key each is slipped from, parallel to `orphans`.
        recorded: Every key recorded for the kind.

    Returns:
        One key per orphan, rendered per OrphanKey; None when the kind has no
        `presentation_id`, no candidate is acceptable, or there is none to
        slip.

    Raises:
        SidecarStructureError: The column's declared type is not a type name.
    """
    sql_type = presentation_id_type(target.spec)
    slipped: list[str | int | None] = [None] * len(orphans)
    sources = [
        (entry, orphan, key.presentation_id)
        for entry, (orphan, key) in enumerate(zip(orphans, replaced, strict=True))
        if key is not None and key.presentation_id is not None
    ]
    if sql_type is None or not sources:
        return slipped
    taken = [key.presentation_id for key in recorded if key.presentation_id is not None]
    keys: Sequence[str | int | None]
    if is_integer_type(sql_type):
        keys = _slip_integer_keys(
            state,
            target,
            "presentation_id",
            sql_type,
            [(int(source), orphan.seed) for _entry, orphan, source in sources],
            {int(key) for key in taken},
        )
    else:
        keys = _slip_key_texts(
            state,
            target,
            sql_type,
            [
                _KeyText(str(source), orphan.mutation, orphan.seed)
                for _entry, orphan, source in sources
            ],
            [str(key) for key in taken],
        )
    for (entry, _orphan, _source), key in zip(sources, keys, strict=True):
        slipped[entry] = key
    return slipped


def slip_orphan_key(
    state: "CorruptState",
    kind: str,
    orphans: "Sequence[MistypedId]",
    earlier: "Mapping[tuple[str, str], OrphanKey]",
) -> tuple[OrphanKey, ...]:
    """The key of each id an operation made unresolvable by changing its text.

    Total: every entry gets a key. A `(kind, id)` this run or an earlier one
    already recorded, or that names a record this run deleted, keeps that key
    and records nothing. The caller records each new orphan's route.

    Args:
        state: The working set at the operation's start; `state.minted_orphans`
            gains each new key.
        kind: The target kind.
        orphans: The operation's orphans toward `kind`, in canonical unit
            order.
        earlier: The source sidecar's recorded orphan keys.

    Returns:
        One OrphanKey per entry, in order; entries naming one id share one key.
        `presentation_id` is None when the kind has none, no candidate is
        acceptable, or there is no key to slip.

    Raises:
        SidecarStructureError: The kind's `presentation_id` type is not a type
            name.
    """
    keys = recorded_keys(state, kind, earlier)
    first_by_id: dict[str, MistypedId] = {}
    for orphan in orphans:
        if orphan.record_id not in keys:
            first_by_id.setdefault(orphan.record_id, orphan)
    if not first_by_id:
        return tuple(keys[orphan.record_id] for orphan in orphans)

    target = state.tables[f"records__{kind}"]
    new = list(first_by_id.values())
    named = {orphan.replaced for orphan in new if orphan.replaced is not None}
    sources = keys | _live_keys(state, kind, named)
    replaced = [
        None if orphan.replaced is None else sources.get(orphan.replaced)
        for orphan in new
    ]
    index_type = next(
        col.type for col in target.spec.columns if col.name == "record_index"
    )
    indexes = _slip_integer_keys(
        state,
        target,
        "record_index",
        index_type,
        [
            (None if key is None else key.record_index, orphan.seed)
            for orphan, key in zip(new, replaced, strict=True)
        ],
        {key.record_index for key in keys.values()},
    )
    presentations = _slip_presentation_keys(state, target, new, replaced, keys.values())
    for orphan, index, presentation in zip(new, indexes, presentations, strict=True):
        assert index is not None  # a BIGINT index always has a next integer
        key = OrphanKey(kind, orphan.record_id, index, presentation)
        state.minted_orphans[(kind, orphan.record_id)] = key
        keys[orphan.record_id] = key
    return tuple(keys[orphan.record_id] for orphan in orphans)
