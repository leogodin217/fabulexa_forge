# Sprint Review: structural-breaks-downstream

**Date:** 2026-12-06
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)
**Diff base:** a59699f (merge-base with base-format-15). 23 src files modified, none added; 7 test files and 7 demo files added.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 2 | `validate_table` is now test-only; the `assert` subset checks (decisions 9, 10) |
| 2. Consistency / DRY | clean | 0 | New helpers have one shared owner (`BundleTableSites`, `lookup_terminal`, `matching_no_row_sql`); no duplicate found |
| 3. Test names | clean | 0 | Sampled names against bodies (streaming, base, drip); each asserts what it names |
| 4. Test value | observations | 1 | Vacuous param on 2 streaming tests (known item) |
| 5. Coverage | observations | 1 | Changed modules 88% overall; some new error paths uncovered |
| 6. Type-ignore density | clean | 0 | 0 `type: ignore` added in tests |
| 7. Spec <-> codebase | clean | 0 | Contracts match; decisions 9, 10, 19 match their stated rationale |
| 8. Workspace | clean | 0 | `git status --porcelain` empty |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0, all hooks Passed |
| 10. Demos | blockers | 1 | phase_1 demo exits 1 on HEAD, both runs; phases 2-5 exit 0 and match |

## Findings

### Gate 1: Dead code

- **finding 1 (observation)**: `validate_table` (src/fabulexa_forge/exporters/dimensional/validation.py:1936) has no production caller. Its one production user, `playback/shaped.py`, now calls `resolve_table`, and the engine calls `resolve_table` through `_compile_tables`. It is a thin wrapper kept for about 35 test call sites (tests/exporters/dimensional/test_validation.py and others). That is the CLAUDE.md "compatibility shim / uncalled function" shape. Fix would be to point the tests at `resolve_table(...).source_table_name` and delete it. Behaviour is correct, so this is left to the user.
- **finding 2 (observation)**: production `assert set(render_notices) <= set(head_notices)` (streaming/driver.py:88) and `assert set(start_notices) <= set(end_notices)` (dimensional/engine.py:963) are the decision 10 and decision 9 guards. They are removed under `python -O`, and then the notices are silently dropped unchecked. Under normal runs they hold (demo 5 and the drip tests pass). The rationale in the notes matches the code: same config, same sidecar, so a pure function. Left as is, noted.

Scaffolding greps (`# Future:`, `# TODO:`) found none in src. No inert renames in the diff (the only matches were `changed = True/False` flags).

### Gate 4: Test value

