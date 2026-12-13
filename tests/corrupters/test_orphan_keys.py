"""Tests for the orphan keys a corrupt run records in its `forge_corruption`
entry (design doc `defects-visible-in-every-mode.md` § Orphan keys, § The
mint; sprint defects-visible-2 Phase 2): `delete_rows`' least keys over the
removed copies of an id no row still names, `dangle_reference`'s minted
sentinel and presentation key with its absence domain, the agreement of every
orphaning reference's `ref_index__` cell with the recorded `record_index`, the
chained run end to end, and the empty list of a run that orphans nothing.

Runs on the spanning fixture and its presentation variant
(`write_spanning_presentation`: `customer` a `BIGINT` `presentation_id` from
1001, `courier` a `VARCHAR` one `CR-01` / `CR-02`, unless a test passes other
key-space parameters), and its typed variant (`write_spanning_presentation_typed`:
`customer` alone a `UBIGINT` or `UUID` one, which the dangle mint cannot use).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.conformant import assert_conformant
from _support.corrupt_runs import run_corrupt, spanning_dir
from _support.spanning import (
    write_spanning_presentation,
    write_spanning_presentation_typed,
)

from fabulexa_forge.config.models import CorruptConfig
from fabulexa_forge.corrupters.engine import corrupt_emit
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.sidecar import OrphanKey

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path
    from typing import Literal

    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import TableSpec

_SEEDS = range(4)
"""The seeds the consistency guarantee runs each scenario under."""


@dataclass(frozen=True)
class _ReferenceCell:
    """One non-NULL reference cell of an emit: the (kind, record_id) it names
    and its `ref_index__` sibling's value (None when the column has none)."""

    where: str
    kind: str
    record_id: str
    ref_index: int | None


def _variant(
    dest: Path,
    keys: tuple[int, str, int, int] = (1001, "CR-", 2, 1),
) -> Path:
    """Write the presentation variant with key-space parameters `keys`
    (customer_start, courier_prefix, courier_width, courier_start) into
    `dest` (created)."""
    dest.mkdir()
    write_spanning_presentation(dest, *keys)
    return dest


def _typed_variant(dest: Path, customer_type: Literal["UBIGINT", "UUID"]) -> Path:
    """Write the typed presentation variant with `customer_type` into `dest`
    (created)."""
    dest.mkdir()
    write_spanning_presentation_typed(dest, customer_type)
    return dest


def _operation(
    kind: str,
    target: Mapping[str, object],
    amount: Mapping[str, object],
    **rest: object,
) -> dict[str, object]:
    """One operation as an author writes it in YAML."""
    return {"kind": kind, "target": target, "amount": amount, **rest}


def _corrupt(
    source: Path,
    operations: Sequence[Mapping[str, object]],
    out: Path,
    seed: int = 7,
) -> tuple[OrphanKey, ...]:
    """Run `operations` over `source` into `out`; the run's own entry's
    orphan keys, as the reader parses them."""
    run_corrupt(source, operations, out, seed)
    with open_emit(out) as emit:
        keys = emit.sidecar.forge_corruption[-1].orphan_keys
    assert keys is not None
    return keys


def _marks(emit_dir: Path) -> list[dict[str, object]]:
    """`emit_dir`'s `forge_corruption` entries, as written."""
    sidecar = json.loads((emit_dir / "base.json").read_text(encoding="utf-8"))
    marks: list[dict[str, object]] = sidecar["forge_corruption"]
    return marks


def _index_by_id(emit_dir: Path, kind: str) -> dict[str, int]:
    """`records__<kind>`'s record_id -> record_index."""
    with open_emit(emit_dir) as emit:
        rows = emit.query_arrow(
            f'SELECT record_id, record_index FROM "records__{kind}"', ()
        ).to_pylist()
    return {row["record_id"]: row["record_index"] for row in rows}


def _record_ids(emit: Emit) -> dict[str, set[str]]:
    """Every records kind's record_ids."""
    return {
        spec.record_kind: set(
            emit.query_arrow(f'SELECT record_id FROM "{spec.name}"', ())
            .column("record_id")
            .to_pylist()
        )
        for spec in emit.sidecar.tables()
        if spec.category == "records" and spec.record_kind is not None
    }


