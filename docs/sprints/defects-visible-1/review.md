# Sprint Review: defects-visible-1

**Date:** 2026-12-12
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)
**Diff base:** `5d5baa9` (HEAD `14d1932`); four phase commits, tree clean.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 1 | No TODO/Future/print/commented code; every new public symbol has a production caller. One single-site helper (`_hop_cells`). |
| 2. Consistency / DRY | observations | 2 | `_membership_order_by` and `_hop_cells` are called from one site each; no duplicate of an existing helper found. |
| 3. Test names | clean | 0 | Names match bodies; the order, determinism and refusal tests assert what they claim (determinism test compares two runs and a permuted insertion order). |
| 4. Test value | observations | 2 | Mutants are named in each deciding test's docstring. The only weak shapes are `assert x is not None` type-narrowing guards. The golden test's source drip covers one window, not two. |
| 5. Coverage | clean | 0 | Area union: 2907 passed, 14 skipped, exit 0, 14 min 49 s. Every changed src file is at 94-100%; every uncovered line in a changed file predates the sprint. |
| 6. Type-ignore density | clean | 0 | 0 `type: ignore` added in tests. |
| 7. Spec <-> codebase | observations | 3 | All contracts match. The docs name removed or changed symbols and behaviour, which the for-fold note schedules. Two small spec-text drifts. |
| 8. Workspace | clean | 0 | `git status --porcelain` empty before this report. |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0, all 8 hooks passed (ruff, ruff format, mypy strict, yaml, toml, bundles check). |
| 10. Demos | clean | 0 | 4 demos x 2 runs, all exit 0. Phase 1 and 2 output is byte-identical. Phases 3 and 4 differ between runs only in `tempfile` directory names, and are identical once `/tmp/tmp*` is normalised. |

## Findings

### Gate 1: Dead code

- **obs 1.1**: `_hop_cells` (`src/fabulexa_forge/derivations/reference_resolution.py:492`) has exactly one call site (`:565`, the `reads` list comprehension). It is a 4-line helper whose docstring is longer than its body. Observation only, since it reads clearly.
- Scans: `# Future:`, `# TODO:` and `print(` are absent from the sprint's `src/` diff. No loop body is pass-only. The only `+ x = y` rename is `prev_alias = anchor`, which the hop loop reassigns, so it is live.
- New public symbols and their production callers:
  - `build_records_row_ordinal_sql`: `grains.py`, `reference_resolution.py`.
  - `reference_path_join`: `fk.py:324,918` and `lookup.py:105`.
  - `membership_edge_order_keys`: `grains.py`.
  - `records_filter_conditions`: `relations.py` and `row_state_events.py`.
  - `resolve_upsert_delivery`: `engine.py`.
  - `WINDOW_KEY_DUPLICATE`: `windowing.py`.
  - `canonical_tables` is a test helper, used by two test files.

### Gate 2: Consistency / DRY

- **obs 2.1**: `_membership_order_by` (`src/fabulexa_forge/exporters/dimensional/grains.py:188`) is called once, at `:489`. It is documented and testable, and the sibling `_HISTORY_POINT_ORDER_BY` is a constant, so the pair reads symmetrically. Not worth a fix.
- **obs 2.2**: `_hop_cells` (see 1.1).
- Siblings compared: the `records_filter_conditions` extraction removes duplication rather than adding it. `_least_copy_sql` and the membership edge's `arg_min` arm are different rules over different relations. The two-arm shape deliberately mirrors `_build_rows_cte`, as the code comment says. `lookup.py` now imports `reference_path_join` from `fk.py`. That is an existing dimensional-package edge, since the `fk` module already exports builders to its siblings.

### Gate 4: Test value

- **obs 4.1**: `tests/integration/test_clean_identity.py:24-28,449-453`: `drip-source` runs one window (golden `"windows": 1`). The spec says "one incremental drip to completion per mode ... over at least two windows". The test docstring justifies it (source needs a resolved anchor, so it runs the calendar regime over a 100 ns tape). The base and dimensional drips run 3 windows. Source multi-window identity is therefore not pinned by the golden.
- **obs 4.2**: `assert outcome.window is not None` / `assert dimensional is not None` in the new tests (`test_window_key_fallback.py`, `test_windowing.py`) are mypy narrowing guards, not value assertions. No `len(x) > 0` shapes were added.
- No test multiplication: `test_clean_identity.py` is one parametrized golden test over the inputs, and `test_window_key_fallback.py` parametrizes clean and rejoin.
- No registry or mutants tool is named in CLAUDE.md. Each deciding test names its mutant in its docstring.

### Gate 7: Spec <-> codebase

- **obs 7.1 (known item, classified)**: `docs/architecture/incremental.md:64` still names the removed `check_window_key_unique`. This is an observation. The out-of-repo for-fold note `~/.claude/handoffs/s5-design/for-fold/sprint-1.md:112-124` schedules that exact update for the fold, and it also names the delivery-table row at `incremental.md:222` and `derivations.md` § reference-resolution. It is not a code defect; it is a canonical-doc timing item.
- **obs 7.2 (other in-repo references to removed or changed symbols and behaviour)**, all docs and none in `src/`:
  - `docs/architecture/derivations.md:729` gives the old signature `build_reference_path_sql(fork_path, anchor_kind, hops, terminal_projection)`. It lacks `sidecar` and `per_anchor_row`, and it calls the relation "a LEFT JOIN on record_id" for every hop. The for-fold note covers this section.
  - The docs describe `WindowKeyDuplicate` as an unconditional refusal on any bundle: `incremental.md:222,306,500,548`, `playback.md:513`, and `.claude/skills/export-config/SKILL.md:815`. The lines at `incremental.md:306,500` call it "the only data-level refusal". They are now unmarked-only. `docs/architecture/dimensional.md:119,521,619` still describe the reference path as one row per record without the per-row, least-copy form. `docs/sprints/windowed-peaks-under-bound/spec.md` is a historical sprint spec and not live.
  - `src/` has no stale reference to a removed symbol. The docstrings in `engine.py`, `windowing.py` and `shaped.py` were updated; `engine.py:281`, `validation.py:18` and `shaped.py:392` only name the guard.
