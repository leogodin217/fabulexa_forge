"""Tests for exporters/edge_render.py and election.least_key_relation_sql.

Each render is composed over a small spine SELECT (`id`, `kind`, `cell` per
numbered row) and run against a bundle, the way a mode composes it into its
own SELECT (design doc
`docs/architecture/key-election.md` § Rendering a reference). Bundles, each the presentation variant (`customer` BIGINT
1001/1002, `courier` VARCHAR CR-01/CR-02) unless named otherwise:

- `marked`: one corrupt run deleting k02 and r02 and dangling
  `order.customer` and `order.courier` (customer orphans k02 -> index 1 /
  1002, `__dangling__0` -> -1 / -1; courier r02 -> 1 / 'CR-02').
- `duplicated`: one corrupt run duplicating k01 with `presentation_id` 999
  on the copy (k01 holds 1001 and 999); nothing deleted, so k02 (created 15)
  and r02 (created 10) exist.
- `ubigint`: the UBIGINT variant after deleting k02 and dangling
  `order.customer` (the dangle records no presentation key).
"""

from __future__ import annotations

import re
from dataclasses import replace
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.corrupt_runs import (
    dangle_order_reference,
    delete_record,
    presentation_dir,
    run_corrupt,
)
from _support.notices import RecordingNoticeSink
from _support.spanning import write_spanning_presentation_typed

from fabulexa_forge._sql import sql_literal
from fabulexa_forge.derivations.translated_order import least_key_relation_sql
from fabulexa_forge.errors import ExportError
from fabulexa_forge.exporters.edge_render import (
    UnrenderableSite,
    build_edge_render,
    report_unrenderable_references,
)
from fabulexa_forge.notices import REFERENCE_UNRENDERABLE
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from fabulexa_forge.config.models import KeySurface
    from fabulexa_forge.reader.sidecar import Sidecar

#: One spine row: (id, kind, cell).
_Spine = tuple[str | None, str | None, int | None]


def _value_sql(value: str | int | None) -> str:
    """A spine value as a SQL literal (NULL for None)."""
    if value is None:
        return "NULL"
    return sql_literal(value) if isinstance(value, str) else str(value)


def _spine_sql(spine: Sequence[_Spine]) -> str:
    """The spine as a typed SELECT: `n` (row number), `id` VARCHAR, `kind`
    VARCHAR, `cell` BIGINT."""
    values = ", ".join(
        f"({n}, CAST({_value_sql(i)} AS VARCHAR), CAST({_value_sql(k)} AS VARCHAR),"
        f" CAST({_value_sql(c)} AS BIGINT))"
        for n, (i, k, c) in enumerate(spine)
    )
    return f'SELECT * FROM (VALUES {values}) AS "_v"("n", "id", "kind", "cell")'


def _render(
    emit_dir: Path,
    spine: Sequence[_Spine],
    target_kinds: tuple[str, ...],
    surfaces: Mapping[str, KeySurface],
    column_type: str,
    *,
    kind: bool = False,
    cell: bool = False,
    horizon_ns: int | None = None,
    shadow: str | None = None,
) -> list[tuple[object, bool]]:
    """Render the spine's `id` by `build_edge_render` and run it over the bundle.

    Args:
        emit_dir: The bundle.
        spine: The spine rows.
        target_kinds: The column's declared targets.
        surfaces: Each target's surface.
        column_type: The column's type.
        kind: Pass the spine's `kind` as the row's target-kind column.
        cell: Pass the spine's `cell` as the index cell (a cell site).
        horizon_ns: The site's horizon.
        shadow: A SELECT bound to `records__customer` around the query (a
            truncation shadow), or None.

    Returns:
        One (value, unrenderable) per result row, in spine order.
    """
    with open_emit(emit_dir) as emit:
        sql = _render_sql(
            emit.sidecar,
            spine,
            target_kinds,
            surfaces,
            column_type,
            kind=kind,
            cell=cell,
            horizon_ns=horizon_ns,
        )
        if shadow is not None:
            sql = f'WITH "records__customer" AS ({shadow}) {sql}'
        return [(row[0], bool(row[1])) for row in emit.query(sql, ())]


