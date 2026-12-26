"""Base-mode planning: kind enumeration, presentation, election, and
exclude/rename/render resolution.

`build_base_plan` is a pure function of `(sidecar, config, election, anchor)`
— no SQL, no emit read beyond the sidecar. It applies, in order: (1)
enumeration of every records-category kind in the sidecar (base classifies
nothing — no genre trichotomy); (2) `exclude`, one list of kinds; (3)
per-kind identity election resolution and, per surviving reference property,
its declared targets (`column_target_kinds` — a fixed reference's one kind,
an any-kind reference's `references_kinds`) each with its elected surface
(`Election.surface_for`) and the rendered-type rule's verdict; (4)
operational presentation defaults (prefix-stripped table name, the elected
self identity's contract column name `-> id`, `record_index -> <kind>_key`,
and per surviving reference `ref_index__<p> -> <p>_key`); (5) `rename`,
whose key domain also holds an any-kind reference's `ref_kind__<p>` and,
under `include_origin`, `origin` and `origin_number`;
(6) `render` — the unified per-table rendering-election map, keyed on the
same pre-default column identities `rename` shares: the bare shorthand form
elects a lifecycle instant, the typed forms (`date_parse` / `instant` /
`decimal` / `json_keys`) elect a payload column
(`TemporalRenderRequiresAnchor`, `RenderKeyResolves`, `DateParseSourceColumn`,
`DecimalSourceIsDouble`, `InstantSourceIsBigint`,
`JsonKeysSourceIsVarchar`); (7) the collision and reserved-name checks.
See `docs/architecture/base.md` for the semantics this module implements (no
horizon here — render.py's concern) and
`docs/architecture/key-election.md` § Rendering: base for
the election semantics.

Layer-direction invariant: imports only the reader (including the
structural-temporal surface `structural_instant_columns`), the derivations
layer (the state-at derivation's column order / presentation-id helpers,
and the reference graph's `column_target_kinds`),
fabulexa_forge.errors, the mode-neutral reserved_names, notices (for
`Notice` and `BundleTableSites`, and `NoticeSink` TYPE_CHECKING-only), the
mode-neutral query_spec and election modules (`TableKeys`, `build_carried_provenance`;
`ColumnProvenance` TYPE_CHECKING only; `Election`, `resolve_election`,
`rendered_reference_type`), and
slice_only modules, the companion dictionary (`STRUCTURAL_DESCRIPTIONS`, the
number columns' wording),
config.models (the `RenderElection` typed-election classes —
`DateParseElection` / `InstantElection` / `DecimalElection` /
`JsonKeysElection` — imported at runtime for the render-map form
dispatch; TYPE_CHECKING only otherwise, except `KeySurface`),
fabulexa_forge.anchor, the mode-neutral instant_formats module, and stdlib. Never
imports exporters.dimensional.*, exporters.source.*, or exporters.streaming.*.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import (
        BaseConfig,
        BaseRenderDecl,
        KeySurface,
        RenameEntry,
        RenderElection,
    )
    from fabulexa_forge.exporters.election import Election
    from fabulexa_forge.exporters.query_spec import ColumnProvenance
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge.anchor import rebase_hint, requires_anchor
from fabulexa_forge.config.models import (
    DateParseElection,
    DecimalElection,
    InstantElection,
    JsonKeysElection,
)
from fabulexa_forge.derivations.properties import has_presentation_id
from fabulexa_forge.derivations.reference_resolution import column_target_kinds
from fabulexa_forge.derivations.state_at import STATE_AT_COLUMNS
from fabulexa_forge.errors import (
    BaseExcludeUnresolved,
    BaseNameCollision,
    BaseOriginNotIncluded,
    BaseRenameSliceOnly,
    BaseRenameUnresolved,
    DateParseSourceColumn,
    DecimalSourceIsDouble,
    ExportError,
    InstantSourceIsBigint,
    JsonKeysSourceIsVarchar,
    RenderKeyResolves,
    TemporalRenderRequiresAnchor,
)
from fabulexa_forge.exporters.companion.dictionary import STRUCTURAL_DESCRIPTIONS
from fabulexa_forge.exporters.election import (
    rendered_reference_type,
    resolve_election,
)
from fabulexa_forge.exporters.instant_formats import (
    elected_instant,
    is_marked_instant,
    missing_format_line,
    refuse_missing_formats,
    render_step,
)
from fabulexa_forge.exporters.json_keys import kept_keys_by_property
from fabulexa_forge.exporters.query_spec import TableKeys, build_carried_provenance
from fabulexa_forge.exporters.reserved_names import (
    RESERVED_PRESENTATION_COLUMN_NAME,
    is_reserved_column_name,
    is_reserved_table_name,
)
from fabulexa_forge.exporters.slice_only import is_slice_only
from fabulexa_forge.notices import BundleTableSites, Notice
from fabulexa_forge.reader.documentation import ColumnDoc
from fabulexa_forge.reader.records_columns import structural_instant_columns

#: Prefix marking a records-category column as a reconstructable property.
_PROP_PREFIX = "prop__"

#: The `records__<kind>` name prefix stripped for base's default table name.
_RECORDS_PREFIX = "records__"

#: A reference's index-space key identity prefix (`ref_index__<p>`).
REF_INDEX_PREFIX = "ref_index__"

#: The contract's creation-constant origin columns, which every base table
#: carries under `include_origin` and none otherwise, in emission order, right
#: after the identity/lifecycle prefix.
ORIGIN_COLUMNS: tuple[str, ...] = ("origin", "origin_number")


@dataclass(frozen=True)
class ReferenceKey:
    """One surviving base reference property's index-space edge.

    One entry per surviving reference property, fixed or any-kind, an empty
    `references_kinds` included; no entry is ever skipped for its targets
    (every declared target has a records table, contract). `<p>_key` (the
    always-on record-index edge key) is unaffected by election;
    `per_kind_surfaces` / `value_column_shipped` / `rendered_type` resolve
    the elected `prop__<p>` value column alone.
    """

    property_name: str
    """The bare property name — the edge key's default output name stem."""
    target_kinds: tuple[str, ...]
    """The property's declared targets: a fixed reference's one kind, or an
    any-kind reference's `references_kinds` list (possibly empty)."""
    kind_column: str | None
    """`ref_kind__<p>` for an any-kind reference, None for a fixed one."""
    per_kind_surfaces: "tuple[tuple[str, KeySurface], ...]"
    """Each target paired with its elected surface, `target_kinds` order —
    the surface the id-space value column renders a row naming that kind
    in."""
    value_column_shipped: bool
    """Whether `prop__<p>` renders at all. False only when `target_kinds` is
    non-empty and every target elects record_index — the value would repeat
    `<p>_key`, so it is dropped (base.md § Elected identity
    surfaces)."""
    rendered_type: str
    """The `prop__<p>` value column's DuckDB type, by the rendered-type
    rule: the one surface type when every target's surface shares it
    (`VARCHAR` for record_id, `BIGINT` for record_index, the target's
    declared `presentation_id` type); `VARCHAR` when the types differ (a
    record_index row digit-rendered) or there is no target."""

    @property
    def value_surfaces(self) -> "dict[str, KeySurface]":
        """Each target kind's surface for the `prop__<p>` value column: its
        elected surface."""
        return dict(self.per_kind_surfaces)

    @property
    def key_surfaces(self) -> "dict[str, KeySurface]":
        """Each target kind's surface for the `<p>_key` column: `record_index`
        for every target, whatever the election."""
        return dict.fromkeys(self.target_kinds, "record_index")


