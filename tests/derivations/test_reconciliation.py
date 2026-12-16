"""The tape's-end reconciliation in the derivations (design doc
`docs/architecture/derivations.md` § The tape's end and reconciliation;
the S5 design's Decisions 10, 23; sprint decisions 6, 15).

The disagreement relation (`build_tape_end_disagreement_sql`), the fold's
closing `r` (`build_row_state_events_sql(..., reconcile=...)`) and the
versioned intervals' closing versions
(`build_versioned_intervals_sql(..., reconcile_at=...)`), over the
spanning fixture's tape's-end bundles (`_tape_end_bundles`, `slice_at` 100),
hand-edited copies of them (`hand_edited`), and one small `write_fold_emit`
emit for the instant a deactivation shares with `slice_at`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from _support.copy_order import write_reversed_twin
from _support.corrupt_runs import hand_edited
from _support.emit_rows import history_row
from _support.golden import assert_matches_golden_dir
from _support.spanning import write_spanning_rejoin

from fabulexa_forge.derivations.row_state_events import (
    EVENT_CLASS_RECONCILE,
    TapeEndReconciliation,
    build_records_row_ordinal_sql,
    build_row_state_events_sql,
    fold_row_column_names,
)
from fabulexa_forge.derivations.tape_end import build_tape_end_disagreement_sql
from fabulexa_forge.derivations.versioned_intervals import (
    build_versioned_intervals_sql,
    build_versions_per_row_sql,
)
from fabulexa_forge.errors import ExportError
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import SidecarStructureError
from fabulexa_forge.reader.records_columns import PROP_PREFIX

from ._fold_emits import STATUS_SCORE, fold_type, record_row, write_fold_emit
from ._tape_end_bundles import (
    MUTATED_CELL,
    SLICE_AT,
    STATE,
    STATE_COLUMN,
    state_at_o01,
    write_tape_end_bundles,
)
from .test_fold_sql_golden import FOLD_SQL_GOLDEN_DIR, kind_properties

VERSIONS_GOLDEN_DIR = Path(__file__).parent / "golden" / "versioned_intervals"
"""The per-record versioned-intervals texts captured before `reconcile_at`
(3b65eba's code, every tracked property of each spanning kind), one directory
per world."""

if TYPE_CHECKING:
    from fabulexa_forge.reader.sidecar import Sidecar

pytestmark = pytest.mark.conformant_emits

_O01 = " WHERE \"record_id\" = 'o01'"
_O01_RUN = (
    " WHERE \"kind\" = 'order' AND \"record_id\" = 'o01'"
    " AND \"property\" = 'run__fulfilment'"
)
_Q02 = " WHERE \"record_id\" = 'q02'"

_HAND_EDITS: dict[str, tuple[str, tuple[str, ...]]] = {
    "typed_equal": (
        "clean",
        (f'UPDATE "history" SET "value" = \'01\'{_O01_RUN}',),
    ),
    "uncastable": (
        "clean",
        (
            f'UPDATE "history" SET "value" = \'x\'{_O01_RUN}',
            f'UPDATE "records__order" SET "prop__run__fulfilment" = NULL{_O01}',
        ),
    ),
    "head_kind": (
        "clean",
        (f'UPDATE "records__engine__queue" SET "ref_kind__head" = \'order\'{_Q02}',),
    ),
    "head_id": (
        "clean",
        (f'UPDATE "records__engine__queue" SET "prop__head" = \'k01\'{_Q02}',),
    ),
    "collided_other": (
        "collided",
        (f'UPDATE "records__order" SET "{STATE_COLUMN}" = \'dispatched\'{_O01}',),
    ),
}
"""Hand-edited bundle -> (the bundle it copies, its statements).
`typed_equal`: o01's BIGINT `run__fulfilment` series (`1@5`) reads `01`,
equal to the cell 1 as BIGINT, not as text. `uncastable`: that series reads
`x` (no BIGINT) and the cell is NULL. `head_kind` / `head_id`: engine queue
q02's any-kind `head` cell (`customer`, `k02`, as its series ends) names
another kind / id. `collided_other`: `collided` with o01's cell set to the
tied value the as-of rule does not pick."""

_SPANNING_BUNDLES = (
    "null",
    "mutated",
    "dropped_tail",
    "post_slice",
    "at_slice",
    "collided",
    "copied_null",
    "tail_past_slice",
    "phantom",
    "k01_mutated",
    "k01_at_slice_mutated",
    "k01_copy_differs",
)

_ORDER_ROW_ONE = [("o01", 1)]
"""The disagreement relation naming o01's one records row."""


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The clean spanning fixture and its rejoin variant, the tape's-end
    bundles, the `_HAND_EDITS` bundles and `copied_null`'s physically
    reversed twin."""
    root = tmp_path_factory.mktemp("reconciliation")
    written = write_tape_end_bundles(root, _SPANNING_BUNDLES)
    rejoin = root / "rejoin"
    rejoin.mkdir()
    write_spanning_rejoin(rejoin)
    written["rejoin"] = rejoin
    for name, (source, statements) in _HAND_EDITS.items():
        written[name] = hand_edited(written[source], root / name, statements)
    written["copied_null_reversed"] = write_reversed_twin(
        written["copied_null"], root / "copied_null_reversed", ["records__order"]
    )
    return written


def tracked_properties(sidecar: Sidecar, kind: str) -> list[str]:
    """Every history-tracked property of `kind`, bare, in sidecar order."""
    return [
        col.name[len(PROP_PREFIX) :]
        for col in sidecar.columns(f"records__{kind}")
        if col.name.startswith(PROP_PREFIX) and col.history_tracked is True
    ]


def disagreeing(emit_dir: Path, kind: str) -> list[tuple[Any, ...]]:
    """The disagreement relation of `kind` at `SLICE_AT` over every tracked
    property, its rows sorted."""
    with open_emit(emit_dir) as emit:
        sql = build_tape_end_disagreement_sql(
            emit.sidecar,
            "trunk",
            kind,
            tracked_properties(emit.sidecar, kind),
            SLICE_AT,
            kept_keys={},
        )
        return sorted(emit.query(sql, ()))


def fold_rows(
    emit_dir: Path,
    kind: str,
    properties: frozenset[str],
    reconcile: TapeEndReconciliation | None,
    *,
    record_identity: tuple[str, ...] = (),
    change_scope: frozenset[str] | None = None,
) -> list[dict[str, Any]]:
    """The ordered fold of `kind`, `row_ordinal` appended, each row by column
    name. `change_scope` None is every property of the kind."""
    with open_emit(emit_dir) as emit:
        sql = build_row_state_events_sql(
            emit.sidecar,
            "trunk",
            kind,
            properties,
            kind_properties(emit.sidecar, kind)
            if change_scope is None
            else change_scope,
            ordered=True,
            with_row_ordinal=True,
            record_identity=record_identity,
            reconcile=reconcile,
            selection=None,
            kept_keys={},
        )
        names = [
            *fold_row_column_names(emit.sidecar, kind, properties, record_identity),
            "row_ordinal",
        ]
        return [dict(zip(names, row, strict=True)) for row in emit.query(sql, ())]


def r_events(rows: list[dict[str, Any]]) -> list[tuple[object, ...]]:
    """The fold's `r` events: (record_id, event_sim_time, event_class,
    tie_ordinal, row_ordinal), fold order."""
    return [
        (
            row["record_id"],
            row["event_sim_time"],
            row["event_class"],
            row["tie_ordinal"],
            row["row_ordinal"],
        )
        for row in rows
        if row["op"] == "r"
    ]


_TIER_ONE = TapeEndReconciliation(SLICE_AT, live_rows_only=False)

_FOLD_ORDER = (
    "event_sim_time",
    "event_class",
    "record_id",
    "row_ordinal",
    "tie_ordinal",
)
"""The fold's declared ORDER BY keys."""


