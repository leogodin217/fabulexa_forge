#!/usr/bin/env python
"""
Demo: same-instant ties expand into sub-events and zero-length versions.

Over the spanning fixture with `collide_history("order", "o01",
"state__fulfilment", "delivered")` (o01 becomes `placed@5, dispatched@30,
delivered@30`), prints o01's row-state-events fold rows and its versioned
intervals over `state__fulfilment`, then checks:

- the fold has two `u` at 30, tie_ordinal 1 carrying `dispatched` and
  tie_ordinal 2 carrying `delivered`;
- the versions are `dispatched` from 30 to 30 (tie_ordinal 1, zero length),
  then `delivered` from 30 (tie_ordinal 2);
- on the clean spanning fixture every fold row (every kind, full scope) and
  every version (every kind, all tracked properties) has tie_ordinal 1.

Exits 1 when any of that does not hold.

Sprint: defects-visible-4
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/defects-visible-4/demos/phase_1_tie_expansion.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.corrupt_runs import (  # noqa: E402
    collide_history,
    run_corrupt,
    spanning_dir,
)

from fabulexa_forge.derivations.row_state_events import (  # noqa: E402
    ROW_STATE_EVENT_COLUMNS,
    TIE_ORDINAL_COLUMN,
    build_row_state_events_sql,
)
from fabulexa_forge.derivations.versioned_intervals import (  # noqa: E402
    VERSIONED_INTERVAL_COLUMNS,
    build_versioned_intervals_sql,
)
from fabulexa_forge.reader.emit import open_emit  # noqa: E402
from fabulexa_forge.reader.records_columns import PROP_PREFIX  # noqa: E402

_FORK_PATH = "trunk"
_KIND = "order"
_RECORD = "o01"
_PROPERTY = "state__fulfilment"
_TIE_INSTANT = 30
_SEED = 1


def _fold_rows(emit_dir: Path, kind: str, properties: frozenset[str]) -> list[tuple]:
    """The ordered row-state-events fold of `kind`, `properties` both scopes."""
    with open_emit(emit_dir) as emit:
        sql = build_row_state_events_sql(
            emit.sidecar,
            _FORK_PATH,
            kind,
            properties,
            properties,
            ordered=True,
            with_row_ordinal=False,
            record_identity=(),
        )
        return emit.query(sql, ())


def _version_rows(emit_dir: Path, kind: str, tracked: frozenset[str]) -> list[tuple]:
    """The versioned intervals of `kind` over `tracked`."""
    with open_emit(emit_dir) as emit:
        sql = build_versioned_intervals_sql(emit.sidecar, _FORK_PATH, kind, tracked, {})
        return emit.query(sql, ())


def _kind_properties(
    emit_dir: Path,
) -> dict[str, tuple[frozenset[str], frozenset[str]]]:
    """Per records kind: (every property, its history-tracked properties)."""
    with open_emit(emit_dir) as emit:
        sidecar = emit.sidecar
        result: dict[str, tuple[frozenset[str], frozenset[str]]] = {}
        for kind in sidecar.record_kinds():
            props = [
                col
                for col in sidecar.columns(f"records__{kind}")
                if col.name.startswith(PROP_PREFIX)
            ]
            result[kind] = (
                frozenset(col.name[len(PROP_PREFIX) :] for col in props),
                frozenset(
                    col.name[len(PROP_PREFIX) :]
                    for col in props
                    if col.history_tracked is True
                ),
            )
        return result


def _check_collide(emit_dir: Path) -> list[str]:
    """The o01 collide's fold sub-events and versions; returns the failures."""
    failures: list[str] = []
    prop_col = PROP_PREFIX + _PROPERTY
    tie_idx = ROW_STATE_EVENT_COLUMNS.index(TIE_ORDINAL_COLUMN)
    fold_props = frozenset({_PROPERTY})
    fold = [row for row in _fold_rows(emit_dir, _KIND, fold_props) if row[0] == _RECORD]
    print(f"o01 fold rows ({', '.join(ROW_STATE_EVENT_COLUMNS)}, {prop_col}):")
    for row in fold:
        print(f"  {row}")
    at_tie = [(row[3], row[tie_idx], row[-1]) for row in fold if row[1] == _TIE_INSTANT]
    expected_events = [("u", 1, "dispatched"), ("u", 2, "delivered")]
    if at_tie != expected_events:
        failures.append(f"fold at {_TIE_INSTANT}: {at_tie} != {expected_events}")

    versions = [
        row
        for row in _version_rows(emit_dir, _KIND, frozenset({_PROPERTY}))
        if row[0] == _RECORD
    ]
    print(f"o01 versions ({', '.join(VERSIONED_INTERVAL_COLUMNS)}, {prop_col}):")
    for row in versions:
        print(f"  {row}")
    at_tie_versions = [row[1:] for row in versions if row[1] == _TIE_INSTANT]
    expected_versions = [
        (_TIE_INSTANT, _TIE_INSTANT, 1, "dispatched"),
        (_TIE_INSTANT, None, 2, "delivered"),
    ]
    if at_tie_versions != expected_versions:
        failures.append(
            f"versions at {_TIE_INSTANT}: {at_tie_versions} != {expected_versions}"
        )
    return failures


def _check_clean(emit_dir: Path) -> list[str]:
    """Every clean fold row and version is tie_ordinal 1; returns the failures."""
    failures: list[str] = []
    fold_tie = ROW_STATE_EVENT_COLUMNS.index(TIE_ORDINAL_COLUMN)
    version_tie = VERSIONED_INTERVAL_COLUMNS.index(TIE_ORDINAL_COLUMN)
    fold_count = version_count = 0
    for kind, (properties, tracked) in sorted(_kind_properties(emit_dir).items()):
        fold = _fold_rows(emit_dir, kind, properties)
        fold_count += len(fold)
        bad = [row for row in fold if row[fold_tie] != 1]
        if bad:
            failures.append(f"clean fold {kind}: {len(bad)} rows not tie_ordinal 1")
        if tracked:
            versions = _version_rows(emit_dir, kind, tracked)
            version_count += len(versions)
            bad = [row for row in versions if row[version_tie] != 1]
            if bad:
                failures.append(
                    f"clean versions {kind}: {len(bad)} rows not tie_ordinal 1"
                )
    print(
        f"clean spanning: {fold_count} fold rows, {version_count} versions,"
        " every one tie_ordinal 1"
        if not failures
        else "clean spanning: FAILED"
    )
    return failures


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        clean = spanning_dir(root / "clean")
        collided = run_corrupt(
            clean,
            [collide_history(_KIND, _RECORD, _PROPERTY, "delivered")],
            root / "collided",
            _SEED,
        )
        failures = _check_collide(collided) + _check_clean(clean)
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    print(
        "SUCCESS: the o01 collide shows two u at 30 (dispatched, then delivered)"
        " and a zero-length dispatched version; clean spanning is tie_ordinal 1"
        " everywhere"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
