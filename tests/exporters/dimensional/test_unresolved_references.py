"""Dimensional's rendering of unresolved references (design doc
`docs/architecture/key-election.md` § Rendering a reference;
the S5 design's Claims 4, 5, 6, 8, 10 and 21's dimensional parts; spec decision
15: `resolved_exists` routes a records-row hop between the population closure
and the edge render).

The marked bundle is the presentation variant (`customer` BIGINT 1001/1002)
after one corrupt run, seed 1: customer k02 deleted, `order.customer` dangled
(the seed lands it on o03, `__dangling__0`, index -1, leaving o02 naming the
deleted k02) and q02's order waiter (o03) dangled (`__dangling__0` of
`order`, index -1). q02's customer waiter names the deleted k02. Each other
bundle is built by its test.
"""

from __future__ import annotations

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
from _support.dimensional_export import (
    ORDER_CUSTOMER_FK,
    dimensional_config,
    export_dimensional_tables,
    order_customer_config,
    records_dim,
    records_fact,
)
from _support.spanning import write_spanning_presentation_typed

from fabulexa_forge.incremental.windows import Window

if TYPE_CHECKING:
    from pathlib import Path

#: The seed whose dangles land as the module docstring says.
_SEED = 1

#: A `via: membership` fk over `engine__queue.waiters` into `dim_order`.
_ORDER_WAITER_FK = {"to": "dim_order", "via": "membership", "property": "waiters"}

#: A `via: membership` fk over `engine__queue.waiters` into `dim_customer`.
_CUSTOMER_WAITER_FK = {
    "to": "dim_customer",
    "via": "membership",
    "property": "waiters",
}


def _waiters_config(customer_surface: str, order_surface: str) -> dict[str, object]:
    """`dim_customer` and `dim_order`, each keyed by its kind's surface, and
    `fact_queue` with a `via: membership` fk into each over q02's waiters."""
    return dimensional_config(
        {"customer": customer_surface, "order": order_surface},
        [
            records_dim("dim_customer", "customer", customer_surface),
            records_dim("dim_order", "order", order_surface),
            records_fact(
                "fact_queue",
                "engine__queue",
                {"order_key": _ORDER_WAITER_FK, "customer_key": _CUSTOMER_WAITER_FK},
            ),
        ],
    )


def _subject(message: str) -> str:
    """A `reference-unrenderable` message's `table '<t>' column '<c>'` part."""
    return message.split(":", 1)[0]


