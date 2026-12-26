"""The one reader of a date, a time and a length of time an author writes, in a
config or as a command-line option.

The approved forms, which place takes which, and why:
docs/architecture/written-times.md. A reader judges the text as it was written:
the config loader hands on what YAML would turn into a date or a clock reading as
an `UnquotedTime`. Every refusal is a `ValueError` that gives the text and the
forms the place takes.

The data's own texts are not read here: a `date_parse` format is the author's
statement of how the data writes its dates.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Final, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


@dataclass(frozen=True, repr=False)
class UnquotedTime:
    """A config scalar that stands without quotes and that YAML would turn into
    a date, a datetime or, for `12:30:00`, a number: the text as written.

    A field that takes no date or time refuses it, one that takes a number too:
    a clock reading is no number of seconds.
    """

    text: str

    def __repr__(self) -> str:
        return self.text


@dataclass(frozen=True)
class WrittenForm:
    """One approved form."""

    name: str
    """What a refusal calls it."""
    example: str
    pattern: re.Pattern[str]
    read: Callable[[str], date | time]


_DAY_PATTERN: Final = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
_CLOCK_PATTERN: Final = (
    r"(?:[01][0-9]|2[0-3]):[0-5][0-9](?::[0-5][0-9](?:\.[0-9]{1,6})?)?"
)
_OFFSET_PATTERN: Final = r"(?:[01][0-9]|2[0-3]):[0-5][0-9]"
_LOCAL_PATTERN: Final = rf"{_DAY_PATTERN}[T ]{_CLOCK_PATTERN}"

DAY: Final = WrittenForm(
    "a day", "2026-01-05", re.compile(_DAY_PATTERN), date.fromisoformat
)
LOCAL_TIME: Final = WrittenForm(
    "a time without an offset",
    "2026-01-05T09:00",
    re.compile(_LOCAL_PATTERN),
    datetime.fromisoformat,
)
OFFSET_TIME: Final = WrittenForm(
    "a time with an offset",
    "2026-01-05T09:00-05:00",
    re.compile(rf"{_LOCAL_PATTERN}(?:Z|[+-]{_OFFSET_PATTERN})"),
    datetime.fromisoformat,
)
CLOCK_TIME: Final = WrittenForm(
    "a time of day", "09:00", re.compile(_CLOCK_PATTERN), time.fromisoformat
)
_FORMS: Final = (DAY, LOCAL_TIME, OFFSET_TIME, CLOCK_TIME)

CELL_FORMS: Final[dict[str, tuple[WrittenForm, ...]]] = {
    "DATE": (DAY,),
    "TIME": (CLOCK_TIME,),
    "TIMESTAMP": (DAY, LOCAL_TIME),
    "TIMESTAMPTZ": (DAY, LOCAL_TIME, OFFSET_TIME),
}
"""The forms an inline supplement cell takes, by its column's canonical type."""

LengthUnit = Literal["nanoseconds", "milliseconds", "seconds"]
_LENGTH_EXAMPLES: Final[dict[LengthUnit, str]] = {
    "nanoseconds": "3600000000000 is an hour",
    "milliseconds": "60000 is a minute",
    "seconds": "2.5",
}
_WHOLE_NUMBER_TEXT: Final = re.compile(r"-?[0-9]+")
_NUMBER_TEXT: Final = re.compile(r"-?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)")

_NO_ZONES: Final = frozenset({"localtime", "posixrules"})
"""Files of the time zone database that name no zone: what they hold is the
machine's."""


def _shown(written: object) -> str:
    """What was written, for a refusal: a text in quotes, anything else as YAML
    read it."""
    if isinstance(written, UnquotedTime):
        return repr(written.text)
    if isinstance(written, int | float) and not isinstance(written, bool):
        return f"the number {written!r}"
    return repr(written)


def read_written(written: object, forms: tuple[WrittenForm, ...]) -> date | time:
    """A date or a time of day, in one of the forms a place takes.

    Args:
        written: The text, or what a config holds in its place.
        forms: The forms the place takes, in the order a refusal lists them.

    Returns:
        A `date` for a day, a `datetime` for a time with or without an offset,
        a `time` for a time of day.

    Raises:
        ValueError: It is no text, or in no form the place takes, or names a
            day that does not exist.
    """
    text = written.text if isinstance(written, UnquotedTime) else written
    reason = "is not a date or a time as forge reads one"
    if isinstance(text, str):
        form = next((f for f in _FORMS if f.pattern.fullmatch(text)), None)
        if form in forms and form is not None:
            try:
                return form.read(text)
            except ValueError as exc:
                reason = f"does not exist ({exc})"
        elif form is not None:
            reason = f"is {form.name}, which this place does not take"
    choices = " or ".join(f"{form.name} ({form.example})" for form in forms)
    raise ValueError(f"{_shown(written)} {reason}; write {choices}")


