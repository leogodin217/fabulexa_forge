"""Claim 6: each oracle's verdict equals `validate`'s.

Every emit is driven with its whole-emit draft set (one probe draft per cell,
before equal to after), so every subject is reached; the set of checks the
oracles declare must then equal the set of the seven checks `validate` fails.
The cases are the passing spanning fixture, every spanning variant failing one
of the seven checks, two row defects for the checks no spanning variant breaks
directly (C10, C16), and tied `history` series carrying a NULL value (C6's
`value DESC` tie-break against a NULL anchor or records cell).

A variant whose defect edits `base.json` alone writes no row an act can
reach: it is out of every oracle's domain and listed in `SIDECAR_ONLY`, never
skipped silently.

The nine oracles of the other checks (C3, C12, C17 to C23) are driven with the whole-emit draft set plus one column probe per
column (each retyped to its own type), over every spanning variant failing
one of the nine; a check failing through a registry, the table set or a column
attribute no drift changes is listed in `REGISTRY_ONLY`. Three
base.json edits of the passing fixture reach the oracles' mirrored skips (a
lifecycle listed but unregistered, a type without origins, an element kind
without a records table). Since no
variant drifts a column the corrupter's way, C3 and C12 are also decided on
drifted copies of the conformance and dimensional spanning fixtures, the
drifted working set written and validated.
"""

from __future__ import annotations

import json
from functools import partial
from typing import TYPE_CHECKING, Any

import pytest
from _support.emit_rows import history_row, structural_row
from _support.sidecar_builder import (
    Defect,
    OriginDecl,
    TypeDecl,
    prop_column,
    write_emit,
)
from _support.spanning import write_spanning
from reader._fixtures_build import build_spanning, build_spanning_variant
from reader._spanning_variants import SPANNING_VARIANTS, SpanningVariant

from .._bindings import BINDINGS, build_decision_bindings
from ._working import (
    CODES,
    NEW_CODES,
    NEW_ORACLES,
    drifted_verdicts,
    verdicts,
    whole_emit_column_drafts,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path
    from typing import Literal

    import duckdb

SIDECAR_ONLY = frozenset(
    {
        "c9_pinned_type_without_table",
        "c13_attribute_on_origin",
        "c13_attribute_on_origin_number",
        "c13_attribute_on_ref_kind",
        "c13_attribute_on_ref_index",
        "c13_attribute_on_join_index",
    }
)
"""Variants failing one of the seven checks through the sidecar alone: no act
reaches them (out of scope)."""

_RELEVANT = tuple(v for v in SPANNING_VARIANTS if v.fails & CODES)
_REACHABLE = tuple(v for v in _RELEVANT if v.defect.name not in SIDECAR_ONLY)


def _execute(conn: duckdb.DuckDBPyConnection, statements: Sequence[str]) -> None:
    for statement in statements:
        conn.execute(statement)


def _row_variant(name: str, statement: str, fails: str) -> SpanningVariant:
    """A spanning variant breaking one check by one UPDATE of its rows."""
    return SpanningVariant(
        defect=Defect(name=name, database=partial(_execute, statements=(statement,))),
        clause=name,
        fails=frozenset({fails}),
    )


_ROW_VARIANTS = (
    _row_variant(
        "c10_holder_interval_backwards",
        "UPDATE membership__ward__capacity__holders SET left_sim_time = 10"
        " WHERE join_index = 1",
        "C10",
    ),
    _row_variant(
        "c10_holder_names_no_record",
        "UPDATE membership__ward__capacity__holders SET member__subject__id = 'a99'"
        " WHERE join_index = 0",
        "C10",
    ),
    _row_variant(
        "c16_queue_serves_outside_domain",
        "UPDATE records__engine__queue SET prop__serves = 'x' WHERE record_id = 'c01'",
        "C16",
    ),
)


def _item_type() -> TypeDecl:
    return TypeDecl(
        name="item",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__status",
                "VARCHAR",
                history_tracked=True,
                temporal_class="tracked",
            ),
        ),
    )


