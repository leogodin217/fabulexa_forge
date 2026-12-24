"""Tests for the elapsed DerivedSpec (F10-grammar): cross-row time-delta.

Covers:
  (a) happy path — 2 rows same visit, assessment wait = 45.0 minutes
  (b) missing arrival row → NULL output
  (c) duplicate arrival rows → MIN picks earliest, deterministic
  (d) other_where key absent from table → ExportError at resolve_table
  (e) unit=seconds → 2700.0
  (f) fractional quotient → DOUBLE, not integer-truncated (1.5 minutes)
  (g) counterpart later than grain row → negative elapsed, no abs()
  (h) as: interval — a µs-precision INTERVAL equal to the numeric rendering
      at µs, sign-preserving
  (i) other_where over history's `value` → compared as the property's type,
      refused at load outside the property's declared values or bounds
  (j) a bound of no numeric type → refused at load with its config path
  (k) correlate_on history's `value` → matched as the property's type on rows
      of the grain's type, by their text on others; an unreadable value
      matches none
"""

from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path

import pytest
from _support.dimensional_export import export_dimensional_tables
from _support.emit_rows import history_row, role_elements, structural_row
from _support.predicate_emit import write_predicate_emit
from _support.sidecar_builder import (
    EngineKindDecl,
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    decision_cells,
    decision_columns,
    enum_options,
    prop_column,
    write_emit,
)
from _support.spanning import constant_property
from _support.typed_world import (
    CHANGED_AT,
    GADGET_IDS,
    tracked_but,
    write_typed_emit,
)
from pydantic import ValidationError

from exporters._corrupted_bundles import write_drifted_bundle
from fabulexa_forge.config.models import (
    ColumnDecl,
    DerivedSpec,
    ElapsedSpec,
    SchemaDrift,
    SourceDecl,
    TableDecl,
    Target,
)
from fabulexa_forge.errors import (
    ExportError,
    PredicateValueOutsideDomain,
    PredicateValueUncastable,
)
from fabulexa_forge.exporters.dimensional.columns import (
    build_elapsed_expr,
)
from fabulexa_forge.exporters.dimensional.validation import (
    check_elapsed_bounds_are_numeric,
    check_elapsed_columns_exist,
)
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.sidecar import Sidecar

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_KIND = "engine__decision"
_TABLE = f"records__{_KIND}"
_SLICE_AT = 2_700_000_000_100
"""The trunk's slice: the latest sim time any test's rows carry."""

_CARE = LifecycleDecl(
    name="care",
    initial_state="open",
    states=(
        StateDecl("open"),
        StateDecl("closed", terminal=True, deactivates_record=True),
    ),
    roles=(),
)

_VISIT = TypeDecl(
    name="visit",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    lifecycles=("care",),
    element_columns={"roles__bound": role_elements(), "roles__output": role_elements()},
)
"""The subject of every decision."""

_DECISION = EngineKindDecl(
    name=_KIND,
    role="fact",
    description="A decision taken on a visit",
    columns=(
        *decision_columns(("visit",)),
        constant_property("visit_id", "VARCHAR"),
        constant_property("decision_type", "VARCHAR"),
    ),
)

Row = tuple[str, str, str, int]
"""(record_id, visit_id, decision_type, sim_time)."""


def _write_decisions(dest: Path, rows: list[Row]) -> None:
    """Write an emit whose one engine kind holds the given decision rows.

    Each row is created and last mutated at its sim_time; its record_index is
    its position in `rows`. Its subject is its visit, listed at 0 and open on
    its first care run.
    """
    visits = {
        visit: index
        for index, visit in enumerate(dict.fromkeys(row[1] for row in rows))
    }
    write_emit(
        dest,
        types=(_VISIT,),
        lifecycles=(_CARE,),
        engine_kinds=(_DECISION,),
        rows={
            "records__visit": [
                {
                    **structural_row(visit, index, 0, 0, "listed", None),
                    "prop__state__care": "open",
                    "prop__run__care": 1,
                    "prop__entered__care": 0,
                }
                for visit, index in visits.items()
            ],
            "history": [
                row
                for visit in visits
                for row in (
                    history_row("visit", visit, "state__care", 0, "open"),
                    history_row("visit", visit, "run__care", 0, "1"),
                )
            ],
            _TABLE: [
                {
                    **structural_row(
                        record_id, record_index, sim_time, sim_time, "engine", None
                    ),
                    **decision_cells(
                        lifecycle="care", run=1, subject=("visit", visit, visits[visit])
                    ),
                    "prop__visit_id": visit,
                    "prop__decision_type": decision_type,
                }
                for record_index, (record_id, visit, decision_type, sim_time) in (
                    enumerate(rows)
                )
            ],
        },
        branches=(
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": _SLICE_AT,
                "replication": "",
            },
        ),
    )


def _make_sidecar(dest: Path) -> Sidecar:
    """Write an emit with no decision rows and return its Sidecar."""
    _write_decisions(dest, [])
    with open_emit(dest) as emit:
        return emit.sidecar


def _make_col(unit: str = "minutes") -> ColumnDecl:
    """Build a wait_minutes ColumnDecl with elapsed spec."""
    return ColumnDecl(
        name="wait_minutes",
        derived=DerivedSpec(
            elapsed=ElapsedSpec(
                correlate_on="prop__visit_id",
                other_where={"prop__decision_type": "ed_arrival"},
                start_source="last_mutation_sim_time",
                end_source="last_mutation_sim_time",
                unit=unit,
            )
        ),
    )


def _make_col_interval() -> ColumnDecl:
    """Build a wait_interval ColumnDecl with elapsed spec, `as: interval`."""
    return ColumnDecl(
        name="wait_interval",
        derived=DerivedSpec(
            elapsed=ElapsedSpec(
                correlate_on="prop__visit_id",
                other_where={"prop__decision_type": "ed_arrival"},
                start_source="last_mutation_sim_time",
                end_source="last_mutation_sim_time",
                **{"as": "interval"},
            )
        ),
    )


