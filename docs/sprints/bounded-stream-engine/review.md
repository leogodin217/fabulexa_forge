# Sprint Review: bounded-stream-engine

**Date:** 2026-12-04
**Reviewer:** Claude (fresh eyes, tier-2 context loaded). The reviewer had no write tool;
the orchestrator recorded its report here verbatim in substance.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | clean | 0 | Scaffolding greps empty; sprint-added public symbols have production callers. |
| 2. Consistency / DRY | observations | 1 | `_kind_records_repeat` repeats a count query per stream on one kind. |
| 3. Test names | clean | 0 | Names match bodies across the changed test files. |
| 4. Test value | clean | 0 | No multiplication groups or weak assertions found. |
| 5. Coverage | blockers | 1 | `_duckdb_temp_dir` empty-string error path uncovered; new files otherwise >85%. |
| 6. Type-ignore density | clean | 0 | No `# type: ignore` added in tests. |
| 7. Spec ↔ codebase | observations | 2 | Stale `open_emit` Raises text; forward reference to sprint 2 in `selection.py`. |
| 8. Workspace | clean | 0 | `git status --porcelain` clean. |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0, no files modified. |
| 10. Demos | clean | 0 | All six demos exit 0 twice; only PID/tmp-path lines differ. |

## Findings

### Gate 2: Consistency / DRY

- **`_kind_records_repeat` per stream**: `src/fabulexa_forge/exporters/streaming/engine.py:1611`
  (`_iter_kind_streams_inner`, and the matching call in the snapshot path) runs one count
  query per stream, so streams on the same kind repeat it; observation.
- **`_nonempty_mixer_topics`**: `src/fabulexa_forge/cli.py`: an `isinstance(events, Generator)`
  narrowing plus a second engine pass; judged acceptable; observation.

### Gate 5: Coverage

- **Untested error path**: `src/fabulexa_forge/reader/emit.py:158-159`, `_duckdb_temp_dir`
  raises `RuntimeEnvironmentError` when `FABULEXA_FORGE_DUCKDB_TEMP_DIR` is `""`; no test;
  blocker.
- **Uncovered lines**: `src/fabulexa_forge/exporters/streaming/mixer/scheduler.py:321`, `:333`
  and `src/fabulexa_forge/exporters/streaming/driver.py:156,288,292`, apparently older
  defensive branches; observation.

### Gate 7: Spec ↔ codebase

- **Stale docstring**: `src/fabulexa_forge/reader/emit.py` `open_emit` Raises says the memory
  limit is "unset, for DuckDB's own"; the code now defaults to 3GiB; observation.
- **Forward reference**: `src/fabulexa_forge/exporters/streaming/selection.py`
  `resolve_stream_selection` docstring names sprint 2's future change; observation.
- Phase 5's three extra migrated test files and phase 2's fix in `_sql.py` are consistent
  with the spec.

## Recommendation

**REVISIONS NEEDED** (one blocker, gate 5).

## Cycle 2 (after cleanup 5b09683)

**Recommendation: APPROVED-WITH-NOTES** (no blockers; observations carried).

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | clean | 0 | Scaffolding/print checks re-run over the whole sprint diff; sprint symbols referenced. |
| 2. Consistency / DRY | observations | 2 | Carried: `_kind_records_repeat` per stream (`engine.py:1611`, also the snapshot path); `_nonempty_mixer_topics` narrowing + second pass (`cli.py`), acceptable. |
| 3. Test names | clean | 0 | Reused; the new test's name matches its body. |
| 4. Test value | clean | 0 | Reused. |
| 5. Coverage | observations | 1 | Blocker resolved (`emit.py:158-159` covered). Remaining gaps predate the sprint: `driver.py:156,288,292`, `scheduler.py:321,333`, `engine.py:379-388`; sprint files 97-99%. |
| 6. Type-ignore density | clean | 0 | None added. |
| 7. Spec ↔ codebase | clean | 0 | Both docstring observations fixed. |
| 8. Workspace | clean | 0 | Clean. |
| 9. Pre-commit | clean | 0 | `--all-files` exit 0, nothing modified. |
| 10. Demos | clean | 0 | Six demos exit 0 on both runs; only PID-suffixed temp paths differ. |
