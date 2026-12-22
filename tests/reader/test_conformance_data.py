"""Tests for the conformance data checks and the CSV-text codec.

C6, C7, C9, C10, C11, C13's genesis clause, C16 to C26 and the catalog-probe
rule, judged on the spanning positive fixture and its negative variants (the
session-scoped `base_fixtures` mapping). A clause no `SPANNING_VARIANTS` entry
breaks is exercised by a local `SpanningVariant` of the same spanning fixture,
built into `tmp_path` with the helpers `test_conformance_structural` judges
its own variants by. A column the sidecar does not declare, and a stored column
emptied by UPDATE, are judged at the end. `to_csv_text` is exercised directly.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.capacity_origin_worlds import MINUTE, write_rate_per_world
from _support.emit_rows import history_row, structural_row
from _support.sidecar_builder import (
    Defect,
    OriginDecl,
    TypeDecl,
    enum_options,
    key_space,
    partition_key,
    prop_column,
    write_emit,
)

from fabulexa_forge.reader import conformance, open_emit
from fabulexa_forge.reader.conformance import (
    _ENGINE_WAITER_READ,
    _HOLDERS_READ,
    _WAITERS_READ,
    _without_filter_pushdown,
    hold_breaks_sql,
    hold_rows_sql,
    holder_records_sql,
    presentation_breaks_sql,
    presentation_key_scope,
    to_csv_text,
    validate,
)

from ._fixtures_build import (
    build_level_series,
    build_spanning_bindings,
    build_spanning_requests,
)
from ._spanning_variants import (
    _NURSE_TYPE,
    _append_column,
    _database_defect,
    _drop_column,
    _drop_column_defect,
    _role_name_defect,
    _set_column,
    _set_path,
    _set_table,
    _shift_rows,
    _sidecar_defect,
)
from .test_conformance_structural import (
    _assert_variant,
    _by_name,
    _check,
    _drop_member,
    _failed_checks,
    _local,
    _write_variant,
    _write_world_variant,
)

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.reader.conformance import CheckResult

    from ._spanning_variants import SpanningVariant

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _untrack_every_column(sidecar: dict[str, object]) -> dict[str, object]:
    """Declare every history-tracked column constant (no tracked column left)."""
    tables = sidecar["tables"]
    assert isinstance(tables, list)
    for table in tables:
        for column in table["columns"]:
            if column.get("history_tracked") is True:
                column.update({"history_tracked": False, "temporal_class": "constant"})
    return sidecar


def _write_bindings(tmp_path: Path, variant: SpanningVariant | None) -> Path:
    """Build the spanning fixture with a decision's bindings into tmp_path,
    with the variant's defect if any."""
    dest = tmp_path / "bindings"
    dest.mkdir()
    build_spanning_bindings(dest, None if variant is None else variant.defect)
    return dest


def _assert_passes_clean(emit_dir: Path, check_id: str) -> None:
    """`check_id` passes on the emit at `emit_dir` with no message and no skip."""
    result = _check(emit_dir, check_id)
    assert result.passed is True, result.messages
    assert result.messages == ()
    assert result.skips == ()


# ---------------------------------------------------------------------------
# to_csv_text codec tests
# ---------------------------------------------------------------------------


def test_to_csv_text_bigint() -> None:
    """BIGINT value is encoded as str(int)."""
    assert to_csv_text(42, "BIGINT") == "42"
    assert to_csv_text(0, "BIGINT") == "0"
    assert to_csv_text(-100, "BIGINT") == "-100"


def test_to_csv_text_double() -> None:
    """DOUBLE value is encoded as repr(float)."""
    assert to_csv_text(3.14, "DOUBLE") == repr(3.14)
    assert to_csv_text(0.0, "DOUBLE") == repr(0.0)


def test_to_csv_text_boolean_true() -> None:
    """BOOLEAN True encodes to 'true' (lowercase)."""
    assert to_csv_text(True, "BOOLEAN") == "true"


def test_to_csv_text_boolean_false() -> None:
    """BOOLEAN False encodes to 'false' (lowercase)."""
    assert to_csv_text(False, "BOOLEAN") == "false"


def test_to_csv_text_varchar_identity() -> None:
    """VARCHAR value is returned as-is (identity)."""
    assert to_csv_text("hello", "VARCHAR") == "hello"
    assert to_csv_text("", "VARCHAR") == ""


def test_to_csv_text_blob_raises() -> None:
    """BLOB (or other unsupported) type raises ValueError."""
    with pytest.raises(ValueError, match="BLOB"):
        to_csv_text(b"\x00\x01", "BLOB")


def test_to_csv_text_unknown_type_raises() -> None:
    """Unknown type raises ValueError."""
    with pytest.raises(ValueError):
        to_csv_text(42, "INTEGER")


# ---------------------------------------------------------------------------
# C6: history round-trip
# ---------------------------------------------------------------------------

_C6_MESSAGE_PARTS: dict[str, tuple[str, ...]] = {
    "c6_any_kind_history_mismatch": (
        "kind='engine__queue'",
        "record_id='c01'",
        "property='head'",
        "'patient:a02' != encoded='patient:a03'",
    ),
    "c6_fixed_history_mismatch": (
        "kind='ward'",
        "record_id='b02'",
        "property='capacity__queue'",
        "'c01' != encoded='c02'",
    ),
}

_C6_LOCAL_VARIANTS: dict[str, tuple[SpanningVariant, tuple[str, ...]]] = {
    "c6_null_cell_against_history": (
        _local(
            _database_defect(
                "c6_null_cell_against_history",
                (
                    "UPDATE records__ward SET prop__capacity__units = NULL "
                    "WHERE record_id = 'b02'",
                ),
            ),
            "ward b02's BIGINT capacity__units cell is NULL; its history reads 1 "
            "(the column is never NULL: C24)",
            "C6",
            "C24",
        ),
        ("record_id='b02'", "property='capacity__units'", "records cell is NULL"),
    ),
    "c6_null_history_against_cell": (
        _local(
            _database_defect(
                "c6_null_history_against_cell",
                (
                    "UPDATE history SET value = NULL WHERE kind = 'ward' "
                    "AND record_id = 'b02' AND property = 'capacity__units'",
                ),
            ),
            "ward b02's latest capacity__units history value is NULL; its cell 1 "
            "(the column is never NULL, in history too: C24)",
            "C6",
            "C24",
        ),
        ("record_id='b02'", "history.value is NULL != encoded='1'"),
    ),
}

_C6_POST_SLICE_ROW = _local(
    _database_defect(
        "c6_post_slice_row",
        (
            "INSERT INTO history VALUES "
            "('trunk', 'ward', 'b02', 'capacity__queue', 150, 'c01')",
        ),
        partial(_shift_rows, table="history", delta=1),
    ),
    "a history row after slice_at (C21) disagrees with the records cell; the "
    "latest pre-slice row agrees, so C6 holds",
    "C21",
)


class TestC6:
    """C6: the latest pre-slice history value round-trips to the records cell."""

    def test_passes_on_spanning(self, base_fixtures: dict[str, Path]) -> None:
        """C6 passes on spanning: the any-kind engine__queue.head reads
        'patient:a03' against ref_kind__head || ':' || prop__head, and c02's
        NULL head series against its NULL cell."""
        _assert_passes_clean(base_fixtures["spanning"], "C6")

    @pytest.mark.parametrize("name", sorted(_C6_MESSAGE_PARTS))
    def test_variant_fails_naming_series(
        self, name: str, base_fixtures: dict[str, Path]
    ) -> None:
        """A fixed or any-kind mismatch fails C6 naming kind, record and property."""
        _assert_variant(
            base_fixtures[name], _by_name(name), "C6", _C6_MESSAGE_PARTS[name]
        )

    @pytest.mark.parametrize("name", sorted(_C6_LOCAL_VARIANTS))
    def test_null_against_non_null_fails_without_raising(
        self, name: str, tmp_path: Path
    ) -> None:
        """NULL against a non-NULL value, either side, is a mismatch reported,
        not a codec error raised."""
        variant, parts = _C6_LOCAL_VARIANTS[name]
        _assert_variant(_write_variant(tmp_path, variant), variant, "C6", parts)

    def test_latest_is_bounded_by_slice_at(self, tmp_path: Path) -> None:
        """A disagreeing history row after slice_at is not the latest pre-slice
        value: C6 passes, and C21 alone fails."""
        emit_dir = _write_variant(tmp_path, _C6_POST_SLICE_ROW)
        _assert_passes_clean(emit_dir, "C6")
        assert _failed_checks(emit_dir) == _C6_POST_SLICE_ROW.fails


# ---------------------------------------------------------------------------
# C7: NULL all-or-none
# ---------------------------------------------------------------------------

_C7_MESSAGE_PARTS: dict[str, tuple[str, ...]] = {
    "c7_any_kind_triple_partial": (
        "'records__engine__queue'",
        "['prop__head', 'ref_kind__head', 'ref_index__head']",
    ),
    "c7_fixed_pair_partial": (
        "'records__patient'",
        "['prop__mother', 'ref_index__mother']",
    ),
    "c7_deactivated_at_while_active": (
        "'records__ward'",
        "deactivated_at NULL-iff-active",
    ),
}

_C7_MEMBER_PAIR_PARTIAL = _local(
    _database_defect(
        "c7_member_pair_partial",
        ("UPDATE membership__engine__queue__waiters SET member__subject__kind = NULL",),
    ),
    "a waiters row's member reference pair has member__subject__id alone non-NULL",
    "C7",
)


class TestC7:
    """C7: deactivated_at NULL iff active; reference groups NULL all-or-none."""

    def test_passes_on_spanning(self, base_fixtures: dict[str, Path]) -> None:
        """C7 passes on spanning (c02's NULL head triple, a01's NULL mother pair)."""
        _assert_passes_clean(base_fixtures["spanning"], "C7")

    @pytest.mark.parametrize("name", sorted(_C7_MESSAGE_PARTS))
    def test_variant_fails_naming_group(
        self, name: str, base_fixtures: dict[str, Path]
    ) -> None:
        """The any-kind triple, the fixed pair and deactivated_at each fail C7
        naming the table and group."""
        _assert_variant(
            base_fixtures[name], _by_name(name), "C7", _C7_MESSAGE_PARTS[name]
        )

    def test_member_pair_partial_fails(self, tmp_path: Path) -> None:
        """A member reference pair half NULL fails C7 naming the pair."""
        _assert_variant(
            _write_variant(tmp_path, _C7_MEMBER_PAIR_PARTIAL),
            _C7_MEMBER_PAIR_PARTIAL,
            "C7",
            (
                "'membership__engine__queue__waiters'",
                "['member__subject__kind', 'member__subject__id']",
            ),
        )


# ---------------------------------------------------------------------------
# C9: pin surface
# ---------------------------------------------------------------------------

_C9_MESSAGE_PARTS: dict[str, tuple[str, ...]] = {
    "c9_two_rows_for_pinned_id": (
        "type='patient' label='first' id='a01'",
        "2 rows carry it",
    ),
    "c9_pinned_row_after_slice": (
        "type='patient' label='first' id='a01'",
        "created_sim_time 150 is not <= slice_at 100",
    ),
    "c9_pinned_type_without_table": ("'nurse'", "cannot resolve"),
}

_NO_PINNED_IDS = _local(
    _sidecar_defect("c9_no_pinned_ids", partial(_drop_member, member="pinned_ids")),
    "the sidecar carries no pinned_ids",
)


class TestC9:
    """C9: each pinned id resolves to at most one row, created by slice_at."""

    def test_passes_on_spanning_with_rowless_pin(
        self, base_fixtures: dict[str, Path]
    ) -> None:
        """Spanning's pinned a0f has no row; zero rows conforms."""
        _assert_passes_clean(base_fixtures["spanning"], "C9")

    @pytest.mark.parametrize("name", sorted(_C9_MESSAGE_PARTS))
    def test_variant_fails_naming_pin(
        self, name: str, base_fixtures: dict[str, Path]
    ) -> None:
        """Two rows, a row after slice_at, and a pinned type with no records
        table each fail C9 alone."""
        _assert_variant(
            base_fixtures[name], _by_name(name), "C9", _C9_MESSAGE_PARTS[name]
        )

    def test_passes_without_pinned_ids(self, tmp_path: Path) -> None:
        """No pinned_ids: C9 passes with no skip."""
        emit_dir = _write_variant(tmp_path, _NO_PINNED_IDS)
        _assert_passes_clean(emit_dir, "C9")
        assert _failed_checks(emit_dir) == frozenset()


# ---------------------------------------------------------------------------
# C10: membership integrity
# ---------------------------------------------------------------------------

_C10_LOCAL_VARIANTS: dict[str, tuple[SpanningVariant, tuple[str, ...]]] = {
    "c10_left_before_joined": (
        _local(
            _database_defect(
                "c10_left_before_joined",
                (
                    "UPDATE membership__ward__capacity__holders "
                    "SET left_sim_time = 10 WHERE join_index = 1",
                ),
            ),
            "a holders interval leaves (10) before it joins (15)",
            "C10",
        ),
        ("'membership__ward__capacity__holders'", "left_sim_time <= joined_sim_time"),
    ),
    "c10_dangling_member": (
        _local(
            _database_defect(
                "c10_dangling_member",
                (
                    "UPDATE membership__engine__queue__waiters "
                    "SET member__subject__id = 'a99'",
                ),
            ),
            "a waiter names patient a99, which has no records__patient row",
            "C10",
        ),
        (
            "'membership__engine__queue__waiters'",
            "kind='patient', id='a99'",
            "resolves to no row in 'records__patient'",
        ),
    ),
}


