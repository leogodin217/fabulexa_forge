"""The horizon store: every truncated relation, staged, equals its recipe.

`open_truncated_tape` gives one staged relation per base table (horizon T,
not single-read), whose one statement creates it from the table's recipe
(`build_truncated_history_sql`, `build_truncated_records_sql`,
`build_truncated_membership_sql`), and maps the table to its
`staged_reference`. Checked on the spanning fixture and on a marked bundle (a
real `corrupt` run's `schema_drift` of it, `prop__capacity__units` dropped
from `records__courier`), at several T (before the data, at its first
instant, mid-run, at the last history instant, at and past the tape's end):
each statement and each staged relation is the recipe's; a statement over
each base table through the staged wrap returns the recipe wrap's rows, in
order; one statement reading every base table at once does too; and one emit
walking every T twice (so horizons are evicted and rebuilt) still agrees.
The tape is pure: the same (sidecar, fork_path, T) gives the same staged
relations, a different T none of the same names.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.spanning import write_spanning

from exporters._corrupted_bundles import SPANNING_DRIFTS, write_drifted_bundle
from fabulexa_forge._sql import quote_identifier
from fabulexa_forge.derivations.truncated_tape import (
    build_truncated_history_sql,
    build_truncated_membership_sql,
    build_truncated_records_sql,
    open_truncated_tape,
)
from fabulexa_forge.exporters.base_relations import shadow_base_relations
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import Sidecar, TableSpec

FORK_PATH = "trunk"

#: Before the data, its first instant, mid-run, the last history instant,
#: the tape's end (`slice_at` 100) and past it.
HORIZONS = (-1, 0, 25, 60, 100, 250)

_MARKED_DRIFT = "courier_capacity_units_dropped"


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The clean spanning fixture, and a marked bundle corrupted from it."""
    clean = tmp_path_factory.mktemp("spanning")
    write_spanning(clean, None)
    marked = tmp_path_factory.mktemp("marked") / "bundle"
    write_drifted_bundle(clean, SPANNING_DRIFTS[_MARKED_DRIFT], marked)
    return {"spanning": clean, "marked": marked}


def _recipe(sidecar: Sidecar, table: TableSpec, at_sim_time: int) -> str:
    """The table's truncated-at-T recipe, by its category (the oracle)."""
    if table.category == "fixed":
        return build_truncated_history_sql(FORK_PATH, at_sim_time)
    assert table.record_kind is not None
    if table.category == "records":
        return build_truncated_records_sql(
            sidecar, FORK_PATH, table.record_kind, at_sim_time
        )
    assert table.property is not None
    return build_truncated_membership_sql(
        sidecar, FORK_PATH, table.record_kind, table.property, at_sim_time
    )


def _recipes(sidecar: Sidecar, at_sim_time: int) -> dict[str, str]:
    """Base-table name -> its truncated-at-T recipe, in sidecar table order."""
    return {
        table.name: _recipe(sidecar, table, at_sim_time) for table in sidecar.tables()
    }


def _rows(
    emit: Emit, sql: str, base_relations: Mapping[str, str]
) -> list[tuple[object, ...]]:
    """`sql`, wrapped so the base tables it reads resolve to `base_relations`."""
    return emit.query(shadow_base_relations(sql, base_relations), ())


def _every_table_sql(sidecar: Sidecar) -> str:
    """One statement reading every base table: each one's rows, tagged."""
    return " UNION ALL ".join(
        f"SELECT '{table.name}' AS t, COUNT(*) AS n, "
        f"hash(list(to_json(r))) AS h FROM {quote_identifier(table.name)} AS r"
        for table in sidecar.tables()
    )


def _assert_tape_equals_recipes(emit: Emit, at_sim_time: int) -> None:
    """Every base table, read through the staged wrap, returns the recipe
    wrap's rows in order; so does one statement reading them all."""
    tape = open_truncated_tape(emit.sidecar, FORK_PATH, at_sim_time)
    emit.register_staged(tape.staged)
    recipes = _recipes(emit.sidecar, at_sim_time)
    for name in recipes:
        sql = f"SELECT * FROM {quote_identifier(name)}"
        assert _rows(emit, sql, tape.base_relations) == _rows(emit, sql, recipes), (
            name,
            at_sim_time,
        )
    every = _every_table_sql(emit.sidecar)
    assert _rows(emit, every, tape.base_relations) == _rows(emit, every, recipes)


@pytest.mark.parametrize("bundle", ["spanning", "marked"])
@pytest.mark.parametrize("at_sim_time", HORIZONS)
def test_staged_relations_are_the_recipes(
    bundles: dict[str, Path], bundle: str, at_sim_time: int
) -> None:
    """One staged relation per base table, in sidecar order, at horizon T,
    not single-read, whose one statement creates it from the table's recipe;
    each table maps to its staged reference."""
    with open_emit(bundles[bundle]) as emit:
        tape = open_truncated_tape(emit.sidecar, FORK_PATH, at_sim_time)
        recipes = _recipes(emit.sidecar, at_sim_time)
    assert [r.horizon for r in tape.staged] == [at_sim_time] * len(recipes)
    assert not any(r.single_read for r in tape.staged)
    assert [r.statements for r in tape.staged] == [
        (f"CREATE TEMP TABLE {quote_identifier(r.name)} AS {recipe}",)
        for r, recipe in zip(tape.staged, recipes.values(), strict=True)
    ]
    assert dict(tape.base_relations) == {
        name: f"SELECT * FROM temp.{quote_identifier(r.name)}"
        for name, r in zip(recipes, tape.staged, strict=True)
    }


@pytest.mark.parametrize("bundle", ["spanning", "marked"])
@pytest.mark.parametrize("at_sim_time", HORIZONS)
def test_staged_rows_and_order_equal_the_recipes(
    bundles: dict[str, Path], bundle: str, at_sim_time: int
) -> None:
    """Every truncated relation, staged, returns its recipe's rows in order."""
    with open_emit(bundles[bundle]) as emit:
        _assert_tape_equals_recipes(emit, at_sim_time)


@pytest.mark.parametrize("bundle", ["spanning", "marked"])
def test_walking_every_horizon_twice_agrees(
    bundles: dict[str, Path], bundle: str
) -> None:
    """On one emit, every T in turn and then again (horizons evicted and
    rebuilt), each staged relation still returns its recipe's rows in order."""
    with open_emit(bundles[bundle]) as emit:
        for at_sim_time in HORIZONS + HORIZONS:
            _assert_tape_equals_recipes(emit, at_sim_time)


def test_tape_staging_is_pure(bundles: dict[str, Path]) -> None:
    """The same (sidecar, fork_path, T) gives the same staged relations; a
    different T shares no name with it."""
    with open_emit(bundles["spanning"]) as emit:
        sidecar = emit.sidecar
    first = open_truncated_tape(sidecar, FORK_PATH, 25)
    assert open_truncated_tape(sidecar, FORK_PATH, 25).staged == first.staged
    other = {r.name for r in open_truncated_tape(sidecar, FORK_PATH, 60).staged}
    assert other.isdisjoint(r.name for r in first.staged)
