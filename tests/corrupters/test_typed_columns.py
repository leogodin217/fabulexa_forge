"""A corrupted bundle keeps the types its source declares.

Over the typed world and its pairings (`_support.typed_world`: UUID and HUGEINT
records, `presentation_id` and element columns beside plain ones), through
`fabulexa-forge corrupt`:

- Every operation kind leaves every column's type, in `base.json` and in
  `run.duckdb`, and every value it does not declare to change.
- Order and equality over a HUGEINT column are numeric: the written row order,
  `resample`'s donor pool, a `where`, a `correlated` placement, a membership
  timeline's elements.
- A sentinel is written as the column's type, or refused by name; a date or time
  value Python cannot hold is written and drawn exactly.
- A retype into HUGEINT is written as HUGEINT, one of a UUID into VARCHAR as
  plain text.
- A corrupted `history` value its column's type cannot read is NULL in a type-2
  table and itself in a stream.

Over a bundle without such types no statement carries a column as text.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.corrupt_runs import (
    copy_record,
    dangle_order_reference,
    delete_record,
    drop_history_row,
    duplicate_record,
    hand_edited,
    insert_phantom,
    mispoint_order_reference,
    mutate_cell,
    null_cell,
    run_corrupt,
    spanning_dir,
)
from _support.typed_places import (
    DAMAGE,
    STREAM,
    TYPE2,
    Place,
)
from _support.typed_world import (
    CHANGED_AT,
    GADGET_BATCH,
    GADGET_IDS,
    PAIRS_TABLE,
    TRACKED_PROPERTIES,
    typed_uuid,
    write_typed_emit,
    write_typed_pairs_emit,
)

from fabulexa_forge.cli import main
from fabulexa_forge.corrupters.operations import CORRUPTER_REGISTRY
from fabulexa_forge.corrupters.operations._acts import written_cell_acts
from fabulexa_forge.corrupters.operations._mutations import resample_donor_pool
from fabulexa_forge.corrupters.operations._units import resolve_pooled_populations
from fabulexa_forge.corrupters.state import CorruptState, WorkingTable
from fabulexa_forge.errors import CorruptValidationError
from fabulexa_forge.reader import open_emit

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

    from _support.typed_places import Values

    Operation = Mapping[str, object]
    Types = dict[tuple[str, str], str]
    """(table, column) -> DuckDB type."""

GADGET = "records__gadget"
OWNER = "records__owner"


@dataclass(frozen=True)
class Bundle:
    """What one emit directory holds."""

    declared: Types
    """The types `base.json` states."""
    physical: Types
    """The types DuckDB describes."""
    rows: dict[str, list[dict[str, str | None]]]
    """Each table's rows in stored order, every value as DuckDB text."""

    def column(self, table: str, column: str) -> dict[str | None, str | None]:
        """One column's values by `record_id`, a table holding one row each."""
        return {row["record_id"]: row[column] for row in self.rows[table]}


def read_bundle(emit_dir: Path) -> Bundle:
    """Read a whole bundle straight from its two files, so no reader
    conversion stands between a stored type and an assertion."""
    sidecar = json.loads((emit_dir / "base.json").read_text(encoding="utf-8"))
    declared: Types = {}
    physical: Types = {}
    rows: dict[str, list[dict[str, str | None]]] = {}
    with duckdb.connect(str(emit_dir / "run.duckdb"), read_only=True) as conn:
        for table in sidecar["tables"]:
            name = table["name"]
            declared.update({(name, c["name"]): c["type"] for c in table["columns"]})
            described = conn.execute(f'DESCRIBE "{name}"').fetchall()
            physical.update({(name, row[0]): row[1] for row in described})
            columns = [row[0] for row in described]
            cells = ", ".join(f'CAST("{column}" AS VARCHAR)' for column in columns)
            stored = conn.execute(f'SELECT {cells} FROM "{name}" ORDER BY rowid')
            rows[name] = [
                dict(zip(columns, row, strict=True)) for row in stored.fetchall()
            ]
    return Bundle(declared, physical, rows)


