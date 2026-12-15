"""Tests for the companion README renderer: the ordering contract
(render_readme) and a per-mode template smoke assertion."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from _support.branches import SURGE_BRANCH

from exporters.companion._fixtures import (
    ACTOR_TABLE_DESCRIPTION,
    EVENT_LOG_ITEM_TYPE_DESCRIPTION,
    EVENT_LOG_TABLE_DESCRIPTION,
    SCENARIO_NAME,
    documented_actor_table_report,
    event_log_table_report,
    history_interval_table_report,
    structural_identity_table_report,
    titled_config,
    value_mapped_table_report,
    write_documented_emit,
    write_minimal_emit,
)
from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION
from fabulexa_forge.anchor import EffectiveAnchor
from fabulexa_forge.exporters.companion import dictionary as dictionary_module
from fabulexa_forge.exporters.companion import readme as readme_module
from fabulexa_forge.exporters.companion.overlay import ReadmeOverlay
from fabulexa_forge.exporters.companion.readme import render_readme
from fabulexa_forge.exporters.query_spec import (
    ColumnProvenance,
    ExportReport,
    KindValueEntry,
    TableKeys,
    TableReport,
)
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.sidecar import Sidecar

# ---------------------------------------------------------------------------
# Fakes -- mirrors tests/reader/test_schema_loader.py's convention
# ---------------------------------------------------------------------------


class _UnreadableRef:
    """A traversable-like ref whose read_text always raises."""

    def __init__(self, exc_type: type[Exception]) -> None:
        self._exc_type = exc_type

    def __truediv__(self, other: str) -> "_UnreadableRef":
        return self

    def read_text(self, encoding: str = "utf-8") -> str:
        raise self._exc_type("resource not readable")


class _NowherePath:
    """A Path-like whose parent/joins resolve to itself and which never exists."""

    def __init__(self, _path: str) -> None:
        pass

    @property
    def parent(self) -> "_NowherePath":
        return self

    def __truediv__(self, other: str) -> "_NowherePath":
        return self

    def exists(self) -> bool:
        return False


_ANCHOR = EffectiveAnchor(
    start_instant=datetime(2024, 1, 1, tzinfo=timezone.utc), timezone=ZoneInfo("UTC")
)


def _two_table_report(*, row_count: int | None) -> ExportReport:
    """A keyed 'patients' table and a keyless 'visits' table, in this order."""
    return ExportReport(
        tables=(
            TableReport(
                name="patients",
                columns=(("id", "BIGINT"), ("mrn", "VARCHAR")),
                row_count=row_count,
                keys=TableKeys(primary_key=("id",), unique=(("mrn",),)),
                write_mode="create",
                provenance={},
                kind_values={},
                author_descriptions={},
                author_table_description=None,
                event_log=False,
                supplement=None,
                calendar=None,
                references={},
                window_bounds={},
                computed_docs={},
            ),
            TableReport(
                name="visits",
                columns=(("visit_id", "BIGINT"),),
                row_count=row_count,
                keys=None,
                write_mode="create",
                provenance={},
                kind_values={},
                author_descriptions={},
                author_table_description=None,
                event_log=False,
                supplement=None,
                calendar=None,
                references={},
                window_bounds={},
                computed_docs={},
            ),
        )
    )


def _render(
    tmp_path: Path,
    *,
    overlay: ReadmeOverlay | None,
    anchor: EffectiveAnchor | None,
    row_count: int | None = 1,
    branches: list[dict[str, object]] | None = None,
) -> str:
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_minimal_emit(emit_dir, branches=branches)
    with open_emit(emit_dir) as emit:
        return render_readme(
            config=titled_config("base"),
            emit=emit,
            report=_two_table_report(row_count=row_count),
            overlay=overlay,
            anchor=anchor,
            manifest_filename="base-manifest.json",
        )


# ---------------------------------------------------------------------------
# Ordering contract
# ---------------------------------------------------------------------------


def test_ordering_contract_full_sequence(tmp_path: Path) -> None:
    """Title+marker -> overview -> template prose -> per-table sections in
    report order -> anchor facts -> emit identity, in that order."""
    overlay = ReadmeOverlay(
        overview="Nightly extract.", table_notes={"patients": "One row per patient."}
    )
    text = _render(tmp_path, overlay=overlay, anchor=_ANCHOR)

    title_index = text.index("# Test export")
    marker_index = text.index("base-manifest.json")
    overview_index = text.index("## Overview")
    template_index = text.index("## Reading this export")
    patients_index = text.index("### patients")
    visits_index = text.index("### visits")
    anchor_index = text.index("## Anchor")
    identity_index = text.index("## Emit Identity")

    assert (
        title_index
        < marker_index
        < overview_index
        < template_index
        < patients_index
        < visits_index
        < anchor_index
        < identity_index
    )


@pytest.mark.parametrize(
    ("branches", "branch_lines"),
    [
        (
            None,
            "- fork_path: trunk\n- forked_at: none (root branch)\n- slice_at: 0\n",
        ),
        (
            [SURGE_BRANCH],
            "- fork_path: trunk@surge\n- forked_at: 500\n- slice_at: 1000\n",
        ),
    ],
    ids=["trunk", "non_root"],
)
def test_emit_identity_renders_forked_at_after_fork_path(
    tmp_path: Path, branches: list[dict[str, object]] | None, branch_lines: str
) -> None:
    """The emit-identity section renders the branch's start between fork_path
    and slice_at: `none (root branch)` on trunk, the integer on a non-root
    branch."""
    text = _render(tmp_path, overlay=None, anchor=None, branches=branches)

    identity = text[text.index("## Emit Identity") :]
    assert branch_lines in identity


def test_table_with_overlay_note_renders_it(tmp_path: Path) -> None:
    """A table naming an overlay slot renders that slot's note in its section."""
    overlay = ReadmeOverlay(
        overview=None, table_notes={"patients": "One row per patient."}
    )
    text = _render(tmp_path, overlay=overlay, anchor=None)

    patients_section = text[text.index("### patients") : text.index("### visits")]
    assert "One row per patient." in patients_section


