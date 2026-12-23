"""Tests for derivations.truncated_tape.build_truncated_records_sql and the shared
any-kind history split (derivations.properties.split_any_kind_history_value).

Every emit is written through `write_emit`. The test-local emit carries
`widget` (the fixed reference target: tracked `status` / `count`, slice_only
`note`, constant `color`), `container` (the referrer: tracked `label`, tracked
fixed reference `owner` and constant fixed reference `backup`, both to
`widget`) and the engine kind `engine__commitment`, whose any-kind references over
`container` and `widget` are constant (`subject`), slice_only (`rebooked_to`),
tracked (`focus`) and never fillable (`spare`, empty `references_kinds`). The
spanning fixture supplies the any-kind witnesses of claims 24 and 25
(`engine__decision.subject`, `engine__queue.head`).

Every emit conforms (C1-C25, under the sweep) but the two whose defect is the
test's subject: the spanning fixture's row-duplicated customer target (C2,
C17) and the widget emit's corrupted variant, whose tracked series end on a
value that does not round-trip to its records cell (C6). The widget emit's
dangling owner lives in `c2`'s pre-slice history only (as of T it names no
widget; a later change, before the slice, names `w1`), so its records cells
stay whole and resolving.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import duckdb
import pytest
from _support.corrupt_runs import add_orphan_keys, hand_edited
from _support.emit_rows import history_row, structural_row
from _support.sidecar_builder import (
    Defect,
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    any_kind_reference_columns,
    prop_column,
    reference_columns,
    write_emit,
)
from _support.spanning import (
    CONFLICTING_K01_ROW,
    DUPLICATED_K01_ROW,
    constant_property,
    declare_customer_heads,
    write_spanning,
)

from derivations._fold_emits import creation_seeds
from fabulexa_forge.derivations.properties import split_any_kind_history_value
from fabulexa_forge.derivations.truncated_tape import (
    build_truncated_records_sql,
    build_truncated_sidecar,
    open_truncated_tape,
)
from fabulexa_forge.exporters.base_relations import shadow_base_relations
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

FORK_PATH = "trunk"
AT_SIM_TIME = 100

_TRUNK: tuple[dict[str, object], ...] = (
    {"fork_path": FORK_PATH, "parent": None, "slice_at": 300, "replication": ""},
)

_FEED = OriginDecl("arrives:feed", "arrives", name="feed")


def _tracked(name: str, duckdb_type: str) -> dict[str, object]:
    """A tracked author property column."""
    return prop_column(
        f"prop__{name}", duckdb_type, history_tracked=True, temporal_class="tracked"
    )


def _type_row(
    record_id: str, record_index: int, created: int, values: dict[str, object]
) -> dict[str, object]:
    """One active `arrives:feed` records row, numbered by its record_index."""
    return {
        **structural_row(
            record_id, record_index, created, created, "arrives:feed", record_index
        ),
        **values,
    }


def _any_kind(name: str, ref: tuple[str, str, int | None] | None) -> dict[str, object]:
    """An any-kind reference's three physical values; `ref` is (kind,
    record_id, record_index) or None."""
    if ref is None:
        return {
            f"prop__{name}": None,
            f"ref_kind__{name}": None,
            f"ref_index__{name}": None,
        }
    return {
        f"prop__{name}": ref[1],
        f"ref_kind__{name}": ref[0],
        f"ref_index__{name}": ref[2],
    }


# ---------------------------------------------------------------------------
# The widget / container / engine__commitment emit
# ---------------------------------------------------------------------------


def _widget_container_types() -> tuple[TypeDecl, TypeDecl]:
    """The `widget` target type and the `container` referrer type."""
    widget = TypeDecl(
        name="widget",
        role="dimension",
        origins=(_FEED,),
        properties=(
            _tracked("status", "VARCHAR"),
            _tracked("count", "BIGINT"),
            prop_column(
                "prop__note",
                "VARCHAR",
                history_tracked=False,
                temporal_class="slice_only",
            ),
            constant_property("color", "VARCHAR"),
        ),
    )
    container = TypeDecl(
        name="container",
        role="fact",
        origins=(_FEED,),
        properties=(
            _tracked("label", "VARCHAR"),
            *reference_columns(
                "owner", "widget", history_tracked=True, temporal_class="tracked"
            ),
            *reference_columns(
                "backup", "widget", history_tracked=False, temporal_class="constant"
            ),
        ),
    )
    return widget, container


def _commitment_kind() -> EngineKindDecl:
    """`engine__commitment`: one any-kind reference of each temporal class."""
    kinds = ("container", "widget")
    return EngineKindDecl(
        name="engine__commitment",
        role="fact",
        description="A commitment naming a container or a widget",
        columns=(
            *any_kind_reference_columns(
                "subject", kinds, history_tracked=False, temporal_class="constant"
            ),
            *any_kind_reference_columns(
                "rebooked_to", kinds, history_tracked=False, temporal_class="slice_only"
            ),
            *any_kind_reference_columns(
                "focus", kinds, history_tracked=True, temporal_class="tracked"
            ),
            *any_kind_reference_columns(
                "spare", (), history_tracked=False, temporal_class="constant"
            ),
        ),
    )


def _widget_rows(*, corrupted: bool) -> list[dict[str, object]]:
    """w3 (5), w1 (10), w2 (200, after T); record_index in creation order.
    w3's count cell is NULL in the corrupted variant (its history ends on a
    value that does not cast), else its latest history value."""
    return [
        _type_row(
            "w3",
            0,
            5,
            {
                "prop__status": "on",
                "prop__count": None if corrupted else 3,
                "prop__note": "n3",
                "prop__color": "green",
            },
        ),
        _type_row(
            "w1",
            1,
            10,
            {
                "prop__status": "on",
                "prop__count": 5,
                "prop__note": "secret",
                "prop__color": "blue",
            },
        ),
        _type_row(
            "w2",
            2,
            200,
            {
                "prop__status": None,
                "prop__count": None,
                "prop__note": "hidden",
                "prop__color": "red",
            },
        ),
    ]


def _container_row(
    record_id: str,
    record_index: int,
    created: int,
    owner: tuple[str | None, int | None],
    backup: tuple[str | None, int | None],
) -> dict[str, object]:
    """One container row; `owner` / `backup` are (record_id, record_index)."""
    return _type_row(
        record_id,
        record_index,
        created,
        {
            "prop__label": None,
            "prop__owner": owner[0],
            "ref_index__owner": owner[1],
            "prop__backup": backup[0],
            "ref_index__backup": backup[1],
        },
    )


def _container_rows() -> list[dict[str, object]]:
    """c1 (30, deactivated 90), c2 (40, deactivated 120), c3 (50), c4 (60),
    c5 (150, after T). c2's owner cell is its latest pre-slice value, w1."""
    c1 = _container_row("c1", 0, 30, ("w1", 1), ("w1", 1))
    c2 = _container_row("c2", 1, 40, ("w1", 1), (None, None))
    return [
        {**c1, "prop__label": "lab_b", "active": False, "deactivated_at": 90},
        {**c2, "active": False, "deactivated_at": 120},
        _container_row("c3", 2, 50, ("w2", 2), (None, None)),
        _container_row("c4", 3, 60, (None, None), (None, None)),
        _container_row("c5", 4, 150, (None, None), (None, None)),
    ]


