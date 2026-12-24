"""Tests for tier-2 stream playback seek: the 'r' snapshot phase
(iter_resolved_snapshot_events) and StreamPlayback.seek's snapshot-then-
stream composition.

Materialized against minimal in-process emits built via _data_fixtures.
Covers compaction semantics, coincident-instant folding, change-scope
non-narrowing, where scoping, phase ordering, membership-events
short-circuiting, the bounded live phase (end = T + 1 is the snapshot
alone), and the seek-state upsert-log equivalence to a full play. The
snapshot phase in SQL (Decision 8) is checked on the recipe world (the `r`
image's render, Claim 23's render half), on Claim 7's emit (repeats in image
order) and on the streaming goldens' plant world (one sort per snapshot
query, batched reads, the `seq` count's cursors released first; Claims 5 and
51, snapshot halves).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Iterable, cast

import pytest
import yaml
from _support.notices import discard_notice_sink
from _support.sidecar_builder import identity_column, prop_column
from recipes._recipe_fixture import build_recipe_emit

from exporters.streaming._engine_spies import (
    HISTORY_SCAN,
    CountingEmit,
    plan_operators,
    repeat_defect,
)
from exporters.streaming._golden_scenarios import (
    SCENARIOS,
    SEEK_AT,
    build_golden_emit,
    scenario_config,
)
from exporters.streaming._helpers import HOLDERS
from fabulexa_forge.anchor import render_ts, resolve_effective_anchor
from fabulexa_forge.config.models import StreamConfig
from fabulexa_forge.exporters.streaming.engine import (
    build_stream_identity,
    iter_resolved_stream_events,
    resolve_streams,
)
from fabulexa_forge.playback.stream import StreamPlayback, open_stream_playback
from fabulexa_forge.reader.emit import open_emit

from ._data_fixtures import MembershipSpec, RecordSpec, build_data_emit
from ._scenario import make_anchor
from ._stream_config import (
    kind_stream,
    membership_events_config,
    membership_stream,
    state_changes_config,
)

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.exporters.streaming.types import StreamEvent
    from fabulexa_forge.reader.emit import Emit

_LIFECYCLE_COLS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
]

_WIDGET_COLS: list[dict[str, object]] = [
    *_LIFECYCLE_COLS,
    prop_column(
        "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
    ),
]


def _fold_upsert_log(events: Iterable["StreamEvent"]) -> dict[str, object]:
    """Fold a state-changes stream as an upsert log keyed by record_id:
    insert on 'c'/'r', upsert on 'u', retire (drop) on 'd'."""
    state: dict[str, object] = {}
    for event in events:
        if event.op in ("c", "r", "u"):
            state[event.record_id] = event.after
        elif event.op == "d":
            state.pop(event.record_id, None)
    return state


def _build_widget_scenario(tmp_path: "Path") -> "Path":
    """One kind 'widget', four records exercising compaction, coincident-
    instant folding, and future creation:

      w1: created@10 (status='new'), u@25 (status='active') — lives forever.
      w2: created@15 (status='temp'), deactivated@20 — created and deleted
          before every T this suite seeks past 20 at (compaction).
      w3: created@35 (status='fresh') — after every T this suite seeks
          before 35.
      w5: created@5 (status='a'), u@40 (status='b') coincident with
          deactivated@40 — compaction with a coincident update.

    Each records cell holds the record's latest history value (C6).
    """
    record_rows = [
        ("trunk", "w1", 10, True, None, 25, 1, "active"),
        ("trunk", "w2", 15, False, 20, 20, 2, "temp"),
        ("trunk", "w3", 35, True, None, 35, 3, "fresh"),
        ("trunk", "w5", 5, False, 40, 40, 0, "b"),
    ]
    history_rows = [
        ("trunk", "widget", "w1", "status", 10, "new"),
        ("trunk", "widget", "w1", "status", 25, "active"),
        ("trunk", "widget", "w2", "status", 15, "temp"),
        ("trunk", "widget", "w3", "status", 35, "fresh"),
        ("trunk", "widget", "w5", "status", 5, "a"),
        ("trunk", "widget", "w5", "status", 40, "b"),
    ]
    return build_data_emit(
        tmp_path,
        records=[RecordSpec("widget", _WIDGET_COLS, record_rows)],
        history_rows=history_rows,
    )


def _r_events(events: Iterable["StreamEvent"]) -> list["StreamEvent"]:
    """The 'r'-op subset of an event sequence, in order."""
    return [e for e in events if e.op == "r"]


# ---------------------------------------------------------------------------
# Compaction, coincidence, and phase content
# ---------------------------------------------------------------------------


class TestSnapshotContent:
    def test_created_at_exactly_t_is_in_r_phase_c_not_replayed(
        self, tmp_path: "Path"
    ) -> None:
        emit_dir = _build_widget_scenario(tmp_path)
        config = state_changes_config([kind_stream("widgets", "widget", ["status"])])
        with open_emit(emit_dir) as emit:
            head = open_stream_playback(emit, config, None, discard_notice_sink)
            events = list(head.seek(10))
        w1_events = [e for e in events if e.record_id == "w1"]
        # w1's later u@25 still arrives via the live tail; only its create
        # is suppressed — replaced by the r-phase snapshot.
        assert not any(e.op == "c" for e in w1_events)
        r_event = next(e for e in w1_events if e.op == "r")
        assert r_event.after == {"record_id": "w1", "status": "new"}

    def test_created_and_deleted_before_t_absent_entirely(
        self, tmp_path: "Path"
    ) -> None:
        emit_dir = _build_widget_scenario(tmp_path)
        config = state_changes_config([kind_stream("widgets", "widget", ["status"])])
        with open_emit(emit_dir) as emit:
            head = open_stream_playback(emit, config, None, discard_notice_sink)
            events = list(head.seek(25))
        assert not any(e.record_id == "w2" for e in events)

    def test_created_after_t_arrives_via_c_in_live_phase_only(
        self, tmp_path: "Path"
    ) -> None:
        emit_dir = _build_widget_scenario(tmp_path)
        config = state_changes_config([kind_stream("widgets", "widget", ["status"])])
        with open_emit(emit_dir) as emit:
            head = open_stream_playback(emit, config, None, discard_notice_sink)
            events = list(head.seek(25))
        w3_events = [e for e in events if e.record_id == "w3"]
        assert len(w3_events) == 1
        assert w3_events[0].op == "c"

    def test_update_at_exactly_t_folded_not_replayed(self, tmp_path: "Path") -> None:
        emit_dir = _build_widget_scenario(tmp_path)
        config = state_changes_config([kind_stream("widgets", "widget", ["status"])])
        with open_emit(emit_dir) as emit:
            head = open_stream_playback(emit, config, None, discard_notice_sink)
            events = list(head.seek(25))
        w1_events = [e for e in events if e.record_id == "w1"]
        assert len(w1_events) == 1
        assert w1_events[0].op == "r"
        assert w1_events[0].after == {"record_id": "w1", "status": "active"}

    def test_coincident_update_and_delete_at_t_absent_from_phase(
        self, tmp_path: "Path"
    ) -> None:
        emit_dir = _build_widget_scenario(tmp_path)
        config = state_changes_config([kind_stream("widgets", "widget", ["status"])])
        with open_emit(emit_dir) as emit:
            head = open_stream_playback(emit, config, None, discard_notice_sink)
            events = list(head.seek(40))
        assert not any(e.record_id == "w5" for e in events)

    def test_no_record_live_at_t_empty_phase_then_live_stream(
        self, tmp_path: "Path"
    ) -> None:
        emit_dir = _build_widget_scenario(tmp_path)
        config = state_changes_config([kind_stream("widgets", "widget", ["status"])])
        with open_emit(emit_dir) as emit:
            head = open_stream_playback(emit, config, None, discard_notice_sink)
            seek_events = list(head.seek(0))
            live_events = list(head.events(1, None))
        assert _r_events(seek_events) == []
        assert seek_events == live_events
        assert live_events[0].seq == 1  # N = 0 when T precedes every event


# ---------------------------------------------------------------------------
# 'r' field contract
# ---------------------------------------------------------------------------


class TestSnapshotFields:
    def test_shared_seq_event_sim_time_and_raw_ts(self, tmp_path: "Path") -> None:
        emit_dir = _build_widget_scenario(tmp_path)
        config = state_changes_config([kind_stream("widgets", "widget", ["status"])])
        with open_emit(emit_dir) as emit:
            head = open_stream_playback(emit, config, None, discard_notice_sink)
            r_events = _r_events(head.seek(25))
        assert len(r_events) == 2  # w1 and w5 both live at T=25
        assert len({e.seq for e in r_events}) == 1
        assert all(e.event_sim_time == 25 for e in r_events)
        assert all(e.ts == 25 for e in r_events)

    def test_ts_rendered_under_anchor(self, tmp_path: "Path") -> None:
        emit_dir = _build_widget_scenario(tmp_path)
        config = state_changes_config([kind_stream("widgets", "widget", ["status"])])
        anchor = make_anchor()
        with open_emit(emit_dir) as emit:
            head = open_stream_playback(emit, config, anchor, discard_notice_sink)
            r_events = _r_events(head.seek(25))
        assert all(e.ts == render_ts(25, anchor) for e in r_events)

    def test_after_image_equals_same_instant_c_or_u_image(
        self, tmp_path: "Path"
    ) -> None:
        emit_dir = _build_widget_scenario(tmp_path)
        config = state_changes_config([kind_stream("widgets", "widget", ["status"])])
        with open_emit(emit_dir) as emit:
            resolution = resolve_streams(emit, config, None, discard_notice_sink)
            identity = build_stream_identity(emit, resolution, discard_notice_sink)
            same_instant = list(
                iter_resolved_stream_events(
                    emit, config, None, resolution, identity, 25, 26
                )
            )
            head = open_stream_playback(emit, config, None, discard_notice_sink)
            r_events = _r_events(head.seek(25))
        u_event = next(e for e in same_instant if e.record_id == "w1")
        r_event = next(e for e in r_events if e.record_id == "w1")
        assert u_event.op == "u"
        assert r_event.after == u_event.after


# ---------------------------------------------------------------------------
# Change scope does not narrow the phase
# ---------------------------------------------------------------------------


class TestChangeScopeDoesNotNarrowSnapshot:
    def test_ignored_property_still_snapshots_its_folded_state(
        self, tmp_path: "Path"
    ) -> None:
        record_rows = [("trunk", "g1", 5, True, None, 10, 0, "high")]
        history_rows = [
            ("trunk", "gauge", "g1", "status", 5, "low"),
            ("trunk", "gauge", "g1", "status", 10, "high"),
        ]
        emit_dir = build_data_emit(
            tmp_path,
            records=[RecordSpec("gauge", _WIDGET_COLS, record_rows)],
            history_rows=history_rows,
        )
        config = state_changes_config(
            [kind_stream("gauges", "gauge", ["status"], ignore=["status"])]
        )
        with open_emit(emit_dir) as emit:
            head = open_stream_playback(emit, config, None, discard_notice_sink)
            full_play = list(head.events(None, None))
            r_events = _r_events(head.seek(15))
        # The ignored property never drives a 'u' event...
        assert [e.op for e in full_play] == ["c"]
        # ...yet the snapshot still reflects the folded post-creation state.
        assert len(r_events) == 1
        assert r_events[0].after == {"record_id": "g1", "status": "high"}


# ---------------------------------------------------------------------------
# where scoping
# ---------------------------------------------------------------------------


class TestSnapshotScoping:
    _VEHICLE_COLS: list[dict[str, object]] = [
        *_LIFECYCLE_COLS,
        prop_column(
            "prop__region", "VARCHAR", history_tracked=False, temporal_class="constant"
        ),
    ]

    def _build_vehicle_scenario(self, tmp_path: "Path") -> "Path":
        record_rows = [
            ("trunk", "veh1", 1, True, None, 1, 0, "east"),
            ("trunk", "veh2", 1, True, None, 1, 1, "east"),
            ("trunk", "veh3", 1, True, None, 1, 2, "west"),
        ]
        return build_data_emit(
            tmp_path,
            records=[RecordSpec("vehicle", self._VEHICLE_COLS, record_rows)],
        )

    def test_where_scope_excludes_out_of_scope_rows(self, tmp_path: "Path") -> None:
        emit_dir = self._build_vehicle_scenario(tmp_path)
        config = state_changes_config(
            [
                kind_stream(
                    "east_only", "vehicle", ["region"], where={"prop__region": "east"}
                )
            ]
        )
        with open_emit(emit_dir) as emit:
            head = open_stream_playback(emit, config, None, discard_notice_sink)
            r_events = _r_events(head.seek(5))
        assert {e.record_id for e in r_events} == {"veh1", "veh2"}


# ---------------------------------------------------------------------------
# Phase order and overlapping streams
# ---------------------------------------------------------------------------


class TestSnapshotOrder:
    def test_order_is_stream_name_then_record_id(self, tmp_path: "Path") -> None:
        emit_dir = _build_widget_scenario(tmp_path)
        config = state_changes_config(
            [
                kind_stream("z_feed", "widget", ["status"]),
                kind_stream("a_feed", "widget", ["status"]),
            ]
        )
        with open_emit(emit_dir) as emit:
            head = open_stream_playback(emit, config, None, discard_notice_sink)
            r_events = _r_events(head.seek(25))
        assert [(e.topic, e.record_id) for e in r_events] == [
            ("a_feed", "w1"),
            ("a_feed", "w5"),
            ("z_feed", "w1"),
            ("z_feed", "w5"),
        ]


# ---------------------------------------------------------------------------
# membership-events content: no per-key state, seek == events(T + 1, None)
# ---------------------------------------------------------------------------


class TestMembershipEventsSnapshotIsEmpty:
    _TEAM_COLS: list[dict[str, object]] = [
        identity_column("fork_path", "VARCHAR"),
        identity_column("record_id", "VARCHAR"),
        {"name": "joined_sim_time", "type": "BIGINT"},
        {"name": "left_sim_time", "type": "BIGINT"},
    ]

    def test_seek_equals_events_t_plus_1_with_empty_phase(
        self, tmp_path: "Path"
    ) -> None:
        emit_dir = build_data_emit(
            tmp_path,
            records=[RecordSpec("crew", _LIFECYCLE_COLS, [])],
            memberships=[
                MembershipSpec(
                    "crew",
                    HOLDERS,
                    self._TEAM_COLS,
                    [("trunk", "c1", 10, None), ("trunk", "c2", 20, 30)],
                )
            ],
        )
        config = membership_events_config(
            [membership_stream("team_feed", "crew", HOLDERS, [])]
        )
        with open_emit(emit_dir) as emit:
            head = open_stream_playback(emit, config, None, discard_notice_sink)
            seek_events = list(head.seek(15))
            live_events = list(head.events(16, None))
        assert _r_events(seek_events) == []
        assert seek_events == live_events

    def test_bounded_seek_equals_events_t_plus_1_to_end(self, tmp_path: "Path") -> None:
        emit_dir = build_data_emit(
            tmp_path,
            records=[RecordSpec("crew", _LIFECYCLE_COLS, [])],
            memberships=[
                MembershipSpec(
                    "crew",
                    HOLDERS,
                    self._TEAM_COLS,
                    [("trunk", "c1", 10, None), ("trunk", "c2", 20, 30)],
                )
            ],
        )
        config = membership_events_config(
            [membership_stream("team_feed", "crew", HOLDERS, [])]
        )
        with open_emit(emit_dir) as emit:
            head = open_stream_playback(emit, config, None, discard_notice_sink)
            seek_events = list(head.seek(15, 25))
            live_events = list(head.events(16, 25))
        assert seek_events == live_events
        assert [e.event_sim_time for e in seek_events] == [20]


# ---------------------------------------------------------------------------
# Seek-state equivalence
# ---------------------------------------------------------------------------


class TestSeekStateEquivalence:
    def test_seek_and_live_fold_matches_full_play_across_positions(
        self, tmp_path: "Path"
    ) -> None:
        emit_dir = _build_widget_scenario(tmp_path)
        config = state_changes_config([kind_stream("widgets", "widget", ["status"])])
        with open_emit(emit_dir) as emit:
            head = open_stream_playback(emit, config, None, discard_notice_sink)
            full_play_state = _fold_upsert_log(list(head.events(None, None)))

            for at_sim_time in (0, 12, 25, 40, 100):
                seek_events = list(head.seek(at_sim_time))
                seek_state = _fold_upsert_log(seek_events)
                assert seek_state == full_play_state, (
                    f"seek({at_sim_time}) + live must fold to the full-play state"
                )

                live_tail = list(head.events(at_sim_time + 1, None))
                assert seek_events[len(seek_events) - len(live_tail) :] == live_tail


# ---------------------------------------------------------------------------
# Bounded seek: the live phase under an exclusive end
# ---------------------------------------------------------------------------


class TestBoundedSeek:
    def test_end_at_t_plus_1_is_the_snapshot_phase_alone(
        self, tmp_path: "Path"
    ) -> None:
        emit_dir = _build_widget_scenario(tmp_path)
        config = state_changes_config([kind_stream("widgets", "widget", ["status"])])
        with open_emit(emit_dir) as emit:
            head = open_stream_playback(emit, config, None, discard_notice_sink)
            seek_events = list(head.seek(25, 26))
            unbounded_r = _r_events(head.seek(25))
        assert seek_events == unbounded_r
        assert [e.record_id for e in seek_events] == ["w1", "w5"]

    def test_bounded_live_phase_equals_events_t_plus_1_to_end(
        self, tmp_path: "Path"
    ) -> None:
        emit_dir = _build_widget_scenario(tmp_path)
        config = state_changes_config([kind_stream("widgets", "widget", ["status"])])
        with open_emit(emit_dir) as emit:
            head = open_stream_playback(emit, config, None, discard_notice_sink)
            seek_events = list(head.seek(12, 36))
            r_phase = _r_events(seek_events)
            live_tail = list(head.events(13, 36))
        assert [e.record_id for e in r_phase] == ["w1", "w5"]
        assert seek_events[len(r_phase) :] == live_tail
        assert [(e.op, e.record_id, e.event_sim_time) for e in live_tail] == [
            ("c", "w2", 15),
            ("d", "w2", 20),
            ("u", "w1", 25),
            ("c", "w3", 35),
        ]

    def test_bounded_seek_folds_to_the_prefix_play_state(
        self, tmp_path: "Path"
    ) -> None:
        emit_dir = _build_widget_scenario(tmp_path)
        config = state_changes_config([kind_stream("widgets", "widget", ["status"])])
        with open_emit(emit_dir) as emit:
            head = open_stream_playback(emit, config, None, discard_notice_sink)
            for at_sim_time, end in ((0, 16), (12, 26), (25, 41), (30, 31)):
                prefix_state = _fold_upsert_log(list(head.events(None, end)))
                seek_state = _fold_upsert_log(list(head.seek(at_sim_time, end)))
                assert seek_state == prefix_state, (
                    f"seek({at_sim_time}, {end}) must fold to events(None, {end})"
                )


# ---------------------------------------------------------------------------
# The snapshot phase in SQL (Decision 8)
# ---------------------------------------------------------------------------

_TEAM_RENDER = """
content: state-changes
streams:
  - name: teams
    kind: team
    properties: [name, capacity__units]
    render: {capacity__units: {instant: timestamptz}}
