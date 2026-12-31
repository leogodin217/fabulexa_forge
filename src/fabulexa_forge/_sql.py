"""Shared SQL-string utilities used across reader, derivation, exporter, and
corrupter layers."""

from __future__ import annotations

import json
import re
from decimal import ROUND_HALF_UP, Context, Decimal, InvalidOperation
from functools import partial
from typing import TYPE_CHECKING, Any, Final, Literal, NamedTuple, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

    import duckdb
    import pyarrow as pa
    from duckdb.functional import PythonUDFType

    from fabulexa_forge.config.models import BoolTexts, PredicateValue

NO_EXTENSIONS: Final[dict[str, str | int | bool]] = {
    "autoinstall_known_extensions": False,
    "autoload_known_extensions": False,
}
"""The `duckdb.connect` settings of every connection that reads the bundle, runs an
author's query or casts to a type that a sidecar or a config names. DuckDB's own default
downloads and loads an extension as soon as a statement names something of it: the
result would depend on the machine's home folder and its internet connection. What
DuckDB's Python package has built in (JSON, time zones) is no such extension."""


def quote_identifier(name: str) -> str:
    """Wrap a SQL identifier in double quotes, doubling any internal quotes.

    The one identifier-quoting helper: every CREATE TABLE / SELECT / DESCRIBE
    splice of a name that is not pattern-gated at config load (e.g. a
    bundle-sourced sidecar table name) must go through this, so an embedded
    `"` can never break out of the identifier position.

    Args:
        name: The identifier string (table or column name).

    Returns:
        The DuckDB double-quoted identifier string.
    """
    return '"' + name.replace('"', '""') + '"'


def catalog_key(name: str) -> bytes:
    """A name as DuckDB's catalog compares it: ASCII letters fold, others do not."""
    return name.encode("utf-8").lower()


def first_alike(names: "Iterable[str]") -> tuple[str, str] | None:
    """The first two names that are one name to DuckDB (`catalog_key`).

    Args:
        names: The names of one namespace: a target's tables, or a table's columns.

    Returns:
        The first name that repeats an earlier one, behind that earlier one, each
        as written; None when every name is its own.
    """
    earlier: dict[bytes, str] = {}
    for name in names:
        key = catalog_key(name)
        if key in earlier:
            return earlier[key], name
        earlier[key] = name
    return None


def case_note(first: str, second: str) -> str:
    """What a refusal of two names that `first_alike` found says behind them: why
    they are one name, or nothing where they are written alike."""
    if first == second:
        return ""
    return "; to DuckDB, upper and lower case are the same"


def sql_literal(value: str) -> str:
    """Render a Python string as a single-quoted SQL literal (escaped).

    Args:
        value: The string value to quote.

    Returns:
        A SQL single-quoted string literal with internal single-quotes escaped.
    """
    return "'" + value.replace("'", "''") + "'"


def records_render_order_by_sql(
    created_sim_time: str, record_id: str, width: int
) -> str:
    """A records render's total ORDER BY: its creation key, then every column.

    `(created_sim_time, record_id)` — raw keys, never rendered values — then
    each of the SELECT's `width` output columns by position, in output order,
    ASC NULLS FIRST. On a conformant emit a record_id has one row, so the key
    alone is total and the column tail is never reached; a corrupted bundle's
    copies of one record_id are ordered by their output values, so copies
    equal on every column are byte-identical and any physical row order gives
    the same bytes.

    Args:
        created_sim_time: The qualified raw created_sim_time expression.
        record_id: The qualified record_id expression.
        width: The number of output columns the tail orders by: the SELECT's
            width, or 0 for a caller that knows no record_id repeats (the key
            alone is total).

    Returns:
        The clause, with its leading ' ORDER BY '.
    """
    columns = [f"{position} ASC NULLS FIRST" for position in range(1, width + 1)]
    return f" ORDER BY {', '.join([created_sim_time, record_id, *columns])}"


# Integer families recognized by DuckDB, each with its width in bits
_INTEGER_TYPES = {
    "TINYINT": 8,
    "SMALLINT": 16,
    "INTEGER": 32,
    "BIGINT": 64,
    "HUGEINT": 128,
    "UTINYINT": 8,
    "USMALLINT": 16,
    "UINTEGER": 32,
    "UBIGINT": 64,
    "UHUGEINT": 128,
}

# The signed integer families: the ones that can hold a negative value
_SIGNED_INTEGER_TYPES = {"TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT"}

# Floating-point families
_FLOAT_TYPES = {"DOUBLE", "FLOAT", "REAL"}


def is_integer_type(sql_type: str) -> bool:
    """Whether `sql_type` is one of DuckDB's integer families (signed or
    unsigned; the existing `_INTEGER_TYPES`).

    Args:
        sql_type: A DuckDB type name as the sidecar declares it.

    Returns:
        True for TINYINT ... UHUGEINT, False for every other type.
    """
    return sql_type.upper() in _INTEGER_TYPES


def is_signed_integer_type(sql_type: str) -> bool:
    """Whether `sql_type` is a signed DuckDB integer family (TINYINT, SMALLINT,
    INTEGER, BIGINT, HUGEINT): the types that can hold a dangle's negative
    presentation mint.

    Args:
        sql_type: A DuckDB type name as the sidecar declares it.

    Returns:
        True for the five signed families, False otherwise.
    """
    return sql_type.upper() in _SIGNED_INTEGER_TYPES


# VARCHAR, bare or length-parameterized; anchored, so 'VARCHAR2' is not VARCHAR.
_VARCHAR_TYPE_RE = re.compile(r"VARCHAR(?:\(\s*\d+\s*\))?", re.IGNORECASE)


def is_varchar_type(sql_type: str) -> bool:
    """Whether `sql_type` is DuckDB's VARCHAR, bare or length-parameterized.

    The one VARCHAR test: `render_typed_literal`, the second `_sql.py` site
    and `dangle_reference` all call it.

    Args:
        sql_type: A DuckDB type name as the sidecar or config declares it.

    Returns:
        True for 'VARCHAR' and 'VARCHAR(<n>)' in any case, False otherwise.
    """
    return _VARCHAR_TYPE_RE.fullmatch(sql_type) is not None


# A quoted name or string inside a type name; a doubled quote is an escape.
_QUOTED_TEXT_RE = re.compile(r"""\"(?:[^"]|"")*"|'(?:[^']|'')*'""")

# A zoned type's two spellings. DuckDB prints a STRUCT field named timestamptz
# unquoted; a field name is followed by its type, a type never by a word other
# than ARRAY.
_ZONED_INSTANT_RE = re.compile(
    r"\b(?:TIMESTAMPTZ|TIMESTAMP\s+WITH\s+TIME\s+ZONE)\b(?!\s+(?!ARRAY\b)[\w\"])",
    re.IGNORECASE,
)


def holds_zoned_instant(sql_type: str) -> bool:
    """Whether DuckDB prints a value of this type in the session's time zone.

    Args:
        sql_type: A declared type.

    Returns:
        True for TIMESTAMP WITH TIME ZONE / TIMESTAMPTZ in any case, alone or
        nested (`TIMESTAMPTZ[]`, a STRUCT field). False for every other type,
        TIME WITH TIME ZONE included (it carries its own offset), and for a
        field or enum name that spells one.
    """
    unquoted = _QUOTED_TEXT_RE.sub('""', sql_type)
    return _ZONED_INSTANT_RE.search(unquoted) is not None


# Strict grammar for the parameterized families. Anchored end-to-end: nothing
# may follow the closing paren, so a payload that closes a CAST and appends
# SQL (e.g. "VARCHAR(10)) FROM read_csv(...) --") can never pass the gate.
_PARAMETERIZED_TYPE_RE = re.compile(
    r"^(?:VARCHAR\(\s*\d+\s*\)|(?:DECIMAL|NUMERIC)\(\s*\d+\s*(?:,\s*\d+\s*)?\))$"
)


def is_recognized_sql_type(sql_type: str) -> bool:
    """Whether `sql_type` is on the recognized DuckDB type allow-list.

    The type-name gate of every config surface that accepts an author-supplied
    type string (e.g. `SchemaDrift.retype_to`) — an authored type name that
    fails here must never be spliced into SQL. A producer-declared type is
    gated by `is_declared_type_name` instead. Parameterized forms are matched
    by an anchored grammar (digits-only arguments, nothing after the closing
    paren), never by prefix.

    Args:
        sql_type: The DuckDB SQL type name (e.g. 'VARCHAR', 'BIGINT').

    Returns:
        True iff the type is VARCHAR, BOOLEAN, an integer family member, a
        float family member, or a strictly-parameterized VARCHAR(n) /
        DECIMAL(p[,s]) / NUMERIC(p[,s]).
    """
    upper = sql_type.upper()
    return (
        upper == "VARCHAR"
        or upper in _INTEGER_TYPES
        or upper in _FLOAT_TYPES
        or upper == "BOOLEAN"
        or _PARAMETERIZED_TYPE_RE.fullmatch(upper) is not None
    )


_TYPE_NAME_START_RE = re.compile(r"[A-Za-z_]")

