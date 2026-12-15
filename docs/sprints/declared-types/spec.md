# Sprint: declared-types (S4 cut, sprint A: one rule for producer-declared column types)

## Purpose

A producer may declare a column of any DuckDB type, and forge carries it: every export runs on it,
selects on it and delivers it with its type and values, and `corrupt` writes it back unchanged.
A `history` value that a defect made unreadable in its column's type renders NULL with a counted
notice instead of crashing the export.

Design: `docs/architecture/pending/corrupter-grammar-and-declared-types.md` ("the doc") § 4,
§ Functions, Decisions 11-14 and 20, Claims 1-14. The cut:
`docs/sprints/corrupter-grammar-and-declared-types-cut.md`. This spec gives contracts, phases and
tests; the doc gives the semantics and the reasons, and wins on any wording difference except where a
sprint decision below says otherwise.

## Scope

**Capabilities touched:**
- reader: the structural type-name check, the one cast function, typed columnar reads.
- derivations: a `history` text becomes a typed value in one place; the scan for unreadable values.
- exporters (base, source, dimensional), streaming, playback: every read of a `history` value; the
  `history-value-uncastable` notice; predicate and `value_map` literals on any declared scalar type.
- writers and the playback seam: typed carriage.
- corrupters: the working set keeps every declared type.
- compare: the types a DuckDB export now keeps (sprint decision 1).

