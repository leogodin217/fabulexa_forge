"""The Evidence world and its state splits, shared by the selection-aware
fold tests, the state-split stream tests and stream seek (state-selection.md).

The Evidence world (`write_evidence_emit`, written through `write_emit`) is
the design doc's spike fixture: one fact type, `patient`, running one
lifecycle `ed` (`waiting` initial, `treating`, `discharged` terminal and
deactivating, `left` terminal) beside a tracked author property `bed`. The
trunk is sliced at 100:

- e1 (deactivating terminal): waiting 0, treating 20, discharged 50
  (deactivated at 50); bed b1 0, b2 30.
- e2 (late start): created at 0 with no state; waiting 30, treating 60;
  bed b3 0, b4 70.
- e3 (re-entry): waiting 0, treating 10, waiting 40, treating 80; bed b5 0.
- e4 (run restart): waiting 0, left 20, waiting 50 on run 2; bed b6 0.
- e5 (never started): created at 10, no state ever; bed b7 10.

The splits (`SPLIT_STREAMS`, `SPLIT_SOURCE`) divide `patient` by `ed` into
waiting and every other state or none; `build_split_bundles` writes the
clean world beside a corrupted bundle carrying a same-instant tie (e2's
treating@60 collided onto its waiting@30, tie-order winner treating) and
tape's-end cells that disagree with `history` (e3 waiting, e4 treating, e5
left, e2's bed b9), each closing with an `r`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.corrupt_runs import collide_history, hand_edited, run_corrupt
from _support.emit_rows import history_row, role_elements, structural_row
from _support.sidecar_builder import (
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    prop_column,
    write_emit,
)
from _support.state_split_compare import event_horizons
from fabulexa_forge.anchor import resolve_effective_anchor

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.exporters.streaming.types import StreamEvent
    from fabulexa_forge.reader.emit import Emit

KIND = "patient"
"""The Evidence world's one type."""

SLICE_AT = 100
"""The trunk's `slice_at`: the tape's end."""

STATE = "state__ed"
"""The lifecycle's state property."""

STATE_COLUMN = f"prop__{STATE}"
"""Its records column."""

BED = "bed"
"""The tracked author property."""

FORK = "trunk"
"""The sole branch."""

_ORIGIN = "arrives:walk_in"

RECORD_IDS = ("e1", "e2", "e3", "e4", "e5")
"""The patients, in record_index order."""


_ED = LifecycleDecl(
    name="ed",
    initial_state="waiting",
    states=(
        StateDecl("waiting"),
        StateDecl("treating"),
        StateDecl("discharged", terminal=True, deactivates_record=True),
        StateDecl("left", terminal=True, deactivates_record=False),
    ),
    roles=(),
)

_PATIENT = TypeDecl(
    name=KIND,
    role="fact",
    origins=(OriginDecl(_ORIGIN, "arrives", name="walk_in"),),
    properties=(
        prop_column(
            f"prop__{BED}", "VARCHAR", history_tracked=True, temporal_class="tracked"
        ),
    ),
    lifecycles=("ed",),
    element_columns={"roles__bound": role_elements(), "roles__output": role_elements()},
)


def _patient_row(
    record_id: str,
    created: int,
    last_mutation: int,
    ed: tuple[str | None, int, int | None],
    bed: str,
    deactivated_at: int | None,
) -> dict[str, object]:
    """One patient's records row at the tape's end; `ed` is the lifecycle's
    (state, run, entered) cells; record_index follows `RECORD_IDS`."""
    row = structural_row(
        record_id,
        RECORD_IDS.index(record_id),
        created,
        last_mutation,
        _ORIGIN,
        RECORD_IDS.index(record_id),
    )
    state, run, entered = ed
    row["active"] = deactivated_at is None
    row["deactivated_at"] = deactivated_at
    row[f"prop__{BED}"] = bed
    row[STATE_COLUMN] = state
    row["prop__run__ed"] = run
    row["prop__entered__ed"] = entered
    return row


ROWS = [
    _patient_row("e1", 0, 50, ("discharged", 1, 50), "b2", 50),
    _patient_row("e2", 0, 70, ("treating", 1, 60), "b4", None),
    _patient_row("e3", 0, 80, ("treating", 1, 80), "b5", None),
    _patient_row("e4", 0, 50, ("waiting", 2, 50), "b6", None),
    _patient_row("e5", 10, 10, (None, 0, None), "b7", None),
]