def _make_col_with_other_where(
    other_where: dict[str, str | list[str]], unit: str = "minutes"
) -> ColumnDecl:
    """Build a wait_minutes ColumnDecl with an explicit other_where predicate."""
    return ColumnDecl(
        name="wait_minutes",
        derived=DerivedSpec(
            elapsed=ElapsedSpec(
                correlate_on="prop__visit_id",
                other_where=other_where,
                start_source="last_mutation_sim_time",
                end_source="last_mutation_sim_time",
                unit=unit,
            )
        ),
    )


def _run_elapsed(
    dest: Path, rows: list[Row], col: ColumnDecl
) -> list[tuple[object, ...]]:
    """Write the decision rows, run the elapsed SELECT + JOIN over the emit and
    return its rows."""
    _write_decisions(dest, rows)
    with open_emit(dest) as emit:
        expr, joins = build_elapsed_expr(
            col, _TABLE, emit.sidecar, "_grain", _make_table_decl_with(col)
        )
        join_sql = " ".join(joins)
        sql = (
            f"SELECT {expr}"
            f' FROM "{_TABLE}" AS "_grain"'
            f" {join_sql}"
            f' WHERE "_grain"."prop__decision_type" = \'ed_assessment\''
            f' ORDER BY "_grain"."record_id"'
        )
        return emit.query(sql, ())


# ---------------------------------------------------------------------------
# (a) Happy path — 45.0 minutes
# ---------------------------------------------------------------------------


def test_elapsed_happy_wait_minutes(tmp_path: Path) -> None:
    """arrival sim_time=0, assessment sim_time=2_700_000_000_000 → 45.0 minutes."""
    rows = [
        ("r1", "j1", "ed_arrival", 0),
        ("r2", "j1", "ed_assessment", 2_700_000_000_000),
    ]
    col = _make_col("minutes")
    result = _run_elapsed(tmp_path, rows, col)
    assert len(result) == 1
    assert result[0][0] == pytest.approx(45.0)


# ---------------------------------------------------------------------------
# (b) Missing arrival → NULL
# ---------------------------------------------------------------------------


def test_elapsed_missing_arrival_produces_null(tmp_path: Path) -> None:
    """When no matching arrival row exists, elapsed yields NULL."""
    rows = [
        ("r1", "j99", "ed_assessment", 1_000_000_000),
    ]
    col = _make_col("minutes")
    result = _run_elapsed(tmp_path, rows, col)
    assert len(result) == 1
    assert result[0][0] is None


# ---------------------------------------------------------------------------
# (c) Duplicate arrival rows → MIN picks earliest
# ---------------------------------------------------------------------------


def test_elapsed_duplicate_arrivals_picks_min(tmp_path: Path) -> None:
    """Duplicate arrival rows: MIN(start_ns) selects the earliest, no fan-out."""
    rows = [
        # Two arrival rows for the same visit, ten minutes apart: the later one
        # would give 35.0
        ("r1", "j1", "ed_arrival", 100),
        ("r2", "j1", "ed_arrival", 600_000_000_100),
        # One assessment row
        ("r3", "j1", "ed_assessment", 2_700_000_000_100),
    ]
    col = _make_col("minutes")
    result = _run_elapsed(tmp_path, rows, col)
    # Exactly one assessment row, no fan-out
    assert len(result) == 1
    # (2_700_000_000_100 - 100) / 60_000_000_000 = 2_700_000_000_000 / 60B = 45.0
    assert result[0][0] == pytest.approx(45.0)


# ---------------------------------------------------------------------------
# List-valued other_where widens the counterpart set
# ---------------------------------------------------------------------------


def test_elapsed_list_other_where_widens_counterpart_set(tmp_path: Path) -> None:
    """A list-valued other_where admits rows from either decision_type; earliest wins.

    A triage row (sim_time=50) and an ed_arrival row ten minutes later are both
    candidates once other_where lists both types; the earlier of the two
    (triage, 50) is the one correlated — earliest-start-wins, unchanged. The
    later one would give 35.0.
    """
    rows = [
        ("r1", "j1", "triage", 50),
        ("r2", "j1", "ed_arrival", 600_000_000_050),
        ("r3", "j1", "ed_assessment", 2_700_000_000_050),
    ]
    col = _make_col_with_other_where({"prop__decision_type": ["ed_arrival", "triage"]})
    result = _run_elapsed(tmp_path, rows, col)
    assert len(result) == 1
    # (2_700_000_000_050 - 50) / 60_000_000_000 = 45.0
    assert result[0][0] == pytest.approx(45.0)


def test_build_elapsed_expr_list_other_where_renders_in(tmp_path: Path) -> None:
    """List-valued other_where renders an IN condition in the counterpart JOIN."""
    col = _make_col_with_other_where({"prop__decision_type": ["ed_arrival", "triage"]})
    sidecar = _make_sidecar(tmp_path)
    _, joins = build_elapsed_expr(
        col, _TABLE, sidecar, "_grain", _make_table_decl_with(col)
    )
    assert "IN ('ed_arrival', 'triage')" in joins[0]


# ---------------------------------------------------------------------------
# (d) other_where key absent → ExportError at resolve_table
# ---------------------------------------------------------------------------


def test_elapsed_absent_other_where_key_raises_export_error(tmp_path: Path) -> None:
    """other_where key absent from source table columns raises ExportError."""
    sidecar = _make_sidecar(tmp_path)
    col = ColumnDecl(
        name="wait_minutes",
        derived=DerivedSpec(
            elapsed=ElapsedSpec(
                correlate_on="prop__visit_id",
                other_where={"prop__nonexistent_col": "ed_arrival"},
                start_source="last_mutation_sim_time",
                end_source="last_mutation_sim_time",
                unit="minutes",
            )
        ),
    )
    from fabulexa_forge.config.models import SourceDecl, TableDecl

    table_decl = TableDecl(
        name="fact_ed_assessment",
        role="fact",
        source=SourceDecl(grain="records", kind=_KIND),
        key=["decision_id"],
        columns=[col],
    )
    with pytest.raises(ExportError, match="prop__nonexistent_col"):
        check_elapsed_columns_exist(col, table_decl, _TABLE, sidecar)


