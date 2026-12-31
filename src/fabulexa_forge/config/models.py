"""Pydantic models for the dimensional export configuration.

All models use `extra='forbid'` to surface unknown fields at parse time.
Each model enforces its own structural constraints via `@model_validator`.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import TYPE_CHECKING, Annotated, Final, Literal, TypeAlias, get_args

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Discriminator,
    Field,
    PrivateAttr,
    Tag,
    ValidationInfo,
    field_validator,
    model_validator,
)
from typing_extensions import Self

from fabulexa_forge._sql import (
    DurationUnit,
    case_note,
    date_parse_denoted_type,
    first_alike,
    is_recognized_sql_type,
    validate_date_parse_format,
)
from fabulexa_forge.anchor import TemporalGrain, TemporalRender
from fabulexa_forge.query_text import QueryText, evaluation_order, read_query
from fabulexa_forge.written_time import (
    CELL_FORMS,
    DAY,
    UnquotedTime,
    read_base_date,
    read_length,
    read_written,
    read_zone,
)

if TYPE_CHECKING:
    from pathlib import Path

# ---------------------------------------------------------------------------
# Identifier validation (author-supplied names spliced into SQL / filenames)
# ---------------------------------------------------------------------------

SQL_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
"""What a name an author gives is held to, that of a query's result column included."""

# Kafka-convention topic name: also safe as a filename stem (no separator,
# no traversal), so a `groups` target can never escape the jsonl output dir.
_TOPIC_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")

# ---------------------------------------------------------------------------
# Key election
# ---------------------------------------------------------------------------

KeySurface = Literal["record_id", "record_index", "presentation_id"]
"""The three identity surfaces a population or FK edge may elect."""


def _check_keys_well_formed(keys: "dict[str, KeySurface] | None") -> None:
    """Shared `keys` block shape check for ExportConfig and StreamConfig.

    `keys` (when present) is non-empty. A mapping value is refused by the
    `KeySurface` literal itself. Emit-dependent checks (kind existence,
    registry declaration) are deliberately not here — the config is
    emit-independent.

    Args:
        keys: The config `keys` block, verbatim.

    Raises:
        ValueError: `keys` is an empty map.
    """
    if keys is not None and not keys:
        raise ValueError("keys: must not be empty (omit the field instead)")


def _require_sql_identifier(value: str, context: str) -> None:
    """Reject an author-supplied name that is not a plain SQL identifier.

    Names accepted here are later spliced into SQL identifiers and output
    filenames; the pattern forecloses quote break-out and path traversal at
    config load (Principle #7: invalid config errors at load time).

    Args:
        value: The author-supplied name to check.
        context: Prefix for the error message (e.g. "table 'x': name").

    Raises:
        ValueError: `value` does not match ^[A-Za-z_][A-Za-z0-9_]*$.
    """
    if not SQL_IDENTIFIER_RE.fullmatch(value):
        raise ValueError(
            f"{context} {value!r} must be a valid SQL identifier"
            " (letters, digits, underscores; not starting with a digit:"
            " ^[A-Za-z_][A-Za-z0-9_]*$)"
        )


# ---------------------------------------------------------------------------
# Temporal rendering elections: shared vocabulary + validators
# ---------------------------------------------------------------------------


def _require_render_map_valid(
    value: "Mapping[str, object] | None", field_name: str
) -> None:
    """A `render` map: when present, non-empty, with non-empty keys.

    Value-type-agnostic (`Mapping[str, object]`): shared by every `render`
    field, whether its narrow structural-shorthand-only spelling (the events
    block's own map) or the unified `RenderElection` spelling — the shape
    check is the same regardless of the value form.

    Args:
        value: The field's value, or None when absent.
        field_name: The field's dotted name, for the error message.

    Raises:
        ValueError: `value` is an empty dict, or contains an empty key.
    """
    if value is None:
        return
    if not value:
        raise ValueError(f"{field_name} must be non-empty when present")
    for key in value:
        if not key:
            raise ValueError(f"{field_name} keys must be non-empty")


# ---------------------------------------------------------------------------
# Kafka connection config (streaming sink)
# ---------------------------------------------------------------------------


class StrictBaseModel(BaseModel):
    """Base model rejecting unknown fields (extra='forbid')."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


def _whole_nanoseconds(value: object) -> object:
    """A field's length of time, or its explicit null, checked by the one reader
    (`written_time.read_length`) before Pydantic would convert it."""
    return None if value is None else read_length(value, "nanoseconds")


# ---------------------------------------------------------------------------
# Value rendering elections: the unified `render:` map's value forms
# ---------------------------------------------------------------------------


def _check_decimal_bounds(precision: int, scale: int, field_name: str) -> None:
    """1 <= precision <= 38; 0 <= scale <= precision — shared by both decimal
    spellings (the `render` map's `DecimalElection` and dimensional's
    `derived: decimal` `DecimalSpec`).

    Args:
        precision: The declared precision.
        scale: The declared scale.
        field_name: The field's dotted name, for the error message.

    Raises:
        ValueError: `precision` outside 1..38, or `scale` outside 0..precision.
    """
    if not (1 <= precision <= 38):
        raise ValueError(f"{field_name}: precision must be 1..38 (got {precision})")
    if not (0 <= scale <= precision):
        raise ValueError(
            f"{field_name}: scale must be 0..precision"
            f" (got scale={scale}, precision={precision})"
        )


class DecimalElection(StrictBaseModel):
    """Numeric precision rendering: DOUBLE source -> DECIMAL(p, s)."""

    decimal: tuple[int, int]
    """(precision, scale); 1 <= precision <= 38, 0 <= scale <= precision."""

    @model_validator(mode="after")
    def decimal_bounds(self) -> Self:
        """1 <= precision <= 38; 0 <= scale <= precision.

        Raises:
            ValueError: `precision` outside 1..38, or `scale` outside
                0..precision.
        """
        precision, scale = self.decimal
        _check_decimal_bounds(precision, scale, "decimal")
        return self


class DurationElection(StrictBaseModel):
    """A length of time in nanoseconds, published as whole units."""

    duration: DurationUnit
    """The unit; the column renders the nanoseconds divided by it, exactly."""


class BoolTexts(StrictBaseModel):
    """A column's two texts by truth value, matched exactly: case and spaces count."""

    true: str
    """The text that means TRUE, quoted: YAML reads a bare yes as a boolean.
    An empty text is a text too."""
    false: str
    """The text that means FALSE, quoted, and not the text of TRUE."""

    @model_validator(mode="before")
    @classmethod
    def boolean_keys_as_names(cls, data: object) -> object:
        """Read the keys `true` and `false` as the fields they name.

        YAML gives a bare one as a boolean and a quoted one as a string.

        Args:
            data: The raw block.

        Returns:
            The block with every boolean key as its field's name; anything but a
            mapping unchanged.

        Raises:
            ValueError: A key is written both bare and quoted.
        """
        if not isinstance(data, Mapping):
            return data
        named: dict[object, object] = {}
        for key, value in data.items():
            name = str(key).lower() if isinstance(key, bool) else key
            if name in named:
                raise ValueError(f"names {name} twice, bare and quoted")
            named[name] = value
        return named

    @field_validator("true", "false", mode="before")
    @classmethod
    def text_is_quoted(cls, value: object, info: ValidationInfo) -> object:
        """Refuse a text YAML did not read as one.

        Args:
            value: The field's raw value.
            info: The validation context, which names the field.

        Returns:
            The value unchanged.

        Raises:
            ValueError: The value is no string.
        """
        if not isinstance(value, str):
            raise ValueError(
                f"the text for {info.field_name} is read as {value!r}, not as a"
                " text: quote it (YAML reads a bare yes or no as a boolean)"
            )
        return value

    @model_validator(mode="after")
    def texts_differ(self) -> Self:
        """The two texts are not the same one.

        Raises:
            ValueError: They are equal.
        """
        if self.true == self.false:
            raise ValueError(f"true and false name the same text {self.true!r}")
        return self


class BoolParseElection(StrictBaseModel):
    """A text of two values, published as BOOLEAN."""

    bool_parse: BoolTexts
    """The text of TRUE and the text of FALSE; any other text is refused. A
    reference is refused too: its values are ids."""


class InstantElection(StrictBaseModel):
    """Payload sim-instant declaration: BIGINT ns source, rendered via the anchor through the shared instant-election vocabulary."""  # noqa: E501

    instant: TemporalRender
    """Which instant rendering the declared ns offset receives."""


class JsonKeys(StrictBaseModel):
    """Which top-level keys of a JSON column are published, and how numbers show."""

    keep: list[str] | None = None
    """Keys to publish; absent publishes every key."""
    round: dict[str, int] | None = None
    """Key -> fraction digits (0..12)."""

    @field_validator("keep", "round", mode="before")
    @classmethod
    def refuse_null_field(cls, value: object, info: ValidationInfo) -> object:
        """Refuse `keep:` or `round:` written with no value.

        Read as absent, an emptied `keep` would publish every key.

        Args:
            value: The field's raw value.
            info: The validation context, which names the field.

        Returns:
            The value unchanged.

        Raises:
            ValueError: The value is None.
        """
        if value is None:
            raise ValueError(
                f"json_keys.{info.field_name} has no value:"
                " name its keys, or remove the field"
            )
        return value

    @model_validator(mode="after")
    def json_keys_shape(self) -> Self:
        """`keep`, `round` or both; every key named once; digits 0..12.

        Raises:
            ValueError: Neither is set; `keep` or `round` is empty or has an
                empty key; `keep` repeats a key; a digits value is outside
                0..12; or `round` names a key `keep` leaves out.
        """
        if self.keep is None and self.round is None:
            raise ValueError("json_keys must set 'keep', 'round' or both")
        if self.keep is not None:
            _check_json_keys_keep(self.keep)
        if self.round is not None:
            _check_json_keys_round(self.round)
        if self.keep is not None and self.round is not None:
            for key in self.round:
                if key not in self.keep:
                    raise ValueError(
                        f"json_keys.round names {key!r}, which keep leaves out"
                    )
        return self


def _check_json_keys_keep(keep: "Sequence[str]") -> None:
    """The `keep` list is non-empty, its keys non-empty and distinct.

    Args:
        keep: The declared keys.

    Raises:
        ValueError: `keep` is empty, or has an empty or a repeated key.
    """
    if not keep:
        raise ValueError(
            "json_keys.keep must name at least one key"
            " (to publish none, leave the column out)"
        )
    seen: set[str] = set()
    for key in keep:
        if not key:
            raise ValueError(f"json_keys.keep: key {key!r} must be non-empty")
        if key in seen:
            raise ValueError(f"json_keys.keep names {key!r} more than once")
        seen.add(key)


def _check_json_keys_round(digits: "Mapping[str, int]") -> None:
    """The `round` map is non-empty, its keys non-empty, its digits 0..12.

    Args:
        digits: The declared key -> fraction digits map.

    Raises:
        ValueError: `digits` is empty, has an empty key, or a value outside
            0..12.
    """
    if not digits:
        raise ValueError("json_keys.round names no key")
    for key, count in digits.items():
        if not key:
            raise ValueError("json_keys.round: keys must be non-empty")
        if not (0 <= count <= 12):
            raise ValueError(
                f"json_keys.round: digits for key {key!r} must be 0..12 (got {count})"
            )


class JsonKeysElection(StrictBaseModel):
    """The `render`-map form (source, base, streaming)."""

    json_keys: JsonKeys
    """The keys published and the numbers rounded."""


class DateParseElection(StrictBaseModel):
    """The declared parse, relocated into the unified render map; format semantics unchanged (validated by validate_date_parse_format)."""  # noqa: E501

    date_parse: str
    """strptime-style format; shared format rules."""

    @model_validator(mode="after")
    def format_valid(self) -> Self:
        """`date_parse` denotes a complete date, a complete time, or both.

        Raises:
            ValueError: The format is empty, uses a directive outside the
                closed set, violates a pairing rule, duplicates a temporal
                field, or is neither date-complete nor time-complete (see
                `validate_date_parse_format`).
        """
        validate_date_parse_format(self.date_parse, "render.date_parse")
        return self


RenderElection = (
    TemporalRender
    | DateParseElection
    | InstantElection
    | DecimalElection
    | JsonKeysElection
)
"""A render-map value: a bare temporal-election literal (structural instant
shorthand) or one typed election object. Source identity -> RenderElection."""

PartialElection = DurationElection | BoolParseElection
"""An election whose source type can hold a value it cannot publish: a length
that is not a whole number of the unit, a text that is neither of the two."""

SourceRenderElection = RenderElection | PartialElection
"""A source `render`-map value, of a table or an events source: every
`RenderElection` form, and `duration` and `bool_parse`, which base does not take."""

StreamRenderElection = (
    DecimalElection | JsonKeysElection | InstantElection | PartialElection
)
"""A stream `render`-map value: the typed elections a stream admits —
`decimal`, `json_keys`, `duration`, `bool_parse`, and the payload `instant`
declaration (printed in the form the event's `ts` has). It holds no
bare structural shorthand, which `KindStream.render` admits beside it for the
creation instant alone (an event's own instant is `ts`'s separate contract),
and no `date_parse` (design doc § Streaming attach)."""


# ---------------------------------------------------------------------------
# Predicate values: every predicate surface of every mode
# ---------------------------------------------------------------------------


def _refuse_bare_null(value: object) -> object:
    """Refuse a bare null (also a key written with no value) before typing.

    Args:
        value: The raw predicate value.

    Returns:
        The value unchanged.

    Raises:
        ValueError: the value is None.
    """
    if value is None:
        raise ValueError(
            "predicate value must not be a bare null; write `[null]` to select NULL"
        )
    return value


def _reject_malformed_predicate(
    value: str | list[str | None],
) -> str | list[str | None]:
    """Reject the two malformed list shapes; say nothing about the scalar form.

    Args:
        value: A parsed positive predicate value.

    Returns:
        The value unchanged.

    Raises:
        ValueError: the value is an empty list, or a list containing a repeated
            element, two nulls included (the message names the repeated
            element).
    """
    if isinstance(value, str):
        return value
    if not value:
        raise ValueError(
            "predicate value must not be an empty list"
            " (an empty predicate selects nothing; omit the entry or the table)"
        )
    seen: set[str | None] = set()
    duplicates: list[str | None] = []
    for element in value:
        if element in seen:
            duplicates.append(element)
        seen.add(element)
    if duplicates:
        raise ValueError(
            f"predicate value list contains duplicate element(s): {duplicates}"
        )
    return value


PositiveValue: TypeAlias = Annotated[
    str | list[str | None],
    BeforeValidator(_refuse_bare_null),
    AfterValidator(_reject_malformed_predicate),
]
"""A scalar (`=`), or a non-empty, duplicate-free list of scalars and at most
one `null` (`IN`, with `OR IS NULL` when `null` is listed; `[null]` alone is
`IS NULL`). A bare `null` is refused with "write `[null]` to select NULL"."""


class NotIn(StrictBaseModel):
    """The complement of a positive predicate value (row-predicates.md)."""

    not_in: PositiveValue
    """The positive value X whose rows are excluded: `{not_in: X}` selects
    exactly the rows X does not, NULL rows included unless X lists `null`. X
    is a scalar or a non-empty duplicate-free list of scalars and at most one
    `null`; never a bare null, never another NotIn, never empty."""


def _predicate_form(value: object) -> str:
    """The `PredicateValue` union's discriminator: a mapping (or a parsed
    `NotIn`) is the complement form, anything else the positive form, so a
    malformed value is reported against the one form it was written in.

    Args:
        value: The raw or parsed predicate value.

    Returns:
        `"not_in"` or `"positive"`.
    """
    return "not_in" if isinstance(value, Mapping | NotIn) else "positive"


PredicateValue: TypeAlias = Annotated[
    Annotated[PositiveValue, Tag("positive")] | Annotated[NotIn, Tag("not_in")],
    Discriminator(_predicate_form),
]
"""Every predicate's value on every surface. A bare null (also a key written
with no value) is refused at the entry's path with "write `[null]` to select
NULL"; an empty list, a repeated element (two nulls included), `{not_in: []}`
and a nested not_in are refused at the entry's path.

The well-formedness rule rides the type, not the models: every field declared
`PredicateValue` carries it — including as the value type of a
`dict[str, PredicateValue]`, where it applies per entry."""

StateSelection: TypeAlias = dict[str, PredicateValue]
"""Lifecycle name -> the states admitted (state-selection.md). Entries AND-join. Checked
against the subject kind's lifecycles and each lifecycle's states at plan time
(check_state_selection); a mapping value is a PredicateValue, so a bare null,
an empty list, a repeated element and a nested not_in are refused at parse at
the entry's path, as on every predicate."""


class PathHop(StrictBaseModel):
    """One hop of a reference path along an any-kind reference, naming its target."""

    column: Annotated[str, Field(min_length=1)]
    """The any-kind reference column (`prop__<name>`) on the hop's current kind.
    A fixed reference column is written as a bare string instead; only an
    any-kind column takes this form, because its target kind varies per row and
    a path must say which declared target the hop follows. Non-empty."""

    kind: Annotated[str, Field(min_length=1)]
    """The kind the hop lands on; one of the column's declared `references_kinds`.
    Non-empty."""


class FkClause(StrictBaseModel):
    """A dimension foreign key resolved by a labeled-edge pathfind."""

    to: str
    """The name of the declared `role: dim` output table whose row this FK
    resolves to (e.g. `dim_patient`), not a kind name."""
    via: Literal["reference", "membership", "value"]
    """Which edge to pathfind along: a declared reference, a membership interval, or
    (`value`, history grains only) the reference the history row's own `value` names."""
    where: dict[str, PredicateValue] | None = None
    """Membership filter predicates matched against membership-table element columns."""
    member_field: str | None = None
    """Membership-table column holding the member identity to resolve."""
    property: str | None = None
    """The membership property name to join against."""
    path: list[str | PathHop] | None = None
    """Reference-edge hop chain from the grain kind to the target kind. Under
    `via: value` the chain starts with the grain's own property column (an
    any-kind one in `PathHop` form unless it is the last entry)."""
    target_key: KeySurface | None = None
    """Which identity surface to write into the FK column. Absent: inherit
    the destination dim's source kind's election (record_id when it carries
    none). Present: per-edge override, gated identically over the same
    kind."""
    as_of: str | None = None
    """For a point-in-time membership FK, the grain column holding the
    firing time T at which membership is resolved."""
    member_path: list[str | PathHop] | None = None
    """The reference-hop chain from the grain kind to the member identity,
    resolved as of T."""

    @model_validator(mode="after")
    def membership_fk_shape(self) -> Self:
        """Membership-only fields forbidden on a reference or value fk.

        `path` is forbidden on membership fk.
        `as_of`/`member_path` are forbidden on via='reference' and via='value'.
        `member_path` requires `as_of`.
        """
        if self.via != "membership":
            membership_fields = []
            if self.where is not None:
                membership_fields.append("where")
            if self.member_field is not None:
                membership_fields.append("member_field")
            if self.property is not None:
                membership_fields.append("property")
            if self.as_of is not None:
                membership_fields.append("as_of")
            if self.member_path is not None:
                membership_fields.append("member_path")
            if membership_fields:
                raise ValueError(
                    f"fk with via='{self.via}' may not set membership fields: "
                    f"{membership_fields}"
                )
        if self.via == "membership":
            if self.path is not None:
                raise ValueError(
                    "fk with via='membership' may not set 'path'"
                    " (path is only for via='reference' and via='value')"
                )
            if self.member_path is not None and self.as_of is None:
                raise ValueError(
                    "fk with 'member_path' requires 'as_of'"
                    " (point-in-time membership FK must name the firing-time column)"
                )
            if self.as_of is not None and self.member_path is None:
                raise ValueError(
                    "fk with 'as_of' requires 'member_path'"
                    " (point-in-time membership FK must name the reference path"
                    " to the member identity)"
                )
        return self


