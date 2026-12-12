# Sprint: defects-visible-3 (S5 sprint 3, unresolved references)

## Purpose

Every export mode renders a reference whose target was deleted or dangled as the key
the corrupter recorded for it, so a student who exports a corrupted bundle finds a
dangling foreign key carrying a real key instead of a silent NULL; a marked bundle
with a broken presentation key exports with a notice in every mode instead of
refusing.

Design: `docs/architecture/pending/defects-visible-in-every-mode.md` (cited as "the
doc"), § Mechanism 1 (rendering a reference), § Key election (shared edge rendering),
§ Mechanism 4's identity-relation rule, Decision 22 (amended here). Cut:
`docs/sprints/defects-visible-in-every-mode-cut.md`, sprint 3 row, claims 2 (S3 part),
4, 5, 6, 8, 9, 10, 11, 21 (S3 part), 25, and cut decision 3. The doc gives the
semantics; this spec gives contracts, phases and tests and does not repeat the doc's
prose.

## Scope

**Capabilities touched:**
- Key election: the shared edge render (cell sites, the translated-site order through
  the recorded orphan key, the `reference-unrenderable` notice); every identity
  relation a translated site joins is one row per `record_id` (least key); the
  elected-key guard is a notice on a marked bundle in base, dimensional and streaming.
- Base exporter: `<p>_key` reads the `ref_index__<p>` cell at the tape's end;
  translated order at `slice_at: T` and in incremental windows; the self key reads
  the row's own cell.
- Source exporter: state cells at the tape's end; translated order at junctions, the
  event log's `changes`, a membership source's `item_id`, and the horizon compile; the
  log compares raw values for omission and update detection.
- Dimensional exporter: `resolved` / `resolved_exists` / `resolved_index` on the
  reference path; an FK whose target is not a record of the destination kind renders
  the cell or the orphan key; the population closure is kept for resolved targets.
- Derivations: the truncated presenter's `ref_index__` re-derivation takes the
  translated order; the end-of-tape state-at entry point can carry the row's own
  identity and `ref_index__` cells.
- Streaming exporter: the translated order in its identity index (least key, then the
  recorded orphan key, then the raw id); the elected-key guard moves to a pre-pass.
- Playback tier 2: inherits source and dimensional; tested.
- Corrupters / reader (scheduled vault findings): the chained-run mint seam (O7.1),
  one presentation-type accessor (O2.1), one VARCHAR predicate (O2.2), one cast rule
  for presentation keys (O2.3), shared corrupt-run test helpers (O4.2), the untested
  no-mint branch (O5.1).

**Not included:** same-instant ties (sprint 4), tape's-end authority for tracked value
columns and reconciliation (sprint 5; this sprint's cell sites are reference cells
only, and a *tracked* reference keeps today's `history` read at the tape's end), base
membership tables, any config key or `init` change, the real-emit check (after
sprint 5).

## Breaking Changes

Internal interfaces only; no config key, `init` proposal or conformant output changes
(Claim 1, held by `tests/integration/test_clean_identity.py`, unedited).

- `check_elected_key_unique` gains `kind` and `notice_sink` (Phase 3). Every caller
  passes its sink; a marked bundle gets a notice where it refused.
- `build_state_at_end_sql` gains keyword-only `record_identity` and `index_cells`
  (Phase 2). Callers and tests pass them explicitly.
- `iter_resolved_stream_events` and `iter_resolved_snapshot_events` take a prebuilt
  `StreamIdentity` (Phase 3); the identity index and the guard leave the per-row loop.
- `build_reference_path_sql` returns `resolved_exists` with `resolved_index` for every
  `record_id` terminal with at least one hop (Phase 5).
- `corrupters/_shapes.presentation_type` is deleted; callers use the reader's
  `presentation_id_type` (Phase 1).
- Observable on corrupted or hand-edited bundles only: see § Visible to authors and
  consumers at the end.

## Success Criteria

- [ ] On a marked bundle, every reference to a deleted or dangled target renders, in
      every mode, the id under `record_id`, the recorded `record_index` under
      `record_index`, and the recorded `presentation_id` under `presentation_id`
      (Claims 4, 5, 6, 9, 10, 21 S3, 25).
- [ ] A NULL with `reference-unrenderable` appears only in the doc's four cases, once
      per (table, column), with the right count; no Claim 4–6 fixture draws it, and
      no clean fixture does (Claims 2 S3, 8).
- [ ] Base, dimensional and streaming export a marked bundle whose presentation key is
      nulled, mutated or duplicated, with one `elected-key-duplicate` notice; an
      unmarked bundle still refuses (Claim 11).
- [ ] A translated site joins one row per `record_id` with the least key: a
      conflicting duplicate never fans a row out (cut decision 3).
- [ ] A chained corrupt run never mints an id or presentation key an earlier run
      recorded as an orphan (O7.1); the five code-quality items are resolved.
- [ ] Clean identity: the golden test passes unedited in every phase's `make check`;
      the published-world compare matches all 22 (world, config) runs at sprint end,
      peak under 4 GiB, THP recorded.
- [ ] `docs/sprints/defects-visible-3/evidence.md` maps every claim part to a test
      and a killed mutant.

## Contracts

Signatures and docstrings only. No default parameter values.

### Phase 1: reader and `_sql.py`

```python
# src/fabulexa_forge/_sql.py
def is_varchar_type(sql_type: str) -> bool:
    """Whether `sql_type` is DuckDB's VARCHAR, bare or length-parameterized.

    The one VARCHAR test: `render_typed_literal`, the second `_sql.py` site
    and `dangle_reference` all call it (vault O2.2).

    Args:
        sql_type: A DuckDB type name as the sidecar or config declares it.

    Returns:
        True for 'VARCHAR' and 'VARCHAR(<n>)' in any case, False otherwise.
    """


# src/fabulexa_forge/reader/records_columns.py
def presentation_id_type(table: "TableSpec") -> str | None:
    """The declared type of a records table's `presentation_id` column.

    The one presentation-type lookup (vault O2.1): the reader's
    `_presentation_types` and every corrupter (over its working TableSpec,
    which `schema_drift` may have evolved) call it.

    Args:
        table: A records-category TableSpec.

    Returns:
        The column's declared type string, or None when the table carries no
        `presentation_id` column.
    """


def is_declared_type_name(sql_type: str) -> bool:
    """Whether a sidecar-declared column type is a DuckDB type name by shape.

    An anchored grammar: one or more words of letters, digits and underscores
    separated by single spaces, optionally followed by one parenthesized list
    of one or two unsigned integers (e.g. 'BIGINT', 'UBIGINT', 'UUID', 'DATE',
    'TIMESTAMP WITH TIME ZONE', 'VARCHAR(12)', 'DECIMAL(18, 3)'), nothing
    after it. Not an allow-list: the contract lets a producer declare any
    DuckDB type (C2), so the gate keeps only what cannot be a type name.

    Args:
        sql_type: The declared type string.

    Returns:
        True when the string has the shape, False otherwise.
    """


def cast_to_declared_type(expr: str, sql_type: str, *, try_cast: bool) -> str:
    """`CAST(expr AS sql_type)` (or `TRY_CAST`) for a sidecar-declared type.

    The one cast rule for presentation keys (vault O2.3, sprint decision 4):
    every SQL that casts to a `presentation_id` type — `delete_rows`' least
    keys, `dangle_reference`'s mint, the orphan-key relation — splices the
    type through this function.

    Args:
        expr: A SQL expression or literal, already rendered.
        sql_type: The column's declared type.
        try_cast: True renders TRY_CAST, False CAST.

    Returns:
        The cast expression.

    Raises:
        SidecarStructureError: `sql_type` fails `is_declared_type_name`.
    """


# src/fabulexa_forge/reader/relations.py
def build_orphan_key_relation_sql(
    sidecar: "Sidecar",
    kind: str,
    surface: "Literal['record_index', 'presentation_id']",
) -> str | None:
    """The orphan keys a bundle's corrupt runs recorded for one kind, as a relation.

    One row per `(kind, record_id)` of `sidecar.orphan_keys` whose key in
    `surface` is known: every orphan key under `record_index`; under
    `presentation_id` only keys that carry one. Columns `(record_id,
    <surface>)`: `record_id` VARCHAR; `record_index` BIGINT; `presentation_id`
    in the kind's declared type, each value rendered as a literal (a JSON
    integer as digits, a string single-quoted) and cast through
    `cast_to_declared_type(..., try_cast=False)`. A VALUES relation: it reads
    no table, so it binds the same inside a truncation shadow.

    Args:
        sidecar: The open emit's sidecar.
        kind: A records kind.
        surface: The key surface to project.

    Returns:
        The SELECT, or None when the kind has no such orphan key (the caller
        composes no join).

    Raises:
        SidecarStructureError: The marker is malformed or conflicting
            (propagated from `Sidecar.orphan_keys`), or the kind's
            `presentation_id` type fails `is_declared_type_name`.
    """
```

`corrupters/operations/dangle_reference._mint_orphan_key` (behaviour change, O7.1):
*n* is the smallest non-negative integer such that `__dangling__<n>` is absent from
K's working `record_id` column, from the ids this run deleted from K, **and from every
`record_id` of K in the source's `Sidecar.orphan_keys`**; and its presentation mint,
when there is one, is absent from K's working `presentation_id` column, from this run's
deleted presentation keys of K, **and from every `presentation_id` of K in the
source's `Sidecar.orphan_keys`** (sprint decision 2). `_presentation_mint`,
`_held_presentation_mints` and `delete_rows._least_keys` use `is_varchar_type` and
`cast_to_declared_type`.

### Phase 1: test support

```python
# tests/_support/spanning.py
def write_spanning_presentation_typed(
    dest: Path, customer_type: Literal["UBIGINT", "UUID"]
) -> None:
    """The spanning fixture with one presentation kind whose type the dangle
    mint cannot use: `customer` carries a `presentation_id` of
    `customer_type`. UBIGINT: a `counter` key space (prefix "", width 0,
    start 1001), k01 1001, k02 1002. UUID: a `uuid` key space, k01
    '00000000-0000-4000-8000-000000000001', k02 '...-000000000002'. No other
    kind carries one; every other row is `write_spanning(dest, None)`'s.
    Passes C1-C20 (verified at planning for both types, together with a
    `corrupt` run deleting k02 and dangling `records__order.prop__customer`).

    Args:
        dest: An existing, empty directory.
        customer_type: The customer `presentation_id` type.
    """


# tests/_support/corrupt_runs.py  (new; vault O4.2)
def spanning_dir(dest: Path) -> Path:
    """Create `dest` and write the plain spanning fixture into it.

    Returns:
        `dest`.
    """


def run_corrupt(
    source: Path,
    operations: Sequence[Mapping[str, object]],
    out: Path,
    seed: int,
) -> Path:
    """Validate `operations` (each as an author writes it in YAML) into a
    CorruptConfig with `seed`, run `corrupt_emit` over `source` into `out`.

    Returns:
        `out`.
    """
```

`tests/corrupters/test_chained_orphans.py` and `tests/corrupters/test_orphan_keys.py`
import these and drop their own `_spanning` / `_corrupt` copies (a file may keep a
thin local wrapper that reads its run's keys).

### Phase 2: the shared edge render

```python
# src/fabulexa_forge/exporters/election.py
def least_key_relation_sql(
    relation_sql: str,
    surface: "Literal['record_index', 'presentation_id']",
) -> str:
    """One row per record_id over an identity relation, carrying its least key.

    `SELECT record_id, MIN(<surface>) AS <surface> ... GROUP BY record_id`
    over a record-index or presentation-key relation (typed MIN, NULLs
    ignored; NULL only when the record carries no non-NULL key). Every
    translated site joins this, never the DISTINCT relation itself; the
    elected-key guard keeps counting the DISTINCT relation, so a record with
    two keys stays visible to it (sprint decision 8).

    Args:
        relation_sql: A SELECT projecting (record_id, <surface>).
        surface: The key column's name.

    Returns:
        The SELECT, same columns, typed as the input.
    """


# src/fabulexa_forge/exporters/edge_render.py  (new)
@dataclass(frozen=True)
class EdgeRender:
    """One reference column's rendering, composed into a mode's SELECT.

    Attributes:
        joins: LEFT JOIN clauses the expression needs, each aliased under the
            caller's prefix (empty at a cell site under `record_id` /
            `record_index`).
        expr: The SELECT-list expression, typed `column_type`, no alias.
        unrenderable: A boolean SQL predicate over the same joins, true exactly
            on rows that render NULL by step 5 of the translated-site order;
            the literal `FALSE` when `column_type` is VARCHAR (by
            `is_varchar_type`) or every target surface at a cell site is
            `record_id` / `record_index`.
        column_type: The caller's plan-fixed column type, echoed.
    """

    joins: tuple[str, ...]
    expr: str
    unrenderable: str
    column_type: str


def build_edge_render(
    sidecar: "Sidecar",
    fork_path: str,
    target_kinds: tuple[str, ...],
    surfaces: "Mapping[str, KeySurface]",
    id_expr: str,
    kind_expr: str | None,
    index_cell_expr: str | None,
    horizon_ns: int | None,
    column_type: str,
    alias: str,
) -> EdgeRender:
    """Render one reference column by the doc's rule (§ Mechanism 1, The rendering).

    A NULL id renders NULL. The row's kind is `kind_expr`'s value, or the
    sole declared target when `kind_expr` is None or its value is NULL and
    `target_kinds` has exactly one entry; a kind outside `target_kinds`, or
    a NULL kind over several targets, has no key (steps 4-5).

    Cell site (`index_cell_expr` given: the edge's own records row at the
    tape's end, or the truncated presenter's cell): a `record_id` surface
    renders `id_expr`, a `record_index` surface renders `index_cell_expr`, a
    `presentation_id` surface takes the translated order (the bundle has no
    presentation cell for an edge).

    Translated site (`index_cell_expr` None), for a non-NULL id under the
    row's kind's surface S: under `record_id` the id at once; otherwise the
    first of (1) its key in K's identity relation at `horizon_ns` (unqualified
    table names, so it binds a truncation shadow when one wraps the query),
    through `least_key_relation_sql`; (2) its key in K's identity relation
    read from the physical `main."records__<K>"` (the emit's own tape's end,
    beneath any shadow), through `least_key_relation_sql`; (3) its key in
    `build_orphan_key_relation_sql(sidecar, K, S)`; (4) the id verbatim when
    `column_type` is VARCHAR; (5) NULL.

    Every value is cast to `column_type` (a VARCHAR column receives each
    kind's key as VARCHAR text). The joins are keyed one-to-one per spine
    row, so no join multiplies a row.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        target_kinds: The column's declared targets, in declaration order
            (one for a fixed reference; may be empty).
        surfaces: Each target kind's surface for this column (the elected
            surface, or `record_index` for base's `<p>_key`).
        id_expr: SQL of the id-space value (VARCHAR).
        kind_expr: SQL of the row's target-kind column (any-kind edge or
            member field); None for a fixed reference.
        index_cell_expr: SQL of the edge's own `ref_index__` cell at a cell
            site; None at a translated site.
        horizon_ns: The site's exclusive horizon; None for the tape's end of
            the relations the query binds.
        column_type: The column's plan-fixed type (the mode's rendered-type
            rule; BIGINT for base's `<p>_key`).
        alias: A unique alias prefix for the joins.

    Returns:
        The EdgeRender.

    Raises:
        ExportError: `surfaces` names a kind outside `target_kinds`, or a
            kind of `target_kinds` has no surface.
        SidecarStructureError: As `build_orphan_key_relation_sql`.
    """


@dataclass(frozen=True)
class UnrenderableSite:
    """One output column whose rendering can hit step 5.

    Attributes:
        table: The output table name (after `rename`).
        column: The output column name (after `rename`).
        surfaces: The column's target surfaces, as passed to the render.
        target_kinds: The column's declared targets.
        column_type: The column's type.
        count_sql: A SELECT returning one BIGINT: the output rows whose
            `EdgeRender.unrenderable` predicate holds.
    """

    table: str
    column: str
    surfaces: "Mapping[str, KeySurface]"
    target_kinds: tuple[str, ...]
    column_type: str
    count_sql: str


def report_unrenderable_references(
    emit: "Emit",
    sites: "Sequence[UnrenderableSite]",
    notice_sink: "NoticeSink",
) -> None:
    """Deliver one `reference-unrenderable` notice per site with a NULL rendering.

    Runs each site's count after the compile and before any data is written,
    in the order given (tables in declared order, columns in output order).
    A zero count delivers nothing. The message is the doc's § Notices text,
    with the count, the surface(s), the target kind(s), the column type and
    the remedy. Never changes output or exit status; fires on any bundle,
    marked or not.

    Args:
        emit: The open emit (the handle the compile's SQL binds to).
        sites: The compile's sites whose column type is not VARCHAR.
        notice_sink: The caller's notice sink.

    Raises:
        RunDatabaseError: A count fails in DuckDB.
    """
```

`fabulexa_forge.notices` gains `REFERENCE_UNRENDERABLE: Final = "reference-unrenderable"`
in its code registry.

```python
# src/fabulexa_forge/derivations/state_at.py  (signature change)
def build_state_at_end_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    *,
    record_identity: tuple[str, ...],
    index_cells: bool,
) -> str:
    """As today, plus two opt-in projections of the row's own records cells.

    `record_identity`: the same allowed subset and placement as
    `build_state_at_sql`'s (`record_index`, `origin`, `origin_number`, after
    `presentation_id`), read from the row's own records row. `index_cells`:
    each selected reference property's `ref_index__<p>` cell, verbatim from
    the row's own records row, placed after its `prop__<p>` (after
    `ref_kind__<p>` for an any-kind pair). Both are cells of the row, so a
    duplicated record's copies each carry their own. The horizoned entry
    point gains neither cell projection: a `ref_index__` cell is the tape's
    end's statement (the doc's cell site), wrong before it.

    Raises:
        ExportError: `record_identity` names a column outside the allowed
            subset or absent from the kind's table (as `build_state_at_sql`).
    """
```

### Phase 3: the guard as a notice, and streaming's identity

```python
# src/fabulexa_forge/exporters/election.py
def elected_key_duplicate_notice(
    kind: str,
    surface: "Literal['record_index', 'presentation_id']",
    counts: ElectedKeyCounts,
    renderings: "Sequence[str]",
) -> "Notice":
    """Moved unchanged from `exporters/source/elected_keys.py` (source keeps
    calling it): the `elected-key-duplicate` notice text, the least-key
    sentence appended when rows exceed distinct record_id."""


def check_elected_key_unique(
    emit: "Emit",
    relation_sql: str,
    kind: str,
    surface: "Literal['record_index', 'presentation_id']",
    context_label: str,
    notice_sink: "NoticeSink",
) -> None:
    """Guard one composed identity relation as a bijection on record_id.

    Counts with `elected_key_counts` (the DISTINCT relation, never the
    least-key relation). A bijection: nothing. Otherwise, on a marked bundle
    (`emit.sidecar.forge_corruption` non-empty) delivers
    `elected_key_duplicate_notice(kind, surface, counts, [context_label])`
    and returns, so the export proceeds; on an unmarked bundle raises with
    today's message.

    Args:
        emit: The open emit.
        relation_sql: The identity relation as the render composes it.
        kind: The guarded kind.
        surface: The elected surface.
        context_label: The table, edge or stream the guard names.
        notice_sink: The caller's notice sink.

    Raises:
        ElectedKeyDuplicate: Not a bijection, and the bundle is unmarked.
        RunDatabaseError: The aggregate fails (propagated).
    """


# src/fabulexa_forge/exporters/streaming/engine.py
@dataclass(frozen=True)
class StreamIdentity:
    """Every identity rendering a resolved stream set needs, built once
    before the first event.

    Attributes:
        keys: For each (kind, non-record_id surface) the streams render, the
            record_id -> codec-text map of the translated order: each record's
            least key (`least_key_relation_sql` over the end-of-tape
            relation, rendered `CAST(... AS VARCHAR)` by DuckDB), then each
            recorded orphan key of the kind in that surface
            (`build_orphan_key_relation_sql`, rendered the same way) whose
            record_id names no record. A lookup that misses renders the raw
            record_id (step 4: every streamed field is text).
    """

    keys: "Mapping[tuple[str, str], Mapping[str, str]]"


def build_stream_identity(
    emit: "Emit",
    resolution: StreamResolution,
    notice_sink: "NoticeSink",
) -> StreamIdentity:
    """The streaming pre-pass: guard and build every identity index.

    Collects, statically from `resolution`, every (kind, surface) with a
    non-record_id surface that any resolved stream renders: a kind stream's
    elected and published identity surfaces, each fixed or any-kind
    reference's target kinds' surfaces, each membership stream's owner and
    member-field kinds' surfaces. For each, in sorted order, runs
    `check_elected_key_unique` over the kind's end-of-tape DISTINCT relation
    (notice on a marked bundle, raise on an unmarked one), then builds its
    index. Runs SQL, so it is never part of the sidecar-only open.

    Raises:
        ElectedKeyDuplicate: As the guard, before any event is produced.
        RunDatabaseError: A query fails.
    """
```

`iter_resolved_stream_events(emit, config, anchor, resolution, identity, start, end)`
and `iter_resolved_snapshot_events(emit, config, anchor, resolution, identity,
at_sim_time)` take the prebuilt `identity: StreamIdentity` and build no index
themselves. `iter_stream_events` builds it after `resolve_streams` with its sink. The
stream-playback head (`playback/stream.py`) builds it at the first pull of any ask,
with the sink it was opened with, and memoizes it on the head, so a `seek`'s two phases
and later asks reuse one index and deliver its notices once. A kind stream's message
key and identity fields render the event's own records-row identity cell (NULL when
the cell is NULL); a membership stream's owner key and every reference and member field
take the index.

`dimensional/populations.dim_identity_relation_at_end_sql` is unchanged (the guard
reads it); the FK render joins `least_key_relation_sql` over it.

### Phase 4: source

No new public function. Behaviour changes, each in the plan/render/events module that
owns the site today:

- State tables at the tape's end are cell sites: the plan projects each referencing
  column's `ref_index__<p>` from the records row (today never projected) and renders
  through `build_edge_render` with `index_cell_expr` set.
- Junction owner and member columns, a state table in the horizon compile, every
  event-log `changes` reference entry and a membership source's `item_id` are
  translated sites through `build_edge_render` (the horizon compile passes
  `horizon_ns` None under its shadow; step 2 reads the physical table).
- `changes` entries render under a `record_id` surface as the id (today NULL when
  the target is absent), and are codec text: step 4 applies there, so `changes` never
  draws `reference-unrenderable` (sprint decision 13).
- A fixed reference's create-entry omission and update-diff detection compare the raw
  `prop__<p>` lag values (today the translated ones), as any-kind and membership
  entries already do.
- `report_unrenderable_references` runs over every typed translated site of the
  selected units, at the full export and at every horizon compile (so tier-2 source
  shapes and source drips deliver it).
- A records source's `item_id` (the event's own record) is unchanged.