_C10_MESSAGE_PARTS: dict[str, tuple[str, ...]] = {
    "c10_owner_without_records_row": (
        "table 'membership__patient__presence__claims' record_id 'a99'",
        "owner has no row in 'records__patient'",
    ),
    "c10_zero_length_interval": (
        "table 'membership__ward__capacity__holders' record_id 'b01'",
        "left_sim_time <= joined_sim_time",
    ),
}

_C10_INACTIVE_OWNER = _local(
    _database_defect(
        "c10_inactive_owner",
        (
            "UPDATE records__ward SET active = false, deactivated_at = 40, "
            "last_mutation_sim_time = 40 WHERE record_id = 'b01'",
        ),
    ),
    "ward b01, which owns the holders, is deactivated consistently",
)


class TestC10:
    """C10: the owner has a records row; an interval ends after it starts;
    member references resolve."""

    def test_passes_on_spanning(self, base_fixtures: dict[str, Path]) -> None:
        """C10 passes on spanning (holders joining at one instant)."""
        _assert_passes_clean(base_fixtures["spanning"], "C10")

    @pytest.mark.parametrize("name", sorted(_C10_LOCAL_VARIANTS))
    def test_local_variant_fails_naming_site(self, name: str, tmp_path: Path) -> None:
        """A backwards interval or a dangling member reference fails C10 alone."""
        variant, parts = _C10_LOCAL_VARIANTS[name]
        _assert_variant(_write_variant(tmp_path, variant), variant, "C10", parts)

    @pytest.mark.parametrize("name", sorted(_C10_MESSAGE_PARTS))
    def test_variant_fails_naming_table_and_owner(
        self, name: str, base_fixtures: dict[str, Path]
    ) -> None:
        """An owner with no records row, and an interval of no length, each
        fail C10 alone."""
        _assert_variant(
            base_fixtures[name], _by_name(name), "C10", _C10_MESSAGE_PARTS[name]
        )

    def test_inactive_owner_passes(self, tmp_path: Path) -> None:
        """An owner whose records row is inactive has a row: C10, and the whole
        procedure, pass."""
        emit_dir = _write_variant(tmp_path, _C10_INACTIVE_OWNER)
        _assert_passes_clean(emit_dir, "C10")
        assert _failed_checks(emit_dir) == frozenset()


# ---------------------------------------------------------------------------
# C11 and C13's genesis clause: SCD class and temporal-class consistency
# ---------------------------------------------------------------------------

_NO_TRACKED_COLUMN = _local(
    _database_defect(
        "c11_no_tracked_column",
        ("DELETE FROM history",),
        _untrack_every_column,
        partial(_set_table, table="history", members={"rows": 0}),
    ),
    "no column is history-tracked and history is empty; nothing to check",
)

_VICARIOUS_GENESIS = _local(
    _database_defect(
        "c13_vicarious_genesis",
        (
            "DELETE FROM history WHERE kind = 'ward' AND record_id = 'b02' "
            "AND property = 'capacity__units'",
        ),
        partial(_shift_rows, table="history", delta=-1),
    ),
    "ward b02 has no capacity__units genesis row; b01, created at the same "
    "instant, has one",
    "C13",
)


_C13_CATALOG_SKIPS: dict[str, tuple[SpanningVariant, str]] = {
    "c13_history_column_absent": (
        _local(
            _drop_column_defect("c13_history_column_absent", "history", "sim_time"),
            "history lacks sim_time in the sidecar and the catalog (C4 requires "
            "it, so C4 fails; C18, C21, C22, C24 and C26 read it)",
            "C4",
            "C18",
            "C21",
            "C22",
            "C24",
            "C26",
        ),
        "history table missing columns ['sim_time']",
    ),
    "c13_records_column_absent": (
        _local(
            _drop_column_defect(
                "c13_records_column_absent", "records__ward", "created_sim_time"
            ),
            "records__ward lacks created_sim_time in the sidecar and the catalog "
            "(C5 requires it, so C5 fails; C21, C23 and C24 read it)",
            "C5",
            "C21",
            "C23",
            "C24",
        ),
        "table 'records__ward' missing record_id/created_sim_time",
    ),
}


class TestC11:
    """C11: history maps to tracked prop__ columns, and back."""

    def test_passes_on_spanning(self, base_fixtures: dict[str, Path]) -> None:
        """C11 passes on spanning."""
        _assert_passes_clean(base_fixtures["spanning"], "C11")

    def test_history_kind_without_records_table_fails(
        self, base_fixtures: dict[str, Path]
    ) -> None:
        """A history kind with no records table fails C11 naming it."""
        name = "c11_history_kind_without_records_table"
        _assert_variant(
            base_fixtures[name],
            _by_name(name),
            "C11",
            ("kind='nurse'", "maps to no records table"),
        )

    def test_emptied_tracked_series_fails_c11_and_c13(
        self, base_fixtures: dict[str, Path]
    ) -> None:
        """A tracked column with rows but no history fails C11's converse, and
        C13's genesis clause with it."""
        name = "c11_tracked_series_emptied"
        _assert_variant(
            base_fixtures[name],
            _by_name(name),
            "C11",
            ("prop__capacity__units on records__ward", "converse violated"),
        )

    def test_no_tracked_column_passes_without_skip(self, tmp_path: Path) -> None:
        """With no tracked column C11 still runs: passed, no skip."""
        emit_dir = _write_variant(tmp_path, _NO_TRACKED_COLUMN)
        _assert_passes_clean(emit_dir, "C11")
        assert _failed_checks(emit_dir) == frozenset()


class TestC13Genesis:
    """C13's genesis clause: every record of every tracked column has a
    history row at its own created_sim_time."""

    def test_passes_on_spanning(self, base_fixtures: dict[str, Path]) -> None:
        """C13 passes on spanning, NULL-valued genesis rows (a01's state__care,
        c02's head) included."""
        _assert_passes_clean(base_fixtures["spanning"], "C13")

    def test_missing_genesis_row_fails(self, base_fixtures: dict[str, Path]) -> None:
        """A record lacking its genesis row fails C13 naming record and property."""
        name = "c13_missing_genesis_row"
        _assert_variant(
            base_fixtures[name],
            _by_name(name),
            "C13",
            ("record_id='a02'", "property='state__care'", "no genesis history row"),
        )

    def test_record_id_matters_not_vicarious(self, tmp_path: Path) -> None:
        """A sibling's genesis row at the same instant does not satisfy a
        record that lacks its own."""
        _assert_variant(
            _write_variant(tmp_path, _VICARIOUS_GENESIS),
            _VICARIOUS_GENESIS,
            "C13",
            ("records__ward.record_id='b02'", "property='capacity__units'"),
        )

    def test_no_tracked_column_passes_without_skip(self, tmp_path: Path) -> None:
        """With no tracked column C13 still runs: passed, no skip."""
        _assert_passes_clean(_write_variant(tmp_path, _NO_TRACKED_COLUMN), "C13")

    @pytest.mark.parametrize("name", sorted(_C13_CATALOG_SKIPS))
    def test_catalog_lacks_column_is_skipped(self, name: str, tmp_path: Path) -> None:
        """A history or records table the catalog carries without a column the
        genesis clause reads: C13 passes with a skip naming the table and
        column; validate fails exactly the variant's set."""
        variant, skip = _C13_CATALOG_SKIPS[name]
        emit_dir = _write_variant(tmp_path, variant)
        result = _check(emit_dir, "C13")
        assert result.passed is True, result.messages
        assert any(skip in s for s in result.skips), result.skips
        assert _failed_checks(emit_dir) == variant.fails


# ---------------------------------------------------------------------------
# C16: domain closure
# ---------------------------------------------------------------------------

_SERVES_PATH = ("enum_domains", "engine__queue", "serves")

_C16_LOCAL_PASSES: dict[str, tuple[SpanningVariant, str | None]] = {
    "c16_unobserved_option": (
        _local(
            _sidecar_defect(
                "c16_unobserved_option",
                partial(
                    _set_path, path=_SERVES_PATH, value=enum_options("ward", "patient")
                ),
            ),
            "serves declares an option no live row carries",
        ),
        None,
    ),
    "c16_no_enum_domains": (
        _local(
            _sidecar_defect(
                "c16_no_enum_domains", partial(_drop_member, member="enum_domains")
            ),
            "the sidecar carries no enum_domains (C12 requires each lifecycle's "
            "state__<L> domain, so C12 fails, by the contract)",
            "C12",
        ),
        "enum_domains absent",
    ),
    "c16_kind_without_records_table": (
        _local(
            _sidecar_defect(
                "c16_kind_without_records_table",
                partial(
                    _set_path,
                    path=("enum_domains", "nurse"),
                    value={"grade": enum_options("senior")},
                ),
            ),
            "enum_domains names nurse, which has no records table",
        ),
        "'records__nurse' absent",
    ),
    "c16_property_without_column": (
        _local(
            _sidecar_defect(
                "c16_property_without_column",
                partial(
                    _set_path,
                    path=("enum_domains", "engine__queue", "colour"),
                    value=enum_options("red"),
                ),
            ),
            "enum_domains names engine__queue.colour, which has no column",
        ),
        "'prop__colour' absent",
    ),
}

_C16_OUT_OF_DOMAIN = _local(
    _database_defect(
        "c16_out_of_domain",
        (
            "UPDATE records__engine__queue SET prop__serves = 'patient' "
            "WHERE record_id = 'c02'",
        ),
    ),
    "queue c02 serves 'patient', outside serves' declared options",
    "C16",
)


class TestC16:
    """C16: every live enum-domained value is a declared option."""

    def test_passes_on_spanning(self, base_fixtures: dict[str, Path]) -> None:
        """C16 passes on spanning's live serves and lifecycle columns, no skip."""
        _assert_passes_clean(base_fixtures["spanning"], "C16")

    def test_out_of_domain_fails_naming_value(self, tmp_path: Path) -> None:
        """A live value outside the declared options fails C16 alone, naming
        kind, property and value."""
        _assert_variant(
            _write_variant(tmp_path, _C16_OUT_OF_DOMAIN),
            _C16_OUT_OF_DOMAIN,
            "C16",
            ("records__engine__queue prop__serves", "['patient']"),
        )

    @pytest.mark.parametrize("name", sorted(_C16_LOCAL_PASSES))
    def test_local_variant_passes(self, name: str, tmp_path: Path) -> None:
        """An unobserved option conforms; an absent registry, a registry kind
        with no table and a registry property with no column are recorded C16
        skips. validate fails exactly the variant's set (an absent registry
        fails C12's state-domain clause)."""
        variant, skip = _C16_LOCAL_PASSES[name]
        emit_dir = _write_variant(tmp_path, variant)
        result = _check(emit_dir, "C16")
        assert result.passed is True
        if skip is None:
            assert result.skips == ()
        else:
            assert any(skip in s for s in result.skips), result.skips
        assert _failed_checks(emit_dir) == variant.fails


# ---------------------------------------------------------------------------
# C17: reference resolution
# ---------------------------------------------------------------------------

_C17_MESSAGE_PARTS: dict[str, tuple[str, ...]] = {
    "c17_fixed_reference_unresolved": (
        "table 'records__patient' column 'prop__ward' record_id 'a02'",
        "resolves to 0 rows of 'records__ward'",
    ),
    "c17_ref_index_mismatch": (
        "table 'records__patient' column 'prop__ward' record_id 'a02'",
        "ref_index__ward is 1",
        "record_index is 0",
    ),
    "c17_any_kind_kind_outside_set": (
        "table 'records__engine__queue' column 'prop__head' record_id 'c01'",
        "'engine__decision' is not in references_kinds",
    ),
    "c17_ids_of_kind_in_unresolved": (
        "table 'membership__engine__queue__waiters' column 'elem__eligible'",
        "id 'b09' is no record_id of 'records__ward'",
    ),
    "c17_member_kind_outside_set": (
        "table 'membership__engine__queue__waiters' column 'member__subject__kind'",
        "member kind 'ward' is not in references_kinds",
    ),
}

_C17_INACTIVE_TARGET = _local(
    _database_defect(
        "c17_inactive_target",
        (
            "UPDATE records__ward SET active = false, deactivated_at = 40, "
            "last_mutation_sim_time = 40 WHERE record_id = 'b02'",
        ),
    ),
    "ward b02, which queue c02 references, is deactivated consistently; a "
    "reference resolves whatever the target's active",
)


_C17_ELIGIBLE_KIND_WITHOUT_TABLE = _local(
    _database_defect(
        "c17_eligible_kind_without_records_table",
        ("UPDATE records__engine__queue SET prop__serves = 'nurse'",),
        partial(
            _set_column,
            table="membership__engine__queue__waiters",
            column="elem__eligible",
            members={"references_kinds": ["nurse", "ward"]},
        ),
        partial(_set_path, path=_SERVES_PATH, value=enum_options("nurse", "ward")),
    ),
    "the waiters' elem__eligible kind, the queue's serves, is nurse, which its "
    "references_kinds lists but no records table carries (C3 requires every "
    "references_kinds entry to be a kind, so C3 fails)",
    "C3",
    "C17",
)


