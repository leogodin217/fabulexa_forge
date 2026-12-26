"""Tests for the sidecar core: Sidecar.from_raw, descriptors, error hierarchy,
and the row census."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.sidecar_builder import enum_options, identity_column
from _support.spanning import write_spanning

from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import (
    SidecarStructureError,
    TableNotFoundError,
    UnsupportedBaseFormatVersionError,
)
from fabulexa_forge.reader.sidecar import (
    BranchEntry,
    ColumnSpec,
    RuntimeAnchor,
    Sidecar,
    membership_reference_fields,
)

if TYPE_CHECKING:
    from pathlib import Path

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_TRUNK_BRANCH: dict[str, object] = {
    "fork_path": "trunk",
    "parent": None,
    "forked_at": None,
    "slice_at": 0,
}

_HISTORY_TABLE: dict[str, object] = {
    "name": "history",
    "category": "fixed",
    "columns": [{"name": "fork_path", "type": "VARCHAR"}],
    "rows": 0,
}


def _minimal_raw(**overrides: object) -> dict[str, object]:
    """Build a minimal valid base.json mapping."""
    base: dict[str, object] = {
        "base_format_version": SUPPORTED_BASE_FORMAT_VERSION,
        "branches": [_TRUNK_BRANCH],
        "tables": [_HISTORY_TABLE],
        "types": {},
        "lifecycles": {},
        "engine_kinds": {},
    }
    base.update(overrides)
    return base


def _full_raw() -> dict[str, object]:
    """Build a fully-populated base.json mapping exercising all optional blocks."""
    return {
        "base_format_version": SUPPORTED_BASE_FORMAT_VERSION,
        "branches": [
            {"fork_path": "trunk", "parent": None, "forked_at": None, "slice_at": 0},
            {
                "fork_path": "trunk@branch_a",
                "parent": "trunk",
                "forked_at": 40,
                "slice_at": 100,
            },
        ],
        "tables": [
            {
                "name": "history",
                "category": "fixed",
                "columns": [
                    {"name": "fork_path", "type": "VARCHAR"},
                    {"name": "sim_time", "type": "BIGINT"},
                ],
                "rows": 42,
            },
            {
                "name": "records__patient",
                "category": "records",
                "record_kind": "patient",
                "columns": [
                    identity_column("record_id", "VARCHAR"),
                    identity_column("record_index", "BIGINT"),
                    {
                        "name": "prop__doctor",
                        "type": "VARCHAR",
                        "references": "doctor",
                    },
                    identity_column("ref_index__doctor", "BIGINT"),
                ],
                "rows": 10,
            },
            {
                "name": "membership__patient__tags",
                "category": "membership",
                "record_kind": "patient",
                "property": "tags",
                "columns": [identity_column("record_id", "VARCHAR")],
                "rows": 5,
            },
        ],
        "runtime": {
            "timezone": "America/New_York",
            "start_datetime": "2024-01-01T00:00:00-05:00",
        },
        "pinned_ids": {
            "patient": {"alice": "uuid-alice", "bob": "uuid-bob"},
        },
        "enum_domains": {
            "patient": {"status": enum_options("active", "discharged", "deceased")},
        },
        "types": {},
        "lifecycles": {},
        "engine_kinds": {},
    }


# ---------------------------------------------------------------------------
# Happy-path: fully-populated raw builds expected descriptors
# ---------------------------------------------------------------------------


def test_from_raw_fully_populated_branches() -> None:
    """from_raw on a fully-populated dict builds BranchEntry tuples in order."""
    sidecar = Sidecar.from_raw(_full_raw())
    branches = sidecar.branches()
    assert len(branches) == 2
    assert branches[0] == BranchEntry(
        fork_path="trunk", parent=None, forked_at=None, slice_at=0
    )
    assert branches[1] == BranchEntry(
        fork_path="trunk@branch_a", parent="trunk", forked_at=40, slice_at=100
    )


def test_from_raw_fully_populated_tables() -> None:
    """from_raw builds TableSpec tuples with columns in sidecar order."""
    sidecar = Sidecar.from_raw(_full_raw())
    tables = sidecar.tables()
    assert len(tables) == 3

    history = tables[0]
    assert history.name == "history"
    assert history.category == "fixed"
    assert history.record_kind is None
    assert history.property is None
    assert history.rows == 42
    assert len(history.columns) == 2
    assert history.columns[0] == ColumnSpec(
        name="fork_path",
        type="VARCHAR",
        references=None,
        history_tracked=None,
        temporal_class=None,
    )

    records_table = tables[1]
    assert records_table.name == "records__patient"
    assert records_table.category == "records"
    assert records_table.record_kind == "patient"
    assert records_table.property is None
    ref_col = records_table.columns[2]
    assert ref_col.references == "doctor"

    membership_table = tables[2]
    assert membership_table.category == "membership"
    assert membership_table.record_kind == "patient"
    assert membership_table.property == "tags"


def test_from_raw_runtime_present() -> None:
    """runtime() returns a RuntimeAnchor when the block is present."""
    sidecar = Sidecar.from_raw(_full_raw())
    rt = sidecar.runtime()
    assert rt == RuntimeAnchor(
        timezone="America/New_York",
        start_datetime="2024-01-01T00:00:00-05:00",
    )


def test_from_raw_runtime_absent() -> None:
    """runtime() returns None when no runtime block."""
    sidecar = Sidecar.from_raw(_minimal_raw())
    assert sidecar.runtime() is None


def test_from_raw_pinned_ids_present() -> None:
    """pinned_ids() returns the nested mapping when present."""
    sidecar = Sidecar.from_raw(_full_raw())
    pins = sidecar.pinned_ids()
    assert pins == {"patient": {"alice": "uuid-alice", "bob": "uuid-bob"}}


def test_from_raw_pinned_ids_absent() -> None:
    """pinned_ids() returns empty mapping when absent."""
    sidecar = Sidecar.from_raw(_minimal_raw())
    assert sidecar.pinned_ids() == {}


def test_from_raw_enum_domains_present() -> None:
    """enum_domains() returns the nested mapping when present."""
    sidecar = Sidecar.from_raw(_full_raw())
    domains = sidecar.enum_domains()
    assert domains == {"patient": {"status": ("active", "discharged", "deceased")}}


def test_from_raw_enum_domains_absent() -> None:
    """enum_domains() returns empty mapping when absent."""
    sidecar = Sidecar.from_raw(_minimal_raw())
    assert sidecar.enum_domains() == {}


# ---------------------------------------------------------------------------
# pinned_ids / enum_domains lenient parse — malformed nested entries dropped
# ---------------------------------------------------------------------------


def test_pinned_ids_non_string_id_dropped_valid_siblings_kept() -> None:
    """A non-string id under a pinned label is dropped; valid siblings survive."""
    raw = _minimal_raw(
        pinned_ids={"patient": {"alice": "uuid-alice", "bob": 42, "carol": None}}
    )
    sidecar = Sidecar.from_raw(raw)
    assert sidecar.pinned_ids() == {"patient": {"alice": "uuid-alice"}}


def test_pinned_ids_non_dict_labels_drops_kind() -> None:
    """A kind whose labels value is not a dict is dropped entirely."""
    raw = _minimal_raw(
        pinned_ids={
            "patient": "not-a-dict",
            "doctor": {"dana": "uuid-dana"},
        }
    )
    sidecar = Sidecar.from_raw(raw)
    assert sidecar.pinned_ids() == {"doctor": {"dana": "uuid-dana"}}


def test_pinned_ids_all_ids_invalid_keeps_kind_with_empty_mapping() -> None:
    """A kind whose ids are all non-string keeps the kind key with an empty inner map."""
    raw = _minimal_raw(pinned_ids={"patient": {"alice": 1, "bob": True}})
    sidecar = Sidecar.from_raw(raw)
    assert sidecar.pinned_ids() == {"patient": {}}


def test_pinned_ids_non_dict_block_returns_empty() -> None:
    """A pinned_ids block that is not a dict parses to an empty mapping."""
    raw = _minimal_raw(pinned_ids="not-a-dict")
    sidecar = Sidecar.from_raw(raw)
    assert sidecar.pinned_ids() == {}


def test_enum_domains_non_list_options_drops_property() -> None:
    """A property whose options value is not a list is dropped; siblings survive."""
    raw = _minimal_raw(
        enum_domains={
            "patient": {
                "status": enum_options("active", "discharged"),
                "tier": "not-a-list",
            }
        }
    )
    sidecar = Sidecar.from_raw(raw)
    assert sidecar.enum_domains() == {"patient": {"status": ("active", "discharged")}}


def test_enum_domains_well_formed_value_objects_parse_in_order() -> None:
    """A well-formed value-object list parses to its value strings, in order."""
    raw = _minimal_raw(
        enum_domains={"patient": {"status": enum_options("active", "discharged")}}
    )
    sidecar = Sidecar.from_raw(raw)
    assert sidecar.enum_domains() == {"patient": {"status": ("active", "discharged")}}


def test_enum_domains_non_dict_entry_dropped_from_list() -> None:
    """A non-dict entry within an options list is dropped, keeping the rest."""
    raw = _minimal_raw(
        enum_domains={
            "patient": {
                "status": [
                    {"value": "active"},
                    "not-a-dict",
                    42,
                    None,
                    {"value": "discharged"},
                ]
            }
        }
    )
    sidecar = Sidecar.from_raw(raw)
    assert sidecar.enum_domains() == {"patient": {"status": ("active", "discharged")}}


def test_enum_domains_entry_missing_value_dropped_from_list() -> None:
    """An entry missing 'value' (or with a non-string 'value') is dropped."""
    raw = _minimal_raw(
        enum_domains={
            "patient": {
                "status": [
                    {"value": "active"},
                    {"description": "no value key"},
                    {"value": 42},
                    {"value": "discharged"},
                ]
            }
        }
    )
    sidecar = Sidecar.from_raw(raw)
    assert sidecar.enum_domains() == {"patient": {"status": ("active", "discharged")}}


def test_enum_domains_entry_with_description_yields_just_value() -> None:
    """An entry carrying a 'description' still yields only its value string."""
    raw = _minimal_raw(
        enum_domains={
            "patient": {
                "status": [
                    {"value": "active", "description": "currently admitted"},
                    {"value": "discharged"},
                ]
            }
        }
    )
    sidecar = Sidecar.from_raw(raw)
    assert sidecar.enum_domains() == {"patient": {"status": ("active", "discharged")}}


def test_enum_domains_non_dict_props_drops_kind() -> None:
    """A kind whose properties value is not a dict is dropped entirely."""
    raw = _minimal_raw(
        enum_domains={
            "patient": "not-a-dict",
            "doctor": {"specialty": enum_options("surgery")},
        }
    )
    sidecar = Sidecar.from_raw(raw)
    assert sidecar.enum_domains() == {"doctor": {"specialty": ("surgery",)}}


def test_enum_domains_non_dict_block_returns_empty() -> None:
    """An enum_domains block that is not a dict parses to an empty mapping."""
    raw = _minimal_raw(enum_domains=["not", "a", "dict"])
    sidecar = Sidecar.from_raw(raw)
    assert sidecar.enum_domains() == {}


def test_from_raw_references_carried_through() -> None:
    """references field is carried through to ColumnSpec."""
    sidecar = Sidecar.from_raw(_full_raw())
    cols = sidecar.columns("records__patient")
    ref_col = next(c for c in cols if c.name == "prop__doctor")
    assert ref_col.references == "doctor"
    non_ref_col = cols[0]
    assert non_ref_col.references is None


def test_sidecar_raw_is_original_mapping() -> None:
    """Sidecar.raw returns the original parsed mapping."""
    raw = _minimal_raw()
    sidecar = Sidecar.from_raw(raw)
    assert sidecar.raw is raw


def test_sidecar_base_format_version() -> None:
    """base_format_version returns SUPPORTED_BASE_FORMAT_VERSION."""
    sidecar = Sidecar.from_raw(_minimal_raw())
    assert sidecar.base_format_version == SUPPORTED_BASE_FORMAT_VERSION


# ---------------------------------------------------------------------------
# Root vs child branch parent field
# ---------------------------------------------------------------------------


def test_root_branch_parent_is_none() -> None:
    """A root branch carries parent: null -> BranchEntry.parent is None."""
    sidecar = Sidecar.from_raw(_minimal_raw())
    assert sidecar.branches()[0].parent is None


def test_child_branch_parent_is_string() -> None:
    """A child branch carries the parent string."""
    sidecar = Sidecar.from_raw(_full_raw())
    child = sidecar.branches()[1]
    assert child.parent == "trunk"


def test_root_branch_forked_at_is_none() -> None:
    """A root branch carries forked_at: null -> BranchEntry.forked_at is None."""
    sidecar = Sidecar.from_raw(_minimal_raw())
    assert sidecar.branches()[0].forked_at is None


def test_non_root_branch_forked_at_parses_integer() -> None:
    """A non-root branch's integer forked_at parses verbatim."""
    raw = _minimal_raw(
        branches=[
            {
                "fork_path": "trunk@surge",
                "parent": "trunk",
                "forked_at": 500,
                "slice_at": 1000,
            }
        ]
    )
    assert Sidecar.from_raw(raw).branches()[0].forked_at == 500


