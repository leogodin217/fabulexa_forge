"""Tests for `build_source_plan`: declared-table resolution over kinds.

Every fixture is a declared-type emit built via `_source_emits.py`'s `build_*`
helpers, or — for the two purely structural cases those helpers cannot
express (an unclassified column, a multi-branch emit) — a small bespoke
fixture written through `_support.sidecar_builder.write_emit` with one named
`Defect`. `build_source_plan` takes the open `Emit`, so every test resolves
an `EffectiveAnchor` and an `Election` first, mirroring the engine's own
resolve-then-plan sequencing (`exporters/source/engine.py`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.sidecar_builder import Defect, write_emit
from _support.spanning import write_spanning

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import (
    DateParseElection,
    ExportConfig,
    MembershipRef,
    SourceConfig,
    SourceEventsDecl,
    SourceEventSourceDecl,
    SourceTableDecl,
)
from fabulexa_forge.errors import (
    DateParseSourceColumn,
    ExportError,
    RenderKeyResolves,
    SourceColumnNotAddressable,
    SourceColumnUnresolved,
    SourceEventSourceOverlap,
    SourceItemTypeCollision,
    SourceKindLabelCollision,
    SourceKindLabelUnknown,
    SourceNameCollision,
    SourceSliceOnlyRead,
    SourceTableMembershipUnknown,
    SourceUnclassifiedColumn,
)
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.query_spec import TableKeys
from fabulexa_forge.exporters.source.plan import (
    SourceJunctionTablePlan,
    SourceStateTablePlan,
    build_source_plan,
)
from fabulexa_forge.reader.emit import open_emit

from ._source_emits import (
    MEMBERS_PROPERTY,
    OCCURRENCE_KIND,
    REBOOKING_KIND,
    build_empty_source_emit,
    build_kind_change_emit,
    build_slice_only_kind_column_emit,
    build_slice_only_source_emit,
    build_source_keys_emit,
    build_source_test_emit,
    listed_type,
    prop,
)

if TYPE_CHECKING:
    from pathlib import Path

    import duckdb

    from fabulexa_forge.config.models import KeySurface
    from fabulexa_forge.exporters.source.plan import SourcePlan
    from fabulexa_forge.notices import NoticeSink

# ---------------------------------------------------------------------------
# Config + plan-build helpers
# ---------------------------------------------------------------------------


def _config(
    tables: tuple[SourceTableDecl, ...] = (),
    events: SourceEventsDecl | None = None,
    declare_keys: bool = False,
    keys: "dict[str, KeySurface] | None" = None,
    kind_labels: "dict[str, str] | None" = None,
) -> ExportConfig:
    """Build a `mode: source` ExportConfig from a declared table/events set."""
    return ExportConfig(
        title="Test export",
        mode="source",
        source=SourceConfig(
            tables=tables,
            events=events,
            declare_keys=declare_keys,
            kind_labels=kind_labels,
        ),
        keys=keys,
    )


def _open_plan(
    emit_dir: Path,
    config: ExportConfig,
    *,
    notice_sink: "NoticeSink" = discard_notice_sink,
) -> "SourcePlan":
    """Open `emit_dir` and build a SourcePlan against it, resolving the anchor
    and election the way the engine does."""
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(
            emit.sidecar.runtime(), config.rebase, None, None
        )
        assert anchor is not None, "every fixture here declares a runtime block"
        election = resolve_election(emit.sidecar, config.keys)
        return build_source_plan(emit, config, anchor, election, notice_sink)


# ---------------------------------------------------------------------------
# Bespoke structural fixtures (no _source_emits.py builder expresses these)
# ---------------------------------------------------------------------------

_RUNTIME_EXTRA: dict[str, object] = {
    "runtime": {"timezone": "UTC", "start_datetime": "2024-01-01T00:00:00+00:00"}
}


def _add_mystery_column(sidecar: dict[str, object]) -> dict[str, object]:
    """Append `mystery` (no taxonomy role) to `records__gizmo`'s columns."""
    tables = sidecar["tables"]
    assert isinstance(tables, list)
    for table in tables:
        if table["name"] == "records__gizmo":
            table["columns"].append({"name": "mystery", "type": "VARCHAR"})
    return sidecar


def _add_mystery_db_column(conn: duckdb.DuckDBPyConnection) -> None:
    """Add the catalog column `_add_mystery_column` declares."""
    conn.execute('ALTER TABLE "records__gizmo" ADD COLUMN "mystery" VARCHAR')


def build_unclassified_column_emit(tmp_path: Path) -> Path:
    """A records kind carrying one column matching no taxonomy role,
    alongside one conformant tracked column."""
    gizmo = listed_type("gizmo", (prop("status", "VARCHAR", "tracked"),))
    write_emit(
        tmp_path,
        types=(gizmo,),
        rows={},
        extra=_RUNTIME_EXTRA,
        defect=Defect(
            "unclassified_column",
            sidecar=_add_mystery_column,
            database=_add_mystery_db_column,
        ),
    )
    return tmp_path


def _add_second_branch(sidecar: dict[str, object]) -> dict[str, object]:
    """Append a forked branch, so the emit trips the single-branch rule."""
    branches = sidecar["branches"]
    assert isinstance(branches, list)
    branches.append(
        {
            "fork_path": "feature",
            "parent": "trunk",
            "forked_at": 0,
            "slice_at": 0,
            "replication": "",
        }
    )
    return sidecar


def build_multi_branch_emit(tmp_path: Path) -> Path:
    """A sidecar declaring two branches — the single-branch guard's fixture."""
    thing = listed_type("thing", (prop("name", "VARCHAR", "constant"),))
    # The vendored schema pins branches to exactly one entry, so the
    # multi-branch defect is schema-level as well as guard-level.
    write_emit(
        tmp_path,
        types=(thing,),
        rows={},
        extra=_RUNTIME_EXTRA,
        defect=Defect("two_branches", sidecar=_add_second_branch, schema_valid=False),
    )
    return tmp_path


# ---------------------------------------------------------------------------
# Ordering, kind resolution, omission-as-exclusion, sharing, collisions
# ---------------------------------------------------------------------------


