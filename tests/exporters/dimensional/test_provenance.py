"""Tests for dimensional provenance stamping.

Covers `ColumnProvenance` / `KindValueEntry` (`exporters/query_spec.py`) as
stamped by `build_grain_sql`'s fifth element and forwarded onto `QuerySpec`
by `dimensional/engine.py`'s `build_query_specs`: the resolution table from
the documentation-channel sprint spec § Phase 3 — pass-through, renamed, and
lookup columns carry a provenance entry keyed by output column name; a
derived: timestamp column keeps its entry too; computed columns (derived:
ordinal / elapsed, SCD-2 valid_from / valid_to) carry none; dimensional's
`kind_values` stays empty on every spec; stamping is deterministic across
repeated compiles of the same plan.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from _support.emit_rows import history_row, role_elements, structural_row
from _support.notices import discard_notice_sink
from _support.sidecar_builder import (
    EngineKindDecl,
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    decision_cells,
    decision_columns,
    prop_column,
    reference_columns,
    write_emit,
)

from fabulexa_forge.anchor import EffectiveAnchor, resolve_effective_anchor
from fabulexa_forge.config.models import (
    ColumnDecl,
    DateRefSpec,
    DerivedSpec,
    DimensionalConfig,
    ElapsedSpec,
    ExportConfig,
    FkClause,
    LookupClause,
    OrdinalSpec,
    SourceConfig,
    SourceDecl,
    SourceTableDecl,
    TableDecl,
    TimestampSpec,
    ValueMapSpec,
)
from fabulexa_forge.exporters.base.engine import build_base_query_specs
from fabulexa_forge.exporters.dimensional.engine import build_query_specs
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.query_spec import (
    ColumnProvenance,
    ColumnReference,
    ReferenceCondition,
)
from fabulexa_forge.exporters.source.engine import build_source_query_specs
from fabulexa_forge.exporters.source.plan import build_source_plan
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from fabulexa_forge.exporters.query_spec import QuerySpec
    from fabulexa_forge.reader.emit import Emit

_ANCHOR = EffectiveAnchor(
    start_instant=datetime.fromisoformat("2024-01-01T00:00:00+00:00"),
    timezone=ZoneInfo("UTC"),
)

# ---------------------------------------------------------------------------
# Fixture emit: team / clinician (+ a status change) / engine__decision
# ---------------------------------------------------------------------------


def _constant_property(name: str) -> dict[str, object]:
    """An untracked, constant-class VARCHAR author property column."""
    return prop_column(
        f"prop__{name}", "VARCHAR", history_tracked=False, temporal_class="constant"
    )


_TEAM = TypeDecl(
    name="team",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(_constant_property("team_name"),),
)

_CLINICIAN = TypeDecl(
    name="clinician",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(
        _constant_property("full_name"),
        prop_column(
            "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
        ),
        *reference_columns(
            "team_id", "team", history_tracked=False, temporal_class="constant"
        ),
    ),
    lifecycles=("duty",),
    element_columns={
        name: role_elements() for name in ("roles__bound", "roles__output")
    },
)

_DUTY = LifecycleDecl(
    name="duty",
    initial_state="on_duty",
    states=(
        StateDecl("on_duty"),
        StateDecl("off_duty", terminal=True, deactivates_record=False),
    ),
    roles=(),
)

_DECISION = EngineKindDecl(
    name="engine__decision",
    role="fact",
    description="A decision taken on a journey",
    columns=(
        *decision_columns(("clinician",)),
        _constant_property("journey_id"),
        _constant_property("decision_type"),
    ),
)


def _build_provenance_emit(tmp_path: Path) -> Path:
    """Build a fixture emit: one team, one clinician with a tracked status
    change, and two engine__decision rows on the clinician in the same journey.

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory).
    """
    write_emit(
        tmp_path,
        types=(_TEAM, _CLINICIAN),
        lifecycles=(_DUTY,),
        engine_kinds=(_DECISION,),
        rows={
            "records__team": [
                {
                    **structural_row("t1", 0, 0, 0, "listed", None),
                    "prop__team_name": "Cardiology",
                }
            ],
            "records__clinician": [
                {
                    **structural_row("a1", 0, 10, 25, "listed", None),
                    "prop__full_name": "Dr. Smith",
                    "prop__status": "under_treatment",
                    "prop__team_id": "t1",
                    "ref_index__team_id": 0,
                    "prop__state__duty": "on_duty",
                    "prop__run__duty": 1,
                    "prop__entered__duty": 10,
                }
            ],
            "records__engine__decision": [
                {
                    **structural_row("d1", 0, 100, 100, "engine", None),
                    **decision_cells(
                        lifecycle="duty", run=1, subject=("clinician", "a1", 0)
                    ),
                    "prop__journey_id": "j1",
                    "prop__decision_type": "arrival",
                },
                {
                    **structural_row("d2", 1, 145, 145, "engine", None),
                    **decision_cells(
                        lifecycle="duty", run=1, subject=("clinician", "a1", 0)
                    ),
                    "prop__journey_id": "j1",
                    "prop__decision_type": "triage",
                },
            ],
            "history": [
                history_row("clinician", "a1", "status", 10, "admitted"),
                history_row("clinician", "a1", "status", 25, "under_treatment"),
                history_row("clinician", "a1", "state__duty", 10, "on_duty"),
                history_row("clinician", "a1", "run__duty", 10, "1"),
            ],
        },
        branches=(
            {"fork_path": "trunk", "parent": None, "slice_at": 1000, "replication": ""},
        ),
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            }
        },
    )
    return tmp_path


# ---------------------------------------------------------------------------
# Table declarations
# ---------------------------------------------------------------------------


def _dim_clinician_table_decl() -> TableDecl:
    """dim_clinician (type1): from, correlation (rename), derived: timestamp,
    and lookup column modes -- every column faithfully carried."""
    return TableDecl(
        name="dim_clinician",
        role="dim",
        scd="type1",
        source=SourceDecl(grain="records", kind="clinician"),
        key=["clinician_id"],
        columns=[
            ColumnDecl(name="clinician_id", **{"from": "record_id"}),
            ColumnDecl(name="display_name", correlation="prop__full_name"),
            ColumnDecl(
                name="joined_at",
                derived=DerivedSpec(timestamp=TimestampSpec(source="created_sim_time")),
            ),
            ColumnDecl(
                name="team_name",
                lookup=LookupClause(property="team_name", to="team"),
            ),
        ],
    )


def _dim_clinician_scd_table_decl() -> TableDecl:
    """dim_clinician_scd (type2): carried id/status plus computed SCD-2
    valid_from/valid_to bounds."""
    return TableDecl(
        name="dim_clinician_scd",
        role="dim",
        scd="type2",
        source=SourceDecl(grain="records", kind="clinician"),
        key=["id", "valid_from"],
        columns=[
            ColumnDecl(name="id", **{"from": "record_id"}),
            ColumnDecl(name="status", **{"from": "prop__status"}),
            ColumnDecl(name="valid_from", derived=DerivedSpec(scd_window="valid_from")),
            ColumnDecl(name="valid_to", derived=DerivedSpec(scd_window="valid_to")),
        ],
    )


def _fact_decision_table_decl() -> TableDecl:
    """fact_decision: from columns plus computed ordinal + elapsed columns."""
    return TableDecl(
        name="fact_decision",
        role="fact",
        source=SourceDecl(grain="records", kind="engine__decision"),
        key=["decision_id"],
        columns=[
            ColumnDecl(name="decision_id", **{"from": "record_id"}),
            ColumnDecl(name="journey_id", **{"from": "prop__journey_id"}),
            ColumnDecl(name="changed_at", **{"from": "last_mutation_sim_time"}),
            ColumnDecl(
                name="seq",
                derived=DerivedSpec(
                    ordinal=OrdinalSpec(
                        partition_by="journey_id", order_by="changed_at"
                    )
                ),
            ),
            ColumnDecl(
                name="wait_minutes",
                derived=DerivedSpec(
                    elapsed=ElapsedSpec(
                        correlate_on="prop__journey_id",
                        other_where={"prop__decision_type": "arrival"},
                        start_source="last_mutation_sim_time",
                        end_source="last_mutation_sim_time",
                        unit="minutes",
                    )
                ),
            ),
        ],
    )


def _build_config(*table_decls: TableDecl) -> DimensionalConfig:
    """Build a DimensionalConfig from one or more table declarations."""
    return DimensionalConfig(tables=list(table_decls))


def _compile_specs(
    emit: "Emit",
    config: DimensionalConfig,
    anchor: "EffectiveAnchor | None" = None,
) -> "dict[str, QuerySpec]":
    """Compile a full-export (window=None) plan, keyed by table_name.

    `anchor` defaults to None (every existing caller reads no temporal
    election); a `date_ref` instant shape's caller passes `_ANCHOR`.
    """
    return {
        spec.table_name: spec
        for spec in build_query_specs(
            emit,
            config,
            anchor,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
    }


# ---------------------------------------------------------------------------
# Resolution table: carried vs. computed columns
# ---------------------------------------------------------------------------


def test_dim_pass_through_column_carries_source(tmp_path: Path) -> None:
    """A `from` column stamps (records__<kind>, <source column>)."""
    emit_dir = _build_provenance_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        specs = _compile_specs(emit, _build_config(_dim_clinician_table_decl()))

    assert specs["dim_clinician"].provenance["clinician_id"] == ColumnProvenance(
        source_table="records__clinician", source_column="record_id"
    )


def test_renamed_column_keyed_by_output_name(tmp_path: Path) -> None:
    """A `correlation` (rename) column's entry keys on the output name."""
    emit_dir = _build_provenance_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        specs = _compile_specs(emit, _build_config(_dim_clinician_table_decl()))

    assert specs["dim_clinician"].provenance["display_name"] == ColumnProvenance(
        source_table="records__clinician", source_column="prop__full_name"
    )