def _cells(
    emit: Emit, table: str, id_column: str, kind_sql: str, index_column: str | None
) -> list[_ReferenceCell]:
    """The non-NULL `id_column` cells of `table`, the kind each names
    (`kind_sql`) and their `index_column` value."""
    index_sql = "NULL" if index_column is None else f'"{index_column}"'
    rows = emit.query_arrow(
        f'SELECT {kind_sql} AS kind, "{id_column}" AS record_id,'
        f' {index_sql} AS ref_index FROM "{table}" WHERE "{id_column}" IS NOT NULL',
        (),
    ).to_pylist()
    return [
        _ReferenceCell(
            f"{table}.{id_column}", row["kind"], row["record_id"], row["ref_index"]
        )
        for row in rows
    ]


def _table_reference_cells(emit: Emit, spec: TableSpec) -> list[_ReferenceCell]:
    """Every reference cell of one table: a records table's fixed and any-kind
    reference columns with their `ref_index__` siblings, a membership table's
    owner `record_id` and `member__<f>__id` cells, and `history`'s
    (`kind`, `record_id`)."""
    names = {col.name for col in spec.columns}
    if spec.category == "fixed":
        if {"kind", "record_id"} <= names:
            return _cells(emit, spec.name, "record_id", '"kind"', None)
        return []
    if spec.category == "membership":
        cells = _cells(emit, spec.name, "record_id", f"'{spec.record_kind}'", None)
        for name in sorted(names):
            if name.startswith("member__") and name.endswith("__id"):
                kind_column = name.removesuffix("__id") + "__kind"
                cells += _cells(emit, spec.name, name, f'"{kind_column}"', None)
        return cells
    cells = []
    for col in spec.columns:
        if col.references is not None:
            kind_sql = f"'{col.references}'"
        elif col.references_kind_column is not None:
            kind_sql = f'"{col.references_kind_column}"'
        else:
            continue
        sibling = "ref_index__" + col.name.removeprefix("prop__")
        cells += _cells(
            emit, spec.name, col.name, kind_sql, sibling if sibling in names else None
        )
    return cells


def _orphaned_cells(emit_dir: Path, keys: Sequence[OrphanKey]) -> list[_ReferenceCell]:
    """Assert the consistency guarantee over `emit_dir` and its run's `keys`:
    every non-NULL reference naming no row of its kind is recorded, its
    `ref_index__` cell equals the recorded `record_index`, and every recorded
    id names no row. Returns the orphaned cells."""
    recorded = {(key.kind, key.record_id): key for key in keys}
    with open_emit(emit_dir) as emit:
        ids = _record_ids(emit)
        cells = [
            cell
            for spec in emit.sidecar.tables()
            for cell in _table_reference_cells(emit, spec)
        ]
    orphaned = [cell for cell in cells if cell.record_id not in ids[cell.kind]]
    for cell in orphaned:
        key = recorded.get((cell.kind, cell.record_id))
        assert key is not None, cell
        if cell.ref_index is not None:
            assert cell.ref_index == key.record_index, (cell, key)
    for key in keys:
        assert key.record_id not in ids[key.kind], key
    return orphaned


def _dangle(
    table: str, columns: list[str], amount: Mapping[str, object]
) -> dict[str, object]:
    """A dangle_reference over `table`'s `columns`."""
    return _operation("dangle_reference", {"table": table, "columns": columns}, amount)


def _delete(
    table: str, where: Mapping[str, str] | None, amount: Mapping[str, object]
) -> dict[str, object]:
    """A delete_rows over `table`'s rows matching `where` (every row when None)."""
    target = {"table": table} if where is None else {"table": table, "where": where}
    return _operation("delete_rows", target, amount)


def _duplicate_with_key(
    table: str, record_id: str, key: int | str
) -> dict[str, object]:
    """A duplicate_rows of `record_id`'s row whose copy carries `key` as its
    `presentation_id` (a sentinel mutation)."""
    return _operation(
        "duplicate_rows",
        {
            "table": table,
            "where": {"record_id": record_id},
            "columns": ["presentation_id"],
        },
        {"count": 1},
        mutation={"kind": "sentinel", "value": key},
    )


