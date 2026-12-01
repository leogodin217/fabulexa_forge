"""Tests for `exporters.source.init.generate_source_init_config`.

Covers:
- One state table per kind, name verbatim `<kind>`.
- One junction per membership table, named `<K>_<p>`.
- No `where` is ever proposed.
- The `versions` events stub: one active source per tracked-property kind,
  membership sources and lifecycle-only kinds appended commented-out.
- No tracked property anywhere -> the events stub is fully commented, with
  the lifecycle-only note.
- A name collision (underscore-bearing identifiers) comments out the later
  proposal with a collision note; the emitted config still parses and plans
  clean.
- The `keys:` proposal: `record_index` active for every kind, with
  `record_id` offered as a commented alternative.
- `init` documentation annotations: the `# Scenario:` block, and a
  documented candidate still plans clean.
- Non-exempt `slice_only` columns are never proposed; one notice each.
- An emit predating `history_tracked` -> `SourceHistoryTrackedRequired`; an
  incoherent `presentation_keys` block -> `PresentationKeysInvalidError`.
- Round-trip: generated YAML -> `load_export_config` -> `build_source_plan`
  clean.
- Proposal order follows sidecar table declaration order; output
  deterministic across two runs.
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.sidecar_builder import (
    identity_column,
    key_space,
    partition_key,
    prop_column,
    write_emit,
)

from exporters._emit_fixtures import _create_ddl, _table_spec
from exporters.source._source_fixtures import _HISTORY_COLUMNS, build_source_test_emit
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.loader import load_export_config
from fabulexa_forge.errors import SourceHistoryTrackedRequired
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.source.init import generate_source_init_config
from fabulexa_forge.exporters.source.plan import build_source_plan
from fabulexa_forge.reader import open_emit
from fabulexa_forge.reader.errors import PresentationKeysInvalidError

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _generate(emit_dir: Path) -> str:
    """Generate the candidate config, discarding notices."""
    with open_emit(emit_dir) as emit:
        return generate_source_init_config(emit, discard_notice_sink)


def _generate_recording_notices(emit_dir: Path) -> tuple[str, RecordingNoticeSink]:
    """Generate the candidate config, recording every notice."""
    sink = RecordingNoticeSink()
    with open_emit(emit_dir) as emit:
        content = generate_source_init_config(emit, sink)
    return content, sink


def _assert_round_trip_plans_clean(
    emit_dir: Path, content: str, tmp_path: Path
) -> None:
    """Load the generated YAML and build a source plan against it — must not raise."""
    cfg_path = tmp_path / "candidate.yaml"
    cfg_path.write_text(content, encoding="utf-8")
    config = load_export_config(cfg_path)
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(
            emit.sidecar.runtime(), config.rebase, None, None
        )
        election = resolve_election(emit.sidecar, config.keys)
        build_source_plan(emit, config, anchor, election, discard_notice_sink)


def _flat_records_emit(
    tmp_path: Path,
    kind: str,
    columns: list[dict[str, object]],
    row_values: list[object],
    extra: dict[str, object] | None = None,
) -> Path:
    """Build a single-kind, single-row source-mode emit."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir(parents=True, exist_ok=True)
    table_name = f"records__{kind}"
    conn = duckdb.connect(str(emit_dir / "run.duckdb"))
    conn.execute(_create_ddl(table_name, columns))
    placeholders = ", ".join(["?"] * len(row_values))
    conn.execute(f'INSERT INTO "{table_name}" VALUES ({placeholders})', row_values)
    conn.close()
    write_emit(
        emit_dir,
        tables=[_table_spec(table_name, "records", columns, 1, record_kind=kind)],
        branches=[{"fork_path": "trunk", "parent": None, "slice_at": 100}],
        extra=extra,
    )
    return emit_dir


_UNTRACKED_FLAT_COLUMNS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
    prop_column(
        "prop__name", "VARCHAR", history_tracked=False, temporal_class="constant"
    ),
]

_UNTRACKED_FLAT_ROW: list[object] = ["trunk", "w1", 10, True, None, 10, 0, "Widget"]


