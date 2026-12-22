"""What `corrupt` declares in `contract_rules`, and of C21 to C24 in `impact`,
against an independent reader.

`_contract_checker` works out each defect's broken checks and rules from the
bundles and the defect's location alone. They must equal the declared ones on
every one-operation golden case, read from its committed output (which
`test_golden_output` holds to a fresh run), and on one-operation runs over
`build_run_intervals`, which break the rules no golden breaks. Those runs also
state their declaration outright, so an error the two readings shared would
still fail.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest
from _support.corrupt_runs import run_corrupt

from fabulexa_forge.corrupters import ContractRule
from fabulexa_forge.reader import open_emit, validate

from ._contract_checker import (
    RULES,
    Bundle,
    broken_subjects,
    checked_rules,
    declared_rules,
    read_bundle,
    read_defects,
    read_golden,
)
from ._golden_cases import GOLDEN_CASES, GoldenCase, build_fixture_emits
from ._intervals import (
    REQUESTS_TABLE,
    RUN_HOLDERS,
    RUN_PATIENTS,
    RUN_SPREAD,
    RUN_WAITERS,
    RunCollection,
    build_run_intervals,
)

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

_C26 = ("C26",)
_CONTRACT_ONLY = ("contract-only",)
_NONE = ("none",)

_ONE_OPERATION = [case for case in GOLDEN_CASES if len(case.operations) == 1]
"""The cases whose every difference from the source is one operation's."""


@dataclass(frozen=True)
class _Run:
    """One operation over the run-interval emit, and what each of its defects
    declares."""

    name: str
    operation: Mapping[str, object]
    impact: tuple[str, ...]
    rules: tuple[str, ...]


def _operation(
    kind: str, target: Mapping[str, object], **rest: object
) -> dict[str, object]:
    """An operation on every unit of `target`."""
    return {"kind": kind, "target": target, "amount": {"rate": 1.0}, **rest}


def _intervals_of(collection: RunCollection, owner: str) -> dict[str, object]:
    """The target of one owner's intervals."""
    return {"table": collection.table, "where": {"record_id": owner}}


def _opened(collection: RunCollection, owner: str) -> dict[str, object]:
    """The owner's interval with its `left_sim_time` nulled."""
    target = {**_intervals_of(collection, owner), "columns": ["left_sim_time"]}
    return _operation("null_cells", target)


def _distorted(collection: RunCollection, owner: str, mode: str) -> dict[str, object]:
    """The owner's intervals distorted in `mode`."""
    return _operation("distort_intervals", _intervals_of(collection, owner), mode=mode)


def _collection_runs(label: str, collection: RunCollection) -> list[_Run]:
    """The runs that act on the intervals of one collection."""
    return [
        _Run(f"{label}-{name}", operation, impact, rules)
        for name, operation, impact, rules in (
            (
                "overlap-across-two-runs",
                _distorted(collection, "two_runs", "overlap"),
                _C26,
                (),
            ),
            (
                "overlap-in-one-run",
                _distorted(collection, "one_run", "overlap"),
                _NONE,
                (),
            ),
            (
                "opened-run-restarted",
                _opened(collection, "restart_first"),
                _C26,
                (),
            ),
            (
                "opened-run-ended",
                _opened(collection, "over_held"),
                _C26,
                (),
            ),
            (
                "opened-holder-ended",
                _opened(collection, "ended_held"),
                _C26,
                (),
            ),
            ("opened-run-going-on", _opened(collection, "steady_after"), _NONE, ()),
            (
                "gap",
                _distorted(collection, "over_held", "gap"),
                _NONE,
                (),
            ),
            (
                "left-before-join",
                _distorted(collection, "over_held", "left_before_join"),
                ("C10",),
                (),
            ),
            (
                "exact-copy",
                _operation("duplicate_rows", _intervals_of(collection, "over_held")),
                ("C20",),
                (),
            ),
        )
    ]


