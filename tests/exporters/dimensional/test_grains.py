"""Tests for dimensional exporter grain SQL builders.

Verifies each grain produces correct row counts, ordering, column values,
and virtual column behavior (lead_sim_time). Most tests compile one table over
the spanning dimensional fixture (`conftest.py`'s `spanning_dir`;
`_support/spanning.py` names its records); the typed-predicate and no-runtime tests use
this module's typed emit (`_write_typed_emit`), and the typed history values the typed
world (`_support.typed_world`).
"""

from __future__ import annotations

import csv
from decimal import Decimal
from typing import TYPE_CHECKING

import duckdb
import pyarrow as pa
import pytest
from _support.emit_rows import member_columns, membership_row, structural_row
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    write_emit,
)
from _support.spanning import constant_property
from _support.typed_world import (
    CHANGED_AT,
    GADGET_IDS,
    TRACKED_PROPERTIES,
    write_typed_emit,
)

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import (
    ColumnDecl,
    DerivedSpec,
    DimensionalConfig,
    ExportConfig,
    OrdinalSpec,
    SourceDecl,
    TableDecl,
    TimestampSpec,
    ValueMapSpec,
)
from fabulexa_forge.errors import DateParseSourceColumn
from fabulexa_forge.exporters.dimensional.engine import (
    build_query_specs,
)
from fabulexa_forge.exporters.dimensional.export import export_dimensional
from fabulexa_forge.notices import HISTORY_VALUE_UNCASTABLE
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.anchor import EffectiveAnchor

    Config = dict[str, object]


def _from_col(name: str, src: str) -> ColumnDecl:
    return ColumnDecl(name=name, **{"from": src})


