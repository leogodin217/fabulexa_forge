"""Event-log render: the polymorphic audit table (`exporters/source/events.py`).

The one render that composes two folds (`build_row_state_events_sql`,
`build_membership_events_sql`) plus lag/diff/JSON machinery no other render
shares — warrants its own module (`docs/sprints/source-declared-tables/spec.md`
§ 3c). `SourceEventSourcePlan` / `SourceEventLogPlan` are produced by
`plan.py` and compiled by `engine.py`.

**`change_edges.source_column` convention**: a records source's audited
reference-valued property uses `prop__<p>` (matching
`exporters.source.plan`'s `_resolve_reference_prop_edges`); a membership
source's audited member reference field uses `member__<f>__id` (matching
`_resolve_member_field_edge`) — the same source-column identities the
plan-builder derives by calling those same functions. An edge's
`kind_column` (`ref_kind__<p>` / `member__<f>__kind`) names the fold column
its per-row join keys on.

Layer-direction invariant: imports the reader (through the derivations
layer, and directly for the membership locator's
`membership_reference_fields`), the derivations layer's two event folds and
its history-value read (`read_history_value`, `election_or_text`),
the reader's staging module (`staged_relation`, the log's arms staged one
at a time), the mode-neutral `exporters.base_relations`
(`apply_base_relations`, each arm's horizon wrap), the mode-neutral
election module (`build_identity_translation_sql`, a
records source's `item_id`), the mode-neutral edge render module
(`build_edge_render`, `UnrenderableSite`), the mode-neutral
`exporters.json_keys` (`kept_keys_by_property`) and
`exporters.selection_spine` (`build_selection_spine_sql`, `WhereEntry` —
the promoted row-selection device `_narrow_fold_by_spine_sql` composes),
`exporters.partial_elections` (`on_unpublishable`, `render_partial_expr`),
`fabulexa_forge.anchor`, `fabulexa_forge._sql` (including the
typed-election rendering authorities and `date_parse_denoted_type` — the
codec-seam dispatch, § doc Event-log and after-image reach), the sibling
`source.plan` module (`SourceEdgeSurface`, TYPE_CHECKING only), the sibling
`source.columns` module (`build_kind_label_expr` — the one labeling
authority, also the junction render's call site), `exporters.query_spec`
(`ColumnProvenance`,
`KindValueEntry`, `TableKeys`, TYPE_CHECKING only), config.models
(`KeySurface`, `TemporalRender`, `SourceRenderElection`, TYPE_CHECKING only, except
the typed-election classes — `DateParseElection` / `InstantElection` /
`DecimalElection` / `JsonKeysElection` / `PartialElection` — imported at
runtime for the election-form dispatch), and stdlib. Never imports
`exporters.dimensional.*` or `exporters.streaming.*`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from dataclasses import field as _field
from functools import partial
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from fabulexa_forge.anchor import EffectiveAnchor, TemporalRender
    from fabulexa_forge.config.models import (
        KeySurface,
        PredicateValue,
        SourceRenderElection,
    )
    from fabulexa_forge.exporters.query_spec import (
        ColumnProvenance,
        KindValueEntry,
        TableKeys,
    )
    from fabulexa_forge.exporters.selection_spine import TypedPredicate
    from fabulexa_forge.exporters.source.plan import SourceEdgeSurface
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge._sql import (
    INSTANT_DENOTED_TYPE,
    cast_to_declared_type,
    date_parse_denoted_type,
    kept_json_text_expr,
    pinned_temporal_text_sql,
    render_date_parse_expr,
    render_decimal_expr,
    render_json_keys_expr,
    sql_literal,
)
from fabulexa_forge.anchor import render_anchor_temporal_expr
from fabulexa_forge.config.models import (
    DateParseElection,
    DecimalElection,
    InstantElection,
    JsonKeysElection,
    PartialElection,
)
from fabulexa_forge.derivations.membership_events import (
    JOIN_INDEX_COLUMN,
    build_membership_events_sql,
)
from fabulexa_forge.derivations.properties import (
    election_or_text,
    read_history_value,
)
from fabulexa_forge.derivations.row_state_events import (
    EVENT_CLASS_DELETE,
    ROW_ORDINAL_COLUMN,
    TIE_ORDINAL_COLUMN,
    build_row_state_events_sql,
)
from fabulexa_forge.exporters.base_relations import apply_base_relations
from fabulexa_forge.exporters.edge_render import (
    EdgeRender,
    UnrenderableSite,
    build_edge_render,
)
from fabulexa_forge.exporters.election import build_identity_translation_sql
from fabulexa_forge.exporters.json_keys import kept_keys_by_property
from fabulexa_forge.exporters.partial_elections import (
    on_unpublishable,
    render_partial_expr,
)
from fabulexa_forge.exporters.selection_spine import (
    WhereEntry,
    build_membership_row_selection_sql,
    build_selection_spine_sql,
    matching_no_row_sql,
    membership_event_semi_join,
)
from fabulexa_forge.exporters.source.columns import (
    KIND_OUTPUT_SUFFIX,
    build_kind_label_expr,
)
from fabulexa_forge.reader.records_columns import RECORDS_TABLE_PREFIX
from fabulexa_forge.reader.sidecar import membership_reference_fields
from fabulexa_forge.reader.staging import (
    StagedRelation,
    staged_reference,
    staged_relation,
)

_PROP_PREFIX = "prop__"
#: The event log's pinned output column set, in order — the log's published
#: contract (`id` is the tape-anchored 1-based event number).
EVENT_LOG_COLUMNS: tuple[str, ...] = (
    "id",
    "item_type",
    "item_id",
    "event",
    "occurred_at",
    "changes",
)
_LOG_PROJECTION = ", ".join(f'"{c}"' for c in EVENT_LOG_COLUMNS)

#: The deactivation changeset's fixed keys — the log's published rendering of
#: a record's end-of-life (doc § The event log — the deactivation changeset).
#: The state render's soft-delete pair under its default output names:
#: mode-definitional, outside the audited property set and outside
#: `only` / `ignore` / `rename` reach. `plan.py` includes both in a records
#: source's `changes`-key collision population (`SourceNameCollision`).
DEACTIVATION_CHANGES_KEYS: tuple[str, str] = ("active", "deactivated_at")


_ELECTION_SOURCE_TYPE: "dict[type, str]" = {
    DecimalElection: "DOUBLE",
    InstantElection: "BIGINT",
    JsonKeysElection: "VARCHAR",
    DateParseElection: "VARCHAR",
}
"""Every typed election's fixed required source type, but the partial
ones' (`duration` takes any integer type, `bool_parse` a VARCHAR; either reads its
column's declared one) — mode-definitional:
the table-render source-type gates (`DecimalSourceIsDouble` /
`InstantSourceIsBigint` / `JsonKeysSourceIsVarchar` /
`DateParseSourceColumn`) already enforce it at plan time on every declared
table carrying the election, so the log site derives the CAST-back type
from the election's own class rather than re-reading the sidecar."""


