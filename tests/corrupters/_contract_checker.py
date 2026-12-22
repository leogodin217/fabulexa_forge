"""A second reading of C21 to C24 and C26, in plain Python.

`checked_rules` takes a source bundle, the output of a one-operation corrupt
run over it and the run's defects, and works out which of them each defect
breaks, from three things only: the two bundles' rows, their sidecars, and
the defect's class and location. It shares nothing with
`fabulexa_forge.corrupters.impact`, whose declarations the tests hold to it.

Each rule has **subjects** (a history series, a records identity, a table's
index sequence, an instant, a cell, a hold or a wait). A defect breaks a
rule when a subject is broken in the output and the defect touches what that
subject is judged on. `broken_subjects` finds the broken ones over a whole
bundle, `_touched_subjects` those a defect touches.
"""

from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from functools import cached_property
from typing import TYPE_CHECKING, Any

from fabulexa_forge._sql import quote_identifier
from fabulexa_forge.reader.emit import open_emit

from ._golden_cases import canonical_table_lines

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from pathlib import Path

Row = dict[str, Any]
Subject = tuple[object, ...]

CODES = ("C21", "C22", "C23", "C24", "C26")
"""The checks read here, in the order a defect's `impact` lists them."""

RULES: tuple[str, ...] = ()
"""The rules' names, in the order a defect's `contract_rules` lists them."""

_INSTANTS = {
    "fixed": ("sim_time",),
    "records": ("created_sim_time", "last_mutation_sim_time", "deactivated_at"),
    "membership": ("joined_sim_time", "left_sim_time"),
}
"""The columns that record an instant already reached, per table category; a
`lifecycle_entered` column is one too."""

_SERIES = ("fork_path", "kind", "record_id", "property")

_ROW_KEYS = {
    "fixed": (*_SERIES, "sim_time"),
    "records": ("fork_path", "record_id"),
    "membership": ("fork_path", "record_id", "join_index"),
}
"""The columns a defect's location names a row by, per table category."""

_ADDED = {
    "duplicate_row",
    "near_duplicate_row",
    "conflicting_duplicate_row",
    "phantom_row",
}
_REMOVED = {"deleted_row", "dropped_event", "frozen_series_event"}
_MOVED = {"shifted_event_time", "reordered_event", "tick_collision"}
"""The row-located defect classes, by what happened to the row: a moved
event's location is where it landed."""

_NEVER_NULL = {
    "prop__capacity__units",
    "prop__capacity__allocated",
    "prop__capacity__retiring",
    "prop__capacity__open",
    "prop__capacity__queue",
    "ref_index__capacity__queue",
    "prop__booking__slot_interval",
    "prop__booking__horizon",
    "prop__booking__discipline",
    "prop__booking__next_opening",
    "prop__booking__retiring",
}
"""The capacity and booking columns the contract says are never NULL
(§ Engine-written columns); of the lifecycle columns, the run is."""


@dataclass(frozen=True)
class Table:
    """One table: its sidecar entry and its rows."""

    entry: dict[str, Any]
    rows: list[Row]

    @property
    def name(self) -> str:
        return str(self.entry["name"])

    @property
    def category(self) -> str:
        return str(self.entry["category"])

    def key(self, row: Row) -> Subject:
        """The row's identity, as its location names it."""
        return tuple(row[column] for column in _ROW_KEYS[self.category])

    def located(self, location: dict[str, Any]) -> list[Row]:
        """The rows a defect's location names."""
        keys = location["row"]["keys"]
        return [r for r in self.rows if all(str(r[k]) == v for k, v in keys)]