@dataclass(frozen=True)
class BaseTableSpec:
    """One surviving records kind's resolved flat-output shape — time-agnostic."""

    kind: str
    """The records kind (the `records__<kind>` suffix)."""
    table_name: str
    """Output table name after presentation defaults and `rename`."""
    properties: frozenset[str]
    """Bare property names to reconstruct, passed straight to the state-at builder;
    `slice_only` omissions removed."""
    has_presentation_id: bool
    """Whether the kind carries presentation_id — drives base's own projection and
    rename of that column in the wrapper (the state-at builder decides for itself)."""
    identity_surface: "KeySurface"
    """The kind's own elected identity surface (`'record_id'` under no
    election).
    Governs the self id-space slot: `record_id` ships the pair
    byte-identical to today; `presentation_id` ships the elected value in
    the id slot (default name `id`, rename key `presentation_id`) and
    absorbs the standalone `presentation_id` payload column;
    `record_index` drops the id-space self column entirely."""
    reference_keys: tuple[ReferenceKey, ...]
    """One entry per surviving reference property, in sidecar
    column-declaration order of their `prop__<p>` columns. Empty when the kind
    has no reference property, or none that survives."""
    column_renames: "Mapping[str, str]"
    """Column identity -> output name; includes the self identity's
    `-> id` default (the elected surface's contract column name, absent
    under `record_index`), `record_index -> <kind>_key`, and one
    `ref_index__<p> -> <p>_key` per `reference_keys` entry defaults, each
    overridable by a `rename` entry."""
    render: "tuple[tuple[str, RenderElection], ...]" = ()
    """Resolved rendering elections, (pre-default column identity, elected
    form) pairs, the matching `BaseRenderDecl.render` iteration order; keys
    gated at plan time against the domain `rename` shares
    (`last_mutation_sim_time` is outside it — the mode never emits it),
    against `RenderKeyResolves`' form-domain check (the bare shorthand
    against the records category's instant-carrying structural columns, a
    typed election against `prop__<p>` payload columns), and against the
    election's own source-type gate (`DecimalSourceIsDouble` /
    `InstantSourceIsBigint` / `JsonKeysSourceIsVarchar` /
    `DateParseSourceColumn`). An explicitly-elected lifecycle rendering
    (shorthand or `instant`) additionally requires a resolved anchor
    (`TemporalRenderRequiresAnchor`). Empty when no `render` entry matches
    this kind — every lifecycle instant renders the mode-definitional
    default `timestamp`, every payload column renders verbatim. Defaults to
    empty so existing construction call sites need no change; `_resolve_specs`
    always passes it explicitly."""
    provenance: "Mapping[str, ColumnProvenance]" = field(default_factory=dict)
    """Output column name -> its faithfully carried `(records__<kind>,
    source column)` provenance, one entry per carried identity — the
    state-at columns, the origin columns when shipped and each `ref_kind__<p>`
    (`build_carried_provenance` over `_state_at_identities` +
    `column_renames`) — projection, rename, and cast-back all carry; a
    column under `json_keys.keep` names its published keys. The
    keys (`record_index` / `ref_index__<p>`, renamed `<kind>_key` /
    `<p>_key`) get no entry: the self key reads the row's own cell and an
    edge key is rendered by the shared edge render (its cell at the tape's
    end, the translated order at a horizon), so neither is a carried
    column. Defaults to empty so a direct test construction
    bypassing the builder needs no change; `_resolve_specs` always stamps
    it."""
    computed_docs: "Mapping[str, ColumnDoc]" = field(default_factory=dict)
    """Output column -> forge's description, origin "forge", no unit: one entry
    for the table's own number, one per surviving reference's number. Disjoint
    from `provenance`. `_resolve_specs` always stamps it."""
    author_descriptions: "Mapping[str, str]" = field(default_factory=dict)
    """Output column name -> author-supplied rendered description, translated
    from the matched `RenameEntry.descriptions` (state-at column identities)
    through `column_renames` (§ `_resolve_descriptions_map`). Empty when no
    rename entry matches this kind, or it declares no `descriptions`.
    Defaults to empty so a direct test construction bypassing the builder
    needs no change; `_resolve_specs` always stamps it."""
    description: str | None = None
    """The matched `RenameEntry.description`, stamped verbatim; None when no
    rename entry matches this kind, or the matched entry declares no
    `description`. Defaults to None for the same reason `author_descriptions`
    defaults to empty; `_resolve_specs` always stamps it."""
    include_origin: bool = False
    """Whether the table ships `ORIGIN_COLUMNS` (`base.include_origin`); the
    default is the mode's own."""


@dataclass(frozen=True)
class BasePlan:
    """One `BaseTableSpec` per surviving kind, in sidecar kind-declaration order.
    Identical for full, sliced, and windowed exports — the horizon is supplied at
    render, never here."""

    tables: tuple[BaseTableSpec, ...]


# ---------------------------------------------------------------------------
# Kind enumeration
# ---------------------------------------------------------------------------


def _classify_kinds(sidecar: "Sidecar") -> tuple[str, ...]:
    """Enumerate every records-category kind in the sidecar.

    Base classifies nothing: every records-category table yields exactly one
    kind, in sidecar table order. Membership and fixed-category tables (queue
    state, history) are never a plan entry.

    Args:
        sidecar: The open emit's sidecar.

    Returns:
        Record kinds, in sidecar table-declaration order.
    """
    kinds: list[str] = []
    for table in sidecar.tables():
        if table.category == "records":
            kind = table.record_kind
            assert kind is not None, "records table must declare record_kind"
            kinds.append(kind)
    return tuple(kinds)


def _apply_exclude(
    kinds: tuple[str, ...],
    exclude: list[str] | None,
) -> tuple[str, ...]:
    """Drop excluded kinds from the classified kind list.

    Args:
        kinds: The classified kinds, in sidecar order.
        exclude: The base.exclude kind names, or None.

    Returns:
        The surviving kinds, in their original order.

    Raises:
        BaseExcludeUnresolved: An entry names no records kind.
    """
    if exclude is None:
        return kinds
    known = set(kinds)
    for name in exclude:
        if name not in known:
            raise BaseExcludeUnresolved(
                f"exclude names {name!r}, which base does not emit"
            )
    excluded = set(exclude)
    return tuple(k for k in kinds if k not in excluded)


# ---------------------------------------------------------------------------
# Property enumeration + state-at identities
# ---------------------------------------------------------------------------


def _omitted_slice_only_columns(sidecar: "Sidecar", kind: str) -> tuple[str, ...]:
    """The kind-invariant omitted set for one records kind.

    Every temporal_class: slice_only prop__ column of records__<kind>, in
    sidecar column-declaration order (is_slice_only per column).

    Args:
        sidecar: The open emit's sidecar.
        kind: The record kind owning the records__<kind> table.

    Returns:
        Omitted column names (prop__ prefix included), sidecar column order.

    Raises:
        TemporalClassUnavailableError: Propagated.
    """
    table = f"{_RECORDS_PREFIX}{kind}"
    return tuple(
        col.name
        for col in sidecar.columns(table)
        if is_slice_only(sidecar, kind, col.name)
    )


