"""Source's rendering of unresolved references (design doc
`docs/architecture/key-election.md` § Rendering a reference
and `docs/architecture/source.md` § The event log; the S5 design's Claims 4, 5, 6, 8 and 9's
source parts; spec decisions 13 and 14).

The main bundle is the presentation variant (`customer` BIGINT 1001/1002,
`courier` VARCHAR CR-01/CR-02) after one corrupt run, seed 1: customer k02
and queue q02 deleted, `order.customer` and `order.courier` dangled, and
q02's order waiter (o03, joined 20, left 60) dangled. The seed lands both
order dangles on o01 (`__dangling__0`, index -1, customer key -1, courier
key '__dangling__0'), leaving o02 naming the deleted k02; q02's customer
waiter (k02, joined 60) names the deleted k02 too. The order waiter's dangle
records order index -1.

Each surface case reads source at the one-shot export (a state table's
references are cell sites), in a drip window [30, 61) and at a horizon
compile at 60 (translated sites under the truncation's shadow, before the
fixture's `slice_at` 100).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.corrupt_runs import (
    dangle_order_reference,
    dangle_waiter,
    delete_record,
    presentation_dir,
    run_corrupt,
)
from _support.source_export import (
    SourceTables,
    compile_source_horizon,
    compile_source_window,
    export_source_tables,
)
from _support.spanning import write_spanning_presentation_typed

from fabulexa_forge.incremental.windows import Window

from ._source_emits import TRACKED_REFERENCE_KIND, build_tracked_reference_emit

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from fabulexa_forge.config.models import KeySurface

#: The seed whose dangles land as the module docstring says.
_SEED = 1

#: The drip window: after o02's creation (25), through k02's waiter join (60).
_WINDOW = Window(index=1, start_ns=30, end_ns=61, label="w1")

#: The horizon compile's inclusive position, before `slice_at` 100.
_AT = 60

_SOURCE: dict[str, object] = {
    "tables": [
        {"name": "orders", "kind": "order"},
        {"name": "decisions", "kind": "engine__decision"},
        {
            "name": "waiters",
            "membership": {"kind": "engine__queue", "property": "waiters"},
        },
    ],
    "events": {
        "name": "log",
        "sources": [
            {"kind": "order"},
            {"membership": {"kind": "engine__queue", "property": "waiters"}},
        ],
    },
}
"""The orders and decisions state tables, the waiters junction and a log over
orders and waiters."""

_INDEX: dict[str, KeySurface] = {
    "customer": "record_index",
    "courier": "record_index",
    "order": "record_index",
    "engine__queue": "record_index",
}
_PRESENTATION: dict[str, KeySurface] = {
    **_INDEX,
    "customer": "presentation_id",
    "courier": "presentation_id",
}

#: Each surface: the election, then the orders' identity of o01 and o02.
_SURFACES: dict[str, tuple[dict[str, KeySurface] | None, object, object]] = {
    "record_id": (None, "o01", "o02"),
    "record_index": (_INDEX, 0, 2),
    "presentation_id": (_PRESENTATION, 0, 2),
}

#: k02's key under each surface: its id, its old index, its old presentation key.
_K02 = {"record_id": "k02", "record_index": 1, "presentation_id": 1002}

#: q02's key under each surface (engine__queue has no presentation_id, so
#: the presentation election keeps it at record_index).
_Q02 = {"record_id": "q02", "record_index": 1, "presentation_id": 1}

#: o01's dangled (customer, courier) and the waiter dangle's order key.
_DANGLES = {
    "record_id": ("__dangling__0", "__dangling__0", "__dangling__0"),
    "record_index": (-1, -1, -1),
    "presentation_id": (-1, "__dangling__0", -1),
}

#: The unrenderable notice's text for the hand-dangled waiter (Claim 8).
_WAITER_NOTICE = (
    "table 'waiters' column 'subject_id': 1 reference(s) name no customer or"
    " order record and no corrupt run recorded a record_index key for them (or"
    " the row names no declared kind); the column's type BIGINT cannot hold"
    " the id, so they render NULL. Elect record_id for customer or order to"
    " render them verbatim"
)


def _config(
    keys: Mapping[str, str] | None, source: Mapping[str, object] = _SOURCE
) -> dict[str, object]:
    """A source export config over `source` with `keys` elected."""
    return {
        "title": "Test export",
        "mode": "source",
        "source": dict(source),
        "keys": keys,
    }


_HORIZONS = ("full", "window", "horizon")


def _read(
    horizon: str, tmp_path: Path, emit_dir: Path, config: dict[str, object]
) -> SourceTables:
    """`config` over `emit_dir` at `horizon`: the one-shot export, the drip
    window or the horizon compile."""
    if horizon == "full":
        return export_source_tables(emit_dir, config, tmp_path / "out.duckdb")
    if horizon == "window":
        return compile_source_window(emit_dir, config, _WINDOW)
    return compile_source_horizon(emit_dir, config, _AT)


def _by_id(tables: SourceTables, table: str, column: str) -> dict[object, object]:
    """`table`'s `id` -> `column`."""
    return {row["id"]: row[column] for row in tables.rows[table]}