@dataclass(frozen=True)
class SourceEventSourcePlan:
    """One resolved audited source of the event log: a kind, or one
    `(kind, property)` membership.

    Lives in `exporters/source/events.py` (Phase 2 hand-constructs it in
    tests; a later phase's plan builder produces it).
    """

    item_type: str
    """The RESOLVED item-type: the declaration's `item_type` override,
    else the kind's label (owner-half-labeled `<label(K)>.<property>` for
    a membership source), else the contract identity verbatim (the kind
    name for a records source, '<K>.<property>' for a membership source).
    The dereference key and the order-key component."""
    kind: str
    """The audited kind (records source) or the owner kind `<K>`
    (membership source)."""
    property: "str | None"
    """The membership property, or None for a records source."""
    audited_properties: "tuple[tuple[str, str], ...]"
    """The audited set as (source bare name, changes output key) pairs,
    sidecar column-declaration order — every tracked- and constant-class
    property (slice_only policy-omitted) narrowed
    by only / widened-by-subtraction via ignore, for a records source; for a
    membership source, `join_index` (the membership table declares it
    before every element column) and the element-schema field names, the
    same narrowing selecting among them. Output
    key equals the bare name absent a rename entry. An audited any-kind
    property expands at render to `<key>` / `<key>_kind`; a membership
    reference field to `<key>_kind` / `<key>_id`. Folds keep receiving the
    bare names, never output keys
    (`build_row_state_events_sql` / `build_membership_events_sql`, which
    carries `join_index` whatever the selection)."""
    kind_labels: "tuple[tuple[str, str], ...]"
    """The resolved (kind, label) map threaded to the render for
    `<f>_kind` entry values; identity fall-through for any value not
    listed. Empty when no labels are declared."""
    item_surface: "KeySurface"
    """The item target's elected surface — the audited kind's (records
    source) or the owner kind's (membership source)."""
    change_edges: "tuple[SourceEdgeSurface, ...]"
    """One entry per audited reference-valued property (records source)
    and per audited member reference field (membership source), resolved
    over its declared targets — the elected rendering inside `changes`. `source_column`
    is `prop__<p>` for a records source, `member__<f>__id` for a membership
    source (this module's § docstring convention)."""
    where: "tuple[WhereEntry, ...]" = ()
    """The source's resolved record predicate (doc § Source: row selection;
    the parent lookup for a membership source's owner entries, the
    membership row itself for its element / member entries, row-predicates.md),
    `where` declaration order; empty when `where` is absent — config absence is already
    detected at the decl. Narrows the fold's records/intervals
    (`_build_records_arm_sql` / `_build_membership_arm_sql`) and feeds the
    plan-time selection-aware overlap gate's typed-value comparison."""
    where_matches_no_row: bool = False
    """True when a marked bundle lacks a `where` key or a `state` entry's
    `prop__state__<L>` column (Decision 25, selection-spine.md): the key is dropped
    with its notice, the source logs no event, and the overlap gate counts
    it disjoint from every source."""
    state: "tuple[tuple[str, PredicateValue], ...]" = ()
    """A records source's checked `state` entries over present columns,
    `state` declaration order; empty when `state` is absent. The fold's
    selection (`_build_records_arm_sql`): the source logs a record's events
    while it is selected, `create` on entering, `destroy` on leaving (doc
    § 6)."""
    state_typed: "tuple[tuple[str, TypedPredicate], ...]" = ()
    """The same entries' typed forms, same order — the overlap gate's input
    beside `where`'s (selection-spine.md)."""
    render: "tuple[tuple[str, SourceRenderElection], ...]" = ()
    """The source's resolved log-site render entries (doc § Event-log and
    after-image reach): bare audited name -> the `(kind, property)`
    membership's agreed election, resolved by the plan builder's
    `ElectionKindConflict` agreement gate over every declared table emitting
    that property and every source of the membership electing it in its own
    `render`. Excludes any bare name carrying a `change_edges` entry —
    a reference-valued property's `changes` entry always renders through
    the shared edge render, never a value election. Empty when the membership
    carries no agreed election (every declaring party silent, or none
    declared) — every entry renders raw codec text."""


@dataclass(frozen=True)
class SourceEventLogPlan:
    """The resolved event log: one polymorphic audit table."""

    name: str
    """Author-verbatim output table name."""
    sources: "tuple[SourceEventSourcePlan, ...]"
    """Declaration order; item spaces pairwise-disjoint (validated by the
    plan builder, not by this render)."""
    item_id_type: str
    """The rendered-type rule's verdict (`rendered_reference_type`) over
    every source's `(kind, item_surface)`: the one surface type every item
    kind shares, else 'VARCHAR'."""
    keys: "TableKeys | None"
    """The log's declared keys: `PRIMARY KEY (id)` under `declare_keys`,
    None when it is off. A constant of the mode — `id` is true by
    construction, so there is nothing to resolve from the emit."""
    render: "TemporalRender" = "timestamp"
    """The elected rendering for the log's one instant column
    (`event_sim_time` -> `occurred_at`), resolved from `SourceEventsDecl.render`
    at plan time (`RenderKeyIsInstantColumn` — the log's one legal key is
    `event_sim_time`, mode-definitional). The mode-definitional default
    `'timestamp'` when `render` is absent."""
    provenance: "Mapping[str, ColumnProvenance]" = _field(default_factory=dict)
    """Always empty: every log column (`id`, `item_type`, `item_id`, `event`,
    `occurred_at`, `changes`) is computed, not a single-source carry. Present
    for shape uniformity with the other plan units' `QuerySpec.provenance`
    copy."""
    kind_values: "Mapping[str, tuple[KindValueEntry, ...]]" = _field(
        default_factory=dict
    )
    """`item_type` -> one `KindValueEntry` per source, `sources` order — the
    resolved (post-`kind_labels`) item-type label and the source's raw
    `kind`. Defaults to empty so a direct test construction bypassing the
    builder needs no change; `_build_event_log_plan` always stamps it."""


# ---------------------------------------------------------------------------
# `changes` JSON object construction
# ---------------------------------------------------------------------------


def _json_key_literal(key: str) -> str:
    """The SQL string literal for one JSON object key, pre-escaped.

    Keys are compile-time Python strings (audited property / membership
    field bare names), so escaping happens once in Python via `json.dumps`
    rather than at SQL-evaluation time.

    Args:
        key: The bare JSON key.

    Returns:
        A SQL string literal rendering `"<escaped-key>"` (JSON-quoted).
    """
    return sql_literal(json.dumps(key))


def _json_value_sql(value_expr: str) -> str:
    """The runtime JSON-encoded rendering of one VARCHAR value expression.

    Uses DuckDB's `to_json` for proper JSON string escaping (quotes,
    backslashes, control characters); `to_json(NULL)` returns SQL NULL, so
    it is coalesced to the JSON `null` token.

    Args:
        value_expr: A VARCHAR-typed SQL expression (a fold after-image
            value, translated or verbatim).

    Returns:
        A VARCHAR SQL expression rendering the JSON-encoded value.
    """
    return f"COALESCE(to_json({value_expr}), 'null')"


def _json_pair_fragment_sql(key: str, old_value_expr: str, new_value_expr: str) -> str:
    """One `"<key>":[old,new]` JSON fragment, values JSON-encoded at runtime.

    Args:
        key: The bare JSON key (compile-time constant).
        old_value_expr: The VARCHAR SQL expression for the pair's old value.
        new_value_expr: The VARCHAR SQL expression for the pair's new value.

    Returns:
        A VARCHAR SQL expression rendering `"<key>":[<old>,<new>]`.
    """
    return (
        f"{_json_key_literal(key)} || ':[' || {_json_value_sql(old_value_expr)}"
        f" || ',' || {_json_value_sql(new_value_expr)} || ']'"
    )


def build_changes_object_expr(
    entries: "tuple[tuple[str, str, str], ...]",
) -> str:
    """The deterministic JSON-object SQL expression for one `changes` cell.

    Mode-owned SQL: builds a VARCHAR expression rendering
    `{"<key>": [old, new], ...}` from (key, old_value_expr, new_value_expr)
    triples, in the given order — entry inclusion (the update diff) is the
    caller's CASE concern; this owns
    only object construction: JSON string escaping of keys and of the
    VARCHAR value expressions, `null` for SQL NULL, `{}` for an empty
    tuple. Never the conformance codec.

    Args:
        entries: (JSON key, old-value SQL expr, new-value SQL expr)
            triples, output order. Value exprs are VARCHAR-typed (the
            folds' after-image strings, already rendered).

    Returns:
        A VARCHAR-typed SQL expression.
    """
    if not entries:
        return "'{}'"
    fragments = [
        _json_pair_fragment_sql(key, old_expr, new_expr)
        for key, old_expr, new_expr in entries
    ]
    return "'{' || " + " || ',' || ".join(fragments) + " || '}'"


@dataclass(frozen=True)
class _ChangesGroup:
    """One audited property's (or membership field's) `changes` entries,
    which appear and drop together: one entry for a scalar, the `<p>` /
    `<p>_kind` pair for an any-kind property, the `<f>_kind` / `<f>_id`
    pair for a membership reference field (doc § Source: the event log)."""

    raw: "tuple[tuple[str, str], ...]"
    """(raw old-value SQL expr, raw new-value SQL expr) per half — the
    values entry inclusion decides on, never the rendered text; under
    `json_keys.keep`, the kept text of the raw values (unrounded)."""
    entries: "tuple[tuple[str, str, str], ...]"
    """(JSON key, output old-value SQL expr, output new-value SQL expr) per
    entry, output order."""