def _surviving_properties(sidecar: "Sidecar", kind: str) -> frozenset[str]:
    """The bare property names a kind's flat table reconstructs.

    Every `prop__<p>` column of `records__<kind>` not in the unit-invariant
    `slice_only` omitted set.

    Args:
        sidecar: The open emit's sidecar.
        kind: The record kind.

    Returns:
        Bare property names (no `prop__` prefix), unordered — emission order
        is derived at render, never stored here.

    Raises:
        TemporalClassUnavailableError: Propagated from the omission scan.
    """
    omitted = frozenset(_omitted_slice_only_columns(sidecar, kind))
    table = f"{_RECORDS_PREFIX}{kind}"
    return frozenset(
        col.name[len(_PROP_PREFIX) :]
        for col in sidecar.columns(table)
        if col.name.startswith(_PROP_PREFIX) and col.name not in omitted
    )


def _self_identity(identity_surface: "KeySurface") -> str | None:
    """The state-at identity occupying the self id-space slot, for one election.

    Args:
        identity_surface: The kind's own resolved identity election.

    Returns:
        `'record_id'` (today's shape), `'presentation_id'` (the elected
        value occupies the slot — the standalone payload column absorbed),
        or None (`record_index`: the id-space self column is dropped).
    """
    if identity_surface == "record_index":
        return None
    return identity_surface


def _dropped_reference_value_props(
    reference_keys: tuple[ReferenceKey, ...],
) -> frozenset[str]:
    """Bare property names whose `prop__<p>` value column the election drops.

    Args:
        reference_keys: The kind's resolved surviving reference edges.

    Returns:
        Property names with `value_column_shipped=False` (every declared
        target elects record_index).
    """
    return frozenset(
        rk.property_name for rk in reference_keys if not rk.value_column_shipped
    )


def _state_at_identities(
    properties: frozenset[str],
    has_pid: bool,
    identity_surface: "KeySurface",
    reference_keys: tuple[ReferenceKey, ...],
    include_origin: bool,
) -> tuple[str, ...]:
    """The full set of carried column identities a kind's table carries.

    The domain a `rename.columns` key must belong to (with the key
    identities, § `_key_identities`), the set collision and reserved-name
    checks walk, and the set provenance is stamped over.

    Args:
        properties: The kind's surviving bare property names.
        has_pid: Whether the kind carries `presentation_id`.
        identity_surface: The kind's own resolved identity election.
        reference_keys: The kind's resolved surviving reference edges (drive
            which `prop__<p>` reference columns the election drops, and each
            any-kind reference's `ref_kind__<p>`).
        include_origin: Whether the export ships the origin columns.

    Returns:
        The self identity (§ `_self_identity`, absent under record_index),
        then `STATE_AT_COLUMNS[1:]`, then `presentation_id` when carried and
        not absorbed into the self slot, then `origin` and `origin_number`
        under `include_origin`, then one `prop__<p>` per surviving,
        non-dropped property (sorted for determinism — order carries no
        meaning here; emission order is derived at render), then each
        any-kind reference's `ref_kind__<p>`.
    """
    identities: list[str] = []
    self_identity = _self_identity(identity_surface)
    if self_identity is not None:
        identities.append(self_identity)
    identities.extend(STATE_AT_COLUMNS[1:])
    if has_pid and identity_surface != "presentation_id":
        identities.append("presentation_id")
    if include_origin:
        identities.extend(ORIGIN_COLUMNS)
    dropped = _dropped_reference_value_props(reference_keys)
    identities.extend(
        f"{_PROP_PREFIX}{p}" for p in sorted(properties) if p not in dropped
    )
    identities.extend(
        rk.kind_column for rk in reference_keys if rk.kind_column is not None
    )
    return tuple(identities)


# ---------------------------------------------------------------------------
# Reference-edge resolution
# ---------------------------------------------------------------------------


def _resolve_reference_keys(
    sidecar: "Sidecar",
    election: "Election",
    kind: str,
    properties: frozenset[str],
) -> tuple[ReferenceKey, ...]:
    """Resolve one kind's surviving reference properties to `ReferenceKey` entries.

    Walks `records__<kind>`'s `prop__` columns in sidecar declaration order,
    selecting those in the kind's surviving property set that have declared
    targets (`column_target_kinds`: a fixed reference's one kind, an
    any-kind reference's `references_kinds`, possibly empty). Every target
    takes its elected surface; `prop__<p>` ships unless every target elects
    record_index (base.md § Elected identity surfaces) and is typed by the
    rendered-type rule. The always-on `<p>_key` record-index edge key is
    unaffected by election.

    Args:
        sidecar: The open emit's sidecar.
        election: The resolved election.
        kind: The record kind.
        properties: The kind's surviving bare property names (post `slice_only`).

    Returns:
        `ReferenceKey` entries, in sidecar `prop__` column-declaration order.
    """
    table = f"{_RECORDS_PREFIX}{kind}"
    keys: list[ReferenceKey] = []
    for col in sidecar.columns(table):
        if not col.name.startswith(_PROP_PREFIX):
            continue
        prop = col.name[len(_PROP_PREFIX) :]
        if prop not in properties:
            continue
        target_kinds = column_target_kinds(sidecar, table, col.name)
        if target_kinds is None:
            continue
        per_kind_surfaces = tuple((k, election.surface_for(k)) for k in target_kinds)
        keys.append(
            ReferenceKey(
                property_name=prop,
                target_kinds=target_kinds,
                kind_column=col.references_kind_column,
                per_kind_surfaces=per_kind_surfaces,
                value_column_shipped=not target_kinds
                or any(surface != "record_index" for _, surface in per_kind_surfaces),
                rendered_type=rendered_reference_type(sidecar, per_kind_surfaces),
            )
        )
    return tuple(keys)


def _key_identities(reference_keys: tuple[ReferenceKey, ...]) -> tuple[str, ...]:
    """The record-index rename/output identities a kind's table carries.

    Args:
        reference_keys: The kind's resolved surviving reference edges.

    Returns:
        `record_index`, then one `ref_index__<p>` per reference key, in
        `reference_keys` order.
    """
    return (
        "record_index",
        *(f"{REF_INDEX_PREFIX}{rk.property_name}" for rk in reference_keys),
    )


def _number_docs(
    column_renames: "Mapping[str, str]", reference_keys: tuple[ReferenceKey, ...]
) -> "Mapping[str, ColumnDoc]":
    """Forge's description of each number column of one kind's table.

    Args:
        column_renames: The kind's resolved column-rename map, which names
            every number column.
        reference_keys: The kind's resolved surviving reference edges.

    Returns:
        Output column name -> ColumnDoc: the table's own number, then one per
        reference, in `reference_keys` order.
    """
    own = ColumnDoc(
        description=STRUCTURAL_DESCRIPTIONS["records", "record_index"],
        unit=None,
        origin="forge",
    )
    reference = ColumnDoc(
        description=STRUCTURAL_DESCRIPTIONS["records", "ref_index__<name>"],
        unit=None,
        origin="forge",
    )
    docs = {column_renames["record_index"]: own}
    for rk in reference_keys:
        docs[column_renames[f"{REF_INDEX_PREFIX}{rk.property_name}"]] = reference
    return docs


