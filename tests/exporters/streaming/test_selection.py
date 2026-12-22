"""Tests for row selection: `where` (both stream shapes), over the promoted
mode-neutral selection spine (`exporters.selection_spine`,
`exporters.streaming.selection`).

Each `where` key is a base column name of the subject kind's records table
(the owner kind's on a membership stream): `prop__<p>`, `origin`,
`origin_number` or `ref_kind__<p>` (the doc, Decision 13); on a membership
stream an `elem__<f>` key reads the membership row itself (row-predicates.md). The gate
matrix, kind- and membership-stream behaviour, the declared-but-empty topic and the
out-of-domain refusal wording run on one shared `engine__occurrence` emit owning an
`assignment` membership table; claims 24-26 (the key forms, their refusals
and their domain refusals) run on the spanning fixture (`_support.spanning`). Every
emit is written through `write_emit`.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    enum_options,
    prop_column,
    reference_columns,
    write_emit,
)

from fabulexa_forge.config.models import KindStream, MembershipStream, StreamConfig
from fabulexa_forge.errors import (
    PredicateValueOutsideDomain,
    PredicateValueUncastable,
    StreamWhereColumnUnresolved,
    StreamWhereNotConstant,
)
from fabulexa_forge.exporters.streaming.driver import stream_export
from fabulexa_forge.reader.emit import open_emit

from ._helpers import collect_events

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.config.models import PredicateValue
    from fabulexa_forge.exporters.streaming.types import StreamEvent

#: The selection subject: an engine kind, so it can own the `assignment`
#: membership collection with its own element fields.
_OCCURRENCE = "engine__occurrence"

_BRANCHES = [
    {"fork_path": "trunk", "parent": None, "slice_at": 9999, "replication": ""}
]


def _constant(name: str, sql_type: str = "VARCHAR") -> dict[str, object]:
    """One constant-class, untracked value column."""
    return prop_column(name, sql_type, history_tracked=False, temporal_class="constant")


_OCCURRENCE_COLUMNS: tuple[dict[str, object], ...] = (
    _constant("prop__region"),
    prop_column(
        "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
    ),
    prop_column(
        "prop__legacy", "VARCHAR", history_tracked=False, temporal_class="slice_only"
    ),
    _constant("prop__priority", "BIGINT"),
    _constant("prop__site"),
    *reference_columns(
        "depot_id", "depot", history_tracked=False, temporal_class="constant"
    ),
)

_ASSIGNMENT_COLUMNS: tuple[dict[str, object], ...] = (
    _constant("elem__region"),
    _constant("elem__shift"),
)


def _record_row(
    record_id: str,
    record_index: int,
    props: dict[str, object],
    *,
    origin: str = "listed",
    deactivated_at: int | None = None,
    last_mutation_sim_time: int = 0,
) -> dict[str, object]:
    """One `records__<kind>` row created at t=0; `props` names its value columns.

    A row carrying `deactivated_at` is inactive; a listed row carries no
    `origin_number`."""
    return {
        "fork_path": "trunk",
        "record_id": record_id,
        "created_sim_time": 0,
        "active": deactivated_at is None,
        "deactivated_at": deactivated_at,
        "last_mutation_sim_time": last_mutation_sim_time,
        "record_index": record_index,
        "origin": origin,
        "origin_number": None if origin == "listed" else record_index,
        **props,
    }


#: The depots an occurrence's `depot_id` names, in `record_index` order.
_DEPOT_IDS = ("dep-1", "dep-2", "dep-3")


def _occurrence_props(
    region: str | None,
    status: str,
    legacy: str,
    priority: int,
    site: str,
    depot_id: str | None,
) -> dict[str, object]:
    return {
        "prop__region": region,
        "prop__status": status,
        "prop__legacy": legacy,
        "prop__priority": priority,
        "prop__site": site,
        "prop__depot_id": depot_id,
        "ref_index__depot_id": None if depot_id is None else _DEPOT_IDS.index(depot_id),
    }


#   r1: emea, dep-1 — the plain accepted case.
#   r2: apac, dep-2.
#   r3: apac, dep-1 — a closed membership interval (join + leave).
#   r4: emea, dep-3 — one 'u' (status a0 -> b at t=200) then a 'd' at
#       t=500, for the "non-satisfying record excludes c/u/d" test.
#   r5: region=NULL, depot_id=NULL — the "NULL never satisfies" case.
_OCCURRENCE_ROWS: list[dict[str, object]] = [
    _record_row(
        "r1",
        0,
        _occurrence_props("emea", "a", "x", 10, "hq", "dep-1"),
        origin="engine",
    ),
    _record_row(
        "r2",
        1,
        _occurrence_props("apac", "b", "y", 20, "hq", "dep-2"),
        origin="engine",
    ),
    _record_row(
        "r3",
        2,
        _occurrence_props("apac", "a", "x", 30, "remote", "dep-1"),
        origin="engine",
    ),
    _record_row(
        "r4",
        3,
        _occurrence_props("emea", "b", "y", 40, "hq", "dep-3"),
        origin="engine",
        deactivated_at=500,
        last_mutation_sim_time=200,
    ),
    _record_row(
        "r5", 4, _occurrence_props(None, "a", "x", 50, "hq", None), origin="engine"
    ),
]


def _status_row(record_id: str, sim_time: int, value: str) -> dict[str, object]:
    """One `history` row of an occurrence's `status`."""
    return {
        "fork_path": "trunk",
        "kind": _OCCURRENCE,
        "record_id": record_id,
        "property": "status",
        "sim_time": sim_time,
        "value": value,
    }


