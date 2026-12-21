"""Tests for `mistype_reference`: which cells it draws, which ids a misspelling
may take, what it writes beside the id, the checks each defect declares, and the
draws each unit spends.

The clinic world (`_write_clinic`) holds doctors whose ids each test picks, so a
test can make any candidate misspelling an id that is live, deleted, pinned or
already an orphan. Runs go through `corrupt_emit` or the CLI and are read back
from the written bundle; the states no conformant source reaches (a kind with no
records table, an unknown kind) and the RNG's use are tested at the handler.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pyarrow as pa
import pytest
from _support.corrupt_runs import (
    dangle_record_reference,
    delete_record,
    null_cell,
    run_corrupt,
    spanning_dir,
)
from _support.emit_rows import history_row, structural_row
from _support.sidecar_builder import (
    OriginDecl,
    TypeDecl,
    reference_columns,
    write_emit,
)

from fabulexa_forge._sql import quote_identifier
from fabulexa_forge.cli import main
from fabulexa_forge.config.models import MistypeReference
from fabulexa_forge.corrupters.operations.mistype_reference import (
    MistypeReferenceCorrupter,
)
from fabulexa_forge.corrupters.state import CorruptState, WorkingTable
from fabulexa_forge.reader import open_emit, validate

from .._helpers import FixedSampleRandom

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from fabulexa_forge.corrupters.impact.drafts import AppliedOperation
    from fabulexa_forge.reader.sidecar import Sidecar

    Json = dict[str, object]

_PATIENTS = "records__patient"
_DOCTORS = "records__doctor"
_DECISIONS = "records__engine__decision"
_WAITERS = "membership__engine__queue__waiters"
_ALL: Json = {"rate": 1.0}

_TYPO: Json = {"kind": "typo"}
_LOWER: Json = {"kind": "case", "form": "lower"}
_UPPER: Json = {"kind": "case", "form": "upper"}
_TRAILING: Json = {"kind": "whitespace", "where": "trailing"}


# ---------------------------------------------------------------------------
# The clinic world
# ---------------------------------------------------------------------------


def _write_clinic(
    dest: Path, doctors: Sequence[str], backups: Sequence[str], pinned: Sequence[str]
) -> Path:
    """Write a conformant emit of doctors and patients into a new directory.

    Args:
        dest: The directory to create.
        doctors: Every doctor's id, record_index order.
        backups: One patient per entry, `p1` on: the doctor its untracked
            `backup` names. Its tracked `doctor` names the first doctor.
            Patients are created 10 ns apart from 10.
        pinned: Doctor ids the sidecar pins, with or without a record.

    Returns:
        `dest`.
    """
    dest.mkdir()
    listed = (OriginDecl("listed", "listed"),)
    patients: list[dict[str, object]] = []
    history: list[dict[str, object]] = []
    for index, backup in enumerate(backups):
        record_id, created = f"p{index + 1}", 10 * (index + 1)
        patients.append(
            {
                **structural_row(record_id, index, created, created, "listed", None),
                "prop__doctor": doctors[0],
                "ref_index__doctor": 0,
                "prop__backup": backup,
                "ref_index__backup": doctors.index(backup),
            }
        )
        history.append(history_row("patient", record_id, "doctor", created, doctors[0]))
    write_emit(
        dest,
        types=(
            TypeDecl(name="doctor", role="dimension", origins=listed),
            TypeDecl(
                name="patient",
                role="dimension",
                origins=listed,
                properties=(
                    *reference_columns(
                        "doctor",
                        "doctor",
                        history_tracked=True,
                        temporal_class="tracked",
                    ),
                    *reference_columns(
                        "backup",
                        "doctor",
                        history_tracked=False,
                        temporal_class="constant",
                    ),
                ),
            ),
        ),
        rows={
            _DOCTORS: [
                structural_row(doctor, index, 0, 0, "listed", None)
                for index, doctor in enumerate(doctors)
            ],
            _PATIENTS: patients,
            "history": history,
        },
        branches=(
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": 100,
                "replication": "",
            },
        ),
        extra={
            "pinned_ids": {
                "doctor": {f"pin{index}": id_ for index, id_ in enumerate(pinned)}
            }
        }
        if pinned
        else None,
    )
    return dest


def _mistype(
    table: str,
    columns: Sequence[str],
    mutation: Json,
    amount: Json = _ALL,
    where: Mapping[str, object] | None = None,
) -> Json:
    """A mistype_reference operation as an author writes it."""
    target: Json = {"table": table, "columns": list(columns)}
    if where is not None:
        target["where"] = where
    return {
        "kind": "mistype_reference",
        "target": target,
        "amount": amount,
        "mutation": mutation,
    }


@dataclass(frozen=True)
class Edge:
    """One patient's reference: its id and its `ref_index__` sibling."""

    record_id: str | None
    record_index: int | None


