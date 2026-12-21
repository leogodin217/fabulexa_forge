"""Decision cases for the contract-rule oracle: the rules over series,
records and cells.

Each case simulates one operation and resolves its drafts: the result must
name exactly the drafts whose acts participate in a broken rule's subject
after the operation, each with exactly the rules it breaks. Each rule has a
breaking and a non-breaking draft; each rule family also has a case built so
an over-declaring oracle fails it (another subject of the family already
broken by an earlier operation, this operation's act landing elsewhere). The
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
_A03 = {"record_id": "a03"}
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
# History series
# ---------------------------------------------------------------------------


def test_tied_sim_time_breaks(working: Working) -> None:
    """a03's discharge at 22 moved onto 15 ties, and ends its run before the
    ward hold it took (15 to 22) does; a04's at 25 moved to 26 breaks
    nothing."""
    tied = draft(
        working.write(_HISTORY, _event("a03", "state__care", 22), "sim_time", 15)
    )
    moved = draft(
        working.write(_HISTORY, _event("a04", "state__care", 25), "sim_time", 26)
    )

    assert _broken(working, tied, moved) == {
        0: (ContractRule.HISTORY_TIME_INCREASES, ContractRule.INTERVAL_WITHIN_HOLDER)
    }


def test_repeated_value_breaks(working: Working) -> None:
    """a03's state at 15 written to `waiting` repeats its predecessor's;
    a04's at 25 written to `admitted` does not."""
    repeated = draft(
        working.write(_HISTORY, _event("a03", "state__care", 15), "value", "waiting")
    )
    changed = draft(
        working.write(_HISTORY, _event("a04", "state__care", 25), "value", "admitted")
    )

    assert _broken(working, repeated, changed) == {
        0: (ContractRule.HISTORY_VALUE_CHANGES,)
    }


def test_sim_time_past_slice_at_breaks(working: Working) -> None:
    """a03's state at 30 moved to 150 lies past slice_at; a04's at 25
    moved onto slice_at itself does not."""
    past = draft(
        working.write(_HISTORY, _event("a03", "state__care", 30), "sim_time", 150)
    )
    at = draft(
        working.write(_HISTORY, _event("a04", "state__care", 25), "sim_time", 100)
    )

    assert _broken(working, past, at) == {0: (ContractRule.HISTORY_WITHIN_SLICE,)}


def test_series_touch_off_the_broken_series_is_not_broken(working: Working) -> None:
    """An earlier operation tied a02's state series; a probe of a03's run
    series and a write to a02's records state cell (a records act, which
    reaches no series rule) are not returned."""
    working.write(_HISTORY, _event("a02", "state__care", 15), "sim_time", 5)
    working.begin()
    other = probe(
        _HISTORY, working.row(_HISTORY, _event("a03", "run__care", 30)), "value"
    )
    records = draft(working.write(_PATIENTS, _A02, "prop__state__care", "waiting"))

    assert _broken(working, other, records) == {}


def test_no_history_table_returns_no_series_draft(working: Working) -> None:
    """A working set carrying no `history` table (an engine-invariant edge)
    reads no series: a02's tracked state written returns nothing, and the
    other rule families still resolve (a02's required run nulled breaks
    its declaration and its engine contract)."""
    del working.state.tables[_HISTORY]
    working.begin()
    state = draft(working.write(_PATIENTS, _A02, "prop__state__care", "waiting"))
    required = draft(working.write(_PATIENTS, _A02, "prop__run__care", None))

    assert _broken(working, state, required) == {
        1: (ContractRule.DECLARED_VALUE_HOLDS, ContractRule.ENGINE_COLUMN_HOLDS_TYPE)
    }


# ---------------------------------------------------------------------------
# Records identities and index sequences
# ---------------------------------------------------------------------------