class TestC17:
    """C17: every reference resolves to exactly one row of its target."""

    def test_passes_on_spanning(self, base_fixtures: dict[str, Path]) -> None:
        """C17 passes on spanning: fixed, any-kind, ids_of_kind_in and member
        references all resolve."""
        _assert_passes_clean(base_fixtures["spanning"], "C17")

    @pytest.mark.parametrize("name", sorted(_C17_MESSAGE_PARTS))
    def test_variant_fails_naming_site(
        self, name: str, base_fixtures: dict[str, Path]
    ) -> None:
        """Each resolution defect fails C17 naming table, column, record and
        reason."""
        _assert_variant(
            base_fixtures[name], _by_name(name), "C17", _C17_MESSAGE_PARTS[name]
        )

    def test_inactive_target_resolves(self, tmp_path: Path) -> None:
        """A reference to a deactivated row resolves: C17, and the whole
        procedure, pass."""
        emit_dir = _write_variant(tmp_path, _C17_INACTIVE_TARGET)
        _assert_passes_clean(emit_dir, "C17")
        assert _failed_checks(emit_dir) == frozenset()

    def test_ids_of_kind_in_kind_without_records_table_fails(
        self, tmp_path: Path
    ) -> None:
        """An ids_of_kind_in kind with no records table fails C17 naming the
        membership table, column and kind."""
        _assert_variant(
            _write_variant(tmp_path, _C17_ELIGIBLE_KIND_WITHOUT_TABLE),
            _C17_ELIGIBLE_KIND_WITHOUT_TABLE,
            "C17",
            (
                "table 'membership__engine__queue__waiters' column 'elem__eligible'",
                "kind 'nurse', which has no records table",
            ),
        )


# ---------------------------------------------------------------------------
# C18: lifecycle state
# ---------------------------------------------------------------------------

_C18_LIFECYCLE_MESSAGE_PARTS: dict[str, tuple[str, ...]] = {
    "c18_run_negative": (
        "table 'records__patient' record_id 'a01'",
        "prop__run__care -1 is not >= 0",
    ),
    "c18_state_set_with_run_zero": (
        "table 'records__patient' record_id 'a01'",
        "prop__state__care 'waiting' is not NULL exactly when run is 0",
    ),
    "c18_entered_set_with_run_zero": (
        "table 'records__patient' record_id 'a01'",
        "prop__entered__care 0 is not NULL exactly when run is 0",
    ),
    "c18_state_not_a_state": (
        "table 'records__patient' record_id 'a02'",
        "prop__state__care 'triage' is not a state of 'care'",
    ),
    "c18_history_state_not_a_state": (
        "record_id='a03'",
        "sim_time=22",
        "'triage' is not a state of 'care'",
    ),
    "c18_role_lifecycle_not_run": (
        "table 'membership__patient__roles__bound' record_id 'a03'",
        "lifecycle not run by owner",
    ),
    "c18_role_run_out_of_bounds": (
        "table 'membership__patient__roles__output' record_id 'a02'",
        "run 2 outside 1..1",
    ),
}

_C18_DECISION_REASONS: dict[str, str] = {
    "c18_decision_subject_not_a_type": "subject is not a type",
    "c18_decision_subject_row_absent": "subject row absent",
    "c18_decision_lifecycle_not_run": "lifecycle not run by subject",
    "c18_decision_run_out_of_bounds": "run 3 outside 1..2",
}


_BOUND = "table 'membership__patient__roles__bound' record_id 'a03'"
_OUTPUT = "table 'membership__patient__roles__output' record_id 'a02'"

_C18_ROLE_MESSAGE_PARTS: dict[str, tuple[str, ...]] = {
    "c18_role_undeclared_bound": (
        _BOUND,
        "role 'visitor' is not declared by lifecycle 'care'",
    ),
    "c18_role_undeclared_output": (
        _OUTPUT,
        "role 'visitor' is not declared by lifecycle 'care'",
    ),
    "c18_role_other_collection_bound": (
        _BOUND,
        "role 'transfer' of lifecycle 'care' is declared in 'roles__output', "
        "not 'roles__bound'",
    ),
    "c18_role_other_collection_output": (
        _OUTPUT,
        "role 'escort' of lifecycle 'care' is declared in 'roles__bound', "
        "not 'roles__output'",
    ),
    "c18_role_other_kind_bound": (
        _BOUND,
        "role 'escort' of lifecycle 'care' holds 'patient', not 'ward'",
    ),
    "c18_role_other_kind_output": (
        _OUTPUT,
        "role 'transfer' of lifecycle 'care' holds 'ward', not 'patient'",
    ),
}

_C18_BINDING_VARIANTS: dict[str, tuple[SpanningVariant, str]] = {
    "c18_binding_role_undeclared": (
        _local(
            _role_name_defect(
                "c18_binding_role_undeclared", "engine__decision__bindings", "visitor"
            ),
            "decision d01's binding names role visitor, which care does not declare",
            "C18",
        ),
        "role 'visitor' is not declared by lifecycle 'care'",
    ),
    "c18_binding_role_other_kind": (
        _local(
            _role_name_defect(
                "c18_binding_role_other_kind", "engine__decision__bindings", "newborn"
            ),
            "decision d01's binding holds a ward as newborn, a role of kind patient",
            "C18",
        ),
        "role 'newborn' of lifecycle 'care' holds 'patient', not 'ward'",
    ),
}


def _list_undeclared_lifecycle(sidecar: dict[str, object]) -> dict[str, object]:
    """Append triage, which the lifecycle registry does not declare, to
    patient's lifecycles."""
    types = sidecar["types"]
    assert isinstance(types, dict)
    types["patient"]["lifecycles"].append("triage")
    return sidecar


_C18_LOCAL_SKIPS: dict[str, tuple[SpanningVariant, str]] = {
    "c18_decision_subject_without_records_table": (
        _local(
            _database_defect(
                "c18_decision_subject_without_records_table",
                ("UPDATE records__engine__decision SET ref_kind__subject = 'nurse'",),
                partial(_set_path, path=("types", "nurse"), value=_NURSE_TYPE),
            ),
            "decision d01's subject kind is the declared type nurse, which has no "
            "records table (C3 and C12 require records__nurse; nurse is outside "
            "prop__subject's references_kinds, so C17 fails)",
            "C3",
            "C12",
            "C17",
        ),
        "kind 'nurse' has no records table",
    ),
    "c18_lifecycle_undeclared": (
        _local(
            _sidecar_defect("c18_lifecycle_undeclared", _list_undeclared_lifecycle),
            "patient lists lifecycle triage, which the registry does not declare "
            "(C12 requires each listed lifecycle, so C12 fails)",
            "C12",
        ),
        "type 'patient' lists lifecycle 'triage', which the registry does not declare",
    ),
}


class TestC18:
    """C18: lifecycle run/state/entered, history states, role bindings and
    engine decision rows are consistent with the lifecycle registry."""

    def test_passes_on_spanning(self, base_fixtures: dict[str, Path]) -> None:
        """C18 passes on spanning (a01's run 0 with NULL state and entered)."""
        _assert_passes_clean(base_fixtures["spanning"], "C18")

    @pytest.mark.parametrize("name", sorted(_C18_LIFECYCLE_MESSAGE_PARTS))
    def test_lifecycle_clause_fails(
        self, name: str, base_fixtures: dict[str, Path]
    ) -> None:
        """Each per-type lifecycle clause fails C18 naming table and record."""
        _assert_variant(
            base_fixtures[name],
            _by_name(name),
            "C18",
            _C18_LIFECYCLE_MESSAGE_PARTS[name],
        )

    @pytest.mark.parametrize("name", sorted(_C18_ROLE_MESSAGE_PARTS))
    def test_role_clause_fails(self, name: str, base_fixtures: dict[str, Path]) -> None:
        """A role undeclared, of the other collection or of another kind fails
        C18 alone on both role tables."""
        _assert_variant(
            base_fixtures[name], _by_name(name), "C18", _C18_ROLE_MESSAGE_PARTS[name]
        )

    def test_decision_binding_passes(self, tmp_path: Path) -> None:
        """A decision's binding in a role its lifecycle declares, of its kind,
        conforms."""
        emit_dir = _write_bindings(tmp_path, None)
        _assert_passes_clean(emit_dir, "C18")
        assert _failed_checks(emit_dir) == frozenset()

    @pytest.mark.parametrize("name", sorted(_C18_BINDING_VARIANTS))
    def test_decision_binding_fails(self, name: str, tmp_path: Path) -> None:
        """A decision's binding in an undeclared role, or in one of another
        kind, fails C18 alone."""
        variant, reason = _C18_BINDING_VARIANTS[name]
        _assert_variant(
            _write_bindings(tmp_path, variant),
            variant,
            "C18",
            ("table 'membership__engine__decision__bindings' record_id 'd01'", reason),
        )

    @pytest.mark.parametrize("name", sorted(_C18_DECISION_REASONS))
    def test_decision_row_fails_with_reason(
        self, name: str, base_fixtures: dict[str, Path]
    ) -> None:
        """Each of the four decision-row rows fails C18 with its reason."""
        _assert_variant(
            base_fixtures[name],
            _by_name(name),
            "C18",
            (
                "table 'records__engine__decision' record_id 'd01'",
                _C18_DECISION_REASONS[name],
            ),
        )

    def test_decision_column_missing_fails(
        self, base_fixtures: dict[str, Path]
    ) -> None:
        """An engine table lacking prop__run fails C18 naming table and column."""
        name = "c18_decision_column_missing"
        _assert_variant(
            base_fixtures[name],
            _by_name(name),
            "C18",
            ("table 'records__engine__decision'", "lacks column 'prop__run'"),
        )

    def test_no_engine_tables_passes_without_skip(self, emit_dir: Path) -> None:
        """The minimal emit (no engine tables) passes C18 with no skip."""
        _assert_passes_clean(emit_dir, "C18")

    @pytest.mark.parametrize("name", sorted(_C18_LOCAL_SKIPS))
    def test_unresolvable_input_is_skipped(self, name: str, tmp_path: Path) -> None:
        """A decision subject whose type has no records table, or a listed
        lifecycle the registry lacks: C18 passes with a skip naming it;
        validate fails exactly the variant's set."""
        variant, skip = _C18_LOCAL_SKIPS[name]
        emit_dir = _write_variant(tmp_path, variant)
        result = _check(emit_dir, "C18")
        assert result.passed is True, result.messages
        assert any(skip in s for s in result.skips), result.skips
        assert _failed_checks(emit_dir) == variant.fails


# ---------------------------------------------------------------------------
# C19: origin and links
# ---------------------------------------------------------------------------

_C19_MESSAGE_PARTS: dict[str, tuple[str, ...]] = {
    "c19_unknown_origin": (
        "table 'records__patient' column 'origin' record_id 'a02'",
        "'generated:triage' is not a key of type 'patient''s origins",
    ),
    "c19_link_null_on_declaring_entry": (
        "table 'records__patient' record_id 'a04'",
        "prop__mother None",
    ),
    "c19_link_set_elsewhere": (
        "table 'records__patient' record_id 'a03'",
        "prop__mother 'a02'",
    ),
    "c19_origin_number_null_off_listed": (
        "table 'records__patient' record_id 'a02'",
        "origin_number None is not NULL exactly on a listed row",
    ),
    "c19_origin_number_set_on_listed": (
        "table 'records__patient' record_id 'a01'",
        "origin_number 0 is not NULL exactly on a listed row",
    ),
    "c19_duplicate_origin_number": (
        "table 'records__patient'",
        "2 rows of origin 'generated:intake' share",
    ),
    "c19_engine_row_origin_not_engine": (
        "table 'records__engine__decision' column 'origin' record_id 'd01'",
        "origin is 'listed', not 'engine'",
    ),
}


class TestC19:
    """C19: origin keys, link columns and origin_number agree with origins."""

    def test_passes_on_spanning(self, base_fixtures: dict[str, Path]) -> None:
        """C19 passes on spanning (listed, generated, arrival, made_by and
        engine rows)."""
        _assert_passes_clean(base_fixtures["spanning"], "C19")

    @pytest.mark.parametrize("name", sorted(_C19_MESSAGE_PARTS))
    def test_variant_fails_naming_row(
        self, name: str, base_fixtures: dict[str, Path]
    ) -> None:
        """Each origin defect fails C19 naming table and row."""
        _assert_variant(
            base_fixtures[name], _by_name(name), "C19", _C19_MESSAGE_PARTS[name]
        )


_TRIPS = "records__trip"

