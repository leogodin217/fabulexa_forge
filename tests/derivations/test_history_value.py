"""The one read of a `history` text as its property's declared type.

- `read_history_value` gives the typed value of a text the type holds, NULL of
  one it cannot, and an `unreadable` predicate that tells that NULL from a NULL
  text's; under VARCHAR it is the text itself.
- `election_or_text` gives an election's rendering of a readable text and the
  text itself otherwise.
- The tape's-end disagreement relation counts an any-kind reference's as-of
  value without a colon as disagreeing, whatever the cell holds.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.corrupt_runs import hand_edited
from _support.spanning import write_spanning

from fabulexa_forge.derivations.properties import (
    HistoryValue,
    election_or_text,
    read_history_value,
)
from fabulexa_forge.derivations.tape_end import build_tape_end_disagreement_sql
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import SidecarStructureError

from ._tape_end_bundles import SLICE_AT

if TYPE_CHECKING:
    from pathlib import Path

_UUID = "abcdef00-0000-4000-8000-000000000001"

_READS = [
    pytest.param("BIGINT", "15", "15", id="bigint"),
    pytest.param("BIGINT", " 7", "7", id="bigint-padded"),
    pytest.param("DOUBLE", "1.75", "1.75", id="double"),
    pytest.param("DATE", "2024-02-05", "2024-02-05", id="date"),
    pytest.param("UUID", _UUID, _UUID, id="uuid"),
    pytest.param("BOOLEAN", "TRUE", "true", id="boolean-recased"),
    pytest.param("HUGEINT", str(10**30), str(10**30), id="hugeint"),
]
"""Each type, a text it holds and the typed value's text."""

_UNREADABLE = [
    pytest.param("BIGINT", "twelve", id="bigint"),
    pytest.param("DOUBLE", "n/a", id="double"),
    pytest.param("DATE", "2024-13-45", id="date"),
    pytest.param("UUID", "not-a-uuid", id="uuid"),
    pytest.param("BOOLEAN", "maybe", id="boolean"),
    pytest.param("HUGEINT", "lots", id="hugeint"),
]
"""Each type and a text it cannot hold."""


def read(sql_type: str, text: str | None) -> tuple[object, ...]:
    """(the typed expression's type, its value as text, `unreadable`) of
    `text` read as `sql_type`."""
    value = read_history_value('"t"', sql_type)
    with duckdb.connect() as conn:
        row = conn.execute(
            f"SELECT typeof({value.expr}), CAST({value.expr} AS VARCHAR),"
            f' {value.unreadable} FROM (SELECT CAST(? AS VARCHAR) AS "t")',
            [text],
        ).fetchone()
    assert row is not None
    return row


@pytest.mark.parametrize(("sql_type", "text", "typed"), _READS)
def test_readable_text_is_its_typed_value(sql_type: str, text: str, typed: str) -> None:
    """A text DuckDB reads as the type, padded or re-cased included, is the
    typed value and readable."""
    assert read(sql_type, text) == (sql_type, typed, False)


@pytest.mark.parametrize(("sql_type", "text"), _UNREADABLE)
def test_unreadable_text_is_null_and_flagged(sql_type: str, text: str) -> None:
    """A text the type cannot hold is a typed NULL, and `unreadable`."""
    assert read(sql_type, text) == (sql_type, None, True)


@pytest.mark.parametrize(
    "sql_type", ["BIGINT", "DOUBLE", "DATE", "UUID", "BOOLEAN", "HUGEINT"]
)
def test_null_text_is_null_and_not_flagged(sql_type: str) -> None:
    """A NULL text is a typed NULL too, and `unreadable` is false, never
    NULL."""
    assert read(sql_type, None) == (sql_type, None, False)


@pytest.mark.parametrize("sql_type", ["VARCHAR", "VARCHAR(12)"])
def test_varchar_is_the_text_itself(sql_type: str) -> None:
    """Under a VARCHAR type no cast is rendered and nothing is unreadable."""
    assert read_history_value('"t"', sql_type) == HistoryValue(
        expr='"t"', unreadable="FALSE"
    )


def test_non_type_name_is_refused() -> None:
    """A declared type that is no type name is refused by name."""
    with pytest.raises(SidecarStructureError, match="BIGINT; DROP"):
        read_history_value('"t"', "BIGINT; DROP")


@pytest.mark.parametrize(
    ("source_type", "text", "shown"),
    [
        pytest.param("DOUBLE", "1.75", "rendered", id="double"),
        pytest.param("DOUBLE", "n/a", "n/a", id="double-unreadable"),
        pytest.param("BIGINT", "15", "rendered", id="bigint"),
        pytest.param("BIGINT", "1.75x", "1.75x", id="bigint-unreadable"),
        pytest.param("BIGINT", None, None, id="null"),
    ],
)
def test_election_or_text_shows_an_unreadable_text(
    source_type: str, text: str | None, shown: str | None
) -> None:
    """The rendering of a readable text, an unreadable text itself, and NULL
    where the text (so the rendering) is NULL."""
    rendered = "CASE WHEN \"t\" IS NOT NULL THEN 'rendered' END"
    shown_sql = election_or_text('"t"', source_type, rendered)
    with duckdb.connect() as conn:
        row = conn.execute(
            f'SELECT {shown_sql} FROM (SELECT CAST(? AS VARCHAR) AS "t")',
            [text],
        ).fetchone()
    assert row == (shown,)


_Q02_HEAD = (
    " WHERE \"kind\" = 'engine__queue' AND \"record_id\" = 'q02'"
    ' AND "property" = \'head\' AND "sim_time" = 60'
)
"""Engine queue q02's last any-kind `head` value (`customer:k02`)."""

_NULL_HEAD_CELL = (
    'UPDATE "records__engine__queue" SET "prop__head" = NULL,'
    ' "ref_kind__head" = NULL WHERE "record_id" = \'q02\''
)


@pytest.mark.parametrize(
    ("value", "cell_edits", "disagreeing"),
    [
        pytest.param("'k02'", (), ["q02"], id="no-colon"),
        pytest.param("'k02'", (_NULL_HEAD_CELL,), ["q02"], id="no-colon-null-cell"),
        pytest.param("NULL", (_NULL_HEAD_CELL,), [], id="null-null-cell"),
        pytest.param("'customer:k02'", (), [], id="clean"),
    ],
)
def test_any_kind_value_without_a_colon_disagrees_with_every_cell(
    tmp_path: Path,
    value: str,
    cell_edits: tuple[str, ...],
    disagreeing: list[str],
) -> None:
    """A colon-less as-of value splits to NULLs yet disagrees with a NULL cell
    too, where a NULL value agrees."""
    clean = tmp_path / "clean"
    clean.mkdir()
    write_spanning(clean, None)
    edited = hand_edited(
        clean,
        tmp_path / "edited",
        (f'UPDATE "history" SET "value" = {value}{_Q02_HEAD}', *cell_edits),
    )
    with open_emit(edited) as emit:
        sql = build_tape_end_disagreement_sql(
            emit.sidecar, "trunk", "engine__queue", ["head"], SLICE_AT, kept_keys={}
        )
        assert [row[0] for row in emit.query(sql, ())] == disagreeing
