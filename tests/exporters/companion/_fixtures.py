"""Shared emit fixtures for companion writer tests (artifacts / manifest /
readme). `write_minimal_emit` covers the placement/field-set tests, which
read only sidecar identity facts (version, branch, runtime) -- never table
contents -- so an emit declaring no type, only the fixed `history` table,
suffices. `write_documented_emit` + `documented_actor_table_report` cover the
data-dictionary resolution tests, which need a records-category source with
every documentation shape the dictionary module resolves.

Both write through `_support.sidecar_builder.write_emit`, from declarations,
with no rows. Where the base-format contract forces a difference from the
format-13 shapes:

- The minimal emit's bare `clinic_settings` fixed table is gone: `history` is
  the only fixed table a declared emit carries.
- `team` and `actor` are listed-origin dimension types.
- The author-declared `membership__actor__team` collection no longer exists:
  `actor` is a unit-capacity owner type whose
  `membership__actor__capacity__holders` (holder `team`, `elem__claim`) is
  the membership-family source, so `records__actor` carries the capacity
  block before its properties, and its `capacity__queue` names the
  `engine__queue` kind the emit declares.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.emit_rows import member_columns
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    key_space,
    partition_key,
    prop_column,
    reference_columns,
    write_emit,
)
from _support.table_shapes import bare_shape

from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.companion.manifest import build_manifest_document
from fabulexa_forge.exporters.companion.readme import render_readme
from fabulexa_forge.exporters.query_spec import (
    ColumnProvenance,
    ExportReport,
    KindValueEntry,
    TableReport,
)
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path
    from typing import Mapping

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.exporters.companion.artifacts import WindowedArtifactState
    from fabulexa_forge.exporters.companion.overlay import ReadmeOverlay
    from fabulexa_forge.exporters.query_spec import TableForm


_MODE_SECTIONS: dict[str, dict[str, object]] = {
    "dimensional": {
        "dimensional": {
            "tables": [
                {
                    "name": "dim_actor",
                    "role": "dim",
                    "scd": "type1",
                    "source": {"grain": "records", "kind": "actor"},
                    "key": ["actor_id"],
                    "columns": [{"name": "actor_id", "from": "record_id"}],
                }
            ]
        }
    },
    "source": {"source": {"tables": [{"name": "actor_state", "kind": "actor"}]}},
    "base": {},
}
"""Each mode's smallest section that loads; `base` needs none."""


def titled_config(mode: str) -> ExportConfig:
    """A loadable `mode` config titled `Test export`, for tests whose renderer
    reads only its title and mode."""
    return ExportConfig.model_validate(
        {"title": "Test export", "mode": mode, **_MODE_SECTIONS[mode]}
    )


def plain_table_report(
    name: str, columns: tuple[tuple[str, str], ...], form: TableForm
) -> TableReport:
    """One output table's report with nothing to say of its columns: no source,
    key, reference or description. `dataclasses.replace` adds what a test needs.

    Args:
        name: The output table's name.
        columns: (output name, type text) pairs.
        form: The table's form.

    Returns:
        The report, of one row.
    """
    return TableReport(
        name=name,
        columns=columns,
        row_count=1,
        keys=None,
        write_mode="create",
        shape=bare_shape(form),
        upsert_key=None,
        provenance={},
        kind_values={},
        author_descriptions={},
        author_table_description=None,
        supplement=None,
        calendar=None,
        references={},
        window_bounds={},
        computed_docs={},
        counted_instants={},
        counted_changes=(),
    )


def built_manifest(
    emit_dir: "Path", table: TableReport, *, overlay: "ReadmeOverlay | None" = None
) -> dict[str, object]:
    """The manifest of a full, unanchored source export of `table` alone.

    Args:
        emit_dir: The emit directory.
        table: The table's report.
        overlay: The overlay, or None.

    Returns:
        The manifest document.
    """
    with open_emit(emit_dir) as emit:
        return build_manifest_document(
            emit=emit,
            config=titled_config("source"),
            fmt="csv",
            anchor=None,
            report=ExportReport(tables=(table,)),
            windowed=None,
            overlay=overlay,
        )