def corrupted(
    source: Path,
    operations: Sequence[Operation],
    out: Path,
    seed: int,
    capsys: pytest.CaptureFixture[str],
) -> Bundle:
    """`corrupt` `source` with `operations` into `out`, exiting 0: the run
    passed its self-check."""
    config = out.with_suffix(".yaml")
    config.write_text(json.dumps({"seed": seed, "operations": operations}))
    code = main(["corrupt", str(source), "--config", str(config), "--out", str(out)])
    assert code == 0, capsys.readouterr().err
    return read_bundle(out)


def defects_of(out: Path) -> list[dict[str, object]]:
    """The defects `defects.json` records, at least one."""
    manifest = json.loads((out / "defects.json").read_text(encoding="utf-8"))
    defects: list[dict[str, object]] = manifest["defects"]
    assert defects
    return defects


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The conformant typed world with its pairings."""
    return write_typed_pairs_emit(tmp_path_factory.mktemp("typed"))


@pytest.fixture(scope="module")
def source(world: Path) -> Bundle:
    """What `world` holds."""
    return read_bundle(world)


# ---------------------------------------------------------------------------
# Every operation kind
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class OperationCase:
    """One operation and everything it changes."""

    operation: Operation
    table: str
    """The one table whose rows differ."""
    defects: int
    lost: int
    """The source rows the output no longer holds as they were."""
    gained: int
    """The output rows the source does not hold, copies counted."""
    touched: frozenset[str] = field(default_factory=frozenset)
    """The columns in which a changed or added row may differ from a source
    row."""
    renamed: Mapping[str, str] = field(default_factory=dict)
    """Source column -> output column."""


def operation(
    kind: str, target: Mapping[str, object], count: int, **rest: object
) -> Operation:
    """One operation as an author writes it, over `count` units."""
    return {"kind": kind, "target": target, "amount": {"count": count}, **rest}


_OWNER_CELLS = frozenset({"prop__owner", "ref_index__owner"})
_BIG_SERIES = {"table": "history", "where": {"property": "big"}}

OPERATION_CASES: dict[str, OperationCase] = {
    "null_cells": OperationCase(
        operation("null_cells", {"table": GADGET, "columns": ["prop__tag"]}, 2),
        GADGET,
        defects=2,
        lost=2,
        gained=2,
        touched=frozenset({"prop__tag"}),
    ),
    "null_cells-element": OperationCase(
        operation("null_cells", {"table": PAIRS_TABLE, "columns": ["elem__*"]}, 10),
        PAIRS_TABLE,
        defects=10,
        lost=5,
        gained=5,
        touched=frozenset({"elem__token", "elem__stake"}),
    ),
    "mutate_cells": OperationCase(
        operation(
            "mutate_cells",
            {"table": GADGET, "columns": ["prop__big"]},
            1,
            mutation={"kind": "sentinel", "value": 77},
        ),
        GADGET,
        defects=1,
        lost=1,
        gained=1,
        touched=frozenset({"prop__big"}),
    ),
    "duplicate_rows": OperationCase(
        operation("duplicate_rows", {"table": GADGET}, 2),
        GADGET,
        defects=2,
        lost=0,
        gained=2,
    ),
    "duplicate_rows-mutated": OperationCase(
        operation(
            "duplicate_rows",
            {"table": GADGET, "columns": ["prop__tag"]},
            2,
            mutation={"kind": "sentinel", "value": typed_uuid(999)},
        ),
        GADGET,
        defects=2,
        lost=0,
        gained=2,
        touched=frozenset({"prop__tag"}),
    ),
    "dangle_reference": OperationCase(
        operation("dangle_reference", {"table": GADGET, "columns": ["prop__owner"]}, 1),
        GADGET,
        defects=1,
        lost=1,
        gained=1,
        touched=_OWNER_CELLS,
    ),
    "dangle_reference-member": OperationCase(
        operation(
            "dangle_reference",
            {"table": PAIRS_TABLE, "columns": ["member__partner__id"]},
            1,
        ),
        PAIRS_TABLE,
        defects=1,
        lost=1,
        gained=1,
        touched=frozenset({"member__partner__id"}),
    ),
    "mispoint_reference": OperationCase(
        operation(
            "mispoint_reference", {"table": GADGET, "columns": ["prop__owner"]}, 1
        ),
        GADGET,
        defects=1,
        lost=1,
        gained=1,
        touched=_OWNER_CELLS,
    ),
    "mistype_reference": OperationCase(
        operation(
            "mistype_reference",
            {"table": GADGET, "columns": ["prop__owner"]},
            1,
            mutation={"kind": "typo"},
        ),
        GADGET,
        defects=1,
        lost=1,
        gained=1,
        touched=_OWNER_CELLS,
    ),
    "mistype_reference-member": OperationCase(
        operation(
            "mistype_reference",
            {"table": PAIRS_TABLE, "columns": ["member__partner__id"]},
            1,
            mutation={"kind": "typo"},
        ),
        PAIRS_TABLE,
        defects=1,
        lost=1,
        gained=1,
        touched=frozenset({"member__partner__id"}),
    ),
    "insert_rows": OperationCase(
        operation(
            "insert_rows", {"table": GADGET, "columns": ["prop__tag", "prop__big"]}, 2
        ),
        GADGET,
        defects=2,
        lost=0,
        gained=2,
        touched=frozenset({"record_id", "record_index", "prop__tag", "prop__big"}),
    ),
    "delete_rows": OperationCase(
        operation("delete_rows", {"table": OWNER}, 1),
        OWNER,
        defects=1,
        lost=1,
        gained=0,
    ),
    "distort_intervals-overlap": OperationCase(
        operation("distort_intervals", {"table": PAIRS_TABLE}, 9, mode="overlap"),
        PAIRS_TABLE,
        defects=1,
        lost=1,
        gained=1,
        touched=frozenset({"left_sim_time"}),
    ),
    "distort_intervals-gap": OperationCase(
        operation("distort_intervals", {"category": "membership"}, 2, mode="gap"),
        PAIRS_TABLE,
        defects=2,
        lost=2,
        gained=2,
        touched=frozenset({"left_sim_time"}),
    ),
    "distort_intervals-inverted": OperationCase(
        operation(
            "distort_intervals", {"table": PAIRS_TABLE}, 2, mode="left_before_join"
        ),
        PAIRS_TABLE,
        defects=2,
        lost=2,
        gained=2,
        touched=frozenset({"joined_sim_time", "left_sim_time"}),
    ),
    "schema_drift": OperationCase(
        {
            "kind": "schema_drift",
            "target": {"table": GADGET},
            "rename_to": {"prop__tag": "prop__label"},
        },
        GADGET,
        defects=1,
        lost=0,
        gained=0,
        renamed={"prop__tag": "prop__label"},
    ),
    "freeze_series": OperationCase(
        operation("freeze_series", _BIG_SERIES, 2, cut="after_first"),
        "history",
        defects=2,
        lost=2,
        gained=0,
    ),
    "drop_events": OperationCase(
        operation("drop_events", {"table": "history"}, 3),
        "history",
        defects=3,
        lost=3,
        gained=0,
    ),
    "shift_sim_time": OperationCase(
        operation(
            "shift_sim_time",
            _BIG_SERIES,
            2,
            shift={
                "kind": "offset",
                "distribution": {"shape": "uniform", "low": 5, "high": 9},
            },
        ),
        "history",
        defects=2,
        lost=2,
        gained=2,
        touched=frozenset({"sim_time"}),
    ),
}
"""Case id -> an operation that changes the typed world. The overlap case asks
for more units than the one the pairings hold: typed elements decide it."""


def test_every_operation_kind_has_a_case() -> None:
    kinds = {str(case.operation["kind"]) for case in OPERATION_CASES.values()}
    assert kinds == CORRUPTER_REGISTRY.keys()


def row_counts(
    rows: Sequence[Mapping[str, str | None]],
    renamed: Mapping[str, str],
    left_out: frozenset[str],
) -> Counter[tuple[tuple[str, str | None], ...]]:
    """`rows` as a multiset under their output column names, without the
    columns of `left_out`."""
    return Counter(
        tuple(
            (renamed.get(column, column), value)
            for column, value in row.items()
            if column not in left_out
        )
        for row in rows
    )


@pytest.mark.parametrize("case", OPERATION_CASES.values(), ids=OPERATION_CASES.keys())
def test_operation_keeps_every_type_and_untouched_value(
    world: Path,
    source: Bundle,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    case: OperationCase,
) -> None:
    """The run exits 0 past its self-check; every column has the source's
    declared and physical type; the rows differ from the source's by exactly
    the case's, in the case's columns alone."""
    out = tmp_path / "out"

    result = corrupted(world, [case.operation], out, 11, capsys)

    assert len(defects_of(out)) == case.defects
    for types, wanted in (
        (result.declared, source.declared),
        (result.physical, source.physical),
    ):
        assert types == {
            (table, case.renamed.get(column, column)): sql_type
            for (table, column), sql_type in wanted.items()
        }
    for table, rows in source.rows.items():
        if table != case.table:
            assert row_counts(result.rows[table], {}, frozenset()) == row_counts(
                rows, {}, frozenset()
            )
    was, now = source.rows[case.table], result.rows[case.table]
    before = row_counts(was, case.renamed, frozenset())
    after = row_counts(now, {}, frozenset())
    assert ((before - after).total(), (after - before).total()) == (
        case.lost,
        case.gained,
    )
    kept_before = row_counts(was, case.renamed, case.touched)
    kept_after = row_counts(now, {}, case.touched)
    assert kept_after.keys() <= kept_before.keys()
    if case.gained >= case.lost:
        assert kept_before <= kept_after


def test_resample_writes_another_value_of_the_column(
    world: Path, source: Bundle, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`resample` over both lost types draws from the column's own values."""
    resample = operation(
        "mutate_cells",
        {"table": GADGET, "columns": ["prop__tag", "prop__big"]},
        8,
        mutation={"kind": "resample"},
    )
    out = tmp_path / "out"

    result = corrupted(world, [resample], out, 11, capsys)

    changed = 0
    for column in ("prop__tag", "prop__big"):
        before, after = source.column(GADGET, column), result.column(GADGET, column)
        assert set(after.values()) <= set(before.values())
        changed += sum(after[gadget] != before[gadget] for gadget in GADGET_IDS)
    assert changed == len(defects_of(out))


