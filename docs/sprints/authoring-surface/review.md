# Sprint Review: authoring-surface

**Date:** 2026-12-07
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

Diff base `e35d064` (`git merge-base HEAD base-format-15`); sprint commits `10121b6`, `60e8b77`; notes under `refs/notes/agent/sprint` read for both.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 2 | Every sprint-added symbol reaches a production caller; two parallel helpers called once each (spec-prescribed). |
| 2. Consistency / DRY | observations | 2 | `_apply_{state_table,junction}_ignore_decl` share their tail; test/demo oracles re-derive init's reference rule on purpose. |
| 3. Test names | clean | 0 | Names match bodies; the two marked/unmarked tests and the closure test pin exact values. |
| 4. Test value | observations | 3 | Six refusal tests are one shape; two `assert <truthy>` guards; slice-only refusal asserted by substring. |
| 5. Coverage | observations | 2 | New functions fully covered except junction-ignore unknown-name and `fork_path` branches (shared checker, plan.py:1357, 1361). |
| 6. Type-ignore density | clean | 0 | 0 `type: ignore` added in tests (one `noqa: PT011`, justified inline). |
| 7. Spec <-> codebase | observations | 4 | Contracts match; phase 2 touched `src/` despite "No src/ change"; the blind test's FK-naming pass bar was met by amending the rule. |
| 8. Workspace | observations | 1 | `skill-test/out/` untracked (known, deliberate, removed with the sprint folder at ACCEPT). |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0, every hook Passed. |
| 10. Demos | clean | 0 | Both demos exit 0, output byte-identical across two runs (`cmp`). |

No blockers. Config boundary: `SourceTableDecl.ignore: tuple[str, ...] | None = None` is absence detection, not a defaulted author value; the plan code takes the unchanged default projection on None (plan.py:858-859, 1429-1430), no substitution. Unknown, identity, mechanism, slice_only and non-default names raise at plan time; `columns` + `ignore` raises at load (models.py:1394-1395). No swallowed validation error. Init's `ignore:` is proposal (author-reviewed YAML), not an export-time assumption.

## Files read (reading rule)