def _build_filtered_changes_expr(
    groups: "tuple[_ChangesGroup, ...]", omit_condition: "Callable[[str, str], str]"
) -> str:
    """A `changes` expression whose groups drop when every raw half meets
    `omit_condition`, in the given order.

    Per group, a CASE evaluates to the group's comma-joined fragments or
    SQL NULL; the surviving fragments are filtered (`list_filter`) and
    comma-joined (`array_to_string`).

    Args:
        groups: The audited groups, output order.
        omit_condition: Renders one raw half's omission test from its
            (raw old, raw new) SQL exprs; a group drops when every half's
            test holds.

    Returns:
        A VARCHAR-typed SQL expression; `'{}'` when every group drops (or
        `groups` is empty).
    """
    if not groups:
        return "'{}'"
    cases = []
    for group in groups:
        omitted = " AND ".join(omit_condition(old, new) for old, new in group.raw)
        fragments = " || ',' || ".join(
            _json_pair_fragment_sql(key, old_expr, new_expr)
            for key, old_expr, new_expr in group.entries
        )
        cases.append(f"CASE WHEN {omitted} THEN NULL ELSE {fragments} END")
    array_sql = "[" + ", ".join(cases) + "]"
    filtered_sql = f"list_filter({array_sql}, x -> x IS NOT NULL)"
    return f"'{{' || COALESCE(array_to_string({filtered_sql}, ','), '') || '}}'"


def _unchanged_condition(old_expr: str, new_expr: str) -> str:
    """An update's omission test for one raw half: old equals new."""
    return f"({old_expr}) IS NOT DISTINCT FROM ({new_expr})"


def _new_null_condition(_old_expr: str, new_expr: str) -> str:
    """A create's omission test for one raw half: the new value is NULL."""
    return f"({new_expr}) IS NULL"


def _old_null_condition(old_expr: str, _new_expr: str) -> str:
    """A destroy's omission test for one raw half: the old value is NULL."""
    return f"({old_expr}) IS NULL"


def _null_pair_condition(old_expr: str, new_expr: str) -> str:
    """A membership join's or leave's omission test for one raw half: the
    row's own value is NULL (`[null, null]` on either op)."""
    return f"({old_expr}) IS NULL AND ({new_expr}) IS NULL"


def _build_diff_changes_expr(groups: "tuple[_ChangesGroup, ...]") -> str:
    """The update-diff `changes` expression: only groups with a raw half
    whose old value differs from its new value (source.md § The event log: an
    any-kind pair is one audited property, carried whole when either half
    differs).

    Changeset membership is a raw-value fact (doc § Event-log and
    after-image reach): the comparison always runs over the raw, unrendered
    after-image pair, never the elected text — how a value is presented can
    never suppress or renumber a row (two raw values rounding to one
    decimal text still emit the `u` row, an equal-looking pair). A property
    under `json_keys.keep` compares its kept text, because `keep` decides
    what the column contains: a write to a left-out key is no change. The
    surviving fragments render the *output* pairs, which carry the
    property's elected text when one applies.

    Args:
        groups: The audited groups, output order.

    Returns:
        A VARCHAR-typed SQL expression; `'{}'` when every group is unchanged.
    """
    return _build_filtered_changes_expr(groups, _unchanged_condition)


def _build_create_changes_expr(groups: "tuple[_ChangesGroup, ...]") -> str:
    """The `create` `changes` expression: every group but those whose every
    raw new value is NULL (source.md § The event log:
    `[null, null]` records nothing).
    Decided on raw values, so the event set is unaffected; a create whose
    every audited value is NULL renders `'{}'`.

    Args:
        groups: The audited groups, output order.

    Returns:
        A VARCHAR-typed SQL expression.
    """
    return _build_filtered_changes_expr(groups, _new_null_condition)


def _build_destroy_changes_expr(groups: "tuple[_ChangesGroup, ...]") -> str:
    """The exit `destroy` `changes` expression (state-selection.md): every group but
    those whose every raw old value is NULL, each rendering `[value, null]`
    (the exit's after-image is NULL). Decided on raw values, as a create's.

    Args:
        groups: The audited groups, output order.

    Returns:
        A VARCHAR-typed SQL expression.
    """
    return _build_filtered_changes_expr(groups, _old_null_condition)


# ---------------------------------------------------------------------------
# Identity translation joins
# ---------------------------------------------------------------------------


def _change_edge_render(
    sidecar: "Sidecar",
    fork_path: str,
    edge: "SourceEdgeSurface",
    alias: str,
    id_expr: str,
    kind_expr: "str | None",
) -> EdgeRender:
    """One `changes` reference entry's rendering: a translated site, as text.

    The shared edge render (`build_edge_render`) over the edge's declared
    targets and elected surfaces, at the tape's end of the relations the
    query binds (the truncated tape's under the horizon compile's shadow),
    in a `VARCHAR` column: an entry is codec text in a JSON document, so an
    id no step resolves renders verbatim (step 4) and the log's `changes`
    never draws `reference-unrenderable`. Under a
    `record_id` surface the entry is the id.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        edge: The resolved change edge.
        alias: A unique alias prefix for the render's joins.
        id_expr: The qualified raw id expression on the arm's own relation.
        kind_expr: The qualified `kind_column` expression on the arm's own
            relation; None for a fixed reference.

    Returns:
        The edge render, typed VARCHAR.
    """
    return build_edge_render(
        sidecar,
        fork_path,
        edge.target_kinds,
        edge.surfaces,
        id_expr,
        kind_expr,
        None,
        None,
        "VARCHAR",
        alias,
    )


def _item_id_join_and_expr(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    item_surface: "KeySurface",
    item_id_type: str,
    id_expr: str,
) -> "tuple[str, str]":
    """The item-identity LEFT JOIN clause and (possibly CAST) `item_id` expr.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        kind: The item target kind (the audited kind, or the membership
            owner kind).
        item_surface: The item target kind's elected surface.
        item_id_type: The log's resolved `item_id` column type.
        id_expr: The qualified raw record-id-valued expression on the
            arm's own relation to join against.

    Returns:
        A 2-tuple: the LEFT JOIN clause (leading space), and the
        `item_id` value expression (CAST to `item_id_type` when it is not
        `'VARCHAR'`).

    Raises:
        SidecarStructureError: `item_id_type` is not a type name.
    """
    rel_sql = build_identity_translation_sql(sidecar, fork_path, kind, item_surface)
    join = f' LEFT JOIN ({rel_sql}) AS "_item" ON {id_expr} = "_item"."record_id"'
    value_expr = '"_item"."elected_value"'
    if item_id_type != "VARCHAR":
        value_expr = cast_to_declared_type(value_expr, item_id_type, try_cast=False)
    return join, value_expr


def _narrow_fold_by_spine_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    source: SourceEventSourcePlan,
    fold_sql: str,
) -> str:
    """Narrow one arm's own fold rows to `build_selection_spine_sql`'s
    selection (doc § Row selection), via a `record_id` semi-join — the
    records arm's own `where`, or the membership arm's owner `where` (the
    parent lookup) — and, on the membership arm, to the membership rows its
    element / member entries keep (`build_membership_row_selection_sql`, a
    row-key semi-join narrowing the join/leave events, row-predicates.md). Unchanged
    when neither applies a restriction; no row under
    `source.where_matches_no_row`. Shared by both arms.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        kind: The subject kind (the owner kind for the membership arm).
        source: The arm's resolved source (its `where` entries and
            `where_matches_no_row`).
        fold_sql: The arm's own fold SELECT, `record_id`-bearing.

    Returns:
        `fold_sql` semi-joined to its selections, `fold_sql` with no row, or
        `fold_sql` unchanged.
    """
    if source.where_matches_no_row:
        return matching_no_row_sql(fold_sql)
    conditions: list[str] = []
    spine_sql = build_selection_spine_sql(sidecar, fork_path, kind, source.where)
    if spine_sql is not None:
        conditions.append(f'"_f"."record_id" IN ({spine_sql})')
    if source.property is not None:
        rows_sql = build_membership_row_selection_sql(
            sidecar, fork_path, kind, source.property, source.where
        )
        if rows_sql is not None:
            conditions.append(membership_event_semi_join('"_f"', rows_sql))
    if not conditions:
        return fold_sql
    return f'SELECT * FROM ({fold_sql}) AS "_f" WHERE {" AND ".join(conditions)}'


# ---------------------------------------------------------------------------
# Rendering elections at the codec seam (doc § Event-log and after-image
# reach): read the fold's codec VARCHAR after-image back as its declared
# source type and apply the same rendering authorities every table render
# composes, producing pinned in-JSON temporal text for the four elected
# types (writers.md § Temporal text forms) or the decimal / duration /
# bool_parse / json_keys text form directly.
# ---------------------------------------------------------------------------


