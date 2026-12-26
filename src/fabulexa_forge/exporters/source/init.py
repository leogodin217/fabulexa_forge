"""Registry-driven candidate `mode: source` config generator for `init`.

`generate_source_init_config` is a pure function of `(emit, code version)`
proposed from the registries, never from table names (source.md § `init
--mode source` inference contract): one active `state` table per type named for
the type, then one per engine kind named for the kind without the contract's
engine namespace (`engine__decision` -> `decision`); every collection's junction
offered commented, its name left for the author; one `events` stub named
`versions` whose active sources are the shipped kinds carrying a tracked
property, an engine kind's under its short name as `item_type`.
A proposed name equal to an earlier active one is written commented with the
collision note.
A kind's reference property whose every target kind gets no active table
(reachable only when a collision comments an engine kind's table) is written
as an `ignore:` entry on the kind's state table (`prop__<p>`, plus
`ref_kind__<p>` for an any-kind reference) and on its active `versions` source
(bare `<p>`), each preceded by a comment naming the property and its targets
and saying to delete the entry when that table is uncommented; so the unedited
proposal ships no reference into a table it comments out.
Absent `columns` / `where` propose the full classified default (source's own
absent-selection rule), so no column enumeration is active; a type with more
than one origin entry carries one commented `columns:` line adding `origin`
and `origin_number` to that default (docs/architecture/origin-columns.md).
Every date is proposed as epoch time, under one comment that says it is a
starting point (`_DATES_NOTE`): a table's own times (`created_sim_time`), the
log's, and each column the sidecar marks an instant. A marked length of time is
offered commented, its unit the author's (`init_annotations.render_lines`); a
column without a mark gets neither.
`slice_only`
columns are never proposed and each gets one 'slice-only-column-omitted'
notice.

The `keys:` proposal shares the key-election `init` contract's cross-mode
menu (`exporters.keys_init.propose_key_election` / `render_keys_block`) with
dimensional and streaming's engines.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from fabulexa_forge.exporters.init_annotations import (
    ORIGIN_LEFT_OUT,
    comment_out,
    origin_comment,
    other_formats,
    propose_title,
    render_lines,
    scenario_comment_lines,
)
from fabulexa_forge.exporters.instant_formats import SOURCE_FORMAT
from fabulexa_forge.exporters.keys_init import propose_key_election, render_keys_block
from fabulexa_forge.exporters.slice_only import is_slice_only
from fabulexa_forge.exporters.source.plan import default_column_names
from fabulexa_forge.notices import Notice
from fabulexa_forge.reader.records_columns import (
    PROP_PREFIX,
    RECORDS_TABLE_PREFIX,
    structural_instant_columns,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fabulexa_forge.config.models import KeySurface
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import OriginEntry, Sidecar

#: The events stub's name — the source mode's default event log.
_EVENTS_NAME: Final[str] = "versions"

#: The engine namespace: every engine kind's name is this plus its name
#: (contract § Records-category tables; `engine_owned` ⇔ an `engine__` name).
_ENGINE_NAMESPACE: Final[str] = "engine__"

#: What the proposal says once, above every table, of the format it gives each
#: date.
_DATES_NOTE: Final[tuple[str, ...]] = (
    f"# Every date below is proposed as {SOURCE_FORMAT}, whole seconds since"
    " 1970-01-01 00:00 UTC.",
    "# That is a starting point, not a recommendation: decide what this company's"
    " application database would do.",
    f"# The other formats: {other_formats(SOURCE_FORMAT)}.",
    "# A table's own time (created_sim_time) or the log's (event_sim_time) taken out"
    " of `render` is a timestamp.",
)

#: The log's `render:`, unindented: its own time is its one key.
_LOG_RENDER: Final[tuple[str, ...]] = (
    "render:",
    f"  event_sim_time: {SOURCE_FORMAT}",
)

#: The comment under the active `versions` stub's `sources:` naming a source's own
#: `render`. The proposal elects none there: a source takes its kind's table's
#: election, and the setting is for a log exported without that table.
_SOURCE_RENDER_NOTE: Final[tuple[str, ...]] = (
    f"# a source's render: {{<property>: {{instant: {SOURCE_FORMAT}}}}} shows a"
    " property that is an instant as epoch time in changes;",
    "# a table of the kind that publishes the property must elect the same",
)

#: Indent of a `source.tables` entry line.
_ENTRY_INDENT: Final[str] = "    "


def _slice_only_notices(sidecar: Sidecar, kind: str, notice_sink: NoticeSink) -> None:
    """Emit one 'slice-only-column-omitted' notice per slice_only column.

    Args:
        sidecar: The open emit's sidecar.
        kind: A type or engine kind.
        notice_sink: Receiver for the notices.

    Raises:
        TemporalClassUnavailableError: A consulted column's temporal pair is
            unavailable (non-conformant emit).
    """
    for col in sidecar.columns(f"{RECORDS_TABLE_PREFIX}{kind}"):
        if col.name.startswith(PROP_PREFIX) and is_slice_only(sidecar, kind, col.name):
            notice_sink(
                Notice(
                    code="slice-only-column-omitted",
                    message=(
                        f"kind '{kind}': column '{col.name}' is temporal_class:"
                        " slice_only; omitted from the source init proposal"
                    ),
                )
            )


def _has_tracked_property(sidecar: Sidecar, kind: str) -> bool:
    """Whether any `prop__` column of a kind's records table is class-`tracked`.

    Args:
        sidecar: The open emit's sidecar.
        kind: A type or engine kind.

    Returns:
        True iff some `prop__` column declares `temporal_class: tracked`.

    Raises:
        TemporalClassUnavailableError: A consulted column's temporal pair is
            unavailable (non-conformant emit).
    """
    table_name = f"{RECORDS_TABLE_PREFIX}{kind}"
    return any(
        col.name.startswith(PROP_PREFIX)
        and sidecar.temporal_class(table_name, col.name) == "tracked"
        for col in sidecar.columns(table_name)
    )


@dataclass(frozen=True)
class _KindProposal:
    """One records kind's state-table proposal."""

    kind: str
    """The kind name, as the sidecar's registry keys it."""
    name: str
    """The proposed table name — and, for an engine kind, its `item_type`."""
    engine: bool
    """Whether the kind is an engine kind (its source carries `item_type`)."""
    description: str | None
    """The kind's registry description."""
    origins: Mapping[str, OriginEntry]
    """The kind's origin entries; empty for an engine kind."""
    active: bool
    """False when `name` equals an earlier active proposal's (the collision)."""


