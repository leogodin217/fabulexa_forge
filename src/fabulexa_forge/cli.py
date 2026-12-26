"""CLI entry point for fabulexa_forge.

Provides the `fabulexa-forge` command with the `validate`, `export`, `init`,
`stream`, `mixer`, `corrupt`, and `compare` verbs.

Usage:
    fabulexa-forge validate <emit_dir>
    fabulexa-forge export <emit_dir> <config_path> <out> --fmt <csv|duckdb>
    fabulexa-forge init <emit_dir> [<out_path>]
    fabulexa-forge stream <emit_dir> <config_path> --fmt jsonl --sink <stdout|file>
        [--out <dir>] [--base-date <iso>] [--timezone <iana>]
    fabulexa-forge mixer <emit_dir> <config_path> --fmt jsonl|debezium
        --bootstrap-servers <addr> [--base-date <iso>] [--timezone <iana>]
        [--speed <n>] [--play|--paused] [--tick <s>]
        [--host <h>] [--port <p>]
    fabulexa-forge corrupt <emit_dir> --config <corrupt.yaml> --out <out_dir>
    fabulexa-forge compare <expected> <actual> [--tables NAME [NAME ...]]
        [--max-row-diffs <n>] [--format text|json]
    fabulexa-forge compare --manifests <previous-manifest.json> <fresh-manifest.json>
        [--format text|json]
    fabulexa-forge datasets list [--format text|json]
    fabulexa-forge datasets get <name> [--dir <dir>] [--force]

Exit codes:
    0  — success
    1  — error (usage, reader, config, or export failure)
    3  — drained (--next found no more windows to emit)

`compare` is a self-contained verdict surface with its own exit-code
contract (0 equal · 1 not equal · 2 input error) — see `_cmd_compare`. Under
`--manifests` the verdict is "no table went to zero" (0) vs "a table went to
zero" (1); row-count deltas are reported, not judged.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, TypeVar, cast

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.datasets import (
    DatasetError,
    get_dataset,
    load_manifest,
    render_dataset_listing,
)
from fabulexa_forge.errors import ExporterError
from fabulexa_forge.reader import open_emit, pin_session_timezone, validate
from fabulexa_forge.reader.errors import ReaderError
from fabulexa_forge.written_time import (
    read_base_date,
    read_length_option,
    read_range_bound,
    read_zone,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from typing import BinaryIO

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import ExportConfig, StreamConfig
    from fabulexa_forge.corrupters.state import CorruptReport
    from fabulexa_forge.exporters.companion.overlay import ReadmeOverlay
    from fabulexa_forge.exporters.query_spec import ExportReport
    from fabulexa_forge.exporters.supplements import ResolvedSupplement
    from fabulexa_forge.notices import Notice, NoticeSink
    from fabulexa_forge.reader.conformance import CheckResult
    from fabulexa_forge.reader.emit import Emit

_DATASETS_GET_TIMEOUT_SECONDS: Final = 30.0
"""Network timeout for `datasets get`'s urllib transport — CLI presentation,
not an author-configured value."""

_Read = TypeVar("_Read")


def _option(read: Callable[[str], _Read]) -> Callable[[str], _Read]:
    """An argparse `type` that prints a reader's own refusal: of a ValueError
    argparse gives the reader's name and not its message.

    Args:
        read: Reads the option's text; its refusal is a ValueError.

    Returns:
        The reader, refusing by `argparse.ArgumentTypeError` (exit 2).
    """
    import argparse

    def read_option(text: str) -> _Read:
        try:
            return read(text)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(str(exc)) from None

    return read_option


def _zone_name(text: str) -> str:
    """A `--timezone` that names a zone, as text: the anchor's precedence reads
    it (`resolve_effective_anchor`)."""
    read_zone(text)
    return text


def _print_check_result(result: "CheckResult") -> None:
    """Print a single check result line to stdout.

    Args:
        result: The check result to print.
    """
    status = "PASS" if result.passed else "FAIL"
    line = f"  {result.check}: {status}"
    if result.messages:
        line += f"  — {result.messages[0]}"
    if result.skips:
        line += f"  [skips: {len(result.skips)}]"
    print(line)


def _run_validate(emit_dir_str: str) -> int:
    """Open an emit and run conformance checks C1–C26, printing each result.

    Args:
        emit_dir_str: Path string to the emit directory.

    Returns:
        0 if all checks passed; 1 otherwise.
    """
    emit_dir = Path(emit_dir_str)
    try:
        with open_emit(emit_dir) as emit:
            report = validate(emit)
    except ReaderError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    for result in report.results:
        _print_check_result(result)

    if report.ok:
        print(f"PASS: all {len(report.results)} checks passed")
        return 0
    else:
        failing = [r.check for r in report.results if not r.passed]
        print(f"FAIL: {len(failing)} check(s) failed: {', '.join(failing)}")
        return 1


def _cmd_validate(args: list[str]) -> int:
    """Dispatch the validate subcommand.

    Args:
        args: Remaining arguments after the 'validate' verb.

    Returns:
        Exit code.
    """
    import argparse

    parser = argparse.ArgumentParser(
        prog="fabulexa-forge validate",
        description="Run C1-C26 conformance checks against an emit.",
    )
    parser.add_argument("emit_dir", type=Path)
    parsed = parser.parse_args(args)
    return _run_validate(str(parsed.emit_dir))


def _print_windowed_report(
    window_label: str, report: "ExportReport", row_counts: "Mapping[str, int]"
) -> None:
    """Print each table's row count written for one window, prefixed by its label.

    Windowed `TableReport` entries carry no row count (an `ExportReport`
    report-assembly rule for windowed invocations, preserved in the
    manifest); `row_counts` -- keyed by the same author-facing output names
    as `report.tables` -- carries the real counts for stdout.

    Args:
        window_label: The window's display label.
        report: The window's per-table report.
        row_counts: Author-facing output name -> real written row count.
    """
    for table in report.tables:
        print(f"  [{window_label}] {table.name}: {row_counts[table.name]} rows")


def _print_full_counts(report: "ExportReport") -> None:
    """Print per-table row counts for a full (non-windowed) export.

    Args:
        report: The invocation's per-table report.
    """
    for table in report.tables:
        print(f"  {table.name}: {table.row_count} rows")


def _resolve_readme_overlay(
    config: "ExportConfig", config_path: Path
) -> "ReadmeOverlay | None":
    """Load `config.readme_overlay`, resolved against the config file's directory.

    Args:
        config: The validated export config.
        config_path: The export-config YAML path, as given on the command line.

    Returns:
        The parsed overlay, or None when `config.readme_overlay` is absent.

    Raises:
        ReadmeOverlayInvalid: The resolved overlay file is missing, unreadable,
            not UTF-8, or violates the slot grammar.
    """
    if config.readme_overlay is None:
        return None
    from fabulexa_forge.exporters.companion import load_readme_overlay

    overlay_path = config_path.parent / config.readme_overlay
    return load_readme_overlay(overlay_path)


def _resolve_supplements(
    config: "ExportConfig",
) -> "tuple[ResolvedSupplement, ...]":
    """Load `config.supplements`, resolved against the config file's
    directory — the sibling of `_resolve_readme_overlay`, run in the same
    place (after the config loads, before the emit opens).

    Args:
        config: The validated export config.

    Returns:
        `load_supplements(config, config.config_dir)` — empty when the
        config declares none.

    Raises:
        SupplementFileMissing / SupplementFileInvalid /
            SupplementHeaderMismatch: per load_supplements.
    """
    from fabulexa_forge.exporters.supplements import load_supplements

    return load_supplements(config, config.config_dir)


def _dispatch_export(
    emit: "Emit",
    config: "ExportConfig",
    out: Path,
    fmt: Literal["csv", "duckdb"],
    anchor: "EffectiveAnchor | None",
    next_window: bool,
    range_from: str | None,
    range_to: str | None,
    notice_sink: "NoticeSink",
    overlay: "ReadmeOverlay | None",
    supplements: "Sequence[ResolvedSupplement]",
) -> int:
    """Run the full, next-window, or explicit-range export for any mode.

    The `--next` / `--from`/`--to` leaves call the incremental driver, which
    dispatches on `config.mode` internally (dimensional vs. source vs. base
    engine compile), threading `overlay` and `supplements` and printing
    per-table row counts from the returned outcome. The full-export leaf
    dispatches here on `config.mode`, threading `overlay` to the matching
    engine and printing counts from its returned report; the dimensional
    leaf also threads `supplements` (a source/base config cannot declare
    any).

    Args:
        emit: The open emit.
        config: The validated export config.
        out: Output directory (csv) or .duckdb file path (duckdb).
        fmt: 'csv' or 'duckdb'.
        anchor: The resolved effective anchor, or None.
        next_window: When True, emit the next incremental window (--next).
        range_from: Inclusive start for an explicit range (--from), or None.
        range_to: Exclusive end for an explicit range (--to), or None.
        notice_sink: Receiver for plan notices.
        overlay: The parsed README overlay, or None.
        supplements: The resolved supplements, empty when the config
            declares none.

    Returns:
        0 on a written window/range/full export (per-table row counts
        printed either way, a windowed export's lines prefixed by the
        window label); 3 when --next finds the run drained.
    """
    if next_window:
        from fabulexa_forge.incremental.driver import export_incremental_next

        outcome = export_incremental_next(
            emit, config, out, fmt, anchor, notice_sink, overlay, supplements
        )
        if outcome.status == "drained":
            print("drained: no more windows to emit")
            return 3
        assert outcome.window is not None
        assert outcome.report is not None
        assert outcome.row_counts is not None
        _print_windowed_report(outcome.window.label, outcome.report, outcome.row_counts)
        return 0

    if range_from is not None and range_to is not None:
        from fabulexa_forge.incremental.driver import export_window
        from fabulexa_forge.incremental.windows import parse_range

        window = parse_range(range_from, range_to, anchor)
        windowed_export = export_window(
            emit,
            config,
            out,
            fmt,
            anchor,
            window,
            None,
            notice_sink,
            overlay,
            supplements,
        )
        _print_windowed_report(
            window.label, windowed_export.report, windowed_export.row_counts
        )
        return 0

    if config.mode == "source":
        from fabulexa_forge.exporters.source.engine import export_source

        report = export_source(emit, config, out, fmt, anchor, notice_sink, overlay)
    elif config.mode == "base":
        from fabulexa_forge.exporters.base.engine import export_base

        report = export_base(emit, config, out, fmt, anchor, notice_sink, overlay)
    else:
        from fabulexa_forge.exporters.dimensional.engine import export_dimensional

        report = export_dimensional(
            emit, config, out, fmt, anchor, notice_sink, overlay, supplements
        )
    _print_full_counts(report)
    return 0


def _print_export_error(exc: ReaderError | ExporterError) -> None:
    """Print an export's error to stderr, then each of its notes on one line.

    A note says what a failed export could not undo (`undo_on_failure`).
    """
    print(f"ERROR: {exc}", file=sys.stderr)
    for note in getattr(exc, "__notes__", ()):
        print(" ".join(note.splitlines()), file=sys.stderr)


def cmd_export(
    emit_dir: Path,
    config_path: Path,
    out: Path,
    fmt: str,
    cli_base_date: datetime | None = None,
    cli_timezone: str | None = None,
    next_window: bool = False,
    range_from: str | None = None,
    range_to: str | None = None,
) -> int:
    """`fabulexa-forge export` — full, next-window, or explicit-range export.

    Dispatches on `config.mode` throughout: `dimensional` routes to the
    dimensional engine; `source` routes to the source engine; `base` routes
    to the base engine. All three support the full export and the `--next` /
    `--from`/`--to` incremental leaves identically — the incremental driver
    dispatches on `config.mode` internally (§ `_dispatch_export`).

    Args:
        emit_dir: Directory holding run.duckdb + base.json.
        config_path: Export-config YAML path.
        out: Output directory (csv) or .duckdb file path (duckdb).
        fmt: 'csv' or 'duckdb'. Any other value is rejected here with a usage
            message on stderr and a non-zero exit, before the emit opens.
        cli_base_date: `--base-date` parsed to a datetime, or None when unset.
        cli_timezone: `--timezone` IANA string, or None when unset.
        next_window: When True, emit the next incremental window (--next).
        range_from: Inclusive start for an explicit range (--from), or None.
        range_to: Exclusive end for an explicit range (--to), or None.

    Returns:
        0 on a written window/range/full export (per-table row counts
        printed for a full export, per-table names for a windowed export,
        prefixed by the window label); 3 when --next finds the run drained;
        1 on any handled error.
    """
    from fabulexa_forge.notices import render_notice_stderr

    # Usage-error checks before the emit opens
    if next_window and (range_from is not None or range_to is not None):
        print(
            "Usage error: --next cannot be combined with --from/--to",
            file=sys.stderr,
        )
        return 1

    if (range_from is None) != (range_to is None):
        print(
            "Usage error: --from and --to must be provided together",
            file=sys.stderr,
        )
        return 1

    if fmt not in {"csv", "duckdb"}:
        print(
            f"Usage error: --fmt must be 'csv' or 'duckdb', got {fmt!r}",
            file=sys.stderr,
        )
        return 1

    from fabulexa_forge.config.loader import load_export_config

    try:
        config = load_export_config(config_path)
        overlay = _resolve_readme_overlay(config, config_path)
        supplements = _resolve_supplements(config)

        with open_emit(emit_dir) as emit:
            sidecar_runtime = emit.sidecar.runtime()
            anchor = resolve_effective_anchor(
                sidecar_runtime, config.rebase, cli_base_date, cli_timezone
            )
            if anchor is not None:
                pin_session_timezone(emit, anchor)
            fmt_lit = cast(Literal["csv", "duckdb"], fmt)

            exit_code = _dispatch_export(
                emit,
                config,
                out,
                fmt_lit,
                anchor,
                next_window,
                range_from,
                range_to,
                render_notice_stderr,
                overlay,
                supplements,
            )

    except (ReaderError, ExporterError) as exc:
        _print_export_error(exc)
        return 1

    return exit_code


def cmd_init(
    emit_dir: Path,
    out_path: Path | None,
    mode: Literal["dimensional", "source", "streaming"],
) -> int:
    """`fabulexa-forge init` — emit a commented candidate config.

    Dispatches on `mode`: 'dimensional' calls
    `exporters.dimensional.init.generate_init_config` (unchanged); 'source'
    calls `exporters.source.init.generate_source_init_config` (design doc §
    Interface Contracts — one state table per kind, one junction per
    membership table, the events stub, the keys proposal); 'streaming' calls
    `exporters.streaming.init.generate_stream_init_config` (design doc §
    `init --mode streaming` inference contract — one live declared stream per
    records kind with rows, the membership-events alternative fully commented, the keys
    proposal self-gated through streaming's own gates). All three are pure
    functions of (emit, code version); output goes to `out_path` or stdout
    exactly as today.

    Args:
        emit_dir: Directory holding run.duckdb + base.json.
        out_path: Where to write the candidate YAML; stdout when None.
        mode: Which mode's proposal engine to run.

    Returns:
        Process exit code (1 on ReaderError / ExporterError, else 0).
    """
    from fabulexa_forge.notices import render_notice_stderr

    try:
        with open_emit(emit_dir) as emit:
            if mode == "dimensional":
                from fabulexa_forge.exporters.dimensional.init import (
                    generate_init_config,
                )

                candidate = generate_init_config(emit, render_notice_stderr)
            elif mode == "source":
                from fabulexa_forge.exporters.source.init import (
                    generate_source_init_config,
                )

                candidate = generate_source_init_config(emit, render_notice_stderr)
            else:
                from fabulexa_forge.exporters.streaming.init import (
                    generate_stream_init_config,
                )

                candidate = generate_stream_init_config(emit, render_notice_stderr)
    except (ReaderError, ExporterError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if out_path is None:
        print(candidate, end="")
    else:
        out_path.write_text(candidate, encoding="utf-8")
        print(f"Wrote candidate config to {out_path}")
    return 0


def _cmd_export(args: list[str]) -> int:
    """Dispatch the export subcommand.

    Args:
        args: Remaining arguments after the 'export' verb.

    Returns:
        Exit code.
    """
    import argparse

    parser = argparse.ArgumentParser(
        prog="fabulexa-forge export",
        description="Run an export config against an emit.",
    )
    parser.add_argument("emit_dir", type=Path)
    parser.add_argument("config_path", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--fmt", required=True)
    parser.add_argument("--base-date", type=_option(read_base_date), default=None)
    parser.add_argument("--timezone", type=_option(_zone_name), default=None)
    parser.add_argument(
        "--next", dest="next_window", action="store_true", default=False
    )
    parser.add_argument(
        "--from", dest="range_from", type=_option(read_range_bound), default=None
    )
    parser.add_argument(
        "--to", dest="range_to", type=_option(read_range_bound), default=None
    )

    parsed = parser.parse_args(args)

    return cmd_export(
        parsed.emit_dir,
        parsed.config_path,
        parsed.out,
        parsed.fmt,
        cli_base_date=parsed.base_date,
        cli_timezone=parsed.timezone,
        next_window=parsed.next_window,
        range_from=parsed.range_from,
        range_to=parsed.range_to,
    )


def cmd_stream(
    emit_dir: Path,
    config_path: Path,
    fmt: str,
    sink: str,
    out: Path | None,
    cli_base_date: datetime | None,
    cli_timezone: str | None,
    cli_speed: float | None = None,
    cli_idle_cap_seconds: float | None = None,
    cli_fast: bool = False,
    cli_bootstrap_servers: str | None = None,
) -> int:
    """`fabulexa-forge stream` — replay the base layer as a CDC event stream.

    As today, plus the kafka sink. After resolving the clock and anchor, when
    sink='kafka' it reads os.environ['FABEXPORT_KAFKA_BOOTSTRAP'] (or None), resolves
    the effective bootstrap-servers via resolve_bootstrap_servers(config.kafka,
    cli_bootstrap_servers, env) inside the (ReaderError, ExporterError) funnel, and
    passes it to stream_export; for stdout/file it passes bootstrap_servers=None.
    Flag-level usage checks (exit 1, before the funnel): --sink must be one of
    stdout|file|kafka; --out is forbidden for stdout and kafka and required for file.
    KafkaRequiresAnchor, KafkaBootstrapUnresolvable, KafkaClientUnavailable, and
    KafkaDeliveryError land in the existing funnel as exit 1.

    Args:
        emit_dir: Directory holding run.duckdb + base.json.
        config_path: Streaming-config YAML path.
        fmt: 'jsonl' or 'debezium'.
        sink: 'stdout', 'file', or 'kafka'.
        out: Output directory; required for file, forbidden for stdout and kafka.
        cli_base_date: --base-date parsed to a datetime, or None.
        cli_timezone: --timezone IANA string, or None.
        cli_speed: --speed value, or None.
        cli_idle_cap_seconds: --idle-cap value, or None.
        cli_fast: True when --fast was given.
        cli_bootstrap_servers: --bootstrap-servers value, or None.

    Returns:
        0 on a delivered stream (per-topic counts printed to stderr under the
        stdout sink, so stdout carries only events, and to stdout under file and
        kafka); 1 on any handled usage/reader/config/export/delivery error.
    """
    import os
    from typing import Literal, cast

    from fabulexa_forge.config.loader import load_stream_config
    from fabulexa_forge.exporters.streaming.driver import stream_export
    from fabulexa_forge.exporters.streaming.pacer import resolve_clock
    from fabulexa_forge.notices import render_notice_stderr

    # Flag-level usage checks — before the funnel
    if fmt not in ("jsonl", "debezium"):
        print(
            f"Usage error: --fmt must be 'jsonl|debezium', got {fmt!r}",
            file=sys.stderr,
        )
        return 1

    if sink not in ("stdout", "file", "kafka"):
        print(
            f"Usage error: --sink must be 'stdout|file|kafka', got {sink!r}",
            file=sys.stderr,
        )
        return 1

    if sink == "file" and out is None:
        print(
            "Usage error: --sink file requires --out <dir>",
            file=sys.stderr,
        )
        return 1

    if sink == "stdout" and out is not None:
        print(
            "Usage error: --sink stdout does not accept --out",
            file=sys.stderr,
        )
        return 1

    if sink == "kafka" and out is not None:
        print(
            "Usage error: --sink kafka does not accept --out",
            file=sys.stderr,
        )
        return 1

    # Clock flag-level usage checks
    if cli_fast and (cli_speed is not None or cli_idle_cap_seconds is not None):
        print(
            "Usage error: --fast cannot be combined with --speed or --idle-cap",
            file=sys.stderr,
        )
        return 1

    if cli_speed is not None and cli_speed <= 0:
        print(
            "Usage error: --speed must be > 0",
            file=sys.stderr,
        )
        return 1

    if cli_idle_cap_seconds is not None and cli_idle_cap_seconds <= 0:
        print(
            "Usage error: --idle-cap must be > 0",
            file=sys.stderr,
        )
        return 1

    try:
        config = load_stream_config(config_path)

        clock = resolve_clock(config.clock, cli_speed, cli_idle_cap_seconds, cli_fast)

        bootstrap_servers: str | None = None
        if sink == "kafka":
            from fabulexa_forge.exporters.streaming.kafka_sink import (
                resolve_bootstrap_servers,
            )

            env_bootstrap = os.environ.get("FABEXPORT_KAFKA_BOOTSTRAP")
            bootstrap_servers = resolve_bootstrap_servers(
                config.kafka, cli_bootstrap_servers, env_bootstrap
            )

        with open_emit(emit_dir) as emit:
            sidecar_runtime = emit.sidecar.runtime()
            anchor = resolve_effective_anchor(
                sidecar_runtime, config.rebase, cli_base_date, cli_timezone
            )

            fmt_lit = cast(Literal["jsonl", "debezium"], fmt)
            sink_lit = cast(Literal["stdout", "file", "kafka"], sink)

            outcome = stream_export(
                emit,
                config,
                fmt_lit,
                sink_lit,
                out,
                anchor,
                render_notice_stderr,
                clock=clock,
                bootstrap_servers=bootstrap_servers,
            )

    except (ReaderError, ExporterError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    # Under the stdout sink, stdout is the event stream and nothing else.
    counts_to = sys.stderr if sink == "stdout" else sys.stdout
    for topic, count in outcome.events_per_topic.items():
        print(f"  {topic}: {count} events", file=counts_to)
    return 0


def _cmd_stream(args: list[str]) -> int:
    """Dispatch the stream subcommand.

    Args:
        args: Remaining arguments after the 'stream' verb.

    Returns:
        Exit code.
    """
    import argparse

    parser = argparse.ArgumentParser(
        prog="fabulexa-forge stream",
        description="Replay the base layer as a CDC event stream.",
    )
    parser.add_argument("emit_dir", type=Path)
    parser.add_argument("config_path", type=Path)
    parser.add_argument("--fmt", required=True)
    parser.add_argument("--sink", required=True)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--base-date", type=_option(read_base_date), default=None)
    parser.add_argument("--timezone", type=_option(_zone_name), default=None)
    parser.add_argument("--speed", type=float, default=None)
    parser.add_argument(
        "--idle-cap",
        dest="idle_cap",
        type=_option(partial(read_length_option, unit="seconds", fraction=True)),
        default=None,
    )
    parser.add_argument("--fast", action="store_true", default=False)
    parser.add_argument(
        "--bootstrap-servers", dest="bootstrap_servers", type=str, default=None
    )

    parsed = parser.parse_args(args)

    return cmd_stream(
        parsed.emit_dir,
        parsed.config_path,
        parsed.fmt,
        parsed.sink,
        parsed.out,
        cli_base_date=parsed.base_date,
        cli_timezone=parsed.timezone,
        cli_speed=parsed.speed,
        cli_idle_cap_seconds=parsed.idle_cap,
        cli_fast=parsed.fast,
        cli_bootstrap_servers=parsed.bootstrap_servers,
    )


def _parse_join_flag(value: str) -> tuple[str, str] | None:
    """Parse a ``--join fact:dim`` flag value into a ``(fact_topic, dim_topic)`` pair.

    Args:
        value: The raw ``--join`` flag value, expected to be ``"fact:dim"``.

    Returns:
        A ``(fact_topic, dim_topic)`` pair, or ``None`` if the value does not
        contain exactly one ``:`` separator with non-empty parts on both sides.
    """
    parts = value.split(":")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        return None
    return (parts[0], parts[1])


def _discard_mixer_repeat_notice(_notice: "Notice") -> None:
    """Drop a notice from one of the mixer's repeat engine passes.

    `cmd_mixer` runs streaming's eager business-rule pass more than once over the
    same (emit, config) — inside `resolve_stream_render`, inside
    `seed_mixer_run`'s `iter_stream_events`, and, with `--consumer`, inside
    `_nonempty_mixer_topics`'s `streams_with_events` — because the render
    surface is self-vetting (§ resolve_stream_render). Every pass discovers the
    same notices; threading `render_notice_stderr` through only `seed_mixer_run`
    keeps the mixer's stderr output at one line per notice, matching every other
    verb (the spec's "both mixer surfaces" unaffected guarantee).
    """


def _nonempty_mixer_topics(
    emit: "Emit",
    config: "StreamConfig",
    anchor: "EffectiveAnchor",
    topic_set: tuple[str, ...],
) -> tuple[str, ...]:
    """Return the topics of topic_set, in its order, that carry at least one event.

    The consumer's gating set. The mixer's buffers start empty — its feed fills
    them during serving — so this asks the engine's per-stream existence query
    (`streams_with_events`), notices discarded as one of the mixer's repeat
    engine passes.

    Args:
        emit: The open emit.
        config: The validated streaming configuration.
        anchor: The resolved effective anchor.
        topic_set: The routed topic set (build_topic_set order).

    Returns:
        The non-empty topics, in topic_set order.

    Raises:
        ExportError: The engine's eager pass failed.
        RunDatabaseError: A stream's existence statement failed.
    """
    from fabulexa_forge.exporters.streaming.engine import streams_with_events

    nonempty = streams_with_events(emit, config, anchor, _discard_mixer_repeat_notice)
    return tuple(t for t in topic_set if t in nonempty)


def cmd_mixer(
    emit_dir: Path,
    config_path: Path,
    fmt: str,
    cli_base_date: datetime | None,
    cli_timezone: str | None,
    cli_speed: float,
    cli_playing: bool,
    cli_tick_seconds: float,
    cli_bootstrap_servers: str | None,
    host: str,
    port: int,
    cli_consumer: bool = False,
    cli_windows: tuple[int, ...] = (),
    cli_joins: tuple[tuple[str, str], ...] = (),
    cli_consumer_group: str | None = None,
    cli_consumer_offset: str = "earliest",
) -> int:
    """`fabulexa-forge mixer` — replay the base layer as a live, operator-mixable
    Kafka feed.

    Runs the synchronous setup phase (load config; resolve bootstrap; open_emit;
    resolve anchor and enforce KafkaRequiresAnchor; build the render closure;
    build the topic set; seed_mixer_run, which primes the feed) inside the
    (ReaderError, ExporterError) funnel, then asyncio.run(serve_mixer(...)) inside
    the same funnel. The emit stays open until serving ends — the feed reads it as
    the buffers fill — and closes after the feed: the feed's close is registered on
    the emit's scope after the emit, so it runs first on every exit path, a setup
    or serve-startup error included.
    Flag-level usage checks (exit 1, before the funnel): --fmt must be jsonl|debezium;
    --speed in [0.1, 1000]; --tick > 0; --port in [1, 65535]; --window / --join
    require --consumer; --window must be > 0; --consumer-offset must be
    earliest|latest. The launch Transport is built from cli_speed / cli_playing.
    Kafka is the sole sink (no --sink choice).

    When cli_consumer is True: after seed_mixer_run, computes the non-empty topic
    set (_nonempty_mixer_topics), parses cli_windows / cli_joins into specs,
    calls seed_consumer_run() to build MixerRunState.consumer, builds a
    ConsumerLaunch (using cli_consumer_group or a fresh unique id, plus
    cli_consumer_offset), and passes it to serve_mixer.

    Args:
        emit_dir: Path to the emit directory (run.duckdb + base.json).
        config_path: Path to the stream config YAML.
        fmt: Output format, must be 'jsonl' or 'debezium'.
        cli_base_date: Optional base date override for anchor resolution.
        cli_timezone: Optional timezone override for anchor resolution.
        cli_speed: Event-time advance per real-time unit; must be in [0.1, 1000].
        cli_playing: Whether the mixer launches in playing state.
        cli_tick_seconds: Loop tick quantum in real seconds; must be > 0.
        cli_bootstrap_servers: Kafka bootstrap servers override.
        host: Host address for uvicorn to bind.
        port: Port for uvicorn to bind; must be in [1, 65535].
        cli_consumer: Enable the consumer instrument (default False).
        cli_windows: Tumbling window sizes in event-time ms (default empty).
        cli_joins: Fact/dimension topic pairings as (fact, dim) tuples (default empty).
        cli_consumer_group: Kafka consumer group id; a fresh unique id if None.
        cli_consumer_offset: Initial offset reset policy; must be
            'earliest' or 'latest'.

    Returns:
        0 on a clean operator-ended session; 1 on any handled usage / reader / config /
        anchor / delivery / serving error.
    """
    import asyncio
    import os
    from typing import Literal, cast

    from fabulexa_forge.config.loader import load_stream_config
    from fabulexa_forge.errors import ExportError
    from fabulexa_forge.exporters.streaming.engine import build_topic_set
    from fabulexa_forge.exporters.streaming.kafka_sink import resolve_bootstrap_servers
    from fabulexa_forge.exporters.streaming.mixer.run_state import MixerRunState
    from fabulexa_forge.exporters.streaming.mixer.scheduler import (
        Transport,
        seed_mixer_run,
    )
    from fabulexa_forge.exporters.streaming.mixer.serve import serve_mixer
    from fabulexa_forge.notices import render_notice_stderr
    from fabulexa_forge.playback.stream_render import resolve_stream_render

    # Flag-level usage checks — before the funnel
    if fmt not in ("jsonl", "debezium"):
        print(
            f"Usage error: --fmt must be 'jsonl|debezium', got {fmt!r}",
            file=sys.stderr,
        )
        return 1

    if not (0.1 <= cli_speed <= 1000):
        print(
            f"Usage error: --speed must be in [0.1, 1000], got {cli_speed!r}",
            file=sys.stderr,
        )
        return 1

    if cli_tick_seconds <= 0:
        print(
            f"Usage error: --tick must be > 0, got {cli_tick_seconds!r}",
            file=sys.stderr,
        )
        return 1

    if not (1 <= port <= 65535):
        print(
            f"Usage error: --port must be in [1, 65535], got {port!r}",
            file=sys.stderr,
        )
        return 1

    if not cli_consumer and cli_windows:
        print(
            "Usage error: --window requires --consumer",
            file=sys.stderr,
        )
        return 1

    if not cli_consumer and cli_joins:
        print(
            "Usage error: --join requires --consumer",
            file=sys.stderr,
        )
        return 1

    for w in cli_windows:
        if w <= 0:
            print(
                f"Usage error: --window must be > 0, got {w!r}",
                file=sys.stderr,
            )
            return 1

    if cli_consumer_offset not in ("earliest", "latest"):
        print(
            f"Usage error: --consumer-offset must be 'earliest' or 'latest',"
            f" got {cli_consumer_offset!r}",
            file=sys.stderr,
        )
        return 1

    with ExitStack() as emit_scope:
        try:
            config = load_stream_config(config_path)

            env_bootstrap = os.environ.get("FABEXPORT_KAFKA_BOOTSTRAP")
            bootstrap_servers = resolve_bootstrap_servers(
                config.kafka, cli_bootstrap_servers, env_bootstrap
            )

            # The emit stays open through serving: the feed reads it as it fills.
            emit = emit_scope.enter_context(open_emit(emit_dir))
            sidecar_runtime = emit.sidecar.runtime()
            anchor = resolve_effective_anchor(
                sidecar_runtime, config.rebase, cli_base_date, cli_timezone
            )

            if anchor is None:
                raise ExportError(
                    "sink 'kafka' requires a resolved effective anchor"
                    " (set rebase.base_date / rebase.timezone, or rely on the sidecar"
                    " runtime anchor); the Kafka record timestamp must be"
                    " epoch-milliseconds"
                )

            topic_set = build_topic_set(config)

            fmt_lit = cast(Literal["jsonl", "debezium"], fmt)
            render = resolve_stream_render(
                emit, config, fmt_lit, anchor, _discard_mixer_repeat_notice
            )
            render_value = render.render_bytes

            launch_transport = Transport(playing=cli_playing, speed=cli_speed)

            feed, buffers, control, frontier = seed_mixer_run(
                emit,
                config,
                anchor,
                launch_transport,
                render_notice_stderr,
            )
            # Closes the feed before the emit on every exit path, setup errors
            # included; serve_mixer's own shutdown close makes this a no-op.
            emit_scope.callback(feed.close)

            state = MixerRunState(
                control=control,
                frontier=frontier,
                buffers=buffers,
                anchor=anchor,
                monotonic=__import__("time").monotonic,
                play_origin_monotonic=None,
                feed=feed,
            )

            consumer_launch = None
            if cli_consumer:
                import uuid

                from fabulexa_forge.exporters.streaming.mixer.consumer import (
                    ConsumerLaunch,
                    JoinSpec,
                    WindowSpec,
                    seed_consumer_run,
                )

                nonempty_topics = _nonempty_mixer_topics(
                    emit, config, anchor, topic_set
                )
                windows = tuple(WindowSpec(size_ms=ms) for ms in cli_windows)
                joins = tuple(
                    JoinSpec(fact_topic=f, dimension_topic=d) for f, d in cli_joins
                )
                content = config.content
                consumer_run_state = seed_consumer_run(
                    topic_set=topic_set,
                    content=content,
                    nonempty_topics=nonempty_topics,
                    windows=windows,
                    joins=joins,
                )
                state.consumer = consumer_run_state

                group_id = (
                    cli_consumer_group
                    if cli_consumer_group is not None
                    else str(uuid.uuid4())
                )
                offset_reset = cast(Literal["earliest", "latest"], cli_consumer_offset)
                consumer_launch = ConsumerLaunch(
                    group_id=group_id, offset_reset=offset_reset
                )

        except (ReaderError, ExporterError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

        try:
            asyncio.run(
                serve_mixer(
                    state=state,
                    render_value=render_value,
                    bootstrap_servers=bootstrap_servers,
                    topic_set=topic_set,
                    tick_seconds=cli_tick_seconds,
                    host=host,
                    port=port,
                    consumer_launch=consumer_launch,
                )
            )
        except (ReaderError, ExporterError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    return 0


def _cmd_mixer(args: list[str]) -> int:
    """Dispatch the mixer subcommand.

    Args:
        args: Remaining arguments after the 'mixer' verb.

    Returns:
        Exit code.
    """
    import argparse

    parser = argparse.ArgumentParser(
        prog="fabulexa-forge mixer",
        description="Replay the base layer as a live, operator-mixable Kafka feed.",
    )
    parser.add_argument("emit_dir", type=Path)
    parser.add_argument("config_path", type=Path)
    parser.add_argument("--fmt", required=True)
    parser.add_argument("--base-date", type=_option(read_base_date), default=None)
    parser.add_argument("--timezone", type=_option(_zone_name), default=None)
    parser.add_argument("--speed", type=float, default=1.0)
    play_group = parser.add_mutually_exclusive_group()
    play_group.add_argument(
        "--play", dest="playing", action="store_true", default=False
    )
    play_group.add_argument("--paused", dest="playing", action="store_false")
    parser.add_argument(
        "--tick",
        dest="tick_seconds",
        type=_option(partial(read_length_option, unit="seconds", fraction=True)),
        default=0.05,
    )
    parser.add_argument(
        "--bootstrap-servers", dest="bootstrap_servers", type=str, default=None
    )
    parser.add_argument("--host", type=str, default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--consumer", action="store_true", default=False)
    parser.add_argument(
        "--window",
        dest="windows",
        type=_option(partial(read_length_option, unit="milliseconds")),
        action="append",
        default=[],
    )
    parser.add_argument("--join", dest="joins", type=str, action="append", default=[])
    parser.add_argument(
        "--consumer-group", dest="consumer_group", type=str, default=None
    )
    parser.add_argument(
        "--consumer-offset", dest="consumer_offset", type=str, default="earliest"
    )

    parsed = parser.parse_args(args)

    # Validate --join format: each must be "fact:dim"
    parsed_joins: list[tuple[str, str]] = []
    for raw in parsed.joins:
        pair = _parse_join_flag(raw)
        if pair is None:
            print(
                f"Usage error: --join must be 'fact:dim', got {raw!r}",
                file=sys.stderr,
            )
            return 1
        parsed_joins.append(pair)

    return cmd_mixer(
        parsed.emit_dir,
        parsed.config_path,
        parsed.fmt,
        cli_base_date=parsed.base_date,
        cli_timezone=parsed.timezone,
        cli_speed=parsed.speed,
        cli_playing=parsed.playing,
        cli_tick_seconds=parsed.tick_seconds,
        cli_bootstrap_servers=parsed.bootstrap_servers,
        host=parsed.host,
        port=parsed.port,
        cli_consumer=parsed.consumer,
        cli_windows=tuple(parsed.windows),
        cli_joins=tuple(parsed_joins),
        cli_consumer_group=parsed.consumer_group,
        cli_consumer_offset=parsed.consumer_offset,
    )


def _cmd_init(args: list[str]) -> int:
    """Dispatch the init subcommand.

    Args:
        args: Remaining arguments after the 'init' verb.

    Returns:
        Exit code.
    """
    import argparse

    parser = argparse.ArgumentParser(
        prog="fabulexa-forge init",
        description="Propose a candidate config from the sidecar.",
    )
    parser.add_argument("emit_dir", type=Path)
    parser.add_argument("out_path", type=Path, nargs="?", default=None)
    parser.add_argument(
        "--mode",
        choices=("dimensional", "source", "streaming"),
        default="dimensional",
    )
    parsed = parser.parse_args(args)
    mode = cast(Literal["dimensional", "source", "streaming"], parsed.mode)
    return cmd_init(parsed.emit_dir, parsed.out_path, mode)


def _print_corrupt_report(report: "CorruptReport") -> None:
    """Print one summary line per applied operation.

    Args:
        report: The per-operation corrupt report, in application order.
    """
    for outcome in report.outcomes:
        print(
            f"  {outcome.kind:<16} tables={','.join(outcome.tables)}"
            f" units_selected={outcome.units_selected}"
            f" units_affected={outcome.units_affected}"
        )


def cmd_corrupt(emit_dir: Path, config_path: Path, out_dir: Path) -> int:
    """`fabulexa-forge corrupt` — apply a corrupter config to an emit.

    Opens the source emit, loads the corrupter config, and runs `corrupt_emit`,
    which writes a broken `run.duckdb` + `base.json` plus the deterministic
    `defects.json` ground-truth manifest into `out_dir` — every break,
    structural or semantic, is declared; every run that passes the self-check
    writes the manifest; there is no flag to suppress it. A self-check failure
    (a check no defect declares — a forge defect) is a CorruptError: exit 1,
    `run.duckdb` + `base.json` written, no `defects.json`.

    Args:
        emit_dir: Directory holding run.duckdb + base.json (the source emit).
        config_path: Corrupter-config YAML path.
        out_dir: Destination directory for run.duckdb + base.json + defects.json.

    Returns:
        0 on success (the per-operation report printed to stdout); 1 on any
        handled error (ConfigError, ReaderError, or CorruptError — all under
        the (ReaderError, ExporterError) funnel cmd_export uses).
    """
    from fabulexa_forge.config.loader import load_corrupt_config
    from fabulexa_forge.corrupters.engine import corrupt_emit

    try:
        config = load_corrupt_config(config_path)
        with open_emit(emit_dir) as emit:
            report = corrupt_emit(emit, config, out_dir)
    except (ReaderError, ExporterError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    _print_corrupt_report(report)
    print(f"Wrote corrupted emit + defects.json to {out_dir}")
    return 0


def _cmd_corrupt(args: list[str]) -> int:
    """Dispatch the corrupt subcommand.

    Args:
        args: Remaining arguments after the 'corrupt' verb.

    Returns:
        Exit code.
    """
    import argparse

    parser = argparse.ArgumentParser(
        prog="fabulexa-forge corrupt",
        description="Apply a corrupter config to an emit.",
    )
    parser.add_argument("emit_dir", type=Path)
    parser.add_argument("--config", dest="config_path", type=Path, required=True)
    parser.add_argument("--out", dest="out_dir", type=Path, required=True)

    parsed = parser.parse_args(args)

    return cmd_corrupt(parsed.emit_dir, parsed.config_path, parsed.out_dir)


def cmd_compare(
    expected: Path,
    actual: Path,
    tables: list[str] | None,
    max_row_diffs: int,
    fmt: str,
) -> int:
    """`fabulexa-forge compare` — verdict + discrepancy report on two datasets.

    Runs `compare_datasets` and prints the rendered report to stdout. Its
    exit-code contract is its own (0/1/2), distinct from every other verb's
    0/1/3 — the compare surface's own boolean-verdict design.

    Args:
        expected: Path to the authoritative DuckDB render.
        actual: Path to a DuckDB file or a CSV directory claiming equivalence.
        tables: `--tables` selection, or None for the full expected-side universe.
        max_row_diffs: Per-table, per-direction listing cap.
        fmt: 'text' or 'json'.

    Returns:
        0 when the two sides compare equal; 1 when they differ (report still
        printed); 2 on a CompareInputError (message on stderr, no report).
    """
    from fabulexa_forge.compare import (
        CompareInputError,
        compare_datasets,
        render_comparison_json,
        render_comparison_text,
    )

    try:
        result = compare_datasets(
            expected, actual, tables=tables, max_row_diffs=max_row_diffs
        )
    except CompareInputError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if fmt == "json":
        print(render_comparison_json(result))
    else:
        print(render_comparison_text(result))
    return 0 if result.equal else 1


def cmd_compare_manifests(previous: Path, fresh: Path, fmt: str) -> int:
    """`fabulexa-forge compare --manifests` — per-table row-count diff between
    two companion manifests.

    Runs `diff_manifest_row_counts` and prints the rendered report to stdout.
    Deltas, appearances and disappearances are reported for a human to judge;
    only a table going to zero (rows in `previous`, none in `fresh`) fails.

    Args:
        previous: The previously published render's `<prefix>-manifest.json`.
        fresh: The fresh render's `<prefix>-manifest.json`.
        fmt: 'text' or 'json'.

    Returns:
        0 when no table went to zero; 1 when one did (report still printed);
        2 on a CompareInputError (message on stderr, no report).
    """
    from fabulexa_forge.compare import (
        CompareInputError,
        diff_manifest_row_counts,
        render_row_count_diff_json,
        render_row_count_diff_text,
    )

    try:
        diff = diff_manifest_row_counts(previous, fresh)
    except CompareInputError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if fmt == "json":
        print(render_row_count_diff_json(diff))
    else:
        print(render_row_count_diff_text(diff))
    return 1 if diff.zeroed else 0


def _cmd_compare(args: list[str]) -> int:
    """Dispatch the compare subcommand.

    Two positionals either way: datasets (`expected actual`) by default, or
    companion manifests (`previous fresh`) under `--manifests`, which rejects
    the dataset-only `--tables` selection.

    Args:
        args: Remaining arguments after the 'compare' verb.

    Returns:
        Exit code.
    """
    import argparse

    parser = argparse.ArgumentParser(
        prog="fabulexa-forge compare",
        description=(
            "Compare two materialized datasets for exact equality, or with"
            " --manifests diff per-table row counts between two companion"
            " manifests (previous, fresh)."
        ),
    )
    parser.add_argument("expected", type=Path, help="dataset, or previous manifest")
    parser.add_argument("actual", type=Path, help="dataset, or fresh manifest")
    parser.add_argument(
        "--manifests",
        action="store_true",
        help="treat the two positionals as <prefix>-manifest.json files and diff"
        " their per-table row counts (exit 1 only when a table went to zero)",
    )
    parser.add_argument("--tables", nargs="+", default=None)
    parser.add_argument("--max-row-diffs", dest="max_row_diffs", type=int, default=10)
    parser.add_argument("--format", choices=("text", "json"), default="text")

    parsed = parser.parse_args(args)

    if parsed.manifests:
        if parsed.tables is not None:
            parser.error("--tables does not apply to --manifests")
        return cmd_compare_manifests(parsed.expected, parsed.actual, parsed.format)

    return cmd_compare(
        parsed.expected,
        parsed.actual,
        parsed.tables,
        parsed.max_row_diffs,
        parsed.format,
    )


def _urllib_transport(url: str) -> "BinaryIO":
    """Open a URL over HTTPS for `datasets get`, with a network timeout.

    The stdlib urllib opener; a monkeypatchable module-level seam so tests
    never touch the network.

    Args:
        url: The dataset entry's URL (https, per DatasetEntry validation).

    Returns:
        A readable, context-managed binary stream.
    """
    import urllib.request

    return cast(
        "BinaryIO", urllib.request.urlopen(url, timeout=_DATASETS_GET_TIMEOUT_SECONDS)
    )


def _print_download_progress(received: int, size_bytes: int) -> None:
    """Print download progress to stderr.

    Args:
        received: Bytes received so far.
        size_bytes: The entry's expected total size.
    """
    print(f"  downloaded {received}/{size_bytes} bytes", file=sys.stderr)


def cmd_datasets_list(fmt: str) -> int:
    """`fabulexa-forge datasets list` — render the published dataset catalog.

    Performs no network I/O: loads the manifest and renders the listing
    straight to stdout.

    Args:
        fmt: 'text' or 'json' (argparse enforces the choice).

    Returns:
        0.
    """
    manifest = load_manifest()
    print(render_dataset_listing(manifest, fmt))
    return 0


def cmd_datasets_get(name: str, target_dir: Path | None, force: bool) -> int:
    """`fabulexa-forge datasets get <name>` — download, verify, and extract a
    published dataset pack.

    Args:
        name: Dataset name to fetch; must match a manifest entry.
        target_dir: `--dir` value, or None for `./<name>`.
        force: `--force` value.

    Returns:
        0 on success (the entry's example commands printed to stdout,
        progress on stderr); 1 on a DatasetError (its message to stderr).
    """
    manifest = load_manifest()
    try:
        result = get_dataset(
            manifest,
            name,
            target_dir,
            force,
            _urllib_transport,
            _print_download_progress,
        )
    except DatasetError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    for command in result.commands:
        print(command)
    return 0


def _cmd_datasets(args: list[str]) -> int:
    """Handle the `datasets` verb: sub-verbs `list` and `get`.

    Follows the existing Verb registry shape: one entry in VERBS; the
    sub-verb split is parsed inside this handler via argparse subparsers
    (prog="fabulexa-forge datasets", so --help/-h satisfy the parametrized
    help tests). A missing or unknown sub-verb is an argparse usage error —
    usage text to stderr, exit 2. Payload (listing, next-step commands) to
    stdout; progress and diagnostics to stderr.

    `list [--format {text,json}]`: load_manifest → render_dataset_listing →
    stdout. No network I/O, ever. `--format` is a required-choice flag whose
    absence means text — argparse surface, not config (CLI presentation
    mirrors the existing `compare --format` flag).

    `get <name> [--dir DIR] [--force]`: load_manifest → get_dataset with the
    stdlib urllib transport (network timeout applied — value is CLI
    presentation) and a stderr progress callback → print the GetResult
    commands to stdout. DatasetError → its message to stderr, exit 1.

    Args:
        args: Remaining arguments after the 'datasets' verb.

    Returns:
        Exit code.
    """
    import argparse

    parser = argparse.ArgumentParser(
        prog="fabulexa-forge datasets",
        description="List or fetch published example dataset packs.",
    )
    subparsers = parser.add_subparsers(dest="subverb", required=True)

    list_parser = subparsers.add_parser("list", help="List published datasets.")
    list_parser.add_argument("--format", choices=("text", "json"), default="text")

    get_parser = subparsers.add_parser(
        "get", help="Download, verify, and extract a dataset pack."
    )
    get_parser.add_argument("name")
    get_parser.add_argument("--dir", dest="target_dir", type=Path, default=None)
    get_parser.add_argument("--force", action="store_true", default=False)

    parsed = parser.parse_args(args)

    if parsed.subverb == "list":
        return cmd_datasets_list(parsed.format)
    return cmd_datasets_get(parsed.name, parsed.target_dir, parsed.force)


@dataclass(frozen=True)
class Verb:
    """A dispatchable fabulexa-forge verb.

    Attributes:
        name: The verb as typed on the command line.
        summary: One-line description, rendered in the top-level verb table.
        handler: Parses the verb's remaining argv and returns its exit code.
            Lets argparse's SystemExit escape; dispatch translates it.
    """

    name: str
    summary: str
    handler: Callable[[list[str]], int]


VERBS: Final[tuple[Verb, ...]] = (
    Verb("validate", "Run C1-C26 conformance checks against an emit.", _cmd_validate),
    Verb("export", "Run an export config against an emit.", _cmd_export),
    Verb(
        "init",
        "Propose a candidate dimensional config from the sidecar.",
        _cmd_init,
    ),
    Verb("stream", "Replay the base layer as a CDC event stream.", _cmd_stream),
    Verb(
        "mixer",
        "Replay the base layer as a live, operator-mixable Kafka feed.",
        _cmd_mixer,
    ),
    Verb("corrupt", "Apply a corrupter config to an emit.", _cmd_corrupt),
    Verb(
        "compare",
        "Compare two datasets for exact equality, or two manifests' row counts.",
        _cmd_compare,
    ),
    Verb(
        "datasets",
        "List or fetch published example dataset packs.",
        _cmd_datasets,
    ),
)
"""The verb registry. The sole source of the verb list -- never a literal."""


def render_usage() -> str:
    """Render the top-level usage block: usage line plus the verb table.

    Returns:
        Multi-line text without a trailing newline, derived from VERBS.
    """
    lines = ["Usage: fabulexa-forge <verb> [args...]", "", "Verbs:"]
    width = max(len(v.name) for v in VERBS)
    for v in VERBS:
        lines.append(f"  {v.name:<{width}}  {v.summary}")
    return "\n".join(lines)


def dispatch(verb: Verb, rest: list[str]) -> int:
    """Run a verb handler, translating argparse's SystemExit into an exit code.

    argparse raises SystemExit(0) after writing --help to stdout, and
    SystemExit(2) after writing a usage error to stderr. Both are control flow,
    not failure; this is the one place that distinction is made.

    Args:
        verb: The registry entry to run.
        rest: Argv after the verb token.

    Returns:
        0 if the handler succeeded or argparse printed help; 2 on a usage error;
        the handler's own non-zero code otherwise.
    """
    try:
        return verb.handler(rest)
    except SystemExit as e:
        if e.code is None or e.code == 0:
            return 0
        return 2


def main(argv: list[str] | None = None) -> int:
    """Entry point for the fabulexa-forge CLI.

    Args:
        argv: Argument list (defaults to sys.argv[1:]).

    Returns:
        Exit code (0 on success, non-zero on failure).
    """
    if argv is None:
        argv = sys.argv[1:]

    if not argv:
        print(render_usage(), file=sys.stderr)
        return 1

    if argv[0] in {"--help", "-h", "help"}:
        print(render_usage())
        return 0

    verb_name = argv[0]
    rest = argv[1:]

    by_name = {v.name: v for v in VERBS}
    v = by_name.get(verb_name)
    if v is None:
        print(f"Unknown verb: {verb_name!r}", file=sys.stderr)
        print(render_usage(), file=sys.stderr)
        return 1

    return dispatch(v, rest)
