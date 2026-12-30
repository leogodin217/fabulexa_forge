"""Companion manifest builder: the deterministic `<prefix>-manifest.json` document.

Assembles the manifest's field set
(`docs/architecture/companion-artifacts.md` § The manifest) from the emit,
config, resolved anchor, and one invocation's
`ExportReport`, and owns the pinned byte serialization every companion write
renders through. Format version 2 adds the machine-readable documentation
mirror -- top-level `scenario_description`, per-table `description`,
per-column `description` / `unit` / `enum_options` -- format version 4
adds top-level `scenario_name` beside it, format version 5 adds
`tables[].calendar` and `columns[].references`, and format version 7 adds the
config's `title` at the top level and makes `columns[].references` a list of
places the value may point, the documentation all resolved through
`emit.sidecar.documentation()` via the report's carried provenance
(`companion/dictionary.py`), the same resolution the README renders.
Absent -> JSON `null` (the manifest's stable-field-set posture). Some fields
are present only when used: `scenario_description_origin`
(`"readme_overlay"`) appears when the overlay's `scenario` slot replaced or
withheld the emit's narrative, and `columns[].time` (`"instant"` /
`"duration"`) on a column that holds a marked time's nanoseconds or a moment as
a whole number by election, so a manifest without the slot, or of an emit
without marks, is unchanged. `columns[].since` stands beside it on a column in
epoch time: the moment its `unit` counts from. `tables[].query` stands on a table
made by a query: the query, and the tables it reads.
The version bumps only for an always-present key added, removed, or redefined;
an optional present-when-used key does not bump it (companion-artifacts.md).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from fabulexa_forge import __version__
from fabulexa_forge.anchor import anchor_to_json
from fabulexa_forge.exporters.companion.dictionary import (
    is_epoch_doc,
    resolve_column_doc,
    resolve_column_enum_options,
    resolve_scenario_description,
    resolve_table_description,
)
from fabulexa_forge.reader.emit import compute_sidecar_sha256

if TYPE_CHECKING:
    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import ExportConfig
    from fabulexa_forge.exporters.companion.artifacts import WindowedArtifactState
    from fabulexa_forge.exporters.companion.overlay import ReadmeOverlay
    from fabulexa_forge.exporters.query_spec import (
        ColumnReference,
        ExportReport,
        TableKeys,
        TableReport,
    )
    from fabulexa_forge.exporters.query_tables import QuerySource
    from fabulexa_forge.reader.documentation import Documentation
    from fabulexa_forge.reader.emit import Emit

_MANIFEST_FORMAT_VERSION = 7
"""The manifest's own format version -- mode-definitional, like the event
log's dense first id: every manifest of this design renders it identically."""

_EPOCH_START = "1970-01-01T00:00:00Z"
"""`columns[].since`'s one value: where epoch time counts from."""

_SCENARIO_OVERLAY_ORIGIN = "readme_overlay"
"""`scenario_description_origin`'s one value: the overlay's `scenario` slot,
which the embedded config's `readme_overlay` names."""


@dataclass(frozen=True)
class RuntimeIdentity:
    """The sidecar's wallclock anchor block, as reported by `EmitIdentity`."""

    timezone: str
    start_datetime: str


@dataclass(frozen=True)
class EmitIdentity:
    """The manifest's `emit` block.

    `sidecar_sha256` is base.json's SHA-256 hex digest; `fork_path` /
    `forked_at` / `slice_at` are the emit's sole branch's, `forked_at` None
    on a root branch; `runtime` is the sidecar's wallclock anchor block, or
    None when the emit declares none.
    """

    base_format_version: int
    sidecar_sha256: str
    fork_path: str
    forked_at: int | None
    slice_at: int
    runtime: RuntimeIdentity | None


