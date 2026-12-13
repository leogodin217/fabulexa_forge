#!/usr/bin/env python
"""
Demo: the fold keywords record_identity, with_join_index and ordered.

On the spanning fixture: prints one `courier` row-state-events fold row under
`record_identity=()` and under all three RECORD_IDENTITY_COLUMNS (the identity
columns land after the prefix, in contract order, as VARCHAR); the
`courier.capacity__holders` membership events under `with_join_index=True`
(`join_index` after `op`, the order ending in it); the membership-state-at rows at
T = 30 (horizon 31), `join_index` third. Then checks that every fold text built
with the off values (`record_identity=()`, `with_join_index=False`) equals its
fold-SQL golden, ordered and unordered.

Sprint: playback-selection-surface
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/playback-selection-surface/demos/
        phase_2_fold_keywords.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "tests"))

from _support.spanning import write_spanning  # noqa: E402
from derivations.test_fold_sql_golden import (  # noqa: E402
    FOLD_SQL_GOLDEN_DIR,
    element_fields,
    kind_properties,
    without_trailing_order_by,
)

from fabulexa_forge.derivations import (  # noqa: E402
    RECORD_IDENTITY_COLUMNS,
    build_membership_events_sql,
    build_membership_state_at_sql,
    build_row_state_events_sql,
)
from fabulexa_forge.derivations.membership_events import (  # noqa: E402
    fold_row_column_names as membership_fold_row_column_names,
)
from fabulexa_forge.derivations.row_state_events import (  # noqa: E402
    fold_row_column_names,
)
from fabulexa_forge.derivations.state_at import build_state_at_sql  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

if TYPE_CHECKING:
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import Sidecar

KIND = "courier"
OWNER = "courier"
PROPERTY = "capacity__holders"
AT = 30


def off_fold_texts(sidecar: Sidecar, *, ordered: bool) -> dict[str, str]:
    """Every fold text of the emit under the off values, by golden file name."""
    (branch,) = sidecar.branches()
    texts: dict[str, str] = {}
    for kind in sidecar.record_kinds():
        properties = kind_properties(sidecar, kind)
        texts[f"row_state_events__{kind}.sql"] = build_row_state_events_sql(
            sidecar,
            branch.fork_path,
            kind,
            properties,
            properties,
            ordered=ordered,
            with_row_ordinal=False,
            record_identity=(),
            reconcile=None,
        )
        texts[f"state_at__{kind}.sql"] = build_state_at_sql(
            sidecar,
            branch.fork_path,
            kind,
            properties,
            branch.slice_at,
            ordered=ordered,
            record_identity=(),
        )
        for table in sidecar.membership_tables(kind):
            assert table.property is not None
            texts[f"membership_events__{kind}__{table.property}.sql"] = (
                build_membership_events_sql(
                    sidecar,
                    branch.fork_path,
                    kind,
                    table.property,
                    element_fields(table),
                    ordered=ordered,
                    with_join_index=False,
                )
            )
    return texts


def off_texts_match_goldens(sidecar: Sidecar) -> bool:
    """Whether every off-value text equals its golden (ordered) and the golden
    minus its trailing ORDER BY (unordered)."""
    golden_dir = FOLD_SQL_GOLDEN_DIR / "spanning"
    ordered = off_fold_texts(sidecar, ordered=True)
    unordered = off_fold_texts(sidecar, ordered=False)
    if sorted(ordered) != sorted(path.name for path in golden_dir.iterdir()):
        return False
    for name, text in ordered.items():
        golden = (golden_dir / name).read_text().removesuffix("\n")
        if text != golden or unordered[name] != without_trailing_order_by(golden):
            print(f"  MISMATCH: {name}")
            return False
    return True


def show_record_fold(emit: Emit, fork_path: str) -> None:
    """Print one courier fold row under () and under every identity column."""
    sidecar = emit.sidecar
    properties = kind_properties(sidecar, KIND)
    for identity in ((), tuple(reversed(RECORD_IDENTITY_COLUMNS))):
        sql = build_row_state_events_sql(
            sidecar,
            fork_path,
            KIND,
            properties,
            properties,
            ordered=True,
            with_row_ordinal=False,
            record_identity=identity,
            reconcile=None,
        )
        names = fold_row_column_names(sidecar, KIND, properties, identity)
        row = emit.query(sql, ())[0]
        print(f"\nrecord_identity={identity!r}:")
        for name, value in zip(names, row, strict=True):
            print(f"  {name} = {value!r}")


def show_membership(emit: Emit, fork_path: str) -> None:
    """Print the capacity__holders events (with_join_index) and state at AT."""
    sidecar = emit.sidecar
    table = sidecar.membership_table(OWNER, PROPERTY)
    fields = element_fields(table)
    names = membership_fold_row_column_names(
        sidecar, OWNER, PROPERTY, fields, with_join_index=True
    )
    events_sql = build_membership_events_sql(
        sidecar, fork_path, OWNER, PROPERTY, fields, ordered=True, with_join_index=True
    )
    print(f"\n{OWNER}.{PROPERTY} events, with_join_index=True: {names}")
    for row in emit.query(events_sql, ()):
        print(f"  {row}")

    state_sql = build_membership_state_at_sql(
        sidecar, fork_path, OWNER, PROPERTY, tuple(fields), AT + 1, ordered=True
    )
    print(f"\n{OWNER}.{PROPERTY} membership-state-at T = {AT} (horizon {AT + 1}):")
    for row in emit.query(state_sql, ()):
        print(f"  {row}")


def main() -> int:
    """Run the demonstration; 0 when the off-value texts equal the goldens."""
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp)
        write_spanning(dest, None)
        with open_emit(dest) as emit:
            (branch,) = emit.sidecar.branches()
            show_record_fold(emit, branch.fork_path)
            show_membership(emit, branch.fork_path)
            matches = off_texts_match_goldens(emit.sidecar)
    print(f"\noff-value fold texts equal the fold-SQL goldens: {matches}")
    if not matches:
        print("FAIL: an off-value fold text differs from its golden")
        return 1
    print("SUCCESS: fold keywords carry identity and join_index; off values unchanged")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