class OrdinalSpec(StrictBaseModel):
    """A ROW_NUMBER ordinal over a partition, with a deterministic tie-break."""

    partition_by: str
    """The output column name used to define the partition window."""
    order_by: str
    """The output column name that determines row order within each partition."""


class ValueMapSpec(StrictBaseModel):
    """A value substitution map over a source column; unmapped values -> NULL."""

    from_: str = Field(alias="from")
    """The base-layer source column whose values are substituted."""
    map: dict[str, int | float | str]
    """Key-to-value substitution table; source values not present here become NULL."""

    @model_validator(mode="after")
    def non_empty_collections(self) -> Self:
        """map in a value_map is non-empty."""
        if not self.map:
            raise ValueError("value_map.map must not be empty")
        return self


class TimestampSpec(StrictBaseModel):
    """A sim_time source column rendered as an elected wallclock type via the anchor."""

    source: str
    """The instant to render: a sim-time column, a `prop__<p>` of the grain, a
    history grain's `value`, or a membership's `elem__<f>`."""
    as_: TemporalRender | None = Field(None, alias="as")
    """The instant rendering election. Absent (`None`) means the
    mode-definitional default `timestamp` rendering — absence detection, not
    an invented value. Any set value, `timestamp` included, is an explicit
    election and makes the column anchor-required (business rule), but for
    `nanoseconds_from_start`, the raw count."""


class ScdWindowSpec(StrictBaseModel):
    """An SCD-2 validity bound with an instant-rendering election."""

    bound: Literal["valid_from", "valid_to"]
    """Which validity bound this column carries."""
    as_: TemporalRender = Field(alias="as")
    """The instant rendering election — required. The object form exists to
    elect (a bound-only object would duplicate the bare-literal shorthand),
    so every object form is an explicit election with the same anchor
    semantics as an explicit TimestampSpec election."""


def scd_window_bound(
    scd_window: "Literal['valid_from', 'valid_to'] | ScdWindowSpec | None",
) -> "Literal['valid_from', 'valid_to'] | None":
    """The validity bound of a `DerivedSpec.scd_window` field value.

    The bare-literal shorthand and the object form carry the bound
    differently; every reader of the field's bound goes through this one
    function rather than re-deriving it.

    Args:
        scd_window: A `DerivedSpec.scd_window` field value.

    Returns:
        The bound, or None when `scd_window` is None.
    """
    if scd_window is None:
        return None
    if isinstance(scd_window, ScdWindowSpec):
        return scd_window.bound
    return scd_window


def scd_window_render(
    scd_window: "Literal['valid_from', 'valid_to'] | ScdWindowSpec",
) -> TemporalRender:
    """The instant-rendering election of a set `DerivedSpec.scd_window` value.

    The bare-literal shorthand carries no election — the mode-definitional
    default `timestamp` rendering (absence detection, not an invented value).

    Args:
        scd_window: A set (non-None) `DerivedSpec.scd_window` field value.

    Returns:
        The object form's `as_`, or `timestamp` for the bare literal.
    """
    if isinstance(scd_window, ScdWindowSpec):
        return scd_window.as_
    return "timestamp"


def timestamp_render(spec: TimestampSpec) -> TemporalRender:
    """The instant-rendering election of a `TimestampSpec`.

    Absence (`as_ is None`) means the mode-definitional default `timestamp`
    rendering — absence detection, not an invented value.

    Args:
        spec: A `TimestampSpec` field value.

    Returns:
        `spec.as_`, or `timestamp` when unset.
    """
    return spec.as_ if spec.as_ is not None else "timestamp"


class DateParseSpec(StrictBaseModel):
    """A declared reinterpretation of a VARCHAR source column as its format-denoted temporal type (DATE, TIME, or naive TIMESTAMP)."""  # noqa: E501

    from_: str = Field(alias="from")
    """The VARCHAR source column holding temporal strings (sidecar-validated)."""
    format: str
    """The author-declared parse format (closed strptime-directive set; see
    validate_date_parse_format). Must denote a complete date, a complete
    time, or both; validated at load time, never defaulted. The format is
    the election — the denoted type is derived from it, never declared
    separately."""

    @model_validator(mode="after")
    def format_denotes_a_temporal(self) -> Self:
        """`from_` is non-empty; `format` denotes a complete temporal value.

        Raises:
            ValueError: `from_` is empty, or `format` is empty, uses a
                directive outside the closed set, violates a pairing rule
                (%I⇔%p, %M needs an hour, %S needs %M, %f/%g need %S),
                duplicates a temporal field (a repeated directive, or two
                alternative forms of one field), or is neither
                date-complete nor time-complete.
        """
        _require_nonempty_str(self.from_, "date_parse.from")
        validate_date_parse_format(self.format, "date_parse.format")
        return self


class DateRefSpec(StrictBaseModel):
    """A `yyyymmdd` key into `dim_date`, from an instant, a parsed date string, or an SCD-2 version-window bound."""  # noqa: E501

    source: str | None = None
    """Instant shape: the sim_time source column, rendered to its local
    date in the anchor zone — the same availability as `TimestampSpec.source`."""
    from_: str | None = Field(default=None, alias="from")
    """Parse shape: the VARCHAR source column holding date strings."""
    format: str | None = None
    """Parse shape: the declared parse format (closed strptime-directive set,
    see validate_date_parse_format); must be date-complete. Present iff `from_`."""
    scd_window: Literal["valid_from", "valid_to"] | None = None
    """Bound shape: the SCD-2 version-window bound, rendered to its local
    date in the anchor zone — exactly `derived: scd_window: {bound, as: date}`.
    Bare literal only: the `date` election is implied. Legal only on an
    `scd: type2` table (business rule DateRefWindowBoundRequiresScd2)."""

    @model_validator(mode="after")
    def exactly_one_shape(self) -> Self:
        """Exactly one of `source` / `from_` / `scd_window` is set; `format`
        iff `from_`; a set `source` / `from_` is non-empty; `format` denotes
        a date.

        Date-completeness is read through the one denotation authority:
        `validate_date_parse_format(format, "date_ref.format")` then
        `date_parse_denoted_type(format) in ("DATE", "TIMESTAMP")` — a
        `TIME` denotation (time-only format) is refused.

        Raises:
            ValueError: Zero or more than one shape set (message: "date_ref:
                set exactly one of 'source' / 'from' / 'scd_window'" followed
                by the three values); `format` without `from_` or `from_`
                without `format`; an empty column name; a `format` that is
                not date-complete (time-only) or that fails the
                declared-parse directive rules.
        """
        source_set = self.source is not None
        from_set = self.from_ is not None
        scd_window_set = self.scd_window is not None
        if sum((source_set, from_set, scd_window_set)) != 1:
            raise ValueError(
                "date_ref: set exactly one of 'source' / 'from' / 'scd_window'"
                f" (got source={self.source!r}, from={self.from_!r},"
                f" scd_window={self.scd_window!r})"
            )
        if from_set != (self.format is not None):
            raise ValueError(
                "date_ref.format is required iff 'from' is set"
                f" (from={self.from_!r}, format={self.format!r})"
            )
        if self.source is not None:
            _require_nonempty_str(self.source, "date_ref.source")
        if self.from_ is not None:
            _require_nonempty_str(self.from_, "date_ref.from")
        if self.format is not None:
            validate_date_parse_format(self.format, "date_ref.format")
            denoted = date_parse_denoted_type(self.format)
            if denoted not in ("DATE", "TIMESTAMP"):
                raise ValueError(
                    f"date_ref.format {self.format!r} denotes {denoted},"
                    " not a date (a time-only format is not date-complete)"
                )
        return self


class DecimalSpec(StrictBaseModel):
    """Dimensional derived spelling of the decimal election."""

    from_: str = Field(alias="from")
    """The grain-surface source column (DOUBLE payload column)."""
    as_: tuple[int, int] = Field(alias="as")
    """(precision, scale), same bounds as DecimalElection."""

    @model_validator(mode="after")
    def decimal_bounds(self) -> Self:
        """1 <= precision <= 38; 0 <= scale <= precision.

        Raises:
            ValueError: `precision` outside 1..38, or `scale` outside
                0..precision.
        """
        precision, scale = self.as_
        _check_decimal_bounds(precision, scale, "derived.decimal")
        return self


class DurationSpec(StrictBaseModel):
    """Dimensional derived spelling of the duration election."""

    from_: str = Field(alias="from")
    """The grain-surface source column (an integer payload column of nanoseconds)."""
    unit: DurationUnit
    """The unit; the column renders the nanoseconds divided by it, exactly."""


class BoolParseSpec(StrictBaseModel):
    """Dimensional derived spelling of the bool_parse election."""

    from_: str = Field(alias="from")
    """The grain-surface source column (a VARCHAR payload column of two texts)."""
    texts: BoolTexts
    """The text of TRUE and the text of FALSE; any other text is refused."""


class JsonKeysSpec(JsonKeys):
    """The dimensional `derived` form."""

    from_: str = Field(alias="from")
    """The grain-surface source column (a VARCHAR column of JSON objects)."""


class ElapsedSpec(StrictBaseModel):
    """A cross-row elapsed time-delta between two correlated events."""

    correlate_on: str
    """The source-table column (a base column such as `record_id`, not an output
    column name) that links this row to its counterpart event row."""
    other_where: dict[str, PredicateValue]
    """Predicate identifying the counterpart event row(s); the earliest
    matching interval start per correlation key is the one correlated."""
    start_source: str
    """The sim_time column on the counterpart row marking the interval start;
    a column of a type that is not numeric is refused at load."""
    end_source: str
    """The sim_time column on this row marking the interval end; a
    column of a type that is not numeric is refused at load."""
    unit: Literal["minutes", "seconds", "hours"] | None = None
    """Numeric rendering: the delta divided to this unit (DOUBLE). Exclusive
    with `as_`; exactly one of the two is required (exactly_one_rendering)."""
    as_: Literal["interval"] | None = Field(None, alias="as")
    """Typed rendering: the delta as an INTERVAL. Exclusive with `unit`."""

    @model_validator(mode="after")
    def other_where_non_empty(self) -> Self:
        """`other_where` names at least one predicate entry.

        The grammar's one required predicate mapping: an empty mapping renders
        no condition at all — a degenerate correlation the elapsed subquery
        cannot express. (The optional mappings have a meaning when empty —
        select all rows — that `other_where` does not.)

        Raises:
            ValueError: `other_where` is empty.
        """
        if not self.other_where:
            raise ValueError(
                "elapsed.other_where must name at least one predicate entry"
                " (an empty mapping renders no condition at all)"
            )
        return self

    @model_validator(mode="after")
    def exactly_one_rendering(self) -> Self:
        """Exactly one of `unit` / `as_` is set.

        Omitting both is an error (no default rendering is invented);
        setting both is an error (the elections contradict).

        Raises:
            ValueError: Neither or both of `unit` / `as_` is set.
        """
        if (self.unit is None) == (self.as_ is None):
            raise ValueError(
                "elapsed must set exactly one of 'unit' / 'as'"
                f" (got unit={self.unit!r}, as={self.as_!r})"
            )
        return self


class DerivedSpec(StrictBaseModel):
    """A computed column; exactly one of the ten derivation kinds is set."""

    ordinal: OrdinalSpec | None = None
    """Assigns a ROW_NUMBER within a partition ordered by a named column."""
    value_map: ValueMapSpec | None = None
    """Substitutes source values via a lookup table; unmapped values become NULL."""
    timestamp: TimestampSpec | None = None
    """Converts a sim_time source column to an elected wallclock type via the anchor."""
    scd_window: Literal["valid_from", "valid_to"] | ScdWindowSpec | None = None
    """Bare literal (shorthand, default rendering) or the object form
    carrying an instant-rendering election."""
    elapsed: ElapsedSpec | None = None
    """Computes a cross-row time delta between two correlated events."""
    date_parse: DateParseSpec | None = None
    """Declared VARCHAR->DATE reinterpretation of a source column."""
    decimal: DecimalSpec | None = None
    """Numeric precision rendering of a DOUBLE grain-surface column."""
    json_keys: JsonKeysSpec | None = None
    """Key selection and rounding of a VARCHAR JSON grain-surface column."""
    duration: DurationSpec | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    """Whole-unit rendering of an integer grain-surface column of nanoseconds.
    Absent = left out of the config's dump."""
    bool_parse: BoolParseSpec | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    """BOOLEAN rendering of a VARCHAR grain-surface column of two texts.
    Absent = left out of the config's dump."""

    @model_validator(mode="after")
    def exactly_one_derived(self) -> Self:
        """A DerivedSpec sets exactly one derived kind.

        Exactly one of ordinal/value_map/timestamp/scd_window/elapsed/
        date_parse/decimal/json_keys/duration/bool_parse must be set.
        """
        set_fields = [
            f
            for f, v in [
                ("ordinal", self.ordinal),
                ("value_map", self.value_map),
                ("timestamp", self.timestamp),
                ("scd_window", self.scd_window),
                ("elapsed", self.elapsed),
                ("date_parse", self.date_parse),
                ("decimal", self.decimal),
                ("json_keys", self.json_keys),
                ("duration", self.duration),
                ("bool_parse", self.bool_parse),
            ]
            if v is not None
        ]
        if len(set_fields) != 1:
            raise ValueError(
                "DerivedSpec must set exactly one of"
                " ordinal/value_map/timestamp/scd_window/elapsed/date_parse/"
                "decimal/json_keys/duration/bool_parse; "
                f"got {len(set_fields)}: {set_fields}"
            )
        return self


class LookupClause(StrictBaseModel):
    """Enriches a row with a type-1 scalar property of a related (or its own) record."""

    property: str
    """The property name to project (resolves to prop__<property> on the
    terminal kind)."""
    to: str | None = None
    """The terminal kind to reach via reference-edge pathfind; omit for a self-join."""
    path: list[str | PathHop] | None = None
    """Reference-edge hop chain from the grain kind to the terminal kind."""
    as_: TemporalRender | None = Field(
        None, alias="as", exclude_if=lambda value: value is None
    )
    """The format of a looked-up instant. Absent: the value as it is, which a
    property the sidecar marks a moment refuses. Left out of a dump when
    absent, so a manifest says nothing of it."""

    @model_validator(mode="after")
    def path_requires_to(self) -> Self:
        """`path` is meaningful only for a multi-hop lookup.

        Raises:
            ValueError: `path` is set while `to` is None (a zero-hop self lookup
                has no hops to hint).
        """
        if self.path is not None and self.to is None:
            raise ValueError(
                "lookup 'path' requires 'to' to be set"
                " (path is only meaningful for a multi-hop lookup)"
            )
        return self


class ColumnDecl(StrictBaseModel):
    """One output column declaration with exactly one source mode."""

    name: str
    from_: str | None = Field(default=None, alias="from")
    """The base-layer column to project directly into this output column."""
    fk: FkClause | None = None
    """Resolves a dimension foreign key via labeled-edge pathfind."""
    correlation: str | None = None
    """A base-layer column whose value links rows across tables (correlation key)."""
    derived: DerivedSpec | None = None
    """A computed column produced by one of the eight derivation kinds."""
    null: Literal[True] | None = None
    """Emits a NULL column — a placeholder the author intends to fill externally."""
    lookup: LookupClause | None = None
    """Enriches the row with a type-1 scalar property of a related record."""
    date_ref: DateRefSpec | None = None
    """Renders a `yyyymmdd` key into the generated `dim_date`."""
    description: str | None = None
    """Author-supplied rendered description for this output column. Replaces
    the inherited (or forge-pinned) description in the companion README and
    manifest; unit and declared-value resolution are unaffected. Absent ->
    inheritance as before. Non-empty when present."""

    @model_validator(mode="before")
    @classmethod
    def remap_yaml_null_key(cls, data: object) -> object:
        """Remap a Python-None key (from YAML bare `null:`) to the string 'null'."""
        if isinstance(data, dict) and None in data:
            data = {("null" if k is None else k): v for k, v in data.items()}
        return data

    @model_validator(mode="after")
    def exactly_one_column_mode(self) -> Self:
        """A ColumnDecl sets exactly one of
        from / fk / correlation / derived / null / lookup / date_ref.

        Delta: `date_ref` joins the set-fields list; the message's mode list
        becomes `from/fk/correlation/derived/null/lookup/date_ref`.

        Raises:
            ValueError: zero or more than one mode is set.
        """
        set_fields = [
            f
            for f, v in [
                ("from", self.from_),
                ("fk", self.fk),
                ("correlation", self.correlation),
                ("derived", self.derived),
                ("null", self.null),
                ("lookup", self.lookup),
                ("date_ref", self.date_ref),
            ]
            if v is not None
        ]
        if len(set_fields) != 1:
            raise ValueError(
                f"ColumnDecl '{self.name}' must set exactly one of"
                f" from/fk/correlation/derived/null/lookup/date_ref; "
                f"got {len(set_fields)}: {set_fields}"
            )
        return self

    @model_validator(mode="after")
    def name_is_sql_identifier(self) -> Self:
        """`name` is a plain SQL identifier (it becomes an output column name).

        Raises:
            ValueError: `name` does not match ^[A-Za-z_][A-Za-z0-9_]*$.
        """
        _require_sql_identifier(self.name, "column name")
        return self

    @model_validator(mode="after")
    def description_nonempty(self) -> Self:
        """`description`, when present, is non-empty and non-whitespace.

        Raises:
            ValueError: `description` is present and empty or whitespace-only.
        """
        _require_nonblank_str(self.description, f"column '{self.name}'.description")
        return self


#: The journey grain's `where` keys: its own row's selectable columns (dimensional.md).
JOURNEY_WHERE_KEYS: frozenset[str] = frozenset({"lifecycle", "state", "run"})


