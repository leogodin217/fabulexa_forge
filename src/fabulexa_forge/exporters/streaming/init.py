"""Sidecar-driven candidate `StreamConfig` generator for `init --mode streaming`.

`generate_stream_init_config` is a pure function of `(emit, code version)`
(design doc § `init --mode streaming`, Decisions 17-19): one active
kind-shaped stream per records kind, named by its kind — types in type-name
order, then engine kinds in name order — a lifecycle-only kind's stream
proposed active under an advisory comment (deleting it opts out). A kind with
no rows in the emit (`TableSpec.rows`) keeps its place with every line commented
out under a note: its topic would be empty. Names are
sidecar identity verbatim; `init` infers no intent and never sanitizes. Kind
names are distinct by construction, so no two proposals can share a name.

Every collection proposes one membership-shaped stream inside a
fully-commented `content: membership-events` alternative block, located
through `Sidecar.membership_tables` (owners in the active order above). No
name is composed from a kind and a property: each entry is named
`<name this stream>`, a placeholder the topic-name rule refuses, so an
uncommented entry will not load until the author names it. A collection with no
rows is commented one level deeper, so uncommenting the block leaves it
commented; when no collection has rows, one line says so in the block's place.
An empty `properties` or `fields` list is written `[]`.
`StreamInitNothingToStream` refuses outright when the emit carries no
records kind, or none with rows.

The `keys:` proposal shares the key-election `init` contract's cross-mode
menu (`exporters.keys_init.propose_key_election` / `render_keys_block`) with
dimensional and source's engines: uniform `record_index` active for every
kind, with each kind's resolvable alternatives (`record_id` always,
`presentation_id` where the registry claims the kind) offered as
swap-not-join comments.

A stream's `render` follows the sidecar's `time` marks, as source's does
(`init_annotations.render_lines`): an instant is elected `timestamp`, or the raw
count where the emit names no start date, a length of time offered commented, its
unit the author's.

`slice_only` columns are never proposed; one
'slice-only-column-omitted' notice each.

None of `rename` / `kind_label` / `kind_labels` / `where` / `only` / `ignore`
/ `identity` is ever proposed — each is author
intent with no sidecar-derived value, and proposing one would be invention.
The trailing comment names them alongside the never-proposed delivery blocks
(design doc § `init`), with `debezium:` shown as a commented skeleton whose
`source` keys are left empty: the masquerade identity is the author's, and
the skeleton uncommented unedited is refused at load until filled.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable, Sequence

from fabulexa_forge.anchor import RAW_COUNT
from fabulexa_forge.errors import StreamInitNothingToStream
from fabulexa_forge.exporters.init_annotations import (
    column_doc_text,
    comment_out,
    formats_note,
    membership_field_doc_text,
    render_lines,
    scenario_comment_lines,
    table_description,
)
from fabulexa_forge.exporters.keys_init import propose_key_election, render_keys_block
from fabulexa_forge.exporters.slice_only import is_slice_only
from fabulexa_forge.notices import Notice
from fabulexa_forge.reader.records_columns import PROP_PREFIX

if TYPE_CHECKING:
    from fabulexa_forge.anchor import TemporalRender
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import Sidecar, TableSpec

#: The membership alternative's placeholder stream name: a YAML string the
#: topic-name rule refuses, so an uncommented entry will not load until named.
_MEMBERSHIP_NAME_PLACEHOLDER = "<name this stream>"

#: The indentation of a `streams:` entry.
_STREAM_INDENT = "    "

#: The prefix of an entry inside the commented membership block.
_MEMBERSHIP_INDENT = "#   "

#: The note heading an entry whose source table has no rows.
_NO_ROWS_NOTE = (
    "# NOTE: no rows in this emit; commented out -- uncomment to keep the topic"
)

#: The commented `debezium:` skeleton (streaming.md § `init --mode streaming`):
#: uncommented unedited, each empty `source` key loads as null and is refused.
_DEBEZIUM_SKELETON = (
    "# debezium:   # required by --fmt debezium: the source identity your"
    " consumers see",
    "#   source:   # yours to name; forge cannot derive it from the emit",
    "#     connector:",
    "#     name:",
    "#     db:",
    "#     schema:",
    "#     version:",
)


@dataclass(frozen=True)
class _KindStreamUnit:
    """One proposed kind-shaped stream: one records kind, named verbatim."""

    kind: str
    properties: tuple[str, ...]
    lifecycle_only: bool


@dataclass(frozen=True)
class _MembershipStreamUnit:
    """One proposed membership-shaped stream: one located membership table."""

    table: "TableSpec"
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
        col.name[len(PROP_PREFIX) :] for col in cols if col.name.startswith(PROP_PREFIX)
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
        cols_by_name[f"{PROP_PREFIX}{prop}"].history_tracked is True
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
        col_name = f"{PROP_PREFIX}{prop}"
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


def _kind_unit(
    sidecar: "Sidecar", kind: str, notice_sink: "NoticeSink"
) -> _KindStreamUnit:
    """The proposed kind-shaped stream for one records kind.

    Args:
        sidecar: The open emit's sidecar.
        kind: The records kind.
        notice_sink: Receiver for slice-only-column-omitted notices.

    Returns:
        The unit: every non-`slice_only` property, lifecycle-only when none
        of them is history-tracked.
    """
    props = _filter_slice_only(
        sidecar, kind, _kind_properties(sidecar, kind), notice_sink
    )
    return _KindStreamUnit(
        kind=kind,
        properties=props,
        lifecycle_only=not _kind_has_tracked_property(sidecar, kind, props),
    )


def _membership_fields(table: "TableSpec") -> tuple[str, ...]:
    """Every element-schema field of one located membership table, bare names.

    A non-reference field contributes its `elem__<f>` name; a reference field
    contributes one bare name from its `member__<f>__kind` half (its
    `member__<f>__id` sibling names the same field). Column order.

    Args:
        table: The located membership table entry.

    Returns:
        Bare element-schema field names.
    """
    fields: list[str] = []
    for col in table.columns:
        if col.name.startswith("elem__"):
            fields.append(col.name[len("elem__") :])
        elif col.name.startswith("member__") and col.name.endswith("__kind"):
            fields.append(col.name[len("member__") : -len("__kind")])
    return tuple(fields)


def _membership_units(
    sidecar: "Sidecar", kinds: Sequence[str]
) -> tuple[_MembershipStreamUnit, ...]:
    """One unit per collection, each collection once.

    Owners in `kinds` order; each owner's collections in
    `Sidecar.membership_tables` order.

    Args:
        sidecar: The open emit's sidecar.
        kinds: The owners, in proposal order.

    Returns:
        Every proposed membership-shaped unit.
    """
    return tuple(
        _MembershipStreamUnit(table=table, fields=_membership_fields(table))
        for kind in kinds
        for table in sidecar.membership_tables(kind)
    )


# ---------------------------------------------------------------------------
# `streams:` block
# ---------------------------------------------------------------------------


def _write_doc_list(
    w: Callable[[str], None],
    indent: str,
    key: str,
    entries: Sequence[tuple[str, str | None]],
) -> None:
    """Write a YAML list block-style, one trailing doc comment per entry.

    Block-style (one entry per line) instead of the flow-style `[a, b]`
    carries a trailing documentation comment per entry; parses to the
    identical list value. An empty list is written `<key>: []`, which
    parses to an empty list rather than null.

    Args:
        w: Line-writing callable.
        indent: The key line's prefix (spaces, or `#` and spaces inside a
            commented block); entries are indented two further.
        key: The list's YAML key.
        entries: `(value, doc text or None)` pairs, in order.
    """
    if not entries:
        w(f"{indent}{key}: []")
        return
    w(f"{indent}{key}:")
    for value, doc in entries:
        suffix = f"  # {doc}" if doc else ""
        w(f"{indent}  - {value}{suffix}")


def _withhold_if_empty(table: "TableSpec", indent: str, lines: list[str]) -> list[str]:
    """One stream entry's lines, commented out when its source has no rows.

    Args:
        table: The entry's source table.
        indent: The prefix every line of the entry shares.
        lines: The entry's lines.

    Returns:
        `lines` as given, or the no-rows note followed by every line
        commented out.
    """
    if table.rows > 0:
        return lines
    return [f"{indent}{_NO_ROWS_NOTE}", *comment_out(lines, indent)]


def _date_format(sidecar: "Sidecar") -> "TemporalRender":
    """The format proposed for a marked date: `timestamp`, or the raw count when
    the emit names no start date to render one from."""
    return RAW_COUNT if sidecar.runtime() is None else "timestamp"


def _kind_entry(unit: _KindStreamUnit, sidecar: "Sidecar") -> list[str]:
    """One kind-shaped stream entry of the `streams:` list.

    Args:
        unit: The proposed unit.
        sidecar: The open emit's sidecar.

    Returns:
        The entry's lines, commented out when the kind has no rows.
    """
    table = sidecar.table(f"records__{unit.kind}")
    lines: list[str] = []
    w = lines.append
    description = table_description(sidecar, table.name)
    if description is not None:
        w(f"    # {description}")
    if unit.lifecycle_only:
        w(
            "    # NOTE: this kind carries no tracked property; the feed is"
            " lifecycle-only (c/d events only) -- delete to opt out"
        )
    w(f"    - name: {unit.kind}")
    w(f"      kind: {unit.kind}")
    _write_doc_list(
        w,
        "      ",
        "properties",
        [
            (prop, column_doc_text(sidecar, table.name, f"{PROP_PREFIX}{prop}"))
            for prop in unit.properties
        ],
    )
    lines += render_lines(
        [
            (prop, sidecar.column(table.name, f"{PROP_PREFIX}{prop}"))
            for prop in unit.properties
        ],
        "      ",
        form=_date_format(sidecar),
        note=formats_note(_date_format(sidecar)),
        own_times=(),
    )
    return _withhold_if_empty(table, _STREAM_INDENT, lines)


def _membership_entry(unit: _MembershipStreamUnit, sidecar: "Sidecar") -> list[str]:
    """One membership-shaped stream entry of the commented alternative block.

    Args:
        unit: The proposed unit.
        sidecar: The open emit's sidecar.

    Returns:
        The entry's lines, each carrying the block's own `#`; commented one
        level deeper when the collection has no rows.
    """
    table = unit.table
    lines: list[str] = []
    w = lines.append
    description = table_description(sidecar, table.name)
    if description is not None:
        w(f"#   # {description}")
    w(f"#   - name: {_MEMBERSHIP_NAME_PLACEHOLDER}")
    w(f"#     membership: {{kind: {table.record_kind}, property: {table.property}}}")
    _write_doc_list(
        w,
        "#     ",
        "fields",
        [
            (field, membership_field_doc_text(sidecar, table.name, field))
            for field in unit.fields
        ],
    )
    lines += comment_out(
        render_lines(
            [
                (col.name[len("elem__") :], col)
                for col in table.columns
                if col.name.startswith("elem__")
            ],
            "    ",
            form=_date_format(sidecar),
            note=formats_note(_date_format(sidecar)),
            own_times=(),
        ),
        "",
    )
    return _withhold_if_empty(table, _MEMBERSHIP_INDENT, lines)


def _write_membership_alternative(
    w: Callable[[str], None],
    units: Sequence[_MembershipStreamUnit],
    sidecar: "Sidecar",
) -> None:
    """Write the fully-commented `content: membership-events` alternative block.

    When no unit's collection has rows there is no live entry to uncomment, so
    one line saying that is written instead.

    Every entry is named `<name this stream>`: the author names each
    membership stream, and an unnamed uncommented entry is refused at load.

    Every line already carries the block's own leading `#`; a standalone
    annotation line (the source-table description) needs a second, inner
    `#` so it still reads as a comment once the block's outer `#` is
    stripped by hand, and so does every line of an entry whose collection has
    no rows. A trailing per-field doc comment needs only one `#`, since it
    rides on what would already be a real content line once uncommented.

    Args:
        w: Line-writing callable.
        units: Every proposed membership-shaped unit, in proposal order.
        sidecar: The open emit's sidecar.
    """
    w("")
    if all(unit.table.rows == 0 for unit in units):
        w("# No membership-events alternative: no collection in this emit has rows.")
        return
    w(
        "# Alternative: membership-events -- one stream per collection. Uncomment"
        " this block"
    )
    w(
        "# (and comment out `content:` / `streams:` above) to stream membership"
        " events instead,"
    )
    w(f"# naming each stream where it reads `{_MEMBERSHIP_NAME_PLACEHOLDER}`.")
    w("#")
    w("# content: membership-events")
    w("#")
    w("# streams:")
    for unit in units:
        for line in _membership_entry(unit, sidecar):
            w(line)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def _build_candidate_yaml(emit: "Emit", notice_sink: "NoticeSink") -> str:
    """Build a commented candidate `StreamConfig` YAML from the sidecar.

    Args:
        emit: The open emit. Its sidecar must carry >= 1 records kind with rows
            (checked by `generate_stream_init_config` before this is called).
        notice_sink: Receiver for slice-only-column-omitted notices.

    Returns:
        A YAML string with candidate config and inline comments.
    """
    sidecar = emit.sidecar
    kinds = (*sidecar.types(), *sidecar.engine_kinds())

    lines: list[str] = []
    w = lines.append

    scenario_lines = scenario_comment_lines(sidecar)
    if scenario_lines:
        lines.extend(scenario_lines)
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
    w("streams:")
    for kind in kinds:
        lines.extend(_kind_entry(_kind_unit(sidecar, kind, notice_sink), sidecar))
    w("")
    lines.extend(render_keys_block(propose_key_election(sidecar)))
    w(
        "# rebase: / debezium: / clock: / kafka: -- never proposed; delivery and"
        " environment"
    )
    w("# knobs, not emit-derived. Add them yourself.")
    lines.extend(_DEBEZIUM_SKELETON)
    w(
        "# rename: / kind_label: / kind_labels: / where: / only: / ignore: /"
        " identity: --"
    )
    w(
        "# never proposed either; each is author intent with no sidecar-derived"
        " value (proposing one would be invention). Add them yourself."
    )
    _write_membership_alternative(w, _membership_units(sidecar, kinds), sidecar)

    return "".join(f"{line}\n" for line in lines)


def generate_stream_init_config(emit: "Emit", notice_sink: "NoticeSink") -> str:
    """Generate a commented candidate StreamConfig YAML from an emit's registries.

    A pure function of `(emit, code version)`. Every records kind with rows is
    one active kind stream named by its kind: types in type-name order
    (`Sidecar.types()`), then engine kinds in name order
    (`Sidecar.engine_kinds()`), each with its records table's description as
    a comment and every non-`slice_only` property block-listed with its
    documentation, or `properties: []`, then the `render:` of those the sidecar
    marks `time` (`render_lines`; membership entries take theirs too); a kind with
    no tracked property among those proposed carries the lifecycle-only advisory
    comment. A kind with no rows keeps its place, every line commented out under
    a note; uncommented, it is the entry a kind with rows gets. Then
    the `keys` menu, proposed through the cross-mode
    `exporters.keys_init.propose_key_election` / `render_keys_block`
    contract. Then the trailing comment naming the never-proposed blocks,
    with `debezium:` written as a commented skeleton whose `source` keys
    (connector, name, db, schema, version) are left empty. Then a fully
    commented `content: membership-events` alternative with one entry per
    collection, owners in the active order above, each owner's collections
    in the order `Sidecar.membership_tables(owner)` returns them, each entry
    `name: <name this stream>`, `membership: {kind, property}`, and every
    element field of the located entry block-listed with its documentation,
    or `fields: []`; a collection with no rows is commented one level deeper,
    so it stays commented when the block is uncommented, and when no collection
    has rows one line saying so replaces the block. No name is composed
    from a kind and a property; kind names are distinct by construction, so no
    two proposals share a name.
    The active part, unedited, parses into a valid StreamConfig and streams
    clean in JSONL on a conformant emit.

    Annotations come through the emit's documentation view
    (`Sidecar.documentation()`, shared with the other two `init` engines via
    `exporters.init_annotations`): a scenario comment block at the top when
    `scenario_description` is declared, each stream's source table's
    `tables[].description`, each `properties:` entry's `description` (unit
    appended), and each membership-alternative field's documentation (a
    reference field reads its `member__<f>__kind` column). Comments only;
    undocumented items get no comment.

    Args:
        emit: An open, version-gated emit (trusted as conformant; not
            re-validated).
        notice_sink: Receives one 'slice-only-column-omitted' notice per
            omitted column (one for an omitted any-kind pair).

    Returns:
        The candidate config YAML.

    Raises:
        StreamInitNothingToStream: The emit carries no records kind, or no
            records kind has rows — a candidate config that cannot stream is
            not proposed.
        ReaderError: Sidecar access failures surface unchanged — including
            TemporalClassUnavailableError on an emit predating per-column
            temporal classes.
    """
    sidecar = emit.sidecar
    kinds = sidecar.record_kinds()
    if not kinds:
        raise StreamInitNothingToStream(
            "this emit carries no records kind; a candidate streaming config"
            " that cannot stream is not proposed"
        )
    if all(sidecar.table(f"records__{kind}").rows == 0 for kind in kinds):
        raise StreamInitNothingToStream(
            f"this emit's records kinds have no rows ({', '.join(kinds)}); a"
            " candidate streaming config with only empty topics is not proposed"
        )
    return _build_candidate_yaml(emit, notice_sink)
