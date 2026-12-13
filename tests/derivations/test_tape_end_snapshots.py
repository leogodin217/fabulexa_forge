"""Claim 15 in the derivations: snapshots at the tape's end read the records
cells (design doc `docs/architecture/pending/defects-visible-in-every-mode.md`
§ Mechanism 3, Snapshots; sprint decisions 2-4).

Both state-at entry points and the truncated presenter, over the spanning
fixture's tape's-end bundles (`_tape_end_bundles`): past `slice_at` (100) a
corrupted tracked cell reads as the cell; at or before it, `history`'s as-of.
The presenter's `marked` bundle is `null` with o01's `ref_index__customer`
cell hand-set to 7 (`mismatch_index`; its customer k01 holds record_index 0).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from fabulexa_forge.derivations.state_at import build_state_at_end_sql
from fabulexa_forge.derivations.truncated_tape import (
    build_truncated_records_sql,
    open_truncated_tape,
)
from fabulexa_forge.reader.emit import open_emit

from ._tape_end_bundles import (
    DRIFTED,
    MISMATCHED_INDEX,
    MUTATED_CELL,
    SLICE_AT,
    STATE,
    STATE_COLUMN,
    mismatch_index,
    o01_value,
    state_at_o01,
    write_tape_end_bundles,
)

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.conformant_emits

_CORRUPTED_CELLS: tuple[tuple[str, str | None], ...] = (
    ("null", None),
    ("mutated", MUTATED_CELL),
)
"""Bundle name -> o01's corrupted `STATE_COLUMN` cell."""


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The clean spanning fixture, its `null`, `mutated` and `drifted`
    bundles, and `marked` (see the module docstring)."""
    root = tmp_path_factory.mktemp("tape_end")
    written = write_tape_end_bundles(root, ("null", "mutated", "drifted"))
    written["marked"] = mismatch_index(written["null"], root / "marked")
    return written


def state_at_end_o01(emit_dir: Path, prop: str) -> object:
    """o01's `prop` under `build_state_at_end_sql`."""
    with open_emit(emit_dir) as emit:
        sql = build_state_at_end_sql(
            emit.sidecar,
            "trunk",
            "order",
            frozenset({prop}),
            record_identity=(),
            index_cells=False,
        )
        return o01_value(emit.query(sql, ()))


def presented_o01(emit_dir: Path, at_sim_time: int) -> tuple[object, object]:
    """o01's presented (`STATE_COLUMN`, `ref_index__customer`) under
    `build_truncated_records_sql` at `at_sim_time`."""
    with open_emit(emit_dir) as emit:
        sql = build_truncated_records_sql(emit.sidecar, "trunk", "order", at_sim_time)
        (row,) = emit.query(
            f'SELECT "{STATE_COLUMN}", "ref_index__customer" FROM ({sql}) AS "_t"'
            " WHERE \"record_id\" = 'o01'",
            (),
        )
    return row[0], row[1]


@pytest.mark.parametrize(("bundle", "cell"), _CORRUPTED_CELLS)
def test_state_at_end_reads_the_corrupted_cell(
    bundles: dict[str, Path], bundle: str, cell: str | None
) -> None:
    """`build_state_at_end_sql` renders o01's corrupted cell, not `delivered`."""
    assert state_at_end_o01(bundles[bundle], STATE) == cell


@pytest.mark.parametrize(("bundle", "cell"), _CORRUPTED_CELLS)
def test_state_at_past_slice_reads_the_corrupted_cell(
    bundles: dict[str, Path], bundle: str, cell: str | None
) -> None:
    """`build_state_at_sql` at `slice_at + 1` renders o01's corrupted cell."""
    assert state_at_o01(bundles[bundle], STATE, SLICE_AT + 1) == cell


@pytest.mark.parametrize("bundle", [name for name, _ in _CORRUPTED_CELLS])
def test_state_at_up_to_slice_reads_history(
    bundles: dict[str, Path], bundle: str
) -> None:
    """At the horizon `slice_at` (exclusive: rows `< slice_at`, so the tape
    up to its end) and at 50, `build_state_at_sql` renders the `history`
    as-of, not the cell."""
    assert state_at_o01(bundles[bundle], STATE, SLICE_AT) == "delivered"
    assert state_at_o01(bundles[bundle], STATE, 50) == "dispatched"


def test_drifted_tracked_column_reads_its_cell_at_the_end(
    bundles: dict[str, Path],
) -> None:
    """A tracked column renamed by `schema_drift` has no series: the tape's end
    reads its cell (`delivered`), a horizon before it reads NULL."""
    assert state_at_end_o01(bundles["drifted"], DRIFTED) == "delivered"
    assert state_at_o01(bundles["drifted"], DRIFTED, SLICE_AT + 1) == "delivered"
    assert state_at_o01(bundles["drifted"], DRIFTED, 50) is None


@pytest.mark.parametrize("at_sim_time", [SLICE_AT, SLICE_AT + 50])
def test_presenter_at_or_past_slice_is_the_identity(
    bundles: dict[str, Path], at_sim_time: int
) -> None:
    """At T >= `slice_at` the presenter shows o01's corrupted tracked cell
    and its hand-mismatched `ref_index__customer` cell verbatim."""
    assert presented_o01(bundles["marked"], at_sim_time) == (None, MISMATCHED_INDEX)


def test_presenter_below_slice_derives_from_history(
    bundles: dict[str, Path],
) -> None:
    """At T = `slice_at - 1` the presenter shows the `history` as-of and the
    translated index (k01's record_index 0)."""
    assert presented_o01(bundles["marked"], SLICE_AT - 1) == ("delivered", 0)


@pytest.mark.parametrize(
    ("at_sim_time", "tape_end"),
    [(SLICE_AT - 1, None), (SLICE_AT, SLICE_AT), (SLICE_AT + 50, SLICE_AT)],
)
def test_truncated_tape_end_is_slice_at_from_slice_at_on(
    bundles: dict[str, Path], at_sim_time: int, tape_end: int | None
) -> None:
    """`open_truncated_tape(...).tape_end` is `slice_at` at T >= `slice_at`
    and None below it."""
    with open_emit(bundles["clean"]) as emit:
        tape = open_truncated_tape(emit.sidecar, "trunk", at_sim_time)
    assert tape.tape_end == tape_end