# ---------------------------------------------------------------------------
# The disagreement relation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bundle", ["null", "mutated", "dropped_tail"])
def test_names_exactly_the_disagreeing_row(
    bundles: dict[str, Path], bundle: str
) -> None:
    """A nulled or mutated o01 cell, or o01's series losing its tail
    (`delivered@60`: the as-of is `dispatched`), names o01 alone."""
    assert disagreeing(bundles[bundle], "order") == _ORDER_ROW_ONE


def test_compares_typed_not_text(bundles: dict[str, Path]) -> None:
    """`01` cast to BIGINT equals the cell 1: no disagreement, though the
    texts differ (Decision 10)."""
    assert disagreeing(bundles["typed_equal"], "order") == []


def test_uncastable_history_value_disagrees(bundles: dict[str, Path]) -> None:
    """A non-NULL as-of the declared type cannot read disagrees, even with a
    NULL cell (Decision 10)."""
    assert disagreeing(bundles["uncastable"], "order") == _ORDER_ROW_ONE


def test_history_row_at_slice_at_is_read(bundles: dict[str, Path]) -> None:
    """`delivered` moved onto 100 is the as-of at `slice_at` inclusive: it
    agrees with the cell."""
    assert disagreeing(bundles["at_slice"], "order") == []


def test_history_row_past_slice_at_is_not_read(bundles: dict[str, Path]) -> None:
    """`dispatched` moved to 110 lies past the tape's end: the as-of at 100
    stays `delivered@60`, which agrees with the cell."""
    assert disagreeing(bundles["post_slice"], "order") == []