# One token of a type name: a space, a word, an unsigned integer, a double-quoted
# name or a single-quoted string (a doubled quote inside is an escape), a comma or
# a bracket. A quote after a word character is no token: DuckDB reads a prefixed
# string (E'...') by other rules, so it ends elsewhere than this pattern says.
_TYPE_NAME_TOKEN_RE = re.compile(
    r"""\ |[A-Za-z_]\w*|\d+|(?<!\w)"(?:[^"]|"")*"|(?<!\w)'(?:[^']|'')*'|[,()\[\]]""",
    re.ASCII,
)

_CLOSING_BRACKETS = {"(": ")", "[": "]"}


def is_declared_type_name(sql_type: str) -> bool:
    """Whether a producer-declared type string can be spliced into a cast.

    Structural, not an allow-list: the contract lets a producer declare any
    DuckDB type (C2), nested ones included. A string that passes splits into
    the same tokens here and in DuckDB, so it cannot close the cast it is
    spliced into; DuckDB reads it as a type or refuses it. A type a config
    author writes is gated by `is_recognized_sql_type` instead.

    Args:
        sql_type: The type string from the sidecar or from DuckDB's catalog.

    Returns:
        True when the string is a word followed by words, unsigned integers,
        double-quoted names, single-quoted strings, commas and balanced round
        and square brackets only, with no comma outside brackets and no quote
        directly after a word character (DuckDB's prefixed strings, `E'...'`,
        end elsewhere than a plain string).
    """
    if _TYPE_NAME_START_RE.match(sql_type) is None:
        return False
    awaited: list[str] = []
    position = 0
    while position < len(sql_type):
        match = _TYPE_NAME_TOKEN_RE.match(sql_type, position)
        if match is None:
            return False
        token = match.group()
        if token in _CLOSING_BRACKETS:
            awaited.append(_CLOSING_BRACKETS[token])
        elif token in (")", "]"):
            if not awaited or awaited.pop() != token:
                return False
        elif token == "," and not awaited:
            return False
        position = match.end()
    return not awaited


def cast_to_declared_type(expr: str, sql_type: str, *, try_cast: bool) -> str:
    """`CAST(expr AS sql_type)` (or `TRY_CAST`) for a producer-declared type.

    The one cast every SQL that splices such a type goes through. Types a
    config author writes keep `is_recognized_sql_type`.

    Args:
        expr: A SQL expression or literal, already rendered.
        sql_type: The column's declared type.
        try_cast: True renders TRY_CAST, False CAST.

    Returns:
        The cast expression.

    Raises:
        SidecarStructureError: `sql_type` fails `is_declared_type_name`; the
            message names the type.
    """
    if not is_declared_type_name(sql_type):
        # The reader package imports this module, so its errors load here.
        from fabulexa_forge.reader.errors import SidecarStructureError

        raise SidecarStructureError(
            f"declared column type {sql_type!r} is not a DuckDB type name;"
            " it cannot be spliced into a cast"
        )
    function = "TRY_CAST" if try_cast else "CAST"
    return f"{function}({expr} AS {sql_type})"


def empty_relation_sql(columns: "Sequence[tuple[str, str]]") -> str:
    """A SELECT of no rows whose columns have these names and types.

    Args:
        columns: (name, DuckDB type) pairs, in order.

    Returns:
        `SELECT CAST(NULL AS <type>) AS "<name>", … WHERE false`.

    Raises:
        SidecarStructureError: As `cast_to_declared_type`.
    """
    nulls = ", ".join(
        f"{cast_to_declared_type('NULL', sql_type, try_cast=False)}"
        f" AS {quote_identifier(name)}"
        for name, sql_type in columns
    )
    return f"SELECT {nulls} WHERE false"


def render_typed_literal(value: str, sql_type: str) -> str:
    """Render a scalar value as a SQL literal of a declared type.

    VARCHAR (bare or VARCHAR(n)) renders the single-quoted text with ''
    escaping; every other type renders that text through
    `cast_to_declared_type` (`CAST('<escaped>' AS <type>)`).

    Args:
        value: The raw string value to render.
        sql_type: The column's declared type (e.g. 'VARCHAR', 'BIGINT', 'UUID').

    Returns:
        A SQL literal fragment (not a full expression).

    Raises:
        SidecarStructureError: `sql_type` is not a type name.
    """
    literal = sql_literal(value)
    if is_varchar_type(sql_type):
        return literal
    return cast_to_declared_type(literal, sql_type, try_cast=False)


def render_predicate_condition(
    column: str,
    value: PredicateValue,
    sql_type: str,
    alias: str | None,
) -> str:
    """Render one config predicate entry as a SQL condition.

    Scalar `=`, `[null]` `IS NULL`, list `IN`, list with null
    `(… IN (…) OR … IS NULL)`, `{not_in: X}` `(<X's condition>) IS NOT TRUE`
    (the exact complement: a row X's condition leaves NULL or false is
    selected). A scalar and a list without null render byte-for-byte as
    before the grammar grew. The form is read from the value alone, never a
    list's length or the column: a `str` is a scalar, a `list` a set of
    alternatives preserving element order, anything else a `NotIn`. Every
    non-null element is typed by `render_typed_literal` against `sql_type`.

    The one predicate-rendering authority: no module outside this one renders
    a condition over a config predicate value.

    Args:
        column: The predicate column name, quoted through `quote_identifier`.
        value: The config value, well-formed by its type.
        sql_type: The column's DuckDB type from the sidecar, used to type each
            literal. `VARCHAR` yields the raw single-quoted literal.
        alias: A relation alias to qualify the column with, or None for an
            unqualified condition.

    Returns:
        One SQL condition, safe to AND-join with sibling conditions.

    Raises:
        SidecarStructureError: `sql_type` is not a type name. Raised by
            `render_typed_literal`, which never falls back to VARCHAR.
    """
    quoted_column = quote_identifier(column)
    qualified = quoted_column if alias is None else f"{alias}.{quoted_column}"
    return render_expression_predicate(qualified, value, sql_type)


def render_expression_predicate(expr: str, value: PredicateValue, sql_type: str) -> str:
    """`render_predicate_condition` over a SQL expression instead of a column
    (a `history` value read as its property's type).

    Args:
        expr: A SQL expression of type `sql_type`, already rendered.
        value: The config value.
        sql_type: The expression's DuckDB type.

    Returns:
        One SQL condition.

    Raises:
        SidecarStructureError: `sql_type` is not a type name.
    """
    if isinstance(value, str):
        return f"{expr} = {render_typed_literal(value, sql_type)}"
    if not isinstance(value, list):
        inner = render_expression_predicate(expr, value.not_in, sql_type)
        return f"({inner}) IS NOT TRUE"

    non_null = [element for element in value if element is not None]
    is_null = f"{expr} IS NULL"
    if not non_null:
        return is_null
    literals = ", ".join(
        render_typed_literal(element, sql_type) for element in non_null
    )
    in_list = f"{expr} IN ({literals})"
    if len(non_null) == len(value):
        return in_list
    return f"({in_list} OR {is_null})"


# DuckDB's VARCHAR->BOOLEAN literal grammar (case-insensitive, no space around),
# mirrored here so `cast_predicate_element` needs no connection to decide a
# BOOLEAN's castability.
_BOOLEAN_TRUE_LITERALS = frozenset({"true", "t", "yes", "y", "1"})
_BOOLEAN_FALSE_LITERALS = frozenset({"false", "f", "no", "n", "0"})


# The DECIMAL family, bare or parameterized, upper-cased.
_DECIMAL_TYPE_RE = re.compile(
    r"(?:DECIMAL|NUMERIC)(?:\(\s*\d+\s*(?:,\s*\d+\s*)?\))?", re.ASCII
)


# A character Python's number parsers read and DuckDB's refuse: a digit or a
# space outside ASCII, or one of the four ASCII separators Python strips.
_PYTHON_ONLY_NUMBER_RE = re.compile(r"[^\x00-\x1b\x20-\x7f]")


def is_numeric_type(sql_type: str) -> bool:
    """Whether `sql_type` is one of DuckDB's integer families, a float family
    or a DECIMAL.

    Args:
        sql_type: A DuckDB type name as the sidecar declares it.

    Returns:
        True for TINYINT ... UHUGEINT, DOUBLE / FLOAT / REAL and DECIMAL or
        NUMERIC, bare or parameterized, in any case; False for every other
        type.
    """
    upper = sql_type.upper()
    return (
        upper in _INTEGER_TYPES
        or upper in _FLOAT_TYPES
        or _DECIMAL_TYPE_RE.fullmatch(upper) is not None
    )


