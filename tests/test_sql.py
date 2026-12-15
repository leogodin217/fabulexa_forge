"""Tests for `fabulexa_forge._sql`: the one predicate-rendering authority.

Covers `render_predicate_condition` — the sole place that renders a condition
over a config predicate value, every form of the grammar (`=`, `IN`, `IS NULL`,
`IN … OR IS NULL`, `{not_in: X}`'s `IS NOT TRUE`) — plus its composition of
`render_typed_literal` and `quote_identifier`. `render_typed_literal` / `is_recognized_sql_type` /
`quote_identifier` themselves are exercised indirectly through the authority;
this module owns their contract as exposed through it. Also covers
`cast_predicate_element` — the plan-time constant evaluation of the same CAST
`render_typed_literal` compiles (source-row-selection sprint § The
constant-column gate) — including the '5'/'05' typed-value-identity case its
docstring names, which the event-source disjointness gate (a later phase)
relies on. Also covers `date_parse_denoted_type` — the single DATE/TIME/
TIMESTAMP denotation authority — and `render_date_parse_expr`, the one
VARCHAR->{DATE,TIME,TIMESTAMP} parse renderer every mode (dimensional,
source, base) shares (temporal-elections sprint Phase 4;
scd2-derived-temporal-parse sprint Phase 1 widens the family beyond DATE).
Also covers `render_decimal_expr` / `render_json_precision_expr` /
`forge_json_precision` / `register_render_functions` — the two value-
rendering-election authorities (value-rendering-elections sprint Phase 1).
Also covers `is_varchar_type`, the one VARCHAR predicate, `holds_zoned_instant`, the
one test of a type printed in the session's zone, and the producer-declared
type surface: `is_declared_type_name` and the one cast, `cast_to_declared_type`.
"""

from __future__ import annotations

import ast
import random
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest
from pydantic import TypeAdapter

import fabulexa_forge
from fabulexa_forge._sql import (
    cast_predicate_element,
    cast_to_declared_type,
    date_key_expr,
    date_parse_denoted_type,
    date_parse_expr,
    forge_json_precision,
    holds_zoned_instant,
    is_declared_type_name,
    is_integer_type,
    is_signed_integer_type,
    is_varchar_type,
    quote_identifier,
    register_render_functions,
    render_date_parse_expr,
    render_decimal_expr,
    render_json_precision_expr,
    render_predicate_condition,
)
from fabulexa_forge.config.models import PredicateValue
from fabulexa_forge.reader.errors import SidecarStructureError

# ---------------------------------------------------------------------------
# Scalar rendering — byte-identical to a manual render_typed_literal composition
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "column,value,sql_type,expected",
    [
        ("prop__status", "active", "VARCHAR", "\"prop__status\" = 'active'"),
        ("prop__count", "7", "BIGINT", "\"prop__count\" = CAST('7' AS BIGINT)"),
        (
            "prop__ready",
            "true",
            "BOOLEAN",
            "\"prop__ready\" = CAST('true' AS BOOLEAN)",
        ),
        (
            "prop__amount",
            "9.99",
            "DECIMAL(10,2)",
            "\"prop__amount\" = CAST('9.99' AS DECIMAL(10,2))",
        ),
    ],
)
def test_scalar_renders_equals_typed_literal(
    column: str, value: str, sql_type: str, expected: str
) -> None:
    """A scalar value renders `"col" = <typed literal>` for each recommended
    column type, byte-identical to a manual `render_typed_literal` composition."""
    assert render_predicate_condition(column, value, sql_type, None) == expected


def test_scalar_varchar_renders_raw_single_quoted_literal() -> None:
    """VARCHAR renders the raw single-quoted literal, no CAST — the history
    `value` surface's untyped comparison."""
    rendered = render_predicate_condition("value", "completed", "VARCHAR", None)
    assert rendered == "\"value\" = 'completed'"


# ---------------------------------------------------------------------------
# List rendering — IN, preserving element order
# ---------------------------------------------------------------------------


def test_one_element_list_renders_in_not_equals() -> None:
    """A one-element list still renders `IN`, never collapses to `=`."""
    rendered = render_predicate_condition(
        "prop__decision_type", ["referred"], "VARCHAR", None
    )
    assert rendered == "\"prop__decision_type\" IN ('referred')"


def test_multi_element_list_preserves_config_order() -> None:
    """A multi-element list renders `IN` with elements in config order, not
    sorted or deduplicated by the renderer."""
    rendered = render_predicate_condition(
        "prop__decision_type",
        ["referred", "admitted", "discharged"],
        "VARCHAR",
        None,
    )
    assert rendered == (
        "\"prop__decision_type\" IN ('referred', 'admitted', 'discharged')"
    )


def test_list_elements_typed_individually() -> None:
    """Each list element is typed by `render_typed_literal` against sql_type —
    a list is exactly the scalar rule applied element-wise."""
    rendered = render_predicate_condition(
        "prop__priority", ["1", "2", "3"], "BIGINT", None
    )
    assert rendered == (
        "\"prop__priority\" IN (CAST('1' AS BIGINT),"
        " CAST('2' AS BIGINT), CAST('3' AS BIGINT))"
    )


# ---------------------------------------------------------------------------
# Alias qualification
# ---------------------------------------------------------------------------


def test_alias_none_leaves_column_unqualified() -> None:
    """alias=None produces an unqualified condition."""
    rendered = render_predicate_condition("elem__role", "lead", "VARCHAR", None)
    assert rendered == "\"elem__role\" = 'lead'"


def test_alias_qualifies_scalar_condition() -> None:
    """A non-None alias qualifies the column as `<alias>."<column>"`, spliced
    verbatim — the point-in-time membership FK's correlated-subquery form."""
    rendered = render_predicate_condition("elem__role", "lead", "VARCHAR", "h")
    assert rendered == "h.\"elem__role\" = 'lead'"


def test_alias_qualifies_list_condition() -> None:
    """An alias qualifies the column in the IN form too."""
    rendered = render_predicate_condition(
        "elem__role", ["lead", "backup"], "VARCHAR", "h"
    )
    assert rendered == "h.\"elem__role\" IN ('lead', 'backup')"


# ---------------------------------------------------------------------------
# str discrimination — never treated as a Sequence of characters
# ---------------------------------------------------------------------------


def test_single_char_str_value_takes_scalar_branch() -> None:
    """Discrimination is on `isinstance(value, str)`, never `Sequence` — a
    single-character string renders `=`, not `IN` over its (one) character."""
    rendered = render_predicate_condition("prop__code", "a", "VARCHAR", None)
    assert rendered == "\"prop__code\" = 'a'"


def test_multi_char_str_value_never_iterated() -> None:
    """A multi-character string is one scalar literal, never split into an
    IN list of its characters."""
    rendered = render_predicate_condition("prop__code", "abc", "VARCHAR", None)
    assert rendered == "\"prop__code\" = 'abc'"
    assert "IN" not in rendered


# ---------------------------------------------------------------------------
# Any declared type casts; a string that is no type name is refused
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("sql_type", ["BLOB", "TIMESTAMP", "JSON", "DATE", "UUID"])
def test_any_declared_type_renders_a_cast(sql_type: str) -> None:
    """A type outside the scalar families casts each element to itself, in the
    scalar and the list form."""
    assert render_predicate_condition("prop__c", "x", sql_type, None) == (
        f"\"prop__c\" = CAST('x' AS {sql_type})"
    )
    assert render_predicate_condition("prop__c", ["x", "y"], sql_type, None) == (
        f"\"prop__c\" IN (CAST('x' AS {sql_type}), CAST('y' AS {sql_type}))"
    )


@pytest.mark.parametrize("value", ["1", ["1", "2"]], ids=["scalar", "list"])
def test_column_type_that_is_no_type_name_raises(value: PredicateValue) -> None:
    """A column type that is no type name raises SidecarStructureError naming
    it, in the scalar and the list form."""
    with pytest.raises(SidecarStructureError, match="'BIGINT; SELECT 1'"):
        render_predicate_condition("prop__c", value, "BIGINT; SELECT 1", None)


# ---------------------------------------------------------------------------
# Column quoting
# ---------------------------------------------------------------------------


def test_column_quoted_via_quote_identifier() -> None:
    """The column name is quoted exactly as `quote_identifier` would render it,
    including doubling an embedded quote."""
    rendered = render_predicate_condition('weird"col', "v", "VARCHAR", None)
    assert rendered.startswith(quote_identifier('weird"col'))