# ---------------------------------------------------------------------------
# (e) unit=seconds → 2700.0
# ---------------------------------------------------------------------------


def test_elapsed_seconds_unit(tmp_path: Path) -> None:
    """unit=seconds: 2_700_000_000_000 ns / 1_000_000_000 = 2700.0 seconds."""
    rows = [
        ("r1", "j1", "ed_arrival", 0),
        ("r2", "j1", "ed_assessment", 2_700_000_000_000),
    ]
    col = _make_col("seconds")
    result = _run_elapsed(tmp_path, rows, col)
    assert len(result) == 1
    assert result[0][0] == pytest.approx(2700.0)


# ---------------------------------------------------------------------------
# (f) Fractional quotient → DOUBLE, not integer-truncated
# ---------------------------------------------------------------------------


def test_elapsed_fractional_quotient_is_not_truncated(tmp_path: Path) -> None:
    """90e9 ns / 60e9 = 1.5 minutes — DOUBLE division, not truncated to 1.

    Pins the DOUBLE-output decision: the exact-multiple happy-path cases (45.0,
    2700.0) pass under both `/` and `//` because 45 == approx(45.0). A `//`
    regression yields 1 here and fails, so this is the case that actually guards
    against integer truncation.
    """
    rows = [
        ("r1", "j1", "ed_arrival", 0),
        ("r2", "j1", "ed_assessment", 90_000_000_000),
    ]
    col = _make_col("minutes")
    result = _run_elapsed(tmp_path, rows, col)
    assert len(result) == 1
    assert result[0][0] == pytest.approx(1.5)
    assert isinstance(result[0][0], float)


# ---------------------------------------------------------------------------
# (g) Counterpart later than grain row → negative elapsed, no abs()
# ---------------------------------------------------------------------------


def test_elapsed_negative_delta_is_not_abs(tmp_path: Path) -> None:
    """Counterpart later than the grain row → negative result; SQL has no abs().

    Deliberately inverts the usual ordering so the arrival ("start") is later
    than the assessment ("end"): (0 − 2_700_000_000_000) / 60e9 = -45.0. An
    abs() regression would yield +45.0, so this pins `end − start` with sign.
    """
    rows = [
        # Arrival (the other_where "start" row) is LATER than the assessment.
        ("r1", "j1", "ed_assessment", 0),
        ("r2", "j1", "ed_arrival", 2_700_000_000_000),
    ]
    col = _make_col("minutes")
    result = _run_elapsed(tmp_path, rows, col)
    assert len(result) == 1
    assert result[0][0] == pytest.approx(-45.0)


# ---------------------------------------------------------------------------
# (h) as: interval — µs-precision INTERVAL, equal to the numeric rendering
#     at µs, sign-preserving
# ---------------------------------------------------------------------------


def test_elapsed_as_interval_happy_path(tmp_path: Path) -> None:
    """as: interval renders an INTERVAL equal to the 45-minute numeric delta."""
    rows = [
        ("r1", "j1", "ed_arrival", 0),
        ("r2", "j1", "ed_assessment", 2_700_000_000_000),
    ]
    col = _make_col_interval()
    result = _run_elapsed(tmp_path, rows, col)
    assert len(result) == 1
    assert result[0][0] == timedelta(minutes=45)


def test_elapsed_as_interval_equal_to_numeric_rendering_at_microseconds(
    tmp_path: Path,
) -> None:
    """The fractional 1.5-minute case (90e9 ns) renders an INTERVAL equal to
    the numeric rendering at µs — 90 seconds exactly, not truncated."""
    rows = [
        ("r1", "j1", "ed_arrival", 0),
        ("r2", "j1", "ed_assessment", 90_000_000_000),
    ]
    col = _make_col_interval()
    result = _run_elapsed(tmp_path, rows, col)
    assert len(result) == 1
    assert result[0][0] == timedelta(microseconds=90_000_000)


def test_elapsed_as_interval_negative_delta_sign_preserved(tmp_path: Path) -> None:
    """Counterpart later than the grain row → a negative INTERVAL, sign
    preserved — no abs()."""
    rows = [
        ("r1", "j1", "ed_assessment", 0),
        ("r2", "j1", "ed_arrival", 2_700_000_000_000),
    ]
    col = _make_col_interval()
    result = _run_elapsed(tmp_path, rows, col)
    assert len(result) == 1
    assert result[0][0] == timedelta(minutes=-45)


def test_build_elapsed_expr_as_interval_uses_to_microseconds(tmp_path: Path) -> None:
    """as: interval renders via to_microseconds, not a unit divisor."""
    col = _make_col_interval()
    sidecar = _make_sidecar(tmp_path)
    expr, _ = build_elapsed_expr(
        col, _TABLE, sidecar, "_grain", _make_table_decl_with(col)
    )
    assert "to_microseconds" in expr
    assert '"wait_interval"' in expr


# ---------------------------------------------------------------------------
# SQL shape tests (no DB needed)
# ---------------------------------------------------------------------------


def test_build_elapsed_expr_join_clause_shape(tmp_path: Path) -> None:
    """build_elapsed_expr produces a subquery JOIN aliased _el_<colname>."""
    col = _make_col("minutes")
    sidecar = _make_sidecar(tmp_path)
    _, joins = build_elapsed_expr(
        col, _TABLE, sidecar, "_grain", _make_table_decl_with(col)
    )
    assert len(joins) == 1
    j = joins[0]
    assert "_el_wait_minutes" in j
    assert "LEFT JOIN" in j
    assert "MIN(CAST" in j
    assert "GROUP BY" in j
    assert "ed_arrival" in j


def test_build_elapsed_expr_select_expr_shape(tmp_path: Path) -> None:
    """build_elapsed_expr SELECT fragment contains the divisor and alias."""
    col = _make_col("minutes")
    sidecar = _make_sidecar(tmp_path)
    expr, _ = build_elapsed_expr(
        col, _TABLE, sidecar, "_grain", _make_table_decl_with(col)
    )
    assert "60000000000" in expr
    assert '"wait_minutes"' in expr
    assert "CAST" in expr