# ---------------------------------------------------------------------------
# State tables: one per kind
# ---------------------------------------------------------------------------


def test_state_table_one_per_flat_kind_verbatim_name(tmp_path: Path) -> None:
    """A kind proposes exactly `- name: <kind>\\n  kind: <kind>`."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    build_source_test_emit(emit_dir)
    content = _generate(emit_dir)
    assert "    - name: location\n      kind: location\n" in content


# ---------------------------------------------------------------------------
# Junction tables: one per membership table, named <K>_<p>
# ---------------------------------------------------------------------------


def test_junction_named_owner_kind_property(tmp_path: Path) -> None:
    """A membership table proposes `- name: <K>_<p>\\n  membership: {...}`."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    build_source_test_emit(emit_dir)
    content = _generate(emit_dir)
    assert (
        "    - name: visit_team\n"
        "      membership: {kind: visit, property: team}\n" in content
    )


# ---------------------------------------------------------------------------
# Owner membership estate
# ---------------------------------------------------------------------------

_TRACKED_ACTOR_COLUMNS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
    prop_column(
        "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
    ),
]

_TRACKED_ACTOR_ROW: list[object] = ["trunk", "a1", 10, True, 10, 0, "on-duty"]

_OWNER_MEMBERSHIP_COLUMNS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "joined_sim_time", "type": "BIGINT"},
    {"name": "left_sim_time", "type": "BIGINT"},
    {"name": "elem__seat", "type": "VARCHAR"},
]


def _build_owner_membership_emit(tmp_path: Path) -> Path:
    """A tracked `actor` owner (so the events block stays live) plus a
    `membership__actor__team` table it owns."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    conn = duckdb.connect(str(emit_dir / "run.duckdb"))
    conn.execute(_create_ddl("records__actor", _TRACKED_ACTOR_COLUMNS))
    conn.execute(_create_ddl("membership__actor__team", _OWNER_MEMBERSHIP_COLUMNS))
    conn.execute(
        'INSERT INTO "records__actor" VALUES (?, ?, ?, ?, NULL, ?, ?, ?)',
        _TRACKED_ACTOR_ROW,
    )
    conn.execute(
        'INSERT INTO "membership__actor__team" VALUES (?, ?, ?, NULL, ?)',
        ["trunk", "a1", 10, "front"],
    )
    conn.close()
    write_emit(
        emit_dir,
        tables=[
            _table_spec(
                "records__actor",
                "records",
                _TRACKED_ACTOR_COLUMNS,
                1,
                record_kind="actor",
            ),
            _table_spec(
                "membership__actor__team",
                "membership",
                _OWNER_MEMBERSHIP_COLUMNS,
                1,
                record_kind="actor",
                property_name="team",
            ),
        ],
        branches=[{"fork_path": "trunk", "parent": None, "slice_at": 100}],
    )
    return emit_dir


def test_no_where_ever_proposed(tmp_path: Path) -> None:
    """No `where` key is ever proposed anywhere in `init` output."""
    emit_dir = _build_owner_membership_emit(tmp_path)
    content = _generate(emit_dir)
    assert "where" not in content


# ---------------------------------------------------------------------------
# Events stub
# ---------------------------------------------------------------------------


def test_events_stub_active_per_tracked_kind_rest_commented(tmp_path: Path) -> None:
    """`versions` carries one active source per tracked kind; lifecycle-only
    kinds and membership sources are appended commented-out."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    build_source_test_emit(emit_dir)
    content = _generate(emit_dir)
    assert "  events:\n    name: versions\n    sources:\n" in content
    assert "      - kind: visit\n" in content
    assert "      - kind: shift\n" in content
    assert (
        "      # - kind: location  # lifecycle-only: no tracked property\n" in content
    )
    assert "      # - kind: order  # lifecycle-only: no tracked property\n" in content
    assert "      # - kind: actor  # lifecycle-only: no tracked property\n" in content
    assert "      # - membership: {kind: visit, property: team}\n" in content


