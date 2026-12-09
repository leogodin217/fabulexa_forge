# Sprint Review: bounded-tier-one

**Date:** 2026-12-07
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)
**Diff base:** be20a29 (merge-base with base-format-15); commits 2b05c80, 2f073c3, e00bb16, 56059e9, 67976d8, b9390ee.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | clean | 0 | No scaffolding, TODOs or inert renames in the diff; every sprint-added public symbol (COPY_RANK_COLUMN, build_copy_rank_sql, build_copy_ranked_row_state_events_sql, build_record_id_repeat_sql, varchar_nulls_first_order) has a production caller. |
| 2. Consistency / DRY | observations | 2 | Repeat-check execution repeated at four sites; two single-use constants in events.py. |
| 3. Test names | clean | 0 | Spot-read test_copy_order, test_bounded_read and the S1-5 engine tests; names match bodies (30-run loop present, determinism checked across runs). |
| 4. Test value | clean | 0 | No len()>0 / transitive-equality weak shapes; the 2 `is not None` hits are narrowing asserts before use. |
| 5. Coverage | clean | 0 | 2714 passed; events.py 100%, snapshot.py 100%, row_state_events.py 100%, streaming/engine.py 100%. reader/emit.py 98% (lines 385, 643-644 are not sprint lines). |
| 6. Type-ignore density | clean | 0 | 2 added, in test_bounded_read.py, different shapes (index, operator). |
| 7. Spec <-> codebase | observations | 3 | S1-4 deviation recorded and judged; spec criterion grep not literally empty; spec contract self-contradictory (7c). |
| 8. Workspace | clean | 0 | `git status --porcelain` empty. |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` passed every hook. |
| 10. Demos | clean | 0 | All 7 demos exit 0 twice; output identical modulo run-dir stamps, wall time and RSS/peak figures. |

Golden invariant: `git diff e00bb16 -- tests/playback/golden` is empty. FORGE_REGENERATE_GOLDENS was never set.

## Findings

### Gate 2: Consistency / DRY

- **O-2a**: The "run the one-row repeat check and test `> 0`" step is hand-written at four sites: `playback/events.py::_answer_sql`, `playback/snapshot.py::_record_state_order`, `exporters/streaming/engine.py::_iter_kind_streams_inner` and `_iter_kind_snapshot_events`. Each does `cast(int, emit.query(build_record_id_repeat_sql(...), ())[0][0]) > 0`. Phase 5 centralised the SQL (build_record_id_repeat_sql) but not its execution, and the removed `_kind_records_repeat` was exactly that helper. Spec said "both heads call it". observation.
- **O-2b**: `_COPY_RANK_ORDER` and `_COPY_RANKED_PROJECTION` (events.py) are each read at exactly one site (`_answer_sql`); the 1-use constants could be inlined. observation.

### Gate 7: Spec <-> codebase

- **O-7a (S1-4, deviation)**: Spec lines 197-205 require the stream head's live query AND its seek snapshot to order by copy_rank. Implementation orders only the live query by copy_rank; the seek snapshot keeps the after-image tail (`_iter_kind_snapshot_events` passes `"after_image"` when the repeat check is positive; `_compose_snapshot_query` docstring says so). Judgment: justified. The snapshot reads the state-at fold, which carries no row ordinal (copy_rank joins on (record_id, row_ordinal)), and the spec's own "What Doesn't Change" freezes `build_state_at_sql`'s SQL and signature. Output is unchanged (stream goldens and `test_duplicated_record_events.py` pass; phase 6's real-emit seek peak 2.98 GiB is under the 4 GiB criterion with the tail kept). The deviation is documented in the 67976d8 note and in code docstrings. The cost: the snapshot still sorts by the full after-image tail, so the two stream paths use two copy-order mechanisms until a later sprint gives state-at a row ordinal. observation.
- **O-7b (7c, spec-time miss)**: The spec contract (lines 197-205) asked for something its own "What Doesn't Change" (lines 593-595) forbids, so a faithful implementation could not satisfy both. The audit caught what the spec did not; calibrate the spec process, not this sprint's code. observation.
- **O-7c**: Success criterion "no test under tests/playback names `team` or `tags`" with spec line 350's check `grep -rn "\"team\"\|\"tags\"" tests/playback` is not literally empty: `tests/playback/_golden_cases.py:138` has `restricted_owner_kind="team"`. It names the `team` kind of the bed_world fixture, not the removed `patient.team` collection (the goldens, frozen since e00bb16, name that kind too), so the intent holds and the literal check does not. Also `_fixtures.py` docstrings (lines 24, 56) describe the old collections historically. observation.

Other recorded decisions tested:
- S1-1 (explicit finally-close in `_iter_atom_event_rows`, and `iter_playback_events` closes every stream in its own finally): sound; the generator also covers the never-started case (nothing opened). Tests hold strong refs so a refcount-only implementation cannot pass them.
- S1-2 (`Emit.query_batches` typed `Generator`): typing only; the `cast` in `_engine_spies.py` it made redundant was removed. Sound.
- S1-3 (stream head re-measured in phase 6): evidence is outside the repo (kit); the sprint note records 2.92 / 2.98 GiB against Phase 1's 4.30 / 4.64 GiB. Not independently verifiable here; the in-repo demos' self-tests pass.
- S1-5 (three engine mechanism tests restated in copy_rank terms): assertions are at least as strong as before (copy_rank present only on the repeating kind, after-image tail absent, forced-positive output byte-identical).

Config boundary: no author-configurable value is defaulted or invented anywhere in the diff; `_BATCH_ROWS` is an internal constant, `record_identity=()` for the stream is a documented engine choice (it renders no identity off the records row).

## Recommendation

**APPROVED-WITH-NOTES** — no blockers; 5 observations (O-2a, O-2b, O-7a, O-7b, O-7c). Mergeable.
