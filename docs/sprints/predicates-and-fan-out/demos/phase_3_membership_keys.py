#!/usr/bin/env python
"""
Demo: element, member and owner keys on membership units.

On a fixture emit (engine kind `engine__trip`, its `binding` collection
carrying `elem__role_name` driver / rider and a `member__party` reference to
`person`; trips carry a constant `prop__city` and a tracked `prop__fare`):

1. Two source junctions split by `elem__role_name` hold disjoint rows whose
   union is the unsplit junction; `member__party__id` and an owner constant
   key AND-join with an element key.
2. Two membership streams split the same way, materialized at the tape's
   end: disjoint join/leave events whose union is the unsplit stream's.
3. Two dimensional membership tables split the same way: disjoint, union
   the unsplit table; an owner constant key (`prop__city`) is accepted and
   semi-joined; an owner tracked key (`prop__fare`) is refused with
   `MembershipOwnerWhereNotConstant`.
4. A structural membership column (`joined_sim_time`) is still refused in
   source with the mode's unresolved-key error.

Exits non-zero on any step that does not hold.

Sprint: predicates-and-fan-out
Phase: 3

Run from the worktree root:
    uv run python \
        docs/sprints/predicates-and-fan-out/demos/phase_3_membership_keys.py
"""

from __future__ import annotations

import sys
import tempfile
from collections import Counter
from pathlib import Path

import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.dimensional_export import export_dimensional_tables  # noqa: E402
from _support.notices import discard_notice_sink  # noqa: E402
from _support.role_split import (  # noqa: E402
    ROLES,
    dimensional_config,
    membership_stream_events,
    membership_table,
    source_junction,
    write_role_split_emit,
)
from _support.source_export import export_source_tables  # noqa: E402

from fabulexa_forge.errors import (  # noqa: E402
    MembershipOwnerWhereNotConstant,
    SourceWhereColumnUnresolved,
)


def check_split(mode: str, whole: list[object], parts: dict[str, list[object]]) -> None:
    """The split parts are pairwise disjoint and their union is the whole."""
    a, b = (Counter(parts[role]) for role in ROLES)
    if a & b:
        raise SystemExit(f"FAIL: {mode} split not disjoint: {a & b}")
    if a + b != Counter(whole) or not a or not b:
        raise SystemExit(f"FAIL: {mode} union {a + b} != whole {Counter(whole)}")
    print(
        f"OK ({mode}): driver {sum(a.values())} + rider {sum(b.values())}"
        f" = whole {len(whole)}, disjoint"
    )


def sorted_items(rows: list[dict[str, object]]) -> list[object]:
    """Each row as a hashable, order-independent tuple of its items."""
    return [tuple(sorted(r.items(), key=str)) for r in rows]


def row_values(rows: list[dict[str, object]]) -> list[object]:
    """Each row as a hashable tuple of its values."""
    return [tuple(r.values()) for r in rows]


def source_step(emit_dir: Path) -> None:
    """Step 1: source junctions split by role; element + member + owner AND."""
    config = {
        "mode": "source",
        "source": {
            "tables": [
                source_junction("all_bindings", None),
                *(source_junction(role, {"elem__role_name": role}) for role in ROLES),
                source_junction(
                    "north_rider_r3",
                    {
                        "elem__role_name": "rider",
                        "member__party__id": "r3",
                        "prop__city": "north",
                    },
                ),
            ]
        },
    }
    with tempfile.TemporaryDirectory() as tmp:
        rows = export_source_tables(emit_dir, config, Path(tmp) / "s.duckdb").rows

    check_split(
        "source",
        sorted_items(rows["all_bindings"]),
        {r: sorted_items(rows[r]) for r in ROLES},
    )
    narrowed = rows["north_rider_r3"]
    if len(narrowed) != 1 or narrowed[0]["party_id"] != "r3":
        raise SystemExit(f"FAIL: source AND-join {narrowed}")
    print("OK (source): elem + member + owner constant key AND-join to t3's r3")


def stream_events(emit_dir: Path, where: dict[str, object] | None) -> list[object]:
    """Every event of one membership stream over the binding collection."""
    return [
        (e.op, e.record_id, e.event_sim_time, yaml.safe_dump(e.after))
        for e in membership_stream_events(emit_dir, where, discard_notice_sink)
    ]


def streaming_step(emit_dir: Path) -> None:
    """Step 2: membership streams split by role, at the tape's end."""
    whole = stream_events(emit_dir, None)
    parts = {r: stream_events(emit_dir, {"elem__role_name": r}) for r in ROLES}
    check_split("streaming", whole, parts)


def dimensional_rows(emit_dir: Path, tables: list[dict[str, object]]) -> dict:
    """Every table of a dimensional export of `tables`."""
    return export_dimensional_tables(emit_dir, dimensional_config(tables)).rows


def dimensional_step(emit_dir: Path) -> None:
    """Step 3: dimensional split; owner constant accepted, tracked refused."""
    rows = dimensional_rows(
        emit_dir,
        [
            membership_table("fact_binding", None),
            *(membership_table(r, {"elem__role_name": r}) for r in ROLES),
            membership_table("north_binding", {"prop__city": "north"}),
        ],
    )
    check_split(
        "dimensional",
        row_values(rows["fact_binding"]),
        {r: row_values(rows[r]) for r in ROLES},
    )
    north = {r["trip_id"] for r in rows["north_binding"]}
    if north != {"t1", "t3"} or len(rows["north_binding"]) != 5:
        raise SystemExit(f"FAIL: owner constant key {rows['north_binding']}")
    print("OK (dimensional): owner constant key prop__city keeps t1 and t3's rows")
    try:
        dimensional_rows(emit_dir, [membership_table("fares", {"prop__fare": "10"})])
    except MembershipOwnerWhereNotConstant as exc:
        print(f"OK (dimensional): MembershipOwnerWhereNotConstant: {exc}")
    else:
        raise SystemExit("FAIL: an owner tracked key was not refused")


def structural_step(emit_dir: Path) -> None:
    """Step 4: a structural membership column stays refused in source."""
    config = {
        "mode": "source",
        "source": {
            "tables": [source_junction("joined", {"joined_sim_time": "20000000"})]
        },
    }
    with tempfile.TemporaryDirectory() as tmp:
        try:
            export_source_tables(emit_dir, config, Path(tmp) / "x.duckdb")
        except SourceWhereColumnUnresolved as exc:
            print(f"OK (source): structural key refused: {exc}")
            return
    raise SystemExit("FAIL: a structural membership key was not refused")


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        emit_dir = Path(tmp) / "emit"
        emit_dir.mkdir()
        write_role_split_emit(emit_dir)
        source_step(emit_dir)
        streaming_step(emit_dir)
        dimensional_step(emit_dir)
        structural_step(emit_dir)
    print("SUCCESS: membership units split by role in every mode")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
