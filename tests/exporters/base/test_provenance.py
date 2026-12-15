"""Tests for base-mode provenance stamping (`exporters/base/plan.py`).

Covers `ColumnProvenance` on `BaseTableSpec`, per the documentation-channel
sprint spec § Phase 4: every projected payload and structural (state-at)
column stamps, rename included; the re-derived edge keys (`<kind>_key` /
`<p>_key`) get no entry at any horizon, since `build_base_plan` is itself
horizon-agnostic (the horizon is a render-time concern); and a `BaseTableSpec`
built directly, bypassing its builder, defaults `provenance` to empty. The
number columns are described instead, in README and manifest alike.
"""

from __future__ import annotations

from pathlib import Path

from _support.computed_columns import exported_column_docs
from _support.notices import discard_notice_sink
from _support.spanning import write_spanning

from fabulexa_forge.config.models import BaseConfig, RenameEntry
from fabulexa_forge.exporters.base.plan import BaseTableSpec, build_base_plan
from fabulexa_forge.exporters.query_spec import ColumnProvenance
from fabulexa_forge.reader.emit import open_emit

from ._base_emits import DAY_NS, build_reference_edge_emit


def _actor_spec(tmp_path: Path, config: "BaseConfig | None" = None) -> BaseTableSpec:
    """Build the reference-edge fixture's plan and return the `actor` spec."""
    emit_dir = build_reference_edge_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        plan = build_base_plan(emit.sidecar, config, notice_sink=discard_notice_sink)
    return next(t for t in plan.tables if t.kind == "actor")


# ---------------------------------------------------------------------------
# Carried columns: payload, structural, rename
# ---------------------------------------------------------------------------


def test_projected_structural_column_carries_source(tmp_path: Path) -> None:
    """The self identity's state-at entry names its `record_id` source
    column under the default `id` output name."""
    spec = _actor_spec(tmp_path)

    assert spec.provenance["id"] == ColumnProvenance(
        source_table="records__actor", source_column="record_id"
    )
    assert spec.provenance["created_sim_time"] == ColumnProvenance(
        source_table="records__actor", source_column="created_sim_time"
    )


def test_projected_payload_column_carries_source(tmp_path: Path) -> None:
    """A reference-valued `prop__<p>` payload column stamps under its
    unrenamed default output name (base does not strip `prop__` by default)."""
    spec = _actor_spec(tmp_path)

    assert spec.provenance["prop__lead_id"] == ColumnProvenance(
        source_table="records__actor", source_column="prop__lead_id"
    )
    assert spec.provenance["prop__backup_id"] == ColumnProvenance(
        source_table="records__actor", source_column="prop__backup_id"
    )


def test_renamed_column_keyed_by_output_name(tmp_path: Path) -> None:
    """A `rename.columns` entry's provenance keys on the new output name,
    still naming the same source column (rename never re-sources a value)."""
    config = BaseConfig(
        rename=[
            RenameEntry(table="records__actor", columns={"prop__lead_id": "leader"})
        ]
    )
    spec = _actor_spec(tmp_path, config)

    assert spec.provenance["leader"] == ColumnProvenance(
        source_table="records__actor", source_column="prop__lead_id"
    )
    assert "prop__lead_id" not in spec.provenance


# ---------------------------------------------------------------------------
# author_descriptions: translated through the matched entry's `columns`
# ---------------------------------------------------------------------------


def test_descriptions_only_rename_entry_compiles_and_stamps(tmp_path: Path) -> None:
    """A descriptions-only rename entry (no `name`, no `columns`) compiles,
    stamping its descriptions keyed on the unrenamed default output name."""
    config = BaseConfig(
        rename=[
            RenameEntry(
                table="records__actor",
                descriptions={"prop__lead_id": "The lead's identity."},
            )
        ]
    )
    spec = _actor_spec(tmp_path, config)

    assert spec.author_descriptions == {"prop__lead_id": "The lead's identity."}


def test_descriptions_key_translates_through_columns_rename(tmp_path: Path) -> None:
    """A `descriptions` key translates through the entry's `columns` renames
    to the resulting output name."""
    config = BaseConfig(
        rename=[
            RenameEntry(
                table="records__actor",
                columns={"prop__lead_id": "leader"},
                descriptions={"prop__lead_id": "The lead's identity."},
            )
        ]
    )
    spec = _actor_spec(tmp_path, config)

    assert spec.author_descriptions == {"leader": "The lead's identity."}
    assert "prop__lead_id" not in spec.author_descriptions


def test_descriptions_absent_when_no_rename_entry_matches(tmp_path: Path) -> None:
    """No matching rename entry -- `author_descriptions` stays empty."""
    spec = _actor_spec(tmp_path)

    assert spec.author_descriptions == {}


# ---------------------------------------------------------------------------
# Re-derived edge keys: no entry, any horizon
# ---------------------------------------------------------------------------


def test_edge_key_columns_absent_from_provenance(tmp_path: Path) -> None:
    """The self `<kind>_key` and per-edge `<p>_key` columns are computed
    (`record_index` / `ref_index__<p>`, re-derived at render), never carried
    -- no provenance entry."""
    spec = _actor_spec(tmp_path)

    assert "actor_key" not in spec.provenance
    assert "lead_id_key" not in spec.provenance
    assert "backup_id_key" not in spec.provenance


