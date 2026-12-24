"""Tests for the streaming engine: iter_stream_events, StreamEvent, build_topic_set.

Materialized against minimal in-process emits built via the reader. Covers
the declared-stream grammar (KindStream / MembershipStream / StreamConfig):
per-stream folds, payload-independent event sets, stream-name
merge/interleave, overlapping-stream multiplicity, business rules (each
message leading with the stream name), and Layer-A-only routing.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from _support.notices import discard_notice_sink
from _support.sidecar_builder import (
    Defect,
    identity_column,
    key_space,
    partition_key,
)
from playback._data_fixtures import MembershipSpec, RecordSpec, build_data_emit

from fabulexa_forge.anchor import EffectiveAnchor
from fabulexa_forge.config.models import KindStream, MembershipStream, StreamConfig
from fabulexa_forge.errors import (
    ElectionPresentationUndeclared,
    ExportError,
    RenderKeyResolves,
    StreamChangeScopeUnresolvable,
    StreamIdentityMissingElected,
    StreamIdentityUnavailable,
    StreamPropertyNotAddressable,
    StreamRenameUnresolvable,
)
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.streaming.engine import (
    StreamIdentity,
    StreamResolution,
    build_stream_identity,
    build_topic_set,
    iter_resolved_stream_events,
    iter_stream_events,
    resolve_identity_projection,
    resolve_streams,
)
from fabulexa_forge.exporters.streaming.presentation import (
    IdentityProjection,
    resolve_membership_output_columns,
    resolve_stream_output_columns,
)
from fabulexa_forge.notices import Notice
from fabulexa_forge.reader.emit import Emit, open_emit
from fabulexa_forge.reader.errors import TemporalClassUnavailableError

from ._helpers import write_positional_emit

# ---------------------------------------------------------------------------
# Column definitions
# ---------------------------------------------------------------------------

_RECORD_COLS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
    {
        "name": "prop__status",
        "type": "VARCHAR",
        "history_tracked": True,
        "temporal_class": "tracked",
    },
    {
        "name": "prop__label",
        "type": "VARCHAR",
        "history_tracked": False,
        "temporal_class": "constant",
    },
]

_RECORD_COLS_WITH_PID: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "presentation_id", "type": "BIGINT"},
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
    {
        "name": "prop__name",
        "type": "VARCHAR",
        "history_tracked": True,
        "temporal_class": "tracked",
    },
]

_HISTORY_COLS: list[dict[str, object]] = [
    {"name": "fork_path", "type": "VARCHAR"},
    {"name": "kind", "type": "VARCHAR"},
    {"name": "record_id", "type": "VARCHAR"},
    {"name": "property", "type": "VARCHAR"},
    {"name": "sim_time", "type": "BIGINT"},
    {"name": "value", "type": "VARCHAR"},
]

#: A flat-kind whole-column presentation_keys claim for kind 'item' — the
#: registry `resolve_identity_projection`'s widened presentation_id gate
#: consults when a stream publishes presentation_id.
_ITEM_PRESENTATION_KEYS: dict[str, object] = {
    "item": {"key": partition_key(key_space("counter", prefix="I_", width=3, start=1))}
}

#: The default identity projection every non-election-focused resolver call
#: in this file uses: the byte-identical 'record_id' surface, published once.
_RECORD_ID_IDENTITY = IdentityProjection(elected="record_id", published=("record_id",))


# ---------------------------------------------------------------------------
# Emit builder helpers
# ---------------------------------------------------------------------------


def _honest_rows(
    kind: str,
    cols: list[dict[str, object]],
    record_rows: list[tuple[Any, ...]],
    history_rows: list[tuple[Any, ...]],
    slice_at: dict[str, int],
) -> list[tuple[Any, ...]]:
    """Return ``record_rows`` with every history-tracked cell set to the latest
    ``history`` value at or before its branch's ``slice_at`` (NULL with no row).

    The call sites hand-write a tracked cell as the record's first value, which
    disagrees with a later ``history`` row (r1 ``status`` 'a' against 'c'@30 or
    'b'@20) — a contract-dishonest emit that streams a closing ``r``. Deriving
    the cells keeps every test's intent on a contract-honest emit.
    """
    tracked = {
        index: str(col["name"]).removeprefix("prop__")
        for index, col in enumerate(cols)
        if col.get("history_tracked") is True
    }
    honest: list[tuple[Any, ...]] = []
    for row in record_rows:
        cells = list(row)
        fork_path, record_id = row[0], row[1]
        for index, prop in tracked.items():
            known = sorted(
                (h[4], h[5])
                for h in history_rows
                if (h[0], h[1], h[2], h[3]) == (fork_path, kind, record_id, prop)
                and h[4] <= slice_at[fork_path]
            )
            cells[index] = known[-1][1] if known else None
        honest.append(tuple(cells))
    return honest


def _without_presentation_keys(sidecar: dict[str, object]) -> dict[str, object]:
    """The sidecar with its `presentation_keys` block left out."""
    del sidecar["presentation_keys"]
    return sidecar


def _build_single_kind_emit(
    tmp_path: Path,
    kind: str,
    record_rows: list[tuple[Any, ...]],
    history_rows: list[tuple[Any, ...]],
    record_cols: list[dict[str, object]] | None = None,
    n_branches: int = 1,
    extra: dict[str, object] | None = None,
    slice_at: int = 9999,
    defect: Defect | None = None,
) -> Path:
    """Build a minimal emit with one kind and optional multi-branch support.

    Tracked cells are re-based onto ``history`` (see ``_honest_rows``).
    `defect` is the one-branch emit's named defect; two branches carry their
    own.
    """
    branches: list[dict[str, object]] = [
        {"fork_path": "trunk", "parent": None, "forked_at": None, "slice_at": slice_at}
    ]
    if n_branches != 1:
        branches.append(
            {
                "fork_path": "trunk@alt",
                "parent": "trunk",
                "forked_at": 0,
                "slice_at": 100,
            }
        )
    cols = record_cols or _RECORD_COLS
    slices = {str(b["fork_path"]): int(str(b["slice_at"])) for b in branches}
    return write_positional_emit(
        tmp_path,
        records={
            kind: (cols, _honest_rows(kind, cols, record_rows, history_rows, slices))
        },
        history=history_rows,
        branches=branches,
        extra=extra,
        # The vendored schema pins branches to exactly one entry; the
        # multi-branch guard fixture is schema-invalid by construction.
        defect=defect
        if n_branches == 1
        else Defect(name="two-branches", schema_valid=False),
    )


def _build_two_kind_emit(
    tmp_path: Path,
    kind_a: str,
    kind_a_rows: list[tuple[Any, ...]],
    kind_b: str,
    kind_b_rows: list[tuple[Any, ...]],
    history_rows: list[tuple[Any, ...]],
    cols_a: list[dict[str, object]] | None = None,
    cols_b: list[dict[str, object]] | None = None,
) -> Path:
    """Build a minimal emit with two kinds.

    Tracked cells are re-based onto ``history`` (see ``_honest_rows``). The
    emit is single-branch: trunk at the helper's ``slice_at`` 9999.
    """
    a_cols = cols_a or _RECORD_COLS
    b_cols = cols_b or _RECORD_COLS
    slice_at = {"trunk": 9999}
    return write_positional_emit(
        tmp_path,
        records={
            kind_a: (
                a_cols,
                _honest_rows(kind_a, a_cols, kind_a_rows, history_rows, slice_at),
            ),
            kind_b: (
                b_cols,
                _honest_rows(kind_b, b_cols, kind_b_rows, history_rows, slice_at),
            ),
        },
        history=history_rows,
    )


# ---------------------------------------------------------------------------
# Config builder helpers
# ---------------------------------------------------------------------------


def _kind_stream(name: str, kind: str, properties: list[str]) -> KindStream:
    """Build one KindStream declaration."""
    return KindStream(name=name, kind=kind, properties=properties)


def _state_changes_config(streams: list[KindStream]) -> StreamConfig:
    """Build a content='state-changes' StreamConfig from KindStream declarations."""
    return StreamConfig(content="state-changes", streams=streams)


def _single_kind_config(kind: str, properties: list[str]) -> StreamConfig:
    """Build a single-stream state-changes config named after its kind."""
    return _state_changes_config([_kind_stream(kind, kind, properties)])


def _membership_stream(
    name: str,
    owner_kind: str,
    property_name: str,
    fields: list[str],
) -> MembershipStream:
    """Build one MembershipStream declaration."""
    return MembershipStream(
        name=name,
        membership={"kind": owner_kind, "property": property_name},
        fields=fields,
    )


def _membership_events_config(streams: list[MembershipStream]) -> StreamConfig:
    """Build a content='membership-events' StreamConfig from declarations."""
    return StreamConfig(content="membership-events", streams=streams)


# ---------------------------------------------------------------------------
# seq tests
# ---------------------------------------------------------------------------


class TestSeq:
    """seq is 1-based, monotonic, gap-free, spanning all streams."""

    def test_seq_is_one_based_monotonic_gap_free(self, tmp_path: Path) -> None:
        """seq starts at 1, increments by 1, never gaps."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[
                ("trunk", "r1", 10, True, None, 10, 0, "a", "x"),
                ("trunk", "r2", 20, True, None, 20, 1, "b", "y"),
            ],
            history_rows=[
                ("trunk", "item", "r1", "status", 10, "a"),
                ("trunk", "item", "r2", "status", 20, "b"),
                ("trunk", "item", "r1", "status", 30, "c"),
            ],
        )
        config = _single_kind_config("item", ["status"])
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        seqs = [e.seq for e in events]
        assert seqs[0] == 1
        assert seqs == list(range(1, len(events) + 1))

    def test_seq_spans_all_streams_not_reset(self, tmp_path: Path) -> None:
        """seq does not reset between streams — it is a single global counter."""
        emit_dir = _build_two_kind_emit(
            tmp_path,
            "alpha",
            [("trunk", "a1", 10, True, None, 10, 0, "x", "p")],
            "beta",
            [("trunk", "b1", 20, True, None, 20, 0, "y", "q")],
            history_rows=[
                ("trunk", "alpha", "a1", "status", 10, "x"),
                ("trunk", "beta", "b1", "status", 20, "y"),
            ],
        )
        config = _state_changes_config(
            [_kind_stream("alpha", "alpha", []), _kind_stream("beta", "beta", [])]
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        assert len(events) == 2
        seqs = [e.seq for e in events]
        assert seqs == [1, 2]


# ---------------------------------------------------------------------------
# Ordering / stream-name interleave tests
# ---------------------------------------------------------------------------


class TestStreamNameInterleave:
    """Cross-stream ordering follows the canonical merge key (..., stream_name, ...)."""

    def test_cross_stream_interleave_by_sim_time(self, tmp_path: Path) -> None:
        """Events from different streams interleave by event_sim_time."""
        # alpha record at t=5, beta record at t=3 — beta should come first
        emit_dir = _build_two_kind_emit(
            tmp_path,
            "alpha",
            [("trunk", "a1", 5, True, None, 5, 0, "x", "p")],
            "beta",
            [("trunk", "b1", 3, True, None, 3, 0, "y", "q")],
            history_rows=[
                ("trunk", "alpha", "a1", "status", 5, "x"),
                ("trunk", "beta", "b1", "status", 3, "y"),
            ],
        )
        config = _state_changes_config(
            [_kind_stream("alpha", "alpha", []), _kind_stream("beta", "beta", [])]
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        assert [e.topic for e in events] == ["beta", "alpha"]

    def test_same_instant_same_class_interleaves_by_stream_name_not_kind(
        self, tmp_path: Path
    ) -> None:
        """The tiebreak is the declaring stream's name, not the underlying kind —
        naming a stream 'a_feed' for kind 'zeta' and 'z_feed' for kind 'alpha'
        reverses the kind-alphabetical order."""
        emit_dir = _build_two_kind_emit(
            tmp_path,
            "zeta",
            [("trunk", "z1", 10, True, None, 10, 0, "x", "p")],
            "alpha",
            [("trunk", "a1", 10, True, None, 10, 0, "y", "q")],
            history_rows=[
                ("trunk", "zeta", "z1", "status", 10, "x"),
                ("trunk", "alpha", "a1", "status", 10, "y"),
            ],
        )
        config = _state_changes_config(
            [
                _kind_stream("a_feed", "zeta", []),
                _kind_stream("z_feed", "alpha", []),
            ]
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        # stream-name order (a_feed < z_feed) wins, even though kind-alphabetical
        # order (alpha < zeta) would put the other event first.
        assert [e.topic for e in events] == ["a_feed", "z_feed"]
        assert [e.record_id for e in events] == ["z1", "a1"]

    def test_seq_global_1_based_across_streams(self, tmp_path: Path) -> None:
        """seq is a single 1-based counter across every declared stream."""
        emit_dir = _build_two_kind_emit(
            tmp_path,
            "alpha",
            [("trunk", "a1", 10, True, None, 10, 0, "x", "p")],
            "beta",
            [("trunk", "b1", 30, True, None, 30, 0, "y", "q")],
            history_rows=[
                ("trunk", "alpha", "a1", "status", 10, "x"),
                ("trunk", "beta", "b1", "status", 30, "y"),
            ],
        )
        config = _state_changes_config(
            [_kind_stream("alpha", "alpha", []), _kind_stream("beta", "beta", [])]
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        assert [e.seq for e in events] == [1, 2]


class TestOverlappingStreamMultiplicity:
    """Two streams covering the same population each emit their own event."""

    def test_overlapping_streams_emit_one_event_each_with_distinct_seq(
        self, tmp_path: Path
    ) -> None:
        """The same kind fed to an 'all' stream and a scoped stream both emit the
        record's create event — same record_id/event_sim_time/op, distinct seq
        and distinct topic (the declaring stream's name)."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, True, None, 10, 0, "a", "x")],
            history_rows=[("trunk", "item", "r1", "status", 10, "a")],
        )
        config = _state_changes_config(
            [
                _kind_stream("all_items", "item", []),
                _kind_stream("status_items", "item", ["status"]),
            ]
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        assert len(events) == 2
        assert {e.topic for e in events} == {"all_items", "status_items"}
        assert all(e.record_id == "r1" for e in events)
        assert all(e.op == "c" for e in events)
        assert all(e.event_sim_time == 10 for e in events)
        assert len({e.seq for e in events}) == 2


# ---------------------------------------------------------------------------
# Payload-independent event set tests
# ---------------------------------------------------------------------------


class TestPayloadIndependentEventSet:
    """Event membership is a fact of the population; projection never affects it."""

    def test_two_streams_different_properties_yield_identical_event_keys(
        self, tmp_path: Path
    ) -> None:
        """Two streams over the same kind with different `properties` yield
        identical (op, record_id, event_sim_time) sequences."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, True, None, 20, 0, "a", "x")],
            history_rows=[
                ("trunk", "item", "r1", "status", 10, "a"),
                ("trunk", "item", "r1", "status", 20, "b"),
            ],
        )
        config = _state_changes_config(
            [
                _kind_stream("full", "item", ["status", "label"]),
                _kind_stream("empty", "item", []),
            ]
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        by_stream = {
            name: sorted(
                (e.op, e.record_id, e.event_sim_time) for e in events if e.topic == name
            )
            for name in ("full", "empty")
        }
        assert by_stream["full"] == by_stream["empty"]
        assert len(by_stream["full"]) == 2  # create + one update

    def test_properties_empty_yields_full_event_set_identity_only_after_image(
        self, tmp_path: Path
    ) -> None:
        """properties: [] yields the full event set (c/u/d), each after-image
        carrying only identity columns (record_id, presentation_id) — no prop__."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, False, 50, 50, 0, "a", "x")],
            history_rows=[
                ("trunk", "item", "r1", "status", 10, "a"),
                ("trunk", "item", "r1", "status", 30, "b"),
            ],
        )
        config = _single_kind_config("item", [])
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        ops = {e.op for e in events}
        assert ops == {"c", "u", "d"}
        for e in events:
            if e.after is not None:
                assert list(e.after.keys()) == ["record_id"]


# ---------------------------------------------------------------------------


class TestRecordIdentity:
    """record_id is set correctly on events; a minted presentation_id column
    never auto-publishes to the after-image (no election addresses it)."""

    def test_record_id_is_set_on_every_op(self, tmp_path: Path) -> None:
        """record_id is populated on c, u, and d events."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, False, 50, 50, 0, "a", "x")],
            history_rows=[
                ("trunk", "item", "r1", "status", 10, "a"),
                ("trunk", "item", "r1", "status", 30, "b"),
            ],
        )
        config = _single_kind_config("item", ["status"])
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        ops = {e.op for e in events}
        assert ops == {"c", "u", "d"}
        for e in events:
            assert e.record_id == "r1"

    def test_presentation_id_absent_from_after_image_under_default_election(
        self, tmp_path: Path
    ) -> None:
        """A kind's own presentation_id column never surfaces in the
        after-image under the default (record_id) election, even when the
        kind mints one — the retired auto-published surrogate."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 1001, 10, True, None, 10, 0, "Alice")],
            history_rows=[("trunk", "item", "r1", "name", 10, "Alice")],
            record_cols=_RECORD_COLS_WITH_PID,
            extra={"presentation_keys": _ITEM_PRESENTATION_KEYS},
        )
        config = _single_kind_config("item", [])
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        creates = [e for e in events if e.op == "c"]
        assert len(creates) == 1
        assert creates[0].after == {"record_id": "r1"}
        assert creates[0].key_column == "record_id"
        assert creates[0].key_value == "r1"


# ---------------------------------------------------------------------------
# After-image tests
# ---------------------------------------------------------------------------


class TestAfterImage:
    """after is None on delete; record_id present on c/u."""

    def test_delete_event_has_none_after(self, tmp_path: Path) -> None:
        """A 'd' event has after=None; record_id is still set."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, False, 50, 50, 0, "a", "x")],
            history_rows=[("trunk", "item", "r1", "status", 10, "a")],
        )
        config = _single_kind_config("item", [])
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        deletes = [e for e in events if e.op == "d"]
        assert len(deletes) == 1
        assert deletes[0].after is None
        assert deletes[0].record_id == "r1"

    def test_create_event_has_after_with_record_id(self, tmp_path: Path) -> None:
        """A 'c' event has after containing record_id."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, True, None, 10, 0, "a", "x")],
            history_rows=[("trunk", "item", "r1", "status", 10, "a")],
        )
        config = _single_kind_config("item", ["label"])
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        creates = [e for e in events if e.op == "c"]
        assert len(creates) == 1
        assert creates[0].after is not None
        assert creates[0].after["record_id"] == "r1"
        assert creates[0].after["label"] == "x"


# ---------------------------------------------------------------------------
# Timestamp rendering tests
# ---------------------------------------------------------------------------


class TestTimestampRendering:
    """ts rendering: anchored ISO-8601 string or raw int."""

    def test_raw_ts_is_event_sim_time_int_when_no_anchor(self, tmp_path: Path) -> None:
        """With anchor=None, ts is the raw event_sim_time integer."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[
                ("trunk", "r1", 42_000_000_000, True, None, 42_000_000_000, 0, "a", "x")
            ],
            history_rows=[("trunk", "item", "r1", "status", 42_000_000_000, "a")],
            slice_at=42_000_000_000,
        )
        config = _single_kind_config("item", [])
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        creates = [e for e in events if e.op == "c"]
        assert len(creates) == 1
        assert creates[0].ts == 42_000_000_000

    def test_anchored_ts_is_iso8601_string_with_offset(self, tmp_path: Path) -> None:
        """With a resolved anchor, ts is an offset-bearing ISO-8601 string."""
        start = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
        anchor = EffectiveAnchor(start_instant=start, timezone=ZoneInfo("UTC"))
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[
                (
                    "trunk",
                    "r1",
                    3_600_000_000_000,
                    True,
                    None,
                    3_600_000_000_000,
                    0,
                    "a",
                    "x",
                )
            ],
            history_rows=[("trunk", "item", "r1", "status", 3_600_000_000_000, "a")],
            slice_at=3_600_000_000_000,
        )
        config = _single_kind_config("item", [])
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(
                    emit, config, anchor, notice_sink=discard_notice_sink
                )
            )

        creates = [e for e in events if e.op == "c"]
        assert len(creates) == 1
        ts = creates[0].ts
        assert isinstance(ts, str)
        assert "+00:00" in ts
        assert "2026-01-01T01:00:00" in ts

    def test_anchored_ts_utc_frame_for_dst_boundary(self, tmp_path: Path) -> None:
        """Elapsed sim_time is added in UTC (not wall-clock), yielding the true
        offset across a DST boundary."""
        start = datetime(2026, 3, 29, 0, 0, 0, tzinfo=timezone.utc)
        anchor = EffectiveAnchor(
            start_instant=start, timezone=ZoneInfo("Europe/London")
        )
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[
                (
                    "trunk",
                    "r1",
                    7_200_000_000_000,
                    True,
                    None,
                    7_200_000_000_000,
                    0,
                    "a",
                    "x",
                )
            ],
            history_rows=[("trunk", "item", "r1", "status", 7_200_000_000_000, "a")],
            slice_at=7_200_000_000_000,
        )
        config = _single_kind_config("item", [])
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(
                    emit, config, anchor, notice_sink=discard_notice_sink
                )
            )

        creates = [e for e in events if e.op == "c"]
        assert len(creates) == 1
        ts = creates[0].ts
        assert isinstance(ts, str)
        assert "+01:00" in ts
        assert "2026-03-29T03:00:00" in ts


