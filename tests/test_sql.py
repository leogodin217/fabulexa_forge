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
Also covers `render_decimal_expr`, `render_duration_expr`, `render_bool_parse_expr` and the
JSON cell functions
(`published_json_text` / `kept_json_text`, the two expressions that call them
and `register_render_functions`).
Also covers `is_varchar_type`, the one VARCHAR predicate, `holds_zoned_instant`, the
one test of a type printed in the session's zone, and the producer-declared
type surface: `is_declared_type_name` and the one cast, `cast_to_declared_type`.
Also covers `render_wire_instant_expr`, an instant's text on the stream wire,
against Python's `isoformat`, and `instant_family`, which types it takes.
Also covers `first_alike`, against the names DuckDB itself takes for one.
"""

from __future__ import annotations

import ast
import contextlib
import functools
import inspect
import random
import re
import subprocess
import sys
from collections import Counter
from datetime import date, datetime, time, timezone
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from unittest.mock import Mock
from zoneinfo import ZoneInfo

import duckdb
import pytest
from pydantic import TypeAdapter

import fabulexa_forge
from fabulexa_forge import _sql
from fabulexa_forge._sql import (
    DurationUnit,
    bool_text_unmatched_sql,
    case_note,
    cast_predicate_element,
    cast_to_declared_type,
    date_key_expr,
    date_parse_denoted_type,
    date_parse_expr,
    duration_inexact_sql,
    first_alike,
    holds_zoned_instant,
    instant_family,
    is_declared_type_name,
    is_integer_type,
    is_signed_integer_type,
    is_varchar_type,
    kept_json_text,
    kept_json_text_expr,
    published_json_text,
    quote_identifier,
    register_render_functions,
    render_bool_parse_expr,
    render_date_parse_expr,
    render_decimal_expr,
    render_duration_expr,
    render_json_keys_expr,
    render_predicate_condition,
    render_wire_instant_expr,
)
from fabulexa_forge.config.models import BoolTexts, PredicateValue
from fabulexa_forge.reader.errors import SidecarStructureError

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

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
# render_duration_expr: the one duration rendering authority
# ---------------------------------------------------------------------------


def _duration(
    ns: str, unit: DurationUnit, on_inexact: Literal["error", "null"]
) -> tuple[object, ...]:
    """The rendered value of one SQL literal of nanoseconds, and its type."""
    expr = render_duration_expr('"ns"', unit, on_inexact, "orders", "terms")
    with duckdb.connect() as conn:
        row = conn.execute(
            f'SELECT {expr}, typeof({expr}) FROM (SELECT {ns} AS "ns")'
        ).fetchone()
    assert row is not None
    return row


@pytest.mark.parametrize(
    ("ns", "unit", "whole"),
    [
        ("864000000000000", "days", 10),
        ("90000000000000", "hours", 25),
        ("5400000000000", "minutes", 90),
        ("0", "days", 0),
        ("-864000000000000", "days", -10),
        ("CAST(120000000000 AS UBIGINT)", "minutes", 2),
        ("CAST(172800000000000 AS HUGEINT)", "days", 2),
        ("9223372020000000000", "minutes", 153722867),
        ("CAST(NULL AS BIGINT)", "days", None),
    ],
)
@pytest.mark.parametrize("on_inexact", ["error", "null"])
def test_render_duration_expr_gives_whole_units(
    ns: str, unit: DurationUnit, whole: int | None, on_inexact: Literal["error", "null"]
) -> None:
    """A whole length, negative and near BIGINT's end included, is its exact
    count of units as BIGINT on either rule; NULL stays NULL."""
    assert _duration(ns, unit, on_inexact) == (whole, "BIGINT")


@pytest.mark.parametrize(
    ("ns", "unit"),
    [("90000000000000", "days"), ("-90000000000000", "days"), ("1", "minutes")],
)
def test_render_duration_expr_inexact_length(ns: str, unit: DurationUnit) -> None:
    """A length that is not whole is NULL, or an error naming the table, the
    column, the value and the unit."""
    assert _duration(ns, unit, "null") == (None, "BIGINT")
    message = (
        f"column 'terms' on 'orders': value {ns} ns is not a whole number of {unit}"
    )
    with pytest.raises(duckdb.InvalidInputException, match=re.escape(message)):
        _duration(ns, unit, "error")


def test_duration_inexact_sql_is_never_null() -> None:
    """Only a length that is not whole meets the predicate; NULL does not."""
    predicate = duration_inexact_sql('"ns"', "days")
    with duckdb.connect() as conn:
        rows = conn.execute(
            f"SELECT {predicate} FROM (VALUES (1, 864000000000000), (2, 90000000000000),"
            f' (3, NULL)) AS "t"("id", "ns") ORDER BY "id"'
        ).fetchall()
    assert rows == [(False,), (True,), (False,)]


# ---------------------------------------------------------------------------
# render_bool_parse_expr: the one bool_parse rendering authority
# ---------------------------------------------------------------------------


def _flag(
    text: str, texts: BoolTexts, on_unmatched: Literal["error", "null"]
) -> tuple[object, ...]:
    """The rendered value of one SQL expression of a text, its type, and whether
    the predicate holds it unmatched."""
    expr = render_bool_parse_expr('"text"', texts, on_unmatched, "orders", "it's")
    predicate = bool_text_unmatched_sql('"text"', texts)
    with duckdb.connect() as conn:
        row = conn.execute(
            f'SELECT {expr}, typeof({expr}), {predicate} FROM (SELECT {text} AS "text")'
        ).fetchone()
    assert row is not None
    return row


@pytest.mark.parametrize(
    ("text", "truth"),
    [("'yes'", True), ("'n''o'", False), ("CAST(NULL AS VARCHAR)", None)],
)
@pytest.mark.parametrize("on_unmatched", ["error", "null"])
def test_render_bool_parse_expr_reads_the_two_texts(
    text: str, truth: bool | None, on_unmatched: Literal["error", "null"]
) -> None:
    """Each text is its truth value as BOOLEAN on either rule, one holding a quote
    too; NULL stays NULL and is not unmatched."""
    texts = BoolTexts(true="yes", false="n'o")
    assert _flag(text, texts, on_unmatched) == (truth, "BOOLEAN", False)


@pytest.mark.parametrize("text", ["maybe", "YES", " yes", "yes ", "", "true"])
def test_render_bool_parse_expr_other_text(text: str) -> None:
    """Matching is exact: any other text is NULL, or an error naming the table, the
    column, the value and the two texts."""
    texts = BoolTexts(true="yes", false="n'o")
    assert _flag(f"'{text}'", texts, "null") == (None, "BOOLEAN", True)
    message = f"column 'it's' on 'orders': value '{text}' is neither 'yes' nor 'n'o'"
    with pytest.raises(duckdb.InvalidInputException, match=re.escape(message)):
        _flag(f"'{text}'", texts, "error")


# ---------------------------------------------------------------------------
# published_json_text / kept_json_text — what a JSON cell shows (pure functions)
# ---------------------------------------------------------------------------

_ROUND_ALONE = [
    pytest.param(
        '{ "b": 2, "amount": 1.005 , "a": [1,2,3] }',
        2,
        '{ "b": 2, "amount": 1.01 , "a": [1,2,3] }',
        id="bytes-around-it-kept",
    ),
    pytest.param('{"other": 1.5}', 2, '{"other": 1.5}', id="absent-key"),
    pytest.param('{"amount": null}', 2, '{"amount": null}', id="null-value"),
    pytest.param('{"amount": 6.5e1}', 1, '{"amount": 65.0}', id="exponent"),
    pytest.param('{"amount": -0.001}', 2, '{"amount": 0.00}', id="no-negative-zero"),
    pytest.param('{"amount": 3.7}', 0, '{"amount": 4}', id="zero-digits"),
    pytest.param(
        '{"amount": 1.005, "meta": {"amount": 9.999}}',
        2,
        '{"amount": 1.01, "meta": {"amount": 9.999}}',
        id="nested-namesake-untouched",
    ),
    # A float64 re-parse would round 0.005 down.
    pytest.param('{"amount": 0.005}', 2, '{"amount": 0.01}', id="exact-decimal-half"),
]


@pytest.mark.parametrize(("payload", "digits", "expected"), _ROUND_ALONE)
def test_round_alone_replaces_the_number_and_no_other_byte(
    payload: str, digits: int, expected: str
) -> None:
    """Without `keep`, a rounded number changes in place: whitespace, key
    order and every other value stay as they were."""
    shown = published_json_text(payload, None, {"amount": digits}, "amount", "t")

    assert shown == expected


_KEPT = [
    pytest.param('{"a":1,"stage":"x","b":2}', '{"a":1,"b":2}', id="one-left-out"),
    pytest.param('{"b":2,"a":1}', '{"b":2,"a":1}', id="source-order"),
    pytest.param(
        ' \n{ "a" : 1 ,\t"stage" : "x" , "b" : [1, 2] }\r ',
        '{"a":1,"b":[1, 2]}',
        id="whitespace-around-members-dropped",
    ),
    pytest.param('{ "a" : 1 }', '{"a":1}', id="whitespace-with-none-left-out"),
    pytest.param(
        r'{"a":1,"stage":"x"}',
        r'{"a":1}',
        id="escaped-name-matched-decoded-printed-as-written",
    ),
    pytest.param('{"a":1,"stage":0,"a":2}', '{"a":1,"a":2}', id="kept-key-twice"),
    pytest.param(
        '{"stage":"x","a":1,"stage":{"a":9}}', '{"a":1}', id="left-out-key-twice"
    ),
    pytest.param(
        '{"a":{"stage": [1, {"b":2}]},"b":[ {"a":3} ]}',
        '{"a":{"stage": [1, {"b":2}]},"b":[ {"a":3} ]}',
        id="nested-values-whole",
    ),
    pytest.param('{"stage":{"a":1}}', "{}", id="kept-name-nested-in-a-left-out-value"),
    pytest.param(
        r'{"stage":"},\"a\":1","a":"{x, \"b\":2}"}',
        r'{"a":"{x, \"b\":2}"}',
        id="punctuation-inside-strings",
    ),
    pytest.param('{"a":null,"stage":null}', '{"a":null}', id="kept-null"),
    pytest.param('{"a":1.50e1}', '{"a":1.50e1}', id="number-as-written"),
    pytest.param('{"A":1,"b ":2}', "{}", id="names-exact-and-case-sensitive"),
    pytest.param('{"stage":"x"}', "{}", id="no-kept-key"),
    pytest.param("{}", "{}", id="empty-object"),
    pytest.param(" { } ", "{}", id="empty-object-with-whitespace"),
]
"""A payload and what `keep: [b, a]` shows of it."""


@pytest.mark.parametrize(("payload", "expected"), _KEPT)
def test_keep_shows_the_named_members_in_source_order(
    payload: str, expected: str
) -> None:
    """`keep` publishes exactly the named top-level members, each key and
    value its own source text, in one fixed punctuation; two payloads compare
    by the same text."""
    keep = frozenset({"b", "a"})

    assert published_json_text(payload, keep, {}, "context", "t") == expected
    assert kept_json_text(payload, keep) == expected


def test_keep_and_round_together() -> None:
    """A kept key also rounded shows its rounded text, a kept `null` stays
    `null`, and the comparison text is unrounded."""
    payload = '{"stage": 1.234, "a": 1.005, "b": 2.718, "c": null}'
    keep = frozenset({"a", "b", "c"})

    shown = published_json_text(payload, keep, {"a": 2, "c": 2}, "context", "t")

    assert shown == '{"a":1.01,"b":2.718,"c":null}'
    assert kept_json_text(payload, keep) == '{"a":1.005,"b":2.718,"c":null}'


_WITHHELD = "exfiltration"
"""The word each unshowable payload below holds."""

_FOUND_BY_THE_QUERY = [
    f'"{_WITHHELD}"',
    f'["{_WITHHELD}"]',
    f'{{"stage":"{_WITHHELD}"',
    f"stage={_WITHHELD}",
    f'{{"a":1}} {_WITHHELD}',
    f"{{'a':'{_WITHHELD}'}}",
]
"""Texts that are not JSON objects."""

_MISSED_BY_THE_QUERY = [
    f'{{"stage":"{_WITHHELD}",}}',
    f'{{"stage":"{_WITHHELD}","a":NaN}}',
    f'{{"stage":"{_WITHHELD}","a":Infinity}}',
]
"""Texts DuckDB reads as JSON objects and forge does not."""

_NOT_OBJECTS = [*_FOUND_BY_THE_QUERY, *_MISSED_BY_THE_QUERY]


@pytest.mark.parametrize("payload", _NOT_OBJECTS)
def test_text_that_is_not_an_object_is_shown_only_without_keep(payload: str) -> None:
    """The cell is refused in both forms, naming column and table; the
    message shows the text without `keep` and no part of it with `keep`."""
    with pytest.raises(duckdb.Error) as shown:
        _render_json([payload], None, {"a": 0})
    with pytest.raises(duckdb.Error) as withheld:
        _render_json([payload], ["a"], {"a": 0})

    prefix = "column 'context' on 'sessions': json_keys requires a JSON object"
    assert f"{prefix} payload (value: {payload})" in str(shown.value)
    assert f"{prefix} (the text is not shown" in str(withheld.value)
    assert _WITHHELD not in str(withheld.value)


@pytest.mark.parametrize("payload", _NOT_OBJECTS)
def test_error_under_keep_carries_no_other_exception(payload: str) -> None:
    """The decoder's error holds the whole text, so under `keep` a Python
    caller can reach it through neither link of the chain."""
    with pytest.raises(ValueError) as excinfo:
        published_json_text(payload, frozenset({"a"}), {}, "context", "sessions")

    assert excinfo.value.__cause__ is None
    assert excinfo.value.__context__ is None


@pytest.mark.parametrize("payload", ["null", "42", "true"])
def test_bare_json_value_is_refused(payload: str) -> None:
    """A JSON literal or number is valid JSON and no object: refused in both
    forms, `null` too, its text shown only without `keep`."""
    with pytest.raises(duckdb.Error) as shown:
        _render_json([payload], None, {"a": 0})
    with pytest.raises(duckdb.Error) as withheld:
        _render_json([payload], ["a"], {"a": 0})

    prefix = "column 'context' on 'sessions': json_keys requires a JSON object"
    assert f"{prefix} payload (value: {payload})" in str(shown.value)
    assert f"{prefix} (the text is not shown" in str(withheld.value)
    assert f"value: {payload}" not in str(withheld.value)


_DEEP = f'{{"a":1,"stage":{"[" * 100_000}"{_WITHHELD}"{"]" * 100_000}}}'
"""A JSON object nested past what Python's decoder reads."""