def test_lookup_column_carries_looked_up_source(tmp_path: Path) -> None:
    """A `lookup` column's entry names the looked-up property's own (table,
    column) -- not the grain's source table."""
    emit_dir = _build_provenance_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        specs = _compile_specs(emit, _build_config(_dim_clinician_table_decl()))

    assert specs["dim_clinician"].provenance["team_name"] == ColumnProvenance(
        source_table="records__team", source_column="prop__team_name"
    )


def test_temporal_rendered_column_keeps_provenance_entry(tmp_path: Path) -> None:
    """A `derived: timestamp` column still stamps its source column."""
    emit_dir = _build_provenance_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        specs = _compile_specs(emit, _build_config(_dim_clinician_table_decl()))

    assert specs["dim_clinician"].provenance["joined_at"] == ColumnProvenance(
        source_table="records__clinician", source_column="created_sim_time"
    )


def test_dim_key_column_stamped_like_any_carried_column(tmp_path: Path) -> None:
    """A dim's declared `key` column is an ordinary carried column -- the
    key list narrows nothing about which columns get a provenance entry."""
    emit_dir = _build_provenance_emit(tmp_path)
    table_decl = _dim_clinician_table_decl()
    with open_emit(emit_dir) as emit:
        specs = _compile_specs(emit, _build_config(table_decl))

    assert set(table_decl.key) <= specs["dim_clinician"].provenance.keys()