_RIDER_A_NUMBER_REPEATED = _local(
    _database_defect(
        "c19_rate_per_number_repeated_per_parent",
        (
            f'INSERT INTO "{_TRIPS}" SELECT * REPLACE ('
            "'t06' AS record_id, 5 AS record_index, "
            f"{35 * MINUTE} AS created_sim_time, "
            f"{35 * MINUTE} AS last_mutation_sim_time, 1 AS origin_number) "
            f"FROM \"{_TRIPS}\" WHERE record_id = 't05'",
        ),
        partial(_set_table, table=_TRIPS, members={"rows": 6}),
    ),
    "a second trip of rider A numbered 1 (rate_per numbers restart per parent)",
    "C19",
)
_RATE_PER_LINK_NULL = _local(
    _database_defect(
        "c19_rate_per_link_null",
        (
            f'UPDATE "{_TRIPS}" SET prop__rider = NULL, ref_index__rider = NULL '
            "WHERE record_id = 't05'",
        ),
    ),
    "a rate_per row whose parent link, required, is NULL",
    "C19",
    "C24",
)


class TestC19RatePer:
    """C19 over the `rate_per` world: origin_number is unique per entry, branch
    and parent link, and the link is set on every rate_per row."""

    def test_passes_with_numbers_restarting_per_parent(self, tmp_path: Path) -> None:
        """Riders A and B both number their trips from 0, and C19 passes."""
        _assert_passes_clean(
            _write_world_variant(tmp_path, write_rate_per_world, None), "C19"
        )

    @pytest.mark.parametrize(
        ("variant", "parts"),
        [
            pytest.param(
                _RIDER_A_NUMBER_REPEATED,
                (
                    "table 'records__trip'",
                    "2 rows of origin 'rate_per:trip_requests' share",
                    "'origin_number': 1, 'prop__rider': 'ra'",
                ),
                id="number_repeated",
                marks=pytest.mark.nonconformant_emit(
                    checks={"C19"},
                    reason="two trips of one rider share an origin_number",
                ),
            ),
            pytest.param(
                _RATE_PER_LINK_NULL,
                ("table 'records__trip' record_id 't05'", "prop__rider None"),
                id="link_null",
                marks=pytest.mark.nonconformant_emit(
                    checks={"C19", "C24"},
                    reason="a rate_per trip has a NULL parent link",
                ),
            ),
        ],
    )
    def test_variant_fails_naming_the_rows(
        self, tmp_path: Path, variant: SpanningVariant, parts: tuple[str, ...]
    ) -> None:
        """Each variant of the rate_per world fails exactly C19, naming the
        table and the offending rows."""
        dest = _write_world_variant(tmp_path, write_rate_per_world, variant.defect)
        _assert_variant(dest, variant, "C19", parts)


# ---------------------------------------------------------------------------
# C20: join order
# ---------------------------------------------------------------------------

_C20_MESSAGE_PARTS: dict[str, tuple[str, ...]] = {
    "c20_join_index_gap": (
        "table 'membership__ward__capacity__holders' record_id 'b01'",
        "join_index 2 at position 1",
    ),
    "c20_join_index_repeat": (
        "table 'membership__ward__capacity__holders' record_id 'b01'",
        "join_index 0 at position 1",
    ),
    "c20_joined_time_decreases": (
        "table 'membership__ward__capacity__holders' record_id 'b01'",
        "joined_sim_time 10 at join_index 1",
        "decreases from 15",
    ),
}


class TestC20:
    """C20: join_index is dense from 0 and joined_sim_time never decreases."""

    def test_passes_on_spanning(self, base_fixtures: dict[str, Path]) -> None:
        """C20 passes on spanning (holders joining at one instant)."""
        _assert_passes_clean(base_fixtures["spanning"], "C20")

    @pytest.mark.parametrize("name", sorted(_C20_MESSAGE_PARTS))
    def test_variant_fails_naming_owner(
        self, name: str, base_fixtures: dict[str, Path]
    ) -> None:
        """A gap, a repeat or a decreasing join time fails C20 naming table
        and owning record."""
        _assert_variant(
            base_fixtures[name], _by_name(name), "C20", _C20_MESSAGE_PARTS[name]
        )


# ---------------------------------------------------------------------------
# C21: slice bound
# ---------------------------------------------------------------------------

_C21_MESSAGE_PARTS: dict[str, tuple[str, ...]] = {
    "c21_created_after_slice": (
        "table 'records__engine__decision' column 'created_sim_time' record_id 'd01'",
        "150 is after slice_at 100",
    ),
    "c21_last_mutation_after_slice": (
        "table 'records__engine__decision' column 'last_mutation_sim_time' "
        "record_id 'd01'",
        "150 is after slice_at 100",
    ),
    "c21_deactivated_after_slice": (
        "table 'records__engine__decision' column 'deactivated_at' record_id 'd01'",
        "150 is after slice_at 100",
    ),
    "c21_entered_after_slice": (
        "table 'records__patient' column 'prop__entered__care' record_id 'a02'",
        "150 is after slice_at 100",
    ),
    "c21_joined_after_slice": (
        "table 'membership__patient__roles__output' column 'joined_sim_time' "
        "record_id 'a02'",
        "150 is after slice_at 100",
    ),
    "c21_left_after_slice": (
        "table 'membership__ward__capacity__holders' column 'left_sim_time' "
        "record_id 'b01'",
        "150 is after slice_at 100",
    ),
}

_C21_AT_SLICE = _local(
    _database_defect(
        "c21_at_slice",
        (
            "UPDATE history SET sim_time = 100 WHERE kind = 'patient' "
            "AND record_id = 'a04' AND sim_time = 25",
            "UPDATE records__patient SET prop__entered__care = 100, "
            "last_mutation_sim_time = 100 WHERE record_id = 'a04'",
            "UPDATE records__engine__decision SET created_sim_time = 100, "
            "last_mutation_sim_time = 100, active = false, deactivated_at = 100",
            "UPDATE membership__patient__roles__output SET joined_sim_time = 100",
            "UPDATE membership__ward__capacity__holders SET left_sim_time = 100 "
            "WHERE member__subject__id = 'a02'",
        ),
    ),
    "every kind of instant C21 reads stands at slice_at itself",
)

_C21_LATER_VALUE = _local(
    _database_defect(
        "c21_later_value",
        (
            'ALTER TABLE "records__ward" ADD COLUMN "prop__next_opening" BIGINT',
            "UPDATE records__ward SET prop__next_opening = 150",
        ),
        partial(
            _append_column,
            table="records__ward",
            entry=prop_column(
                "prop__next_opening",
                "BIGINT",
                history_tracked=False,
                temporal_class="constant",
            ),
        ),
    ),
    "a value column names an instant after slice_at",
)


class TestC21:
    """C21: no instant already reached lies after its branch's slice_at."""

    def test_passes_on_spanning(self, base_fixtures: dict[str, Path]) -> None:
        """C21 passes on spanning, whose NULL instants are a running record's
        deactivated_at, an open interval's left_sim_time and a01's entered."""
        _assert_passes_clean(base_fixtures["spanning"], "C21")

    @pytest.mark.parametrize("name", sorted(_C21_MESSAGE_PARTS))
    def test_variant_fails_naming_the_instant(
        self, name: str, base_fixtures: dict[str, Path]
    ) -> None:
        """An instant after slice_at fails C21 naming table, column and record."""
        _assert_variant(
            base_fixtures[name], _by_name(name), "C21", _C21_MESSAGE_PARTS[name]
        )

    def test_history_row_after_slice_fails(self, tmp_path: Path) -> None:
        """A history row after slice_at fails C21 naming table, column and
        record."""
        _assert_variant(
            _write_variant(tmp_path, _C6_POST_SLICE_ROW),
            _C6_POST_SLICE_ROW,
            "C21",
            ("table 'history' column 'sim_time' record_id 'b02'", "150 is after"),
        )

    @pytest.mark.parametrize(
        "variant", [_C21_AT_SLICE, _C21_LATER_VALUE], ids=lambda v: v.defect.name
    )
    def test_permitted_instant_passes(
        self, variant: SpanningVariant, tmp_path: Path
    ) -> None:
        """An instant equal to slice_at, and a value column naming a later one,
        pass C21 and the whole procedure."""
        emit_dir = _write_variant(tmp_path, variant)
        _assert_passes_clean(emit_dir, "C21")
        assert _failed_checks(emit_dir) == frozenset()


# ---------------------------------------------------------------------------
# C22: history series
# ---------------------------------------------------------------------------

_C22_MESSAGE_PARTS: dict[str, tuple[str, ...]] = {
    "c22_tied_sim_time": (
        "table 'history' record_id 'a03'",
        "patient.state__care at sim_time 8",
        "another row of the series is at that sim_time",
    ),
    "c22_repeated_value": (
        "table 'history' record_id 'a03'",
        "patient.state__care at sim_time 15",
        "it repeats the value 'waiting'",
    ),
    "c22_late_null_unmarked": (
        "table 'history' record_id 'c01'",
        "engine__queue.head at sim_time 40",
        "records__engine__queue.prop__head carries no may_be_emptied",
    ),
}


def _write_series(
    tmp_path: Path, values: tuple[str | None, ...], *, marked: bool
) -> Path:
    """`build_level_series` into tmp_path, written as a defect: a series may
    break C22."""
    build_level_series(
        tmp_path, values, marked=marked, defect=Defect(name="level_series")
    )
    return tmp_path


_C22_BREAKS_OUT_OF_ORDER = _local(
    _database_defect(
        "c22_breaks_out_of_order",
        (
            "INSERT INTO history VALUES "
            "('trunk', 'patient', 'z1', 'state__care', 1, 'a'), "
            "('trunk', 'patient', 'z1', 'state__care', 5, 'b'), "
            "('trunk', 'patient', 'z1', 'state__care', 5, 'a'), "
            "('trunk', 'patient', 'z0', 'state__care', 7, 'y'), "
            "('trunk', 'patient', 'z0', 'state__care', 7, 'x')",
        ),
        partial(_shift_rows, table="history", delta=5),
    ),
    "two series stored after spanning's, z1 before z0, each with two rows at "
    "one sim_time stored out of value order",
    "C22",
)


