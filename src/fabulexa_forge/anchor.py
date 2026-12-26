"""Effective anchor resolution for timestamp rebasing.

The single authority that resolves the wallclock anchor for an export invocation.
All modes read through the one EffectiveAnchor produced here; no mode resolves
its own.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Final, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fabulexa_forge.errors import (
    RebaseDateNotNaive,
    RebaseDateUnresolvable,
    RebaseInvalidRuntimeAnchor,
    RebaseOriginUnresolvable,
    RebaseTimezoneUnresolvable,
    RebaseUnknownTimezone,
)

if TYPE_CHECKING:
    from fabulexa_forge.config.models import RebaseConfig
    from fabulexa_forge.reader.sidecar import RuntimeAnchor


TemporalRender = Literal[
    "timestamp",
    "date",
    "time",
    "timestamptz",
    "epoch_seconds",
    "epoch_milliseconds",
    "epoch_microseconds",
    "nanoseconds_from_start",
]
"""The instant-rendering election vocabulary, shared by every attach point
(docs/architecture/date-formats.md)."""

RAW_COUNT: Final = "nanoseconds_from_start"
"""The rendering that is the base layer's own number: it reads no anchor."""

REBASE_STEP: Final = "add rebase: {base_date: <YYYY-MM-DD>, timezone: <zone>}"
"""What gives an export over data without a start date one to render from."""

EPOCH_UNITS: "Final[dict[str, str]]" = {
    "epoch_seconds": "seconds",
    "epoch_milliseconds": "milliseconds",
    "epoch_microseconds": "microseconds",
}
"""Each epoch rendering -> the unit it counts from 1970-01-01 00:00 UTC."""

_MICROSECONDS_PER_UNIT: "Final[dict[str, int]]" = {
    "epoch_seconds": 1_000_000,
    "epoch_milliseconds": 1_000,
    "epoch_microseconds": 1,
}


def is_epoch(render: TemporalRender) -> bool:
    """Whether a rendering is epoch time."""
    return render in EPOCH_UNITS


def is_counted(render: TemporalRender) -> bool:
    """Whether a rendering is a whole number (BIGINT), not a date or a time."""
    return render == RAW_COUNT or is_epoch(render)


def requires_anchor(render: TemporalRender) -> bool:
    """Whether an elected rendering reads the anchor; the raw count does not."""
    return render != RAW_COUNT


def rebase_hint(render: TemporalRender) -> str:
    """What the refusal of an elected rendering without an anchor adds: for an
    epoch rendering, the setting that gives one; else nothing."""
    return f"; {REBASE_STEP}" if is_epoch(render) else ""


TemporalGrain = Literal["second", "minute"]
"""The grain-election vocabulary: the clock resolution every rendered temporal
value truncates to. No election (None) keeps the default µs truncation."""


@dataclass(frozen=True)
class EffectiveAnchor:
    """The resolved wallclock anchor a single export invocation renders through.

    start_instant is the tz-aware datetime that sim_time = 0 maps to; timezone
    localizes it and governs the zone of every rendered timestamp; grain is
    the elected clock resolution rendered values truncate to (None = the
    default µs). The grain rides the anchor because it is a property of the
    one rendering clock, not of any column — every renderer that consumes the
    anchor coarsens uniformly.
    """

    start_instant: datetime  # tz-aware
    timezone: ZoneInfo
    grain: TemporalGrain | None = None


def _resolve_zone(zone_str: str) -> ZoneInfo:
    """Parse an IANA zone string into a ZoneInfo.

    Args:
        zone_str: An IANA timezone string.

    Returns:
        The corresponding ZoneInfo.

    Raises:
        RebaseUnknownTimezone: The zone string is not a known IANA zone.
    """
    try:
        return ZoneInfo(zone_str)
    except (ZoneInfoNotFoundError, KeyError):
        raise RebaseUnknownTimezone(f"unknown IANA timezone: {zone_str!r}") from None


def _parse_sidecar_instant(start_datetime: str) -> datetime:
    """Parse the sidecar's raw start_datetime string to a tz-aware datetime.

    Args:
        start_datetime: Raw ISO-8601 string from the sidecar.

    Returns:
        A tz-aware datetime.

    Raises:
        RebaseInvalidRuntimeAnchor: The string is not a parseable ISO-8601
            tz-aware datetime.
    """
    try:
        dt = datetime.fromisoformat(start_datetime)
    except (ValueError, TypeError):
        raise RebaseInvalidRuntimeAnchor(
            f"sidecar start_datetime is not a parseable ISO-8601 datetime:"
            f" {start_datetime!r}"
        ) from None
    if dt.tzinfo is None:
        raise RebaseInvalidRuntimeAnchor(
            f"sidecar start_datetime is naive (no timezone): {start_datetime!r}"
        )
    return dt


