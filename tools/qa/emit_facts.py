#!/usr/bin/env python3
"""An emit's facts page, read through forge's reader.

Profiles one base-layer emit on arrival: its identity (base format version,
branches, runtime anchor), its table census from the sidecar, each declared
type's tracked columns, capacity form, gating, queue sharing and origins, and
its membership tables. The page states facts; it is never a verdict.

Repo-side only, run through this repo's venv (it imports forge's reader, as
`tools/merge_gate.py` does). It reads the sidecar only, the row counts
included, and never opens `run.duckdb` with its own connection.

Usage:
    emit_facts.py <emit_dir> --title T --out PAGE.md

Exit codes:
    0  the page is written
    2  a usage error
    3  the emit cannot be opened (the reader's message on stderr)
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from fabulexa_forge.reader import RECORDS_TABLE_PREFIX, ReaderError, open_emit
from fabulexa_forge.reader.records_columns import PROP_PREFIX

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fabulexa_forge.reader import Sidecar, TypeEntry

#: Exit code for "the emit cannot be opened" (the QA tools' unreadable code).
UNREADABLE_EXIT = 3


@dataclass(frozen=True)
class BranchFacts:
    """One `branches[]` entry: name, parent (None on the trunk), forked_at (None on the
    trunk), slice_at."""

    fork_path: str
    parent: str | None
    forked_at: int | None
    slice_at: int


@dataclass(frozen=True)
class TableFacts:
    """One table of the sidecar: its name, category and declared row count."""

    name: str
    category: str
    rows: int


@dataclass(frozen=True)
class TypeFacts:
    """One declared record type: its tracked columns (temporal class `tracked`, schema
    order), its capacity form (`units`, `booking` or None), whether it is gated (its
    capacity declares `open_when`), its queue's `shared_by` tuple (None when it has no
    queue or no sharing), and its origins as (origin id, form, link column or None)."""

    name: str
    tracked_columns: tuple[str, ...]
    capacity_form: str | None
    gated: bool
    shared_by: tuple[str, ...] | None
    origins: tuple[tuple[str, str, str | None], ...]


@dataclass(frozen=True)
class EmitFacts:
    """Everything the page prints: the emit's base format version, its branches, the
    runtime anchor's start (None when the emit has none), every table with its
    category and row-census rows in sidecar order, the types, and the membership
    tables with rows."""

    base_format_version: int
    branches: tuple[BranchFacts, ...]
    runtime_start: str | None
    tables: tuple[TableFacts, ...]
    types: tuple[TypeFacts, ...]

    @property
    def membership_tables(self) -> tuple[TableFacts, ...]:
        """The membership-category tables, in sidecar order."""
        return tuple(t for t in self.tables if t.category == "membership")


def _type_facts(sidecar: Sidecar, entry: TypeEntry) -> TypeFacts:
    """One type's facts from the sidecar: its records table's tracked columns, its
    capacity, and its origins in origin-list (position) order."""
    columns = sidecar.columns(RECORDS_TABLE_PREFIX + entry.name)
    capacity = entry.capacity
    queue = capacity.queue if capacity is not None else None
    origins = sorted(entry.origins.values(), key=lambda origin: origin.position)
    return TypeFacts(
        name=entry.name,
        tracked_columns=tuple(c.name for c in columns if c.temporal_class == "tracked"),
        capacity_form=capacity.form if capacity is not None else None,
        gated=capacity is not None and capacity.gated,
        shared_by=queue.shared_by if queue is not None else None,
        origins=tuple(
            (
                origin.origin_id,
                origin.form,
                PROP_PREFIX + origin.link if origin.link is not None else None,
            )
            for origin in origins
        ),
    )


def collect_emit_facts(emit_dir: Path) -> EmitFacts:
    """
    Read one emit's facts through `fabulexa_forge.reader.open_emit` and the sidecar view
    it returns. Reads the sidecar only (row census included); never opens `run.duckdb`
    with its own connection.

    Args:
        emit_dir: A directory holding `base.json` and `run.duckdb`.

    Returns:
        The emit's facts, tables and types in sidecar order.

    Raises:
        ReaderError: The emit cannot be opened (missing file, refused version, sidecar
            invalid); propagated from the reader unchanged.
    """
    with open_emit(emit_dir) as emit:
        sidecar = emit.sidecar
    runtime = sidecar.runtime()
    return EmitFacts(
        base_format_version=sidecar.base_format_version,
        branches=tuple(
            BranchFacts(b.fork_path, b.parent, b.forked_at, b.slice_at)
            for b in sidecar.branches()
        ),
        runtime_start=runtime.start_datetime if runtime is not None else None,
        tables=tuple(TableFacts(t.name, t.category, t.rows) for t in sidecar.tables()),
        types=tuple(_type_facts(sidecar, entry) for entry in sidecar.types().values()),
    )


def _null(value: object) -> str:
    """A fact as the page prints it: `null` for None."""
    return "null" if value is None else str(value)


def _names(names: Sequence[str] | None) -> str:
    """Backticked names joined by commas; `none` when there are none."""
    return ", ".join(f"`{name}`" for name in names) if names else "none"


def _type_section(facts: TypeFacts) -> list[str]:
    """One type's section of the page."""
    lines = [
        f"### `{facts.name}`",
        "",
        f"- tracked columns: {_names(facts.tracked_columns)}",
        f"- capacity: {facts.capacity_form or 'none'}",
        f"- gated: {'yes' if facts.gated else 'no'}",
        f"- shared_by: {_names(facts.shared_by)}",
        "- origins:",
    ]
    for origin_id, form, link in facts.origins:
        link_text = f", link `{link}`" if link is not None else ""
        lines.append(f"  - `{origin_id}`: {form}{link_text}")
    lines.append("")
    return lines


