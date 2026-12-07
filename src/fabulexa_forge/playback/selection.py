"""The resolved-selection seam: validate a PlaybackSelection, resolve its sets.

`resolve_selection` is the sole entry point — every later playback surface
("selected" anything) reads through its output, `ResolvedSelection`, an
internal runtime type built once at open. Sidecar-only: no data reads, so
every rule here is a schema question, never a data question.

On a bundle `corrupt` marked, a named property or field the bundle's table
lacks is omitted with a `column-absent-from-corrupted-bundle` notice (the
marked-bundle rule, through `fabulexa_forge.notices.BundleTableSites`); kinds,
membership pairs and identity stay strict.

Layer-direction invariant: imports only the reader, the derivations shared
property and field helpers, the mode-neutral notice channel,
fabulexa_forge.playback.*, and stdlib. Never imports exporters.* or config.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar, TableSpec

from fabulexa_forge.derivations.membership_events import field_resolves
from fabulexa_forge.derivations.properties import has_presentation_id
from fabulexa_forge.derivations.row_state_events import RECORD_IDENTITY_COLUMNS
from fabulexa_forge.notices import OMITTED_FROM_OUTPUT, BundleTableSites
from fabulexa_forge.playback.errors import PlaybackError
from fabulexa_forge.playback.types import (
    MembershipAtomSelection,
    PlaybackSelection,
    RecordAtomSelection,
)
from fabulexa_forge.reader.errors import TableNotFoundError
from fabulexa_forge.reader.slice_only import is_slice_only

#: The seam's own identity surface vocabulary, declared as string literals
#: rather than importing config.KeySurface (the layer-direction invariant) —
#: in contract column order. Also the names PropertiesDisjointFromIdentity
#: refuses as an undeclared property (the doc's rule table).
_TIER1_IDENTITY_DOMAIN: tuple[str, ...] = (
    "record_id",
    "presentation_id",
    *RECORD_IDENTITY_COLUMNS,
)


@dataclass(frozen=True)
class ResolvedRecordSelection:
    """One RecordAtomSelection resolved against the sidecar.

    properties is the effective ordered property tuple (the projection);
    full_properties is the kind's full fold-invocation property set — always
    the full tracked + constant set, independent of what the caller selected.
    full_identity is the fold-invocation identity likewise: every
    RECORD_IDENTITY_COLUMNS member records__<kind> declares, in contract
    order, independent of `identity`.
    """

    kind: str
    properties: tuple[str, ...]
    full_properties: tuple[str, ...]
    full_identity: tuple[str, ...]
    record_ids: frozenset[str] | None
    has_presentation_id: bool
    identity: tuple[str, ...]
    """The published identity surfaces, in contract column order — the
    resolution of the selection's `identity` (None resolving to every
    available surface: 'record_id', 'presentation_id' when the kind mints
    one, and each full_identity member). Governs the event after-image map
    and the record_state table; never the typed PlaybackEvent fields, and
    never the fold invocation."""


@dataclass(frozen=True)
class ResolvedMembershipSelection:
    """One MembershipAtomSelection resolved against the sidecar.

    fields is the effective ordered field tuple (the projection);
    full_fields is the table's full element-schema field set — always the
    full set, independent of what the caller selected.
    """

    owner_kind: str
    property_name: str
    fields: tuple[str, ...]
    full_fields: tuple[str, ...]
    owner_record_ids: frozenset[str] | None


@dataclass(frozen=True)
class ResolvedSelection:
    """A PlaybackSelection resolved against one sidecar at open.

    Carries, per record selection: the effective ordered property tuple (full-set
    None resolved to tracked + constant, sidecar declaration order), the kind's
    full fold-invocation property and identity sets, instance ids,
    presentation-id presence and the published identity; per membership
    selection: the effective ordered field tuple, the table's full
    element-schema field set, and owner instance ids. Built by
    resolve_selection; every later "selected" means these resolved sets.
    """

    records: tuple[ResolvedRecordSelection, ...]
    memberships: tuple[ResolvedMembershipSelection, ...]


def _check_selection_non_empty(selection: PlaybackSelection) -> None:
    """SelectionNonEmpty: records + memberships name at least one selection."""
    if not selection.records and not selection.memberships:
        raise PlaybackError("playback selection is empty")


def _check_atoms_unique(selection: PlaybackSelection) -> None:
    """AtomsUnique: at most one RecordAtomSelection per kind, one
    MembershipAtomSelection per (owner_kind, property_name)."""
    seen_kinds: set[str] = set()
    for record_sel in selection.records:
        if record_sel.kind in seen_kinds:
            raise PlaybackError(f"duplicate selection for {record_sel.kind!r}")
        seen_kinds.add(record_sel.kind)

    seen_memberships: set[tuple[str, str]] = set()
    for membership_sel in selection.memberships:
        identity = (membership_sel.owner_kind, membership_sel.property_name)
        if identity in seen_memberships:
            raise PlaybackError(f"duplicate selection for {identity!r}")
        seen_memberships.add(identity)


def _check_instance_ids_non_empty(ids: frozenset[str] | None, field_name: str) -> None:
    """InstanceSetNonEmpty: record_ids / owner_record_ids is None or non-empty."""
    if ids is not None and not ids:
        raise PlaybackError(f"empty {field_name} — pass None for no restriction")


def _require_record_kind_columns(
    sidecar: "Sidecar", kind: str
) -> "tuple[ColumnSpec, ...]":
    """RecordKindResolvable: records__<kind> must be in the sidecar."""
    try:
        return sidecar.columns(f"records__{kind}")
    except TableNotFoundError as exc:
        raise PlaybackError(f"unknown kind {kind!r}") from exc


def _require_membership_table(
    sidecar: "Sidecar", owner_kind: str, property_name: str
) -> "TableSpec":
    """MembershipResolvable: Sidecar.membership_table locates the pair's
    entry — never a composed name."""
    try:
        return sidecar.membership_table(owner_kind, property_name)
    except TableNotFoundError as exc:
        raise PlaybackError(
            f"no membership table for {owner_kind!r}.{property_name!r}"
        ) from exc


def _full_record_properties(
    sidecar: "Sidecar", cols: "tuple[ColumnSpec, ...]", table_name: str
) -> tuple[str, ...]:
    """The kind's full fold-invocation property set, sidecar declaration order:
    every tracked + constant property."""
    return tuple(
        col.name[len("prop__") :]
        for col in cols
        if col.name.startswith("prop__")
        and sidecar.temporal_class(table_name, col.name) in ("tracked", "constant")
    )


def _resolve_named_properties(
    sidecar: "Sidecar",
    kind: str,
    cols: "tuple[ColumnSpec, ...]",
    table_name: str,
    properties: tuple[str, ...],
    notice_sink: "NoticeSink",
) -> frozenset[str]:
    """PropertiesUnique, PropertiesNotSliceOnly, PropertiesResolvable and
    PropertiesDisjointFromIdentity over a named tuple, with the marked-bundle
    rule.

    Per name, in order: a repeat raises; a declared prop__<name> is selected
    (a slice_only one raises, marked or not); else, on a marked bundle, the
    name is omitted with one notice; else a name in the identity domain
    raises PropertiesDisjointFromIdentity; else the kind has no property.

    Returns:
        The selected names (the declared ones).

    Raises:
        PlaybackError: Any of the four rules fails.
        SidecarStructureError: An absent name on a bundle whose
            forge_corruption member is malformed (passed through).
    """
    declared = frozenset(
        col.name[len("prop__") :] for col in cols if col.name.startswith("prop__")
    )
    sites = BundleTableSites(
        sidecar=sidecar,
        notice_sink=notice_sink,
        owner=f"record atom '{kind}'",
        table=table_name,
        present=declared,
    )
    seen: set[str] = set()
    for name in properties:
        if name in seen:
            raise PlaybackError(f"duplicate property {name!r}")
        seen.add(name)
        if name in declared:
            if is_slice_only(sidecar, kind, f"prop__{name}"):
                raise PlaybackError(
                    f"property {name!r} on kind {kind!r} is slice_only — "
                    "its value at T is unknowable"
                )
            continue
        if sites.drop((name,), "properties", OMITTED_FROM_OUTPUT):
            continue
        if name in _TIER1_IDENTITY_DOMAIN:
            raise PlaybackError(
                f"record atom {kind!r}: {name!r} is an identity surface — "
                "declare it in identity, not properties"
            )
        raise PlaybackError(f"kind {kind!r} has no property {name!r}")
    return frozenset(seen & declared)


def _resolve_record_properties(
    sidecar: "Sidecar",
    kind: str,
    cols: "tuple[ColumnSpec, ...]",
    table_name: str,
    properties: tuple[str, ...] | None,
    notice_sink: "NoticeSink",
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Resolve a RecordAtomSelection.properties axis.

    Returns (effective_properties, full_properties): full_properties is
    always the kind's full fold-invocation set; effective_properties is the
    caller's projection over it (None -> full set; () -> identity only; a
    named tuple -> validated, less the names a marked bundle lacks, and
    reordered to sidecar declaration order).
    """
    full = _full_record_properties(sidecar, cols, table_name)
    if properties is None:
        return full, full
    if not properties:
        return (), full
    named = _resolve_named_properties(
        sidecar, kind, cols, table_name, properties, notice_sink
    )
    effective = tuple(prop for prop in full if prop in named)
    return effective, full