def build_tied_series(
    dest: Path, *, values: Sequence[str | None], records: str | None
) -> None:
    """One `item` record whose `status` series holds `values` all at its
    genesis tick 0, its records cell `records`; written as a defect, for a tie
    breaks C22 and a cell off the tie-break's value C6."""
    write_emit(
        dest,
        types=(_item_type(),),
        rows={
            "records__item": [
                {
                    **structural_row("i0", 0, 0, 0, "listed", None),
                    "prop__status": records,
                }
            ],
            "history": [history_row("item", "i0", "status", 0, v) for v in values],
        },
        defect=Defect(name="tied_series"),
    )


_TIED_SERIES: tuple[tuple[str, Sequence[str | None], str | None], ...] = (
    ("tie_null_records_value", ("x", None), "x"),
    ("tie_null_records_null", ("x", None), None),
    ("tie_null_records_other", ("x", None), "y"),
    ("null_only_records_null", (None,), None),
    ("null_only_records_value", (None,), "x"),
)
"""(name, the tied values at tick 0, the records cell)."""

_TIED_CHECKS: dict[str, frozenset[str]] = {
    "tie_null_records_value": frozenset({"C22"}),
    "tie_null_records_null": frozenset({"C6", "C22"}),
    "tie_null_records_other": frozenset({"C6", "C22"}),
    "null_only_records_value": frozenset({"C6"}),
}
"""The checks each failing tied series breaks: C22 by the tie, C6 where the
records cell is not the value the tie-break picks."""


def _tied_marks(name: str) -> tuple[pytest.MarkDecorator, ...]:
    """The marker of a tied series that breaks a check."""
    if name not in _TIED_CHECKS:
        return ()
    return (
        pytest.mark.nonconformant_emit(
            checks=_TIED_CHECKS[name],
            reason="tied rows, or a records cell off the value the tie-break picks: "
            "the verdict the oracles must share",
        ),
    )


def _cases() -> list[object]:
    """(builder, the seven checks `validate` must fail, or None where the
    case's own test pins it)."""
    cases: list[object] = [
        pytest.param(build_spanning, frozenset(), id="spanning_passing")
    ]
    cases.extend(
        pytest.param(
            partial(build_spanning_variant, variant=v),
            v.fails & CODES,
            id=v.defect.name,
        )
        for v in (*_REACHABLE, *_ROW_VARIANTS)
    )
    cases.extend(
        pytest.param(
            partial(build_tied_series, values=values, records=records),
            None,
            marks=_tied_marks(name),
            id=name,
        )
        for name, values, records in _TIED_SERIES
    )
    return cases


@pytest.mark.parametrize(("build", "expected"), _cases())
def test_oracle_verdict_equals_validate(
    tmp_path: Path,
    build: Callable[[Path], None],
    expected: frozenset[str] | None,
) -> None:
    """The checks the oracles declare are exactly the seven `validate` fails;
    a variant fails its named checks, so failing verdicts are decided too."""
    build(tmp_path)

    failing, declared = verdicts(tmp_path)

    assert declared == failing
    if expected is not None:
        assert failing == expected


def test_tied_series_cover_both_c6_verdicts(tmp_path: Path) -> None:
    """The tied-NULL series include a C6 pass and a C6 fail under validate."""
    c6_verdicts = set()
    for name, values, records in _TIED_SERIES:
        dest = tmp_path / name
        dest.mkdir()
        build_tied_series(dest, values=values, records=records)
        failing, _declared = verdicts(dest)
        c6_verdicts.add("C6" in failing)

    assert c6_verdicts == {True, False}


def test_sidecar_only_variants_are_exactly_those_no_act_reaches() -> None:
    """The out-of-scope list names exactly the variants failing one of the
    seven checks whose defect writes no row: a new variant must be placed."""
    sidecar_only = {v.defect.name for v in _RELEVANT if v.defect.database is None}

    assert sidecar_only == SIDECAR_ONLY


# ---------------------------------------------------------------------------
# The nine oracles of the other checks
# ---------------------------------------------------------------------------

