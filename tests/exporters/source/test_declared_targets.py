"""Source referencing columns over declared targets, on the declared-targets
builder emit (`_source_emits.build_declared_targets_emit`), and the event
log's `item_id` on the keys builder emit (`_source_emits.build_source_keys_emit`).

Each test exports to DuckDB through `export_source` under one key election
and reads the written tables back: the rendered type of each referencing
column follows the shared rule over the column's declared targets, a cell
naming a kind outside them falls through without error, and the log's
`item_id` follows the same rule over its sources' elected surfaces. A
`NULL` rendering draws one `reference-unrenderable` notice per column.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.notices import RecordingNoticeSink, discard_notice_sink

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import (
    ExportConfig,
    MembershipRef,
    SourceConfig,
    SourceEventsDecl,
    SourceEventSourceDecl,
    SourceTableDecl,
)
from fabulexa_forge.exporters.source.engine import export_source
from fabulexa_forge.notices import REFERENCE_UNRENDERABLE
from fabulexa_forge.reader.emit import open_emit

from ._source_emits import (
    PAIRING_KIND,
    UNDECLARED_KIND_CELLS,
    build_declared_targets_emit,
    build_source_keys_emit,
)

if TYPE_CHECKING:
    from pathlib import Path

    from _support.sidecar_builder import Defect

    from fabulexa_forge.config.models import KeySurface
    from fabulexa_forge.notices import NoticeSink

_LINKS = SourceTableDecl(name="links", kind=PAIRING_KIND)
_SLOTS = SourceTableDecl(
    name="slots", membership=MembershipRef(kind=PAIRING_KIND, property="slots")
)

_ALPHA_INDEX: "dict[str, KeySurface]" = {"alpha": "record_index"}
"""alpha elects record_index, beta keeps record_id: surfaces of differing type."""

_BOTH_INDEX: "dict[str, KeySurface]" = {
    "alpha": "record_index",
    "beta": "record_index",
}
"""alpha and beta both elect record_index: one surface type."""


def export_link_tables(
    tmp_path: Path,
    keys: "dict[str, KeySurface] | None",
    defect: Defect | None,
    notice_sink: NoticeSink = discard_notice_sink,
) -> dict[str, tuple[dict[str, str], list[dict[str, object]]]]:
    """Export `links` and `slots` over the declared-targets emit to DuckDB.

    Args:
        tmp_path: A scratch directory receiving the emit and the export.
        keys: The key election, or None for every kind at `record_id`.
        defect: A named defect of the emit, or None.
        notice_sink: Receiver for the export's notices.

    Returns:
        Each table's (output column -> DuckDB type, rows keyed by column),
        rows in the written order.
    """
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    build_declared_targets_emit(emit_dir, defect)
    config = ExportConfig(
        title="Test export",
        mode="source",
        source=SourceConfig(tables=(_LINKS, _SLOTS)),
        keys=keys,
    )
    return export_to_duckdb(emit_dir, config, tmp_path / "out.duckdb", notice_sink)


def export_to_duckdb(
    emit_dir: Path,
    config: ExportConfig,
    out: Path,
    notice_sink: NoticeSink = discard_notice_sink,
) -> dict[str, tuple[dict[str, str], list[dict[str, object]]]]:
    """Export `config` over the emit at `emit_dir` to the DuckDB file `out`,
    its notices to `notice_sink`.

    Returns:
        Each written table's (output column -> DuckDB type, rows keyed by
        column), rows in the written order.
    """
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        export_source(emit, config, out, "duckdb", anchor, notice_sink, None)
    conn = duckdb.connect(str(out), read_only=True)
    try:
        names = [str(row[0]) for row in conn.execute("SHOW TABLES").fetchall()]
        return {name: read_table(conn, name) for name in names}
    finally:
        conn.close()


def read_table(
    conn: duckdb.DuckDBPyConnection, name: str
) -> tuple[dict[str, str], list[dict[str, object]]]:
    """One written table's (column -> type, rows keyed by column)."""
    types = {
        str(column): str(column_type)
        for column, column_type, *_ in conn.execute(f'DESCRIBE "{name}"').fetchall()
    }
    rows = [
        dict(zip(types, row))
        for row in conn.execute(f'SELECT * FROM "{name}"').fetchall()
    ]
    return types, rows