def _compile(emit_dir: Path, table: TableDecl, *, anchored: bool = False) -> str:
    """Compile the one `table` over the emit; return its query SQL.

    `anchored` resolves the emit's own `runtime` anchor for the compile.
    """
    with open_emit(emit_dir) as emit:
        anchor: EffectiveAnchor | None = (
            resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            if anchored
            else None
        )
        specs = build_query_specs(
            emit,
            DimensionalConfig(tables=[table]),
            anchor,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
    assert len(specs) == 1
    return specs[0].sql


def _query(emit_dir: Path, sql: str) -> pa.Table:
    """Run a compiled query against the emit."""
    with open_emit(emit_dir) as emit:
        return emit.query_typed(sql, ()).data


def _rows(emit_dir: Path, table: TableDecl, *, anchored: bool = False) -> pa.Table:
    """Compile and run the one `table` over the emit."""
    return _query(emit_dir, _compile(emit_dir, table, anchored=anchored))


def _records_dim(
    kind: str, columns: list[ColumnDecl], where: dict[str, str | list[str]] | None
) -> TableDecl:
    """A type-1 records dim keyed on `id`."""
    return TableDecl(
        name="dim_records",
        role="dim",
        scd="type1",
        source=SourceDecl(grain="records", kind=kind, where=where),
        key=["id"],
        columns=columns,
    )


def _history_fact(
    grain: str,
    columns: list[ColumnDecl],
    value: str | list[str] | None,
) -> TableDecl:
    """A fact over `order.state__fulfilment` at a history grain."""
    return TableDecl(
        name="fact_fulfilment",
        role="fact",
        source=SourceDecl(
            grain=grain,
            kind="order",
            property="state__fulfilment",
            where=None if value is None else {"value": value},
        ),
        key=["record_id"],
        columns=columns,
    )


def _membership_fact(
    kind: str,
    prop: str,
    columns: list[ColumnDecl],
    where: dict[str, str | list[str]] | None,
) -> TableDecl:
    """A fact over `kind`'s collection `prop`, keyed `[record_id, join_index]`."""
    return TableDecl(
        name="fact_membership",
        role="fact",
        source=SourceDecl(grain="membership", kind=kind, property=prop, where=where),
        key=["record_id", "join_index"],
        columns=columns,
    )


def _holders_fact(
    columns: list[ColumnDecl], where: dict[str, str | list[str]] | None
) -> TableDecl:
    """A fact over courier `capacity__holders`."""
    return _membership_fact("courier", "capacity__holders", columns, where)


# ---------------------------------------------------------------------------
# typed emit: BIGINT / BOOLEAN predicate columns, no runtime anchor
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def typed_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The typed emit, built once per module."""
    dest = tmp_path_factory.mktemp("typed")
    _write_typed_emit(dest)
    return dest


def _write_typed_emit(dest: Path) -> None:
    """An emit with typed predicate columns and no `runtime` anchor.

    - `crew` (dimension type, `listed`; constant `score` BIGINT, `on_call`
      BOOLEAN): c01 (score 100, on call), c02 (score 200, off call).
    - `engine__timetable_version` (dimension engine kind): w01; its collection `slots`
      (field `crew` over `crew`; `elem__priority` BIGINT) holds c01 at
      priority 1 and c02 at priority 2.
    """
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="crew",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                properties=(
                    constant_property("score", "BIGINT"),
                    constant_property("on_call", "BOOLEAN"),
                ),
            ),
        ),
        engine_kinds=(
            EngineKindDecl(
                name="engine__timetable_version",
                role="dimension",
                description="A shift roster",
                columns=(),
                element_columns={
                    "slots": (
                        *member_columns("crew", ("crew",)),
                        {"name": "elem__priority", "type": "BIGINT"},
                    )
                },
            ),
        ),
        rows={
            "records__crew": [
                {
                    **structural_row("c01", 0, 5, 5, "listed", None),
                    "prop__score": 100,
                    "prop__on_call": True,
                },
                {
                    **structural_row("c02", 1, 6, 6, "listed", None),
                    "prop__score": 200,
                    "prop__on_call": False,
                },
            ],
            "records__engine__timetable_version": [
                structural_row("w01", 0, 0, 0, "engine", None)
            ],
            "membership__engine__timetable_version__slots": [
                membership_row(
                    "w01",
                    5,
                    None,
                    0,
                    {
                        "member__crew__kind": "crew",
                        "member__crew__id": "c01",
                        "elem__priority": 1,
                    },
                ),
                membership_row(
                    "w01",
                    10,
                    None,
                    1,
                    {
                        "member__crew__kind": "crew",
                        "member__crew__id": "c02",
                        "elem__priority": 2,
                    },
                ),
            ],
        },
        branches=(
            {"fork_path": "trunk", "parent": None, "slice_at": 100, "replication": ""},
        ),
    )


# ---------------------------------------------------------------------------
# records grain
# ---------------------------------------------------------------------------


def test_records_grain_all_rows(spanning_dir: Path) -> None:
    """records grain with no `where` returns all rows of the source table."""
    table = _rows(
        spanning_dir, _records_dim("customer", [_from_col("id", "record_id")], None)
    )
    assert table.column("id").to_pylist() == ["k01", "k02"]


def test_records_grain_where_selects_matching_records(spanning_dir: Path) -> None:
    """records grain with `where` on an author property selects only its rows."""
    table = _rows(
        spanning_dir,
        _records_dim(
            "courier",
            [_from_col("id", "record_id"), _from_col("name", "prop__name")],
            {"prop__name": "Ada"},
        ),
    )
    assert table.column("id").to_pylist() == ["r01"]
    assert table.column("name").to_pylist() == ["Ada"]


def test_records_grain_where_excludes_other_origins(spanning_dir: Path) -> None:
    """records grain `where` on `origin` excludes the other origin's records."""
    table = _rows(
        spanning_dir,
        _records_dim(
            "customer", [_from_col("id", "record_id")], {"origin": "arrives:signup"}
        ),
    )
    assert table.column("id").to_pylist() == ["k02"]


# ---------------------------------------------------------------------------
# history_point grain
# ---------------------------------------------------------------------------


def test_history_point_grain_rows_by_kind_and_property(spanning_dir: Path) -> None:
    """history_point returns one row per matching kind.property change."""
    table = _rows(
        spanning_dir,
        _history_fact(
            "history_point",
            [
                _from_col("record_id", "record_id"),
                _from_col("new_state", "value"),
                _from_col("changed_at", "sim_time"),
            ],
            None,
        ),
    )
    # o01: 3 changes, o02: 2, o03: 2 (its first NULL)
    assert table.num_rows == 7


def test_history_point_grain_where_value(spanning_dir: Path) -> None:
    """history_point with `where: {value}` returns only matching rows."""
    table = _rows(
        spanning_dir,
        _history_fact(
            "history_point",
            [_from_col("record_id", "record_id"), _from_col("state_val", "value")],
            "delivered",
        ),
    )
    assert table.column("record_id").to_pylist() == ["o01"]
    assert table.column("state_val").to_pylist() == ["delivered"]


# ---------------------------------------------------------------------------
# history_interval grain
# ---------------------------------------------------------------------------


def test_history_interval_grain_lead_sim_time(spanning_dir: Path) -> None:
    """history_interval grain: one row per interval, each record's last row
    has lead_sim_time=NULL."""
    table = _rows(
        spanning_dir,
        _history_fact(
            "history_interval",
            [
                _from_col("record_id", "record_id"),
                _from_col("state", "value"),
                _from_col("entered_at_raw", "sim_time"),
                _from_col("exited_at_raw", "lead_sim_time"),
            ],
            None,
        ),
    )
    assert table.num_rows == 7
    assert table.column("exited_at_raw").to_pylist() == [
        30,
        60,
        None,
        30,
        None,
        50,
        None,
    ]


def test_history_interval_lead_equals_next_sim_time(spanning_dir: Path) -> None:
    """lead_sim_time equals the next row's sim_time in the record's series."""
    table = _rows(
        spanning_dir,
        _history_fact(
            "history_interval",
            [
                _from_col("record_id", "record_id"),
                _from_col("sim_start", "sim_time"),
                _from_col("sim_end", "lead_sim_time"),
            ],
            None,
        ),
    )
    rows = list(
        zip(
            table.column("record_id").to_pylist(),
            table.column("sim_start").to_pylist(),
            table.column("sim_end").to_pylist(),
        )
    )
    for (record, _, end), (next_record, next_start, _) in zip(rows, rows[1:]):
        if record == next_record:
            assert end == next_start


# ---------------------------------------------------------------------------
# membership grain
# ---------------------------------------------------------------------------


def test_membership_grain_one_row_per_binding(spanning_dir: Path) -> None:
    """Claim 27: membership grain emits one row per binding interval, ordered
    record_id then join_index: r01's two holders joining at one instant keep
    join_index order, where `elem__claim` order would reverse them."""
    table = _rows(
        spanning_dir,
        _holders_fact(
            [
                _from_col("record_id", "record_id"),
                _from_col("join_index", "join_index"),
                _from_col("order_id", "member__subject__id"),
                _from_col("claim", "elem__claim"),
                _from_col("joined", "joined_sim_time"),
            ],
            None,
        ),
    )
    assert table.to_pylist() == [
        {
            "record_id": "r01",
            "join_index": 0,
            "order_id": "o02",
            "claim": "route:west",
            "joined": 30,
        },
        {
            "record_id": "r01",
            "join_index": 1,
            "order_id": "o01",
            "claim": "route:east",
            "joined": 30,
        },
    ]


def test_membership_grain_where_predicate(spanning_dir: Path) -> None:
    """membership grain where predicate filters by elem__ column."""
    table = _rows(
        spanning_dir,
        _holders_fact(
            [
                _from_col("record_id", "record_id"),
                _from_col("join_index", "join_index"),
                _from_col("order_id", "member__subject__id"),
            ],
            {"elem__claim": "route:east"},
        ),
    )
    assert table.column("order_id").to_pylist() == ["o01"]


def test_membership_grain_where_no_match(spanning_dir: Path) -> None:
    """membership grain where predicate yields empty table for non-matching value."""
    table = _rows(
        spanning_dir,
        _holders_fact(
            [
                _from_col("record_id", "record_id"),
                _from_col("join_index", "join_index"),
            ],
            {"elem__claim": "route:north"},
        ),
    )
    assert table.num_rows == 0


def test_membership_grain_keyed_on_join_index_exports(
    spanning_dir: Path, tmp_path: Path
) -> None:
    """Claim 28: `from: join_index` projects the contract column; a membership
    table keyed `[courier_id, join_index]` loads and exports."""
    out_path = tmp_path / "out.duckdb"
    config = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "dimensional",
            "dimensional": {
                "tables": [
                    {
                        "name": "fact_holder",
                        "role": "fact",
                        "source": {
                            "grain": "membership",
                            "kind": "courier",
                            "property": "capacity__holders",
                        },
                        "key": ["courier_id", "join_index"],
                        "columns": [
                            {"name": "courier_id", "from": "record_id"},
                            {"name": "join_index", "from": "join_index"},
                        ],
                    }
                ]
            },
        }
    )
    with open_emit(spanning_dir) as emit:
        export_dimensional(
            emit,
            config,
            out_path,
            "duckdb",
            None,
            discard_notice_sink,
            None,
            supplements=(),
        )
    with duckdb.connect(str(out_path), read_only=True) as conn:
        rows = conn.execute('SELECT * FROM "fact_holder" ORDER BY ALL').fetchall()
    assert rows == [("r01", 0), ("r01", 1)]