@pytest.mark.parametrize("bundle", ["head_kind", "head_id"])
def test_any_kind_pair_compares_kind_and_id(
    bundles: dict[str, Path], bundle: str
) -> None:
    """q02's `head` series ends `customer:k02`; a cell pair differing in its
    kind alone, or its id alone, disagrees."""
    assert disagreeing(bundles[bundle], "engine__queue") == [("q02", 1)]


@pytest.mark.parametrize("bundle", ["clean", "rejoin"])
def test_clean_fixtures_name_no_row(bundles: dict[str, Path], bundle: str) -> None:
    """On the clean spanning fixture and its rejoin variant every kind's
    relation is empty (Claim 2, S5)."""
    with open_emit(bundles[bundle]) as emit:
        kinds = emit.sidecar.record_kinds()
    assert {
        kind: disagreeing(bundles[bundle], kind) for kind in kinds
    } == dict.fromkeys(kinds, [])


def test_tie_winner_equals_state_at(bundles: dict[str, Path]) -> None:
    """o01's `dispatched` and `delivered` tie at 30: the relation's winner is
    state-at's (`delivered`, the least value), so the cell holding it agrees
    and the cell holding the other tied value disagrees (sprint decision 15)."""
    assert state_at_o01(bundles["collided"], STATE, SLICE_AT) == "delivered"
    assert disagreeing(bundles["collided"], "order") == []
    assert disagreeing(bundles["collided_other"], "order") == _ORDER_ROW_ONE


def test_untracked_property_raises(bundles: dict[str, Path]) -> None:
    """`customer` is not a history-tracked property of `order`: the relation
    refuses it rather than comparing a cell with no series."""
    with (
        open_emit(bundles["clean"]) as emit,
        pytest.raises(ExportError, match=r"\['customer'\] are not history-tracked"),
    ):
        build_tape_end_disagreement_sql(
            emit.sidecar, "trunk", "order", ["customer"], SLICE_AT, kept_keys={}
        )


def _redeclare_run_fulfilment(clean: Path, emit_dir: Path, sql_type: str) -> None:
    """Copy `clean` to `emit_dir`, its sidecar declaring `order`'s tracked
    `run__fulfilment` as `sql_type`."""
    hand_edited(clean, emit_dir, ())
    sidecar_path = emit_dir / "base.json"
    sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
    (order,) = [t for t in sidecar["tables"] if t["name"] == "records__order"]
    (column,) = [c for c in order["columns"] if c["name"] == "prop__run__fulfilment"]
    column["type"] = sql_type
    sidecar_path.write_text(json.dumps(sidecar), encoding="utf-8")


def test_as_of_value_casts_to_any_declared_type(
    bundles: dict[str, Path], tmp_path: Path
) -> None:
    """A tracked property declared BLOB is compared under that type: the as-of
    value is TRY_CAST to it."""
    emit_dir = tmp_path / "blob_typed"
    _redeclare_run_fulfilment(bundles["clean"], emit_dir, "BLOB")
    with open_emit(emit_dir) as emit:
        sql = build_tape_end_disagreement_sql(
            emit.sidecar, "trunk", "order", ["run__fulfilment"], SLICE_AT, kept_keys={}
        )
    assert "TRY_CAST(" in sql
    assert " AS BLOB)" in sql


def test_declared_type_that_is_no_type_name_raises(
    bundles: dict[str, Path], tmp_path: Path
) -> None:
    """A tracked property whose declared type is not a type name raises
    SidecarStructureError naming it: nothing is spliced."""
    emit_dir = tmp_path / "injected"
    _redeclare_run_fulfilment(bundles["clean"], emit_dir, "BIGINT) FROM x --")
    with (
        open_emit(emit_dir) as emit,
        pytest.raises(SidecarStructureError, match=r"'BIGINT\) FROM x --'"),
    ):
        build_tape_end_disagreement_sql(
            emit.sidecar, "trunk", "order", ["run__fulfilment"], SLICE_AT, kept_keys={}
        )


