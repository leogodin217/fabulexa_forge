"""Source-mode planning: declared-table resolution over kinds.

`build_source_plan` is a pure function of `(emit, config, anchor, election,
windowed)` — every render is a pure function of the returned `SourcePlan`
(`sidecar`, `fork_path`, `anchor`, `windowed`, plus the resolved units), so
`build_source_query_specs(plan, window)` (renders.py / engine.py, a later
step) needs no further data-dependent step except the write-mode dispatch.
Resolves, in order: (0) `SourceConfig.kind_labels` to the ordered (kind,
label) pair tuple, validated against the sidecar's whole kind universe
(`SourceKindLabelUnknown` / `SourceKindLabelCollision`) and threaded onto
every junction unit; (1) every `tables` declaration to its kind
(`exporters.populations.check_kind_declared`) and its `state` / `junction`
column set (taxonomy classification, `columns` / `rename` selection, each
kind's one elected surface); (2) the `events` declaration to its audited
sources (`exporters.source.events` dataclasses), including the per-source
overlap check; (3) the collision and reserved-name checks over every
resolved output name. `declare_keys` resolves each
`SourceStateTablePlan.keys` via `resolve_state_table_keys` when
`config.source.declare_keys` is true.

Layer-direction invariant: imports the reader, the mode-neutral `election`
module (`rendered_reference_type`, the shared rendered-type
rule; `Election` TYPE_CHECKING only), `fabulexa_forge.errors`,
the mode-neutral `reserved_names` / `slice_only` / `query_spec`
(`TableKeys`, `KindValueEntry`, `build_carried_provenance`; `ColumnProvenance`
TYPE_CHECKING only) / `populations` (`check_kind_declared`) /
`selection_spine` (`WhereEntry`, `resolve_where_entry`,
`predicates_disjoint` — the shared `where`-resolution primitives;
`check_state_selection` / `refuse_state_column_where_key`, the shared `state`
checks) modules, the sibling
`source.columns` (`_PROP_PREFIX`) and `source.events`
(`SourceEventSourcePlan`, `SourceEventLogPlan`) modules, `notices`,
`derivations.guard` (`require_single_branch`),
`derivations.reference_resolution` (`column_target_kinds`, a referencing
column's declared targets), config.models (the
`SourceRenderElection` typed-election classes — `DateParseElection` /
`InstantElection` / `DecimalElection` / `JsonKeysElection` /
`PartialElection` — imported at
runtime for the render-map form dispatch; TYPE_CHECKING only otherwise,
except `KeySurface`), and stdlib. Never imports exporters.dimensional.* or
exporters.streaming.*.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from dataclasses import field as _field
from typing import TYPE_CHECKING, TypeVar

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from fabulexa_forge.anchor import EffectiveAnchor, TemporalRender
    from fabulexa_forge.config.models import (
        ExportConfig,
        KeySurface,
        PredicateValue,
        SourceEventsDecl,
        SourceEventSourceDecl,
        SourceRenderElection,
        SourceTableDecl,
        StateSelection,
    )
    from fabulexa_forge.exporters.election import Election
    from fabulexa_forge.exporters.query_spec import ColumnProvenance
    from fabulexa_forge.exporters.selection_spine import TypedPredicate
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import Sidecar, TableSpec

from fabulexa_forge.config.models import (
    DateParseElection,
    DecimalElection,
    InstantElection,
    JsonKeysElection,
    PartialElection,
)
from fabulexa_forge.derivations.guard import require_single_branch
from fabulexa_forge.derivations.reference_resolution import column_target_kinds
from fabulexa_forge.errors import (
    DateParseSourceColumn,
    DecimalSourceIsDouble,
    ElectionKindConflict,
    ExportError,
    InstantSourceIsBigint,
    JsonKeysSourceIsVarchar,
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
    SourceWhereColumnUnresolved,
    SourceWhereNotConstant,
)
from fabulexa_forge.exporters.election import rendered_reference_type
from fabulexa_forge.exporters.instant_formats import (
    RAW_NANOSECOND_INSTANT,
    SOURCE_FORMAT,
    elected_instant,
    is_marked_instant,
    missing_format_line,
    refuse_missing_formats,
    render_step,
    suggested_format,
)
from fabulexa_forge.exporters.json_keys import kept_keys_by_property
from fabulexa_forge.exporters.partial_elections import (
    check_partial_source_not_reference,
    check_partial_source_type,
    election_gate_types,
    partial_elections,
)
from fabulexa_forge.exporters.populations import check_kind_declared
from fabulexa_forge.exporters.query_spec import (
    KindValueEntry,
    TableKeys,
    build_carried_provenance,
)
from fabulexa_forge.exporters.reserved_names import (
    RESERVED_PRESENTATION_COLUMN_NAME,
    is_reserved_column_name,
    is_reserved_table_name,
)
from fabulexa_forge.exporters.selection_spine import (
    CREATION_SET_COLUMNS,
    WhereEntry,
    check_state_selection,
    is_membership_row_key,
    is_where_key,
    predicates_disjoint,
    refuse_state_column_where_key,
    resolve_where_entry,
    split_membership_where,
    type_predicate,
    where_gate_column,
)
from fabulexa_forge.exporters.slice_only import (
    is_slice_only,
    slice_only_refusal_message,
)
from fabulexa_forge.exporters.source.columns import (
    _PROP_PREFIX,
    KIND_OUTPUT_SUFFIX,
    _scalar_properties,
)
from fabulexa_forge.exporters.source.events import (
    DEACTIVATION_CHANGES_KEYS,
    SourceEventLogPlan,
    SourceEventSourcePlan,
)
from fabulexa_forge.notices import (
    CONTRIBUTES_NO_UPDATE,
    MATCHES_NO_ROW,
    OMITTED_FROM_OUTPUT,
    BundleTableSites,
    Notice,
)
from fabulexa_forge.reader.errors import TableNotFoundError
from fabulexa_forge.reader.records_columns import (
    RECORDS_TABLE_PREFIX,
    REF_INDEX_PREFIX,
    REF_KIND_PREFIX,
    lifecycle_state_column,
    records_column_role,
    ref_sibling_property,
    structural_instant_columns,
)
from fabulexa_forge.reader.sidecar import membership_reference_fields

_TemporalMapValue = TypeVar("_TemporalMapValue")

#: Prefixes/suffixes the presentation-default renamer strips or recognizes.
_ELEM_PREFIX = "elem__"
_MEMBER_PREFIX = "member__"
_MEMBER_KIND_SUFFIX = "__kind"
_MEMBER_ID_SUFFIX = "__id"

#: The identity column's default output name, whatever surface it carries.
_IDENTITY_DEFAULT_OUTPUT = "id"

#: The membership row's position in its owner's join order (contract §
#: Membership-category tables); projects under its own name (source.md § The
#: `junction` render) and is a membership events source's first audited name.
_JOIN_INDEX_COLUMN = "join_index"

#: Structural lifecycle columns renamed to their operational default. Neither
#: identity slot (handled separately — always `_IDENTITY_DEFAULT_OUTPUT`) nor
#: `active` / `deactivated_at` (kept verbatim) needs an entry here.
_LIFECYCLE_RENAMES: dict[str, str] = {
    "created_sim_time": "created_at",
    "last_mutation_sim_time": "updated_at",
}

#: The event log's fixed output column set (design doc § The event log).
_EVENT_LOG_COLUMNS: tuple[str, ...] = (
    "item_type",
    "item_id",
    "event",
    "occurred_at",
    "changes",
)


@dataclass(frozen=True)
class SourceEdgeSurface:
    """One referencing source column's resolved target elections.

    `per_kind_surfaces` pairs each declared target of the column (the
    reference graph's answer, `column_target_kinds`: a fixed reference's one
    kind, an any-kind column's `references_kinds`, a member field's
    `member__<f>__kind` `references_kinds`; a junction owner's
    `record_kind`) with that kind's elected surface. `kind_column` names the
    per-row kind column (`ref_kind__<p>` or `member__<f>__kind`) of every
    any-kind `prop__` and member id column, whatever its number of declared
    targets (one target included: a row naming another kind must still be
    told apart); None for a fixed reference and the junction owner column.
    `rendered_type` is the rendered-type rule's verdict
    (`rendered_reference_type`)."""

    source_column: str
    per_kind_surfaces: "tuple[tuple[str, KeySurface], ...]"
    kind_column: str | None
    rendered_type: str

    @property
    def target_kinds(self) -> tuple[str, ...]:
        """The column's declared targets, declared order (the edge render's
        `target_kinds`)."""
        return tuple(kind for kind, _ in self.per_kind_surfaces)

    @property
    def surfaces(self) -> "dict[str, KeySurface]":
        """Each declared target's elected surface (the edge render's
        `surfaces`)."""
        return dict(self.per_kind_surfaces)

    @property
    def translates(self) -> bool:
        """True when some declared target elects a surface other than
        `record_id`: the column renders through the edge render. False when
        every target (or none) elects `record_id`, so the row's own id column
        already carries the value."""
        return any(surface != "record_id" for _, surface in self.per_kind_surfaces)


@dataclass(frozen=True)
class SourceStateTablePlan:
    """One resolved `state` table: a declared thing-table over exactly one
    kind.
    `columns` is final: the records-column taxonomy applied, `columns` /
    `rename` selection resolved, the identity column rewritten to the
    elected surface's contract name (absorption under a presentation_id
    election applied), slice_only columns absent, and — under a windowed
    plan — `last_mutation_sim_time` absent (horizon
    honesty). Source names are base-table column identities (`record_id` /
    `record_index` / `presentation_id` for the identity slot,
    `created_sim_time`, `active`, `deactivated_at`, `prop__<p>`), never fold
    or output names.
    """

    name: str
    """Author-verbatim output table name."""
    kind: str
    """The records kind; the source table is `records__<kind>`."""
    columns: tuple[tuple[str, str], ...]
    """Ordered (source column, output column) pairs — the table's final
    delivered set."""
    identity_surface: "KeySurface"
    """The kind's elected identity surface ('record_id' under no
    election)."""
    edge_surfaces: "tuple[SourceEdgeSurface, ...]"
    """One entry per projected referencing `prop__<p>` column, resolved over
    its declared targets, `columns` order."""
    keys: TableKeys | None
    """The table's declared keys (§ 4), resolved at plan time; None when
    `declare_keys` is off."""
    where: "tuple[WhereEntry, ...]" = ()
    """The table's resolved row predicate, `where` declaration order; empty
    when `where` is absent — config absence is already detected at the
    decl. Defaults to empty so existing construction call sites (a table
    with no `where`) need no change; `_build_state_table_plan` always
    passes it explicitly."""
    where_matches_no_row: bool = False
    """True when a marked bundle lacks a `where` key or a `state` entry's
    `prop__state__<L>` column (Decision 25, selection-spine.md): the entry is dropped
    with its notice and the render yields no row. False on an unmarked
    bundle, whose gate refuses such a key."""
    state: "tuple[tuple[str, PredicateValue], ...]" = ()
    """The table's checked lifecycle selector (`check_state_selection`),
    (lifecycle, value) pairs in `state` declaration order: the render holds
    the records selected at its horizon (state-selection.md). Empty when `state` is
    absent. Defaults to empty so a unit built for pure type discrimination
    (never compiled) needs no change; `_build_state_table_plan` always
    passes it explicitly."""
    render: "tuple[tuple[str, SourceRenderElection], ...]" = ()
    """Resolved rendering elections, (source identity, elected form) pairs,
    `decl.render` iteration order; keys gated at plan time
    (`RenderKeyResolves`) against the value form's key domain — the bare
    shorthand against the records category's instant-carrying structural
    columns, a typed election against `prop__<p>` payload columns — plus the
    election's own source-type gate (`DecimalSourceIsDouble` /
    `InstantSourceIsBigint` / `JsonKeysSourceIsVarchar` /
    `DateParseSourceColumn`), and against the table's final projected column
    sources (the windowed-omission / `columns`-selection posture `rename`
    already carries). Empty when `decl.render` is absent — every structural
    instant renders the mode-definitional default `timestamp`, every payload
    column renders verbatim."""
    provenance: "Mapping[str, ColumnProvenance]" = _field(default_factory=dict)
    """Output column name -> its faithfully carried `(records__<kind>,
    source column)` provenance, one entry per `columns` pair
    (`build_carried_provenance`) — every state-table column is a straight
    projection, rename, or cast-back carry, so every column gets an entry.
    Defaults to empty so a direct test construction bypassing the builder
    needs no change; `_build_state_table_plan` always stamps it."""
    author_descriptions: "Mapping[str, str]" = _field(default_factory=dict)
    """Output column name -> author-supplied rendered description, translated
    from `SourceTableDecl.descriptions` (source-identity keys) through
    `columns` (§ `_resolve_state_table_descriptions`). Empty when
    `descriptions` is absent. Defaults to empty so a direct test construction
    bypassing the builder needs no change; `_build_state_table_plan` always
    stamps it."""
    description: str | None = None
    """The declaration's table-level `description`, stamped verbatim
    (`_build_state_table_plan`); None when absent. `_compile_table_spec`
    copies it verbatim onto the compiled `QuerySpec`."""
    kind_labels: "tuple[tuple[str, str], ...]" = ()
    """The resolved (kind, label) map for projected `ref_kind__<p>` column
    values; identity fall-through. Empty when no labels are declared.
    Defaults to empty so a unit built for pure type discrimination (never
    compiled) needs no change; `_build_state_table_plan` always stamps
    it."""


@dataclass(frozen=True)
class SourceJunctionTablePlan:
    """One resolved `junction` table: a declared membership table.

    `columns` is final: the junction naming map applied (`record_id` ->
    `<K>_id`, `joined/left_sim_time` -> `joined_at`/`left_at`,
    `elem__<f>` -> `<f>`, `member__<f>__kind`/`__id` -> `<f>_kind`/`<f>_id`),
    then `columns` / `rename` selection resolved (the owner column always
    present; member pair columns selected independently). Declares no keys
    under declare_keys — the unit carries no keys field.
    """

    name: str
    """Author-verbatim output table name."""
    owner_kind: str
    """The owning kind `<K>`."""
    property: str
    """The membership property `<p>`."""
    source_table: str
    """The sidecar `membership__<K>__<p>` table name (carried verbatim —
    the sidecar owns the name mangling; the plan never re-derives it)."""
    columns: tuple[tuple[str, str], ...]
    """Ordered (source column, output column) pairs — the table's final
    delivered set."""
    edge_surfaces: "tuple[SourceEdgeSurface, ...]"
    """The owner column's entry first, then one per *selected* member
    reference field, sidecar column order."""
    kind_labels: "tuple[tuple[str, str], ...]"
    """The resolved (kind, label) map for projected `member__<f>__kind`
    column values; identity fall-through. Empty when no labels are
    declared."""
    where: "tuple[WhereEntry, ...]" = ()
    """The unit's resolved row predicate, `where` declaration order: owner
    entries read through the parent lookup (doc § The parent lookup),
    element / member entries the membership row itself (row-predicates.md); empty
    when `where` is absent. Defaults to empty so a unit built for pure type
    discrimination (never compiled) needs no change;
    `_build_junction_table_plan` always passes it explicitly."""
    where_matches_no_row: bool = False
    """True when a marked bundle lacks a `where` key (Decision 25): the
    key is dropped from `where` with its notice and the render yields no row.
    False on an unmarked bundle, whose gate refuses such a key."""
    render: "tuple[tuple[str, SourceRenderElection], ...]" = ()
    """Resolved rendering elections over the membership category's interval
    columns (`joined_sim_time` / `left_sim_time`, bare shorthand only) and
    `elem__<f>` scalar payload columns (typed elections only), (source
    identity, elected form) pairs, `decl.render` iteration order — gated the
    same way as `SourceStateTablePlan.render`. Empty when `decl.render` is
    absent."""
    provenance: "Mapping[str, ColumnProvenance]" = _field(default_factory=dict)
    """Output column name -> its faithfully carried `(membership__<K>__<p>,
    source column)` provenance, one entry per `columns` pair
    (`build_carried_provenance`) — every junction column is a straight
    projection, rename, or cast-back carry, so every column gets an entry.
    Defaults to empty so a direct test construction bypassing the builder
    needs no change; `_build_junction_table_plan` always stamps it."""
    author_descriptions: "Mapping[str, str]" = _field(default_factory=dict)
    """Output column name -> author-supplied rendered description, translated
    from `SourceTableDecl.descriptions` (source-identity keys) through
    `columns` (§ `_resolve_junction_table_descriptions`). Empty when
    `descriptions` is absent. Defaults to empty so a direct test construction
    bypassing the builder needs no change; `_build_junction_table_plan`
    always stamps it."""
    description: str | None = None
    """The declaration's table-level `description`, stamped verbatim
    (`_build_junction_table_plan`); None when absent. `_compile_table_spec`
    copies it verbatim onto the compiled `QuerySpec`."""


@dataclass(frozen=True)
class SourcePlan:
    """The resolved source plan: everything `build_source_query_specs(plan)`
    composes from, and nothing else.

    Carries `sidecar` / `fork_path` / `anchor` (the renders' pure inputs);
    carries no Emit and no Election — election facts are baked into the
    units as resolved surfaces.
    Compile is therefore a pure function of the plan. A windowed export
    builds one plan per horizon against the truncated tape's sidecar view
    (`engine.build_windowed_source_query_specs`); the plan itself never
    knows a window.
    """

    sidecar: "Sidecar"
    """The sidecar the plan resolved against (the truncated view's sidecar
    under playback state() — the plan never re-reads the emit)."""
    fork_path: str
    """The sole branch, resolved once via require_single_branch."""
    anchor: "EffectiveAnchor"
    """The resolved wallclock anchor (source requires one)."""
    tables: "tuple[SourceStateTablePlan | SourceJunctionTablePlan, ...]"
    """One unit per `tables` declaration, declaration order."""
    events: "SourceEventLogPlan | None"
    """The event-log unit, or None when no `events` block is declared."""


def _resolve_kind_labels(
    known_kinds: "tuple[str, ...]",
    kind_labels: "dict[str, str] | None",
) -> tuple[tuple[str, str], ...]:
    """Resolve and validate `SourceConfig.kind_labels` against the sidecar's
    whole kind universe.

    Injectivity beyond "two kinds map to one label" (already refused at
    parse time, `SourceConfig.kind_labels_shape`'s distinct-values rule)
    reduces to one residual case here: a label equal to an *unlabeled*
    kind's own verbatim name — two labeled kinds can never collide with each
    other, since their labels are already pairwise distinct.

    Args:
        known_kinds: Every kind with a declared records table in the emit
            (§ `_known_records_kinds`) — the whole kind universe the
            injectivity check ranges over, not just declared sources.
        kind_labels: The declared `SourceConfig.kind_labels` map, or None.

    Returns:
        The resolved (kind, label) pairs, declaration order; empty when
        `kind_labels` is None.

    Raises:
        SourceKindLabelUnknown: A key names no records kind in the sidecar.
        SourceKindLabelCollision: A label equals an unlabeled kind's own
            name.
    """
    if not kind_labels:
        return ()
    known = frozenset(known_kinds)
    for kind in kind_labels:
        if kind not in known:
            raise SourceKindLabelUnknown(f"kind_labels: kind '{kind}' not in this emit")
    labeled = frozenset(kind_labels)
    for label in kind_labels.values():
        if label in known and label not in labeled:
            raise SourceKindLabelCollision(
                f"kind_labels: label '{label}' collides with kind '{label}'"
            )
    return tuple(kind_labels.items())


# ---------------------------------------------------------------------------
# Election resolution: reference/edge surfaces (kind-targeted)
# ---------------------------------------------------------------------------


def _resolve_edge(
    sidecar: "Sidecar",
    election: "Election",
    source_column: str,
    targets: "tuple[str, ...]",
    kind_column: str | None,
) -> SourceEdgeSurface:
    """Resolve one referencing column over its declared targets.

    Args:
        sidecar: The open emit's sidecar.
        election: The resolved election.
        source_column: The referencing column's source identity.
        targets: The column's declared targets, declared order (possibly
            empty).
        kind_column: The column's per-row kind column, or None for a fixed
            reference and the junction owner column.

    Returns:
        The resolved `SourceEdgeSurface`, each target paired with its
        elected surface and typed by `rendered_reference_type`.
    """
    per_kind_surfaces = tuple((kind, election.surface_for(kind)) for kind in targets)
    return SourceEdgeSurface(
        source_column=source_column,
        per_kind_surfaces=per_kind_surfaces,
        kind_column=kind_column,
        rendered_type=rendered_reference_type(sidecar, per_kind_surfaces),
    )


def _member_kind_column(member_id_column: str) -> str:
    """The `member__<f>__kind` sibling of a `member__<f>__id` column.

    Args:
        member_id_column: A `member__<f>__id` membership column name.

    Returns:
        The field's `member__<f>__kind` column name.
    """
    return f"{member_id_column[: -len(_MEMBER_ID_SUFFIX)]}{_MEMBER_KIND_SUFFIX}"


def _resolve_member_field_edge(
    sidecar: "Sidecar", election: "Election", table_name: str, field: str
) -> SourceEdgeSurface:
    """Resolve one membership reference field's id column over its declared
    targets (its `member__<f>__kind` column's `references_kinds`).

    Args:
        sidecar: The open emit's sidecar.
        election: The resolved election.
        table_name: The `membership__<K>__<p>` table.
        field: A reference field of the table (§
            `membership_reference_fields`).

    Returns:
        The resolved `SourceEdgeSurface`, keyed per row on
        `member__<f>__kind`.
    """
    id_column = f"{_MEMBER_PREFIX}{field}{_MEMBER_ID_SUFFIX}"
    targets = column_target_kinds(sidecar, table_name, id_column)
    assert targets is not None, f"reference field {field!r} declares its targets"
    return _resolve_edge(
        sidecar, election, id_column, targets, _member_kind_column(id_column)
    )


def _resolve_reference_prop_edges(
    sidecar: "Sidecar",
    election: "Election",
    source_table: str,
    source_columns: "tuple[str, ...]",
) -> tuple[SourceEdgeSurface, ...]:
    """Resolve every referencing `prop__<p>` column among `source_columns` —
    a state table's projected columns, or a records events source's audited
    properties — over its declared targets: a fixed reference's one kind,
    an any-kind reference's `references_kinds` (possibly empty), keyed per
    row on its `ref_kind__<p>` column.

    Args:
        sidecar: The open emit's sidecar.
        election: The resolved election.
        source_table: The kind's `records__<kind>` table.
        source_columns: The candidate source column names.

    Returns:
        One `SourceEdgeSurface` per referencing column, in `source_columns`
        order.
    """
    specs = {col.name: col for col in sidecar.columns(source_table)}
    edges: list[SourceEdgeSurface] = []
    for src in source_columns:
        if not src.startswith(_PROP_PREFIX):
            continue
        targets = column_target_kinds(sidecar, source_table, src)
        if targets is None:
            continue
        edges.append(
            _resolve_edge(
                sidecar, election, src, targets, specs[src].references_kind_column
            )
        )
    return tuple(edges)


def _resolve_junction_edges(
    sidecar: "Sidecar",
    election: "Election",
    source_table: str,
    owner_kind: str,
    columns: "tuple[tuple[str, str], ...]",
) -> tuple[SourceEdgeSurface, ...]:
    """Resolve a junction table's owner column and every *selected* member
    field over its declared targets.

    Args:
        sidecar: The open emit's sidecar.
        election: The resolved election.
        source_table: The `membership__<K>__<p>` table.
        owner_kind: The owning kind (`<K>`), the owner column's one target.
        columns: The table's final (source, output) column pairs — member
            fields absent here (omitted by `columns` selection) get no edge
            entry.

    Returns:
        The owner column's `SourceEdgeSurface` first, then one per selected
        member reference field, sidecar column order.
    """
    edges = [_resolve_edge(sidecar, election, "record_id", (owner_kind,), None)]
    selected_sources = {src for src, _ in columns}
    for field in membership_reference_fields(sidecar.table(source_table)):
        if f"{_MEMBER_PREFIX}{field}{_MEMBER_ID_SUFFIX}" in selected_sources:
            edges.append(
                _resolve_member_field_edge(sidecar, election, source_table, field)
            )
    return tuple(edges)


# ---------------------------------------------------------------------------
# state table: column resolution (candidate set, `columns`, `rename`)
# ---------------------------------------------------------------------------


def _slice_only_notice(owner_label: str, column_name: str) -> Notice:
    """Build the 'slice-only-column-omitted' notice for one unit x column.

    Args:
        owner_label: The declaring unit's message label (`table '<name>'` /
            `events source #<n>`).
        column_name: The omitted `prop__` column name.

    Returns:
        The rendered Notice.
    """
    return Notice(
        code="slice-only-column-omitted",
        message=(
            f"{owner_label}: column '{column_name}' is temporal_class:"
            " slice_only; omitted from the source export"
        ),
    )


def _state_table_candidate_columns(
    sidecar: "Sidecar",
    kind: str,
    identity_surface: "KeySurface",
    table_name: str,
    notice_sink: "NoticeSink",
) -> tuple[tuple[str, str, bool], ...]:
    """The state render's projectable column set, marking its default set.

    Every source column classifies through the records-column taxonomy:
    mechanism columns (`fork_path`, `record_index` unless it is the elected
    surface, `ref_index__*`) never project; the identity slot (wherever
    `record_id` sits in sidecar order) always does, carrying
    `identity_surface` as its source name and `_IDENTITY_DEFAULT_OUTPUT` as
    its output; `origin` / `origin_number` project only when named
    (verbatim output names); an any-kind `ref_kind__<p>` is in the default
    set with its sibling, output `<p>_kind`; a standalone `presentation_id`
    payload column is absorbed when it *is* the elected surface; slice_only
    columns are omitted with one notice each, an any-kind sibling's
    `ref_kind__<p>` under that sibling's notice.

    Args:
        sidecar: The open emit's sidecar.
        kind: The table's record kind.
        identity_surface: The table's gated elected identity surface.
        table_name: The table's output name, for errors/notices.
        notice_sink: Receiver for slice-only-column-omitted notices.

    Returns:
        (source, output, in the default set) triples, sidecar column order.

    Raises:
        SourceUnclassifiedColumn: A column matches no records-column
            taxonomy role.
    """
    source_table = f"{RECORDS_TABLE_PREFIX}{kind}"
    candidates: list[tuple[str, str, bool]] = []
    for col in sidecar.columns(source_table):
        name = col.name
        role = records_column_role(name)
        if role is None:
            raise SourceUnclassifiedColumn(
                f"table '{table_name}': column '{name}' matches no"
                " records-column taxonomy role"
            )
        if role == "identity":
            if name == "record_id":
                candidates.append((identity_surface, _IDENTITY_DEFAULT_OUTPUT, True))
            elif name in CREATION_SET_COLUMNS:
                # Opt-in identity labels: own names, outside the default set.
                candidates.append((name, name, False))
            elif name.startswith(
                REF_KIND_PREFIX
            ) and not _kind_column_sibling_slice_only(sidecar, kind, name):
                bare = name[len(REF_KIND_PREFIX) :]
                candidates.append((name, f"{bare}{KIND_OUTPUT_SUFFIX}", True))
            continue
        if role == "presentation":
            if identity_surface == "presentation_id":
                continue
            candidates.append((name, name, True))
            continue
        if role == "lifecycle":
            candidates.append((name, _LIFECYCLE_RENAMES.get(name, name), True))
            continue
        # role == "payload"
        if is_slice_only(sidecar, kind, name):
            notice_sink(_slice_only_notice(f"table '{table_name}'", name))
            continue
        candidates.append((name, name[len(_PROP_PREFIX) :], True))
    return tuple(candidates)


def default_column_names(
    sidecar: "Sidecar", kind: str, identity_surface: "KeySurface"
) -> tuple[str, ...]:
    """The `columns` entries that state a kind's default projection.

    Args:
        sidecar: The open emit's sidecar.
        kind: The record kind.
        identity_surface: The kind's elected identity surface, which `columns`
            never names (it always projects).

    Returns:
        Source column names, sidecar column order.

    Raises:
        SourceUnclassifiedColumn: A column matches no records-column taxonomy
            role.
    """
    candidates = _state_table_candidate_columns(
        sidecar, kind, identity_surface, kind, lambda _notice: None
    )
    return tuple(
        source
        for source, _output, default in candidates
        if default and source != identity_surface
    )


def _kind_column_sibling_slice_only(
    sidecar: "Sidecar", kind: str, kind_column: str
) -> bool:
    """Whether a `ref_kind__<p>` column's `prop__<p>` sibling is slice_only.

    Args:
        sidecar: The open emit's sidecar.
        kind: The records kind.
        kind_column: A `ref_kind__<p>` column of the kind's records table.

    Returns:
        True iff the sibling's class is slice_only.
    """
    sibling = ref_sibling_property(kind_column)
    assert sibling is not None, f"{kind_column!r} is a ref_kind__ column"
    return is_slice_only(sidecar, kind, sibling)


def _check_state_column_name(
    name: str,
    identity_surface: "KeySurface",
    all_source_columns: frozenset[str],
    sidecar: "Sidecar",
    kind: str,
    table_name: str,
    *,
    allow_identity: bool,
) -> None:
    """Validate one `columns` / `ignore` / `rename` entry names a state column.

    Args:
        name: The entry's source-column name.
        identity_surface: The table's gated elected identity surface.
        all_source_columns: Every real column name of the kind's records
            table.
        sidecar: The open emit's sidecar.
        kind: The table's record kind.
        table_name: The table's output name, for errors.
        allow_identity: True for `rename` (the identity's rename key is the
            elected surface's contract name); False for `columns` (identity
            is election-governed, never selection-governed); False for
            `ignore` likewise.

    Raises:
        SourceColumnUnresolved: `name` is not a real column, or is
            `record_id` under a non-record_id election.
        SourceColumnNotAddressable: `name` is a mechanism column
            (`fork_path`, `ref_index__*`, `record_index` when not the
            elected surface), or names the elected identity surface while
            `allow_identity` is False.
        SourceSliceOnlyRead: `name` is a slice_only column, or a
            `ref_kind__<p>` beside a slice_only sibling (naming both).
    """
    if name not in all_source_columns:
        raise SourceColumnUnresolved(
            f"table '{table_name}': '{name}' not a column of its source"
        )
    if name == "fork_path" or name.startswith(REF_INDEX_PREFIX):
        raise SourceColumnNotAddressable(
            f"table '{table_name}': '{name}' is not addressable here (a"
            " mechanism column)"
        )
    if name == "record_index" and identity_surface != "record_index":
        raise SourceColumnNotAddressable(
            f"table '{table_name}': '{name}' is not addressable here (a"
            " mechanism column, and not this table's elected identity"
            f" surface '{identity_surface}')"
        )
    if name == identity_surface:
        if allow_identity:
            return
        raise SourceColumnNotAddressable(
            f"table '{table_name}': '{name}' is this table's elected identity"
            " surface; identity is election-governed, not selection-governed"
        )
    if name == "record_id" and identity_surface != "record_id":
        raise SourceColumnUnresolved(
            f"table '{table_name}': 'record_id' is not rendered — this table"
            f" elects '{identity_surface}'"
        )
    if is_slice_only(sidecar, kind, name):
        raise SourceSliceOnlyRead(
            slice_only_refusal_message(table_name, name, "column", kind, name)
        )
    if name.startswith(REF_KIND_PREFIX) and _kind_column_sibling_slice_only(
        sidecar, kind, name
    ):
        raise SourceSliceOnlyRead(
            slice_only_refusal_message(
                table_name,
                name,
                "column",
                kind,
                f"{_PROP_PREFIX}{name[len(REF_KIND_PREFIX) :]}",
            )
        )


def _apply_state_table_columns_decl(
    candidate: tuple[tuple[str, str, bool], ...],
    decl_columns: "tuple[str, ...] | None",
    identity_surface: "KeySurface",
    sidecar: "Sidecar",
    kind: str,
    table_name: str,
    all_source_columns: frozenset[str],
) -> tuple[tuple[str, str], ...]:
    """Narrow the projectable column set to a table's `columns` selection.

    Absent `columns`, the default set projects; present, exactly the named
    projectable columns do. The identity column always projects.

    Args:
        candidate: The table's projectable (source, output, in the default
            set) triples.
        decl_columns: The `tables[].columns` entry, or None.
        identity_surface: The table's gated elected identity surface.
        sidecar: The open emit's sidecar.
        kind: The table's record kind.
        table_name: The table's output name, for errors.
        all_source_columns: Every real column name of the kind's records
            table.

    Returns:
        The projected (source, output) pairs, candidate order.

    Raises:
        SourceColumnUnresolved, SourceColumnNotAddressable,
            SourceSliceOnlyRead: Propagated from `_check_state_column_name`.
    """
    if decl_columns is None:
        return tuple((src, out) for src, out, default in candidate if default)
    for name in decl_columns:
        _check_state_column_name(
            name,
            identity_surface,
            all_source_columns,
            sidecar,
            kind,
            table_name,
            allow_identity=False,
        )
    selected = frozenset(decl_columns)
    return tuple(
        (src, out)
        for src, out, _default in candidate
        if src == identity_surface or src in selected
    )


def _apply_state_table_ignore_decl(
    columns: tuple[tuple[str, str], ...],
    candidate: tuple[tuple[str, str, bool], ...],
    decl_ignore: "tuple[str, ...] | None",
    identity_surface: "KeySurface",
    sidecar: "Sidecar",
    kind: str,
    table_name: str,
    all_source_columns: frozenset[str],
) -> tuple[tuple[str, str], ...]:
    """Remove a state table's `ignore` names from its resolved projection.

    Runs after `_apply_state_table_columns_decl` (the two fields are exclusive
    at parse time, so at most one narrows). Absent `ignore`, `columns` is
    returned unchanged.

    Args:
        columns: The (source, output) pairs after `columns` selection.
        candidate: The table's projectable (source, output, in the default
            set) triples, for the default-membership check.
        decl_ignore: The `tables[].ignore` entry (marked-bundle absent names
            already dropped), or None.
        identity_surface: The table's gated elected identity surface.
        sidecar: The open emit's sidecar.
        kind: The table's record kind.
        table_name: The table's output name, for errors.
        all_source_columns: Every real column name of the kind's records
            table.

    Returns:
        `columns` less every pair whose source is named, order kept.

    Raises:
        SourceColumnUnresolved, SourceColumnNotAddressable,
            SourceSliceOnlyRead: Propagated from `_check_state_column_name`
            (`allow_identity=False`).
        SourceColumnUnresolved: A real, addressable name outside the default
            projection ("not among this table's default columns; ignore
            removes default columns").
    """
    if decl_ignore is None:
        return columns
    default_sources = frozenset(src for src, _out, default in candidate if default)
    for name in decl_ignore:
        _check_state_column_name(
            name,
            identity_surface,
            all_source_columns,
            sidecar,
            kind,
            table_name,
            allow_identity=False,
        )
        if name not in default_sources:
            raise SourceColumnUnresolved(
                f"table '{table_name}': '{name}' is not among this table's"
                " default columns; ignore removes default columns"
            )
    ignored = frozenset(decl_ignore)
    return tuple((src, out) for src, out in columns if src not in ignored)


def _apply_state_table_rename(
    columns: tuple[tuple[str, str], ...],
    rename: "dict[str, str] | None",
    identity_surface: "KeySurface",
    sidecar: "Sidecar",
    kind: str,
    table_name: str,
    all_source_columns: frozenset[str],
) -> tuple[tuple[str, str], ...]:
    """Apply a table's `rename` map to its resolved (post-`columns`) pairs.

    A key already present among `columns`' sources resolves directly (this
    covers the identity slot — its rename key is the elected surface's
    contract name, per the design doc). A key absent from `columns` is
    diagnosed via `_check_state_column_name` (with `allow_identity=True`,
    since a rename *may* name the identity) for a specific error when one
    applies, else a generic "not among this table's projected columns".

    Args:
        columns: The table's (source, output) pairs after `columns` selection.
        rename: The `tables[].rename` map, or None.
        identity_surface: The table's gated elected identity surface.
        sidecar: The open emit's sidecar.
        kind: The table's record kind.
        table_name: The table's output name, for errors.
        all_source_columns: Every real column name of the kind's records
            table.

    Returns:
        The renamed (source, output) pairs, `columns` order.

    Raises:
        SourceColumnUnresolved, SourceColumnNotAddressable,
            SourceSliceOnlyRead: Propagated / raised for an unresolved key.
    """
    if rename is None:
        return columns
    sources = {src for src, _ in columns}
    for key in rename:
        if key in sources:
            continue
        _check_state_column_name(
            key,
            identity_surface,
            all_source_columns,
            sidecar,
            kind,
            table_name,
            allow_identity=True,
        )
        raise SourceColumnUnresolved(
            f"table '{table_name}': '{key}' is not among this table's projected columns"
        )
    return tuple((src, rename.get(src, out)) for src, out in columns)


def _resolve_state_table_descriptions(
    columns: tuple[tuple[str, str], ...],
    descriptions: "dict[str, str] | None",
    identity_surface: "KeySurface",
    sidecar: "Sidecar",
    kind: str,
    table_name: str,
    all_source_columns: frozenset[str],
) -> "Mapping[str, str]":
    """Translate a state table's declared `descriptions` map to output-name keys.

    Gated exactly as `rename` (same key vocabulary and gate point): each key
    must name one of the table's final projected column sources —
    `_check_state_column_name` with `allow_identity=True` (the identity
    slot's rename key, the elected surface's contract name, is equally
    addressable for a description) raises the specific resolution error when
    it does not.

    Args:
        columns: The table's final (source, output) pairs, post `columns` /
            `rename`.
        descriptions: The `tables[].descriptions` entry, or None.
        identity_surface: The table's gated elected identity surface.
        sidecar: The open emit's sidecar.
        kind: The table's record kind.
        table_name: The table's output name, for errors.
        all_source_columns: Every real column name of the kind's records
            table.

    Returns:
        Output column name -> author-supplied prose; empty when
        `descriptions` is None.

    Raises:
        SourceColumnUnresolved, SourceColumnNotAddressable, SourceSliceOnlyRead:
            A `descriptions` key resolves to no projected column.
    """
    sources = frozenset(src for src, _ in columns)
    resolved = _resolve_temporal_key_map(
        descriptions,
        sources,
        table_name,
        lambda key: _check_state_column_name(
            key,
            identity_surface,
            all_source_columns,
            sidecar,
            kind,
            table_name,
            allow_identity=True,
        ),
        lambda key, value: None,
    )
    output_by_source = dict(columns)
    return {output_by_source[key]: value for key, value in resolved}


# ---------------------------------------------------------------------------
# `render`: the unified rendering-election map (shared, state + junction)
# ---------------------------------------------------------------------------


def _verify_render_key_is_instant(key: str, category: str, table_name: str) -> None:
    """Enforce RenderKeyResolves' shorthand-form domain: a bare-literal
    `render` key names an instant-carrying structural column of the table's
    category.

    Args:
        key: The `render` key, already confirmed a projected column source.
        category: The sidecar table category ('records' or 'membership'),
            resolved through the reader's `structural_instant_columns` —
            never a hardcoded list.
        table_name: The table's output name, for the error.

    Raises:
        RenderKeyResolves: `key` is not among the category's instant-carrying
            structural columns.
    """
    if key not in structural_instant_columns(category):
        raise RenderKeyResolves(
            f"table '{table_name}': render key '{key}' is not an"
            f" instant-carrying structural column of category '{category}'"
        )


def _verify_render_key_is_payload(key: str, category: str, table_name: str) -> None:
    """Enforce RenderKeyResolves' typed-form domain: a typed election's
    `render` key names a payload column of the table's category —
    `prop__<p>` on records, `elem__<f>` on membership. Never a structural
    column (so no rendering ever has two spellings) and never a junction
    member-pair column (`member__<f>__kind` / `__id`, outside the
    typed-election key domain — reference identity is key election's
    surface).

    Args:
        key: The `render` key, already confirmed a projected column source.
        category: The sidecar table category ('records' or 'membership').
        table_name: The table's output name, for the error.

    Raises:
        RenderKeyResolves: `key` is not a payload column of `category`.
    """
    prefix = _PROP_PREFIX if category == "records" else _ELEM_PREFIX
    if not key.startswith(prefix):
        raise RenderKeyResolves(
            f"table '{table_name}': render key '{key}' names a typed"
            f" election but is not a payload column of category '{category}'"
            f" (typed elections require a '{prefix}' key)"
        )


def _verify_date_parse_source_varchar(
    key: str, col_types: "Mapping[str, str]", table_name: str
) -> None:
    """Enforce DateParseSourceColumn: a `date_parse` election's key resolves
    to a declared VARCHAR column.

    Args:
        key: The `render` key, already confirmed a projected column source.
        col_types: Every real column of the table's source, name -> declared
            DuckDB type (`_column_types`).
        table_name: The table's output name, for the error.

    Raises:
        DateParseSourceColumn: `key`'s declared type is not VARCHAR.
    """
    sql_type = col_types.get(key)
    if sql_type is None or sql_type.upper() != "VARCHAR":
        got = sql_type if sql_type is not None else "no declared type"
        raise DateParseSourceColumn(
            f"date_parse column '{key}' on table '{table_name}': source must"
            f" be an existing VARCHAR column (got {got})"
        )


#: Per typed-election kind (excluding `date_parse`, whose message shape
#: predates this map and stays its own function, and the partial
#: elections, `check_partial_source_type`): the required declared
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
    key: str, form: str, col_types: "Mapping[str, str]", table_name: str
) -> None:
    """Enforce one typed election's source-type gate (`DecimalSourceIsDouble`
    / `InstantSourceIsBigint` / `JsonKeysSourceIsVarchar`) — the one
    shape every other typed election's gate shares, per
    `_TYPED_ELECTION_SOURCE_GATES`.

    Args:
        key: The `render` key, already confirmed a projected column source.
        form: The election's form name (`decimal` / `instant` /
            `json_keys`), keying `_TYPED_ELECTION_SOURCE_GATES`.
        col_types: Every real column of the table's source, name -> declared
            DuckDB type.
        table_name: The table's output name, for the error.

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
    value: "SourceRenderElection",
    category: str,
    col_types: "Mapping[str, str]",
    table_name: str,
) -> None:
    """Enforce RenderKeyResolves' form-domain check plus the election's own
    source-type gate, for one resolved `render` entry.

    Args:
        key: The `render` key, already confirmed a projected column source.
        value: The parsed election value.
        category: The sidecar table category ('records' or 'membership').
        col_types: Every real column of the table's source, name -> declared
            DuckDB type.
        table_name: The table's output name, for errors.

    Raises:
        RenderKeyResolves: `key` is outside `value`'s form domain.
        DecimalSourceIsDouble, InstantSourceIsBigint,
            DurationSourceIsInteger, BoolParseSourceIsVarchar,
            JsonKeysSourceIsVarchar, DateParseSourceColumn:
            `key`'s declared type fails the election's source-type gate.
    """
    if isinstance(value, str):
        _verify_render_key_is_instant(key, category, table_name)
        return
    _verify_render_key_is_payload(key, category, table_name)
    _verify_typed_election_gate(key, value, col_types, table_name)


