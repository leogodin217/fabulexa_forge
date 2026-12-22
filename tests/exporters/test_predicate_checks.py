"""The one predicate value check (`check_predicate_value` over a column's
`declared_domain`; Claims 5-9): every declared-domain column of § 4's table
refuses an element outside it — inside `not_in` too — null never, numeric
bounds, castability, the refusal's message, and the complement that selects
nothing.

Every case reads the predicate fixture emit (`_support.predicate_emit`)'s
sidecar but the role-name domain's roles and bindings cases, which read the
shared-role emit (a role name two lifecycles declare, and a decision's
bindings); the
declared-value-no-row-holds case also exports it in source mode.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import pytest
from _support.emit_rows import member_columns, role_elements
from _support.predicate_emit import (
    ATTENDEES_TABLE,
    CODES,
    OCCURRENCES_TABLE,
    PATIENTS_TABLE,
    ROLES_BOUND_TABLE,
    ROLES_OUTPUT_TABLE,
    write_predicate_emit,
)
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    RoleDecl,
    TypeDecl,
    decision_columns,
    one_state_lifecycle,
    write_emit,
)
from _support.source_export import export_source_tables
from pydantic import TypeAdapter

from fabulexa_forge.config.models import PredicateValue
from fabulexa_forge.errors import (
    PredicateSelectsNothing,
    PredicateValueOutsideDomain,
    PredicateValueUncastable,
)
from fabulexa_forge.exporters.selection_spine import TypedPredicate, type_predicate
from fabulexa_forge.predicate_values import check_predicate_value, declared_domain
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from fabulexa_forge.reader.sidecar import TableSpec

_LOCATION = "source.tables[t].where.k"
"""The config location every direct check names."""


@pytest.fixture(scope="module")
def emit_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The clean predicate fixture emit, written once per module."""
    return write_predicate_emit(tmp_path_factory.mktemp("predicate_emit"))


def check(emit_dir: Path, table: str, column: str, value: object) -> TypedPredicate:
    """Run the one value check over `table.column` of the fixture emit, the
    value parsed as the config parses it, located `_LOCATION`.

    Args:
        emit_dir: The fixture emit.
        table: The table the column belongs to.
        column: The predicate column.
        value: The predicate value as an author writes it.

    Returns:
        The value's typed form.
    """
    parsed = TypeAdapter(PredicateValue).validate_python(value)
    with open_emit(emit_dir) as emit:
        spec = emit.sidecar.table(table)
        sql_type = next(c.type for c in spec.columns if c.name == column)
        domain = declared_domain(emit.sidecar, spec, column)
        check_predicate_value(parsed, domain, sql_type, _LOCATION)
        return type_predicate(parsed, sql_type, "UTC")


def refusal(emit_dir: Path, table: str, column: str, value: object) -> str:
    """The message of the `PredicateValueOutsideDomain` `check` raises.

    Args:
        emit_dir: The fixture emit.
        table: The table the column belongs to.
        column: The predicate column.
        value: The predicate value as an author writes it.

    Returns:
        The refusal's message.
    """
    with pytest.raises(PredicateValueOutsideDomain) as excinfo:
        check(emit_dir, table, column, value)
    return str(excinfo.value)


_DOMAIN_COLUMNS = [
    pytest.param(PATIENTS_TABLE, "prop__ward", "nroth", "north", id="enum"),
    pytest.param(PATIENTS_TABLE, "origin", "listd", "listed", id="origin"),
    pytest.param(OCCURRENCES_TABLE, "origin", "listed", "engine", id="engine-origin"),
    pytest.param(
        OCCURRENCES_TABLE, "ref_kind__subject", "pateint", "patient", id="ref_kind"
    ),
    pytest.param(ATTENDEES_TABLE, "member__who__kind", "bed", "patient", id="member"),
    pytest.param(ROLES_BOUND_TABLE, "elem__lifecycle", "stya", "stay", id="lifecycle"),
    pytest.param(ROLES_BOUND_TABLE, "elem__role_name", "carrer", "carer", id="role"),
    pytest.param(
        ROLES_OUTPUT_TABLE, "elem__role_name", "carer", "porter", id="role-output"
    ),
]
"""(table, column, an element outside its domain, one inside) for each
declared-domain column of § 4 sprint 1 owns."""


def scalar_form(outside: str, inside: str) -> object:
    """The outside element alone."""
    del inside
    return outside


def list_form(outside: str, inside: str) -> object:
    """The outside element after a declared one."""
    return [inside, outside]


def not_in_form(outside: str, inside: str) -> object:
    """The outside element complemented."""
    del inside
    return {"not_in": outside}