def test_nulled_uuid_cell_is_declared(
    world: Path, source: Bundle, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`null_cells` on the tracked UUID column nulls the one cell, and the one
    defect names it."""
    out = tmp_path / "out"

    result = corrupted(world, [null_cell(GADGET, "g1", "prop__tag")], out, 11, capsys)

    tags = source.column(GADGET, "prop__tag")
    assert result.column(GADGET, "prop__tag") == {**tags, "g1": None}
    (defect,) = defects_of(out)
    assert defect["class"] == "missing_value"
    assert "prop__tag" in json.dumps(defect["location"])


# ---------------------------------------------------------------------------
# Numeric order and equality over HUGEINT
# ---------------------------------------------------------------------------

_SMALL_BIGS = {"g0": "100", "g1": "9", "g2": "10", "g3": "2"}
"""Values whose text order is not their numeric one."""


def set_big(gadget: str, value: int) -> Operation:
    """A `mutate_cells` writing `value` into the gadget's HUGEINT cell."""
    return mutate_cell(GADGET, gadget, "prop__big", sentinel(value))


def sentinel(value: object) -> dict[str, object]:
    """A `sentinel` mutation."""
    return {"kind": "sentinel", "value": value}


_SET_SMALL_BIGS = [set_big(gadget, int(big)) for gadget, big in _SMALL_BIGS.items()]


def test_rows_are_written_in_numeric_order(
    world: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Three rows of g0 differing in the HUGEINT cell alone are stored 9, 10,
    100."""
    operations = [
        set_big("g0", 10),
        duplicate_record(GADGET, "g0", "prop__big", 100),
        operation(
            "duplicate_rows",
            {
                "table": GADGET,
                "where": {"record_id": "g0", "prop__big": "10"},
                "columns": ["prop__big"],
            },
            1,
            mutation=sentinel(9),
        ),
    ]

    result = corrupted(world, operations, tmp_path / "out", 11, capsys)

    stored = [r["prop__big"] for r in result.rows[GADGET] if r["record_id"] == "g0"]
    assert stored == ["9", "10", "100"]


def test_resample_pool_is_in_numeric_order(
    world: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The donor pool ascends by number, each donor as the working column
    holds it."""
    out = tmp_path / "out"
    corrupted(world, _SET_SMALL_BIGS, out, 11, capsys)
    with open_emit(out) as emit:
        (spec,) = (t for t in emit.sidecar.tables() if t.name == GADGET)
        data = emit.query_typed(f'SELECT * FROM "{GADGET}"', ()).data
    working = WorkingTable(spec=spec, data=data)
    state = CorruptState(tables={GADGET: working})
    try:
        pool = resample_donor_pool(state, working, "trunk", "prop__big", None)
    finally:
        state.close()

    assert pool == ["2", "9", "10", "100"]


@pytest.mark.parametrize("seed", range(3))
def test_correlated_placement_and_where_compare_the_number(
    world: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], seed: int
) -> None:
    """`009` is 9 to a placement's weight and to a `where`: the draw falls on
    g1, and the filter keeps g1 alone."""
    placement = {
        "kind": "correlated",
        "column": "prop__big",
        "value": "009",
        "weight": 1e9,
    }
    weighted = operation(
        "null_cells",
        {"table": GADGET, "columns": ["prop__qty"]},
        1,
        placement=placement,
    )
    filtered = operation(
        "null_cells",
        {"table": GADGET, "columns": ["prop__price"], "where": {"prop__big": "009"}},
        4,
    )

    result = corrupted(
        world, [*_SET_SMALL_BIGS, weighted, filtered], tmp_path / "out", seed, capsys
    )

    for column in ("prop__qty", "prop__price"):
        values = result.column(GADGET, column)
        assert [gadget for gadget, v in values.items() if v is None] == ["g1"]


# ---------------------------------------------------------------------------
# Sentinels
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("column", "value", "stored"),
    [
        pytest.param("prop__big", 10**38 + 5, str(10**38 + 5), id="past-decimal-38"),
        pytest.param("prop__big", -(2**64) - 1, str(-(2**64) - 1), id="past-64-bits"),
        pytest.param("prop__big", 2**63, str(2**63), id="first-past-bigint"),
        pytest.param("prop__big", 42, "42", id="small"),
        pytest.param("prop__tag", typed_uuid(999).upper(), typed_uuid(999), id="uuid"),
    ],
)
def test_sentinel_is_written_exactly(
    world: Path,
    source: Bundle,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    column: str,
    value: object,
    stored: str,
) -> None:
    """The cell holds the author's value, no digit lost, in the column's type;
    the copy a `duplicate_rows` makes holds it too."""
    operations = [
        mutate_cell(GADGET, "g2", column, sentinel(value)),
        duplicate_record(GADGET, "g3", column, value),
    ]

    result = corrupted(world, operations, tmp_path / "out", 11, capsys)

    was = source.column(GADGET, column)
    assert Counter((r["record_id"], r[column]) for r in result.rows[GADGET]) == Counter(
        [
            ("g0", was["g0"]),
            ("g1", was["g1"]),
            ("g2", stored),
            ("g3", was["g3"]),
            ("g3", stored),
        ]
    )
    assert result.physical == source.physical