_BARE_EXPR_ALIAS = "_render_bare"


def _strip_output_alias(aliased_sql: str) -> str:
    """Strip the `AS "<_BARE_EXPR_ALIAS>"` suffix a shared-authority
    SELECT-list fragment (`render_anchor_temporal_expr` /
    `render_date_parse_expr`) appends. Every call site here embeds the
    expression inside the larger `changes` JSON-assembly string, never as
    its own SELECT-list entry, so the alias those two functions always
    append must come back off; calling them with the fixed sentinel
    `_BARE_EXPR_ALIAS` as `out_name` makes the strip exact and mechanical.

    Args:
        aliased_sql: The aliased fragment, built with `_BARE_EXPR_ALIAS` as
            its `out_name`.

    Returns:
        The bare expression, alias removed.
    """
    suffix = f' AS "{_BARE_EXPR_ALIAS}"'
    assert aliased_sql.endswith(suffix), f"unexpected render shape: {aliased_sql!r}"
    return aliased_sql[: -len(suffix)]


def _render_elected_changes_value_sql(
    anchor: "EffectiveAnchor",
    election: "SourceRenderElection",
    codec_expr: str,
    declared_type: str,
    sidecar: "Sidecar",
    column_label: str,
    table_label: str,
) -> str:
    """The elected VARCHAR text for one audited property's codec after-
    image, at the log's codec seam (doc § Event-log and after-image reach):
    reads the fold's codec VARCHAR back as the election's fixed required
    source type (`_ELECTION_SOURCE_TYPE`; a `duration` or `bool_parse` its
    column's declared type), then applies the same rendering authority every table
    render composes — so the log's `changes` text is byte-identical to the
    declaring table's own column. A text that type cannot hold
    (`decimal`, `instant`, `duration`) is shown itself, the log being a
    text place, where the table's column is NULL; so is, on a marked bundle, a
    value the election cannot publish. NULL-preserving throughout (every composed
    authority NULL-preserves).

    Args:
        anchor: The resolved wallclock anchor (`instant` elections).
        election: The property's resolved election — uniform across every
            declared table that emits it (the agreement gate's guarantee).
        codec_expr: The fold's codec VARCHAR after-image expression (a lag
            output, or a join/leave field value) — not yet typed.
        declared_type: The property's declared type.
        sidecar: The open emit's sidecar, whose corruption marker decides what
            a value the election cannot publish does (`on_unpublishable`).
        column_label: The bare property name, for guard attribution.
        table_label: The log's own output name, for guard attribution — a
            log can fail loudly on a value no declared table selects.

    Returns:
        A bare VARCHAR SQL expression (no alias).
    """
    if isinstance(election, PartialElection):
        published = render_partial_expr(
            read_history_value(codec_expr, declared_type).expr,
            election,
            on_unpublishable(sidecar),
            table_label,
            column_label,
        )
        return f"COALESCE(CAST({published} AS VARCHAR), {codec_expr})"
    source_type = _ELECTION_SOURCE_TYPE[type(election)]
    typed_expr = read_history_value(codec_expr, source_type).expr
    if isinstance(election, DecimalElection):
        precision, scale = election.decimal
        decimal_expr = render_decimal_expr(
            typed_expr, precision, scale, column_label, table_label
        )
        return election_or_text(
            codec_expr, source_type, f"CAST({decimal_expr} AS VARCHAR)"
        )
    if isinstance(election, JsonKeysElection):
        return render_json_keys_expr(
            typed_expr,
            election.json_keys.keep,
            election.json_keys.round or {},
            column_label,
            table_label,
        )
    if isinstance(election, InstantElection):
        native_expr = _strip_output_alias(
            render_anchor_temporal_expr(
                anchor, typed_expr, _BARE_EXPR_ALIAS, election.instant
            )
        )
        zone = str(anchor.timezone) if election.instant == "timestamptz" else None
        text_expr = pinned_temporal_text_sql(
            native_expr, INSTANT_DENOTED_TYPE[election.instant], zone
        )
        return election_or_text(codec_expr, source_type, text_expr)
    assert isinstance(election, DateParseElection), (
        f"unrecognized render election form for {column_label!r}: {election!r}"
    )
    parsed_expr = _strip_output_alias(
        render_date_parse_expr(
            typed_expr,
            election.date_parse,
            _BARE_EXPR_ALIAS,
            column_label,
            table_label,
        )
    )
    return pinned_temporal_text_sql(
        parsed_expr, date_parse_denoted_type(election.date_parse), None
    )


# ---------------------------------------------------------------------------
# Records-source arm
# ---------------------------------------------------------------------------


def _records_changes_group(
    sidecar: "Sidecar",
    anchor: "EffectiveAnchor",
    source: "SourceEventSourcePlan",
    edge: "SourceEdgeSurface | None",
    election: "SourceRenderElection | None",
    keep: "tuple[str, ...] | None",
    bare: str,
    output: str,
    log_name: str,
) -> _ChangesGroup:
    """One audited records property's `changes` group over the records
    arm's lagged relation (`"_lagged"`).

    A scalar property is one entry keyed `output`, deciding on its `_old__`
    / `_val__` pair, or on that pair's kept text under `keep`; its output
    pair renders through `_render_elected_changes_value_sql` when it carries
    an election. A
    reference renders its rendered id (`_old__` / `_val__`, the edge
    render's text) but decides on the raw `prop__<p>` lag pair, never the
    rendered one (design doc § Mechanism 1, Raw values decide the event
    log): a fixed reference is the one entry `output`; an any-kind property
    (an edge with a `kind_column`) is the pair `output` then `output_kind`
    (the raw kind through `build_kind_label_expr`), deciding on its raw
    `prop__<p>` / `ref_kind__<p>` halves (source.md § The event log).

    Args:
        sidecar: The open emit's sidecar.
        anchor: The resolved wallclock anchor.
        source: The resolved records-source unit.
        edge: The property's change edge, or None for a non-reference.
        election: The property's `source.render` election, or None.
        keep: The JSON keys that election publishes, or None when it names
            none.
        bare: The bare audited property name.
        output: Its resolved `changes` output key.
        log_name: The log's output table name, for elected-value guard
            attribution.

    Returns:
        The property's group.
    """
    old_expr = f'"_lagged"."_old__{bare}"'
    new_expr = f'"_lagged"."_val__{bare}"'
    if edge is not None:
        raw_id = (f'"_lagged"."_rawold__{bare}"', f'"_lagged"."{_PROP_PREFIX}{bare}"')
        if edge.kind_column is None:
            return _ChangesGroup(raw=(raw_id,), entries=((output, old_expr, new_expr),))
        raw_kind_old = f'"_lagged"."_kindold__{bare}"'
        raw_kind_new = f'"_lagged"."{edge.kind_column}"'
        return _ChangesGroup(
            raw=(raw_id, (raw_kind_old, raw_kind_new)),
            entries=(
                (output, old_expr, new_expr),
                (
                    f"{output}{KIND_OUTPUT_SUFFIX}",
                    build_kind_label_expr(raw_kind_old, source.kind_labels),
                    build_kind_label_expr(raw_kind_new, source.kind_labels),
                ),
            ),
        )
    if election is None:
        return _ChangesGroup(
            raw=((old_expr, new_expr),), entries=((output, old_expr, new_expr),)
        )
    decided = (
        (old_expr, new_expr)
        if keep is None
        else (kept_json_text_expr(old_expr, keep), kept_json_text_expr(new_expr, keep))
    )
    declared_type = sidecar.column(
        f"{RECORDS_TABLE_PREFIX}{source.kind}", f"{_PROP_PREFIX}{bare}"
    ).type
    rendered_old, rendered_new = (
        _render_elected_changes_value_sql(
            anchor, election, expr, declared_type, sidecar, bare, log_name
        )
        for expr in (old_expr, new_expr)
    )
    return _ChangesGroup(
        raw=(decided,),
        entries=((output, rendered_old, rendered_new),),
    )