def test_identity_on_two_rows_breaks(working: Working) -> None:
    """b02 re-keyed as b01 (its index kept; it owns no membership row)
    duplicates b01's identity; ward b03 appended at the next index and
    creation time does not."""
    b02 = working.row(_WARDS, {"record_id": "b02"})
    rekeyed = draft(working.write(_WARDS, {"record_id": "b02"}, "record_id", "b01"))
    appended = draft(
        working.add(
            _WARDS,
            {**b02, "record_id": "b03", "record_index": 2, "presentation_id": "W003"},
            transformed=("record_id", "record_index", "presentation_id"),
        )
    )

    assert _broken(working, rekeyed, appended) == {
        0: (ContractRule.ONE_ROW_PER_RECORD,)
    }


def test_index_gap_breaks(working: Working) -> None:
    """b01's index written to 5 leaves the ward sequence 1, 5; a04 created
    later keeps the patient sequence in creation order."""
    gap = draft(working.write(_WARDS, _B01, "record_index", 5))
    later = draft(working.write(_PATIENTS, _A04, "created_sim_time", 25))

    assert _broken(working, gap, later) == {0: (ContractRule.RECORD_INDEX_DENSE,)}


def test_creation_order_reversed_breaks(working: Working) -> None:
    """a03 created at 1, before a02 (index 1, created 5), breaks the
    order."""
    reversed_order = draft(working.write(_PATIENTS, _A03, "created_sim_time", 1))

    assert _broken(working, reversed_order) == {0: (ContractRule.RECORD_INDEX_DENSE,)}


def test_records_touch_off_the_broken_sequence_is_not_broken(
    working: Working,
) -> None:
    """An earlier operation left a gap in the ward sequence; a04 created
    later and b01's name written touch nothing the identity and index
    rules read there."""
    working.write(_WARDS, _B01, "record_index", 5)
    working.begin()
    later = draft(working.write(_PATIENTS, _A04, "created_sim_time", 25))
    name = draft(working.write(_WARDS, _B01, "prop__name", "East"))

    assert _broken(working, later, name) == {}


def test_records_touch_off_the_broken_identity_is_not_broken(
    working: Working,
) -> None:
    """An earlier operation copied b01 at the next index (its identity on
    two rows); re-keying b02 as b05 in the same table touches identities
    that each hold one row, and no index."""
    working.add(_WARDS, {**working.row(_WARDS, _B01), "record_index": 2})
    working.begin()
    rekeyed = draft(working.write(_WARDS, {"record_id": "b02"}, "record_id", "b05"))

    assert _broken(working, rekeyed) == {}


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
    """Two drafts breaking different rules around one that breaks none: each
    breaking draft is named under its own index with its own rule, the other
    is absent."""
    repeated = draft(
        working.write(_HISTORY, _event("a03", "state__care", 15), "value", "waiting")
    )
    name = draft(working.write(_WARDS, _B01, "prop__name", "East"))
    gap = draft(working.write(_WARDS, _B01, "record_index", 5))

    assert _broken(working, repeated, name, gap) == {
        0: (ContractRule.HISTORY_VALUE_CHANGES,),
        2: (ContractRule.RECORD_INDEX_DENSE,),
    }


def test_one_draft_names_its_rules_in_rule_order(working: Working) -> None:
    """One draft whose acts break four rules, the last of them first, names
    each once in ContractRule order."""
    several = draft(
        working.write(_WARDS, _B01, "prop__capacity__retiring", None),
        working.write(_WARDS, {"record_id": "b02"}, "prop__capacity__retiring", None),
        working.write(_WARDS, _B01, "record_index", 5),
        working.write(_HISTORY, _event("a03", "state__care", 30), "sim_time", 150),
    )

    assert _broken(working, several) == {
        0: (
            ContractRule.HISTORY_WITHIN_SLICE,
            ContractRule.RECORD_INDEX_DENSE,
            ContractRule.DECLARED_VALUE_HOLDS,
            ContractRule.ENGINE_COLUMN_HOLDS_TYPE,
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