# ---------------------------------------------------------------------------
# Layer-A-only routing: topic == stream name, route_table == the kind
# ---------------------------------------------------------------------------


class TestLayerAOnlyRouting:
    """topic is always the declaring stream's name; route_table is the leaf
    (the kind for a kind stream)."""

    def test_kind_stream_topic_is_stream_name_route_table_is_kind(
        self, tmp_path: Path
    ) -> None:
        """A flat-kind stream's topic is its declared name; route_table is the
        bare kind, decoupled from the stream name."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, True, None, 10, 0, "a", "x")],
            history_rows=[("trunk", "item", "r1", "status", 10, "a")],
        )
        config = _state_changes_config([_kind_stream("items_feed", "item", [])])
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        assert len(events) == 1
        assert events[0].topic == "items_feed"
        assert events[0].route_table == "item"

    def test_membership_stream_route_table_is_owner_double_underscore_property(
        self, tmp_path: Path
    ) -> None:
        """A membership stream's route_table is <owner_kind>__<property>; its
        topic is the declared name, independent of that leaf."""
        emit_dir = _build_single_membership_emit(
            tmp_path,
            "queue",
            "waiters",
            _MEMBERSHIP_BASIC_COLS,
            [("trunk", "r1", 10, None)],
        )
        config = _membership_events_config(
            [_membership_stream("wait_events", "engine__queue", "waiters", [])]
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        assert len(events) == 1
        assert events[0].topic == "wait_events"
        assert events[0].route_table == "engine__queue__waiters"


# ---------------------------------------------------------------------------
# Business rules: each message leads with the stream name
# ---------------------------------------------------------------------------


class TestStreamKindResolvable:
    """Unknown kind raises ExportError, naming the stream, before any fold runs."""

    def test_unknown_kind_raises_export_error(self, tmp_path: Path) -> None:
        """A kind not in the sidecar raises ExportError naming the stream."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, True, None, 10, 0, "a", "x")],
            history_rows=[("trunk", "item", "r1", "status", 10, "a")],
        )
        config = _state_changes_config([_kind_stream("ghosts", "ghost", [])])
        with open_emit(emit_dir) as emit:
            with pytest.raises(
                ExportError,
                match="stream 'ghosts': kind 'ghost' has no records__ghost table",
            ):
                list(
                    iter_stream_events(
                        emit, config, None, notice_sink=discard_notice_sink
                    )
                )

    def test_bad_kind_fails_even_when_other_streams_valid(self, tmp_path: Path) -> None:
        """Validation fails on the bad stream even if other streams would succeed."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, True, None, 10, 0, "a", "x")],
            history_rows=[("trunk", "item", "r1", "status", 10, "a")],
        )
        config = _state_changes_config(
            [_kind_stream("items", "item", []), _kind_stream("ghosts", "ghost", [])]
        )
        with open_emit(emit_dir) as emit:
            with pytest.raises(ExportError, match="stream 'ghosts': .*records__ghost"):
                list(
                    iter_stream_events(
                        emit, config, None, notice_sink=discard_notice_sink
                    )
                )


class TestStreamPropertyResolvable:
    """Unknown property raises ExportError, naming the stream."""

    def test_unknown_property_raises_export_error(self, tmp_path: Path) -> None:
        """A property not in the sidecar raises ExportError naming the stream."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, True, None, 10, 0, "a", "x")],
            history_rows=[("trunk", "item", "r1", "status", 10, "a")],
        )
        config = _state_changes_config([_kind_stream("items", "item", ["nonexistent"])])
        with open_emit(emit_dir) as emit:
            with pytest.raises(
                ExportError,
                match=(
                    "stream 'items': property 'nonexistent'"
                    " has no prop__nonexistent column"
                ),
            ):
                list(
                    iter_stream_events(
                        emit, config, None, notice_sink=discard_notice_sink
                    )
                )