@dataclass(frozen=True)
class Bundle:
    """A bundle's sidecar and its whole content."""

    sidecar: dict[str, Any]
    tables: dict[str, Table]

    @property
    def slice_at(self) -> int:
        (branch,) = self.sidecar["branches"]
        return int(branch["slice_at"])

    def of_category(self, category: str) -> list[Table]:
        return [t for t in self.tables.values() if t.category == category]

    @cached_property
    def series(self) -> dict[Subject, list[Row]]:
        """`history` by series, each in time order; tied rows by value, a
        NULL last."""
        grouped: dict[Subject, list[Row]] = defaultdict(list)
        for row in self.tables["history"].rows:
            grouped[tuple(row[c] for c in _SERIES)].append(row)
        for rows in grouped.values():
            rows.sort(
                key=lambda r: (r["sim_time"], r["value"] is None, r["value"] or "")
            )
        return grouped

    @cached_property
    def records(self) -> dict[Subject, list[Row]]:
        """Every records row by (kind, fork_path, record_id)."""
        grouped: dict[Subject, list[Row]] = defaultdict(list)
        for table in self.of_category("records"):
            for row in table.rows:
                key = (table.entry["record_kind"], row["fork_path"], row["record_id"])
                grouped[key].append(row)
        return grouped


def _bundle(sidecar_path: Path, lines: Iterable[str]) -> Bundle:
    """A bundle from its `base.json` and its canonical table lines: per table
    a header, then its rows."""
    sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
    entries = {entry["name"]: entry for entry in sidecar["tables"]}
    tables: dict[str, Table] = {}
    columns: list[str] = []
    rows: list[Row] = []
    for line in lines:
        parsed = json.loads(line)
        if isinstance(parsed, dict):
            columns = [name for name, _type in parsed["columns"]]
            rows = []
            tables[parsed["table"]] = Table(entries[parsed["table"]], rows)
        else:
            rows.append(dict(zip(columns, parsed, strict=True)))
    return Bundle(sidecar=sidecar, tables=tables)


def read_bundle(path: Path) -> Bundle:
    """Read the whole bundle at `path`."""
    with open_emit(path) as emit:
        lines = [
            line
            for spec in emit.sidecar.tables()
            for line in canonical_table_lines(
                spec.name,
                emit.query_typed(
                    f"SELECT * FROM {quote_identifier(spec.name)}", ()
                ).data,
            )
        ]
    return _bundle(path / "base.json", lines)


def read_golden(golden_dir: Path) -> Bundle:
    """Read the output bundle a golden directory holds."""
    with (golden_dir / "run.jsonl").open(encoding="utf-8") as lines:
        return _bundle(golden_dir / "base.json", lines)


# ---------------------------------------------------------------------------
# Broken subjects
# ---------------------------------------------------------------------------


def _broken_series(bundle: Bundle) -> Iterator[tuple[str, Subject]]:
    """Series with two rows at one instant, a value repeated, or a NULL after
    the first row of a property not marked `may_be_emptied`."""
    marked = {
        (table.entry["record_kind"], column["name"].removeprefix("prop__"))
        for table in bundle.of_category("records")
        for column in table.entry["columns"]
        if column.get("may_be_emptied")
    }
    for key, rows in bundle.series.items():
        _fork, kind, _record_id, name = key
        if any(
            before["sim_time"] == after["sim_time"]
            or before["value"] == after["value"]
            or (after["value"] is None and (kind, name) not in marked)
            for before, after in zip(rows, rows[1:])
        ):
            yield "C22", key


def _broken_instants(bundle: Bundle) -> Iterator[tuple[str, Subject]]:
    """Instants already reached that lie past the slice."""
    for table in bundle.tables.values():
        instants = [
            *_INSTANTS[table.category],
            *(
                column["name"]
                for column in table.entry["columns"]
                if column.get("engine_written") == "lifecycle_entered"
            ),
        ]
        for row in table.rows:
            for name in instants:
                if row[name] is not None and row[name] > bundle.slice_at:
                    yield "C21", (table.name, table.key(row), name)


def _broken_records(bundle: Bundle) -> Iterator[tuple[str, Subject]]:
    """Identities on several rows, and index sequences with a gap, a repeat
    or a creation time going back."""
    for key, rows in bundle.records.items():
        if len(rows) > 1:
            yield "C23", key
    for table in bundle.of_category("records"):
        for fork in {row["fork_path"] for row in table.rows}:
            rows = [row for row in table.rows if row["fork_path"] == fork]
            rows.sort(key=lambda r: (r["record_index"], r["created_sim_time"]))
            created = [row["created_sim_time"] for row in rows]
            if [row["record_index"] for row in rows] != list(
                range(len(rows))
            ) or created != sorted(created):
                yield "C23", (table.name, fork)