def test_object_nested_too_deeply_is_refused() -> None:
    """The refusal names column and table; under `keep` neither it nor an
    exception chained to it holds any of the payload."""
    with pytest.raises(ValueError) as shown:
        published_json_text(_DEEP, None, {"a": 0}, "context", "sessions")
    with pytest.raises(ValueError) as withheld:
        published_json_text(_DEEP, frozenset({"a"}), {}, "context", "sessions")

    prefix = (
        "column 'context' on 'sessions': json_keys cannot read a payload nested"
        " too deeply"
    )
    # Compared outside the assert: pytest would diff two texts this long.
    shown_whole = str(shown.value) == f"{prefix} (value: {_DEEP})"
    assert shown_whole
    assert str(withheld.value) == (
        f"{prefix} (the text is not shown, because `keep` leaves keys out)"
    )
    assert withheld.value.__cause__ is None
    assert withheld.value.__context__ is None


def test_object_nested_too_deeply_compares_as_itself() -> None:
    """The comparison raises nothing on such an object and returns it whole."""
    returned_whole = kept_json_text(_DEEP, frozenset({"a"})) == _DEEP
    assert returned_whole


_LONG_INTEGER = "9" * 5000
"""More digits than Python converts to an int."""


def test_object_holding_a_very_long_integer_is_read() -> None:
    """The integer is printed as written, kept or beside a rounded key, and
    hides nothing when left out."""
    payload = f'{{"a":{_LONG_INTEGER},"b":1.26}}'

    def shown(keep: frozenset[str] | None) -> str:
        return published_json_text(payload, keep, {"b": 1}, "context", "t")

    assert shown(None) == f'{{"a":{_LONG_INTEGER},"b":1.3}}'
    assert shown(frozenset({"a"})) == f'{{"a":{_LONG_INTEGER}}}'
    assert shown(frozenset({"b"})) == '{"b":1.3}'
    assert kept_json_text(payload, frozenset({"a"})) == f'{{"a":{_LONG_INTEGER}}}'