def test_scd2_valid_from_valid_to_have_no_entry(tmp_path: Path) -> None:
    """SCD-2 valid_from/valid_to are computed -- no provenance entry -- while
    the carried id/status columns still stamp."""
    emit_dir = _build_provenance_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        specs = _compile_specs(emit, _build_config(_dim_clinician_scd_table_decl()))

    provenance = specs["dim_clinician_scd"].provenance
    assert "valid_from" not in provenance
    assert "valid_to" not in provenance
    assert provenance["id"] == ColumnProvenance(
        source_table="records__clinician", source_column="record_id"
    )
    assert provenance["status"] == ColumnProvenance(
        source_table="records__clinician", source_column="prop__status"
    )


def test_date_ref_bound_shape_has_no_provenance_entry(tmp_path: Path) -> None:
    """A bound-shape `date_ref` column has no provenance entry -- it reads
    no base column -- while its `scd_window` sibling and the carried id/
    status columns still stamp as before."""
    emit_dir = _build_provenance_emit(tmp_path)
    table_decl = TableDecl(
        name="dim_clinician_scd",
        role="dim",
        scd="type2",
        source=SourceDecl(grain="records", kind="clinician"),
        key=["id", "valid_from"],
        columns=[
            ColumnDecl(name="id", **{"from": "record_id"}),
            ColumnDecl(name="status", **{"from": "prop__status"}),
            ColumnDecl(name="valid_from", derived=DerivedSpec(scd_window="valid_from")),
            ColumnDecl(
                name="valid_from_key", date_ref=DateRefSpec(scd_window="valid_from")
            ),
            ColumnDecl(
                name="valid_to_key", date_ref=DateRefSpec(scd_window="valid_to")
            ),
        ],
    )
    with open_emit(emit_dir) as emit:
        specs = _compile_specs(emit, _build_config(table_decl), anchor=_ANCHOR)

    provenance = specs["dim_clinician_scd"].provenance
    assert "valid_from" not in provenance
    assert "valid_from_key" not in provenance
    assert "valid_to_key" not in provenance
    assert provenance["id"] == ColumnProvenance(
        source_table="records__clinician", source_column="record_id"
    )
    assert provenance["status"] == ColumnProvenance(
        source_table="records__clinician", source_column="prop__status"
    )


