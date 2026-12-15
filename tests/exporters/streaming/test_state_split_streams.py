"""Kind streams split by `state` (lifecycle-selection doc § 6, § 11): Claims
16 end to end, 17 and 34 (streams), and `state` refused on a membership
stream at parse.

The Evidence world (`derivations.test_state_selection_fold`): `patient` runs
`ed` (waiting, treating, discharged terminal and deactivating, left) beside
the tracked `bed`; e1 deactivates on discharged at 50, e2 starts late, e3
re-enters, e4 restarts its run, e5 never starts. The corrupted bundle adds a
same-instant tie (e2's treating@60 collided onto its waiting@30, tie-order
winner treating) and tape's-end cells that disagree with `history` (e3
waiting, e4 treating, e5 left, e2's bed b9), each closing with an `r`.

Claim 17's comparison is `_support.state_split_compare.state_split_mismatches`,
the helper the sprint-end real-emit checker calls (sprint decision 7).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import yaml
from _support.corrupt_runs import collide_history, hand_edited, run_corrupt
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.spanning import write_spanning
from _support.state_split_compare import (
    event_horizons,
    materialize_topic,
    state_split_mismatches,
)
from derivations.test_state_selection_fold import (
    BED,
    KIND,
    SLICE_AT,
    STATE,
    STATE_COLUMN,
    write_evidence_emit,
)
from pydantic import ValidationError

from exporters._corrupted_bundles import (
    SPANNING_DRIFTS,
    unmarked_copy,
    write_drifted_bundle,
)
from fabulexa_forge.anchor import EffectiveAnchor, resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig, StreamConfig
from fabulexa_forge.errors import StreamWhereColumnUnresolved
from fabulexa_forge.exporters.streaming.driver import stream_export
from fabulexa_forge.exporters.streaming.engine import iter_stream_events
from fabulexa_forge.notices import (
    COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE,
    MATCHES_NO_ROW,
    column_absent_notice,
)
from fabulexa_forge.reader.emit import Emit, open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.exporters.streaming.types import StreamEvent
    from fabulexa_forge.notices import Notice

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

Moves = list[tuple[str, int, str, object]]
"""Per event: (record_id, event_sim_time, op, the after-image's `bed`)."""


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


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """`build_split_bundles`, written once for the module."""
    return build_split_bundles(tmp_path_factory.mktemp("state_split_streams"))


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


def _stream_events(emit_dir: Path, config_text: str) -> list[StreamEvent]:
    """Every whole-tape event of `config_text` over the emit at `emit_dir`."""
    config = StreamConfig.model_validate(yaml.safe_load(config_text))
    with open_emit(emit_dir) as emit:
        return list(iter_stream_events(emit, config, None, discard_notice_sink))


def _moves(events: list[StreamEvent], topic: str) -> Moves:
    """`topic`'s events as (record_id, event_sim_time, op, bed), grouped by
    record (sorted), stream order within one."""
    return [
        (
            event.record_id,
            event.event_sim_time,
            event.op,
            None if event.after is None else event.after[BED],
        )
        for record_id in sorted({event.record_id for event in events})
        for event in events
        if event.topic == topic and event.record_id == record_id
    ]


# ---------------------------------------------------------------------------
# Claim 16: the stream emits the fold's classified events
# ---------------------------------------------------------------------------

_TREATING = """
content: state-changes
streams:
  - name: treating
    kind: patient
    properties: {properties}
    state: {{ed: [treating]}}
    {scope}
  - name: discharged
    kind: patient
    properties: {properties}
    state: {{ed: [discharged]}}
    {scope}
"""
"""`treating` and `discharged` splits, projection and change scope filled."""

_ENTER_EXIT: Moves = [
    ("e1", 20, "c", "b1"),
    ("e1", 50, "d", None),
    ("e2", 60, "c", "b3"),
    ("e3", 10, "c", "b5"),
    ("e3", 40, "d", None),
    ("e3", 80, "c", "b5"),
]
"""`treating`'s enters and exits: e1 enters at 20 and its deactivation at 50
leaves; e2 enters late; e3 leaves and re-enters; e4 and e5 never enter."""

_BED_UPDATES: Moves = [("e1", 30, "u", "b2"), ("e2", 70, "u", "b4")]
"""The bed changes inside `treating`'s spans (e1 at 30, e2 at 70)."""


def _sorted_moves(moves: Moves) -> Moves:
    """`moves` grouped by record, time order within one."""
    return sorted(moves, key=lambda move: (move[0], move[1]))


@pytest.mark.parametrize(
    ("properties", "scope", "expected"),
    [
        pytest.param("[bed]", "", _ENTER_EXIT + _BED_UPDATES, id="default-scope"),
        pytest.param(
            "[bed]", "only: [bed]", _ENTER_EXIT + _BED_UPDATES, id="only-excludes-state"
        ),
        pytest.param("[bed]", "ignore: [bed]", _ENTER_EXIT, id="ignore-bed"),
        pytest.param(
            "[bed]",
            "ignore: [state__ed, run__ed]",
            _ENTER_EXIT + _BED_UPDATES,
            id="ignore-state",
        ),
        pytest.param(
            "[bed, state__ed]",
            "ignore: [bed]",
            _ENTER_EXIT,
            id="projection-with-state",
        ),
    ],
)
def test_state_stream_emits_enter_and_exit(
    properties: str, scope: str, expected: Moves, bundles: dict[str, Path]
) -> None:
    """A `state` stream emits `c` on entering, `d` on leaving or on the
    deactivation while selected, `c` then `d` on entering and deactivating
    at one instant, nothing outside; enter and exit fire whatever
    `only` / `ignore` and the projection say, a `u` inside follows the change
    scope (Claim 16, doc § 6's table)."""
    events = _stream_events(
        bundles["clean"], _TREATING.format(properties=properties, scope=scope)
    )

    assert _moves(events, "treating") == _sorted_moves(expected)
    assert _moves(events, "discharged") == [
        ("e1", 50, "c", "b2"),
        ("e1", 50, "d", None),
    ]


# ---------------------------------------------------------------------------
# Claim 17: materialized at every T equals the source split table at T
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def corrupted_events(bundles: dict[str, Path]) -> list[StreamEvent]:
    """The split streams over the corrupted bundle."""
    return _stream_events(bundles["corrupted"], SPLIT_STREAMS)


def test_corrupted_split_topics_carry_the_tie_and_the_r(
    corrupted_events: list[StreamEvent],
) -> None:
    """The corrupted bundle's defects reach the split topics (so Claim 17's
    corrupted case exercises them): the tie enters and leaves `waiting` at 30
    (`c` then `d`); at the tape's end e3's cell enters `waiting` and leaves
    `elsewhere`, e4's leaves `waiting` and enters `elsewhere`, and e2's and
    e5's disagreeing cells close `elsewhere` with an `r`."""
    waiting = [m[:3] for m in _moves(corrupted_events, "waiting")]
    elsewhere = [m[:3] for m in _moves(corrupted_events, "elsewhere")]

    assert ("e2", 30, "c") in waiting
    assert waiting[waiting.index(("e2", 30, "c")) + 1] == ("e2", 30, "d")
    assert [m for m in waiting if m[1] == SLICE_AT] == [
        ("e3", SLICE_AT, "c"),
        ("e4", SLICE_AT, "d"),
    ]
    assert [m for m in elsewhere if m[1] == SLICE_AT] == [
        ("e2", SLICE_AT, "r"),
        ("e3", SLICE_AT, "d"),
        ("e4", SLICE_AT, "c"),
        ("e5", SLICE_AT, "r"),
    ]


@pytest.mark.parametrize("bundle", ["clean", "corrupted"])
def test_materialized_topics_equal_source_split_tables(
    bundle: str, bundles: dict[str, Path]
) -> None:
    """Each split topic materialized to T (upsert on `c` / `u` / `r`, delete
    on `d`) holds exactly the live rows of the same split's source state
    table at T (shaped playback `state(T)`), at every instant of the tape
    and at its end (`every_horizon`), on the clean
    world and on the corrupted bundle (Claim 17)."""
    config = StreamConfig.model_validate(yaml.safe_load(SPLIT_STREAMS))
    source = ExportConfig.model_validate(yaml.safe_load(SPLIT_SOURCE))
    with open_emit(bundles[bundle]) as emit:
        events = list(iter_stream_events(emit, config, None, discard_notice_sink))
        mismatches = state_split_mismatches(
            emit, source, emit_anchor(emit), events, SPLITS, every_horizon(events)
        )

    assert materialize_topic(events, "waiting", SLICE_AT), "the topic is not empty"
    assert mismatches == []


# ---------------------------------------------------------------------------
# Claim 34 (streams): a dropped state column empties the topic
# ---------------------------------------------------------------------------

_GOLD = """
content: state-changes
streams:
  - name: gold
    kind: customer
    properties: [segment]
    state: {loyalty: [gold]}
"""
"""A spanning `customer` stream selecting `loyalty: gold` (k01 from 40)."""

_LOYALTY_DROPPED = "customer_loyalty_renamed"
"""The spanning drift renaming `prop__state__loyalty` away."""


@pytest.fixture(scope="module")
def loyalty_bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The clean spanning fixture, its loyalty-dropped bundle and that
    bundle's unmarked copy."""
    root = tmp_path_factory.mktemp("loyalty")
    clean = root / "clean"
    clean.mkdir()
    write_spanning(clean, None)
    marked = write_drifted_bundle(
        clean, SPANNING_DRIFTS[_LOYALTY_DROPPED], root / _LOYALTY_DROPPED
    )
    return {"clean": clean, "marked": marked, "unmarked": unmarked_copy(marked)}


def _export_gold(bundle: Path, out: Path) -> tuple[list[str], list[Notice]]:
    """Stream `_GOLD` over `bundle` to JSONL files under `out` (created).

    Returns:
        (the `gold` topic file's lines, every notice delivered).
    """
    out.mkdir()
    sink = RecordingNoticeSink()
    config = StreamConfig.model_validate(yaml.safe_load(_GOLD))
    with open_emit(bundle) as emit:
        stream_export(emit, config, "jsonl", "file", out, emit_anchor(emit), sink)
    lines = (out / "gold.jsonl").read_text(encoding="utf-8").splitlines()
    return lines, sink.notices


def test_dropped_state_column_empties_the_topic_with_the_notice(
    loyalty_bundles: dict[str, Path], tmp_path: Path
) -> None:
    """On the marked bundle lacking `prop__state__loyalty` the `gold` topic
    is declared with no event and the column-absent notice names the state
    site; the clean fixture's same stream is not empty (Claim 34, streams)."""
    clean_lines, _ = _export_gold(loyalty_bundles["clean"], tmp_path / "clean")
    lines, notices = _export_gold(loyalty_bundles["marked"], tmp_path / "marked")

    assert clean_lines, "k01 enters gold at 40 on the clean fixture"
    assert lines == []
    assert [n for n in notices if n.code == COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE] == [
        column_absent_notice(
            "records__customer",
            "prop__state__loyalty",
            "stream 'gold' (state)",
            MATCHES_NO_ROW,
        )
    ]


def test_dropped_state_column_on_an_unmarked_bundle_is_refused(
    loyalty_bundles: dict[str, Path], tmp_path: Path
) -> None:
    """Without the marker the absent state column is refused, as an absent
    `where` key is (doc § 11)."""
    with pytest.raises(
        StreamWhereColumnUnresolved,
        match="^stream 'gold': state key 'loyalty' reads column"
        " 'prop__state__loyalty', which is not a records column of kind"
        " 'customer'$",
    ):
        _export_gold(loyalty_bundles["unmarked"], tmp_path / "unmarked")


# ---------------------------------------------------------------------------
# `state` on a membership stream
# ---------------------------------------------------------------------------


def test_state_on_a_membership_stream_is_refused_at_parse() -> None:
    """A membership stream takes no `state`: an unknown field, refused when
    the config parses (doc § 3)."""
    text = """
content: membership-events
streams:
  - name: waiters
    membership: {kind: engine__queue, property: waiters}
    fields: [waiter]
    state: {loyalty: [gold]}
"""
    with pytest.raises(ValidationError, match=r"(?s)state.*Extra inputs"):
        StreamConfig.model_validate(yaml.safe_load(text))