def test_edge_key_columns_absent_under_a_slice_at_horizon(tmp_path: Path) -> None:
    """`build_base_plan` is horizon-agnostic (the horizon is supplied at
    render, never at plan build): a `slice_at`-bearing config yields the
    identical provenance map, key columns still absent."""
    unsliced_dir = tmp_path / "unsliced"
    unsliced_dir.mkdir()
    sliced_dir = tmp_path / "sliced"
    sliced_dir.mkdir()
    unsliced = _actor_spec(unsliced_dir)
    sliced = _actor_spec(sliced_dir, BaseConfig(slice_at=2 * DAY_NS))

    assert sliced.provenance == unsliced.provenance
    assert "actor_key" not in sliced.provenance
    assert "lead_id_key" not in sliced.provenance
    assert "backup_id_key" not in sliced.provenance


# ---------------------------------------------------------------------------
# The number columns' descriptions, in an export's README and manifest
# ---------------------------------------------------------------------------

_OWN_NUMBER = "Numbers the records from 0, in the order they began."
_REFERENCE_NUMBER = "The number of the record it points to; NULL when there is none."


def test_number_columns_are_described_after_a_rename_and_an_election(
    tmp_path: Path,
) -> None:
    """A table's own number and each reference's carry forge's text under a
    renamed output name, and where a kind elects its number as its key."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_spanning(emit_dir, None)
    config = {
        "title": "Test export",
        "mode": "base",
        "keys": {"customer": "record_index"},
        "base": {
            "rename": [
                {
                    "table": "records__order",
                    "name": "orders",
                    "columns": {
                        "record_index": "order_no",
                        "ref_index__customer": "customer_no",
                    },
                }
            ]
        },
    }

    docs = exported_column_docs(emit_dir, config, tmp_path / "out")

    assert ("customer", "id") not in docs
    assert docs["customer", "customer_key"] == (_OWN_NUMBER, None)
    assert docs["orders", "order_no"] == (_OWN_NUMBER, None)
    assert docs["orders", "customer_no"] == (_REFERENCE_NUMBER, None)
    assert docs["orders", "courier_key"] == (_REFERENCE_NUMBER, None)
    assert docs["engine__decision", "subject_key"] == (_REFERENCE_NUMBER, None)


def test_author_description_wins_on_a_number_column(tmp_path: Path) -> None:
    """The author's text replaces forge's on a table's own number and on a
    reference's; the other reference keeps forge's."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_spanning(emit_dir, None)
    config = {
        "title": "Test export",
        "mode": "base",
        "base": {
            "rename": [
                {
                    "table": "records__order",
                    "descriptions": {
                        "record_index": "The order's number.",
                        "ref_index__customer": "Who ordered.",
                    },
                }
            ]
        },
    }

    docs = exported_column_docs(emit_dir, config, tmp_path / "out")

    assert docs["order", "order_key"] == ("The order's number.", None)
    assert docs["order", "customer_key"] == ("Who ordered.", None)
    assert docs["order", "courier_key"] == (_REFERENCE_NUMBER, None)


def test_bare_export_describes_all_but_the_emits_undocumented_columns(
    tmp_path: Path,
) -> None:
    """With no `base` section, the columns without a description are exactly
    the delivered properties the emit itself does not describe."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_spanning(emit_dir, None)

    docs = exported_column_docs(
        emit_dir, {"title": "Test export", "mode": "base"}, tmp_path / "out"
    )

    with open_emit(emit_dir) as emit:
        documentation = emit.sidecar.documentation()
        undocumented = {
            (kind, column)
            for kind, column in docs
            if column.startswith("prop__")
            and documentation.column_doc(f"records__{kind}", column) is None
        }
    assert undocumented
    assert {key for key, doc in docs.items() if doc[0] is None} == undocumented


# ---------------------------------------------------------------------------
# description: the matched rename entry's table-level prose
# ---------------------------------------------------------------------------


def test_described_rename_entry_stamps_declaration_prose(tmp_path: Path) -> None:
    """A matched rename entry's `description` stamps the target table
    spec's `description` verbatim."""
    config = BaseConfig(
        rename=[
            RenameEntry(
                table="records__actor",
                name="actors",
                description="The actor records table.",
            )
        ]
    )
    spec = _actor_spec(tmp_path, config)

    assert spec.description == "The actor records table."


def test_description_only_rename_entry_compiles_and_stamps(tmp_path: Path) -> None:
    """A description-only rename entry (no `name`, no `columns`) compiles,
    stamping its `description` on the matched table."""
    config = BaseConfig(
        rename=[
            RenameEntry(table="records__actor", description="The actor records table.")
        ]
    )
    spec = _actor_spec(tmp_path, config)

    assert spec.description == "The actor records table."


def test_unmatched_table_stamps_none(tmp_path: Path) -> None:
    """A kind with no matching rename entry stamps `description=None`."""
    spec = _actor_spec(tmp_path)

    assert spec.description is None


# ---------------------------------------------------------------------------
# Determinism + builder-only construction
# ---------------------------------------------------------------------------


def test_provenance_deterministic_across_plan_builds(tmp_path: Path) -> None:
    """Two plan builds against the same emit yield an equal provenance map."""
    emit_dir = build_reference_edge_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        first = build_base_plan(emit.sidecar, None, notice_sink=discard_notice_sink)
        second = build_base_plan(emit.sidecar, None, notice_sink=discard_notice_sink)

    assert [t.provenance for t in first.tables] == [t.provenance for t in second.tables]


def test_base_table_spec_provenance_defaults_to_empty_when_hand_constructed() -> None:
    """A `BaseTableSpec` built directly (bypassing `_resolve_specs`) defaults
    `provenance` to empty -- the absence-detection default the builder
    always overrides in practice."""
    spec = BaseTableSpec(
        kind="k",
        table_name="k",
        properties=frozenset(),
        has_presentation_id=False,
        identity_surface="record_id",
        reference_keys=(),
        column_renames={},
    )
    assert spec.provenance == {}