- **finding 3 (observation, the known item)**: `test_only_on_vanished_property_adds_no_update` and `test_ignore_on_vanished_property_changes_nothing` (tests/exporters/streaming/test_corrupted_bundle.py:384 and :404) are vacuous for one of their five parametrizations. I ran copies with a baseline assert added (copies in scratchpad, repo untouched). The plain stream has `u > 0` for 4 of 5 drifted bundles. For `customer_loyalty_renamed` it is `Counter({'c': 2})`, so `ops["u"] == 0` and the "equals the plain stream" comparison hold there whether or not the `only`/`ignore` resolution works. This is an observation, not a blocker. The same resolution code runs for the other four bundles, which do pin it (a mutant that left `only=[]` falsy would emit updates and fail them). Fix: assert `u > 0` on the plain stream, or skip that param.
- No test multiplication of 3 or more identical bodies found. Weak-assertion grep hits were `is not None` narrowing guards and `clean_notices == marked_notices == []` (pinned by the literal `[]`).
- Decision 19 is well pinned in tests/exporters/base/test_corrupted_bundle.py (tape's end reads the records cell, earlier horizon NULL, unmarked unchanged, drip final window equals the one-shot) and tests/incremental/test_corrupted_drip.py.

### Gate 5: Coverage

Run (constrained, shuffled): `pytest tests/exporters tests/incremental tests/reader tests/corrupters/test_corruption_mark.py tests/corrupters/test_base_writer.py tests/playback tests/test_cli_corrupted_bundle.py --cov=...exporters --cov=...reader --cov=...corrupters --cov=...playback`.
Pytest summary line: `4111 passed, 163 xfailed, 1 warning in 672.61s (0:11:12)`, exit 0. TOTAL 88%.
No src file was added this sprint, so no new-file threshold applies. Changed modules: base_writer 94%, corrupters/engine 93%, base/plan 99%, base/renders 100%, dimensional/engine 99%, fk 97%, lookup 96%, populations 97%, scd 100%, validation 97%, notices 100%, selection_spine 97%, source/events 100%, source/plan 98%, source/renders 100%, streaming/driver 97%, streaming/engine 100%, presentation 100%, selection 100%, playback/shaped 94%, stream_render 100%, reader/__init__ 100%, reader/sidecar 98%.

- **finding 4 (observation)**: uncovered new error branches: base_writer.py:217-220 (census-count failure wrapped in `ExportRuntimeError`), validation.py:669-677 and 1509-1513, fk.py:516-517, populations.py:87, lookup.py:212-213. Each is a defensive or error path. The "uncovered error conditions" rule applies, but every changed module is above 85%.

### Gate 10: Demos

Each phase demo run twice (`timeout 300 uv run python`); outputs compared modulo temp paths and timings.

| Demo | Run 1 | Run 2 | Outputs |
|---|---|---|---|
| phase_1_carried_in | exit 1 | exit 1 | same |
| phase_2_marker_census | exit 0 | exit 0 | same |
| phase_3_dimensional | exit 0 | exit 0 | same |
| phase_4_source_base | exit 0 | exit 0 | same |
| phase_5_streaming_incremental | exit 0 | exit 0 | same |

- **finding 5 (BLOCKER)**: docs/sprints/structural-breaks-downstream/demos/phase_1_carried_in.py:103-109 (`src_unchanged`, step 3 "no src change since the baseline") runs `git diff --stat <baseline_sha> -- src` and requires it to be empty. That held at the phase-1 commit and cannot hold at any later commit, since phases 2-5 change 23 src files. The demo prints `FAIL: 3. no src change since the baseline` and exits 1, deterministically in both runs. Steps 1a, 1b and 2 (identity harness: 88 cases equal the baseline) pass. Fix: scope step 3 to phase 1's own commit (diff d838b37's parent against d838b37 for `src`), or drop it from the demo now that the harness proves the identity.

## Other checks

- **Config boundary**: no defaults, `or` fallbacks or `dict.get` fallbacks on author-configurable values were added. The marked-bundle branch only fires when a config-named column is absent and `forge_corruption` is non-empty; otherwise the original error path is unchanged. The new `where_matches_no_row: bool = False` fields are internal plan-dataclass fields set by the resolver, not author config. The `census.history_series.get(kind, {})` in `_seriesless_fill_exprs` reads sidecar data, not config.
- **Reader-first**: `_seriesless_fill_exprs` reads the `"history"` relation by name in SQL, as `derivations/` and `conformance.py` already do. No new `run.duckdb` or `base.json` parsing outside the reader.
- **Decision 19** (history-tracked column with no series reads its records cell at the tape's end): code matches the stated rule (`horizon_ns <= slice_at` returns `{}`; unmarked untouched; sidecar `row_census` used only to skip the SQL check). The value is a base-layer value, so Principle 3 holds.
- **Spec contracts**: `CorruptionMark`, `Sidecar.forge_corruption`, `write_base_emit(marks, census_branch)`, `column_absent_notice` and the result phrasings match the spec. Additions not in the spec (`BundleTableSites`, `record_notice`, `matching_no_row_sql`) all have production callers.
- **Gate 7c**: nothing found where the spec prescribed a duplicate of an existing helper.

## Recommendation

**REVISIONS NEEDED** (one blocker: finding 5, the phase 1 demo fails at HEAD). Observations 1-4 are surfaced for the user's per-item decision.