@pytest.mark.parametrize(
    ("column", "sql_type", "value"),
    [
        ("prop__tag", "UUID", "n/a"),
        ("prop__big", "HUGEINT", "n/a"),
        ("prop__big", "HUGEINT", 2**127),
    ],
)
def test_unrepresentable_sentinel_is_refused_by_name(
    world: Path, tmp_path: Path, column: str, sql_type: str, value: object
) -> None:
    """The refusal names the value, the table, the column and the type;
    nothing is written."""
    out = tmp_path / "out"
    operations = [mutate_cell(GADGET, "g0", column, sentinel(value))]

    with pytest.raises(CorruptValidationError) as refused:
        run_corrupt(world, operations, out, 11)

    assert f"{value!r} does not cast into {GADGET}.{column} ({sql_type})" in str(
        refused.value
    )
    assert not (out / "run.duckdb").exists()


# ---------------------------------------------------------------------------
# Values Python's date and time types do not reach
# ---------------------------------------------------------------------------


def world_with_made(
    world: Path, dest: Path, sql_type: str, value: str, other: str
) -> Path:
    """A copy of `world` whose constant `made` column is a `sql_type` one: g2
    holds `other`, g3 NULL, the two others `value`."""
    column = f'"{GADGET}" ALTER COLUMN "prop__made"'
    texts = (
        f"CASE record_id WHEN 'g2' THEN '{other}' WHEN 'g3' THEN NULL"
        f" ELSE '{value}' END"
    )
    hand_edited(
        world,
        dest,
        [f"ALTER TABLE {column} TYPE {sql_type} USING CAST({texts} AS {sql_type})"],
    )
    path = dest / "base.json"
    sidecar = json.loads(path.read_text(encoding="utf-8"))
    for table in sidecar["tables"]:
        if table["name"] == GADGET:
            (made,) = (c for c in table["columns"] if c["name"] == "prop__made")
            made["type"] = sql_type
    path.write_text(json.dumps(sidecar), encoding="utf-8")
    return dest


