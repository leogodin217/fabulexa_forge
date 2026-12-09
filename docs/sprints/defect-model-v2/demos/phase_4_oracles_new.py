#!/usr/bin/env python
"""
Demo: the impact oracles for the new checks (C3, C12, C17, C18, C19, C20)
agree with `validate`, issue a fixed statement set whatever the draft count,
and the contract-rule oracle returns exactly the candidates that break R1 to R8.

Part 1 builds the conformance spanning fixture and each of its named variants
that fails C17, C18, C19 or C20, and drives the six oracles with a whole-emit
draft set: one draft per cell writing its own value, plus one per column
retyping it to its own type (a table entry is a subject of C3, C12 and C18).
It prints, per variant and check, `validate`'s verdict, the oracles' verdict
and whether they agree; every other new check is cross-checked silently. A
variant whose defect edits the sidecar alone is out of every oracle's domain.

Part 2 applies the corrupter's schema drifts to copies of the spanning
fixtures (no conformance variant drifts a column the corrupter's way): the
four engine-written drifts on the dimensional fixture and the rename and drop
of `prop__serves` on the conformance fixture. Each drift's one column act is
one draft; the drifted working set is written with the base-emit writer and
validated, and the six oracles' verdicts are compared with `validate`'s.

Part 3 prints each oracle's statement count, and `contract_rule_drafts`', at
1 and at 1,000 drafts (each draft writing every cell of every table back
unchanged, so both reach every subject), then at one draft whose act reaches
no read set.

Part 4 builds one spanning copy per contract rule and resolves two candidate
drafts on it: one whose act breaks the rule, one whose act breaks none. It
prints the rule, each draft, and whether `contract_rule_drafts` returned it.

Exits 0 when every verdict agrees, every count is equal at 1 and 1,000
drafts and zero for the unreached draft, and every rule returns exactly its
breaking draft.

Sprint: defect-model-v2
Phase: 4

Run from the worktree root:
    uv run python docs/sprints/defect-model-v2/demos/phase_4_oracles_new.py
"""

from __future__ import annotations

import sys
import tempfile
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

import pyarrow as pa

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.spanning import write_spanning  # noqa: E402
from corrupters.impact._working import (  # noqa: E402
    NEW_CODES,
    NEW_ORACLES,
    StatementCounter,
    Working,
    draft,
    drifted_verdicts,
    materialise,
    probe,
    scope_of,
    verdicts,
    whole_emit_column_drafts,
    whole_emit_drafts,
)
from reader._fixtures_build import (  # noqa: E402
    build_spanning,
    build_spanning_variant,
)
from reader._spanning_variants import SPANNING_VARIANTS  # noqa: E402

from fabulexa_forge.corrupters.impact.contract_rules import (  # noqa: E402
    contract_rule_drafts,
)
from fabulexa_forge.corrupters.impact.drafts import DefectDraft  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Callable

    import duckdb

    from fabulexa_forge.corrupters.impact.drafts import ResolutionScope
    from fabulexa_forge.corrupters.state import CorruptState

SCALE = 1000


def _order(code: str) -> int:
    return int(code[1:])