class SourceDecl(StrictBaseModel):
    """The grain source binding for one dimensional output table."""

    grain: Literal[
        "records", "history_point", "history_interval", "membership", "journey"
    ]
    """The base-layer grain that drives this table's row set."""
    kind: str
    """The base-layer kind whose table is the primary source."""
    property: str | None = None
    """The property name scoping the history or membership grain; refused on
    records and journey."""
    lifecycles: list[str] | None = None
    """Journey grain only, required there: the non-empty, duplicate-free list of
    lifecycles the journey spans (dimensional.md). Refused at parse on any other grain;
    `grain: journey` refuses `property` and a missing or empty `lifecycles`. The
    journey grain's `where` keys are `lifecycle`, `state` and `run` (any other
    key refused at parse, as on the history grains)."""
    where: dict[str, PredicateValue] | None = None
    """Row predicate over the grain's own row (row-predicates.md): records columns on
    records; `value` (the only key) on history_point and history_interval;
    element and member columns on membership; `lifecycle`, `state` and `run`
    on journey."""
    state: StateSelection | None = None
    """Records grain only: the lifecycle selector, read at the horizon
    (state-selection.md). On any other grain a set `state` is refused at parse, naming
    the grain's own predicate surface (`where` over `elem__` fields on membership;
    `where: {value: …}` on a history grain; `where: {state: …}` on journey)."""

    @field_validator("state")
    @classmethod
    def state_on_records_grain(
        cls, value: StateSelection | None, info: ValidationInfo
    ) -> StateSelection | None:
        """`state` at its own path: refused on every grain but `records`,
        naming that grain's own predicate surface; when present, non-empty
        with non-empty keys.

        Args:
            value: The parsed `state`, or None when absent.
            info: The validation context; `grain` precedes `state`.

        Returns:
            The value unchanged.

        Raises:
            ValueError: `state` is set on a non-records grain, or is
                present-but-empty, or has an empty key.
        """
        grain = info.data.get("grain")
        if value is not None and grain is not None and grain != "records":
            if grain == "membership":
                raise ValueError(_STATE_ON_MEMBERSHIP)
            where_key = "state" if grain == "journey" else "value"
            raise ValueError(
                f"`state` selects records; on grain '{grain}' select with"
                f" `where: {{{where_key}: …}}`"
            )
        _require_where_map_valid(value, "SourceDecl.state")
        return value

    @model_validator(mode="before")
    @classmethod
    def retired_fields_named(cls, data: object) -> object:
        """Refuse `filter` and `value` with the new spelling.

        Raises:
            ValueError: "`filter` is renamed: write `where: {…}`" /
                "`value` is renamed: write `where: {value: …}`".
        """
        if not isinstance(data, dict):
            return data
        if "filter" in data:
            raise ValueError("`filter` is renamed: write `where: {…}`")
        if "value" in data:
            raise ValueError("`value` is renamed: write `where: {value: …}`")
        return data

    @model_validator(mode="after")
    def source_fields_match_grain(self) -> Self:
        """`property` required on history/membership grains and forbidden on
        records and journey; `lifecycles` required (non-empty, no name twice)
        on journey and forbidden elsewhere; on a history grain `where` has
        exactly the key `value`, on journey only the keys `lifecycle`, `state`
        and `run`.

        Raises:
            ValueError: `property` or `lifecycles` is missing / present
                against the grain, `lifecycles` is empty or repeats a name, or
                a history or journey grain's `where` names a key its row lacks.
        """
        if self.grain == "journey":
            self._check_journey_fields()
        elif self.lifecycles is not None:
            raise ValueError(
                f"source with grain='{self.grain}' does not take 'lifecycles'"
            )
        if self.grain in ("records", "journey"):
            if self.property is not None:
                raise ValueError(
                    f"source with grain='{self.grain}' does not take 'property'"
                )
        elif self.property is None:
            raise ValueError(f"source with grain='{self.grain}' requires 'property'")
        if (
            self.grain in ("history_point", "history_interval")
            and self.where is not None
            and set(self.where) != {"value"}
        ):
            raise ValueError(
                f"'where' on grain='{self.grain}' takes exactly the key"
                f" 'value'; got {sorted(self.where)}"
            )
        return self

    def _check_journey_fields(self) -> None:
        """The journey grain's own parse rules (dimensional.md).

        Raises:
            ValueError: `lifecycles` is missing, empty or repeats a name, or
                `where` names a key other than `lifecycle`, `state`, `run`.
        """
        if not self.lifecycles:
            raise ValueError(
                "source with grain='journey' requires a non-empty 'lifecycles'"
            )
        repeated = sorted(
            {name for name in self.lifecycles if self.lifecycles.count(name) > 1}
        )
        if repeated:
            raise ValueError(
                f"source with grain='journey': 'lifecycles' repeats {repeated}"
            )
        if self.where is not None and not set(self.where) <= JOURNEY_WHERE_KEYS:
            raise ValueError(
                "'where' on grain='journey' takes only the keys"
                f" {sorted(JOURNEY_WHERE_KEYS)}; got {sorted(self.where)}"
            )

    def history_value(self) -> PredicateValue | None:
        """The `where: {value: …}` predicate of a history grain, or None when
        the source has no `where` (every history row or interval is kept)."""
        return self.where["value"] if self.where is not None else None


class TableDecl(StrictBaseModel):
    """One output table: grain source, role, SCD class, key, and columns."""

    name: str
    role: Literal["dim", "fact"]
    """Whether this table is a dimension (dim) or a fact table."""
    scd: Literal["type1", "type2"] | None = None
    """The SCD tracking class for dim tables; absent means no SCD versioning."""
    source: SourceDecl
    """The grain source that drives this table's row set."""
    key: list[str]
    """The output column names forming the primary key of this table."""
    columns: list[ColumnDecl]
    """The ordered list of output column declarations for this table."""
    description: str | None = None
    """Author-supplied rendered description for this output table. Replaces
    the forwarded source-table description in the companion README and
    manifest. Absent -> forwarding as before."""

    @model_validator(mode="after")
    def name_is_sql_identifier(self) -> Self:
        """`name` is a plain SQL identifier (it becomes an output table name
        spliced into SQL and output filenames).

        Raises:
            ValueError: `name` does not match ^[A-Za-z_][A-Za-z0-9_]*$.
        """
        _require_sql_identifier(self.name, "table name")
        return self

    @model_validator(mode="after")
    def scd_only_on_dims(self) -> Self:
        """`scd` is set iff role=='dim'; a fact must not declare an SCD class."""
        if self.role == "fact" and self.scd is not None:
            raise ValueError(
                f"table '{self.name}': 'scd' is not allowed on role='fact'"
            )
        return self

    @model_validator(mode="after")
    def non_empty_collections(self) -> Self:
        """columns and key are non-empty; description, when present, is
        non-empty and non-whitespace."""
        if not self.columns:
            raise ValueError(f"table '{self.name}': 'columns' must not be empty")
        if not self.key:
            raise ValueError(f"table '{self.name}': 'key' must not be empty")
        _require_nonblank_str(self.description, f"table '{self.name}': 'description'")
        return self

    @model_validator(mode="after")
    def column_names_unique(self) -> Self:
        """`columns` names no output column twice, upper and lower case being
        the same.

        Raises:
            ValueError: Two columns of this table have one name.
        """
        alike = first_alike(column.name for column in self.columns)
        if alike is not None:
            first, second = alike
            raise ValueError(
                f"table '{self.name}': 'columns' contains duplicate column"
                f" names: '{first}', '{second}'{case_note(first, second)}"
            )
        return self

    @model_validator(mode="after")
    def membership_grain_fk_where_refused(self) -> Self:
        """A membership-grain table's plain via:membership fk may not set
        `where` — the grain row already IS the binding, so there is no
        separate membership relation for the predicate to narrow. Narrowing
        which binding rows the table holds belongs in `source.where`. The
        point-in-time form (`as_of`) correlates its own membership subquery
        and keeps `where`.

        Raises:
            ValueError: source.grain == 'membership' and a column's fk sets
                via='membership' and `where` without `as_of`.
        """
        if self.source.grain != "membership":
            return self
        for col in self.columns:
            fk = col.fk
            if (
                fk is not None
                and fk.via == "membership"
                and fk.as_of is None
                and fk.where is not None
            ):
                raise ValueError(
                    f"table '{self.name}' column '{col.name}': fk.where has no"
                    " meaning on a membership-grain table — the grain row is"
                    " already the binding, so there is no membership relation"
                    " to narrow. Narrow this table's rows with source.where"
                    " instead (the point-in-time membership fk, as_of, still"
                    " accepts where)."
                )
        return self


class ExcludeDecl(StrictBaseModel):
    """Kinds and tables dropped before export."""

    kinds: list[str] | None = None
    """Record kinds of the emit that no declared table may source."""
    tables: list[str] | None = None
    """Sidecar tables of the emit that no declared table may source."""

    @model_validator(mode="after")
    def non_empty_collections(self) -> Self:
        """Any present exclude list is non-empty."""
        if self.kinds is not None and not self.kinds:
            raise ValueError("exclude.kinds must not be empty when present")
        if self.tables is not None and not self.tables:
            raise ValueError("exclude.tables must not be empty when present")
        return self


class RenameEntry(StrictBaseModel):
    """One table's output-name overrides, keyed by sidecar identity."""

    table: str
    """The sidecar base-table name this entry targets (records__<kind> or
    membership__<K>__<p>)."""
    name: str | None = None
    """The output table name replacing the derived default."""
    columns: dict[str, str] | None = None
    """Source column name -> replacement output name. Keyed on source identity — the
    base column name, or, for a change-log kind, the canonical-fold name (`op`,
    `event_sim_time`, `record_id`, `presentation_id`, `prop__<p>`). Never the derived
    default output name, so two source columns that share a default output name stay
    individually addressable."""
    descriptions: dict[str, str] | None = None
    """Source column identity -> author-supplied rendered description, keyed
    like `columns` (state-at column identities). Replaces the inherited
    description in the companion README and manifest. Keys validated at plan
    time against the target table's columns. Counts toward the entry's
    at-least-one-field rule. Absent -> inheritance as before."""
    description: str | None = None
    """Author-supplied rendered description for the entry's target table.
    Replaces the forwarded source-table description in the companion README
    and manifest. Counts toward the entry's at-least-one-field rule.
    Absent -> forwarding as before."""

    @model_validator(mode="after")
    def entry_well_formed(self) -> Self:
        """At least one of name/columns/descriptions/description is set;
        columns (when present) is non-empty with non-empty keys/values and
        distinct values; descriptions (when present) is non-empty with
        non-empty keys and non-empty, non-whitespace values; description
        (when present) is non-empty and non-whitespace; name/table (when set)
        are non-empty strings.

        Raises:
            ValueError: None of name/columns/descriptions/description is
                set; columns is empty or has an empty key/value; two columns
                entries share an output name; descriptions is empty or has
                an empty key or a blank value; description is empty or
                whitespace-only; or name/table is an empty string.
        """
        if (
            self.name is None
            and self.columns is None
            and self.descriptions is None
            and self.description is None
        ):
            raise ValueError(
                "RenameEntry must set at least one of name / columns /"
                " descriptions / description"
            )
        if not self.table:
            raise ValueError("RenameEntry.table must be a non-empty string")
        if self.name is not None and not self.name:
            raise ValueError("RenameEntry.name must be a non-empty string")
        if self.columns is not None:
            if not self.columns:
                raise ValueError("RenameEntry.columns must not be empty when present")
            for key, value in self.columns.items():
                if not key:
                    raise ValueError("RenameEntry.columns keys must be non-empty")
                if not value:
                    raise ValueError("RenameEntry.columns values must be non-empty")
            seen_values: set[str] = set()
            duplicate_values: list[str] = []
            for value in self.columns.values():
                if value in seen_values:
                    duplicate_values.append(value)
                seen_values.add(value)
            if duplicate_values:
                raise ValueError(
                    "RenameEntry.columns values must be distinct (two source"
                    f" columns may not rename to one output name): {duplicate_values}"
                )
        _require_descriptions_map_valid(self.descriptions, "RenameEntry.descriptions")
        _require_nonblank_str(self.description, "RenameEntry.description")
        return self

    @model_validator(mode="after")
    def rename_targets_are_sql_identifiers(self) -> Self:
        """Every rename *target* — `name` and each `columns` value — is a plain
        SQL identifier (targets become output table/column names spliced into
        SQL and filenames; `table` / `columns` keys are sidecar identities and
        stay unrestricted).

        Raises:
            ValueError: A target does not match ^[A-Za-z_][A-Za-z0-9_]*$.
        """
        if self.name is not None:
            _require_sql_identifier(self.name, "RenameEntry.name")
        if self.columns is not None:
            for key, value in self.columns.items():
                _require_sql_identifier(value, f"RenameEntry.columns[{key!r}] target")
        return self


# ---------------------------------------------------------------------------
# Source declared-table grammar: population-address decl models
# ---------------------------------------------------------------------------


def _require_nonempty_str(value: str, field_name: str) -> None:
    """Reject an empty author-supplied label field.

    Args:
        value: The field's value.
        field_name: The field's dotted name, for the error message.

    Raises:
        ValueError: `value` is the empty string.
    """
    if not value:
        raise ValueError(f"{field_name} must be non-empty")


def _require_nonblank_str(value: str | None, field_name: str) -> None:
    """Reject a present-but-blank author-supplied optional string field.

    Args:
        value: The field's value, or None when absent (legal, not checked).
        field_name: The field's dotted name, for the error message.

    Raises:
        ValueError: `value` is present and empty or whitespace-only.
    """
    if value is not None and not value.strip():
        raise ValueError(f"{field_name} must be non-empty when present")


def _require_distinct_nonempty(value: "Sequence[str] | None", field_name: str) -> None:
    """A list/tuple field: when present, non-empty, with distinct entries.

    Shared by every declared-table / events-source / stream list-valued field
    (`columns`, `only`, `ignore`, `identity`) — the parse-time rule applies
    identically to all of them.

    Args:
        value: The field's value, or None when absent.
        field_name: The field's dotted name, for the error message.

    Raises:
        ValueError: `value` is empty, or contains a duplicate entry.
    """
    if value is None:
        return
    if not value:
        raise ValueError(f"{field_name} must be non-empty when present")
    seen: set[str] = set()
    duplicates: list[str] = []
    for entry in value:
        if entry in seen:
            duplicates.append(entry)
        seen.add(entry)
    if duplicates:
        raise ValueError(f"{field_name} entries must be distinct: {duplicates}")


def _require_name_or_false(value: object, field_name: str) -> None:
    """A field an author names or drops: a non-empty string, or the boolean false.

    Read on the raw value, before type coercion: Pydantic alone reads `0` as
    `Literal[False]`.

    Args:
        value: The field's raw value.
        field_name: The field's dotted name, for the error message.

    Raises:
        ValueError: The value is neither a string nor false, or is the empty
            string.
    """
    if value is False:
        return
    if not isinstance(value, str):
        raise ValueError(
            f"{field_name} must be a field name, or false to drop the field;"
            f" got {value!r}"
        )
    _require_nonempty_str(value, field_name)


class PairRename(StrictBaseModel):
    """A reference pair's two output names: an any-kind property or a membership member."""  # noqa: E501

    id: str
    """The id field's output key."""
    kind: str | Literal[False]
    """The kind field's output key; False drops it."""

    @field_validator("id")
    @classmethod
    def id_is_named(cls, value: str) -> str:
        """id is non-empty.

        Raises:
            ValueError: The name is the empty string.
        """
        _require_nonempty_str(value, "rename id")
        return value

    @field_validator("kind", mode="before")
    @classmethod
    def kind_is_name_or_false(cls, value: object) -> object:
        """kind is a non-empty string or the boolean false.

        Raises:
            ValueError: The value is neither a string nor false, or is the
                empty string.
        """
        _require_name_or_false(value, "rename kind")
        return value


def _rename_output_names(target: str | PairRename) -> tuple[str, ...]:
    """The output names one rename entry writes out.

    Args:
        target: The entry's value.

    Returns:
        The string itself; a pair's id name, then its kind name unless dropped.
    """
    if isinstance(target, str):
        return (target,)
    return (target.id,) if target.kind is False else (target.id, target.kind)


def _require_rename_map_valid(
    value: Mapping[str, str | PairRename] | None, field_name: str
) -> None:
    """A rename map: when present, non-empty, with distinct output names.

    Keys (source column names) are already distinct by dict construction;
    this additionally enforces that no output name is written twice, by two
    source columns or by the two halves of one reference pair.

    Args:
        value: The field's value, or None when absent.
        field_name: The field's dotted name, for the error message.

    Raises:
        ValueError: `value` is an empty dict, or an output name repeats.
    """
    if value is None:
        return
    if not value:
        raise ValueError(f"{field_name} must be non-empty when present")
    seen: set[str] = set()
    duplicates: list[str] = []
    for target in value.values():
        for name in _rename_output_names(target):
            if name in seen:
                duplicates.append(name)
            seen.add(name)
    if duplicates:
        raise ValueError(f"{field_name} values must be distinct: {duplicates}")


def _require_where_map_valid(
    value: dict[str, PredicateValue] | None, field_name: str
) -> None:
    """A `where` mapping: when present, non-empty, with non-empty keys.

    Per-entry value emptiness / duplication rides the `PredicateValue` type
    itself (`_reject_malformed_predicate`) and is not re-checked here.

    Args:
        value: The field's value, or None when absent.
        field_name: The field's dotted name, for the error message.

    Raises:
        ValueError: `value` is an empty dict, or contains an empty key.
    """
    if value is None:
        return
    if not value:
        raise ValueError(f"{field_name} must be non-empty when present")
    for key in value:
        if not key:
            raise ValueError(f"{field_name} keys must be non-empty")


_STATE_ON_MEMBERSHIP = (
    "`state` selects records; on a membership unit select with `where` over"
    " element fields"
)
"""The refusal of a `state` on a membership unit (doc § Validation Rules)."""


def _require_records_state(
    value: "StateSelection | None", info: ValidationInfo, field_name: str
) -> None:
    """A source unit's `state`: refused on the `membership` form; when
    present, non-empty with non-empty keys.

    Args:
        value: The parsed `state`, or None when absent.
        info: The validation context; the unit's `membership` precedes
            `state`.
        field_name: The field's dotted name, for the error message.

    Raises:
        ValueError: `state` is set on a `membership` unit, or is
            present-but-empty, or has an empty key.
    """
    if value is not None and info.data.get("membership") is not None:
        raise ValueError(_STATE_ON_MEMBERSHIP)
    _require_where_map_valid(value, field_name)


def _require_dict_entries_nonempty(
    value: Mapping[str, str | PairRename] | None, field_name: str
) -> None:
    """A dict field: when present, every key and string value is non-empty
    (`PairRename` checks its own names).

    Shared by every dict-valued field whose grammar refuses empty keys or
    values on top of `_require_rename_map_valid`'s present-but-empty /
    distinct-values checks (`SourceEventSourceDecl.rename`,
    `SourceConfig.kind_labels`, `KindStream.rename`, `MembershipStream.rename`,
    `StreamConfig.kind_labels`).

    Args:
        value: The field's value, or None when absent.
        field_name: The field's dotted name, for the error message.

    Raises:
        ValueError: A key or value in `value` is the empty string.
    """
    if value is None:
        return
    for key, target in value.items():
        if not key:
            raise ValueError(f"{field_name} keys must be non-empty")
        if not target:
            raise ValueError(f"{field_name} values must be non-empty")


def _require_descriptions_map_valid(
    value: dict[str, str] | None, field_name: str
) -> None:
    """A `descriptions` map: when present, non-empty, with non-empty keys and
    non-empty, non-whitespace values.

    Shared by `SourceTableDecl.descriptions` and `RenameEntry.descriptions` —
    both key an author-supplied rendered description by source column
    identity, and neither carries rename semantics, so no distinct-values
    check applies (unlike `_require_rename_map_valid`).

    Args:
        value: The field's value, or None when absent.
        field_name: The field's dotted name, for the error message.

    Raises:
        ValueError: `value` is an empty dict, has an empty key, or a value
            that is empty or whitespace-only.
    """
    if value is None:
        return
    if not value:
        raise ValueError(f"{field_name} must be non-empty when present")
    for key, prose in value.items():
        if not key:
            raise ValueError(f"{field_name} keys must be non-empty")
        if not prose.strip():
            raise ValueError(
                f"{field_name} values must be non-empty and non-whitespace"
            )


def _require_exactly_one_population_source(
    kind: str | None, membership: "MembershipRef | None", label: str
) -> None:
    """Exactly one of `kind` / `membership` addresses the declaration's population.

    Args:
        kind: The declaration's `kind` field.
        membership: The declaration's `membership` field.
        label: The declaring unit's message label.

    Raises:
        ValueError: Both or neither of `kind` / `membership` is set.
    """
    if (kind is None) == (membership is None):
        raise ValueError(f"{label} must set exactly one of 'kind' / 'membership'")


class MembershipRef(StrictBaseModel):
    """Addresses one membership table by its contract identity."""

    kind: str
    """The owning kind `K` of the sidecar `membership__<K>__<property>` table."""
    property: str
    """The membership property `p` of the sidecar `membership__<K>__<p>` table."""