def cast_predicate_element(element: str, sql_type: str, zone: str) -> object:
    """The plan-time constant evaluation of the CAST `render_typed_literal`
    compiles: one predicate element's typed value under its column's declared
    type.

    Returned values are hashable, and `==` / `hash` realize typed-value
    identity under `sql_type` — two spellings of one value ('5' / '05'
    under BIGINT, '2024-1-5' / '2024-01-05' under DATE) are one value; only
    two DECIMAL elements that differ past the scale stay two.
    VARCHAR, the integer and float families and BOOLEAN are evaluated in
    Python, an integer held to its type's bounds. DuckDB decides whether a
    DECIMAL holds an element, after rounding it to the scale; the value
    returned is the element as written, not rounded. Any other type is
    evaluated by DuckDB (`_duckdb_cast_text`). An integer is written as one:
    a fraction or an exponent is refused, though DuckDB would round it. Reads
    no rows.

    Args:
        element: The raw config string element.
        sql_type: The column's DuckDB type from the sidecar.
        zone: The session zone a zoned type reads an element without an
            offset in.

    Returns:
        The typed value, a DECIMAL's unrounded; the cast result's DuckDB text
        for a type DuckDB evaluates.

    Raises:
        ValueError: `sql_type` cannot hold `element` (the caller wraps this
            into `PredicateValueUncastable` with the config location).
        SidecarStructureError: `sql_type` is not a type name.
    """
    if is_varchar_type(sql_type):
        if "\x00" in element:
            # DuckDB reads no SQL text past a NUL, so no literal holds one.
            raise ValueError(f"{element!r} does not cast to {sql_type}")
        return element

    upper = sql_type.upper()

    if upper in _INTEGER_TYPES:
        try:
            number = int(element)
        except ValueError as exc:
            raise ValueError(f"{element!r} does not cast to {sql_type}") from exc
        minimum, maximum = _integer_bounds(upper)
        if (
            not minimum <= number <= maximum
            or _PYTHON_ONLY_NUMBER_RE.search(element) is not None
        ):
            raise ValueError(f"{element!r} does not cast to {sql_type}")
        return number

    if upper in _FLOAT_TYPES:
        if _PYTHON_ONLY_NUMBER_RE.search(element) is not None:
            raise ValueError(f"{element!r} does not cast to {sql_type}")
        try:
            return float(element)
        except ValueError as exc:
            raise ValueError(f"{element!r} does not cast to {sql_type}") from exc

    if upper == "BOOLEAN":
        lowered = element.lower()
        if lowered in _BOOLEAN_TRUE_LITERALS:
            return True
        if lowered in _BOOLEAN_FALSE_LITERALS:
            return False
        raise ValueError(f"{element!r} does not cast to {sql_type}")

    if _DECIMAL_TYPE_RE.fullmatch(upper) is not None:
        _duckdb_cast_text(element, sql_type, zone)
        try:
            return Decimal(element)
        except InvalidOperation as exc:
            raise ValueError(f"{element!r} does not cast to {sql_type}") from exc

    return _duckdb_cast_text(element, sql_type, zone)


def _integer_bounds(integer_type: str) -> tuple[int, int]:
    """The least and the greatest value of an integer family.

    Args:
        integer_type: A member of `_INTEGER_TYPES`, upper case.

    Returns:
        (minimum, maximum), both held by the type.
    """
    bits = _INTEGER_TYPES[integer_type]
    if integer_type in _SIGNED_INTEGER_TYPES:
        return -(2 ** (bits - 1)), 2 ** (bits - 1) - 1
    return 0, 2**bits - 1


def _duckdb_cast_text(element: str, sql_type: str, zone: str) -> str:
    """`element` cast to `sql_type` by an in-memory DuckDB, as DuckDB text.

    The session zone is set to `zone`, so the text of a zoned type is the same
    on every machine.

    Args:
        element: The raw config string element.
        sql_type: The column's declared type.
        zone: The session's IANA zone.

    Returns:
        The cast value's `CAST(... AS VARCHAR)` text.

    Raises:
        ValueError: DuckDB refuses the cast.
        SidecarStructureError: `sql_type` is not a type name.
    """
    import duckdb

    literal = render_typed_literal(element, sql_type)
    with duckdb.connect(":memory:", config=NO_EXTENSIONS) as conn:
        conn.execute(f"SET TimeZone = {sql_literal(zone)}")
        try:
            row = conn.execute(f"SELECT CAST({literal} AS VARCHAR)").fetchone()
        except duckdb.Error as exc:
            raise ValueError(f"{element!r} does not cast to {sql_type}") from exc
    assert row is not None
    return cast(str, row[0])


# ---------------------------------------------------------------------------
# date_parse format anatomy: the closed instant-string directive vocabulary
# ---------------------------------------------------------------------------

_DATE_PARSE_DIRECTIVE_RE = re.compile(r"%.")

# Directives that share one temporal field are mutually exclusive alternative
# forms of that field — at most one of a class's members may appear.
_DATE_PARSE_YEAR_DIRECTIVES = frozenset({"%Y", "%y"})
_DATE_PARSE_MONTH_DIRECTIVES = frozenset({"%m", "%b", "%B"})
_DATE_PARSE_HOUR_DIRECTIVES = frozenset({"%H", "%I"})
_DATE_PARSE_FRACTION_DIRECTIVES = frozenset({"%f", "%g"})

_DATE_PARSE_DATE_FIELD_DIRECTIVES = (
    _DATE_PARSE_YEAR_DIRECTIVES | _DATE_PARSE_MONTH_DIRECTIVES | {"%d"}
)

_DATE_PARSE_ALLOWED_DIRECTIVES = (
    _DATE_PARSE_DATE_FIELD_DIRECTIVES
    | _DATE_PARSE_HOUR_DIRECTIVES
    | _DATE_PARSE_FRACTION_DIRECTIVES
    | {"%p", "%M", "%S", "%%"}
)

# Uniqueness classes: each is one temporal field; a validated format carries
# at most one directive from each class (named in the error message).
_DATE_PARSE_UNIQUENESS_CLASSES: dict[str, frozenset[str]] = {
    "year": _DATE_PARSE_YEAR_DIRECTIVES,
    "month": _DATE_PARSE_MONTH_DIRECTIVES,
    "day": frozenset({"%d"}),
    "hour": _DATE_PARSE_HOUR_DIRECTIVES,
    "AM/PM marker": frozenset({"%p"}),
    "minute": frozenset({"%M"}),
    "second": frozenset({"%S"}),
    "sub-second fraction": _DATE_PARSE_FRACTION_DIRECTIVES,
}


def _date_parse_directives(fmt: str, field_name: str) -> list[str]:
    """Extract a date_parse format's `%`-directives, rejecting malformed or
    out-of-vocabulary ones.

    Well-formedness only (a valid `%`-count, a closed directive set);
    pairing, uniqueness, and completeness are the caller's concern.

    Args:
        fmt: The author-declared format string (already known non-empty).
        field_name: The field's dotted name, for the error message.

    Returns:
        The format's directives in order, `%%` included.

    Raises:
        ValueError: A `%` is not part of a well-formed directive, or a
            directive is outside the closed vocabulary.
    """
    directives = _DATE_PARSE_DIRECTIVE_RE.findall(fmt)
    accounted_percents = sum(2 if d == "%%" else 1 for d in directives)
    if fmt.count("%") != accounted_percents:
        raise ValueError(f"{field_name} {fmt!r} contains a malformed '%' directive")
    unknown = sorted({d for d in directives if d not in _DATE_PARSE_ALLOWED_DIRECTIVES})
    if unknown:
        raise ValueError(
            f"{field_name} {fmt!r} uses unsupported directive(s) {unknown};"
            " date_parse format must denote a complete date, a complete time,"
            " or both, using only %Y/%y/%m/%b/%B/%d (date), %H/%I/%p/%M/%S/%f/%g"
            " (time), %% (literal), and text"
        )
    return directives


def _date_parse_completeness(directives: list[str]) -> tuple[bool, bool]:
    """Whether a format's directives are date-complete and/or time-complete.

    Assumes `directives` already passed the closed-vocabulary check
    (`_date_parse_directives`); does not re-validate pairing or uniqueness.

    Args:
        directives: The format's extracted directives.

    Returns:
        `(date_complete, time_complete)` — date-complete iff a year, a
        month, and `%d` all appear; time-complete iff `%H` appears, or
        `%I` and `%p` both appear.
    """
    has_year = any(d in _DATE_PARSE_YEAR_DIRECTIVES for d in directives)
    has_month = any(d in _DATE_PARSE_MONTH_DIRECTIVES for d in directives)
    has_day = "%d" in directives
    has_hour_24 = "%H" in directives
    has_hour_12 = "%I" in directives
    has_ampm = "%p" in directives
    date_complete = has_year and has_month and has_day
    time_complete = has_hour_24 or (has_hour_12 and has_ampm)
    return date_complete, time_complete


