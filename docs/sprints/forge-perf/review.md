# Sprint Review: forge-perf (phases 0-2)

**Date:** 2026-12-22
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)
**Diff:** `b0b1992a..f3b420c1`

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 1 | No TODO, stub or uncalled new symbol; `materialized` and `_wrap_horizon_sql` fully removed. Two docstrings name a consumer that does not exist. |
| 2. Consistency / DRY | observations | 2 | New helpers have no twin in `src/`; `asks_cost.thp_setting` repeats `tools/merge_gate.read_thp`. Two arm docstrings are stale. |
| 3. Test names | clean | 0 | New and changed test names and docstrings match their bodies. |
| 4. Test value | observations | 3 | Every new mechanism has a deciding test (table below); weak peak bounds and `> 0` assertions. |
| 5. Coverage | observations | 2 | 7758 passed. `staging.py` 99 % (184), `asks_cost.py` 98 % (200-201, 341); other misses are outside changed code. |
| 6. Type-ignore density | clean | 0 | No `type: ignore` added. |
| 7. Spec <-> codebase | observations | 4 | Contracts match (`StagingStore`, `EventLogSql`, `base_relations` on the window log are additions). Gain and identity evidence is incomplete. |
| 8. Workspace | clean | 0 | `git status --porcelain` empty before this file. |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files`: every hook passed, tree unchanged. |
| 10. Demos | clean | 0 | None by ruling (control amendment 5). |

No path was found that changes output rows or their order. The log's `ROW_NUMBER` key
leaves ties only between rows identical in every output column; the only staged relation
read twice would be rebuilt, not lost; no statement evicts a horizon it reads; every
`src/` caller that runs tape or log SQL registers first.

## Deciding tests (gate 4)

| Check | Deciding test | Wrong result it catches |
|---|---|---|
| Build on first read only | `test_registering_builds_nothing`, `test_first_read_builds_only_the_relations_it_names` | An eager build of every registered relation |
| Dependencies built first | `test_a_relation_over_staged_relations_builds_them_first` | An arm built before its horizon table (statement fails) |
| Two horizons, LRU | `test_third_horizon_evicts_least_recently_used` | Unbounded holding, or FIFO instead of LRU |
| Never evict a read horizon | `test_eviction_never_drops_a_horizon_the_statement_reads`, `test_statement_reading_three_horizons_keeps_them_all` | A table dropped under the running statement |
| Single-read drop, DESCRIBE excluded | `test_single_read_dropped_after_first_reading_statement` | The log held in memory, or dropped by a DESCRIBE |
| Re-register | `test_reregistering_same_statements_does_nothing` | A rebuild (different `random()` draw) |
| `query_batches` refusal | `test_query_batches_refuses_a_staged_relation` | A batched read reaching DuckDB, or building first |
| Failed build | `test_failing_build_raises_and_leaves_no_table` | A partial table left behind |
| Staged = recipe | `test_horizon_store.py` (staged rows, every T, walked twice) | Different rows or order, or a stale table after eviction |
| Staged log = one statement | `test_staged_log_equals_the_one_statement_log`, `test_same_instant_ties_on_a_marked_bundle`, `test_windowed_log_equals_the_one_statement_log` | A lost or duplicated row, a shifted `id`, a type taken from the first arm |
| Arm statement order | `test_each_arm_is_one_statement_in_declaration_order` | Arms reordered (not visible in output: the numbering re-sorts) |
| Pruned wrap | `test_shadow_wraps_one_cte_per_mapped_name`, `test_each_unit_binds_the_staged_relations_it_reads` | An unread relation bound (and so built) |

## Findings

### Gate 1: Dead code
- **1.1** observation, small. `src/fabulexa_forge/reader/staging.py:56,58` name "a guarded result"
  as a staged relation. That consumer is phase 3, moved to `forge-perf-2` (no-future-scaffolding).

### Gate 2: Consistency / DRY
- **2.1** observation, small. `tools/qa/asks_cost.py:156` `thp_setting` repeats
  `tools/merge_gate.py:385` `read_thp` (same file, same bracket parse; differs only in the
  absent value).
- **2.2** observation, small. `src/fabulexa_forge/exporters/source/events.py:834` and `:1257`
  still call each arm a "UNION-ALL arm"; the arms are now staged one at a time.

### Gate 4: Test value
- **4.1** observation, small. `tests/exporters/source/test_windowed_event_log.py:524`,
  `tests/playback/test_shaped_state.py:884`, `tests/exporters/dimensional/test_windowed_compile.py:333`:
  limits now sit 2.17x to 4.87x above the shipped ratio and the docstrings name no regression they
  catch. The log test's own docstring says a second horizon build is not caught by peak.
- **4.2** observation, small. `tests/qa/test_asks_cost.py:127-128,204` assert `rows` is an int,
  sum `> 0` and `> 0` on a fixture whose per-table and event counts are fixed.
- **4.3** observation, small. The pruned wrap binds by the quoted name's presence in the SQL text
  (`src/fabulexa_forge/exporters/base_relations.py:61`). A future builder that reads a base table
  unquoted would read the untruncated physical table with no error. Every builder quotes today and
  no test pins that precondition as such.

### Gate 5: Coverage
- **5.1** observation, small. `tools/qa/asks_cost.py:200-201`: a refused stream pull (an error
  path) is untested.
- **5.2** observation, small. `src/fabulexa_forge/reader/staging.py:184`: a statement naming an
  unregistered staged relation is untested.

### Gate 7: Spec <-> codebase
- **7.1** observation, small, to close before acceptance. Success criteria 1 to 3 are not yet
  shown. At 21:48, `~/.cache/forge-perf-build/` held a gain check for phase 1 (`2586b069`) only,
  none for `f3b420c1`; its clean-identity `compare` ended exit 1 because it ran before the
  baseline records existed (`after1/ci-compare.console`: `FileNotFoundError`); nothing in the
  repo records before/after figures. Batches were still running, so this is unfinished work,
  not a measured failure.
- **7.2** observation, medium. Spec phase 0's Purpose and the Module Changes table say the tool
  runs section 1's rows as well as section 3's rounds. `tools/qa/asks_cost.py` runs only the ask
  rounds and the stream pull; validate, export, drip and corrupt rows stay in an off-repo kit.
- **7.3** observation, small. `src/fabulexa_forge/reader/staging.py:121` drops a half-built
  relation on `Exception` only. A `KeyboardInterrupt` between two arm statements leaves the temp
  table on the connection while `built` does not list it, so a library consumer that retries gets
  "already exists" until the emit is reopened.
- **7.4** observation, small (spec-time miss). The spec prescribed a new THP reader without
  naming the one in `tools/merge_gate.py` (see 2.1).

## Recommendation

**APPROVED-WITH-NOTES** — no blockers; observations above. 7.1 is the gate on byte identity and
should be closed by the sprint's own gain check before "READY FOR ACCEPT".

## Rulings (orchestrator, 2026-12-22)

Every observation got a size and a decision when it was found (policy § Findings). Fixed ones are fixed in
the closing pass, in the same branch; none is filed.

| Observation | Size | Decision |
|---|---|---|
| G7 gain/identity results for phase 2 not yet in; phase 1 clean-identity compare exit 1 | — | Process, not code: closed by the gain checks (the compare's exit 1 was the base capture still running; re-run once it finished). |
| G7 `asks_cost.py` runs no § 1 rows | medium | **Will not fix.** § 1's rows are CLI runs timed under the gate by `/usr/bin/time`, as the nightly's clean-identity and drip-timings checks already do; the tool measures what nothing else does (the asks). Spec phase 0 corrected to say so. |
| G7 interrupted build leaves an orphan temp table | small | Fixed (closing pass). |
| G7 spec missed the existing THP reader | small | Fixed with G2: one shared reader; spec phase 0 corrected. |
| G1 docstrings name a "guarded result" consumer | small | Fixed (the range guard is forge-perf-2's phase 3). |
| G2 `read_thp` duplicated | small | Fixed (closing pass). |
| G2 stale "UNION-ALL arm" docstrings | small | Fixed (closing pass). |
| G4 peak tests' loose limits, no named regression | small | **Will not fix** (disagreement with the reviewer, re-decided): naming the regression a bound kills means measuring a mutant, and the owner ruled no mutation testing (2026-12-22). The limits are kept; their docstrings state only the shipped figures. One horizon is guarded by `test_windowed_compile_opens_the_end_horizon_only`, not by peak. |
| G4 weak `> 0` assertions in `test_asks_cost.py` | small | Fixed (closing pass). |
| G4 unquoted base-table read bypasses the wrap | small | Fixed (closing pass). |
| G5 refused stream pull untested | small | Fixed (closing pass). |
| G5 unregistered staged name untested | small | Fixed (closing pass). |
