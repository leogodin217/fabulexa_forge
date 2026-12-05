"""Tests for `exporters.source.init.generate_source_init_config`: the proposal
from the registries (source.md § `init --mode source` inference contract), claims 70-74
and the kept rules.

Covers:
- Claim 70: one active state stub per type, `name` = `kind` = the type, in
  type-name order; every engine kind and every junction stub commented with
  its name left for the author.
- Claim 71: a multi-origin type's origin-id comment and `columns` / `where`
  note; a zero-row type's no-rows note; a declared type description.
- Claim 72: the `versions` stub's active sources are the tracked types;
  engine kinds, untracked types and membership sources commented; the stub
  fully commented when no type has a tracked column.
- Claim 73: two runs are byte-identical.
- Claim 74: the active proposal, unedited, exports clean on spanning to
  DuckDB and CSV, every active table named for a type (plus `versions`),
  with no `elected-key-duplicate` notice.
- Kept rules: no `where` / `columns` proposed; `slice_only` columns never
  proposed, one notice each; the keys proposal and the incoherent
  `presentation_keys` raise; the scenario comment iff declared; a type named
  `versions` comments the events stub with the collision note.

Emits: the spanning fixture (`_support/spanning.py`), `_source_emits`
builders, and test-local `write_emit` emits of one listed-origin type.
"""

from __future__ import annotations

import re
from dataclasses import replace
from typing import TYPE_CHECKING, Literal, cast

import pytest
import yaml
from _support.emit_rows import history_row
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.sidecar_builder import Defect, key_space, partition_key, write_emit
from _support.spanning import write_spanning

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.loader import load_export_config
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.keys_init import (
    propose_key_election,
    render_keys_block,
)
from fabulexa_forge.exporters.source.elected_keys import ELECTED_KEY_DUPLICATE_CODE
from fabulexa_forge.exporters.source.engine import export_source
from fabulexa_forge.exporters.source.init import generate_source_init_config
from fabulexa_forge.exporters.source.plan import build_source_plan
from fabulexa_forge.reader import open_emit
from fabulexa_forge.reader.errors import PresentationKeysInvalidError

from ._source_emits import (
    MS,
    build_empty_source_emit,
    build_slice_only_kind_column_emit,
    build_slice_only_source_emit,
    listed_row,
    listed_type,
    prop,
)
from ._spanning_helpers import duckdb_content

if TYPE_CHECKING:
    from pathlib import Path

    from _support.sidecar_builder import TemporalClass, TypeDecl

    from fabulexa_forge.config.models import ExportConfig
    from fabulexa_forge.exporters.notices import Notice

#: The spanning fixture's types, in name order.
_SPANNING_TYPES = ["courier", "customer", "depot", "order", "parcel"]

#: The spanning fixture's engine kinds, in name order.
_SPANNING_ENGINE_KINDS = ["engine__decision", "engine__pairing", "engine__queue"]

#: The spanning fixture's collections, in junction-proposal order: owners as
#: the state stubs (types, then engine kinds), collections in registry order.
_SPANNING_COLLECTIONS = [
    ("courier", "capacity__holders"),
    ("customer", "roles__bound"),
    ("customer", "roles__output"),
    ("depot", "booking__free_list"),
    ("depot", "booking__supply_modulations"),
    ("order", "roles__bound"),
    ("order", "roles__output"),
    ("engine__pairing", "pairs"),
    ("engine__queue", "waiters"),
]

#: The spanning fixture's `slice_only` `prop__` columns, as (kind, column), in
#: notice order: types in name order, each in records-column order.
_SPANNING_SLICE_ONLY = [
    ("courier", "prop__capacity__retiring"),
    ("customer", "prop__entered__loyalty"),
    *(
        ("depot", f"prop__booking__{name}")
        for name in (
            "slot_interval",
            "horizon",
            "min_lead",
            "discipline",
            "window",
            "retiring",
        )
    ),
    ("order", "prop__entered__fulfilment"),
]

_COMMENTED_STATE_STUB = re.compile(r"^    # - name: <name this (\S+) table>")
_COMMENTED_JUNCTION_STUB = re.compile(
    r"^    #   membership: \{kind: (\S+), property: (\S+)\}$"
)
_PROPOSED_SELECTION_KEY = re.compile(r"^\s*(#\s*)?(- )?(where|columns):")

# ---------------------------------------------------------------------------
# Emits and helpers
# ---------------------------------------------------------------------------