def _set_key(table: str, record_id: str, key: int | str) -> dict[str, object]:
    """A mutate_cells setting `record_id`'s `presentation_id` to `key`."""
    return _operation(
        "mutate_cells",
        {
            "table": table,
            "where": {"record_id": record_id},
            "columns": ["presentation_id"],
        },
        {"count": 1},
        mutation={"kind": "sentinel", "value": key},
    )


_ONE: dict[str, object] = {"count": 1}
_ALL: dict[str, object] = {"rate": 1.0}

_ORDER_REFERENCES = ["prop__customer", "prop__courier"]


def test_deleted_referenced_records_record_their_own_keys(tmp_path: Path) -> None:
    """Deleting order o02 (index 2, named by parcel p02), customer k02 (1002)
    and courier r02 (`CR-02`), each referenced, records each one's own
    record_index and its int / str presentation_id (order carries none)."""
    keys = _corrupt(
        _variant(tmp_path / "src"),
        [
            _delete("records__order", {"record_id": "o02"}, _ONE),
            _delete("records__customer", {"record_id": "k02"}, _ONE),
            _delete("records__courier", {"record_id": "r02"}, _ONE),
        ],
        tmp_path / "out",
    )

    assert keys == (
        OrphanKey("courier", "r02", 1, "CR-02"),
        OrphanKey("customer", "k02", 1, 1002),
        OrphanKey("order", "o02", 2, None),
    )


@pytest.mark.parametrize(
    ("customer_copy", "courier_copy", "expected"),
    [
        (
            5,
            "AA",
            (OrphanKey("courier", "r02", 1, "AA"), OrphanKey("customer", "k02", 1, 5)),
        ),
        (
            2000,
            "ZZ",
            (
                OrphanKey("courier", "r02", 1, "CR-02"),
                OrphanKey("customer", "k02", 1, 1002),
            ),
        ),
    ],
    ids=["copy-below-original", "copy-above-original"],
)
def test_least_keys_over_conflicting_copies(
    tmp_path: Path,
    customer_copy: int,
    courier_copy: str,
    expected: tuple[OrphanKey, ...],
) -> None:
    """A copy of k02 (1002) and of r02 (`CR-02`) carrying another
    presentation_id, then one delete_rows of every copy of each: the recorded
    key is the least over the removed copies, whether the copy's key lies
    below or above the original's (so whichever copy comes first, one case
    differs from it)."""
    keys = _corrupt(
        _variant(tmp_path / "src"),
        [
            _duplicate_with_key("records__customer", "k02", customer_copy),
            _duplicate_with_key("records__courier", "r02", courier_copy),
            _delete("records__customer", {"record_id": "k02"}, _ALL),
            _delete("records__courier", {"record_id": "r02"}, _ALL),
        ],
        tmp_path / "out",
    )

    assert keys == expected


def test_deleted_copy_whose_sibling_survives_records_nothing(tmp_path: Path) -> None:
    """duplicate_rows of order o01, then delete_rows of one copy: o01 still
    names a row, so the run orphans nothing."""
    keys = _corrupt(
        _variant(tmp_path / "src"),
        [
            _operation(
                "duplicate_rows",
                {"table": "records__order", "where": {"record_id": "o01"}},
                _ONE,
            ),
            _delete("records__order", {"record_id": "o01"}, _ONE),
        ],
        tmp_path / "out",
    )

    assert keys == ()


