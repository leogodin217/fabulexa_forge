"""Tests for the load check of an operation's `target.where` and correlated
placement values: what it refuses, before any row is read and in an export's
words; what it accepts; which columns an earlier operation or an earlier run
frees from their domain; and that every published corrupt config passes it."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from _support.corrupt_runs import run_corrupt
from _support.dimensional_export import export_dimensional_tables
from _support.emit_rows import role_elements
from _support.predicate_emit import WARD_VALUES, write_predicate_emit
from _support.sidecar_builder import (
    EngineKindDecl,
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    decision_columns,
    enum_options,
    prop_column,
    reference_columns,
)
from _support.source_export import export_source_tables
from _support.typed_world import tracked_but, write_typed_emit
from recipes._recipe_fixture import build_recipe_emit

from fabulexa_forge.config.loader import load_corrupt_config
from fabulexa_forge.config.models import CorruptConfig
from fabulexa_forge.corrupters import engine
from fabulexa_forge.corrupters.engine import corrupt_emit
from fabulexa_forge.corrupters.validate import validate_corrupt_config
from fabulexa_forge.errors import (
    CorruptValidationError,
    PredicateSelectsNothing,
    PredicateValueOutsideDomain,
    PredicateValueUncastable,
)
from fabulexa_forge.predicate_values import single_tracked_property
from fabulexa_forge.reader.emit import open_emit

from ._helpers import declared_sidecar

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from fabulexa_forge.reader.sidecar import Sidecar

_REPO_ROOT = Path(__file__).resolve().parents[2]

_PATIENTS: dict[str, object] = {"table": "records__patient"}
_BEDS: dict[str, object] = {"table": "records__bed"}
_HISTORY: dict[str, object] = {"table": "history"}
_ALL_RECORDS: dict[str, object] = {"category": "records"}

_EXPORT_REFUSALS = (
    PredicateValueOutsideDomain,
    PredicateValueUncastable,
    PredicateSelectsNothing,
)
"""What an export's value check raises."""

# ---------------------------------------------------------------------------
# Fixtures and operations
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def predicate_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The predicate fixture emit: every column with a declared domain."""
    return write_predicate_emit(tmp_path_factory.mktemp("predicate"))


@pytest.fixture(scope="module")
def typed_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The typed world, conformant."""
    return write_typed_emit(
        tmp_path_factory.mktemp("typed"), presentation_id_type=None, history_texts={}
    )


@pytest.fixture(scope="module")
def bed_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The recipes' bed world."""
    dest = tmp_path_factory.mktemp("bed")
    build_recipe_emit(dest)
    return dest


def _duplicate(
    target: Mapping[str, object], where: Mapping[str, object]
) -> dict[str, object]:
    """A duplicate_rows copying every row of `target` that `where` selects."""
    return {
        "kind": "duplicate_rows",
        "target": {**target, "where": dict(where)},
        "amount": {"rate": 1.0},
    }


def _write(
    target: Mapping[str, object],
    columns: Sequence[str],
    mutation: Mapping[str, object],
) -> dict[str, object]:
    """A mutate_cells over every cell of `columns` in `target`."""
    return {
        "kind": "mutate_cells",
        "target": {**target, "columns": list(columns)},
        "amount": {"rate": 1.0},
        "mutation": dict(mutation),
    }


def _sentinel(value: str) -> dict[str, object]:
    """A mutation writing `value`."""
    return {"kind": "sentinel", "value": value}


def _drift(table: str, action: Mapping[str, object]) -> dict[str, object]:
    """A schema_drift running `action` over `table`."""
    return {"kind": "schema_drift", "target": {"table": table}, **action}


def _config(operations: Sequence[Mapping[str, object]]) -> CorruptConfig:
    """A config of `operations`, each as an author writes it."""
    return CorruptConfig.model_validate({"seed": 1, "operations": list(operations)})


def _accept(emit_dir: Path, operations: Sequence[Mapping[str, object]]) -> None:
    """Run the load checks of `operations` against an emit's sidecar."""
    with open_emit(emit_dir) as emit:
        validate_corrupt_config(_config(operations), emit.sidecar)


def _refusal(sidecar: Sidecar, operations: Sequence[Mapping[str, object]]) -> str:
    """The message the load checks refuse `operations` with."""
    with pytest.raises(CorruptValidationError) as excinfo:
        validate_corrupt_config(_config(operations), sidecar)
    return str(excinfo.value)


def _refusal_over(emit_dir: Path, operations: Sequence[Mapping[str, object]]) -> str:
    """The message `operations` are refused with against an emit's sidecar."""
    with open_emit(emit_dir) as emit:
        return _refusal(emit.sidecar, operations)


def _units_selected(
    emit_dir: Path, operations: Sequence[Mapping[str, object]], out: Path
) -> list[int]:
    """Run `operations` over an emit; the units each one selected."""
    with open_emit(emit_dir) as emit:
        report = corrupt_emit(emit, _config(operations), out)
    return [outcome.units_selected for outcome in report.outcomes]


# ---------------------------------------------------------------------------
# Refused before a row is read, in an export's words
# ---------------------------------------------------------------------------


class _RowsRead(Exception):
    """The run passed its load checks and went on to read the source's rows."""


def _rows_read(emit: object) -> None:
    """Stand in for the step that opens the working connection and reads every
    source table."""
    del emit
    raise _RowsRead


