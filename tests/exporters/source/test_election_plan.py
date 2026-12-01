"""Tests for source-mode key election at plan time
(`exporters/source/plan.py`): each referencing column's resolved edge
surface (reference-annotated `prop__` column, junction owner column,
junction member field) and rename resolution against the elected/absorbed
identity surface.

`build_source_plan` takes the open `Emit`, so every test resolves an
`EffectiveAnchor` and an `Election` first, mirroring the engine's own
resolve-then-plan sequencing (`exporters/source/engine.py`). Junction cases
use a bespoke bare emit — an empty `run.duckdb` plus a hand-built
`base.json` (`_support.sidecar_builder.write_emit`) — since edge resolution
never queries data.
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
    write_emit,
)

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

from ._source_fixtures import build_source_election_emit

# ---------------------------------------------------------------------------
# Config / plan-build helpers
# ---------------------------------------------------------------------------


def _config(tables: "tuple[SourceTableDecl, ...]") -> ExportConfig:
    """Build a `mode: source` ExportConfig from a declared table set."""
    return ExportConfig(mode="source", source=SourceConfig(tables=tables))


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

_RUNTIME_EXTRA: "dict[str, object]" = {
    "runtime": {"timezone": "UTC", "start_datetime": "2024-01-01T00:00:00+00:00"}
}
_LIFECYCLE_COLUMNS: "list[dict[str, object]]" = [
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
]


def _col_ddl(col: "dict[str, object]") -> str:
    """Build a single column DDL fragment (name + type only)."""
    return f'"{col["name"]}" {col["type"]}'


def _write_bare_emit(
    tmp_path: Path,
    tables: "list[dict[str, object]]",
    *,
    extra: "dict[str, object] | None" = None,
) -> Path:
    """Write a minimal bare emit: a `run.duckdb` carrying every declared
    table, empty (0 rows), plus a hand-built `base.json`."""
    db_path = tmp_path / "run.duckdb"
    conn = duckdb.connect(str(db_path))
    for table in tables:
        columns = table["columns"]
        assert isinstance(columns, list)
        col_fragments = ", ".join(_col_ddl(c) for c in columns)
        conn.execute(f'CREATE TABLE "{table["name"]}" ({col_fragments})')
    conn.close()
    merged_extra = dict(_RUNTIME_EXTRA)
    if extra is not None:
        merged_extra.update(extra)
    write_emit(tmp_path, tables=tables, extra=merged_extra)
    return tmp_path


def _device_table() -> "dict[str, object]":
    """A 'device' records table, presentation_id-carrying."""
    columns = [
        identity_column("fork_path", "VARCHAR"),
        identity_column("record_id", "VARCHAR"),
        {"name": "presentation_id", "type": "VARCHAR"},
        *_LIFECYCLE_COLUMNS,
        identity_column("record_index", "BIGINT"),
    ]
    return {
        "name": "records__device",
        "category": "records",
        "record_kind": "device",
        "columns": columns,
        "rows": 0,
    }


def _team_table() -> "dict[str, object]":
    """A 'team' records table, no presentation_id."""
    columns = [
        identity_column("fork_path", "VARCHAR"),
        identity_column("record_id", "VARCHAR"),
        *_LIFECYCLE_COLUMNS,
        identity_column("record_index", "BIGINT"),
    ]
    return {
        "name": "records__team",
        "category": "records",
        "record_kind": "team",
        "columns": columns,
        "rows": 0,
    }


def _watchers_membership_table(owner_kind: str) -> "dict[str, object]":
    """A `membership__<owner_kind>__watchers` table whose member field
    (`party`) admits every known kind."""
    columns = [
        identity_column("fork_path", "VARCHAR"),
        identity_column("record_id", "VARCHAR"),
        {"name": "joined_sim_time", "type": "BIGINT"},
        {"name": "left_sim_time", "type": "BIGINT"},
        {"name": "member__party__kind", "type": "VARCHAR"},
        {"name": "member__party__id", "type": "VARCHAR"},
    ]
    return {
        "name": f"membership__{owner_kind}__watchers",
        "category": "membership",
        "record_kind": owner_kind,
        "property": "watchers",
        "columns": columns,
        "rows": 0,
    }


_DEVICE_KEYS: "dict[str, object]" = {
    "presentation_keys": {
        "device": {
            "key": partition_key(key_space("counter", prefix="DEV_", width=3, start=1))
        }
    }
}


def _device_owned_junction_emit(tmp_path: Path) -> Path:
    """A bare emit: 'device' owning `membership__device__watchers`."""
    return _write_bare_emit(
        tmp_path,
        [_device_table(), _watchers_membership_table("device")],
        extra=_DEVICE_KEYS,
    )


def _team_owned_junction_with_device_member_emit(tmp_path: Path) -> Path:
    """A bare emit: 'team' owning `membership__team__watchers`, whose member
    field admits both 'team' and 'device'."""
    return _write_bare_emit(
        tmp_path,
        [_team_table(), _device_table(), _watchers_membership_table("team")],
        extra=_DEVICE_KEYS,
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
                membership=MembershipRef(kind="device", property="watchers"),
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
                membership=MembershipRef(kind="team", property="watchers"),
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
