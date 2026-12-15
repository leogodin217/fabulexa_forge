"""A second reading of the nine contract rules, in plain Python.

`checked_rules` takes a source bundle, the output of a one-operation corrupt
run over it and the run's defects, and works out which rules each defect
breaks, from three things only: the two bundles' rows, their sidecars, and
the defect's class and location. It shares nothing with
`fabulexa_forge.corrupters.impact`, whose `contract_rules` the tests hold to
it.

Each rule has **subjects** (a history series, a records identity, a table's
index sequence, a cell, a column entry, a membership row). A defect breaks a
rule when a subject is broken in the output and the defect touches what that
subject is judged on. `broken_subjects` finds the broken ones over a whole
bundle, `_touched_subjects` those a defect touches.
"""

from __future__ import annotations

import json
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

RULES = (
    "history-time-increases",
    "history-value-changes",
    "history-within-slice",
    "one-row-per-record",
    "record-index-dense",
    "declared-value-holds",
    "membership-owner-exists",
    "engine-column-holds-type",
    "interval-within-holder",
)
"""The rules' names, in the order a defect lists them."""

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

_ENGINE_COLUMNS = {
    "prop__capacity__units": ("BIGINT", True),
    "prop__capacity__allocated": ("BIGINT", True),
    "prop__capacity__retiring": ("BOOLEAN", True),
    "prop__capacity__open": ("BOOLEAN", True),
    "prop__capacity__queue": ("VARCHAR", True),
    "ref_index__capacity__queue": ("BIGINT", True),
    "prop__booking__slot_interval": ("BIGINT", True),
    "prop__booking__horizon": ("BIGINT", True),
    "prop__booking__min_lead": ("BIGINT", False),
    "prop__booking__discipline": ("VARCHAR", True),
    "prop__booking__window": ("VARCHAR", False),
    "prop__booking__next_opening": ("BIGINT", True),
    "prop__booking__retiring": ("BOOLEAN", True),
}
"""The contract's capacity and booking columns (§ Engine-written columns):
type, and whether a value is never NULL."""

_LIFECYCLE_COLUMNS = {
    "lifecycle_state": ("VARCHAR", False),
    "lifecycle_run": ("BIGINT", True),
    "lifecycle_entered": ("BIGINT", False),
}
"""The same for the lifecycle columns, by `engine_written`."""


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
    """The three rules of a series."""
    for key, rows in bundle.series.items():
        neighbours = list(zip(rows, rows[1:]))
        if any(a["sim_time"] == b["sim_time"] for a, b in neighbours):
            yield "history-time-increases", key
        if any(a["value"] == b["value"] for a, b in neighbours):
            yield "history-value-changes", key
        if any(row["sim_time"] > bundle.slice_at for row in rows):
            yield "history-within-slice", key


def _broken_records(bundle: Bundle) -> Iterator[tuple[str, Subject]]:
    """Identities on several rows, and index sequences with a gap, a repeat
    or a creation time going back."""
    for key, rows in bundle.records.items():
        if len(rows) > 1:
            yield "one-row-per-record", key
    for table in bundle.of_category("records"):
        for fork in {row["fork_path"] for row in table.rows}:
            rows = [row for row in table.rows if row["fork_path"] == fork]
            rows.sort(key=lambda r: (r["record_index"], r["created_sim_time"]))
            created = [row["created_sim_time"] for row in rows]
            if [row["record_index"] for row in rows] != list(
                range(len(rows))
            ) or created != sorted(created):
                yield "record-index-dense", (table.name, fork)


def _engine_contract(table: Table, column: dict[str, Any]) -> tuple[str, bool] | None:
    """An engine-written column's contract type and whether it is never NULL;
    None for a column the contract's table does not list."""
    name, tag = column["name"], column.get("engine_written")
    if (table.entry.get("engine_written") == "roles" and name == "elem__run") or (
        table.entry.get("record_kind") in ("engine__decision", "engine__waiter")
        and table.category == "records"
        and name == "prop__run"
    ):
        return "BIGINT", False
    if tag is None:
        return None
    if tag == "parent_link":
        return ("BIGINT" if name.startswith("ref_index__") else "VARCHAR"), False
    return _LIFECYCLE_COLUMNS.get(tag, _ENGINE_COLUMNS.get(name))


