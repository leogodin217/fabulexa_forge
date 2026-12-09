# Sprint Review: corrupt-at-scale

**Date:** 2026-12-05
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)
**Diff base:** `95b5a4d..HEAD` (sprint commits f58e3a0, 4f48e8d, 2a3f8e6, e94b27f, d486ace, 73d1892)

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 1 | No scaffolding, no TODO/Future, no uncalled public symbol; a few tiny one-use helpers |
| 2. Consistency / DRY | observations | 3 | Four near-identical series-key builders; two `_series_verdicts`; two relation-registration managers |
| 3. Test names | clean | 0 | Read test_scale, test_working_connection, test_golden_output, test_pools, mirror claim-5 tests: each body does what its name says (ratio, determinism run twice, locate-vs-oracle) |
| 4. Test value | observations | 2 | 12 near-identical round_trip_failures tests; O13 leaves schema_drift's claim-5 arm weaker |
| 5. Coverage | observations | 2 | Every new file >= 85% (mirrors.py 100%); two uncovered error paths |
| 6. Type-ignore density | clean | 0 | 0 `type: ignore` added in tests (and none in the src diff) |
| 7. Spec <-> codebase | observations | 3 | Contracts match; OOM masked by `duckdb.Error` catches; spec text for `conn-<n>` stale; O13 caveat |
| 8. Workspace | clean | 0 | `git status --porcelain` empty before and after pre-commit |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` rc=0, every hook Passed, tree unmodified |
| 10. Demos | clean | 0 | Run by orchestrator (not run by this review) |

Goldens: `git diff f58e3a0 -- tests/corrupters/golden` is empty (checked).
Corrupter + `test_connect_configured` suites shuffled: 1123 passed, 34 xfailed (the xfails are pre-existing ledgered tests of sprint 2).

## Findings

No blockers.

### Gate 1: Dead code

- **O-1.1** (observation) Short one-use helpers: `_lifecycle_cells` (8 lines) and `_pooled_column_specs` (8 lines) in `src/fabulexa_forge/corrupters/operations/mispoint_reference.py`; `_taken_sentinels` (13 lines) in `dangle_reference.py`. CLAUDE.md "Premature helpers"; each is named and small, so judged observation only. No sprint-added public symbol lacks a production caller (checked by name count across `src/`; deleted scanners have no remaining reference outside the pending design doc).

### Gate 2: Consistency / DRY

- **O-2.1** (observation) The `(record_kind, property_name_for_prop_column(col), record_id)` key builder is written four times with different gating: `null_cells.py:54 _tracked_series`, `dangle_reference.py:153 _tracked_series`, `mispoint_reference.py:668 _tracked_series`, `mutate_cells.py:200 _cell_series`. `mispoint_reference.is_tracked_reference` already names one of the gates; the others re-state theirs inline.
- **O-2.2** (observation) Two unrelated `_series_verdicts` with different signatures and return types (`mutate_cells.py:233`, `duplicate_rows.py:273`); and `_UNIT_COLUMN = "__unit__"` is defined in both `mirrors.py:60` and `freeze_series.py:63`.
- **O-2.3** (observation) `mirrors._registered` (`mirrors.py:~66`, process-global `m<n>` counter) is a second implementation of `CorruptState.register_relation` (`state.py`, per-state `w<n>`). Recorded decision O10 (mirrors take a bare connection) explains it; the duplication is the cost.

### Gate 4: Test value

- **O-4.1** (observation) `tests/corrupters/test_mirrors.py:593-721`: about 12 `test_round_trip_failures_*` tests share one body shape (`_round_trip_state(...)` then `assert _a001_round_trip_failures(state) == [...]`) and differ only in literals. Parameterization candidate (ids already exist as the names).
- **O-4.2** (observation) Claim 5 at the operation grain (`test_mirrors.py:1258`) holds `schema_drift` retype at one column in both arms (decision O13), so the test cannot detect a per-defect statement in the retype path; only a per-column one is excluded by design.

### Gate 5: Coverage

Measured: `corrupters` + `reader` with the specified command. New file `mirrors.py` 100% (208/208). Touched: `state.py` 99%, `engine.py` 100%, `selection.py` 99%, `_impact.py` 99%, `base_writer.py` 98%, `reader/emit.py` 81% in this scoped run (the file is shared; its misses are in `open_emit`/`query_batches`, not sprint code, except the line below).

- **O-5.1** (observation) `src/fabulexa_forge/reader/emit.py:245-246`: the `OSError` branch of `_connection_spill_dir` (a sprint-added error condition, `RuntimeEnvironmentError`) is not exercised by `tests/reader/test_connect_configured.py`.
- **O-5.2** (observation) `src/fabulexa_forge/corrupters/operations/duplicate_rows.py:219-222, 259-263`: the out-of-domain domain-cache path of conflicting duplicates (changed this sprint at ~line 223) is uncovered.

### Gate 7: Spec <-> codebase

7a (decisions): O1-O13 read. I agree with each; no DISAGREEMENT. O2 (`conn-<n>-<random>` via `mkdtemp`) is sound; O13 accepted with the caveat in O-4.2 and O-7.3.
7b (contracts): `connect_configured`, `CorruptState.connection/register_relation/close`, `TablePopulation`, `resolve_population_with_indices`, `PooledCells/Rows/Series`, `current_value`, and all seven mirror signatures match the spec (`series_latest` is an added eighth, recorded as O11/O12). No contract is worse than the spec.

- **O-7.1** (observation) `sentinel` cast (`operations/_mutations.py`, `except duckdb.Error` -> `CorruptValidationError`) and `schema_drift._cast_column` (`except duckdb.Error` -> `CorruptValidationError`) now run on a memory-limited connection. `duckdb.OutOfMemoryException` is a `duckdb.Error`, so an out-of-memory failure during the retype cast surfaces as "cannot retype ... to ..." (a config error) without the reader's limit sentence. The writer path already re-raises OOM explicitly (`base_writer.py`), showing the case was considered there.
- **O-7.2** (observation, spec-time miss) The spec's contract and phase-2 demo text say `conn-<n>`; the code and decision O2 use `conn-<n>-<random>`. Spec/doc text should follow the code.
- **O-7.3** (observation) O13: `schema_drift` statement count grows with the columns listed in `retype_to`, which the spec's "fixed number of statements per operation" does not literally allow. Bounded by author config, not population; sprint 2's oracle may want one statement set.

## Claims -> deciding tests

| Claim | Test |
|---|---|
| 1 goldens byte-identical | `tests/corrupters/test_golden_output.py:75` (determinism `:83`); `git diff f58e3a0 -- tests/corrupters/golden` empty |
| 2 ratio | `tests/corrupters/test_scale.py:188` (ledger entry removed in phase 4; ledger net -14) |
| 3 connections | `tests/corrupters/test_working_connection.py:118`, `:140`, and `:151` (no `duckdb.connect(`) |
| 4 Python allocation | `tests/corrupters/test_scale.py:526` |
| 5 mirrors | `tests/corrupters/test_mirrors.py:1103` (8 mirrors, parametrized); operation grain `:1258` |

Phase 6 figures (`~/.cache/forge-control/doc6-s1/results.tsv`, THP madvise): drop_1pct 7.0 s / 2.07 GiB; count50 6.4 s / 2.29 GiB; every_op_1pct 28.5 s / 2.49 GiB; all `ok`. `compare_count50.txt`: defects.json, base.json and every table SAME as the triage's kept output. Ledger: 14 entries removed (corrupters 11, cli 2, integration 1).

## Recommendation

**APPROVED-WITH-NOTES** - no blockers; 11 observations (gate 1: 1, gate 2: 3, gate 4: 2, gate 5: 2, gate 7: 3). Mergeable; fix-vs-accept is the user's call.