def _event(patient: str, series: str, sim_time: int) -> dict[str, object]:
    """The `history` target of one lifecycle event."""
    return {
        "table": "history",
        "where": {
            "record_id": patient,
            "property": series,
            "sim_time": str(sim_time),
        },
    }


def _status_event(request: str, sim_time: int) -> dict[str, object]:
    """The `history` target of one request's status row."""
    return {
        "table": "history",
        "where": {
            "record_id": request,
            "property": "status",
            "sim_time": str(sim_time),
        },
    }


def _offset(patient: str, sim_time: int, delta: int) -> dict[str, object]:
    """A shift of one state event by exactly `delta`."""
    return _operation(
        "shift_sim_time",
        _event(patient, "state__care", sim_time),
        shift={
            "kind": "offset",
            "distribution": {"shape": "uniform", "low": delta, "high": delta},
        },
    )


_RUNS: tuple[_Run, ...] = (
    *_collection_runs("hold", RUN_HOLDERS),
    *_collection_runs("wait", RUN_WAITERS),
    _Run(
        "run-end-shifted-earlier",
        _offset("over", 30, -5),
        _C26,
        (),
    ),
    _Run(
        "status-shifted-past-the-state",
        _operation(
            "shift_sim_time",
            _status_event("r_met", 30),
            shift={
                "kind": "offset",
                "distribution": {"shape": "uniform", "low": 5, "high": 5},
            },
        ),
        _C26,
        (),
    ),
    _Run(
        "status-rewritten-to-waiting",
        _operation(
            "mutate_cells",
            {**_status_event("r_met", 30), "columns": ["value"]},
            mutation={"kind": "sentinel", "value": "waiting"},
        ),
        ("C6", "C22", "C26"),
        (),
    ),
    _Run(
        "request-mispointed",
        _operation(
            "mispoint_reference",
            {
                "table": REQUESTS_TABLE,
                "columns": ["prop__subject"],
                "where": {"record_id": "r_open"},
            },
        ),
        _C26,
        (),
    ),
    _Run(
        "terminal-event-dropped",
        _operation("drop_events", _event("over", "state__care", 30)),
        ("C6",),
        (),
    ),
    _Run(
        "states-swapped",
        _operation(
            "shift_sim_time", _event("over", "state__care", 30), shift={"kind": "swap"}
        ),
        ("C6", "C26"),
        (),
    ),
    _Run(
        "event-past-slice-at",
        _offset("over", 30, 100),
        ("C6", "C21"),
        (),
    ),
    _Run(
        "acuity-above-its-max",
        _operation(
            "mutate_cells",
            {
                "table": "records__patient",
                "columns": ["prop__acuity"],
                "where": {"record_id": "over"},
            },
            mutation={"kind": "sentinel", "value": 99},
        ),
        ("C24",),
        (),
    ),
    _Run(
        "run-number-nulled",
        _operation(
            "null_cells",
            {
                "table": "records__patient",
                "columns": ["prop__run__care"],
                "where": {"record_id": "over"},
            },
        ),
        ("C6", "C18", "C24"),
        (),
    ),
    _Run(
        "retiring-flag-nulled",
        _operation(
            "null_cells",
            {
                "table": "records__ward",
                "columns": ["prop__capacity__retiring"],
                "where": {"record_id": "over_held"},
            },
        ),
        ("C24",),
        (),
    ),
)
"""Every run whose defects all declare the same."""


@pytest.fixture(scope="module")
def golden_sources(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Bundle]:
    """Each golden fixture's source bundle, read once."""
    emits = build_fixture_emits(tmp_path_factory.mktemp("golden_sources"))
    return {name: read_bundle(path) for name, path in emits.items()}


