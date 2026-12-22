"""One as-of rule across the four readers of a tracked property's value.

The truncated presenter, state-at (read at horizon + 1, its exclusive bound),
row-state-events and the SCD-2 version (`build_versioned_intervals_sql`, which
every type-2 table composes verbatim) read one value per record, property and
instant: the latest history row at or before the instant, `NULL` carried as
`NULL`, rows tied on record and instant resolving to the least value with a
non-`NULL` value beating `NULL` — whatever order the tied rows sit in the emit.

Kind `item`, tracked `a` and `b`; instants created=10, t1=20, m=25, t2=30.
r1 is seeded a='p', b=NULL; at t1 it has `a` tied {'y', 'x'} and `b` tied
{NULL, 'q'}; at t2 `a` is written NULL. r2 is conformant: seeded a='m', b='n',
`a`='k' at m.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
from _support.conformant import assert_conformant
from _support.emit_rows import history_row, structural_row
from _support.sidecar_builder import (
    OriginDecl,
    TypeDecl,
    prop_column,
    write_emit,
)

from fabulexa_forge.derivations.row_state_events import build_row_state_events_sql
from fabulexa_forge.derivations.state_at import (
    build_state_at_end_sql,
    build_state_at_sql,
)
from fabulexa_forge.derivations.truncated_tape import build_truncated_records_sql
from fabulexa_forge.derivations.versioned_intervals import (
    build_versioned_intervals_sql,
)
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.reader.emit import Emit

pytestmark = pytest.mark.nonconformant_emit(
    checks={"C22"},
    reason="r1's rows on `a` and `b` tie at t1: how each reader breaks a tie is "
    "the subject",
)

_KIND = "item"
_PROPS = frozenset({"a", "b"})
_FORK = "trunk"
_CREATED, _T1, _M, _T2 = 10, 20, 25, 30
_INSTANTS = (_CREATED, _T1, _M, _T2)

_ITEM = TypeDecl(
    name=_KIND,
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(
        prop_column(
            "prop__a",
            "VARCHAR",
            history_tracked=True,
            temporal_class="tracked",
            may_be_emptied=True,
        ),
        prop_column(
            "prop__b", "VARCHAR", history_tracked=True, temporal_class="tracked"
        ),
    ),
)

_SEEDS = [
    history_row(_KIND, "r1", "a", _CREATED, "p"),
    history_row(_KIND, "r1", "b", _CREATED, None),
    history_row(_KIND, "r2", "a", _CREATED, "m"),
    history_row(_KIND, "r2", "b", _CREATED, "n"),
]
_R2_AT_M = history_row(_KIND, "r2", "a", _M, "k")
_TIED = [
    history_row(_KIND, "r1", "a", _T1, "y"),
    history_row(_KIND, "r1", "a", _T1, "x"),
    history_row(_KIND, "r1", "b", _T1, None),
    history_row(_KIND, "r1", "b", _T1, "q"),
]
_R1_NULL_AT_T2 = history_row(_KIND, "r1", "a", _T2, None)
#: The twin's r1 at t1: each tie replaced by the value the as-of rule picks.
_UNTIED = [
    history_row(_KIND, "r1", "a", _T1, "x"),
    history_row(_KIND, "r1", "b", _T1, "q"),
]

#: The tied rows in each insertion order the readers must not depend on.
_ORDERS = {"as_written": _TIED, "reversed": _TIED[::-1]}

AB = tuple[object, object]


@dataclass(frozen=True)
class Readings:
    """Every reader's (prop__a, prop__b) answers on one emit.

    Attributes:
        truncated: (record_id, t) -> the truncated presenter at t.
        state_at: (record_id, t) -> state-at at t + 1.
        state_at_end: record_id -> state-at's end-of-tape entry point.
        versions: (record_id, version_start) -> the SCD-2 version.
        after_images: (record_id, event_sim_time) -> row-state-events'
            after-image on each `c` / `u` event.
    """

    truncated: dict[tuple[str, int], AB]
    state_at: dict[tuple[str, int], AB]
    state_at_end: dict[str, AB]
    versions: dict[tuple[str, int], AB]
    after_images: dict[tuple[str, int], AB]


def _write(
    emit_dir: Path,
    history: list[dict[str, object]],
    r1_props: AB,
    r1_last_mutation: int,
) -> Path:
    """Write the item emit with the given history and r1's current values."""
    write_emit(
        emit_dir,
        types=[_ITEM],
        rows={
            "records__item": [
                {
                    **structural_row(
                        "r1", 0, _CREATED, r1_last_mutation, "listed", None
                    ),
                    "prop__a": r1_props[0],
                    "prop__b": r1_props[1],
                },
                {
                    **structural_row("r2", 1, _CREATED, _M, "listed", None),
                    "prop__a": "k",
                    "prop__b": "n",
                },
            ],
            "history": history,
        },
        branches=[
            {"fork_path": _FORK, "parent": None, "slice_at": 1000, "replication": ""}
        ],
    )
    return emit_dir


