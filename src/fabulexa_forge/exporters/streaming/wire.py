"""The wire type of every streamed column: the one place it is decided.

A stream carries a number or a boolean where the column's declared type is one,
and text everywhere else, an instant's in the form `ts` has. The presentation
resolvers put each after-image entry's `WireType` on its `OutputEntry`; the
engine's render seam, its after-image assembly, its identity index and the
Debezium value schema all read that answer, so schema and rows agree by
construction.

Layer-direction invariant: imports derivations, config, the reader, the
mode-neutral election and the pinned encoder's value types — never the engine,
presentation, drivers, writers, or CLI.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Literal, cast

from fabulexa_forge._sql import (
    instant_family,
    is_declared_type_name,
    is_integer_type,
    is_numeric_type,
    render_wire_instant_expr,
)
from fabulexa_forge.anchor import is_counted
from fabulexa_forge.config.models import (
    BoolParseElection,
    DecimalElection,
    DurationElection,
    InstantElection,
)
from fabulexa_forge.derivations.properties import printed_value_sql
from fabulexa_forge.exporters.election import surface_type
from fabulexa_forge.exporters.streaming.encoding import ExactNumber
from fabulexa_forge.reader.errors import SidecarStructureError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fabulexa_forge.anchor import TemporalRender
    from fabulexa_forge.config.models import KeySurface, StreamRenderElection
    from fabulexa_forge.exporters.election import Election
    from fabulexa_forge.exporters.streaming.encoding import WireValue
    from fabulexa_forge.reader.sidecar import Sidecar

ConnectType = Literal[
    "int8", "int16", "int32", "int64", "float32", "float64", "boolean", "string"
]
"""A Kafka Connect primitive type, as the value schema names it."""


@dataclass(frozen=True)
class WireType:
    """How one after-image or key column reaches the wire."""

    json: Literal["integer", "number", "exact", "boolean", "string"]
    """The JSON token: an integer, a float, an exact decimal (ExactNumber),
    true/false, or a string."""
    connect: ConnectType
    """The Debezium value schema's field type."""
    read_as: str | None
    """The DuckDB type the column's codec text is read back as at the render
    seam (`typed_cell_sql`), or None when the cell passes as it is."""


STRING_WIRE = WireType(json="string", connect="string", read_as=None)
"""Text that passes as it is."""

_COUNTED_WIRE = WireType(json="integer", connect="int64", read_as="BIGINT")
"""An instant as a whole number: epoch time, or the raw count."""

#: The integer types with a Connect type that holds them. The wider ones
#: (UBIGINT, HUGEINT, UHUGEINT) have none and stay strings.
_INTEGER_CONNECT: "dict[str, ConnectType]" = {
    "TINYINT": "int8",
    "SMALLINT": "int16",
    "INTEGER": "int32",
    "BIGINT": "int64",
    "UTINYINT": "int16",
    "USMALLINT": "int32",
    "UINTEGER": "int64",
}

_FLOAT_CONNECT: "dict[str, ConnectType]" = {
    "FLOAT": "float32",
    "REAL": "float32",
    "DOUBLE": "float64",
}


def wire_type_for_declared(sql_type: str) -> WireType:
    """The wire type of a column of a producer-declared type.

    Args:
        sql_type: The column's declared type from the bundle's sidecar.

    Returns:
        Its wire type; every type outside the numeric and boolean families is a
        string, and so are the integer types wider than 64 signed bits. A
        temporal type (`instant_family`) is a string that is read back, to be
        printed in the wire's form.

    Raises:
        SidecarStructureError: `sql_type` is not a type name
            (`is_declared_type_name`).
    """
    if not is_declared_type_name(sql_type):
        raise SidecarStructureError(
            f"declared column type {sql_type!r} is not a DuckDB type name"
        )
    upper = sql_type.upper()
    if upper == "BOOLEAN":
        return WireType(json="boolean", connect="boolean", read_as=sql_type)
    if upper in _INTEGER_CONNECT:
        return WireType(
            json="integer", connect=_INTEGER_CONNECT[upper], read_as=sql_type
        )
    if upper in _FLOAT_CONNECT:
        return WireType(json="number", connect=_FLOAT_CONNECT[upper], read_as=sql_type)
    if is_numeric_type(sql_type) and not is_integer_type(sql_type):
        return WireType(json="exact", connect="float64", read_as=sql_type)
    if instant_family(sql_type) is not None:
        return WireType(json="string", connect="string", read_as=sql_type)
    return STRING_WIRE