def test_branch_absent_forked_at_key_raises_naming_it() -> None:
    """forked_at is a floor field: an absent key (not null) raises
    SidecarStructureError naming forked_at."""
    raw = _minimal_raw(branches=[{"fork_path": "trunk", "parent": None, "slice_at": 0}])
    with pytest.raises(SidecarStructureError, match="forked_at"):
        Sidecar.from_raw(raw)


@pytest.mark.parametrize("forked_at", [True, "500"])
def test_branch_mistyped_forked_at_raises(forked_at: object) -> None:
    """A boolean or string forked_at raises SidecarStructureError naming it."""
    raw = _minimal_raw(
        branches=[
            {
                "fork_path": "trunk@surge",
                "parent": "trunk",
                "forked_at": forked_at,
                "slice_at": 1000,
            }
        ]
    )
    with pytest.raises(SidecarStructureError, match="forked_at"):
        Sidecar.from_raw(raw)


# ---------------------------------------------------------------------------
# table() and columns() accessors
# ---------------------------------------------------------------------------


def test_table_returns_matching_spec() -> None:
    """table(name) returns the matching TableSpec."""
    sidecar = Sidecar.from_raw(_full_raw())
    spec = sidecar.table("history")
    assert spec.name == "history"


def test_table_unknown_raises_table_not_found() -> None:
    """table(name) raises TableNotFoundError for unknown name."""
    sidecar = Sidecar.from_raw(_minimal_raw())
    with pytest.raises(TableNotFoundError):
        sidecar.table("does_not_exist")