def _localize(base_date: datetime, zone: ZoneInfo) -> datetime:
    """Localize a naive datetime into a zone, rejecting DST gaps and folds.

    Args:
        base_date: A naive datetime.
        zone: The target zone.

    Returns:
        A tz-aware datetime in the given zone.

    Raises:
        RebaseDateUnresolvable: The datetime is nonexistent (DST gap) or
            ambiguous (DST fold).
    """
    # fold=0 for the first occurrence, fold=1 for the second (DST fold)
    candidate = base_date.replace(tzinfo=zone)
    # Normalize through UTC and back to detect gaps: a gap produces a different
    # local time when converted back.
    utc_candidate = candidate.astimezone(timezone.utc)
    back = utc_candidate.astimezone(zone)
    # Strip tzinfo for wall-clock comparison
    if back.replace(tzinfo=None) != base_date:
        raise RebaseDateUnresolvable(
            f"base_date {base_date.isoformat()!r} is nonexistent (DST gap)"
            f" in zone {str(zone)!r}"
        )
    # Detect DST fold: fold=1 gives a different UTC offset than fold=0
    fold0 = base_date.replace(tzinfo=zone, fold=0)
    fold1 = base_date.replace(tzinfo=zone, fold=1)
    if fold0.utcoffset() != fold1.utcoffset():
        raise RebaseDateUnresolvable(
            f"base_date {base_date.isoformat()!r} is ambiguous (DST fold)"
            f" in zone {str(zone)!r}"
        )
    return candidate


def resolve_effective_anchor(
    sidecar_runtime: "RuntimeAnchor | None",
    config_rebase: "RebaseConfig | None",
    cli_base_date: datetime | None,
    cli_timezone: str | None,
) -> EffectiveAnchor | None:
    """Resolve the one effective wallclock anchor for an export invocation.

    Applies CLI-wins precedence to each of base_date and timezone independently,
    then resolves against the sidecar anchor. The single authority that parses
    the sidecar's raw `timezone` / `start_datetime` strings.

    Args:
        sidecar_runtime: The reader's typed `runtime` block, or None when the
            emit's scenario declared no `runtime:` block.
        config_rebase: The export config's `rebase` block, or None when absent.
        cli_base_date: `--base-date` parsed to a datetime, or None when unset.
        cli_timezone: `--timezone` IANA string, or None when unset.

    Returns:
        An EffectiveAnchor when an origin and zone resolve, or None when no
        anchor is determinable (no sidecar runtime and no rebase input) — the
        caller then renders raw sim_time integers.

    Raises:
        RebaseTimezoneUnresolvable: A base_date resolves but no timezone does
            (from CLI, config, or the sidecar).
        RebaseOriginUnresolvable: A timezone override resolves but there is no
            origin to apply it to (no base_date and no sidecar anchor).
        RebaseDateNotNaive: The winning base_date carries tzinfo/offset.
        RebaseDateUnresolvable: localize(base_date, timezone) is nonexistent (DST
            gap) or ambiguous (DST fold).
        RebaseUnknownTimezone: A supplied IANA zone string is not a known zone.
        RebaseInvalidRuntimeAnchor: The sidecar `start_datetime` is needed but is
            not a parseable ISO-8601 tz-aware datetime.
    """
    # No inputs at all → no anchor
    if (
        sidecar_runtime is None
        and config_rebase is None
        and cli_base_date is None
        and cli_timezone is None
    ):
        return None

    # The elected grain (config-only; no CLI surface — elections are config
    # content). It requires a resolved anchor, which holds by construction:
    # a grain-bearing rebase block either resolves below or raises.
    grain: TemporalGrain | None = (
        config_rebase.grain if config_rebase is not None else None
    )

    # Resolve the winning base_date (CLI wins over config)
    winning_base_date: datetime | None = cli_base_date
    if winning_base_date is None and config_rebase is not None:
        winning_base_date = config_rebase.base_date

    # Resolve the winning timezone string (CLI wins over config, config over sidecar)
    winning_tz_str: str | None = cli_timezone
    if winning_tz_str is None and config_rebase is not None:
        winning_tz_str = config_rebase.timezone
    if winning_tz_str is None and sidecar_runtime is not None:
        winning_tz_str = sidecar_runtime.timezone

    # Validate base_date is naive
    if winning_base_date is not None and winning_base_date.tzinfo is not None:
        raise RebaseDateNotNaive(
            "base_date must be naive (no timezone info);"
            f" got {winning_base_date.isoformat()!r}"
        )

    # Case: no base_date override — use sidecar origin or detect conflicts
    if winning_base_date is None:
        if sidecar_runtime is None:
            # No origin anywhere — a timezone or grain override without an
            # origin is an error. (Both winning_base_date and sidecar_runtime
            # are None, so only winning_tz_str / grain can be non-None;
            # all-None inputs are handled above.)
            raise RebaseOriginUnresolvable(
                "a rebase override was supplied but there is no origin"
                " (no base_date and no sidecar anchor)"
            )

        # Sidecar present — parse its instant
        sidecar_instant = _parse_sidecar_instant(sidecar_runtime.start_datetime)

        # Re-zone only (or identity when winning_tz_str is the sidecar's own zone):
        # winning_tz_str is guaranteed non-None here: line 178 assigns
        # sidecar_runtime.timezone (typed str) when winning_tz_str was still None.
        assert winning_tz_str is not None
        zone = _resolve_zone(winning_tz_str)
        rebased_instant = sidecar_instant.astimezone(zone)
        return EffectiveAnchor(
            start_instant=rebased_instant, timezone=zone, grain=grain
        )

    # Case: base_date is set — need a zone
    if winning_tz_str is None:
        raise RebaseTimezoneUnresolvable(
            "base_date resolves but no timezone is determinable"
            " (set rebase.timezone, --timezone, or add a sidecar runtime)"
        )

    zone = _resolve_zone(winning_tz_str)
    start_instant = _localize(winning_base_date, zone)
    return EffectiveAnchor(start_instant=start_instant, timezone=zone, grain=grain)