def write_tied_emit(emit_dir: Path, tied: list[dict[str, object]]) -> Path:
    """The doc's tied emit, its tied rows written in the given insertion order.

    Deliberately non-conformant: the contract gives one history row per record,
    property and instant, and r1 carries two on `a` and two on `b` at t1 (C22).
    r1's `a` also takes a non-NULL -> NULL write at t2, which its
    `may_be_emptied` allows.
    """
    return _write(
        emit_dir, [*_SEEDS, *tied, _R2_AT_M, _R1_NULL_AT_T2], (None, "q"), _T2
    )


def write_twin_emit(emit_dir: Path) -> Path:
    """The tied emit's conformant twin: r1's ties untied, the t2 NULL row gone."""
    return _write(emit_dir, [*_SEEDS, *_UNTIED, _R2_AT_M], ("x", "q"), _T1)


def _ab(emit: Emit, sql: str) -> dict[str, AB]:
    """record_id -> (prop__a, prop__b) of a one-row-per-record SELECT."""
    rows = emit.query(f'SELECT "record_id", "prop__a", "prop__b" FROM ({sql})', ())
    return {str(row[0]): (row[1], row[2]) for row in rows}


def _ab_by_time(emit: Emit, sql: str, time_column: str) -> dict[tuple[str, int], AB]:
    """(record_id, time) -> (prop__a, prop__b) of a per-record-per-time SELECT."""
    rows = emit.query(
        f'SELECT "record_id", "{time_column}", "prop__a", "prop__b" FROM ({sql})',
        (),
    )
    return {(str(row[0]), int(row[1])): (row[2], row[3]) for row in rows}


def read_all(emit_dir: Path) -> Readings:
    """Read every reader's answers on the emit at emit_dir."""
    truncated: dict[tuple[str, int], AB] = {}
    state_at: dict[tuple[str, int], AB] = {}
    with open_emit(emit_dir) as emit:
        sidecar = emit.sidecar
        for t in _INSTANTS:
            presented = build_truncated_records_sql(sidecar, _FORK, _KIND, t)
            for record_id, ab in _ab(emit, presented).items():
                truncated[(record_id, t)] = ab
            at = build_state_at_sql(
                sidecar, _FORK, _KIND, _PROPS, t + 1, ordered=True, record_identity=()
            )
            for record_id, ab in _ab(emit, at).items():
                state_at[(record_id, t)] = ab
        end = _ab(
            emit,
            build_state_at_end_sql(
                sidecar, _FORK, _KIND, _PROPS, record_identity=(), index_cells=False
            ),
        )
        versions = _ab_by_time(
            emit,
            build_versioned_intervals_sql(
                sidecar, _FORK, _KIND, _PROPS, {}, reconcile_at=None
            ),
            "version_start",
        )
        events = build_row_state_events_sql(
            sidecar,
            _FORK,
            _KIND,
            _PROPS,
            _PROPS,
            ordered=True,
            with_row_ordinal=False,
            record_identity=(),
            reconcile=None,
            selection=None,
            kept_keys={},
        )
        after_images = _ab_by_time(
            emit,
            f"SELECT * FROM ({events}) WHERE \"op\" IN ('c', 'u')",
            "event_sim_time",
        )
    return Readings(truncated, state_at, end, versions, after_images)