def test_columns_returns_columns_for_known_table() -> None:
    """columns(name) mirrors table(name).columns."""
    sidecar = Sidecar.from_raw(_full_raw())
    cols = sidecar.columns("history")
    assert len(cols) == 2
    assert cols[0].name == "fork_path"


def test_columns_unknown_raises_table_not_found() -> None:
    """columns(name) raises TableNotFoundError for unknown table."""
    sidecar = Sidecar.from_raw(_minimal_raw())
    with pytest.raises(TableNotFoundError):
        sidecar.columns("phantom_table")


def test_duplicate_table_name_resolves_to_first() -> None:
    """Duplicate-named tables resolve to the first match."""
    raw = _minimal_raw()
    raw["tables"] = [
        {
            "name": "history",
            "category": "fixed",
            "columns": [{"name": "col_a", "type": "VARCHAR"}],
            "rows": 10,
        },
        {
            "name": "history",
            "category": "fixed",
            "columns": [{"name": "col_b", "type": "BIGINT"}],
            "rows": 0,
        },
    ]
    sidecar = Sidecar.from_raw(raw)
    spec = sidecar.table("history")
    assert spec.columns[0].name == "col_a"


def test_tables_order_preserved() -> None:
    """tables() preserves sidecar order."""
    sidecar = Sidecar.from_raw(_full_raw())
    names = [t.name for t in sidecar.tables()]
    assert names == ["history", "records__patient", "membership__patient__tags"]