def rendered_readme(
    emit_dir: "Path",
    *tables: TableReport,
    config: ExportConfig | None = None,
    overlay: "ReadmeOverlay | None" = None,
    anchor: "EffectiveAnchor | None" = None,
    windowed: "WindowedArtifactState | None" = None,
) -> str:
    """The README of a CSV export whose report holds `tables`.

    Args:
        emit_dir: The emit.
        *tables: The reported tables, output order.
        config: The export config; a source one titled `Test export` if None.
        overlay: The parsed overlay, or None.
        anchor: The resolved anchor, or None.
        windowed: The window's facts, or None for a full export.

    Returns:
        The README text.
    """
    with open_emit(emit_dir) as emit:
        return render_readme(
            config=config or titled_config("source"),
            emit=emit,
            fmt="csv",
            report=ExportReport(tables=tables),
            overlay=overlay,
            anchor=anchor,
            windowed=windowed,
            manifest_filename="source-manifest.json",
        )


def column_lines(readme: str, table: str, column: str) -> list[str]:
    """The lines a README gives one column: its own, then those under it."""
    section = readme.split(f"\n### {table}\n", 1)[1].split("\n### ", 1)[0]
    lines = section.splitlines()
    start = next(
        index for index, line in enumerate(lines) if line.startswith(f"- `{column}` (")
    )
    end = start + 1
    while end < len(lines) and lines[end].startswith("  - "):
        end += 1
    return lines[start:end]


def write_minimal_emit(
    dest: "Path",
    *,
    branches: list[dict[str, object]] | None = None,
    extra: dict[str, object] | None = None,
) -> None:
    """Write a minimal emit (no declared type, empty `history`) to `dest`.

    Args:
        dest: The emit directory; base.json and run.duckdb are written inside it.
        branches: Overrides the default single-trunk branch, when given.
        extra: Optional extra top-level sidecar blocks (e.g. `runtime`).
    """
    write_emit(dest, types=(), rows={}, branches=branches, extra=extra)


# ---------------------------------------------------------------------------
# Documented fixture -- one records table per dictionary resolution rule
# ---------------------------------------------------------------------------

SCENARIO_DESCRIPTION = (
    "A hospital shift-handoff simulation, tracking staff duty status across care teams."
)
SCENARIO_NAME = "Hospital Shift Handoff"
ACTOR_TABLE_DESCRIPTION = "Hospital staff members."
FULL_NAME_DESCRIPTION = "Staff member's full legal name."
STATUS_DESCRIPTION = "Current duty status."
SHIFT_MINUTES_DESCRIPTION = "Length of the current shift."

_LISTED = (OriginDecl("listed", "listed"),)

# `team` carries no `description` whether or not the emit is documented, so
# the dictionary's "label without prose" case needs no doc/no-doc variant.
_TEAM = TypeDecl(
    name="team",
    role="dimension",
    origins=_LISTED,
    properties=(
        prop_column(
            "prop__team_name",
            "VARCHAR",
            history_tracked=False,
            temporal_class="constant",
        ),
    ),
)

_QUEUE = EngineKindDecl(
    name="engine__queue",
    role="dimension",
    description="An actor's request queue",
    columns=(),
    element_columns={"waiters": member_columns("subject", ("team",))},
)


def _actor(*, documented: bool) -> TypeDecl:
    """`actor`, name/type/reference shape identical either way -- only the
    description/unit attributes vary with `documented`."""
    return TypeDecl(
        name="actor",
        role="dimension",
        origins=_LISTED,
        properties=(
            prop_column(
                "prop__full_name",
                "VARCHAR",
                history_tracked=False,
                temporal_class="constant",
                description=FULL_NAME_DESCRIPTION if documented else None,
            ),
            prop_column(
                "prop__status",
                "VARCHAR",
                history_tracked=False,
                temporal_class="constant",
                description=STATUS_DESCRIPTION if documented else None,
            ),
            prop_column(
                "prop__shift_minutes",
                "BIGINT",
                history_tracked=False,
                temporal_class="constant",
                description=SHIFT_MINUTES_DESCRIPTION if documented else None,
                unit="minutes" if documented else None,
            ),
            *reference_columns(
                "team_id", "team", history_tracked=False, temporal_class="constant"
            ),
        ),
        capacity="units",
        queue={"discipline": "fifo", "on_full": "queue"},
        presentation_id_type="VARCHAR",
        element_columns={
            "capacity__holders": (
                *member_columns("subject", ("team",)),
                {"name": "elem__claim", "type": "VARCHAR"},
            ),
        },
        description=ACTOR_TABLE_DESCRIPTION if documented else None,
    )


