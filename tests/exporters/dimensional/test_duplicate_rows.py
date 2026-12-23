"""Dimensional export of a `duplicate_rows` bundle: one output row per bundle row
of the grain.

Every bundle is a real `corrupt` run over the spanning fixture
(`_support.spanning`, whose module docstring names every record):

- `order`: order o02 copied exactly;
- `customer`: customer k01 copied with a `typo`-mutated `segment`;
- `hold`: courier r01's `capacity__holders` row holding o02 copied;
- `dangle`: order o02 copied, then one copy's `prop__customer` dangled.

`_CONFIG` exports a customer dim, an order fact with a `via: reference` FK and
a `segment` lookup through `prop__customer` (two per-row reference-path joins,
so a fan-out squares), a courier fact with a `via: membership` FK, and a
history-point fact over `order` with the same reference FK. No `keys` block:
FKs render the `record_id` surface.
"""

from __future__ import annotations

import csv
from collections import Counter
from typing import TYPE_CHECKING

import duckdb
import pytest
import yaml
from _support.notices import discard_notice_sink
from _support.spanning import write_spanning, write_spanning_rejoin

from fabulexa_forge.config.models import CorruptConfig, ExportConfig
from fabulexa_forge.corrupters.engine import corrupt_emit
from fabulexa_forge.exporters.dimensional.engine import export_dimensional
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

_CONFIG = ExportConfig.model_validate(
    yaml.safe_load(
        """
title: Test export
mode: dimensional
dimensional:
  tables:
    - name: dim_customer
      role: dim
      scd: type1
      source: {grain: records, kind: customer}
      key: [customer_id]
      columns:
        - {name: customer_id, from: record_id}
        - {name: segment, from: prop__segment}
    - name: fact_order
      role: fact
      source: {grain: records, kind: order}
      key: [order_id]
      columns:
        - {name: order_id, from: record_id}
        - name: customer_id
          fk: {to: dim_customer, via: reference, path: [prop__customer]}
        - name: customer_segment
          lookup: {to: customer, property: segment, path: [prop__customer]}
    - name: dim_order
      role: dim
      scd: type1
      source: {grain: records, kind: order}
      key: [order_id]
      columns:
        - {name: order_id, from: record_id}
    - name: fact_courier_hold
      role: fact
      source: {grain: records, kind: courier}
      key: [courier_id]
      columns:
        - {name: courier_id, from: record_id}
        - name: order_id
          fk: {to: dim_order, via: membership, property: capacity__holders}
    - name: fact_order_state
      role: fact
      source: {grain: history_point, kind: order, property: state__fulfilment}
      key: [order_id, sim_time]
      columns:
        - {name: order_id, from: record_id}
        - {name: sim_time, from: sim_time}
        - {name: state, from: value}
        - name: customer_id
          fk: {to: dim_customer, via: reference, path: [prop__customer]}
"""
    )
)

_DUPLICATE_ORDER = """
  - kind: duplicate_rows
    name: dup_order
    target: {table: records__order, where: {record_id: o02}}
    amount: {count: 1}
"""
"""One exact extra copy of order o02's records row."""

_OPERATIONS = {
    "order": _DUPLICATE_ORDER,
    "customer": """
  - kind: duplicate_rows
    name: dup_customer_conflict
    target:
      table: records__customer
      where: {record_id: k01}
      columns: [prop__segment]
    amount: {count: 1}
    mutation: {kind: typo}
""",
    "hold": """
  - kind: duplicate_rows
    name: dup_hold
    target:
      table: membership__courier__capacity__holders
      where: {member__subject__id: o02}
    amount: {count: 1}
""",
    "dangle": _DUPLICATE_ORDER
    + """
  - kind: dangle_reference
    name: dangle_one_copy
    target:
      table: records__order
      where: {record_id: o02}
      columns: [prop__customer]
    amount: {count: 1}
""",
}
"""Bundle name -> the corrupt config's operations (see the module docstring)."""


def _corrupt(clean: Path, operations: str, bundle: Path) -> Path:
    """Corrupt `clean` with `operations` (a YAML list) into `bundle`."""
    config = CorruptConfig.model_validate(
        yaml.safe_load(f"seed: 5\noperations:{operations}")
    )
    with open_emit(clean) as emit:
        corrupt_emit(emit, config, bundle)
    return bundle