def _refused_before_rows(
    emit_dir: Path,
    operation: Mapping[str, object],
    out: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> str:
    """The message a corrupt run refuses `operation` with, having read no row
    and written nothing."""
    monkeypatch.setattr(engine, "_materialize_state", _rows_read)
    with pytest.raises(CorruptValidationError) as excinfo:
        run_corrupt(emit_dir, [operation], out, 1)
    assert not out.exists()
    return str(excinfo.value)


def _after(message: str, location: str) -> str:
    """What `message` says after the config `location` it opens with."""
    assert message.startswith(f"{location}:"), message
    return message.removeprefix(location)


def _source_refusal(
    emit_dir: Path, out: Path, kind: str, unit: Mapping[str, object], entry: str
) -> str:
    """What a source export of `kind`, narrowed by `unit`, says of `entry`
    when it refuses it."""
    table = {"name": "t", "kind": kind, **unit}
    with pytest.raises(_EXPORT_REFUSALS) as excinfo:
        export_source_tables(
            emit_dir,
            {"title": "Test export", "mode": "source", "source": {"tables": [table]}},
            out,
        )
    return _after(str(excinfo.value), f"source.tables[t].{entry}")


def _history_grain_refusal(
    emit_dir: Path, kind: str, property_name: str, value: object
) -> str:
    """What a fact over one property's history says of its `where: {value}`
    when it refuses it."""
    fact = {
        "name": "t",
        "role": "fact",
        "source": {
            "grain": "history_point",
            "kind": kind,
            "property": property_name,
            "where": {"value": value},
        },
        "key": ["id", "at"],
        "columns": [
            {"name": "id", "from": "record_id"},
            {"name": "at", "from": "sim_time"},
        ],
    }
    with pytest.raises(_EXPORT_REFUSALS) as excinfo:
        export_dimensional_tables(
            emit_dir,
            {
                "title": "Test export",
                "mode": "dimensional",
                "dimensional": {"tables": [fact]},
            },
        )
    return _after(str(excinfo.value), "dimensional.tables[t].source.where.value")


def test_accepted_config_goes_on_to_read_the_rows(
    predicate_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The step the refusal tests stand in for is the one a run reaches once
    its load checks pass."""
    monkeypatch.setattr(engine, "_materialize_state", _rows_read)
    operation = _duplicate(_PATIENTS, {"prop__ward": "north"})

    with pytest.raises(_RowsRead):
        run_corrupt(predicate_dir, [operation], tmp_path / "out", 1)


@pytest.mark.parametrize(
    ("key", "value", "told"),
    [
        pytest.param("prop__ward", "nroth", "Did you mean 'north'?", id="enum"),
        pytest.param("origin", "listd", "Did you mean 'listed'?", id="origin"),
        pytest.param("prop__score", "-1", "below the declared minimum 0", id="min"),
        pytest.param("prop__score", "11", "above the declared maximum 10", id="max"),
        pytest.param(
            "prop__score",
            ["5", "many"],
            "'many' does not cast to BIGINT",
            id="uncastable",
        ),
        pytest.param(
            "prop__score",
            "99999999999999999999",
            "'99999999999999999999' does not cast to BIGINT",
            id="past-its-type",
        ),
        pytest.param(
            "prop__ward",
            {"not_in": ["north", "suoth"]},
            "Did you mean 'south'?",
            id="enum-in-not_in",
        ),
        pytest.param(
            "prop__ward",
            {"not_in": [*WARD_VALUES, None]},
            "so it selects no row",
            id="not_in-covers-domain",
        ),
    ],
)
def test_records_value_is_refused_as_a_source_export_refuses_it(
    predicate_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    key: str,
    value: object,
    told: str,
) -> None:
    """A records column's bad value stops the run at load, with the text a
    source `where` over the same column prints after its location."""
    where = {key: value}
    exported = _source_refusal(
        predicate_dir,
        tmp_path / "t.duckdb",
        "patient",
        {"where": where},
        f"where.{key}",
    )

    message = _refused_before_rows(
        predicate_dir, _duplicate(_PATIENTS, where), tmp_path / "out", monkeypatch
    )

    assert _after(message, f"operations[0].target.where.{key}") == exported
    assert told in exported


def test_state_is_refused_as_its_history_value_is(
    predicate_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`prop__state__<L>` is an ordinary key here, so a misspelt state has the
    text of a fact over that property's history. A `state` selection, the
    export's other way to name one, calls it a state of the lifecycle; the
    declared states and the closest one are the same."""
    exported = _history_grain_refusal(predicate_dir, "bed", "state__stay", "waitng")
    selected = _source_refusal(
        predicate_dir,
        tmp_path / "t.duckdb",
        "bed",
        {"state": {"stay": "waitng"}},
        "state.stay",
    )

    message = _refused_before_rows(
        predicate_dir,
        _duplicate(_BEDS, {"prop__state__stay": "waitng"}),
        tmp_path / "out",
        monkeypatch,
    )

    said = _after(message, "operations[0].target.where.prop__state__stay")
    assert said == exported
    assert said.splitlines()[2:] == selected.splitlines()[2:]
    assert said.endswith(
        "\n  Declared values: waiting, discharged.\n  Did you mean 'waiting'?"
    )


@pytest.mark.parametrize(
    ("property_name", "value", "told"),
    [
        pytest.param("state__sale", "slod", "Did you mean 'sold'?", id="state"),
        pytest.param(
            "state__sale",
            {"not_in": ["listed", "sold", None]},
            "so it selects no row",
            id="not_in-covers-domain",
        ),
        pytest.param("due", "soon", "'soon' does not cast to DATE", id="date"),
        pytest.param(
            "qty", ["5", "few"], "'few' does not cast to BIGINT", id="bigint-in-list"
        ),
        pytest.param(
            "tag", {"not_in": "x"}, "'x' does not cast to UUID", id="uuid-in-not_in"
        ),
    ],
)
def test_history_value_is_refused_as_a_history_grain_refuses_it(
    typed_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    property_name: str,
    value: object,
    told: str,
) -> None:
    """Over the rows of one property, `value` is checked in that property's
    declared type and domain, with a history-grain fact's text."""
    exported = _history_grain_refusal(typed_dir, "gadget", property_name, value)

    message = _refused_before_rows(
        typed_dir,
        _duplicate(
            _HISTORY, {"kind": "gadget", "property": property_name, "value": value}
        ),
        tmp_path / "out",
        monkeypatch,
    )

    assert _after(message, "operations[0].target.where.value") == exported
    assert told in exported


@pytest.mark.parametrize(
    "where",
    [
        pytest.param({"value": "soon"}, id="no-property"),
        pytest.param({"property": ["due", "qty"], "value": "soon"}, id="several"),
        pytest.param({"property": {"not_in": "due"}, "value": "soon"}, id="not_in"),
    ],
)
def test_history_value_of_several_properties_is_text(
    typed_dir: Path, where: dict[str, object]
) -> None:
    """Rows of no one property share no declared type or domain, so any text
    is accepted."""
    _accept(typed_dir, [_duplicate(_HISTORY, where)])


@pytest.mark.parametrize(
    ("where", "listed"),
    [
        pytest.param({"kind": "patient"}, "low, high", id="kind-tracks-one"),
        pytest.param(
            {"kind": "bed", "property": {"not_in": "run__stay"}},
            "waiting, discharged",
            id="not_in-leaves-one",
        ),
    ],
)
def test_entries_leaving_one_property_bind_its_values(
    predicate_dir: Path, where: dict[str, object], listed: str
) -> None:
    """`value` is the one property's however `kind` and `property` single it
    out, named or not."""
    message = _refusal_over(
        predicate_dir, [_duplicate(_HISTORY, {**where, "value": "zzz"})]
    )

    assert message.startswith("operations[0].target.where.value:\n  'zzz' is not ")
    assert f"Declared values: {listed}." in message


# ---------------------------------------------------------------------------
# `history`'s `kind` and `property`
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("where", "refused"),
    [
        pytest.param(
            {"kind": "pateint"},
            "kind:\n"
            "  'pateint' is not a kind of this bundle.\n"
            "  Declared values: bed, engine__occurrence, patient.\n"
            "  Did you mean 'patient'?",
            id="kind",
        ),
        pytest.param(
            {"kind": "bed", "property": "state__stya"},
            "property:\n"
            "  'state__stya' is not a history-tracked property of bed.\n"
            "  Declared values: state__stay, run__stay.\n"
            "  Did you mean 'state__stay'?",
            id="property-of-one-kind",
        ),
        pytest.param(
            {"kind": ["bed", "patient"], "property": ["band", "bnad"]},
            "property:\n"
            "  'bnad' is not a history-tracked property of the selected kinds.\n"
            "  Declared values: state__stay, run__stay, band.\n"
            "  Did you mean 'band'?",
            id="property-of-two-kinds",
        ),
        pytest.param(
            {"property": "bnad"},
            "property:\n"
            "  'bnad' is not a history-tracked property of any kind.\n"
            "  Declared values: state__stay, run__stay, band.\n"
            "  Did you mean 'band'?",
            id="property-of-any-kind",
        ),
        pytest.param(
            {"kind": "patient", "property": "ward"},
            "property:\n"
            "  'ward' is not a history-tracked property of patient.\n"
            "  Declared values: band.",
            id="untracked-property",
        ),
        pytest.param(
            {"property": "band", "kind": "bed"},
            "property:\n"
            "  'band' is not a history-tracked property of bed.\n"
            "  Declared values: state__stay, run__stay.",
            id="another-kinds-property",
        ),
    ],
)
def test_history_kind_and_property_are_refused_with_the_closest(
    predicate_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    where: dict[str, object],
    refused: str,
) -> None:
    """`kind` is one of the bundle's kinds; `property` a tracked property of
    the kinds the `kind` entry selects. No export checks either against a
    list, so the whole text is stated here."""
    message = _refused_before_rows(
        predicate_dir, _duplicate(_HISTORY, where), tmp_path / "out", monkeypatch
    )

    assert message == f"operations[0].target.where.{refused}"


@pytest.mark.parametrize(
    "where",
    [
        pytest.param({"kind": "pateint", "property": "band"}, id="kind-first"),
        pytest.param({"property": "band", "kind": "pateint"}, id="property-first"),
        pytest.param(
            {"property": "band", "value": "low", "kind": "pateint"}, id="with-value"
        ),
    ],
)
def test_misspelt_kind_is_refused_on_kind_whatever_the_order(
    predicate_dir: Path, where: dict[str, object]
) -> None:
    """A misspelt `kind` selects no kind; the good `property` beside it is not
    blamed for that, whichever the author wrote first."""
    message = _refusal_over(predicate_dir, [_duplicate(_HISTORY, where)])

    assert message.startswith(
        "operations[0].target.where.kind:\n  'pateint' is not a kind of this bundle."
    )


# ---------------------------------------------------------------------------
# One entry over several tables
# ---------------------------------------------------------------------------


def _constant(name: str, sql_type: str, maximum: int | None) -> dict[str, object]:
    """A constant property column, at most `maximum` when one is given."""
    return prop_column(
        f"prop__{name}",
        sql_type,
        history_tracked=False,
        temporal_class="constant",
        max=maximum,
    )


_LISTED = (OriginDecl("listed", "listed"),)


@pytest.fixture(scope="module")
def animals(tmp_path_factory: pytest.TempPathFactory) -> Sidecar:
    """Three types sharing column names under unlike declarations: `coat`
    (cat and dog, two closed lists), `weight` (at most 10 and 40), `tag`
    (BIGINT on cat, VARCHAR on dog); `fish` has none of them."""
    return declared_sidecar(
        tmp_path_factory.mktemp("animals"),
        types=(
            TypeDecl(
                name="cat",
                role="dimension",
                origins=_LISTED,
                properties=(
                    _constant("coat", "VARCHAR", None),
                    _constant("weight", "BIGINT", 10),
                    _constant("tag", "BIGINT", None),
                ),
            ),
            TypeDecl(
                name="dog",
                role="dimension",
                origins=_LISTED,
                properties=(
                    _constant("coat", "VARCHAR", None),
                    _constant("weight", "BIGINT", 40),
                    _constant("tag", "VARCHAR", None),
                ),
            ),
            TypeDecl(name="fish", role="dimension", origins=_LISTED),
        ),
        lifecycles=(),
        engine_kinds=(),
        extra={
            "enum_domains": {
                "cat": {"coat": enum_options("tabby", "black")},
                "dog": {"coat": enum_options("black", "brindle")},
            }
        },
        slice_at=0,
    )


def test_refusal_over_several_tables_lists_the_union_of_their_values(
    animals: Sidecar,
) -> None:
    """An element no table declares is refused with every table's values, each
    once, and the closest of them all: here the second table's."""
    message = _refusal(
        animals, [_duplicate(_ALL_RECORDS, {"prop__coat": ["tabby", "brindel"]})]
    )

    assert message == (
        "operations[0].target.where.prop__coat:\n"
        "  'brindel' is not a declared value of cat.coat,"
        " nor a declared value of the column in 1 other table.\n"
        "  Declared values: tabby, black, brindle.\n"
        "  Did you mean 'brindle'?"
    )


def test_refusal_over_three_tables_counts_the_others(predicate_dir: Path) -> None:
    """Over every records table the origins of all three kinds are listed."""
    message = _refusal_over(
        predicate_dir, [_duplicate(_ALL_RECORDS, {"origin": "refered"})]
    )

    assert message == (
        "operations[0].target.where.origin:\n"
        "  'refered' is not an origin id of type bed,"
        " nor a declared value of the column in 2 other tables.\n"
        "  Declared values: listed, engine, referred.\n"
        "  Did you mean 'referred'?"
    )


def test_refusal_over_bounded_tables_is_the_first_tables(animals: Sidecar) -> None:
    """Bounds have no union to list: past both maxima the first table's is
    named."""
    message = _refusal(animals, [_duplicate(_ALL_RECORDS, {"prop__weight": "41"})])

    assert message == (
        "operations[0].target.where.prop__weight:\n"
        "  '41' is above the declared maximum 10 of cat.weight."
    )


def test_element_one_table_cannot_hold_is_refused_naming_it(animals: Sidecar) -> None:
    """An element must cast in every table with the key, though another table
    would hold it."""
    message = _refusal(animals, [_duplicate(_ALL_RECORDS, {"prop__tag": "rex"})])

    assert message == (
        "operations[0].target.where.prop__tag:"
        " 'rex' does not cast to BIGINT in table 'records__cat'"
    )


def test_not_in_covering_every_tables_domain_is_refused(animals: Sidecar) -> None:
    """A `not_in` with null over every declared value of both tables leaves
    nothing to select."""
    coats = ["tabby", "black", "brindle", None]
    message = _refusal(
        animals, [_duplicate(_ALL_RECORDS, {"prop__coat": {"not_in": coats}})]
    )

    assert message.startswith("operations[0].target.where.prop__coat: ")
    assert message.endswith("so it selects no row")


@pytest.mark.parametrize(
    "where",
    [
        pytest.param({"prop__coat": "brindle"}, id="second-tables-value"),
        pytest.param({"prop__coat": ["tabby", "brindle"]}, id="one-of-each"),
        pytest.param({"prop__weight": "39"}, id="second-tables-bounds"),
        pytest.param(
            {"prop__coat": {"not_in": ["tabby", "black", None]}},
            id="not_in-covers-the-first-only",
        ),
    ],
)
def test_entry_one_table_can_match_is_accepted(
    animals: Sidecar, where: dict[str, object]
) -> None:
    """Outside another table's domain it only selects nothing there."""
    validate_corrupt_config(_config([_duplicate(_ALL_RECORDS, where)]), animals)


def test_accepted_element_selects_only_where_declared(
    predicate_dir: Path, tmp_path: Path
) -> None:
    """`listed` is no origin of the visits; over every records table it
    selects the five patients."""
    operations = [_duplicate(_ALL_RECORDS, {"origin": "listed"})]

    assert _units_selected(predicate_dir, operations, tmp_path / "out") == [5]


def test_declared_value_no_row_holds_selects_nothing(
    predicate_dir: Path, tmp_path: Path
) -> None:
    """`east` is declared and held by no patient: accepted, no unit."""
    operations = [_duplicate(_PATIENTS, {"prop__ward": "east"})]

    assert _units_selected(predicate_dir, operations, tmp_path / "out") == [0]


# ---------------------------------------------------------------------------
# Values an earlier operation wrote
# ---------------------------------------------------------------------------

_SOUTH: dict[str, object] = {**_PATIENTS, "where": {"prop__ward": "south"}}
"""The patients p2 and p5."""

_WRITE_WARD = _write(_SOUTH, ["prop__ward"], _sentinel("zzz"))
"""Writes the undeclared ward `zzz` into p2 and p5."""

_COPY_WITH_WARD: dict[str, object] = {
    "kind": "duplicate_rows",
    "target": {**_SOUTH, "columns": ["prop__ward"]},
    "amount": {"rate": 1.0},
    "mutation": _sentinel("zzz"),
}
"""Copies p2 and p5, the copies' ward `zzz`."""

_RENAME_WARD = _drift("records__patient", {"rename_to": {"prop__ward": "prop__unit"}})


@pytest.mark.parametrize(
    "writer", [_WRITE_WARD, _COPY_WITH_WARD], ids=["mutate_cells", "conflict-copy"]
)
@pytest.mark.parametrize(
    ("drifts", "column"),
    [([], "prop__ward"), ([_RENAME_WARD], "prop__unit")],
    ids=["same-name", "renamed"],
)
def test_written_value_is_selected_by_a_later_where(
    predicate_dir: Path,
    tmp_path: Path,
    writer: dict[str, object],
    drifts: list[dict[str, object]],
    column: str,
) -> None:
    """A value no declaration admits is selectable once an earlier operation
    wrote it, under the column's new name after a rename."""
    operations = [writer, *drifts, _duplicate(_PATIENTS, {column: "zzz"})]

    selected = _units_selected(predicate_dir, operations, tmp_path / "out")

    assert (selected[0], selected[-1]) == (2, 2)


def test_written_bounded_column_stays_free_through_a_rename(
    predicate_dir: Path,
) -> None:
    """A rename carries a column's bounds and, with them, that an earlier
    operation may have written past them."""
    operations = [
        _write(_PATIENTS, ["prop__score"], _sentinel("11")),
        _drift("records__patient", {"rename_to": {"prop__score": "prop__points"}}),
        _duplicate(_PATIENTS, {"prop__points": "11"}),
    ]

    _accept(predicate_dir, operations)


def test_written_history_value_is_selected_by_a_later_where(
    bed_dir: Path, tmp_path: Path
) -> None:
    """The same over `history.value`, whose domain is its property's: p001's
    and p002's `pending` rows, rewritten."""
    status = {"kind": "patient", "property": "status"}
    pending = {**_HISTORY, "where": {**status, "value": "pending"}}
    operations = [
        _write(pending, ["value"], _sentinel("N/A")),
        _duplicate(_HISTORY, {**status, "value": "N/A"}),
    ]

    assert _units_selected(bed_dir, operations, tmp_path / "out") == [2, 2]


def test_number_written_past_its_bounds_is_selected_by_a_later_where(
    predicate_dir: Path, tmp_path: Path
) -> None:
    """A number past a column's bounds is selectable once an earlier operation
    wrote it: the two north patients' score `11`. Alone, the `where` is
    refused."""
    north = {**_PATIENTS, "where": {"prop__ward": "north"}}
    past = _duplicate(_PATIENTS, {"prop__score": "11"})
    operations = [_write(north, ["prop__score"], _sentinel("11")), past]

    assert _units_selected(predicate_dir, operations, tmp_path / "out") == [2, 2]
    assert "above the declared maximum 10" in _refusal_over(predicate_dir, [past])


def test_jitter_frees_a_column_from_its_bounds(predicate_dir: Path) -> None:
    """A near-duplicate's jitter may carry a number past its bounds."""
    jittered = {
        "kind": "duplicate_rows",
        "target": {**_PATIENTS, "columns": ["prop__score"]},
        "amount": {"count": 1},
        "jitter": {"shape": "uniform", "low": 20, "high": 30},
    }

    _accept(predicate_dir, [jittered, _duplicate(_PATIENTS, {"prop__score": "21"})])


_WARD_REFUSED = (
    "target.where.prop__ward:\n  'zzz' is not a declared value of patient.ward."
)


@pytest.mark.parametrize(
    ("operations", "refused"),
    [
        pytest.param(
            [_duplicate(_PATIENTS, {"prop__ward": "zzz"})],
            f"operations[0].{_WARD_REFUSED}",
            id="never-written",
        ),
        pytest.param(
            [_WRITE_WARD, _duplicate(_PATIENTS, {"prop__code": "zzz"})],
            "operations[1].target.where.prop__code:\n"
            "  'zzz' is not a declared value of patient.code.",
            id="another-column-written",
        ),
        pytest.param(
            [_WRITE_WARD, _duplicate(_HISTORY, {"property": "band", "value": "zzz"})],
            "operations[1].target.where.value:\n"
            "  'zzz' is not a declared value of patient.band.",
            id="another-table-written",
        ),
        pytest.param(
            [_duplicate(_PATIENTS, {"prop__ward": "zzz"}), _WRITE_WARD],
            f"operations[0].{_WARD_REFUSED}",
            id="written-later",
        ),
        pytest.param(
            [
                _duplicate(_PATIENTS, {"prop__ward": "south"}),
                _duplicate(_PATIENTS, {"prop__ward": "zzz"}),
            ],
            f"operations[1].{_WARD_REFUSED}",
            id="exact-copies-write-nothing",
        ),
        pytest.param(
            [
                _write(_PATIENTS, ["prop__*"], {"kind": "case", "form": "upper"}),
                _duplicate(_PATIENTS, {"prop__score": "11"}),
            ],
            "operations[1].target.where.prop__score:\n"
            "  '11' is above the declared maximum 10 of patient.score.",
            id="pattern-over-a-column-it-cannot-write",
        ),
        pytest.param(
            [
                _WRITE_WARD,
                _drift("records__patient", {"drop": ["prop__ward"]}),
                _drift("records__patient", {"rename_to": {"prop__code": "prop__ward"}}),
                _duplicate(_PATIENTS, {"prop__ward": "zzz"}),
            ],
            f"operations[3].{_WARD_REFUSED}",
            id="dropped-and-its-name-reused",
        ),
    ],
)
def test_column_no_operation_wrote_still_binds(
    predicate_dir: Path, operations: list[dict[str, object]], refused: str
) -> None:
    """Only the columns an earlier operation can have written lose their
    domain; every other one refuses the same value."""
    assert _refusal_over(predicate_dir, operations).startswith(refused)


def test_written_text_the_property_cannot_hold_is_refused(typed_dir: Path) -> None:
    """A written value is freed from its domain, not from its type: `soon` is
    no DATE, so it is refused as a history-grain fact refuses it."""
    due = {"kind": "gadget", "property": "due"}
    operations = [
        _write({**_HISTORY, "where": due}, ["value"], _sentinel("soon")),
        _duplicate(_HISTORY, {**due, "value": "soon"}),
    ]

    message = _refusal_over(typed_dir, operations)

    exported = _history_grain_refusal(typed_dir, "gadget", "due", "soon")
    assert _after(message, "operations[1].target.where.value") == exported


# ---------------------------------------------------------------------------
# After a schema_drift
# ---------------------------------------------------------------------------


def test_renamed_column_keeps_its_bounds_under_its_new_name(
    predicate_dir: Path,
) -> None:
    """The old name is no column any more."""
    rename = _drift("records__patient", {"rename_to": {"prop__score": "prop__points"}})

    past = _refusal_over(
        predicate_dir, [rename, _duplicate(_PATIENTS, {"prop__points": "11"})]
    )
    old = _refusal_over(
        predicate_dir, [rename, _duplicate(_PATIENTS, {"prop__score": "5"})]
    )

    assert past == (
        "operations[1].target.where.prop__points:\n"
        "  '11' is above the declared maximum 10 of patient.points."
    )
    assert "prop__score" in old


def test_renamed_column_has_the_enum_of_its_new_name(predicate_dir: Path) -> None:
    """An enum is declared by property name, so a column renamed to one with
    no declaration has none."""
    _accept(predicate_dir, [_RENAME_WARD, _duplicate(_PATIENTS, {"prop__unit": "zzz"})])


def test_retyped_column_is_cast_to_its_new_type(predicate_dir: Path) -> None:
    """Text the BIGINT score refuses is a value of the VARCHAR one."""
    few = _duplicate(_PATIENTS, {"prop__score": "few"})
    retype = _drift("records__patient", {"retype_to": {"prop__score": "VARCHAR"}})

    assert _refusal_over(predicate_dir, [few]) == (
        "operations[0].target.where.prop__score: 'few' does not cast to BIGINT"
    )
    _accept(predicate_dir, [retype, few])


def test_history_domain_survives_a_drop_of_its_records_column(
    predicate_dir: Path,
) -> None:
    """The drift leaves the `history` rows, so the source's declaration still
    names the property and bounds its values."""
    drop = _drift("records__patient", {"drop": ["prop__band"]})
    band = {"kind": "patient", "property": "band"}

    _accept(predicate_dir, [drop, _duplicate(_HISTORY, {**band, "value": "low"})])
    message = _refusal_over(
        predicate_dir, [drop, _duplicate(_HISTORY, {**band, "value": "zzz"})]
    )
    assert message.startswith(
        "operations[1].target.where.value:\n"
        "  'zzz' is not a declared value of patient.band."
    )


# ---------------------------------------------------------------------------
# Values an earlier run wrote
# ---------------------------------------------------------------------------


def test_history_value_an_earlier_run_wrote_is_selected(
    bed_dir: Path, tmp_path: Path
) -> None:
    """On a marked source `history.value` may hold an earlier run's text; the
    records column's enum still binds. The clean source refuses both."""
    status = {"kind": "patient", "property": "status"}
    first = {**_HISTORY, "where": {**status, "record_id": "p001", "value": "pending"}}
    marked = run_corrupt(
        bed_dir, [_write(first, ["value"], _sentinel("N/A"))], tmp_path / "marked", 1
    )
    over_history = _duplicate(_HISTORY, {**status, "value": "N/A"})
    over_records = _duplicate(_PATIENTS, {"prop__status": "N/A"})

    assert _units_selected(marked, [over_history], tmp_path / "again") == [1]
    undeclared = "'N/A' is not a declared value of patient.status."
    assert undeclared in _refusal_over(marked, [over_records])
    assert undeclared in _refusal_over(bed_dir, [over_history])


def _gadget_duplicate(prop: object) -> dict[str, object]:
    """A duplicate_rows over the gadget's `history` rows of `prop` whose
    `value` is `05`: g0's first `qty`, spelled `5`, as a BIGINT."""
    return _duplicate(_HISTORY, {"kind": "gadget", "property": prop, "value": "05"})


@pytest.mark.parametrize(
    ("prop", "on_marked"),
    [
        pytest.param("qty", 1, id="named"),
        pytest.param(["qty", None], 1, id="named-in-a-list"),
        pytest.param({"not_in": tracked_but("qty")}, 0, id="left-by-a-not_in"),
    ],
)
def test_marked_source_types_the_value_of_a_named_property_alone(
    typed_dir: Path, tmp_path: Path, prop: object, on_marked: int
) -> None:
    """On a marked source only a property the `where` names types `value`; one
    the columns merely leave over does on the clean source alone."""
    mark = _write({"table": "records__owner"}, ["prop__name"], _sentinel("N/A"))
    marked = run_corrupt(typed_dir, [mark], tmp_path / "marked", 1)
    duplicate = _gadget_duplicate(prop)

    assert _units_selected(typed_dir, [duplicate], tmp_path / "clean") == [1]
    assert _units_selected(marked, [duplicate], tmp_path / "again") == [on_marked]


@pytest.mark.parametrize(
    ("prop", "sql_type"),
    [
        pytest.param({"not_in": tracked_but("qty", "due")}, None, id="not_in"),
        pytest.param(["qty", "due"], None, id="list-with-the-dropped"),
        pytest.param("qty", "BIGINT", id="named"),
    ],
)
def test_dropped_property_leaves_value_as_text(
    typed_dir: Path, tmp_path: Path, prop: object, sql_type: str | None
) -> None:
    """`history` still holds `due`'s rows after its column is dropped, so the
    `qty` column left does not type `value`. Checked at the lookup the
    condition and the load check share: a run refuses such a source first,
    for it fails C11."""
    drop = _drift("records__gadget", {"drop": ["prop__due"]})
    marked = run_corrupt(typed_dir, [drop], tmp_path / "marked", 1)
    duplicate = _gadget_duplicate(prop)
    where = _config([duplicate]).operations[0].target.where
    assert where is not None

    with open_emit(marked) as emit:
        tracked = single_tracked_property(where, emit.sidecar)

    assert (tracked and tracked.sql_type) == sql_type
    with pytest.raises(CorruptValidationError, match="C11"):
        run_corrupt(marked, [duplicate], tmp_path / "again", 1)


# ---------------------------------------------------------------------------
# A correlated placement's value, as a `where` on its column
# ---------------------------------------------------------------------------

_PLACEMENT = "operations[0].placement.value"


def _placed(target: Mapping[str, object], column: str, value: str) -> dict[str, object]:
    """A duplicate_rows copying one row of `target`, all but surely one whose
    `column` is `value` when there is one."""
    return {
        "kind": "duplicate_rows",
        "target": dict(target),
        "amount": {"count": 1},
        "placement": {
            "kind": "correlated",
            "column": column,
            "value": value,
            "weight": 1e9,
        },
    }


@pytest.mark.parametrize(
    ("world", "target", "column", "value", "told"),
    [
        pytest.param(
            "predicate_dir",
            _PATIENTS,
            "prop__ward",
            "nroth",
            "Did you mean 'north'?",
            id="enum",
        ),
        pytest.param(
            "predicate_dir",
            _PATIENTS,
            "prop__score",
            "11",
            "above the declared maximum 10",
            id="max",
        ),
        pytest.param(
            "predicate_dir",
            _PATIENTS,
            "prop__score",
            "many",
            "'many' does not cast to BIGINT",
            id="uncastable",
        ),
        pytest.param(
            "predicate_dir",
            _ALL_RECORDS,
            "origin",
            "refered",
            "nor a declared value of the column in 2 other tables",
            id="several-tables",
        ),
        pytest.param(
            "typed_dir",
            {**_HISTORY, "where": {"kind": "gadget", "property": "state__sale"}},
            "value",
            "slod",
            "Did you mean 'sold'?",
            id="history-state",
        ),
        pytest.param(
            "typed_dir",
            {**_HISTORY, "where": {"kind": "gadget", "property": "due"}},
            "value",
            "soon",
            "'soon' does not cast to DATE",
            id="history-uncastable",
        ),
        pytest.param(
            "predicate_dir",
            {**_HISTORY, "where": {"kind": "bed"}},
            "property",
            "state__stya",
            "not a history-tracked property of bed",
            id="history-property",
        ),
        pytest.param(
            "predicate_dir",
            _HISTORY,
            "kind",
            "pateint",
            "Did you mean 'patient'?",
            id="history-kind",
        ),
        pytest.param(
            "predicate_dir",
            {"table": "membership__engine__occurrence__attendees"},
            "member__who__kind",
            "pateint",
            "Did you mean 'patient'?",
            id="member-kind",
        ),
        pytest.param(
            "predicate_dir",
            {"table": "membership__bed__roles__bound"},
            "elem__lifecycle",
            "stya",
            "Did you mean 'stay'?",
            id="element-field",
        ),
    ],
)
def test_placement_value_is_refused_as_a_where_refuses_it(
    request: pytest.FixtureRequest,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    world: str,
    target: dict[str, object],
    column: str,
    value: str,
    told: str,
) -> None:
    """A bad placement value stops the run at load, with the text a `where`
    over the same rows and column prints after its location."""
    emit_dir: Path = request.getfixturevalue(world)
    beside = target.get("where", {})
    assert isinstance(beside, dict)
    filtered = _refusal_over(emit_dir, [_duplicate(target, {**beside, column: value})])

    message = _refused_before_rows(
        emit_dir, _placed(target, column, value), tmp_path / "out", monkeypatch
    )

    said = _after(message, _PLACEMENT)
    assert said == _after(filtered, f"operations[0].target.where.{column}")
    assert told in said


def test_history_placement_without_a_where_reads_the_only_tracked_property(
    tmp_path: Path,
) -> None:
    """With no `where`, a world's one tracked property still types `value`: a
    text its BIGINT cannot hold is refused as a `where` refuses it, and `05`,
    another spelling of 5, is accepted."""
    level = prop_column(
        "prop__level", "BIGINT", history_tracked=True, temporal_class="tracked"
    )
    sidecar = declared_sidecar(
        tmp_path,
        types=(
            TypeDecl(
                name="tank", role="dimension", origins=_LISTED, properties=(level,)
            ),
        ),
        lifecycles=(),
        engine_kinds=(),
        extra=None,
        slice_at=0,
    )
    filtered = _refusal(sidecar, [_duplicate(_HISTORY, {"value": "many"})])

    said = _after(_refusal(sidecar, [_placed(_HISTORY, "value", "many")]), _PLACEMENT)

    assert said == _after(filtered, "operations[0].target.where.value")
    assert "'many' does not cast to BIGINT" in said
    validate_corrupt_config(_config([_placed(_HISTORY, "value", "05")]), sidecar)


def test_placement_value_one_table_cannot_hold_is_refused_naming_it(
    animals: Sidecar,
) -> None:
    """It must cast in every table with the column."""
    message = _refusal(animals, [_placed(_ALL_RECORDS, "prop__tag", "rex")])

    assert message == (
        f"{_PLACEMENT}: 'rex' does not cast to BIGINT in table 'records__cat'"
    )


@pytest.mark.parametrize(
    ("column", "value"),
    [
        pytest.param("prop__coat", "brindle", id="second-tables-value"),
        pytest.param("prop__weight", "39", id="second-tables-bounds"),
    ],
)
def test_placement_value_one_table_declares_is_accepted(
    animals: Sidecar, column: str, value: str
) -> None:
    """Outside another table's domain it only weighs nothing there."""
    validate_corrupt_config(_config([_placed(_ALL_RECORDS, column, value)]), animals)


def test_declared_placement_value_no_row_holds_weighs_nothing(
    predicate_dir: Path, tmp_path: Path
) -> None:
    """`east` is declared and held by no patient: accepted, every row keeps
    weight 1 and one is drawn."""
    operations = [_placed(_PATIENTS, "prop__ward", "east")]

    assert _units_selected(predicate_dir, operations, tmp_path / "out") == [1]


@pytest.mark.parametrize(
    ("drifts", "column"),
    [([], "prop__ward"), ([_RENAME_WARD], "prop__unit")],
    ids=["same-name", "renamed"],
)
def test_placement_value_an_earlier_operation_wrote_is_accepted(
    predicate_dir: Path, drifts: list[dict[str, object]], column: str
) -> None:
    """`zzz` is refused until an earlier operation of the config can have
    written it."""
    placed = _placed(_PATIENTS, column, "zzz")

    _accept(predicate_dir, [_WRITE_WARD, *drifts, placed])
    assert "'zzz' is not a declared value of patient.ward." in _refusal_over(
        predicate_dir, [_placed(_PATIENTS, "prop__ward", "zzz"), _WRITE_WARD]
    )


def test_placement_value_past_the_maximum_is_refused_on_a_marked_source(
    predicate_dir: Path, tmp_path: Path
) -> None:
    """A marked source still holds every bound (C24): a number past the
    maximum is refused there as on the clean source."""
    north = {**_PATIENTS, "where": {"prop__ward": "north"}}
    write = _write(north, ["prop__score"], _sentinel("10"))
    marked = run_corrupt(predicate_dir, [write], tmp_path / "marked", 1)
    past = _placed(_PATIENTS, "prop__score", "11")

    assert "above the declared maximum 10" in _refusal_over(marked, [past])


@pytest.mark.parametrize(
    "operation",
    [
        pytest.param({"kind": "drop_events"}, id="drop_events"),
        pytest.param(
            {"kind": "freeze_series", "cut": "after_first"}, id="freeze_series"
        ),
        pytest.param(
            {"kind": "shift_sim_time", "shift": {"kind": "collide"}},
            id="shift_sim_time",
        ),
    ],
)
def test_history_placement_lands_on_the_typed_value(
    typed_dir: Path, tmp_path: Path, operation: dict[str, object]
) -> None:
    """`016` is g1's changed `qty`, stored `16`, whether the unit is an event,
    a series (weighed by its last row) or an event with an earlier tick."""
    placed = {
        **_placed(
            {**_HISTORY, "where": {"kind": "gadget", "property": "qty"}},
            "value",
            "016",
        ),
        **operation,
    }
    for seed in range(5):
        out = run_corrupt(typed_dir, [placed], tmp_path / str(seed), seed)
        manifest = json.loads((out / "defects.json").read_text(encoding="utf-8"))
        hit = {
            dict(defect["location"]["row"]["keys"])["record_id"]
            for defect in manifest["defects"]
        }
        assert hit == {"g1"}


# ---------------------------------------------------------------------------
# Every published config
# ---------------------------------------------------------------------------


def _texts(*names: str) -> tuple[dict[str, object], ...]:
    """Constant VARCHAR properties."""
    return tuple(_constant(name, "VARCHAR", None) for name in names)


def _journey(name: str) -> LifecycleDecl:
    """A two-state lifecycle."""
    return LifecycleDecl(
        name=name,
        initial_state="open",
        states=(
            StateDecl("open"),
            StateDecl("closed", terminal=True, deactivates_record=False),
        ),
        roles=(),
    )


def _subject(
    name: str, properties: tuple[dict[str, object], ...], lifecycles: tuple[str, ...]
) -> TypeDecl:
    """A listed type running `lifecycles`."""
    roles = {"roles__bound": role_elements(), "roles__output": role_elements()}
    return TypeDecl(
        name=name,
        role="dimension",
        origins=_LISTED,
        properties=properties,
        lifecycles=lifecycles,
        element_columns=roles if lifecycles else {},
    )


def _world(
    dest: Path,
    types: tuple[TypeDecl, ...],
    engine_kind: str,
    engine_columns: tuple[dict[str, object], ...],
) -> Sidecar:
    """The sidecar of a published world cut to what its corrupt.yaml names."""
    return declared_sidecar(
        dest,
        types=types,
        lifecycles=tuple(_journey(name) for decl in types for name in decl.lifecycles),
        engine_kinds=(
            EngineKindDecl(
                name=engine_kind,
                role="fact",
                description="The world's engine kind",
                columns=engine_columns,
            ),
        ),
        extra=None,
        slice_at=0,
    )


def _nhs(dest: Path) -> Sidecar:
    """Patients on their nine journeys, and the bookings."""
    journeys = (
        "patient_intake",
        "ed_attendance",
        "outpatient_pathway",
        "inpatient_spell",
        "cancer_pathway",
        "diagnostic_request",
        "surgical_pathway",
        "post_discharge_followup",
        "fft_survey",
    )
    properties = _texts("ethnic_category", "pathway_type", "gp_practice_code")
    patient = _subject("patient", properties, journeys)
    return _world(dest, (patient,), "engine__booking", ())


def _retail(dest: Path) -> Sidecar:
    """Customers, the infrastructure, and the decisions."""
    customer = _subject("customer", _texts("phone", "segment", "street_address"), ())
    tracked = tuple(
        prop_column(
            f"prop__{name}", "VARCHAR", history_tracked=True, temporal_class=kind
        )
        for name, kind in (
            ("status", "tracked"),
            ("error_rate", "tracked"),
            ("deal_day", "tracked"),
            ("primary_ip", "constant"),
            ("domain", "constant"),
        )
    )
    infrastructure = _subject("infrastructure", tracked, ("storefront_health",))
    decision = decision_columns(("customer", "infrastructure"))
    return _world(dest, (customer, infrastructure), "engine__decision", decision)


def _ride_sharing(dest: Path) -> Sidecar:
    """Riders on their journey, and the pairings."""
    properties = _texts("payment_card", "loyalty_band", "app_user_agent")
    rider = _subject("rider", properties, ("rider_journey",))
    return _world(dest, (rider,), "engine__pairing", ())


def _security_logs(dest: Path) -> Sidecar:
    """Hosts, accounts, and the decisions about either."""
    owner = reference_columns(
        "owner", "host", history_tracked=False, temporal_class="constant"
    )
    decision = decision_columns(("account", "host"))
    host = _subject("host", (), ("dispatch", "session_developer"))
    account = _subject("account", (*_texts("account_name"), *owner), ())
    return _world(dest, (host, account), "engine__decision", decision)


_WORLDS: dict[str, Callable[[Path], Sidecar]] = {
    "nhs": _nhs,
    "retail": _retail,
    "ride-sharing-marketplace": _ride_sharing,
    "security-logs": _security_logs,
}
"""Published world -> its small sidecar."""

_PACKAGED = {
    path.parent.name: path
    for path in sorted((_REPO_ROOT / "docs" / "examples").glob("*/corrupt.yaml"))
}
_RECIPES = {
    path.parent.name: path
    for path in sorted(
        (_REPO_ROOT / "examples" / "recipes" / "corrupt").glob("*/config.yaml")
    )
}


def test_every_published_config_is_found() -> None:
    """Each world with a packaged corrupt.yaml has its sidecar here, and the
    recipe folder is not empty."""
    assert _PACKAGED.keys() == _WORLDS.keys()
    assert _RECIPES


@pytest.mark.parametrize("world", _PACKAGED)
def test_packaged_corrupt_config_passes_the_load_checks(
    world: str, tmp_path: Path
) -> None:
    """Each packaged corrupt.yaml passes against the kinds, columns and
    tracked properties it names."""
    config = load_corrupt_config(_PACKAGED[world])

    validate_corrupt_config(config, _WORLDS[world](tmp_path))


@pytest.mark.parametrize("recipe", _RECIPES)
def test_corrupt_recipe_passes_the_load_checks(recipe: str, bed_dir: Path) -> None:
    """Each corrupt recipe passes against the bed world."""
    with open_emit(bed_dir) as emit:
        validate_corrupt_config(load_corrupt_config(_RECIPES[recipe]), emit.sidecar)