def test_one_unit_per_declaration_in_order(tmp_path: Path) -> None:
    """`plan.tables` mirrors `tables[]` declaration order; the event log
    lives in its own `events` field (compile places it last — § SourcePlan)."""
    plan = _open_plan(
        build_source_test_emit(tmp_path),
        _config(
            tables=(
                SourceTableDecl(name="locs", kind="location"),
                SourceTableDecl(name="ords", kind="order"),
                SourceTableDecl(
                    name="visit_team",
                    membership=MembershipRef(kind="visit", property=MEMBERS_PROPERTY),
                ),
            ),
            events=SourceEventsDecl(
                name="versions", sources=(SourceEventSourceDecl(kind="visit"),)
            ),
        ),
    )
    assert [t.name for t in plan.tables] == ["locs", "ords", "visit_team"]
    assert isinstance(plan.tables[0], SourceStateTablePlan)
    assert isinstance(plan.tables[2], SourceJunctionTablePlan)
    assert plan.events is not None
    assert plan.events.name == "versions"


def test_zero_row_population_still_yields_its_table(tmp_path: Path) -> None:
    """A declared kind materializing zero rows still resolves — plan
    resolution is kind metadata, not row-count-dependent."""
    plan = _open_plan(
        build_empty_source_emit(tmp_path),
        _config(tables=(SourceTableDecl(name="locs", kind="location"),)),
    )
    assert len(plan.tables) == 1
    table = plan.tables[0]
    assert isinstance(table, SourceStateTablePlan)
    assert table.kind == "location"


def test_undeclared_kind_stays_a_legal_reference_target(tmp_path: Path) -> None:
    """`location` is never declared as a `tables[]` output, but `order`'s
    `prop__location_id` edge still resolves it — omission excludes it from
    export, not from being a legal reference target. A fixed reference joins
    on no per-row kind column."""
    plan = _open_plan(
        build_source_test_emit(tmp_path),
        _config(tables=(SourceTableDecl(name="ords", kind="order"),)),
    )
    assert len(plan.tables) == 1
    table = plan.tables[0]
    assert isinstance(table, SourceStateTablePlan)
    assert len(table.edge_surfaces) == 1
    edge = table.edge_surfaces[0]
    assert edge.source_column == "prop__location_id"
    assert [kind for kind, _surface in edge.per_kind_surfaces] == ["location"]
    assert edge.kind_column is None


def test_two_tables_sharing_a_population_both_render_it(tmp_path: Path) -> None:
    """Two `tables[]` entries addressing the same kind resolve
    independently — no dedup, no error."""
    plan = _open_plan(
        build_source_test_emit(tmp_path),
        _config(
            tables=(
                SourceTableDecl(name="loc_a", kind="location"),
                SourceTableDecl(name="loc_b", kind="location"),
            )
        ),
    )
    assert [t.name for t in plan.tables] == ["loc_a", "loc_b"]
    for table in plan.tables:
        assert isinstance(table, SourceStateTablePlan)
        assert table.kind == "location"


def test_table_name_colliding_with_events_name_raises(tmp_path: Path) -> None:
    """A `tables[]` name colliding with the `events.name` (a collision
    `SourceConfig`'s own within-`tables[]` duplicate check cannot see)
    raises SourceNameCollision — never a silent suffix."""
    with pytest.raises(SourceNameCollision):
        _open_plan(
            build_source_test_emit(tmp_path),
            _config(
                tables=(SourceTableDecl(name="versions", kind="location"),),
                events=SourceEventsDecl(
                    name="versions", sources=(SourceEventSourceDecl(kind="visit"),)
                ),
            ),
        )


def test_column_name_collision_via_rename_raises(tmp_path: Path) -> None:
    """A `rename` target colliding with another column's un-renamed default
    output name raises SourceNameCollision, naming the table."""
    with pytest.raises(SourceNameCollision):
        _open_plan(
            build_source_test_emit(tmp_path),
            _config(
                tables=(
                    SourceTableDecl(
                        name="visits",
                        kind="visit",
                        rename={"prop__status": "priority"},
                    ),
                ),
            ),
        )


# ---------------------------------------------------------------------------
# `columns` selection: taxonomy-decided representation
# ---------------------------------------------------------------------------


def test_columns_subset_projects_with_taxonomy_decided_representation(
    tmp_path: Path,
) -> None:
    """`columns` narrows the candidate set; the surviving pairs keep the
    taxonomy's default renames and candidate order, not `columns` order —
    the identity slot always survives regardless of selection."""
    plan = _open_plan(
        build_source_test_emit(tmp_path),
        _config(
            tables=(
                SourceTableDecl(
                    name="visits",
                    kind="visit",
                    columns=("prop__status", "created_sim_time"),
                ),
            ),
        ),
    )
    table = plan.tables[0]
    assert isinstance(table, SourceStateTablePlan)
    assert table.columns == (
        ("record_id", "id"),
        ("created_sim_time", "created_at"),
        ("prop__status", "status"),
    )


# ---------------------------------------------------------------------------
# Identity column outside `columns`' reach
# ---------------------------------------------------------------------------


def test_columns_naming_the_elected_identity_surface_not_addressable(
    tmp_path: Path,
) -> None:
    """Under the default (record_id) election, `columns` naming `record_id`
    (the elected identity surface) raises SourceColumnNotAddressable —
    identity is election-governed, not selection-governed."""
    with pytest.raises(SourceColumnNotAddressable):
        _open_plan(
            build_source_test_emit(tmp_path),
            _config(
                tables=(
                    SourceTableDecl(
                        name="visits", kind="visit", columns=("record_id",)
                    ),
                ),
            ),
        )


def test_columns_naming_the_unrendered_default_surface_unresolved(
    tmp_path: Path,
) -> None:
    """Under a non-record_id election, `columns` naming `record_id` (an
    unrendered surface) raises SourceColumnUnresolved, naming the election."""
    with pytest.raises(SourceColumnUnresolved):
        _open_plan(
            build_source_keys_emit(tmp_path),
            _config(
                tables=(
                    SourceTableDecl(
                        name="visits", kind="visit", columns=("record_id",)
                    ),
                ),
                keys={"visit": "presentation_id"},
            ),
        )


# ---------------------------------------------------------------------------
# `rename`: source-name keys, identity keyed on the elected surface
# ---------------------------------------------------------------------------


def test_rename_keyed_on_source_column_name(tmp_path: Path) -> None:
    """`rename` keys on source column names."""
    plan = _open_plan(
        build_source_test_emit(tmp_path),
        _config(
            tables=(
                SourceTableDecl(
                    name="locs", kind="location", rename={"prop__name": "site_name"}
                ),
            ),
        ),
    )
    table = plan.tables[0]
    assert isinstance(table, SourceStateTablePlan)
    assert ("prop__name", "site_name") in table.columns


def test_identity_rename_keyed_on_elected_surface_contract_name(
    tmp_path: Path,
) -> None:
    """The identity slot's rename key is the elected surface's contract
    column name (`record_id` under the default election), not its output
    default (`id`)."""
    plan = _open_plan(
        build_source_test_emit(tmp_path),
        _config(
            tables=(
                SourceTableDecl(
                    name="locs", kind="location", rename={"record_id": "loc_id"}
                ),
            ),
        ),
    )
    table = plan.tables[0]
    assert isinstance(table, SourceStateTablePlan)
    assert ("record_id", "loc_id") in table.columns