def test_copies_deleted_in_two_operations_record_one_least_entry(
    tmp_path: Path,
) -> None:
    """A copy of k02 carrying presentation_id 5 and one of r02 carrying `AA`
    are deleted first, the originals (1002, `CR-02`) by later operations: one
    entry per id, keyed by the least over both operations' removals (the
    later operation's own removal is not the least)."""
    keys = _corrupt(
        _variant(tmp_path / "src"),
        [
            _duplicate_with_key("records__customer", "k02", 5),
            _duplicate_with_key("records__courier", "r02", "AA"),
            _delete(
                "records__customer", {"record_id": "k02", "presentation_id": "5"}, _ONE
            ),
            _delete(
                "records__courier", {"record_id": "r02", "presentation_id": "AA"}, _ONE
            ),
            _delete("records__customer", {"record_id": "k02"}, _ONE),
            _delete("records__courier", {"record_id": "r02"}, _ONE),
        ],
        tmp_path / "out",
    )

    assert keys == (
        OrphanKey("courier", "r02", 1, "AA"),
        OrphanKey("customer", "k02", 1, 5),
    )


def test_dangle_records_its_mint(tmp_path: Path) -> None:
    """Two dangle operations toward customer and one toward courier on the
    variant record one entry per kind: `__dangling__0`, -1, and the presentation
    mint -1 under BIGINT, `__dangling__0` under VARCHAR."""
    keys = _corrupt(
        _variant(tmp_path / "src"),
        [
            _dangle("records__order", ["prop__customer"], _ONE),
            _dangle("records__order", ["prop__customer"], _ONE),
            _dangle("records__order", ["prop__courier"], _ONE),
        ],
        tmp_path / "out",
    )

    assert keys == (
        OrphanKey("courier", "__dangling__0", -1, "__dangling__0"),
        OrphanKey("customer", "__dangling__0", -1, -1),
    )


def test_dangle_without_presentation_id_records_no_key(tmp_path: Path) -> None:
    """On the plain spanning fixture (no presentation_id on customer) the
    dangle records no presentation key."""
    keys = _corrupt(
        spanning_dir(tmp_path / "src"),
        [_dangle("records__order", ["prop__customer"], _ONE)],
        tmp_path / "out",
    )

    assert keys == (OrphanKey("customer", "__dangling__0", -1, None),)


def test_ubigint_presentation_dangle_records_no_key(tmp_path: Path) -> None:
    """On the UBIGINT variant a dangle toward customer records no presentation
    key and n 0: no negative mint fits an unsigned column, and the mint's
    TRY_CAST gives NULL rather than a key."""
    keys = _corrupt(
        _typed_variant(tmp_path / "src", "UBIGINT"),
        [_dangle("records__order", ["prop__customer"], _ONE)],
        tmp_path / "out",
    )

    assert keys == (OrphanKey("customer", "__dangling__0", -1, None),)


def test_uuid_presentation_dangle_records_no_key_and_a_delete_its_text(
    tmp_path: Path,
) -> None:
    """On the UUID variant, deleting k02 and dangling `order.customer` records
    the dangle with no presentation key (a UUID column holds no minted key) and
    k02 with its UUID as text, the value the run's output sidecar declares
    (the corrupt output retypes a UUID `presentation_id` column VARCHAR, a
    pre-existing finding filed for control)."""
    keys = _corrupt(
        _typed_variant(tmp_path / "src", "UUID"),
        [
            _delete("records__customer", {"record_id": "k02"}, _ONE),
            _dangle("records__order", ["prop__customer"], _ONE),
        ],
        tmp_path / "out",
    )

    assert keys == (
        OrphanKey("customer", "__dangling__0", -1, None),
        OrphanKey("customer", "k02", 1, "00000000-0000-4000-8000-000000000002"),
    )


def test_couriers_holding_the_mints_move_n(tmp_path: Path) -> None:
    """Key-space parameters ("__dangling__", 1, 0) put `__dangling__0` on r01
    and `__dangling__1` on r02 (the counter is contiguous): n moves to 2 for
    the id, the index and the key."""
    keys = _corrupt(
        _variant(tmp_path / "src", (1001, "__dangling__", 1, 0)),
        [_dangle("records__order", ["prop__courier"], _ONE)],
        tmp_path / "out",
    )

    assert keys == (OrphanKey("courier", "__dangling__2", -3, "__dangling__2"),)