def _kind_proposals(sidecar: Sidecar) -> tuple[_KindProposal, ...]:
    """Every records kind's proposal: types, then engine kinds, each in name
    order.

    A type is named for itself; an engine kind for its name with the engine
    namespace removed. A name equal to an earlier active proposal's is
    inactive.

    Args:
        sidecar: The open emit's sidecar.

    Returns:
        The proposals.
    """
    proposals: list[_KindProposal] = [
        _KindProposal(
            kind=name,
            name=name,
            engine=False,
            description=entry.description,
            origins=entry.origins,
            active=True,
        )
        for name, entry in sidecar.types().items()
    ]
    taken = {proposal.name for proposal in proposals}
    for name, engine_entry in sidecar.engine_kinds().items():
        short = name.removeprefix(_ENGINE_NAMESPACE)
        proposals.append(
            _KindProposal(
                kind=name,
                name=short,
                engine=True,
                description=engine_entry.description,
                origins={},
                active=short not in taken,
            )
        )
        taken.add(short)
    return tuple(proposals)


@dataclass(frozen=True)
class _UnshippedReference:
    """A kind's reference property whose every target kind the proposal ships
    no active table for."""

    property: str
    """The bare property name `<p>` (the events-source `ignore` entry)."""
    columns: tuple[str, ...]
    """The state-table `ignore` entries: `prop__<p>`, then `ref_kind__<p>` for an
    any-kind reference."""
    targets: tuple[str, ...]
    """The target kinds, sidecar order, for the comment."""


