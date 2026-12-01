"""Tests for `fabulexa-forge init` CLI verb (roles from the `types` registry).

Covers:
- Dimension kind, no history_tracked -> role: dim, scd: type1 stub
- Dimension kind with >= 1 history_tracked column -> scd: type2 + tracked cols
- Fact kind -> role: fact + FK-candidate comment
- Kind owning a membership__<kind>__<property> table -> membership-FK comments
- Generated YAML loads cleanly via load_export_config
- No exclude block proposed; no "likely-internal"/topology comments
- Output deterministic across two runs of the same emit
- slice_only column: omitted from the SCD-2 stub's column list, one
  'slice-only-column-omitted' notice on stderr per skip, the kind itself still
  proposed (the skip is column-level)
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest
from _support.notices import discard_notice_sink
from _support.sidecar_builder import (
    identity_column,
    key_space,
    partition_key,
    prop_column,
)
from _support.sidecar_builder import write_emit as _write_emit_sidecar

from exporters._emit_fixtures import _create_ddl, _table_spec
from exporters.source._source_fixtures import build_source_test_emit
from fabulexa_forge.cli import cmd_init, main

# ---------------------------------------------------------------------------
# Shared column definitions
# ---------------------------------------------------------------------------

_LOCATION_COLUMNS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
    {"name": "prop__name", "type": "VARCHAR", "history_tracked": False},
]

_SENSOR_COLUMNS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
    prop_column(
        "prop__label", "VARCHAR", history_tracked=False, temporal_class="constant"
    ),
    prop_column(
        "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
    ),
]

#: Same shape as `_SENSOR_COLUMNS` plus one `slice_only` payload
#: column, for the init skip + notice tests.
_SENSOR_COLUMNS_WITH_SLICE_ONLY: list[dict[str, object]] = [
    *_SENSOR_COLUMNS,
    prop_column(
        "prop__region", "VARCHAR", history_tracked=False, temporal_class="slice_only"
    ),
]

_EVENT_COLUMNS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
    {"name": "prop__location_id", "type": "VARCHAR", "references": "location"},
    identity_column("ref_index__location_id", "BIGINT"),
]


_MEMBERSHIP_COLUMNS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "joined_sim_time", "type": "BIGINT"},
    {"name": "left_sim_time", "type": "BIGINT"},
    {"name": "elem__role_name", "type": "VARCHAR"},
    {"name": "member__entity__kind", "type": "VARCHAR"},
    {"name": "member__entity__id", "type": "VARCHAR"},
]


# ---------------------------------------------------------------------------
# Emit builder helpers
# ---------------------------------------------------------------------------


_SIDECAR_TOP_LEVEL_KEYS = frozenset({"base_format_version", "branches", "tables"})


def _write_sidecar(tmp_path: Path, sidecar: dict[str, object]) -> None:
    """Write the sidecar JSON file to tmp_path via the canonical sidecar writer."""
    extra = {
        key: value
        for key, value in sidecar.items()
        if key not in _SIDECAR_TOP_LEVEL_KEYS
    }
    _write_emit_sidecar(
        tmp_path,
        tables=sidecar["tables"],  # type: ignore[arg-type]
        branches=sidecar.get("branches"),  # type: ignore[arg-type]
        extra=extra or None,
    )


def _type_entry(
    kind: str, role: str, tables: list[dict[str, object]]
) -> dict[str, object]:
    """One `types` registry entry for `kind`: its declared role, no lifecycles,
    origins or capacity, and one collection per membership table it owns."""
    return {
        "key": kind,
        "role": role,
        "lifecycles": [],
        "collections": [
            table["property"]
            for table in tables
            if table["category"] == "membership" and table.get("record_kind") == kind
        ],
        "origins": {},
        "capacity": None,
    }


def _base_sidecar(
    tables: list[dict[str, object]],
    roles: dict[str, str],
    presentation_keys: dict[str, object] | None = None,
    row_census: dict[str, object] | None = None,
    scenario_description: str | None = None,
    scenario_name: str | None = None,
) -> dict[str, object]:
    """Build a minimal sidecar dict whose `types` registry declares each kind
    in `roles` with its role; `lifecycles` and `engine_kinds` are empty."""
    result: dict[str, object] = {
        "branches": [{"fork_path": "trunk", "parent": None, "slice_at": 200}],
        "tables": tables,
        "types": {
            kind: _type_entry(kind, role, tables) for kind, role in roles.items()
        },
        "lifecycles": {},
        "engine_kinds": {},
    }
    if presentation_keys is not None:
        result["presentation_keys"] = presentation_keys
    if row_census is not None:
        result["row_census"] = row_census
    if scenario_description is not None:
        result["scenario_description"] = scenario_description
    if scenario_name is not None:
        result["scenario_name"] = scenario_name
    return result


def build_bare_dim_emit(tmp_path: Path) -> Path:
    """Build an emit with a dimension kind, no history_tracked."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    db_path = tmp_path / "run.duckdb"
    conn = duckdb.connect(str(db_path))
    conn.execute(_create_ddl("records__location", _LOCATION_COLUMNS))
    conn.execute(
        'INSERT INTO "records__location" VALUES (?, ?, ?, ?, NULL, ?, ?, ?)',
        ["trunk", "loc1", 10, True, 10, 0, "Depot"],
    )
    conn.close()
    _write_sidecar(
        tmp_path,
        _base_sidecar(
            tables=[
                _table_spec(
                    "records__location",
                    "records",
                    _LOCATION_COLUMNS,
                    1,
                    record_kind="location",
                ),
            ],
            roles={"location": "dimension"},
        ),
    )
    return tmp_path