def test_build_elapsed_expr_hours_divisor(tmp_path: Path) -> None:
    """hours unit uses 3_600_000_000_000 divisor."""
    col = _make_col("hours")
    sidecar = _make_sidecar(tmp_path)
    expr, _ = build_elapsed_expr(
        col, _TABLE, sidecar, "_grain", _make_table_decl_with(col)
    )
    assert "3600000000000" in expr


def test_build_elapsed_expr_seconds_divisor(tmp_path: Path) -> None:
    """seconds unit uses 1_000_000_000 divisor."""
    col = _make_col("seconds")
    sidecar = _make_sidecar(tmp_path)
    expr, _ = build_elapsed_expr(
        col, _TABLE, sidecar, "_grain", _make_table_decl_with(col)
    )
    assert "1000000000" in expr


# ---------------------------------------------------------------------------
# Validation: correlate_on / start_source / end_source absent → ExportError
# ---------------------------------------------------------------------------


def _make_table_decl_with(col: ColumnDecl) -> TableDecl:
    return TableDecl(
        name="fact_ed_assessment",
        role="fact",
        source=SourceDecl(grain="records", kind=_KIND),
        key=["id"],
        columns=[col],
    )


def test_elapsed_absent_correlate_on_raises(tmp_path: Path) -> None:
    """correlate_on column absent from source table raises ExportError."""
    sidecar = _make_sidecar(tmp_path)
    col = ColumnDecl(
        name="wait_minutes",
        derived=DerivedSpec(
            elapsed=ElapsedSpec(
                correlate_on="prop__missing_key",
                other_where={"prop__decision_type": "ed_arrival"},
                start_source="last_mutation_sim_time",
                end_source="last_mutation_sim_time",
                unit="minutes",
            )
        ),
    )
    table_decl = _make_table_decl_with(col)
    with pytest.raises(ExportError, match="prop__missing_key"):
        check_elapsed_columns_exist(col, table_decl, _TABLE, sidecar)


def test_elapsed_absent_start_source_raises(tmp_path: Path) -> None:
    """start_source column absent from source table raises ExportError."""
    sidecar = _make_sidecar(tmp_path)
    col = ColumnDecl(
        name="wait_minutes",
        derived=DerivedSpec(
            elapsed=ElapsedSpec(
                correlate_on="prop__visit_id",
                other_where={"prop__decision_type": "ed_arrival"},
                start_source="nonexistent_start",
                end_source="last_mutation_sim_time",
                unit="minutes",
            )
        ),
    )
    table_decl = _make_table_decl_with(col)
    with pytest.raises(ExportError, match="nonexistent_start"):
        check_elapsed_columns_exist(col, table_decl, _TABLE, sidecar)


def test_elapsed_absent_end_source_raises(tmp_path: Path) -> None:
    """end_source column absent from source table raises ExportError."""
    sidecar = _make_sidecar(tmp_path)
    col = ColumnDecl(
        name="wait_minutes",
        derived=DerivedSpec(
            elapsed=ElapsedSpec(
                correlate_on="prop__visit_id",
                other_where={"prop__decision_type": "ed_arrival"},
                start_source="last_mutation_sim_time",
                end_source="nonexistent_end",
                unit="minutes",
            )
        ),
    )
    table_decl = _make_table_decl_with(col)
    with pytest.raises(ExportError, match="nonexistent_end"):
        check_elapsed_columns_exist(col, table_decl, _TABLE, sidecar)


# ---------------------------------------------------------------------------
# Grammar: ElapsedSpec parse requires all fields
# ---------------------------------------------------------------------------


def test_elapsed_spec_neither_unit_nor_as_raises() -> None:
    """ElapsedSpec with neither `unit` nor `as` set raises ValidationError at
    parse time — missing rendering is still an error (exactly_one_rendering),
    even though `unit` alone is no longer unconditionally required."""
    with pytest.raises(ValidationError, match="exactly one"):
        ElapsedSpec(
            correlate_on="prop__visit_id",
            other_where={"prop__decision_type": "ed_arrival"},
            start_source="last_mutation_sim_time",
            end_source="last_mutation_sim_time",
            # neither unit nor as set
        )


def test_derived_spec_elapsed_exactly_one_validates() -> None:
    """DerivedSpec with elapsed set passes exactly_one_derived."""
    spec = DerivedSpec(
        elapsed=ElapsedSpec(
            correlate_on="prop__visit_id",
            other_where={"prop__decision_type": "ed_arrival"},
            start_source="last_mutation_sim_time",
            end_source="last_mutation_sim_time",
            unit="minutes",
        )
    )
    assert spec.elapsed is not None
    assert spec.ordinal is None
    assert spec.timestamp is None


# ---------------------------------------------------------------------------
# other_where over `history`'s `value`
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def typed_bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The typed world with g0's `due` at the change no date."""
    return write_typed_emit(
        tmp_path_factory.mktemp("typed"),
        presentation_id_type=None,
        history_texts={("g0", "due", CHANGED_AT): "soon"},
    )


def _seconds_rows(
    bundle: Path,
    kind: str,
    property_name: str,
    other_where: dict[str, object],
    grain: str = "history_point",
    correlate_on: str = "record_id",
) -> list[dict[str, object]]:
    """The rows of a fact over one property's history: `id`, `at`, and the
    `seconds` from the `history` row `other_where` names."""
    elapsed = {
        "correlate_on": correlate_on,
        "other_where": other_where,
        "start_source": "sim_time",
        "end_source": "sim_time",
        "unit": "seconds",
    }
    fact = {
        "name": "fact",
        "role": "fact",
        "source": {"grain": grain, "kind": kind, "property": property_name},
        "key": ["id", "at"],
        "columns": [
            {"name": "id", "from": "record_id"},
            {"name": "at", "from": "sim_time"},
            {"name": "seconds", "derived": {"elapsed": elapsed}},
        ],
    }
    return export_dimensional_tables(
        bundle,
        {
            "title": "Test export",
            "mode": "dimensional",
            "dimensional": {"tables": [fact]},
        },
    ).rows["fact"]