def test_table_without_overlay_slot_has_no_placeholder(tmp_path: Path) -> None:
    """A table naming no overlay slot renders derived facts only -- no
    placeholder text stands in for the absent note."""
    overlay = ReadmeOverlay(
        overview=None, table_notes={"patients": "One row per patient."}
    )
    text = _render(tmp_path, overlay=overlay, anchor=None)

    visits_section = text[text.index("### visits") :]
    assert "Columns:" in visits_section
    assert "visit_id" in visits_section
    assert "One row per patient." not in visits_section
    assert "None" not in visits_section


def test_column_key_markings(tmp_path: Path) -> None:
    """A primary-key column is marked '[primary key]'; a unique column
    '[unique]'; an undeclared column carries neither marking."""
    text = _render(tmp_path, overlay=None, anchor=None)

    patients_section = text[text.index("### patients") : text.index("### visits")]
    assert "`id` (BIGINT) [primary key]" in patients_section
    assert "`mrn` (VARCHAR) [unique]" in patients_section

    visits_section = text[text.index("### visits") :]
    assert (
        "`visit_id` (BIGINT)\n" in visits_section
        or visits_section.rstrip().endswith("`visit_id` (BIGINT)")
    )


def test_row_count_rendered_on_full_export(tmp_path: Path) -> None:
    """A full export's non-null row_count renders a 'Row count:' line."""
    text = _render(tmp_path, overlay=None, anchor=None, row_count=42)
    assert "Row count: 42" in text


def test_row_count_absent_on_windowed_export(tmp_path: Path) -> None:
    """A windowed export's null row_count renders no 'Row count:' line."""
    text = _render(tmp_path, overlay=None, anchor=None, row_count=None)
    assert "Row count:" not in text


def test_anchor_present_renders_start_instant_and_timezone(tmp_path: Path) -> None:
    """A resolved anchor renders its start instant and timezone."""
    text = _render(tmp_path, overlay=None, anchor=_ANCHOR)
    assert "Start instant: 2024-01-01T00:00:00+00:00" in text
    assert "Timezone: UTC" in text


def test_anchor_absent_renders_no_anchor_notice(tmp_path: Path) -> None:
    """No resolved anchor renders the 'no wallclock anchor' notice."""
    text = _render(tmp_path, overlay=None, anchor=None)
    assert "No wallclock anchor was resolved" in text


def test_overview_absent_when_overlay_has_none(tmp_path: Path) -> None:
    """An overlay with no overview renders no '## Overview' section."""
    overlay = ReadmeOverlay(overview=None, table_notes={})
    text = _render(tmp_path, overlay=overlay, anchor=None)
    assert "## Overview" not in text


def test_overview_absent_when_overlay_is_none(tmp_path: Path) -> None:
    """No overlay at all renders no '## Overview' section."""
    text = _render(tmp_path, overlay=None, anchor=None)
    assert "## Overview" not in text