@pytest.mark.parametrize("payload", _NOT_OBJECTS)
def test_text_that_is_not_an_object_compares_as_itself(payload: str) -> None:
    """The comparison raises nothing on such a text and returns it whole."""
    assert kept_json_text(payload, frozenset({"a"})) == payload


def test_the_query_in_the_message_finds_the_refused_rows() -> None:
    """The condition the message gives, run on the column, selects every
    refused row but one DuckDB reads as JSON, and no object."""
    bare = ["42", "true", "null", ""]
    objects = ["{}", '{"stage":1}']
    with pytest.raises(ValueError) as excinfo:
        published_json_text("42", frozenset({"a"}), {}, "context", "sessions")
    given = re.search(r"with (NOT json_valid.*)\)$", str(excinfo.value))
    assert given is not None
    condition = given[1].replace("(...)", '("context")')

    with _json_cells([*_NOT_OBJECTS, *bare, *objects]) as conn:
        found = conn.execute(
            f'SELECT "context" FROM "cells" WHERE {condition}'
        ).fetchall()

    assert {text for (text,) in found} == {*_FOUND_BY_THE_QUERY, *bare}


@pytest.mark.parametrize("keep", [None, frozenset({"amount"})])
@pytest.mark.parametrize(
    ("members", "reason", "value"),
    [
        ('"amount": "abc"', "value is not numeric", '"abc"'),
        ('"amount": true', "value is not numeric", "true"),
        ('"amount": [1]', "value is not numeric", "[1]"),
        ('"amount": 1.5, "amount": 2.5', "duplicate top-level key", "2.5"),
    ],
)
def test_rounding_error_shows_its_key_and_value_only(
    members: str, reason: str, value: str, keep: frozenset[str] | None
) -> None:
    """A rounded key that is not a number or occurs twice is refused, with
    one message whether or not `keep` is set."""
    payload = f'{{"stage": "{_WITHHELD}", {members}}}'

    with pytest.raises(ValueError) as excinfo:
        published_json_text(payload, keep, {"amount": 2}, "details", "orders")

    assert str(excinfo.value) == (
        f"column 'details' on 'orders': json_keys key 'amount': {reason}"
        f" (value: {value})"
    )


