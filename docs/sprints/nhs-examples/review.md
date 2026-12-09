# Sprint Review: nhs-examples

**Date:** 2026-12-08
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

Diff base 87a6f59 (plan commit); code commits 9fcd41d, 83bacda, 4d247d0; sprint notes read for all three.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | clean | 0 | No src/ in the diff: the four greps and both diff greps are empty. Demos define no uncalled helper. |
| 2. Consistency / DRY | clean (cycle 2; was observations) | 0 | Demos import shared helpers (phase 2 from 1; phase 3 from 1 and 2). Stale cross-reference in a recipe comment. |
| 3. Test names | clean (cycle 2; was observations) | 0 | New init test pins what its name says; the pinned-joins docstring is stale. |
| 4. Test value | clean | 0 | Exact-membership assertions; no weak shapes; no type-ignore in the diff. |
| 5. Coverage | clean | 0 | Scoped to the changed tests' target: init.py 96% under test_init.py; the line-280 branch is covered. No full sweep (no src change). |
| 6. Type-ignore density | clean | 0 | 0 added. |
| 7. Spec <-> codebase | observations (cycle 2; was blockers) | 2 | One false header claim in corrupt.yaml; one Success Criterion half unrecorded; stale doc number. |
| 8. Workspace | clean | 0 | `git status --porcelain` empty before this file; demos' `__pycache__` is gitignored. |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` once: every hook Passed, exit 0. |
| 10. Demos | clean | 0 | Each demo run twice (exit 0 each time); output byte-identical between runs (cmp). |

## Findings

### Gate 2: Consistency / DRY

- **O1**: `/home/leo/projects/worktrees/nhs-examples/examples/recipes/fact-identity-via-thin-dim/config.yaml:21` says nhs `dimensional.yaml`'s `keys:` block "elects actor -> presentation_id". The sprint's rewrite elects `patient`, `consultant`, ... (dimensional.yaml:154-164) and has no `actor`. The recipe was not in the sprint's file list; the sprint made its pointer stale. observation.

### Gate 3: Test names

- **O2**: `/home/leo/projects/worktrees/nhs-examples/tests/recipes/test_demo_presets.py:88-98` (`test_demo_join_structure_pinned`) docstring still says only the marketplace preset carries joins ("the marketplace preset must carry exactly the four ..."); nhs now pins two (lines 34-37). The assertion is correct; the prose is not. observation.

### Gate 7: Spec <-> codebase

- **B1**: `/home/leo/projects/worktrees/nhs-examples/docs/examples/nhs/corrupt.yaml:41-44` says "`fact_booking` (one row per booking status change) holds 26 (booking_id, status) pairs twice". dimensional.yaml:104 and :586-608 declare `fact_booking` as one row per booking (records grain over `engine__booking`, status at the horizon, 9,554 rows). A shipped pack header that misstates the table it tells a teacher to look at; the spec rule "check a premise against the file before writing a claim on it" (Gates, line 445) applies. The same paragraph's other claims (dim_patient empty ethnic_category; fact_inpatient_spell_state 123 rows short; 31,179 history rows) match the emit. blocker.
- **B2**: Success Criterion 4, export half ("every table and `table.column` the overlay names exists in the real export; one scripted check on the phase 1 export"). No commit message, sprint note or status file records that scripted check; 9fcd41d records only the export (68.7 s, 0.37 GiB) and `run_gates` 5/5. The config half is proven by the phase 1 demo (phase_1_nhs_warehouse.py:158-177, run: 39 tables, 34 table.column tokens, all declared). The export half is a GAP and cannot be re-run here (needs the exclusive gate). blocker (unrecorded deliverable; clears with a recorded run or a note).
- **O3**: `/home/leo/projects/worktrees/nhs-examples/docs/CAPABILITIES.md:747` still reports "on nhs 8.2 s at 1.80 GiB" as the corrupt measurement. The sprint relabelled that row in docs/architecture/corrupters.md:741 as "an earlier operation set" and added the shipped config's run (7.49 s, 1.65 GiB, 1,373 defects). The sibling capability doc was not updated. observation.
- **O4**: `/home/leo/projects/worktrees/nhs-examples/.claude/skills/export-config/SKILL.md:576-578` embeds emit-specific figures ("on the nhs emit ... 104 of 2,296 survey answers") and :803 ("on the nhs emit, years after") in a world-agnostic skill. The figures are correct (checked: 2,296 survey outcomes; 897 confirmed bookings open to 2028). Skills elsewhere keep to the bed world; this couples the skill to one emit. observation.
- **O5**: Spec Success Criterion 8 (sprint-end `gate make check` passes). Not run here by instruction. Verified part: `tests/port_ledger.yaml` untouched (git diff empty, 5 entries); targeted run of test_init.py and test_demo_presets.py gives 56 passed, 1 skipped, 3 xfailed (the three ledgered presets). The make-check pass itself is a GAP for this review. observation.