class TestC22:
    """C22: a series' instants rise, its neighbouring values differ, and a
    later NULL stands only in a column marked may_be_emptied."""

    def test_passes_on_spanning(self, base_fixtures: dict[str, Path]) -> None:
        """C22 passes on spanning (a03's state returns to waiting by way of
        others; c01's head and a01's state begin NULL, unmarked)."""
        _assert_passes_clean(base_fixtures["spanning"], "C22")

    @pytest.mark.parametrize("name", sorted(_C22_MESSAGE_PARTS))
    def test_variant_fails_naming_the_row(
        self, name: str, base_fixtures: dict[str, Path]
    ) -> None:
        """A tie, a repeat or a late NULL in an unmarked column fails C22
        naming record, series and instant."""
        _assert_variant(
            base_fixtures[name], _by_name(name), "C22", _C22_MESSAGE_PARTS[name]
        )

    @pytest.mark.parametrize("name", sorted(_C22_MESSAGE_PARTS))
    def test_one_pass_per_row_reports_the_same(
        self,
        name: str,
        base_fixtures: dict[str, Path],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Cut into as many passes as `history` has rows, C22 reports what one
        pass does, in the same order: no pass splits a series."""
        one_pass = _check(base_fixtures[name], "C22").messages
        monkeypatch.setattr(conformance, "_C22_ROWS_PER_PASS", 1)
        assert _check(base_fixtures[name], "C22").messages == one_pass

    @pytest.mark.parametrize("rows_per_pass", [conformance._C22_ROWS_PER_PASS, 1])
    def test_breaks_report_in_series_time_value_order(
        self, rows_per_pass: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """C22 reports its breaks by series, then sim_time, then value, however
        the rows are stored and however many passes cut the series."""
        emit_dir = _write_variant(tmp_path, _C22_BREAKS_OUT_OF_ORDER)
        monkeypatch.setattr(conformance, "_C22_ROWS_PER_PASS", rows_per_pass)
        messages = _check(emit_dir, "C22").messages
        expected = (
            ("record_id 'z0'", "at sim_time 7", "another row of the series"),
            ("record_id 'z1'", "at sim_time 5", "it repeats the value 'a'"),
            ("record_id 'z1'", "at sim_time 5", "another row of the series"),
        )
        assert len(messages) == len(expected), messages
        for message, parts in zip(messages, expected, strict=True):
            assert all(part in message for part in parts), messages

    @pytest.mark.parametrize(
        "values",
        [
            pytest.param(("low", None), id="late_null"),
            pytest.param((None, "low", None), id="null_value_null"),
            pytest.param(("low",), id="sliced_before_the_first_emptying"),
        ],
    )
    def test_marked_column_passes(
        self, values: tuple[str | None, ...], tmp_path: Path
    ) -> None:
        """A marked column's series passes with a late NULL, and without one:
        the mark permits an emptying and requires none."""
        emit_dir = _write_series(tmp_path, values, marked=True)
        _assert_passes_clean(emit_dir, "C22")
        assert _failed_checks(emit_dir) == frozenset()

    @pytest.mark.parametrize(
        ("values", "marked", "reason"),
        [
            pytest.param(
                (None, "low", None), False, "carries no may_be_emptied", id="unmarked"
            ),
            pytest.param(
                ("low", None, None), True, "it repeats the value None", id="two_nulls"
            ),
        ],
    )
    def test_null_that_no_mark_permits_fails(
        self,
        values: tuple[str | None, ...],
        marked: bool,
        reason: str,
        tmp_path: Path,
    ) -> None:
        """A NULL back after a value fails unmarked, and two NULLs in a row fail
        even marked; C22 names the one row at 20."""
        emit_dir = _write_series(tmp_path, values, marked=marked)
        (message,) = _check(emit_dir, "C22").messages
        assert "record_id 't0'" in message
        assert "thing.level at sim_time 20" in message
        assert reason in message
        assert _failed_checks(emit_dir) == frozenset({"C22"})


# ---------------------------------------------------------------------------
# C23: record order
# ---------------------------------------------------------------------------

_C23_MESSAGE_PARTS: dict[str, tuple[str, ...]] = {
    "c23_repeated_record_id": (
        "table 'records__engine__decision' record_id 'd01'",
        "more than one row carries it",
    ),
    "c23_record_index_gap": (
        "table 'records__engine__decision' record_id 'd02'",
        "record_index 2 at position 1",
    ),
    "c23_record_index_repeat": (
        "table 'records__engine__decision' record_id",
        "record_index 0 at position 1",
    ),
    "c23_created_time_decreases": (
        "table 'records__engine__decision' record_id 'd02'",
        "created_sim_time 10 at record_index 1",
        "decreases from 30",
    ),
}

_C23_STORED_IN_REVERSE = _local(
    _database_defect(
        "c23_stored_in_reverse",
        (
            "CREATE TABLE reversed AS "
            "SELECT * FROM records__patient ORDER BY record_index DESC",
            "DROP TABLE records__patient",
            "ALTER TABLE reversed RENAME TO records__patient",
        ),
    ),
    "the patients are stored last first; their record_index carries the order",
)


class TestC23:
    """C23: one row per record, record_index dense from 0 in creation order."""

    def test_passes_on_spanning(self, base_fixtures: dict[str, Path]) -> None:
        """C23 passes on spanning (both wards created at one instant)."""
        _assert_passes_clean(base_fixtures["spanning"], "C23")

    @pytest.mark.parametrize("name", sorted(_C23_MESSAGE_PARTS))
    def test_variant_fails_naming_the_record(
        self, name: str, base_fixtures: dict[str, Path]
    ) -> None:
        """A repeated record_id, a gap, a repeated index or a decreasing
        creation time fails C23 naming table and record."""
        _assert_variant(
            base_fixtures[name], _by_name(name), "C23", _C23_MESSAGE_PARTS[name]
        )

    def test_stored_order_is_not_read(self, tmp_path: Path) -> None:
        """Rows stored in reverse pass C23 and the whole procedure."""
        emit_dir = _write_variant(tmp_path, _C23_STORED_IN_REVERSE)
        with open_emit(emit_dir) as emit:
            stored = emit.query("SELECT record_id FROM records__patient", ())
        assert stored == [("a04",), ("a03",), ("a02",), ("a01",)]
        _assert_passes_clean(emit_dir, "C23")
        assert _failed_checks(emit_dir) == frozenset()


# ---------------------------------------------------------------------------
# C24
# ---------------------------------------------------------------------------

_C24_SPANNING: dict[str, tuple[SpanningVariant, tuple[str, ...]]] = {
    "structural": (
        _local(
            _database_defect(
                "c24_structural_null",
                (
                    "UPDATE records__ward SET last_mutation_sim_time = NULL "
                    "WHERE record_id = 'b02'",
                ),
            ),
            "ward b02's last_mutation_sim_time, a structural column, is NULL",
            "C24",
        ),
        (
            "table 'records__ward' column 'last_mutation_sim_time' record_id 'b02'",
            "NULL",
        ),
    ),
    "engine_never_null": (
        _local(
            _database_defect(
                "c24_engine_never_null",
                (
                    "UPDATE records__ward SET prop__capacity__retiring = NULL "
                    "WHERE record_id = 'b02'",
                ),
            ),
            "ward b02's retiring flag, never NULL, is NULL",
            "C24",
        ),
        (
            "table 'records__ward' column 'prop__capacity__retiring' record_id 'b02'",
            "NULL",
        ),
    ),
    "history_never_null": (
        _C6_LOCAL_VARIANTS["c6_null_history_against_cell"][0],
        (
            "table 'history' column 'value' record_id 'b02'",
            "ward.capacity__units at sim_time 0",
            "NULL",
        ),
    ),
}

_ITEM = "records__item"


def _write_bounded_world(dest: Path, column: dict[str, object], value: object) -> Path:
    """Write one type `item` whose one tracked property `column` holds `value`
    on i0 since its creation at 0.

    Args:
        dest: An existing, empty directory.
        column: The property's column entry (`prop_column`).
        value: Its value; its history row holds the codec text.

    Returns:
        dest.
    """
    name = str(column["name"])
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="item",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                properties=(column,),
            ),
        ),
        rows={
            "history": [
                history_row(
                    "item",
                    "i0",
                    name.removeprefix("prop__"),
                    0,
                    to_csv_text(value, str(column["type"])),
                )
            ],
            _ITEM: [{**structural_row("i0", 0, 0, 0, "listed", None), name: value}],
        },
        branches=(
            {"fork_path": "trunk", "parent": None, "slice_at": 100, "replication": ""},
        ),
    )
    return dest


def _bounded(
    type_name: str, *, min: float | None = None, max: float | None = None
) -> dict[str, object]:
    """A tracked `prop__score` of `type_name` with bounds `min` and `max`."""
    return prop_column(
        "prop__score",
        type_name,
        history_tracked=True,
        temporal_class="tracked",
        min=min,
        max=max,
    )


_OUT_OF_BOUNDS = "a bounded cell and its history value lie outside the bounds"
_OUT_OF_BOUNDS_MARK = pytest.mark.nonconformant_emit(
    checks={"C24"}, reason=_OUT_OF_BOUNDS
)


def _set_history_value(emit_dir: Path, value: str) -> None:
    """Rewrite i0's one `score` history value; its cell keeps its own."""
    with duckdb.connect(str(emit_dir / "run.duckdb")) as conn:
        conn.execute("UPDATE history SET value = ?", [value])


class TestC24:
    """C24: no NULL where the contract or `required` forbids one, in history
    too; every value of a bounded column, and of its history, decodes and is
    within its bounds; a bound stands on BIGINT or DOUBLE alone."""

    def test_passes_on_spanning(self, base_fixtures: dict[str, Path]) -> None:
        """C24 passes on spanning."""
        _assert_passes_clean(base_fixtures["spanning"], "C24")

    @pytest.mark.parametrize("name", sorted(_C24_SPANNING))
    def test_null_fails_naming_the_cell(self, name: str, tmp_path: Path) -> None:
        """A NULL in a structural column, in a never-NULL engine column, and in
        the history of one fails C24 naming table, column and record."""
        variant, parts = _C24_SPANNING[name]
        _assert_variant(_write_variant(tmp_path, variant), variant, "C24", parts)

    @pytest.mark.parametrize(
        ("value", "passes"),
        [
            pytest.param(0, True, id="at_min"),
            pytest.param(10, True, id="at_max"),
            pytest.param(
                -1,
                False,
                id="below_min",
                marks=pytest.mark.nonconformant_emit(
                    checks={"C24"}, reason=_OUT_OF_BOUNDS
                ),
            ),
            pytest.param(
                11,
                False,
                id="above_max",
                marks=pytest.mark.nonconformant_emit(
                    checks={"C24"}, reason=_OUT_OF_BOUNDS
                ),
            ),
        ],
    )
    def test_bigint_cell_within_its_bounds(
        self, value: int, passes: bool, tmp_path: Path
    ) -> None:
        """A BIGINT cell, and its history, within [0, 10] passes; outside fails."""
        emit_dir = _write_bounded_world(
            tmp_path, _bounded("BIGINT", min=0, max=10), value
        )
        result = _check(emit_dir, "C24")
        assert result.passed is passes, result.messages
        if not passes:
            assert len(result.messages) == 2
            assert _failed_checks(emit_dir) == frozenset({"C24"})

    @pytest.mark.parametrize(
        ("bounds", "value", "passes"),
        [
            pytest.param(
                {"min": 0.5},
                0,
                False,
                id="below_a_fractional_min",
                marks=pytest.mark.nonconformant_emit(
                    checks={"C24"}, reason=_OUT_OF_BOUNDS
                ),
            ),
            pytest.param({"min": 0.5}, 1, True, id="above_a_fractional_min"),
            pytest.param(
                {"max": 9.5},
                10,
                False,
                id="above_a_fractional_max",
                marks=pytest.mark.nonconformant_emit(
                    checks={"C24"}, reason=_OUT_OF_BOUNDS
                ),
            ),
            pytest.param({"max": 9.5}, 9, True, id="below_a_fractional_max"),
        ],
    )
    def test_bigint_bound_between_integers(
        self, bounds: dict[str, float], value: int, passes: bool, tmp_path: Path
    ) -> None:
        """A bound between two integers holds a BIGINT to the integers on its
        side of it."""
        emit_dir = _write_bounded_world(tmp_path, _bounded("BIGINT", **bounds), value)
        assert _check(emit_dir, "C24").passed is passes

    @pytest.mark.parametrize(
        ("bounds", "value"),
        [
            pytest.param({"max": -1e19}, -(2**63), id="least_bigint_above_max"),
            pytest.param({"max": -1e19}, -(2**63) + 1, id="next_bigint_above_max"),
            pytest.param({"min": 1e19}, 2**63 - 1, id="greatest_bigint_below_min"),
        ],
    )
    @pytest.mark.nonconformant_emit(checks={"C24"}, reason=_OUT_OF_BOUNDS)
    def test_bigint_bound_beyond_every_bigint(
        self, bounds: dict[str, float], value: int, tmp_path: Path
    ) -> None:
        """A `max` below every BIGINT holds no BIGINT within it, the least
        included; nor does a `min` above every BIGINT: cell and history fail."""
        emit_dir = _write_bounded_world(tmp_path, _bounded("BIGINT", **bounds), value)
        result = _check(emit_dir, "C24")
        assert result.passed is False
        assert len(result.messages) == 2, result.messages

    @pytest.mark.parametrize(
        ("column", "value", "passes"),
        [
            pytest.param(
                _bounded("DOUBLE", max=9.5),
                9.75,
                False,
                id="double_above_a_fractional_max",
                marks=_OUT_OF_BOUNDS_MARK,
            ),
            pytest.param(_bounded("DOUBLE", max=9.5), 9.25, True, id="double_below_it"),
            pytest.param(
                _bounded("DOUBLE", max=-math.inf),
                0.0,
                False,
                id="double_above_a_max_of_minus_infinity",
                marks=_OUT_OF_BOUNDS_MARK,
            ),
            pytest.param(
                _bounded("BIGINT", min=-math.inf),
                -(2**63),
                True,
                id="least_bigint_above_a_min_of_minus_infinity",
            ),
            pytest.param(
                _bounded("DOUBLE", min=10**400),
                1e308,
                False,
                id="greatest_double_below_a_min_past_every_double",
                marks=_OUT_OF_BOUNDS_MARK,
            ),
            pytest.param(
                _bounded("DOUBLE", max=2**53 + 3),
                float(2**53 + 4),
                False,
                id="double_a_max_rounds_up_to",
                marks=_OUT_OF_BOUNDS_MARK,
            ),
            pytest.param(
                _bounded("DOUBLE", max=2**53 + 3),
                float(2**53 + 2),
                True,
                id="double_below_that_max",
            ),
        ],
    )
    def test_bound_a_value_meets_as_the_bound_itself(
        self, column: dict[str, object], value: float, passes: bool, tmp_path: Path
    ) -> None:
        """A fractional, infinite, or no-double bound holds a cell and its
        history to the bound itself: a value fails, twice, exactly when the
        bound excludes it."""
        emit_dir = _write_bounded_world(tmp_path, column, value)
        result = _check(emit_dir, "C24")
        assert result.passed is passes, result.messages
        assert len(result.messages) == (0 if passes else 2), result.messages

    @pytest.mark.parametrize(
        ("value", "passes"),
        [
            pytest.param(
                float(2**53),
                False,
                id="the_double_below",
                marks=pytest.mark.nonconformant_emit(
                    checks={"C24"}, reason=_OUT_OF_BOUNDS
                ),
            ),
            pytest.param(float(2**53 + 2), True, id="the_double_above"),
        ],
    )
    def test_double_bound_no_double_holds(
        self, value: float, passes: bool, tmp_path: Path
    ) -> None:
        """`min` 2**53 + 1 is no DOUBLE: 2**53, which a cast of the bound to
        DOUBLE would equal, lies below it."""
        emit_dir = _write_bounded_world(
            tmp_path, _bounded("DOUBLE", min=2**53 + 1), value
        )
        assert _check(emit_dir, "C24").passed is passes

    @pytest.mark.nonconformant_emit(
        checks={"C24"}, reason="a bounded DOUBLE cell and its history hold NaN"
    )
    def test_nan_is_within_no_bound(self, tmp_path: Path) -> None:
        """NaN in a bounded DOUBLE cell, and as its history value, fails."""
        emit_dir = _write_bounded_world(
            tmp_path, _bounded("DOUBLE", min=0, max=1), float("nan")
        )
        messages = _check(emit_dir, "C24").messages
        assert len(messages) == 2
        assert all("nan" in message for message in messages)

    @pytest.mark.parametrize("text", ["1.5", "five", "1e3"])
    @pytest.mark.nonconformant_emit(
        checks={"C6", "C24"}, reason="a bounded BIGINT's history value is no BIGINT"
    )
    def test_history_value_that_is_no_bigint_fails(
        self, text: str, tmp_path: Path
    ) -> None:
        """A bounded BIGINT's history value `1.5` (which DuckDB's cast rounds
        to 2), a word, or an exponent fails as no BIGINT."""
        emit_dir = _write_bounded_world(tmp_path, _bounded("BIGINT", min=0, max=10), 2)
        _set_history_value(emit_dir, text)
        (message,) = _check(emit_dir, "C24").messages
        assert "table 'history' column 'value' record_id 'i0'" in message
        assert f"{text!r} is no BIGINT" in message

    @pytest.mark.nonconformant_emit(
        checks={"C24"}, reason="a VARCHAR column carries a bound"
    )
    def test_bound_on_a_type_that_is_no_number_fails(self, tmp_path: Path) -> None:
        """`min` on a VARCHAR column fails C24 whatever its values."""
        emit_dir = _write_bounded_world(tmp_path, _bounded("VARCHAR", min=0), "a")
        (message,) = _check(emit_dir, "C24").messages
        assert "column 'prop__score' carries min or max on type 'VARCHAR'" in message


# ---------------------------------------------------------------------------
# C25
# ---------------------------------------------------------------------------

_C25_SPANNING: dict[str, tuple[SpanningVariant, tuple[str, ...]]] = {
    "null": (
        _local(
            _database_defect(
                "c25_key_null",
                (
                    "UPDATE records__ward SET presentation_id = NULL "
                    "WHERE record_id = 'b02'",
                ),
            ),
            "ward b02's presentation_id is NULL",
            "C25",
        ),
        ("table 'records__ward' column 'presentation_id' record_id 'b02'", "NULL"),
    ),
    "repeated": (
        _local(
            _database_defect(
                "c25_key_repeated",
                (
                    "UPDATE records__ward SET presentation_id = 'W001' "
                    "WHERE record_id = 'b02'",
                ),
            ),
            "wards b01 and b02 share W001, unique within the emit",
            "C25",
        ),
        ("record_id 'b02'", "'W001' repeats within 'emit'"),
    ),
    "entry_absent": (
        _local(
            _sidecar_defect(
                "c25_entry_absent", partial(_drop_member, member="presentation_keys")
            ),
            "records__ward carries presentation_id; presentation_keys is absent",
            "C25",
        ),
        ("table 'records__ward' has a presentation_id column",),
    ),
    "entry_unminted": (
        _local(
            _sidecar_defect(
                "c25_entry_unminted",
                partial(
                    _set_path,
                    path=("presentation_keys", "patient"),
                    value={"key": partition_key(key_space("record_id"))},
                ),
            ),
            "presentation_keys names patient, whose table has no presentation_id",
            "C25",
        ),
        ("names kind 'patient'",),
    ),
}


_KEYED_OFF_BRANCH_CHECKS = {"C8"}
"""What a row on an undeclared fork_path breaks besides C25's subject: the
schema pins `branches` to one entry, so a second branch's rows can only be
written off the declared one."""


def _write_keyed_world(dest: Path, keys: list[tuple[str, str, str]]) -> Path:
    """Write one type `item` minting a `presentation_id` unique within a
    branch (a `record_id` key space), with one records row per key.

    Args:
        dest: An existing, empty directory.
        keys: (fork_path, record_id, presentation_id) per row, in creation
            order within each fork_path.

    Returns:
        dest.
    """
    rows: list[dict[str, object]] = []
    for fork_path, record_id, presentation_id in keys:
        index = sum(row["fork_path"] == fork_path for row in rows)
        rows.append(
            {
                **structural_row(record_id, index, 0, 0, "listed", None),
                "fork_path": fork_path,
                "presentation_id": presentation_id,
            }
        )
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="item",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                presentation_id_type="VARCHAR",
            ),
        ),
        rows={_ITEM: rows},
        extra={
            "presentation_keys": {
                "item": {"key": partition_key(key_space("record_id"))}
            }
        },
    )
    return dest


