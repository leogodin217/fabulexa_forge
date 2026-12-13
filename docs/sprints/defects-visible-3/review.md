# Sprint Review: defects-visible-3

**Date:** 2026-12-12
**Reviewer:** Claude (fresh eyes; tier-1 loaded, tier-2 loaded for the touched packages' siblings only where named below)
**Diff base:** `c5c631a` (merge-base with `defects-visible-3-work`); phase commits 47bde74, e45a3cf, 75a3347, 597a1da, 643134d.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | clean | 0 | no TODO / Future / commented-out code in the src diff; the sprint-added public symbols I checked all have production callers |
| 2. Consistency / DRY | observations | 3 | the translated-site order is written twice (derivations layer vs edge_render); two "tape's end beneath a shadow" mechanisms; two single-site helpers |
| 3. Test names | clean | 0 | 61 new test functions listed by AST; names match the bodies I opened (two files read in full) |
| 4. Test value | observations | 1 | three existence-only asserts beside exact ones in `test_elected_key_guard.py` |
| 5. Coverage | observations | 1 | 7078 passed; changed src files 97-100%; three sprint-added lines uncovered |
| 6. Type-ignore density | clean | 0 | 0 `type: ignore` added in tests |
| 7. Spec <-> codebase | observations | 2 | `StreamIdentity.keys` value type is wider than the spec (orchestrator decision); evidence.md has two wrong test lines |
| 8. Workspace | clean | 0 | `git status --porcelain` empty |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0 (ruff, ruff format, mypy strict, understand bundles) |
| 10. Demos | clean | 0 | all five demos exit 0 and print SUCCESS; two runs identical modulo temp paths |

Other required checks:
- `git diff c5c631a..HEAD -- tests/integration` is empty (0 bytes): the clean-identity goldens are unedited.
- Config boundary: no `or`-default, `dict.get(key, fallback)`, model default or swallowed validation error on an author-configurable value in the src diff. The `.get` uses I traced are `spec.column_renames.get(identity, identity)` (optional rename, absence means no rename), `identity.keys.get(...).get(record_id, record_id)` (spec step 4, a lookup miss renders the id), `state.deleted_records.get(kind, {})` (internal state). None is an author-specified value.

## Findings

All findings are observations. There are no blockers.

### Gate 2: Consistency / DRY

- **obs-1 (observation)**: The translated-site order (steps 1-3) is implemented twice. `derivations/truncated_tape.py` `_spine_index_sql` / `_ref_index_relations` / `_build_ref_index_joins` write the order for the `record_index` surface (spine at T, physical spine, orphan relation). `exporters/edge_render.py:139` `_physical_identity_relation_sql` and `:164` `_translation_relations` write it for the exporters. The spec prescribes the presenter's copy (Phase 5), and `derivations` presumably cannot import `exporters.edge_render` (edge_render's own docstring pins its layer direction), so this is a spec-time observation: a change to the order must now be made in both places. No test ties the two together.
- **obs-2 (observation)**: Two mechanisms read "the emit's own tape's end beneath a truncation shadow". `edge_render.py:157-161` qualifies `main."records__<K>"` directly. `exporters/dimensional/fk.py:365-383` `_at_emit_end_sql` rebinds every sidecar table to `main."<table>"` in a WITH through `shadow_base_relations`. Both are correct as written (their tests decide them); they are two idioms for one need.
- **obs-3 (observation)**: Two sprint-added helpers have a single call site: `edge_render.py:139` `_physical_identity_relation_sql` (called only at `:193`) and `reader/relations.py:288` `_presentation_key_literals` (called only at `:280`). Both are documented and tested through their callers; CLAUDE.md's "premature helpers" row says inline.

### Gate 4: Test value

- **obs-4 (observation)**: `tests/exporters/test_elected_key_guard.py:339` `assert events` and `:355`, `:357` `assert list(head.seek(...))` / `assert list(head.events(None, None))` pin only non-emptiness. Each sits beside an exact notice-count assertion that decides the test, so the claim is held, but the existence asserts could be exact counts.

### Gate 5: Coverage