@pytest.fixture(scope="module")
def run_source(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The run-interval emit."""
    dest = tmp_path_factory.mktemp("run_source")
    build_run_intervals(dest)
    return dest


def _assert_checker_agrees(
    source: Bundle, output: Bundle, defects: list[dict[str, Any]]
) -> None:
    """Each defect declares what the checker finds, and its `impact` agrees:
    a rule is named whenever it is `contract-only`, and none when it is
    `none`."""
    assert declared_rules(defects) == checked_rules(source, output, defects)
    for defect in defects:
        rules = defect.get("contract_rules")
        assert rules != []
        if defect["impact"] == ["contract-only"]:
            assert rules is not None
        if defect["impact"] == ["none"]:
            assert rules is None


def test_checker_names_the_rules_forge_names() -> None:
    """The checker's names are `ContractRule`'s, in its order."""
    assert RULES == tuple(ContractRule)


@pytest.mark.parametrize("case", _ONE_OPERATION, ids=lambda case: case.name)
def test_golden_declares_what_the_checker_finds(
    case: GoldenCase, golden_sources: dict[str, Bundle]
) -> None:
    """A golden case's declared rules are the ones its output shows."""
    _assert_checker_agrees(
        golden_sources[case.fixture],
        read_golden(case.golden_dir),
        read_defects(case.golden_dir),
    )


def test_run_interval_emit_is_clean(run_source: Path) -> None:
    """The emit passes `validate` and breaks no contract rule, the interval
    rule included."""
    with open_emit(run_source) as emit:
        failing = [r.check for r in validate(emit).results if not r.passed]

    assert failing == []
    assert broken_subjects(read_bundle(run_source)) == {}


@pytest.mark.parametrize("run", _RUNS, ids=lambda run: run.name)
def test_run_declares_its_rules(run: _Run, run_source: Path, tmp_path: Path) -> None:
    """Every defect of the run declares the stated impact and rules, and the
    checker finds the same."""
    out = run_corrupt(run_source, [run.operation], tmp_path / "out", seed=1)
    defects = read_defects(out)

    assert {
        (tuple(d["impact"]), tuple(d.get("contract_rules", ()))) for d in defects
    } == {(run.impact, run.rules)}
    _assert_checker_agrees(read_bundle(run_source), read_bundle(out), defects)


@pytest.mark.parametrize(
    "collection",
    [pytest.param(RUN_HOLDERS, id="hold"), pytest.param(RUN_WAITERS, id="wait")],
)
def test_mispointed_member_declares_by_its_new_holder(
    collection: RunCollection, run_source: Path, tmp_path: Path
) -> None:
    """Intervals over [35, 60) moved from `steady` onto every other patient:
    broken under one whose run ended by 60 (`over`, `ten` and `dropped`
    before the interval began) or whose record did, and not under `never`, in
    no run at 35, or `unread`, whose run ends at 60."""
    operation = _operation(
        "mispoint_reference",
        {
            "table": collection.table,
            "columns": [collection.member_id],
            "where": {"record_id": list(RUN_SPREAD)},
        },
    )

    out = run_corrupt(run_source, [operation], tmp_path / "out", seed=1)

    output, defects = read_bundle(out), read_defects(out)
    table = output.tables[collection.table]
    declared: dict[str, set[tuple[str, ...]]] = defaultdict(set)
    for defect in defects:
        (row,) = table.located(defect["location"])
        declared[row[collection.member_id]].add(tuple(defect["impact"]))
    broken, kept = {_C26}, {_NONE}
    assert declared == {
        "restart": broken,
        "over": broken,
        "ten": broken,
        "dropped": broken,
        "ended": broken,
        "never": kept,
        "unread": kept,
    }
    assert declared.keys() == set(RUN_PATIENTS) - {"steady"}
    _assert_checker_agrees(read_bundle(run_source), output, defects)


def test_every_rule_is_declared_beside_a_check() -> None:
    """Over the goldens and the runs above, each rule appears in a defect
    that also breaks a conformance check."""
    declarations = [
        (tuple(defect["impact"]), tuple(defect.get("contract_rules", ())))
        for case in _ONE_OPERATION
        for defect in read_defects(case.golden_dir)
    ] + [(run.impact, run.rules) for run in _RUNS]
    beside = {
        rule
        for impact, rules in declarations
        for rule in rules
        if impact != _CONTRACT_ONLY
    }

    assert beside == set(ContractRule)