def unrenderable_columns(sink: RecordingNoticeSink, table: str) -> list[str]:
    """The columns of `table` the sink's `reference-unrenderable` notices
    name, delivery order, each notice counting exactly one row."""
    columns = []
    for notice in sink.notices:
        head = f"table '{table}' column '"
        if notice.code != REFERENCE_UNRENDERABLE or not notice.message.startswith(head):
            continue
        column, rest = notice.message[len(head) :].split("': ", 1)
        assert rest.startswith("1 reference(s) "), notice.message
        columns.append(column)
    return columns


def link(rows: list[dict[str, object]], record_id: str) -> dict[str, object]:
    """The `links` row of `record_id`."""
    return next(row for row in rows if row["id"] == record_id)


def slot(
    rows: list[dict[str, object]], owner: str, join_index: int
) -> dict[str, object]:
    """The `slots` row of `owner` at `join_index`."""
    return next(
        row
        for row in rows
        if row["engine__pairing_id"] == owner and row["join_index"] == join_index
    )


# ---------------------------------------------------------------------------
# Claim 10: member columns follow the rendered-type rule
# ---------------------------------------------------------------------------


def test_member_column_over_one_record_index_target_renders_bigint(
    tmp_path: Path,
) -> None:
    """A member field over one `record_index` target renders `BIGINT`
    (claim 10)."""
    types, rows = export_link_tables(tmp_path, _ALPHA_INDEX, None)["slots"]
    assert types["one_id"] == "BIGINT"
    assert [slot(rows, "l01", index)["one_id"] for index in (0, 1)] == [0, 1]


def test_member_column_over_mixed_surfaces_renders_varchar(tmp_path: Path) -> None:
    """A member field over targets mixing `record_index` and `record_id`
    renders `VARCHAR`, the index digit-rendered (claim 10)."""
    types, rows = export_link_tables(tmp_path, _ALPHA_INDEX, None)["slots"]
    assert types["mixed_id"] == "VARCHAR"
    assert slot(rows, "l01", 0)["mixed_id"] == "b01"
    assert slot(rows, "l01", 1)["mixed_id"] == "1"


def test_member_column_over_one_shared_surface_type_renders_it(
    tmp_path: Path,
) -> None:
    """A member field whose targets all elect `record_index` renders `BIGINT`
    (claim 10)."""
    types, rows = export_link_tables(tmp_path, _BOTH_INDEX, None)["slots"]
    assert types["mixed_id"] == "BIGINT"
    assert slot(rows, "l01", 0)["mixed_id"] == 0


# ---------------------------------------------------------------------------
# Claim 11: no declared target
# ---------------------------------------------------------------------------


def test_reference_without_declared_target_renders_varchar_null(
    tmp_path: Path,
) -> None:
    """An any-kind column with empty `references_kinds` renders `VARCHAR`,
    `NULL` on a conformant emit (claim 11)."""
    types, rows = export_link_tables(tmp_path, _ALPHA_INDEX, None)["links"]
    assert types["none"] == "VARCHAR"
    assert [row["none"] for row in rows] == [None, None, None]


def test_reference_without_declared_target_renders_defect_cell_verbatim(
    tmp_path: Path,
) -> None:
    """An any-kind column with empty `references_kinds` renders a defect
    cell's id verbatim (claim 11)."""
    types, rows = export_link_tables(tmp_path, _ALPHA_INDEX, UNDECLARED_KIND_CELLS)[
        "links"
    ]
    assert types["none"] == "VARCHAR"
    assert (link(rows, "l02")["none"], link(rows, "l02")["none_kind"]) == (
        "a01",
        "alpha",
    )


# ---------------------------------------------------------------------------
# Claim 12: a cell naming an undeclared kind
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("keys", "expected"),
    [
        (None, {"pick": "g01", "solo": "b01"}),
        (_ALPHA_INDEX, {"pick": "g01", "solo": None}),
        (_BOTH_INDEX, {"pick": None, "solo": None}),
    ],
    ids=["all-record-id", "alpha-index", "both-index"],
)
def test_state_cell_naming_undeclared_kind_falls_through(
    tmp_path: Path,
    keys: "dict[str, KeySurface] | None",
    expected: dict[str, object],
) -> None:
    """A state-table cell naming a kind outside its column's declared targets
    renders its id verbatim under a `VARCHAR` column and `NULL` under a
    `BIGINT` one, without error — the one-target `solo` included (claim 12).
    Each `NULL` column draws one `reference-unrenderable` notice counting
    the row (`docs/architecture/key-election.md` § Rendering a reference:
    a row naming no declared kind)."""
    sink = RecordingNoticeSink()
    types, rows = export_link_tables(tmp_path, keys, UNDECLARED_KIND_CELLS, sink)[
        "links"
    ]
    l02 = link(rows, "l02")
    assert {column: l02[column] for column in expected} == expected
    for column, value in expected.items():
        assert types[column] == ("BIGINT" if value is None else "VARCHAR")
    assert unrenderable_columns(sink, "links") == [
        column for column, value in expected.items() if value is None
    ]