def _edges(emit_dir: Path, column: str) -> dict[str, Edge]:
    """patient id -> its `column` reference, as the bundle holds it."""
    with open_emit(emit_dir) as emit:
        rows = emit.query(
            f"SELECT record_id, prop__{column}, ref_index__{column} FROM {_PATIENTS}",
            (),
        )
    return {row[0]: Edge(row[1], row[2]) for row in rows}


def _ids(emit_dir: Path, column: str) -> set[str | None]:
    """Every distinct id the patients' `column` reference holds."""
    return {edge.record_id for edge in _edges(emit_dir, column).values()}


def _defects(emit_dir: Path) -> list[Json]:
    """The defects `defects.json` records, in manifest order."""
    manifest = json.loads((emit_dir / "defects.json").read_text(encoding="utf-8"))
    defects: list[Json] = manifest["defects"]
    return defects


def _run_orphans(emit_dir: Path) -> dict[str, Json]:
    """record_id -> the orphan key the emit's last corrupt run recorded for it;
    no two entries name one id."""
    sidecar = json.loads((emit_dir / "base.json").read_text(encoding="utf-8"))
    keys = sidecar["forge_corruption"][-1].get("orphan_keys", [])
    by_id = {key["record_id"]: key for key in keys}
    assert len(by_id) == len(keys)
    return by_id


def _table_rows(emit_dir: Path) -> dict[str, list[tuple[object, ...]]]:
    """Every table's rows, stored order."""
    with open_emit(emit_dir) as emit:
        return {
            spec.name: emit.query(f"SELECT * FROM {quote_identifier(spec.name)}", ())
            for spec in emit.sidecar.tables()
        }


# ---------------------------------------------------------------------------
# The new id, its edge and its defect
# ---------------------------------------------------------------------------

_MIXED = "dR-aA01"
"""An id every `case` form changes."""


@pytest.mark.parametrize(
    ("mutation", "expected", "defect_class"),
    [
        ({"kind": "case", "form": "upper"}, "DR-AA01", "case_drift_reference"),
        ({"kind": "case", "form": "lower"}, "dr-aa01", "case_drift_reference"),
        ({"kind": "case", "form": "title"}, "Dr-Aa01", "case_drift_reference"),
        ({"kind": "case", "form": "swap"}, "Dr-Aa01", "case_drift_reference"),
        (
            {"kind": "whitespace", "where": "leading"},
            " dR-aA01",
            "whitespace_pad_reference",
        ),
        (
            {"kind": "whitespace", "where": "trailing"},
            "dR-aA01 ",
            "whitespace_pad_reference",
        ),
    ],
)
def test_case_and_whitespace_leave_a_recognisable_id(
    tmp_path: Path, mutation: Json, expected: str, defect_class: str
) -> None:
    """Both references of each patient take the one misspelling, which folds or
    strips to the id; each edge's index is the recorded one, and `history` keeps
    the right id."""
    source = _write_clinic(tmp_path / "in", [_MIXED], [_MIXED] * 2, [])

    out = run_corrupt(
        source,
        [_mistype(_PATIENTS, ["prop__doctor", "prop__backup"], mutation)],
        tmp_path / "out",
        3,
    )

    if mutation["kind"] == "case":
        assert expected.casefold() == _MIXED.casefold()
    else:
        assert expected.strip() == _MIXED
    # Doctor 0 is the only one: index 0 slips to 10, its digit struck again.
    key = {"kind": "doctor", "record_id": expected, "record_index": 10}
    assert _run_orphans(out) == {expected: key}
    for column in ("doctor", "backup"):
        assert _edges(out, column) == {
            "p1": Edge(expected, 10),
            "p2": Edge(expected, 10),
        }
    assert [(d["class"], d["orphan_key"]) for d in _defects(out)] == [
        (defect_class, key)
    ] * 4
    assert _table_rows(out)["history"] == _table_rows(source)["history"]