@pytest.mark.parametrize("documented", [True, False], ids=["scenario_name", "no_name"])
def test_first_line_is_the_configs_title(tmp_path: Path, documented: bool) -> None:
    """The config's title is the README's first line, whether or not the emit
    declares a scenario_name; the marker follows."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_documented_emit(emit_dir, documented=documented)
    with open_emit(emit_dir) as emit:
        text = render_readme(
            config=titled_config("base"),
            emit=emit,
            report=_two_table_report(row_count=1),
            overlay=None,
            anchor=None,
            manifest_filename="base-manifest.json",
        )
    assert text.startswith("# Test export\n\nGenerated by fabulexa-forge;")
    assert SCENARIO_NAME not in text


# ---------------------------------------------------------------------------
# Data dictionary -- table section order + column/gloss resolution
# ---------------------------------------------------------------------------


def _render_documented(
    tmp_path: Path,
    *,
    overlay: ReadmeOverlay | None,
    row_count: int | None = 1,
    emit_subdir: str = "emit",
) -> str:
    """Render the documented fixture's single `actor_state` table section."""
    emit_dir = tmp_path / emit_subdir
    emit_dir.mkdir()
    write_documented_emit(emit_dir)
    with open_emit(emit_dir) as emit:
        return render_readme(
            config=titled_config("source"),
            emit=emit,
            report=ExportReport(
                tables=(documented_actor_table_report(row_count=row_count),)
            ),
            overlay=overlay,
            anchor=None,
            manifest_filename="source-manifest.json",
        )


def _column_line(text: str, name: str) -> str:
    """The single column-inventory line for `name` (`` - `<name>` ... ``)."""
    for line in text.splitlines():
        if line.startswith(f"- `{name}`"):
            return line
    raise AssertionError(f"no column inventory line for {name!r} in:\n{text}")


def test_table_section_order_overlay_note_then_description_then_columns_then_glosses_then_row_count(
    tmp_path: Path,
) -> None:
    """One table section orders: overlay note -> table description -> column
    inventory -> declared-value gloss lists -> row count."""
    overlay = ReadmeOverlay(overview=None, table_notes={"actor_state": "A note."})
    text = _render_documented(tmp_path, overlay=overlay)
    section = text[text.index("### actor_state") :]

    note_index = section.index("A note.")
    description_index = section.index("Hospital staff members.")
    columns_index = section.index("Columns:")
    glosses_index = section.index("Declared values:")
    row_count_index = section.index("Row count: 1")

    assert (
        note_index < description_index < columns_index < glosses_index < row_count_index
    )


def test_documented_column_line_shapes(tmp_path: Path) -> None:
    """Column inventory: description-only, description+unit, and
    undocumented (name/type only, no placeholder prose) column shapes."""
    text = _render_documented(tmp_path, overlay=None)

    assert (
        _column_line(text, "full_name")
        == "- `full_name` (VARCHAR): Staff member's full legal name."
    )
    assert (
        _column_line(text, "shift_minutes")
        == "- `shift_minutes` (DECIMAL(10,2)): Length of the current shift. [minutes]"
    )
    assert _column_line(text, "team_id") == "- `team_id` (VARCHAR)"


def test_structural_column_renders_contract_string_with_unit(tmp_path: Path) -> None:
    """A carried structural column renders the pinned contract string, unit
    kept where the rendering still counts as raw nanoseconds (an integer
    type)."""
    text = _render_documented(tmp_path, overlay=None)
    assert _column_line(text, "created_sim_time") == (
        "- `created_sim_time` (BIGINT): Simulation time the record was "
        "created. Set once; never changed by later writes or deactivation. "
        "[ns]"
    )


def test_temporal_rendering_drops_ns_unit_keeps_description(tmp_path: Path) -> None:
    """The same structural source rendered as a TIMESTAMPTZ (a temporal/
    instant rendering) drops the 'ns' unit but keeps the description."""
    text = _render_documented(tmp_path, overlay=None)
    assert _column_line(text, "created_at") == (
        "- `created_at` (TIMESTAMPTZ): Simulation time the record was "
        "created. Set once; never changed by later writes or deactivation."
    )


def test_non_ns_unit_kept_under_a_decimal_rendering(tmp_path: Path) -> None:
    """A non-'ns' unit (minutes) rides its rendering unchanged -- a decimal
    output type keeps both description and unit."""
    text = _render_documented(tmp_path, overlay=None)
    assert "[minutes]" in _column_line(text, "shift_minutes")


