"""Tests for the conformance framework and the structural checks.

C1, C2, C3, C4, C5, C8, C12, C13's structural clauses, C15, `run_check`
and `validate`, judged on the spanning positive fixture and its negative variants
(the session-scoped `base_fixtures` mapping). A clause no `SPANNING_VARIANTS`
entry breaks is exercised by a local `SpanningVariant` of the same spanning
fixture, built into `tmp_path`; the pure column-list helpers
(`_check_c5_table`, `_check_c13_structural`) are exercised directly.
"""

from __future__ import annotations

import copy
import json
from functools import partial
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.branches import SURGE_BRANCH
from _support.capacity_origin_worlds import write_gated_world, write_rate_per_world
from _support.sidecar_builder import Defect

from fabulexa_forge.reader import (
    CheckResult,
    ConformanceReport,
    conformance,
    open_emit,
    run_check,
    validate,
)
from fabulexa_forge.reader._schema import _load_vendored_schema
from fabulexa_forge.reader.conformance import (
    _check_c5_table,
    _check_c13_structural,
)
from fabulexa_forge.reader.sidecar import ColumnSpec

from ._fixtures_build import build_history_series, build_spanning_variant
from ._spanning_variants import (
    SPANNING_VARIANTS,
    SpanningVariant,
    _add_column_defect,
    _append_column,
    _column,
    _database_defect,
    _drop_column_defect,
    _drop_table,
    _execute,
    _set_column,
    _set_path,
    _sidecar_defect,
    _unset_column,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

    from fabulexa_forge.reader import Emit

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_VALIDATE_IDS = (
    "C1",
    "C2",
    "C3",
    "C4",
    "C5",
    "C6",
    "C7",
    "C8",
    "C9",
    "C10",
    "C11",
    "C12",
    "C13",
    "C15",
    "C16",
    "C17",
    "C18",
    "C19",
    "C20",
    "C21",
    "C22",
    "C23",
    "C24",
    "C25",
    "C26",
)
"""The check ids `validate` returns, in order: C1 to C13, then C15 to C26."""


def _check(emit_dir: Path, check_id: str) -> CheckResult:
    """Open the emit at `emit_dir` and run one check on it."""
    with open_emit(emit_dir) as emit:
        return run_check(emit, check_id)


def _failed_checks(emit_dir: Path) -> frozenset[str]:
    """The ids of every check `validate` fails on the emit at `emit_dir`."""
    with open_emit(emit_dir) as emit:
        report = validate(emit)
    return frozenset(r.check for r in report.results if not r.passed)


def _write_variant(tmp_path: Path, variant: SpanningVariant) -> Path:
    """Build a local negative variant of the spanning fixture into tmp_path."""
    dest = tmp_path / variant.defect.name
    dest.mkdir()
    build_spanning_variant(dest, variant)
    return dest


def _assert_variant(
    emit_dir: Path, variant: SpanningVariant, check_id: str, parts: Sequence[str]
) -> None:
    """`validate` fails exactly `variant.fails`, and `check_id`'s result names
    the defect's site with every string of `parts`."""
    assert _failed_checks(emit_dir) == variant.fails
    result = _check(emit_dir, check_id)
    assert result.passed is False
    assert any(all(part in m for part in parts) for m in result.messages), (
        result.messages
    )


def _by_name(name: str) -> SpanningVariant:
    """The SPANNING_VARIANTS entry whose defect is named `name`."""
    return next(v for v in SPANNING_VARIANTS if v.defect.name == name)


def _drop_member(sidecar: dict[str, object], *, member: str) -> dict[str, object]:
    """Remove a top-level member of the sidecar."""
    del sidecar[member]
    return sidecar


def _duplicate_column(
    sidecar: dict[str, object], *, table: str, column: str
) -> dict[str, object]:
    """Append a second copy of `table`.`column`'s entry to `table`."""
    return _append_column(
        sidecar, table=table, entry=copy.deepcopy(_column(sidecar, table, column))
    )


def _append_table(
    sidecar: dict[str, object], *, entry: Mapping[str, object]
) -> dict[str, object]:
    """Append a table entry to the sidecar."""
    tables = sidecar["tables"]
    assert isinstance(tables, list)
    tables.append(dict(entry))
    return sidecar


def _local(defect: Defect, clause: str, *fails: str) -> SpanningVariant:
    """A local SpanningVariant for a clause SPANNING_VARIANTS does not break."""
    return SpanningVariant(defect=defect, clause=clause, fails=frozenset(fails))


# ---------------------------------------------------------------------------
# _load_vendored_schema
# ---------------------------------------------------------------------------


class TestLoadVendoredSchema:
    """_load_vendored_schema returns a cached, usable JSON Schema mapping."""

    def test_returns_mapping_with_schema_key(self) -> None:
        """The returned schema has a $schema key (is a JSON Schema object)."""
        schema = _load_vendored_schema()
        assert "$schema" in schema

    def test_returns_same_object_on_repeated_calls(self) -> None:
        """Repeated calls return the same cached object (identity check)."""
        s1 = _load_vendored_schema()
        s2 = _load_vendored_schema()
        assert s1 is s2

    def test_has_properties_and_required(self) -> None:
        """Schema has properties and required keys."""
        schema = _load_vendored_schema()
        assert "properties" in schema
        assert "required" in schema


# ---------------------------------------------------------------------------
# CheckResult and ConformanceReport
# ---------------------------------------------------------------------------


class TestCheckResult:
    """CheckResult is a frozen dataclass with passed, messages, skips."""

    def test_frozen(self) -> None:
        """CheckResult is immutable."""
        r = CheckResult(check="C1", passed=True, messages=(), skips=())
        with pytest.raises((AttributeError, TypeError)):
            r.passed = False  # type: ignore[misc]


class TestConformanceReport:
    """ConformanceReport.ok is True iff all results passed."""

    def test_ok_all_pass(self) -> None:
        """ok is True when every result passed."""
        results = tuple(
            CheckResult(check=f"C{i}", passed=True, messages=(), skips=())
            for i in range(1, 6)
        )
        report = ConformanceReport(results=results)
        assert report.ok is True

    def test_ok_one_fail(self) -> None:
        """ok is False when any result failed."""
        results = (
            CheckResult(check="C1", passed=True, messages=(), skips=()),
            CheckResult(check="C2", passed=False, messages=("bad",), skips=()),
            CheckResult(check="C3", passed=True, messages=(), skips=()),
            CheckResult(check="C4", passed=True, messages=(), skips=()),
            CheckResult(check="C5", passed=True, messages=(), skips=()),
        )
        report = ConformanceReport(results=results)
        assert report.ok is False


# ---------------------------------------------------------------------------
# C1: schema validation
# ---------------------------------------------------------------------------

_UNKNOWN_TOP_LEVEL_MEMBER = _local(
    _sidecar_defect(
        "c1_unknown_top_level_member",
        partial(_set_path, path=("scenario_note",), value="an author's aside"),
    ),
    "the schema's top level is open: an unknown member validates",
)


_C1_LOCAL_VARIANTS: dict[str, tuple[SpanningVariant, tuple[str, ...]]] = {
    "c1_type_key": (
        _local(
            _sidecar_defect(
                "c1_type_key",
                partial(_set_path, path=("types", "ward", "key"), value="ward"),
                schema_valid=False,
            ),
            "a type's entry is closed and has no key: types.ward carries one",
            "C1",
        ),
        ("'key' was unexpected",),
    ),
    "c1_lifecycle_key": (
        _local(
            _sidecar_defect(
                "c1_lifecycle_key",
                partial(_set_path, path=("lifecycles", "care", "key"), value="care"),
                schema_valid=False,
            ),
            "a lifecycle's entry is closed and has no key: lifecycles.care carries one",
            "C1",
        ),
        ("'key' was unexpected",),
    ),
    "c1_engine_kind_off_the_list": (
        _local(
            _sidecar_defect(
                "c1_engine_kind_off_the_list",
                partial(
                    _set_path,
                    path=("engine_kinds", "engine__team"),
                    value={
                        "role": "dimension",
                        "machinery": False,
                        "collections": [],
                        "description": "A team.",
                    },
                ),
                schema_valid=False,
            ),
            "engine__team is not one of the contract's engine kinds (it has no "
            "records table either, so C3 fails too)",
            "C1",
            "C3",
        ),
        ("'engine__team' is not one of",),
    ),
}


class TestC1:
    """C1: base.json validates against the unmodified vendored schema."""

    def test_passes_on_spanning(self, base_fixtures: dict[str, Path]) -> None:
        """C1 passes on the spanning fixture with no message and no skip."""
        result = _check(base_fixtures["spanning"], "C1")
        assert result.passed is True
        assert result.messages == ()
        assert result.skips == ()

    def test_unknown_top_level_member_validates_without_skip(
        self, tmp_path: Path
    ) -> None:
        """An unknown top-level member validates and records no skip; the
        whole procedure passes."""
        emit_dir = _write_variant(tmp_path, _UNKNOWN_TOP_LEVEL_MEMBER)
        result = _check(emit_dir, "C1")
        assert result.passed is True
        assert result.skips == ()
        assert _failed_checks(emit_dir) == frozenset()

    def test_registry_entry_unknown_member_fails(
        self, base_fixtures: dict[str, Path]
    ) -> None:
        """A registry entry is closed: an unknown member of types.ward fails C1
        naming the member."""
        name = "c1_registry_entry_unknown_member"
        _assert_variant(base_fixtures[name], _by_name(name), "C1", ("colour",))

    @pytest.mark.parametrize("name", sorted(_C1_LOCAL_VARIANTS))
    def test_local_variant_fails_naming_it(self, name: str, tmp_path: Path) -> None:
        """A `key` on a type or a lifecycle, and an engine kind off the
        contract's list, each fail C1 naming the member or the kind."""
        variant, parts = _C1_LOCAL_VARIANTS[name]
        _assert_variant(_write_variant(tmp_path, variant), variant, "C1", parts)


# ---------------------------------------------------------------------------
# C2: catalog matches the sidecar
# ---------------------------------------------------------------------------

_C2_LOCAL_VARIANTS: dict[str, tuple[SpanningVariant, tuple[str, ...]]] = {
    "c2_type_mismatch": (
        _local(
            _sidecar_defect(
                "c2_type_mismatch",
                partial(
                    _set_column,
                    table="records__ward",
                    column="prop__name",
                    members={"type": "BIGINT"},
                ),
            ),
            "the sidecar types records__ward.prop__name BIGINT; the catalog VARCHAR",
            "C2",
        ),
        ("records__ward", "'prop__name'", "type mismatch"),
    ),
    "c2_surplus_catalog_column": (
        _local(
            _database_defect(
                "c2_surplus_catalog_column",
                ('ALTER TABLE "records__ward" ADD COLUMN "prop__extra" VARCHAR',),
            ),
            "the catalog's records__ward carries prop__extra; the sidecar does not",
            "C2",
        ),
        ("records__ward", "surplus column 'prop__extra'"),
    ),
    "c2_duplicate_sidecar_column": (
        _local(
            _sidecar_defect(
                "c2_duplicate_sidecar_column",
                partial(_duplicate_column, table="records__ward", column="prop__name"),
            ),
            "the sidecar declares records__ward.prop__name twice; the catalog once "
            "(the column sets agree, so only the count differs)",
            "C2",
        ),
        ("records__ward", "column count mismatch"),
    ),
}


class TestC2:
    """C2: the DuckDB catalog matches the sidecar."""

    def test_passes_on_spanning(self, base_fixtures: dict[str, Path]) -> None:
        """C2 passes on the spanning fixture."""
        result = _check(base_fixtures["spanning"], "C2")
        assert result.passed is True

    def test_phantom_column_fails_naming_it(
        self, base_fixtures: dict[str, Path]
    ) -> None:
        """A sidecar column the catalog lacks fails C2 naming table and column."""
        name = "c2_phantom_column"
        _assert_variant(
            base_fixtures[name],
            _by_name(name),
            "C2",
            ("records__ward", "'prop__phantom' absent from catalog"),
        )

    def test_row_count_fails(self, base_fixtures: dict[str, Path]) -> None:
        """A declared row count the table does not hold fails C2."""
        name = "c2_row_count"
        _assert_variant(
            base_fixtures[name],
            _by_name(name),
            "C2",
            ("records__ward", "row count mismatch"),
        )

    @pytest.mark.parametrize("name", sorted(_C2_LOCAL_VARIANTS))
    def test_local_variant_fails_naming_site(self, name: str, tmp_path: Path) -> None:
        """Type, surplus-column and cardinality disagreements each fail C2 alone."""
        variant, parts = _C2_LOCAL_VARIANTS[name]
        _assert_variant(_write_variant(tmp_path, variant), variant, "C2", parts)


# ---------------------------------------------------------------------------
# C3: required tables, registry names and reference targets
# ---------------------------------------------------------------------------

_C3_MESSAGE_PARTS: dict[str, tuple[str, ...]] = {
    "c3_name_in_both_registries": ("'engine__queue'", "both types and engine_kinds"),
    "c3_record_kind_not_a_kind": (
        "'membership__patient__presence__claims'",
        "record_kind 'nurse' is not a kind",
    ),
    "c3_engine_owned_mismatch": ("'records__engine__decision'", "engine_owned"),
    "c3_kind_without_records_table": ("kind 'nurse'", "'records__nurse'"),
    "c3_membership_not_collections": ("kind 'patient'", "presence__claims"),
    "c3_references_not_a_kind": (
        "'records__engine__queue'",
        "'prop__ward'",
        "references 'nurse' is not a kind",
    ),
    "c3_references_kinds_not_a_kind": (
        "'membership__ward__capacity__holders'",
        "'member__subject__kind'",
        "references_kinds entry 'nurse'",
    ),
    "c3_references_kind_column_not_next": (
        "'records__engine__queue'",
        "'prop__head'",
        "references_kind_column 'ref_kind__heads'",
    ),
    "c3_ids_of_kind_in_unknown_column": (
        "'membership__engine__queue__waiters'",
        "'elem__eligible'",
        "ids_of_kind_in 'prop__serving'",
    ),
}

_C3_LOCAL_VARIANTS: dict[str, tuple[SpanningVariant, tuple[str, ...]]] = {
    "c3_firings_present": (
        _local(
            Defect(
                name="c3_firings_present",
                sidecar=partial(
                    _append_table,
                    entry={
                        "name": "firings",
                        "category": "fixed",
                        "columns": [{"name": "fork_path", "type": "VARCHAR"}],
                        "rows": 0,
                    },
                ),
                database=partial(
                    _execute,
                    statements=('CREATE TABLE "firings" ("fork_path" VARCHAR)',),
                ),
                schema_valid=False,
            ),
            "a firings table exists (the schema refuses a table named firings, "
            "so C1 fails with C3)",
            "C1",
            "C3",
        ),
        ("fixed tables are ['firings', 'history'], expected ['history']",),
    ),
    "c3_extra_fixed_table": (
        _local(
            Defect(
                name="c3_extra_fixed_table",
                sidecar=partial(
                    _append_table,
                    entry={
                        "name": "ledger",
                        "category": "fixed",
                        "columns": [{"name": "fork_path", "type": "VARCHAR"}],
                        "rows": 0,
                    },
                ),
                database=partial(
                    _execute,
                    statements=('CREATE TABLE "ledger" ("fork_path" VARCHAR)',),
                ),
            ),
            "a second fixed table, ledger, which the schema admits",
            "C3",
        ),
        ("fixed tables are ['history', 'ledger'], expected ['history']",),
    ),
    "c3_history_absent": (
        _local(
            _database_defect(
                "c3_history_absent",
                ('DROP TABLE "history"',),
                partial(_drop_table, table="history"),
            ),
            "the sidecar declares no history table",
            "C3",
        ),
        ("fixed tables are [], expected ['history']",),
    ),
}


class TestC3:
    """C3: required tables, registry names and reference targets."""

    def test_passes_on_spanning(self, base_fixtures: dict[str, Path]) -> None:
        """C3 passes on the spanning fixture."""
        result = _check(base_fixtures["spanning"], "C3")
        assert result.passed is True
        assert result.messages == ()

    @pytest.mark.parametrize("name", sorted(_C3_MESSAGE_PARTS))
    def test_variant_fails_naming_clause_site(
        self, name: str, base_fixtures: dict[str, Path]
    ) -> None:
        """Each C3 clause variant fails C3 with a message naming the clause's
        table and column."""
        _assert_variant(
            base_fixtures[name], _by_name(name), "C3", _C3_MESSAGE_PARTS[name]
        )

    @pytest.mark.parametrize("name", sorted(_C3_LOCAL_VARIANTS))
    def test_local_variant_fails_naming_site(self, name: str, tmp_path: Path) -> None:
        """A firings table, any other second fixed table, or no history table,
        fails C3."""
        variant, parts = _C3_LOCAL_VARIANTS[name]
        _assert_variant(_write_variant(tmp_path, variant), variant, "C3", parts)


# ---------------------------------------------------------------------------
# C4: fixed and membership column lists
# ---------------------------------------------------------------------------

_HISTORY_SURPLUS_COLUMN = _local(
    _add_column_defect("c4_history_surplus_column", "history", "note", "VARCHAR"),
    "history carries a seventh column",
    "C4",
)


class TestC4:
    """C4: history columns 1-6 exactly; every membership table's prefix."""

    def test_passes_on_spanning(self, base_fixtures: dict[str, Path]) -> None:
        """C4 passes on the spanning fixture."""
        result = _check(base_fixtures["spanning"], "C4")
        assert result.passed is True
        assert result.messages == ()

    def test_history_column_type_fails(self, base_fixtures: dict[str, Path]) -> None:
        """A history column of the wrong type fails C4 naming it."""
        name = "c4_history_column_type"
        _assert_variant(
            base_fixtures[name],
            _by_name(name),
            "C4",
            ("table 'history'", "'sim_time'", "type mismatch"),
        )

    def test_membership_without_join_index_fails_naming_table(
        self, base_fixtures: dict[str, Path]
    ) -> None:
        """A membership table lacking join_index at column 5 fails C4 naming
        the table."""
        name = "c4_membership_without_join_index"
        _assert_variant(
            base_fixtures[name],
            _by_name(name),
            "C4",
            ("'membership__patient__presence__claims' col[4]", "'join_index'"),
        )

    def test_history_surplus_column_fails(self, tmp_path: Path) -> None:
        """history carries columns 1..6 and no others."""
        _assert_variant(
            _write_variant(tmp_path, _HISTORY_SURPLUS_COLUMN),
            _HISTORY_SURPLUS_COLUMN,
            "C4",
            ("col[6] 'note'", "no others"),
        )


# ---------------------------------------------------------------------------
# C5: records prefix and reference identity columns
# ---------------------------------------------------------------------------

_C5_MESSAGE_PARTS: dict[str, tuple[str, ...]] = {
    "c5_missing_origin": ("'records__ward' col[8]", "spec='origin'"),
    "c5_origin_misplaced": ("'records__ward' col[8]", "spec='origin'"),
    "c5_missing_record_index": (
        "'records__engine__decision' col[6]",
        "spec='record_index'",
    ),
    "c5_any_kind_identity_out_of_order": (
        "'records__engine__queue' col[13]",
        "'ref_index__head'",
    ),
    "c5_ref_index_without_reference": ("'records__ward' col[16] 'ref_index__name'",),
    "c5_ref_index_wrong_type": (
        "'records__patient' col[15] 'ref_index__ward'",
        "type mismatch",
    ),
    "c5_created_by_column": ("'records__ward' col[16] 'created_by_firing'",),
}


class TestC5:
    """C5: the records prefix, then prop__ columns with their identity siblings."""

    def test_passes_on_spanning(self, base_fixtures: dict[str, Path]) -> None:
        """C5 passes on the spanning fixture (presentation_id, origin columns,
        fixed and any-kind references)."""
        result = _check(base_fixtures["spanning"], "C5")
        assert result.passed is True
        assert result.messages == ()

    @pytest.mark.parametrize("name", sorted(_C5_MESSAGE_PARTS))
    def test_variant_fails_naming_column_and_position(
        self, name: str, base_fixtures: dict[str, Path]
    ) -> None:
        """Each C5 variant fails C5 alone, its message naming table, position
        and column."""
        _assert_variant(
            base_fixtures[name], _by_name(name), "C5", _C5_MESSAGE_PARTS[name]
        )

    def test_passes_on_phantom_column_despite_catalog_mismatch(
        self, base_fixtures: dict[str, Path]
    ) -> None:
        """C5 reads the sidecar alone: a well-formed phantom prop__ column the
        catalog lacks is C2's, not C5's."""
        result = _check(base_fixtures["c2_phantom_column"], "C5")
        assert result.passed is True


def _col(name: str, type_: str = "VARCHAR") -> ColumnSpec:
    return ColumnSpec(
        name=name,
        type=type_,
        references=None,
        history_tracked=None,
        temporal_class=None,
    )


# fork_path, record_id
_HEAD = [_col("fork_path"), _col("record_id")]
# created_sim_time, active, deactivated_at, last_mutation_sim_time
_TAIL = [
    _col("created_sim_time", "BIGINT"),
    _col("active", "BOOLEAN"),
    _col("deactivated_at", "BIGINT"),
    _col("last_mutation_sim_time", "BIGINT"),
]
# record_index, origin, origin_number sit immediately after the (possibly
# presentation_id-shifted) lifecycle prefix, before the property block.
_IDENTITY = [
    _col("record_index", "BIGINT"),
    _col("origin"),
    _col("origin_number", "BIGINT"),
]


def _c5_messages(cols: list[ColumnSpec]) -> list[str]:
    """Run _check_c5_table on one column list; return its failure messages."""
    messages: list[str] = []
    _check_c5_table("records__actor", cols, messages)
    return messages


class TestC5PresentationId:
    """C5 positional contract for the optional projection-minted presentation_id.

    presentation_id is permitted only at index 2 (immediately after record_id),
    where its name and position are pinned but its type is taken from the sidecar.
    Anywhere else it must fail. These exercise _check_c5_table directly because the
    check operates purely on the ordered sidecar ColumnSpec list.
    """

    def test_mechanism_emit_no_presentation_id_passes(self) -> None:
        """A mechanism emit (no presentation_id) still passes — regression guard."""
        cols = _HEAD + _TAIL + _IDENTITY + [_col("prop__name")]
        assert _c5_messages(cols) == []

    def test_bigint_presentation_id_at_index_2_passes(self) -> None:
        """A sequential-strategy emit mints a BIGINT presentation_id at index 2."""
        cols = (
            _HEAD
            + [_col("presentation_id", "BIGINT")]
            + _TAIL
            + _IDENTITY
            + [_col("prop__name")]
        )
        assert _c5_messages(cols) == []

    def test_varchar_presentation_id_at_index_2_passes(self) -> None:
        """A prefixed/uuid-strategy emit mints a VARCHAR presentation_id at index 2."""
        cols = (
            _HEAD
            + [_col("presentation_id", "VARCHAR")]
            + _TAIL
            + _IDENTITY
            + [_col("prop__name")]
        )
        assert _c5_messages(cols) == []

    def test_presentation_id_only_no_props_passes(self) -> None:
        """presentation_id with no scalar properties is a valid minimal projected table."""
        cols = _HEAD + [_col("presentation_id", "BIGINT")] + _TAIL + _IDENTITY
        assert _c5_messages(cols) == []

    def test_misplaced_presentation_id_after_active_fails(self) -> None:
        """presentation_id past index 2 is not consumed and displaces the tail."""
        cols = [
            _col("fork_path"),
            _col("record_id"),
            _col("created_sim_time", "BIGINT"),
            _col("active", "BOOLEAN"),
            _col("presentation_id", "BIGINT"),
            _col("deactivated_at", "BIGINT"),
            _col("last_mutation_sim_time", "BIGINT"),
            *_IDENTITY,
            _col("prop__name"),
        ]
        messages = _c5_messages(cols)
        assert any("presentation_id" in m for m in messages)

    def test_presentation_id_in_property_block_fails(self) -> None:
        """presentation_id after the identity columns lands in the property
        block and fails its block-shape clause."""
        cols = (
            _HEAD
            + _TAIL
            + _IDENTITY
            + [_col("presentation_id", "BIGINT"), _col("prop__name")]
        )
        messages = _c5_messages(cols)
        assert any("presentation_id" in m and "prop__" in m for m in messages)

    def test_presentation_id_table_too_short_fails(self) -> None:
        """presentation_id present but the lifecycle prefix truncated: the
        first absent pinned column is reported missing at its position."""
        cols = _HEAD + [_col("presentation_id", "BIGINT")]
        messages = _c5_messages(cols)
        assert any("col[3]: missing (spec='created_sim_time'" in m for m in messages)


class TestC5DuplicatedRoleColumnInPropertyBlock:
    """A duplicated lifecycle/identity column inside the property block fails
    the block-shape clause (the column classifies as a role other than
    'payload'), not the no-role clause."""

    def test_duplicated_lifecycle_column_fails_block_shape_not_no_role(
        self,
    ) -> None:
        """A second `active` column inside the property block fails, naming
        its classified role rather than 'no records-column taxonomy role'."""
        cols = _HEAD + _TAIL + _IDENTITY + [_col("active", "BOOLEAN")]
        messages = _c5_messages(cols)
        assert any("active" in m and "classifies as 'lifecycle'" in m for m in messages)
        assert not any("matches no records-column taxonomy role" in m for m in messages)

    def test_duplicated_identity_column_fails_block_shape_not_no_role(
        self,
    ) -> None:
        """A second `record_id` column inside the property block fails, naming
        its classified role rather than 'no records-column taxonomy role'."""
        cols = _HEAD + _TAIL + _IDENTITY + [_col("record_id")]
        messages = _c5_messages(cols)
        assert any(
            "record_id" in m and "classifies as 'identity'" in m for m in messages
        )
        assert not any("matches no records-column taxonomy role" in m for m in messages)


# ---------------------------------------------------------------------------
# C12: registry consistency
# ---------------------------------------------------------------------------

_C12_MESSAGE_PARTS: dict[str, tuple[str, ...]] = {
    "c12_role_out_of_enum": ("type 'ward'", "role 'bridge' is outside"),
    "c12_lifecycle_column_missing": (
        "type 'patient' table 'records__patient'",
        "lacks column 'prop__entered__care'",
        "lifecycle_entered",
    ),
    "c12_lifecycle_subject_mismatch": (
        "lifecycle 'care'",
        "subject 'ward' is not a type whose lifecycles name it",
    ),
    "c12_origin_positions_not_dense": (
        "type 'patient'",
        "origin positions [0, 1, 3, 5] are not 0..3",
    ),
    "c12_origin_parent_not_a_type": (
        "type 'patient'",
        "parent 'nurse' is not a type",
    ),
    "c12_link_references_wrong_kind": (
        "type 'patient'",
        "link column 'prop__mother' references 'patient'",
        "parent 'ward'",
    ),
    "c12_link_not_engine_written": (
        "type 'patient' table 'records__patient' column 'prop__mother'",
        "expected 'parent_link'",
    ),
    "c12_capacity_block_missing": (
        "type 'ward' table 'records__ward'",
        "lacks column 'prop__capacity__retiring'",
        "capacity",
    ),
    "c12_booking_block_missing": (
        "type 'ward' table 'records__ward'",
        "lacks column 'prop__booking__slot_interval'",
        "booking_supply",
    ),
    "c12_collections_out_of_order": ("type 'patient'", "collections", "in order"),
    "c12_collection_missing_engine_written": (
        "type 'patient'",
        "'membership__patient__roles__bound' engine_written is None",
        "expected 'roles'",
    ),
    "c12_stray_engine_written": (
        "type 'ward' table 'records__ward' column 'prop__name'",
        "no engine-written column",
    ),
    "c12_author_property_with_double_underscore": (
        "type 'ward' table 'records__ward' column 'prop__bed__count'",
        "contains '__'",
    ),
    "c12_initial_state_not_a_state": (
        "lifecycle 'care'",
        "initial_state 'triage' is not one of its states",
    ),
    "c12_duplicate_state_names": (
        "lifecycle 'care'",
        "state names ['discharged'] are not distinct",
    ),
    "c12_deactivates_record_on_non_terminal": (
        "lifecycle 'care'",
        "state 'waiting'",
        "present exactly on terminal states",
    ),
    "c12_state_domain_out_of_order": (
        "lifecycle 'care'",
        "enum_domains['patient']['state__care']",
        "in order",
    ),
    "c12_engine_kind_engine_written": (
        "engine kind 'engine__queue'",
        "column 'prop__serves' carries engine_written",
    ),
    "c12_lifecycle_column_wrong_type": (
        "type 'patient' table 'records__patient' column 'prop__entered__care'",
        "type is 'DOUBLE', expected BIGINT",
    ),
    "c12_capacity_column_wrong_type": (
        "type 'ward' table 'records__ward' column 'prop__capacity__retiring'",
        "type is 'VARCHAR', expected BOOLEAN",
    ),
    "c12_never_null_column_not_required": (
        "type 'ward' table 'records__ward' column 'prop__capacity__units'",
        "lacks required",
    ),
    "c12_nullable_column_required": (
        "type 'patient' table 'records__patient' column 'prop__state__care'",
        "carries required",
    ),
    "c12_optional_link_required": (
        "type 'patient' table 'records__patient' column 'prop__mother'",
        "carries required",
    ),
    "c12_emptied_on_untracked": (
        "table 'records__ward' column 'prop__name'",
        "carries may_be_emptied but temporal_class is 'constant', not 'tracked'",
    ),
    "c12_emptied_on_engine_written": (
        "table 'records__patient' column 'prop__state__care'",
        "carries may_be_emptied but it carries engine_written 'lifecycle_state'",
    ),
    "c12_emptied_on_engine_kind": (
        "table 'records__engine__queue' column 'prop__head'",
        "carries may_be_emptied but record_kind 'engine__queue' is not a type",
    ),
    "c12_role_kind_not_a_kind": (
        "lifecycle 'care'",
        "'midwife''s kind 'nurse' is not a kind",
    ),
    "c12_bound_kinds_too_few": (
        "table 'membership__patient__roles__bound' column 'member__bound__kind'",
        "references_kinds is ['ward'], expected the kinds ['patient', 'ward']",
    ),
    "c12_bound_kinds_too_many": (
        "table 'membership__patient__roles__bound' column 'member__bound__kind'",
        "references_kinds is ['patient', 'ward'], expected the kinds ['ward']",
    ),
    "c15_machinery_true": (
        "engine kind 'engine__queue'",
        "but machinery is true",
        "the role is null exactly when the kind is machinery",
    ),
}


class TestC12:
    """C12: the vendored registry-consistency procedure, from the sidecar alone."""

    def test_passes_on_spanning(self, base_fixtures: dict[str, Path]) -> None:
        """C12 passes on the spanning fixture with no message and no skip."""
        result = _check(base_fixtures["spanning"], "C12")
        assert result.passed is True
        assert result.messages == ()
        assert result.skips == ()

    def test_every_c12_variant_is_covered(self) -> None:
        """Every C12 variant of SPANNING_VARIANTS has a message expectation, and
        every expectation's variant fails C12 (a C15 variant may break a C12
        clause too)."""
        names = {
            v.defect.name for v in SPANNING_VARIANTS if v.defect.name.startswith("c12_")
        }
        assert names == {n for n in _C12_MESSAGE_PARTS if n.startswith("c12_")}
        assert all("C12" in _by_name(n).fails for n in _C12_MESSAGE_PARTS)

    @pytest.mark.parametrize("name", sorted(_C12_MESSAGE_PARTS))
    def test_variant_fails_naming_site_and_clause(
        self, name: str, base_fixtures: dict[str, Path]
    ) -> None:
        """Each C12 variant fails C12 with a message naming the type, lifecycle
        or engine kind and the clause it breaks."""
        _assert_variant(
            base_fixtures[name], _by_name(name), "C12", _C12_MESSAGE_PARTS[name]
        )


_SERVERS = "records__server"
_OPEN = "prop__capacity__open"

_OPEN_DROPPED = _local(
    _drop_column_defect("c12_open_column_dropped", _SERVERS, _OPEN),
    "a gated type's records table without prop__capacity__open (its history "
    "series now names no column, so C11 fails with C12)",
    "C11",
    "C12",
)
_OPEN_ON_UNGATED = _local(
    _add_column_defect(
        "c12_open_column_on_ungated",
        "records__desk",
        _OPEN,
        "BOOLEAN",
        {
            "engine_written": "capacity",
            "history_tracked": False,
            "temporal_class": "slice_only",
        },
    ),
    "an ungated unit-capacity type carrying prop__capacity__open, NULL on its "
    "rows though never NULL (C24)",
    "C12",
    "C24",
)
_OPEN_ENGINE_WRITTEN = _local(
    _sidecar_defect(
        "c12_open_column_engine_written",
        partial(
            _set_column,
            table=_SERVERS,
            column=_OPEN,
            members={"engine_written": "booking_supply"},
        ),
    ),
    "prop__capacity__open carrying an engine_written other than 'capacity'",
    "C12",
)


_LINK_NOT_REQUIRED = _local(
    _sidecar_defect(
        "c12_link_not_required",
        partial(
            _unset_column,
            table="records__trip",
            column="prop__rider",
            member="required",
        ),
    ),
    "a parent link every origin entry declares, without required",
    "C12",
)
_EMPTIED_ALLOWED = _local(
    _sidecar_defect(
        "c12_emptied_allowed",
        partial(
            _set_column,
            table="records__actor",
            column="prop__status",
            members={"may_be_emptied": True},
        ),
    ),
    "a tracked, optional author property may carry may_be_emptied",
)
_EMPTIED_ON_REQUIRED = _local(
    _sidecar_defect(
        "c12_emptied_on_required",
        partial(
            _set_column,
            table="records__actor",
            column="prop__status",
            members={"may_be_emptied": True, "required": True},
        ),
    ),
    "a tracked, required author property carrying may_be_emptied",
    "C12",
)


def _write_world_variant(
    tmp_path: Path, write_world: Callable[[Path], None], defect: Defect | None
) -> Path:
    """Write the world `write_world` builds into tmp_path, then apply
    `defect` to its written `base.json` and `run.duckdb`.

    Returns:
        The emit directory.
    """
    dest = tmp_path / write_world.__name__
    dest.mkdir()
    write_world(dest)
    if defect is None:
        return dest
    if defect.sidecar is not None:
        sidecar_path = dest / "base.json"
        sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
        sidecar_path.write_text(
            json.dumps(defect.sidecar(sidecar), sort_keys=True), encoding="utf-8"
        )
    if defect.database is not None:
        conn = duckdb.connect(str(dest / "run.duckdb"))
        try:
            defect.database(conn)
        finally:
            conn.close()
    return dest


class TestC12CapacityAndOrigins:
    """C12 over the gated-capacity and `rate_per` worlds: prop__capacity__open
    is expected exactly on a gated unit-capacity type, by presence and value."""

    @pytest.mark.parametrize("write_world", [write_gated_world, write_rate_per_world])
    def test_world_passes(
        self, tmp_path: Path, write_world: Callable[[Path], None]
    ) -> None:
        """The gated world (a gated and an ungated unit-capacity type) and the
        rate_per world pass C12 with no message."""
        result = _check(_write_world_variant(tmp_path, write_world, None), "C12")
        assert (result.passed, result.messages) == (True, ())

    @pytest.mark.parametrize(
        ("variant", "parts"),
        [
            pytest.param(
                _OPEN_DROPPED,
                (
                    "type 'server' table 'records__server'",
                    "lacks column 'prop__capacity__open'",
                    "'capacity'",
                ),
                id="dropped",
                marks=pytest.mark.nonconformant_emit(
                    checks={"C11", "C12"},
                    reason="a gated type lacks its open column, whose history stays",
                ),
            ),
            pytest.param(
                _OPEN_ON_UNGATED,
                (
                    "type 'desk' table 'records__desk' column 'prop__capacity__open'",
                    "no engine-written column of the type",
                ),
                id="on_ungated",
                marks=pytest.mark.nonconformant_emit(
                    checks={"C12", "C24"},
                    reason="an ungated type carries the open column",
                ),
            ),
            pytest.param(
                _OPEN_ENGINE_WRITTEN,
                (
                    "type 'server' table 'records__server' column "
                    "'prop__capacity__open'",
                    "expected 'capacity'",
                ),
                id="engine_written",
                marks=pytest.mark.nonconformant_emit(
                    checks={"C12"},
                    reason="the open column has the wrong engine_written",
                ),
            ),
        ],
    )
    def test_gated_world_variant_fails_naming_the_column(
        self, tmp_path: Path, variant: SpanningVariant, parts: Sequence[str]
    ) -> None:
        """Each variant of the gated world fails exactly its declared checks,
        C12's message naming the type, table and prop__capacity__open."""
        dest = _write_world_variant(tmp_path, write_gated_world, variant.defect)
        _assert_variant(dest, variant, "C12", parts)

    @pytest.mark.nonconformant_emit(
        checks={"C12"}, reason="a link every origin declares is not required"
    )
    def test_link_of_every_origin_without_required_fails(self, tmp_path: Path) -> None:
        """trip's one origin declares the link rider, so prop__rider without
        `required` fails C12 naming it."""
        dest = _write_world_variant(
            tmp_path, write_rate_per_world, _LINK_NOT_REQUIRED.defect
        )
        _assert_variant(
            dest,
            _LINK_NOT_REQUIRED,
            "C12",
            (
                "type 'trip' table 'records__trip' column 'prop__rider'",
                "lacks required",
            ),
        )


class TestC12Emptied:
    """C12's may_be_emptied clause on the history_series world's tracked author
    property, where nothing but the mark's own clause can fail."""

    def test_mark_on_optional_tracked_property_passes(self, tmp_path: Path) -> None:
        """The mark on a tracked, optional property of a type conforms."""
        dest = _write_world_variant(
            tmp_path, build_history_series, _EMPTIED_ALLOWED.defect
        )
        assert _failed_checks(dest) == frozenset()

    @pytest.mark.nonconformant_emit(
        checks={"C12"}, reason="a required column carries may_be_emptied"
    )
    def test_mark_on_required_property_fails(self, tmp_path: Path) -> None:
        """The mark beside `required` fails C12 naming table and column."""
        dest = _write_world_variant(
            tmp_path, build_history_series, _EMPTIED_ON_REQUIRED.defect
        )
        _assert_variant(
            dest,
            _EMPTIED_ON_REQUIRED,
            "C12",
            (
                "table 'records__actor' column 'prop__status'",
                "carries may_be_emptied but it carries required",
            ),
        )


# ---------------------------------------------------------------------------
# C13 structural clauses
# ---------------------------------------------------------------------------


def _c13_messages(col: ColumnSpec) -> list[str]:
    """Run _check_c13_structural for one column; return its failure messages."""
    messages: list[str] = []
    _check_c13_structural("records__actor", col, messages)
    return messages


class TestC13Structural:
    """_check_c13_structural's four clauses, exercised directly per the design
    doc: (history_tracked present) == (temporal_class present); a present
    temporal_class is one of the three declared values; 'tracked' implies
    history_tracked True; 'slice_only' implies history_tracked False."""

    def test_conformant_tracked_column_passes(self) -> None:
        """A properly paired 'tracked' column passes all four clauses."""
        col = ColumnSpec(
            name="prop__name",
            type="VARCHAR",
            references=None,
            history_tracked=True,
            temporal_class="tracked",
        )
        assert _c13_messages(col) == []

    def test_conformant_constant_column_passes(self) -> None:
        """A properly paired 'constant' column passes (no implication applies)."""
        col = ColumnSpec(
            name="prop__doctor_id",
            type="VARCHAR",
            references=None,
            history_tracked=False,
            temporal_class="constant",
        )
        assert _c13_messages(col) == []

    def test_conformant_slice_only_column_passes(self) -> None:
        """A properly paired 'slice_only' column passes all four clauses."""
        col = ColumnSpec(
            name="prop__status",
            type="VARCHAR",
            references=None,
            history_tracked=False,
            temporal_class="slice_only",
        )
        assert _c13_messages(col) == []

    def test_history_tracked_present_temporal_class_absent_fails(self) -> None:
        """Clause 1 (pairing): history_tracked present with no temporal_class fails."""
        col = ColumnSpec(
            name="prop__name",
            type="VARCHAR",
            references=None,
            history_tracked=True,
            temporal_class=None,
        )
        messages = _c13_messages(col)
        assert any("history_tracked present" in m for m in messages)

    def test_temporal_class_present_history_tracked_absent_fails(self) -> None:
        """Clause 1 (pairing), other direction: temporal_class with no
        history_tracked fails."""
        col = ColumnSpec(
            name="prop__name",
            type="VARCHAR",
            references=None,
            history_tracked=None,
            temporal_class="tracked",
        )
        messages = _c13_messages(col)
        assert any("history_tracked present" in m for m in messages)

    def test_out_of_enum_temporal_class_fails(self) -> None:
        """Clause 2 (enum): a declared value outside the three-value enum fails."""
        col = ColumnSpec(
            name="prop__name",
            type="VARCHAR",
            references=None,
            history_tracked=True,
            temporal_class="bogus",
        )
        messages = _c13_messages(col)
        assert any("outside" in m for m in messages)

    def test_tracked_requires_history_tracked_true(self) -> None:
        """Clause 3: temporal_class='tracked' requires history_tracked=True."""
        col = ColumnSpec(
            name="prop__name",
            type="VARCHAR",
            references=None,
            history_tracked=False,
            temporal_class="tracked",
        )
        messages = _c13_messages(col)
        assert any("'tracked' requires" in m for m in messages)

    def test_slice_only_requires_history_tracked_false(self) -> None:
        """Clause 4: temporal_class='slice_only' requires history_tracked=False."""
        col = ColumnSpec(
            name="prop__name",
            type="VARCHAR",
            references=None,
            history_tracked=True,
            temporal_class="slice_only",
        )
        messages = _c13_messages(col)
        assert any("'slice_only' requires" in m for m in messages)


_C13_ATTRIBUTE_SITES: dict[str, str] = {
    "c13_attribute_on_origin": "records__ward.origin:",
    "c13_attribute_on_origin_number": "records__ward.origin_number:",
    "c13_attribute_on_ref_kind": "records__engine__queue.ref_kind__head:",
    "c13_attribute_on_ref_index": "records__patient.ref_index__ward:",
    "c13_attribute_on_join_index": "membership__ward__capacity__holders.join_index:",
}


class TestC13AttributeAbsence:
    """C13: origin, origin_number, ref_kind__, ref_index__ and membership
    join_index carry neither temporal attribute."""

    @pytest.mark.parametrize("name", sorted(_C13_ATTRIBUTE_SITES))
    def test_variant_fails_naming_column(
        self, name: str, base_fixtures: dict[str, Path]
    ) -> None:
        """Each attribute variant fails C13 naming table and column."""
        _assert_variant(
            base_fixtures[name],
            _by_name(name),
            "C13",
            (_C13_ATTRIBUTE_SITES[name], "must carry neither"),
        )


# ---------------------------------------------------------------------------
# C8: branch enumeration
# ---------------------------------------------------------------------------

_TWO_BRANCHES = _local(
    _sidecar_defect(
        "c8_two_branches",
        partial(
            _set_path,
            path=("branches",),
            value=[
                {
                    "fork_path": "trunk",
                    "parent": None,
                    "forked_at": None,
                    "slice_at": 100,
                    "replication": "",
                },
                {
                    "fork_path": "trunk/a",
                    "parent": "trunk",
                    "forked_at": 50,
                    "slice_at": 100,
                    "replication": "",
                },
            ],
        ),
        schema_valid=False,
    ),
    "branches carries two entries (the schema pins one, so C1 fails with C8)",
    "C1",
    "C8",
)


def _set_sole_branch(
    sidecar: dict[str, object], *, members: Mapping[str, object]
) -> dict[str, object]:
    """Set members of the sidecar's sole `branches` entry."""
    branches = sidecar["branches"]
    assert isinstance(branches, list)
    branches[0].update(members)
    return sidecar


def _rebranch_rows(conn: duckdb.DuckDBPyConnection, *, fork_path: str) -> None:
    """Move every row of every table carrying `fork_path` onto `fork_path`."""
    tables = conn.execute(
        "SELECT table_name FROM information_schema.columns "
        "WHERE column_name = 'fork_path'"
    ).fetchall()
    for (table,) in tables:
        conn.execute(f'UPDATE "{table}" SET fork_path = ?', [fork_path])


def _surge_variant(
    name: str, clause: str, *fails: str, **members: object
) -> SpanningVariant:
    """The spanning fixture moved onto the non-root `SURGE_BRANCH` (sidecar and
    rows), with `members` overriding its branch entry."""
    return _local(
        Defect(
            name=name,
            sidecar=partial(
                _set_path, path=("branches",), value=[{**SURGE_BRANCH, **members}]
            ),
            database=partial(_rebranch_rows, fork_path=str(SURGE_BRANCH["fork_path"])),
        ),
        clause,
        *fails,
    )


_NON_ROOT = _surge_variant(
    "c8_non_root", "a non-root branch forked before its slice conforms"
)
_FORKED_AT_SLICE = _surge_variant(
    "c8_forked_at_slice",
    "a non-root branch sliced at its fork instant conforms",
    forked_at=1000,
)
_NON_ROOT_NULL = _surge_variant(
    "c8_non_root_null_forked_at",
    "a non-root branch with a null forked_at (schema-valid; C8's pairing clause)",
    "C8",
    forked_at=None,
)
_FORKED_AFTER_SLICE = _surge_variant(
    "c8_forked_after_slice",
    "a branch forked after its slice (schema-valid; C8's ordering clause)",
    "C8",
    forked_at=1200,
)
_ROOT_INTEGER = _local(
    _sidecar_defect(
        "c8_root_integer_forked_at",
        partial(_set_sole_branch, members={"forked_at": 50}),
    ),
    "a root branch with an integer forked_at (schema-valid; C8's pairing clause)",
    "C8",
)


def _set_row_counts(
    sidecar: dict[str, object], *, rows: Mapping[str, int]
) -> dict[str, object]:
    """Set every table entry's `rows`: its count in `rows`, else 0."""
    tables = sidecar["tables"]
    assert isinstance(tables, list)
    for table in tables:
        table["rows"] = rows.get(table["name"], 0)
    return sidecar


def _empty_tables(
    conn: duckdb.DuckDBPyConnection, *, kept_fork_path: str | None
) -> None:
    """Delete every row of every table; with `kept_fork_path`, all but ward
    b02's one `capacity__units` history row, moved onto that fork_path."""
    for (table,) in conn.execute("SHOW TABLES").fetchall():
        if table == "history" and kept_fork_path is not None:
            conn.execute(
                "DELETE FROM history WHERE NOT "
                "(record_id = 'b02' AND property = 'capacity__units')"
            )
            conn.execute("UPDATE history SET fork_path = ?", [kept_fork_path])
        else:
            conn.execute(f'DELETE FROM "{table}"')


_NO_ROW = _local(
    Defect(
        name="c8_no_row",
        sidecar=partial(_set_row_counts, rows={}),
        database=partial(_empty_tables, kept_fork_path=None),
    ),
    "an emit with no row in any table conforms",
)
_ONE_FOREIGN_ROW = _local(
    Defect(
        name="c8_one_foreign_row",
        sidecar=partial(_set_row_counts, rows={"history": 1}),
        database=partial(_empty_tables, kept_fork_path="elsewhere"),
    ),
    "the emit's only row is on a fork_path the sidecar does not declare",
    "C8",
)


class TestC8:
    """C8: exactly one branch; each branch's start is consistent; every
    fork_path in the data is that branch's."""

    def test_passes_on_spanning(self, base_fixtures: dict[str, Path]) -> None:
        """C8 passes on the spanning fixture (single trunk branch)."""
        result = _check(base_fixtures["spanning"], "C8")
        assert result.passed is True

    def test_foreign_fork_path_fails(self, base_fixtures: dict[str, Path]) -> None:
        """A row on a fork_path other than the sole branch's fails C8 naming it."""
        name = "c8_foreign_fork_path"
        _assert_variant(
            base_fixtures[name], _by_name(name), "C8", ("'elsewhere'", "not in sidecar")
        )

    def test_no_row_in_any_table_passes(self, tmp_path: Path) -> None:
        """An emit whose every table is empty passes every check: the branch
        needs no row."""
        assert _failed_checks(_write_variant(tmp_path, _NO_ROW)) == frozenset()

    def test_only_row_on_undeclared_fork_path_fails(self, tmp_path: Path) -> None:
        """One row on an undeclared fork_path in an otherwise empty emit fails
        C8 with that fork_path's message alone: the declared branch's having
        no row adds none."""
        emit_dir = _write_variant(tmp_path, _ONE_FOREIGN_ROW)
        _assert_variant(
            emit_dir, _ONE_FOREIGN_ROW, "C8", ("'elsewhere'", "not in sidecar")
        )
        assert len(_check(emit_dir, "C8").messages) == 1

    def test_two_branches_fails(self, tmp_path: Path) -> None:
        """An emit whose branches has two entries fails C8."""
        _assert_variant(
            _write_variant(tmp_path, _TWO_BRANCHES), _TWO_BRANCHES, "C8", ("exactly 1",)
        )

    @pytest.mark.parametrize(
        "variant", [_NON_ROOT, _FORKED_AT_SLICE], ids=lambda v: v.defect.name
    )
    def test_non_root_branch_start_passes(
        self, variant: SpanningVariant, tmp_path: Path
    ) -> None:
        """A non-root branch forked at or before its slice validates clean: C8
        passes, and so does every other check (C1 included)."""
        emit_dir = _write_variant(tmp_path, variant)
        assert _failed_checks(emit_dir) == frozenset()

    def test_non_root_null_forked_at_fails(self, tmp_path: Path) -> None:
        """A non-root branch with a null forked_at fails C8 alone, naming the
        pairing clause."""
        _assert_variant(
            _write_variant(tmp_path, _NON_ROOT_NULL),
            _NON_ROOT_NULL,
            "C8",
            ("'trunk@surge'", "null exactly on a root branch"),
        )

    def test_root_integer_forked_at_fails(self, tmp_path: Path) -> None:
        """A root branch with an integer forked_at fails C8 alone, naming the
        pairing clause."""
        _assert_variant(
            _write_variant(tmp_path, _ROOT_INTEGER),
            _ROOT_INTEGER,
            "C8",
            ("'trunk'", "forked_at 50", "null exactly on a root branch"),
        )

    def test_forked_after_slice_fails(self, tmp_path: Path) -> None:
        """A branch whose forked_at exceeds its slice_at fails C8 alone, naming
        both instants."""
        _assert_variant(
            _write_variant(tmp_path, _FORKED_AFTER_SLICE),
            _FORKED_AFTER_SLICE,
            "C8",
            ("forked_at 1200", "exceeds slice_at 1000"),
        )


# ---------------------------------------------------------------------------
# C15: surface consistency
# ---------------------------------------------------------------------------

_C15_MESSAGE_PARTS: dict[str, tuple[str, ...]] = {
    "c15_machinery_true": ("'engine__queue' is machinery",),
    "c15_hidden_column": ("'records__ward.prop__name' carries 'hidden'",),
    "c15_surface_not_published": ("got 'authoring'",),
    "c15_projection_block": ("'projection' block",),
    "c15_rule_docs_block": ("'rule_docs' block",),
}

_SURFACE_ABSENT = _local(
    _sidecar_defect(
        "c15_surface_absent",
        partial(_drop_member, member="surface"),
        schema_valid=False,
    ),
    "the sidecar carries no surface (the schema requires it, so C1 fails with C15)",
    "C1",
    "C15",
)


class TestC15:
    """C15: published surface; no projection or rule_docs; no machinery; no hidden."""

    def test_passes_on_spanning(self, base_fixtures: dict[str, Path]) -> None:
        """C15 passes on the spanning fixture with no skip."""
        result = _check(base_fixtures["spanning"], "C15")
        assert result.passed is True
        assert result.skips == ()

    @pytest.mark.parametrize("name", sorted(_C15_MESSAGE_PARTS))
    def test_variant_fails_naming_clause(
        self, name: str, base_fixtures: dict[str, Path]
    ) -> None:
        """Each C15 variant fails C15 (and C1, whose schema refuses it too)."""
        _assert_variant(
            base_fixtures[name], _by_name(name), "C15", _C15_MESSAGE_PARTS[name]
        )

    def test_absent_surface_fails(self, tmp_path: Path) -> None:
        """An absent surface fails C15, flagged as absent."""
        _assert_variant(
            _write_variant(tmp_path, _SURFACE_ABSENT),
            _SURFACE_ABSENT,
            "C15",
            ("(field absent)",),
        )


# ---------------------------------------------------------------------------
# validate
# ---------------------------------------------------------------------------


class TestValidate:
    """validate never raises a conformance failure; one result per check, in order."""

    def test_spanning_report_ids_in_order(self, base_fixtures: dict[str, Path]) -> None:
        """validate returns one result per check, in check-id order."""
        with open_emit(base_fixtures["spanning"]) as emit:
            report = validate(emit)
        assert tuple(r.check for r in report.results) == _VALIDATE_IDS

    def test_returns_twenty_five_results_c1_to_c26_without_c14(
        self, base_fixtures: dict[str, Path]
    ) -> None:
        """validate returns twenty-five results: C1 to C13, then C15 to C26."""
        with open_emit(base_fixtures["spanning"]) as emit:
            ids = [r.check for r in validate(emit).results]
        assert len(ids) == 25
        assert ids == [f"C{n}" for n in range(1, 27) if n != 14]

    def test_spanning_is_ok(self, base_fixtures: dict[str, Path]) -> None:
        """The spanning fixture's report is ok."""
        with open_emit(base_fixtures["spanning"]) as emit:
            assert validate(emit).ok is True

    @pytest.mark.parametrize("name", [v.defect.name for v in SPANNING_VARIANTS])
    def test_variant_reports_without_raising(
        self, name: str, base_fixtures: dict[str, Path]
    ) -> None:
        """Every variant yields a full, not-ok report rather than raising."""
        with open_emit(base_fixtures[name]) as emit:
            report = validate(emit)
        assert tuple(r.check for r in report.results) == _VALIDATE_IDS
        assert report.ok is False


# ---------------------------------------------------------------------------
# run_check
# ---------------------------------------------------------------------------


class TestRunCheck:
    """run_check runs one defined check, self-contained."""

    @pytest.mark.parametrize("check_id", ["C99", "C14"])
    def test_undefined_id_raises_value_error(
        self, check_id: str, base_fixtures: dict[str, Path]
    ) -> None:
        """An id that names no defined check ("C14" included) is a ValueError."""
        with open_emit(base_fixtures["spanning"]) as emit:
            with pytest.raises(ValueError, match=check_id):
                run_check(emit, check_id)

    @pytest.mark.parametrize(
        "name",
        [
            "spanning",
            "c2_phantom_column",
            "c4_history_column_type",
            "c12_lifecycle_column_missing",
        ],
    )
    def test_matches_validate(self, name: str, base_fixtures: dict[str, Path]) -> None:
        """Each check run alone returns exactly the result validate reports."""
        with open_emit(base_fixtures[name]) as emit:
            report = validate(emit)
            singles = tuple(run_check(emit, r.check) for r in report.results)
        assert singles == report.results


# ---------------------------------------------------------------------------
# DuckDB's filter pushdown around each check
# ---------------------------------------------------------------------------

_FOUND_SETTINGS = ("", "join_order,statistics_propagation")
"""The `disabled_optimizers` a connection may hold before a check runs."""


def _disabled_optimizers(emit: Emit) -> str:
    """The connection's `disabled_optimizers` setting."""
    return str(emit.query("SELECT current_setting('disabled_optimizers')", ())[0][0])


@pytest.mark.parametrize("found", _FOUND_SETTINGS)
class TestFilterPushdownSetting:
    """run_check turns DuckDB's filter pushdown off around every check that
    tests a stored column for NULL, and restores the setting it found.

    A test that stands a check in ends the stand-in within its body: the
    conformance sweep validates the session emit after the body, with the
    checks then in `_CHECKS`, when the test is the one that built it."""

    def test_off_for_every_check_but_c6_and_c13(
        self, found: str, spanning_emit: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """C6 and C13 run under the setting found; every other check with
        filter_pushdown added to it. After each check it is as before."""
        seen: dict[str, set[str]] = {}

        def _record(emit: Emit, *, check_id: str) -> CheckResult:
            names = _disabled_optimizers(emit).split(",")
            seen[check_id] = {name for name in names if name}
            return CheckResult(check=check_id, passed=True, messages=(), skips=())

        with monkeypatch.context() as patch, open_emit(spanning_emit) as emit:
            for check_id in _VALIDATE_IDS:
                patch.setitem(
                    conformance._CHECKS, check_id, partial(_record, check_id=check_id)
                )
            emit.query(f"SET disabled_optimizers = '{found}'", ())
            for check_id in _VALIDATE_IDS:
                run_check(emit, check_id)
                assert _disabled_optimizers(emit) == found
        kept = {name for name in found.split(",") if name}
        assert seen == {
            check_id: kept if check_id in ("C6", "C13") else kept | {"filter_pushdown"}
            for check_id in _VALIDATE_IDS
        }

    def test_restored_after_a_check_raises(
        self, found: str, spanning_emit: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A check that raises leaves the setting as it was found."""

        def _raise(emit: Emit) -> CheckResult:
            raise RuntimeError(f"disabled: {_disabled_optimizers(emit)}")

        with monkeypatch.context() as patch, open_emit(spanning_emit) as emit:
            patch.setitem(conformance._CHECKS, "C7", _raise)
            emit.query(f"SET disabled_optimizers = '{found}'", ())
            with pytest.raises(RuntimeError, match="filter_pushdown"):
                run_check(emit, "C7")
            assert _disabled_optimizers(emit) == found

    def test_validate_leaves_the_setting(self, found: str, spanning_emit: Path) -> None:
        """A whole validate leaves the setting as it was found."""
        with open_emit(spanning_emit) as emit:
            emit.query(f"SET disabled_optimizers = '{found}'", ())
            assert validate(emit).ok is True
            assert _disabled_optimizers(emit) == found