REGISTRY_ONLY: dict[str, frozenset[str]] = {
    "c3_name_in_both_registries": frozenset({"C3"}),
    "c3_record_kind_not_a_kind": frozenset({"C3"}),
    "c3_engine_owned_mismatch": frozenset({"C3"}),
    "c3_kind_without_records_table": frozenset({"C3", "C12"}),
    "c3_membership_not_collections": frozenset({"C3"}),
    "c5_missing_record_index": frozenset({"C23"}),
    "c12_initial_state_not_a_state": frozenset({"C12"}),
    "c12_duplicate_state_names": frozenset({"C12"}),
    "c12_deactivates_record_on_non_terminal": frozenset({"C12"}),
    "c12_state_domain_out_of_order": frozenset({"C12"}),
    "c12_engine_kind_engine_written": frozenset({"C12"}),
    "c12_emptied_on_untracked": frozenset({"C12"}),
    "c12_emptied_on_engine_written": frozenset({"C12"}),
    "c12_emptied_on_engine_kind": frozenset({"C12"}),
    "c15_machinery_true": frozenset({"C12"}),
}
"""Variants failing one of the nine checks through a registry, the table set
(a lifecycle's states, an engine kind's entry, a name in two registries, a
missing or extra table), a structural column no drift reaches or a column
attribute no drift changes
(`may_be_emptied` beside what excludes it: a drift changes a column's name
and type alone), with the checks so failed: no act reaches them (out of
scope)."""

NO_ROW_IDENTITY = frozenset({"c4_membership_without_join_index"})
"""Variants whose membership rows lack `join_index`, a column of the row
identity every act and oracle addresses a membership row by: no oracle can
be driven over them (out of scope; `corrupt` refuses any source failing a
check, so none reaches the oracles)."""

_NEW_RELEVANT = tuple(
    v
    for v in SPANNING_VARIANTS
    if v.fails & NEW_CODES and v.defect.name not in NO_ROW_IDENTITY
)


def _unregister_care(raw: dict[str, Any]) -> None:
    """The `care` lifecycle dropped from the registry; patient still lists
    it, so C12 fails; C18 skips its lifecycle rows and fails its role rows,
    whose roles nothing declares."""
    del raw["lifecycles"]["care"]


def _ward_without_origins(raw: dict[str, Any]) -> None:
    """Ward declares no origin: every ward row's origin is unknown."""
    raw["types"]["ward"]["origins"] = {}


def _element_kind_without_table(raw: dict[str, Any]) -> None:
    """The waiters' `elem__eligible` also lists a kind with no records
    table (and no registry entry)."""
    for table in raw["tables"]:
        for column in table["columns"]:
            if column["name"] == "elem__eligible":
                column["references_kinds"] = ["nowhere", "ward"]


def build_edited_spanning(dest: Path, edit: Callable[[dict[str, Any]], None]) -> None:
    """The passing spanning fixture with `edit` applied to its base.json:
    a sidecar state no spanning variant carries, whose rows the acts
    reach."""
    build_spanning(dest)
    sidecar = dest / "base.json"
    raw = json.loads(sidecar.read_text())
    edit(raw)
    sidecar.write_text(json.dumps(raw))


_SIDECAR_EDITS = (
    pytest.param(
        partial(build_edited_spanning, edit=_unregister_care),
        frozenset({"C12", "C18"}),
        frozenset(),
        marks=pytest.mark.nonconformant_emit(
            checks={"C12", "C18"},
            reason="patient lists a lifecycle no registry entry declares: the oracles' "
            "skip of its lifecycle rows, and not of its roles, is the subject",
        ),
        id="lifecycle_listed_but_unregistered",
    ),
    pytest.param(
        partial(build_edited_spanning, edit=_ward_without_origins),
        frozenset({"C19"}),
        frozenset(),
        marks=pytest.mark.nonconformant_emit(
            checks={"C1", "C19"},
            reason="ward declares no origin: the schema refuses the empty origins (C1) "
            "and no ward row's origin is known (C19), the oracles' verdict on which is "
            "the subject",
        ),
        id="type_without_origins",
    ),
    pytest.param(
        partial(build_edited_spanning, edit=_element_kind_without_table),
        frozenset({"C3"}),
        frozenset(),
        marks=pytest.mark.nonconformant_emit(
            checks={"C3"},
            reason="an element column lists a kind with no records table: the oracles' "
            "skip of that kind is the subject",
        ),
        id="element_kind_without_records_table",
    ),
)
"""Sidecar edits reaching the oracles' mirrored skips: (builder, the nine
checks `validate` fails, the registry-only ones)."""


