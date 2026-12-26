"""Tests for `exporters.source.init.generate_source_init_config`: the proposal
from the registries (source.md § `init --mode source` inference contract), claims 70-74
and the kept rules.

Covers:
- Claim 70: one active state stub per type, `name` = `kind` = the type, in
  type-name order, then per engine kind named for it without the engine
  namespace, headed by its registry description; every junction stub
  commented with its name left for the author.
- Claim 71: a multi-origin type's origin-id comment, `where` note and the
  commented `columns:` line that adds `origin` and `origin_number`; a zero-row kind's no-rows note; a declared type description.
- Claim 72: the `versions` stub's active sources are the tracked kinds, an
  engine kind's under its short name as `item_type`; untracked kinds and
  membership sources commented; the stub fully commented when no kind has a
  tracked column.
- Claim 73: two runs are byte-identical.
- Claim 74: the active proposal, unedited, exports clean on spanning to
  DuckDB and CSV, every active table named for a kind (plus `versions`),
  with no `elected-key-duplicate` notice; `decision` holds every decision
  and the log's `engine__queue` rows carry item_type `queue`.
- Name collisions: an engine kind whose short name equals a type's is
  written commented under the collision note, its `versions` source a
  commented alternative.
- References into commented kinds: a kind's reference whose every target
  kind gets no active table (a collision-commented engine kind) is written
  as an `ignore:` on its state stub and its active `versions` source, each
  under a comment naming the property and its targets; a reference with a
  shipped target, or a `slice_only` one, is not; the unedited proposal ships
  no edge into an unshipped kind.
- Dates: every table's own times and the log's are proposed `epoch_seconds`,
  under one comment above the tables; marked columns: `test_time_marks.py`.
- Kept rules: no active `where` / `columns` proposed; `slice_only` columns never
  proposed, one notice each; the keys proposal and the incoherent
  `presentation_keys` raise; the scenario comment iff declared; a type named
  `versions` comments the events stub with the collision note.

Emits: the spanning fixture (`_support/spanning.py`), `_source_emits`
builders, and test-local `write_emit` emits of one listed-origin type.
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import datetime
from typing import TYPE_CHECKING, Literal, cast

import duckdb
import pytest
import yaml
from _support.emit_rows import history_row
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.sidecar_builder import (
    Defect,
    EngineKindDecl,
    any_kind_reference_columns,
    decision_columns,
    key_space,
    partition_key,
    reference_columns,
    write_emit,
)
from _support.spanning import write_spanning

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.loader import load_export_config
from fabulexa_forge.exporters.election import (
    ELECTED_KEY_DUPLICATE_CODE,
    resolve_election,
)
from fabulexa_forge.exporters.keys_init import (
    propose_key_election,
    render_keys_block,
)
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
    from collections.abc import Sequence
    from pathlib import Path

    from _support.sidecar_builder import TemporalClass, TypeDecl

    from fabulexa_forge.config.models import ExportConfig
    from fabulexa_forge.notices import Notice
    from fabulexa_forge.reader.sidecar import ColumnSpec

#: The spanning fixture's types, in name order.
_SPANNING_TYPES = ["courier", "customer", "depot", "order", "parcel"]

#: The spanning fixture's engine kinds, in name order, each with its
#: proposed table name (the kind without the engine namespace).
_SPANNING_ENGINE_KINDS = [
    ("engine__decision", "decision"),
    ("engine__pairing", "pairing"),
    ("engine__queue", "queue"),
]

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

#: The `render:` every state stub proposes for the table's own times.
_OWN_TIMES = {
    "created_sim_time": "epoch_seconds",
    "deactivated_at": "epoch_seconds",
    "last_mutation_sim_time": "epoch_seconds",
}

#: Those lines as written in an active stub.
_RENDER_LINES = [
    "      render:",
    *(f"        {column}: {form}" for column, form in _OWN_TIMES.items()),
]

_COMMENTED_STATE_STUB = re.compile(r"^    # - name: ")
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
    """Load the generated YAML and build a source plan against it, anchored as
    by the CLI's `--base-date 2024-01-01 --timezone UTC` — must not raise."""
    config = _load(content, tmp_path)
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(
            emit.sidecar.runtime(), config.rebase, datetime(2024, 1, 1), "UTC"
        )
        assert anchor is not None
        election = resolve_election(emit.sidecar, config.keys)
        build_source_plan(emit, config, anchor, election, discard_notice_sink)


