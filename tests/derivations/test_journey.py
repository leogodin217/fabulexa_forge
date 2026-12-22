"""Tests for derivations.journey.build_journey_sql: dimensional.md's table
row by row, Claim 22, and derivations.md's tie rule.

The Pathway world (`write_pathway_emit`, written through `write_emit`): one
fact type, `patient`, running two lifecycles in registry order — `ed`
(`waiting` initial, `treating`, `discharged` terminal and deactivating,
`left` terminal) and `ward` (`admitted` initial, `home` terminal). The trunk
is sliced at 100:

- p1 (start, transition, re-entry): ed waiting 0 (run 1), treating 20; the
  engine re-entered treating at 40, which nets to no `history` row; never
  starts ward.
- p2 (deactivation while running): ed waiting 0, discharged 50 (deactivated
  at 50); ward admitted 30 (run 1), still running when deactivated.
- p3 (terminal open until restart): ed waiting 0, left 20, waiting 60 on
  run 2; never starts ward.
- p4 (finish-and-restart at one instant): ed waiting 0; at 40 it reaches
  `left` and starts run 2 in `waiting` — one net `history` value per instant,
  so only run__ed changes; ward admitted 0, home 30 (open to the horizon).
- p5 (late start): created at 10 with no ed state; ed waiting 30; never
  starts ward.
- p6 (the tie subject): ed waiting 0, treating 10, left 30; never starts
  ward. The `tie` bundle collides its left@30 onto 10.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from _support.corrupt_runs import collide_history, run_corrupt
from _support.emit_rows import history_row, role_elements, structural_row
from _support.sidecar_builder import (
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    write_emit,
)

from fabulexa_forge.derivations.journey import JOURNEY_COLUMNS, build_journey_sql
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

KIND = "patient"
"""The Pathway world's one type."""

REGISTRY = ("ed", "ward")
"""`types[patient].lifecycles`: the registry order."""

_FORK = "trunk"
_SEED = 5
_ORIGIN = "arrives:walk_in"
_IDS = ("p1", "p2", "p3", "p4", "p6", "p5")
"""Every patient in creation order."""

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

_WARD = LifecycleDecl(
    name="ward",
    initial_state="admitted",
    states=(
        StateDecl("admitted"),
        StateDecl("home", terminal=True, deactivates_record=False),
    ),
    roles=(),
)

_PATIENT = TypeDecl(
    name=KIND,
    role="fact",
    origins=(OriginDecl(_ORIGIN, "arrives", name="walk_in"),),
    lifecycles=REGISTRY,
    element_columns={"roles__bound": role_elements(), "roles__output": role_elements()},
)

_Cells = tuple[str | None, int, int | None]
"""One lifecycle's (state, run, entered) records cells."""

_NEVER: _Cells = (None, 0, None)


def _patient_row(
    record_id: str,
    created: int,
    last_mutation: int,
    lifecycle_cells: tuple[_Cells, _Cells],
    deactivated_at: int | None,
) -> dict[str, object]:
    """One patient's records row at the tape's end; `lifecycle_cells` are
    ed's then ward's cells; record_index follows `_IDS`."""
    row = structural_row(
        record_id,
        _IDS.index(record_id),
        created,
        last_mutation,
        _ORIGIN,
        _IDS.index(record_id),
    )
    row["active"] = deactivated_at is None
    row["deactivated_at"] = deactivated_at
    for lifecycle, (state, run, entered) in zip(REGISTRY, lifecycle_cells, strict=True):
        row[f"prop__state__{lifecycle}"] = state
        row[f"prop__run__{lifecycle}"] = run
        row[f"prop__entered__{lifecycle}"] = entered
    return row


_ROWS = [
    _patient_row("p1", 0, 20, (("treating", 1, 20), _NEVER), None),
    _patient_row("p2", 0, 50, (("discharged", 1, 50), ("admitted", 1, 30)), 50),
    _patient_row("p3", 0, 60, (("waiting", 2, 60), _NEVER), None),
    _patient_row("p4", 0, 40, (("waiting", 2, 40), ("home", 1, 30)), None),
    _patient_row("p5", 10, 30, (("waiting", 1, 30), _NEVER), None),
    _patient_row("p6", 0, 30, (("left", 1, 30), _NEVER), None),
]


_HistoryEntry = tuple[str, str, int, str | None]
"""(record_id, property, sim_time, value)."""


def _step(
    record_id: str, lifecycle: str, at: int, state: str | None, run: int
) -> list[_HistoryEntry]:
    """One lifecycle series' state and run history rows at `at`: a creation
    seed (run 0 and no state for a lifecycle not started) or a start."""
    return [
        (record_id, f"state__{lifecycle}", at, state),
        (record_id, f"run__{lifecycle}", at, str(run)),
    ]