# ---------------------------------------------------------------------------
# The grammar's NULL and complement forms (Claim 2): read from the value
# alone; a scalar and a list without null keep the text asserted above
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "sql_type", "expected"),
    [
        pytest.param([None], "VARCHAR", '"prop__ward" IS NULL', id="null"),
        pytest.param(
            ["north", None],
            "VARCHAR",
            '("prop__ward" IN (\'north\') OR "prop__ward" IS NULL)',
            id="list-with-null",
        ),
        pytest.param(
            [None, "1", "2"],
            "BIGINT",
            "(\"prop__ward\" IN (CAST('1' AS BIGINT), CAST('2' AS BIGINT))"
            ' OR "prop__ward" IS NULL)',
            id="list-with-null-typed",
        ),
        pytest.param(
            {"not_in": "north"},
            "VARCHAR",
            "(\"prop__ward\" = 'north') IS NOT TRUE",
            id="not-in-scalar",
        ),
        pytest.param(
            {"not_in": ["north", "south"]},
            "VARCHAR",
            "(\"prop__ward\" IN ('north', 'south')) IS NOT TRUE",
            id="not-in-list",
        ),
        pytest.param(
            {"not_in": ["north", None]},
            "VARCHAR",
            '(("prop__ward" IN (\'north\') OR "prop__ward" IS NULL)) IS NOT TRUE',
            id="not-in-list-with-null",
        ),
        pytest.param(
            {"not_in": [None]},
            "VARCHAR",
            '("prop__ward" IS NULL) IS NOT TRUE',
            id="not-in-null",
        ),
    ],
)
def test_null_and_complement_forms_render(
    value: object, sql_type: str, expected: str
) -> None:
    """`[null]` renders `IS NULL`, a list with null `(IN … OR IS NULL)`, and
    `{not_in: X}` `(<X's condition>) IS NOT TRUE`."""
    rendered = render_predicate_condition(
        "prop__ward", _predicate(value), sql_type, None
    )
    assert rendered == expected


def test_complement_form_alias_qualified() -> None:
    """An alias qualifies the column inside the complement too."""
    rendered = render_predicate_condition(
        "elem__role", _predicate({"not_in": ["lead", None]}), "VARCHAR", "h"
    )
    assert rendered == (
        '((h."elem__role" IN (\'lead\') OR h."elem__role" IS NULL)) IS NOT TRUE'
    )


def test_complement_and_null_forms_select_by_three_valued_logic() -> None:
    """Executed over a, b and NULL, each form selects exactly its rows: the
    complement keeps the NULL row its positive leaves out."""
    rows = "(VALUES ('a'), ('b'), (NULL)) AS t(v)"
    cases: list[tuple[object, list[str | None]]] = [
        ("a", ["a"]),
        ({"not_in": "a"}, ["b", None]),
        (["a", None], ["a", None]),
        ({"not_in": ["a", None]}, ["b"]),
        ([None], [None]),
        ({"not_in": [None]}, ["a", "b"]),
    ]
    with duckdb.connect() as conn:
        for value, expected in cases:
            condition = render_predicate_condition(
                "v", _predicate(value), "VARCHAR", None
            )
            selected = conn.execute(
                f"SELECT v FROM {rows} WHERE {condition} ORDER BY v NULLS LAST"
            ).fetchall()
            assert [row[0] for row in selected] == expected, value


def _predicate(value: object) -> PredicateValue:
    """`value` parsed as the config parses a predicate value."""
    return TypeAdapter(PredicateValue).validate_python(value)


# ---------------------------------------------------------------------------
# The sole authority, decided structurally (Claim 2): an AST scan of the
# package for the three things a predicate renderer must do
# ---------------------------------------------------------------------------

#: Every module that builds a SQL literal from a string (a
#: `render_typed_literal` call or the `''` quote escape), with what it quotes.
#: None quotes a config predicate value; a new module building a literal
#: fails the scan until it is shown not to be a second predicate renderer.
_LITERAL_BUILDERS = {
    "_sql.py": "the authority itself",
    "corrupters/operations/_mutations.py": "fork_path, kind and property names",
    "corrupters/operations/_units.py": "a kind name",
    "corrupters/operations/dangle_reference.py": "the dangling-id prefix",
    "corrupters/operations/mispoint_reference.py": "fork_path",
    "corrupters/selection.py": "corrupt-config equality `where` (str values)",
    "derivations/reference_resolution.py": "fork_path",
    "exporters/dimensional/columns.py": "a value_map's source values",
    "exporters/dimensional/grains.py": "kind, property and fork_path names",
    "exporters/supplements.py": "a supplement's cells",
}

#: The modules that read a `NotIn`'s `not_in`: the authority renders it; the
#: shared value check type-checks its elements and renders no SQL.
_COMPLEMENT_READERS = {"_sql.py", "predicate_values.py"}


def predicate_rendering_sites(root: Path) -> dict[str, set[str]]:
    """Each module under `root` that carries a predicate-rendering marker.

    The markers, decided on the AST (formatting, names and comments aside):
    `not_in` (reads a `NotIn`'s `.not_in`, the complement form's dispatch),
    `IS NOT TRUE` (a non-docstring string, f-string parts included, holding
    the complement's SQL) and `literal` (calls `render_typed_literal` or
    escapes a quote with `.replace("'", "''")` — typing an element into SQL).

    Args:
        root: A package directory.

    Returns:
        Module path relative to `root` -> its markers; unmarked modules absent.
    """
    sites: dict[str, set[str]] = {}
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docstrings = {
            id(node.value)
            for node in ast.walk(tree)
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
        }
        markers: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr == "not_in":
                markers.add("not_in")
            elif (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in docstrings
                and "IS NOT TRUE" in node.value.upper()
            ):
                markers.add("IS NOT TRUE")
            elif isinstance(node, ast.Call):
                func = node.func
                name = func.id if isinstance(func, ast.Name) else None
                if isinstance(func, ast.Attribute):
                    name = func.attr
                args = [a.value for a in node.args if isinstance(a, ast.Constant)]
                if name == "render_typed_literal" or (
                    name == "replace" and args == ["'", "''"]
                ):
                    markers.add("literal")
        if markers:
            sites[path.relative_to(root).as_posix()] = markers
    return sites


def test_render_predicate_condition_is_the_only_predicate_renderer() -> None:
    """Claim 2: only `_sql.py` writes the complement's SQL; only it and the
    shared value check (which renders nothing) dispatch the complement form; and
    every module typing a string into a SQL literal is a listed builder of
    something other than a config predicate value. The authority carries all
    three markers, so the scan is not vacuous."""
    sites = predicate_rendering_sites(Path(fabulexa_forge.__file__).parent)

    def carrying(marker: str) -> set[str]:
        return {module for module, found in sites.items() if marker in found}

    assert sites["_sql.py"] == {"not_in", "IS NOT TRUE", "literal"}
    assert carrying("IS NOT TRUE") == {"_sql.py"}
    assert carrying("not_in") <= _COMPLEMENT_READERS
    assert carrying("literal") <= set(_LITERAL_BUILDERS)


_SECOND_COMPLEMENT_RENDERER = """
def render(column, value, sql_type):
    if isinstance(value, str):
        return f"{column} = {render_typed_literal(value, sql_type)}"
    return f"({render(column, value.not_in, sql_type)}) IS NOT TRUE"
"""

_SECOND_POSITIVE_RENDERER = """
def render(column, value):
    quoted = ", ".join("'" + v.replace("'", "''") + "'" for v in value)
    return f"{column} IN ({quoted})"
"""


@pytest.mark.parametrize(
    ("source", "markers"),
    [
        pytest.param(
            _SECOND_COMPLEMENT_RENDERER,
            {"not_in", "IS NOT TRUE", "literal"},
            id="complement",
        ),
        pytest.param(_SECOND_POSITIVE_RENDERER, {"literal"}, id="positive-only"),
    ],
)
def test_scan_flags_a_planted_second_renderer(
    tmp_path: Path, source: str, markers: set[str]
) -> None:
    """A second renderer planted in a new module carries the markers the
    structural test refuses (every one outside the allowed modules); a
    docstring naming `IS NOT TRUE` carries none."""
    rogue = tmp_path / "exporters" / "rogue.py"
    rogue.parent.mkdir()
    rogue.write_text(source, encoding="utf-8")
    (tmp_path / "prose.py").write_text('"""Renders IS NOT TRUE."""\n', encoding="utf-8")

    assert predicate_rendering_sites(tmp_path) == {"exporters/rogue.py": markers}


# ---------------------------------------------------------------------------
# cast_predicate_element — the plan-time constant evaluation of the CAST
# render_typed_literal compiles
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "element,sql_type,expected",
    [
        ("hello", "VARCHAR", "hello"),
        ("7", "BIGINT", 7),
        ("7", "SMALLINT", 7),
        ("3.5", "DOUBLE", 3.5),
        ("true", "BOOLEAN", True),
        ("false", "BOOLEAN", False),
        ("9.99", "DECIMAL(10,2)", Decimal("9.99")),
    ],
)
def test_cast_predicate_element_typed_value(
    element: str, sql_type: str, expected: object
) -> None:
    """Each recognized type family casts its element to the matching Python
    type — the same value `render_typed_literal`'s CAST would produce."""
    assert cast_predicate_element(element, sql_type, "UTC") == expected


