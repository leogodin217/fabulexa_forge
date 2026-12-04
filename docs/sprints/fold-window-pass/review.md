# Sprint Review: fold-window-pass

**Date:** 2026-12-03
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

Diff base: `git merge-base HEAD base-format-15`; one phase, commit fddef8d.

## Files read

Sprint diff: `src/fabulexa_forge/derivations/row_state_events.py`, `tests/derivations/_fold_emits.py`, `tests/derivations/test_row_state_events.py`, `docs/sprints/fold-window-pass/demos/phase_1_fold_window_pass.py`, `docs/sprints/fold-window-pass/state.yaml` (read; one-line status change), `docs/sprints/fold-window-pass/spec.md`.
Tier 2: `src/fabulexa_forge/derivations/` and `tests/derivations/`, `tests/_support/` listed; `tests/_support/duckdb_introspect.py` and `emit_rows.py` consulted by name; a text search of src and tests for `enable_profiling`, `peak_buffer` and `random.Random` found no pre-existing profiling helper (only corrupter test RNG subclasses, a different shape).

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 1 | `_build_fold_cte` has one call site; no scaffolding, no dead symbols, ASOF helper fully removed |
| 2. Consistency / DRY | clean | 0 | `write_wide_fold_emit` builds on `write_fold_emit`; `measure_fold_peak` duplicates nothing in tests/_support or tests/derivations |
| 3. Test names | clean | 0 | Every new test name matches its body; tie tests loop both write orders, oracle compares every column on every row |
| 4. Test value | observations | 1 | Oracle is independent and discriminating; one tie test does not fail on the old builder |
| 5. Coverage | clean | 0 | `row_state_events.py` 100% (70/70); sprint adds no new src file |
| 6. Type-ignore density | clean | 0 | No `type: ignore` added in the diff |
| 7. Spec <-> codebase | observations | 1 | Contracts match; spec's "fails today" claim is wrong for one test |
| 8. Workspace | clean | 0 | `git status --porcelain` empty before and after the gates |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` all hooks Passed, tree left unmodified |
| 10. Demos | observations | 1 | Deterministic digests across two runs; source arm is 67% of the export peak |

## Findings

### Gate 1: Dead code

- **finding 1**: `_build_fold_cte` is called from exactly one site (`src/fabulexa_forge/derivations/row_state_events.py:358`, verified with find_references), and its docstring restates the window-pass paragraph that `build_row_state_events_sql`'s docstring also carries (lines 135-170 vs the after-image paragraph). The spec permitted a private helper called only from the builder, so this is spec-sanctioned; the Over-Engineering "premature helper" row would still inline it. Severity: observation.

### Gate 4: Test value

- **finding 2**: `TestSameInstantTies::test_value_beats_null_at_the_same_instant` (`tests/derivations/test_row_state_events.py:1577`) passes against the pre-sprint builder (I ran the three new classes against the old module copied to the scratchpad: 3 failed, 9 passed; the passing one is this test). It still fails under a `DESC NULLS LAST` mutation of the new tie order (`row_state_events.py:189`), so it pins Decision 3's "NULL never beats a value", but it is not a before/after discriminator. Severity: observation.

### Gate 7: Spec <-> codebase

- **finding 3**: Spec § Claims row 2 says `TestSameInstantTies` (all three tests) "fails" today; in fact only two of the three do (finding 2). Documentation drift in the spec's claim table, not a code defect. Severity: observation.

### Gate 10: Demos

- **finding 4**: Both runs print identical digests (8673d3e602818099 / 3c86e324639b78f9 / dda2415c42051c9f), identical row counts (10956) and identical DuckDB peaks (15.8 / 18.2 / 19.2 MB, ratio 1.22x). RSS jitters about 1% (fold 785.1 vs 777.5 MB; export 2357.4 vs 2339.6 MB). The demo reports the source arm beyond the fold as 1.56-1.57 GB, 67% of the export's peak, so after this sprint the out-of-scope source arm (Decision 7) is the larger share at default threads. Informational for control; no code defect. Severity: observation.

## Claims -> deciding tests

| # | Claim | Deciding test | Verified |
|---|---|---|---|
| 1 | Output unchanged on conformant emits | `tests/derivations/test_row_state_events.py:1495` (`test_after_images_match_point_in_time_oracle`, 3 scopes). The oracle is a separate SQL `ORDER BY sim_time DESC LIMIT 1` over `history` (`_oracle_value`) and an independent event-key rebuild (`_expected_event_keys`); it does not call the fold's SQL or an ASOF. Passes. | PASS. Gap: a mutation run of the oracle against the new fold was not performed; the oracle emit has no same-instant ties by construction (distinct instants per series), so ties are covered only by claim 2. |
| 2 | Ties: least value, write-order independent; value beats NULL; all-NULL stays NULL | `test_row_state_events.py:1568`, `:1577`, `:1585` | Implemented at `row_state_events.py:187-189` (`"value" DESC NULLS FIRST` with history before events); 1568 and 1585 fail on the old builder, 1577 does not (finding 2) |
| 3 | NULL-faithful carry | `test_row_state_events.py:1594` (`test_mid_series_null_reads_null_until_next_change`); carry wraps the value in a one-element list (`row_state_events.py:181`) | Fails on the old builder, passes on the new |
| 4 | Peak memory sub-linear in width | `test_row_state_events.py:1625` (`test_peak_buffer_memory_bounded_across_after_image_width`) | I reran the same emit (12 records, 22 tracked, seed 22) through the old builder: 20,283,392 B at 2 columns vs 203,522,048 B at 22 = 10.03x, over the 3x bound. New builder: demo 1.22x at 121 records. The bound is meaningful in both directions. |
| 5 | Source arm measured, reported | Demo `docs/sprints/fold-window-pass/demos/phase_1_fold_window_pass.py` (finding 4) | Reported; local-only, no test by design (Decision 6) |

Decision 2 (NULL carries as NULL) and Decision 3 (least non-NULL value on a same-instant tie) are implemented as the spec states, and each has a test that can fail (shown against the old builder and, for the NULL-order direction, by mutation reasoning).

## Config boundary and principles

No author-configurable value is defaulted or invented in the diff: the changed source builds SQL from the sidecar-derived property lists and the caller's `properties` / `change_scope`; `sorted(tracked_props)` only orders an IN list. No version literal (test_version_literal_hygiene) appears in the diff; the numeric literals are record, column and row counts. No TODO, commented-out code or print in src or tests (the demo prints by design). The relation names `"history"` and `"records__<kind>"` stay unqualified as the spec requires. `ASOF LEFT JOIN` no longer appears in `row_state_events.py` (the extra gate).

## Recommendation

**APPROVED-WITH-NOTES** — no blockers; four observations recorded (findings 1-4).
