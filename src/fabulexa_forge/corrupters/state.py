"""Runtime working-set types for the corrupter engine.

`WorkingTable` / `CorruptState` hold the in-flight working set threaded through
the operations, in place; `OperationOutcome` / `CorruptReport` are the
reportable result of applying one operation, and a full corrupt run. See
`docs/architecture/corrupters.md` § Surface and § Operations apply in order over a
shared working set.
"""

from __future__ import annotations

import itertools
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal, TypeAlias

from fabulexa_forge.errors import CorruptError
from fabulexa_forge.reader import configured_connection
from fabulexa_forge.reader.carriage import typed_relation

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    import duckdb
    import pyarrow

    from fabulexa_forge.corrupters.manifest import DefectRecord
    from fabulexa_forge.reader.sidecar import OrphanKey, TableSpec


OrphanRoute: TypeAlias = Literal["dangled", "mistyped", "history"]
"""Which rule made an orphan: a minted sentinel, a misspelt reference id, a
changed `history` value."""


_ALLOCATOR_FLUSH_THRESHOLD = "16MiB"
"""What corrupt's connections let their allocator keep of freed memory before
handing it back, for both of DuckDB's thresholds (defaults 128 MiB and 512 MiB):
a run's sorts and fetches otherwise leave freed buffers held between
operations. Changes no statement's result."""


@contextmanager
def corrupt_connection(database: str) -> "Iterator[duckdb.DuckDBPyConnection]":
    """Open one of corrupt's own DuckDB connections for the length of the `with`
    block: `configured_connection`'s, with its allocator flush thresholds
    lowered to `_ALLOCATOR_FLUSH_THRESHOLD`.

    The thresholds are set on this connection's database instance alone; a
    connection opened elsewhere in the process keeps DuckDB's defaults.

    Args:
        database: ":memory:" for the working set, or the output database file.

    Yields:
        The open connection.

    Raises:
        RuntimeEnvironmentError: A FABULEXA_FORGE_DUCKDB_* variable carries a
            value the reader refuses.
        ExportRuntimeError: The database file cannot be created or opened.
    """
    with configured_connection(database) as conn:
        for setting in (
            "allocator_flush_threshold",
            "allocator_bulk_deallocation_flush_threshold",
        ):
            conn.execute(f"SET {setting} = '{_ALLOCATOR_FLUSH_THRESHOLD}'")
        yield conn


@dataclass
class WorkingTable:
    """One table's in-flight state as operations mutate it."""

    spec: "TableSpec"
    """The table's evolving descriptor (columns change under schema_drift; rows
    under duplicate_rows)."""
    data: "pyarrow.Table"
    """The table's evolving row content. A column of a type Arrow cannot
    return holds its DuckDB text, its field naming the type (`carry_query`)."""


def _table_record_index_mark(working_table: "WorkingTable") -> int | None:
    """The `record_index` high-water mark captured for one records-category
    working table, at the instant it is captured.

    Args:
        working_table: One records-category WorkingTable, at capture time.

    Returns:
        The table's maximum `record_index` value, `-1` when it carries zero
        rows (the first mint then yields `0`), or `None` when the table
        carries no `record_index` column at all -- unreachable for a
        records-category table on a conformant source (C5 requires
        `record_index` on every one), kept so the accessor stays total rather
        than assuming the invariant.
    """
    if "record_index" not in working_table.data.column_names:
        return None
    if working_table.data.num_rows == 0:
        return -1
    values: list[int] = working_table.data.column("record_index").to_pylist()
    return max(values)