def validate_date_parse_format(fmt: str, field_name: str) -> None:
    """A `date_parse` format string denotes a complete temporal value.

    Closed strptime-directive set — date class `%Y`/`%y` (year),
    `%m`/`%b`/`%B` (month), `%d` (day); time class `%H`/`%I` (hour), `%p`
    (AM/PM), `%M` (minute), `%S` (second), `%f` (µs), `%g` (ms); `%%`
    (literal `%`) plus arbitrary literal text. Pairing: `%I` and `%p` each
    require the other; `%M` requires an hour directive; `%S` requires `%M`;
    `%f`/`%g` require `%S`. Uniqueness: each temporal field at most once —
    no repeated directive, no two alternative forms of one field
    (`%Y`/`%y`, `%m`/`%b`/`%B`, `%H`/`%I`, `%f`/`%g`). Completeness: the
    format must be date-complete (a year directive + a month directive +
    `%d`), time-complete (an hour directive — `%H`, or `%I` with `%p`), or
    both.

    Args:
        fmt: The author-declared format string.
        field_name: The field's dotted name, for the error message.

    Raises:
        ValueError: `fmt` is empty, contains a malformed or unsupported `%`
            directive, violates a pairing or uniqueness rule, or is neither
            date-complete nor time-complete. The message names the format
            and the violated rule.
    """
    if not fmt:
        raise ValueError(f"{field_name} must be non-empty")
    directives = _date_parse_directives(fmt, field_name)

    for label, class_directives in _DATE_PARSE_UNIQUENESS_CLASSES.items():
        if sum(1 for d in directives if d in class_directives) > 1:
            raise ValueError(
                f"{field_name} {fmt!r} names the {label} field more than once"
                " (a temporal field takes at most one directive)"
            )

    has_hour_12 = "%I" in directives
    has_ampm = "%p" in directives
    if has_hour_12 != has_ampm:
        raise ValueError(
            f"{field_name} {fmt!r}: %I and %p must appear together"
            " (the 12-hour clock requires its AM/PM marker)"
        )
    has_hour = has_hour_12 or "%H" in directives
    has_minute = "%M" in directives
    if has_minute and not has_hour:
        raise ValueError(
            f"{field_name} {fmt!r}: %M requires an hour directive (%H or %I)"
        )
    has_second = "%S" in directives
    if has_second and not has_minute:
        raise ValueError(f"{field_name} {fmt!r}: %S requires %M")
    has_fraction = any(d in _DATE_PARSE_FRACTION_DIRECTIVES for d in directives)
    if has_fraction and not has_second:
        raise ValueError(f"{field_name} {fmt!r}: %f/%g require %S")

    date_complete, time_complete = _date_parse_completeness(directives)
    has_any_date_field = any(d in _DATE_PARSE_DATE_FIELD_DIRECTIVES for d in directives)
    if has_any_date_field and not date_complete:
        raise ValueError(
            f"{field_name} {fmt!r} has a partial calendar date"
            " (a year, month, and day directive must appear together)"
        )
    if not date_complete and not time_complete:
        raise ValueError(
            f"{field_name} {fmt!r} must denote a complete date"
            " (a year, month, and day directive), a complete time"
            " (%H, or %I with %p), or both"
        )


def date_parse_denoted_type(fmt: str) -> Literal["DATE", "TIME", "TIMESTAMP"]:
    """The temporal type a validated date_parse format denotes.

    The single derivation authority: complete date only -> DATE; complete
    date + complete time -> TIMESTAMP; complete time only -> TIME. Every
    consumer of a parse's output type (the renderer, any plan-time typing
    read) resolves through this function; none re-inspects the format.

    Args:
        fmt: A format string that has passed validate_date_parse_format.

    Returns:
        The denoted DuckDB type name.
    """
    directives = _DATE_PARSE_DIRECTIVE_RE.findall(fmt)
    date_complete, time_complete = _date_parse_completeness(directives)
    if date_complete and time_complete:
        return "TIMESTAMP"
    if time_complete:
        return "TIME"
    return "DATE"


def date_key_expr(date_sql: str) -> str:
    """The one `yyyymmdd` key expression, over a DATE-typed SQL expression.

    Renders `CAST(year(d) * 10000 + month(d) * 100 + day(d) AS INTEGER)`
    with `d` the given expression, NULL-propagating. Read by the `dim_date`
    relation and by every `date_ref` compile so the calendar's key and every
    reference into it agree by construction.

    Args:
        date_sql: A SQL expression of type DATE.

    Returns:
        A SQL expression of type INTEGER (no alias).
    """
    return (
        f"CAST(year({date_sql}) * 10000 + month({date_sql}) * 100"
        f" + day({date_sql}) AS INTEGER)"
    )


OnUnreadable = Literal["error", "null"]
"""What an elected rendering does with a value it cannot read: "error" raises
from SQL, "null" yields NULL (a history fact over a property whose column a
corrupt run dropped, which counts it)."""


def date_parse_expr(
    qualified_source: str,
    date_format: str,
    column_label: str,
    table_label: str,
    on_unreadable: OnUnreadable = "error",
) -> str:
    """The bare (unaliased) expression of the declared-parse renderer, which
    `render_date_parse_expr` aliases.

    Args:
        qualified_source: The fully table-qualified VARCHAR source SQL.
        date_format: The validated declared parse format.
        column_label: The source column name interpolated into the guard.
        table_label: The output table name interpolated into the guard.
        on_unreadable: What a non-NULL value not matching the format does.

    Returns:
        A SQL expression of the format's denoted type (no alias).
    """
    denoted_type = date_parse_denoted_type(date_format)
    strptime_format = date_format.replace("%g", "%f")
    format_literal = sql_literal(strptime_format)
    if on_unreadable == "null":
        parsed = f"TRY_STRPTIME({qualified_source}, {format_literal})"
        return f"CAST({parsed} AS {denoted_type})"
    message_prefix = sql_literal(
        f"date_parse on '{table_label}.{column_label}': value '"
    )
    message_suffix = sql_literal(f"' does not match format '{date_format}'")
    error_expr = (
        f"error({message_prefix}"
        f" || CAST({qualified_source} AS VARCHAR) || {message_suffix})"
    )
    return (
        "CASE"
        f" WHEN {qualified_source} IS NULL THEN CAST(NULL AS {denoted_type})"
        f" WHEN TRY_STRPTIME({qualified_source}, {format_literal}) IS NOT NULL"
        f" THEN CAST(STRPTIME({qualified_source}, {format_literal}) AS {denoted_type})"
        f" ELSE CAST({error_expr} AS {denoted_type})"
        " END"
    )


def render_date_parse_expr(
    qualified_source: str,
    date_format: str,
    out_name: str,
    column_label: str,
    table_label: str,
    on_unreadable: OnUnreadable = "error",
) -> str:
    """Render the SQL SELECT fragment reinterpreting a VARCHAR column as its
    format-denoted temporal type under an author-declared format.

    Lives in the shared SQL utilities — every mode renders a declared parse
    through this one function. The output type is the format's denoted type
    (date_parse_denoted_type). NULL source values yield NULL of that type.
    Under "error" a non-NULL value not matching the format fails the export
    loudly at query time, naming table_label, column_label, and the offending
    value — never a silent NULL. TIMESTAMP and TIME denotations truncate to
    µs (the family-wide presentation rule; `%g` milliseconds widen exactly
    to µs — DuckDB's `%f` already zero-pads a shorter fraction on the
    right, so `%g` is spliced into STRPTIME as `%f`). The format is
    assumed validated (validate_date_parse_format).

    Args:
        qualified_source: The fully table-qualified VARCHAR source column SQL.
        date_format: The author-declared strptime-style format.
        out_name: The output column name (the `AS "<out_name>"` alias).
        column_label: The source column name interpolated into the guard's
            error message.
        table_label: The output table name interpolated into the guard's
            error message.
        on_unreadable: What a non-NULL value not matching the format does.

    Returns:
        A SQL SELECT-list expression fragment ending in `AS "<out_name>"`,
        typed as the format's denoted type.
    """
    parsed = date_parse_expr(
        qualified_source, date_format, column_label, table_label, on_unreadable
    )
    return f'{parsed} AS "{out_name}"'


# ---------------------------------------------------------------------------
# Pinned temporal text forms (writers.md § Temporal text forms) — the one
# SQL spelling of each elected temporal type's text, read by the event log's
# `changes` entries. A stream spells an instant as its `ts` is spelled
# (`render_wire_instant_expr`).
# ---------------------------------------------------------------------------


INSTANT_DENOTED_TYPE: "dict[str, str]" = {
    "date": "DATE",
    "time": "TIME",
    "timestamp": "TIMESTAMP",
    "timestamptz": "TIMESTAMPTZ",
    "epoch_seconds": "BIGINT",
    "epoch_milliseconds": "BIGINT",
    "epoch_microseconds": "BIGINT",
    "nanoseconds_from_start": "BIGINT",
}
"""An `instant` election's denoted DuckDB type per elected rendering — the
same vocabulary `render_anchor_temporal_expr` dispatches on (`TemporalRender`)."""


def _pinned_date_text_sql(date_expr: str) -> str:
    """The pinned CSV DATE text form, in SQL (writers.md § Temporal text
    forms): `YYYY-MM-DD`.

    Args:
        date_expr: A DATE-typed SQL expression.

    Returns:
        A VARCHAR SQL expression.
    """
    return f"strftime({date_expr}, '%Y-%m-%d')"


def _pinned_time_text_sql(time_expr: str) -> str:
    """The pinned CSV TIME text form, in SQL: `HH:MM:SS.ffffff` — fixed
    six-digit microsecond field.

    DuckDB's `strftime` has no TIME overload (and casting TIME to VARCHAR
    trims trailing zeros, matching no pinned form), so the value is added to
    a fixed epoch DATE — a pure syntactic step, TIME carries no calendar
    component — to reach a TIMESTAMP `strftime` does support.

    Args:
        time_expr: A TIME-typed SQL expression.

    Returns:
        A VARCHAR SQL expression.
    """
    return f"strftime(DATE '2000-01-01' + ({time_expr}), '%H:%M:%S.%f')"