def _verify_state_render_election(
    key: str,
    value: "SourceRenderElection",
    sidecar: "Sidecar",
    kind: str,
    col_types: dict[str, str],
    table_name: str,
) -> None:
    """Enforce one `state` table `render` entry's rules: every table's
    (`_verify_render_election`), and that no `json_keys`, `date_parse` or partial
    election reads a reference.

    Args:
        key: The `render` key, already confirmed a projected column source.
        value: The parsed election value.
        sidecar: The open emit's sidecar.
        kind: The table's record kind.
        col_types: Every real column of the kind's records table, name ->
            declared DuckDB type.
        table_name: The table's output name, for errors.

    Raises:
        RenderKeyResolves, DecimalSourceIsDouble, InstantSourceIsBigint,
            DurationSourceIsInteger, BoolParseSourceIsVarchar,
            JsonKeysSourceIsVarchar, DateParseSourceColumn: Propagated from
            `_verify_render_election`; `BoolParseSourceIsVarchar`,
            `JsonKeysSourceIsVarchar` and `DateParseSourceColumn` also when the
            election names a reference.
    """
    source_table = f"{RECORDS_TABLE_PREFIX}{kind}"
    gate_types = election_gate_types(sidecar, source_table, key, value, col_types)
    _verify_render_election(key, value, "records", gate_types, table_name)
    if isinstance(value, PartialElection):
        check_partial_source_not_reference(
            f"render key '{key}' on '{table_name}'", value, sidecar, source_table, key
        )


