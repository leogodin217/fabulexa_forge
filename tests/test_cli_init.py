"""Tests for the `fabulexa-forge init` CLI verb.

The engine's proposal (stub order, journey facts, candidates by target role,
collisions) is decided in `tests/exporters/dimensional/test_init.py`; these
cases keep the CLI's subjects: file and stdout output, `main` dispatch,
`--mode`, stderr notices, the scenario / table / column annotations, census
evidence on a tracked column, the `presentation_keys` advisory and the `keys`
block, loadability, and determinism through the CLI.

Every dimensional case builds its emit through
`_support.sidecar_builder.write_emit` from type declarations, with no rows:
a dimension type `location` (one constant column, so `scd: type1`), a
dimension type `sensor` (a constant `label` and a tracked `status`, so
`scd: type2`), a fact type `event` with a fixed reference to `location`, and a
fact-role engine kind `engine__zone` owning a `zones` collection whose
reference field `entity` lists `location` and `event`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import duckdb
import pytest
import yaml
from _support.emit_rows import member_columns
from _support.notices import discard_notice_sink
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    key_space,
    partition_key,
    prop_column,
    reference_columns,
    write_emit,
)

from exporters._emit_fixtures import _create_ddl, _table_spec
from exporters.dimensional._spanning import constant_property
from exporters.source._source_fixtures import build_source_test_emit
from fabulexa_forge.cli import cmd_init, main
from fabulexa_forge.config.loader import load_export_config

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

# ---------------------------------------------------------------------------
# Declarations
# ---------------------------------------------------------------------------

_LISTED = (OriginDecl("listed", "listed"),)

_LOCATION = TypeDecl(
    name="location",
    role="dimension",
    origins=_LISTED,
    properties=(constant_property("name", "VARCHAR"),),
)

_EVENT = TypeDecl(
    name="event",
    role="fact",
    origins=_LISTED,
    properties=reference_columns(
        "location", "location", history_tracked=False, temporal_class="constant"
    ),
)

_TRACKED_STATUS = prop_column(
    "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
)

_SLICE_ONLY_REGION = prop_column(
    "prop__region", "VARCHAR", history_tracked=False, temporal_class="slice_only"
)

_FK_CANDIDATE = (
    "# - {name: location_id, fk: {to: dim_location, via: reference,"
    " path: [prop__location]}}  # candidate: reference to dimension-role 'location'"
)
"""`event`'s commented `fk` candidate for its fixed reference to `location`."""


# ---------------------------------------------------------------------------
# Emit builders and proposal readers
# ---------------------------------------------------------------------------


def _write(
    dest: Path,
    types: Sequence[TypeDecl],
    *,
    engine_kinds: Sequence[EngineKindDecl] = (),
    extra: Mapping[str, object] | None = None,
) -> Path:
    """Write a rowless emit of the declarations to `dest`; return `dest`."""
    dest.mkdir(parents=True, exist_ok=True)
    write_emit(dest, types=types, engine_kinds=engine_kinds, rows={}, extra=extra)
    return dest


def build_bare_dim_emit(dest: Path) -> Path:
    """The `location` dimension alone."""
    return _write(dest, (_LOCATION,))


def build_bare_dim_scd2_emit(
    dest: Path,
    *,
    slice_only: bool = False,
    row_census: dict[str, object] | None = None,
) -> Path:
    """The `sensor` dimension (`label` constant, `status` tracked).

    `slice_only` adds a slice-only `region` column; `row_census` adds the
    optional census block, absent by default.
    """
    region = (_SLICE_ONLY_REGION,) if slice_only else ()
    sensor = TypeDecl(
        name="sensor",
        role="dimension",
        origins=_LISTED,
        properties=(constant_property("label", "VARCHAR"), _TRACKED_STATUS, *region),
    )
    extra = None if row_census is None else {"row_census": row_census}
    return _write(dest, (sensor,), extra=extra)


def build_fact_type_emit(dest: Path) -> Path:
    """The `event` fact referencing the `location` dimension."""
    return _write(dest, (_LOCATION, _EVENT))