# ---------------------------------------------------------------------------
# The fold's closing r
# ---------------------------------------------------------------------------


def test_r_carries_the_rows_cells(bundles: dict[str, Path]) -> None:
    """The `null` bundle's fold ends with one `r` for o01 at `slice_at`,
    class 3, tie 1, whose after-image is o01's records cells (its state NULL,
    not the carried `delivered`), cast to codec VARCHAR."""
    with open_emit(bundles["null"]) as emit:
        properties = kind_properties(emit.sidecar, "order")
    rows = fold_rows(bundles["null"], "order", properties, _TIER_ONE)
    assert r_events(rows) == [("o01", SLICE_AT, EVENT_CLASS_RECONCILE, 1, 1)]
    assert rows[-1] == {
        "record_id": "o01",
        "event_sim_time": SLICE_AT,
        "event_class": EVENT_CLASS_RECONCILE,
        "op": "r",
        "tie_ordinal": 1,
        STATE_COLUMN: None,
        "prop__run__fulfilment": "1",
        "prop__entered__fulfilment": "60",
        "prop__customer": "k01",
        "prop__courier": "r01",
        "row_ordinal": 1,
    }


@pytest.mark.parametrize(
    "properties",
    [frozenset(), frozenset({"customer"}), frozenset({STATE, "run__fulfilment"})],
)
@pytest.mark.parametrize("record_identity", [(), ("record_index", "origin")])
def test_r_set_independent_of_projection_and_identity(
    bundles: dict[str, Path],
    properties: frozenset[str],
    record_identity: tuple[str, ...],
) -> None:
    """The `r` set is o01's one `r` under every projection, the empty one
    and one with no tracked property included, and every identity."""
    rows = fold_rows(
        bundles["null"],
        "order",
        properties,
        _TIER_ONE,
        record_identity=record_identity,
    )
    assert r_events(rows) == [("o01", SLICE_AT, EVENT_CLASS_RECONCILE, 1, 1)]


def test_reconcile_none_is_the_captured_fold(bundles: dict[str, Path]) -> None:
    """`reconcile=None` composes no `r`: the fold text equals its golden
    captured before this parameter, byte for byte."""
    with open_emit(bundles["clean"]) as emit:
        properties = kind_properties(emit.sidecar, "order")
        sql = build_row_state_events_sql(
            emit.sidecar,
            "trunk",
            "order",
            properties,
            properties,
            ordered=True,
            with_row_ordinal=False,
            record_identity=(),
            reconcile=None,
            selection=None,
            kept_keys={},
        )
    golden = FOLD_SQL_GOLDEN_DIR / "spanning" / "row_state_events__order.sql"
    assert f"{sql}\n" == golden.read_text(encoding="utf-8")


@pytest.mark.parametrize("change_scope", [None, frozenset({STATE})])
def test_copies_reconcile_in_one_order(
    bundles: dict[str, Path], change_scope: frozenset[str] | None
) -> None:
    """o01's two copies each disagree with the as-of (`dispatched`), one
    with its NULL cell, one with `delivered`: two `r`, ordered by
    row_ordinal (the NULL cell sorts first in the content numbering), the
    same across two runs and a reversed physical records order, and the
    whole fold in its declared order, copies by row_ordinal, under either
    change scope (sprint decision 6)."""
    runs = [
        fold_rows(
            bundles[bundle],
            "order",
            frozenset({STATE}),
            _TIER_ONE,
            change_scope=change_scope,
        )
        for bundle in ("copied_null", "copied_null", "copied_null_reversed")
    ]
    assert runs[0] == runs[1] == runs[2]
    keys = [tuple(row[name] for name in _FOLD_ORDER) for row in runs[0]]
    assert keys == sorted(keys)
    assert [
        (row["row_ordinal"], row[STATE_COLUMN]) for row in runs[0] if row["op"] == "r"
    ] == [(1, None), (2, "delivered")]


# ---------------------------------------------------------------------------
# The deactivated row: d then r at one instant; live_rows_only
# ---------------------------------------------------------------------------

_FOLD_SLICE_AT = 9999
"""`write_fold_emit`'s trunk `slice_at`."""