def _never_null(column: dict[str, Any]) -> bool:
    """Whether no value of a column may be NULL: it carries `required`, or the
    contract says the engine-written column is never NULL."""
    tag = column.get("engine_written")
    return bool(
        column.get("required") is True
        or tag == "lifecycle_run"
        or (tag is not None and column["name"] in _NEVER_NULL)
    )


def _outside_declaration(column: dict[str, Any], value: object, text: bool) -> bool:
    """Whether `value` breaks the column's never-NULL, `min` or `max`; `text`
    for a `history` value, which must decode as the column's type."""
    if value is None:
        return _never_null(column)
    if "min" not in column and "max" not in column:
        return False
    if text and column["type"] == "BIGINT" and not re.fullmatch(r"-?\d+", str(value)):
        return True
    try:
        number = float(str(value))
    except ValueError:
        return True
    return (
        math.isnan(number)
        or number < column.get("min", number)
        or number > column.get("max", number)
    )


def _broken_cells(bundle: Bundle) -> Iterator[tuple[str, Subject]]:
    """Declared values and never-NULL engine-written cells, and the `history`
    values of a tracked column so declared."""
    tracked: dict[tuple[str, str], dict[str, Any]] = {}
    for table in bundle.tables.values():
        for column in table.entry["columns"]:
            name = column["name"]
            if table.category == "records" and column.get("history_tracked"):
                tracked[(table.entry["record_kind"], name.removeprefix("prop__"))] = (
                    column
                )
            for row in table.rows:
                if _outside_declaration(column, row[name], False):
                    yield "C24", (table.name, table.key(row), name)
    history = bundle.tables["history"]
    for row in history.rows:
        column = tracked.get((row["kind"], row["property"]))
        if column is not None and _outside_declaration(column, row["value"], True):
            yield "C24", (history.name, history.key(row), "value")


def _run_number(value: str | None) -> int | None:
    """A run series' value as an integer; None when it is not one."""
    if value is None or re.fullmatch(r"\s*[+-]?\d+\s*", value) is None:
        return None
    return int(value)


@dataclass(frozen=True)
class _Hold:
    """How a table of holds or waits names its record, claim and instants."""

    kind: str
    subject: str
    claim: str
    joined: str
    left: str | None
    """None on `engine__waiter`, whose wait ends at its first status other
    than `waiting`."""
    waits: bool


_MEMBER_PAIR = ("member__subject__kind", "member__subject__id")
_TIMING = ("joined_sim_time", "left_sim_time")


def _hold(table: Table) -> _Hold | None:
    """How C26 reads a holders, waiters or `engine__waiter` table; None for
    another."""
    owner, collection = table.entry.get("record_kind"), table.entry.get("property")
    if table.category == "membership" and collection == "capacity__holders":
        return _Hold(*_MEMBER_PAIR, "elem__claim", *_TIMING, waits=False)
    if table.category == "membership" and (owner, collection) == (
        "engine__queue",
        "waiters",
    ):
        return _Hold(*_MEMBER_PAIR, "elem__on_acquired_rule", *_TIMING, waits=True)
    if table.category == "records" and owner == "engine__waiter":
        return _Hold(
            "ref_kind__subject",
            "prop__subject",
            "prop__book_rule",
            "prop__requested_at",
            None,
            waits=True,
        )
    return None


def _hold_read(hold: _Hold) -> frozenset[str]:
    """The columns C26 reads of a hold's table."""
    instants = (hold.joined,) if hold.left is None else (hold.joined, hold.left)
    return frozenset(
        {"fork_path", "record_id", hold.kind, hold.subject, hold.claim, *instants}
    )


def _entry_columns(table: Table) -> set[str]:
    """The columns a table's sidecar entry declares."""
    return {column["name"] for column in table.entry["columns"]}