def build_membership_emit(dest: Path) -> Path:
    """`location` and `event`, plus the fact-role engine kind `engine__zone`
    owning `zones`, whose reference field `entity` lists both."""
    zone = EngineKindDecl(
        name="engine__zone",
        role="fact",
        description="A zone holding entities",
        columns=(),
        element_columns={
            "zones": (
                *member_columns("entity", ("event", "location")),
                {"name": "elem__role_name", "type": "VARCHAR"},
            ),
        },
    )
    return _write(dest, (_LOCATION, _EVENT), engine_kinds=(zone,))


def _init_text(emit_dir: Path, tmp_path: Path) -> str:
    """`cmd_init`'s dimensional proposal over the emit, written to a file."""
    out_path = tmp_path / "candidate.yaml"
    assert cmd_init(emit_dir, out_path, "dimensional") == 0
    return out_path.read_text(encoding="utf-8")


def _active_table(content: str, name: str) -> dict[str, object]:
    """The active table `name` the proposal's YAML yields."""
    tables = yaml.safe_load(content)["dimensional"]["tables"]
    return next(table for table in tables if table["name"] == name)


def _column_names(table: dict[str, object]) -> list[str]:
    """A table's column names, in order."""
    columns = table["columns"]
    assert isinstance(columns, list)
    return [column["name"] for column in columns]


# ---------------------------------------------------------------------------
# Tests: basic dispatch
# ---------------------------------------------------------------------------


def test_cmd_init_writes_to_file(tmp_path: Path) -> None:
    """cmd_init writes a candidate config to out_path and returns 0."""
    emit_dir = build_bare_dim_emit(tmp_path / "emit")
    out_path = tmp_path / "candidate.yaml"

    exit_code = cmd_init(emit_dir, out_path, "dimensional")
    assert exit_code == 0
    content = out_path.read_text(encoding="utf-8")
    assert "mode: dimensional" in content
    assert "- name: dim_location" in content


def test_cmd_init_writes_to_stdout(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """cmd_init writes to stdout when out_path is None and returns 0."""
    emit_dir = build_bare_dim_emit(tmp_path / "emit")

    exit_code = cmd_init(emit_dir, None, "dimensional")
    captured = capsys.readouterr()
    assert exit_code == 0
    assert "mode: dimensional" in captured.out
    assert "- name: dim_location" in captured.out


def test_main_init_dispatches(tmp_path: Path) -> None:
    """main(['init', emit_dir, out_path]) dispatches to cmd_init correctly."""
    emit_dir = build_bare_dim_emit(tmp_path / "emit")
    out_path = tmp_path / "candidate.yaml"

    exit_code = main(["init", str(emit_dir), str(out_path)])
    assert exit_code == 0
    assert "- name: dim_location" in out_path.read_text(encoding="utf-8")


def test_main_init_stdout(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """main(['init', emit_dir]) with no out_path writes to stdout."""
    emit_dir = build_bare_dim_emit(tmp_path / "emit")

    exit_code = main(["init", str(emit_dir)])
    captured = capsys.readouterr()
    assert exit_code == 0
    assert "mode: dimensional" in captured.out
    assert "- name: dim_location" in captured.out


# ---------------------------------------------------------------------------
# Tests: dimension type, no history_tracked -> scd: type1
# ---------------------------------------------------------------------------


def test_bare_dim_no_history_tracked_proposes_type1(tmp_path: Path) -> None:
    """Dimension type, no history_tracked -> one role: dim, scd: type1 stub."""
    content = _init_text(build_bare_dim_emit(tmp_path / "emit"), tmp_path)
    table = _active_table(content, "dim_location")
    assert table["role"] == "dim"
    assert table["scd"] == "type1"
    assert table["key"] == ["id"]
    assert _column_names(table) == ["id", "name"]


# ---------------------------------------------------------------------------
# Tests: dimension type with history_tracked -> scd: type2
# ---------------------------------------------------------------------------


def test_bare_dim_with_history_tracked_proposes_type2(tmp_path: Path) -> None:
    """Dimension type with >= 1 history_tracked column -> role: dim, scd: type2."""
    content = _init_text(build_bare_dim_scd2_emit(tmp_path / "emit"), tmp_path)
    table = _active_table(content, "dim_sensor")
    assert table["role"] == "dim"
    assert table["scd"] == "type2"
    assert table["key"] == ["id", "valid_from"]
    # role-scoped: identity/lifecycle columns are never proposed
    assert _column_names(table) == ["id", "label", "status", "valid_from", "valid_to"]
    # tracked column appears with marker, untracked without
    assert "{name: status, from: prop__status}  # tracked -> per-version" in content
    assert "{name: label, from: prop__label}  # tracked -> per-version" not in content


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
        }
    }
    emit_dir = build_bare_dim_scd2_emit(tmp_path / "emit", row_census=census)
    content = _init_text(emit_dir, tmp_path)
    assert (
        "{name: status, from: prop__status}"
        "  # tracked -> per-version; 103.0 versions/record" in content
    )