@pytest.mark.parametrize(
    ("keys", "expected"),
    [
        (None, {"one_id": "b01", "mixed_id": "g01"}),
        (_ALPHA_INDEX, {"one_id": None, "mixed_id": "g01"}),
        (_BOTH_INDEX, {"one_id": None, "mixed_id": None}),
    ],
    ids=["all-record-id", "alpha-index", "both-index"],
)
def test_junction_cell_naming_undeclared_kind_falls_through(
    tmp_path: Path,
    keys: "dict[str, KeySurface] | None",
    expected: dict[str, object],
) -> None:
    """A junction member cell naming a kind outside its field's declared
    targets renders its id verbatim under a `VARCHAR` column and `NULL` under
    a `BIGINT` one, without error (claim 12). Each `NULL` column draws one
    `reference-unrenderable` notice counting the row (design doc
    `docs/architecture/key-election.md` § Rendering a reference)."""
    sink = RecordingNoticeSink()
    types, rows = export_link_tables(tmp_path, keys, UNDECLARED_KIND_CELLS, sink)[
        "slots"
    ]
    row = slot(rows, "l01", 0)
    assert {column: row[column] for column in expected} == expected
    for column, value in expected.items():
        assert types[column] == ("BIGINT" if value is None else "VARCHAR")
    assert unrenderable_columns(sink, "slots") == [
        column for column, value in expected.items() if value is None
    ]


# ---------------------------------------------------------------------------
# Claim 21: junction order compares `join_index` as a number
# ---------------------------------------------------------------------------


def test_junction_orders_join_index_numerically(tmp_path: Path) -> None:
    """An owner with eleven members joining at one instant comes out in
    numeric `join_index` order — 2 before 10, which a `VARCHAR` tie-break
    inverts (claim 21)."""
    _types, rows = export_link_tables(tmp_path, None, None)["slots"]
    l03 = [row["join_index"] for row in rows if row["engine__pairing_id"] == "l03"]
    assert l03 == list(range(11))


# ---------------------------------------------------------------------------
# Claim 13: the event log's `item_id` follows the rendered-type rule
# ---------------------------------------------------------------------------

_VERSIONS = SourceEventsDecl(
    name="versions",
    sources=(SourceEventSourceDecl(kind="visit"), SourceEventSourceDecl(kind="actor")),
)
"""One log auditing the keys emit's `visit` and `actor`, each carrying a
`BIGINT` `presentation_id`."""


@pytest.mark.parametrize(
    ("keys", "expected_type", "expected_ids"),
    [
        (
            {"visit": "record_index", "actor": "record_index"},
            "BIGINT",
            {("visit", 0), ("actor", 0), ("actor", 1)},
        ),
        (
            {"visit": "record_index"},
            "VARCHAR",
            {("visit", "0"), ("actor", "act001"), ("actor", "act002")},
        ),
        (
            {"visit": "record_index", "actor": "presentation_id"},
            "BIGINT",
            {("visit", 0), ("actor", 2001), ("actor", 2002)},
        ),
    ],
    ids=["uniform-record-index", "record-index-and-record-id", "bigint-surfaces"],
)
def test_event_log_item_id_follows_rendered_type_rule(
    tmp_path: Path,
    keys: "dict[str, KeySurface]",
    expected_type: str,
    expected_ids: set[tuple[str, object]],
) -> None:
    """`item_id` renders the one surface type its sources share — uniform
    `record_index` `BIGINT`, `record_index` beside a `BIGINT`
    `presentation_id` `BIGINT` — and `VARCHAR` when they differ, the index
    digit-rendered (claim 13)."""
    config = ExportConfig(
        title="Test export",
        mode="source",
        source=SourceConfig(events=_VERSIONS),
        keys=keys,
    )
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    types, rows = export_to_duckdb(
        build_source_keys_emit(emit_dir), config, tmp_path / "out.duckdb"
    )["versions"]
    assert types["item_id"] == expected_type
    assert {(row["item_type"], row["item_id"]) for row in rows} == expected_ids