def _render_sql(
    sidecar: Sidecar,
    spine: Sequence[_Spine],
    target_kinds: tuple[str, ...],
    surfaces: Mapping[str, KeySurface],
    column_type: str,
    *,
    kind: bool,
    cell: bool,
    horizon_ns: int | None,
) -> str:
    """The SELECT `_render` runs: the spine's `id` rendered by
    `build_edge_render`, then its `unrenderable` predicate, in spine order
    (arguments as `_render`)."""
    edge = build_edge_render(
        sidecar,
        "trunk",
        target_kinds,
        surfaces,
        '"_s"."id"',
        '"_s"."kind"' if kind else None,
        '"_s"."cell"' if cell else None,
        horizon_ns,
        column_type,
        "_e",
    )
    return (
        f"SELECT {edge.expr}, {edge.unrenderable} FROM ({_spine_sql(spine)})"
        f' AS "_s" {" ".join(edge.joins)} ORDER BY "_s"."n"'
    )


def _values(rendered: list[tuple[object, bool]]) -> list[object]:
    """The rendered values alone."""
    return [value for value, _ in rendered]


def _flags(rendered: list[tuple[object, bool]]) -> list[bool]:
    """The unrenderable predicates alone."""
    return [flag for _, flag in rendered]


def _operation(
    kind: str, target: dict[str, object], **extra: object
) -> dict[str, object]:
    """One corrupt operation over one row."""
    return {"kind": kind, "target": target, "amount": {"count": 1}, **extra}