def _active_tables(content: str) -> list[dict[str, object]]:
    """The parsed active `source.tables` entries of a generated config."""
    parsed = cast(
        "dict[str, dict[str, list[dict[str, object]]]]", yaml.safe_load(content)
    )
    return parsed["source"]["tables"]


def _stub(lines: list[str], kind: str) -> list[str]:
    """An active state stub's lines: the comment lines directly above it
    (stopping at a commented-out stub line), then its `name:` / `kind:` lines.
    """
    end = lines.index(f"      kind: {kind}")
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


def test_one_active_state_stub_per_kind(spanning: Path) -> None:
    """The active `tables` are one stub per type, `name` = `kind` = the type,
    in type-name order, then one per engine kind named for the kind without
    the engine namespace, in name order — no junction and no `ignore:`
    (claim 70)."""
    tables = _active_tables(_generate(spanning))
    assert tables == [
        *(
            {"name": name, "kind": name, "render": _OWN_TIMES}
            for name in _SPANNING_TYPES
        ),
        *(
            {"name": name, "kind": kind, "render": _OWN_TIMES}
            for kind, name in _SPANNING_ENGINE_KINDS
        ),
    ]


def test_engine_kind_stubs_headed_by_registry_description(spanning: Path) -> None:
    """Each engine kind's active stub is headed by its `engine_kinds`
    description; the zero-row `engine__pairing` also by the no-rows note
    (claim 70, 71)."""
    lines = _generate(spanning).splitlines()
    with open_emit(spanning) as emit:
        engine_kinds = emit.sidecar.engine_kinds()
    for kind, name in _SPANNING_ENGINE_KINDS:
        rows_note = (
            [f"    # {kind} has no rows in this emit"]
            if kind == "engine__pairing"
            else []
        )
        assert _stub(lines, kind) == [
            f"    # {engine_kinds[kind].description}",
            *rows_note,
            f"    - name: {name}",
            f"      kind: {kind}",
        ]


def test_junction_stubs_commented_without_name(spanning: Path) -> None:
    """Every collection's junction stub is commented, its name left for the
    author, in registry order; no state stub is commented (claim 70)."""
    lines = _generate(spanning).splitlines()
    commented_stubs = [
        line
        for line in lines
        if _COMMENTED_STATE_STUB.match(line) is not None and "junction>" not in line
    ]
    junctions = [
        (match.group(1), match.group(2))
        for line in lines
        if (match := _COMMENTED_JUNCTION_STUB.match(line)) is not None
    ]
    assert commented_stubs == []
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


