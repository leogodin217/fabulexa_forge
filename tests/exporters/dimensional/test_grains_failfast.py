"""Fail-fast tests for grain SQL builders over a missing source table.

A records grain surfaces the reader builder's TableNotFoundError; a membership
grain locates its table through `find_membership_table` first, so an absent
(owner kind, property) pair is MembershipEdgeResolvable before any SQL is
composed. Neither silently falls back.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from fabulexa_forge.config.models import ColumnDecl, SourceDecl, TableDecl
from fabulexa_forge.errors import ExportError
from fabulexa_forge.exporters.dimensional.grains import (
    build_membership_sql,
    build_records_sql,
)
from fabulexa_forge.reader.errors import TableNotFoundError


def _make_sidecar_raising(table_name: str) -> MagicMock:
    """Return a mock Sidecar whose .columns() raises TableNotFoundError."""
    sidecar = MagicMock()
    sidecar.columns.side_effect = TableNotFoundError(
        f"no table named '{table_name}' in sidecar"
    )
    return sidecar


def _simple_records_table_decl(where_prop: str = "entity_type") -> TableDecl:
    """Minimal records-grain TableDecl with a where clause."""
    return TableDecl(
        name="dim_entity",
        role="dim",
        scd="type1",
        source=SourceDecl(
            grain="records",
            kind="entity",
            where={where_prop: "consultant"},
        ),
        key=["id"],
        columns=[ColumnDecl(name="id", **{"from": "record_id"})],
    )


def _simple_membership_table_decl(where_col: str = "elem__role_name") -> TableDecl:
    """Minimal membership-grain TableDecl with a where clause."""
    return TableDecl(
        name="fact_membership",
        role="fact",
        source=SourceDecl(
            grain="membership",
            kind="journey_instance",
            property="team_members",
            where={where_col: "surgeon"},
        ),
        key=["id"],
        columns=[ColumnDecl(name="id", **{"from": "record_id"})],
    )


# ---------------------------------------------------------------------------
# Site 1: build_records_sql (reader surface raises TableNotFoundError)
# ---------------------------------------------------------------------------


def test_records_grain_where_raises_table_not_found_from_reader() -> None:
    """build_records_sql with fork_path raises TableNotFoundError from the reader."""
    sidecar = _make_sidecar_raising("records__entity")
    table_decl = _simple_records_table_decl()

    with pytest.raises(TableNotFoundError, match="records__entity"):
        build_records_sql(
            table_decl=table_decl,
            source_table_name="records__entity",
            anchor=None,
            config=None,
            sidecar=sidecar,
            fork_path="trunk",
        )


# ---------------------------------------------------------------------------
# Site 2: build_membership_sql (the locator refuses the absent pair)
# ---------------------------------------------------------------------------


def test_membership_grain_absent_pair_raises_membership_edge_resolvable() -> None:
    """build_membership_sql refuses a source whose owner kind owns no such
    collection (MembershipEdgeResolvable), before composing the reader relation."""
    sidecar = _make_sidecar_raising("membership__journey_instance__team_members")
    sidecar.membership_table.side_effect = TableNotFoundError(
        "no membership table for (journey_instance, team_members) in sidecar"
    )
    table_decl = _simple_membership_table_decl()

    with pytest.raises(
        ExportError,
        match="membership 'fact_membership' is unresolvable: kind"
        " 'journey_instance' owns no collection 'team_members' in emit",
    ):
        build_membership_sql(
            table_decl=table_decl,
            sidecar=sidecar,
            anchor=None,
            config=None,
            fork_path="trunk",
        )