**Not included:** the corrupter's `where`, C8, the contract rules, `defects.json` version 4 (sprint B);
`mistype_reference` and orphan keys on history values (sprint C); the split of an any-kind history
value with no colon (the doc's Decision 23, sprint C); canonical architecture docs (the fold after C).

## Breaking Changes

No config model changes. For a bundle whose columns are only `VARCHAR`, `BIGINT`, `DOUBLE` and
`BOOLEAN` (every published world) nothing moves. Otherwise:

- A DuckDB export column declared `UUID`, `HUGEINT`, `BIT`, `TIME WITH TIME ZONE`, `JSON` or `ENUM`
  keeps its type, where it was `VARCHAR`, `DECIMAL(38,0)`, `BLOB` or `TIME`. The manifest names the
  same type. A CSV export of a `BIT` or `TIME WITH TIME ZONE` column holds its DuckDB text.
- A declared type that is not a type name is refused with `SidecarStructureError`, where some paths
  raised `ExportError`. The CLI prints both the same way, exit 1.
- `try_cast_to_declared_type`, `describe_arrow_columns` and `describe_arrow_table` are gone.

## Success Criteria

- [ ] The name check admits every type DuckDB prints and no string that runs SQL (Claim 1); no SQL
      splices a producer's type except through the one cast function (Claim 2).
- [ ] A clean emit with tracked `DATE` and `UUID` properties exports in every mode with the right
      values, and `where` selects on such columns in every mode (Claims 3, 4).
- [ ] No unreadable `history` value fails an export, in any mode, for six types; it renders NULL in a
      typed column and its own text in text (Claims 5, 6, 8); a drip drains to the one-shot (Claim 9).
- [ ] `history-value-uncastable` counts exactly the NULLs the delivered table holds for that reason,
      and never fires on a conformant emit (Claim 7).
- [ ] A DuckDB export, the playback seam and `corrupt` lose no type or value (Claims 10-12), and
      `compare` still compares such exports.
- [ ] Sprint end: the 22 published exports are byte-identical, manifests included; every peak is under
      4 GiB (Claim 13); security-logs' packaged `corrupt` writes the same bundle at the same cost
      (Claim 14).
- [ ] Every claim maps to a deciding test (`evidence.md`); CI green.

## Contracts

No default parameters on new functions.

### Phase 1: the name check, the one cast, literals

```python
# src/fabulexa_forge/_sql.py  (both move here from reader/records_columns.py; no re-export)
def is_declared_type_name(sql_type: str) -> bool:
    """Whether a producer-declared type string can be spliced into a cast (the doc § 4, The name check).

    Args:
        sql_type: The type string from the sidecar or from DuckDB's catalog.

    Returns:
        True when the string is a word followed by words, unsigned integers, double-quoted names,
        single-quoted strings, commas and balanced round and square brackets only, with no comma
        outside brackets and no quote directly after a word character (DuckDB's prefixed strings,
        `E'…'`, end elsewhere than a plain string).
    """


def cast_to_declared_type(expr: str, sql_type: str, *, try_cast: bool) -> str:
    """`CAST(expr AS sql_type)` (or `TRY_CAST`) for a producer-declared type: the one cast every SQL
    that splices such a type goes through. Types a config author writes keep is_recognized_sql_type.

    Args:
        expr: A SQL expression or literal, already rendered.
        sql_type: The column's declared type.
        try_cast: True renders TRY_CAST, False CAST.

    Returns:
        The cast expression.

    Raises:
        SidecarStructureError: `sql_type` fails is_declared_type_name; the message names the type.
    """


def render_typed_literal(value: str, sql_type: str) -> str:
    """A scalar as a SQL literal of a declared type: the quoted text under VARCHAR, otherwise the quoted
    text through cast_to_declared_type. Text for the types forge accepts today is unchanged.

    Raises:
        SidecarStructureError: `sql_type` is not a type name.
    """


def cast_predicate_element(element: str, sql_type: str) -> object:
    """One predicate element's typed value under its column's declared type. Reads no row.

    VARCHAR, the integer, float and DECIMAL families and BOOLEAN are evaluated in Python, as today. Any
    other type runs the one cast on an in-memory DuckDB, and the value is the cast result's DuckDB text,
    so two spellings of one value are one value.

    Raises:
        ValueError: The type cannot hold `element` (the caller wraps it into PredicateValueUncastable).
        SidecarStructureError: `sql_type` is not a type name.
    """
```

`try_cast_to_declared_type` (`derivations/properties.py`) is deleted; its callers use
`cast_to_declared_type(..., try_cast=True)` until Phase 2 replaces them. Every other splice of a
declared type goes through the function: base's cast-back of origin, payload and `ref_kind__` columns,
the event log's `item_id`, the type-2 version read and its typed NULL bound, `cast_sentinel`.

### Phase 2: one read of a `history` value

```python
# src/fabulexa_forge/derivations/properties.py
@dataclass(frozen=True)
class HistoryValue:
    """A `history` text read as its property's declared type."""

    expr: str
    """The TRY_CAST, or the text itself under a VARCHAR type."""
    unreadable: str
    """A SQL predicate: the text is non-NULL and the cast is NULL; the literal FALSE under VARCHAR."""


def read_history_value(text_expr: str, sql_type: str) -> HistoryValue:
    """A reconstructed `history` value in its property's declared type: the one place `history` text
    becomes a typed value.

    Args:
        text_expr: SQL of the reconstructed text (VARCHAR); an any-kind reference's id part.
        sql_type: The property column's declared type.

    Returns:
        The typed expression and its unreadable predicate.

    Raises:
        SidecarStructureError: `sql_type` is not a type name.
    """


def election_or_text(text_expr: str, source_type: str, rendered_expr: str) -> str:
    """An elected rendering inside a text place (the event log, a stream): `rendered_expr` where
    `text_expr` reads as `source_type`, otherwise the text itself. The log and the streams share it.

    Args:
        text_expr: The codec text (VARCHAR).
        source_type: The election's fixed source type (DOUBLE, BIGINT).
        rendered_expr: The election's VARCHAR rendering of the typed value.

    Returns:
        A VARCHAR SQL expression; NULL text gives NULL.
    """
```

The sites, each today's behaviour on readable text:

| Site | Change |
|---|---|
| `truncated_tape.py`, the presenter's tracked columns | `read_history_value` |
| `tape_end.py`, the disagreement predicate | `typed IS DISTINCT FROM cell OR unreadable` |
| `base/renders.py`, a tracked property at a horizon | `read_history_value`; every other cast-back stays strict |
| `base/renders.py`, an elected tracked property | the election reads the **text**, NULLed where unreadable, never the typed value (sprint decision 4) |
| `dimensional/scd.py`, a version's tracked value | `read_history_value`; boundaries stay on the text |
| `derivations/journey.py`, the run | `read_history_value(run, "BIGINT")`: a row whose run cannot be read is no journey row (sprint decision 5) |
| `source/events.py` and `streaming/engine.py`, `decimal` and `instant` elections | `election_or_text` |

### Phase 3: the notice

```python
# src/fabulexa_forge/notices.py
HISTORY_VALUE_UNCASTABLE: Final = "history-value-uncastable"


# src/fabulexa_forge/derivations/unreadable_history.py  (new)
def unreadable_properties(emit: Emit, fork_path: str) -> frozenset[tuple[str, str]]:
    """The (kind, property) pairs whose `history` holds a value their declared type cannot read.

    Args:
        emit: The open emit; physical `history` is read whole, whatever the horizon.
        fork_path: The sole branch.

    Returns:
        The pairs; empty on a conformant emit. One scan of `history`, none when no tracked property
        has a non-VARCHAR type.

    Raises:
        SidecarStructureError: A tracked column's type is not a type name.
        RunDatabaseError: The scan fails.
    """


def build_unreadable_ids_sql(
    sidecar: Sidecar, fork_path: str, kind: str, property_name: str, at_sim_time: int
) -> str:
    """The records of `kind` whose as-of value of one property at an instant cannot be read.

    Args:
        sidecar: The emit's sidecar.
        fork_path: The sole branch.
        kind: The records kind.
        property_name: A tracked property, bare name.
        at_sim_time: The inclusive instant (the as-of rule's winner there).

    Returns:
        A SELECT of distinct `record_id`. No ORDER BY.

    Raises:
        SidecarStructureError: The property's type is not a type name.
    """


# src/fabulexa_forge/exporters/history_notice.py  (new)
@dataclass(frozen=True)
class UncastableSite:
    """One output column that renders a reconstructed, non-VARCHAR tracked property."""

    table: str
    column: str
    kind: str
    property_name: str
    sql_type: str
    count_parts: tuple[str, ...]
    """One count per part of the table, over the part's own FROM, joins and row selection."""


def report_uncastable_history_values(
    emit: Emit, fork_path: str, sites: Sequence[UncastableSite], notice_sink: NoticeSink
) -> None:
    """Deliver one `history-value-uncastable` notice per site rendering at least one unreadable value.

    Runs unreadable_properties once when `sites` is non-empty, then only the counts of sites whose
    (kind, property) it returned, in the order given. Text: the doc § 4, The notice. Never changes
    output or exit status.

    Args:
        emit: The open emit (the handle the compile's SQL binds to).
        fork_path: The sole branch.
        sites: The compile's sites, tables in declared order, columns in output order.
        notice_sink: The caller's sink.

    Raises:
        RunDatabaseError: The scan or a count fails.
    """
```

Each mode builds its sites beside its `UnrenderableSite`s and reports them directly after
`report_unrenderable_references`. A site exists only where the value is reconstructed:

| Table | Sites when | Counts |
|---|---|---|
| base | the render has a horizon at or below `slice_at` | spine rows whose `record_id` is in `build_unreadable_ids_sql` at the horizon |
| source state table, dimensional records table (type 1) | the compile runs over a tape that ends before the emit's own end (`TruncatedTape.tape_end` is None) | the table's rows, its selection applied, by the same semi-join at the tape's instant |
| type-2 table | always | version rows on which the version's own `unreadable` holds |
| history-grain fact | an `elapsed` column's end bound is `value` (sprint decision 14) | the fact's rows whose own value is unreadable in the property's declared type |

The column is every output column whose own source is the property: `from`, and each value rendering
over it (`decimal`, `value_map`, `timestamp`, an instant `date_ref`, an `elapsed` end), once per column.
A window counts its end horizon, as `reference-unrenderable` does.

### Phase 4: typed carriage out of DuckDB

```python
# src/fabulexa_forge/reader/carriage.py  (new)
DUCKDB_TYPE_KEY: Final = "duckdb_type"
"""The Arrow field-metadata key naming the DuckDB type of a text-carried column."""


def survives_arrow(sql_type: str) -> bool:
    """Whether a DuckDB type returns from Arrow as itself. Asks DuckDB with a typed NULL, once per
    distinct type per process; forge holds no list of types.

    Raises:
        SidecarStructureError: `sql_type` is not a type name.
    """


@dataclass(frozen=True)
class CarriedTable:
    """A query's result that lost no column type on its way out of DuckDB."""

    data: pyarrow.Table
    """The rows in result order. A column Arrow cannot type holds its DuckDB text in a string field
    whose metadata entry DUCKDB_TYPE_KEY names the type; no other field has the entry."""
    types: tuple[tuple[str, str], ...]
    """Each column's (name, DuckDB type), in column order."""

    def restoring_select(self, relation: str) -> str:
        """The SELECT yielding every column in its original type from `data` registered as `relation`:
        `SELECT * FROM <relation>` when no column is text-carried, else the same columns in order with
        each text-carried one cast to its type.

        Raises:
            SidecarStructureError: A text-carried column's type is not a type name.
        """


def carry_query(
    conn: duckdb.DuckDBPyConnection, sql: str, parameters: tuple[object, ...]
) -> CarriedTable:
    """Run a SELECT and carry its result with each column's DuckDB type.

    DESCRIBEs the statement, then runs it unchanged when every type survives Arrow; otherwise runs it
    under an outer SELECT that renders each lost column as VARCHAR, row order kept.

    Args:
        conn: The connection the statement runs on (an emit's, or the corrupter's working one).
        sql: A read-only SELECT.
        parameters: Positional bind parameters.

    Returns:
        The carried result.

    Raises:
        duckdb.Error: The statement fails, or DuckDB refuses to describe it.
    """


# src/fabulexa_forge/reader/emit.py
class Emit:
    def query_typed(self, sql: str, parameters: tuple[object, ...]) -> CarriedTable:
        """carry_query on the emit's connection.

        Raises:
            RunDatabaseError: The statement fails, or DuckDB refuses to describe it; an out-of-memory
                error carries the sentence naming FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT.
        """
```

`query_typed` replaces `query_arrow`, which is deleted with its last caller in `src/` (Phase 5, sprint
decision 12); tests that only want rows move to `query_typed(...).data`.

Behaviour changes:
- Every DuckDB write (create, keyed DDL, append, replace, upsert) reads its registered rows through
  `restoring_select`; the keyed DDL and `WrittenRelation.columns` take their types from `types`. The
  upsert's delete matches the restored relation, not the text.
- A CSV column of such a type is its DuckDB text; `WrittenRelation.columns` names the type.
- `query_parts_arrow` and the tier-1 snapshots return `CarriedTable.data`.
- `compare`: `family_of` puts `UUID`, `JSON`, `ENUM`, `BIT` and `TIME WITH TIME ZONE` in the `text`
  family (so an export made before this sprint, or a rebuilt warehouse holding text, still compares);
  `HUGEINT` stays `integer`. A DuckDB side's rows are read through `carry_query`, and a text-carried
  value is encoded as that text. Nested types stay outside every family, refused as today.

### Phase 5: carriage in `corrupt`

```python
# src/fabulexa_forge/reader/carriage.py
@contextmanager
def typed_relation(
    conn: duckdb.DuckDBPyConnection, name: str, table: pyarrow.Table
) -> Iterator[None]:
    """`table` readable on `conn` as `name`, each column in its own DuckDB type; removed on exit.

    A table without a text-carried field is registered as it is. Otherwise `name` is a projection over
    the registered rows that casts each such field to the type its metadata names.

    Args:
        conn: The connection.
        name: The relation name, free on `conn`.
        table: The rows; a field with a DUCKDB_TYPE_KEY entry holds text of that type.

    Raises:
        SidecarStructureError: A named type is not a type name.
    """
```

`CorruptState.register_relation` and the mirrors' registration go through it, so selection, canonical
order, donor pools, placement, oracles and the writer read one typed view. Every statement whose result
goes back into the working set runs through `carry_query`. `_materialize_state` reads each table with
`query_typed`; `base_writer` creates each output table with `restoring_select`.
`cast_sentinel` returns a text-carried column's value as its DuckDB text, after the cast to the type. A
`retype_to` type Arrow loses (`HUGEINT`) is carried the same way. Mutation type gates read the declared
type, unchanged.

## Phases

Every phase: pre-commit on the touched files in the implementer and the reviewer; the union gate
(`state.yaml`), shuffled, its summary line read before any commit; the hygiene pair. Every behaviour
change has a fixture test and a mutant killed by an assertion (a copy edited, or the file restored and
proven by `cmp`). The phase note records the gate's minutes and count, the mutants with their killing
assertions, and findings opened and closed, sized. Visible changes are appended to
`~/.claude/handoffs/s4-design/for-fold/declared-types.md`. A third fix cycle in a phase stops and
reports to control.

**Golden files:** none moves in any phase (`clean_identity`, `fold_identity`, `fold_sql`,
`versioned_intervals`, the corrupter, playback and streaming goldens). A moved golden is a defect.

**The typed world.** `tests/_support/typed_world.py` starts from
`~/.claude/handoffs/s4-design/spikes/typed_emit.py`: a kind with tracked `BIGINT`, `DOUBLE`, `DATE`,
`UUID`, `BOOLEAN` and `HUGEINT` properties and a tracked reference, constant `DATE` and `UUID`
properties for predicates, an owner kind whose `presentation_id` type is a parameter, and a lifecycle.
A parameter writes chosen `history` values as given text, so Phases 2 and 3 need no corrupt run: until
Phase 5 `corrupt` still turns a `UUID` column into text.

### Phase 1: the name check, the one cast, literals

**Delivers:** Phase 1's contracts; every producer-typed splice through the one function.
**Claims:** 1, 2, 3, 4.
**Demo:** a clean emit with tracked `DATE` and `UUID` properties streams, drips and exports a type-2
table; `where` on a `DATE` selects in each mode; `2024-13-01` is refused at load; the injection strings
are refused by name.
**Contracts:** Phase 1.
**Steps:** `source → author (group A: types and refusals) → author (group B: modes)`.
**Estimate:** 40 min.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/_sql.py` |
| Modify | `src/fabulexa_forge/reader/records_columns.py` |
| Modify | `src/fabulexa_forge/reader/relations.py` |
| Modify | `src/fabulexa_forge/derivations/properties.py` |
| Modify | `src/fabulexa_forge/derivations/truncated_tape.py` |
| Modify | `src/fabulexa_forge/derivations/tape_end.py` |
| Modify | `src/fabulexa_forge/exporters/edge_render.py` |
| Modify | `src/fabulexa_forge/exporters/selection_spine.py` |
| Modify | `src/fabulexa_forge/exporters/base/renders.py` |
| Modify | `src/fabulexa_forge/exporters/source/events.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/scd.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/dangle_reference.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/delete_rows.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/_mutations.py` |
| Modify | `tests/test_sql.py` |
| Modify | `tests/reader/test_records_columns.py` |
| Modify | `tests/reader/test_relations.py` |
| Modify | `tests/derivations/test_reference_resolution.py` |
| Modify | `tests/derivations/test_reconciliation.py` |
| Modify | `tests/exporters/dimensional/test_columns.py` |
| Create | `tests/_support/typed_world.py` |
| Create | `tests/test_declared_type_splices.py` |
| Create | `tests/exporters/test_declared_types.py` |
| Create | `docs/sprints/declared-types/demos/phase_1_type_names.py` |

**Tests:**
- Claim 1: admitted: each type of the doc's § 4 as written and as DuckDB's `DESCRIBE` prints it back
  (`ENUM('a', 'it''s')`, `STRUCT(a INTEGER, "b c" VARCHAR[])`, `INTEGER[3]`, `MAP(VARCHAR, HUGEINT)`).
  Refused: `BIGINT) FROM x --`, `BIGINT; SELECT 1`, `BIGINT /* */`, `BIGINT -- c`, a top-level comma, an
  unbalanced bracket, the empty string, and the doc's `ENUM(E'\' , ')) AS x , 42 AS leaked --')`.
  Mutants: no quote rule; no balance check.