def wire_type_for_election(
    election: "StreamRenderElection | TemporalRender",
    declared_type: str,
) -> WireType:
    """The wire type of an elected column: `decimal` exact; `duration` an
    integer; `bool_parse` a boolean; an `instant` and the creation instant's bare
    rendering an integer where they are counted (epoch time, the raw count) and a
    string elsewhere; `json_keys` a string.

    `read_as` is the election's source type: what the column's text is read as
    before the election renders it.

    Args:
        election: The stream's render entry for the column.
        declared_type: The column's declared type, which a `duration` is read
            as: it takes any integer type, every other election one alone.

    Returns:
        The elected column's wire type.
    """
    if isinstance(election, DecimalElection):
        return WireType(json="exact", connect="float64", read_as="DOUBLE")
    if isinstance(election, DurationElection):
        return WireType(json="integer", connect="int64", read_as=declared_type)
    if isinstance(election, BoolParseElection):
        return WireType(json="boolean", connect="boolean", read_as="VARCHAR")
    if isinstance(election, InstantElection):
        if is_counted(election.instant):
            return _COUNTED_WIRE
        return WireType(json="string", connect="string", read_as="BIGINT")
    if isinstance(election, str) and is_counted(election):
        return _COUNTED_WIRE
    return STRING_WIRE


def wire_type_for_surface(
    sidecar: "Sidecar", kind: str, surface: "KeySurface"
) -> WireType:
    """The wire type of a kind's elected or published identity surface.

    Args:
        sidecar: The bundle's sidecar.
        kind: The kind whose surface renders.
        surface: `record_id`, `record_index` or `presentation_id`.

    Returns:
        The surface column's declared type's wire type.

    Raises:
        SidecarStructureError: A `presentation_id` type is not a type name.
    """
    return wire_type_for_declared(surface_type(sidecar, kind, surface))


def wire_type_for_targets(
    sidecar: "Sidecar", kinds: "Sequence[str]", election: "Election | None"
) -> WireType:
    """The wire type of a reference id that renders a target kind's elected
    surface.

    Args:
        sidecar: The bundle's sidecar.
        kinds: The kinds the reference may name (one for a fixed reference; the
            declared set for an any-kind reference or a membership member). A
            kind with no records table carries no election and renders its
            record_id.
        election: The config's key election; None elects `record_id` for every
            kind.

    Returns:
        The one wire type every named kind's surface has; a string when they
        differ or no kind is named.

    Raises:
        SidecarStructureError: A `presentation_id` type is not a type name.
    """
    if election is None:
        return STRING_WIRE
    known_kinds = frozenset(sidecar.record_kinds())
    wires = {
        wire_type_for_surface(sidecar, kind, election.surface_for(kind))
        if kind in known_kinds
        else STRING_WIRE
        for kind in kinds
    }
    return wires.pop() if len(wires) == 1 else STRING_WIRE


def typed_cell_sql(text_expr: str, wire: WireType) -> str:
    """A codec text read back as the cell `encode_wire_value` takes.

    A FLOAT is fetched as the DOUBLE of its own text: Python widens a fetched
    FLOAT, and the widened value prints digits the FLOAT does not have. An
    instant is fetched as its text in the wire's form
    (`render_wire_instant_expr`).

    Args:
        text_expr: SQL of the codec text (VARCHAR).
        wire: The column's wire type.

    Returns:
        `text_expr` when `wire.read_as` is None; else the typed value, or an
        instant's text, NULL where the type cannot read the text.

    Raises:
        SidecarStructureError: `wire.read_as` is not a type name.
    """
    if wire.read_as is None:
        return text_expr
    typed = printed_value_sql(text_expr, wire.read_as)
    if instant_family(wire.read_as) is not None:
        return render_wire_instant_expr(typed, wire.read_as)
    if wire.connect == "float32":
        return f"CAST(CAST({typed} AS VARCHAR) AS DOUBLE)"
    return typed


def encode_wire_value(
    value: object, sent_as_text: str | None, wire: WireType
) -> "WireValue":
    """One fetched cell as its JSON value.

    Args:
        value: The cell as the render seam or `typed_cell_sql` yields it (int,
            float, Decimal, bool, str), or None.
        sent_as_text: The cell's companion: the text the field's type cannot
            carry, or None.
        wire: The column's wire type.

    Returns:
        `sent_as_text` when it is not None; else None for None; an int; a
        float, or the strings 'NaN' / 'Infinity' / '-Infinity' for a non-finite
        float; an ExactNumber whose text is the Decimal's fixed-point text
        (`format(d, 'f')`, equal to DuckDB's `CAST(d AS VARCHAR)`); a bool; or
        the str.
    """
    if sent_as_text is not None:
        return sent_as_text
    if value is None:
        return None
    if wire.json == "exact":
        return ExactNumber(format(cast(Decimal, value), "f"))
    if wire.json == "number":
        number = cast(float, value)
        if math.isnan(number):
            return "NaN"
        if math.isinf(number):
            return "Infinity" if number > 0 else "-Infinity"
        return number
    return cast("int | bool | str", value)


def wire_value_text(value: "WireValue") -> str | None:
    """A wire value as the text a string field carries.

    Read where a reference may name kinds whose surfaces differ in type: the
    field is a string, whichever kind the row names.

    Args:
        value: A wire value, or None.

    Returns:
        The value's JSON token, a string's own text, or None for None.
    """
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, ExactNumber):
        return value.text
    if isinstance(value, bool):
        return "true" if value else "false"
    return repr(value)
