#!/usr/bin/env python3
"""Every-operation corrupt config, generated from an emit's sidecar.

Corrupt configs name tables and columns, and worlds share none beyond
`history`, so no static file can cover every operation on every world. This
tool applies one rule to a sidecar instead: for each of the twelve operation
kinds it walks the emit's tables (and their columns) in a fixed order and keeps
the first target forge's own `validate_corrupt_config` accepts as a
one-operation config. Eligibility is forge's; an operation no target accepts is
reported with the validator's reason. Doses are small and bounded so no table
empties and an export of the corrupted bundle has something to read.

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
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

import yaml

from fabulexa_forge.config.models import CorruptConfig
from fabulexa_forge.corrupters.validate import validate_corrupt_config
from fabulexa_forge.errors import CorruptValidationError
from fabulexa_forge.reader import ReaderError, open_emit

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from fabulexa_forge.reader import ColumnSpec, Sidecar, TableSpec

#: The check's fixed seed: the generated config is a pure function of the sidecar.
SEED: Final[int] = 2

#: The twelve operation kinds, in the order the config lists them
#: (`schema_drift` last, so no later operation reads a drifted schema).
OPERATIONS: Final[tuple[str, ...]] = (
    "null_cells",
    "mutate_cells",
    "duplicate_rows",
    "delete_rows",
    "insert_rows",
    "dangle_reference",
    "mispoint_reference",
    "drop_events",
    "freeze_series",
    "shift_sim_time",
    "distort_intervals",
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


@dataclass(frozen=True)
class Coverage:
    """One operation's outcome: the target it was injected on, or why none."""

    operation: str
    target: str | None  # "<table>[.<column>]" when injected
    reason: str | None  # why no target was eligible; None when injected


