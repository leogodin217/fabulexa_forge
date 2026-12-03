# Sprint: source-identity-and-init

Doc 3's fourth and last sprint (cut: `docs/sprints/source-and-base-over-declared-types-cut.md`,
row 4). Design: `docs/architecture/pending/source-and-base-over-declared-types.md` ("the
doc"), § Source: the elected-key uniqueness notice, § `init --mode source`, § Determinism
and memory, § Tests and the port ledger. This spec gives contracts, phases and tests; the
doc gives the semantics. Do not restate it — read the cited section.

## Purpose

A source export over declared record types keeps the emit's rows on any emit: every identity
lookup is one row per `record_id`, and a corrupted elected key draws an
`elected-key-duplicate` notice instead of silently multiplying rows. `init --mode source`
proposes one active state table per type named for the type, so an author's first export is
domain-named and plans clean unedited.

An author runs `fabulexa-forge init <emit> source.yaml --mode source`, exports the active part
as written, and reads a notice — never a failure — when a corrupt → source teaching dump
breaks an elected key.

## Scope

**Capabilities touched:**
- election module: `elected_key_counts` / `ElectedKeyCounts` factored out of
  `check_elected_key_unique`; `build_identity_translation_sql` one row per `record_id`
  (Decision 33).
- source: state-table identity from its own records row (Decision 33); the
  `elected-key-duplicate` check at `export_source` and the windowed compile (Decisions 13,
  26, 28, 29, 31, 32); `init --mode source` from the registries (Decision 20); determinism.
- test infrastructure: the election, value-election, engine and init tests and the source
  CLI cases rebuilt on the builder; `tests/exporters/test_election.py`'s ledgered identity
  tests rebuilt; the `source` ledger area emptied.
- QA gates: the five gates on two source exports of the spanning fixture.

**Not included:** the real-emit check (claim 77, control's, after this sprint);
`docs/examples/security-logs/` configs and `expected-empty.yaml` entries (control's);
`docs/architecture/notices.md` registration of `elected-key-duplicate` and the doc's fold
(after acceptance); `_source_fixtures.py` (left for the incremental / companion / streaming
ports that still import it); playback's own ledger area.

## Breaking Changes

- `generate_source_init_config` output changes: active state tables only for types (named
  for the type, type-name order); engine-kind state stubs and every junction stub commented
  out with the name left for the author; the events stub's active sources are types only.
  Earlier proposals named every records kind and every membership table actively. Internal
  (no back-compat), and no export ability changes.
- `build_identity_translation_sql` returns one row per `record_id` (was one per records
  row). Same signature and columns; identical output on a conformant emit.
- `exporters/dimensional/init.py`'s private `_origin_comment` moves to
  `exporters/init_annotations.py` as `origin_comment`; dimensional `init` output is
  byte-identical.

## Success Criteria

- [ ] Claims 43–53, 70–74, 75 (source half), 76, 79 (source half) each decided by a named
      test (claims → phase map below).
- [ ] `tests/port_ledger.yaml` has no `source:` key; no `test_cmd_export_source_mode_*`,
      `test_main_export_source_mode_dispatches` or `test_mode_source_dispatches_to_source_engine`
      id; no `TestBuildIdentityTranslationSql` / `TestCheckElectedKeyUnique` id.
- [ ] No test under `tests/exporters/source/` (other than `_source_fixtures.py` itself), nor
      `tests/test_cli_export.py` / `tests/test_cli_init.py`, imports `_source_fixtures`.
- [ ] `make check` green with the ledger through the gate script after every phase.
- [ ] `tools/qa/run_gates.sh` PASSes all five gates on the source `init` proposal and on an
      origin-split source config of the spanning fixture.

## Claims → phase

| Claims | Phase | Deciding test file |
|---|---|---|
| 43, 44, 45, 46, 47, 50, 51, 53 | 2 | `tests/exporters/source/test_elected_key_notice.py` |
| 48, 49 | 2 | `tests/exporters/test_election.py` (counts parity, unchanged message) + `test_elected_key_notice.py` (one notice per relation) |
| 52 | 2 | `tests/exporters/test_election.py` (lookup one row per record) + `test_elected_key_notice.py` (table row and event counts) |
| 75 (source half) | 2 | `tests/exporters/source/test_spanning_export.py` |
| 70, 71, 72, 73, 74 | 3 | `tests/exporters/source/test_init.py` |
| 79 (source half) | 3 | `tests/qa/test_run_gates.py` |
| 76 (source close) | 1 + 3 | the phase gates and `extra_gates` (ledger and import checks) |

## Contracts

### Election module (`src/fabulexa_forge/exporters/election.py`)

```python
@dataclass(frozen=True)
class ElectedKeyCounts:
    """The four counts of one composed identity relation (doc Decision 26)."""

    rows: int
    distinct_record_ids: int
    distinct_values: int
    null_values: int

    @property
    def is_bijection(self) -> bool:
        """rows == distinct_record_ids == distinct_values and null_values == 0."""


def elected_key_counts(
    emit: "Emit",
    relation_sql: str,
    surface: Literal["record_index", "presentation_id"],
) -> ElectedKeyCounts:
    """The one aggregate query of the elected-key check, over a composed
    identity relation verbatim: a record-index or presentation-key relation
    projecting `(record_id, <surface>)`, never the `(record_id,
    elected_value)` translation relation (Decision 29). One query, one row.

    Args:
        emit: The open emit.
        relation_sql: The identity relation, already composed for the
            invocation's horizon (shadow-wrapped over the truncated tape under
            a windowed compile).
        surface: The elected surface; also the counted column's name.

    Returns:
        The four counts.

    Raises:
        RunDatabaseError: The aggregate fails to execute.
    """


def check_elected_key_unique(
    emit: "Emit",
    relation_sql: str,
    surface: Literal["record_index", "presentation_id"],
    context_label: str,
) -> None:
    """Signature, callers (base, dimensional, streaming) and error message
    unchanged. Now raises `ElectedKeyDuplicate` from `elected_key_counts`
    when `is_bijection` is false; no aggregate of its own."""


def build_identity_translation_sql(
    sidecar: "Sidecar", fork_path: str, kind: str, surface: "KeySurface"
) -> str:
    """One kind's record_id -> elected-key lookup, one row per record_id on
    any emit (signature unchanged; Decision 33).

    `record_index` / `presentation_id`: the end-of-tape record-index /
    presentation-key relation grouped by record_id, `elected_value` the least
    key (MIN over the typed surface, NULLs ignored, then CAST to VARCHAR;
    NULL only when the record has no non-NULL key). `record_id`: the distinct
    record ids of the kind's records spine, `elected_value` the id. Never
    joins the records spine row by row.

    Args / Returns / Raises: unchanged (TableNotFoundError propagated).
    """
```

### Source state render (`src/fabulexa_forge/exporters/source/renders.py`)

`build_state_render_sql` — signature unchanged. Behavior change: the identity column under
a `record_index` or `presentation_id` election is the records row's own column (the ordinary
verbatim projection of `record_index` / `presentation_id` from `_rec`), never a join, so the
table's rows are the emit's rows each with the key it carries (Decision 33).
`_self_identity_join_clause`, `_self_identity_value_expr` and `_SELF_IDENTITY_ALIAS` are
deleted, and with them renders' import of `_record_index_sql` / `_presentation_key_sql`.

### The source elected-key check (new `src/fabulexa_forge/exporters/source/elected_keys.py`)

```python
ELECTED_KEY_DUPLICATE_CODE = "elected-key-duplicate"
"""The notice code (doc § Source: the elected-key uniqueness notice)."""


def check_source_elected_keys(
    emit: "Emit",
    plan: "SourcePlan",
    tables: "Collection[str] | None",
    base_relations: "Mapping[str, str] | None",
    notice_sink: "NoticeSink",
) -> None:
    """Check every elected key the selected units render; notice, never refuse.

    Collects, from the selected units of `plan` (declared order, the event
    log last), every `(kind, surface)` with a non-record_id surface that a
    rendered column carries, with the output columns that render it:
    a state table's identity column (`identity_surface` in `columns`), each
    `edge_surfaces` entry's per-kind surfaces (referencing columns; a
    junction's owner and member id columns) under the column's output name;
    the event log's `item_id` (each source's `item_surface`) and `changes`
    (each source's `change_edges`), named at most once each, `item_id` first
    (Decision 32). Each `(kind, surface)` is counted once
    (`elected_key_counts`) over the kind's end-of-tape record-index /
    presentation-key relation built from `plan.sidecar` and `plan.fork_path`
    (`_record_index_sql` / `_presentation_key_sql` with horizon None),
    shadow-wrapped by `base_relations` when given (Decision 29). A relation
    that is not a bijection emits one notice with the doc's § Notice text, in
    `(kind, surface)` order; the least-key sentence is appended when rows >
    distinct record_id.

    Args:
        emit: The open physical emit (the windowed compile's own handle).
        plan: The compiled plan — the full-export plan, or the end horizon's
            plan under a windowed compile.
        tables: The selected output table names, or None for every unit
            (Decision 28): a kind only unselected units render is not checked,
            and a notice names only selected tables.
        base_relations: The end horizon's truncated-tape base relations under a
            windowed compile; None at a full export (the physical tables).
        notice_sink: Receiver for the notices.

    Raises:
        RunDatabaseError: An aggregate fails to execute (propagated).
    """
```

### Source engine (`src/fabulexa_forge/exporters/source/engine.py`)

Signatures unchanged.
- `export_source`: after compiling and validating the overlay, calls
  `check_source_elected_keys(emit, plan, None, None, notice_sink)`; then the
  `keys-not-declarable-csv` notice (CSV + `declare_keys`); then the writers. Order: plan
  notices, elected-key notices, the CSV keys notice, data (decision 4).
- `build_windowed_source_query_specs`: keeps the end horizon's tape from `compile_at`;
  after every horizon compile (the end compile and, when the event log is selected, the
  start compile) calls `check_source_elected_keys(emit, end_plan, tables,
  end_tape.base_relations, notice_sink)` once, before returning the specs.
- `build_source_query_specs` runs no check (claim 45). Shaped playback's `state(T)` compiles
  through it and so runs none (Decision 31); its `window()` goes through the windowed compile
  and so runs the check (claim 51). `playback/shaped.py` is not edited.

### `init` (`src/fabulexa_forge/exporters/source/init.py`, `exporters/init_annotations.py`)

```python
# exporters/init_annotations.py (moved from dimensional/init.py's _origin_comment)
def origin_comment(origins: "Mapping[str, OriginEntry]") -> str:
    """The comment listing a type's origin entries, in declared position order.

    Args:
        origins: The type's origin registry (`TypeEntry.origins`).

    Returns:
        `origin ids: <id> (form <form>[, name <name>]); ...`.
    """


# exporters/source/init.py
def generate_source_init_config(emit: "Emit", notice_sink: "NoticeSink") -> str:
    """A commented candidate `mode: source` config, a pure function of
    (emit, code version), proposed from the registries (doc § `init --mode
    source`, Decision 20).

    In order: the scenario comment block when declared; header comments;
    `mode: source`; the cross-mode `keys` block (unchanged); `source:
    tables:` holding
    1. one active state stub per type (`Sidecar.types()`), name order,
       `name: <type>`, `kind: <type>`; comments: `TypeEntry.description` when
       present; on a type with more than one origin entry
       `origin_comment(...)` plus a note that `columns` and `where` can read
       `origin`; on a type whose records table has zero rows a note saying so;
    2. one commented state stub per engine kind (`Sidecar.engine_kinds()`),
       name order, `name` left for the author, `EngineKindEntry.description`
       beside it;
    3. one commented junction stub per collection: owners in the order of 1
       then 2, each owner's collections in registry order
       (`TypeEntry.collections` / `EngineKindEntry.collections`), each located
       through `Sidecar.membership_table(owner, property)` (its
       `description` beside it), `name` left for the author;
    then the `versions` events stub: one active `- kind: <type>` per type
    with a `tracked` `prop__` column (name order); types without one, engine
    kinds, and every collection's membership source as commented entries;
    the whole stub commented when no type has a tracked column. Never
    proposes `where` or `columns`. One `slice-only-column-omitted` notice per
    `slice_only` `prop__` column of every kind that gets a stub, types then
    engine kinds. A proposed active name equal to an earlier active one is
    written commented with the collision note — the only reachable case is
    the `versions` events stub beside a type named `versions` (decision 8).
    Never composes a membership table name.

    Args:
        emit: The open emit.
        notice_sink: Receiver for `slice-only-column-omitted` notices.

    Returns:
        The YAML text.

    Raises:
        PresentationKeysInvalidError: The presentation_keys block is incoherent.
        TemporalClassUnavailableError: A consulted column's temporal pair is
            unavailable (non-conformant emit).
    """
```

## Phases

### Phase 1: S4's source tests rebuilt on the builder

**Delivers:** every ledgered test of S4's files except `test_init.py`, rebuilt on
`_source_emits.py` / `write_emit` and passing on today's code: the election, value-election
and engine source tests, the source CLI export and init dispatch cases, and
`tests/exporters/test_election.py`'s identity-translation and uniqueness tests. Their
ledger ids are removed. These tests then guard Phase 2's identity change.
**Demo:** builds the election emit, exports a source config over it to CSV, and prints
the tables and the `source:` ids still in the ledger (only `test_init.py`'s).
**Contracts:** none (test infrastructure only).
**Steps:** `author → migrate (fan-out, 9 files)`

**Files:**
| Action | File |
|--------|------|
| Modify | `tests/exporters/source/_source_emits.py` |
| Modify | `tests/port_ledger.yaml` |
| Modify | `tests/exporters/source/test_election_plan.py` |
| Modify | `tests/exporters/source/test_election_renders.py` |
| Modify | `tests/exporters/source/test_value_election_events.py` |
| Modify | `tests/exporters/source/test_value_election_plan.py` |
| Modify | `tests/exporters/source/test_value_election_renders.py` |
| Modify | `tests/exporters/source/test_engine.py` |
| Modify | `tests/exporters/test_election.py` |
| Modify | `tests/test_cli_export.py` |
| Modify | `tests/test_cli_init.py` |
| Create | `docs/sprints/source-identity-and-init/demos/phase_1_source_tests_on_builder.py` |

**Tests:**
- `_source_emits.py` gains, by the same names and scenarios as their `_source_fixtures.py`
  namesakes, over declared types through `write_emit` only: `build_source_election_emit`,
  `build_value_election_source_emit`, `build_value_election_events_emit`,
  `build_windowed_source_test_emit` with `windowed_test_windows`, and
  `build_day_scale_source_emit`. Where the contract forces a difference, the module
  docstring says what and why. Example: the election emit's mixed-kind member field moves
  to a collection whose member field may name two kinds (a type's `capacity__holders`, as
  the spanning fixture's courier has, or an engine kind's collection, as
  `build_declared_targets_emit` has). `_source_fixtures.py` is untouched.
- Every test in the nine files keeps its name, subject and assertions. A test whose subject
  is retired is deleted and listed in the phase report. A test that still fails for another
  area's reason moves to that area's ledger list (Decision 22), never silenced.
- `test_cli_export.py`: the eight source cases build with `_source_emits` —
  `build_source_test_emit` (it carries `location`, with a `with_runtime` switch) for the
  `location` cases, `build_day_scale_source_emit` for the drip. The hand-built
  `build_source_emit`, `_SOURCE_LOCATION_COLUMNS` and the `_source_fixtures` import are
  deleted.
- `test_cli_init.py::test_mode_source_dispatches_to_source_engine` builds with
  `_source_emits.build_source_test_emit`; the `_source_fixtures` import goes.
- `test_election.py`: `_minimal_emit` and the device / widget emit rebuilt on `write_emit`'s
  declared-type API; the seven `TestBuildIdentityTranslationSql` /
  `TestCheckElectedKeyUnique` cases pass unchanged.
- The ledger loses the 66 `source` ids outside `test_init.py`, the 8 `test_cli_export.py`
  source ids, `test_cli_init.py::test_mode_source_dispatches_to_source_engine`, and the 7
  `test_election.py` ids. The author step edits the ledger once; migrate agents never touch
  it.
- Existing tests that must still pass: `test_engine.py`'s five unledgered windowed cases;
  everything else under `tests/exporters/source`.

### Phase 2: Identity one row per record and the elected-key notice

**Delivers:** Decision 33 (`build_identity_translation_sql` one row per `record_id`; the
state table's identity from its own row); `elected_key_counts`; the source
`elected-key-duplicate` check at `export_source` and the windowed compile; source
determinism.
**Demo:** exports the spanning fixture with `keys: {customer: record_index}` three ways and
prints the notices and row counts. Clean emit: no notice. `DUPLICATED_K01_ROW`: no notice,
`orders` 3 rows, `customers` 3 rows. `CONFLICTING_K01_ROW`: one notice with
`rows=3, distinct record_id=2`, every order of k01 showing 0.
**Contracts:** `ElectedKeyCounts`, `elected_key_counts`, `check_elected_key_unique`,
`build_identity_translation_sql`, `build_state_render_sql` (behavior),
`check_source_elected_keys`, `export_source` / `build_windowed_source_query_specs`
(behavior).
**Steps:** `source → author`

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/election.py` |
| Modify | `src/fabulexa_forge/exporters/source/renders.py` |
| Create | `src/fabulexa_forge/exporters/source/elected_keys.py` |
| Modify | `src/fabulexa_forge/exporters/source/engine.py` |
| Modify | `tests/_support/spanning.py` |
| Modify | `tests/exporters/source/_source_emits.py` |
| Modify | `tests/exporters/test_election.py` |
| Create | `tests/exporters/source/test_elected_key_notice.py` |
| Modify | `tests/exporters/source/test_spanning_export.py` |
| Create | `docs/sprints/source-identity-and-init/demos/phase_2_identity_and_notice.py` |

Consumers of the changed contracts, read but not edited: `exporters/source/events.py`
(`edge_translation_join`, `_item_id_join_and_expr` call the translation), `base/engine.py`,
`dimensional/engine.py`, `streaming/engine.py` (call `check_elected_key_unique`),
`incremental/driver.py` and `playback/shaped.py` (call the windowed compile).

**Tests:**
- `tests/_support/spanning.py`: `CONFLICTING_K01_ROW`, a `Defect` beside
  `DUPLICATED_K01_ROW`: one extra copy of k01's records row whose `record_index` is 7. The
  spanning fixture's own test stays green.
- `test_election.py`: `elected_key_counts` returns the four counts on a conformant, a
  duplicated-value and a NULL relation. `check_elected_key_unique` raises the unchanged
  message from those counts (claim 48). With `keys: {customer: record_index}` on spanning
  plus `DUPLICATED_K01_ROW`, `build_identity_translation_sql` returns one row per
  `record_id` (claim 52, lookup half). Under `CONFLICTING_K01_ROW` it returns k01 → `0`
  (least key). Under `record_id` it returns distinct ids.
- `test_elected_key_notice.py`:
  - **Claim 43:** `presentation_id` elected and one value shared by two records (a
    `_source_emits` builder with a defect): `export_source` emits one notice naming the
    kind, the surface, the table and column, and the four counts. It exits successfully
    and writes both rows.
  - **Claim 44:** a duplicated row with differing values draws the notice, and so does a
    NULL elected value. Spanning with elections and no defect draws none.
  - **Claim 45:** a kind reached only as a referencing target is checked, and so is the
    log's `item_id` kind. A `record_id` kind with a duplicated row draws nothing.
    `build_source_query_specs` emits nothing.
  - **Claim 46:** a windowed compile selecting the log emits each failing notice once,
    after both horizons' plan notices. Two invocations emit it once each. Several failing
    relations come in `(kind, surface)` order, and from `export_source` before any output
    file exists (the sink inspects the output path).
  - **Claim 47:** a `tables` selection checks only relations the selected units render,
    and names only selected tables.
  - **Claim 49:** a kind rendered as both identity and reference draws one notice, whose
    counts equal `elected_key_counts` over the same relation.
  - **Claim 50:** the rendering list ends with `<log>.item_id` then `<log>.changes`,
    `changes` once.
  - **Claim 51:** shaped playback `window()` over a source shape emits the notice;
    `state(T)` emits none.
  - **Claim 52, table half:** spanning + `DUPLICATED_K01_ROW` gives `orders` 3 rows, the
    clean event count for an events source over `order`, and `customers` carrying k01
    twice.
  - **Claim 53:** `CONFLICTING_K01_ROW` gives the exact counts and the least-key sentence.
    `customers` keeps 3 rows (k01 at 0 and 7); every order of k01 shows 0.
- `test_spanning_export.py`, claim 75 (source half): two exports of one config (state
  tables, a junction, the event log, elections) are byte-identical as CSV and
  content-identical as DuckDB (tables, column names and types, rows in order), full and
  windowed, with identical notice sequences.
- Existing tests that must still pass: every test Phase 1 rebuilt, especially the
  election renders (a conformant emit's output is unchanged), base / dimensional /
  streaming election-guard tests, and `test_declared_targets.py`.

### Phase 3: `init --mode source` from the registries; the source area emptied

**Delivers:** the registry-based proposal (claims 70–74); the five QA gates on two source
exports of the spanning fixture (claim 79, source half); the `source` ledger area empty.
**Demo:** prints `init --mode source`'s proposal for the spanning fixture, exports its
active part unedited to DuckDB and CSV, and prints the table row counts and the notice
list (no `elected-key-duplicate`).
**Contracts:** `origin_comment`, `generate_source_init_config`.
**Steps:** `source → author`

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/source/init.py` |
| Modify | `src/fabulexa_forge/exporters/init_annotations.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/init.py` |
| Modify | `tests/exporters/source/test_init.py` |
| Modify | `tests/qa/test_run_gates.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/source-identity-and-init/demos/phase_3_init_from_registries.py` |

Consumers read but not edited: `cli.py` (calls `generate_source_init_config`),
`tests/exporters/test_keys_init.py` (ledgered under `exporters` for its streaming leg; if
this phase makes it pass, its id is removed), `tests/exporters/dimensional/test_init*.py`
(dimensional `init` output byte-identical after the move).

**Tests (`test_init.py` rewritten on the builder — spanning and `_source_emits` builders,
or test-local `write_emit` emits; no `tables=`):**
- **Claim 70:** one active state stub per type, `name` = `kind` = the type, in type-name
  order. Every engine kind and every junction stub is commented with no name.
  Spanning: active `courier, customer, depot, order, parcel`; commented
  `engine__decision, engine__pairing, engine__queue` and nine junctions.
- **Claim 71:** a multi-origin type's stub (spanning `customer`) carries the origin-id
  comment and the `columns` / `where` note. A zero-row type's stub says it has no rows
  (`build_empty_source_emit`'s `location`). A type's description is written when declared.
- **Claim 72:** the `versions` stub has one active source per type with a tracked column.
  Engine kinds (spanning `engine__queue`, tracked `head`), types without one, and every
  membership source are commented. The stub is fully commented when no type has a tracked
  column.
- **Claim 73:** two runs give byte-identical output.
- **Claim 74:** the active proposal, unedited, plans and exports clean on spanning to
  DuckDB and CSV. Every active table is named for a type (plus the `versions` log), and no
  `elected-key-duplicate` notice is emitted.
- **Kept rules:** no `where` or `columns` is ever proposed. `slice_only` columns are never
  proposed, with one notice each. The keys proposal and the incoherent-`presentation_keys`
  raise are unchanged. The scenario comment appears iff declared. Collision: a type named
  `versions` comments the events stub with the collision note, and the active part still
  plans clean.
- **Claim 79:** `test_run_gates.py` gains two runs gated by `run_gates.sh` with all five
  PASS: `source_init` (the spanning `init` proposal, unedited) and `source_split` (spanning
  with `keys: {customer: record_index}`; `customer` split by `origin` into `listed` /
  `arrives:signup` tables; `orders`; `decisions` over `engine__decision` with its `subject`
  / `subject_kind` pair; the `capacity__holders` junction; a log with two disjoint
  `customer` sources split by `origin` plus `order`). No expected-empty allowlist is
  needed: every table of either run has rows (probed at planning time).
- The ledger loses `test_init.py`'s 15 ids; the `source:` key is gone.
- **Extra gates (phase end):** no `source:` key; no S4 CLI id; no `_source_fixtures`
  import in `tests/exporters/source/test_*.py`, `tests/test_cli_export.py` or
  `tests/test_cli_init.py`.

## What Doesn't Change

- `exporters/source/events.py`, `plan.py`, `columns.py`: the translation's callers keep
  calling it unchanged; the plan units already carry every surface the check reads.
- `playback/shaped.py`, `incremental/driver.py`: the windowed compile's signature is
  unchanged; they gain the check through it. Decision 31: `state(T)` gets no check.
- Base, dimensional and streaming keep `ElectedKeyDuplicate` (refusal) and its message.
- The event log's shape, numbering and order; every render's SQL beyond the identity
  column and the translation subquery.
- `tests/exporters/source/_source_fixtures.py`, `tests/derivations/_fixtures.py`,
  `tests/exporters/base/_base_fixtures.py`: left for the ports that still import them.
- `tools/qa/*`: the probe showed the gates already gate source exports.
- `docs/` architecture docs and `docs/examples/`: after acceptance (control and the fold).

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/exporters/election.py` | `ElectedKeyCounts`, `elected_key_counts`; the guard raises from them; translation one row per `record_id` |
| `src/fabulexa_forge/exporters/source/renders.py` | State identity from the row's own column; self-identity join deleted |
| `src/fabulexa_forge/exporters/source/elected_keys.py` | New: `check_source_elected_keys`, the notice code |
| `src/fabulexa_forge/exporters/source/engine.py` | The check in `export_source` and the windowed compile |
| `src/fabulexa_forge/exporters/source/init.py` | Proposal from the registries and the membership locator |
| `src/fabulexa_forge/exporters/init_annotations.py` | `origin_comment` (moved) |
| `src/fabulexa_forge/exporters/dimensional/init.py` | Uses the moved `origin_comment` |
| `tests/_support/spanning.py` | `CONFLICTING_K01_ROW` |
| `tests/exporters/source/_source_emits.py` | Five builders (P1); a defect hook if claim 43 needs one (P2) |
| `tests/exporters/source/test_election_plan.py`, `test_election_renders.py`, `test_value_election_events.py`, `test_value_election_plan.py`, `test_value_election_renders.py`, `test_engine.py` | Rebuilt on the builder |
| `tests/exporters/source/test_elected_key_notice.py` | New: claims 43–53 |
| `tests/exporters/source/test_spanning_export.py` | Claim 75 (source half) |
| `tests/exporters/source/test_init.py` | Rewritten: claims 70–74 and kept rules |
| `tests/exporters/test_election.py` | Rebuilt (P1); counts and one-row lookup (P2) |
| `tests/test_cli_export.py`, `tests/test_cli_init.py` | Source cases on `_source_emits` |
| `tests/qa/test_run_gates.py` | Two source runs |
| `tests/port_ledger.yaml` | `source` area emptied; S4 cli and `test_election.py` ids removed |
| `docs/sprints/source-identity-and-init/demos/phase_{1,2,3}_*.py` | Demos |

## Decisions (planning)

1. **Rebuild first, then change** (as S2 and S3 did). Phase 1 rebuilds the identity-facing
   tests on today's code, so they guard Decision 33. `test_init.py` is rewritten with the
   `init` change in Phase 3 because its intent changes.
2. **Take `tests/exporters/test_election.py`'s 7 ledgered ids** (the `exporters` area; not
   in the cut). They test exactly the two functions this sprint rewrites, and fail only on
   the retired `write_emit(tables=…)`. They become the regression guard for
   `check_elected_key_unique`'s refactor.
3. **One shared check, `check_source_elected_keys`, in its own module.** Both emit-holding
   entry points call it. Every surface it needs is already in the plan units, so the plan
   carries nothing new.
4. **`export_source` order:** plan notices, then overlay validation, then elected-key
   notices, then `keys-not-declarable-csv`, then data. A refused overlay runs no check.
   The doc fixes nothing here; it is now written down.
5. **Delete the self-identity join outright.** With the identity read from the row, the
   join helpers have no caller.
6. **`CONFLICTING_K01_ROW` lives in `spanning.py`** beside `DUPLICATED_K01_ROW`, so the
   fixture's named negatives stay together.
7. **`init` junction order follows the registries,** not the sidecar's table order: owners
   as the state stubs (types, then engine kinds, name order), each owner's collections in
   registry order, located through `Sidecar.membership_table`. The registries cover every
   membership table (checked on spanning). The doc is fixed.
8. **The collision rule now guards the events stub.** Active table names are distinct
   type names, so table-vs-table collisions are unreachable. The rule's reachable case is a
   type named `versions` beside the `versions` log; commenting the stub keeps the active
   part plan-clean. The doc is fixed.
9. **`origin_comment` moves to `exporters/init_annotations.py`,** because source may not
   import the dimensional package.
10. **`init` reads descriptions from the registries.** Type and engine-kind descriptions
    come from their registries (the doc's wording); a junction's comes from its membership
    table entry. Zero rows are read from `records__<type>`'s sidecar `rows`; the records
    table name is contract-fixed, and only membership names go through the locator.
11. **`slice_only` notices are emitted for every stubbed kind,** active or commented
    (types, then engine kinds), as today, when every kind had a stub.
12. **Claim 51's test lives in `tests/exporters/source/`.** It tests the source check
    through the seam; `tests/playback` is wholly ledgered.

## Question for control

1. **Is the `versions` event log an exception to "every active table is named for a
   type"?** The doc says so in § `init --mode source` ("every active name is a type the
   scenario named") and § Real-emit check item 2 ("every active table is named for a
   type"). The same section also makes the `versions` events stub active, and that log is
   neither a type nor machinery vocabulary.
   - **(a) Recommended:** read the rule as covering the `tables` entries; the log keeps its
     mode-definitional name `versions`. Fix the doc's wording.
   - **(b)** Comment the events stub out entirely. This loses the default event log from
     the unedited export.

   The plan implements (a); (b) would be a few lines in Phase 3.
