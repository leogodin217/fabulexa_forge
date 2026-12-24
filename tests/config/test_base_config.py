"""Tests for BaseConfig and the base arm of ExportConfig's cross-field validators.

Each test asserts on model behavior (structural constraints), not that Pydantic
parses successfully — the invariants are tested, not the library.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest
from pydantic import ValidationError

from fabulexa_forge.config.loader import load_export_config
from fabulexa_forge.config.models import (
    BaseConfig,
    BaseRenderDecl,
    DateParseElection,
    ExportConfig,
)
from fabulexa_forge.errors import ConfigError

# ---------------------------------------------------------------------------
# Bare mode: base parses
# ---------------------------------------------------------------------------


def test_bare_mode_base_parses() -> None:
    """A bare mode: base config parses; config.base is None."""
    config = ExportConfig.model_validate({"title": "Test export", "mode": "base"})
    assert config.mode == "base"
    assert config.base is None
    assert config.dimensional is None
    assert config.source is None


def test_mode_base_with_slice_at_parses() -> None:
    """mode: base with base.slice_at parses."""
    config = ExportConfig.model_validate(
        {"title": "Test export", "mode": "base", "base": {"slice_at": 100}}
    )
    assert config.base is not None
    assert config.base.slice_at == 100


def test_mode_base_with_exclude_and_rename_parses() -> None:
    """mode: base with base.exclude and base.rename parses."""
    config = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "base",
            "base": {
                "exclude": ["scheduler"],
                "rename": [{"table": "records__actor", "name": "actors"}],
            },
        }
    )
    assert config.base is not None
    assert config.base.exclude == ["scheduler"]
    assert config.base.rename is not None
    assert config.base.rename[0].table == "records__actor"


# ---------------------------------------------------------------------------
# at_least_one_field (BaseConfig)
# ---------------------------------------------------------------------------


def test_empty_base_block_rejected() -> None:
    """A bare base: {} (no field explicitly set) is rejected."""
    with pytest.raises(ValidationError, match="at least one"):
        BaseConfig.model_validate({})


@pytest.mark.parametrize("value", [True, False])
def test_include_origin_alone_is_a_section(value: bool) -> None:
    """`base: {include_origin: ...}` sets a field, so it is a section of its own."""
    assert BaseConfig.model_validate({"include_origin": value}).include_origin is value


def test_include_origin_absent_is_none() -> None:
    """Absent, `include_origin` is None: the origin columns are left out."""
    assert BaseConfig.model_validate({"slice_at": 0}).include_origin is None


def test_slice_at_zero_is_valid() -> None:
    """base: {slice_at: 0} loads — zero is a valid horizon, not 'unset'."""
    cfg = BaseConfig.model_validate({"slice_at": 0})
    assert cfg.slice_at == 0


# ---------------------------------------------------------------------------
# exclude_shape (BaseConfig)
# ---------------------------------------------------------------------------


def test_exclude_list_parses() -> None:
    """base: {exclude: [scheduler]} parses to a list of kind names."""
    cfg = BaseConfig.model_validate({"exclude": ["scheduler"]})
    assert cfg.exclude == ["scheduler"]


def test_exclude_mapping_rejected() -> None:
    """The retired `{kinds, tables}` mapping form no longer parses."""
    with pytest.raises(ValidationError, match="exclude"):
        BaseConfig.model_validate({"exclude": {"kinds": ["scheduler"]}})


@pytest.mark.parametrize(
    ("exclude", "message"),
    [
        ([], "must not be empty"),
        ([""], "empty kind name"),
        (["scheduler", "scheduler"], "'scheduler' more than once"),
    ],
)
def test_exclude_shape_rejected(exclude: list[str], message: str) -> None:
    """An empty list, an empty name and a repeated name are each rejected."""
    with pytest.raises(ValidationError, match=message):
        BaseConfig.model_validate({"exclude": exclude})


# ---------------------------------------------------------------------------
# slice_at_non_negative (BaseConfig)
# ---------------------------------------------------------------------------


def test_slice_at_negative_rejected() -> None:
    """base: {slice_at: -1} is rejected by slice_at_non_negative."""
    with pytest.raises(ValidationError, match="non-negative"):
        BaseConfig.model_validate({"slice_at": -1})


# ---------------------------------------------------------------------------
# RenameEntry.sub_type removed
# ---------------------------------------------------------------------------


def test_rename_sub_type_refused_at_load(tmp_path: Path) -> None:
    """`RenameEntry.sub_type` is removed: a base.rename entry carrying it
    fails at load as an unknown key."""
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        textwrap.dedent("""\
            title: Test export
            mode: base
            base:
              rename:
                - table: records__entity
                  sub_type: consultant
                  name: consultants
        """),
        encoding="utf-8",
    )
    with pytest.raises(
        ConfigError,
        match=r"base\.rename\.0\.sub_type\s+Extra inputs are not permitted",
    ):
        load_export_config(config_path)


# ---------------------------------------------------------------------------
# entries_disjoint (BaseConfig)
# ---------------------------------------------------------------------------


def test_two_rename_entries_same_table_rejected() -> None:
    """Two base.rename entries with the same table are rejected by entries_disjoint."""
    with pytest.raises(ValidationError, match="same"):
        BaseConfig.model_validate(
            {
                "rename": [
                    {"table": "records__actor", "name": "a"},
                    {"table": "records__actor", "name": "b"},
                ]
            }
        )


def test_two_rename_entries_different_tables_valid() -> None:
    """Two base.rename entries with different tables are valid."""
    cfg = BaseConfig.model_validate(
        {
            "rename": [
                {"table": "records__actor", "name": "a"},
                {"table": "records__patient", "name": "b"},
            ]
        }
    )
    assert cfg.rename is not None
    assert len(cfg.rename) == 2


# ---------------------------------------------------------------------------
# BaseRenderDecl — per-table temporal elections for the base mode
# ---------------------------------------------------------------------------


def test_base_render_decl_table_empty_rejected() -> None:
    """An empty `table` is rejected."""
    with pytest.raises(ValidationError, match="non-empty"):
        BaseRenderDecl.model_validate({"table": ""})


def test_base_render_decl_columns_parses() -> None:
    """A well-formed `render` map (bare temporal-literal shorthand) parses."""
    decl = BaseRenderDecl.model_validate(
        {"table": "records__actor", "render": {"created_sim_time": "date"}}
    )
    assert decl.render == {"created_sim_time": "date"}


def test_base_render_decl_columns_empty_map_rejected() -> None:
    """`render: {}` (present but empty) -> rejected."""
    with pytest.raises(ValidationError, match="non-empty"):
        BaseRenderDecl.model_validate({"table": "records__actor", "render": {}})


def test_base_render_decl_date_parse_parses() -> None:
    """A well-formed `date_parse` election, nested in `render`, parses."""
    decl = BaseRenderDecl.model_validate(
        {
            "table": "records__actor",
            "render": {"prop__dob": {"date_parse": "%Y-%m-%d"}},
        }
    )
    assert decl.render is not None
    assert decl.render["prop__dob"] == DateParseElection(date_parse="%Y-%m-%d")


def test_base_render_decl_date_parse_datetime_format_parses() -> None:
    """A `date_parse` format carrying both date and time directives (the
    widened parse family) parses."""
    decl = BaseRenderDecl.model_validate(
        {
            "table": "records__actor",
            "render": {"prop__registered_at": {"date_parse": "%Y-%m-%d %H:%M:%S"}},
        }
    )
    assert decl.render is not None
    assert decl.render["prop__registered_at"] == DateParseElection(
        date_parse="%Y-%m-%d %H:%M:%S"
    )


def test_base_render_decl_date_parse_family_violation_rejected() -> None:
    """A `date_parse` election violating a family pairing rule -> rejected."""
    with pytest.raises(ValidationError, match=r"%I and %p must appear together"):
        BaseRenderDecl.model_validate(
            {
                "table": "records__actor",
                "render": {"prop__dob": {"date_parse": "%I:%M"}},
            }
        )


# ---------------------------------------------------------------------------
# BaseConfig.render — entries-disjoint extension + at_least_one_field
# ---------------------------------------------------------------------------


def test_base_render_alone_satisfies_at_least_one_field() -> None:
    """`render` alone (no other field) satisfies at_least_one_field."""
    cfg = BaseConfig.model_validate(
        {
            "render": [
                {"table": "records__actor", "render": {"created_sim_time": "date"}}
            ]
        }
    )
    assert cfg.render is not None
    assert cfg.render[0].table == "records__actor"


def test_two_render_entries_same_table_rejected() -> None:
    """Two base.render entries with the same table are rejected by entries_disjoint."""
    with pytest.raises(ValidationError, match="same"):
        BaseConfig.model_validate(
            {
                "render": [
                    {
                        "table": "records__actor",
                        "render": {"created_sim_time": "date"},
                    },
                    {
                        "table": "records__actor",
                        "render": {"prop__dob": {"date_parse": "%Y-%m-%d"}},
                    },
                ]
            }
        )


def test_two_render_entries_different_tables_valid() -> None:
    """Two base.render entries with different tables are valid."""
    cfg = BaseConfig.model_validate(
        {
            "render": [
                {"table": "records__actor", "render": {"created_sim_time": "date"}},
                {"table": "records__patient", "render": {"created_sim_time": "time"}},
            ]
        }
    )
    assert cfg.render is not None
    assert len(cfg.render) == 2


# ---------------------------------------------------------------------------
# declare_keys
# ---------------------------------------------------------------------------


def test_declare_keys_true_alone_is_valid_section() -> None:
    """base: {declare_keys: true} alone is a valid, non-empty section."""
    cfg = BaseConfig.model_validate({"declare_keys": True})
    assert cfg.declare_keys is True


def test_declare_keys_false_behaves_as_absent() -> None:
    """base: {declare_keys: false} loads; declare_keys reads False, same
    off-posture as the field being absent — the config layer stores the
    author's explicit value verbatim, the engine's off/on decision is a
    separate concern."""
    cfg = BaseConfig.model_validate({"declare_keys": False})
    assert cfg.declare_keys is False


def test_declare_keys_non_bool_rejected() -> None:
    """base: {declare_keys: [...]} (not a bool) is rejected."""
    with pytest.raises(ValidationError):
        BaseConfig.model_validate({"declare_keys": []})


def test_empty_base_block_error_names_declare_keys() -> None:
    """The at-least-one-field error message names declare_keys."""
    with pytest.raises(ValidationError, match="declare_keys"):
        BaseConfig.model_validate({})


# ---------------------------------------------------------------------------
# mode_section_matches — base arm
# ---------------------------------------------------------------------------


def test_mode_base_with_source_section_rejected() -> None:
    """mode: base with a source: section is rejected by mode_section_matches."""
    with pytest.raises(ValidationError, match="forbids a 'source' section"):
        ExportConfig.model_validate(
            {
                "title": "Test export",
                "mode": "base",
                "source": {"tables": [{"name": "actors", "kind": "actor"}]},
            }
        )


def test_mode_base_with_dimensional_section_rejected() -> None:
    """mode: base with a dimensional: section is rejected by mode_section_matches."""
    with pytest.raises(ValidationError, match="forbids a 'dimensional' section"):
        ExportConfig.model_validate(
            {
                "title": "Test export",
                "mode": "base",
                "dimensional": {
                    "tables": [
                        {
                            "name": "dim_actor",
                            "role": "dim",
                            "source": {"grain": "records", "kind": "actor"},
                            "key": ["id"],
                            "columns": [{"name": "id", "from": "record_id"}],
                        }
                    ]
                },
            }
        )


def test_mode_dimensional_with_base_section_rejected() -> None:
    """mode: dimensional with a base: section is rejected by mode_section_matches."""
    with pytest.raises(ValidationError, match="forbids a 'base' section"):
        ExportConfig.model_validate(
            {
                "title": "Test export",
                "mode": "dimensional",
                "dimensional": {
                    "tables": [
                        {
                            "name": "dim_actor",
                            "role": "dim",
                            "source": {"grain": "records", "kind": "actor"},
                            "key": ["id"],
                            "columns": [{"name": "id", "from": "record_id"}],
                        }
                    ]
                },
                "base": {"slice_at": 0},
            }
        )


def test_mode_source_with_base_section_rejected() -> None:
    """mode: source with a base: section is rejected by mode_section_matches."""
    with pytest.raises(ValidationError, match="forbids a 'base' section"):
        ExportConfig.model_validate(
            {
                "title": "Test export",
                "mode": "source",
                "source": {"tables": [{"name": "actors", "kind": "actor"}]},
                "base": {"slice_at": 0},
            }
        )


# ---------------------------------------------------------------------------
# base_slice_at_excludes_incremental
# ---------------------------------------------------------------------------


def test_slice_at_with_incremental_rejected() -> None:
    """base.slice_at + an incremental block is rejected."""
    with pytest.raises(ValidationError, match="mutually exclusive"):
        ExportConfig.model_validate(
            {
                "title": "Test export",
                "mode": "base",
                "base": {"slice_at": 100},
                "incremental": {"sim_period_ns": 1},
            }
        )


def test_incremental_without_slice_at_loads() -> None:
    """mode: base + incremental with no slice_at loads (the windowed path)."""
    config = ExportConfig.model_validate(
        {"title": "Test export", "mode": "base", "incremental": {"sim_period_ns": 1}}
    )
    assert config.incremental is not None
    assert config.base is None


def test_incremental_with_exclude_and_rename_no_slice_at_loads() -> None:
    """mode: base + base.exclude/rename (no slice_at) + incremental loads."""
    config = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "base",
            "base": {
                "exclude": ["scheduler"],
                "rename": [{"table": "records__actor", "name": "actors"}],
            },
            "incremental": {"sim_period_ns": 1},
        }
    )
    assert config.base is not None
    assert config.base.slice_at is None
    assert config.incremental is not None


# ---------------------------------------------------------------------------
# render: the forms base does not take
# ---------------------------------------------------------------------------


def test_duration_election_refused() -> None:
    """`{duration: days}` is no base rendering: the entry is refused at load, the
    error naming its column."""
    with pytest.raises(ValidationError, match=r"(?m)^render\.prop__terms"):
        BaseRenderDecl.model_validate(
            {"table": "records__order", "render": {"prop__terms": {"duration": "days"}}}
        )


def test_bool_parse_election_refused() -> None:
    """`{bool_parse: ...}` is no base rendering either."""
    entry = {"bool_parse": {"true": "yes", "false": "no"}}
    with pytest.raises(ValidationError, match=r"(?m)^render\.prop__flag"):
        BaseRenderDecl.model_validate(
            {"table": "records__order", "render": {"prop__flag": entry}}
        )
