"""Sidecar-driven candidate `StreamConfig` generator for `init --mode streaming`.

`generate_stream_init_config` is a pure function of `(emit, code version)`
(design doc § `init --mode streaming` inference contract): one live
kind-shaped stream per records kind (`name: <kind>`) — a lifecycle-only
kind's stream proposed live under an advisory comment (deleting it opts
out). Names are sidecar identity verbatim; `init` infers no intent and never
sanitizes. Every `membership__<K>__<p>` table proposes one membership-shaped
stream (`name: <K>_<p>`) inside a fully-commented `content:
membership-events` alternative block.

One name-collision namespace spans both content blocks (a kind-shaped and a
membership-shaped proposal can collide, and the membership auto-name
`<K>_<p>` is itself underscore-ambiguous): the later sidecar-order proposal
is emitted commented out, with a comment naming the collision — the emitted
config always parses and streams clean. Kind and membership `<K>_<p>` names
are table-name segments, topic-legal by construction.
`StreamInitNothingToStream` refuses outright when the emit carries no
records kind.

The `keys:` proposal shares the key-election `init` contract's cross-mode
menu (`exporters.keys_init.propose_key_election` / `render_keys_block`) with
dimensional and source's engines: uniform `record_index` active for every
kind, with each kind's resolvable alternatives (`record_id` always,
`presentation_id` where the registry claims the kind) offered as
swap-not-join comments.

`slice_only` columns are never proposed; one
'slice-only-column-omitted' notice each.

None of `rename` / `kind_label` / `kind_labels` / `where` / `only` / `ignore`
/ `identity` is ever proposed — each is author
intent with no sidecar-derived value, and proposing one would be invention.
The trailing comment names them alongside the never-proposed delivery blocks
(design doc § `init`); proposal output is otherwise unchanged and remains
parse-clean.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable, Literal, Sequence

from fabulexa_forge.errors import StreamInitNothingToStream
from fabulexa_forge.exporters.init_annotations import (
    column_doc_text,
    membership_field_doc_text,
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

_UnitStatus = Literal["live", "collision"]


@dataclass(frozen=True)
class _KindStreamUnit:
    """One proposed kind-shaped stream: one records kind, named verbatim."""

    kind: str
    properties: tuple[str, ...]
    lifecycle_only: bool

    @property
    def name(self) -> str:
        """The proposed stream name: the kind, verbatim."""
        return self.kind


@dataclass(frozen=True)
class _MembershipStreamUnit:
    """One proposed membership-shaped stream: `<K>_<p>`, one per membership table."""

    name: str
    owner_kind: str
    property: str
    fields: tuple[str, ...]


# ---------------------------------------------------------------------------
# Sidecar-driven unit enumeration
# ---------------------------------------------------------------------------


def _kind_properties(sidecar: "Sidecar", kind: str) -> tuple[str, ...]:
    """A kind's `prop__` names, sidecar column order.

    Args:
        sidecar: The open emit's sidecar.
        kind: The records kind.

    Returns:
        Bare property names.
    """
    cols = sidecar.columns(f"records__{kind}")
    return tuple(
        col.name[len(_PROP_PREFIX) :]
        for col in cols
        if col.name.startswith(_PROP_PREFIX)
    )


def _kind_has_tracked_property(
    sidecar: "Sidecar", kind: str, properties: Sequence[str]
) -> bool:
    """Whether any of a kind's selected properties is history-tracked.

    Args:
        sidecar: The open emit's sidecar.
        kind: The records kind.
        properties: The kind's selected bare property names.

    Returns:
        True iff some selected `prop__<p>` column declares `history_tracked: true`.
    """
    cols_by_name = {c.name: c for c in sidecar.columns(f"records__{kind}")}
    return any(
        cols_by_name[f"{_PROP_PREFIX}{prop}"].history_tracked is True
        for prop in properties
    )


def _filter_slice_only(
    sidecar: "Sidecar",
    kind: str,
    properties: Sequence[str],
    notice_sink: "NoticeSink",
) -> tuple[str, ...]:
    """Drop `slice_only` properties, one notice per drop.

    Args:
        sidecar: The open emit's sidecar.
        kind: The records kind.
        properties: The candidate bare property names.
        notice_sink: Receiver for 'slice-only-column-omitted' notices.

    Returns:
        `properties`, minus every `slice_only` entry.

    Raises:
        TemporalClassUnavailableError: Propagated from the reader.
    """
    kept: list[str] = []
    for prop in properties:
        col_name = f"{_PROP_PREFIX}{prop}"
        if is_slice_only(sidecar, kind, col_name):
            notice_sink(
                Notice(
                    code="slice-only-column-omitted",
                    message=(
                        f"kind '{kind}': column '{col_name}' is temporal_class:"
                        " slice_only; omitted from the streaming init proposal"
                    ),
                )
            )
            continue
        kept.append(prop)
    return tuple(kept)


def _membership_fields(
    sidecar: "Sidecar", owner_kind: str, property_name: str
) -> tuple[str, ...]:
    """Every element-schema field of one membership table, bare names, sidecar order.

    A non-reference field contributes its `elem__<f>` name; a reference field
    contributes one bare name from its `member__<f>__kind` half (its
    `member__<f>__id` sibling names the same field).

    Args:
        sidecar: The open emit's sidecar.
        owner_kind: The membership table's owning kind.
        property_name: The membership property name.

    Returns:
        Bare element-schema field names.
    """
    table_name = f"membership__{owner_kind}__{property_name}"
    fields: list[str] = []
    for col in sidecar.columns(table_name):
        if col.name.startswith("elem__"):
            fields.append(col.name[len("elem__") :])
        elif col.name.startswith("member__") and col.name.endswith("__kind"):
            fields.append(col.name[len("member__") : -len("__kind")])
    return tuple(fields)


def _proposed_units(
    sidecar: "Sidecar", notice_sink: "NoticeSink"
) -> "tuple[_KindStreamUnit | _MembershipStreamUnit, ...]":
    """Every proposed unit — kind-shaped and membership-shaped alike — sidecar order.

    One combined pass over `sidecar.tables()`, so a later collision judgment
    (design doc: "spans both content blocks") sees the true interleaved
    declaration order.

    Args:
        sidecar: The open emit's sidecar.
        notice_sink: Receiver for slice-only-column-omitted notices.

    Returns:
        Every proposed unit, sidecar table-declaration order.
    """
    units: "list[_KindStreamUnit | _MembershipStreamUnit]" = []
    for table in sidecar.tables():
        if table.category == "records":
            kind = table.record_kind
            assert kind is not None, "records table must declare record_kind"
            props = _filter_slice_only(
                sidecar, kind, _kind_properties(sidecar, kind), notice_sink
            )
            units.append(
                _KindStreamUnit(
                    kind=kind,
                    properties=props,
                    lifecycle_only=not _kind_has_tracked_property(sidecar, kind, props),
                )
            )
        elif table.category == "membership":
            owner_kind = table.record_kind
            property_name = table.property
            assert owner_kind is not None and property_name is not None, (
                "membership table must declare record_kind and property"
            )
            units.append(
                _MembershipStreamUnit(
                    name=f"{owner_kind}_{property_name}",
                    owner_kind=owner_kind,
                    property=property_name,
                    fields=_membership_fields(sidecar, owner_kind, property_name),
                )
            )
    return tuple(units)


def _classify_units(
    units: "Sequence[_KindStreamUnit | _MembershipStreamUnit]",
) -> list[_UnitStatus]:
    """Classify each proposed unit live / collision-loser, in order.

    One global name-collision namespace spans both content blocks — the
    design doc's collision rule.

    Args:
        units: Every proposed unit, sidecar declaration order.

    Returns:
        One status per unit, same order.
    """
    statuses: list[_UnitStatus] = []
    seen: set[str] = set()
    for unit in units:
        if unit.name in seen:
            statuses.append("collision")
            continue
        seen.add(unit.name)
        statuses.append("live")
    return statuses


# ---------------------------------------------------------------------------
# `streams:` block
# ---------------------------------------------------------------------------


def _write_properties_block(
    w: Callable[[str], None], sidecar: "Sidecar", kind: str, properties: Sequence[str]
) -> None:
    """Write a `properties:` list, block-style, one per-property doc comment.

    Block-style (one entry per line) instead of the flow-style `[a, b]`
    carries a trailing documentation comment per property; parses to the
    identical list value.

    Args:
        w: Line-writing callable.
        sidecar: The open emit's sidecar.
        kind: The records kind.
        properties: The bare property names to list.
    """
    w("      properties:")
    for prop in properties:
        doc = column_doc_text(sidecar, f"records__{kind}", f"{_PROP_PREFIX}{prop}")
        suffix = f"  # {doc}" if doc else ""
        w(f"        - {prop}{suffix}")


def _write_kind_unit(
    w: Callable[[str], None],
    unit: _KindStreamUnit,
    status: _UnitStatus,
    sidecar: "Sidecar",
) -> None:
    """Write one kind-shaped stream entry to the live `streams:` list.

    Args:
        w: Line-writing callable.
        unit: The proposed unit.
        status: The unit's classification.
        sidecar: The open emit's sidecar.
    """
    description = table_description(sidecar, f"records__{unit.kind}")
    if description is not None:
        w(f"    # {description}")
    if status != "live":
        w(
            f"    # NOTE: name '{unit.name}' collides with an earlier proposal above;"
            " rename one before uncommenting"
        )
        w(f"    # - name: {unit.name}")
        w(f"    #   kind: {unit.kind}")
        w(f"    #   properties: [{', '.join(unit.properties)}]")
        return
    if unit.lifecycle_only:
        w(
            "    # NOTE: this kind carries no tracked property; the feed is"
            " lifecycle-only (c/d events only) -- delete to opt out"
        )
    w(f"    - name: {unit.name}")
    w(f"      kind: {unit.kind}")
    _write_properties_block(w, sidecar, unit.kind, unit.properties)


def _write_streams_block(
    w: Callable[[str], None],
    kind_units: "Sequence[tuple[_KindStreamUnit, _UnitStatus]]",
    sidecar: "Sidecar",
) -> None:
    """Write the live `streams:` list — one entry per kind-shaped unit.

    Args:
        w: Line-writing callable.
        kind_units: Every proposed kind-shaped unit with its classification.
        sidecar: The open emit's sidecar.
    """
    w("streams:")
    for unit, status in kind_units:
        _write_kind_unit(w, unit, status, sidecar)


def _write_membership_alternative(
    w: Callable[[str], None],
    membership_units: "Sequence[tuple[_MembershipStreamUnit, _UnitStatus]]",
    sidecar: "Sidecar",
) -> None:
    """Write the fully-commented `content: membership-events` alternative block.

    A collision-loser membership entry is excluded from the uncommentable
    body and carried as a collision comment instead, so uncommenting the
    block wholesale still yields a config that parses and streams clean.

    Every line already carries the block's own leading `#`; a standalone
    annotation line (the source-table description) needs a second, inner
    `#` so it still reads as a comment once the block's outer `#` is
    stripped by hand — the same convention the collision NOTE line already
    uses. A trailing per-field doc comment needs only one `#`, since it
    rides on what would already be a real content line once uncommented.

    Args:
        w: Line-writing callable.
        membership_units: Every proposed membership-shaped unit with its
            classification.
        sidecar: The open emit's sidecar.
    """
    w("")
    w(
        "# Alternative: membership-events -- one stream per membership table."
        " Uncomment this"
    )
    w(
        "# block (and comment out `content:` / `streams:` above) to stream"
        " membership events instead."
    )
    w("#")
    w("# content: membership-events")
    w("#")
    w("# streams:")
    for unit, status in membership_units:
        if status != "live":
            w(
                f"#   # NOTE: name '{unit.name}' collides with an earlier proposal;"
                " excluded here -- rename before including it"
            )
            continue
        table_name = f"membership__{unit.owner_kind}__{unit.property}"
        description = table_description(sidecar, table_name)
        if description is not None:
            w(f"#   # {description}")
        w(f"#   - name: {unit.name}")
        w(f"#     membership: {{kind: {unit.owner_kind}, property: {unit.property}}}")
        w("#     fields:")
        for field in unit.fields:
            doc = membership_field_doc_text(sidecar, table_name, field)
            suffix = f"  # {doc}" if doc else ""
            w(f"#       - {field}{suffix}")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def _build_candidate_yaml(emit: "Emit", notice_sink: "NoticeSink") -> str:
    """Build a commented candidate `StreamConfig` YAML from the sidecar.

    Args:
        emit: The open emit. Its sidecar must carry >= 1 records kind
            (checked by `generate_stream_init_config` before this is called).
        notice_sink: Receiver for slice-only-column-omitted notices.

    Returns:
        A YAML string with candidate config and inline comments.
    """
    sidecar = emit.sidecar
    proposal = propose_key_election(sidecar)

    units = _proposed_units(sidecar, notice_sink)
    statuses = _classify_units(units)
    kind_units = [
        (unit, status)
        for unit, status in zip(units, statuses)
        if isinstance(unit, _KindStreamUnit)
    ]
    membership_units = [
        (unit, status)
        for unit, status in zip(units, statuses)
        if isinstance(unit, _MembershipStreamUnit)
    ]

    buf = io.StringIO()

    def w(line: str = "") -> None:
        buf.write(line + "\n")

    scenario_lines = scenario_comment_lines(sidecar)
    if scenario_lines:
        for line in scenario_lines:
            w(line)
        w("")
    w("# Candidate streaming config — generated by `fabulexa-forge init`")
    w("# This is a starting point. Review every stream declaration.")
    w(
        "# Stream declarations are AUTHOR-AUTHORITATIVE — confirm, rename, or"
        " split each."
    )
    w("")
    w("content: state-changes")
    w("")
    _write_streams_block(w, kind_units, sidecar)
    w("")
    for line in render_keys_block(proposal):
        w(line)
    w(
        "# rebase: / debezium: / clock: / kafka: -- never proposed; delivery and"
        " environment"
    )
    w(
        "# knobs, not emit-derived. Add them yourself, e.g. debezium:"
        " {table_identity: source_table, ...}"
    )
    w(
        "# rename: / kind_label: / kind_labels: / where: / only: / ignore: /"
        " identity: --"
    )
    w(
        "# never proposed either; each is author intent with no sidecar-derived"
        " value (proposing one would be invention). Add them yourself."
    )
    _write_membership_alternative(w, membership_units, sidecar)

    return buf.getvalue()


def generate_stream_init_config(emit: "Emit", notice_sink: "NoticeSink") -> str:
    """Generate a commented candidate `StreamConfig` YAML from an emit.

    A pure function of `(emit, code version)`: one live declared stream per
    records kind — a lifecycle-only kind's stream live under an advisory
    comment, name-collision losers emitted commented out, the `keys` menu
    proposed through the cross-mode
    `exporters.keys_init.propose_key_election` / `render_keys_block`
    contract, and the membership-events alternative fully commented. Names
    are sidecar identity verbatim; no intent is inferred. `slice_only`
    columns are never proposed, one notice each. The emitted text always
    parses into a valid `StreamConfig` and streams clean against this emit
    (every proposal is live except collision losers, and a collision pair's
    first entry stays live).

    Also annotates the output through the emit's documentation view
    (`Sidecar.documentation()`, shared with the other two `init` engines via
    `exporters.init_annotations`): a scenario comment block at the top when
    `scenario_description` is declared, each stream's source table's
    `tables[].description`, each `properties:` entry's `description` (unit appended) —
    rendered block-style instead of flow-style to carry the per-entry
    comment, parsing to the identical list — and each membership-alternative
    field's documentation (a reference field reads its `member__<f>__kind`
    column). Annotations reach inside commented alternatives too. Comments
    only; undocumented items get no comment.

    Args:
        emit: An open, version-gated emit (trusted as conformant; not
            re-validated).
        notice_sink: Required notice channel; receives one
            'slice-only-column-omitted' notice per skipped column.

    Returns:
        The candidate config YAML, commented, ending in a trailing block
        naming the never-proposed delivery blocks (rebase / debezium / clock
        / kafka) and authoring fields (rename / kind_label / kind_labels /
        where / only / ignore / identity), followed
        by the fully-commented membership-events alternative.

    Raises:
        StreamInitNothingToStream: The emit carries no records kind — a
            candidate config that cannot stream is not proposed.
        ReaderError: Sidecar access failures surface unchanged — including
            TemporalClassUnavailableError on an emit predating per-column
            temporal classes.
    """
    if not emit.sidecar.record_kinds():
        raise StreamInitNothingToStream(
            "this emit carries no records kind; a candidate streaming config"
            " that cannot stream is not proposed"
        )
    return _build_candidate_yaml(emit, notice_sink)