## Notes by gate

**Gate 1.** `git grep` for `# Future:`, `# TODO:` and `pass$` over `src/` returns nothing relevant to the diff; the diff touches no `src/` file. Demo helpers (`check_*`, `yaml_keys`, `target_tables`) are each called.

**Gate 2.** Three demos share helpers rather than duplicating: phase 2 imports `NHS`, `check_vocabulary` from phase 1; phase 3 imports those and `check_no_sub_types` from phase 2. `declared_columns`, `_header_verdicts` and `_kinds_read` are single-use demo-local helpers (demo scripts; not flagged). Tier 2 read: docs/examples/security-logs (expected-empty, corrupt headers), saas-billing, parent-child listings; nhs shapes agree (header with census, `{}` blocks for empty modes, base keeps engine kind names). Config boundary: no Python in the diff constructs author config; the demos' literals (KNOWN_NAMES, SIDECAR_TABLES, PINNED_JOINS) are demo constants.

**Gates 3-4.** `test_tracked_reference_to_a_fact_stays_a_correlation_candidate` (test_init.py:779) asserts the exact candidate dict is in the stub's candidates and that `follows_id` is not an active column: it tests its name. The exact-list test gains the `follows_id` entry in sidecar order. `test_demo_joins_resolve_against_topic_set` lost its skip (no bundle read remains) and `_EXPECTED_JOINS["nhs"]` pins both joins by equality. No `len(x) > 0` or `is not None` assertions added; no multiplication.

**Gate 5.** Scoped: only test_init.py targets src. `pytest tests/exporters/dimensional/test_init.py --cov=fabulexa_forge.exporters.dimensional.init`: 43 passed, 96%; uncovered lines 99-102, 138-139, 449, 609, 740, none in the branch the new test targets (init.py:280). The mutant proof is recorded in 9fcd41d's message (mutant on a copy fails; original cmp-identical); I did not repeat it.

**Gate 7 (spec -> impl).** Phase deliverables present: all eight nhs files, two tests, three demos, skills, dev/demo/README.md nhs row, corrupters.md row. Notes' decisions match the code (patients drop the pre-rolled flags in source and dimensional; base elects source's keys; engine kinds keep contract names in base; clinic books' next_opening not streamed, header gives the 9,554-of-9,554 reason; `patient_id` on the appointment topic; ADT outage on `state__inpatient_spell` only). Spec 7c: no new helper contracts. The spec says "31 decision types" (lines 142-143) while the emit has 30 (queried: 118,764 rows, 30 types) and every header says 30; the spec text is the stale one (spec edit, not a code issue).

Requested specific checks:
- Kind vocabulary / `engine__` as a table or topic name: none in dimensional, source, stream, demo, corrupt, expected-empty (engine kinds appear only as `kind:` values and in base/expected-empty keys, which the exception covers). Phase 1-3 demos assert it and pass.
- `sub_types` / `exclude: {kinds}`: none in any nhs yaml (the two mentions are base.yaml:58 and expected-empty.yaml:28 comments about the absence).
- Sprint-internal references ("decision N", sprint names) in shipped pack files and skills: grep for decision N, sprint, phase N, ruling, triage, nhs-examples finds only domain words ("triage", `admission_triage`). Clean. The demos mention "decision 5/11" and a sha; they are sprint artifacts under docs/sprints.
- Header count consistency: patients 15,313, bookings 9,554, decisions 118,764, 30 decision types, 80 deactivated, 23,974 bindings, 12,865 holds, 25,661 caseload, 241,224 versions (189,420 + 25,661 + 5,364 + 2,342 + 1,863 + 16,574), 307,855 journey rows (sum of the nine), 29 kept + 2 renamed = 31, 897 confirmed to 2028-10-17, stream 189,420 = 15,313 c + 174,027 u + 80 d: all consistent across dimensional, source, base, stream, corrupt and the overlay (54,741 - 15,313 = 39,428 transitions). Spot-checked on `run.duckdb` read-only: patients 15,313; bookings 9,554 (attended 7,679, no_show 978, confirmed 897); decisions 118,764 / 30 types; history 743,708 rows; patient state__inpatient_spell 31,179; emergencies 6,551; 80 inactive; bindings 23,974 over 21,021 events; holders 12,865; survey outcomes 2,296; confirmed max opening_at 182,822,400,000,000,000 ns (past slice_at).
- `tests/port_ledger.yaml`: unchanged since 87a6f59; 5 entries.

