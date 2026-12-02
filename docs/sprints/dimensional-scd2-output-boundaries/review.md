# Sprint Review: dimensional-scd2-output-boundaries

**Date:** 2026-12-02
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | clean | 0 | projected_tracked_props, presented_tracked_value_expr, build_scd2_merge_sql all have production callers |
| 2. Consistency / DRY | clean | 0 | presented_tracked_value_expr is shared by column read and merge by design |
| 3. Test names | clean | 0 | names match bodies |
| 4. Test value | observations | 1 | one `assert row is not None` |
| 5. Coverage | clean | 0 | scd.py 100%; validation.py 84% overall, all uncovered lines predate the sprint (none in check_scd2_needs_history) |
| 6. Type-ignore density | clean | 0 | 0 added |
| 7. Spec <-> codebase | observations | 1 | contracts match; stale doc references |
| 8. Workspace | clean | 0 | tree clean |
| 9. Pre-commit | clean | 0 | all hooks pass, no files modified |
| 10. Demos | clean | 0 | both exit 0, output byte-identical across two runs |

## Findings

### Gate 4: Test value

- **finding 1**: `assert row is not None` in the sprint's added tests pins existence only; prefer an exact-value assertion. Severity: observation.

### Gate 7: Spec <-> codebase

- **finding 2**: Spec criterion "No `_collect_tracked_props` reference remains" holds for code. Mentions remain in docs/architecture/pending/dimensional-over-declared-types.md (lines 553, 597, 1378). They are historical doc text, not code. Severity: observation.

Config boundary: no defaulted or invented author values. The merge and projection derive only from the sidecar and the declared table columns. Spec contracts (signatures, docstrings, refusal order and messages) match.

## Recommendation

- **APPROVED-WITH-NOTES** — no blockers; 2 observations.