_DOCUMENTED_ENUM_DOMAINS: dict[str, object] = {
    "actor": {
        "status": [
            {"value": "A", "description": "Active and on duty."},
            {"value": "I", "description": "Inactive; off duty."},
        ]
    }
}


def write_documented_emit(dest: "Path", *, documented: bool = True) -> None:
    """Write a records-category emit exercising every dictionary resolution
    rule: a forwarded table description (`records__actor`), an undocumented
    kind (`records__team`, no `description`), a description-only property
    (`prop__full_name`), a description+unit property (`prop__shift_minutes`),
    a closed-domain property (`prop__status`), an undocumented property
    (`prop__team_id`), the fixed `history` table for the
    `sim_time`/`lead_sim_time` structural resolutions, a
    `membership__actor__capacity__holders` table for the membership-family
    pinned strings, and a `presentation_id` column (with its mandatory
    `presentation_keys` entry) for the presentation pinned string.

    Args:
        dest: The emit directory; base.json and run.duckdb are written inside it.
        documented: False strips every description/unit/enum_domains/
            scenario_description/scenario_name value while keeping table/column names,
            types, and references identical -- the inertness fixture pair.
    """
    extra: dict[str, object] = {
        # Structural coherence, not documentation: a records table carrying
        # presentation_id must have a presentation_keys entry, documented
        # or not.
        "presentation_keys": {"actor": {"key": partition_key(key_space("uuid"))}},
    }
    if documented:
        extra["scenario_description"] = SCENARIO_DESCRIPTION
        extra["scenario_name"] = SCENARIO_NAME
        extra["enum_domains"] = _DOCUMENTED_ENUM_DOMAINS
    write_emit(
        dest,
        types=(_TEAM, _actor(documented=documented)),
        engine_kinds=(_QUEUE,),
        rows={},
        extra=extra,
    )


def documented_actor_table_report(
    *,
    table_name: str = "actor_state",
    row_count: int | None = 1,
    author_descriptions: Mapping[str, str] | None = None,
    author_table_description: str | None = None,
) -> TableReport:
    """One `actor_state` output table's report, faithfully carried from
    `write_documented_emit`'s `records__actor` (+ one `records__team` gloss).

    Column coverage, one per dictionary resolution rule:

    - `full_name`: description only.
    - `status`: description + closed-domain `enum_options`.
    - `shift_minutes`: description + non-`ns` unit (kept under any rendering).
    - `team_id`: carried, but undocumented (name/type only).
    - `created_sim_time`: structural `ns` unit, kept (still an integer render).
    - `created_at`: same structural source, `ns` unit dropped (a `TIMESTAMPTZ`
      render left the raw-nanosecond form behind), description kept.
    - `kind`: a kind-name-as-value column glossed by `kind_values` -- one
      label ("Actor") glossed from `records__actor`'s description, one
      ("Team") from `records__team`'s absent description.

    Args:
        table_name: The output table's name.
        row_count: The report's row count (None for a windowed invocation).
        author_descriptions: Per-column author overrides, keyed by output
            column name; empty when omitted.
        author_table_description: The table-level author override, when
            given -- exercises author-first table-description resolution.

    Returns:
        The `TableReport`.
    """
    source = "records__actor"
    return TableReport(
        name=table_name,
        columns=(
            ("full_name", "VARCHAR"),
            ("status", "VARCHAR"),
            ("shift_minutes", "DECIMAL(10,2)"),
            ("team_id", "VARCHAR"),
            ("created_sim_time", "BIGINT"),
            ("created_at", "TIMESTAMPTZ"),
            ("kind", "VARCHAR"),
        ),
        row_count=row_count,
        keys=None,
        write_mode="create",
        shape=bare_shape("current_records"),
        upsert_key=None,
        provenance={
            "full_name": ColumnProvenance(source, "prop__full_name"),
            "status": ColumnProvenance(source, "prop__status"),
            "shift_minutes": ColumnProvenance(source, "prop__shift_minutes"),
            "team_id": ColumnProvenance(source, "prop__team_id"),
            "created_sim_time": ColumnProvenance(source, "created_sim_time"),
            "created_at": ColumnProvenance(source, "created_sim_time"),
        },
        kind_values={
            "kind": (
                KindValueEntry(
                    label="Actor", source_kind="actor", author_description=None
                ),
                KindValueEntry(
                    label="Team", source_kind="team", author_description=None
                ),
            )
        },
        author_descriptions=author_descriptions or {},
        author_table_description=author_table_description,
        supplement=None,
        calendar=None,
        references={},
        window_bounds={},
        computed_docs={},
        counted_instants={},
        counted_changes=(),
    )