def test_fact_grain_columns_carried_computed_columns_absent(tmp_path: Path) -> None:
    """A fact's `from` columns stamp; `derived: ordinal` (seq) and
    `derived: elapsed` (wait_minutes) get no entry."""
    emit_dir = _build_provenance_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        specs = _compile_specs(emit, _build_config(_fact_decision_table_decl()))

    provenance = specs["fact_decision"].provenance
    assert provenance["decision_id"] == ColumnProvenance(
        source_table="records__engine__decision", source_column="record_id"
    )
    assert provenance["journey_id"] == ColumnProvenance(
        source_table="records__engine__decision", source_column="prop__journey_id"
    )
    assert provenance["changed_at"] == ColumnProvenance(
        source_table="records__engine__decision", source_column="last_mutation_sim_time"
    )
    assert "seq" not in provenance
    assert "wait_minutes" not in provenance


def test_value_map_column_stamps_source_and_applied_map(tmp_path: Path) -> None:
    """A `derived: value_map` column stamps its source column plus the
    applied map as (source value, rendered text) pairs in declaration
    order -- the documentation channel's handle on the post-map domain."""
    emit_dir = _build_provenance_emit(tmp_path)
    table_decl = TableDecl(
        name="fact_event",
        role="fact",
        source=SourceDecl(grain="records", kind="engine__decision"),
        key=["event_id"],
        columns=[
            ColumnDecl(name="event_id", **{"from": "record_id"}),
            ColumnDecl(
                name="event_type",
                derived=DerivedSpec(
                    value_map=ValueMapSpec(
                        **{"from": "prop__decision_type"},
                        map={"arrival": "patient_arrived", "triage": "triaged"},
                    )
                ),
            ),
        ],
    )
    with open_emit(emit_dir) as emit:
        specs = _compile_specs(emit, _build_config(table_decl))

    assert specs["fact_event"].provenance["event_type"] == ColumnProvenance(
        source_table="records__engine__decision",
        source_column="prop__decision_type",
        value_map=(("arrival", "patient_arrived"), ("triage", "triaged")),
    )


# ---------------------------------------------------------------------------
# kind_values / determinism
# ---------------------------------------------------------------------------


def test_kind_values_empty_on_every_dimensional_spec(tmp_path: Path) -> None:
    """Dimensional has no kind-name-as-value output column: kind_values
    stays empty on every compiled spec (a pinned fact, not a default left to
    chance)."""
    emit_dir = _build_provenance_emit(tmp_path)
    config = _build_config(_dim_clinician_table_decl(), _fact_decision_table_decl())
    with open_emit(emit_dir) as emit:
        specs = _compile_specs(emit, config)

    for spec in specs.values():
        assert spec.kind_values == {}


# ---------------------------------------------------------------------------
# author_descriptions: keyed by each column entry's own output name
# ---------------------------------------------------------------------------