_HISTORY_ROWS: list[dict[str, object]] = [
    _status_row("r1", 0, "a"),
    _status_row("r2", 0, "b"),
    _status_row("r3", 0, "a"),
    _status_row("r4", 0, "a0"),
    _status_row("r4", 200, "b"),
    _status_row("r5", 0, "a"),
]


def _assignment_row(
    record_id: str, left_sim_time: int | None, region: str, shift: str
) -> dict[str, object]:
    return {
        "fork_path": "trunk",
        "record_id": record_id,
        "joined_sim_time": 0,
        "left_sim_time": left_sim_time,
        "join_index": 0,
        "elem__region": region,
        "elem__shift": shift,
    }


# Every elem__region is a deliberate "SHADOW*" value distinct from its owner's
# prop__region, so a `where: {prop__region: ...}` on the membership stream can only
# be satisfied by resolving the key against the owner property, never the
# element field.
_ASSIGNMENT_ROWS: list[dict[str, object]] = [
    _assignment_row("r1", None, "SHADOW1", "morning"),
    _assignment_row("r2", None, "SHADOW2", "night"),
    _assignment_row("r3", 300, "SHADOW3", "day"),
]

_ENUM_DOMAINS: dict[str, object] = {
    _OCCURRENCE: {
        "region": enum_options("emea", "apac"),
        "priority": enum_options("10", "20", "30", "40", "50"),
    }
}

# ---------------------------------------------------------------------------
# Emit builder helpers
# ---------------------------------------------------------------------------


def _build_default_occurrence_emit(tmp_path: Path) -> Path:
    """Build the shared occurrence emit (records + assignment membership + one
    referenced `depot` type; see the row tables above)."""
    write_emit(
        tmp_path,
        types=(
            TypeDecl(
                name="depot",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
            ),
        ),
        engine_kinds=(
            EngineKindDecl(
                name=_OCCURRENCE,
                role="dimension",
                description="A selectable occurrence with an assignment membership.",
                columns=_OCCURRENCE_COLUMNS,
                element_columns={"assignment": _ASSIGNMENT_COLUMNS},
            ),
        ),
        rows={
            "records__depot": [
                _record_row(depot_id, index, {})
                for index, depot_id in enumerate(_DEPOT_IDS)
            ],
            f"records__{_OCCURRENCE}": _OCCURRENCE_ROWS,
            "history": _HISTORY_ROWS,
            f"membership__{_OCCURRENCE}__assignment": _ASSIGNMENT_ROWS,
        },
        branches=_BRANCHES,
        extra={"enum_domains": _ENUM_DOMAINS},
    )
    return tmp_path


# ---------------------------------------------------------------------------
# Config builder helpers
# ---------------------------------------------------------------------------


def _kind_stream(
    name: str,
    properties: list[str],
    where: dict[str, PredicateValue] | None = None,
) -> KindStream:
    """Build one KindStream over kind 'engine__occurrence'."""
    return KindStream(name=name, kind=_OCCURRENCE, properties=properties, where=where)