def render_ts(event_sim_time: int, anchor: EffectiveAnchor | None) -> str | int:
    """Render one event's wallclock timestamp from the effective anchor.

    Adds the elapsed sim_time (nanoseconds) in the absolute UTC frame, then
    projects into the anchor's timezone. Never uses wall-clock arithmetic on
    the zone-aware start_instant (that mis-adds across DST boundaries). The
    ns offset is truncated to whole microseconds before projection (Python
    datetime precision) — the shipped precision rule every Python-side `ts` /
    `_ts` rendering inherits verbatim, so one instant renders byte-identically
    everywhere this function is the renderer. An elected anchor grain then
    truncates the projected local wall clock to whole seconds / minutes — the
    same local-wall-clock truncation `anchor_temporal_expr` compiles in SQL.

    Args:
        event_sim_time: The event sim_time in nanoseconds.
        anchor: The resolved EffectiveAnchor, or None for raw-ns output.

    Returns:
        An offset-bearing ISO-8601 string when the anchor resolves, else the
        raw event_sim_time integer.
    """
    if anchor is None:
        return event_sim_time

    utc_origin = anchor.start_instant.astimezone(timezone.utc)
    elapsed_us = event_sim_time // 1000
    instant_utc = utc_origin + timedelta(microseconds=elapsed_us)
    instant_local = instant_utc.astimezone(anchor.timezone)
    if anchor.grain == "minute":
        instant_local = instant_local.replace(second=0, microsecond=0)
    elif anchor.grain == "second":
        instant_local = instant_local.replace(microsecond=0)
    return instant_local.isoformat()


def _floor_divide(expr: str, divisor: int) -> str:
    """An integer expression divided by `divisor`, rounded down: DuckDB's `//`
    cuts toward zero, a unit late below it."""
    return f"(({expr} - ((({expr}) % {divisor}) + {divisor}) % {divisor}) // {divisor})"


def _epoch_expr(
    anchor: EffectiveAnchor, qualified_source: str, render: TemporalRender
) -> str:
    """A sim-instant as whole units since 1970, rounded down.

    The nanoseconds are floored to the microsecond before the zoned renderer
    reads them, since its own division cuts toward zero; the epoch count is
    then that rendering's, so a grain cuts it as it cuts `timestamptz`.

    Args:
        anchor: The resolved anchor.
        qualified_source: The BIGINT-ns source SQL.
        render: An epoch rendering.

    Returns:
        A BIGINT SQL expression.
    """
    ns = f"CAST({qualified_source} AS BIGINT)"
    floored = f"({_floor_divide(ns, 1000)} * 1000)"
    instant_expr = anchor_temporal_expr(anchor, floored, "timestamptz")
    return _floor_divide(f"epoch_us({instant_expr})", _MICROSECONDS_PER_UNIT[render])


