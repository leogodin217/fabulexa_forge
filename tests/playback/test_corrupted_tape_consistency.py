"""The consistency algebra on a corrupted tape: where it breaks is where the
defect manifest says intervals are broken, and nowhere else.

`snapshot(T2) == snapshot(T1) ⊕ events(T1 + 1, T2 + 1)` (test_consistency.py)
is conditional on interval integrity. Each case corrupts a fixture with one
operation (`fabulexa-forge corrupt`), reads its `defects.json` through forge's
own `DefectManifest` model, replays every instant pair of the corrupted tape,
and collects the membership rows `(owner kind, property, record_id,
join_index)` where replay and snapshot disagree or replay cannot apply (a
`leave` before its `join`). That set must equal the rows the manifest declares
breaking C10, interval integrity:

- `distort_intervals` `left_before_join` declares each inverted interval C10;
  the algebra breaks on exactly those rows.
- The history operations (`drop_events`, `freeze_series`, `shift_sim_time`
  `collide` and `swap`) declare C6, C11, C13 or none, never C10: replay and
  snapshot both read the same corrupted history, so they agree; the manifest
  names how that history differs from the world, not a seam disagreement.
- `distort_intervals` `gap` and `overlap` declare `none`: the algebra holds.

Every case declares at least one defect, so no case passes vacuously.
"""

from __future__ import annotations

import copy
from itertools import combinations
from typing import TYPE_CHECKING

import pytest
import yaml
from _support.notices import discard_notice_sink

from fabulexa_forge.cli import cmd_corrupt
from fabulexa_forge.corrupters.manifest import DefectManifest
from fabulexa_forge.playback import open_emit, open_playback
from fabulexa_forge.playback.types import MembershipAtom

from ._golden_cases import (
    EVERY_ATOM,
    FIXTURES,
    GoldenCase,
    GoldenFixture,
    apply_event,
    case_selection,
    event_instants,
    snapshot_state,
)

if TYPE_CHECKING:
    from pathlib import Path

#: A membership row: (owner kind, property, record_id, join_index).
_Row = tuple[str, str, str, str]

#: The check an inverted interval breaks.
_INTERVAL_INTEGRITY = "C10"

_FIXTURES = {fixture.name: fixture for fixture in FIXTURES}

#: The history operations: each declares defects, none of them C10.
_HISTORY = "history"
_HISTORY_OPERATIONS: dict[str, dict[str, object]] = {
    "drop_events": {"kind": "drop_events"},
    "freeze_series": {"kind": "freeze_series", "cut": "after_first"},
    "collide": {"kind": "shift_sim_time", "shift": {"kind": "collide"}},
    "swap": {"kind": "shift_sim_time", "shift": {"kind": "swap"}},
}

#: (fixture, membership table, `distort_intervals` mode): tables whose
#: intervals each mode lands on.
_INTERVAL_CASES = (
    ("golden_scenario", "membership__room__capacity__holders", "left_before_join"),
    ("spanning", "membership__engine__queue__waiters", "left_before_join"),
    ("bed_world", "membership__team__capacity__holders", "left_before_join"),
    ("spanning", "membership__courier__capacity__holders", "gap"),
    ("bed_world", "membership__team__capacity__holders", "overlap"),
)

_CASES = [
    pytest.param(
        fixture, _HISTORY, {**op, "amount": {"rate": 0.5}}, id=f"{fixture}-{name}"
    )
    for fixture in ("golden_scenario", "spanning")
    for name, op in _HISTORY_OPERATIONS.items()
] + [
    pytest.param(
        fixture,
        table,
        {"kind": "distort_intervals", "mode": mode, "amount": {"rate": 1.0}},
        id=f"{fixture}-{mode}-{table}",
    )
    for fixture, table, mode in _INTERVAL_CASES
]