@pytest.mark.parametrize(
    ("number", "digits", "text"),
    [
        ("1e27", 0, "1" + "0" * 27),
        ("-1e27", 0, "-1" + "0" * 27),
        ("9" * 16 + ".5", 12, "9" * 16 + ".5" + "0" * 11),
    ],
)
def test_rounded_result_of_28_digits_is_published(
    number: str, digits: int, text: str
) -> None:
    """28 digits, the fraction's among them, are the most a rounding shows."""
    shown = published_json_text(
        f'{{"amount":{number}}}', None, {"amount": digits}, "details", "orders"
    )
    assert shown == f'{{"amount":{text}}}'


@pytest.mark.parametrize("keep", [None, frozenset({"amount"})])
@pytest.mark.parametrize(
    ("number", "digits"),
    [
        ("1e28", 0),
        ("-1e28", 0),
        ("9" * 28 + ".5", 0),
        ("9" * 17 + ".5", 12),
        ("1e999999999999999999999", 0),
        pytest.param("9" * 5000, 0, id="longer-than-an-int-may-be"),
    ],
)
def test_rounded_result_of_29_digits_is_refused(
    number: str, digits: int, keep: frozenset[str] | None
) -> None:
    """A result of 29 digits or more is refused as the other rounding errors
    are, naming table, column, key and value and no other key's text."""
    payload = f'{{"stage":"{_WITHHELD}","amount":{number}}}'

    with pytest.raises(ValueError) as excinfo:
        published_json_text(payload, keep, {"amount": digits}, "details", "orders")

    assert str(excinfo.value) == (
        f"column 'details' on 'orders': json_keys key 'amount': rounded to {digits}"
        f" fraction digits, the value has more than 28 digits (value: {number})"
    )


