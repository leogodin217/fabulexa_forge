"""Canonicalisation, id assignment, and byte-deterministic serialization of
the defect manifest.

The assembly side of the corrupter engine's one seam: operations emit
`DefectRecord`s (`manifest.py`); this module sorts them into the canonical
total order, assigns each a deterministic `defect_id`, computes the summary
counts, and writes `defects.json`. See
`docs/architecture/corrupters.md` § Determinism, canonical ordering, and the config
fingerprint / § The occurrence ordinal, `defect_id`, and the `rule` label.
"""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING

from fabulexa_forge.corrupters.manifest import (
    DEFECT_MANIFEST_VERSION,
    ColumnLocator,
    DefectCounts,
    DefectManifest,
    DefectRecord,
    DefectSource,
    Locator,
    ManifestDefect,
    RowLocator,
    RowRef,
    impact_rank,
)
from fabulexa_forge.errors import CorruptError, ExportRuntimeError

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from fabulexa_forge.corrupters.manifest import RowCategory


def _check_known_locator_table(
    table: str, tables: Mapping[str, RowCategory]
) -> RowCategory:
    """KnownLocatorTable: the locator's table is a table of the source sidecar.

    Args:
        table: The locator's table name, verbatim (never parsed).
        tables: The source sidecar's table names, each with its RowRef category.

    Returns:
        The table's RowRef category.

    Raises:
        CorruptError: table is absent from the source sidecar.
    """
    category = tables.get(table)
    if category is None:
        raise CorruptError(
            f"locator table '{table}' is not a table of the source sidecar"
        )
    return category


def _check_rowref_category_matches_table(
    table: str, category: RowCategory, expected: RowCategory
) -> None:
    """RowRefCategoryMatchesTable: RowRef.category equals the table's sidecar
    category.

    Args:
        table: The locator's table name.
        category: The RowRef's declared category.
        expected: The table's RowRef category, from the source sidecar.

    Raises:
        CorruptError: category differs from the table's.
    """
    if category != expected:
        raise CorruptError(
            f"row category '{category}' does not match table '{table}' "
            f"(category '{expected}')"
        )


def _locator_row_ref(location: Locator) -> RowRef | None:
    """Return the locator's RowRef, or None for a column locator (no RowRef)."""
    if isinstance(location, ColumnLocator):
        return None
    return location.row


def _locator_column(location: Locator) -> str:
    """Return the locator's column name, or "" for a row locator (none)."""
    if isinstance(location, RowLocator):
        return ""
    return location.column


def canonical_sort_key(
    record: DefectRecord,
) -> tuple[
    str, int, tuple[tuple[str, str], ...], str, str, str, tuple[tuple[int, int], ...]
]:
    """The canonical total order key for one defect record.

    `(table, locator-kind rank [column < row < cell], RowRef.keys tuple,
    column-or-empty, class, rule, impact)` -- impact compares as its
    normalized sequence in impact order (check codes by number, then the
    sentinels, `contract-only` before `none`; `impact_rank`), so it is a
    stable final discriminator.

    Args:
        record: The defect record (pre-id).

    Returns:
        The sort key tuple.
    """
    location = record.location
    kind_rank = {"column": 0, "row": 1, "cell": 2}[location.kind]
    row_ref = _locator_row_ref(location)
    row_keys = row_ref.keys if row_ref is not None else ()
    return (
        location.table,
        kind_rank,
        row_keys,
        _locator_column(location),
        record.defect_class,
        record.rule,
        tuple(impact_rank(code) for code in record.impact),
    )


def _group_key(
    record: DefectRecord,
) -> tuple[str, int, tuple[tuple[str, str], ...], str, str, str]:
    """The (class, rule, locator) grouping key -- the sort key minus impact,
    the axis occurrence ordinals are assigned over."""
    return canonical_sort_key(record)[:-1]