- **obs 7.3 (spec text vs implementation, no behaviour gap)**:
  - The spec's `build_records_row_ordinal_sql` docstring says it follows `build_records_relation_sql` "including a marked bundle's absent filter key matching no row". The implementation docstring (`row_state_events.py`, "is the caller's, which drops it and narrows the whole query to no row") leaves that to the caller. The engine's `matching_no_row_sql` path does it, and `test_corrupted_bundle.py` covers the binder-error path. The spec says the numbering is rendered "through one private helper". The code reuses `_build_rows_cte` directly. This is the better outcome, since the fold text is unchanged.
  - The spec's Phase 3 table was patched mid-sprint to add `reader/relations.py` and Sprint decision 6 (edge `join_index`). Both are consistent with the code.
- Contracts checked against the spec (all match, signatures included):
  - `build_records_row_ordinal_sql`.
  - `build_reference_path_sql(sidecar, fork_path, anchor_kind, hops, terminal_projection, *, per_anchor_row)`.
  - `build_membership_edge_sql`: projection `(record_id, join_index, resolved)`.
  - `resolve_upsert_delivery(emit, table_decl, end_sql, window, notice_sink) -> Literal["upsert","snapshot"]`.
  - `WINDOW_KEY_DUPLICATE`.
  - The history-point and membership `ORDER BY`.
  - Base's `min(CAST(cell AS VARCHAR))` fill.
  - The records grain's `(record_id, row_ordinal, edge join_index...)` order.
- Config boundary: the diff touches no author-config value and adds no default, `or` or `.get` fallback on config. `records_filter_conditions`'s `col_types.get(col_name, "VARCHAR")` is moved, unchanged pre-sprint code, and an absent column still fails at the binder.
- Probe's 47 failing tests: none edited.
  - `test_fold_sql_golden.py`, `test_fold_row_grain.py`, `test_row_state_events.py`, `test_versioned_intervals.py`, `test_engine.py`, `test_change_scope.py`, `test_corrupted_tape_consistency.py`, `test_driver.py`, `test_scd.py`, `test_mixer.py` and `test_date_ref.py` are all absent from the diff.
  - `tests/derivations/golden/*` is untouched.
  - The clean-identity goldens appear only in the Phase 2 commit `7cbb680`, unedited after.
  - The existing tests that were edited are not on the list. `test_corrupted_bundle.py` pins a binder-error text that the new SQL shape changes. `test_grains.py`, `test_windowed_compile.py`, `test_windowing.py` and `test_corrupted_drip.py` follow the new total order, the new fixture sites and the renamed guard. `test_export_dimensional.py` tightens substring assertions.
  - `tests/exporters/test_base_relations.py::test_dimensional_fk_hop_shadowed_total` was rewritten to a two-hop chain. It also gained `test_dimensional_fk_record_id_terminal_reads_no_target`, which pins the new documented `record_id` terminal rule: the last hop's target is not read. The rule is in the spec contract and the test explains why a conformant emit is unaffected.

## Claims -> deciding tests (every claim has one that names its mutant)

| Claim | Deciding test (file:line) |
|---|---|
| Total row order (history-point tie, membership repeated key, byte-identical across runs and insertion orders) | `tests/exporters/dimensional/test_grain_order.py:240` (tie), `:258` (membership copies), `:273` (byte identity, permuted insertion), `:224` (ascending) |
| 1: clean identity, every mode, spanning and rejoin | `tests/integration/test_clean_identity.py:503` (goldens), `:513` (rejoin passes conformance), `:533` (rejoin fan-out by one) |
| 2: no `window-key-duplicate` on Claim 1's inputs | `test_clean_identity.py:503` (notice sequences in goldens); `tests/exporters/dimensional/test_window_key_fallback.py:272` |
| 20: base exports a duplicated census-less bundle and a `schema_drift`-renamed column | `tests/exporters/base/test_duplicate_rows.py:124`, `:138`, `:155` (least-value fill) |
| 21: one extra row per duplicated anchor, none per target, least lookup, each copy's own reference | `tests/exporters/dimensional/test_duplicate_rows.py:199`, `:217`, `:231`, `:258`; `tests/derivations/test_reference_resolution.py:582,602,614,640,668,685` |
| 26: `via: membership` one row per row key, least member id, clean rejoin fan-out | `tests/exporters/dimensional/test_duplicate_rows.py:287`, `:300`, `:332` (join-order fan-out); `tests/derivations/test_reference_resolution.py:934,955,975` |
| 24: marked drip with a duplicated record, notice per window, equals the one-shot, unmarked refuses | `tests/exporters/dimensional/test_window_key_fallback.py:197`, `:220`, `:234`, `:254`; tier 2 at `:293` |
| 22: each kills a mutant | The mutants are named in the docstrings of the tests above. They were not re-run in this review. |

Success criteria that are not decidable from the committed tree (out of scope for this review, per the sprint rules) are the nhs double capture, the nine-world published-world compare with peaks and THP, and the sprint-end `make check`. They are flagged for control. They were not run here.

## Recommendation

**APPROVED-WITH-NOTES**: 0 blockers, 7 distinct observations (1.1 and 2.2 are the same `_hop_cells` item; the others are 2.1, 4.1, 4.2, 7.1, 7.2, 7.3). Mergeable. Every observation is surfaced for the user's per-item decision; none is a fix prescription.