def test_branches_order_preserved() -> None:
    """branches() preserves sidecar order."""
    sidecar = Sidecar.from_raw(_full_raw())
    paths = [b.fork_path for b in sidecar.branches()]
    assert paths == ["trunk", "trunk@branch_a"]


# ---------------------------------------------------------------------------
# Version errors
# ---------------------------------------------------------------------------


def test_unsupported_version_raises_with_found_version() -> None:
    """from_raw raises UnsupportedBaseFormatVersionError(found_version=99) for version 99."""
    raw = _minimal_raw(base_format_version=99)
    with pytest.raises(UnsupportedBaseFormatVersionError) as exc_info:
        Sidecar.from_raw(raw)
    assert exc_info.value.found_version == 99


def test_unsupported_version_found_version_is_int() -> None:
    """The carried found_version is the int 99."""
    raw = _minimal_raw(base_format_version=99)
    with pytest.raises(UnsupportedBaseFormatVersionError) as exc_info:
        Sidecar.from_raw(raw)
    assert isinstance(exc_info.value.found_version, int)
    assert exc_info.value.found_version == 99


# ---------------------------------------------------------------------------
# SidecarStructureError: non-version-5 values of base_format_version
# ---------------------------------------------------------------------------


def test_structure_error_absent_version() -> None:
    """from_raw raises SidecarStructureError when base_format_version is absent."""
    raw: dict[str, object] = {
        "branches": [_TRUNK_BRANCH],
        "tables": [_HISTORY_TABLE],
    }
    with pytest.raises(SidecarStructureError):
        Sidecar.from_raw(raw)