def _commitment_rows(*, corrupted: bool) -> list[dict[str, object]]:
    """a1 names w2 (created after T) and rebooks to c1, its focus `widget:w3`
    (corrupted to `w3`, no colon, and a NULL cell in the corrupted variant);
    a2 names c2 and focuses `container:c1`."""
    return [
        {
            **structural_row("a1", 0, 30, 40, "engine", None),
            **_any_kind("subject", ("widget", "w2", 2)),
            **_any_kind("rebooked_to", ("container", "c1", 0)),
            **_any_kind("focus", None if corrupted else ("widget", "w3", 0)),
            **_any_kind("spare", None),
        },
        {
            **structural_row("a2", 1, 35, 50, "engine", None),
            **_any_kind("subject", ("container", "c2", 1)),
            **_any_kind("rebooked_to", None),
            **_any_kind("focus", ("container", "c1", 0)),
            **_any_kind("spare", None),
        },
    ]


def _history_rows(*, corrupted: bool) -> list[dict[str, object]]:
    """Every tracked series from its creation seed; values after T, an owner
    dangling as of T, an owner created after T and, in the corrupted variant,
    a count and a focus that do not parse included."""
    return [
        *creation_seeds(
            "widget",
            [("w3", 5), ("w1", 10), ("w2", 200)],
            {"status": None, "count": None},
        ),
        history_row("widget", "w1", "status", 20, "on"),
        history_row("widget", "w1", "status", 80, "off"),
        history_row("widget", "w1", "status", 150, "on"),  # after T
        history_row("widget", "w1", "count", 20, "5"),
        history_row("widget", "w3", "status", 10, "on"),
        history_row("widget", "w3", "count", 15, "oops-not-int" if corrupted else "3"),
        *creation_seeds("container", [("c1", 30)], {"label": "lab_a", "owner": "w1"}),
        history_row("container", "c1", "label", 95, "lab_b"),
        # c2's owner dangles as of T; it names w1 from 110 (after T)
        *creation_seeds("container", [("c2", 40)], {"label": None, "owner": "w404"}),
        history_row("container", "c2", "owner", 110, "w1"),
        # c3's owner is created after T
        *creation_seeds("container", [("c3", 50)], {"label": None, "owner": "w2"}),
        # c4 owner: its NULL creation seed alone
        *creation_seeds(
            "container", [("c4", 60), ("c5", 150)], {"label": None, "owner": None}
        ),
        *creation_seeds(
            "engine__commitment", [("a1", 30), ("a2", 35)], {"focus": None}
        ),
        history_row(
            "engine__commitment", "a1", "focus", 40, "w3" if corrupted else "widget:w3"
        ),
        history_row("engine__commitment", "a2", "focus", 50, "container:c1"),
    ]


