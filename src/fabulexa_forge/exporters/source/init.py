"""Registry-driven candidate `mode: source` config generator for `init`.

`generate_source_init_config` is a pure function of `(emit, code version)`
proposed from the registries, never from table names (source.md § `init
--mode source` inference contract): one active `state` table per type named for the
type; every engine kind and every collection's junction offered commented,
its name left for the author; one `events` stub named `versions` whose active
sources are the types carrying a tracked property.
A type's reference property whose every target kind gets no active table (today:
a reference into engine kinds only) is written as an `ignore:` entry on the
type's state table (`prop__<p>`, plus `ref_kind__<p>` for an any-kind
reference) and on its active `versions` source (bare `<p>`), each preceded by a
comment naming the property and its targets and saying to delete the entry when
that table is uncommented; so the unedited proposal ships no reference into a
table it comments out.
Absent `columns` / `where` propose the full classified default (source's own
absent-selection rule), so no column enumeration is needed here; `slice_only`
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
    origin_comment,
    scenario_comment_lines,
)
from fabulexa_forge.exporters.keys_init import propose_key_election, render_keys_block
from fabulexa_forge.exporters.slice_only import is_slice_only
from fabulexa_forge.notices import Notice
from fabulexa_forge.reader.records_columns import PROP_PREFIX, RECORDS_TABLE_PREFIX

if TYPE_CHECKING:
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import Sidecar, TypeEntry

#: The events stub's name — the source mode's default event log.
_EVENTS_NAME: Final[str] = "versions"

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
        kind: A type.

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
class _UnshippedReference:
    """A type's reference property whose every target kind the proposal ships no
    active table for."""

    property: str
    """The bare property name `<p>` (the events-source `ignore` entry)."""
    columns: tuple[str, ...]
    """The state-table `ignore` entries: `prop__<p>`, then `ref_kind__<p>` for an
    any-kind reference."""
    targets: tuple[str, ...]
    """The target kinds, sidecar order, for the comment."""


def _unshipped_references(
    sidecar: Sidecar, type_name: str, shipped: frozenset[str]
) -> tuple[_UnshippedReference, ...]:
    """A type's non-slice_only reference properties whose every target kind is
    outside `shipped`, sidecar column order.

    A reference naming no target kind at all (an any-kind reference with an
    empty `references_kinds`) points into no table and is not listed.

    Args:
        sidecar: The open emit's sidecar.
        type_name: A type with an active state stub.
        shipped: The kinds the proposal gives an active state table.

    Returns:
        One entry per such property; empty when there is none.

    Raises:
        TemporalClassUnavailableError: A consulted column's temporal pair is
            unavailable (non-conformant emit).
    """
    found: list[_UnshippedReference] = []
    for col in sidecar.columns(f"{RECORDS_TABLE_PREFIX}{type_name}"):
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
        if is_slice_only(sidecar, type_name, col.name):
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
        unshipped: The type's unshipped references, sidecar order.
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


def _type_stub(
    sidecar: Sidecar, entry: TypeEntry, unshipped: tuple[_UnshippedReference, ...]
) -> list[str]:
    """One type's active `state` stub, named for the type.

    Args:
        sidecar: The open emit's sidecar.
        entry: The type's registry entry.
        unshipped: The type's unshipped references (`_unshipped_references`).

    Returns:
        The stub's lines: its comments, then `- name: <T>` / `kind: <T>`, then
        the per-property comment lines and the `ignore:` line when `unshipped`
        is non-empty.
    """
    lines: list[str] = []
    if entry.description is not None:
        lines.append(f"{_ENTRY_INDENT}# {entry.description}")
    if len(entry.origins) > 1:
        lines.append(f"{_ENTRY_INDENT}# {origin_comment(entry.origins)}")
        lines.append(
            f"{_ENTRY_INDENT}# `columns` and `where` can read `origin`"
            " (e.g. to split this table by origin)"
        )
    if sidecar.table(f"{RECORDS_TABLE_PREFIX}{entry.name}").rows == 0:
        lines.append(f"{_ENTRY_INDENT}# {entry.name} has no rows in this emit")
    lines.append(f"{_ENTRY_INDENT}- name: {entry.name}")
    lines.append(f"{_ENTRY_INDENT}  kind: {entry.name}")
    lines.extend(
        _ignore_lines(
            f"{_ENTRY_INDENT}  ",
            unshipped,
            tuple(column for ref in unshipped for column in ref.columns),
            "below",
        )
    )
    return lines


def _engine_kind_stub(kind: str, description: str) -> list[str]:
    """One engine kind's commented `state` stub, its name left for the author.

    Args:
        kind: The engine kind name.
        description: The kind's registry description.

    Returns:
        The stub's lines, every one commented out.
    """
    return [
        f"{_ENTRY_INDENT}# - name: <name this {kind} table>  # {description}",
        f"{_ENTRY_INDENT}#   kind: {kind}",
    ]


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
        The stub's lines, every one commented out.
    """
    description = sidecar.membership_table(owner, prop).description
    suffix = "" if description is None else f"  # {description}"
    return [
        f"{_ENTRY_INDENT}# - name: <name this {owner}.{prop} junction>{suffix}",
        f"{_ENTRY_INDENT}#   membership: {{kind: {owner}, property: {prop}}}",
    ]