def _hold_tables(bundle: Bundle) -> Iterator[tuple[Table, _Hold, bool]]:
    """Every table C26 reads, with its reading and whether its entry
    declares every column C26 reads."""
    for table in bundle.tables.values():
        hold = _hold(table)
        if hold is not None:
            yield table, hold, _hold_read(hold) <= _entry_columns(table)


def _claimed_lifecycle(hold: _Hold, row: Row) -> str | None:
    """The lifecycle a row's claim names; None without a claim."""
    claim = row.get(hold.claim)
    return None if claim is None else str(claim).split(":")[0]


def _series(bundle: Bundle, fork: str, kind: str, member: str, name: str) -> list[Row]:
    """One series of `history`, in time order."""
    return bundle.series.get((fork, kind, member, name), [])


def _run_end(
    bundle: Bundle, fork: str, kind: str, member: str, lifecycle: str, joined: int
) -> int | None:
    """When the run the member was in at `joined` ended; None when it was in
    none, or the run goes on."""
    run_rows, state_rows = (
        _series(bundle, fork, kind, member, f"{series}__{lifecycle}")
        for series in ("run", "state")
    )
    begun = [row["sim_time"] for row in run_rows if row["sim_time"] <= joined]
    if not begun:
        return None
    began = max(begun)
    numbers = [_run_number(r["value"]) for r in run_rows if r["sim_time"] == began]
    number = max((n for n in numbers if n is not None), default=0)
    if number < 1:
        return None
    terminal = {
        state["name"]
        for state in bundle.sidecar["lifecycles"][lifecycle]["states"]
        if state["terminal"]
    }
    ends = [
        row["sim_time"]
        for row in state_rows
        if row["sim_time"] >= began and row["value"] in terminal
    ]
    ends += [
        row["sim_time"]
        for row in run_rows
        if row["sim_time"] > began and (_run_number(row["value"]) or 0) > number
    ]
    return min(ends, default=None)


def _state_end(
    bundle: Bundle, fork: str, kind: str, member: str, claim: str, joined: int
) -> int | None:
    """When the member left the state a claim `<L>:<S>:...` names, after
    `joined`; None while it stays, or for a claim of another form."""
    parts = claim.split(":")
    if len(parts) < 3:
        return None
    lifecycle, state = parts[0], parts[1]
    ends = [
        row["sim_time"]
        for row in _series(bundle, fork, kind, member, f"state__{lifecycle}")
        if row["sim_time"] > joined and row["value"] != state
    ] + [
        row["sim_time"]
        for row in _series(bundle, fork, kind, member, f"run__{lifecycle}")
        if row["sim_time"] > joined
    ]
    return min(ends, default=None)


def _status_end(bundle: Bundle, fork: str, request: str) -> int | None:
    """When an `engine__waiter` row stopped waiting; None while it waits."""
    return min(
        (
            row["sim_time"]
            for row in _series(bundle, fork, "engine__waiter", request, "status")
            if row["value"] != "waiting"
        ),
        default=None,
    )


def _outlives(bundle: Bundle, hold: _Hold, row: Row) -> bool:
    """Whether a hold or a wait ends after its record, its run or, a wait,
    its record's stay in the claimed state."""
    fork, kind, member = row["fork_path"], row[hold.kind], row[hold.subject]
    records = bundle.records.get((kind, fork, member), [])
    if not records:
        return False
    joined, claim = row[hold.joined], row[hold.claim]
    left = (
        _status_end(bundle, fork, row["record_id"])
        if hold.left is None
        else row[hold.left]
    )
    ends = [
        holder["deactivated_at"]
        for holder in records
        if holder["deactivated_at"] is not None
        and (hold.left is not None or holder["deactivated_at"] >= joined)
    ]
    lifecycle = _claimed_lifecycle(hold, row)
    types = bundle.sidecar["types"]
    if (
        hold.left is not None
        and lifecycle is not None
        and lifecycle in types.get(kind, {}).get("lifecycles", ())
    ):
        ends.append(_run_end(bundle, fork, kind, member, lifecycle, joined))
    if hold.waits and claim is not None and joined is not None:
        ends.append(_state_end(bundle, fork, kind, member, str(claim), joined))
    return any(end is not None and (left is None or left > end) for end in ends)