def not_in_list_form(outside: str, inside: str) -> object:
    """The outside element in a complemented list beside a declared one and
    null."""
    return {"not_in": [inside, outside, None]}


@pytest.mark.parametrize(("table", "column", "outside", "inside"), _DOMAIN_COLUMNS)
@pytest.mark.parametrize(
    "form", [scalar_form, list_form, not_in_form, not_in_list_form]
)
def test_element_outside_declared_domain_refused(
    emit_dir: Path,
    table: str,
    column: str,
    outside: str,
    inside: str,
    form: Callable[[str, str], object],
) -> None:
    """An element outside the column's declared domain is refused, in every
    form — inside a `not_in` too; the refusal names the location and the
    element."""
    message = refusal(emit_dir, table, column, form(outside, inside))

    assert message.startswith(f"{_LOCATION}:\n  '{outside}' is not ")


@pytest.mark.parametrize(("table", "column", "outside", "inside"), _DOMAIN_COLUMNS)
def test_element_inside_declared_domain_accepted(
    emit_dir: Path, table: str, column: str, outside: str, inside: str
) -> None:
    """A declared element passes, alone and with null, positive and
    complemented."""
    del outside
    for value in (inside, [inside, None], {"not_in": inside}):
        check(emit_dir, table, column, value)


@pytest.mark.parametrize(
    ("table", "column"),
    [
        (PATIENTS_TABLE, "prop__ward"),
        (PATIENTS_TABLE, "prop__score"),
        (ATTENDEES_TABLE, "member__who__kind"),
        (ROLES_BOUND_TABLE, "elem__lifecycle"),
        (ROLES_BOUND_TABLE, "elem__role_name"),
    ],
)
def test_null_never_refused(emit_dir: Path, table: str, column: str) -> None:
    """`null` is checked by no domain: `[null]` and `{not_in: [null]}` pass on
    every declared-domain column, and None is a typed element."""
    assert check(emit_dir, table, column, [None]) == TypedPredicate(
        frozenset({None}), complement=False
    )
    assert check(emit_dir, table, column, {"not_in": [None]}) == TypedPredicate(
        frozenset({None}), complement=True
    )


def test_declared_value_no_row_holds_is_legal_and_its_unit_empty(
    emit_dir: Path, tmp_path: Path
) -> None:
    """`east` is declared but held by no row: the check passes and the source
    table it selects is empty, while `north` selects its rows."""
    config = {
        "title": "Test export",
        "mode": "source",
        "source": {
            "tables": [
                {"name": "east", "kind": "patient", "where": {"prop__ward": "east"}},
                {"name": "north", "kind": "patient", "where": {"prop__ward": "north"}},
            ]
        },
    }
    tables = export_source_tables(emit_dir, config, tmp_path / "out.duckdb")

    assert tables.rows["east"] == []
    assert sorted(str(row["id"]) for row in tables.rows["north"]) == ["p1", "p4"]


@pytest.mark.parametrize(
    ("value", "message"),
    [
        pytest.param(
            "-1",
            "'-1' is below the declared minimum 0 of patient.score.",
            id="below",
        ),
        pytest.param(
            "11",
            "'11' is above the declared maximum 10 of patient.score.",
            id="above",
        ),
        pytest.param(
            {"not_in": ["5", "11"]},
            "'11' is above the declared maximum 10 of patient.score.",
            id="above-in-not_in",
        ),
    ],
)
def test_numeric_outside_bounds_refused(
    emit_dir: Path, value: object, message: str
) -> None:
    """A numeric element below `min` or above `max` is refused, inside
    `not_in` too, naming the bound and the column."""
    assert refusal(emit_dir, PATIENTS_TABLE, "prop__score", value) == (
        f"{_LOCATION}:\n  {message}"
    )


def test_numeric_inside_bounds_accepted(emit_dir: Path) -> None:
    """The bounds themselves and a value between them pass, typed as BIGINT."""
    typed = check(emit_dir, PATIENTS_TABLE, "prop__score", ["0", "5", "10"])

    assert typed == TypedPredicate(frozenset({0, 5, 10}), complement=False)


@pytest.mark.parametrize(
    "value", ["abc", ["1", "abc"], {"not_in": "abc"}], ids=["scalar", "list", "not_in"]
)
def test_uncastable_element_refused(emit_dir: Path, value: object) -> None:
    """An element that does not cast to the column's declared type is refused
    with `PredicateValueUncastable`, inside `not_in` too."""
    with pytest.raises(PredicateValueUncastable) as excinfo:
        check(emit_dir, PATIENTS_TABLE, "prop__score", value)

    assert str(excinfo.value) == f"{_LOCATION}: 'abc' does not cast to BIGINT"