def _spanning(dest: Path) -> Path:
    """Create `dest` and write the spanning fixture into it."""
    dest.mkdir()
    write_spanning(dest, None)
    return dest


@pytest.fixture
def spanning(tmp_path: Path) -> Path:
    """The spanning fixture's emit directory."""
    return _spanning(tmp_path / "emit")


def _generate(emit_dir: Path) -> str:
    """Generate the candidate config, discarding notices."""
    with open_emit(emit_dir) as emit:
        return generate_source_init_config(emit, discard_notice_sink)


def _generate_notices(emit_dir: Path) -> list[Notice]:
    """Every notice generating the candidate config emits, in order."""
    sink = RecordingNoticeSink()
    with open_emit(emit_dir) as emit:
        generate_source_init_config(emit, sink)
    return sink.notices


def _load(content: str, tmp_path: Path) -> ExportConfig:
    """Write the generated YAML under `tmp_path` and load it as an export config."""
    cfg_path = tmp_path / "candidate.yaml"
    cfg_path.write_text(content, encoding="utf-8")
    return load_export_config(cfg_path)


def _assert_plans_clean(emit_dir: Path, content: str, tmp_path: Path) -> None:
    """Load the generated YAML and build a source plan against it — must not raise."""
    config = _load(content, tmp_path)
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(
            emit.sidecar.runtime(), config.rebase, None, None
        )
        election = resolve_election(emit.sidecar, config.keys)
        build_source_plan(emit, config, anchor, election, discard_notice_sink)


def _active_tables(content: str) -> list[dict[str, object]]:
    """The parsed active `source.tables` entries of a generated config."""
    parsed = cast(
        "dict[str, dict[str, list[dict[str, object]]]]", yaml.safe_load(content)
    )
    return parsed["source"]["tables"]


def _stub(lines: list[str], name: str) -> list[str]:
    """An active state stub's lines: the comment lines directly above it
    (stopping at a commented-out stub line), then its `name:` / `kind:` lines.
    """
    end = lines.index(f"      kind: {name}")
    start = end - 1
    while lines[start - 1].startswith("    # ") and not lines[start - 1].startswith(
        "    # - "
    ):
        start -= 1
    return lines[start : end + 1]


def _write_one_type_emit(
    dest: Path,
    decl: TypeDecl,
    rows: list[dict[str, object]],
    *,
    extra: dict[str, object] | None = None,
) -> Path:
    """Write an emit of the one type `decl` holding `rows`, sliced at 100ms.

    Creates `dest`; a tracked property's creation seed is written to
    `history` for each row.
    """
    dest.mkdir()
    history = [
        history_row(
            decl.name,
            str(row["record_id"]),
            column.removeprefix("prop__"),
            cast("int", row["created_sim_time"]),
            str(row[column]),
        )
        for row in rows
        for column in _tracked_columns(decl)
    ]
    write_emit(
        dest,
        types=(decl,),
        rows={f"records__{decl.name}": rows, "history": history},
        branches=(
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": 100 * MS,
                "replication": "",
            },
        ),
        extra=extra,
    )
    return dest


def _tracked_columns(decl: TypeDecl) -> list[str]:
    """The `tracked` property column names of `decl`."""
    return [
        str(column["name"])
        for column in decl.properties
        if column.get("temporal_class") == "tracked"
    ]


def _widget(temporal_class: TemporalClass) -> TypeDecl:
    """A listed `widget` type with one `status` property of `temporal_class`."""
    return listed_type("widget", (prop("status", "VARCHAR", temporal_class),))


def _widget_row(presentation_id: object = None) -> dict[str, object]:
    """Widget w1, created at 10ms, status `on`."""
    return listed_row(
        "w1",
        0,
        10 * MS,
        10 * MS,
        {"prop__status": "on"},
        presentation_id=presentation_id,
    )


# ---------------------------------------------------------------------------
# Claim 70: one active state stub per type; the rest commented
# ---------------------------------------------------------------------------


def test_one_active_state_stub_per_type_named_for_it(spanning: Path) -> None:
    """The active `tables` are one stub per type, `name` = `kind` = the type,
    in type-name order — no engine kind and no junction (claim 70)."""
    tables = _active_tables(_generate(spanning))
    assert tables == [{"name": name, "kind": name} for name in _SPANNING_TYPES]