@pytest.mark.parametrize(
    "true_literal",
    ["true", "TRUE", "t", "T", "yes", "Yes", "y", "1"],
)
def test_cast_predicate_element_boolean_true_literals(true_literal: str) -> None:
    """Every DuckDB-recognized truthy literal (case-insensitive) casts True."""
    assert cast_predicate_element(true_literal, "BOOLEAN", "UTC") is True


@pytest.mark.parametrize(
    "false_literal",
    ["false", "FALSE", "f", "F", "no", "No", "n", "0"],
)
def test_cast_predicate_element_boolean_false_literals(false_literal: str) -> None:
    """Every DuckDB-recognized falsy literal (case-insensitive) casts False."""
    assert cast_predicate_element(false_literal, "BOOLEAN", "UTC") is False


def test_cast_predicate_element_bigint_two_spellings_equate() -> None:
    """'5' and '05' under BIGINT are one typed value — `==` and `hash` both
    realize typed-value identity, never string identity (the disjointness
    gate's comparison set relies on this)."""
    five = cast_predicate_element("5", "BIGINT", "UTC")
    zero_five = cast_predicate_element("05", "BIGINT", "UTC")
    assert five == zero_five
    assert hash(five) == hash(zero_five)
    assert {five, zero_five} == {five}


def test_cast_predicate_element_bigint_distinct_values_not_equal() -> None:
    """Two genuinely distinct BIGINT values are not equal — the equating
    above is about spelling, not about collapsing every value to one."""
    assert cast_predicate_element("5", "BIGINT", "UTC") != cast_predicate_element(
        "6", "BIGINT", "UTC"
    )


@pytest.mark.parametrize(
    "element,sql_type",
    [
        ("abc", "BIGINT"),
        ("1.5", "BIGINT"),
        ("", "BIGINT"),
        ("abc", "DOUBLE"),
        ("maybe", "BOOLEAN"),
        ("abc", "DECIMAL(10,2)"),
        ("99999999999999999999", "BIGINT"),
        ("-1", "UTINYINT"),
        ("\u0665", "BIGINT"),
        ("\uff15", "DOUBLE"),
        ("100000000", "DECIMAL(10,2)"),
        ("99999999.995", "DECIMAL(10,2)"),
        ("\u0665", "DECIMAL(10,2)"),
        ("NaN", "DECIMAL(10,2)"),
    ],
)
def test_cast_predicate_element_uncastable_raises_value_error(
    element: str, sql_type: str
) -> None:
    """An element the declared type cannot cast raises ValueError naming the
    element — the caller wraps this into `PredicateValueUncastable`."""
    with pytest.raises(ValueError) as excinfo:
        cast_predicate_element(element, sql_type, "UTC")
    assert f"{element!r} does not cast to {sql_type}" == str(excinfo.value)


def _duckdb_holds(element: str, sql_type: str) -> tuple[bool, object]:
    """Whether DuckDB casts `element` to `sql_type`, and the value it gives."""
    condition = render_predicate_condition("c", element, sql_type, None)
    literal = condition.removeprefix('"c" = ')
    try:
        with duckdb.connect(":memory:") as conn:
            row = conn.execute(f"SELECT {literal}").fetchone()
    except duckdb.Error:
        return False, None
    assert row is not None
    return True, row[0]


def _check_holds(element: str, sql_type: str) -> tuple[bool, object]:
    """Whether `cast_predicate_element` accepts `element`, and its value."""
    try:
        return True, cast_predicate_element(element, sql_type, "UTC")
    except ValueError:
        return False, None


@pytest.mark.parametrize(
    "sql_type,minimum,maximum",
    [
        ("TINYINT", -(2**7), 2**7 - 1),
        ("SMALLINT", -(2**15), 2**15 - 1),
        ("INTEGER", -(2**31), 2**31 - 1),
        ("BIGINT", -(2**63), 2**63 - 1),
        ("bigint", -(2**63), 2**63 - 1),
        ("HUGEINT", -(2**127), 2**127 - 1),
        ("UTINYINT", 0, 2**8 - 1),
        ("USMALLINT", 0, 2**16 - 1),
        ("UINTEGER", 0, 2**32 - 1),
        ("UBIGINT", 0, 2**64 - 1),
        ("UHUGEINT", 0, 2**128 - 1),
    ],
)
def test_cast_predicate_element_agrees_with_duckdb_at_integer_bounds(
    sql_type: str, minimum: int, maximum: int
) -> None:
    """Both bounds of every integer type are held and the next value past each
    is refused, as DuckDB holds and refuses them."""
    elements = {str(minimum): True, str(maximum): True}
    elements |= {str(minimum - 1): False, str(maximum + 1): False}

    checked = {element: _check_holds(element, sql_type) for element in elements}

    assert {element: held for element, (held, _) in checked.items()} == elements
    assert checked == {element: _duckdb_holds(element, sql_type) for element in checked}


@pytest.mark.parametrize(
    "sql_type,precision,scale",
    [
        ("DECIMAL", 18, 3),
        ("numeric", 18, 3),
        ("DECIMAL(4)", 4, 0),
        ("DECIMAL(10,2)", 10, 2),
        ("NUMERIC( 9 , 4 )", 9, 4),
        ("DECIMAL(3,3)", 3, 3),
        ("DECIMAL(38,0)", 38, 0),
        ("DECIMAL(38,10)", 38, 10),
    ],
)
def test_cast_predicate_element_agrees_with_duckdb_at_decimal_bounds(
    sql_type: str, precision: int, scale: int
) -> None:
    """The greatest value of a DECIMAL is held, and so is a longer fraction
    DuckDB rounds down to it; one it rounds up past the precision, and the next
    whole power of ten, are refused. Either sign."""
    whole = "9" * (precision - scale) or "0"
    greatest = f"{whole}.{'9' * scale}" if scale else whole
    fraction = greatest if scale else f"{greatest}."
    positive = {
        greatest: True,
        f"{fraction}4": True,
        f"{fraction}5": False,
        "1" + "0" * (precision - scale): False,
    }
    elements = {f"{s}{e}": held for e, held in positive.items() for s in ("", "-")}

    held = {element: _check_holds(element, sql_type)[0] for element in elements}

    assert held == elements
    assert held == {e: _duckdb_holds(e, sql_type)[0] for e in elements}


@pytest.mark.parametrize("sql_type", ["BIGINT", "UBIGINT", "DOUBLE", "DECIMAL(10,2)"])
@pytest.mark.parametrize(
    "element,held",
    [
        pytest.param("007", True, id="leading-zeros"),
        pytest.param("+5", True, id="plus"),
        pytest.param("-0", True, id="minus-zero"),
        pytest.param(" 5\t", True, id="ascii-space"),
        pytest.param("1_000", True, id="underscore"),
        pytest.param("\u0665", False, id="arabic-indic-digit"),
        pytest.param("1\uff15", False, id="fullwidth-digit"),
        pytest.param("\u00a05", False, id="no-break-space"),
        pytest.param("\x1c5", False, id="ascii-separator"),
        pytest.param("_1", False, id="leading-underscore"),
        pytest.param("", False, id="empty"),
    ],
)
def test_cast_predicate_element_agrees_with_duckdb_on_spelling(
    sql_type: str, element: str, held: bool
) -> None:
    """A number is read in the spellings DuckDB reads, and as the same value;
    a digit or a space of another script is none."""
    checked = _check_holds(element, sql_type)

    assert checked[0] is held
    assert checked == _duckdb_holds(element, sql_type)


_UUID = "a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11"


