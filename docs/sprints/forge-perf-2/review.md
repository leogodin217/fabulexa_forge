# Sprint Review: forge-perf-2

Date: 2026-12-23
Reviewer: Claude (fresh eyes, tier-2 context loaded)
Diff: `git diff main HEAD` (branch forge-perf-2 at 079125bc) plus the uncommitted fix cycle (`git diff HEAD`). Second review, after one blocker fix cycle.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1 Dead code | clean | 0 | No `# TODO` / `# Future`, no pass-only body or inert rename added. `create_temp_table_from` has two production callers. |
| 2 Consistency / DRY | observations | 1 | The duplicate builder is gone. Two one-use helpers remain in `date_dimension.py`. |
| 3 Test names | clean | 0 | The C1 test is renamed to what it does; the fix cycle's new and renamed tests match their bodies. |
| 4 Test value | clean | 0 | Blocker fixed. See below. |
| 5 Coverage | clean | 0 | Measured sprint modules 97-100 %, except `corrupters/base_writer.py` at 88 % (not a new file). The C17 fallback is now covered. |
| 6 Type ignores | clean | 0 | One `# type: ignore[arg-type]`, in a test wrapper. |
| 7 Spec and codebase | clean | 0 | Stale spec text corrected; merge-gate matrix regenerated. |
| 8 Workspace | clean | 0 | Only the fix cycle's six modified files and this untracked `review.md`. |
| 9 Pre-commit | clean | 0 | `pre-commit run --all-files`, run once: every hook passed. |
| 10 Demos | not applicable | 0 | Standard tier, no sprint demo files. |

Tests: 72 test files run one at a time under memcap (changed files and the touched modules' own), all passed. No `make check`, xdist or gate run.

## Findings

### Gate 2: Consistency / DRY

1. observation (open): `src/fabulexa_forge/exporters/date_dimension.py` `_guarded_part_relation` (176) and `_stage_guarded` (202) are each used from one site (CLAUDE.md, Over-Engineering, "Premature helpers").

## Previous review's findings

| Finding | Status |
|---|---|
| Gate 2.1: `_guarded_part_statements` duplicates `truncated_tape._create_from` | FIXED: both replaced by `reader/staging.py` `create_temp_table_from`. |
| Gate 2.2: three one-use helpers in `date_dimension.py` | Partly FIXED: `_guarded_part_statements` removed; the other two still open (above). |
| Gate 3.1: `test_c1_message_is_jsonschema_validates` never runs C1 | FIXED: renamed `test_cached_validator_reports_jsonschema_validates_error`. |
| Gate 4.1 (blocker): `_assert_fact_query_ran_once` cannot detect a second evaluation | FIXED, see below. |
| Gate 4.2: shaped-ask test passes with staging removed, asks `window` only | FIXED: it asks `window` and `state`, and the helper fails when nothing was staged (`assert pairs`). |
| Gate 5.1: `conformance.py` C17 fallback uncovered | FIXED: `test_c17_index_of_another_type_is_left_to_the_codec` (INTEGER, VARCHAR) catches a filter other than `TRUE` or a verdict differing from the codec's. |
| Gate 7b.1: stale `stage_guarded_specs` signature and "C6/C22" in the spec | FIXED. |
| Gate 7b.2: `docs/qa/merge-gate/matrix.md` not re-measured | FIXED: regenerated in 079125bc. |
| Gate 7b.3: gain checks and phase 9 records not in the repo | Withdrawn: the orchestrator's records, not review findings. Not re-checked. |

### The blocker fix (read, not mutated)

`tests/exporters/dimensional/test_guard_staged.py` `_assert_fact_query_ran_once` now takes each guarded part's SQL as it was before staging and requires that the recorded statements containing it are exactly the one `CREATE TEMP TABLE` build.

A second evaluation would fail it:

- **Guard on unstaged specs:** `check_date_refs_in_range` embeds the part verbatim (`FROM (<part>)`) and runs it through `Emit.probe`, which goes through `StagingStore.reading`, which is recorded. The list gains an entry.
- **Writer or ask on the unstaged part:** `query`, `query_typed` and `query_typed_batches` all go through `reading`; `query_batches` is recorded separately. The list gains an entry.
- **Second build:** `staging._build` records each build's statements, so the list holds the statement twice.
- **Staging not called:** `pairs` is empty and `assert pairs` fails.

Limit: the check matches text, so it sees a re-run of the compiled SQL, not a recompile that renders different SQL.

## Recommendation

**APPROVED-WITH-NOTES** (no blockers, one observation).