"""
"""The recipe world's `team` with its `capacity__units` rendered as an instant."""

_STAFF_AND_PATIENTS = """
content: state-changes
streams:
  - {name: staff, kind: staff, properties: [name]}
  - {name: patients, kind: patient, properties: [name]}
"""
"""Claim 7's config: the repeating `staff` beside the non-repeating `patient`."""

_REPEATED_STAFF = "s001"
_STAFF_CREATED_AT = 50
"""s001's creation instant in the recipe world, the Claim 7 seek's T."""

_REPEAT_CHECK = 'SELECT count(*) - count(DISTINCT "record_id")'
"""The leading text of the engine's repeat check, its one `query` read after the
pre-pass."""

_STATE_CHANGE_SCENARIOS = [
    name
    for name in SCENARIOS
    if scenario_config(name).content == "state-changes"
    and scenario_config(name).keys is None
]
"""The plant world's state-changes scenarios reading no identity index."""


@pytest.fixture(scope="module")
def plant_emit(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The streaming goldens' plant world."""
    return build_golden_emit(tmp_path_factory.mktemp("plant"))


def _yaml_config(text: str) -> StreamConfig:
    """A StreamConfig from its YAML."""
    return StreamConfig.model_validate(yaml.safe_load(text))


def _runtime_head(emit: Emit, config: StreamConfig) -> StreamPlayback:
    """A stream head over `emit` under the sidecar's runtime anchor."""
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), config.rebase, None, None)
    return open_stream_playback(emit, config, anchor, discard_notice_sink)