def _pinned_naive_timestamp_text_sql(ts_expr: str) -> str:
    """The writer's default naive-TIMESTAMP serialization, pinned for the
    in-string site (value-rendering-elections.md § Event-log and after-image
    reach): `YYYY-MM-DD HH:MM:SS.ffffff`, the six-digit microsecond field
    omitted entirely when the instant's microseconds are zero.

    Args:
        ts_expr: A naive TIMESTAMP-typed SQL expression.

    Returns:
        A parenthesized VARCHAR SQL expression.
    """
    with_us = f"strftime({ts_expr}, '%Y-%m-%d %H:%M:%S.%f')"
    without_us = f"strftime({ts_expr}, '%Y-%m-%d %H:%M:%S')"
    return (
        f"(CASE WHEN date_part('microsecond', {ts_expr}) % 1000000 = 0"
        f" THEN {without_us} ELSE {with_us} END)"
    )


def _pinned_timestamptz_offset_sql(instant_expr: str, zone: str) -> str:
    """One absolute instant's UTC offset in `zone`, as `±HH:MM` SQL text —
    computed session-TimeZone-independently via `date_diff` against the
    instant's own UTC and `zone`-local naive projections (DuckDB's `%z`
    strftime directive follows the *session* TimeZone and omits `:00`,
    neither of which the pinned form allows).

    Args:
        instant_expr: A TIMESTAMPTZ-typed SQL expression.
        zone: The anchor's IANA zone key.

    Returns:
        A parenthesized VARCHAR SQL expression.
    """
    zone_literal = sql_literal(zone)
    seconds_expr = (
        f"date_diff('second', timezone('UTC', {instant_expr}),"
        f" timezone({zone_literal}, {instant_expr}))"
    )
    sign_expr = f"CASE WHEN ({seconds_expr}) < 0 THEN '-' ELSE '+' END"
    abs_expr = f"abs({seconds_expr})"
    hours_expr = f"lpad(CAST(({abs_expr}) // 3600 AS VARCHAR), 2, '0')"
    minutes_expr = f"lpad(CAST((({abs_expr}) % 3600) // 60 AS VARCHAR), 2, '0')"
    return f"({sign_expr} || {hours_expr} || ':' || {minutes_expr})"


def _pinned_timestamptz_text_sql(instant_expr: str, zone: str) -> str:
    """The pinned CSV TIMESTAMPTZ text form, in SQL: `YYYY-MM-DD
    HH:MM:SS.ffffff±HH:MM` — the local wall clock in `zone`, fixed
    six-digit microsecond field, that instant's own UTC offset.

    Args:
        instant_expr: A TIMESTAMPTZ-typed SQL expression.
        zone: The anchor's IANA zone key.

    Returns:
        A parenthesized VARCHAR SQL expression.
    """
    zone_literal = sql_literal(zone)
    wall_clock = (
        f"strftime(timezone({zone_literal}, {instant_expr}), '%Y-%m-%d %H:%M:%S.%f')"
    )
    return f"({wall_clock} || {_pinned_timestamptz_offset_sql(instant_expr, zone)})"


def pinned_temporal_text_sql(
    typed_expr: str, denoted_type: str, zone: "str | None"
) -> str:
    """Dispatch one already-typed temporal expression to its pinned text
    form (value-rendering-elections.md § Event-log and after-image reach),
    by the type an `instant` election or a `date_parse` format denotes.

    Args:
        typed_expr: A DATE / TIME / TIMESTAMP / TIMESTAMPTZ-typed SQL
            expression, or a BIGINT one under a counted rendering.
        denoted_type: Which of the five `typed_expr` carries.
        zone: The anchor's IANA zone key — required (and used) only for
            `'TIMESTAMPTZ'`; `date_parse` never denotes it.

    Returns:
        A VARCHAR SQL expression, the pinned text form.
    """
    if denoted_type == "BIGINT":
        return f"CAST({typed_expr} AS VARCHAR)"
    if denoted_type == "DATE":
        return _pinned_date_text_sql(typed_expr)
    if denoted_type == "TIME":
        return _pinned_time_text_sql(typed_expr)
    if denoted_type == "TIMESTAMPTZ":
        assert zone is not None, "a TIMESTAMPTZ pin requires the anchor zone"
        return _pinned_timestamptz_text_sql(typed_expr, zone)
    return _pinned_naive_timestamp_text_sql(typed_expr)


# ---------------------------------------------------------------------------
# The stream wire's temporal text form
# ---------------------------------------------------------------------------

InstantFamily = Literal["DATE", "TIME", "TIMESTAMP", "TIMESTAMPTZ", "TIMESTAMP_NS"]
"""How a temporal type's value is spelled on the stream wire."""

#: Every spelling of a temporal type a stream publishes as an instant.
#: TIME WITH TIME ZONE is none: it passes as DuckDB's text.
_INSTANT_FAMILIES: "dict[str, InstantFamily]" = {
    "DATE": "DATE",
    "TIME": "TIME",
    "TIME WITHOUT TIME ZONE": "TIME",
    "TIMESTAMP": "TIMESTAMP",
    "TIMESTAMP WITHOUT TIME ZONE": "TIMESTAMP",
    "DATETIME": "TIMESTAMP",
    "TIMESTAMP_S": "TIMESTAMP",
    "TIMESTAMP_MS": "TIMESTAMP",
    "TIMESTAMP_US": "TIMESTAMP",
    "TIMESTAMP_NS": "TIMESTAMP_NS",
    "TIMESTAMPTZ": "TIMESTAMPTZ",
    "TIMESTAMP WITH TIME ZONE": "TIMESTAMPTZ",
}


def instant_family(sql_type: str) -> InstantFamily | None:
    """The family of a temporal type, which decides its stream-wire form.

    Args:
        sql_type: A DuckDB type name as the sidecar declares it.

    Returns:
        The family, in any case and word spacing of `sql_type`; None for every
        other type, TIME WITH TIME ZONE and nested types included.
    """
    return _INSTANT_FAMILIES.get(" ".join(sql_type.upper().split()))


def _wire_fraction_sql(typed_expr: str) -> str:
    """A TIMESTAMP's fraction as `isoformat` writes it: `.ffffff`, or nothing
    when it is zero.

    Args:
        typed_expr: A naive TIMESTAMP-typed SQL expression.

    Returns:
        A VARCHAR SQL expression.
    """
    return (
        f"CASE WHEN date_part('microsecond', {typed_expr}) % 1000000 = 0"
        f" THEN '' ELSE strftime({typed_expr}, '.%f') END"
    )


def _wire_offset_sql(instant_expr: str) -> str:
    """An instant's UTC offset in the session's zone as `isoformat` writes it:
    `±HH:MM`, and `:SS` after it where the zone's offset has seconds (a local
    mean time).

    Args:
        instant_expr: A TIMESTAMPTZ-typed SQL expression.

    Returns:
        A VARCHAR SQL expression.
    """
    seconds = f"date_part('timezone', {instant_expr})"
    clock = f"TIMESTAMP '2000-01-01' + to_seconds(abs({seconds}))"
    return (
        f"CASE WHEN {seconds} < 0 THEN '-' ELSE '+' END"
        f" || strftime({clock}, '%H:%M')"
        f" || CASE WHEN {seconds} % 60 = 0 THEN '' ELSE strftime({clock}, ':%S') END"
    )


def render_wire_instant_expr(typed_expr: str, sql_type: str) -> str:
    """A temporal value's stream-wire text: Python's `isoformat` form, as `ts`
    prints.

    Args:
        typed_expr: SQL of a value of a temporal type (`instant_family`); a
            zoned one prints in the session's zone.
        sql_type: Its type.

    Returns:
        A VARCHAR expression: date `YYYY-MM-DD`; time `HH:MM:SS[.ffffff]`;
        timestamp `YYYY-MM-DDTHH:MM:SS[.ffffff]`; timestamptz the same plus
        `±HH:MM[:SS]`, the seconds only where the zone's offset has them. The
        fraction is six digits when not zero and absent when zero. A value
        outside Python's range (`infinity`, a year before 1 or after 9999) or
        of a nanosecond type is DuckDB's text with `T` for the space before
        the time. NULL gives NULL.
    """
    family = instant_family(sql_type)
    assert family is not None, f"{sql_type} is no temporal type"
    text = f"CAST({typed_expr} AS VARCHAR)"
    if family == "DATE":
        return text
    if family == "TIME":
        # strftime has no TIME overload. 24:00:00, which Python cannot hold,
        # keeps DuckDB's text: only a fraction is reformatted.
        clock = f"DATE '2000-01-01' + ({typed_expr})"
        return (
            f"CASE WHEN date_part('microsecond', {typed_expr}) % 1000000 = 0"
            f" THEN {text} ELSE strftime({clock}, '%H:%M:%S.%f') END"
        )
    with_separator = rf"regexp_replace({text}, ' (\d\d:)', 'T\1')"
    if family == "TIMESTAMP_NS":
        return with_separator
    # A zoned value's cast to TIMESTAMP is its wall clock in the session's zone.
    wall_clock = f"CAST({typed_expr} AS TIMESTAMP)"
    offset = f" || {_wire_offset_sql(typed_expr)}" if family == "TIMESTAMPTZ" else ""
    return (
        f"CASE WHEN year({wall_clock}) BETWEEN 1 AND 9999"
        f" THEN strftime({wall_clock}, '%Y-%m-%dT%H:%M:%S')"
        f" || {_wire_fraction_sql(wall_clock)}{offset}"
        f" ELSE {with_separator} END"
    )