# ---------------------------------------------------------------------------
# `descriptions`: same key vocabulary and gate point as `rename`
# ---------------------------------------------------------------------------


def test_descriptions_key_naming_no_projected_column_raises_unresolved(
    tmp_path: Path,
) -> None:
    """A `descriptions` key naming a column the table does not select raises
    SourceColumnUnresolved, naming the table and the offending key -- the
    same error the key would raise as a `rename` key."""
    with pytest.raises(
        SourceColumnUnresolved, match="table 'locs'.*'prop__nonexistent'"
    ):
        _open_plan(
            build_source_test_emit(tmp_path),
            _config(
                tables=(
                    SourceTableDecl(
                        name="locs",
                        kind="location",
                        descriptions={"prop__nonexistent": "Does not exist."},
                    ),
                ),
            ),
        )


def test_descriptions_key_structurally_unaddressable_raises_not_addressable(
    tmp_path: Path,
) -> None:
    """A `descriptions` key naming a mechanism column (structurally
    unaddressable, same as a `rename` key) raises SourceColumnNotAddressable."""
    with pytest.raises(SourceColumnNotAddressable):
        _open_plan(
            build_source_test_emit(tmp_path),
            _config(
                tables=(
                    SourceTableDecl(
                        name="visits",
                        kind="visit",
                        descriptions={"fork_path": "The branch."},
                    ),
                ),
            ),
        )


# ---------------------------------------------------------------------------
# Mechanism columns: unaddressable
# ---------------------------------------------------------------------------


def test_fork_path_not_addressable(tmp_path: Path) -> None:
    """`fork_path` is never addressable via `columns`."""
    with pytest.raises(SourceColumnNotAddressable):
        _open_plan(
            build_source_test_emit(tmp_path),
            _config(
                tables=(
                    SourceTableDecl(
                        name="visits", kind="visit", columns=("fork_path",)
                    ),
                ),
            ),
        )


def test_ref_index_not_addressable(tmp_path: Path) -> None:
    """A `ref_index__*` mechanism column is never addressable via `columns`."""
    with pytest.raises(SourceColumnNotAddressable):
        _open_plan(
            build_source_test_emit(tmp_path),
            _config(
                tables=(
                    SourceTableDecl(
                        name="ords", kind="order", columns=("ref_index__location_id",)
                    ),
                ),
            ),
        )


# ---------------------------------------------------------------------------
# slice_only: named -> refused; auto-projection -> notice-omitted
# ---------------------------------------------------------------------------


def test_slice_only_column_named_in_columns_refused(tmp_path: Path) -> None:
    """A `columns` entry naming a non-exempt slice_only column raises
    SourceSliceOnlyRead — unsatisfiable, never silently dropped."""
    with pytest.raises(SourceSliceOnlyRead):
        _open_plan(
            build_slice_only_source_emit(tmp_path),
            _config(
                tables=(
                    SourceTableDecl(
                        name="patients",
                        kind="patient",
                        columns=("prop__loyalty_tier",),
                    ),
                ),
            ),
        )


def test_slice_only_column_auto_projection_omits_with_notice(tmp_path: Path) -> None:
    """Absent `columns`, a non-exempt slice_only column is policy-omitted
    with a notice, never included."""
    sink = RecordingNoticeSink()
    plan = _open_plan(
        build_slice_only_source_emit(tmp_path),
        _config(tables=(SourceTableDecl(name="patients", kind="patient"),)),
        notice_sink=sink,
    )
    table = plan.tables[0]
    assert isinstance(table, SourceStateTablePlan)
    assert all(src != "prop__loyalty_tier" for src, _ in table.columns)
    assert any(n.code == "slice-only-column-omitted" for n in sink.notices)


# ---------------------------------------------------------------------------
# `events`: source overlap
# ---------------------------------------------------------------------------


def test_events_sources_overlap_raises(tmp_path: Path) -> None:
    """Two `events.sources` entries addressing the same kind raise
    SourceEventSourceOverlap."""
    with pytest.raises(SourceEventSourceOverlap):
        _open_plan(
            build_source_test_emit(tmp_path),
            _config(
                events=SourceEventsDecl(
                    name="versions",
                    sources=(
                        SourceEventSourceDecl(kind="visit"),
                        SourceEventSourceDecl(kind="visit", only=("status",)),
                    ),
                ),
            ),
        )


# ---------------------------------------------------------------------------
# `events`: audited-set resolution
# ---------------------------------------------------------------------------


def test_audited_set_only_narrows(tmp_path: Path) -> None:
    """A records events source's `only` narrows the audited property set."""
    plan = _open_plan(
        build_source_test_emit(tmp_path),
        _config(
            events=SourceEventsDecl(
                name="versions",
                sources=(SourceEventSourceDecl(kind="visit", only=("status",)),),
            ),
        ),
    )
    assert plan.events is not None
    assert plan.events.sources[0].audited_properties == (("status", "status"),)


def test_audited_set_ignore_widens_by_subtraction(tmp_path: Path) -> None:
    """A records events source's `ignore` widens the default set by
    subtraction."""
    plan = _open_plan(
        build_source_test_emit(tmp_path),
        _config(
            events=SourceEventsDecl(
                name="versions",
                sources=(SourceEventSourceDecl(kind="visit", ignore=("priority",)),),
            ),
        ),
    )
    assert plan.events is not None
    assert plan.events.sources[0].audited_properties == (("status", "status"),)


def test_audited_set_membership_element_fields(tmp_path: Path) -> None:
    """A membership events source's default audited set is `join_index`,
    then every element-schema field, bare names, first-seen order."""
    plan = _open_plan(
        build_source_test_emit(tmp_path),
        _config(
            events=SourceEventsDecl(
                name="versions",
                sources=(
                    SourceEventSourceDecl(
                        membership=MembershipRef(
                            kind="visit", property=MEMBERS_PROPERTY
                        )
                    ),
                ),
            ),
        ),
    )
    assert plan.events is not None
    assert plan.events.sources[0].audited_properties == (
        ("join_index", "join_index"),
        ("role_name", "role_name"),
        ("actor", "actor"),
    )


# ---------------------------------------------------------------------------
# Records-column taxonomy: unclassified column
# ---------------------------------------------------------------------------