**Gate 9.** `pre-commit run --all-files`: trailing whitespace, end of files, yaml, toml, ruff, ruff format, mypy strict src, understand bundles: all Passed; exit 0.

**Gate 10.** `timeout 300 uv run python docs/sprints/nhs-examples/demos/phase_{1,2,3}_*.py` twice: six runs exit 0, each pair byte-identical (cmp). Each ends in SUCCESS.

## Success Criteria

1. Exports, gates, peaks: commit 9fcd41d (dimensional 68.7 s, 0.37 GiB, run_gates 5/5), 83bacda (source 1.26 GiB, base 0.65 GiB, both 5/5), THP madvise recorded. Recorded runs; not re-run here.
2. Stream and corrupt: 4d247d0 (stream 1.01 GiB; corrupt exit 0, 1.65 GiB; dimensional export of its output exit 0, 0.38 GiB); defects intent in corrupt.yaml:21-39 and total 1,373 (918 + 306 + 26 + 123) at docs/architecture/corrupters.md:741. Recorded runs; `defects.json` itself not re-read (no run).
3. Header lists 31 names: dimensional.yaml:77-111; phase 1 demo check_names (phase_1_nhs_warehouse.py:132-155) fails on a missing verdict; run passes.
4. Overlay names: config half phase_1_nhs_warehouse.py:158-177 (passes); export half GAP (B2).
5. init test: test_init.py:779 (passes now); mutant proof recorded in 9fcd41d, not repeated.
6. Join test without a bundle and pinned joins: test_demo_presets.py:68-84 and :34-37; run passes for nhs; retail/ride-sharing/marketplace xfail.
7. No kind-vocabulary names, no sub_types / exclude kinds: phase_1 check_vocabulary (:180-193), phase_2 check_no_sub_types (:70-74), phase_3 (a); greps above.
8. Sprint-end `gate make check`: GAP (not run here); ledger unchanged and three presets xfailed verified (O5).

## Cycle 2 (HEAD 9e10cbc, "review cleanup")

Read `git show 9e10cbc` in full: five files besides review.md (CAPABILITIES.md, corrupt.yaml, the recipe comment, test_demo_presets.py docstring, and this report as first committed). Every code-side change is a comment or docstring; no parsed config changed. Original findings above are kept as written.

| Finding | Status | Evidence |
|---|---|---|
| B1 | resolved | corrupt.yaml:41-44 now reads "`fact_booking` (one row per booking, its status at the horizon) holds 26 booking_ids twice", matching dimensional.yaml:586-608. |
| B2 | resolved | Overlay check re-run read-only under `timeout 300`: `overlay_check.py README-overlay.md p1ev/nhs.duckdb` gives 39 tables, 34 table.column, PASS, exit 0; against `ovl/mutant.duckdb` it prints MISSING lines (e.g. fact_ward_stay.assigned_at), FAIL, exit 1. README-overlay.md is byte-identical to its 9fcd41d version (cmp). Recorded in the cleanup commit message. Caveat: the export's age (00:40, before 9fcd41d) rests on the message and the run_gates PASS recorded then; this checkout's file mtimes cannot show it. |
| O1 | resolved | The recipe comment now says presentation_id for the seven minting types, record_index for the clinic books; matches dimensional.yaml:154-164. |
| O2 | resolved | The docstring names nhs's two pairs and the marketplace's four; the test run gives 13 passed, 1 skipped, 3 xfailed. |
| O3 | resolved | CAPABILITIES.md:747 now gives the shipped corrupt.yaml (1,373 defects, 7.49 s, 1.65 GiB), as corrupters.md:741. |
| O4 | open, left for control | Unchanged; not a blocker. |
| O5 | pending | Sprint-end `gate make check` runs after this verdict; not a blocker. Ledger still 5 entries (no change in 9e10cbc). |

Re-scan of the cleanup diff for new issues: none. The new comments make no count claim beyond the existing ones (26 duplicates, 1,373 defects, already verified). `git status` is clean apart from this file. Pre-commit and the demos were not re-run: the cleanup touches no code path they read except comments and a docstring (the preset test file was re-run).

## Recommendation

**APPROVED-WITH-NOTES** (cycle 2: 0 blockers; open observations: O4, and O5 pending the sprint-end make check). Cycle 1 was REVISIONS NEEDED (B1, B2).
