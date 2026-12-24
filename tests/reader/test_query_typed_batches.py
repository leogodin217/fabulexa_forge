"""Tests for `Emit.query_typed_batches` and the CSV writer's streamed read of
staged parts.

Verifies, over the spanning fixture: the batches carry `query_typed`'s result,
at most `batch_rows` rows each; a statement over a staged relation reads it
on the emit's own connection (where `query_batches` refuses); a single-read
relation is dropped and forgotten once the body exits, read in full or not;
a failing statement raises RunDatabaseError; a fetch failing mid-stream
under `write_csv` raises ExportRuntimeError from RunDatabaseError, leaving the
connection usable and no staged table; and `write_csv` over many parts,
each reading its own single-read relation, writes the bytes of the same parts
over their recipes while the staged tables stay bounded — none left after a
part is written, none at the end.
"""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

import pyarrow as pa
import pytest
from _support.spanning import write_spanning

from fabulexa_forge.errors import ExportRuntimeError
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import RunDatabaseError
from fabulexa_forge.reader.staging import staged_reference, staged_relation
from fabulexa_forge.writers.csv import write_csv

if TYPE_CHECKING:
    from collections.abc import Iterator
    from contextlib import AbstractContextManager
    from pathlib import Path

    from fabulexa_forge.reader.carriage import CarriedBatches
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.staging import StagedRelation

_CATALOG_SQL = (
    "SELECT table_name FROM duckdb_tables() "
    "WHERE temporary AND starts_with(table_name, '_forge_staged_') "
    "ORDER BY table_name"
)
"""The staged tables that exist on the emit's connection now."""

_HISTORY_SQL = (
    'SELECT "record_id", "property", "sim_time", "value" FROM main."history" '
    'ORDER BY "sim_time" DESC, "record_id", "property"'
)

_PARTS = 40
"""Parts written by the bound test: far more than any staged-table bound."""


def _create_from(select: str, quoted_name: str) -> tuple[str, ...]:
    """The one statement staging `select` as `quoted_name`."""
    return (f"CREATE TEMP TABLE {quoted_name} AS {select}",)


def _single_read(select: str) -> StagedRelation:
    """A single-read relation, no horizon, staging `select`."""
    return staged_relation(partial(_create_from, select), None, True)


def _part(index: int) -> str:
    """A part of its own: the history rows of every `_PARTS`-th sim time."""
    return (
        f'SELECT * FROM ({_HISTORY_SQL}) WHERE "sim_time" % {_PARTS} = {index} '
        'ORDER BY "sim_time" DESC, "record_id", "property"'
    )


def _staged_tables(emit: Emit) -> list[str]:
    """The names of the staged tables on `emit`'s connection now."""
    return [str(row[0]) for row in emit.query(_CATALOG_SQL, ())]


@pytest.fixture(scope="module")
def spanning_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The spanning fixture (`_support.spanning`), written once per module."""
    dest = tmp_path_factory.mktemp("spanning")
    write_spanning(dest, None)
    return dest


@pytest.fixture()
def emit(spanning_dir: Path) -> Iterator[Emit]:
    """The spanning fixture, opened for one test."""
    with open_emit(spanning_dir) as opened:
        yield opened


def test_batches_carry_query_typed_s_result(emit: Emit) -> None:
    whole = emit.query_typed(_HISTORY_SQL, ())
    with emit.query_typed_batches(_HISTORY_SQL, (), 7) as carried:
        batches = list(carried.batches)
    assert carried.types == whole.types
    assert len(batches) > 1
    assert all(batch.num_rows <= 7 for batch in batches)
    assert pa.Table.from_batches(batches, schema=carried.schema).equals(whole.data)


def test_a_single_read_relation_is_read_and_dropped(emit: Emit) -> None:
    relation = _single_read(_HISTORY_SQL)
    emit.register_staged([relation])
    sql = staged_reference(relation)
    with pytest.raises(RunDatabaseError, match="staged relation"):
        emit.query_batches(sql, (), 7)
    with emit.query_typed_batches(sql, (), 7) as carried:
        assert _rows_pulled(carried.batches) > 0
    assert _staged_tables(emit) == []
    with pytest.raises(RunDatabaseError, match="not registered"):
        emit.query_typed(sql, ())


def _rows_pulled(batches: Iterator[pa.RecordBatch]) -> int:
    """Pull every batch; the rows read."""
    return sum(batch.num_rows for batch in batches)


def test_a_part_read_body_still_drops_its_relation(emit: Emit) -> None:
    relation = _single_read(_HISTORY_SQL)
    emit.register_staged([relation])
    with emit.query_typed_batches(staged_reference(relation), (), 1) as carried:
        next(carried.batches)
    assert _staged_tables(emit) == []
    assert emit.query("SELECT 1", ()) == [(1,)]


def test_a_failing_statement_raises_run_database_error(emit: Emit) -> None:
    with pytest.raises(RunDatabaseError, match="query_typed_batches failed"):
        with emit.query_typed_batches("SELECT * FROM no_such_table", (), 7):
            pass


_LATE_FAILURE_ROWS = 300_000
"""Rows of the late-failing part's staged relation."""

