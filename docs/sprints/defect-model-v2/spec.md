# Sprint: defect-model-v2

Doc 6 sprint 2 of 5 (cut: `docs/sprints/corrupters-over-declared-types-cut.md`).
Design: `docs/architecture/pending/corrupters-over-declared-types.md`, cited as "the
doc". The doc is the WHY; read the decision named in each phase before implementing it.
Do not re-decide it. Sprint 1 (`corrupt-at-scale`, tag `base-format-15-23`) left a
scaled engine whose output is pinned by goldens; this sprint changes what `defects.json`
says, on purpose, and nothing else a corrupt run writes.

## Purpose

`corrupt` stops choosing impact per operation: every operation reports what it did
(acts), one resolver turns acts into impact check by check through oracles that mirror
`validate`, the manifest goes to version 2 (sidecar-read locators, `join_index`
membership keys, `contract-only` / `none` in place of `beyond-c1-c12`, C3 and C17 to
C20), and `corrupt` refuses to write a `defects.json` that would omit a check `validate`
fails. A student's answer key can then never miss a check the bundle fails, and an
author can corrupt engine kinds and membership tables, which today cannot write their
manifest.

## Scope

**Capabilities touched:**
- reader: C18 reads run values through `TRY_CAST(... AS BIGINT)`, so `validate` returns a
  verdict on a retyped run column instead of raising (Decision 26). No verdict on a
  conformant emit changes.
- corrupter manifest: version 2 (Decision 13): locator tables checked against the source
  sidecar (`KnownLocatorTable`, `RowRefCategoryMatchesTable` from the registry), the
  membership `RowRef` keyed `(fork_path, record_id, join_index)`, the Decision 7
  vocabulary, impacts ordered by check number then sentinel.
- corrupter impact: acts and drafts (Decision 4); one oracle per breakable check (C3, C6,
  C7, C9, C10, C11, C12, C13, C16, C17, C18, C19, C20) and the contract-rule oracle
  (R1 to R8); the resolver; all twelve operations on drafts (cut decision 2).
- corrupter engine: the self-check (Decision 5) and its `CorruptError`.
- corrupter config rules: the `prop__<kind>_type` drift exclusion deleted (Decision 17;
  Decision 10's engine-written and `ids_of_kind_in`-named columns are already
  drift-eligible in today's code).
- tests: the widened agreement harness (Decision 6); the 16 `_helpers` files onto
  declaration-backed sidecars, the empty-registry `sidecar()` deleted (Decision 20).

**Not included:** any-kind references as one edge, their eligibility and `null_cells`'
three-column write (Decision 11, sprint 3); `distort_intervals`' identity timelines
(Decision 16, sprint 3); the identity-column negative tests (Decision 12, sprint 3);
`history_series`' post-slice row and `membership_intervals` (sprint 3); `row_census` and
the `forge_corruption` marker (Decisions 18 and 25, sprint 4, cut decision 3); the fold,
the bed world's extensions, the recipe rewrite and the skill (sprint 5); the test-side
contract-rule checker run on the recipes (claims 7 and 8 on the recipes, sprint 5).

## Breaking Changes

- **`defects.json` version 2** (author- and consumer-visible; the doc's § The defect
  manifest, version 2 lists every field). `beyond-c1-c12` no longer exists.
- **`fabulexa-forge corrupt` exits 1** with `CorruptError` when the self-check finds a
  failing check no defect declares; `run.duckdb` and `base.json` are left in `out_dir`,
  `defects.json` is not written. The CLI already funnels `CorruptError` to exit 1; no
  CLI code changes.
- **`schema_drift` on an enum-domained `prop__*` column is accepted** (was refused as
  the `prop__<kind>_type` discriminator).
- **Recipe expectations.** The corrupt recipes that pass today assert version-1 impacts;
  their `expect.yaml` impact entries move to what the resolver declares (decision 11).
  Sprint 5 rewrites them for what they teach.
- Internal: `Corrupter.apply` returns `AppliedOperation` (drafts and the replaced
  tables' operation-start content) instead of `OperationOutcome`; the engine resolves
  impact and builds the outcome. `build_defect_manifest` takes the source's table
  registry. `operations/_impact.py` is renamed `operations/_units.py` and loses every
  impact rule; the operations' rule tables and their four series-key builders are
  deleted. The empty-registry `tests/corrupters/_helpers.sidecar()` is deleted.

`run.duckdb` and `base.json` stay byte-identical for every golden config (the doc names
no change to them in this sprint).

## Success Criteria

- [ ] Every golden's `run.jsonl` and `base.json` is byte-identical from the phase-1
      commit to the sprint end; `defects.json` changes only in phases 2 and 5, each diff
      classified by that phase's demo into the doc's named differences, none left over.
- [ ] `validate` returns on every engine-written run column retyped to VARCHAR and to
      DOUBLE (claim 57, reader half).
- [ ] Each oracle finds a failing subject exactly when `validate` fails its check on the
      conformance spanning variants and the passing fixture (claim 6), and issues the
      same statements for 1 and 1,000 drafts (claim 5).
- [ ] The claims of the cut's S2 row each map to a deciding test: 5, 6, 7 (agreement
      cases), 9 to 16, 18, 19, 20 (the S2 lines, decision 15), 21, 22, 28, 29 (key
      half), 30, 31, 32, 35, 53, 54, 57, 58.
- [ ] A corrupt run whose resolver omits a code exits `CorruptError` and writes no
      `defects.json` (claim 11).
- [ ] The port ledger loses the cut's 27 S2 entries (`test_engine.py` 11,
      `test_agreement.py` 16) and every entry phase 1 adds; no `beyond-c1-c12` under
      `src` or `examples` at sprint end.
- [ ] `tests/corrupters/_helpers.sidecar()` is gone; no corrupter test builds an
      empty-registry sidecar.
- [ ] On security-logs, `drop_1pct` and `every_op_1pct` each finish under 120 s and
      4 GiB with exit 0 (the self-check passing on real data), THP recorded.

## Contracts

Signatures and docstrings only. Where the doc's § Interface Contracts already states a
contract, it is binding as written there, with the fixes this sprint makes to the doc
(spec § Sprint decisions, pending-doc fixes). This section adds what the doc leaves
open.

### Reader (`src/fabulexa_forge/reader/conformance.py`)

No signature changes. C18's four clause functions (`_check_c18_lifecycle_rows`,
`_check_c18_roles`, `_check_c18_engine_rows`, and any other that compares a run value)
read every run value (`prop__run__<L>`, a roles `elem__run`, an `engine__decision` or
`engine__waiter` `prop__run`) through `TRY_CAST(<col> AS BIGINT)`. A non-NULL value that
does not cast fails C18 at that row with a message naming the row and the column; a
value that casts is checked as today. Every existing reader test passes unchanged.

### Impact types (`src/fabulexa_forge/corrupters/impact/drafts.py`, new)