def _snapshot_queries(
    emit_dir: Path, config: StreamConfig
) -> tuple[CountingEmit, list[str], list[str]]:
    """Run `seek(SEEK_AT, SEEK_AT + 1)` (the snapshot phase alone) over a
    counting emit; return it, the `seq` count's batched queries (the first
    one per stream; the live phase reruns their text) and the snapshot's own
    batched queries (every other one)."""
    with open_emit(emit_dir) as emit:
        counting = CountingEmit(emit)
        list(_runtime_head(cast("Emit", counting), config).seek(SEEK_AT, SEEK_AT + 1))
    batched = counting.sql_of("query_batches")
    count_queries = batched[: len(config.streams)]
    return counting, count_queries, [sql for sql in batched if sql not in count_queries]


def test_seek_r_image_renders_as_the_c_image(tmp_path: Path) -> None:
    """Under a `render` map, t001's seek `r` image at its creation instant
    equals its `c` image (Claims 11 and 23, render half)."""
    build_recipe_emit(tmp_path)
    with open_emit(tmp_path) as emit:
        head = _runtime_head(emit, _yaml_config(_TEAM_RENDER))
        created = next(e for e in head.events(None, None) if e.record_id == "t001")
        at = created.event_sim_time
        (snapshot,) = [e for e in head.seek(at, at + 1) if e.record_id == "t001"]
    assert (created.op, snapshot.op) == ("c", "r")
    assert snapshot.after == created.after