def _write_widget_emit(tmp_path: Path, *, corrupted: bool = False) -> Path:
    """Write the widget / container / engine__commitment emit into tmp_path;
    `corrupted` ends w3's count and a1's focus series on values that do not
    parse, beside NULL records cells (C6)."""
    write_emit(
        tmp_path,
        types=_widget_container_types(),
        engine_kinds=(_commitment_kind(),),
        rows={
            "history": _history_rows(corrupted=corrupted),
            "records__widget": _widget_rows(corrupted=corrupted),
            "records__container": _container_rows(),
            "records__engine__commitment": _commitment_rows(corrupted=corrupted),
        },
        branches=_TRUNK,
    )
    return tmp_path


UNPARSED_HISTORY_VALUE = pytest.mark.nonconformant_emit(
    checks=frozenset({"C6"}),
    reason="w3's count and a1's focus series end on a value that does not parse "
    "(a non-BIGINT count, a colon-free any-kind value) beside a NULL records "
    "cell: its reconstruction is the subject",
)
"""The corrupted widget emit: two latest history values that do not round-trip
to their records cells (C6)."""


DUPLICATED_TARGET = pytest.mark.nonconformant_emit(
    checks=frozenset({"C2", "C17", "C23"}),
    reason="customer k01's records row repeats its record_id: reading one spine "
    "row per referenced record is the subject",
)
"""A repeated k01: two records rows over one record id (C2, C23), so a reference
to k01 resolves to more than one row (C17)."""


def _truncated_rows(
    emit_dir: Path, kind: str, at_sim_time: int
) -> dict[str, dict[str, Any]]:
    """The truncated records relation of `kind` at T, keyed by record_id and
    named by the truncated sidecar's column list."""
    with open_emit(emit_dir) as emit:
        sql = build_truncated_records_sql(emit.sidecar, FORK_PATH, kind, at_sim_time)
        truncated = build_truncated_sidecar(emit.sidecar)
        cols = [c.name for c in truncated.columns(f"records__{kind}")]
        rows = emit.query(sql, ())
    by_id = (dict(zip(cols, row, strict=True)) for row in rows)
    return {str(row["record_id"]): row for row in by_id}