def _unshipped_references(
    sidecar: Sidecar, kind: str, shipped: frozenset[str]
) -> tuple[_UnshippedReference, ...]:
    """A kind's non-slice_only reference properties whose every target kind is
    outside `shipped`, sidecar column order.

    A reference naming no target kind at all (an any-kind reference with an
    empty `references_kinds`) points into no table and is not listed.

    Args:
        sidecar: The open emit's sidecar.
        kind: A kind with an active state stub.
        shipped: The kinds the proposal gives an active state table.

    Returns:
        One entry per such property; empty when there is none.

    Raises:
        TemporalClassUnavailableError: A consulted column's temporal pair is
            unavailable (non-conformant emit).
    """
    found: list[_UnshippedReference] = []
    for col in sidecar.columns(f"{RECORDS_TABLE_PREFIX}{kind}"):
        if not col.name.startswith(PROP_PREFIX):
            continue
        if col.references is not None:
            targets: tuple[str, ...] = (col.references,)
        elif col.references_kinds is not None:
            targets = col.references_kinds
        else:
            continue
        if not targets or not shipped.isdisjoint(targets):
            continue
        if is_slice_only(sidecar, kind, col.name):
            continue
        kind_column = col.references_kind_column
        found.append(
            _UnshippedReference(
                property=col.name[len(PROP_PREFIX) :],
                columns=(
                    (col.name,) if kind_column is None else (col.name, kind_column)
                ),
                targets=targets,
            )
        )
    return tuple(found)


def _ignore_lines(
    indent: str,
    unshipped: tuple[_UnshippedReference, ...],
    entries: tuple[str, ...],
    where: str,
) -> list[str]:
    """The per-property comments and the one `ignore:` line of a proposal entry.

    Args:
        indent: The entry's key indent.
        unshipped: The kind's unshipped references, sidecar order.
        entries: The `ignore:` list, in the entry's vocabulary.
        where: Where the targets' commented-out table sits, `above` or `below`.

    Returns:
        One comment per property, then `ignore: [...]`; `[]` when `unshipped`
        is empty.
    """
    if not unshipped:
        return []
    comments = [
        f"{indent}# {ref.property} references {', '.join(ref.targets)}, whose"
        f" table{'s are' if len(ref.targets) > 1 else ' is'} proposed commented"
        f" out {where}; delete this entry if you uncomment"
        f" {'them' if len(ref.targets) > 1 else 'it'}"
        for ref in unshipped
    ]
    return [*comments, f"{indent}ignore: [{', '.join(entries)}]"]


def _collision_note(name: str) -> str:
    """The note heading a proposal commented out for its name's collision.

    Args:
        name: The colliding proposed name.

    Returns:
        The note text, without indent or comment marker.
    """
    return (
        f"NOTE: name '{name}' collides with an earlier proposal above;"
        " rename one before uncommenting"
    )


def _origin_columns_lines(
    sidecar: Sidecar,
    proposal: _KindProposal,
    unshipped: tuple[_UnshippedReference, ...],
    identity_surface: KeySurface,
) -> list[str]:
    """The commented `columns:` line that adds `origin` and `origin_number`.

    `columns` states a table's whole projection, so the line names the two and
    then every column the entry ships without it: the default set less the
    entry's own `ignore:`.

    Args:
        sidecar: The open emit's sidecar.
        proposal: The kind's proposal.
        unshipped: The kind's unshipped references, which `ignore:` names.
        identity_surface: The kind's proposed key election.

    Returns:
        The sentence saying why they are left out, then the line; `[]` for a
        kind with fewer than two origin entries.
    """
    if len(proposal.origins) < 2:
        return []
    ignored = {column for ref in unshipped for column in ref.columns}
    shipped = [
        column
        for column in default_column_names(sidecar, proposal.kind, identity_surface)
        if column not in ignored
    ]
    instead = "; uncomment in place of `ignore`" if ignored else ""
    indent = f"{_ENTRY_INDENT}  "
    return [
        f"{indent}# {ORIGIN_LEFT_OUT}{instead}",
        f"{indent}# columns: [{', '.join(['origin', 'origin_number', *shipped])}]",
    ]