def _verify_typed_election_gate(
    key: str,
    value: "SourceRenderElection",
    col_types: "Mapping[str, str]",
    table_name: str,
) -> None:
    """Enforce one typed election's own source-type gate.

    Args:
        key: The `render` key, already confirmed in the election's domain.
        value: The parsed typed election (never the bare shorthand).
        col_types: The declaring unit's columns, keyed as its `render` map
            keys them, -> declared DuckDB type.
        table_name: The declaring unit's name, for errors.

    Raises:
        DecimalSourceIsDouble, InstantSourceIsBigint,
            DurationSourceIsInteger, BoolParseSourceIsVarchar,
            JsonKeysSourceIsVarchar, DateParseSourceColumn:
            `key`'s declared type fails the election's source-type gate.
    """
    if isinstance(value, DecimalElection):
        _verify_typed_election_source_type(key, "decimal", col_types, table_name)
    elif isinstance(value, PartialElection):
        check_partial_source_type(
            f"render key '{key}' on '{table_name}'", value, col_types.get(key)
        )
    elif isinstance(value, InstantElection):
        _verify_typed_election_source_type(key, "instant", col_types, table_name)
    elif isinstance(value, JsonKeysElection):
        _verify_typed_election_source_type(key, "json_keys", col_types, table_name)
    else:
        assert isinstance(value, DateParseElection), (
            f"unrecognized render election form for key {key!r}: {value!r}"
        )
        _verify_date_parse_source_varchar(key, col_types, table_name)


def _resolve_temporal_key_map(
    entries: "dict[str, _TemporalMapValue] | None",
    sources: "frozenset[str]",
    table_name: str,
    check_name: "Callable[[str], None]",
    verify: "Callable[[str, _TemporalMapValue], None]",
) -> tuple[tuple[str, "_TemporalMapValue"], ...]:
    """Resolve one declared `render` map to (key, value) pairs, gating each
    key through the shared two-stage check every such map shares: first,
    that it names one of the table's final projected column sources —
    `render` keys are source identities, composing with `rename` exactly as
    a `rename` key does (`check_name` diagnoses the specific reason when it
    does not: a real-but-excluded column under `columns` selection or a
    windowed omission, a mechanism column, or a slice_only
    column; else a generic "not among this table's projected columns",
    `SourceColumnUnresolved` — the windowed omitted-column posture composes
    here for free, since a key naming a column the windowed render omits is
    never in `sources`; an elected source joins this same slice_only
    refusal). Second, the map's own business rule (`verify` —
    `RenderKeyResolves` plus the entry's own source-type gate).

    Args:
        entries: The declared map, or None (no entries).
        sources: The table's final (post-`columns`-selection) column sources.
        table_name: The table's output name, for the generic error.
        check_name: Raises the specific column-resolution error for a key
            not in `sources`; returns silently otherwise (unreachable in
            practice — a resolving key is always excluded only by `columns`
            selection, per this function's own gate).
        verify: Raises the map-specific business-rule error for a
            (key, value) pair already confirmed a projected column source.

    Returns:
        (key, value) pairs, `entries` iteration order; empty when `entries`
        is None.

    Raises:
        SourceColumnUnresolved, SourceColumnNotAddressable, SourceSliceOnlyRead:
            Propagated from `check_name`.
        RenderKeyResolves, DecimalSourceIsDouble, InstantSourceIsBigint,
            DurationSourceIsInteger, BoolParseSourceIsVarchar,
            JsonKeysSourceIsVarchar, DateParseSourceColumn:
            Propagated from `verify`.
    """
    if entries is None:
        return ()
    resolved: list[tuple[str, _TemporalMapValue]] = []
    for key, value in entries.items():
        if key not in sources:
            check_name(key)
            raise SourceColumnUnresolved(
                f"table '{table_name}': '{key}' is not among this table's"
                " projected columns"
            )
        verify(key, value)
        resolved.append((key, value))
    return tuple(resolved)


def _resolve_state_table_render(
    columns: tuple[tuple[str, str], ...],
    render: "dict[str, SourceRenderElection] | None",
    identity_surface: "KeySurface",
    sidecar: "Sidecar",
    kind: str,
    table_name: str,
    all_source_columns: frozenset[str],
    col_types: dict[str, str],
) -> "tuple[tuple[str, SourceRenderElection], ...]":
    """Resolve a `state` table's declared unified `render` map
    (§ `SourceStateTablePlan.render`).

    Args:
        columns: The table's final (source, output) pairs, post `columns` /
            `rename`.
        render: The `tables[].render` entry, or None.
        identity_surface: The table's gated elected identity surface.
        sidecar: The open emit's sidecar.
        kind: The table's record kind.
        table_name: The table's output name, for errors.
        all_source_columns: Every real column name of the kind's records
            table.
        col_types: Every real column of the kind's records table, name ->
            declared DuckDB type.

    Returns:
        The resolved (source identity, elected form) pairs.

    Raises:
        SourceColumnUnresolved, SourceColumnNotAddressable, SourceSliceOnlyRead,
            RenderKeyResolves, DecimalSourceIsDouble, InstantSourceIsBigint,
            DurationSourceIsInteger, BoolParseSourceIsVarchar,
            JsonKeysSourceIsVarchar, DateParseSourceColumn:
            Propagated from `_resolve_temporal_key_map`.
    """
    sources = frozenset(src for src, _ in columns)
    return _resolve_temporal_key_map(
        render,
        sources,
        table_name,
        lambda key: _check_state_column_name(
            key,
            identity_surface,
            all_source_columns,
            sidecar,
            kind,
            table_name,
            allow_identity=False,
        ),
        lambda key, value: _verify_state_render_election(
            key, value, sidecar, kind, col_types, table_name
        ),
    )


# ---------------------------------------------------------------------------
# junction table: column resolution (candidate set, `columns`, `rename`)
# ---------------------------------------------------------------------------


def _split_member_field_name(name: str) -> str:
    """Resolve a `member__<f>__kind` / `member__<f>__id` column to its output name.

    Args:
        name: A `member__` membership-table column name.

    Returns:
        `<f>_kind` / `<f>_id`.
    """
    rest = name[len(_MEMBER_PREFIX) :]
    if rest.endswith(_MEMBER_KIND_SUFFIX):
        return f"{rest[: -len(_MEMBER_KIND_SUFFIX)]}_kind"
    return f"{rest[: -len(_MEMBER_ID_SUFFIX)]}_id"


def _junction_candidate_columns(
    sidecar: "Sidecar", source_table: str, owner_kind: str
) -> tuple[tuple[str, str], ...]:
    """The junction render's default column set, source -> output.

    Args:
        sidecar: The open emit's sidecar.
        source_table: The `membership__<K>__<p>` table name.
        owner_kind: The owning kind (`<K>`), for the `record_id -> <K>_id`
            rename.

    Returns:
        (source, output) pairs in sidecar column order: `fork_path` dropped,
        `record_id -> <K>_id`, `joined/left_sim_time ->
        joined_at`/`left_at`, `join_index` verbatim, `elem__<f> -> <f>`,
        `member__<f>__kind/__id -> <f>_kind`/`<f>_id`.
    """
    pairs: list[tuple[str, str]] = []
    for col in sidecar.columns(source_table):
        name = col.name
        if name == "fork_path":
            continue
        if name == "record_id":
            pairs.append((name, f"{owner_kind}_id"))
        elif name == "joined_sim_time":
            pairs.append((name, "joined_at"))
        elif name == "left_sim_time":
            pairs.append((name, "left_at"))
        elif name == _JOIN_INDEX_COLUMN:
            pairs.append((name, name))
        elif name.startswith(_ELEM_PREFIX):
            pairs.append((name, name[len(_ELEM_PREFIX) :]))
        else:
            pairs.append((name, _split_member_field_name(name)))
    return tuple(pairs)