def _build_records_arm_sql(
    sidecar: "Sidecar",
    fork_path: str,
    anchor: "EffectiveAnchor",
    source: "SourceEventSourcePlan",
    item_id_type: str,
    render: "TemporalRender",
    log_name: str,
) -> str:
    """One records source's arm of the event-log render (one staged statement).

    Composes `build_row_state_events_sql` with `source.state` as its
    selection (None when absent), narrowed per row to the selection spine
    (`source.where` — doc § Row selection) via `_narrow_fold_by_spine_sql`;
    recodes op c -> create and u -> update. A `d` at the fold's deactivation
    event class is the record's deactivation, and the state render's
    lifecycle is soft-delete, so the log renders it as the UPDATE the
    application actually wrote (doc § The event log — the deactivation
    changeset), never a `destroy` beside a persisting row. Under a `state`
    selection (state-selection.md) an enter is the fold's `c` and renders `create`
    (`[null, value]` for every audited non-NULL value: the previous row of
    the copy is none or an exit, whose after-image is NULL); an exit is a
    `d` at any other event class and renders `destroy` with `[value, null]`
    for every audited value non-NULL before it (`_build_destroy_changes_expr`
    over the lagged before-image; the exit's after-image is NULL). An enter
    at a deactivation instant renders `create` then the deactivation
    `update`, the fold's sub-event order. Old values are a per-copy LAG over
    the fold's own audited after-images (rendered first where a change edge
    applies, through `_change_edge_render` — an any-kind property's edge
    keyed per row on the fold's own `ref_kind__<p>` — with the raw
    `prop__<p>` lagged beside it for entry inclusion), partitioned by
    `(record_id, row_ordinal)` — the
    fold's `with_row_ordinal` column, so each copy of a repeated record_id
    diffs against that copy's own previous event (Decision 27) — and ordered
    by `(event_sim_time, event_class, tie_ordinal)` — the fold's own canonical
    order, and total within a copy because the fold emits at most one event
    per (record_id, row_ordinal, event_sim_time, event_class, tie_ordinal):
    each of a same-instant tie's sub-events diffs against the one before it.
    The row ordinal then the tie ordinal fill the log's `_order_fields` slot,
    so a record's copies number in ordinal order, each copy's sub-events in
    tie order. Ordering on `event_sim_time` alone would be non-deterministic: a record
    whose update and deactivation land on the same sim_time has two events
    at that instant, and swapping them silently corrupts the payload
    update's before-image (it would read the `d` row's nulled after-image).
    Each audited property is one `_ChangesGroup` (`_records_changes_group`):
    an any-kind property expands to `<p>` then `<p>_kind`, the pair one
    audited property for change detection. `changes` is every group but
    those whose raw new values are all NULL (`_build_create_changes_expr`)
    for create rows — `{}` when every audited value is NULL — the
    differing-only object (`_build_diff_changes_expr`) for update rows —
    every fold update renders, one touching no audited property as `{}`
    with its own `id` (a same-instant duplicate on a corrupted bundle; the
    fold yields none on a conformant emit) — and, for
    a deactivation row, exactly the soft-delete pair
    (`DEACTIVATION_CHANGES_KEYS`): `active` `["true","false"]` and
    `deactivated_at` `[null, <text>]`, the text the log's elected instant
    rendering of the row's own `event_sim_time` in the pinned in-JSON form —
    the fields deactivation writes and nothing else (payload properties are
    untouched by a soft delete). Entry inclusion decides on raw values
    before rendering, so the event set and `id` numbering never depend on
    how a value is presented; a property under `json_keys.keep` is compared
    by its kept text here and in the fold, so a write to a left-out key is
    no event and no entry. `item_id` joins
    the source's `item_surface` translation relation on the fold's own
    `record_id` (never the nulled after-image), so it is never NULL: the
    event's own record always exists (sprint decision 14).

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        anchor: The resolved wallclock anchor.
        source: The resolved records-source unit.
        item_id_type: The log's resolved `item_id` column type.
        render: The log's resolved instant rendering (`log.render`).
        log_name: The log's output table name, for elected-value guard
            attribution.

    Returns:
        A SELECT producing the arm's row shape (§ `build_event_log_sql`).
    """
    kind = source.kind
    properties = frozenset(bare for bare, _output in source.audited_properties)
    kept_keys = kept_keys_by_property(source.render)
    fold_sql = build_row_state_events_sql(
        sidecar,
        fork_path,
        kind,
        properties,
        change_scope=properties,
        ordered=True,
        with_row_ordinal=True,
        record_identity=(),
        reconcile=None,
        selection=dict(source.state) if source.state else None,
        kept_keys=kept_keys,
    )

    narrowed_sql = _narrow_fold_by_spine_sql(sidecar, fork_path, kind, source, fold_sql)

    edges_by_property = {
        edge.source_column[len(_PROP_PREFIX) :]: edge for edge in source.change_edges
    }

    item_join, item_id_expr = _item_id_join_and_expr(
        sidecar,
        fork_path,
        kind,
        source.item_surface,
        item_id_type,
        '"_narrowed"."record_id"',
    )
    joins = [item_join]

    value_selects = []
    for bare, _output in source.audited_properties:
        raw_expr = f'"_narrowed"."{_PROP_PREFIX}{bare}"'
        edge = edges_by_property.get(bare)
        if edge is None:
            value_selects.append(f'{raw_expr} AS "_val__{bare}"')
            continue
        kind_expr = (
            f'"_narrowed"."{edge.kind_column}"'
            if edge.kind_column is not None
            else None
        )
        rendered = _change_edge_render(
            sidecar, fork_path, edge, f"_edge__{bare}", raw_expr, kind_expr
        )
        joins.extend(f" {join}" for join in rendered.joins)
        value_selects.append(f'{rendered.expr} AS "_val__{bare}"')
    joins_sql = "".join(joins)

    valued_select = ", ".join(
        ['"_narrowed".*', f'{item_id_expr} AS "_item_id"', *value_selects]
    )
    valued_sql = (
        f'SELECT {valued_select} FROM ({narrowed_sql}) AS "_narrowed"{joins_sql}'
    )

    lagged_columns = [
        (f"_val__{bare}", f"_old__{bare}")
        for bare, _output in source.audited_properties
    ]
    for bare, _output in source.audited_properties:
        edge = edges_by_property.get(bare)
        if edge is None:
            continue
        lagged_columns.append((f"{_PROP_PREFIX}{bare}", f"_rawold__{bare}"))
        if edge.kind_column is not None:
            lagged_columns.append((edge.kind_column, f"_kindold__{bare}"))
    lag_selects = [
        (
            f'LAG("_valued"."{column}") OVER (PARTITION BY "_valued"."record_id",'
            f' "_valued"."{ROW_ORDINAL_COLUMN}"'
            f' ORDER BY "_valued"."event_sim_time", "_valued"."event_class",'
            f' "_valued"."{TIE_ORDINAL_COLUMN}")'
            f' AS "{lagged}"'
        )
        for column, lagged in lagged_columns
    ]
    lagged_select = ", ".join(['"_valued".*', *lag_selects])
    lagged_sql = f'SELECT {lagged_select} FROM ({valued_sql}) AS "_valued"'

    election_by_bare = dict(source.render)
    groups = tuple(
        _records_changes_group(
            sidecar,
            anchor,
            source,
            edges_by_property.get(bare),
            election_by_bare.get(bare),
            kept_keys.get(bare),
            bare,
            output,
            log_name,
        )
        for bare, output in source.audited_properties
    )
    create_expr = _build_create_changes_expr(groups)
    diff_expr = _build_diff_changes_expr(groups)
    destroy_expr = _build_destroy_changes_expr(groups)

    # The deactivation changeset (doc § The event log — the deactivation
    # changeset): the soft-delete pair, nothing else. `deactivated_at`'s new
    # value is the row's own instant (the fold's `d` event sits at the base
    # `deactivated_at` value) in the log's elected rendering, pinned to the
    # in-JSON text form; `active`'s pair is the CAST-AS-VARCHAR boolean text
    # the contract's C7 biconditional fixes (`deactivated_at` NULL iff
    # `active`).
    deactivated_native = _strip_output_alias(
        render_anchor_temporal_expr(
            anchor, '"_lagged"."event_sim_time"', _BARE_EXPR_ALIAS, render
        )
    )
    deactivated_zone = str(anchor.timezone) if render == "timestamptz" else None
    deactivated_text = pinned_temporal_text_sql(
        deactivated_native, INSTANT_DENOTED_TYPE[render], deactivated_zone
    )
    active_key, deactivated_key = DEACTIVATION_CHANGES_KEYS
    deactivation_expr = build_changes_object_expr(
        (
            (active_key, "'true'", "'false'"),
            (deactivated_key, "CAST(NULL AS VARCHAR)", deactivated_text),
        )
    )

    # An exit: a selection's 'd' at an event class other than the
    # deactivation's (state-selection.md)
    is_exit = (
        """"_lagged"."op" = 'd'"""
        f' AND "_lagged"."event_class" <> {EVENT_CLASS_DELETE}'
    )
    changes_expr = (
        f"CASE WHEN {is_exit} THEN {destroy_expr}"
        f""" WHEN "_lagged"."op" = 'u' THEN {diff_expr}"""
        f""" WHEN "_lagged"."op" = 'd' THEN {deactivation_expr}"""
        f" ELSE {create_expr} END"
    )
    event_expr = (
        f"CASE WHEN {is_exit} THEN 'destroy'"
        """ WHEN "_lagged"."op" = 'c' THEN 'create' ELSE 'update' END"""
    )

    events_select = (
        f'"_lagged".*, {event_expr} AS "_event", {changes_expr} AS "_changes"'
    )
    events_sql = f'SELECT {events_select} FROM ({lagged_sql}) AS "_lagged"'

    occurred_at_expr = render_anchor_temporal_expr(
        anchor, '"_events"."event_sim_time"', "occurred_at", render
    )
    final_select = ", ".join(
        [
            f'{sql_literal(source.item_type)} AS "item_type"',
            '"_events"."_item_id" AS "item_id"',
            '"_events"."_event" AS "event"',
            occurred_at_expr,
            '"_events"."_changes" AS "changes"',
            '"_events"."event_sim_time" AS "event_sim_time"',
            '"_events"."event_class" AS "event_class"',
            '"_events"."record_id" AS "_order_record_id"',
            _ordinal_sort_text(f'"_events"."{ROW_ORDINAL_COLUMN}"')
            + " || "
            + _ordinal_sort_text(f'"_events"."{TIE_ORDINAL_COLUMN}"')
            + ' AS "_order_fields"',
        ]
    )
    return f'SELECT {final_select} FROM ({events_sql}) AS "_events"'