@pytest.mark.nonconformant_emit(
    checks=frozenset({"C17", "C23"}),
    reason="s001 repeated in records__staff is the subject; p001's staff ref "
    "resolves to two rows",
)
def test_repeated_record_snapshots_in_image_order(tmp_path: Path) -> None:
    """On Claim 7's emit, a seek at s001's creation orders its repeated `r`
    events with the upper-cased image first, run after run (Claim 7, seek
    half)."""
    build_recipe_emit(
        tmp_path,
        repeat_defect(
            "records__staff",
            _REPEATED_STAFF,
            'REPLACE (upper("prop__name") AS "prop__name")',
        ),
    )
    config = _yaml_config(_STAFF_AND_PATIENTS)
    with open_emit(tmp_path) as emit:
        head = _runtime_head(emit, config)
        first = _r_events(head.seek(_STAFF_CREATED_AT))
        assert _r_events(head.seek(_STAFF_CREATED_AT)) == first
    names = [
        cast("dict[str, object]", e.after)["name"]
        for e in first
        if e.record_id == _REPEATED_STAFF
    ]
    assert names == ["NORA VEGA", "Nora Vega"]


@pytest.mark.parametrize("scenario", _STATE_CHANGE_SCENARIOS)
def test_every_snapshot_query_sorts_once(plant_emit: Path, scenario: str) -> None:
    """Each covering stream's snapshot query is one statement whose EXPLAIN
    has exactly one ORDER_BY operator (Claim 51, snapshot half)."""
    config = scenario_config(scenario)
    _counting, _count_queries, queries = _snapshot_queries(plant_emit, config)
    assert len(queries) == len(config.streams)
    with open_emit(plant_emit) as emit:
        for sql in queries:
            assert plan_operators(emit, sql).count("ORDER_BY") == 1, sql


@pytest.mark.parametrize("scenario", _STATE_CHANGE_SCENARIOS)
def test_snapshot_reads_through_query_batches_after_the_count_closes(
    plant_emit: Path, scenario: str
) -> None:
    """The snapshot reads its rows only through `query_batches` (its `query`
    reads are the pre-pass's scan of `history` and the repeat checks), and every cursor of the `seq` count is
    closed before the first snapshot batch is pulled (Claim 5, snapshot
    half)."""
    config = scenario_config(scenario)
    counting, count_queries, snapshot_queries = _snapshot_queries(plant_emit, config)

    assert counting.sql_of("query_typed") == []
    assert all(
        sql.startswith((HISTORY_SCAN, _REPEAT_CHECK))
        for sql in counting.sql_of("query")
    )
    first_snapshot_batch = next(
        i
        for i, (event, sql) in enumerate(counting.events)
        if event == "batch" and sql in snapshot_queries
    )
    count_closes = [
        i
        for i, (event, sql) in enumerate(counting.events)
        if event == "closed" and sql in count_queries
    ]
    assert len(snapshot_queries) == len(config.streams)
    assert len(count_closes) >= len(count_queries)
    assert count_closes[len(count_queries) - 1] < first_snapshot_batch