def _check_junction_column_name(
    name: str,
    all_source_columns: frozenset[str],
    table_name: str,
    *,
    allow_owner: bool,
) -> None:
    """Validate one `columns` / `ignore` / `rename` entry names a junction column.

    Args:
        name: The entry's source-column name.
        all_source_columns: Every real column name of the membership table.
        table_name: The table's output name, for errors.
        allow_owner: True for `rename` (the owner's rename key is its source
            name `record_id`, whatever surface it carries); False for
            `columns` and `ignore` (the owner always projects — not
            selection-governed).

    Raises:
        SourceColumnUnresolved: `name` is not a real column.
        SourceColumnNotAddressable: `name` is `fork_path`, or names the
            owner column while `allow_owner` is False.
    """
    if name not in all_source_columns:
        raise SourceColumnUnresolved(
            f"table '{table_name}': '{name}' not a column of its source"
        )
    if name == "fork_path":
        raise SourceColumnNotAddressable(
            f"table '{table_name}': '{name}' is not addressable here (a"
            " mechanism column)"
        )
    if name == "record_id" and not allow_owner:
        raise SourceColumnNotAddressable(
            f"table '{table_name}': '{name}' is the owner column; it always"
            " projects and is not selection-governed"
        )


def _apply_junction_columns_decl(
    candidate: tuple[tuple[str, str], ...],
    decl_columns: "tuple[str, ...] | None",
    table_name: str,
    all_source_columns: frozenset[str],
) -> tuple[tuple[str, str], ...]:
    """Narrow a junction table's candidate columns to its `columns` selection.

    Args:
        candidate: The table's default (source, output) pairs.
        decl_columns: The `tables[].columns` entry, or None.
        table_name: The table's output name, for errors.
        all_source_columns: Every real column name of the membership table.

    Returns:
        The narrowed pairs, candidate order — the owner column always kept.

    Raises:
        SourceColumnUnresolved, SourceColumnNotAddressable: Propagated.
    """
    if decl_columns is None:
        return candidate
    for name in decl_columns:
        _check_junction_column_name(
            name, all_source_columns, table_name, allow_owner=False
        )
    selected = frozenset(decl_columns)
    return tuple(
        (src, out) for src, out in candidate if src == "record_id" or src in selected
    )


def _apply_junction_ignore_decl(
    columns: tuple[tuple[str, str], ...],
    decl_ignore: "tuple[str, ...] | None",
    table_name: str,
    all_source_columns: frozenset[str],
) -> tuple[tuple[str, str], ...]:
    """Remove a junction table's `ignore` names from its resolved projection.

    Every addressable junction column other than the owner is in the default
    set, so the name check alone gates an entry.

    Args:
        columns: The (source, output) pairs after `columns` selection.
        decl_ignore: The `tables[].ignore` entry (marked-bundle absent names
            already dropped), or None.
        table_name: The table's output name, for errors.
        all_source_columns: Every real column name of the membership table.

    Returns:
        `columns` less every pair whose source is named, order kept.

    Raises:
        SourceColumnUnresolved, SourceColumnNotAddressable: Propagated from
            `_check_junction_column_name` (`allow_owner=False`).
    """
    if decl_ignore is None:
        return columns
    for name in decl_ignore:
        _check_junction_column_name(
            name, all_source_columns, table_name, allow_owner=False
        )
    ignored = frozenset(decl_ignore)
    return tuple((src, out) for src, out in columns if src not in ignored)


def _apply_junction_rename(
    columns: tuple[tuple[str, str], ...],
    rename: "dict[str, str] | None",
    table_name: str,
    all_source_columns: frozenset[str],
) -> tuple[tuple[str, str], ...]:
    """Apply a junction table's `rename` map to its resolved pairs.

    Args:
        columns: The table's (source, output) pairs after `columns` selection.
        rename: The `tables[].rename` map, or None.
        table_name: The table's output name, for errors.
        all_source_columns: Every real column name of the membership table.

    Returns:
        The renamed (source, output) pairs, `columns` order.

    Raises:
        SourceColumnUnresolved, SourceColumnNotAddressable: For an
            unresolved key.
    """
    if rename is None:
        return columns
    sources = {src for src, _ in columns}
    for key in rename:
        if key in sources:
            continue
        _check_junction_column_name(
            key, all_source_columns, table_name, allow_owner=True
        )
        raise SourceColumnUnresolved(
            f"table '{table_name}': '{key}' is not among this table's projected columns"
        )
    return tuple((src, rename.get(src, out)) for src, out in columns)


def _resolve_junction_table_descriptions(
    columns: tuple[tuple[str, str], ...],
    descriptions: "dict[str, str] | None",
    table_name: str,
    all_source_columns: frozenset[str],
) -> "Mapping[str, str]":
    """Translate a junction table's declared `descriptions` map to output-name keys.

    Gated exactly as `rename` (same key vocabulary and gate point):
    `_check_junction_column_name` with `allow_owner=True` (the owner's rename
    key, `record_id`, is equally addressable for a description) raises the
    specific resolution error for an unresolved key.

    Args:
        columns: The table's final (source, output) pairs, post `columns` /
            `rename`.
        descriptions: The `tables[].descriptions` entry, or None.
        table_name: The table's output name, for errors.
        all_source_columns: Every real column name of the membership table.

    Returns:
        Output column name -> author-supplied prose; empty when
        `descriptions` is None.

    Raises:
        SourceColumnUnresolved, SourceColumnNotAddressable: A `descriptions`
            key resolves to no projected column.
    """
    sources = frozenset(src for src, _ in columns)
    resolved = _resolve_temporal_key_map(
        descriptions,
        sources,
        table_name,
        lambda key: _check_junction_column_name(
            key, all_source_columns, table_name, allow_owner=True
        ),
        lambda key, value: None,
    )
    output_by_source = dict(columns)
    return {output_by_source[key]: value for key, value in resolved}


def _resolve_junction_table_render(
    columns: tuple[tuple[str, str], ...],
    render: "dict[str, SourceRenderElection] | None",
    table_name: str,
    all_source_columns: frozenset[str],
    col_types: dict[str, str],
) -> "tuple[tuple[str, SourceRenderElection], ...]":
    """Resolve a `junction` table's declared unified `render` map (§
    `SourceJunctionTablePlan.render`) — the membership category's interval
    columns (`joined_sim_time` / `left_sim_time`, bare shorthand only) and
    the table's `elem__<f>` scalar payload columns (typed elections only).

    Args:
        columns: The table's final (source, output) pairs, post `columns` /
            `rename`.
        render: The `tables[].render` entry, or None.
        table_name: The table's output name, for errors.
        all_source_columns: Every real column name of the membership table.
        col_types: Every real column of the membership table, name ->
            declared DuckDB type.

    Returns:
        The resolved (source identity, elected form) pairs.

    Raises:
        SourceColumnUnresolved, SourceColumnNotAddressable,
            RenderKeyResolves, DecimalSourceIsDouble, InstantSourceIsBigint,
            DurationSourceIsInteger, BoolParseSourceIsVarchar,
            JsonKeysSourceIsVarchar, DateParseSourceColumn:
            Propagated from `_resolve_temporal_key_map`.
    """
    sources = frozenset(src for src, _ in columns)
    return _resolve_temporal_key_map(
        render,
        sources,
        table_name,
        lambda key: _check_junction_column_name(
            key, all_source_columns, table_name, allow_owner=False
        ),
        lambda key, value: _verify_render_election(
            key, value, "membership", col_types, table_name
        ),
    )


# ---------------------------------------------------------------------------
# `where` predicate resolution (the constant-column gate, doc § Source: row
# selection)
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


def _where_not_constant_message(
    label: str, key: str, column: str, temporal_class: str
) -> str:
    """Render one `SourceWhereNotConstant` message, by the gated column's class.

    Args:
        label: The declaring unit's message label.
        key: The `where` key as written.
        column: The column whose class gates the key: the key itself for a
            `prop__<p>` key, its `prop__<p>` sibling for a `ref_kind__<p>`
            key (named beside the key).
        temporal_class: The gating column's class (`tracked` /
            `slice_only`).

    Returns:
        The message text.
    """
    subject = (
        f"where key '{key}' is"
        if column == key
        else f"where key '{key}' follows '{column}', which is"
    )
    if temporal_class == "tracked":
        return (
            f"{label}: {subject} temporal_class: tracked; under a horizon"
            " reconstruction its as-of and current values select different"
            " rows — row selection requires a constant column"
        )
    return (
        f"{label}: {subject} temporal_class: slice_only; its past is"
        " unknowable, so row selection cannot read it"
    )


def _gate_where_key(
    sidecar: "Sidecar",
    subject_kind: str,
    key: str,
    col_types: "Mapping[str, str]",
    label: str,
) -> None:
    """The constant-column gate over one owner-side `where` key (doc § Source:
    row selection): the key names a records column of the subject kind that
    row selection can read (`is_where_key`), and its gating column
    (`where_gate_column`: a `prop__<p>` key itself, a `ref_kind__<p>` key's
    sibling) is `constant`; `origin` / `origin_number` are ungated.

    Args:
        sidecar: The open emit's sidecar.
        subject_kind: The subject kind.
        key: The `where` key as written.
        col_types: Every column of the subject kind's records table ->
            its declared DuckDB type.
        label: The declaring unit's message label.

    Raises:
        SourceWhereColumnUnresolved: The key is not a records column of the
            subject kind, or is one row selection cannot read.
        SourceWhereNotConstant: The gating column is tracked / slice_only.
        TemporalClassUnavailableError: The gating column's class is
            unavailable (C13, reader-owned).
    """
    if key not in col_types or not is_where_key(key):
        raise SourceWhereColumnUnresolved(
            f"{label}: where key '{key}' is not a records column of kind"
            f" '{subject_kind}' that row selection can read"
        )
    gate_column = where_gate_column(key)
    if gate_column is not None:
        temporal_class = sidecar.temporal_class(
            f"{RECORDS_TABLE_PREFIX}{subject_kind}", gate_column
        )
        if temporal_class != "constant":
            raise SourceWhereNotConstant(
                _where_not_constant_message(label, key, gate_column, temporal_class)
            )


def _gate_membership_where_key(membership: "TableSpec", key: str, label: str) -> None:
    """The membership-side gate over one `where` key (row-predicates.md):
    an `elem__<f>` / `member__<f>__kind` / `member__<f>__id` key resolves when
    the membership table carries it; no class gate (a membership row's
    element and member values are fixed for the row's life).

    Args:
        membership: The unit's membership table.
        key: A key `is_membership_row_key` admits.
        label: The declaring unit's message label.

    Raises:
        SourceWhereColumnUnresolved: The membership table lacks the column.
    """
    if all(col.name != key for col in membership.columns):
        raise SourceWhereColumnUnresolved(
            f"{label}: where key '{key}' is not a column of membership table"
            f" '{membership.name}' that row selection can read"
        )


def _resolve_where_selection(
    sidecar: "Sidecar",
    where: "dict[str, PredicateValue]",
    subject_kind: str,
    membership: "TableSpec | None",
    label: str,
    where_path: str,
) -> tuple[WhereEntry, ...]:
    """The constant-column gate (doc § Source: row selection): resolve every
    `where` key as a source column name of the subject kind (`_gate_where_key`)
    — or, on a membership unit, an element / member key as a column of the
    membership table (`_gate_membership_where_key`, row-predicates.md) — and check
    every value (`resolve_where_entry`: castability, the column's declared
    domain on its located table). Declaration entry order.

    Args:
        sidecar: The open emit's sidecar.
        where: The declaration's `where` mapping (present; callers skip the
            call when the field is absent).
        subject_kind: The declared kind, or the owner kind for a membership
            unit.
        membership: The membership unit's table, or None for a records unit.
        label: The declaring unit's message label (`table '<name>'` /
            `events source #<n>`).
        where_path: The `where` mapping's config path
            (`source.tables[<name>].where`,
            `source.events.sources[<i>].where`); a refusal names
            `<where_path>.<key>`.

    Returns:
        The resolved entries, `where` declaration order.

    Raises:
        SourceWhereColumnUnresolved: A key names no records column of the
            subject kind that row selection can read, nor (on a membership
            unit) an element / member column of the membership table.
        SourceWhereNotConstant: An owner key's gating column is tracked /
            slice_only.
        PredicateValueUncastable, PredicateValueOutsideDomain,
            PredicateSelectsNothing: A value fails `check_predicate_value`.
        TemporalClassUnavailableError: A consulted column's class is
            unavailable (C13, reader-owned).
        SidecarStructureError: A consulted column's declared type is not a
            type name.
    """
    records_table = sidecar.table(f"{RECORDS_TABLE_PREFIX}{subject_kind}")
    col_types = _column_types(sidecar, records_table.name)

    entries: list[WhereEntry] = []
    for key, value in where.items():
        location = f"{where_path}.{key}"
        if membership is not None and is_membership_row_key(key):
            _gate_membership_where_key(membership, key, label)
            entries.append(
                resolve_where_entry(
                    sidecar, membership, key, value, "membership", location
                )
            )
            continue
        _gate_where_key(sidecar, subject_kind, key, col_types, label)
        entries.append(
            resolve_where_entry(sidecar, records_table, key, value, "owner", location)
        )
    return tuple(entries)


def _resolve_unit_where(
    sidecar: "Sidecar",
    where: "dict[str, PredicateValue] | None",
    subject_kind: str,
    membership: "TableSpec | None",
    label: str,
    where_path: str,
    notice_sink: "NoticeSink",
) -> tuple[tuple[WhereEntry, ...], bool]:
    """One unit's `where`: an owner key naming a lifecycle's state column
    refused first (`refuse_state_column_where_key`, before the
    creation-constant gate and the absent-key rule), then resolved and
    value-checked (`_resolve_where_selection`), and Decision 25 applied.

    On a marked bundle, a key the table it reads lacks — the membership
    table for an element / member key of a membership unit, the subject
    kind's records table otherwise — is dropped with one
    `column_absent_notice` and the unit's predicate matches no row; on an
    unmarked bundle the gate refuses it as before.

    Args:
        sidecar: The open emit's sidecar.
        where: The declaration's `where` mapping, or None when absent.
        subject_kind: The declared kind, or the owner kind for a membership
            unit.
        membership: The membership unit's table, or None for a records unit.
        label: The declaring unit's message label (`table '<name>'` /
            `events source #<n>`).
        where_path: The `where` mapping's config path.
        notice_sink: Receiver for the absent-column notices.

    Returns:
        (the resolved entries over present keys, `where` declaration order;
        whether the predicate matches no row). `((), False)` when `where` is
        None.

    Raises:
        StateColumnAsWhereKey: An owner key is `prop__state__<L>` of a
            lifecycle the subject kind runs.
        SourceWhereColumnUnresolved, SourceWhereNotConstant,
            PredicateValueUncastable, PredicateValueOutsideDomain,
            PredicateSelectsNothing, TemporalClassUnavailableError,
            ExportError: Propagated from `_resolve_where_selection`.
    """
    if where is None:
        return (), False
    membership_where, owner_where = (
        split_membership_where(where) if membership is not None else ({}, where)
    )
    for key in owner_where:
        refuse_state_column_where_key(sidecar, subject_kind, key, f"{where_path}.{key}")
    records_table = f"{RECORDS_TABLE_PREFIX}{subject_kind}"
    dropped = BundleTableSites(
        sidecar,
        notice_sink,
        label,
        records_table,
        _column_types(sidecar, records_table),
    ).drop(owner_where, "where", MATCHES_NO_ROW)
    if membership is not None:
        dropped |= BundleTableSites(
            sidecar,
            notice_sink,
            label,
            membership.name,
            _column_types(sidecar, membership.name),
        ).drop(membership_where, "where", MATCHES_NO_ROW)
    entries = _resolve_where_selection(
        sidecar,
        {key: value for key, value in where.items() if key not in dropped},
        subject_kind,
        membership,
        label,
        where_path,
    )
    return entries, bool(dropped)


def _resolve_unit_state(
    sidecar: "Sidecar",
    state: "StateSelection | None",
    kind: str,
    label: str,
    location: str,
    notice_sink: "NoticeSink",
) -> tuple[
    tuple[tuple[str, PredicateValue], ...],
    tuple[tuple[str, TypedPredicate], ...],
    bool,
]:
    """One records unit's `state` (a state table or a records events
    source): checked against the lifecycle registry
    (`check_state_selection`), then the absent-key rule applied to each
    entry's `prop__state__<L>` column (selection-spine.md), as `_resolve_unit_where`
    applies it to a `where` key.

    On a marked bundle, an entry whose column the records table lacks is
    dropped with one `column_absent_notice` and the unit matches no row; on
    an unmarked bundle it is refused as an absent `where` key is.

    Args:
        sidecar: The open emit's sidecar.
        state: The declaration's `state` mapping, or None when absent.
        kind: The unit's kind.
        label: The declaring unit's message label (`table '<name>'`,
            `events source #<n>`).
        location: The unit's config path (`source.tables[<name>]`,
            `source.events.sources[<i>]`).
        notice_sink: Receiver for the absent-column notices.

    Returns:
        (the checked entries over present columns, `state` declaration order;
        their typed forms, the events gate's input, same order; whether the
        selector matches no row). `((), (), False)` when `state` is None.

    Raises:
        StateLifecycleUnknown, PredicateValueOutsideDomain,
            PredicateSelectsNothing: Propagated from `check_state_selection`.
        SourceWhereColumnUnresolved: An entry's state column is absent from
            an unmarked bundle.
    """
    if state is None:
        return (), (), False
    typed = check_state_selection(sidecar, kind, state, location)
    records_table = f"{RECORDS_TABLE_PREFIX}{kind}"
    present = _column_types(sidecar, records_table)
    columns = {lifecycle: lifecycle_state_column(lifecycle) for lifecycle in state}
    dropped = BundleTableSites(
        sidecar, notice_sink, label, records_table, present
    ).drop(columns.values(), "state", MATCHES_NO_ROW)
    for lifecycle, column in columns.items():
        if column not in present and column not in dropped:
            raise SourceWhereColumnUnresolved(
                f"{label}: state key '{lifecycle}' reads column '{column}',"
                f" which is not a records column of kind '{kind}'"
            )
    kept = tuple(lifecycle for lifecycle in state if columns[lifecycle] not in dropped)
    return (
        tuple((lifecycle, state[lifecycle]) for lifecycle in kept),
        tuple((lifecycle, typed[lifecycle]) for lifecycle in kept),
        bool(dropped),
    )


