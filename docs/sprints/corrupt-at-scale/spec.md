# Sprint: corrupt-at-scale

Doc 6 sprint 1 of 5 (cut: `docs/sprints/corrupters-over-declared-types-cut.md`).
Design: `docs/architecture/pending/corrupters-over-declared-types.md`, cited as "the
doc". The doc is the WHY; read the decision named in each phase (Decisions 2 and 3, § Corrupt at
scale) before implementing it. Do not re-decide it.

## Purpose

`corrupt` resolves impact with a fixed number of set-based statements per operation and
runs every DuckDB statement under the reader's thread cap, memory limit and spill
directory, so an author iterating on a corrupt config gets a 1 % defect run on
security-logs in under 120 s and 4 GiB, with output byte-identical to today's.

## Scope

**Capabilities touched:**
- reader: `connect_configured`, one function that opens any DuckDB database under the
  emit connection's three settings, each connection spilling into its own
  subdirectory (Decision 2)
- corrupter engine: one working connection per run, owned by `CorruptState`; every
  corrupter DuckDB statement and the base-emit writer's output database run through it
  or through `connect_configured` (Decision 2)
- corrupter operations: pooled units addressed by position; no Python object per pooled
  unit or per population row (Decision 2's table)
- corrupter impact: today's C6 anchor, C6 round-trip, series-presence, C13 genesis and
  C11 converse predicates replaced by set-based mirrors, one statement set per
  operation, never per defect (Decision 3). The rule tables and every impact they
  choose are unchanged.

**Not included:** the impact vocabulary, drafts, acts, the resolver and every new check
(sprint 2); any change to what an operation selects, draws, rewrites or declares; the
C16 predicate (a sidecar lookup that issues no statement; cut decision 6); the
`_helpers` files (sprint 2); the real-emit check (control, after sprint 5).

## Breaking Changes

Internal only; no config, CLI argument, output byte or manifest field changes.

- `CorruptState` opens its working connection on construction (`connection`,
  `init=False`) and gains `close()`; `corrupt_emit` closes it.
- `TablePopulation.physical_indices` becomes an Arrow `Int64Array`;
  `resolve_population_with_indices` takes the connection; the
  `enumerate_cell_units` / `enumerate_row_units` / `enumerate_series_units` lists are
  replaced by positional pools (`PooledCells`, `PooledRows`, `PooledSeries`).
- `selection.working_connection` (a fresh instance per call) is replaced by
  registration on the run's connection.
- Deleted from `operations/_impact.py`: `resolve_c6_anchor`, `series_round_trip_fails`,
  `history_series_exists`, `series_missing_genesis_row`, `_history_has_genesis_row`,
  `records_missing_genesis_for_property`, `history_pair_row_count`,
  `c11_converse_broken`, `series_timeline`. Their tests move to `test_mirrors.py`.
- Operator-visible: `corrupt` now honours `FABULEXA_FORGE_DUCKDB_THREADS`,
  `FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT` and `FABULEXA_FORGE_DUCKDB_TEMP_DIR` and refuses
  their bad values as `export` does; an out-of-memory failure carries the reader's
  sentence naming the limit.

## Success Criteria

- [ ] Every golden captured in phase 1 is byte-identical after every later phase
      (`git diff <phase-1 commit> -- tests/corrupters/golden` empty at sprint end).
- [ ] The ratio test, ledgered as failing in phase 1, passes from phase 4 on and leaves
      the ledger (claim 2).
- [ ] Every DuckDB instance a corrupt run opens reports the reader's settings (claim 3);
      no `duckdb.connect` under `src/fabulexa_forge/corrupters`.
- [ ] No operation's Python allocation grows with its population at `count: 1`
      (claim 4).
- [ ] Each mirror issues the same statements for 1 and 1,000 keys (claim 5, mirrors).
- [ ] 14 ledger entries removed (corrupters 11, cli 2, integration 1).
- [ ] On security-logs, each of the three measurement configs finishes in under 120 s
      and peaks under 4 GiB (THP recorded), and the count-50 output equals the triage's
      kept output.

## Contracts

### Reader (`src/fabulexa_forge/reader/emit.py`)

```python
def connect_configured(database: str) -> "duckdb.DuckDBPyConnection":
    """Open a DuckDB database under the reader's three resource settings.

    The thread cap, memory limit and spill directory `open_emit` applies to the emit
    connection, read from the same environment variables, with the same defaults and the
    same refusals (one shared builder; `_open_duckdb_readonly` uses it too). The
    connection spills into its own subdirectory of the process spill directory
    (`conn-<n>`, a per-process counter), created on open and registered for removal at
    process exit, so two configured connections never share spill files and none is
    left behind under FABULEXA_FORGE_DUCKDB_TEMP_DIR. No setting changes what a
    statement returns.

    Args:
        database: ":memory:" for an in-memory instance, or the path of a database file
            to create or open read-write.

    Returns:
        An open connection with `threads`, `memory_limit` and `temp_directory` set.

    Raises:
        RuntimeEnvironmentError: An environment variable carries a value `open_emit`
            would refuse, or the subdirectory cannot be created.
        ExportRuntimeError: The database file cannot be created or opened.
    """
```

### Working set (`src/fabulexa_forge/corrupters/state.py`)

```python
@dataclass
class CorruptState:
    tables: dict[str, "WorkingTable"]
    deleted_record_ids: dict[str, set[str]] = field(default_factory=dict)
    connection: "duckdb.DuckDBPyConnection" = field(init=False, repr=False, compare=False)
    """The run's one working connection, opened in __post_init__ by
    connect_configured(":memory:"). Every DuckDB statement of the run (selection,
    where and placement, canonical order, mutation and drift casts, every mirror, the
    writer's canonical sort) executes here. Arrow tables are registered under
    run-unique relation names (`register_relation`) and unregistered after use."""

    def register_relation(self, table: "pyarrow.Table") -> "ContextManager[str]":
        """Register `table` on the working connection under a fresh, run-unique name
        (`w<n>`), yield the name, unregister on exit."""

    def close(self) -> None:
        """Close the working connection. Idempotent."""
```

Opening the connection inside the state keeps the 60-odd test constructions
(`CorruptState(tables=...)`) unchanged (S1 decision 1).

### Positional pools (`src/fabulexa_forge/corrupters/operations/_impact.py`)

```python
@dataclass(frozen=True)
class TablePopulation:
    table_name: str
    working_table: "WorkingTable"
    content: "pyarrow.Table"
    physical_indices: "pyarrow.Int64Array"
    """content's rows' physical indices into working_table.data; never a Python list."""


def resolve_population_with_indices(
    state: "CorruptState",
    working_table: "WorkingTable",
    fork_path: str,
    where: "Mapping[str, str] | None",
) -> tuple["pyarrow.Table", "pyarrow.Int64Array"]:
    """As today (same predicate, same canonical order, same columns), on the state's
    working connection, returning the physical indices as an Arrow array."""


@dataclass(frozen=True)
class PooledCells:
    """Cell units in canonical table -> row -> column order, addressed by arithmetic
    over per-table population sizes and resolved-column counts."""

    populations: tuple[TablePopulation, ...]
    columns: tuple[tuple[str, ...], ...]

    def __len__(self) -> int:
        """The pooled unit count, N."""

    def locate(self, unit: int) -> tuple[int, int, str]:
        """(table_index, row_pos, column) of unit `unit`; equal to the triple today's
        enumerate_cell_units list held at that index."""


@dataclass(frozen=True)
class PooledRows:
    """Row units in canonical table -> row order over the included tables."""

    populations: tuple[TablePopulation, ...]
    included: tuple[bool, ...]

    def __len__(self) -> int: ...

    def locate(self, unit: int) -> tuple[int, int]:
        """(table_index, row_pos); equal to today's enumerate_row_units entry."""


@dataclass(frozen=True)
class PooledSeries:
    """freeze_series' series units, distinct (kind, record_id, property) in today's
    canonical order, held as one Arrow table."""

    series: "pyarrow.Table"

    def __len__(self) -> int: ...

    def locate(self, unit: int) -> tuple[str, str, str]: ...


def current_value(
    content: "pyarrow.Table",
    written: "Mapping[tuple[int, str], object]",
    row_pos: int,
    column: str,
) -> object:
    """A column's value as of this point in one operation's apply pass: the value this
    pass already wrote at (row_pos, column) if any, else the population cell. Replaces
    the whole-column Python lists (`py_columns`); `written` holds only cells this pass
    wrote (O(selected))."""
```

`draw_sample` and `draw_weighted_sample` keep their signatures, RNG consumption and
results. `draw_weighted_sample` keeps the top k keys in a bounded heap instead of a list
of every unit's key: one `rng.random()` per unit in index order as today, the same
selected set (largest keys, ties by lower index), O(k) tuples. The `weights` list itself,
one float per unit, is Decision 2's allowed exception.

### Mirrors (`src/fabulexa_forge/corrupters/mirrors.py`, new)

Set-based mirrors of the predicates `operations/_impact.py` evaluates per defect today.
Each takes the keys of every subject one operation touched, as an Arrow table, and
answers for all of them with a fixed number of statements on `conn` (the state's
working connection), whatever the key count. Each returns exactly what the per-defect
function it replaces returned for each key; the rule tables consume the answers
unchanged. Sprint 2's C6, C11 and C13 oracles are built on these predicates.

```python
def series_anchors(
    conn: "duckdb.DuckDBPyConnection",
    history: "pyarrow.Table",
    fork_path: str,
    slice_at: int,
    series: "pyarrow.Table",
) -> "pyarrow.Table":
    """C6's anchor of each series: the row with the greatest sim_time <= slice_at, ties
    by value DESC (today's resolve_c6_anchor).

    Args:
        conn: The working connection.
        history: The `history` content to read (operation-start or current).
        fork_path: The sole branch.
        slice_at: The branch's slice instant.
        series: Columns kind, record_id, property; one row per series.

    Returns:
        Columns kind, record_id, property, sim_time, value; one row per input series
        that has a row at or before slice_at; a series with none is absent.
    """


def round_trip_failures(
    conn: "duckdb.DuckDBPyConnection",
    state: "CorruptState",
    fork_path: str,
    slice_at: int,
    series: "pyarrow.Table",
) -> "pyarrow.Table":
    """The input series C6 fails on the current working state (today's
    series_round_trip_fails, row by row): kind, record_id, property."""


def series_present(
    conn: "duckdb.DuckDBPyConnection",
    history: "pyarrow.Table | None",
    fork_path: str,
    series: "pyarrow.Table",
) -> "pyarrow.Table":
    """The input series with at least one `history` row (today's
    history_series_exists); empty when history is None."""


def genesis_missing(
    conn: "duckdb.DuckDBPyConnection",
    state: "CorruptState",
    fork_path: str,
    series: "pyarrow.Table",
) -> "pyarrow.Table":
    """The input series whose record lacks its genesis row (today's
    series_missing_genesis_row): kind, record_id, property."""


def properties_missing_genesis(
    conn: "duckdb.DuckDBPyConnection",
    state: "CorruptState",
    fork_path: str,
    pairs: "pyarrow.Table",
) -> "pyarrow.Table":
    """The input (kind, property) pairs with any record lacking its genesis row
    (today's records_missing_genesis_for_property, pair by pair)."""


def c11_converse_broken(
    conn: "duckdb.DuckDBPyConnection",
    state: "CorruptState",
    history: "pyarrow.Table",
    pairs: "pyarrow.Table",
) -> "pyarrow.Table":
    """The input (kind, property) pairs whose C11 converse the removal broke (today's
    c11_converse_broken, pair by pair)."""


def series_timelines(
    conn: "duckdb.DuckDBPyConnection",
    history: "WorkingTable",
    fork_path: str,
    series: "pyarrow.Table",
) -> tuple["pyarrow.Table", "pyarrow.Int64Array", "pyarrow.Int64Array"]:
    """Every input series' timeline in one statement: content ordered by series (input
    order), then sim_time, then canonical content order (today's series_timeline per
    series), each row's physical index into history.data, and each series' start
    offset into the content (len(series) + 1 offsets)."""
```

## Phases

Every phase: pre-commit on the touched files; the gate named in the phase; a review
that lists each file of the diff it read and cites, for each claim of the phase, the
deciding test by file and line (an approval without that list is re-run). Report gate
minutes in the phase note. Every agent prompt carries the RULES traps: never a bare
base-format version literal in a test or source file (compare against
`SUPPORTED_BASE_FORMAT_VERSION`); read pytest's summary line, not a trailing echo; a
DuckDB cursor does not inherit its connection's time zone; area suites run shuffled,
never `-p no:randomly`; `rm` only on a literal path or `"${VAR:?}"` set in the same
command; single tests and scripts that could loop run under `timeout 300`; full
`make check` only through `~/.claude/handoffs/control2/gate make check`; every real-emit
run and peak measurement only through `~/.claude/handoffs/control2/gate --exclusive`;
kill by PID, never `pkill -f`.

Every phase after phase 1 must leave every golden byte-identical. A golden that changes
is a defect in the phase, never a regenerated expectation.

Area-suite minutes (triage, serial, before this sprint's additions): `tests/corrupters`
1.4, `tests/recipes/test_corrupt_recipes.py` 0.3, `tests/test_cli_corrupt.py` and
`tests/integration/test_corrupt_source.py` under 0.1, `tests/reader` 2.0, full
`make check` about 11. The floor below is called **the corrupter suites**:
`uv run pytest tests/corrupters tests/recipes/test_corrupt_recipes.py tests/test_cli_corrupt.py tests/integration/test_corrupt_source.py -q`
(about 2 min before phase 1, about 3 after).

### Phase 1: Goldens, the ratio test and the rebuilt engine-path tests

**Delivers:** Rebuild before change. Today's corrupter output captured as goldens; the
ratio test landed and ledgered as failing; the 14 ledgered tests of the path this sprint
rewrites re-pointed and off the ledger. No `src/` change.

**Demo:** Runs every golden case on today's code and prints, per case, its fixture, its
operations, and the sha256 of its captured output beside the golden's: all equal. Then
times the ratio test's two arms and prints the ratio (about 65 today).

**Contracts:** none (test-side).

**Steps:** `author (goldens) → author (ratio test) → migrate (fan-out, 3 files) → author (ledger)`

- *Golden cases* (`tests/corrupters/_golden_cases.py`), on four synthetic fixtures:
  `history_series` (`tests/reader/_fixtures_build.build_history_series`), the bed world
  (`tests/recipes/_recipe_fixture.build_recipe_emit`), the conformance spanning fixture
  (`tests/reader/_fixtures_build.build_spanning`) and the dimensional spanning fixture
  (`tests/_support/spanning.write_spanning`). Cover, for each of the twelve operations,
  every mode and placement its operation tests exercise wherever a fixture has a target:
  `null_cells` and `mutate_cells` under `rate`, `count`, `entity_scoped`, `correlated`
  and `clustered_temporal`, and every `MutationSpec` kind; `duplicate_rows`' exact,
  jitter and mutation modes; `delete_rows`; `insert_rows`; `schema_drift` rename,
  retype and drop; `dangle_reference` and `mispoint_reference` (each constraint); `drop_events`;
  `freeze_series`' cuts; `shift_sim_time` offset, swap and collide; `distort_intervals`
  in each mode. Add three composed configs: the canonical-order case, a healing case,
  and a cross-operation case, as the engine and agreement tests compose them. The
  probe's prototype used 123 (fixture, config) pairs; expect about that many.
  - **Run level** for every case whose tables today's locator accepts (types and
    `history`): `corrupt_emit` on the fixture, then `run.duckdb`'s content per table in
    sidecar order, read through `open_emit`, rows in canonical order (every column
    ascending, NULLS FIRST), as JSON lines with stable value encoding; `base.json`;
    `defects.json`.
  - **Apply level** for every case whose target is a membership table or an engine kind
    (the locator refuses them until sprint 2; cut decision 5): the working state built
    as `corrupt_emit` builds it, the operation's `apply` with the engine's rule label and
    RNG sub-stream, then the canonical content of each table it replaced and its
    `OperationOutcome` (kind, tables, units, every `DefectRecord` as its model JSON).
  - Goldens live under `tests/corrupters/golden/<case>/`, compared with
    `tests/_support/golden.assert_matches_golden_dir` (regenerated only by
    `FORGE_REGENERATE_GOLDENS=1`, in this phase only).
- *Ratio test* (`tests/corrupters/test_scale.py`, claim 2): a synthetic emit with one
  tracked kind and a 50,000-row `history`, built with `write_emit`; `drop_events` on
  `history` at `count: 10` and at `count: 1000`, each arm in a subprocess running
  `corrupt_emit`. The 1,000 arm runs under a timeout of four times the 10 arm's wall
  time; it passes when it finishes within it. Today it times out, so the test fails in
  about 15 s, not after today's minutes (S1 decision 4). Its id enters
  `tests/port_ledger.yaml` under `corrupters`.
- *Migration* (triage causes 2 and 3): in `tests/corrupters/test_engine.py`, the 7
  ledgered tests that pass once their emit is `history_series` (the cause-2 group:
  `test_break_locality_untouched_table_unchanged`,
  `test_deleted_record_ids_never_reaches_output`,
  `test_emptying_one_table_is_a_noop_for_a_later_operation`,
  `test_refuses_out_dir_holding_only_base_json`, `test_rule_labels_explicit_and_fallback`,
  `test_total_erasure_guard_raises_and_writes_nothing`,
  `test_units_selected_and_affected`) and the 4 `test_refuses_non_conformant_source`
  variants renamed to today's spanning variants that fail the same check family
  (`c4_history_column_type`, a `c5_` variant, `c7_fixed_pair_partial`, and a
  schema-mismatch variant such as `c2_phantom_column`); in `tests/test_cli_corrupt.py`
  `test_cmd_corrupt_success` and `test_main_corrupt_dispatches`; in
  `tests/integration/test_corrupt_source.py` the one test. The probe found each passes
  on today's code once re-pointed. Do not edit the 11 engine tests that stop at the
  locator rule or pool `records__engine__queue` (sprint 2). Intent is preserved; a test
  that does not pass on today's code after re-pointing is reported, not bent.
- *Ledger*: remove the 14 entries and confirm each passes without `--runxfail`.

**Files:**
| Action | File |
|--------|------|
| Create | `tests/corrupters/_golden_cases.py` |
| Create | `tests/corrupters/golden/` (captured outputs) |
| Create | `tests/corrupters/test_golden_output.py` |
| Create | `tests/corrupters/test_scale.py` |
| Modify | `tests/corrupters/test_engine.py` |
| Modify | `tests/test_cli_corrupt.py` |
| Modify | `tests/integration/test_corrupt_source.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/corrupt-at-scale/demos/phase_1_goldens.py` |

**Tests:**
- Each golden case's output equals its golden directory byte for byte (claim 1's
  baseline).