class TestStreamNamingWrapEndToEnd:
    """StreamRenameUnresolvable is wrapped with the stream-name prefix when
    it surfaces through iter_stream_events, not just via a direct call to
    the unwrapped resolver."""

    def test_rename_key_unresolvable_prefixes_stream_name(self, tmp_path: Path) -> None:
        """A rename key naming no selected property raises with the
        stream-name-prefixed message, not the resolver's bare message."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, True, None, 10, 0, "a", "x")],
            history_rows=[("trunk", "item", "r1", "status", 10, "a")],
        )
        config = _state_changes_config(
            [
                KindStream(
                    name="items",
                    kind="item",
                    properties=["status"],
                    rename={"bogus": "renamed"},
                )
            ]
        )
        with open_emit(emit_dir) as emit:
            with pytest.raises(
                StreamRenameUnresolvable,
                match="stream 'items': rename key 'bogus' names no selected property",
            ):
                list(
                    iter_stream_events(
                        emit, config, None, notice_sink=discard_notice_sink
                    )
                )


class TestSingleBranch:
    """Multi-branch emit raises ExportError."""

    def test_multi_branch_emit_raises_export_error(self, tmp_path: Path) -> None:
        """A multi-branch emit raises ExportError with require_single_branch's message."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, True, None, 10, 0, "a", "x")],
            history_rows=[("trunk", "item", "r1", "status", 10, "a")],
            n_branches=2,
        )
        config = _single_kind_config("item", [])
        with open_emit(emit_dir) as emit:
            with pytest.raises(ExportError, match="single-branch emit"):
                list(
                    iter_stream_events(
                        emit, config, None, notice_sink=discard_notice_sink
                    )
                )