### Phase 5: dimensional and the truncated presenter

```python
# src/fabulexa_forge/derivations/reference_resolution.py  (return change)
def build_reference_path_sql(
    sidecar: "Sidecar",
    fork_path: str,
    anchor_kind: str,
    hops: "Sequence[ReferenceHop]",
    terminal_projection: str,
    *,
    per_anchor_row: bool,
) -> str:
    """As today (sprint 1), plus two columns for a 'record_id' terminal with at
    least one hop:

    - `resolved_index`: the `ref_index__` cell beside the last reference
      column, on the row that holds it (the anchor row for a one-hop path,
      each copy its own under `per_anchor_row`; the least over a hop target's
      disagreeing copies otherwise), NULL when a hop before the last is
      unresolved;
    - `resolved_exists` (BOOLEAN): whether the last hop's target kind holds a
      row for `resolved` (and, for an any-kind last hop, the row's kind cell
      names that kind); FALSE when `resolved` is NULL.

    Returns:
        (record_id[, row_ordinal], resolved[, resolved_index, resolved_exists]).
    """
```

- `dimensional/fk.py`: an FK value is today's path (population closure, then the
  surface dispatch joining `least_key_relation_sql` over
  `dim_identity_relation_at_end_sql`) when `resolved_exists`, and otherwise
  `build_edge_render` over the destination kind: a records-row hop is a cell site
  (`index_cell_expr` = `resolved_index`, whose value under a truncation is the
  presenter's cell), a `via: membership` FK and a point-in-time `as_of` FK are
  translated sites (the `as_of` horizon; None for a membership edge). A NULL
  `resolved` (absent property, broken earlier hop, a kind cell naming another kind)
  stays NULL. FKs on an SCD-2 dimension stay refused at load (no site).
- `dimensional/engine.py`: `report_unrenderable_references` over every typed FK site
  after the compile, at the one-shot export, every drip window and every tier-2 ask.
- `derivations/truncated_tape._build_ref_index_join` / `_build_ref_index`: a non-NULL
  reconstructed id's `ref_index__<p>` is the first of the spine at T (today), the
  physical spine without the T predicate (a later record's own index), and the
  recorded orphan index (`build_orphan_key_relation_sql(..., "record_index")`), else
  NULL. Each relation one row per `record_id`, least index.

## Phases

Every phase:
- writes its claim → deciding test (file:line) → mutant → failing assertion rows to
  `docs/sprints/defects-visible-3/evidence.md` as it goes;
- runs its working suites shuffled (never `-p no:randomly`) and names them with
  minutes in the phase note, then `~/.claude/handoffs/control2/gate make check` at
  phase end (state.yaml `gates.tests`), reading pytest's summary line before the
  commit;
- runs `tests/test_version_literal_hygiene.py` when it adds a test file;
- keeps `tests/integration/test_clean_identity.py` and its goldens unedited, and the
  spanning fixture unchanged.

**Phase review (every phase).** The reviewer prompt itself must require, and an
approval without them is re-run, not counted: (1) the list of every file of the diff
the reviewer read; (2) for each claim of the phase, the deciding test cited by file
and line *as opened in the test file*, not as quoted in evidence.md; (3) one mutant
per claim re-run or its evidence row checked against the code; (4) a check that every
changed test's intent matches the spec (a flipped expectation cites the doc's rule).
Every agent prompt carries RULES § Safety: `rm` only a literal path or `"${VAR:?}"`
set in the same command; kill by PID, never `pkill -f`; long runs through
`~/.claude/handoffs/control2/gate`; single tests and scripts under `timeout 300`;
never a bare base-format version literal.

### Phase 1: Orphan-key plumbing and the scheduled corrupter items

**Delivers:** the one presentation-type accessor, VARCHAR predicate and cast rule
(O2.1–O2.3); the orphan-key relation every exporter will join; the chained-run mint
seam fixed (O7.1) with Decision 22's amendment; the typed presentation variant; the
no-mint branch tested (O5.1, corrupter half); shared corrupt-run helpers (O4.2).
**Demo:** a chained run over a hand-marked source mints `__dangling__2` (the earlier
orphan holds id `__dangling__0` and presentation key `__dangling__1`); the orphan-key
relation over the UUID variant (k02 deleted, `order.customer` dangled) prints k02's
UUID key typed UUID and the dangle with no presentation key; the UBIGINT variant's
dangle records none.
**Contracts:** Phase 1 contracts above.
**Steps:** `source → author` (the cast rule and mint over the reader/corrupter
surface, then tests over the same surface in fresh context).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/_sql.py` |
| Modify | `src/fabulexa_forge/reader/records_columns.py` |
| Modify | `src/fabulexa_forge/reader/sidecar.py` |
| Modify | `src/fabulexa_forge/reader/relations.py` |
| Modify | `src/fabulexa_forge/corrupters/_shapes.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/dangle_reference.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/delete_rows.py` |
| Modify | `tests/_support/spanning.py` |
| Create | `tests/_support/corrupt_runs.py` |
| Modify | `tests/test_sql.py` |
| Modify | `tests/reader/test_records_columns.py` |
| Modify | `tests/reader/test_relations.py` |
| Modify | `tests/reader/test_fixtures.py` |
| Modify | `tests/corrupters/test_orphan_keys.py` |
| Modify | `tests/corrupters/test_chained_orphans.py` |
| Create | `docs/sprints/defects-visible-3/demos/phase_1_orphan_key_plumbing.py` |

Other callers of `corrupters/_shapes.presentation_type` (found with cclsp
`find_references`) switch to `presentation_id_type` in this phase.

**Tests (each kills the named mutant):**
- `is_varchar_type`: 'VARCHAR', 'varchar', 'VARCHAR(10)' true; 'VARCHAR2', 'UUID',
  'BIGINT' false. Mutant: prefix test without the parenthesis.
- `is_declared_type_name`: 'BIGINT', 'UBIGINT', 'UUID', 'DATE', 'TIMESTAMP WITH TIME
  ZONE', 'VARCHAR(12)', 'DECIMAL(18, 3)' true; `BIGINT) --`, `UUID; SELECT 1`,
  `INTEGER[]`, '' false. Mutant: unanchored grammar.
- `cast_to_declared_type` renders CAST / TRY_CAST and raises SidecarStructureError on a
  failing type. Mutant: gate dropped.
- `presentation_id_type` returns each spanning-presentation kind's type and None for a
  kind without the column; `Sidecar` parsing and the corrupters agree on the typed
  variants. Mutant: always None.
- `build_orphan_key_relation_sql` on the presentation variant after deleting k02 and
  courier r02 and dangling `order.customer` and `order.courier`: record_index rows
  (`k02` 1, `__dangling__0` -1, ...); presentation rows typed BIGINT (1002, -1) and
  VARCHAR ('CR-02', '__dangling__0'); on the UUID variant k02's key typed UUID and no
  presentation row for the dangle; None for a kind without orphans and on a clean
  bundle. Mutants: presentation cast dropped (UUID compares as VARCHAR: the typed
  assertion fails); orphans without a presentation key emitted as NULL rows.
- Typed variant: both types pass C1–C20 (`assert_conformant`) and declare only
  `customer` with the given type. Mutant: customer type left BIGINT.
- O5.1 (corrupter half): on the UBIGINT variant a dangle toward `customer` records no
  `presentation_id` and n = 0; on the UUID variant a dangle records none and a
  deleted k02 records its UUID text. Mutant: `_presentation_mint` returns `-(n+1)` for
  every non-VARCHAR type, without the type test and the TRY_CAST (the recorded key
  appears). Dropping only the signed-type test is an equivalent mutant (TRY_CAST of a
  negative to UBIGINT or UUID is NULL); evidence.md records it as such.
- O7.1 seam (`test_chained_orphans.py`): the presentation variant `(1001, "CR-", 2,
  1)` hand-marked with an earlier entry recording `{kind: courier, record_id:
  "__dangling__0", record_index: 9, presentation_id: "__dangling__1"}`; a chained
  `dangle_reference` on `records__order.prop__courier` records
  `OrphanKey("courier", "__dangling__2", -3, "__dangling__2")`, the output opens, and
  `Sidecar.orphan_keys` holds both. Mutants: earlier ids left out of the domain (n =
  0: opening the output raises SidecarStructureError); earlier presentation keys left
  out (n = 1).
- Shared helpers: both corrupter test files import `tests/_support/corrupt_runs.py`;
  their tests pass unchanged in intent.
- Existing: `tests/corrupters`, `tests/reader`, `tests/test_sql.py` green.

**Working suites:** `uv run pytest tests/corrupters tests/reader tests/test_sql.py
tests/exporters/test_base_relations.py tests/test_version_literal_hygiene.py`.

### Phase 2: The shared edge render, in base

**Delivers:** `build_edge_render`, `least_key_relation_sql`,
`report_unrenderable_references` and the notice code; base renders every reference by
the rule: `<p>_key` from the `ref_index__<p>` cell at the tape's end, the translated
order at `slice_at: T` and in incremental windows, `prop__<p>` under a target's
`presentation_id` election by the translated order, the self `<kind>_key` and self
`presentation_id` from the row's own cells; `reference-unrenderable` in base.
**Demo:** the presentation variant with k02 deleted and `order.customer` dangled,
exported in base at the tape's end and at a `slice_at` before the corrupt-free tail:
`order.customer_key` prints `1` (k02's old index) and `-1`; under a `presentation_id`
election on customer, `prop__customer` prints 1002 and -1; an unmarked copy with a
hand-dangled id at `slice_at` prints NULL with one `reference-unrenderable` notice.
**Contracts:** Phase 2 contracts above.
**Steps:** `source → migrate (codemod, 4 files) → author (6 files)`.

**Files:**
| Action | File |
|--------|------|
| Create | `src/fabulexa_forge/exporters/edge_render.py` |
| Modify | `src/fabulexa_forge/exporters/election.py` |
| Modify | `src/fabulexa_forge/notices.py` |
| Modify | `src/fabulexa_forge/derivations/state_at.py` |
| Modify | `src/fabulexa_forge/exporters/base/renders.py` |
| Modify | `src/fabulexa_forge/exporters/base/plan.py` |
| Modify | `src/fabulexa_forge/exporters/base/engine.py` |
| Create | `tests/exporters/test_edge_render.py` |
| Create | `tests/exporters/base/test_unresolved_references.py` |
| Modify | `tests/derivations/test_state_at_end.py` |
| Modify | `tests/derivations/test_any_kind_pair.py` |
| Modify | `tests/derivations/test_as_of_rule.py` |
| Modify | `tests/exporters/base/test_renders.py` |
| Modify | `tests/exporters/base/test_spanning_export.py` |
| Modify | `tests/exporters/base/test_reference_keys.py` |
| Modify | `tests/exporters/base/test_any_kind_references.py` |
| Modify | `tests/exporters/base/test_election_renders.py` |
| Create | `docs/sprints/defects-visible-3/demos/phase_2_edge_render_base.py` |

**Tests:**
- `test_edge_render.py` (unit, SQL composed over a small SELECT on the marked
  presentation variant and the UBIGINT variant): each step of the order decides a
  value — step 1 resolved; step 2 a record created after the horizon renders its own
  key (`mispoint_reference` with `created_after_reference`, or a base horizon below
  k02's creation); step 3 a deleted target's old index / presentation key and a
  dangle's -1 / minted key; step 4 the id in a VARCHAR column; step 5 NULL with the
  predicate true on exactly those rows. Cell site: `record_index` renders the cell
  (a cell differing from the translation renders the cell), `record_id` the id,
  `presentation_id` translates. NULL id → NULL and predicate false. Kind outside the
  targets → no key; NULL kind over one target → that target; over two → no key. A
  conflicting duplicate's two presentation keys render the least, one row per spine
  row. Under a shadow binding `records__customer` to a truncated relation, step 2
  still finds a record the shadow drops. Mutants: each step removed in turn; step 2
  read unqualified (shadowed); `least_key_relation_sql` replaced by the DISTINCT
  relation (row count doubles); the cell ignored at a cell site.
- `least_key_relation_sql`: one row per record_id, typed MIN, NULL only when all keys
  NULL. Mutant: MAX.
- `build_state_at_end_sql` (`test_state_at_end.py`): `index_cells` places
  `ref_index__<p>` after `prop__<p>` (after `ref_kind__<p>` for a pair) with each
  copy's own cell; `record_identity` as the horizoned builder; a bad identity name
  raises. Mutants: index read from a joined target spine; projection placed last.
- `tests/exporters/base/test_unresolved_references.py`:
  - Claim 4: dangle of `order.customer` at the tape's end: `customer_key` -1,
    `prop__customer` `__dangling__0`.
  - Claim 5: delete of k02 (referenced by o02) and r02: at the tape's end, at
    `slice_at` before the end and in an incremental window, `customer_key` 1, under a
    `presentation_id` election `prop__customer` 1002 and `prop__courier` 'CR-02';
    under `record_id` the id. Mutant: the translated order without step 3 (NULL).
  - Claim 6: dangle under `presentation_id` renders -1 (BIGINT customer) and
    '__dangling__0' (VARCHAR courier), at the tape's end and at `slice_at`.
  - Cast rule in an export (O2.3): on the UUID variant with k02 deleted, under a
    `presentation_id` election on customer, `prop__customer` of o02 renders k02's UUID
    and the output column's type is UUID. Mutant: the orphan relation's value left as
    VARCHAR text (the column type or the value assertion fails).
  - Claim 8 (base parts): a target created after `slice_at` renders its own index
    (step 2); an unmarked bundle with a hand-dangled id at `slice_at` renders NULL with
    exactly one `reference-unrenderable` notice naming the table, column and count 1;
    the dangle on the UBIGINT variant under `presentation_id` renders NULL with one
    notice (fourth case); none of the Claim 4–6 exports draws the notice.
  - Self key: `CONFLICTING_K01_ROW` (k01 indexes 0 and 7) exports two customer rows
    with `customer_key` 0 and 7 (today four rows). Mutant: the self-key join restored.
  - Translated least key: a conflicting presentation duplicate of k01 (marked, via
    `duplicate_rows` with a mutated `presentation_id`) with the customer table
    excluded renders each order naming k01 once with k01's least key. Mutant: the
    DISTINCT relation joined (orders double).
- Flips (author, each citing the doc's rule): `test_reference_keys.py`
  (`test_dangling_reference_id_present_key_null` stays NULL on its unmarked bundle
  at a horizon and now asserts the notice; at the tape's end the key is the
  `ref_index__` cell; `test_target_created_at_or_after_horizon_id_present_key_null`
  and `test_horizon_binding_resolves_against_respective_horizon_population` now
  expect the later record's own index); `test_any_kind_references.py`
  (`test_key_null_before_target_creation_id_stays` → the target's own key;
  `test_undeclared_kind_cell_null_key_keeps_id` keeps NULL and asserts the notice;
  the `build_state_at_end_sql` call gains the keywords);
  `test_election_renders.py::test_elected_edge_value_condition_table` (the condition
  rows for an unresolved id follow the order).
- Migrate (codemod: add `record_identity=(), index_cells=False` to every
  `build_state_at_end_sql` call): `test_any_kind_pair.py`, `test_as_of_rule.py`,
  `base/test_renders.py`, `base/test_spanning_export.py`. `test_state_at_end.py` and
  `base/test_any_kind_references.py` take the same change inside their author step.
- Existing base, derivations and incremental suites green; the clean-identity goldens
  unchanged (base at every horizon is in them).

**Working suites:** `uv run pytest tests/exporters/base tests/exporters/test_edge_render.py
tests/exporters/test_election.py tests/derivations tests/exporters/test_base_relations.py
tests/incremental`.

### Phase 3: The elected-key guard as a notice; streaming's identity

**Delivers:** `check_elected_key_unique` notices on a marked bundle in base, dimensional
and streaming (source unchanged); the shared notice text; streaming's pre-pass
(`build_stream_identity`) with the translated order (least key, recorded orphan key,
raw id); a kind stream's message key from the row's own cell; dimensional FKs join the
least-key relation; a dimension's own key per row.
**Demo:** a marked bundle whose customer `presentation_id` was mutated on one row and
nulled on another, under a `presentation_id` election: base, dimensional and a JSONL
stream each export with one `elected-key-duplicate` notice; the unmarked copy refuses
in each. The presentation variant with k02 deleted and `order.customer` dangled streams
`"customer": "1"` / `"-1"` under `record_index` and `"1002"` / `"-1"` under
`presentation_id`.
**Contracts:** Phase 3 contracts above.
**Steps:** `source → migrate (fan-out, 3 files) → author (3 files)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/election.py` |
| Modify | `src/fabulexa_forge/exporters/source/elected_keys.py` |
| Modify | `src/fabulexa_forge/exporters/base/engine.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/engine.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/fk.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `src/fabulexa_forge/playback/stream.py` |
| Create | `tests/exporters/test_elected_key_guard.py` |
| Create | `tests/exporters/streaming/test_unresolved_references.py` |
| Modify | `tests/exporters/streaming/test_engine.py` |
| Modify | `tests/playback/test_stream_head.py` |
| Modify | `tests/playback/test_stream_seek.py` |
| Modify | `tests/exporters/streaming/test_mixer_feed.py` |
| Create | `docs/sprints/defects-visible-3/demos/phase_3_elected_key_notice.py` |