@pytest.mark.parametrize("element", ["99999999999999999999", "\u0665"])
def test_number_duckdb_cannot_read_refused(emit_dir: Path, element: str) -> None:
    """A number past its column's type, or of other digits than ASCII's, is an
    uncastable element, not a conversion error of the run; the type answers
    before the column's bounds do."""
    with pytest.raises(PredicateValueUncastable) as excinfo:
        check(emit_dir, PATIENTS_TABLE, "prop__score", element)

    assert str(excinfo.value) == f"{_LOCATION}: '{element}' does not cast to BIGINT"


def test_message_names_values_and_close_match(emit_dir: Path) -> None:
    """The refusal names the location, the element, what the domain is, its
    values in declared order and the close match."""
    assert refusal(emit_dir, PATIENTS_TABLE, "prop__ward", "nroth") == (
        f"{_LOCATION}:\n"
        "  'nroth' is not a declared value of patient.ward.\n"
        "  Declared values: north, south, east.\n"
        "  Did you mean 'north'?"
    )
    assert refusal(emit_dir, ROLES_BOUND_TABLE, "elem__lifecycle", "stya") == (
        f"{_LOCATION}:\n"
        "  'stya' is not a lifecycle of type bed.\n"
        "  Declared values: stay.\n"
        "  Did you mean 'stay'?"
    )
    assert refusal(emit_dir, ROLES_BOUND_TABLE, "elem__role_name", "carrer") == (
        f"{_LOCATION}:\n"
        "  'carrer' is not a role of bed.roles__bound.\n"
        "  Declared values: carer.\n"
        "  Did you mean 'carer'?"
    )


def test_message_lists_first_40_values_counts_the_rest_no_close_match(
    emit_dir: Path,
) -> None:
    """A 45-value domain lists its first 40 in declared order and counts the
    other 5; an element close to none gets no suggestion."""
    assert refusal(emit_dir, PATIENTS_TABLE, "prop__code", "zzz") == (
        f"{_LOCATION}:\n"
        "  'zzz' is not a declared value of patient.code.\n"
        f"  Declared values: {', '.join(CODES[:40])}, and 5 more."
    )


def test_same_input_same_message(emit_dir: Path) -> None:
    """The refusal is deterministic: one input, one text."""
    first = refusal(emit_dir, PATIENTS_TABLE, "prop__code", "code_7")
    second = refusal(emit_dir, PATIENTS_TABLE, "prop__code", "code_7")

    assert first == second


def test_not_in_every_value_and_null_selects_nothing(emit_dir: Path) -> None:
    """`{not_in: [every declared value, null]}` over a closed domain is refused
    with `PredicateSelectsNothing`."""
    with pytest.raises(PredicateSelectsNothing) as excinfo:
        check(
            emit_dir,
            PATIENTS_TABLE,
            "prop__ward",
            {"not_in": ["south", None, "east", "north"]},
        )

    assert str(excinfo.value).startswith(f"{_LOCATION}: ")


@pytest.mark.parametrize(
    "inner",
    [["north", "south", "east"], ["north", "south", None]],
    ids=["every-value-without-null", "null-without-every-value"],
)
def test_not_in_leaving_a_value_or_null_accepted(
    emit_dir: Path, inner: list[str | None]
) -> None:
    """A complement that leaves NULL, or one declared value, selects
    something and passes."""
    typed = check(emit_dir, PATIENTS_TABLE, "prop__ward", {"not_in": inner})

    assert typed == TypedPredicate(frozenset(inner), complement=True)


def _unlisted_kind(spec: TableSpec) -> TableSpec:
    """The table owned by a kind neither registry lists."""
    return replace(spec, record_kind="ghost")


def _no_references_kinds(column: str) -> Callable[[TableSpec], TableSpec]:
    """The table with `column`'s `references_kinds` absent."""

    def rewrite(spec: TableSpec) -> TableSpec:
        return replace(
            spec,
            columns=tuple(
                replace(c, references_kinds=None) if c.name == column else c
                for c in spec.columns
            ),
        )

    return rewrite


def _without_column(column: str) -> Callable[[TableSpec], TableSpec]:
    """The table with `column` absent from its column list."""

    def rewrite(spec: TableSpec) -> TableSpec:
        return replace(spec, columns=tuple(c for c in spec.columns if c.name != column))

    return rewrite