def derive_defect_id(record: DefectRecord, ordinal: int) -> str:
    """Compute a defect's deterministic, content-derived id.

    A pure function of the record's class, rule, canonically serialized
    locator, and its occurrence ordinal within the (class, rule, locator)
    group. Stable across re-runs and collision-free within one manifest.

    Args:
        record: The defect record (pre-id).
        ordinal: The 0-based occurrence ordinal in canonical order.

    Returns:
        The defect id.
    """
    locator_json = json.dumps(
        record.location.model_dump(mode="json", by_alias=True),
        sort_keys=True,
        separators=(",", ":"),
    )
    payload = "\x1f".join(
        (record.defect_class, record.rule, locator_json, str(ordinal))
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_defect_manifest(
    *,
    source: DefectSource,
    config_fingerprint: str,
    code_version: str,
    records: Sequence[DefectRecord],
    tables: Mapping[str, RowCategory],
) -> DefectManifest:
    """Assemble a deterministic manifest from operation-declared defect records.

    Canonicalizes `records` (total order over table, locator-kind rank,
    RowRef.keys, column, class, rule, impact -- residual ties broken by
    occurrence ordinal), assigns each an occurrence ordinal and a content-
    derived `defect_id`, carries each record's `contract_rules` and
    `orphan_key` (read by neither the order, the id nor the counts), computes
    the summary counts, stamps `defect_manifest_version` from the module
    constant `DEFECT_MANIFEST_VERSION`, and returns the frozen manifest. Pure
    and deterministic: identical inputs yield an identical manifest, with no
    wall-clock or ambient state consulted.

    Args:
        source: Identity of the input base emit (sidecar SHA-256 + version).
        config_fingerprint: SHA-256 of the canonicalized corrupter config.
        code_version: The fabulexa-export package version string.
        records: Every defect declared by every operation in this corrupt
            run, in any order.
        tables: The source sidecar's table names, each with its RowRef
            category (records, membership, or history for the fixed table).
            A locator's table is checked against it, never parsed.

    Returns:
        The canonicalized, id-assigned DefectManifest.

    Raises:
        CorruptError: A driver-level build invariant fails on the assembled
            records -- a locator table absent from `tables`
            (KnownLocatorTable), a RowRef.category that differs from its
            table's (RowRefCategoryMatchesTable), or a defect_id collision
            (UniqueDefectId).
    """
    for record in records:
        table = record.location.table
        table_category = _check_known_locator_table(table, tables)
        row_ref = _locator_row_ref(record.location)
        if row_ref is not None:
            _check_rowref_category_matches_table(
                table, row_ref.category, table_category
            )

    ordered = sorted(records, key=canonical_sort_key)

    ordinal_by_group: dict[
        tuple[str, int, tuple[tuple[str, str], ...], str, str, str], int
    ] = {}
    seen_ids: set[str] = set()
    manifest_defects: list[ManifestDefect] = []
    by_class: dict[str, int] = {}
    by_impact: dict[str, int] = {}

    for record in ordered:
        group = _group_key(record)
        ordinal = ordinal_by_group.get(group, 0)
        ordinal_by_group[group] = ordinal + 1

        defect_id = derive_defect_id(record, ordinal)
        if defect_id in seen_ids:
            raise CorruptError(f"duplicate defect_id {defect_id}")
        seen_ids.add(defect_id)

        manifest_defects.append(
            ManifestDefect.model_validate(
                {
                    "class": record.defect_class,
                    "rule": record.rule,
                    "impact": record.impact,
                    "contract_rules": record.contract_rules,
                    "location": record.location,
                    "orphan_key": record.orphan_key,
                    "defect_id": defect_id,
                }
            )
        )
        by_class[record.defect_class] = by_class.get(record.defect_class, 0) + 1
        for code in record.impact:
            by_impact[code] = by_impact.get(code, 0) + 1

    return DefectManifest(
        defect_manifest_version=DEFECT_MANIFEST_VERSION,
        source=source,
        config_fingerprint=config_fingerprint,
        code_version=code_version,
        counts=DefectCounts(by_class=by_class, by_impact=by_impact),
        defects=tuple(manifest_defects),
    )


def write_defect_manifest(manifest: DefectManifest, out_dir: Path) -> Path:
    """Serialize a manifest to `<out_dir>/defects.json`, byte-deterministically.

    Writes JSON with sorted object keys, fixed separators, and a trailing
    newline, so the same manifest always produces the same bytes. None
    members are omitted: a defect's `contract_rules` and `orphan_key` and an
    orphan key's `presentation_id` are the manifest's only optional members.

    Args:
        manifest: The assembled manifest.
        out_dir: The corrupt run's output directory (holding the corrupted
            run.duckdb + base.json).

    Returns:
        The path to the written defects.json.

    Raises:
        ExportRuntimeError: Writing `<out_dir>/defects.json` fails.
    """
    path = out_dir / "defects.json"
    text = (
        json.dumps(
            manifest.model_dump(mode="json", by_alias=True, exclude_none=True),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        )
        + "\n"
    )
    try:
        path.write_text(text, encoding="utf-8")
    except Exception as exc:
        raise ExportRuntimeError(
            f"failed to write defect manifest {path}: {exc}"
        ) from exc
    return path