def test_a_held_mint_moves_n_to_one(tmp_path: Path) -> None:
    """k01's presentation_id set to -1 and r01's to `__dangling__0` earlier in
    the run (a conformant BIGINT key space cannot start below 0): n moves to 1
    for both kinds."""
    keys = _corrupt(
        _variant(tmp_path / "src"),
        [
            _set_key("records__customer", "k01", -1),
            _set_key("records__courier", "r01", "__dangling__0"),
            _dangle("records__order", _ORDER_REFERENCES, _ALL),
        ],
        tmp_path / "out",
    )

    assert keys == (
        OrphanKey("courier", "__dangling__1", -2, "__dangling__1"),
        OrphanKey("customer", "__dangling__1", -2, -2),
    )


def test_a_deleted_holder_of_the_mint_still_moves_n(tmp_path: Path) -> None:
    """The record holding the would-be mint is deleted before the dangle: its
    recorded presentation_id still moves n (k01 set to -1 then deleted: n 1;
    r01 holding `__dangling__0` deleted, r02 holding `__dangling__1`: n 2)."""
    keys = _corrupt(
        _variant(tmp_path / "src", (1001, "__dangling__", 1, 0)),
        [
            _set_key("records__customer", "k01", -1),
            _delete("records__customer", {"record_id": "k01"}, _ONE),
            _delete("records__courier", {"record_id": "r01"}, _ONE),
            _dangle("records__order", _ORDER_REFERENCES, _ALL),
        ],
        tmp_path / "out",
    )

    assert keys == (
        OrphanKey("courier", "__dangling__2", -3, "__dangling__2"),
        OrphanKey("courier", "r01", 0, "__dangling__0"),
        OrphanKey("customer", "__dangling__1", -2, -2),
        OrphanKey("customer", "k01", 0, -1),
    )


def _rename_record(emit_dir: Path, kind: str, old: str, new: str) -> None:
    """Rename `kind`'s record id `old` to `new` in every VARCHAR cell of
    `emit_dir`'s `run.duckdb` (its records row, history series and every
    reference to it, `history`'s encoded `<kind>:<id>` values included); the
    emit stays conformant (`record_id` is opaque)."""
    with duckdb.connect(str(emit_dir / "run.duckdb")) as connection:
        columns = connection.execute(
            "SELECT table_name, column_name FROM information_schema.columns"
            " WHERE data_type = 'VARCHAR'"
        ).fetchall()
        for table, column in columns:
            for before, after in ((old, new), (f"{kind}:{old}", f"{kind}:{new}")):
                connection.execute(
                    f'UPDATE "{table}" SET "{column}" = ? WHERE "{column}" = ?',
                    [after, before],
                )
    assert_conformant(emit_dir)


def test_a_deleted_source_record_named_like_the_mint_moves_n(tmp_path: Path) -> None:
    """A source customer named `__dangling__0` (k02 renamed), deleted earlier
    in the run, is absent from the working column, yet the dangle toward
    `customer` mints `__dangling__1`: minting `__dangling__0` again would give
    one id two keys (the deleted record's index 1 on its references, the mint's
    -1 on the dangled cells)."""
    source = spanning_dir(tmp_path / "src")
    _rename_record(source, "customer", "k02", "__dangling__0")
    out = tmp_path / "out"

    keys = _corrupt(
        source,
        [
            _delete("records__customer", {"record_id": "__dangling__0"}, _ONE),
            _dangle("records__order", ["prop__customer"], _ALL),
        ],
        out,
    )

    assert keys == (
        OrphanKey("customer", "__dangling__0", 1, None),
        OrphanKey("customer", "__dangling__1", -2, None),
    )
    assert _orphaned_cells(out, keys)


