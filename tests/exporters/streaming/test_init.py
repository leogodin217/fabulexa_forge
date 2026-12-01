"""Tests for `exporters.streaming.init.generate_stream_init_config`.

One case per design-doc proposal-table row (docs/architecture/pending/
streaming-declared-streams.md § `init --mode streaming` inference contract):
- >= 1 records kind -> live `content: state-changes`, membership alternative
  fully commented.
- Each records kind -> one live stream, `properties` = payload-role
  `prop__` columns bare (ref_index__* and presentation_id never selected).
- A kind with no tracked property -> live under an advisory lifecycle-only
  comment.
- Name collision -- the membership `<K>_<p>` underscore ambiguity -- later
  entry commented, config parses.
- `keys:` proposal: uniform `record_index` active for every kind,
  `presentation_id` offered as a commented alternative only where
  registry-claimed.
- Each membership table -> one commented stream in the membership-events
  alternative, `fields` bare.
- No records kind -> `StreamInitNothingToStream`.
- An emit predating per-column temporal classes -> `TemporalClassUnavailableError`.
- `slice_only` columns are never proposed; one notice each.
- The `rebase`/`debezium`/`clock`/`kafka` blocks and the authoring fields
  (`rename`/`kind_label`/`kind_labels`/`where`/`only`/`ignore`/`identity`)
  are never proposed, named in a trailing comment.
- Round-trip: the emitted text parses into a `StreamConfig` and
  `iter_stream_events` runs clean, including the membership alternative
  uncommented wholesale.
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.sidecar_builder import (
    identity_column,
    prop_column,
    write_emit,
)

from exporters.source._source_fixtures import build_source_test_emit
from exporters.streaming._election_fixtures import (
    FULL_REGISTRY,
    build_election_emit,
)
from fabulexa_forge.config.loader import load_stream_config
from fabulexa_forge.errors import StreamInitNothingToStream
from fabulexa_forge.exporters.streaming.engine import iter_stream_events
from fabulexa_forge.exporters.streaming.init import generate_stream_init_config
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import TemporalClassUnavailableError

from ._helpers import _ddl, _membership_table_spec

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _generate(emit_dir: Path) -> str:
    """Generate the candidate config, discarding notices."""
    with open_emit(emit_dir) as emit:
        return generate_stream_init_config(emit, discard_notice_sink)


def _generate_recording_notices(emit_dir: Path) -> tuple[str, RecordingNoticeSink]:
    """Generate the candidate config, recording every notice."""
    sink = RecordingNoticeSink()
    with open_emit(emit_dir) as emit:
        content = generate_stream_init_config(emit, sink)
    return content, sink


def _assert_round_trip_streams_clean(
    emit_dir: Path, content: str, tmp_path: Path
) -> None:
    """Load the generated YAML and drain `iter_stream_events` -- must not raise."""
    cfg_path = tmp_path / "candidate.yaml"
    cfg_path.write_text(content, encoding="utf-8")
    config = load_stream_config(cfg_path)
    with open_emit(emit_dir) as emit:
        list(iter_stream_events(emit, config, None, notice_sink=discard_notice_sink))


def _uncomment_membership_alternative(content: str) -> str:
    """Turn the fully-commented membership-events block into a live config.

    Strips exactly one leading '#' (and one following space, when present)
    from every line starting at `# content: membership-events`, and pairs it
    with the original `keys:` block (unaffected by content type) -- the
    "uncomment wholesale" the design doc guarantees parses and streams clean.
    """
    marker = "# content: membership-events\n"
    alt_tail = content[content.index(marker) :]
    uncommented = "\n".join(
        line[2:] if line.startswith("# ") else line[1:]
        for line in alt_tail.splitlines()
    )
    keys_start = content.index("keys:")
    keys_end = content.index("\n# rebase:")
    keys_block = content[keys_start:keys_end]
    return f"{uncommented}\n\n{keys_block}"


def _table_spec(
    name: str,
    category: str,
    cols: list[dict[str, object]],
    rows: int,
    record_kind: str | None = None,
) -> dict[str, object]:
    """Build a records/fixed-category table spec dict for the sidecar."""
    spec: dict[str, object] = {
        "name": name,
        "category": category,
        "columns": cols,
        "rows": rows,
    }
    if record_kind is not None:
        spec["record_kind"] = record_kind
    return spec


_IDENTITY_PREFIX: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
]

#: A `history` table is only queried when a live stream selects a tracked
#: property (an 'u' event source) -- round-tripped fixtures with >= 1 tracked
#: property carry this (possibly empty) sidecar declaration so that read
#: succeeds; fixtures never round-tripped omit it.
_HISTORY_COLUMNS: list[dict[str, object]] = [
    {"name": "fork_path", "type": "VARCHAR"},
    {"name": "kind", "type": "VARCHAR"},
    {"name": "record_id", "type": "VARCHAR"},
    {"name": "property", "type": "VARCHAR"},
    {"name": "sim_time", "type": "BIGINT"},
    {"name": "value", "type": "VARCHAR"},
]


# ---------------------------------------------------------------------------
# >= 1 records kind -> live state-changes, membership alternative commented
# ---------------------------------------------------------------------------


def test_records_kind_proposes_live_state_changes_with_commented_alternative(
    tmp_path: Path,
) -> None:
    """>= 1 records kind -> `content: state-changes` live, the membership
    alternative fully commented below it."""
    build_source_test_emit(tmp_path)
    content = _generate(tmp_path)
    assert "content: state-changes\n" in content
    assert "\n# content: membership-events\n" in content
    assert "\n# streams:\n" in content


# ---------------------------------------------------------------------------
# Records kind -> one live stream, payload-role prop__ columns bare
# ---------------------------------------------------------------------------


def test_flat_kind_properties_are_bare_prop_columns_only(tmp_path: Path) -> None:
    """A kind's stream selects its payload-role `prop__` columns bare,
    never `ref_index__*` (identity-role)."""
    build_source_test_emit(tmp_path)
    content = _generate(tmp_path)
    assert (
        "    - name: order\n      kind: order\n      properties:\n"
        "        - location_id\n"
        "        - amount\n" in content
    )
    assert "ref_index" not in content


# ---------------------------------------------------------------------------


def test_lifecycle_only_flat_population_live_under_comment(tmp_path: Path) -> None:
    """A kind with no tracked property proposes live, headed by the
    lifecycle-only comment -- deleting it opts out."""
    build_source_test_emit(tmp_path)
    content = _generate(tmp_path)
    assert (
        "    # NOTE: this kind carries no tracked property; the feed is"
        " lifecycle-only (c/d events only) -- delete to opt out\n"
        "    - name: location\n"
        "      kind: location\n"
        "      properties:\n"
        "        - name\n"
        "        - region\n" in content
    )


# ---------------------------------------------------------------------------
# Name collisions
# ---------------------------------------------------------------------------

_PRODUCT_COLUMNS: list[dict[str, object]] = [
    *_IDENTITY_PREFIX,
    prop_column(
        "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
    ),
]

_AB_MEMBER_COLUMNS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "joined_sim_time", "type": "BIGINT"},
    {"name": "left_sim_time", "type": "BIGINT"},
    {"name": "elem__seat", "type": "VARCHAR"},
]

_A_MEMBER_COLUMNS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "joined_sim_time", "type": "BIGINT"},
    {"name": "left_sim_time", "type": "BIGINT"},
    {"name": "elem__desk", "type": "VARCHAR"},
]


def _build_membership_underscore_ambiguity_emit(tmp_path: Path) -> Path:
    """Kind `a_b` owns `membership__a_b__c` (auto-name `a_b_c`); kind `a`
    owns `membership__a__b_c` (auto-name `a_b_c` too) -- the underscore-
    ambiguous collision, declared in that order."""
    conn = duckdb.connect(str(tmp_path / "run.duckdb"))
    conn.execute(_ddl("records__a_b", _PRODUCT_COLUMNS))
    conn.execute(_ddl("membership__a_b__c", _AB_MEMBER_COLUMNS))
    conn.execute(_ddl("records__a", _PRODUCT_COLUMNS))
    conn.execute(_ddl("membership__a__b_c", _A_MEMBER_COLUMNS))
    conn.execute(_ddl("history", _HISTORY_COLUMNS))
    conn.execute(
        'INSERT INTO "records__a_b" VALUES (?, ?, ?, ?, NULL, ?, ?, ?)',
        ["trunk", "ab1", 10, True, 10, 0, "live"],
    )
    conn.execute(
        'INSERT INTO "membership__a_b__c" VALUES (?, ?, ?, NULL, ?)',
        ["trunk", "ab1", 10, "window"],
    )
    conn.execute(
        'INSERT INTO "records__a" VALUES (?, ?, ?, ?, NULL, ?, ?, ?)',
        ["trunk", "a1", 10, True, 10, 0, "live"],
    )
    conn.execute(
        'INSERT INTO "history" VALUES (?, ?, ?, ?, ?, ?)',
        ["trunk", "a_b", "ab1", "status", 10, "live"],
    )
    conn.execute(
        'INSERT INTO "history" VALUES (?, ?, ?, ?, ?, ?)',
        ["trunk", "a", "a1", "status", 10, "live"],
    )
    conn.execute(
        'INSERT INTO "membership__a__b_c" VALUES (?, ?, ?, NULL, ?)',
        ["trunk", "a1", 10, "corner"],
    )
    conn.close()
    write_emit(
        tmp_path,
        tables=[
            _table_spec("records__a_b", "records", _PRODUCT_COLUMNS, 1, "a_b"),
            _membership_table_spec(
                "membership__a_b__c", _AB_MEMBER_COLUMNS, 1, "a_b", "c"
            ),
            _table_spec("records__a", "records", _PRODUCT_COLUMNS, 1, "a"),
            _membership_table_spec(
                "membership__a__b_c", _A_MEMBER_COLUMNS, 1, "a", "b_c"
            ),
            _table_spec("history", "fixed", _HISTORY_COLUMNS, 2),
        ],
        branches=[{"fork_path": "trunk", "parent": None, "slice_at": 100}],
    )
    return tmp_path


def test_membership_underscore_ambiguity_collision(tmp_path: Path) -> None:
    """`a_b`.`c` and `a`.`b_c` both auto-name `a_b_c`: the later entry is
    excluded from the uncommentable alternative body and carried as a
    collision comment; the config still parses and streams clean."""
    _build_membership_underscore_ambiguity_emit(tmp_path)
    content = _generate(tmp_path)
    assert (
        "#   - name: a_b_c\n"
        "#     membership: {kind: a_b, property: c}\n"
        "#     fields:\n"
        "#       - seat\n" in content
    )
    assert (
        "#   # NOTE: name 'a_b_c' collides with an earlier proposal; excluded"
        " here -- rename before including it\n" in content
    )
    assert "membership: {kind: a, property: b_c}" not in content
    _assert_round_trip_streams_clean(tmp_path, content, tmp_path)


# ---------------------------------------------------------------------------
# `keys:` proposal — uniform record_index active, resolvability alternatives
# ---------------------------------------------------------------------------


def test_keys_registry_declared_proposes_presentation_id_alternative(
    tmp_path: Path,
) -> None:
    """Every kind proposes the uniform `record_index` active election; a
    registry-claimed kind additionally offers `presentation_id` as a
    commented alternative, an unclaimed one offers only `record_id`."""
    build_election_emit(tmp_path, presentation_keys=FULL_REGISTRY)
    content = _generate(tmp_path)
    assert "  # widget: presentation_id\n  widget: record_index\n" in content
    assert "# gadget: presentation_id" not in content
    assert "  gadget: record_index\n" in content
    assert "  # person: presentation_id\n  person: record_index\n" in content
    assert "  # pet: presentation_id\n  pet: record_index\n" in content


def test_keys_undeclared_registry_proposes_record_index(tmp_path: Path) -> None:
    """No `presentation_keys` block at all -> every kind proposes the
    `record_index` scalar, with only the record_id alternative commented."""
    build_election_emit(tmp_path, presentation_keys=None)
    content = _generate(tmp_path)
    assert "  # widget: record_id\n  widget: record_index\n" in content
    assert "  # person: record_id\n  person: record_index\n" in content
    assert "  # pet: record_id\n  pet: record_index\n" in content
    assert "presentation_id" not in content


# ---------------------------------------------------------------------------
# Membership tables -> one commented stream per table
# ---------------------------------------------------------------------------


def test_membership_table_proposes_commented_stream_with_bare_fields(
    tmp_path: Path,
) -> None:
    """Each `membership__<K>__<p>` table proposes one commented stream in the
    membership-events alternative: `name: <K>_<p>`, `membership: {kind,
    property}`, `fields` = every element-schema field, bare."""
    build_source_test_emit(tmp_path)
    content = _generate(tmp_path)
    assert (
        "#   - name: visit_team\n"
        "#     membership: {kind: visit, property: team}\n"
        "#     fields:\n"
        "#       - role_name\n"
        "#       - actor\n" in content
    )


# ---------------------------------------------------------------------------
# Refusals: no records kind, predating temporal classes
# ---------------------------------------------------------------------------


def _build_no_records_kind_emit(tmp_path: Path) -> Path:
    """An emit carrying no `records__<kind>` table at all -- only a `fixed`
    table."""
    conn = duckdb.connect(str(tmp_path / "run.duckdb"))
    conn.execute(_ddl("history", _HISTORY_COLUMNS))
    conn.close()
    write_emit(
        tmp_path,
        tables=[_table_spec("history", "fixed", _HISTORY_COLUMNS, 0)],
        branches=[{"fork_path": "trunk", "parent": None, "slice_at": 100}],
    )
    return tmp_path


def test_no_records_kind_raises_nothing_to_stream(tmp_path: Path) -> None:
    """No records kind -> `StreamInitNothingToStream`; a recordless emit has
    nothing to stream."""
    _build_no_records_kind_emit(tmp_path)
    with pytest.raises(StreamInitNothingToStream):
        _generate(tmp_path)


_LEGACY_COLUMNS: list[dict[str, object]] = [
    *_IDENTITY_PREFIX,
    {"name": "prop__name", "type": "VARCHAR"},
]


def _build_temporal_class_unavailable_emit(tmp_path: Path) -> Path:
    """A kind whose sole `prop__` column carries neither
    `history_tracked` nor `temporal_class` -- an emit predating the flags."""
    conn = duckdb.connect(str(tmp_path / "run.duckdb"))
    conn.execute(_ddl("records__legacy", _LEGACY_COLUMNS))
    conn.execute(
        'INSERT INTO "records__legacy" VALUES (?, ?, ?, ?, NULL, ?, ?, ?)',
        ["trunk", "l1", 10, True, 10, 0, "Widget"],
    )
    conn.close()
    write_emit(
        tmp_path,
        tables=[
            _table_spec("records__legacy", "records", _LEGACY_COLUMNS, 1, "legacy")
        ],
        branches=[{"fork_path": "trunk", "parent": None, "slice_at": 100}],
    )
    return tmp_path


def test_emit_predating_temporal_classes_raises(tmp_path: Path) -> None:
    """An emit predating per-column temporal classes ->
    `TemporalClassUnavailableError` propagates from the reader."""
    _build_temporal_class_unavailable_emit(tmp_path)
    with pytest.raises(TemporalClassUnavailableError):
        _generate(tmp_path)


# ---------------------------------------------------------------------------
# slice_only columns
# ---------------------------------------------------------------------------

_SENSOR2_COLUMNS: list[dict[str, object]] = [
    *_IDENTITY_PREFIX,
    prop_column(
        "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
    ),
    prop_column(
        "prop__zone_note", "VARCHAR", history_tracked=False, temporal_class="slice_only"
    ),
]


def _build_slice_only_notice_emit(tmp_path: Path) -> Path:
    """A kind carrying one tracked property and one `slice_only`
    property."""
    conn = duckdb.connect(str(tmp_path / "run.duckdb"))
    conn.execute(_ddl("records__sensor2", _SENSOR2_COLUMNS))
    conn.execute(
        'INSERT INTO "records__sensor2" VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?)',
        ["trunk", "s1", 10, True, 10, 0, "online", "north"],
    )
    conn.close()
    write_emit(
        tmp_path,
        tables=[
            _table_spec("records__sensor2", "records", _SENSOR2_COLUMNS, 1, "sensor2")
        ],
        branches=[{"fork_path": "trunk", "parent": None, "slice_at": 100}],
    )
    return tmp_path


def test_slice_only_column_never_proposed_one_notice(tmp_path: Path) -> None:
    """A `slice_only` column is never proposed; exactly one
    'slice-only-column-omitted' notice fires for it."""
    _build_slice_only_notice_emit(tmp_path)
    content, sink = _generate_recording_notices(tmp_path)
    assert "zone_note" not in content
    assert "properties:\n        - status\n" in content
    slice_only_notices = [
        n for n in sink.notices if n.code == "slice-only-column-omitted"
    ]
    assert len(slice_only_notices) == 1
    assert "prop__zone_note" in slice_only_notices[0].message
    assert "sensor2" in slice_only_notices[0].message


# ---------------------------------------------------------------------------
# rebase / debezium / clock / kafka -- never proposed
# ---------------------------------------------------------------------------


def test_delivery_blocks_never_proposed_trailing_comment(tmp_path: Path) -> None:
    """`rebase`/`debezium`/`clock`/`kafka` are never proposed; one trailing
    comment names them."""
    build_source_test_emit(tmp_path)
    content = _generate(tmp_path)
    assert "rebase:\n" not in content
    assert "debezium:\n" not in content
    assert "clock:\n" not in content
    assert "kafka:\n" not in content
    assert (
        "# rebase: / debezium: / clock: / kafka: -- never proposed; delivery and"
        " environment\n"
        "# knobs, not emit-derived. Add them yourself, e.g. debezium:"
        " {table_identity: source_table, ...}\n" in content
    )


def test_authoring_fields_never_proposed_trailing_comment(tmp_path: Path) -> None:
    """`rename`/`kind_label`/`kind_labels`/`where`/`only`/`ignore`/`identity`
    are never proposed -- `init` proposes no
    `identity` block, joining streaming's never-proposed list; the trailing
    comment names them alongside the delivery blocks, and the proposal is
    otherwise unchanged and parse-clean."""
    build_source_test_emit(tmp_path)
    content = _generate(tmp_path)
    live_lines = [
        line for line in content.splitlines() if not line.strip().startswith("#")
    ]
    for field in (
        "rename:",
        "kind_label:",
        "kind_labels:",
        "where:",
        "only:",
        "ignore:",
        "identity:",
    ):
        assert not any(line.strip().startswith(field) for line in live_lines)
    assert (
        "# rename: / kind_label: / kind_labels: / where: / only: / ignore: /"
        " identity: --\n"
        "# never proposed either; each is author intent with no sidecar-derived"
        " value (proposing one would be invention). Add them yourself.\n" in content
    )
    _assert_round_trip_streams_clean(tmp_path, content, tmp_path)


# ---------------------------------------------------------------------------
# `init` documentation annotations
# ---------------------------------------------------------------------------

#: A documented `location` kind (a tracked, documented `name`; an
#: untracked, documented-with-unit `capacity`; an undocumented `notes`) plus
#: a documented `vehicle` kind (a documented `label`) that owns a
#: `passengers` membership table with a documented reference field
#: (`rider`) and an undocumented plain field (`seat`).
_DOC_LOCATION_COLUMNS: list[dict[str, object]] = [
    *_IDENTITY_PREFIX,
    prop_column(
        "prop__name",
        "VARCHAR",
        history_tracked=True,
        temporal_class="tracked",
        description="Human-readable location name.",
    ),
    prop_column(
        "prop__capacity",
        "BIGINT",
        history_tracked=False,
        temporal_class="constant",
        description="Maximum occupancy.",
        unit="people",
    ),
    prop_column(
        "prop__notes", "VARCHAR", history_tracked=False, temporal_class="constant"
    ),
]

_DOC_VEHICLE_COLUMNS: list[dict[str, object]] = [
    *_IDENTITY_PREFIX,
    prop_column(
        "prop__label",
        "VARCHAR",
        history_tracked=False,
        temporal_class="constant",
        description="Vehicle's fleet label.",
    ),
]

_DOC_PASSENGERS_COLUMNS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "joined_sim_time", "type": "BIGINT"},
    {"name": "left_sim_time", "type": "BIGINT"},
    {"name": "elem__seat", "type": "VARCHAR"},
    {
        "name": "member__rider__kind",
        "type": "VARCHAR",
        "description": "Kind of the passenger riding this vehicle.",
    },
    {"name": "member__rider__id", "type": "VARCHAR"},
]


def _build_documented_streaming_emit(
    tmp_path: Path, *, scenario_description: str | None
) -> Path:
    """A documented `location` kind plus a documented `vehicle` kind owning
    a `passengers` membership table."""
    conn = duckdb.connect(str(tmp_path / "run.duckdb"))
    conn.execute(_ddl("records__location", _DOC_LOCATION_COLUMNS))
    conn.execute(_ddl("records__vehicle", _DOC_VEHICLE_COLUMNS))
    conn.execute(_ddl("membership__vehicle__passengers", _DOC_PASSENGERS_COLUMNS))
    conn.execute(_ddl("history", _HISTORY_COLUMNS))
    conn.execute(
        'INSERT INTO "records__location" VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?, ?)',
        ["trunk", "loc1", 10, True, 10, 0, "Central Depot", 40, None],
    )
    conn.execute(
        'INSERT INTO "records__vehicle" VALUES (?, ?, ?, ?, NULL, ?, ?, ?)',
        ["trunk", "veh1", 10, True, 10, 0, "Shuttle-1"],
    )
    conn.execute(
        'INSERT INTO "membership__vehicle__passengers" VALUES (?, ?, ?, NULL, ?, ?, ?)',
        ["trunk", "veh1", 5, "1A", "location", "loc1"],
    )
    conn.execute(
        'INSERT INTO "history" VALUES (?, ?, ?, ?, ?, ?)',
        ["trunk", "location", "loc1", "name", 10, "Central Depot"],
    )
    conn.close()
    location_table = _table_spec(
        "records__location", "records", _DOC_LOCATION_COLUMNS, 1, "location"
    )
    location_table["description"] = "Physical locations recorded during the run."
    vehicle_table = _table_spec(
        "records__vehicle", "records", _DOC_VEHICLE_COLUMNS, 1, "vehicle"
    )
    vehicle_table["description"] = "Vehicles operating in the fleet."
    passengers_table = _membership_table_spec(
        "membership__vehicle__passengers",
        _DOC_PASSENGERS_COLUMNS,
        1,
        "vehicle",
        "passengers",
    )
    passengers_table["description"] = "Passengers riding each vehicle."
    extra: dict[str, object] = {}
    if scenario_description is not None:
        extra["scenario_description"] = scenario_description
    write_emit(
        tmp_path,
        tables=[
            location_table,
            vehicle_table,
            passengers_table,
            _table_spec("history", "fixed", _HISTORY_COLUMNS, 1),
        ],
        branches=[{"fork_path": "trunk", "parent": None, "slice_at": 100}],
        extra=extra,
    )
    return tmp_path


def test_scenario_comment_present_when_declared(tmp_path: Path) -> None:
    """A declared `scenario_description` renders as a `# Scenario:` block."""
    _build_documented_streaming_emit(
        tmp_path, scenario_description="A city fleet simulation."
    )
    content = _generate(tmp_path)
    assert "# Scenario:\n#   A city fleet simulation.\n" in content


def test_scenario_comment_absent_when_not_declared(tmp_path: Path) -> None:
    """No `scenario_description` -> no `# Scenario:` block anywhere."""
    _build_documented_streaming_emit(tmp_path, scenario_description=None)
    content = _generate(tmp_path)
    assert "# Scenario:" not in content


def test_table_description_annotates_stream_stub(tmp_path: Path) -> None:
    """Each stream's source table's description comments its stub."""
    _build_documented_streaming_emit(tmp_path, scenario_description=None)
    content = _generate(tmp_path)
    assert "    # Physical locations recorded during the run.\n" in content
    assert "    # Vehicles operating in the fleet.\n" in content


def test_property_entries_carry_description_and_unit(tmp_path: Path) -> None:
    """Block-style `properties:` entries carry description (+ unit);
    undocumented properties carry no comment."""
    _build_documented_streaming_emit(tmp_path, scenario_description=None)
    content = _generate(tmp_path)
    assert (
        "      properties:\n"
        "        - name  # Human-readable location name.\n"
        "        - capacity  # Maximum occupancy. (people)\n"
        "        - notes\n" in content
    )
    assert "        - label  # Vehicle's fleet label.\n" in content


def test_membership_alternative_annotates_reference_field(tmp_path: Path) -> None:
    """The membership alternative's reference field reads its
    `member__<f>__kind` documentation; the undocumented plain field
    carries no comment."""
    _build_documented_streaming_emit(tmp_path, scenario_description=None)
    content = _generate(tmp_path)
    assert "#   # Passengers riding each vehicle.\n" in content
    assert (
        "#       - seat\n"
        "#       - rider  # Kind of the passenger riding this vehicle.\n" in content
    )


def test_documented_proposal_streams_clean(tmp_path: Path) -> None:
    """The annotated candidate config still parses and streams clean."""
    _build_documented_streaming_emit(
        tmp_path, scenario_description="A city fleet simulation."
    )
    content = _generate(tmp_path)
    _assert_round_trip_streams_clean(tmp_path, content, tmp_path)


# ---------------------------------------------------------------------------
# Round-trip
# ---------------------------------------------------------------------------


def test_round_trip_parses_and_streams_clean(tmp_path: Path) -> None:
    """The full candidate -- every records kind, lifecycle-only, and
    a membership table -- loads and streams clean."""
    build_source_test_emit(tmp_path)
    content = _generate(tmp_path)
    _assert_round_trip_streams_clean(tmp_path, content, tmp_path)


def test_membership_alternative_uncommented_wholesale_streams_clean(
    tmp_path: Path,
) -> None:
    """Uncommenting the membership-events alternative block wholesale yields
    a config that parses and streams clean."""
    build_election_emit(tmp_path, presentation_keys=None)
    content = _generate(tmp_path)
    uncommented = _uncomment_membership_alternative(content)
    assert "content: membership-events" in uncommented
    _assert_round_trip_streams_clean(tmp_path, uncommented, tmp_path)
