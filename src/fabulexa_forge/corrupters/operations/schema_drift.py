"""`schema_drift`: atomic set-semantics column rename / retype / drop.

Each renamed, retyped or dropped column is reported as one draft of one
`ColumnAct`; the engine resolves its impact. See `docs/architecture/corrupters.md`
§ What each operation breaks for the DuckDB `CAST` retype-validity oracle this
handler implements.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fabulexa_forge._sql import is_recognized_sql_type, quote_identifier
from fabulexa_forge.config.models import SchemaDrift
from fabulexa_forge.corrupters.impact.drafts import (
    AppliedOperation,
    ColumnAct,
    DefectDraft,
)
from fabulexa_forge.corrupters.operations._units import column_locator
from fabulexa_forge.corrupters.state import WorkingTable
from fabulexa_forge.corrupters.validate import _apply_drift_to_spec
from fabulexa_forge.errors import CorruptValidationError
from fabulexa_forge.reader.carriage import carry_query

if TYPE_CHECKING:
    import random

    import pyarrow as pa

    from fabulexa_forge.config.models import CorruptOperation
    from fabulexa_forge.corrupters.state import CorruptState
    from fabulexa_forge.reader.sidecar import Sidecar, TableSpec


def _check_no_name_collisions(evolved_spec: "TableSpec", table_name: str) -> None:
    """DriftNoTargetCollision: the evolved catalog names no column twice.

    Catches both a rename map with two sources sharing a target name, and a
    rename target that collides with a surviving (untouched) column — either
    would leave the evolved catalog with a duplicate column name. An
    apply-time backstop: `validate_corrupt_config`'s evolved-schema
    simulation (`_check_drift_no_target_collision`) already rejects this at
    load time.

    Args:
        evolved_spec: The table's TableSpec after folding this drift in.
        table_name: The table name, for the error message.

    Raises:
        CorruptValidationError: Two or more columns of `evolved_spec` share a
            name.
    """
    names = [col.name for col in evolved_spec.columns]
    seen: set[str] = set()
    duplicates: set[str] = set()
    for name in names:
        if name in seen:
            duplicates.add(name)
        seen.add(name)
    if duplicates:
        raise CorruptValidationError(
            f"schema_drift on {table_name!r}: rename produces colliding column"
            f" name(s) {sorted(duplicates)!r}"
        )


def _cast_column(
    state: "CorruptState",
    data: "pa.Table",
    column: str,
    target_type: str,
    table_name: str,
) -> "pa.Table":
    """Cast `column`'s every value to `target_type` via DuckDB `CAST`.

    The one type-validity oracle for `retype_to`: DuckDB performs the cast, so
    an unrecognized type name or an impossible conversion fails here rather
    than being silently coerced (a `TRY_CAST`-to-NULL would fabricate data).

    Args:
        state: The run's working set, whose connection runs the cast.
        data: The working table's current Arrow content.
        column: The column to retype.
        target_type: The DuckDB type literal to cast to.
        table_name: The table name, for the error message.

    Returns:
        The cast column as a table of that one column, aligned with `data`'s
        row order; its field names a `target_type` Arrow cannot return.

    Raises:
        CorruptValidationError: `target_type` is not a recognized DuckDB type,
            or the cast is impossible for some value in `column`.
        duckdb.OutOfMemoryException: The cast runs out of memory; propagated
            unwrapped so `corrupt_emit` attaches the reader's sentence naming
            FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT.
    """
    import duckdb

    if not is_recognized_sql_type(target_type):
        raise CorruptValidationError(
            f"schema_drift on {table_name!r}: cannot retype {column!r} to"
            f" {target_type!r}: not a recognized DuckDB type"
        )

    cq = quote_identifier(column)
    with state.register_relation(data) as relation:
        sql = f"SELECT CAST({cq} AS {target_type}) AS {cq} FROM {relation}"
        try:
            return carry_query(state.connection, sql, ()).data
        except duckdb.OutOfMemoryException:
            raise
        except duckdb.Error as exc:
            raise CorruptValidationError(
                f"schema_drift on {table_name!r}: cannot retype {column!r} to"
                f" {target_type!r}: {exc}"
            ) from exc


class SchemaDriftCorrupter:
    """Corrupter for `kind: schema_drift` — column rename / retype / drop."""

    def apply(
        self,
        state: "CorruptState",
        operation: "CorruptOperation",
        rule: str,
        rng: "random.Random",
        fork_path: str,
        sidecar: "Sidecar",
    ) -> AppliedOperation:
        assert isinstance(operation, SchemaDrift)
        table_name = operation.target.table
        # Permanent: table_only_target_and_one_action guarantees the concrete
        # `table` selector for schema_drift; this narrows for mypy-strict.
        assert table_name is not None
        working_table = state.tables[table_name]

        rename_to = operation.rename_to or {}
        retype_to = operation.retype_to or {}
        drop = operation.drop or []

        evolved_spec = _apply_drift_to_spec(working_table.spec, operation)
        _check_no_name_collisions(evolved_spec, table_name)

        new_data = working_table.data
        drafts: list[DefectDraft] = []

        for column in sorted(retype_to):
            cast = _cast_column(
                state, working_table.data, column, retype_to[column], table_name
            )
            drafts.append(
                DefectDraft(
                    defect_class="column_retype",
                    rule=rule,
                    location=column_locator(table_name, column),
                    acts=(ColumnAct(table_name, "retype", column, column),),
                )
            )
            field_index = new_data.schema.get_field_index(column)
            new_data = new_data.set_column(
                field_index, cast.schema.field(0), cast.column(0)
            )

        for column in sorted(rename_to):
            drafts.append(
                DefectDraft(
                    defect_class="column_rename",
                    rule=rule,
                    location=column_locator(table_name, rename_to[column]),
                    acts=(ColumnAct(table_name, "rename", column, rename_to[column]),),
                )
            )

        for column in sorted(drop):
            drafts.append(
                DefectDraft(
                    defect_class="column_drop",
                    rule=rule,
                    location=column_locator(table_name, column),
                    acts=(ColumnAct(table_name, "drop", column, None),),
                )
            )

        if drop:
            new_data = new_data.drop_columns(list(drop))
        if rename_to:
            new_names = [rename_to.get(name, name) for name in new_data.schema.names]
            new_data = new_data.rename_columns(new_names)

        state.tables[table_name] = WorkingTable(spec=evolved_spec, data=new_data)

        units = len(rename_to) + len(retype_to) + len(drop)
        return AppliedOperation(
            kind="schema_drift",
            tables=(table_name,),
            units_selected=units,
            units_affected=units,
            drafts=tuple(drafts),
            before={table_name: working_table.data},
        )
