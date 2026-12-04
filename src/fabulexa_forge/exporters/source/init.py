"""Registry-driven candidate `mode: source` config generator for `init`.

`generate_source_init_config` is a pure function of `(emit, code version)`
proposed from the registries, never from table names (source.md § `init
--mode source` inference contract): one active `state` table per type named for the
type; every engine kind and every collection's junction offered commented,
its name left for the author; one `events` stub named `versions` whose active
sources are the types carrying a tracked property.
Absent `columns` / `where` propose the full classified default (source's own
absent-selection rule), so no column enumeration is needed here; `slice_only`
columns are never proposed and each gets one 'slice-only-column-omitted'
notice.

The `keys:` proposal shares the key-election `init` contract's cross-mode
menu (`exporters.keys_init.propose_key_election` / `render_keys_block`) with
dimensional and streaming's engines.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from fabulexa_forge.exporters.init_annotations import (
    origin_comment,
    scenario_comment_lines,
)
from fabulexa_forge.exporters.keys_init import propose_key_election, render_keys_block
from fabulexa_forge.exporters.notices import Notice
from fabulexa_forge.exporters.slice_only import is_slice_only
from fabulexa_forge.reader.records_columns import PROP_PREFIX, RECORDS_TABLE_PREFIX

if TYPE_CHECKING:
    from fabulexa_forge.exporters.notices import NoticeSink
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


def _type_stub(sidecar: Sidecar, entry: TypeEntry) -> list[str]:
    """One type's active `state` stub, named for the type.

    Args:
        sidecar: The open emit's sidecar.
        entry: The type's registry entry.

    Returns:
        The stub's lines: its comments, then `- name: <T>` / `kind: <T>`.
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


def _tables_block(sidecar: Sidecar) -> list[str]:
    """The `source.tables` proposal: type stubs, engine-kind stubs, junctions.

    Args:
        sidecar: The open emit's sidecar.

    Returns:
        The block's lines; `[]` when the emit declares no type, engine kind
        or collection.
    """
    body = [
        *(
            line
            for entry in sidecar.types().values()
            for line in _type_stub(sidecar, entry)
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


def _events_block(sidecar: Sidecar) -> list[str]:
    """The `source.events` stub, named `versions`.

    One active source per type with a tracked property (name order); types
    without one, engine kinds and every collection's membership source as
    commented entries. The whole stub is commented when no type has a tracked
    property, or when a type named `versions` already holds the name (with
    the collision note).

    Args:
        sidecar: The open emit's sidecar.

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
            *(f"      - kind: {name}" for name in tracked),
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
    the whole stub commented when no type has a tracked column. Never
    proposes `where` or `columns`. One `slice-only-column-omitted` notice per
    `slice_only` `prop__` column of every kind that gets a stub, types then
    engine kinds. A proposed active name equal to an earlier active one is
    written commented with the collision note — the only reachable case is
    the `versions` events stub beside a type named `versions` (source.md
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
        *_tables_block(sidecar),
        *_events_block(sidecar),
    ]
    return "".join(f"{line}\n" for line in lines)
