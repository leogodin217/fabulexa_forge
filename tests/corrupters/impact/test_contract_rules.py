"""Decision cases for the contract-rule oracle: the rules over cells.

Each case simulates one operation and resolves its drafts: the result must
name exactly the drafts whose acts participate in a broken rule's subject
after the operation, each with exactly the rules it breaks. Each rule has a
breaking and a non-breaking draft, and a case built so an over-declaring
oracle fails it (another cell already broken by an earlier operation, this
operation's act landing elsewhere). The
cases run on the spanning fixture (`slice_at` 100) except the declared
bounds, which the spanning fixture declares on no column: they run on a
one-record-type emit whose `score` declares `min` 0 and `max` 10.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pyarrow as pa
import pytest
from _support.capacity_origin_worlds import write_gated_world
from _support.emit_rows import structural_row
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column, write_emit

from fabulexa_forge.corrupters.impact.contract_rules import contract_rules_broken
from fabulexa_forge.corrupters.impact.drafts import ContractRule
from fabulexa_forge.reader.conformance import engine_column_contract
from fabulexa_forge.reader.emit import open_emit

from ._working import StatementCounter, Working, draft, probe

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping
    from pathlib import Path

    import duckdb

    from fabulexa_forge.corrupters.impact.drafts import DefectDraft

_HISTORY = "history"
_PATIENTS = "records__patient"
_WARDS = "records__ward"
_A02 = {"record_id": "a02"}
_A04 = {"record_id": "a04"}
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
# Declared values and never-NULL engine cells
# ---------------------------------------------------------------------------


def test_required_cell_nulled_breaks(working: Working) -> None:
    """a02's run, required and never-NULL by the engine's contract, nulled
    breaks both rules; its entered (neither) nulled breaks none."""
    required = draft(working.write(_PATIENTS, _A02, "prop__run__care", None))
    optional = draft(working.write(_PATIENTS, _A02, "prop__entered__care", None))

    assert _broken(working, required, optional) == {
        0: (ContractRule.DECLARED_VALUE_HOLDS, ContractRule.ENGINE_COLUMN_HOLDS_TYPE)
    }


def _score_type() -> TypeDecl:
    return TypeDecl(
        name="item",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__score",
                "BIGINT",
                history_tracked=False,
                temporal_class="constant",
                min=0,
                max=10,
            ),
        ),
    )


@pytest.fixture
def bounded(tmp_path: Path) -> Iterator[Working]:
    """Three `item` records, each `score` 5 within its declared [0, 10]."""
    write_emit(
        tmp_path,
        types=(_score_type(),),
        rows={
            "records__item": [
                {**structural_row(rid, n, 0, 0, "listed", None), "prop__score": 5}
                for n, rid in enumerate(("i0", "i1", "i2"))
            ]
        },
    )
    with open_emit(tmp_path) as emit:
        opened = Working(emit)
        try:
            yield opened
        finally:
            opened.close()


def test_value_outside_its_bounds_breaks(bounded: Working) -> None:
    """A score above `max` and one below `min` break; one at `max` does
    not."""
    above = draft(
        bounded.write("records__item", {"record_id": "i0"}, "prop__score", 11)
    )
    below = draft(
        bounded.write("records__item", {"record_id": "i1"}, "prop__score", -1)
    )
    at_max = draft(
        bounded.write("records__item", {"record_id": "i2"}, "prop__score", 10)
    )

    assert _broken(bounded, above, below, at_max) == {
        0: (ContractRule.DECLARED_VALUE_HOLDS,),
        1: (ContractRule.DECLARED_VALUE_HOLDS,),
    }


def test_never_null_engine_cell_nulled_breaks(working: Working) -> None:
    """b01's never-NULL, `required` retiring flag nulled breaks both
    rules on it; a04's parent link, which an engine writes NULL on other
    origins, breaks neither."""
    retiring = draft(working.write(_WARDS, _B01, "prop__capacity__retiring", None))
    link = draft(working.write(_PATIENTS, _A04, "prop__mother", None))

    assert _broken(working, retiring, link) == {
        0: (
            ContractRule.DECLARED_VALUE_HOLDS,
            ContractRule.ENGINE_COLUMN_HOLDS_TYPE,
        )
    }


def test_cell_touch_off_the_broken_cell_is_not_broken(working: Working) -> None:
    """An earlier operation nulled a02's run; this operation's writes to
    a02's ward and to b02's retiring flag (back to itself) are not
    returned."""
    working.write(_PATIENTS, _A02, "prop__run__care", None)
    working.begin()
    ward = draft(working.write(_PATIENTS, _A02, "prop__ward", "b02"))
    retiring = probe(
        _WARDS, working.row(_WARDS, {"record_id": "b02"}), "prop__capacity__retiring"
    )

    assert _broken(working, ward, retiring) == {}


def test_engine_column_drifted_with_its_values_is_not_broken(
    working: Working,
) -> None:
    """Retyping, dropping or renaming an engine column empties no cell of it:
    its type and its presence are C12's."""
    retyped = draft(
        working.retype(_WARDS, "prop__capacity__units", "VARCHAR", pa.string())
    )
    dropped = draft(working.drop(_WARDS, "prop__capacity__queue"))
    renamed = draft(
        working.rename(_WARDS, "prop__capacity__allocated", "prop__capacity__held")
    )

    assert _broken(working, retyped, dropped, renamed) == {}


# ---------------------------------------------------------------------------
# Several rules, several drafts
# ---------------------------------------------------------------------------


def test_each_draft_names_its_own_rules(working: Working) -> None:
    """Two drafts breaking different rules around one that breaks none (a03's
    discharge at 22 moved onto 15 ends its run before the ward hold it took
    does): each breaking draft is named under its own index with its own
    rules, the other is absent."""
    outlived = draft(
        working.write(_HISTORY, _event("a03", "state__care", 22), "sim_time", 15)
    )
    name = draft(working.write(_WARDS, _B01, "prop__name", "East"))
    nulled = draft(working.write(_WARDS, _B01, "prop__capacity__retiring", None))

    assert _broken(working, outlived, name, nulled) == {
        0: (ContractRule.INTERVAL_WITHIN_HOLDER,),
        2: (ContractRule.DECLARED_VALUE_HOLDS, ContractRule.ENGINE_COLUMN_HOLDS_TYPE),
    }


def test_one_draft_names_its_rules_in_rule_order(working: Working) -> None:
    """One draft whose acts break three rules, the last of them first, names
    each once in ContractRule order."""
    several = draft(
        working.write(_HISTORY, _event("a03", "state__care", 22), "sim_time", 15),
        working.write(_WARDS, _B01, "prop__capacity__retiring", None),
        working.write(_WARDS, {"record_id": "b02"}, "prop__capacity__retiring", None),
    )

    assert _broken(working, several) == {
        0: (
            ContractRule.DECLARED_VALUE_HOLDS,
            ContractRule.ENGINE_COLUMN_HOLDS_TYPE,
            ContractRule.INTERVAL_WITHIN_HOLDER,
        )
    }


def test_no_drafts_issue_no_statement(working: Working) -> None:
    """An operation that injected nothing breaks no rule and issues no
    statement, though an earlier operation left one broken."""
    working.write(_WARDS, _B01, "prop__capacity__retiring", None)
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