def _described_types(emit_dir: Path, kind: str, at_sim_time: int) -> dict[str, str]:
    """Column name -> DuckDB type of the truncated records relation of `kind`."""
    with open_emit(emit_dir) as emit:
        sql = build_truncated_records_sql(emit.sidecar, FORK_PATH, kind, at_sim_time)
        described = emit.query(f"DESCRIBE ({sql})", ())
    return {str(row[0]): str(row[1]) for row in described}


class TestBuildTruncatedRecordsSql:
    """Tests for build_truncated_records_sql over fixed references."""

    def test_row_filter_created_after_t_excluded(self, tmp_path: Path) -> None:
        """A record created after T is entirely absent."""
        emit_dir = _write_widget_emit(tmp_path)
        assert set(_truncated_rows(emit_dir, "widget", AT_SIM_TIME)) == {"w1", "w3"}
        containers = _truncated_rows(emit_dir, "container", AT_SIM_TIME)
        assert set(containers) == {"c1", "c2", "c3", "c4"}

    def test_identity_and_record_index_verbatim(self, tmp_path: Path) -> None:
        """fork_path, record_id, record_index, origin and origin_number are
        projected verbatim."""
        by_id = _truncated_rows(_write_widget_emit(tmp_path), "widget", AT_SIM_TIME)
        assert by_id["w1"]["fork_path"] == FORK_PATH
        assert by_id["w1"]["record_id"] == "w1"
        assert by_id["w3"]["record_index"] == 0
        assert by_id["w1"]["record_index"] == 1
        assert by_id["w1"]["origin"] == "arrives:feed"
        assert by_id["w1"]["origin_number"] == 1

    def test_active_and_deactivated_at_horizon_rendered(self, tmp_path: Path) -> None:
        """deactivated_at <= T renders inactive; > T renders still active."""
        by_id = _truncated_rows(_write_widget_emit(tmp_path), "container", AT_SIM_TIME)
        assert by_id["c1"]["active"] is False
        assert by_id["c1"]["deactivated_at"] == 90
        assert by_id["c2"]["active"] is True
        assert by_id["c2"]["deactivated_at"] is None

    @UNPARSED_HISTORY_VALUE
    def test_tracked_property_reconstructed_and_try_cast(self, tmp_path: Path) -> None:
        """A tracked property reconstructs its most-recent value <= T, cast to
        its declared type; a corrupted non-parsing history value reconstructs
        NULL rather than erroring."""
        emit_dir = _write_widget_emit(tmp_path, corrupted=True)
        by_id = _truncated_rows(emit_dir, "widget", AT_SIM_TIME)
        assert by_id["w1"]["prop__status"] == "off"  # last <= 100 (150 excluded)
        assert by_id["w1"]["prop__count"] == 5
        assert by_id["w3"]["prop__status"] == "on"
        assert by_id["w3"]["prop__count"] is None  # corrupted -> TRY_CAST NULL

    def test_constant_property_verbatim(self, tmp_path: Path) -> None:
        """A constant property is projected verbatim, untouched by history."""
        by_id = _truncated_rows(_write_widget_emit(tmp_path), "widget", AT_SIM_TIME)
        assert by_id["w1"]["prop__color"] == "blue"
        assert by_id["w3"]["prop__color"] == "green"

    def test_slice_only_dropped_constant_sibling_kept(self, tmp_path: Path) -> None:
        """The slice_only prop__note is absent from the relation; the constant
        sibling property prop__color is carried verbatim."""
        emit_dir = _write_widget_emit(tmp_path)
        types = _described_types(emit_dir, "widget", AT_SIM_TIME)
        assert "prop__note" not in types
        assert "prop__color" in types
        by_id = _truncated_rows(emit_dir, "widget", AT_SIM_TIME)
        assert by_id["w1"]["prop__color"] == "blue"

    def test_recorded_trail(self, tmp_path: Path) -> None:
        """last_mutation_sim_time is the recorded trail: greatest(created,
        latest tracked history <= T, deactivated_at when <= T)."""
        emit_dir = _write_widget_emit(tmp_path)
        widgets = _truncated_rows(emit_dir, "widget", AT_SIM_TIME)
        assert widgets["w1"]["last_mutation_sim_time"] == 80  # max(10, 80)
        assert widgets["w3"]["last_mutation_sim_time"] == 15  # max(5, 10, 15)

        containers = _truncated_rows(emit_dir, "container", AT_SIM_TIME)
        # max(created=30, label/owner history<=100 max=95, deactivated_at=90)
        assert containers["c1"]["last_mutation_sim_time"] == 95
        # deactivated_at=120, owner=110 > T excluded; max(created=40, seeds=40)
        assert containers["c2"]["last_mutation_sim_time"] == 40
        # creation seeds alone <= T; created_sim_time
        assert containers["c4"]["last_mutation_sim_time"] == 60

    def test_ref_index_re_derived(self, tmp_path: Path) -> None:
        """ref_index__<name> re-derives by the translated-site order (design
        doc § The truncated presenter): correct index for an intact
        reference; NULL beside a NULL reference (tracked and constant alike);
        NULL beside an unmarked dangling reference (no step answers); the
        target's own index beside a reference naming a record created after
        T (step 2, the spine at the emit's own tape's end).

        Guards against: step 2 skipped (c3's index renders NULL)."""
        by_id = _truncated_rows(_write_widget_emit(tmp_path), "container", AT_SIM_TIME)

        # c1: intact tracked and constant references to w1 (record_index 1).
        assert by_id["c1"]["prop__owner"] == "w1"
        assert by_id["c1"]["ref_index__owner"] == 1
        assert by_id["c1"]["prop__backup"] == "w1"
        assert by_id["c1"]["ref_index__backup"] == 1

        # c2: tracked reference dangling as of T; NULL constant reference.
        assert by_id["c2"]["prop__owner"] == "w404"
        assert by_id["c2"]["ref_index__owner"] is None
        assert by_id["c2"]["prop__backup"] is None
        assert by_id["c2"]["ref_index__backup"] is None

        # c3: tracked reference names a record (w2) created after T: its own
        # index at the emit's tape's end.
        assert by_id["c3"]["prop__owner"] == "w2"
        assert by_id["c3"]["ref_index__owner"] == 2

        # c4: a NULL "owner" creation seed alone -> NULL reference -> NULL index.
        assert by_id["c4"]["prop__owner"] is None
        assert by_id["c4"]["ref_index__owner"] is None

    def test_ref_index_renders_a_recorded_orphans_index(self, tmp_path: Path) -> None:
        """Beside a reference no spine holds, a corrupt run's recorded orphan
        index answers (step 3, design doc § The truncated presenter): c2's
        owner w404, recorded at index 9, re-derives 9 at T.

        Guards against: step 3 skipped (c2's index renders NULL)."""
        emit_dir = _write_widget_emit(tmp_path)
        add_orphan_keys(
            emit_dir, 0, [{"kind": "widget", "record_id": "w404", "record_index": 9}]
        )

        by_id = _truncated_rows(emit_dir, "container", AT_SIM_TIME)

        assert by_id["c2"]["prop__owner"] == "w404"
        assert by_id["c2"]["ref_index__owner"] == 9

    def test_column_list_agrees_with_truncated_sidecar(self, tmp_path: Path) -> None:
        """The SELECT's column names/order agree with build_truncated_sidecar's
        declared column list, for every fixture kind."""
        emit_dir = _write_widget_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            truncated_sidecar = build_truncated_sidecar(emit.sidecar)
            for kind in ("widget", "container", "engine__commitment"):
                sql = build_truncated_records_sql(
                    emit.sidecar, FORK_PATH, kind, AT_SIM_TIME
                )
                described = emit.query(f"DESCRIBE ({sql})", ())
                produced_cols = [row[0] for row in described]
                expected_cols = [
                    c.name for c in truncated_sidecar.columns(f"records__{kind}")
                ]
                assert produced_cols == expected_cols

    @pytest.mark.parametrize(
        "defect",
        [
            pytest.param(DUPLICATED_K01_ROW, marks=DUPLICATED_TARGET),
            pytest.param(CONFLICTING_K01_ROW, marks=DUPLICATED_TARGET),
        ],
        ids=["duplicated", "conflicting"],
    )
    def test_duplicated_target_spine_read_one_row_per_record(
        self, tmp_path: Path, defect: Defect
    ) -> None:
        """A referencing row is never repeated over a row-duplicated target
        record, and a conflicting key re-derives the record's least
        record_index (spanning `order` -> customer k01, record_index 0 and 7)."""
        write_spanning(tmp_path, defect)
        with open_emit(tmp_path) as emit:
            sql = build_truncated_records_sql(
                emit.sidecar, FORK_PATH, "order", AT_SIM_TIME
            )
            rows = emit.query(
                f'SELECT "record_id", "ref_index__customer" FROM ({sql})'
                ' ORDER BY "record_id"',
                (),
            )
        assert rows == [("o01", 0), ("o02", 1), ("o03", 0)]