```python
CheckCode = Literal["C3", "C6", "C7", "C9", "C10", "C11", "C12", "C13", "C16",
                    "C17", "C18", "C19", "C20"]
"""A conformance check a corrupter can break: the codes an oracle declares."""

Sentinel = Literal["contract-only", "none"]
"""A defect's impact when no check fires: a broken contract rule, or none."""
```

`CellAct`, `RowAddedAct`, `RowRemovedAct`, `ColumnAct`, `DefectAct`, `DefectDraft`,
`AppliedOperation` and `ResolutionScope` as the doc's § Corrupter runtime types and
§ Corrupter functions state them. `AppliedOperation.before` holds references to the
replaced tables' operation-start Arrow tables (Arrow tables are immutable and the state
replaces entries, so no copy is made).

```python
class CheckOracle(Protocol):
    code: CheckCode

    def declaring_drafts(self, scope: ResolutionScope) -> frozenset[int]:
        """The drafts that declare this check.

        As the doc states, plus: an oracle whose read set no act of scope.drafts
        reaches issues no statement and returns the empty set. Otherwise it issues a
        fixed number of statements on scope.state.connection, which may grow with the
        number of tables the acts touch and never with len(scope.drafts). The C3 and C12
        oracles read the post-operation WorkingTable specs (what the writer will write)
        and issue no statement.

        Args:
            scope: The operation's resolution scope.

        Returns:
            Indices into scope.drafts.
        """
```

### Touched subjects (`src/fabulexa_forge/corrupters/impact/touched.py`, new)

```python
def act_series(
    scope: ResolutionScope,
) -> "pyarrow.Table":
    """Every history series an act of scope.drafts touches, with the index of each
    draft that touches it: the one series-key builder of the corrupter (sprint 1's
    O-2.1; it replaces the four per-operation builders).

    A CellAct, RowAddedAct or RowRemovedAct on a records table of kind K touches series
    (K, <property>, record_id) for each prop__<property> column of the act's row that
    the table's spec marks history_tracked; on history it touches the row's own
    (kind, record_id, property). A ColumnAct on a tracked prop__ column touches every
    series of that (kind, property). Which of these the C6, C11 and C13 checks then read
    is each oracle's predicate, mirrored from validate; this function applies no other
    gate.

    Args:
        scope: The operation's resolution scope.

    Returns:
        Columns (draft, kind, record_id, property), one row per (draft, series); built
        in Arrow, never a Python object per population row.
    """
```

Other helpers in this module (rows, cells and identities touched, per check family)
are the implementer's, under the same rule: one builder per key shape.

### Oracles

`src/fabulexa_forge/corrupters/impact/oracles_history.py` (C6, C11, C13),
`oracles_rows.py` (C7, C9, C10, C16), `oracles_structural.py` (C3, C12),
`oracles_references.py` (C17, C18), `oracles_identity.py` (C19, C20): one class per
check implementing `CheckOracle`, each mirroring forge's `validate` for its check
(predicate, gates, skips, duplicate handling) restricted to the touched subjects, with
the doc's subject and read-set table (§ The impact model) and its two refinements (the
C6 anchor participant; a copy inherits). The C6, C11 and C13 oracles build on
`corrupters/mirrors.py`.

### Contract rules (`src/fabulexa_forge/corrupters/impact/contract_rules.py`, new)

`contract_rule_drafts(scope, candidates)` as the doc states, over R1 to R8 (the doc's
docstring said R1 to R7; fixed). Same statement rule as the oracles.

### Resolver (`src/fabulexa_forge/corrupters/impact/resolve.py`, new)

```python
CHECK_ORACLES: tuple[CheckOracle, ...]
"""One oracle per CheckCode, in check-number order."""


def resolve_impacts(scope: ResolutionScope, rule: str) -> tuple["DefectRecord", ...]:
    """Turn one operation's drafts into defect records, as the doc states.

    Args:
        scope: The operation's resolution scope.
        rule: The operation's rule label, stamped on every record.

    Returns:
        One DefectRecord per draft, in draft order: its check codes sorted by number
        when any oracle declared it, else ("contract-only",) when contract_rule_drafts
        returned it, else ("none",).
    """
```

(The doc's `resolve_impacts(scope)` gains `rule`: `DefectDraft` carries its rule, so the
argument is dropped if the implementer keeps `rule` on the draft. Either is acceptable;
record which.)

### Operations (`src/fabulexa_forge/corrupters/operations/__init__.py`)