# ---------------------------------------------------------------------------
# `tables[]` declaration resolution
# ---------------------------------------------------------------------------


def _build_state_table_plan(
    sidecar: "Sidecar",
    election: Election,
    decl: "SourceTableDecl",
    declare_keys: bool,
    kind_labels: "tuple[tuple[str, str], ...]",
    notice_sink: "NoticeSink",
) -> SourceStateTablePlan:
    """Resolve one `tables[]` records declaration to a `state` table plan.

    Args:
        sidecar: The open emit's sidecar.
        election: The resolved election.
        decl: The declaration (`decl.kind` is not None).
        declare_keys: Whether to resolve `keys` via `resolve_state_table_keys`.
        kind_labels: The resolved `source.kind_labels` map (§
            `_resolve_kind_labels`), carried onto the unit for the render's
            `ref_kind__<p>` values.
        notice_sink: Receiver for slice-only-column-omitted and (marked
            bundle) column-absent notices.

    Returns:
        The resolved `SourceStateTablePlan`.

    Raises:
        SourceTableKindUnknown: The kind has no records table.
        SourceUnclassifiedColumn, SourceColumnUnresolved,
            SourceColumnNotAddressable, SourceSliceOnlyRead: Column
            resolution fails (`columns`, `ignore`, `rename` or
            `descriptions`), including an `ignore` name outside the
            default projection.
        PresentationKeysInvalidError: `declare_keys` and the block is
            present and incoherent.
        StateColumnAsWhereKey, SourceWhereColumnUnresolved,
            SourceWhereNotConstant, PredicateValueUncastable,
            PredicateValueOutsideDomain, PredicateSelectsNothing: `where`
            resolution fails (the constant-column gate).
        StateLifecycleUnknown, PredicateValueOutsideDomain,
            PredicateSelectsNothing, SourceWhereColumnUnresolved: `state`
            resolution fails (`_resolve_unit_state`).
        RenderKeyResolves, DecimalSourceIsDouble, InstantSourceIsBigint,
            DurationSourceIsInteger, BoolParseSourceIsVarchar,
            JsonKeysSourceIsVarchar, DateParseSourceColumn:
            `render` resolution fails.
    """
    assert decl.kind is not None, "a records tables[] declaration carries kind"
    kind = decl.kind
    check_kind_declared(sidecar, f"table '{decl.name}'", kind)
    identity_surface = election.surface_for(kind)

    candidate = _state_table_candidate_columns(
        sidecar, kind, identity_surface, decl.name, notice_sink
    )
    source_table = f"{RECORDS_TABLE_PREFIX}{kind}"
    all_source_columns = frozenset(col.name for col in sidecar.columns(source_table))
    bundle_table = BundleTableSites(
        sidecar, notice_sink, f"table '{decl.name}'", source_table, all_source_columns
    )

    columns = _apply_state_table_columns_decl(
        candidate,
        bundle_table.drop_names(decl.columns, "columns", OMITTED_FROM_OUTPUT),
        identity_surface,
        sidecar,
        kind,
        decl.name,
        all_source_columns,
    )
    columns = _apply_state_table_ignore_decl(
        columns,
        candidate,
        bundle_table.drop_names(decl.ignore, "ignore", OMITTED_FROM_OUTPUT),
        identity_surface,
        sidecar,
        kind,
        decl.name,
        all_source_columns,
    )
    columns = _apply_state_table_rename(
        columns,
        bundle_table.drop_keys(decl.rename, "rename"),
        identity_surface,
        sidecar,
        kind,
        decl.name,
        all_source_columns,
    )
    author_descriptions = _resolve_state_table_descriptions(
        columns,
        bundle_table.drop_keys(decl.descriptions, "descriptions"),
        identity_surface,
        sidecar,
        kind,
        decl.name,
        all_source_columns,
    )

    render = _resolve_state_table_render(
        columns,
        bundle_table.drop_keys(decl.render, "render"),
        identity_surface,
        sidecar,
        kind,
        decl.name,
        all_source_columns,
        _column_types(sidecar, source_table),
    )

    edge_surfaces = _resolve_reference_prop_edges(
        sidecar, election, source_table, tuple(src for src, _ in columns)
    )

    keys = (
        resolve_state_table_keys(sidecar, kind, identity_surface, columns)
        if declare_keys
        else None
    )

    where, where_matches_no_row = _resolve_unit_where(
        sidecar,
        decl.where,
        kind,
        None,
        f"table '{decl.name}'",
        f"source.tables[{decl.name}].where",
        notice_sink,
    )
    state, _typed, state_matches_no_row = _resolve_unit_state(
        sidecar,
        decl.state,
        kind,
        f"table '{decl.name}'",
        f"source.tables[{decl.name}]",
        notice_sink,
    )

    return SourceStateTablePlan(
        name=decl.name,
        kind=kind,
        columns=columns,
        identity_surface=identity_surface,
        edge_surfaces=edge_surfaces,
        keys=keys,
        where=where,
        where_matches_no_row=where_matches_no_row or state_matches_no_row,
        state=state,
        render=render,
        provenance=build_carried_provenance(
            source_table,
            columns,
            kept_keys_by_property(render),
            partial_elections(render),
        ),
        author_descriptions=author_descriptions,
        description=decl.description,
        kind_labels=kind_labels,
    )


def _build_junction_table_plan(
    sidecar: "Sidecar",
    election: Election,
    decl: "SourceTableDecl",
    kind_labels: "tuple[tuple[str, str], ...]",
    notice_sink: "NoticeSink",
) -> SourceJunctionTablePlan:
    """Resolve one `tables[]` membership declaration to a `junction` table plan.

    `decl.where` keys name records columns of the owner kind (the parent
    lookup, doc § Source: row selection) or element / member columns of the
    membership table (row-predicates.md).

    Args:
        sidecar: The open emit's sidecar.
        election: The resolved election.
        decl: The declaration (`decl.membership` is not None).
        kind_labels: The resolved `source.kind_labels` map (§
            `_resolve_kind_labels`), carried onto the unit for the render's
            `member__<f>__kind` values.
        notice_sink: Receiver for (marked bundle) column-absent notices.

    Returns:
        The resolved `SourceJunctionTablePlan`.

    Raises:
        SourceTableMembershipUnknown: The membership reference resolves to
            no sidecar table.
        SourceTableKindUnknown: The owner kind has no records table.
        SourceColumnUnresolved, SourceColumnNotAddressable: Column
            resolution fails (`columns`, `ignore`, `rename` or
            `descriptions`), including an `ignore` naming the owner column.
        SourceWhereColumnUnresolved, SourceWhereNotConstant,
            PredicateValueUncastable, PredicateValueOutsideDomain,
            PredicateSelectsNothing: `where`
            resolution fails (the constant-column gate, applied to the owner
            kind).
        RenderKeyResolves, DecimalSourceIsDouble, InstantSourceIsBigint,
            DurationSourceIsInteger, BoolParseSourceIsVarchar,
            JsonKeysSourceIsVarchar, DateParseSourceColumn:
            `render` resolution fails.
    """
    assert decl.membership is not None, "a membership tables[] declaration carries it"
    owner_kind = decl.membership.kind
    property_name = decl.membership.property
    try:
        source_table = sidecar.membership_table(owner_kind, property_name).name
    except TableNotFoundError as exc:
        raise SourceTableMembershipUnknown(
            f"table '{decl.name}': no membership table for"
            f" ({owner_kind}, {property_name})"
        ) from exc

    label = f"table '{decl.name}'"
    check_kind_declared(sidecar, label, owner_kind)

    candidate = _junction_candidate_columns(sidecar, source_table, owner_kind)
    all_source_columns = frozenset(col.name for col in sidecar.columns(source_table))
    bundle_table = BundleTableSites(
        sidecar, notice_sink, label, source_table, all_source_columns
    )
    columns = _apply_junction_columns_decl(
        candidate,
        bundle_table.drop_names(decl.columns, "columns", OMITTED_FROM_OUTPUT),
        decl.name,
        all_source_columns,
    )
    columns = _apply_junction_ignore_decl(
        columns,
        bundle_table.drop_names(decl.ignore, "ignore", OMITTED_FROM_OUTPUT),
        decl.name,
        all_source_columns,
    )
    columns = _apply_junction_rename(
        columns,
        bundle_table.drop_keys(decl.rename, "rename"),
        decl.name,
        all_source_columns,
    )
    author_descriptions = _resolve_junction_table_descriptions(
        columns,
        bundle_table.drop_keys(decl.descriptions, "descriptions"),
        decl.name,
        all_source_columns,
    )

    edge_surfaces = _resolve_junction_edges(
        sidecar, election, source_table, owner_kind, columns
    )

    render = _resolve_junction_table_render(
        columns,
        bundle_table.drop_keys(decl.render, "render"),
        decl.name,
        all_source_columns,
        _column_types(sidecar, source_table),
    )

    where, where_matches_no_row = _resolve_unit_where(
        sidecar,
        decl.where,
        owner_kind,
        sidecar.table(source_table),
        label,
        f"source.tables[{decl.name}].where",
        notice_sink,
    )

    return SourceJunctionTablePlan(
        name=decl.name,
        owner_kind=owner_kind,
        property=property_name,
        source_table=source_table,
        columns=columns,
        edge_surfaces=edge_surfaces,
        kind_labels=kind_labels,
        where=where,
        where_matches_no_row=where_matches_no_row,
        render=render,
        provenance=build_carried_provenance(
            source_table,
            columns,
            kept_keys_by_property(render),
            partial_elections(render),
        ),
        author_descriptions=author_descriptions,
        description=decl.description,
    )


# ---------------------------------------------------------------------------
# `events` declaration resolution
# ---------------------------------------------------------------------------


def _validate_event_property_name(
    name: str,
    all_bare_names: frozenset[str],
    sidecar: "Sidecar",
    kind: str,
    owner: str,
) -> None:
    """Validate one `only` / `ignore` entry names a real, addressable property.

    Args:
        name: The bare property name.
        all_bare_names: Every real `prop__` bare property name on the kind's
            records table.
        sidecar: The open emit's sidecar.
        kind: The audited kind.
        owner: The declaring events source's message label.

    Raises:
        SourceColumnUnresolved: `name` is not a real property.
        SourceSliceOnlyRead: `name` is a slice_only property.
    """
    if name not in all_bare_names:
        raise SourceColumnUnresolved(f"{owner}: '{name}' not a column of its source")
    prop_col = f"{_PROP_PREFIX}{name}"
    if is_slice_only(sidecar, kind, prop_col):
        raise SourceSliceOnlyRead(
            slice_only_refusal_message(owner, name, "audited property", kind, prop_col)
        )


def _resolve_records_audited_properties(
    sidecar: "Sidecar",
    kind: str,
    only: "tuple[str, ...] | None",
    ignore: "tuple[str, ...] | None",
    owner: str,
    notice_sink: "NoticeSink",
) -> tuple[str, ...]:
    """The audited property set for one records events source.

    Every tracked- and constant-class property, narrowed by `only` or
    widened-by-subtraction via `ignore`. Every slice_only property is
    policy-omitted with one notice.

    Args:
        sidecar: The open emit's sidecar.
        kind: The audited kind.
        only: The source's `only` entry, or None.
        ignore: The source's `ignore` entry, or None.
        owner: The declaring events source's message label.
        notice_sink: Receiver for slice-only-column-omitted notices.

    Returns:
        Bare audited property names, sidecar column-declaration order.

    Raises:
        SourceColumnUnresolved, SourceSliceOnlyRead: An `only` / `ignore`
            entry is unresolved.
        TemporalClassUnavailableError: Propagated.
    """
    source_table = f"{RECORDS_TABLE_PREFIX}{kind}"
    all_bare_set = _scalar_properties(sidecar, source_table)
    candidates: list[str] = []
    for col in sidecar.columns(source_table):
        name = col.name
        if not name.startswith(_PROP_PREFIX):
            continue
        bare = name[len(_PROP_PREFIX) :]
        if is_slice_only(sidecar, kind, name):
            notice_sink(_slice_only_notice(owner, name))
            continue
        candidates.append(bare)

    if only is not None:
        for name in only:
            _validate_event_property_name(name, all_bare_set, sidecar, kind, owner)
        selected = frozenset(only)
        return tuple(c for c in candidates if c in selected)

    if ignore is not None:
        for name in ignore:
            _validate_event_property_name(name, all_bare_set, sidecar, kind, owner)
        excluded = frozenset(ignore)
        return tuple(c for c in candidates if c not in excluded)
    return tuple(candidates)


def _apply_records_property_rename(
    audited: tuple[str, ...],
    rename: "dict[str, str] | None",
    all_bare_names: frozenset[str],
    sidecar: "Sidecar",
    kind: str,
    owner: str,
) -> tuple[tuple[str, str], ...]:
    """Resolve a records source's (bare name, changes output key) pairs via `rename`.

    A key already in the (narrowed) audited set resolves directly. A key
    absent from it is diagnosed via `_validate_event_property_name` for a
    specific error when one applies (not a real property, or a
    slice_only property), else refused as narrowed-away by `only` /
    `ignore` with the same "not a column of its source" message.

    Args:
        audited: The source's resolved (narrowed) audited bare names,
            sidecar column-declaration order.
        rename: The source's `rename` map, or None.
        all_bare_names: Every real `prop__` bare property name of the kind.
        sidecar: The open emit's sidecar.
        kind: The audited kind.
        owner: The declaring events source's message label.

    Returns:
        (bare name, output key) pairs, `audited` order; output key equals
        the bare name absent a rename entry.

    Raises:
        SourceColumnUnresolved: A rename key is not a real property, or is
            excluded by `only` / `ignore`.
        SourceSliceOnlyRead: A rename key names a slice_only
            property.
    """
    if rename is None:
        return tuple((name, name) for name in audited)
    audited_set = frozenset(audited)
    for key in rename:
        if key in audited_set:
            continue
        _validate_event_property_name(key, all_bare_names, sidecar, kind, owner)
        raise SourceColumnUnresolved(f"{owner}: '{key}' not a column of its source")
    return tuple((name, rename.get(name, name)) for name in audited)


def _apply_membership_field_rename(
    audited: tuple[str, ...],
    rename: "dict[str, str] | None",
    owner: str,
) -> tuple[tuple[str, str], ...]:
    """Resolve a membership source's (bare name, output key) pairs via `rename`.

    Args:
        audited: The source's resolved (narrowed) audited bare names —
            `join_index` and the fields — sidecar declaration order.
        rename: The source's `rename` map, or None.
        owner: The declaring events source's message label.

    Returns:
        (bare field name, output key) pairs, `audited` order; output key
        equals the bare name absent a rename entry. A reference field's
        pair expands at render to `<key>_kind` / `<key>_id`.

    Raises:
        SourceColumnUnresolved: A rename key is neither `join_index` nor a
            real field, or is excluded by `only` / `ignore`.
    """
    if rename is None:
        return tuple((name, name) for name in audited)
    audited_set = frozenset(audited)
    for key in rename:
        if key in audited_set:
            continue
        raise SourceColumnUnresolved(f"{owner}: '{key}' not a column of its source")
    return tuple((name, rename.get(name, name)) for name in audited)


def _resolve_event_source_render(
    render: "dict[str, SourceRenderElection] | None",
    audited: tuple[str, ...],
    unaddressable: frozenset[str],
    col_types: dict[str, str],
    owner: str,
    check_name: "Callable[[str], None]",
) -> "tuple[tuple[str, SourceRenderElection], ...]":
    """Resolve one events source's declared `render` map (§
    `SourceEventSourceDecl.render`): each key an audited payload property,
    each value a typed election passing the table sites' source-type gate.

    Args:
        render: The source's `render` map (marked-bundle drops applied), or
            None.
        audited: The source's resolved audited bare names.
        unaddressable: The audited names no value election reaches: a
            reference (its entries render the target's elected key) and a
            membership source's `join_index`.
        col_types: The source's payload properties, bare name -> declared
            DuckDB type.
        owner: The declaring events source's message label.
        check_name: Raises the specific error for a key outside `audited`
            (not a property, or a slice_only one); returns otherwise.

    Returns:
        (bare name, election) pairs, `render` order; empty when absent.

    Raises:
        SourceColumnUnresolved, SourceSliceOnlyRead: A key is not an audited
            property of the source.
        RenderKeyResolves: A key takes the bare shorthand, or names a
            reference or `join_index`.
        DecimalSourceIsDouble, InstantSourceIsBigint,
            DurationSourceIsInteger, BoolParseSourceIsVarchar,
            JsonKeysSourceIsVarchar, DateParseSourceColumn: A
            key's declared type fails its election's gate.
    """
    if render is None:
        return ()
    audited_set = frozenset(audited)
    for key, value in render.items():
        if key not in audited_set:
            check_name(key)
            raise SourceColumnUnresolved(f"{owner}: '{key}' not a column of its source")
        if isinstance(value, str):
            raise RenderKeyResolves(
                f"{owner}: render key '{key}' takes a typed election (instant,"
                " decimal, duration, bool_parse, json_keys or date_parse); the log's"
                " own instant is elected by the events block's render"
            )
        if key in unaddressable:
            raise RenderKeyResolves(
                f"{owner}: render key '{key}' is not a payload property; a"
                " reference renders its target's elected key and join_index its"
                " digits"
            )
        _verify_typed_election_gate(key, value, col_types, owner)
    return tuple(render.items())