def test_closed_domain_column_renders_declared_value_glosses(tmp_path: Path) -> None:
    """A closed-domain column renders its declared values with glosses."""
    text = _render_documented(tmp_path, overlay=None)
    glosses = text[text.index("Declared values:") :]
    status_block = glosses[glosses.index("- `status`:") :]
    assert "- `A`: Active and on duty." in status_block
    assert "- `I`: Inactive; off duty." in status_block


def test_kind_name_as_value_column_glosses_present_and_absent(
    tmp_path: Path,
) -> None:
    """A kind-name-as-value column glosses each label from its source kind's
    table description; a label without prose (an undocumented kind) renders
    bare."""
    text = _render_documented(tmp_path, overlay=None)
    glosses = text[text.index("Declared values:") :]
    kind_block = glosses[glosses.index("- `kind`:") :]
    assert "- `Actor`: Hospital staff members." in kind_block
    assert "- `Team`\n" in kind_block or kind_block.rstrip().endswith("- `Team`")
    assert "- `Team`:" not in kind_block


def test_kind_value_gloss_author_description_wins(tmp_path: Path) -> None:
    """A label whose entry carries an author description glosses with it, in
    place of its source kind's table description; a label without one keeps
    the emit's gloss rule (here: bare)."""
    report = replace(
        event_log_table_report(),
        kind_values={
            "item_type": (
                KindValueEntry(
                    label="Actor", source_kind="actor", author_description="A staffer."
                ),
                KindValueEntry(
                    label="Team", source_kind="team", author_description=None
                ),
            )
        },
    )
    text = _render_report(tmp_path, report)

    block = text[text.index("- `item_type`:") :]
    assert "- `Actor`: A staffer." in block
    assert ACTOR_TABLE_DESCRIPTION not in block
    assert "- `Team`:" not in block


def _render_report(tmp_path: Path, report: TableReport) -> str:
    """Render one arbitrary table report against the documented fixture emit."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_documented_emit(emit_dir)
    with open_emit(emit_dir) as emit:
        return render_readme(
            config=titled_config("source"),
            emit=emit,
            report=ExportReport(tables=(report,)),
            overlay=None,
            anchor=None,
            manifest_filename="source-manifest.json",
        )


def test_history_interval_end_column_gets_end_of_validity_description(
    tmp_path: Path,
) -> None:
    """The [start, end) pair carried from history's sim_time /
    lead_sim_time documents each bound in its own words: the start keeps
    the contract's took-effect string, the end gets the forge-authored
    stopped-holding description -- never the start's prose duplicated."""
    text = _render_report(tmp_path, history_interval_table_report())

    assert _column_line(text, "entered_at") == (
        "- `entered_at` (TIMESTAMP): Simulation time the change took effect; "
        "the value holds until the series' next row."
    )
    assert _column_line(text, "exited_at") == (
        "- `exited_at` (TIMESTAMP): Simulation time the value stopped holding "
        "— the instant the series' next change took effect; NULL while the "
        "value is still current at the slice boundary."
    )


def test_structural_identity_strings_rewritten_for_export(tmp_path: Path) -> None:
    """The four pinned identity strings whose prose points at base-layer
    structure (a records__<kind> join target, the record_index column, the
    membership table-name segment, the sidecar) render with that pointer
    clause rewritten out; each string's factual core survives."""
    text = _render_report(tmp_path, structural_identity_table_report())
    section = text[text.index("### actor_identity") :]

    assert _column_line(section, "event_id") == (
        "- `event_id` (VARCHAR): Opaque identifier of the record within its "
        "branch and kind. Not ordered by creation."
    )
    assert _column_line(section, "public_id") == (
        "- `public_id` (VARCHAR): Presentation surrogate identity minted for this kind."
    )
    assert _column_line(section, "owner_id") == (
        "- `owner_id` (VARCHAR): Id of the record that owns the collection."
    )
    assert _column_line(section, "changed_id") == (
        "- `changed_id` (VARCHAR): Id of the record whose property changed. Opaque."
    )
    assert "record_index" not in section
    assert "records__" not in section
    assert "segment" not in section
    assert "sidecar" not in section


def _engine_queue_waiters_junction_report() -> TableReport:
    """A dimensional junction over `membership__engine__queue__waiters`: the
    owning queue's id carried from the membership table's `record_id` -- an
    engine-kind owner whose table name splits on `__` more than once."""
    return TableReport(
        name="queue_waiter_bridge",
        columns=(("queue_id", "VARCHAR"),),
        row_count=1,
        keys=None,
        write_mode="create",
        provenance={
            "queue_id": ColumnProvenance(
                "membership__engine__queue__waiters", "record_id"
            ),
        },
        kind_values={},
        author_descriptions={},
        author_table_description=None,
        event_log=False,
        supplement=None,
        calendar=None,
        references={},
        window_bounds={},
        computed_docs={},
    )