Source, read in full: `src/fabulexa_forge/exporters/source/init.py` (1-478), `docs/sprints/authoring-surface/demos/phase_1_ignore_closure.py`, `.../phase_2_authoring_surface.py`, `tools/qa/zero_rows.py` (diff: docstring line only, plus the file's header is a one-line change).

`src/fabulexa_forge/config/models.py` (3565 lines): the whole sprint diff (hunks at ~336-340, ~649-653, ~1335-1397) read; `SourceTableDecl` and `table_shape` read via diff context; `_require_distinct_nonempty` / `_require_exactly_one_population_source` / `_require_rename_map_valid` were not opened (unchanged, called as before). Ranges read: diff hunks only, plus `find_references` over `ignore` (models.py:1340, 1394-1395, 1417, 1452-1453).

`src/fabulexa_forge/exporters/source/plan.py` (3428 lines): lines 685-925 (`_check_state_column_name`, `_apply_state_table_columns_decl`, `_apply_state_table_ignore_decl`, start of `_apply_state_table_rename`), 1325-1475 (`_check_junction_column_name`, `_apply_junction_columns_decl`, `_apply_junction_ignore_decl`, `_apply_junction_rename`), 1800-2220 (`_build_state_table_plan`, `_build_junction_table_plan`, events `_validate_event_property_name`, `_resolve_records_audited_properties`, `_apply_records_property_rename`, start of `_apply_membership_field_rename`), plus the `build_source_plan` Raises hunk from the diff. `BundleTableSites.drop_names` was not opened (unchanged, spec says it serves `ignore` as is; behavior is evidenced by the marked-bundle tests).

Tests: `tests/exporters/source/test_ignore_plan.py` (1-316, full); diff hunks of `tests/config/test_source_config.py`, `tests/exporters/source/test_corrupted_bundle.py`, `tests/exporters/source/test_init.py` (the test_init and corrupted_bundle files exceed ~500 lines; read as diff hunks plus the helpers they call, `_generate`, `_active_tables`, `_export`, `_header` seen via context only).

Other changed files: `docs/architecture/source.md`, `docs/CAPABILITIES.md`, `docs/recipes/README.md`, `.gitignore`, `examples/recipes/**` (source-ignore, dim-type1-filter-split rename, source-domain-vocabulary, corrupt target-glob) read as diffs; `.claude/skills/corrupt-config/SKILL.md` read as diff; `.claude/skills/export-config/SKILL.md` (895 lines) read as outline only, with its content checked through the phase 2 demo (c)/(d) and `skill-test/fold.md` (read in full); `skill-test/gates.txt` and `report.md` head read; `skill-test/config.yaml` grepped, not read in full. The eight deleted `examples/*/bundle` paths were verified by `git ls-files examples` (demo (a): none outside recipes). Sprint `spec.md` read in full (1-686). Cclsp references used for gate 1.

## Findings

### Gate 1: Dead code

- **obs 1**: `_apply_state_table_ignore_decl` (plan.py:818) and `_apply_junction_ignore_decl` (plan.py:1404) each have exactly one call site (plan.py:1879, 2015). They mirror the existing `_apply_*_columns_decl` pair and are spec-prescribed contracts, so not flagged as inline-me; recorded. Severity: observation.
- **obs 2**: `_UnshippedReference` / `_unshipped_references` / `_ignore_lines` all terminate in production callers (init.py:460, 220, 368). `SourceTableDecl.ignore` is consumed at plan.py:1882, 2017. No `pass`/TODO/Future scaffolding, no inert renames added in `src/`. Severity: observation (clean otherwise).

### Gate 2: Consistency / DRY

- **obs 1**: `_apply_state_table_ignore_decl` (plan.py:858-877) and `_apply_junction_ignore_decl` (plan.py:1429-1436) end in the same `ignored = frozenset(decl_ignore); return tuple(... if src not in ignored)`; a shared tail would be 2 lines, below the ~30% bar once the checks differ. Severity: observation.
- **obs 2**: The init reference rule exists three times by design: `_unshipped_references` (init.py:113-158), the test oracle `_reference_targets`/`_unshipped_properties` (test_init.py), and the demo's `unshipped_properties`. The oracles are deliberately independent so the mutant can catch an init bug (phase 1 decision); they also differ slightly (neither filters slice_only, init does). Severity: observation.

### Gate 4: Test value

- **obs 1**: `test_state_ignore_unknown_name_refused`, `..._opt_in_column_refused`, `..._identity_surface_refused`, `..._mechanism_column_refused` (test_ignore_plan.py:158-192) have identical bodies (`assert _refusal(...) == (cls, message)`) differing only in literals; a parametrize with four ids would hold them. Spec names them individually. Severity: observation.
- **obs 2**: `assert plain_rows` (test_ignore_plan.py:307) and `assert changes` (test_init.py, closure test) pin non-emptiness on fixtures with known counts; `assert len(list(plain_rows[0])) == len(list(ignoring_rows[0])) + 1` (test_ignore_plan.py:311) is implied by the preceding equality. Severity: observation.
- **obs 3**: `test_state_ignore_slice_only_refused` (test_ignore_plan.py:195-201) asserts the class plus two substrings, not the message (the sibling refusals assert the full message). Severity: observation.

### Gate 5: Coverage

Command: `timeout 600 uv run pytest tests/config tests/exporters/source --cov=src/fabulexa_forge/config --cov=src/fabulexa_forge/exporters/source --cov-report=term-missing -q`: 1577 passed in 104.91 s (shuffled). `init.py` 100% (92 stmts, 0 missed, so every init stub writer, `_unshipped_references` and `_ignore_lines` fully covered). `plan.py` 98%, missed 738, 1357, 1361, 1466-1469, 2233, 2346, 2354, 2552-2553, 2665, 3245, 3252. `models.py` 97%; no changed line (1335-1397, 336, 649) is among the missed lines. Sprint-added functions `_apply_state_table_ignore_decl` and `_apply_junction_ignore_decl` have all their own lines covered.

- **obs 1**: plan.py:1357 (unknown name) and 1361 (`fork_path`) in `_check_junction_column_name` are error branches reachable now through junction `ignore`, and no test drives them (only the owner-column branch is tested, test_ignore_plan.py:240). Severity: observation.
- **obs 2**: plan.py:738 (`ref_kind__<p>` beside a slice_only sibling) is reachable through state `ignore` and untested for it. Severity: observation.

### Gate 7: Spec <-> codebase

- **obs 1 (spec -> impl)**: Contracts match: `SourceTableDecl.ignore`, `table_shape`, `_apply_state_table_ignore_decl`, `_apply_junction_ignore_decl`, `_UnshippedReference`, `_unshipped_references` have the specified signatures and docstring Raises. The 25 spec-named tests exist. `_type_stub` / `_events_block` take the `unshipped` tuple as specified. Severity: observation (improvement noted: `_ignore_lines` is an extra shared helper not in the spec, used twice).
- **obs 2 (deviation)**: Spec phase 2 says "No `src/` change, so no `make check` here", but `60e8b77` edits docstrings in `src/fabulexa_forge/config/models.py` (`FkClause.to`, `ElapsedSpec.correlate_on`, models.py:336-340, 649-653) per fold.md gap 3. Docstring-only and correct per fold.md's evidence, but outside the written phase scope; the sprint-end `make check` covers it. Severity: observation.
- **obs 3 (pass bar)**: The blind-test pass bar says "every fact FK named for the key it targets". `skill-test/config.yaml:136` has `pickup_zone_id` into `dim_zone.zone_id`, and `:156,163` an output column `entered_sim_time`. fold.md "Review-driven folds" resolves both by amending the skill (role-named FK rule; no `sim_time` in output names) and leaving the config as evidence. The bar as written was not met; it was reinterpreted. The skill's Naming section now differs from the spec's one-line rule. Severity: observation, for control to confirm.
- **obs 4 (spec-time miss, 7c)**: Spec wording (recorded as known) has the dimensional/base `exclude` unknown-name behavior backwards. Also the spec's phase 2 file table lists no `models.py`, `examples/recipes/corrupt/...` or the `docs/recipes/README.md` fixture-count rows, all of which changed. The corrupt-recipe header sentence is garbled: `examples/recipes/corrupt/target-glob-and-record-kind/config.yaml:21-26` reads "Uncomment the engine__queue table and delete the bed's `ignore:` entries (table and events), and bed.csv `capacity__queue` is blank..." where "then" is meant. Severity: observation.

### Gate 8: Workspace

- **obs 1**: `git status --porcelain` shows only `?? docs/sprints/authoring-surface/skill-test/out/` (3.1 MB, not gitignored). Known and deliberate (reproducible from `config.yaml`; whole sprint folder removed at ACCEPT). Not a blocker. Severity: observation.

### Gate 9: Pre-commit

`pre-commit run --all-files` once: exit 0; trailing whitespace, end-of-files, check yaml, check toml, ruff, ruff format, mypy (strict, src) and `understand bundles --check` all Passed.

### Gate 10: Demos

`phase_1_ignore_closure.py` (no `--emit`): exit 0 twice, outputs identical (`cmp`): proposal ignore lines `[prop__capacity__queue]` and `[capacity__queue]`, proposal 0 violations, mutant 2 (courier column and `versions` changes key). `phase_2_authoring_surface.py`: exit 0 twice, outputs identical: (a) none tracked outside recipes, (b) both recipes export, (c) no format-13 hits, (d) 14 recipe paths and 18 model classes resolve, (e) planted defects reported.

## Recommendation

**APPROVED-WITH-NOTES** (no blockers; observations above for the user's per-item decision).

## Orchestrator decisions on the observations (owner rule: small things are fixed)

| Observation | Decision |
|---|---|
| Weak assertions (`test_ignore_plan.py` plain_rows / length; closure test `changes`) | Fixed in review cleanup: exact values. |
| Slice-only refusal test checks substrings | Fixed: full message asserted. |
| Junction `ignore` unknown-name and `fork_path` branches, and the `ref_kind__` beside a slice_only sibling, untested | Fixed: three tests, each with an edit-restore mutant proven by `cmp`. (The fixer notes the `ref_kind__` branch is plan.py:752-763; :738 is the `allow_identity` return only `rename` reaches.) |
| Garbled sentence in `corrupt/target-glob-and-record-kind` header | Fixed ("and" → "then"). |
| Four refusal tests could be parametrized | Will not fix: the spec makes each test name the contract. |
| Two one-call-site ignore helpers with similar tails | Will not fix: spec contracts mirroring the `columns` pair. |
| Re-derived init rule in the demo and test oracle | Will not fix: independence is deliberate, so a mutant in `init.py` is caught. |
| Phase 2 edited `models.py` docstrings despite "no src change" | Accepted: text only, verified true; covered by the sprint-end `make check`. Reported to control. |
| Blind-test pass bar (`pickup_zone_id`, `entered_sim_time`) | Reported to control: the skill now teaches role-named FKs (so `pickup_zone_id` meets it) and domain time-column names (`entered_sim_time` remains a miss in the unedited evidence config). |
| `skill-test/out/` untracked | Accepted: the dataset is reproducible from `config.yaml`; not committed. |