class SourceTableDecl(StrictBaseModel):
    """One declared output table: a name, one population source, optional column selection, renames, and row selection."""  # noqa: E501

    name: str
    """Author-verbatim output table name."""
    kind: str | None = None
    """A records kind, exclusive with `membership` (`table_shape`)."""
    membership: MembershipRef | None = None
    """A membership-table address, exclusive with `kind`."""
    columns: tuple[str, ...] | None = None
    """Source-column selection; absent = full classified projection. Mutually
    exclusive with `ignore`."""
    ignore: tuple[str, ...] | None = None
    """Source-column exclusion: source column names (the `columns` / `rename`
    vocabulary) removed from the table's default projection, default order
    kept. Mutually exclusive with `columns`. Absent = the default projection.
    Names resolved at plan time (unknown, opt-in-only, identity, mechanism
    and slice_only names refused)."""
    rename: dict[str, str] | None = None
    """Source column name -> output name overrides."""
    where: dict[str, PredicateValue] | None = None
    """Row predicate; entries AND-joined. Keys are source column names of the
    subject kind's records table (the declared kind, or the owner kind with
    `membership`): a `constant` `prop__<p>`, `origin`, `origin_number`, or a
    `ref_kind__<p>` beside a `constant` sibling (gated at plan time). Absent
    = every row of the selected population."""
    state: StateSelection | None = None
    """The lifecycle selector of a state table (`kind` form only): the table
    holds the records selected at its horizon (state-selection.md). On the `membership`
    form a set `state` is refused at parse: "`state` selects records; on a
    membership unit select with `where` over element fields" (doc § Validation
    Rules)."""
    render: "dict[str, SourceRenderElection] | None" = None
    """Per-column rendering election, keyed by source identity (e.g.
    `created_sim_time`, `prop__error_rate`). A bare temporal literal elects a
    structural instant column (shorthand); a typed election object elects a
    payload column (`prop__<p>` on `state`, `elem__<f>` on `junction`). One
    column, one election; keys and shape validated at plan time. Absent =
    default rendering."""
    descriptions: dict[str, str] | None = None
    """Source column identity -> author-supplied rendered description, keyed
    like `rename` (source identity, never the output name). Replaces the
    inherited description in the companion README and manifest for the
    addressed output column. Keys validated at plan time against the table's
    source columns. Absent -> inheritance as before."""
    description: str | None = None
    """Author-supplied rendered description for this output table. Replaces
    the forwarded source-table description in the companion README and
    manifest. Absent -> forwarding as before."""

    @field_validator("state")
    @classmethod
    def state_on_kind_form(
        cls, value: StateSelection | None, info: ValidationInfo
    ) -> StateSelection | None:
        """`state` at its own path: refused on the `membership` form; when
        present, non-empty with non-empty keys.

        Args:
            value: The parsed `state`, or None when absent.
            info: The validation context; `membership` precedes `state`.

        Returns:
            The value unchanged.

        Raises:
            ValueError: `state` is set on a `membership` table, or is
                present-but-empty, or has an empty key.
        """
        _require_records_state(value, info, "SourceTableDecl.state")
        return value

    @model_validator(mode="after")
    def table_shape(self) -> Self:
        """The declaration's structural shape (design doc § Config Models).

        Raises:
            ValueError: `name` is empty; not exactly one of `kind` /
                `membership` is set; `columns` / `ignore` is
                present-but-empty or carries a duplicate entry; both
                `columns` and `ignore` are set; `rename` is
                present-but-empty or two keys share a target value; `where` is
                present-but-empty or has an empty key; `render` is
                present-but-empty or has an empty key; `descriptions` is
                present-but-empty or has an empty key or a blank value;
                `description` is present and empty or whitespace-only.
                (Value emptiness / duplication is carried by `PredicateValue`
                per entry; each `render` entry's own shape is carried by its
                `SourceRenderElection` model.)
        """
        _require_nonempty_str(self.name, "SourceTableDecl.name")
        label = f"table {self.name!r}"
        _require_exactly_one_population_source(self.kind, self.membership, label)
        _require_distinct_nonempty(self.columns, "SourceTableDecl.columns")
        _require_distinct_nonempty(self.ignore, "SourceTableDecl.ignore")
        if self.columns is not None and self.ignore is not None:
            raise ValueError(f"{label}: 'columns' and 'ignore' are mutually exclusive")
        _require_rename_map_valid(self.rename, "SourceTableDecl.rename")
        _require_where_map_valid(self.where, "SourceTableDecl.where")
        _require_render_map_valid(self.render, "SourceTableDecl.render")
        _require_descriptions_map_valid(
            self.descriptions, "SourceTableDecl.descriptions"
        )
        _require_nonblank_str(self.description, "SourceTableDecl.description")
        return self


class SourceEventSourceDecl(StrictBaseModel):
    """One audited population set for the event log."""

    kind: str | None = None
    """A records kind, exclusive with `membership` (`source_shape`)."""
    membership: MembershipRef | None = None
    """A membership-table address, exclusive with `kind`."""
    only: tuple[str, ...] | None = None
    """Audited-property subset by bare name (element-field name for a
    membership source); mutually exclusive with `ignore`."""
    ignore: tuple[str, ...] | None = None
    """Audited-property exclusion by bare name; mutually exclusive with
    `only`."""
    item_type: str | None = None
    """This source's resolved item-type, verbatim, overriding the
    kind-label / contract-identity default. Optional; non-empty when
    present."""
    rename: dict[str, str] | None = None
    """Audited property (element field) bare name -> `changes` output key.
    Keys are source identities, never output keys, so a default-key
    collision is always resolvable. A membership reference field's entry
    renames its expanded `<f>_kind` / `<f>_id` pair in place."""
    where: dict[str, PredicateValue] | None = None
    """Record predicate over the subject kind (the declared kind, or the
    owner kind for a membership source), keyed by source column name: a
    `constant` `prop__<p>`, `origin`, `origin_number`, or a `ref_kind__<p>`
    beside a `constant` sibling (gated at plan time); entries AND-joined.
    Selects whose events feed this source, orthogonal to `only` /
    `ignore`."""
    state: StateSelection | None = None
    """The lifecycle selector of a records events source (`kind` form only):
    the source logs a record's events while it is selected, `create` on
    entering and `destroy` on leaving (state-selection.md). On the `membership` form a
    set `state` is refused at parse, as on SourceTableDecl."""
    render: "dict[str, SourceRenderElection] | None" = Field(
        default=None, exclude_if=lambda value: value is None
    )
    """Per-property rendering election for this source's `changes` entries,
    keyed by audited bare name (as `rename` is). Typed elections only; must
    agree with every declared table of the kind publishing the property
    (`ElectionKindConflict`). Validated at plan time. Absent = the tables'
    elections, else raw text, and left out of the config's dump."""
    description: str | None = None
    """Author-supplied gloss for this source's item-type label in the
    companion README's `item_type` value list. Replaces the gloss the emit's
    description of the source kind would give. Absent -> that gloss as
    before."""

    @model_validator(mode="after")
    def source_shape(self) -> Self:
        """The declaration's structural shape (design doc § Config Models).

        Raises:
            ValueError: Not exactly one of `kind` / `membership` is set;
                `only` / `ignore` is present-but-empty or
                carries a duplicate entry; both `only` and `ignore` are set;
                `item_type` is empty; `rename` is present-but-empty, has an
                empty key or value, or two keys share a target value;
                `where` is present-but-empty or has an empty key; `render` is
                present-but-empty or has an empty key; `description` is
                present and empty or whitespace-only.
        """
        label = "events source"
        _require_exactly_one_population_source(self.kind, self.membership, label)
        _require_distinct_nonempty(self.only, "SourceEventSourceDecl.only")
        _require_distinct_nonempty(self.ignore, "SourceEventSourceDecl.ignore")
        if self.only is not None and self.ignore is not None:
            raise ValueError(f"{label}: 'only' and 'ignore' are mutually exclusive")
        if self.item_type is not None:
            _require_nonempty_str(self.item_type, "SourceEventSourceDecl.item_type")
        _require_rename_map_valid(self.rename, "SourceEventSourceDecl.rename")
        _require_dict_entries_nonempty(self.rename, "SourceEventSourceDecl.rename")
        _require_where_map_valid(self.where, "SourceEventSourceDecl.where")
        _require_render_map_valid(self.render, "SourceEventSourceDecl.render")
        _require_nonblank_str(self.description, "SourceEventSourceDecl.description")
        return self

    @field_validator("state")
    @classmethod
    def state_on_kind_form(
        cls, value: StateSelection | None, info: ValidationInfo
    ) -> StateSelection | None:
        """`state` at its own path: refused on the `membership` form; when
        present, non-empty with non-empty keys.

        Args:
            value: The parsed `state`, or None when absent.
            info: The validation context; `membership` precedes `state`.

        Returns:
            The value unchanged.

        Raises:
            ValueError: `state` is set on a `membership` events source, or is
                present-but-empty, or has an empty key.
        """
        _require_records_state(value, info, "SourceEventSourceDecl.state")
        return value


class SourceEventsDecl(StrictBaseModel):
    """The single polymorphic event log declaration."""

    name: str
    """Author-verbatim output table name for the log."""
    sources: tuple[SourceEventSourceDecl, ...]
    """Audited populations, >= 1 entry, pairwise-disjoint (gated at plan
    time — `SourceEventSourceOverlap`)."""
    render: dict[str, TemporalRender] | None = None
    """Rendering election for the log's instant column, keyed by source
    identity (`event_sim_time`, the log's one legal key)."""

    @model_validator(mode="after")
    def events_shape(self) -> Self:
        """The declaration's structural shape (design doc § Config Models).

        Raises:
            ValueError: `name` is empty, `sources` is empty, or `render` is
                present-but-empty or has an empty key.
        """
        _require_nonempty_str(self.name, "SourceEventsDecl.name")
        if not self.sources:
            raise ValueError("SourceEventsDecl.sources must be non-empty (>= 1 entry)")
        _require_render_map_valid(self.render, "SourceEventsDecl.render")
        return self


class SourceConfig(StrictBaseModel):
    """mode: source section — the declared app-database shape."""

    tables: tuple[SourceTableDecl, ...] = ()
    """The declared output tables: `state` (kind) or `junction` (membership)
    per entry, declaration order. Defaults empty (a log-only config is
    legal); at least one of `tables` / `events` must be declared."""
    events: SourceEventsDecl | None = None
    """The single polymorphic event log declaration; absent = no history
    exported (a Type-1-only app)."""
    declare_keys: bool = False
    """Emit declared key constraints (PK/UNIQUE) for the DuckDB writer,
    resolved from the sidecar's presentation_keys registry. Off by default —
    the design doc's own contract default, not an invented value. Ignored
    under CSV: a keys-not-declarable-csv notice is emitted instead."""
    kind_labels: dict[str, str] | None = None
    """Kind name (a type or an engine kind) -> domain label, applied wherever
    a kind name renders as a value: item-type defaults, `<p>_kind` /
    `<f>_kind` entries inside `changes`, state-table `<p>_kind` values, and
    junction `member__<f>__kind` values. Never applied to
    identity values or table names. Absent =
    verbatim kind names."""

    @model_validator(mode="after")
    def kind_labels_shape(self) -> Self:
        """`kind_labels`, when present: non-empty, non-empty keys and
        values, distinct values.

        Raises:
            ValueError: The map is empty, a key or value is the empty
                string, or two kinds map to one label.
        """
        _require_rename_map_valid(self.kind_labels, "SourceConfig.kind_labels")
        _require_dict_entries_nonempty(self.kind_labels, "SourceConfig.kind_labels")
        return self

    @model_validator(mode="after")
    def source_section_required(self) -> Self:
        """A `source` section declares at least one output: >= 1 entry in
        `tables`, or an `events` block.

        Raises:
            ValueError: `tables` is empty and `events` is None — there is no
                implicit layout to fall back to (`source: {}` is refused).
        """
        if not self.tables and self.events is None:
            raise ValueError(
                "source section must declare at least one output: >= 1 entry"
                " in 'tables', or an 'events' block"
            )
        return self

    @model_validator(mode="after")
    def table_source_exclusive(self) -> Self:
        """Cross-declaration checks the per-declaration validators cannot
        see: `tables[].name` is distinct across the declaration list, upper
        and lower case being the same. Every other rule the design doc's
        `table_source_exclusive` docstring describes — exactly one of `kind` /
        `membership`, non-empty distinct collections, `rename` values distinct,
        `only`/`ignore` mutually exclusive — is already enforced per-declaration
        by `SourceTableDecl.table_shape` / `SourceEventSourceDecl.source_shape`;
        "at most one events block" is structural (`events` is a single
        optional field, never a list).

        Raises:
            ValueError: Two `tables` entries have one name.
        """
        alike = first_alike(decl.name for decl in self.tables)
        if alike is not None:
            first, second = alike
            raise ValueError(
                "source.tables contains duplicate table names:"
                f" '{first}', '{second}'{case_note(first, second)}"
            )
        return self


def _duplicate_tables(entries: "list[RenameEntry] | list[BaseRenderDecl]") -> list[str]:
    """Return `table` values appearing more than once across `entries`, in order.

    Args:
        entries: A list of entries each carrying a `table` attribute.

    Returns:
        The `table` value of each repeat occurrence past the first.
    """
    seen: set[str] = set()
    duplicates: list[str] = []
    for entry in entries:
        if entry.table in seen:
            duplicates.append(entry.table)
        seen.add(entry.table)
    return duplicates


class BaseRenderDecl(StrictBaseModel):
    """Per-table rendering elections for the base mode."""

    table: str
    """The sidecar `records__<kind>` table this entry targets (the same
    keying as the mode's rename entries; targets disjoint across entries)."""
    render: "dict[str, RenderElection] | None" = None
    """Per-column election, keyed on pre-default identities (e.g.
    `created_sim_time`, `prop__error_rate`). A bare temporal literal elects
    a structural lifecycle column (shorthand); a typed object elects a
    payload column (`prop__<p>`). `last_mutation_sim_time` is outside the
    key domain. One column, one election; keys and shape validated at
    plan time. Absent = default rendering."""

    @model_validator(mode="after")
    def entry_well_formed(self) -> Self:
        """`table` is non-empty; `render` is well-formed.

        Raises:
            ValueError: `table` is empty, or `render` is present-but-empty
                or has an empty key. (Each entry's own shape is carried by
                its `RenderElection` model.)
        """
        _require_nonempty_str(self.table, "BaseRenderDecl.table")
        _require_render_map_valid(self.render, "BaseRenderDecl.render")
        return self


class BaseConfig(StrictBaseModel):
    """The base-mode section: presentation escape hatches plus an optional point-in-time slice."""  # noqa: E501

    exclude: list[str] | None = None
    """Kind names whose flat tables are not exported. Absent -> every kind."""
    rename: list[RenameEntry] | None = None
    """Per-table (`name`) / per-column (`columns`) overrides, keyed on the sidecar
    `records__<kind>` name. `columns` keys are contract column names
    (`record_id`, `presentation_id`, lifecycle, `prop__<p>`, `ref_kind__<p>`;
    under `include_origin`, `origin` and `origin_number`) and key identities
    (`record_index`, `ref_index__<p>`). `table` targets disjoint."""
    render: list[BaseRenderDecl] | None = None
    """Per-table rendering elections; entries' `table` targets disjoint."""
    include_origin: bool | None = None
    """Ship `origin` and `origin_number` on every table: which step of the
    simulation made the row, and the row's number within that step. Absent or
    False -> neither column (a semantic default 'off', as `declare_keys`): they
    can give away planted causes, so they are for a teacher's file."""
    slice_at: int | None = None
    """Inclusive point-in-time horizon (sim-time ns). Absent -> tape's end.
    Mutually exclusive with `incremental` (enforced on ExportConfig)."""

    _slice_at_is_a_length = field_validator("slice_at", mode="before")(
        _whole_nanoseconds
    )
    declare_keys: bool | None = None
    """Emit declared key constraints (PK/UNIQUE) for the DuckDB writer,
    resolved from the sidecar's presentation_keys registry. Absent or False
    -> off (a semantic default 'off', mirroring `slice_at` — not an invented
    mapping value). Ignored under CSV: a keys-not-declarable-csv notice is
    emitted instead."""

    @model_validator(mode="after")
    def at_least_one_field(self) -> Self:
        """A present `base` section sets at least one of
        exclude/rename/render/include_origin/slice_at/declare_keys.

        Raises:
            ValueError: An empty `base: {}` block; omit the section instead.
        """
        if not self.model_fields_set:
            raise ValueError(
                "base section must set at least one of exclude / rename /"
                " render / include_origin / slice_at / declare_keys (an empty"
                " base: {} block is not meaningful; omit the section for a bare"
                " current-state dump)"
            )
        return self

    @model_validator(mode="after")
    def slice_at_non_negative(self) -> Self:
        """`slice_at`, when set, is a non-negative sim-time ns.

        Raises:
            ValueError: `slice_at` is negative.
        """
        if self.slice_at is not None and self.slice_at < 0:
            raise ValueError(f"base.slice_at must be non-negative; got {self.slice_at}")
        return self

    @model_validator(mode="after")
    def exclude_shape(self) -> Self:
        """A present `exclude` is a non-empty list of distinct, non-empty kind names.

        Raises:
            ValueError: `exclude` is empty, holds an empty string, or repeats a
                name.
        """
        if self.exclude is None:
            return self
        if not self.exclude:
            raise ValueError("base.exclude must not be empty when present")
        if "" in self.exclude:
            raise ValueError("base.exclude must not hold an empty kind name")
        seen: set[str] = set()
        for name in self.exclude:
            if name in seen:
                raise ValueError(f"base.exclude names {name!r} more than once")
            seen.add(name)
        return self

    @model_validator(mode="after")
    def entries_disjoint(self) -> Self:
        """No two rename entries, and no two render entries, share a `table` target.

        Raises:
            ValueError: Two rename entries, or two render entries, target the
                same table.
        """
        if self.rename is not None:
            rename_duplicates = _duplicate_tables(self.rename)
            if rename_duplicates:
                raise ValueError(
                    "base.rename contains more than one entry for the same"
                    f" table: {rename_duplicates}"
                )
        if self.render is not None:
            render_duplicates = _duplicate_tables(self.render)
            if render_duplicates:
                raise ValueError(
                    "base.render contains more than one entry for the same"
                    f" table: {render_duplicates}"
                )
        return self


class DimensionalConfig(StrictBaseModel):
    """The dimensional-mode section: the star-schema declaration."""

    tables: list[TableDecl]
    """The ordered list of dim and fact table declarations for this star schema."""
    exclude: ExcludeDecl | None = None
    """Optional kinds and tables to drop before export."""

    @model_validator(mode="after")
    def non_empty_collections(self) -> Self:
        """tables must be non-empty."""
        if not self.tables:
            raise ValueError("dimensional.tables must not be empty")
        return self

    @model_validator(mode="after")
    def table_names_unique(self) -> Self:
        """`tables` names no output table twice, upper and lower case being the
        same.

        A DuckDB target holds one table of a name, and so does a folder of CSV
        files where the file system does not tell upper from lower case.

        Raises:
            ValueError: Two tables have one name.
        """
        alike = first_alike(table.name for table in self.tables)
        if alike is not None:
            first, second = alike
            raise ValueError(
                "dimensional.tables contains duplicate table names:"
                f" '{first}', '{second}'{case_note(first, second)}"
            )
        return self