def test_dim_table_descriptions_stamped_for_entries_carrying_one(
    tmp_path: Path,
) -> None:
    """`author_descriptions` carries exactly the entries with a `description`,
    keyed by the entry's own output name -- no rename translation applies."""
    emit_dir = _build_provenance_emit(tmp_path)
    table_decl = TableDecl(
        name="dim_clinician",
        role="dim",
        scd="type1",
        source=SourceDecl(grain="records", kind="clinician"),
        key=["clinician_id"],
        columns=[
            ColumnDecl(
                name="clinician_id",
                **{"from": "record_id"},
                description="The clinician's identity.",
            ),
            ColumnDecl(name="display_name", correlation="prop__full_name"),
        ],
    )
    with open_emit(emit_dir) as emit:
        specs = _compile_specs(emit, _build_config(table_decl))

    assert specs["dim_clinician"].author_descriptions == {
        "clinician_id": "The clinician's identity."
    }


def test_dim_derived_and_null_column_description_stamped(tmp_path: Path) -> None:
    """A `derived` column's and a `null:` column's own `description` both
    stamp -- every column entry mode may carry one."""
    emit_dir = _build_provenance_emit(tmp_path)
    table_decl = TableDecl(
        name="dim_clinician",
        role="dim",
        scd="type1",
        source=SourceDecl(grain="records", kind="clinician"),
        key=["clinician_id"],
        columns=[
            ColumnDecl(name="clinician_id", **{"from": "record_id"}),
            ColumnDecl(
                name="joined_at",
                derived=DerivedSpec(timestamp=TimestampSpec(source="created_sim_time")),
                description="When the clinician joined.",
            ),
            ColumnDecl(
                name="placeholder",
                null=True,
                description="Reserved for future use.",
            ),
        ],
    )
    with open_emit(emit_dir) as emit:
        specs = _compile_specs(emit, _build_config(table_decl))

    assert specs["dim_clinician"].author_descriptions == {
        "joined_at": "When the clinician joined.",
        "placeholder": "Reserved for future use.",
    }


def test_dim_table_with_no_descriptions_stamps_empty_map(tmp_path: Path) -> None:
    """A table whose entries carry no `description` stamps an empty map."""
    emit_dir = _build_provenance_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        specs = _compile_specs(emit, _build_config(_dim_clinician_table_decl()))

    assert specs["dim_clinician"].author_descriptions == {}


# ---------------------------------------------------------------------------
# author_table_description
# ---------------------------------------------------------------------------


def test_dim_described_table_stamps_declaration_prose(tmp_path: Path) -> None:
    """A table declaration carrying `description` stamps its spec's
    `author_table_description` verbatim."""
    emit_dir = _build_provenance_emit(tmp_path)
    table_decl = TableDecl(
        name="dim_clinician",
        role="dim",
        scd="type1",
        source=SourceDecl(grain="records", kind="clinician"),
        key=["clinician_id"],
        description="The clinician dimension.",
        columns=[ColumnDecl(name="clinician_id", **{"from": "record_id"})],
    )
    with open_emit(emit_dir) as emit:
        specs = _compile_specs(emit, _build_config(table_decl))

    assert specs["dim_clinician"].author_table_description == "The clinician dimension."


def test_dim_undescribed_table_stamps_none(tmp_path: Path) -> None:
    """A table declaration with no `description` stamps `None`."""
    emit_dir = _build_provenance_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        specs = _compile_specs(emit, _build_config(_dim_clinician_table_decl()))

    assert specs["dim_clinician"].author_table_description is None


def test_dim_shapes_no_spec_as_a_change_log(tmp_path: Path) -> None:
    """Dimensional has no event log: no compiled spec has the
    `change_log` form."""
    emit_dir = _build_provenance_emit(tmp_path)
    config = _build_config(_dim_clinician_table_decl(), _fact_decision_table_decl())
    with open_emit(emit_dir) as emit:
        specs = _compile_specs(emit, config)

    for spec in specs.values():
        assert spec.shape.form != "change_log"


