# Sprint Review: playback-selection-surface

**Date:** 2026-12-07
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)
**Diff base:** 9f43124 (merge-base with base-format-15); five phase commits febadfd..04e72cb.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 3 | No scaffolding/TODO/print. Three sprint-added helpers have one call site; one demo/test string names the removed module path. |
| 2. Consistency / DRY | observations | 2 | `resolve_record_identity` correctly shared by folds and rank. Test helpers imported across test modules. |
| 3. Test names | clean | 0 | Names in test_marked_bundle, test_fold_keywords, test_join_index, test_identity_surfaces match bodies (exact-list assertions, message equality). |
| 4. Test value | observations | 1 | `assert after is not None` lines are mypy narrowing before exact-value asserts (not flagged). Test-to-test import is the only smell. |
| 5. Coverage | observations | 1 | 918 passed, 99% over touched trees; one uncovered new-path error branch (selection.py:214, duplicate property). |
| 6. Type-ignore density | clean | 0 | One added `# type: ignore[call-arg]` (test_marked_bundle.py:372), deliberate sink-required TypeError test. |
| 7. Spec <-> codebase | observations | 2 | Contracts match. Spec/fixture mismatch (courier vs customer); horizon-31 for "T = 30". |
| 8. Workspace | clean | 0 | `git status --porcelain` empty before writing review.md. |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0, all hooks Passed, no file modified. |
| 10. Demos | clean | 0 | All five exit 0; outputs byte-identical across two runs (cmp). |

## Sprint-end searches

- `fabulexa_forge.exporters.notices` in `.py`: no import anywhere. Four string mentions remain, all asserting the module is gone: demos/phase_1_notice_channel.py:8,34 and tests/test_notices.py:584,592 (`importlib.import_module` expecting failure). PASS.
- Tier 1 imports no exporters module: `test_playback_package_imports_no_exporters_or_config` passes (run explicitly). PASS.
- AST scan of tests/ for positional args in `RecordAtomSelection` / `MembershipAtomSelection` / `PlaybackSelection` calls: 134 calls, 0 with positional args. (test_marked_bundle.py:399 star-calls through a parameter on purpose to assert the TypeError.) PASS.
- `git log fc7e36e.. -- tests/playback/golden`: empty. PASS.
- Other goldens (tests/exporters/streaming/golden, tests/derivations/golden/fold_sql, test_duplicated_record_events.py): `git diff` vs base empty. PASS.
- Config boundary: no `or`-defaults or `.get(key, fallback)` on author config in the diff. The one new default-like site (`identity=None` resolves to every available surface) is the spec's Sprint decision 8 (absence detection, code takes that path). Identity availability is read from the sidecar (`_declared_record_identity`), not a hard-coded list. No finding.

## Findings

### Gate 1: Dead code
- **1.1 (observation)** `_declared_record_identity` (playback/selection.py:354, one caller at :459) and `_check_identity_available` (selection.py, one caller in `_resolve_identity`) are single-site helpers added by the sprint; `_resolve_named_properties` / `_resolve_named_fields` each replace a single-site validator. Matches the module's existing one-rule-per-helper layout, so recorded, not blocking.
- **1.2 (observation)** `_published_record_identity` (playback/snapshot.py:122) has two callers in the same file; fine.
- **1.3 (observation)** Old-path string literals (see sprint-end search) are test/demo assertions of absence, not imports.
- `JOIN_INDEX_COLUMN: str = "join_index"` (derivations/membership_events.py) is not `Final`, unlike the sibling `RECORD_IDENTITY_COLUMNS: Final[...]`. Cosmetic.