**Tests:**
- `test_elected_key_guard.py`, Claim 11, per mode (base, dimensional, streaming): a
  marked bundle with `null_cells` on one customer `presentation_id` and `mutate_cells`
  on another, under a `presentation_id` election, exports with exactly one
  `elected-key-duplicate` notice per guarded relation whose text matches source's
  format; the unmarked copy (same cells, hand-edited) raises `ElectedKeyDuplicate`
  with today's message. Mutant: the marked branch removed (raises); the notice on
  every bundle (the unmarked case does not raise).
- Own keys on that marked bundle: base's customer table and the dimensional customer
  dimension render each row's own (NULL / mutated) key; a JSONL kind stream's message
  key is the row's own key, `null` for the nulled row. Mutants: the key from the index
  (least) instead of the row; base self key joined.
- Dimensional least key: a conflicting presentation duplicate of k01 (marked) fans no
  `fact_order` row; the FK carries k01's least key. Mutant: the FK joins the DISTINCT
  relation.
- Streaming pre-pass: the notice precedes the first event (the sink holds it after
  `build_stream_identity`, before any event is pulled); a head's `seek` delivers it
  once and a second ask none. Mutants: guard back in the row loop; no memo on the head.
- `tests/exporters/streaming/test_unresolved_references.py`, Claims 5 and 6
  (streaming parts): a deleted k02 streams `"1"` under `record_index` and `"1002"`
  under `presentation_id`; r02 `"CR-02"`; a dangle streams `"-1"` and the minted
  `"__dangling__0"`; a member-field dangle on the waiters membership stream likewise;
  an unrecorded orphan (unmarked, hand-dangled) streams its raw id and no
  `reference-unrenderable` notice exists for streaming; a conflicting duplicate
  streams the least key. Mutants: orphan keys left out of the index (raw id streams);
  index built from the DISTINCT relation with last-wins (two runs over permuted
  insertion order disagree).