class RebaseConfig(StrictBaseModel):
    """Author-declared rendering clock: wallclock origin, zone, and/or grain."""

    base_date: datetime | None = None
    """The wallclock origin to use when converting sim_time values to timestamps:
    a day, its midnight, or a time without an offset."""
    timezone: str | None = None
    """The display/localization timezone applied to rendered timestamps: an IANA
    zone name."""
    grain: TemporalGrain | None = None
    """The grain election: every rendered temporal value (instant elections,
    SCD-2 window bounds, streaming's `ts`) truncates its local wall clock to
    whole seconds / minutes. Absent: the default µs truncation, byte-identical
    output. Config-only (no CLI flag); a grain with no resolvable anchor
    refuses (`RebaseOriginUnresolvable`), never a silent no-op."""

    @field_validator("base_date", mode="before")
    @classmethod
    def base_date_well_written(cls, value: object) -> object:
        """`base_date` is in an approved form. A datetime comes from a config
        built in Python, and the resolver checks it.

        Raises:
            ValueError: It is not.
        """
        if value is None or isinstance(value, datetime):
            return value
        return read_base_date(value)

    @field_validator("timezone")
    @classmethod
    def timezone_known(cls, value: str | None) -> str | None:
        """`timezone` names a zone of the time zone database.

        Raises:
            ValueError: It does not.
        """
        if value is not None:
            read_zone(value)
        return value

    @model_validator(mode="after")
    def at_least_one_knob(self) -> Self:
        """A present `rebase` block sets at least one of base_date / timezone
        / grain.

        Raises:
            ValueError: All three knobs are absent (empty block).
                Surfaced by `load_export_config` as `ConfigError`.
        """
        if self.base_date is None and self.timezone is None and self.grain is None:
            raise ValueError(
                "rebase block must set at least one of base_date / timezone / grain"
            )
        return self


class IncrementalConfig(StrictBaseModel):
    """Author-specified incremental export cadence."""

    period: Literal["day", "week", "month"] | None = None
    """Calendar-regime cadence; requires a resolved wallclock anchor at invocation."""
    sim_period_ns: int | None = None
    """Sim-time-regime cadence in nanoseconds; requires no wallclock anchor."""

    _sim_period_is_a_length = field_validator("sim_period_ns", mode="before")(
        _whole_nanoseconds
    )

    @model_validator(mode="after")
    def exactly_one_cadence(self) -> Self:
        """Exactly one of period / sim_period_ns is set; sim_period_ns >= 1."""
        period_set = self.period is not None
        sim_set = self.sim_period_ns is not None
        if period_set and sim_set:
            raise ValueError(
                "incremental: set exactly one of period / sim_period_ns, not both"
            )
        if not period_set and not sim_set:
            raise ValueError(
                "incremental: exactly one of period / sim_period_ns is required"
            )
        if sim_set and self.sim_period_ns is not None and self.sim_period_ns < 1:
            raise ValueError("incremental.sim_period_ns must be >= 1")
        return self


class DateDimensionConfig(StrictBaseModel):
    """The inclusive calendar range the generated `dim_date` covers."""

    from_: date = Field(alias="from")
    """First calendar day, inclusive: a day, `2026-01-05`."""
    to: date
    """Last calendar day, inclusive; not before `from_` (`range_ordered`)."""

    @field_validator("from_", "to", mode="before")
    @classmethod
    def bound_is_a_day(cls, value: object) -> object:
        """Each bound is a day, quoted or not. Pydantic's `date` would take a
        number as a Unix timestamp and a datetime as its day.

        Raises:
            ValueError: It is not.
        """
        return read_written(value, (DAY,))

    @model_validator(mode="after")
    def range_ordered(self) -> Self:
        """`to` is not before `from_`.

        Raises:
            ValueError: `to < from_`.
        """
        if self.to < self.from_:
            raise ValueError(
                f"date_dimension: 'to' ({self.to.isoformat()}) is before"
                f" 'from' ({self.from_.isoformat()})"
            )
        return self


# ---------------------------------------------------------------------------
# Supplementary tables: an author-supplied table carried verbatim
# ---------------------------------------------------------------------------

_SUPPLEMENT_SIMPLE_TYPES = frozenset(
    {
        "BIGINT",
        "INTEGER",
        "SMALLINT",
        "TINYINT",
        "DOUBLE",
        "FLOAT",
        "BOOLEAN",
        "VARCHAR",
        "TIMESTAMP",
        "DATE",
        "TIME",
        "TIMESTAMPTZ",
    }
)

_SUPPLEMENT_DECIMAL_RE = re.compile(r"^DECIMAL\(\s*(\d+)\s*,\s*(\d+)\s*\)$")

_SUPPLEMENT_TYPE_VOCABULARY_TEXT = (
    "BIGINT, INTEGER, SMALLINT, TINYINT, DOUBLE, FLOAT, BOOLEAN, VARCHAR,"
    " TIMESTAMP, DATE, TIME, TIMESTAMPTZ, DECIMAL(p, s)"
)


def canonical_supplement_type(type_text: str) -> str:
    """Canonicalize one supplement column's declared type text.

    The one authority on the supplement type vocabulary: `BIGINT` /
    `INTEGER` / `SMALLINT` / `TINYINT`, `DOUBLE` / `FLOAT`, `BOOLEAN`,
    `VARCHAR`, `TIMESTAMP`, `DATE`, `TIME`, `TIMESTAMPTZ`, and
    `DECIMAL(p, s)` under `_check_decimal_bounds`. Matched
    case-insensitively with surrounding whitespace ignored; returned in the
    canonical upper-case spelling (`DECIMAL(p, s)` re-rendered as
    `DECIMAL(p,s)` with the parsed integers).

    Args:
        type_text: The author's type text, verbatim.

    Returns:
        The canonical spelling.

    Raises:
        ValueError: The text is not in the vocabulary, or a DECIMAL's
            precision / scale are out of bounds (the bounds helper's
            message).
    """
    upper = type_text.strip().upper()
    if upper in _SUPPLEMENT_SIMPLE_TYPES:
        return upper
    match = _SUPPLEMENT_DECIMAL_RE.fullmatch(upper)
    if match is None:
        raise ValueError(
            f"supplement type {type_text!r} is not recognized;"
            f" supplement types are {_SUPPLEMENT_TYPE_VOCABULARY_TEXT}"
        )
    precision, scale = int(match.group(1)), int(match.group(2))
    _check_decimal_bounds(precision, scale, "supplement column type")
    return f"DECIMAL({precision},{scale})"


def _read_supplement_cell(
    value: object, row_index: int, col: str, canonical_type: str | None
) -> object:
    """One inline cell, read before Pydantic's union check.

    Args:
        value: The raw cell.
        row_index: The 1-based row position, for the message.
        col: The cell's column name, for the message.
        canonical_type: The column's type, or None when it is not known (the
            columns' own rules refuse it).

    Returns:
        The cell as declared; in a column of a date or time type its text, with
        or without quotes the same.

    Raises:
        ValueError: `value` is a `bool`; or in a column of a date or time type
            it is in no form that type takes (`CELL_FORMS`); or in any other
            column it is a date or a time without quotes.
    """
    if isinstance(value, bool):
        raise ValueError(
            f"supplement rows: quote boolean values (row {row_index}, column {col!r})"
        )
    forms = CELL_FORMS.get(canonical_type or "")
    if forms is not None and value is not None:
        try:
            read_written(value, forms)
        except ValueError as exc:
            raise ValueError(
                f"supplement rows: {exc} (row {row_index}, column {col!r})"
            ) from None
    elif isinstance(value, UnquotedTime):
        raise ValueError(
            f"supplement rows: quote temporal values (row {row_index}, column"
            f" {col!r}): '{value.text}'"
        )
    return value.text if isinstance(value, UnquotedTime) else value


def _canonical_type_or_none(type_text: object) -> str | None:
    """`canonical_supplement_type`, or None for a text it refuses."""
    try:
        return canonical_supplement_type(str(type_text))
    except ValueError:
        return None


class SupplementDecl(StrictBaseModel):
    """One author-supplied table carried verbatim into a dimensional export."""

    name: str
    """Output table name — a SQL identifier, unique across the export's
    tables (`supplements_names_unique` on ExportConfig)."""
    columns: dict[str, str]
    """Ordered column name -> type text from the supplement type vocabulary
    (`supplement_types_known`). Non-empty; names are SQL identifiers. The
    session's VARCHAR cast reads the cells, leniently: `1.5` rounds into an
    integer column, a DECIMAL to its scale. An inline date or time is held to
    the forms of `CELL_FORMS` first; a file's is data, read by the cast alone."""
    file: str | None = None
    """CSV path, resolved against the config file's directory by
    `load_supplements`; the model never touches the filesystem. Exactly one
    of `file` / `rows`."""
    rows: list[dict[str, str | int | float | None]] | None = None
    """Inline rows in output order; each row's keys equal `columns`' names.
    A date or a time stands in a column of its type, with or without quotes;
    elsewhere quote it, and quote a boolean: without quotes both are refused.
    Numeric look-alikes (`010`, `1_000`) are not detectable and ship as the
    number YAML made."""
    description: str | None = None
    """Table prose; rendered and embedded like a declared table's.
    Presentation only — excluded from the incremental fingerprint."""
    descriptions: dict[str, str] | None = None
    """Per-column prose; keys are a subset of `columns`. Presentation only —
    excluded from the incremental fingerprint."""

    @field_validator("rows", mode="before")
    @classmethod
    def supplement_rows_scalars(cls, value: object, info: ValidationInfo) -> object:
        """Read every cell of every row (`_read_supplement_cell`) before
        Pydantic's union check, so the author sees the rule, the 1-based row and
        the column, not a union-failure text. Any other shape passes through to
        the union.

        Raises:
            ValueError: A cell is refused.
        """
        if not isinstance(value, list):
            return value
        columns: dict[str, str] = info.data.get("columns", {})
        types = {name: _canonical_type_or_none(text) for name, text in columns.items()}
        return [
            {
                col: _read_supplement_cell(cell, row_index, col, types.get(col))
                for col, cell in row.items()
            }
            if isinstance(row, dict)
            else row
            for row_index, row in enumerate(value, start=1)
        ]

    @model_validator(mode="after")
    def supplement_name_is_sql_identifier(self) -> Self:
        """`name` matches `SQL_IDENTIFIER_RE`.

        Raises:
            ValueError: It does not.
        """
        _require_sql_identifier(self.name, "supplement name")
        return self

    @model_validator(mode="after")
    def supplement_columns_well_formed(self) -> Self:
        """`columns` is non-empty; every name is a SQL identifier; every type
        text is non-blank; no name is there twice, upper and lower case being
        the same.

        Raises:
            ValueError: Any of the four fails.
        """
        if not self.columns:
            raise ValueError(f"supplement '{self.name}': 'columns' must not be empty")
        for col_name, type_text in self.columns.items():
            _require_sql_identifier(col_name, f"supplement '{self.name}': column name")
            if not type_text.strip():
                raise ValueError(
                    f"supplement '{self.name}': column '{col_name}' has a blank type"
                )
        alike = first_alike(self.columns)
        if alike is not None:
            first, second = alike
            raise ValueError(
                f"supplement '{self.name}': 'columns' contains duplicate column"
                f" names: '{first}', '{second}'{case_note(first, second)}"
            )
        return self

    @model_validator(mode="after")
    def supplement_types_known(self) -> Self:
        """Every `columns` type text canonicalizes under
        `canonical_supplement_type`.

        Raises:
            ValueError: The design's message naming the supplement, the
                column, the offending text, and the vocabulary.
        """
        for col_name, type_text in self.columns.items():
            try:
                canonical_supplement_type(type_text)
            except ValueError as exc:
                raise ValueError(
                    f"supplement '{self.name}': column '{col_name}' declares"
                    f" type '{type_text}'; supplement types are"
                    f" {_SUPPLEMENT_TYPE_VOCABULARY_TEXT}"
                ) from exc
        return self

    @model_validator(mode="after")
    def supplement_source_exactly_one(self) -> Self:
        """Exactly one of `file` / `rows` is present; a present `file` is
        non-blank.

        Raises:
            ValueError: Both, neither, or a blank `file`.
        """
        has_file = self.file is not None
        has_rows = self.rows is not None
        if has_file and has_rows:
            raise ValueError(
                f"supplement '{self.name}': set exactly one of 'file' / 'rows'"
                " (both given)"
            )
        if not has_file and not has_rows:
            raise ValueError(
                f"supplement '{self.name}': set exactly one of 'file' / 'rows'"
                " (neither given)"
            )
        if self.file is not None and not self.file.strip():
            raise ValueError(f"supplement '{self.name}': 'file' must not be blank")
        return self

    @model_validator(mode="after")
    def supplement_rows_shape(self) -> Self:
        """Every inline row's key set equals `columns`' key set.

        Raises:
            ValueError: A row with a missing or extra key, naming the
                1-based row.
        """
        if self.rows is None:
            return self
        declared = set(self.columns)
        for row_index, row in enumerate(self.rows, start=1):
            row_keys = set(row)
            if row_keys != declared:
                raise ValueError(
                    f"supplement '{self.name}': row {row_index} keys {sorted(row_keys)}"
                    f" do not match declared columns {sorted(declared)}"
                )
        return self

    @model_validator(mode="after")
    def supplement_documentation_well_formed(self) -> Self:
        """A present `description` is non-blank; `descriptions` keys are
        declared columns and values are non-blank.

        Raises:
            ValueError: Any fails.
        """
        _require_nonblank_str(
            self.description, f"supplement '{self.name}': 'description'"
        )
        if self.descriptions is None:
            return self
        for col_name, text in self.descriptions.items():
            if col_name not in self.columns:
                raise ValueError(
                    f"supplement '{self.name}': descriptions key '{col_name}'"
                    " is not a declared column"
                )
            if not text.strip():
                raise ValueError(
                    f"supplement '{self.name}': descriptions['{col_name}']"
                    " must not be blank"
                )
        return self


# ---------------------------------------------------------------------------
# Query tables: a table made by a query over the finished tables
# ---------------------------------------------------------------------------


class QueryTableDecl(StrictBaseModel):
    """One warehouse table whose rows are the answer to a query over the others."""

    name: str
    """Output table name: a SQL identifier that no other table of the export has,
    upper and lower case being the same (`query_tables_names_unique`)."""
    key: list[str]
    """The result columns that together name one row. Non-empty, each once."""
    query: str
    """One DuckDB `SELECT` over the finished tables of the same export: declared
    tables, `dim_date`, supplements and other query tables, by name. What its text
    may not say is refused at load (`query_tables_readable`)."""
    description: str | None = None
    """Table prose for the README and the manifest. Presentation only: excluded
    from the incremental fingerprint."""
    descriptions: dict[str, str] | None = None
    """Prose by result column. Presentation only: excluded from the incremental
    fingerprint."""
    references: dict[str, str] | None = None
    """Links by result column, each to a `table.column` of the same export."""

    @model_validator(mode="after")
    def query_table_name_is_sql_identifier(self) -> Self:
        """`name` matches `SQL_IDENTIFIER_RE`.

        Raises:
            ValueError: It does not.
        """
        _require_sql_identifier(self.name, "query table name")
        return self

    @model_validator(mode="after")
    def query_table_key_well_formed(self) -> Self:
        """`key` names at least one column, and none twice, upper and lower case
        being the same.

        Raises:
            ValueError: It is empty, or repeats a column.
        """
        if not self.key:
            raise ValueError(f"query table '{self.name}': 'key' must not be empty")
        alike = first_alike(self.key)
        if alike is not None:
            first, second = alike
            raise ValueError(
                f"query table '{self.name}': 'key' contains duplicate column"
                f" names: '{first}', '{second}'{case_note(first, second)}"
            )
        return self

    @model_validator(mode="after")
    def query_table_documentation_well_formed(self) -> Self:
        """A present `description` is non-blank; a present `descriptions` is
        non-empty and has no blank value.

        Raises:
            ValueError: Any fails.
        """
        label = f"query table '{self.name}'"
        _require_nonblank_str(self.description, f"{label}: 'description'")
        _require_descriptions_map_valid(self.descriptions, f"{label}: 'descriptions'")
        return self

    @model_validator(mode="after")
    def query_table_references_well_formed(self) -> Self:
        """A present `references` is non-empty, and each target is written
        `table.column`.

        Raises:
            ValueError: It is empty, or a target has another form.
        """
        if self.references is None:
            return self
        label = f"query table '{self.name}': 'references'"
        if not self.references:
            raise ValueError(f"{label} must be non-empty when present")
        for column, target in self.references.items():
            parts = target.split(".")
            if len(parts) != 2 or not all(map(SQL_IDENTIFIER_RE.fullmatch, parts)):
                raise ValueError(
                    f"{label}: column '{column}' links to '{target}'; write"
                    " table.column"
                )
        return self