def test_engine_kind_and_junction_stubs_commented_without_name(spanning: Path) -> None:
    """Every engine kind's state stub and every collection's junction stub is
    commented, its name left for the author, in registry order (claim 70)."""
    lines = _generate(spanning).splitlines()
    commented_kinds = [
        match.group(1)
        for line in lines
        if (match := _COMMENTED_STATE_STUB.match(line)) is not None
    ]
    junctions = [
        (match.group(1), match.group(2))
        for line in lines
        if (match := _COMMENTED_JUNCTION_STUB.match(line)) is not None
    ]
    assert commented_kinds == _SPANNING_ENGINE_KINDS
    assert junctions == _SPANNING_COLLECTIONS
    for owner, prop_name in _SPANNING_COLLECTIONS:
        assert f"    # - name: <name this {owner}.{prop_name} junction>" in lines


#: The registry description the junction-description test gives the
#: `engine__queue.waiters` membership table.
_WAITERS_DESCRIPTION = "Customers and orders waiting on a courier"


def _describe_waiters(sidecar: dict[str, object]) -> dict[str, object]:
    """Give the `engine__queue.waiters` membership table a description."""
    tables = cast("list[dict[str, object]]", sidecar["tables"])
    (waiters,) = (
        table
        for table in tables
        if table["category"] == "membership"
        and table["record_kind"] == "engine__queue"
        and table["property"] == "waiters"
    )
    waiters["description"] = _WAITERS_DESCRIPTION
    return sidecar


def test_engine_kind_and_junction_stubs_carry_registry_descriptions(
    tmp_path: Path,
) -> None:
    """An engine kind's stub carries its `engine_kinds` description, and a
    junction stub its membership table's description, beside the name; a
    junction whose table declares none carries no suffix (claim 70)."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_spanning(emit_dir, Defect("described waiters", sidecar=_describe_waiters))
    lines = _generate(emit_dir).splitlines()
    assert (
        "    # - name: <name this engine__queue table>  # A courier's request queue"
        in lines
    )
    assert (
        "    # - name: <name this engine__queue.waiters junction>"
        f"  # {_WAITERS_DESCRIPTION}" in lines
    )
    assert "    # - name: <name this engine__pairing.pairs junction>" in lines


def test_never_composes_a_membership_table_name(spanning: Path) -> None:
    """No membership table name appears anywhere in the proposal (claim 70)."""
    assert "membership__" not in _generate(spanning)


# ---------------------------------------------------------------------------
# Claim 71: stub annotations
# ---------------------------------------------------------------------------


def test_multi_origin_type_carries_origin_comment_and_note(spanning: Path) -> None:
    """`customer` (origins `listed`, `arrives:signup`) carries the origin-id
    comment and the `columns` / `where` note; single-origin `depot` carries
    neither (claim 71)."""
    lines = _generate(spanning).splitlines()
    assert _stub(lines, "customer") == [
        "    # origin ids: listed (form listed);"
        " arrives:signup (form arrives, name signup)",
        "    # `columns` and `where` can read `origin`"
        " (e.g. to split this table by origin)",
        "    - name: customer",
        "      kind: customer",
    ]
    assert _stub(lines, "depot") == ["    - name: depot", "      kind: depot"]


def test_zero_row_type_stub_says_it_has_no_rows(tmp_path: Path) -> None:
    """A type whose records table has zero rows carries a note saying so
    (claim 71)."""
    lines = _generate(build_empty_source_emit(tmp_path)).splitlines()
    assert _stub(lines, "location") == [
        "    # location has no rows in this emit",
        "    - name: location",
        "      kind: location",
    ]


def test_type_with_rows_carries_no_zero_row_note(spanning: Path) -> None:
    """No spanning type is empty, so no stub carries the no-rows note — not
    even beside the zero-row engine kind `engine__pairing` (claim 71)."""
    assert "has no rows" not in _generate(spanning)


def test_declared_type_description_is_written(tmp_path: Path) -> None:
    """A type's registry description is written above its stub (claim 71)."""
    decl = replace(_widget("constant"), description="Widgets on the shop floor.")
    emit_dir = _write_one_type_emit(tmp_path / "emit", decl, [_widget_row()])
    lines = _generate(emit_dir).splitlines()
    assert _stub(lines, "widget") == [
        "    # Widgets on the shop floor.",
        "    - name: widget",
        "      kind: widget",
    ]


# ---------------------------------------------------------------------------
# Claim 72: the `versions` events stub
# ---------------------------------------------------------------------------