def test_an_any_kind_cell_is_misspelt_in_its_own_rows_kind(tmp_path: Path) -> None:
    """Decision x01 names customer k01 (index 0 of 2), x02 order o03 (index 1 of
    3): each takes its own kind's orphan, and keeps its `ref_kind__`."""
    out = run_corrupt(
        spanning_dir(tmp_path / "in"),
        [_mistype(_DECISIONS, ["prop__subject"], _UPPER)],
        tmp_path / "out",
        3,
    )

    with open_emit(out) as emit:
        subjects = emit.query(
            "SELECT record_id, ref_kind__subject, prop__subject, ref_index__subject"
            f" FROM {_DECISIONS} ORDER BY record_id",
            (),
        )
    assert [tuple(row) for row in subjects] == [
        ("x01", "customer", "K01", 10),
        ("x02", "order", "O03", 11),
    ]
    assert _run_orphans(out) == {
        "K01": {"kind": "customer", "record_id": "K01", "record_index": 10},
        "O03": {"kind": "order", "record_id": "O03", "record_index": 11},
    }


# ---------------------------------------------------------------------------
# The ids a misspelling may not take
# ---------------------------------------------------------------------------

_TARGET = "D12"
_EXCHANGES = ("1D2", "D21")
"""Every exchange of two adjacent characters of `_TARGET`."""
_HELD = (*_EXCHANGES, "d12")
"""Every `typo` exchange and the `case: lower` form of `_TARGET`."""
_STRUCK = "D122"
"""What `typo` is left with when no exchange is free."""

_DELETE_HELD: Json = {
    "kind": "delete_rows",
    "target": {"table": _DOCTORS, "where": {"record_id": list(_HELD)}},
    "amount": _ALL,
}


def _held_world(route: str, root: Path) -> tuple[Path, list[Json]]:
    """A clinic whose every patient names `_TARGET`, with `_HELD` held by
    `route`.

    Returns:
        The source emit, and the operations that run before the mistype.
    """
    patients = [_TARGET] * 3
    if route == "free":
        return _write_clinic(root / "in", [_TARGET], patients, []), []
    if route == "pinned":
        return _write_clinic(root / "in", [_TARGET], patients, _HELD), []
    source = _write_clinic(root / "in", [_TARGET, *_HELD], patients, [])
    if route == "live":
        return source, []
    if route == "deleted":
        return source, [_DELETE_HELD]
    assert route == "earlier-run"
    return run_corrupt(source, [_DELETE_HELD], root / "earlier", 1), []


_HOLDING_ROUTES = ("live", "deleted", "pinned", "earlier-run")


@pytest.mark.parametrize("seed", range(3))
@pytest.mark.parametrize("route", _HOLDING_ROUTES)
def test_typo_passes_over_every_held_id(tmp_path: Path, route: str, seed: int) -> None:
    source, before = _held_world(route, tmp_path)
    mistype = _mistype(_PATIENTS, ["prop__doctor", "prop__backup"], _TYPO)

    out = run_corrupt(source, [*before, mistype], tmp_path / "out", seed)

    assert _ids(out, "doctor") | _ids(out, "backup") == {_STRUCK}


@pytest.mark.parametrize("route", _HOLDING_ROUTES)
def test_case_changes_nothing_when_its_one_candidate_is_held(
    tmp_path: Path, route: str
) -> None:
    source, before = _held_world(route, tmp_path)

    out = run_corrupt(
        source,
        [*before, _mistype(_PATIENTS, ["prop__backup"], _LOWER)],
        tmp_path / "out",
        3,
    )

    assert _edges(out, "backup") == _edges(source, "backup")
    assert "case_drift_reference" not in {d["class"] for d in _defects(out)}


def test_the_same_candidates_are_taken_when_nothing_holds_them(tmp_path: Path) -> None:
    """The exchanges and the lower-case form the tests above hold are what the
    operation takes in a world without them."""
    source, _before = _held_world("free", tmp_path)

    typo = run_corrupt(
        source, [_mistype(_PATIENTS, ["prop__backup"], _TYPO)], tmp_path / "typo", 3
    )
    lower = run_corrupt(
        source, [_mistype(_PATIENTS, ["prop__backup"], _LOWER)], tmp_path / "lower", 3
    )

    assert _ids(typo, "backup") <= set(_EXCHANGES)
    assert _ids(lower, "backup") == {"d12"}