@pytest.mark.parametrize(
    "sql_type,held,refused",
    [
        pytest.param(
            "BOOLEAN",
            ["true", "FALSE", "t", "F", "Yes", "no", "y", "N", "1", "0"],
            [" true ", "true ", "\tfalse", "1 ", "\u00a0true", "", "2", "on", "nan"],
            id="boolean",
        ),
        *(
            pytest.param(
                sql_type,
                [" 1.5 ", "nan", "-inf", "Infinity", "1e400", "1e-400", "1_0.5"],
                ["", " ", "1.5x", "1_", "_1", "1e", "0x10", "1.5\x00"],
                id=sql_type.lower(),
            )
            for sql_type in ("DOUBLE", "FLOAT", "REAL")
        ),
        pytest.param(
            "DATE",
            [" 2024-01-05 ", "infinity", "5881580-07-10"],
            ["", "9999999-01-01", "5881580-07-11", "2024-02-30", "nan"],
            id="date",
        ),
        pytest.param(
            "TIME",
            [" 10:00:00 ", "10:00:00.123456"],
            ["", "25:00:00", "inf"],
            id="time",
        ),
        *(
            pytest.param(
                sql_type,
                [" 2024-01-05 10:00:00 ", "2024-01-05", "-infinity"],
                ["", "300000-01-01 00:00:00", "2024-01-05 25:00:00", "nan"],
                id=sql_type.lower().replace(" ", "-"),
            )
            for sql_type in ("TIMESTAMP", "TIMESTAMPTZ", "TIMESTAMP WITH TIME ZONE")
        ),
        pytest.param(
            "UUID",
            [_UUID, _UUID.upper(), f"{{{_UUID}}}"],
            ["", f" {_UUID} ", _UUID[:8], "nan"],
            id="uuid",
        ),
        *(
            pytest.param(
                sql_type,
                ["", " a ", "it's", "\u0665", "nan"],
                ["a\x00b"],
                id=sql_type.lower(),
            )
            for sql_type in ("VARCHAR", "VARCHAR(3)")
        ),
    ],
)
def test_cast_predicate_element_agrees_with_duckdb_on_every_other_type(
    sql_type: str, held: list[str], refused: list[str]
) -> None:
    """Surrounding spaces, empty strings, special values and values past a
    type's range are held or refused as DuckDB holds or refuses them."""
    elements = dict.fromkeys(held, True) | dict.fromkeys(refused, False)

    checked = {element: _check_holds(element, sql_type)[0] for element in elements}

    assert checked == elements
    assert checked == {e: _duckdb_holds(e, sql_type)[0] for e in elements}


@pytest.mark.parametrize(
    "element,other_spelling,sql_type,expected",
    [
        ("2024-1-5", "2024-01-05", "DATE", "2024-01-05"),
        (
            "A0EEBC99-9C0B-4EF8-BB6D-6BB9BD380A11",
            "a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11",
            "UUID",
            "a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11",
        ),
        (
            "2024-01-05 10:00:00+02",
            "2024-01-05 08:00:00",
            "TIMESTAMP WITH TIME ZONE",
            "2024-01-05 08:00:00+00",
        ),
        ("[1,2]", "[ 1, 2 ]", "INTEGER[]", "[1, 2]"),
    ],
)
def test_cast_predicate_element_other_types_are_duckdb_text(
    element: str, other_spelling: str, sql_type: str, expected: str
) -> None:
    """A type Python does not evaluate yields DuckDB's text of the cast value,
    so two spellings of one value are one value; a zoned type reads in UTC."""
    assert cast_predicate_element(element, sql_type, "UTC") == expected
    assert cast_predicate_element(other_spelling, sql_type, "UTC") == expected


@pytest.mark.parametrize(
    "element,sql_type",
    [
        ("2024-13-01", "DATE"),
        ("not-a-uuid", "UUID"),
        ("x", "ENUM('a', 'b')"),
        ("x", "NO_SUCH_TYPE"),
    ],
)
def test_cast_predicate_element_duckdb_refusal_raises_value_error(
    element: str, sql_type: str
) -> None:
    """An element DuckDB cannot cast, under a type it knows or not, raises the
    ValueError the Python-evaluated families raise."""
    with pytest.raises(ValueError) as excinfo:
        cast_predicate_element(element, sql_type, "UTC")
    assert f"{element!r} does not cast to {sql_type}" == str(excinfo.value)


def test_cast_predicate_element_reads_a_zoned_element_in_the_zone() -> None:
    """Under a zoned type an element without an offset is an instant of the
    given zone; one with an offset is the same instant in every zone."""

    def berlin(element: str) -> object:
        return cast_predicate_element(element, "TIMESTAMPTZ", "Europe/Berlin")

    assert berlin("2024-01-05 00:00:00") == berlin("2024-01-04 23:00:00+00")
    assert berlin("2024-01-05 00:00:00") != berlin("2024-01-05 00:00:00+00")


def test_cast_predicate_element_non_type_name_raises() -> None:
    """A string that is no type name raises SidecarStructureError naming it,
    not the uncastable-element ValueError."""
    with pytest.raises(SidecarStructureError, match="'DATE; SELECT 1'"):
        cast_predicate_element("2024-01-05", "DATE; SELECT 1", "UTC")


def test_cast_predicate_element_returns_hashable_value() -> None:
    """Every returned typed value is hashable — the disjointness gate builds
    a set from each `TypedPredicate`'s `elements` across `where` entries."""
    hash(cast_predicate_element("hello", "VARCHAR", "UTC"))
    hash(cast_predicate_element("7", "BIGINT", "UTC"))
    hash(cast_predicate_element("true", "BOOLEAN", "UTC"))
    hash(cast_predicate_element("9.99", "DECIMAL(10,2)", "UTC"))


# ---------------------------------------------------------------------------
# render_date_parse_expr — the one VARCHAR->{DATE,TIME,TIMESTAMP} parse
# renderer, denoted by the format (date_parse_denoted_type)
# ---------------------------------------------------------------------------


def _execute_date_parse(
    value: str | None,
    date_format: str,
    *,
    table_label: str = "visits",
    from_table: str = "visits",
    column_name: str = "dob",
) -> tuple[object, str]:
    """Execute render_date_parse_expr's SQL fragment against a one-row table,
    returning the parsed value and the fragment's DuckDB type name.

    `from_table` is the physical table the SELECT reads from; `table_label`
    is the (independently-controlled) name spliced into the guard's error
    message — separate parameters so a test can prove attribution uses
    `table_label`, not the physical FROM table.
    """
    conn = duckdb.connect(":memory:")
    conn.execute(f'CREATE TABLE "{from_table}" ("{column_name}" VARCHAR)')
    conn.execute(f'INSERT INTO "{from_table}" VALUES (?)', [value])
    expr = render_date_parse_expr(
        f'"{from_table}"."{column_name}"',
        date_format,
        "parsed",
        column_name,
        table_label,
    )
    try:
        row = conn.execute(
            f"SELECT parsed, typeof(parsed)"
            f' FROM (SELECT {expr} FROM "{from_table}") "_typed"'
        ).fetchone()
    finally:
        conn.close()
    assert row is not None
    return row[0], row[1]


def _run_date_parse(
    value: str | None,
    date_format: str,
    *,
    table_label: str = "visits",
    from_table: str = "visits",
    column_name: str = "dob",
) -> object:
    """Execute render_date_parse_expr's SQL fragment, returning only the
    parsed value (see `_execute_date_parse` for the value+type pair)."""
    return _execute_date_parse(
        value,
        date_format,
        table_label=table_label,
        from_table=from_table,
        column_name=column_name,
    )[0]


def test_render_date_parse_expr_match_yields_date() -> None:
    """A value matching the format parses to the correct DATE."""
    assert _run_date_parse("2024-01-15", "%Y-%m-%d") == date(2024, 1, 15)


def test_render_date_parse_expr_null_source_yields_null() -> None:
    """A NULL source value yields NULL, not a parse failure."""
    assert _run_date_parse(None, "%Y-%m-%d") is None


def test_render_date_parse_expr_mismatch_names_table_column_value() -> None:
    """A non-matching non-NULL value fails loudly, naming table_label, the
    source column, and the offending value — never a silent NULL."""
    conn = duckdb.connect(":memory:")
    conn.execute('CREATE TABLE "_grain" ("dob" VARCHAR)')
    conn.execute('INSERT INTO "_grain" VALUES (?)', ["not-a-date"])
    expr = render_date_parse_expr(
        '"_grain"."dob"', "%Y-%m-%d", "birth_date", "dob", "visits"
    )
    try:
        with pytest.raises(duckdb.Error) as excinfo:
            conn.execute(f'SELECT {expr} FROM "_grain"').fetchall()
    finally:
        conn.close()
    message = str(excinfo.value)
    assert "visits" in message
    assert "dob" in message
    assert "not-a-date" in message
    assert "%Y-%m-%d" in message


def test_render_date_parse_expr_names_the_column_of_a_wrapped_source() -> None:
    """Over an expression, the guard names the column it is told, not a piece
    of the SQL."""
    source = """NULLIF("_grain"."dob", 'n.a.')"""
    expr = render_date_parse_expr(source, "%Y-%m-%d", "birth_date", "dob", "visits")
    with duckdb.connect(":memory:") as conn:
        conn.execute('CREATE TABLE "_grain" ("dob" VARCHAR)')
        conn.execute('INSERT INTO "_grain" VALUES (?)', ["nope"])
        with pytest.raises(duckdb.Error, match=r"date_parse on 'visits\.dob': value"):
            conn.execute(f'SELECT {expr} FROM "_grain"').fetchall()


