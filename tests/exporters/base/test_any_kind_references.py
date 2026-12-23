"""Tests for base's any-kind references over declared targets (claims 58-64).

Every emit is `_base_emits.build_any_kind_reference_emit` (optionally with its
`UNDECLARED_KIND_CELL` defect): `engine__queue`'s constant any-kind `head`
over `customer` (VARCHAR `presentation_id`) and `order` (BIGINT
`presentation_id`), and the any-kind `idle` with an empty `references_kinds`.
Renders are built directly via build_base_plan + build_base_render_sql, with
the key election resolved from the sidecar where a case elects one; a case
asserting `reference-unrenderable` notices compiles through the engine
(`_support.base_export.export_base_table`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.base_export import export_base_table
from _support.notices import discard_notice_sink

from fabulexa_forge.config.models import BaseConfig
from fabulexa_forge.derivations.guard import require_single_branch
from fabulexa_forge.derivations.state_at import (
    build_state_at_end_sql,
    build_state_at_sql,
)
from fabulexa_forge.exporters.base.plan import build_base_plan
from fabulexa_forge.exporters.base.renders import build_base_render_sql
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.reader.emit import open_emit

from ._base_emits import (
    DAY_NS,
    QUEUE_KIND,
    UNDECLARED_KIND_CELL,
    build_any_kind_reference_emit,
)

if TYPE_CHECKING:
    from pathlib import Path

    from _support.sidecar_builder import Defect

    from fabulexa_forge.config.models import KeySurface
    from fabulexa_forge.reader.emit import Emit

#: A horizon strictly before k02's creation (3*DAY), after every other record's.
_BEFORE_K02 = 2 * DAY_NS + 1

_HEAD_COLUMNS = ("prop__head", "ref_kind__head", "head_key")


def _render_sql(
    emit: Emit,
    elections: dict[str, KeySurface] | None,
    exclude: list[str] | None,
    horizon_ns: int | None,
) -> str:
    """The `engine__queue` render under `elections` (kind -> surface) and
    `exclude`, at `horizon_ns` (the tape's end when None)."""
    election = None if elections is None else resolve_election(emit.sidecar, elections)
    config = None if exclude is None else BaseConfig(exclude=exclude)
    plan = build_base_plan(emit.sidecar, config, discard_notice_sink, election=election)
    spec = next(t for t in plan.tables if t.kind == QUEUE_KIND)
    fork_path = require_single_branch(emit.sidecar)
    return build_base_render_sql(
        emit.sidecar, fork_path, spec, None, horizon_ns, copied=True
    )


def _column_types(emit: Emit, sql: str) -> dict[str, str]:
    """Output column name -> DuckDB type, in SELECT order."""
    return {str(row[0]): str(row[1]) for row in emit.query(f"DESCRIBE {sql}", ())}


def _rows_by_id(
    emit: Emit, sql: str, columns: tuple[str, ...]
) -> dict[object, tuple[object, ...]]:
    """`id` -> the named output columns, one entry per rendered row."""
    select = ", ".join(f'"{column}"' for column in ("id", *columns))
    rows = emit.query(f'SELECT {select} FROM ({sql}) AS "_t"', ())
    return {row[0]: tuple(row[1:]) for row in rows}


def _queue_render(
    tmp_path: Path,
    columns: tuple[str, ...],
    *,
    elections: dict[str, KeySurface] | None = None,
    exclude: list[str] | None = None,
    horizon_ns: int | None = None,
    defect: Defect | None = None,
) -> tuple[dict[str, str], dict[object, tuple[object, ...]]]:
    """Build the any-kind emit, render `engine__queue`, and read it back.

    Returns:
        (output column -> type, `id` -> the named columns).
    """
    emit_dir = build_any_kind_reference_emit(tmp_path, defect=defect)
    with open_emit(emit_dir) as emit:
        sql = _render_sql(emit, elections, exclude, horizon_ns)
        return _column_types(emit, sql), _rows_by_id(emit, sql, columns)


def test_any_kind_reference_ships_pair_then_key(tmp_path: Path) -> None:
    """Claim 58: an any-kind reference ships `prop__<p>`, `ref_kind__<p>`,
    `<p>_key` in that order; the key is the named record's `record_index`."""
    types, rows = _queue_render(tmp_path, _HEAD_COLUMNS)

    names = list(types)
    assert names[names.index("deactivated_at") + 1 :] == [
        *_HEAD_COLUMNS,
        "prop__idle",
        "ref_kind__idle",
        "idle_key",
    ]
    assert rows == {
        "q01": ("k01", "customer", 0),
        "q02": ("o01", "order", 0),
        "q03": ("k02", "customer", 1),
        "q04": (None, None, None),
    }


def test_key_before_target_creation_is_the_targets_own_index(
    tmp_path: Path,
) -> None:
    """Claim 59 (builder half): under a horizon before k02's creation, q03's
    key is k02's own index 1 (translated-site step 2, a later record: design
    doc § Mechanism 1, The rendering) and its id and kind stay."""
    _, rows = _queue_render(tmp_path, _HEAD_COLUMNS, horizon_ns=_BEFORE_K02)

    assert rows["q03"] == ("k02", "customer", 1)
    assert rows["q01"] == ("k01", "customer", 0)


def test_empty_references_kinds_ships_bigint_null_key(tmp_path: Path) -> None:
    """Claim 60: `idle`, whose `references_kinds` is empty, ships a typed NULL
    BIGINT `idle_key` and its `prop__idle` verbatim."""
    types, rows = _queue_render(tmp_path, ("prop__idle", "idle_key"))

    assert types["idle_key"] == "BIGINT"
    assert set(rows.values()) == {(None, None)}


@pytest.mark.parametrize(
    ("elections", "value", "noticed"),
    [
        (None, "o01", ["head_key"]),
        (
            {"customer": "presentation_id", "order": "presentation_id"},
            "o01",
            ["head_key"],
        ),
        (
            {"customer": "record_index", "order": "presentation_id"},
            None,
            ["prop__head", "head_key"],
        ),
    ],
    ids=["record_id", "mixed_types", "all_bigint"],
)
def test_undeclared_kind_cell_null_key_keeps_id(
    tmp_path: Path,
    elections: dict[str, KeySurface] | None,
    value: str | None,
    noticed: list[str],
) -> None:
    """Claim 61: q02, whose `ref_kind__head` names the undeclared `widget`,
    has a NULL key and keeps its id `o01` when `prop__head` is VARCHAR; under
    a non-VARCHAR `prop__head` its value is NULL. `ref_kind__head` still
    names `widget`. A kind outside the declared targets has no key, so each
    non-VARCHAR column rendering it NULL draws one `reference-unrenderable`
    notice of count 1 (design doc § Mechanism 1, When step 5 can still
    occur, its third case)."""
    emit_dir = build_any_kind_reference_emit(tmp_path, defect=UNDECLARED_KIND_CELL)
    config: dict[str, object] = {"title": "Test export", "mode": "base"}
    if elections is not None:
        config["keys"] = elections

    table = export_base_table(emit_dir, config, QUEUE_KIND)

    assert [table.column(name)["q02"] for name in _HEAD_COLUMNS] == [
        value,
        "widget",
        None,
    ]
    assert [n.message.split(":", 1)[0] for n in table.unrenderable] == [
        f"table '{QUEUE_KIND}' column '{name}'" for name in noticed
    ]
    assert all(" 1 reference(s) " in n.message for n in table.unrenderable)


@pytest.mark.parametrize(
    ("elections", "rendered_type", "values"),
    [
        (
            {"customer": "presentation_id"},
            "VARCHAR",
            {"q01": "C001", "q02": "o01", "q03": "C002"},
        ),
        (
            {"customer": "presentation_id", "order": "presentation_id"},
            "VARCHAR",
            {"q01": "C001", "q02": "5001", "q03": "C002"},
        ),
        (
            {"customer": "record_index", "order": "presentation_id"},
            "BIGINT",
            {"q01": 0, "q02": 5001, "q03": 1},
        ),
    ],
    ids=["varchar_varchar", "varchar_bigint", "bigint_bigint"],
)
def test_value_follows_each_rows_target_election(
    tmp_path: Path,
    elections: dict[str, KeySurface],
    rendered_type: str,
    values: dict[str, object],
) -> None:
    """Claim 62: `prop__head` follows each row's target election under the
    rendered-type rule; `head_key` is unaffected by the election."""
    types, rows = _queue_render(tmp_path, _HEAD_COLUMNS, elections=elections)

    assert types["prop__head"] == rendered_type
    assert {rid: row[0] for rid, row in rows.items() if rid != "q04"} == values
    assert {rid: row[2] for rid, row in rows.items()} == {
        "q01": 0,
        "q02": 0,
        "q03": 1,
        "q04": None,
    }


def test_every_target_record_index_drops_value_column(tmp_path: Path) -> None:
    """Claim 63: when every declared target elects `record_index`,
    `prop__head` is dropped and `ref_kind__head` and `head_key` ship."""
    types, rows = _queue_render(
        tmp_path,
        ("ref_kind__head", "head_key"),
        elections={"customer": "record_index", "order": "record_index"},
    )

    assert "prop__head" not in types
    assert rows["q02"] == ("order", 0)
    assert rows["q03"] == ("customer", 1)


def test_some_targets_record_index_digit_rendered_varchar(tmp_path: Path) -> None:
    """Claim 63: when the targets' surface types differ (`customer` elects
    `record_index`), `prop__head` ships VARCHAR with the customer
    (`record_index`) rows digit-rendered and the order row's id kept."""
    types, rows = _queue_render(
        tmp_path, ("prop__head",), elections={"customer": "record_index"}
    )

    assert types["prop__head"] == "VARCHAR"
    assert rows == {"q01": ("0",), "q02": ("o01",), "q03": ("1",), "q04": (None,)}


def test_excluded_target_still_resolves_key(tmp_path: Path) -> None:
    """Claim 63: with `customer` excluded, the customer rows' `head_key` still
    resolves to their `record_index`."""
    _, rows = _queue_render(tmp_path, _HEAD_COLUMNS, exclude=["customer"])

    assert rows["q01"] == ("k01", "customer", 0)
    assert rows["q03"] == ("k02", "customer", 1)


def _state_at_row_count(emit: Emit, horizon_ns: int | None) -> object:
    """`engine__queue`'s state-at row count at `horizon_ns` (the tape's end
    when None)."""
    props = frozenset({"head", "idle"})
    if horizon_ns is None:
        sql = build_state_at_end_sql(
            emit.sidecar,
            "trunk",
            QUEUE_KIND,
            props,
            record_identity=(),
            index_cells=False,
        )
    else:
        sql = build_state_at_sql(
            emit.sidecar,
            "trunk",
            QUEUE_KIND,
            props,
            horizon_ns,
            ordered=True,
            record_identity=(),
        )
    return emit.query(f"SELECT count(*) FROM ({sql})", ())[0][0]


@pytest.mark.parametrize(
    "defect", [None, UNDECLARED_KIND_CELL], ids=["clean", "undeclared"]
)
@pytest.mark.parametrize("horizon_ns", [None, _BEFORE_K02], ids=["end", "before_k02"])
def test_key_resolution_preserves_state_at_row_count(
    tmp_path: Path, defect: Defect | None, horizon_ns: int | None
) -> None:
    """Claim 64: the render's row count equals state-at's for the any-kind
    edges, the undeclared-kind cell included."""
    emit_dir = build_any_kind_reference_emit(tmp_path, defect=defect)
    with open_emit(emit_dir) as emit:
        sql = _render_sql(emit, {"customer": "presentation_id"}, None, horizon_ns)
        rendered = emit.query(f"SELECT count(*) FROM ({sql})", ())[0][0]
        assert rendered == _state_at_row_count(emit, horizon_ns)
