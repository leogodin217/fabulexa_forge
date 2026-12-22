"""Same-instant ties: the tie-ranked carry and the two folds that expand them.

The derivations doc (`docs/architecture/derivations.md` § Same-instant ties) gives the rule these tests hold: all `history` rows of one
series at one instant sort in the tie order (NULLs first, then values
descending as VARCHAR, so the as-of winner is last); an instant where some
change-scope property has k rows yields k fold sub-events and k versions,
sub-event j carrying each property's tie-order row min(j, n) and the last its
winner.

The carry unit runs `build_tracked_carry_sql` over a small builder emit; every
other test reads a corrupt run over the spanning fixture (sprint decision 11):
`collide_history` moves one history row onto its predecessor tick and
`duplicate_history_row` copies one exactly. The spanning fixture's orders are
`o01` (`placed@5, dispatched@30, delivered@60`), `o02` (`placed@25,
dispatched@30`) and `o03` (`NULL@20, placed@50`; `run__fulfilment` `0@20,
1@50`); customer `k01` is `member@0, gold@40`.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from _support.corrupt_runs import (
    collide_history,
    copy_record,
    duplicate_history_row,
    run_corrupt,
    spanning_dir,
)
from _support.emit_rows import history_row
from _support.spanning import write_spanning_rejoin

from fabulexa_forge.derivations.properties import (
    build_tracked_carry_sql,
    partition_properties,
)
from fabulexa_forge.derivations.row_state_events import (
    ROW_ORDINAL_COLUMN,
    TIE_ORDINAL_COLUMN,
    build_row_state_events_sql,
    fold_row_column_names,
)
from fabulexa_forge.derivations.state_at import build_state_at_sql
from fabulexa_forge.derivations.versioned_intervals import (
    VERSIONED_INTERVAL_COLUMNS,
    build_versioned_intervals_sql,
)
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.records_columns import PROP_PREFIX

from ._fold_emits import INTERLEAVED, fold_type, record_row, write_fold_emit

if TYPE_CHECKING:
    from collections.abc import Sequence

_FORK = "trunk"
_SEED = 1
_ORDER = "order"
_STATE = "state__fulfilment"
_RUN = "run__fulfilment"
_ORDER_SCOPE = frozenset({_STATE, _RUN})
"""The order kind's history-tracked properties."""

_BUNDLES: dict[str, list[dict[str, object]]] = {
    "collide_o01_delivered": [
        collide_history(_ORDER, "o01", _STATE, "delivered"),
    ],
    "collide_o01_dispatched": [
        collide_history(_ORDER, "o01", _STATE, "dispatched"),
    ],
    "collide_o03_placed": [collide_history(_ORDER, "o03", _STATE, "placed")],
    "collide_o03_run": [collide_history(_ORDER, "o03", _RUN, "1")],
    "collide_k01_gold": [
        collide_history("customer", "k01", "state__loyalty", "gold"),
    ],
    "duplicate_o02_dispatched": [
        duplicate_history_row(_ORDER, "o02", _STATE, "dispatched"),
    ],
    "collide_then_duplicate_o01": [
        collide_history(_ORDER, "o01", _STATE, "delivered"),
        duplicate_history_row(_ORDER, "o01", _STATE, "dispatched"),
    ],
    "copy_then_collide_o01": [
        copy_record("records__order", "o01"),
        collide_history(_ORDER, "o01", _STATE, "delivered"),
    ],
}
"""Bundle name -> the corrupt operations run over the clean spanning fixture."""


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The clean spanning fixture, its rejoin variant and every tied bundle."""
    root = tmp_path_factory.mktemp("tie_expansion")
    clean = spanning_dir(root / "clean")
    rejoin = root / "rejoin"
    rejoin.mkdir()
    write_spanning_rejoin(rejoin)
    dirs = {"clean": clean, "rejoin": rejoin}
    for name, operations in _BUNDLES.items():
        dirs[name] = run_corrupt(clean, operations, root / name, _SEED)
    return dirs


def fold(
    emit_dir: Path,
    kind: str,
    properties: frozenset[str],
    change_scope: frozenset[str],
    *,
    with_row_ordinal: bool,
) -> list[dict[str, Any]]:
    """The ordered row-state-events fold of `kind`, each row keyed by column."""
    with open_emit(emit_dir) as emit:
        names = fold_row_column_names(emit.sidecar, kind, properties, ())
        if with_row_ordinal:
            names = [*names, ROW_ORDINAL_COLUMN]
        sql = build_row_state_events_sql(
            emit.sidecar,
            _FORK,
            kind,
            properties,
            change_scope,
            ordered=True,
            with_row_ordinal=with_row_ordinal,
            record_identity=(),
            reconcile=None,
            selection=None,
            kept_keys={},
        )
        return [dict(zip(names, row, strict=True)) for row in emit.query(sql, ())]


def versions(
    emit_dir: Path, kind: str, tracked: frozenset[str]
) -> list[dict[str, Any]]:
    """The versioned intervals of `kind` over `tracked`, each row keyed by column."""
    with open_emit(emit_dir) as emit:
        prop_names = [
            col.name
            for col in emit.sidecar.columns(f"records__{kind}")
            if col.name[len(PROP_PREFIX) :] in tracked
        ]
        names = [*VERSIONED_INTERVAL_COLUMNS, *prop_names]
        sql = build_versioned_intervals_sql(
            emit.sidecar, _FORK, kind, tracked, {}, reconcile_at=None
        )
        return [dict(zip(names, row, strict=True)) for row in emit.query(sql, ())]


def kind_scopes(emit_dir: Path) -> dict[str, tuple[frozenset[str], frozenset[str]]]:
    """Per record kind: (every property, its history-tracked properties)."""
    with open_emit(emit_dir) as emit:
        sidecar = emit.sidecar
        scopes: dict[str, tuple[frozenset[str], frozenset[str]]] = {}
        for kind in sidecar.record_kinds():
            properties = frozenset(
                col.name[len(PROP_PREFIX) :]
                for col in sidecar.columns(f"records__{kind}")
                if col.name.startswith(PROP_PREFIX)
            )
            tracked, _ = partition_properties(sidecar, kind, properties)
            scopes[kind] = (properties, frozenset(tracked))
        return scopes


def events_at(
    rows: Sequence[dict[str, Any]], record_id: str, sim_time: int, *columns: str
) -> list[tuple[Any, ...]]:
    """(op, tie_ordinal, *columns) per fold row of `record_id` at `sim_time`."""
    return [
        (row["op"], row[TIE_ORDINAL_COLUMN], *(row[c] for c in columns))
        for row in rows
        if row["record_id"] == record_id and row["event_sim_time"] == sim_time
    ]


# ---------------------------------------------------------------------------
# The tie-ranked carry
# ---------------------------------------------------------------------------

_CARRY_TIE = 5
"""The carry unit's tied instant."""