class ExportConfig(StrictBaseModel):
    """Top-level export configuration block."""

    title: str
    """The dataset's name for the people who open it: the first line of the
    export's README and the manifest's `title`. One non-blank line.
    Presentation only: it shapes no table, and changing it mid-drip is not a
    fingerprint change."""
    mode: Literal["dimensional", "source", "base"]
    """The export mode; determines which mode-specific section is required."""
    rebase: RebaseConfig | None = None
    """Optional wallclock origin and timezone for timestamp rendering."""
    incremental: IncrementalConfig | None = None
    """Optional incremental export cadence; absent means full export."""
    date_dimension: DateDimensionConfig | None = None
    """Present → the generated calendar `dim_date` is materialized over the
    declared range and `date_ref` columns may reference it. Legal only with
    mode='dimensional' (`date_dimension_requires_dimensional`). Absent → no
    calendar, and any `date_ref` is refused (`date_refs_require_date_dimension`)."""
    dimensional: DimensionalConfig | None = None
    """The star-schema declaration for the dimensional mode."""
    source: SourceConfig | None = None
    """The declared app-database shape for the source mode; required when
    mode='source' (`mode_section_matches`) — there is no implicit bare-dump
    layout."""
    base: BaseConfig | None = None
    """The escape-hatch + slice declaration for the base mode; absent means a bare
    current-state dump with no exclude/rename/slice_at."""
    keys: dict[str, KeySurface] | None = None
    """Per-kind key election: each kind names the one surface it elects; a
    mapping value is refused by the `KeySurface` literal. Absent: no
    election — every mode keys and renders record identity as today. Kind
    existence and registry declaration are export-time gates against the
    sidecar, not parse-time checks (the config is emit-independent)."""
    readme_overlay: str | None = None
    """Path to the author's README overlay markdown, resolved against the
    config file's directory by whoever loaded the config — the model never
    touches the filesystem. Absent: the README has no author
    prose but the title and the description overrides, and its overview is the
    emit's narrative."""
    supplements: list[SupplementDecl] | None = None
    """Author-supplied tables carried verbatim into the warehouse; absent
    means none. Legal only with mode='dimensional'
    (`supplements_require_dimensional`); non-empty when present, names
    unique among themselves and against the declared dimensional tables
    (`supplements_names_unique`)."""
    query_tables: list[QueryTableDecl] | None = None
    """Tables made by a query over the finished tables; absent means none. Legal
    only with mode='dimensional' (`query_tables_require_dimensional`); non-empty
    when present, in any order. They stand in the export after the supplements."""
    _config_dir: Path | None = PrivateAttr(default=None)

    @property
    def config_dir(self) -> Path | None:
        """The absolute directory of the file this config was loaded from.

        Set by `load_export_config`; None for a config built in memory. It is
        not a field: YAML cannot set it and `model_dump` does not carry it.
        """
        return self._config_dir

    @model_validator(mode="before")
    @classmethod
    def title_is_present(cls, data: object) -> object:
        """Refuse a config mapping with no `title`, saying what to write.

        Args:
            data: The raw config value.

        Returns:
            `data`, unchanged. A value that is not a mapping passes through to
            Pydantic's own type refusal.

        Raises:
            ValueError: `data` is a mapping without a `title` key.
        """
        if isinstance(data, Mapping) and "title" not in data:
            raise ValueError(
                "title is required: the dataset's name, shown as the first line "
                "of the export's README, e.g. "
                'title: "Riverside Hospital: data warehouse"'
            )
        return data

    @model_validator(mode="after")
    def title_is_one_line(self) -> Self:
        """`title` is one non-blank line.

        Returns:
            The config.

        Raises:
            ValueError: `title` is blank, or holds a line break.
        """
        if not self.title.strip() or self.title.splitlines() != [self.title]:
            raise ValueError("title must be one non-blank line")
        return self

    @model_validator(mode="after")
    def readme_overlay_nonempty(self) -> Self:
        """A present `readme_overlay` is a non-empty, non-whitespace string.

        Raises:
            ValueError: `readme_overlay` is present and empty or whitespace-only.
        """
        _require_nonblank_str(self.readme_overlay, "readme_overlay")
        return self

    @model_validator(mode="after")
    def keys_well_formed(self) -> Self:
        """`keys` (when present) is non-empty.

        Emit-dependent checks (kind existence, registry declaration) are
        deliberately not here — the config is emit-independent.

        Raises:
            ValueError: `keys` is an empty map.
        """
        _check_keys_well_formed(self.keys)
        return self

    @model_validator(mode="after")
    def mode_section_matches(self) -> Self:
        """The section named by `mode` is present; the other modes' sections
        are absent.

        `mode='dimensional'` requires the `dimensional` section (unchanged).
        `mode='source'` now joins that posture — it requires the `source`
        section (the bare-dump allowance is removed; `SourceConfig`'s own
        `source_section_required` validator additionally refuses `source: {}`,
        since a source config declares its output or is refused at load).
        `mode='base'` keeps its escape-hatch posture — a bare `mode: base` (no
        `base` section) stays a valid full dump. Whichever mode is selected,
        the *other* modes' sections must be absent.

        Raises:
            ValueError: `mode='dimensional'` without `dimensional`;
                `mode='source'` without `source`; any mode with another
                mode's section present.
        """
        if self.mode == "dimensional":
            if self.dimensional is None:
                raise ValueError("mode='dimensional' requires a 'dimensional' section")
            if self.source is not None:
                raise ValueError("mode='dimensional' forbids a 'source' section")
            if self.base is not None:
                raise ValueError("mode='dimensional' forbids a 'base' section")
        elif self.mode == "source":
            if self.source is None:
                raise ValueError("mode='source' requires a 'source' section")
            if self.dimensional is not None:
                raise ValueError("mode='source' forbids a 'dimensional' section")
            if self.base is not None:
                raise ValueError("mode='source' forbids a 'base' section")
        else:  # mode == "base"
            if self.dimensional is not None:
                raise ValueError("mode='base' forbids a 'dimensional' section")
            if self.source is not None:
                raise ValueError("mode='base' forbids a 'source' section")
        return self

    @model_validator(mode="after")
    def base_slice_at_excludes_incremental(self) -> Self:
        """Reject `base.slice_at` together with an `incremental` block — a pinned
        instant and a window sequence are contradictory temporal selectors.

        Raises:
            ValueError: Both are set.
        """
        if (
            self.base is not None
            and self.base.slice_at is not None
            and self.incremental is not None
        ):
            raise ValueError(
                "base.slice_at and incremental are mutually exclusive"
                " (a pinned instant and a window sequence are contradictory)"
            )
        return self

    @model_validator(mode="after")
    def supplements_require_dimensional(self) -> Self:
        """A present `supplements` list requires mode='dimensional'.

        Raises:
            ValueError: `supplements` present under mode='source' / 'base'.
        """
        if self.supplements is not None and self.mode != "dimensional":
            raise ValueError(
                f"supplements requires mode='dimensional' (got mode={self.mode!r})"
            )
        return self

    @model_validator(mode="after")
    def supplements_names_unique(self) -> Self:
        """A present `supplements` list is non-empty, and no supplement has the
        name of another or of a declared dimensional table, upper and lower case
        being the same.

        Raises:
            ValueError: Empty list, duplicate name, or collision.
        """
        if self.supplements is None:
            return self
        if not self.supplements:
            raise ValueError("supplements must not be empty (omit the field instead)")
        names = [decl.name for decl in self.supplements]
        alike = first_alike(names)
        if alike is not None:
            first, second = alike
            raise ValueError(
                "supplements contains duplicate names:"
                f" '{first}', '{second}'{case_note(first, second)}"
            )
        tables = self.dimensional.tables if self.dimensional is not None else []
        alike = first_alike([*(table.name for table in tables), *names])
        if alike is not None:
            table_name, name = alike
            raise ValueError(
                f"supplement '{name}' collides with declared table"
                f" '{table_name}'{case_note(table_name, name)}"
            )
        return self

    @model_validator(mode="after")
    def date_dimension_requires_dimensional(self) -> Self:
        """A present `date_dimension` requires mode='dimensional'.

        Raises:
            ValueError: `date_dimension` present under mode='source' / 'base'.
        """
        if self.date_dimension is not None and self.mode != "dimensional":
            raise ValueError(
                f"date_dimension requires mode='dimensional' (got mode={self.mode!r})"
            )
        return self

    @model_validator(mode="after")
    def date_refs_require_date_dimension(self) -> Self:
        """Any `date_ref` column in the dimensional tables requires
        `date_dimension` (message names the table and column).

        Raises:
            ValueError: A `date_ref` column exists and `date_dimension` is None.
        """
        if self.date_dimension is not None or self.dimensional is None:
            return self
        for table in self.dimensional.tables:
            for column in table.columns:
                if column.date_ref is not None:
                    raise ValueError(
                        f"table '{table.name}' column '{column.name}': date_ref"
                        " requires a top-level 'date_dimension' block"
                    )
        return self

    @model_validator(mode="after")
    def dim_date_name_reserved(self) -> Self:
        """With `date_dimension` present, no declared dimensional table and
        no supplement is named `dim_date`, in any upper or lower case — the
        generated calendar's published name (the literal is spelled here;
        config.models does not import exporters). Without the block the name is
        the author's to use.

        Raises:
            ValueError: A declared table or supplement is named `dim_date`
                while `date_dimension` is present.
        """
        if self.date_dimension is None:
            return self
        tables = self.dimensional.tables if self.dimensional is not None else []
        for label, names in (
            ("table", [table.name for table in tables]),
            ("supplement", [decl.name for decl in self.supplements or []]),
        ):
            alike = first_alike(["dim_date", *names])
            if alike is not None:
                calendar, name = alike
                raise ValueError(
                    f"{label} '{name}' collides with the generated calendar's"
                    f" reserved name '{calendar}' (date_dimension is present)"
                    f"{case_note(calendar, name)}"
                )
        return self

    def _tables_before_queries(self) -> dict[str, str]:
        """The export's tables but for the query tables, in export order: each
        name, and how a message calls the table."""
        tables: dict[str, str] = {}
        if self.dimensional is not None:
            for table in self.dimensional.tables:
                tables[table.name] = f"declared table '{table.name}'"
        if self.date_dimension is not None:
            tables["dim_date"] = (
                "the generated calendar's reserved name 'dim_date'"
                " (date_dimension is present)"
            )
        for supplement in self.supplements or []:
            tables[supplement.name] = f"supplement '{supplement.name}'"
        return tables

    @model_validator(mode="after")
    def query_tables_require_dimensional(self) -> Self:
        """A present `query_tables` list requires mode='dimensional'.

        Raises:
            ValueError: `query_tables` present under mode='source' / 'base'.
        """
        if self.query_tables is not None and self.mode != "dimensional":
            raise ValueError(
                f"query_tables requires mode='dimensional' (got mode={self.mode!r})"
            )
        return self

    @model_validator(mode="after")
    def query_tables_names_unique(self) -> Self:
        """A present `query_tables` list is non-empty, and none has the name of
        another table of the export, upper and lower case being the same.

        Raises:
            ValueError: Empty list, or a name that is taken.
        """
        if self.query_tables is None:
            return self
        if not self.query_tables:
            raise ValueError("query_tables must not be empty (omit the field instead)")
        others = self._tables_before_queries()
        alike = first_alike([*others, *(decl.name for decl in self.query_tables)])
        if alike is not None:
            first, name = alike
            owner = others.get(first, f"query table '{first}'")
            raise ValueError(
                f"query table '{name}' collides with {owner}{case_note(first, name)}"
            )
        return self

    @model_validator(mode="after")
    def query_tables_readable(self) -> Self:
        """Every query's text can be read (`read_query`), and the queries can be
        put in an order (`evaluation_order`).

        Raises:
            ValueError: A text is refused, named by its table; or queries read
                each other in a circle.
        """
        self.query_texts()
        return self

    def table_names(self) -> list[str]:
        """Every table of a dimensional export, in export order: the declared ones,
        the calendar, the supplements, the query tables."""
        queries = [decl.name for decl in self.query_tables or []]
        return [*self._tables_before_queries(), *queries]

    def query_texts(self) -> dict[str, QueryText]:
        """What the text of each query table's query says, in the order in which
        the queries can run, each after those it reads; empty without query tables.

        Raises:
            ValueError: As `query_tables_readable`; never on a loaded config.
        """
        finished = self.table_names()
        texts: dict[str, QueryText] = {}
        for decl in self.query_tables or []:
            try:
                texts[decl.name] = read_query(decl.query, finished)
            except ValueError as exc:
                raise ValueError(f"query table '{decl.name}': {exc}") from None
        order = evaluation_order({name: text.reads for name, text in texts.items()})
        return {name: texts[name] for name in order}


def _validate_stream_name(name: str) -> None:
    """Validate a declared stream's `name` against the topic-name rule.

    The retired RoutingConfig groups-target rule, carried over verbatim: a
    stream's `name` is the topic — the Kafka topic, the `<name>.jsonl`
    filename, and the `events_per_topic` key — so it must be legal for all
    three sinks up front (the sink is a CLI flag; the config never knows it).

    Raises:
        ValueError: `name` does not match ^[A-Za-z0-9._-]+$, or is "." or "..".
    """
    if not _TOPIC_NAME_RE.fullmatch(name) or name in {".", ".."}:
        raise ValueError(
            f"stream name {name!r} must be a valid topic name"
            " (^[A-Za-z0-9._-]+$ and not '.' or '..')"
        )


def _reject_prefixed_names(
    values: list[str], prefixes: tuple[str, ...], label: str
) -> None:
    """Raise if any of `values` carries one of `prefixes`.

    Shared by KindStream.properties (prop__) and MembershipStream.fields
    (elem__ / member__) so the bare-name rule never drifts between them.

    Raises:
        ValueError: naming the offending values, prefixed with `label`.
    """
    bad = [v for v in values if v.startswith(prefixes)]
    if bad:
        prefix_desc = " or ".join(prefixes)
        raise ValueError(f"{label} must not carry {prefix_desc} prefixes: {bad}")


def _reject_duplicate_names(values: list[str], label: str) -> None:
    """Raise if any of `values` repeats.

    Shared by KindStream.properties and MembershipStream.fields.

    Raises:
        ValueError: naming the duplicated values, prefixed with `label`.
    """
    seen: set[str] = set()
    duplicates: list[str] = []
    for v in values:
        if v in seen:
            duplicates.append(v)
        seen.add(v)
    if duplicates:
        raise ValueError(f"{label} contains duplicate names: {duplicates}")


class KindStream(StrictBaseModel):
    """A kind-shaped declared stream: an author-named topic fed by one kind (content: state-changes)."""  # noqa: E501

    name: str
    """The topic — author-verbatim, matching the topic-name rule
    (^[A-Za-z0-9._-]+$ and not '.' or '..'). The Kafka topic, the
    <name>.jsonl filename, and the events_per_topic key."""

    kind: str
    """The records kind; resolves to records__<kind>."""

    identity: list[KeySurface] | None = None
    """The identity surfaces this topic publishes; must contain the stream's
    elected surface (business pass). Non-empty and duplicate-free when
    present. Absent: the elected surface alone."""

    properties: list[str]
    """Bare property names projected into the after-image — required; `[]`
    declares a notification feed (identity-only payload). Never
    `prop__`-prefixed; duplicate-free. An any-kind reference `<p>` publishes
    `<p>` then `<p>_kind`, adjacent: the id in the elected surface of the
    kind its row names, then that kind (through `kind_labels`)."""
    created_sim_time: str | None = None
    """The output name of the record's creation instant (its records row's
    `created_sim_time`, in the format `render` names), after the
    identity entries and before the properties, in every event with an after-image.
    Requires a resolved anchor (business pass) unless `render` names the raw count;
    neither `properties` nor `rename` may then name `created_sim_time`. Absent = not
    published."""
    render: "dict[str, StreamRenderElection | TemporalRender] | None" = None
    """Per-property value rendering election, keyed by bare property name
    (a member of `properties`). `decimal` / `json_keys` / `instant` /
    `duration` / `bool_parse`; `date_parse` does not attach (design doc
    § Streaming attach). With the `created_sim_time` field set, that key, and
    no other, takes a bare temporal rendering.
    Absent = default rendering (`timestamp` there)."""

    where: dict[str, PredicateValue] | None = None
    """Row predicate over the declared kind, keyed by a base column of its
    records table: `prop__<p>` (constant-class `<p>`), `origin`,
    `origin_number`, or `ref_kind__<p>`; any other key (bare property name,
    `record_id`, ...) is refused. Literals typed by the sidecar; entries
    AND-joined. Recipe: streaming/stream-where. Absent = every row."""
    state: StateSelection | None = None
    """The lifecycle selector: the stream carries a record's events while it is
    selected, a 'c' when it enters and a 'd' when it leaves (state-selection.md).
    MembershipStream takes no `state` (an unknown field there, refused).
    Non-empty with non-empty keys when present. Absent = every record."""
    only: list[str] | None = None
    """Change-scope subset by bare property name; mutually exclusive with
    `ignore`. Governs u-event membership only — projection is `properties`.
    Absent (with `ignore` absent) = the kind's full audited set."""
    ignore: list[str] | None = None
    """Change-scope exclusion by bare property name; mutually exclusive with
    `only`."""
    rename: dict[str, str | PairRename] | None = None
    """Selected bare property name -> after-image output key; also a published
    identity surface's contract column name -> its wire name. Keys are source
    names, never output keys: renaming any-kind `<p>` to `<r>` yields `<r>` /
    `<r>_kind`, `{id: <i>, kind: <k>}` yields `<i>` / `<k>` (`kind: false`, the
    id alone), and a key `<p>_kind` is refused."""
    kind_label: str | None = None
    """This stream's envelope entity value, verbatim, overriding the
    kind_labels / kind-name default. Non-empty when present. Feed
    presentation, not a kind claim — shareable across streams; must not
    equal a different kind's rendered name (business pass)."""

    @model_validator(mode="after")
    def kind_stream_well_formed(self) -> Self:
        """name matches the topic-name rule; properties never prop__-prefixed
        and duplicate-free; identity non-empty and duplicate-free when present (whether
        it contains the elected surface, and whether the kind can source
        each member, are business rules); render present-but-empty or
        empty-keyed rejected; where and state present-but-empty or
        empty-keyed rejected; only/ignore mutually exclusive, each distinct
        and non-empty when present; rename present-but-empty,
        empty-keyed/valued, or colliding-target rejected; kind_label
        non-empty when present.

        Raises:
            ValueError: Any of the above.
        """
        _validate_stream_name(self.name)
        label = f"stream {self.name!r}: properties"
        _reject_prefixed_names(self.properties, ("prop__",), label)
        _reject_duplicate_names(self.properties, label)
        _require_distinct_nonempty(self.identity, f"stream {self.name!r}: identity")
        _require_render_map_valid(self.render, f"stream {self.name!r}: render")
        _require_where_map_valid(self.where, f"stream {self.name!r}: where")
        _require_where_map_valid(self.state, f"stream {self.name!r}: state")
        _require_distinct_nonempty(self.only, f"stream {self.name!r}: only")
        _require_distinct_nonempty(self.ignore, f"stream {self.name!r}: ignore")
        if self.only is not None and self.ignore is not None:
            raise ValueError(
                f"stream {self.name!r}: 'only' and 'ignore' are mutually exclusive"
            )
        _require_rename_map_valid(self.rename, f"stream {self.name!r}: rename")
        _require_dict_entries_nonempty(self.rename, f"stream {self.name!r}: rename")
        if self.kind_label is not None:
            _require_nonempty_str(self.kind_label, f"stream {self.name!r}: kind_label")
        return self

    @field_validator("created_sim_time", mode="before")
    @classmethod
    def refuse_null_created_sim_time(cls, value: object) -> object:
        """Refuse `created_sim_time:` written with no value.

        Read as absent, it would silently leave the column out.

        Args:
            value: The field's raw value.

        Returns:
            The value unchanged.

        Raises:
            ValueError: The value is None.
        """
        if value is None:
            raise ValueError(
                "created_sim_time has no value: name its output column,"
                " or remove the field"
            )
        return value

    @model_validator(mode="after")
    def created_sim_time_well_formed(self) -> Self:
        """created_sim_time non-empty when present, and then named by neither
        properties nor rename; a bare temporal rendering only at
        render.created_sim_time with the field set, which takes no typed form.

        Raises:
            ValueError: Any of the above.
        """
        label = f"stream {self.name!r}"
        key = "created_sim_time"
        if self.created_sim_time is not None:
            _require_nonempty_str(self.created_sim_time, f"{label}: {key}")
            if key in self.properties:
                raise ValueError(
                    f"{label}: {key} is set and properties also names {key!r};"
                    " one name cannot mean two columns"
                )
            if self.rename is not None and key in self.rename:
                raise ValueError(
                    f"{label}: rename names {key!r}, but the {key} field already"
                    " names that column"
                )
        for name, election in (self.render or {}).items():
            bare = isinstance(election, str)
            if self.created_sim_time is not None and name == key:
                if not bare:
                    raise ValueError(
                        f"{label}: render.{key} takes a bare rendering"
                        f" ({', '.join(get_args(TemporalRender))})"
                    )
            elif bare:
                raise ValueError(
                    f"{label}: render key {name!r}: the bare rendering"
                    f" {election!r} applies only to a declared {key} field;"
                    f" a property holding a sim-instant takes {{instant: {election}}}"
                )
        return self


class MembershipStream(StrictBaseModel):
    """A membership-shaped declared stream: an author-named topic fed by one membership table (content: membership-events)."""  # noqa: E501

    name: str
    """The topic — same contract as KindStream.name."""

    membership: MembershipRef
    """The membership table."""

    identity: list[KeySurface] | None = None
    """The **owner** identity surfaces this topic publishes; must contain the
    owner's elected surface (business pass). Non-empty and duplicate-free
    when present. Absent: the owner's elected surface alone."""

    fields: list[str]
    """Bare element-schema field names — required, no default: `[]` must be
    written to declare an owner-identity-only feed. Never `elem__`/`member__`-
    prefixed; duplicate-free."""
    render: "dict[str, StreamRenderElection] | None" = None
    """Per-field value rendering election, keyed by bare element-schema
    field name (a member of `fields`). `decimal` / `json_keys` /
    `instant` / `duration` / `bool_parse`; a reference field is outside
    the domain (reference identity is key election's surface). Absent =
    default rendering."""

    where: dict[str, PredicateValue] | None = None
    """Row predicate over the OWNER kind, keyed by a base column of its
    records table: `prop__<p>` (constant-class `<p>`), `origin`,
    `origin_number`, or `ref_kind__<p>`; any other key (bare property name,
    element field, `record_id`, ...) is refused. Literals typed by the
    sidecar; entries AND-joined. Absent = every owner's intervals."""
    rename: dict[str, str | PairRename] | None = None
    """Selected bare element-field name, or a published owner identity surface's
    contract column name (legality is a business rule) -> after-image output key.
    A reference field's `<r>` yields `<r>_kind` / `<r>_id` in place, and
    `{id: <i>, kind: <k>}` yields `<k>` / `<i>` (`kind: false`, the id alone); the
    Debezium `event` column is not addressable."""
    kind_label: str | None = None
    """This stream's envelope entity value (the owner-kind slot), verbatim.
    Non-empty when present."""

    @model_validator(mode="after")
    def membership_stream_well_formed(self) -> Self:
        """name matches the topic-name rule; fields never elem__/member__-
        prefixed and duplicate-free; identity non-empty and duplicate-free
        when present (whether it contains the owner's elected surface, and
        whether the owner kind can source each member, are business rules);
        render present-but-empty or empty-keyed rejected; where present-but-empty
        or empty-keyed rejected; rename present-but-empty, empty-keyed/valued,
        or colliding-target rejected; kind_label non-empty when present.

        Raises:
            ValueError: Any of the above.
        """
        _validate_stream_name(self.name)
        label = f"stream {self.name!r}: fields"
        _reject_prefixed_names(self.fields, ("elem__", "member__"), label)
        _reject_duplicate_names(self.fields, label)
        _require_distinct_nonempty(self.identity, f"stream {self.name!r}: identity")
        _require_render_map_valid(self.render, f"stream {self.name!r}: render")
        _require_where_map_valid(self.where, f"stream {self.name!r}: where")
        _require_rename_map_valid(self.rename, f"stream {self.name!r}: rename")
        _require_dict_entries_nonempty(self.rename, f"stream {self.name!r}: rename")
        if self.kind_label is not None:
            _require_nonempty_str(self.kind_label, f"stream {self.name!r}: kind_label")
        return self


