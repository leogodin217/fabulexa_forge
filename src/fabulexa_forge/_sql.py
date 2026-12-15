"""Shared SQL-string utilities used across reader, derivation, exporter, and
corrupter layers."""

from __future__ import annotations

import json
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import TYPE_CHECKING, Literal, cast

if TYPE_CHECKING:
    from collections.abc import Mapping

    import duckdb

    from fabulexa_forge.config.models import PredicateValue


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
        width: The number of output columns the SELECT projects.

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
    with duckdb.connect(":memory:") as conn:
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


def date_parse_expr(
    qualified_source: str,
    date_format: str,
    column_label: str,
    table_label: str,
) -> str:
    """The bare (unaliased) expression of the declared-parse renderer.

    Byte-identical to the `CASE` expression `render_date_parse_expr` aliases
    today — the loud non-matching-cell guard naming both labels included;
    that function becomes this expression wrapped in `AS "<out_name>"`.

    Args:
        qualified_source: The fully table-qualified VARCHAR source SQL.
        date_format: The validated declared parse format.
        column_label: The source column name interpolated into the guard.
        table_label: The output table name interpolated into the guard.

    Returns:
        A SQL expression of the format's denoted type (no alias).
    """
    denoted_type = date_parse_denoted_type(date_format)
    strptime_format = date_format.replace("%g", "%f")
    format_literal = sql_literal(strptime_format)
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
) -> str:
    """Render the SQL SELECT fragment reinterpreting a VARCHAR column as its
    format-denoted temporal type under an author-declared format.

    Lives in the shared SQL utilities — every mode renders a declared parse
    through this one function. The output type is the format's denoted type
    (date_parse_denoted_type). NULL source values yield NULL of that type.
    A non-NULL value not matching the format fails the export loudly at
    query time, naming table_label, column_label, and the offending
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

    Returns:
        A SQL SELECT-list expression fragment ending in `AS "<out_name>"`,
        typed as the format's denoted type.
    """
    parsed = date_parse_expr(qualified_source, date_format, column_label, table_label)
    return f'{parsed} AS "{out_name}"'


# ---------------------------------------------------------------------------
# Pinned temporal text forms (writers.md § Temporal text forms) — the one
# SQL spelling of each elected temporal type's text, shared by every codec
# site that carries a rendered temporal value as a string (the event log's
# `changes` entries, a stream's after-image entries).
# ---------------------------------------------------------------------------