def test_provenance_deterministic_across_compiles(tmp_path: Path) -> None:
    """Two compiles of the same plan against the same emit yield equal
    provenance maps."""
    emit_dir = _build_provenance_emit(tmp_path)
    config = _build_config(_dim_clinician_table_decl(), _fact_decision_table_decl())

    with open_emit(emit_dir) as emit:
        first = _compile_specs(emit, config)
        second = _compile_specs(emit, config)

    assert {name: spec.provenance for name, spec in first.items()} == {
        name: spec.provenance for name, spec in second.items()
    }


# ---------------------------------------------------------------------------
# date_ref: ColumnProvenance for both shapes
# ---------------------------------------------------------------------------


def test_date_ref_instant_shape_stamps_source_provenance(tmp_path: Path) -> None:
    """A `date_ref` instant shape's ColumnProvenance names the grain's
    resolved source table and `date_ref.source` -- the same shape an
    explicit `derived: timestamp` election stamps."""
    emit_dir = _build_provenance_emit(tmp_path)
    table_decl = TableDecl(
        name="dim_clinician",
        role="dim",
        scd="type1",
        source=SourceDecl(grain="records", kind="clinician"),
        key=["clinician_id"],
        columns=[
            ColumnDecl(name="clinician_id", **{"from": "record_id"}),
            ColumnDecl(
                name="joined_date_key", date_ref=DateRefSpec(source="created_sim_time")
            ),
        ],
    )
    with open_emit(emit_dir) as emit:
        specs = _compile_specs(emit, _build_config(table_decl), anchor=_ANCHOR)

    assert specs["dim_clinician"].provenance["joined_date_key"] == ColumnProvenance(
        source_table="records__clinician", source_column="created_sim_time"
    )


def test_date_ref_parse_shape_stamps_source_provenance(tmp_path: Path) -> None:
    """A `date_ref` parse shape's ColumnProvenance names the grain's resolved
    source table and `date_ref.from_` -- no anchor required."""
    emit_dir = _build_provenance_emit(tmp_path)
    table_decl = TableDecl(
        name="dim_clinician",
        role="dim",
        scd="type1",
        source=SourceDecl(grain="records", kind="clinician"),
        key=["clinician_id"],
        columns=[
            ColumnDecl(name="clinician_id", **{"from": "record_id"}),
            ColumnDecl(
                name="name_date_key",
                date_ref=DateRefSpec(**{"from": "prop__full_name"}, format="%Y-%m-%d"),
            ),
        ],
    )
    with open_emit(emit_dir) as emit:
        specs = _compile_specs(emit, _build_config(table_decl))

    assert specs["dim_clinician"].provenance["name_date_key"] == ColumnProvenance(
        source_table="records__clinician", source_column="prop__full_name"
    )


# ---------------------------------------------------------------------------
# QuerySpec.references: fk -> resolved dim, date_ref -> dim_date
# ---------------------------------------------------------------------------

_TEAM_KEY = ColumnReference("dim_team", "team_id", None, False)
_CALENDAR_KEY = ColumnReference("dim_date", "date_key", None, False)


def test_references_stamps_fk_and_date_ref_in_declaration_order(tmp_path: Path) -> None:
    """`QuerySpec.references` points each `fk` column at its resolved dim's
    key column and each `date_ref` column at `dim_date.date_key`, in
    declaration order."""
    emit_dir = _build_provenance_emit(tmp_path)
    dim_team = TableDecl(
        name="dim_team",
        role="dim",
        scd="type1",
        source=SourceDecl(grain="records", kind="team"),
        key=["team_id"],
        columns=[ColumnDecl(name="team_id", **{"from": "record_id"})],
    )
    fact = TableDecl(
        name="fact_clinician",
        role="fact",
        source=SourceDecl(grain="records", kind="clinician"),
        key=["clinician_id"],
        columns=[
            ColumnDecl(name="clinician_id", **{"from": "record_id"}),
            ColumnDecl(name="team_key", fk=FkClause(to="dim_team", via="reference")),
            ColumnDecl(
                name="joined_date_key", date_ref=DateRefSpec(source="created_sim_time")
            ),
        ],
    )
    with open_emit(emit_dir) as emit:
        specs = _compile_specs(emit, _build_config(dim_team, fact), anchor=_ANCHOR)

    assert list(specs["fact_clinician"].references.items()) == [
        ("team_key", (_TEAM_KEY,)),
        ("joined_date_key", (_CALENDAR_KEY,)),
    ]