@pytest.mark.parametrize(
    ("table", "column", "rewrite"),
    [
        pytest.param(
            OCCURRENCES_TABLE,
            "ref_kind__subject",
            _no_references_kinds("prop__subject"),
            id="ref_kind-undeclared",
        ),
        pytest.param(
            OCCURRENCES_TABLE,
            "ref_kind__subject",
            _without_column("prop__subject"),
            id="ref_kind-sibling-absent",
        ),
        pytest.param(
            ATTENDEES_TABLE,
            "member__who__kind",
            _no_references_kinds("member__who__kind"),
            id="member-undeclared",
        ),
        pytest.param(
            ROLES_BOUND_TABLE, "elem__lifecycle", _unlisted_kind, id="lifecycle"
        ),
        pytest.param(ROLES_BOUND_TABLE, "elem__role_name", _unlisted_kind, id="role"),
        pytest.param(PATIENTS_TABLE, "origin", _unlisted_kind, id="origin"),
    ],
)
def test_column_without_its_declaration_has_no_domain(
    emit_dir: Path,
    table: str,
    column: str,
    rewrite: Callable[[TableSpec], TableSpec],
) -> None:
    """A declared-domain column whose sidecar declaration is missing (a
    non-conformant sidecar the reader carries verbatim) has no domain, so
    no value check refuses on it."""
    with open_emit(emit_dir) as emit:
        spec = rewrite(emit.sidecar.table(table))
        assert declared_domain(emit.sidecar, spec, column) is None


_WARD_ROLES = "membership__ward__roles__bound"
_WARD_OUTPUT = "membership__ward__roles__output"
_BINDINGS = "membership__engine__decision__bindings"


@pytest.fixture(scope="module")
def shared_role_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A rowless emit whose `ward` runs `stay` (role `carer`) and `billing`
    (role `carer` too, and `payer` in `roles__output`), each a nurse, and
    whose `engine__decision` binds roles."""
    dest = tmp_path_factory.mktemp("shared_role")
    listed = (OriginDecl("listed", "listed"),)
    write_emit(
        dest,
        types=(
            TypeDecl(name="nurse", role="dimension", origins=listed),
            TypeDecl(
                name="ward",
                role="dimension",
                origins=listed,
                lifecycles=("stay", "billing"),
                element_columns={
                    "roles__bound": role_elements(),
                    "roles__output": role_elements(),
                },
            ),
        ),
        lifecycles=(
            one_state_lifecycle("stay", (RoleDecl("carer", "nurse", "roles__bound"),)),
            one_state_lifecycle(
                "billing",
                (
                    RoleDecl("carer", "nurse", "roles__bound"),
                    RoleDecl("payer", "nurse", "roles__output"),
                ),
            ),
        ),
        engine_kinds=(
            EngineKindDecl(
                name="engine__decision",
                role="fact",
                description="A decision made on a ward's lifecycle run",
                columns=decision_columns(("ward",)),
                element_columns={
                    "bindings": (
                        *member_columns("bound", ("nurse",)),
                        {"name": "elem__role_name", "type": "VARCHAR"},
                    )
                },
            ),
        ),
        rows={},
    )
    return dest


@pytest.mark.parametrize(
    ("table", "values", "described_as"),
    [
        pytest.param(
            _WARD_ROLES, ("carer",), "a role of ward.roles__bound", id="bound"
        ),
        pytest.param(
            _WARD_OUTPUT, ("payer",), "a role of ward.roles__output", id="output"
        ),
        pytest.param(
            _BINDINGS, ("carer", "payer"), "a role of a lifecycle", id="bindings"
        ),
    ],
)
def test_role_name_domain_lists_a_name_two_lifecycles_declare_once(
    shared_role_dir: Path, table: str, values: tuple[str, ...], described_as: str
) -> None:
    """`carer`, declared by both lifecycles, is one value of the roles
    collection's domain; a decision's bindings hold the roles of every
    lifecycle, sorted, each once."""
    with open_emit(shared_role_dir) as emit:
        domain = declared_domain(
            emit.sidecar, emit.sidecar.table(table), "elem__role_name"
        )
    assert domain is not None
    assert (domain.values, domain.described_as) == (values, described_as)


def test_role_name_on_another_membership_table_has_no_domain(
    emit_dir: Path,
) -> None:
    """`elem__role_name` on a membership table that is neither a roles
    collection nor a decision's bindings (an engine kind's `attendees`) has
    no declared domain."""
    with open_emit(emit_dir) as emit:
        spec = emit.sidecar.table(ATTENDEES_TABLE)
        assert declared_domain(emit.sidecar, spec, "elem__role_name") is None


def test_misspelt_binding_role_refused_with_close_match(shared_role_dir: Path) -> None:
    """A decision binding's misspelt role is refused, naming the close match."""
    assert refusal(shared_role_dir, _BINDINGS, "elem__role_name", "payr") == (
        f"{_LOCATION}:\n"
        "  'payr' is not a role of a lifecycle.\n"
        "  Declared values: carer, payer.\n"
        "  Did you mean 'payer'?"
    )