# ---------------------------------------------------------------------------
# Column modes via query execution
# ---------------------------------------------------------------------------


def test_from_projects_record_id_and_props(spanning_dir: Path) -> None:
    """from: projects record_id, prop__ and contract columns off the grain surface."""
    table = _rows(
        spanning_dir,
        _records_dim(
            "customer",
            [
                _from_col("id", "record_id"),
                _from_col("segment", "prop__segment"),
                _from_col("origin", "origin"),
            ],
            None,
        ),
    )
    assert table.schema.names == ["id", "segment", "origin"]
    assert table.column("segment").to_pylist() == ["retail", "business"]


def test_correlation_projects_and_renames(spanning_dir: Path) -> None:
    """correlation: projects a reference-id column with no join."""
    table = _rows(
        spanning_dir,
        TableDecl(
            name="fact_state",
            role="fact",
            source=SourceDecl(
                grain="history_point", kind="order", property="state__fulfilment"
            ),
            key=["order_id"],
            columns=[ColumnDecl(name="order_id", correlation="record_id")],
        ),
    )
    assert "order_id" in table.schema.names
    assert "record_id" not in table.schema.names


def test_derived_timestamp_with_runtime_returns_timestamp_type(
    spanning_dir: Path,
) -> None:
    """derived: timestamp with runtime anchor returns non-null typed column."""
    table = _rows(
        spanning_dir,
        _history_fact(
            "history_point",
            [
                _from_col("record_id", "record_id"),
                ColumnDecl(
                    name="changed_at",
                    derived=DerivedSpec(timestamp=TimestampSpec(source="sim_time")),
                ),
            ],
            None,
        ),
        anchored=True,
    )
    assert pa.types.is_timestamp(table.schema.field("changed_at").type)


