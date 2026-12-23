"""Held specs and interleaved heads on one emit: a compiled spec run after any
number of other asks answers as it did straight after compiling.

A horizon compile's spec carries every staged relation its parts read
(`QuerySpec.staged`: the truncated tape's, and the event log's arms), and the
site running it registers them first (`query_spec_arrow`), so a spec whose
horizon later asks evicted, or whose single-read log was read once already, is
re-registered and rebuilt when run. Over `build_shaped_test_emit` (a dimensional
windowed compile) and `build_state_test_emit` (a source horizon compile with
an event log, and the shaped heads), each held spec's rows are compared with
the same spec run straight after compiling and with a fresh compile on a fresh
emit; two held specs run interleaved with a fresh compile's rows; two heads
interleaved on one emit with each head alone on its own.
Registered and built counts stay bounded while a windowed event log is
compiled and run window after window.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.notices import discard_notice_sink

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.exporters.dimensional.engine import build_query_specs
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.query_spec import query_spec_arrow
from fabulexa_forge.exporters.source.engine import (
    build_source_horizon_specs,
    build_windowed_source_query_specs,
)
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.playback.shaped import open_shaped_playback
from fabulexa_forge.reader.emit import open_emit

from ._shaped_fixtures import (
    build_shaped_test_emit,
    build_state_test_emit,
    state_dimensional_shape_config,
    state_source_events_shape_config,
    windowable_dimensional_shape_config,
)

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import ExportConfig
    from fabulexa_forge.exporters.query_spec import QuerySpec
    from fabulexa_forge.playback.shaped import ShapedTable
    from fabulexa_forge.reader.emit import Emit

_OTHER_HORIZONS = range(0, 120, 2)
"""Sixty other positions asked between a spec's compile and its run."""

_HELD_AT = 15
"""The position (or window end) the held spec is compiled at."""


def _anchor(emit: Emit) -> EffectiveAnchor:
    """The emit's own `runtime` anchor."""
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    assert anchor is not None
    return anchor


def _window(end_ns: int) -> Window:
    """The half-open window [end_ns - 5, end_ns), clamped at 0."""
    return Window(index=None, start_ns=max(end_ns - 5, 0), end_ns=end_ns, label="")


def _dimensional_window(emit: Emit, end_ns: int) -> list[QuerySpec]:
    """The dimensional windowed compile of the windowable shape at one window."""
    config = windowable_dimensional_shape_config()
    assert config.dimensional is not None
    return build_query_specs(
        emit,
        config.dimensional,
        None,
        _window(end_ns),
        discard_notice_sink,
        None,
        tables=None,
    )


def _source_horizon(emit: Emit, at_sim_time: int) -> list[QuerySpec]:
    """The source horizon compile of the log-only shape at one position."""
    config = state_source_events_shape_config()
    return build_source_horizon_specs(
        emit,
        config,
        _anchor(emit),
        resolve_election(emit.sidecar, config.keys),
        at_sim_time,
        0,
        discard_notice_sink,
        tables=None,
    )


def _rows(emit: Emit, specs: list[QuerySpec]) -> dict[str, object]:
    """Every spec run as the shaped heads run it, by table name."""
    return {spec.table_name: query_spec_arrow(emit, spec).to_pydict() for spec in specs}


def test_held_dimensional_window_spec_answers_after_other_asks(
    tmp_path: Path,
) -> None:
    """A dimensional windowed spec compiled at one window, run after sixty
    other windows are compiled and run on the same emit, returns the rows it
    returned straight after compiling, and a fresh compile's.

    Guards against: a held spec failing (or answering from another horizon)
    once later asks evicted its horizon's relations.
    """
    emit_dir = build_shaped_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        held = _dimensional_window(emit, _HELD_AT)
        straight = _rows(emit, held)
        for end_ns in _OTHER_HORIZONS:
            _rows(emit, _dimensional_window(emit, end_ns + 1))
        assert _rows(emit, held) == straight
    with open_emit(emit_dir) as fresh:
        assert _rows(fresh, _dimensional_window(fresh, _HELD_AT)) == straight


def test_held_source_spec_answers_after_other_asks(tmp_path: Path) -> None:
    """A source horizon spec (its event log read once already) run after sixty
    other horizons are compiled and run returns the rows it returned straight
    after compiling, and a fresh compile's.

    Guards against: a held log spec refused because its single-read arms were
    forgotten with their read, or its tape's relations with their horizon.
    """
    emit_dir = build_state_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        held = _source_horizon(emit, _HELD_AT)
        assert any(spec.staged for spec in held)
        straight = _rows(emit, held)
        for at_sim_time in _OTHER_HORIZONS:
            _rows(emit, _source_horizon(emit, at_sim_time))
        assert _rows(emit, held) == straight
    with open_emit(emit_dir) as fresh:
        assert _rows(fresh, _source_horizon(fresh, _HELD_AT)) == straight