def test_no_tracked_property_fully_comments_events_stub(tmp_path: Path) -> None:
    """No kind carries a tracked property -> the whole `events:` block, name
    included, is commented out with the lifecycle-only note."""
    emit_dir = _flat_records_emit(
        tmp_path, "widget", _UNTRACKED_FLAT_COLUMNS, _UNTRACKED_FLAT_ROW
    )
    content = _generate(emit_dir)
    assert "  # events:  # this emit's declared history is lifecycle-only" in content
    assert "  #   name: versions\n" in content
    assert "  #   sources:\n" in content
    assert "  #     - kind: widget\n" in content
    assert "\n  events:\n" not in content


# ---------------------------------------------------------------------------
# Name collisions
# ---------------------------------------------------------------------------


def _build_collision_emit(tmp_path: Path) -> Path:
    """A records kind literally named `team_roster` declared before the
    `membership__team__roster` table it collides with (auto-derived name
    `team_roster`)."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    team_cols = _UNTRACKED_FLAT_COLUMNS
    roster_cols = _UNTRACKED_FLAT_COLUMNS
    membership_cols: list[dict[str, object]] = [
        identity_column("fork_path", "VARCHAR"),
        identity_column("record_id", "VARCHAR"),
        {"name": "joined_sim_time", "type": "BIGINT"},
        {"name": "left_sim_time", "type": "BIGINT"},
        {"name": "elem__seat", "type": "VARCHAR"},
    ]
    conn = duckdb.connect(str(emit_dir / "run.duckdb"))
    conn.execute(_create_ddl("records__team", team_cols))
    conn.execute(_create_ddl("records__team_roster", roster_cols))
    conn.execute(_create_ddl("membership__team__roster", membership_cols))
    conn.execute(
        'INSERT INTO "records__team" VALUES (?, ?, ?, ?, NULL, ?, ?, ?)',
        ["trunk", "t1", 10, True, 10, 0, "Team A"],
    )
    conn.execute(
        'INSERT INTO "records__team_roster" VALUES (?, ?, ?, ?, NULL, ?, ?, ?)',
        ["trunk", "r1", 10, True, 10, 0, "Roster"],
    )
    conn.execute(
        'INSERT INTO "membership__team__roster" VALUES (?, ?, ?, NULL, ?)',
        ["trunk", "t1", 10, "front"],
    )
    conn.close()
    write_emit(
        emit_dir,
        tables=[
            _table_spec("records__team", "records", team_cols, 1, record_kind="team"),
            _table_spec(
                "records__team_roster",
                "records",
                roster_cols,
                1,
                record_kind="team_roster",
            ),
            _table_spec(
                "membership__team__roster",
                "membership",
                membership_cols,
                1,
                record_kind="team",
                property_name="roster",
            ),
        ],
        branches=[{"fork_path": "trunk", "parent": None, "slice_at": 100}],
    )
    return emit_dir


def test_name_collision_comments_out_later_proposal(tmp_path: Path) -> None:
    """The later `team_roster` proposal (the junction) is commented, with a
    collision note; the earlier `records__team_roster` state table stays live."""
    emit_dir = _build_collision_emit(tmp_path)
    content = _generate(emit_dir)
    assert "    - name: team_roster\n      kind: team_roster\n" in content
    assert (
        "    # NOTE: name 'team_roster' collides with an earlier proposal"
        " above; rename one before uncommenting\n"
        "    # - name: team_roster\n"
        "    #   membership: {kind: team, property: roster}\n" in content
    )
    _assert_round_trip_plans_clean(emit_dir, content, tmp_path)


# ---------------------------------------------------------------------------
# `keys:` proposal — record_index active, resolvability alternatives
# ---------------------------------------------------------------------------


def test_undeclared_registry_proposes_record_index(tmp_path: Path) -> None:
    """No `presentation_keys` block at all -> every kind proposes the
    `record_index` scalar, with only the record_id alternative commented."""
    emit_dir = _flat_records_emit(
        tmp_path, "widget", _UNTRACKED_FLAT_COLUMNS, _UNTRACKED_FLAT_ROW
    )
    content = _generate(emit_dir)
    assert "  # widget: record_id\n  widget: record_index\n" in content
    assert "# widget: presentation_id" not in content


# ---------------------------------------------------------------------------
# `init` documentation annotations (documentation-channel Phase 6)
# ---------------------------------------------------------------------------

#: A tracked `vehicle` kind that owns a `passengers` membership table --
#: documented table descriptions on both.
_DOCUMENTED_VEHICLE_COLUMNS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
    prop_column(
        "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
    ),
]

_DOCUMENTED_PASSENGERS_COLUMNS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "joined_sim_time", "type": "BIGINT"},
    {"name": "left_sim_time", "type": "BIGINT"},
    {"name": "elem__seat", "type": "VARCHAR"},
]


def _build_documented_source_emit(
    tmp_path: Path, *, scenario_description: str | None
) -> Path:
    """A documented `vehicle` owner with a `passengers` junction."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    conn = duckdb.connect(str(emit_dir / "run.duckdb"))
    conn.execute(_create_ddl("records__vehicle", _DOCUMENTED_VEHICLE_COLUMNS))
    conn.execute(
        _create_ddl("membership__vehicle__passengers", _DOCUMENTED_PASSENGERS_COLUMNS)
    )
    conn.execute(_create_ddl("history", _HISTORY_COLUMNS))
    conn.execute(
        'INSERT INTO "records__vehicle" VALUES (?, ?, ?, ?, NULL, ?, ?, ?)',
        ["trunk", "veh1", 10, True, 10, 0, "idle"],
    )
    conn.execute(
        'INSERT INTO "membership__vehicle__passengers" VALUES (?, ?, ?, NULL, ?)',
        ["trunk", "veh1", 10, "1A"],
    )
    # Creation-seed history row (contract § history) for the tracked property.
    conn.execute(
        'INSERT INTO "history" VALUES (?, ?, ?, ?, ?, ?)',
        ["trunk", "vehicle", "veh1", "status", 10, "idle"],
    )
    conn.close()
    vehicle_table = _table_spec(
        "records__vehicle",
        "records",
        _DOCUMENTED_VEHICLE_COLUMNS,
        1,
        record_kind="vehicle",
    )
    vehicle_table["description"] = "Vehicles operating in the fleet."
    passengers_table = _table_spec(
        "membership__vehicle__passengers",
        "membership",
        _DOCUMENTED_PASSENGERS_COLUMNS,
        1,
        record_kind="vehicle",
        property_name="passengers",
    )
    passengers_table["description"] = "Passengers riding each vehicle."
    extra: dict[str, object] = {}
    if scenario_description is not None:
        extra["scenario_description"] = scenario_description
    write_emit(
        emit_dir,
        tables=[
            vehicle_table,
            passengers_table,
            _table_spec("history", "fixed", _HISTORY_COLUMNS, 1),
        ],
        branches=[{"fork_path": "trunk", "parent": None, "slice_at": 100}],
        extra=extra,
    )
    return emit_dir