- Flip: `test_mixer_feed.py::test_fill_elected_key_duplicate_fails_the_run_mid_tape`
  becomes "fails before any event is released" (every delivery edge None), citing
  the doc's § Notices (streaming's guard moves to a pre-pass before the first event).
- Migrate (fan-out): `test_engine.py`, `test_stream_head.py`, `test_stream_seek.py`
  build a `StreamIdentity` with a list sink before calling the resolved iterators.
- Existing unmarked guard tests (base `test_election_renders.py`, dimensional
  `test_fk_closure.py`, `test_election_fk.py`, `test_selection.py`, streaming
  `test_election_stream.py`) still raise, unedited.

**Working suites:** `uv run pytest tests/exporters/streaming tests/playback
tests/exporters/base tests/exporters/dimensional tests/exporters/source
tests/exporters/test_elected_key_guard.py`.

### Phase 4: Source

**Delivers:** source state cell sites, translated sites through the edge render, the
log's raw-value omission and update detection, `changes` under `record_id`, the
notice in source, the source horizon compile and tier-2 source shapes.
**Demo:** the presentation variant with k02 deleted, `order.customer` dangled and a
waiter member id dangled, exported in source under `record_index`: the orders state
table shows `customer` 1 and -1, the waiters junction -1, the log's `create` of the
dangled order carries `"customer": [null, "-1"]`; under `record_id` the sentinel; a
drip window before the dangle's target renders the same keys.
**Contracts:** Phase 4 behaviour above.
**Steps:** `source → author (3 files)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/source/plan.py` |
| Modify | `src/fabulexa_forge/exporters/source/renders.py` |
| Modify | `src/fabulexa_forge/exporters/source/events.py` |
| Modify | `src/fabulexa_forge/exporters/source/engine.py` |
| Create | `tests/exporters/source/test_unresolved_references.py` |
| Modify | `tests/exporters/source/test_declared_targets.py` |
| Create | `tests/playback/test_shaped_unresolved.py` |
| Create | `docs/sprints/defects-visible-3/demos/phase_4_source_unresolved.py` |