def _check_source_changes_key_collision(owner: str, keys: tuple[str, ...]) -> None:
    """Enforce SourceNameCollision over one source's resolved `changes` keys.

    A membership reference field's expanded `<key>_kind` / `<key>_id` pair
    is included in `keys` — the check runs over the final, per-source
    `changes` key surface, never the raw (bare, output-key) pairs.

    Args:
        owner: The declaring events source's message label.
        keys: The source's final `changes` keys, in output order.

    Raises:
        SourceNameCollision: Two keys collide.
    """
    counts: dict[str, int] = {}
    for key in keys:
        counts[key] = counts.get(key, 0) + 1
    duplicates = sorted(k for k, count in counts.items() if count > 1)
    if duplicates:
        raise SourceNameCollision(
            f"{owner}: changes key collision: {duplicates}; resolve via rename"
        )


def _records_changes_keys(
    audited_pairs: "tuple[tuple[str, str], ...]",
    change_edges: "tuple[SourceEdgeSurface, ...]",
) -> tuple[str, ...]:
    """A records source's `changes` key set, any-kind pair expansion applied
    (doc § Source: the event log).

    Args:
        audited_pairs: The resolved (bare property, output key) pairs.
        change_edges: The source's audited referencing columns; an edge with
            a `kind_column` is an any-kind property.

    Returns:
        `<output>` per audited property, followed by `<output>_kind` for an
        any-kind one, `audited_pairs` order.
    """
    any_kind = {
        edge.source_column[len(_PROP_PREFIX) :]
        for edge in change_edges
        if edge.kind_column is not None
    }
    keys: list[str] = []
    for bare, output in audited_pairs:
        keys.append(output)
        if bare in any_kind:
            keys.append(f"{output}{KIND_OUTPUT_SUFFIX}")
    return tuple(keys)


def _membership_audit_names(sidecar: "Sidecar", table_name: str) -> tuple[str, ...]:
    """Every name a membership events source audits, sidecar declaration order.

    `join_index` (the row's key with its owner, declared before every element
    column) and each element-schema field name, bare, first-seen order. An
    element field named `join_index` is listed beside the column, not merged
    into it, so its `changes` key collides (SourceNameCollision).

    Args:
        sidecar: The open emit's sidecar.
        table_name: The `membership__<K>__<p>` table.

    Returns:
        Bare names — a reference field (`member__<f>__kind` / `__id`)
        counted once, at its first-seen column.
    """
    names: list[str] = []
    seen: set[str] = set()
    for col in sidecar.columns(table_name):
        name = col.name
        if name == _JOIN_INDEX_COLUMN:
            names.append(name)
            continue
        if name.startswith(_ELEM_PREFIX):
            field = name[len(_ELEM_PREFIX) :]
        elif name.startswith(_MEMBER_PREFIX) and name.endswith(_MEMBER_KIND_SUFFIX):
            field = name[len(_MEMBER_PREFIX) : -len(_MEMBER_KIND_SUFFIX)]
        elif name.startswith(_MEMBER_PREFIX) and name.endswith(_MEMBER_ID_SUFFIX):
            field = name[len(_MEMBER_PREFIX) : -len(_MEMBER_ID_SUFFIX)]
        else:
            continue
        if field not in seen:
            seen.add(field)
            names.append(field)
    return tuple(names)


def _resolve_membership_audited_fields(
    sidecar: "Sidecar",
    table_name: str,
    only: "tuple[str, ...] | None",
    ignore: "tuple[str, ...] | None",
    owner: str,
) -> tuple[str, ...]:
    """The audited set for one membership events source: `join_index` and
    the element-schema fields (`_membership_audit_names`), narrowed by `only`
    or widened-by-subtraction via `ignore`.

    Args:
        sidecar: The open emit's sidecar.
        table_name: The `membership__<K>__<p>` table.
        only: The source's `only` entry, or None.
        ignore: The source's `ignore` entry, or None.
        owner: The declaring events source's message label.

    Returns:
        Bare audited names, sidecar declaration order.

    Raises:
        SourceColumnUnresolved: An `only` / `ignore` entry names neither
            `join_index` nor a field.
    """
    all_fields = _membership_audit_names(sidecar, table_name)
    all_fields_set = frozenset(all_fields)
    if only is not None:
        for name in only:
            if name not in all_fields_set:
                raise SourceColumnUnresolved(
                    f"{owner}: '{name}' not a column of its source"
                )
        selected = frozenset(only)
        return tuple(f for f in all_fields if f in selected)
    if ignore is not None:
        for name in ignore:
            if name not in all_fields_set:
                raise SourceColumnUnresolved(
                    f"{owner}: '{name}' not a column of its source"
                )
        excluded = frozenset(ignore)
        return tuple(f for f in all_fields if f not in excluded)
    return all_fields


def _membership_changes_keys(
    reference_fields: tuple[str, ...],
    audited_pairs: "tuple[tuple[str, str], ...]",
) -> tuple[str, ...]:
    """A membership source's final `changes` key set, pair-expansion applied.

    Args:
        reference_fields: The source's reference-valued bare field names
            (§ `membership_reference_fields`).
        audited_pairs: The resolved (bare field, output key) pairs.

    Returns:
        `<output>` for a scalar field, `<output>_kind` and `<output>_id`
        for a reference field, `audited_pairs` order.
    """
    keys: list[str] = []
    for field, output in audited_pairs:
        if field in reference_fields:
            keys.append(f"{output}_kind")
            keys.append(f"{output}_id")
        else:
            keys.append(output)
    return tuple(keys)


def _resolve_membership_change_edges(
    sidecar: "Sidecar",
    election: Election,
    table_name: str,
    reference_fields: tuple[str, ...],
    audited_fields: tuple[str, ...],
) -> tuple[SourceEdgeSurface, ...]:
    """Resolve every audited reference field of a membership source over its
    declared targets.

    Args:
        sidecar: The open emit's sidecar.
        election: The resolved election.
        table_name: The `membership__<K>__<p>` table.
        reference_fields: The membership table's reference fields (§
            `membership_reference_fields`).
        audited_fields: The source's resolved audited field set, bare names.

    Returns:
        One `SourceEdgeSurface` per audited reference field, audited-field
        order.
    """
    return tuple(
        _resolve_member_field_edge(sidecar, election, table_name, field)
        for field in audited_fields
        if field in reference_fields
    )


def _resolve_event_source_item_type(
    decl: "SourceEventSourceDecl",
    kind_labels_map: "dict[str, str]",
    kind: str,
    property_name: "str | None",
) -> str:
    """Resolve one events source's item-type: override -> label -> verbatim.

    Args:
        decl: The events source declaration.
        kind_labels_map: The resolved `source.kind_labels` as kind -> label.
        kind: The audited kind (records source) or owner kind `<K>`
            (membership source).
        property_name: The membership property, or None for a records
            source.

    Returns:
        `decl.item_type` verbatim when declared; else the kind's label
        (owner-half-labeled `<label(K)>.<property>` for a membership
        source), or `kind` verbatim when unlabeled.
    """
    if decl.item_type is not None:
        return decl.item_type
    label = kind_labels_map.get(kind, kind)
    if property_name is None:
        return label
    return f"{label}.{property_name}"


def _build_event_source_plan(
    sidecar: "Sidecar",
    election: Election,
    decl: "SourceEventSourceDecl",
    owner: str,
    location: str,
    notice_sink: "NoticeSink",
    kind_labels: "tuple[tuple[str, str], ...]",
) -> "tuple[SourceEventSourcePlan, tuple[tuple[str, SourceRenderElection], ...]]":
    """Resolve one `events.sources[]` declaration to a `SourceEventSourcePlan`
    and its own declared `render` entries.

    `item_surface` is the item kind's elected surface (records: the declared
    kind; membership: the owner kind). `decl.where` keys name records
    columns of the subject kind for both source shapes (records: the
    declared kind; membership: the owner kind; doc § Source: row
    selection).

    Args:
        sidecar: The open emit's sidecar.
        election: The resolved election.
        decl: The events source declaration.
        owner: The declaring source's message label (`events source #<n>`).
        location: The source's config path (`source.events.sources[<i>]`);
            its `where` and `state` refusals name paths under it.
        notice_sink: Receiver for slice-only-column-omitted / (marked
            bundle) column-absent notices.
        kind_labels: The resolved `source.kind_labels` map (§
            `_resolve_kind_labels`) — item-type default resolution and the
            render's `<f>_kind` entry labeling.

    Returns:
        The resolved source, its `render` still empty (the agreement gate
        resolves it), and the source's declared `render` entries
        (`_resolve_event_source_render`).

    Raises:
        SourceTableKindUnknown, SourceTableMembershipUnknown: The kind or
            membership resolves to no sidecar table.
        SourceColumnUnresolved, SourceSliceOnlyRead: An `only` / `ignore` /
            `rename` / `render` entry is unresolved.
        RenderKeyResolves, DecimalSourceIsDouble, InstantSourceIsBigint,
            DurationSourceIsInteger, BoolParseSourceIsVarchar,
            JsonKeysSourceIsVarchar, DateParseSourceColumn: A
            `render` entry fails its election's rules (`_resolve_event_source_render`).
        SourceNameCollision: Two audited properties (or an any-kind
            property's expanded `_kind` name, or a membership pair's
            expanded `_kind` / `_id` names) resolve one `changes` key — a
            records source's key surface including the fixed deactivation
            changeset keys (`DEACTIVATION_CHANGES_KEYS`).
        StateColumnAsWhereKey, SourceWhereColumnUnresolved,
            SourceWhereNotConstant, PredicateValueUncastable,
            PredicateValueOutsideDomain, PredicateSelectsNothing: `where`
            resolution fails (the constant-column gate).
        StateLifecycleUnknown, PredicateValueOutsideDomain,
            PredicateSelectsNothing, SourceWhereColumnUnresolved: a records
            source's `state` resolution fails (`_resolve_unit_state`).
    """
    kind_labels_map = dict(kind_labels)
    where_path = f"{location}.where"
    if decl.kind is not None:
        kind = decl.kind
        check_kind_declared(sidecar, owner, kind)
        source_table = f"{RECORDS_TABLE_PREFIX}{kind}"
        all_bare_names = _scalar_properties(sidecar, source_table)
        bundle_table = BundleTableSites(
            sidecar, notice_sink, owner, source_table, all_bare_names
        )
        audited = _resolve_records_audited_properties(
            sidecar,
            kind,
            bundle_table.drop_names(decl.only, "only", CONTRIBUTES_NO_UPDATE),
            bundle_table.drop_names(decl.ignore, "ignore", CONTRIBUTES_NO_UPDATE),
            owner,
            notice_sink,
        )
        audited_pairs = _apply_records_property_rename(
            audited,
            bundle_table.drop_keys(decl.rename, "rename"),
            all_bare_names,
            sidecar,
            kind,
            owner,
        )
        change_edges = _resolve_reference_prop_edges(
            sidecar,
            election,
            source_table,
            tuple(f"{_PROP_PREFIX}{prop}" for prop in audited),
        )
        # A records source's final `changes`-key surface includes the fixed
        # deactivation changeset keys (doc § The event log — the deactivation
        # changeset): an audited property's output key colliding with the
        # soft-delete pair is refused here, resolvable by renaming the
        # property.
        _check_source_changes_key_collision(
            owner,
            _records_changes_keys(audited_pairs, change_edges)
            + DEACTIVATION_CHANGES_KEYS,
        )
        col_types = _column_types(sidecar, source_table)
        declared_render = _resolve_event_source_render(
            bundle_table.drop_keys(decl.render, "render"),
            audited,
            frozenset(edge.source_column[len(_PROP_PREFIX) :] for edge in change_edges),
            {bare: col_types[f"{_PROP_PREFIX}{bare}"] for bare in audited},
            owner,
            lambda key: _validate_event_property_name(
                key, all_bare_names, sidecar, kind, owner
            ),
        )
        item_type = _resolve_event_source_item_type(decl, kind_labels_map, kind, None)
        where, where_matches_no_row = _resolve_unit_where(
            sidecar, decl.where, kind, None, owner, where_path, notice_sink
        )
        state, state_typed, state_matches_no_row = _resolve_unit_state(
            sidecar, decl.state, kind, owner, location, notice_sink
        )
        return SourceEventSourcePlan(
            item_type=item_type,
            kind=kind,
            property=None,
            audited_properties=audited_pairs,
            kind_labels=kind_labels,
            item_surface=election.surface_for(kind),
            change_edges=change_edges,
            where=where,
            where_matches_no_row=where_matches_no_row or state_matches_no_row,
            state=state,
            state_typed=state_typed,
        ), declared_render

    assert decl.membership is not None, "an events source carries kind or membership"
    owner_kind = decl.membership.kind
    property_name = decl.membership.property
    try:
        table = sidecar.membership_table(owner_kind, property_name)
    except TableNotFoundError as exc:
        raise SourceTableMembershipUnknown(
            f"{owner}: no membership table for ({owner_kind}, {property_name})"
        ) from exc
    table_name = table.name

    check_kind_declared(sidecar, owner, owner_kind)
    bundle_table = BundleTableSites(
        sidecar,
        notice_sink,
        owner,
        table_name,
        frozenset(_membership_audit_names(sidecar, table_name)),
    )
    audited = _resolve_membership_audited_fields(
        sidecar,
        table_name,
        bundle_table.drop_names(decl.only, "only", CONTRIBUTES_NO_UPDATE),
        bundle_table.drop_names(decl.ignore, "ignore", CONTRIBUTES_NO_UPDATE),
        owner,
    )
    audited_pairs = _apply_membership_field_rename(
        audited, bundle_table.drop_keys(decl.rename, "rename"), owner
    )
    reference_fields = membership_reference_fields(table)
    _check_source_changes_key_collision(
        owner, _membership_changes_keys(reference_fields, audited_pairs)
    )
    change_edges = _resolve_membership_change_edges(
        sidecar, election, table_name, reference_fields, audited
    )
    declared_render = _resolve_event_source_render(
        bundle_table.drop_keys(decl.render, "render"),
        audited,
        frozenset((*reference_fields, _JOIN_INDEX_COLUMN)),
        {
            name[len(_ELEM_PREFIX) :]: sql_type
            for name, sql_type in _column_types(sidecar, table_name).items()
            if name.startswith(_ELEM_PREFIX)
        },
        owner,
        lambda key: None,
    )
    where, where_matches_no_row = _resolve_unit_where(
        sidecar, decl.where, owner_kind, table, owner, where_path, notice_sink
    )
    return SourceEventSourcePlan(
        item_type=_resolve_event_source_item_type(
            decl, kind_labels_map, owner_kind, property_name
        ),
        kind=owner_kind,
        property=property_name,
        audited_properties=audited_pairs,
        kind_labels=kind_labels,
        item_surface=election.surface_for(owner_kind),
        change_edges=change_edges,
        where=where,
        where_matches_no_row=where_matches_no_row,
    ), declared_render


def _events_share_item_space(
    a: SourceEventSourcePlan, b: SourceEventSourcePlan
) -> bool:
    """Whether two events sources could double-log one item (doc § Event-source
    disjointness): records sources of one kind, or membership sources of one
    `(kind, property)`; a records source and a membership source never share
    an item space (different grains).

    Args:
        a: One resolved events source.
        b: Another resolved events source.

    Returns:
        True iff `a` and `b` audit one item space.
    """
    return a.property == b.property and a.kind == b.kind


def _disjoint_on_common_key(
    a: "Iterable[tuple[str, TypedPredicate]]",
    b: "Iterable[tuple[str, TypedPredicate]]",
) -> bool:
    """Whether two sources' entries share a key whose two typed forms are
    disjoint by the form rule (`predicates_disjoint`, selection-spine.md — existential
    over common keys: entries the sources do not share never defeat a
    disjointness another common key establishes).

    Args:
        a: One source's (key, typed form) entries.
        b: The other source's entries over the same key space.

    Returns:
        True iff at least one shared key carries disjoint entries.
    """
    b_by_key = dict(b)
    return any(
        key in b_by_key and predicates_disjoint(typed, b_by_key[key])
        for key, typed in a
    )


def _where_typed(
    source: SourceEventSourcePlan, zone: str
) -> list[tuple[str, TypedPredicate]]:
    """A source's `where` entries keyed by their `source_column`.

    Args:
        source: One resolved events source.
        zone: The anchor's zone, the session zone the selection runs in.

    Returns:
        (source column, typed form) per entry, `where` order.
    """
    return [
        (entry.source_column, type_predicate(entry.value, entry.sql_type, zone))
        for entry in source.where
    ]


def _events_sources_disjoint(
    a: SourceEventSourcePlan, b: SourceEventSourcePlan, zone: str
) -> bool:
    """Whether a declared selection disjoins two sources of one item space
    (selection-spine.md): a common `where` column, or (records sources) a common
    `state` lifecycle, whose two entries are disjoint.

    Args:
        a: One resolved events source.
        b: Another resolved events source.
        zone: The anchor's zone (§ `_where_typed`).

    Returns:
        True iff either reading establishes disjointness.
    """
    return _disjoint_on_common_key(
        _where_typed(a, zone), _where_typed(b, zone)
    ) or _disjoint_on_common_key(a.state_typed, b.state_typed)


def _check_events_source_overlap(
    sources: tuple[SourceEventSourcePlan, ...], zone: str
) -> None:
    """Enforce selection-aware disjointness across `events.sources` (doc §
    Event-source disjointness): two sources auditing one item space
    (`_events_share_item_space`) are legal only via a common `where` column
    or a common `state` lifecycle whose entries are disjoint by the form rule
    (`_events_sources_disjoint`). A source whose `where` or `state` matches
    no row (`where_matches_no_row`) logs nothing, so it overlaps no source.

    Args:
        sources: The resolved events sources, declaration order.
        zone: The anchor's zone (§ `_where_typed`).

    Raises:
        SourceEventSourceOverlap: Two sources share an item space that no
            declared selection disjoins; the message names both by their
            1-based declaration number.
    """
    for index, a in enumerate(sources, start=1):
        for b_index, b in enumerate(sources[index:], start=index + 1):
            if not _events_share_item_space(a, b):
                continue
            if a.where_matches_no_row or b.where_matches_no_row:
                continue
            if _events_sources_disjoint(a, b, zone):
                continue
            raise SourceEventSourceOverlap(
                f"events: sources #{index} and #{b_index} overlap on population"
                f" '{a.kind}'; selections"
                " do not establish disjointness: no common `where` column and"
                " no common `state` lifecycle carries disjoint entries"
            )