def read_moment(written: object, forms: tuple[WrittenForm, ...]) -> datetime:
    """A moment, a day being its midnight.

    Args:
        written: As `read_written` takes it.
        forms: The forms the place takes, `CLOCK_TIME` not among them.

    Returns:
        A naive datetime, or an aware one for a time with an offset.

    Raises:
        ValueError: As `read_written`, or the moment is within a day of the
            years 1 and 9999, where some zones have no UTC for it.
    """
    value = read_written(written, forms)
    assert isinstance(value, date)
    moment = value if isinstance(value, datetime) else datetime.combine(value, time.min)
    clock = moment.replace(tzinfo=None)
    if not (
        datetime.min + timedelta(days=1) <= clock <= datetime.max - timedelta(days=1)
    ):
        raise ValueError(
            f"{_shown(written)} lies at the edge of the years 1 to 9999, where not"
            " every time zone reaches; write a date further inside them"
        )
    return moment


def read_base_date(written: object) -> datetime:
    """`rebase.base_date` and `--base-date`: a day or a time without an offset,
    since the time zone is `rebase.timezone`'s, `--timezone`'s or the data's.

    Raises:
        ValueError: As `read_moment`.
    """
    return read_moment(written, (DAY, LOCAL_TIME))


def read_range_moment(text: str) -> datetime:
    """A `--from` or `--to` over data with a start date.

    Raises:
        ValueError: As `read_moment`.
    """
    return read_moment(text, (DAY, LOCAL_TIME, OFFSET_TIME))


def written_instant(moment: datetime) -> str:
    """The text of an instant for a refusal to offer, one `read_range_moment`
    reads back: in UTC where the zone's offset then had seconds.

    Args:
        moment: A tz-aware datetime.
    """
    text = moment.isoformat()
    if OFFSET_TIME.pattern.fullmatch(text) is not None:
        return text
    return moment.astimezone(timezone.utc).isoformat()


def read_range_bound(text: str) -> str:
    """Check a `--from` or `--to` before any data is opened, when it is not yet
    known whether the data has a start date.

    Returns:
        `text`, a moment (`read_range_moment`) or a whole number of nanoseconds.

    Raises:
        ValueError: It is neither.
    """
    if _WHOLE_NUMBER_TEXT.fullmatch(text) is None:
        try:
            read_range_moment(text)
        except ValueError as exc:
            raise ValueError(
                f"{exc}, or for data without a start date a whole number of"
                f" nanoseconds ({_LENGTH_EXAMPLES['nanoseconds']})"
            ) from None
    return text


def read_zone(name: str) -> ZoneInfo:
    """A time zone by its IANA name.

    Raises:
        ValueError: The time zone database has no zone of that name.
    """
    try:
        if name not in _NO_ZONES:
            return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        pass
    raise ValueError(
        f"unknown IANA timezone: {name!r}; write a zone's name (America/New_York)"
    )


def _length_refusal(written: object, unit: LengthUnit, fraction: bool) -> ValueError:
    """The refusal of a length of time that is not a number of its unit."""
    number = "a number" if fraction else "a whole number"
    return ValueError(
        f"{_shown(written)} is not a length of time as forge reads one; write"
        f" {number} of {unit}, in digits and without quotes"
        f" ({_LENGTH_EXAMPLES[unit]})"
    )


def read_length(
    written: object, unit: LengthUnit, *, fraction: bool = False
) -> int | float:
    """A length of time in a config: a plain number of the unit its field names.

    Args:
        written: What the config holds.
        unit: The unit, for the refusal.
        fraction: Whether the place takes a fraction of it.

    Returns:
        `written`, its sign unchecked.

    Raises:
        ValueError: It is no such number: a text, a truth value, a clock
            reading, an infinity.
    """
    if isinstance(written, int) and not isinstance(written, bool):
        return written
    if fraction and isinstance(written, float) and math.isfinite(written):
        return written
    raise _length_refusal(written, unit, fraction)


def read_length_option(
    text: str, unit: LengthUnit, *, fraction: bool = False
) -> int | float:
    """A length of time as a command-line option.

    Args:
        text: The option's text.
        unit: As `read_length`.
        fraction: As `read_length`.

    Returns:
        The number, its sign unchecked: a float where a fraction is taken, else
        an int.

    Raises:
        ValueError: The text is no such number in plain digits.
    """
    pattern = _NUMBER_TEXT if fraction else _WHOLE_NUMBER_TEXT
    if pattern.fullmatch(text) is None or not math.isfinite(float(text)):
        raise _length_refusal(text, unit, fraction)
    return float(text) if fraction else int(text)