def _broken_intervals(bundle: Bundle) -> Iterator[tuple[str, Subject]]:
    """Holds and waits outliving their record, its run or their state; a
    table with rows that lacks a column C26 reads, as a table."""
    for table, hold, readable in _hold_tables(bundle):
        if not readable:
            if table.rows:
                yield "C26", (table.name,)
            continue
        for row in table.rows:
            if _outlives(bundle, hold, row):
                yield "C26", (table.name, table.key(row))


def broken_subjects(bundle: Bundle) -> dict[str, set[Subject]]:
    """Every check's and rule's broken subjects over the whole bundle; one that
    holds everywhere is absent."""
    broken: dict[str, set[Subject]] = defaultdict(set)
    for find in (
        _broken_series,
        _broken_instants,
        _broken_records,
        _broken_cells,
        _broken_intervals,
    ):
        for rule, subject in find(bundle):
            broken[rule].add(subject)
    return dict(broken)


# ---------------------------------------------------------------------------
# What a defect touched
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Touch:
    """What one defect did to one table."""

    table: Table
    row: Row | None
    """The row it wrote, added or removed; None for a column change."""
    columns: frozenset[str]
    """The cells it wrote; of an added row, those that differ from its source
    (a phantom's is the source row nearest to it); of a column change, the
    column, and the names the entry no longer declares."""
    whole_row: bool
    """Whether it added or removed the row."""


def _edge(column: str) -> str:
    """The name the columns written together share: a reference's id, kind
    and index, or a member pair."""
    if column.startswith("member__"):
        return column.rsplit("__", 1)[0]
    return re.sub(r"^(prop|ref_kind|ref_index)__", "ref__", column)


def _changed(before: Row, after: Row) -> frozenset[str]:
    return frozenset(name for name in after if before[name] != after[name])


def _touch(defect: dict[str, Any], source: Bundle, output: Bundle) -> Touch:
    """What `defect` did, from its class, its location and the two bundles."""
    location, defect_class = defect["location"], defect["class"]
    before, after = (b.tables[location["table"]] for b in (source, output))
    if location["kind"] == "column":
        gone = _entry_columns(before) - _entry_columns(after)
        return Touch(after, None, frozenset({location["column"], *gone}), False)
    if defect_class in _REMOVED:
        return Touch(after, before.located(location)[0], frozenset(), True)
    rows = after.located(location)
    originals = before.located(location)
    if defect_class in _MOVED:
        return Touch(after, rows[0], frozenset({"sim_time"}), False)
    if defect_class == "phantom_row":
        (phantom,) = rows
        differences = [_changed(original, phantom) for original in before.rows]
        return Touch(after, phantom, min(differences, key=len), True)
    if defect_class in _ADDED:
        added = list(rows)
        for original in originals:
            added.remove(original)
        return Touch(after, added[0], _changed(originals[0], added[0]), True)
    (row,), (original,) = rows, originals
    written = _changed(original, row)
    if location["kind"] == "cell":
        edge = _edge(location["column"])
        written = frozenset(name for name in written if _edge(name) == edge)
    return Touch(after, row, written, False)


def _holding(output: Bundle, kind: str, record_id: str) -> Iterator[Subject]:
    """The holds and waits naming one record."""
    for table, hold, readable in _hold_tables(output):
        if readable:
            for held in table.rows:
                if (held[hold.kind], held[hold.subject]) == (kind, record_id):
                    yield table.name, table.key(held)