_HISTORY: list[tuple[str, str, int, str | None]] = [
    ("e1", STATE, 0, "waiting"),
    ("e1", "run__ed", 0, "1"),
    ("e1", BED, 0, "b1"),
    ("e1", STATE, 20, "treating"),
    ("e1", BED, 30, "b2"),
    ("e1", STATE, 50, "discharged"),
    ("e2", STATE, 0, None),
    ("e2", "run__ed", 0, "0"),
    ("e2", BED, 0, "b3"),
    ("e2", STATE, 30, "waiting"),
    ("e2", "run__ed", 30, "1"),
    ("e2", STATE, 60, "treating"),
    ("e2", BED, 70, "b4"),
    ("e3", STATE, 0, "waiting"),
    ("e3", "run__ed", 0, "1"),
    ("e3", BED, 0, "b5"),
    ("e3", STATE, 10, "treating"),
    ("e3", STATE, 40, "waiting"),
    ("e3", STATE, 80, "treating"),
    ("e4", STATE, 0, "waiting"),
    ("e4", "run__ed", 0, "1"),
    ("e4", BED, 0, "b6"),
    ("e4", STATE, 20, "left"),
    ("e4", STATE, 50, "waiting"),
    ("e4", "run__ed", 50, "2"),
    ("e5", STATE, 10, None),
    ("e5", "run__ed", 10, "0"),
    ("e5", BED, 10, "b7"),
]
"""(record_id, property, sim_time, value): every tracked series, creation
seeds included."""


def write_evidence_emit(dest: Path) -> Path:
    """Write the Evidence world (module docstring) into `dest`, an existing
    directory.

    Returns:
        `dest`.
    """
    write_emit(
        dest,
        types=(_PATIENT,),
        lifecycles=(_ED,),
        rows={
            f"records__{KIND}": ROWS,
            "history": [
                history_row(KIND, record_id, prop, sim_time, value)
                for record_id, prop, sim_time, value in _HISTORY
            ],
        },
        branches=[
            {
                "fork_path": FORK,
                "parent": None,
                "slice_at": SLICE_AT,
                "replication": "",
            }
        ],
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            }
        },
    )
    return dest


SPLIT_STREAMS = """
content: state-changes
streams:
  - name: waiting
    kind: patient
    properties: [bed]
    state: {ed: [waiting]}
  - name: elsewhere
    kind: patient
    properties: [bed]
    state: {ed: {not_in: [waiting]}}
"""
"""Two topics splitting `patient` by `ed`: waiting, and every other state or
none."""

SPLIT_SOURCE = """
title: Test export
mode: source
source:
  tables:
    - {name: waiting_rows, kind: patient, state: {ed: [waiting]}}
    - {name: elsewhere_rows, kind: patient, state: {ed: {not_in: [waiting]}}}
"""
"""The same two splits as source state tables (no `keys`: `id` is
`record_id`)."""

SPLITS = {"waiting": "waiting_rows", "elsewhere": "elsewhere_rows"}
"""Topic -> the source state table of the same split."""

_TAPE_END_EDITS = tuple(
    f'UPDATE "records__{KIND}" SET "{column}" = \'{value}\''
    f" WHERE \"record_id\" = '{record_id}'"
    for record_id, column, value in (
        ("e3", STATE_COLUMN, "waiting"),
        ("e4", STATE_COLUMN, "treating"),
        ("e5", STATE_COLUMN, "left"),
        ("e2", f"prop__{BED}", "b9"),
    )
)
"""Cells disagreeing with `history` at the tape's end: e3 enters waiting by
its `r`, e4 leaves it, e5 (never started) and e2 (a bed edit) stay in
`elsewhere`."""


def build_split_bundles(root: Path) -> dict[str, Path]:
    """Write the clean Evidence world and its corrupted bundle (a tie and an
    `r`) under `root`, an existing empty directory.

    Returns:
        `clean` and `corrupted` -> the bundle directory.
    """
    clean = root / "clean"
    clean.mkdir()
    write_evidence_emit(clean)
    tie = run_corrupt(
        clean, [collide_history(KIND, "e2", STATE, "treating")], root / "tie", 1
    )
    return {
        "clean": clean,
        "corrupted": hand_edited(tie, root / "corrupted", _TAPE_END_EDITS),
    }


def emit_anchor(emit: Emit) -> EffectiveAnchor:
    """The emit's own `runtime` anchor."""
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    assert anchor is not None, "the Evidence world declares a runtime block"
    return anchor


def every_horizon(events: list[StreamEvent]) -> list[int]:
    """Every instant of the Evidence tape (each a multiple of 10, the tape's
    end included) and every instant an event lands on, ascending."""
    return sorted(
        set(event_horizons(events, SLICE_AT)) | set(range(0, SLICE_AT + 1, 10))
    )