_SCENARIOS: dict[str, list[dict[str, object]]] = {
    "delete-then-dangle": [
        _delete("records__customer", None, {"count": 1}),
        _delete("records__courier", None, {"count": 1}),
        _dangle("records__order", _ORDER_REFERENCES, {"rate": 0.5}),
        _dangle("records__engine__decision", ["prop__subject"], _ONE),
        _dangle("membership__engine__queue__waiters", ["member__waiter__id"], _ONE),
    ],
    "copy-insert-null-mispoint": [
        _operation("duplicate_rows", {"table": "records__order"}, {"count": 2}),
        _dangle("records__order", ["prop__courier"], _ONE),
        _operation("insert_rows", {"table": "records__parcel"}, _ONE),
        _delete("records__order", None, {"count": 2}),
        _operation(
            "null_cells",
            {"table": "records__order", "columns": ["prop__customer"]},
            _ONE,
        ),
        _operation(
            "mispoint_reference",
            {"table": "records__parcel", "columns": ["prop__shipment"]},
            _ONE,
        ),
        _dangle("records__engine__queue", ["prop__courier"], _ONE),
    ],
    "mispoint-then-delete": [
        _operation(
            "mispoint_reference",
            {"table": "records__order", "columns": ["prop__customer"]},
            _ALL,
        ),
        _delete("records__customer", None, {"rate": 0.5}),
        _operation("duplicate_rows", {"table": "records__courier"}, _ONE),
        _delete("records__courier", None, _ONE),
        _operation("insert_rows", {"table": "records__customer"}, _ONE),
        _dangle("records__engine__queue", ["prop__head"], _ONE),
    ],
}
"""Runs of every orphaning operation (delete_rows; dangle_reference over fixed,
any-kind and member-id references) among the operations that copy, insert,
null or repoint references."""


@pytest.mark.parametrize("scenario", sorted(_SCENARIOS))
def test_every_orphaning_reference_agrees_with_its_recorded_key(
    tmp_path: Path, scenario: str
) -> None:
    """Under several seeds, every non-NULL reference naming no row of its kind
    is recorded, its `ref_index__` cell equals the recorded record_index, and
    every recorded id names no row; every seed orphans at least one cell, and
    the scenario's seeds together orphan at least one `ref_index__` cell."""
    source = _variant(tmp_path / "src")
    with_index = 0
    for seed in _SEEDS:
        out = tmp_path / f"out{seed}"
        keys = _corrupt(source, _SCENARIOS[scenario], out, seed)
        orphaned = _orphaned_cells(out, keys)
        assert orphaned, seed
        with_index += sum(cell.ref_index is not None for cell in orphaned)
    assert with_index > 0


def test_chained_run_end_to_end(tmp_path: Path) -> None:
    """delete_rows of parcel p03 (index 2) records it; a chained insert_rows
    over every parcel carries run 1's entry unchanged, gives no phantom the id
    p03 and mints every phantom index above 2."""
    deleted = tmp_path / "deleted"
    run_1 = _corrupt(
        spanning_dir(tmp_path / "src"),
        [_delete("records__parcel", {"record_id": "p03"}, _ONE)],
        deleted,
    )
    assert run_1 == (OrphanKey("parcel", "p03", 2, None),)

    chained = tmp_path / "chained"
    _corrupt(
        deleted,
        [_operation("insert_rows", {"table": "records__parcel"}, _ALL)],
        chained,
    )

    assert _marks(chained)[0] == _marks(deleted)[0]
    before = _index_by_id(deleted, "parcel")
    phantoms = {
        record_id: index
        for record_id, index in _index_by_id(chained, "parcel").items()
        if record_id not in before
    }
    assert len(phantoms) == len(before)
    assert "p03" not in phantoms
    assert min(phantoms.values()) > 2


def test_run_orphaning_nothing_writes_an_empty_list(tmp_path: Path) -> None:
    """A null_cells run orphans nothing: its entry carries `orphan_keys: []`."""
    out = tmp_path / "out"
    _corrupt(
        _variant(tmp_path / "src"),
        [
            _operation(
                "null_cells",
                {"table": "records__customer", "columns": ["prop__segment"]},
                _ONE,
            )
        ],
        out,
    )

    assert _marks(out)[-1]["orphan_keys"] == []