def _seconds_from(bundle: Path, other_where: dict[str, object]) -> dict[str, object]:
    """Each gadget's seconds from the `history` row `other_where` names to its
    first `qty` row; NULL where it names none."""
    rows = _seconds_rows(bundle, "gadget", "qty", other_where)
    return {str(row["id"]): row["seconds"] for row in rows if row["at"] == 0}


_CHANGED = -CHANGED_AT / 10**9


@pytest.mark.parametrize(
    ("other_where", "found"),
    [
        pytest.param({"property": "due", "value": "2024-1-5"}, {"g0": 0.0}, id="date"),
        pytest.param({"property": "qty", "value": "05"}, {"g0": 0.0}, id="bigint"),
        pytest.param(
            {"property": "due", "value": ["2024-1-6", "2024-2-7"]},
            {"g1": 0.0, "g2": _CHANGED},
            id="list",
        ),
        pytest.param(
            {"property": "due", "value": [None]},
            {"g0": _CHANGED},
            id="unreadable-is-null",
        ),
        pytest.param(
            {"property": "state__sale", "value": "sold"},
            {"g0": _CHANGED, "g1": _CHANGED},
            id="varchar",
        ),
        pytest.param({"value": "05"}, {}, id="no-one-property-is-text"),
        pytest.param({"property": ["qty"], "value": "05"}, {"g0": 0.0}, id="list-one"),
        pytest.param(
            {"property": ["qty", None], "value": "05"},
            {"g0": 0.0},
            id="list-one-and-null",
        ),
        pytest.param(
            {"property": {"not_in": tracked_but("qty")}, "value": "05"},
            {"g0": 0.0},
            id="not_in-leaves-one",
        ),
        pytest.param(
            {"kind": ["gadget"], "property": "qty", "value": "05"},
            {"g0": 0.0},
            id="list-of-the-grain-s-kind",
        ),
        pytest.param(
            {"property": ["qty", "due"], "value": ["05", "2024-1-5"]},
            {},
            id="list-several-is-text",
        ),
        pytest.param(
            {"property": ["qty", "qyt"], "value": "05"},
            {},
            id="list-one-unknown-is-text",
        ),
        pytest.param(
            {"property": {"not_in": "due"}, "value": "05"},
            {},
            id="not_in-several-is-text",
        ),
    ],
)
def test_other_where_value_compares_as_the_propertys_type(
    typed_bundle: Path, other_where: dict[str, object], found: dict[str, float]
) -> None:
    """`value` is read as the declared type of the one property `other_where`
    leaves, named or not, so any spelling selects its row and an unreadable text
    is NULL; rows of no one property compare as text."""
    expected = {gadget: found.get(gadget) for gadget in GADGET_IDS}
    assert _seconds_from(typed_bundle, other_where) == expected


def test_other_where_value_the_property_cannot_hold_is_refused(
    typed_bundle: Path,
) -> None:
    """The load check types the element as the condition does."""
    with pytest.raises(
        PredicateValueUncastable,
        match=r"elapsed\.other_where\.value: '2024-13-01' does not cast to DATE",
    ):
        _seconds_from(typed_bundle, {"property": "due", "value": "2024-13-01"})


def test_other_where_value_of_a_one_element_list_is_cast_at_load(
    typed_bundle: Path,
) -> None:
    """`[qty]` refuses what `qty` refuses, with its text."""
    with pytest.raises(PredicateValueUncastable) as excinfo:
        _seconds_from(typed_bundle, {"property": ["qty"], "value": "few"})

    assert str(excinfo.value) == (
        "dimensional.tables[fact].columns[seconds].derived.elapsed.other_where.value:"
        " 'few' does not cast to BIGINT"
    )