class TestAnyKindReferences:
    """Any-kind references on the truncated tape (claims 24, 25)."""

    def test_constant_any_kind_ref_index_in_named_kind(self, tmp_path: Path) -> None:
        """Claim 24: beside a constant any-kind reference, ref_kind__ is
        verbatim and ref_index__ is the target's record_index in the kind the
        row names (x01 -> customer k01; x02 -> order o03)."""
        write_spanning(tmp_path, None)
        by_id = _truncated_rows(tmp_path, "engine__decision", 70)
        assert by_id["x01"]["prop__subject"] == "k01"
        assert by_id["x01"]["ref_kind__subject"] == "customer"
        assert by_id["x01"]["ref_index__subject"] == 0
        assert by_id["x02"]["prop__subject"] == "o03"
        assert by_id["x02"]["ref_kind__subject"] == "order"
        assert by_id["x02"]["ref_index__subject"] == 1

    def test_constant_any_kind_target_created_after_t(self, tmp_path: Path) -> None:
        """Claim 24: a constant any-kind reference naming a record with no
        spine row at T keeps its verbatim pair and re-derives the target's
        own index at the emit's tape's end (design doc § The truncated
        presenter: a later record's own key); one naming an intact record
        resolves in the kind it names."""
        by_id = _truncated_rows(
            _write_widget_emit(tmp_path), "engine__commitment", AT_SIM_TIME
        )
        assert by_id["a1"]["prop__subject"] == "w2"
        assert by_id["a1"]["ref_kind__subject"] == "widget"
        assert by_id["a1"]["ref_index__subject"] == 2
        assert by_id["a2"]["ref_kind__subject"] == "container"
        assert by_id["a2"]["ref_index__subject"] == 1

    @pytest.mark.parametrize(
        ("at_sim_time", "expected"),
        [(30, ("order", "o03", 1)), (70, ("customer", "k02", 1))],
    )
    def test_tracked_any_kind_split_as_of_t(
        self, tmp_path: Path, at_sim_time: int, expected: tuple[str, str, int]
    ) -> None:
        """Claim 25: beside a tracked any-kind reference, q02's as-of head
        value splits into ref_kind__head and prop__head, and ref_index__head
        re-derives in the kind it names; q01 (head NULL) is NULL throughout."""
        write_spanning(tmp_path, None)
        by_id = _truncated_rows(tmp_path, "engine__queue", at_sim_time)
        q02 = by_id["q02"]
        assert (q02["ref_kind__head"], q02["prop__head"], q02["ref_index__head"]) == (
            expected
        )
        q01 = by_id["q01"]
        assert (q01["ref_kind__head"], q01["prop__head"], q01["ref_index__head"]) == (
            None,
            None,
            None,
        )

    @UNPARSED_HISTORY_VALUE
    def test_tracked_any_kind_value_without_colon_is_an_id(
        self, tmp_path: Path
    ) -> None:
        """A corrupted tracked any-kind value holding no colon is an id of no
        kind where the column declares several, so its index is NULL; an intact
        one splits and resolves."""
        by_id = _truncated_rows(
            _write_widget_emit(tmp_path, corrupted=True),
            "engine__commitment",
            AT_SIM_TIME,
        )
        a1 = by_id["a1"]
        assert (a1["ref_kind__focus"], a1["prop__focus"], a1["ref_index__focus"]) == (
            None,
            "w3",
            None,
        )
        a2 = by_id["a2"]
        assert (a2["ref_kind__focus"], a2["prop__focus"], a2["ref_index__focus"]) == (
            "container",
            "c1",
            0,
        )

    def test_sole_kind_value_without_colon_resolves(self, tmp_path: Path) -> None:
        """A tracked any-kind value holding no colon names a record of the
        column's sole declared kind, whose index it re-derives."""
        source = tmp_path / "source"
        source.mkdir()
        write_spanning(
            source, Defect(name="sole_kind_head", sidecar=declare_customer_heads)
        )
        edited = hand_edited(
            source,
            tmp_path / "edited",
            (
                'UPDATE "history" SET "value" = \'k01\''
                " WHERE \"kind\" = 'engine__queue' AND \"record_id\" = 'q02'"
                ' AND "property" = \'head\' AND "sim_time" = 20',
            ),
        )
        q02 = _truncated_rows(edited, "engine__queue", 40)["q02"]
        assert (q02["ref_kind__head"], q02["prop__head"], q02["ref_index__head"]) == (
            "customer",
            "k01",
            0,
        )

    def test_slice_only_any_kind_re_derived_from_verbatim_pair(
        self, tmp_path: Path
    ) -> None:
        """Beside a slice_only any-kind reference prop__ is dropped,
        ref_kind__ is verbatim and ref_index__ re-derives from the verbatim
        (kind, id) pair."""
        emit_dir = _write_widget_emit(tmp_path)
        assert "prop__rebooked_to" not in _described_types(
            emit_dir, "engine__commitment", AT_SIM_TIME
        )
        by_id = _truncated_rows(emit_dir, "engine__commitment", AT_SIM_TIME)
        assert by_id["a1"]["ref_kind__rebooked_to"] == "container"
        assert by_id["a1"]["ref_index__rebooked_to"] == 0
        assert by_id["a2"]["ref_kind__rebooked_to"] is None
        assert by_id["a2"]["ref_index__rebooked_to"] is None

    def test_empty_references_kinds_gives_typed_null(self, tmp_path: Path) -> None:
        """An any-kind reference with empty references_kinds re-derives a
        NULL ref_index__ of its declared type, with no spine join."""
        emit_dir = _write_widget_emit(tmp_path)
        assert (
            _described_types(emit_dir, "engine__commitment", AT_SIM_TIME)[
                "ref_index__spare"
            ]
            == "BIGINT"
        )
        by_id = _truncated_rows(emit_dir, "engine__commitment", AT_SIM_TIME)
        assert {row["ref_index__spare"] for row in by_id.values()} == {None}


