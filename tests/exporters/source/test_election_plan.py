"""Tests for source-mode key election at plan time
(`exporters/source/plan.py`): each referencing column's resolved edge
surface (reference-annotated `prop__` column, junction owner column,
junction member field) and rename resolution against the elected/absorbed
identity surface.

`build_source_plan` takes the open `Emit`, so every test resolves an
`EffectiveAnchor` and an `Election` first, mirroring the engine's own
resolve-then-plan sequencing (`exporters/source/engine.py`). Junction cases
use a bespoke bare emit — declared types with no rows
(`_source_emits.write_source_emit`) — since edge resolution never queries
data.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from _support.emit_rows import member_columns
from _support.notices import discard_notice_sink
from _support.sidecar_builder import TypeDecl, key_space, partition_key

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import (
    ExportConfig,
    MembershipRef,
    SourceConfig,
    SourceTableDecl,
)
from fabulexa_forge.errors import SourceColumnUnresolved
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.source.plan import (
    SourceJunctionTablePlan,
    SourceStateTablePlan,
    build_source_plan,
)
from fabulexa_forge.reader.emit import open_emit

from ._source_emits import (
    MEMBERS_PROPERTY,
    build_source_election_emit,
    listed_type,
    write_source_emit,
)

# ---------------------------------------------------------------------------
# Config / plan-build helpers
# ---------------------------------------------------------------------------


def _config(tables: "tuple[SourceTableDecl, ...]") -> ExportConfig:
    """Build a `mode: source` ExportConfig from a declared table set."""
    return ExportConfig(
        title="Test export", mode="source", source=SourceConfig(tables=tables)
    )


def _open_plan(
    emit_dir: Path,
    config: ExportConfig,
    keys: "dict[str, object] | None" = None,
):
    """Open `emit_dir` and build a SourcePlan, resolving the anchor and
    election the way the engine does."""
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        assert anchor is not None, "every fixture here declares a runtime block"
        election = resolve_election(emit.sidecar, keys)
        return build_source_plan(emit, config, anchor, election, discard_notice_sink)


# ---------------------------------------------------------------------------
# Bespoke bare emit: 'device' and 'team', a junction over either
# ---------------------------------------------------------------------------

_DEVICE = listed_type("device", (), presentation_id_type="VARCHAR")
"""A 'device' type, presentation_id-carrying."""

_DEVICE_KEYS: "dict[str, object]" = {
    "device": {
        "key": partition_key(key_space("counter", prefix="DEV_", width=3, start=1))
    }
}


def _watchers_owner(owner_kind: str, member_kinds: "tuple[str, ...]") -> TypeDecl:
    """An `owner_kind` type whose `MEMBERS_PROPERTY` (the watchers) member
    field (`party`) admits `member_kinds`."""
    return listed_type(
        owner_kind,
        (),
        members=member_columns("party", member_kinds),
        presentation_id_type="VARCHAR" if owner_kind == "device" else None,
    )


def _device_owned_junction_emit(tmp_path: Path) -> Path:
    """A bare emit: 'device' owning the watchers junction."""
    return write_source_emit(
        tmp_path,
        (_watchers_owner("device", ("device",)),),
        {},
        0,
        presentation_keys=_DEVICE_KEYS,
    )


def _team_owned_junction_with_device_member_emit(tmp_path: Path) -> Path:
    """A bare emit: 'team' owning the watchers junction, whose member field
    admits both 'team' and 'device'."""
    return write_source_emit(
        tmp_path,
        (_watchers_owner("team", ("team", "device")), _DEVICE),
        {},
        0,
        presentation_keys=_DEVICE_KEYS,
    )


# ---------------------------------------------------------------------------
# Edge surfaces: reference-annotated prop__ column
# ---------------------------------------------------------------------------


def test_reference_edge_gate_passes_uniform_presentation_id_over_safe_domain(
    tmp_path: Path,
) -> None:
    """order.device_id's edge resolves device's elected presentation_id
    surface, typed as device's declared presentation_id type."""
    emit_dir = build_source_election_emit(tmp_path)
    config = _config(tables=(SourceTableDecl(name="orders", kind="order"),))
    plan = _open_plan(emit_dir, config, keys={"device": "presentation_id"})
    table = plan.tables[0]
    assert isinstance(table, SourceStateTablePlan)
    edge = table.edge_surfaces[0]
    assert edge.per_kind_surfaces == (("device", "presentation_id"),)
    assert edge.rendered_type == "VARCHAR"


