# Sprint Review: format-19-reader

**Date:** 2026-12-11
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

Diff base: `de3ca1f` (merge-base with `revendor-19`); commits 15877b7, 7f64b0b, 0d22547. 360 files, 290 of them goldens.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 1 | `QueueSpec.shared_by` tuple has no production reader (spec-required); no TODO/Future/pass scaffolding |
| 2. Consistency / DRY | observations | 1 | two single-use C12 constants; no duplicate helpers found |
| 3. Test names | clean | 0 | sampled new per-mode files and the datasets/manifest tests; names match bodies |
| 4. Test value | clean | 0 | the `is not None` asserts are type-narrowing guards followed by value asserts; per-mode tests are distinct, no ≥3 identical groups |
| 5. Coverage | observations | 1 | 98% over the four trees (1602 passed); two uncovered `_parse_branch` error paths |
| 6. Type-ignore density | clean | 0 | zero `type: ignore` added in tests |
| 7. Spec <-> codebase | clean | 0 | contracts match; all orchestrator decisions judged sound (below) |
| 8. Workspace | clean | 0 | `git status --porcelain` empty before and after running the gates |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0, no hook modified a file |
| 10. Demos | clean | 0 | three demos exit 0 twice; outputs identical ignoring temp paths |

## Findings

### Gate 1: Dead code
- **finding 1** (observation): `QueueSpec.shared_by` is now `tuple[str, ...] | None` (`src/fabulexa_forge/reader/sidecar.py:177-182`, parsed at :477) but nothing in `src/` reads it; only tests do. The spec prescribes the parse, and a sidecar field with no consumer is reader surface, not a stub, so this is not blocking. Worth an eye if a later phase never adds the consumer.

### Gate 2: Consistency / DRY
- **finding 1** (observation): `_PS_CAPACITY_OPEN` and `_PS_CAPACITY_OPEN_AFTER` (`src/fabulexa_forge/reader/conformance.py:174-178`) are each used at a single site, `_c12_expected_engine_columns`. They are documented and match the neighbouring `_PS_*` constants' style. No duplicate helper found: `_c8_branch_start_messages` is called once, from `_check_c8`, but it is a named, tested clause group, not a trivial wrapper.

### Gate 5: Coverage
- **finding 1** (observation): Files added this sprint are `tests/_support/branches.py`, `tests/_support/capacity_origin_worlds.py` and the test modules. No new `src` file was added. Changed-file coverage is `reader/sidecar.py` 97%, `reader/conformance.py` 97%, `companion/manifest.py` 98%, `companion/readme.py` 99% and `datasets/fetch.py` 100%. Uncovered lines inside the changed `_parse_branch` are error paths: `sidecar.py:710` (a branch that is not an object) and `:724` (a mistyped `parent`). Both predate the sprint, and the new `forked_at` missing-key and mistyped-value paths are covered. Total 98%.

### Gates 3, 4, 6, 7 (Notes)
- Orchestrator decisions: all accepted. Migrating 25 extra test files to `forked_at` follows from the floor field being required. Flipping the shipped-catalog list tests in phase 1 and dropping the `label_free` catalog-description case follow from the empty catalog. The `manifest_format_version` bump 5 -> 6 is right for a new always-present `emit.forked_at` key. Asserting the emit block in sorted-key form is consistent with the manifest's sorted-key JSON. Moving the base waiter claims to source/stream/playback is right because base emits no memberships. Comparing `null_cells` on `capacity__open` to allocated, and showing a C19 `rate_per` corrupt via `mispoint_reference`, are consistent with the impact oracle (`test_capacity_and_origin_targets.py:63-86`).
- Config boundary: `forked_at` is a floor field and its absence raises `SidecarStructureError`. `gated` is read by presence of `open_when`, as the spec says. `empty_reason` is optional on an empty catalog by design. No defaulted author values found.
- Goldens: 145 `base.json` + 145 `defects.json`. The sampled diff shows only `base_format_version` 15 -> 19, `forked_at: null`, and defect `source` blocks. Nothing else changed.
- Stale-version scan: the remaining "format 15" strings are intentional historical references (datasets-v11 release, the loom-15 migration note).

## Recommendation

- **APPROVED-WITH-NOTES** — no blockers; three observations recorded (Gates 1, 2, 5).
