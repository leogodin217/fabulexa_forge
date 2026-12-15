"""Claim 15 in source: a state table compiled at or past `slice_at` reads the
records cells (design doc
`docs/architecture/derivations.md` § The tape's end and reconciliation; sprint decision 3).

Over the spanning fixture's tape's-end bundles (`derivations._tape_end_bundles`,
`slice_at` 100; o01's `state__fulfilment` series `placed@5, dispatched@30,
delivered@60`), the `orders` state table with customer keys elected
`record_index`: in a drip window whose end passes 100 and in tier 2's
`state(T)` compile at `T >= 100` (`build_source_horizon_specs`), o01's
`state__fulfilment` is its corrupted cell (`null`: NULL, `mutated`: `lost`)
and, on `mismatched` (the clean fixture with o01's `ref_index__customer` cell
hand-set to 7), its `customer` is that cell; before `slice_at` they are
`history`'s as-of and k01's own record_index 0.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.source_export import compile_source_horizon, compile_source_window
from derivations._tape_end_bundles import (
    MISMATCHED_INDEX,
    MUTATED_CELL,
    SLICE_AT,
    STATE,
    mismatch_index,
    write_tape_end_bundles,
)

from fabulexa_forge.incremental.windows import Window

if TYPE_CHECKING:
    from pathlib import Path

    from _support.source_export import SourceTables

_CONFIG: dict[str, object] = {
    "title": "Test export",
    "mode": "source",
    "source": {"tables": [{"name": "orders", "kind": "order"}]},
    "keys": {"customer": "record_index"},
}
"""One state table over `order`; `customer` references render record_index."""

_PAST_SLICE_WINDOW = Window(index=None, start_ns=80, end_ns=120, label="w80")
_EARLY_WINDOW = Window(index=None, start_ns=40, end_ns=80, label="w40")

_PAST_SLICE = ("window_80_120", f"state_{SLICE_AT}", f"state_{SLICE_AT + 50}")
"""The compiles at or past the tape's end: `_PAST_SLICE_WINDOW` and
`state(T)` at `slice_at` and past it."""

_BEFORE_SLICE: tuple[tuple[str, str], ...] = (
    ("window_40_80", "delivered"),
    (f"state_{SLICE_AT - 1}", "delivered"),
    ("state_50", "dispatched"),
)
"""The compiles before the tape's end -> o01's `history` as-of there."""

_CORRUPTED_CELLS = (("null", None), ("mutated", MUTATED_CELL))
"""Bundle -> o01's corrupted cell."""


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The clean spanning fixture, its `null` and `mutated` bundles and
    `mismatched` (see the module docstring)."""
    root = tmp_path_factory.mktemp("source_tape_end")
    written = write_tape_end_bundles(root, ("null", "mutated"))
    written["mismatched"] = mismatch_index(written["clean"], root / "mismatched")
    return written


def compile_orders(bundle: Path, compile_name: str) -> dict[str, object]:
    """o01's `orders` row under `compile_name`: `window_<start>_<end>` (one of
    the two windows) or `state_<T>` (the horizon compile at T)."""
    tables: SourceTables
    if compile_name.startswith("window_"):
        window = (
            _PAST_SLICE_WINDOW if compile_name == "window_80_120" else _EARLY_WINDOW
        )
        tables = compile_source_window(bundle, _CONFIG, window)
    else:
        at_sim_time = int(compile_name.removeprefix("state_"))
        tables = compile_source_horizon(bundle, _CONFIG, at_sim_time)
    (row,) = [row for row in tables.rows["orders"] if row["id"] == "o01"]
    return row


@pytest.mark.parametrize("compile_name", _PAST_SLICE)
@pytest.mark.parametrize(("bundle", "cell"), _CORRUPTED_CELLS)
def test_past_slice_renders_the_corrupted_cell(
    bundles: dict[str, Path], bundle: str, cell: str | None, compile_name: str
) -> None:
    """At or past the tape's end o01's tracked column is its records cell."""
    assert compile_orders(bundles[bundle], compile_name)[STATE] == cell


@pytest.mark.parametrize(("compile_name", "as_of"), _BEFORE_SLICE)
@pytest.mark.parametrize("bundle", ["null", "mutated"])
def test_before_slice_renders_the_as_of(
    bundles: dict[str, Path], bundle: str, compile_name: str, as_of: str
) -> None:
    """Before the tape's end o01's tracked column is `history`'s as-of."""
    assert compile_orders(bundles[bundle], compile_name)[STATE] == as_of


@pytest.mark.parametrize(
    ("compile_name", "key"),
    [
        *((name, MISMATCHED_INDEX) for name in _PAST_SLICE),
        *((name, 0) for name, _as_of in _BEFORE_SLICE),
    ],
)
def test_customer_reads_the_ref_index_cell_past_slice_at(
    bundles: dict[str, Path], compile_name: str, key: int
) -> None:
    """At or past the tape's end o01's `customer` is its own
    `ref_index__customer` cell (a cell site); before it, k01's own
    record_index (a translated site)."""
    assert compile_orders(bundles["mismatched"], compile_name)["customer"] == key