@pytest.mark.parametrize(
    ("value", "sole_kind", "expected"),
    [
        ("order:o03", None, ("order", "o03")),
        ("order:o03", "widget", ("order", "o03")),
        (None, None, (None, None)),
        (None, "widget", (None, None)),
        ("w3", None, (None, "w3")),
        ("w3", "widget", ("widget", "w3")),
        ("", "widget", ("widget", "")),
        ("order:o:03", None, ("order", "o:03")),
        (":o03", "widget", ("", "o03")),
    ],
)
def test_split_any_kind_history_value(
    value: str | None, sole_kind: str | None, expected: tuple[str | None, str | None]
) -> None:
    """The split takes the text before the first colon as the kind and the
    rest as the id; a colon-free value is an id of the sole kind, if any, and
    NULL gives NULL for both."""
    kind_expr, id_expr = split_any_kind_history_value('"v"', sole_kind)
    conn = duckdb.connect()
    try:
        row = conn.execute(
            f"SELECT {kind_expr}, {id_expr} FROM (SELECT CAST(? AS VARCHAR) AS v)",
            [value],
        ).fetchone()
    finally:
        conn.close()
    assert row == expected


# ---------------------------------------------------------------------------
# Self-referencing and cyclic kinds under the base_relations shadow wrap
# (regression: unqualified cross-reads bound the sibling CTE, so a legal
# kind-reference cycle became DuckDB "Circular reference to CTE")
# ---------------------------------------------------------------------------