- Claim 1: DuckDB refuses `DECIMAL(nextval('s'))` and a subquery inside an admitted name; nothing in it
  is evaluated. Start from `spikes/review2/namecheck.py` (a small seeded sample, not the 120,000 fuzz).
- Claim 2: an AST scan of `src/` finds no `CAST(… AS {expr})` outside `cast_to_declared_type` and a
  named list of author-typed or mode-fixed splices (decimal and `date_parse` elections, `value_map`
  outputs, supplements, `retype_to`, the elections' source types, `STATE_SQL_TYPE`, `compare`'s
  reference types), each with its reason. Mutant: a splice planted in a scanned copy.
- Claim 3: on the clean typed world, streaming, a source window, a drip and a type-2 table exit 0 with
  the world's own values; no `r` event, no closing version. Mutant: the old allow-list in the cast.
- Claim 4: `where` on the `DATE` and on the `UUID` column selects the known rows in source, dimensional
  and streaming (scalar, list, `[null]`, `not_in`); `2024-13-01` is `PredicateValueUncastable` with the
  config path, before any row is read; `2024-1-5` and `2024-01-05`, and an upper-case `UUID`, overlap in
  source's events gate. A `value_map` key over the `DATE` column matches. Mutant: the typed form is the
  element as written.
- The refusal tests that pin "unrecognized SQL type" for `BLOB`, `TIMESTAMP` and `JSON` are rewritten:
  those types now render a cast, and a string that is no type name raises `SidecarStructureError`. The
  type-name tests move from `test_records_columns.py` to `test_sql.py` with the functions.