def _waiter(tables: SourceTables, kind: str) -> dict[str, object]:
    """The waiters junction's one row whose member kind is `kind`."""
    (row,) = [r for r in tables.rows["waiters"] if r["subject_kind"] == kind]
    return row


def _entry(
    tables: SourceTables, item_id: object, event: str, key: str, item_type: str
) -> list[object] | None:
    """The `key` entry of the log's one `event` row of (`item_type`,
    `item_id`), or None when the row carries no such entry."""
    (row,) = [
        r
        for r in tables.rows["log"]
        if (r["item_type"], r["item_id"], r["event"]) == (item_type, item_id, event)
    ]
    changes = json.loads(str(row["changes"]))
    return changes.get(key)


def _waiter_join(tables: SourceTables, kind: str) -> list[object] | None:
    """The `subject_id` entry of the log's join (`create`) of q02's `kind`
    waiter."""
    rows = [
        json.loads(str(r["changes"]))
        for r in tables.rows["log"]
        if r["item_type"] == "engine__queue.waiters" and r["event"] == "create"
    ]
    (changes,) = [c for c in rows if c["subject_kind"][1] == kind]
    return changes["subject_id"]


def _notice_heads(tables: SourceTables) -> list[tuple[str, str]]:
    """Each `reference-unrenderable` notice's (table/column head, count)."""
    heads = []
    for notice in tables.unrenderable:
        head, rest = notice.message.split(": ", 1)
        heads.append((head, rest.split(" ", 1)[0]))
    return heads


def _hand_edit(emit_dir: Path, sql: str) -> None:
    """Run one statement against `emit_dir`'s run.duckdb."""
    with duckdb.connect(str(emit_dir / "run.duckdb")) as conn:
        conn.execute(sql)


def _null_presentation_id(record_id: str) -> dict[str, object]:
    """A null_cells operation nulling customer `record_id`'s
    `presentation_id`."""
    return {
        "kind": "null_cells",
        "target": {
            "table": "records__customer",
            "where": {"record_id": record_id},
            "columns": ["presentation_id"],
        },
        "amount": {"count": 1},
    }