def _touched_by_records_row(
    touch: Touch, row: Row, output: Bundle
) -> Iterator[tuple[str, Subject]]:
    """The subjects judged on a records row as a whole: its identity, its
    table's index sequence, the holds and waits naming it and, a request,
    the row itself."""
    kind, record_id = touch.table.entry["record_kind"], row["record_id"]
    if touch.whole_row:
        yield "C23", (kind, row["fork_path"], record_id)
    if touch.whole_row or touch.columns & {"record_index", "created_sim_time"}:
        yield "C23", (touch.table.name, row["fork_path"])
    if touch.whole_row or "deactivated_at" in touch.columns:
        for subject in _holding(output, kind, record_id):
            yield "C26", subject
    hold = _hold(touch.table)
    if hold is not None and (touch.whole_row or touch.columns & _hold_read(hold)):
        yield "C26", (touch.table.name, touch.table.key(row))


def _touched_by_event(row: Row, output: Bundle) -> Iterator[tuple[str, Subject]]:
    """The subjects judged on a `history` row: its series, the holds and
    waits whose claim names the lifecycle the series belongs to, and the
    request whose status it is."""
    yield "C22", tuple(row[column] for column in _SERIES)
    for table, hold, readable in _hold_tables(output):
        for held in table.rows if readable else ():
            lifecycle = _claimed_lifecycle(hold, held)
            names = (held.get(hold.kind), held.get(hold.subject))
            if names == (row["kind"], row["record_id"]) and row["property"] in (
                f"state__{lifecycle}",
                f"run__{lifecycle}",
            ):
                yield "C26", (table.name, table.key(held))
            if (
                hold.left is None
                and (row["kind"], row["property"]) == ("engine__waiter", "status")
                and held["record_id"] == row["record_id"]
            ):
                yield "C26", (table.name, table.key(held))


def _touched_subjects(touch: Touch, output: Bundle) -> Iterator[tuple[str, Subject]]:
    """Every subject judged on something `touch` did."""
    table, row = touch.table, touch.row
    for column in touch.columns:
        rows = table.rows if row is None else [row]
        for written in rows:
            cell = (table.name, table.key(written), column)
            yield "C21", cell
            yield "C24", cell
    hold = _hold(table)
    if row is None:
        if hold is not None and touch.columns & _hold_read(hold):
            yield "C26", (table.name,)
            for written in table.rows:
                yield "C26", (table.name, table.key(written))
        return
    if table.category == "records":
        yield from _touched_by_records_row(touch, row, output)
    elif table.category == "fixed":
        yield from _touched_by_event(row, output)
    elif hold is not None and touch.columns & _hold_read(hold) - {"record_id"}:
        yield "C26", (table.name, table.key(row))


def checked_rules(
    source: Bundle, output: Bundle, defects: list[dict[str, Any]]
) -> dict[str, tuple[str, ...]]:
    """The checks of `CODES` and the contract rules each defect of a
    one-operation run breaks.

    Args:
        source: The bundle the run read.
        output: The bundle it wrote.
        defects: The run's defects, as `defects.json` holds them.

    Returns:
        `defect_id` -> the codes in `CODES` order, then the rules' names in
        `RULES` order; empty for none.
    """
    broken = broken_subjects(output)
    checked: dict[str, tuple[str, ...]] = {}
    for defect in defects:
        touch = _touch(defect, source, output)
        hit = {
            rule
            for rule, subject in _touched_subjects(touch, output)
            if subject in broken.get(rule, set())
        }
        checked[defect["defect_id"]] = tuple(
            name for name in (*CODES, *RULES) if name in hit
        )
    return checked


def read_defects(directory: Path) -> list[dict[str, Any]]:
    """The defects of a directory's `defects.json`, as written."""
    manifest = json.loads((directory / "defects.json").read_text(encoding="utf-8"))
    defects: list[dict[str, Any]] = manifest["defects"]
    return defects


def declared_rules(defects: list[dict[str, Any]]) -> dict[str, tuple[str, ...]]:
    """`defect_id` -> the checks of `CODES` in each defect's `impact`, then its
    `contract_rules`, none when it has no such member."""
    return {
        defect["defect_id"]: (
            *(code for code in defect["impact"] if code in CODES),
            *defect.get("contract_rules", ()),
        )
        for defect in defects
    }