def build_bare_dim_scd2_emit(
    tmp_path: Path,
    columns: list[dict[str, object]] | None = None,
    extra_row_values: list[object] | None = None,
    row_census: dict[str, object] | None = None,
) -> Path:
    """Build an emit with a dimension kind with history_tracked.

    `columns` overrides `_SENSOR_COLUMNS` (e.g. to add a slice_only
    payload column); `extra_row_values` supplies the row value(s) for any
    columns appended past the base eight; `row_census` adds the optional census
    block, absent by default so the no-census path stays the default fixture.
    """
    sensor_columns = columns if columns is not None else _SENSOR_COLUMNS
    tmp_path.mkdir(parents=True, exist_ok=True)
    db_path = tmp_path / "run.duckdb"
    conn = duckdb.connect(str(db_path))
    conn.execute(_create_ddl("records__sensor", sensor_columns))
    row_values: list[object] = [
        "trunk",
        "s1",
        0,
        True,
        None,
        10,
        0,
        "SensorA",
        "online",
    ]
    if extra_row_values:
        row_values += extra_row_values
    placeholders = ", ".join(["?"] * len(row_values))
    conn.execute(f'INSERT INTO "records__sensor" VALUES ({placeholders})', row_values)
    conn.close()
    _write_sidecar(
        tmp_path,
        _base_sidecar(
            tables=[
                _table_spec(
                    "records__sensor",
                    "records",
                    sensor_columns,
                    1,
                    record_kind="sensor",
                ),
            ],
            roles={"sensor": "dimension"},
            row_census=row_census,
        ),
    )
    return tmp_path


def build_bare_dim_scd2_with_slice_only_column_emit(tmp_path: Path) -> Path:
    """Build a SCD-2 dim kind with one slice_only column."""
    return build_bare_dim_scd2_emit(
        tmp_path, columns=_SENSOR_COLUMNS_WITH_SLICE_ONLY, extra_row_values=["north"]
    )


def build_bare_fact_no_discriminator_emit(tmp_path: Path) -> Path:
    """Build an emit with a fact kind."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    db_path = tmp_path / "run.duckdb"
    conn = duckdb.connect(str(db_path))
    conn.execute(_create_ddl("records__location", _LOCATION_COLUMNS))
    conn.execute(_create_ddl("records__event", _EVENT_COLUMNS))
    conn.execute(
        'INSERT INTO "records__location" VALUES (?, ?, ?, ?, NULL, ?, ?, ?)',
        ["trunk", "loc1", 10, True, 10, 0, "Depot"],
    )
    conn.execute(
        'INSERT INTO "records__event" VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?)',
        ["trunk", "ev1", 10, True, 10, 0, "loc1", 0],
    )
    conn.close()
    _write_sidecar(
        tmp_path,
        _base_sidecar(
            tables=[
                _table_spec(
                    "records__location",
                    "records",
                    _LOCATION_COLUMNS,
                    1,
                    record_kind="location",
                ),
                _table_spec(
                    "records__event",
                    "records",
                    _EVENT_COLUMNS,
                    1,
                    record_kind="event",
                ),
            ],
            roles={"event": "fact", "location": "dimension"},
        ),
    )
    return tmp_path


def build_membership_emit(tmp_path: Path) -> Path:
    """Build an emit with a kind that owns a membership table."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    db_path = tmp_path / "run.duckdb"
    conn = duckdb.connect(str(db_path))
    conn.execute(_create_ddl("records__location", _LOCATION_COLUMNS))
    conn.execute(_create_ddl("membership__location__zones", _MEMBERSHIP_COLUMNS))
    conn.execute(
        'INSERT INTO "records__location" VALUES (?, ?, ?, ?, NULL, ?, ?, ?)',
        ["trunk", "loc1", 10, True, 10, 0, "Depot"],
    )
    conn.execute(
        'INSERT INTO "membership__location__zones" VALUES (?, ?, ?, NULL, ?, ?, ?)',
        ["trunk", "loc1", 5, "loader", "zone", "z001"],
    )
    conn.close()
    _write_sidecar(
        tmp_path,
        _base_sidecar(
            tables=[
                _table_spec(
                    "records__location",
                    "records",
                    _LOCATION_COLUMNS,
                    1,
                    record_kind="location",
                ),
                _table_spec(
                    "membership__location__zones",
                    "membership",
                    _MEMBERSHIP_COLUMNS,
                    1,
                    record_kind="location",
                    property_name="zones",
                ),
            ],
            roles={"location": "dimension"},
        ),
    )
    return tmp_path


