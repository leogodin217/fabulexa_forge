# Sprint: conformance-c1-c20

Sprint 3 of 3 of Doc 1's cut (`docs/sprints/reader-over-declared-types-cut.md`,
row 3, claims marked S3). Design: `docs/architecture/pending/reader-over-declared-types.md`
(cited as "the doc"); the clauses themselves are `contract/base-format.md`
§ Conformance procedure (cited as "the contract").

## Purpose

`validate` runs the vendored conformance procedure — C1–C13 then C15–C20 — so an
author (or the corrupter's source gate, or `fabulexa-forge validate`) gets a true
verdict on a format-15 emit; the spanning positive fixture passes all nineteen
checks and each negative variant fails exactly its clause.

## Scope

**Capabilities touched:**
- conformance: C1, C3, C4, C5, C6, C7, C9, C11, C13, C15 to the vendored procedure;
  C12 (registry consistency), C17, C18, C19, C20 new; `validate` returns nineteen
  results (not: the corrupters' use of C17–C20 as breakable guarantees — corrupters port)
- test-infrastructure: spanning fixture gains live input for every new clause; the
  legacy negative fixtures replaced by named `Defect` variants of the spanning
  fixture; the conformance area of the port ledger emptied
- corrupters: the base-emit writer's attribute carriage (not: operations, defect
  manifest, eligibility rules — corrupters port)
- derivations: the truncated tape's records relation carries `origin` /
  `origin_number` (not: `ref_kind__` reconstruction, any-kind `ref_index__` — derivations port)
- cli: `validate` command tests on the new fixtures

**Not included:** stale sub-type / old C12/C14 text in the architecture docs (Doc 1's
/fold-pending); the derivations port (incl. the two ledgered
`TestBuildTruncatedSidecar` slice-only tests, sprint-2 observation 3.1); the
corrupters port (incl. `history_series` / `membership_intervals` fixtures and
`corrupters/validate.py::_is_enum_discriminator`).

## Breaking Changes

- `validate(emit)` returns nineteen `CheckResult`s (C1–C13, C15–C20), was fifteen.
  `run_check` accepts `"C12"`, `"C17"`..`"C20"`; `"C14"` stays a `ValueError`.
- Checks that changed meaning now fail emits they passed, and pass emits they
  failed (C9: a pinned id with no row conforms; C5: `origin` / `origin_number`
  belong in the prefix; C6: any-kind tracked references compare as `<kind>:<id>`).
- C1 records no skip for an unknown top-level member (it validates; nothing to note).
- C11 and C13 lose their no-flags skip guard.
- The corrupted emit's `base.json` gains the table/column attributes it dropped.
- Test-side: `tests/reader/_fixtures_build.py` loses every legacy negative
  builder (`build_wrong_version`, `build_c4_*`, `build_c5_*`, `build_c7_*`,
  `build_c11_*`, `build_c13_*`, `build_c16_*`, `build_schema_mismatch`,
  `build_history_duplicate_tick`, `build_refs_dangling`) and their now-unused
  private helpers. `build_all_fixtures` / `base_fixtures` keep their names and
  build the spanning fixture plus every variant.

## Success Criteria

- [ ] The spanning positive fixture passes `validate` with every check green, and
      the report's ids are exactly C1..C13, C15..C20 (gate test
      `tests/reader/test_conformance_fixtures.py::TestSpanningConformance`).
- [ ] Every negative variant fails exactly its expected check set.
- [ ] `tests/port_ledger.yaml` has no `conformance` key; the 22 writer entries
      are gone from `corrupters`.
- [ ] A corrupted emit of the spanning fixture with no name/type change passes
      C1, C3 and C12.
- [ ] Claims 15, 16, 41–60 each mapped to a test in the delivery check.
- [ ] `flock ~/.claude/handoffs/control2/gate.lock make check` green at every phase.

## Gates (every phase)

Run in order from the worktree; any non-zero exit is red.

1. `uv run pytest tests/reader/test_conformance_fixtures.py::TestSpanningConformance -q -p no:randomly`
   — the carried sprint-2 gate as a test: the spanning fixture passes every check
   `validate` returns (phase 1: the fifteen then returned; from phase 2: all
   nineteen, and the id tuple is asserted).
2. `test -z "$(grep -n '^conformance:' tests/port_ledger.yaml)"` — the conformance
   ledger area is gone (holds from phase 1 on).
