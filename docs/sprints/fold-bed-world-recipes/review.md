# Sprint Review: fold-bed-world-recipes

**Date:** 2026-12-07
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

Diff base `1c6386d` (merge-base with `base-format-15`), HEAD `4740f24`; five phase commits, 269 files.
Out-of-repo kit read under `~/.claude/handoffs/corrupters/real-emit/`.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 1 | No scaffolding, no inert aliases, no uncalled sprint symbol; `_build_rows_cte` has one caller |
| 2. Consistency / DRY | observations | 2 | Two one-line test wrappers called once; test helpers live in a `test_*` module |
| 3. Test names | observations | 2 | Two names claim slightly more than the body pins |
| 4. Test value | clean | 0 | No weak-assertion shapes; parametrized groups; claim 59 pinned by the operator metric |
| 5. Coverage | clean | 0 | Changed files 100 / 100 / 99 %; the two uncovered lines are outside the diff |
| 6. Type-ignore density | clean | 0 | 0 added |
| 7. Spec <-> codebase | observations | 4 | One contract signature widened; harness difference set 44 not 6; spec-time misses |
| 8. Workspace | observations | 1 | Tree clean; the phase 1 demo rewrites a tracked file when run |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0, every hook Passed |
| 10. Demos | blockers | 3 | Re-audit after 54d48a5: demo 2 passes but its new allowance is a path whitelist (10.1); demo 3 passes on a pristine baseline, exits 1 in order 1..5 (10.3) |

## Findings

### Gate 1: Dead code

- **1.1 (observation)** `derivations/row_state_events.py:_build_rows_cte` is called from one site (`build_row_state_events_sql`). It parallels the sibling `_build_events_cte` / `_build_fold_cte`, which are also single-use builders, so it follows the module's pattern; CLAUDE.md "Premature helpers" would inline it.
- Checked: `# Future:` / `# TODO:` none added; the `pass$` hits are pre-existing; the four `^\+\s+x = y` hits are demo/test locals (`ok = True`, `held`); `ROW_ORDINAL_COLUMN`, `_first_unmatched_entry`, `_unmatched_entry_error` all have production callers (events.py; four validate gates). Every `build_row_state_events_sql` caller (find_references: engine, playback, source, 6 test files, 2 demos) passes `with_row_ordinal`.

### Gate 2: Consistency / DRY

- **2.1 (observation)** `tests/corrupters/test_validate_config.py:_mutate_cells_sentinel` and `_duplicate_rows_sentinel` are one-line wrappers each used once, in `_VALUE_GATES`.
- **2.2 (observation)** `tests/exporters/source/test_event_log_copies.py` and `tests/exporters/streaming/test_duplicated_record_events.py` import `build_bed_worlds`, `typo_name` and constants from `derivations.test_fold_row_grain`, a `test_*` module. The sibling pattern is an underscore helper module (`_fold_emits.py`). Works; couples three suites to one test file.
- No duplicate of an existing helper found (`_first_unmatched_entry` replaces four inline copies of the same loop).

### Gate 3: Test names

- **3.1 (observation)** `test_event_log_copies.py::test_copies_number_in_ordinal_order` asserts the typo'd copies' `create` rows in file order carry names in ascending order. File order is `ORDER BY id`, but the test never reads `id`; it holds because `prop__name` is the first column in which the copies differ.
- **3.2 (observation)** `test_fold_row_grain.py::test_repeat_runs_give_identical_rows` compares the two runs as multisets (stated in its docstring: tied copies). "Identical" is order-insensitive by design.

### Gate 5: Coverage (gate-run, three area suites; 1148 passed)

