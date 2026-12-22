"""Shared helpers for the impact-oracle tests.

`Working` holds an opened emit materialised as a working set, and simulates
one operation on it: each `write`, `remove`, `add`, `rename`, `retype` or
`drop` replaces the table's content (and, for a column act, its spec) and
returns the act that reports it, so a test states the acts
and the post-operation state together. `begin` marks operation start (damage
done before it is an earlier operation's). `probe` drafts write a cell's own
value back, the differential's whole-emit draft set; `verdicts` and
`drifted_verdicts` pair `validate`'s verdict with the oracles' (claim 6);
`StatementCounter` is the claim-5 recording proxy
(`tests/corrupters/test_mirrors.py`'s pattern).
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Literal

import pyarrow as pa

from fabulexa_forge._sql import quote_identifier
from fabulexa_forge.corrupters.base_writer import write_base_emit
from fabulexa_forge.corrupters.impact.drafts import (
    CellAct,
    ColumnAct,
    DefectDraft,
    ResolutionScope,
    RowAddedAct,
    RowRemovedAct,
)
from fabulexa_forge.corrupters.impact.oracles_history import (
    C6Oracle,
    C11Oracle,
    C13Oracle,
    C21Oracle,
    C22Oracle,
)
from fabulexa_forge.corrupters.impact.oracles_identity import (
    C19Oracle,
    C20Oracle,
    C23Oracle,
)
from fabulexa_forge.corrupters.impact.oracles_references import C17Oracle, C18Oracle
from fabulexa_forge.corrupters.impact.oracles_rows import (
    C7Oracle,
    C9Oracle,
    C10Oracle,
    C16Oracle,
)
from fabulexa_forge.corrupters.impact.oracles_structural import C3Oracle, C12Oracle
from fabulexa_forge.corrupters.manifest import ColumnLocator
from fabulexa_forge.corrupters.state import CorruptState, WorkingTable
from fabulexa_forge.reader import CorruptionMark
from fabulexa_forge.reader.conformance import validate
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

    import duckdb

    from fabulexa_forge.corrupters.impact.drafts import CheckOracle, DefectAct
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import ColumnSpec

ORACLES: tuple[CheckOracle, ...] = (
    C6Oracle(),
    C7Oracle(),
    C9Oracle(),
    C10Oracle(),
    C11Oracle(),
    C13Oracle(),
    C16Oracle(),
)
"""One oracle per check of this phase."""

CODES = frozenset(oracle.code for oracle in ORACLES)
"""The seven checks the oracles declare."""

NEW_ORACLES: tuple[CheckOracle, ...] = (
    C3Oracle(),
    C12Oracle(),
    C17Oracle(),
    C18Oracle(),
    C19Oracle(),
    C20Oracle(),
    C21Oracle(),
    C22Oracle(),
    C23Oracle(),
)
"""One oracle per check whose subjects include table entries or groups."""

NEW_CODES = frozenset(oracle.code for oracle in NEW_ORACLES)
"""The nine checks the new oracles declare."""


def materialise(emit: Emit) -> CorruptState:
    """Every sidecar table of `emit` as a working set, as the engine reads it."""
    return CorruptState(
        tables={
            spec.name: WorkingTable(
                spec=spec,
                data=emit.query_typed(
                    f"SELECT * FROM {quote_identifier(spec.name)}", ()
                ).data,
            )
            for spec in emit.sidecar.tables()
        }
    )


def draft(*acts: DefectAct) -> DefectDraft:
    """One draft carrying `acts`, located at its first act's table."""
    table = acts[0].table
    return DefectDraft(
        defect_class="probe",
        rule="test",
        location=ColumnLocator(kind="column", table=table, column="record_id"),
        acts=acts,
    )


def probe(table: str, row: Mapping[str, object], column: str) -> DefectDraft:
    """One draft whose one act writes `row`'s own `column` value back."""
    value = row[column]
    return draft(
        CellAct(table=table, row=row, column=column, before=value, after=value)
    )


def scope_of(
    emit: Emit,
    state: CorruptState,
    drafts: tuple[DefectDraft, ...],
    before: Mapping[str, pa.Table],
) -> ResolutionScope:
    """The resolution scope of `drafts` over `state` on the emit's one branch."""
    (branch,) = emit.sidecar.branches()
    return ResolutionScope(
        before=before,
        state=state,
        drafts=drafts,
        sidecar=emit.sidecar,
        fork_path=branch.fork_path,
        slice_at=branch.slice_at,
    )