@pytest.fixture(scope="module")
def declared_bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One patient under two tracked properties with a declared domain: `band`
    (low / high), `low` from 0, and `dose` (0 to 10), 5 from 0."""
    dest = tmp_path_factory.mktemp("declared")
    patient = TypeDecl(
        name="patient",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__band", "VARCHAR", history_tracked=True, temporal_class="tracked"
            ),
            prop_column(
                "prop__dose",
                "BIGINT",
                history_tracked=True,
                temporal_class="tracked",
                min=0,
                max=10,
            ),
        ),
    )
    write_emit(
        dest,
        types=(patient,),
        rows={
            "records__patient": [
                {
                    **structural_row("p1", 0, 0, 0, "listed", None),
                    "prop__band": "low",
                    "prop__dose": 5,
                }
            ],
            "history": [
                history_row("patient", "p1", "band", 0, "low"),
                history_row("patient", "p1", "dose", 0, "5"),
            ],
        },
        extra={"enum_domains": {"patient": {"band": enum_options("low", "high")}}},
    )
    return dest


@pytest.mark.parametrize(
    ("other_where", "refused"),
    [
        pytest.param(
            {"property": "band", "value": "hgih"},
            "'hgih' is not a declared value of patient.band.\n"
            "  Declared values: low, high.\n"
            "  Did you mean 'high'?",
            id="enum",
        ),
        pytest.param(
            {"property": "band", "value": ["low", "hgih"]},
            "'hgih' is not a declared value of patient.band.\n"
            "  Declared values: low, high.\n"
            "  Did you mean 'high'?",
            id="enum-in-list",
        ),
        pytest.param(
            {"kind": "patient", "property": "dose", "value": "11"},
            "'11' is above the declared maximum 10 of patient.dose.",
            id="max",
        ),
        pytest.param(
            {"property": "dose", "value": {"not_in": "-1"}},
            "'-1' is below the declared minimum 0 of patient.dose.",
            id="min-in-not_in",
        ),
        pytest.param(
            {"property": ["band"], "value": "hgih"},
            "'hgih' is not a declared value of patient.band.\n"
            "  Declared values: low, high.\n"
            "  Did you mean 'high'?",
            id="enum-of-a-one-element-list",
        ),
        pytest.param(
            {"property": {"not_in": "band"}, "value": "11"},
            "'11' is above the declared maximum 10 of patient.dose.",
            id="max-where-not_in-leaves-one",
        ),
    ],
)
def test_other_where_value_outside_the_propertys_domain_is_refused(
    declared_bundle: Path, other_where: dict[str, object], refused: str
) -> None:
    """With one property left, `value` is held to its declared values and
    bounds; the counterpart could match no row."""
    with pytest.raises(PredicateValueOutsideDomain) as excinfo:
        _seconds_rows(declared_bundle, "patient", "dose", other_where)

    assert str(excinfo.value) == (
        "dimensional.tables[fact].columns[seconds].derived.elapsed.other_where.value:\n"
        f"  {refused}"
    )


def test_other_where_value_is_of_the_one_property_the_kind_tracks(
    tmp_path: Path,
) -> None:
    """With no `property` named, a kind that tracks one leaves one."""
    write_predicate_emit(tmp_path)

    with pytest.raises(PredicateValueOutsideDomain) as excinfo:
        _seconds_rows(tmp_path, "patient", "band", {"value": "hgih"})

    assert str(excinfo.value) == (
        "dimensional.tables[fact].columns[seconds].derived.elapsed.other_where.value:\n"
        "  'hgih' is not a declared value of patient.band.\n"
        "  Declared values: low, high.\n"
        "  Did you mean 'high'?"
    )


@pytest.mark.parametrize(
    ("other_where", "seconds"),
    [
        pytest.param({"property": "band", "value": "low"}, 0.0, id="held"),
        pytest.param({"property": "band", "value": "high"}, None, id="held-by-no-row"),
        pytest.param({"property": "dose", "value": "10"}, None, id="at-the-bound"),
        pytest.param({"value": "hgih"}, None, id="no-property"),
        pytest.param(
            {"property": ["band", "dose"], "value": ["hgih", "5"]},
            0.0,
            id="list-of-properties",
        ),
    ],
)
def test_other_where_value_no_one_domain_refuses_is_accepted(
    declared_bundle: Path, other_where: dict[str, object], seconds: float | None
) -> None:
    """A declared value passes, held or not; without one named property there
    is no domain to hold `value` to."""
    (row,) = _seconds_rows(declared_bundle, "patient", "dose", other_where)

    assert row["seconds"] == seconds


# ---------------------------------------------------------------------------
# A bound of no numeric type
# ---------------------------------------------------------------------------


def _elapsed_fact(
    source: dict[str, object],
    other_where: dict[str, object],
    start_source: str,
    end_source: str,
) -> dict[str, object]:
    """A config of one fact over the gadget with an `elapsed`, `took`, from
    the rows `other_where` names."""
    history = "property" in source
    elapsed = {
        "correlate_on": "record_id",
        "other_where": other_where,
        "start_source": start_source,
        "end_source": end_source,
        "as": "interval",
    }
    fact = {
        "name": "fact",
        "role": "fact",
        "source": {"kind": "gadget", **source},
        "key": ["id", "at"] if history else ["id"],
        "columns": [
            {"name": "id", "from": "record_id"},
            *([{"name": "at", "from": "sim_time"}] if history else []),
            {"name": "took", "derived": {"elapsed": elapsed}},
        ],
    }
    return {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {"tables": [fact]},
    }


_QTY_POINTS: dict[str, object] = {"grain": "history_point", "property": "qty"}
_DUE_POINTS: dict[str, object] = {"grain": "history_point", "property": "due"}
_DUE_INTERVALS: dict[str, object] = {"grain": "history_interval", "property": "due"}
_RECORDS: dict[str, object] = {"grain": "records"}


_ACTIVE: dict[str, object] = {"active": "true"}
_QTY_AND_PRICE: dict[str, object] = {"property": ["qty", "price"]}


@pytest.mark.parametrize(
    ("source", "other_where", "start_source", "end_source", "refused"),
    [
        pytest.param(
            _QTY_POINTS,
            {"property": "due"},
            "value",
            "sim_time",
            "start_source: 'value' is DATE",
            id="date-start",
        ),
        pytest.param(
            _QTY_POINTS,
            {"property": ["due"]},
            "value",
            "sim_time",
            "start_source: 'value' is DATE",
            id="date-start-of-a-list",
        ),
        pytest.param(
            _QTY_POINTS,
            {"property": {"not_in": tracked_but("due")}},
            "value",
            "sim_time",
            "start_source: 'value' is DATE",
            id="date-start-left-by-a-not_in",
        ),
        pytest.param(
            _DUE_POINTS,
            {"property": "qty"},
            "sim_time",
            "value",
            "end_source: 'value' is DATE",
            id="date-end",
        ),
        pytest.param(
            _DUE_INTERVALS,
            {"property": "qty"},
            "sim_time",
            "value",
            "end_source: 'value' is DATE",
            id="date-interval-end",
        ),
        pytest.param(
            _RECORDS,
            _ACTIVE,
            "prop__due",
            "last_mutation_sim_time",
            "start_source: 'prop__due' is DATE",
            id="date-records-start",
        ),
        pytest.param(
            _RECORDS,
            _ACTIVE,
            "last_mutation_sim_time",
            "prop__made",
            "end_source: 'prop__made' is DATE",
            id="date-records-end",
        ),
        pytest.param(
            _QTY_POINTS,
            {"property": "tag"},
            "value",
            "sim_time",
            "start_source: 'value' is UUID",
            id="uuid",
        ),
        pytest.param(
            _QTY_POINTS,
            {"property": "ok"},
            "value",
            "sim_time",
            "start_source: 'value' is BOOLEAN",
            id="boolean",
        ),
        pytest.param(
            _QTY_POINTS,
            _QTY_AND_PRICE,
            "value",
            "sim_time",
            "start_source: 'value' is VARCHAR",
            id="no-one-property-is-text",
        ),
    ],
)
def test_bound_of_no_numeric_type_is_refused_with_its_config_path(
    typed_bundle: Path,
    source: dict[str, object],
    other_where: dict[str, object],
    start_source: str,
    end_source: str,
    refused: str,
) -> None:
    """Refused at load, not a conversion error. At the start `value` is of
    the property `other_where` names, at the end of the grain's."""
    path = r"dimensional\.tables\[fact\]\.columns\[took\]\.derived\.elapsed\."
    with pytest.raises(ExportError, match=f"^{path}{refused} here.*name a sim time"):
        export_dimensional_tables(
            typed_bundle, _elapsed_fact(source, other_where, start_source, end_source)
        )