def test_structure_error_float_version() -> None:
    """from_raw raises SidecarStructureError for float 3.0 (not a strict int)."""
    raw = _minimal_raw(base_format_version=3.0)
    with pytest.raises(SidecarStructureError):
        Sidecar.from_raw(raw)


def test_structure_error_bool_version_true() -> None:
    """from_raw raises SidecarStructureError for True (bool must NOT pass as version 1)."""
    raw = _minimal_raw(base_format_version=True)
    with pytest.raises(SidecarStructureError):
        Sidecar.from_raw(raw)


def test_structure_error_bool_version_false() -> None:
    """from_raw raises SidecarStructureError for False (bool is not a strict int here)."""
    raw = _minimal_raw(base_format_version=False)
    with pytest.raises(SidecarStructureError):
        Sidecar.from_raw(raw)


def test_structure_error_string_version() -> None:
    """from_raw raises SidecarStructureError for string '3'."""
    raw = _minimal_raw(base_format_version="3")
    with pytest.raises(SidecarStructureError):
        Sidecar.from_raw(raw)


def test_structure_error_null_version() -> None:
    """from_raw raises SidecarStructureError for null/None."""
    raw = _minimal_raw(base_format_version=None)
    with pytest.raises(SidecarStructureError):
        Sidecar.from_raw(raw)


# ---------------------------------------------------------------------------
# SidecarStructureError: structural floor failures
# ---------------------------------------------------------------------------


def test_structure_error_branches_empty_list() -> None:
    """from_raw raises SidecarStructureError when branches is an empty list."""
    raw = _minimal_raw(branches=[])
    with pytest.raises(SidecarStructureError):
        Sidecar.from_raw(raw)


def test_structure_error_branches_not_a_list() -> None:
    """from_raw raises SidecarStructureError when branches is not a list."""
    raw = _minimal_raw(branches="not-a-list")
    with pytest.raises(SidecarStructureError):
        Sidecar.from_raw(raw)


def test_structure_error_tables_not_a_list() -> None:
    """from_raw raises SidecarStructureError when tables is not a list."""
    raw = _minimal_raw(tables="not-a-list")
    with pytest.raises(SidecarStructureError):
        Sidecar.from_raw(raw)


def test_structure_error_table_missing_columns() -> None:
    """from_raw raises SidecarStructureError when a table is missing columns."""
    raw = _minimal_raw()
    raw["tables"] = [{"name": "history", "category": "fixed", "rows": 0}]
    with pytest.raises(SidecarStructureError):
        Sidecar.from_raw(raw)


def test_structure_error_table_missing_name() -> None:
    """from_raw raises SidecarStructureError when a table is missing name."""
    raw = _minimal_raw()
    raw["tables"] = [
        {"category": "fixed", "columns": [{"name": "x", "type": "VARCHAR"}], "rows": 0}
    ]
    with pytest.raises(SidecarStructureError):
        Sidecar.from_raw(raw)


def test_structure_error_table_missing_category() -> None:
    """from_raw raises SidecarStructureError when a table is missing category."""
    raw = _minimal_raw()
    raw["tables"] = [
        {"name": "history", "columns": [{"name": "x", "type": "VARCHAR"}], "rows": 0}
    ]
    with pytest.raises(SidecarStructureError):
        Sidecar.from_raw(raw)


def test_structure_error_table_non_string_category() -> None:
    """from_raw raises SidecarStructureError when category is not a string."""
    raw = _minimal_raw()
    raw["tables"] = [
        {
            "name": "history",
            "category": 42,
            "columns": [{"name": "x", "type": "VARCHAR"}],
            "rows": 0,
        }
    ]
    with pytest.raises(SidecarStructureError):
        Sidecar.from_raw(raw)


def test_structure_error_table_missing_rows() -> None:
    """from_raw raises SidecarStructureError when a table is missing rows."""
    raw = _minimal_raw()
    raw["tables"] = [
        {
            "name": "history",
            "category": "fixed",
            "columns": [{"name": "x", "type": "VARCHAR"}],
        }
    ]
    with pytest.raises(SidecarStructureError):
        Sidecar.from_raw(raw)