def test_unclassified_records_column_raises(tmp_path: Path) -> None:
    """A records column matching no taxonomy role raises
    SourceUnclassifiedColumn."""
    with pytest.raises(SourceUnclassifiedColumn):
        _open_plan(
            build_unclassified_column_emit(tmp_path),
            _config(tables=(SourceTableDecl(name="gizmos", kind="gizmo"),)),
        )


# ---------------------------------------------------------------------------
# Reserved-name check: output tables including the log
# ---------------------------------------------------------------------------


def test_reserved_table_name_refused(tmp_path: Path) -> None:
    """A `tables[]` name colliding with an incremental bookkeeping table name
    is refused."""
    with pytest.raises(ExportError):
        _open_plan(
            build_source_test_emit(tmp_path),
            _config(tables=(SourceTableDecl(name="_export_meta", kind="location"),)),
        )


def test_reserved_log_name_refused(tmp_path: Path) -> None:
    """The event log's name is checked under the same reserved-name rule."""
    with pytest.raises(ExportError):
        _open_plan(
            build_source_test_emit(tmp_path),
            _config(
                events=SourceEventsDecl(
                    name="_export_windows",
                    sources=(SourceEventSourceDecl(kind="visit"),),
                ),
            ),
        )


# ---------------------------------------------------------------------------
# Single-branch guard
# ---------------------------------------------------------------------------


def test_single_branch_guard(tmp_path: Path) -> None:
    """A multi-branch emit is refused (trunk-only stage)."""
    with pytest.raises(ExportError):
        _open_plan(
            build_multi_branch_emit(tmp_path),
            _config(tables=(SourceTableDecl(name="things", kind="thing"),)),
        )


# ---------------------------------------------------------------------------
# declare_keys: PK always; UNIQUE(presentation_id) follows the kind's claim
# ---------------------------------------------------------------------------


def test_declared_keys_flat_kind_whole_table_claim(tmp_path: Path) -> None:
    """A kind reads its `key` claim: primary key on the
    identity output name, unique on presentation_id when claimed."""
    plan = _open_plan(
        build_source_keys_emit(tmp_path),
        _config(
            tables=(SourceTableDecl(name="visits", kind="visit"),), declare_keys=True
        ),
    )
    table = plan.tables[0]
    assert isinstance(table, SourceStateTablePlan)
    assert table.keys is not None
    assert table.keys.primary_key == ("id",)
    assert table.keys.unique == (("presentation_id",),)


def test_declared_keys_junction_declares_nothing(tmp_path: Path) -> None:
    """A junction table's plan unit carries no `keys` field at all."""
    plan = _open_plan(
        build_source_keys_emit(tmp_path),
        _config(
            tables=(
                SourceTableDecl(
                    name="visit_team",
                    membership=MembershipRef(kind="visit", property=MEMBERS_PROPERTY),
                ),
            ),
            declare_keys=True,
        ),
    )
    unit = plan.tables[0]
    assert isinstance(unit, SourceJunctionTablePlan)
    assert not hasattr(unit, "keys")


def test_declared_keys_event_log_declares_id_primary_key(tmp_path: Path) -> None:
    """Under `declare_keys`, the event-log plan unit carries `PRIMARY KEY
    (id)` — a constant of the mode, since `id` is true by construction."""
    plan = _open_plan(
        build_source_keys_emit(tmp_path),
        _config(
            events=SourceEventsDecl(
                name="versions", sources=(SourceEventSourceDecl(kind="visit"),)
            ),
            declare_keys=True,
        ),
    )
    assert plan.events is not None
    assert plan.events.keys == TableKeys(primary_key=("id",), unique=())


def test_declared_keys_off_event_log_carries_no_keys(tmp_path: Path) -> None:
    """With `declare_keys` off, the event-log plan unit's `keys` is None."""
    plan = _open_plan(
        build_source_keys_emit(tmp_path),
        _config(
            events=SourceEventsDecl(
                name="versions", sources=(SourceEventSourceDecl(kind="visit"),)
            ),
            declare_keys=False,
        ),
    )
    assert plan.events is not None
    assert plan.events.keys is None


# ---------------------------------------------------------------------------
# kind_labels: resolution + validation
# ---------------------------------------------------------------------------


def test_kind_labels_absent_resolves_empty_on_every_junction_unit(
    tmp_path: Path,
) -> None:
    """No `kind_labels` declared -> every junction unit carries the empty
    tuple."""
    plan = _open_plan(
        build_source_test_emit(tmp_path),
        _config(
            tables=(
                SourceTableDecl(
                    name="visit_team",
                    membership=MembershipRef(kind="visit", property=MEMBERS_PROPERTY),
                ),
            ),
        ),
    )
    table = plan.tables[0]
    assert isinstance(table, SourceJunctionTablePlan)
    assert table.kind_labels == ()


def test_kind_labels_resolve_onto_every_junction_unit_in_declaration_order(
    tmp_path: Path,
) -> None:
    """`kind_labels` resolves onto every junction unit, declaration order."""
    plan = _open_plan(
        build_source_test_emit(tmp_path),
        _config(
            tables=(
                SourceTableDecl(
                    name="visit_team",
                    membership=MembershipRef(kind="visit", property=MEMBERS_PROPERTY),
                ),
            ),
            kind_labels={"actor": "clinician", "visit": "encounter"},
        ),
    )
    table = plan.tables[0]
    assert isinstance(table, SourceJunctionTablePlan)
    assert table.kind_labels == (("actor", "clinician"), ("visit", "encounter"))


def test_kind_labels_unknown_kind_raises(tmp_path: Path) -> None:
    """A `kind_labels` key naming no records kind raises SourceKindLabelUnknown
    with the design doc message."""
    with pytest.raises(
        SourceKindLabelUnknown, match="kind_labels: kind 'ghost' not in this emit"
    ):
        _open_plan(
            build_source_test_emit(tmp_path),
            _config(
                tables=(SourceTableDecl(name="locs", kind="location"),),
                kind_labels={"ghost": "phantom"},
            ),
        )


def test_kind_labels_label_equals_unlabeled_kind_name_raises(tmp_path: Path) -> None:
    """A label equal to an *unlabeled* kind's own name raises
    SourceKindLabelCollision, even when that kind names no declared `tables[]`
    entry — the whole-kind-universe range."""
    with pytest.raises(
        SourceKindLabelCollision,
        match="kind_labels: label 'location' collides with kind 'location'",
    ):
        _open_plan(
            build_source_test_emit(tmp_path),
            _config(
                tables=(SourceTableDecl(name="visits", kind="visit"),),
                kind_labels={"actor": "location"},
            ),
        )


# ---------------------------------------------------------------------------
# events: item-type resolution (design doc § Item-type resolution, one test
# per row)
# ---------------------------------------------------------------------------


