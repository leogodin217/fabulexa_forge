"""`schema_drift`: atomic set-semantics column rename / retype / drop.

See `docs/architecture/corrupters.md` § What each operation breaks, and the
impact it declares (its retype-and-round-trip rule) for the impact rule and the DuckDB
`CAST` retype-validity oracle this handler implements.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pyarrow as pa

from fabulexa_forge._sql import is_recognized_sql_type, quote_identifier
from fabulexa_forge.config.models import SchemaDrift
from fabulexa_forge.corrupters.manifest import DefectRecord
from fabulexa_forge.corrupters.mirrors import (
    latest_rows_by_record,
    pair_key_set,
    pair_table,
    properties_missing_genesis,
    record_series,
    series_latest,
)
from fabulexa_forge.corrupters.operations._impact import (
    column_locator,
    is_round_trippable_type,
    property_name_for_prop_column,
    with_c13,
)
from fabulexa_forge.corrupters.state import OperationOutcome, WorkingTable
from fabulexa_forge.corrupters.validate import _apply_drift_to_spec
from fabulexa_forge.errors import CorruptValidationError
from fabulexa_forge.reader.conformance import to_csv_text

if TYPE_CHECKING:
    import random
    from collections.abc import Mapping

    from fabulexa_forge.config.models import CorruptOperation
    from fabulexa_forge.corrupters.manifest import ImpactCode
    from fabulexa_forge.corrupters.operations._impact import PairKey
    from fabulexa_forge.corrupters.state import CorruptState
    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar, TableSpec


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
) -> "pa.Array":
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
        The cast column, as an Arrow array aligned with `data`'s row order.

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
            result = state.connection.execute(sql).fetch_arrow_table()
        except duckdb.OutOfMemoryException:
            raise
        except duckdb.Error as exc:
            raise CorruptValidationError(
                f"schema_drift on {table_name!r}: cannot retype {column!r} to"
                f" {target_type!r}: {exc}"
            ) from exc
    return result.column(column)


def _c6_checked_property(
    col_spec: "ColumnSpec", table_spec: "TableSpec", target_type: str
) -> str | None:
    """The `history` property a retype of `col_spec` to `target_type` is
    compared against, or None when the retype cannot break C6: the column is
    not history_tracked, `target_type` is not round-trippable (never call
    `to_csv_text` on such a target -- it would raise), or the table has no
    record_kind."""
    if (
        not col_spec.history_tracked
        or not is_round_trippable_type(target_type)
        or table_spec.record_kind is None
    ):
        return None
    return property_name_for_prop_column(col_spec.name)


def _latest_values(
    state: "CorruptState",
    fork_path: str,
    table_spec: "TableSpec",
    record_ids: "pa.ChunkedArray",
    checked: "Mapping[str, str]",
) -> dict[str, "pa.ChunkedArray"]:
    """Each checked column's series' latest working `history.value`, aligned
    to the table's rows -- one `series_latest` call for every checked column.

    "Latest" is the row with the greatest `sim_time` (value-descending
    tie-break, the reader's own C6 resolution), not bounded by `slice_at`: a
    sound over-declaration.

    Args:
        state: The working set, as of the operation's start.
        fork_path: The sole branch's fork_path.
        table_spec: The table's pre-drift TableSpec (record_kind set).
        record_ids: Every row's `record_id`, in physical order.
        checked: `{column: property}` for each column `_c6_checked_property`
            keeps.

    Returns:
        `{column: latest values}`, NULL for a row whose series has no
        working `history` row; empty without a `history` table.
    """
    history_working = state.tables.get("history")
    kind = table_spec.record_kind
    if history_working is None or not checked or kind is None:
        return {}
    latest = series_latest(
        state.connection,
        history_working.data,
        fork_path,
        pa.concat_tables(
            record_series(kind, property_name, record_ids)
            for property_name in checked.values()
        ),
    )
    return {
        column: latest_rows_by_record(latest, kind, property_name, record_ids).column(
            "value"
        )
        for column, property_name in checked.items()
    }


def _retype_trips_c6(
    target_type: str,
    cast_values: "pa.Array | pa.ChunkedArray",
    latest_values: "pa.ChunkedArray",
) -> bool:
    """Whether a retype breaks C6 for any row: some row with a non-NULL cast
    value and a working history series diverges from that series' latest
    value under the new encoding.

    Args:
        target_type: The DuckDB type literal the column is cast to
            (round-trippable).
        cast_values: The column's cast values, in physical row order.
        latest_values: Each row's series' latest `history.value`, NULL when
            it has none, in the same order; both read one cell at a time,
            never as a Python list.

    Returns:
        True iff at least one row diverges.
    """
    for value_cell, latest_cell in zip(cast_values, latest_values):
        value = value_cell.as_py()
        latest = latest_cell.as_py()
        if value is None or latest is None:
            continue
        if to_csv_text(value, target_type) != latest:
            return True
    return False


def _renames_missing_genesis(
    state: "CorruptState",
    fork_path: str,
    table_spec: "TableSpec",
    rename_to: "Mapping[str, str]",
) -> set["PairKey"]:
    """The `(kind, new property)` pairs a rename leaves some record without
    its genesis row for -- one `properties_missing_genesis` call.

    Renaming a tracked, round-trippable records `prop__` column strands its
    history under the old property name, so a record of the kind lacks its
    genesis row for the new name unless `history` already carries one
    (history is never renamed). Only a records table can fail: the genesis
    check reads `records__<kind>`'s `created_sim_time`.

    Args:
        state: The working set, before the drift is folded in.
        fork_path: The sole branch's fork_path.
        table_spec: The table's pre-drift TableSpec.
        rename_to: `{old column: new column}`.

    Returns:
        The pairs whose C13 genesis clause fails.
    """
    kind = table_spec.record_kind
    if table_spec.category != "records" or kind is None:
        return set()
    columns_by_name = {col.name: col for col in table_spec.columns}
    pairs = sorted(
        (kind, property_name_for_prop_column(new_name))
        for column, new_name in rename_to.items()
        if columns_by_name[column].history_tracked is True
        and is_round_trippable_type(columns_by_name[column].type)
    )
    if not pairs:
        return set()
    return pair_key_set(
        properties_missing_genesis(
            state.connection, state, fork_path, pair_table(pairs)
        )
    )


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
    ) -> OperationOutcome:
        assert isinstance(operation, SchemaDrift)
        table_name = operation.target.table
        # Permanent: table_only_target_and_one_action guarantees the concrete
        # `table` selector for schema_drift; this narrows for mypy-strict.
        assert table_name is not None
        working_table = state.tables[table_name]
        spec = working_table.spec
        columns_by_name = {col.name: col for col in spec.columns}

        rename_to = operation.rename_to or {}
        retype_to = operation.retype_to or {}
        drop = operation.drop or []

        evolved_spec = _apply_drift_to_spec(spec, operation)
        _check_no_name_collisions(evolved_spec, table_name)

        # DriftColumnsNonStructural confines retype_to to records prop__ / membership
        # elem__ columns, both of whose tables always carry record_id.
        record_ids = working_table.data.column("record_id")

        new_data = working_table.data
        cast_arrays = {
            column: _cast_column(state, new_data, column, retype_to[column], table_name)
            for column in sorted(retype_to)
        }
        checked = {
            column: property_name
            for column in sorted(retype_to)
            if (
                property_name := _c6_checked_property(
                    columns_by_name[column], spec, retype_to[column]
                )
            )
            is not None
        }
        latest_values = _latest_values(state, fork_path, spec, record_ids, checked)
        missing_genesis = _renames_missing_genesis(state, fork_path, spec, rename_to)
        defects: list[DefectRecord] = []

        for column in sorted(retype_to):
            cast_array = cast_arrays[column]
            fires_c6 = column in latest_values and _retype_trips_c6(
                retype_to[column], cast_array, latest_values[column]
            )
            impact: tuple["ImpactCode", ...] = (
                ("C6",) if fires_c6 else ("beyond-c1-c12",)
            )
            defects.append(
                DefectRecord.model_validate(
                    {
                        "class": "column_retype",
                        "rule": rule,
                        "impact": impact,
                        "location": column_locator(table_name, column),
                    }
                )
            )
            field_index = new_data.schema.get_field_index(column)
            new_data = new_data.set_column(field_index, column, cast_array)

        for column in sorted(rename_to):
            col_spec = columns_by_name[column]
            base: tuple["ImpactCode", ...] = (
                ("C11",) if col_spec.history_tracked else ("beyond-c1-c12",)
            )
            # C13: renaming a tracked, round-trippable prop__ column strands its
            # history under the old property name, so every record of the kind
            # loses its genesis row for the new name (history is never renamed).
            impact = with_c13(
                base,
                (spec.record_kind, property_name_for_prop_column(rename_to[column]))
                in missing_genesis,
            )
            defects.append(
                DefectRecord.model_validate(
                    {
                        "class": "column_rename",
                        "rule": rule,
                        "impact": impact,
                        "location": column_locator(table_name, rename_to[column]),
                    }
                )
            )

        for column in sorted(drop):
            col_spec = columns_by_name[column]
            impact = ("C11",) if col_spec.history_tracked else ("beyond-c1-c12",)
            defects.append(
                DefectRecord.model_validate(
                    {
                        "class": "column_drop",
                        "rule": rule,
                        "impact": impact,
                        "location": column_locator(table_name, column),
                    }
                )
            )

        if drop:
            new_data = new_data.drop_columns(list(drop))
        if rename_to:
            new_names = [rename_to.get(name, name) for name in new_data.schema.names]
            new_data = new_data.rename_columns(new_names)

        state.tables[table_name] = WorkingTable(spec=evolved_spec, data=new_data)

        units = len(rename_to) + len(retype_to) + len(drop)
        return OperationOutcome(
            kind="schema_drift",
            tables=(table_name,),
            units_selected=units,
            units_affected=units,
            defects=tuple(defects),
        )
