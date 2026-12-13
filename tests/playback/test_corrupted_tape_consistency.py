"""The consistency algebra on a corrupted tape: where it breaks is where the
defect manifest says it breaks, and nowhere else.

`snapshot(T2) == snapshot(T1) ⊕ events(T1 + 1, T2 + 1)` (test_consistency.py)
holds on a tape whose snapshots and events read the same values: up to
`slice_at` both read `history`, and at `slice_at` the play closes with an `r`
per records row whose cells disagree with it, so `snapshot(T >= slice_at)`,
which reads the cells, is the replay (design doc
`docs/architecture/pending/defects-visible-in-every-mode.md` § Mechanism 3,
The playback consistency algebra). Each case corrupts a fixture with one
operation (`fabulexa-forge corrupt`), reads its `defects.json` through
forge's own `DefectManifest` model, replays every instant pair of the
corrupted tape, and collects the rows where replay and snapshot disagree,
where a snapshot repeats a record_id, or where replay cannot apply (a `leave`
before its `join`): a membership row as `(owner kind, property, record_id,
join_index)`, a records row as `(kind, record_id)`. That set must equal the
rows the manifest declares where the algebra's conditions fail:

- C10, interval integrity: `distort_intervals` `left_before_join` declares
  each inverted interval; the algebra breaks on exactly those rows.
- A duplicated record (`duplicate_rows` on a records table, a
  `duplicate_row` defect): one record_id, two snapshot rows.
- A `shifted_event_time` defect past `slice_at`: a `history` row moved past
  the tape's end replays an update no snapshot past `slice_at` reads (an
  `offset` of o01's non-latest `dispatched`@30 to 110; shifting the latest
  row there would not break it, the `r` at 100 restoring the value the
  post-slice `u` replays).
- Everything else holds: the history operations (`drop_events`,
  `freeze_series`, `shift_sim_time` `collide` and `swap`), `null_cells` and
  `mutate_cells` on a tracked records cell (a deactivated row's included,
  its `r` keeping the lifecycle) and `insert_rows` declare C6, C11, C13,
  C19 or none, and `distort_intervals` `gap` and `overlap` declare `none`.

Every case declares at least one defect, so no case passes vacuously.
"""

from __future__ import annotations

import copy
from itertools import combinations
from typing import TYPE_CHECKING

import pytest
import yaml
from _support.corrupt_runs import (
    copy_record,
    insert_phantom,
    mutate_cell,
    null_cell,
)
from _support.notices import discard_notice_sink
from derivations._tape_end_bundles import TAPE_END_BUNDLES

from fabulexa_forge.cli import cmd_corrupt
from fabulexa_forge.corrupters.manifest import DefectManifest
from fabulexa_forge.derivations.guard import branch_slice_at
from fabulexa_forge.playback import open_emit, open_playback
from fabulexa_forge.playback.types import RecordAtom

