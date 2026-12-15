"""Read dimensional output tables through the engine's compile, with the
`reference-unrenderable` notices that compile delivered.

The dimensional reference-rendering tests (its unresolved references, the
corrupted drip's per-window FK values) read tables the way an export composes
them: `build_query_specs` over an author-shaped config, at the one-shot export
or in one incremental window. The config builders write the mappings an author
writes in YAML: a records dimension keyed by one surface, a records fact keyed
by `record_id` carrying fk columns, and the `mode: dimensional` envelope.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.dimensional.engine import build_query_specs
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.notices import REFERENCE_UNRENDERABLE
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from fabulexa_forge.incremental.windows import Window
    from fabulexa_forge.notices import Notice


@dataclass(frozen=True)
class DimensionalTables:
    """One dimensional compile's output tables, read back.

    Attributes:
        rows: Output table -> each row as {column -> value}, delivery order.
        write_modes: Output table -> its spec's write mode.
        unrenderable: The compile's `reference-unrenderable` notices, in
            delivery order.
    """

    rows: dict[str, list[dict[str, object]]]
    write_modes: dict[str, str]
    unrenderable: list[Notice]

    def column(self, table: str, key: str, name: str) -> dict[object, object]:
        """`key` -> the named column's value, one entry per row of `table`.

        Args:
            table: The output table name.
            key: The column whose value keys the mapping.
            name: The column whose value is read.

        Returns:
            {key value -> value}.
        """
        return {row[key]: row[name] for row in self.rows[table]}


def export_dimensional_tables(
    emit_dir: Path, config: Mapping[str, object], window: Window | None = None
) -> DimensionalTables:
    """Compile `emit_dir` in dimensional under `config` (as an author writes
    it) and read back every output table.

    Args:
        emit_dir: The bundle to export.
        config: The export config's mapping (`mode: dimensional` included).
        window: The incremental window to compile, or None for the one-shot.

    Returns:
        The tables, read back, with the compile's `reference-unrenderable`
        notices.
    """
    export_config = ExportConfig.model_validate(config)
    assert export_config.dimensional is not None
    notices: list[Notice] = []
    rows: dict[str, list[dict[str, object]]] = {}
    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            export_config.dimensional,
            None,
            window,
            notices.append,
            None,
            election=resolve_election(emit.sidecar, export_config.keys),
            tables=None,
        )
        for spec in specs:
            described = emit.query(f"DESCRIBE {spec.parts[0]}", ())
            columns = [str(row[0]) for row in described]
            rows[spec.table_name] = [
                dict(zip(columns, row, strict=True))
                for part in spec.parts
                for row in emit.query(part, ())
            ]
    return DimensionalTables(
        rows=rows,
        write_modes={spec.table_name: spec.write_mode for spec in specs},
        unrenderable=[n for n in notices if n.code == REFERENCE_UNRENDERABLE],
    )


def records_dim(
    name: str,
    kind: str,
    key_from: str,
    where: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """A type-1 records dimension over `kind` whose one key column `key` is
    sourced `from: key_from` (the surface its FKs render), narrowed by
    `where` when given."""
    source: dict[str, object] = {"grain": "records", "kind": kind}
    if where is not None:
        source["where"] = dict(where)
    return {
        "name": name,
        "role": "dim",
        "scd": "type1",
        "source": source,
        "key": ["key"],
        "columns": [{"name": "key", "from": key_from}],
    }


def records_fact(
    name: str,
    kind: str,
    fks: Mapping[str, Mapping[str, object]],
    columns: Sequence[Mapping[str, object]] = (),
) -> dict[str, object]:
    """A records fact over `kind` keyed by `id` (`from: record_id`), with one
    fk column per `fks` entry (column name -> its `fk` clause), then
    `columns` as given."""
    return {
        "name": name,
        "role": "fact",
        "source": {"grain": "records", "kind": kind},
        "key": ["id"],
        "columns": [
            {"name": "id", "from": "record_id"},
            *({"name": column, "fk": dict(fk)} for column, fk in fks.items()),
            *(dict(column) for column in columns),
        ],
    }


def dimensional_config(
    keys: Mapping[str, str], tables: Sequence[Mapping[str, object]]
) -> dict[str, object]:
    """A `mode: dimensional` export config electing `keys` over `tables`."""
    return {
        "title": "Test export",
        "mode": "dimensional",
        "keys": dict(keys),
        "dimensional": {"tables": [dict(table) for table in tables]},
    }


#: The spanning order's `customer` reference as a fk into `dim_customer`.
ORDER_CUSTOMER_FK = {
    "to": "dim_customer",
    "via": "reference",
    "path": ["prop__customer"],
}


def order_customer_config(
    surface: str, customer_where: Mapping[str, object] | None = None
) -> dict[str, object]:
    """`dim_customer` keyed by `surface` (narrowed by `customer_where` when
    given) and `fact_order` with its `customer_key` fk into it, under a
    customer election of `surface`."""
    return dimensional_config(
        {"customer": surface},
        [
            records_dim("dim_customer", "customer", surface, customer_where),
            records_fact("fact_order", "order", {"customer_key": ORDER_CUSTOMER_FK}),
        ],
    )