def _state_stub(
    sidecar: Sidecar,
    proposal: _KindProposal,
    unshipped: tuple[_UnshippedReference, ...],
    identity_surface: KeySurface,
) -> list[str]:
    """One kind's `state` stub: active, or commented under the collision note.

    Args:
        sidecar: The open emit's sidecar.
        proposal: The kind's proposal.
        unshipped: The kind's unshipped references (`_unshipped_references`);
            () for an inactive proposal.
        identity_surface: The kind's proposed key election.

    Returns:
        The stub's lines: its comments, then `- name: <name>` / `kind: <kind>`
        (commented when the proposal is inactive), then the commented origin
        `columns:` line (`_origin_columns_lines`), then the per-property
        comment lines and the `ignore:` line when `unshipped` is non-empty,
        then the `render:` of its times (`_state_render_lines`).
    """
    lines: list[str] = []
    if not proposal.active:
        lines.append(f"{_ENTRY_INDENT}# {_collision_note(proposal.name)}")
    if proposal.description is not None:
        lines.append(f"{_ENTRY_INDENT}# {proposal.description}")
    if len(proposal.origins) > 1:
        lines.append(f"{_ENTRY_INDENT}# {origin_comment(proposal.origins)}")
        lines.append(
            f"{_ENTRY_INDENT}# `where: {{origin: <id>}}` splits this table by"
            " origin and shows no column"
        )
    if sidecar.table(f"{RECORDS_TABLE_PREFIX}{proposal.kind}").rows == 0:
        lines.append(f"{_ENTRY_INDENT}# {proposal.kind} has no rows in this emit")
    marker = "" if proposal.active else "# "
    lines.append(f"{_ENTRY_INDENT}{marker}- name: {proposal.name}")
    lines.append(f"{_ENTRY_INDENT}{marker}  kind: {proposal.kind}")
    lines.extend(_origin_columns_lines(sidecar, proposal, unshipped, identity_surface))
    lines.extend(
        _ignore_lines(
            f"{_ENTRY_INDENT}  ",
            unshipped,
            tuple(column for ref in unshipped for column in ref.columns),
            "below",
        )
    )
    render = _state_render_lines(sidecar, proposal.kind)
    lines.extend(render if proposal.active else comment_out(render, _ENTRY_INDENT))
    return lines


def _state_render_lines(sidecar: Sidecar, kind: str) -> list[str]:
    """The `render:` lines of one kind's state stub.

    Args:
        sidecar: The open emit's sidecar.
        kind: A type or engine kind.

    Returns:
        `render_lines` over the kind's columns, less its `slice_only` ones.
    """
    return render_lines(
        [
            (col.name, col)
            for col in sidecar.columns(f"{RECORDS_TABLE_PREFIX}{kind}")
            if not (
                col.name.startswith(PROP_PREFIX)
                and is_slice_only(sidecar, kind, col.name)
            )
        ],
        f"{_ENTRY_INDENT}  ",
        form=SOURCE_FORMAT,
        note=None,
        own_times=structural_instant_columns("records"),
    )


def _collections(sidecar: Sidecar) -> list[tuple[str, str]]:
    """Every collection as `(owner, property)`, in junction-proposal order.

    Owners are the types then the engine kinds, each in name order; each
    owner's collections in registry order.

    Args:
        sidecar: The open emit's sidecar.

    Returns:
        The `(owner, property)` pairs.
    """
    owners = [
        *((name, entry.collections) for name, entry in sidecar.types().items()),
        *((name, entry.collections) for name, entry in sidecar.engine_kinds().items()),
    ]
    return [(owner, prop) for owner, props in owners for prop in props]


def _junction_stub(sidecar: Sidecar, owner: str, prop: str) -> list[str]:
    """One collection's commented `junction` stub, its name left for the author.

    The membership table is located through `Sidecar.membership_table`; its
    entry's description is written beside the name.

    Args:
        sidecar: The open emit's sidecar.
        owner: The collection's owning kind.
        prop: The collection property.

    Returns:
        The stub's lines, every one commented out, the `render:` of its times
        last (`render_lines`).
    """
    table = sidecar.membership_table(owner, prop)
    description = table.description
    suffix = "" if description is None else f"  # {description}"
    return [
        f"{_ENTRY_INDENT}# - name: <name this {owner}.{prop} junction>{suffix}",
        f"{_ENTRY_INDENT}#   membership: {{kind: {owner}, property: {prop}}}",
        *comment_out(
            render_lines(
                [(col.name, col) for col in table.columns],
                f"{_ENTRY_INDENT}  ",
                form=SOURCE_FORMAT,
                note=None,
                own_times=structural_instant_columns("membership"),
            ),
            _ENTRY_INDENT,
        ),
    ]