def test_render_date_parse_expr_table_label_independent_of_from_table() -> None:
    """The guard names table_label, not the physical FROM table it reads."""
    conn = duckdb.connect(":memory:")
    conn.execute('CREATE TABLE "_grain" ("dob" VARCHAR)')
    conn.execute('INSERT INTO "_grain" VALUES (?)', ["nope"])
    expr = render_date_parse_expr(
        '"_grain"."dob"', "%Y-%m-%d", "birth_date", "dob", "output_table"
    )
    try:
        with pytest.raises(duckdb.Error) as excinfo:
            conn.execute(f'SELECT {expr} FROM "_grain"').fetchall()
    finally:
        conn.close()
    assert "output_table" in str(excinfo.value)


def test_render_date_parse_expr_quotes_splice_safely() -> None:
    """A table_label containing a single quote splices safely (no SQL
    breakout) and its unescaped text survives into the raised error."""
    value = _run_date_parse(
        "2024-01-15", "%Y-%m-%d", table_label="vi'sits", column_name="dob"
    )
    assert value == date(2024, 1, 15)

    conn = duckdb.connect(":memory:")
    conn.execute('CREATE TABLE "_grain" ("dob" VARCHAR)')
    conn.execute('INSERT INTO "_grain" VALUES (?)', ["bad-value"])
    expr = render_date_parse_expr(
        '"_grain"."dob"', "%Y-%m-%d", "parsed", "dob", "vi'sits"
    )
    try:
        with pytest.raises(duckdb.Error) as excinfo:
            conn.execute(f'SELECT {expr} FROM "_grain"').fetchall()
    finally:
        conn.close()
    assert "vi'sits" in str(excinfo.value)


# ---------------------------------------------------------------------------
# date_parse_denoted_type — the single denotation authority
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "fmt,expected",
    [
        ("%Y-%m-%d", "DATE"),
        ("%d %B %Y", "DATE"),
        ("%Y/%b/%d", "DATE"),
        ("%Y-%m-%d %H:%M:%S", "TIMESTAMP"),
        ("%Y-%m-%d %I:%M %p", "TIMESTAMP"),
        ("%H:%M", "TIME"),
        ("%I:%M %p", "TIME"),
    ],
)
def test_date_parse_denoted_type(fmt: str, expected: str) -> None:
    """A date-only format denotes DATE, a date+time format denotes
    TIMESTAMP, a time-only format denotes TIME — across directive variants
    (%I+%p, %b/%B)."""
    assert date_parse_denoted_type(fmt) == expected


# ---------------------------------------------------------------------------
# The renderer emits the denoted type
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw_value,date_format,expected_type,expected_value",
    [
        (
            "2026-08-17 14:30:05",
            "%Y-%m-%d %H:%M:%S",
            "TIMESTAMP",
            datetime(2026, 8, 17, 14, 30, 5),
        ),
        ("14:30:05", "%H:%M:%S", "TIME", time(14, 30, 5)),
        ("2024-01-15", "%Y-%m-%d", "DATE", date(2024, 1, 15)),
    ],
    ids=["timestamp", "time", "date"],
)
def test_render_date_parse_expr_denotation_type(
    raw_value: str, date_format: str, expected_type: str, expected_value: object
) -> None:
    """A datetime format's fragment is typed TIMESTAMP, a time-only format's
    is typed TIME, and a date-only format's is typed DATE (existing behavior,
    unchanged) — each parsing to the correct value."""
    value, sql_type = _execute_date_parse(raw_value, date_format)
    assert sql_type == expected_type
    assert value == expected_value


# ---------------------------------------------------------------------------
# NULL source yields NULL of the denoted type
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("date_format", ["%H:%M:%S", "%Y-%m-%d %H:%M:%S"])
def test_render_date_parse_expr_null_source_yields_null_of_denoted_type(
    date_format: str,
) -> None:
    """A NULL source value yields NULL of the format's denoted type for the
    TIME and TIMESTAMP denotations too (DATE is covered by the existing
    `test_render_date_parse_expr_null_source_yields_null`)."""
    value, sql_type = _execute_date_parse(None, date_format)
    assert value is None
    assert sql_type == date_parse_denoted_type(date_format)


# ---------------------------------------------------------------------------
# date_key_expr — the one yyyymmdd key authority (date-dimension sprint Phase 1)
# ---------------------------------------------------------------------------


def _evaluate_date_key(date_literal: str) -> object:
    """Evaluate `date_key_expr` over a bare DATE/NULL::DATE literal."""
    conn = duckdb.connect(":memory:")
    try:
        expr = date_key_expr(date_literal)
        row = conn.execute(f"SELECT {expr}").fetchone()
    finally:
        conn.close()
    assert row is not None
    return row[0]


def test_date_key_expr_evaluates_yyyymmdd() -> None:
    """A DATE literal evaluates to its integer yyyymmdd key."""
    assert _evaluate_date_key("DATE '2024-01-02'") == 20240102


def test_date_key_expr_pads_low_year() -> None:
    """A pre-1000 year renders without dropping leading zeros."""
    assert _evaluate_date_key("DATE '0999-12-31'") == 9991231


def test_date_key_expr_null_propagates() -> None:
    """A NULL DATE evaluates to NULL, not an error."""
    assert _evaluate_date_key("NULL::DATE") is None


def test_date_key_expr_carries_no_alias() -> None:
    """The returned expression text carries no `AS "<name>"` column alias
    (the trailing `AS INTEGER` is the CAST's type, not a column alias)."""
    assert 'AS "' not in date_key_expr("DATE '2024-01-02'")


# ---------------------------------------------------------------------------
# date_parse_expr — the bare authority render_date_parse_expr wraps
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "date_format",
    ["%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%H:%M:%S"],
    ids=["date", "timestamp", "time"],
)
def test_date_parse_expr_plus_alias_equals_render_date_parse_expr(
    date_format: str,
) -> None:
    """`date_parse_expr(...) + ' AS "x"'` equals `render_date_parse_expr(...)`
    byte-for-byte, for a DATE, a naive TIMESTAMP, and a TIME format."""
    bare = date_parse_expr('"_grain"."dob"', date_format, "dob", "visits")
    aliased = render_date_parse_expr(
        '"_grain"."dob"', date_format, "x", "dob", "visits"
    )
    assert f'{bare} AS "x"' == aliased


# ---------------------------------------------------------------------------
# Mismatch error names table, column, and value — all three denotations
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("date_format", ["%H:%M:%S", "%Y-%m-%d %H:%M:%S"])
def test_render_date_parse_expr_mismatch_names_table_column_value_time_family(
    date_format: str,
) -> None:
    """The loud mismatch error names table, column, and offending value for
    the TIME and TIMESTAMP denotations too (DATE is covered by the existing
    `test_render_date_parse_expr_mismatch_names_table_column_value`)."""
    conn = duckdb.connect(":memory:")
    conn.execute('CREATE TABLE "_grain" ("dob" VARCHAR)')
    conn.execute('INSERT INTO "_grain" VALUES (?)', ["not-a-value"])
    expr = render_date_parse_expr(
        '"_grain"."dob"', date_format, "parsed", "dob", "visits"
    )
    try:
        with pytest.raises(duckdb.Error) as excinfo:
            conn.execute(f'SELECT {expr} FROM "_grain"').fetchall()
    finally:
        conn.close()
    message = str(excinfo.value)
    assert "visits" in message
    assert "dob" in message
    assert "not-a-value" in message
    assert date_format in message


# ---------------------------------------------------------------------------
# Value preservation: round-trip to the source string, zero-fill included
# ---------------------------------------------------------------------------


def test_render_date_parse_expr_zero_fills_absent_lower_order_fields() -> None:
    """A datetime format missing seconds zero-fills seconds; the parsed
    value round-trips to the source string under the declared format."""
    value, _ = _execute_date_parse("2026-08-17 14:30", "%Y-%m-%d %H:%M")
    assert value == datetime(2026, 8, 17, 14, 30, 0)
    assert value.strftime("%Y-%m-%d %H:%M") == "2026-08-17 14:30"


@pytest.mark.parametrize(
    "value_str,date_format",
    [
        ("2024-01-15", "%Y-%m-%d"),
        ("14:30:05", "%H:%M:%S"),
        ("2026-08-17 14:30:05", "%Y-%m-%d %H:%M:%S"),
        ("02:30 PM", "%I:%M %p"),
    ],
)
def test_render_date_parse_expr_round_trips_to_source_string(
    value_str: str, date_format: str
) -> None:
    """The parsed value round-trips to its source string under the declared
    format, across all three denotations."""
    value, _ = _execute_date_parse(value_str, date_format)
    assert value.strftime(date_format) == value_str


def test_render_date_parse_expr_fraction_f_parses_at_microseconds() -> None:
    """`%f` parses fractional seconds at microsecond precision."""
    value, _ = _execute_date_parse("14:30:05.123456", "%H:%M:%S.%f")
    assert value == time(14, 30, 5, 123456)