# ---------------------------------------------------------------------------
# Value rendering elections: decimal, duration, bool_parse + json_keys authorities
# ---------------------------------------------------------------------------


def decimal_unfit_sql(source_expr: str, precision: int, scale: int) -> str:
    """The predicate that a DOUBLE is one a DECIMAL cannot hold: an overflow,
    NaN or an infinity.

    Args:
        source_expr: SQL of the DOUBLE.
        precision: Declared DECIMAL precision (1..38).
        scale: Declared DECIMAL scale (0..precision).

    Returns:
        A boolean SQL expression, never NULL: FALSE for NULL.
    """
    rendered = render_decimal_expr(source_expr, precision, scale, "", "", "null")
    return f"({source_expr} IS NOT NULL AND {rendered} IS NULL)"


def render_decimal_expr(
    source_expr: str,
    precision: int,
    scale: int,
    column_label: str,
    table_label: str,
    on_unreadable: OnUnreadable = "error",
) -> str:
    """Compile the decimal election to its SQL expression — the one decimal
    rendering authority every mode composes. Returns a bare expression (no
    alias); callers alias per their own naming — the render_date_parse_expr
    attribution posture, plain string labels.

    DuckDB's native DOUBLE -> DECIMAL(p, s) CAST already rounds ties away
    from zero on the value's actual binary reading (never a re-parse), so
    the authority wraps that CAST in a guard distinguishing legitimate NULL
    from overflow/NaN/infinity, replacing DuckDB's own conversion error with
    the enriched, attributed one.

    Args:
        source_expr: SQL expression producing the DOUBLE source value.
        precision: Declared DECIMAL precision (1..38).
        scale: Declared DECIMAL scale (0..precision).
        column_label: The column name interpolated into the guard's error
            message.
        table_label: The output table name interpolated likewise.
        on_unreadable: What overflow, NaN or infinity does.

    Returns:
        A SQL expression yielding DECIMAL(precision, scale); NULL in, NULL
        out; ties away from zero. On overflow, NaN, or infinity it raises the
        enriched conversion error in SQL, naming table, column, and the
        offending value, or yields NULL (`on_unreadable`).
    """
    decimal_type = f"DECIMAL({precision},{scale})"
    if on_unreadable == "null":
        return f"TRY_CAST({source_expr} AS {decimal_type})"
    message_prefix = sql_literal(f"column '{column_label}' on '{table_label}': value ")
    message_suffix = sql_literal(f" does not fit {decimal_type}")
    error_expr = (
        f"error({message_prefix} || CAST({source_expr} AS VARCHAR) || {message_suffix})"
    )
    return (
        "CASE"
        f" WHEN {source_expr} IS NULL THEN CAST(NULL AS {decimal_type})"
        f" WHEN TRY_CAST({source_expr} AS {decimal_type}) IS NOT NULL"
        f" THEN TRY_CAST({source_expr} AS {decimal_type})"
        f" ELSE CAST({error_expr} AS {decimal_type})"
        " END"
    )


DurationUnit = Literal["days", "hours", "minutes"]
"""The units a length of time is published in."""

_NS_PER_UNIT: "dict[DurationUnit, int]" = {
    "days": 86_400 * 10**9,
    "hours": 3_600 * 10**9,
    "minutes": 60 * 10**9,
}

DURATION_NOT_WHOLE_MARK: Final = "DurationNotWhole: "
"""What the text of the SQL error `render_duration_expr` raises starts with: the
reader turns an error so marked into a `DurationNotWhole`."""


def duration_inexact_sql(ns_expr: str, unit: DurationUnit) -> str:
    """The predicate that a nanosecond length is not a whole number of a unit.

    Args:
        ns_expr: SQL of the integer nanoseconds.
        unit: The elected unit.

    Returns:
        A boolean SQL expression, never NULL: FALSE for NULL.
    """
    return f"COALESCE({ns_expr} % {_NS_PER_UNIT[unit]} <> 0, FALSE)"


def render_duration_expr(
    ns_expr: str,
    unit: DurationUnit,
    on_inexact: Literal["error", "null"],
    table: str,
    column: str,
) -> str:
    """A nanosecond length as whole units: the one duration authority every
    mode compiles. Returns a bare expression (no alias).

    Args:
        ns_expr: SQL of the integer nanoseconds (an unreadable history text
            already NULL).
        unit: The elected unit.
        on_inexact: "error" raises from SQL, naming table, column, value and
            unit (an unmarked bundle); "null" yields NULL (a marked bundle: a
            table counts it, a text place falls back to the text).
        table: The output table (the event log's own) or stream, for the message.
        column: What the message calls the column: a table's or a stream's by its
            output name, an event log's entry by its source property.

    Returns:
        A BIGINT expression, by integer division alone; NULL gives NULL; a
        negative whole length divides exactly.
    """
    inexact_value = "NULL"
    if on_inexact == "error":
        prefix = sql_literal(
            f"{DURATION_NOT_WHOLE_MARK}column '{column}' on '{table}': value "
        )
        suffix = sql_literal(f" ns is not a whole number of {unit}")
        inexact_value = (
            f"CAST(error({prefix} || CAST({ns_expr} AS VARCHAR) || {suffix}) AS BIGINT)"
        )
    return (
        f"CASE WHEN {duration_inexact_sql(ns_expr, unit)} THEN {inexact_value}"
        f" ELSE CAST({ns_expr} // {_NS_PER_UNIT[unit]} AS BIGINT) END"
    )


BOOL_TEXT_UNMATCHED_MARK: Final = "BoolTextUnmatched: "
"""What the text of the SQL error `render_bool_parse_expr` raises starts with: the
reader turns an error so marked into a `BoolTextUnmatched`."""


def bool_text_unmatched_sql(text_expr: str, texts: "BoolTexts") -> str:
    """The predicate that a text is neither of an election's two.

    Args:
        text_expr: SQL of the text (VARCHAR).
        texts: The two texts, matched exactly.

    Returns:
        A boolean SQL expression, never NULL: FALSE for NULL.
    """
    either = f"{sql_literal(texts.true)}, {sql_literal(texts.false)}"
    return f"COALESCE({text_expr} NOT IN ({either}), FALSE)"


def render_bool_parse_expr(
    text_expr: str,
    texts: "BoolTexts",
    on_unmatched: Literal["error", "null"],
    table: str,
    column: str,
) -> str:
    """A text of two values as a truth value: the one bool_parse authority
    every mode compiles. Returns a bare expression (no alias).

    Args:
        text_expr: SQL of the text (VARCHAR).
        texts: The two texts, matched exactly: no case folding, no trimming.
        on_unmatched: "error" raises from SQL, naming table, column, value and
            the two texts (an unmarked bundle); "null" yields NULL (a marked
            bundle: a table counts it, a text place falls back to the text).
        table: The output table (the event log's own) or stream, for the message.
        column: What the message calls the column: a table's or a stream's by its
            output name, an event log's entry by its source property.

    Returns:
        A BOOLEAN expression; NULL gives NULL.
    """
    unmatched_value = "NULL"
    if on_unmatched == "error":
        prefix = sql_literal(
            f"{BOOL_TEXT_UNMATCHED_MARK}column '{column}' on '{table}': value '"
        )
        suffix = sql_literal(f"' is neither '{texts.true}' nor '{texts.false}'")
        unmatched_value = f"CAST(error({prefix} || {text_expr} || {suffix}) AS BOOLEAN)"
    return (
        f"CASE WHEN {bool_text_unmatched_sql(text_expr, texts)} THEN {unmatched_value}"
        f" ELSE {text_expr} = {sql_literal(texts.true)} END"
    )


#: The SQL names of the two JSON functions `register_render_functions` registers.
_JSON_KEYS_FUNCTION = "forge_json_keys"
_JSON_KEPT_FUNCTION = "forge_json_kept"

_UNREADABLE_JSON = ""
"""What the published-text function gives for a payload it cannot read where that
is no error: DuckDB lets it return no NULL, and no JSON object's text is empty."""