# ---------------------------------------------------------------------------
# Membership-source arm
# ---------------------------------------------------------------------------


def _ordinal_sort_text(expr: str) -> str:
    """A non-negative BIGINT as text that sorts in its numeric order.

    Zero-padded to BIGINT's width, so the text compares as the integer does
    — the `_order_fields` lead a records arm's row and tie ordinals and a
    membership arm's `join_index` share.

    Args:
        expr: The BIGINT SQL expression.

    Returns:
        A VARCHAR SQL expression.
    """
    return f"lpad(CAST({expr} AS VARCHAR), 19, '0')"


def _join_leave_old_new(value_expr: str) -> "tuple[str, str]":
    """A membership field's (old, new) pair from its own row's op.

    A membership row carries no history of its own, so old/new derive from
    the row's own `op`, not a lag: `[null, value]` on join, `[value, null]`
    on leave.

    Args:
        value_expr: The field's (possibly already-translated) value
            expression, read off the row regardless of op.

    Returns:
        (old-value SQL expr, new-value SQL expr).
    """
    old_expr = f'CASE WHEN "_fold"."op" = \'leave\' THEN {value_expr} ELSE NULL END'
    new_expr = f'CASE WHEN "_fold"."op" = \'join\' THEN {value_expr} ELSE NULL END'
    return old_expr, new_expr


def _membership_field_columns(
    reference_fields: "tuple[str, ...]", field: str
) -> "tuple[str, ...]":
    """One membership field's payload column name(s): a reference pair or a
    scalar column.

    Args:
        reference_fields: The membership table's reference fields (§
            `membership_reference_fields`).
        field: The bare element-schema field name.

    Returns:
        `(member__<f>__kind, member__<f>__id)` for a reference field,
        `(elem__<f>,)` for a scalar field.
    """
    if field in reference_fields:
        return (f"member__{field}__kind", f"member__{field}__id")
    return (f"elem__{field}",)


def _membership_sort_key_expr(
    reference_fields: "tuple[str, ...]", fields: "tuple[str, ...]"
) -> str:
    """The membership arm's synthesized row-key and field tie-break sort key.

    One VARCHAR column standing in for "`join_index`, then the membership
    fields in element-schema declaration order, VARCHAR-compared, NULLS
    FIRST" (the fold's own order after its record_id) across the staged log's
    arms, which may carry differing field arities: `join_index` leads as
    `_ordinal_sort_text` (fixed width, so it decides before any field); each
    field's value is
    NULLS-FIRST-encoded (a leading marker byte distinguishing NULL from any
    string) and the per-field encodings are joined by a delimiter byte, so
    lexicographic comparison of the combined key reproduces the per-field
    NULLS-FIRST comparison whenever it matters (rows sharing an
    `item_type` share one source, hence one field arity).

    Args:
        reference_fields: The membership table's reference fields (§
            `membership_reference_fields`).
        fields: The source's selected element-schema field names, order.

    Returns:
        A VARCHAR SQL expression.
    """
    parts = [_ordinal_sort_text(f'"_fold"."{JOIN_INDEX_COLUMN}"')]
    for field in fields:
        for col in _membership_field_columns(reference_fields, field):
            expr = f'"_fold"."{col}"'
            parts.append(
                f"(CASE WHEN {expr} IS NULL THEN chr(0) ELSE chr(1) || {expr} END)"
            )
    return " || chr(31) || ".join(parts)


def _membership_bare_fields(source: "SourceEventSourcePlan") -> tuple[str, ...]:
    """A membership source's audited element fields, `join_index` excluded.

    Args:
        source: The resolved membership-source unit.

    Returns:
        The bare field names, audited order (the fold's `fields`).
    """
    return tuple(
        bare for bare, _output in source.audited_properties if bare != JOIN_INDEX_COLUMN
    )


def _membership_fold_sql(
    sidecar: "Sidecar", fork_path: str, source: "SourceEventSourcePlan"
) -> str:
    """A membership source's join/leave fold, narrowed to its owner selection.

    `build_membership_events_sql` over the source's audited fields, narrowed
    by `_narrow_fold_by_spine_sql` (owner and membership-row selections):
    one row per event the arm logs. Shared by
    the arm and its `item_id` unrenderable count.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        source: The resolved membership-source unit.

    Returns:
        The narrowed fold SELECT.
    """
    assert source.property is not None, "a membership source carries its property"
    fold_sql = build_membership_events_sql(
        sidecar,
        fork_path,
        source.kind,
        source.property,
        _membership_bare_fields(source),
        ordered=True,
    )
    return _narrow_fold_by_spine_sql(sidecar, fork_path, source.kind, source, fold_sql)


def _membership_item_render(
    sidecar: "Sidecar",
    fork_path: str,
    source: "SourceEventSourcePlan",
    item_id_type: str,
) -> EdgeRender:
    """A membership source's `item_id`: the owner id at a translated site.

    The shared edge render over the owner kind in its elected surface, keyed
    on the fold's own `record_id`, at the tape's end of the relations the
    query binds, typed `item_id_type`. Its joins alias under `_item`.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        source: The resolved membership-source unit.
        item_id_type: The log's resolved `item_id` column type.

    Returns:
        The owner's edge render over `"_fold"`.
    """
    return build_edge_render(
        sidecar,
        fork_path,
        (source.kind,),
        {source.kind: source.item_surface},
        '"_fold"."record_id"',
        None,
        None,
        None,
        item_id_type,
        "_item",
    )