# ---------------------------------------------------------------------------
# rename resolution
# ---------------------------------------------------------------------------


def _slice_only_omission_notice(kind: str, column_name: str) -> Notice:
    """Build the 'slice-only-column-omitted' notice for one kind x column.

    Args:
        kind: The record kind the column was omitted from.
        column_name: The omitted prop__ column name.

    Returns:
        The rendered Notice, naming the kind and the column.
    """
    return Notice(
        code="slice-only-column-omitted",
        message=(
            f"kind '{kind}': column '{column_name}' is temporal_class: slice_only;"
            " omitted from the base export"
        ),
    )


def _default_column_renames(
    kind: str,
    identity_surface: "KeySurface",
    reference_keys: tuple[ReferenceKey, ...],
) -> dict[str, str]:
    """The kind's default column-rename map, before any `rename` entry override.

    Args:
        kind: The record kind (drives the self key's default name).
        identity_surface: The kind's own resolved identity election (drives
            the self id-space slot's rename key — `record_id` or
            `presentation_id`; absent entirely under `record_index`).
        reference_keys: The kind's resolved surviving reference edges (drive
            each edge key's default name).

    Returns:
        `<self identity> -> id` (the elected surface's contract column name,
        omitted under `record_index`), `record_index -> <kind>_key`, and one
        `ref_index__<p> -> <p>_key` per reference key.
    """
    renames = {"record_index": f"{kind}_key"}
    self_identity = _self_identity(identity_surface)
    if self_identity is not None:
        renames[self_identity] = "id"
    for rk in reference_keys:
        renames[f"{REF_INDEX_PREFIX}{rk.property_name}"] = f"{rk.property_name}_key"
    return renames


def _check_column_domain(
    key: str,
    valid_identities: frozenset[str],
    omitted: frozenset[str],
    table_name: str,
) -> None:
    """Verify `key` names a state-at or key column identity a kind's table
    emits — the domain `rename.columns` and `render` keys share.

    Args:
        key: The candidate column identity.
        valid_identities: The kind's full state-at + key column identity set
            (§ `_state_at_identities`, § `_key_identities`).
        omitted: The kind's `slice_only`-omitted identities — `prop__` column
            names, their `ref_index__` shadows and any-kind `ref_kind__` columns.
        table_name: The kind's `records__<kind>` table, for the error.

    Raises:
        BaseOriginNotIncluded: `key` is `origin` or `origin_number` and the
            export does not ship them.
        BaseRenameSliceOnly: `key` names a column the slice_only policy omits.
        BaseRenameUnresolved: `key` is not a state-at or key column identity
            this emit produces (including one an election absorbed or
            dropped).
    """
    if key in omitted:
        raise BaseRenameSliceOnly(
            f"table {table_name!r}: column {key!r} is omitted by the slice_only policy"
        )
    if key in ORIGIN_COLUMNS and key not in valid_identities:
        raise BaseOriginNotIncluded(
            f"table {table_name!r}: column {key!r} is not in this export: base"
            " leaves origin and origin_number out unless the config sets"
            " base.include_origin: true"
        )
    if key not in valid_identities:
        raise BaseRenameUnresolved(
            f"table {table_name!r}: column {key!r} is not a state-at or key"
            " column identity this emit produces"
        )


def _resolve_naming(
    kind: str,
    identity_surface: "KeySurface",
    matched_entry: "RenameEntry | None",
    columns: "Mapping[str, str] | None",
    valid_identities: frozenset[str],
    omitted: frozenset[str],
    reference_keys: tuple[ReferenceKey, ...],
) -> tuple[str, dict[str, str]]:
    """Resolve one kind's output table name and column-rename map.

    Args:
        kind: The record kind (its default table name).
        identity_surface: The kind's own resolved identity election.
        matched_entry: The rename entry targeting this kind's `records__<kind>`
            table, or None when unrenamed.
        columns: The matched entry's `columns` map less the entries a marked
            bundle drops (`BundleTableSites.drop_keys`), or None.
        valid_identities: The kind's full state-at + key column identity set
            (§ `_state_at_identities`, § `_key_identities`), against which a
            `columns` key is checked.
        omitted: The kind's `slice_only`-omitted identities — `prop__` column
            names, their `ref_index__` shadows and any-kind `ref_kind__` columns.
        reference_keys: The kind's resolved surviving reference edges, driving
            the edge-key rename defaults.

    Returns:
        The resolved output table name and the column-rename map (always
        carrying the self identity's `-> id` default, `record_index ->
        <kind>_key`, and per-edge `ref_index__<p> -> <p>_key` defaults, each
        overridable). A `columns` key naming an identity the election
        absorbed or dropped is unresolvable — it is not in `valid_identities`.

    Raises:
        BaseRenameSliceOnly: A `columns` key names an omitted `slice_only` column.
        BaseRenameUnresolved: A `columns` key is not a state-at or key column
            identity this emit produces (including one an election absorbed
            or dropped).
    """
    column_renames = _default_column_renames(kind, identity_surface, reference_keys)
    if matched_entry is None:
        return kind, column_renames

    name = matched_entry.name if matched_entry.name is not None else kind
    if columns is not None:
        for src_key, out_val in columns.items():
            _check_column_domain(
                src_key, valid_identities, omitted, matched_entry.table
            )
            column_renames[src_key] = out_val
    return name, column_renames


def _resolve_descriptions_map(
    descriptions: "Mapping[str, str] | None",
    column_renames: dict[str, str],
    valid_identities: frozenset[str],
    omitted: frozenset[str],
    table_name: str,
) -> "Mapping[str, str]":
    """Translate a matched rename entry's `descriptions` to output-name keys.

    Gated exactly as `columns` (same key vocabulary and gate point):
    `_check_column_domain` raises the specific resolution error for a key
    that names no state-at or key column identity this kind's table emits.

    Args:
        descriptions: The matching rename entry's `descriptions` map less the
            entries a marked bundle drops (`BundleTableSites.drop_keys`), or
            None when no entry matches or it declares none.
        column_renames: The kind's resolved column-rename map (post
            `columns`), state-at identity -> output name.
        valid_identities: The kind's full state-at + key column identity set.
        omitted: The kind's `slice_only`-omitted identities.
        table_name: The kind's `records__<kind>` table, for the error.

    Returns:
        Output column name -> author-supplied prose, `descriptions`
        iteration order; empty when `descriptions` is None.

    Raises:
        BaseRenameSliceOnly, BaseRenameUnresolved: A `descriptions` key names
            an omitted `slice_only` column, or no state-at/key column
            identity this emit produces.
    """
    if descriptions is None:
        return {}
    result: dict[str, str] = {}
    for key, prose in descriptions.items():
        _check_column_domain(key, valid_identities, omitted, table_name)
        result[column_renames.get(key, key)] = prose
    return result


# ---------------------------------------------------------------------------
# `render`: the unified rendering-election map
# ---------------------------------------------------------------------------


