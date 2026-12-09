# Sprint: references-timelines-intervals

Doc 6 sprint 3. Design: `docs/architecture/pending/corrupters-over-declared-types.md`
("the doc"), Decisions 11, 12, 16 and 20. Cut: `docs/sprints/corrupters-over-declared-types-cut.md`,
row 3. Sprint 2 (`defect-model-v2`, tag `base-format-15-24` = b1cc5ee) handed on its
decisions 13 (the `distort_intervals` overlap golden) and 15 (claim 20's reference lines).

## Purpose

Corrupters treat an any-kind reference as the one edge it is, keep their member timelines
keyed on identity, and run on fixtures that are conformant by the contract's text, so a
workshop author's `null_cells`, `dangle_reference` and `mispoint_reference` on a decision
log's `subject` produce the defects a producer could make, and an `overlap` on a member
held twice is found.

## Scope

**Capabilities touched:**
- corrupters: any-kind references as one edge (Decision 11: eligibility for every column
  class, `null_cells`' three-column write, `dangle_reference` keeping `ref_kind__`,
  `mispoint_reference` drawing from the row's own kind); the identity invariant's negative
  tests (Decision 12); member timelines on identity, finished (Decision 16, after sprint 2's
  P2-b); conformant corrupter fixtures (Decision 20: `history_series` without its post-slice
  row, `membership_intervals` and `oncall` retired, a declaration-backed interval emit).

**Not included:** typo'd reference ids, fixed or any-kind (owner ruling: their own design
later; value operations on reference ids stay refused); the writer's `forge_corruption`
marker and `row_census` (sprint 4); the bed world's extensions, the recipes' rewrite and
the corrupt-config skill (sprint 5; the three interval recipes and the 13 other ledgered
recipes stay ledgered for it).

## Breaking Changes

- **Any-kind reference columns leave the payload classes.** `mutate_cells`,
  `duplicate_rows` (jitter and conflict mutation), `insert_rows` resample and
  `schema_drift` refuse an any-kind `prop__<name>` at validate time with the class's
  existing error, naming the column as a reference. A config that mutates
  `records__engine__decision.prop__subject` (accepted today, declaring C17, C18) now raises
  `CorruptValidationError`. Doc § Configuration already lists the refusal.
- **`dangle_reference` and `mispoint_reference` accept any-kind references** (refused today:
  "matches no eligible column").
- **`null_cells` on an any-kind reference writes all three encodings NULL** (today only
  `prop__<name>`), so the defect declares C18, not C7 and C18.
- **`is_mutable_column`'s signature** takes the column spec instead of its `references`
  value (internal; two callers in `validate.py`, one test).
- **Test fixtures.** `build_membership_intervals` and the `oncall` type are deleted;
  `history_series` loses its row past `slice_at`. Every `hs-*` golden moves (phase 1).

## Success Criteria

- [ ] Claims 17, 20 (reference lines), 23–27, 29 (`left_before_join`'s half), 33
      (unit-test emit), 34, 40, 44 (S3's part) and 56 each have a deciding test.
- [ ] The overlap golden `ivl-distort-overlap` exists and declares at least one
      `overlapping_interval` defect (sprint 2 decision 13 closed).
- [ ] The port ledger has no `corrupters:` key; its count is 184 (191 − the 7 distort
      entries), plus or minus any entry named in a phase note.
- [ ] `git diff b1cc5ee -- tests/corrupters/golden` shows only phase 1's `hs-*` move,
      phase 2's new `ivl-distort-overlap` and phase 3's `cspan-null-engine-any-kind`, each
      classified by its phase demo.
- [ ] No `membership_intervals`, `oncall` or format-13 author collection
      (`membership__actor__oncall`, `membership__actor__appointments`,
      `membership__patient__visits`, `membership__oncall__…`) under `tests`.
- [ ] The sprint-end `gate make check` on the final committed tree is as green as the
      ledger says.

## Contracts

Signatures and behaviour only; the implementer writes the code.

### Eligibility (`src/fabulexa_forge/corrupters/validate.py`)

```python
def is_records_reference(col: "ColumnSpec") -> bool:
    """Whether `col` is a records reference edge's id column.

    A records `prop__<name>` column whose sidecar entry carries `references` (a fixed
    reference) or `references_kind_column` (an any-kind reference). The one test every
    column class uses to tell an edge from payload (Decision 11).

    Args:
        col: The column's current (evolved) ColumnSpec.

    Returns:
        True iff `col.name` starts with `prop__` and `col.references` or
        `col.references_kind_column` is set.
    """


def is_reference_column(col: "ColumnSpec") -> bool:
    """ReferenceColumns: a `member__<f>__id` column or `is_records_reference(col)`.
    Behaviour change: an any-kind `prop__<name>` is now a reference column."""


def is_mutable_column(col: "ColumnSpec", category: str) -> bool:
    """MutableColumns name class (signature change: takes the ColumnSpec).

    True iff the column is a records `prop__*` that is not `is_records_reference`, a
    records `presentation_id`, a membership `elem__*`, or `history.value`. Used by
    `mutation_eligible_columns`, `conflict_eligible_columns` (through it) and
    `insert_eligible_columns`.
    """


def is_jitter_eligible(col: "ColumnSpec") -> bool:
    """JitterColumnsNumeric. Behaviour change: refuses every `is_records_reference`
    column by declaration, never by its DuckDB type."""


def _is_drift_eligible(col: "ColumnSpec") -> bool:
    """DriftColumnsNonStructural. Behaviour change: a records `prop__*` is eligible only
    when it is not `is_records_reference` (Decision 17's "not a reference (fixed or
    any-kind)")."""
```

### The edge (`src/fabulexa_forge/corrupters/operations/_units.py`)

```python
def records_reference_sibling(column: str, col_spec: "ColumnSpec") -> str | None:
    """The `ref_index__<name>` sibling of a records reference `prop__` cell.

    Behaviour change: returned for an any-kind reference too (any
    `is_records_reference` column); None for a membership `member__<f>__id` or a
    non-reference column.
    """


def records_reference_kind_column(col_spec: "ColumnSpec") -> str | None:
    """The `ref_kind__<name>` column of an any-kind reference edge.

    Args:
        col_spec: The reference column's current ColumnSpec.

    Returns:
        `col_spec.references_kind_column` for an any-kind `prop__<name>`; None for a
        fixed reference, a membership column or a non-reference column.
    """


def reference_target_kind(
    column: str, col_spec: "ColumnSpec", content: "pa.Table", row_pos: int
) -> str | None:
    """The records kind one row's reference cell points into, or None to filter it out.

    Replaces `dangle_reference._resolve_target_kind` and `mispoint_reference`'s copy
    (one rule for the three edge shapes). None when the id is NULL. A
    `member__<f>__id` reads its `member__<f>__kind` partner; an any-kind
    `prop__<name>` reads the row's `ref_kind__<name>` value; either is None when that
    kind value is NULL (an unresolvable edge cannot be dangled or mispointed). A fixed
    reference returns `col_spec.references`.

    Args:
        column: The reference column's current name.
        col_spec: The column's current ColumnSpec.
        content: The canonically ordered population content.
        row_pos: The row's 0-based canonical-order position.

    Returns:
        The row's target records kind, or None when population-filtered.
    """
```

### Operations

- `NullCellsCorrupter.apply` (`operations/null_cells.py`): a records reference cell's
  defect writes the edge: `prop__<name>` and `ref_index__<name>`, and `ref_kind__<name>`
  for an any-kind reference, all NULL, one draft carrying a `CellAct` per written cell.
- `DangleReferenceCorrupter.apply` (`operations/dangle_reference.py`): any-kind cells are
  eligible; the target kind comes from `reference_target_kind`; `n` is minted per target
  kind (as today); writes `prop__<name>` ← `__dangling__<n>` and `ref_index__<name>` ←
  `-(n+1)`; `ref_kind__<name>` is never written. Population filter (3) (the target kind's
  records table present in the working set) is unchanged.
- `MispointReferenceCorrupter.apply` (`operations/mispoint_reference.py`): any-kind cells
  are eligible; the donor is drawn from `records__<reference_target_kind(...)>`, the
  row's own `ref_kind__` value, which stays unchanged; writes `prop__<name>` and
  `ref_index__<name>` from the donor. The constrained (`created_after_reference`) path is
  unchanged.
- `distort_intervals._location` (`operations/distort_intervals.py`): builds the locator
  from the unit's operation-start row (`pre_row`), the row's identity, which no mode
  writes. Membership keys are `fork_path, record_id, join_index`, so a
  `left_before_join` locator equals the row's pre-operation keys (claim 29). Docstrings
  lose "post-corruption coordinate". No other behaviour change: Decision 16's element
  fields already exclude `join_index` (sprint 2's P2-b).

### Fixtures (`tests/corrupters/_intervals.py`, new)

```python
def build_interval_timelines(dest: Path) -> None:
    """Build the conformant, declaration-backed interval emit (Decision 20).

    Written through `write_emit`, so the sidecar's registries and declarations come from
    the one fixture authority. One owner per edge case, every interval with
    `left_sim_time > joined_sim_time` or NULL, `join_index` dense per owner in join
    order, every member a records row:
    - claim 33's shape: one owner holding one member twice with the same element values
      (`join_index` 0 and 1, both closed, B's span >= 2): one timeline, one `overlap`
      pair;
    - a closed then an open interval of one member (B's boundary reads as `slice_at`);
    - a lone closed interval of span >= 2 (`gap` and `left_before_join` populations);
    - a lone open interval (in no population);
    - co-joining siblings: two members joining one owner at one instant (two timelines);
    - a NULL versus a non-NULL element value (two timelines);
    - a pair whose rows fall on either side of a `where` boundary on a non-identity
      column.
    `validate` reports no failing check.

    Args:
        dest: The emit directory; created when absent.
    """


def build_join_order_pair(dest: Path, row_1_joined: int) -> None:
    """Build claim 34's emit: one owner, one member, rows at `join_index` 0 and 1.

    Row 0 is closed with `left_sim_time` L; row 1 joins at `row_1_joined` (> row 0's
    join). `row_1_joined < L` makes `left_before_join` on row 0 raise its join above
    row 1's (C20 beside C10); `row_1_joined > L` keeps C10 alone. Conformant either way.

    Args:
        dest: The emit directory; created when absent.
        row_1_joined: Row 1's `joined_sim_time`.
    """
```

## Phases

Every phase: pre-commit on the touched files; the gate named in the phase, in shuffled
order (pytest-randomly's default; never `-p no:randomly`, not even while debugging); a
review that lists each file of the diff it read in full and cites, for each claim of the
phase, the deciding test by file and line (an approval read through greps, or without
that list, is re-run, not counted). Report gate minutes in the phase note.

**Agent rules (in every agent prompt).** Never a bare base-format version literal in a
test or source file (compare against `SUPPORTED_BASE_FORMAT_VERSION`). Read pytest's or
make's own summary line and exit code, never a trailing `tee`'s or echo's. A DuckDB
cursor does not inherit its connection's time zone. `rm` only a literal path, or
`"${VAR:?}"` of a variable set in the same command; never a command substitution, a path
read from a file, or an `rm` chained after another command. Single tests and one-off
scripts under `timeout 300`; a longer bound needs a reason in the status file, written
before the run. Full `make check` only through `~/.claude/handoffs/control2/gate make
check`; any real-emit run only through `~/.claude/handoffs/control2/gate --exclusive`
(none is planned). Kill a process by PID, never `pkill -f`. A mutant check edits a copy,
or edits and restores the file and proves the restore with `cmp` against `git show
HEAD:<path>`. Parallel agents in one worktree get disjoint file lists (sprint 2: two
agents wrote `operations/_acts.py` at once). Navigate Python symbols with cclsp (a hook
blocks symbol-shaped grep over `.py`).

**The ledger rule.** Every phase runs the ledger entries of the files it touched with
`--runxfail` before it commits; an entry that now passes is read, removed from
`tests/port_ledger.yaml` and named in the phase note. A strict XPASS in a gate is that
rule firing, never a reason to re-ledger. No phase adds a ledger entry.

**The golden rule.** `FORGE_REGENERATE_GOLDENS=1` is used only in phase 1 (the `hs-*`
cases), phase 2 (the one new case, `ivl-distort-overlap`) and phase 3
(`cspan-null-engine-any-kind` only). Any other golden that changes is a defect in the
phase. Each phase demo classifies the golden diff against the phase's start commit
(`git show <start>:<path>`) and exits non-zero on an unclassified difference.

**The corrupter floor** (about 7 min at sprint 2's end):
`uv run pytest tests/corrupters tests/recipes/test_corrupt_recipes.py tests/test_cli_corrupt.py tests/integration/test_corrupt_source.py tests/integration/test_corrupt_base.py -q`.
No phase changes a shared surface (sprint decision 8), so no phase takes the full
`make check`; the sprint end does.

**For-fold note.** Each phase updates `~/.claude/handoffs/corrupters/for-fold/references-timelines-intervals.md`
with every change an author or consumer reads, before and after.

### Phase 1: `history_series` without its post-slice row

**Delivers:** Decision 20's first bullet. `history_series` drops "Alice-future" (a001
`name` at 150, past `slice_at` 100). No `src` change, so every golden difference is the
fixture's (sprint decision 3). The C6 pre-slice gate the row exercised is exercised by a
`shift_sim_time` offset that moves a row past `slice_at`. Three tests that named or drew
the row are restated (sprint decision 5).

**Demo:** Asserts `git diff <start> -- src` is empty. Classifies the golden diff against
the phase start: (a) only `hs-*` cases differ; (b) each `hs-*` `base.json` differs only
in `history`'s `rows` (19 → 18); (c) each `hs-*` `defects.json` differs in
`source.sidecar_sha256`; (d) each `hs-*` `run.jsonl` lacks the Alice-future row;
(e) any further difference (a defect, its impact or id, a `counts` entry, another
`run.jsonl` row) only in a case whose config has an operation targeting `history` or
`records__actor` (the tables whose draws or C6/C11/C13 reads include a001's `name`
series). It prints the count per category and exits non-zero on anything else. Then runs
the shift-past-`slice_at` config and prints its declared impact beside `validate`'s
failing set.

**Contracts:** none (fixture and tests).

**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Modify | `tests/reader/_fixtures_build.py` |
| Modify | `tests/corrupters/test_history_series_fixture.py` |
| Modify | `tests/corrupters/test_agreement.py` |
| Modify | `tests/corrupters/golden/hs-*/` (72 cases, regenerated) |
| Modify | `examples/recipes/corrupt/clock-skew-and-collisions/config.yaml` |
| Modify | `examples/recipes/corrupt/clock-skew-and-collisions/expect.yaml` |
| Modify | `examples/recipes/corrupt/event-outage-window/expect.yaml` |
| Create | `docs/sprints/references-timelines-intervals/demos/phase_1_history_series.py` |

**Tests:**
- `_series_history` loses the 150 row; `build_history_series`' and `_series_history`'s
  docstrings drop "one event past slice_at".
- `test_history_series_fixture.py`: `test_at_least_one_event_past_slice_at` becomes
  `test_no_history_row_past_slice_at` (claim 40's first part); the other four pass
  unchanged.
- `test_agreement.py`: `test_drop_contract_only_validate_fully_passes` becomes
  `test_drop_mid_series_declares_none_validate_fully_passes`: the same config, `declared
  == {"none"}`, `failing == set()`. (The old `contract-only` was the source's own R3
  break, the post-slice row, attributed to a drop in its series; probed while planning:
  the same `sim_time` 60 row is dropped before and after.)
- `test_agreement.py`: new `test_shift_past_slice_at_trips_c6_pre_slice_gate`: a
  `shift_sim_time` offset on a001's `name` row at 90 to past 100; `validate` fails C6
  (the records cell no longer equals the latest pre-slice value) and the manifest
  declares it; the agreement harness's equality holds (sentinels aside).
- `clock-skew-and-collisions`: its `collide_future_name_event` operation targets a
  pre-slice `name` row (renamed `collide_name_event`); `expect.yaml` takes the impacts the
  oracles declare, each listed in the phase note.
- `event-outage-window`: config unchanged; `expect.yaml`'s impact `contract-only` →
  `none` (same cause as the agreement test).
- Every `hs-*` golden regenerated; every other golden byte-identical.
- Gate: the corrupter floor (about 7 min).

### Phase 2: Member timelines on identity; the interval emit; `membership_intervals` and `oncall` retired

**Delivers:** Decision 16 finished and pinned (claims 17, 29's half, 33, 34, 56), the
overlap golden (sprint 2 decision 13), Decision 20's second bullet, and the seven
distort ledger entries cleared. `distort_intervals`' locator is built from the
operation-start row. The interval tests move onto `build_interval_timelines`; the
recipe suite's emit becomes `build_history_series` until sprint 5 rewrites the recipes.
Every format-13 author collection name leaves `tests` (claim 40).

**Demo:** Builds `build_interval_timelines` and prints its member timelines, then runs
`overlap`, `gap` and `left_before_join` at `rate: 1.0` and prints, per mode, each
defect's locator and impact and `validate`'s failing set, asserting no rewritten row has
`left_sim_time == joined_sim_time` and that `overlap` and `gap` leave C10 and C20
passing. Runs claim 34's two emits and prints C10 alone versus C10 with C20. Runs the
mutant: with `join_index` put back into the element fields (an edited copy of the
module loaded under another name, or the file edited and restored with `cmp`), claim 33's
emit yields no `overlap` pair. Classifies the golden diff against the phase start: every
existing golden byte-identical; `ivl-distort-overlap` is the only new case.

**Contracts:** `distort_intervals._location`; `build_interval_timelines`,
`build_join_order_pair`.

**Steps:** `source → author (test_distort_intervals.py) → author (test_agreement.py, ledger) → author (retire and rename)`

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/corrupters/operations/distort_intervals.py` |
| Create | `tests/corrupters/_intervals.py` |
| Modify | `tests/corrupters/_golden_cases.py` |
| Create | `tests/corrupters/golden/ivl-distort-overlap/` (`run.jsonl`, `base.json`, `defects.json`) |
| Modify | `tests/corrupters/operations/test_distort_intervals.py` |
| Modify | `tests/corrupters/test_agreement.py` |
| Modify | `tests/port_ledger.yaml` |
| Modify | `tests/reader/_fixtures_build.py` |
| Modify | `tests/recipes/test_corrupt_recipes.py` |
| Modify | `tests/config/test_corrupt_config.py` |
| Modify | `tests/exporters/base/test_plan.py` |
| Create | `docs/sprints/references-timelines-intervals/demos/phase_2_identity_timelines.py` |

**Tests:**
- *Source step*: `_location` from `pre_row`; docstrings. `tests/corrupters/_intervals.py`
  (both builders). `_golden_cases.py`: fixture `INTERVALS = "interval_timelines"` in
  `FIXTURE_BUILDERS`; case `ivl-distort-overlap` (`distort_intervals`, `category:
  membership`, `rate: 1.0`, `mode: overlap`), captured with `FORGE_REGENERATE_GOLDENS=1`
  for that case only. `bed-distort-overlap` stays (zero defects: the bed world has no
  member held twice until sprint 5 extends `t002`; sprint 5 moves it, named). The demo.
- *Author, `test_distort_intervals.py`*:
  `test_fixture_is_c1_c12_conformant_and_yields_documented_populations` (ledgered)
  re-pointed to `build_interval_timelines`, its documented populations restated for that
  emit and renamed `test_interval_emit_is_conformant_and_yields_documented_populations`;
  `test_engine_end_to_end_preserves_rows_and_structural_conformance` (ledgered)
  re-pointed; claim 33 `test_claim_33_member_held_twice_forms_one_timeline_and_one_overlap_pair`;
  claim 34 `test_claim_34_left_before_join_declares_c20_beside_c10_only_when_join_rises_past_successor`
  (both `build_join_order_pair` emits); claim 17
  `test_claim_17_no_mode_writes_a_zero_width_interval` (each mode at `rate: 1.0` on
  `build_interval_timelines` and on each of the bed world's three membership tables:
  every rewritten row has `left_sim_time > joined_sim_time`; inverted rows compare their
  rewritten values); claim 29 `test_claim_29_left_before_join_locator_keys_equal_pre_operation_keys`.
- *Author, `test_agreement.py` and the ledger*: the five distort entries
  (`test_family_e_containment_holds` ×3, `test_distort_left_before_join_fails_c10`,
  `test_distort_overlap_and_gap_validate_fully_passes`) re-pointed to
  `build_interval_timelines`, their configs re-targeted from `membership__actor__oncall`
  to the emit's table and owners; claim 56
  `test_claim_56_overlap_and_gap_never_fail_c10_or_c20` (each on
  `build_interval_timelines` and the bed world). The seven entries run with `--runxfail`
  first, then leave the ledger; the `corrupters:` key goes with them (claim 44's S3 part).
  If an `overlap` fails a check other than C10 or C20 on the new emit (none expected:
  over-allocation is legal), the "validate fully passes" test asserts agreement and
  C10, C20 passing, and is renamed to say so.
- *Author, retire and rename*: `_fixtures_build.py` loses `build_membership_intervals`,
  `_series_oncall`, `_oncall_intervals` and `_write_series`' `with_oncall`.
  `test_corrupt_recipes.py`'s emit fixture becomes `build_history_series`, its docstring
  restated (the three interval recipes stay ledgered for sprint 5; probed while
  planning: no other recipe test changes). `test_corrupt_config.py`'s
  `membership__actor__oncall` strings become `membership__team__capacity__holders`
  (parse-level tests; the table name is only a string there). `test_plan.py`'s
  hand-built `membership__patient__visits` becomes a format-15 collection
  (`membership__patient__presence__claims`), its docstring with it.
- Claim 40 search (in the demo): no `membership_intervals`, `oncall` or format-13
  collection name under `tests`.
- Gate: the corrupter floor plus `tests/config/test_corrupt_config.py
  tests/exporters/base/test_plan.py` (about 7.5 min).

### Phase 3: Any-kind references as one edge; the identity columns named

**Delivers:** Decision 11 (claims 23–26), Decision 12's negative tests (claim 27) and
claim 20's reference lines (sprint 2 decision 15). Rebuild first: the identity matrix and
the five reference lines that hold on today's code land green before the change; then
the predicates, the edge helpers and the three operations change; then the new claims.

**Demo:** On the conformance spanning fixture, runs `null_cells`, `dangle_reference` and
`mispoint_reference` on `records__engine__decision.prop__subject` and prints the three
encodings of each touched row before and after, each defect's impact and `validate`'s
verdict on C7, C17, C18. Shows `mutate_cells` on the same column refused with the
class's error. Classifies the golden diff against the phase start: only
`cspan-null-engine-any-kind` differs; its `base.json` is identical; its `run.jsonl`
differs exactly in `ref_kind__subject` and `ref_index__subject` of the nulled row, now
NULL; its `defects.json` differs exactly in that defect's impact (`["C7", "C18"]` →
`["C18"]`), its `defect_id` if the impact feeds it, and `counts.by_impact`. Exits
non-zero on anything else.

**Contracts:** Eligibility; the edge; Operations (null, dangle, mispoint).

**Steps:** `author (rebuild first) → source (Decision 11) → author (claims 23–26 and the decision lines)`

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/corrupters/validate.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/_units.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/null_cells.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/dangle_reference.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/mispoint_reference.py` |
| Modify | `tests/corrupters/test_selection.py` |
| Modify | `tests/corrupters/golden/cspan-null-engine-any-kind/` (regenerated) |
| Modify | `tests/corrupters/test_validate_config.py` |
| Modify | `tests/corrupters/test_engine_written_targets.py` |
| Create | `tests/corrupters/test_any_kind_references.py` |
| Modify | `tests/corrupters/operations/test_null_cells.py` |
| Modify | `tests/corrupters/operations/test_dangle_reference.py` |
| Modify | `tests/corrupters/operations/test_mispoint_reference.py` |
| Create | `docs/sprints/references-timelines-intervals/demos/phase_3_any_kind_edge.py` |

**Tests:**
- *Author, rebuild first (green on today's code)*: `test_validate_config.py` claim 27,
  one parametrized test over (identity column × writing class): `fork_path`,
  `record_id`, `record_index`, `origin`, `origin_number`, `ref_kind__<name>`,
  `ref_index__<name>` (records tables) and `join_index` (membership) against
  `null_cells`, `mutate_cells` (each type gate the column's type passes), `duplicate_rows`
  jitter, `duplicate_rows` conflict mutation, `insert_rows` resample, `schema_drift`
  rename, retype and drop; each refused with the class's error (all eight are refused
  today; tests exist for four pairs only). `test_engine_written_targets.py`: claim 20's
  five reference lines that hold today, one parametrized id each: `capacity__queue`
  dangle (C6, C17) and mispoint (C6) on the bed world; the parent link's null (C19),
  dangle (C17) and mispoint (`none`) on the conformance spanning fixture (probed while
  planning: each declares exactly this); plus the parent link's mispoint C19 branch on
  a small `write_emit` emit whose only donor makes the new link collide inside its origin
  group (doc fix 1).
- *Source*: the contracts above; `test_selection.py`'s `is_mutable_column` call adapts
  to the new signature (one line); `cspan-null-engine-any-kind` regenerated; the demo.
- *Author, claims*: `test_any_kind_references.py` on the conformance spanning fixture:
  claim 23 (`null_cells` writes the three encodings NULL in one defect; C7 passes, C18
  fails; declares exactly C18); claim 24 (`dangle_reference` keeps `ref_kind__subject`,
  writes `__dangling__<n>` and `-(n+1)`, declares C17 and what the oracles find beside it,
  the doc's table says C18); claim 25 (`mispoint_reference` draws its donor from
  `records__<ref_kind__subject>`, C17 passes); a row whose `ref_kind__` is NULL (built
  by a preceding `null_cells` on the same column) is filtered out of dangle and
  mispoint. Claim 26 in `test_validate_config.py`: `mutate_cells`
  (each gate), jitter, conflict mutation, `insert_rows` resample and `schema_drift`
  (rename, retype, drop) on `prop__subject` and on the tracked any-kind
  `records__engine__queue.prop__head`, each refused naming the column as a reference.
  `test_engine_written_targets.py`: claim 20's decision lines (`prop__subject` dangle,
  null). Operation unit tests: `test_null_cells.py` (the three-column write, the acts),
  `test_dangle_reference.py` (`n` per target kind across a fixed and an any-kind column
  pointing into one kind; `ref_kind__` unwritten), `test_mispoint_reference.py` (donor
  pool by the row's kind). Both unit files: a NULL `ref_kind__` and a kind whose records
  table is absent from the working state (a `CorruptState` built without it) are
  filtered out. Any test of today's
  behaviour that asserted an any-kind column as payload (a mutate or drift on it) is
  restated as a refusal and named in the phase note.
- Gate: the corrupter floor (about 7.5 min).

## Sprint end

`~/.claude/handoffs/control2/gate make check` once on the final committed tree: the
port-ledger check and the acceptance gate (about 19 min at sprint 2's end). Report
anything it caught that a phase gate missed, and every phase's gate minutes. The ledger
holds 184 entries plus or minus any named move; no `corrupters:` key, no in-scope `cli:`
or `integration:` entry (claim 44's S3 part). `git diff b1cc5ee --
tests/corrupters/golden` shows only the three classified moves. No `membership_intervals`,
`oncall`, `_resolve_target_kind` or format-13 author collection under `tests` or `src`.
The delivery check maps every claim of the cut's S3 row to its deciding test by file and
line, or lists it as a gap. The for-fold note names every change an author or consumer
reads. No GitHub CI (sprint branches get none); control runs the Kafka rig at accept.

## Sprint decisions

1. **Three phases, ordered by cause.** Phase 1 changes only a fixture, phase 2 only the
   interval surface, phase 3 only the reference surface; each moves the goldens of its
   own cause and nothing else. History first because it is the cheapest and its 72-case
   move is cleanest with `src` untouched. Options: one phase per claim group (lost: claim
   27 and Decision 11 edit the same predicates, and claims 17/33/34/56 share one emit);
   intervals and history in one phase (lost: two golden causes in one diff). *Would change
   the call:* phase 3 overrunning by half; its last author step then becomes a phase 4 on
   the same tree.
2. **The overlap golden comes from claim 33's emit, as a new golden fixture.** Probed
   while planning on b1cc5ee: `overlap` at `rate: 1.0` over `category: membership` finds
   no pair on any of the four golden fixtures (`history_series`, the bed world, both
   spanning fixtures); `gap` and `left_before_join` do. P2-b makes the pair reachable only
   where a member is held twice with equal elements, which no existing fixture has. So
   `build_interval_timelines` joins `FIXTURE_BUILDERS` and `ivl-distort-overlap` pins
   the pair. `bed-distort-overlap` (zero defects) stays as the honest record of the bed
   world until sprint 5's `t002`. Options: wait for sprint 5's bed world (lost: Decision
   16 would ship without an overlap golden, the gap sprint 2 deferred to here); extend an
   existing fixture (lost: the spanning fixtures feed every area's tests, a shared-surface
   change for one golden). *Would change the call:* none.
3. **Goldens move once per cause, each move classified by its phase demo.** Phase 1
   regenerates the 72 `hs-*` cases with `src` unchanged (proven by the demo), phase 2
   adds one case, phase 3 regenerates one. The brief's alternative, one regeneration at
   the sprint end with one classifier, lost: one diff mixing a fixture cause and an
   operation cause can only be classified by attributing each difference to a cause by
   hand. *Would change the call:* none.
4. **What Decision 16 still changes after P2-b.** P2-b put `join_index` among the
   structural columns, which was Decision 16's only semantic change. What remains is one
   line (the locator from the operation-start row, which states claim 29's half instead
   of relying on equal keys), the docstrings that still say "post-corruption
   coordinate", and the evidence: claims 17, 33, 34, 56 with a killed mutant for 33, and
   the conformant interval emit the seven ledgered tests move onto. The three modes'
   populations and rewrites are unchanged, as the doc says. *Would change the call:*
   claim 34 finding the C20 oracle silent on a raised join (then the C20 oracle is
   fixed in phase 2, named).
5. **Three tests that drew the post-slice row are restated, not ledgered.** Probed while
   planning (row removed, floor and reader suites): 76 failures, 72 of them the `hs-*`
   goldens; the others are the fixture's own past-slice assertion, the agreement
   test `test_drop_contract_only_validate_fully_passes`, and the passing recipes
   `clock-skew-and-collisions` (it names `sim_time: "150"`) and `event-outage-window`.
   The agreement test and `event-outage-window` declared `contract-only` because the
   source itself broke R3 and the contract-rule oracle attributed that break to a drop
   in the same series; on a conformant fixture the same drop declares `none`, which is
   right. Options: ledger the two recipes for sprint 5 (lost: as sprint 2 decision 11,
   hides recipe regressions for two sprints); keep the row (lost: claim 40, and it is
   the false `contract-only`'s cause). *Would change the call:* none.
6. **One edge rule: `is_records_reference` in `validate.py`, `reference_target_kind` in
   `_units.py`.** Every class today asks `col.references is not None`; five predicates
   would each grow a second clause. One predicate states Decision 11's "every rule that
   treats a fixed reference as one edge now treats an any-kind reference the same way"
   once. `reference_target_kind` replaces the two copies of `_resolve_target_kind` in
   `dangle_reference` and `mispoint_reference`, since both now read a kind from the row
   for two of the three edge shapes. Options: a `ColumnSpec.is_reference` property in the
   reader (lost: a shared-surface change and a full `make check` for a corrupter rule;
   the reader has no use for it today); per-operation clauses (lost: the drift between
   copies is how the payload gap arose). *Would change the call:* an exporter needing the
   same test, which would move it to the reader then.
7. **Claim 20's reference lines.** Probed on b1cc5ee with each line's operation at
   `rate: 1.0`: `capacity__queue` dangle → C6, C17 and mispoint → C6 (bed world); the
   parent link's null → C19, dangle → C17, mispoint → `none` (conformance spanning, one
   linked row): all five as the doc says, so they are tests only, landed before the
   change. The parent link's mispoint C19 branch ("when the new link collides inside the
   origin group") cannot be reached on the spanning fixture's single linked row; it gets
   a small `write_emit` emit (doc fix 1). `engine__decision.prop__subject` dangle is
   refused today ("matches no eligible column") and its null declares C7, C18; both move
   with Decision 11, decided in phase 3's last step: dangle declares C17 (and C18 if the
   oracle finds it, as the doc's table says), null declares C18.
8. **No phase changes a shared surface.** Phases 1 and 2 edit
   `tests/reader/_fixtures_build.py`, but only `history_series`' and
   `membership_intervals`' functions, whose callers (cclsp) are the corrupter, CLI,
   integration and recipe tests, all on the floor; `build_spanning` and every function
   another area calls are untouched. Phase 2's renames in `tests/config` and
   `tests/exporters/base` add those two files to its gate. `tests/_support`, the reader,
   `exporters/_shared` and the fold builders are untouched. *Would change the call:* a
   phase needing to edit a function another area calls; that phase then takes the full
   `gate make check`.
9. **The recipe suite runs on `history_series` until sprint 5.** Retiring
   `membership_intervals` leaves the recipe test without its emit; the bed world is sprint
   5's (the recipes are rewritten for it). Probed: with the fixture switched, the 16
   ledgered recipe tests still fail as ledgered and no passing one changes beyond decision
   5's two. *Would change the call:* none.
10. **Claim 40 reaches beyond `tests/corrupters`.** The cut's gate reads "no format-13
    author collection under `tests`"; two files outside the corrupter area name one
    (`tests/config/test_corrupt_config.py`, as a string in parse tests;
    `tests/exporters/base/test_plan.py`, a hand-built sidecar). Both are mechanical
    renames, fixed in phase 2 with their files added to its gate. The export recipe
    `examples/recipes/exclude-kinds-tables/config.yaml` also names one; it is not a test
    and not this doc's, listed for control.