class TestC25:
    """C25: presentation_keys names exactly the kinds that mint a
    presentation_id; none is NULL; none repeats within `unique_within`."""

    def test_passes_on_spanning(self, base_fixtures: dict[str, Path]) -> None:
        """C25 passes on spanning (wards W001 and W002)."""
        _assert_passes_clean(base_fixtures["spanning"], "C25")

    @pytest.mark.parametrize("name", sorted(_C25_SPANNING))
    def test_variant_fails_naming_the_site(self, name: str, tmp_path: Path) -> None:
        """A NULL key, a repeated key, a minting kind without an entry, and an
        entry without a minting kind each fail C25."""
        variant, parts = _C25_SPANNING[name]
        _assert_variant(_write_variant(tmp_path, variant), variant, "C25", parts)

    @pytest.mark.parametrize(
        ("unique_within", "repeated"),
        [
            pytest.param("branch", [], id="branch"),
            pytest.param("emit", ["k1", "k2"], id="emit"),
        ],
    )
    def test_unique_within_scopes_the_repeat(
        self, unique_within: str, repeated: list[str]
    ) -> None:
        """One key on two branches repeats within the emit, not within a
        branch; a NULL fails under either."""
        rows = (
            "(VALUES ('trunk', 'k1', 'P1'), ('trunk@b', 'k2', 'P1'), "
            "('trunk', 'k3', NULL)) AS t(fork_path, record_id, presentation_id)"
        )
        with duckdb.connect() as conn:
            broken = conn.execute(
                f"{presentation_breaks_sql(rows, presentation_key_scope(unique_within))}"
                " ORDER BY record_id"
            ).fetchall()
        assert [row[1] for row in broken if row[4]] == repeated
        assert [row[1] for row in broken if row[3]] == ["k3"]

    @pytest.mark.nonconformant_emit(
        checks={"C25"}, reason="two items of the trunk share one branch-unique key"
    )
    def test_key_repeated_within_a_branch_fails(self, tmp_path: Path) -> None:
        """Under `unique_within: branch`, two rows of one fork_path sharing a
        key fail C25, naming both."""
        emit_dir = _write_keyed_world(
            tmp_path, [("trunk", "i0", "K1"), ("trunk", "i1", "K1")]
        )
        assert _check(emit_dir, "C25").messages == tuple(
            f"C25: table 'records__item' column 'presentation_id' record_id "
            f"{record_id!r}: presentation_id 'K1' repeats within 'branch' on "
            "fork_path 'trunk'"
            for record_id in ("i0", "i1")
        )

    @pytest.mark.nonconformant_emit(
        checks=_KEYED_OFF_BRANCH_CHECKS,
        reason="item i0 has a row on trunk@b, a branch the sidecar does not declare",
    )
    def test_key_repeated_across_branches_passes(self, tmp_path: Path) -> None:
        """Under `unique_within: branch`, one key on two fork_paths repeats
        within the emit but within no branch, so C25 passes."""
        emit_dir = _write_keyed_world(
            tmp_path, [("trunk", "i0", "K1"), ("trunk@b", "i0", "K1")]
        )
        _assert_passes_clean(emit_dir, "C25")


# ---------------------------------------------------------------------------
# C26: holds and waits
# ---------------------------------------------------------------------------

_C26_MESSAGE_PARTS: dict[str, tuple[str, ...]] = {
    "c26_hold_outlives_record": (
        "table 'membership__ward__capacity__holders' record_id 'b01'",
        "of 'a02' from 15 goes on, after its record's deactivated_at at 20",
    ),
    "c26_hold_outlives_run": (
        "table 'membership__ward__capacity__holders' record_id 'b01'",
        "of 'a03' from 15 ends at 23, after the end of the lifecycle run it began "
        "in at 22",
    ),
    "c26_wait_outlives_state": (
        "table 'membership__engine__queue__waiters' record_id 'c01'",
        "of 'a02' from 10 goes on, after its record leaving the state its claim "
        "names at 15",
    ),
}

_C26_HISTORY = (
    ("state__care", 0, "waiting"),
    ("run__care", 0, "1"),
    ("state__care", 40, "admitted"),
    ("state__care", 60, "discharged"),
)
"""Patient p's series: `waiting` in run 1 from 0, admitted at 40, the run
ended by its terminal state at 60."""

_C26_TABLES = {
    "hold": (_HOLDERS_READ, "care:waiting:admit"),
    "wait": (_WAITERS_READ, "care:waiting:admit"),
    "request": (_ENGINE_WAITER_READ, "care:waiting:book"),
}
"""Each reading C26 makes, with the claim its row names."""

_C26_LIFECYCLES = [{"kind": "patient", "lifecycle": "care", "terminal": ["discharged"]}]


def _c26_ends(
    table: str,
    joined: int,
    left: int | None,
    *,
    deactivated: int | None = None,
    claimed: bool = True,
) -> tuple[object, ...] | None:
    """C26's verdict on one row of `table` naming patient p: the instants it
    outlives (record, run, state), or None when it passes. A request's `left`
    is the first value of its status series other than `waiting`."""
    hold, rule = _C26_TABLES[table]
    columns: dict[str, object] = {
        "fork_path": "trunk",
        "record_id": "x",
        hold.kind: "patient",
        hold.subject: "p",
        hold.claim: rule if claimed else None,
        hold.joined: joined,
    }
    history = [("patient", "p", *row) for row in _C26_HISTORY]
    if hold.left is None:
        history.append(("engine__waiter", "x", "status", joined, "waiting"))
        if left is not None:
            history.append(("engine__waiter", "x", "status", left, "booked"))
    else:
        columns[hold.left] = left
    with duckdb.connect() as conn:
        conn.execute(
            "CREATE TABLE h (fork_path VARCHAR, kind VARCHAR, record_id VARCHAR, "
            "property VARCHAR, sim_time BIGINT, value VARCHAR)"
        )
        conn.executemany(
            "INSERT INTO h VALUES ('trunk', ?, ?, ?, ?, ?)", [list(r) for r in history]
        )
        conn.execute(
            "CREATE TABLE r AS SELECT 'trunk' AS fork_path, 'p' AS record_id, "
            "?::BIGINT AS deactivated_at",
            [deactivated],
        )
        names = ", ".join(f'"{name}"' for name in columns)
        conn.execute(
            f"CREATE TABLE t AS SELECT * FROM (VALUES ({', '.join('?' * len(columns))}"
            f")) AS v({names})",
            list(columns.values()),
        )
        rows = hold_rows_sql("t", hold, "engine__waiter", "h")
        breaks = hold_breaks_sql(rows, holder_records_sql([("patient", "r")]), "h")
        found = conn.execute(
            f"SELECT record_end, run_end, state_end FROM ({breaks})",
            [_C26_LIFECYCLES],
        ).fetchall()
    return found[0] if found else None


class TestC26:
    """C26: no hold or wait outlives its record or the run that took it; no
    wait outlives its record's stay in the state its claim names; no request
    waits past its subject's end or, with a `book_rule`, its stay in that
    rule's state."""

    def test_passes_on_spanning(self, base_fixtures: dict[str, Path]) -> None:
        """C26 passes on spanning: a03 leaves ward b01 at 22 as its run ends,
        and waits on c01 from 30, the instant of its state and run rows."""
        _assert_passes_clean(base_fixtures["spanning"], "C26")

    @pytest.mark.parametrize("name", sorted(_C26_MESSAGE_PARTS))
    def test_variant_fails_naming_the_row(
        self, name: str, base_fixtures: dict[str, Path]
    ) -> None:
        """A hold past its record's end or its run's, and a wait past its
        state, each fail C26 naming table, owner, record and instant."""
        _assert_variant(
            base_fixtures[name], _by_name(name), "C26", _C26_MESSAGE_PARTS[name]
        )

    @pytest.mark.parametrize("table", ["hold", "wait"])
    @pytest.mark.parametrize(
        ("left", "ends"),
        [
            pytest.param(50, None, id="at_the_record_end"),
            pytest.param(51, (50, None, None), id="past_the_record_end"),
        ],
    )
    def test_record_clause(
        self, table: str, left: int, ends: tuple[object, ...] | None
    ) -> None:
        """A hold or wait from 40, its patient deactivated at 50: ending at 50
        passes, at 51 fails (the admission at 40 is at the join instant)."""
        assert _c26_ends(table, 40, left, deactivated=50) == ends

    @pytest.mark.parametrize(
        ("left", "ends"),
        [
            pytest.param(60, None, id="at_the_runs_end"),
            pytest.param(61, (None, 60, None), id="past_the_runs_end"),
            pytest.param(None, (None, 60, None), id="open"),
        ],
    )
    def test_run_clause(
        self, left: int | None, ends: tuple[object, ...] | None
    ) -> None:
        """A hold from 10 in run 1, over at 60: kept across the admission at
        40, it fails only past 60."""
        assert _c26_ends("hold", 10, left) == ends

    @pytest.mark.parametrize(
        ("left", "ends"),
        [
            pytest.param(40, None, id="at_the_state_end"),
            pytest.param(41, (None, None, 40), id="past_the_state_end"),
            pytest.param(None, (None, 60, 40), id="open_after_the_state_was_left"),
        ],
    )
    def test_state_clause(
        self, left: int | None, ends: tuple[object, ...] | None
    ) -> None:
        """A wait from 10 for `care:waiting`, its patient admitted at 40: it
        fails past 40, and an open one fails beside the run clause."""
        assert _c26_ends("wait", 10, left) == ends

    @pytest.mark.parametrize(
        ("joined", "ends"),
        [
            pytest.param(40, None, id="joined_at_the_state_row"),
            pytest.param(39, (None, None, 40), id="joined_before_it"),
        ],
    )
    def test_state_row_at_the_join_is_not_counted(
        self, joined: int, ends: tuple[object, ...] | None
    ) -> None:
        """A wait to 59: the admission at its join instant may have come
        before the join, so only a later row ends the stay."""
        assert _c26_ends("wait", joined, 59) == ends

    @pytest.mark.parametrize(
        ("left", "claimed", "ends"),
        [
            pytest.param(40, True, None, id="booked_as_the_state_is_left"),
            pytest.param(41, True, (None, None, 40), id="booked_after_it"),
            pytest.param(None, True, (None, None, 40), id="still_waiting"),
            pytest.param(None, False, None, id="no_book_rule"),
        ],
    )
    def test_request_state_clause(
        self, left: int | None, claimed: bool, ends: tuple[object, ...] | None
    ) -> None:
        """A request from 10: with a `book_rule` it stops waiting by the
        admission at 40; with none it is held to its subject alone, and no
        run holds it."""
        assert _c26_ends("request", 10, left, claimed=claimed) == ends

    @pytest.mark.parametrize(
        ("requested", "left", "ends"),
        [
            pytest.param(45, 50, None, id="stops_at_the_end"),
            pytest.param(45, 51, (50, None, None), id="stops_after_it"),
            pytest.param(50, None, (50, None, None), id="requested_at_the_end"),
            pytest.param(51, None, None, id="requested_after_the_end"),
        ],
    )
    def test_request_record_clause(
        self, requested: int, left: int | None, ends: tuple[object, ...] | None
    ) -> None:
        """A request with no `book_rule` on a patient deactivated at 50: one
        waiting past 50 fails; a subject that ended before the request binds
        nothing."""
        assert (
            _c26_ends("request", requested, left, deactivated=50, claimed=False) == ends
        )


