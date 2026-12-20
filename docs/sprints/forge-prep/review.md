# Sprint Review: forge-prep

**Date:** 2026-12-20
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)
**Diff:** `77dff61a..HEAD` (nhs dimensional config + overlay; tests only otherwise; no `src/` change)

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | clean | 0 | No src change; `contract_engine_kinds` is called by `EngineKindDecl.__post_init__` and tests |
| 2. Consistency / DRY | observations | 1 | Fixture constants keep their old names after the rename |
| 3. Test names | clean | 0 | New tests name their claim |
| 4. Test value | clean | 0 | Refusal, acceptance, exact-ten and loud-failure each asserted |
| 5. Coverage | clean | 0 | `tests/_support/sidecar_builder.py` 100%, 160 passed |
| 6. Type-ignore density | clean | 0 | No ignores added |
| 7. Spec <-> codebase | observations | 1 | Old sprint demo prose still names `engine__team` |
| 8. Workspace | clean | 0 | No stray files; no listed-name leftovers under `tests/` or `src/` |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files`: all hooks passed |
| 10. Demos | not applicable | 0 | Standard tier, no demos in state.yaml |

## Findings

### Gate 2: Consistency / DRY
- **Stale constant and helper names after the rename** (observation, small): `tests/_support/mistyped_world.py` `DESK_KIND = "engine__commitment"`, `tests/_support/predicate_emit.py` `VISIT = "engine__occurrence"`, `tests/_support/role_split.py` `TRIP = "engine__pairing"`, the `_GIZMO` and `HOP_KIND`/`LINK_KIND` constants, `_audit_rows`, and descriptions such as "A probe naming no kind" (`tests/exporters/dimensional/test_validation.py` ~899, ~1988). The names now mislead a reader. Renaming them is mechanical and touches only test code.

### Gate 7: Spec <-> codebase
- **Historical demo prose** (observation, small): `docs/sprints/predicates-and-fan-out/demos/phase_4_membership_fanout.py:5` and `phase_3_membership_keys.py` still say `engine__team` / `engine__zone`. They run through `write_fanout_emit`, which now declares `engine__enrollment`. The demos are dated sprint records, so this could also be accepted as is.

## Evidence by claim

- **Phase 1, columns and joins**: `theatre_id` / `procedure_id` use `via: membership, property: bindings, where: {elem__role_name: ...}, member_field: bound`. This is the same form as ride-sharing (`docs/examples/ride-sharing/dimensional.yaml:183`) and retail (`docs/examples/retail/dimensional.yaml:251`). Deciding evidence is the orchestrator's real run: the export succeeded, the file diff against the 2026-12-19 nightly moved only `fact_surgical_pathway.csv`, the companion README and the manifest, and `fact_surgical_pathway` minus the two new columns is byte-identical. It is the only deciding test, because the spec sets no unit test for a config-only change.
- **Phase 1, overlay numbers**: the 1,486 / 1,486 / 1,885 / 1,885 figures match the spec's emit table, and `readme_sql` gave 0 findings on the overlay and the companion README.
- **Phase 2, refusal**: `test_unlisted_engine_kind_refused` (the name and the list are in the message). `test_listed_engine_kind_accepted` covers each of the ten kinds.
- **Phase 2, list read from the contract**: `test_contract_engine_kinds_reads_the_ten_listed` (exactly ten, in contract order, from `contract/base-format.md:226`). `test_contract_engine_kinds_without_the_sentence_fails_loudly` shows a missing sentence raises `RuntimeError` instead of returning an empty list.
- **Config boundary**: not engaged. The changes are a YAML config that states every key explicitly, and test-support code. No author-config default was introduced.
- **Rename completeness**: a scan of `tests/` and `src/` finds none of the 18 spec'd unlisted names outside the deliberate refusal test. Expectations changed only by the rename, and the pre-commit mypy hook passes.

## Recommendation

**APPROVED-WITH-NOTES.** No blockers. Both observations are small and fit the cleanup phase (phase 3). The first is the stronger one.

## Resolution (phase 3, cleanup)

| Finding | Size | Decision |
|---|---|---|
| Stale fixture identifiers after the engine-kind rename (`DESK_KIND`, `VISIT`, `TRIP`, `_GIZMO`, `HOP_KIND`, `LINK_KIND`, `_audit_rows`, "A probe naming …") | small | fixed in phase 3 (pure rename, 21 test files; review APPROVED; make check 13,678 passed) |
| `docs/sprints/predicates-and-fan-out/demos/` prose still says `engine__team` / `engine__zone` | small | will not fix: dated records of a finished sprint; their code runs through the renamed helper, only the prose names the old kind |