- Each golden case run twice in one test process gives identical output (determinism,
  so a later flake is not read as a change).
- The ratio test fails today, under its ledger entry.
- The 14 re-pointed tests pass; every other test in their files still passes or stays
  ledgered.

**Gate:** the corrupter suites (about 3 min) and pre-commit.

### Phase 2: The configured connection and the working connection

**Delivers:** Decision 2's connection half. `connect_configured`; `CorruptState` owns
the run's working connection; every DuckDB statement of a corrupt run runs on it, and
the writer opens its output database through `connect_configured`. Today's per-call
instances (`selection.working_connection`, `_mutations.cast_sentinel`,
`schema_drift`'s cast, the writer's in-memory sort and its output connect) are gone.

**Demo:** Corrupts `history_series` with `FABULEXA_FORGE_DUCKDB_THREADS=2` and
`FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT=1GiB`, recording every DuckDB connection the run
opens, and prints each one's `threads`, `memory_limit` and `temp_directory`: two
connections (working, output), both 2 threads and 1 GiB, each in its own `conn-<n>`
subdirectory.

**Contracts:** `connect_configured`; `CorruptState.connection`, `register_relation`,
`close`.

**Steps:** `source → source (thread the state, 11 operation files) → author`

- *source 1*: the shared settings builder in `reader/emit.py`, used by
  `_open_duckdb_readonly` and `connect_configured`; `CorruptState` opens, registers and
  closes; `corrupt_emit` closes the state in a `finally`; every corrupter call site
  takes the state's connection (selection's population and placement queries, the
  mutation and drift casts, the writer's canonical sort); `write_base_emit` opens
  `run.duckdb` with `connect_configured(path)`. Relation names are run-unique and
  unregistered after use, so no statement reads another's table. Also write the
  for-fold note `~/.claude/handoffs/corrupters/for-fold/corrupt-at-scale.md` (the
  operator-visible change under Breaking Changes).