def test_scd2_column_says_unknown_when_emit_carries_no_census(tmp_path: Path) -> None:
    """Without a census the proposal says so, never stays silent.

    Silence would read as 'measured, and fine' on exactly the emits where nothing
    was measured — the trap the evidence comment exists to remove.
    """
    content = _init_text(build_bare_dim_scd2_emit(tmp_path / "emit"), tmp_path)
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
        }
    }
    emit_dir = build_bare_dim_scd2_emit(tmp_path / "emit", row_census=census)
    content = _init_text(emit_dir, tmp_path)
    assert (
        "{name: status, from: prop__status}"
        "  # tracked -> per-version; versions/record unknown (no rows in this series)"
        in content
    )


# ---------------------------------------------------------------------------
# Tests: slice_only column skipped from the stub, with notice
# ---------------------------------------------------------------------------


def test_slice_only_column_omitted_from_scd2_columns(tmp_path: Path) -> None:
    """A slice_only column is absent from the SCD-2 stub's columns."""
    emit_dir = build_bare_dim_scd2_emit(tmp_path / "emit", slice_only=True)
    content = _init_text(emit_dir, tmp_path)
    assert "prop__region" not in content
    # Its unaffected sibling columns still appear
    assert "{name: label, from: prop__label}" in content
    assert "{name: status, from: prop__status}  # tracked -> per-version" in content


def test_slice_only_skip_does_not_suppress_the_kind(tmp_path: Path) -> None:
    """The kind is still proposed (as dim/type2) — the skip is column-level."""
    emit_dir = build_bare_dim_scd2_emit(tmp_path / "emit", slice_only=True)
    table = _active_table(_init_text(emit_dir, tmp_path), "dim_sensor")
    assert table["role"] == "dim"
    assert table["scd"] == "type2"