def _export(bundle: Path, out: Path) -> Path:
    """Export `_CONFIG` over `bundle` to CSV in `out` (created)."""
    out.mkdir()
    with open_emit(bundle) as emit:
        export_dimensional(
            emit, _CONFIG, out, "csv", None, discard_notice_sink, None, supplements=()
        )
    return out


def _rows(out: Path, table: str) -> list[dict[str, str]]:
    """`table`'s CSV rows in `out`."""
    with (out / f"{table}.csv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _bundle_cells(bundle: Path, sql: str) -> list[tuple[object, ...]]:
    """`sql`'s rows over `bundle`."""
    with open_emit(bundle) as emit:
        return emit.query(sql, ())


def _written(write: Callable[[Path], None], dest: Path) -> Path:
    """`dest` (created), written by `write`."""
    dest.mkdir()
    write(dest)
    return dest


@pytest.fixture(scope="module")
def exports(tmp_path_factory: pytest.TempPathFactory) -> dict[str, tuple[Path, Path]]:
    """Bundle name -> (bundle, its export): the clean spanning fixture
    (`clean`), its rejoin variant (`rejoin`) and each `_OPERATIONS` bundle."""
    root = tmp_path_factory.mktemp("duplicate_rows")
    clean = _written(lambda dest: write_spanning(dest, None), root / "clean")
    bundles = {
        "clean": clean,
        "rejoin": _written(write_spanning_rejoin, root / "rejoin"),
        **{
            name: _corrupt(clean, operations, root / name)
            for name, operations in _OPERATIONS.items()
        },
    }
    return {
        name: (bundle, _export(bundle, root / f"{name}_out"))
        for name, bundle in bundles.items()
    }


def _ids(exports: dict[str, tuple[Path, Path]], name: str, table: str) -> Counter[str]:
    """How many rows of `table` each id (its first column) has in `name`'s export."""
    return Counter(next(iter(row.values())) for row in _rows(exports[name][1], table))


def test_duplicated_order_adds_exactly_one_fact_row(
    exports: dict[str, tuple[Path, Path]],
) -> None:
    """A duplicated order o02 adds exactly one `fact_order` row, o02's second
    copy, with the clean row's FK and lookup.

    Guards against: the reference path joined on record_id alone, without
    row_ordinal (fk.reference_path_join) — each o02 copy then fans out across
    both copies' rows of the FK and the lookup joins."""
    clean = _rows(exports["clean"][1], "fact_order")
    o02 = [row for row in clean if row["order_id"] == "o02"]

    duplicated = _rows(exports["order"][1], "fact_order")

    assert len(duplicated) == len(clean) + 1
    assert [row for row in duplicated if row["order_id"] == "o02"] == o02 * 2


def test_duplicated_customer_adds_no_fact_row_and_is_a_duplicate_member(
    exports: dict[str, tuple[Path, Path]],
) -> None:
    """A duplicated customer k01 adds no `fact_order` row and is two
    `dim_customer` rows.

    Guards against: every hop-target copy read (no least-copy QUALIFY in
    reference_resolution._least_copy_sql), so an order naming k01 gains a fact
    row."""
    assert _ids(exports, "customer", "fact_order") == _ids(
        exports, "clean", "fact_order"
    )
    assert _ids(exports, "customer", "dim_customer") == Counter(k01=2, k02=1)


def test_lookup_over_a_conflicting_customer_renders_the_least_segment(
    exports: dict[str, tuple[Path, Path]],
) -> None:
    """k01's copies disagree on `segment`; every order naming k01 (o01, o03)
    looks up the least of the two.

    Guards against: the hop target read greatest first (`DESC` in
    reference_resolution._least_copy_sql)."""
    bundle, out = exports["customer"]
    segments = sorted(
        str(cell)
        for (cell,) in _bundle_cells(
            bundle,
            "SELECT prop__segment FROM records__customer WHERE record_id = 'k01'",
        )
    )
    assert len(set(segments)) == 2

    looked_up = {
        row["order_id"]: row["customer_segment"]
        for row in _rows(out, "fact_order")
        if row["customer_id"] == "k01"
    }

    assert looked_up == {"o01": segments[0], "o03": segments[0]}


def test_duplicate_then_dangle_renders_each_copys_own_fk(
    exports: dict[str, tuple[Path, Path]],
) -> None:
    """o02 copied, then one copy's `prop__customer` dangled: under the
    `record_id` surface that copy's FK is the dangling sentinel and its
    sibling's the clean k02.

    Guards against: the per-row anchor read one row per record_id (least copy,
    row_ordinal 1, in reference_resolution.build_reference_path_sql) — both
    copies then render the sentinel."""
    bundle, out = exports["dangle"]
    cells = sorted(
        str(cell)
        for (cell,) in _bundle_cells(
            bundle, "SELECT prop__customer FROM records__order WHERE record_id = 'o02'"
        )
    )
    assert "k02" in cells
    assert cells != ["k02", "k02"]

    rendered = sorted(
        row["customer_id"]
        for row in _rows(out, "fact_order")
        if row["order_id"] == "o02"
    )

    assert rendered == cells


def test_duplicated_membership_row_adds_no_via_membership_row(
    exports: dict[str, tuple[Path, Path]],
) -> None:
    """r01's holder row for o02 copied: `fact_courier_hold` keeps one row per
    membership row key.

    Guards against: the membership edge reading every row (a plain SELECT in
    reference_resolution.build_membership_edge_sql, no least-copy collapse)."""
    assert _rows(exports["hold"][1], "fact_courier_hold") == _rows(
        exports["clean"][1], "fact_courier_hold"
    )


def test_rejoin_is_one_row_per_member(exports: dict[str, tuple[Path, Path]]) -> None:
    """The clean rejoin variant: r01 holds o01 at join_index 1 and again at 2,
    so its `via: membership` FK fans out to one row per member: o01 once.

    Guards against: no collapse per (owner, member) in
    reference_resolution.build_membership_edge_sql (o01 twice)."""
    rows = _rows(exports["rejoin"][1], "fact_courier_hold")

    assert sorted((row["courier_id"], row["order_id"]) for row in rows) == [
        ("r01", "o01"),
        ("r01", "o02"),
        ("r02", ""),
    ]


def test_history_point_over_a_duplicated_anchor_adds_no_row(
    exports: dict[str, tuple[Path, Path]],
) -> None:
    """`fact_order_state` (history-point over `order`, with a reference FK)
    over the duplicated o02 equals the clean export's.

    Guards against: every anchor copy read (no least-copy QUALIFY in
    reference_resolution._least_copy_sql), so o02's copy adds rows."""
    assert _rows(exports["order"][1], "fact_order_state") == _rows(
        exports["clean"][1], "fact_order_state"
    )


_HOLDERS = "membership__courier__capacity__holders"


def test_fan_out_reads_in_join_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """r01 holds o02 at join_index 0 and o01 at 1, the rows written in
    descending join_index order: on a 4-thread emit connection (the reader's
    FABULEXA_FORGE_DUCKDB_THREADS cap) its `via: membership` fan-out renders
    o02 then o01, the membership's join order.

    Guards against: the records grain ordered by (record_id, row_ordinal)
    alone, without the edge's join_index (grains.build_records_sql) — the
    fan-out then follows whatever order the SQL join yields, here o01 first."""
    monkeypatch.setenv("FABULEXA_FORGE_DUCKDB_THREADS", "4")
    emit = _written(lambda dest: write_spanning(dest, None), tmp_path / "emit")
    with duckdb.connect(str(emit / "run.duckdb")) as conn:
        conn.execute(
            f'CREATE TABLE "_joined" AS SELECT * FROM "{_HOLDERS}"'
            ' ORDER BY "join_index" DESC'
        )
        conn.execute(f'DELETE FROM "{_HOLDERS}"')
        conn.execute(f'INSERT INTO "{_HOLDERS}" SELECT * FROM "_joined"')
        conn.execute('DROP TABLE "_joined"')

    rows = _rows(_export(emit, tmp_path / "out"), "fact_courier_hold")

    assert [row["order_id"] for row in rows if row["courier_id"] == "r01"] == [
        "o02",
        "o01",
    ]