**Tests (`test_unresolved_references.py` unless named):**
- Claim 4: a dangle of `order.customer` renders `-1` in the state table under
  `record_index` (the cell), `__dangling__0` under `record_id`. Mutant: the state
  table back on translation (NULL).
- Claim 5: a deleted k02 renders 1 / 1002 / `k02` per surface in the orders state
  table, a junction member and owner column, the log's `changes`, and in a source
  drip window and a source horizon compile before the end. Mutant: step 3 removed.
- Claim 6: dangle of a records reference and of a waiter member id renders -1 and the
  minted key (BIGINT customer, VARCHAR courier) at cell and translated sites.
- Claim 8, four cases (each one notice per (table, column), correct count): an
  unmarked hand-dangled id in a junction member column; a `null_cells` on
  `member__waiter__kind` over customer and order (both `record_index`, BIGINT); a
  hand-edited `ref_kind__subject` naming `courier` in the decisions state table (also
  in `test_declared_targets.py`'s undeclared-kind tests, which keep NULL and now
  assert the notice); the UBIGINT variant's dangle under a `presentation_id`
  election. No Claim 4–6 export draws it; the log's `changes` never does. Mutants:
  predicate always FALSE (no notice); notice per row (count wrong).
- Claim 9: the log's `create` of the dangled order carries `"customer": [null, "-1"]`
  under `record_index` and `[null, "__dangling__0"]` under `record_id`. Mutant:
  omission on the translated value (entry missing, today).