def _check_item_type_pairwise_distinctness(
    sources: "tuple[SourceEventSourcePlan, ...]",
) -> None:
    """Enforce SourceItemTypeCollision's pairwise sharing rule.

    Two records sources of one kind may share one resolved item-type (a kind
    split across sources by `where`), as may two membership sources of one
    `(kind, property)` (the same shape, extended to the membership grain —
    doc § Event-source disjointness); any other sharing is refused — two
    records sources of different kinds, two membership sources of differing
    `(kind, property)`, or a records source sharing with a membership source
    (its own owner's included).

    Args:
        sources: The resolved events sources, declaration order (1-based
            index = declaration order).

    Raises:
        SourceItemTypeCollision: Two sources illegally share a resolved
            item-type.
    """
    seen: dict[str, tuple[int, SourceEventSourcePlan]] = {}
    for index, source in enumerate(sources, start=1):
        prior = seen.get(source.item_type)
        if prior is None:
            seen[source.item_type] = (index, source)
            continue
        prior_index, prior_source = prior
        legal = (
            source.property == prior_source.property
            and source.kind == prior_source.kind
        )
        if not legal:
            raise SourceItemTypeCollision(
                f"events: sources #{prior_index} and #{index} resolve one"
                f" item_type '{source.item_type}' over two audited item spaces"
            )


def _check_item_type_rendered_name_collision(
    sources: "tuple[SourceEventSourcePlan, ...]",
    known_kinds: "tuple[str, ...]",
    kind_labels_map: "dict[str, str]",
) -> None:
    """Enforce SourceItemTypeCollision's rendered-kind-name clause.

    Ranges over the emit's whole kind universe (every sidecar records
    kind), not just declared sources or labeled kinds — the same range as
    the label injectivity check, for the same reason.

    Args:
        sources: The resolved events sources, declaration order.
        known_kinds: Every kind with a declared records table in the emit.
        kind_labels_map: The resolved `source.kind_labels` as kind -> label.

    Raises:
        SourceItemTypeCollision: A records source's item-type equals
            another kind's rendered name, or a membership source's
            item-type equals any kind's rendered name (its owner's
            included).
    """
    rendered = {kind: kind_labels_map.get(kind, kind) for kind in known_kinds}
    for index, source in enumerate(sources, start=1):
        for kind, name in rendered.items():
            if source.property is None and kind == source.kind:
                continue
            if source.item_type == name:
                raise SourceItemTypeCollision(
                    f"events source #{index}: item_type '{source.item_type}'"
                    f" collides with kind '{kind}'"
                )


def _check_item_type_distinctness(
    sources: "tuple[SourceEventSourcePlan, ...]",
    known_kinds: "tuple[str, ...]",
    kind_labels: "tuple[tuple[str, str], ...]",
) -> None:
    """Enforce the design doc's whole item-type distinctness table.

    No layer outranks another — override, label, and verbatim name are one
    vocabulary that must not contradict itself (design doc).

    Args:
        sources: The resolved events sources, declaration order.
        known_kinds: Every kind with a declared records table in the emit.
        kind_labels: The resolved `source.kind_labels` map.

    Raises:
        SourceItemTypeCollision: Either distinctness clause fails.
    """
    _check_item_type_pairwise_distinctness(sources)
    _check_item_type_rendered_name_collision(sources, known_kinds, dict(kind_labels))


# ---------------------------------------------------------------------------
# ElectionKindConflict: the per-membership render-election agreement gate
# (doc § Event-log and after-image reach)
# ---------------------------------------------------------------------------

_DeclaredTable = SourceStateTablePlan | SourceJunctionTablePlan
"""One resolved declared table, either shape — the `ElectionKindConflict`
gate's declaring-side type, spelled once to keep its several signatures
under the line-length limit."""


def _table_emitted_properties(
    table: "_DeclaredTable",
) -> "tuple[tuple[str, SourceRenderElection | None], ...]":
    """One declared table's emitted payload properties: bare name -> its
    table-level elected form, or None when the table is silent on it (the
    default raw rendering). State table: `prop__<p>` columns of
    `table.columns`; junction table: `elem__<f>` columns (the junction
    render's own name strip — an `elem__<f>` election reaches the log's
    bare field `<f>`).

    Args:
        table: One resolved declared table.

    Returns:
        (bare name, elected form or None) pairs, `table.columns` order.
    """
    prefix = _PROP_PREFIX if isinstance(table, SourceStateTablePlan) else _ELEM_PREFIX
    render_map = dict(table.render)
    return tuple(
        (src[len(prefix) :], render_map.get(src))
        for src, _out in table.columns
        if src.startswith(prefix)
    )


def _table_membership_key(
    table: "_DeclaredTable",
) -> "tuple[str, str | None]":
    """One declared table's `(kind, property)` membership — the same grain
    an events source audits (`SourceEventSourcePlan.kind` / `.property`):
    `(kind, None)` for a state table, `(owner_kind, property)` for a
    junction table.

    Args:
        table: One resolved declared table.

    Returns:
        The membership key.
    """
    if isinstance(table, SourceStateTablePlan):
        return (table.kind, None)
    return (table.owner_kind, table.property)


def _membership_label(kind: str, property_name: "str | None") -> str:
    """A `(kind, property)` membership's message label: `kind` for a records
    membership, `kind.property` for a membership-table membership — the
    same `.` composition the item-type default uses.

    Args:
        kind: The membership's kind.
        property_name: The membership's property, or None for a records
            membership.

    Returns:
        The message label.
    """
    if property_name is None:
        return kind
    return f"{kind}.{property_name}"


def _log_rendered_properties(
    sources: "tuple[SourceEventSourcePlan, ...]",
) -> "dict[tuple[str, str | None], frozenset[str]]":
    """Every `(kind, property)` membership the log renders, to its audited
    bare property/field names — the union across every source sharing that
    membership (`where`-disjoined sources of one kind may audit differing
    property sets).

    Args:
        sources: The event log's resolved sources.

    Returns:
        Membership key -> audited bare names.
    """
    result: dict[tuple[str, str | None], set[str]] = {}
    for source in sources:
        key = (source.kind, source.property)
        bucket = result.setdefault(key, set())
        bucket.update(bare for bare, _output in source.audited_properties)
    return {key: frozenset(names) for key, names in result.items()}


def _group_tables_by_membership(
    tables: "tuple[_DeclaredTable, ...]",
) -> "dict[tuple[str, str | None], list[_DeclaredTable]]":
    """Group the plan's declared tables by `(kind, property)` membership,
    declaration order within each group.

    Args:
        tables: The plan's resolved declared tables, declaration order.

    Returns:
        Membership key -> its declared tables.
    """
    grouped: "dict[tuple[str, str | None], list[_DeclaredTable]]" = {}
    for table in tables:
        grouped.setdefault(_table_membership_key(table), []).append(table)
    return grouped


def _raise_election_kind_conflict(
    bare: str,
    kind_label: str,
    first: "tuple[str, SourceRenderElection | None]",
    second: "tuple[str, SourceRenderElection | None]",
) -> None:
    """Raise ElectionKindConflict for one property's disagreeing pair —
    either the silent-table message shape (one side elects, one is silent)
    or the differing-elections shape (both elect, differently).

    Args:
        bare: The bare property/field name (the message's '{column}').
        kind_label: The membership's message label (`_membership_label`).
        first: (table name, election or None) — the first declared table
            emitting the property, table declaration order.
        second: (table name, election or None) — a later table disagreeing
            with `first`.

    Raises:
        ElectionKindConflict: Always.
    """
    first_name, first_election = first
    second_name, second_election = second
    if first_election is None or second_election is None:
        electing, silent = (
            (first, second) if first_election is not None else (second, first)
        )
        raise ElectionKindConflict(
            f"property '{bare}' of kind '{kind_label}': '{electing[0]}'"
            f" declares a render election and '{silent[0]}' declares none"
        )
    raise ElectionKindConflict(
        f"property '{bare}' of kind '{kind_label}': '{first_name}' and"
        f" '{second_name}' declare conflicting render elections"
    )


def _agreement_form(election: "SourceRenderElection | None") -> object:
    """The form two tables' elections are compared in: equal forms agree.

    Args:
        election: One table's election, or None when it is silent.

    Returns:
        The election itself; for `json_keys` with `keep`, the same election
        whatever order its keys are listed in, since a cell shows them in its
        own order.
    """
    if isinstance(election, JsonKeysElection):
        keys = election.json_keys
        if keys.keep is not None:
            return frozenset(keys.keep), keys.round
    return election


def _resolve_membership_property_election(
    entries: "list[tuple[str, SourceRenderElection | None]]",
    bare: str,
    kind_label: str,
) -> "SourceRenderElection | None":
    """Agreement-gate one `(kind, property)` membership's one audited
    property across every declared table that emits it: unanimous election
    wins; uniform silence is legal (raw codec text); any disagreement —
    differing elections, or an electing table beside a silent one — raises
    `ElectionKindConflict`. Two `keep` lists with the same keys in another
    order agree (`_agreement_form`).

    Args:
        entries: (table name, election or None) pairs, declaration order —
            every declared table that projects this bare property.
        bare: The bare property/field name.
        kind_label: The membership's message label.

    Returns:
        The unanimous election, or None under uniform silence.

    Raises:
        ElectionKindConflict: The declared tables disagree.
    """
    first = entries[0]
    for candidate in entries[1:]:
        if _agreement_form(candidate[1]) != _agreement_form(first[1]):
            _raise_election_kind_conflict(bare, kind_label, first, candidate)
    return first[1]


def _resolve_election_kind_conflicts(
    tables: "tuple[_DeclaredTable, ...]",
    sources: "tuple[SourceEventSourcePlan, ...]",
    declared: "tuple[tuple[str, tuple[tuple[str, SourceRenderElection], ...]], ...]",
) -> "dict[tuple[str, str | None], dict[str, SourceRenderElection]]":
    """Enforce `ElectionKindConflict` and resolve the agreed per-property
    election every log-rendered property carries (doc § Event-log and
    after-image reach). Scoped to properties inside some events source's
    audited set — a property no source audits, or a `(kind, property)`
    membership with neither a declared table nor an electing source, never
    reaches the gate.

    The declaring parties of one property are every declared table that
    emits it (silence asserts raw text) and every source of the membership
    that elects it (a silent source takes what the others agree), tables
    first, in declaration order: one rendering per property across the
    export, so a source's election beside a silent table is refused as an
    electing table beside a silent one is.

    Args:
        tables: The plan's resolved declared tables, declaration order.
        sources: The event log's resolved sources.
        declared: Per source, `sources` order: its message label and its own
            declared `render` entries.

    Returns:
        Per `(kind, property)` membership, the agreed bare-property ->
        election map (a uniformly-silent property carries no entry — raw
        codec text needs none).

    Raises:
        ElectionKindConflict: Two declaring parties of one membership
            disagree on a property the log renders.
    """
    log_rendered = _log_rendered_properties(sources)
    by_membership = _group_tables_by_membership(tables)
    resolved: dict[tuple[str, str | None], dict[str, SourceRenderElection]] = {}
    for membership, rendered_names in log_rendered.items():
        if not rendered_names:
            continue
        per_property: dict[str, list[tuple[str, SourceRenderElection | None]]] = {}
        for table in by_membership.get(membership, []):
            for bare, election in _table_emitted_properties(table):
                if bare in rendered_names:
                    per_property.setdefault(bare, []).append((table.name, election))
        for source, (label, source_entries) in zip(sources, declared, strict=True):
            if (source.kind, source.property) != membership:
                continue
            for bare, election in source_entries:
                per_property.setdefault(bare, []).append((label, election))
        kind_label = _membership_label(*membership)
        agreed: dict[str, SourceRenderElection] = {}
        for bare, entries in per_property.items():
            election = _resolve_membership_property_election(entries, bare, kind_label)
            if election is not None:
                agreed[bare] = election
        if agreed:
            resolved[membership] = agreed
    return resolved


def _source_render_entries(
    source: SourceEventSourcePlan,
    election_map: "dict[tuple[str, str | None], dict[str, SourceRenderElection]]",
) -> "tuple[tuple[str, SourceRenderElection], ...]":
    """One source's resolved log-site render entries (§
    `SourceEventSourcePlan.render`): its membership's agreed election per
    audited bare name, excluding any bare name carrying a change_edge — a
    reference-valued property's `changes` entry always renders through the
    shared edge render (`events._change_edge_render`), never a value
    election.

    Args:
        source: The resolved events source (change_edges already resolved).
        election_map: `_resolve_election_kind_conflicts`'s per-membership
            agreed elections.

    Returns:
        (bare name, elected form) pairs, `audited_properties` order.
    """
    agreed = election_map.get((source.kind, source.property))
    if not agreed:
        return ()
    edged_bare = {
        edge.source_column[len(_PROP_PREFIX) :]
        for edge in source.change_edges
        if edge.source_column.startswith(_PROP_PREFIX)
    }
    return tuple(
        (bare, agreed[bare])
        for bare, _output in source.audited_properties
        if bare in agreed and bare not in edged_bare
    )


_INSTANT_ENGINE_WRITTEN = "lifecycle_entered"
"""The one `engine_written` value the contract defines as an instant (a type's
`prop__entered__<L>`, "the instant" a state was entered): it speaks for an emit
older than the `time` mark."""


def _notify_raw_instants(
    sidecar: "Sidecar",
    log_name: str,
    sources: "tuple[SourceEventSourcePlan, ...]",
    labels: tuple[str, ...],
    tables: "tuple[_DeclaredTable, ...]",
    notice_sink: "NoticeSink",
) -> None:
    """One `instant-written-as-nanoseconds` notice per (source, audited
    property) an emit older than the `time` mark declares an instant
    (`_INSTANT_ENGINE_WRITTEN`) and no election renders, so its `changes`
    entries are raw nanoseconds since the tape began. The notice names the
    setting to add: on the source when no declared table publishes the
    property, else on each table that does (a source's election beside a silent
    table is refused). A marked instant is refused instead
    (`_require_instant_formats`).

    Args:
        sidecar: The open emit's sidecar.
        log_name: The log's output table name.
        sources: The resolved sources, their agreed `render` set.
        labels: Each source's message label, `sources` order.
        tables: The plan's resolved declared tables.
        notice_sink: Receiver for the notices.
    """
    by_membership = _group_tables_by_membership(tables)
    for source, label in zip(sources, labels, strict=True):
        if source.property is not None:
            continue
        instants = {
            column.name[len(_PROP_PREFIX) :]
            for column in sidecar.columns(f"{RECORDS_TABLE_PREFIX}{source.kind}")
            if column.name.startswith(_PROP_PREFIX)
            and column.time is None
            and column.engine_written == _INSTANT_ENGINE_WRITTEN
        }
        rendered = {bare for bare, _election in source.render}
        for bare, _output in source.audited_properties:
            if bare in rendered or bare not in instants:
                continue
            publishing = [
                table.name
                for table in by_membership.get((source.kind, None), [])
                if any(name == bare for name, _e in _table_emitted_properties(table))
            ]
            if publishing:
                names = " and ".join(f"'{name}'" for name in publishing)
                remedy = (
                    f"add render: {{{_PROP_PREFIX}{bare}: {{instant: timestamp}}}}"
                    f" to table {names}"
                )
            else:
                remedy = f"add render: {{{bare}: {{instant: timestamp}}}} to the source"
            notice_sink(
                Notice(
                    code=RAW_NANOSECOND_INSTANT,
                    message=(
                        f"events '{log_name}', {label} (kind '{source.kind}'):"
                        f" property '{bare}' is an instant and no render elects"
                        " it, so its changes entries are raw nanoseconds since"
                        f" the tape began; {remedy}"
                    ),
                )
            )


@dataclass(frozen=True)
class _LogParties:
    """What `_require_instant_formats` reads of an event log."""

    name: str
    """The log's output table name."""
    sources: "tuple[SourceEventSourcePlan, ...]"
    """The resolved sources."""
    labels: tuple[str, ...]
    """Each source's message label, `sources` order."""
    declared: "tuple[tuple[tuple[str, SourceRenderElection], ...], ...]"
    """Each source's own declared `render` entries, `sources` order."""


def _marked_properties(
    sidecar: "Sidecar", kind: str, property_name: str | None
) -> "tuple[str, ...]":
    """The bare names of a `(kind, property)` membership's marked instants.

    Args:
        sidecar: The open emit's sidecar.
        kind: The records or owner kind.
        property_name: The collection property, or None for the kind's records.

    Returns:
        The names, sidecar column order.
    """
    if property_name is None:
        prefix = _PROP_PREFIX
        columns = sidecar.columns(f"{RECORDS_TABLE_PREFIX}{kind}")
    else:
        prefix = _ELEM_PREFIX
        columns = sidecar.membership_table(kind, property_name).columns
    return tuple(
        column.name[len(prefix) :]
        for column in columns
        if column.name.startswith(prefix) and is_marked_instant(column)
    )