def _state_changes_config(streams: list[KindStream]) -> StreamConfig:
    return StreamConfig(content="state-changes", streams=streams)


def _membership_stream(
    name: str,
    fields: list[str],
    where: dict[str, PredicateValue] | None = None,
) -> MembershipStream:
    """Build one MembershipStream over the occurrence's 'assignment' membership table."""
    return MembershipStream(
        name=name,
        membership={"kind": _OCCURRENCE, "property": "assignment"},
        fields=fields,
        where=where,
    )


def _membership_events_config(streams: list[MembershipStream]) -> StreamConfig:
    return StreamConfig(content="membership-events", streams=streams)


def _record_ids(events: list[StreamEvent]) -> frozenset[str]:
    """The distinct record_ids carried by a list of StreamEvents."""
    return frozenset(e.record_id for e in events)


def _iter_events(emit_dir: Path, config: StreamConfig) -> list[StreamEvent]:
    return collect_events(emit_dir, config, discard_notice_sink)


def _unresolved_message(stream: str, key: str, kind: str) -> str:
    """The doc's `StreamWhereColumnUnresolved` message, as a regex."""
    return re.escape(
        f"stream '{stream}': where key '{key}' is not a records column of kind"
        f" '{kind}' that row selection can read"
    )


def _not_constant_message(stream: str, key: str, temporal_class: str) -> str:
    """The doc's `StreamWhereNotConstant` message, as a regex."""
    return re.escape(
        f"stream '{stream}': where key '{key}' is not creation-constant"
        f" ({temporal_class})"
    )


# ---------------------------------------------------------------------------
# Gate matrix
# ---------------------------------------------------------------------------