def _events_plan(
    tmp_path: Path,
    sources: "tuple[SourceEventSourceDecl, ...]",
    *,
    kind_labels: "dict[str, str] | None" = None,
) -> "SourcePlan":
    """Build a `versions` events-only plan over `build_source_test_emit`."""
    return _open_plan(
        build_source_test_emit(tmp_path),
        _config(
            events=SourceEventsDecl(name="versions", sources=sources),
            kind_labels=kind_labels,
        ),
    )


def test_item_type_declared_override_wins(tmp_path: Path) -> None:
    """A declared `item_type` wins over the kind-label / verbatim default."""
    plan = _events_plan(
        tmp_path, (SourceEventSourceDecl(kind="visit", item_type="episode"),)
    )
    assert plan.events is not None
    assert plan.events.sources[0].item_type == "episode"


def test_item_type_records_label(tmp_path: Path) -> None:
    """A records source's labeled kind resolves to the label."""
    plan = _events_plan(
        tmp_path,
        (SourceEventSourceDecl(kind="visit"),),
        kind_labels={"visit": "encounter"},
    )
    assert plan.events is not None
    assert plan.events.sources[0].item_type == "encounter"


def test_item_type_records_verbatim(tmp_path: Path) -> None:
    """A records source's unlabeled kind resolves verbatim (today's
    behavior)."""
    plan = _events_plan(tmp_path, (SourceEventSourceDecl(kind="visit"),))
    assert plan.events is not None
    assert plan.events.sources[0].item_type == "visit"


def test_item_type_membership_owner_labeled(tmp_path: Path) -> None:
    """A membership source's owner-kind label produces `<label(K)>.<property>`."""
    plan = _events_plan(
        tmp_path,
        (
            SourceEventSourceDecl(
                membership=MembershipRef(kind="visit", property=MEMBERS_PROPERTY)
            ),
        ),
        kind_labels={"visit": "encounter"},
    )
    assert plan.events is not None
    assert plan.events.sources[0].item_type == f"encounter.{MEMBERS_PROPERTY}"


def test_item_type_membership_owner_verbatim(tmp_path: Path) -> None:
    """A membership source's unlabeled owner kind produces `<K>.<property>`
    (today's behavior)."""
    plan = _events_plan(
        tmp_path,
        (
            SourceEventSourceDecl(
                membership=MembershipRef(kind="visit", property=MEMBERS_PROPERTY)
            ),
        ),
    )
    assert plan.events is not None
    assert plan.events.sources[0].item_type == f"visit.{MEMBERS_PROPERTY}"


# ---------------------------------------------------------------------------
# events: item-type distinctness (design doc § Item-type distinctness, one
# test per row)
# ---------------------------------------------------------------------------


def test_item_type_two_records_sources_one_kind_sharing_is_legal(
    tmp_path: Path,
) -> None:
    """Two records sources of one kind resolving one item-type is legal —
    the shape of a kind split across sources by `where`."""
    plan = _events_plan(
        tmp_path,
        (
            SourceEventSourceDecl(
                kind="actor", where={"prop__actor_type": "consultant"}
            ),
            SourceEventSourceDecl(kind="actor", where={"prop__actor_type": "nurse"}),
        ),
    )
    assert plan.events is not None
    assert plan.events.sources[0].item_type == "actor"
    assert plan.events.sources[1].item_type == "actor"


def test_item_type_two_records_sources_different_kinds_sharing_refused(
    tmp_path: Path,
) -> None:
    """Two records sources of different kinds resolving one item-type is
    refused."""
    with pytest.raises(
        SourceItemTypeCollision,
        match=(
            "events: sources #1 and #2 resolve one item_type 'shared' over"
            " two audited item spaces"
        ),
    ):
        _events_plan(
            tmp_path,
            (
                SourceEventSourceDecl(kind="visit", item_type="shared"),
                SourceEventSourceDecl(kind="location", item_type="shared"),
            ),
        )


def test_item_type_membership_sharing_any_source_refused(tmp_path: Path) -> None:
    """A membership source resolving the same item-type as any other source
    (its own owner's included) is refused."""
    with pytest.raises(SourceItemTypeCollision, match="sources #1 and #2"):
        _events_plan(
            tmp_path,
            (
                SourceEventSourceDecl(kind="visit"),
                SourceEventSourceDecl(
                    membership=MembershipRef(kind="visit", property=MEMBERS_PROPERTY),
                    item_type="visit",
                ),
            ),
        )


def test_item_type_two_records_sources_one_kind_differing_is_legal(
    tmp_path: Path,
) -> None:
    """Two records sources of one kind resolving *different* item-types is
    legal."""
    plan = _events_plan(
        tmp_path,
        (
            SourceEventSourceDecl(
                kind="actor",
                where={"prop__actor_type": "consultant"},
                item_type="clinician",
            ),
            SourceEventSourceDecl(kind="actor", where={"prop__actor_type": "nurse"}),
        ),
    )
    assert plan.events is not None
    assert plan.events.sources[0].item_type == "clinician"
    assert plan.events.sources[1].item_type == "actor"


def test_item_type_records_equals_another_kinds_rendered_name_refused(
    tmp_path: Path,
) -> None:
    """A records source's item-type equal to another kind's rendered name is
    refused — including an unaudited, undeclared kind (whole-universe
    range)."""
    with pytest.raises(
        SourceItemTypeCollision,
        match="events source #1: item_type 'shift' collides with kind 'shift'",
    ):
        _events_plan(
            tmp_path, (SourceEventSourceDecl(kind="visit", item_type="shift"),)
        )


def test_item_type_membership_equals_any_kinds_rendered_name_refused(
    tmp_path: Path,
) -> None:
    """A membership source's item-type equal to the rendered name of any
    kind (its owner's included) is refused."""
    with pytest.raises(
        SourceItemTypeCollision,
        match="events source #1: item_type 'visit' collides with kind 'visit'",
    ):
        _events_plan(
            tmp_path,
            (
                SourceEventSourceDecl(
                    membership=MembershipRef(kind="visit", property=MEMBERS_PROPERTY),
                    item_type="visit",
                ),
            ),
        )


# ---------------------------------------------------------------------------
# events: `changes` key resolution via `rename` (design doc § `changes` key
# resolution, one test per row)
# ---------------------------------------------------------------------------


def test_rename_key_resolves_to_output_key(tmp_path: Path) -> None:
    """A renamed audited property's pair uses the entry's value as the
    `changes` output key."""
    plan = _events_plan(
        tmp_path,
        (SourceEventSourceDecl(kind="visit", rename={"status": "state"}),),
    )
    assert plan.events is not None
    assert ("status", "state") in plan.events.sources[0].audited_properties