def part_one(root: Path) -> bool:
    """The differential table over the conformance variants; True when every
    in-domain verdict agrees."""
    cases: list[tuple[str, Callable[[Path], None], frozenset[str], bool]] = [
        ("spanning (passing)", build_spanning, frozenset(), True)
    ]
    for variant in SPANNING_VARIANTS:
        shown = variant.fails & NEW_CODES - {"C3", "C12"}
        if shown:
            cases.append(
                (
                    variant.defect.name,
                    partial(build_spanning_variant, variant=variant),
                    shown,
                    variant.defect.database is not None,
                )
            )
    print(f"{'variant':44} {'check':5} {'validate':8} {'oracle':8} equal")
    agreed = True
    cross_checked = 0
    for name, build, shown, in_domain in cases:
        dest = root / name.split(" ")[0]
        dest.mkdir()
        build(dest)
        failing, declared = verdicts(dest, NEW_ORACLES, whole_emit_column_drafts)
        for code in sorted(shown or NEW_CODES, key=_order):
            validate_says = "fail" if code in failing else "pass"
            if not in_domain:
                print(f"{name:44} {code:5} {validate_says:8} {'-':8} sidecar-only")
                continue
            oracle_says = "fail" if code in declared else "pass"
            equal = validate_says == oracle_says
            agreed &= equal
            print(f"{name:44} {code:5} {validate_says:8} {oracle_says:8} {equal}")
        if in_domain:
            for code in NEW_CODES - shown - failing:
                cross_checked += 1
                if code in declared:
                    agreed = False
                    print(f"{name:44} {code:5} pass     fail     False (cross-check)")
    print(f"cross-checked {cross_checked} passing (case, check) pairs")
    return agreed


DRIFTS: tuple[
    tuple[str, Callable[[Path], None], Literal["rename", "drop"], str, str], ...
] = (
    (
        "dimensional",
        partial(write_spanning, defect=None),
        "rename",
        "records__customer",
        "prop__state__loyalty",
    ),
    (
        "dimensional",
        partial(write_spanning, defect=None),
        "drop",
        "records__order",
        "prop__run__fulfilment",
    ),
    (
        "dimensional",
        partial(write_spanning, defect=None),
        "drop",
        "records__courier",
        "prop__capacity__units",
    ),
    (
        "dimensional",
        partial(write_spanning, defect=None),
        "rename",
        "records__depot",
        "prop__booking__horizon",
    ),
    ("conformance", build_spanning, "rename", "records__engine__queue", "prop__serves"),
    ("conformance", build_spanning, "drop", "records__engine__queue", "prop__serves"),
)
"""Decision 10's drifts: (fixture, builder, change, table, column)."""


def part_two(root: Path) -> bool:
    """The drifted copies; True when the six oracles' verdicts equal
    `validate`'s on every written output."""
    print(f"\n{'drift':58} {'validate':16} {'oracles':16} equal")
    agreed = True
    for number, (fixture, build, change, table, column) in enumerate(DRIFTS):
        source, output = root / f"drift{number}", root / f"drift{number}-out"
        source.mkdir()
        build(source)
        failing, declared = drifted_verdicts(source, output, change, table, column)
        equal = failing == declared
        agreed &= equal
        label = f"{fixture} {change} {table}.{column}"
        shown = (",".join(sorted(codes, key=_order)) for codes in (failing, declared))
        print(f"{label:58} {next(shown):16} {next(shown):16} {equal}")
    return agreed


def whole_draft(state: CorruptState) -> DefectDraft:
    """One draft writing every cell of every table back unchanged."""
    return draft(*(act for d in whole_emit_drafts(state) for act in d.acts))


def _count(
    run: Callable[[ResolutionScope], object],
    scope: ResolutionScope,
    recorder: StatementCounter,
) -> int:
    """The statements `run` issues resolving `scope`."""
    recorder.count = 0
    run(scope)
    return recorder.count


def _all_candidates(scope: ResolutionScope) -> frozenset[int]:
    """Every draft of `scope` resolved by the contract-rule oracle."""
    return contract_rule_drafts(scope, frozenset(range(len(scope.drafts))))