# ---------------------------------------------------------------------------
# render_json_keys_expr / kept_json_text_expr — the batched SQL functions
# ---------------------------------------------------------------------------


_CONTEXT = '"context"'
"""The JSON column of the `cells` table, quoted."""


@contextlib.contextmanager
def _json_cells(
    cells: Sequence[str | None],
) -> Iterator[duckdb.DuckDBPyConnection]:
    """A connection with both functions registered and a table `cells` of one
    VARCHAR column `context`, its rows numbered by `n`."""
    with duckdb.connect(":memory:") as conn:
        register_render_functions(conn)
        conn.execute('CREATE TABLE "cells" ("n" BIGINT, "context" VARCHAR)')
        for row in enumerate(cells):
            conn.execute('INSERT INTO "cells" VALUES (?, ?)', row)
        yield conn


def _render_json(
    cells: Sequence[str | None],
    keep: Sequence[str] | None,
    digits: Mapping[str, int],
    table_label: str = "sessions",
) -> list[str | None]:
    """`cells` rendered by the compiled expression, in order."""
    expr = render_json_keys_expr(_CONTEXT, keep, digits, "context", table_label)
    with _json_cells(cells) as conn:
        rows = conn.execute(f'SELECT {expr} FROM "cells" ORDER BY "n"').fetchall()
    return [text for (text,) in rows]


def test_sql_expressions_agree_with_the_functions() -> None:
    """One batch of mixed cells, NULLs among them: each shows its own text, a
    NULL stays NULL, and the comparison gives the unrounded text."""
    payloads = ['{"a":1.26,"stage":"x"}', None, '{"stage":"y"}', '{"a":1.26}', None]

    shown = _render_json(payloads, ["a"], {"a": 1})
    with _json_cells(payloads) as conn:
        compared = conn.execute(
            f'SELECT {kept_json_text_expr(_CONTEXT, ["a"])} FROM "cells" ORDER BY "n"'
        ).fetchall()

    assert shown == ['{"a":1.3}', None, "{}", '{"a":1.3}', None]
    assert compared == [('{"a":1.26}',), (None,), ("{}",), ('{"a":1.26}',), (None,)]


def test_quotes_in_keys_and_labels_splice_safely() -> None:
    """A single quote in a key or a label cannot leave its literal, and a
    label keeps it in the error."""
    assert _render_json(['{"it\'s":1.26,"b":2}'], ["it's"], {"it's": 1}, "vi'sits") == [
        '{"it\'s":1.3}'
    ]
    with pytest.raises(duckdb.Error, match="on 'vi'sits': json_keys key 'it's'"):
        _render_json(['{"it\'s":"abc"}'], None, {"it's": 1}, "vi'sits")