- *source 2*: each operation passes its state to `derive_row_weights`,
  `series_timeline` and `sentinel_cast_cache`; no other edit.
- *author*: `tests/reader/test_connect_configured.py` (settings equal the emit
  connection's; each call a fresh subdirectory; a refused environment value raises
  `RuntimeEnvironmentError` as `open_emit` does; a database file is created
  read-write); `tests/corrupters/test_working_connection.py` (claim 3: wrapping
  `duckdb.connect` to record every connection a `corrupt_emit` run opens, each reports
  the reader's `threads` and `memory_limit` and a `temp_directory` under the process
  spill directory, and under `FABULEXA_FORGE_DUCKDB_THREADS=2` the working and output
  connections report 2; a search test that no `duckdb.connect(` remains under
  `src/fabulexa_forge/corrupters`; two relations registered in one run never collide).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/reader/emit.py` |
| Modify | `src/fabulexa_forge/reader/__init__.py` |
| Modify | `src/fabulexa_forge/corrupters/state.py` |
| Modify | `src/fabulexa_forge/corrupters/engine.py` |
| Modify | `src/fabulexa_forge/corrupters/selection.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/_mutations.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/schema_drift.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/_impact.py` |
| Modify | `src/fabulexa_forge/corrupters/base_writer.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/null_cells.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/mutate_cells.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/dangle_reference.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/mispoint_reference.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/duplicate_rows.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/delete_rows.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/insert_rows.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/drop_events.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/freeze_series.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/shift_sim_time.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/distort_intervals.py` |
| Create | `tests/reader/test_connect_configured.py` |
| Create | `tests/corrupters/test_working_connection.py` |
| Create | `docs/sprints/corrupt-at-scale/demos/phase_2_working_connection.py` |

The eleven operation files change only to pass the state into `derive_row_weights`,
`series_timeline` and `sentinel_cast_cache`, which now run on its connection; the
operations' logic is phase 3's and 4's. Tests that call those helpers directly pass a
state.

**Tests:**
- Claim 3, as above.
- `connect_configured` refusals and subdirectories, as above.
- Every golden unchanged.

**Gate:** `~/.claude/handoffs/control2/gate make check` (the reader is a shared surface;
about 11 min), and pre-commit.

### Phase 3: Pooled units by position

**Delivers:** Decision 2's Python bound. Populations carry Arrow physical indices; cell,
row and series units are located by arithmetic; `current_value` reads the population
cell plus this pass's writes; no list, dict or tuple per pooled unit or per population
row in any operation. Draws are unchanged.

**Demo:** For `null_cells`, `drop_events` and `duplicate_rows` at `count: 1`, prints
each operation's tracemalloc peak on a 20,000-row and a 200,000-row population and the
ratio (under 1.5).

**Contracts:** `TablePopulation`, `resolve_population_with_indices`, `PooledCells`,
`PooledRows`, `PooledSeries`, `current_value`; `draw_weighted_sample`'s bounded heap.

**Steps:** `source (shared and cell operations) → source (row, series and interval operations) → author`

- *source 1*: `_impact.py`'s populations and pools, `selection.py`'s population and
  weighted draw, and the cell operations `null_cells`, `mutate_cells`,
  `dangle_reference`, `mispoint_reference` (its donor pools included).
- *source 2*: `duplicate_rows`, `delete_rows`, `insert_rows`, `drop_events`,
  `freeze_series`, `shift_sim_time`, `distort_intervals` (its timelines included),
  `schema_drift` (it samples nothing; only its population reads change).
- *author*: `tests/corrupters/test_scale.py` gains claim 4: for each operation but
  `schema_drift`, `apply` with a uniform `count: 1` on a synthetic state of 20,000 and
  of 200,000 population rows (one shared builder per size, module-scoped), and the
  operation's tracemalloc peak (which excludes Arrow buffers) on the larger is under 1.5
  times the smaller's. Pool tests: `locate(i)` equals the old enumeration's entry at
  `i` for every `i` on a three-table fixture with an excluded table, and
  `draw_weighted_sample` returns today's indices on fixed weights and seeds (the old
  list form inlined in the test as the oracle).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/corrupters/operations/_impact.py` |
