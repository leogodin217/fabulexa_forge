# Sprint Review: stream-recipes-and-fixtures

**Date:** 2026-12-05
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | clean | 0 | No Future/TODO/pass scaffolding added; `streams_with_events` has a production caller (`cli.py` `_nonempty_mixer_topics`); `_StreamFold`, `_build_stream_fold`, `_where_sql` all called from production. |
| 2. Consistency / DRY | observations | 1 | Event and existence paths now share one fold builder (good). `_compose_existence_query` has a single call site. |
| 3. Test names | clean | 0 | Names match bodies; the rewritten stops-once-seen test was replaced, not left stale. |
| 4. Test value | clean | 0 | Exact-value asserts (`== {"north_ward_beds"}`, statement counts, `failing_checks == failing`); no weak-assertion shapes in the diff; golden-scenario parametrization is by scenario, not copy-paste. |
| 5. Coverage | clean | 0 | engine.py 99%; the only miss (line 2345) is outside the sprint's code. `_nonempty_mixer_topics` fully covered (cli.py coverage measured via `--cov=fabulexa_forge.cli`). 910 passed. |
| 6. Type-ignore density | clean | 0 | 0 `type: ignore` added in tests; none added in src. |
| 7. Spec <-> codebase | clean | 0 | Signature/docstring of `streams_with_events` match the spec contract; `_nonempty_mixer_topics` keeps its signature; notes' decisions match the code. |
| 8. Workspace | clean | 0 | `git status --porcelain` empty (before and after demos). |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` all hooks passed (ruff, ruff format, mypy strict, understand --check). |
| 10. Demos | observations | 1 | Phases 1-3 exit 0 on both runs. Phase 3's output differs between runs (test order and timings). Phase 4 not run, by instruction. |

## Findings

### Gate 2: Consistency / DRY

- **observation**: `_compose_existence_query` (`src/fabulexa_forge/exporters/streaming/engine.py`, around line 1500) is called from exactly one site, `streams_with_events`. The spec prescribes it and it has its own docstring, so it is low priority, but the skill's one-call-site rule applies.

### Gate 10: Demos

- **observation**: `docs/sprints/stream-recipes-and-fixtures/demos/phase_3_conformant_row_state_events.py` prints the pytest summary line (`52 passed in 17.62s` vs `17.79s`) and the list of test names in pytest-randomly's order. Both vary run to run, though the result (52 passed, rc 0) is stable. Phases 1 and 2 are byte-identical.

## Notes

- Config boundary: no defaults, `or`-fallbacks or swallowed config errors were added. `streams_with_events` takes the config as given; an eager-rule failure raises `ExportError` before any statement runs, and a test pins this.
- Reader-first: the existence query goes through `Emit.query`; no ad hoc DuckDB access.
- Phase 4 (`phase_4_real_emit_kit.py`) was not run because another agent is editing the kit outside the repo. The orchestrator runs it afterwards. The kit is out of scope for this review.
- Spec 7c: the spec's helper additions do not duplicate existing helpers. `_build_stream_fold` replaces two inline copies of the same fold construction.
- Success criterion "no `query_batches` statement, one SELECT EXISTS per stream" is pinned by `tests/test_cli_mixer.py::test_nonempty_mixer_topics_reads_no_event_rows`. The ledger shows the 8 `test_stream_recipes.py` entries removed.

## Recommendation

**APPROVED-WITH-NOTES** (no blockers; 2 observations).