class TestEagerValidation:
    """iter_stream_events raises ExportError before the first next() on bad config."""

    def test_unknown_kind_raises_before_next(self, tmp_path: Path) -> None:
        """ExportError for unknown kind is raised at call time, not at next()."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, True, None, 10, 0, "a", "x")],
            history_rows=[("trunk", "item", "r1", "status", 10, "a")],
        )
        config = _state_changes_config([_kind_stream("ghosts", "ghost", [])])
        with open_emit(emit_dir) as emit:
            with pytest.raises(ExportError, match="records__ghost"):
                # No list() — error must come from the call itself
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)

    def test_unknown_property_raises_before_next(self, tmp_path: Path) -> None:
        """ExportError for unknown property is raised at call time, not at next()."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, True, None, 10, 0, "a", "x")],
            history_rows=[("trunk", "item", "r1", "status", 10, "a")],
        )
        config = _state_changes_config([_kind_stream("items", "item", ["nonexistent"])])
        with open_emit(emit_dir) as emit:
            with pytest.raises(ExportError, match="nonexistent"):
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)

    def test_multi_branch_raises_before_next(self, tmp_path: Path) -> None:
        """ExportError for multi-branch is raised at call time, not at next()."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, True, None, 10, 0, "a", "x")],
            history_rows=[("trunk", "item", "r1", "status", 10, "a")],
            n_branches=2,
        )
        config = _single_kind_config("item", [])
        with open_emit(emit_dir) as emit:
            with pytest.raises(ExportError, match="single-branch emit"):
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)


# ---------------------------------------------------------------------------
# StreamPropertySliceOnly column definitions
# ---------------------------------------------------------------------------

_RECORD_COLS_SLICE_ONLY: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
    {
        "name": "prop__status",
        "type": "VARCHAR",
        "history_tracked": True,
        "temporal_class": "tracked",
    },
    {
        "name": "prop__secret",
        "type": "VARCHAR",
        "history_tracked": False,
        "temporal_class": "slice_only",
    },
]

_RECORD_COLS_UNAVAILABLE_CLASS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
    # history_tracked declared with no paired temporal_class — C13-violating.
    {"name": "prop__ghost", "type": "VARCHAR", "history_tracked": True},
]


class TestStreamPropertySliceOnly:
    """StreamPropertySliceOnly: a slice_only property is refused,
    naming the stream."""

    def test_slice_only_property_raises_before_next(self, tmp_path: Path) -> None:
        """A slice_only property is refused at call time, naming the
        stream, the kind, the property, and the class."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, True, None, 10, 0, "a", "s1")],
            history_rows=[("trunk", "item", "r1", "status", 10, "a")],
            record_cols=_RECORD_COLS_SLICE_ONLY,
        )
        config = _state_changes_config([_kind_stream("items", "item", ["secret"])])
        with open_emit(emit_dir) as emit:
            with pytest.raises(
                ExportError,
                match=(
                    "stream 'items': stream kind 'item': property 'secret' is"
                    " temporal_class: slice_only; it cannot ride the"
                    " state-changes after-image"
                ),
            ):
                # No list() — error must come from the call itself
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)

    def test_tracked_and_constant_properties_unaffected(self, tmp_path: Path) -> None:
        """A tracked property selected alongside the slice_only column stays
        unaffected as long as it is not itself selected."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, True, None, 10, 0, "a", "s1")],
            history_rows=[("trunk", "item", "r1", "status", 10, "a")],
            record_cols=_RECORD_COLS_SLICE_ONLY,
        )
        config = _state_changes_config([_kind_stream("items", "item", ["status"])])
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )
        assert len(events) == 1

    @pytest.mark.nonconformant_emit(
        checks={"C13"},
        reason="a tracked column declares no temporal_class, the refusal under test",
    )
    def test_missing_temporal_pair_raises_unavailable(self, tmp_path: Path) -> None:
        """A selected property with history_tracked declared but no paired
        temporal_class raises TemporalClassUnavailableError, not ExportError."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, True, None, 10, 0, "g1")],
            history_rows=[("trunk", "item", "r1", "ghost", 10, "g1")],
            record_cols=_RECORD_COLS_UNAVAILABLE_CLASS,
        )
        config = _state_changes_config([_kind_stream("items", "item", ["ghost"])])
        with open_emit(emit_dir) as emit:
            with pytest.raises(TemporalClassUnavailableError):
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)

    def test_membership_events_content_unaffected(self, tmp_path: Path) -> None:
        """membership-events content never reads a records column's class."""
        emit_dir = _build_single_membership_emit(
            tmp_path,
            "item",
            "team",
            _MEMBERSHIP_BASIC_COLS,
            mem_rows=[("trunk", "r1", 10, None)],
        )
        config = _membership_events_config(
            [_membership_stream("team_events", "item", "capacity__holders", [])]
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )
        assert len(events) == 1


# ---------------------------------------------------------------------------
# Fold-row column order
# ---------------------------------------------------------------------------

# Interleaved col definition: tracked (status), current (label), tracked (rank)
_RECORD_COLS_INTERLEAVED: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
    {
        "name": "prop__status",
        "type": "VARCHAR",
        "history_tracked": True,
        "temporal_class": "tracked",
    },
    {
        "name": "prop__label",
        "type": "VARCHAR",
        "history_tracked": False,
        "temporal_class": "constant",
    },
    {
        "name": "prop__rank",
        "type": "VARCHAR",
        "history_tracked": True,
        "temporal_class": "tracked",
    },
]


class TestFoldColOrder:
    """Engine after-image key order equals resolve_stream_output_columns's
    output-key order."""

    def test_fold_col_names_equal_row_state_plus_resolve_tail(
        self, tmp_path: Path
    ) -> None:
        """For an interleaved kind, after-image keys equal
        resolve_stream_output_columns's output keys (identity_key='record_id',
        no election in play)."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, True, None, 10, 0, "a", "lbl", "1")],
            history_rows=[
                ("trunk", "item", "r1", "status", 10, "a"),
                ("trunk", "item", "r1", "rank", 10, "1"),
            ],
            record_cols=_RECORD_COLS_INTERLEAVED,
        )
        config = _state_changes_config(
            [_kind_stream("items", "item", ["status", "label", "rank"])]
        )
        with open_emit(emit_dir) as emit:
            resolved = resolve_stream_output_columns(
                emit.sidecar,
                "item",
                ["status", "label", "rank"],
                None,
                _RECORD_ID_IDENTITY,
                None,
                {},
                None,
            )
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        creates = [e for e in events if e.op == "c"]
        assert len(creates) == 1
        after = creates[0].after
        assert after is not None
        assert list(after.keys()) == [entry.output_key for entry in resolved]

    def test_valid_iter_stream_events_same_events_as_before(
        self, tmp_path: Path
    ) -> None:
        """A valid iter_stream_events call still yields correct events/seq/ts."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, True, None, 20, 0, "a", "x")],
            history_rows=[
                ("trunk", "item", "r1", "status", 10, "a"),
                ("trunk", "item", "r1", "status", 20, "b"),
            ],
        )
        config = _single_kind_config("item", ["status"])
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        assert len(events) == 2
        assert [e.op for e in events] == ["c", "u"]
        assert [e.seq for e in events] == [1, 2]
        for e in events:
            assert isinstance(e.ts, int)


# ---------------------------------------------------------------------------
# Membership column definitions
# ---------------------------------------------------------------------------

_MEMBERSHIP_BASIC_COLS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "joined_sim_time", "type": "BIGINT"},
    {"name": "left_sim_time", "type": "BIGINT"},
]

_MEMBERSHIP_SCALAR_COLS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "joined_sim_time", "type": "BIGINT"},
    {"name": "left_sim_time", "type": "BIGINT"},
    {"name": "elem__priority", "type": "VARCHAR"},
]

_MEMBERSHIP_REF_COLS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "joined_sim_time", "type": "BIGINT"},
    {"name": "left_sim_time", "type": "BIGINT"},
    {"name": "member__subject__kind", "type": "VARCHAR"},
    {"name": "member__subject__id", "type": "VARCHAR"},
]


# ---------------------------------------------------------------------------
# Membership emit builder helpers
# ---------------------------------------------------------------------------


def _build_single_membership_emit(
    tmp_path: Path,
    owner_kind: str,
    property_name: str,
    mem_cols: list[dict[str, object]],
    mem_rows: list[tuple[Any, ...]],
    member_records: dict[str, list[tuple[Any, ...]]] | None = None,
    history_rows: list[tuple[Any, ...]] | None = None,
    extra: dict[str, object] | None = None,
    slice_at: int = 9999,
) -> Path:
    """Build a minimal emit with one membership table.

    Also declares a records table for `owner_kind`, one row per owner of a
    membership row, and a records table of the given rows for every kind in
    `member_records` (a membership reference field's target kind): election
    resolution requires every kind a membership stream can name to carry one.
    `history_rows` are the `member_records` rows' seeds.
    """
    return build_data_emit(
        tmp_path,
        records=[
            RecordSpec(kind, _RECORD_COLS, rows)
            for kind, rows in {owner_kind: [], **(member_records or {})}.items()
        ],
        memberships=[MembershipSpec(owner_kind, property_name, mem_cols, mem_rows)],
        history_rows=history_rows,
        branches=[{"fork_path": "trunk", "parent": None, "slice_at": slice_at}],
        extra=extra,
    )