from ._golden_cases import (
    DEACTIVATED_TRACKED_CELL,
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
    from collections.abc import Mapping
    from pathlib import Path

    from fabulexa_forge.corrupters.manifest import ManifestDefect
    from fabulexa_forge.playback import PlaybackEvent
    from fabulexa_forge.reader.sidecar import Sidecar

#: A broken row: a membership row (owner kind, property, record_id,
#: join_index) or a records row (kind, record_id).
_Row = tuple[str, ...]

#: The check an inverted interval breaks.
_INTERVAL_INTEGRITY = "C10"

#: The defect class of a copied row; on a records table, a duplicated record.
_DUPLICATE_ROW = "duplicate_row"

#: The defect class of a moved `history` row.
_SHIFTED_EVENT_TIME = "shifted_event_time"

_FIXTURES = {fixture.name: fixture for fixture in FIXTURES}

#: The history operations: each declares defects, none of them C10.
_HISTORY_OPERATIONS: dict[str, dict[str, object]] = {
    "drop_events": {"kind": "drop_events"},
    "freeze_series": {"kind": "freeze_series", "cut": "after_first"},
    "collide": {"kind": "shift_sim_time", "shift": {"kind": "collide"}},
    "swap": {"kind": "shift_sim_time", "shift": {"kind": "swap"}},
}

#: (fixture, membership table, `distort_intervals` mode): tables whose
#: intervals each mode lands on. Only `left_before_join` breaks the algebra.
_INTERVAL_CASES = (
    ("golden_scenario", "membership__room__capacity__holders", "left_before_join"),
    ("spanning", "membership__engine__queue__waiters", "left_before_join"),
    ("bed_world", "membership__team__capacity__holders", "left_before_join"),
    ("spanning", "membership__courier__capacity__holders", "gap"),
    ("bed_world", "membership__team__capacity__holders", "overlap"),
)
_BREAKING_MODE = "left_before_join"

#: (case id, fixture, operation, breaks): the tape's-end operations, each
#: on one row, and whether the algebra breaks on it. Spanning's tracked-cell
#: and post-slice operations are the tape's-end bundles' (o01's
#: `state__fulfilment`).
_TAPE_END_CASES: tuple[tuple[str, str, Mapping[str, object], bool], ...] = (
    ("null_cells", "spanning", TAPE_END_BUNDLES["null"][0], False),
    ("mutate_cells", "spanning", TAPE_END_BUNDLES["mutated"][0], False),
    ("insert_rows", "spanning", insert_phantom("records__order", "o01"), False),
    (
        "null_cells_deactivated",
        "golden_scenario",
        null_cell(*DEACTIVATED_TRACKED_CELL),
        False,
    ),
    (
        "mutate_cells_deactivated",
        "golden_scenario",
        mutate_cell(*DEACTIVATED_TRACKED_CELL, {"kind": "sentinel", "value": "lost"}),
        False,
    ),
    (
        "insert_rows",
        "golden_scenario",
        insert_phantom("records__room", "p2"),
        False,
    ),
    ("duplicate_rows", "spanning", copy_record("records__order", "o01"), True),
    ("post_slice_offset", "spanning", TAPE_END_BUNDLES["post_slice"][0], True),
)

_CASES = (
    [
        pytest.param(
            fixture,
            {**op, "target": {"table": "history"}, "amount": {"rate": 0.5}},
            False,
            id=f"{fixture}-{name}",
        )
        for fixture in ("golden_scenario", "spanning")
        for name, op in _HISTORY_OPERATIONS.items()
    ]
    + [
        pytest.param(
            fixture,
            {
                "kind": "distort_intervals",
                "target": {"table": table},
                "mode": mode,
                "amount": {"rate": 1.0},
            },
            mode == _BREAKING_MODE,
            id=f"{fixture}-{mode}-{table}",
        )
        for fixture, table, mode in _INTERVAL_CASES
    ]
    + [
        pytest.param(fixture, operation, breaks, id=f"{fixture}-{name}")
        for name, fixture, operation, breaks in _TAPE_END_CASES
    ]
)


@pytest.fixture(scope="module")
def clean_emits(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Each fixture's clean emit, built once per module."""
    root = tmp_path_factory.mktemp("clean")
    names = {"golden_scenario", "spanning", "bed_world"}
    return {name: _FIXTURES[name].build(root / name) for name in names}


def _corrupt(clean: Path, operation: Mapping[str, object], root: Path) -> Path:
    """The corrupted copy of `clean` under one operation."""
    config = root / "corrupt.yaml"
    entry = {"name": "op", **operation}
    config.write_text(
        yaml.safe_dump({"seed": 7, "operations": [entry]}), encoding="utf-8"
    )
    out = root / "corrupted"
    assert cmd_corrupt(clean, config, out) == 0
    return out


def _declared_row(
    defect: ManifestDefect, sidecar: Sidecar, slice_at: int
) -> _Row | None:
    """The row `defect` declares the algebra breaking on, or None: a C10
    membership row, a duplicated record, a `history` row shifted past
    `slice_at` (its record)."""
    location = defect.location
    assert location.kind != "column"
    keys = dict(location.row.keys)
    table = sidecar.table(location.table)
    if _INTERVAL_INTEGRITY in defect.impact:
        assert table.record_kind is not None and table.property is not None
        return (
            table.record_kind,
            table.property,
            str(keys["record_id"]),
            str(keys["join_index"]),
        )
    if defect.defect_class == _DUPLICATE_ROW and table.category == "records":
        assert table.record_kind is not None
        return (table.record_kind, str(keys["record_id"]))
    if (
        defect.defect_class == _SHIFTED_EVENT_TIME
        and int(str(keys["sim_time"])) > slice_at
    ):
        return (str(keys["kind"]), str(keys["record_id"]))
    return None


def _declared_rows(manifest: DefectManifest, emit_dir: Path) -> set[_Row]:
    """The rows the manifest declares the algebra breaking on."""
    with open_emit(emit_dir) as emit:
        slice_at = branch_slice_at(emit.sidecar, "trunk")
        rows = {
            _declared_row(defect, emit.sidecar, slice_at) for defect in manifest.defects
        }
    return {row for row in rows if row is not None}


def _event_row(event: PlaybackEvent) -> _Row:
    """The row a replayed event applies to."""
    atom = event.atom
    if isinstance(atom, RecordAtom):
        return (atom.kind, event.record_id)
    assert event.after is not None
    join_index = str(event.after["join_index"])
    return (atom.owner_kind, atom.property_name, event.record_id, join_index)


def _broken_rows(emit_dir: Path, fixture: GoldenFixture) -> set[_Row]:
    """The rows where replaying some instant pair disagrees with the
    snapshot, a snapshot repeats a record_id, or a replayed event cannot
    apply (KeyError: a leave with no row to remove, an event of a repeated
    record_id, which the keyed state leaves out)."""
    broken: set[_Row] = set()
    with open_emit(emit_dir) as emit:
        selection = case_selection(GoldenCase(fixture, EVERY_ATOM), emit.sidecar)
        playback = open_playback(emit, selection, None, discard_notice_sink)
        instants = event_instants(e.event_sim_time for e in playback.events(None, None))
        points = ((instants[0] - 1,) if instants[0] > 0 else ()) + instants
        repeated: set[tuple[str, str | tuple[str, str | None]]] = set()
        states = {
            at: snapshot_state(playback, selection, at, repeated) for at in points
        }
        broken |= {(kind, str(record_id)) for kind, record_id in repeated}
        for t1, t2 in combinations(points, 2):
            replayed = copy.deepcopy(states[t1])
            for event in playback.events(t1 + 1, t2 + 1):
                try:
                    apply_event(replayed, event)
                except KeyError:
                    broken.add(_event_row(event))
            for atom, rows in states[t2].items():
                for key in set(rows) | set(replayed[atom]):
                    if rows.get(key) == replayed[atom].get(key):
                        continue
                    if isinstance(atom, RecordAtom):
                        assert isinstance(key, str)
                        broken.add((atom.kind, key))
                    else:
                        assert isinstance(key, tuple)
                        record_id, join_index = key
                        broken.add(
                            (
                                atom.owner_kind,
                                atom.property_name,
                                record_id,
                                str(join_index),
                            )
                        )
    return broken


@pytest.mark.parametrize(("fixture_name", "operation", "breaks"), _CASES)
def test_algebra_breaks_exactly_where_c10_is_declared(
    clean_emits: dict[str, Path],
    tmp_path: Path,
    fixture_name: str,
    operation: dict[str, object],
    breaks: bool,
) -> None:
    """The rows where replay and snapshot disagree are exactly the rows the
    manifest declares breaking C10, duplicated or shifted past `slice_at`,
    some exactly when the case breaks the algebra (none for a history
    operation, a tracked-cell defect, `insert_rows`, `gap` or `overlap`); the
    operation declared at least one defect."""
    corrupted = _corrupt(clean_emits[fixture_name], operation, tmp_path)
    manifest = DefectManifest.model_validate_json(
        (corrupted / "defects.json").read_text(encoding="utf-8")
    )
    assert manifest.defects, "the case declared no defect: it would pass vacuously"

    declared = _declared_rows(manifest, corrupted)

    assert _broken_rows(corrupted, _FIXTURES[fixture_name]) == declared
    assert bool(declared) is breaks