BEYOND_PYTHON = [
    pytest.param(
        "TIMESTAMP_NS",
        "2024-01-05 00:00:00",
        "2024-01-02 03:04:05.123456789",
        id="nanosecond",
    ),
    pytest.param("TIMESTAMP", "2024-01-05 00:00:00", "infinity", id="infinity"),
    pytest.param("TIME", "01:00:00", "24:00:00", id="end-of-day"),
]
"""A type, a value of it Python holds and one Python does not."""


@pytest.mark.parametrize(("sql_type", "plain", "beyond"), BEYOND_PYTHON)
def test_temporal_sentinel_is_written_exactly(
    world: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    sql_type: str,
    plain: str,
    beyond: str,
) -> None:
    """The cell holds the author's value through a later write to its row and
    in a copy of that row; writing it over itself is no defect."""
    edited = world_with_made(world, tmp_path / "in", sql_type, plain, plain)
    write = mutate_cell(GADGET, "g0", "prop__made", sentinel(beyond))
    operations = [
        write,
        write,
        null_cell(GADGET, "g0", "prop__qty"),
        copy_record(GADGET, "g0"),
    ]
    out = tmp_path / "out"

    result = corrupted(edited, operations, out, 11, capsys)

    rows = [row for row in result.rows[GADGET] if row["record_id"] == "g0"]
    assert [(r["prop__made"], r["prop__qty"]) for r in rows] == [(beyond, None)] * 2
    assert result.physical[(GADGET, "prop__made")] == sql_type
    assert Counter(str(defect["class"]) for defect in defects_of(out)) == {
        "sentinel_value": 1,
        "missing_value": 1,
        "duplicate_row": 1,
    }


