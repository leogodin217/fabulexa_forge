"""Tests for the companion README renderer: its sections and their order, the
overview's one voice, the index, and the descriptions each column's line takes
from the dictionary. What a line says of joins and listed values is
`test_column_line.py`'s; the fixed text is `test_reading_guide.py`'s."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timezone
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

import pytest

from exporters.companion._fixtures import (
    ACTOR_TABLE_DESCRIPTION,
    EVENT_LOG_COLUMN_DESCRIPTIONS,
    EVENT_LOG_TABLE_DESCRIPTION,
    SCENARIO_DESCRIPTION,
    SCENARIO_NAME,
    built_manifest,
    column_lines,
    documented_actor_table_report,
    event_log_table_report,
    plain_table_report,
    rendered_readme,
    value_mapped_table_report,
    write_documented_emit,
    write_minimal_emit,
)
from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION
from fabulexa_forge.anchor import EffectiveAnchor
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.companion import dictionary as dictionary_module
from fabulexa_forge.exporters.companion.artifacts import WindowedArtifactState
from fabulexa_forge.exporters.companion.overlay import ReadmeOverlay
from fabulexa_forge.exporters.query_spec import (
    ColumnProvenance,
    ColumnReference,
    KindValueEntry,
)
from fabulexa_forge.reader.sidecar import Sidecar

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.exporters.query_spec import TableReport

_ANCHOR = EffectiveAnchor(
    start_instant=datetime(2024, 1, 1, tzinfo=timezone.utc), timezone=ZoneInfo("UTC")
)

_PATIENTS = plain_table_report("Patients", (("id", "BIGINT"),), "dimension")
_VISITS = replace(
    plain_table_report("visits", (("visit_id", "BIGINT"),), "fact"), row_count=42
)

_FIRST_WINDOW = WindowedArtifactState(
    regime="calendar", label="w", next_window_index=1, start_ns=0, end_ns=1
)

_LISTS_NOTE = (
    "A list of values under a column is everything the column can hold, and a list"
    " of joins is everything it can point at. Some may not occur."
)

_RAW_TIMES_NOTE = (
    "A time given as a whole number counts nanoseconds from the start of the data."
)


@pytest.fixture(scope="module")
def emit_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The documented emit, whose data ends at 0."""
    path = tmp_path_factory.mktemp("documented")
    write_documented_emit(path)
    return path


@pytest.fixture(scope="module")
def bare_emit_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The same emit with no description anywhere."""
    path = tmp_path_factory.mktemp("undocumented")
    write_documented_emit(path, documented=False)
    return path


# ---------------------------------------------------------------------------
# Sections
# ---------------------------------------------------------------------------


def test_sections_come_in_order(emit_dir: Path) -> None:
    """Title, coverage line, overview, how to read, index, one section per table
    in report order, last line; the emit's own name for itself is nowhere."""
    text = rendered_readme(emit_dir, _PATIENTS, _VISITS, anchor=_ANCHOR)

    assert [line for line in text.splitlines() if line.startswith("#")] == [
        "# Test export",
        "## Overview",
        "## How to read these tables",
        "## Tables",
        "### Patients",
        "### visits",
    ]
    assert text.startswith(
        "# Test export\n\nCovers 2024-01-01 00:00 to 2024-01-01 00:00 (UTC)."
        " 2 tables, listed under [Tables](#tables).\n\n## Overview\n\n"
    )
    assert text.endswith(
        "\n\nThis is synthetic data, made with fabulexa-forge, which wrote this file"
        " with it. `source-manifest.json` holds the same facts for tools, with the"
        " settings that made this dataset.\n"
    )
    assert SCENARIO_NAME not in text


@pytest.mark.parametrize(("slice_at", "end"), [(None, 1000), (400, 400), (2000, 1000)])
def test_coverage_ends_at_the_earlier_of_the_data_and_a_base_slice(
    tmp_path: Path, slice_at: int | None, end: int
) -> None:
    """A base export's `slice_at` ends the period it covers, never later than
    the data does."""
    trunk: dict[str, object] = {
        "fork_path": "trunk",
        "parent": None,
        "slice_at": 1000,
        "replication": "",
    }
    write_minimal_emit(tmp_path, branches=[trunk])
    config = ExportConfig.model_validate(
        {"title": "Test export", "mode": "base", "base": {"slice_at": slice_at}}
    )

    text = rendered_readme(tmp_path, _VISITS, config=config)

    assert text.splitlines()[2] == (
        "Times are whole numbers: nanoseconds from the start of the data, which runs"
        f" to {end}. 1 table, listed under [Tables](#tables)."
    )