class TestGateMatrix:
    """The `where` key gate (the doc's § Validation Rules), each refusal
    message leading with `stream '{name}'`."""

    def test_constant_prop_column_key_accepted(self, tmp_path: Path) -> None:
        """A constant-class `prop__<p>` key resolves without error."""
        emit_dir = _build_default_occurrence_emit(tmp_path)
        config = _state_changes_config(
            [_kind_stream("region_stream", ["region"], where={"prop__region": "emea"})]
        )
        events = _iter_events(emit_dir, config)
        assert _record_ids(events) == {"r1", "r4"}

    def test_bare_property_name_refused(self, tmp_path: Path) -> None:
        """Decision 13 inverts the bare-key grammar: `region` (the property
        name, not its column) raises StreamWhereColumnUnresolved."""
        emit_dir = _build_default_occurrence_emit(tmp_path)
        config = _state_changes_config(
            [_kind_stream("bare_stream", [], where={"region": "emea"})]
        )
        with pytest.raises(
            StreamWhereColumnUnresolved,
            match=_unresolved_message("bare_stream", "region", _OCCURRENCE),
        ):
            _iter_events(emit_dir, config)

    def test_tracked_property_refused(self, tmp_path: Path) -> None:
        """A tracked-class `prop__<p>` key raises StreamWhereNotConstant."""
        emit_dir = _build_default_occurrence_emit(tmp_path)
        config = _state_changes_config(
            [_kind_stream("tracked_stream", [], where={"prop__status": "a"})]
        )
        with pytest.raises(
            StreamWhereNotConstant,
            match=_not_constant_message("tracked_stream", "prop__status", "tracked"),
        ):
            _iter_events(emit_dir, config)

    def test_slice_only_property_refused(self, tmp_path: Path) -> None:
        """A slice_only `prop__<p>` key raises StreamWhereNotConstant."""
        emit_dir = _build_default_occurrence_emit(tmp_path)
        config = _state_changes_config(
            [_kind_stream("legacy_stream", [], where={"prop__legacy": "x"})]
        )
        with pytest.raises(
            StreamWhereNotConstant,
            match=_not_constant_message("legacy_stream", "prop__legacy", "slice_only"),
        ):
            _iter_events(emit_dir, config)

    @pytest.mark.parametrize(
        "key", ["created_sim_time", "record_index", "ref_index__depot_id", "active"]
    )
    def test_structural_column_unresolvable(self, tmp_path: Path, key: str) -> None:
        """A structural or identity column of the records table is not a key:
        StreamWhereColumnUnresolved."""
        emit_dir = _build_default_occurrence_emit(tmp_path)
        config = _state_changes_config(
            [_kind_stream("structural_stream", [], where={key: "0"})]
        )
        with pytest.raises(
            StreamWhereColumnUnresolved,
            match=_unresolved_message("structural_stream", key, _OCCURRENCE),
        ):
            _iter_events(emit_dir, config)

    def test_unknown_name_unresolvable(self, tmp_path: Path) -> None:
        """A `prop__` name the records table does not carry raises
        StreamWhereColumnUnresolved."""
        emit_dir = _build_default_occurrence_emit(tmp_path)
        config = _state_changes_config(
            [_kind_stream("bogus_stream", [], where={"prop__bogus": "x"})]
        )
        with pytest.raises(
            StreamWhereColumnUnresolved,
            match=_unresolved_message("bogus_stream", "prop__bogus", _OCCURRENCE),
        ):
            _iter_events(emit_dir, config)

    # Flipped (row-predicates.md): the `elem__shift` case moved to
    # test_membership_element_field_admitted; a structural membership column
    # takes its place among the refusals.
    @pytest.mark.parametrize("key", ["shift", "joined_sim_time"])
    def test_membership_bare_or_structural_key_unresolvable(
        self, tmp_path: Path, key: str
    ) -> None:
        """A `where` key naming a membership element field bare, or a
        structural membership column, raises StreamWhereColumnUnresolved
        naming the owner kind."""
        emit_dir = _build_default_occurrence_emit(tmp_path)
        config = _membership_events_config(
            [_membership_stream("shift_stream", ["shift"], where={key: "morning"})]
        )
        with pytest.raises(
            StreamWhereColumnUnresolved,
            match=_unresolved_message("shift_stream", key, _OCCURRENCE),
        ):
            _iter_events(emit_dir, config)

    def test_membership_element_field_admitted(self, tmp_path: Path) -> None:
        """An `elem__` key reads the membership row itself: `elem__shift:
        morning` keeps r1's assignment only."""
        # Flipped (row-predicates.md): a membership stream's `elem__<f>` key is
        # admitted, ungated; it was refused as no owner records column.
        emit_dir = _build_default_occurrence_emit(tmp_path)
        config = _membership_events_config(
            [
                _membership_stream(
                    "shift_stream", ["shift"], where={"elem__shift": "morning"}
                )
            ]
        )
        events = _iter_events(emit_dir, config)
        assert _record_ids(events) == {"r1"}
        assert [e.op for e in events] == ["join"]

    def test_uncastable_value_refused_before_any_fold(self, tmp_path: Path) -> None:
        """An uncastable `where` value raises PredicateValueUncastable,
        before any fold materializes (a recording notice sink still
        receives nothing)."""
        emit_dir = _build_default_occurrence_emit(tmp_path)
        config = _state_changes_config(
            [_kind_stream("priority_stream", [], where={"prop__priority": "abc"})]
        )
        sink = RecordingNoticeSink()
        with pytest.raises(
            PredicateValueUncastable,
            match=re.escape(
                "streams[priority_stream].where.prop__priority: 'abc' does not cast"
            ),
        ):
            collect_events(emit_dir, config, sink)
        assert sink.notices == []


# ---------------------------------------------------------------------------
# Kind stream `where`
# ---------------------------------------------------------------------------