def test_slice_only_skip_emits_stderr_notice(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """One 'slice-only-column-omitted' notice per skip is written to stderr,
    naming the kind and column, via cmd_init's render_notice_stderr sink."""
    emit_dir = build_bare_dim_scd2_emit(tmp_path / "emit", slice_only=True)
    _init_text(emit_dir, tmp_path)
    err = capsys.readouterr().err
    assert err.count("notice:") == 1
    assert "kind 'sensor'" in err
    assert "column 'prop__region'" in err
    assert "temporal_class: slice_only" in err
    assert "omitted from the stub's column proposal" in err


def test_slice_only_skip_notice_via_main(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """main(['init', ...]) surfaces the same skip notice on stderr."""
    emit_dir = build_bare_dim_scd2_emit(tmp_path / "emit", slice_only=True)
    out_path = tmp_path / "candidate.yaml"
    exit_code = main(["init", str(emit_dir), str(out_path)])
    captured = capsys.readouterr()
    assert exit_code == 0
    assert "notice:" in captured.err
    assert "column 'prop__region'" in captured.err


# ---------------------------------------------------------------------------
# Tests: fact type -> fact stub; its fixed reference -> fk candidate
# ---------------------------------------------------------------------------


def test_fact_type_proposes_fact_stub(tmp_path: Path) -> None:
    """Fact type -> one role: fact stub keyed on its record_id."""
    content = _init_text(build_fact_type_emit(tmp_path / "emit"), tmp_path)
    table = _active_table(content, "fact_event")
    assert table["role"] == "fact"
    assert table["key"] == ["id"]
    assert "scd" not in table
    assert "{name: id, from: record_id}" in content


def test_fixed_reference_to_dimension_offers_fk_candidate(tmp_path: Path) -> None:
    """A fixed reference to a dimension-role type is offered as a commented
    `fk` candidate naming its path, never as an active column."""
    content = _init_text(build_fact_type_emit(tmp_path / "emit"), tmp_path)
    assert _FK_CANDIDATE in content
    assert _column_names(_active_table(content, "fact_event")) == ["id"]


# ---------------------------------------------------------------------------
# `init` documentation annotations (documentation-channel Phase 6)
# ---------------------------------------------------------------------------


def build_documented_dim_emit(
    dest: Path,
    *,
    scenario_description: str | None,
    scenario_name: str | None = None,
) -> Path:
    """A documented dimension type ('equipment'): a documented constant column
    and a documented tracked column (so the stub is type-2), plus the scenario
    prose given."""
    equipment = TypeDecl(
        name="equipment",
        role="dimension",
        origins=_LISTED,
        description="Warehouse handling equipment.",
        properties=(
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
        ),
    )
    scenario = {
        "scenario_description": scenario_description,
        "scenario_name": scenario_name,
    }
    extra = {key: value for key, value in scenario.items() if value is not None}
    return _write(dest, (equipment,), extra=extra)


def test_scenario_comment_present_when_declared(tmp_path: Path) -> None:
    """A declared `scenario_description` renders as a `# Scenario:` block."""
    emit_dir = build_documented_dim_emit(
        tmp_path / "emit", scenario_description="A warehouse equipment scenario."
    )
    content = _init_text(emit_dir, tmp_path)
    assert "# Scenario:\n#   A warehouse equipment scenario.\n" in content


def test_scenario_comment_carries_name_on_heading_line(tmp_path: Path) -> None:
    """A declared `scenario_name` rides the `# Scenario:` heading line, the
    description indented beneath it."""
    emit_dir = build_documented_dim_emit(
        tmp_path / "emit",
        scenario_description="A warehouse equipment scenario.",
        scenario_name="Warehouse Equipment",
    )
    content = _init_text(emit_dir, tmp_path)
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
    content = _init_text(emit_dir, tmp_path)
    after_heading = content.split("# Scenario: Warehouse Equipment\n", 1)[1]
    assert not after_heading.startswith("#   ")


def test_scenario_comment_absent_when_not_declared(tmp_path: Path) -> None:
    """No `scenario_description` and no `scenario_name` -> no `# Scenario:`
    block anywhere."""
    emit_dir = build_documented_dim_emit(tmp_path / "emit", scenario_description=None)
    content = _init_text(emit_dir, tmp_path)
    assert "# Scenario:" not in content


def test_documented_columns_carry_description_comment(tmp_path: Path) -> None:
    """A documented tracked/untracked column's proposal entry carries its
    sidecar description as a trailing comment."""
    emit_dir = build_documented_dim_emit(tmp_path / "emit", scenario_description=None)
    content = _init_text(emit_dir, tmp_path)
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
# Tests: membership reference field -> fk via membership candidate
# ---------------------------------------------------------------------------


def test_membership_reference_field_offers_fk_candidate(tmp_path: Path) -> None:
    """A collection's reference field gets one `fk via: membership` candidate
    per dimension-role kind it lists (`location`, not the fact-role `event`);
    its `elem__` column gets none."""
    content = _init_text(build_membership_emit(tmp_path / "emit"), tmp_path)
    membership_lines = [
        line for line in content.splitlines() if "via: membership" in line
    ]
    assert membership_lines == [
        "    #     # - {name: entity_location_id, fk: {to: dim_location,"
        " via: membership, property: zones, member_field: entity}}"
        "  # candidate: member of 'zones' of dimension-role 'location'"
    ]
    assert "role_name" not in content


# ---------------------------------------------------------------------------
# Tests: no exclude block, no topology/likely-internal comments
# ---------------------------------------------------------------------------


def test_no_exclude_block_proposed(tmp_path: Path) -> None:
    """No exclude block is proposed in the generated config."""
    content = _init_text(build_fact_type_emit(tmp_path / "emit"), tmp_path)
    assert "exclude" not in content


def test_no_likely_internal_comment(tmp_path: Path) -> None:
    """No 'likely-internal' or topology comments appear in the generated config."""
    content = _init_text(build_fact_type_emit(tmp_path / "emit"), tmp_path)
    assert "likely-internal" not in content
    assert "topology" not in content


# ---------------------------------------------------------------------------
# Tests: generated YAML is loadable
# ---------------------------------------------------------------------------


def _assert_loads_with_tables(emit_dir: Path, tmp_path: Path, names: list[str]) -> None:
    """The emitted candidate config loads via load_export_config, yielding
    exactly the active tables `names`."""
    _init_text(emit_dir, tmp_path)
    config = load_export_config(tmp_path / "candidate.yaml")
    assert config.dimensional is not None
    assert [table.name for table in config.dimensional.tables] == names


def test_generated_yaml_loadable_by_load_export_config(tmp_path: Path) -> None:
    """Type-1 candidate config is valid YAML that load_export_config accepts."""
    emit_dir = build_bare_dim_emit(tmp_path / "emit")
    _assert_loads_with_tables(emit_dir, tmp_path, ["dim_location"])


def test_generated_yaml_loadable_scd2(tmp_path: Path) -> None:
    """SCD-2 candidate config is valid YAML that load_export_config accepts."""
    emit_dir = build_bare_dim_scd2_emit(tmp_path / "emit")
    _assert_loads_with_tables(emit_dir, tmp_path, ["dim_sensor"])


def test_generated_yaml_loadable_fact(tmp_path: Path) -> None:
    """Fact candidate config is valid YAML that load_export_config accepts."""
    emit_dir = build_fact_type_emit(tmp_path / "emit")
    _assert_loads_with_tables(emit_dir, tmp_path, ["fact_event", "dim_location"])


# ---------------------------------------------------------------------------
# Tests: determinism
# ---------------------------------------------------------------------------


def test_output_deterministic_across_two_runs(tmp_path: Path) -> None:
    """Output is deterministic across two runs of the same emit."""
    emit_dir = build_membership_emit(tmp_path / "emit")
    out1 = tmp_path / "run1.yaml"
    out2 = tmp_path / "run2.yaml"
    cmd_init(emit_dir, out1, "dimensional")
    cmd_init(emit_dir, out2, "dimensional")
    assert out1.read_text(encoding="utf-8") == out2.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Tests: presentation_id natural-key advisory comment
# ---------------------------------------------------------------------------

#: A kind's key claim: unique within branch (mirrors the
#: phase-3 demo's `patient`).
_LOCATION_PRESENTATION_KEYS: dict[str, object] = {
    "location": {
        "key": partition_key(key_space("record_index", prefix="", width=4, start=0))
    }
}


#: A kind's entry whose scalars disagree with its `key_space.class`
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


def build_claimed_dim_emit(dest: Path, presentation_keys: dict[str, object]) -> Path:
    """The `location` dimension carrying a `presentation_id` column (a claim
    needs it on the claimed kind's records table) and the given claim."""
    location = TypeDecl(
        name="location",
        role="dimension",
        origins=_LISTED,
        presentation_id_type="BIGINT",
    )
    return _write(dest, (location,), extra={"presentation_keys": presentation_keys})


def test_claimed_kind_dim_key_sources_record_index(tmp_path: Path) -> None:
    """A kind's key claim still proposes the uniform
    `record_index` active election; the dim's id column sources from it, and
    the advisory comment names `presentation_id` as an available alternative
    rather than being subsumed."""
    emit_dir = build_claimed_dim_emit(tmp_path / "emit", _LOCATION_PRESENTATION_KEYS)
    content = _init_text(emit_dir, tmp_path)
    assert "{name: id, from: record_index}" in content
    assert "  # location: presentation_id\n  location: record_index\n" in content
    assert "presentation_id` a natural key for 'location'" in content


def test_absent_block_adds_no_advisory_comment(tmp_path: Path) -> None:
    """No presentation_keys block at all adds no advisory comment."""
    content = _init_text(build_bare_dim_emit(tmp_path / "emit"), tmp_path)
    assert "NOTE: the emit's presentation_keys block declares" not in content


def test_incoherent_block_init_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An incoherent presentation_keys block fails `init` with
    PresentationKeysInvalidError, reported as ERROR: on stderr."""
    emit_dir = build_claimed_dim_emit(
        tmp_path / "emit", _LOCATION_PRESENTATION_KEYS_INCOHERENT
    )
    out_path = tmp_path / "candidate.yaml"

    exit_code = cmd_init(emit_dir, out_path, "dimensional")
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "ERROR:" in captured.err
    assert "scalar-key-space coupling" in captured.err
    assert "Traceback" not in captured.err
    assert not out_path.exists()


# ---------------------------------------------------------------------------
# Tests: keys block proposal (key election)
# ---------------------------------------------------------------------------


#: `actor`'s counter-class claim — gives the election a
#: `presentation_id` alternative for the referenced kind.
_ACTOR_PRESENTATION_KEYS: dict[str, object] = {
    "actor": {"key": partition_key(key_space("counter", prefix="", width=4, start=1))}
}


def build_actor_with_referencing_booking_emit(
    dest: Path, presentation_keys: dict[str, object]
) -> Path:
    """`actor` (dimension, claimed) + `booking` (fact, references `actor`) —
    the reference edge gives the candidate a target whose election differs
    from `record_id`."""
    actor = TypeDecl(
        name="actor",
        role="dimension",
        origins=_LISTED,
        presentation_id_type="BIGINT",
        properties=(constant_property("name", "VARCHAR"), _TRACKED_STATUS),
    )
    booking = TypeDecl(
        name="booking",
        role="fact",
        origins=_LISTED,
        properties=reference_columns(
            "actor", "actor", history_tracked=False, temporal_class="constant"
        ),
    )
    return _write(
        dest, (actor, booking), extra={"presentation_keys": presentation_keys}
    )


def _assert_proposal_passes_its_own_gates(out_path: Path, emit_dir: Path) -> None:
    """Run the emitted candidate config back through `resolve_election` and
    `validate_table` — a proposal must never fail the gates it was self-gated
    against."""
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
    """A kind with no presentation_keys entry proposes the record_index
    scalar, with only the always-available record_id alternative commented."""
    emit_dir = build_bare_dim_emit(tmp_path / "emit")
    content = _init_text(emit_dir, tmp_path)
    assert (
        "keys:\n"
        "  # NOTE: an uncommented alternative below SWAPS the active line for"
        " this population -- delete the active line, don't just uncomment\n"
        "  # location: record_id\n"
        "  location: record_index\n" in content
    )
    assert "# location: presentation_id" not in content
    assert "{name: id, from: record_index}" in content
    _assert_proposal_passes_its_own_gates(tmp_path / "candidate.yaml", emit_dir)


def test_fk_candidates_remain_target_key_free(tmp_path: Path) -> None:
    """FK-candidate comments never carry target_key, regardless of election."""
    emit_dir = build_actor_with_referencing_booking_emit(
        tmp_path / "emit", _ACTOR_PRESENTATION_KEYS
    )
    content = _init_text(emit_dir, tmp_path)
    assert "  # actor: presentation_id\n" in content
    assert (
        "# - {name: actor_id, fk: {to: dim_actor, via: reference,"
        " path: [prop__actor]}}" in content
    )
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


_SIDECAR_TOP_LEVEL_KEYS = frozenset({"base_format_version", "branches", "tables"})


def _write_sidecar(tmp_path: Path, sidecar: dict[str, object]) -> None:
    """Write the sidecar JSON file to tmp_path via the canonical sidecar writer."""
    extra = {
        key: value
        for key, value in sidecar.items()
        if key not in _SIDECAR_TOP_LEVEL_KEYS
    }
    write_emit(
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
    tables: list[dict[str, object]], roles: dict[str, str]
) -> dict[str, object]:
    """Build a minimal sidecar dict whose `types` registry declares each kind
    in `roles` with its role; `lifecycles` and `engine_kinds` are empty."""
    return {
        "branches": [{"fork_path": "trunk", "parent": None, "slice_at": 200}],
        "tables": tables,
        "types": {
            kind: _type_entry(kind, role, tables) for kind, role in roles.items()
        },
        "lifecycles": {},
        "engine_kinds": {},
    }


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