@dataclass
class CorruptState:
    """The full working set threaded through the ordered operations."""

    tables: dict[str, "WorkingTable"]
    """Every source table by name; operations replace the entries they touch."""
    deleted_records: dict[str, dict[str, "OrphanKey"]] = field(default_factory=dict)
    """kind -> record_id -> the keys of the `records__<K>` rows this run's
    `delete_rows` removed under that id: `record_index` the least over the
    removed copies, `presentation_id` the least non-NULL in the column's type
    order (None when every removed copy's was NULL or the kind carries none),
    rendered per OrphanKey. Written only by `delete_rows`; read by
    `insert_rows`' id universe (its keys are the tombstones), the dangle
    mint's absence domain, and `run_orphan_keys`. Never written to an
    artifact directly."""
    minted_orphans: dict[tuple[str, str], "OrphanKey"] = field(default_factory=dict)
    """(kind, record_id) -> the keys of an orphan this run made by writing the
    id: every one but a deletion's. One entry per pair: a later cell or
    operation reaching the same id finds it present (one run's dangles toward K
    share one orphan key; `docs/architecture/corrupters.md` § Orphan keys)."""
    orphan_routes: dict[tuple[str, str], OrphanRoute] = field(default_factory=dict)
    """(kind, record_id) -> which rule made the orphan. Same keys as
    `minted_orphans`."""
    _record_index_marks: dict[str, int] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    """Per-`records__<K>` table `record_index` high-water mark, captured at
    working-set load (`__post_init__`, before any operation can mutate a
    table) and advanced only forward by `mint_record_index` -- never
    recomputed from a later (possibly deletion-shrunk) table state, so a
    tombstoned ordinal (a deleted suffix row's index included) is never
    reused. Absent for a table carrying no `record_index` column."""
    connection: "duckdb.DuckDBPyConnection" = field(
        init=False, repr=False, compare=False
    )
    """The run's one working connection, opened in __post_init__ by
    corrupt_connection(":memory:") and held open until `close`. Every DuckDB
    statement of the operations (selection, where and placement, canonical
    order, mutation and drift casts) executes here. Arrow tables are
    registered under run-unique relation names (`register_relation`) and
    unregistered after use."""
    _relation_numbers: "Iterator[int]" = field(
        default_factory=itertools.count,
        init=False,
        repr=False,
        compare=False,
    )
    """Numbers each registered relation's run-unique `w<n>` name."""
    _resources: ExitStack = field(
        default_factory=ExitStack, init=False, repr=False, compare=False
    )
    """Holds the working connection open; `close` closes it."""

    def __post_init__(self) -> None:
        for name, working_table in self.tables.items():
            if working_table.spec.category != "records":
                continue
            mark = _table_record_index_mark(working_table)
            if mark is not None:
                self._record_index_marks[name] = mark
        self.connection = self._resources.enter_context(corrupt_connection(":memory:"))

    @contextmanager
    def register_relation(self, table: "pyarrow.Table") -> "Iterator[str]":
        """Make `table` readable on the working connection under a fresh,
        run-unique name (`w<n>`), each column in its own DuckDB type
        (`typed_relation`), yield the name, remove it on exit.

        Args:
            table: The Arrow table a statement reads.

        Yields:
            The relation name `table` is registered under.
        """
        name = f"w{next(self._relation_numbers)}"
        with typed_relation(self.connection, name, table):
            yield name

    def close(self) -> None:
        """Close the working connection and remove its spill subdirectory.
        Idempotent."""
        self._resources.close()

    def run_orphan_keys(self) -> tuple["OrphanKey", ...]:
        """This run's orphan keys, sorted by (kind, record_id): every minted
        orphan, and every deleted (kind, record_id) that names no row of the
        final working `records__<K>` (a deleted copy whose sibling survives
        orphans nothing; `docs/architecture/corrupters.md`
        § Orphan keys). Earlier runs' orphans are never included.

        Returns:
            One OrphanKey per distinct (kind, record_id).
        """
        keys = dict(self.minted_orphans)
        for kind, deleted in self.deleted_records.items():
            surviving = self._surviving_ids(f"records__{kind}", deleted)
            for record_id, key in deleted.items():
                if record_id not in surviving:
                    keys[(kind, record_id)] = key
        return tuple(keys[pair] for pair in sorted(keys))

    def _surviving_ids(self, table_name: str, record_ids: "Iterable[str]") -> set[str]:
        """The `record_ids` the working `table_name` still holds a row for.

        Args:
            table_name: A `records__<K>` table name.
            record_ids: The ids to look up.

        Returns:
            The subset of `record_ids` naming a row.
        """
        wanted = list(record_ids)
        with self.register_relation(self.tables[table_name].data) as relation:
            rows = self.connection.execute(
                f'SELECT DISTINCT "record_id" FROM {relation}'
                ' WHERE "record_id" IN (SELECT UNNEST(?))',
                [wanted],
            ).fetchall()
        return {row[0] for row in rows}

    def mint_record_index(self, table_name: str, held: frozenset[int]) -> int:
        """The next `record_index` above the table's high-water mark that
        `held` does not hold; the mark moves to it.

        The mark is never lowered, so a deletion gap (a tombstoned suffix
        included) is never reused.

        Args:
            table_name: The records table receiving one phantom row.
            held: Every index an orphan of the kind has, this run's and
                earlier runs'.

        Returns:
            The minted index.

        Raises:
            CorruptError: `table_name` carries no captured high-water mark --
                an engine invariant breach (a records-category `insert_rows`
                target with no `record_index` column), not a config error.
        """
        mark = self._record_index_marks.get(table_name)
        if mark is None:
            raise CorruptError(
                f"mint_record_index: no record_index high-water mark captured"
                f" for table {table_name!r}"
            )
        mark += 1
        while mark in held:
            mark += 1
        self._record_index_marks[table_name] = mark
        return mark