@pytest.mark.parametrize(("sql_type", "plain", "beyond"), BEYOND_PYTHON)
def test_resample_draws_a_temporal_value_exactly(
    world: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    sql_type: str,
    plain: str,
    beyond: str,
) -> None:
    """g0 takes the one value of the column that is not its own, as stored."""
    edited = world_with_made(world, tmp_path / "in", sql_type, plain, beyond)
    resample = mutate_cell(GADGET, "g0", "prop__made", {"kind": "resample"})

    result = corrupted(edited, [resample], tmp_path / "out", 11, capsys)

    assert result.column(GADGET, "prop__made") == {
        "g0": beyond,
        "g1": plain,
        "g2": beyond,
        "g3": None,
    }


@pytest.mark.parametrize(("sql_type", "plain", "beyond"), BEYOND_PYTHON)
def test_written_cell_act_holds_the_temporal_value_it_replaced(
    world: Path, tmp_path: Path, sql_type: str, plain: str, beyond: str
) -> None:
    edited = world_with_made(world, tmp_path / "in", sql_type, plain, beyond)
    with open_emit(edited) as emit:
        (spec,) = (t for t in emit.sidecar.tables() if t.name == GADGET)
        data = emit.query_typed(f'SELECT * FROM "{GADGET}"', ()).data
    state = CorruptState(tables={GADGET: WorkingTable(spec=spec, data=data)})
    try:
        (population,) = resolve_pooled_populations(
            state, [GADGET], "trunk", {"record_id": "g2"}, emit.sidecar
        )
    finally:
        state.close()

    (act,) = written_cell_acts(
        population, {(0, "prop__made"): None}, 0, ("prop__made",)
    )

    assert act.before == population.content.column("prop__made")[0]
    assert act.after is None


# ---------------------------------------------------------------------------
# Retypes
# ---------------------------------------------------------------------------


def drift(**actions: object) -> Operation:
    """A `schema_drift` of the gadget's table."""
    return {"kind": "schema_drift", "target": {"table": GADGET}, **actions}