- **obs-5 (observation)**: Three sprint-added lines are uncovered by the run: `src/fabulexa_forge/exporters/dimensional/grains.py:667` and `:671` (the `history_point` and `history_interval` arms of `build_grain_count_sql`, so no test counts an unrenderable FK on a history grain) and `src/fabulexa_forge/exporters/source/renders.py:655` (`build_junction_unrenderable_sites` returning `()` under `where_matches_no_row`). The other uncovered lines in the changed files are pre-existing (checked with `git blame` against the sprint's commits).

### Gate 7: Spec <-> codebase

- **obs-6 (observation)**: `StreamIdentity.keys` is `Mapping[tuple[str, str], Mapping[str, str | None]]` in `streaming/engine.py:839`; the spec's Phase 3 contract says `Mapping[str, str]`. This is the orchestrator's NULL-least-key decision (a present record with a NULL least key streams null) and is the better contract. The spec should be updated to match.
- **obs-7 (observation)**: `docs/sprints/defects-visible-3/evidence.md` cites two test lines that are not the test's `def`. Row at evidence.md:133 cites `tests/playback/test_shaped_unresolved.py:116`, which is the `marked` fixture's decorator; the test `test_source_shape_renders_orphan_keys` is at `tests/playback/test_shaped_unresolved.py:133`. Row at evidence.md:134 cites `:141`, which is a line inside the previous test's assertion; `test_source_shape_delivers_unrenderable_notice` is at `:158`. Effect: the cited tests exist and decide the claims; only the pointer is wrong. Every other file:line I checked (about 120 citations) is a `def`, and where the row names the test, the name matches.
- **obs-8 (observation)**: `evidence.md` § Sprint end (lines 178-181) is still an empty heading. Success criteria 6 and 7 (published-world compare over 22 runs, peak under 4 GiB, THP recorded; evidence maps every claim part) are not yet closed in the file. The compare is running (it holds the gate), so this is expected state, not a defect; it must be filled before accept.

## Recommendation

**APPROVED-WITH-NOTES.** No blockers. Eight observations, none requiring a fix loop.

## Notes

### Gate results that ran commands

- **Coverage (gate script, shuffled, seed 1009126266)**: `7078 passed, 1 warning in 2159s`. Changed src files: `_sql.py` 95%; `corrupters/_shapes.py` 100; `corrupters/operations/dangle_reference.py` 100; `delete_rows.py` 100; `derivations/reference_resolution.py` 99; `state_at.py` 100; `truncated_tape.py` 99; `exporters/base/engine.py` 98; `base/plan.py` 99; `base/renders.py` 100; `dimensional/columns.py` 96; `dimensional/engine.py` 99; `dimensional/fk.py` 98; `dimensional/grains.py` 98; `edge_render.py` (new) 100; `election.py` 100; `source/elected_keys.py` 100; `source/engine.py` 100; `source/events.py` 100; `source/plan.py` 99; `source/renders.py` 99; `streaming/engine.py` 100; `streaming/types.py` 100; `notices.py` 100; `playback/stream.py` 100; `reader/records_columns.py` 100; `reader/relations.py` 98; `reader/sidecar.py` 98. The one new file (`edge_render.py`) is 100%.
- **Pre-commit**: `pre-commit run --all-files`, exit 0.
- **Demos**: each `docs/sprints/defects-visible-3/demos/phase_*.py` run twice under `timeout 300 uv run python`; all exit 0 with a SUCCESS line; the two outputs are identical after normalising temp paths.
- **Clean identity**: `git diff c5c631a..HEAD -- tests/integration` is empty.
- **Phase-commit state**: `git diff --stat 643134d..HEAD` shows only `docs/sprints/defects-visible-3/review.md` (this file) beyond P5.

### Limits of this review (stated, not hidden)

- I did not re-run any evidence.md mutant. Mutant claims are recorded as the implementer wrote them; I checked the tests exist, sit at the cited lines, and read two test files in full.
- Of the 9399 added lines I opened a subset of the source (see FILES READ). The rest of the src diff I scanned mechanically (TODO / print / `.get` / `or` defaults / type-ignore / commented-out code greps over the diff; added-symbol listing with `find_references` on the public ones) rather than reading.

### FILES READ (opened, by path)

Opened with the Read tool:
- `/home/leo/projects/worktrees/defects-visible-3/.claude/skills/review-sprint/SKILL.md`
- `/home/leo/projects/worktrees/defects-visible-3/docs/sprints/defects-visible-3/spec.md` (lines 1-95 and 262-630)
- `/home/leo/projects/worktrees/defects-visible-3/docs/sprints/defects-visible-3/evidence.md` (all 182 lines)
- `/home/leo/projects/worktrees/defects-visible-3/src/fabulexa_forge/exporters/edge_render.py` (all)
- `/home/leo/projects/worktrees/defects-visible-3/src/fabulexa_forge/exporters/dimensional/fk.py` (lines 1-660)
- `/home/leo/projects/worktrees/defects-visible-3/src/fabulexa_forge/exporters/dimensional/grains.py` (lines 625-695)
- `/home/leo/projects/worktrees/defects-visible-3/src/fabulexa_forge/exporters/streaming/engine.py` (lines 780-1110)
- `/home/leo/projects/worktrees/defects-visible-3/src/fabulexa_forge/exporters/election.py` (lines 415-545)
- `/home/leo/projects/worktrees/defects-visible-3/src/fabulexa_forge/exporters/source/renders.py` (lines 625-665)
- `/home/leo/projects/worktrees/defects-visible-3/tests/playback/test_shaped_unresolved.py` (all)
- `/home/leo/projects/worktrees/defects-visible-3/tests/exporters/test_elected_key_guard.py` (lines 215-359)

Read as a `git diff c5c631a..HEAD` hunk (full diff of the file):
- `src/fabulexa_forge/_sql.py`, `reader/relations.py`, `reader/records_columns.py`, `corrupters/_shapes.py`, `corrupters/operations/delete_rows.py`, `derivations/truncated_tape.py` (to line 330 of the diff), `playback/stream.py`, `exporters/source/elected_keys.py`, `notices.py`, `exporters/base/engine.py`.

Inspected by script, not opened: the new test files' function names and line numbers (`tests/exporters/base/test_unresolved_references.py`, `tests/exporters/dimensional/test_unresolved_references.py`, `tests/exporters/source/test_unresolved_references.py`, `tests/exporters/streaming/test_unresolved_references.py`, `tests/exporters/test_edge_render.py`, `tests/exporters/test_elected_key_guard.py`, `tests/playback/test_shaped_unresolved.py`) by AST; and every `tests/...:N` citation in evidence.md, checked against the test file for a `def` / `class` line and, where the row names the test, a matching name.

Not read: `src/fabulexa_forge/exporters/source/{engine,events,plan}.py`, `base/{plan,renders}.py`, `dimensional/{engine,columns}.py`, `derivations/{reference_resolution,state_at}.py` beyond the greps above; `corrupters/operations/dangle_reference.py` beyond its diff hunk in the greps; the demos' bodies; all other new and changed test files beyond the function-list above.

### Claim -> deciding test (file:line as found in the test file)

Success criterion 1 (every mode renders the recorded key for a deleted or dangled target, Claims 4, 5, 6, 9, 10, 21 S3, 25):
- base: `tests/exporters/base/test_unresolved_references.py:92`, `:106`, `:127`, `:143` (UUID), `:186` (created after `slice_at`)
- source: `tests/exporters/source/test_unresolved_references.py:236`, `:248`, `:273`, `:301`, `:326`, `:485` (Claim 9), `:498`, `:533`, `:552`
- streaming: `tests/exporters/streaming/test_unresolved_references.py:144`, `:159`, `:172`, `:233`
- dimensional: `tests/exporters/dimensional/test_unresolved_references.py:113`, `:139`, `:185`, `:219` (Claim 10), `:256` (Claim 21 S3)
- Claim 25 (drip): `tests/incremental/test_corrupted_drip.py:392`, `:415`, `:440`
- edge render steps: `tests/exporters/test_edge_render.py:208` (step 1), `:236` and `:261` (step 2), `:285` (step 3), `:309` (step 4), `:323` and `:340` (step 5)
- presenter: `tests/derivations/test_truncated_records.py:440`, `:472`, `:548`
- tier 2: `tests/playback/test_shaped_unresolved.py:133`, `:218`

Success criterion 2 (NULL with `reference-unrenderable` only in the four cases, once per table and column, Claims 2 S3, 8):
- base: `tests/exporters/base/test_unresolved_references.py:208`, `:232`
- source: `tests/exporters/source/test_unresolved_references.py:357`, `:378`, `:405`, `:423`, `:456` (the log's `changes` draws none)
- dimensional: `tests/exporters/dimensional/test_unresolved_references.py:312`, `:344`
- report text and count: `tests/exporters/test_edge_render.py:323`, `:503`
- tier 2: `tests/playback/test_shaped_unresolved.py:158`, `:241` (evidence.md cites `:141` for the first)
- no stray notice: the Claim 4-6 tests above each assert `unrenderable == []`

Success criterion 3 (marked bundle with a broken presentation key exports with one `elected-key-duplicate` notice; unmarked still refuses, Claim 11):
- `tests/exporters/test_elected_key_guard.py:250` (marked, base / dimensional / streaming), `:262` (unmarked refuses), `:323` (notice before the first event), `:347` (memo on the head)
- `tests/exporters/streaming/test_mixer_feed.py:478` and `tests/exporters/streaming/test_bounded_engine.py:401` (flipped tests; `def` lines confirmed)

Success criterion 4 (one row per `record_id` at a translated site, cut decision 3):
- `tests/exporters/test_edge_render.py:423`, `:468`
- base `tests/exporters/base/test_unresolved_references.py:284`; dimensional `tests/exporters/test_elected_key_guard.py:314`; streaming `tests/exporters/streaming/test_unresolved_references.py:212`

Success criterion 5 (chained corrupt run never mints an earlier orphan's id or key; five code-quality items):
- `tests/corrupters/test_chained_orphans.py:108` (O7.1)
- `tests/test_sql.py:1003` (O2.2); `tests/reader/test_records_columns.py:313`, `:320`, `:331`, `:338` (O2.3), `:364` (O2.1)
- `tests/corrupters/test_orphan_keys.py:406`, `:419` (O5.1); `tests/reader/test_relations.py:625`, `:669`; `tests/reader/test_fixtures.py:266`
- O4.2: shared helper `tests/_support/corrupt_runs.py`, imported by the corrupter test files

Success criterion 6 (clean identity): `tests/integration/test_clean_identity.py` unedited (empty diff). The published-world compare is not in the file yet (obs-8).

Success criterion 7 (evidence.md maps claim parts to tests and killed mutants): present for Phases 1-5; two wrong test lines (obs-7); § Sprint end empty (obs-8).

Phase 5 resolution columns: `tests/derivations/test_reference_resolution.py:652`, `:664`, `:687`, `:724`, `:739`; state-at cells: `tests/derivations/test_state_at_end.py:626`, `:643`, `:661`, `:675`, `:706`.