@pytest.fixture(scope="module")
def marked(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The main bundle (see the module docstring)."""
    work = tmp_path_factory.mktemp("marked")
    return run_corrupt(
        presentation_dir(work / "source"),
        [
            delete_record("records__customer", "k02"),
            delete_record("records__engine__queue", "q02"),
            dangle_order_reference("prop__customer"),
            dangle_order_reference("prop__courier"),
            dangle_waiter("order"),
        ],
        work / "out",
        _SEED,
    )


# ---------------------------------------------------------------------------
# Claim 4: a dangle at the state table's cell site
# ---------------------------------------------------------------------------


def test_dangle_renders_the_cell_and_the_sentinel(marked: Path, tmp_path: Path) -> None:
    """Claim 4: o01's dangled `customer` renders -1 (its `ref_index__`
    cell) in the orders state table under `record_index` and the sentinel
    `__dangling__0` under `record_id`, at the one-shot export; no notice."""
    index = export_source_tables(marked, _config(_INDEX), tmp_path / "index.duckdb")
    plain = export_source_tables(marked, _config(None), tmp_path / "id.duckdb")

    assert _by_id(index, "orders", "customer")[0] == -1
    assert _by_id(plain, "orders", "customer")["o01"] == "__dangling__0"
    assert index.unrenderable == plain.unrenderable == []


@pytest.mark.nonconformant_emit(
    checks={"C17"},
    reason="o03 names k99, which no record holds: only its own cell has a key",
)
def test_state_table_reads_its_own_reference_cell(tmp_path: Path) -> None:
    """Claim 4 (the cell site): on an unmarked bundle whose o03 names k99
    with a hand-set `ref_index__customer` 7, the orders state table renders
    7 under `record_index` at the one-shot export (the row's own cell, where
    a translated site finds no key and renders NULL); no notice."""
    bundle = presentation_dir(tmp_path / "bundle")
    _hand_edit(
        bundle,
        "UPDATE records__order SET prop__customer = 'k99',"
        " ref_index__customer = 7 WHERE record_id = 'o03'",
    )

    tables = export_source_tables(bundle, _config(_INDEX), tmp_path / "out.duckdb")

    assert _by_id(tables, "orders", "customer")[1] == 7
    assert tables.unrenderable == []


# ---------------------------------------------------------------------------
# Claim 5: a deleted target's old key, at every site
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("horizon", _HORIZONS)
@pytest.mark.parametrize("surface", list(_SURFACES))
def test_deleted_target_renders_its_old_key(
    marked: Path, tmp_path: Path, surface: str, horizon: str
) -> None:
    """Claim 5: the deleted k02 renders its id / old index 1 / old
    presentation key 1002 per surface in the orders state table (o02), the
    waiters junction's member column and the log's join of the k02 waiter;
    the deleted q02 renders its id / old index 1 in the junction's owner
    column; at the one-shot export, a drip window and a horizon compile;
    no notice."""
    keys, _o01, o02 = _SURFACES[surface]

    tables = _read(horizon, tmp_path, marked, _config(keys))

    assert {
        "state": _by_id(tables, "orders", "customer")[o02],
        "member": _waiter(tables, "customer")["subject_id"],
        "owner": _waiter(tables, "customer")["engine__queue_id"],
        "changes": _waiter_join(tables, "customer"),
    } == {
        "state": _K02[surface],
        "member": _K02[surface],
        "owner": _Q02[surface],
        "changes": [None, str(_K02[surface])],
    }
    assert tables.unrenderable == []


@pytest.mark.parametrize("surface", list(_SURFACES))
def test_log_changes_render_the_deleted_targets_old_key(
    marked: Path, tmp_path: Path, surface: str
) -> None:
    """Claim 5 (log `changes`) and `changes` under `record_id`: o02's
    `create` carries `"customer": [null, "<k02's key>"]` — `"k02"` under
    `record_id` (the id, where the identity translation rendered NULL),
    `"1"` and `"1002"` under the elections; no notice."""
    keys, _o01, o02 = _SURFACES[surface]

    tables = export_source_tables(marked, _config(keys), tmp_path / "out.duckdb")

    assert _entry(tables, o02, "create", "customer", "order") == [
        None,
        str(_K02[surface]),
    ]
    assert tables.unrenderable == []


# ---------------------------------------------------------------------------
# Claim 6: a dangle's minted key, at cell and translated sites
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("horizon", _HORIZONS)
@pytest.mark.parametrize("surface", list(_SURFACES))
def test_dangle_renders_its_minted_key(
    marked: Path, tmp_path: Path, surface: str, horizon: str
) -> None:
    """Claim 6: o01's dangled `customer` (BIGINT under the presentation
    election) and `courier` (VARCHAR) and the dangled order waiter render
    the sentinel under `record_id`, -1 under `record_index`, and the minted
    keys -1 / '__dangling__0' under `presentation_id` (the waiter's order
    kind keeps `record_index`), at the one-shot export (cell sites), a drip
    window and a horizon compile (translated sites); no notice."""
    keys, o01, _o02 = _SURFACES[surface]
    customer, courier, waiter = _DANGLES[surface]

    tables = _read(horizon, tmp_path, marked, _config(keys))

    assert (
        _by_id(tables, "orders", "customer")[o01],
        _by_id(tables, "orders", "courier")[o01],
        _waiter(tables, "order")["subject_id"],
    ) == (customer, courier, waiter)
    if surface == "presentation_id":
        assert tables.types["orders"]["customer"] == "BIGINT"
        assert tables.types["orders"]["courier"] == "VARCHAR"
    assert tables.unrenderable == []


# ---------------------------------------------------------------------------
# Claim 8: an id no step resolves — NULL in a typed column, one notice
# ---------------------------------------------------------------------------


@pytest.mark.nonconformant_emit(
    checks={"C10"},
    reason="the customer waiter names k99, which no record holds",
)
@pytest.mark.parametrize("horizon", _HORIZONS)
def test_unrecorded_waiter_renders_null_with_one_notice(
    tmp_path: Path, horizon: str
) -> None:
    """Claim 8 (first case): an unmarked bundle whose customer waiter names
    k99, which no record holds and no corrupt run recorded, renders the
    BIGINT `subject_id` NULL under `record_index` and draws exactly one
    `reference-unrenderable` notice (the doc's § Notices text, count 1), at
    the one-shot export and at each horizon compile."""
    bundle = presentation_dir(tmp_path / "bundle")
    _hand_edit(
        bundle,
        "UPDATE membership__engine__queue__waiters SET member__subject__id = 'k99'"
        " WHERE member__subject__kind = 'customer'",
    )

    tables = _read(horizon, tmp_path, bundle, _config(_INDEX))

    assert _waiter(tables, "customer")["subject_id"] is None
    assert [n.message for n in tables.unrenderable] == [_WAITER_NOTICE]


def test_nulled_waiter_kinds_render_null_with_one_notice(tmp_path: Path) -> None:
    """Claim 8 (second case): a `null_cells` on `member__subject__kind` over
    both waiters (targets customer and order, both `record_index`, BIGINT):
    a row naming no declared kind has no key, so both `subject_id` cells
    render NULL with exactly one notice counting 2."""
    bundle = run_corrupt(
        presentation_dir(tmp_path / "source"),
        [
            {
                "kind": "null_cells",
                "target": {
                    "table": "membership__engine__queue__waiters",
                    "columns": ["member__subject__kind"],
                },
                "amount": {"count": 2},
            }
        ],
        tmp_path / "out",
        _SEED,
    )

    tables = export_source_tables(bundle, _config(_INDEX), tmp_path / "out.duckdb")

    assert [row["subject_id"] for row in tables.rows["waiters"]] == [None, None]
    assert _notice_heads(tables) == [("table 'waiters' column 'subject_id'", "2")]


@pytest.mark.nonconformant_emit(
    checks={"C17", "C18"},
    reason="x01's subject kind is courier, which the column does not declare and"
    " which runs no lifecycle to decide on",
)
def test_undeclared_subject_kind_renders_null_with_one_notice(tmp_path: Path) -> None:
    """Claim 8 (third case): x01's `ref_kind__subject` hand-edited to
    `courier`, outside the column's declared customer and order: under
    `record_index` the decisions state table's BIGINT `subject` renders NULL
    at the one-shot export with exactly one notice counting 1."""
    bundle = presentation_dir(tmp_path / "bundle")
    _hand_edit(
        bundle,
        "UPDATE records__engine__decision SET ref_kind__subject = 'courier'"
        " WHERE record_id = 'x01'",
    )

    tables = export_source_tables(bundle, _config(_INDEX), tmp_path / "out.duckdb")

    assert _by_id(tables, "decisions", "subject")["x01"] is None
    assert _notice_heads(tables) == [("table 'decisions' column 'subject'", "1")]


def test_ubigint_dangle_renders_null_with_one_notice(tmp_path: Path) -> None:
    """Claim 8 (fourth case): on the UBIGINT variant the dangle records no
    presentation key (no UBIGINT value is absent by construction), so under a
    `presentation_id` election o03's dangled `customer` renders NULL in the
    UBIGINT state column with exactly one notice counting 1."""
    source = tmp_path / "source"
    source.mkdir()
    write_spanning_presentation_typed(source, "UBIGINT")
    bundle = run_corrupt(
        source,
        [
            delete_record("records__customer", "k02"),
            dangle_order_reference("prop__customer"),
        ],
        tmp_path / "out",
        _SEED,
    )

    tables = export_source_tables(
        bundle,
        _config({"customer": "presentation_id"}),
        tmp_path / "out.duckdb",
    )

    assert tables.types["orders"]["customer"] == "UBIGINT"
    assert _by_id(tables, "orders", "customer") == {
        "o01": 1001,
        "o03": None,
        "o02": 1002,
    }
    assert _notice_heads(tables) == [("table 'orders' column 'customer'", "1")]


@pytest.mark.nonconformant_emit(
    checks={"C17"},
    reason="o03 names k99, which no record holds: the log renders the id",
)
def test_log_changes_render_an_unrecorded_id_verbatim(tmp_path: Path) -> None:
    """Claim 8 and spec decision 13: the log's `changes` is text, so an
    unmarked o03 naming k99 logs `"customer": [null, "k99"]` under
    `record_index` (step 4) and the log draws no notice."""
    bundle = presentation_dir(tmp_path / "bundle")
    _hand_edit(
        bundle,
        "UPDATE records__order SET prop__customer = 'k99' WHERE record_id = 'o03'",
    )

    tables = export_source_tables(
        bundle,
        _config(_INDEX, {"events": _SOURCE["events"]}),
        tmp_path / "out.duckdb",
    )

    assert _entry(tables, 1, "create", "customer", "order") == [None, "k99"]
    assert tables.unrenderable == []


# ---------------------------------------------------------------------------
# Claim 9 and the raw-value diff: raw values decide the event log
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("surface", "expected"),
    [("record_index", "-1"), ("record_id", "__dangling__0")],
)
def test_dangled_create_carries_its_entry(
    marked: Path, tmp_path: Path, surface: str, expected: str
) -> None:
    """Claim 9: the log's `create` of o01, whose untracked `customer` was
    dangled, carries `"customer": [null, "-1"]` under `record_index` and
    `[null, "__dangling__0"]` under `record_id`."""
    keys, o01, _o02 = _SURFACES[surface]

    tables = export_source_tables(marked, _config(keys), tmp_path / "out.duckdb")

    assert _entry(tables, o01, "create", "customer", "order") == [None, expected]


def test_create_entry_kept_when_its_key_renders_null(tmp_path: Path) -> None:
    """Claim 9 (raw values decide omission): k02's `presentation_id` nulled,
    so under a `presentation_id` election o02's `customer` renders NULL;
    its `create` still carries the entry, `"customer": [null, null]`,
    because the raw id is not NULL."""
    bundle = run_corrupt(
        presentation_dir(tmp_path / "source"),
        [_null_presentation_id("k02")],
        tmp_path / "out",
        _SEED,
    )

    tables = export_source_tables(
        bundle,
        _config({"customer": "presentation_id"}),
        tmp_path / "out.duckdb",
    )

    assert _by_id(tables, "orders", "customer")["o02"] is None
    assert _entry(tables, "o02", "create", "customer", "order") == [None, None]


_TICKETS = {"events": {"name": "log", "sources": [{"kind": TRACKED_REFERENCE_KIND}]}}


def _owner_updates(emit_dir: Path, keys: Mapping[str, str], out: Path) -> list[object]:
    """The `owner` entry of each `update` of t01 in the tickets log."""
    tables = export_source_tables(emit_dir, _config(keys, _TICKETS), out)
    return [
        json.loads(str(row["changes"])).get("owner")
        for row in tables.rows["log"]
        if row["event"] == "update"
    ]


def test_update_between_deleted_targets_is_logged(tmp_path: Path) -> None:
    """Raw-value diff: t01's tracked `owner` moves c01 -> c02 and both are
    deleted (unresolved, different ids); the log carries the `update`, its
    entry the two old indexes."""
    bundle = run_corrupt(
        build_tracked_reference_emit(tmp_path / "source"),
        [
            delete_record("records__customer", "c01"),
            delete_record("records__customer", "c02"),
        ],
        tmp_path / "out",
        _SEED,
    )

    assert _owner_updates(
        bundle, {"customer": "record_index"}, tmp_path / "out.duckdb"
    ) == [["0", "1"]]


def test_update_between_null_keys_is_logged(tmp_path: Path) -> None:
    """Raw-value diff: c01's and c02's `presentation_id` nulled, so under a
    `presentation_id` election both of t01's owners render NULL; the raw
    ids differ, so the log still carries the `update`,
    `"owner": [null, null]`."""
    bundle = run_corrupt(
        build_tracked_reference_emit(tmp_path / "source"),
        [_null_presentation_id("c01"), _null_presentation_id("c02")],
        tmp_path / "out",
        _SEED,
    )

    assert _owner_updates(
        bundle, {"customer": "presentation_id"}, tmp_path / "out.duckdb"
    ) == [[None, None]]