def _check_stream_declaration_shape(value: object) -> object:
    """Reject a `streams[]` entry that carries neither or both of `kind` /
    `membership`, before union discrimination runs.

    Args:
        value: The raw entry (a dict from YAML, or an already-built model).

    Returns:
        `value` unchanged when exactly one of `kind` / `membership` is
        present (or `value` is not a dict — an already-built model has
        already been shape-checked by its own constructor).

    Raises:
        ValueError: `value` is a dict carrying neither or both of `kind` /
            `membership`, naming the two shapes.
    """
    if isinstance(value, dict):
        has_kind = "kind" in value
        has_membership = "membership" in value
        if has_kind and has_membership:
            raise ValueError(
                "streams[] entry carries both 'kind' and 'membership';"
                " declare exactly one shape (KindStream or MembershipStream)"
            )
        if not has_kind and not has_membership:
            raise ValueError(
                "streams[] entry carries neither 'kind' nor 'membership';"
                " declare exactly one shape (KindStream or MembershipStream)"
            )
    return value


def _stream_declaration_tag(value: object) -> str | None:
    """Discriminate a `streams[]` entry by which of `kind` / `membership` it
    carries.

    Args:
        value: The raw entry (a dict from YAML, or an already-built model).

    Returns:
        'kind' or 'membership' when exactly one is present; None otherwise
        (unreachable in practice — `_check_stream_declaration_shape` already
        rejected the neither/both cases).
    """
    if isinstance(value, dict):
        has_kind = "kind" in value
    else:
        has_kind = getattr(value, "kind", None) is not None
    return "kind" if has_kind else "membership"


StreamDeclaration = Annotated[
    Annotated[
        Annotated[KindStream, Tag("kind")]
        | Annotated[MembershipStream, Tag("membership")],
        Discriminator(_stream_declaration_tag),
    ],
    BeforeValidator(_check_stream_declaration_shape),
]
"""A declared stream: discriminated by which of `kind` / `membership` the
entry carries — a declaration mixing the two shapes' fields is
unrepresentable, not validated away. An entry with neither or both fails
parse with a message naming the two shapes."""


class DebeziumSourceIdentity(StrictBaseModel):
    """Source-identity masquerade; no-default fields (P7); `schema_` is `schema`."""

    connector: str
    """source.connector; also names the source schema struct
    (io.debezium.connector.<connector>.Source)."""
    name: str
    """source.name (logical server); the envelope/value schema namespace
    (<name>.<table>.Envelope / <name>.<table>.Value)."""
    db: str
    """source.db."""
    schema_: str = Field(alias="schema")
    """source.schema. Aliased: the YAML/wire key is `schema`."""
    version: str
    """source.version."""

    @model_validator(mode="after")
    def source_fields_non_empty(self) -> Self:
        """All source identity fields must be non-empty strings.

        Raises:
            ValueError: Any field is an empty string.
        """
        for field_name, value in [
            ("connector", self.connector),
            ("name", self.name),
            ("db", self.db),
            ("schema", self.schema_),
            ("version", self.version),
        ]:
            if not value:
                raise ValueError(f"debezium.source.{field_name} must be non-empty")
        return self


class DebeziumConfig(StrictBaseModel):
    """Debezium options on a streaming run; read for 'debezium', ignored for 'jsonl'."""

    table_identity: Literal["source_table", "topic"] = "source_table"
    """What source.table (and the value-schema name) reports: the event's
    route_table leaf (canonical Debezium, the default) or the declaring
    stream's name. Moved here from the retired RoutingConfig; meaning
    unchanged."""
    schemas_enable: bool = True
    """Wrap each message as {schema, payload} (true) or emit the bare payload
    (false). Global to the run."""
    source: DebeziumSourceIdentity
    """The masquerade source identity — required (no default)."""


class ClockConfig(StrictBaseModel):
    """Streaming pace policy: fast (unpaced) or realtime (paced by sim-time spacing)."""

    mode: Literal["fast", "realtime"]
    """`fast` delivers as-fast-as-possible (unpaced). `realtime` paces delivery."""

    speed: float | None = Field(default=None, gt=0)
    """Sim-to-real playback multiplier under `realtime` (e.g. 60.0 = 60x). Required
    under `realtime`, forbidden under `fast`; must be > 0."""

    idle_cap_seconds: float | None = Field(default=None, gt=0)
    """Real-seconds ceiling on inter-event delay under `realtime`; absent = uncapped.
    Forbidden under `fast`; must be > 0."""

    @field_validator("idle_cap_seconds", mode="before")
    @classmethod
    def idle_cap_is_a_length(cls, value: object) -> object:
        """`idle_cap_seconds` is a finite number of seconds, without quotes.

        Raises:
            ValueError: It is not.
        """
        if value is None:
            return None
        return read_length(value, "seconds", fraction=True)

    @model_validator(mode="after")
    def mode_fields_consistent(self) -> Self:
        """Enforce per-mode field presence on ClockConfig.

        Raises:
            ValueError: mode='realtime' with speed unset; or mode='fast' with speed or
                idle_cap_seconds set.
        """
        if self.mode == "realtime" and self.speed is None:
            raise ValueError("ClockConfig: mode='realtime' requires speed to be set")
        if self.mode == "fast" and self.speed is not None:
            raise ValueError("ClockConfig: speed is forbidden under mode='fast'")
        if self.mode == "fast" and self.idle_cap_seconds is not None:
            raise ValueError(
                "ClockConfig: idle_cap_seconds is forbidden under mode='fast'"
            )
        return self


class KafkaConfig(StrictBaseModel):
    """Kafka sink connection block; read only for sink='kafka', ignored otherwise."""

    bootstrap_servers: str
    """Comma-separated host:port bootstrap list. Overridden by --bootstrap-servers;
    falls back to FABEXPORT_KAFKA_BOOTSTRAP when neither CLI nor this block supplies
    one. Must be non-empty."""

    @model_validator(mode="after")
    def bootstrap_servers_non_empty(self) -> Self:
        """KafkaConfig.bootstrap_servers must be a non-empty string.

        Raises:
            ValueError: bootstrap_servers is empty.
        """
        if not self.bootstrap_servers:
            raise ValueError("KafkaConfig.bootstrap_servers must be a non-empty string")
        return self


_JSONL_FIXED_FIELDS: Final = ("seq", "op", "ts", "key", "after")
"""The JSONL envelope fields whose names the format fixes; the author-named
entity field takes none of them."""


class StreamEnvelope(StrictBaseModel):
    """The JSONL envelope's author-named fields."""

    entity: str | Literal[False]
    """The name of the field that carries the stream's kind label; False drops
    the field."""

    @field_validator("entity", mode="before")
    @classmethod
    def entity_is_name_or_false(cls, value: object) -> object:
        """entity is a non-empty string or the boolean false.

        Raises:
            ValueError: The value is neither a string nor false, or is the
                empty string.
        """
        _require_name_or_false(value, "envelope.entity")
        return value

    @model_validator(mode="after")
    def entity_name_free(self) -> Self:
        """A named entity field equals none of the envelope's fixed fields.

        Raises:
            ValueError: The name is seq, op, ts, key or after.
        """
        if self.entity in _JSONL_FIXED_FIELDS:
            raise ValueError(
                f"envelope.entity {self.entity!r} is a field the JSONL envelope"
                f" already has (reserved: {', '.join(_JSONL_FIXED_FIELDS)})"
            )
        return self


class StreamConfig(StrictBaseModel):
    """Streaming delivery envelope: content and the declared streams."""

    content: Literal["state-changes", "membership-events"]
    """The event content axis. Selects the fold family and the required
    declaration shape: KindStream for state-changes, MembershipStream for
    membership-events. Closed Literal so a further content type is additive."""
    streams: list[StreamDeclaration]
    """The declared streams — required, non-empty, names unique. Replaces
    `kinds`, `memberships`, and `routing`. Every entry's shape must match
    `content`."""
    keys: dict[str, KeySurface] | None = None
    """Per-kind key election — the ExportConfig.keys grammar and
    keys_well_formed validator, verbatim. Absent: record_id throughout (every
    identity render site renders byte-identically to today)."""
    rebase: RebaseConfig | None = None
    """Optional wallclock origin/zone for event timestamps; falls back to the
    sidecar runtime anchor. The `= None` default is the one optional-block exception
    to the no-`Optional[X] = None` rule, mirroring the shipped ExportConfig.rebase."""
    debezium: DebeziumConfig | None = None
    """Optional Debezium-format options; omittable for `jsonl` runs (same optional-block
    exception as `rebase`). Required under `--fmt debezium`; enforced by the
    DebeziumRequiresConfig business rule."""
    clock: ClockConfig | None = None
    """Optional pace policy for delivery; None (absent) ≡ mode: fast (unpaced),
    today's behavior. The optional-block `= None` exception, mirroring rebase /
    debezium."""
    kafka: KafkaConfig | None = None
    """Optional Kafka connection block; None ⇒ bootstrap comes from --bootstrap-servers
    or FABEXPORT_KAFKA_BOOTSTRAP. The optional-block `= None` exception, mirroring
    rebase / debezium / clock. Inert unless --sink kafka."""
    kind_labels: dict[str, str] | None = None
    """Kind -> domain label, applied at every kind-name-as-value site: the
    envelope entity default, membership `<f>_kind` values, and an any-kind
    property's `<p>_kind` value. No two keys share a label (parse time);
    kind existence and masquerade-refusal are gated at validation time.
    Absent: verbatim kind names."""
    envelope: StreamEnvelope | None = None
    """The run's JSONL envelope naming, one for every stream; absent, the field that
    carries the kind label has the format's published name, `entity`. Inert under
    `--fmt debezium`, whose envelope has no such field."""

    @model_validator(mode="after")
    def kind_labels_well_formed(self) -> Self:
        """kind_labels non-empty when present; keys and values non-empty; no
        two keys share one label.

        Raises:
            ValueError: The map is empty, a key or value is the empty
                string, or two kinds map to one label.
        """
        _require_rename_map_valid(self.kind_labels, "StreamConfig.kind_labels")
        _require_dict_entries_nonempty(self.kind_labels, "StreamConfig.kind_labels")
        return self

    @model_validator(mode="after")
    def streams_match_content(self) -> Self:
        """`streams` is non-empty; every entry's shape matches `content`
        (KindStream for state-changes, MembershipStream for
        membership-events). Replaces selection_matches_content.

        Raises:
            ValueError: `streams` is empty, or an entry's shape does not
                match `content`.
        """
        if not self.streams:
            raise ValueError("StreamConfig.streams must be non-empty")
        expected = KindStream if self.content == "state-changes" else MembershipStream
        mismatched = [s.name for s in self.streams if not isinstance(s, expected)]
        if mismatched:
            raise ValueError(
                f"StreamConfig.streams entries {mismatched} do not match"
                f" content={self.content!r} (expected {expected.__name__})"
            )
        return self

    @model_validator(mode="after")
    def stream_names_unique(self) -> Self:
        """No two streams share a `name` (replaces kinds_unique /
        memberships_unique — same-kind and same-table repeats are now legal;
        identity is the name).

        Raises:
            ValueError: A name appears more than once.
        """
        seen: set[str] = set()
        duplicates: list[str] = []
        for s in self.streams:
            if s.name in seen:
                duplicates.append(s.name)
            seen.add(s.name)
        if duplicates:
            raise ValueError(
                f"StreamConfig.streams contains duplicate stream names: {duplicates}"
            )
        return self

    @model_validator(mode="after")
    def keys_well_formed(self) -> Self:
        """`keys` (when present) is non-empty.

        Emit-dependent checks (kind existence, registry declaration) are
        deliberately not here — the config is emit-independent.

        Raises:
            ValueError: `keys` is an empty map.
        """
        _check_keys_well_formed(self.keys)
        return self


# ---------------------------------------------------------------------------
# Corrupter config (data-quality injection)
# ---------------------------------------------------------------------------


class Target(StrictBaseModel):
    """The base slice an operation acts on: a table selector, optional rows, optional columns. Exactly one of table / tables / glob / category / record_kind is set."""  # noqa: E501

    table: str | None = None
    """One concrete base table name; must be declared in the emit's sidecar."""
    tables: list[str] | None = None
    """Explicit table-name list; every entry must be declared in the sidecar."""
    glob: str | None = None
    """fnmatch pattern over sidecar table names; must match at least one."""
    category: Literal["fixed", "records", "membership"] | None = None
    """Sidecar table category; selects every table of that category."""
    record_kind: str | None = None
    """Record kind; selects every records/membership table of that kind."""
    where: dict[str, PredicateValue] | None = None
    """Row filter, as every export mode's `where`: column -> a value, a list
    that may name null, or {not_in: ...}; entries AND-join. Keys are exact
    column names, each present in >= 1 resolved table; a table lacking a key
    contributes zero rows. Every element is checked at load against the
    column's type and declared domain. None selects every row on the sole
    fork_path."""
    columns: list[str] | None = None
    """The columns the operation touches — exact names or fnmatch patterns
    over the operation's eligible columns. Required for cell/reference
    operations, per-mode for duplicate_rows, forbidden for schema_drift."""

    @model_validator(mode="after")
    def exactly_one_selector(self) -> Self:
        """Exactly one of table / tables / glob / category / record_kind is set;
        tables, when present, is non-empty and names no table twice."""
        set_fields = [
            f
            for f, v in [
                ("table", self.table),
                ("tables", self.tables),
                ("glob", self.glob),
                ("category", self.category),
                ("record_kind", self.record_kind),
            ]
            if v is not None
        ]
        if len(set_fields) != 1:
            raise ValueError(
                "Target: set exactly one of table / tables / glob / category /"
                f" record_kind; got {len(set_fields)}: {set_fields}"
            )
        if self.tables is not None:
            if not self.tables:
                raise ValueError("Target.tables must not be empty when present")
            seen_tables: set[str] = set()
            duplicate_tables: list[str] = []
            for t in self.tables:
                if t in seen_tables:
                    duplicate_tables.append(t)
                seen_tables.add(t)
            if duplicate_tables:
                raise ValueError(
                    f"Target.tables contains duplicate names: {duplicate_tables}"
                )
        return self

    @model_validator(mode="after")
    def columns_non_empty_and_unique(self) -> Self:
        """`columns`, when present, is non-empty and names no column twice."""
        if self.columns is not None:
            if not self.columns:
                raise ValueError("Target.columns must not be empty when present")
            seen: set[str] = set()
            duplicates: list[str] = []
            for c in self.columns:
                if c in seen:
                    duplicates.append(c)
                seen.add(c)
            if duplicates:
                raise ValueError(
                    f"Target.columns contains duplicate names: {duplicates}"
                )
        return self


class Amount(StrictBaseModel):
    """The seeded quantity of units to corrupt: exactly one of rate / count."""

    rate: float | None = None
    """Fraction of the population; 0 < rate <= 1. floor(rate * N) units are drawn."""
    count: int | None = None
    """Absolute unit count; count >= 1. min(count, N) units are drawn."""

    @model_validator(mode="after")
    def exactly_one_quantity(self) -> Self:
        """Exactly one of rate / count is set; rate in (0, 1]; count >= 1."""
        if (self.rate is None) == (self.count is None):
            raise ValueError(
                "Amount: set exactly one of rate / count, not both or neither"
            )
        if self.rate is not None and not (0 < self.rate <= 1):
            raise ValueError(f"Amount.rate must be in (0, 1]; got {self.rate}")
        if self.count is not None and self.count < 1:
            raise ValueError(f"Amount.count must be >= 1; got {self.count}")
        return self


class EntityScoped(StrictBaseModel):
    """Concentrate the draw on a seeded subset of record_id entities."""

    kind: Literal["entity_scoped"]
    entities: Amount
    """Subset size over the distinct record_ids in the pooled population."""


class ClusteredTemporal(StrictBaseModel):
    """Restrict the draw to windows around seeded sim-time cluster centers."""

    kind: Literal["clustered_temporal"]
    column: str
    """Sim-time-valued column, exact name (never a pattern); must exist in
    >= 1 resolved table and be BIGINT wherever it exists. Rows of a table
    lacking it weigh 0."""
    clusters: int
    """Number of cluster centers; >= 1."""
    width: int
    """Window half-width in the column's own units (ns); > 0."""

    _width_is_a_length = field_validator("width", mode="before")(_whole_nanoseconds)

    @model_validator(mode="after")
    def clusters_and_width_positive(self) -> Self:
        """clusters >= 1; width > 0."""
        if self.clusters < 1:
            raise ValueError(
                f"ClusteredTemporal.clusters must be >= 1; got {self.clusters}"
            )
        if self.width <= 0:
            raise ValueError(f"ClusteredTemporal.width must be > 0; got {self.width}")
        return self


class Correlated(StrictBaseModel):
    """Weight the draw where another column equals a value (MNAR)."""

    kind: Literal["correlated"]
    column: str
    """Condition column, exact name (never a pattern); must exist in >= 1
    resolved table. Rows of a table lacking it keep weight 1."""
    value: str
    """Condition value: one the column's type holds and, where the column
    declares a domain, one it declares; checked at load and compared as a
    `target.where` entry on the column is."""
    weight: float
    """Weight multiplier where the condition holds; > 0. Non-matching and
    NULL rows keep weight 1."""

    @model_validator(mode="after")
    def weight_positive(self) -> Self:
        """weight > 0."""
        if self.weight <= 0:
            raise ValueError(f"Correlated.weight must be > 0; got {self.weight}")
        return self


Placement = Annotated[
    EntityScoped | ClusteredTemporal | Correlated,
    Field(discriminator="kind"),
]
"""The optional biased-draw axis on null_cells / duplicate_rows /
dangle_reference. Deliberately not named Distribution — that model is the
shared numeric-additive delta shape."""


class Distribution(StrictBaseModel):
    """A shared numeric-additive delta shape (near-duplicate jitter; shift_sim_time's `offset`)."""  # noqa: E501

    shape: Literal["uniform", "normal"]
    """Which distribution the per-cell additive delta is drawn from."""
    low: float | None = None
    """Uniform lower bound (inclusive).
    Required and only allowed for shape='uniform'."""
    high: float | None = None
    """Uniform upper bound (inclusive).
    Required and only allowed for shape='uniform'."""
    mean: float | None = None
    """Normal mean. Required and only allowed for shape='normal'."""
    stddev: float | None = None
    """Normal standard deviation (> 0). Required and only allowed for shape='normal'."""

    @model_validator(mode="after")
    def params_match_shape(self) -> Self:
        """shape='uniform' sets low <= high and no normal params; shape='normal' sets
        stddev > 0 and no uniform params."""
        if self.shape == "uniform":
            if self.mean is not None or self.stddev is not None:
                raise ValueError(
                    "Distribution with shape='uniform' must not set mean / stddev"
                )
            if self.low is None or self.high is None:
                raise ValueError(
                    "Distribution with shape='uniform' requires low and high"
                )
            if self.low > self.high:
                raise ValueError(
                    f"Distribution.low ({self.low}) must be <= Distribution.high"
                    f" ({self.high})"
                )
        else:  # normal
            if self.low is not None or self.high is not None:
                raise ValueError(
                    "Distribution with shape='normal' must not set low / high"
                )
            if self.mean is None or self.stddev is None:
                raise ValueError(
                    "Distribution with shape='normal' requires mean and stddev"
                )
            if self.stddev <= 0:
                raise ValueError(f"Distribution.stddev must be > 0; got {self.stddev}")
        return self