def test_render_date_parse_expr_fraction_g_widens_milliseconds_to_microseconds() -> (
    None
):
    """`%g` milliseconds widen exactly to microseconds (spliced into
    STRPTIME as `%f`, which zero-pads a shorter fraction on the right)."""
    value, _ = _execute_date_parse("14:30:05.123", "%H:%M:%S.%g")
    assert value == time(14, 30, 5, 123000)


# ---------------------------------------------------------------------------
# render_decimal_expr — the one DOUBLE->DECIMAL(p,s) rendering authority
# ---------------------------------------------------------------------------


def _execute_decimal(
    value: float | None,
    precision: int,
    scale: int,
    *,
    table_label: str = "visits",
    column_label: str = "amount",
    from_table: str = "visits",
) -> tuple[object, str]:
    """Execute render_decimal_expr's SQL fragment against a one-row DOUBLE
    table, returning the rendered value and the fragment's DuckDB type name.
    """
    conn = duckdb.connect(":memory:")
    conn.execute(f'CREATE TABLE "{from_table}" ("{column_label}" DOUBLE)')
    conn.execute(f'INSERT INTO "{from_table}" VALUES (?)', [value])
    expr = render_decimal_expr(
        f'"{from_table}"."{column_label}"', precision, scale, column_label, table_label
    )
    try:
        row = conn.execute(
            f'SELECT {expr}, typeof({expr}) FROM "{from_table}"'
        ).fetchone()
    finally:
        conn.close()
    assert row is not None
    return row[0], row[1]


def _raises_decimal_error(
    value: float,
    precision: int,
    scale: int,
    *,
    table_label: str = "visits",
    column_label: str = "amount",
) -> str:
    """Execute render_decimal_expr expecting a DuckDB error; return its
    message text."""
    conn = duckdb.connect(":memory:")
    conn.execute(f'CREATE TABLE "visits" ("{column_label}" DOUBLE)')
    conn.execute('INSERT INTO "visits" VALUES (?)', [value])
    expr = render_decimal_expr(
        f'"visits"."{column_label}"', precision, scale, column_label, table_label
    )
    try:
        with pytest.raises(duckdb.Error) as excinfo:
            conn.execute(f'SELECT {expr} FROM "visits"').fetchall()
    finally:
        conn.close()
    return str(excinfo.value)


def test_render_decimal_expr_rounds_to_exact_scale() -> None:
    """A value with more fraction digits than the declared scale rounds to
    exactly `s` fraction digits."""
    value, sql_type = _execute_decimal(1.23456, 6, 2)
    assert value == Decimal("1.23")
    assert sql_type == "DECIMAL(6,2)"


@pytest.mark.parametrize(
    "value,expected",
    [(2.5, Decimal("3")), (-2.5, Decimal("-3"))],
)
def test_render_decimal_expr_exact_binary_half_rounds_away_from_zero(
    value: float, expected: Decimal
) -> None:
    """An exact binary half (2.5 is exact in DOUBLE) rounds away from zero
    under DECIMAL(2,0), positive and negative."""
    rendered, _ = _execute_decimal(value, 2, 0)
    assert rendered == expected


def test_render_decimal_expr_null_yields_typed_null() -> None:
    """A NULL source value yields NULL of the declared DECIMAL(p,s) type,
    not a guard failure."""
    value, sql_type = _execute_decimal(None, 6, 2)
    assert value is None
    assert sql_type == "DECIMAL(6,2)"


def test_render_decimal_expr_integer_digit_overflow_raises_named_error() -> None:
    """A value overflowing the declared precision raises in SQL, naming
    table, column, and the offending value."""
    message = _raises_decimal_error(
        12345.6, 4, 0, table_label="visits", column_label="amount"
    )
    assert "visits" in message
    assert "amount" in message
    assert "12345.6" in message


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_render_decimal_expr_nan_and_infinity_raise(value: float) -> None:
    """NaN and +/-Infinity are not representable as DECIMAL and raise the
    same enriched conversion error."""
    message = _raises_decimal_error(value, 4, 0)
    assert "visits" in message
    assert "amount" in message


def test_render_decimal_expr_scale_zero_renders_bare_integer() -> None:
    """`s = 0` renders a DECIMAL with no fractional part."""
    value, _ = _execute_decimal(17.4, 4, 0)
    assert value == Decimal("17")


def test_render_decimal_expr_negative_value_rounds_correctly() -> None:
    """A negative value rounds to the declared scale, sign preserved."""
    value, _ = _execute_decimal(-17.4, 4, 0)
    assert value == Decimal("-17")


# ---------------------------------------------------------------------------
# forge_json_precision — the JSON-leaf rendering scalar (pure function)
# ---------------------------------------------------------------------------


def test_forge_json_precision_declared_leaf_replaced_byte_identical_around_it() -> None:
    """A declared present numeric leaf is replaced in place; whitespace, key
    order, and undeclared values are byte-identical around it."""
    payload = '{ "b": 2, "amount": 1.005 , "a": [1,2,3] }'
    rendered = forge_json_precision(payload, '{"amount": 2}', "amount", "t")
    assert rendered == '{ "b": 2, "amount": 1.01 , "a": [1,2,3] }'


def test_forge_json_precision_absent_key_leaves_payload_unchanged() -> None:
    """A declared leaf key absent from the payload leaves it unchanged."""
    payload = '{"other": 1.5}'
    rendered = forge_json_precision(payload, '{"amount": 2}', "amount", "t")
    assert rendered == payload


def test_forge_json_precision_null_leaf_left_verbatim() -> None:
    """A declared leaf present as JSON `null` is left verbatim (missingness,
    not a contradiction)."""
    payload = '{"amount": null}'
    rendered = forge_json_precision(payload, '{"amount": 2}', "amount", "t")
    assert rendered == payload


def test_forge_json_precision_non_numeric_leaf_raises_named_error() -> None:
    """A declared leaf whose value is not numeric (and not null) raises
    ValueError naming table, column, and key."""
    with pytest.raises(ValueError) as excinfo:
        forge_json_precision('{"amount": "abc"}', '{"amount": 2}', "amount", "orders")
    message = str(excinfo.value)
    assert "orders" in message
    assert "amount" in message


def test_forge_json_precision_duplicate_top_level_key_raises() -> None:
    """A duplicate top-level key among the declared leaves raises."""
    with pytest.raises(ValueError, match="duplicate top-level key"):
        forge_json_precision(
            '{"amount": 1.5, "amount": 2.5}', '{"amount": 2}', "amount", "orders"
        )


@pytest.mark.parametrize(
    "payload",
    ["[1, 2, 3]", "{not valid json", "null", '"just a string"'],
)
def test_forge_json_precision_non_object_or_unparseable_payload_raises(
    payload: str,
) -> None:
    """A payload that is not a JSON object — a non-object top-level value,
    or plain-unparseable text — raises."""
    with pytest.raises(ValueError):
        forge_json_precision(payload, '{"amount": 2}', "amount", "orders")


def test_forge_json_precision_none_payload_returns_none() -> None:
    """A None payload (SQL NULL) returns None regardless of leaves."""
    assert forge_json_precision(None, '{"amount": 2}', "amount", "orders") is None


def test_forge_json_precision_exponent_token_rounds_to_plain_form() -> None:
    """An exponent-form number token rounds to plain decimal notation."""
    rendered = forge_json_precision('{"amount": 6.5e1}', '{"amount": 1}', "amount", "t")
    assert rendered == '{"amount": 65.0}'


def test_forge_json_precision_negative_rounds_to_zero_without_sign() -> None:
    """A negative value that rounds to zero renders unsigned (no negative
    zero)."""
    rendered = forge_json_precision(
        '{"amount": -0.001}', '{"amount": 2}', "amount", "t"
    )
    assert rendered == '{"amount": 0.00}'


def test_forge_json_precision_zero_digits_renders_bare_integer() -> None:
    """`digits == 0` renders the bare integer, no decimal point."""
    rendered = forge_json_precision('{"amount": 3.7}', '{"amount": 0}', "amount", "t")
    assert rendered == '{"amount": 4}'


def test_forge_json_precision_same_named_nested_key_not_touched() -> None:
    """A same-named key nested deeper (not top-level) is not touched — only
    the top-level declared leaf is replaced."""
    payload = '{"amount": 1.005, "meta": {"amount": 9.999}}'
    rendered = forge_json_precision(payload, '{"amount": 2}', "amount", "t")
    assert rendered == '{"amount": 1.01, "meta": {"amount": 9.999}}'