# ---------------------------------------------------------------------------
# Tests: basic dispatch
# ---------------------------------------------------------------------------


def test_cmd_init_writes_to_file(tmp_path: Path) -> None:
    """cmd_init writes a candidate config to out_path and returns 0."""
    emit_dir = build_bare_dim_emit(tmp_path / "emit")
    out_path = tmp_path / "candidate.yaml"

    exit_code = cmd_init(emit_dir, out_path, "dimensional")
    assert exit_code == 0
    assert out_path.exists()
    content = out_path.read_text(encoding="utf-8")
    assert "mode: dimensional" in content
    assert "dim_location" in content


def test_cmd_init_writes_to_stdout(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """cmd_init writes to stdout when out_path is None and returns 0."""
    emit_dir = build_bare_dim_emit(tmp_path / "emit")

    exit_code = cmd_init(emit_dir, None, "dimensional")
    captured = capsys.readouterr()
    assert exit_code == 0
    assert len(captured.out) > 0
    assert "dimensional" in captured.out


def test_main_init_dispatches(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """main(['init', emit_dir, out_path]) dispatches to cmd_init correctly."""
    emit_dir = build_bare_dim_emit(tmp_path / "emit")
    out_path = tmp_path / "candidate.yaml"

    exit_code = main(["init", str(emit_dir), str(out_path)])
    assert exit_code == 0
    assert out_path.exists()


def test_main_init_stdout(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """main(['init', emit_dir]) with no out_path writes to stdout."""
    emit_dir = build_bare_dim_emit(tmp_path / "emit")

    exit_code = main(["init", str(emit_dir)])
    captured = capsys.readouterr()
    assert exit_code == 0
    assert "mode: dimensional" in captured.out
    assert "dim_location" in captured.out


# ---------------------------------------------------------------------------
# Tests: dimension kind, no history_tracked -> scd: type1
# ---------------------------------------------------------------------------


def test_bare_dim_no_history_tracked_proposes_type1(tmp_path: Path) -> None:
    """Dimension kind, no history_tracked -> one role: dim, scd: type1 stub."""
    emit_dir = build_bare_dim_emit(tmp_path / "emit")
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    content = out_path.read_text(encoding="utf-8")
    assert "dim_location" in content
    assert "role: dim" in content
    assert "scd: type1" in content


# ---------------------------------------------------------------------------
# Tests: dimension kind with history_tracked -> scd: type2
# ---------------------------------------------------------------------------


def test_bare_dim_with_history_tracked_proposes_type2(tmp_path: Path) -> None:
    """Dim kind with >= 1 history_tracked -> role: dim, scd: type2."""
    emit_dir = build_bare_dim_scd2_emit(tmp_path / "emit")
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    content = out_path.read_text(encoding="utf-8")
    assert "dim_sensor" in content
    assert "role: dim" in content
    assert "scd: type2" in content
    # tracked column appears with marker
    assert "{name: status, from: prop__status}  # tracked -> per-version" in content
    # untracked column appears without marker
    assert "{name: label, from: prop__label}" in content
    assert "{name: label, from: prop__label}  # tracked -> per-version" not in content
    # scd_window columns present
    assert "valid_from" in content
    assert "valid_to" in content
    # role-scoped: identity/lifecycle columns are never proposed
    assert "created_sim_time" not in content
    assert "last_mutation_sim_time" not in content
    assert "from: active" not in content
    assert "from: deactivated_at" not in content


# ---------------------------------------------------------------------------
# Tests: versions-per-record evidence beside each SCD-2 column proposal
# ---------------------------------------------------------------------------


def test_scd2_column_carries_versions_per_record_from_census(tmp_path: Path) -> None:
    """A census-carrying emit states the ratio, so a timeline outs itself as one.

    412 rows over 4 records is 103.0 versions per record — the signal that the
    column is operational state rather than a slowly-changing attribute.
    """
    census: dict[str, object] = {
        "trunk": {
            "table_rows": {"records__sensor": 4},
            "history_series": {"sensor": {"status": {"rows": 412, "records": 4}}},
            "sub_type_rows": {},
        }
    }
    emit_dir = build_bare_dim_scd2_emit(tmp_path / "emit", row_census=census)
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    content = out_path.read_text(encoding="utf-8")
    assert (
        "{name: status, from: prop__status}"
        "  # tracked -> per-version; 103.0 versions/record" in content
    )


def test_scd2_column_says_unknown_when_emit_carries_no_census(tmp_path: Path) -> None:
    """Without a census the proposal says so, never stays silent.

    Silence would read as 'measured, and fine' on exactly the emits where nothing
    was measured — the trap the evidence comment exists to remove.
    """
    emit_dir = build_bare_dim_scd2_emit(tmp_path / "emit")
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    content = out_path.read_text(encoding="utf-8")
    assert (
        "{name: status, from: prop__status}"
        "  # tracked -> per-version; versions/record unknown (no row_census in this emit)"
        in content
    )


def test_scd2_column_says_unknown_when_series_absent_from_census(
    tmp_path: Path,
) -> None:
    """A census that enumerates no rows for the series reports unknown, not 0.0."""
    census: dict[str, object] = {
        "trunk": {
            "table_rows": {"records__sensor": 4},
            "history_series": {},
            "sub_type_rows": {},
        }
    }
    emit_dir = build_bare_dim_scd2_emit(tmp_path / "emit", row_census=census)
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    content = out_path.read_text(encoding="utf-8")
    assert "versions/record unknown (no rows in this series)" in content


# ---------------------------------------------------------------------------
# Tests: slice_only column skipped from SCD-2 stub, with notice
# ---------------------------------------------------------------------------


def test_slice_only_column_omitted_from_scd2_columns(tmp_path: Path) -> None:
    """A slice_only column is absent from the SCD-2 stub's columns."""
    emit_dir = build_bare_dim_scd2_with_slice_only_column_emit(tmp_path / "emit")
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    content = out_path.read_text(encoding="utf-8")
    assert "{name: region, from: prop__region}" not in content
    # Its unaffected sibling columns still appear
    assert "{name: label, from: prop__label}" in content
    assert "{name: status, from: prop__status}  # tracked -> per-version" in content


def test_slice_only_skip_does_not_suppress_the_kind(tmp_path: Path) -> None:
    """The kind is still proposed (as dim/type2) — the skip is column-level."""
    emit_dir = build_bare_dim_scd2_with_slice_only_column_emit(tmp_path / "emit")
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    content = out_path.read_text(encoding="utf-8")
    assert "dim_sensor" in content
    assert "role: dim" in content
    assert "scd: type2" in content


def test_slice_only_skip_emits_stderr_notice(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """One 'slice-only-column-omitted' notice per skip is written to stderr,
    naming the kind and column, via cmd_init's render_notice_stderr sink."""
    emit_dir = build_bare_dim_scd2_with_slice_only_column_emit(tmp_path / "emit")
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    captured = capsys.readouterr()
    assert "notice:" in captured.err
    assert "kind 'sensor'" in captured.err
    assert "column 'prop__region'" in captured.err
    assert "temporal_class: slice_only" in captured.err
    assert "omitted from the SCD-2 stub's column proposal" in captured.err


def test_slice_only_skip_notice_via_main(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """main(['init', ...]) surfaces the same skip notice on stderr."""
    emit_dir = build_bare_dim_scd2_with_slice_only_column_emit(tmp_path / "emit")
    out_path = tmp_path / "candidate.yaml"
    exit_code = main(["init", str(emit_dir), str(out_path)])
    captured = capsys.readouterr()
    assert exit_code == 0
    assert "notice:" in captured.err
    assert "column 'prop__region'" in captured.err


# ---------------------------------------------------------------------------
# Tests: fact kind -> single fact stub
# ---------------------------------------------------------------------------


def test_bare_fact_no_discriminator_proposes_single_stub(tmp_path: Path) -> None:
    """Fact kind -> one role: fact stub."""
    emit_dir = build_bare_fact_no_discriminator_emit(tmp_path / "emit")
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    content = out_path.read_text(encoding="utf-8")
    assert "fact_event" in content
    assert "role: fact" in content


def test_bare_fact_no_discriminator_has_fk_candidate_comment(tmp_path: Path) -> None:
    """Fact kind includes FK-candidate comment per reference column."""
    emit_dir = build_bare_fact_no_discriminator_emit(tmp_path / "emit")
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    content = out_path.read_text(encoding="utf-8")
    # event has prop__location_id referencing location -> FK candidate comment
    assert "FK candidate" in content
    assert "location" in content


# ---------------------------------------------------------------------------
# `init` documentation annotations (documentation-channel Phase 6)
# ---------------------------------------------------------------------------

#: A dim kind ('equipment') carrying a documented table description, a
#: documented tracked column (triggers the SCD-2 stub, so every payload column
#: is proposed) and a documented untracked column.
_DOCUMENTED_EQUIPMENT_COLUMNS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
    prop_column(
        "prop__label",
        "VARCHAR",
        history_tracked=False,
        temporal_class="constant",
        description="Equipment's asset tag.",
    ),
    prop_column(
        "prop__status",
        "VARCHAR",
        history_tracked=True,
        temporal_class="tracked",
        description="Current operating state.",
    ),
]


def build_documented_dim_emit(
    tmp_path: Path,
    *,
    scenario_description: str | None,
    scenario_name: str | None = None,
) -> Path:
    """A documented dim kind ('equipment')."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    db_path = tmp_path / "run.duckdb"
    conn = duckdb.connect(str(db_path))
    conn.execute(_create_ddl("records__equipment", _DOCUMENTED_EQUIPMENT_COLUMNS))
    conn.execute(
        'INSERT INTO "records__equipment" VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?)',
        ["trunk", "e1", 10, True, 10, 0, "Forklift 1", "idle"],
    )
    conn.execute(
        'INSERT INTO "records__equipment" VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?)',
        ["trunk", "e2", 10, True, 10, 1, "Scanner 1", "active"],
    )
    conn.close()
    equipment_table = _table_spec(
        "records__equipment",
        "records",
        _DOCUMENTED_EQUIPMENT_COLUMNS,
        2,
        record_kind="equipment",
    )
    equipment_table["description"] = "Warehouse handling equipment."
    _write_sidecar(
        tmp_path,
        _base_sidecar(
            tables=[equipment_table],
            roles={"equipment": "dimension"},
            scenario_description=scenario_description,
            scenario_name=scenario_name,
        ),
    )
    return tmp_path


def test_scenario_comment_present_when_declared(tmp_path: Path) -> None:
    """A declared `scenario_description` renders as a `# Scenario:` block."""
    emit_dir = build_documented_dim_emit(
        tmp_path / "emit", scenario_description="A warehouse equipment scenario."
    )
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    content = out_path.read_text(encoding="utf-8")
    assert "# Scenario:\n#   A warehouse equipment scenario.\n" in content


def test_scenario_comment_carries_name_on_heading_line(tmp_path: Path) -> None:
    """A declared `scenario_name` rides the `# Scenario:` heading line, the
    description indented beneath it."""
    emit_dir = build_documented_dim_emit(
        tmp_path / "emit",
        scenario_description="A warehouse equipment scenario.",
        scenario_name="Warehouse Equipment",
    )
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    content = out_path.read_text(encoding="utf-8")
    assert (
        "# Scenario: Warehouse Equipment\n#   A warehouse equipment scenario.\n"
        in content
    )


def test_scenario_comment_name_only(tmp_path: Path) -> None:
    """A `scenario_name` with no description still renders the heading line."""
    emit_dir = build_documented_dim_emit(
        tmp_path / "emit",
        scenario_description=None,
        scenario_name="Warehouse Equipment",
    )
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    content = out_path.read_text(encoding="utf-8")
    after_heading = content.split("# Scenario: Warehouse Equipment\n", 1)[1]
    assert not after_heading.startswith("#   ")


def test_scenario_comment_absent_when_not_declared(tmp_path: Path) -> None:
    """No `scenario_description` and no `scenario_name` -> no `# Scenario:`
    block anywhere."""
    emit_dir = build_documented_dim_emit(tmp_path / "emit", scenario_description=None)
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    content = out_path.read_text(encoding="utf-8")
    assert "# Scenario:" not in content


def test_documented_columns_carry_description_comment(tmp_path: Path) -> None:
    """A documented tracked/untracked column's proposal entry carries its
    sidecar description as a trailing comment."""
    emit_dir = build_documented_dim_emit(tmp_path / "emit", scenario_description=None)
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    content = out_path.read_text(encoding="utf-8")
    assert "{name: label, from: prop__label}  # Equipment's asset tag." in content
    assert (
        "{name: status, from: prop__status}  # tracked -> per-version;"
        " versions/record unknown (no row_census in this emit);"
        " Current operating state." in content
    )


def test_documented_proposal_passes_its_own_gates(tmp_path: Path) -> None:
    """The annotated candidate config still loads and plans clean."""
    emit_dir = build_documented_dim_emit(
        tmp_path / "emit", scenario_description="A warehouse equipment scenario."
    )
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    _assert_proposal_passes_its_own_gates(out_path, emit_dir)


# ---------------------------------------------------------------------------
# Tests: membership FK candidate comments
# ---------------------------------------------------------------------------


def test_membership_kind_appends_fk_comments(tmp_path: Path) -> None:
    """Kind owning a membership__<kind>__<property> table gets FK candidate comments."""
    emit_dir = build_membership_emit(tmp_path / "emit")
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    content = out_path.read_text(encoding="utf-8")
    # Membership FK candidate comment appears
    assert "Membership FK" in content
    assert "role_name" in content


# ---------------------------------------------------------------------------
# Tests: no exclude block, no topology/likely-internal comments
# ---------------------------------------------------------------------------


def test_no_exclude_block_proposed(tmp_path: Path) -> None:
    """No exclude block is proposed in the generated config."""
    emit_dir = build_bare_dim_emit(tmp_path / "emit")
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    content = out_path.read_text(encoding="utf-8")
    assert "exclude" not in content


def test_no_likely_internal_comment(tmp_path: Path) -> None:
    """No 'likely-internal' or topology comments appear in the generated config."""
    emit_dir = build_bare_dim_emit(tmp_path / "emit")
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    content = out_path.read_text(encoding="utf-8")
    assert "likely-internal" not in content
    assert "topology" not in content


# ---------------------------------------------------------------------------
# Tests: generated YAML is loadable
# ---------------------------------------------------------------------------


def test_generated_yaml_loadable_by_load_export_config(tmp_path: Path) -> None:
    """Generated candidate config is valid YAML that load_export_config accepts."""
    from fabulexa_forge.config.loader import load_export_config

    emit_dir = build_bare_dim_emit(tmp_path / "emit")
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    # Must not raise ConfigError
    load_export_config(out_path)


def test_generated_yaml_loadable_scd2(tmp_path: Path) -> None:
    """SCD-2 candidate config is valid YAML that load_export_config accepts."""
    from fabulexa_forge.config.loader import load_export_config

    emit_dir = build_bare_dim_scd2_emit(tmp_path / "emit")
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    load_export_config(out_path)


def test_generated_yaml_loadable_fact(tmp_path: Path) -> None:
    """Fact candidate config is valid YAML that load_export_config accepts."""
    from fabulexa_forge.config.loader import load_export_config

    emit_dir = build_bare_fact_no_discriminator_emit(tmp_path / "emit")
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    load_export_config(out_path)


# ---------------------------------------------------------------------------
# Tests: determinism
# ---------------------------------------------------------------------------


def test_output_deterministic_across_two_runs(tmp_path: Path) -> None:
    """Output is deterministic across two runs of the same emit."""
    emit_dir = build_bare_fact_no_discriminator_emit(tmp_path / "emit")
    out1 = tmp_path / "run1.yaml"
    out2 = tmp_path / "run2.yaml"
    cmd_init(emit_dir, out1, "dimensional")
    cmd_init(emit_dir, out2, "dimensional")
    assert out1.read_text(encoding="utf-8") == out2.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Tests: presentation_id natural-key advisory comment
# ---------------------------------------------------------------------------

#: A flat kind's whole-column claim: unique within branch (mirrors the
#: phase-3 demo's `patient`).
_LOCATION_PRESENTATION_KEYS: dict[str, object] = {
    "location": {
        "key": partition_key(key_space("record_index", prefix="", width=4, start=0))
    }
}


#: A flat kind's entry whose scalars disagree with its `key_space.class`
#: (counter expects unique_within='emit', branch_stable=False,
#: slice_stable=False) — incoherent per the scalar-key-space coupling clause.
_LOCATION_PRESENTATION_KEYS_INCOHERENT: dict[str, object] = {
    "location": {
        "key": {
            **partition_key(key_space("counter", prefix="", width=3, start=1)),
            "unique_within": "branch",
            "branch_stable": True,
            "slice_stable": True,
        }
    }
}

#: `_LOCATION_COLUMNS` plus a `presentation_id` column — the advisory-comment
#: tests need a claimable kind (`Sidecar.presentation_keys()` requires the
#: claimed kind's records table to carry `presentation_id`).
_PID_LOCATION_COLUMNS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "presentation_id", "type": "BIGINT"},
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
]

#: An `actor` records table with a `presentation_id` column (positioned right
#: after `record_id`, matching the records-shape taxonomy), same reason.
_PID_ACTOR_COLUMNS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "presentation_id", "type": "BIGINT"},
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
    prop_column(
        "prop__name", "VARCHAR", history_tracked=False, temporal_class="constant"
    ),
    prop_column(
        "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
    ),
]


def build_flat_dim_emit_with_presentation_id(
    tmp_path: Path, presentation_keys: dict[str, object] | None
) -> Path:
    """Build a dimension kind ('location') carrying a
    `presentation_id` column, for advisory-comment tests."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    db_path = tmp_path / "run.duckdb"
    conn = duckdb.connect(str(db_path))
    conn.execute(_create_ddl("records__location", _PID_LOCATION_COLUMNS))
    conn.execute(
        'INSERT INTO "records__location" VALUES (?, ?, ?, ?, ?, NULL, ?, ?)',
        ["trunk", "loc1", 101, 10, True, 10, 0],
    )
    conn.close()
    _write_sidecar(
        tmp_path,
        _base_sidecar(
            tables=[
                _table_spec(
                    "records__location",
                    "records",
                    _PID_LOCATION_COLUMNS,
                    1,
                    record_kind="location",
                ),
            ],
            roles={"location": "dimension"},
            presentation_keys=presentation_keys,
        ),
    )
    return tmp_path


def test_claimed_flat_kind_dim_key_sources_record_index(tmp_path: Path) -> None:
    """A flat kind's whole-column claim still proposes the uniform
    `record_index` active election; the dim's id column sources from it, and
    the advisory comment names `presentation_id` as an available alternative
    rather than being subsumed."""
    emit_dir = build_flat_dim_emit_with_presentation_id(
        tmp_path / "emit", _LOCATION_PRESENTATION_KEYS
    )
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    content = out_path.read_text(encoding="utf-8")
    assert "{name: id, from: record_index}" in content
    assert "  # location: presentation_id\n  location: record_index\n" in content
    assert "presentation_id` a natural key for 'location'" in content


def test_absent_block_adds_no_advisory_comment(tmp_path: Path) -> None:
    """No presentation_keys block at all adds no advisory comment."""
    emit_dir = build_bare_dim_emit(tmp_path / "emit")
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    content = out_path.read_text(encoding="utf-8")
    assert "NOTE: the emit's presentation_keys block declares" not in content


def test_incoherent_block_init_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An incoherent presentation_keys block fails `init` with
    PresentationKeysInvalidError, reported as ERROR: on stderr."""
    emit_dir = build_flat_dim_emit_with_presentation_id(
        tmp_path / "emit", _LOCATION_PRESENTATION_KEYS_INCOHERENT
    )
    out_path = tmp_path / "candidate.yaml"

    exit_code = cmd_init(emit_dir, out_path, "dimensional")
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "ERROR:" in captured.err
    assert "Traceback" not in captured.err


# ---------------------------------------------------------------------------
# Tests: keys block proposal (key election)
# ---------------------------------------------------------------------------


#: `actor`'s flat counter-class claim — gives the election a
#: `presentation_id` alternative for the referenced kind.
_ACTOR_PRESENTATION_KEYS: dict[str, object] = {
    "actor": {"key": partition_key(key_space("counter", prefix="", width=4, start=1))}
}

#: A `booking` records table referencing `actor` — the self-gate needs a
#: reference edge into the kind to have anything to gate.
_KEY_BOOKING_COLUMNS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
    {"name": "prop__actor_id", "type": "VARCHAR", "references": "actor"},
    identity_column("ref_index__actor_id", "BIGINT"),
]


def build_actor_with_referencing_booking_emit(
    tmp_path: Path, presentation_keys: dict[str, object] | None
) -> Path:
    """`actor` (dimension) + `booking` (fact, references `actor`) — the
    self-gate needs this referencing edge to have anything to gate `actor`'s
    election against."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    db_path = tmp_path / "run.duckdb"
    conn = duckdb.connect(str(db_path))
    conn.execute(_create_ddl("records__actor", _PID_ACTOR_COLUMNS))
    conn.execute(_create_ddl("records__booking", _KEY_BOOKING_COLUMNS))
    conn.execute(
        'INSERT INTO "records__actor" VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?, ?)',
        ["trunk", "a1", 201, 10, True, 10, 0, "Alice", "active"],
    )
    conn.execute(
        'INSERT INTO "records__booking" VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?)',
        ["trunk", "b1", 20, True, 20, 0, "a1", 0],
    )
    conn.close()
    _write_sidecar(
        tmp_path,
        _base_sidecar(
            tables=[
                _table_spec(
                    "records__actor",
                    "records",
                    _PID_ACTOR_COLUMNS,
                    1,
                    record_kind="actor",
                ),
                _table_spec(
                    "records__booking",
                    "records",
                    _KEY_BOOKING_COLUMNS,
                    1,
                    record_kind="booking",
                ),
            ],
            roles={"actor": "dimension", "booking": "fact"},
            presentation_keys=presentation_keys,
        ),
    )
    return tmp_path


def _assert_proposal_passes_its_own_gates(out_path: Path, emit_dir: Path) -> None:
    """Run the emitted candidate config back through `resolve_election` and
    `validate_table` — a proposal must never fail the gates it was self-gated
    against."""
    from fabulexa_forge.config.loader import load_export_config
    from fabulexa_forge.exporters.dimensional.validation import validate_table
    from fabulexa_forge.exporters.election import resolve_election
    from fabulexa_forge.reader.emit import open_emit

    config = load_export_config(out_path)
    assert config.dimensional is not None
    with open_emit(emit_dir) as emit:
        election = resolve_election(emit.sidecar, config.keys)
        for table_decl in config.dimensional.tables:
            validate_table(
                table_decl,
                config.dimensional,
                emit.sidecar,
                discard_notice_sink,
                election=election,
            )


def test_undeclared_kind_proposes_record_index_scalar(tmp_path: Path) -> None:
    """A flat kind with no presentation_keys entry proposes the record_index
    scalar, with only the always-available record_id alternative commented."""
    emit_dir = build_bare_dim_emit(tmp_path / "emit")
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    content = out_path.read_text(encoding="utf-8")
    assert (
        "keys:\n"
        "  # NOTE: an uncommented alternative below SWAPS the active line for"
        " this population -- delete the active line, don't just uncomment\n"
        "  # location: record_id\n"
        "  location: record_index\n" in content
    )
    assert "# location: presentation_id" not in content
    assert "{name: id, from: record_index}" in content
    _assert_proposal_passes_its_own_gates(out_path, emit_dir)


def test_fk_candidates_remain_target_key_free(tmp_path: Path) -> None:
    """FK-candidate comments never carry target_key, regardless of election."""
    emit_dir = build_actor_with_referencing_booking_emit(
        tmp_path / "emit", _ACTOR_PRESENTATION_KEYS
    )
    out_path = tmp_path / "candidate.yaml"
    cmd_init(emit_dir, out_path, "dimensional")
    content = out_path.read_text(encoding="utf-8")
    assert "FK candidate:" in content
    assert "target_key" not in content


# ---------------------------------------------------------------------------
# `--mode` selector (source-declared-tables Phase 4)
# ---------------------------------------------------------------------------


def test_mode_source_dispatches_to_source_engine(tmp_path: Path) -> None:
    """`init --mode source` proposes a `mode: source` candidate config."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir(parents=True, exist_ok=True)
    build_source_test_emit(emit_dir)
    out_path = tmp_path / "candidate.yaml"
    exit_code = main(["init", str(emit_dir), str(out_path), "--mode", "source"])
    assert exit_code == 0
    content = out_path.read_text(encoding="utf-8")
    assert "mode: source" in content
    assert "mode: dimensional" not in content


def test_bare_init_byte_identical_to_dimensional_default(tmp_path: Path) -> None:
    """Bare `init` (no `--mode`) is byte-identical to `--mode dimensional`."""
    emit_dir = build_bare_dim_emit(tmp_path / "emit")
    bare_out = tmp_path / "bare.yaml"
    explicit_out = tmp_path / "explicit.yaml"
    assert main(["init", str(emit_dir), str(bare_out)]) == 0
    assert (
        main(["init", str(emit_dir), str(explicit_out), "--mode", "dimensional"]) == 0
    )
    assert bare_out.read_text(encoding="utf-8") == explicit_out.read_text(
        encoding="utf-8"
    )


def test_mode_bogus_is_argparse_error(tmp_path: Path) -> None:
    """`--mode bogus` is refused by argparse before any emit is opened."""
    emit_dir = build_bare_dim_emit(tmp_path / "emit")
    exit_code = main(["init", str(emit_dir), "--mode", "bogus"])
    assert exit_code == 2


# ---------------------------------------------------------------------------
# `--mode streaming` (streaming-declared-streams Phase 4)
# ---------------------------------------------------------------------------


def build_no_records_kind_emit(tmp_path: Path) -> Path:
    """Build an emit carrying no `records__<kind>` table at all -- only a
    `fixed` table -- `generate_stream_init_config`'s `StreamInitNothingToStream`
    refusal target."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    db_path = tmp_path / "run.duckdb"
    conn = duckdb.connect(str(db_path))
    history_columns: list[dict[str, object]] = [
        {"name": "fork_path", "type": "VARCHAR"},
        {"name": "kind", "type": "VARCHAR"},
        {"name": "record_id", "type": "VARCHAR"},
        {"name": "property", "type": "VARCHAR"},
        {"name": "sim_time", "type": "BIGINT"},
        {"name": "value", "type": "VARCHAR"},
    ]
    conn.execute(_create_ddl("history", history_columns))
    conn.close()
    _write_sidecar(
        tmp_path,
        _base_sidecar(
            tables=[_table_spec("history", "fixed", history_columns, 0)],
            roles={},
        ),
    )
    return tmp_path


def test_mode_streaming_dispatches_to_streaming_engine(tmp_path: Path) -> None:
    """`init --mode streaming` proposes a `content: state-changes` candidate
    config."""
    emit_dir = build_bare_dim_scd2_emit(tmp_path / "emit")
    out_path = tmp_path / "candidate.yaml"
    exit_code = main(["init", str(emit_dir), str(out_path), "--mode", "streaming"])
    assert exit_code == 0
    content = out_path.read_text(encoding="utf-8")
    assert "content: state-changes" in content
    assert "mode: dimensional" not in content


def test_mode_streaming_no_records_kind_returns_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A recordless emit -> `StreamInitNothingToStream`, reported as ERROR:
    on stderr, exit code 1."""
    emit_dir = build_no_records_kind_emit(tmp_path / "emit")
    out_path = tmp_path / "candidate.yaml"
    exit_code = main(["init", str(emit_dir), str(out_path), "--mode", "streaming"])
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "ERROR:" in captured.err
    assert "Traceback" not in captured.err
    assert not out_path.exists()