def test_unrenamed_property_keeps_its_bare_name(tmp_path: Path) -> None:
    """An audited property without a `rename` entry keeps its bare name as
    the output key."""
    plan = _events_plan(
        tmp_path,
        (SourceEventSourceDecl(kind="visit", rename={"status": "state"}),),
    )
    assert plan.events is not None
    assert ("priority", "priority") in plan.events.sources[0].audited_properties


def test_membership_reference_field_rename_addresses_bare_name(
    tmp_path: Path,
) -> None:
    """A membership reference field's `rename` entry (and its `only`) key on
    the bare field name `f`, resolving the pair's output key."""
    plan = _events_plan(
        tmp_path,
        (
            SourceEventSourceDecl(
                membership=MembershipRef(kind="visit", property=MEMBERS_PROPERTY),
                only=("role_name", "actor"),
                rename={"actor": "member"},
            ),
        ),
    )
    assert plan.events is not None
    assert plan.events.sources[0].audited_properties == (
        ("role_name", "role_name"),
        ("actor", "member"),
    )


def test_rename_value_colliding_with_unrenamed_bare_name_refused(
    tmp_path: Path,
) -> None:
    """A `rename` value colliding with another property's unrenamed bare
    name raises SourceNameCollision with the "changes key collision"
    message."""
    with pytest.raises(SourceNameCollision, match="changes key collision"):
        _events_plan(
            tmp_path,
            (SourceEventSourceDecl(kind="visit", rename={"status": "priority"}),),
        )


def test_rename_value_colliding_with_deactivation_changeset_key_refused(
    tmp_path: Path,
) -> None:
    """A records source's `changes`-key surface includes the fixed
    deactivation changeset keys (`active` / `deactivated_at` — doc § The
    event log): a `rename` value landing on one is refused, resolvable by
    renaming the property elsewhere."""
    with pytest.raises(SourceNameCollision, match="changes key collision"):
        _events_plan(
            tmp_path,
            (SourceEventSourceDecl(kind="visit", rename={"status": "active"}),),
        )


def test_rename_value_colliding_with_any_kind_kind_key_refused(
    tmp_path: Path,
) -> None:
    """An any-kind property's expanded `<output>_kind` joins a records
    source's `changes` key surface (doc § Source: the event log): a `rename`
    value landing on `at_kind` collides with `at`'s kind half and raises
    SourceNameCollision."""
    with pytest.raises(SourceNameCollision, match="changes key collision"):
        _open_plan(
            build_kind_change_emit(tmp_path),
            _config(
                events=SourceEventsDecl(
                    name="versions",
                    sources=(
                        SourceEventSourceDecl(
                            kind=OCCURRENCE_KIND, rename={"note": "at_kind"}
                        ),
                    ),
                ),
            ),
        )


def test_membership_field_named_like_deactivation_key_is_legal(
    tmp_path: Path,
) -> None:
    """The deactivation keys join only a RECORDS source's key surface — a
    membership source emits no deactivation changeset, so its fields may
    use those names freely."""
    plan = _events_plan(
        tmp_path,
        (
            SourceEventSourceDecl(
                membership=MembershipRef(kind="visit", property=MEMBERS_PROPERTY),
                rename={"role_name": "active"},
            ),
        ),
    )
    assert plan.events is not None
    assert ("role_name", "active") in plan.events.sources[0].audited_properties


def test_rename_value_colliding_with_membership_pair_expansion_refused(
    tmp_path: Path,
) -> None:
    """A `rename` value colliding with a membership reference pair's
    expanded `_kind` / `_id` name raises SourceNameCollision."""
    with pytest.raises(SourceNameCollision, match="changes key collision"):
        _events_plan(
            tmp_path,
            (
                SourceEventSourceDecl(
                    membership=MembershipRef(kind="visit", property=MEMBERS_PROPERTY),
                    rename={"role_name": "actor_kind"},
                ),
            ),
        )


def test_rename_key_not_a_property_of_its_source_refused(tmp_path: Path) -> None:
    """A `rename` key naming no property of its source raises
    SourceColumnUnresolved."""
    with pytest.raises(SourceColumnUnresolved, match="not a column of its source"):
        _events_plan(
            tmp_path,
            (SourceEventSourceDecl(kind="visit", rename={"bogus": "x"}),),
        )


def test_rename_key_excluded_by_only_refused(tmp_path: Path) -> None:
    """A `rename` key naming a property excluded by `only` raises
    SourceColumnUnresolved — the entry is unsatisfiable, never a silent
    ignore."""
    with pytest.raises(SourceColumnUnresolved, match="not a column of its source"):
        _events_plan(
            tmp_path,
            (
                SourceEventSourceDecl(
                    kind="visit", only=("status",), rename={"priority": "prio"}
                ),
            ),
        )


def test_rename_key_naming_non_exempt_slice_only_refused(tmp_path: Path) -> None:
    """A `rename` key naming a non-exempt `slice_only` property raises
    SourceSliceOnlyRead."""
    with pytest.raises(SourceSliceOnlyRead):
        _open_plan(
            build_slice_only_source_emit(tmp_path),
            _config(
                events=SourceEventsDecl(
                    name="versions",
                    sources=(
                        SourceEventSourceDecl(
                            kind="patient", rename={"loyalty_tier": "tier"}
                        ),
                    ),
                ),
            ),
        )


# ---------------------------------------------------------------------------
# events: `kind_labels` threading
# ---------------------------------------------------------------------------


def test_kind_labels_thread_onto_every_event_source_plan(tmp_path: Path) -> None:
    """The resolved `kind_labels` map threads onto every event-source plan,
    declaration order."""
    plan = _events_plan(
        tmp_path,
        (
            SourceEventSourceDecl(kind="visit"),
            SourceEventSourceDecl(
                membership=MembershipRef(kind="visit", property=MEMBERS_PROPERTY)
            ),
        ),
        kind_labels={"actor": "clinician", "visit": "encounter"},
    )
    assert plan.events is not None
    expected = (("actor", "clinician"), ("visit", "encounter"))
    assert plan.events.sources[0].kind_labels == expected
    assert plan.events.sources[1].kind_labels == expected


def test_kind_labels_absent_resolves_empty_on_every_event_source_plan(
    tmp_path: Path,
) -> None:
    """No `kind_labels` declared -> every event-source plan carries the
    empty tuple."""
    plan = _events_plan(tmp_path, (SourceEventSourceDecl(kind="visit"),))
    assert plan.events is not None
    assert plan.events.sources[0].kind_labels == ()