| Modify | `src/fabulexa_forge/corrupters/selection.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/null_cells.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/mutate_cells.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/dangle_reference.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/mispoint_reference.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/duplicate_rows.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/delete_rows.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/insert_rows.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/drop_events.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/freeze_series.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/shift_sim_time.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/distort_intervals.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/schema_drift.py` |
| Modify | `tests/corrupters/test_scale.py` |
| Create | `tests/corrupters/operations/test_pools.py` |
| Create | `docs/sprints/corrupt-at-scale/demos/phase_3_positional_units.py` |

**Tests:**
- Claim 4, as above; the tracemalloc test fails on the phase-2 commit (check it there
  before the change and record the ratio in the phase note).
- Pool equivalence and the weighted draw, as above.
- Every golden unchanged; the existing operation tests unchanged and passing.

**Gate:** the corrupter suites (about 3.5 min) and pre-commit.

### Phase 4: Set-based mirrors for the history operations

**Delivers:** Decision 3 for `drop_events`, `delete_rows`, `freeze_series` and
`shift_sim_time`: their impact predicates come from the mirrors, and their per-series
timelines from one `series_timelines` statement. The ratio test passes and leaves the
ledger.

**Demo:** Runs the ratio test's two arms in-process and prints each arm's wall time,
statement count on the working connection and defect count: the counts equal, the
ratio under 4 (the probe's prototype gave 1.09).

**Contracts:** `mirrors.py` (all seven functions; `properties_missing_genesis` is first
called in phase 5 but lands here with its tests, beside `genesis_missing`).

**Steps:** `source → author`

- *source*: `corrupters/mirrors.py`; the four operations collect their touched series
  and pairs, call each mirror once per resolved table set, and feed the answers to
  their unchanged rule tables (`anchor_participant_impact`, `with_c13` and the rest);
  `freeze_series` and `shift_sim_time` read timelines through `series_timelines`.
- *author*: `tests/corrupters/test_mirrors.py`: each mirror against hand-built cases
  that decide it (ties at the anchor broken by `value DESC`; a row after `slice_at`;
  a series with no row at or before `slice_at`; an emptied pair for C11; a record with
  and without its genesis row; `history` absent), each answer equal to the per-defect
  function's on the same keys (call the old function, still present until phase 5, as
  the oracle); claim 5: through a recording proxy around the connection, each mirror
  issues the same statement count for 1 key and for 1,000 keys. Remove the ratio test's
  ledger entry.