### Phase 2: one read of a `history` value

**Delivers:** Phase 2's contracts at every site in its table.
**Claims:** 5, 6, 8, 9.
**Demo:** one unreadable value per type: base below `slice_at` and a type-2 table show NULL, the event
log, a stream and a history-grain fact show the text, and a drip drains to the one-shot export.
**Contracts:** Phase 2.
**Steps:** `source → author (1 group)`.
**Estimate:** 40 min.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/derivations/properties.py` |
| Modify | `src/fabulexa_forge/derivations/truncated_tape.py` |
| Modify | `src/fabulexa_forge/derivations/tape_end.py` |
| Modify | `src/fabulexa_forge/derivations/journey.py` |
| Modify | `src/fabulexa_forge/exporters/base/renders.py` |
| Modify | `src/fabulexa_forge/exporters/source/events.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/scd.py` |
| Create | `tests/derivations/test_history_value.py` |
| Create | `tests/exporters/test_unreadable_history_values.py` |
| Create | `docs/sprints/declared-types/demos/phase_2_unreadable_values.py` |

**Tests:**
- `read_history_value`: readable, unreadable and NULL text per type; `' 7'` reads as 7; under `VARCHAR`
  the text itself and `FALSE`.
- Claims 5 and 6, six types × base at a horizon, a source window, a type-2 version, a dimensional drip
  window, the event log, a stream, a history-grain fact, tier-1 events and snapshot: exit 0; NULL in the
  typed places, the text in the others. Mutants: `CAST` back in base; `CAST` back in the type-2 read.
- Claim 6, elections: `decimal` over the unreadable `DOUBLE` and `instant` over the unreadable `BIGINT`
  give the text in the log and in a stream, and NULL in base at a horizon (each crashes today, probed at
  planning) and in a type-2 table. A readable value that overflows the elected `DECIMAL` still fails, in
  every mode. Mutant: `election_or_text` always renders.
- Base's clean `decimal` at a horizon is unchanged for `32.535` (`32.54`). Mutant: the election reads
  the typed value (gives `32.53`).
- An unreadable run on a journey: exit 0, that interval is no journey row, the record's others are.
- Claim 8: a type-2 table over the property shows the NULL version, then the closing version with the
  cell's value; two different unreadable texts are two versions.
- Claim 9: source, base and dimensional drips over the world drain to their one-shot exports.

**Planned session boundary** after Phase 3's commit (sprint decision 9).

### Phase 3: the notice

**Delivers:** Phase 3's contracts in base, source and dimensional.
**Claims:** 7.
**Demo:** one notice per affected column with the count a query over the export confirms; none on the
clean world; none for a table whose selection leaves the rows out.
**Contracts:** Phase 3.
**Steps:** `source → author (1 group)`.
**Estimate:** 40 min.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/notices.py` |
| Create | `src/fabulexa_forge/derivations/unreadable_history.py` |
| Modify | `src/fabulexa_forge/derivations/__init__.py` |
| Create | `src/fabulexa_forge/exporters/history_notice.py` |
| Modify | `src/fabulexa_forge/exporters/base/engine.py` |
| Modify | `src/fabulexa_forge/exporters/base/renders.py` |
| Modify | `src/fabulexa_forge/exporters/source/engine.py` |
| Modify | `src/fabulexa_forge/exporters/source/renders.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/engine.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/grains.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/scd.py` |
| Create | `tests/derivations/test_unreadable_history.py` |
| Create | `tests/exporters/test_history_value_notice.py` |
| Create | `docs/sprints/declared-types/demos/phase_3_notice.py` |

**Tests:**
- Claim 7, per mode: the count equals the NULLs of that column in the delivered DuckDB table, less the
  rows whose history value is itself NULL or absent (the world has one of each). Mutant: the count
  ignores the table's `where`.
- A `where`, a `state` and a dimensional source selection that leave the affected rows out draw no
  notice. A duplicated record counts both rendered rows.
- One notice for a `decimal` column over the property, one for `from`, one for a `value_map`.
- Order: after every `reference-unrenderable` notice, tables then columns. Mutant: sites sorted by name.
- A window and tier-2 `state(T)` count their end horizon, once. At the tape's end base and a source state
  table draw none (they read the cells); a type-2 table does.
- `unreadable_properties` runs one scan per compile, none for a compile with no site (counted through a
  query spy), and returns nothing on the clean world, the spanning fixture and the bed world.
- The text equals the doc's, and reaches stderr through the CLI.

### Phase 4: typed carriage in the writers, the seam and `compare`

**Delivers:** Phase 4's contracts.
**Claims:** 10; `compare` (sprint decision 1).
**Demo:** a typed export and its `DESCRIBE`; the same table from shaped playback's `state`, loaded with
each `duckdb_type` applied, equal to the export; `fabulexa-forge compare` of the two says EQUAL.
**Contracts:** Phase 4.
**Steps:** `source → author (1 group)`.
**Estimate:** 45 min.

**Files:**
| Action | File |
|--------|------|
| Create | `src/fabulexa_forge/reader/carriage.py` |
| Modify | `src/fabulexa_forge/reader/emit.py` |
| Modify | `src/fabulexa_forge/reader/__init__.py` |
| Modify | `src/fabulexa_forge/writers/duckdb.py` |
| Modify | `src/fabulexa_forge/writers/csv.py` |
| Modify | `src/fabulexa_forge/writers/relation.py` |
| Modify | `src/fabulexa_forge/exporters/query_spec.py` |
| Modify | `src/fabulexa_forge/playback/snapshot.py` |
| Modify | `src/fabulexa_forge/compare/canonical.py` |
| Modify | `src/fabulexa_forge/compare/engine.py` |
| Modify | `tests/writers/test_relation.py` |
| Create | `tests/reader/test_carriage.py` |
| Create | `tests/writers/test_typed_columns.py` |
| Create | `tests/playback/test_typed_seam.py` |
| Create | `tests/compare/test_typed_columns.py` |
| Create | `docs/sprints/declared-types/demos/phase_4_carriage.py` |

