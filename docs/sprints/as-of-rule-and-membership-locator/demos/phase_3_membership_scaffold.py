#!/usr/bin/env python
"""
Demo: the membership derivations' scaffold on the two real collections —
`engine__queue.waiters` and the unit-capacity `desk`'s `capacity__holders` —
validates clean (C1–C20); membership events, state-at at one horizon and the
truncated membership at one T print for both collections.
Sprint: as-of-rule-and-membership-locator
Phase: 3

Run from the repo root:
    uv run python \
        docs/sprints/as-of-rule-and-membership-locator/demos/phase_3_membership_scaffold.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.conformant import failing_checks  # noqa: E402
from derivations._fixtures import (  # noqa: E402
    DESK_KIND,
    HOLDERS,
    QUEUE_KIND,
    WAITERS,
    build_membership_emit,
)

from fabulexa_forge.derivations.membership_events import (  # noqa: E402
    build_membership_events_sql,
)
from fabulexa_forge.derivations.membership_state_at import (  # noqa: E402
    build_membership_state_at_sql,
)
from fabulexa_forge.derivations.truncated_tape import (  # noqa: E402
    build_truncated_membership_sql,
)
from fabulexa_forge.reader.emit import Emit, open_emit  # noqa: E402

_FORK_PATH = "trunk"
_HORIZON = 250
_T = 250

#: (owner kind, collection, its scalar element field)
_COLLECTIONS = ((QUEUE_KIND, WAITERS, "priority"), (DESK_KIND, HOLDERS, "claim"))

#: (owner kind, collection) -> expected events, state-at and truncated rows.
_EXPECTED: dict[tuple[str, str], dict[str, list[tuple[object, ...]]]] = {
    (QUEUE_KIND, WAITERS): {
        "events": [
            ("q1", 100, 0, "join", "customer", "p1", "high"),
            ("q2", 120, 0, "join", "customer", "p3", "high"),
            ("q1", 200, 0, "join", "staff", "e1", None),
            ("q1", 200, 1, "leave", "customer", "p1", "high"),
            ("q2", 260, 1, "leave", "customer", "p3", "high"),
            ("q1", 300, 0, "join", "customer", "p2", "low"),
            ("q1", 300, 0, "join", "customer", "p3", "low"),
            ("q1", 300, 0, "join", "staff", "e2", "low"),
        ],
        "state_at": [
            ("q2", 120, "customer", "p3", "high"),
            ("q1", 200, "staff", "e1", None),
        ],
        "truncated": [
            ("trunk", "q1", 100, 200, 0, "customer", "p1", "high"),
            ("trunk", "q1", 200, None, 1, "staff", "e1", None),
            ("trunk", "q2", 120, None, 0, "customer", "p3", "high"),
        ],
    },
    (DESK_KIND, HOLDERS): {
        "events": [
            ("d1", 100, 0, "join", "customer", "p1", "seat"),
            ("d2", 150, 0, "join", "customer", "p2", None),
            ("d1", 250, 0, "join", "staff", "e1", "seat"),
            ("d1", 250, 1, "leave", "customer", "p1", "seat"),
            ("d2", 400, 1, "leave", "customer", "p2", None),
        ],
        "state_at": [
            ("d1", 100, "customer", "p1", "seat"),
            ("d2", 150, "customer", "p2", None),
        ],
        "truncated": [
            ("trunk", "d1", 100, 250, 0, "customer", "p1", "seat"),
            ("trunk", "d1", 250, None, 1, "staff", "e1", "seat"),
            ("trunk", "d2", 150, None, 0, "customer", "p2", None),
        ],
    },
}


def _answers(
    emit: Emit, owner: str, prop: str, scalar: str
) -> dict[str, list[tuple[object, ...]]]:
    """One collection's events, state-at at _HORIZON and truncation at _T."""
    fields = ("subject", scalar)
    events = build_membership_events_sql(emit.sidecar, _FORK_PATH, owner, prop, fields)
    state_at = build_membership_state_at_sql(
        emit.sidecar, _FORK_PATH, owner, prop, fields, _HORIZON
    )
    truncated = build_truncated_membership_sql(
        emit.sidecar, _FORK_PATH, owner, prop, _T
    )
    return {
        "events": emit.query(events, ()),
        "state_at": emit.query(state_at, ()),
        "truncated": emit.query(f"SELECT * FROM ({truncated}) ORDER BY ALL", ()),
    }


def main() -> int:
    """Build the scaffold, validate it, print and check each collection's answers."""
    with tempfile.TemporaryDirectory() as tmp:
        emit_dir = build_membership_emit(Path(tmp))
        failed = failing_checks(emit_dir)
        print(f"conformance C1-C20: {'clean' if not failed else sorted(failed)}")
        if failed:
            print("FAILURE: the scaffold does not conform")
            return 1
        with open_emit(emit_dir) as emit:
            mismatches = []
            for owner, prop, scalar in _COLLECTIONS:
                answers = _answers(emit, owner, prop, scalar)
                for name, rows in answers.items():
                    print(f"\n{owner}.{prop} — {name}:")
                    for row in rows:
                        print(f"  {row}")
                    if rows != _EXPECTED[(owner, prop)][name]:
                        mismatches.append(f"{owner}.{prop} {name}")
    if mismatches:
        print(f"\nFAILURE: unexpected rows for {', '.join(mismatches)}")
        return 1
    print(
        "\nSUCCESS: the scaffold validates clean and both collections' events, "
        f"state-at at {_HORIZON} and truncation at {_T} match the expected rows"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