@pytest.mark.parametrize(
    ("overlay", "documented", "overview", "scenario_description"),
    [
        pytest.param(
            ReadmeOverlay("Intro.", {}),
            True,
            "Intro.",
            SCENARIO_DESCRIPTION,
            id="overview-alone",
        ),
        pytest.param(
            ReadmeOverlay("Intro.", {}, "A log."),
            True,
            "Intro.",
            "A log.",
            id="overview-beside-scenario",
        ),
        pytest.param(
            ReadmeOverlay(None, {}, "A log."),
            True,
            "A log.",
            "A log.",
            id="scenario-without-overview",
        ),
        pytest.param(
            ReadmeOverlay("", {}, "A log."),
            True,
            "A log.",
            "A log.",
            id="scenario-with-empty-overview",
        ),
        pytest.param(
            ReadmeOverlay(None, {}, ""), True, None, None, id="empty-scenario"
        ),
        pytest.param(
            ReadmeOverlay(None, {}),
            True,
            SCENARIO_DESCRIPTION,
            SCENARIO_DESCRIPTION,
            id="neither-slot",
        ),
        pytest.param(
            None, True, SCENARIO_DESCRIPTION, SCENARIO_DESCRIPTION, id="no-overlay"
        ),
        pytest.param(None, False, None, None, id="nothing-to-say"),
    ],
)
def test_overview_has_one_voice(
    emit_dir: Path,
    bare_emit_dir: Path,
    overlay: ReadmeOverlay | None,
    documented: bool,
    overview: str | None,
    scenario_description: str | None,
) -> None:
    """The overlay's overview stands alone; without one the README says what the
    manifest's `scenario_description` does, and has no section when that is
    null."""
    source = emit_dir if documented else bare_emit_dir

    text = rendered_readme(source, _VISITS, overlay=overlay)
    manifest = built_manifest(source, _VISITS, overlay=overlay)

    before_guide = text.split("\n\n## How to read these tables\n", 1)[0]
    _coverage, heading, body = before_guide.partition("\n\n## Overview\n\n")
    assert (body if heading else None) == overview
    assert manifest["scenario_description"] == scenario_description


def test_index_lists_each_table_with_its_rows(emit_dir: Path) -> None:
    """One row per table, in report order: a link to its heading in lower case,
    its type and, on a full export, its row count."""
    text = rendered_readme(emit_dir, _PATIENTS, _VISITS)

    assert (
        "## Tables\n\n"
        "| Table | Type | Rows |\n"
        "| --- | --- | --- |\n"
        "| [`Patients`](#patients) | Dimension | 1 |\n"
        "| [`visits`](#visits) | Fact | 42 |\n\n"
        "### Patients\n"
    ) in text


def test_index_of_a_window_has_no_rows_column(emit_dir: Path) -> None:
    """A windowed report has no counts, so the index has no column for them."""
    text = rendered_readme(
        emit_dir,
        replace(_PATIENTS, row_count=None),
        replace(_VISITS, row_count=None),
        windowed=_FIRST_WINDOW,
    )

    assert (
        "## Tables\n\n"
        "| Table | Type |\n"
        "| --- | --- |\n"
        "| [`Patients`](#patients) | Dimension |\n"
        "| [`visits`](#visits) | Fact |\n\n"
        "### Patients\n"
    ) in text


def test_table_section_gives_note_description_lines_then_columns(
    emit_dir: Path,
) -> None:
    """A section holds the overlay's note, the description, the shape and
    delivery lines, then the columns; a table with none of the first three goes
    straight to its columns."""
    report = documented_actor_table_report(author_table_description="Custom prose.")
    report = replace(
        report, write_mode="replace", shape=replace(report.shape, selected=True)
    )

    text = rendered_readme(
        emit_dir,
        report,
        _VISITS,
        overlay=ReadmeOverlay(None, {"actor_state": "A note."}),
        windowed=_FIRST_WINDOW,
    )

    assert (
        "\n\n### actor_state\n\n"
        "A note.\n\n"
        "Custom prose.\n\n"
        "This table leaves some records out: it keeps only those that meet a"
        " condition.\n\n"
        "Each folder holds this table whole: use the newest one.\n\n"
        "- `full_name` (VARCHAR): Staff member's full legal name.\n"
    ) in text
    assert ACTOR_TABLE_DESCRIPTION not in text.split("- `full_name`")[0]
    assert (
        "\n\n### visits\n\n"
        "Each folder holds this table whole: use the newest one.\n\n"
        "- `visit_id` (BIGINT)\n\n"
        "This is synthetic data"
    ) in text