**Tests:**
- Claim 10: `UUID`, `HUGEINT` (its maximum included), `BIT`, `TIME WITH TIME ZONE` (two offsets), `JSON`,
  `ENUM`, `UUID[]` and a `STRUCT` holding a `UUID` keep type and values through create, keyed DDL, append,
  replace and upsert; the manifest names the same types; 200,000 ordered rows keep their order
  under the outer SELECT. Mutants: `SELECT *` in the create; types read back from the registered Arrow.
- An upsert keyed on a `HUGEINT` and on a `UUID` replaces the matching row and no other.
- A query with no such column runs its own text unchanged (a statement spy), with no metadata entry.
- A CSV of the same table holds each value's DuckDB text.
- The seam: shaped `state` and `window` fields name exactly the lost types, and loading with each entry
  applied equals the DuckDB export. The bed world, the spanning fixture: no entry anywhere.
- `compare`: typed exports compare EQUAL to themselves, to the CSV export and to a text copy; one changed
  value per type is found; `UUID[]` is refused by name, as today. Mutant: `family_of` without the types.

### Phase 5: carriage in `corrupt`

**Delivers:** Phase 5's contracts; `query_arrow` gone.
**Claims:** 11, 12, 14.
**Demo:** each operation kind over the typed world, with the declared and physical types before and after;
`n/a` on a `UUID` refused by name; a `HUGEINT` sentinel beyond `DECIMAL(38,0)` written.
**Contracts:** Phase 5.
**Steps:** `source → migrate (codemod, 35 files) → author (2 groups: the corrupter's types; the two
modules the codemod cannot take)`.
**Estimate:** 50 min.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/reader/carriage.py` |
| Modify | `src/fabulexa_forge/reader/emit.py` |
| Modify | `src/fabulexa_forge/corrupters/state.py` |
| Modify | `src/fabulexa_forge/corrupters/engine.py` |
| Modify | `src/fabulexa_forge/corrupters/mirrors.py` |
| Modify | `src/fabulexa_forge/corrupters/selection.py` |
| Modify | `src/fabulexa_forge/corrupters/base_writer.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/_units.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/_mutations.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/distort_intervals.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/freeze_series.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/schema_drift.py` |
| Create | `tests/corrupters/test_typed_columns.py` |
| Create | `docs/sprints/declared-types/demos/phase_5_corrupt.py` |

Also modified: the 35 test modules the codemod takes (`emit.query_arrow(S, P)` becomes
`emit.query_typed(S, P).data`; `state.yaml` lists them, from `find_references` at planning), and by hand
`tests/reader/test_query_arrow.py`, renamed `test_query_typed.py`, and
`tests/exporters/streaming/_engine_spies.py`, which replaces the method. Archived sprint demos are not
migrated.

**Tests:**
- Claim 11: each of the twelve operations over the typed world exits 0 past its self-check; every column's
  declared type (`base.json`) and physical type (`DESCRIBE`) equals the source's, and every untouched
  value is equal. `null_cells` on the tracked `UUID` column is declared and passes (refused today as a
  forge defect). Mutant: a column rebuilt by name in `_units.py`, which drops its type entry.
- Canonical order, a `correlated` placement and `resample`'s pool over the `HUGEINT` column use numeric
  order and equality (9 before 10). Mutant: the raw registration.
- Claim 12: a sentinel over the `UUID` and the `HUGEINT` column writes the value; `n/a` is
  `CorruptValidationError` naming table, column and type.
- `retype_to: HUGEINT` is declared and written as `HUGEINT`; `retype_to: VARCHAR` over a `UUID` column
  leaves a plain text column.
- Claim 14: every corrupter golden is unchanged, and on the spanning fixture no statement gains a
  projection (a statement spy).
- Phase 2's cases once more through real `corrupt` runs of the typed world: one mode per text and typed
  place, per type.

### Phase 6: one rounding for an elected decimal (F1)

Added by control's ruling on F1 (2026-12-15), after the plan was accepted; time-boxed at about 45 min: past that it
stops and reports.

**Delivers:** an elected `decimal` over one property gives one number in every mode. Which rounding is right is
decided in the phase, by what a student comparing the base and the source export should see, under the one
declared-type rule this sprint builds, and recorded as sprint decision 13.
**Predicted:** no published row moves (no published config elects a decimal in base); the sprint-end compare confirms it.
**Demo:** one clean `DOUBLE` of 32.535 under `decimal: [10, 2]`, at a horizon and at the tape's end, in base, source,
dimensional and a stream: one number.
**Steps:** none.
**Estimate:** 40 min.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/base/renders.py` |
| Modify | `tests/exporters/test_unreadable_history_values.py` |
| Create | `tests/exporters/test_decimal_agreement.py` |
| Create | `docs/sprints/declared-types/demos/phase_6_decimal_rounding.py` |

**Tests:** the elected decimal of 32.535 and of its neighbours is equal across the modes, at a horizon and at the
tape's end; an unreadable value is still NULL in base. Mutant: the election reads the text. Phase 2's test that pins
base's `32.54` is rewritten.

### Phase 7: cleanup

