"""Sidecar-driven candidate `mode: source` config generator for `init`.

`generate_source_init_config` is a pure function of `(emit, code version)`
(design doc § `init --mode source` inference contract): one `state` table per
records kind and one `junction` table per `membership__<K>__<p>` table. One
`events` stub named `versions` — an active source per tracked-property kind,
membership sources and lifecycle-only kinds appended commented-out; fully
commented when no kind carries a tracked property.
Absent `columns` / `only` / `ignore` propose the full classified default
(source's own absent-selection rule), so no column enumeration is needed
here; `slice_only` columns are never proposed and each gets one
'slice-only-column-omitted' notice. Two auto-derived names that collide
(underscore-bearing identifiers) emit the later proposal commented, with a
collision note — the emitted config always parses and plans clean.

The `keys:` proposal shares the key-election `init` contract's cross-mode
menu (`exporters.keys_init.propose_key_election` / `render_keys_block`) with
dimensional and streaming's engines: uniform `record_index` active for every
kind, with each kind's resolvable alternatives (`record_id` always,
`presentation_id` where the registry claims the kind) offered as
swap-not-join comments.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

from fabulexa_forge.errors import SourceHistoryTrackedRequired
from fabulexa_forge.exporters.init_annotations import (
    scenario_comment_lines,
    table_description,
)
from fabulexa_forge.exporters.keys_init import propose_key_election, render_keys_block
from fabulexa_forge.exporters.notices import Notice
from fabulexa_forge.exporters.slice_only import is_slice_only

if TYPE_CHECKING:
    from fabulexa_forge.exporters.notices import NoticeSink
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import Sidecar

#: The `prop__` value-column name prefix.
_PROP_PREFIX = "prop__"


@dataclass(frozen=True)
class _StateUnit:
    """One proposed `state` table: one records kind, named verbatim."""

    name: str
    kind: str


@dataclass(frozen=True)
class _JunctionUnit:
    """One proposed `junction` table: one per membership table
    (`name` = `<K>_<p>`)."""

    name: str
    owner_kind: str
    property: str


def _proposed_units(sidecar: "Sidecar") -> "tuple[_StateUnit | _JunctionUnit, ...]":
    """One unit per records kind and one per `membership__<K>__<p>` table.

    Args:
        sidecar: The open emit's sidecar.

    Returns:
        The proposed units, sidecar table-declaration order.
    """
    units: "list[_StateUnit | _JunctionUnit]" = []
    for table in sidecar.tables():
        if table.category == "records":
            kind = table.record_kind
            assert kind is not None, "records table must declare record_kind"
            units.append(_StateUnit(name=kind, kind=kind))
        elif table.category == "membership":
            owner_kind = table.record_kind
            property_name = table.property
            assert owner_kind is not None and property_name is not None, (
                "membership table must declare record_kind and property"
            )
            units.append(
                _JunctionUnit(
                    name=f"{owner_kind}_{property_name}",
                    owner_kind=owner_kind,
                    property=property_name,
                )
            )
    return tuple(units)


def _kind_has_tracked_property(sidecar: "Sidecar", kind: str) -> bool:
    """Whether any `prop__` column of a kind's records table is class-`tracked`.

    Args:
        sidecar: The open emit's sidecar.
        kind: The records kind.

    Returns:
        True iff some `prop__` column declares `temporal_class: tracked`.

    Raises:
        TemporalClassUnavailableError: A consulted column's temporal pair is
            unavailable (non-conformant emit).
    """
    table_name = f"records__{kind}"
    for col in sidecar.columns(table_name):
        if not col.name.startswith(_PROP_PREFIX):
            continue
        if sidecar.temporal_class(table_name, col.name) == "tracked":
            return True
    return False


# ---------------------------------------------------------------------------
# `source.tables` proposal
# ---------------------------------------------------------------------------


def _slice_only_notices_for_kind(
    sidecar: "Sidecar", kind: str, notice_sink: "NoticeSink"
) -> None:
    """Emit one 'slice-only-column-omitted' notice per slice_only column.

    Args:
        sidecar: The open emit's sidecar.
        kind: The records kind.
        notice_sink: Receiver for the notices.

    Raises:
        TemporalClassUnavailableError: A consulted column's temporal pair is
            unavailable (non-conformant emit).
    """
    table_name = f"records__{kind}"
    for col in sidecar.columns(table_name):
        if not col.name.startswith(_PROP_PREFIX):
            continue
        if is_slice_only(sidecar, kind, col.name):
            notice_sink(
                Notice(
                    code="slice-only-column-omitted",
                    message=(
                        f"kind '{kind}': column '{col.name}' is temporal_class:"
                        " slice_only; omitted from the source init proposal"
                    ),
                )
            )


def _write_collision_note(w: Callable[[str], None], name: str) -> None:
    """Write the shared name-collision comment above a commented-out proposal.

    Args:
        w: Line-writing callable.
        name: The colliding output name.
    """
    w(
        f"    # NOTE: name '{name}' collides with an earlier proposal above;"
        " rename one before uncommenting"
    )


def _write_state_unit(
    w: Callable[[str], None],
    unit: _StateUnit,
    commented: bool,
    sidecar: "Sidecar",
) -> None:
    """Write one proposed `state` table entry — one whole-kind stub. A name
    collision comments out the whole entry instead, with a collision note.

    Args:
        w: Line-writing callable.
        unit: The proposed unit.
        commented: True when a same-named proposal was already emitted.
        sidecar: The open emit's sidecar.
    """
    description = table_description(sidecar, f"records__{unit.kind}")
    prefix = "    # " if commented else "    "
    if commented:
        _write_collision_note(w, unit.name)
    if description is not None:
        w(f"    # {description}")
    w(f"{prefix}- name: {unit.name}")
    w(f"{prefix}  kind: {unit.kind}")


def _write_junction_unit(
    w: Callable[[str], None],
    unit: _JunctionUnit,
    commented: bool,
    sidecar: "Sidecar",
) -> None:
    """Write one proposed `junction` table entry, mirroring
    `_write_state_unit`. No `where` is ever proposed.

    Args:
        w: Line-writing callable.
        unit: The proposed unit.
        commented: True when a same-named proposal was already emitted.
        sidecar: The open emit's sidecar.
    """
    description = table_description(
        sidecar, f"membership__{unit.owner_kind}__{unit.property}"
    )
    prefix = "    # " if commented else "    "
    if commented:
        _write_collision_note(w, unit.name)
    if description is not None:
        w(f"    # {description}")
    w(f"{prefix}- name: {unit.name}")
    w(f"{prefix}  membership: {{kind: {unit.owner_kind}, property: {unit.property}}}")


def _write_tables_block(
    w: Callable[[str], None], sidecar: "Sidecar", notice_sink: "NoticeSink"
) -> None:
    """Write the `source.tables` proposal — one entry per sidecar table.

    Args:
        w: Line-writing callable.
        sidecar: The open emit's sidecar.
        notice_sink: Receiver for slice-only-column-omitted notices.
    """
    units = _proposed_units(sidecar)
    if not units:
        return
    w("  tables:")
    seen: set[str] = set()
    for unit in units:
        commented = unit.name in seen
        seen.add(unit.name)
        if isinstance(unit, _StateUnit):
            _slice_only_notices_for_kind(sidecar, unit.kind, notice_sink)
            _write_state_unit(w, unit, commented, sidecar)
        else:
            _write_junction_unit(w, unit, commented, sidecar)


# ---------------------------------------------------------------------------
# `source.events` proposal
# ---------------------------------------------------------------------------


def _write_events_block(
    w: Callable[[str], None], sidecar: "Sidecar", known_kinds: tuple[str, ...]
) -> None:
    """Write the `source.events` stub, named `versions`.

    An active source per tracked-property kind; membership sources and
    lifecycle-only kinds (no tracked property) appended commented-out. When
    no kind carries a tracked property, the whole block — name included — is
    commented out under a note that the emit's history is lifecycle-only.

    Args:
        w: Line-writing callable.
        sidecar: The open emit's sidecar.
        known_kinds: Every kind with a declared records table, sidecar order.

    Raises:
        TemporalClassUnavailableError: A consulted column's temporal pair is
            unavailable (non-conformant emit).
    """
    tracked = [k for k in known_kinds if _kind_has_tracked_property(sidecar, k)]
    lifecycle_only = [k for k in known_kinds if k not in tracked]
    memberships = [
        unit for unit in _proposed_units(sidecar) if isinstance(unit, _JunctionUnit)
    ]

    if not tracked:
        w(
            "  # events:  # this emit's declared history is lifecycle-only"
            " (create/deactivation"
        )
        w(
            "  #          # spine events only) -- no kind carries a tracked"
            " property; uncomment to opt in"
        )
        w("  #   name: versions")
        w("  #   sources:")
        for kind in lifecycle_only:
            w(f"  #     - kind: {kind}")
        for unit in memberships:
            w(
                f"  #     - membership: {{kind: {unit.owner_kind},"
                f" property: {unit.property}}}"
            )
        return

    w("  events:")
    w("    name: versions")
    w("    sources:")
    for kind in tracked:
        w(f"      - kind: {kind}")
    for kind in lifecycle_only:
        w(f"      # - kind: {kind}  # lifecycle-only: no tracked property")
    for unit in memberships:
        w(
            f"      # - membership: {{kind: {unit.owner_kind},"
            f" property: {unit.property}}}"
        )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def _build_candidate_yaml(emit: "Emit", notice_sink: "NoticeSink") -> str:
    """Build a commented candidate `mode: source` YAML config from the sidecar.

    Args:
        emit: The open emit. Its sidecar must carry per-column
            `history_tracked` flags (checked by `generate_source_init_config`
            before this is called).
        notice_sink: Receiver for slice-only-column-omitted notices.

    Returns:
        A YAML string with candidate config and inline comments.
    """
    sidecar = emit.sidecar
    known_kinds = sidecar.record_kinds()
    proposal = propose_key_election(sidecar)

    buf = io.StringIO()

    def w(line: str = "") -> None:
        buf.write(line + "\n")

    scenario_lines = scenario_comment_lines(sidecar)
    if scenario_lines:
        for line in scenario_lines:
            w(line)
        w("")
    w("# Candidate source export config — generated by `fabulexa-forge init`")
    w("# This is a starting point. Review every table / junction / events proposal.")
    w(
        "# Table, junction, and events declarations are AUTHOR-AUTHORITATIVE —"
        " confirm, split, or rename each."
    )
    w("")
    w("mode: source")
    w("")
    for line in render_keys_block(proposal):
        w(line)
    w("source:")
    _write_tables_block(w, sidecar, notice_sink)
    _write_events_block(w, sidecar, known_kinds)

    return buf.getvalue()


def generate_source_init_config(emit: "Emit", notice_sink: "NoticeSink") -> str:
    """Generate a commented candidate `mode: source` export config from an emit.

    A pure function of `(emit, code version)`: consumes kinds, membership
    tables, per-column temporal classes, and the
    `presentation_keys` registry — never the role registries. Proposal order
    follows the sidecar's table declaration order; two auto-derived names
    that collide emit the later proposal commented, with a collision note —
    the emitted config always parses and plans clean (design doc § `init
    --mode source` inference contract).

    Also annotates the output through the emit's documentation view
    (`Sidecar.documentation()`, shared with the other two `init` engines via
    `exporters.init_annotations`): a scenario comment block at the top when
    `scenario_description` is declared, each `state`/`junction` stub's source
    table's `tables[].description` — inside commented alternatives too.
    Comments only; undocumented items get no comment.

    Args:
        emit: The open emit.
        notice_sink: Receiver for proposal notices.

    Returns:
        A YAML string: a commented candidate `mode: source` config, with a
        proposed `keys:` block, one `state` table stub per records kind /
        one `junction` stub per membership table, and a `versions` events
        stub (fully commented when no kind
        carries a tracked property).

    Raises:
        SourceHistoryTrackedRequired: The sidecar predates per-column
            `history_tracked` flags — a candidate config that cannot export
            is not proposed.
        PresentationKeysInvalidError: The sidecar's `presentation_keys` block
            is present and incoherent.
        TemporalClassUnavailableError: A consulted column's temporal pair is
            unavailable (non-conformant emit).
    """
    if not emit.sidecar.history_tracked_available():
        raise SourceHistoryTrackedRequired(
            "source export requires per-column history_tracked flags; this"
            " emit predates them"
        )
    return _build_candidate_yaml(emit, notice_sink)