class NullCells(StrictBaseModel):
    """Missing-value injection: null a sampled set of value cells."""

    kind: Literal["null_cells"]
    name: str | None = None
    """Author label; becomes each emitted defect's `rule`.
    Defaults to "null_cells#<index>"."""
    target: Target
    amount: Amount
    placement: Placement | None = None
    """Present ⇒ weighted draw; absent ⇒ the shipped uniform draw."""

    @model_validator(mode="after")
    def requires_columns(self) -> Self:
        """target.columns is present (the cells to null)."""
        if self.target.columns is None:
            raise ValueError("null_cells requires target.columns")
        return self


class DeleteRows(StrictBaseModel):
    """Row removal: delete sampled rows from records / membership tables."""

    kind: Literal["delete_rows"]
    name: str | None = None
    """Author label; becomes each emitted defect's `rule`.
    Defaults to "delete_rows#<index>"."""
    target: Target
    amount: Amount
    placement: Placement | None = None
    """Present ⇒ weighted draw; absent ⇒ the shipped uniform draw."""

    @model_validator(mode="after")
    def no_columns(self) -> Self:
        """target carries no `columns` — a row removal touches no specific column."""
        if self.target.columns is not None:
            raise ValueError(
                "delete_rows forbids target.columns (a row removal touches no"
                " specific column)"
            )
        return self


class InsertRows(StrictBaseModel):
    """Phantom-row injection: clone sampled donor rows under fresh record_ids."""

    kind: Literal["insert_rows"]
    name: str | None = None
    """Author label; becomes each emitted defect's `rule`.
    Defaults to "insert_rows#<index>"."""
    target: Target
    amount: Amount
    placement: Placement | None = None
    """Present ⇒ weighted donor draw; absent ⇒ the shipped uniform draw."""


class SchemaDrift(StrictBaseModel):
    """Catalog-level column drift: rename, retype, and/or drop columns. No sampling."""

    kind: Literal["schema_drift"]
    name: str | None = None
    """Author label; becomes each emitted defect's `rule`.
    Defaults to "schema_drift#<index>"."""
    target: Target
    rename_to: dict[str, str] | None = None
    """Column -> new column name."""
    retype_to: dict[str, str] | None = None
    """Column -> new DuckDB type literal."""
    drop: list[str] | None = None
    """Columns to remove from the table."""

    @model_validator(mode="after")
    def table_only_target_and_one_action(self) -> Self:
        """target uses the concrete `table` selector (no tables / glob /
        category / record_kind) and carries no where / columns; at least one
        of rename_to / retype_to / drop is set; their column keys are
        disjoint and drop names no column that is also renamed or retyped."""
        if self.target.table is None:
            raise ValueError(
                "schema_drift target must use the concrete 'table' selector"
                " (rename_to/retype_to/drop maps name exact columns of one"
                " table and do not generalize to a class)"
            )
        if self.target.where is not None or self.target.columns is not None:
            raise ValueError(
                "schema_drift target must carry only 'table' (no where / columns)"
            )
        rename_keys = set(self.rename_to) if self.rename_to else set()
        retype_keys = set(self.retype_to) if self.retype_to else set()
        drop_keys = set(self.drop) if self.drop else set()
        if not (rename_keys or retype_keys or drop_keys):
            raise ValueError(
                "schema_drift requires at least one of rename_to / retype_to / drop"
            )
        overlaps: dict[str, set[str]] = {
            "rename_to & retype_to": rename_keys & retype_keys,
            "rename_to & drop": rename_keys & drop_keys,
            "retype_to & drop": retype_keys & drop_keys,
        }
        conflicts = {label: cols for label, cols in overlaps.items() if cols}
        if conflicts:
            raise ValueError(
                f"schema_drift column keys must be disjoint across"
                f" rename_to / retype_to / drop; overlaps: {conflicts}"
            )
        return self

    @model_validator(mode="after")
    def rename_targets_and_retype_types_valid(self) -> Self:
        """Every `rename_to` *target* is a plain SQL identifier and every
        `retype_to` type string is a recognized DuckDB type.

        Targets become column names in the written emit's catalog; type
        strings are spliced into a CAST — neither may be free-form. Keys are
        existing-column lookups and stay unrestricted (`ColumnsExist` checks
        them against the table).

        Raises:
            ValueError: A rename target does not match
                ^[A-Za-z_][A-Za-z0-9_]*$, or a retype type is not on the
                recognized DuckDB type allow-list.
        """
        if self.rename_to is not None:
            for key, value in self.rename_to.items():
                _require_sql_identifier(
                    value, f"schema_drift rename_to[{key!r}] target"
                )
        if self.retype_to is not None:
            for key, sql_type in self.retype_to.items():
                if not is_recognized_sql_type(sql_type):
                    raise ValueError(
                        f"schema_drift retype_to[{key!r}]: {sql_type!r} is not"
                        " a recognized DuckDB type (allowed: VARCHAR[(n)],"
                        " integer family, DOUBLE/FLOAT/REAL, BOOLEAN,"
                        " DECIMAL(p,s)/NUMERIC(p,s))"
                    )
        return self


class DangleReference(StrictBaseModel):
    """Referential breakage: rewrite sampled reference ids to non-existent ids."""

    kind: Literal["dangle_reference"]
    name: str | None = None
    """Author label; becomes each emitted defect's `rule`.
    Defaults to "dangle_reference#<index>"."""
    target: Target
    amount: Amount
    placement: Placement | None = None
    """Present ⇒ weighted draw; absent ⇒ the shipped uniform draw."""

    @model_validator(mode="after")
    def requires_columns(self) -> Self:
        """target.columns is present (the reference id columns to break)."""
        if self.target.columns is None:
            raise ValueError("dangle_reference requires target.columns")
        return self


class MispointReference(StrictBaseModel):
    """Referential mis-pointing: rewrite sampled reference ids to wrong-but-real target ids."""  # noqa: E501

    kind: Literal["mispoint_reference"]
    name: str | None = None
    """Author label; becomes each emitted defect's `rule`.
    Defaults to "mispoint_reference#<index>"."""
    target: Target
    amount: Amount
    placement: Placement | None = None
    """Present ⇒ weighted draw; absent ⇒ the shipped uniform draw."""
    constraint: Literal["created_after_reference"] | None = None
    """Absent ⇒ any donor distinct from the current id. Present ⇒ only donors
    created strictly after the reference's write anchor; flips the defect
    class to `point_in_time_dangling_reference`."""

    @model_validator(mode="after")
    def requires_columns(self) -> Self:
        """target.columns is present (the reference id columns to mis-point)."""
        if self.target.columns is None:
            raise ValueError("mispoint_reference requires target.columns")
        return self


class DropEvents(StrictBaseModel):
    """Remove sampled history events — lost CDC messages."""

    kind: Literal["drop_events"]
    name: str | None = None
    """Author label; becomes each emitted defect's `rule`.
    Defaults to "drop_events#<index>"."""
    target: Target
    amount: Amount
    """Pools over event rows."""
    placement: Placement | None = None
    """Present ⇒ weighted draw; absent ⇒ the uniform draw."""

    @model_validator(mode="after")
    def columns_forbidden(self) -> Self:
        """target.columns is absent — a drop removes whole events, never
        named columns."""
        if self.target.columns is not None:
            raise ValueError(
                "drop_events forbids target.columns (removes whole events,"
                " never named columns)"
            )
        return self


class FreezeSeries(StrictBaseModel):
    """Suppress each selected series' timeline tail so its value sticks."""

    kind: Literal["freeze_series"]
    name: str | None = None
    """Author label; becomes each emitted defect's `rule`.
    Defaults to "freeze_series#<index>"."""
    target: Target
    amount: Amount
    """Pools over the series universe (series with >= 2 timeline rows)."""
    placement: Placement | None = None
    """Present ⇒ weighted draw over series; a series takes its terminal row's
    weight. Absent ⇒ the uniform draw."""
    cut: Literal["after_first", "random"]
    """Where the freeze bites: 'after_first' keeps only the first timeline row;
    'random' draws a uniform kept-prefix length in [1, N-1] per selected
    series."""

    @model_validator(mode="after")
    def columns_forbidden(self) -> Self:
        """target.columns is absent — a freeze acts on whole series, never on
        named columns."""
        if self.target.columns is not None:
            raise ValueError(
                "freeze_series forbids target.columns (acts on whole series,"
                " never named columns)"
            )
        return self


class ShiftOffset(StrictBaseModel):
    """Additive clock-skew shift: sim_time += round(delta)."""

    kind: Literal["offset"]
    distribution: Distribution
    """The per-event additive delta shape, in ns; rounded round-half-to-even
    to BIGINT."""

    @field_validator("distribution", mode="before")
    @classmethod
    def offsets_are_lengths(cls, value: object) -> object:
        """Every number of the distribution is a finite number of nanoseconds,
        without quotes.

        Raises:
            ValueError: One is not; names it.
        """
        if not isinstance(value, dict):
            return value
        for name in ("low", "high", "mean", "stddev"):
            if value.get(name) is not None:
                try:
                    read_length(value[name], "nanoseconds", fraction=True)
                except ValueError as exc:
                    raise ValueError(f"{name}: {exc}") from None
        return value


class ShiftCollide(StrictBaseModel):
    """Snap the event onto its predecessor tick — a tick collision."""

    kind: Literal["collide"]


class ShiftSwap(StrictBaseModel):
    """Exchange the event's tick with its predecessor-tick partner's."""

    kind: Literal["swap"]


ShiftSpec = Annotated[
    ShiftOffset | ShiftCollide | ShiftSwap,
    Field(discriminator="kind"),
]
"""How a selected event's sim_time is rewritten."""


class ShiftSimTime(StrictBaseModel):
    """Rewrite sampled events' sim_time: skew, collide, or reorder."""

    kind: Literal["shift_sim_time"]
    name: str | None = None
    """Author label; becomes each emitted defect's `rule`.
    Defaults to "shift_sim_time#<index>"."""
    target: Target
    amount: Amount
    """Pools over event rows (collide/swap: rows with a predecessor tick)."""
    placement: Placement | None = None
    """Present ⇒ weighted draw; absent ⇒ the uniform draw."""
    shift: ShiftSpec

    @model_validator(mode="after")
    def columns_forbidden(self) -> Self:
        """target.columns is absent — a shift rewrites sim_time only, never
        named columns."""
        if self.target.columns is not None:
            raise ValueError(
                "shift_sim_time forbids target.columns (rewrites sim_time"
                " only, never named columns)"
            )
        return self


class DistortIntervals(StrictBaseModel):
    """Distort sampled membership intervals: overlap, gap, or inversion."""

    kind: Literal["distort_intervals"]
    name: str | None = None
    """Author label; becomes each emitted defect's `rule`.
    Defaults to "distort_intervals#<index>"."""
    target: Target
    amount: Amount
    """Pools over the mode's units: adjacent interval pairs (overlap) or
    closed interval rows (gap, left_before_join)."""
    placement: Placement | None = None
    """Present ⇒ weighted draw; absent ⇒ the uniform draw. A pair unit
    takes its earlier row's weight."""
    mode: Literal["overlap", "gap", "left_before_join"]
    """The distortion: extend an interval past its successor's join
    (overlap), end recorded presence early (gap), or swap the timing
    columns (left_before_join)."""

    @model_validator(mode="after")
    def columns_forbidden(self) -> Self:
        """target.columns is absent — the operation rewrites the two timing
        columns only, never author-named columns."""
        if self.target.columns is not None:
            raise ValueError(
                "distort_intervals forbids target.columns (rewrites the two"
                " timing columns only, never named columns)"
            )
        return self


class MutationSentinel(StrictBaseModel):
    """Replace the stored value with an author-specified sentinel literal."""

    kind: Literal["sentinel"]
    value: str | int | float | bool
    """The sentinel, rendered into each resolved column's current type by the
    shared DuckDB cast; an unrepresentable literal fails at apply time.
    Finite when float (parse time) -- NaN never compares equal, so it would
    make the no-mutation equality ill-defined."""

    @model_validator(mode="after")
    def value_finite(self) -> Self:
        """A float value is finite (NaN / inf rejected)."""
        if isinstance(self.value, float) and not math.isfinite(self.value):
            raise ValueError("MutationSentinel.value must be finite when a float")
        return self


class MutationTypo(StrictBaseModel):
    """Exchange two adjacent characters (VARCHAR) or decimal digits (BIGINT) at a seeded position."""  # noqa: E501

    kind: Literal["typo"]


class MutationCase(StrictBaseModel):
    """Apply a case transform to the whole string."""

    kind: Literal["case"]
    form: Literal["upper", "lower", "title", "swap"]


class MutationWhitespace(StrictBaseModel):
    """Insert exactly one space at the chosen end of the string."""

    kind: Literal["whitespace"]
    where: Literal["leading", "trailing"]


class MutationTruncate(StrictBaseModel):
    """Keep the first max_length characters."""

    kind: Literal["truncate"]
    max_length: int = Field(ge=1)
    """Kept prefix length; >= 1."""


class MutationPrecisionDrop(StrictBaseModel):
    """Round to a fixed number of decimal places (round-half-to-even)."""

    kind: Literal["precision_drop"]
    digits: int = Field(ge=0)
    """Decimal places kept; >= 0 (0 is the double->int teaching case)."""


class MutationScale(StrictBaseModel):
    """Multiply by a constant factor (magnitude shift)."""

    kind: Literal["scale"]
    factor: float
    """Finite, not 0 and not 1; BIGINT products store round-half-to-even."""

    @model_validator(mode="after")
    def factor_finite_and_nontrivial(self) -> Self:
        """factor is finite and not in {0, 1}."""
        if not math.isfinite(self.factor):
            raise ValueError("MutationScale.factor must be finite")
        if self.factor in (0, 1):
            raise ValueError("MutationScale.factor must not be 0 or 1")
        return self


class MutationMojibake(StrictBaseModel):
    """Re-decode the value's UTF-8 bytes as latin-1."""

    kind: Literal["mojibake"]


class MutationFormatDirt(StrictBaseModel):
    """Insert comma thousands separators into an all-digit string."""

    kind: Literal["format_dirt"]


class MutationResample(StrictBaseModel):
    """Replace with another real value drawn uniformly from the same column."""

    kind: Literal["resample"]


class MutationOutOfDomain(StrictBaseModel):
    """Mutate an enum-domained category so it leaves the declared domain."""

    kind: Literal["out_of_domain"]


MutationSpec = Annotated[
    MutationSentinel
    | MutationTypo
    | MutationCase
    | MutationWhitespace
    | MutationTruncate
    | MutationPrecisionDrop
    | MutationScale
    | MutationMojibake
    | MutationFormatDirt
    | MutationResample
    | MutationOutOfDomain,
    Field(discriminator="kind"),
]
"""How a selected cell's stored value is rewritten."""


class DuplicateRows(StrictBaseModel):
    """Exact, near-duplicate, or conflicting-duplicate row injection."""

    kind: Literal["duplicate_rows"]
    name: str | None = None
    """Author label; becomes each emitted defect's `rule`.
    Defaults to "duplicate_rows#<index>"."""
    target: Target
    amount: Amount
    jitter: Distribution | None = None
    """Present ⇒ near-duplicate (perturb target.columns numerically)."""
    mutation: MutationSpec | None = None
    """Present ⇒ conflicting duplicate (transform target.columns cells of
    each copy through one MutationSpec kind)."""
    placement: Placement | None = None
    """Present ⇒ weighted draw; absent ⇒ the shipped uniform draw."""

    @model_validator(mode="after")
    def perturbation_governs_columns(self) -> Self:
        """At most one of jitter / mutation is set (the mode is exact when
        neither is). target.columns is required when a perturbation mode is
        set (it names the perturb targets) and forbidden when neither is (an
        exact copy touches no specific column)."""
        if self.jitter is not None and self.mutation is not None:
            raise ValueError(
                "duplicate_rows must not set both jitter and mutation"
                " (at most one perturbation mode)"
            )
        perturbing = self.jitter is not None or self.mutation is not None
        if perturbing and self.target.columns is None:
            raise ValueError(
                "duplicate_rows with jitter or mutation requires target.columns"
            )
        if not perturbing and self.target.columns is not None:
            raise ValueError(
                "duplicate_rows without jitter or mutation forbids"
                " target.columns (exact duplicate touches no specific column)"
            )
        return self


class MutateCells(StrictBaseModel):
    """Wrong-value injection: apply one type-preserving mutation to a sampled set of value cells."""  # noqa: E501

    kind: Literal["mutate_cells"]
    name: str | None = None
    """Author label; becomes each emitted defect's `rule`.
    Defaults to "mutate_cells#<index>"."""
    target: Target
    amount: Amount
    placement: Placement | None = None
    """Present ⇒ weighted draw; absent ⇒ the shipped uniform draw."""
    mutation: MutationSpec

    @model_validator(mode="after")
    def requires_columns(self) -> Self:
        """target.columns is present (the cells to mutate)."""
        if self.target.columns is None:
            raise ValueError("mutate_cells requires target.columns")
        return self


ReferenceMutationSpec: TypeAlias = Annotated[
    MutationTypo | MutationCase | MutationWhitespace, Field(discriminator="kind")
]
"""The mutation kinds a reference id takes: those that leave a recognisable id."""


class MistypeReference(StrictBaseModel):
    """Referential dirt: rewrite sampled reference ids to almost-right ids that name no record."""  # noqa: E501

    kind: Literal["mistype_reference"]
    name: str | None = None
    """Author label; becomes each emitted defect's `rule`.
    Defaults to "mistype_reference#<index>"."""
    target: Target
    amount: Amount
    placement: Placement | None = None
    """Present ⇒ weighted draw; absent ⇒ the shipped uniform draw."""
    mutation: ReferenceMutationSpec
    """How the id is misspelt."""

    @model_validator(mode="after")
    def requires_columns(self) -> Self:
        """target.columns is present (the reference id columns to misspell)."""
        if self.target.columns is None:
            raise ValueError("mistype_reference requires target.columns")
        return self


CorruptOperation = Annotated[
    NullCells
    | DuplicateRows
    | DeleteRows
    | InsertRows
    | SchemaDrift
    | DangleReference
    | MispointReference
    | MistypeReference
    | DropEvents
    | FreezeSeries
    | ShiftSimTime
    | MutateCells
    | DistortIntervals,
    Field(discriminator="kind"),
]
"""The discriminated union of corrupter operations, keyed on `kind`."""


class CorruptConfig(StrictBaseModel):
    """Top-level corrupter configuration: a master seed and an ordered operation list."""  # noqa: E501

    seed: int
    """Master seed; each operation derives a stable RNG sub-stream from
    (seed, index)."""
    operations: list[CorruptOperation]
    """The corrupter operations, applied in list order over a shared working set."""

    @model_validator(mode="after")
    def operations_non_empty(self) -> Self:
        """operations is non-empty (an empty corrupter config is an authoring error)."""
        if not self.operations:
            raise ValueError("CorruptConfig.operations must not be empty")
        return self