def render_emit_facts(facts: EmitFacts, title: str) -> str:
    """
    Render the facts as one Markdown page: identity (version, branches with parent,
    forked_at and slice_at, runtime start), a table census (name, category, rows) with
    the empty tables listed apart, then one section per type (tracked columns, capacity
    form, gated, shared_by, origins with form and link), then the membership tables
    with rows. Deterministic: the same facts give the same bytes.

    Args:
        facts: The collected facts.
        title: The page's H1 text.

    Returns:
        The page, ending in a newline.
    """
    empty = [t.name for t in facts.tables if t.rows == 0]
    lines = [
        f"# {title}",
        "",
        "## Identity",
        "",
        f"- base format {facts.base_format_version}",
        f"- runtime start: {_null(facts.runtime_start)}",
        *(
            f"- branch `{b.fork_path}`: parent {_null(b.parent)}, "
            f"forked_at {_null(b.forked_at)}, slice_at {b.slice_at}"
            for b in facts.branches
        ),
        "",
        "## Tables",
        "",
        "| table | category | rows |",
        "|---|---|---:|",
        *(f"| `{t.name}` | {t.category} | {t.rows} |" for t in facts.tables),
        "",
        f"Empty tables: {_names(empty)}",
        "",
        "## Types",
        "",
    ]
    for type_entry in facts.types:
        lines.extend(_type_section(type_entry))
    lines.extend(
        [
            "## Membership tables",
            "",
            "| table | rows |",
            "|---|---:|",
            *(f"| `{t.name}` | {t.rows} |" for t in facts.membership_tables),
        ]
    )
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    """
    `emit_facts.py <emit_dir> --title T --out PAGE.md`. Writes the page.

    Returns:
        0 when the page is written; 2 on a usage error; 3 when the emit cannot be opened
        (the reader's message on stderr). Not a data verdict: the page states facts.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("emit_dir", type=Path, help="An emit directory")
    parser.add_argument("--title", required=True, help="The page's heading")
    parser.add_argument("--out", required=True, type=Path, help="The page to write")
    args = parser.parse_args(argv)  # exits 2 on a usage error

    try:
        facts = collect_emit_facts(args.emit_dir)
    except ReaderError as exc:
        print(f"unreadable emit: {exc}", file=sys.stderr)
        return UNREADABLE_EXIT
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render_emit_facts(facts, args.title), encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