def _build_two_membership_emit(
    tmp_path: Path,
    owner_kind_a: str,
    property_a: str,
    cols_a: list[dict[str, object]],
    rows_a: list[tuple[Any, ...]],
    owner_kind_b: str,
    property_b: str,
    cols_b: list[dict[str, object]],
    rows_b: list[tuple[Any, ...]],
) -> Path:
    """Build a minimal emit with two membership tables and their owners'
    records tables, one row per owner of a membership row."""
    return build_data_emit(
        tmp_path,
        records=[
            RecordSpec(kind, _RECORD_COLS, [])
            for kind in dict.fromkeys((owner_kind_a, owner_kind_b))
        ],
        memberships=[
            MembershipSpec(owner_kind_a, property_a, cols_a, rows_a),
            MembershipSpec(owner_kind_b, property_b, cols_b, rows_b),
        ],
    )


# ---------------------------------------------------------------------------
# Membership end-to-end: cross-table merge, global seq
# ---------------------------------------------------------------------------


class TestMembershipCrossTableMerge:
    """iter_stream_events with membership-events merges tables into one global seq."""

    def test_two_tables_merged_global_seq(self, tmp_path: Path) -> None:
        """Two membership tables produce a single seq-ordered stream with global seq."""
        emit_dir = _build_two_membership_emit(
            tmp_path,
            "queue",
            "waiters",
            _MEMBERSHIP_BASIC_COLS,
            [("trunk", "r1", 10, None)],
            "team",
            "members",
            _MEMBERSHIP_BASIC_COLS,
            [("trunk", "r2", 20, None)],
        )
        config = _membership_events_config(
            [
                _membership_stream("waiters_feed", "engine__queue", "waiters", []),
                _membership_stream("members_feed", "team", "capacity__holders", []),
            ]
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        assert len(events) == 2
        assert [e.seq for e in events] == [1, 2]

    def test_seq_monotonic_global_across_tables(self, tmp_path: Path) -> None:
        """seq is 1-based, monotonic, never resets between tables."""
        emit_dir = _build_two_membership_emit(
            tmp_path,
            "queue",
            "waiters",
            _MEMBERSHIP_BASIC_COLS,
            [("trunk", "r1", 10, None), ("trunk", "r2", 30, None)],
            "team",
            "members",
            _MEMBERSHIP_BASIC_COLS,
            [("trunk", "r3", 20, None)],
        )
        config = _membership_events_config(
            [
                _membership_stream("waiters_feed", "engine__queue", "waiters", []),
                _membership_stream("members_feed", "team", "capacity__holders", []),
            ]
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        assert len(events) == 3
        assert [e.seq for e in events] == [1, 2, 3]
        assert [e.record_id for e in events] == ["r1", "r3", "r2"]

    def test_closed_interval_yields_join_and_leave(self, tmp_path: Path) -> None:
        """A closed interval (left_sim_time non-null) yields a join and a leave."""
        emit_dir = _build_single_membership_emit(
            tmp_path,
            "queue",
            "waiters",
            _MEMBERSHIP_BASIC_COLS,
            [("trunk", "r1", 100, 300)],
        )
        config = _membership_events_config(
            [_membership_stream("waiters_feed", "engine__queue", "waiters", [])]
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        assert len(events) == 2
        assert [e.op for e in events] == ["join", "leave"]
        assert events[0].event_sim_time == 100
        assert events[1].event_sim_time == 300

    def test_open_interval_yields_join_only(self, tmp_path: Path) -> None:
        """An open interval (left_sim_time IS NULL) yields only a join."""
        emit_dir = _build_single_membership_emit(
            tmp_path,
            "queue",
            "waiters",
            _MEMBERSHIP_BASIC_COLS,
            [("trunk", "r1", 100, None)],
        )
        config = _membership_events_config(
            [_membership_stream("waiters_feed", "engine__queue", "waiters", [])]
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        assert len(events) == 1
        assert events[0].op == "join"


# ---------------------------------------------------------------------------
# Membership StreamEvent fields
# ---------------------------------------------------------------------------


class TestMembershipStreamEventFields:
    """Membership StreamEvent carries the correct field values."""

    def test_membership_event_op_in_join_leave(self, tmp_path: Path) -> None:
        """op is 'join' or 'leave' for membership-events."""
        emit_dir = _build_single_membership_emit(
            tmp_path,
            "queue",
            "waiters",
            _MEMBERSHIP_BASIC_COLS,
            [("trunk", "r1", 10, 50)],
        )
        config = _membership_events_config(
            [_membership_stream("waiters_feed", "engine__queue", "waiters", [])]
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        assert {e.op for e in events} == {"join", "leave"}

    def test_membership_event_kind_is_owner_kind(self, tmp_path: Path) -> None:
        """kind is the owner_kind, not the property."""
        emit_dir = _build_single_membership_emit(
            tmp_path,
            "queue",
            "waiters",
            _MEMBERSHIP_BASIC_COLS,
            [("trunk", "r1", 10, None)],
        )
        config = _membership_events_config(
            [_membership_stream("waiters_feed", "engine__queue", "waiters", [])]
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        assert len(events) == 1
        assert events[0].kind == "engine__queue"

    def test_membership_event_record_id_is_owner_record_id(
        self, tmp_path: Path
    ) -> None:
        """record_id is the owner record id."""
        emit_dir = _build_single_membership_emit(
            tmp_path,
            "queue",
            "waiters",
            _MEMBERSHIP_BASIC_COLS,
            [("trunk", "myrecord", 10, None)],
        )
        config = _membership_events_config(
            [_membership_stream("waiters_feed", "engine__queue", "waiters", [])]
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        assert len(events) == 1
        assert events[0].record_id == "myrecord"

    def test_membership_event_after_nonnull_on_join_and_leave(
        self, tmp_path: Path
    ) -> None:
        """after is non-null on both join and leave events."""
        emit_dir = _build_single_membership_emit(
            tmp_path,
            "queue",
            "waiters",
            _MEMBERSHIP_BASIC_COLS,
            [("trunk", "r1", 10, 50)],
        )
        config = _membership_events_config(
            [_membership_stream("waiters_feed", "engine__queue", "waiters", [])]
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        assert len(events) == 2
        for e in events:
            assert e.after is not None


# ---------------------------------------------------------------------------
# Membership after-image: keys and order match resolve_membership_columns
# ---------------------------------------------------------------------------


class TestMembershipAfterImage:
    """after keys and order match resolve_membership_output_columns; each
    value has its declared type or is None."""

    def test_after_keys_match_resolve_membership_columns_no_fields(
        self, tmp_path: Path
    ) -> None:
        """With empty fields, after contains only record_id."""
        emit_dir = _build_single_membership_emit(
            tmp_path,
            "queue",
            "waiters",
            _MEMBERSHIP_BASIC_COLS,
            [("trunk", "r1", 10, None)],
        )
        config = _membership_events_config(
            [_membership_stream("waiters_feed", "engine__queue", "waiters", [])]
        )
        with open_emit(emit_dir) as emit:
            resolved = resolve_membership_output_columns(
                emit.sidecar,
                config.streams[0].membership,
                [],
                None,
                _RECORD_ID_IDENTITY,
                {},
                None,
            )
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        assert len(events) == 1
        after = events[0].after
        assert after is not None
        assert list(after.keys()) == [entry.output_key for entry in resolved]

    def test_after_keys_match_resolve_membership_columns_scalar_field(
        self, tmp_path: Path
    ) -> None:
        """With a scalar field, after keys match resolve_membership_output_columns
        order."""
        emit_dir = _build_single_membership_emit(
            tmp_path,
            "queue",
            "waiters",
            _MEMBERSHIP_SCALAR_COLS,
            [("trunk", "r1", 10, None, "high")],
        )
        config = _membership_events_config(
            [
                _membership_stream(
                    "waiters_feed", "engine__queue", "waiters", ["priority"]
                )
            ]
        )
        with open_emit(emit_dir) as emit:
            resolved = resolve_membership_output_columns(
                emit.sidecar,
                config.streams[0].membership,
                ["priority"],
                None,
                _RECORD_ID_IDENTITY,
                {},
                None,
            )
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        assert len(events) == 1
        after = events[0].after
        assert after is not None
        assert list(after.keys()) == [entry.output_key for entry in resolved]
        assert list(after.keys()) == ["record_id", "join_index", "priority"]
        assert after["priority"] == "high"

    def test_after_keys_match_resolve_membership_columns_ref_field(
        self, tmp_path: Path
    ) -> None:
        """With a reference field, after keys match resolve_membership_output_columns
        order."""
        emit_dir = _build_single_membership_emit(
            tmp_path,
            "queue",
            "waiters",
            _MEMBERSHIP_REF_COLS,
            [("trunk", "r1", 10, None, "person", "p1")],
            member_records={"person": [("trunk", "p1", 5, True, None, 5, 0, "a", "x")]},
            history_rows=[("trunk", "person", "p1", "status", 5, "a")],
        )
        config = _membership_events_config(
            [
                _membership_stream(
                    "waiters_feed", "engine__queue", "waiters", ["subject"]
                )
            ]
        )
        with open_emit(emit_dir) as emit:
            resolved = resolve_membership_output_columns(
                emit.sidecar,
                config.streams[0].membership,
                ["subject"],
                None,
                _RECORD_ID_IDENTITY,
                {},
                None,
            )
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        assert len(events) == 1
        after = events[0].after
        assert after is not None
        assert list(after.keys()) == [entry.output_key for entry in resolved]
        assert list(after.keys()) == [
            "record_id",
            "join_index",
            "subject_kind",
            "subject_id",
        ]
        assert after["subject_kind"] == "person"
        assert after["subject_id"] == "p1"

    def test_after_values_have_declared_type_or_none(self, tmp_path: Path) -> None:
        """`join_index` is an int; every other after-image value is str or None."""
        emit_dir = _build_single_membership_emit(
            tmp_path,
            "queue",
            "waiters",
            _MEMBERSHIP_SCALAR_COLS,
            [("trunk", "r1", 10, None, None)],
        )
        config = _membership_events_config(
            [
                _membership_stream(
                    "waiters_feed", "engine__queue", "waiters", ["priority"]
                )
            ]
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        assert len(events) == 1
        after = events[0].after
        assert after is not None
        for key, val in after.items():
            expected = int if key == "join_index" else str
            assert type(val) is expected or val is None


# ---------------------------------------------------------------------------
# Membership ts rebase
# ---------------------------------------------------------------------------


class TestMembershipTsRebase:
    """ts rendering reuses the anchor the same way as state-changes."""

    def test_membership_ts_raw_int_when_no_anchor(self, tmp_path: Path) -> None:
        """With anchor=None, ts is the raw event_sim_time int."""
        emit_dir = _build_single_membership_emit(
            tmp_path,
            "queue",
            "waiters",
            _MEMBERSHIP_BASIC_COLS,
            [("trunk", "r1", 42_000_000_000, None)],
            slice_at=42_000_000_000,
        )
        config = _membership_events_config(
            [_membership_stream("waiters_feed", "engine__queue", "waiters", [])]
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        assert len(events) == 1
        assert events[0].ts == 42_000_000_000

    def test_membership_ts_iso8601_with_anchor(self, tmp_path: Path) -> None:
        """With a resolved anchor, ts is an offset-bearing ISO-8601 string."""
        start = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
        anchor = EffectiveAnchor(start_instant=start, timezone=ZoneInfo("UTC"))
        emit_dir = _build_single_membership_emit(
            tmp_path,
            "queue",
            "waiters",
            _MEMBERSHIP_BASIC_COLS,
            [("trunk", "r1", 3_600_000_000_000, None)],
            slice_at=3_600_000_000_000,
        )
        config = _membership_events_config(
            [_membership_stream("waiters_feed", "engine__queue", "waiters", [])]
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(
                    emit, config, anchor, notice_sink=discard_notice_sink
                )
            )

        assert len(events) == 1
        ts = events[0].ts
        assert isinstance(ts, str)
        assert "+00:00" in ts
        assert "2026-01-01T01:00:00" in ts


# ---------------------------------------------------------------------------
# Membership stream-name tiebreak (replaces the retired source_identity tiebreak)
# ---------------------------------------------------------------------------


class TestMembershipStreamNameTiebreak:
    """Coincident events from two membership streams order by stream name."""

    def test_coincident_events_order_by_stream_name_not_owner_kind(
        self, tmp_path: Path
    ) -> None:
        """Events at the same sim_time order by the declaring stream's name, not
        by owner_kind/property — naming the beta-table's stream 'a_feed' and the
        alpha-table's stream 'z_feed' reverses the owner_kind-alphabetical order."""
        emit_dir = _build_two_membership_emit(
            tmp_path,
            "beta",
            "members",
            _MEMBERSHIP_BASIC_COLS,
            [("trunk", "r1", 10, None)],
            "alpha",
            "members",
            _MEMBERSHIP_BASIC_COLS,
            [("trunk", "r2", 10, None)],
        )
        config = _membership_events_config(
            [
                _membership_stream("a_feed", "beta", "capacity__holders", []),
                _membership_stream("z_feed", "alpha", "capacity__holders", []),
            ]
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        assert len(events) == 2
        assert [e.topic for e in events] == ["a_feed", "z_feed"]
        assert [e.record_id for e in events] == ["r1", "r2"]

    def test_same_stream_orders_by_record_id(self, tmp_path: Path) -> None:
        """Within the same stream, coincident events order by record_id."""
        emit_dir = _build_single_membership_emit(
            tmp_path,
            "queue",
            "waiters",
            _MEMBERSHIP_BASIC_COLS,
            [
                ("trunk", "z_last", 10, None),
                ("trunk", "a_first", 10, None),
            ],
        )
        config = _membership_events_config(
            [_membership_stream("waiters_feed", "engine__queue", "waiters", [])]
        )
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        assert len(events) == 2
        assert events[0].record_id == "a_first"
        assert events[1].record_id == "z_last"


# ---------------------------------------------------------------------------
# build_topic_set: pure function of the config, declared names in order
# ---------------------------------------------------------------------------


class TestBuildTopicSet:
    """build_topic_set is a pure function of config.streams — declaration order,
    declared-but-empty streams included, no sidecar/observation involved."""

    def test_topic_set_equals_declared_names_in_declaration_order(self) -> None:
        """The topic set is exactly the declared stream names, config order."""
        config = _state_changes_config(
            [
                _kind_stream("zeta_stream", "item", []),
                _kind_stream("alpha_stream", "item", ["status"]),
            ]
        )
        assert build_topic_set(config) == ("zeta_stream", "alpha_stream")

    def test_declared_but_empty_stream_included(self, tmp_path: Path) -> None:
        """A stream over a kind with zero matching rows still appears — declared
        intent, not observed rows, drives topic existence."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[],
            history_rows=[],
        )
        config = _single_kind_config("item", [])
        assert build_topic_set(config) == ("item",)
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )
        assert events == []

    def test_membership_topic_set_equals_declared_names(self) -> None:
        """Membership-content topic set is likewise the declared names, in order."""
        config = _membership_events_config(
            [
                _membership_stream("waiters_feed", "engine__queue", "waiters", []),
                _membership_stream("members_feed", "team", "capacity__holders", []),
            ]
        )
        assert build_topic_set(config) == ("waiters_feed", "members_feed")


# ---------------------------------------------------------------------------
# Business rules: MembershipResolvable / MembershipFieldResolvable
# ---------------------------------------------------------------------------


class TestMembershipResolvable:
    """A membership stream with no matching table -> ExportError before first
    yield, naming the stream."""

    def test_missing_table_raises_export_error(self, tmp_path: Path) -> None:
        """membership__engine__queue__waiters absent -> ExportError at call time."""
        write_positional_emit(tmp_path)

        config = _membership_events_config(
            [_membership_stream("waiters_feed", "engine__queue", "waiters", [])]
        )
        with open_emit(tmp_path) as emit:
            with pytest.raises(
                ExportError,
                match="stream 'waiters_feed': membership 'engine__queue.waiters'"
                " has no membership table in this emit",
            ):
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)


class TestMembershipFieldResolvable:
    """A selected field with no elem__/member__ column -> ExportError naming
    the stream."""

    def test_unknown_field_raises_export_error(self, tmp_path: Path) -> None:
        """A field not present as elem__ or member__ columns -> ExportError at
        call time."""
        emit_dir = _build_single_membership_emit(
            tmp_path,
            "queue",
            "waiters",
            _MEMBERSHIP_BASIC_COLS,
            [("trunk", "r1", 10, None)],
        )
        config = _membership_events_config(
            [
                _membership_stream(
                    "waiters_feed", "engine__queue", "waiters", ["nonexistent"]
                )
            ]
        )
        with open_emit(emit_dir) as emit:
            with pytest.raises(
                ExportError,
                match="stream 'waiters_feed': field 'nonexistent'"
                " has no elem__/member__ column",
            ):
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)


# ---------------------------------------------------------------------------
# Regression: state-changes runs yield byte-identical events
# ---------------------------------------------------------------------------


class TestStateChangesRegression:
    """State-changes runs are byte-identical to before."""

    def test_state_changes_byte_identical(self, tmp_path: Path) -> None:
        """A state-changes run yields the same events after the grammar migration."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, True, None, 20, 0, "a", "x")],
            history_rows=[
                ("trunk", "item", "r1", "status", 10, "a"),
                ("trunk", "item", "r1", "status", 20, "b"),
            ],
        )
        config = _single_kind_config("item", ["status"])
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        assert len(events) == 2
        assert events[0].op == "c"
        assert events[1].op == "u"
        assert events[0].seq == 1
        assert events[1].seq == 2
        assert events[0].kind == "item"
        assert events[0].record_id == "r1"
        assert events[0].after is not None
        assert events[0].after["record_id"] == "r1"
        assert isinstance(events[0].ts, int)
        assert isinstance(events[1].ts, int)


# ---------------------------------------------------------------------------
# resolve_identity_projection
# ---------------------------------------------------------------------------


class TestResolveIdentityProjection:
    """Direct unit tests over `resolve_identity_projection`: publication
    order, the missing-elected gate, the unavailable-surrogate gate, and the
    widened presentation_id-declared gate."""

    def test_absent_identity_publishes_elected_alone(self, tmp_path: Path) -> None:
        """declared=None publishes exactly the elected surface."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, True, None, 10, 0, "a", "x")],
            history_rows=[("trunk", "item", "r1", "status", 10, "a")],
        )
        with open_emit(emit_dir) as emit:
            election = resolve_election(emit.sidecar, None)
            projection = resolve_identity_projection(
                emit.sidecar, "items", "item", None, election
            )
        assert projection.elected == "record_id"
        assert projection.published == ("record_id",)

    def test_declared_omitting_elected_raises_stream_identity_missing_elected(
        self, tmp_path: Path
    ) -> None:
        """A declared identity list that omits the (default record_id)
        elected surface raises, naming the stream and the elected surface."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 1001, 10, True, None, 10, 0, "Alice")],
            history_rows=[("trunk", "item", "r1", "name", 10, "Alice")],
            record_cols=_RECORD_COLS_WITH_PID,
            extra={"presentation_keys": _ITEM_PRESENTATION_KEYS},
        )
        with open_emit(emit_dir) as emit:
            election = resolve_election(emit.sidecar, None)
            with pytest.raises(
                StreamIdentityMissingElected,
                match=(
                    "stream 'items': identity omits the elected surface"
                    " 'record_id'; a topic must publish its own key"
                ),
            ):
                resolve_identity_projection(
                    emit.sidecar, "items", "item", ["presentation_id"], election
                )

    def test_publication_order_is_sidecar_order_regardless_of_declaration_order(
        self, tmp_path: Path
    ) -> None:
        """`[record_index, presentation_id]` and its reverse both publish
        (presentation_id, record_index) — sidecar column order, declaration
        order discarded."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 1001, 10, True, None, 10, 0, "Alice")],
            history_rows=[("trunk", "item", "r1", "name", 10, "Alice")],
            record_cols=_RECORD_COLS_WITH_PID,
            extra={"presentation_keys": _ITEM_PRESENTATION_KEYS},
        )
        with open_emit(emit_dir) as emit:
            election = resolve_election(emit.sidecar, {"item": "presentation_id"})
            forward = resolve_identity_projection(
                emit.sidecar,
                "items",
                "item",
                ["record_index", "presentation_id"],
                election,
            )
            reverse = resolve_identity_projection(
                emit.sidecar,
                "items",
                "item",
                ["presentation_id", "record_index"],
                election,
            )
        assert forward.published == ("presentation_id", "record_index")
        assert reverse.published == ("presentation_id", "record_index")

    def test_presentation_id_on_kind_with_no_surrogate_raises_unavailable(
        self, tmp_path: Path
    ) -> None:
        """Publishing presentation_id on a kind that mints no surrogate
        raises StreamIdentityUnavailable, naming the stream and the kind."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, True, None, 10, 0, "a", "x")],
            history_rows=[("trunk", "item", "r1", "status", 10, "a")],
        )
        with open_emit(emit_dir) as emit:
            election = resolve_election(emit.sidecar, None)
            with pytest.raises(
                StreamIdentityUnavailable,
                match="stream 'items': the kind 'item' mints no presentation_id",
            ):
                resolve_identity_projection(
                    emit.sidecar,
                    "items",
                    "item",
                    ["record_id", "presentation_id"],
                    election,
                )

    @pytest.mark.nonconformant_emit(
        checks={"C25"},
        reason="item's presentation_id without its presentation_keys entry is the "
        "gate's subject",
    )
    def test_published_non_elected_presentation_id_undeclared_raises(
        self, tmp_path: Path
    ) -> None:
        """The widened publication gate: presentation_id published (but not
        elected) on a kind with no presentation_keys claim raises
        ElectionPresentationUndeclared — the default record_id election alone
        would need no registry at all, but publishing presentation_id
        requires the claim regardless of election."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 1001, 10, True, None, 10, 0, "Alice")],
            history_rows=[("trunk", "item", "r1", "name", 10, "Alice")],
            record_cols=_RECORD_COLS_WITH_PID,
            extra={"presentation_keys": _ITEM_PRESENTATION_KEYS},
            defect=Defect(
                name="presentation_keys entry dropped",
                sidecar=_without_presentation_keys,
            ),
        )
        with open_emit(emit_dir) as emit:
            election = resolve_election(emit.sidecar, None)
            with pytest.raises(ElectionPresentationUndeclared):
                resolve_identity_projection(
                    emit.sidecar,
                    "items",
                    "item",
                    ["record_id", "presentation_id"],
                    election,
                )


# ---------------------------------------------------------------------------
# StreamPropertyNotAddressable (end-to-end)
# ---------------------------------------------------------------------------


class TestStreamPropertyNotAddressable:
    """An identity surface named in `properties` is refused before any fold
    runs — identity is projected through `identity`, never `properties`."""

    def test_identity_surface_in_properties_raises(self, tmp_path: Path) -> None:
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, True, None, 10, 0, "a", "x")],
            history_rows=[("trunk", "item", "r1", "status", 10, "a")],
        )
        config = _single_kind_config("item", ["record_index"])
        with open_emit(emit_dir) as emit:
            with pytest.raises(
                StreamPropertyNotAddressable,
                match=(
                    "stream 'item': 'record_index' is an identity surface —"
                    " declare it in identity, not properties"
                ),
            ):
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)

    def test_producer_payload_property_named_record_index_unaddressable(
        self, tmp_path: Path
    ) -> None:
        """A producer payload property that merely shares an identity
        surface's bare name (`prop__record_index`) is unaddressable too, full
        stop — the rule claims the bare name outright, not only the
        sidecar's own identity columns."""
        cols: list[dict[str, object]] = [
            identity_column("fork_path", "VARCHAR"),
            identity_column("record_id", "VARCHAR"),
            {"name": "created_sim_time", "type": "BIGINT"},
            {"name": "active", "type": "BOOLEAN"},
            {"name": "deactivated_at", "type": "BIGINT"},
            {"name": "last_mutation_sim_time", "type": "BIGINT"},
            identity_column("record_index", "BIGINT"),
            {
                "name": "prop__record_index",
                "type": "VARCHAR",
                "history_tracked": False,
                "temporal_class": "constant",
            },
        ]
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, True, None, 10, 0, "z")],
            history_rows=[],
            record_cols=cols,
        )
        config = _single_kind_config("item", ["record_index"])
        with open_emit(emit_dir) as emit:
            with pytest.raises(StreamPropertyNotAddressable):
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)


# ---------------------------------------------------------------------------
# Identity surfaces stay outside only/ignore/render (representative cases)
# ---------------------------------------------------------------------------


class TestIdentitySurfacesOutsideChangeScopeAndRender:
    """Identity surfaces stay outside `only` / `ignore` / `where` / `render`
    — the existing refusal identities apply unchanged, one representative
    case each (design doc § Surfaces closed to identity surfaces)."""

    def test_identity_surface_in_only_raises_change_scope_unresolvable(
        self, tmp_path: Path
    ) -> None:
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, True, None, 10, 0, "a", "x")],
            history_rows=[("trunk", "item", "r1", "status", 10, "a")],
        )
        config = _state_changes_config(
            [
                KindStream(
                    name="items",
                    kind="item",
                    properties=["status"],
                    only=["record_index"],
                )
            ]
        )
        with open_emit(emit_dir) as emit:
            with pytest.raises(
                StreamChangeScopeUnresolvable,
                match=(
                    "stream 'items': only entry 'record_index' has no"
                    " prop__record_index column on kind 'item'"
                ),
            ):
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)

    def test_identity_surface_in_render_raises_render_key_resolves(
        self, tmp_path: Path
    ) -> None:
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, True, None, 10, 0, "a", "x")],
            history_rows=[("trunk", "item", "r1", "status", 10, "a")],
        )
        config = _state_changes_config(
            [
                KindStream(
                    name="items",
                    kind="item",
                    properties=["status"],
                    render={"presentation_id": {"decimal": [6, 3]}},
                )
            ]
        )
        with open_emit(emit_dir) as emit:
            with pytest.raises(
                RenderKeyResolves,
                match=(
                    "stream 'items': render key 'presentation_id' does not"
                    " name a declared property"
                ),
            ):
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)