def whole_emit_drafts(state: CorruptState) -> tuple[DefectDraft, ...]:
    """One probe draft per cell of every working-set table."""
    drafts: list[DefectDraft] = []
    for name, working in state.tables.items():
        rows: list[dict[str, object]] = working.data.to_pylist()
        for row in rows:
            drafts.extend(probe(name, row, column) for column in row)
    return tuple(drafts)


def column_probe(table: str, column: str) -> DefectDraft:
    """One draft whose one act retypes `column` to its own type."""
    return draft(
        ColumnAct(
            table=table, change="retype", column_before=column, column_after=column
        )
    )


def whole_emit_column_drafts(state: CorruptState) -> tuple[DefectDraft, ...]:
    """`whole_emit_drafts`, then one column probe per column of every
    working-set table: the whole-emit draft set of a check whose subjects
    include table entries."""
    return whole_emit_drafts(state) + tuple(
        column_probe(name, column.name)
        for name, working in state.tables.items()
        for column in working.spec.columns
    )


def verdicts(
    emit_dir: Path,
    oracles: Sequence[CheckOracle] = ORACLES,
    drafts: Callable[[CorruptState], tuple[DefectDraft, ...]] = whole_emit_drafts,
) -> tuple[frozenset[str], frozenset[str]]:
    """`validate`'s failing checks and `oracles`' declared checks on one emit
    under its whole-emit draft set (`drafts`), each restricted to the
    oracles' codes."""
    codes = frozenset(oracle.code for oracle in oracles)
    with open_emit(emit_dir) as emit:
        failing = frozenset(
            result.check for result in validate(emit).results if not result.passed
        )
        state = materialise(emit)
        try:
            scope = scope_of(emit, state, drafts(state), {})
            declared = frozenset(
                oracle.code for oracle in oracles if oracle.declaring_drafts(scope)
            )
        finally:
            state.close()
    return failing & codes, declared


def drifted_verdicts(
    source: Path,
    output: Path,
    change: Literal["rename", "drop"],
    table: str,
    column: str,
) -> tuple[frozenset[str], frozenset[str]]:
    """One schema drift of the emit at `source` as one draft (`column` of
    `table` renamed to `<column>_v2`, or dropped), the drifted working set
    written to `output` with the base-emit writer: `validate`'s failing
    checks on the output and `NEW_ORACLES`' declared checks, each
    restricted to `NEW_CODES`."""
    with open_emit(source) as emit:
        working = Working(emit)
        try:
            act = (
                working.rename(table, column, f"{column}_v2")
                if change == "rename"
                else working.drop(table, column)
            )
            scope = working.scope(draft(act))
            declared = frozenset(
                oracle.code for oracle in NEW_ORACLES if oracle.declaring_drafts(scope)
            )
            write_base_emit(
                working.state,
                emit.sidecar.raw,
                output,
                marks=(CorruptionMark("test", "test", None),),
                census_branch=None,
            )
        finally:
            working.close()
    with open_emit(output) as written:
        failing = frozenset(
            result.check for result in validate(written).results if not result.passed
        )
    return failing & NEW_CODES, declared


def _matches(row: Mapping[str, object], match: Mapping[str, object]) -> bool:
    """Whether `row` holds every value of `match`."""
    return all(row[key] == value for key, value in match.items())


