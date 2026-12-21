# Sprint: revendor-20

Forge reads base format 20. Plan `finish`, item C2, first part. Standard tier. Branch `revendor-20`, cut from
main `eab7af85`. Composite is frozen at tag `base-format-20-freeze-2` (`65e40fad5`; the contract is
the same, byte for byte, as at the first tag `base-format-20-freeze`, `a05360ac1`, which this was planned from).

The second part is [`format-20-examples`](../format-20-examples/spec.md): role names in `where` and `init`, what the pages say,
the published worlds. This part lands on main by itself; decision 1 says why.

## Purpose

An author with a format-20 bundle runs `validate`, `init`, `export`, `stream` and `corrupt` as before. `validate` runs the
contract's twenty-five checks. `defects.json` names every break by its check number, so a student who finds a duplicate with `validate`
and a grader with the answer key use one word for it: C23.

Input: `~/.claude/handoffs/findings-contract/forge-list.md`, the eight items of the contract-checks spec, and
`git diff base-format-19-freeze base-format-20-freeze -- docs/contract`. [`item-map.md`](item-map.md) maps every item to a phase or says why it needs none.

## Scope

**In:** the vendored contract; the reader; C21 to C26 and the new clauses of C3, C10, C12 and C18; the corrupter's
nine private rules as check codes; `defects.json` version 5; fixtures and goldens; the pages this makes false; loom's guide.

**Not in:** a config for Cascade (item C3); a dataset pack (F2); speed (H1), save a rise over 50 %; everything in part 2.

## Breaking changes

- Forge refuses format-19 emits.
- `TypeEntry.key` and `LifecycleEntry.key` go. No code reads them. The published entry is closed, so a bundle carrying one fails C1.
- `defects.json` is version 5: no `contract_rules`, no `contract-only`. `impact` is a set of check codes, or `none`.
- `corrupt` refuses more sources: see decision 5.
- Test support that loom builds its fixture with: `LifecycleDecl` and `TypeDecl` lose `key`, `LifecycleDecl` gains `roles`.

## What was measured before planning

- **The DuckDB NULL fault is real here and wider than reported.** On 1.3.2, after an UPDATE to NULL of a stored column, `IS NULL`
  finds no row and `IS NOT NULL` finds all of them; a partly emptied column of 300,000 rows missed 122,880 (one row group). `IS DISTINCT FROM`
  is wrong too. Equality and range filters, and the values read, were right in every case tried (40 files: automatic and four forced compressions, two types).
  `SET disabled_optimizers = 'filter_pushdown'` cures both. The setting reaches every cursor of the connection, and `RESET` restores it.
  Measured again in phase 2: the fault needs a run-length-encoded column (BIGINT or DOUBLE with long runs of different values, from about 40 rows; never text or a constant),
  emptied whole, and a NULL test DuckDB can push down as a plain filter. A test inside an OR is answered right.
- **`corrupt` cannot make such a file.** Its writer creates every table fresh from Arrow (`corrupters/base_writer.py`), and a fresh all-NULL
  column reads right. Only a bundle someone edits with UPDATE has it. The list's sentence that `null_cells` can make one does not hold.
- **Cost.** Composite's C21 to C26 on five format-19 emits: 0.3 to 1.3 s together; C26 at most 0.5 s (nhs). On Cascade, the largest emit
  (2.58 M history rows, 32,021 waits), C26 takes 0.42 s and all six 2.6 s. Pushdown off costs at most 0.11 s on the five,
  but 3.6 s on Cascade: 9.9 s
  becomes 13.4 s, of which C6 is 2.1 s and C13 1.2 s. The list's "within 0.2 s" does not hold there. C6 and C13 put no NULL test to a stored column.