def test_scenario_comment_present_when_declared(tmp_path: Path) -> None:
    """A declared `scenario_description` renders as a `# Scenario:` block."""
    emit_dir = _build_documented_source_emit(
        tmp_path, scenario_description="A city fleet simulation."
    )
    content = _generate(emit_dir)
    assert "# Scenario:\n#   A city fleet simulation.\n" in content


def test_scenario_comment_absent_when_not_declared(tmp_path: Path) -> None:
    """No `scenario_description` -> no `# Scenario:` block anywhere."""
    emit_dir = _build_documented_source_emit(tmp_path, scenario_description=None)
    content = _generate(emit_dir)
    assert "# Scenario:" not in content


def test_documented_proposal_plans_clean(tmp_path: Path) -> None:
    """The annotated candidate config still loads and plans clean."""
    emit_dir = _build_documented_source_emit(
        tmp_path, scenario_description="A city fleet simulation."
    )
    content = _generate(emit_dir)
    _assert_round_trip_plans_clean(emit_dir, content, tmp_path)


# ---------------------------------------------------------------------------
# `slice_only` columns
# ---------------------------------------------------------------------------


_SLICE_ONLY_COLUMNS: list[dict[str, object]] = [
    *_UNTRACKED_FLAT_COLUMNS,
    prop_column(
        "prop__region", "VARCHAR", history_tracked=False, temporal_class="slice_only"
    ),
]