@pytest.mark.parametrize(
    "named",
    ["qty", ["qty"], {"not_in": tracked_but("qty")}],
    ids=["scalar", "list-one", "left-by-a-not_in"],
)
def test_grain_s_date_does_not_refuse_a_start_of_another_property(
    typed_bundle: Path, named: object
) -> None:
    """Over a `due` grain, a start over the `qty` rows' `value` is BIGINT."""
    config = _elapsed_fact(_DUE_POINTS, {"property": named}, "value", "sim_time")

    rows = export_dimensional_tables(typed_bundle, config).rows["fact"]

    assert {row["id"]: row["took"] for row in rows if row["at"] == CHANGED_AT} == {
        gadget: timedelta(days=10) - timedelta(microseconds=1) for gadget in GADGET_IDS
    }


def _write_one_tracked_emit(dest: Path, sql_type: str, text: str) -> None:
    """One gadget whose kind tracks `level` alone, at `text` from 0."""
    gadget = TypeDecl(
        name="gadget",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__level", sql_type, history_tracked=True, temporal_class="tracked"
            ),
        ),
    )
    row = {**structural_row("g0", 0, 0, 0, "listed", None), "prop__level": text}
    write_emit(
        dest,
        types=(gadget,),
        rows={
            "records__gadget": [row],
            "history": [history_row("gadget", "g0", "level", 0, text)],
        },
    )


_LEVEL_FROM_UNNAMED = _elapsed_fact(
    {"grain": "history_point", "property": "level"},
    {"kind": "gadget"},
    "value",
    "sim_time",
)
"""An `elapsed` from the `value` of the one property the gadget tracks."""


def test_start_over_an_unnamed_numeric_property_is_measured(tmp_path: Path) -> None:
    """The kind's one property is a BIGINT, so its value is an instant."""
    _write_one_tracked_emit(tmp_path, "BIGINT", "-5000")

    (row,) = export_dimensional_tables(tmp_path, _LEVEL_FROM_UNNAMED).rows["fact"]

    assert row["took"] == timedelta(microseconds=5)


def test_start_over_an_unnamed_date_property_is_refused(tmp_path: Path) -> None:
    """The kind's one property is a DATE, and the refusal says so."""
    _write_one_tracked_emit(tmp_path, "DATE", "2024-01-05")

    with pytest.raises(ExportError, match="start_source: 'value' is DATE here"):
        export_dimensional_tables(tmp_path, _LEVEL_FROM_UNNAMED)


def test_absent_bound_is_reported_as_absent(typed_bundle: Path) -> None:
    """The type check looks each bound up unguarded, so the check that the
    column exists answers first."""
    config = _elapsed_fact(_QTY_POINTS, {"property": "due"}, "begun", "sim_time")
    with pytest.raises(ExportError, match="start_source 'begun' not found"):
        export_dimensional_tables(typed_bundle, config)


def _check_bound_of_type(dest: Path, sql_type: str) -> None:
    """Run the load check over an `elapsed` starting at a `sql_type` column."""
    kind = EngineKindDecl(
        name=_KIND,
        role="fact",
        description="A decision taken on a visit",
        columns=(
            *decision_columns(("visit",)),
            constant_property("begun", sql_type),
        ),
    )
    write_emit(
        dest,
        types=(_VISIT,),
        lifecycles=(_CARE,),
        engine_kinds=(kind,),
        rows={_TABLE: []},
    )
    col = ColumnDecl(
        name="took",
        derived=DerivedSpec(
            elapsed=ElapsedSpec(
                correlate_on="record_id",
                other_where={"active": "true"},
                start_source="prop__begun",
                end_source="last_mutation_sim_time",
                unit="hours",
            )
        ),
    )
    with open_emit(dest) as emit:
        check_elapsed_bounds_are_numeric(
            col, _make_table_decl_with(col), _TABLE, emit.sidecar
        )


@pytest.mark.parametrize(
    "sql_type",
    [
        "BIGINT",
        "bigint",
        "HUGEINT",
        "UINTEGER",
        "DOUBLE",
        pytest.param(
            "REAL",
            marks=pytest.mark.nonconformant_emit(
                checks={"C2"},
                reason="the sidecar says REAL where the catalog says FLOAT: the "
                "check reads the sidecar's name, and that spelling is the subject",
            ),
        ),
        "DECIMAL(10,2)",
    ],
)
def test_numeric_bound_is_accepted(tmp_path: Path, sql_type: str) -> None:
    """Every numeric family is a bound, in any case of its name."""
    _check_bound_of_type(tmp_path, sql_type)


@pytest.mark.parametrize(
    "sql_type",
    ["date", "TIME", "TIMESTAMP WITH TIME ZONE", "INTERVAL", "VARCHAR", "BIGINT[]"],
)
def test_bound_of_any_other_type_is_refused(tmp_path: Path, sql_type: str) -> None:
    """The rule lists what it accepts, so a type nobody listed is refused."""
    with pytest.raises(
        ExportError, match=re.escape(f"'prop__begun' is {sql_type} here")
    ):
        _check_bound_of_type(tmp_path, sql_type)