def test_versions_stub_active_for_tracked_types_rest_commented(spanning: Path) -> None:
    """`versions` has one active source per type with a tracked column; the
    untracked `parcel`, every engine kind (`engine__queue`'s tracked `head`
    included) and every membership source are commented (claim 72)."""
    content = _generate(spanning)
    assert content.endswith(
        "  events:\n"
        "    name: versions\n"
        "    sources:\n"
        "      - kind: courier\n"
        "      - kind: customer\n"
        "      - kind: depot\n"
        "      - kind: order\n"
        "      # - kind: parcel  # lifecycle-only: no tracked property\n"
        "      # - kind: engine__decision  # engine kind\n"
        "      # - kind: engine__pairing  # engine kind\n"
        "      # - kind: engine__queue  # engine kind\n"
        + "".join(
            f"      # - membership: {{kind: {owner}, property: {prop_name}}}\n"
            for owner, prop_name in _SPANNING_COLLECTIONS
        )
    )


def test_no_tracked_type_fully_comments_versions_stub(tmp_path: Path) -> None:
    """No type has a tracked column -> the whole stub is commented, with the
    lifecycle-only note, and the active tables still plan clean (claim 72)."""
    emit_dir = _write_one_type_emit(
        tmp_path / "emit", _widget("constant"), [_widget_row()]
    )
    content = _generate(emit_dir)
    assert content.endswith(
        "  # this emit's declared history is lifecycle-only (create/deactivation"
        " spine events only)\n"
        "  # -- no type carries a tracked property; uncomment to opt in\n"
        "  # events:\n"
        "  #   name: versions\n"
        "  #   sources:\n"
        "  #     - kind: widget  # lifecycle-only: no tracked property\n"
    )
    assert "\n  events:\n" not in content
    _assert_plans_clean(emit_dir, content, tmp_path)


# ---------------------------------------------------------------------------
# Claim 73: determinism
# ---------------------------------------------------------------------------


def test_two_runs_byte_identical(tmp_path: Path) -> None:
    """Two generations — of one emit, and of a second write of the same
    fixture — are byte-identical (claim 73)."""
    first_emit = _spanning(tmp_path / "first")
    first = _generate(first_emit)
    assert _generate(first_emit) == first
    assert _generate(_spanning(tmp_path / "second")) == first


# ---------------------------------------------------------------------------
# Claim 74: the unedited active proposal exports clean
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", ["duckdb", "csv"])
def test_unedited_proposal_exports_clean(
    spanning: Path, tmp_path: Path, fmt: Literal["duckdb", "csv"]
) -> None:
    """The proposal, unedited, plans and exports on spanning; every written
    table is named for a type, plus the `versions` log, and no
    `elected-key-duplicate` notice is emitted (claim 74)."""
    content = _generate(spanning)
    _assert_plans_clean(spanning, content, tmp_path)
    config = _load(content, tmp_path)
    sink = RecordingNoticeSink()
    if fmt == "csv":
        out = tmp_path / "out"
        out.mkdir()
    else:
        out = tmp_path / "out.duckdb"
    with open_emit(spanning) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        export_source(emit, config, out, fmt, anchor, sink, None)
    written = (
        sorted(path.stem for path in out.glob("*.csv"))
        if fmt == "csv"
        else [name for name, _, _ in duckdb_content(out)]
    )
    assert written == sorted([*_SPANNING_TYPES, "versions"])
    assert [n for n in sink.notices if n.code == ELECTED_KEY_DUPLICATE_CODE] == []


# ---------------------------------------------------------------------------
# Kept rules
# ---------------------------------------------------------------------------


def test_never_proposes_where_or_columns(spanning: Path) -> None:
    """No `where` or `columns` key is proposed, active or commented — the
    origin note names them in prose only."""
    lines = _generate(spanning).splitlines()
    assert [line for line in lines if _PROPOSED_SELECTION_KEY.match(line)] == []


def test_slice_only_type_columns_never_proposed_one_notice_each(
    spanning: Path,
) -> None:
    """Every `slice_only` `prop__` column of every type draws exactly one
    `slice-only-column-omitted` notice, types in name order, and is never
    proposed."""
    content = _generate(spanning)
    notices = _generate_notices(spanning)
    assert [n.code for n in notices] == ["slice-only-column-omitted"] * len(
        _SPANNING_SLICE_ONLY
    )
    assert [n.message for n in notices] == [
        f"kind '{kind}': column '{column}' is temporal_class: slice_only;"
        " omitted from the source init proposal"
        for kind, column in _SPANNING_SLICE_ONLY
    ]
    assert all(column not in content for _, column in _SPANNING_SLICE_ONLY)