def build_emit_identity(emit: "Emit") -> EmitIdentity:
    """Compute one emit's identity facts, the manifest's `emit` block.
    `forked_at` is the sole branch's, None on a root branch.

    Args:
        emit: The open emit.

    Returns:
        The emit's identity facts.
    """
    sidecar = emit.sidecar
    branch = sidecar.branches()[0]
    runtime = sidecar.runtime()
    return EmitIdentity(
        base_format_version=sidecar.base_format_version,
        sidecar_sha256=compute_sidecar_sha256(emit),
        fork_path=branch.fork_path,
        forked_at=branch.forked_at,
        slice_at=branch.slice_at,
        runtime=(
            None
            if runtime is None
            else RuntimeIdentity(
                timezone=runtime.timezone, start_datetime=runtime.start_datetime
            )
        ),
    )


def _emit_identity_json(identity: EmitIdentity) -> dict[str, object]:
    """The manifest's `emit` block as a JSON-serializable mapping:
    base_format_version, sidecar_sha256, fork_path, forked_at, slice_at,
    runtime. `forked_at` is always present, JSON null on a root branch."""
    return {
        "base_format_version": identity.base_format_version,
        "sidecar_sha256": identity.sidecar_sha256,
        "fork_path": identity.fork_path,
        "forked_at": identity.forked_at,
        "slice_at": identity.slice_at,
        "runtime": (
            None
            if identity.runtime is None
            else {
                "timezone": identity.runtime.timezone,
                "start_datetime": identity.runtime.start_datetime,
            }
        ),
    }


def _keys_json(
    keys: "TableKeys | None",
) -> tuple[list[str] | None, list[list[str]] | None]:
    """The manifest's `(primary_key, unique)` pair for one table's declared keys.

    Args:
        keys: The table's declared TableKeys, or None when nothing was
            declared or the declaration was CSV-dropped.

    Returns:
        `(None, None)` when `keys` is None; otherwise the primary key and
        unique-constraint column lists, list-of-lists for `unique` since each
        entry may be composite.
    """
    if keys is None:
        return None, None
    return list(keys.primary_key), [list(columns) for columns in keys.unique]


def _reference_json(reference: "ColumnReference") -> dict[str, object]:
    """One `references` entry: target table and column, the rows it speaks
    of (`when`, None for all), and whether a value may have no row there."""
    when = reference.when
    return {
        "table": reference.table,
        "column": reference.column,
        "when": None if when is None else {"column": when.column, "value": when.value},
        "partial": reference.partial,
    }


def _column_json(
    doc: "Documentation", table: "TableReport", name: str, type_text: str
) -> dict[str, object]:
    """One `columns` entry: name, type, its resolved documentation mirror,
    and the places its value may point, None for a column that references
    nothing. `time` stands beside `unit` only on a column that holds the
    nanoseconds of a time the emit marks, or a moment elected as a whole number;
    `since` only on one in epoch time. No other entry has either key."""
    column_doc = resolve_column_doc(doc, table, name, type_text)
    enum_options = [
        {"value": option.value, "description": option.description}
        for option in resolve_column_enum_options(doc, table, name)
    ]
    return {
        "name": name,
        "type": type_text,
        "description": None if column_doc is None else column_doc.description,
        "unit": None if column_doc is None else column_doc.unit,
        **(
            {}
            if column_doc is None or column_doc.time is None
            else {"time": column_doc.time}
        ),
        **(
            {"since": _EPOCH_START}
            if column_doc is not None and is_epoch_doc(column_doc)
            else {}
        ),
        "enum_options": enum_options or None,
        "references": [
            _reference_json(reference) for reference in table.references.get(name, ())
        ]
        or None,
    }


def _supplement_json(table: "TableReport") -> dict[str, object] | None:
    """The `tables[].supplement` value: provenance for a supplement table.

    Args:
        table: The table's report.

    Returns:
        None for a mode table; `{"file": <declared string or None>, "sha256":
        <hex or None>}` for a supplement (file or inline, respectively).
    """
    if table.supplement is None:
        return None
    return {"file": table.supplement.file, "sha256": table.supplement.sha256}


def _calendar_json(table: "TableReport") -> dict[str, str] | None:
    """The `tables[].calendar` value.

    Args:
        table: The table's report.

    Returns:
        None for every table but the generated calendar; `{"from": "<ISO
        date>", "to": "<ISO date>"}` (`date.isoformat()`) for `dim_date`.
    """
    if table.calendar is None:
        return None
    return {
        "from": table.calendar.from_.isoformat(),
        "to": table.calendar.to.isoformat(),
    }


