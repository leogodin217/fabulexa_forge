#!/usr/bin/env python3
"""Every-operation corrupt config, generated from an emit's sidecar.

Corrupt configs name tables and columns, and worlds share none beyond
`history`, so no static file can cover every operation on every world. This
tool applies one rule to a sidecar instead: for each of the thirteen operation
kinds it walks the emit's tables (and their columns) in a fixed order and keeps
a target forge's own `validate_corrupt_config` accepts as a one-operation
config. Eligibility is forge's; an operation no target accepts is reported with
the validator's reason. Among eligible targets the generator prefers one where
the operation can land, read from the emit's data through forge's reader: a
NULL cell is never nulled, mutated or dangled; a reference is mis-pointed only
to another real row of its target kind, so a cell whose kind holds no other
record cannot be; a reference is misspelt only where it resolves;
`freeze_series` freezes only a history series of two or more events and
`shift_sim_time`'s `collide` moves only an event with an earlier tick in its
series, so a history of one-event series lands neither; and
`distort_intervals`' `gap` shortens only closed intervals, so an all-NULL
column or an all-open membership table would inject nothing. When no eligible
target can land, the first is kept and the header says so. The two history
operations whose `where` a run can narrow take one: `drop_events` a list, the
two properties with the most history rows, and `freeze_series` a `not_in`,
every property but the first of them, each only where the narrowed rows or
series are enough for the dose to land, else no `where`.
Doses are small and bounded so no table empties and an export of the corrupted
bundle has something to read. The header names the emit by its `base.json`
SHA-256 (forge's own sidecar digest), not its path, so the same bundle gives
the same bytes wherever it lies.

Repo-side only, run through this repo's venv (it imports forge's reader and
corrupt validator):

    uv run python tools/every_operation.py EMIT_DIR OUT.yaml

Exit codes:
    0  the config is written (whatever the coverage)
    1  the emit cannot be opened, or the assembled config fails validation
    2  usage
"""

from __future__ import annotations

import argparse
import itertools
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final, cast

import yaml

from fabulexa_forge._sql import quote_identifier
from fabulexa_forge.config.models import CorruptConfig
from fabulexa_forge.corrupters.validate import validate_corrupt_config
from fabulexa_forge.errors import CorruptValidationError
from fabulexa_forge.reader import ReaderError, open_emit
from fabulexa_forge.reader.emit import compute_sidecar_sha256

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from fabulexa_forge.reader import ColumnSpec, Emit, Sidecar, TableSpec

#: The check's fixed seed: the generated config is a pure function of the emit.
SEED: Final[int] = 2

#: The thirteen operation kinds, in the order the config lists them
#: (`null_cells` after every operation that reads a value cell, so its NULLs
#: never take another operation's units; `schema_drift` last, so no later
#: operation reads a drifted schema).
OPERATIONS: Final[tuple[str, ...]] = (
    "mutate_cells",
    "duplicate_rows",
    "delete_rows",
    "insert_rows",
    "dangle_reference",
    "mispoint_reference",
    "mistype_reference",
    "drop_events",
    "freeze_series",
    "shift_sim_time",
    "distort_intervals",
    "null_cells",
    "schema_drift",
)

#: The dose bounds: a count of at most this many units ...
_MAX_COUNT: Final[int] = 3
#: ... and at most this share of a table's census rows (at least 1).
_MAX_SHARE_PERCENT: Final[int] = 5
#: History and membership tables over this many rows take a rate instead.
_RATE_ABOVE_ROWS: Final[int] = 10_000
_RATE: Final[float] = 0.01

#: The mutation a column's declared type takes (§ mutate_cells eligibility);
#: any other type takes `resample`, which every type admits.
_MUTATION_BY_TYPE: Final[dict[str, dict[str, object]]] = {
    "VARCHAR": {"kind": "typo"},
    "BIGINT": {"kind": "scale", "factor": 10},
    "DOUBLE": {"kind": "scale", "factor": 10},
}
_FALLBACK_MUTATION: Final[dict[str, object]] = {"kind": "resample"}

#: The misspelling `mistype_reference` takes: every id admits it, where `case`
#: changes no all-digit id.
_REFERENCE_MUTATION: Final[dict[str, object]] = {"kind": "typo"}