- Raw-value diff: a `mispoint_reference` from one deleted target to another (both
  unresolved, different ids) logs an `update`. Mutant: diff on translated values.
- `changes` under a `record_id` surface for a deleted target renders `k02` (today
  NULL). Mutant: translation kept under `record_id`.
- Tier 2 (`tests/playback/test_shaped_unresolved.py`): a source shape's `state(T)` and
  `window()` render the orphan keys and deliver `reference-unrenderable` through the
  shaped notice sink for an unrecorded orphan.
- Existing source, incremental, playback and integration suites green.

**Working suites:** `uv run pytest tests/exporters/source tests/incremental tests/playback
tests/integration`.

### Phase 5: Dimensional and the truncated presenter

**Delivers:** `resolved_index` / `resolved_exists`; an FK whose target is not a record
of the destination kind renders the cell or the orphan key, the population closure kept
for resolved targets; the presenter's `ref_index__` order; dimensional and tier-2
dimensional `reference-unrenderable`; a drip's FK equal to the one-shot in every window.
**Demo:** the presentation variant with k02 deleted and `order.customer` dangled:
`fact_order.customer_key` holds 1 and -1 (`record_index`), 1002 and -1
(`presentation_id`), and no `dim_customer` row matches them (the orphan check finds
both); a customer dimension with a `filter` excluding k01 leaves k01's FK NULL; a
three-window drip delivers the same FK values as the one-shot.
**Contracts:** Phase 5 contracts above.
**Steps:** `source → author (5 files)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/derivations/reference_resolution.py` |
| Modify | `src/fabulexa_forge/derivations/truncated_tape.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/fk.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/engine.py` |
| Modify | `tests/derivations/test_reference_resolution.py` |
| Modify | `tests/derivations/test_truncated_records.py` |
| Create | `tests/exporters/dimensional/test_unresolved_references.py` |
| Modify | `tests/incremental/test_corrupted_drip.py` |
| Modify | `tests/playback/test_shaped_unresolved.py` |
| Create | `docs/sprints/defects-visible-3/demos/phase_5_dimensional_unresolved.py` |

**Tests:**
- `test_reference_resolution.py`: `resolved_index` is the anchor's own cell for one
  hop (each copy its own under `per_anchor_row`), the last-hop row's cell for two hops;
  `resolved_exists` TRUE on a live target, FALSE on a dangle and a deleted target,
  FALSE when the any-kind cell names another kind. Mutants: exists from `resolved IS
  NOT NULL`; index from the target row.
- `test_truncated_records.py`: `test_ref_index_re_derived`'s c3 (a record created
  after T) flips to w2's own index (doc § The truncated presenter); c2 (unmarked
  dangling `w404`) stays NULL; a new marked case renders the orphan's recorded index.
  Mutants: step 2 removed; step 3 removed.