_LATE_FAILURE_AT = 200_000
"""The first row the late-failing part fails on: past `write_csv`'s first
batch (65,536 rows)."""


def test_write_csv_fetch_failing_mid_stream_raises_from_run_database_error(
    emit: Emit, tmp_path: Path
) -> None:
    """A part whose rows fail only past its first batch: `write_csv` writes
    that batch, then raises ExportRuntimeError whose cause is the pull's
    RunDatabaseError; the part's single-read relation is still dropped and the
    emit's connection answers the next statement."""
    # One thread, so the part streams in order and its first batch is fetched
    # before the scan reaches the failing rows.
    emit.query("SET threads = 1", ())
    relation = staged_relation(
        partial(_create_from, f"SELECT i FROM range({_LATE_FAILURE_ROWS}) AS t(i)"),
        None,
        True,
    )
    emit.register_staged([relation])
    part = (
        f"SELECT CASE WHEN i < {_LATE_FAILURE_AT} THEN i "
        f"ELSE error('late row') END AS i FROM ({staged_reference(relation)})"
    )

    with pytest.raises(ExportRuntimeError) as raised:
        write_csv(emit, "late", (part,), tmp_path)

    cause = raised.value.__cause__
    assert isinstance(cause, RunDatabaseError)
    assert "query_typed_batches failed" in str(cause)
    assert "late row" in str(cause)
    written = (tmp_path / "late.csv").read_text(encoding="utf-8").splitlines()
    assert 1 < len(written) <= _LATE_FAILURE_AT
    assert _staged_tables(emit) == []
    assert emit.query("SELECT 1", ()) == [(1,)]


def test_write_csv_of_many_staged_parts_is_bounded_and_byte_equal(
    emit: Emit, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bound: no staged table outlives the part that read it, over `_PARTS`
    parts (none exists as each part starts, none at the end); the file equals
    the one written over the parts' recipes."""
    recipes = tuple(_part(index) for index in range(_PARTS))
    staged_dir, recipe_dir = tmp_path / "staged", tmp_path / "recipe"
    staged_dir.mkdir()
    recipe_dir.mkdir()
    write_csv(emit, "history", recipes, recipe_dir)

    relations = [_single_read(recipe) for recipe in recipes]
    emit.register_staged(relations)
    staged_at_each_part: list[int] = []
    read = emit.query_typed_batches

    def _counting(
        sql: str, parameters: tuple[object, ...], batch_rows: int
    ) -> AbstractContextManager[CarriedBatches]:
        staged_at_each_part.append(len(_staged_tables(emit)))
        return read(sql, parameters, batch_rows)

    monkeypatch.setattr(emit, "query_typed_batches", _counting)
    written = write_csv(
        emit,
        "history",
        tuple(staged_reference(relation) for relation in relations),
        staged_dir,
    )

    assert staged_at_each_part == [0] * _PARTS
    assert _staged_tables(emit) == []
    assert (
        written.row_count
        == emit.query(f"SELECT COUNT(*) FROM ({_HISTORY_SQL})", ())[0][0]
    )
    assert (staged_dir / "history.csv").read_bytes() == (
        recipe_dir / "history.csv"
    ).read_bytes()