#: The fields a whole-table operation's kind requires, fixed by its table
#: class: a history series frozen after its first change, a history event
#: collided onto its predecessor tick, a membership interval shortened (`gap`
#: keeps C10 green, so the export after it reads a shifted, not broken, stay).
_TABLE_OPERATION_FIELDS: Final[dict[str, dict[str, object]]] = {
    "freeze_series": {"cut": "after_first"},
    "shift_sim_time": {"shift": {"kind": "collide"}},
    "distort_intervals": {"mode": "gap"},
}

#: The drift a column's declared type takes: a non-text column retyped to text
#: (a cast that cannot fail on any value), a text column renamed.
_DRIFT_TEXT_TYPE: Final[str] = "VARCHAR"
_DRIFT_RENAME_SUFFIX: Final[str] = "__drifted"

#: The operations whose unit is a value cell that is skipped when NULL: a
#: column lands as many units as it holds non-NULL values.
_VALUE_CELL_OPERATIONS: Final[frozenset[str]] = frozenset(
    {"null_cells", "mutate_cells", "dangle_reference"}
)
#: `distort_intervals` `gap`'s unit: a closed interval at least 2 ticks long.
_GAP_UNIT_PREDICATE: Final[str] = (
    '"left_sim_time" IS NOT NULL AND "left_sim_time" - "joined_sim_time" >= 2'
)
#: The `history` series identity: a `(kind, record_id, property)` triple on
#: one `fork_path` (corrupters.md § Family-C vocabulary and populations).
_SERIES_KEY: Final[str] = '"fork_path", "kind", "record_id", "property"'
#: `freeze_series`' unit: a series of at least 2 events, of any property but
#: the parameter's (NULL leaves none out).
_FREEZE_UNITS_SQL: Final[str] = (
    'SELECT count(*) FROM (SELECT 1 FROM "history"'
    f' WHERE "property" IS DISTINCT FROM ? GROUP BY {_SERIES_KEY}'
    " HAVING count(*) >= 2)"
)
#: The (at most) two properties with the most history rows, and how many,
#: ties by name.
_MOST_LOGGED_SQL: Final[str] = (
    'SELECT "property", count(*) FROM "history" GROUP BY "property"'
    ' ORDER BY count(*) DESC, "property" LIMIT 2'
)
#: `shift_sim_time` `collide`'s unit: an event with a predecessor tick, one
#: strictly earlier in its series.
_COLLIDE_UNITS_SQL: Final[str] = (
    'SELECT count(*) FROM (SELECT "sim_time", min("sim_time") OVER'
    f' (PARTITION BY {_SERIES_KEY}) AS "first" FROM "history")'
    ' WHERE "sim_time" > "first"'
)
#: The one table the history operations take.
_HISTORY: Final[str] = "history"
#: The records-table name of a kind (`records__<kind>`).
_RECORDS_PREFIX: Final[str] = "records__"
#: A membership reference's id column and its kind partner: `member__<f>__id`,
#: `member__<f>__kind`.
_MEMBER_PREFIX: Final[str] = "member__"
_MEMBER_ID_SUFFIX: Final[str] = "__id"
_MEMBER_KIND_SUFFIX: Final[str] = "__kind"
#: The operations whose eligible targets are ranked by the units they can land.
_LANDING_OPERATIONS: Final[frozenset[str]] = _VALUE_CELL_OPERATIONS | {
    "mispoint_reference",
    "mistype_reference",
    "distort_intervals",
    "freeze_series",
    "shift_sim_time",
}
#: The landing operations whose rate dose is held to forge's rounding
#: (`takes_dose`); for the others one unit counts as landing a rate.
_ROUNDED_DOSE_OPERATIONS: Final[frozenset[str]] = frozenset(
    {"freeze_series", "mistype_reference"}
)
#: The header note on an operation whose eligible targets all land nothing.
_NO_LANDING: Final[str] = "no target where it can land; first eligible kept"


@dataclass(frozen=True)
class Coverage:
    """One operation's outcome: the target it was injected on, or why none.
    `reason` is also set beside a target the operation cannot land on."""

    operation: str
    target: str | None  # "<table>[.<column>]" when injected
    reason: str | None  # why none or why it cannot land; None when it lands