class Working:
    """An opened emit's working set, with one simulated operation on it."""

    def __init__(self, emit: Emit) -> None:
        self.emit = emit
        self.state = materialise(emit)
        self.start: dict[str, pa.Table] = {}
        self.begin()

    def begin(self) -> None:
        """Mark operation start: the current content is the start state."""
        self.start = {name: w.data for name, w in self.state.tables.items()}

    def close(self) -> None:
        """Close the working connection."""
        self.state.close()

    def _rows(self, table: str) -> list[dict[str, object]]:
        rows: list[dict[str, object]] = self.state.tables[table].data.to_pylist()
        return rows

    def _replace(self, table: str, rows: list[dict[str, object]]) -> None:
        working = self.state.tables[table]
        self.state.tables[table] = WorkingTable(
            spec=working.spec,
            data=pa.Table.from_pylist(rows, schema=working.data.schema),
        )

    def _index(self, rows: list[dict[str, object]], match: Mapping[str, object]) -> int:
        (index,) = (i for i, row in enumerate(rows) if _matches(row, match))
        return index

    def row(self, table: str, match: Mapping[str, object]) -> dict[str, object]:
        """The one current row of `table` matching `match`."""
        rows = self._rows(table)
        return rows[self._index(rows, match)]

    def write(
        self, table: str, match: Mapping[str, object], column: str, value: object
    ) -> CellAct:
        """Write `value` into `column` of the one row matching `match`."""
        rows = self._rows(table)
        index = self._index(rows, match)
        before = rows[index][column]
        rows[index] = {**rows[index], column: value}
        self._replace(table, rows)
        return CellAct(
            table=table, row=rows[index], column=column, before=before, after=value
        )

    def remove(self, table: str, match: Mapping[str, object]) -> RowRemovedAct:
        """Remove the one row of `table` matching `match`."""
        rows = self._rows(table)
        removed = rows.pop(self._index(rows, match))
        self._replace(table, rows)
        return RowRemovedAct(table=table, row=removed)

    def add(
        self,
        table: str,
        row: Mapping[str, object],
        transformed: tuple[str, ...] = (),
    ) -> RowAddedAct:
        """Append `row` to `table`; `transformed` names the columns the add
        changed from its source (empty for an exact copy)."""
        rows = self._rows(table)
        rows.append(dict(row))
        self._replace(table, rows)
        return RowAddedAct(table=table, row=row, transformed=transformed)

    def _drift(
        self, table: str, columns: tuple[ColumnSpec, ...], data: pa.Table
    ) -> None:
        working = self.state.tables[table]
        self.state.tables[table] = WorkingTable(
            spec=replace(working.spec, columns=columns), data=data
        )

    def rename(self, table: str, column: str, name: str) -> ColumnAct:
        """Rename `column` of `table` to `name`, its spec entry kept."""
        working = self.state.tables[table]
        self._drift(
            table,
            tuple(
                replace(c, name=name) if c.name == column else c
                for c in working.spec.columns
            ),
            working.data.rename_columns(
                [name if n == column else n for n in working.data.schema.names]
            ),
        )
        return ColumnAct(
            table=table, change="rename", column_before=column, column_after=name
        )

    def retype(
        self, table: str, column: str, type_name: str, arrow_type: pa.DataType
    ) -> ColumnAct:
        """Cast `column` of `table` to `arrow_type`, its spec entry to
        `type_name`."""
        working = self.state.tables[table]
        data = working.data
        self._drift(
            table,
            tuple(
                replace(c, type=type_name) if c.name == column else c
                for c in working.spec.columns
            ),
            data.set_column(
                data.schema.get_field_index(column),
                column,
                data.column(column).cast(arrow_type),
            ),
        )
        return ColumnAct(
            table=table, change="retype", column_before=column, column_after=column
        )

    def drop(self, table: str, column: str) -> ColumnAct:
        """Drop `column` of `table`, and its spec entry."""
        working = self.state.tables[table]
        self._drift(
            table,
            tuple(c for c in working.spec.columns if c.name != column),
            working.data.drop_columns([column]),
        )
        return ColumnAct(
            table=table, change="drop", column_before=column, column_after=None
        )

    def scope(self, *drafts: DefectDraft) -> ResolutionScope:
        """The resolution scope of `drafts`; every table whose content
        changed since `begin` is a replaced table."""
        before = {
            name: data
            for name, data in self.start.items()
            if self.state.tables[name].data is not data
        }
        return scope_of(self.emit, self.state, drafts, before)

    def declared(self, oracle: CheckOracle, *drafts: DefectDraft) -> frozenset[int]:
        """The indices of `drafts` that `oracle` declares."""
        return oracle.declaring_drafts(self.scope(*drafts))


class StatementCounter:
    """A connection proxy counting executed statements, delegating every
    call to the real connection."""

    def __init__(self, connection: duckdb.DuckDBPyConnection) -> None:
        self._connection = connection
        self.count = 0

    def execute(self, sql: str, parameters: object = None) -> object:
        self.count += 1
        return self._connection.execute(sql, parameters)

    def __getattr__(self, name: str) -> object:
        return getattr(self._connection, name)