@pytest.fixture(scope="module")
def marked(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The `marked` bundle (see the module docstring)."""
    work = tmp_path_factory.mktemp("marked")
    return run_corrupt(
        presentation_dir(work / "source"),
        [
            delete_record("records__customer", "k02"),
            delete_record("records__courier", "r02"),
            dangle_order_reference("prop__customer"),
            dangle_order_reference("prop__courier"),
        ],
        work / "out",
        1,
    )


@pytest.fixture(scope="module")
def duplicated(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The `duplicated` bundle (see the module docstring)."""
    work = tmp_path_factory.mktemp("duplicated")
    return run_corrupt(
        presentation_dir(work / "source"),
        [
            _operation(
                "duplicate_rows",
                {
                    "table": "records__customer",
                    "where": {"record_id": "k01"},
                    "columns": ["presentation_id"],
                },
                mutation={"kind": "sentinel", "value": 999},
            )
        ],
        work / "out",
        1,
    )


@pytest.fixture(scope="module")
def ubigint(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The `ubigint` bundle (see the module docstring)."""
    work = tmp_path_factory.mktemp("ubigint")
    source = work / "source"
    source.mkdir()
    write_spanning_presentation_typed(source, "UBIGINT")
    return run_corrupt(
        source,
        [
            delete_record("records__customer", "k02"),
            dangle_order_reference("prop__customer"),
        ],
        work / "out",
        1,
    )


_CUSTOMER = ("customer",)
_INDEX: dict[str, KeySurface] = {"customer": "record_index"}
_PRESENTATION: dict[str, KeySurface] = {"customer": "presentation_id"}

# ---------------------------------------------------------------------------
# The translated-site order, one step at a time
# ---------------------------------------------------------------------------


def test_step1_answers_from_the_relation_the_query_binds(marked: Path) -> None:
    """Step 1: k01, present at the horizon, renders its key from the identity
    relation the query binds at the site's horizon, ahead of the tape's end:
    under a shadow binding `records__customer` with every index raised by 10
    it renders 10, where the physical table (step 2) says 0."""
    shadow = (
        'SELECT * REPLACE ("record_index" + 10 AS "record_index")'
        ' FROM main."records__customer"'
    )
    plain = _render(marked, [("k01", None, None)], _CUSTOMER, _INDEX, "BIGINT")
    shadowed = _render(
        marked, [("k01", None, None)], _CUSTOMER, _INDEX, "BIGINT", shadow=shadow
    )

    assert plain == [(0, False)]
    assert shadowed == [(10, False)]


@pytest.mark.parametrize(
    ("target", "surface", "column_type", "horizon_ns", "expected"),
    [
        ("customer", "record_index", "BIGINT", 10, 1),
        ("customer", "presentation_id", "BIGINT", 10, 1002),
        ("courier", "record_index", "BIGINT", 5, 1),
        ("courier", "presentation_id", "VARCHAR", 5, "CR-02"),
    ],
    ids=["customer_index", "customer_presentation", "courier_index", "courier_text"],
)
def test_step2_a_record_created_after_the_horizon_renders_its_own_key(
    duplicated: Path,
    target: str,
    surface: KeySurface,
    column_type: str,
    horizon_ns: int,
    expected: object,
) -> None:
    """Step 2: k02 (created 15) at horizon 10 and r02 (created 10) at horizon
    5 are absent from the relation at the horizon; each renders its own key
    from the tape's end, not NULL nor the raw id."""
    record_id = "k02" if target == "customer" else "r02"

    rendered = _render(
        duplicated,
        [(record_id, None, None)],
        (target,),
        {target: surface},
        column_type,
        horizon_ns=horizon_ns,
    )

    assert rendered == [(expected, False)]


def test_step2_reads_the_physical_table_beneath_a_shadow(marked: Path) -> None:
    """Step 2 reads `main."records__customer"`, the emit's own tape's end: a
    shadow binding `records__customer` without k01 hides it from step 1, and
    step 2 still finds its index 0 (sprint decision 8)."""
    shadow = 'SELECT * FROM main."records__customer" WHERE "record_id" <> \'k01\''

    rendered = _render(
        marked, [("k01", None, None)], _CUSTOMER, _INDEX, "BIGINT", shadow=shadow
    )

    assert rendered == [(0, False)]


@pytest.mark.parametrize("horizon_ns", [None, 51], ids=["tape_end", "horizon"])
@pytest.mark.parametrize(
    ("target", "surface", "column_type", "expected"),
    [
        ("customer", "record_index", "BIGINT", [1, -1]),
        ("customer", "presentation_id", "BIGINT", [1002, -1]),
        ("courier", "record_index", "BIGINT", [1, -1]),
        ("courier", "presentation_id", "VARCHAR", ["CR-02", "__dangling__0"]),
    ],
    ids=["customer_index", "customer_presentation", "courier_index", "courier_text"],
)
def test_step3_recorded_orphans_render_their_keys(
    marked: Path,
    target: str,
    surface: KeySurface,
    column_type: str,
    expected: list[object],
    horizon_ns: int | None,
) -> None:
    """Step 3: a deleted target renders its recorded old index / presentation
    key, a dangle its recorded -1 / minted key, at every horizon."""
    deleted = "k02" if target == "customer" else "r02"

    rendered = _render(
        marked,
        [(deleted, None, None), ("__dangling__0", None, None)],
        (target,),
        {target: surface},
        column_type,
        horizon_ns=horizon_ns,
    )

    assert rendered == [(expected[0], False), (expected[1], False)]


def test_step4_a_varchar_column_holds_the_id(marked: Path) -> None:
    """Step 4: in a VARCHAR column an id with no key renders verbatim and the
    predicate is the literal FALSE; a resolved id renders its key as text."""
    rendered = _render(
        marked,
        [("k99", None, None), ("k01", None, None)],
        _CUSTOMER,
        _INDEX,
        "VARCHAR",
    )

    assert rendered == [("k99", False), ("0", False)]


def test_step5_null_with_the_predicate_true_on_exactly_those_rows(
    marked: Path,
) -> None:
    """Step 5: in a BIGINT column an id with no key anywhere renders NULL and
    only its row carries the predicate."""
    rendered = _render(
        marked,
        [("k01", None, None), ("k99", None, None), ("k02", None, None)],
        _CUSTOMER,
        _INDEX,
        "BIGINT",
    )

    assert _values(rendered) == [0, None, 1]
    assert _flags(rendered) == [False, True, False]


def test_ubigint_dangle_has_no_presentation_key(ubigint: Path) -> None:
    """Step 5 (fourth case): on the UBIGINT variant the dangle recorded no
    presentation key, so it renders NULL in the UBIGINT column with the
    predicate true; the deleted k02 renders its recorded 1002."""
    rendered = _render(
        ubigint,
        [("__dangling__0", None, None), ("k02", None, None)],
        _CUSTOMER,
        _PRESENTATION,
        "UBIGINT",
    )

    assert rendered == [(None, True), (1002, False)]


# ---------------------------------------------------------------------------
# Cell sites, NULL ids and the row's kind
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("surface", "column_type", "expected"),
    [
        ("record_index", "BIGINT", [5, -1]),
        ("record_id", "VARCHAR", ["k01", "__dangling__0"]),
        ("presentation_id", "BIGINT", [1001, -1]),
    ],
)
def test_cell_site_renders_by_surface(
    marked: Path, surface: KeySurface, column_type: str, expected: list[object]
) -> None:
    """At a cell site `record_index` renders the cell (5, though k01's index
    is 0), `record_id` the id, and `presentation_id` takes the translated
    order (the bundle has no presentation cell for an edge)."""
    rendered = _render(
        marked,
        [("k01", None, 5), ("__dangling__0", None, -1)],
        _CUSTOMER,
        {"customer": surface},
        column_type,
        cell=True,
    )

    assert _values(rendered) == expected
    assert _flags(rendered) == [False, False]


def test_null_id_renders_null_and_is_not_unrenderable(marked: Path) -> None:
    """A NULL id renders NULL with the predicate false, at a translated and
    at a cell site."""
    translated = _render(marked, [(None, None, None)], _CUSTOMER, _INDEX, "BIGINT")
    cell = _render(
        marked, [(None, None, None)], _CUSTOMER, _PRESENTATION, "BIGINT", cell=True
    )

    assert translated == cell == [(None, False)]


def test_row_kind_decides_the_target(marked: Path) -> None:
    """Over two targets: a row naming courier renders r01's index, a kind
    outside the targets and a NULL kind have no key (NULL, predicate
    true)."""
    rendered = _render(
        marked,
        [("r01", "courier", None), ("k01", "widget", None), ("k01", None, None)],
        ("customer", "courier"),
        {"customer": "record_index", "courier": "record_index"},
        "BIGINT",
        kind=True,
    )

    assert rendered == [(0, False), (None, True), (None, True)]


def test_null_kind_over_one_target_is_that_target(marked: Path) -> None:
    """Over one declared target a NULL kind names that target."""
    rendered = _render(
        marked, [("k01", None, None)], _CUSTOMER, _INDEX, "BIGINT", kind=True
    )

    assert rendered == [(0, False)]


@pytest.mark.parametrize(
    "target_kinds", [_CUSTOMER, ("customer", "courier")], ids=["one", "two"]
)
def test_row_kind_render_plans_only_hash_joins(
    marked: Path, target_kinds: tuple[str, ...]
) -> None:
    """With a row-kind column every translation join is still a hash join:
    the kind match rides the join key, not a second ON conjunct, which DuckDB
    plans as a nested-loop join (spine x relation — the source-mode wall-time
    regression this pins). The plan holds one HASH_JOIN per translation join
    and no other join operator."""
    surfaces = dict.fromkeys(target_kinds, "presentation_id")
    with open_emit(marked) as emit:
        translation_joins = build_edge_render(
            emit.sidecar,
            "trunk",
            target_kinds,
            surfaces,
            '"_s"."id"',
            '"_s"."kind"',
            None,
            None,
            "BIGINT",
            "_e",
        ).joins
        sql = _render_sql(
            emit.sidecar,
            [("k01", "customer", None)],
            target_kinds,
            surfaces,
            "BIGINT",
            kind=True,
            cell=False,
            horizon_ns=None,
        )
        plan = "\n".join(str(row[1]) for row in emit.query(f"EXPLAIN {sql}", ()))
    operators = re.findall(r"\b[A-Z_]*JOIN\b|\bCROSS_PRODUCT\b", plan)

    assert operators == ["HASH_JOIN"] * len(translation_joins), plan


def test_conflicting_presentation_keys_render_the_least_once(
    duplicated: Path,
) -> None:
    """k01's copies carry 1001 and 999: each spine row naming k01 renders
    the least, 999, once (the doc's § Mechanism 4)."""
    rendered = _render(
        duplicated,
        [("k01", None, None), ("k01", None, None)],
        _CUSTOMER,
        _PRESENTATION,
        "BIGINT",
    )

    assert rendered == [(999, False), (999, False)]


def test_surfaces_must_cover_exactly_the_targets(marked: Path) -> None:
    """A surface for a kind outside the targets, or a target without one,
    is refused."""
    refused: tuple[dict[str, KeySurface], ...] = (
        {"customer": "record_index", "courier": "record_index"},
        {},
    )
    with open_emit(marked) as emit:
        for surfaces in refused:
            with pytest.raises(ExportError):
                build_edge_render(
                    emit.sidecar,
                    "trunk",
                    _CUSTOMER,
                    surfaces,
                    '"_s"."id"',
                    None,
                    None,
                    None,
                    "BIGINT",
                    "_e",
                )


# ---------------------------------------------------------------------------
# least_key_relation_sql
# ---------------------------------------------------------------------------


def test_least_key_relation_one_row_per_record_typed_min() -> None:
    """One row per record_id carrying its least key, typed as the input; NULL
    only when every key of the record is NULL."""
    relation = (
        "SELECT * FROM (VALUES ('a', CAST(5 AS UBIGINT)), ('a', 2),"
        " ('b', NULL), ('b', NULL), ('c', NULL), ('c', 3))"
        ' AS "_v"("record_id", "presentation_id")'
    )
    sql = least_key_relation_sql(relation, "presentation_id")

    with duckdb.connect() as conn:
        rows = conn.execute(f"{sql} ORDER BY 1").fetchall()
        types = [row[1] for row in conn.execute(f"DESCRIBE {sql}").fetchall()]

    assert rows == [("a", 2), ("b", None), ("c", 3)]
    assert types == ["VARCHAR", "UBIGINT"]


# ---------------------------------------------------------------------------
# report_unrenderable_references
# ---------------------------------------------------------------------------


def _site(column: str, count_sql: str) -> UnrenderableSite:
    """A site on table `order` over customer's `record_index`, BIGINT."""
    return UnrenderableSite(
        table="order",
        column=column,
        surfaces=_INDEX,
        target_kinds=_CUSTOMER,
        column_type="BIGINT",
        count_parts=(count_sql,),
    )


def test_report_delivers_one_notice_per_site_with_a_null(marked: Path) -> None:
    """A zero count delivers nothing; a positive count delivers one
    `reference-unrenderable` notice in the doc's § Notices text, in site
    order."""
    sink = RecordingNoticeSink()
    with open_emit(marked) as emit:
        report_unrenderable_references(
            emit,
            [_site("a_key", "SELECT 0"), _site("b_key", "SELECT 2")],
            sink,
        )

    assert [(n.code, n.message) for n in sink.notices] == [
        (
            REFERENCE_UNRENDERABLE,
            "table 'order' column 'b_key': 2 reference(s) name no customer record"
            " and no corrupt run recorded a record_index key for them (or the row"
            " names no declared kind); the column's type BIGINT cannot hold the id,"
            " so they render NULL. Elect record_id for customer to render them"
            " verbatim",
        )
    ]


def test_report_sums_a_sites_count_parts(marked: Path) -> None:
    """A site's count is the sum of its parts' counts, each run on its own
    (a journey table's one count per lifecycle): parts counting 0, 2 and 1
    report three references."""
    sink = RecordingNoticeSink()
    site = replace(
        _site("a_key", "SELECT 0"), count_parts=("SELECT 0", "SELECT 2", "SELECT 1")
    )

    with open_emit(marked) as emit:
        report_unrenderable_references(emit, [site], sink)

    (notice,) = sink.notices
    assert " 3 reference(s) " in notice.message