class TestKindStreamWhere:
    """`where` on a KindStream: non-satisfying records are excluded whole,
    orthogonally to projection."""

    def test_non_satisfying_record_excludes_c_u_d_and_seq_stays_dense(
        self, tmp_path: Path
    ) -> None:
        """r4 (region=emea) has a 'c', a 'u' and a 'd'; excluding it via
        `where: {prop__region: apac}` drops all three, and seq stays 1-based
        and gap-free over the survivors."""
        emit_dir = _build_default_occurrence_emit(tmp_path)
        config = _state_changes_config(
            [_kind_stream("apac_stream", ["status"], where={"prop__region": "apac"})]
        )
        events = _iter_events(emit_dir, config)
        assert _record_ids(events) == {"r2", "r3"}
        assert [e.seq for e in events] == list(range(1, len(events) + 1))

    def test_predicated_property_need_not_be_projected(self, tmp_path: Path) -> None:
        """`where` reads the subject relation, not the projection —
        `prop__region` selects rows even when only `status` is projected, and
        the after-image never carries `region`."""
        emit_dir = _build_default_occurrence_emit(tmp_path)
        config = _state_changes_config(
            [_kind_stream("status_only", ["status"], where={"prop__region": "emea"})]
        )
        events = _iter_events(emit_dir, config)
        assert _record_ids(events) == {"r1", "r4"}
        for event in events:
            if event.after is not None:  # a 'd' event carries no after-image
                assert "region" not in event.after

    def test_reference_valued_constant_property_compared_over_base_ids(
        self, tmp_path: Path
    ) -> None:
        """A `where` key on a reference-valued constant property compares
        over base-layer record ids (r1 and r3 both carry depot_id='dep-1')."""
        emit_dir = _build_default_occurrence_emit(tmp_path)
        config = _state_changes_config(
            [_kind_stream("depot_stream", [], where={"prop__depot_id": "dep-1"})]
        )
        events = _iter_events(emit_dir, config)
        assert _record_ids(events) == {"r1", "r3"}

    def test_null_never_satisfies(self, tmp_path: Path) -> None:
        """r5's region is NULL; it is selected by neither branch of a
        `where` on `prop__region`."""
        emit_dir = _build_default_occurrence_emit(tmp_path)
        emea_events = _iter_events(
            emit_dir,
            _state_changes_config(
                [_kind_stream("emea", [], where={"prop__region": "emea"})]
            ),
        )
        apac_events = _iter_events(
            emit_dir,
            _state_changes_config(
                [_kind_stream("apac", [], where={"prop__region": "apac"})]
            ),
        )
        assert "r5" not in _record_ids(emea_events)
        assert "r5" not in _record_ids(apac_events)

    def test_overlapping_streams_select_independently(self, tmp_path: Path) -> None:
        """Two streams over the same kind with different `where` each scope
        their own feed."""
        emit_dir = _build_default_occurrence_emit(tmp_path)
        config = _state_changes_config(
            [
                _kind_stream("emea_feed", [], where={"prop__region": "emea"}),
                _kind_stream("apac_feed", [], where={"prop__region": "apac"}),
            ]
        )
        events = _iter_events(emit_dir, config)
        by_topic: dict[str, frozenset[str]] = {
            name: _record_ids([e for e in events if e.topic == name])
            for name in ("emea_feed", "apac_feed")
        }
        assert by_topic["emea_feed"] == {"r1", "r4"}
        assert by_topic["apac_feed"] == {"r2", "r3"}


# ---------------------------------------------------------------------------
# Membership stream where
# ---------------------------------------------------------------------------


class TestMembershipStreamWhere:
    """A membership stream's `where` resolves through the parent-lookup spine
    over its owner kind."""

    def test_where_alone(self, tmp_path: Path) -> None:
        emit_dir = _build_default_occurrence_emit(tmp_path)
        config = _membership_events_config(
            [_membership_stream("emea_ward", [], where={"prop__region": "emea"})]
        )
        events = _iter_events(emit_dir, config)
        assert _record_ids(events) == {"r1"}

    def test_non_satisfying_owner_join_and_leave_both_excluded(
        self, tmp_path: Path
    ) -> None:
        """r3's interval is closed (join + leave); excluding r3 via `where`
        drops both events, not just one."""
        emit_dir = _build_default_occurrence_emit(tmp_path)
        config = _membership_events_config(
            [_membership_stream("emea_ward", [], where={"prop__region": "emea"})]
        )
        events = _iter_events(emit_dir, config)
        assert "r3" not in _record_ids(events)
        assert [e.op for e in events if e.record_id == "r1"] == ["join"]

    def test_owner_column_selects_while_element_field_projects(
        self, tmp_path: Path
    ) -> None:
        """`where: {prop__region: emea}` selects by the OWNER's prop__region
        (r1's real region is 'emea'); the after-image's projected `region`
        field is r1's elem__region value ('SHADOW1'), distinct from the
        selecting value — selection reads the owner, projection reads the
        element."""
        emit_dir = _build_default_occurrence_emit(tmp_path)
        config = _membership_events_config(
            [
                _membership_stream(
                    "shadow_ward", ["region"], where={"prop__region": "emea"}
                )
            ]
        )
        events = _iter_events(emit_dir, config)
        assert _record_ids(events) == {"r1"}
        (event,) = events
        assert event.after is not None
        assert event.after["region"] == "SHADOW1"