def _column_types(sidecar: "Sidecar", table_name: str) -> dict[str, str]:
    """Map every column of `table_name` to its declared sidecar DuckDB type.

    Args:
        sidecar: The open emit's sidecar.
        table_name: A sidecar table name.

    Returns:
        {column name -> DuckDB type}, in no particular order.
    """
    return {col.name: col.type for col in sidecar.columns(table_name)}


def _verify_render_key_is_instant(key: str, table_name: str) -> None:
    """Enforce RenderKeyResolves' bare-shorthand domain: a `render` key
    names an instant-carrying structural column of the records category.

    Args:
        key: The `render` key, already confirmed a state-at or key column
            identity this kind's table emits.
        table_name: The kind's `records__<kind>` table, for the error.

    Raises:
        RenderKeyResolves: `key` is not among the records category's
            instant-carrying structural columns.
    """
    if key not in structural_instant_columns("records"):
        raise RenderKeyResolves(
            f"table '{table_name}': render key '{key}' is not an"
            " instant-carrying structural column of category 'records'"
        )


def _verify_render_key_is_payload(key: str, table_name: str) -> None:
    """Enforce RenderKeyResolves' typed-form domain: a typed election's
    `render` key names a payload column of the records category
    (`prop__<p>`) — never a structural column, so no rendering ever has two
    spellings.

    Args:
        key: The `render` key, already confirmed a state-at or key column
            identity this kind's table emits.
        table_name: The kind's `records__<kind>` table, for the error.

    Raises:
        RenderKeyResolves: `key` is not a `prop__<p>` payload column.
    """
    if not key.startswith(_PROP_PREFIX):
        raise RenderKeyResolves(
            f"table '{table_name}': render key '{key}' names a typed"
            " election but is not a payload column of category 'records'"
            f" (typed elections require a '{_PROP_PREFIX}' key)"
        )


def _verify_date_parse_source_varchar(
    key: str, col_types: dict[str, str], table_name: str
) -> None:
    """Enforce DateParseSourceColumn: a `date_parse` election's key resolves
    to a declared VARCHAR column.

    Args:
        key: The `render` key, already confirmed a state-at or key column
            identity this kind's table emits.
        col_types: Every declared column of the kind's `records__<kind>`
            table, name -> declared DuckDB type (§ `_column_types`).
        table_name: The kind's `records__<kind>` table, for the error.

    Raises:
        DateParseSourceColumn: `key`'s declared type is not VARCHAR.
    """
    sql_type = col_types.get(key)
    if sql_type is None or sql_type.upper() != "VARCHAR":
        got = sql_type if sql_type is not None else "no declared type"
        raise DateParseSourceColumn(
            f"date_parse column '{key}' on '{table_name}': source must be an"
            f" existing VARCHAR column (got {got})"
        )


#: Per typed-election kind (excluding `date_parse`, whose message shape
#: predates this map and stays its own function): the required declared
#: source type, the error class its gate raises, and the full reason clause
#: spliced into that error's message ahead of "(got <type>)".
_TYPED_ELECTION_SOURCE_GATES: dict[str, tuple[str, type[ExportError], str]] = {
    "decimal": (
        "DOUBLE",
        DecimalSourceIsDouble,
        "decimal rendering requires a DOUBLE source",
    ),
    "instant": (
        "BIGINT",
        InstantSourceIsBigint,
        "instant rendering requires a BIGINT sim-time source",
    ),
    "json_keys": (
        "VARCHAR",
        JsonKeysSourceIsVarchar,
        "json_keys requires a VARCHAR JSON column",
    ),
}


def _verify_typed_election_source_type(
    key: str, form: str, col_types: dict[str, str], table_name: str
) -> None:
    """Enforce one typed election's source-type gate (`DecimalSourceIsDouble`
    / `InstantSourceIsBigint` / `JsonKeysSourceIsVarchar`) — the one
    shape every non-`date_parse` typed election's gate shares, per
    `_TYPED_ELECTION_SOURCE_GATES`.

    Args:
        key: The `render` key, already confirmed a payload column.
        form: The election's form name (`decimal` / `instant` /
            `json_keys`), keying `_TYPED_ELECTION_SOURCE_GATES`.
        col_types: Every declared column of the kind's `records__<kind>`
            table, name -> declared DuckDB type.
        table_name: The kind's `records__<kind>` table, for the error.

    Raises:
        DecimalSourceIsDouble, InstantSourceIsBigint,
            JsonKeysSourceIsVarchar: `key`'s declared type does not
            match `form`'s required source type.
    """
    expected_type, error_cls, reason = _TYPED_ELECTION_SOURCE_GATES[form]
    sql_type = col_types.get(key)
    if sql_type is None or sql_type.upper() != expected_type:
        got = sql_type if sql_type is not None else "no declared type"
        raise error_cls(f"render key '{key}' on '{table_name}': {reason} (got {got})")


def _verify_render_election(
    key: str,
    value: "RenderElection",
    col_types: dict[str, str],
    table_name: str,
) -> None:
    """Enforce RenderKeyResolves' form-domain check plus the election's own
    source-type gate, for one resolved `render` entry.

    Args:
        key: The `render` key, already confirmed a state-at or key column
            identity this kind's table emits.
        value: The parsed election value.
        col_types: Every declared column of the kind's `records__<kind>`
            table, name -> declared DuckDB type.
        table_name: The kind's `records__<kind>` table, for the error.

    Raises:
        RenderKeyResolves: `key` is outside `value`'s form domain.
        DecimalSourceIsDouble, InstantSourceIsBigint,
            JsonKeysSourceIsVarchar, DateParseSourceColumn: `key`'s
            declared type fails the election's source-type gate.
    """
    if isinstance(value, str):
        _verify_render_key_is_instant(key, table_name)
        return
    _verify_render_key_is_payload(key, table_name)
    if isinstance(value, DecimalElection):
        _verify_typed_election_source_type(key, "decimal", col_types, table_name)
    elif isinstance(value, InstantElection):
        _verify_typed_election_source_type(key, "instant", col_types, table_name)
    elif isinstance(value, JsonKeysElection):
        _verify_typed_election_source_type(key, "json_keys", col_types, table_name)
    else:
        assert isinstance(value, DateParseElection), (
            f"unrecognized RenderElection form for key {key!r}: {value!r}"
        )
        _verify_date_parse_source_varchar(key, col_types, table_name)


def _render_requires_anchor(value: "RenderElection") -> bool:
    """Whether an elected rendering is a temporal-family election requiring
    a resolved anchor: the bare shorthand or `instant` (both compile through
    the wallclock renderer); `decimal` / `json_keys` / `date_parse`
    read no sim_time and carry no anchor requirement, nor does the raw count.

    Args:
        value: The parsed election value.

    Returns:
        True for the bare shorthand form or `InstantElection`, except where
        it names the raw count.
    """
    render = elected_instant(value)
    return render is not None and requires_anchor(render)