def test_derived_timestamp_without_runtime_returns_raw_int(typed_dir: Path) -> None:
    """derived: timestamp without runtime anchor yields raw sim_time integer."""
    table = _rows(
        typed_dir,
        _records_dim(
            "crew",
            [
                _from_col("id", "record_id"),
                ColumnDecl(
                    name="created_at",
                    derived=DerivedSpec(
                        timestamp=TimestampSpec(source="created_sim_time")
                    ),
                ),
            ],
            None,
        ),
    )
    assert pa.types.is_integer(table.schema.field("created_at").type)


def test_derived_ordinal_deterministic(spanning_dir: Path) -> None:
    """derived: ordinal numbers each record's intervals from 1."""
    table = _rows(
        spanning_dir,
        _history_fact(
            "history_interval",
            [
                _from_col("record_id", "record_id"),
                _from_col("ts_raw", "sim_time"),
                ColumnDecl(
                    name="seq",
                    derived=DerivedSpec(
                        ordinal=OrdinalSpec(partition_by="record_id", order_by="ts_raw")
                    ),
                ),
            ],
            None,
        ),
    )
    assert table.column("seq").to_pylist() == [1, 2, 3, 1, 2, 1, 2]


def test_derived_value_map_known_and_unknown(spanning_dir: Path) -> None:
    """value_map maps known values and sends unmapped to NULL."""
    table = _rows(
        spanning_dir,
        _history_fact(
            "history_point",
            [
                _from_col("record_id", "record_id"),
                ColumnDecl(
                    name="state_code",
                    derived=DerivedSpec(
                        value_map=ValueMapSpec(
                            **{"from": "value", "map": {"placed": 1, "delivered": 3}}
                        )
                    ),
                ),
            ],
            None,
        ),
    )
    codes = table.column("state_code").to_pylist()
    assert 1 in codes
    assert 3 in codes
    assert None in codes  # dispatched is unmapped