def record_readings(readings: Readings, record_id: str) -> Readings:
    """The readings restricted to one record."""
    return Readings(
        truncated={k: v for k, v in readings.truncated.items() if k[0] == record_id},
        state_at={k: v for k, v in readings.state_at.items() if k[0] == record_id},
        state_at_end={k: v for k, v in readings.state_at_end.items() if k == record_id},
        versions={k: v for k, v in readings.versions.items() if k[0] == record_id},
        after_images={
            k: v for k, v in readings.after_images.items() if k[0] == record_id
        },
    )


@pytest.fixture(params=sorted(_ORDERS))
def tied(request: pytest.FixtureRequest, tmp_path: Path) -> Readings:
    """The readers' answers on the tied emit, in each insertion order."""
    return read_all(write_tied_emit(tmp_path, _ORDERS[request.param]))


def test_tied_property_reads_least_value(tied: Readings) -> None:
    """Claim 1: truncated at t1 and state-at at t1 + 1 give r1 `a` = least tied."""
    assert tied.truncated[("r1", _T1)][0] == "x"
    assert tied.state_at[("r1", _T1)][0] == "x"


def test_non_null_beats_null_in_a_tie(tied: Readings) -> None:
    """Claim 2: r1 `b` at t1 is the non-NULL tied value in all four readers."""
    assert tied.state_at[("r1", _T1)][1] == "q"
    assert tied.truncated[("r1", _T1)][1] == "q"
    assert tied.after_images[("r1", _T1)][1] == "q"
    assert tied.versions[("r1", _T1)][1] == "q"


def test_null_history_row_is_carried_as_null(tied: Readings) -> None:
    """Claim 3: r1 `a` is NULL at t2 in all four; its t2 version carries NULL."""
    assert tied.state_at[("r1", _T2)][0] is None
    assert tied.truncated[("r1", _T2)][0] is None
    assert tied.after_images[("r1", _T2)][0] is None
    assert tied.versions[("r1", _T2)][0] is None


@pytest.mark.parametrize("t", [_T1, _M, _T2])
@pytest.mark.parametrize("record_id", ["r1", "r2"])
def test_state_at_after_t_equals_truncated_at_t(
    tied: Readings, record_id: str, t: int
) -> None:
    """Claim 4: state-at at t + 1 equals the truncated presenter at t."""
    assert tied.state_at[(record_id, t)] == tied.truncated[(record_id, t)]


def test_scd2_versions_equal_truncated_and_state_at_end(tied: Readings) -> None:
    """Claim 5: each version equals the truncated presenter at its start;
    each record's last version equals state-at's end-of-tape entry point."""
    for key, ab in tied.versions.items():
        assert ab == tied.truncated[key], key
    last_starts = {
        record_id: max(start for rid, start in tied.versions if rid == record_id)
        for record_id, _ in tied.versions
    }
    assert {
        record_id: tied.versions[(record_id, start)]
        for record_id, start in last_starts.items()
    } == tied.state_at_end


def test_after_images_equal_scd2_versions(tied: Readings) -> None:
    """Claim 6: with projection and change scope {a, b}, each `c` / `u`
    after-image equals the SCD-2 version starting at that instant."""
    assert tied.after_images == tied.versions


def test_answers_identical_across_insertion_orders(tmp_path: Path) -> None:
    """Claim 7: every reader's answers are identical in both insertion orders."""
    readings = []
    for order, tied_rows in _ORDERS.items():
        emit_dir = tmp_path / order
        emit_dir.mkdir()
        readings.append(read_all(write_tied_emit(emit_dir, tied_rows)))
    assert readings[0] == readings[1]


def test_conformant_record_reads_as_on_the_twin(tied: Readings, tmp_path: Path) -> None:
    """Claim 8: r2's answers equal r2's on the conformant twin."""
    twin_dir = tmp_path / "twin"
    twin_dir.mkdir()
    write_twin_emit(twin_dir)
    assert_conformant(twin_dir)
    assert record_readings(tied, "r2") == record_readings(read_all(twin_dir), "r2")