def _resolve_table_render(
    render: "Mapping[str, RenderElection] | None",
    valid_identities: frozenset[str],
    omitted: frozenset[str],
    table_name: str,
    anchor: "EffectiveAnchor | None",
    col_types: dict[str, str],
) -> "tuple[tuple[str, RenderElection], ...]":
    """Resolve one kind's declared unified `render` map (§ `BaseTableSpec.render`).

    Gates each key through the domain `rename` shares
    (`_check_column_domain` — `last_mutation_sim_time` is outside it, the
    mode never emits it), then `_verify_render_election` (RenderKeyResolves'
    form-domain check plus the election's own source-type gate), then
    `TemporalRenderRequiresAnchor` for a temporal-family election (the bare
    shorthand or `instant`): every explicitly-elected lifecycle rendering
    requires a resolved anchor, since base's anchor is optional and a None
    anchor has no wallclock calendar to interpolate against; `decimal` /
    `json_keys` / `date_parse` carry no such requirement.

    Args:
        render: The `render` map of the `BaseRenderDecl` matching this kind's
            table less the entries a marked bundle drops
            (`BundleTableSites.drop_keys`), or None when no entry matches.
        valid_identities: The kind's full state-at + key column identity set.
        omitted: The kind's `slice_only`-omitted identities.
        table_name: The kind's `records__<kind>` table.
        anchor: The resolved effective anchor, or None.
        col_types: Every declared column of the kind's table, name ->
            declared DuckDB type (§ `_column_types`).

    Returns:
        The resolved (column identity, elected form) pairs, `render`
        iteration order; empty when `render` is None.

    Raises:
        BaseRenameSliceOnly, BaseRenameUnresolved: Propagated from
            `_check_column_domain`.
        RenderKeyResolves, DecimalSourceIsDouble, InstantSourceIsBigint,
            JsonKeysSourceIsVarchar, DateParseSourceColumn: Propagated
            from `_verify_render_election`.
        TemporalRenderRequiresAnchor: A temporal-family election is set and
            no anchor resolved.
    """
    if render is None:
        return ()
    resolved: list[tuple[str, "RenderElection"]] = []
    for key, value in render.items():
        _check_column_domain(key, valid_identities, omitted, table_name)
        _verify_render_election(key, value, col_types, table_name)
        if _render_requires_anchor(value) and anchor is None:
            hint = rebase_hint(elected_instant(value) or "timestamp")
            raise TemporalRenderRequiresAnchor(
                f"column '{key}': rendering '{value}' requires a resolved"
                " anchor; this emit declares no runtime calendar and none"
                f" was supplied{hint}"
            )
        resolved.append((key, value))
    return tuple(resolved)


def _omitted_domain(
    sidecar: "Sidecar", table: str, omitted_names: tuple[str, ...]
) -> frozenset[str]:
    """The rename/render identities the `slice_only` policy omits on one table.

    Args:
        sidecar: The open emit's sidecar.
        table: The kind's `records__<kind>` table.
        omitted_names: The table's omitted `prop__<p>` column names.

    Returns:
        Each omitted `prop__<p>`, its `ref_index__<p>` shadow, and, for an
        any-kind reference, its `ref_kind__<p>` kind column.
    """
    domain: set[str] = set()
    for name in omitted_names:
        domain.add(name)
        domain.add(f"{REF_INDEX_PREFIX}{name[len(_PROP_PREFIX) :]}")
        kind_column = sidecar.column(table, name).references_kind_column
        if kind_column is not None:
            domain.add(kind_column)
    return frozenset(domain)


def _unformatted_dates(
    sidecar: "Sidecar",
    table: str,
    table_name: str,
    column_renames: "Mapping[str, str]",
    named: "Collection[str]",
    render: "Mapping[str, RenderElection]",
) -> list[str]:
    """The refusal's lines for one table's marked instants the config names
    and gives no format.

    Base ships the raw layer, so a column the config leaves alone keeps its
    raw count; one it renames or describes is a column the author chose.

    Args:
        sidecar: The open emit's sidecar.
        table: The kind's `records__<kind>` table.
        table_name: Its output name.
        column_renames: Column identity -> output name.
        named: The identities the matched `rename` entry renames or describes.
        render: The table's resolved elections.

    Returns:
        One line per such column, sidecar column order.
    """
    return [
        missing_format_line(
            [(table_name, column_renames.get(column.name, column.name))],
            render_step(column.name, "timestamp", f"{table} under base.render"),
        )
        for column in sidecar.columns(table)
        if column.name in named
        and column.name not in render
        and is_marked_instant(column)
    ]


