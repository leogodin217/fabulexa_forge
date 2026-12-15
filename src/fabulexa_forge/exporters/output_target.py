"""Where a run writes: the one rule for every export and file-stream target.

A run creates the directories it needs and refuses to write over what is already
there: a file, or a table inside a `.duckdb` file. The rule is about files and
tables, not directories, so exports of different modes, or two stream configs,
share a directory, and two export configs share a `.duckdb` file.

`fresh_output_target` adds the other half for a full export: one that fails
leaves nothing of its own behind, so the corrected re-run is not refused.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from functools import partial
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterator, Sequence
    from pathlib import Path

    import duckdb as duckdb_mod

from fabulexa_forge._sql import quote_identifier
from fabulexa_forge.errors import ExportRuntimeError, OutputTargetExists
from fabulexa_forge.exporters.companion.artifacts import companion_artifact_paths
from fabulexa_forge.writers.csv import csv_output_paths

_NAMED_IN_REFUSAL = 5
"""How many of the files or tables in the way a refusal names."""


def full_export_files(
    out: Path,
    table_names: Sequence[str],
    mode: str,
    fmt: Literal["csv", "duckdb"],
) -> tuple[Path, ...]:
    """Every file a full export writes.

    Args:
        out: The output directory (csv) or `.duckdb` file path (duckdb).
        table_names: The output tables, in plan order. Empty before the compile:
            the result is then the files known without one.
        mode: The export config's mode literal.
        fmt: The output format.

    Returns:
        Under csv, `csv_output_paths(out, table_names, None)`; under duckdb, `out`.
        Then the README and the manifest (`companion_artifact_paths`).
    """
    data_files = csv_output_paths(out, table_names, None) if fmt == "csv" else (out,)
    return (*data_files, *companion_artifact_paths(out, mode, fmt))


def refuse_existing_files(files: Collection[Path]) -> None:
    """Refuse when a file this run would write is already there.

    Reads the file system only; writes nothing.

    Args:
        files: The files the run will write.

    Raises:
        OutputTargetExists: At least one of `files` exists (as a file, a directory or
            a link). Names up to five, sorted, and counts the rest, and says to remove
            them or write to a new path.
    """
    existing = sorted(str(file) for file in files if os.path.lexists(file))
    if existing:
        raise OutputTargetExists(
            f"output already exists: {_name_first(existing)}"
            " (a run never writes over an earlier one; remove what is there,"
            " or write to a new path)"
        )


def refuse_blocked_directories(files: Collection[Path]) -> None:
    """Refuse when a path that is not a directory stands where one is needed.

    Reads the file system only; writes nothing.

    Args:
        files: The files the run will write.

    Raises:
        ExportRuntimeError: A file's parent exists and is not a directory. Names
            the path.
    """
    for directory in sorted({file.parent for file in files}):
        if os.path.lexists(directory) and not directory.is_dir():
            raise ExportRuntimeError(
                f"the output directory {directory} exists and is not a directory"
            )


def refuse_existing_tables(out: Path, table_names: Sequence[str]) -> None:
    """Refuse when a table this run would write is already in the `.duckdb` file.

    Opens `out` read-only, and only when it exists; writes nothing. Names compare
    without regard to case, and a view counts, as DuckDB's catalog does. The README and
    manifest beside the file do not count: the run rewrites them.

    Args:
        out: The `.duckdb` file path.
        table_names: The output tables. Empty before the compile: only `out` itself
            is then checked.

    Raises:
        OutputTargetExists: `out` is a directory (names it), or holds at least one of
            `table_names`: names the file and up to five tables, sorted, counts the
            rest, and says to remove them or write to a new path.
        ExportRuntimeError: `out` exists and cannot be opened as a DuckDB file.
    """
    if not os.path.exists(out):
        return
    if out.is_dir():
        raise OutputTargetExists(
            f"the .duckdb output path is a directory: {out} (write to a file path)"
        )

    import duckdb

    try:
        with duckdb.connect(str(out), read_only=True) as conn:
            present = _catalog_names(conn)
    except duckdb.Error as exc:
        raise ExportRuntimeError(
            f"cannot open the existing output {out} as a DuckDB file: {exc}"
        ) from exc

    wanted = {_catalog_key(name) for name in table_names}
    existing = sorted(name for name in present if _catalog_key(name) in wanted)
    if existing:
        raise OutputTargetExists(
            f"{out} already holds tables this export writes: {_name_first(existing)}"
            " (a run never writes over an earlier one; remove what is there,"
            " or write to a new path)"
        )


def refuse_existing_outputs(
    out: Path,
    table_names: Sequence[str],
    mode: str,
    fmt: Literal["csv", "duckdb"],
) -> None:
    """Refuse a full export's target by its format's rule.

    csv: `refuse_blocked_directories` (`out` is not a directory), then
    `refuse_existing_files`, over `full_export_files(...)`. duckdb:
    `refuse_existing_tables(out, table_names)`.

    Args:
        out: The output directory (csv) or `.duckdb` file path (duckdb).
        table_names: The output tables; empty before the compile.
        mode: The export config's mode literal.
        fmt: The output format.

    Raises:
        OutputTargetExists, ExportRuntimeError: As the functions its format selects.
    """
    if fmt == "csv":
        files = full_export_files(out, table_names, mode, fmt)
        refuse_blocked_directories(files)
        refuse_existing_files(files)
    else:
        refuse_existing_tables(out, table_names)


def create_output_directories(files: Collection[Path]) -> None:
    """Create each file's parent directory, with its own parents.

    Args:
        files: The files the run will write.

    Raises:
        ExportRuntimeError: A parent exists and is not a directory
            (`refuse_blocked_directories`), or cannot be created. Names the path.
    """
    refuse_blocked_directories(files)
    for directory in sorted({file.parent for file in files}):
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ExportRuntimeError(
                f"cannot create the output directory {directory}: {exc.strerror}"
            ) from exc


@contextmanager
def undo_on_failure(
    undo_steps: Sequence[tuple[str, Callable[[], None]]],
) -> Iterator[None]:
    """Run the undo steps when the body fails, and re-raise the body's error.

    Only an `Exception` is a failure: an interrupt (`KeyboardInterrupt`) undoes
    nothing. Every step runs, in order. A step that itself fails never hides the body's
    error: a note added to that error names what may be left, where, and why.

    Args:
        undo_steps: Each step that removes or restores some of the run's output, after
            the name, with its path, of what is left if the step fails.
    """
    try:
        yield
    except Exception as exc:
        for leftover, undo in undo_steps:
            try:
                undo()
            except Exception as failure:
                exc.add_note(
                    "the failed export could not be fully undone;"
                    f" it may have left {leftover}: {failure}"
                )
        raise


@contextmanager
def fresh_output_target(
    out: Path,
    table_names: Sequence[str],
    mode: str,
    fmt: Literal["csv", "duckdb"],
) -> Iterator[None]:
    """Write a full export whole or not at all.

    On entry: `refuse_existing_outputs(...)`, then `create_output_directories(...)`.
    If the body raises an `Exception`, undoes what the run wrote and re-raises the same
    error (`undo_on_failure`):
      csv: removes every one of the run's files that now exists (entry proved none did).
      duckdb: drops each of `table_names` that now exists in `out` (entry proved none
        did), then removes `out` if it was not there at entry and now holds no table;
        puts the README and the manifest back as they were at entry (their earlier
        bytes, or absent).
    Directories stay. An interrupt (`KeyboardInterrupt`) undoes nothing. An undo that
    itself fails never hides the body's error: the body's error is raised, with the undo
    failure added as a note.

    Args:
        out: The output directory (csv) or `.duckdb` file path (duckdb).
        table_names: Every output table, in plan order.
        mode: The export config's mode literal.
        fmt: The output format.

    Raises:
        OutputTargetExists: As `refuse_existing_outputs`.
        ExportRuntimeError: As `refuse_existing_outputs` and
            `create_output_directories`; or a README or manifest already beside a
            `.duckdb` target cannot be read.
    """
    refuse_existing_outputs(out, table_names, mode, fmt)
    files = full_export_files(out, table_names, mode, fmt)
    create_output_directories(files)

    undo_steps: list[tuple[str, Callable[[], None]]]
    if fmt == "csv":
        undo_steps = [
            (str(file), partial(file.unlink, missing_ok=True)) for file in files
        ]
    else:
        undo_steps = [
            (
                f"tables in {out} ({_name_first(sorted(table_names))})",
                partial(
                    _drop_tables, out, table_names, created=not os.path.lexists(out)
                ),
            ),
            *(
                (
                    f"its own version of {path}",
                    partial(_restore_file, path, _read_if_present(path)),
                )
                for path in companion_artifact_paths(out, mode, fmt)
            ),
        ]

    with undo_on_failure(undo_steps):
        yield


def _name_first(names: list[str]) -> str:
    """Name the first few of `names`, counting the rest."""
    named = ", ".join(names[:_NAMED_IN_REFUSAL])
    rest = len(names) - _NAMED_IN_REFUSAL
    return f"{named} and {rest} more" if rest > 0 else named


def _catalog_key(name: str) -> bytes:
    """A name as DuckDB's catalog compares it: ASCII letters fold, others do not."""
    return name.encode("utf-8").lower()