`Corrupter.apply(state, operation, rule, rng, fork_path, sidecar) -> AppliedOperation`
as the doc states. Selection, draws, RNG order, rewrites, `units_selected` and
`units_affected` are unchanged; each defect's draft carries exactly the acts its
rewrite performed (an edge's co-written cells as separate `CellAct`s). No operation
names an impact code.

### Engine (`src/fabulexa_forge/corrupters/engine.py`)

`corrupt_emit` keeps its signature. After each `apply` it builds the
`ResolutionScope` (the applied operation's `before`, the state, the drafts, the source
sidecar, `fork_path`, the branch's `slice_at`), resolves, and builds the
`OperationOutcome` (`kind`, `tables`, the units, the resolved records). The order is the
doc's seven steps; the self-check (step 6) lands in phase 6.

### Manifest (`src/fabulexa_forge/corrupters/manifest.py`, `manifest_build.py`)

```python
ImpactCode = CheckCode | Sentinel   # phase 5; phase 2 keeps version 1's literal

DEFECT_MANIFEST_VERSION = 2          # phase 5


def build_defect_manifest(
    *,
    source: DefectSource,
    config_fingerprint: str,
    code_version: str,
    records: "Sequence[DefectRecord]",
    tables: "Mapping[str, RowCategory]",
) -> DefectManifest:
    """As the doc states (phase 2). `tables` maps each source sidecar table name to
    its RowRef category (`history` for the fixed table)."""
```

`normalize_impact` as the doc states (claim 12). `canonical_sort_key` compares impacts
as sequences: check codes by number, then sentinels, `contract-only` before `none`.
`IDENTIFIER_PATTERN` stays for `defect_class` only.

### Self-check (`src/fabulexa_forge/corrupters/self_check.py`, new)

`check_output_against_manifest(out_dir, manifest)` as the doc states. Message:
`corrupted emit fails <codes> but defects.json would not declare them; this is a forge
defect (run.duckdb and base.json were written to <out_dir>, defects.json was not)`, the
codes in check-number order.

### Test helper (`tests/corrupters/_helpers.py`)

```python
def declared_sidecar(
    dest: "Path",
    *,
    types: "Sequence[TypeDecl]",
    lifecycles: "Sequence[LifecycleDecl]",
    engine_kinds: "Sequence[EngineKindDecl]",
    extra: "Mapping[str, object] | None",
) -> Sidecar:
    """A declaration-backed Sidecar: writes an emit with no rows through
    `_support.sidecar_builder.write_emit` into `dest` and parses its base.json with
    `Sidecar.from_raw`, so registries, engine-written columns and reference
    declarations come from the one fixture authority (decision 10).

    Args:
        dest: An empty directory the emit is written into.
        types: The declared types.
        lifecycles: The declared lifecycles.
        engine_kinds: The engine kinds.
        extra: Further top-level blocks (pinned_ids, enum_domains), or None.

    Returns:
        The parsed Sidecar.
    """
```

## Phases

Every phase: pre-commit on the touched files; the gate named in the phase, run in
shuffled order (pytest-randomly's default; never `-p no:randomly`); a review that lists
each file of the diff it read and cites, for each claim of the phase, the deciding test
by file and line (an approval without that list is re-run, not counted). Report gate
minutes in the phase note. Every agent prompt carries the RULES traps: never a bare
base-format version literal in a test or source file (compare against
`SUPPORTED_BASE_FORMAT_VERSION`); read pytest's summary line, not a trailing echo; a
DuckDB cursor does not inherit its connection's time zone; `rm` only on a literal path
or `"${VAR:?}"` set in the same command, never a command substitution or a chained
`rm`; single tests and one-off scripts under `timeout 300`; full `make check` only
through `~/.claude/handoffs/control2/gate make check`; every real-emit run only through
`~/.claude/handoffs/control2/gate --exclusive`; kill by PID, never `pkill -f`; navigate
Python symbols with cclsp (a hook blocks symbol-shaped grep over `.py`).

**The ledger rule.** Every phase runs the `corrupters`, in-scope `cli`, `integration`
and `recipes` ledger entries of the files it touched with `--runxfail` before it
commits; an entry that now passes is read, removed from `tests/port_ledger.yaml` and
named in the phase note. A strict XPASS in a gate is that rule firing, never a reason to
re-ledger.

**The golden rule.** `FORGE_REGENERATE_GOLDENS=1` is used only in phase 1 (the one new
case), phase 2 and phase 5. In every other phase a golden that changes is a defect in
the phase. In phases 2 and 5 every `run.jsonl` and `base.json` stays byte-identical,
and the phase demo classifies every `defects.json` difference against the golden tree at
the phase's start commit (`git show <start>:<path>`); an unclassified difference fails
the demo.

**The corrupter suites** (the floor, about 3.5 min at sprint 1's end):
`uv run pytest tests/corrupters tests/recipes/test_corrupt_recipes.py tests/test_cli_corrupt.py tests/integration/test_corrupt_source.py tests/integration/test_corrupt_base.py -q`.
`test_corrupt_base.py` joins sprint 1's floor: it runs `corrupt_emit`, so the manifest
change reaches it.

**For-fold note.** Each phase updates `~/.claude/handoffs/corrupters/for-fold/defect-model-v2.md`
with every change an author or consumer reads, before and after.

### Phase 1: Claims first, and the reader's C18 run cast

**Delivers:** Decision 26 in the reader. Then the end-to-end tests of every S2 claim
that today's API can state (run `corrupt_emit`, read `defects.json` and `validate`),
written from the doc before the code changes, each confirmed failing today and ledgered
(decision 2); claim 19 and the class-targeted engine test re-expected for Decision 9
(today's behaviour); a golden for sprint 1's fixed collide crash (decision 12).

**Demo:** Retypes `records__<T>.prop__run__<L>` to VARCHAR on a copy of the conformance
spanning fixture and runs `validate` (it raised `RunDatabaseError` before this phase):
the report shows C18 passing while every value casts, then failing at the one row the
demo makes non-numeric. Then lists the ledger entries phase 1 added, each with the
claim it decides, and runs them with `--runxfail` to show each fails today.

**Contracts:** Reader (C18).

**Steps:** `source (reader cast + its tests) → author (impact claims) → author (engine-written and drift claims, selection, config)`

- *Reader* (Decision 26): the cast; `tests/reader/test_conformance_run_cast.py` builds,
  in the test file, copies of the conformance spanning emit
  (`tests/reader/_fixtures_build.build_spanning`) with each engine-written run column
  (`prop__run__<L>`, the roles `elem__run`, `engine__decision.prop__run`) retyped to
  VARCHAR and to DOUBLE (DuckDB `ALTER TABLE` in `run.duckdb` and the column's type in
  `base.json`), and asserts `validate` returns a report on each; a VARCHAR retype whose
  values all cast passes C18; one value made non-numeric fails C18 at that row. Every
  existing reader test passes unchanged (no verdict on a conformant emit changes).
- *Impact claims* (`tests/corrupters/test_declared_impact.py`, new): one test per claim,
  asserting the declared impact the doc states and, where the claim says so,
  `validate`'s verdict: 9, 10, 13, 14, 15, 16, 18, 28 (the run half: a corruption of
  `membership__bed__capacity__holders` and of `records__engine__decision` writes its
  manifest), 29 (the key half: a membership locator's keys are `fork_path`,
  `record_id`, `join_index`), 31, 32, 53, 54, 58. Fixtures as the claims name them (the
  bed world `tests/recipes/_recipe_fixture.build_recipe_emit`, the conformance spanning
  fixture, the dimensional spanning fixture `tests/_support/spanning.write_spanning`,
  or a `write_emit` emit where the claim asks for one, such as claim 16's `required`
  column and claim 18's two-row owner).
- *Engine-written and drift claims* (`tests/corrupters/test_engine_written_targets.py`,
  new): claim 20's S2 lines (decision 15: the lifecycle `state`, `history.value`,
  `run` and `entered` lines, the capacity `units` and `retiring` lines, the roles,
  waiters, `prop__serves` and engine-row duplicate lines, and the never-NULL
  engine-written line), parametrized one id per line; claim 21 (Decision 10's four type
  drifts on the dimensional spanning fixture with exactly the listed codes; `prop__serves`
  rename on the conformance spanning fixture declaring C3 and no C17, `validate`
  reporting C17 skipped; a parent link stays drift-ineligible); claim 22; claim 57's
  corrupt halves (a VARCHAR retype whose values cast declares `contract-only`; a
  `mutate_cells` sentinel `n/a` on it then fails and declares C18; the doc's
  `typo` was fixed in place: it cannot change a one-digit run).
- *Selection and config*: claim 19 in `tests/corrupters/test_selection.py`;
  `test_engine.py::test_class_targeted_config_corrupts_every_resolved_table`
  re-expected to include `records__engine__queue` (Decision 9 says today's resolution is
  right; its ledger entry leaves); claim 35 in `tests/corrupters/test_validate_config.py`.
- *Golden*: add `cspan-shift-collide` (`shift_sim_time` collide on `history`, seed 2,
  `count: 5`) to `tests/corrupters/_golden_cases.py` and capture it on today's code,
  run level. On the pre-sprint-1 tree that config raised `TypeError` in
  `resolve_c6_anchor` (verified while planning); sprint 1 deleted it.
- *Ledger*: every new test that fails today goes into `tests/port_ledger.yaml` under
  `corrupters`, each confirmed failing with `--runxfail`; a new test that passes today is
  not ledgered (claims 19, 21's parent-link line and any other already true). Where a
  test shows the doc wrong against a fixture (a row id, a value), fix the doc in place,
  list the fix and keep the test true to the corrected doc.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/reader/conformance.py` |
| Create | `tests/reader/test_conformance_run_cast.py` |
| Create | `tests/corrupters/test_declared_impact.py` |
| Create | `tests/corrupters/test_engine_written_targets.py` |
| Modify | `tests/corrupters/test_selection.py` |
| Modify | `tests/corrupters/test_engine.py` |
| Modify | `tests/corrupters/test_validate_config.py` |
| Modify | `tests/corrupters/_golden_cases.py` |
| Create | `tests/corrupters/golden/cspan-shift-collide` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/defect-model-v2/demos/phase_1_claims_first.py` |

**Tests:**
- Each engine-written run column retyped to VARCHAR and to DOUBLE: `validate` returns.
- A retype whose values all cast passes C18; a non-casting value fails C18 at its row.
- Every existing `tests/reader` test passes unchanged.
- Each claim test listed above exists, fails today for the reason the claim names, and
  is ledgered.
- `cspan-shift-collide` matches its golden and is deterministic.

**Gate:** `~/.claude/handoffs/control2/gate make check` (shared surface: the reader;
about 13.5 min) and pre-commit.

### Phase 2: Locators from the sidecar

**Delivers:** Decision 13's locator half. `build_defect_manifest` takes the source
table registry; `KnownLocatorTable` and `RowRefCategoryMatchesTable` replace the name
parser; a membership `RowRef` is `(fork_path, record_id, join_index)`. Every corruption
of a membership table or an engine kind writes its manifest. The apply-level goldens
become run-level (cut decision 5). The 10 locator-bound `test_engine.py` entries are
re-pointed. The manifest version stays 1 until phase 5 (decision 4).

**Demo:** Corrupts `membership__bed__capacity__holders` and `records__engine__decision`
end to end and prints both locators. Then classifies the golden diff against the phase's
start commit: every `run.jsonl` and `base.json` identical; every former apply-level case
now run-level, its replaced tables equal to the old `tables.jsonl` and its defects equal
to the old `outcomes.json`'s up to the key change; every other `defects.json` difference
is a membership key `joined_sim_time` to `join_index`, the `defect_id` derived from it,
or the canonical position that follows. Exits non-zero on anything else.

**Contracts:** Manifest (`build_defect_manifest`, the membership `RowRef`).

**Steps:** `source → author (manifest tests, goldens) → migrate (fan-out, 1 file)`

- *Source*: `manifest.py` (membership prefix), `manifest_build.py` (registry rules,
  `_table_category` and `_check_well_formed_table_name` deleted), `engine.py` (passes
  `{name: category}` from the source sidecar, `fixed` as `history`),
  `operations/_impact.py` (`_ROW_REF_KEYS`). Regenerate
  `defect_manifest.schema.json` if the model's schema changed.
- *Author*: `test_manifest_build.py` (a locator naming an absent table is refused,
  claim 28's refusal half; a `RowRef` category differing from its table's is refused; a
  `__`-bearing table name is accepted); `test_manifest_models.py` (membership keys);
  goldens: drop the apply level from `_golden_cases.py` and `test_golden_output.py`,
  regenerate. Run the classifier (the demo) and keep its output in the phase note.
- *Migrate*: `test_engine.py`, the 10 entries that name format-13 tables: re-point each
  to the fixture whose shape it tests (the bed world for membership, the conformance
  spanning fixture for engine kinds, `history_series` for history), intent preserved. A
  test whose remaining failure is a version-1 impact assertion stays ledgered for
  phase 5, named.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/corrupters/manifest.py` |
| Modify | `src/fabulexa_forge/corrupters/manifest_build.py` |
| Modify | `src/fabulexa_forge/corrupters/engine.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/_impact.py` |
| Modify | `src/fabulexa_forge/corrupters/defect_manifest.schema.json` |
| Modify | `tests/corrupters/test_manifest_build.py` |
| Modify | `tests/corrupters/test_manifest_models.py` |
| Modify | `tests/corrupters/_golden_cases.py` |
| Modify | `tests/corrupters/test_golden_output.py` |
| Modify | `tests/corrupters/golden` |
| Modify | `tests/corrupters/test_engine.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/defect-model-v2/demos/phase_2_locators.py` |

**Tests:**
- `KnownLocatorTable` refuses a locator naming a table absent from the registry;
  `records__engine__decision` and `membership__bed__capacity__holders` are accepted.
- `RowRefCategoryMatchesTable` refuses a membership `RowRef` on a records table.
- A membership locator's keys are `fork_path`, `record_id`, `join_index` (claim 29 key
  half; phase 1's ledger entry leaves).
- Phase 1's claim-28 run test passes and leaves the ledger.
- Every golden passes; the classifier reports no unclassified difference.

**Gate:** the corrupter suites (about 3.5 min) and pre-commit.

### Phase 3: Acts, drafts and the oracles for today's checks

**Delivers:** The impact package's types, the touched-subject builders (one series-key
builder), and the oracles for C6, C7, C9, C10, C11, C13 and C16 with the doc's two
refinements (Decision 4). Not yet called by the engine; phase 5 wires them.

**Demo:** Builds the conformance spanning fixture's variants that fail C6, C7, C9, C10,
C11, C13 and C16 and the passing fixture, drives each oracle with a whole-emit draft set
(one `CellAct` per cell the check reads, before equal to after), and prints a table:
variant, `validate`'s verdict for the check, the oracle's verdict, equal. Then prints
each oracle's statement count at 1 and 1,000 drafts.

**Contracts:** Impact types, touched subjects, `CheckOracle` (seven oracles).

**Steps:** `source → author`

- *Source*: `impact/__init__.py`, `impact/drafts.py`, `impact/touched.py`,
  `impact/oracles_history.py`, `impact/oracles_rows.py`.
- *Author*: decision cases per oracle on small `write_emit` emits (a failing subject the
  acts reach declares; one they do not reach does not; the C6 anchor refinement: a
  frozen tail's non-anchor rows do not declare; the copy refinement: an exact copy of an
  already-broken row declares no row-local code; C9 fires on a second row of a pinned id
  and never on a deleted one, Decision 14); the differential test (claim 6) over
  `tests/reader/_spanning_variants` for each of the seven checks plus the passing
  fixture; the statement-count test (claim 5) through a recording connection proxy
  (`tests/corrupters/test_mirrors.py`'s pattern), 1 vs 1,000 drafts on a synthetic emit
  with one tracked kind, and zero statements when no act reaches the read set.

**Files:**
| Action | File |
|--------|------|
| Create | `src/fabulexa_forge/corrupters/impact/__init__.py` |
| Create | `src/fabulexa_forge/corrupters/impact/drafts.py` |
| Create | `src/fabulexa_forge/corrupters/impact/touched.py` |
| Create | `src/fabulexa_forge/corrupters/impact/oracles_history.py` |
| Create | `src/fabulexa_forge/corrupters/impact/oracles_rows.py` |
| Create | `tests/corrupters/impact/__init__.py` |
| Create | `tests/corrupters/impact/test_oracles_history.py` |
| Create | `tests/corrupters/impact/test_oracles_rows.py` |
| Create | `tests/corrupters/impact/test_oracle_differential.py` |
| Create | `tests/corrupters/impact/test_oracle_statements.py` |
| Create | `docs/sprints/defect-model-v2/demos/phase_3_oracles_today.py` |

**Tests:** as in the author step; every golden unchanged.

**Gate:** the corrupter suites (about 4 min) and pre-commit.

### Phase 4: The oracles for the new checks, and the contract rules

**Delivers:** Oracles for C3, C12, C17, C18, C19 and C20, and `contract_rule_drafts`
over R1 to R8 (Decisions 4, 7, 8, 10, 26).

**Demo:** As phase 3's for the six new checks (C3 and C12 on schema-drifted copies of the
spanning fixtures, since no conformance variant drifts a column the corrupter's way),
then one small emit per contract rule showing a candidate draft that breaks it returned
and one that does not.

**Contracts:** `CheckOracle` (six oracles), `contract_rule_drafts`.

**Steps:** `source → author`

- *Source*: `impact/oracles_structural.py`, `impact/oracles_references.py`,
  `impact/oracles_identity.py`, `impact/contract_rules.py`. C17's subjects include an
  `ids_of_kind_in` element (claim 53's waiter `elem__eligible`) and skip one whose
  governing column fails C3, as `validate` does; C18 reads run values through the same
  cast as the reader's phase-1 change.
- *Author*: decision cases per oracle and per rule (R1 to R8, each with a breaking and a
  non-breaking draft); the differential test and the statement-count test extended to
  the six oracles and to `contract_rule_drafts`.

**Files:**
| Action | File |
|--------|------|
| Create | `src/fabulexa_forge/corrupters/impact/oracles_structural.py` |
| Create | `src/fabulexa_forge/corrupters/impact/oracles_references.py` |
| Create | `src/fabulexa_forge/corrupters/impact/oracles_identity.py` |
| Create | `src/fabulexa_forge/corrupters/impact/contract_rules.py` |
| Create | `tests/corrupters/impact/test_oracles_structural.py` |
| Create | `tests/corrupters/impact/test_oracles_references.py` |
| Create | `tests/corrupters/impact/test_oracles_identity.py` |
| Create | `tests/corrupters/impact/test_contract_rules.py` |
| Modify | `tests/corrupters/impact/test_oracle_differential.py` |
| Modify | `tests/corrupters/impact/test_oracle_statements.py` |
| Create | `docs/sprints/defect-model-v2/demos/phase_4_oracles_new.py` |

**Tests:** as in the author step; every golden unchanged.

**Gate:** the corrupter suites (about 4.5 min) and pre-commit.

### Phase 5: Every operation on drafts; the resolver; manifest version 2

**Delivers:** The atomic switch (decision 1). `Corrupter.apply` returns
`AppliedOperation`; all twelve operations report drafts and lose their rule tables and
series-key builders; the engine resolves each operation through `CHECK_ORACLES` and
`contract_rule_drafts`; the vocabulary, `normalize_impact`'s numeric order, the
impact-sequence canonical order and `DEFECT_MANIFEST_VERSION = 2` land; the schema is
regenerated. Goldens move for the second and last time. The operations' test files
assert acts and move onto declaration-backed sidecars. The passing corrupt recipes'
expectations move to version 2.

**Demo:** Runs claim 15's two duplicates and claim 58's null on the bed world and prints
each defect's acts and its resolved impact (`contract-only`, C20, `contract-only`).
Then classifies the golden diff against the phase's start commit: every `run.jsonl` and
`base.json` identical; every `defects.json` difference is the version field, an impact
change in one of the doc's named categories (a sentinel split from `beyond-c1-c12`;
C17 to C20 or C3 now declared; C9 no longer declared on a deletion; C19 or C13 on a
phantom; C18 on an engine-written column), the `counts.by_impact` that follows, or a
canonical-order or `defect_id` swap that follows from the impact-sequence order. It
prints the count per category and exits non-zero on anything else.

**Contracts:** Operations, Engine, Resolver, Manifest (vocabulary and version),
`declared_sidecar`.

**Steps:** `source (protocol, engine, resolver, manifest, rename) → source (six cell and row operations) → source (six history, reference and interval operations) → author (declared_sidecar) → migrate (fan-out, 13 files) → author (manifest tests, goldens, recipe expectations, ledger)`

- *Source 1*: `git mv operations/_impact.py operations/_units.py` and rewrite every
  importer under `src` and `tests` (one mechanical change, nothing else in those files);
  `impact/resolve.py`; `operations/__init__.py` (the protocol); `state.py` (outcome
  built by the engine); `engine.py`; `manifest.py` (vocabulary, version) and
  `manifest_build.py` (order); the schema.
- *Source 2*: `null_cells`, `mutate_cells`, `duplicate_rows`, `delete_rows`,
  `insert_rows`, `schema_drift` onto drafts. Delete each rule table and helper that only
  chose impact (`null_cells._tracked_series`, `mutate_cells._cell_series`, the
  `_series_verdicts` pair and the like).
- *Source 3*: `dangle_reference`, `mispoint_reference`, `drop_events`, `freeze_series`,
  `shift_sim_time`, `distort_intervals` onto drafts; delete `dangle_reference`'s and
  `mispoint_reference`'s `_tracked_series` and every `_units.py` function left without
  a caller (`anchor_participant_impact`, `kind_has_tracked_genesis_property`,
  `enum_value_undeclared`, `series_key` if unused; check with `find_references`). Their
  semantics are unchanged (sprint 3 changes the reference and distort semantics).
- *Author*: `declared_sidecar` in `tests/corrupters/_helpers.py`.
- *Migrate (fan-out)*: each operation test file asserts its drafts' acts where it
  asserted impact, and builds its sidecar with `declared_sidecar` (no format-13 author
  collection, no `_type`-suffixed discriminator); `test_impact.py`'s tests of deleted
  impact helpers are removed, its tests of surviving `_units.py` helpers kept;
  `test_engine.py` reads resolved impacts where it read operation-chosen ones.
- *Author*: `test_manifest_models.py` (claim 12; claim 30: version 2 and the schema
  drift guard); `test_manifest_build.py` (impact-sequence order, the `{C6, C10}` versus
  `{C6}` swap the doc names); `tests/corrupters/impact/test_resolve.py` (codes sorted by
  number, a candidate no rule breaks declares `none`, one record per draft in draft
  order); goldens regenerated and classified; the `expect.yaml` of every corrupt recipe
  that passes today moved to the declared version-2 impacts, and
  `examples/recipes/corrupt/schema-drift-retype-and-drop/config.yaml`'s comment
  restated; the ledger rule (most phase-1 entries leave here, each named).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/corrupters/operations/_impact.py` (renamed `_units.py`) |
| Create | `src/fabulexa_forge/corrupters/impact/resolve.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/__init__.py` |
| Modify | `src/fabulexa_forge/corrupters/state.py` |
| Modify | `src/fabulexa_forge/corrupters/engine.py` |
| Modify | `src/fabulexa_forge/corrupters/manifest.py` |
| Modify | `src/fabulexa_forge/corrupters/manifest_build.py` |
| Modify | `src/fabulexa_forge/corrupters/defect_manifest.schema.json` |
| Modify | `src/fabulexa_forge/corrupters/mirrors.py` (its `_impact` import) |
| Modify | `src/fabulexa_forge/corrupters/operations/null_cells.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/mutate_cells.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/duplicate_rows.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/delete_rows.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/insert_rows.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/schema_drift.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/dangle_reference.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/mispoint_reference.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/drop_events.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/freeze_series.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/shift_sim_time.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/distort_intervals.py` |
| Modify | `tests/corrupters/_helpers.py` |
| Modify | `tests/corrupters/operations/test_null_cells.py` |
| Modify | `tests/corrupters/operations/test_mutate_cells.py` |
| Modify | `tests/corrupters/operations/test_duplicate_rows.py` |
| Modify | `tests/corrupters/operations/test_delete_rows.py` |
| Modify | `tests/corrupters/operations/test_insert_rows.py` |
| Modify | `tests/corrupters/operations/test_schema_drift.py` |
| Modify | `tests/corrupters/operations/test_dangle_reference.py` |
| Modify | `tests/corrupters/operations/test_mispoint_reference.py` |
| Modify | `tests/corrupters/operations/test_drop_events.py` |
| Modify | `tests/corrupters/operations/test_freeze_series.py` |
| Modify | `tests/corrupters/operations/test_shift_sim_time.py` |
| Modify | `tests/corrupters/operations/test_distort_intervals.py` |
| Modify | `tests/corrupters/operations/test_impact.py` |
| Modify | `tests/corrupters/test_engine.py` |
| Modify | `tests/corrupters/test_manifest_models.py` |
| Modify | `tests/corrupters/test_manifest_build.py` |
| Create | `tests/corrupters/impact/test_resolve.py` |
| Modify | `tests/corrupters/golden` |
| Modify | `examples/recipes/corrupt` (the passing recipes' `expect.yaml`; one `config.yaml` comment) |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/defect-model-v2/demos/phase_5_drafts_and_v2.py` |

(The rename's importer rewrite also touches `tests/corrupters/test_mirrors.py`,
`tests/corrupters/operations/test_pools.py`, `tests/corrupters/test_scale.py` and
`tests/corrupters/test_selection.py` by one import line each, as part of source 1.)

**Tests:**
- Each operation test asserts the acts its rewrite performed, on a declaration-backed
  sidecar.
- Claim 12: `ImpactCode` holds exactly the doc's fifteen entries; `normalize_impact`
  sorts `["C17", "C6", "C10"]` to `["C6", "C10", "C17"]`, rejects `["none", "C6"]` and
  `["none", "contract-only"]`.
- Claim 30: version 2; the checked-in schema equals the regenerated one.
- Every phase-1 claim test the resolver decides passes and leaves the ledger.
- Every corrupt recipe that passed at the phase's start passes.
- `run.jsonl` and `base.json` byte-identical for every golden; the classifier reports
  no unclassified `defects.json` difference.
- No `beyond-c1-c12` under `src` or `examples`.

**Gate:** the corrupter suites (about 4.5 min) and pre-commit.

### Phase 6: The self-check and the widened agreement harness

**Delivers:** Decision 5 (the self-check, step 6 of `corrupt_emit`) and Decision 6 (the
harness compares `validate`'s whole failing set; no structural check but C3 and C12 may
fail; containment on every agreement case). The 16 ledgered `test_agreement.py`
entries are re-pointed and leave the ledger. The docstrings the doc's § Text for the
fold lists in `cli.py`, `corrupters/__init__.py`, `engine.py` and `manifest.py` are
restated ("every break, structural or semantic, is declared").

**Demo:** Runs a config through a resolver double that drops C17 from one draft: the
run exits `CorruptError` naming C17, `run.duckdb` and `base.json` are in `out_dir`,
`defects.json` is not. Then runs the agreement matrix and prints, per case, `validate`'s
failing set and the declared union.

**Contracts:** Self-check; Engine (step 6).

**Steps:** `source → author`

- *Source*: `self_check.py`; `engine.py` (steps 5 to 7); the four docstrings.
- *Author*: claim 11 in `test_engine.py` (the resolver double through `monkeypatch` on
  the engine's resolver reference); `tests/recipes/_harness.py`'s comparison widened (the
  whole failing set; the C14/C15 comments removed; a structural code other than C3 and
  C12 fails the comparison); `test_agreement.py`'s 16 entries re-pointed (`records__actor`
  and `membership__actor__appointments` to the bed world's or a spanning fixture's
  tables of the same shape, chosen per case for what it tests), their expectations
  restated for version 2, and claim 7 (containment, and no structural code but C3 and
  C12) on every agreement case. The five distort entries stay ledgered for sprint 3.

**Files:**
| Action | File |
|--------|------|
| Create | `src/fabulexa_forge/corrupters/self_check.py` |
| Modify | `src/fabulexa_forge/corrupters/engine.py` |
| Modify | `src/fabulexa_forge/corrupters/__init__.py` |
| Modify | `src/fabulexa_forge/corrupters/manifest.py` |
| Modify | `src/fabulexa_forge/cli.py` |
| Modify | `tests/recipes/_harness.py` |
| Modify | `tests/corrupters/test_agreement.py` |
| Modify | `tests/corrupters/test_engine.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/defect-model-v2/demos/phase_6_self_check.py` |

**Tests:**
- Claim 11: the double run raises `CorruptError` naming C17; `run.duckdb` and
  `base.json` exist; `defects.json` does not.
- The self-check passes on every corrupt run in the corrupter suites (it runs on each).
- Claim 7 on every agreement case; the 16 entries pass and leave the ledger.
- Every corrupt recipe that passed at the phase's start passes under the widened
  harness.

**Gate:** the corrupter suites (about 5 min; each corrupt run now validates its output)
and pre-commit.

### Phase 7: Drift eligibility restated; the last empty-registry sidecars

**Delivers:** Decision 17 (`_is_enum_discriminator` deleted; claim 35's ledger entry
leaves). `test_validate_config.py`, `test_selection.py` and `test_scale.py` build their
sidecars with `declared_sidecar`; `sidecar()` is deleted with its last caller.

**Demo:** Validates a `schema_drift` rename of an enum-domained `prop__status` on the bed
world (accepted, was refused), runs it, and prints the declared impact (C11 and C13 if
tracked, `none` if not, per Decision 17).

**Contracts:** none new (`validate_corrupt_config` behaviour).

**Steps:** `source → migrate (fan-out, 3 files) → author`

- *Source*: `validate.py`.
- *Migrate*: the three files onto `declared_sidecar`, intent preserved; a test that
  asserted the `prop__<kind>_type` refusal is restated as acceptance.
- *Author*: delete `sidecar()` from `_helpers.py`; the ledger rule.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/corrupters/validate.py` |
| Modify | `tests/corrupters/test_validate_config.py` |
| Modify | `tests/corrupters/test_selection.py` |
| Modify | `tests/corrupters/test_scale.py` |
| Modify | `tests/corrupters/_helpers.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/defect-model-v2/demos/phase_7_drift_eligibility.py` |

**Tests:** claim 35; every migrated test passes; `find_references` on `sidecar` in
`_helpers.py` is empty before its deletion.

**Gate:** the corrupter suites (about 5 min) and pre-commit.

### Phase 8: Measured on security-logs

**Delivers:** No code change. The resolver and the self-check on real data, once
(decision 14): sprint 1's kit (`~/.claude/handoffs/corrupters/measure/`), self-test
first on the final code with its three mutants killed, then `drop_1pct.yaml` and
`every_op_1pct.yaml` each once through `run.sh` (which takes `gate --exclusive`
itself) at the default thread cap. Bounds: exit 0 (the self-check passes on real data),
under 120 s, under 4 GiB, THP recorded. No identity comparison: `defects.json` changes
by design and the goldens carry identity. If the self-test fails only on version-2
manifest content, adapt that check, re-kill its mutant, and record the change.

**Demo:** Prints the two `results.tsv` lines with sprint 1's beside them (wall, peak,
the ratio) and each run's `defects.json` `counts.by_impact`.

**Contracts:** none.

**Files:**
| Action | File |
|--------|------|
| Create | `docs/sprints/defect-model-v2/demos/phase_8_measured.py` |

**Tests:** none new; the kit's self-test.

**Gate:** the kit's self-test and the two runs, each once through
`~/.claude/handoffs/control2/gate --exclusive` (about 10 min with waits).

## What Doesn't Change

- Selection, draws, the RNG stream order, every rewrite, `units_selected` and
  `units_affected`: the goldens' `run.jsonl` pins them.
- `base.json` (no `row_census` recompute, no `forge_corruption` member: sprint 4).
- The `CorruptConfig` grammar; every business rule but Decision 17's; any-kind
  reference eligibility (sprint 3).
- The reference and interval operations' semantics (`dangle_reference`,
  `mispoint_reference`, `distort_intervals` keep today's rewrites; sprint 3).
- `corrupters/mirrors.py`'s predicates and their tests (the oracles build on them).
- `schema_drift`'s per-column cast statements (decision 8).
- The fixtures (`history_series`, `membership_intervals`, the bed world, the spanning
  fixtures, `tests/_support`): sprint 3 and sprint 5 change them.
- `validate` apart from C18's cast; no verdict on a conformant emit.
- The exporters.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/reader/conformance.py` | C18 reads run values through `TRY_CAST(... AS BIGINT)` |
| `src/fabulexa_forge/corrupters/impact/` (new package) | acts, drafts, touched subjects, thirteen oracles, contract rules, resolver |
| `src/fabulexa_forge/corrupters/self_check.py` (new) | the self-check |
| `src/fabulexa_forge/corrupters/manifest.py`, `manifest_build.py`, `defect_manifest.schema.json` | version 2: registry locators, `join_index`, vocabulary, order |
| `src/fabulexa_forge/corrupters/engine.py`, `state.py`, `operations/__init__.py` | the draft protocol, resolution per operation, the self-check step |
| `src/fabulexa_forge/corrupters/operations/*.py` (twelve) | drafts with acts; rule tables deleted |
| `src/fabulexa_forge/corrupters/operations/_impact.py` → `_units.py` | renamed; impact helpers deleted; membership `RowRef` keys |
| `src/fabulexa_forge/corrupters/validate.py` | `_is_enum_discriminator` deleted |
| `src/fabulexa_forge/corrupters/__init__.py`, `cli.py`, `mirrors.py` | docstrings; one import |
| `tests/reader/test_conformance_run_cast.py` (new) | Decision 26 |
| `tests/corrupters/test_declared_impact.py`, `test_engine_written_targets.py` (new) | the S2 claims end to end |
| `tests/corrupters/impact/` (new) | oracle, rule, differential, statement-count and resolver tests |
| `tests/corrupters/operations/*.py`, `_helpers.py` | acts; `declared_sidecar`; `sidecar()` deleted |
| `tests/corrupters/test_agreement.py`, `tests/recipes/_harness.py` | re-pointed; widened comparison |
| `tests/corrupters/_golden_cases.py`, `test_golden_output.py`, `golden/` | collide case; run level only; two classified moves |
| `tests/corrupters/test_engine.py`, `test_selection.py`, `test_validate_config.py`, `test_scale.py`, `test_manifest_*.py` | re-pointed and restated |
| `examples/recipes/corrupt/*/expect.yaml` | version-2 impacts for the recipes that pass today |
| `tests/port_ledger.yaml` | phase-1 entries in and out; the 27 S2 entries out |

## Sprint end

`~/.claude/handoffs/control2/gate make check` once on the final committed tree (the
port-ledger check and the acceptance gate; about 14 min); report anything it caught that
a phase gate missed, and every phase's gate minutes. The ledger holds 193 entries plus
any named move to sprint 3 (220, plus phase 1's additions, minus those additions, minus
the cut's 27). `git diff <phase-1 commit> -- tests/corrupters/golden` shows only the
phase 2 and phase 5 moves, each classified. No `beyond-c1-c12` under `src` or
`examples`; no `_is_enum_discriminator`; no `sidecar(` in `tests/corrupters/_helpers.py`.
The delivery check maps every claim of the cut's S2 row to its deciding test by file
and line, or lists it as a gap. The for-fold note names every change an author or
consumer reads. No GitHub CI (sprint branches get none); control runs the Kafka rig at
accept.

## Sprint decisions

1. **One atomic switch phase (5), with everything separable before it.** The draft
   protocol, the vocabulary and the twelve operations cannot be split without an
   adapter turning rule-table impacts into version-2 codes, which is the shim cut
   decision 2 rejects. Everything that can be green on its own goes first: the reader
   cast, the claim tests, the locators, both oracle halves (tested against `validate`
   directly, not through operations). Options: oracles inside the switch (lost: a phase
   that writes thirteen oracles and moves twelve operations does not fit one review);
   one phase per operation (lost: two protocols live at once). *Would change the call:*
   phase 5 overrunning by half; then its source 3 operations' test migration moves to a
   phase 5b on the same tree, the switch itself staying whole.
2. **The S2 claims are written first and ledgered (phase 1).** The claims that judge
   the switch are written from the doc by an author who has not seen the resolver, and
   the switch is reviewed against tests that predate it. Options: write them after the
   switch (lost: tests written beside the code they judge, anchored on it); no
   end-to-end claim tests, only oracle unit tests (lost: claims 9 to 22 are statements
   about runs). Cost: about 40 ledger entries in and out, each named. *Would change the
   call:* none.
3. **Goldens move twice, each move classified by a demo.** Phase 2 moves only membership
   keys and the apply-to-run conversion; phase 5 moves only the version and impacts. A
   reviewer reads two diffs, each with one cause and a classifier that fails on any
   difference outside the named categories; `run.jsonl` and `base.json` never move.
   Options: regenerate once at sprint end (lost: one diff mixing four causes, readable
   only by hand, and the membership cases would have no run-level golden through phases
   3 to 4); replace goldens by asserted impacts (lost: drops the byte pin on the
   output). *Would change the call:* none.
4. **Locators land before the vocabulary; the version bumps with the vocabulary.**
   The locator change is independent and green alone, and it lets every membership and
   engine-kind case become a run-level golden before the switch. The version field names
   the vocabulary and the schema together, so it moves once, in phase 5. Between phases 2
   and 5 the branch carries version-1 manifests with registry locators; nothing ships
   from there. *Would change the call:* a consumer reading the sprint branch mid-sprint
   (none; control merges at the end).
5. **`CheckCode` is its own type; `ImpactCode = CheckCode | Sentinel`.** An oracle never
   declares a sentinel, so typing its `code` as `ImpactCode` (the doc's text) admits a
   value it can never hold; the narrower type also lets phases 3 and 4 compile before the
   manifest's vocabulary changes. Fixed in the doc.
6. **The impact code lives in `corrupters/impact/`; `operations/_impact.py` becomes
   `_units.py`.** After the switch `_impact.py` holds populations, pools, draws and
   locators, and no impact rule; two modules named for impact would send a reader to the
   wrong one. Options: keep the name (lost: misleading for every later reader); fold the
   oracles into `mirrors.py` (lost: mirrors are predicates over keys, oracles are
   participation over drafts; one 2,000-line module). The rename is one mechanical step
   with its importers.
7. **One series-key builder (O13 item 1, sprint 1's O-2.1).** The four builders
   (`null_cells`, `dangle_reference` and `mispoint_reference`'s `_tracked_series`,
   `mutate_cells`' `_cell_series`) exist only to choose C6 per operation; the switch
   deletes them with the rule tables, and `impact/touched.act_series` builds series keys
   from acts once, gated only by `history_tracked`; round-trippability and every other
   condition are the C6 oracle's mirrored predicate. Options: unify the four in place
   (lost: they die in phase 5 anyway). *Would change the call:* none.
8. **`schema_drift` keeps one cast per retyped column (O13 item 2).** The cast is the
   rewrite, not impact resolution, so claim 5 (statements per oracle) does not reach
   it; the oracles resolve a drift's column acts in a fixed statement set whatever the
   column count. One cast per column reads only its column (DuckDB is columnar), and a
   failure names the column the author must fix; one multi-column statement would need a
   per-column fallback to say which cast failed. Options: one statement per table (lost:
   the error attribution, for a per-statement overhead sprint 1 never measured as
   significant). *Would change the call:* phase 8 or the real-emit check showing the
   casts a measurable share of a run.
9. **An oracle no act reaches issues no statement.** Claim 5 lets the count grow with
   tables touched; at zero it is zero. Thirteen oracles and the rules per operation on a
   903,617-row `history` would otherwise run every check after every operation. Added to
   the contract (not a doc fix: the doc is silent, not wrong).
10. **`declared_sidecar` writes through `write_emit` and parses with `Sidecar.from_raw`.**
    The one fixture authority derives registries, engine-written columns and reference
    declarations; a second derivation in `_helpers.py` would be a second reading of the
    contract. Options: a sidecar-only entry point in `tests/_support/sidecar_builder.py`
    (lost: a shared-surface change, a full `make check`, for milliseconds per test).
    *Would change the call:* the helper measurably slowing the corrupter suites.
11. **The corrupt recipes that pass today move their expectations to version 2 in phase
    5, not into the ledger.** Their impacts change by design; ledgering them would hide
    every corrupt-recipe regression until sprint 5 and enlarge sprint 5's list. Each moved
    entry is classified like the goldens. Sprint 5 still rewrites every recipe for what
    it teaches. *Would change the call:* none.
12. **Open item: `shift_sim_time` collide `TypeError` — fixed by sprint 1; regression
    golden this sprint.** Reproduced while planning on the pre-sprint-1 tree (252c159's
    `src`): `resolve_c6_anchor`'s Python tie-break compared a `str` with `None` on the
    conformance spanning fixture (seed 2, `count: 5`). Sprint 1 phase 5 deleted
    `resolve_c6_anchor`; on HEAD 160 collide configs (40 seeds, four amounts) run clean.
    Phase 1 adds the run-level golden `cspan-shift-collide`, and phase 3's C6
    differential covers a tied series with a NULL value.
13. **Open item: `distort_intervals` overlap golden — sprint 3
    (`references-timelines-intervals`).** No fixture has an overlap pair because
    `join_index` is read as an element field; a golden today would pin the behaviour
    Decision 16 changes. Sprint 3's claim 33 unit-test emit is where `overlap` first
    finds a pair, and its expectation is that golden.
14. **Phase 8 measures once on security-logs.** The resolver adds up to thirteen oracle
    statement sets per operation over the largest `history`, and the self-check is the
    first `validate` of a corrupted real output with a refusal attached; finding either
    over the 120 s bound or an undeclared real-data break at sprint 5's end would cost
    three sprints of rework. Sprint 1's self-tested kit is reused unchanged; the
    synthetic evidence is claim 5's statement counts and the kit's self-test mutants.
    Options: leave it to the post-sprint-5 check (lost: as above). *Would change the
    call:* none.
15. **Claim 20's lines split by the operation's semantics.** S2 decides the lines whose
    operation does not change in sprint 3: the lifecycle `state` (null, out-of-domain,
    resample), `history.value`, `run`, `entered` (null, mutate), capacity `units` and
    `retiring`, roles `elem__run`/`elem__lifecycle`, waiters `elem__eligible`,
    `prop__serves`, the engine-row duplicate, and the never-NULL engine-written null.
    Sprint 3 decides the reference lines: `capacity__queue` dangle and mispoint, the
    parent link's null, dangle and mispoint, and `engine__decision.prop__subject`'s
    dangle and null. Written into the cut.
16. **Where the 27 S2 ledger entries clear.** Measured while planning: 26 stop at config
    validation, not the locator (their configs name the format-13 tables `records__actor`
    and `membership__actor__appointments`, triage cause 2); one
    (`test_class_targeted_config_corrupts_every_resolved_table`) pools
    `records__engine__queue` (Decision 9). The class-targeted test clears in phase 1; the
    10 other `test_engine.py` entries are re-pointed in phase 2 and clear there or, if
    they assert a version-1 impact, in phase 5; the 16 `test_agreement.py` entries clear
    in phase 6. The cut's row is corrected.
17. **The phase floor adds `tests/integration/test_corrupt_base.py`.** It calls
    `corrupt_emit`, so phases 5 and 6 reach it; sprint 1's floor missed it.