def test_null_col_produces_typed_null_column(spanning_dir: Path) -> None:
    """null: true produces a VARCHAR-typed all-NULL column."""
    table = _rows(
        spanning_dir,
        _records_dim(
            "customer",
            [_from_col("id", "record_id"), ColumnDecl(name="missing_field", null=True)],
            None,
        ),
    )
    field_type = table.schema.field("missing_field").type
    assert pa.types.is_large_string(field_type) or pa.types.is_string(field_type)
    assert table.column("missing_field").to_pylist() == [None, None]


# ---------------------------------------------------------------------------
# Determinism and ordering
# ---------------------------------------------------------------------------


def test_build_query_specs_deterministic_sql(spanning_dir: Path) -> None:
    """build_query_specs returns identical SQL on two calls with the same config."""
    table = _records_dim("customer", [_from_col("id", "record_id")], None)
    assert _compile(spanning_dir, table) == _compile(spanning_dir, table)


def test_query_spec_order_by_record_id_then_join_index(spanning_dir: Path) -> None:
    """Claim 27: a membership grain's QuerySpec orders by record_id, then
    join_index; the remaining columns follow in sidecar order only as tie
    breakers, so no `elem__` column reorders distinct join_index rows."""
    sql = _compile(
        spanning_dir,
        _holders_fact(
            [
                _from_col("record_id", "record_id"),
                _from_col("join_index", "join_index"),
                _from_col("claim", "elem__claim"),
            ],
            None,
        ),
    )
    order_clause = sql[sql.rfind("ORDER BY") :]
    tie_breakers = (
        "fork_path",
        "joined_sim_time",
        "left_sim_time",
        "member__subject__kind",
        "member__subject__id",
        "elem__claim",
    )
    assert order_clause == 'ORDER BY "_grain"."record_id", "_grain"."join_index"' + (
        "".join(f', "_grain"."{name}" ASC NULLS FIRST' for name in tie_breakers)
    )


def test_history_interval_multi_interval_order_by_record_id_then_version_start(
    spanning_dir: Path,
) -> None:
    """history_interval multi-interval records order by (record_id, version_start).

    Several records each with multiple intervals: the combined result must be
    sorted (record_id, version_start) — version_start is the tightened key
    (exposed as sim_time on the _grain surface).
    """
    table = _rows(
        spanning_dir,
        _history_fact(
            "history_interval",
            [
                _from_col("record_id", "record_id"),
                _from_col("version_start", "sim_time"),
            ],
            None,
        ),
    )
    pairs = list(
        zip(
            table.column("record_id").to_pylist(),
            table.column("version_start").to_pylist(),
        )
    )
    assert pairs == sorted(pairs), "rows must be ordered (record_id, version_start)"


# ---------------------------------------------------------------------------
# Typed predicates
# ---------------------------------------------------------------------------


def test_records_where_bigint_column_selects_correctly(typed_dir: Path) -> None:
    """records grain `where` on a BIGINT column uses typed CAST literal and selects correctly."""
    sql = _compile(
        typed_dir,
        _records_dim("crew", [_from_col("id", "record_id")], {"prop__score": "100"}),
    )
    assert "CAST('100' AS BIGINT)" in sql
    assert _query(typed_dir, sql).column("id").to_pylist() == ["c01"]


def test_records_where_boolean_column_selects_correctly(typed_dir: Path) -> None:
    """records grain `where` on a BOOLEAN column uses typed CAST literal and selects correctly."""
    sql = _compile(
        typed_dir,
        _records_dim("crew", [_from_col("id", "record_id")], {"prop__on_call": "true"}),
    )
    assert "CAST('true' AS BOOLEAN)" in sql
    assert _query(typed_dir, sql).column("id").to_pylist() == ["c01"]


def test_membership_where_bigint_column_selects_correctly(typed_dir: Path) -> None:
    """membership grain where on a BIGINT elem__ column uses typed CAST literal."""
    sql = _compile(
        typed_dir,
        _membership_fact(
            "engine__timetable_version",
            "slots",
            [
                _from_col("record_id", "record_id"),
                _from_col("join_index", "join_index"),
                _from_col("crew_id", "member__crew__id"),
            ],
            {"elem__priority": "1"},
        ),
    )
    assert "CAST('1' AS BIGINT)" in sql
    assert _query(typed_dir, sql).column("crew_id").to_pylist() == ["c01"]


