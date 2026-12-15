"""Tests for the positional pools, `current_value` and the bounded weighted draw.

Each pool's `locate(i)` must equal, for every `i`, the entry at `i` of the list
the deleted enumeration built; `draw_weighted_sample` must return the indices the
deleted list-of-keys form returned. The old forms are inlined here as oracles.
"""

from __future__ import annotations

import math
import random
from typing import TYPE_CHECKING

import pyarrow as pa
import pyarrow.compute as pc
import pytest
from _support.sidecar_builder import OriginDecl, TypeDecl

from fabulexa_forge.config.models import Amount
from fabulexa_forge.corrupters.operations._units import (
    PooledCells,
    PooledRows,
    TablePopulation,
    current_value,
    pool_series_units,
    resolve_pooled_populations,
)
from fabulexa_forge.corrupters.selection import draw_weighted_sample
from fabulexa_forge.corrupters.state import CorruptState

from .._helpers import column_spec, declared_sidecar, table_spec, working_table

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence
    from pathlib import Path

    from fabulexa_forge.corrupters.state import WorkingTable

_FORK_PATH = "trunk"

_TABLE_ROWS: dict[str, int] = {"records__a": 3, "records__b": 2, "records__c": 4}
"""Each fixture table's population rows on the trunk."""

_CELL_COLUMNS: tuple[tuple[str, ...], ...] = (("prop__x", "prop__y"), (), ("prop__x",))
"""Matched columns per table; `records__b` matches none, so it holds no cell."""

_ROW_INCLUDED: tuple[bool, ...] = (True, False, True)
"""`records__b` is excluded from the row pool."""


def _records_table(name: str, rows: int) -> WorkingTable:
    """A records table of `rows` trunk rows plus one off-branch row, with two
    VARCHAR properties."""
    spec = table_spec(
        name,
        "records",
        (
            column_spec("fork_path", "VARCHAR"),
            column_spec("record_id", "VARCHAR"),
            column_spec(
                "prop__x", "VARCHAR", history_tracked=False, temporal_class="slice_only"
            ),
            column_spec(
                "prop__y", "VARCHAR", history_tracked=False, temporal_class="slice_only"
            ),
        ),
        record_kind=name.removeprefix("records__"),
    )
    trunk = [
        {
            "fork_path": _FORK_PATH,
            "record_id": f"r{rows - index}",
            "prop__x": f"x{index}",
            "prop__y": f"y{index}",
        }
        for index in range(rows)
    ]
    off_branch = {
        "fork_path": "other",
        "record_id": "r0",
        "prop__x": "x",
        "prop__y": "y",
    }
    return working_table(spec, [off_branch, *trunk])


@pytest.fixture
def state() -> Iterator[CorruptState]:
    """A working set of the three fixture tables."""
    tables = {name: _records_table(name, rows) for name, rows in _TABLE_ROWS.items()}
    working = CorruptState(tables=tables)
    yield working
    working.close()


@pytest.fixture
def populations(state: CorruptState, tmp_path: Path) -> tuple[TablePopulation, ...]:
    """The three tables' trunk populations, canonical table order."""
    sidecar = declared_sidecar(
        tmp_path,
        types=(
            TypeDecl(name="a", role="dimension", origins=(OriginDecl("a", "listed"),)),
        ),
        lifecycles=(),
        engine_kinds=(),
        extra=None,
        slice_at=0,
    )
    return tuple(
        resolve_pooled_populations(
            state, sorted(_TABLE_ROWS), _FORK_PATH, None, sidecar
        )
    )


def old_enumerate_cell_units(
    populations: Sequence[TablePopulation],
    per_table_columns: Sequence[Sequence[str]],
) -> list[tuple[int, int, str]]:
    """The deleted `enumerate_cell_units`, verbatim: the cell-pool oracle."""
    units: list[tuple[int, int, str]] = []
    for table_idx, (population, columns) in enumerate(
        zip(populations, per_table_columns)
    ):
        for row_pos in range(population.content.num_rows):
            for column in columns:
                units.append((table_idx, row_pos, column))
    return units


