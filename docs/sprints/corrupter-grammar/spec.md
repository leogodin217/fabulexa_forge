# Sprint: corrupter-grammar (S4 cut, sprint B)

## Purpose

An author selects the rows a corruption hits with the same `where` an export takes, has a misspelt value refused at
load, and reads in `defects.json` which contract rule each defect breaks. A run that removes every row is an ordinary run.

**Design:** `docs/architecture/pending/corrupter-grammar-and-declared-types.md` ("the doc"), § 3, § 5, § 6, § 7, § Interface
Contracts, § Validation Rules, Decisions 8-10, 15-19, 21, Claims 15-26. It holds the semantics; this spec holds contracts, phases and
tests and does not repeat it. The doc is closed to review. Where this spec's § Sprint decisions say more, they win.
**Cut:** `docs/sprints/corrupter-grammar-and-declared-types-cut.md`. Sprint A (`declared-types`, PR #111) is merged; what it changed
underneath is in `docs/sprints/declared-types/evidence.md`.
**Tier: standard.** The sprint extends the corrupter's grammar, one oracle and one manifest member; no layer, reader contract or
storage changes. The one structural move (the value check to a neutral module) has no behaviour.

## Scope

**Capabilities touched:**
- corrupters: `target.where` as predicate values, its load checks, the nine contract rules by name, `defects.json` version 4, no erasure guard
- reader: C8 as the contract states it
- dimensional: an `elapsed` `other_where` over `value` checked against its property's domain (sprint A's F25, control's ruling)
- examples: nhs's outage over nine journeys, one recipe

**Not included:** `mistype_reference`, orphan keys on history values, phantom avoidance (sprint C); canonical docs and the authoring skills
(the fold after C, except the one `corrupters.md` figure control assigned here); any exporter's output.

## Step 0: merge main (10 min)

Before Phase 1, `git merge origin/main` if it moved past `baseline_sha`. Expected: the fast follow `ff-elapsed-date` (F26: an `elapsed` bound
that is a date is refused at load), which edits `dimensional/validation.py`, `dimensional/columns.py`, `config/models.py` (the `ElapsedSpec`
docstrings) and `tests/exporters/dimensional/test_elapsed.py`. Phase 2's F25 change goes into `check_other_where_values` beside its new
`check_elapsed_bounds_are_sim_time`. If it has not landed when Phase 2 starts, build on and merge later: the hunks do not overlap.

## Files shared with batch A (`author-cli-findings`, building beside this sprint)

| File | Batch A | This sprint |
|---|---|---|
| `src/fabulexa_forge/config/models.py` | `ColumnDecl.derived`'s docstring (its Phase 4) | `Target.where`: the type and its docstring (Phase 2) |

That is the whole overlap in `src/` and `tests/`: whoever merges second takes both hunks. This sprint does **not** touch `cli.py`, `errors.py`,
`query_spec.py`, any export engine, `init` or the incremental driver. `corrupt`'s CLI needs no change: it already prints a `CorruptError`.
Docs both may touch: `docs/CAPABILITIES.md` (batch A § companion and `init`; here the "Corrupt at scale" line).

## Breaking Changes

1. **`target.where` values.** A bare YAML null, an empty list and a repeated element are refused at parse, at the entry. Single values mean
   what they meant and keep their fingerprint, units and `defect_id`s.
2. **Configs accepted today and refused now, at load (exit 1), `corrupt`:** a `where` value outside the column's declared domain
   (`property: state__inpatient_spel`, an enum value, a state, an origin id, a kind, a number past `min` / `max`), and one the column's type cannot
   hold (which today fails in DuckDB during the run). Until now the first selected nothing, silently. **Published configs refused: none**:
   the four packaged `corrupt.yaml` (five `where`) and the 12 recipes with one were read against their sidecars at planning; Phase 2 tests it.
3. **Configs accepted today and refused now, dimensional `export`:** an `elapsed` whose `other_where` names one `property` of the grain's kind and
   a `value` outside that property's declared values or bounds (F25). The counterpart matched no row, so the column was all NULL.
   **Published configs refused: none**: `other_where` with a `value` is in `examples/recipes/derived-elapsed` and
   `derived-elapsed-interval` only, and neither names a `property`, so neither is checked.
   *As built (Phase 4, control's ruling "same `where`, same rows"):* `value` is typed and checked whenever the entries leave exactly one tracked property, as in
   `corrupt`: a one-element list, a list with null, a `not_in`, or no `property` over a kind that tracks one. Several names compare text, as before.
4. **`defects.json` version 4.** A strict version-3 reader refuses it. A defect may carry `contract_rules`.
5. **A run that erases every row** exits 0 and writes its bundle; it was refused.
6. **`validate` passes an emit with no row** (C8); it failed.

## Success Criteria

- [ ] Claims 15-26 of the doc, each with a deciding test or a named real run (§ Claims to phases)
- [ ] F25 closed with a test for an enum value and for a bound
- [ ] No `impact` moves in any golden, recipe or packaged config; a golden's `defects.json` moves by version and `contract_rules` only
- [ ] No clean export, manifest or notice moves
- [ ] security-logs' and nhs's packaged `corrupt` under 120 s and 4 GiB, each compared with the timing log

## Contracts

### Phase 1

```python
# src/fabulexa_forge/reader/conformance.py
def _check_c8(emit: "Emit") -> CheckResult:
    """C8: exactly one branch; each branch's start is consistent; every
    fork_path in the data is a sidecar branch's.

    (Unchanged but for the dropped clause: a branch with no row in any table
    is not a failure. The docstring's clause list says what is checked.)
    """

# src/fabulexa_forge/corrupters/engine.py
# `_check_not_totally_erased` and its call are deleted; corrupt_emit's docstring loses the guard.
```

### Phase 2

```python
# src/fabulexa_forge/predicate_values.py  (new; moved from exporters/selection_spine.py, behaviour unchanged, no re-export)
# DeclaredDomain, check_predicate_value, declared_domain, history_value_domain, their private helpers and constants.
# `_positive_elements` moves as the public `predicate_elements`: selection_spine's type_predicate still reads it.

def predicate_elements(value: PredicateValue) -> tuple[list[str | None], bool]:
    """The elements a predicate value lists (inside its `not_in` when it is one), and whether it is a `not_in`."""

def check_predicate_over_tables(
    value: PredicateValue, columns: Sequence[tuple[str, str, DeclaredDomain | None]], location: str
) -> None:
    """
    The value check of one predicate that reads the same column of several tables.

    Args:
        value: The config value.
        columns: (table name, the column's type there, its domain there or None), in resolved-table order; non-empty.
        location: The config path the refusal names.

    Raises:
        PredicateValueUncastable: An element does not cast to the column's type in some table; names that table when there
            is more than one.
        PredicateValueOutsideDomain: An element is outside the domain in every table. Where every table's domain is a closed list the
            message lists their union in table order; otherwise it is the first table's own refusal.
        PredicateSelectsNothing: A `not_in` covers a closed domain and null in every table.
        SidecarStructureError: A type is not a type name.
    """

# src/fabulexa_forge/config/models.py
class Target(StrictBaseModel):
    where: dict[str, PredicateValue] | None = None
    """Row filter, as every export mode's `where`: column -> a value, a list that may name null, or {not_in: ...}; entries AND-join.
    Keys are exact column names, each present in >= 1 resolved table; a table lacking a key contributes zero rows. Every element is
    checked at load against the column's type and declared domain. None selects every row on the sole fork_path."""

# src/fabulexa_forge/corrupters/selection.py
def build_predicate_clause(
    working_table: "WorkingTable", fork_path: str, where: Mapping[str, PredicateValue] | None
) -> str:
    """As today; each entry is rendered by `render_predicate_condition` against the column's current type. A single value
    renders the SQL it renders today. Over `history`, a `value` entry whose rows are of one tracked property is rendered over
    `read_history_value` in that property's declared type (decision 2)."""
# The signature also carries what decision 2's lookup needs (the source sidecar, or the resolved type), with no default.
# resolve_population, _units.resolve_population_with_indices and _units.resolve_pooled_populations take the same `where` type and pass it on.

# src/fabulexa_forge/corrupters/where_checks.py  (new)
def check_where_values(
    specs: Sequence[TableSpec],
    where: Mapping[str, PredicateValue],
    sidecar: Sidecar,
    written: frozenset[tuple[str, str]],
    location: str,
) -> None:
    """The doc's § Functions contract, word for word. Over `history` the domains of `kind`, `property` and `value` come from the source
    sidecar (`history_where_domains`). Raises CorruptValidationError from the shared checks' errors, their text unchanged."""

def written_columns(
    operation: CorruptOperation, specs: Sequence[TableSpec], sidecar: Sidecar,
    written: frozenset[tuple[str, str]],
) -> frozenset[tuple[str, str]]:
    """
    The (table, column) pairs a config may have written arbitrary values into, after one more operation.

    Args:
        operation: The operation, already checked.
        specs: Its resolved tables before it.
        sidecar: The source's sidecar (the out_of_domain gate reads it).
        written: The pairs before it.

    Returns:
        `written` plus the columns a `mutate_cells`, or a `duplicate_rows` with `jitter` or `mutation`, matches; a
        `schema_drift` moves a renamed pair to its new name and drops a dropped one. Every other operation changes nothing.
    """

def history_where_domains(
    where: Mapping[str, PredicateValue], sidecar: Sidecar
) -> Mapping[str, tuple[str, DeclaredDomain | None]]:
    """
    The type and domain each `history` key of `where` is checked against (doc § 5, the Domain table).

    Args:
        where: The operation's entries.
        sidecar: The source's sidecar.

    Returns:
        For each of `kind`, `property` and `value` that `where` names: (type, domain). `kind`: the kinds with a records table.
        `property`: the history-tracked properties of the kinds the `kind` entry selects, or of every kind when there is none or it
        selects no kind. `value`: the property's declared type and domain when the two entries leave exactly one tracked
        (kind, property) pair, else VARCHAR and None.
    """

# src/fabulexa_forge/exporters/dimensional/validation.py
def check_other_where_values(...) -> None:
    """Signature unchanged. Over `history`, when `other_where_value_type` finds the one property the rows are of, `value` is also checked
    against that property's `history_value_domain`, as a history grain's `where: {value}` is."""
```

`validate_corrupt_config` calls `check_where_values` after `WhereColumnsExist` for every operation but `schema_drift` (which takes no `where`),
and threads `written` through the operations.

### Phase 3

```python
# src/fabulexa_forge/corrupters/impact/drafts.py  (beside CheckCode and Sentinel; manifest.py imports it)
class ContractRule(StrEnum):
    """Forge's names for the contract rules no conformance check reads, in table order (doc § 3, The names): nine members."""

# src/fabulexa_forge/corrupters/impact/contract_rules.py
def contract_rules_broken(scope: ResolutionScope) -> Mapping[int, tuple[ContractRule, ...]]:
    """The doc's § Functions contract, word for word. Replaces `contract_rule_drafts`, which is deleted: every draft is
    evaluated, so there is no candidate set."""

# src/fabulexa_forge/corrupters/impact/interval_rule.py  (new)
def interval_rule_drafts(scope: ResolutionScope) -> frozenset[int]:
    """
    The drafts that leave a holders or waiters interval outliving its holder or its run (doc § 3, the interval rule).

    Reads, on the post-operation state: each `capacity__holders` collection's and `engine__queue`'s `waiters` rows, their
    holders' `deactivated_at`, and the holders' `state__<L>` and `run__<L>` rows of `history` at or before `slice_at`, L from the
    claim column. A draft takes part when an act writes the interval's timing, member or claim cells (in a copy, only the
    cells the operation transformed), writes the holder's `deactivated_at` or adds its records row, or adds, removes or
    rewrites a row of those two series.

    Args:
        scope: The operation's resolution scope.

    Returns:
        Indices into scope.drafts. No statement when no act reaches an interval; otherwise a fixed number per such table,
        whatever the draft count. `history` is semi-joined to the claimed members and series before any join on it.
    """

# src/fabulexa_forge/corrupters/impact/resolve.py: resolve_impacts
#   codes as today; `impact` is `contract-only` when there is no code and a rule is broken, `none` when neither; each record carries
#   `contract_rules` when a rule is broken, beside codes too.

# src/fabulexa_forge/corrupters/manifest.py
DEFECT_MANIFEST_VERSION = 4
class DefectRecord(StrictBaseModel):
    contract_rules: tuple[ContractRule, ...] | None = None
    """As the doc's § Manifest. A validator refuses an empty tuple, a repeat, another order, `contract-only` without it and `none` with it."""
# manifest_build carries it; canonical order, defect_id and counts do not read it. defect_manifest.schema.json is regenerated.
```

Phase 4 adds no contract.

## Phases

Every phase: agents run the tests of the files they touched plus `pre-commit run --files ...`; one review reads every file of the diff and cites
each claim's deciding test by file and line; then the phase gate once:
`PYTEST_ADDOPTS=--maxfail=3 ~/.claude/handoffs/control2/gate make check` (about 5 min). After a fix, `uv run pytest --lf -q` first, then the gate
once. Start the gate when the review's fixes are in. A third fix cycle in a phase stops and reports. The gate proves that nothing in
the repo broke and that every golden is as the phase says; a claim is proven by its own test. Record per phase in
`docs/sprints/corrupter-grammar/evidence.md`: gate minutes and count, fix cycles, claims with tests, findings with size. Visible changes
go to `~/.claude/handoffs/s4-design/for-fold/corrupter-grammar.md`.

### Phase 1: a bundle with no row, and the broken queue column (60 min)

One cause: structural checks the corrupter reaches. **Claims:** 15, 16, 17, 18.
**Delivers:** C8 as the contract states it; the guard gone; proof that an empty bundle and the C3 break export in every mode.
**Demo:** the bed world erased by four operations: exit 0, `validate` passes C8, source export has every table and no row.
**Steps:** none (single implementer). **Goldens:** none moves.

| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/reader/conformance.py` |
| Modify | `src/fabulexa_forge/corrupters/engine.py` |
| Modify | `tests/reader/test_conformance_structural.py` |
| Modify | `tests/corrupters/test_engine.py` |
| Create | `tests/corrupters/test_empty_bundle.py` |
| Create | `tests/exporters/test_queue_column_break.py` |
| Create | `docs/sprints/corrupter-grammar/demos/phase_1_empty_bundle.py` |

**Tests:**
- Claim 15: an emit with no row in any table passes every check; one row with an undeclared `fork_path` fails C8; a second branch fails C8. The
  test that pins the dropped clause is rewritten, not deleted.
- Claim 16: on the bed world and the conformance fixture (`_golden_cases.FIXTURE_BUILDERS`), deleting every record, membership row and event exits 0;
  the defects equal the removed rows one for one; the manifest covers `validate`'s failures. The bundle exports in source, dimensional, base and
  streaming at exit 0, every table present with its columns and no row; three drip windows of each export mode; tier-1 play with no event;
  shaped `state`. Corrupting it again with the sampling operations declares no defect. `test_total_erasure_guard_raises_and_writes_nothing` becomes the positive case.
- Claim 17: on the conformance fixture, `prop__serves` renamed and dropped each declares C3, and source, dimensional, base, streaming, tier-1
  playback and a drip exit 0. An output taking all columns carries the new name; a config naming the old one gets
  `column-absent-from-corrupted-bundle` and loses that column only. Build the bundles with `_corrupted_bundles.write_drifted_bundle`; do not add
  to `SPANNING_DRIFTS`, whose names three suites pin.
- Claim 18: the same configs are refused on `unmarked_copy` of each bundle, with today's error.

### Phase 2: the predicate grammar in `where` (80 min)

**Claims:** 19, 21, 22, 23, the first half of 20, and F25.
**Demo:** one `drop_events` over three properties by a list; the misspelt property refused with its closest match; a value an earlier operation wrote, selected.
**Steps:** `source -> author`. **Goldens:** none moves (Claim 23: every fingerprint and unit is as before).

| Action | File |
|--------|------|
| Create | `src/fabulexa_forge/predicate_values.py` |
| Create | `src/fabulexa_forge/corrupters/where_checks.py` |
| Modify | `src/fabulexa_forge/exporters/selection_spine.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/journey.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/validation.py` |
| Modify | `src/fabulexa_forge/config/models.py` |
| Modify | `src/fabulexa_forge/corrupters/selection.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/_units.py` |
| Modify | `src/fabulexa_forge/corrupters/validate.py` |
| Modify | `tests/exporters/test_predicate_checks.py` |
| Modify | `tests/exporters/test_state_checks.py` |
| Modify | `tests/exporters/dimensional/test_elapsed.py` |
| Modify | `tests/config/test_corrupt_config.py` |
| Modify | `tests/corrupters/test_selection.py` |
| Modify | `tests/corrupters/test_engine.py` |
| Modify | `tests/corrupters/test_fingerprint.py` |
| Create | `tests/corrupters/test_where_checks.py` |
| Create | `tests/corrupters/test_where_forms.py` |
| Create | `docs/sprints/corrupter-grammar/demos/phase_2_where.py` |

The source step moves the value check first (a pure move: callers and the two test modules change their import line only), then builds on it. It reads
decisions 2-6 below. Error types stay: the corrupter catches the three shared errors and raises `CorruptValidationError` with their text.

**Tests:**
- Claim 19: for a scalar, a list, `[null]`, a list with null, `not_in` and `not_in` with null, over a text, a `BIGINT`, a `DATE` and a `UUID` column
  (`tests/_support/typed_world.py`): the records `delete_rows` at `rate: 1.0` removes are exactly those a source `where` over the same column
  exports from the clean emit. Membership: `left_sim_time: [null]` selects the open intervals.
- Claim 20, first half: `property: [a, b, c]` with `count: n` draws n units over the union, equal to the draw over the same rows in canonical
  order; each defect's locator names its own property.
- Claim 21: refused before any row is read (no statement on the working connection, `out_dir` absent), message equal to the export's after the
  location: a misspelt `kind`, `property`, enum value, `prop__state__<L>` state, `history.value` state under one property, `origin`, a `min` / `max`
  breach, an uncastable element, `not_in` covering a domain and null. Accepted: an element in one resolved table's domain and not in another's; a
  declared value no row holds (0 units); `kind` misspelt with a good `property` is refused on `kind`, whichever is written first.
- Claim 22: a value written by `mutate_cells` (sentinel) or a conflict `duplicate_rows` is selectable by a later `where`, and through a later rename; on a
  source marked by an earlier run so is a `history.value` and a number past its bounds; its enum columns still bind; the same value on an untouched
  column of an unmarked source is refused. After a drift the column is checked under its new name and type. Dropping a written column and renaming
  another onto its name leaves the new one bound.
- Claim 23: a single-value config's fingerprint equals a literal captured on `main`; `test_golden_output.py` is unchanged; every packaged `corrupt.yaml` and
  recipe passes `validate_corrupt_config` against its world's sidecar, the published worlds through small sidecars holding the kinds and
  tracked properties they name (no real emit in a test).
- Decision 4: over a zoned column an element without an offset reads in UTC.
- Decision 2: over `history` with one property, `value` selects in `corrupt` the rows a dimensional history grain's `where: {value}` exports from the same
  emit, for every form, over a `BIGINT` (`'05'` selects `5`), a `DATE` (`2024-1-5`), a `UUID` in another case and a `VARCHAR`; an unreadable stored text is
  selected by `[null]` and by `{not_in: [x]}`, by no positive value, as in the export; an uncastable element is refused with the export's text. With
  several properties, or none, text is compared.
- F25: an `other_where` naming one property with an undeclared `value`, and one past a bound, are refused at load at
  `...derived.elapsed.other_where.value`; with no `property`, or with a list of them, accepted as today.
- Parse: bare null, `[]`, a repeat and a nested `not_in` are `ConfigError` at `operations.<i>....where.<key>`.
- `test_engine.py`'s zero-unit case uses `property: does_not_exist`: it takes a declared property no row of the target matches.

### Phase 3: the contract rules by name (80 min)

**Claims:** 24, 25, and 26's schema half.
**Demo:** a fixture hold whose run restarted at its release, stretched by `null_cells` on `left_sim_time`: `contract-only`, `["interval-within-holder"]`.
**Steps:** `source -> author`. **Goldens:** all 145 `defects.json` under `tests/corrupters/golden/` move, nothing else there does.

| Action | File |
|--------|------|
| Create | `src/fabulexa_forge/corrupters/impact/interval_rule.py` |
| Modify | `src/fabulexa_forge/corrupters/impact/drafts.py` |
| Modify | `src/fabulexa_forge/corrupters/impact/contract_rules.py` |
| Modify | `src/fabulexa_forge/corrupters/impact/resolve.py` |
| Modify | `src/fabulexa_forge/corrupters/manifest.py` |
| Modify | `src/fabulexa_forge/corrupters/manifest_build.py` |
| Modify | `src/fabulexa_forge/corrupters/__init__.py` |
| Modify | `src/fabulexa_forge/corrupters/defect_manifest.schema.json` |
| Modify | `tests/corrupters/_intervals.py` |
| Modify | `tests/corrupters/impact/test_contract_rules.py` |
| Modify | `tests/corrupters/impact/test_oracle_statements.py` |
| Modify | `tests/corrupters/impact/test_resolve.py` |
| Modify | `tests/corrupters/test_capacity_and_origin_targets.py` |
| Modify | `tests/corrupters/test_manifest_models.py` |
| Modify | `tests/corrupters/test_manifest_build.py` |
| Modify | `tests/corrupters/test_orphan_keys.py` |
| Create | `tests/corrupters/_contract_checker.py` |
| Create | `tests/corrupters/impact/test_interval_rule.py` |
| Create | `tests/corrupters/test_contract_rules_declared.py` |
| Create | `docs/sprints/corrupter-grammar/demos/phase_3_contract_rules.py` |

The source step starts the interval rule from `~/.claude/handoffs/s4-design/spikes/review2/runend3.py` (`ENDS`, its 13 cases). It keeps the three series rules in
one statement over `history` that returns which rule each series breaks: they run over every draft now. The goldens are
regenerated once (`FORGE_REGENERATE_GOLDENS=1 uv run pytest tests/corrupters/test_golden_output.py`, which fails by design), then a throwaway script over
`git show HEAD:<path>` proves that each file moved by `defect_manifest_version` and added `contract_rules` members only, and lists every `impact` that moved.
Expected list: empty (§ Predicted moves).

**Tests:**
- Claim 25: the 13 cases of `runend3.py` as intervals of one written fixture (`_intervals.build_run_intervals`: a member type with a lifecycle, holders and
  `engine__queue` waiters, conformant and breaking no rule as written), each broken or not by one act. Through `corrupt`: `overlap` across two
  runs, an opened interval whose run or holder ended, a run ended and restarted in one instant, a mis-pointed member (deactivated before the interval
  ends; a run over before the interval began) declare it; a member in no run, `gap`, `left_before_join`, an exact copy do not. Also: a claim naming
  no lifecycle of the holder's type, a dropped claim column (the record clause still holds), run 9 before run 10, `history` rows past `slice_at`,
  `shift_sim_time` pulling a run's end before the interval's, `drop_events` of a terminal row (none). **Mutant, asked for:** the end looked for only after
  `joined_sim_time` must fail the two over-before-it-began cases.
- Claim 24: `_contract_checker.py` reads a source bundle, a one-operation config's output and its `defects.json` in plain Python (no import from `corrupters.impact`), works
  out each rule's broken subjects and each defect's, and equals `contract_rules` on every one-operation golden case and on the interval fixture. Every
  rule appears at least once, and at least once beside a check code.
- `impact` agreement: `contract_rules` present whenever `impact` is `contract-only`, absent when `none`; the model refuses the opposite, an empty tuple, a repeat
  and another order. `defect_id`, order and counts are equal with the member stripped.
- Statements: the interval rule and the nine rules issue the same number of statements for one draft and for many, and none when no act reaches
  them. `test_scale.py`'s bounds hold unchanged.
- Claim 26, schema half: version 4 stamped; `test_schema_drift_guard` green on the regenerated schema; a manifest with and without the member validates.

### Phase 4: published configs and cleanup (70 min: 25 + 45)

**Claims:** 20, second half. **Demo:** the recipe, run on the bed world, prints its defects by property.
**Steps:** none (single implementer). **Goldens:** none moves.

| Action | File |
|--------|------|
| Modify | `docs/examples/nhs/corrupt.yaml` |
| Modify | `docs/examples/nhs/README.md` |
| Modify | `docs/examples/security-logs/corrupt.yaml` |
| Modify | `docs/recipes/README.md` |
| Create | `examples/recipes/corrupt/outage-across-series/config.yaml` |
| Create | `examples/recipes/corrupt/outage-across-series/expect.yaml` |
| Create | `docs/sprints/corrupter-grammar/demos/phase_4_outage_recipe.py` |

- **nhs:** operation 4 lists the nine `state__<journey>` properties of `patient` (Decision 21 of the doc) and takes the cap of § Predicted moves; the
  header and the README's paragraph take the counts there. It teaches: one feed, one outage, nine journeys.
- **Recipe `outage-across-series`** (bed world): one `drop_events` with `where: {property: [status, headcount, shift]}`, one window, one draw over the union. The
  header follows the corpus's four parts, and its Teaches part shows the other two forms (`[null]`, `{not_in: [...]}`) in a line each. `expect.yaml` names one
  defect per property. It gets its index row (`tests/recipes/test_recipe_index.py`).
- **Cleanup, ruled by control:** security-logs `corrupt.yaml`'s header counts (§ Predicted moves has the right ones); the peak of the
  security-logs row in `docs/architecture/corrupters.md` § The working set (2.814 GiB at 51.9 s; measured 3.20-3.33 GiB at 39 s since), with the same
  figures in `docs/CAPABILITIES.md` ("Corrupt at scale") and the sentence under the table that calls 2.933 GiB the highest.
- The phase reviews' small findings. Time-boxed at 45 min (13% of the sprint); what does not fit is sized and reported.

### Sprint end (not a code phase), 40 min

1. **One whole-diff review** that reads every file, and the **delivery check** (Claims 15-26 and F25, each to its deciding test by file and line, or a gap).
   Fixes, then `make check` once on the final tree.
2. **Two real runs, after the last change to `src/corrupters`, once each**, `~/.claude/handoffs/control2/gate --exclusive`, `/usr/bin/time -f '%e s %M KiB'`, the THP setting recorded,
   emits under `~/.cache/forge-control/emits/4a284c048`, output in the session's scratchpad, deleted afterwards:

   | Run | Proves | Expected | Stop and report when |
   |---|---|---|---|
   | security-logs, packaged `corrupt.yaml` (all twelve operations) | Claim 26's 120 s; the rules over every draft stay under 4 GiB | about 39 s (timing log: 38.6 and 39.0 on 2026-12-15), 3.2-3.4 GiB | over 58 s or 4 GiB; any count off § Predicted moves |
   | nhs, packaged `corrupt.yaml` | Claim 20's header counts; the interval rule on a world with holds | § Predicted moves | any count off the header |

   A count off its prediction has an unnamed cause: find it before READY FOR CI. The run's command is the packaged one, so no script needs a synthetic rehearsal.
3. `Control session: READY FOR CI <sha>`. No compare, no demo runs, no drips over real emits: the nightly does those.

**Total: 340 min (5.7 h)**: merge 10, phases 60 + 80 + 80 + 70, end 40. Sprint A took about 47 min a phase with 7-min gates; phases 2 and 3 each hold
what would have been two of its phases. **One planned handoff, after Phase 2** if the session is large by then, else after Phase 3.

## Claims to phases

| Claim | Phase | Decided by |
|---|---|---|
| 15 | 1 | `tests/reader/test_conformance_structural.py` |
| 16 | 1 | `tests/corrupters/test_empty_bundle.py` |
| 17, 18 | 1 | `tests/exporters/test_queue_column_break.py` |
| 19, 20 (one draw) | 2 | `tests/corrupters/test_where_forms.py` |
| 21, 22, 23 | 2 | `tests/corrupters/test_where_checks.py`, `test_fingerprint.py`, `test_golden_output.py` unchanged |
| F25 | 2 | `tests/exporters/dimensional/test_elapsed.py` |
| 24, 25 | 3 | `tests/corrupters/test_contract_rules_declared.py`, `tests/corrupters/impact/test_interval_rule.py` |
| 26 (version, schema) | 3 | `tests/corrupters/test_manifest_models.py` |
| 20 (nhs's counts), 26 (120 s) | 4, sprint end | the two real runs |

## Predicted moves

From one planning probe (`~/.claude/handoffs/s4-design/spikes/plan-b/`: `predict.py`, `real.log`): main's corrupter with the nine-journey list patched in and R1-R8
evaluated for every draft, over the four worlds with a packaged `corrupt.yaml`, emits `4a284c048`, THP `madvise`. Rule counts are of defects naming the rule.

| World | Defects | `impact` | `contract_rules` gained (cause: version 4) | Bundle |
|---|---|---|---|---|
| nhs | 1,349 -> **2,499**: `dropped_event` 86 -> 1,236; the other three operations as before | C13 603, C6 45, contract-only 1,272, none 579 | `declared-value-holds` 1,237; `one-row-per-record` 26; `record-index-dense` 26; `history-value-changes` 9 | `history` loses 1,236 rows, not 86; the fingerprint moves. Cause: nine journeys (other window centres, since they are drawn over another population) and the new cap |
| security-logs | 53,025, unchanged | unchanged: C6 101, C9 2, C10 3,237, C13 79, C16 1, C17 4,908, C18 10,578, C19 16, C20 6,475, contract-only 23,286, none 12,367 | `history-value-changes` 17,745; `history-time-increases` 8,815; `record-index-dense` 4,405; `one-row-per-record` 4,397; `history-within-slice` 1,786; `engine-column-holds-type` 1. 93 of these defects also carry a code | none |
| retail | 977, unchanged | unchanged: C6 685, contract-only 292 | `one-row-per-record` 247; `record-index-dense` 247; `history-value-changes` 45 | none |
| ride-sharing-marketplace | 585, unchanged | unchanged: C6 218, C13 38, contract-only 13, none 316 | `one-row-per-record` 13; `record-index-dense` 13 | none |

- **`interval-within-holder`: 0 in all four.** Three worlds have no hold or wait; nhs's outage removes state rows only, which can end no run sooner.
- **security-logs' header** says 53,118 and contract-only 23,379; 53,025 and 23,286 are right, every other count in it stands.
- **nhs's outage, for the header and README:** `count: 500` would now be a sample, not a full loss, so the cap becomes **`count: 2000`**, above the 1,236 events the two windows
  hold. They run 16-18 March 2023 (420 events) and 9-11 December 2024 (816), and touch 178 patients. 603 losses are the nine creation rows of each of 67 patients created inside a window (C13);
  45 are a journey's latest change (C6); 9 leave two equal neighbours (`contract-only`); 579 are invisible (`none`). In the dimensional export `fact_pathway_state` is 513 rows
  short (187,301 -> 186,788): ed_attendance 135, outpatient_pathway 84, patient_intake 72, cancer_pathway 57, inpatient_spell 53, diagnostic_request 50, surgical_pathway 40,
  post_discharge_followup 18, fft_survey 4. `fact_booking` still holds 26 ids twice; the first three operations' figures stand.
- **Goldens:** the 145 corrupter `defects.json` move by `defect_manifest_version` and added `contract_rules`; no `run.jsonl` or `base.json` moves, no `impact` moves. No other golden moves.
- **Clean exports, manifests, notices, streams, plays:** none moves, in any world. The nightly's corrupted nhs bundle, and anything exported from it, moves by the first row's cause.
- **Cost:** the probe ran security-logs in 40 s at 3.23 GiB with three statements for the series rules and 3.2 s in the rules; the doc measured 1.6 s with one. nhs 7.8 s, 1.69 GiB.

## Agent rules (every agent prompt carries these)

- Run only the tests of the files you touched, plus pre-commit on them; never a whole suite, never `make check`. The phase gate alone runs it.
- Navigation is cclsp-first (`.claude/worker-protocol.md`); never grep a symbol in `.py`. A timeout at server start is indexing: retry.
- Never write a bare base-format version literal in `src` or `tests`; compare against `SUPPORTED_BASE_FORMAT_VERSION`. (`defect_manifest_version` is
  another number; its tests may state 4.)
- No sprint, phase, claim or decision references in `src` or `tests` comments and docstrings. Correct a docstring you make stale.
- Suites run shuffled; never `-p no:randomly`. Read pytest's own summary line and exit code. Single scripts under `timeout 300`.
- Synthetic fixtures only; real emits are the sprint end's two runs. Never `flock` the gate's lock files.
- Stop your own gated run with plain `kill <pid>`, never `kill -9` and never by pattern. `rm` only a literal path or `"${VAR:?}"` set in the same
  command, never chained after another command. No git stash, push, merge (but for step 0) or tag. Nothing is written in another repo.
- A mutant runs on a copy of `src` (`PYTHONPATH=<copy>/src`, the copy proven to be the one imported), where the reviewer suspects a weak test
  and for the one Phase 3 asks for.
- A phase review lists each file of the diff it read and cites each claim's deciding test by file and line; without that it is re-run.
- A moved golden outside Phase 3, or an `impact` that moves in any phase, is a defect: stop and report.
- Traps: `table.set_column` and a bare DuckDB fetch drop the Arrow field metadata that carries a `UUID`'s type (read through `carry_query`). A DuckDB cursor
  does not inherit its connection's zone. `tests/test_declared_type_splices.py` refuses a `CAST(... AS {type})` outside `cast_to_declared_type`.

## Sprint decisions

1. **The value check moves to a neutral module, `predicate_values.py`.** The doc gives the corrupter the shared check but not the import path. Options: import it
   from `exporters/selection_spine.py` (no move, but the corrupters have no import from `exporters` today, and the spine is about export
   row sets); copy it (two messages to keep in step); move it beside `_sql.py`, whose renderer both sides already use. Chosen: the move. Three source
   modules and two tests change an import. *Would change:* nothing foreseen.
2. **`corrupt`'s `where` over `history.value` compares the typed value** (control's change, 2026-12-15, replacing the text comparison planned here and in the
   doc's § 5). When the `kind` and `property` entries leave exactly one tracked (kind, property) pair, the stored text is read by `read_history_value` in
   that property's declared type (the source sidecar's, as the domain's is) and compared by `render_expression_predicate`: the read an export's
   history grain uses. Otherwise the comparison is of text, as an `elapsed`'s `other_where` that names no single property is. One lookup gives the type to the
   condition and to the load check. Consequences: `'05'` selects a `BIGINT` property's `5`; a stored text the type cannot hold reads NULL, so `[null]` selects it, a
   positive value never does and `{not_in: [x]}` does; an element the type cannot hold is refused at load even where an earlier operation wrote that text (it
   would be refused in an export too), and is reached by `[null]`. A written value the type can hold is still selectable outside its domain (Claim 22).
   *Checked before building:* no packaged `corrupt.yaml` (5 `where`) and no recipe (15) names `value`, so no selection moves.
3. **`kind` is judged before `property`.** The doc refuses the first failing entry in config order, and `property`'s domain depends on `kind`. A misspelt `kind` would
   empty that domain and blame a good `property`. So when the `kind` entry selects no kind, `property` is checked against every kind's
   properties and the refusal names `kind`. *Lost:* reordering the author's entries.
4. **A zoned literal without an offset is UTC in `corrupt`.** Left open by sprint A's decision 19. Options: the emit's own `runtime` zone (agrees with an export that
   takes the default anchor, but not with one that overrides it, and the run's sentinels and retypes would still read UTC); refuse a
   literal without an offset (refuses what exports take); UTC. Chosen: UTC, one zone for the whole run. `corrupt` edits the bundle
   before anyone picks an anchor; an author who means a wall clock writes the offset. No published world has a zoned column.
5. **The refusal over several tables lists the union of closed lists.** The doc says it lists "the declared values and the closest" and does not say whose. The first
   table's alone would print an engine kind's one origin for a typo in a patient's. *Lost:* one block per table (a screen of text for `category: records`).
6. **"Written" columns are those the entry matches among the operation's eligible columns**, by the code that will match them at apply time, not by the pattern
   over all columns. A pattern that cannot write a column must not stop its check.
7. **`contract_rule_drafts` goes; nothing takes candidates.** Keeping the parameter would leave a filter no caller uses.
8. **The manifest model enforces the two guarantees** (`contract-only` has rules, `none` has not). They are what a grader relies on, so a hand-built record that breaks them
   must not load. *Lost:* a test only.
9. **The packaged configs and the cleanup are one phase.** Alone, nhs and the recipe are 25 min. They share the files (corrupt headers, their counts, the docs that quote them)
   and the one source of numbers.
10. **nhs's counts are written from the planning probe and confirmed by the one real run.** Measuring first and writing after would leave nothing to check the prediction against.
11. **No packaged config for `interval-within-holder`.** nhs has the holds, but its lesson is one outage; a hold defect would be a second lesson in it. The fixture and the
    demo show the rule; sprint C's kit meets it on nhs.

## What Doesn't Change

- Every exporter's output, `init`, notices and manifests; `cli.py` and `errors.py`.
- The twelve operations: populations, draws, rewrites, classes, locators. `placement`'s `value` stays one value and unchecked.
- The check oracles C3-C20 and every `impact` they give. `normalize_impact` and the two sentinels.
- `orphan_key`, `base.json`'s `forge_corruption`, the writer, the typed carriage.
- `WhereColumnsExist`'s text (`operation[<i>]: where names unknown column ...`).
- The vendored contract. `tools/every_operation.py` and the merge gate's configs (sprint C).

## Module Changes Summary

| File | Change |
|------|--------|
| `reader/conformance.py` | C8 loses "every branch has a row" |
| `corrupters/engine.py` | the erasure guard deleted |
| `predicate_values.py` | new: the value check and the declared domains, moved; the several-table form |
| `exporters/selection_spine.py`, `dimensional/journey.py` | import the moved check |
| `exporters/dimensional/validation.py` | the same; `other_where` over `value` takes its domain |
| `config/models.py` | `Target.where` takes predicate values |
| `corrupters/selection.py`, `operations/_units.py` | one renderer for `where` |
| `corrupters/where_checks.py` | new: the load checks, `history`'s domains, written columns |
| `corrupters/validate.py` | calls them; threads `written` |
| `corrupters/impact/interval_rule.py` | new: the ninth rule |
| `corrupters/impact/{drafts,contract_rules,resolve}.py` | rule names; every rule for every draft |
| `corrupters/{manifest,manifest_build,__init__}.py`, `defect_manifest.schema.json` | version 4, `contract_rules` |
| `docs/examples/{nhs,security-logs}/`, `examples/recipes/corrupt/outage-across-series/`, `docs/recipes/README.md` | the outage, the counts, the recipe |

## Findings at planning

| Finding | Size | Proposed |
|---|---|---|
| nhs's `count: 500` is below the 1,236 events the nine-journey windows hold: the outage would lose a random 40% and the lesson would be false | small | Phase 4 (cap 2000), caused by the sprint |
| security-logs `corrupt.yaml` header counts | small | Phase 4 (control's ruling) |
| `corrupters.md`'s 2.814 GiB peak, and the same figures in `CAPABILITIES.md` | small | Phase 4 (control's ruling; `CAPABILITIES.md` added because it quotes the same run) |
| `placement: correlated`'s `value` is not checked against a domain: a misspelt value weights nothing, silently, the failure `where` loses here | medium | scheduled into S4 sprint C (control, 2026-12-15) |
| `value: '05'` over a `BIGINT` property's history selects nothing in `corrupt` and a row in an export | small | fixed by this sprint (control's change, decision 2) |
| `docs/migrations/corrupted-bundle-exports.md` and the `corrupt-config` skill describe version 3, equality-only `where` and R1-R8 | small | the fold after sprint C (notes written) |

## Visible to authors and consumers

- Authors of a corrupt config: `where` over a history `value` compares the typed value, as an export's does, when `kind` and `property` leave one property;
  `where` takes lists, `[null]` and `{not_in: ...}`; a misspelt or out-of-domain value is refused at load with the closest declared value, where it selected nothing;
  a bare null is refused; a run that erases everything exits 0.
- Authors of a dimensional config: an `elapsed` `other_where` naming one `property` refuses a `value` outside its declared domain.
- Authors of any config, `corrupt` and every export mode: a `where` element its column's type cannot hold is refused at load, where it failed in DuckDB during the run:
  an integer or a decimal past its type, a digit that is not ASCII, a boolean with a space around it, text holding NUL (Phase 4).
- Authors of a dimensional config: an `elapsed` `other_where` whose entries leave one property by any form (a one-element list, a `not_in`, a kind that tracks one) compares
  and checks `value` in that property's type, where it compared text (Phase 4).
- Readers of `defects.json` (loom, workshop, graders): version 4; `contract_rules` names what `contract-only` breaks, beside codes too. A defect whose only broken rule is the interval one moves from `none` to
  `contract-only`: none in a packaged config, possible in a kit or an author's config over a world with holds.
- `validate` passes an emit with no row (C8).
- nhs students: the packaged corrupted bundle is another one: an outage over all nine journeys, 2,499 defects. New recipe `outage-across-series`.
- No `init` proposal, clean export, manifest or notice changes.