# ---------------------------------------------------------------------------
# Zero-match selection
# ---------------------------------------------------------------------------


class TestZeroMatchSelection:
    """A `where` matching zero rows still declares its topic — present and
    empty, exit 0."""

    def test_declared_but_empty_topic_at_exit_zero(self, tmp_path: Path) -> None:
        emit_dir = _build_default_occurrence_emit(tmp_path)
        config = _state_changes_config(
            [_kind_stream("no_site", [], where={"prop__site": "nowhere"})]
        )
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        sink = RecordingNoticeSink()
        with open_emit(emit_dir) as emit:
            outcome = stream_export(emit, config, "jsonl", "file", out_dir, None, sink)
        assert outcome.events_per_topic["no_site"] == 0
        assert (out_dir / "no_site.jsonl").read_text() == ""
        # 'site' carries no enum_domains entry — the domain check does not
        # apply, so the value loads and draws no notice.
        assert sink.notices == []


# ---------------------------------------------------------------------------
# Out-of-domain where values
# ---------------------------------------------------------------------------


class TestOutOfDomainRefusals:
    """An out-of-domain `where` element raises PredicateValueOutsideDomain at
    load, with selection-spine.md wording, whether it is the value's only element or
    one of several."""

    @pytest.mark.parametrize(
        ("stream", "value"),
        [
            ("wholly", "namer"),  # every element outside the domain
            ("partial", ["emea", "namer"]),  # 'emea' inside, 'namer' outside
        ],
    )
    def test_outside_domain_element_refused(
        self, tmp_path: Path, stream: str, value: PredicateValue
    ) -> None:
        emit_dir = _build_default_occurrence_emit(tmp_path)
        config = _state_changes_config(
            [_kind_stream(stream, [], where={"prop__region": value})]
        )
        sink = RecordingNoticeSink()
        with pytest.raises(PredicateValueOutsideDomain) as excinfo:
            collect_events(emit_dir, config, sink)

        assert str(excinfo.value) == (
            f"streams[{stream}].where.prop__region:\n"
            f"  'namer' is not a declared value of {_OCCURRENCE}.region.\n"
            "  Declared values: emea, apac."
        )
        assert sink.notices == []

    def test_deterministic_order_streams_then_keys_then_elements(
        self, tmp_path: Path
    ) -> None:
        """The first outside element in stream, key, element order is refused;
        fixing each refusal in turn surfaces the next."""
        emit_dir = _build_default_occurrence_emit(tmp_path)
        first_wheres: list[dict[str, PredicateValue]] = [
            {"prop__region": ["namer_a", "namer_b"], "prop__priority": ["999"]},
            {"prop__region": ["namer_b"], "prop__priority": ["999"]},
            {"prop__region": ["emea"], "prop__priority": ["999"]},
            {"prop__region": ["emea"]},
        ]
        refused: list[str] = []
        for first_where in first_wheres:
            config = _state_changes_config(
                [
                    _kind_stream("s_first", [], where=first_where),
                    _kind_stream(
                        "s_second", [], where={"prop__region": ["emea", "namer_c"]}
                    ),
                ]
            )
            with pytest.raises(PredicateValueOutsideDomain) as excinfo:
                _iter_events(emit_dir, config)
            refused.append(str(excinfo.value).split(" is not a declared value")[0])

        assert refused == [
            "streams[s_first].where.prop__region:\n  'namer_a'",
            "streams[s_first].where.prop__region:\n  'namer_b'",
            "streams[s_first].where.prop__priority:\n  '999'",
            "streams[s_second].where.prop__region:\n  'namer_c'",
        ]


# ---------------------------------------------------------------------------
# `where` on a kind with no enum_domains entry
# ---------------------------------------------------------------------------


def _build_widget_emit(tmp_path: Path, record_rows: list[dict[str, object]]) -> Path:
    """Build a minimal `widget` emit with a constant `prop__region` and no
    `enum_domains` entry."""
    write_emit(
        tmp_path,
        types=(
            TypeDecl(
                name="widget",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                properties=(_constant("prop__region"),),
            ),
        ),
        rows={"records__widget": record_rows},
        branches=_BRANCHES,
    )
    return tmp_path