_SLICE_ONLY_ROW: list[object] = [*_UNTRACKED_FLAT_ROW, "north"]


def test_slice_only_column_never_proposed_one_notice(tmp_path: Path) -> None:
    """A non-exempt `slice_only` column is never proposed; exactly one
    'slice-only-column-omitted' notice fires for it."""
    emit_dir = _flat_records_emit(
        tmp_path, "widget", _SLICE_ONLY_COLUMNS, _SLICE_ONLY_ROW
    )
    content, sink = _generate_recording_notices(emit_dir)
    assert "prop__region" not in content
    slice_only_notices = [
        n for n in sink.notices if n.code == "slice-only-column-omitted"
    ]
    assert len(slice_only_notices) == 1
    assert "prop__region" in slice_only_notices[0].message
    assert "widget" in slice_only_notices[0].message


# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------


_NO_HISTORY_TRACKED_COLUMNS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
    {"name": "prop__name", "type": "VARCHAR"},
]

_NO_HISTORY_TRACKED_ROW: list[object] = ["trunk", "w1", 10, True, None, 10, 0, "Widget"]


def test_emit_predating_history_tracked_raises(tmp_path: Path) -> None:
    """No column anywhere in the emit declares `history_tracked` ->
    `SourceHistoryTrackedRequired`, before any proposal is written."""
    emit_dir = _flat_records_emit(
        tmp_path, "widget", _NO_HISTORY_TRACKED_COLUMNS, _NO_HISTORY_TRACKED_ROW
    )
    with pytest.raises(SourceHistoryTrackedRequired):
        _generate(emit_dir)


_LOCATION_KEYS_INCOHERENT: dict[str, object] = {
    "widget": {
        "key": {
            **partition_key(key_space("counter", prefix="", width=3, start=1)),
            # 'counter' expects unique_within='emit', branch_stable=False,
            # slice_stable=False — disagrees with the declared scalars.
            "unique_within": "branch",
            "branch_stable": True,
            "slice_stable": True,
        }
    }
}


def test_incoherent_presentation_keys_raises(tmp_path: Path) -> None:
    """A present-but-incoherent `presentation_keys` block ->
    `PresentationKeysInvalidError`, from the sidecar's strict accessor."""
    emit_dir = _flat_records_emit(
        tmp_path,
        "widget",
        _UNTRACKED_FLAT_COLUMNS,
        _UNTRACKED_FLAT_ROW,
        extra={"presentation_keys": _LOCATION_KEYS_INCOHERENT},
    )
    with pytest.raises(PresentationKeysInvalidError):
        _generate(emit_dir)


# ---------------------------------------------------------------------------
# Round-trip, ordering, determinism
# ---------------------------------------------------------------------------


def test_round_trip_flat_and_subtyped_kinds_plan_clean(tmp_path: Path) -> None:
    """The full candidate — state tables, a junction, and the events stub —
    loads and plans clean."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    build_source_test_emit(emit_dir)
    content = _generate(emit_dir)
    _assert_round_trip_plans_clean(emit_dir, content, tmp_path)


def test_proposal_order_follows_sidecar_declaration_order(tmp_path: Path) -> None:
    """`tables:` entries appear in sidecar table-declaration order."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    build_source_test_emit(emit_dir)
    content = _generate(emit_dir)
    names_in_order = [
        line.strip()[len("- name: ") :]
        for line in content.splitlines()
        if line.strip().startswith("- name:")
    ]
    assert names_in_order == [
        "visit",
        "shift",
        "location",
        "order",
        "actor",
        "visit_team",
    ]


def test_output_deterministic_across_two_runs(tmp_path: Path) -> None:
    """Two independent generations of the same emit are byte-identical."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    build_source_test_emit(emit_dir)
    first = _generate(emit_dir)
    second = _generate(emit_dir)
    assert first == second