def test_membership_record_id_rewrite_applies_to_engine_owned_junction_column(
    tmp_path: Path,
) -> None:
    """A junction column carried from an engine-kind owner's membership
    `record_id` takes the membership-family rewrite: the family is read from
    the sidecar entry's category, so the `engine__queue` owner's multi-`__`
    table name answers exactly as a user-kind owner's does."""
    text = _render_report(tmp_path, _engine_queue_waiters_junction_report())
    section = text[text.index("### queue_waiter_bridge") :]

    assert _column_line(section, "queue_id") == (
        "- `queue_id` (VARCHAR): Id of the record that owns the collection."
    )
    assert "record_kind" not in section


def test_fixed_table_other_than_history_answers_no_structural_family() -> None:
    """A fixed-category sidecar entry not named `history` answers under no
    pinned-block family: only `history` claims the fixed family, so no
    structural rewrite can apply to a column carried from any other fixed
    table."""
    fixed_columns = [{"name": "fork_path", "type": "VARCHAR"}]
    sidecar = Sidecar.from_raw(
        {
            "base_format_version": SUPPORTED_BASE_FORMAT_VERSION,
            "branches": [
                {"fork_path": "trunk", "parent": None, "forked_at": None, "slice_at": 0}
            ],
            "tables": [
                {
                    "name": "history",
                    "category": "fixed",
                    "columns": fixed_columns,
                    "rows": 0,
                },
                {
                    "name": "audit",
                    "category": "fixed",
                    "columns": fixed_columns,
                    "rows": 0,
                },
            ],
            "types": {},
            "lifecycles": {},
            "engine_kinds": {},
        }
    )
    doc = sidecar.documentation()

    assert dictionary_module._structural_family(doc, "history") == "history"
    assert dictionary_module._structural_family(doc, "audit") is None


def test_structural_string_without_rewrite_stays_contract_verbatim(
    tmp_path: Path,
) -> None:
    """A pinned string outside the rewrite set (created_sim_time) still
    renders contract-verbatim -- the rewrite is an enumerated exception, not
    a general paraphrase pass."""
    text = _render_documented(tmp_path, overlay=None)
    assert _column_line(text, "created_sim_time") == (
        "- `created_sim_time` (BIGINT): Simulation time the record was "
        "created. Set once; never changed by later writes or deactivation. "
        "[ns]"
    )


def test_value_mapped_column_declares_post_map_values(tmp_path: Path) -> None:
    """A derived: value_map column's declared values are the post-map
    rendered values (glosses kept); a source option the map omits renders
    NULL and is dropped from the declared domain."""
    text = _render_report(tmp_path, value_mapped_table_report())
    glosses = text[text.index("Declared values:") :]
    status_block = glosses[glosses.index("- `status`:") :]

    assert "- `active`: Active and on duty." in status_block
    assert "`A`" not in status_block
    assert "Inactive" not in status_block


def test_two_renders_are_byte_identical(tmp_path: Path) -> None:
    """Two renders of the same documented inputs are byte-identical."""
    overlay = ReadmeOverlay(
        overview="Overlay prose.", table_notes={"actor_state": "A note."}
    )
    first = _render_documented(tmp_path, overlay=overlay, emit_subdir="emit1")
    second = _render_documented(tmp_path, overlay=overlay, emit_subdir="emit2")
    assert first == second


# ---------------------------------------------------------------------------
# Data dictionary -- author table description + forge-pinned event log
# ---------------------------------------------------------------------------


def test_author_table_description_overrides_sidecar_forward(tmp_path: Path) -> None:
    """A declared table's author override renders in the description slot;
    the forwarded sidecar description is not consulted."""
    report = documented_actor_table_report(
        author_table_description="Custom table prose."
    )
    text = _render_report(tmp_path, report)
    section = text[text.index("### actor_state") : text.index("Columns:")]
    assert "Custom table prose." in section
    assert ACTOR_TABLE_DESCRIPTION not in section