@pytest.mark.parametrize(
    ("dropped", "source", "start_source", "end_source"),
    [
        pytest.param("qty", _DUE_POINTS, "value", "sim_time", id="number-start"),
        pytest.param("qty", _QTY_POINTS, "sim_time", "value", id="number-end"),
        pytest.param("due", _QTY_POINTS, "value", "sim_time", id="date-start"),
        pytest.param("due", _DUE_POINTS, "sim_time", "value", id="date-end"),
    ],
)
def test_bound_over_a_dropped_property_reads_its_history(
    tmp_path: Path,
    dropped: str,
    source: dict[str, object],
    start_source: str,
    end_source: str,
) -> None:
    """A corrupt run dropped the property's records column, so its `history`
    has no declared type to refuse: numbers measure as on the clean bundle, a
    text that is no number is NULL."""
    (tmp_path / "clean").mkdir()
    clean = write_typed_emit(
        tmp_path / "clean", presentation_id_type=None, history_texts={}
    )
    drop = SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__gadget"),
        drop=[f"prop__{dropped}"],
    )
    marked = write_drifted_bundle(clean, drop, tmp_path / "marked")
    config = _elapsed_fact(source, {"property": dropped}, start_source, end_source)

    rows = export_dimensional_tables(marked, config).rows["fact"]

    assert len(rows) == 2 * len(GADGET_IDS)
    if dropped == "due":
        assert {row["took"] for row in rows} == {None}
    else:
        assert all(row["took"] is not None for row in rows)
        assert rows == export_dimensional_tables(clean, config).rows["fact"]


@pytest.mark.parametrize(
    "other_where",
    [
        pytest.param({"value": "low"}, id="unnamed"),
        pytest.param({"property": {"not_in": "gone"}, "value": "low"}, id="not_in"),
        pytest.param({"property": ["band", "dose"], "value": "low"}, id="list"),
        pytest.param({"property": ["band"], "value": "low"}, id="the-dropped-named"),
        pytest.param({"property": ["dose"], "value": "05"}, id="the-other-named"),
    ],
)
def test_dropped_property_leaves_value_as_text_unless_another_is_named(
    tmp_path: Path, declared_bundle: Path, other_where: dict[str, object]
) -> None:
    """With `band`'s column dropped the patient's columns show `dose` alone,
    but `history` still holds `band`'s rows: `low` selects one, not refused as
    no BIGINT. `dose` named is still read as its type."""
    drop = SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__patient"),
        drop=["prop__band"],
    )
    marked = write_drifted_bundle(declared_bundle, drop, tmp_path / "marked")

    (row,) = _seconds_rows(marked, "patient", "dose", other_where)

    assert row["seconds"] == 0.0


# ---------------------------------------------------------------------------
# correlate_on `history`'s `value`
# ---------------------------------------------------------------------------

_FIRST_VALUES = {(gadget, at): 0.0 for gadget in GADGET_IDS for at in (0, CHANGED_AT)}
"""The seconds of every `qty` row whose value no earlier row has."""


def _write_correlated_emit(dest: Path) -> Path:
    """The typed world with one `qty` no BIGINT, one another spelling of an
    earlier one, and `price` and `due` texts that name some `qty`."""
    return write_typed_emit(
        dest,
        presentation_id_type=None,
        history_texts={
            ("g1", "qty", 0): "five",
            ("g2", "qty", CHANGED_AT): "05",
            ("g2", "price", 0): "7.0",
            ("g3", "price", 0): "5.4",
            ("g3", "due", 0): "8",
        },
    )


_CORRELATED = pytest.mark.nonconformant_emit(
    checks={"C6"},
    reason="the texts a corrupt run writes: `five` is no BIGINT, `05` is not its "
    "record's `qty`",
)
"""The marker of a test over `_write_correlated_emit`."""


@_CORRELATED
@pytest.mark.parametrize("grain", ["history_point", "history_interval"])
@pytest.mark.parametrize(
    ("other_where", "seconds"),
    [
        pytest.param(
            {"property": "qty"},
            {
                **_FIRST_VALUES,
                ("g1", 0): None,
                ("g2", CHANGED_AT): CHANGED_AT / 10**9,
            },
            id="same-type-by-value",
        ),
        pytest.param(
            {"property": "price"},
            {**dict.fromkeys(_FIRST_VALUES), ("g2", 0): 0.0},
            id="other-number-by-value",
        ),
        pytest.param(
            {"property": "due"},
            {**dict.fromkeys(_FIRST_VALUES), ("g3", 0): 0.0},
            id="other-type-by-text",
        ),
        pytest.param(
            {"kind": "gadget"},
            {**_FIRST_VALUES, ("g1", 0): None},
            id="several-properties-by-text",
        ),
    ],
)
def test_correlation_on_a_history_value(
    tmp_path: Path,
    grain: str,
    other_where: dict[str, object],
    seconds: dict[tuple[str, int], float | None],
) -> None:
    """The seconds since a row `other_where` names first had the grain's value.

    `five` is no BIGINT, so it is NULL and matches no row, itself included.
    g2's later `05` is g0's 5 among the `qty` rows. Among the `price` rows 7.0
    is a 7 and 5.4 is no 5; the `due` row holding `8` matches by its text."""
    bundle = _write_correlated_emit(tmp_path)

    rows = _seconds_rows(
        bundle, "gadget", "qty", other_where, grain=grain, correlate_on="value"
    )

    assert {(row["id"], row["at"]): row["seconds"] for row in rows} == seconds
    assert len(rows) == len(seconds)


@_CORRELATED
def test_correlation_of_a_double_on_an_integer(tmp_path: Path) -> None:
    """A DOUBLE's 7.0 is the `qty` 7, and `5` and `05` are one match, so no
    fact row is doubled."""
    bundle = _write_correlated_emit(tmp_path)

    rows = _seconds_rows(
        bundle, "gadget", "price", {"property": "qty"}, correlate_on="value"
    )

    assert len(rows) == 2 * len(GADGET_IDS)
    assert {(row["id"], row["at"]) for row in rows if row["seconds"] == 0.0} == {
        ("g2", 0)
    }
    assert sum(row["seconds"] is None for row in rows) == len(rows) - 1