INSTANT_DENOTED_TYPE: "dict[str, str]" = {
    "date": "DATE",
    "time": "TIME",
    "timestamp": "TIMESTAMP",
    "timestamptz": "TIMESTAMPTZ",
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
            expression.
        denoted_type: Which of the four `typed_expr` carries.
        zone: The anchor's IANA zone key — required (and used) only for
            `'TIMESTAMPTZ'`; `date_parse` never denotes it.

    Returns:
        A VARCHAR SQL expression, the pinned text form.
    """
    if denoted_type == "DATE":
        return _pinned_date_text_sql(typed_expr)
    if denoted_type == "TIME":
        return _pinned_time_text_sql(typed_expr)
    if denoted_type == "TIMESTAMPTZ":
        assert zone is not None, "a TIMESTAMPTZ pin requires the anchor zone"
        return _pinned_timestamptz_text_sql(typed_expr, zone)
    return _pinned_naive_timestamp_text_sql(typed_expr)


# ---------------------------------------------------------------------------
# Value rendering elections: decimal + json_precision authorities
# ---------------------------------------------------------------------------


def render_decimal_expr(
    source_expr: str,
    precision: int,
    scale: int,
    column_label: str,
    table_label: str,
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

    Returns:
        A SQL expression yielding DECIMAL(precision, scale); NULL in, NULL
        out; ties away from zero; raises the enriched conversion error in
        SQL on overflow, NaN, or infinity, naming table, column, and the
        offending value.
    """
    decimal_type = f"DECIMAL({precision},{scale})"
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


def render_json_precision_expr(
    source_expr: str,
    leaves: "Mapping[str, int]",
    column_label: str,
    table_label: str,
) -> str:
    """Compile the json_precision election to its SQL expression — a call to
    the registered scalar (forge_json_precision), the one JSON-leaf
    rendering authority every mode composes. Returns a bare expression (no
    alias). The leaf map and the two attribution labels are spliced as
    constant arguments of the call.

    Args:
        source_expr: SQL expression producing the VARCHAR JSON payload.
        leaves: Top-level key -> fraction digits, non-empty.
        column_label: The column name for guard attribution.
        table_label: The output table name for guard attribution.

    Returns:
        A SQL expression yielding the scalar's result: the payload with
        declared leaves rounded in place, all other bytes preserved; NULL
        in, NULL out.
    """
    leaves_literal = sql_literal(json.dumps(dict(leaves)))
    column_literal = sql_literal(column_label)
    table_literal = sql_literal(table_label)
    return (
        f"forge_json_precision({source_expr}, {leaves_literal},"
        f" {column_literal}, {table_literal})"
    )


def _json_precision_payload_error(
    table_label: str, column_label: str, value: str
) -> ValueError:
    """Build the guard error for a non-NULL payload that is not a valid JSON
    object (unparseable, or a valid JSON value of a non-object shape).
    """
    return ValueError(
        f"column '{column_label}' on '{table_label}': json_precision requires"
        f" a JSON object payload (value: {value})"
    )


def _json_precision_key_error(
    table_label: str, column_label: str, key: str, reason: str, value: str
) -> ValueError:
    """Build the guard error for one declared leaf key's failure (duplicate
    top-level key, or a non-numeric, non-null value).
    """
    return ValueError(
        f"column '{column_label}' on '{table_label}': json_precision key"
        f" '{key}': {reason} (value: {value})"
    )


def _reject_json_constant(constant: str) -> float:
    """Reject the non-standard NaN/Infinity/-Infinity tokens Python's json
    module accepts by default — the json_precision election requires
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


def _scan_top_level_pairs(
    payload: str, column_label: str, table_label: str
) -> list[tuple[str, int, int, object]]:
    """Parse `payload` as strict JSON, requiring a top-level object, and
    return each top-level key's (key, value_start, value_end, decoded_value)
    in document order — duplicate keys included as separate entries, left
    for the caller to police against the declared leaf map.

    `value_start`/`value_end` bound the value's exact source text, so a
    caller can replace it in place without disturbing surrounding bytes.

    Args:
        payload: The JSON document text (already known non-None).
        column_label: The column name for guard attribution.
        table_label: The output table name for guard attribution.

    Returns:
        The top-level pairs in document order (empty for `{}`).

    Raises:
        ValueError: `payload` is not valid JSON, or its top-level value is
            not a JSON object.
    """
    decoder = json.JSONDecoder(parse_constant=_reject_json_constant)
    start = _skip_json_whitespace(payload, 0)
    try:
        top_value, end = decoder.raw_decode(payload, start)
    except ValueError as exc:
        raise _json_precision_payload_error(table_label, column_label, payload) from exc
    if _skip_json_whitespace(payload, end) != len(payload):
        raise _json_precision_payload_error(table_label, column_label, payload)
    if not isinstance(top_value, dict):
        raise _json_precision_payload_error(table_label, column_label, payload)

    index = _skip_json_whitespace(payload, start + 1)
    pairs: list[tuple[str, int, int, object]] = []
    if payload[index] == "}":
        return pairs
    while True:
        key_value, index = decoder.raw_decode(payload, index)
        key = cast(str, key_value)
        index = _skip_json_whitespace(payload, index)
        index = _skip_json_whitespace(payload, index + 1)  # past ':'
        value_start = index
        value, index = decoder.raw_decode(payload, index)
        pairs.append((key, value_start, index, value))
        index = _skip_json_whitespace(payload, index)
        if payload[index] == ",":
            index = _skip_json_whitespace(payload, index + 1)
            continue
        break
    return pairs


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
    """
    quantized = Decimal(token).quantize(
        Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP
    )
    if quantized == 0:
        quantized = abs(quantized)
    return format(quantized, "f")


def forge_json_precision(
    payload: str | None,
    leaves_json: str,
    column_label: str,
    table_label: str,
) -> str | None:
    """The json_precision scalar — exact, byte-preserving token replacement
    over one payload. Registered on the emit's connection at open
    (register_render_functions) and invoked only by expressions
    render_json_precision_expr compiles. Python-side because the
    transformation is not expressible in SQL: RE2-class regex cannot
    distinguish a top-level key from the same name nested deeper, and JSON
    re-serialization would re-spell undeclared bytes. A pure function of
    its arguments.

    Args:
        payload: The JSON payload text, or None (SQL NULL).
        leaves_json: The declared leaf map as a compact JSON literal
            ('{"discount_pct": 2}'), spliced as a constant by the compiler.
        column_label: The column name for guard attribution, spliced as a
            constant by the compiler.
        table_label: The output table name likewise — two labels, so the
            raised message composes the guards' shared column-on-table
            shape without re-splitting a fused string.

    Returns:
        The payload with each present, numeric declared top-level leaf's
        value token replaced in place by its rounded decimal text — exact
        decimal arithmetic on the token, exactly the declared fraction
        digits, ties away from zero, plain decimal notation, unsigned when
        the rounded value is zero — all other bytes preserved; None for
        None; a leaf present as the JSON literal `null` left verbatim
        (missingness, not a contradiction).

    Raises:
        ValueError: invalid payload, non-numeric non-null declared leaf, or
            duplicate top-level key — the enriched message naming the
            table, column, and key; DuckDB surfaces it as the query's
            failure.
    """
    if payload is None:
        return None

    leaves: dict[str, int] = json.loads(leaves_json)
    pairs = _scan_top_level_pairs(payload, column_label, table_label)

    edits: list[tuple[int, int, str]] = []
    declared_seen: set[str] = set()
    for key, value_start, value_end, value in pairs:
        if key not in leaves:
            continue
        if key in declared_seen:
            raise _json_precision_key_error(
                table_label,
                column_label,
                key,
                "duplicate top-level key",
                payload[value_start:value_end],
            )
        declared_seen.add(key)

        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise _json_precision_key_error(
                table_label,
                column_label,
                key,
                "value is not numeric",
                payload[value_start:value_end],
            )
        rounded = _round_json_number_token(payload[value_start:value_end], leaves[key])
        edits.append((value_start, value_end, rounded))

    if not edits:
        return payload

    pieces: list[str] = []
    cursor = 0
    for start, end, replacement in edits:
        pieces.append(payload[cursor:start])
        pieces.append(replacement)
        cursor = end
    pieces.append(payload[cursor:])
    return "".join(pieces)


def register_render_functions(conn: "duckdb.DuckDBPyConnection") -> None:
    """Register the shared rendering scalar functions — today exactly one,
    forge_json_precision — on a connection. Called once by the reader at
    open: connection-scoped session setup, the session-zone pin's species.
    Every registered function is a pure function of its arguments, so
    registration adds nothing to the determinism statement.

    DuckDB shares one function catalog across every connection to a
    database, so a function the catalog already holds (registered by an
    earlier open of the same database in this process) is not registered
    again; being pure, the held one is the same function.

    Args:
        conn: The emit's DuckDB connection.
    """
    from duckdb.typing import VARCHAR

    held = conn.execute(
        "SELECT 1 FROM duckdb_functions() WHERE function_name = 'forge_json_precision'"
    ).fetchone()
    if held is not None:
        return
    conn.create_function(
        "forge_json_precision",
        forge_json_precision,
        [VARCHAR, VARCHAR, VARCHAR, VARCHAR],
        VARCHAR,
    )