def test_a_table_description_is_a_block_of_its_own(emit_dir: Path) -> None:
    """A description's paragraphs stay apart and the blank space around it goes;
    the manifest keeps it as written."""
    description = "\nOne row per visit.\n\nA visit may be short.\n"
    report = replace(_VISITS, author_table_description=description)

    text = rendered_readme(emit_dir, report)

    assert (
        "\n\n### visits\n\n"
        "One row per visit.\n\n"
        "A visit may be short.\n\n"
        "- `visit_id` (BIGINT)\n"
    ) in text
    assert f'"description": {json.dumps(description)}' in json.dumps(
        built_manifest(emit_dir, report)
    )


@pytest.mark.parametrize(
    ("report", "noted"),
    [
        pytest.param(_VISITS, False, id="neither"),
        pytest.param(
            replace(
                _VISITS,
                references={
                    "visit_id": (ColumnReference("visits", "visit_id", None, False),)
                },
            ),
            False,
            id="one-join",
        ),
        pytest.param(
            replace(
                _VISITS,
                references={
                    "visit_id": (ColumnReference("visits", "visit_id", None, False),)
                    * 2
                },
            ),
            True,
            id="several-joins",
        ),
        pytest.param(value_mapped_table_report(), True, id="declared-values"),
        pytest.param(event_log_table_report(), True, id="type-names"),
    ],
)
def test_lists_are_explained_only_where_the_export_has_one(
    emit_dir: Path, report: TableReport, noted: bool
) -> None:
    """The note on lists follows a column that lists values or several joins."""
    assert (_LISTS_NOTE in rendered_readme(emit_dir, report)) is noted


def test_one_table_is_enough_for_a_note(emit_dir: Path) -> None:
    """A note is given when one table of several calls for it: here one lists
    values, one holds a whole-number time, and one does neither."""
    timed = replace(
        plain_table_report("starts", (("began", "BIGINT"),), "fact"),
        provenance={"began": ColumnProvenance("records__actor", "created_sim_time")},
    )

    text = rendered_readme(emit_dir, _VISITS, value_mapped_table_report(), timed)

    assert _LISTS_NOTE in text
    assert _RAW_TIMES_NOTE in text


def test_two_renders_are_byte_identical(emit_dir: Path) -> None:
    """The same inputs give the same bytes."""
    overlay = ReadmeOverlay("Overlay prose.", {"actor_state": "A note."})
    first, second = (
        rendered_readme(emit_dir, documented_actor_table_report(), overlay=overlay)
        for _render in range(2)
    )
    assert first == second


# ---------------------------------------------------------------------------
# Descriptions and units on a column's line
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("column", "line"),
    [
        ("full_name", "- `full_name` (VARCHAR): Staff member's full legal name."),
        (
            "shift_minutes",
            "- `shift_minutes` (DECIMAL(10,2)): Length of the current shift. [minutes]",
        ),
        ("team_id", "- `team_id` (VARCHAR)"),
        (
            "created_sim_time",
            "- `created_sim_time` (BIGINT): When the record began. It never changes."
            " [ns]",
        ),
        (
            "created_at",
            "- `created_at` (TIMESTAMPTZ): When the record began. It never changes.",
        ),
    ],
)
def test_column_line_gives_its_description_and_unit(
    emit_dir: Path, column: str, line: str
) -> None:
    """A description, its unit when it has one, and nothing at all for a column
    without either; a nanosecond unit goes once the value is a timestamp."""
    text = rendered_readme(emit_dir, documented_actor_table_report())

    assert column_lines(text, "actor_state", column) == [line]


@pytest.mark.parametrize(
    ("column", "line"),
    [
        ("shift_minutes", "- `shift_minutes` (DECIMAL(10,2)): Custom. [minutes]"),
        ("created_at", "- `created_at` (TIMESTAMPTZ): Custom."),
        ("team_id", "- `team_id` (VARCHAR): Custom."),
    ],
)
def test_author_description_replaces_the_text_and_keeps_the_unit(
    emit_dir: Path, column: str, line: str
) -> None:
    """The author's text takes the description's place on a described and on an
    undescribed column; the unit follows its own rule."""
    report = documented_actor_table_report(author_descriptions={column: "Custom."})

    text = rendered_readme(emit_dir, report)

    assert column_lines(text, "actor_state", column) == [line]