def _write_carry_emit(dest: Path) -> Path:
    """One `widget` r1: `alpha` `s@0` then `b, a, NULL` at 5 (in that write
    order), `gamma` `g0@0` then one row `g1` at 5. The tie breaks the contract's
    one row per series instant (C22); alpha's cell, which the
    carry does not read, is `b`, the value C6 reads as the tie's latest."""
    return write_fold_emit(
        dest,
        fold_type("widget", INTERLEAVED),
        [
            record_row(
                "r1",
                created=0,
                last_mutation=_CARRY_TIE,
                record_index=0,
                props={"alpha": "b", "beta": "b0", "gamma": "g1"},
            )
        ],
        [
            history_row("widget", "r1", "alpha", 0, "s"),
            history_row("widget", "r1", "alpha", _CARRY_TIE, "b"),
            history_row("widget", "r1", "alpha", _CARRY_TIE, "a"),
            history_row("widget", "r1", "alpha", _CARRY_TIE, None),
            history_row("widget", "r1", "gamma", 0, "g0"),
            history_row("widget", "r1", "gamma", _CARRY_TIE, "g1"),
        ],
    )


def carried(
    emit_dir: Path, ranks: Sequence[int | None]
) -> dict[object, tuple[object, object]]:
    """Probe rank -> (alpha, gamma) carried onto a probe of r1 at the tied
    instant with that rank."""
    values = ", ".join(
        f"('r1', CAST({_CARRY_TIE} AS BIGINT),"
        f" CAST({'NULL' if rank is None else rank} AS BIGINT))"
        for rank in ranks
    )
    carry = build_tracked_carry_sql(
        _FORK,
        "widget",
        ["alpha", "gamma"],
        "_probes",
        "probe_time",
        "probe_rank",
        ["record_id", "probe_time", "probe_rank"],
    )
    sql = (
        f'WITH "_probes" AS (SELECT * FROM (VALUES {values})'
        ' AS "v"("record_id", "probe_time", "probe_rank"))'
        f" {carry}"
    )
    with open_emit(emit_dir) as emit:
        rows = emit.query(sql, ())
    return {rank: (alpha, gamma) for _, _, rank, alpha, gamma in rows}


@pytest.mark.nonconformant_emit(
    checks={"C22"},
    reason="alpha has three rows at one instant: the tie order is the subject",
)
def test_carry_reads_tie_order_row_min_j_n(tmp_path: Path) -> None:
    """§ Mechanism 2 tie order on `b, a, NULL`: NULL, `b`, `a`. A probe at
    rank j carries row min(j, n), at NULL rank the winner `a`; the one-row
    `gamma` carries its row at every rank."""
    emit_dir = _write_carry_emit(tmp_path)
    assert carried(emit_dir, [1, 2, 3, None, 5]) == {
        1: (None, "g1"),
        2: ("b", "g1"),
        3: ("a", "g1"),
        None: ("a", "g1"),
        5: ("a", "g1"),
    }


