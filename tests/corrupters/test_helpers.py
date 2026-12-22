"""Tests for the shared corrupter test helpers in `_helpers.py`."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from _support.sidecar_builder import (
    EngineKindDecl,
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    enum_options,
    prop_column,
)

from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION

from ._helpers import declared_sidecar

if TYPE_CHECKING:
    from pathlib import Path

_TICKET = TypeDecl(
    name="ticket",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(
        prop_column(
            "prop__priority",
            "VARCHAR",
            history_tracked=True,
            temporal_class="tracked",
        ),
    ),
    lifecycles=("handling",),
    element_columns={
        name: ({"name": "elem__value", "type": "VARCHAR"},)
        for name in ("roles__bound", "roles__output")
    },
)

_HANDLING = LifecycleDecl(
    name="handling",
    initial_state="open",
    states=(
        StateDecl("open"),
        StateDecl("closed", terminal=True, deactivates_record=True),
    ),
    roles=(),
)

_QUEUE = EngineKindDecl(
    name="engine__queue",
    role="dimension",
    description="A wait line.",
    columns=(),
)


def test_declared_sidecar_parses_the_declared_registries(tmp_path: Path) -> None:
    """The returned Sidecar carries the supported version and exactly the
    declared types, lifecycles and engine kinds."""
    # Act
    sidecar = declared_sidecar(
        tmp_path,
        types=(_TICKET,),
        lifecycles=(_HANDLING,),
        engine_kinds=(_QUEUE,),
        extra=None,
        slice_at=0,
    )

    # Assert
    assert sidecar.base_format_version == SUPPORTED_BASE_FORMAT_VERSION
    assert set(sidecar.types()) == {"ticket"}
    assert set(sidecar.lifecycles()) == {"handling"}
    assert set(sidecar.engine_kinds()) == {"engine__queue"}


def test_declared_sidecar_derives_empty_tables_with_declared_columns(
    tmp_path: Path,
) -> None:
    """Every derived table is empty, and the type's records table carries the
    declared property with its temporal pair and the lifecycle's state column."""
    # Act
    sidecar = declared_sidecar(
        tmp_path,
        types=(_TICKET,),
        lifecycles=(_HANDLING,),
        engine_kinds=(),
        extra=None,
        slice_at=0,
    )

    # Assert
    assert all(table.rows == 0 for table in sidecar.tables())
    (records,) = (
        table
        for table in sidecar.tables()
        if table.category == "records" and table.record_kind == "ticket"
    )
    columns = {column.name: column for column in records.columns}
    assert columns["prop__priority"].history_tracked is True
    assert columns["prop__priority"].temporal_class == "tracked"
    assert "prop__state__handling" in columns


def test_declared_sidecar_carries_extra_blocks(tmp_path: Path) -> None:
    """`extra` reaches the parsed Sidecar: the pin surface and the author's
    closed domain alongside the builder-derived lifecycle state domain."""
    # Act
    sidecar = declared_sidecar(
        tmp_path,
        types=(_TICKET,),
        lifecycles=(_HANDLING,),
        engine_kinds=(),
        extra={
            "pinned_ids": {"ticket": {"first": "t-1"}},
            "enum_domains": {"ticket": {"prop__priority": enum_options("hi", "lo")}},
        },
        slice_at=0,
    )

    # Assert
    assert sidecar.pinned_ids() == {"ticket": {"first": "t-1"}}
    assert sidecar.enum_domains()["ticket"]["prop__priority"] == ("hi", "lo")
    assert sidecar.enum_domains()["ticket"]["state__handling"] == ("open", "closed")


def test_declared_sidecar_without_extra_has_no_pins_or_domains_beyond_derived(
    tmp_path: Path,
) -> None:
    """`extra=None` writes no pin surface and no author closed domain."""
    # Act
    sidecar = declared_sidecar(
        tmp_path,
        types=(replace(_TICKET, lifecycles=(), element_columns={}),),
        lifecycles=(),
        engine_kinds=(),
        extra=None,
        slice_at=0,
    )

    # Assert
    assert sidecar.pinned_ids() == {}
    assert sidecar.enum_domains() == {}


def test_declared_sidecar_writes_slice_at_into_its_trunk_branch(
    tmp_path: Path,
) -> None:
    """`slice_at` becomes the sole trunk branch's declared `slice_at`."""
    # Act
    sidecar = declared_sidecar(
        tmp_path,
        types=(_TICKET,),
        lifecycles=(_HANDLING,),
        engine_kinds=(),
        extra=None,
        slice_at=42,
    )

    # Assert
    (trunk,) = sidecar.branches()
    assert (trunk.fork_path, trunk.parent, trunk.slice_at) == ("trunk", None, 42)