**Delivers:** the small findings of the touched code and the phase reviews, time-boxed at 50 min (16%);
a test with a mutant killed for each behaviour change, clean output byte-identical, no escalation kind.
What does not fit is filed as medium.
**F3 (control's ruling, 2026-12-15):** a dimensional history grain's `where: {value: …}` compares the typed value
through `read_history_value`, as every other `where` does, where it compared the history text. Test: a `DATE` spelled
`2024-1-5`, an upper-case `UUID` and a `BIGINT` `05` each select their rows; an unreadable value reads NULL in the
condition. Mutant: the text comparison. Predicted: no published row moves (nhs filters a `VARCHAR` property).
A `value_map` output holding a quote is escaped (`dimensional/columns.py`, pre-existing, found by Phase 1's authors).
Known at planning: `is_recognized_sql_type`'s docstring calls it "the one type-name gate"; after Phase 1
it is the gate for author-written names only (F2). Module docstrings that name the moved functions.
**Demo:** each fixed finding's behaviour, one block per finding.
**Steps:** none.
**Estimate:** 50 min.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/_sql.py` |
| Create | `docs/sprints/declared-types/demos/phase_7_cleanup.py` |

Further files are those of the findings the reviews name; the phase note lists each with its commit.

### Sprint end (not a code phase), 50 min

Heavy runs once each, outside 02:00-04:30 (the nightly holds the gate), each recording wall, peak and THP
against the timing log's median (`cd ~/projects/leos_claude_starter/tools && python3 -m factory timings`,
read only). A move past 50% is fixed in the sprint; under 50% it is a finding with the numbers.

1. **Sprint review**: `/review-sprint`, then a reviewer over the whole diff (files read listed, each
   claim's deciding test by file and line). 20 min.
2. **The compare** (Claim 13), run bare: the kit gates each world itself. 5 min. Baseline:
   `git worktree add --detach ~/projects/worktrees/s4a-baseline-4e0b582 4e0b582`, `uv sync --all-extras`,
   `REPO=/home/leo/projects/worktrees/s4a-baseline-4e0b582 ~/.claude/handoffs/s5-design/clean-identity/run_all.sh capture ~/.claude/handoffs/s4-design/compare/a-baseline`;
   then on the final tree
   `REPO=/home/leo/projects/worktrees/declared-types ~/.claude/handoffs/s5-design/clean-identity/run_all.sh compare ~/.claude/handoffs/s4-design/compare/a-baseline`.
   **Predicted: 22 runs `match`, exit 0**, manifests and notices included, every peak under 4 GiB. The
   manifests name each column's type, so a match also proves no published column has a type Arrow loses.
   Anything else is a defect fixed in the sprint.
3. **security-logs' packaged `corrupt`** (Claim 14 on real data), 5 min: a script in
   `~/.claude/handoffs/s4-design/real-emit/` runs `docs/examples/security-logs/corrupt.yaml` on
   `~/.cache/forge-control/emits/4a284c048/security-logs/bundle` from the baseline tree and from the
   sprint tree, each under `gate --exclusive`, and compares `base.json` and `defects.json` byte for byte
   and every table's types and rows. **Predicted: equal; wall about 37 s, peak 3.2-3.4 GiB, under 4 GiB.**
   First on the spanning fixture, with a mutant killed (one changed cell in one table).
4. **Demos twice, `evidence.md`, the for-fold note**, then "Control session: READY FOR CI <sha>". 20 min.
   CI is the integration check; no local `make check`.

**Total: 355 min** (40 + 40 + 40 + 45 + 50 + 40 + 50 + 50).

## Claims to phases

| Claim | Phase | Decided by |
|---|---|---|
| 1 | 1 | `tests/test_sql.py` |
| 2 | 1 | `tests/test_declared_type_splices.py` (runs in every later gate) |
| 3, 4 | 1 | `tests/exporters/test_declared_types.py` |
| 5, 6, 8, 9 | 2 | `tests/exporters/test_unreadable_history_values.py`, `tests/derivations/test_history_value.py` |
| 7 | 3 | `tests/exporters/test_history_value_notice.py`, `tests/derivations/test_unreadable_history.py` |
| 10 | 4 | `tests/writers/test_typed_columns.py`, `tests/playback/test_typed_seam.py`, `tests/reader/test_carriage.py` |
| 11, 12 | 5 | `tests/corrupters/test_typed_columns.py` |
| 13 | sprint end | item 2 |
| 14 | 5, sprint end | `tests/corrupters/test_golden_output.py` unchanged; item 3 |

## Agent rules (every agent prompt carries these)

- Navigation is cclsp-first (`.claude/worker-protocol.md`); never grep a symbol in `.py`.
- Never write a bare base-format version literal in a test or source file; compare against
  `SUPPORTED_BASE_FORMAT_VERSION`.
- Read pytest's own summary line and exit code before any commit, never a trailing echo's. Single scripts
  run under `timeout 300`; a timeout is a failure to diagnose.
- Suites and mutant runs are shuffled; never `-p no:randomly`. No agent runs the full suite: the gate in
  `state.yaml` is the widest local run.
- Parallel agents get disjoint file lists. Kill only your own processes, by PID, never by pattern. `rm` only
  a literal path or `"${VAR:?}"` set in the same command, never a command substitution, never chained after
  another command.
- Real emits only under `~/.claude/handoffs/control2/gate --exclusive`, only at sprint end, only from
  `~/.cache/forge-control/emits/4a284c048`. Never `flock` the lock files.
- Phase reviews list each file of the diff they read and cite each claim's deciding test by file and line; an
  approval without the list is re-run.
- Mutant checks edit a copy, or edit and restore the file, proven by `cmp`.
- A DuckDB cursor does not inherit its connection's time zone; set it on the cursor.
- Do not push, merge or tag. Do not write in `~/projects/leos_claude_starter`.

Traps found at planning:
- `table.set_column(i, "name", array)` and any DuckDB fetch drop Arrow field metadata; `take`, `filter`,
  `select`, `slice`, `sort_by`, `append_column`, `concat_tables` (typed table first), `from_pylist(schema=)`
  and `cast(schema)` keep it. `_units.py` and `schema_drift.py` rebuild columns by name.
- `_sql.py` is imported by the reader package, so `SidecarStructureError` is imported inside the refusing
  branch, not at module level.
- `DESCRIBE` prints `VARCHAR` for `VARCHAR(12)`.

## Sprint decisions

1. **`compare` learns the types in Phase 4.** It reads forge's DuckDB exports. Probed at planning: two equal
   exports with a `UUID` column stored as text (what forge writes today) compare EQUAL; stored as `UUID` the
   dataset is refused ("unsupported type UUID", exit 2), and a `HUGEINT` or `TIME WITH TIME ZONE` column
   ends in an `AssertionError`. Options: leave it (removes an ability the day the writers change); a family
   per type (a typed export would stop matching a text copy); the `text` family over the DuckDB text. Chosen:
   the third, with `HUGEINT` kept in `integer`. It is caused by the sprint, so it is fixed in it.
   *Would change:* a wish to fail an export whose `UUID` column became text.
2. **The lost type travels in Arrow field metadata, in the corrupter too.** Options: a types mapping passed
   beside each of the corrupter's 30-odd registrations; a wrapper type around every working table; the
   metadata entry the doc already gives the seam. Chosen: the third. One mechanism, and a table a statement
   returns still says what it holds. Cost: an operation that rebuilds a column by name loses the entry, so
   Claim 11's test runs all twelve operations. Probed at planning: the projection sorts `HUGEINT` text
   numerically and the types return.
3. **The check and the cast move to `_sql.py`.** `render_typed_literal` needs them, and `_sql.py` cannot
   import the reader package at module level. Options: leave them in `reader/records_columns.py` and move
   the predicate renderer there (the renderer is shared SQL text, not reader knowledge); a third module for
   two functions. The error stays `SidecarStructureError`: the fault is in the sidecar.
4. **Base's elected rendering keeps reading the text.** The doc says an election treats an unreadable value
   as it treats NULL, which suggests handing it the typed value. In base the election reads the codec text,
   and `DECIMAL` from text and from `DOUBLE` round differently (128 of 20,003 sampled three-decimal values).
   Handing it the `DOUBLE` would move clean output. So the text is NULLed where unreadable and otherwise
   untouched. Finding F1 reports the difference itself.
5. **The journey grain is a site the doc's list omits.** Its run is cast from `history` text with a strict
   `CAST`, so an unreadable run crashes the export, which Claim 5 forbids. The grain is defined as runs of 1
   or more; a run that cannot be read is not one, so the interval is no row, and no notice counts it because
   no NULL is rendered. The history grains still show the text. Options lost: a row with a NULL run (breaks
   the grain's key); a notice of its own (a second meaning for one code). For the fold.
6. **The notice follows every `reference-unrenderable` notice of the compile.** The doc says "with" them.
   Options: interleaved per table; after. After keeps each report one call, and either is deterministic.
7. **The reads and the notice are two phases** (the doc has one). The read touches eight modules and ends a
   crash; the notice touches three engines and needs its counts proven against delivered tables. Together
   they are over the size one implementer and one review pass hold.
8. **Phases 2 and 3 write the unreadable value into the fixture**, not through `corrupt`: until Phase 5 a
   corrupt run turns the typed columns into text. Phase 5 repeats the end-to-end cases through `corrupt`.
9. **A planned session boundary after Phase 3.** S1's sprints 1 and 2 each needed a handoff after their third
   phase. Phases 4-7 read other files (writers, seam, corrupters).
10. **One union gate for every phase**, with the corrupters and compare suites in it from the start. Phases 1
    and 4 change surfaces both read.
11. **Contracts written by the planning session, not an architect agent.** The doc fixes the signatures; the
    additions were probed at planning on synthetic data.
12. **`query_arrow` is deleted.** Options: keep it beside `query_typed` (no test moves, but a public read
    that silently loses types stays, with no caller in `src/`); delete it. Chosen: the second. The migration
    is one uniform rewrite over test code.

13. **An elected decimal rounds the number, in every mode (F1; replaces decision 4 for `decimal`).** Base rounded the value's text
    (32.535 is 32.54), source, dimensional and streams the `DOUBLE` (32.53). Options: round the text everywhere (the answer taught in
    school, but it moves published source, dimensional and stream exports, and a student who casts the unrounded column gets another
    number); round the `DOUBLE` everywhere; leave it (base and source disagree on one clean value). Chosen: the `DOUBLE`. A student
    comparing base and source sees one number, and `CAST(price AS DECIMAL(10,2))` over the unrounded export gives it too. It follows the
    sprint's one rule: a `history` text is read once as its declared type, and everything else works on that value. Base cast the cell to
    text at the tape's end as well, so both paths changed. No other election differed. *Would change:* a decision to round decimal text
    in every mode.
14. **A history grain's `elapsed` bound over `value` is a read site and a notice site.** Found in Phase 2: the bound was cast
    strictly from `history.value`, so an unreadable value crashed the fact. It is read through `read_history_value` in the
    property's **declared** type, then cast to BIGINT as every other bound is: over a `VARCHAR` property a text that is no number
    stays the config error it was, and the scan counts by the same type the read uses.
    The end bound renders NULL in a typed column, so its rows are counted like any other such NULL (the success criterion counts
    every one); an unreadable start is skipped by the earliest-start rule and is not counted. Options lost: no notice (a NULL the
    reader cannot explain); counting the start (it renders no NULL of its own).

15. **What text can and cannot carry.** Found in Phase 4. (a) `UHUGEINT` and `VARINT` return from Arrow as their own type but only as
    bytes DuckDB alone reads (an opaque extension), so a CSV held raw bytes and `compare` asserted: they are carried as text. The test
    is the Arrow type DuckDB returns, nested fields included, not a list of types. (b) A `UNION` with a member type Arrow loses is
    refused by name: the text does not say which member a value is, and `UNION(n HUGEINT, s VARCHAR)` came back as the other member
    with no error. Options lost: leave it (a silent change of value); carry such a column as Arrow does, its member type changed (what
    main did; the manifest would name a type the bundle does not declare); a tag column beside it (machinery for a type the contract's
    mapping does not use). *Would change:* a producer that declares one. (c) `compare` puts every nested type outside its families;
    `DECIMAL(5,2)[]` was read as a decimal by its prefix.
    Accepted limit: a `TIMESTAMPTZ` before about 1900 nested beside a lost type (`STRUCT(u UUID, t TIMESTAMPTZ)`) can shift by seconds,
    because DuckDB's text of a local-mean-time offset drops them.

16. **A cell Python cannot hold stays an Arrow value in the corrupter.** Found in Phase 5's review: reading the sentinel and the donor
    pool through Arrow made a `TIMESTAMP_NS` between two microseconds a crash, where main cut it to microseconds. Options: read those
    values from DuckDB as main did (a silent change of value, and `infinity` became 9999-12-31); refuse them (an ability lost); carry
    every nanosecond type as text (the seam would lose a type Arrow does hold). Chosen: `cell_value` hands back the Arrow scalar when
    no Python value equals it, and it is written back exactly.

17. **A temporal value Python cannot hold is DuckDB's text in a CSV and in `compare`.** `TIMESTAMP_NS` between two microseconds, `infinity`
    and a year outside 1 to 9999 crashed a CSV export, and 24:00:00 was written as 00:00:00. Options: refuse them (no CSV of a column the
    bundle may declare); cut them (a silent change of value); carry the whole column as text (moves the CSV of every ordinary value in it).
    Chosen: the one cell's DuckDB text, every other cell unchanged. `compare` cuts digits below the microsecond, as its encoding states.
18. **Every condition over a history grain's `value` compares the typed value** (control's ruling on F3), the `fk` population of such a
    dimension and an `elapsed` bound's `other_where` included: one type lookup for the read, the condition and the load check. An
    `other_where` that names no single property keeps the text. The corrupter's own `where` over `history.value` is sprint B's.

19. **Every connection of the reader starts in UTC.** Found by CI on PR #111: an emit without a runtime anchor pinned no session zone, so
    DuckDB used the host's. One emit and one config gave another CSV text for a `TIMESTAMPTZ`, another instant for a `corrupt` sentinel
    without an offset, another text for a retype and other rows for a `where`, by machine (the first three on main too; the `where` was
    refused there). A stream and tier-1 playback never take the anchor's pin for their `after` text, so there an anchored emit differed by
    machine as well. Options: fix the CSV writer (leaves `corrupt`); pin in each caller (the next caller forgets); read a zone from the
    environment (the defect itself). Chosen: both openers in `reader/emit.py` set UTC, the zone the load checks already use, and the
    anchor's pin still overrides it. `corrupt` resolves no anchor, so it reads a text without an offset in UTC even where the emit's
    runtime names another zone, while an export's `where` reads it in the anchor's: for sprint B's corrupter `where` to settle.

Contracts that moved after Phase 1: `cast_predicate_element` and the events gate take the anchor's zone (F8); `date_parse_expr` takes the
column's label (F23).

## Owner rulings (2026-12-15, received during Phase 6; from Phase 7 on they replace what this spec says elsewhere)

1. The phase gate is `~/.claude/handoffs/control2/gate make check` with `PYTEST_ADDOPTS=--maxfail=3` (lint, mypy, the whole suite),
   in place of the union gate and the hygiene set. After a fix the failed tests run first (`uv run pytest --lf -q`), then `make check` once.
2. A run killed for memory (exit 137), or one that dies with no failing test, is re-run once; it is no failure and starts no fix cycle.
3. Mutants only where the reviewer suspects a weak test. F3's planned mutant stays.
4. Reviews still read every file of the diff.
5. Sprint end: one whole-diff review, then READY FOR CI. **Dropped:** the 22-world compare (Claim 13 moves to the nightly) and the
   sprint-end demo runs. **Kept:** security-logs' packaged `corrupt` on the real emit, both trees, under `gate --exclusive`.

## What Doesn't Change

- Clean output of every published world, manifests and notices included; every golden in the repo.
- The allow-list for types a config author writes (`retype_to`, supplement columns, `PLAIN` elections).
- Author-chosen formats stay strict: `date_parse`, `json_precision`, a `decimal` a readable value overflows.
- `split_any_kind_history_value`: a value with no colon still reads NULL in both halves (sprint C).
- Type-2 version boundaries, the as-of rule, delivery classes, notice codes that exist.
- `corrupt`'s draws, populations, oracles and `defects.json` (version 3); mutation type gates; the
  total-erasure guard and C8 (sprint B).
- The query surfaces `query` and `query_batches`.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/_sql.py` | the name check, the cast, literals over any declared type (P1); docstring (P7) |
| `src/fabulexa_forge/reader/records_columns.py`, `relations.py` | the two functions move out; imports (P1) |
| `src/fabulexa_forge/derivations/properties.py` | `try_cast_to_declared_type` gone (P1); `read_history_value`, `election_or_text` (P2) |
| `src/fabulexa_forge/derivations/truncated_tape.py`, `tape_end.py` | the cast (P1), the read (P2) |
| `src/fabulexa_forge/derivations/journey.py` | the run's read (P2) |
| `src/fabulexa_forge/derivations/unreadable_history.py`, `__init__.py` | new: the scan and the as-of ids (P3) |
| `src/fabulexa_forge/exporters/edge_render.py`, `selection_spine.py` | import; docstrings (P1) |
| `src/fabulexa_forge/exporters/history_notice.py`, `notices.py` | new: sites and report; the code (P3) |
| `src/fabulexa_forge/exporters/base/renders.py`, `engine.py` | splices (P1), reads (P2), sites (P3) |
| `src/fabulexa_forge/exporters/source/events.py`, `renders.py`, `engine.py` | `item_id` (P1), elections (P2), sites (P3) |
| `src/fabulexa_forge/exporters/streaming/engine.py` | elections (P2) |
| `src/fabulexa_forge/exporters/dimensional/scd.py`, `engine.py`, `grains.py` | splices (P1), the read (P2), sites (P3) |
| `src/fabulexa_forge/reader/carriage.py`, `emit.py`, `__init__.py` | new: carriage, `query_typed` (P4); `typed_relation`, `query_arrow` gone (P5) |
| `src/fabulexa_forge/writers/duckdb.py`, `csv.py`, `relation.py` | typed writes; the two `describe_*` helpers gone (P4) |
| `src/fabulexa_forge/exporters/query_spec.py`, `playback/snapshot.py` | the seam returns carried tables (P4) |
| `src/fabulexa_forge/compare/canonical.py`, `engine.py` | the kept types (P4) |
| `src/fabulexa_forge/corrupters/state.py`, `engine.py`, `mirrors.py`, `selection.py`, `base_writer.py` | carriage (P5) |
| `src/fabulexa_forge/corrupters/operations/_units.py`, `distort_intervals.py`, `freeze_series.py`, `schema_drift.py` | carriage (P5) |
| `src/fabulexa_forge/corrupters/operations/_mutations.py`, `dangle_reference.py`, `delete_rows.py` | splices (P1); the sentinel's carried text in `_mutations.py` (P5) |
| tests (listed per phase) | one world, eleven new modules, seven rewritten, one codemod |
| `docs/sprints/declared-types/demos/phase_{1..7}_*.py` | demos |

## Findings at planning

- **F1 (medium, pre-existing): base rounds an elected `decimal` differently from every other mode.** A
  clean `DOUBLE` of 32.535 under `decimal: [10, 2]` is 32.54 in base and 32.53 in source, because base reads
  the codec text and the others read the `DOUBLE`, which the authority's docstring requires. No published
  config elects a decimal in base. Fixing it changes what a base export delivers. Control ruled:
  fixed in this sprint, Phase 6.
- **F3 (medium, found in Phase 1's review): a history grain's `where` compares text.** `2024-1-5` on a `DATE`
  property passes the load check and selects nothing; `05` on a `BIGINT` does so on main. Control ruled: compare the
  typed value, Phase 7.
- **F2 (small): `is_recognized_sql_type`'s docstring** after Phase 1. Phase 7.

## Visible to authors and consumers

- A bundle may declare any DuckDB type: streaming, source windows, drips and type-2 tables run on tracked
  `DATE`, `UUID` and other types they refused; `where` and `value_map` work on them in every mode, an element
  the type cannot hold is refused at load.
- A DuckDB export keeps `UUID`, `HUGEINT`, `BIT`, `TIME WITH TIME ZONE`, `JSON` and `ENUM` columns' types, and
  its manifest names them. A drip file begun by an earlier version keeps the column types it was created with.
- A CSV of a `BIT` or `TIME WITH TIME ZONE` column holds its DuckDB text.
- A `history` value its column's type cannot read no longer fails an export: NULL in a typed column, the text
  in the event log, a stream, a history-grain fact and tier-1 playback, elections included. A journey interval
  whose run cannot be read is no row.
- New notice `history-value-uncastable`: table, column, count, kind, property and type.
- Arrow tables from playback: a column whose type Arrow cannot hold is a string field whose metadata entry
  `duckdb_type` names the type.
- `corrupt` keeps every declared type; `null_cells` and `sentinel` work on a `UUID` column; `retype_to:
  HUGEINT` is written as `HUGEINT`.
- `compare` accepts `UUID`, `JSON`, `ENUM`, `BIT` and `TIME WITH TIME ZONE` columns, compared as text.
- A base export's `decimal` election rounds the number as every other mode does: 32.535 under `[10, 2]` is 32.53, where it was 32.54.
- A `UNION` column with a member type Arrow loses is refused by name; a `UHUGEINT` or `VARINT` column's CSV holds its digits.
- A `corrupt` sentinel is written exactly: an integer past 64 bits, nanoseconds, `infinity`.
- `where: {value: ...}` on a history grain, and an `elapsed` bound's `other_where` over `value`, compare the typed value: `2024-1-5`, `05` and
  an upper-case `UUID` select their rows, where they selected none; an element the property's type cannot hold is refused at load.
- Source's overlap check between two `events` sources reads a zoned element without an offset in the anchor's zone, as the selection
  does: under a zone other than UTC, two sources that log one row twice are refused now, and two that share none are accepted.
- A `value_map` output may hold a quote. A CSV holds DuckDB's text for a temporal value Python cannot hold (it crashed, or wrote 24:00:00
  as 00:00:00). `compare` of a DuckDB file with itself is EQUAL.
- A zoned value reads the same on every machine: in the anchor's zone in an export, in UTC in an export without an anchor, in a stream, in tier-1
  playback and in `corrupt`. Wherever no anchor pinned the session, forge used the machine's own zone.
- No published world's output, manifest or notice moves.