def test_a_sentinel_of_the_run_is_not_taken(tmp_path: Path) -> None:
    """Lower-casing `__DANGLING__0` gives the sentinel p1's dangle has minted, so
    p2 keeps its id; without the dangle p2 takes it."""
    doctor = "__DANGLING__0"
    source = _write_clinic(tmp_path / "in", [doctor], [doctor] * 2, [])
    dangle = dangle_record_reference(_PATIENTS, "p1", "prop__backup")
    mistype = _mistype(_PATIENTS, ["prop__backup"], _LOWER, where={"record_id": "p2"})

    after_dangle = run_corrupt(source, [dangle, mistype], tmp_path / "dangled", 3)
    alone = run_corrupt(source, [mistype], tmp_path / "alone", 3)

    assert _edges(after_dangle, "backup") == {
        "p1": Edge("__dangling__0", -1),
        "p2": Edge(doctor, 0),
    }
    assert [d["class"] for d in _defects(after_dangle)] == ["dangling_reference"]
    assert _edges(alone, "backup")["p2"].record_id == "__dangling__0"


def test_two_operations_meeting_on_one_id_share_its_key(tmp_path: Path) -> None:
    source = _write_clinic(tmp_path / "in", [_TARGET], [_TARGET] * 2, [])
    operations = [
        _mistype(_PATIENTS, ["prop__backup"], _LOWER, where={"record_id": patient})
        for patient in ("p1", "p2")
    ]

    out = run_corrupt(source, operations, tmp_path / "out", 3)

    key = {"kind": "doctor", "record_id": "d12", "record_index": 10}
    assert _edges(out, "backup") == {"p1": Edge("d12", 10), "p2": Edge("d12", 10)}
    assert _run_orphans(out) == {"d12": key}
    assert [(d["rule"], d["orphan_key"]) for d in _defects(out)] == [
        ("mistype_reference#0", key),
        ("mistype_reference#1", key),
    ]


def test_an_earlier_runs_misspelling_is_not_taken(tmp_path: Path) -> None:
    """Only a misspelling of the same run may be met: p2's one candidate is the
    orphan the first run made of p1, so the chained run leaves p2 alone. The
    first run then empties p1's cell: a chained run takes a conformant source,
    and the orphan stays recorded."""
    source = _write_clinic(tmp_path / "in", [_TARGET], [_TARGET] * 2, [])
    first, second = (
        _mistype(_PATIENTS, ["prop__backup"], _LOWER, where={"record_id": patient})
        for patient in ("p1", "p2")
    )
    heal = null_cell(_PATIENTS, "p1", "prop__backup")
    earlier = run_corrupt(source, [first, heal], tmp_path / "earlier", 3)
    assert _run_orphans(earlier).keys() == {"d12"}

    out = run_corrupt(earlier, [second], tmp_path / "out", 3)

    assert _edges(out, "backup")["p2"] == Edge(_TARGET, 0)
    assert _defects(out) == []


# ---------------------------------------------------------------------------
# The population
# ---------------------------------------------------------------------------


def test_only_a_resolving_reference_is_drawn(tmp_path: Path) -> None:
    """p1's reference is NULL, p2's a sentinel, p3's doctor deleted: a full draw
    takes p4 alone."""
    source = _write_clinic(
        tmp_path / "in", ["D12", "D77"], ["D12", "D12", "D77", "D12"], []
    )

    out = run_corrupt(
        source,
        [
            null_cell(_PATIENTS, "p1", "prop__backup"),
            dangle_record_reference(_PATIENTS, "p2", "prop__backup"),
            delete_record(_DOCTORS, "D77"),
            _mistype(_PATIENTS, ["prop__backup"], _TRAILING),
        ],
        tmp_path / "out",
        3,
    )

    edges = _edges(out, "backup")
    assert edges["p1"] == Edge(None, None)
    assert edges["p2"] == Edge("__dangling__0", -1)
    assert edges["p3"] == Edge("D77", 1)
    assert edges["p4"].record_id == "D12 "
    misspelt = [d for d in _defects(out) if d["class"] == "whitespace_pad_reference"]
    assert len(misspelt) == 1