def test_slice_only_column_of_tracked_type_one_notice(tmp_path: Path) -> None:
    """A tracked type's `slice_only` column draws one notice and is never
    proposed, its tracked sibling feeding the active `versions` source."""
    emit_dir = build_slice_only_source_emit(tmp_path)
    content = _generate(emit_dir)
    notices = _generate_notices(emit_dir)
    assert [(n.code, n.message) for n in notices] == [
        (
            "slice-only-column-omitted",
            "kind 'patient': column 'prop__loyalty_tier' is temporal_class:"
            " slice_only; omitted from the source init proposal",
        )
    ]
    assert "loyalty_tier" not in content
    assert "      - kind: patient\n" in content


def test_slice_only_column_of_commented_engine_kind_one_notice(
    tmp_path: Path,
) -> None:
    """An engine kind's `slice_only` column draws one notice though its stub
    is commented (Decision 11)."""
    notices = _generate_notices(build_slice_only_kind_column_emit(tmp_path))
    assert [(n.code, n.message) for n in notices] == [
        (
            "slice-only-column-omitted",
            "kind 'engine__booking': column 'prop__rebooked_to' is temporal_class:"
            " slice_only; omitted from the source init proposal",
        )
    ]


def test_keys_proposal_is_the_cross_mode_block(spanning: Path) -> None:
    """The `keys` block is the cross-mode proposal verbatim: with no
    `presentation_keys`, each kind proposes `record_index` with `record_id`
    the commented alternative."""
    content = _generate(spanning)
    with open_emit(spanning) as emit:
        block = render_keys_block(propose_key_election(emit.sidecar))
    assert "".join(f"{line}\n" for line in block) in content
    assert "  # customer: record_id\n  customer: record_index\n" in content
    assert "presentation_id" not in content


_INCOHERENT_WIDGET_KEYS: dict[str, object] = {
    "widget": {
        "key": {
            **partition_key(key_space("counter", prefix="", width=3, start=1)),
            # 'counter' expects unique_within='emit', branch_stable=False,
            # slice_stable=False — disagrees with the declared scalars.
            "unique_within": "branch",
            "branch_stable": True,
            "slice_stable": True,
        }
    }
}


def test_incoherent_presentation_keys_raises(tmp_path: Path) -> None:
    """A present-but-incoherent `presentation_keys` block ->
    `PresentationKeysInvalidError`."""
    decl = replace(_widget("constant"), presentation_id_type="BIGINT")
    emit_dir = _write_one_type_emit(
        tmp_path / "emit",
        decl,
        [_widget_row(presentation_id=1)],
        extra={"presentation_keys": _INCOHERENT_WIDGET_KEYS},
    )
    with pytest.raises(PresentationKeysInvalidError):
        _generate(emit_dir)


def test_scenario_comment_present_when_declared(tmp_path: Path) -> None:
    """A declared `scenario_description` opens the proposal as a
    `# Scenario:` block."""
    emit_dir = _write_one_type_emit(
        tmp_path / "emit",
        _widget("tracked"),
        [_widget_row()],
        extra={"scenario_description": "A widget workshop."},
    )
    assert _generate(emit_dir).startswith("# Scenario:\n#   A widget workshop.\n")


def test_scenario_comment_absent_when_not_declared(spanning: Path) -> None:
    """No `scenario_description` -> no `# Scenario:` block."""
    assert "# Scenario:" not in _generate(spanning)


def test_type_named_versions_comments_events_stub(tmp_path: Path) -> None:
    """A tracked type named `versions` keeps its active state stub; the
    `versions` events stub is written commented with the collision note,
    and the active part plans clean."""
    decl = listed_type("versions", (prop("status", "VARCHAR", "tracked"),))
    row = listed_row("x01", 0, 10 * MS, 10 * MS, {"prop__status": "on"})
    emit_dir = _write_one_type_emit(tmp_path / "emit", decl, [row])
    content = _generate(emit_dir)
    assert _active_tables(content) == [{"name": "versions", "kind": "versions"}]
    assert content.endswith(
        "  # NOTE: name 'versions' collides with an earlier proposal above;"
        " rename one before uncommenting\n"
        "  # events:\n"
        "  #   name: versions\n"
        "  #   sources:\n"
        "  #     - kind: versions\n"
    )
    _assert_plans_clean(emit_dir, content, tmp_path)