def render_json_keys_expr(
    source_expr: str,
    keep: "Sequence[str] | None",
    digits: "Mapping[str, int]",
    column_label: str,
    table_label: str,
    on_unreadable: OnUnreadable = "error",
) -> str:
    """The published text of a JSON cell: the one rendering every mode composes.

    Args:
        source_expr: SQL for the VARCHAR payload.
        keep: Keys published, or None for all.
        digits: Key -> fraction digits; empty rounds nothing.
        column_label: Column name for the error text.
        table_label: Output table or stream name for the error text.
        on_unreadable: What a payload does that is not a JSON object or is
            nested too deeply to read, or whose rounded key is not a number,
            occurs twice or rounds to more than `_MAX_ROUNDED_DIGITS` digits.

    Returns:
        A VARCHAR SQL expression; NULL in, NULL out.

    Raises:
        Nothing here. Under "error" the query fails on such a payload.
    """
    selection: dict[str, object] = {
        "keep": None if keep is None else list(keep),
        "round": dict(digits),
    }
    if on_unreadable == "null":
        selection["unreadable_as"] = _UNREADABLE_JSON
    published = (
        f"{_JSON_KEYS_FUNCTION}({source_expr}, {sql_literal(json.dumps(selection))},"
        f" {sql_literal(column_label)}, {sql_literal(table_label)})"
    )
    if on_unreadable == "null":
        return f"NULLIF({published}, {sql_literal(_UNREADABLE_JSON)})"
    return published


def kept_json_text_expr(text_expr: str, keep: "Sequence[str]") -> str:
    """The text two payloads are compared by: the kept members, unrounded.

    Args:
        text_expr: SQL for the VARCHAR payload.
        keep: Keys published.

    Returns:
        A VARCHAR SQL expression; NULL in, NULL out; text that is not a JSON
        object, or is nested too deeply to read, is returned as it is. It never
        fails the query.

    Raises:
        Nothing.
    """
    return f"{_JSON_KEPT_FUNCTION}({text_expr}, {sql_literal(json.dumps(list(keep)))})"


def _json_keys_payload_error(
    table_label: str, column_label: str, shown: str | None
) -> ValueError:
    """Build the error for a payload that is not a JSON object.

    Args:
        table_label: Output table or stream name.
        column_label: Column name.
        shown: The payload's text, or None to withhold it.

    Returns:
        The error, to be raised by the caller.
    """
    prefix = f"column '{column_label}' on '{table_label}': json_keys requires"
    if shown is None:
        return ValueError(
            f"{prefix} a JSON object (the text is not shown, because `keep` leaves"
            " keys out; find the rows in run.duckdb with NOT json_valid(...) or"
            " json_type(...) <> 'OBJECT')"
        )
    return ValueError(f"{prefix} a JSON object payload (value: {shown})")


def _json_keys_nesting_error(
    table_label: str, column_label: str, shown: str | None
) -> ValueError:
    """Build the error for a payload nested past Python's recursion limit.

    Args:
        table_label: Output table or stream name.
        column_label: Column name.
        shown: The payload's text, or None to withhold it.

    Returns:
        The error, to be raised by the caller.
    """
    text = (
        "the text is not shown, because `keep` leaves keys out"
        if shown is None
        else f"value: {shown}"
    )
    return ValueError(
        f"column '{column_label}' on '{table_label}': json_keys cannot read a"
        f" payload nested too deeply ({text})"
    )


def _json_keys_round_error(
    table_label: str, column_label: str, key: str, reason: str, value: str
) -> ValueError:
    """Build the error for one rounded key's failure (duplicate top-level key,
    a non-numeric, non-null value, or a result of too many digits).
    """
    return ValueError(
        f"column '{column_label}' on '{table_label}': json_keys key"
        f" '{key}': {reason} (value: {value})"
    )


def _reject_json_constant(constant: str) -> float:
    """Reject the non-standard NaN/Infinity/-Infinity tokens Python's json
    module accepts by default — the json_keys election requires
    strict JSON (RFC 8259), which has no such literals.

    Args:
        constant: The out-of-grammar constant token json encountered.

    Raises:
        ValueError: Always — the token is never a legal JSON value here.
    """
    raise ValueError(f"{constant!r} is not a valid JSON token")


# RFC 8259's whitespace set — used only to skip between tokens while
# scanning top-level key/value spans; well-formedness itself is validated
# by the standard-library decoder before any of this regex runs.
_JSON_WHITESPACE_RE = re.compile(r"[ \t\n\r]*")


def _skip_json_whitespace(payload: str, index: int) -> int:
    """Advance `index` past any run of JSON whitespace at that position.

    Args:
        payload: The JSON document text.
        index: The starting position.

    Returns:
        The position of the first non-whitespace character at or after
        `index` (== `index` if there was none, including at end of string).
    """
    match = _JSON_WHITESPACE_RE.match(payload, index)
    return match.end() if match else index


class _JsonMember(NamedTuple):
    """One top-level member of a JSON object, with where its text lies."""

    key: str
    """The decoded key."""
    key_start: int
    key_end: int
    value_start: int
    value_end: int
    value: object
    """The decoded value; a number, whole or not, is a float."""


def _scan_top_level_members(payload: str) -> list[_JsonMember]:
    """Parse `payload` as strict JSON, requiring a top-level object, and
    return its top-level members in document order, a repeated key's each.

    Each member's offsets bound the exact source text of its key and its
    value, so a caller can copy or replace them without re-spelling a byte.

    Args:
        payload: The JSON document text.

    Returns:
        The members (empty for `{}`).

    Raises:
        ValueError: `payload` is not valid JSON, or its top-level value is
            not a JSON object.
        RecursionError: `payload` is nested past Python's recursion limit.
    """
    # Python's int refuses more than 4,300 digits. A number's decoded value only
    # tells its type: what is shown or rounded is its source text.
    decoder = json.JSONDecoder(parse_int=float, parse_constant=_reject_json_constant)
    start = _skip_json_whitespace(payload, 0)
    top_value, end = decoder.raw_decode(payload, start)
    if _skip_json_whitespace(payload, end) != len(payload):
        raise ValueError("text follows the JSON value")
    if not isinstance(top_value, dict):
        raise ValueError("the JSON value is not an object")

    index = _skip_json_whitespace(payload, start + 1)
    members: list[_JsonMember] = []
    if payload[index] == "}":
        return members
    while True:
        key_start = index
        key, key_end = decoder.raw_decode(payload, key_start)
        index = _skip_json_whitespace(payload, key_end)
        value_start = _skip_json_whitespace(payload, index + 1)  # past ':'
        value, value_end = decoder.raw_decode(payload, value_start)
        members.append(
            _JsonMember(
                cast(str, key), key_start, key_end, value_start, value_end, value
            )
        )
        index = _skip_json_whitespace(payload, value_end)
        if payload[index] != ",":
            return members
        index = _skip_json_whitespace(payload, index + 1)


_MAX_ROUNDED_DIGITS = 28
"""The most digits a rounded number may have, its fraction digits among them."""


def _round_json_number_token(token: str, digits: int) -> str:
    """Round one JSON number token to `digits` fraction digits.

    Exact decimal arithmetic on the token's own text — never a float64
    re-parse, which would move ties. Ties round away from zero. Rounded
    text is always plain decimal notation with exactly `digits` fraction
    digits (`digits == 0` renders the bare integer, no decimal point), and
    a value that rounds to zero renders unsigned.

    Args:
        token: The number token's exact source text (may be exponent form).
        digits: Declared fraction digits (0..12).

    Returns:
        The rounded value's plain decimal text.

    Raises:
        InvalidOperation: The result has more than `_MAX_ROUNDED_DIGITS`
            digits, or the token's exponent is past what `Decimal` holds.
    """
    quantized = Decimal(token).quantize(
        Decimal(1).scaleb(-digits),
        rounding=ROUND_HALF_UP,
        context=Context(prec=_MAX_ROUNDED_DIGITS),
    )
    if quantized == 0:
        quantized = abs(quantized)
    return format(quantized, "f")


def _rounded_value_texts(
    payload: str,
    members: "Sequence[_JsonMember]",
    digits: "Mapping[str, int]",
    column_label: str,
    table_label: str,
) -> dict[int, str]:
    """The new text of each value a rounding replaces.

    A rounded key whose value is the JSON literal `null` has no entry:
    missing, not a contradiction.

    Args:
        payload: The cell's text.
        members: Its top-level members.
        digits: Key -> fraction digits.
        column_label: Column name for the error text.
        table_label: Output table or stream name for the error text.

    Returns:
        The value's start offset -> its rounded text, in document order.

    Raises:
        ValueError: A rounded key's value is not a number or rounds to more
            than `_MAX_ROUNDED_DIGITS` digits, or the key occurs twice.
    """
    rounded: dict[int, str] = {}
    seen: set[str] = set()
    for member in members:
        key = member.key
        if key not in digits:
            continue
        value_text = payload[member.value_start : member.value_end]
        if key in seen:
            raise _json_keys_round_error(
                table_label, column_label, key, "duplicate top-level key", value_text
            )
        seen.add(key)
        if member.value is None:
            continue
        if not isinstance(member.value, float):
            raise _json_keys_round_error(
                table_label, column_label, key, "value is not numeric", value_text
            )
        try:
            rounded_text = _round_json_number_token(value_text, digits[key])
        except InvalidOperation as exc:
            reason = (
                f"rounded to {digits[key]} fraction digits, the value has more than"
                f" {_MAX_ROUNDED_DIGITS} digits"
            )
            raise _json_keys_round_error(
                table_label, column_label, key, reason, value_text
            ) from exc
        rounded[member.value_start] = rounded_text
    return rounded