def test_structure_error_column_not_object() -> None:
    """from_raw raises SidecarStructureError when a columns element is not an object."""
    raw = _minimal_raw()
    raw["tables"] = [
        {
            "name": "history",
            "category": "fixed",
            "columns": ["not-an-object"],
            "rows": 0,
        }
    ]
    with pytest.raises(SidecarStructureError):
        Sidecar.from_raw(raw)


def test_structure_error_column_missing_name() -> None:
    """from_raw raises SidecarStructureError when a column is missing name."""
    raw = _minimal_raw()
    raw["tables"] = [
        {
            "name": "history",
            "category": "fixed",
            "columns": [{"type": "VARCHAR"}],
            "rows": 0,
        }
    ]
    with pytest.raises(SidecarStructureError):
        Sidecar.from_raw(raw)


def test_structure_error_column_missing_type() -> None:
    """from_raw raises SidecarStructureError when a column is missing type."""
    raw = _minimal_raw()
    raw["tables"] = [
        {"name": "history", "category": "fixed", "columns": [{"name": "x"}], "rows": 0}
    ]
    with pytest.raises(SidecarStructureError):
        Sidecar.from_raw(raw)


def test_structure_error_branch_missing_fork_path() -> None:
    """from_raw raises SidecarStructureError when a branch is missing fork_path."""
    raw = _minimal_raw()
    raw["branches"] = [{"parent": None, "forked_at": None, "slice_at": 0}]
    with pytest.raises(SidecarStructureError):
        Sidecar.from_raw(raw)


def test_structure_error_branch_missing_slice_at() -> None:
    """from_raw raises SidecarStructureError when a branch is missing slice_at."""
    raw = _minimal_raw()
    raw["branches"] = [{"fork_path": "trunk", "parent": None, "forked_at": None}]
    with pytest.raises(SidecarStructureError):
        Sidecar.from_raw(raw)


def test_structure_error_branch_absent_parent_key() -> None:
    """from_raw raises SidecarStructureError when a branch has no parent key (absent, not null)."""
    raw = _minimal_raw()
    raw["branches"] = [{"fork_path": "trunk", "forked_at": None, "slice_at": 0}]
    with pytest.raises(SidecarStructureError):
        Sidecar.from_raw(raw)


# ---------------------------------------------------------------------------
# Successful opens despite schema-invalid input (C1/C3's job, not the floor's)
# ---------------------------------------------------------------------------


def test_succeeds_with_empty_columns_array() -> None:
    """from_raw SUCCEEDS with columns: [] (schema-invalid, but floor allows it)."""
    raw = _minimal_raw()
    raw["tables"] = [{"name": "history", "category": "fixed", "columns": [], "rows": 0}]
    sidecar = Sidecar.from_raw(raw)
    assert sidecar.columns("history") == ()


def test_bogus_category_raises_structure_error() -> None:
    """from_raw raises SidecarStructureError for an out-of-set category, naming
    the table and the value. The category set is closed at the structural floor,
    not diagnosed as a C1 conformance failure."""
    raw = _minimal_raw()
    raw["tables"] = [
        {
            "name": "history",
            "category": "bogus",
            "columns": [{"name": "x", "type": "VARCHAR"}],
            "rows": 0,
        }
    ]
    with pytest.raises(SidecarStructureError, match="history.*bogus"):
        Sidecar.from_raw(raw)


@pytest.mark.parametrize("category", ["fixed", "records", "membership"])
def test_recognised_categories_parse(category: str) -> None:
    """Each of the three contract table categories still parses successfully."""
    raw = _minimal_raw()
    raw["tables"] = [
        {
            "name": "t",
            "category": category,
            "columns": [{"name": "x", "type": "VARCHAR"}],
            "rows": 0,
        }
    ]
    sidecar = Sidecar.from_raw(raw)
    assert sidecar.table("t").category == category


def test_succeeds_with_missing_record_kind_on_records_table() -> None:
    """from_raw SUCCEEDS with record_kind absent on a records table (C1/C3 enforces)."""
    raw = _minimal_raw()
    raw["tables"] = [
        {
            "name": "records__patient",
            "category": "records",
            "columns": [{"name": "record_id", "type": "VARCHAR"}],
            "rows": 0,
        }
    ]
    sidecar = Sidecar.from_raw(raw)
    assert sidecar.table("records__patient").record_kind is None