@dataclass(frozen=True)
class OperationOutcome:
    """The reportable result of one applied operation, and the defects it declared.

    units_selected is the size of the sampled set draw_sample returned — the units
    the operation *intended* to corrupt, pooled across every resolved table.
    units_affected is how many selected units actually changed stored state — the
    same unit amount pooled over. The `== len(defects)` equality holds only where
    unit and act coincide: a selected unit already in the target state does not
    count and emits no defect (nulling an already-NULL cell; schema_drift is
    counted per column changed). For duplicate_rows and dangle_reference the two
    are equal by construction (every duplicate adds a row; the dangle population
    excludes already-NULL ids, rows whose partner member__<f>__kind is NULL, and
    rows whose target records table is absent from the working set — every
    unresolvable reference). schema_drift samples nothing (it carries no amount):
    both counts equal the number of columns it names across rename_to / retype_to
    / drop, each of which changes. drop_events keeps the equality (one defect per
    removed row). freeze_series counts one series unit while emitting one defect
    per removed row, breaking the equality — every selected series removes at
    least one timeline row, so units_affected always equals units_selected for
    this operation even though len(defects) does not. shift_sim_time honors
    the family-wide no-mutation rule from the other direction: a selected unit
    whose offset delta rounds to zero, whose swap pairs with a
    predecessor-tick partner sharing its value (an equal-value swap), or whose
    swap is skipped because either row was already rewritten this operation (a
    chained swap) changed nothing in stored state, so it is not counted in
    units_affected and emits no defect. A performed swap counts as one unit
    while emitting two defects, one per rewritten row. defects are the
    resolved DefectRecords, one per draft the operation reported, in draft
    order: corrupt_emit builds the outcome from the applied operation and
    resolve_impacts, collects the records across all operations and passes
    them to build_defect_manifest. The driver never infers defects by
    diffing; the operations' drafts are the sole source of which defects
    exist, the oracles of what each one breaks.
    """

    kind: str
    tables: tuple[str, ...]
    """The operation's resolved table set, canonical (lexicographic) order; a
    single-table operation carries a 1-tuple."""
    units_selected: int
    units_affected: int
    defects: tuple["DefectRecord", ...]


@dataclass(frozen=True)
class CorruptReport:
    """The per-operation outcomes of a corrupt run, in application order."""

    outcomes: tuple[OperationOutcome, ...]
