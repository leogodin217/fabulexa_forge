#!/usr/bin/env python
"""
Demo: the impact oracles for today's checks (C6, C7, C9, C10, C11, C13, C16)
agree with `validate`, and issue a fixed statement set whatever the draft count.

Part 1 builds the conformance spanning fixture and each of its named variants
that fails one of the seven checks, materialises each as a working set, and
drives every oracle with a whole-emit draft set: one draft per cell of every
table, its one `CellAct` writing the cell's own value (before equal to after).
It prints, per variant and check, `validate`'s verdict, the oracle's verdict
and whether they agree; on the passing fixture it prints all seven checks. A
variant whose defect edits the sidecar alone (no row an act can write) is out
of every oracle's domain and is listed as such. Beside the printed rows, every
oracle is also checked on every case for the checks `validate` passes there.

Part 2 builds a synthetic emit with one tracked, enum-domained, pinned kind and
prints each oracle's statement count at 1 and at 1,000 drafts (each draft
writing the same cells of its own record), then at one draft whose act reaches
no oracle's read set (zero statements).

Exits 0 when every verdict agrees and every oracle's count is equal at 1 and
1,000 drafts and zero for the unreached draft.

Sprint: defect-model-v2
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/defect-model-v2/demos/phase_3_oracles_today.py
"""

from __future__ import annotations

import sys
import tempfile
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, cast

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.emit_rows import history_row, structural_row  # noqa: E402
from _support.sidecar_builder import (  # noqa: E402
    OriginDecl,
    TypeDecl,
    enum_options,
    prop_column,
    write_emit,
)
from corrupters.impact._working import (  # noqa: E402
    CODES,
    ORACLES,
    StatementCounter,
    materialise,
    probe,
    scope_of,
    verdicts,
)
from reader._fixtures_build import (  # noqa: E402
    build_spanning,
    build_spanning_variant,
)
from reader._spanning_variants import SPANNING_VARIANTS  # noqa: E402

from fabulexa_forge.corrupters.impact.drafts import DefectDraft  # noqa: E402
from fabulexa_forge.corrupters.manifest import ColumnLocator  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    import duckdb
    import pyarrow as pa

    from fabulexa_forge.corrupters.impact.drafts import CheckOracle, ResolutionScope

SCALE = 1000


def part_one(root: Path) -> bool:
    """The differential table; True when every in-domain verdict agrees."""
    cases: list[tuple[str, Callable[[Path], None], frozenset[str], bool]] = [
        ("spanning (passing)", build_spanning, frozenset(), True)
    ]
    for variant in SPANNING_VARIANTS:
        if variant.fails & CODES:
            cases.append(
                (
                    variant.defect.name,
                    partial(build_spanning_variant, variant=variant),
                    variant.fails & CODES,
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
        failing, declared = verdicts(dest)
        for code in sorted(shown or CODES, key=lambda c: int(c[1:])):
            validate_says = "fail" if code in failing else "pass"
            if not in_domain:
                print(f"{name:44} {code:5} {validate_says:8} {'-':8} sidecar-only")
                continue
            oracle_says = "fail" if code in declared else "pass"
            equal = validate_says == oracle_says
            agreed &= equal
            print(f"{name:44} {code:5} {validate_says:8} {oracle_says:8} {equal}")
        if in_domain:
            for code in CODES - shown - failing:
                cross_checked += 1
                if code in declared:
                    agreed = False
                    print(f"{name:44} {code:5} pass     fail     False (cross-check)")
    print(f"cross-checked {cross_checked} passing (case, check) pairs")
    return agreed


def build_scale_emit(dest: Path) -> None:
    """One tracked kind, `item`: a tracked, enum-domained `status`, `SCALE`
    records each with its genesis row, `i0000` pinned. Beside it `tag`, one
    record with an untracked `label`: a cell no oracle's read set holds."""
    item = TypeDecl(
        name="item",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__status",
                "VARCHAR",
                history_tracked=True,
                temporal_class="tracked",
            ),
        ),
    )
    tag = TypeDecl(
        name="tag",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__label",
                "VARCHAR",
                history_tracked=False,
                temporal_class="constant",
            ),
        ),
    )
    ids = [f"i{n:04d}" for n in range(SCALE)]
    write_emit(
        dest,
        types=(item, tag),
        rows={
            "records__item": [
                {
                    **structural_row(record_id, n, 0, 0, "listed", None),
                    "prop__status": "open",
                }
                for n, record_id in enumerate(ids)
            ],
            "records__tag": [
                {**structural_row("t0", 0, 0, 0, "listed", None), "prop__label": "x"}
            ],
            "history": [
                history_row("item", record_id, "status", 0, "open") for record_id in ids
            ],
        },
        extra={
            "pinned_ids": {"item": {"first": ids[0]}},
            "enum_domains": {"item": {"status": enum_options("open", "closed")}},
        },
    )


def scale_draft(
    rows: Sequence[dict[str, object]], history: pa.Table, n: int
) -> DefectDraft:
    """Draft `n`: record `n`'s status, active and record_id cells and its
    genesis history row's value, each written back unchanged."""
    record = rows[n]
    genesis: dict[str, object] = history.slice(n, 1).to_pylist()[0]
    acts = (
        tuple(
            act
            for column in ("prop__status", "active", "record_id")
            for act in probe("records__item", record, column).acts
        )
        + probe("history", genesis, "value").acts
    )
    return DefectDraft(
        defect_class="probe",
        rule="demo",
        location=ColumnLocator(
            kind="column", table="records__item", column="prop__status"
        ),
        acts=acts,
    )


def count(
    oracle: CheckOracle, scope: ResolutionScope, recorder: StatementCounter
) -> int:
    """The statements `oracle` issues resolving `scope`."""
    recorder.count = 0
    oracle.declaring_drafts(scope)
    return recorder.count


def part_two(root: Path) -> bool:
    """The statement counts; True when 1 and 1,000 drafts match per oracle
    and the unreached draft issues none."""
    dest = root / "scale"
    dest.mkdir()
    build_scale_emit(dest)
    fixed = True
    with open_emit(dest) as emit:
        state = materialise(emit)
        recorder = StatementCounter(state.connection)
        state.connection = cast("duckdb.DuckDBPyConnection", recorder)
        try:
            rows: list[dict[str, object]] = state.tables[
                "records__item"
            ].data.to_pylist()
            history = state.tables["history"].data
            drafts = tuple(scale_draft(rows, history, n) for n in range(SCALE))
            one = scope_of(emit, state, drafts[:1], {})
            many = scope_of(emit, state, drafts, {})
            tag_row: dict[str, object] = state.tables["records__tag"].data.to_pylist()[
                0
            ]
            unreached = scope_of(
                emit, state, (probe("records__tag", tag_row, "prop__label"),), {}
            )
            print(f"\n{'oracle':6} {'1 draft':>8} {SCALE:>6} drafts {'unreached':>10}")
            for oracle in ORACLES:
                at_one = count(oracle, one, recorder)
                at_many = count(oracle, many, recorder)
                at_none = count(oracle, unreached, recorder)
                fixed &= at_one == at_many and at_none == 0
                print(f"{oracle.code:6} {at_one:>8} {at_many:>13} {at_none:>10}")
        finally:
            state.close()
    return fixed


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        agreed = part_one(root)
        fixed = part_two(root)
    if agreed and fixed:
        print(
            "\nSUCCESS: every oracle agrees with validate;"
            " each issues a fixed statement set"
        )
        return 0
    print("\nFAILURE: an oracle disagrees with validate or its statement count varies")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
