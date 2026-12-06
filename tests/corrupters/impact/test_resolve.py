"""The impact resolver: CHECK_ORACLES and resolve_impacts.

Each case simulates one operation on the spanning fixture and resolves its
drafts: a draft some oracle returns declares those checks sorted by number;
a draft no oracle returns declares `contract-only` when a contract rule
breaks, else `none`; every oracle runs once per operation, its statements
independent of the number of drafts.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast, get_args

from fabulexa_forge.corrupters.impact import resolve
from fabulexa_forge.corrupters.impact.drafts import CheckCode
from fabulexa_forge.corrupters.impact.resolve import CHECK_ORACLES, resolve_impacts

from ._working import StatementCounter, Working, draft, probe

if TYPE_CHECKING:
    import duckdb
    import pytest

    from fabulexa_forge.corrupters.impact.drafts import (
        CheckOracle,
        DefectDraft,
        ResolutionScope,
    )

_HISTORY = "history"
_PATIENTS = "records__patient"
_A02 = {"record_id": "a02"}
_A03 = {"record_id": "a03"}


def _impacts(working: Working, *drafts: DefectDraft) -> list[tuple[str, ...]]:
    """Each draft's resolved impact, in draft order."""
    return [record.impact for record in resolve_impacts(working.scope(*drafts))]


def _repeated_value(working: Working) -> DefectDraft:
    """a03's state at 15 written to its predecessor's value: R2 breaks, no
    check fires."""
    match = {"record_id": "a03", "property": "state__care", "sim_time": 15}
    return draft(working.write(_HISTORY, match, "value", "waiting"))


class _CountingOracle:
    """An oracle proxy counting `declaring_drafts` calls."""

    def __init__(self, oracle: CheckOracle) -> None:
        self.code = oracle.code
        self._oracle = oracle
        self.calls = 0

    def declaring_drafts(self, scope: ResolutionScope) -> frozenset[int]:
        self.calls += 1
        return self._oracle.declaring_drafts(scope)


# ---------------------------------------------------------------------------
# CHECK_ORACLES
# ---------------------------------------------------------------------------


def test_check_oracles_are_one_per_check_code_in_number_order() -> None:
    """One oracle per CheckCode, in check-number order."""
    codes = [oracle.code for oracle in CHECK_ORACLES]
    assert codes == list(get_args(CheckCode))
    assert codes == sorted(codes, key=lambda code: int(code[1:]))


# ---------------------------------------------------------------------------
# Codes and sentinels
# ---------------------------------------------------------------------------


def test_codes_are_sorted_by_number(working: Working) -> None:
    """Patient a02 deleted orphans its history (C6) and memberships (C10)
    and strands references to it (C17, C18): declared in check-number order,
    not text order."""
    deleted = draft(working.remove(_PATIENTS, _A02))

    assert _impacts(working, deleted) == [("C6", "C10", "C17", "C18")]


def test_contract_rule_alone_declares_contract_only(working: Working) -> None:
    """A history value repeating its predecessor breaks R2 and no check:
    `contract-only`."""
    assert _impacts(working, _repeated_value(working)) == [("contract-only",)]


def test_nothing_broken_declares_none(working: Working) -> None:
    """a03's records state written back to its own value breaks nothing:
    `none`."""
    unchanged = probe(_PATIENTS, working.row(_PATIENTS, _A03), "prop__state__care")

    assert _impacts(working, unchanged) == [("none",)]


def test_one_record_per_draft_in_draft_order(working: Working) -> None:
    """A probe, a repeated history value and a deleted patient resolve to
    one record each, in draft order, each carrying its draft's class, rule
    and locator."""
    drafts = (
        probe(_PATIENTS, working.row(_PATIENTS, _A03), "prop__state__care"),
        _repeated_value(working),
        draft(working.remove(_PATIENTS, _A02)),
    )

    records = resolve_impacts(working.scope(*drafts))

    assert [record.impact for record in records] == [
        ("none",),
        ("contract-only",),
        ("C6", "C10", "C17", "C18"),
    ]
    assert [
        (record.defect_class, record.rule, record.location) for record in records
    ] == [(d.defect_class, d.rule, d.location) for d in drafts]


# ---------------------------------------------------------------------------
# One statement set per oracle per operation
# ---------------------------------------------------------------------------


def test_each_oracle_runs_once_per_operation(
    working: Working, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three drafts resolve with one `declaring_drafts` call per oracle."""
    counting = tuple(_CountingOracle(oracle) for oracle in CHECK_ORACLES)
    monkeypatch.setattr(resolve, "CHECK_ORACLES", counting)
    a02 = working.row(_PATIENTS, _A02)
    drafts = tuple(
        probe(_PATIENTS, a02, column)
        for column in ("prop__state__care", "prop__run__care", "prop__ward")
    )

    resolve_impacts(working.scope(*drafts))

    assert [oracle.calls for oracle in counting] == [1] * len(CHECK_ORACLES)


def test_statement_count_does_not_grow_with_drafts(working: Working) -> None:
    """Resolving one probe of a records column and resolving three probes of
    the same column on three records issue the same number of statements."""
    counter = StatementCounter(working.state.connection)
    working.state.connection = cast("duckdb.DuckDBPyConnection", counter)
    one, *others = (
        probe(
            _PATIENTS, working.row(_PATIENTS, {"record_id": rid}), "prop__state__care"
        )
        for rid in ("a02", "a03", "a04")
    )
    three = (one, *others)

    resolve_impacts(working.scope(one))
    single = counter.count
    resolve_impacts(working.scope(*three))

    assert single > 0
    assert counter.count - single == single