def test_references_stamps_bound_shape_date_ref_in_declaration_order(
    tmp_path: Path,
) -> None:
    """`references` points each bound-shape `date_ref` column at `dim_date`,
    in declaration order, on a type2 dim compiled beside a fact carrying an
    `fk` -- the bound shape and `fk` cannot share one `scd: type2` table
    (Scd2ColumnModeSupported), so the `fk` lives on the sibling fact."""
    emit_dir = _build_provenance_emit(tmp_path)
    dim_team = TableDecl(
        name="dim_team",
        role="dim",
        scd="type1",
        source=SourceDecl(grain="records", kind="team"),
        key=["team_id"],
        columns=[ColumnDecl(name="team_id", **{"from": "record_id"})],
    )
    dim_clinician_scd = TableDecl(
        name="dim_clinician_scd",
        role="dim",
        scd="type2",
        source=SourceDecl(grain="records", kind="clinician"),
        key=["id", "valid_from"],
        columns=[
            ColumnDecl(name="id", **{"from": "record_id"}),
            ColumnDecl(name="status", **{"from": "prop__status"}),
            ColumnDecl(name="valid_from", derived=DerivedSpec(scd_window="valid_from")),
            ColumnDecl(
                name="valid_from_key", date_ref=DateRefSpec(scd_window="valid_from")
            ),
            ColumnDecl(
                name="valid_to_key", date_ref=DateRefSpec(scd_window="valid_to")
            ),
        ],
    )
    fact_clinician = TableDecl(
        name="fact_clinician",
        role="fact",
        source=SourceDecl(grain="records", kind="clinician"),
        key=["clinician_id"],
        columns=[
            ColumnDecl(name="clinician_id", **{"from": "record_id"}),
            ColumnDecl(name="team_key", fk=FkClause(to="dim_team", via="reference")),
        ],
    )
    with open_emit(emit_dir) as emit:
        specs = _compile_specs(
            emit,
            _build_config(dim_team, dim_clinician_scd, fact_clinician),
            anchor=_ANCHOR,
        )

    assert list(specs["dim_clinician_scd"].references.items()) == [
        ("valid_from_key", (_CALENDAR_KEY,)),
        ("valid_to_key", (_CALENDAR_KEY,)),
    ]
    assert list(specs["fact_clinician"].references.items()) == [
        ("team_key", (_TEAM_KEY,))
    ]


def test_table_with_no_fk_or_date_ref_has_empty_references(tmp_path: Path) -> None:
    """A table declaring neither `fk` nor `date_ref` stamps `references={}`."""
    emit_dir = _build_provenance_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        specs = _compile_specs(emit, _build_config(_dim_clinician_table_decl()))

    assert specs["dim_clinician"].references == {}


# ---------------------------------------------------------------------------
# QuerySpec.window_bounds: bound-shape date_ref -> its bound, declaration order
# ---------------------------------------------------------------------------


def test_window_bounds_stamps_bound_shape_date_ref_in_declaration_order(
    tmp_path: Path,
) -> None:
    """`QuerySpec.window_bounds` maps each bound-shape `date_ref` column to
    its bound, in declaration order; every key is also a `references` key
    pointing at `dim_date`."""
    emit_dir = _build_provenance_emit(tmp_path)
    table_decl = TableDecl(
        name="dim_clinician_scd",
        role="dim",
        scd="type2",
        source=SourceDecl(grain="records", kind="clinician"),
        key=["id", "valid_from"],
        columns=[
            ColumnDecl(name="id", **{"from": "record_id"}),
            ColumnDecl(name="status", **{"from": "prop__status"}),
            ColumnDecl(name="valid_from", derived=DerivedSpec(scd_window="valid_from")),
            ColumnDecl(
                name="valid_from_key", date_ref=DateRefSpec(scd_window="valid_from")
            ),
            ColumnDecl(
                name="valid_to_key", date_ref=DateRefSpec(scd_window="valid_to")
            ),
        ],
    )
    with open_emit(emit_dir) as emit:
        specs = _compile_specs(emit, _build_config(table_decl), anchor=_ANCHOR)

    spec = specs["dim_clinician_scd"]
    assert list(spec.window_bounds.items()) == [
        ("valid_from_key", "valid_from"),
        ("valid_to_key", "valid_to"),
    ]
    assert spec.window_bounds.keys() <= spec.references.keys()
    assert all(spec.references[key] == (_CALENDAR_KEY,) for key in spec.window_bounds)