def _catalog_names(conn: duckdb_mod.DuckDBPyConnection) -> list[str]:
    """Every table and view in the schema an export writes to."""
    rows = conn.execute(
        "SELECT table_name FROM information_schema.tables"
        " WHERE table_catalog = current_database()"
        " AND table_schema = current_schema()"
    ).fetchall()
    return [str(row[0]) for row in rows]


def _drop_tables(out: Path, table_names: Sequence[str], created: bool) -> None:
    """Drop the run's tables from `out`, and `out` itself when the run created it
    and no table is left."""
    if not os.path.exists(out):
        return

    import duckdb

    with duckdb.connect(str(out)) as conn:
        for name in table_names:
            conn.execute(f"DROP TABLE IF EXISTS {quote_identifier(name)}")
        is_empty = not _catalog_names(conn)
    if created and is_empty:
        out.unlink()


def _read_if_present(path: Path) -> bytes | None:
    """The file's bytes, or None when there is no such file."""
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ExportRuntimeError(
            f"cannot read the existing {path}, which this export rewrites:"
            f" {exc.strerror}"
        ) from exc


def _restore_file(path: Path, content: bytes | None) -> None:
    """Put a file back to `content`, or remove it when it was absent."""
    if content is None:
        path.unlink(missing_ok=True)
    elif _read_if_present(path) != content:
        path.write_bytes(content)