3. `flock ~/.claude/handoffs/control2/gate.lock make check` — lint, mypy strict
   over `src`, the whole suite with the ledger in force (exactly CI's job).

**Read the gate before any commit:** make's own exit code (never a trailing
`echo`'s) and pytest's final summary line. Non-zero exit, any XPASS(strict), a
stale-id collection error, or a failed/error count is red; nothing commits on
red, fixes included; a fix commits only after a fresh gate on the fixed tree.
Record the summary line in the phase report. Every heavy run (full `make check`,
full `uv run pytest`) under the gate lock; run it with `run_in_background` (the
lock can be held 10+ minutes by composite). Targeted pytest of a few files
needs no lock.

**Ledger rule for this sprint.** A ledgered test outside the area being ported
that starts passing (XPASS strict) because of this sprint — likely candidates:
`tests/corrupters/test_engine.py`, `tests/test_cli_corrupt.py`,
`tests/integration/test_corrupt_source.py`, `tests/corrupters/test_agreement.py`,
`tests/recipes/test_corrupt_recipes.py`, `tests/test_cli_stream.py`, once the
spanning fixture passes the corrupter's source gate — is un-ledgered only after
reading it: if its assertions state the format-15 contract it is un-ledgered
as-is; if it asserts a deleted rule it is rewritten or deleted (never
un-ledgered as-is). Each is named in the phase report. No entry is added except
the five moved by Decision 4.

## Agent-prompt traps (include in every implementer/fixer prompt)

- Never write a bare base-format version literal in a test or source file;
  compare against `SUPPORTED_BASE_FORMAT_VERSION` or `UNSUPPORTED_VERSION_SENTINEL`.
  `test_version_literal_hygiene` refuses it.
- `rm`: a literal path typed out, or `"${VAR:?}"` of a variable set in the same
  command; never a command substitution, a path read from a file, or chained
  after another command.
- cclsp first for named symbols (the grep hook blocks symbol-shaped grep over `.py`).
- Do not push, merge or tag. Never touch `~/projects/fabulexa_composite` or
  `~/projects/leos_claude_starter`.

## Decisions

1. **Three phases: changed checks, new checks, carriage.** The changed checks
   (C1, C3–C7, C9, C11, C13, C15) land first so the spanning fixture passes
   `validate` at phase 1's end (the carried gate goes in at once); the new checks
   (C12, C17–C20) read the same fixture and extend it; carriage needs C12 for
   claim 59, so it is last.
2. **Negative variants are `Defect`s of the spanning fixture**, held as data in a
   new `tests/reader/_spanning_variants.py` (defect + the clause it breaks + the
   exact failing-check set), built by `build_all_fixtures` and judged by one
   parametrized test (claim 16). Legacy positional negative builders are deleted,
   not migrated; their checks are re-stated against the new clauses.
3. **The spanning fixture is extended, not forked**: an `engine__decision` kind
   (any-kind `subject`, `lifecycle`, `run`) with one row, `roles__bound` /
   `roles__output` rows, and `engine__queue.prop__serves` with an `elem__eligible`
   element column carrying `ids_of_kind_in` — the only way C17's `ids_of_kind_in`
   clause and C18's role/decision clauses get live input (pending-doc fix 1).
4. **`TestHistorySeries` (5 conformance entries) moves to
   `tests/corrupters/test_history_series_fixture.py`, ledgered under `corrupters`.**
   It checks the `history_series` fixture whose only consumers are corrupters and
   recipes tests; that fixture's format-15 design is the corrupters port's
   (porting it now would guess that port's needs). `build_history_series` and
   `build_membership_intervals` stay where they are, out of `build_all_fixtures`.
   The pending doc now states why (pending-doc fix 3).
5. **`tests/test_cli.py`'s `validate` tests are ported in phase 1** (cli area):
   it imports two deleted legacy builders, so it must change to stay importable,
   and its conforming-emit test passes once phase 1 lands.
6. **`tests/corrupters/test_base_writer.py` is ported onto the builder in phase 3**
   (22 corrupters entries removed): its subject is the base-emit writer, which the
   doc assigns to this design, not the corrupters port. Claim 59's test materializes
   through `corrupters.engine._materialize_state` (the engine's own path).
7. **Observation 3.1:** the carriage change touches `build_truncated_records_sql`
   only; the two ledgered `TestBuildTruncatedSidecar` slice-only tests are not
   touched and stay ledgered for the derivations port.
8. **C13's genesis clause stays exhaustive** (the contract samples up to 10; the
   doc's posture is exhaustive where the contract samples). C17–C20 exhaustive per
   the contract.
9. **New checks live in `reader/conformance.py`** beside the others (one module,
   existing private `_check_cNN` pattern); no new module.

## Contracts

### Conformance (`src/fabulexa_forge/reader/conformance.py`)

Public signatures are unchanged in form; their docstrings follow the doc
§ Interface Contracts → Conformance. Every check: never raises on a conformance
failure; deterministic messages; a data-reading check probes the catalog and turns
a sidecar-named object missing from the catalog into a recorded skip (C2 fails it),
except C9's `records__<type>` existence, which fails C9.

```python
def validate(emit: Emit) -> ConformanceReport:
    """
    Run the vendored conformance procedure against an open emit.

    Args:
        emit: An emit opened by `open_emit`.

    Returns:
        A report of nineteen CheckResults, C1 to C13 then C15 to C20.

    Raises:
        RunDatabaseError: The DuckDB file cannot be queried.
    """

def run_check(emit: Emit, check_id: str) -> CheckResult:
    """
    Run one named check, self-contained.

    Args:
        emit: An open emit.
        check_id: One of "C1".."C13", "C15".."C20".

    Returns:
        That check's result.

    Raises:
        ValueError: `check_id` is not a defined check ("C14" included).
        RunDatabaseError: The DuckDB file cannot be queried.
    """
```

Changed checks (phase 1) — each `(emit: Emit) -> CheckResult`, behavior per the
doc's § Conformance table and the contract's clause text:

```python
def _check_c1(emit: Emit) -> CheckResult:
    """base.json validates against the unmodified vendored schema. An unknown
    top-level member validates and records no skip (the carve-out is deleted)."""

def _check_c3(emit: Emit) -> CheckResult:
    """history exists; no firings; no name keys both `types` and `engine_kinds`;
    every records/membership entry's record_kind is a kind and its engine_owned
    equals membership of engine_kinds; name composition; every kind has
    records__<kind> and exactly its registry `collections` as membership tables;
    every `references` / `references_kinds` entry is a kind; a
    `references_kind_column` names `ref_kind__<n>`, the next column; an
    `ids_of_kind_in` names a column of the owning kind's records table. One
    message per violation, naming table, column and clause."""

def _check_c4(emit: Emit) -> CheckResult:
    """history columns 1-6 exactly; every membership table begins (fork_path
    VARCHAR, record_id VARCHAR, joined_sim_time BIGINT, left_sim_time BIGINT,
    join_index BIGINT)."""

def _check_c5(emit: Emit) -> CheckResult:
    """records prefix: (fork_path, record_id), optional presentation_id at 3, the
    lifecycle prefix, then record_index BIGINT, origin VARCHAR, origin_number
    BIGINT; then prop__<n> columns, each followed by ref_kind__<n> VARCHAR then
    ref_index__<n> BIGINT when its entry carries references_kind_column, an
    optional ref_index__<n> BIGINT otherwise; no created_by_* / deactivated_by_*
    column. Messages name table, position and column."""

def _check_c6(emit: Emit) -> CheckResult:
    """Exhaustive round-trip; a tracked any-kind reference compares
    history.value against ref_kind__<n> || ':' || prop__<n> as text."""

def _check_c7(emit: Emit) -> CheckResult:
    """deactivated_at NULL iff active; (prop__<n>, ref_index__<n>) together per
    fixed reference with a sibling; (prop__<n>, ref_kind__<n>, ref_index__<n>)
    together per any-kind reference; member reference pairs together."""

def _check_c9(emit: Emit) -> CheckResult:
    """Per pinned (type, label, id): records__<type> exists (absence fails); at
    most one row on the branch carries the id; a row that does has
    created_sim_time <= slice_at. Zero rows conforms."""

def _check_c11(emit: Emit) -> CheckResult:
    """Forward: every (kind, property) in history maps to a records table of
    that kind and a prop__ column flagged history_tracked true — a history kind
    with no records table fails. Converse unchanged. No skip guard."""

def _check_c13(emit: Emit) -> CheckResult:
    """Pairing, enum and implications on every records prop__ column; neither
    temporal attribute on origin, origin_number, ref_kind__<n>, ref_index__<n> or
    membership join_index; the genesis row for every record of every tracked
    column (exhaustive). No skip guard."""

def _check_c15(emit: Emit) -> CheckResult:
    """surface == "published"; no projection; no rule_docs; every engine_kinds
    entry machinery false; no column entry carries hidden."""
```

New checks (phase 2):

```python
def _check_c12(emit: Emit) -> CheckResult:
    """The vendored registry-consistency procedure, from the sidecar alone:
    per type — role in {dimension, fact}; records__<T> exists; per lifecycle L,
    lifecycles[L].subject == T and the state/run/entered columns exist with
    engine_written lifecycle_state / lifecycle_run / lifecycle_entered; origin
    positions are 0..n-1 each once; each linked origin's parent is a type, its
    link column references the parent, and prop__/ref_index__<link> carry
    engine_written parent_link; the capacity__ (units) or booking__ (booking)
    block with its engine_written; `collections` equals, in order, roles__bound,
    roles__output (lifecycles), capacity__holders (units), booking__free_list,
    booking__supply_modulations (booking), presence__claims (an occupying
    state), each membership entry carrying its engine_written; no other column
    carries engine_written and every `__` property is one of those. Per
    lifecycle — subject is a type listing it; initial_state is a state; state
    names distinct; deactivates_record present exactly on terminal states;
    enum_domains[subject]["state__<L>"] lists exactly the states in order. Per
    engine kind — no table or column carries engine_written. The
    role-null-iff-machinery clause is not run (doc § Conformance, C12 row)."""

def _check_c17(emit: Emit) -> CheckResult:
    """Exhaustive reference resolution: every non-NULL fixed or any-kind
    reference resolves to exactly one row of its target records table on the
    same fork_path, whatever `active`; where the column has a ref_index__<n>
    sibling, that row's record_index equals it; an any-kind row's ref_kind__<n>
    is in references_kinds; every id of an ids_of_kind_in element resolves in
    the table its owning row names; every member__<f>__kind value is in its
    references_kinds. Messages name table, column, record_id and reason."""

def _check_c18(emit: Emit) -> CheckResult:
    """The vendored lifecycle procedure: per type and lifecycle — run >= 0,
    state and entered NULL exactly when run == 0, a non-NULL state is a state of
    L; every non-NULL history state__<L> value is a state of L;
    roles__bound / roles__output rows: elem__lifecycle in the owner type's
    lifecycles and 1 <= elem__run <= the owner row's run__<elem__lifecycle>;
    every engine__decision row and every engine__waiter row with non-NULL
    prop__lifecycle per the doc's four-row table (subject not a type; subject
    row absent; lifecycle not run by subject; run bound). A sidecar entry for
    either engine table lacking prop__lifecycle, prop__run, prop__subject or
    ref_kind__subject fails naming table and column. Absent engine tables pass
    with no skip."""

def _check_c19(emit: Emit) -> CheckResult:
    """Per type row: origin is a key of the type's origins; each link column
    non-NULL exactly on its declaring entry's rows; origin_number NULL exactly on
    listed rows; (origin, origin_number[, link]) unique per entry on the branch.
    Every engine-owned row carries origin == "engine"."""

def _check_c20(emit: Emit) -> CheckResult:
    """Per membership table, fork_path and owning record_id: join_index is
    0..n-1 with no gap or repeat, and joined_sim_time does not decrease as
    join_index rises."""
```

### Test infrastructure (`tests/reader/`)

```python
# tests/reader/_spanning_variants.py — imports only _support.sidecar_builder and duckdb
@dataclass(frozen=True)
class SpanningVariant:
    """One negative variant of the spanning fixture.

    Attributes:
        defect: The named Defect (its `name` is the variant's name, `c<N>_<clause>`).
        clause: The contract clause it breaks, in words (for messages).
        fails: Exactly the check ids `validate` fails on it — the broken check,
            plus a second only where the contract couples them (docstring
            on the variant's builder says which and why; a schema-breaking
            defect includes "C1").
    """

SPANNING_VARIANTS: tuple[SpanningVariant, ...]
"""Every negative variant, in check order."""

# tests/reader/_fixtures_build.py
def build_spanning_variant(dest: Path, variant: SpanningVariant) -> None:
    """Write the spanning fixture's declarations and rows into dest with the
    variant's defect applied (sidecar transform before writing, database
    transform after). A defect that changes row counts updates the sidecar's
    `rows` so only its named clause breaks."""

def build_all_fixtures(root: Path) -> dict[str, Path]:
    """Build the spanning fixture ("spanning") and every SPANNING_VARIANTS entry
    (by defect name) into subdirectories of root; return name -> path."""
```

### Carriage

```python
# src/fabulexa_forge/corrupters/base_writer.py
def _build_table_entry(table_name: str, working_table: WorkingTable, written: _WrittenTable) -> dict[str, object]:
    """As today, plus: the table entry renders `engine_owned` and
    `engine_written` from the TableSpec, and each column entry renders
    `engine_written`, `references_kinds` (its sorted list), `references_kind_column`
    and `ids_of_kind_in` from the ColumnSpec — each only when not None. A
    schema_drift-renamed/retyped column carries them as it carries its other
    attributes."""

# src/fabulexa_forge/derivations/truncated_tape.py
def build_truncated_records_sql(sidecar: Sidecar, fork_path: str, kind: str, at_sim_time: int) -> str:
    """As today, plus: `origin` and `origin_number` are projected verbatim beside
    fork_path, record_id and record_index (set once at creation, so a kept row
    holds at T its value at the slice)."""
```

## Phases

### Phase 1: Changed checks pass the spanning fixture
**Delivers:** C1, C3, C4, C5, C6, C7, C9, C11, C13, C15 to the vendored procedure;
the spanning fixture extended (Decision 3) and passing `validate`; the legacy
negative builders replaced by `SPANNING_VARIANTS` for these checks; the three
conformance test files and `tests/test_cli.py`'s validate tests rewritten on the
new fixtures; the conformance ledger area emptied.
**Demo:** builds the spanning fixture and the phase's variants in a temp dir,
prints each one's failing-check set beside its expectation, asserts spanning is
`ok`.
**Contracts:** `_check_c1/3/4/5/6/7/9/11/13/15`, `SpanningVariant`,
`SPANNING_VARIANTS`, `build_spanning_variant`, `build_all_fixtures`.
**Steps:** `source (fixtures) → source (checks) → author (structural) → author (data) → author (fixtures + cli + ledger)`

**Files:**
| Action | File |
|--------|------|
| Modify | `tests/reader/_fixtures_build.py` |
| Create | `tests/reader/_spanning_variants.py` |
| Modify | `src/fabulexa_forge/reader/conformance.py` |
| Modify | `tests/reader/test_conformance_structural.py` |
| Modify | `tests/reader/test_conformance_data.py` |
| Modify | `tests/reader/test_conformance_fixtures.py` |
| Create | `tests/corrupters/test_history_series_fixture.py` |
| Modify | `tests/test_cli.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/conformance-c1-c20/demos/phase_1_changed_checks.py` |

**Step detail.**
- *source (fixtures):* extend `build_spanning` per Decision 3 — `engine__decision`
  (`prop__lifecycle` VARCHAR, `prop__run` BIGINT, any-kind `subject` over
  `("patient", "ward")`, all constant/untracked) with one row (subject a03,
  lifecycle care, run 2, origin `engine`); a `roles__bound` row on a03
  (care, run 2) and a `roles__output` row on a02 (care, run 1);
  `engine__queue.prop__serves` = "ward" on both rows and a waiters element
  `elem__eligible` (`ids_of_kind_in: "prop__serves"`, `references_kinds: ["ward"]`)
  holding "b01"; `enum_domains` for `engine__queue.serves` and
  `engine__decision.lifecycle`. Update the `build_spanning` docstring. Delete
  every legacy negative builder and the private helpers only they used; keep
  `build_history_series`, `build_membership_intervals` and their helpers (out of
  `build_all_fixtures`). Create `_spanning_variants.py` with the phase-1 variants
  (list below), `build_spanning_variant`, `build_all_fixtures`. Create the demo.
- *source (checks):* the ten changed checks; `CheckResult` / module docstrings
  name the checks `validate` returns.
- *author (structural):* rewrite `test_conformance_structural.py` for C1, C2,
  C3, C4, C5, C8, C13 (structural), C15, `run_check`, `validate` on the spanning
  fixture and its variants; keep the passing classes (`TestLoadVendoredSchema`,
  `TestCheckResult`, `TestConformanceReport`, `TestC5PresentationId`,
  `TestC5DuplicatedRoleColumnInPropertyBlock`, `TestC13Structural`), adapting
  only what the new C5/C13 require. Remove the file's ledger entries.
- *author (data):* rewrite `test_conformance_data.py` for C6, C7, C9, C10, C11,
  C13 (genesis), C16 and the catalog-probe rule; keep the `to_csv_text` tests.
  Remove the file's ledger entries.
- *author (fixtures + cli + ledger):* rewrite `test_conformance_fixtures.py`:
  `TestSpanningConformance::test_spanning_passes_every_check` (gate),
  `TestVariants::test_variant_fails_exactly_its_checks` parametrized over
  `SPANNING_VARIANTS`, `test_variant_opens` (each variant opens — the reader's
  posture). Move `TestHistorySeries` to `tests/corrupters/test_history_series_fixture.py`
  calling `build_history_series` directly; ledger its 5 ids under `corrupters`.
  Port `tests/test_cli.py`'s validate tests to the spanning fixture, variants and
  the `Defect`-built wrong-version emit (`tests/reader/test_fixtures.py::TestWrongVersion`
  shows the form); remove its cli entries. Delete the `conformance:` key. Then
  apply the § Gates ledger rule to any XPASS.

**Phase-1 variants** (names are the defect names; `fails` is the expected set —
where a set is uncertain from the contract, the implementer adjusts related rows
so only the named clause breaks, or states the coupling with its reason):
`c1_registry_entry_unknown_member` {C1}; `c2_phantom_column` {C2};
`c2_row_count` {C2}; `c3_name_in_both_registries` (C1 if the schema refuses the
name); `c3_record_kind_not_a_kind`; `c3_engine_owned_mismatch`;
`c3_kind_without_records_table` (a declared type with no tables);
`c3_membership_not_collections` (a collection's table dropped);
`c3_references_not_a_kind`; `c3_references_kinds_not_a_kind`;
`c3_references_kind_column_not_next`; `c3_ids_of_kind_in_unknown_column` — each
{C3} unless schema-coupled; `c4_history_column_type` {C4};
`c4_membership_without_join_index` {C4}; `c5_missing_origin`;
`c5_origin_misplaced`; `c5_missing_record_index`; `c5_any_kind_identity_out_of_order`;
`c5_ref_index_without_reference`; `c5_ref_index_wrong_type`; `c5_created_by_column`
— each {C5}; `c6_any_kind_history_mismatch` {C6}; `c6_fixed_history_mismatch` {C6};
`c7_any_kind_triple_partial` {C7}; `c7_fixed_pair_partial` {C7};
`c7_deactivated_at_while_active` {C7}; `c8_foreign_fork_path` {C8};
`c9_two_rows_for_pinned_id` {C9}; `c9_pinned_row_after_slice` {C9};
`c9_pinned_type_without_table` {C9}; `c11_history_kind_without_records_table` {C11};
`c11_tracked_series_emptied` {C11, C13} (contract: the creation seed couples them);
`c13_attribute_on_origin`, `c13_attribute_on_origin_number`,
`c13_attribute_on_ref_kind`, `c13_attribute_on_ref_index`,
`c13_attribute_on_join_index`, `c13_missing_genesis_row` — each {C13};
`c15_machinery_true` {C1, C15}; `c15_hidden_column` {C1, C15};
`c15_surface_not_published`, `c15_projection_block`, `c15_rule_docs_block` —
{C1, C15} where the schema refuses them.

**Tests (claims):**
- Claim 15 (phase-1 half): `TestSpanningConformance::test_spanning_passes_every_check`
  — `validate(spanning).ok`, every result passed, no message.
- Claim 16 (phase-1 variants): `TestVariants::test_variant_fails_exactly_its_checks`
  — the set of failed check ids equals `variant.fails`.
- Claim 42: C1 passes on spanning; an unknown top-level member validates with no
  skip; `c1_registry_entry_unknown_member` fails C1.
- Claim 43: one test per C3 clause variant, asserting the message names the clause's table/column.
- Claim 44: `c4_membership_without_join_index` fails C4 naming the table.
- Claim 45: C5 fails each variant above; message names the column and position.
- Claim 46: `c6_any_kind_history_mismatch` fails C6 naming kind/record/property;
  spanning's `engine__queue.head` (`"patient:a03"`) passes.
- Claim 47: both C7 triple and fixed-pair variants fail C7.
- Claim 48: spanning's `a0f` (no row) passes C9; two rows fail; a row after
  `slice_at` fails; a pinned type without table fails.
- Claim 49: `c11_history_kind_without_records_table` fails C11; C11 on an emit with
  no tracked column returns passed with no skip.
- Claim 51: the five attribute variants and the missing genesis row fail C13; no
  skip guard on an emit with no tracked column.
- Claim 52: `c15_machinery_true` and `c15_hidden_column` fail C15.
- Claim 57: a records table the sidecar names but the catalog lacks: C2 fails,
  each data check records a skip and does not raise; C9's missing table fails C9.
- `tests/test_cli.py`: `validate` exits 0 on spanning, non-zero on a variant,
  non-zero on the wrong-version emit, prints messages and skips.
- Existing: `tests/reader/test_fixtures.py` (spanning read-back, determinism)
  still passes with the extended fixture.

### Phase 2: New checks C12, C17–C20
**Delivers:** C12, C17, C18, C19, C20; `validate` returns nineteen results; their
variants; tests.
**Demo:** builds spanning and the phase's variants, prints the nineteen-check
report for spanning and each variant's failing set.
**Contracts:** `validate`, `run_check`, `_check_c12/17/18/19/20`; new
`SPANNING_VARIANTS` entries.
**Steps:** `source → author (structural) → author (data + fixtures)`

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/reader/conformance.py` |
| Modify | `tests/reader/_spanning_variants.py` |
| Modify | `tests/reader/test_conformance_structural.py` |
| Modify | `tests/reader/test_conformance_data.py` |
| Modify | `tests/reader/test_conformance_fixtures.py` |
| Create | `docs/sprints/conformance-c1-c20/demos/phase_2_new_checks.py` |

**Step detail.**
- *source:* the five checks; `_CHECKS` / recognized ids in order C1–C13, C15–C20;
  docstrings; phase-2 variants (below). Re-check every phase-1 variant's `fails`
  against the new checks: a variant newly failing a new check either gets
  related rows adjusted or its `fails` gains the coupled check with the reason.
  Create the demo.
- *author (structural):* C12 tests; `TestValidate` order test (claim 41).
- *author (data + fixtures):* C17–C20 tests; `TestSpanningConformance::test_report_spans_c1_to_c20`.

**Phase-2 variants:** C12 — `c12_role_out_of_enum` (+C1 if the schema enum
refuses it), `c12_lifecycle_column_missing` (+C18: its column read fails, by the
contract), `c12_lifecycle_subject_mismatch`, `c12_origin_positions_not_dense`,
`c12_origin_parent_not_a_type`, `c12_link_references_wrong_kind`,
`c12_link_not_engine_written`, `c12_capacity_block_missing`,
`c12_collections_out_of_order`, `c12_collection_missing_engine_written`,
`c12_stray_engine_written`, `c12_author_property_with_double_underscore`,
`c12_initial_state_not_a_state`, `c12_duplicate_state_names`,
`c12_deactivates_record_on_non_terminal`, `c12_state_domain_out_of_order`,
`c12_engine_kind_engine_written`; C17 — `c17_fixed_reference_unresolved`,
`c17_ref_index_mismatch`, `c17_any_kind_kind_outside_set`,
`c17_ids_of_kind_in_unresolved`, `c17_member_kind_outside_set` (+C10 where the
member id then resolves nowhere); C18 — `c18_run_negative`,
`c18_state_set_with_run_zero`, `c18_entered_set_with_run_zero`,
`c18_state_not_a_state` (+C16, coupled by the contract's C16 note),
`c18_history_state_not_a_state`, `c18_role_lifecycle_not_run`,
`c18_role_run_out_of_bounds`, `c18_decision_subject_not_a_type`,
`c18_decision_subject_row_absent` (+C17, by intent),
`c18_decision_lifecycle_not_run` (+C16 while `engine__decision.lifecycle` has a
domain), `c18_decision_run_out_of_bounds`, `c18_decision_column_missing`;
C19 — `c19_unknown_origin`, `c19_link_null_on_declaring_entry`,
`c19_link_set_elsewhere`, `c19_origin_number_null_off_listed`,
`c19_origin_number_set_on_listed`, `c19_duplicate_origin_number`,
`c19_engine_row_origin_not_engine`; C20 — `c20_join_index_gap`,
`c20_join_index_repeat`, `c20_joined_time_decreases`.

**Tests (claims):**
- Claim 15: `TestSpanningConformance::test_report_spans_c1_to_c20` — ids are
  exactly C1..C13, C15..C20 and all pass.
- Claim 16: the parametrized variant test now covers every variant.
- Claim 41: `validate` returns nineteen results in that order; `run_check(emit, "C14")`
  raises `ValueError`; `run_check` result equals `validate`'s for each id.
- Claim 50: each C12 variant fails C12, message naming type/lifecycle/kind and clause.
- Claim 53: each C17 variant fails C17; an inactive target (spanning with b02
  deactivated consistently) resolves.
- Claim 54: each lifecycle clause fails C18; the four decision rows each fail with
  their reason (`"subject is not a type"`, `"subject row absent"`,
  `"lifecycle not run by subject"`, the run bound); the missing column fails naming
  table and column; the minimal emit (no engine tables) passes C18 with no skip.
- Claim 55: each C19 variant fails C19.
- Claim 56: each C20 variant fails C20.
- Claim 57 (new data checks): a sidecar-named table missing from the catalog makes
  C17–C20 record a skip and not raise.

### Phase 3: Attribute carriage
**Delivers:** the base-emit writer renders the new table and column attributes;
the truncated records relation carries `origin` / `origin_number`;
`test_base_writer.py` ported onto the builder.
**Demo:** spanning → working set → `write_base_emit`; prints C1/C3/C12 on the
output and the carried attributes; prints the truncated relation's origin columns
for `records__patient` at T=20.
**Contracts:** `_build_table_entry`, `build_truncated_records_sql`.
**Steps:** none (single implementer)

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/corrupters/base_writer.py` |
| Modify | `src/fabulexa_forge/derivations/truncated_tape.py` |
| Modify | `tests/corrupters/test_base_writer.py` |
| Modify | `tests/derivations/test_truncated_tape.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/conformance-c1-c20/demos/phase_3_carriage.py` |

**Tests (claims):**
- Claim 58: a table with `engine_owned` true/false and `engine_written`, and
  columns carrying each of the four column attributes, round-trip verbatim; a
  `None` member renders no key; `references_kinds` written in its sorted order; a
  `schema_drift`-renamed column keeps them. Port every existing
  `test_base_writer.py` test onto `write_emit` (intent preserved) and remove its
  22 `corrupters` ledger entries.
- Claim 59: `test_unchanged_names_and_types_pass_c1_c3_c12` — the spanning
  fixture through `_materialize_state` + `write_base_emit` passes C1, C3 and C12.
- Claim 60: `TestBuildTruncatedRecordsSqlOrigin` in `test_truncated_tape.py` — a
  builder emit (types only, listed and generated origins, no any-kind reference)
  truncated at T: `origin` / `origin_number` equal the physical values for every
  kept row, and the truncated sidecar's column list still agrees with the relation.
- The two ledgered `TestBuildTruncatedSidecar` slice-only tests stay ledgered (Decision 7).

## What Doesn't Change

- C2, C8, C10, C16 and `to_csv_text`: clauses unchanged (their tests move onto the
  new fixtures only).
- `CheckResult` / `ConformanceReport` shape: no class field added.
- The reader (`sidecar.py`, `emit.py`, taxonomy, presentation keys): read-only
  for this sprint; conformance reads its descriptors.
- `tests/_support/sidecar_builder.py`: unchanged; variants are `Defect`s over it.
- `build_history_series`, `build_membership_intervals` and their helpers: kept
  verbatim for the corrupters port.
- Corrupter operations, `corrupters/validate.py`, `corrupters/engine.py` (its
  source gate calls `validate` and picks up the new checks by itself), the defect
  manifest.
- `build_truncated_sidecar` and the `ref_kind__` / any-kind `ref_index__` folds
  (derivations port).
- Every exporter mode.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/reader/conformance.py` | C1, C3–C7, C9, C11, C13, C15 changed; C12, C17–C20 added; nineteen-check order |
| `src/fabulexa_forge/corrupters/base_writer.py` | renders engine_owned / engine_written / references_kinds / references_kind_column / ids_of_kind_in |
| `src/fabulexa_forge/derivations/truncated_tape.py` | origin / origin_number projected verbatim |
| `tests/reader/_fixtures_build.py` | spanning extended; legacy negative builders deleted; `build_spanning_variant`, `build_all_fixtures` over variants |
| `tests/reader/_spanning_variants.py` | new: `SpanningVariant`, `SPANNING_VARIANTS` |
| `tests/reader/test_conformance_structural.py` | rewritten on spanning + variants; C12, order tests |
| `tests/reader/test_conformance_data.py` | rewritten on spanning + variants; C17–C20 |
| `tests/reader/test_conformance_fixtures.py` | spanning gate test; parametrized variant test |
| `tests/corrupters/test_history_series_fixture.py` | new: `TestHistorySeries` moved here, ledgered under corrupters |
| `tests/test_cli.py` | validate tests on the new fixtures |
| `tests/corrupters/test_base_writer.py` | ported onto the builder; carriage + claim-59 tests |
| `tests/derivations/test_truncated_tape.py` | origin carriage test class |
| `tests/port_ledger.yaml` | conformance area removed; cli + writer entries removed; 5 moved entries |
| `docs/sprints/conformance-c1-c20/demos/phase_{1,2,3}_*.py` | phase demos |