def old_enumerate_row_units(
    populations: Sequence[TablePopulation], table_included: Sequence[bool]
) -> list[tuple[int, int]]:
    """The deleted `enumerate_row_units`, verbatim: the row-pool oracle."""
    units: list[tuple[int, int]] = []
    for table_idx, (population, included) in enumerate(
        zip(populations, table_included)
    ):
        if not included:
            continue
        for row_pos in range(population.content.num_rows):
            units.append((table_idx, row_pos))
    return units


def old_enumerate_series_units(
    population: pa.Table, timeline_source: pa.Table, fork_path: str
) -> tuple[tuple[str, str, str], ...]:
    """The deleted `enumerate_series_units`, verbatim but for its column-shape
    guard: the series-pool oracle."""
    population_triples: set[tuple[str, str, str]] = set()
    for i in range(population.num_rows):
        kind = population.column("kind")[i].as_py()
        record_id = population.column("record_id")[i].as_py()
        property_name = population.column("property")[i].as_py()
        population_triples.add((kind, record_id, property_name))

    timeline_counts: dict[tuple[str, str, str], int] = {}
    src_fork_paths = timeline_source.column("fork_path")
    src_kinds = timeline_source.column("kind")
    src_record_ids = timeline_source.column("record_id")
    src_properties = timeline_source.column("property")
    for i in range(timeline_source.num_rows):
        if src_fork_paths[i].as_py() != fork_path:
            continue
        key = (
            src_kinds[i].as_py(),
            src_record_ids[i].as_py(),
            src_properties[i].as_py(),
        )
        timeline_counts[key] = timeline_counts.get(key, 0) + 1

    qualifying = sorted(
        triple for triple in population_triples if timeline_counts.get(triple, 0) >= 2
    )
    return tuple(qualifying)


def old_draw_weighted_sample(
    weights: Sequence[float], amount: Amount, rng: random.Random
) -> list[int]:
    """The deleted list-of-keys `draw_weighted_sample`, verbatim, with
    `_amount_k` inlined: the weighted-draw oracle."""
    n = len(weights)
    if n == 0:
        return []
    if amount.rate is not None:
        k = math.floor(amount.rate * n)
    else:
        assert amount.count is not None
        k = min(amount.count, n)
    keys: list[tuple[float, int]] = []
    for index, weight in enumerate(weights):
        u = rng.random()
        if weight > 0:
            keys.append((u ** (1.0 / weight), index))
    if not keys:
        return []
    k = min(k, len(keys))
    keys.sort(key=lambda pair: (-pair[0], pair[1]))
    return sorted(index for _key, index in keys[:k])


class ScriptedRandom(random.Random):
    """A Random whose `random()` replays `values` cyclically, so equal keys --
    and the draw's tie-break -- can be forced."""

    def __init__(self, values: Sequence[float]) -> None:
        super().__init__(0)
        self._values = values
        self._next = 0

    def random(self) -> float:
        """The next scripted value."""
        value = self._values[self._next % len(self._values)]
        self._next += 1
        return value


def test_pooled_cells_locate_matches_old_enumeration(
    populations: tuple[TablePopulation, ...],
) -> None:
    """Every cell unit locates to the old list's entry at its index; the pool's
    length is the old list's, and the first index past it raises."""
    # Arrange
    pool = PooledCells(populations, _CELL_COLUMNS)
    oracle = old_enumerate_cell_units(populations, _CELL_COLUMNS)

    # Act
    located = [pool.locate(unit) for unit in range(len(pool))]

    # Assert
    assert len(oracle) == 3 * 2 + 4 * 1
    assert located == oracle
    with pytest.raises(IndexError):
        pool.locate(len(oracle))


def test_pooled_rows_locate_matches_old_enumeration(
    populations: tuple[TablePopulation, ...],
) -> None:
    """Every row unit locates to the old list's entry at its index, the
    excluded table contributing none; the first index past it raises."""
    # Arrange
    pool = PooledRows(populations, _ROW_INCLUDED)
    oracle = old_enumerate_row_units(populations, _ROW_INCLUDED)

    # Act
    located = [pool.locate(unit) for unit in range(len(pool))]

    # Assert
    assert len(oracle) == 3 + 4
    assert located == oracle
    with pytest.raises(IndexError):
        pool.locate(len(oracle))


