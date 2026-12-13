"""Tests for the records-column taxonomy (`records_column_role`,
`ref_index_sibling`, `ref_sibling_property`), the structural-temporal surface
(`structural_instant_columns`, `records_structural_column_is_mutable`), and the
presentation-key type surface (`presentation_id_type`, `is_declared_type_name`,
`cast_to_declared_type`).

Pure name classification, except `presentation_id_type`, read over the
spanning presentation variants' sidecars.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.spanning import (
    write_spanning_presentation,
    write_spanning_presentation_typed,
)

from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import SidecarStructureError
from fabulexa_forge.reader.records_columns import (
    REF_INDEX_PREFIX,
    StructuralInstant,
    cast_to_declared_type,
    is_declared_type_name,
    presentation_id_type,
    records_column_role,
    records_structural_column_is_mutable,
    ref_index_sibling,
    ref_sibling_property,
    structural_instant_columns,
)

if TYPE_CHECKING:
    from pathlib import Path
    from typing import Literal

# ---------------------------------------------------------------------------
# records_column_role: positive classification per role
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    ["fork_path", "record_id", "record_index", "ref_index__group", "ref_index__x"],
)
def test_identity_names_classify_identity(name: str) -> None:
    """fork_path, record_id, record_index, and any ref_index__<name> -> identity."""
    assert records_column_role(name) == "identity"


@pytest.mark.parametrize(
    "name", ["origin", "origin_number", "ref_kind__holder", "ref_kind__x"]
)
def test_format_fifteen_identity_names_classify_identity(name: str) -> None:
    """origin, origin_number and any ref_kind__<name> -> identity, as the
    contract classes them."""
    assert records_column_role(name) == "identity"


def test_presentation_id_classifies_presentation() -> None:
    """presentation_id -> presentation."""
    assert records_column_role("presentation_id") == "presentation"


@pytest.mark.parametrize(
    "name",
    ["created_sim_time", "active", "deactivated_at", "last_mutation_sim_time"],
)
def test_lifecycle_names_classify_lifecycle(name: str) -> None:
    """All four lifecycle column names -> lifecycle."""
    assert records_column_role(name) == "lifecycle"


@pytest.mark.parametrize("name", ["prop__name", "prop__status", "prop__x"])
def test_prop_prefixed_names_classify_payload(name: str) -> None:
    """prop__<name> -> payload."""
    assert records_column_role(name) == "payload"


@pytest.mark.parametrize(
    "name",
    [
        "prop__state__stay",
        "prop__run__stay",
        "prop__entered__stay",
        "prop__capacity__queue",
        "prop__booking__horizon",
        "prop__referred_by",
    ],
)
def test_engine_written_prop_names_classify_payload(name: str) -> None:
    """An engine-written prop__ column (lifecycle, capacity, booking, parent
    link) -> payload, like any prop__ column; no new role exists."""
    assert records_column_role(name) == "payload"


# ---------------------------------------------------------------------------
# records_column_role: no-role names -- total, no fuzzy matching
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        "member__entity__id",
        "elem__role_name",
        "kind",
        "property",
        "sim_time",
        "value",
        "",
        "props__x",
        "ref_index_x",
        "ref_index__",
        "ref_kind_x",
        "ref_kind__",
        "origins",
        "origin_id",
        "join_index",
        "prop__",
    ],
)
def test_unclassifiable_names_return_none(name: str) -> None:
    """member__*, history-style names, '', and near-miss prefixes -> None.

    No fuzzy matching: a single-underscore near-miss of `ref_index__` /
    `ref_kind__`, an empty-suffix prefix hit, a near-miss of `origin`, and the
    membership-only `join_index` all fail to classify.
    """
    assert records_column_role(name) is None


# ---------------------------------------------------------------------------
# ref_index_sibling
# ---------------------------------------------------------------------------


def test_ref_index_sibling_pairs_with_prop_name() -> None:
    """ref_index_sibling('prop__group') == 'ref_index__group'."""
    assert ref_index_sibling("prop__group") == "ref_index__group"


def test_ref_index_sibling_uses_the_shared_prefix_constant() -> None:
    """The minted sibling name always starts with REF_INDEX_PREFIX."""
    assert ref_index_sibling("prop__anything").startswith(REF_INDEX_PREFIX)


@pytest.mark.parametrize("name", ["record_id", "presentation_id", "props__x", ""])
def test_ref_index_sibling_raises_for_non_prop_name(name: str) -> None:
    """A non-prop__-prefixed name raises ValueError."""
    with pytest.raises(ValueError, match="prop__"):
        ref_index_sibling(name)


# ---------------------------------------------------------------------------
# ref_sibling_property
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("ref_index__head", "prop__head"),
        ("ref_kind__head", "prop__head"),
        ("ref_index__capacity__queue", "prop__capacity__queue"),
    ],
)
def test_ref_sibling_property_names_the_followed_prop(name: str, expected: str) -> None:
    """Both identity-sibling prefixes map to the `prop__<name>` they follow."""
    assert ref_sibling_property(name) == expected


def test_ref_sibling_property_inverts_ref_index_sibling() -> None:
    """ref_sibling_property undoes ref_index_sibling."""
    assert ref_sibling_property(ref_index_sibling("prop__group")) == "prop__group"


@pytest.mark.parametrize(
    "name",
    [
        "prop__head",
        "record_index",
        "origin",
        "ref_index__",
        "ref_kind__",
        "ref_index_head",
        "ref_kind_head",
        "",
    ],
)
def test_ref_sibling_property_none_for_non_sibling_name(name: str) -> None:
    """Any name that is not `ref_index__<name>` / `ref_kind__<name>` -> None,
    an empty-suffix prefix hit and a single-underscore near-miss included."""
    assert ref_sibling_property(name) is None


# ---------------------------------------------------------------------------
# structural_instant_columns
# ---------------------------------------------------------------------------


def test_structural_instant_columns_records() -> None:
    """records category maps its three lifecycle columns to their instants."""
    assert structural_instant_columns("records") == {
        "created_sim_time": "created",
        "deactivated_at": "closed",
        "last_mutation_sim_time": "last_touched",
    }


def test_structural_instant_columns_fixed() -> None:
    """fixed category maps sim_time to 'changed'."""
    assert structural_instant_columns("fixed") == {"sim_time": "changed"}


def test_structural_instant_columns_membership() -> None:
    """membership category maps joined_sim_time / left_sim_time."""
    assert structural_instant_columns("membership") == {
        "joined_sim_time": "joined",
        "left_sim_time": "left",
    }


def test_structural_instant_columns_unrecognised_category_raises() -> None:
    """An unrecognised category raises ValueError naming the value."""
    with pytest.raises(ValueError, match="bogus"):
        structural_instant_columns("bogus")


def test_structural_instant_columns_vocabulary_totality() -> None:
    """The union of returned instants across the three categories is exactly
    the six-member StructuralInstant vocabulary, each appearing once."""
    import typing

    all_instants = [
        instant
        for category in ("records", "fixed", "membership")
        for instant in structural_instant_columns(category).values()
    ]
    assert sorted(all_instants) == sorted(typing.get_args(StructuralInstant))
    assert len(all_instants) == len(set(all_instants))


# ---------------------------------------------------------------------------
# records_structural_column_is_mutable
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["active", "deactivated_at", "last_mutation_sim_time"])
def test_records_structural_column_is_mutable_true(name: str) -> None:
    """active, deactivated_at, last_mutation_sim_time may change after creation."""
    assert records_structural_column_is_mutable(name) is True


@pytest.mark.parametrize(
    "name",
    [
        "created_sim_time",
        "fork_path",
        "record_id",
        "record_index",
        "presentation_id",
        "origin",
        "origin_number",
    ],
)
def test_records_structural_column_is_mutable_false(name: str) -> None:
    """created_sim_time, fork_path, record_id, record_index, presentation_id,
    origin and origin_number are set once."""
    assert records_structural_column_is_mutable(name) is False


@pytest.mark.parametrize("name", ["prop__status", "ref_index__owner", "sim_time"])
def test_records_structural_column_is_mutable_raises_outside_domain(
    name: str,
) -> None:
    """A prop__, ref_index__, or non-records-structural name raises ValueError."""
    with pytest.raises(ValueError, match=name):
        records_structural_column_is_mutable(name)


def test_ref_kind_column_resolves_through_its_prop_sibling() -> None:
    """A ref_kind__<name> column is identity but not a structural column: its
    mutability is its sibling prop__<name>'s sidecar question, so the
    structural half refuses it exactly as it refuses ref_index__<name>."""
    assert records_column_role("ref_kind__holder") == "identity"
    with pytest.raises(ValueError, match="ref_kind__holder"):
        records_structural_column_is_mutable("ref_kind__holder")
    with pytest.raises(ValueError, match="prop__holder"):
        records_structural_column_is_mutable("prop__holder")


# ---------------------------------------------------------------------------
# The presentation-key type surface
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql_type",
    [
        "BIGINT",
        "UBIGINT",
        "UUID",
        "DATE",
        "TIMESTAMP WITH TIME ZONE",
        "VARCHAR(12)",
        "DECIMAL(18, 3)",
    ],
)
def test_declared_type_names_have_the_shape(sql_type: str) -> None:
    """Words separated by single spaces, optionally one parenthesized list of
    one or two unsigned integers: a DuckDB type name by shape."""
    assert is_declared_type_name(sql_type) is True


@pytest.mark.parametrize("sql_type", ["BIGINT) --", "UUID; SELECT 1", "INTEGER[]", ""])
def test_non_type_names_fail_the_anchored_shape(sql_type: str) -> None:
    """A type name followed by anything (a closing parenthesis and a comment,
    a second statement, a list suffix) and the empty string fail: the grammar
    is anchored at both ends."""
    assert is_declared_type_name(sql_type) is False


@pytest.mark.parametrize(
    ("try_cast", "expected"),
    [(False, "CAST(? AS UUID)"), (True, "TRY_CAST(? AS UUID)")],
)
def test_cast_to_declared_type_renders_cast_or_try_cast(
    try_cast: bool, expected: str
) -> None:
    """A declared type renders `CAST(expr AS type)`, or `TRY_CAST` when asked."""
    assert cast_to_declared_type("?", "UUID", try_cast=try_cast) == expected


def test_cast_to_declared_type_refuses_a_non_type_name() -> None:
    """A declared type failing the shape gate raises SidecarStructureError
    naming it, rather than splicing it into SQL."""
    with pytest.raises(SidecarStructureError, match="UUID; SELECT 1"):
        cast_to_declared_type("?", "UUID; SELECT 1", try_cast=False)


def _presentation_types(emit_dir: Path) -> dict[str, str | None]:
    """`presentation_id_type` of every records table of `emit_dir`, by kind."""
    with open_emit(emit_dir) as emit:
        return {
            spec.record_kind: presentation_id_type(spec)
            for spec in emit.sidecar.tables()
            if spec.category == "records" and spec.record_kind is not None
        }


@pytest.mark.parametrize(
    ("customer_type", "expected"),
    [
        (None, {"courier": "VARCHAR", "customer": "BIGINT"}),
        ("UBIGINT", {"customer": "UBIGINT"}),
        ("UUID", {"customer": "UUID"}),
    ],
    ids=["presentation", "typed-UBIGINT", "typed-UUID"],
)
def test_presentation_id_type_reads_each_kinds_declared_type(
    tmp_path: Path,
    customer_type: Literal["UBIGINT", "UUID"] | None,
    expected: dict[str, str],
) -> None:
    """Over the presentation variant (`customer_type` None) and both typed
    variants, each kind carrying a `presentation_id` reads its declared type
    and every other records kind (order among them) reads None."""
    if customer_type is None:
        write_spanning_presentation(tmp_path, 1001, "CR-", 2, 1)
    else:
        write_spanning_presentation_typed(tmp_path, customer_type)

    types = _presentation_types(tmp_path)

    assert types["order"] is None
    assert {kind: sql_type for kind, sql_type in types.items() if sql_type} == expected