def test_author_description_on_a_column_with_no_source(emit_dir: Path) -> None:
    """A computed column takes the author's text, without a unit."""
    report = replace(
        plain_table_report("facts", (("flag", "BOOLEAN"),), "fact"),
        author_descriptions={"flag": "A derived flag."},
    )

    text = rendered_readme(emit_dir, report)

    assert column_lines(text, "facts", "flag") == [
        "- `flag` (BOOLEAN): A derived flag."
    ]


def test_value_mapped_column_lists_the_values_it_delivers(emit_dir: Path) -> None:
    """A `value_map` column lists the mapped values with their glosses, and not
    a value the map leaves out; an author's description does not touch them."""
    report = value_mapped_table_report(author_descriptions={"status": "Custom."})

    text = rendered_readme(emit_dir, report)

    assert column_lines(text, "actor_events", "status") == [
        "- `status` (VARCHAR): Custom.",
        "  - `active`: Active and on duty.",
    ]


def test_author_gloss_wins_over_the_type_s_own_description(emit_dir: Path) -> None:
    """A type name with an author's gloss shows it in place of its table's
    description; one without either stands bare."""
    report = replace(
        event_log_table_report(),
        kind_values={
            "item_type": (
                KindValueEntry("Actor", "actor", "A staffer."),
                KindValueEntry("Team", "team", None),
            )
        },
    )

    text = rendered_readme(emit_dir, report)

    assert column_lines(text, "audit_log", "item_type") == [
        "- `item_type` (VARCHAR): What type of thing changed.",
        "  - `Actor`: A staffer.",
        "  - `Team`",
    ]


def test_engine_owned_link_column_reads_as_a_link_s(emit_dir: Path) -> None:
    """A link table's family is read from the sidecar's category, so an owner
    whose name splits on `__` more than once answers as any other does."""
    report = replace(
        plain_table_report("queue_waiters", (("queue_id", "VARCHAR"),), "link"),
        provenance={
            "queue_id": ColumnProvenance(
                "membership__engine__queue__waiters", "record_id"
            )
        },
    )

    text = rendered_readme(emit_dir, report)

    assert column_lines(text, "queue_waiters", "queue_id") == [
        "- `queue_id` (VARCHAR): The record the link belongs to."
    ]


def test_fixed_table_other_than_history_answers_no_structural_family() -> None:
    """A fixed-category sidecar entry not named `history` answers under no
    pinned-block family: only `history` claims the fixed family, so no
    structural description can apply to a column carried from any other fixed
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
                    "name": name,
                    "category": "fixed",
                    "columns": fixed_columns,
                    "rows": 0,
                }
                for name in ("history", "audit")
            ],
            "types": {},
            "lifecycles": {},
            "engine_kinds": {},
        }
    )
    doc = sidecar.documentation()

    assert dictionary_module._structural_family(doc, "history") == "history"
    assert dictionary_module._structural_family(doc, "audit") is None


# ---------------------------------------------------------------------------
# The change log's own words
# ---------------------------------------------------------------------------


def test_change_log_words_need_no_documentation(bare_emit_dir: Path) -> None:
    """An emit that describes nothing leaves the change log's own words whole:
    the table's and each column's, its type names bare."""
    report = event_log_table_report()

    text = rendered_readme(bare_emit_dir, report)

    assert f"\n### audit_log\n\n{EVENT_LOG_TABLE_DESCRIPTION}\n\n- `id` " in text
    for name, type_text in report.columns:
        values = " Values: `Actor`, `Team`." if name == "item_type" else ""
        assert column_lines(text, "audit_log", name) == [
            f"- `{name}` ({type_text}): {EVENT_LOG_COLUMN_DESCRIPTIONS[name]}{values}"
        ]


def test_change_log_words_apply_to_its_own_columns_alone(emit_dir: Path) -> None:
    """A change log never takes its one source table's description, and a column
    outside its six takes its source's; the same names in another table take
    theirs too."""
    from_name = ColumnProvenance("records__actor", "prop__full_name")
    log = replace(
        plain_table_report(
            "audit_log", (("id", "BIGINT"), ("extra", "VARCHAR")), "change_log"
        ),
        provenance={"extra": from_name},
    )
    other = replace(
        plain_table_report("actor_ids", (("id", "VARCHAR"),), "dimension"),
        provenance={"id": from_name},
    )

    text = rendered_readme(emit_dir, log, other)

    assert f"\n### audit_log\n\n{EVENT_LOG_TABLE_DESCRIPTION}\n\n- `id` " in text
    assert column_lines(text, "audit_log", "extra") == [
        "- `extra` (VARCHAR): Staff member's full legal name."
    ]
    assert column_lines(text, "actor_ids", "id") == [
        "- `id` (VARCHAR): Staff member's full legal name."
    ]
