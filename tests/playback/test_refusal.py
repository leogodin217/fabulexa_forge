"""An ask forge cannot answer raises `PlaybackRefused`, on every head.

The clock-change world's `records__invoice` is dropped from `run.duckdb` after
it is written: every head still opens (opens read the sidecar only), and every
ask that reads the table fails in DuckDB. That `RunDatabaseError` (a
`ReaderError`) leaves the seam as `PlaybackRefused`, chained from it, as
DuckDB's memory limit does on a large world. A caller's contract violation
stays `PlaybackError`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.clock_change_world import SOURCE_CONFIG, write_clock_change_world
from _support.notices import discard_notice_sink

from fabulexa_forge.config.models import ExportConfig, KindStream, StreamConfig
from fabulexa_forge.errors import ExporterError
from fabulexa_forge.playback import (
    PlaybackError,
    PlaybackRefused,
    PlaybackSelection,
    RecordAtomSelection,
    open_playback,
    open_shaped_playback,
    open_stream_playback,
    resolve_effective_anchor,
)
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import RunDatabaseError

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from fabulexa_forge.reader.emit import Emit

pytestmark = pytest.mark.nonconformant_emit(
    checks={"C2"}, reason="records__invoice is dropped so every ask's statement fails"
)

_SELECTION = PlaybackSelection(
    records=(RecordAtomSelection(kind="invoice", properties=None, record_ids=None),),
    memberships=(),
)
_STREAMS = StreamConfig.model_validate(
    {
        "content": "state-changes",
        "streams": [KindStream(name="invoices", kind="invoice", properties=["amount"])],
    }
)


@pytest.fixture
def emit(tmp_path: Path) -> Iterator[Emit]:
    """The clock-change world without its invoices table, open."""
    world = write_clock_change_world(tmp_path / "emit")
    with duckdb.connect(str(world / "run.duckdb")) as conn:
        conn.execute('DROP TABLE "records__invoice"')
    with open_emit(world) as opened:
        yield opened


def _tier1(emit: Emit) -> dict[str, Callable[[], object]]:
    """Each tier-1 ask, ready to run."""
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    head = open_playback(emit, _SELECTION, anchor, discard_notice_sink)
    return {
        "events": lambda: list(head.events(None, None)),
        "snapshot": lambda: head.snapshot(0).record_state("invoice"),
        "seek events": lambda: list(head.seek(0).events()),
        "seek snapshot": lambda: head.seek(0).snapshot().record_state("invoice"),
    }


def _tier2(emit: Emit) -> dict[str, Callable[[], object]]:
    """Each shaped ask and stream pull, ready to run."""
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    shaped = open_shaped_playback(
        emit,
        ExportConfig.model_validate(SOURCE_CONFIG),
        anchor,
        discard_notice_sink,
    )
    stream = open_stream_playback(emit, _STREAMS, anchor, discard_notice_sink)
    return {
        "window": lambda: shaped.window(0, 10**15),
        "state": lambda: shaped.state(10**15),
        "stream events": lambda: list(stream.events(None, None)),
        "stream seek": lambda: list(stream.seek(0)),
    }


@pytest.mark.parametrize(
    "ask",
    [
        *(("tier1", name) for name in ("events", "snapshot", "seek events")),
        ("tier1", "seek snapshot"),
        *(
            ("tier2", name)
            for name in ("window", "state", "stream events", "stream seek")
        ),
    ],
    ids=lambda ask: ask[1] if isinstance(ask, tuple) else ask,
)
def test_an_ask_whose_statement_fails_is_refused(
    emit: Emit, ask: tuple[str, str]
) -> None:
    """The ask raises `PlaybackRefused` with the reader's message, its cause
    the reader's `RunDatabaseError`; an export command reports it as any
    `ExporterError`."""
    tier, name = ask
    asks = _tier1(emit) if tier == "tier1" else _tier2(emit)

    with pytest.raises(PlaybackRefused) as refused:
        asks[name]()

    assert isinstance(refused.value.__cause__, RunDatabaseError)
    assert str(refused.value) == str(refused.value.__cause__)
    assert isinstance(refused.value, ExporterError)


def test_a_contract_violation_is_not_a_refusal(emit: Emit) -> None:
    """A negative bound is the caller's error: `PlaybackError`, unwrapped."""
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    head = open_playback(emit, _SELECTION, anchor, discard_notice_sink)

    with pytest.raises(PlaybackError) as violation:
        head.events(-1, None)

    assert not isinstance(violation.value, PlaybackRefused)