def test_forge_json_precision_exact_decimal_half_never_float64_reparse() -> None:
    """`0.005` rounded to 2 digits is `0.01` — exact decimal arithmetic on
    the token text, never a float64 re-parse (which would round 0.005 down,
    since 0.005 is not exactly representable in binary)."""
    rendered = forge_json_precision('{"amount": 0.005}', '{"amount": 2}', "amount", "t")
    assert rendered == '{"amount": 0.01}'


# ---------------------------------------------------------------------------
# render_json_precision_expr — the SQL-level authority calling the scalar
# ---------------------------------------------------------------------------


def _execute_json_precision(
    payload: str | None,
    leaves: dict[str, int],
    *,
    column_label: str = "amount",
    table_label: str = "t",
    from_table: str = "t",
) -> object:
    """Execute render_json_precision_expr's SQL fragment against a one-row
    VARCHAR table on a connection with the scalar registered."""
    conn = duckdb.connect(":memory:")
    register_render_functions(conn)
    conn.execute(f'CREATE TABLE "{from_table}" ("{column_label}" VARCHAR)')
    conn.execute(f'INSERT INTO "{from_table}" VALUES (?)', [payload])
    expr = render_json_precision_expr(
        f'"{from_table}"."{column_label}"', leaves, column_label, table_label
    )
    try:
        row = conn.execute(f'SELECT {expr} FROM "{from_table}"').fetchone()
    finally:
        conn.close()
    assert row is not None
    return row[0]


def test_render_json_precision_expr_round_trips_through_duckdb() -> None:
    """The compiled expression round-trips a declared leaf through DuckDB
    with the registered scalar."""
    rendered = _execute_json_precision('{"amount": 1.005}', {"amount": 2})
    assert rendered == '{"amount": 1.01}'


def test_render_json_precision_expr_quote_bearing_labels_splice_safely() -> None:
    """A table_label / column_label containing a single quote splices safely
    (no SQL breakout) and the expression still executes correctly."""
    rendered = _execute_json_precision(
        '{"amount": 1.005}',
        {"amount": 2},
        column_label="amount",
        table_label="vi'sits",
    )
    assert rendered == '{"amount": 1.01}'


def test_render_json_precision_expr_quote_bearing_label_survives_into_error() -> None:
    """A quote-bearing table_label survives unescaped into the raised
    error's message."""
    conn = duckdb.connect(":memory:")
    register_render_functions(conn)
    conn.execute('CREATE TABLE "t" ("amount" VARCHAR)')
    conn.execute('INSERT INTO "t" VALUES (?)', ['{"amount": "abc"}'])
    expr = render_json_precision_expr(
        '"t"."amount"', {"amount": 2}, "amount", "vi'sits"
    )
    try:
        with pytest.raises(duckdb.Error) as excinfo:
            conn.execute(f'SELECT {expr} FROM "t"').fetchall()
    finally:
        conn.close()
    assert "vi'sits" in str(excinfo.value)


# ---------------------------------------------------------------------------
# register_render_functions — connection-scoped scalar registration
# ---------------------------------------------------------------------------


def test_register_render_functions_makes_scalar_callable() -> None:
    """After registration, the connection can evaluate a
    `forge_json_precision` call directly."""
    conn = duckdb.connect(":memory:")
    register_render_functions(conn)
    try:
        row = conn.execute(
            "SELECT forge_json_precision('{\"amount\": 1.005}',"
            " '{\"amount\": 2}', 'amount', 't')"
        ).fetchone()
    finally:
        conn.close()
    assert row is not None
    assert row[0] == '{"amount": 1.01}'


def test_register_render_functions_twice_on_one_database(tmp_path: Path) -> None:
    """A second connection to a database whose catalog already holds the
    function registers without error and evaluates it alike (DuckDB shares
    one function catalog across a database's connections)."""
    database = str(tmp_path / "shared.duckdb")
    duckdb.connect(database).close()
    first = duckdb.connect(database, read_only=True)
    second = duckdb.connect(database, read_only=True)
    sql = (
        "SELECT forge_json_precision('{\"amount\": 1.005}',"
        " '{\"amount\": 2}', 'amount', 't')"
    )
    try:
        register_render_functions(first)
        register_render_functions(second)
        rows = (first.execute(sql).fetchall(), second.execute(sql).fetchall())
    finally:
        second.close()
        first.close()
    assert rows == ([('{"amount": 1.01}',)], [('{"amount": 1.01}',)])


# ---------------------------------------------------------------------------
# is_integer_type / is_signed_integer_type
# ---------------------------------------------------------------------------

_SIGNED_FAMILIES = ("TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT")
_UNSIGNED_FAMILIES = ("UTINYINT", "USMALLINT", "UINTEGER", "UBIGINT", "UHUGEINT")
_NON_INTEGER_TYPES = ("VARCHAR", "DOUBLE", "UUID")


@pytest.mark.parametrize(
    ("sql_type", "integer", "signed"),
    [
        *((family, True, True) for family in _SIGNED_FAMILIES),
        *((family, True, False) for family in _UNSIGNED_FAMILIES),
        *((other, False, False) for other in _NON_INTEGER_TYPES),
    ],
)
def test_integer_type_predicates(sql_type: str, integer: bool, signed: bool) -> None:
    """Every integer family is an integer type; only the five signed families
    are signed (an unsigned type cannot hold a dangle's negative mint);
    VARCHAR, DOUBLE and UUID are neither."""
    assert is_integer_type(sql_type) is integer
    assert is_signed_integer_type(sql_type) is signed


# ---------------------------------------------------------------------------
# is_varchar_type
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sql_type", "expected"),
    [
        ("VARCHAR", True),
        ("varchar", True),
        ("VARCHAR(10)", True),
        ("VARCHAR2", False),
        ("UUID", False),
        ("BIGINT", False),
    ],
)
def test_is_varchar_type(sql_type: str, expected: bool) -> None:
    """VARCHAR bare, in any case, or length-parameterized is VARCHAR; a name
    merely starting with VARCHAR ('VARCHAR2'), UUID and BIGINT are not."""
    assert is_varchar_type(sql_type) is expected


# ---------------------------------------------------------------------------
# holds_zoned_instant
# ---------------------------------------------------------------------------

_ZONED_TYPES = {
    "TIMESTAMP WITH TIME ZONE": "2024-07-05 12:00:00+00",
    "TIMESTAMPTZ": "2024-07-05 12:00:00+00",
    "timestamptz": "2024-07-05 12:00:00+00",
    "timestamp with time zone": "2024-07-05 12:00:00+00",
    "TIMESTAMP WITH TIME ZONE[]": "[2024-07-05 12:00:00+00]",
    "TIMESTAMPTZ ARRAY": "[2024-07-05 12:00:00+00]",
    "STRUCT(a BIGINT, b TIMESTAMPTZ)": "{'a': 1, 'b': 2024-07-05 12:00:00+00}",
    "STRUCT(timestamptz TIMESTAMPTZ)": "{'timestamptz': 2024-07-05 12:00:00+00}",
    "MAP(TIMESTAMP WITH TIME ZONE, VARCHAR)": "{2024-07-05 12:00:00+00=x}",
    "MAP(VARCHAR, TIMESTAMPTZ)": "{x=2024-07-05 12:00:00+00}",
}
"""Each type that holds a zoned instant, with a text of it."""

_UNZONED_TYPES = {
    "TIMETZ": "12:00:00+00",
    "TIME WITH TIME ZONE": "12:00:00+00",
    "TIMESTAMP": "2024-07-05 12:00:00",
    "TIMESTAMP[]": "[2024-07-05 12:00:00]",
    "VARCHAR": "2024-07-05 12:00:00+00",
    'STRUCT("TIMESTAMP WITH TIME ZONE" BIGINT)': "{'TIMESTAMP WITH TIME ZONE': 1}",
    'STRUCT("timestamptz" BIGINT)': "{'timestamptz': 1}",
    "STRUCT(timestamptz BIGINT)": "{'timestamptz': 1}",
    "ENUM('TIMESTAMPTZ', 'it''s TIMESTAMPTZ')": "TIMESTAMPTZ",
}
"""Each type that holds none, one whose field or member is named as one
included, with a text of it."""


@pytest.mark.parametrize(
    ("sql_type", "text", "zoned"),
    [
        *((sql_type, text, True) for sql_type, text in _ZONED_TYPES.items()),
        *((sql_type, text, False) for sql_type, text in _UNZONED_TYPES.items()),
    ],
)
def test_holds_zoned_instant(sql_type: str, text: str, zoned: bool) -> None:
    """A type holds a zoned instant exactly when DuckDB prints its value
    differently under two session zones."""
    cast = cast_to_declared_type("?", sql_type, try_cast=False)
    printed = set()
    with duckdb.connect() as conn:
        for zone in ("UTC", "America/New_York"):
            conn.execute(f"SET TimeZone = '{zone}'")
            printed.add(
                conn.execute(f"SELECT CAST({cast} AS VARCHAR)", [text]).fetchone()
            )

    assert holds_zoned_instant(sql_type) is zoned
    assert (len(printed) == 2) is zoned


