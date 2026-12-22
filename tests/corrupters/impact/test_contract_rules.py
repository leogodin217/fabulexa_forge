"""Decision cases for the contract-rule oracle.

Each case simulates one operation on the spanning fixture (`slice_at` 100)
and resolves its drafts: the result must name exactly the drafts whose acts
participate in a broken rule's subject after the operation, each with exactly
the rules it breaks. The rule's own cases are in `test_interval_rule.py`; the
engine-column contract C12 and C24 read is checked at the end.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from _support.capacity_origin_worlds import write_gated_world

from fabulexa_forge.corrupters.impact.contract_rules import contract_rules_broken
from fabulexa_forge.corrupters.impact.drafts import ContractRule
from fabulexa_forge.reader.conformance import engine_column_contract
from fabulexa_forge.reader.emit import open_emit

from ._working import StatementCounter, Working, draft

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    import duckdb

    from fabulexa_forge.corrupters.impact.drafts import DefectDraft

_HISTORY = "history"
_WARDS = "records__ward"
_B01 = {"record_id": "b01"}


def _broken(
    working: Working, *drafts: DefectDraft
) -> Mapping[int, tuple[ContractRule, ...]]:
    """The contract rules each draft breaks, by its index."""
    return contract_rules_broken(working.scope(*drafts))


def _event(record_id: str, prop: str, sim_time: int) -> dict[str, object]:
    """One patient history row's match."""
    return {"record_id": record_id, "property": prop, "sim_time": sim_time}


# ---------------------------------------------------------------------------
# Several rules, several drafts
# ---------------------------------------------------------------------------


def test_each_draft_names_its_own_rules(working: Working) -> None:
    """A draft breaking the rule beside one that breaks none (a03's discharge
    at 22 moved onto 15 ends its run before the ward hold it took does; b01's
    name rewritten): the breaking draft is named under its own index, the
    other is absent."""
    outlived = draft(
        working.write(_HISTORY, _event("a03", "state__care", 22), "sim_time", 15)
    )
    name = draft(working.write(_WARDS, _B01, "prop__name", "East"))

    assert _broken(working, outlived, name) == {
        0: (ContractRule.INTERVAL_WITHIN_HOLDER,)
    }


def test_no_drafts_issue_no_statement(working: Working) -> None:
    """An operation that injected nothing breaks no rule and issues no
    statement, though an earlier operation left one broken."""
    working.write(_HISTORY, _event("a03", "state__care", 22), "sim_time", 15)
    working.begin()
    counter = StatementCounter(working.state.connection)
    working.state.connection = cast("duckdb.DuckDBPyConnection", counter)

    assert _broken(working) == {}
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
