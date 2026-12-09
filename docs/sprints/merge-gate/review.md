# Sprint Review: merge-gate

**Date:** 2026-12-09
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)
**Diff:** `git merge-base HEAD base-format-15` (8524b38)..HEAD, commits 7aefec6, 6439d05, 36473eb, 6c97e59, 4acd475, e1ffa2a, 1315c36. The spec's "No src/ change except a findings-rule fix" and its "What Doesn't Change" list were judged against the control rulings in the commit messages (security-logs leak fixes, `## scenario` slot, events-source `description:`, label_free prose checks, `--step-timeout`, init newline), as instructed.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 2 | No scaffolding, TODO, `pass`, or inert alias. Every sprint-added public `src/` symbol has a production caller (`resolve_scenario_description`: manifest.py:261, readme.py:203). Single-use constants and one-call helpers in the tools. |
| 2. Consistency / DRY | observations | 2 | `_quote` is now copied three times across `tools/qa`; one-call helpers (CLAUDE.md "premature helpers"). Config boundary: no violation found. |
| 3. Test names | observations | 2 | All names match their bodies except one premise-only name and one truthiness assertion. |
| 4. Test value | observations | 2 | Parametrization used where bodies repeat; untested error branches in the generator and profiler. |
| 5. Coverage | observations | 3 | New files: every_operation.py 96 %, profile.py 97 %, merge_gate.py 57 % in-process / 97 % with subprocess coverage. Changed src modules 98-100 %. Fail-closed branches of the runner are untested. |
| 6. Type-ignore density | clean | 0 | 0 `type: ignore` added in tests, tools or src. Checked by grepping the diff. |
| 7. Spec <-> codebase | observations | 3 | Contracts match. Spec text is stale against the ruled scope (What Doesn't Change; `write_report` signature; profiler `op` strictness). |
| 8. Workspace | clean | 0 | `git status --porcelain` empty before and after my runs. Only the gitignored `.coverage` exists. |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files`, run once: every hook Passed, exit 0. |
| 10. Demos | observations | 1 | All four demos exit 0 on both runs. Phase 2's printed table carries wall-clock and peak figures that differ by run. |

**Blockers: 0.**

## Scope of the reviewer's runs

- Gate 5, tools: `timeout 900 uv run pytest tests/qa --cov=tools --cov-report=term-missing` (106 passed, shuffled, 113 s).
- Gate 5, src: `uv run pytest tests/exporters/companion tests/config/test_source_decls.py tests/incremental/test_fingerprint.py tests/exporters/test_query_spec.py tests/exporters/source/test_provenance.py tests/exporters/dimensional/test_init.py --cov=src/fabulexa_forge/exporters/companion --cov=src/fabulexa_forge/exporters/source --cov=src/fabulexa_forge/incremental --cov-report=term-missing` (288 passed, shuffled, 20 s).
- Gate 5, subprocess coverage: `tests/qa/test_merge_gate.py` alone, with a `sitecustomize` calling `coverage.process_startup()` (scratch dir, data file in the scratchpad) so the runner's subprocess runs are counted (29 passed, shuffled, 124 s).
- Not run: the full suite, `make check`, `tools/merge_gate.py` on any real emit or `docs/examples`.
- No file written except this one. The scratchpad holds the coverage and demo outputs.

## Files read

**In full:** `tools/merge_gate.py`, `tools/every_operation.py`, `tools/qa/profile.py`, `tools/qa/label_free.py`, `tests/qa/test_merge_gate.py` (778 lines), `tests/qa/test_every_operation.py`, `tests/qa/test_profile.py`, `tests/qa/_matrix_worlds.py`, `.claude/skills/review-sprint/SKILL.md`, `docs/sprints/merge-gate/spec.md` (lines 1-757).

**Diff hunks, every changed function read:** `src/fabulexa_forge/config/models.py`, `datasets/manifest.yaml`, `exporters/companion/{artifacts,dictionary,manifest,overlay,readme}.py`, `exporters/dimensional/init.py`, `exporters/query_spec.py`, `exporters/source/plan.py` (plus the surrounding `_build_event_log_plan`, lines 3085-3150), `incremental/fingerprint.py`; `tools/qa/determinism.sh`, `tools/qa/run_gates.sh`; `tests/qa/test_label_free.py` (large file), `test_run_gates.py`, `_gate_runs.py`; `tests/exporters/companion/{_fixtures,test_artifacts,test_date_dimension,test_manifest,test_overlay,test_readme}.py`, `tests/exporters/dimensional/test_init.py`, `tests/exporters/source/test_provenance.py`, `tests/exporters/test_query_spec.py`, `tests/incremental/test_fingerprint.py`, `tests/config/test_source_decls.py`, `tests/conftest.py`; `docs/examples/security-logs/{source.yaml,README-hunt.md,labels.yaml}` and `docs/examples/saas-billing/expected-empty.yaml` (diff only).

**Tier 2:** `tools/qa/scd2_windows.py` (via `find_definition` of `_quote`; `zero_rows.py` and `trace_domain.py` checked for the same symbol, none), `tools/` and `tools/qa/` listings, the sprint's own sibling tests. The commit messages of all seven commits were read for the rulings.

**Not read:** architecture docs; the `docs/qa/merge-gate/` profiles, `domain-reading.md` and `docs/sprints/section1-reconciliation.md` content (evidence reports, not code; demos 3 and 4 assert them); `tools/hooks/*`.

## Findings

### Gate 1: Dead code (observations)

- **1.1** `tools/every_operation.py:110` `_VALUE_CELL_OPERATIONS` is referenced once, to build `_LANDING_OPERATIONS` at :118 (`find_references`: :110, :118). `tools/merge_gate.py:93` `ANCHORLESS_TIMEZONE` is referenced once, at :100. Both are named constants with a doc comment, so this is a style smell, not dead code. observation.
- **1.2** `tools/every_operation.py:198` `_COLUMN_OPERATIONS` sits between function definitions, away from the other module constants (:54-122), and has no doc comment. observation.
- Scaffolding greps (`# Future:`, `# TODO:`, `pass$`) over `src`/`tools`: none added. Inert-rename scan over the src diff: one hit, `scenario = body` (`overlay.py`), is a real assignment into a per-kind slot, not an alias. Exported-but-uncalled: the only `src/` symbol added is `resolve_scenario_description` (`dictionary.py:504`), called from manifest.py:261 and readme.py:203. The tools' public names were spot-checked with `find_references` (`coverage_line`: 3 refs; `_TIMED_OUT_EXIT`: used). `tools/` has no importers beyond the tests, as designed.

### Gate 2: Consistency / DRY (observations)

- **2.1** `tools/qa/profile.py:75` `_quote` is byte-identical to `tools/qa/label_free.py:144` and `tools/qa/scd2_windows.py:192`; the three data-only tools each carry a copy. `_table_columns` (`profile.py:80`) and `text_columns` (`label_free.py:131`) run the same `duckdb_columns()` filter (`schema_name = 'main' AND NOT internal`). The "never import `fabulexa_forge`" constraint explains the copies but not the third one. observation.
- **2.2** One-call helpers (CLAUDE.md "premature helpers"): `merge_gate.py:485` `declares_prose_tokens` (call :635), `:506` `count_notices` (:753), `:515` `declared_defects` (:681), `:921` `_matrix_order` (:943); `every_operation.py:251` `operation_entry` (:293), `:238` `landing_units` (:305), `:166` `_table_target` (:235). `every_op_coverage` (:521) and a few of these are tested directly, which is the usual reason to keep one. observation.
- Config boundary (primary focus): no violation. `description: str | None = None` (`models.py`) and `ReadmeOverlay.scenario: str | None = None` are optional author fields where absence means "unchanged", and the code takes the real emit-text path rather than substituting a value; a present-but-blank `description` is rejected at load (`_require_nonblank_str`). `entry.author_description or doc.table_description(...)` (`dictionary.py`) cannot misfire on `""` because blank is refused at load. The tools' literals (`SEED`, doses, `ANCHOR_ARGS`, `_MUTATION_BY_TYPE`) are matrix-definitional constants, not author-configurable export values. `unlabeled_rows` reads `doc.get("unlabeled", [])` (:482) from a QA labels file where absence means "nothing declared unlabeled"; not an export-config value. No hard-coded domain branches in any tool.
- Reader-first: `every_operation.py` reads sidecar and data through `open_emit` and `emit.query`; `merge_gate.py` through `open_emit`. `landing_units` hard-codes the contract's membership columns `left_sim_time` / `joined_sim_time` in `_GAP_UNIT_PREDICATE` (`every_operation.py:114`); those names are fixed by `contract/base-format.md:238-239` and by forge's own `corrupters/validate.py:50`, so this is sourced from the contract, not invented. observation only: it repeats a contract fact outside the reader.

### Gate 3: Test names (observations)

- **3.1** `tests/exporters/dimensional/test_init.py:1127`, `test_init_proposal_ending_in_an_engine_kind_stub_ends_with_one_newline`: the name and docstring claim the proposal's last section is an engine-kind stub (the local emit's `engine__slot`); the body asserts only `endswith("\n")` and `not endswith("\n\n")`. A regression to a different final section would still pass, and a fixture without a stub would too. observation.
- **3.2** `tests/qa/test_every_operation.py:121` `assert distort.reason`: the test is named for "reports ... ineligible with a reason" and the spec asks for the validator's reason, but only truthiness is pinned. observation.
- All other names checked against their bodies: determinism test runs twice (`test_two_calls_write_identical_yaml`); `test_measure_kills_the_whole_step_at_the_bound` asserts exit None, bounded seconds and no surviving PID; `test_expired_step_is_a_failed_row`, `test_preamble_states_the_run_step_bound`, `test_only_rerun_merges_into_the_existing_report` and the `test_shipped_*` label tests each assert what they claim.

### Gate 4: Test value (observations)

- **4.1** Repeated bodies: `test_label_free.py` `test_readme_and_manifest_prose_hits`, `test_clean_prose_passes`, `test_unparseable_manifest_is_ungated` and `test_prose_check_without_prose_tokens_is_ungated` each carry the same 12-line `run_gate(_GATE, "--labels", ..., "--dataset", ..., "--readme"/"--manifest", ...)` block with different inputs, while `_readme_gate` (README-only) already exists for the README case. Four tests, not three identical, so below the skill's flag threshold. `tests/qa/test_merge_gate.py:608` `_corrupted_source_result` is a one-line wrapper over `_row_result`. observation.
- **4.2** Untested branches that the spec's own test list or contract names: `profile.py:148` (a line that is not a JSON object carrying a string `op` raises ValueError, exit 3; `test_profile.py` tests only no-topics and not-a-database exit 3), `every_operation.py:140` (the `{"rate": 0.01}` dose for history/membership tables over 10,000 rows; `test_no_count_exceeds_five_percent_of_census_rows` says "no table here takes a rate"), `every_operation.py:373` (`ineligible -- <reason>` header text; the item-emit test checks `propose_every_operation`, never `render_config`), `every_operation.py:408-410` (`main` exit 1 on `ReaderError`/`CorruptValidationError`). The rate branch and the header text were exercised only by the real run. observation.
- Mutant evidence: the commit messages record killed mutants for the runner verdict, profiler all-NULL signature, the 5 % dose, the landing preference, the label vocabulary, the scenario slot, the prose check and the gloss override. This repo has no committed mutant registry, so I did not re-run them. No weak-shape assertions (`len(x) > 0`, `is not None`, chained `==`) were added in the diffed test files; `assert doses` / `assert text.strip()` guard a non-empty setup and are followed by exact checks.

### Gate 5: Coverage (observations)

Scoped runs are listed above. New files (SKILL threshold 85 %):

| File | In-process (tests/qa) | With subprocess coverage |
|---|---|---|
| `tools/every_operation.py` | 96 % (miss 140, 373, 408-410, 420) | - |
| `tools/qa/profile.py` | 97 % (miss 148, 233, 258, 288) | - |
| `tools/merge_gate.py` | 57 % (the runner and `--measure` run as subprocesses, which plain `--cov` does not see) | 97 % (miss 370-371, 448, 464, 472, 497, 502, 598, 755, 795, 799, 1001, 1023, 1027) |

Changed `src/` modules under the src run: `companion/{artifacts,dictionary,overlay}.py` 100 %, `manifest.py` 98 % (line 179, untouched code), `readme.py` 99 % (line 109, untouched code), `incremental/fingerprint.py` 86 % (63-67, untouched code). The `plan.py` lines this sprint changed (3147-3155) are covered. `config/models.py` and `dimensional/init.py` were not in the `--cov` targets; their changed lines are exercised by `test_source_decls.py` and `test_init.py`.

- **5.1** Error-condition lines of `merge_gate.py` with no test, each a fail-closed branch of the runner whose job is to refuse a false clean: `:448` (wrap never ran the self-invocation -> `unmeasured`, NaN peak), `:464` (fewer than five gate cells -> `UNREPORTED`), `:598` (`run_gates.sh` killed at the bound -> every cell `timeout`), `:795` (that cause line), `:799` (label check timed out), `:1023` (`--work` exists -> usage error), `:1027` (`--only` names no world -> usage error). Only the run-step timeout is tested (`test_expired_step_is_a_failed_row`). observation.
- **5.2** `merge_gate.py:497-502` `companion_args`: for a world that declares `prose_tokens:`, an export row whose README or manifest is missing returns `[]`, so `label_free.py` runs on the data cells alone and the row can read `label=PASS` without the prose having been checked. The docstring states this (":495 ... none ... when either file is missing"), and line 502 is untested. Today the writer always emits both files and `test_label_check_reads_the_companions_when_prose_tokens_are_declared` proves the source row reads them, so no current result is wrong; the branch is a silent downgrade in a leak-detecting gate. observation.
- **5.3** `every_operation.py:420` and `profile.py:288` are `__main__` guards; `merge_gate.py:1049` likewise. Not findings.

### Gate 6: Type-ignore density (clean)

`git diff 8524b38..HEAD -- tests tools src | grep "^+" | grep -c "type: *ignore"` = 0. Also no `noqa` or `pragma: no cover` added.

### Gate 7: Spec <-> codebase (observations)

Contracts, 7b (spec -> impl): `profile.py`, `every_operation.py` and `merge_gate.py` match the spec's signatures, dataclass fields and docstrings; `OPERATIONS`, `SEED`, `PEAK_BOUND_GIB`, `STEP_TIMEOUT_S`, `ANCHORLESS_BASE_DATE`, `MatrixRow`, `RowResult` (including `gates_peak_gib`, `seconds`, `gates_seconds`, `step_timeout_s`), `Coverage`, `worlds`, `plan_rows`, `measure`, `run_row`, `clean`, `main` agree. The added scope matches its commit messages: the `## scenario` slot (replace, empty withholds, absent unchanged; `scenario_description_origin` present only when used), the optional events-source `description` (blank rejected, fingerprint-exempt, README gloss only), the prose check, `--step-timeout`, and the init single trailing newline. Decisions recorded in the notes (landing preference, anchor flags, manifest format version unchanged for an optional key) match the code.

- **7.1** `docs/sprints/merge-gate/spec.md:728-738` "What Doesn't Change" is stale against the ruled scope: it says `tools/qa/run_gates.sh` and `determinism.sh` and `label_free.py` are unchanged (all three changed in 36473eb and e1ffa2a), "No `src/` file changes" (ten `src/` files changed), and "The dataset packs, the manifest and the datasets workflow are unchanged" (`datasets/manifest.yaml` restamped twice). The user's note supersedes the spec for the files named; the spec text itself was not updated. observation (spec hygiene).
- **7.2** `spec.md:310` `write_report(results, report, kept)` omits the `step_timeout_s` parameter the implementation takes (`merge_gate.py:926-931`) to state the writer's bound in the preamble. Implementation is better than the spec; update the spec. observation.
- **7.3** `spec.md:147` says `profile_stream` raises ValueError when "a line is not a JSON object"; `profile.py:147` also rejects an object without a string `op` (the stricter check suits the streaming contract's op codes but is a divergence, and untested; see 4.2). observation.
- 7c (impl -> spec): the spec's new helpers have no pre-existing equivalent in `src/` (`quote_identifier` is reused in `every_operation.py:42`; the tools reuse `open_emit`, `compute_sidecar_sha256`, `validate_corrupt_config`, `companion_artifact_paths`). The data-only `profile.py` duplicating `_quote` (2.1) is the only spec-time duplicate: the spec could have named a shared home for the data-only QA tools' helpers. The `## scenario` slot and `description:` re-voicing were not in the spec; they entered by control ruling and each has a failing-first test in the diff.

### Gate 8: Workspace (clean)

`git status --porcelain` is empty before and after my runs (pytest-cov's `.coverage` is gitignored; my scratch coverage went to the scratchpad).

### Gate 9: Pre-commit (clean)

`pre-commit run --all-files`, run once, exit 0; every hook Passed (trim whitespace, end-of-file, YAML/TOML, ruff, ruff format, mypy strict on src, understand bundles --check).

- Portability note, not a pre-commit finding: `tools/qa/determinism.sh:76,80` and `tools/qa/run_gates.sh:221` expand `"${ANCHOR[@]}"` / `"${ONE_ANCHOR[@]}"` under `set -u` when the array is empty. That works on bash >= 4.4 (this host is 5.2.21) and fails with "unbound variable" on bash 3.2/4.3. Both scripts are repo QA tools, run on this host. Recorded under gate 10 below because it is a run-environment dependency, not a lint failure.

### Gate 10: Demos (observations)

`timeout 300 uv run python docs/sprints/merge-gate/demos/phase_N_*.py`, each twice: phase_1 exit 0/0, phase_2 exit 0/0, phase_3 exit 0/0, phase_4 exit 0/0 (SUCCESS lines identical; phase_4: 48 confirmed, 1 changed, 0 missing, all 49 rows one verdict).

- **10.1** `phase_2_matrix_selftest.py` prints the committed-format table with measured wall seconds and peak GiB (for example `bed | dimensional | ... | 0.136 | 0.137 | 0.4 | 1.2` against `0.137 | 0.136 | 0.4 | 1.1`), so its output is not byte-identical between runs; every verdict, row and the final SUCCESS line are identical. Phases 1, 3 and 4 print only fixed text. Also see the bash portability note under gate 9. observation.

## Recommendation

**APPROVED-WITH-NOTES** - no blockers; the observations above (1.1-1.2, 2.1-2.2, 3.1-3.2, 4.1-4.2, 5.1-5.3, 7.1-7.3, 10.1) are for the user's per-item decision at the ACCEPT/FIX checkpoint. Mergeable.