# ---------------------------------------------------------------------------
# `render`: structural-instant rendering elections (state + junction)
# ---------------------------------------------------------------------------


def test_render_state_table_elects_types_on_every_instant_column(
    tmp_path: Path,
) -> None:
    """A `render` map covering every one of a records table's instant-carrying
    structural columns (`structural_instant_columns('records')`) resolves
    onto `table.render`, declaration order."""
    plan = _open_plan(
        build_source_test_emit(tmp_path),
        _config(
            tables=(
                SourceTableDecl(
                    name="visits",
                    kind="visit",
                    render={
                        "created_sim_time": "date",
                        "deactivated_at": "timestamptz",
                        "last_mutation_sim_time": "time",
                    },
                ),
            ),
        ),
    )
    table = plan.tables[0]
    assert isinstance(table, SourceStateTablePlan)
    assert table.render == (
        ("created_sim_time", "date"),
        ("deactivated_at", "timestamptz"),
        ("last_mutation_sim_time", "time"),
    )


def test_render_junction_table_elects_types_on_interval_columns(
    tmp_path: Path,
) -> None:
    """A `render` map on a junction unit's interval columns
    (`joined_sim_time` / `left_sim_time`, `structural_instant_columns
    ('membership')`) resolves the same way — the state render's twin."""
    plan = _open_plan(
        build_source_test_emit(tmp_path),
        _config(
            tables=(
                SourceTableDecl(
                    name="visit_team",
                    membership=MembershipRef(kind="visit", property=MEMBERS_PROPERTY),
                    render={"joined_sim_time": "date", "left_sim_time": "date"},
                ),
            ),
        ),
    )
    table = plan.tables[0]
    assert isinstance(table, SourceJunctionTablePlan)
    assert table.render == (("joined_sim_time", "date"), ("left_sim_time", "date"))


def test_render_key_on_state_payload_column_refused(tmp_path: Path) -> None:
    """A `render` key naming a payload (non-instant) column on a `state`
    table raises RenderKeyResolves."""
    with pytest.raises(RenderKeyResolves):
        _open_plan(
            build_source_test_emit(tmp_path),
            _config(
                tables=(
                    SourceTableDecl(
                        name="visits", kind="visit", render={"prop__status": "date"}
                    ),
                ),
            ),
        )


def test_render_key_on_junction_non_interval_column_refused(tmp_path: Path) -> None:
    """A `render` key naming a non-interval column on a `junction` table
    raises RenderKeyResolves — the membership category's own instant
    set."""
    with pytest.raises(RenderKeyResolves):
        _open_plan(
            build_source_test_emit(tmp_path),
            _config(
                tables=(
                    SourceTableDecl(
                        name="visit_team",
                        membership=MembershipRef(
                            kind="visit", property=MEMBERS_PROPERTY
                        ),
                        render={"elem__role_name": "date"},
                    ),
                ),
            ),
        )


def test_render_key_on_columns_omitted_column_refused(tmp_path: Path) -> None:
    """A `render` key naming a column the table's `columns` selection omits
    is refused — the existing omitted-declaration posture `rename` already
    carries."""
    with pytest.raises(SourceColumnUnresolved):
        _open_plan(
            build_source_test_emit(tmp_path),
            _config(
                tables=(
                    SourceTableDecl(
                        name="visits",
                        kind="visit",
                        columns=("prop__status",),
                        render={"created_sim_time": "date"},
                    ),
                ),
            ),
        )


def test_render_key_composes_with_rename(tmp_path: Path) -> None:
    """`render` keys are source identities: a renamed column stays
    addressable by its source name in `render`, and the renamed output name
    still lands in `table.columns`."""
    plan = _open_plan(
        build_source_test_emit(tmp_path),
        _config(
            tables=(
                SourceTableDecl(
                    name="visits",
                    kind="visit",
                    rename={"created_sim_time": "made_at"},
                    render={"created_sim_time": "date"},
                ),
            ),
        ),
    )
    table = plan.tables[0]
    assert isinstance(table, SourceStateTablePlan)
    assert ("created_sim_time", "made_at") in table.columns
    assert table.render == (("created_sim_time", "date"),)


# ---------------------------------------------------------------------------
# `render`: declared date parses (state + junction) — the `date_parse`
# typed election, folded into the unified `render` map
# ---------------------------------------------------------------------------


def test_date_parse_resolves_on_state_table_payload_varchar(tmp_path: Path) -> None:
    """A `date_parse` election on a `state` table's payload VARCHAR resolves
    onto `table.render`."""
    plan = _open_plan(
        build_source_test_emit(tmp_path),
        _config(
            tables=(
                SourceTableDecl(
                    name="locs",
                    kind="location",
                    render={"prop__name": DateParseElection(date_parse="%Y-%m-%d")},
                ),
            ),
        ),
    )
    table = plan.tables[0]
    assert isinstance(table, SourceStateTablePlan)
    assert table.render == (("prop__name", DateParseElection(date_parse="%Y-%m-%d")),)


def test_date_parse_resolves_on_junction_elem_field(tmp_path: Path) -> None:
    """A `date_parse` election on a junction table's `elem__<f>` scalar
    payload column resolves onto `table.render`."""
    plan = _open_plan(
        build_source_test_emit(tmp_path),
        _config(
            tables=(
                SourceTableDecl(
                    name="visit_team",
                    membership=MembershipRef(kind="visit", property=MEMBERS_PROPERTY),
                    render={
                        "elem__role_name": DateParseElection(date_parse="%Y-%m-%d")
                    },
                ),
            ),
        ),
    )
    table = plan.tables[0]
    assert isinstance(table, SourceJunctionTablePlan)
    assert table.render == (
        ("elem__role_name", DateParseElection(date_parse="%Y-%m-%d")),
    )


def test_date_parse_non_varchar_source_refused(tmp_path: Path) -> None:
    """A `date_parse` election on a non-VARCHAR declared column raises
    DateParseSourceColumn."""
    with pytest.raises(DateParseSourceColumn):
        _open_plan(
            build_source_test_emit(tmp_path),
            _config(
                tables=(
                    SourceTableDecl(
                        name="ords",
                        kind="order",
                        render={
                            "prop__amount": DateParseElection(date_parse="%Y-%m-%d")
                        },
                    ),
                ),
            ),
        )


