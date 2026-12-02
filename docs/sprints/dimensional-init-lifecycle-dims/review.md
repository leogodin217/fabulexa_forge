# Sprint Review: dimensional-init-lifecycle-dims

**Date:** 2026-12-02
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | clean | 0 | No scaffolding/TODO; `_LIFECYCLE_ENGINE_WRITTEN` (3 elements) is used once, but spec-prescribed and contract-named; `_is_type2`/`_records_stub` callers updated |
| 2. Consistency / DRY | observations | 1 | Test re-declares the private frozenset |
| 3. Test names | clean | 0 | Names match bodies; claim-amendment docstrings accurate |
| 4. Test value | observations | 1 | Fact-keeps-lifecycle test asserts only presence, not absence of extras; no weak-assertion shapes |
| 5. Coverage | clean | 0 | init.py 100%; 83 passed, 3 xfailed (targeted files only) |
| 6. Type-ignore density | clean | 0 | No type-ignore added |
| 7. Spec <-> codebase | clean | 0 | Contracts match spec; Decision 6 emit change present; no spec-time duplicate found |
| 8. Workspace | clean | 0 | `git status --porcelain` empty |
| 9. Pre-commit | clean | 0 | `--all-files` exit 0, all hooks pass |
| 10. Demos | clean | 0 | Both runs exit 0, output identical, asserts the "after" table |

## Findings

### Gate 2: Consistency / DRY
- **finding 1 (observation)**: `tests/exporters/dimensional/test_init.py:59` re-declares `_LIFECYCLE_ENGINE_WRITTEN` as a set literal instead of importing the private src constant. Intentional independence (test checks against the contract's values), so acceptable; noted only.

### Gate 4: Test value
- **finding 1 (observation)**: `test_fact_stub_keeps_its_lifecycle_columns` (test_init.py ~L525) loops and reuses `name_` while the param is `name`; it pins only presence of `state__`/`run__`, which is what the spec asks.

## Notes

- Config boundary: no defaults/fallbacks on author config introduced; lifecycle columns read from sidecar `engine_written` (sourced, not invented); `init` proposes config.
- Not run by me per instructions: `tests/qa/test_run_gates.py` / `run_gates.sh` / `make check`. The orchestrator must run them: the `member.plan` change in the gate-run emit (Decision 6) is only verified there.
- Gate 5 ran the three targeted files only; 3 xfailed are in those files and are not this sprint's.

## Recommendation

**APPROVED-WITH-NOTES** (0 blockers, 2 observations)