def _load_state(emit_dir: Path) -> tuple[CorruptState, Sidecar]:
    """An emit's tables as a working set, with its sidecar."""
    with open_emit(emit_dir) as emit:
        tables = {
            spec.name: WorkingTable(
                spec=spec,
                data=emit.query_typed(
                    f"SELECT * FROM {quote_identifier(spec.name)}", ()
                ).data,
            )
            for spec in emit.sidecar.tables()
        }
        return CorruptState(tables=tables), emit.sidecar


def _apply(
    state: CorruptState, sidecar: Sidecar, operation: Json, rng: random.Random
) -> AppliedOperation:
    """Run the handler over a working set."""
    return MistypeReferenceCorrupter().apply(
        state,
        MistypeReference.model_validate(operation),
        "rule#0",
        rng,
        "trunk",
        sidecar,
    )


def test_a_kind_without_a_records_table_is_never_drawn(tmp_path: Path) -> None:
    source = _write_clinic(tmp_path / "in", ["D12"], ["D12"] * 2, [])
    state, sidecar = _load_state(source)
    del state.tables[_DOCTORS]

    applied = _apply(
        state,
        sidecar,
        _mistype(_PATIENTS, ["prop__doctor", "prop__backup"], _TYPO),
        random.Random(1),
    )

    assert (applied.units_selected, applied.drafts) == (0, ())


@pytest.mark.parametrize(
    ("kinds", "selected"),
    [
        pytest.param(None, 2, id="as-written"),
        pytest.param([None, None], 0, id="null-kind"),
        pytest.param(["ghost", "ghost"], 0, id="unknown-kind"),
    ],
)
@pytest.mark.parametrize(
    ("table", "column", "kind_column"),
    [
        pytest.param(_DECISIONS, "prop__subject", "ref_kind__subject", id="any-kind"),
        pytest.param(
            _WAITERS, "member__subject__id", "member__subject__kind", id="member"
        ),
    ],
)
def test_a_cell_of_no_known_kind_is_never_drawn(
    tmp_path: Path,
    table: str,
    column: str,
    kind_column: str,
    kinds: list[str | None] | None,
    selected: int,
) -> None:
    """Each table's two ids name live records; only their kinds change."""
    state, sidecar = _load_state(spanning_dir(tmp_path / "in"))
    if kinds is not None:
        data = state.tables[table].data
        state.tables[table].data = data.set_column(
            data.schema.get_field_index(kind_column),
            kind_column,
            pa.array(kinds, type=pa.string()),
        )

    applied = _apply(state, sidecar, _mistype(table, [column], _TYPO), random.Random(1))

    assert applied.units_selected == selected
    assert len(applied.drafts) == selected


def test_a_placement_weighs_the_rows(tmp_path: Path) -> None:
    """Patients are created at 10, 20, 30 and 40: a cluster centred on 20, 5
    wide, holds p2 alone."""
    source = _write_clinic(tmp_path / "in", ["D12"], ["D12"] * 4, [])
    state, sidecar = _load_state(source)
    operation = {
        **_mistype(_PATIENTS, ["prop__backup"], _LOWER, {"count": 1}),
        "placement": {
            "kind": "clustered_temporal",
            "column": "created_sim_time",
            "clusters": 1,
            "width": 5,
        },
    }

    _apply(state, sidecar, operation, FixedSampleRandom([20], seed=4))

    patients = state.tables[_PATIENTS].data
    assert dict(
        zip(
            patients.column("record_id").to_pylist(),
            patients.column("prop__backup").to_pylist(),
            strict=True,
        )
    ) == {"p1": "D12", "p2": "d12", "p3": "D12", "p4": "D12"}


# ---------------------------------------------------------------------------
# Draws
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("doctor", "mutation", "affected"),
    [
        pytest.param("D12", _TYPO, 3, id="typo"),
        pytest.param("D12", _LOWER, 3, id="case"),
        pytest.param("D12", _TRAILING, 3, id="whitespace"),
        pytest.param("12345", _UPPER, 0, id="no-mutation"),
    ],
)
def test_each_unit_spends_one_draw_after_the_unit_draw(
    tmp_path: Path, doctor: str, mutation: Json, affected: int
) -> None:
    """Three of five cells: the generator ends where one sample of 3 from 5 and
    three draws leave it, also when the units change nothing."""
    source = _write_clinic(tmp_path / "in", [doctor], [doctor] * 5, [])
    state, sidecar = _load_state(source)
    rng = random.Random(9)

    applied = _apply(
        state,
        sidecar,
        _mistype(_PATIENTS, ["prop__backup"], mutation, {"count": 3}),
        rng,
    )

    expected = random.Random(9)
    expected.sample(range(5), 3)
    for _unit in range(3):
        expected.random()
    assert rng.getstate() == expected.getstate()
    assert applied.units_selected == 3
    assert applied.units_affected == len(applied.drafts) == affected