@pytest.mark.parametrize(
    ("build", "expected", "unreachable"),
    [
        pytest.param(
            build_spanning, frozenset(), frozenset(), id="conformance_passing"
        ),
        pytest.param(
            partial(write_spanning, defect=None),
            frozenset(),
            frozenset(),
            id="dimensional_passing",
        ),
        pytest.param(
            build_decision_bindings, frozenset(), frozenset(), id="bindings_passing"
        ),
        *(
            pytest.param(
                partial(build_spanning_variant, variant=v),
                v.fails & NEW_CODES,
                REGISTRY_ONLY.get(v.defect.name, frozenset()),
                id=v.defect.name,
            )
            for v in _NEW_RELEVANT
        ),
        *_SIDECAR_EDITS,
    ],
)
def test_new_oracle_verdict_equals_validate(
    tmp_path: Path,
    build: Callable[[Path], None],
    expected: frozenset[str],
    unreachable: frozenset[str],
) -> None:
    """The nine oracles declare exactly the nine checks `validate` fails, but
    for a variant's registry-only checks; a variant fails its named checks,
    so failing verdicts are decided too."""
    build(tmp_path)

    failing, declared = verdicts(tmp_path, NEW_ORACLES, whole_emit_column_drafts)

    assert failing == expected
    assert declared == failing - unreachable


def test_registry_only_names_relevant_variants() -> None:
    """Every registry-only entry names a variant failing those checks."""
    fails = {v.defect.name: v.fails for v in _NEW_RELEVANT}

    assert all(
        codes <= fails.get(name, frozenset()) for name, codes in REGISTRY_ONLY.items()
    )


_DRIFTS = (
    pytest.param(
        partial(write_spanning, defect=None),
        "rename",
        "records__customer",
        "prop__state__loyalty",
        frozenset({"C12", "C18"}),
        id="dimensional_rename_lifecycle_state",
    ),
    pytest.param(
        partial(write_spanning, defect=None),
        "drop",
        "records__order",
        "prop__run__fulfilment",
        frozenset({"C12", "C18"}),
        id="dimensional_drop_lifecycle_run",
    ),
    pytest.param(
        partial(write_spanning, defect=None),
        "drop",
        "records__courier",
        "prop__capacity__units",
        frozenset({"C12"}),
        id="dimensional_drop_capacity_units",
    ),
    pytest.param(
        partial(write_spanning, defect=None),
        "rename",
        "records__depot",
        "prop__booking__horizon",
        frozenset({"C12"}),
        id="dimensional_rename_booking_horizon",
    ),
    pytest.param(
        build_spanning,
        "rename",
        "records__engine__queue",
        "prop__serves",
        frozenset({"C3"}),
        id="conformance_rename_ids_of_kind_in_column",
    ),
    pytest.param(
        build_spanning,
        "drop",
        "records__engine__queue",
        "prop__serves",
        frozenset({"C3"}),
        id="conformance_drop_ids_of_kind_in_column",
    ),
    pytest.param(
        build_spanning,
        "rename",
        "records__ward",
        "prop__name",
        frozenset(),
        id="conformance_rename_author_column",
    ),
    pytest.param(
        build_spanning,
        "rename",
        "membership__patient__roles__bound",
        "elem__role_name",
        frozenset({"C18"}),
        id="conformance_rename_role_name",
    ),
    pytest.param(
        partial(write_spanning, defect=None),
        "drop",
        "membership__order__roles__bound",
        "elem__role_name",
        frozenset(),
        id="dimensional_drop_role_name_of_empty_table",
    ),
    pytest.param(
        build_decision_bindings,
        "drop",
        BINDINGS,
        "elem__role_name",
        frozenset({"C18"}),
        id="bindings_drop_role_name",
    ),
)
"""Decision 10's drifts, the role columns', and two breaking nothing: (builder, change, table,
column, the nine checks the written output fails)."""


@pytest.mark.parametrize(("build", "change", "table", "column", "expected"), _DRIFTS)
def test_drift_verdict_equals_validate(
    tmp_path: Path,
    build: Callable[[Path], None],
    change: Literal["rename", "drop"],
    table: str,
    column: str,
    expected: frozenset[str],
) -> None:
    """One column act's declared checks equal those the written output
    fails."""
    source, output = tmp_path / "source", tmp_path / "output"
    source.mkdir()
    build(source)

    failing, declared = drifted_verdicts(source, output, change, table, column)

    assert declared == failing == expected
