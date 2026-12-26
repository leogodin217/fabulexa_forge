"""Registry-driven candidate config generator for `fabulexa-forge init`.

Reads the sidecar's `types`, `lifecycles`, `engine_kinds` and origin
registries and emits a commented candidate config the author edits: one stub
per type followed by its journey fact, then one commented stub per engine
kind whose name the author supplies. A fact type's constant fixed references to
other types are proposed active; every other reference edge is offered as a
comment candidate. Both follow the target's declared role, read through the same
reference graph and membership locator the export uses, so the proposal and
the export never disagree on what an edge is.
"""

from __future__ import annotations

from collections import Counter
from itertools import groupby
from typing import TYPE_CHECKING

from fabulexa_forge.anchor import RAW_COUNT, TemporalRender
from fabulexa_forge.derivations.reference_resolution import build_reference_graph
from fabulexa_forge.exporters.dimensional.fk import (
    find_membership_table,
    reference_fields,
)
from fabulexa_forge.exporters.init_annotations import (
    LENGTH_NOTE,
    ORIGIN_LEFT_OUT,
    column_doc_text,
    comment_out,
    formats_note,
    is_marked_length,
    origin_comment,
    propose_title,
    scenario_comment_lines,
    table_description,
)
from fabulexa_forge.exporters.instant_formats import is_marked_instant
from fabulexa_forge.exporters.keys_init import propose_key_election, render_keys_block
from fabulexa_forge.exporters.slice_only import is_slice_only
from fabulexa_forge.notices import Notice
from fabulexa_forge.predicate_values import ROLES_ENGINE_WRITTEN
from fabulexa_forge.reader.conformance import (
    PS_ROLE_LIFECYCLE_COLUMN,
    PS_ROLE_NAME_COLUMN,
)
from fabulexa_forge.reader.records_columns import (
    PROP_PREFIX,
    RECORDS_TABLE_PREFIX,
    records_column_role,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from fabulexa_forge.derivations.reference_resolution import ReferenceHop
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import (
        ColumnSpec,
        OriginEntry,
        PresentationKeys,
        Sidecar,
        TypeEntry,
    )


#: The proposed dim key's `from:` source — the uniform active election
#: (docs/architecture/key-election.md § `init` proposals): every proposed dim
#: key column aligns with the kind's active `record_index` election.
_DIM_ID_SURFACE = "record_index"

#: A fact stub's key source: the record's own id.
_FACT_ID_SURFACE = "record_id"

#: Indentation of a table entry (`- name:`) under `dimensional: tables:`.
_TABLE_INDENT = "    "

#: Indentation of a column entry under a stub's `columns:`.
_COLUMN_INDENT = "        "

#: The contract's `engine_written` values of a type's lifecycle columns
#: (`prop__state__<L>`, `prop__run__<L>`, `prop__entered__<L>`); a dimension stub
#: proposes none of them (dimensional.md § `init` inference contract).
_LIFECYCLE_ENGINE_WRITTEN: frozenset[str] = frozenset(
    {"lifecycle_state", "lifecycle_run", "lifecycle_entered"}
)

#: The contract's `engine_written` values of a type's supply columns
#: (`prop__capacity__*`, `prop__booking__*`); a dimension stub writes the tracked
#: ones as commented candidates (`_is_supply_timeline`).
_SUPPLY_ENGINE_WRITTEN: frozenset[str] = frozenset({"capacity", "booking_supply"})

#: The one reference field of a collection of role bindings (C18).
_ROLE_MEMBER_FIELD = "bound"


def _versions_per_record(sidecar: Sidecar, kind: str, prop: str) -> str:
    """Render the versions-per-record evidence for one tracked property.

    A tracked column whose series carries many versions per record is a timeline,
    not a slowly-changing attribute: proposing it as an SCD-2 column materializes
    a dimension that many times its entity count. The ratio is the author's cue to
    move it to its own fact grain, so the candidate states it rather than leaving
    the author to measure it after exporting.

    Reads the sidecar's advisory `row_census`; when the emit carries none, says so
    rather than staying silent, so an unmeasured proposal is never mistaken for a
    measured-and-fine one.

    Args:
        sidecar: The open emit's sidecar.
        kind: The record kind name.
        prop: The bare property name (no `prop__` prefix), as `history_series` keys it.

    Returns:
        A comment fragment — the ratio, the absent-series case, or the no-census case.
    """
    census = sidecar.row_census
    if census is None:
        return "versions/record unknown (no row_census in this emit)"
    series = census.history_series.get(kind, {}).get(prop)
    if series is None or series.records == 0:
        return "versions/record unknown (no rows in this series)"
    return f"{series.rows / series.records:.1f} versions/record"


def _column_entry_suffix(fragments: Sequence[str | None]) -> str:
    """Join a column entry's trailing-comment fragments into one suffix.

    Args:
        fragments: Comment fragments in display order; None entries are
            dropped (an absent fragment, e.g. no column documentation).

    Returns:
        `"  # frag1; frag2"`, or `""` when every fragment is None.
    """
    present = [f for f in fragments if f is not None]
    if not present:
        return ""
    return "  # " + "; ".join(present)


def _presentation_id_advisory_comment(
    presentation_keys: PresentationKeys | None, kind: str
) -> str | None:
    """The advisory comment naming `presentation_id` as a kind's natural key.

    An absent block or a kind absent from the block yield no comment.

    Args:
        presentation_keys: The open emit's `presentation_keys` view, or None
            when the emit carries no block.
        kind: The record kind under proposal.

    Returns:
        A single advisory comment line, or None when the kind has no claim.
    """
    if presentation_keys is None or kind not in presentation_keys.kinds():
        return None
    claim = presentation_keys.key(kind)
    return (
        "      # NOTE: the emit's presentation_keys block declares"
        f" `presentation_id` a natural key for '{kind}',"
        f" unique within {claim.unique_within}"
    )


def _is_type2(sidecar: Sidecar, kind: str, proposed: Sequence[ColumnSpec]) -> bool:
    """Whether a kind's records stub is proposed `scd: type2`.

    A dimension-role kind one of whose proposed columns has `temporal_class:
    tracked`; never a fact-role kind. A dimension tracked only through
    lifecycle, supply or reference columns is type-1, and so is one whose
    history-tracked columns are all `constant`: each holds one genesis row and
    versions nothing.

    Args:
        sidecar: The open emit's sidecar.
        kind: The record kind name.
        proposed: The stub's proposed columns (`_proposed_columns`).

    Returns:
        True for a type-2 stub.
    """
    if sidecar.role_of(kind) != "dimension":
        return False
    return any(_is_tracked(col) for col in proposed)


def _is_tracked(column: ColumnSpec) -> bool:
    """Whether a column's value can change over the run (`temporal_class: tracked`)."""
    return column.temporal_class == "tracked"


def _is_reference_column(column: ColumnSpec) -> bool:
    """Whether a records column is a fixed or any-kind reference column."""
    return column.references is not None or column.references_kinds is not None


def _is_supply_timeline(column: ColumnSpec) -> bool:
    """Whether a records column is the engine's own supply timeline.

    A tracked capacity or booking value (`_SUPPLY_ENGINE_WRITTEN`): the engine's
    bookkeeping of what is free, not an attribute of the entity. The
    `capacity__queue` reference is an edge, so it is not one.
    """
    return (
        column.engine_written in _SUPPLY_ENGINE_WRITTEN
        and _is_tracked(column)
        and not _is_reference_column(column)
    )


def _proposed_columns(
    sidecar: Sidecar, kind: str, notice_sink: NoticeSink
) -> list[ColumnSpec]:
    """The payload and presentation columns a kind's records stub proposes.

    In sidecar column order, less `slice_only` columns (one
    `slice-only-column-omitted` notice each, naming kind and column), reference
    columns (offered as candidates instead) and, on a dimension-role kind, every
    column whose `engine_written` is in `_LIFECYCLE_ENGINE_WRITTEN` (the journey
    fact carries the lifecycles) and every supply timeline (`_supply_candidates`
    offers it). The slice-only check comes first, so a
    `slice_only` lifecycle column still gives its notice. Called once per stub:
    its notices are emitted once.

    Args:
        sidecar: The open emit's sidecar.
        kind: The record kind name.
        notice_sink: Receiver for the slice-only notices.

    Returns:
        The proposed column entries.
    """
    is_dimension = sidecar.role_of(kind) == "dimension"
    proposed: list[ColumnSpec] = []
    for col in sidecar.columns(f"{RECORDS_TABLE_PREFIX}{kind}"):
        if records_column_role(col.name) not in ("payload", "presentation"):
            continue
        if is_slice_only(sidecar, kind, col.name):
            notice_sink(
                Notice(
                    code="slice-only-column-omitted",
                    message=(
                        f"kind '{kind}': column '{col.name}' is temporal_class:"
                        " slice_only; omitted from the stub's column proposal"
                    ),
                )
            )
            continue
        if _is_reference_column(col):
            continue
        if is_dimension and (
            col.engine_written in _LIFECYCLE_ENGINE_WRITTEN or _is_supply_timeline(col)
        ):
            continue
        proposed.append(col)
    return proposed


def _target_stub_name(sidecar: Sidecar, kind: str) -> str:
    """The stub name a candidate names as its target kind's table.

    Args:
        sidecar: The open emit's sidecar.
        kind: The target kind.

    Returns:
        `dim_<T>` for a type; the placeholder `<name of the K table>` for an
        engine kind, whose stub name is the author's.
    """
    if kind in sidecar.types():
        return f"dim_{kind}"
    return f"<name of the {kind} table>"


def _column_line(entry: str) -> str:
    """One active column entry under a stub's `columns:`."""
    return f"{_COLUMN_INDENT}- {entry}"


def _payload_entry(sidecar: Sidecar, name: str, column: ColumnSpec) -> str:
    """The column entry that carries one payload column.

    A column the sidecar marks an instant is rendered as a `timestamp`, or as
    the raw count where the emit names no start date; any other is carried as it
    is.
    """
    if is_marked_instant(column):
        if sidecar.runtime() is None:
            source = f"{{source: {column.name}, as: {RAW_COUNT}}}"
            return f"{{name: {name}, derived: {{timestamp: {source}}}}}"
        return f"{{name: {name}, derived: {{timestamp: {{source: {column.name}}}}}}}"
    return f"{{name: {name}, from: {column.name}}}"


def _candidate_line(entry: str, note: str) -> str:
    """One commented candidate column entry, uncommentable into the stub."""
    return f"{_COLUMN_INDENT}# - {entry}  # candidate: {note}"


def _origin_lines(origins: Mapping[str, OriginEntry]) -> list[str]:
    """The commented `origin` and `origin_number` columns of a type's stub.

    Never active: the sentence saying what they are and why they are left out
    heads them. Each column line, uncommented, is a column its stub takes,
    type-1, type-2 or fact.

    Args:
        origins: The kind's origin registry; empty for an engine kind.

    Returns:
        The commented lines; `[]` for a kind with fewer than two origin
        entries, whose `origin` is one value on every row.
    """
    if len(origins) < 2:
        return []
    return [
        f"{_COLUMN_INDENT}# {ORIGIN_LEFT_OUT}",
        f"{_COLUMN_INDENT}# - {{name: origin, from: origin}}"
        f"  # {origin_comment(origins)}",
        f"{_COLUMN_INDENT}# - {{name: origin_number, from: origin_number}}",
    ]


def _supply_candidates(sidecar: Sidecar, kind: str) -> list[str]:
    """Commented candidates for a dimension-role kind's supply timelines.

    One per `_is_supply_timeline` column, in sidecar column order, carrying its
    versions-per-record evidence. Uncommented, each is a column its stub takes,
    type-1 or type-2.

    Args:
        sidecar: The open emit's sidecar.
        kind: The dimension-role kind.

    Returns:
        Commented column-entry lines.
    """
    lines: list[str] = []
    for col in sidecar.columns(f"{RECORDS_TABLE_PREFIX}{kind}"):
        if not _is_supply_timeline(col):
            continue
        short = col.name.removeprefix(PROP_PREFIX)
        lines.append(
            _candidate_line(
                _payload_entry(sidecar, short, col),
                "the engine's supply timeline,"
                f" {_versions_per_record(sidecar, kind, short)}; keep its changes"
                " as a fact at grain history_interval",
            )
        )
    return lines


def _reference_candidates(sidecar: Sidecar, hops: Sequence[ReferenceHop]) -> list[str]:
    """Commented candidates for a kind's reference edges, by target role.

    A fixed reference to a dimension-role kind is an `fk via: reference`
    candidate, to a fact-role kind a `correlation` candidate. An any-kind
    reference gives one `fk` candidate per dimension-role listed kind (its hop
    named as a `PathHop`) and, when any listed kind is fact-role, a
    `correlation` candidate followed by its `ref_kind__` column.

    Args:
        sidecar: The open emit's sidecar.
        hops: The kind's reference-graph hops (`build_reference_graph`), in
            sidecar column order.

    Returns:
        Commented column-entry lines.
    """
    lines: list[str] = []
    for column_name, column_hops in groupby(hops, key=lambda hop: hop.column.name):
        prop = column_name.removeprefix(PROP_PREFIX)
        correlation = (
            f"{{name: {prop}_id, correlation: {column_name}}}",
            "the referenced kind is fact-role",
        )
        hop_group = list(column_hops)
        kind_column = hop_group[0].kind_column
        if kind_column is None:
            target = hop_group[0].target_kind
            if sidecar.role_of(target) == "dimension":
                lines.append(
                    _candidate_line(
                        f"{{name: {prop}_id, fk: {{to:"
                        f" {_target_stub_name(sidecar, target)}, via: reference,"
                        f" path: [{column_name}]}}}}",
                        f"reference to dimension-role '{target}'",
                    )
                )
            else:
                lines.append(_candidate_line(*correlation))
            continue
        has_fact_target = False
        for hop in hop_group:
            target = hop.target_kind
            if sidecar.role_of(target) != "dimension":
                has_fact_target = True
                continue
            lines.append(
                _candidate_line(
                    f"{{name: {prop}_{target}_id, fk: {{to:"
                    f" {_target_stub_name(sidecar, target)}, via: reference,"
                    f" path: [{{column: {column_name}, kind: {target}}}]}}}}",
                    f"any-kind reference to dimension-role '{target}'",
                )
            )
        if has_fact_target:
            lines.append(_candidate_line(*correlation))
            lines.append(
                _candidate_line(
                    f"{{name: {prop}_kind, from: {kind_column}}}",
                    "the referenced record's kind",
                )
            )
    return lines


def _active_fact_edges(
    sidecar: Sidecar,
    kind: str,
    hops: Sequence[ReferenceHop],
) -> tuple[list[str], tuple[ReferenceHop, ...]]:
    """The edge columns a fact-role type's records stub proposes active.

    A fixed (single-target) reference column of `temporal_class: constant` whose
    target is a declared type becomes an active column, in sidecar column order:
    to a dimension-role type `{name: <p>_id, fk: {to: dim_<T>, via: reference,
    path: [prop__<p>]}}` with the comment `# proposal: constant reference to
    dimension-role '<T>'`; to a fact-role type `{name: <p>_id, correlation:
    prop__<p>}` with `# proposal: constant reference to fact-role '<T>'`. These are
    the same entries `_reference_candidates` writes as comments.

    Every other hop stays a candidate: an any-kind reference, a tracked reference
    (the records grain would read its last value, not the fact's), and a reference
    into an engine kind (its stub is commented out and its name is the author's).

    Args:
        sidecar: The open emit's sidecar.
        kind: The fact-role type (`Sidecar.role_of(kind) == "fact"`, in `types()`).
        hops: The kind's reference-graph hops, in sidecar column order.

    Returns:
        (active column lines, the hops `_reference_candidates` still offers).
    """
    table_name = f"{RECORDS_TABLE_PREFIX}{kind}"
    types = sidecar.types()
    active: list[str] = []
    remaining: list[ReferenceHop] = []
    for hop in hops:
        column_name = hop.column.name
        target = hop.target_kind
        if (
            hop.kind_column is not None
            or target not in types
            or sidecar.temporal_class(table_name, column_name) != "constant"
        ):
            remaining.append(hop)
            continue
        prop = column_name.removeprefix(PROP_PREFIX)
        role = sidecar.role_of(target)
        if role == "dimension":
            entry = (
                f"{{name: {prop}_id, fk: {{to: {_target_stub_name(sidecar, target)},"
                f" via: reference, path: [{column_name}]}}}}"
            )
        else:
            entry = f"{{name: {prop}_id, correlation: {column_name}}}"
        active.append(
            _column_line(
                f"{entry}  # proposal: constant reference to {role}-role '{target}'"
            )
        )
    return active, tuple(remaining)


def _membership_candidates(
    sidecar: Sidecar, kind: str, collections: Sequence[str]
) -> list[str]:
    """Commented `fk via: membership` candidates for a kind's collections.

    A collection of role bindings gives its role candidates
    (`_role_candidates`). Any other gives one candidate per dimension-role kind
    in a reference field's `member__<f>__kind` `references_kinds`; `elem__`
    columns get none.

    Args:
        sidecar: The open emit's sidecar.
        kind: The owning kind.
        collections: The kind's collection property names.

    Returns:
        Commented column-entry lines.
    """
    lines: list[str] = []
    for collection in collections:
        membership = find_membership_table(
            sidecar, kind, collection, f"{kind}.{collection}"
        )
        if membership.engine_written == ROLES_ENGINE_WRITTEN:
            lines += _role_candidates(sidecar, kind, collection)
            continue
        for field in reference_fields(membership):
            member_kinds = sidecar.column(
                membership.name, f"member__{field}__kind"
            ).references_kinds
            for target in member_kinds or ():
                if sidecar.role_of(target) != "dimension":
                    continue
                lines.append(
                    _candidate_line(
                        f"{{name: {field}_{target}_id, fk: {{to:"
                        f" {_target_stub_name(sidecar, target)}, via: membership,"
                        f" property: {collection}, member_field: {field}}}}}",
                        f"member of '{collection}' of dimension-role '{target}'",
                    )
                )
    return lines


def _role_candidates(sidecar: Sidecar, kind: str, collection: str) -> list[str]:
    """Commented role-bound `fk via: membership` candidates for one roles
    collection of a type.

    One per role its lifecycles declare in `collection` whose kind has role
    `dimension`, in lifecycle then role order: `{name: <role>_id, fk: {to:
    <target's stub name>, via: membership, property: <collection>,
    member_field: bound, where: {elem__role_name: <role>}}}`. A role name two
    of the type's lifecycles declare in the collection adds `elem__lifecycle:
    <L>` to the `where`, which then picks one lifecycle's bindings. The
    comment says the edge is bound by role, not by run, so a record binding
    the role again (another run) repeats its row; that a role no row holds is
    proposed too; and, when the type's lifecycles give `<role>_id` to more
    than one candidate (two lifecycles, or both roles collections), to rename
    one before uncommenting both: two columns of one name are refused at
    load.

    Args:
        sidecar: The open emit's sidecar.
        kind: The type owning the collection.
        collection: `roles__bound` or `roles__output`.

    Returns:
        Commented column-entry lines.
    """
    registry = sidecar.lifecycles()
    roles = [
        (lifecycle, role)
        for lifecycle in sidecar.types()[kind].lifecycles
        for role in registry[lifecycle].roles.values()
        if role.collection == collection
    ]
    declared_by = Counter(role.name for _lifecycle, role in roles)
    # Candidates of every roles collection of the type share one column-name
    # space in its stub.
    named = Counter(
        role.name
        for lifecycle in sidecar.types()[kind].lifecycles
        for role in registry[lifecycle].roles.values()
        if sidecar.role_of(role.kind) == "dimension"
    )
    lines: list[str] = []
    for lifecycle, role in roles:
        if sidecar.role_of(role.kind) != "dimension":
            continue
        where = f"{PS_ROLE_NAME_COLUMN}: {role.name}"
        if declared_by[role.name] > 1:
            where = f"{PS_ROLE_LIFECYCLE_COLUMN}: {lifecycle}, {where}"
        note = (
            f"role '{role.name}' of lifecycle '{lifecycle}', dimension-role"
            f" '{role.kind}'; bound by role, not by run: a record binding it"
            " again (another run) repeats its row; declared, so proposed whether"
            " or not a row holds it"
        )
        if named[role.name] > 1:
            note += (
                f"; {named[role.name]} candidates are named {role.name}_id:"
                " rename one before uncommenting both"
            )
        lines.append(
            _candidate_line(
                f"{{name: {role.name}_id, fk: {{to:"
                f" {_target_stub_name(sidecar, role.kind)}, via: membership,"
                f" property: {collection}, member_field: {_ROLE_MEMBER_FIELD},"
                f" where: {{{where}}}}}}}",
                note,
            )
        )
    return lines


def _records_stub(
    sidecar: Sidecar,
    kind: str,
    name_entry: str,
    hops: Sequence[ReferenceHop],
    collections: Sequence[str],
    origins: Mapping[str, OriginEntry],
    proposed: Sequence[ColumnSpec],
) -> list[str]:
    """The records-grain stub of one type or engine kind, uncommented.

    `scd` is decided by `_is_type2` over the proposed columns. A dimension's
    supply candidates (`_supply_candidates`) follow them. On a fact-role
    type, the active edge lines (`_active_fact_edges`) follow the proposed
    columns and `_reference_candidates` receives only the remaining hops.

    Args:
        sidecar: The open emit's sidecar.
        kind: The record kind name.
        name_entry: The stub's `name` value, with any trailing comment.
        hops: The kind's reference-graph hops.
        collections: The kind's collection property names.
        origins: The kind's origin registry; empty for an engine kind.
        proposed: The stub's proposed columns (`_proposed_columns`).

    Returns:
        The stub's lines, from `- name:` on.
    """
    table_name = f"{RECORDS_TABLE_PREFIX}{kind}"
    type2 = _is_type2(sidecar, kind, proposed)
    lines = [f"{_TABLE_INDENT}- name: {name_entry}"]
    if sidecar.role_of(kind) == "dimension":
        lines.append("      role: dim  # proposal: dimension kind")
        lines.append(
            "      scd: type2  # proposal: a proposed column is tracked"
            if type2
            else "      scd: type1  # proposal: no proposed column is tracked"
        )
        id_surface = _DIM_ID_SURFACE
    else:
        lines.append("      role: fact  # proposal: fact kind")
        id_surface = _FACT_ID_SURFACE
    lines += ["      source:", "        grain: records", f"        kind: {kind}"]
    lines.append("      key: [id, valid_from]" if type2 else "      key: [id]")
    advisory = _presentation_id_advisory_comment(sidecar.presentation_keys(), kind)
    if advisory is not None:
        lines.append(advisory)
    lines.append("      columns:")
    id_suffix = _column_entry_suffix([column_doc_text(sidecar, table_name, id_surface)])
    lines.append(_column_line(f"{{name: id, from: {id_surface}}}{id_suffix}"))
    lines += _origin_lines(origins)
    if any(map(is_marked_instant, proposed)):
        form: TemporalRender = "timestamp" if sidecar.runtime() else RAW_COUNT
        lines.append(f"{_COLUMN_INDENT}# {formats_note(form)}, named by `as:`")
    for col in proposed:
        short = col.name.removeprefix(PROP_PREFIX)
        tracked_fragment = (
            f"tracked -> per-version; {_versions_per_record(sidecar, kind, short)}"
            if type2 and _is_tracked(col)
            else None
        )
        suffix = _column_entry_suffix(
            [tracked_fragment, column_doc_text(sidecar, table_name, col.name)]
        )
        lines.append(_column_line(f"{_payload_entry(sidecar, short, col)}{suffix}"))
        if is_marked_length(col):
            lines.append(
                _candidate_line(
                    f"{{name: {short}, derived: {{duration:"
                    f" {{from: {col.name}, unit: minutes}}}}}}",
                    f"in place of the line above, {LENGTH_NOTE}",
                )
            )
    if sidecar.role_of(kind) == "dimension":
        lines += _supply_candidates(sidecar, kind)
    if type2:
        lines.append(
            _column_line("{name: valid_from, derived: {scd_window: valid_from}}")
        )
        lines.append(_column_line("{name: valid_to, derived: {scd_window: valid_to}}"))
    else:
        if kind in sidecar.types() and sidecar.role_of(kind) == "fact":
            active, hops = _active_fact_edges(sidecar, kind, hops)
            lines += active
        lines += _reference_candidates(sidecar, hops)
        lines += _membership_candidates(sidecar, kind, collections)
    return lines


def _journey_fact_stub(sidecar: Sidecar, type_entry: TypeEntry) -> list[str]:
    """The journey fact of a type over all its lifecycles, uncommented.

    Args:
        sidecar: The open emit's sidecar.
        type_entry: The registry entry of the type `T`; it runs a lifecycle.

    Returns:
        The stub's lines, from `- name: fact_<T>_journey` on.
    """
    type_name = type_entry.name
    record_column = f"{type_name}_id"
    if sidecar.role_of(type_name) == "dimension":
        record_entry = (
            f"{{name: {record_column}, fk: {{to: dim_{type_name}, via: reference}}}}"
        )
    else:
        record_entry = f"{{name: {record_column}, from: {_FACT_ID_SURFACE}}}"
    return [
        f"{_TABLE_INDENT}- name: {_journey_fact_name(type_name)}",
        "      role: fact  # proposal: journey fact (one row per (lifecycle, state,"
        " run) interval)",
        "      source:",
        "        grain: journey",
        f"        kind: {type_name}",
        f"        lifecycles: [{', '.join(type_entry.lifecycles)}]",
        f"      key: [{record_column}, lifecycle, run, entered_sim_time]",
        "      columns:",
        _column_line(record_entry),
        _column_line("{name: lifecycle, from: lifecycle}"),
        _column_line("{name: run, from: run}"),
        _column_line("{name: state, from: state}"),
        _column_line("{name: entered_sim_time, from: sim_time}"),
        _column_line("{name: entered_at, derived: {timestamp: {source: sim_time}}}"),
        _column_line("{name: left_at, derived: {timestamp: {source: lead_sim_time}}}"),
    ]


def _type_stub_name(sidecar: Sidecar, type_name: str) -> str:
    """A type's proposed stub name: `dim_<T>` or `fact_<T>`, by declared role."""
    prefix = "dim" if sidecar.role_of(type_name) == "dimension" else "fact"
    return f"{prefix}_{type_name}"


def _journey_fact_name(type_name: str) -> str:
    """A journey fact's proposed name: `fact_<T>_journey`."""
    return f"fact_{type_name}_journey"


def _place_stub(
    name: str, header: str, body: list[str], proposed_names: set[str]
) -> list[str]:
    """Write a named stub active, or commented out when its name collides.

    Args:
        name: The stub's proposed table name.
        header: The stub's leading comment line (already `#`-prefixed).
        body: The stub's uncommented lines.
        proposed_names: Names proposed by earlier stubs; `name` is added.

    Returns:
        The lines to write.
    """
    if name in proposed_names:
        return [
            header,
            f"{_TABLE_INDENT}# NOTE: proposed name '{name}' collides with an earlier"
            " stub's; this stub is commented out — rename it to keep it",
            *comment_out(body, _TABLE_INDENT),
        ]
    proposed_names.add(name)
    return [header, *body]


def _type_section(
    sidecar: Sidecar,
    type_entry: TypeEntry,
    graph: Mapping[str, tuple[ReferenceHop, ...]],
    proposed_names: set[str],
    notice_sink: NoticeSink,
) -> list[str]:
    """One type's stub followed by its journey fact when it runs a lifecycle.

    Args:
        sidecar: The open emit's sidecar.
        type_entry: The type's registry entry.
        graph: The emit's reference graph.
        proposed_names: Names proposed by earlier stubs; this section's are
            added (a colliding stub is written commented out).
        notice_sink: Receiver for slice-only notices.

    Returns:
        The section's lines.
    """
    kind = type_entry.name
    name = _type_stub_name(sidecar, kind)
    proposed = _proposed_columns(sidecar, kind, notice_sink)
    if sidecar.role_of(kind) == "fact":
        label = "fact"
    elif _is_type2(sidecar, kind, proposed):
        label = "type-2 dim (a proposed column is tracked)"
    else:
        label = "type-1 dim"
    description = table_description(sidecar, f"{RECORDS_TABLE_PREFIX}{kind}")
    body = _records_stub(
        sidecar,
        kind,
        name,
        graph.get(kind, ()),
        type_entry.collections,
        type_entry.origins,
        proposed,
    )
    if description is not None:
        body.insert(0, f"      # {description}")
    lines = _place_stub(
        name, f"{_TABLE_INDENT}# --- {label}: {kind} ---", body, proposed_names
    )
    lines.append("")
    if type_entry.lifecycles:
        lifecycles = ", ".join(type_entry.lifecycles)
        header = f"# --- journey fact: {kind} over lifecycles {lifecycles} ---"
        lines += _place_stub(
            _journey_fact_name(kind),
            f"{_TABLE_INDENT}{header}",
            _journey_fact_stub(sidecar, type_entry),
            proposed_names,
        )
        lines.append("")
    return lines


def _engine_kind_section(
    sidecar: Sidecar,
    kind: str,
    graph: Mapping[str, tuple[ReferenceHop, ...]],
    notice_sink: NoticeSink,
) -> list[str]:
    """One engine kind's stub, every line commented, its name left to the author.

    Args:
        sidecar: The open emit's sidecar.
        kind: The engine kind name (`engine__<k>`).
        graph: The emit's reference graph.
        notice_sink: Receiver for slice-only notices.

    Returns:
        The section's lines.
    """
    entry = sidecar.engine_kinds()[kind]
    body = _records_stub(
        sidecar,
        kind,
        f"<name this {kind} table>  # {entry.description}",
        graph.get(kind, ()),
        entry.collections,
        {},
        _proposed_columns(sidecar, kind, notice_sink),
    )
    return [
        f"{_TABLE_INDENT}# --- engine kind {kind}: uncomment and name it to keep it",
        *comment_out(body, _TABLE_INDENT),
        "",
    ]


def generate_init_config(emit: Emit, notice_sink: NoticeSink) -> str:
    """A commented candidate dimensional config, proposed from the registries.

    Header comments and the scenario block, `mode: dimensional`, the `keys`
    block (`keys_init.propose_key_election` / `render_keys_block`), then
    `dimensional: tables:` holding, in order:

    1. One stub per type (`Sidecar.types()`) in name order, each type that
       runs a lifecycle followed by its one journey fact.
    2. One stub per engine kind (`Sidecar.engine_kinds()`) in name order,
       every line commented out, its `name` left for the author, with
       `EngineKindEntry.description` in a comment beside it.

    Names: type `T` -> `dim_<T>` (role `dimension`) or `fact_<T>` (role
    `fact`), from `Sidecar.role_of`; journey fact -> `fact_<T>_journey`. A
    proposed name equal to an earlier stub's makes the later stub written
    commented out with a note naming the collision.

    Records stubs: a dimension one of whose proposed columns has
    `temporal_class: tracked` is `scd: type2`, `key: [id, valid_from]`, with
    `valid_from` / `valid_to`; one with none is `scd: type1`, `key: [id]` (a
    dimension tracked only through lifecycle, supply or reference columns is
    type-1, and so is one whose history-tracked columns are all `constant`);
    both take `id` from `record_index`. A fact is `key: [id]`, `id` from
    `record_id`. Proposed columns, in sidecar order: the payload and
    presentation columns, less `slice_only` columns (one
    `slice-only-column-omitted` notice each), reference columns and, on a
    dimension stub, its type's lifecycle columns (`engine_written`
    `lifecycle_state` / `lifecycle_run` / `lifecycle_entered`: the journey
    fact carries them) and its tracked supply columns (`engine_written`
    `capacity` / `booking_supply`: commented candidates with their
    versions-per-record evidence, on type-1 and type-2 stubs alike); each
    as `{name: <p>, from: prop__<p>}` (a presentation column keeps its name).
    One the sidecar marks `time: instant` is `{name: <p>, derived: {timestamp:
    {source: prop__<p>}}}` instead, with `as: nanoseconds_from_start` where the
    emit names no start date, under one comment naming the other formats; under
    one marked `time: duration` stands a
    commented `derived: duration` candidate, its unit the author's.
    Identity columns are never proposed except `id`; on a type with more than
    one origin entry, `origin` (its comment listing each origin id with its
    form and name) and `origin_number` are commented lines under the sentence
    saying why they are left out (`_origin_lines`). A type-2 stub's tracked column
    carries its versions-per-record evidence; a documented column carries its
    description (unit appended).

    Journey fact of type `T` (dimensional.md): `role: fact`, source
    `{grain: journey, kind: T, lifecycles: [...]}` over every lifecycle of
    `TypeEntry.lifecycles`, registry order, `key: [<T>_id, lifecycle, run,
    entered_sim_time]`; columns `<T>_id` (an `fk` to `dim_<T>` via
    `reference` when `T` is a dimension, else `from: record_id`),
    `lifecycle`, `run`, `state`, `entered_sim_time` (`from: sim_time`),
    `entered_at` and `left_at`.

    Active fact edges (`_active_fact_edges`), on a fact type's records stub
    after its proposed columns: each fixed reference of `temporal_class:
    constant` to a type is an active `{name: <p>_id, fk: {to: dim_<T>, via:
    reference, path: [prop__<p>]}}` (dimension-role `T`) or `{name: <p>_id,
    correlation: prop__<p>}` (fact-role `T`), so the unedited proposal's facts
    join its dimensions.

    Edge candidates (comments, never active), on every records stub that is not
    type-2, from `build_reference_graph` hops of the kind not proposed active
    and the kind's collections: `fk` candidates to dimension-role targets,
    `correlation` candidates to fact-role targets (any-kind, tracked and
    engine-kind edges of a fact type stay here), and `fk via: membership`
    candidates per dimension-role kind of a reference field
    (`find_membership_table`, `reference_fields`), or, on a role collection,
    one per declared dimension-role role, bound by its `where`
    (`_role_candidates`). A target's stub name is `dim_<T>` for a type and
    `<name of the K table>` for an engine kind `K`. No candidate carries
    `target_key`.

    The `presentation_keys` advisory comment is written on a claimed kind's
    stub. A pure function of (emit, code version): no RNG, clock or data read
    beyond the sidecar.

    Args:
        emit: The open emit.
        notice_sink: Receiver for `slice-only-column-omitted` notices.

    Returns:
        The candidate config as YAML text with comments.

    Raises:
        RegistryValueError: A kind's declared role is outside the enum.
        PresentationKeysInvalidError: The `presentation_keys` block is incoherent.
        TemporalClassUnavailableError: A consulted column's pair is unavailable.
    """
    sidecar = emit.sidecar
    graph = build_reference_graph(sidecar)
    lines = scenario_comment_lines(sidecar)
    if lines:
        lines.append("")
    lines += [
        "# Candidate dimensional export config — generated by `fabulexa-forge init`",
        "# This is a ~70-80% starting point. Review all role/scd proposals.",
        "# Classification (role, scd) is AUTHOR-AUTHORITATIVE — confirm or flip each.",
        "# Engine-kind stubs are commented out: name each one you keep.",
        "",
        *propose_title(sidecar, "data warehouse"),
        "mode: dimensional",
        "",
        *render_keys_block(propose_key_election(sidecar)),
        "dimensional:",
        "  tables:",
    ]
    types = sidecar.types()
    proposed_names: set[str] = set()
    for type_name in sorted(types):
        lines += _type_section(
            sidecar, types[type_name], graph, proposed_names, notice_sink
        )
    for kind in sorted(sidecar.engine_kinds()):
        lines += _engine_kind_section(sidecar, kind, graph, notice_sink)
    # Each section closes with a blank separator line; the file ends on one newline.
    return "\n".join(lines).rstrip("\n") + "\n"