def part_three(root: Path) -> bool:
    """The statement counts; True when 1 and 1,000 drafts match per oracle
    and the unreached draft issues none."""
    dest = root / "scale"
    dest.mkdir()
    build_spanning(dest)
    fixed = True
    with open_emit(dest) as emit:
        state = materialise(emit)
        recorder = StatementCounter(state.connection)
        state.connection = cast("duckdb.DuckDBPyConnection", recorder)
        try:
            drafts = (whole_draft(state),) * SCALE
            one = scope_of(emit, state, drafts[:1], {})
            many = scope_of(emit, state, drafts, {})
            ward: dict[str, object] = state.tables["records__ward"].data.to_pylist()[0]
            unreached = scope_of(
                emit, state, (probe("records__ward", ward, "prop__name"),), {}
            )
            runs: list[tuple[str, Callable[[ResolutionScope], object]]] = [
                (oracle.code, oracle.declaring_drafts) for oracle in NEW_ORACLES
            ]
            runs.append(("R1-R8", _all_candidates))
            print(f"\n{'oracle':6} {'1 draft':>8} {SCALE:>6} drafts {'unreached':>10}")
            for code, run in runs:
                at_one = _count(run, one, recorder)
                at_many = _count(run, many, recorder)
                at_none = _count(run, unreached, recorder)
                fixed &= at_one == at_many and at_none == 0
                print(f"{code:6} {at_one:>8} {at_many:>13} {at_none:>10}")
        finally:
            state.close()
    return fixed


def _series_rows(working: Working) -> tuple[dict[str, object], dict[str, object]]:
    """The last two rows of the first `history` series with at least two."""
    rows: list[dict[str, object]] = working.state.tables["history"].data.to_pylist()
    by_series: dict[tuple[object, ...], list[dict[str, object]]] = {}
    for row in rows:
        by_series.setdefault(
            (row["kind"], row["record_id"], row["property"]), []
        ).append(row)
    series = next(r for r in by_series.values() if len(r) >= 2)
    series.sort(key=lambda r: cast("int", r["sim_time"]))
    return series[-2], series[-1]


def _key(row: dict[str, object]) -> dict[str, object]:
    """A history row's match keys."""
    return {k: row[k] for k in ("kind", "record_id", "property", "sim_time")}


def _other_history(working: Working, avoid: dict[str, object]) -> DefectDraft:
    """A probe of a history row outside `avoid`'s series."""
    rows: list[dict[str, object]] = working.state.tables["history"].data.to_pylist()
    row = next(
        r
        for r in rows
        if (r["kind"], r["record_id"], r["property"])
        != (avoid["kind"], avoid["record_id"], avoid["property"])
    )
    return probe("history", row, "value")


def _record(working: Working, table: str, index: int) -> dict[str, object]:
    """The one row of `table` at `record_index` `index`."""
    return working.row(table, {"record_index": index})


def r1(working: Working) -> tuple[DefectDraft, DefectDraft]:
    """R1: a series' last sim_time onto its predecessor's; another series probed."""
    earlier, later = _series_rows(working)
    breaking = draft(
        working.write("history", _key(later), "sim_time", earlier["sim_time"])
    )
    return breaking, _other_history(working, later)


def r2(working: Working) -> tuple[DefectDraft, DefectDraft]:
    """R2: a series' last value onto its predecessor's; another series probed."""
    earlier, later = _series_rows(working)
    breaking = draft(working.write("history", _key(later), "value", earlier["value"]))
    return breaking, _other_history(working, later)


def r3(working: Working) -> tuple[DefectDraft, DefectDraft]:
    """R3: a series' last sim_time past slice_at; another series probed."""
    (branch,) = working.emit.sidecar.branches()
    _, later = _series_rows(working)
    breaking = draft(
        working.write("history", _key(later), "sim_time", branch.slice_at + 1)
    )
    return breaking, _other_history(working, later)


def r4(working: Working) -> tuple[DefectDraft, DefectDraft]:
    """R4: a ward row copied; another ward's name probed."""
    ward = _record(working, "records__ward", 0)
    breaking = draft(working.add("records__ward", ward))
    return breaking, probe(
        "records__ward", _record(working, "records__ward", 1), "prop__name"
    )


