#!/usr/bin/env python
"""
Demo: the fold tests' builder scaffold, and the fold tests running on it.
Sprint: any-kind-folds-and-trail
Phase: 2

Builds one `tests/derivations/_fold_emits.py` emit — a type with a tracked, a
constant and a slice_only property and a presentation_id, written through
write_emit only — and prints state-at at two horizons, the end entry point and
the row-state-events rows, checking each against the values the rows imply.
Then checks that none of the three fold test files imports the retired
`_fixtures` scaffold and that tests/port_ledger.yaml lists none of their ids.
Exits non-zero on any mismatch.

Run from the repo root: uv run python
docs/sprints/any-kind-folds-and-trail/demos/phase_2_fold_tests_on_builder.py
"""

from __future__ import annotations

import ast
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "tests"))

from _support.emit_rows import history_row
from _support.spanning import constant_property
from derivations._fold_emits import (
    fold_type,
    record_row,
    slice_only,
    tracked,
    write_fold_emit,
)

from fabulexa_forge.derivations.row_state_events import (
    ROW_STATE_EVENT_COLUMNS,
    build_row_state_events_sql,
)
from fabulexa_forge.derivations.state_at import (
    STATE_AT_COLUMNS,
    build_state_at_end_sql,
    build_state_at_sql,
)
from fabulexa_forge.reader.emit import open_emit

REPO = Path(__file__).resolve().parents[4]
FORK_PATH = "trunk"
KIND = "item"
PROPERTIES = frozenset({"status", "segment", "score"})
FOLD_TEST_FILES = (
    "tests/derivations/test_state_at.py",
    "tests/derivations/test_state_at_end.py",
    "tests/derivations/test_row_state_events.py",
)

# record_id -> (active, deactivated_at, presentation_id, status, segment, score)
EXPECTED_STATE: dict[int | None, dict[str, tuple[object, ...]]] = {
    15: {
        "r1": (True, None, "101", "a", "retail", "5"),
        "r2": (True, None, "102", "x", "business", "7"),
    },
    25: {
        "r1": (True, None, "101", "b", "retail", "5"),
        "r2": (True, None, "102", "x", "business", "7"),
    },
    None: {
        "r1": (True, None, "101", "b", "retail", "5"),
        "r2": (False, 30, "102", "x", "business", "7"),
    },
}
# (record_id, event_sim_time, op) in emitted order
EXPECTED_EVENTS = [("r1", 0, "c"), ("r2", 10, "c"), ("r1", 20, "u"), ("r2", 30, "d")]


def _write(dest: Path) -> None:
    """Write the demo emit: r1 changes status at 20, r2 is deactivated at 30."""
    decl = fold_type(
        KIND,
        (
            tracked("status"),
            constant_property("segment", "VARCHAR"),
            slice_only("score"),
        ),
        presentation_id_type="BIGINT",
    )
    write_fold_emit(
        dest,
        decl,
        [
            record_row(
                "r1",
                created=0,
                last_mutation=20,
                record_index=0,
                props={"status": "b", "segment": "retail", "score": "5"},
                presentation_id=101,
            ),
            record_row(
                "r2",
                created=10,
                last_mutation=30,
                record_index=1,
                props={"status": "x", "segment": "business", "score": "7"},
                active=False,
                deactivated_at=30,
                presentation_id=102,
            ),
        ],
        [
            history_row(KIND, "r1", "status", 0, "a"),
            history_row(KIND, "r1", "status", 20, "b"),
            history_row(KIND, "r2", "status", 10, "x"),
        ],
    )


def _check_folds(emit_dir: Path) -> list[str]:
    """Print every fold over the demo emit; return the mismatches."""
    failures: list[str] = []
    with open_emit(emit_dir) as emit:
        for horizon, expected in EXPECTED_STATE.items():
            sql = (
                build_state_at_end_sql(emit.sidecar, FORK_PATH, KIND, PROPERTIES)
                if horizon is None
                else build_state_at_sql(
                    emit.sidecar, FORK_PATH, KIND, PROPERTIES, horizon
                )
            )
            label = "end of tape" if horizon is None else f"horizon {horizon}"
            print(f"state-at, {label}: {STATE_AT_COLUMNS} + presentation_id + props")
            got: dict[str, tuple[object, ...]] = {}
            for row in emit.query(sql, ()):
                print(f"  {row}")
                got[str(row[0])] = (row[2], row[3], *row[4:])
            if got != expected:
                failures.append(f"state-at {label}: {got} != {expected}")
        rse_sql = build_row_state_events_sql(
            emit.sidecar, FORK_PATH, KIND, PROPERTIES, change_scope=PROPERTIES
        )
        print(f"row-state-events: {ROW_STATE_EVENT_COLUMNS} + presentation_id + props")
        events: list[tuple[object, ...]] = []
        for row in emit.query(rse_sql, ()):
            print(f"  {row}")
            events.append(
                (
                    row[ROW_STATE_EVENT_COLUMNS.index("record_id")],
                    row[ROW_STATE_EVENT_COLUMNS.index("event_sim_time")],
                    row[ROW_STATE_EVENT_COLUMNS.index("op")],
                )
            )
        if events != EXPECTED_EVENTS:
            failures.append(f"row-state-events: {events} != {EXPECTED_EVENTS}")
    return failures


def _imports_fixtures(path: Path) -> bool:
    """Whether the test file imports the retired `_fixtures` scaffold."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return any(
        isinstance(node, ast.ImportFrom)
        and node.module is not None
        and node.module.split(".")[-1] == "_fixtures"
        for node in ast.walk(tree)
    )


def _check_files() -> list[str]:
    """Print each fold test file's scaffold and ledger status; return the failures."""
    failures: list[str] = []
    ledger = (REPO / "tests" / "port_ledger.yaml").read_text(encoding="utf-8")
    for name in FOLD_TEST_FILES:
        imports = _imports_fixtures(REPO / name)
        ledgered = ledger.count(f'"{name}::')
        print(f"{name}: imports _fixtures={imports}, ledger ids={ledgered}")
        if imports:
            failures.append(f"{name} still imports _fixtures")
        if ledgered:
            failures.append(f"{name} still has {ledgered} ledger ids")
    return failures


def main() -> int:
    """Run the demonstration; 0 on success."""
    with tempfile.TemporaryDirectory() as tmp:
        emit_dir = Path(tmp)
        _write(emit_dir)
        failures = _check_folds(emit_dir)
    failures += _check_files()
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    print("SUCCESS: the folds run on _fold_emits emits; the fold tests are unledgered")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