# ---------------------------------------------------------------------------
# The catalog-probe rule
# ---------------------------------------------------------------------------

_CATALOG_ABSENT: dict[str, tuple[SpanningVariant, tuple[str, ...]]] = {
    "records__patient": (
        _local(
            _database_defect(
                "probe_patient_absent", ('DROP TABLE "records__patient"',)
            ),
            "the sidecar names records__patient; the catalog lacks it (C9's "
            "pinned patient type then cannot resolve, which fails C9)",
            "C2",
            "C9",
        ),
        ("C6", "C7", "C10", "C11", "C13", "C17", "C18", "C19"),
    ),
    "records__engine__queue": (
        _local(
            _database_defect(
                "probe_queue_absent", ('DROP TABLE "records__engine__queue"',)
            ),
            "the sidecar names records__engine__queue; the catalog lacks it",
            "C2",
        ),
        ("C6", "C7", "C11", "C13", "C16", "C17", "C19"),
    ),
    "membership__ward__capacity__holders": (
        _local(
            _database_defect(
                "probe_holders_absent",
                ('DROP TABLE "membership__ward__capacity__holders"',),
            ),
            "the sidecar names membership__ward__capacity__holders; the catalog "
            "lacks it",
            "C2",
        ),
        ("C10", "C17", "C20"),
    ),
    "records__ward": (
        _local(
            _database_defect("probe_ward_absent", ('DROP TABLE "records__ward"',)),
            "the sidecar names records__ward; the catalog lacks it (C9's pinned "
            "ward type then cannot resolve, which fails C9)",
            "C2",
            "C9",
        ),
        ("C6", "C7", "C11", "C13", "C17", "C19"),
    ),
}


class TestCatalogProbe:
    """A sidecar-named table the catalog lacks fails C2; each data check that
    would read it records a skip instead of raising; C9 fails on a pinned type."""

    @pytest.mark.parametrize("table", sorted(_CATALOG_ABSENT))
    def test_absent_table_is_skipped_by_data_checks(
        self, table: str, tmp_path: Path
    ) -> None:
        """validate fails exactly the variant's set; every data check reading
        the table passes with a skip naming it."""
        variant, skipping = _CATALOG_ABSENT[table]
        emit_dir = _write_variant(tmp_path, variant)
        assert _failed_checks(emit_dir) == variant.fails
        for check_id in skipping:
            result = _check(emit_dir, check_id)
            assert result.passed is True, (check_id, result.messages)
            assert any(f"'{table}'" in s for s in result.skips), (
                check_id,
                result.skips,
            )

    def test_pinned_type_absent_fails_c9(self, tmp_path: Path) -> None:
        """C9 fails, not skips, when a pinned type's records table is absent."""
        variant, _ = _CATALOG_ABSENT["records__patient"]
        _assert_variant(
            _write_variant(tmp_path, variant), variant, "C9", ("'patient'", "absent")
        )


# ---------------------------------------------------------------------------
# A column a check reads that the sidecar does not declare
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _ReadColumn:
    """One column the data checks read, on one table of the requests fixture
    (`build_spanning_requests`).

    Attributes:
        table: Its table.
        column: The column.
        checks: The checks that read it.
        also: The further checks its absence from a table with rows fails.
        also_empty: The checks its absence fails when `_EMPTIED[table]` hold
            no row (C17 among them where a table left with rows names a row
            of the emptied one).
    """

    table: str
    column: str
    checks: frozenset[str]
    also: frozenset[str]
    also_empty: frozenset[str]


_HOLDERS = "membership__ward__capacity__holders"
_WAITERS = "membership__engine__queue__waiters"
_ROLES_BOUND = "membership__patient__roles__bound"
_DECISIONS = "records__engine__decision"
_DECISION_BINDINGS = "membership__engine__decision__bindings"
_REQUESTS = "records__engine__waiter"
_PATIENTS = "records__patient"
_WARDS = "records__ward"
_QUEUES = "records__engine__queue"

_EMPTIED: dict[str, tuple[str, ...]] = {
    _HOLDERS: (_HOLDERS,),
    _WAITERS: (_WAITERS,),
    _ROLES_BOUND: (_ROLES_BOUND,),
    _DECISIONS: (_DECISIONS, _DECISION_BINDINGS),
    _DECISION_BINDINGS: (_DECISION_BINDINGS,),
    _REQUESTS: (_REQUESTS,),
    _PATIENTS: (
        _PATIENTS,
        _ROLES_BOUND,
        "membership__patient__roles__output",
        "membership__patient__presence__claims",
        _HOLDERS,
        _WAITERS,
        _DECISIONS,
        _DECISION_BINDINGS,
        _REQUESTS,
    ),
    _WARDS: (_WARDS, _HOLDERS, _QUEUES, _WAITERS),
    _QUEUES: (_QUEUES, _WAITERS),
    "history": ("history",),
}
"""Each table, then the tables whose rows need its rows."""


def _reads(
    table: str,
    columns: tuple[str, ...],
    checks: set[str],
    also: frozenset[str] = frozenset(),
    also_empty: frozenset[str] = frozenset(),
) -> tuple[_ReadColumn, ...]:
    """One `_ReadColumn` per column of `columns`, all read by `checks` and by
    the identity checks `_IDENTITY_READS` names for it."""
    return tuple(
        _ReadColumn(
            table,
            column,
            frozenset(checks) | _IDENTITY_READS.get((table, column), frozenset()),
            also,
            also_empty,
        )
        for column in columns
    )


_C4 = frozenset({"C4"})
_C5 = frozenset({"C5"})

_C17 = frozenset({"C17"})
_C20 = frozenset({"C20"})
_C17_C19 = frozenset({"C17", "C19"})
_C17_C20 = frozenset({"C17", "C20"})

_IDENTITY_READS: dict[tuple[str, str], frozenset[str]] = {
    **{(_HOLDERS, column): _C20 for column in ("fork_path", "joined_sim_time")},
    (_HOLDERS, "join_index"): _C20,
    (_HOLDERS, "record_id"): _C17_C20,
    (_WAITERS, "fork_path"): _C17_C20,
    (_WAITERS, "record_id"): _C17_C20,
    (_WAITERS, "joined_sim_time"): _C20,
    **{(_ROLES_BOUND, column): _C20 for column in ("fork_path", "joined_sim_time")},
    (_ROLES_BOUND, "record_id"): _C17_C20,
    (_DECISION_BINDINGS, "fork_path"): _C20,
    (_DECISION_BINDINGS, "record_id"): _C17_C20,
    **{(table, "fork_path"): _C17 for table in (_REQUESTS, _DECISIONS, _QUEUES)},
    **{(table, "record_id"): _C17_C19 for table in (_REQUESTS, _DECISIONS, _QUEUES)},
    **{(table, "ref_kind__subject"): _C17 for table in (_REQUESTS, _DECISIONS)},
    (_DECISIONS, "origin"): frozenset({"C19"}),
    **{
        (table, column): _C17_C19
        for table in (_PATIENTS, _WARDS)
        for column in ("fork_path", "record_id")
    },
}
"""The columns C17 (a reference's source and target, an `ids_of_kind_in`
element's membership and owner, a member kind), C19 (a type's or engine kind's
origins) and C20 (a membership's join order) read, by table, beyond the checks
`_READ_COLUMNS` lists with them."""

_READ_COLUMNS = (
    *_reads(
        _HOLDERS,
        ("fork_path", "record_id", "joined_sim_time"),
        {"C10", "C21", "C24", "C26"},
        _C4,
        _C4,
    ),
    *_reads(_HOLDERS, ("left_sim_time",), {"C10", "C21", "C26"}, _C4, _C4),
    *_reads(_HOLDERS, ("join_index",), {"C24"}, _C4, _C4),
    *_reads(_HOLDERS, ("member__subject__kind", "member__subject__id"), {"C10", "C26"}),
    *_reads(_HOLDERS, ("elem__claim",), {"C26"}),
    *_reads(
        _WAITERS,
        ("fork_path", "record_id", "joined_sim_time"),
        {"C10", "C21", "C24", "C26"},
        _C4,
        _C4,
    ),
    *_reads(_WAITERS, ("left_sim_time",), {"C10", "C21", "C26"}, _C4, _C4),
    *_reads(_WAITERS, ("member__subject__kind", "member__subject__id"), {"C10", "C26"}),
    *_reads(_WAITERS, ("elem__on_acquired_rule",), {"C26"}),
    *_reads(
        _REQUESTS,
        ("fork_path", "record_id"),
        {"C18", "C21", "C23", "C24", "C26"},
        _C5,
        _C5,
    ),
    *_reads(
        _REQUESTS,
        ("prop__lifecycle", "prop__run"),
        {"C18"},
        also_empty=frozenset({"C6"}),
    ),
    *_reads(
        _REQUESTS, ("prop__subject",), {"C18", "C26"}, _C5, frozenset({"C5", "C6"})
    ),
    *_reads(
        _REQUESTS,
        ("ref_kind__subject",),
        {"C18", "C26"},
        frozenset({"C3", "C5"}),
        frozenset({"C3", "C5", "C6"}),
    ),
    *_reads(
        _REQUESTS,
        ("prop__requested_at", "prop__book_rule"),
        {"C26"},
        also_empty=frozenset({"C6"}),
    ),
    *_reads(
        _PATIENTS,
        ("fork_path", "record_id"),
        {"C10", "C18", "C21", "C23", "C24", "C26"},
        _C5,
        frozenset({"C5", "C6", "C17"}),
    ),
    *_reads(
        _PATIENTS,
        ("deactivated_at",),
        {"C21", "C26"},
        _C5,
        frozenset({"C5", "C6", "C17"}),
    ),
    *_reads(
        _PATIENTS,
        ("prop__state__care", "prop__run__care"),
        {"C18"},
        frozenset({"C11", "C12"}),
        frozenset({"C6", "C11", "C12", "C17"}),
    ),
    *_reads(
        _PATIENTS,
        ("prop__entered__care",),
        {"C18"},
        frozenset({"C12"}),
        frozenset({"C6", "C12", "C17"}),
    ),
    *_reads(
        _DECISIONS,
        ("fork_path", "record_id"),
        {"C10", "C18", "C21", "C23", "C24"},
        _C5,
        _C5,
    ),
    *_reads(_DECISIONS, ("created_sim_time",), {"C21", "C23", "C24"}, _C5, _C5),
    *_reads(_DECISIONS, ("active", "origin"), {"C24"}, _C5, _C5),
    *_reads(_DECISIONS, ("deactivated_at",), {"C21"}, _C5, _C5),
    *_reads(_DECISIONS, ("last_mutation_sim_time",), {"C21", "C24"}, _C5, _C5),
    *_reads(_DECISIONS, ("record_index",), {"C23", "C24"}, _C5, _C5),
    *_reads(_DECISIONS, ("prop__lifecycle", "prop__run"), {"C18"}),
    *_reads(_DECISIONS, ("prop__subject",), {"C18"}, _C5, _C5),
    *_reads(
        _DECISIONS,
        ("ref_kind__subject",),
        {"C18"},
        frozenset({"C3", "C5"}),
        frozenset({"C3", "C5"}),
    ),
    *_reads(
        _ROLES_BOUND,
        ("fork_path", "record_id"),
        {"C10", "C18", "C21", "C24"},
        _C4,
        _C4,
    ),
    *_reads(_ROLES_BOUND, ("joined_sim_time",), {"C10", "C21", "C24"}, _C4, _C4),
    *_reads(_ROLES_BOUND, ("elem__lifecycle", "elem__run", "elem__role_name"), {"C18"}),
    *_reads(
        _ROLES_BOUND,
        ("member__bound__kind",),
        {"C10", "C18"},
        frozenset({"C12"}),
        frozenset({"C12"}),
    ),
    *_reads(
        _DECISION_BINDINGS,
        ("fork_path", "record_id"),
        {"C10", "C18", "C21", "C24"},
        _C4,
        _C4,
    ),
    *_reads(_DECISION_BINDINGS, ("elem__role_name",), {"C18"}),
    *_reads(_DECISION_BINDINGS, ("member__bound__kind",), {"C10", "C18"}),
    *_reads(
        "history",
        ("fork_path",),
        {"C21", "C22", "C24", "C26"},
        _C4,
        frozenset({"C4", "C11", "C13"}),
    ),
    *_reads("history", ("kind", "property"), {"C18", "C22", "C24", "C26"}, _C4, _C4),
    *_reads(
        "history",
        ("record_id", "sim_time"),
        {"C18", "C21", "C22", "C24", "C26"},
        _C4,
        frozenset({"C4", "C11"}),
    ),
    *_reads(
        "history",
        ("value",),
        {"C18", "C22", "C24", "C26"},
        _C4,
        frozenset({"C4", "C11", "C13"}),
    ),
    *_reads(
        _WARDS,
        ("fork_path", "record_id"),
        {"C10", "C21", "C23", "C24", "C25"},
        _C5,
        frozenset({"C5", "C6", "C17"}),
    ),
    *_reads(
        _QUEUES,
        ("fork_path", "record_id"),
        {"C10", "C21", "C23", "C24"},
        _C5,
        frozenset({"C5", "C17"}),
    ),
)
"""Every column C10, C18 and C21 to C26 read through the sidecar's
declaration, on each table of the fixture that one of them reads it on: C10's
membership and member-pair columns and the identity of the records rows an
owner or a member pair names; C18's lifecycle columns of a records table, its
history states, its role, binding and engine-row columns and the identity of
the records rows they join; C21's instants; C22's history
series; C23's record order; C24's structural never-NULL columns; C25's
presentation key read; C26's holds, waits, requests, their records and their
history. The further checks are the table's own structural check (C4, C5),
those the column's declaration answers to, and on an empty table those the
rows left behind answer to."""