class TestWhereWithoutEnumDomains:
    """`where` on a kind with no `enum_domains` entry resolves against the
    kind's records spine: no domain check applies, and no notice is drawn."""

    def test_where_selects_on_a_kind_without_enum_domains(self, tmp_path: Path) -> None:
        emit_dir = _build_widget_emit(
            tmp_path,
            record_rows=[
                _record_row("w1", 0, {"prop__region": "emea"}),
                _record_row("w2", 1, {"prop__region": "apac"}),
            ],
        )
        config = StreamConfig(
            content="state-changes",
            streams=[
                KindStream(
                    name="emea_widgets",
                    kind="widget",
                    properties=[],
                    where={"prop__region": "emea"},
                )
            ],
        )
        sink = RecordingNoticeSink()
        events = collect_events(emit_dir, config, sink)
        assert _record_ids(events) == {"w1"}
        assert sink.notices == []


# ---------------------------------------------------------------------------
# Claims 24-26 on the spanning fixture
# ---------------------------------------------------------------------------


def _spanning_kind_config(kind: str, where: dict[str, PredicateValue]) -> StreamConfig:
    """One state-changes stream named `selected` over `kind`, filtered by
    `where`."""
    return StreamConfig(
        content="state-changes",
        streams=[KindStream(name="selected", kind=kind, properties=[], where=where)],
    )


def _holders_config(where: dict[str, PredicateValue]) -> StreamConfig:
    """One membership-events stream named `selected` over
    `courier.capacity__holders`, filtered by `where`."""
    return StreamConfig(
        content="membership-events",
        streams=[
            MembershipStream(
                name="selected",
                membership={"kind": "courier", "property": "capacity__holders"},
                fields=["subject"],
                where=where,
            )
        ],
    )


class TestSpanningKeyForms:
    """Claim 24: each base-column key form selects exactly the satisfying
    records' events, on a kind stream and on a membership stream's owner."""

    @pytest.mark.parametrize(
        ("kind", "where", "selected"),
        [
            ("customer", {"prop__segment": "retail"}, {"k01"}),
            ("customer", {"prop__segment": "business"}, {"k02"}),
            ("order", {"origin": "arrives:web"}, {"o01", "o03"}),
            ("order", {"origin": "arrives:phone"}, {"o02"}),
            ("order", {"origin_number": "0"}, {"o01", "o02"}),
            ("order", {"origin_number": ["1"]}, {"o03"}),
            ("engine__decision", {"ref_kind__subject": "order"}, {"x02"}),
            ("engine__decision", {"ref_kind__subject": "customer"}, {"x01"}),
        ],
    )
    def test_kind_stream_selects_exactly_the_satisfying_records(
        self,
        spanning: Path,
        kind: str,
        where: dict[str, PredicateValue],
        selected: set[str],
    ) -> None:
        """Claim 24 (kind stream): `prop__<p>`, `origin`, `origin_number` and
        `ref_kind__<p>` each select exactly the records satisfying them."""
        events = collect_events(
            spanning, _spanning_kind_config(kind, where), discard_notice_sink
        )
        assert _record_ids(events) == selected

    @pytest.mark.parametrize(
        ("where", "selected"),
        [
            ({"prop__name": "Ada"}, {"r01"}),
            ({"prop__name": "Bo"}, set()),
            ({"origin": "listed"}, {"r01"}),
            ({"origin": "arrives:agency"}, set()),
        ],
    )
    def test_membership_stream_selects_on_its_owner(
        self,
        spanning: Path,
        where: dict[str, PredicateValue],
        selected: set[str],
    ) -> None:
        """Claim 24 (membership stream): a constant `prop__<p>` and `origin`
        of the owner `courier` select its holders' events (r01 `Ada`,
        `listed`, holds two orders; r02 `Bo`, `arrives:agency`, holds none)."""
        events = collect_events(spanning, _holders_config(where), discard_notice_sink)
        assert _record_ids(events) == selected
        assert [e.op for e in events] == (["join", "join", "leave"] if selected else [])