def _query_json(source: "QuerySource") -> dict[str, object]:
    """The `tables[].query` value: the query as written, and the tables of the
    export it reads, an empty list for none."""
    return {"sql": source.sql, "tables": list(source.tables)}


def _table_json(doc: "Documentation", table: "TableReport") -> dict[str, object]:
    """One `tables` entry: name, forwarded description, documented columns,
    declared keys, row count, supplement provenance, generated-calendar
    range. `supplement`, `primary_key`, `unique` are None on `dim_date` by
    construction. Only a query table's entry has the key `query`."""
    primary_key, unique = _keys_json(table.keys)
    return {
        "name": table.name,
        "description": resolve_table_description(doc, table),
        "columns": [
            _column_json(doc, table, name, type_text)
            for name, type_text in table.columns
        ],
        "primary_key": primary_key,
        "unique": unique,
        "row_count": table.row_count,
        "supplement": _supplement_json(table),
        "calendar": _calendar_json(table),
        **({} if table.query is None else {"query": _query_json(table.query)}),
    }


def _incremental_json(
    windowed: "WindowedArtifactState | None",
) -> dict[str, object] | None:
    """The manifest's `incremental` block, or None on a full export."""
    if windowed is None:
        return None
    return {
        "regime": windowed.regime,
        "label": windowed.label,
        "next_window_index": windowed.next_window_index,
    }


def build_manifest_document(
    emit: "Emit",
    config: "ExportConfig",
    fmt: Literal["csv", "duckdb"],
    anchor: "EffectiveAnchor | None",
    report: "ExportReport",
    windowed: "WindowedArtifactState | None",
    overlay: "ReadmeOverlay | None",
) -> dict[str, object]:
    """Assemble the manifest's top-level JSON document.

    The top-level `title` is the config's, always present.
    `columns[].references` is null, or a list of `{"table", "column", "when",
    "partial"}` objects in the report's order, `when` null or
    `{"column", "value"}`.

    Args:
        emit: The open emit (sidecar identity, base.json bytes for hashing).
        config: The validated export config.
        fmt: The resolved output format.
        anchor: The resolved effective anchor, or None.
        report: The invocation's per-table report.
        windowed: Windowed invocation facts, or None for a full export.
        overlay: The parsed overlay, or None -- its `scenario` slot, when
            present, sets `scenario_description` and adds
            `scenario_description_origin`.

    Returns:
        A JSON-serializable mapping of the manifest's field set, ready
        for `render_manifest_bytes`.
    """
    doc = emit.sidecar.documentation()
    scenario_description, authored = resolve_scenario_description(doc, overlay)
    document: dict[str, object] = {
        "manifest_format_version": _MANIFEST_FORMAT_VERSION,
        "title": config.title,
        "mode": config.mode,
        "format": fmt,
        "forge_version": __version__,
        "scenario_description": scenario_description,
        "scenario_name": doc.scenario_name(),
        "emit": _emit_identity_json(build_emit_identity(emit)),
        "anchor": anchor_to_json(anchor),
        "config": config.model_dump(mode="json"),
        "incremental": _incremental_json(windowed),
        "tables": [_table_json(doc, table) for table in report.tables],
    }
    if authored:
        document["scenario_description_origin"] = _SCENARIO_OVERLAY_ORIGIN
    return document


def render_manifest_bytes(document: dict[str, object]) -> bytes:
    """Serialize a manifest document to its pinned byte form.

    UTF-8, `ensure_ascii` off (non-ASCII survives verbatim), two-space
    indent, sorted object keys, list order preserved (tables, columns), one
    trailing newline. Two renders of the same document are byte-identical.

    Args:
        document: A manifest document from `build_manifest_document`.

    Returns:
        The document's pinned UTF-8 byte encoding.
    """
    text = json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False)
    return f"{text}\n".encode("utf-8")