def test_retype_into_hugeint_is_written_as_hugeint(
    world: Path, source: Bundle, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A BIGINT column retyped to HUGEINT is declared and stored as one, its
    values kept, and takes a value no BIGINT holds."""
    operations = [
        drift(retype_to={"prop__qty": "HUGEINT"}),
        mutate_cell(GADGET, "g0", "prop__qty", sentinel(10**30)),
    ]

    result = corrupted(world, operations, tmp_path / "out", 11, capsys)

    retyped = {(GADGET, "prop__qty"): "HUGEINT"}
    assert result.declared == {**source.declared, **retyped}
    assert result.physical == {**source.physical, **retyped}
    assert result.column(GADGET, "prop__qty") == {
        **source.column(GADGET, "prop__qty"),
        "g0": str(10**30),
    }


def test_retype_of_a_uuid_into_varchar_leaves_plain_text(
    world: Path, source: Bundle, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A UUID column retyped to VARCHAR is text from then on: a later
    operation writes into it what no UUID holds."""
    operations = [
        drift(retype_to={"prop__batch": "VARCHAR"}),
        mutate_cell(GADGET, "g0", "prop__batch", {"kind": "case", "form": "upper"}),
        mutate_cell(GADGET, "g1", "prop__batch", sentinel("n/a")),
    ]

    result = corrupted(world, operations, tmp_path / "out", 11, capsys)

    retyped = {(GADGET, "prop__batch"): "VARCHAR"}
    assert result.declared == {**source.declared, **retyped}
    assert result.physical == {**source.physical, **retyped}
    batch = dict(zip(GADGET_IDS, GADGET_BATCH, strict=True))
    assert result.column(GADGET, "prop__batch") == {
        **batch,
        "g0": typed_uuid(1).upper(),
        "g1": "n/a",
    }


# ---------------------------------------------------------------------------
# A bundle without such types
# ---------------------------------------------------------------------------

_CARRYING = '"_carried"('
"""What every projection that carries or restores a typed column contains."""


class SpyConnection:
    """A DuckDB connection that records every statement it executes."""

    def __init__(self, conn: duckdb.DuckDBPyConnection, statements: list[str]) -> None:
        self._conn = conn
        self._statements = statements

    def execute(self, sql: str, *args: object) -> duckdb.DuckDBPyConnection:
        self._statements.append(sql)
        return self._conn.execute(sql, *args)

    def cursor(self) -> SpyConnection:
        return SpyConnection(self._conn.cursor(), self._statements)

    def __enter__(self) -> SpyConnection:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self._conn.close()

    def __getattr__(self, name: str) -> object:
        return getattr(self._conn, name)


class SpyConnect:
    """A `duckdb.connect` stand-in whose connections share one record."""

    def __init__(self, connect: Callable[..., duckdb.DuckDBPyConnection]) -> None:
        self._connect = connect
        self.statements: list[str] = []

    def __call__(self, *args: object, **kwargs: object) -> SpyConnection:
        return SpyConnection(self._connect(*args, **kwargs), self.statements)


def statements_of(
    source_dir: Path,
    operations: Sequence[Operation],
    out: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> list[str]:
    """Every statement a corrupt run executes, on any connection."""
    spy = SpyConnect(duckdb.connect)
    with monkeypatch.context() as patched:
        patched.setattr(duckdb, "connect", spy)
        run_corrupt(source_dir, operations, out, 7)
    return spy.statements


_HOLDERS = "membership__courier__capacity__holders"

SPANNING_OPERATIONS: list[Operation] = [
    null_cell("records__customer", "k02", "prop__segment"),
    mutate_cell("records__courier", "r01", "prop__name", {"kind": "resample"}),
    copy_record("records__parcel", "p01"),
    dangle_order_reference("prop__courier"),
    mispoint_order_reference("o01", "prop__customer"),
    operation(
        "mistype_reference",
        {"table": "records__order", "columns": ["prop__customer"]},
        1,
        mutation={"kind": "typo"},
    ),
    insert_phantom("records__parcel", "p02"),
    delete_record("records__parcel", "p03"),
    operation("distort_intervals", {"table": _HOLDERS}, 1, mode="gap"),
    {
        "kind": "schema_drift",
        "target": {"table": "records__engine__decision"},
        "retype_to": {"prop__run": "DOUBLE"},
    },
    operation("freeze_series", {"table": "history"}, 1, cut="after_first"),
    drop_history_row("order", "o02", "state__fulfilment", "dispatched"),
    operation(
        "shift_sim_time",
        {"table": "history"},
        1,
        shift={
            "kind": "offset",
            "distribution": {"shape": "uniform", "low": 1, "high": 1},
        },
    ),
]
"""One operation of every kind over the spanning fixture."""


def test_no_statement_projects_over_a_plain_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every operation kind over the spanning fixture, whose types Arrow all
    carries, executes no casting projection and makes no view."""
    assert {op["kind"] for op in SPANNING_OPERATIONS} == CORRUPTER_REGISTRY.keys()
    plain = spanning_dir(tmp_path / "plain")
    out = tmp_path / "out"

    statements = statements_of(plain, SPANNING_OPERATIONS, out, monkeypatch)

    rules = {str(defect["rule"]) for defect in defects_of(out)}
    assert {rule.split("#")[0] for rule in rules} == CORRUPTER_REGISTRY.keys()
    assert any(sql.startswith("CREATE TABLE") for sql in statements)
    assert [sql for sql in statements if _CARRYING in sql or "VIEW" in sql] == []


def test_spy_sees_the_projections_of_a_typed_bundle(
    world: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same spy finds the read and the typed views that carry the typed
    world's columns, the write's among them: the output table is created from
    the view the writer reads."""
    statements = statements_of(
        world,
        [null_cell(GADGET, "g0", "prop__tag")],
        tmp_path / "out",
        monkeypatch,
    )

    for start in ("SELECT", "CREATE TEMP VIEW", 'CREATE TEMP VIEW "_arrow_src"'):
        assert any(_CARRYING in sql and sql.startswith(start) for sql in statements)
    assert any(
        sql.startswith("CREATE TABLE") and 'FROM "_arrow_src"' in sql
        for sql in statements
    )


# ---------------------------------------------------------------------------
# Exports of a corrupted bundle
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def damaged(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Property -> the typed world after a corrupt run wrote the property's
    unreadable text over one gadget's `history` value at the change."""
    root = tmp_path_factory.mktemp("damaged")
    clean = root / "clean"
    clean.mkdir()
    write_typed_emit(clean, presentation_id_type=None, history_texts={})
    return {
        prop: run_corrupt(
            clean,
            [
                operation(
                    "mutate_cells",
                    {
                        "table": "history",
                        "columns": ["value"],
                        "where": {
                            "record_id": damage.gadget,
                            "property": prop,
                            "sim_time": str(CHANGED_AT),
                        },
                    },
                    1,
                    mutation=sentinel(damage.text),
                )
            ],
            root / prop,
            11,
        )
        for prop, damage in DAMAGE.items()
    }


_FROM_TEXT: dict[str, Callable[[str], object]] = {
    "qty": int,
    "price": float,
    "ok": json.loads,
}
"""Property -> the number or boolean a stream carries for its text; a stream
carries every other property as text."""


def streamed(prop: str, values: Values) -> dict[str, list[object]]:
    """`values` as a stream carries them: JSON numbers and booleans by the
    property's type, the unreadable text as itself."""
    unreadable = DAMAGE[prop].text
    read = _FROM_TEXT.get(prop, str)
    return {
        gadget: [
            value if value is None or value == unreadable else read(value)
            for value in shown
        ]
        for gadget, shown in values.items()
    }


@pytest.mark.parametrize(
    "place", [pytest.param(TYPE2, id="type2"), pytest.param(STREAM, id="stream")]
)
@pytest.mark.parametrize("prop", DAMAGE)
def test_export_of_a_corrupted_history_value(
    damaged: dict[str, Path], tmp_path: Path, place: Place, prop: str
) -> None:
    """The export exits 0 and shows the corrupted value as NULL in a column of
    the property's type, as its text in a stream, beside every clean value."""
    tracked = TRACKED_PROPERTIES[prop]

    values = place.delivered(damaged[prop], prop, tmp_path / "out", elected=False)

    expected = place.expected(prop, DAMAGE[prop].text, tracked.created, tracked.changed)
    assert values == (streamed(prop, expected) if place is STREAM else expected)