class TestSpanningKeyRefusals:
    """Claim 25: Decision 13's refusals, with the doc's messages."""

    @pytest.mark.parametrize(
        ("kind", "key"),
        [
            ("customer", "segment"),
            ("engine__decision", "subject"),
            ("engine__decision", "subject_kind"),
            ("customer", "record_id"),
        ],
    )
    def test_non_column_or_identity_key_unresolved_on_kind_stream(
        self, spanning: Path, kind: str, key: str
    ) -> None:
        """Claim 25: a bare property name, a `<p>_kind` key and `record_id`
        each raise StreamWhereColumnUnresolved with the doc's message."""
        with pytest.raises(
            StreamWhereColumnUnresolved,
            match=_unresolved_message("selected", key, kind),
        ):
            collect_events(
                spanning,
                _spanning_kind_config(kind, {key: "x"}),
                discard_notice_sink,
            )

    # Flipped (row-predicates.md): the `elem__claim` case moved to
    # test_element_column_key_admitted_on_membership_stream; a structural
    # membership column takes its place among the refusals.
    @pytest.mark.parametrize("key", ["claim", "subject", "join_index"])
    def test_element_field_key_unresolved_on_membership_stream(
        self, spanning: Path, key: str
    ) -> None:
        """Claim 25: a bare element-field key of `capacity__holders`, or a
        structural membership column, is not a records column of the owner
        `courier`."""
        with pytest.raises(
            StreamWhereColumnUnresolved,
            match=_unresolved_message("selected", key, "courier"),
        ):
            collect_events(
                spanning, _holders_config({key: "route:west"}), discard_notice_sink
            )

    @pytest.mark.parametrize(
        ("claim", "ops"),
        [("route:west", ["join"]), ("route:east", ["join", "leave"])],
    )
    def test_element_column_key_admitted_on_membership_stream(
        self, spanning: Path, claim: str, ops: list[str]
    ) -> None:
        """Claim 12: `elem__claim` reads the membership row itself, keeping
        the one holding with that claim (o02 west, open; o01 east, left)."""
        events = collect_events(
            spanning, _holders_config({"elem__claim": claim}), discard_notice_sink
        )
        assert [e.op for e in events] == ops

    @pytest.mark.parametrize(
        ("kind", "key", "temporal_class"),
        [
            ("engine__queue", "ref_kind__head", "tracked"),
            ("customer", "prop__run__loyalty", "tracked"),
            ("customer", "prop__entered__loyalty", "slice_only"),
        ],
    )
    def test_non_constant_gating_column_refused(
        self, spanning: Path, kind: str, key: str, temporal_class: str
    ) -> None:
        """Claim 25: `ref_kind__head` (gated by its tracked sibling
        `prop__head`), a tracked `prop__<p>` (`prop__run__loyalty`; a
        lifecycle's state column is refused by name first, Claim 10) and the
        slice_only `prop__entered__loyalty` raise StreamWhereNotConstant."""
        with pytest.raises(
            StreamWhereNotConstant,
            match=_not_constant_message("selected", key, temporal_class),
        ):
            collect_events(
                spanning,
                _spanning_kind_config(kind, {key: "x"}),
                discard_notice_sink,
            )


class TestSpanningDomainRefusals:
    """Claim 26: values outside a key's declared domain are refused at load;
    a value the column's type cannot hold is refused."""

    @pytest.mark.parametrize(
        ("kind", "key", "value"),
        [
            ("order", "origin", "arrives:fax"),
            ("engine__decision", "ref_kind__subject", "patient"),
        ],
    )
    def test_out_of_domain_value_refused(
        self, spanning: Path, kind: str, key: str, value: str
    ) -> None:
        """Claim 26: an `origin` outside the type's origin ids and a
        `ref_kind__subject` outside its `references_kinds` each raise
        PredicateValueOutsideDomain naming the location and the element."""
        with pytest.raises(PredicateValueOutsideDomain) as excinfo:
            collect_events(
                spanning,
                _spanning_kind_config(kind, {key: value}),
                discard_notice_sink,
            )
        message = str(excinfo.value)
        assert message.startswith(f"streams[selected].where.{key}:")
        assert f"'{value}'" in message

    def test_uncastable_origin_number_refused(self, spanning: Path) -> None:
        """Claim 26: `origin_number: "x"` does not cast to the column's BIGINT
        and raises PredicateValueUncastable."""
        with pytest.raises(
            PredicateValueUncastable,
            match=re.escape("streams[selected].where.origin_number: 'x'"),
        ):
            collect_events(
                spanning,
                _spanning_kind_config("order", {"origin_number": "x"}),
                discard_notice_sink,
            )