def dose(table: TableSpec) -> dict[str, float | int]:
    """The amount for an operation on `table`: a rate of 0.01 on a history or
    membership table over 10,000 rows, else a count of at most 3 and at most
    5 % of the table's census rows (at least 1)."""
    if table.category != "records" and table.rows > _RATE_ABOVE_ROWS:
        return {"rate": _RATE}
    return {"count": max(1, min(_MAX_COUNT, table.rows * _MAX_SHARE_PERCENT // 100))}


def takes_dose(amount: dict[str, float | int], units: int) -> bool:
    """Whether a population of `units` takes the whole dose `amount`: at least
    its count, or a rate that draws at least one unit (forge draws
    floor(rate * units))."""
    if "rate" in amount:
        return math.floor(amount["rate"] * units) >= 1
    return units >= amount["count"]


def _tables_holding_rows(
    sidecar: Sidecar, category: str, by_rows: bool
) -> list[TableSpec]:
    """`category`'s tables holding rows, by census rows descending then name
    when `by_rows`, else by name."""
    return sorted(
        (t for t in sidecar.tables() if t.category == category and t.rows > 0),
        key=lambda t: (-t.rows if by_rows else 0, t.name),
    )


def candidate_tables(sidecar: Sidecar) -> list[TableSpec]:
    """Every table holding rows, in walk order: records tables by census rows
    descending then name; the fixed tables (history) by name; membership
    tables by rows descending then name."""
    return [
        *_tables_holding_rows(sidecar, "records", by_rows=True),
        *_tables_holding_rows(sidecar, "fixed", by_rows=False),
        *_tables_holding_rows(sidecar, "membership", by_rows=True),
    ]


def most_logged_properties(emit: Emit) -> dict[str, int]:
    """The (at most) two properties with the most `history` rows, each with its
    rows, most first, ties by name."""
    return {
        cast("str", name): cast("int", rows)
        for name, rows in emit.query(_MOST_LOGGED_SQL, ())
    }


def freezable_series(emit: Emit, left_out: str | None) -> int:
    """The `history` series of 2 or more events, those of the property
    `left_out` (None: no property) not counted."""
    ((units,),) = emit.query(_FREEZE_UNITS_SQL, (left_out,))
    return cast("int", units)


def history_where(
    emit: Emit, table: TableSpec, operation: str
) -> dict[str, object] | None:
    """The `where` of `operation` on `table`: on `history`, `drop_events` lists
    the two most-logged properties, and `freeze_series` leaves the first of
    them out, each only where the rows or series it keeps take the dose
    (`takes_dose`). None otherwise."""
    if table.name != _HISTORY or operation not in ("drop_events", "freeze_series"):
        return None
    logged = most_logged_properties(emit)
    busiest = next(iter(logged))
    where: dict[str, object]
    if operation == "drop_events":
        where = {"property": list(logged)}
        units = sum(logged.values())
    else:
        where = {"property": {"not_in": [busiest]}}
        units = freezable_series(emit, busiest)
    return where if takes_dose(dose(table), units) else None


def _table_target(emit: Emit, table: TableSpec, operation: str) -> dict[str, object]:
    """A whole-table operation's body on `table`."""
    target: dict[str, object] = {"table": table.name}
    where = history_where(emit, table, operation)
    if where is not None:
        target["where"] = where
    extra = _TABLE_OPERATION_FIELDS.get(operation, {})
    return {"target": target, "amount": dose(table), **extra}


def _column_target(
    table: TableSpec, column: ColumnSpec, operation: str
) -> dict[str, object]:
    """A column operation's body on `table`.`column`; `mutate_cells` takes the
    mutation its declared type admits, `mistype_reference` a typo."""
    body: dict[str, object] = {
        "target": {"table": table.name, "columns": [column.name]},
        "amount": dose(table),
    }
    if operation == "mutate_cells":
        body["mutation"] = _MUTATION_BY_TYPE.get(column.type, _FALLBACK_MUTATION)
    elif operation == "mistype_reference":
        body["mutation"] = _REFERENCE_MUTATION
    return body


def _drift_target(table: TableSpec, column: ColumnSpec) -> dict[str, object]:
    """A `schema_drift` body on `table`.`column`: a non-text column retyped to
    text, a text column renamed."""
    if column.type == _DRIFT_TEXT_TYPE:
        drift: dict[str, object] = {
            "rename_to": {column.name: f"{column.name}{_DRIFT_RENAME_SUFFIX}"}
        }
    else:
        drift = {"retype_to": {column.name: _DRIFT_TEXT_TYPE}}
    return {"target": {"table": table.name}, **drift}


_COLUMN_OPERATIONS: Final[frozenset[str]] = frozenset(
    {
        "null_cells",
        "mutate_cells",
        "dangle_reference",
        "mispoint_reference",
        "mistype_reference",
    }
)


@dataclass(frozen=True)
class _Candidate:
    """One target of an operation: its table, its column (None for a
    whole-table operation), its label `<table>[.<column>]` and its config body
    without kind and name."""

    table: TableSpec
    column: ColumnSpec | None
    label: str
    body: dict[str, object]


def candidates(emit: Emit, operation: str) -> Iterator[_Candidate]:
    """Every candidate of `operation`, in walk order."""
    for table in candidate_tables(emit.sidecar):
        if operation == "schema_drift":
            for column in table.columns:
                yield _Candidate(
                    table,
                    column,
                    f"{table.name}.{column.name}",
                    _drift_target(table, column),
                )
        elif operation in _COLUMN_OPERATIONS:
            for column in table.columns:
                yield _Candidate(
                    table,
                    column,
                    f"{table.name}.{column.name}",
                    _column_target(table, column, operation),
                )
        else:
            body = _table_target(emit, table, operation)
            yield _Candidate(table, None, table.name, body)


def _matched_cells_sql(
    table: str, id_column: str, target: str, kind_filter: str, match: str
) -> str:
    """The count of `table`'s non-NULL `id_column` cells (narrowed by
    `kind_filter`) for which the `target` records table holds a `record_id`
    the comparison `match` relates to the cell's: `<>` a donor, another
    record; `=` the record the cell names."""
    return (
        f"SELECT count(*) FROM {table} AS t WHERE t.{id_column} IS NOT NULL"
        f"{kind_filter} AND EXISTS (SELECT 1 FROM {quote_identifier(target)} AS r"
        f' WHERE r."record_id" {match} t.{id_column})'
    )


def mispoint_units(emit: Emit, table: TableSpec, column: ColumnSpec) -> int:
    """The reference cells `mispoint_reference` can land on `table`.`column`:
    those whose target kind's records table holds a `record_id` other than the
    cell's, the operation's donor pool (corrupters.md § What each operation
    breaks)."""
    return _reference_units(emit, table, column, "<>")


def mistype_units(emit: Emit, table: TableSpec, column: ColumnSpec) -> int:
    """The reference cells `mistype_reference` can land on `table`.`column`:
    those that resolve, their target kind's records table holding the cell's
    own id."""
    return _reference_units(emit, table, column, "=")


def _reference_units(
    emit: Emit, table: TableSpec, column: ColumnSpec, match: str
) -> int:
    """The non-NULL reference cells of `table`.`column` (with a non-NULL kind,
    for an any-kind or membership edge) whose target kind's records table holds
    a `record_id` that `match` (`_matched_cells_sql`) relates to the cell's.
    The target is `records__<references>` for a fixed reference, and
    `records__<kind>` of the row's kind value (`ref_kind__<name>`, or a
    membership id's `member__<f>__kind` partner) otherwise; a kind with no
    records table counts nothing."""
    name = quote_identifier(table.name)
    id_column = quote_identifier(column.name)
    present = {t.name for t in emit.sidecar.tables()}
    kind_column = column.references_kind_column
    if column.name.startswith(_MEMBER_PREFIX) and column.name.endswith(
        _MEMBER_ID_SUFFIX
    ):
        kind_column = column.name[: -len(_MEMBER_ID_SUFFIX)] + _MEMBER_KIND_SUFFIX
    if kind_column is None:
        target = f"{_RECORDS_PREFIX}{column.references}"
        if target not in present:
            return 0
        sql = _matched_cells_sql(name, id_column, target, "", match)
        ((units,),) = emit.query(sql, ())
        return cast("int", units)
    kind = quote_identifier(kind_column)
    kinds = emit.query(
        f"SELECT DISTINCT {kind} FROM {name}"
        f" WHERE {id_column} IS NOT NULL AND {kind} IS NOT NULL ORDER BY 1",
        (),
    )
    total = 0
    for (value,) in kinds:
        target = f"{_RECORDS_PREFIX}{value}"
        if target in present:
            kind_filter = f" AND t.{kind} = ?"
            sql = _matched_cells_sql(name, id_column, target, kind_filter, match)
            ((units,),) = emit.query(sql, (value,))
            total += cast("int", units)
    return total


def landing_units(emit: Emit, operation: str, candidate: _Candidate) -> int:
    """The units a landing operation can land on `candidate`, read from the
    emit's data: a column's non-NULL cells (a value-cell operation), its
    mis-pointable (`mispoint_reference`) or resolving (`mistype_reference`)
    reference cells, a history's series of 2 or more events the candidate's
    `where` keeps (`freeze_series`) or events with an earlier tick in their
    series (`shift_sim_time` `collide`), a membership table's closed intervals
    at least 2 ticks long (`distort_intervals`)."""
    table = quote_identifier(candidate.table.name)
    if operation == "freeze_series":
        target = cast("dict[str, object]", candidate.body["target"])
        left_out = next(iter(most_logged_properties(emit)))
        return freezable_series(emit, left_out if "where" in target else None)
    if operation == "shift_sim_time":
        sql = _COLLIDE_UNITS_SQL
    elif candidate.column is None:
        sql = f"SELECT count(*) FROM {table} WHERE {_GAP_UNIT_PREDICATE}"
    elif operation == "mispoint_reference":
        return mispoint_units(emit, candidate.table, candidate.column)
    elif operation == "mistype_reference":
        return mistype_units(emit, candidate.table, candidate.column)
    else:
        sql = f"SELECT count({quote_identifier(candidate.column.name)}) FROM {table}"
    ((units,),) = emit.query(sql, ())
    return cast("int", units)


def operation_entry(operation: str, body: dict[str, object]) -> dict[str, object]:
    """One `operations:` entry: kind, the `every_<operation>` name, then the body."""
    return {"kind": operation, "name": f"every_{operation}", **body}


def config_mapping(operations: Sequence[dict[str, object]]) -> dict[str, object]:
    """The YAML-ready corrupt config over `operations`."""
    return {"seed": SEED, "operations": list(operations)}


def validate_mapping(mapping: dict[str, object], sidecar: Sidecar) -> None:
    """Parse `mapping` as a CorruptConfig and run forge's emit-dependent rules.

    Raises:
        CorruptValidationError: A business rule refuses the config.
        pydantic.ValidationError: The mapping is not a CorruptConfig (a
            generator defect).
    """
    validate_corrupt_config(CorruptConfig.model_validate(mapping), sidecar)


def choose_target(
    emit: Emit, operation: str
) -> tuple[dict[str, object] | None, Coverage]:
    """`operation`'s target among the candidates forge accepts as a
    one-operation config, with its coverage; (None, the first refusal) when
    none is.

    A landing operation takes, in the first table (walk order) holding an
    eligible candidate that can land its dose (at least its count of units;
    under a rate at least 1, or for `freeze_series` and `mistype_reference`
    enough for the rate to draw 1), the candidate landing the most units, ties by
    walk order; when no eligible candidate can land, the first eligible one,
    its coverage saying so. Any other operation takes the first eligible
    candidate."""
    sidecar = emit.sidecar
    first_refusal: str | None = None
    kept: tuple[dict[str, object], str] | None = None
    for _, group in itertools.groupby(
        candidates(emit, operation), key=lambda c: c.table.name
    ):
        landing: list[tuple[int, dict[str, object], str]] = []
        for candidate in group:
            entry = operation_entry(operation, candidate.body)
            try:
                validate_mapping(config_mapping([entry]), sidecar)
            except CorruptValidationError as exc:
                if first_refusal is None:
                    first_refusal = f"{candidate.label}: {exc}"
                continue
            if operation not in _LANDING_OPERATIONS:
                return entry, Coverage(operation, candidate.label, None)
            if kept is None:
                kept = (entry, candidate.label)
            amount = dose(candidate.table)
            units = landing_units(emit, operation, candidate)
            lands = (
                takes_dose(amount, units)
                if operation in _ROUNDED_DOSE_OPERATIONS
                else units >= amount.get("count", 1)
            )
            if lands:
                landing.append((units, entry, candidate.label))
        if landing:
            _, entry, label = max(landing, key=lambda scored: scored[0])
            return entry, Coverage(operation, label, None)
    if kept is not None:
        return kept[0], Coverage(operation, kept[1], _NO_LANDING)
    reason = first_refusal or "the emit has no table holding rows"
    return None, Coverage(
        operation, None, f"no eligible target; first refusal {reason}"
    )


def propose_every_operation(
    emit_dir: Path,
) -> tuple[dict[str, object], list[Coverage]]:
    """A corrupt config covering every operation the emit has an eligible target for.

    Reads the sidecar and data through forge's reader (`open_emit`), never
    `base.json` or `run.duckdb` directly. For each operation, walks candidate targets
    in a fixed order (records tables by census rows descending then name; columns in
    sidecar order; history; membership tables by rows descending) and keeps one that
    forge's `validate_corrupt_config` accepts as a one-operation config: for
    `null_cells`, `mutate_cells` and `dangle_reference` the column in the first table
    with one holding at least the dose's count of non-NULL values (the most, ties by
    sidecar order), for `mispoint_reference` likewise counting the cells with a
    donor and for `mistype_reference` those that resolve, for `distort_intervals`
    the first membership table with a closed interval `gap` can shorten; for
    `freeze_series` and `shift_sim_time` `history` when it holds a series of 2 or
    more events, `freeze_series` and `drop_events` narrowed by `history_where`; else
    (when no target can land, and for every other operation) the first eligible; the
    mutation kind of `mutate_cells`, the `shift` kind and the `distort_intervals`
    mode come from the target's column type and table class. Doses are small and
    bounded: a count of at most 3 and at most 5 % of a table's census rows (at least
    1) on records tables, a rate of 0.01 on history and membership tables over
    10,000 rows, else a count. Every operation is named `every_<operation>`. The
    whole config is validated once more before it is returned.

    Returns:
        (the config as a YAML-ready mapping with `seed: SEED`, one Coverage per
        operation in OPERATIONS order).

    Raises:
        ReaderError: The emit cannot be opened or its version is not the supported one.
        CorruptValidationError: The assembled config fails validation (a generator
            defect: each operation passed alone).
    """
    entries: list[dict[str, object]] = []
    coverage: list[Coverage] = []
    with open_emit(emit_dir) as emit:
        for operation in OPERATIONS:
            entry, covered = choose_target(emit, operation)
            if entry is not None:
                entries.append(entry)
            coverage.append(covered)
        mapping = config_mapping(entries)
        validate_mapping(mapping, emit.sidecar)
    return mapping, coverage


def coverage_line(coverage: Sequence[Coverage]) -> str:
    """`coverage: <injected>/<operations>`, the header line a runner reads."""
    injected = sum(1 for c in coverage if c.target is not None)
    return f"coverage: {injected}/{len(coverage)}"


def coverage_text(c: Coverage) -> str:
    """One operation's outcome: its target, with the reason it cannot land if
    any, or `ineligible` and the reason."""
    if c.target is None:
        return f"ineligible -- {c.reason}"
    return c.target if c.reason is None else f"{c.target} -- {c.reason}"


def render_config(
    sidecar_sha256: str, mapping: dict[str, object], coverage: Sequence[Coverage]
) -> str:
    """The config's YAML under a header naming the emit by its `base.json`
    digest (never a path, so the bytes do not depend on where the emit lies),
    the coverage line and each operation's target or reason."""
    header = [
        "# Every-operation corrupt config, generated by tools/every_operation.py",
        f"# emit: base.json sha256 {sidecar_sha256}",
        f"# {coverage_line(coverage)}",
        *(f"#   {c.operation}: {coverage_text(c)}" for c in coverage),
        "",
    ]
    body = yaml.safe_dump(mapping, sort_keys=False, default_flow_style=False)
    return "\n".join(header) + body


def main(argv: Sequence[str]) -> int:
    """`every_operation.py EMIT_DIR OUT.yaml`: writes the config with a header naming
    the emit (by its `base.json` SHA-256) and each operation's target or reason,
    prints the coverage. Exit 0 written (whatever the coverage), 2 usage, 1 on
    either Raises."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("emit_dir", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args(argv)  # exits 2 on a usage error

    try:
        mapping, coverage = propose_every_operation(args.emit_dir)
        with open_emit(args.emit_dir) as emit:
            digest = compute_sidecar_sha256(emit)
    except (ReaderError, CorruptValidationError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render_config(digest, mapping, coverage), "utf-8")
    print(coverage_line(coverage))
    for c in coverage:
        print(f"  {c.operation}: {coverage_text(c)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