def _full_membership_field_names(cols: "tuple[ColumnSpec, ...]") -> tuple[str, ...]:
    """The membership table's full field set: every bare element-schema field
    name that field_resolves on the table (a reference field only when both
    its member__<f>__kind and member__<f>__id columns are declared), in
    element-schema (sidecar declaration) order, each counted once."""
    col_names = {col.name for col in cols}
    result: list[str] = []
    for col in cols:
        name = col.name
        if name.startswith("member__") and name.endswith(("__kind", "__id")):
            field = name[len("member__") :].rsplit("__", 1)[0]
        elif name.startswith("elem__"):
            field = name[len("elem__") :]
        else:
            continue
        if field not in result and field_resolves(col_names, field):
            result.append(field)
    return tuple(result)


def _resolve_named_fields(
    sidecar: "Sidecar",
    table: "TableSpec",
    owner_kind: str,
    property_name: str,
    full_fields: tuple[str, ...],
    fields: tuple[str, ...],
    notice_sink: "NoticeSink",
) -> frozenset[str]:
    """FieldsUnique and MembershipFieldsResolvable over a named tuple, with
    the marked-bundle rule.

    Per name, in order: a repeat raises; a field in the full set (one that
    field_resolves) is selected; else, on a marked bundle, the name is
    omitted with one notice; else the membership has no such field.

    Returns:
        The selected names (the resolving ones).

    Raises:
        PlaybackError: Either rule fails.
        SidecarStructureError: An absent name on a bundle whose
            forge_corruption member is malformed (passed through).
    """
    present = frozenset(full_fields)
    sites = BundleTableSites(
        sidecar=sidecar,
        notice_sink=notice_sink,
        owner=f"membership atom '{owner_kind}.{property_name}'",
        table=table.name,
        present=present,
    )
    seen: set[str] = set()
    for name in fields:
        if name in seen:
            raise PlaybackError(f"duplicate field {name!r}")
        seen.add(name)
        if name in present or sites.drop((name,), "fields", OMITTED_FROM_OUTPUT):
            continue
        raise PlaybackError(
            f"membership {owner_kind!r}.{property_name!r} has no field {name!r}"
        )
    return frozenset(seen & present)