_HISTORY: list[_HistoryEntry] = [
    *_step("p1", "ed", 0, "waiting", 1),
    ("p1", "state__ed", 20, "treating"),
    *_step("p1", "ward", 0, None, 0),
    *_step("p2", "ed", 0, "waiting", 1),
    ("p2", "state__ed", 50, "discharged"),
    *_step("p2", "ward", 0, None, 0),
    *_step("p2", "ward", 30, "admitted", 1),
    *_step("p3", "ed", 0, "waiting", 1),
    ("p3", "state__ed", 20, "left"),
    *_step("p3", "ed", 60, "waiting", 2),
    *_step("p3", "ward", 0, None, 0),
    *_step("p4", "ed", 0, "waiting", 1),
    ("p4", "run__ed", 40, "2"),
    *_step("p4", "ward", 0, "admitted", 1),
    ("p4", "state__ward", 30, "home"),
    *_step("p5", "ed", 10, None, 0),
    *_step("p5", "ed", 30, "waiting", 1),
    *_step("p5", "ward", 10, None, 0),
    *_step("p6", "ed", 0, "waiting", 1),
    ("p6", "state__ed", 10, "treating"),
    ("p6", "state__ed", 30, "left"),
    *_step("p6", "ward", 0, None, 0),
]
"""Every tracked series, creation seeds included."""


def write_pathway_emit(dest: Path) -> Path:
    """Write the Pathway world (module docstring) into `dest`, an existing
    directory.

    Returns:
        `dest`.
    """
    write_emit(
        dest,
        types=(_PATIENT,),
        lifecycles=(_ED, _WARD),
        rows={
            f"records__{KIND}": _ROWS,
            "history": [
                history_row(KIND, record_id, prop, sim_time, value)
                for record_id, prop, sim_time, value in _HISTORY
            ],
        },
        branches=[
            {"fork_path": _FORK, "parent": None, "slice_at": 100, "replication": ""}
        ],
    )
    return dest


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The clean Pathway world and its `tie` bundle."""
    root = tmp_path_factory.mktemp("journey")
    clean = root / "clean"
    clean.mkdir()
    write_pathway_emit(clean)
    return {
        "clean": clean,
        "tie": run_corrupt(
            clean,
            [collide_history(KIND, "p6", "state__ed", "left")],
            root / "tie",
            _SEED,
        ),
    }


# --- Helpers ---------------------------------------------------------------

_Row = tuple[str, str, str, int, int, int | None]
"""(record_id, lifecycle, state, run, sim_time, lead_sim_time)."""


def journey(emit_dir: Path, lifecycles: tuple[str, ...]) -> list[dict[str, Any]]:
    """The journey relation over `lifecycles`, each row keyed by column: the
    arms' rows concatenated, each arm in its own (unspecified) order."""
    with open_emit(emit_dir) as emit:
        arms = build_journey_sql(
            emit.sidecar, _FORK, KIND, lifecycles, reconcile_at=None
        )
        return [
            dict(zip(JOURNEY_COLUMNS, row, strict=True))
            for arm in arms
            for row in emit.query(arm, ())
        ]


def registry_ordered(rows: list[dict[str, Any]]) -> list[_Row]:
    """`rows` as `_Row`s in a canonical comparison order — (record_id, the
    lifecycle's registry position, sim_time, run) — then, for a corrupted
    tie's repeated key, the closed interval before the open one. The
    relation itself carries no order; the dimensional grain orders it."""
    keyed = sorted(
        rows,
        key=lambda row: (
            row["record_id"],
            REGISTRY.index(row["lifecycle"]),
            row["sim_time"],
            row["run"],
            row["lead_sim_time"] is None,
            row["lead_sim_time"] or 0,
        ),
    )
    return [
        (
            row["record_id"],
            row["lifecycle"],
            row["state"],
            row["run"],
            row["sim_time"],
            row["lead_sim_time"],
        )
        for row in keyed
    ]


def rows_of(emit_dir: Path, record_id: str, lifecycle: str) -> list[_Row]:
    """One record's rows of one lifecycle, over both lifecycles' relation."""
    return [
        row
        for row in registry_ordered(journey(emit_dir, REGISTRY))
        if row[0] == record_id and row[1] == lifecycle
    ]


# --- Doc § 8's condition table ---------------------------------------------


def test_never_started_lifecycle_yields_no_row(bundles: dict[str, Path]) -> None:
    """A record that never starts Li has no Li row: its run-0 span is not a
    journey (Claim 22)."""
    assert rows_of(bundles["clean"], "p1", "ward") == []


def test_start_opens_a_row_in_the_first_state_on_run_one(
    bundles: dict[str, Path],
) -> None:
    """Li starting at t opens a row from t in the first state, run 1; the
    record's run-0 span before it makes no row."""
    assert rows_of(bundles["clean"], "p5", "ed") == [
        ("p5", "ed", "waiting", 1, 30, None)
    ]