# ---------------------------------------------------------------------------
# is_declared_type_name / cast_to_declared_type: the producer-declared types
# ---------------------------------------------------------------------------

_DECLARED_TYPES = (
    "BIGINT",
    "UBIGINT",
    "HUGEINT",
    "UUID",
    "DATE",
    "JSON",
    "BLOB",
    "BIT",
    "VARCHAR(12)",
    "DECIMAL(18,3)",
    "DECIMAL(18, 3)",
    "TIMESTAMP WITH TIME ZONE",
    "TIME WITH TIME ZONE",
    "INTEGER[]",
    "INTEGER[3]",
    "ENUM('a', 'it''s')",
    "ENUM(')', '--', ';', '/*')",
    'STRUCT(a INTEGER, "b c" VARCHAR[])',
    'STRUCT("say ""hi"")" UUID, b VARCHAR)[]',
    "MAP(VARCHAR, HUGEINT)",
    "UNION(n INTEGER, s VARCHAR)",
)

#: Balanced to a checker that reads `E'` as a word and a plain string; DuckDB
#: ends the escape string later and reads two output columns.
_ESCAPE_STRING_INJECTION = r"ENUM(E'\' , ')) AS x , 42 AS leaked --')"


@pytest.mark.parametrize("sql_type", _DECLARED_TYPES)
def test_declared_type_name_admits_a_type_and_duckdbs_print_of_it(
    sql_type: str,
) -> None:
    """Each type is admitted as written and as DuckDB's DESCRIBE prints it, and
    the printed name casts back to the same type."""
    assert is_declared_type_name(sql_type) is True
    with duckdb.connect(":memory:") as conn:

        def described(declared: str) -> str:
            cell = cast_to_declared_type("NULL", declared, try_cast=False)
            row = conn.execute(f"DESCRIBE SELECT {cell} AS y").fetchone()
            assert row is not None
            return str(row[1])

        printed = described(sql_type)
        assert is_declared_type_name(printed) is True
        assert described(printed) == printed


@pytest.mark.parametrize(
    "sql_type",
    [
        pytest.param("BIGINT) FROM x --", id="closes-the-cast"),
        pytest.param("BIGINT; SELECT 1", id="second-statement"),
        pytest.param("BIGINT /* */", id="block-comment"),
        pytest.param("BIGINT -- c", id="line-comment"),
        pytest.param("BIGINT, 42", id="top-level-comma"),
        pytest.param("STRUCT(a INTEGER), b", id="comma-after-brackets"),
        pytest.param("DECIMAL(18", id="unclosed"),
        pytest.param("DECIMAL 18)", id="unopened"),
        pytest.param("STRUCT(a INTEGER[)]", id="crossed-brackets"),
        pytest.param("ENUM('a)", id="unclosed-string"),
        pytest.param('STRUCT("a INTEGER)', id="unclosed-name"),
        pytest.param("", id="empty"),
        pytest.param(" BIGINT", id="leading-space"),
        pytest.param("(BIGINT)", id="leading-bracket"),
        pytest.param("'BIGINT'", id="leading-string"),
        pytest.param("BIGINT\n", id="newline"),
        pytest.param("ENUM($$a$$)", id="dollar-quoted"),
        pytest.param("ENUM(X'41')", id="prefixed-string"),
        pytest.param(_ESCAPE_STRING_INJECTION, id="escape-string"),
    ],
)
def test_non_type_name_is_refused_by_name(sql_type: str) -> None:
    """A string outside the grammar is no type name, and the cast raises
    SidecarStructureError naming it under CAST and TRY_CAST alike."""
    assert is_declared_type_name(sql_type) is False
    for try_cast in (False, True):
        with pytest.raises(SidecarStructureError) as excinfo:
            cast_to_declared_type("?", sql_type, try_cast=try_cast)
        assert repr(sql_type) in str(excinfo.value)


def test_escape_string_injection_runs_when_spliced_unchecked() -> None:
    """The refused escape-string name is a live injection: spliced without the
    check, DuckDB runs it as a second output column."""
    with duckdb.connect(":memory:") as conn:
        result = conn.execute(f"SELECT CAST(NULL AS {_ESCAPE_STRING_INJECTION}) AS y")
        assert [column[0] for column in result.description] == ["x", "leaked"]


@pytest.mark.parametrize(
    ("try_cast", "expected"),
    [(False, "CAST(? AS UUID)"), (True, "TRY_CAST(? AS UUID)")],
)
def test_cast_to_declared_type_renders_cast_or_try_cast(
    try_cast: bool, expected: str
) -> None:
    """A declared type renders `CAST(expr AS type)`, or `TRY_CAST` when asked."""
    assert cast_to_declared_type("?", "UUID", try_cast=try_cast) == expected


def _assert_never_evaluated(conn: duckdb.DuckDBPyConnection) -> None:
    """The sequence `s` was never advanced on `conn`."""
    with pytest.raises(duckdb.Error, match="not yet defined"):
        conn.execute("SELECT currval('s')")


@pytest.mark.parametrize(
    "sql_type",
    [
        "DECIMAL(nextval('s'))",
        "DECIMAL(nextval('s'), 2)",
        "DECIMAL((SELECT 5), 2)",
        "VARCHAR(nextval('s'))",
        "INTEGER[nextval('s')]",
        "INTEGER[(SELECT 3)]",
        "ENUM((SELECT 'a'))",
        "ENUM(SELECT 'a')",
        "STRUCT(a DECIMAL(nextval('s')))",
    ],
)
def test_duckdb_refuses_an_expression_inside_an_admitted_name(sql_type: str) -> None:
    """A call or a subquery passes the structural check, and DuckDB refuses it
    inside a type without evaluating it."""
    assert is_declared_type_name(sql_type) is True
    with duckdb.connect(":memory:") as conn:
        conn.execute("CREATE SEQUENCE s")
        with pytest.raises(duckdb.Error):
            conn.execute(
                f"SELECT {cast_to_declared_type('NULL', sql_type, try_cast=True)}"
            )
        _assert_never_evaluated(conn)


_FUZZ_WORDS = (
    "INTEGER VARCHAR STRUCT ENUM MAP UNION DECIMAL SELECT AS FROM a x NULL CAST"
    " TIMESTAMP WITH TIME ZONE INTERVAL ARRAY COLLATE E U X nextval DEFAULT VALUES"
).split()
_FUZZ_QUOTED = (
    "''",
    "'a'",
    "'\\'",
    "' , '",
    "')) AS x --'",
    "'--'",
    "'/*'",
    "') , 42 AS leaked --'",
    "'s'",
    '"a"',
    '"\\"',
    '")"',
    '"a""b"',
)
_FUZZ_WRAPPERS = ("ENUM({})", "STRUCT(a {})", "DECIMAL({})")


def _fuzz_body(rnd: random.Random, depth: int) -> str:
    """Random type-name tokens, nesting at most three brackets deep."""
    parts: list[str] = []
    for _ in range(rnd.randint(1, 4)):
        kind = rnd.random()
        if kind < 0.45:
            parts.append(rnd.choice(_FUZZ_WORDS))
        elif kind < 0.55:
            parts.append(str(rnd.randint(0, 40)))
        elif kind < 0.8:
            parts.append(rnd.choice(_FUZZ_QUOTED))
        elif depth < 3:
            opening, closing = rnd.choice(["()", "[]"])
            parts.append(opening + _fuzz_body(rnd, depth + 1) + closing)
        if rnd.random() < 0.4:
            parts.append(",")
        if rnd.random() < 0.6:
            parts.append(" ")
    return "".join(parts)


def test_no_admitted_name_changes_the_statement_it_is_spliced_into() -> None:
    """Over a seeded sample of token soup, DuckDB either refuses an admitted
    name or reads it as one type: the statement keeps its one column and one
    row, and nothing is evaluated."""
    rnd = random.Random(1)
    admitted = read_as_type = 0
    with duckdb.connect(":memory:") as conn:
        conn.execute("CREATE SEQUENCE s")
        for _ in range(4000):
            sql_type = rnd.choice(_FUZZ_WRAPPERS).format(_fuzz_body(rnd, 1))
            if not is_declared_type_name(sql_type):
                continue
            admitted += 1
            cell = cast_to_declared_type("NULL", sql_type, try_cast=False)
            try:
                result = conn.execute(f"SELECT {cell} AS y")
            except duckdb.Error:
                continue
            read_as_type += 1
            assert [column[0] for column in result.description] == ["y"], sql_type
            assert result.fetchall() == [(None,)], sql_type
        _assert_never_evaluated(conn)
    assert admitted > read_as_type > 0