# ---------------------------------------------------------------------------
# Claim 12: a collide is two events, the last agreeing with the snapshot
# ---------------------------------------------------------------------------


def test_collide_gives_two_updates_in_tie_order(bundles: dict[str, Path]) -> None:
    """Claim 12: `dispatched@30, delivered@30` gives two `u` at 30,
    tie_ordinal 1 `dispatched` (greater as VARCHAR, so first) and 2
    `delivered`; the last after-image equals state-at just after 30."""
    emit_dir = bundles["collide_o01_delivered"]
    rows = fold(emit_dir, _ORDER, _ORDER_SCOPE, _ORDER_SCOPE, with_row_ordinal=False)
    state, run = PROP_PREFIX + _STATE, PROP_PREFIX + _RUN
    assert events_at(rows, "o01", 30, state) == [
        ("u", 1, "dispatched"),
        ("u", 2, "delivered"),
    ]
    with open_emit(emit_dir) as emit:
        snapshot = emit.query(
            f'SELECT "{state}", "{run}" FROM ('
            + build_state_at_sql(
                emit.sidecar,
                _FORK,
                _ORDER,
                _ORDER_SCOPE,
                31,
                ordered=False,
                record_identity=(),
            )
            + ") WHERE \"record_id\" = 'o01'",
            (),
        )
    assert events_at(rows, "o01", 30, state, run)[-1][2:] == snapshot[0]


@pytest.mark.parametrize(
    "projection", [frozenset({_STATE}), _ORDER_SCOPE], ids=["state", "state+run"]
)
def test_tie_outside_the_change_scope_adds_no_event(
    projection: frozenset[str], bundles: dict[str, Path]
) -> None:
    """Claim 12, Decision 19: `run__fulfilment` `1, 0` at o03's creation
    instant 20 adds no event under change scope `{state__fulfilment}`,
    projected or not (k is taken over the change scope only); a projected
    `run__fulfilment` carries its winner `0`."""
    rows = fold(
        bundles["collide_o03_run"],
        _ORDER,
        projection,
        frozenset({_STATE}),
        with_row_ordinal=False,
    )
    assert [
        (row["op"], row[TIE_ORDINAL_COLUMN], row["event_sim_time"])
        for row in rows
        if row["record_id"] == "o03"
    ] == [("c", 1, 20), ("u", 1, 50)]
    if _RUN in projection:
        assert events_at(rows, "o03", 20, PROP_PREFIX + _RUN) == [("c", 1, "0")]


# ---------------------------------------------------------------------------
# The creation instant
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("bundle", "kind", "record_id", "created", "prop", "expected"),
    [
        (
            "collide_o01_dispatched",
            _ORDER,
            "o01",
            5,
            _STATE,
            [("c", 1, "placed"), ("u", 2, "dispatched")],
        ),
        (
            "collide_o03_placed",
            _ORDER,
            "o03",
            20,
            _STATE,
            [("c", 1, None), ("u", 2, "placed")],
        ),
        (
            "collide_k01_gold",
            "customer",
            "k01",
            0,
            "state__loyalty",
            [("c", 1, "member"), ("u", 2, "gold")],
        ),
    ],
    ids=["o01-dispatched", "o03-null-placed", "k01-gold"],
)
def test_tie_at_creation_is_c_then_u(
    bundle: str,
    kind: str,
    record_id: str,
    created: int,
    prop: str,
    expected: list[tuple[Any, ...]],
    bundles: dict[str, Path],
) -> None:
    """§ Mechanism 2: at the creation instant sub-event 1 is the `c`, 2..k are
    `u`, in the tie order (NULL first; non-NULL values descending as VARCHAR,
    the least, the as-of winner, last)."""
    scope = frozenset({prop})
    rows = fold(bundles[bundle], kind, scope, scope, with_row_ordinal=False)
    assert events_at(rows, record_id, created, PROP_PREFIX + prop) == expected


# ---------------------------------------------------------------------------
# Claim 13: an exact duplicate tick is a second event
# ---------------------------------------------------------------------------


def test_exact_duplicate_tick_gives_two_equal_updates(
    bundles: dict[str, Path],
) -> None:
    """Claim 13: o02's doubled `dispatched@30` gives two `u` at 30 whose
    after-images are equal."""
    rows = fold(
        bundles["duplicate_o02_dispatched"],
        _ORDER,
        _ORDER_SCOPE,
        _ORDER_SCOPE,
        with_row_ordinal=False,
    )
    at_30 = [
        row for row in rows if row["record_id"] == "o02" and row["event_sim_time"] == 30
    ]
    assert [(row["op"], row[TIE_ORDINAL_COLUMN]) for row in at_30] == [
        ("u", 1),
        ("u", 2),
    ]
    first, second = (
        {k: v for k, v in row.items() if k != TIE_ORDINAL_COLUMN} for row in at_30
    )
    assert first == second


