"""Tier-2 shaped playback over unresolved references (design doc
`docs/architecture/pending/defects-visible-in-every-mode.md` § Mechanism 1,
The rendering, and § Notices; spec decision 16: `reference-unrenderable` is
per compile, so each `state(T)` and `window()` ask delivers its own).

The marked bundle is the presentation variant after one corrupt run, seed 1:
customer k02 deleted, `order.customer` dangled (the seed lands it on o03,
order index 1) and q02's order waiter (o03) dangled. The unmarked bundle is
the presentation variant with q02's customer waiter hand-pointed at k99,
which no record holds and no corrupt run recorded. Each ask is at 60 (`state(60)`) or over [30, 61) (`window`), before
the fixture's `slice_at` 100.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.corrupt_runs import (
    dangle_order_reference,
    dangle_waiter,
    delete_record,
    presentation_dir,
    run_corrupt,
)
from _support.notices import RecordingNoticeSink

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.notices import REFERENCE_UNRENDERABLE
from fabulexa_forge.playback.shaped import open_shaped_playback
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.playback.shaped import ShapedPlayback, ShapedTable

#: The seed whose dangles land as the module docstring says.
_SEED = 1

#: Each ask: `state(60)`, or `window(30, 61)`.
_ASKS = ("state", "window")

_RECORD_INDEX = {"customer": "record_index", "order": "record_index"}


def _ask(head: ShapedPlayback, ask: str) -> dict[str, list[dict[str, object]]]:
    """`ask`'s tables, each as rows keyed by column."""
    tables: tuple[ShapedTable, ...] = (
        head.state(60) if ask == "state" else head.window(30, 61)
    )
    return {table.name: table.table.to_pylist() for table in tables}


def _unrenderable(sink: RecordingNoticeSink) -> list[str]:
    """The sink's `reference-unrenderable` messages, delivery order."""
    return [n.message for n in sink.notices if n.code == REFERENCE_UNRENDERABLE]


# ---------------------------------------------------------------------------
# Source shapes
# ---------------------------------------------------------------------------

_SOURCE_SHAPE = ExportConfig.model_validate(
    {
        "mode": "source",
        "source": {
            "tables": [
                {"name": "orders", "kind": "order"},
                {
                    "name": "waiters",
                    "membership": {"kind": "engine__queue", "property": "waiters"},
                },
            ]
        },
        "keys": _RECORD_INDEX,
    }
)
"""The orders state table and the waiters junction, under `record_index`."""


def _ask_source_shape(
    emit_dir: Path, ask: str
) -> tuple[dict[str, list[dict[str, object]]], list[str]]:
    """`ask` on a source-shape head over `emit_dir`: its tables and the
    `reference-unrenderable` messages the ask delivered."""
    sink = RecordingNoticeSink()
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        head = open_shaped_playback(emit, _SOURCE_SHAPE, anchor, sink, supplements=())
        opened = len(sink.notices)
        tables = _ask(head, ask)
    sink.notices[:opened] = []
    return tables, _unrenderable(sink)


@pytest.fixture(scope="module")
def marked(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The marked bundle (see the module docstring)."""
    work = tmp_path_factory.mktemp("marked")
    return run_corrupt(
        presentation_dir(work / "source"),
        [
            delete_record("records__customer", "k02"),
            dangle_order_reference("prop__customer"),
            dangle_waiter("order"),
        ],
        work / "out",
        _SEED,
    )


@pytest.mark.parametrize("ask", _ASKS)
def test_source_shape_renders_orphan_keys(marked: Path, ask: str) -> None:
    """A source shape's `state(60)` and `window(30, 61)` render the orphan
    keys at translated sites: the orders' `customer` 0 (o01's k01), -1 (o03's
    dangle, its recorded index) and 1 (o02's deleted k02, its old index); the
    waiters' `waiter_id` -1 (the dangled order) and 1 (k02); no notice."""
    tables, unrenderable = _ask_source_shape(marked, ask)

    assert {row["id"]: row["customer"] for row in tables["orders"]} == {
        0: 0,
        1: -1,
        2: 1,
    }
    assert {row["waiter_kind"]: row["waiter_id"] for row in tables["waiters"]} == {
        "order": -1,
        "customer": 1,
    }
    assert unrenderable == []


@pytest.mark.nonconformant_emit(
    checks=frozenset({"C10"}),
    reason="q02's customer waiter names k99, which no customer row holds: the "
    "unrecorded orphan is the subject",
)
@pytest.mark.parametrize("ask", _ASKS)
def test_source_shape_delivers_unrenderable_notice(tmp_path: Path, ask: str) -> None:
    """An unrecorded orphan (q02's customer waiter hand-pointed at k99)
    renders the BIGINT `waiter_id` NULL, and the ask delivers exactly one
    `reference-unrenderable` notice for it through the shaped notice sink."""
    bundle = presentation_dir(tmp_path / "bundle")
    with duckdb.connect(str(bundle / "run.duckdb")) as conn:
        conn.execute(
            "UPDATE membership__engine__queue__waiters"
            " SET member__waiter__id = 'k99' WHERE member__waiter__kind = 'customer'"
        )

    tables, unrenderable = _ask_source_shape(bundle, ask)

    (k99,) = [row for row in tables["waiters"] if row["waiter_kind"] == "customer"]
    assert k99["waiter_id"] is None
    assert [message.split(":", 1)[0] for message in unrenderable] == [
        "table 'waiters' column 'waiter_id'"
    ]
    assert " 1 reference(s) " in unrenderable[0]