def _tables_block(
    sidecar: Sidecar,
    proposals: tuple[_KindProposal, ...],
    unshipped: dict[str, tuple[_UnshippedReference, ...]],
    election: Mapping[str, KeySurface],
) -> list[str]:
    """The `source.tables` proposal: kind stubs, then junction stubs.

    Args:
        sidecar: The open emit's sidecar.
        proposals: Every records kind's proposal (`_kind_proposals`).
        unshipped: Each active proposal's kind's unshipped references.
        election: The proposed key election, per kind.

    Returns:
        The block's lines; `[]` when the emit declares no type, engine kind
        or collection.
    """
    body = [
        *(
            line
            for proposal in proposals
            for line in _state_stub(
                sidecar,
                proposal,
                unshipped.get(proposal.kind, ()),
                election[proposal.kind],
            )
        ),
        *(
            line
            for owner, prop in _collections(sidecar)
            for line in _junction_stub(sidecar, owner, prop)
        ),
    ]
    return ["  tables:", *body] if body else []


def _source_entry(proposal: _KindProposal, comment: str | None) -> list[str]:
    """One records `versions` source entry, unindented and uncommented.

    Args:
        proposal: The kind's proposal.
        comment: A trailing comment on the `- kind:` line, or None.

    Returns:
        `- kind: <kind>`, then `  item_type: <name>` for an engine kind.
    """
    suffix = "" if comment is None else f"  # {comment}"
    head = f"- kind: {proposal.kind}{suffix}"
    return [head, f"  item_type: {proposal.name}"] if proposal.engine else [head]


def _events_block(
    sidecar: Sidecar,
    proposals: tuple[_KindProposal, ...],
    unshipped: dict[str, tuple[_UnshippedReference, ...]],
) -> list[str]:
    """The `source.events` stub, named `versions`, its own time as epoch time.

    Under `sources:`, the comment naming a source's own `render`
    (`_SOURCE_RENDER_NOTE`). One active source per active proposal with a
    tracked property (types, then engine kinds), each carrying the per-property
    comment lines and the
    `ignore:` line of its unshipped references; untracked kinds, kinds whose
    table is commented for a collision and every collection's membership
    source as commented entries. The whole stub is commented when no active
    proposal has a tracked property, or when an active table already holds
    the name `versions` (with the collision note); commented entries get no
    `ignore:`.

    Args:
        sidecar: The open emit's sidecar.
        proposals: Every records kind's proposal (`_kind_proposals`).
        unshipped: Each active proposal's kind's unshipped references.

    Returns:
        The stub's lines.

    Raises:
        TemporalClassUnavailableError: A consulted column's temporal pair is
            unavailable (non-conformant emit).
    """
    tracked = [
        proposal
        for proposal in proposals
        if proposal.active and _has_tracked_property(sidecar, proposal.kind)
    ]
    alternatives = [
        *(
            line
            for proposal in proposals
            if proposal not in tracked
            for line in _source_entry(
                proposal,
                (
                    "lifecycle-only: no tracked property"
                    if proposal.active
                    else _collision_note(proposal.name)
                ),
            )
        ),
        *(
            f"- membership: {{kind: {owner}, property: {prop}}}"
            for owner, prop in _collections(sidecar)
        ),
    ]
    if tracked and not any(
        proposal.active and proposal.name == _EVENTS_NAME for proposal in proposals
    ):
        return [
            "  events:",
            f"    name: {_EVENTS_NAME}",
            *(f"    {line}" for line in _LOG_RENDER),
            "    sources:",
            *(f"      {line}" for line in _SOURCE_RENDER_NOTE),
            *(
                line
                for proposal in tracked
                for line in (
                    *(f"      {entry}" for entry in _source_entry(proposal, None)),
                    *_ignore_lines(
                        "        ",
                        unshipped[proposal.kind],
                        tuple(ref.property for ref in unshipped[proposal.kind]),
                        "above",
                    ),
                )
            ),
            *(f"      # {line}" for line in alternatives),
        ]
    if tracked:
        note = [f"  # {_collision_note(_EVENTS_NAME)}"]
    else:
        note = [
            "  # this emit's declared history is lifecycle-only (create/deactivation"
            " spine events only)",
            "  # -- no kind carries a tracked property; uncomment to opt in",
        ]
    return [
        *note,
        "  # events:",
        f"  #   name: {_EVENTS_NAME}",
        *(f"  #   {line}" for line in _LOG_RENDER),
        "  #   sources:",
        *(
            f"  #     {entry}"
            for proposal in tracked
            for entry in _source_entry(proposal, None)
        ),
        *(f"  #     {line}" for line in alternatives),
    ]