def test_duplicate_inside_a_collide_plays_each_copy(
    bundles: dict[str, Path],
) -> None:
    """Claim 13 inside a tie: `dispatched, dispatched, delivered` at 30 gives
    three `u`, each duplicate its own sub-event (byte-identical rows are
    interchangeable, never merged)."""
    rows = fold(
        bundles["collide_then_duplicate_o01"],
        _ORDER,
        _ORDER_SCOPE,
        _ORDER_SCOPE,
        with_row_ordinal=False,
    )
    assert events_at(rows, "o01", 30, PROP_PREFIX + _STATE) == [
        ("u", 1, "dispatched"),
        ("u", 2, "dispatched"),
        ("u", 3, "delivered"),
    ]


# ---------------------------------------------------------------------------
# Claim 14: a duplicated record's copies play their sub-events contiguously
# ---------------------------------------------------------------------------


def test_copies_play_their_sub_events_contiguously(
    bundles: dict[str, Path],
) -> None:
    """Claim 14: with o01's records row copied and the collide, the ordered
    fold at 30 reads copy 1's ties 1, 2, then copy 2's ties 1, 2."""
    rows = fold(
        bundles["copy_then_collide_o01"],
        _ORDER,
        _ORDER_SCOPE,
        _ORDER_SCOPE,
        with_row_ordinal=True,
    )
    assert [
        (row[ROW_ORDINAL_COLUMN], row[TIE_ORDINAL_COLUMN], row[PROP_PREFIX + _STATE])
        for row in rows
        if row["record_id"] == "o01" and row["event_sim_time"] == 30
    ] == [
        (1, 1, "dispatched"),
        (1, 2, "delivered"),
        (2, 1, "dispatched"),
        (2, 2, "delivered"),
    ]


# ---------------------------------------------------------------------------
# Versions
# ---------------------------------------------------------------------------


def version_tuples(
    rows: Sequence[dict[str, Any]], record_id: str
) -> list[tuple[Any, ...]]:
    """(version_start, version_end, tie_ordinal, state) per version of `record_id`."""
    return [
        (
            row["version_start"],
            row["version_end"],
            row[TIE_ORDINAL_COLUMN],
            row[PROP_PREFIX + _STATE],
        )
        for row in rows
        if row["record_id"] == record_id
    ]


def test_collide_gives_a_zero_length_version(bundles: dict[str, Path]) -> None:
    """§ Mechanism 2, Versions: `dispatched` runs 30 to 30 (tie_ordinal 1),
    then `delivered` from 30 (tie_ordinal 2); the creation instant 5, where
    both properties have one row, stays one boundary."""
    rows = versions(bundles["collide_o01_delivered"], _ORDER, _ORDER_SCOPE)
    assert version_tuples(rows, "o01") == [
        (5, 30, 1, "placed"),
        (30, 30, 1, "dispatched"),
        (30, None, 2, "delivered"),
    ]


def test_duplicate_tick_gives_a_zero_length_version_of_the_same_value(
    bundles: dict[str, Path],
) -> None:
    """§ Mechanism 2, Versions: o02's doubled `dispatched@30` is a k = 2 tie,
    a zero-length version carrying the same value."""
    rows = versions(bundles["duplicate_o02_dispatched"], _ORDER, _ORDER_SCOPE)
    assert version_tuples(rows, "o02") == [
        (25, 30, 1, "placed"),
        (30, 30, 1, "dispatched"),
        (30, None, 2, "dispatched"),
    ]


# ---------------------------------------------------------------------------
# Claim 2, S4: no conformant row is a sub-event
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("world", ["clean", "rejoin"])
def test_conformant_rows_are_all_tie_ordinal_one(
    world: str, bundles: dict[str, Path]
) -> None:
    """Claim 2, S4: on the spanning fixture and its rejoin variant every fold
    row (every kind, every property, the tracked list as change scope) and
    every version (every kind, all tracked properties) has tie_ordinal 1."""
    emit_dir = bundles[world]
    fold_ties: list[int] = []
    version_ties: list[int] = []
    for kind, (properties, tracked) in kind_scopes(emit_dir).items():
        fold_ties += [
            row[TIE_ORDINAL_COLUMN]
            for row in fold(emit_dir, kind, properties, tracked, with_row_ordinal=False)
        ]
        if tracked:
            version_ties += [
                row[TIE_ORDINAL_COLUMN] for row in versions(emit_dir, kind, tracked)
            ]
    assert fold_ties
    assert version_ties
    assert set(fold_ties) == {1}
    assert set(version_ties) == {1}
