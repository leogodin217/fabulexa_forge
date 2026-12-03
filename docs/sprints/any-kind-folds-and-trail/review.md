# Sprint Review: any-kind-folds-and-trail

**Date:** 2026-12-03
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

Diff base: ca03573 (merge-base with base-format-15); commits 7f6bb39, 6536317, 3e43f9d.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 1 | No scaffolding/TODO/inert aliases; `build_recorded_trail_end_sql` and `RECORDED_TRAIL_COLUMNS` have no production caller (spec-prescribed) |
| 2. Consistency / DRY | observations | 1 | New fold helpers are each shared by two folds; new lines use `"prop__"` literal where `PROP_PREFIX` exists |
| 3. Test names | clean | 0 | New and rebuilt tests assert what their names claim (ordering, null pair, delete nulling, one-row-per-record) |
| 4. Test value | observations | 2 | No test pins that truncated_tape calls the recorded trail; stale "Phase 2 spec" docstring |
| 5. Coverage | clean | 0 | recorded_trail 100%, properties 100%, row_state_events 100%, state_at 100%, truncated_tape 99% (line 203, pre-existing unrecognized-type raise); presentation.py 75% over the two run dirs only, sprint lines covered |
| 6. Type-ignore density | clean | 0 | Zero `type: ignore` added |
| 7. Spec <-> codebase | clean | 0 | Signatures/docstrings match spec; truncated_tape composes the resident and `_build_recorded_trail` is deleted; no bare base-format version literals (the `15` hits are sim-time values) |
| 8. Workspace | clean | 0 | `git status --porcelain` empty (before review.md) |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` all hooks Passed |
| 10. Demos | clean | 0 | All three demos exit 0; output byte-identical across two runs |

## Findings

### Gate 1: Dead code

- **finding 1 (observation)**: `build_recorded_trail_end_sql` (src/fabulexa_forge/derivations/recorded_trail.py:100) and `RECORDED_TRAIL_COLUMNS` (recorded_trail.py:25) are referenced only by `__init__.py`, tests and the Phase 1 demo; no production caller. The spec prescribes both (spec.md:177-215) as the resident the source exporter's `updated_at` will read in a later sprint, so this is plan-sanctioned, but it is future-consumer scaffolding under Principle 8 until that consumer lands.

### Gate 2: Consistency / DRY

- **finding 1 (observation)**: New code in row_state_events.py (`tracked_value_exprs.get(col.name[len("prop__"):])`, `len("prop__")` in the after-image loop) and state_at.py (`col.name[len("prop__"):]` in `_build_prop_select_and_joins`) uses the `"prop__"` literal while properties.py already imports `PROP_PREFIX` and the new helpers use it. Same pattern was there before; the sprint re-wrote the lines without switching.

### Gate 4: Test value

- **finding 1 (observation)**: No test pins that `build_truncated_records_sql` calls `build_recorded_trail_at_sql` rather than inlining equivalent SQL. Value equality is pinned at tests/derivations/test_recorded_trail.py:104-115 (truncated `last_mutation_sim_time` == at entry point), which catches divergence of values but not re-duplication of the SQL. Risk is low; the deleted helper is gone from truncated_tape.py.
- **finding 2 (observation, pre-existing)**: tests/derivations/test_row_state_events.py:5 docstring says "conditions from the Phase 2 spec" (same text existed at the base); stale reference to a phase spec that is not this sprint's. Not part of the rebuilt-test contract.
- Known item (c), `test_history_tracked_none_treated_as_type1` (test_row_state_events.py:838) passing a plain column dict without `history_tracked`: judged correct, not a defect. The test's subject is the absent flag, and `fold_type` takes plain dicts by design (`_fold_emits.py`); a helper such as `tracked()` would defeat the test.

## Recommendation

**APPROVED-WITH-NOTES** — no blockers; 4 observations (Gate 1: 1, Gate 2: 1, Gate 4: 2).

## Decisions on observations

1. Gate 1 finding 1 (trail end entry point and columns, no production caller): scheduled —
   Sprint 3 (`source-columns-and-selection`) wires `updated_at` to the recorded trail.
2. Gate 2 finding 1 (`"prop__"` literal): fixed this sprint (review cleanup commit). The
   remaining literals in properties.py predate the sprint and are out of scope.
3. Gate 4 finding 1 (no test pins the call): will not fix — value equality at
   test_recorded_trail.py:104 fails on any drift.
4. Gate 4 finding 2 (stale "Phase 2 spec" docstring): fixed this sprint.