def _history_table() -> pa.Table:
    """History rows over mixed-case ids (Python's and the engine's string order
    must agree), single-row timelines, and an off-branch timeline."""
    timelines = [
        (_FORK_PATH, "item", "b", "level", 2),
        (_FORK_PATH, "item", "B", "level", 3),
        (_FORK_PATH, "item", "a", "level", 1),
        (_FORK_PATH, "item", "a", "size", 2),
        (_FORK_PATH, "Item", "z", "level", 2),
        (_FORK_PATH, "item", "a10", "level", 2),
        (_FORK_PATH, "item", "a9", "level", 2),
        ("other", "item", "a", "level", 3),
        ("other", "item", "c", "level", 2),
    ]
    rows = [
        (fork_path, kind, record_id, property_name, tick, f"{record_id}-{tick}")
        for fork_path, kind, record_id, property_name, events in timelines
        for tick in range(1, events + 1)
    ]
    names = ("fork_path", "kind", "record_id", "property", "sim_time", "value")
    columns = list(zip(*rows))
    return pa.table(
        {
            name: pa.array(values, type=pa.int64() if name == "sim_time" else None)
            for name, values in zip(names, columns)
        }
    )


def test_pooled_series_locate_matches_old_enumeration(state: CorruptState) -> None:
    """Every series unit locates to the old tuple's entry at its index: only
    trunk timelines of two or more rows among the population qualify, in
    Python's string order."""
    # Arrange
    timeline_source = _history_table()
    population = timeline_source.filter(
        pc.not_equal(timeline_source.column("record_id"), "a9")
    )
    oracle = old_enumerate_series_units(population, timeline_source, _FORK_PATH)

    # Act
    pool = pool_series_units(state, population, timeline_source, _FORK_PATH)
    located = [pool.locate(unit) for unit in range(len(pool))]

    # Assert
    assert len(oracle) == 5
    assert located == list(oracle)


def test_current_value_reads_written_cell_else_population_cell() -> None:
    """A cell this pass wrote reads back its written value (None included);
    every other cell reads the population content."""
    # Arrange
    content = pa.table({"prop__x": ["x0", "x1"], "prop__y": ["y0", "y1"]})
    written: dict[tuple[int, str], object] = {(0, "prop__x"): None, (1, "prop__y"): "w"}

    # Act
    values = {
        (row_pos, column): current_value(content, written, row_pos, column)
        for row_pos in range(2)
        for column in ("prop__x", "prop__y")
    }

    # Assert
    assert values == {
        (0, "prop__x"): None,
        (0, "prop__y"): "y0",
        (1, "prop__x"): "x1",
        (1, "prop__y"): "w",
    }


_WEIGHTS: tuple[float, ...] = (0.5, 0.0, 2.0, 1.0, 0.0, 3.0, 1.0, 0.25, 1.0, 4.0)
"""Fixed per-unit weights, zero-weight units included."""


@pytest.mark.parametrize(
    "amount",
    [Amount(count=1), Amount(count=3), Amount(count=20), Amount(rate=0.5)],
    ids=["count-1", "count-3", "count-past-positive", "rate-half"],
)
@pytest.mark.parametrize("seed", [0, 7, 42, 1234])
def test_draw_weighted_sample_matches_old_list_form(amount: Amount, seed: int) -> None:
    """On fixed weights and seeds the bounded-heap draw returns the old list
    form's indices and leaves the stream where the old form left it."""
    # Arrange
    rng, oracle_rng = random.Random(seed), random.Random(seed)

    # Act
    drawn = draw_weighted_sample(_WEIGHTS, amount, rng)

    # Assert
    assert drawn == old_draw_weighted_sample(_WEIGHTS, amount, oracle_rng)
    assert rng.random() == oracle_rng.random()


def test_draw_weighted_sample_breaks_key_ties_by_lower_index() -> None:
    """Equal keys keep the lower-indexed units, as the old form did."""
    # Arrange
    weights = [1.0] * 6
    scripted = (0.5, 0.9, 0.5, 0.9, 0.5, 0.5)

    # Act
    drawn = draw_weighted_sample(weights, Amount(count=3), ScriptedRandom(scripted))

    # Assert
    oracle = old_draw_weighted_sample(
        weights, Amount(count=3), ScriptedRandom(scripted)
    )
    assert drawn == oracle == [0, 1, 3]