def generate_source_init_config(emit: Emit, notice_sink: NoticeSink) -> str:
    """A commented candidate `mode: source` config, a pure function of
    (emit, code version), proposed from the registries, never from table names
    (source.md § `init --mode source` inference contract).

    In order: the scenario comment block when declared; header comments;
    `mode: source`; the cross-mode `keys` block (unchanged); `source:`, the
    comment on its dates (`_DATES_NOTE`) and `tables:` holding
    1. one active `state` stub per type (`Sidecar.types()`) in name order,
       then per engine kind (`Sidecar.engine_kinds()`) in name order; a
       type's named for the type, an engine kind's for its kind name with the
       contract's engine namespace removed (`engine__decision` ->
       `decision`); `kind: <kind>`; comments: the registry description when
       present; on a type with more than one origin entry
       `origin_comment(...)`, a note that `where` can split by `origin`, and
       a commented `columns:` line that ships `origin` and `origin_number`
       under the sentence saying why they are left out; on a kind whose
       records table has zero rows a note saying so. A proposed name equal
       to an earlier active proposal's (an engine kind whose short name
       equals a type's) is written commented under the collision note; a
       `render:` electing `epoch_seconds` for each of the table's own times and
       each instant the sidecar marks, and offering each marked length of time
       commented;
    2. one commented junction stub per collection: owners in the order of
       1, each owner's collections in registry order
       (`TypeEntry.collections` / `EngineKindEntry.collections`), each located
       through `Sidecar.membership_table(owner, property)` (its
       `description` beside it), `name` left for the author, with the same
       `render:`;
    then the `versions` events stub, its `render:` electing `epoch_seconds` for
    the log's own time, a comment under its `sources:` naming a source's own
    `render`: one active source per active kind
    proposal with a `tracked` `prop__` column (types, then engine kinds,
    each in name order), an engine kind's carrying `item_type: <its short
    name>`; untracked kinds, collision-commented engine kinds and every
    collection's membership source as commented entries; the whole stub
    commented when no active kind has a tracked column, or (with the
    collision note) when an active table is named `versions`. For each
    active kind's non-`slice_only` reference property whose every target
    kind gets no active table (`_unshipped_references`; reachable only when
    a collision comments an engine kind's table), the kind's state stub
    carries `ignore:` listing `prop__<p>` (plus `ref_kind__<p>` for an
    any-kind reference) and its active `versions` source carries `ignore:`
    listing `<p>`, sidecar column order, each line preceded per property by
    a comment naming the property, its target kinds, that their table is
    proposed commented out, and that the entry is deleted when that table is
    uncommented; a reference with a shipped target is kept. Never proposes an
    active `where` or `columns`. One `slice-only-column-omitted` notice per
    `slice_only` `prop__` column of every kind, types then engine kinds.
    Never composes a membership table name.

    Args:
        emit: The open emit.
        notice_sink: Receiver for `slice-only-column-omitted` notices.

    Returns:
        The YAML text.

    Raises:
        PresentationKeysInvalidError: The presentation_keys block is incoherent.
        TemporalClassUnavailableError: A consulted column's temporal pair is
            unavailable (non-conformant emit).
    """
    sidecar = emit.sidecar
    keys_proposal = propose_key_election(sidecar)
    for kind in (*sidecar.types(), *sidecar.engine_kinds()):
        _slice_only_notices(sidecar, kind, notice_sink)

    proposals = _kind_proposals(sidecar)
    shipped = frozenset(proposal.kind for proposal in proposals if proposal.active)
    unshipped = {
        kind: _unshipped_references(sidecar, kind, shipped) for kind in shipped
    }
    scenario_lines = scenario_comment_lines(sidecar)
    lines = [
        *([*scenario_lines, ""] if scenario_lines else []),
        "# Candidate source export config — generated by `fabulexa-forge init`",
        "# This is a starting point. Review every table / junction / events proposal.",
        "# Table, junction, and events declarations are AUTHOR-AUTHORITATIVE —"
        " confirm, split, or rename each.",
        "",
        *propose_title(sidecar, "application database"),
        "mode: source",
        "",
        *render_keys_block(keys_proposal),
        "source:",
        *(f"  {line}" for line in _DATES_NOTE),
        *_tables_block(sidecar, proposals, unshipped, keys_proposal.active),
        *_events_block(sidecar, proposals, unshipped),
    ]
    return "".join(f"{line}\n" for line in lines)