def r5(working: Working) -> tuple[DefectDraft, DefectDraft]:
    """R5: ward index 0 rewritten to 5; a patient's index probed."""
    breaking = draft(
        working.write("records__ward", {"record_index": 0}, "record_index", 5)
    )
    patient = _record(working, "records__patient", 0)
    return breaking, probe("records__patient", patient, "record_index")


def r6(working: Working) -> tuple[DefectDraft, DefectDraft]:
    """R6: a required run nulled; another patient's run probed."""
    breaking = draft(
        working.write("records__patient", {"record_index": 0}, "prop__run__care", None)
    )
    patient = _record(working, "records__patient", 1)
    return breaking, probe("records__patient", patient, "prop__run__care")


def r7(working: Working) -> tuple[DefectDraft, DefectDraft]:
    """R7: a roles row's owner deleted; the decision (owning none) deleted."""
    owner = working.state.tables["membership__patient__roles__bound"].data.to_pylist()[
        0
    ]
    breaking = draft(
        working.remove("records__patient", {"record_id": owner["record_id"]})
    )
    harmless = draft(working.remove("records__engine__decision", {"record_index": 0}))
    return breaking, harmless


def r8_null(working: Working) -> tuple[DefectDraft, DefectDraft]:
    """R8: a never-NULL retiring flag nulled; another ward's probed."""
    breaking = draft(
        working.write(
            "records__ward", {"record_index": 0}, "prop__capacity__retiring", None
        )
    )
    ward = _record(working, "records__ward", 1)
    return breaking, probe("records__ward", ward, "prop__capacity__retiring")


def r8_retype(working: Working) -> tuple[DefectDraft, DefectDraft]:
    """R8: capacity__units retyped to VARCHAR; an author VARCHAR retyped to itself."""
    breaking = draft(
        working.retype("records__ward", "prop__capacity__units", "VARCHAR", pa.string())
    )
    harmless = draft(
        working.retype("records__ward", "prop__name", "VARCHAR", pa.string())
    )
    return breaking, harmless


RULES: tuple[
    tuple[str, str, Callable[[Working], tuple[DefectDraft, DefectDraft]]], ...
] = (
    ("R1", "history sim_time onto its predecessor's", r1),
    ("R2", "history value onto its predecessor's", r2),
    ("R3", "history sim_time past slice_at", r3),
    ("R4", "records row copied", r4),
    ("R5", "record_index 0 rewritten to 5", r5),
    ("R6", "required prop__run__care nulled", r6),
    ("R7", "owner of a roles row deleted", r7),
    ("R8", "never-NULL capacity__retiring nulled", r8_null),
    ("R8", "capacity__units retyped to VARCHAR", r8_retype),
)
"""Each rule's case: its label, the breaking act, and the builder returning
(breaking draft, harmless draft) after applying both to the working set."""


def part_four(root: Path) -> bool:
    """One spanning copy per rule; True when each returns exactly its
    breaking draft."""
    dest = root / "rules"
    dest.mkdir()
    build_spanning(dest)
    print(f"\n{'rule':4} {'breaking act':40} {'breaking':9} {'harmless':9} ok")
    exact = True
    for rule, label, case in RULES:
        with open_emit(dest) as emit:
            working = Working(emit)
            try:
                breaking, harmless = case(working)
                returned = contract_rule_drafts(
                    working.scope(breaking, harmless), frozenset({0, 1})
                )
            finally:
                working.close()
        ok = returned == frozenset({0})
        exact &= ok
        print(f"{rule:4} {label:40} {0 in returned!s:9} {1 in returned!s:9} {ok}")
    return exact


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        agreed = part_one(root)
        drifted = part_two(root)
        fixed = part_three(root)
        exact = part_four(root)
    if agreed and drifted and fixed and exact:
        print(
            "\nSUCCESS: the six new oracles agree with validate; each oracle and"
            " the contract rules issue a fixed statement set; every rule returns"
            " exactly its breaking draft"
        )
        return 0
    print("\nFAILURE: see the rows marked False above")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