def test_junction_stubs_carry_registry_descriptions(tmp_path: Path) -> None:
    """A junction stub carries its membership table's description beside the
    name; a junction whose table declares none carries no suffix (claim 70)."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_spanning(emit_dir, Defect("described waiters", sidecar=_describe_waiters))
    lines = _generate(emit_dir).splitlines()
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
    comment, the `where` note and, under the sentence saying why they are left
    out, a commented `columns:` line: the two origin columns, then the default
    projection less the elected identity; single-origin `depot` carries none
    (claim 71)."""
    lines = _generate(spanning).splitlines()
    assert _stub(lines, "customer") == [
        "    # origin ids: listed (form listed);"
        " arrives:signup (form arrives, name signup)",
        "    # `where: {origin: <id>}` splits this table by origin and shows no column",
        "    - name: customer",
        "      kind: customer",
    ]
    end = lines.index("      kind: customer")
    assert lines[end + 1 : end + 3] == [
        "      # origin and origin_number say which step of the simulation made"
        " the row; they are left out because they can give away planted causes",
        "      # columns: [origin, origin_number, created_sim_time, active,"
        " deactivated_at, last_mutation_sim_time, prop__state__loyalty,"
        " prop__run__loyalty, prop__segment]",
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


def test_kind_with_rows_carries_no_zero_row_note(spanning: Path) -> None:
    """Only the zero-row engine kind `engine__pairing` carries the no-rows
    note; no spanning type is empty (claim 71)."""
    assert [
        line for line in _generate(spanning).splitlines() if "has no rows" in line
    ] == ["    # engine__pairing has no rows in this emit"]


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


def _tracked_kinds(emit_dir: Path) -> set[str]:
    """The kinds whose records table has a `tracked` `prop__` column, read
    from the sidecar's temporal classes."""
    with open_emit(emit_dir) as emit:
        sidecar = emit.sidecar
        return {
            kind
            for kind in (*sidecar.types(), *sidecar.engine_kinds())
            if any(
                column.name.startswith("prop__")
                and sidecar.temporal_class(f"records__{kind}", column.name) == "tracked"
                for column in sidecar.columns(f"records__{kind}")
            )
        }


def test_versions_stub_active_for_tracked_kinds_rest_commented(spanning: Path) -> None:
    """`versions` has one active source per kind with a tracked column, types
    then engine kinds, an engine kind's carrying its short name as
    `item_type`; untracked kinds and every membership source are commented,
    exactly as the sidecar's temporal classes say (claim 72). Under
    `sources:`, the comment naming a source's own `render`, which elects
    nothing: the sidecar does not say which property is an instant."""
    tracked = _tracked_kinds(spanning)
    assert "engine__queue" in tracked
    assert "parcel" not in tracked
    engine_entries = {
        kind: (f"- kind: {kind}", f"  item_type: {name}")
        for kind, name in _SPANNING_ENGINE_KINDS
    }
    kinds = [*_SPANNING_TYPES, *engine_entries]
    entries = {kind: engine_entries.get(kind, (f"- kind: {kind}",)) for kind in kinds}
    untracked_note = "  # lifecycle-only: no tracked property"
    content = _generate(spanning)
    assert content.endswith(
        "  events:\n"
        "    name: versions\n"
        "    render:\n"
        "      event_sim_time: epoch_seconds\n"
        "    sources:\n"
        "      # a source's render: {<property>: {instant: epoch_seconds}} shows a"
        " property that is an instant as epoch time in changes;\n"
        "      # a table of the kind that publishes the property must elect the"
        " same\n"
        + "".join(
            f"      {line}\n"
            for kind in kinds
            if kind in tracked
            for line in entries[kind]
        )
        + "".join(
            f"      # {line}{untracked_note if at == 0 else ''}\n"
            for kind in kinds
            if kind not in tracked
            for at, line in enumerate(entries[kind])
        )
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
        "  # -- no kind carries a tracked property; uncomment to opt in\n"
        "  # events:\n"
        "  #   name: versions\n"
        "  #   render:\n"
        "  #     event_sim_time: epoch_seconds\n"
        "  #   sources:\n"
        "  #     - kind: widget  # lifecycle-only: no tracked property\n"
    )
    assert "\n  events:\n" not in content
    _assert_plans_clean(emit_dir, content, tmp_path)


# ---------------------------------------------------------------------------
# Dates: a table's own times and the log's
# ---------------------------------------------------------------------------


def test_one_comment_says_the_format_is_a_starting_point(spanning: Path) -> None:
    """Above the tables, once: the format proposed, that it is no recommendation,
    the others by name, and what leaving a table's own time out means."""
    content = _generate(spanning)
    assert (
        "\nsource:\n"
        "  # Every date below is proposed as epoch_seconds, whole seconds since"
        " 1970-01-01 00:00 UTC.\n"
        "  # That is a starting point, not a recommendation: decide what this"
        " company's application database would do.\n"
        "  # The other formats: timestamp, date, time, timestamptz,"
        " epoch_milliseconds, epoch_microseconds, nanoseconds_from_start.\n"
        "  # A table's own time (created_sim_time) or the log's (event_sim_time)"
        " taken out of `render` is a timestamp.\n"
        "  tables:\n"
    ) in content
    assert content.count("The other formats") == 1


def test_a_junction_uncommented_keeps_the_format(
    spanning: Path, tmp_path: Path
) -> None:
    """Every junction stub named and uncommented as written: the proposal exports,
    and no column of any table is a date or a timestamp."""
    lines = _generate(spanning).splitlines()
    named: list[str] = []
    for line in lines:
        if "- name: <name this " in line:
            named.append(f"    - name: junction_{len(named)}")
        elif line.startswith("    #   "):
            named.append(line.replace("# ", "", 1))
        else:
            named.append(line)
    content = "\n".join(named) + "\n"
    tables = _active_tables(content)
    junctions = [table for table in tables if "membership" in table]
    assert len(junctions) == len(_SPANNING_COLLECTIONS)
    assert all(
        table["render"]
        == {"joined_sim_time": "epoch_seconds", "left_sim_time": "epoch_seconds"}
        for table in junctions
    )

    out = _export_duckdb(spanning, content, tmp_path)

    with duckdb.connect(str(out), read_only=True) as conn:
        types = {
            (str(table), str(column)): str(sql_type)
            for table, column, sql_type in conn.execute(
                "SELECT table_name, column_name, data_type"
                " FROM information_schema.columns"
            ).fetchall()
        }
    assert len({table for table, _ in types}) == len(tables) + 1
    assert [at for at, sql_type in types.items() if sql_type.startswith("TIME")] == []
    assert [at for at, sql_type in types.items() if sql_type == "DATE"] == []
    assert types["order", "updated_at"] == "BIGINT"
    assert types["versions", "occurred_at"] == "BIGINT"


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


def test_proposal_opens_with_an_active_title(spanning: Path) -> None:
    """The title and its comment sit under the header comments, above `mode`;
    an emit with no `scenario_name` (spanning) is named for what the mode
    writes. Declared names: `tests/test_cli_init.py`."""
    content = _generate(spanning)
    assert (
        "\n\n# The README's first line: name the dataset for the people who will"
        ' open it.\ntitle: "Application database"\nmode: source\n'
    ) in content
    assert next(iter(yaml.safe_load(content))) == "title"


@pytest.mark.parametrize("fmt", ["duckdb", "csv"])
def test_unedited_proposal_exports_clean(
    spanning: Path, tmp_path: Path, fmt: Literal["duckdb", "csv"]
) -> None:
    """The proposal, unedited, plans and exports on spanning; every written
    table is named for a kind, plus the `versions` log, and no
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
    assert written == sorted(
        [*_SPANNING_TYPES, *(name for _, name in _SPANNING_ENGINE_KINDS), "versions"]
    )
    assert [n for n in sink.notices if n.code == ELECTED_KEY_DUPLICATE_CODE] == []


def test_unedited_proposal_ships_engine_kind_rows(
    spanning: Path, tmp_path: Path
) -> None:
    """Each engine-kind table holds its records table's row count, and the
    log's `engine__queue` rows carry item_type `queue` (claim 74)."""
    out = _export_duckdb(spanning, _generate(spanning), tmp_path)
    with duckdb.connect(str(out), read_only=True) as conn, open_emit(spanning) as emit:
        for kind, name in _SPANNING_ENGINE_KINDS:
            row = conn.execute(f'SELECT count(*) FROM "{name}"').fetchone()
            assert row is not None
            assert row[0] == emit.sidecar.table(f"records__{kind}").rows, kind
        item_types = {
            str(item_type)
            for (item_type,) in conn.execute(
                'SELECT DISTINCT "item_type" FROM "versions"'
            ).fetchall()
        }
    assert "queue" in item_types
    assert "engine__queue" not in item_types


# ---------------------------------------------------------------------------
# Kept rules
# ---------------------------------------------------------------------------


def test_never_proposes_where_or_columns(spanning: Path) -> None:
    """No `where` key is proposed, active or commented, and no active
    `columns`: the one commented `columns:` line per multi-origin type adds
    the origin columns."""
    lines = _generate(spanning).splitlines()
    assert [
        line.split(":")[0] for line in lines if _PROPOSED_SELECTION_KEY.match(line)
    ] == ["      # columns"] * 3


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
    """An engine kind's `slice_only` column draws one notice and is never
    proposed."""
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
    assert _active_tables(content) == [
        {"name": "versions", "kind": "versions", "render": _OWN_TIMES}
    ]
    assert content.endswith(
        "  # NOTE: name 'versions' collides with an earlier proposal above;"
        " rename one before uncommenting\n"
        "  # events:\n"
        "  #   name: versions\n"
        "  #   render:\n"
        "  #     event_sim_time: epoch_seconds\n"
        "  #   sources:\n"
        "  #     - kind: versions\n"
    )
    _assert_plans_clean(emit_dir, content, tmp_path)


# ---------------------------------------------------------------------------
# Name collisions and references into commented kinds: the `ignore:` proposal
# ---------------------------------------------------------------------------

_ENGINE_A = EngineKindDecl(
    name="engine__service",
    role="fact",
    description="Engine kind service",
    columns=(prop("note", "VARCHAR", "constant"),),
)
_ENGINE_B = EngineKindDecl(
    name="engine__timetable_version",
    role="fact",
    description="Engine kind timetable_version",
    columns=(prop("note", "VARCHAR", "constant"),),
)
_GADGET = listed_type("gadget", (prop("label", "VARCHAR", "constant"),))

#: Types named for `engine__service` / `engine__timetable_version`'s short
#: names, so both engine kinds' tables are proposed commented out (the
#: collision).
_COLLIDING_TYPES = tuple(
    listed_type(name, (prop("label", "VARCHAR", "constant"),))
    for name in ("service", "timetable_version")
)

_ENGINE_DECISION = EngineKindDecl(
    name="engine__decision",
    role="fact",
    description="A decision",
    columns=(*decision_columns(("widget",)), prop("note", "VARCHAR", "tracked")),
)
_DECISION_TYPE = listed_type("decision", (prop("label", "VARCHAR", "constant"),))

_TRUNK = {"fork_path": "trunk", "parent": None, "slice_at": 100 * MS, "replication": ""}


def _write_reference_emit(
    dest: Path,
    columns: Sequence[dict[str, object]],
    *,
    types: Sequence[TypeDecl] = (*_COLLIDING_TYPES, _GADGET),
    engine_kinds: Sequence[EngineKindDecl] = (_ENGINE_A, _ENGINE_B),
) -> Path:
    """Write a row-less emit: a `widget` type carrying `columns` and a tracked
    `status`, beside `types` and `engine_kinds` (by default the types `service`,
    `timetable_version`, `gadget` and the engine kinds `engine__service` /
    `engine__timetable_version`, whose short names collide). Creates `dest`."""
    dest.mkdir()
    widget = listed_type("widget", (*columns, prop("status", "VARCHAR", "tracked")))
    write_emit(
        dest,
        types=(*types, widget),
        engine_kinds=tuple(engine_kinds),
        rows={},
        branches=(_TRUNK,),
    )
    return dest


def _write_decision_collision_emit(dest: Path) -> Path:
    """A type `decision` beside `engine__decision` (tracked `note`), and a
    `widget` whose tracked `pick` references `engine__decision`."""
    return _write_reference_emit(
        dest,
        reference_columns(
            "pick", "engine__decision", history_tracked=True, temporal_class="tracked"
        ),
        types=(_DECISION_TYPE,),
        engine_kinds=(_ENGINE_DECISION,),
    )


def _active_sources(content: str) -> list[dict[str, object]]:
    """The parsed active `source.events.sources` of a generated config."""
    parsed = cast(
        "dict[str, dict[str, dict[str, list[dict[str, object]]]]]",
        yaml.safe_load(content),
    )
    return parsed["source"]["events"]["sources"]


def _following(lines: list[str], line: str, count: int) -> list[str]:
    """The `count` lines directly after the one line equal to `line`."""
    at = lines.index(line)
    return lines[at + 1 : at + 1 + count]


#: The collision note heading a proposal commented out for name `decision`.
_DECISION_NOTE = (
    "NOTE: name 'decision' collides with an earlier proposal above;"
    " rename one before uncommenting"
)

#: The comment above each `widget` `ignore:` line; `{where}` is `below` on
#: the state stub, `above` on the `versions` source.
_PICK_COMMENT = (
    "# pick references engine__decision, whose table is proposed"
    " commented out {where}; delete this entry if you uncomment it"
)


def test_engine_kind_short_name_collision_comments_its_stub(tmp_path: Path) -> None:
    """A type `decision` keeps its active stub; `engine__decision`'s stub is
    written commented under the collision note, and its `versions` source is
    a commented alternative under the same note; the active part plans
    clean."""
    emit_dir = _write_decision_collision_emit(tmp_path / "emit")
    content = _generate(emit_dir)
    lines = content.splitlines()
    assert [table["name"] for table in _active_tables(content)] == [
        "decision",
        "widget",
    ]
    assert _following(lines, "      kind: widget", 9) == [
        f"      {_PICK_COMMENT.format(where='below')}",
        "      ignore: [prop__pick]",
        *_RENDER_LINES,
        f"    # {_DECISION_NOTE}",
        "    # A decision",
        "    # engine__decision has no rows in this emit",
    ]
    assert _following(lines, "    # engine__decision has no rows in this emit", 6) == [
        "    # - name: decision",
        "    #   kind: engine__decision",
        *(line.replace("    ", "    # ", 1) for line in _RENDER_LINES),
    ]
    assert f"      # - kind: engine__decision  # {_DECISION_NOTE}" in lines
    assert _following(
        lines, f"      # - kind: engine__decision  # {_DECISION_NOTE}", 1
    ) == ["      #   item_type: decision"]
    assert _active_sources(content) == [{"kind": "widget", "ignore": ["pick"]}]
    assert _following(lines, "      - kind: widget", 2) == [
        f"        {_PICK_COMMENT.format(where='above')}",
        "        ignore: [pick]",
    ]
    _assert_plans_clean(emit_dir, content, tmp_path)


def test_reference_into_shipped_kind_kept(spanning: Path) -> None:
    """`order` (references `customer`, `courier`), `parcel` (references
    `order`) and `courier` (references `engine__queue`, now shipped as
    `queue`) carry no `ignore:` anywhere."""
    content = _generate(spanning)
    assert "ignore:" not in content
    assert {"kind": "order"} in _active_sources(content)
    with open_emit(spanning) as emit:
        assert _reference_targets(
            emit.sidecar.column("records__order", "prop__courier")
        ) == ("courier",)
        assert _reference_targets(
            emit.sidecar.column("records__courier", "prop__capacity__queue")
        ) == ("engine__queue",)


def test_any_kind_reference_into_commented_kinds_ignores_pair(
    tmp_path: Path,
) -> None:
    """An any-kind reference over two collision-commented engine kinds -> the
    table `ignore` lists `prop__slot, ref_kind__slot` and the events `ignore`
    lists `slot`."""
    columns = any_kind_reference_columns(
        "slot",
        ("engine__service", "engine__timetable_version"),
        history_tracked=True,
        temporal_class="tracked",
    )
    content = _generate(_write_reference_emit(tmp_path / "emit", columns))
    tables = {table["name"]: table for table in _active_tables(content)}
    assert tables["widget"] == {
        "name": "widget",
        "kind": "widget",
        "ignore": ["prop__slot", "ref_kind__slot"],
        "render": _OWN_TIMES,
    }
    assert _active_sources(content) == [{"kind": "widget", "ignore": ["slot"]}]
    assert (
        "      # slot references engine__service, engine__timetable_version,"
        " whose tables are proposed commented out below; delete this entry if you uncomment them"
        in content.splitlines()
    )


def test_any_kind_reference_with_a_shipped_target_kept(tmp_path: Path) -> None:
    """An any-kind reference over one type (`gadget`) and one
    collision-commented engine kind -> no `ignore:` anywhere."""
    columns = any_kind_reference_columns(
        "slot",
        ("engine__service", "gadget"),
        history_tracked=True,
        temporal_class="tracked",
    )
    content = _generate(_write_reference_emit(tmp_path / "emit", columns))
    assert "ignore:" not in content
    tables = {table["name"]: table for table in _active_tables(content)}
    assert tables["widget"] == {
        "name": "widget",
        "kind": "widget",
        "render": _OWN_TIMES,
    }


def test_slice_only_reference_not_named(tmp_path: Path) -> None:
    """A `slice_only` reference into a collision-commented engine kind -> no
    `ignore:` entry, and its one `slice-only-column-omitted` notice."""
    columns = reference_columns(
        "hold", "engine__service", history_tracked=False, temporal_class="slice_only"
    )
    emit_dir = _write_reference_emit(tmp_path / "emit", columns)
    content = _generate(emit_dir)
    assert "ignore:" not in content
    assert "hold" not in content
    assert [(n.code, n.message) for n in _generate_notices(emit_dir)] == [
        (
            "slice-only-column-omitted",
            "kind 'widget': column 'prop__hold' is temporal_class: slice_only;"
            " omitted from the source init proposal",
        )
    ]


def _reference_targets(column: ColumnSpec) -> tuple[str, ...]:
    """A column's declared target kinds; empty for a non-reference."""
    if column.references is not None:
        return (column.references,)
    return column.references_kinds or ()


def _unshipped_properties(
    emit_dir: Path, kind: str, shipped: frozenset[str]
) -> list[str]:
    """`kind`'s reference properties `<p>` whose every (declared) target kind
    is outside `shipped`, read from the sidecar."""
    with open_emit(emit_dir) as emit:
        return [
            column.name.removeprefix("prop__")
            for column in emit.sidecar.columns(f"records__{kind}")
            if column.name.startswith("prop__")
            and (targets := _reference_targets(column))
            and shipped.isdisjoint(targets)
        ]


def _export_duckdb(emit_dir: Path, content: str, tmp_path: Path) -> Path:
    """Export the generated YAML over `emit_dir` to a DuckDB file, anchored
    at the CLI's `--base-date 2024-01-01 --timezone UTC` (a `write_emit` emit
    declares no runtime block)."""
    config = _load(content, tmp_path)
    out = tmp_path / "out.duckdb"
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(
            emit.sidecar.runtime(), None, datetime(2024, 1, 1), "UTC"
        )
        export_source(emit, config, out, "duckdb", anchor, discard_notice_sink, None)
    return out


def test_unedited_proposal_ships_no_edge_into_an_unshipped_kind(
    tmp_path: Path,
) -> None:
    """Export the unedited collision proposal: no state table has an output
    column for a reference whose targets are all unshipped, and the
    `versions` log exports (the proposal's closure; `widget.pick` into the
    collision-commented `engine__decision` is the case)."""
    emit_dir = _write_decision_collision_emit(tmp_path / "emit")
    content = _generate(emit_dir)
    tables = _active_tables(content)
    shipped = frozenset(str(table["kind"]) for table in tables)
    unshipped = {
        str(table["kind"]): _unshipped_properties(emit_dir, str(table["kind"]), shipped)
        for table in tables
    }
    assert unshipped["widget"] == ["pick"]

    out = _export_duckdb(emit_dir, content, tmp_path)

    with duckdb.connect(str(out), read_only=True) as conn:
        for table in tables:
            name, kind = str(table["name"]), str(table["kind"])
            columns = {
                str(row[0]) for row in conn.execute(f'DESCRIBE "{name}"').fetchall()
            }
            for prop_name in unshipped[kind]:
                assert prop_name not in columns, (name, prop_name)
                assert f"{prop_name}_kind" not in columns, (name, prop_name)
        written = {
            str(row[0])
            for row in conn.execute(
                "SELECT table_name FROM information_schema.tables"
            ).fetchall()
        }
    assert written == {"decision", "widget", "versions"}