def test_table_with_no_bound_shape_date_ref_has_empty_window_bounds(
    tmp_path: Path,
) -> None:
    """A table declaring no bound-shape `date_ref` stamps `window_bounds={}`."""
    emit_dir = _build_provenance_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        specs = _compile_specs(emit, _build_config(_dim_clinician_table_decl()))

    assert specs["dim_clinician"].window_bounds == {}


def test_base_mode_spec_has_empty_window_bounds(tmp_path: Path) -> None:
    """A non-dimensional (base) compiled QuerySpec's `window_bounds` stays
    empty -- only the dimensional engine stamps it."""
    emit_dir = _build_provenance_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        specs = build_base_query_specs(
            emit,
            ExportConfig(title="Test export", mode="base"),
            None,
            None,
            notice_sink=discard_notice_sink,
        )

    assert all(spec.window_bounds == {} for spec in specs)


def test_source_mode_spec_has_empty_window_bounds(tmp_path: Path) -> None:
    """A non-dimensional (source) compiled QuerySpec's `window_bounds` stays
    empty."""
    emit_dir = _build_provenance_emit(tmp_path)
    config = ExportConfig(
        title="Test export",
        mode="source",
        source=SourceConfig(
            tables=(SourceTableDecl(name="clinician", kind="clinician"),)
        ),
    )
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        assert anchor is not None
        election = resolve_election(emit.sidecar, config.keys)
        plan = build_source_plan(emit, config, anchor, election, discard_notice_sink)
        specs = build_source_query_specs(plan)

    assert all(spec.window_bounds == {} for spec in specs)


def test_base_mode_spec_stamps_id_and_number_references(tmp_path: Path) -> None:
    """A base compile stamps a reference's id and number columns, each at the
    target's own, an any-kind reference's under the condition naming its
    kind; a table that references nothing stays empty."""
    emit_dir = _build_provenance_emit(tmp_path)
    on_clinician = ReferenceCondition("ref_kind__subject", "clinician")
    with open_emit(emit_dir) as emit:
        specs = build_base_query_specs(
            emit,
            ExportConfig(title="Test export", mode="base"),
            None,
            None,
            notice_sink=discard_notice_sink,
        )

    references = {spec.table_name: spec.references for spec in specs}
    assert references == {
        "team": {},
        "clinician": {
            "prop__team_id": (ColumnReference("team", "id", None, False),),
            "team_id_key": (ColumnReference("team", "team_key", None, False),),
        },
        "engine__decision": {
            "prop__subject": (ColumnReference("clinician", "id", on_clinician, False),),
            "subject_key": (
                ColumnReference("clinician", "clinician_key", on_clinician, False),
            ),
        },
    }


def test_source_mode_spec_stamps_references(tmp_path: Path) -> None:
    """A source compile stamps a reference column at the target table's
    identity column; a table that references nothing stays empty."""
    emit_dir = _build_provenance_emit(tmp_path)
    config = ExportConfig(
        title="Test export",
        mode="source",
        source=SourceConfig(
            tables=(
                SourceTableDecl(name="clinician", kind="clinician"),
                SourceTableDecl(name="team", kind="team"),
            )
        ),
    )
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        assert anchor is not None
        election = resolve_election(emit.sidecar, config.keys)
        plan = build_source_plan(emit, config, anchor, election, discard_notice_sink)
        specs = build_source_query_specs(plan)

    references = {spec.table_name: spec.references for spec in specs}
    assert references == {
        "clinician": {"team_id": (ColumnReference("team", "id", None, False),)},
        "team": {},
    }