@pytest.fixture(scope="module")
def clean_emits(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Each fixture's clean emit, built once per module."""
    root = tmp_path_factory.mktemp("clean")
    names = {"golden_scenario", "spanning", "bed_world"}
    return {name: _FIXTURES[name].build(root / name) for name in names}


def _corrupt(clean: Path, table: str, operation: dict[str, object], root: Path) -> Path:
    """The corrupted copy of `clean` under one operation on `table`."""
    config = root / "corrupt.yaml"
    entry = {"name": "op", "target": {"table": table}, **operation}
    config.write_text(
        yaml.safe_dump({"seed": 7, "operations": [entry]}), encoding="utf-8"
    )
    out = root / "corrupted"
    assert cmd_corrupt(clean, config, out) == 0
    return out


def _declared_c10_rows(manifest: DefectManifest, emit_dir: Path) -> set[_Row]:
    """The membership rows the manifest declares breaking C10."""
    with open_emit(emit_dir) as emit:
        owners = {
            t.name: (t.record_kind, t.property)
            for t in emit.sidecar.tables()
            if t.category == "membership"
        }
    rows: set[_Row] = set()
    for defect in manifest.defects:
        if _INTERVAL_INTEGRITY not in defect.impact:
            continue
        location = defect.location
        keys = dict(location.row.keys)
        owner_kind, prop = owners[location.table]
        assert owner_kind is not None and prop is not None
        rows.add((owner_kind, prop, str(keys["record_id"]), str(keys["join_index"])))
    return rows


def _broken_rows(emit_dir: Path, fixture: GoldenFixture) -> set[_Row]:
    """The membership rows where replaying some instant pair disagrees with
    the snapshot, or where a replayed event cannot apply (KeyError: a leave
    with no row to remove). Records never disagree here (asserted)."""
    broken: set[_Row] = set()
    with open_emit(emit_dir) as emit:
        selection = case_selection(GoldenCase(fixture, EVERY_ATOM), emit.sidecar)
        playback = open_playback(emit, selection, None, discard_notice_sink)
        instants = event_instants(e.event_sim_time for e in playback.events(None, None))
        points = ((instants[0] - 1,) if instants[0] > 0 else ()) + instants
        states = {at: snapshot_state(playback, selection, at) for at in points}
        for t1, t2 in combinations(points, 2):
            replayed = copy.deepcopy(states[t1])
            for event in playback.events(t1 + 1, t2 + 1):
                try:
                    apply_event(replayed, event)
                except KeyError:
                    assert isinstance(event.atom, MembershipAtom)
                    assert event.after is not None
                    atom = event.atom
                    join_index = str(event.after["join_index"])
                    broken.add(
                        (
                            atom.owner_kind,
                            atom.property_name,
                            event.record_id,
                            join_index,
                        )
                    )
            for atom, rows in states[t2].items():
                for key in set(rows) | set(replayed[atom]):
                    if rows.get(key) == replayed[atom].get(key):
                        continue
                    assert isinstance(atom, MembershipAtom), (atom, key)
                    assert isinstance(key, tuple)
                    broken.add((atom.owner_kind, atom.property_name, *key))
    return broken


@pytest.mark.parametrize(("fixture_name", "table", "operation"), _CASES)
def test_algebra_breaks_exactly_where_c10_is_declared(
    clean_emits: dict[str, Path],
    tmp_path: Path,
    fixture_name: str,
    table: str,
    operation: dict[str, object],
) -> None:
    """The rows where replay and snapshot disagree are exactly the rows the
    manifest declares breaking C10 (none for a history operation, `gap` or
    `overlap`); the operation declared at least one defect."""
    corrupted = _corrupt(clean_emits[fixture_name], table, operation, tmp_path)
    manifest = DefectManifest.model_validate_json(
        (corrupted / "defects.json").read_text(encoding="utf-8")
    )
    assert manifest.defects, "the case declared no defect: it would pass vacuously"

    declared = _declared_c10_rows(manifest, corrupted)

    assert _broken_rows(corrupted, _FIXTURES[fixture_name]) == declared
    if operation.get("mode") == "left_before_join":
        assert declared