def test_succeeds_with_missing_property_on_membership_table() -> None:
    """from_raw SUCCEEDS with property absent on a membership table (C1/C3 enforces)."""
    raw = _minimal_raw()
    raw["tables"] = [
        {
            "name": "membership__patient__tags",
            "category": "membership",
            "record_kind": "patient",
            "columns": [{"name": "record_id", "type": "VARCHAR"}],
            "rows": 0,
        }
    ]
    sidecar = Sidecar.from_raw(raw)
    assert sidecar.table("membership__patient__tags").property is None


# ---------------------------------------------------------------------------
# row_census
# ---------------------------------------------------------------------------

_CENSUS: dict[str, object] = {
    "trunk": {
        "table_rows": {"history": 5678, "records__patient": 100},
        "history_series": {"patient": {"status": {"rows": 412, "records": 50}}},
    }
}


def test_row_census_absent_is_none() -> None:
    """An emit carrying no row_census reads None — the block is optional."""
    assert Sidecar.from_raw(_minimal_raw()).row_census is None


def test_row_census_parses_both_sub_blocks() -> None:
    """A census without sub_type_rows parses, exposing table_rows and
    history_series."""
    census = Sidecar.from_raw(_minimal_raw(row_census=_CENSUS)).row_census
    assert census is not None
    assert census.table_rows == {"history": 5678, "records__patient": 100}
    series = census.history_series["patient"]["status"]
    assert (series.rows, series.records) == (412, 50)


def test_row_census_for_another_branch_is_none() -> None:
    """A census keyed by some other fork_path is not this emit's — reads None."""
    other = {"trunk@branch_a": _CENSUS["trunk"]}
    assert Sidecar.from_raw(_minimal_raw(row_census=other)).row_census is None


def test_row_census_drops_malformed_counts() -> None:
    """Non-integer counts are dropped rather than refusing the parse.

    The block is advisory, so a malformed entry costs a consumer its evidence
    for that one series, never the emit.
    """
    malformed: dict[str, object] = {
        "trunk": {
            "table_rows": {"history": "many", "records__patient": 100},
            "history_series": {
                "patient": {
                    "status": {"rows": 412, "records": True},
                    "ward": {"rows": 7, "records": 3},
                }
            },
        }
    }
    census = Sidecar.from_raw(_minimal_raw(row_census=malformed)).row_census
    assert census is not None
    assert census.table_rows == {"records__patient": 100}
    assert sorted(census.history_series["patient"]) == ["ward"]


# ---------------------------------------------------------------------------
# ColumnSpec / TableSpec documentation-attribute parse floor
# ---------------------------------------------------------------------------


def test_column_documentation_attributes_parse_verbatim_when_well_typed() -> None:
    """Each of the eight optional column attributes parses verbatim when
    correctly typed."""
    raw = _minimal_raw()
    raw["tables"] = [
        {
            "name": "history",
            "category": "fixed",
            "columns": [
                {
                    "name": "x",
                    "type": "VARCHAR",
                    "description": "A test column.",
                    "unit": "ns",
                    "time": "instant",
                    "min": 0,
                    "max": 100,
                    "immutable": True,
                    "required": True,
                    "extra_data": True,
                }
            ],
            "rows": 0,
        }
    ]
    col = Sidecar.from_raw(raw).column("history", "x")
    assert col.description == "A test column."
    assert col.unit == "ns"
    assert col.time == "instant"
    assert col.min == 0
    assert col.max == 100
    assert col.immutable is True
    assert col.required is True
    assert col.extra_data is True


def test_column_documentation_attributes_absent_are_none() -> None:
    """Absent optional column attributes parse as None."""
    col = Sidecar.from_raw(_full_raw()).columns("history")[0]
    assert col.description is None
    assert col.unit is None
    assert col.min is None
    assert col.max is None
    assert col.immutable is None
    assert col.required is None
    assert col.extra_data is None


def test_column_description_non_string_parses_as_none() -> None:
    """A non-string description parses as absent (None), never raises."""
    raw = _minimal_raw()
    raw["tables"] = [
        {
            "name": "history",
            "category": "fixed",
            "columns": [{"name": "x", "type": "VARCHAR", "description": 42}],
            "rows": 0,
        }
    ]
    col = Sidecar.from_raw(raw).column("history", "x")
    assert col.description is None


def test_column_min_boolean_parses_as_none() -> None:
    """A boolean min is excluded from the numeric parse and reads as absent."""
    raw = _minimal_raw()
    raw["tables"] = [
        {
            "name": "history",
            "category": "fixed",
            "columns": [{"name": "x", "type": "VARCHAR", "min": True}],
            "rows": 0,
        }
    ]
    col = Sidecar.from_raw(raw).column("history", "x")
    assert col.min is None