def _build_membership_arm_sql(
    sidecar: "Sidecar",
    fork_path: str,
    anchor: "EffectiveAnchor",
    source: "SourceEventSourcePlan",
    item_id_type: str,
    render: "TemporalRender",
    log_name: str,
) -> str:
    """One membership source's arm of the event-log render (one staged statement).

    Composes `build_membership_events_sql`, narrowed per row to the owner
    selection spine (`source.where`, the parent lookup — doc § Row
    selection) via `_narrow_fold_by_spine_sql`: every
    `join` / `leave` of an excluded owner's collection is excluded; recodes
    op join/leave -> create/destroy. Every selected field's value lives on
    its own row (a membership row carries no history of its own), so
    old/new derive from the row's own op, not a lag: join -> `[null,
    value]`, leave -> `[value, null]`. An audited `join_index` renders its
    BIGINT as digit text the same way (never NULL, so never omitted); a
    field whose row value is NULL
    (both halves NULL for a reference pair) is omitted (doc § Source: the
    event log), decided on the raw value. A reference field's pair renders
    `<key>_kind` / `<key>_id`, its resolved `changes` output key; the
    `_kind` half's old and new both render through `build_kind_label_expr`
    (identity fall-through, applied once to the underlying value before the
    old/new CASE split, which commutes with labeling). A scalar field's
    value renders through `_render_elected_changes_value_sql` the same way,
    once, when `source.render` carries an entry for it (doc § Event-log and
    after-image reach) — before the old/new CASE split, which commutes with
    rendering exactly as it does with labeling; no diff runs here (every
    row is already one op), so no raw/output split is needed. A member id
    renders through `_change_edge_render` (text, so it draws no notice).
    `item_id` is the owner id at a translated site
    (`_membership_item_render`): its key in the owner's `item_surface`, by
    the shared edge render's order, so a deleted owner renders its recorded
    key.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        anchor: The resolved wallclock anchor.
        source: The resolved membership-source unit.
        item_id_type: The log's resolved `item_id` column type.
        render: The log's resolved instant rendering (`log.render`).
        log_name: The log's output table name, for elected-value guard
            attribution.

    Returns:
        A SELECT producing the arm's row shape (§ `build_event_log_sql`).
    """
    owner_kind = source.kind
    property_name = source.property
    assert property_name is not None, "a membership source carries its property"
    bare_fields = _membership_bare_fields(source)
    fold_sql = _membership_fold_sql(sidecar, fork_path, source)
    table = sidecar.membership_table(owner_kind, property_name)
    reference_fields = membership_reference_fields(table)

    edges_by_source_column = {edge.source_column: edge for edge in source.change_edges}

    item = _membership_item_render(sidecar, fork_path, source, item_id_type)
    joins = [f" {join}" for join in item.joins]

    election_by_bare = dict(source.render)
    groups: list[_ChangesGroup] = []
    for field, output in source.audited_properties:
        if field == JOIN_INDEX_COLUMN:
            pair = _join_leave_old_new(
                f'CAST("_fold"."{JOIN_INDEX_COLUMN}" AS VARCHAR)'
            )
            groups.append(_ChangesGroup(raw=(pair,), entries=((output, *pair),)))
            continue
        cols = _membership_field_columns(reference_fields, field)
        raw = tuple(_join_leave_old_new(f'"_fold"."{col}"') for col in cols)
        if len(cols) == 1:
            raw_expr = f'"_fold"."{cols[0]}"'
            election = election_by_bare.get(field)
            value_expr = (
                raw_expr
                if election is None
                else _render_elected_changes_value_sql(
                    anchor,
                    election,
                    raw_expr,
                    sidecar.column(table.name, cols[0]).type,
                    sidecar,
                    field,
                    log_name,
                )
            )
            groups.append(
                _ChangesGroup(
                    raw=raw, entries=((output, *_join_leave_old_new(value_expr)),)
                )
            )
            continue

        kind_col, id_col = cols
        kind_expr = build_kind_label_expr(f'"_fold"."{kind_col}"', source.kind_labels)
        member = _change_edge_render(
            sidecar,
            fork_path,
            edges_by_source_column[id_col],
            f"_edge__{field}",
            f'"_fold"."{id_col}"',
            f'"_fold"."{kind_col}"',
        )
        joins.extend(f" {join}" for join in member.joins)
        groups.append(
            _ChangesGroup(
                raw=raw,
                entries=(
                    (f"{output}_kind", *_join_leave_old_new(kind_expr)),
                    (f"{output}_id", *_join_leave_old_new(member.expr)),
                ),
            )
        )

    joins_sql = "".join(joins)
    changes_expr = _build_filtered_changes_expr(tuple(groups), _null_pair_condition)
    event_expr = (
        "CASE \"_fold\".\"op\" WHEN 'join' THEN 'create'"
        " WHEN 'leave' THEN 'destroy' END"
    )
    occurred_at_expr = render_anchor_temporal_expr(
        anchor, '"_fold"."event_sim_time"', "occurred_at", render
    )
    order_fields_expr = _membership_sort_key_expr(reference_fields, bare_fields)

    final_select = ", ".join(
        [
            f'{sql_literal(source.item_type)} AS "item_type"',
            f'{item.expr} AS "item_id"',
            f'{event_expr} AS "event"',
            occurred_at_expr,
            f'{changes_expr} AS "changes"',
            '"_fold"."event_sim_time" AS "event_sim_time"',
            '"_fold"."event_class" AS "event_class"',
            '"_fold"."record_id" AS "_order_record_id"',
            f'{order_fields_expr} AS "_order_fields"',
        ]
    )
    return f'SELECT {final_select} FROM ({fold_sql}) AS "_fold"{joins_sql}'


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EventLogSql:
    """The event log's render and the staged relation of its arms it reads.

    sql: The render SELECT, reading `staged` (`staged_reference`) where the
        arms' UNION ALL stood.
    staged: The log's arms as one single-read StagedRelation (horizon None):
        created from the first arm, each later arm inserted, in declaration
        order. Whoever runs `sql` registers it on that emit first
        (`Emit.register_staged`); the staging store drops it once `sql` has
        read it.
    """

    sql: str
    staged: StagedRelation


def _arm_statements(arms: tuple[str, ...], table: str) -> tuple[str, ...]:
    """The staged log's build statements: create `table` from the first arm,
    then insert each later arm, in order.

    Args:
        arms: The arms' SELECTs, declaration order (at least one).
        table: The staged relation's quoted temp-table name.

    Returns:
        One statement per arm.
    """
    first, *later = arms
    return (
        f"CREATE TEMP TABLE {table} AS {first}",
        *(f"INSERT INTO {table} {arm}" for arm in later),
    )


def _build_numbered_log_sql(
    sidecar: "Sidecar",
    fork_path: str,
    log: "SourceEventLogPlan",
    anchor: "EffectiveAnchor",
    base_relations: "Mapping[str, str] | None",
) -> EventLogSql:
    """The log's numbered relation: every source's arm staged one at a time in
    declaration order (`_arm_statements`), `id` the ROW_NUMBER over the total
    order key (§ `build_event_log_sql`) over the staged rows, projecting
    `EVENT_LOG_COLUMNS` then the unprojected `event_sim_time` a windowed
    narrowing reads.

    Args:
        sidecar: The plan's sidecar.
        fork_path: The sole branch.
        log: The resolved event-log unit.
        anchor: The resolved wallclock anchor.
        base_relations: Each arm's compile indirection
            (`apply_base_relations`): the truncated tape's relations for a
            horizon compile, None for the physical tables.

    Returns:
        The numbered SELECT, unordered, and the staged arms it reads.
    """
    arms = tuple(
        apply_base_relations(
            _build_membership_arm_sql(
                sidecar,
                fork_path,
                anchor,
                source,
                log.item_id_type,
                log.render,
                log.name,
            )
            if source.property is not None
            else _build_records_arm_sql(
                sidecar,
                fork_path,
                anchor,
                source,
                log.item_id_type,
                log.render,
                log.name,
            ),
            base_relations,
        )
        for source in log.sources
    )
    staged = staged_relation(partial(_arm_statements, arms), None, True)

    order_key = (
        '"_log"."event_sim_time", "_log"."item_type", "_log"."event_class",'
        ' "_log"."_order_record_id", "_log"."_order_fields" NULLS FIRST'
    )
    return EventLogSql(
        sql=(
            f'SELECT ROW_NUMBER() OVER (ORDER BY {order_key}) AS "id",'
            ' "_log"."item_type", "_log"."item_id", "_log"."event",'
            ' "_log"."occurred_at", "_log"."changes", "_log"."event_sim_time"'
            f' FROM ({staged_reference(staged)}) AS "_log"'
        ),
        staged=staged,
    )