- `tests/exporters/dimensional/test_unresolved_references.py`:
  - Claims 4, 5, 6 (dimensional): `fact_order`'s customer FK renders -1 / the old index
    / the old or minted presentation key / the id per surface; a `via: membership` FK
    over a dangled waiter renders -1; a point-in-time `as_of` FK before a target's
    creation renders the target's own key.
  - Claim 10: a customer dimension `filter` excluding k01 leaves k01's FK NULL while a
    dangle beside it renders -1. Mutants: closure applied to unresolved targets (NULL);
    closure dropped for resolved ones (k01's key appears).
  - Claim 21 S3: `duplicate_rows` then `dangle_reference` on one copy of an order:
    one copy's FK -1, the other 0 (each its own cell). Mutant: `resolved_index` read
    per record_id (both -1 or both 0).
  - Claim 8 (dimensional): an unrecorded orphan in a `via: membership` FK under
    `record_index` draws one notice with its count; the UBIGINT variant's dangle under
    `presentation_id` draws one; none of the Claim 4–6 exports does.
- `test_corrupted_drip.py`, Claim 25: a three-window drip of the corrupted variant
  delivers, in every window, the FK values the one-shot export carries (orphan keys and
  a `created_after_reference` target's own key); the drained drip equals the one-shot.
  Mutant: the presenter's step 3 removed (windows before the end carry NULL).
- `test_shaped_unresolved.py`: a dimensional shape's `state(T)` and `window()` carry
  the orphan keys and deliver the notice.
- Existing dimensional, derivations, incremental and playback suites green.

**Working suites:** `uv run pytest tests/exporters/dimensional tests/derivations
tests/incremental tests/playback tests/exporters/test_base_relations.py`.

### Sprint end

`/review-sprint` (its reviewer prompt carries the same read-and-cite requirements as
the phase reviews); the last phase's `make check` stands as the sprint-end check when
only `docs/sprints/` changes after it (control's ruling), otherwise
`gate make check` on the final tree; the published-world identity compare
(`REPO=~/projects/worktrees/defects-visible-3
~/.claude/handoffs/s5-design/clean-identity/run_all.sh compare`, 22 runs each under
`gate --exclusive`, run when no review coverage run holds the gate, THP recorded);
demos twice; evidence.md § Sprint end; each scheduled vault finding resolved with its
commit.

## Sprint decisions

1. **Five phases at true dependencies: orphan-key plumbing → edge render in base →
   guard and identity (with streaming) → source → dimensional.** The edge render lands
   with base, the simplest consumer whose three horizons exercise every step, so no
   phase ships an unexercised library. The guard and the one-row-per-`record_id` rule
   land together (cut decision 3) and with streaming, because streaming's guard has no
   notice sink where it runs today: the guard's signature change and streaming's
   pre-pass cannot land in different phases. Lost: four phases with source and base
   together (nine source files and two modes' test flips in one review); a phase per
   mode carrying its own guard flip (the shared guard signature would be half-migrated
   between phases); the plumbing inside Phase 2 (thirteen source files). Cost: five
   `make check` runs (control's ruling for shared surfaces), about 145 minutes. Would
   change the call: control allowing an area-suite gate for Phase 1.
2. **Amends the doc's Decision 22 (vault O7.1): a chained run's mint avoids every
   orphan earlier runs recorded for the kind, ids and presentation keys alike.**
   Decision 22 dropped a chained-run mint rule as unreachable, reasoning that a source
   carrying a dangle fails C17. The sprint-2 review found the reachable case: an
   earlier run deletes an unreferenced, history-less record whose id is literally
   `__dangling__0` (a conformant source may hold any opaque id); a chained dangle then
   re-mints it with a different key, and the reader refuses the output. The absence
   domain therefore covers `Sidecar.orphan_keys` of the kind exactly as it covers this
   run's deletes. Lost: ids only (the vault's wording): an earlier orphan holding the
   presentation key the mint would take leaves two orphans with one presentation key,
   so a grader cannot tell which one a dangling presentation FK names (the doc's
   promise rule 3). Lost: leaving it (a refusal on a legal input). Would change the
   call: a contract reserving the `__dangling__` prefix.
3. **One presentation-type accessor in the reader (O2.1), one VARCHAR predicate in
   `_sql.py` (O2.2).** `presentation_id_type` takes a TableSpec, not a kind, because
   the corrupters read their working spec, which `schema_drift` evolves; the reader's
   registry and the corrupters then share the one lookup. Lost: a `Sidecar` method by
   kind (the corrupters would read the source's type after a retype).
4. **One cast rule for presentation keys (O2.3): `cast_to_declared_type`, gated by a
   type-name grammar, raising SidecarStructureError.** Every cast to a
   `presentation_id` type (least keys, the mint's TRY_CAST, the orphan-key relation)
   goes through it. Lost: `is_recognized_sql_type` (the allow-list for author-supplied
   config types; it refuses UUID and DATE, which a producer may declare and sprint
   decision 4 of sprint 2 records as text keys). Lost: no gate (a hand-edited sidecar
   type would splice into SQL). Teaches: a deleted record's UUID key renders as a UUID
   in a UUID column, the same value the student sees on the dimension. Would change
   the call: the reader validating every column type at open, which would make the
   gate redundant.
5. **The orphan-key relation lives in the reader (`reader/relations.py`).** It is a
   faithful read of forge's own sidecar member, needed by a derivation (the presenter)
   and by the exporters; the reader is the one layer both import. A VALUES relation
   binds the same under a truncation shadow. Lost: a derivations resident (the reader
   owns the bundle's faithful reads); a per-mode literal (three renderings of one
   rule).
6. **A typed presentation variant, `write_spanning_presentation_typed`, decides the
   fourth unrenderable case (UBIGINT) and the cast rule's text branch (UUID).** Both
   pass C1–C20 and `corrupt` (planning probe: UBIGINT dangle records no presentation
   key; a deleted UUID key is recorded as text). The spanning fixture and
   `write_spanning_presentation` stay unchanged. Lost: a parameter on the existing
   variant (its BIGINT/VARCHAR pair is what sprint 2's tests and Claims 5–6 read).
7. **`build_edge_render` takes `column_type` as input** (the doc lists it as an
   output). Base pins `<p>_key` to BIGINT whatever the rendered-type rule would say
   (an empty `references_kinds` keeps `CAST(NULL AS BIGINT)` today), so the type is
   each mode's plan-time fact. Lost: computing it inside (it would turn base's
   empty-target key VARCHAR on clean emits).
8. **Step 2 reads the physical records table; the identity relations a translated
   site joins are the least-key wrapping of the DISTINCT relations, which the guard
   keeps counting.** Under a truncation shadow (drip windows, tier 2, the source
   horizon compile) "the tape's end" in an unqualified read is the shadow's end;
   schema-qualified `main."records__<K>"` is the emit's own tape's end, the
   presenter's existing precedent. The guard must still see a record with two keys,
   so the derivation builders stay DISTINCT and `least_key_relation_sql` wraps them
   at the join. Lost: making the record-index and presentation-key builders group by
   `record_id` (the guard would lose the case it exists for).
9. **Base and the end-of-tape state-at.** Base reads each row's own `ref_index__`
   and `record_index` cells through two new keyword-only projections of
   `build_state_at_end_sql`. Lost: joining the records table back on `record_id`
   (fans a duplicated record out, Mechanism 4); projecting the cells always (changes
   the column set of every end-of-tape consumer). Source reads its records rows
   directly and needs no derivation change.
10. **`check_elected_key_unique` gains `kind`; the notice text moves to `election.py`.**
    The doc requires base, dimensional and streaming to emit source's text, which names
    the kind; one function now builds it for all four modes.
11. **Streaming renders the order in its identity index, built by a pre-pass, with no
    `EdgeRender`.** Streaming reads the whole tape and elected surfaces are
    creation-constant, so steps 1 and 2 collapse into the end-of-tape least key; step
    3 adds the recorded orphan keys; the raw-id fallback is step 4 (every streamed
    field is text). The index and the guard run once, before the first event, over
    every (kind, surface) the resolved streams render, statically. Lost: a lazy guard
    per kind (a notice after events were delivered; every other mode guards before
    writing); a guard at open (the head's open is sidecar-only by contract). Cost: on
    an unmarked bundle the refusal comes before the first event (the mixer releases
    nothing), and it covers a target kind that no row of the stream names. Would
    change the call: a consumer that depends on a partial delivery before a refusal.
12. **A kind stream's message key is the event row's own identity cell.** The doc: "a
    stream's message key is the row's own key (a NULL key is legal on every sink)".
    Membership streams key by the owner, through the index.
13. **The log's `changes` entries are text, so step 4 applies there.** Entries are
    codec strings in a JSON document (`"customer": [null, "-1"]`), like streaming's
    fields, so an unrecorded orphan renders its raw id and `changes` never draws
    `reference-unrenderable`. Typed columns (state, junction, a membership source's
    `item_id`) do draw it. Teaches: the raw id where no key exists, and the same text
    a stream carries. Lost: NULL plus a notice per log (the log would hide an id its
    JSON can hold).
14. **A records source's `item_id` is unchanged.** It is the event row's own record,
    which always exists; a duplicated record's copies rendering its least key there is
    sprint 1's surface and not a reference. Would change the call: a grader needing
    each copy's own presentation key on the log.
15. **Dimensional: `resolved_exists` routes between today's path and the edge render.**
    A resolved target keeps the population closure and dim-key agreement; an
    unresolved one renders the cell (records-row hop) or the translated order. Lost:
    the edge render for every FK (it would bypass the closure, which the doc keeps).
16. **`reference-unrenderable` is per compile.** Like `elected-key-duplicate`, each
    compile (a one-shot export, each drip window, each tier-2 ask) counts its own rows.
17. **Phase reviews must open the tests (TRIAL lesson).** Written into each phase's
    review requirements above, so the runner's reviewer prompt carries it.

Escalations: none. Disagreements with the doc: decision 7 (`column_type` an input,
contract wording) and decision 2 (Decision 22 amended, scheduled by control).

## What Doesn't Change

- `tests/integration/test_clean_identity.py` and its goldens; the spanning fixture,
  `write_spanning_rejoin` and `write_spanning_presentation`.
- Conformant output in every mode: on a conformant emit every cell equals its
  translation (C17), every identity relation is a bijection, nothing is orphaned.
- The source mode's elected-key notice (`check_source_elected_keys`) and every
  unmarked-bundle refusal (`ElectedKeyDuplicate` text unchanged).
- Tracked references at the tape's end keep today's `history` read (sprint 5).
- The derivation builders `build_record_index_*` / `build_presentation_key_*` and
  `dim_identity_relation_at_end_sql` (DISTINCT; the guard counts them).
- Tier-1 playback (raw ids; no translation).
- The corrupters' selection and declared impact; `defects.json` version 3.
- `build_identity_translation_sql` keeps serving a records source's `item_id`.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/_sql.py` | `is_varchar_type`; existing VARCHAR tests call it |
| `src/fabulexa_forge/reader/records_columns.py` | `presentation_id_type`, `is_declared_type_name`, `cast_to_declared_type` |
| `src/fabulexa_forge/reader/sidecar.py` | `_presentation_types` calls `presentation_id_type` |
| `src/fabulexa_forge/reader/relations.py` | `build_orphan_key_relation_sql` |
| `src/fabulexa_forge/corrupters/_shapes.py` | `presentation_type` removed |
| `src/fabulexa_forge/corrupters/operations/dangle_reference.py` | chained absence domain; shared predicate and cast |
| `src/fabulexa_forge/corrupters/operations/delete_rows.py` | shared cast rule |
| `src/fabulexa_forge/exporters/edge_render.py` | new: `EdgeRender`, `build_edge_render`, `UnrenderableSite`, `report_unrenderable_references` |
| `src/fabulexa_forge/exporters/election.py` | `least_key_relation_sql`; guard notice; shared notice text |
| `src/fabulexa_forge/notices.py` | `REFERENCE_UNRENDERABLE` |
| `src/fabulexa_forge/derivations/state_at.py` | end-of-tape `record_identity`, `index_cells` |
| `src/fabulexa_forge/derivations/reference_resolution.py` | `resolved_index`, `resolved_exists` |
| `src/fabulexa_forge/derivations/truncated_tape.py` | presenter `ref_index__` order |
| `src/fabulexa_forge/exporters/base/{renders,plan,engine}.py` | edge render; own self keys; guard notice |
| `src/fabulexa_forge/exporters/source/{plan,renders,events,engine}.py` | cell and translated sites; raw-value log; notice |
| `src/fabulexa_forge/exporters/source/elected_keys.py` | notice builder imported from `election.py` |
| `src/fabulexa_forge/exporters/dimensional/{fk,engine}.py` | least-key FK join; unresolved FK render; guard notice; notice |
| `src/fabulexa_forge/exporters/streaming/engine.py` | `StreamIdentity`, `build_stream_identity`; own message key |
| `src/fabulexa_forge/playback/stream.py` | head builds and memoizes the identity |
| `tests/_support/spanning.py` | `write_spanning_presentation_typed` |
| `tests/_support/corrupt_runs.py` | new: shared corrupt-run helpers |
| tests (per phase tables) | new and changed tests as listed |
| `docs/sprints/defects-visible-3/demos/phase_{1..5}_*.py` | demos |

## Visible to authors and consumers

- **Dangling references render a real key in every mode** (students, graders, loom,
  workshop). Under `record_index` a reference to a deleted target renders its old
  index and a dangle `-1`; under `presentation_id` the old presentation key or the
  minted one; under `record_id` the id. Source state, junctions, the log's `changes`,
  base `<p>_key` / `prop__<p>` at every horizon, dimensional FKs, streams. Today these
  are NULL (streaming: the raw id). Teaches: the orphan check: a fact FK or a
  referencing column whose key matches no row is the defect, and the key equals
  `defects.json`'s `orphan_key`.
- **Dimensional FKs** (`resolved` / `resolved_exists` are internal; what a student
  sees is the FK column): a target that is not a record of the destination kind
  renders its key; a target that exists but a dimension `filter` excludes stays NULL.
  Teaches: a dangling FK is a data defect; a NULL FK behind a filter is the author's
  modelling choice.
- **A reference to a record created after the horizon** (a forward reference, e.g.
  `mispoint_reference` `created_after_reference`) renders that record's own key at
  base `slice_at`, in drip windows and in tier-2 state, where it was NULL. Teaches: the
  key exists but joins no row yet: a point-in-time dangling reference.
- **`reference-unrenderable` notice (new code)**: `table '<t>' column '<c>': <n>
  reference(s) name no <kind> record and no corrupt run recorded a <surface> key ...
  Elect record_id for <kind> to render them verbatim`. Only where no key is knowable:
  hand-edited or pre-design marked bundles, a member kind nulled over several targets,
  a dangle under a `presentation_id` type with no mint (unsigned, UUID, DATE). Never on
  a corrupt-made bundle otherwise, never on a clean one, never from streaming or the
  log's `changes`. Teaches: NULL here is a policy outcome, not the data; the remedy
  renders the id.
- **`elected-key-duplicate` is a notice in base, dimensional and streaming on a
  marked bundle**, with source's text; those modes now export a bundle whose
  presentation key was nulled, mutated or duplicated. Each table's own identity column
  shows the row's own key (NULL, or two rows sharing one), and a stream's message key
  is the row's own (`null` when nulled). Teaches: a broken key is visible in the data
  as a NULL or a repeated key, not as a refusal. Unmarked bundles still refuse.
- **Streaming and the mixer refuse an unmarked bundle with a broken elected key
  before the first event** (today mid-tape, after earlier events were delivered).
- **Base self key**: a duplicated record whose copies carry different `record_index`
  values exports one row per copy with its own key (today the join fanned out).
- **Source event log**: a dangled untracked reference's entry appears at `create`
  (`"customer": [null, "-1"]`; today the entry was dropped); a change between two
  unresolved ids logs an `update`; under `record_id` a `changes` entry naming a deleted
  target shows the id (today NULL).
- **Chained corrupt runs**: a dangle's sentinel suffix also moves past every id and
  presentation key an earlier run recorded as an orphan (today it could re-mint one
  and the output refused).
- No config key, `init` proposal or clean output changes.