def test_column_immutable_non_bool_parses_as_none() -> None:
    """A non-bool (int) immutable parses as absent (None)."""
    raw = _minimal_raw()
    raw["tables"] = [
        {
            "name": "history",
            "category": "fixed",
            "columns": [{"name": "x", "type": "VARCHAR", "immutable": 1}],
            "rows": 0,
        }
    ]
    col = Sidecar.from_raw(raw).column("history", "x")
    assert col.immutable is None


@pytest.mark.parametrize(
    ("member", "parsed"),
    [({"may_be_emptied": True}, True), ({"may_be_emptied": 1}, None), ({}, None)],
    ids=["true", "mis_typed", "absent"],
)
def test_column_may_be_emptied_parses(
    member: dict[str, object], parsed: bool | None
) -> None:
    """may_be_emptied parses verbatim when a bool; mis-typed or absent, it is
    None."""
    raw = _minimal_raw()
    raw["tables"] = [
        {
            "name": "history",
            "category": "fixed",
            "columns": [{"name": "x", "type": "VARCHAR", **member}],
            "rows": 0,
        }
    ]
    assert Sidecar.from_raw(raw).column("history", "x").may_be_emptied is parsed


def test_table_description_parses_verbatim() -> None:
    """tables[].description parses verbatim when present."""
    raw = _minimal_raw()
    raw["tables"] = [
        {
            "name": "history",
            "category": "fixed",
            "description": "The change log.",
            "columns": [{"name": "x", "type": "VARCHAR"}],
            "rows": 0,
        }
    ]
    assert Sidecar.from_raw(raw).table("history").description == "The change log."


def test_table_description_absent_is_none() -> None:
    """tables[].description parses as None when absent."""
    assert Sidecar.from_raw(_minimal_raw()).table("history").description is None


# ---------------------------------------------------------------------------
# Membership locator (claim 68) — over the spanning fixture
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def spanning_sidecar(tmp_path_factory: pytest.TempPathFactory) -> Sidecar:
    """The spanning fixture's sidecar, written once for the module."""
    dest: Path = tmp_path_factory.mktemp("spanning")
    write_spanning(dest, None)
    with open_emit(dest) as emit:
        return emit.sidecar


def test_membership_table_finds_a_property_containing_double_underscore(
    spanning_sidecar: Sidecar,
) -> None:
    """membership_table selects courier's holders entry by its entry fields."""
    table = spanning_sidecar.membership_table("courier", "capacity__holders")
    assert table.name == "membership__courier__capacity__holders"
    assert table.category == "membership"
    assert table.record_kind == "courier"
    assert table.property == "capacity__holders"


def test_membership_table_absent_pair_raises(spanning_sidecar: Sidecar) -> None:
    """An owner/property pair with no entry raises TableNotFoundError."""
    with pytest.raises(TableNotFoundError, match=r"\(courier, nope\)"):
        spanning_sidecar.membership_table("courier", "nope")


def test_membership_tables_lists_a_kinds_collections_in_sidecar_order(
    spanning_sidecar: Sidecar,
) -> None:
    """customer's collections are its two roles__* entries, sidecar order."""
    tables = spanning_sidecar.membership_tables("customer")
    expected = tuple(
        t
        for t in spanning_sidecar.tables()
        if t.name
        in {"membership__customer__roles__bound", "membership__customer__roles__output"}
    )
    assert tables == expected
    assert [t.property for t in tables] == ["roles__bound", "roles__output"]


def test_membership_tables_empty_for_a_kind_owning_no_collection(
    spanning_sidecar: Sidecar,
) -> None:
    """engine__decision owns no collection."""
    assert spanning_sidecar.membership_tables("engine__decision") == ()


def test_membership_reference_fields_of_the_holders_table(
    spanning_sidecar: Sidecar,
) -> None:
    """The holders table's one reference field is `subject`."""
    table = spanning_sidecar.membership_table("courier", "capacity__holders")
    assert membership_reference_fields(table) == ("subject",)


def test_membership_reference_fields_of_scalar_elements_is_empty(
    spanning_sidecar: Sidecar,
) -> None:
    """A table whose elements are scalars alone, a depot's free list, carries no
    reference field."""
    table = spanning_sidecar.membership_table("depot", "booking__free_list")
    assert membership_reference_fields(table) == ()
