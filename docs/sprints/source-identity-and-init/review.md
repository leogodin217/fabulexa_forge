# Sprint Review: source-identity-and-init

**Date:** 2026-12-03
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 1 | Two public single-site helpers in elected_keys.py; no scaffolding, no inert aliases |
| 2. Consistency / DRY | observations | 2 | Cross-module import of private `_identity_relation_end_sql`; same single-site helpers |
| 3. Test names | clean | 0 | Claim-named tests in test_elected_key_notice.py and test_init.py match their bodies (spot-read claims 44-49) |
| 4. Test value | clean | 0 | No type-ignore, no len>0 assertions; parametrization used for claim 47; asserts are exact |
| 5. Coverage | observations | 1 | 1354 passed, 120 xfailed; new file elected_keys.py 100%; no new file under 85% |
| 6. Type-ignore density | clean | 0 | Zero `type: ignore` added in tests |
| 7. Spec <-> codebase | observations | 2 | Decision 15 (control-listed); Decisions 13/14 in scope, consistent with code; spec-time miss on helper layout |
| 8. Workspace | clean | 0 | git status clean before review.md |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0, no files modified |
| 10. Demos | clean | 0 | All three demos exit 0; outputs identical across two runs |

## Findings

### Gate 1: Dead code
- `collect_elected_key_renderings` (elected_keys.py:130) and `elected_key_duplicate_notice` (elected_keys.py:154) are public, each called from exactly one site (`check_source_elected_keys`). Observation; the spec prescribed only `check_source_elected_keys`.

### Gate 2: Consistency / DRY
- elected_keys.py:42 imports private `_identity_relation_end_sql` from election.py across modules; the spec's contract named `_record_index_sql` / `_presentation_key_sql` directly, so the helper is a deviation that also serves `build_identity_translation_sql` (election.py:310). Observation.
- The two single-site helpers above (inline candidates). Observation.

### Gate 5: Coverage
- init_annotations.py 82% (lines 95, 98, 148-151): modified, not new; the uncovered lines are not sprint-added. engine.py:419 (`validate_overlay_tables` refusal) uncovered, pre-existing; spec Decision 4 "a refused overlay runs no check" has no deciding test. Observation.

### Gate 7: Spec <-> codebase
- Decision 15: unedited init proposal leaves `courier.capacity__queue` pointing at commented `engine__queue`; recorded for control, not fixed. Observation.
- Decision 13 (truncated_tape.py ref_index spine GROUP BY record_id / MIN) is covered by `test_windowed_export_repeats_no_row_over_a_duplicated_target` and test_truncated_records.py; Decision 14 doc wording matches the implementation (versions stub active). No contradiction.

## Config-boundary
No defaults, `or`-fallbacks or `dict.get` on author-configurable values added. `init` proposes (permitted); `_EVENTS_NAME = "versions"` is the mode-definitional log name.

## Recommendation

**APPROVED-WITH-NOTES** — no blockers; 6 observations.