@pytest.fixture
def deactivated_at_slice(tmp_path: Path) -> Path:
    """`item` r1, deactivated at `slice_at`, and live r2, each with a
    `status` cell (`z`, `y`) its series (`a@0`, `b@0`) never held."""
    return write_fold_emit(
        tmp_path,
        fold_type("item", STATUS_SCORE),
        [
            record_row(
                "r1",
                created=0,
                last_mutation=_FOLD_SLICE_AT,
                record_index=0,
                props={"status": "z", "score": "5"},
                active=False,
                deactivated_at=_FOLD_SLICE_AT,
            ),
            record_row(
                "r2",
                created=0,
                last_mutation=0,
                record_index=1,
                props={"status": "y", "score": "6"},
            ),
        ],
        [
            history_row("item", "r1", "status", 0, "a"),
            history_row("item", "r2", "status", 0, "b"),
        ],
    )


_CELLS_DISAGREE = pytest.mark.nonconformant_emit(
    checks=frozenset({"C6"}),
    reason="each records status cell disagrees with its history series: the "
    "disagreement the closing reconciliation reconciles",
)


@_CELLS_DISAGREE
def test_r_sorts_after_d_at_the_same_instant(deactivated_at_slice: Path) -> None:
    """r1's `d` and `r` share `slice_at`: the `r` (class 3) follows the `d`."""
    rows = fold_rows(
        deactivated_at_slice,
        "item",
        frozenset({"status"}),
        TapeEndReconciliation(_FOLD_SLICE_AT, live_rows_only=False),
    )
    assert [
        (row["op"], row["event_sim_time"], row["prop__status"])
        for row in rows
        if row["record_id"] == "r1"
    ] == [("c", 0, "a"), ("d", _FOLD_SLICE_AT, None), ("r", _FOLD_SLICE_AT, "z")]


@_CELLS_DISAGREE
@pytest.mark.parametrize(
    ("live_rows_only", "reconciled"), [(False, ["r1", "r2"]), (True, ["r2"])]
)
def test_live_rows_only_drops_the_deactivated_rows_r(
    deactivated_at_slice: Path, live_rows_only: bool, reconciled: list[str]
) -> None:
    """Every disagreeing row reconciles; under `live_rows_only` the
    deactivated r1 does not."""
    rows = fold_rows(
        deactivated_at_slice,
        "item",
        frozenset({"status"}),
        TapeEndReconciliation(_FOLD_SLICE_AT, live_rows_only=live_rows_only),
    )
    assert [event[0] for event in r_events(rows)] == reconciled


# ---------------------------------------------------------------------------
# The closing versions (Decision 23)
# ---------------------------------------------------------------------------


def versions(
    emit_dir: Path, kind: str, reconcile_at: int | None
) -> list[tuple[Any, ...]]:
    """`kind`'s versioned intervals over every tracked property, its order."""
    with open_emit(emit_dir) as emit:
        sql = build_versioned_intervals_sql(
            emit.sidecar,
            "trunk",
            kind,
            frozenset(tracked_properties(emit.sidecar, kind)),
            {},
            reconcile_at=reconcile_at,
        )
        return emit.query(sql, ())


def record_versions(emit_dir: Path, kind: str, record_id: str) -> list[tuple[Any, ...]]:
    """`record_id`'s versions at `SLICE_AT`, record_id dropped: (version_start,
    version_end, tie_ordinal, row_ordinal, then prop__<p> in sidecar order)."""
    return [
        row[1:] for row in versions(emit_dir, kind, SLICE_AT) if row[0] == record_id
    ]


def test_mutated_cell_closes_the_last_version(bundles: dict[str, Path]) -> None:
    """k01's `lost` cell against its as-of `gold`: `gold` from 40 ends at
    100 and a closing version carries the cell from 100, open-ended (k01's
    `run__loyalty` agrees and carries on)."""
    assert record_versions(bundles["k01_mutated"], "customer", "k01") == [
        (0, 40, 1, 1, "member", "1"),
        (40, SLICE_AT, 1, 1, "gold", "1"),
        (SLICE_AT, None, 1, 1, MUTATED_CELL, "1"),
    ]