def _resolve_specs(
    sidecar: "Sidecar",
    election: "Election",
    kinds: tuple[str, ...],
    rename: "list[RenameEntry] | None",
    render: "list[BaseRenderDecl] | None",
    include_origin: bool,
    anchor: "EffectiveAnchor | None",
    notice_sink: "NoticeSink",
) -> tuple[BaseTableSpec, ...]:
    """Resolve every surviving kind's election, default naming, then apply
    matching rename and render entries.

    The emission point for `slice-only-column-omitted`: per kind, computes
    the omitted set and emits its notices, kind order then sidecar column
    order, before reference resolution, rename/render resolution and spec
    assembly.

    Args:
        sidecar: The open emit's sidecar.
        election: The resolved election.
        kinds: The classified, exclude-filtered kinds.
        rename: The base.rename entries, or None.
        render: The base.render entries, or None.
        include_origin: Whether every table ships the origin columns.
        anchor: The resolved effective anchor, or None.
        notice_sink: Receiver for slice-only-column-omitted notices, and on a
            marked bundle the column-absent notices of the `rename` /
            `render` entries it drops (Decision 25).

    Returns:
        One BaseTableSpec per kind, in kind order.

    Raises:
        BaseOriginNotIncluded: A rename or render key names an origin column
            the export does not ship.
        BaseRenameSliceOnly: A rename or render entry's key names a
            policy-omitted slice_only column or its ref_index__ /
            ref_kind__ shadow.
        BaseRenameUnresolved: A rename entry's table does not match any
            surviving kind, a render entry's table does not match any
            surviving kind, or a rename/render key is unresolved (including
            one an election absorbed or dropped).
        DateParseSourceColumn: A `date_parse` election's key does not resolve
            to a declared VARCHAR column.
        DecimalSourceIsDouble, InstantSourceIsBigint,
            JsonKeysSourceIsVarchar: A typed election's key does not
            resolve to its required declared source type.
        InstantFormatMissing: A rename entry renames or describes a column the
            sidecar marks an instant, and no `render` entry elects it.
        RenderKeyResolves: A `render` key is outside its value form's key
            domain — the bare shorthand against the records category's
            instant-carrying structural columns, a typed election against
            `prop__<p>` payload columns.
        TemporalClassUnavailableError: Propagated from the omitted-column scan.
        TemporalRenderRequiresAnchor: A temporal-family `render` entry
            (the bare shorthand or `instant`) elects a rendering and no
            anchor resolved.
    """
    rename_by_table: dict[str, RenameEntry] = {}
    if rename is not None:
        for entry in rename:
            rename_by_table[entry.table] = entry

    render_by_table: dict[str, BaseRenderDecl] = {}
    if render is not None:
        for render_entry_decl in render:
            render_by_table[render_entry_decl.table] = render_entry_decl

    unformatted: list[str] = []
    matched_tables: set[str] = set()
    matched_render_tables: set[str] = set()
    specs: list[BaseTableSpec] = []
    for kind in kinds:
        table = f"{_RECORDS_PREFIX}{kind}"
        omitted_names = _omitted_slice_only_columns(sidecar, kind)
        for column_name in omitted_names:
            notice_sink(_slice_only_omission_notice(kind, column_name))
        omitted_domain = _omitted_domain(sidecar, table, omitted_names)

        properties = _surviving_properties(sidecar, kind)
        has_pid = has_presentation_id(sidecar, kind)
        identity_surface = election.surface_for(kind)
        reference_keys = _resolve_reference_keys(sidecar, election, kind, properties)
        state_at_ids = _state_at_identities(
            properties, has_pid, identity_surface, reference_keys, include_origin
        )
        valid_identities = frozenset(state_at_ids) | frozenset(
            _key_identities(reference_keys)
        )

        col_types = _column_types(sidecar, table)
        rename_columns: dict[str, str] | None = None
        descriptions: dict[str, str] | None = None
        matched_entry = rename_by_table.get(table)
        if matched_entry is not None:
            matched_tables.add(table)
            rename_sites = BundleTableSites(
                sidecar,
                notice_sink,
                f"base rename for table '{table}'",
                table,
                col_types,
            )
            rename_columns = rename_sites.drop_keys(matched_entry.columns, "columns")
            descriptions = rename_sites.drop_keys(
                matched_entry.descriptions, "descriptions"
            )
        name, column_renames = _resolve_naming(
            kind,
            identity_surface,
            matched_entry,
            rename_columns,
            valid_identities,
            omitted_domain,
            reference_keys,
        )
        author_descriptions = _resolve_descriptions_map(
            descriptions, column_renames, valid_identities, omitted_domain, table
        )

        render_map: dict[str, RenderElection] | None = None
        matched_render_entry = render_by_table.get(table)
        if matched_render_entry is not None:
            matched_render_tables.add(table)
            render_map = BundleTableSites(
                sidecar,
                notice_sink,
                f"base render for table '{table}'",
                table,
                col_types,
            ).drop_keys(matched_render_entry.render, "render")
        render_pairs = _resolve_table_render(
            render_map,
            valid_identities,
            omitted_domain,
            table,
            anchor,
            col_types,
        )
        unformatted += _unformatted_dates(
            sidecar,
            table,
            name,
            column_renames,
            {**(rename_columns or {}), **(descriptions or {})},
            dict(render_pairs),
        )
        provenance = build_carried_provenance(
            table,
            (
                (identity, column_renames.get(identity, identity))
                for identity in state_at_ids
            ),
            kept_keys_by_property(render_pairs),
            {},
        )

        specs.append(
            BaseTableSpec(
                kind=kind,
                table_name=name,
                properties=properties,
                has_presentation_id=has_pid,
                identity_surface=identity_surface,
                reference_keys=reference_keys,
                column_renames=column_renames,
                render=render_pairs,
                provenance=provenance,
                computed_docs=_number_docs(column_renames, reference_keys),
                author_descriptions=author_descriptions,
                description=(
                    matched_entry.description if matched_entry is not None else None
                ),
                include_origin=include_origin,
            )
        )

    if rename is not None:
        for entry in rename:
            if entry.table not in matched_tables:
                raise BaseRenameUnresolved(
                    f"rename targets table {entry.table!r}, which is not a"
                    " records kind base emits"
                )

    if render is not None:
        for render_entry_decl in render:
            if render_entry_decl.table not in matched_render_tables:
                raise BaseRenameUnresolved(
                    f"render targets table {render_entry_decl.table!r}, which"
                    " is not a records kind base emits"
                )

    refuse_missing_formats(unformatted, dated=anchor is not None)
    return tuple(specs)


# ---------------------------------------------------------------------------
# Collision + reserved-name checks
# ---------------------------------------------------------------------------


def _output_columns(spec: BaseTableSpec) -> tuple[str, ...]:
    """The final output column names of one resolved table spec.

    Args:
        spec: The resolved output table spec.

    Returns:
        One output name per state-at identity the kind carries, then one per
        key identity (§ `_key_identities`), with `spec.column_renames` applied
        (falling back to the raw identity name when unrenamed).
    """
    identities = _state_at_identities(
        spec.properties,
        spec.has_presentation_id,
        spec.identity_surface,
        spec.reference_keys,
        spec.include_origin,
    ) + _key_identities(spec.reference_keys)
    return tuple(spec.column_renames.get(identity, identity) for identity in identities)


def _check_collisions(specs: tuple[BaseTableSpec, ...]) -> None:
    """Enforce BaseNameCollision: unique table names, unique columns per table.

    Args:
        specs: The resolved output table specs.

    Raises:
        BaseNameCollision: Two specs share a name, or one spec's columns
            share an output name.
    """
    name_counts: dict[str, int] = {}
    for spec in specs:
        name_counts[spec.table_name] = name_counts.get(spec.table_name, 0) + 1
    duplicate_names = sorted(n for n, count in name_counts.items() if count > 1)
    if duplicate_names:
        raise BaseNameCollision(
            f"output table name {duplicate_names[0]!r} is produced by two kinds"
        )

    for spec in specs:
        col_counts: dict[str, int] = {}
        for out in _output_columns(spec):
            col_counts[out] = col_counts.get(out, 0) + 1
        duplicate_cols = sorted(n for n, count in col_counts.items() if count > 1)
        if duplicate_cols:
            raise BaseNameCollision(
                f"output column name {duplicate_cols[0]!r} is produced by two"
                f" columns on table {spec.table_name!r}"
            )


def _check_reserved_names(specs: tuple[BaseTableSpec, ...]) -> None:
    """Enforce the reserved-name rule: no output name collides with cross-mode
    incremental bookkeeping names/suffixes, checked at plan build (always-on,
    full export included) so a full export and a later incremental drip on
    the same target agree; nor with the presentation-name posture
    (`last_mutation_sim_time` — a sim-internal column, never delivered under
    its own output name).

    Args:
        specs: The resolved output table specs.

    Raises:
        ExportError: A table name is `_export_meta` / `_export_windows`, or a
            column is named `last_mutation_sim_time`.
    """
    for spec in specs:
        if is_reserved_table_name(spec.table_name):
            raise ExportError(
                f"table '{spec.table_name}': name is reserved under incremental export"
            )
        for out in _output_columns(spec):
            if out == RESERVED_PRESENTATION_COLUMN_NAME:
                raise ExportError(
                    f"table '{spec.table_name}': column '{out}' names the"
                    " reserved last_mutation_sim_time column — it is"
                    " sim-internal bookkeeping and is never emitted by base"
                )
            if is_reserved_column_name(out):
                raise ExportError(
                    f"table '{spec.table_name}': column '{out}' is reserved"
                    " under incremental export"
                )


# ---------------------------------------------------------------------------
# Key resolution
# ---------------------------------------------------------------------------