- **Which published rows moved.** Composite's per-table goldens at the two tags, and a column-by-column comparison of the published emits of six worlds
  (saas-billing's was not made yet; its line rests on the golden): only invented personal
  and product text in retail and ride-sharing-marketplace (PR #188 reworded projection descriptions), and the `origin` text of
  saas-billing's credits. nhs, security-logs, ride-sharing and parent-child hold the same rows. So today's configs should run on the new emits unedited; no export was run on them here.
- **The suite against contract 20** (a throwaway clone with composite's checks added to `validate`): about 2,360 of the
  13,700 tests were run, in seven areas, and about 880 did not pass. They come from few roots: some forty small fixture worlds. By cause: role, holder and waiter tables
  without the columns C18 and C26 read (about 17 worlds); a `presentation_id` without a `presentation_keys` entry (8); a never-NULL engine column left NULL, mostly
  `capacity__queue` (7); `record_index` out of creation order (6); a row after the slice (3); an unmarked late NULL (2). Two need care: the pathway recipe world empties
  `patient.ward` and numbers p002 and p003 out of order, and the streaming golden world numbers its sensors s03 and s04 so.
  The rest of the suite was not run: the gate was taken. Expect more worlds of the same kinds, not new kinds.

## Contracts

Signatures and docstrings only. No parameter has a default.

### `reader/sidecar.py`

```python
@dataclass(frozen=True)
class RoleEntry:
    """One role a lifecycle's steps bind, as `lifecycles[<L>].roles[<name>]` carries it.

    Attributes:
        name: The role name, the `elem__role_name` value of its bindings.
        kind: The kind of the record it holds: a type's or an engine kind's name.
        collection: `roles__bound` or `roles__output`, the subject's collection
            that holds the bindings. Verbatim: a value outside the two is C1's.
    """

    name: str
    kind: str
    collection: str


@dataclass(frozen=True)
class LifecycleEntry:
    """As today without `key`, plus:

    Attributes:
        roles: Role name -> entry, in the sidecar's key order; empty for a
            lifecycle that binds none. A floor member: it must be present.
    """

    roles: Mapping[str, RoleEntry]


@dataclass(frozen=True)
class ColumnSpec:
    """As today, plus `may_be_emptied`: True when a `history` row of the property
    after a series' first may hold NULL; None when the member is absent."""

    may_be_emptied: bool | None
```

`_parse_lifecycle` raises `SidecarStructureError`, naming the lifecycle and the role, when `roles` is absent or no object, or a role's
`kind` or `collection` is absent or no string. `ColumnSpec.may_be_emptied` follows the neighbouring optional attributes, whose
absence value is None.

### `reader/conformance.py`

```python
def _check_c21(emit: "Emit") -> CheckResult:
    """C21: no column that records an instant already reached is after its branch's
    `slice_at`: `history.sim_time`; a records table's `created_sim_time`,
    `last_mutation_sim_time`, `deactivated_at` and `lifecycle_entered` columns; a
    membership table's `joined_sim_time` and `left_sim_time`. NULL passes."""


def _check_c22(emit: "Emit") -> CheckResult:
    """C22: within each history series, no two rows share a `sim_time`, each value
    differs from the one before it, and no row but the first is NULL unless the
    property's records column carries `may_be_emptied`."""


def _check_c23(emit: "Emit") -> CheckResult:
    """C23: per records table and fork_path, no two rows share a `record_id`,
    `record_index` runs 0..n-1, and `created_sim_time` does not decrease as it rises."""


def _check_c24(emit: "Emit") -> CheckResult:
    """C24: no NULL in a structural column the contract lists, in a `required` or
    never-NULL engine-written column, or in the history of such a column. Every
    value of a column with `min` or `max`, and every history value of it, decodes
    as its type and is within them. NaN is within none. A bound on a column that is
    neither BIGINT nor DOUBLE fails."""


def _check_c25(emit: "Emit") -> CheckResult:
    """C25: the `presentation_keys` kinds are exactly those whose records table has a
    `presentation_id`; none is NULL; none repeats within `unique_within`."""


def _check_c26(emit: "Emit") -> CheckResult:
    """C26: no holders or waiters interval outlives its record or the lifecycle run
    that took it. No waiters interval outlives its record's stay in the state its
    claim names. No `engine__waiter` row waits past its subject's end or, with a
    `prop__book_rule`, past its subject's stay in that rule's state."""


def validate(emit: "Emit") -> ConformanceReport:
    """Twenty-five results: C1 to C13, then C15 to C26. Every check that tests a
    stored column for NULL runs with DuckDB's filter pushdown off, because 1.3.2 can
    answer such a test wrongly; C6 and C13 test none and keep it, because they
    filter `history` once per property. The setting found is restored, on an error
    too."""
```

`run_check` runs its one check the same way. A column a check reads that the *sidecar* does not declare on a table with rows fails the
check, naming table and column, as C18 already does for `engine__decision`; an empty table passes. One the sidecar declares and the catalog lacks stays a skip,
because C2 owns it (decision 7). Every check stays exhaustive and never raises on a malformed bundle.

New clauses of the old checks:

| Check | Clause |
|---|---|
| C3 | the `fixed` tables are exactly `history` |
| C10 | the owner has a records row on the same branch; `left_sim_time > joined_sim_time`, strict |
| C12 | an engine-written column has its contract type; an engine-written `prop__` column carries `required` exactly when it is never NULL, a parent link exactly when every origin entry declares it; `may_be_emptied` stands only on a tracked column of a type that carries neither `required` nor `engine_written`; a role's `kind` is a kind; `member__bound__kind` lists exactly the kinds of the roles of that collection |
| C18 | a role binding names a role its lifecycle declares, in this collection, of this kind; a decision's binding names a role of the decision's lifecycle, of this kind |

The engine-written type and never-NULL table moves from `corrupters/impact/contract_rules.py` into this module. Both sides read one copy.

### `corrupters/`

```python
CheckCode = Literal[
    "C3", "C6", "C7", "C9", "C10", "C11", "C12", "C13", "C16", "C17", "C18", "C19",
    "C20", "C21", "C22", "C23", "C24", "C25", "C26",
]
Sentinel = Literal["none"]
DEFECT_MANIFEST_VERSION = 5
```

One oracle per new code, each `CheckOracle` as today: it evaluates `validate`'s predicate on the subjects the acts reach. `ContractRule`,
`contract_rules_broken` and `DefectRecord.contract_rules` are gone after phase 6; phases 2 to 5 move rules out one group at a time.

| Forge's rule today | Becomes | What the rule did not cover and the check does |
|---|---|---|
| `history-within-slice` | C21 | a scaled or jittered `prop__entered__<L>` past the slice |
| `history-time-increases`, `history-value-changes` | C22 | a creation row holding NULL that `shift_sim_time` moves behind another row |
| `one-row-per-record`, `record-index-dense` | C23 | nothing |
| `declared-value-holds` | C24 | `history.value` out of bounds or not decodable; NaN; a bounded column that `schema_drift` retypes to text |
| `engine-column-holds-type` | C12 for the type, C24 for a NULL | nothing; the check does not cover a retyped `elem__run` or `prop__run`, which the rule did |
| `membership-owner-exists` | C10 | nothing |
| `interval-within-holder` | C26 | a wait past its state; `engine__waiter` rows, whose status, `requested_at` or subject an operation changed |
| none | C25 | `duplicate_rows`, `insert_rows`, `null_cells`, `mutate_cells` on a kind with a `presentation_id` |
| none | C18 | a misspelt or emptied `elem__role_name`, a changed `elem__lifecycle` or `member__bound__kind` |

`schema_drift` cannot reach C25: it refuses `presentation_id`. No operation can reach C24's structural NULLs, C21 on membership or
`created_sim_time`, or C3's new clause. `corrupters/base_writer.py` must forward `may_be_emptied`; without it `corrupt` over Cascade writes a
bundle that fails C22 and refuses its own output. The hand-written list missed this.

### `tests/_support/sidecar_builder.py` (test helper)

```python
@dataclass(frozen=True)
class RoleDecl:
    """A role a lifecycle's steps bind: its `kind` and the collection holding it."""

    name: str
    kind: str
    collection: Literal["roles__bound", "roles__output"]


@dataclass(frozen=True)
class LifecycleDecl:
    """As today without `key`, plus the roles, () for none."""

    roles: tuple[RoleDecl, ...]
```

The builder writes `member__bound__kind`'s `references_kinds` from the roles, `required` on every column C12 wants it on, and takes
`may_be_emptied` in `prop_column`. It refuses a binding row that names an undeclared role, so no fixture's `roles` are guessed from its rows.

## Phases

Every phase gates on `gate make check` at 12 workers. The tests of a phase are the cases listed, each in the directory of the code it tests;
a conforming and a breaking fixture for every clause. No demos (standard tier). Mutants only where the review suspects a weak test.

### Phase 1: The format (1.5 h)

**Cause:** the version. Forge opens a format-20 bundle; no check changes but C1.
Vendor both files byte for byte; `SUPPORTED_BASE_FORMAT_VERSION`; `RoleEntry`, `roles`, `may_be_emptied`, no `key`; `base_writer`'s forward list;
the two contract sentences in `reader/documentation.py` (`value`; `required` if present); the builder; every fixture's roles; the 150 corrupter goldens.
**Steps:** source, then author (the builder's own tests), then migrate (codemod: re-record the goldens).
**Tests:** a role parses, an absent `roles` or `kind` is refused by name; `may_be_emptied` parses and survives `corrupt`; an emit with
`key` fails C1; an engine kind off the list fails C1; a binding row naming an undeclared role is refused by the builder; the truncated tape keeps `roles` and the mark.

| Action | File |
|---|---|
| Modify | `contract/base-format.md`, `contract/base-format.schema.json` |
| Modify | `src/fabulexa_forge/__init__.py`, `src/fabulexa_forge/reader/sidecar.py`, `src/fabulexa_forge/reader/documentation.py` |
| Modify | `src/fabulexa_forge/corrupters/base_writer.py` |
| Modify | `tests/_support/sidecar_builder.py`, `tests/_support/test_sidecar_builder.py` |
| Modify | `tests/reader/test_registries.py`, `tests/reader/test_sidecar.py`, `tests/reader/test_fixtures.py`, `tests/reader/test_documentation.py` |
| Modify | `tests/corrupters/test_base_writer.py`, `tests/corrupters/golden/**` (re-recorded) |

### Phase 2: The clauses the old checks gained (2.25 h)

**Cause:** C3, C10, C12 and C18 say more. Also `validate` reading NULLs truly, which every later check rests on.
`validate`'s clauses and setting; the C10, C12 and C18 oracles; `membership-owner-exists` and the type half of
`engine-column-holds-type` leave `ContractRule`. About 17 fixture worlds have holder, waiter
or role tables with rows and without the columns the contract reads (`elem__role_name`, `elem__claim`, `elem__on_acquired_rule`, `member__subject__*`): they get them here, for C26 too,
so each file is opened once. A golden built on one moves by those columns alone.
**Steps:** source, then migrate (fan-out over the fixtures), then author.
**Tests:** one breaking fixture per clause in the table above; a zero-length interval fails C10; the reproduction (above) is answered right with the pushdown off and wrong with it on, C6 still sees a column emptied by UPDATE
(C7 tests NULL inside an OR, so its verdict never depended on the setting; phase 4 adds the case where one does, C24 on a never-NULL column); the connection's setting is as before, also after a check raised; each operation of the table declares its code and
`validate` fails exactly the declared ones.

| Action | File |
|---|---|
| Modify | `src/fabulexa_forge/reader/conformance.py` |
| Modify | `src/fabulexa_forge/corrupters/impact/{drafts,contract_rules,resolve,oracles_rows,oracles_references,oracles_structural}.py` |
| Modify | `tests/reader/{_spanning_variants,_fixtures_build,test_conformance_structural,test_conformance_data}.py` |
| Modify | `tests/corrupters/impact/{test_contract_rules,test_oracles_rows,test_oracles_references,test_oracles_structural}.py` |
| Modify | `tests/corrupters/_contract_checker.py`, `tests/corrupters/golden/**` (re-recorded) |

### Phase 3: Instants, series, record order: C21, C22, C23 (1.5 h)

**Cause:** three checks over rows in order. Five rules leave `ContractRule`. The worlds they catch are corrected: the pathway recipe world marks `patient.ward`
`may_be_emptied` and numbers its patients in creation order, the streaming golden world its sensors.
**Tests:** each clause; a late NULL passes in a marked column and fails in an unmarked one; NULL to value to NULL passes when marked;
an emit sliced before the first emptying passes; `shift_sim_time` moving a NULL creation row declares C22; a scaled `entered__<L>` past the slice declares C21;
`delete_rows` of the highest index still declares nothing; one statement per table and check, whatever the draft count.

| Action | File |
|---|---|
| Modify | `src/fabulexa_forge/reader/conformance.py`, `src/fabulexa_forge/corrupters/impact/{drafts,contract_rules,resolve,oracles_history,oracles_identity}.py` |
| Modify | `tests/reader/{_spanning_variants,test_conformance_data}.py`, `tests/corrupters/impact/{test_contract_rules,test_oracles_history,test_oracles_identity}.py` |
| Modify | `tests/recipes/_pathway_fixture.py`, `tests/exporters/streaming/_golden_scenarios.py`, and the goldens and `expect.yaml` files they feed |
| Modify | `tests/corrupters/{test_declared_impact,test_chained_orphans}.py`, `tests/corrupters/golden/**` (re-recorded) |

**Handoff** after phase 3: a fresh session reads this file, `item-map.md` and `~/.claude/handoffs/revendor-20/HANDOFF.md`.

### Phase 4: Cell values and presentation keys: C24, C25 (1.75 h)

**Cause:** what one cell may hold. The last cell rules leave `ContractRule`. Worlds with a `presentation_id` state its key (the builder refuses one without), and
unit-capacity rows name their queue.
**Tests:** each clause; NaN with a bound; a bound that is no exact DOUBLE or lies between integers; `1.5` in a bounded BIGINT's history;
a bounded column retyped to VARCHAR declares C24; `duplicate_rows` on a keyed kind declares C25, on an unkeyed one does not;
`unique_within: branch`; a phantom that keeps its donor's key declares C25, one with a resampled unused key does not.

| Action | File |
|---|---|
| Modify | `src/fabulexa_forge/reader/conformance.py`, `src/fabulexa_forge/corrupters/impact/{drafts,contract_rules,resolve,oracles_rows,oracles_identity}.py` |
| Modify | `tests/reader/{_spanning_variants,test_conformance_data}.py`, `tests/corrupters/impact/{test_contract_rules,test_oracles_rows,test_oracles_identity}.py` |
| Modify | `tests/corrupters/{test_declared_impact,test_engine_written_targets}.py`, `tests/corrupters/golden/**` (re-recorded) |

### Phase 5: Holds and waits: C26 (1.25 h)

**Cause:** an interval ends with what it depends on. `interval_rule.py` already holds the record and run clauses; it becomes C26's oracle and
gains the state clause and the `engine__waiter` rows.
**Tests:** the four clauses, each broken and just met (equal instants pass); a state row at the join instant is not counted; an open wait after the
state was left fails; a waiter with no `book_rule` is held to its subject alone; a subject that ended before `requested_at` binds nothing;
nulled `left_sim_time`, a shifted state row, a mis-pointed subject and a rewritten waiter status each declare C26.

| Action | File |
|---|---|
| Modify | `src/fabulexa_forge/reader/conformance.py`, `src/fabulexa_forge/corrupters/impact/{drafts,contract_rules,resolve,interval_rule}.py` |
| Modify | `tests/reader/{_spanning_variants,test_conformance_data}.py`, `tests/corrupters/impact/test_interval_rule.py`, `tests/corrupters/_intervals.py` |
| Modify | `tests/corrupters/golden/**` (re-recorded) |

### Phase 6: `defects.json` version 5 (1 h)

**Cause:** no defect breaks a stated rule without failing a check, so the second vocabulary goes. `contract_rules.py` is deleted; the
JSON Schema, `counts.by_impact` and the canonical order follow. The three corrupt recipes that teach "a defect `validate` cannot see"
(`clock-skew-and-collisions`, `drift-and-duplicates`, `mutate-resample`) teach what is true now: a collision, a duplicate and a repeated value are caught,
and a rename of an untracked column and a plausible wrong value are not.
**Tests:** a manifest with `contract_rules` or `contract-only` is refused; every recipe's and golden's failing checks equal its declared codes;
the per-row comparison `_contract_checker.py` made for rules is kept, against codes.

| Action | File |
|---|---|
| Delete | `src/fabulexa_forge/corrupters/impact/contract_rules.py`, `tests/corrupters/impact/test_contract_rules.py`, `tests/corrupters/test_contract_rules_declared.py` |
| Modify | `src/fabulexa_forge/corrupters/{__init__,manifest,manifest_build,self_check}.py`, `src/fabulexa_forge/corrupters/impact/{drafts,resolve}.py`, `src/fabulexa_forge/corrupters/defect_manifest.schema.json` |
| Modify | `tests/corrupters/{test_manifest_models,test_manifest_build,test_agreement,test_engine,_contract_checker}.py`, `tests/recipes/_harness.py`, `tests/recipes/test_corrupt_recipes.py` |
| Modify | `examples/recipes/corrupt/{clock-skew-and-collisions,drift-and-duplicates,mutate-resample}/{config,expect}.yaml`, `tests/corrupters/golden/**` (re-recorded) |

**Handoff** after phase 6.

### Phase 7: The pages this makes false (1.25 h)

Written from the code as built, in this branch, so main never says "nineteen checks" beside twenty-five.

- `conformance.md`, `corrupters.md`, `reader.md`, `bundle.md`, `defect-visibility.md`, `README.md` § Status, `CAPABILITIES.md`, `CLAUDE.md`
  (C1 to C26 where it says C20), `docs/recipes/README.md`, the corrupt-config skill. The seven sentences the list names in
  `corrupters.md`, `conformance.md`, `derivations.md`, `defect-visibility.md` and `streaming.md` are among them.
- New: `docs/migrations/loom-base-format-20.md` and `docs/migrations/defects-json-5.md` ([`downstream.md`](downstream.md) holds their content).
- The nightly kit's patch, written and rehearsed on this branch, **not installed**: `~/.claude/handoffs/revendor-20/kit/` (§ How main moves).

### Phase 8: Cleanup (1.25 h)

The small findings of phases 1 to 7 and of the review. Time-boxed.

**Sprint end (0.75 h):** one whole-diff review; the wall time and peak of `validate`, `corrupt` and one export on nhs, and of `validate` on Cascade, against
`eab7af85` on the matching format-19 emit; the kit rehearsal's result.

**Total: 12.5 h**, two handoffs. Measured against: `format-19-reader` 3.5 h for three phases; `corrupter-grammar` and `declared-types` 40 to 60 minutes a phase.

## How main moves

Main and the nightly read format-19 emits until this lands and refuse them from that commit. Nothing reads both. The switch is one sitting,
between the end of one nightly and 01:20, by control. The kits hold the emit root as their own default (`kit.sh:32`, `run_all.sh:27`,
`peaks.sh:43`); `factory.toml` names no emit root, so it needs no edit.

| Step | Who | What |
|---|---|---|
| Before | freeze-emits-2 | all worlds under `~/.cache/forge-control/emits/65e40fad5/`, conformant |
| Before | this sprint | the kit patch: the emit root, named in one place that the three defaults read, `contract_rules.py` rewritten to read version 5, `CAPTURES.md`; its selftests, one nhs real-emit run and one clean-identity capture of the seven worlds pass on this branch, and the capture moves only what `allowed-moves.toml` names |
| 1 | control | tag forge main `base-format-19`, as `base-format-15` was |
| 2 | control | merge the pull request on green CI |
| 3 | control | back up and install the kit patch; run the kit selftests on main |
| 4 | control | replace the bundles in main's `docs/examples/<world>/bundle` (not in git) with the new ones |
| 5 | nightly | the first run on the new emits; control accepts the moves of `allowed-moves.toml` into the baseline |
| 6 | control | after that night passes: `emits/4a284c048` and `composite-freeze` may go |

If the merge is reverted, steps 3 and 4 are undone from their backups; the old emits stand until step 6. If the merge comes too late for steps 3
and 4 before 01:20, hold the merge to the next morning: a half-switched night fails every real-emit check.

**The emits were made once more** (control, 2026-12-21). The owner ruled that a reworded projection text renaming everybody is a bug; composite fixed it on top of the freeze. The emits of
tag `base-format-20-freeze-2` stand in `~/.cache/forge-control/emits/65e40fad5/`, ready when its README.md says so. The kit patch and every real-emit run use that folder, named in one place.
The invented columns of every projected world but ride-sharing and Cascade differ from the format-19 emits, not only retail's and the marketplace's. No other clean data may move.

Cascade's bundle in that folder is the new run (tag `base-format-20-freeze-3`, contract and engine unchanged; the owner's yes, 2026-12-21): the same rows, more history. The sprint end measures `validate`
on it. The format-19 figure it is held against was taken on the older run with less history, so the rise mixes the two causes: give the row counts beside the times
(new run 3,077,084, old 2,583,677). For the checks alone, the old run at format 20 stands in `emits/a05360ac1/` until the sprint ends, and in `emits/65e40fad5/_superseded/cascade-coffee-supply-before-tracked/`.

Item C3 and D1 need forge to read format 20, not the new checks. Both can start on this branch after phase 1 and re-pin at the landing.

## What moves

[`allowed-moves.toml`](allowed-moves.toml), to be copied to `~/.claude/handoffs/control2/allowed/revendor-20.toml`.

Control's general ruling for phases 2 to 5 (2026-12-21, widened the same day). Within the allowed cause: a golden or expectation that moves because a fixture gained a column the contract requires or took
the contract's name for one; and, where a fixture itself breaks a clause of the contract, its correction by the least rows or cells that satisfy it. Compare the data files; name world, file, rows and
clause in the commit; list them at the handoff. Stop only if an exported data file of a published world moves, a defect's impact changes for another reason than its code's new name, or a golden moves
without a clause to name.

Phases 3 to 5 (control, 2026-12-21): a defect may gain a new check's code where the table in § Contracts, column "What the rule did not cover and the check does", names the case, its series or rows were read, and no
planted row changes. List each (case, defect, before, after, why) in the commit and at the handoff. A code that goes away, or one the table does not name, stops the phase.

## Performance

Predicted: `validate` rises by the six checks and the pushdown setting. On Cascade 9.9 s becomes about 12.8 s (+29 %). On nhs
1.9 s becomes about 3.2 s with composite's separate implementation of the six (+68 %); forge's own share one connection and one sidecar, and are measured at the sprint end.
`corrupt` validates twice and rises by the same seconds; exports do not call `validate` and do not move.
Under 50 % lands as built, with the numbers for H1. Over 50 % on `validate`, `corrupt` or an export is fixed in phase 8, by
sharing the history scans of C21, C22 and C24. If nhs is still over after that, the numbers go to control: the added time is then the six checks the contract asks for.

## Decisions

1. **Two sprints, and the cut lies after the checks.** Part 1 alone gives a forge that reads format 20, with configs that should run on the new
   emits unedited (the kit rehearsal proves it before the landing). Lost: *one sprint of 16 h* (H1, C3 and D1 would wait for README work). Lost: *landing after phase 1* (main would
   accept a version whose guarantees it does not check, which `docs/PROCESS.md` forbids, and `corrupt` would write breaks it calls harmless).
   Would change it: a published world whose rows made today's configs fail.
2. **`contract_rules` and `contract-only` go; nothing replaces the nine names.** Lost: *keeping the names beside the codes*. They would tell a
   tie from a repeated value, both C22, but `class` and `rule` already say what was done, `validate`'s message names the clause, and a second
   vocabulary of forge's own is what the contract just made unneeded. Lost: *reading both versions*; no back-compat inside forge.
   Would change it: a grader that needs the clause and has only `defects.json`.
3. **`last_mutation_sim_time` gets no label.** The contract states it and says no check reads it. A defect that breaks only it stays `none`, as in
   version 4. Lost: *keeping `contract-only` for this one rule*: a sentinel with one obscure member.
4. **Pushdown is off for the checks that test a stored column for NULL, and on for C6 and C13.** A test holds the split: on a column emptied by UPDATE, C6 and C13 give
   the right verdict with it on. Lost: *off for all of `validate`*, as composite does: +36 % on Cascade before any new check, +62 % with them. Lost: *rewriting the NULL tests*: composite tried, and none
   avoids the fault but an aggregate filter, which a later edit would undo unseen. Lost: *off for every emit connection*: it would slow every export for files forge never writes.
   Would change it: DuckDB 1.4, where this and the `ASOF` fault are to be tried again.
5. **`corrupt` refuses a source that fails `validate`, the new checks included.** Ruled by the owner, 2026-12-21: "That's what was intended all along even if it
   wasn't enforced." Phase 7 writes it as the rule it always was, not as a new restriction. What it means in practice: a bundle with one duplicate, one deleted record or one tied event
   is refused, where it passed until now; operations chain in one config, which is what the skill teaches.
   Lost: *admitting a marked bundle that fails checks*: every oracle would have to tell an old break from a new one.
6. **Fixtures declare their roles.** Lost: *the builder collects them from the rows*: C18 would then hold by construction and test nothing.
7. **A column a check reads and the sidecar does not declare is a failure on a table with rows, not a skip.** The precedent is C18 on `engine__decision`. So `schema_drift` on `elem__role_name`
   or `elem__claim` declares C18 or C26. Lost: *a skip*: a renamed role column would pass the check about roles. Lost: *a failure on an empty table too*: no row breaks anything.
   Added in phase 2: *a retyped `elem__run` or `engine__decision.prop__run` breaks no check* when its values still cast. C12 holds the type of `engine_written` columns only, and C18 reads a run
   through a cast. Forge's rule covered it; the contract does not, so it is `none` (as decision 3). Lost: *a clause of forge's own in C12*: `validate` would fail what the contract allows.
8. **Rules move to codes in the phase that builds their check.** Lost: *all checks first, the corrupter after*: `corrupt` refuses an output that fails an
   undeclared check, so every phase between would be red.
9. **Goldens are re-recorded once per phase, by its cause.** 150 cases, one script. Each phase's diff is read as parsed JSON against its row in `allowed-moves.toml`.
10. **Architecture pages change in phase 7, in this branch.** Lost: *a fold session after the landing*: there is no pending design to fold, and a day of false pages is a day of wrong agents.

## What doesn't change

- Export, stream, playback, compare and incremental code. The emptied-value trial ran every mode on later NULLs and needed no change
  (`~/.cache/empty-design/forge/REPORT.md`).
- `derivations/properties.py`'s carry: it already carries values in a list.
- The dataset catalog stays empty; its reason text stays true.
- `corrupt`'s operations, their config grammar and their draws: the same config and seed write the same rows.
- Exported tables declare no NOT NULL from `required`: a choice nobody asked for.

## Risks

- **An oracle that misses a way to break a check.** `corrupt` then refuses its own output with exit 1. Guard: the differential test over every
  spanning variant, and `every_operation.py` on nhs in the kit rehearsal, before the landing.
- **Many fixtures break the new checks.** Measured, not guessed: about forty worlds, mostly test-only edits (above). The phases that build a check correct
  the worlds it catches, and their hours count it. If a phase finds more than fifteen files to edit beyond its table, it fans them out one agent a file.
- **The kit's `contract_rules.py` is a second reading of the nine rules** and must become a second reading of the codes. It is the largest piece of the patch; if it does not fit
  phase 7 it moves to phase 8, never past the landing.

## Success criteria

- [ ] `contract/` is byte-identical to the tag's `docs/contract` files.
- [ ] Forge's `validate` and composite's `check_published_conformance.py` agree on every emit under `65e40fad5` and on every spanning variant.
- [ ] No source, test or page names `contract_rules` or `contract-only`, save `docs/migrations/` and finished sprints.
- [ ] Only the paths of `allowed-moves.toml` move.
- [ ] `gate make check` green on the final tree; CI green.