_MANIFEST_RUN: list[dict[str, object]] = [
    _delete("records__customer", {"record_id": "k02"}, _ONE),
    _delete("records__courier", {"record_id": "r02"}, _ONE),
    _duplicate_with_key("records__customer", "k01", 5),
    _delete("records__customer", {"record_id": "k01", "presentation_id": "5"}, _ONE),
    _delete("records__customer", {"record_id": "k01"}, _ONE),
    _dangle("records__order", ["prop__customer"], _ONE),
    _dangle("records__order", ["prop__courier"], _ONE),
    _dangle("membership__engine__queue__waiters", ["member__waiter__id"], _ONE),
    _operation(
        "duplicate_rows",
        {"table": "records__order", "where": {"record_id": "o01"}},
        _ONE,
    ),
    _delete("records__order", {"record_id": "o01"}, _ONE),
    _delete("membership__engine__queue__waiters", None, _ONE),
]
"""One run of every orphaning defect beside the non-orphaning ones: k02 and
r02 deleted; k01's copy (presentation_id 5) and then its original deleted in
two operations; dangles toward customer (a fixed reference), courier, and a
waiter (a customer or an order); one copy of a duplicated o01 deleted (its sibling survives); a
membership row deleted."""

_DANGLED_KINDS = {
    "prop__customer": {"customer"},
    "prop__courier": {"courier"},
    "member__waiter__id": {"customer", "order"},
}
"""The kinds each dangled column of `_MANIFEST_RUN` can reference (a waiter
is a customer or an order)."""


def _records_pair(location: Mapping[str, object]) -> tuple[str, str]:
    """A records row locator's (kind, record_id)."""
    table = location["table"]
    row = location["row"]
    assert isinstance(table, str) and isinstance(row, dict)
    return (table.removeprefix("records__"), dict(row["keys"])["record_id"])


def test_manifest_orphan_keys_equal_the_run_entry(tmp_path: Path) -> None:
    """Claim 7, defects.json version 3: every dangling_reference carries the
    run entry's key for its sentinel (of the kind its column references);
    every records deleted_row whose id is gone carries its id's entry, both
    copies of k01 the least key; the deleted o01 copy whose sibling survives,
    the membership deleted_row and every other defect carry none; every entry
    is carried, and the report's defects carry the same keys."""
    out = tmp_path / "out"
    config = CorruptConfig.model_validate({"seed": 7, "operations": _MANIFEST_RUN})
    with open_emit(_variant(tmp_path / "src")) as emit:
        report = corrupt_emit(emit, config, out)
    recorded = {
        (key["kind"], key["record_id"]): key for key in _marks(out)[-1]["orphan_keys"]
    }
    manifest = json.loads((out / "defects.json").read_text(encoding="utf-8"))
    assert manifest["defect_manifest_version"] == 3

    carried: dict[tuple[str, str], list[object]] = {}
    unkeyed: list[str] = []
    for defect in manifest["defects"]:
        key = defect.get("orphan_key")
        location = defect["location"]
        if defect["class"] == "dangling_reference":
            assert key["kind"] in _DANGLED_KINDS[location["column"]], defect
            assert key == recorded[(key["kind"], key["record_id"])]
            carried.setdefault((key["kind"], key["record_id"]), []).append(key)
        elif (
            defect["class"] == "deleted_row"
            and location["row"]["category"] == "records"
        ):
            pair = _records_pair(location)
            assert key == recorded.get(pair), defect
            if key is None:
                unkeyed.append(f"deleted_row {pair[0]}:{pair[1]}")
            else:
                carried.setdefault(pair, []).append(key)
        else:
            assert key is None, defect
            unkeyed.append(f"{defect['class']} {location['table']}")

    assert set(carried) == set(recorded)
    assert (
        carried[("customer", "k01")]
        == [
            {
                "kind": "customer",
                "record_id": "k01",
                "record_index": 0,
                "presentation_id": 5,
            }
        ]
        * 2
    )
    assert "deleted_row order:o01" in unkeyed
    assert "deleted_row membership__engine__queue__waiters" in unkeyed
    reported = sorted(
        json.dumps(defect.orphan_key.model_dump(exclude_none=True), sort_keys=True)
        for outcome in report.outcomes
        for defect in outcome.defects
        if defect.orphan_key is not None
    )
    assert reported == sorted(
        json.dumps(key, sort_keys=True) for keys in carried.values() for key in keys
    )