@pytest.fixture(scope="module")
def marked(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The marked bundle (see the module docstring)."""
    work = tmp_path_factory.mktemp("marked")
    return run_corrupt(
        presentation_dir(work / "source"),
        [
            delete_record("records__customer", "k02"),
            dangle_order_reference("prop__customer"),
            dangle_waiter("order"),
        ],
        work / "out",
        _SEED,
    )


# ---------------------------------------------------------------------------
# Claims 4, 5, 6: a reference fk, a membership fk, a point-in-time fk
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("surface", "expected"),
    [
        pytest.param(
            "record_id",
            {"o01": "k01", "o02": "k02", "o03": "__dangling__0"},
            id="record_id",
        ),
        pytest.param("record_index", {"o01": 0, "o02": 1, "o03": -1}, id="index"),
        pytest.param(
            "presentation_id", {"o01": 1001, "o02": 1002, "o03": -1}, id="presentation"
        ),
    ],
)
def test_reference_fk_renders_orphan_keys(
    marked: Path, surface: str, expected: dict[str, object]
) -> None:
    """Claims 4, 5, 6: `fact_order.customer_key` renders o02's deleted k02 as
    its id, its old index 1, its old key 1002, and o03's dangle as the
    sentinel, its cell -1, its minted key -1; o01's live k01 is today's key.
    No notice.

    Guards against: every fk rendered as if its target were live (through the
    population closure and the identity join, `resolved_exists` ignored)."""
    tables = export_dimensional_tables(marked, order_customer_config(surface))

    assert tables.column("fact_order", "id", "customer_key") == expected
    assert tables.unrenderable == []


@pytest.mark.parametrize(
    ("customer_surface", "order_surface", "expected"),
    [
        pytest.param(
            "record_id", "record_id", ("__dangling__0", "k02"), id="record_id"
        ),
        pytest.param("record_index", "record_index", (-1, 1), id="index"),
        pytest.param("presentation_id", "record_index", (-1, 1002), id="presentation"),
    ],
)
def test_membership_fk_renders_orphan_keys(
    marked: Path,
    customer_surface: str,
    order_surface: str,
    expected: tuple[object, object],
) -> None:
    """Claims 5, 6 at a translated site: q02's `via: membership` fks render
    its dangled order waiter as the sentinel / -1 and its deleted customer
    waiter k02 as its id / old index 1 / old key 1002. q01, with no waiter,
    stays NULL. No notice.

    Guards against: every fk rendered as if its target were live."""
    tables = export_dimensional_tables(
        marked, _waiters_config(customer_surface, order_surface)
    )

    rows = {
        row["id"]: (row["order_key"], row["customer_key"])
        for row in tables.rows["fact_queue"]
    }
    assert rows == {"q01": (None, None), "q02": expected}
    assert tables.unrenderable == []


#: A point-in-time fk into `dim_queue`: the queue `order` waits on at its
#: creation (`as_of: created_sim_time`; `order` is a declared waiter kind).
_WAITING_ON_FK = {
    "to": "dim_queue",
    "via": "membership",
    "as_of": "created_sim_time",
    "member_path": [],
}


@pytest.mark.nonconformant_emit(
    checks=frozenset({"C13"}),
    reason="q02's record is created at 25, after o03 joins its waiters at 20: "
    "a point-in-time fk naming an owner created after its as_of is the subject",
)
@pytest.mark.parametrize(
    "window",
    [
        pytest.param(None, id="one_shot"),
        pytest.param(Window(index=0, start_ns=0, end_ns=21, label="w0"), id="window"),
    ],
)
def test_point_in_time_fk_renders_a_later_owners_own_key(
    tmp_path: Path, window: Window | None
) -> None:
    """A point-in-time `as_of` fk whose picked owner (q02, hand-created at
    25) postdates the row's as_of (o03's creation, 20) renders the owner's
    own index 1, at the one-shot export and in the window [0, 21), before
    q02's creation (the translated order's step 2). No notice.

    Guards against: the edge render's step 2 skipped (the window then renders
    NULL)."""
    bundle = presentation_dir(tmp_path / "bundle")
    with duckdb.connect(str(bundle / "run.duckdb")) as conn:
        conn.execute(
            "UPDATE records__engine__queue SET created_sim_time = 25"
            " WHERE record_id = 'q02'"
        )
    config = dimensional_config(
        {"engine__queue": "record_index"},
        [
            records_dim("dim_queue", "engine__queue", "record_index"),
            records_fact("fact_order", "order", {"queue_key": _WAITING_ON_FK}),
        ],
    )

    tables = export_dimensional_tables(bundle, config, window)

    assert tables.column("fact_order", "id", "queue_key")["o03"] == 1
    assert tables.unrenderable == []


# ---------------------------------------------------------------------------
# Claim 10: the population closure holds for resolved targets only
# ---------------------------------------------------------------------------


def test_filter_closes_over_resolved_targets_only(marked: Path) -> None:
    """Claim 10: a `dim_customer` whose `filter` keeps only `business`
    customers excludes k01, so o01's fk into it is NULL (the author's
    modelling choice); o03's dangle beside it still renders its recorded -1
    and o02's deleted k02 its old index 1 (no record, so no closure).

    Guards against: the closure applied to unresolved targets (o02, o03 NULL);
    the closure dropped for resolved ones (o01 renders k01's 0)."""
    config = order_customer_config("record_index", {"prop__segment": "business"})

    tables = export_dimensional_tables(marked, config)

    assert tables.column("fact_order", "id", "customer_key") == {
        "o01": None,
        "o02": 1,
        "o03": -1,
    }
    assert tables.unrenderable == []


# ---------------------------------------------------------------------------
# Claim 21 S3: each copy of a duplicated anchor renders its own cell
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("order", "deleted", "expected"),
    [
        pytest.param("o01", (), [-1, 0], id="live_sibling"),
        pytest.param(
            "o02",
            (delete_record("records__customer", "k02"),),
            [-1, 1],
            id="deleted_sibling",
        ),
    ],
)
def test_duplicate_then_dangle_renders_each_copys_own_index(
    tmp_path: Path,
    order: str,
    deleted: tuple[dict[str, object], ...],
    expected: list[int],
) -> None:
    """Claim 21: an order copied, then one copy's `customer` dangled: under
    `record_index` that copy's fk is its cell -1 and its sibling's is its
    own: o01's live k01 renders 0; o02's k02, deleted in the same run,
    renders its own cell 1 (no record, so both copies read their cells).

    Guards against: `resolved_index` read per record_id (both copies one
    value). Only `deleted_sibling` decides it: a live sibling renders through
    the identity join, not its cell."""
    bundle = run_corrupt(
        presentation_dir(tmp_path / "source"),
        [
            {
                "kind": "duplicate_rows",
                "target": {"table": "records__order", "where": {"record_id": order}},
                "amount": {"count": 1},
            },
            *deleted,
            {
                "kind": "dangle_reference",
                "target": {
                    "table": "records__order",
                    "where": {"record_id": order},
                    "columns": ["prop__customer"],
                },
                "amount": {"count": 1},
            },
        ],
        tmp_path / "out",
        _SEED,
    )

    tables = export_dimensional_tables(bundle, order_customer_config("record_index"))

    copies = [
        row["customer_key"] for row in tables.rows["fact_order"] if row["id"] == order
    ]
    assert sorted(copies) == expected
    assert tables.unrenderable == []