def test_overlay_note_and_author_description_both_render(tmp_path: Path) -> None:
    """The overlay `table:` note renders first, then the resolved author
    description -- both, never either-or."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_documented_emit(emit_dir)
    report = documented_actor_table_report(
        author_table_description="Custom table prose."
    )
    overlay = ReadmeOverlay(overview=None, table_notes={"actor_state": "A note."})
    with open_emit(emit_dir) as emit:
        text = render_readme(
            config=titled_config("source"),
            emit=emit,
            report=ExportReport(tables=(report,)),
            overlay=overlay,
            anchor=None,
            manifest_filename="source-manifest.json",
        )
    section = text[text.index("### actor_state") :]
    note_index = section.index("A note.")
    description_index = section.index("Custom table prose.")
    assert note_index < description_index


def test_event_log_section_renders_pinned_table_and_column_descriptions(
    tmp_path: Path,
) -> None:
    """A marked event-log report renders the pinned table description and
    all six pinned column lines; item_type's gloss list renders beneath its
    pinned description."""
    text = _render_report(tmp_path, event_log_table_report())
    section = text[text.index("### audit_log") :]
    assert EVENT_LOG_TABLE_DESCRIPTION in section

    assert _column_line(section, "id") == (
        "- `id` (BIGINT): Sequence number of this log row: dense, ascending"
        " in event order, starting at 1."
    )
    assert _column_line(section, "item_type") == (
        f"- `item_type` (VARCHAR): {EVENT_LOG_ITEM_TYPE_DESCRIPTION}"
    )
    assert _column_line(section, "item_id") == (
        "- `item_id` (VARCHAR): Identifier of the changed item, scoped by"
        " item_type: one item keeps one identifier across its rows."
    )
    assert _column_line(section, "event") == (
        "- `event` (VARCHAR): What happened to the item: 'create', 'update',"
        " or 'destroy'. A record's deactivation is an 'update' writing the"
        " soft-delete pair (active, deactivated_at); 'destroy' marks a"
        " membership leaving its collection."
    )
    assert _column_line(section, "occurred_at") == (
        "- `occurred_at` (TIMESTAMPTZ): When the change took effect. Changes"
        " are logged in order, so this never decreases as id ascends."
    )
    assert _column_line(section, "changes") == (
        "- `changes` (JSON): JSON object of the fields this change touched,"
        " each mapped to an [old, new] value pair — old is null on a"
        " creation, new is null on a membership leave."
    )

    glosses = section[section.index("Declared values:") :]
    item_type_block = glosses[glosses.index("- `item_type`:") :]
    assert "- `Actor`: Hospital staff members." in item_type_block
    assert "- `Team`\n" in item_type_block or item_type_block.rstrip().endswith(
        "- `Team`"
    )


def test_event_log_pinned_prose_renders_against_undocumented_emit(
    tmp_path: Path,
) -> None:
    """The pinned event-log prose renders even against a bare, undocumented
    sidecar -- it depends on nothing inherited."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_documented_emit(emit_dir, documented=False)
    with open_emit(emit_dir) as emit:
        text = render_readme(
            config=titled_config("source"),
            emit=emit,
            report=ExportReport(tables=(event_log_table_report(),)),
            overlay=None,
            anchor=None,
            manifest_filename="source-manifest.json",
        )
    section = text[text.index("### audit_log") :]
    assert EVENT_LOG_TABLE_DESCRIPTION in section
    assert _column_line(section, "id") == (
        "- `id` (BIGINT): Sequence number of this log row: dense, ascending"
        " in event order, starting at 1."
    )


def test_event_log_marker_wins_over_single_source_provenance_forward(
    tmp_path: Path,
) -> None:
    """A marked report never sees the sidecar forward, even when its carried
    columns happen to agree on a single source table."""
    report = TableReport(
        name="audit_log",
        columns=(("item_id", "VARCHAR"),),
        row_count=1,
        keys=None,
        write_mode="create",
        provenance={"item_id": ColumnProvenance("records__actor", "record_id")},
        kind_values={},
        author_descriptions={},
        author_table_description=None,
        event_log=True,
        supplement=None,
        calendar=None,
        references={},
        window_bounds={},
        computed_docs={},
    )
    text = _render_report(tmp_path, report)
    section = text[text.index("### audit_log") :]
    assert EVENT_LOG_TABLE_DESCRIPTION in section
    assert ACTOR_TABLE_DESCRIPTION not in section


def test_column_outside_pinned_set_resolves_normally_on_marked_report(
    tmp_path: Path,
) -> None:
    """On a marked report, a column named outside the pinned six resolves
    through the ordinary carried-column rule, not the pinned set."""
    report = TableReport(
        name="audit_log",
        columns=(("id", "BIGINT"), ("extra", "VARCHAR")),
        row_count=1,
        keys=None,
        write_mode="create",
        provenance={"extra": ColumnProvenance("records__actor", "prop__full_name")},
        kind_values={},
        author_descriptions={},
        author_table_description=None,
        event_log=True,
        supplement=None,
        calendar=None,
        references={},
        window_bounds={},
        computed_docs={},
    )
    text = _render_report(tmp_path, report)
    section = text[text.index("### audit_log") :]
    assert (
        _column_line(section, "extra")
        == "- `extra` (VARCHAR): Staff member's full legal name."
    )