# ---------------------------------------------------------------------------
# resolve_streams / iter_resolved_stream_events: bounded iteration
# ---------------------------------------------------------------------------


def _stream_identity(emit: Emit, resolution: StreamResolution) -> StreamIdentity:
    """The prebuilt identity the resolved iterator renders through."""
    notices: list[Notice] = []
    return build_stream_identity(emit, resolution, notices.append)


class TestResolvedBoundedIteration:
    """resolve_streams (the promoted eager pass) + iter_resolved_stream_events'
    (start, end) bounds — pure row selection over the whole in-scope set."""

    def _two_kind_emit_four_events(self, tmp_path: Path) -> Path:
        """Two kind streams, four creates spread across sim_time: alpha at
        10 and 40, beta at 20 and 30 — canonical order interleaves by time."""
        return _build_two_kind_emit(
            tmp_path,
            "alpha",
            [
                ("trunk", "a1", 10, True, None, 10, 0, "x", "p"),
                ("trunk", "a2", 40, True, None, 40, 1, "x", "p"),
            ],
            "beta",
            [
                ("trunk", "b1", 20, True, None, 20, 0, "y", "q"),
                ("trunk", "b2", 30, True, None, 30, 1, "y", "q"),
            ],
            history_rows=[
                ("trunk", "alpha", "a1", "status", 10, "x"),
                ("trunk", "alpha", "a2", "status", 40, "x"),
                ("trunk", "beta", "b1", "status", 20, "y"),
                ("trunk", "beta", "b2", "status", 30, "y"),
            ],
        )

    def _two_stream_config(self) -> StreamConfig:
        return _state_changes_config(
            [_kind_stream("alpha", "alpha", []), _kind_stream("beta", "beta", [])]
        )

    def test_none_none_equals_iter_stream_events(self, tmp_path: Path) -> None:
        """(None, None) matches iter_stream_events event-for-event, every
        field including seq."""
        emit_dir = self._two_kind_emit_four_events(tmp_path)
        config = self._two_stream_config()
        with open_emit(emit_dir) as emit:
            whole_tape = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )
            resolution = resolve_streams(emit, config, None, discard_notice_sink)
            resolved = list(
                iter_resolved_stream_events(
                    emit,
                    config,
                    None,
                    resolution,
                    _stream_identity(emit, resolution),
                    None,
                    None,
                )
            )

        assert resolved == whole_tape

    def test_bounded_window_selects_byte_identical_events_seq_offset(
        self, tmp_path: Path
    ) -> None:
        """A bounded (T1, T2) ask selects the events whose event_sim_time
        falls in [T1, T2); each is byte-identical to its whole-tape self, and
        the first selected event's seq = 1 + count of in-scope events
        strictly before T1."""
        emit_dir = self._two_kind_emit_four_events(tmp_path)
        config = self._two_stream_config()
        with open_emit(emit_dir) as emit:
            whole_tape = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )
            resolution = resolve_streams(emit, config, None, discard_notice_sink)
            bounded = list(
                iter_resolved_stream_events(
                    emit,
                    config,
                    None,
                    resolution,
                    _stream_identity(emit, resolution),
                    15,
                    35,
                )
            )

        by_seq = {e.seq: e for e in whole_tape}
        assert bounded == [by_seq[2], by_seq[3]]
        assert bounded[0].seq == 2  # 1 + count(events strictly before 15) == 1 + 1

    def test_start_equals_end_yields_nothing(self, tmp_path: Path) -> None:
        emit_dir = self._two_kind_emit_four_events(tmp_path)
        config = self._two_stream_config()
        with open_emit(emit_dir) as emit:
            resolution = resolve_streams(emit, config, None, discard_notice_sink)
            events = list(
                iter_resolved_stream_events(
                    emit,
                    config,
                    None,
                    resolution,
                    _stream_identity(emit, resolution),
                    20,
                    20,
                )
            )
        assert events == []

    def test_start_greater_than_end_yields_nothing_no_raise(
        self, tmp_path: Path
    ) -> None:
        emit_dir = self._two_kind_emit_four_events(tmp_path)
        config = self._two_stream_config()
        with open_emit(emit_dir) as emit:
            resolution = resolve_streams(emit, config, None, discard_notice_sink)
            events = list(
                iter_resolved_stream_events(
                    emit,
                    config,
                    None,
                    resolution,
                    _stream_identity(emit, resolution),
                    30,
                    10,
                )
            )
        assert events == []

    def test_bound_past_last_event_exhausts_without_error(self, tmp_path: Path) -> None:
        emit_dir = self._two_kind_emit_four_events(tmp_path)
        config = self._two_stream_config()
        with open_emit(emit_dir) as emit:
            resolution = resolve_streams(emit, config, None, discard_notice_sink)
            events = list(
                iter_resolved_stream_events(
                    emit,
                    config,
                    None,
                    resolution,
                    _stream_identity(emit, resolution),
                    1_000,
                    None,
                )
            )
        assert events == []

    def test_zero_in_window_stream_still_in_topic_set(self, tmp_path: Path) -> None:
        """A window that excludes one declared stream's only in-scope event
        yields nothing for it, while build_topic_set still lists the stream."""
        emit_dir = self._two_kind_emit_four_events(tmp_path)
        config = self._two_stream_config()
        with open_emit(emit_dir) as emit:
            resolution = resolve_streams(emit, config, None, discard_notice_sink)
            events = list(
                iter_resolved_stream_events(
                    emit,
                    config,
                    None,
                    resolution,
                    _stream_identity(emit, resolution),
                    0,
                    15,
                )
            )
        assert [e.topic for e in events] == ["alpha"]
        assert build_topic_set(config) == ("alpha", "beta")

    def test_bounds_land_on_membership_events(self, tmp_path: Path) -> None:
        """A membership-events window selects only the in-window join."""
        emit_dir = _build_single_membership_emit(
            tmp_path,
            "queue",
            "waiters",
            _MEMBERSHIP_BASIC_COLS,
            [("trunk", "r1", 10, None), ("trunk", "r2", 30, None)],
        )
        config = _membership_events_config(
            [_membership_stream("wait_events", "engine__queue", "waiters", [])]
        )
        with open_emit(emit_dir) as emit:
            whole_tape = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )
            resolution = resolve_streams(emit, config, None, discard_notice_sink)
            bounded = list(
                iter_resolved_stream_events(
                    emit,
                    config,
                    None,
                    resolution,
                    _stream_identity(emit, resolution),
                    20,
                    None,
                )
            )

        assert [e.record_id for e in bounded] == ["r2"]
        assert bounded[0] == next(e for e in whole_tape if e.record_id == "r2")

    def test_membership_multiplicity_ties_counted_not_collapsed_under_bounds(
        self, tmp_path: Path
    ) -> None:
        """Two physical join rows tying the canonical key (contract-legal
        multiplicity) both survive a bound covering their instant — bounded
        count is by multiplicity, exactly as the shipped whole-tape seq is."""
        emit_dir = _build_single_membership_emit(
            tmp_path,
            "queue",
            "waiters",
            _MEMBERSHIP_BASIC_COLS,
            [("trunk", "r1", 10, None), ("trunk", "r1", 10, None)],
        )
        config = _membership_events_config(
            [_membership_stream("wait_events", "engine__queue", "waiters", [])]
        )
        with open_emit(emit_dir) as emit:
            whole_tape = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )
            resolution = resolve_streams(emit, config, None, discard_notice_sink)
            bounded = list(
                iter_resolved_stream_events(
                    emit,
                    config,
                    None,
                    resolution,
                    _stream_identity(emit, resolution),
                    0,
                    None,
                )
            )

        assert len(whole_tape) == 2
        assert bounded == whole_tape

    def test_resolve_streams_raises_shipped_gate_identity(self, tmp_path: Path) -> None:
        """resolve_streams runs the same eager gates iter_stream_events does —
        an unknown kind raises ExportError naming the stream."""
        emit_dir = _build_single_kind_emit(
            tmp_path,
            "item",
            record_rows=[("trunk", "r1", 10, True, None, 10, 0, "a", "x")],
            history_rows=[("trunk", "item", "r1", "status", 10, "a")],
        )
        config = _state_changes_config([_kind_stream("items", "missing_kind", [])])
        with open_emit(emit_dir) as emit:
            with pytest.raises(ExportError, match="stream 'items'"):
                resolve_streams(emit, config, None, discard_notice_sink)

    def test_resolve_streams_drives_resolved_iterator_same_as_entry_point(
        self, tmp_path: Path
    ) -> None:
        """A green config's StreamResolution drives iter_resolved_stream_events
        to the same output as the self-validating iter_stream_events entry
        point."""
        emit_dir = self._two_kind_emit_four_events(tmp_path)
        config = self._two_stream_config()
        with open_emit(emit_dir) as emit:
            resolution = resolve_streams(emit, config, None, discard_notice_sink)
            via_resolution = list(
                iter_resolved_stream_events(
                    emit,
                    config,
                    None,
                    resolution,
                    _stream_identity(emit, resolution),
                    None,
                    None,
                )
            )
            via_entry_point = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

        assert via_resolution == via_entry_point