# ---------------------------------------------------------------------------
# Edge surfaces: junction owner column, per junction member kind
# ---------------------------------------------------------------------------


def test_junction_owner_edge_gate_passes_resolves_owner_election(
    tmp_path: Path,
) -> None:
    """The junction owner column resolves the owner kind's (device's)
    elected surface."""
    emit_dir = _device_owned_junction_emit(tmp_path)
    config = _config(
        tables=(
            SourceTableDecl(
                name="watchers",
                membership=MembershipRef(kind="device", property=MEMBERS_PROPERTY),
            ),
        )
    )
    plan = _open_plan(emit_dir, config, keys={"device": "presentation_id"})
    table = plan.tables[0]
    assert isinstance(table, SourceJunctionTablePlan)
    owner_edge = next(e for e in table.edge_surfaces if e.source_column == "record_id")
    assert owner_edge.per_kind_surfaces == (("device", "presentation_id"),)


def test_junction_member_field_gate_resolves_over_safe_domain(tmp_path: Path) -> None:
    """The member field resolves each admitted kind's elected surface
    (team's default, device's presentation_id election) independently."""
    emit_dir = _team_owned_junction_with_device_member_emit(tmp_path)
    config = _config(
        tables=(
            SourceTableDecl(
                name="watchers",
                membership=MembershipRef(kind="team", property=MEMBERS_PROPERTY),
            ),
        )
    )
    plan = _open_plan(emit_dir, config, keys={"device": "presentation_id"})
    table = plan.tables[0]
    assert isinstance(table, SourceJunctionTablePlan)
    member_edge = next(e for e in table.edge_surfaces if e.source_column != "record_id")
    surfaces = dict(member_edge.per_kind_surfaces)
    assert set(surfaces) == {"team", "device"}
    assert surfaces["device"] == "presentation_id"


# ---------------------------------------------------------------------------
# Rename against the elected/absorbed domain
# ---------------------------------------------------------------------------


def test_rename_keyed_on_elected_surface_contract_name_renames_id_column(
    tmp_path: Path,
) -> None:
    """`rename` keyed on 'presentation_id' renames the elected self-identity
    column — the elected surface's own contract column name."""
    emit_dir = build_source_election_emit(tmp_path)
    config = ExportConfig(
        title="Test export",
        mode="source",
        source=SourceConfig(
            tables=(
                SourceTableDecl(
                    name="device", kind="device", rename={"presentation_id": "code"}
                ),
            )
        ),
    )
    plan = _open_plan(emit_dir, config, keys={"device": "presentation_id"})
    table = plan.tables[0]
    assert isinstance(table, SourceStateTablePlan)
    assert dict(table.columns)["presentation_id"] == "code"


def test_rename_keyed_on_absorbed_record_id_raises_unresolved(tmp_path: Path) -> None:
    """`rename` keyed on `record_id` is unresolvable once a presentation_id
    election absorbs it — 'record_id' is no longer a source key."""
    emit_dir = build_source_election_emit(tmp_path)
    config = ExportConfig(
        title="Test export",
        mode="source",
        source=SourceConfig(
            tables=(
                SourceTableDecl(
                    name="device", kind="device", rename={"record_id": "x"}
                ),
            )
        ),
    )
    with pytest.raises(SourceColumnUnresolved):
        _open_plan(emit_dir, config, keys={"device": "presentation_id"})


def test_rename_keyed_on_absorbed_record_id_under_record_index_raises_unresolved(
    tmp_path: Path,
) -> None:
    """`rename` keyed on `record_id` is unresolvable once a record_index
    election rewrites the source key to 'record_index'."""
    emit_dir = build_source_election_emit(tmp_path)
    config = ExportConfig(
        title="Test export",
        mode="source",
        source=SourceConfig(
            tables=(
                SourceTableDecl(
                    name="device", kind="device", rename={"record_id": "x"}
                ),
            )
        ),
    )
    with pytest.raises(SourceColumnUnresolved):
        _open_plan(emit_dir, config, keys={"device": "record_index"})