def _require_instant_formats(
    sidecar: "Sidecar",
    tables: "tuple[_DeclaredTable, ...]",
    log: _LogParties | None,
) -> None:
    """Enforce InstantFormatMissing over every table and the log at once.

    One line per property, over every table that carries it with no `render`
    entry and the log when it audits it: a log renders a property as its tables
    do, so one setting on those tables mends every place. A property no table
    carries silently gets one line per source that audits it, when no table and
    no source elects it. Runs before the log's agreement gate, which would
    refuse an electing table beside a silent one alone; the line then proposes
    the format the other has, or its election of another kind as it stands.

    Args:
        sidecar: The open emit's sidecar.
        tables: The plan's resolved declared tables.
        log: The event log's parties, or None.

    Raises:
        InstantFormatMissing: Some marked instant ships without a format.
    """
    audited = {} if log is None else _log_rendered_properties(log.sources)
    by_membership = _group_tables_by_membership(tables)
    memberships = dict.fromkeys((*by_membership, *audited))
    lines: list[str] = []
    for kind, property_name in memberships:
        carrying = by_membership.get((kind, property_name), [])
        of_log = (
            []
            if log is None
            else [
                (source, label, dict(declared))
                for source, label, declared in zip(
                    log.sources, log.labels, log.declared, strict=True
                )
                if (source.kind, source.property) == (kind, property_name)
            ]
        )
        prefix = _PROP_PREFIX if property_name is None else _ELEM_PREFIX
        for bare in _marked_properties(sidecar, kind, property_name):
            column = f"{prefix}{bare}"
            emitting = [
                (table, dict(table.columns)[column], dict(table.render).get(column))
                for table in carrying
                if column in dict(table.columns)
            ]
            elections = [
                *(election for _table, _out, election in emitting),
                *(declared.get(bare) for _source, _label, declared in of_log),
            ]
            form = suggested_format(elections, SOURCE_FORMAT)
            logged = bare in audited.get((kind, property_name), ())
            silent = [(table.name, out) for table, out, e in emitting if e is None]
            if silent:
                also = (
                    f", in the changes entries of events '{log.name}' too"
                    if log is not None and logged
                    else ""
                )
                owner = " and ".join(f"table '{name}'" for name, _out in silent)
                taken = next(filter(None, elections), None)
                remedy = (
                    f"give {column} in the render of {owner} the entry it has"
                    " elsewhere in this config, since a log takes one rendering per"
                    " property"
                    if logged and taken is not None and elected_instant(taken) is None
                    else render_step(column, form, owner)
                )
                lines.append(missing_format_line(silent, remedy, also))
            elif logged and log is not None and not any(elections):
                lines += [
                    f"events '{log.name}' property '{bare}': "
                    + render_step(
                        bare,
                        form,
                        f"{label} (kind '{_membership_label(kind, property_name)}')",
                    )
                    for source, label, _declared in of_log
                    if bare in dict(source.audited_properties)
                ]
    refuse_missing_formats(lines, dated=True)


def _resolve_log_item_id_type(
    sidecar: "Sidecar", sources: tuple[SourceEventSourcePlan, ...]
) -> str:
    """Resolve the event log's `item_id` column type: the rendered-type rule
    (`rendered_reference_type`) over every source's `(kind, item_surface)`.

    Args:
        sidecar: The open emit's sidecar.
        sources: The resolved events sources.

    Returns:
        The one surface type every item kind shares, else `'VARCHAR'`.
    """
    return rendered_reference_type(
        sidecar,
        tuple(dict.fromkeys((source.kind, source.item_surface) for source in sources)),
    )


_EVENT_LOG_INSTANT_KEY = "event_sim_time"
"""The event log's one legal `render` key — mode-definitional (design doc §
The event log): the fold's own instant column, before its `occurred_at`
output rename."""


def _resolve_event_log_render(
    render: "dict[str, TemporalRender] | None",
) -> "TemporalRender":
    """Resolve the `events.render` declaration (§ `SourceEventLogPlan.render`).

    Args:
        render: The `SourceEventsDecl.render` map, or None.

    Returns:
        The elected rendering for `event_sim_time`; the mode-definitional
        default `'timestamp'` when `render` is None.

    Raises:
        RenderKeyResolves: `render` names any key other than
            `event_sim_time` (the log's one legal key, mode-definitional).
    """
    if render is None:
        return "timestamp"
    invalid = sorted(set(render) - {_EVENT_LOG_INSTANT_KEY})
    if invalid:
        raise RenderKeyResolves(
            f"events: render key(s) {invalid} not legal; the log's one"
            f" legal key is '{_EVENT_LOG_INSTANT_KEY}'"
        )
    return render[_EVENT_LOG_INSTANT_KEY]


def _build_event_log_plan(
    sidecar: "Sidecar",
    election: Election,
    known_kinds: "tuple[str, ...]",
    decl: "SourceEventsDecl",
    declare_keys: bool,
    notice_sink: "NoticeSink",
    kind_labels: "tuple[tuple[str, str], ...]",
    tables: "tuple[_DeclaredTable, ...]",
    zone: str,
) -> SourceEventLogPlan:
    """Resolve the `events` declaration to a `SourceEventLogPlan`.

    Args:
        sidecar: The open emit's sidecar.
        election: The resolved election.
        known_kinds: Every kind with a declared records table in the emit.
        decl: The `events` declaration.
        declare_keys: Whether the log declares `PRIMARY KEY (id)`. Unlike a
            state table's, the log's key resolves nothing from the emit —
            `id` is true by construction — so it is a constant of the mode.
        notice_sink: Receiver for slice-only-column-omitted and
            instant-written-as-nanoseconds notices.
        kind_labels: The resolved `source.kind_labels` map (§
            `_resolve_kind_labels`), threaded onto every source.
        tables: The plan's resolved declared tables (`tables[]`) — with each
            source's own `render`, the `ElectionKindConflict` agreement
            gate's declaring side.
        zone: The anchor's zone, for the overlap gate.

    Returns:
        The resolved event-log plan.

    Raises:
        SourceTableKindUnknown, SourceTableMembershipUnknown: A source's
            kind or membership resolves to no sidecar table.
        SourceColumnUnresolved, SourceSliceOnlyRead: An `only` / `ignore` /
            `rename` entry is unresolved.
        SourceNameCollision: A source's resolved `changes` keys collide.
        SourceWhereColumnUnresolved, SourceWhereNotConstant,
            PredicateValueUncastable, PredicateValueOutsideDomain,
            PredicateSelectsNothing: A source's `where` resolution fails
            (the constant-column gate).
        SourceEventSourceOverlap: Two sources sharing an item space are not
            disjoined by declared selection (doc §
            Event-source disjointness).
        SourceItemTypeCollision: Two sources illegally share a resolved
            item-type, or a resolved item-type collides with a kind's
            rendered name.
        InstantFormatMissing: A table or the log ships a marked instant without
            a format.
        RenderKeyResolves: `decl.render` names a key other than
            `event_sim_time`, or a source's `render` entry is outside its
            domain (`_resolve_event_source_render`).
        DecimalSourceIsDouble, InstantSourceIsBigint,
            DurationSourceIsInteger, BoolParseSourceIsVarchar,
            JsonKeysSourceIsVarchar, DateParseSourceColumn: A
            source's `render` entry fails its election's source-type gate.
        ElectionKindConflict: Two declaring parties of one `(kind,
            property)` membership — declared tables, electing sources —
            disagree on a render election for a property this log renders
            (doc § Event-log and after-image reach).
    """
    labels = tuple(
        f"events source #{index}" for index in range(1, len(decl.sources) + 1)
    )
    built = tuple(
        _build_event_source_plan(
            sidecar,
            election,
            source_decl,
            label,
            f"source.events.sources[{index}]",
            notice_sink,
            kind_labels,
        )
        for index, (label, source_decl) in enumerate(
            zip(labels, decl.sources, strict=True)
        )
    )
    sources = tuple(source for source, _declared in built)
    _require_instant_formats(
        sidecar,
        tables,
        _LogParties(decl.name, sources, labels, tuple(entries for _, entries in built)),
    )
    _check_events_source_overlap(sources, zone)
    _check_item_type_distinctness(sources, known_kinds, kind_labels)
    election_map = _resolve_election_kind_conflicts(
        tables,
        sources,
        tuple(
            (label, declared)
            for label, (_source, declared) in zip(labels, built, strict=True)
        ),
    )
    sources = tuple(
        replace(source, render=_source_render_entries(source, election_map))
        for source in sources
    )
    _notify_raw_instants(sidecar, decl.name, sources, labels, tables, notice_sink)
    item_id_type = _resolve_log_item_id_type(sidecar, sources)
    kind_values = {
        "item_type": tuple(
            KindValueEntry(
                label=source.item_type,
                source_kind=source.kind,
                author_description=source_decl.description,
            )
            for source, source_decl in zip(sources, decl.sources, strict=True)
        )
    }
    return SourceEventLogPlan(
        name=decl.name,
        sources=sources,
        item_id_type=item_id_type,
        keys=TableKeys(primary_key=("id",), unique=()) if declare_keys else None,
        render=_resolve_event_log_render(decl.render),
        kind_values=kind_values,
    )


# ---------------------------------------------------------------------------
# Collision + reserved-name checks (every resolved output table)
# ---------------------------------------------------------------------------


def _output_units(
    tables: "tuple[SourceStateTablePlan | SourceJunctionTablePlan, ...]",
    events: "SourceEventLogPlan | None",
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Every resolved output table's (name, output columns), tables then log.

    Args:
        tables: The resolved `tables[]` units.
        events: The resolved event-log unit, or None.

    Returns:
        (table name, output column names) pairs, plan order.
    """
    units = [(t.name, tuple(out for _, out in t.columns)) for t in tables]
    if events is not None:
        units.append((events.name, _EVENT_LOG_COLUMNS))
    return tuple(units)


def _check_output_collisions(
    tables: "tuple[SourceStateTablePlan | SourceJunctionTablePlan, ...]",
    events: "SourceEventLogPlan | None",
) -> None:
    """Enforce SourceNameCollision: unique table names, unique columns per table.

    Args:
        tables: The resolved `tables[]` units.
        events: The resolved event-log unit, or None.

    Raises:
        SourceNameCollision: Two output tables share a name, or one table's
            columns share an output name.
    """
    units = _output_units(tables, events)
    name_counts: dict[str, int] = {}
    for name, _ in units:
        name_counts[name] = name_counts.get(name, 0) + 1
    duplicate_names = sorted(n for n, count in name_counts.items() if count > 1)
    if duplicate_names:
        raise SourceNameCollision(
            f"output name collision: {duplicate_names}; resolve via rename"
        )

    for name, columns in units:
        col_counts: dict[str, int] = {}
        for out in columns:
            col_counts[out] = col_counts.get(out, 0) + 1
        duplicate_cols = sorted(n for n, count in col_counts.items() if count > 1)
        if duplicate_cols:
            raise SourceNameCollision(
                f"output name collision in table '{name}': {duplicate_cols};"
                " resolve via rename"
            )


def _check_output_reserved_names(
    tables: "tuple[SourceStateTablePlan | SourceJunctionTablePlan, ...]",
    events: "SourceEventLogPlan | None",
) -> None:
    """Enforce the reserved-name rule over every resolved output table.

    Args:
        tables: The resolved `tables[]` units.
        events: The resolved event-log unit, or None.

    Raises:
        ExportError: A table name is `_export_meta` / `_export_windows`, or a
            column is named `last_mutation_sim_time`.
    """
    for name, columns in _output_units(tables, events):
        if is_reserved_table_name(name):
            raise ExportError(
                f"table '{name}': name is reserved under incremental export"
            )
        for out in columns:
            if out == RESERVED_PRESENTATION_COLUMN_NAME:
                raise ExportError(
                    f"table '{name}': column '{out}' names the reserved"
                    " last_mutation_sim_time column — it is sim-internal"
                    " bookkeeping; deliver its value via the updated_at"
                    " presentation default or a different rename target"
                )
            if is_reserved_column_name(out):
                raise ExportError(
                    f"table '{name}': column '{out}' is reserved under"
                    " incremental export"
                )


# ---------------------------------------------------------------------------
# `declare_keys` resolution
# ---------------------------------------------------------------------------


def resolve_state_table_keys(
    sidecar: "Sidecar",
    kind: str,
    identity_surface: "KeySurface",
    columns: tuple[tuple[str, str], ...],
) -> TableKeys:
    """One state table's declared keys under declare_keys.

    Primary key: the identity column's output name — `columns`' entry
    whose source name is the elected surface's contract column name.
    Unique on `presentation_id`'s output name iff (a) the registry claims
    uniqueness for the kind (its `key(kind)` claim carries a non-None
    `unique_within`) — AND (b) `identity_surface !=
    'presentation_id'` (already the primary key there, not doubly
    declared) AND (c) the `presentation_id` column survives in `columns`
    (absorbed under a presentation_id election, omittable via column
    selection).

    Args:
        sidecar: The plan's sidecar (claims via
            `sidecar.presentation_keys()` — strict-on-read).
        kind: The table's records kind.
        identity_surface: The kind's elected surface.
        columns: The table's final (source, output) pairs — output names
            honor renames.

    Returns:
        The declared keys (primary key always; unique iff claimed).

    Raises:
        PresentationKeysInvalidError: The block is present and incoherent
            (strict accessor, propagated — plan-time, before any output).
    """
    presentation_keys = sidecar.presentation_keys()
    columns_map = dict(columns)
    id_output = columns_map[identity_surface]
    pid_output = columns_map.get("presentation_id")

    claimed = (
        presentation_keys is not None
        and kind in presentation_keys.kinds()
        and presentation_keys.key(kind).unique_within is not None
    )
    unique: tuple[tuple[str, ...], ...] = (
        ((pid_output,),)
        if claimed and pid_output is not None and identity_surface != "presentation_id"
        else ()
    )
    return TableKeys(primary_key=(id_output,), unique=unique)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def build_source_plan(
    emit: "Emit",
    config: "ExportConfig",
    anchor: "EffectiveAnchor",
    election: Election,
    notices: "NoticeSink",
) -> SourcePlan:
    """
    Resolve the declared tables and event log against the open emit.

    Resolves every declaration to its kind, classifies every projected
    column through the records-column taxonomy, resolves column selection /
    renames, stamps each table identity, referencing column and event-log
    item with its kind's elected surface, resolves the audited property set
    per events source, and runs the collision and reserved-name checks over
    all resolved output names.

    Args:
        emit: The open emit (its sidecar is the plan's sole input from it).
        config: The full export config (mode: source).
        anchor: The resolved wallclock anchor (source requires one; the
            caller has already refused a None resolution).
        election: The resolved key-election view.
        notices: Sink for slice_only omissions and other compile notices.

    Returns:
        The resolved plan: one unit per declared table plus the event-log
        unit when declared.

    Raises:
        SourceTableKindUnknown, SourceTableMembershipUnknown: a
            declaration does not resolve in the sidecar.
        SourceColumnUnresolved: a `columns` / `rename` / table `ignore` /
            event `only` / event `ignore` entry names no column / property of
            its source surface.
        SourceColumnNotAddressable: a `columns` / `rename` / table `ignore`
            entry names a mechanism column (table `ignore` also: an identity
            surface or a junction owner column).
        SourceSliceOnlyRead: a `columns` / `rename` / table `ignore` / event
            `only` / event `ignore` entry names a slice_only column.
        SourceEventSourceOverlap: two events sources audit one item space
            that no declared selection disjoins.
        SourceUnclassifiedColumn: a projected records column resolves no
            taxonomy role.
        SourceKindLabelUnknown: a `source.kind_labels` key names no records
            kind in the sidecar.
        SourceKindLabelCollision: a label equals an unlabeled kind's own
            name — kind -> rendered name is not injective.
        SourceItemTypeCollision: two events sources illegally share a
            resolved item-type, or a resolved item-type collides with a
            kind's rendered name.
        InstantFormatMissing: a table or the log ships a column the sidecar
            marks an instant with no election; every such one at once.
        SourceNameCollision: duplicate output table or column names, or a
            source's resolved `changes` keys collide.
        ElectionKindConflict: two declared tables of one `(kind, property)`
            membership disagree on a render election for a property the
            event log renders.
        TemporalClassUnavailableError: a consulted flagged column declares
            no in-enum temporal_class (reader-owned, C13).
        ExportError: reserved output-name violations; the single-branch
            guard (require_single_branch).
        PresentationKeysInvalidError: `declare_keys` is true and the
            sidecar's `presentation_keys` block is present and incoherent.
    """
    sidecar = emit.sidecar
    fork_path = require_single_branch(sidecar)

    source_config = config.source
    assert source_config is not None, "mode='source' guarantees a source section"

    known_kinds = sidecar.record_kinds()
    declare_keys = source_config.declare_keys
    kind_labels = _resolve_kind_labels(known_kinds, source_config.kind_labels)

    tables: list[SourceStateTablePlan | SourceJunctionTablePlan] = []
    for decl in source_config.tables:
        if decl.kind is not None:
            tables.append(
                _build_state_table_plan(
                    sidecar, election, decl, declare_keys, kind_labels, notices
                )
            )
        else:
            tables.append(
                _build_junction_table_plan(
                    sidecar, election, decl, kind_labels, notices
                )
            )
    tables_t = tuple(tables)

    events_plan: SourceEventLogPlan | None = None
    if source_config.events is not None:
        events_plan = _build_event_log_plan(
            sidecar,
            election,
            known_kinds,
            source_config.events,
            declare_keys,
            notices,
            kind_labels,
            tables_t,
            str(anchor.timezone),
        )
    else:
        _require_instant_formats(sidecar, tables_t, None)

    _check_output_collisions(tables_t, events_plan)
    _check_output_reserved_names(tables_t, events_plan)

    return SourcePlan(
        sidecar=sidecar,
        fork_path=fork_path,
        anchor=anchor,
        tables=tables_t,
        events=events_plan,
    )