**Files:**
| Action | File |
|--------|------|
| Create | `src/fabulexa_forge/corrupters/mirrors.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/drop_events.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/delete_rows.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/freeze_series.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/shift_sim_time.py` |
| Create | `tests/corrupters/test_mirrors.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/corrupt-at-scale/demos/phase_4_history_mirrors.py` |

**Tests:**
- Claim 2: the ratio test passes without its ledger entry.
- Claim 5 for every mirror; each mirror's decision cases.
- Every golden unchanged.

**Gate:** the corrupter suites (about 3.5 min) and pre-commit.

### Phase 5: Mirrors for the cell and row operations; the per-defect scanners deleted

**Delivers:** Decision 3 for `null_cells`, `mutate_cells`, `duplicate_rows`,
`dangle_reference`, `mispoint_reference`, `insert_rows` and `schema_drift`. The
per-defect scanners listed under Breaking Changes are deleted, and their tests in
`tests/corrupters/operations/test_impact.py` move to `test_mirrors.py`, each case kept
against the mirror that replaced its function.

**Demo:** Corrupts `history_series` with a composed config of all seven operations at
`rate: 1.0`, and prints, per operation, the statements it issued on the working
connection against its defect count.

**Contracts:** none new.

**Steps:** `source → author`

- *source*: the seven operations call the mirrors once per operation;
  `_impact.py`'s scanners and their now-unused helpers are deleted (`find_references`
  shows no caller).