def test_an_all_digit_id_under_case_is_no_defect(tmp_path: Path) -> None:
    """Of p1's all-digit id and p2's lettered one, only p2's is rewritten,
    counted and recorded."""
    source = _write_clinic(tmp_path / "in", ["12345", "d9"], ["12345", "d9"], [])

    out = run_corrupt(
        source,
        [_mistype(_PATIENTS, ["prop__backup"], _UPPER)],
        tmp_path / "out",
        3,
    )

    edges = _edges(out, "backup")
    assert edges["p1"] == Edge("12345", 0)
    assert edges["p2"].record_id == "D9"
    assert _run_orphans(out).keys() == {"D9"}
    manifest = json.loads((out / "defects.json").read_text(encoding="utf-8"))
    assert len(manifest["defects"]) == 1
    assert manifest["counts"]["by_class"] == {"case_drift_reference": 1}


def test_two_runs_are_byte_identical(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both JSON files, every table's stored rows and everything the CLI prints
    are the same for two runs, the three mutations and the operations that read
    their orphans among them."""
    source = spanning_dir(tmp_path / "in")
    config = tmp_path / "corrupt.yaml"
    order_target = {"table": "records__order", "columns": ["prop__customer"]}
    operations: list[Json] = [
        _mistype("records__order", ["prop__customer"], _TYPO, {"count": 2}),
        _mistype("records__engine__queue", ["prop__head"], _UPPER),
        _mistype(_WAITERS, ["member__subject__id"], _TRAILING, {"count": 1}),
        {"kind": "dangle_reference", "target": order_target, "amount": {"count": 1}},
        {
            "kind": "insert_rows",
            "target": {"table": "records__customer"},
            "amount": _ALL,
        },
    ]
    config.write_text(json.dumps({"seed": 5, "operations": operations}))

    runs = []
    for name in ("first", "second"):
        directory = tmp_path / name
        directory.mkdir()
        monkeypatch.chdir(directory)
        arguments = ["corrupt", str(source), "--config", str(config), "--out", "out"]
        assert main(arguments) == 0
        printed = capsys.readouterr()
        out = directory / "out"
        runs.append(
            (
                (out / "base.json").read_bytes(),
                (out / "defects.json").read_bytes(),
                _table_rows(out),
                printed.out,
                printed.err,
            )
        )

    assert runs[0] == runs[1]
    assert "mistype_reference" in runs[0][3]


# ---------------------------------------------------------------------------
# The declared checks
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("table", "column", "impact"),
    [
        pytest.param("records__order", "prop__customer", ["C17"], id="untracked"),
        pytest.param(
            "records__engine__queue", "prop__head", ["C6", "C17"], id="tracked"
        ),
        pytest.param(
            "records__courier",
            "prop__capacity__queue",
            ["C6", "C17"],
            id="engine-written",
        ),
        pytest.param(
            "membership__courier__capacity__holders",
            "member__subject__id",
            ["C10"],
            id="member",
        ),
        pytest.param(
            _DECISIONS, "prop__subject", ["C17", "C18"], id="decision-subject"
        ),
    ],
)
@pytest.mark.parametrize(
    "mutation", [_TYPO, _UPPER, _TRAILING], ids=lambda m: m["kind"]
)
def test_each_defect_declares_the_checks_its_cell_breaks(
    tmp_path: Path, table: str, column: str, impact: list[str], mutation: Json
) -> None:
    """One misspelt cell of each reference shape declares these checks, and they
    are exactly the ones the written bundle fails."""
    out = run_corrupt(
        spanning_dir(tmp_path / "in"),
        [_mistype(table, [column], mutation, {"count": 1})],
        tmp_path / "out",
        3,
    )

    (defect,) = _defects(out)
    assert defect["impact"] == impact
    with open_emit(out) as emit:
        failing = {r.check for r in validate(emit).results if not r.passed}
    assert failing == set(impact)