def _read_id(read: _ReadColumn) -> str:
    """A test id naming the column's table and name."""
    return f"{read.table}.{read.column}"


def _write_requests(tmp_path: Path, defect: Defect) -> dict[str, CheckResult]:
    """Build the requests fixture with `defect` into tmp_path and validate it.

    Returns:
        Each check id -> its result.
    """
    dest = tmp_path / defect.name
    dest.mkdir()
    build_spanning_requests(dest, defect)
    with open_emit(dest) as emit:
        return {result.check: result for result in validate(emit).results}


def _failed(results: dict[str, CheckResult]) -> frozenset[str]:
    """The ids of the checks that fail among `results`."""
    return frozenset(check for check, result in results.items() if not result.passed)


def _column_skips(results: dict[str, CheckResult], read: _ReadColumn) -> list[str]:
    """Every skip of a check that reads `read` for a column of `read.table`
    the catalog lacks."""
    return [
        skip
        for check in sorted(read.checks)
        for skip in results[check].skips
        if f"table {read.table!r} lacks columns" in skip
    ]


class TestUndeclaredColumn:
    """A column a check reads that the sidecar does not declare fails the check
    on a table with rows and passes on an empty one, a skip in neither; a
    column the sidecar declares and the catalog lacks is C2's, and a skip."""

    @pytest.mark.parametrize("read", _READ_COLUMNS, ids=_read_id)
    def test_table_with_rows_fails_naming_both(
        self, read: _ReadColumn, tmp_path: Path
    ) -> None:
        """Undeclared on a table with rows: every check that reads it fails
        naming both."""
        results = _write_requests(
            tmp_path,
            _drop_column_defect("undeclared_with_rows", read.table, read.column),
        )
        assert _failed(results) == read.checks | read.also
        for check in read.checks:
            assert (
                f"{check}: table {read.table!r} lacks column {read.column!r}"
                in results[check].messages
            ), results[check].messages
        assert _column_skips(results, read) == []

    @pytest.mark.parametrize("read", _READ_COLUMNS, ids=_read_id)
    def test_empty_table_passes(self, read: _ReadColumn, tmp_path: Path) -> None:
        """Undeclared on an empty table: every check that reads it passes with
        no message and no skip."""
        emptied = _EMPTIED[read.table]
        results = _write_requests(
            tmp_path,
            _database_defect(
                "undeclared_empty",
                (
                    *(f'DELETE FROM "{table}"' for table in emptied),
                    f'ALTER TABLE "{read.table}" DROP COLUMN "{read.column}"',
                ),
                *(
                    partial(_set_table, table=table, members={"rows": 0})
                    for table in emptied
                ),
                partial(_drop_column, table=read.table, column=read.column),
            ),
        )
        assert _failed(results) == read.also_empty
        for check in read.checks:
            messages = results[check].messages
            if check in read.also_empty:
                # It fails for what the emptying broke elsewhere, never for
                # the column.
                assert not any(repr(read.column) in m for m in messages), messages
            else:
                assert messages == (), messages
        assert _column_skips(results, read) == []

    @pytest.mark.parametrize("read", _READ_COLUMNS, ids=_read_id)
    def test_declared_but_absent_from_catalog_is_skipped(
        self, read: _ReadColumn, tmp_path: Path
    ) -> None:
        """Declared, and absent from the catalog: only C2 fails, and every
        check that reads it passes with a skip naming table and column."""
        results = _write_requests(
            tmp_path,
            _database_defect(
                "absent_from_catalog",
                (f'ALTER TABLE "{read.table}" DROP COLUMN "{read.column}"',),
            ),
        )
        assert _failed(results) == {"C2"}
        for check in read.checks:
            assert any(
                f"{check}: table {read.table!r} lacks columns" in skip
                and repr(read.column) in skip
                for skip in results[check].skips
            ), results[check].skips


@pytest.mark.nonconformant_emit(
    checks={"C5", "C17"},
    reason="ward's entry and table lack record_id while a patient names a ward",
)
def test_a_reference_into_an_empty_target_lacking_its_identity_fails_c17(
    tmp_path: Path,
) -> None:
    """The ward table is empty and lacks `record_id`: it breaks nothing of its
    own, but a patient's reference into it resolves to no row, so C17 fails
    naming the patient, with no skip."""
    listed = (OriginDecl("listed", "listed"),)
    write_emit(
        tmp_path,
        types=(
            TypeDecl(name="ward", role="dimension", origins=listed),
            TypeDecl(
                name="patient",
                role="fact",
                origins=listed,
                properties=(
                    prop_column(
                        "prop__ward",
                        "VARCHAR",
                        history_tracked=False,
                        temporal_class="constant",
                        references="ward",
                    ),
                ),
            ),
        ),
        rows={
            "records__patient": [
                {**structural_row("p1", 0, 0, 0, "listed", None), "prop__ward": "w1"}
            ],
        },
        branches=(
            {"fork_path": "trunk", "parent": None, "slice_at": 100, "replication": ""},
        ),
        defect=_drop_column_defect(
            "ward_without_record_id", "records__ward", "record_id"
        ),
    )
    result = _check(tmp_path, "C17")
    assert result.passed is False
    assert any(
        "'p1'" in message and "resolves to 0 rows of 'records__ward'" in message
        for message in result.messages
    ), result.messages
    assert result.skips == ()


# ---------------------------------------------------------------------------
# DuckDB's filter pushdown on a column emptied by UPDATE
# ---------------------------------------------------------------------------

_THINGS = 40
"""Enough rows for DuckDB to store `level` run-length encoded."""

_EMPTIED_AT = 50


def _write_emptied_world(
    dest: Path, *, history_emptied: bool, required: bool = False
) -> Path:
    """Write one type `thing` whose tracked BIGINT `level` runs long, then empty
    the stored column with an UPDATE.

    Args:
        dest: An existing, empty directory.
        history_emptied: Whether each series ends on a NULL row, so that history
            agrees with the emptied cells.
        required: Whether `level` carries `required` (never NULL) rather than
            `may_be_emptied`.

    Returns:
        dest.
    """
    ids = [f"t{i:02d}" for i in range(_THINGS)]
    history = [
        history_row("thing", record_id, "level", 0, str(i // 20))
        for i, record_id in enumerate(ids)
    ]
    if history_emptied:
        history += [
            history_row("thing", record_id, "level", _EMPTIED_AT, None)
            for record_id in ids
        ]
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="thing",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                properties=(
                    prop_column(
                        "prop__level",
                        "BIGINT",
                        history_tracked=True,
                        temporal_class="tracked",
                        required=True if required else None,
                        may_be_emptied=None if required else True,
                    ),
                ),
            ),
        ),
        rows={
            "history": history,
            "records__thing": [
                {
                    **structural_row(record_id, i, 0, _EMPTIED_AT, "listed", None),
                    "prop__level": i // 20,
                }
                for i, record_id in enumerate(ids)
            ],
        },
        branches=(
            {"fork_path": "trunk", "parent": None, "slice_at": 100, "replication": ""},
        ),
    )
    with duckdb.connect(str(dest / "run.duckdb")) as conn:
        conn.execute("UPDATE records__thing SET prop__level = NULL")
    return dest


class TestColumnEmptiedByUpdate:
    """DuckDB 1.3.2 answers a pushed-down NULL test wrongly on a run-length
    encoded column emptied by UPDATE; the checks' verdicts hold on one."""

    def test_null_count_is_right_only_without_pushdown(self, tmp_path: Path) -> None:
        """A plain NULL count over the emptied column is wrong on the connection
        as opened, and right under the setting the checks run with."""
        count = "SELECT count(*) FROM records__thing WHERE prop__level IS NULL"
        with open_emit(_write_emptied_world(tmp_path, history_emptied=True)) as emit:
            pushed_down = emit.query(count, ())[0][0]
            with _without_filter_pushdown(emit):
                assert emit.query(count, ())[0][0] == _THINGS
        assert pushed_down != _THINGS, (
            "DuckDB now answers a pushed-down NULL test right: the checks need no "
            "pushdown setting, and conformance.md § DuckDB's filter pushdown is off "
            "for the NULL tests may be dropped"
        )

    def test_c6_and_c13_pass_when_history_agrees(self, tmp_path: Path) -> None:
        """Every series ends on NULL, as its emptied cell: C6 and C13, and the
        whole procedure, pass."""
        emit_dir = _write_emptied_world(tmp_path, history_emptied=True)
        _assert_passes_clean(emit_dir, "C6")
        _assert_passes_clean(emit_dir, "C13")
        assert _failed_checks(emit_dir) == frozenset()

    @pytest.mark.nonconformant_emit(
        checks={"C6"}, reason="the cells are emptied and their history is not"
    )
    def test_c6_sees_every_emptied_cell(self, tmp_path: Path) -> None:
        """No series has a NULL row: C6 names each of the emptied cells."""
        emit_dir = _write_emptied_world(tmp_path, history_emptied=False)
        messages = _check(emit_dir, "C6").messages
        assert len(messages) == _THINGS
        assert all("records cell is NULL" in message for message in messages)
        assert _failed_checks(emit_dir) == frozenset({"C6"})

    @pytest.mark.nonconformant_emit(
        checks={"C6", "C24"},
        reason="a required column is emptied and its history is not",
    )
    def test_c24_sees_every_emptied_never_null_cell(self, tmp_path: Path) -> None:
        """`level` is `required`: C24 names each of the emptied cells."""
        emit_dir = _write_emptied_world(tmp_path, history_emptied=False, required=True)
        messages = _check(emit_dir, "C24").messages
        assert len(messages) == _THINGS
        assert all("column 'prop__level'" in message for message in messages)
        assert _failed_checks(emit_dir) == frozenset({"C6", "C24"})

    @pytest.mark.nonconformant_emit(
        checks={"C13"}, reason="one record's genesis row is deleted"
    )
    def test_c13_sees_a_missing_genesis_row(self, tmp_path: Path) -> None:
        """One record of the emptied column lacks its genesis row: C13 names
        that record alone."""
        emit_dir = _write_emptied_world(tmp_path, history_emptied=True)
        with duckdb.connect(str(emit_dir / "run.duckdb")) as conn:
            conn.execute("DELETE FROM history WHERE record_id = 't07' AND sim_time = 0")
        sidecar_path = emit_dir / "base.json"
        sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
        _shift_rows(sidecar, table="history", delta=-1)
        sidecar_path.write_text(json.dumps(sidecar, sort_keys=True), encoding="utf-8")
        (message,) = _check(emit_dir, "C13").messages
        assert "record_id='t07'" in message
        assert _failed_checks(emit_dir) == frozenset({"C13"})