def _replace_value_texts(
    payload: str, members: "Iterable[_JsonMember]", replaced: "Mapping[int, str]"
) -> str:
    """The payload with some values' text replaced, every other byte as it was.

    Args:
        payload: The cell's text.
        members: Its top-level members, document order.
        replaced: A value's start offset -> its new text.

    Returns:
        The new text.
    """
    pieces: list[str] = []
    cursor = 0
    for member in members:
        if member.value_start in replaced:
            pieces.append(payload[cursor : member.value_start])
            pieces.append(replaced[member.value_start])
            cursor = member.value_end
    pieces.append(payload[cursor:])
    return "".join(pieces)


def _join_kept_members(
    payload: str,
    members: "Iterable[_JsonMember]",
    keep: "frozenset[str]",
    replaced: "Mapping[int, str]",
) -> str:
    """The kept members in source order as `{k:v,k:v}`.

    The punctuation is the same in every row: whitespace carried over from the
    source would show which rows lost a key.

    Args:
        payload: The cell's text.
        members: Its top-level members, document order.
        keep: Keys published.
        replaced: A value's start offset -> the text shown instead of its own.

    Returns:
        The object's text; `{}` when no member is kept.
    """
    kept = (
        f"{payload[member.key_start : member.key_end]}:"
        + replaced.get(
            member.value_start, payload[member.value_start : member.value_end]
        )
        for member in members
        if member.key in keep
    )
    return "{" + ",".join(kept) + "}"


def published_json_text(
    payload: str,
    keep: "frozenset[str] | None",
    digits: "Mapping[str, int]",
    column_label: str,
    table_label: str,
) -> str:
    """What a JSON cell shows.

    Python-side because SQL cannot express it: a regex cannot tell a top-level
    key from the same name nested deeper, and re-serialized JSON re-spells
    bytes. Rounding is exact decimal arithmetic on the number's own text.

    Args:
        payload: The cell's text.
        keep: Keys published, or None for all.
        digits: Key -> fraction digits; empty rounds nothing.
        column_label: Column name for the error text.
        table_label: Output table or stream name for the error text.

    Returns:
        With `keep`: the kept members in source order as `{k:v,k:v}`, each
        key and value its source text, rounded values in their rounded text.
        Without: the payload with rounded numbers replaced in place, every
        other byte as it was.

    Raises:
        ValueError: The payload is not a JSON object or is nested too deeply
            to read (its text is in the message only when `keep` is None), or
            a rounded key's value is not a number, occurs twice or rounds to
            more than `_MAX_ROUNDED_DIGITS` digits.
    """
    members: list[_JsonMember] | None = None
    nested_too_deeply = False
    try:
        members = _scan_top_level_members(payload)
    except ValueError as exc:
        if keep is None:
            raise _json_keys_payload_error(table_label, column_label, payload) from exc
    except RecursionError:
        nested_too_deeply = True
    if nested_too_deeply:
        shown = payload if keep is None else None
        raise _json_keys_nesting_error(table_label, column_label, shown)
    if members is None:
        # Raised out here: the decoder's error holds the payload, and inside
        # the handler it would stay reachable as `__context__`.
        raise _json_keys_payload_error(table_label, column_label, None)
    rounded = _rounded_value_texts(payload, members, digits, column_label, table_label)
    if keep is None:
        return _replace_value_texts(payload, members, rounded)
    return _join_kept_members(payload, members, keep, rounded)


def _published_json_text_or(unreadable_as: str, payload: str, **election: Any) -> str:
    """`published_json_text`, or a stand-in for a payload it cannot read.

    Args:
        unreadable_as: The stand-in.
        payload: The cell's text.
        election: The other arguments of `published_json_text`.

    Returns:
        The published text, or `unreadable_as`.
    """
    try:
        return published_json_text(payload, **election)
    except ValueError:
        return unreadable_as


def kept_json_text(payload: str, keep: "frozenset[str]") -> str:
    """The text two payloads are compared by.

    Args:
        payload: The cell's text.
        keep: Keys published.

    Returns:
        The kept members, unrounded, as `published_json_text` joins them; the
        payload itself when it is not a JSON object or is nested too deeply
        to read.

    Raises:
        Nothing.
    """
    try:
        members = _scan_top_level_members(payload)
    except (ValueError, RecursionError):  # RecursionError: nested past Python's limit
        return payload
    return _join_kept_members(payload, members, keep, {})


def _map_payloads(
    payloads: "pa.ChunkedArray", text_of: "Callable[[str], str]"
) -> "pa.Array":
    """Apply a pure text function to a batch, once per distinct payload.

    Args:
        payloads: The batch's cells, none of them NULL.
        text_of: The function.

    Returns:
        One text per cell, in batch order.

    Raises:
        ValueError: `text_of` raises it; the first such cell's.
    """
    import pyarrow as pa

    cells = cast("list[str]", payloads.to_pylist())
    texts = {payload: text_of(payload) for payload in dict.fromkeys(cells)}
    return pa.array([texts[payload] for payload in cells], type=pa.string())


def _published_json_texts(
    payloads: "pa.ChunkedArray",
    selections: "pa.ChunkedArray",
    column_labels: "pa.ChunkedArray",
    table_labels: "pa.ChunkedArray",
) -> "pa.Array":
    """`published_json_text` over one batch, as DuckDB calls it.

    Args:
        payloads: The batch's cells.
        selections: The `keep` / `round` pair as JSON text, the same in each row;
            under `unreadable_as`, the text given for a payload that cannot be
            read.
        column_labels: The column name, the same in each row.
        table_labels: The table or stream name, the same in each row.

    Returns:
        One text per cell.

    Raises:
        ValueError: As `published_json_text`, without `unreadable_as`.
    """
    if len(payloads) == 0:  # a batch of NULLs: there is no first row to read
        return _map_payloads(payloads, str)
    selection = json.loads(selections[0].as_py())
    keep = None if selection["keep"] is None else frozenset(selection["keep"])
    text_of: Callable[..., str] = published_json_text
    if "unreadable_as" in selection:
        text_of = partial(_published_json_text_or, selection["unreadable_as"])
    return _map_payloads(
        payloads,
        partial(
            text_of,
            keep=keep,
            digits=selection["round"],
            column_label=column_labels[0].as_py(),
            table_label=table_labels[0].as_py(),
        ),
    )


def _kept_json_texts(
    payloads: "pa.ChunkedArray", keeps: "pa.ChunkedArray"
) -> "pa.Array":
    """`kept_json_text` over one batch, as DuckDB calls it.

    Args:
        payloads: The batch's cells.
        keeps: The kept keys as a JSON list, the same in each row.

    Returns:
        One text per cell.
    """
    if len(payloads) == 0:  # a batch of NULLs: there is no first row to read
        return _map_payloads(payloads, str)
    keep = frozenset(json.loads(keeps[0].as_py()))
    return _map_payloads(payloads, partial(kept_json_text, keep=keep))


#: Name, function and parameter count of each function `register_render_functions`
#: registers. Lambdas, because DuckDB evaluates a function's annotations and tries
#: each as a type name: slow when quoted, a NameError when not (`pa` is imported for
#: type checking only). It also counts the parameters, so no `*args`. Made once, here:
#: a database's catalog outlives the connection that registered a function but does
#: not keep the function alive, and a call to a freed one crashes the process.
_RENDER_FUNCTIONS: "tuple[tuple[str, Callable[..., pa.Array], int], ...]" = (
    (
        _JSON_KEYS_FUNCTION,
        lambda payloads, selections, column_labels, table_labels: _published_json_texts(
            payloads, selections, column_labels, table_labels
        ),
        4,
    ),
    (
        _JSON_KEPT_FUNCTION,
        lambda payloads, keeps: _kept_json_texts(payloads, keeps),
        2,
    ),
)


def register_render_functions(conn: "duckdb.DuckDBPyConnection") -> None:
    """Register the rendering and the comparison functions, batched.

    Each is a pure function of its arguments. A function the database already
    holds is not registered again: DuckDB shares one function catalog across
    every connection to a database. DuckDB takes NULL cells out of a batch
    before the call, so a batch of NULLs arrives with no rows: each function
    returns an empty result for it and reads no argument.

    Args:
        conn: The emit's connection.

    Returns:
        None.

    Raises:
        duckdb.Error: Registration fails for any reason but the function being
            held already.
    """
    import duckdb

    # The type is asked of the connection and the kind given as text: the modules
    # that name them, `duckdb.typing` and `duckdb.functional`, are gone in DuckDB
    # 1.5. `duckdb.type` would open DuckDB's default connection beside this one.
    varchar = conn.type("VARCHAR")
    whole_columns = cast("PythonUDFType", "arrow")
    for name, function, arity in _RENDER_FUNCTIONS:
        try:
            conn.create_function(
                name, function, [varchar] * arity, varchar, type=whole_columns
            )
        except duckdb.NotImplementedException as refusal:
            # What a connection says of a function it registered itself.
            if f"'{name}' is already created" not in str(refusal):
                raise
        except duckdb.CatalogException as refusal:
            # What it says of one another connection to the database registered.
            if f'"{name}" already exists' not in str(refusal):
                raise