- *author*: `test_impact.py`'s scanner tests rewritten against the mirrors in
  `test_mirrors.py` (intent kept: the same keys, the same expected verdicts);
  `test_mirrors.py` gains a test that every operation's statement count is the same
  for `count: 1` and for `rate: 1.0` on `history_series` (claim 5 at the operation
  grain).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/corrupters/operations/null_cells.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/mutate_cells.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/duplicate_rows.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/dangle_reference.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/mispoint_reference.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/insert_rows.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/schema_drift.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/_impact.py` |
| Modify | `tests/corrupters/operations/test_impact.py` |
| Modify | `tests/corrupters/test_mirrors.py` |
| Create | `docs/sprints/corrupt-at-scale/demos/phase_5_cell_row_mirrors.py` |

**Tests:**
- Every moved scanner case passes against its mirror.
- Claim 5 at the operation grain, as above.
- Every golden unchanged.

**Gate:** the corrupter suites (about 3.5 min) and pre-commit.

### Phase 6: Measured on security-logs

**Delivers:** Cut decision 4: the 120 s and 4 GiB bounds and byte identity on the real
emit, for sprint 1's code. The kit lives outside the repo, in
`~/.claude/handoffs/corrupters/measure/`, reused by control's real-emit check for items 8
and 9.

**Steps, in order (real runs only after the self-test passes):**

1. **The kit.** Modelled on
   `~/.claude/handoffs/streaming-mixer-and-stream-playback/measure/` (read it; do not
   edit it):
   - three configs: `drop_1pct.yaml` (`drop_events` on `history`, `rate: 0.01`);
     `count50.yaml`, rebuilt from the triage's kept run
     (`~/.cache/forge-control/doc6-triage/seclogs/corrupted/defects.json`: operations,
     amounts and seed from its outcomes) until `fingerprint_config` equals its
     `config_fingerprint` (`598b8ef6…`); `every_op_1pct.yaml`, one operation of each of
     the eleven that can write a version-1 manifest (all but `distort_intervals`), on
     `records__host`, `records__account` and `history` at about 1 %, the reference
     operations on `records__account.prop__owner`;
   - `run.sh <config> <out_dir>`: `fabulexa-forge corrupt` through
     `~/.claude/handoffs/control2/gate --exclusive`, under `/usr/bin/time -v`, with
     `FABULEXA_FORGE_DUCKDB_THREADS` and `..._MEMORY_LIMIT` unset; one line per run in
     `results.tsv`: config, rc, wall s, peak kB, peak GiB, `ok|OVER_120s|OVER_4GiB`,
     `thp=<setting>`;
   - `compare.py <a> <b>`: `defects.json` and `base.json` bytes, and `run.duckdb`
     content per table in canonical order, through forge's reader;
   - `selftest.sh`: runs the kit on a synthetic security-logs-shaped emit (a records
     kind with a reference, tracked history), every invocation through
     `gate --exclusive`, and kills three mutants: the RSS read as bytes instead of kB;
     `compare.py` skipping the last table (on a pair that differs only there); the
     wall bound compared the wrong way;
   - `COMMANDS.md`.
2. **The real runs**, once each, on
   `~/.cache/forge-control/emits/5f64ab82/security-logs/bundle`: the three configs. Then
   `compare.py` of the count-50 output against the triage's kept output.
3. **The report** in the phase note: each run's wall, peak and THP; the identity verdict;
   any bound breached is a defect diagnosed in this phase (a profile on the synthetic
   emit first), not a re-run.

**Demo:** Runs the kit's self-test and prints its verdicts, then prints `results.tsv`
if the real runs exist.

**Files:**
| Action | File |
|--------|------|
| Create | `docs/sprints/corrupt-at-scale/demos/phase_6_real_emit.py` |

**Gate:** the self-test with its three mutants killed, then the three real runs once
each through `gate --exclusive`. No `src/` change, so no area suite.

## What Doesn't Change

- What every operation selects, draws, rewrites and declares: the rule tables,
  `anchor_participant_impact`, `with_c13`, the C16 predicate `enum_value_undeclared`,
  `is_pinned_record_id`, the RNG streams and every draw's result. The goldens hold this.
- `defects.json`, `base.json` and `run.duckdb` content for every config.
- The manifest module, its locator rule, and `build_defect_manifest` (sprint 2).
- `Corrupter.apply`'s signature and `OperationOutcome` (sprint 2 changes both).
- `reader/conformance.py` and `validate` (sprint 2 adds the C18 cast).
- `open_emit`'s connection: its settings and behaviour are unchanged; it only shares the
  builder.
- `tests/corrupters/_helpers.py` and the 16 files using it (sprint 2), apart from what a
  pool or state signature change forces mechanically.
- The export writers, `incremental/cursor.py` and `compare/`, which open DuckDB outside
  the reader (the doc's forward constraint; not this sprint).

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/reader/emit.py` | Shared settings builder; `connect_configured` with per-connection spill subdirectories |
| `src/fabulexa_forge/reader/__init__.py` | Export `connect_configured` |
| `src/fabulexa_forge/corrupters/state.py` | `CorruptState.connection`, `register_relation`, `close` |
| `src/fabulexa_forge/corrupters/engine.py` | Closes the state; no other change |
| `src/fabulexa_forge/corrupters/selection.py` | Statements on the run's connection; weighted draw's bounded heap |
| `src/fabulexa_forge/corrupters/base_writer.py` | Sort on the working connection; output through `connect_configured` |
| `src/fabulexa_forge/corrupters/mirrors.py` | New: set-based C6, C11, C13 and presence mirrors; batched timelines |
| `src/fabulexa_forge/corrupters/operations/_impact.py` | Arrow populations, positional pools, `current_value`; per-defect scanners deleted |
| `src/fabulexa_forge/corrupters/operations/_mutations.py` | Casts on the run's connection |
| `src/fabulexa_forge/corrupters/operations/*.py` (12) | Positional units; mirrors in place of per-defect scans |
| `tests/corrupters/_golden_cases.py`, `golden/`, `test_golden_output.py` | Goldens, two levels |
| `tests/corrupters/test_scale.py` | Ratio test (claim 2), tracemalloc test (claim 4) |
| `tests/corrupters/test_working_connection.py`, `tests/reader/test_connect_configured.py` | Claim 3; the reader function |
| `tests/corrupters/test_mirrors.py`, `tests/corrupters/operations/test_pools.py` | Mirrors, claim 5; pool equivalence |
| `tests/corrupters/operations/test_impact.py` | Scanner tests moved to the mirrors |
| `tests/corrupters/test_engine.py`, `tests/test_cli_corrupt.py`, `tests/integration/test_corrupt_source.py` | 14 ledgered tests re-pointed |
| `tests/port_ledger.yaml` | 14 entries removed; the ratio test in (phase 1) and out (phase 4) |

