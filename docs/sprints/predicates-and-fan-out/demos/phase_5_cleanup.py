#!/usr/bin/env python
"""
Demo: the Phase 5 cleanup findings, one block per finding.

1. A predicate column renders against its sidecar type; a column the table
   does not declare is refused with ColumnNotFoundError naming the column and
   the table (records relation, row-ordinal relation, membership relation) —
   never typed VARCHAR.
2. The Phase 2 demo's docstring names the helper it imports, `mutate_cell`.
3. `tests/exporters/source/test_where_plan.py` cites only claims the
   lifecycle-selection-and-predicates doc defines, and no stale 24-31 numbering.

Sprint: predicates-and-fan-out
Phase: 5

Run from the worktree root:
    uv run python docs/sprints/predicates-and-fan-out/demos/phase_5_cleanup.py
"""

from __future__ import annotations

import ast
import re
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from derivations._fixtures import (  # noqa: E402
    QUEUE_KIND,
    WAITERS,
    build_membership_emit,
)
from reader.test_relations_predicate_types import write_counted_emit  # noqa: E402

from fabulexa_forge.derivations.row_state_events import (  # noqa: E402
    build_records_row_ordinal_sql,
)
from fabulexa_forge.reader.emit import open_emit  # noqa: E402
from fabulexa_forge.reader.errors import ColumnNotFoundError  # noqa: E402
from fabulexa_forge.reader.relations import (  # noqa: E402
    build_membership_relation_sql,
    build_records_relation_sql,
)

_DEMOS = _REPO_ROOT / "docs" / "sprints" / "predicates-and-fan-out" / "demos"
_WHERE_PLAN_TESTS = _REPO_ROOT / "tests" / "exporters" / "source" / "test_where_plan.py"
_PREDICATES_DOC = (
    _REPO_ROOT
    / "docs"
    / "architecture"
    / "pending"
    / "lifecycle-selection-and-predicates.md"
)


def _refusal(build: Callable[..., object], *args: object) -> str:
    """The ColumnNotFoundError message `build(*args)` raises."""
    try:
        build(*args)
    except ColumnNotFoundError as error:
        return str(error)
    raise AssertionError(f"{build!r} accepted an undeclared predicate column")


def demo_predicate_column_types(workdir: Path) -> None:
    """Finding 1: predicate columns typed from the sidecar, absent refused."""
    print("== 1. predicate column types come from the sidecar ==")
    records_dir = workdir / "records"
    records_dir.mkdir()
    write_counted_emit(records_dir)
    with open_emit(records_dir) as emit:
        sql = build_records_relation_sql(
            emit.sidecar, "trunk", "thing", {"prop__count": "7"}
        )
        rows = emit.query(f'SELECT "record_id" FROM ({sql}) AS r', ())
        assert "\"prop__count\" = CAST('7' AS BIGINT)" in sql
        assert rows == [("t2",)]
        print("  declared BIGINT prop__count = '7' ->", sql.split(" AND ")[-1])
        print("  selected rows:", rows)
        absent = {"prop__missing": "x"}
        for label, build in (
            ("records relation", build_records_relation_sql),
            ("row-ordinal relation", build_records_row_ordinal_sql),
        ):
            message = _refusal(build, emit.sidecar, "trunk", "thing", absent)
            assert "'prop__missing'" in message and "'records__thing'" in message
            print(f"  {label}: ColumnNotFoundError: {message}")
    membership_dir = workdir / "membership"
    membership_dir.mkdir()
    build_membership_emit(membership_dir)
    with open_emit(membership_dir) as emit:
        table_name = emit.sidecar.membership_table(QUEUE_KIND, WAITERS).name
        message = _refusal(
            build_membership_relation_sql,
            emit.sidecar,
            "trunk",
            QUEUE_KIND,
            WAITERS,
            {"elem__missing": "x"},
        )
        assert f"'{table_name}'" in message
        print(f"  membership relation: ColumnNotFoundError: {message}")


def demo_phase_2_docstring() -> None:
    """Finding 2: the Phase 2 demo's docstring names `mutate_cell`."""
    print("== 2. phase 2 demo docstring ==")
    source = (_DEMOS / "phase_2_grammar_and_checks.py").read_text()
    docstring = ast.get_docstring(ast.parse(source))
    assert docstring is not None
    assert "`mutate_cell`" in docstring and "mutate_cells" not in docstring
    print("  docstring names `mutate_cell`, the imported helper")


def demo_where_plan_claims() -> None:
    """Finding 3: test_where_plan.py cites only claims the doc defines."""
    print("== 3. test_where_plan.py claim references ==")
    doc = _PREDICATES_DOC.read_text()
    claims_section = doc[doc.index("\n## Claims\n") :]
    defined = {int(n) for n in re.findall(r"(?m)^(\d+)\. ", claims_section)}
    text = _WHERE_PLAN_TESTS.read_text()
    cited = {
        int(n)
        for group in re.findall(r"Claims? ((?:\d+(?:, | and )?)+)", text)
        for n in re.findall(r"\d+", group)
    }
    assert cited <= defined, sorted(cited - defined)
    assert "§ Source: row selection" not in text
    print(f"  cited claims {sorted(cited)} all defined in the doc's Claims list")


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        demo_predicate_column_types(Path(tmp))
    demo_phase_2_docstring()
    demo_where_plan_claims()
    print("SUCCESS: phase 5 cleanup findings demonstrated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