def _resolve_membership_fields(
    sidecar: "Sidecar",
    table: "TableSpec",
    owner_kind: str,
    property_name: str,
    fields: tuple[str, ...] | None,
    notice_sink: "NoticeSink",
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Resolve a MembershipAtomSelection.fields axis.

    Returns (effective_fields, full_fields): full_fields is always the
    table's full field set (the set the fold is invoked over);
    effective_fields is the caller's projection over it, less the names a
    marked bundle lacks.
    """
    full = _full_membership_field_names(table.columns)
    if fields is None:
        return full, full
    if not fields:
        return (), full
    named = _resolve_named_fields(
        sidecar, table, owner_kind, property_name, full, fields, notice_sink
    )
    effective = tuple(field for field in full if field in named)
    return effective, full


def _declared_record_identity(
    cols: "tuple[ColumnSpec, ...]",
) -> tuple[str, ...]:
    """Every RECORD_IDENTITY_COLUMNS member the records table declares, in
    contract order: the identity tier 1's record folds carry and its copy rank
    reads, and the declared part of the available identity surfaces.

    Args:
        cols: records__<kind> columns in sidecar order.

    Returns:
        The declared identity columns, in contract order.
    """
    declared = {col.name for col in cols}
    return tuple(name for name in RECORD_IDENTITY_COLUMNS if name in declared)


def _check_identity_available(
    kind: str,
    identity: tuple[str, ...],
    kind_has_presentation_id: bool,
    declared_identity: tuple[str, ...],
) -> None:
    """IdentityAvailable (doc § Business Rules): presentation_id only on a
    minting kind; record_index / origin / origin_number only where
    records__<kind> declares them.

    Raises:
        PlaybackError: A named surface is unavailable.
    """
    for surface in identity:
        if surface == "presentation_id" and not kind_has_presentation_id:
            raise PlaybackError(
                f"record atom {kind!r}: the kind mints no presentation_id"
            )
        if surface in RECORD_IDENTITY_COLUMNS and surface not in declared_identity:
            raise PlaybackError(
                f"record atom {kind!r}: records__{kind} declares no {surface!r}"
            )


def _resolve_identity(
    kind: str,
    identity: tuple[str, ...] | None,
    kind_has_presentation_id: bool,
    declared_identity: tuple[str, ...],
) -> tuple[str, ...]:
    """Resolve a RecordAtomSelection.identity axis (design doc § Validation
    Rules).

    A surface is available when the kind's records table declares it:
    record_id always, presentation_id on a minting kind, each
    RECORD_IDENTITY_COLUMNS member in declared_identity. None resolves to every
    available surface. A named tuple is checked for shape (non-empty,
    duplicate-free), domain (_TIER1_IDENTITY_DOMAIN), spine (record_id
    required), and availability; either way the result is in contract column
    order.

    Args:
        kind: The record kind.
        identity: The selection's identity, or None.
        kind_has_presentation_id: The kind mints a presentation_id.
        declared_identity: The RECORD_IDENTITY_COLUMNS members records__<kind>
            declares, in contract order.

    Returns:
        The published identity surfaces, in contract column order.

    Raises:
        PlaybackError: Any of the four checks fails.
    """
    if identity is None:
        return (
            "record_id",
            *(("presentation_id",) if kind_has_presentation_id else ()),
            *declared_identity,
        )
    if not identity or len(set(identity)) != len(identity):
        raise PlaybackError(
            f"record atom {kind!r}: identity must be non-empty and duplicate-free"
        )
    for surface in identity:
        if surface not in _TIER1_IDENTITY_DOMAIN:
            raise PlaybackError(
                f"record atom {kind!r}: {surface!r} is not a tier-1 identity surface"
            )
    if "record_id" not in identity:
        raise PlaybackError(
            f"record atom {kind!r}: identity must contain record_id — "
            "it is the event key"
        )
    _check_identity_available(
        kind, identity, kind_has_presentation_id, declared_identity
    )
    return tuple(surface for surface in _TIER1_IDENTITY_DOMAIN if surface in identity)


def _resolve_record_atom_selection(
    sidecar: "Sidecar", selection: RecordAtomSelection, notice_sink: "NoticeSink"
) -> ResolvedRecordSelection:
    """Apply every record-atom business rule and resolve its effective sets."""
    cols = _require_record_kind_columns(sidecar, selection.kind)
    table_name = f"records__{selection.kind}"
    _check_instance_ids_non_empty(selection.record_ids, "record_ids")
    kind_has_presentation_id = has_presentation_id(sidecar, selection.kind)
    declared_identity = _declared_record_identity(cols)
    identity = _resolve_identity(
        selection.kind,
        selection.identity,
        kind_has_presentation_id,
        declared_identity,
    )
    properties, full_properties = _resolve_record_properties(
        sidecar, selection.kind, cols, table_name, selection.properties, notice_sink
    )
    return ResolvedRecordSelection(
        kind=selection.kind,
        properties=properties,
        full_properties=full_properties,
        full_identity=declared_identity,
        record_ids=selection.record_ids,
        has_presentation_id=kind_has_presentation_id,
        identity=identity,
    )


def _resolve_membership_atom_selection(
    sidecar: "Sidecar", selection: MembershipAtomSelection, notice_sink: "NoticeSink"
) -> ResolvedMembershipSelection:
    """Apply every membership-atom business rule and resolve its effective sets."""
    table = _require_membership_table(
        sidecar, selection.owner_kind, selection.property_name
    )
    _check_instance_ids_non_empty(selection.owner_record_ids, "owner_record_ids")
    fields, full_fields = _resolve_membership_fields(
        sidecar,
        table,
        selection.owner_kind,
        selection.property_name,
        selection.fields,
        notice_sink,
    )
    return ResolvedMembershipSelection(
        owner_kind=selection.owner_kind,
        property_name=selection.property_name,
        fields=fields,
        full_fields=full_fields,
        owner_record_ids=selection.owner_record_ids,
    )


def resolve_selection(
    sidecar: "Sidecar",
    selection: PlaybackSelection,
    notice_sink: "NoticeSink",
) -> ResolvedSelection:
    """Validate a selection against the sidecar and resolve its effective sets.

    Applies every selection business rule (design doc § Validation Rules:
    SelectionNonEmpty, RecordKindResolvable, PropertiesResolvable,
    PropertiesNotSliceOnly, MembershipResolvable, MembershipFieldsResolvable,
    AtomsUnique,
    InstanceSetNonEmpty; plus § Playback rules: identity shape, identity
    domain, identity spine, identity available, properties disjoint from
    identity) — sidecar-only, no data reads.

    The marked-bundle rule (design doc § The marked-bundle rule for atom
    selections), through notices.BundleTableSites: on a bundle whose
    base.json carries forge_corruption, a named property the kind's
    records__<kind> lacks (site "record atom '<kind>' (properties)") or a
    named field that does not field_resolve on the located membership table
    (site "membership atom '<owner>.<property>' (fields)") is omitted with
    one column-absent-from-corrupted-bundle notice, result
    OMITTED_FROM_OUTPUT, instead of raising. Notices go to notice_sink as
    found: atoms in selection order (records, then memberships), names in
    the order the selection gives them. A named property selects the kind's
    prop__<name> whenever it is declared, even when <name> is an identity
    surface; PropertiesDisjointFromIdentity refuses only an undeclared one
    on an unmarked bundle. The full field set (fields=None, and the set the
    fold is invoked over) is every field that field_resolves, in
    element-schema order. A membership pair resolves through
    Sidecar.membership_table, never a composed name.

    Args:
        sidecar: The open emit's sidecar.
        selection: The caller's atom selection.
        notice_sink: Receives each column-absent-from-corrupted-bundle notice.

    Returns:
        The resolved selection.

    Raises:
        PlaybackError: Any rule fails; messages per the doc's rule table;
            never for an absent name on a marked bundle.
        SidecarStructureError: An absent name on a bundle whose
            forge_corruption member is malformed (BundleTableSites.drop,
            passed through).
    """
    _check_selection_non_empty(selection)
    _check_atoms_unique(selection)
    records = tuple(
        _resolve_record_atom_selection(sidecar, record_sel, notice_sink)
        for record_sel in selection.records
    )
    memberships = tuple(
        _resolve_membership_atom_selection(sidecar, membership_sel, notice_sink)
        for membership_sel in selection.memberships
    )
    return ResolvedSelection(records=records, memberships=memberships)