def test_windowed_event_log_counts_stay_flat(tmp_path: Path) -> None:
    """Sixty windowed source compiles, each window's specs run (the log's
    single-read arms read), keep the registered and built relations within
    two horizons' worth plus one log.

    Guards against: each window's arms and tape staying registered after
    their read and their horizon's eviction.
    """
    emit_dir = build_state_test_emit(tmp_path)
    config = state_source_events_shape_config()
    with open_emit(emit_dir) as emit:
        bound = 2 * len(emit.sidecar.tables()) + 1
        election = resolve_election(emit.sidecar, config.keys)
        for end_ns in _OTHER_HORIZONS:
            specs = build_windowed_source_query_specs(
                emit,
                config,
                _anchor(emit),
                election,
                _window(end_ns + 1),
                discard_notice_sink,
                tables=None,
            )
            _rows(emit, specs)
            assert len(emit._staging.registered) <= bound
            assert len(emit._staging.built) <= bound
            assert len(emit._staging.recency) <= 2


def _as_rows(tables: tuple[ShapedTable, ...]) -> dict[str, object]:
    """A shaped answer's tables as Python rows, by name."""
    return {table.name: table.table.to_pydict() for table in tables}


def _alone(
    emit_dir: Path, config: ExportConfig, anchored: bool, positions: list[int]
) -> list[dict[str, object]]:
    """One head's `state` answers at `positions`, alone on a fresh emit."""
    with open_emit(emit_dir) as emit:
        head = open_shaped_playback(
            emit, config, _anchor(emit) if anchored else None, discard_notice_sink
        )
        return [_as_rows(head.state(at)) for at in positions]


def test_two_held_specs_interleaved_answer_as_fresh(tmp_path: Path) -> None:
    """A dimensional windowed spec and a source horizon spec, both compiled up
    front on one emit, then each run in turn with another horizon's compile
    and run between every two runs (sixty rounds), return every time the rows
    a fresh compile returns on a fresh emit.

    Guards against: a held spec's registration lost when the other spec's run
    or the asks between evict its horizon, so that it fails or answers from
    another horizon.
    """
    emit_dir = build_shaped_test_emit(tmp_path)
    src_at = _HELD_AT + 20
    with open_emit(emit_dir) as fresh:
        dim_fresh = _rows(fresh, _dimensional_window(fresh, _HELD_AT))
    with open_emit(emit_dir) as fresh:
        src_fresh = _rows(fresh, _source_horizon(fresh, src_at))
    with open_emit(emit_dir) as emit:
        dim_held = _dimensional_window(emit, _HELD_AT)
        src_held = _source_horizon(emit, src_at)
        for at in _OTHER_HORIZONS:
            _rows(emit, _dimensional_window(emit, at + 1))
            assert _rows(emit, src_held) == src_fresh
            _rows(emit, _source_horizon(emit, at))
            assert _rows(emit, dim_held) == dim_fresh


def test_two_heads_interleaved_answer_as_each_alone(tmp_path: Path) -> None:
    """A dimensional head and a source head on one emit, asked in turn at
    sixty positions each (the source head's running backwards, so every ask
    is at a horizon the other head's last ask did not hold), answer each ask
    as each head alone on its own emit.

    Each `state` call compiles afresh, so this decides cross-head answers, not
    held registrations (`test_two_held_specs_interleaved_answer_as_fresh`).

    Guards against: one head's ask answering from the other head's horizon,
    or failing because the other head's asks evicted the staged relations
    it compiled against.
    """
    emit_dir = build_state_test_emit(tmp_path)
    dimensional = state_dimensional_shape_config()
    source = state_source_events_shape_config()
    dim_positions = list(_OTHER_HORIZONS)
    src_positions = [at + 1 for at in reversed(_OTHER_HORIZONS)]
    with open_emit(emit_dir) as emit:
        dim_head = open_shaped_playback(emit, dimensional, None, discard_notice_sink)
        src_head = open_shaped_playback(
            emit, source, _anchor(emit), discard_notice_sink
        )
        dim_answers: list[dict[str, object]] = []
        src_answers: list[dict[str, object]] = []
        for dim_at, src_at in zip(dim_positions, src_positions, strict=True):
            dim_answers.append(_as_rows(dim_head.state(dim_at)))
            src_answers.append(_as_rows(src_head.state(src_at)))
    assert dim_answers == _alone(emit_dir, dimensional, False, dim_positions)
    assert src_answers == _alone(emit_dir, source, True, src_positions)