def _referring_type(name: str, ref_prop: str, target: str) -> TypeDecl:
    """A type with one constant fixed reference `ref_prop` to `target`."""
    return TypeDecl(
        name=name,
        role="dimension",
        origins=(_FEED,),
        properties=reference_columns(
            ref_prop, target, history_tracked=False, temporal_class="constant"
        ),
    )


def _referring_row(
    record_id: str,
    record_index: int,
    created: int,
    ref_prop: str,
    ref: tuple[str, int] | None,
) -> dict[str, object]:
    """One row of a `_referring_type`; `ref` is (record_id, record_index)."""
    return _type_row(
        record_id,
        record_index,
        created,
        {
            f"prop__{ref_prop}": None if ref is None else ref[0],
            f"ref_index__{ref_prop}": None if ref is None else ref[1],
        },
    )


def _shadowed_rows(
    emit_dir: Path, table: str, columns: tuple[str, ...]
) -> list[tuple[Any, ...]]:
    """Read `columns` of `table` through the truncated tape's shadow wrap."""
    projection = ", ".join(f'"{c}"' for c in columns)
    with open_emit(emit_dir) as emit:
        tape = open_truncated_tape(emit.sidecar, FORK_PATH, AT_SIM_TIME)
        emit.register_staged(tape.staged)
        sql = shadow_base_relations(
            f'SELECT {projection} FROM "{table}" ORDER BY "record_id"',
            tape.base_relations,
        )
        return emit.query(sql, ())