def resolve_base_table_keys(
    sidecar: "Sidecar",
    spec: BaseTableSpec,
) -> TableKeys:
    """Resolve one base flat table's declared keys from the sidecar alone.

    Pure plan-time resolution (design doc § Key resolution per output table,
    'base' row, extended by § Interplay's `declare_keys` row); the engine
    calls it only when `declare_keys` is on. Under `record_id` / `record_index`
    election the primary key is the record-index self key's post-`rename`
    output name (`column_renames['record_index']`), unchanged; under
    `presentation_id` election the primary key follows the elected identity
    column instead (`column_renames['presentation_id']`) — PK-eligible, its
    table-wide uniqueness guard-established, superseding the always-`UNIQUE`
    posture for that column alone. `unique` contains the record-id column's
    output name only under `record_id` election (absorbed/dropped under any
    other election, so its side claim is not declared), plus the
    `presentation_id` column's output name iff the block carries a claim for
    the kind (every claim carries a `unique_within`) AND the kind's own
    election is not `presentation_id` (already the primary key there, not
    doubly declared). A kind absent from the block, or an absent block, yields
    identity keys only.
    `unique_within` scope ('emit' vs 'branch') is not surfaced — both are
    table-wide under the single-branch guard.

    Args:
        sidecar: The open emit's sidecar (claims read via
            `sidecar.presentation_keys()` — strict-on-read applies).
        spec: The resolved table spec (post-rename names in
            `spec.column_renames`).

    Returns:
        The table's declared keys (never None — the base primary key is a
        contract guarantee, claim or no claim).

    Raises:
        PresentationKeysInvalidError: The sidecar block is present and
            incoherent (propagated from the accessor; plan-time, before any
            output).
    """
    if spec.identity_surface == "presentation_id":
        primary_key = (spec.column_renames["presentation_id"],)
    else:
        primary_key = (spec.column_renames["record_index"],)

    unique: list[tuple[str, ...]] = []
    if spec.identity_surface == "record_id":
        unique.append((spec.column_renames["record_id"],))

    presentation_keys = sidecar.presentation_keys()
    if (
        spec.identity_surface != "presentation_id"
        and presentation_keys is not None
        and spec.kind in presentation_keys.kinds()
    ):
        pid_out = spec.column_renames.get("presentation_id", "presentation_id")
        unique.append((pid_out,))

    return TableKeys(primary_key=primary_key, unique=tuple(unique))


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def build_base_plan(
    sidecar: "Sidecar",
    config: "BaseConfig | None",
    notice_sink: "NoticeSink",
    *,
    election: "Election | None" = None,
    anchor: "EffectiveAnchor | None" = None,
) -> BasePlan:
    """
    Resolve the time-agnostic plan for a base export: one flat table per surviving
    records kind, its column set, election, presentation names, and the
    `slice_only` omissions.

    Classifies nothing and reshapes nothing — every non-excluded records kind yields
    exactly one table whose columns are the kind's STATE_AT_COLUMNS with `slice_only`
    properties omitted (one `slice-only-column-omitted` notice each) and presentation
    names applied. Each kind's elected surface stamps `BaseTableSpec.identity_surface`.
    Under `include_origin` every table also carries the contract's `origin` /
    `origin_number` (docs/architecture/origin-columns.md). Also resolves
    each kind's surviving reference properties (fixed or any-kind) to `ReferenceKey`
    entries over their declared targets, each target stamped with its elected surface,
    with `prop__<p>` shipping and the rendered-type rule's type; an any-kind reference
    also carries its `ref_kind__<p>`. The self-column resolution
    table (drop the id-space column under `record_index`, the elected value column in
    the id slot under `presentation_id`, absorption of the standalone `presentation_id`
    payload column) is applied to `column_renames` keying: the self value column's
    rename key is the elected surface's contract column name. Time selection
    (end-of-tape vs a horizon) is supplied at render, not here, so the plan is identical
    for a full, a sliced, and a windowed export.

    Args:
        sidecar: The reader's narrowing view of `base.json`; source of kinds,
            declared property order, and `temporal_class`.
        config: The `base` section, or None for a bare current-state dump.
        notice_sink: Required caller-supplied sink for omission notices.
        election: The resolved election, or None to resolve the all-default
            election internally (every kind elects record_id — the
            caller has no `keys` block to thread, or is an election-free
            internal/test caller).
        anchor: The resolved effective anchor, or None to render lifecycle
            timestamps as raw sim-time ns. Base does not require one — unlike
            source, a None anchor is not itself an error; it only refuses an
            explicit `render` election (`TemporalRenderRequiresAnchor`).

    Returns:
        A `BasePlan`: one `BaseTableSpec` per surviving kind (output name, bare
        property set, presentation_id flag, identity surface, reference keys,
        column-rename map, resolved render elections), ready for
        `build_base_render_sql` to render at a caller-chosen horizon. Column
        emission order is fixed (self identity, STATE_AT_COLUMNS[1:],
        presentation_id, the origin columns when shipped, then `prop__<p>` in sidecar
        declaration order, `ref_kind__<p>` and key columns interleaved at
        render), so it is derived, not stored.

    Raises:
        BaseOriginNotIncluded: A `rename` or `render` key names `origin` or
            `origin_number` without `include_origin`.
        BaseRenameSliceOnly: A `rename` or `render` entry names an omitted
            `slice_only` column or its `ref_index__` / `ref_kind__` shadow
            identity.
        BaseRenameUnresolved: A `rename` or `render` entry's `table` is not
            a surviving `records__<kind>`, or a `columns`/`render` key is
            not a state-at or key column identity this emit actually
            produces (including one an election absorbed or dropped, or
            `last_mutation_sim_time` — outside the base key domain, the mode
            never emits it).
        BaseExcludeUnresolved: An `exclude` entry names no records kind.
        BaseNameCollision: Two output tables, or two columns of one output table,
            share a name after presentation defaults and `rename`.
        DateParseSourceColumn: A `date_parse` election's key does not resolve
            to a declared VARCHAR column.
        DecimalSourceIsDouble, InstantSourceIsBigint,
            JsonKeysSourceIsVarchar: A typed election's key does not
            resolve to its required declared source type.
        ExportError: A resolved output name is reserved under incremental export
            (`_export_meta`/`_export_windows`, `last_mutation_sim_time`) —
            checked always-on via
            `exporters.reserved_names`, as source's `_check_reserved_names` does,
            so a full export and a later incremental drip on the same target agree.
        RenderKeyResolves: A `render` key is outside its value form's key
            domain — the bare shorthand against the records category's
            instant-carrying structural columns, a typed election against
            `prop__<p>` payload columns.
        TableNotFoundError: A declared `records__<kind>` table is absent.
        TemporalRenderRequiresAnchor: A temporal-family `render` entry (the
            bare shorthand or `instant`) elects a rendering and no anchor
            resolved.
    """
    resolved_election = (
        election if election is not None else resolve_election(sidecar, None)
    )

    kinds = _classify_kinds(sidecar)

    exclude = config.exclude if config is not None else None
    kinds = _apply_exclude(kinds, exclude)

    rename = config.rename if config is not None else None
    render = config.render if config is not None else None
    include_origin = config is not None and config.include_origin is True
    specs = _resolve_specs(
        sidecar,
        resolved_election,
        kinds,
        rename,
        render,
        include_origin,
        anchor,
        notice_sink,
    )

    _check_collisions(specs)
    _check_reserved_names(specs)

    return BasePlan(tables=specs)