def _tables_block(
    sidecar: Sidecar, unshipped: dict[str, tuple[_UnshippedReference, ...]]
) -> list[str]:
    """The `source.tables` proposal: type stubs, engine-kind stubs, junctions.

    Args:
        sidecar: The open emit's sidecar.
        unshipped: Each type's unshipped references.

    Returns:
        The block's lines; `[]` when the emit declares no type, engine kind
        or collection.
    """
    body = [
        *(
            line
            for name, entry in sidecar.types().items()
            for line in _type_stub(sidecar, entry, unshipped[name])
        ),
        *(
            line
            for name, entry in sidecar.engine_kinds().items()
            for line in _engine_kind_stub(name, entry.description)
        ),
        *(
            line
            for owner, prop in _collections(sidecar)
            for line in _junction_stub(sidecar, owner, prop)
        ),
    ]
    return ["  tables:", *body] if body else []


def _events_block(
    sidecar: Sidecar, unshipped: dict[str, tuple[_UnshippedReference, ...]]
) -> list[str]:
    """The `source.events` stub, named `versions`.

    One active source per type with a tracked property (name order), each
    carrying the per-property comment lines and the `ignore:` line of its
    unshipped references; types
    without one, engine kinds and every collection's membership source as
    commented entries. The whole stub is commented when no type has a tracked
    property, or when a type named `versions` already holds the name (with
    the collision note); commented entries get no `ignore:`.

    Args:
        sidecar: The open emit's sidecar.
        unshipped: Each type's unshipped references.

    Returns:
        The stub's lines.

    Raises:
        TemporalClassUnavailableError: A consulted column's temporal pair is
            unavailable (non-conformant emit).
    """
    types = sidecar.types()
    tracked = [name for name in types if _has_tracked_property(sidecar, name)]
    alternatives = [
        *(
            f"- kind: {name}  # lifecycle-only: no tracked property"
            for name in types
            if name not in tracked
        ),
        *(f"- kind: {name}  # engine kind" for name in sidecar.engine_kinds()),
        *(
            f"- membership: {{kind: {owner}, property: {prop}}}"
            for owner, prop in _collections(sidecar)
        ),
    ]
    if tracked and _EVENTS_NAME not in types:
        return [
            "  events:",
            f"    name: {_EVENTS_NAME}",
            "    sources:",
            *(
                line
                for name in tracked
                for line in (
                    f"      - kind: {name}",
                    *_ignore_lines(
                        "        ",
                        unshipped[name],
                        tuple(ref.property for ref in unshipped[name]),
                        "above",
                    ),
                )
            ),
            *(f"      # {line}" for line in alternatives),
        ]
    if tracked:
        note = [
            f"  # NOTE: name '{_EVENTS_NAME}' collides with an earlier proposal"
            " above; rename one before uncommenting"
        ]
    else:
        note = [
            "  # this emit's declared history is lifecycle-only (create/deactivation"
            " spine events only)",
            "  # -- no type carries a tracked property; uncomment to opt in",
        ]
    return [
        *note,
        "  # events:",
        f"  #   name: {_EVENTS_NAME}",
        "  #   sources:",
        *(f"  #     - kind: {name}" for name in tracked),
        *(f"  #     {line}" for line in alternatives),
    ]