def anchor_temporal_expr(
    anchor: EffectiveAnchor | None,
    qualified_source: str,
    render: TemporalRender,
) -> str:
    """The bare (unaliased) expression of the shared temporal renderer.

    Byte-identical to the expression `render_anchor_temporal_expr` aliases
    today; that function becomes this expression wrapped in `AS
    "<out_name>"` (with its no-anchor pass-through unchanged), so the one
    renderer every wallclock mode shares stays one. The decimal authority's
    posture: bare expression, caller aliases. An elected anchor grain wraps
    the rendering in a local-wall-clock `date_trunc`; no election compiles
    byte-identical SQL to before the grain election existed.

    Args:
        anchor: The resolved anchor; None only for the raw count, which reads
            none.
        qualified_source: The fully table-qualified BIGINT-ns source SQL.
        render: The elected temporal rendering.

    Returns:
        A SQL expression of the elected type (no alias).
    """
    if render == RAW_COUNT:
        return f"CAST({qualified_source} AS BIGINT)"
    assert anchor is not None, "validated: every other rendering has an anchor"
    if is_epoch(render):
        return _epoch_expr(anchor, qualified_source, render)
    zone = str(anchor.timezone)
    origin = anchor.start_instant.isoformat()
    instant_expr = (
        f"TIMESTAMPTZ '{origin}'"
        f" + to_microseconds(CAST({qualified_source} AS BIGINT) // 1000)"
    )
    if render == "timestamptz":
        if anchor.grain is not None:
            # The session zone is pinned to the anchor zone (reader.md § The
            # session-zone pin), so this truncates the local wall clock —
            # identical to the naive family's truncation and to render_ts.
            return f"date_trunc('{anchor.grain}', {instant_expr})"
        return instant_expr

    local_expr = f"timezone('{zone}', {instant_expr})"
    if anchor.grain is not None:
        local_expr = f"date_trunc('{anchor.grain}', {local_expr})"
    if render == "date":
        return f"CAST({local_expr} AS DATE)"
    if render == "time":
        return f"CAST({local_expr} AS TIME)"
    return local_expr


def render_anchor_temporal_expr(
    anchor: EffectiveAnchor | None,
    qualified_source: str,
    out_name: str,
    render: TemporalRender,
) -> str:
    """Render the SQL SELECT fragment for a wallclock value derived from a
    nanosecond sim_time column through the effective anchor, in the elected
    temporal type.

    Generalizes the single-rendering predecessor; the `timestamp` election
    reproduces its expression byte-identically. `date` and `time` project the
    same local wall clock; `timestamptz` renders the absolute instant.
    Interpolations stay pinned: zone = the anchor's IANA key, origin = the
    anchor instant's ISO form. The one renderer every wallclock mode shares.

    When `anchor` is None, `render` is the raw count or the caller-side default
    `timestamp`, and the raw source column is aliased through unchanged (the
    no-anchor path). Callers enforce the elected-rendering-requires-
    anchor rule at validation; a non-default election with a None anchor is a
    caller bug.

    Args:
        anchor: The resolved EffectiveAnchor, or None for the no-anchor path.
        qualified_source: The fully table-qualified BIGINT-ns source column SQL
            (e.g. `"_grain"."sim_time"` or `"_versions"."version_start"`).
        out_name: The output column name (the `AS "<out_name>"` alias).
        render: The elected temporal rendering.

    Returns:
        A SQL SELECT-list expression fragment ending in `AS "<out_name>"`.
    """
    if anchor is None:
        return f'{qualified_source} AS "{out_name}"'
    return f'{anchor_temporal_expr(anchor, qualified_source, render)} AS "{out_name}"'


def anchor_to_json(anchor: "EffectiveAnchor | None") -> dict[str, str] | None:
    """Serialize the resolved anchor to its canonical JSON-compatible form.

    The one anchor-serialization authority: every JSON surface that records a
    resolved anchor (the incremental fingerprint, the companion manifest)
    reads through this function, so the two documents never disagree on shape.

    Args:
        anchor: The resolved anchor, or None.

    Returns:
        `{"start_instant": <ISO-8601>, "timezone": <IANA key>}`, plus a
        `"grain"` key when a grain is elected (absent otherwise, so a
        no-election anchor serializes byte-identically to before the grain
        election existed), or None when no anchor resolved.
    """
    if anchor is None:
        return None
    serialized = {
        "start_instant": anchor.start_instant.isoformat(),
        "timezone": str(anchor.timezone),
    }
    if anchor.grain is not None:
        serialized["grain"] = anchor.grain
    return serialized