### Gate 2: Consistency / DRY
- **2.1 (observation)** tests/playback/test_join_index.py:47 imports `apply_event`, `snapshot_state` from tests/playback/test_consistency.py (they were private `_apply_*` helpers made public). Judged: tolerable, since the suite already has this pattern (tests/derivations/test_fold_row_grain.py:35, tests/exporters/streaming/test_mixer_feed.py:54, tests/reader/*), but the helpers belong in `_scenario.py` / `_fixtures.py` beside the other shared playback helpers. Agrees with the phase review that it is not a blocker; not a disagreement.
- **2.2 (observation)** `scope_restriction` (events.py) was renamed public and reused by snapshot.py: correct reuse, no duplicate. `resolve_record_identity` unifies the carry and rank checks: correct.

### Gate 4: Test value
- **4.1 (observation)** Same as 2.1. No parametrization candidates of 3+ identical bodies found in new files; `test_strict_sites_raise_on_marked_bundle` is already parametrized.

### Gate 5: Coverage
918 passed in 295 s (shuffled). Totals 99% (14 missed lines of 1534). New/changed files: playback/events.py, head.py, snapshot.py, types.py, derivations/membership_*.py, state_at.py 100%; selection.py 99%; row_state_events.py 99% (694 pre-existing, `CAST(1 AS BIGINT)` branch). `notices.py` reported "never imported" by coverage because of how `--cov` resolves the moved module; it is imported by the suite (test_notices passes).
- **5.1 (observation)** playback/selection.py:214 `raise PlaybackError("duplicate property ...")` is uncovered; `duplicate field` is covered (test_selection.py:215). The rule is PropertiesUnique in the spec, and the sprint rewrote this function. The gap existed before the sprint (no test for duplicate property at base), so pre-existing, but this sprint touched the code and should have closed it.

### Gate 7: Spec <-> codebase
Phase 1-4 contracts compared against code: signatures (`record_identity`, `with_join_index`, `ordered`, `resolve_selection(..., notice_sink)`, `open_playback(..., notice_sink)`, kw_only selections, `MEMBERSHIP_STATE_AT_COLUMNS`) match. Sprint notes read for all five commits; decisions consistent with the code.
- **7.1 (observation, spec-side)** The spec's tier-1 queries statement says the `courier` statement joins `copy_rank` on `CONFLICTING_K01_ROW`; the fixture repeats `customer` (tests/playback/test_tier1_queries.py:10,186). The test follows the fixture, which is right; the spec is wrong. Agrees with the phase review.
- **7.2 (observation)** membership-state-at "at T = 30" is tested as horizon 31 (exclusive horizon; as-of T equals horizon T+1), recorded in the phase 2 note. Consistent with the fold's contract; agrees, no disagreement.
- **7.3 (observation, pre-existing)** "stream-playback sprint spec" references in tests/playback/test_selection.py (~854/875/895): present at the base, not introduced by this sprint. Classified pre-existing.
- 7c: no spec contract duplicates an existing helper (the fold keywords extend existing builders; `scope_restriction` is a rename-and-share).

### Gate 10: Demos
All five run twice, exit 0, outputs byte-identical. Phase 4 demo: SUCCESS (re-capture = baseline plus named additions; 5 mutants killed). Phase 5 reads results.tsv and selftest.out only: self-test 29 PASS / 8 KILLED; p7 peaks 2.718 / 3.086 / 1.764 / 1.087 GiB, all under 4 GiB, THP madvise, all ok; times 19.8 / 22.7 / 11.3 / 7.6 s (under 30 s).

## Resolution

Fixed in the working tree (uncommitted) and re-verified:
- **5.1** tests/playback/test_selection.py:225 `test_properties_unique_duplicate_property` asserts the "duplicate property 'status'" message, covering selection.py:214.
- **2.1** `apply_event`, `snapshot_state` and their private helpers (`_codec_row`, `_keyed`, `_Row`, `_Key`, `_State`, `_RECORD_LIFECYCLE`, `_MEMBERSHIP_LIFECYCLE`) moved from tests/playback/test_consistency.py to tests/playback/_golden_cases.py; test_consistency.py and test_join_index.py now import them from there (test_join_index no longer imports a test module). The moved function bodies and constants are verbatim against `HEAD:tests/playback/test_consistency.py`; only imports otherwise changed. `pre-commit run --files` on the four files exits 0.
- `JOIN_INDEX_COLUMN` not being `Final`: ignored as a nit.
- All other observations unchanged.

## Recommendation

**APPROVED-WITH-NOTES** - no blockers; observations above for the user's per-item decision. The only item that is a real gap rather than taste is 5.1 (uncovered duplicate-property error path).