## Sprint end

`~/.claude/handoffs/control2/gate make check` once on the final committed tree (the
port-ledger check; about 11 min); report anything it caught that a phase gate missed,
and every phase's gate minutes. `git diff <phase-1 commit> -- tests/corrupters/golden`
is empty. The delivery check maps claims 1–4 and claim 5 for the mirrors each to its
deciding test by file and line, or lists it as a gap, and the phase 6 figures to
`results.tsv`. The for-fold note names every operator-visible change.

## Sprint decisions

1. **The state opens its own connection.** Options: a required `connection` argument
   (about 60 test constructions in 15 files migrate, an atomic phase); the engine
   passing the connection beside the state to every call; the state opening it in
   `__post_init__` with `init=False`, as it already captures its record-index marks.
   The third won: the state is the run's working set, and the connection holds that
   set's relations, so they share a lifetime; the migration is zero. Cost: every test
   that builds a state opens an in-memory instance (milliseconds) and relies on
   garbage collection to close it. *Would change the call:* a test leaking enough
   instances to matter, then a test fixture that closes them.
2. **Mirrors take the connection explicitly and live in `corrupters/mirrors.py`.**
   Options: methods on `CorruptState`; functions in `_impact.py`. A separate module
   holds the one set of predicates sprint 2's oracles build on and keeps `_impact.py`
   to population and locator helpers; the explicit connection makes claim 5 testable
   through a recording proxy.
3. **Goldens store canonical content, not hashes.** A hash would say that an output
   changed but not where. The fixtures are small, so the dumps are small.
4. **The ratio test's large arm runs under a timeout of four times the small arm.**
   Running it to completion today would take minutes in every suite run while
   ledgered; a timed-out subprocess fails in seconds with the same verdict. Wall-clock
   ratios are noisy under the shared gate; a margin of 4 against a measured 1.09 holds.
5. **Claim 4 is measured on `apply` with uniform `count: 1` draws.** A weighted draw
   keeps one float per unit by the RNG contract, which the claim's ratio would count;
   `schema_drift` samples no population. The weighted draw still drops its per-unit
   key tuples (a bounded heap), and the pool test pins its results.
6. **Each configured connection spills into its own subdirectory, removed at exit.**
   Options: share the process directory (two instances could collide on spill files);
   a subdirectory left behind under a user-set directory. Registering each subdirectory
   for removal keeps a user's directory clean.