def test_date_parse_on_slice_only_source_refused(tmp_path: Path) -> None:
    """A `date_parse` election naming a non-exempt slice_only column raises
    SourceSliceOnlyRead — the mode's omission posture composing with the
    parse's own refusal (surface-list growth)."""
    with pytest.raises(SourceSliceOnlyRead):
        _open_plan(
            build_slice_only_source_emit(tmp_path),
            _config(
                tables=(
                    SourceTableDecl(
                        name="patients",
                        kind="patient",
                        render={
                            "prop__loyalty_tier": DateParseElection(
                                date_parse="%Y-%m-%d"
                            )
                        },
                    ),
                ),
            ),
        )


def test_date_parse_key_composes_with_rename(tmp_path: Path) -> None:
    """`date_parse` keys are source identities, composing with `rename` the
    same way other `render` keys do."""
    plan = _open_plan(
        build_source_test_emit(tmp_path),
        _config(
            tables=(
                SourceTableDecl(
                    name="locs",
                    kind="location",
                    rename={"prop__name": "site_name"},
                    render={"prop__name": DateParseElection(date_parse="%Y-%m-%d")},
                ),
            ),
        ),
    )
    table = plan.tables[0]
    assert isinstance(table, SourceStateTablePlan)
    assert ("prop__name", "site_name") in table.columns
    assert table.render == (("prop__name", DateParseElection(date_parse="%Y-%m-%d")),)


# ---------------------------------------------------------------------------
# events: `render` on the log's one legal key (`event_sim_time`,
# mode-definitional)
# ---------------------------------------------------------------------------


def test_events_render_absent_defaults_to_timestamp(tmp_path: Path) -> None:
    """Absent `events.render`, `plan.events.render` is the mode-definitional
    default `timestamp`."""
    plan = _events_plan(tmp_path, (SourceEventSourceDecl(kind="visit"),))
    assert plan.events is not None
    assert plan.events.render == "timestamp"


def test_events_render_elects_event_sim_time_rendering(tmp_path: Path) -> None:
    """`events.render` keyed on `event_sim_time` resolves onto
    `plan.events.render`."""
    plan = _open_plan(
        build_source_test_emit(tmp_path),
        _config(
            events=SourceEventsDecl(
                name="versions",
                sources=(SourceEventSourceDecl(kind="visit"),),
                render={"event_sim_time": "date"},
            ),
        ),
    )
    assert plan.events is not None
    assert plan.events.render == "date"


def test_events_render_key_other_than_event_sim_time_refused(tmp_path: Path) -> None:
    """An `events.render` key other than `event_sim_time` raises
    RenderKeyResolves, naming the log's one legal key."""
    with pytest.raises(
        RenderKeyResolves, match="the log's one legal key is 'event_sim_time'"
    ):
        _open_plan(
            build_source_test_emit(tmp_path),
            _config(
                events=SourceEventsDecl(
                    name="versions",
                    sources=(SourceEventSourceDecl(kind="visit"),),
                    render={"occurred_at": "date"},
                ),
            ),
        )


# ---------------------------------------------------------------------------
# The membership locator (claim 69, source half) — over the spanning fixture
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def spanning(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The spanning fixture, written once for the module."""
    dest = tmp_path_factory.mktemp("spanning")
    write_spanning(dest, None)
    return dest


def test_junction_resolves_a_double_underscore_property_through_the_locator(
    spanning: Path,
) -> None:
    """A junction over (courier, capacity__holders) plans over its entry."""
    plan = _open_plan(
        spanning,
        _config(
            tables=(
                SourceTableDecl(
                    name="holders",
                    membership=MembershipRef(
                        kind="courier", property="capacity__holders"
                    ),
                ),
            )
        ),
    )
    unit = plan.tables[0]
    assert isinstance(unit, SourceJunctionTablePlan)
    assert unit.source_table == "membership__courier__capacity__holders"


def test_junction_over_an_absent_membership_pair_raises(spanning: Path) -> None:
    """A junction naming a pair with no membership entry is refused."""
    with pytest.raises(
        SourceTableMembershipUnknown,
        match=r"table 'holders': no membership table for \(courier, nope\)",
    ):
        _open_plan(
            spanning,
            _config(
                tables=(
                    SourceTableDecl(
                        name="holders",
                        membership=MembershipRef(kind="courier", property="nope"),
                    ),
                )
            ),
        )


# ---------------------------------------------------------------------------
# Contract-added columns: kind columns, mechanism columns, `join_index`
# ---------------------------------------------------------------------------


def test_columns_naming_a_tracked_siblings_kind_column_projects_it(
    spanning: Path,
) -> None:
    """`columns` naming `ref_kind__head` (its `head` sibling tracked) projects
    it as `head_kind` (claim 17)."""
    plan = _open_plan(
        spanning,
        _config(
            tables=(
                SourceTableDecl(
                    name="queues", kind="engine__queue", columns=("ref_kind__head",)
                ),
            )
        ),
    )
    table = plan.tables[0]
    assert isinstance(table, SourceStateTablePlan)
    assert ("ref_kind__head", "head_kind") in table.columns


def test_columns_naming_a_slice_only_siblings_kind_column_refused(
    tmp_path: Path,
) -> None:
    """`columns` naming `ref_kind__rebooked_to` beside its slice_only
    `prop__rebooked_to` raises SourceSliceOnlyRead naming both (claim 17)."""
    with pytest.raises(
        SourceSliceOnlyRead,
        match=r"'ref_kind__rebooked_to'.*\.prop__rebooked_to'",
    ):
        _open_plan(
            build_slice_only_kind_column_emit(tmp_path),
            _config(
                tables=(
                    SourceTableDecl(
                        name="bookings",
                        kind=REBOOKING_KIND,
                        columns=("ref_kind__rebooked_to",),
                    ),
                )
            ),
        )


@pytest.mark.parametrize("column", ["fork_path", "ref_index__courier", "record_index"])
def test_columns_naming_a_mechanism_column_not_addressable(
    spanning: Path, column: str
) -> None:
    """`columns` naming `fork_path`, `ref_index__courier` or the unelected
    `record_index` raises SourceColumnNotAddressable (claim 18)."""
    with pytest.raises(SourceColumnNotAddressable, match=f"'{column}'"):
        _open_plan(
            spanning,
            _config(
                tables=(
                    SourceTableDecl(name="orders", kind="order", columns=(column,)),
                )
            ),
        )


def test_render_key_on_a_projected_join_index_refused(spanning: Path) -> None:
    """A `render` key on the junction's projected `join_index` raises
    RenderKeyResolves (claim 20)."""
    with pytest.raises(RenderKeyResolves, match="'join_index'"):
        _open_plan(
            spanning,
            _config(
                tables=(
                    SourceTableDecl(
                        name="holders",
                        membership=MembershipRef(
                            kind="courier", property="capacity__holders"
                        ),
                        render={"join_index": "date"},
                    ),
                )
            ),
        )