def generate_source_init_config(emit: Emit, notice_sink: NoticeSink) -> str:
    """A commented candidate `mode: source` config, a pure function of
    (emit, code version), proposed from the registries (source.md § `init --mode
    source` inference contract).

    In order: the scenario comment block when declared; header comments;
    `mode: source`; the cross-mode `keys` block (unchanged); `source:
    tables:` holding
    1. one active state stub per type (`Sidecar.types()`), name order,
       `name: <type>`, `kind: <type>`; comments: `TypeEntry.description` when
       present; on a type with more than one origin entry
       `origin_comment(...)` plus a note that `columns` and `where` can read
       `origin`; on a type whose records table has zero rows a note saying so;
    2. one commented state stub per engine kind (`Sidecar.engine_kinds()`),
       name order, `name` left for the author, `EngineKindEntry.description`
       beside it;
    3. one commented junction stub per collection: owners in the order of 1
       then 2, each owner's collections in registry order
       (`TypeEntry.collections` / `EngineKindEntry.collections`), each located
       through `Sidecar.membership_table(owner, property)` (its
       `description` beside it), `name` left for the author;
    then the `versions` events stub: one active `- kind: <type>` per type
    with a `tracked` `prop__` column (name order); types without one, engine
    kinds, and every collection's membership source as commented entries;
    the whole stub commented when no type has a tracked column. For each
    type's non-`slice_only` reference property whose every target kind gets
    no active table (`_unshipped_references`; shipped = the types), the
    type's state stub carries `ignore:` listing `prop__<p>` (plus
    `ref_kind__<p>` for an any-kind reference) and its active `versions`
    source carries `ignore:` listing `<p>`, sidecar column order, each line
    preceded per property by a comment naming the property, its target
    kinds, that their table is proposed commented out, and that the entry is
    deleted when that table is uncommented; a reference with a shipped
    target is kept. Never proposes `where` or `columns`. One
    `slice-only-column-omitted` notice per `slice_only` `prop__` column of
    every kind that gets a stub, types then engine kinds. A proposed active
    name equal to an earlier active one is written commented with the
    collision note — the only reachable case is the `versions` events stub
    beside a type named `versions` (source.md
    § `init --mode source` inference contract).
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
    proposal = propose_key_election(sidecar)
    for kind in (*sidecar.types(), *sidecar.engine_kinds()):
        _slice_only_notices(sidecar, kind, notice_sink)

    shipped = frozenset(sidecar.types())
    unshipped = {
        name: _unshipped_references(sidecar, name, shipped) for name in shipped
    }
    scenario_lines = scenario_comment_lines(sidecar)
    lines = [
        *([*scenario_lines, ""] if scenario_lines else []),
        "# Candidate source export config — generated by `fabulexa-forge init`",
        "# This is a starting point. Review every table / junction / events proposal.",
        "# Table, junction, and events declarations are AUTHOR-AUTHORITATIVE —"
        " confirm, split, or rename each.",
        "",
        "mode: source",
        "",
        *render_keys_block(proposal),
        "source:",
        *_tables_block(sidecar, unshipped),
        *_events_block(sidecar, unshipped),
    ]
    return "".join(f"{line}\n" for line in lines)