def build_event_log_sql(
    sidecar: "Sidecar",
    fork_path: str,
    log: "SourceEventLogPlan",
    anchor: "EffectiveAnchor",
) -> EventLogSql:
    """The polymorphic event-log render: one audit table, event grain.

    Per records source: composes `build_row_state_events_sql(sidecar,
    fork_path, kind, frozenset(bare names of audited_properties))` with the
    source's `state` as its selection, narrowed per row to the source's
    `where` selection; recodes op c -> create and u -> update — a
    deactivation `d` renders as the soft-delete UPDATE (doc § The event log
    — the deactivation changeset), `destroy` being reserved for an item the
    source shape actually drops: under `state`, a record leaving the
    selection (`[value, null]` per audited non-NULL value, state-selection.md).
    Per membership source: composes `build_membership_events_sql(sidecar,
    fork_path, owner_kind, property, bare field names)` (join -> create,
    leave -> destroy — the association itself ends); an audited
    `join_index` is its `changes` entry `[null, "<n>"]` / `["<n>", null]`,
    first by declaration order. Old values are a
    per-copy lag over the fold's own audited after-images (partitioned by
    `(record_id, row_ordinal)`, Decision 27); `changes` is
    the design-doc JSON changeset (create: [null, v] for every audited
    property; update: exactly the differing entries, `{}` when none differs;
    deactivation: exactly the soft-delete pair `active`
    ["true","false"] / `deactivated_at` [null, <elected pinned text>]; empty
    audited set: '{}' on create), keyed by each `audited_properties` pair's
    resolved output key (sidecar column-declaration order — rename relabels,
    never reorders), values the folds' CAST-AS-VARCHAR after-image strings
    verbatim or null, assembled via `build_changes_object_expr`. A property
    carrying a `source.render` entry (`ElectionKindConflict`'s agreed
    election, doc § Event-log and after-image reach) renders both its old
    and new values through `_render_elected_changes_value_sql` instead — the
    elected text byte-identical to the declaring table's own column — while
    the update diff's own comparison (`_build_diff_changes_expr`) always
    runs over the raw, unrendered pair: changeset membership is a raw-value
    fact, never suppressed or renumbered by a presentation election.
    Reference-valued entries and membership member fields render through
    the shared edge render per `change_edges` (`_change_edge_render`: text,
    so an id no step resolves renders verbatim; fan-out-free, applied
    around the lag; mutually exclusive with a value election at one
    property) instead of a render election, their inclusion decided on the
    raw ids; a member reference field's pair expands in place to its
    `<key>_kind` / `<key>_id` entry pair, the `_kind` half's old and new
    values each rendered through `build_kind_label_expr` (identity
    fall-through). A records source's `item_id` joins its `item_surface`
    translation relation (destroy rows included — never the nulled
    after-image); a membership source's is the owner id through the shared
    edge render; either is typed `log.item_id_type`. `occurred_at` renders
    `log.render`'s elected instant type through the anchor renderer (the
    mode-definitional default `timestamp` absent an election). The sources'
    arms are staged one at a time into one single-read relation, in
    declaration order (`EventLogSql.staged`: created from the first arm, each
    later one inserted), so no statement plans every arm at once; the
    numbering reads those rows under the total ORDER BY `(event_sim_time,
    item_type, event_class, record_id, the records arm's row ordinal then tie
    ordinal or the membership arm's `join_index` then its fields in
    element-schema declaration order, VARCHAR-compared, NULLS FIRST)` —
    `item_type` the plan's resolved value; same-instant joins of one owner
    number in the engine's join order, whether or not `join_index` is
    audited.

    `id` is the event's 1-based position in that order over every row the
    log emits for the whole tape, across every source — a ROW_NUMBER,
    never a value-based rank: rows tying the order key take consecutive
    numbers. The outermost ORDER BY is `ORDER BY id`, not a restatement of
    the key: the two agree wherever the key is injective, and where it is
    not (a contract-permitted duplicate membership interval) only the
    former keeps the emitted row order monotone in `id`.

    A record that enters a source's selection and is deactivated at one
    instant renders its `create`, then the deactivation `update`. The two
    take consecutive `id`s only when no other record of the same
    `item_type` has an event at that instant: the key orders
    `event_class` before `record_id`, so that instant's other events of
    the `item_type` may number between them.

    The tape truncated at T carries exactly the events at or before T, so
    its log's numbering is a prefix of the full tape's; a windowed export
    therefore renders the window's end horizon only, narrowed to the
    window's events (`build_event_log_window_sql`), each with its
    whole-tape `id`. Every fold row the arms render takes a number, so `id`
    stays dense.

    Args:
        sidecar: The plan's sidecar.
        fork_path: The sole branch.
        log: The resolved event-log unit.
        anchor: The resolved wallclock anchor.

    Returns:
        The render SELECT over the physical tables and the staged arms it
        reads, for the caller to register.
    """
    numbered = _build_numbered_log_sql(sidecar, fork_path, log, anchor, None)
    return EventLogSql(
        sql=(
            f'SELECT {_LOG_PROJECTION} FROM ({numbered.sql}) AS "_numbered"'
            ' ORDER BY "id"'
        ),
        staged=numbered.staged,
    )


def build_event_log_window_sql(
    sidecar: "Sidecar",
    fork_path: str,
    log: "SourceEventLogPlan",
    anchor: "EffectiveAnchor",
    from_sim_time: int,
    base_relations: "Mapping[str, str] | None",
) -> EventLogSql:
    """The event log's rows whose event instant is at or after `from_sim_time`.

    The same render as `build_event_log_sql` over the same arms, the same
    `ROW_NUMBER` order key and the same `EVENT_LOG_COLUMNS` projection; `id` is
    numbered over every row the log emits for the tape before the narrowing, so a
    kept row carries the id the whole log gives it. Narrowed on the numbered
    relation's `event_sim_time` (`>= from_sim_time`), which is not projected.
    Ordered by `id`.

    Over the truncated tape at a window's end cutoff with `from_sim_time =
    start_ns`, this is exactly `end EXCEPT ALL start` for the window: the log over
    the tape at a cutoff is a prefix of the log over a longer tape (source.md §
    Incremental composition, `id` under incremental), so the start horizon's log is
    the end horizon's rows with `event_sim_time < start_ns`. `build_event_log_sql`
    and this function share one private builder of the numbered relation; neither
    duplicates the arms.

    Args:
        sidecar: The plan's sidecar.
        fork_path: The sole branch.
        log: The resolved event-log unit.
        anchor: The resolved wallclock anchor.
        from_sim_time: The window's `start_ns` (0 keeps every row).
        base_relations: Each arm's compile indirection: the truncated tape's
            relations (`TruncatedTape.base_relations`) the horizon compile
            binds every arm to, or None for the physical tables.

    Returns:
        The render SELECT, `EVENT_LOG_COLUMNS` in order, ordered by `id`, and
        the staged arms it reads, for the caller to register.
    """
    numbered = _build_numbered_log_sql(sidecar, fork_path, log, anchor, base_relations)
    return EventLogSql(
        sql=(
            f'SELECT {_LOG_PROJECTION} FROM ({numbered.sql}) AS "_numbered"'
            f' WHERE "_numbered"."event_sim_time" >= {int(from_sim_time)}'
            ' ORDER BY "id"'
        ),
        staged=numbered.staged,
    )


def build_event_log_unrenderable_sites(
    sidecar: "Sidecar",
    fork_path: str,
    log: "SourceEventLogPlan",
    from_sim_time: int,
) -> tuple[UnrenderableSite, ...]:
    """The log's typed reference column whose rendering can reach step 5.

    Only `item_id` can: a membership source's `item_id` is the owner id at a
    translated site (`_membership_item_render`), typed `log.item_id_type`.
    The `changes` entries are text (`_change_edge_render`) and never draw the
    notice (sprint decision 13); a records source's `item_id` is the event's
    own record (sprint decision 14). One site for the column, counting the
    rows of every membership arm whose `item_id` renders NULL by step 5 among
    the rows the compile delivers (`event_sim_time >= from_sim_time`).

    Args:
        sidecar: The plan's sidecar.
        fork_path: The sole branch.
        log: The resolved event-log unit.
        from_sim_time: The compile's first kept event instant (0 keeps every
            row, as `build_event_log_window_sql`).

    Returns:
        The `item_id` site, or empty when no membership source's owner
        rendering can reach step 5 (a VARCHAR `item_id`, or none).
    """
    surfaces: dict[str, KeySurface] = {}
    arms: list[str] = []
    for source in log.sources:
        if source.property is None:
            continue
        item = _membership_item_render(sidecar, fork_path, source, log.item_id_type)
        if item.unrenderable == "FALSE":
            continue
        surfaces[source.kind] = source.item_surface
        fold_sql = _membership_fold_sql(sidecar, fork_path, source)
        arms.append(
            f'SELECT 1 FROM ({fold_sql}) AS "_fold" {" ".join(item.joins)}'
            f" WHERE {item.unrenderable}"
            f' AND "_fold"."event_sim_time" >= {int(from_sim_time)}'
        )
    if not arms:
        return ()
    return (
        UnrenderableSite(
            table=log.name,
            column="item_id",
            surfaces=surfaces,
            target_kinds=tuple(surfaces),
            column_type=log.item_id_type,
            count_parts=(
                f'SELECT COUNT(*) FROM ({" UNION ALL ".join(arms)}) AS "_arms"',
            ),
        ),
    )