def _outside_declaration(column: dict[str, Any], value: object) -> bool:
    """Whether `value` breaks the column's `required`, `min` or `max`."""
    if value is None:
        return column.get("required") is True
    if "min" not in column and "max" not in column:
        return False
    number = float(str(value))
    return number < column.get("min", number) or number > column.get("max", number)


def _broken_cells(bundle: Bundle) -> Iterator[tuple[str, Subject]]:
    """Declared values and engine-written columns."""
    for table in bundle.tables.values():
        for column in table.entry["columns"]:
            name = column["name"]
            contract = _engine_contract(table, column)
            if contract is not None and column["type"].upper() != contract[0]:
                yield "engine-column-holds-type", (table.name, None, name)
            for row in table.rows:
                cell = (table.name, table.key(row), name)
                if _outside_declaration(column, row[name]):
                    yield "declared-value-holds", cell
                if contract is not None and contract[1] and row[name] is None:
                    yield "engine-column-holds-type", cell


def _broken_owners(bundle: Bundle) -> Iterator[tuple[str, Subject]]:
    """Membership rows whose owner has no records row."""
    for table in bundle.of_category("membership"):
        for row in table.rows:
            owner = (table.entry["record_kind"], row["fork_path"], row["record_id"])
            if owner not in bundle.records:
                yield "membership-owner-exists", (table.name, table.key(row))


def _run_number(value: str | None) -> int | None:
    """A run series' value as an integer; None when it is not one."""
    if value is None or re.fullmatch(r"\s*[+-]?\d+\s*", value) is None:
        return None
    return int(value)


def _claim_column(table: Table) -> str | None:
    """The claim column of a holders or waiters table; None for another."""
    owner, collection = table.entry.get("record_kind"), table.entry.get("property")
    if table.category != "membership":
        return None
    if collection == "capacity__holders":
        return "elem__claim"
    if (owner, collection) == ("engine__queue", "waiters"):
        return "elem__on_acquired_rule"
    return None


def _claimed_lifecycle(table: Table, row: Row) -> str | None:
    """The lifecycle an interval's claim names; None without a claim."""
    claim = row.get(_claim_column(table) or "")
    return None if claim is None else str(claim).split(":")[0]


def _members(row: Row) -> list[tuple[str, str]]:
    """The (kind, id) each member pair of a membership row names."""
    return [
        (row[name], row[f"{name.removesuffix('__kind')}__id"])
        for name in row
        if name.startswith("member__") and name.endswith("__kind")
    ]