# ---------------------------------------------------------------------------
# Claim 8: an fk that cannot render its id draws one notice
# ---------------------------------------------------------------------------


@pytest.mark.nonconformant_emit(
    checks=frozenset({"C10"}),
    reason="q02's customer waiter names k99, which no customer row holds: the "
    "unrecorded orphan is the subject",
)
def test_unrecorded_membership_orphan_draws_one_notice(tmp_path: Path) -> None:
    """Claim 8: q02's customer waiter hand-pointed at k99 (no record, no
    recorded key) renders the BIGINT `via: membership` fk NULL under
    `record_index` and draws exactly one notice counting 1."""
    bundle = presentation_dir(tmp_path / "bundle")
    with duckdb.connect(str(bundle / "run.duckdb")) as conn:
        conn.execute(
            "UPDATE membership__engine__queue__waiters"
            " SET member__subject__id = 'k99' WHERE member__subject__kind = 'customer'"
        )
    config = dimensional_config(
        {"customer": "record_index"},
        [
            records_dim("dim_customer", "customer", "record_index"),
            records_fact(
                "fact_queue", "engine__queue", {"customer_key": _CUSTOMER_WAITER_FK}
            ),
        ],
    )

    tables = export_dimensional_tables(bundle, config)

    assert tables.column("fact_queue", "id", "customer_key") == {
        "q01": None,
        "q02": None,
    }
    assert [_subject(n.message) for n in tables.unrenderable] == [
        "table 'fact_queue' column 'customer_key'"
    ]
    assert " 1 reference(s) " in tables.unrenderable[0].message


def test_ubigint_dangle_under_presentation_id_draws_one_notice(tmp_path: Path) -> None:
    """Claim 8: the UBIGINT variant's dangle (seed 1: o03) records no
    presentation key (a minted -1 does not fit UBIGINT), so under a
    `presentation_id` election its fk renders NULL and draws exactly one
    notice counting 1; o01 and o02 render their keys."""
    source = tmp_path / "source"
    source.mkdir()
    write_spanning_presentation_typed(source, "UBIGINT")
    bundle = run_corrupt(
        source, [dangle_order_reference("prop__customer")], tmp_path / "out", _SEED
    )

    tables = export_dimensional_tables(bundle, order_customer_config("presentation_id"))

    assert tables.column("fact_order", "id", "customer_key") == {
        "o01": 1001,
        "o02": 1002,
        "o03": None,
    }
    assert [_subject(n.message) for n in tables.unrenderable] == [
        "table 'fact_order' column 'customer_key'"
    ]
    assert " 1 reference(s) " in tables.unrenderable[0].message


def _history_fact(name: str, grain: str) -> dict[str, object]:
    """A `grain` fact over order `state__fulfilment` keyed by
    (`id`, `at`), with `customer_key` fk into `dim_customer`."""
    return {
        "name": name,
        "role": "fact",
        "source": {"grain": grain, "kind": "order", "property": "state__fulfilment"},
        "key": ["id", "at"],
        "columns": [
            {"name": "id", "from": "record_id"},
            {"name": "at", "from": "sim_time"},
            {"name": "customer_key", "fk": ORDER_CUSTOMER_FK},
        ],
    }


@pytest.mark.parametrize("grain", ["history_point", "history_interval"])
def test_history_grain_notice_counts_history_rows(tmp_path: Path, grain: str) -> None:
    """Claim 8 on a history grain: the UBIGINT variant's dangled o03 renders
    no presentation key, so a `grain` fact's `customer_key` fk is NULL on
    each of o03's history-grain rows (`NULL@20`, `placed@50`: two) and the
    one notice counts those rows, not o03's one record.

    Guards against: the history arms of `build_grain_count_sql` counting over
    `_records_query` (one per record)."""
    source = tmp_path / "source"
    source.mkdir()
    write_spanning_presentation_typed(source, "UBIGINT")
    bundle = run_corrupt(
        source, [dangle_order_reference("prop__customer")], tmp_path / "out", _SEED
    )
    config = dimensional_config(
        {"customer": "presentation_id"},
        [
            records_dim("dim_customer", "customer", "presentation_id"),
            _history_fact("fact_fulfilment", grain),
        ],
    )

    tables = export_dimensional_tables(bundle, config)

    o03 = [
        row["customer_key"]
        for row in tables.rows["fact_fulfilment"]
        if row["id"] == "o03"
    ]
    assert o03 == [None, None]
    assert [_subject(n.message) for n in tables.unrenderable] == [
        "table 'fact_fulfilment' column 'customer_key'"
    ]
    assert " 2 reference(s) " in tables.unrenderable[0].message