#: The event log's forge-pinned prose, mirrored here for test assertions
#: (the resolution module's constants are private to that module).
EVENT_LOG_TABLE_DESCRIPTION = "One row per change, in the order the changes happened."
EVENT_LOG_COLUMN_DESCRIPTIONS = {
    "id": "Numbers the changes from 1, in the order they happened.",
    "item_type": "What type of thing changed.",
    "item_id": (
        "Which one changed; for a link, the record it belongs to. An id is unique"
        " only within its item_type."
    ),
    "event": (
        "`create` when it began or joined, `update` when a value changed,"
        " `destroy` when it left. A record that ends is an `update` of `active`"
        " and `deactivated_at`."
    ),
    "occurred_at": (
        "When the change took effect. It never goes backwards as `id` rises."
    ),
    "changes": (
        "The fields that changed, as JSON: each name with its `[old, new]` values."
    ),
}


def event_log_table_report(
    *,
    table_name: str = "audit_log",
    row_count: int | None = 1,
) -> TableReport:
    """The compiled source event log's report: the six forge-pinned columns,
    of the `change_log` form, with an `item_type` gloss list carried exactly
    as the mode compiles it (design doc § The pinned event-log
    documentation).

    Args:
        table_name: The output table's name.
        row_count: The report's row count (None for a windowed invocation).

    Returns:
        The `TableReport`.
    """
    return TableReport(
        name=table_name,
        columns=(
            ("id", "BIGINT"),
            ("item_type", "VARCHAR"),
            ("item_id", "VARCHAR"),
            ("event", "VARCHAR"),
            ("occurred_at", "TIMESTAMPTZ"),
            ("changes", "JSON"),
        ),
        row_count=row_count,
        keys=None,
        write_mode="create",
        shape=bare_shape("change_log"),
        upsert_key=None,
        provenance={},
        kind_values={
            "item_type": (
                KindValueEntry(
                    label="Actor", source_kind="actor", author_description=None
                ),
                KindValueEntry(
                    label="Team", source_kind="team", author_description=None
                ),
            )
        },
        author_descriptions={},
        author_table_description=None,
        supplement=None,
        calendar=None,
        references={},
        window_bounds={},
        computed_docs={},
        counted_instants={},
        counted_changes=(),
    )


def value_mapped_table_report(
    *,
    table_name: str = "actor_events",
    row_count: int | None = 1,
    author_descriptions: Mapping[str, str] | None = None,
) -> TableReport:
    """One output table whose `status` column is a `derived: value_map`
    carry of `prop__status`: the map renders `A` as `active` and omits `I`
    -- the post-map declared-values resolution's fixture.

    Args:
        table_name: The output table's name.
        row_count: The report's row count (None for a windowed invocation).
        author_descriptions: Per-column author overrides, keyed by output
            column name; empty when omitted.

    Returns:
        The `TableReport`.
    """
    return TableReport(
        name=table_name,
        columns=(("status", "VARCHAR"),),
        row_count=row_count,
        keys=None,
        write_mode="create",
        shape=bare_shape("fact"),
        upsert_key=None,
        provenance={
            "status": ColumnProvenance(
                "records__actor", "prop__status", value_map=(("A", "active"),)
            ),
        },
        kind_values={},
        author_descriptions=author_descriptions or {},
        author_table_description=None,
        supplement=None,
        calendar=None,
        references={},
        window_bounds={},
        computed_docs={},
        counted_instants={},
        counted_changes=(),
    )