def test_version_starting_at_the_tapes_end_is_followed(
    bundles: dict[str, Path],
) -> None:
    """`gold` moved onto 100 starts a version at the tape's end; the closing
    version follows it at the next tie_ordinal, so `gold` is zero-length."""
    assert record_versions(bundles["k01_at_slice_mutated"], "customer", "k01") == [
        (0, SLICE_AT, 1, 1, "member", "1"),
        (SLICE_AT, SLICE_AT, 1, 1, "gold", "1"),
        (SLICE_AT, None, 2, 1, MUTATED_CELL, "1"),
    ]


def test_post_slice_history_row_ends_the_closing_version(
    bundles: dict[str, Path],
) -> None:
    """`delivered` moved to 110: the as-of at 100 is `dispatched`, the cell
    `delivered`, so the closing version runs from 100 to 110, where the
    post-slice version starts (the latest version's value is the cell's: a
    comparison with the last version would close nothing)."""
    assert record_versions(bundles["tail_past_slice"], "order", "o01") == [
        (5, 30, 1, 1, "placed", "1"),
        (30, SLICE_AT, 1, 1, "dispatched", "1"),
        (SLICE_AT, 110, 1, 1, "delivered", "1"),
        (110, None, 1, 1, "delivered", "1"),
    ]


def test_phantom_gets_the_closing_version_alone(bundles: dict[str, Path]) -> None:
    """The `insert_rows` phantom has no `history` row, so no version: its
    one row is the closing version, carrying o01's cloned cells."""
    with open_emit(bundles["clean"]) as emit:
        clean_ids = {
            row[0] for row in emit.query('SELECT "record_id" FROM "records__order"', ())
        }
    phantom_rows = [
        row
        for row in versions(bundles["phantom"], "order", SLICE_AT)
        if row[0] not in clean_ids
    ]
    assert [row[1:] for row in phantom_rows] == [
        (SLICE_AT, None, 1, 1, "delivered", "1")
    ]


def test_closing_version_on_the_differing_copy_only(
    bundles: dict[str, Path],
) -> None:
    """k01's copy holding `lost` closes at 100; the original, agreeing with
    its as-of `gold`, carries its versions unclosed. Copies are keyed by
    row_ordinal (the original's `gold` cell sorts first)."""
    assert record_versions(bundles["k01_copy_differs"], "customer", "k01") == [
        (0, 40, 1, 1, "member", "1"),
        (0, 40, 1, 2, "member", "1"),
        (40, None, 1, 1, "gold", "1"),
        (40, SLICE_AT, 1, 2, "gold", "1"),
        (SLICE_AT, None, 1, 2, MUTATED_CELL, "1"),
    ]


def test_reconcile_at_none_is_the_captured_text(bundles: dict[str, Path]) -> None:
    """`reconcile_at=None` composes the per-record relation: every tracked
    kind's text equals its golden captured before this parameter, byte for
    byte."""
    with open_emit(bundles["clean"]) as emit:
        texts = {
            f"{kind}.sql": build_versioned_intervals_sql(
                emit.sidecar,
                "trunk",
                kind,
                frozenset(tracked_properties(emit.sidecar, kind)),
                {},
                reconcile_at=None,
            ).encode("utf-8")
            + b"\n"
            for kind in emit.sidecar.record_kinds()
            if tracked_properties(emit.sidecar, kind)
        }
    assert_matches_golden_dir(VERSIONS_GOLDEN_DIR / "spanning", texts)


@pytest.mark.parametrize("bundle", ["clean", "rejoin"])
def test_clean_fixtures_carry_no_closing_version(
    bundles: dict[str, Path], bundle: str
) -> None:
    """On the clean spanning fixture and its rejoin variant every tracked
    kind's versions at `SLICE_AT` are its per-record versions repeated on
    its records rows, nothing added (Claim 2, S5)."""
    with open_emit(bundles[bundle]) as emit:
        sidecar = emit.sidecar
        kinds = [
            kind for kind in sidecar.record_kinds() if tracked_properties(sidecar, kind)
        ]
        expected = {}
        for kind in kinds:
            props = tracked_properties(sidecar, kind)
            per_row = build_versions_per_row_sql(
                build_versioned_intervals_sql(
                    sidecar, "trunk", kind, frozenset(props), {}, reconcile_at=None
                ),
                build_records_row_ordinal_sql(sidecar, "trunk", kind, {}),
                [f"prop__{prop}" for prop in props],
            )
            expected[kind] = sorted(emit.query(per_row, ()), key=repr)
    assert len(kinds) > 1
    assert {
        kind: sorted(versions(bundles[bundle], kind, SLICE_AT), key=repr)
        for kind in kinds
    } == expected