def test_varchar_where_predicate_stays_quoted(spanning_dir: Path) -> None:
    """VARCHAR `where` predicate is single-quoted (byte-stable, no CAST)."""
    sql = _compile(
        spanning_dir,
        _records_dim(
            "customer", [_from_col("id", "record_id")], {"prop__segment": "retail"}
        ),
    )
    assert "CAST('retail'" not in sql
    assert "'retail'" in sql
    assert _query(spanning_dir, sql).column("id").to_pylist() == ["k01"]


# ---------------------------------------------------------------------------
# List-valued predicates
# ---------------------------------------------------------------------------


def test_records_grain_where_list_selects_every_listed_value(
    spanning_dir: Path,
) -> None:
    """records grain with a list `where` renders IN and selects every listed value."""
    sql = _compile(
        spanning_dir,
        _records_dim(
            "customer",
            [_from_col("id", "record_id"), _from_col("segment", "prop__segment")],
            {"prop__segment": ["retail", "business"]},
        ),
    )
    assert "IN (" in sql
    table = _query(spanning_dir, sql)
    assert set(table.column("segment").to_pylist()) == {"retail", "business"}


def test_membership_grain_where_list_predicate(spanning_dir: Path) -> None:
    """membership grain with a list where predicate selects every listed elem__ value."""
    sql = _compile(
        spanning_dir,
        _holders_fact(
            [
                _from_col("record_id", "record_id"),
                _from_col("join_index", "join_index"),
                _from_col("claim", "elem__claim"),
            ],
            {"elem__claim": ["route:west", "route:east"]},
        ),
    )
    assert "IN (" in sql
    table = _query(spanning_dir, sql)
    assert set(table.column("claim").to_pylist()) == {"route:west", "route:east"}


def test_history_point_grain_where_value_list(spanning_dir: Path) -> None:
    """history_point grain with a list `where: {value}` selects every listed value."""
    sql = _compile(
        spanning_dir,
        _history_fact(
            "history_point",
            [_from_col("record_id", "record_id"), _from_col("state_val", "value")],
            ["placed", "delivered"],
        ),
    )
    assert "IN (" in sql
    table = _query(spanning_dir, sql)
    # placed: o01, o02, o03; delivered: o01
    assert table.num_rows == 4
    assert set(table.column("state_val").to_pylist()) == {"placed", "delivered"}


# ---------------------------------------------------------------------------
# A history fact's value has its property's type (the typed world)
# ---------------------------------------------------------------------------


def _gadget_fact(
    name: str, grain: str, prop: str, value_columns: list[Config], **source: object
) -> Config:
    """A fact over the typed world's gadget `prop` at a history grain, keyed
    `[id, at]`, carrying `value_columns` after its id and instant."""
    return {
        "name": name,
        "role": "fact",
        "source": {"grain": grain, "kind": "gadget", "property": prop, **source},
        "key": ["id", "at"],
        "columns": [
            {"name": "id", "from": "record_id"},
            {"name": "at", "from": "sim_time"},
            *value_columns,
        ],
    }


def _carry(prop: str) -> list[Config]:
    """The one column carrying `value`, named for the property."""
    return [{"name": prop, "from": "value"}]


def _export_typed(
    emit_dir: Path, tables: list[Config], out: Path, fmt: str
) -> RecordingNoticeSink:
    """Export `tables` from the typed world in `fmt`; return the notices."""
    config = ExportConfig.model_validate(
        {
            "title": "Typed facts",
            "mode": "dimensional",
            "dimensional": {"tables": tables},
        }
    )
    sink = RecordingNoticeSink()
    with open_emit(emit_dir) as emit:
        export_dimensional(emit, config, out, fmt, None, sink, None, supplements=())
    return sink


def _duckdb_rows(out: Path, table: str) -> tuple[str, list[tuple[object, ...]]]:
    """A delivered DuckDB table's last column's type, and its rows in order."""
    with duckdb.connect(str(out), read_only=True) as conn:
        columns = conn.execute(f'DESCRIBE "{table}"').fetchall()
        rows = conn.execute(f'SELECT * FROM "{table}"').fetchall()
    return str(columns[-1][1]), rows