def test_unmarked_report_never_consults_pinned_event_log_set(tmp_path: Path) -> None:
    """An unmarked report's `id`-named column resolves through the ordinary
    carried-column rule, not the pinned event-log set."""
    report = TableReport(
        name="actor_ids",
        columns=(("id", "VARCHAR"),),
        row_count=1,
        keys=None,
        write_mode="create",
        provenance={"id": ColumnProvenance("records__actor", "prop__full_name")},
        kind_values={},
        author_descriptions={},
        author_table_description=None,
        event_log=False,
        supplement=None,
        calendar=None,
        references={},
        window_bounds={},
        computed_docs={},
    )
    text = _render_report(tmp_path, report)
    assert (
        _column_line(text, "id") == "- `id` (VARCHAR): Staff member's full legal name."
    )


# ---------------------------------------------------------------------------
# Data dictionary -- author_descriptions override resolution
# ---------------------------------------------------------------------------


def test_override_on_carried_column_renders_author_prose_unit_still_inherited(
    tmp_path: Path,
) -> None:
    """An override on a carried column renders the author's prose while the
    source unit still inherits under today's unit rules."""
    report = documented_actor_table_report(
        author_descriptions={"shift_minutes": "Custom shift length."}
    )
    text = _render_report(tmp_path, report)
    assert (
        _column_line(text, "shift_minutes")
        == "- `shift_minutes` (DECIMAL(10,2)): Custom shift length. [minutes]"
    )


def test_override_plus_temporal_rendering_still_drops_ns_unit(
    tmp_path: Path,
) -> None:
    """An override on a column whose rendering left the raw-ns form behind
    still drops the unit -- the ns-unit stop is unaffected by the override."""
    report = documented_actor_table_report(
        author_descriptions={"created_at": "Custom creation label."}
    )
    text = _render_report(tmp_path, report)
    assert (
        _column_line(text, "created_at")
        == "- `created_at` (TIMESTAMPTZ): Custom creation label."
    )


def test_override_on_structural_column_wins_over_contract_rewrite(
    tmp_path: Path,
) -> None:
    """An override on a projected structural column wins outright -- the
    contract string and its export rewrite are never consulted."""
    report = structural_identity_table_report(
        author_descriptions={"event_id": "Custom identity note."}
    )
    text = _render_report(tmp_path, report)
    section = text[text.index("### actor_identity") :]
    assert (
        _column_line(section, "event_id")
        == "- `event_id` (VARCHAR): Custom identity note."
    )


def test_override_on_computed_column_with_no_provenance_renders_description_only(
    tmp_path: Path,
) -> None:
    """An override on a column with no carried provenance gives a
    description-only doc where today's resolution returns none."""
    report = TableReport(
        name="computed_facts",
        columns=(("computed_flag", "BOOLEAN"),),
        row_count=1,
        keys=None,
        write_mode="create",
        provenance={},
        kind_values={},
        author_descriptions={"computed_flag": "A derived flag."},
        author_table_description=None,
        event_log=False,
        supplement=None,
        calendar=None,
        references={},
        window_bounds={},
        computed_docs={},
    )
    text = _render_report(tmp_path, report)
    assert (
        _column_line(text, "computed_flag")
        == "- `computed_flag` (BOOLEAN): A derived flag."
    )


def test_override_on_history_interval_end_column_replaces_forge_authored_constant(
    tmp_path: Path,
) -> None:
    """An override on the history-interval end column replaces the
    forge-authored end-of-validity constant; the start column is unaffected."""
    report = history_interval_table_report(
        author_descriptions={"exited_at": "Custom exit description."}
    )
    text = _render_report(tmp_path, report)
    assert (
        _column_line(text, "exited_at")
        == "- `exited_at` (TIMESTAMP): Custom exit description."
    )
    assert _column_line(text, "entered_at") == (
        "- `entered_at` (TIMESTAMP): Simulation time the change took effect; "
        "the value holds until the series' next row."
    )