def _run_end(
    bundle: Bundle, fork: str, kind: str, member: str, lifecycle: str, joined: int
) -> int | None:
    """When the run the member was in at `joined` ended; None when it was in
    none, or the run goes on."""
    run_rows, state_rows = (
        [
            row
            for row in bundle.series.get(
                (fork, kind, member, f"{series}__{lifecycle}"), []
            )
            if row["sim_time"] <= bundle.slice_at
        ]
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


def _outlives(bundle: Bundle, table: Table, row: Row) -> bool:
    """Whether an interval ends after its holder's record or run does."""
    fork, lifecycle = row["fork_path"], _claimed_lifecycle(table, row)
    ends: list[int] = []
    for kind, member in _members(row):
        holders = bundle.records.get((kind, fork, member), [])
        if not holders or kind not in bundle.sidecar["types"]:
            continue
        ends += [
            holder["deactivated_at"]
            for holder in holders
            if holder["deactivated_at"] is not None
        ]
        if lifecycle in bundle.sidecar["types"][kind]["lifecycles"]:
            assert lifecycle is not None
            run_end = _run_end(
                bundle, fork, kind, member, lifecycle, row["joined_sim_time"]
            )
            ends += [] if run_end is None else [run_end]
    if not ends:
        return False
    left = row["left_sim_time"]
    return min(ends) <= bundle.slice_at if left is None else left > min(ends)


def _broken_intervals(bundle: Bundle) -> Iterator[tuple[str, Subject]]:
    """Holders and waiters intervals outliving their holder or its run."""
    for table in bundle.of_category("membership"):
        if _claim_column(table) is not None:
            for row in table.rows:
                if _outlives(bundle, table, row):
                    yield "interval-within-holder", (table.name, table.key(row))


def broken_subjects(bundle: Bundle) -> dict[str, set[Subject]]:
    """Every rule's broken subjects over the whole bundle; a rule that holds
    everywhere is absent."""
    broken: dict[str, set[Subject]] = defaultdict(set)
    for find in (
        _broken_series,
        _broken_records,
        _broken_cells,
        _broken_owners,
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
    column."""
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
        return Touch(after, None, frozenset({location["column"]}), False)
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


def _touched_by_records_row(
    touch: Touch, row: Row, output: Bundle
) -> Iterator[tuple[str, Subject]]:
    """The subjects judged on a records row as a whole: its identity, its
    table's index sequence, the rows it owns and the intervals it holds."""
    kind, record_id = touch.table.entry["record_kind"], row["record_id"]
    if touch.whole_row:
        yield "one-row-per-record", (kind, row["fork_path"], record_id)
    if touch.whole_row or touch.columns & {"record_index", "created_sim_time"}:
        yield "record-index-dense", (touch.table.name, row["fork_path"])
    for table in output.of_category("membership"):
        for member_row in table.rows:
            subject = (table.name, table.key(member_row))
            if (
                touch.whole_row
                and table.entry["record_kind"] == kind
                and member_row["record_id"] == record_id
            ):
                yield "membership-owner-exists", subject
            if (touch.whole_row or "deactivated_at" in touch.columns) and (
                (kind, record_id) in _members(member_row)
            ):
                yield "interval-within-holder", subject


def _touched_by_event(row: Row, output: Bundle) -> Iterator[tuple[str, Subject]]:
    """The subjects judged on a `history` row: its series, and the intervals
    whose claim names the lifecycle the series belongs to."""
    for rule in RULES[:3]:
        yield rule, tuple(row[column] for column in _SERIES)
    for table in output.of_category("membership"):
        if _claim_column(table) is None:
            continue
        for interval in table.rows:
            lifecycle = _claimed_lifecycle(table, interval)
            if (row["kind"], row["record_id"]) in _members(interval) and row[
                "property"
            ] in (f"state__{lifecycle}", f"run__{lifecycle}"):
                yield "interval-within-holder", (table.name, table.key(interval))


def _touched_subjects(touch: Touch, output: Bundle) -> Iterator[tuple[str, Subject]]:
    """Every subject judged on something `touch` did."""
    table, row = touch.table, touch.row
    for column in touch.columns:
        rows = table.rows if row is None else [row]
        for written in rows:
            cell = (table.name, table.key(written), column)
            yield "declared-value-holds", cell
            yield "engine-column-holds-type", cell
        if row is None:
            yield "engine-column-holds-type", (table.name, None, column)
    if row is None:
        return
    if table.category == "records":
        yield from _touched_by_records_row(touch, row, output)
    elif table.category == "fixed":
        yield from _touched_by_event(row, output)
    elif touch.columns & {
        "joined_sim_time",
        "left_sim_time",
        _claim_column(table),
        *(name for name in row if name.startswith("member__")),
    }:
        yield "interval-within-holder", (table.name, table.key(row))


def checked_rules(
    source: Bundle, output: Bundle, defects: list[dict[str, Any]]
) -> dict[str, tuple[str, ...]]:
    """The contract rules each defect of a one-operation run breaks.

    Args:
        source: The bundle the run read.
        output: The bundle it wrote.
        defects: The run's defects, as `defects.json` holds them.

    Returns:
        `defect_id` -> the rules' names in `RULES` order, empty for none.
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
        checked[defect["defect_id"]] = tuple(rule for rule in RULES if rule in hit)
    return checked


def read_defects(directory: Path) -> list[dict[str, Any]]:
    """The defects of a directory's `defects.json`, as written."""
    manifest = json.loads((directory / "defects.json").read_text(encoding="utf-8"))
    defects: list[dict[str, Any]] = manifest["defects"]
    return defects


def declared_rules(defects: list[dict[str, Any]]) -> dict[str, tuple[str, ...]]:
    """`defect_id` -> the `contract_rules` each defect declares, empty when it
    has no such member."""
    return {
        defect["defect_id"]: tuple(defect.get("contract_rules", ()))
        for defect in defects
    }
