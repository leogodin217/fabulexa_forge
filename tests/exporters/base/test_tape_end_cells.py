"""Claim 15 in base: past `slice_at` base reads the records cells (design doc
`docs/architecture/derivations.md` § The tape's end and reconciliation).

Over the spanning fixture's tape's-end bundles (`derivations._tape_end_bundles`,
`slice_at` 100; o01's `state__fulfilment` series `placed@5, dispatched@30,
delivered@60`): base at the tape's end, at `slice_at: T` with `T >= 100`, and
in a drip window whose end passes 100 renders o01's corrupted cell (`null`:
NULL, `mutated`: `lost`), and at `slice_at: 50` the `history` as-of
`dispatched`. On `mismatched`, the clean fixture with o01's
`ref_index__customer` cell hand-set to 7 (unmarked: no corrupt run wrote it),
`customer_key` is that cell past `slice_at` (a cell site) and k01's own
record_index 0 at 50 (a translated site).
"""

from __future__ import annotations

import csv
from typing import TYPE_CHECKING

import pytest
from _support.notices import discard_notice_sink
from derivations._tape_end_bundles import (
    MISMATCHED_INDEX,
    MUTATED_CELL,
    SLICE_AT,
    STATE_COLUMN,
    mismatch_index,
    write_tape_end_bundles,
)

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.base.engine import export_base
from fabulexa_forge.incremental.driver import export_window
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

_EARLY_SLICE = 50
"""A `slice_at` before the tape's end: o01's as-of is `dispatched`."""

_PAST_SLICE_WINDOW = Window(index=None, start_ns=80, end_ns=120, label="w80")
"""A drip window whose end horizon passes `slice_at`."""

_PAST_SLICE = (
    "tape_end",
    f"slice_at_{SLICE_AT}",
    f"slice_at_{SLICE_AT + 50}",
    "window_80_120",
)
"""The renders at or past the tape's end: the one-shot, `slice_at: 100` and
`slice_at: 150`, and `_PAST_SLICE_WINDOW`."""

_CORRUPTED_CELLS = (("null", ""), ("mutated", MUTATED_CELL))
"""Bundle -> o01's corrupted cell as base's CSV writes it (NULL is empty)."""


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The clean spanning fixture, its `null` and `mutated` bundles and
    `mismatched` (see the module docstring)."""
    root = tmp_path_factory.mktemp("base_tape_end")
    written = write_tape_end_bundles(root, ("null", "mutated"))
    written["mismatched"] = mismatch_index(written["clean"], root / "mismatched")
    return written


def export_order(bundle: Path, out: Path, render: str) -> dict[str, str]:
    """o01's row of base's `order.csv` under `render`: `tape_end` (no
    `slice_at`), `slice_at_<T>`, or `window_80_120`.

    Args:
        bundle: The bundle to export.
        out: The output directory (must not exist).
        render: The render's name.

    Returns:
        o01's row, column -> CSV text.
    """
    with open_emit(bundle) as emit:
        if render.startswith("window_"):
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            export_window(
                emit,
                ExportConfig(title="Test export", mode="base"),
                out,
                "csv",
                anchor,
                _PAST_SLICE_WINDOW,
                None,
                notice_sink=discard_notice_sink,
                overlay=None,
                supplements=(),
            )
        else:
            out.mkdir()
            raw: dict[str, object] = {"title": "Test export", "mode": "base"}
            if render != "tape_end":
                raw["base"] = {"slice_at": int(render.removeprefix("slice_at_"))}
            export_base(
                emit,
                ExportConfig.model_validate(raw),
                out,
                "csv",
                None,
                discard_notice_sink,
                None,
            )
    with (out / "order.csv").open(encoding="utf-8", newline="") as handle:
        (row,) = [row for row in csv.DictReader(handle) if row["id"] == "o01"]
    return row


@pytest.mark.parametrize("render", _PAST_SLICE)
@pytest.mark.parametrize(("bundle", "cell"), _CORRUPTED_CELLS)
def test_past_slice_renders_the_corrupted_cell(
    bundles: dict[str, Path], tmp_path: Path, bundle: str, cell: str, render: str
) -> None:
    """At or past the tape's end o01's tracked column is its records cell,
    not `history`'s `delivered`."""
    row = export_order(bundles[bundle], tmp_path / "out", render)

    assert row[STATE_COLUMN] == cell


@pytest.mark.parametrize("bundle", ["null", "mutated"])
def test_slice_before_the_tapes_end_renders_the_as_of(
    bundles: dict[str, Path], tmp_path: Path, bundle: str
) -> None:
    """At `slice_at: 50` o01's tracked column is `history`'s as-of."""
    row = export_order(bundles[bundle], tmp_path / "out", f"slice_at_{_EARLY_SLICE}")

    assert row[STATE_COLUMN] == "dispatched"


@pytest.mark.parametrize(
    ("render", "key"),
    [
        *((render, str(MISMATCHED_INDEX)) for render in _PAST_SLICE),
        (f"slice_at_{_EARLY_SLICE}", "0"),
    ],
)
def test_customer_key_reads_the_ref_index_cell_past_slice_at(
    bundles: dict[str, Path], tmp_path: Path, render: str, key: str
) -> None:
    """Past `slice_at` o01's `customer_key` is its own `ref_index__customer`
    cell (a cell site, on an unmarked bundle); at 50 it is k01's own
    record_index (a translated site). Its `prop__customer` is k01 either way."""
    row = export_order(bundles["mismatched"], tmp_path / "out", render)

    assert (row["prop__customer"], row["customer_key"]) == ("k01", key)