_ONE_CELL = """'{"a":1,"stage":2}'"""
"""A JSON cell as a SQL literal."""


def _expressions(column: str) -> str:
    """Both functions over `column`, as a select list."""
    rendered = render_json_keys_expr(column, ["a"], {}, "context", "sessions")
    return f"{rendered}, {kept_json_text_expr(column, ['a'])}"


def test_nulls_alone_give_nulls() -> None:
    """A column that holds only NULLs, more than one batch of them, and a
    constant NULL both come out NULL."""
    with _json_cells([]) as conn:
        conn.execute('INSERT INTO "cells" SELECT range, NULL FROM range(10000)')
        column = conn.execute(
            f'SELECT {_expressions(_CONTEXT)} FROM "cells"'
        ).fetchall()
        constant = conn.execute(f"SELECT {_expressions('NULL')}").fetchall()

    assert column == [(None, None)] * 10000
    assert constant == [(None, None)]


def test_one_call_serves_many_rows_and_equal_payloads_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """100,000 rows over four payloads: each function is called at least a
    hundred times less often than there are rows, and computes each payload
    once per call."""
    calls: Counter[str] = Counter()

    def counted(name: str) -> None:
        """Count the calls of `_sql`'s function `name`."""
        function = getattr(_sql, name)

        @functools.wraps(function)
        def counting(*args: object, **kwargs: object) -> object:
            calls[name] += 1
            return function(*args, **kwargs)

        monkeypatch.setattr(_sql, name, counting)

    batched = {
        "_published_json_texts": "published_json_text",
        "_kept_json_texts": "kept_json_text",
    }
    for name in (*batched, *batched.values()):
        counted(name)

    with _json_cells([]) as conn:
        conn.execute(
            'INSERT INTO "cells" SELECT range,'
            " '{\"a\":' || range % 4 || ',\"stage\":1}' FROM range(100000)"
        )
        rows = conn.execute(
            f"SELECT {_expressions(_CONTEXT)}, count(*)"
            ' FROM "cells" GROUP BY ALL ORDER BY ALL'
        ).fetchall()

    assert rows == [(f'{{"a":{n}}}', f'{{"a":{n}}}', 25000) for n in range(4)]
    for batch, cell in batched.items():
        assert 0 < calls[batch] <= 1000
        assert 0 < calls[cell] <= 4 * calls[batch]


def test_registered_functions_carry_no_annotations() -> None:
    """DuckDB reads no annotation off a registered function. It evaluates each
    one it finds and tries it as a type name, about 17 ms apiece at every open,
    or a NameError for a name imported for type checking only."""
    conn = Mock(spec=["create_function", "type"])

    register_render_functions(conn)

    functions = [call.args[1] for call in conn.create_function.call_args_list]
    assert len(functions) == 2
    for function in functions:
        signature = inspect.signature(function)
        assert signature.return_annotation is inspect.Signature.empty
        for parameter in signature.parameters.values():
            assert parameter.annotation is inspect.Parameter.empty