def dose(table: TableSpec) -> dict[str, float | int]:
    """The amount for an operation on `table`: a rate of 0.01 on a history or
    membership table over 10,000 rows, else a count of at most 3 and at most
    5 % of the table's census rows (at least 1)."""
    if table.category != "records" and table.rows > _RATE_ABOVE_ROWS:
        return {"rate": _RATE}
    return {"count": max(1, min(_MAX_COUNT, table.rows * _MAX_SHARE_PERCENT // 100))}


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


def _table_target(table: TableSpec, operation: str) -> dict[str, object]:
    """A whole-table operation's body on `table`."""
    extra = _TABLE_OPERATION_FIELDS.get(operation, {})
    return {"target": {"table": table.name}, "amount": dose(table), **extra}


def _column_target(
    table: TableSpec, column: ColumnSpec, operation: str
) -> dict[str, object]:
    """A column operation's body on `table`.`column`; `mutate_cells` takes the
    mutation its declared type admits."""
    body: dict[str, object] = {
        "target": {"table": table.name, "columns": [column.name]},
        "amount": dose(table),
    }
    if operation == "mutate_cells":
        body["mutation"] = _MUTATION_BY_TYPE.get(column.type, _FALLBACK_MUTATION)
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
    {"null_cells", "mutate_cells", "dangle_reference", "mispoint_reference"}
)


def candidates(
    sidecar: Sidecar, operation: str
) -> Iterator[tuple[str, dict[str, object]]]:
    """Every candidate of `operation`, in walk order: (the target label
    `<table>[.<column>]`, the operation's config body without kind and name)."""
    for table in candidate_tables(sidecar):
        if operation == "schema_drift":
            for column in table.columns:
                yield f"{table.name}.{column.name}", _drift_target(table, column)
        elif operation in _COLUMN_OPERATIONS:
            for column in table.columns:
                yield (
                    f"{table.name}.{column.name}",
                    _column_target(table, column, operation),
                )
        else:
            yield table.name, _table_target(table, operation)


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


def first_eligible(
    sidecar: Sidecar, operation: str
) -> tuple[dict[str, object] | None, Coverage]:
    """The first candidate of `operation` forge accepts as a one-operation
    config, with its coverage; (None, the first refusal) when none is."""
    first_refusal: str | None = None
    for label, body in candidates(sidecar, operation):
        entry = operation_entry(operation, body)
        try:
            validate_mapping(config_mapping([entry]), sidecar)
        except CorruptValidationError as exc:
            if first_refusal is None:
                first_refusal = f"{label}: {exc}"
            continue
        return entry, Coverage(operation, label, None)
    reason = first_refusal or "the emit has no table holding rows"
    return None, Coverage(
        operation, None, f"no eligible target; first refusal {reason}"
    )


def propose_every_operation(
    emit_dir: Path,
) -> tuple[dict[str, object], list[Coverage]]:
    """A corrupt config covering every operation the emit has an eligible target for.

    Reads the sidecar through forge's reader (`open_emit`), never `base.json` directly.
    For each operation, walks candidate targets in a fixed order (records tables by
    census rows descending then name; columns in sidecar order; history; membership
    tables by rows descending) and keeps the first that forge's
    `validate_corrupt_config` accepts as a one-operation config; the mutation kind of
    `mutate_cells`, the `shift` kind and the `distort_intervals` mode come from the
    target's column type and table class. Doses are small and bounded: a count of at
    most 3 and at most 5 % of a table's census rows (at least 1) on records tables, a
    rate of 0.01 on history and membership tables over 10,000 rows, else a count.
    Every operation is named `every_<operation>`. The whole config is validated once
    more before it is returned.

    Returns:
        (the config as a YAML-ready mapping with `seed: SEED`, one Coverage per
        operation in OPERATIONS order).

    Raises:
        ReaderError: The emit cannot be opened or its version is not the supported one.
        CorruptValidationError: The assembled config fails validation (a generator
            defect: each operation passed alone).
    """
    with open_emit(emit_dir) as emit:
        sidecar = emit.sidecar
    entries: list[dict[str, object]] = []
    coverage: list[Coverage] = []
    for operation in OPERATIONS:
        entry, covered = first_eligible(sidecar, operation)
        if entry is not None:
            entries.append(entry)
        coverage.append(covered)
    mapping = config_mapping(entries)
    validate_mapping(mapping, sidecar)
    return mapping, coverage


def coverage_line(coverage: Sequence[Coverage]) -> str:
    """`coverage: <injected>/<operations>`, the header line a runner reads."""
    injected = sum(1 for c in coverage if c.target is not None)
    return f"coverage: {injected}/{len(coverage)}"


def render_config(
    emit_dir: Path, mapping: dict[str, object], coverage: Sequence[Coverage]
) -> str:
    """The config's YAML under a header naming the emit, the coverage line and
    each operation's target or reason."""
    header = [
        "# Every-operation corrupt config, generated by tools/every_operation.py",
        f"# emit: {emit_dir}",
        f"# {coverage_line(coverage)}",
        *(
            f"#   {c.operation}: {c.target}"
            if c.target is not None
            else f"#   {c.operation}: ineligible -- {c.reason}"
            for c in coverage
        ),
        "",
    ]
    body = yaml.safe_dump(mapping, sort_keys=False, default_flow_style=False)
    return "\n".join(header) + body


def main(argv: Sequence[str]) -> int:
    """`every_operation.py EMIT_DIR OUT.yaml`: writes the config with a header naming
    the emit and each operation's target or reason, prints the coverage.
    Exit 0 written (whatever the coverage), 2 usage, 1 on either Raises."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("emit_dir", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args(argv)  # exits 2 on a usage error

    try:
        mapping, coverage = propose_every_operation(args.emit_dir)
    except (ReaderError, CorruptValidationError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render_config(args.emit_dir, mapping, coverage), "utf-8")
    print(coverage_line(coverage))
    for c in coverage:
        print(f"  {c.operation}: {c.target if c.target is not None else c.reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
