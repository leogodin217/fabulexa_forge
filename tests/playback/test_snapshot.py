"""Tests for tier-1 snapshot / seek: PlaybackSnapshot, PlaybackPosition.

Materialized against minimal in-process emits built via _data_fixtures /
_scenario. Covers the Phase 7 spec's column-order contract, boundary
semantics, seek composition, and accessor errors.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from _support.notices import discard_notice_sink
from _support.sidecar_builder import identity_column, prop_column

from exporters.streaming._helpers import HOLDERS
from fabulexa_forge.anchor import render_ts
from fabulexa_forge.playback import (
    MembershipAtomSelection,
    PlaybackError,
    PlaybackSelection,
    RecordAtomSelection,
    open_playback,
)
from fabulexa_forge.reader.emit import open_emit

from ._data_fixtures import (
    MembershipSpec,
    RecordSpec,
    build_data_emit,
    counter_keys,
)
from ._scenario import (
    ROOM_COLS,
    ROOM_HOLDERS_COLS,
    VAN_COLS,
    build_full_scenario,
    full_selection,
    make_anchor,
)

# ---------------------------------------------------------------------------
# Column order + typed-at-zero-rows
# ---------------------------------------------------------------------------


class TestRecordStateColumns:
    def test_column_order_fold_then_stamp_then_ts(self, tmp_path: Path) -> None:
        emit_dir = build_full_scenario(tmp_path)
        anchor = make_anchor()
        with open_emit(emit_dir) as emit:
            playback = open_playback(
                emit, full_selection(), anchor, discard_notice_sink
            )
            table = playback.snapshot(20).record_state("van")

        assert table.column_names == [
            "record_id",
            "created_sim_time",
            "active",
            "deactivated_at",
            "record_index",
            "origin",
            "origin_number",
            "prop__capacity__units",
            "prop__capacity__allocated",
            "prop__capacity__queue",
            "prop__label",
            "prop__count",
            "created_sim_time_ts",
            "deactivated_at_ts",
        ]

    def test_no_ts_siblings_without_anchor(self, tmp_path: Path) -> None:
        emit_dir = build_full_scenario(tmp_path)
        with open_emit(emit_dir) as emit:
            playback = open_playback(emit, full_selection(), None, discard_notice_sink)
            table = playback.snapshot(20).record_state("van")

        assert "created_sim_time_ts" not in table.column_names
        assert "deactivated_at_ts" not in table.column_names

    def test_typed_at_zero_rows(self, tmp_path: Path) -> None:
        emit_dir = build_full_scenario(tmp_path)
        with open_emit(emit_dir) as emit:
            playback = open_playback(emit, full_selection(), None, discard_notice_sink)
            table = playback.snapshot(5).record_state("van")

        assert table.num_rows == 0
        assert "prop__label" in table.column_names

    def test_presentation_id_present_when_kind_carries_one(
        self, tmp_path: Path
    ) -> None:
        cols = [
            identity_column("fork_path", "VARCHAR"),
            identity_column("record_id", "VARCHAR"),
            {"name": "presentation_id", "type": "BIGINT"},
            {"name": "created_sim_time", "type": "BIGINT"},
            {"name": "active", "type": "BOOLEAN"},
            {"name": "deactivated_at", "type": "BIGINT"},
            {"name": "last_mutation_sim_time", "type": "BIGINT"},
            identity_column("record_index", "BIGINT"),
            prop_column(
                "prop__name",
                "VARCHAR",
                history_tracked=False,
                temporal_class="constant",
            ),
        ]
        rows = [("trunk", "g1", 5001, 10, True, None, 10, 0, "Alice")]
        emit_dir = build_data_emit(
            tmp_path,
            records=[RecordSpec("guest", cols, rows)],
            extra=counter_keys("guest"),
        )
        selection = PlaybackSelection(
            records=(
                RecordAtomSelection(kind="guest", properties=None, record_ids=None),
            ),
            memberships=(),
        )
        with open_emit(emit_dir) as emit:
            playback = open_playback(emit, selection, None, discard_notice_sink)
            table = playback.snapshot(10).record_state("guest")

        assert "presentation_id" in table.column_names
        assert table.column("presentation_id").to_pylist() == ["5001"]

    def test_presentation_id_absent_when_identity_suppresses_it(
        self, tmp_path: Path
    ) -> None:
        cols = [
            identity_column("fork_path", "VARCHAR"),
            identity_column("record_id", "VARCHAR"),
            {"name": "presentation_id", "type": "BIGINT"},
            {"name": "created_sim_time", "type": "BIGINT"},
            {"name": "active", "type": "BOOLEAN"},
            {"name": "deactivated_at", "type": "BIGINT"},
            {"name": "last_mutation_sim_time", "type": "BIGINT"},
            identity_column("record_index", "BIGINT"),
            prop_column(
                "prop__name",
                "VARCHAR",
                history_tracked=False,
                temporal_class="constant",
            ),
        ]
        rows = [("trunk", "g1", 5001, 10, True, None, 10, 0, "Alice")]
        emit_dir = build_data_emit(
            tmp_path,
            records=[RecordSpec("guest", cols, rows)],
            extra=counter_keys("guest"),
        )
        selection = PlaybackSelection(
            records=(
                RecordAtomSelection(
                    kind="guest",
                    properties=None,
                    record_ids=None,
                    identity=("record_id",),
                ),
            ),
            memberships=(),
        )
        with open_emit(emit_dir) as emit:
            playback = open_playback(emit, selection, None, discard_notice_sink)
            table = playback.snapshot(10).record_state("guest")

        assert "presentation_id" not in table.column_names
        assert "record_id" in table.column_names


class TestMembershipStateColumns:
    def test_left_sim_time_never_present_stamp_and_ts_ordered(
        self, tmp_path: Path
    ) -> None:
        emit_dir = build_full_scenario(tmp_path)
        anchor = make_anchor()
        with open_emit(emit_dir) as emit:
            playback = open_playback(
                emit, full_selection(), anchor, discard_notice_sink
            )
            table = playback.snapshot(20).membership_state("room", HOLDERS)

        assert table.column_names == [
            "record_id",
            "joined_sim_time",
            "join_index",
            "elem__role",
            "elem__claim",
            "member__subject__kind",
            "member__subject__id",
            "joined_sim_time_ts",
        ]
        assert "left_sim_time" not in table.column_names

    def test_typed_at_zero_rows(self, tmp_path: Path) -> None:
        emit_dir = build_full_scenario(tmp_path)
        with open_emit(emit_dir) as emit:
            playback = open_playback(emit, full_selection(), None, discard_notice_sink)
            table = playback.snapshot(5).membership_state("room", HOLDERS)

        assert table.num_rows == 0
        assert "elem__role" in table.column_names


# ---------------------------------------------------------------------------
# Population and boundary semantics
# ---------------------------------------------------------------------------


class TestBoundarySemantics:
    def test_record_created_after_t_absent(self, tmp_path: Path) -> None:
        emit_dir = build_full_scenario(tmp_path)
        with open_emit(emit_dir) as emit:
            playback = open_playback(emit, full_selection(), None, discard_notice_sink)
            before = playback.snapshot(7).record_state("van")
            at = playback.snapshot(8).record_state("van")

        assert before.num_rows == 0
        assert at.column("record_id").to_pylist() == ["w1"]

    @pytest.mark.nonconformant_emit(
        checks={"C10"},
        reason="an interval that leaves as it joins: the snapshot must be total on it",
    )
    def test_zero_width_membership_interval_contains_no_t(self, tmp_path: Path) -> None:
        holder_rows = [("trunk", "p1", 10, 10, "lead")]
        emit_dir = build_data_emit(
            tmp_path,
            records=[RecordSpec("room", ROOM_COLS, [])],
            memberships=[
                MembershipSpec("room", HOLDERS, ROOM_HOLDERS_COLS, holder_rows)
            ],
        )
        selection = PlaybackSelection(
            records=(),
            memberships=(
                MembershipAtomSelection(
                    owner_kind="room",
                    property_name=HOLDERS,
                    fields=None,
                    owner_record_ids=None,
                ),
            ),
        )
        with open_emit(emit_dir) as emit:
            playback = open_playback(emit, selection, None, discard_notice_sink)
            table = playback.snapshot(10).membership_state("room", HOLDERS)

        assert table.num_rows == 0

    def test_snapshot_0_includes_records_created_at_0(self, tmp_path: Path) -> None:
        van_rows = [("trunk", "w0", 0, True, None, 0, 0, "Gadget", "1")]
        count_seed = [("trunk", "van", "w0", "count", 0, "1")]
        emit_dir = build_data_emit(
            tmp_path,
            records=[RecordSpec("van", VAN_COLS, van_rows)],
            history_rows=count_seed,
        )
        selection = PlaybackSelection(
            records=(
                RecordAtomSelection(kind="van", properties=None, record_ids=None),
            ),
            memberships=(),
        )
        with open_emit(emit_dir) as emit:
            playback = open_playback(emit, selection, None, discard_notice_sink)
            table = playback.snapshot(0).record_state("van")

        assert table.column("record_id").to_pylist() == ["w0"]

    def test_at_sim_time_past_slice_bound_final_state_no_error(
        self, tmp_path: Path
    ) -> None:
        emit_dir = build_full_scenario(tmp_path)
        with open_emit(emit_dir) as emit:
            playback = open_playback(emit, full_selection(), None, discard_notice_sink)
            far_future = playback.snapshot(10_000).record_state("room")

        rows = {r["record_id"]: r for r in far_future.to_pylist()}
        assert rows["p1"]["active"] is False
        assert rows["p1"]["deactivated_at"] == 25
        assert rows["p2"]["active"] is True


# ---------------------------------------------------------------------------
# ts rendering
# ---------------------------------------------------------------------------


class TestTsRendering:
    def test_ts_sibling_matches_shared_renderer(self, tmp_path: Path) -> None:
        emit_dir = build_full_scenario(tmp_path)
        anchor = make_anchor()
        with open_emit(emit_dir) as emit:
            playback = open_playback(
                emit, full_selection(), anchor, discard_notice_sink
            )
            table = playback.snapshot(20).record_state("van")

        row = table.to_pylist()[0]
        assert row["created_sim_time_ts"] == render_ts(row["created_sim_time"], anchor)


# ---------------------------------------------------------------------------
# seek
# ---------------------------------------------------------------------------


class TestSeek:
    def test_position_snapshot_equals_playback_snapshot(self, tmp_path: Path) -> None:
        emit_dir = build_full_scenario(tmp_path)
        with open_emit(emit_dir) as emit:
            playback = open_playback(emit, full_selection(), None, discard_notice_sink)
            position = playback.seek(20)
            from_position = position.snapshot().record_state("van").to_pylist()
            from_playback = playback.snapshot(20).record_state("van").to_pylist()

        assert from_position == from_playback

    def test_position_events_equal_events_t_plus_1(self, tmp_path: Path) -> None:
        emit_dir = build_full_scenario(tmp_path)
        with open_emit(emit_dir) as emit:
            playback = open_playback(emit, full_selection(), None, discard_notice_sink)
            position = playback.seek(20)
            from_position = list(position.events())
            from_playback = list(playback.events(21, None))

        assert [(e.seq, e.op, e.record_id) for e in from_position] == [
            (e.seq, e.op, e.record_id) for e in from_playback
        ]

    def test_both_halves_lazy_and_independently_pullable(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        emit_dir = build_full_scenario(tmp_path)
        with open_emit(emit_dir) as emit:
            playback = open_playback(emit, full_selection(), None, discard_notice_sink)
            calls = {"n": 0}
            original_query_typed = emit.query_typed

            def _tracking_query_typed(
                sql: str, parameters: tuple[object, ...]
            ) -> object:
                calls["n"] += 1
                return original_query_typed(sql, parameters)

            monkeypatch.setattr(emit, "query_typed", _tracking_query_typed)

            position = playback.seek(20)
            events_iter = position.events()
            assert calls["n"] == 0

            next(events_iter)
            assert calls["n"] == 0  # events reads via emit.query, not query_typed

            position.snapshot().record_state("van")
            assert calls["n"] == 1


# ---------------------------------------------------------------------------
# Accessor errors
# ---------------------------------------------------------------------------


class TestAccessorErrors:
    def test_unselected_kind_raises(self, tmp_path: Path) -> None:
        emit_dir = build_full_scenario(tmp_path)
        selection = PlaybackSelection(
            records=(
                RecordAtomSelection(kind="van", properties=None, record_ids=None),
            ),
            memberships=(),
        )
        with open_emit(emit_dir) as emit:
            playback = open_playback(emit, selection, None, discard_notice_sink)
            snapshot = playback.snapshot(20)
            with pytest.raises(PlaybackError):
                snapshot.record_state("room")

    def test_unselected_membership_raises(self, tmp_path: Path) -> None:
        emit_dir = build_full_scenario(tmp_path)
        selection = PlaybackSelection(
            records=(),
            memberships=(
                MembershipAtomSelection(
                    owner_kind="van",
                    property_name=HOLDERS,
                    fields=None,
                    owner_record_ids=None,
                ),
            ),
        )
        with open_emit(emit_dir) as emit:
            playback = open_playback(emit, selection, None, discard_notice_sink)
            snapshot = playback.snapshot(20)
            with pytest.raises(PlaybackError):
                snapshot.membership_state("room", HOLDERS)

    def test_repeated_access_returns_identical_table(self, tmp_path: Path) -> None:
        emit_dir = build_full_scenario(tmp_path)
        with open_emit(emit_dir) as emit:
            playback = open_playback(emit, full_selection(), None, discard_notice_sink)
            snapshot = playback.snapshot(20)
            first = snapshot.record_state("van")
            second = snapshot.record_state("van")

        assert first is second

    def test_repeated_membership_access_returns_identical_table(
        self, tmp_path: Path
    ) -> None:
        emit_dir = build_full_scenario(tmp_path)
        with open_emit(emit_dir) as emit:
            playback = open_playback(emit, full_selection(), None, discard_notice_sink)
            snapshot = playback.snapshot(20)
            first = snapshot.membership_state("van", HOLDERS)
            second = snapshot.membership_state("van", HOLDERS)

        assert first is second


# ---------------------------------------------------------------------------
# at_sim_time validation
# ---------------------------------------------------------------------------


class TestAtSimTimeBounds:
    def test_negative_snapshot_raises(self, tmp_path: Path) -> None:
        emit_dir = build_full_scenario(tmp_path)
        with open_emit(emit_dir) as emit:
            playback = open_playback(emit, full_selection(), None, discard_notice_sink)
            with pytest.raises(PlaybackError):
                playback.snapshot(-1)

    def test_negative_seek_raises(self, tmp_path: Path) -> None:
        emit_dir = build_full_scenario(tmp_path)
        with open_emit(emit_dir) as emit:
            playback = open_playback(emit, full_selection(), None, discard_notice_sink)
            with pytest.raises(PlaybackError):
                playback.seek(-1)