def test_override_on_value_mapped_column_renders_author_prose_enum_untouched(
    tmp_path: Path,
) -> None:
    """An override on a derived: value_map column renders the author's prose;
    the declared enum options stay the post-map list."""
    report = value_mapped_table_report(
        author_descriptions={"status": "Custom status label."}
    )
    text = _render_report(tmp_path, report)
    assert _column_line(text, "status") == "- `status` (VARCHAR): Custom status label."
    glosses = text[text.index("Declared values:") :]
    assert "- `active`: Active and on duty." in glosses


def test_override_present_while_source_carries_no_sidecar_documentation(
    tmp_path: Path,
) -> None:
    """An override still renders even when its carried column's source
    carries no sidecar documentation of its own."""
    report = documented_actor_table_report(
        author_descriptions={"team_id": "Foreign key to team."}
    )
    text = _render_report(tmp_path, report)
    assert (
        _column_line(text, "team_id") == "- `team_id` (VARCHAR): Foreign key to team."
    )


# ---------------------------------------------------------------------------
# _load_mode_template resolution paths
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "exc_type",
    [
        pytest.param(FileNotFoundError, id="file-not-found"),
        pytest.param(TypeError, id="type-error"),
    ],
)
def test_load_mode_template_falls_back_when_package_data_unreadable(
    monkeypatch: pytest.MonkeyPatch, exc_type: type[Exception]
) -> None:
    """When importlib.resources fails, the __file__-relative fallback resolves.

    Both documented failure modes of the package-data read (FileNotFoundError
    and TypeError) route to the fallback, which finds the in-tree templates/
    copy in this editable checkout.
    """
    monkeypatch.setattr(
        "importlib.resources.files", lambda package: _UnreadableRef(exc_type)
    )
    text = readme_module._load_mode_template("base")
    assert "State-at-horizon" in text


def test_load_mode_template_both_paths_fail_raises_file_not_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When package data AND the fallback path fail, FileNotFoundError surfaces.

    This is the explicit packaging-defect signal: never swallowed, never
    reported as an export failure.
    """
    monkeypatch.setattr(
        "importlib.resources.files",
        lambda package: _UnreadableRef(FileNotFoundError),
    )
    monkeypatch.setattr(readme_module, "Path", _NowherePath)
    with pytest.raises(FileNotFoundError, match="packaging defect"):
        readme_module._load_mode_template("base")


# ---------------------------------------------------------------------------
# Per-mode template smoke assertions
# ---------------------------------------------------------------------------


def _render_template_only(tmp_path: Path, mode: str) -> str:
    """Render `mode`'s README over the minimal emit with no tables reported."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_minimal_emit(emit_dir)
    with open_emit(emit_dir) as emit:
        return render_readme(
            config=titled_config(mode),
            emit=emit,
            report=ExportReport(tables=()),
            overlay=None,
            anchor=None,
            manifest_filename=f"{mode}-manifest.json",
        )


@pytest.mark.parametrize(
    ("mode", "expected_terms"),
    [
        ("dimensional", ("star-schema", "SCD-2")),
        ("source", ("Junction tables", "changes")),
        ("base", ("State-at-horizon", "Record-index")),
    ],
)
def test_each_template_mentions_its_mode_semantics(
    tmp_path: Path, mode: str, expected_terms: tuple[str, str]
) -> None:
    """Each mode's rendered README mentions its shape's defining semantics."""
    text = _render_template_only(tmp_path, mode)

    for term in expected_terms:
        assert term in text


def test_dimensional_template_says_a_type2_key_names_the_entity(
    tmp_path: Path,
) -> None:
    """The dimensional README says a key into an SCD-2 dimension names the
    entity, what a join on it alone returns, and the two conditions that pick
    one version; it calls no key a surrogate.

    Mutant: the text that had the key resolved as of the fact's timestamp."""
    text = " ".join(_render_template_only(tmp_path, "dimensional").split())

    assert (
        "A foreign key into an SCD-2 dimension names the entity, not one of its"
        " versions" in text
    )
    assert "A join on the key alone returns one row per version." in text
    assert (
        "`valid_to IS NULL` for the entity's current attributes, or the"
        " validity-interval join above for its attributes as of the fact." in text
    )
    assert "surrogate key" not in text


def test_dimensional_template_reads_currently_as_of_the_interval(
    tmp_path: Path,
) -> None:
    """The dimensional README says a fact over memberships holds ended
    intervals, and how to read "currently" in a forwarded description."""
    text = " ".join(_render_template_only(tmp_path, "dimensional").split())

    assert (
        "**Facts over holds, waits and other memberships** carry one row per"
        " interval, ended ones included." in text
    )
    assert "read it as of that row's own interval" in text
