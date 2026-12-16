"""The one read of a `history` text as its property's declared type.

- `read_history_value` gives the typed value of a text the type holds, NULL of
  one it cannot, and an `unreadable` predicate that tells that NULL from a NULL
  text's; under VARCHAR it is the text itself.
- `history_value_text` gives a zoned type's text in the session's zone, an
  unreadable one as it is, and every other type's text expression unchanged.
- `election_or_text` gives an election's rendering of a readable text and the
  text itself otherwise.
- The tape's-end disagreement relation reads an any-kind reference's as-of
  value without a colon as an id: it agrees with its cell only when both name
  the column's sole declared kind's same record.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.corrupt_runs import hand_edited
from _support.sidecar_builder import Defect
from _support.spanning import declare_customer_heads, write_spanning

from fabulexa_forge.derivations.properties import (
    HistoryValue,
    election_or_text,
    history_value_text,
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
    "sql_type", ["BIGINT", "TIMESTAMP", "TIMETZ", "VARCHAR", "DOUBLE[]"]
)
def test_text_of_an_unzoned_type_is_the_expression_itself(sql_type: str) -> None:
    """No SQL is added around a text no session zone changes."""
    assert history_value_text('"t"', sql_type) == '"t"'


@pytest.mark.parametrize(
    ("sql_type", "text", "shown"),
    [
        pytest.param(
            "TIMESTAMPTZ", "2024-07-05 12:00:00+00", "2024-07-05 08:00:00-04", id="utc"
        ),
        pytest.param(
            "TIMESTAMP WITH TIME ZONE",
            "2024-01-05 21:00:00+09",
            "2024-01-05 07:00:00-05",
            id="another-offset",
        ),
        pytest.param(
            "TIMESTAMPTZ[]",
            "[2024-07-05 12:00:00+00, NULL]",
            "['2024-07-05 08:00:00-04', NULL]",
            id="list",
        ),
        pytest.param(
            "TIMESTAMPTZ[]",
            "[soon, 2024-07-05 12:00:00+00]",
            "[NULL, '2024-07-05 08:00:00-04']",
            id="list-with-an-unreadable-element",
        ),
        pytest.param("TIMESTAMPTZ", "soon", "soon", id="unreadable"),
        pytest.param("TIMESTAMPTZ", None, None, id="null"),
    ],
)
def test_text_of_a_zoned_type_is_in_the_session_zone(
    sql_type: str, text: str | None, shown: str | None
) -> None:
    """The typed value's text in the session's zone, an unreadable text itself
    (an unreadable element of a readable list is NULL), NULL for NULL."""
    shown_sql = history_value_text('"t"', sql_type)
    with duckdb.connect() as conn:
        conn.execute("SET TimeZone = 'America/New_York'")
        row = conn.execute(
            f'SELECT {shown_sql} FROM (SELECT CAST(? AS VARCHAR) AS "t")',
            [text],
        ).fetchone()
    assert row == (shown,)


def test_text_of_a_zoned_non_type_name_is_refused() -> None:
    """A zoned type that is no type name is refused by name."""
    with pytest.raises(SidecarStructureError, match="TIMESTAMPTZ; DROP"):
        history_value_text('"t"', "TIMESTAMPTZ; DROP")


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


_SOLE_KIND_HEAD = Defect(name="sole_kind_head", sidecar=declare_customer_heads)
"""The spanning fixture whose `head` declares `customer` alone."""


@pytest.mark.parametrize(
    ("world", "value", "cell_edits", "disagreeing"),
    [
        pytest.param(None, "'k02'", (), ["q02"], id="no-colon"),
        pytest.param(
            None, "'k02'", (_NULL_HEAD_CELL,), ["q02"], id="no-colon-null-cell"
        ),
        pytest.param(None, "NULL", (_NULL_HEAD_CELL,), [], id="null-null-cell"),
        pytest.param(None, "'customer:k02'", (), [], id="clean"),
        pytest.param(_SOLE_KIND_HEAD, "'k02'", (), [], id="sole-kind"),
        pytest.param(_SOLE_KIND_HEAD, "'k01'", (), ["q02"], id="sole-kind-other-id"),
        pytest.param(
            _SOLE_KIND_HEAD,
            "'k02'",
            (_NULL_HEAD_CELL,),
            ["q02"],
            id="sole-kind-null-cell",
        ),
    ],
)
def test_any_kind_value_without_a_colon_is_compared_as_an_id(
    tmp_path: Path,
    world: Defect | None,
    value: str,
    cell_edits: tuple[str, ...],
    disagreeing: list[str],
) -> None:
    """A colon-less as-of value names no kind where the column declares
    several, so it disagrees with every cell, a NULL one too; over one declared
    kind it agrees with the cell naming that kind's same record."""
    clean = tmp_path / "clean"
    clean.mkdir()
    write_spanning(clean, world)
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