def _series(prop: str) -> list[tuple[str, int, str]]:
    """Every gadget's (id, instant, text) of `prop`, creation then change."""
    spec = TRACKED_PROPERTIES[prop]
    return [
        (gadget, at, text)
        for gadget, created, changed in zip(
            GADGET_IDS, spec.created, spec.changed, strict=True
        )
        for at, text in ((0, created), (CHANGED_AT, changed))
    ]


@pytest.fixture(scope="module")
def typed_world(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The conformant typed world (`_support.typed_world`)."""
    dest = tmp_path_factory.mktemp("typed_world")
    return write_typed_emit(dest, presentation_id_type=None, history_texts={})


def test_history_interval_value_over_a_double_is_a_double(
    typed_world: Path, tmp_path: Path
) -> None:
    """`value` is DOUBLE, and `derived: decimal` over it passes the gate that
    refused the text (`DecimalSourceIsDouble`)."""
    fact = _gadget_fact(
        "fact_price",
        "history_interval",
        "price",
        [
            *_carry("price"),
            {
                "name": "price_2dp",
                "derived": {"decimal": {"from": "value", "as": [6, 2]}},
            },
        ],
    )
    out = tmp_path / "out.duckdb"
    _export_typed(typed_world, [fact], out, "duckdb")

    with duckdb.connect(str(out), read_only=True) as conn:
        types = {
            row[0]: row[1] for row in conn.execute('DESCRIBE "fact_price"').fetchall()
        }
        rows = conn.execute(
            'SELECT id, "at", price, price_2dp FROM "fact_price"'
        ).fetchall()
    assert types["price"] == "DOUBLE"
    assert types["price_2dp"] == "DECIMAL(6,2)"
    assert rows == [
        (gadget, at, float(text), Decimal(text).quantize(Decimal("0.01")))
        for gadget, at, text in _series("price")
    ]


def test_history_point_value_over_a_bigint_is_a_bigint(
    typed_world: Path, tmp_path: Path
) -> None:
    """`value` is BIGINT, each the integer its text reads."""
    out = tmp_path / "out.duckdb"
    _export_typed(
        typed_world,
        [_gadget_fact("fact_qty", "history_point", "qty", _carry("qty"))],
        out,
        "duckdb",
    )

    column_type, rows = _duckdb_rows(out, "fact_qty")
    assert column_type == "BIGINT"
    assert rows == [(gadget, at, int(text)) for gadget, at, text in _series("qty")]


@pytest.mark.parametrize("grain", ["history_point", "history_interval"])
def test_value_over_a_varchar_is_the_text(
    typed_world: Path, tmp_path: Path, grain: str
) -> None:
    """A VARCHAR property's `value` is its `history` text, byte for byte."""
    out = tmp_path / "out.duckdb"
    _export_typed(
        typed_world,
        [_gadget_fact("fact_sale", grain, "state__sale", _carry("sale"))],
        out,
        "duckdb",
    )

    column_type, rows = _duckdb_rows(out, "fact_sale")
    with duckdb.connect(str(typed_world / "run.duckdb"), read_only=True) as conn:
        texts = conn.execute(
            "SELECT record_id, sim_time, value FROM history"
            " WHERE property = 'state__sale' ORDER BY record_id, sim_time"
        ).fetchall()
    assert column_type == "VARCHAR"
    assert rows == texts


@pytest.mark.nonconformant_emit(
    checks=frozenset({"C6"}),
    reason="g0's two qty texts are no BIGINT: the unreadable value is the subject",
)
def test_an_unreadable_text_is_null_and_counted(tmp_path: Path) -> None:
    """Two texts no BIGINT can hold are NULL and counted once for the column;
    they are still two intervals, since versions come from the text."""
    (tmp_path / "emit").mkdir()
    emit_dir = write_typed_emit(
        tmp_path / "emit",
        presentation_id_type=None,
        history_texts={("g0", "qty", 0): "five", ("g0", "qty", CHANGED_AT): "fifteen"},
    )
    out = tmp_path / "out.duckdb"
    notices = _export_typed(
        emit_dir,
        [_gadget_fact("fact_qty", "history_interval", "qty", _carry("qty"))],
        out,
        "duckdb",
    )

    _, rows = _duckdb_rows(out, "fact_qty")
    assert rows[:2] == [("g0", 0, None), ("g0", CHANGED_AT, None)]
    assert rows[2:] == [
        (gadget, at, int(text)) for gadget, at, text in _series("qty") if gadget != "g0"
    ]
    uncastable = [n for n in notices.notices if n.code == HISTORY_VALUE_UNCASTABLE]
    assert [n.message.split(":")[0] for n in uncastable] == [
        "table 'fact_qty' column 'qty'"
    ]
    assert "2 reconstructed value(s) of gadget.qty are not a BIGINT" in (
        uncastable[0].message
    )


@pytest.mark.parametrize("grain", ["history_point", "history_interval"])
def test_where_value_selects_the_same_rows(
    typed_world: Path, tmp_path: Path, grain: str
) -> None:
    """`where: {value: […]}` keeps the rows whose typed value it lists."""
    out = tmp_path / "out.duckdb"
    _export_typed(
        typed_world,
        [
            _gadget_fact(
                "fact_qty", grain, "qty", _carry("qty"), where={"value": ["5", "16"]}
            )
        ],
        out,
        "duckdb",
    )

    _, rows = _duckdb_rows(out, "fact_qty")
    assert rows == [("g0", 0, 5), ("g1", CHANGED_AT, 16)]


def test_csv_of_a_clean_history_fact_is_its_text(
    typed_world: Path, tmp_path: Path
) -> None:
    """A BIGINT's and a DOUBLE's CSV cell is the producer's `history` text,
    byte for byte; a BOOLEAN's is the form its records cell takes."""
    out = tmp_path / "csv"
    out.mkdir()
    tables: list[Config] = [
        _gadget_fact(f"fact_{prop}", "history_point", prop, _carry(prop))
        for prop in ("qty", "price", "ok")
    ]
    tables.append(
        {
            "name": "dim_gadget",
            "role": "dim",
            "scd": "type1",
            "source": {"grain": "records", "kind": "gadget"},
            "key": ["id"],
            "columns": [
                {"name": "id", "from": "record_id"},
                {"name": "ok", "from": "prop__ok"},
            ],
        }
    )
    _export_typed(typed_world, tables, out, "csv")

    def cells(table: str, column: str) -> list[str]:
        with (out / f"{table}.csv").open(newline="") as handle:
            return [row[column] for row in csv.DictReader(handle)]

    for prop in ("qty", "price"):
        assert cells(f"fact_{prop}", prop) == [text for _, _, text in _series(prop)]
    ok_cells = dict(
        zip(cells("dim_gadget", "id"), cells("dim_gadget", "ok"), strict=True)
    )
    changed = cells("fact_ok", "ok")[1::2]
    assert changed == [ok_cells[gadget] for gadget in GADGET_IDS]
    assert cells("fact_ok", "ok") == [text.capitalize() for _, _, text in _series("ok")]


def test_value_map_keys_over_a_typed_value_are_typed(
    typed_world: Path, tmp_path: Path
) -> None:
    """A `value_map`'s keys over a BIGINT `value` are BIGINT literals, so the
    key `"05"` maps the value 5."""
    mapped = {
        "name": "band",
        "derived": {"value_map": {"from": "value", "map": {"05": 1, "15": 2}}},
    }
    out = tmp_path / "out.duckdb"
    _export_typed(
        typed_world,
        [_gadget_fact("fact_qty", "history_point", "qty", [mapped])],
        out,
        "duckdb",
    )

    _, rows = _duckdb_rows(out, "fact_qty")
    assert [row for row in rows if row[2] is not None] == [
        ("g0", 0, 1),
        ("g0", CHANGED_AT, 2),
    ]


def test_date_parse_over_a_typed_value_is_refused(
    typed_world: Path, tmp_path: Path
) -> None:
    """`date_parse` reads a VARCHAR source; a BIGINT property's `value` is
    none, so the config is refused at load."""
    parsed = {
        "name": "on",
        "derived": {"date_parse": {"from": "value", "format": "%Y%m%d"}},
    }
    with pytest.raises(DateParseSourceColumn, match="got BIGINT"):
        _export_typed(
            typed_world,
            [_gadget_fact("fact_qty", "history_point", "qty", [parsed])],
            tmp_path / "out.duckdb",
            "duckdb",
        )
