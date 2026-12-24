"""Probes shared by the streaming engine's and stream playback's tests.

`CountingEmit` records every statement the engine runs through an emit's
three query surfaces and every batch each batched answer read, and when each
answer was closed; `plan_operators` reads a statement's EXPLAIN.
`repeat_defect` writes the recipe world with one records row repeated — the
corrupted-emit shape Claims 7 and 8 read.
"""

from __future__ import annotations

import re
from functools import partial
from typing import TYPE_CHECKING, cast

from _support.sidecar_builder import Defect

if TYPE_CHECKING:
    from collections.abc import Generator, Iterator

    import duckdb

    from fabulexa_forge.reader import CarriedTable
    from fabulexa_forge.reader.emit import Emit

Row = tuple[object, ...]
Batches = list[list[Row]]

HISTORY_SCAN = 'SELECT DISTINCT "kind", "property" FROM main."history"'
"""The leading text of `text_carried_properties`' one scan (the pre-pass)."""

_PLAN_OPERATOR = re.compile(r"│\s*([A-Z][A-Z_]+)\s*│")
"""An operator name in DuckDB's boxed EXPLAIN rendering."""


def plan_operators(emit: Emit, sql: str) -> list[str]:
    """Every operator name in `sql`'s EXPLAIN plan, in plan order."""
    plan = "\n".join(str(row[1]) for row in emit.query(f"EXPLAIN {sql}", ()))
    return _PLAN_OPERATOR.findall(plan)


class CountingEmit:
    """Delegates to an open emit, recording every statement run through its
    three query surfaces and, per batched answer, every batch it read.

    `events` logs, in order, `("query_batches", sql)` when a batched answer
    is requested, `("batch", sql)` when it yields a batch and `("closed",
    sql)` when it is exhausted or closed.
    """

    def __init__(self, emit: Emit) -> None:
        self.inner = emit
        self.statements: list[tuple[str, str]] = []
        self.answers: list[Batches] = []
        self.events: list[tuple[str, str]] = []

    def __getattr__(self, name: str) -> object:
        return getattr(self.inner, name)

    def query(self, sql: str, parameters: tuple[object, ...]) -> list[Row]:
        self.statements.append(("query", sql))
        return self.inner.query(sql, parameters)

    def query_typed(self, sql: str, parameters: tuple[object, ...]) -> CarriedTable:
        self.statements.append(("query_typed", sql))
        return self.inner.query_typed(sql, parameters)

    def query_batches(
        self, sql: str, parameters: tuple[object, ...], batch_rows: int
    ) -> Iterator[list[Row]]:
        self.statements.append(("query_batches", sql))
        self.events.append(("query_batches", sql))
        answer: Batches = []
        self.answers.append(answer)
        batches = self.inner.query_batches(sql, parameters, batch_rows)
        return self._recorded(batches, answer, sql)

    def sql_of(self, surface: str) -> list[str]:
        """Every statement run through `surface`, in run order."""
        return [sql for name, sql in self.statements if name == surface]

    def _recorded(
        self, batches: Generator[list[Row], None, None], into: Batches, sql: str
    ) -> Generator[list[Row], None, None]:
        """Yield `batches`, appending each to `into`; closing closes `batches`."""
        try:
            for batch in batches:
                into.append(batch)
                self.events.append(("batch", sql))
                yield batch
        finally:
            batches.close()
            self.events.append(("closed", sql))


def _repeat_row(
    conn: duckdb.DuckDBPyConnection, table: str, record_id: str, replace: str
) -> None:
    """Append a copy of `record_id`'s row to `table`, `replace` applied."""
    conn.execute(
        f'INSERT INTO "{table}" SELECT * {replace} FROM "{table}"'
        ' WHERE "record_id" = ?',
        [record_id],
    )


def add_row_count(
    sidecar: dict[str, object], table: str, added: int
) -> dict[str, object]:
    """The sidecar with `table`'s row count raised by the `added` rows a
    database step writes."""
    for entry in cast("list[dict[str, object]]", sidecar["tables"]):
        if entry["name"] == table:
            entry["rows"] = cast(int, entry["rows"]) + added
    return sidecar


def repeat_defect(table: str, record_id: str, replace: str) -> Defect:
    """The recipe world with `record_id`'s row of `table` repeated."""
    return Defect(
        name=f"repeated {record_id}",
        sidecar=partial(add_row_count, table=table, added=1),
        database=partial(
            _repeat_row, table=table, record_id=record_id, replace=replace
        ),
    )
