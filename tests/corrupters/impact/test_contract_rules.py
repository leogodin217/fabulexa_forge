"""The contract-rule oracle, and the engine-column contract C12 and C24 read.

Every rule the oracle read is a check now (the interval rule is C26's), so it
names none: a draft that outlives its run on the spanning fixture
(`slice_at` 100) breaks no rule and issues no statement.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from _support.capacity_origin_worlds import write_gated_world

from fabulexa_forge.corrupters.impact.contract_rules import contract_rules_broken
from fabulexa_forge.reader.conformance import engine_column_contract
from fabulexa_forge.reader.emit import open_emit

from ._working import StatementCounter, Working, draft

if TYPE_CHECKING:
    from pathlib import Path

    import duckdb

_HISTORY = "history"


def test_no_rule_is_left(working: Working) -> None:
    """a03's discharge at 22 moved onto 15 ends its run before the ward hold
    it took does: C26's case, no rule's, and no statement is issued."""
    outlived = draft(
        working.write(
            _HISTORY,
            {"record_id": "a03", "property": "state__care", "sim_time": 22},
            "sim_time",
            15,
        )
    )
    counter = StatementCounter(working.state.connection)
    working.state.connection = cast("duckdb.DuckDBPyConnection", counter)

    assert contract_rules_broken(working.scope(outlived)) == {}
    assert counter.count == 0


# ---------------------------------------------------------------------------
# The engine-column contract
# ---------------------------------------------------------------------------


def test_gated_open_column_is_a_never_null_boolean(tmp_path: Path) -> None:
    """A gated type's `prop__capacity__open` is a BOOLEAN whose emitted values
    are never NULL (§ Engine-written columns)."""
    write_gated_world(tmp_path)
    with open_emit(tmp_path) as emit:
        column = emit.sidecar.column("records__server", "prop__capacity__open")
        assert engine_column_contract(column) == ("BOOLEAN", True)