class TestSelfReferencingKind:
    def test_ref_index_self_read_binds_physical_under_shadow_wrap(
        self, tmp_path: Path
    ) -> None:
        """The ref_index__ re-derivation of a self-referencing kind reads the
        physical spine, so the truncated relation compiles inside the CTE
        that replaces the kind's own table (no circular reference) and the
        index re-derives against the truncated world."""
        # n1 (root, 10) <- n2 (20) <- n3 (300, after T)
        write_emit(
            tmp_path,
            types=(_referring_type("node", "parent", "node"),),
            rows={
                "records__node": [
                    _referring_row("n1", 0, 10, "parent", None),
                    _referring_row("n2", 1, 20, "parent", ("n1", 0)),
                    _referring_row("n3", 2, 300, "parent", ("n2", 1)),
                ],
            },
            branches=_TRUNK,
        )
        rows = _shadowed_rows(
            tmp_path,
            "records__node",
            ("record_id", "prop__parent", "ref_index__parent"),
        )
        assert rows == [("n1", None, None), ("n2", "n1", 0)]


class TestCyclicKindReference:
    def test_two_kind_cycle_answers_under_shadow_wrap(self, tmp_path: Path) -> None:
        """Both kinds' replacing relations coexist as CTEs with no CTE-to-CTE
        edge (every base read schema-qualified), so the cycle compiles and
        each ref_index__ re-derives against the truncated world: a reference
        to a record created after T re-derives NULL."""
        # p1 (10) -> o1; p2 (200, after T) -> o1; o1 (5) -> p1; o2 (150) -> p1
        write_emit(
            tmp_path,
            types=(
                _referring_type("person", "org", "org"),
                _referring_type("org", "owner", "person"),
            ),
            rows={
                "records__person": [
                    _referring_row("p1", 0, 10, "org", ("o1", 0)),
                    _referring_row("p2", 1, 200, "org", ("o1", 0)),
                ],
                "records__org": [
                    _referring_row("o1", 0, 5, "owner", ("p1", 0)),
                    _referring_row("o2", 1, 150, "owner", ("p1", 0)),
                ],
            },
            branches=_TRUNK,
        )
        person_rows = _shadowed_rows(
            tmp_path, "records__person", ("record_id", "prop__org", "ref_index__org")
        )
        org_rows = _shadowed_rows(
            tmp_path, "records__org", ("record_id", "prop__owner", "ref_index__owner")
        )
        # p2 (created after T) is gone; p1's reference resolves to o1.
        assert person_rows == [("p1", "o1", 0)]
        # o2 (created after T) is gone; o1's reference resolves to p1.
        assert org_rows == [("o1", "p1", 0)]