def test_registration_imports_no_module_that_newer_versions_lack(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The functions register and answer where `duckdb.functional` and
    `duckdb.typing` can neither be imported nor read off `duckdb`. DuckDB 1.5 has
    neither: a use that comes back would keep every bundle from opening there."""
    for name in ("functional", "typing"):
        monkeypatch.setitem(sys.modules, f"duckdb.{name}", None)
        monkeypatch.delattr(duckdb, name, raising=False)

    with duckdb.connect(":memory:") as conn:
        register_render_functions(conn)
        rows = conn.execute(f"SELECT {_expressions(_ONE_CELL)}").fetchall()

    assert rows == [('{"a":1}', '{"a":1}')]


def test_register_render_functions_twice_on_one_connection() -> None:
    """A connection that registered the functions itself registers again without
    error and still evaluates them."""
    with duckdb.connect(":memory:") as conn:
        register_render_functions(conn)
        register_render_functions(conn)
        rows = conn.execute(f"SELECT {_expressions(_ONE_CELL)}").fetchall()
    assert rows == [('{"a":1}', '{"a":1}')]


def test_register_render_functions_twice_on_one_database(tmp_path: Path) -> None:
    """A second connection to a database whose catalog already holds the
    functions registers without error and evaluates them alike (DuckDB shares
    one function catalog across a database's connections)."""
    database = str(tmp_path / "shared.duckdb")
    duckdb.connect(database).close()
    first = duckdb.connect(database, read_only=True)
    second = duckdb.connect(database, read_only=True)
    try:
        register_render_functions(first)
        register_render_functions(second)
        rows = [
            conn.execute(f"SELECT {_expressions(_ONE_CELL)}").fetchall()
            for conn in (first, second)
        ]
    finally:
        second.close()
        first.close()
    assert rows == [[('{"a":1}', '{"a":1}')]] * 2


_CALL_AFTER_THE_REGISTERING_CONNECTION_CLOSED = """
import gc, sys
import duckdb
from fabulexa_forge._sql import register_render_functions

first, second = (duckdb.connect(sys.argv[1], read_only=True) for _ in range(2))
register_render_functions(first)
register_render_functions(second)
first.close()
del first
gc.collect()
print(second.execute(f"SELECT {sys.argv[2]}").fetchall())
"""


def test_functions_outlive_the_connection_that_registered_them(
    tmp_path: Path,
) -> None:
    """A second connection still evaluates the functions once the first is gone.
    DuckDB's catalog, shared by both, does not keep a Python function alive: one
    made per call is freed with its connection and the next call crashes the
    process, so this runs in a process of its own."""
    database = str(tmp_path / "shared.duckdb")
    duckdb.connect(database).close()
    script = [sys.executable, "-c", _CALL_AFTER_THE_REGISTERING_CONNECTION_CLOSED]

    run = subprocess.run(
        [*script, database, _expressions(_ONE_CELL)], capture_output=True, text=True
    )

    assert (run.returncode, run.stdout) == (0, """[('{"a":1}', '{"a":1}')]\n"""), (
        run.stderr
    )


def test_registration_raises_a_catalog_error_of_another_kind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A name DuckDB holds as an aggregate is refused with the exception class of
    a held function; the text tells them apart, and the error is raised."""
    monkeypatch.setattr(_sql, "_RENDER_FUNCTIONS", (("sum", lambda a, b: a, 2),))
    with duckdb.connect(":memory:") as conn:
        with pytest.raises(duckdb.CatalogException, match="sum is not an scalar"):
            register_render_functions(conn)


@pytest.mark.parametrize(
    "refusal",
    [
        duckdb.NotImplementedException("Not implemented Error: this type"),
        duckdb.NotImplementedException(
            "A function by the name of 'another' is already created"
        ),
        duckdb.CatalogException('Scalar Function with name "another" already exists!'),
        duckdb.InvalidInputException("'forge_json_keys' is already created"),
    ],
    ids=["other-text", "other-function-here", "other-function-there", "other-class"],
)
def test_registration_raises_any_other_refusal(refusal: duckdb.Error) -> None:
    """Only the two refusals of the very function being registered are taken as
    "held already"; the same class or the same text alone is not enough."""
    conn = Mock(spec=["create_function", "type"])
    conn.create_function.side_effect = refusal

    with pytest.raises(type(refusal)) as raised:
        register_render_functions(conn)

    assert raised.value is refusal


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


# ---------------------------------------------------------------------------
# render_wire_instant_expr: an instant's text on the stream wire
# ---------------------------------------------------------------------------


def _wire_instant(text: str | None, sql_type: str, zone: str) -> object:
    """`text` read as `sql_type` and printed for the wire in a session in `zone`."""
    with duckdb.connect(":memory:") as conn:
        conn.execute(f"SET TimeZone = '{zone}'")
        typed = f"CAST($1 AS {sql_type})"
        row = conn.execute(
            f"SELECT {render_wire_instant_expr(typed, sql_type)}", [text]
        ).fetchone()
    assert row is not None
    return row[0]


@pytest.mark.parametrize(
    ("sql_type", "value"),
    [
        ("DATE", date(2026, 1, 5)),
        ("DATE", date(44, 3, 15)),
        ("TIME", time(8, 0)),
        ("TIME", time(8, 0, 0, 500000)),
        ("TIMESTAMP", datetime(2026, 1, 5, 8, 0)),
        ("TIMESTAMP", datetime(2026, 1, 5, 8, 0, 0, 1)),
        ("TIMESTAMP", datetime(1960, 2, 29, 23, 59, 59, 120000)),
        ("TIMESTAMP", datetime(1, 1, 1)),
        ("TIMESTAMP", datetime(9999, 12, 31, 23, 59, 59, 999999)),
        ("TIMESTAMP_S", datetime(2026, 1, 5, 8, 0)),
        ("TIMESTAMP_MS", datetime(2026, 1, 5, 8, 0, 0, 120000)),
    ],
)
def test_wire_instant_is_isoformat(sql_type: str, value: date | time) -> None:
    """Every type without a zone prints as Python prints the value."""
    text = value.isoformat()
    assert _wire_instant(text, sql_type, "America/New_York") == text


@pytest.mark.parametrize(
    ("zone", "instant", "expected"),
    [
        ("UTC", "2026-01-05 08:00:00", "2026-01-05T08:00:00+00:00"),
        ("Asia/Kolkata", "2026-01-05 08:00:00.5", "2026-01-05T13:30:00.500000+05:30"),
        ("America/St_Johns", "2026-01-05 08:00:00", "2026-01-05T04:30:00-03:30"),
        ("America/New_York", "2026-11-01 05:30:00", "2026-11-01T01:30:00-04:00"),
        ("America/New_York", "2026-11-01 06:30:00", "2026-11-01T01:30:00-05:00"),
        ("Africa/Monrovia", "1960-01-01 00:00:00", "1959-12-31T23:15:30-00:44:30"),
    ],
)
def test_zoned_wire_instant_is_isoformat(
    zone: str, instant: str, expected: str
) -> None:
    """A zoned value prints its wall clock and offset in the session's zone, both
    passes of a repeated hour and an offset with seconds included."""
    utc = datetime.fromisoformat(instant).replace(tzinfo=timezone.utc)
    assert utc.astimezone(ZoneInfo(zone)).isoformat() == expected
    for sql_type in ("TIMESTAMPTZ", "TIMESTAMP WITH TIME ZONE"):
        assert _wire_instant(f"{instant}+00", sql_type, zone) == expected


@pytest.mark.parametrize(
    ("sql_type", "text", "expected"),
    [
        ("TIMESTAMP", "infinity", "infinity"),
        ("TIMESTAMPTZ", "-infinity", "-infinity"),
        ("DATE", "infinity", "infinity"),
        ("TIMESTAMP", "12026-01-05 08:00:00.5", "12026-01-05T08:00:00.5"),
        ("TIMESTAMP", "0044-03-15 (BC) 08:00:00", "0044-03-15 (BC)T08:00:00"),
        ("TIMESTAMPTZ", "12026-01-05 08:00:00+00", "12026-01-05T08:00:00+00"),
        (
            "TIMESTAMP_NS",
            "2026-01-05 08:00:00.123456789",
            "2026-01-05T08:00:00.123456789",
        ),
        ("TIME", "24:00:00", "24:00:00"),
        ("TIMESTAMP", None, None),
        ("TIMESTAMPTZ", None, None),
        ("TIME", None, None),
    ],
)
def test_wire_instant_python_cannot_hold(
    sql_type: str, text: str | None, expected: str | None
) -> None:
    """A value outside Python's range, or of a nanosecond type, is DuckDB's text
    with a `T` before the time; NULL is NULL."""
    assert _wire_instant(text, sql_type, "UTC") == expected


def test_instant_family_names_the_temporal_types() -> None:
    """Each spelling DuckDB has for a type it can declare, in any case; nothing
    nested, and no time with a zone."""
    with duckdb.connect(":memory:") as conn:
        for sql_type in ("DATE", "time", "Timestamp", "TIMESTAMPTZ", "TIMESTAMP_NS"):
            row = conn.execute(f"SELECT typeof(CAST(NULL AS {sql_type}))").fetchone()
            assert row is not None
            assert instant_family(sql_type) == instant_family(row[0]) is not None
    for other in ("VARCHAR", "BIGINT", "DATE[]", "TIME WITH TIME ZONE", "TIMETZ"):
        assert instant_family(other) is None


@pytest.mark.parametrize(
    ("names", "alike"),
    [
        ([], None),
        (["a", "b", "ab"], None),
        (["a", "b", "A", "B"], ("a", "A")),
        (["b", "a", "a"], ("a", "a")),
        (["É", "é"], None),
        (["K", "\N{KELVIN SIGN}"], None),
        (["Éa", "ÉA"], ("Éa", "ÉA")),
    ],
)
def test_the_first_two_alike_names_are_those_duckdb_refuses(
    names: list[str], alike: tuple[str, str] | None
) -> None:
    """Would catch Python's own lower case, which makes one name of `É` and `é`,
    two tables to DuckDB, and refuses a config that exports."""
    assert first_alike(iter(names)) == alike
    with duckdb.connect() as conn:
        try:
            for name in names:
                conn.execute(f"CREATE TABLE {quote_identifier(name)} (x INTEGER)")
        except duckdb.CatalogException as refused:
            assert alike is not None
            assert f'"{alike[1]}" already exists' in str(refused)
        else:
            assert alike is None


def test_only_names_written_differently_need_a_reason() -> None:
    assert case_note("id", "id") == ""
    assert "upper and lower case" in case_note("id", "ID")