def test_transition_ends_the_row_and_opens_the_next_on_the_same_run(
    bundles: dict[str, Path],
) -> None:
    """A transition to a different state at t ends the current row at t and
    opens one in the new state at t, same run; re-entering the held state
    (no `history` row) draws no boundary."""
    assert rows_of(bundles["clean"], "p1", "ed") == [
        ("p1", "ed", "waiting", 1, 0, 20),
        ("p1", "ed", "treating", 1, 20, None),
    ]


def test_terminal_state_stays_open_until_restart(bundles: dict[str, Path]) -> None:
    """A terminal state's row stays open until Li starts again; run k+1
    opens where run k's row ends."""
    assert rows_of(bundles["clean"], "p3", "ed") == [
        ("p3", "ed", "waiting", 1, 0, 20),
        ("p3", "ed", "left", 1, 20, 60),
        ("p3", "ed", "waiting", 2, 60, None),
    ]


def test_terminal_state_stays_open_to_the_horizon(bundles: dict[str, Path]) -> None:
    """A terminal state never restarted stays open (lead_sim_time NULL)."""
    assert rows_of(bundles["clean"], "p4", "ward") == [
        ("p4", "ward", "admitted", 1, 0, 30),
        ("p4", "ward", "home", 1, 30, None),
    ]


def test_restart_at_one_instant_opens_a_new_run_row_with_the_same_state(
    bundles: dict[str, Path],
) -> None:
    """Finish-and-restart at one instant: the run-k+1 row opens at t though
    the state value repeats; the zero-length terminal row has no `history`
    row and so no journey row (Claim 22)."""
    assert rows_of(bundles["clean"], "p4", "ed") == [
        ("p4", "ed", "waiting", 1, 0, 40),
        ("p4", "ed", "waiting", 2, 40, None),
    ]


def test_deactivation_while_running_leaves_the_last_row_open(
    bundles: dict[str, Path],
) -> None:
    """A record deactivated while Li runs keeps Li's last row open
    (lead_sim_time NULL), as every interval grain does."""
    assert rows_of(bundles["clean"], "p2", "ward") == [
        ("p2", "ward", "admitted", 1, 30, None)
    ]


def test_every_row_has_a_state_on_run_one_or_more(bundles: dict[str, Path]) -> None:
    """Only run >= 1 intervals are rows: no run-0 span, no NULL state, on the
    sole branch."""
    rows = journey(bundles["clean"], REGISTRY)
    assert rows
    assert {row["fork_path"] for row in rows} == {_FORK}
    assert min(row["run"] for row in rows) >= 1
    assert all(row["state"] is not None for row in rows)


def test_lifecycles_union_in_registry_order_whatever_the_list_order(
    bundles: dict[str, Path],
) -> None:
    """Both lifecycles' arms are unioned; the relation is the same whatever
    the order the lifecycles are listed in, and the registry order lays it
    out (Claim 22)."""
    with open_emit(bundles["clean"]) as emit:
        assert emit.sidecar.types()[KIND].lifecycles == REGISTRY
    listed = registry_ordered(journey(bundles["clean"], REGISTRY))
    reversed_list = registry_ordered(journey(bundles["clean"], REGISTRY[::-1]))
    assert reversed_list == listed
    assert listed == [
        ("p1", "ed", "waiting", 1, 0, 20),
        ("p1", "ed", "treating", 1, 20, None),
        ("p2", "ed", "waiting", 1, 0, 50),
        ("p2", "ed", "discharged", 1, 50, None),
        ("p2", "ward", "admitted", 1, 30, None),
        ("p3", "ed", "waiting", 1, 0, 20),
        ("p3", "ed", "left", 1, 20, 60),
        ("p3", "ed", "waiting", 2, 60, None),
        ("p4", "ed", "waiting", 1, 0, 40),
        ("p4", "ed", "waiting", 2, 40, None),
        ("p4", "ward", "admitted", 1, 0, 30),
        ("p4", "ward", "home", 1, 30, None),
        ("p5", "ed", "waiting", 1, 30, None),
        ("p6", "ed", "waiting", 1, 0, 10),
        ("p6", "ed", "treating", 1, 10, 30),
        ("p6", "ed", "left", 1, 30, None),
    ]


# --- Doc § 11 ----------------------------------------------------------------


def test_corrupted_tie_gives_a_zero_length_interval(bundles: dict[str, Path]) -> None:
    """A same-instant tie shows as a zero-length interval before the
    winner's, and the natural key (record_id, lifecycle, run, sim_time)
    repeats."""
    assert rows_of(bundles["tie"], "p6", "ed") == [
        ("p6", "ed", "waiting", 1, 0, 10),
        ("p6", "ed", "treating", 1, 10, 10),
        ("p6", "ed", "left", 1, 10, None),
    ]