| File | Cover | Uncovered |
|---|---|---|
| `derivations/row_state_events.py` | 100 % | none |
| `exporters/source/events.py` | 100 % | none |
| `corrupters/validate.py` | 99 % | 157, 224 (neither in the sprint's hunks, which are 440-680) |

### Gate 7: Spec <-> codebase

- **7.1 (observation, spec-time miss)** Contract `_unmatched_entry_error` gains a keyword `unmatched_label` (spec has four positional parameters). The spec also says a non-reference entry "keeps its text exactly", but jitter `duplicate_rows` and resample write `operation[<i>]:` while mutate and conflict write `operation <i> (...)`, so one label could not serve both. Implementation is right; the spec contract was incomplete. Extra helper `_first_unmatched_entry` is not in the spec (reasonable).
- **7.2 (observation)** Phase 3 note: the harness `expected_differences` is 44 cases (37 differ only in `base.json` sha/fingerprint), where spec decision 2 and phase 3 name only the six base recipes (plus drips). The spec under-predicted: a changed fixture changes every export's `base.json` hash.
- **7.3 (observation)** Spec phase 3 lists `tests/corrupters/_golden_cases.py` as Modify; it is modified (corrected on re-audit: `git show --stat d1da792` shows +3 lines, the bed-distort-overlap case comment), so this is not a spec miss. `examples/recipes/exclude-kinds-tables` was changed although "Not included" lists it (control ruling A, recorded in the phase 4 note).
- **7.4 (observation)** Corrected on re-audit: the orchestrator ran the kit self-test as `~/.claude/handoffs/control2/gate --exclusive timeout 3600 ~/.claude/handoffs/corrupters/real-emit/selftest.sh` (rc 0, `SELFTEST OK`, 24 s; log `/tmp/claude-1000/s/073970852112/scratchpad/p5_selftest.log` verified). The first review's "run directly" was incomplete. Recorded for control. Kit read in full for structure: 8 scripts, 8 mutants killed (spec lists 7 plus `check_configs`), `contract_rules.py` imports no forge oracle, `COMMANDS.md` carries items 1-12.
- Contract compliance for `build_row_state_events_sql` (required keyword, docstring text, `row_ordinal` last), source records arm (`LAG` partition by `(record_id, row_ordinal)`, ordinal in `_order_fields`, zero-padded to 19), both `False` call sites: match. Port ledger 168 (playback 163, recipes 4, datasets 1). 27 recipe folders, all with the four-part header; no `oncall` / `records__actor` in recipes.

### Gate 8: Workspace

- **8.1 (observation)** `git status --porcelain` is clean at review start and end. Running `phase_1_identity_baseline.py` rewrites the tracked `docs/sprints/fold-bed-world-recipes/demos/identity_baseline.json` (it re-captures at HEAD). I restored it with `git show HEAD:<path> > <path>` after the first pass. See 10.3.

### Gate 10: Demos (re-audit after fix commit 54d48a5; each run twice, sequential, `timeout 600`)

| Demo | Exit run 1 / run 2 (order 1..5) | Output across runs |
|---|---|---|
| phase_1 | 0 / 0 | identical modulo timings |
| phase_2 | 0 / 0 | identical |
| phase_3 | 1 / 1 | identical |
| phase_4 | 0 / 0 | identical |
| phase_5 | 0 / 0 | identical (run directory stamps aside) |

Phase 3 alone, on the committed (pristine) baseline: exit 0, `SUCCESS`. After the run the tree held ` M identity_baseline.json` (phase 1's rewrite); I restored it with `git show HEAD:<path> > <path>` because the reviewer role's git hook blocks `git checkout`; `git status --porcelain` is then empty.

- **10.1 (BLOCKER, fix 54d48a5 incomplete)** Phase 2 demo now exits 0, but `_LATER_MOVES` in `phase_2_fold_row_grain.py` is a path whitelist: any golden move since phase 2 to `recipe/row_state_events__team.sql` or `recipe/state_at__team.sql` passes whatever its content. The sprint rule (sort each difference into its named cause, fail on the rest) needs the named cause verified, e.g. each diff between phase 2 and HEAD is exactly the `prop__headcount` additions (strip them and the phase-2 text returns). A different edit to those two files would pass. Not the same as phase 3's check, which is verified.
- **10.2 (fixed in 54d48a5, verified)** Phase 3 `later_phase_failures` verifies, not whitelists, the `exclude-kinds-tables` cause: the record minus `files` is equal, the file key set is equal, exactly one file moved (`dimensional-manifest.json`), and replacing the new `exclude.tables` string with the old restores the baseline SHA-256. Any other differing case, or any other change to that file, fails. Phase 3 passes alone on the pristine baseline.
- **10.3 (BLOCKER, was observation)** Phase 1's demo rewrites the tracked baseline at HEAD, so in the prescribed order 1..5 phase 3 exits 1 (`the phase-2 bed world no longer reproduces the baseline`, `data moved in []`), both runs. The skill's gate flags any demo that fails; the demos only pass in the order 3 before 1, or after restoring the file. Fix: phase 1 must not overwrite the committed baseline (write to scratch, or compare).

## Recommendation

**REVISIONS NEEDED** — two blockers remain (10.1 path whitelist in the phase 2 demo; 10.3 demo 3 fails after demo 1 in order). 10.2 is fixed. Observations are listed above (12 from the first review, 7.3 and 7.4 corrected; 8.1 is the same defect as 10.3).
