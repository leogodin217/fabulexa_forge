# Sprint Review: corrupter-grammar

**Date:** 2026-12-15
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)
**Diff:** `git diff origin/main` (working tree; Phase 4 uncommitted) plus the untracked `examples/recipes/corrupt/outage-across-series/`
and `docs/sprints/corrupter-grammar/demos/phase_4_outage_recipe.py`. 231 files; every file outside the 145 goldens read, the
largest test files (`test_where_checks.py`, `_contract_checker.py`, `test_contract_rules_declared.py`, `test_interval_rule.py`,
`test_empty_bundle.py`, `test_queue_column_break.py`, `test_manifest_models.py`, `_intervals.py`, `test_sql.py`, `test_elapsed.py`)
read in the parts that decide a claim, not line by line (see Files not read whole).

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 2 | no scaffolding, TODO, print, commented code or type-ignore added; two public names with no caller outside their module |
| 2. Consistency / DRY | observations | 2 | `interval_rule` repeats two private prefixes of `records_columns`; single-use helpers |
| 3. Test names | observations | 1 | three test docstrings still name R5 / R8 |
| 4. Test value | clean | 0 | deciding tests compare against a real export or an independent checker; no weak assertion shape added |
| 5. Coverage (by reading) | clean | 0 | every new error path has a refusal test; no coverage run (told not to) |
| 6. Type-ignore density | clean | 0 | none added |
| 7. Spec <-> codebase | observations | 4 | two visible changes missing from the spec's list; Phase 3's fixture finding open; canonical docs stale (the fold) |
| 8. Workspace | clean | 0 | only the intended untracked Phase 4 files |
| 9. Pre-commit | clean | 0 | `pre-commit run --files <231 files>`: all hooks passed, exit 0 |
| 10. Demos (read, not run) | clean | 0 | told not to run; `phase_4_outage_recipe.py` read, it checks what it prints |

**No blockers.** Targeted tests run, shuffled, `-n 4` at most: `tests/test_sql.py`, `tests/exporters/dimensional/test_elapsed.py`,
`tests/corrupters/test_selection.py`, `tests/exporters/test_predicate_checks.py`, `tests/corrupters/test_where_checks.py` (618 passed);
the `elapsed`, `outage` and `index` cases of `tests/recipes/test_recipes.py`, `test_corrupt_recipes.py`, `test_recipe_index.py` (18 passed).
Goldens: a script over `git show origin/main:<path>` for all 145 `defects.json`: each differs from main by `defect_manifest_version`
3 -> 4 and added `contract_rules` members only, nothing else in any file, no `impact` moved, no non-`defects.json` golden moved;
rules named: record-index-dense 30, one-row-per-record 15, history-time-increases 11, membership-owner-exists 3, history-value-changes 3
(equal to evidence.md). I also compared `cast_predicate_element` with DuckDB's own cast over 40 spellings x 9 types: it refuses
exactly what DuckDB refuses, and a little more only where documented (`5.0`, `1e3`, `0x10` into an integer).

## Delivery check

"Fails if broken" is by reading each test's assertion against the behaviour, not by running a mutant.

| Claim | Deciding test (file:line) | Fails if the behaviour broke |
|---|---|---|
| 15 zero-row emit passes; undeclared `fork_path` and a second branch fail | `tests/reader/test_conformance_structural.py:1232` (no row, every check passes), `:1237` (one foreign row fails with exactly one message), `:1247` (two branches) | yes: restoring the clause fails `:1232`; dropping the foreign-path clause fails `:1237` |
| 16 erasure exits 0, one defect per removed row, every mode, drips, both playback tiers, corrupt again | `tests/corrupters/test_empty_bundle.py:353` (exit 0, bytes equal), `:368`, `:387` (one-for-one), `:409`, `:431` (4 export modes), `:448` (streams), `:468` (3 drip windows x modes), `:491` (tier-1 play), `:506` (shaped state), `:536` (12 sampling operations declare nothing); `tests/corrupters/test_engine.py:954` (the former guard test, positive) | yes; both worlds (`BED_WORLD`, `CONFORMANCE_SPANNING`) parametrize the module fixture |
| 17 `prop__serves` renamed / dropped declares C3; every mode exits 0 | `tests/exporters/test_queue_column_break.py:348` (C3 alone, one defect), `:364` export, `:388` stream, `:409` waiters unchanged, `:426` tier-1, `:452` drip, `:489` and `:514` the all-column outputs | yes; each compares every cell with the clean export less the column |
| 18 same configs refused on the unmarked copy | `test_queue_column_break.py:537`, `:549`, `:560`, `:578` | yes (exact error text, nothing written) |
| 19 each form selects what an export selects | `tests/corrupters/test_where_forms.py:220` (6 forms x 4 types, `removed == set(export rows)`), `:275` (`left_sim_time: [null]`), `:371` (history `value`, every form) | yes: the oracle is a real source export of the same `where` |
| 20 one draw over the union, each defect names its property | `test_where_forms.py:471` (the draw equals `draw_sample` over the canonical union; locators); recipe `examples/recipes/corrupt/outage-across-series/expect.yaml` through `tests/recipes/test_corrupt_recipes.py` | yes. nhs's header counts: **the real run** (not yet made) |
| 21 misspelt `kind` / `property` / enum / state refused with the closest value | `tests/corrupters/test_where_checks.py:283` (records, message equal to the source export's), `:310` (state), `:360` (history value), `:481` (kind and property), `:508` (misspelt `kind` whichever is first), `:581`, `:599` (union over tables), `:636` (`not_in`); refusal before a row is read: `_refused_before_rows` at `:177` (`_materialize_state` patched, `out` absent) | yes |
| 22 a written value is selectable, through a rename, on a marked source; an untouched column is not | `test_where_checks.py:715`, `:731` (rename), `:745` (history value), `:760` (jitter), `:831` (unwritten still binds, 7 cases incl. drop-and-reuse), `:839`, `:859`-`:885` (drift), `:919` and `:938` (marked source) | yes |
| 23 single values keep fingerprint, units, `defect_id`s; every published config passes | `tests/corrupters/test_fingerprint.py:53` (literal captured from main); goldens unchanged but for the manifest (script above); `test_where_checks.py:1149` (packaged), `:1160` (recipes) | yes |
| 24 `contract_rules` exactly on the defects that break a rule, as an independent checker finds | `tests/corrupters/test_contract_rules_declared.py:282` (145-case goldens vs `_contract_checker.py`, which imports nothing of `corrupters.impact`), `:304` (the run fixture), `:358` (every rule beside a check); model: `tests/corrupters/test_manifest_models.py:155`-`:216`; `impact/test_resolve.py:103`-`:119` | yes |
| 25 `interval-within-holder` for the listed breaks, not the listed non-breaks | `tests/corrupters/impact/test_interval_rule.py:168` (the 12 parametrized cases x holders and waiters) with `:183`-`:331` (run 9/10, no integer, ties, past `slice_at`, dropped terminal); `:372`-`:491` (record clause, claim without lifecycle, dropped column, exact copy); through `corrupt` at `test_contract_rules_declared.py:304`, `:320` | yes (the evidence's two mutants are the ones that matter) |
| 26 version 4 and the schema matches the models | `test_manifest_models.py:454`, `:522`, `:549` (`test_schema_drift_guard`), `:590` | yes. 120 s: **the real run** (not yet made) |
| F25 `other_where` over `value` checked against its property's domain | `tests/exporters/dimensional/test_elapsed.py:729` (uncastable), `:838` (enum, list, max, min in `not_in`, one-element list, `not_in` leaving one), `:883` (accepted cases), `:852` (no property on a kind that tracks one) | yes (exact messages, both an enum and a bound) |

**Gaps: none.** Two criteria are decided by the real runs and are open until they are made: Claim 20's nhs counts (and the
2,499 / 7.8 s / 1.69 GiB now written into `docs/CAPABILITIES.md`, `docs/architecture/corrupters.md`, the nhs header and README, all from
the planning probe) and Claim 26's 120 s with the 3.2-3.4 GiB figure.

### Breaking Changes, one by one

| # | Statement | True? |
|---|---|---|
| 1 | bare null, `[]`, a repeat refused at parse at the entry; single values keep fingerprint, units, `defect_id`s | true (`tests/config/test_corrupt_config.py`, `test_fingerprint.py:53`, goldens) |
| 2 | out-of-domain / uncastable `where` refused at load; no published config refused | true; one clause is incomplete: the load check now also refuses an integer past its type, a non-ASCII digit, NUL text and a BOOLEAN with a space around it (`_sql.py`, `cast_predicate_element`), which "fail in DuckDB during the run" today, as the spec says; see O7 for the other modes |
| 3 | dimensional: an `elapsed` whose `other_where` names **one `property`** with an out-of-domain `value` is refused | **incomplete.** It is also refused with no `property` named when the grain's kind tracks exactly one (`test_elapsed.py:852`), and a one-element list now types like a scalar; the F25 test list said "with no `property` ... accepted as today". See O6 |
| 4 | `defects.json` version 4; a strict version-3 reader refuses it | true (`DEFECT_MANIFEST_VERSION = 4`, schema regenerated, 145 goldens) |
| 5 | a run that erases every row exits 0 | true (`engine.py`: guard and call deleted; `test_empty_bundle.py:353`) |
| 6 | `validate` passes an emit with no row | true (`conformance.py` `_check_c8`; `test_conformance_structural.py:1232`) |

### Visible to authors and consumers, against the code

All five bullets are true. Missing from the list: O6 (elapsed with no `property`, one-element lists) and O7 (every export mode's `where` now
refuses at load what the cast rewrite refuses; `type_predicate` for streaming and source shares the function). The "No `init` proposal,
clean export, manifest or notice changes" bullet holds for the published recipes (the two `derived-elapsed` recipes still load and pass:
recipe tests run above), but not as a general statement: see O6, a clean dimensional export whose `other_where` has no `property` over a
kind with one tracked property now compares `value` typed, not as text (`'05'` now selects `5`).

## Cross-phase interactions

| Interaction | Result |
|---|---|
| `where` load checks vs the version-4 manifest | independent: the check reads the sidecar and the config; `contract_rules` is built after the run. Nothing read from `defects.json` |
| empty bundle vs `where` checks | the checks read the sidecar, so a bundle with no row passes the same load as one with rows; the 12 sampling operations select 0 and declare nothing (`test_empty_bundle.py:536`) |
| empty bundle vs every-draft rule evaluation | the nine rules run for each draft of an operation; an operation with no draft has no scope and no statement; `_series_drafts` returns early on an empty reach; `interval_rule_drafts` returns at once when no holders or waiters table exists |
| marked source corrupted again | `single_tracked_property` returns None on a marked bundle when `property` names none (a dropped or renamed column's rows are not in `tracked_properties`); `_may_hold_any_value` frees `history.value` and bounded columns, keeps closed lists (C16). Tested at `test_where_checks.py:919`-`:991` |
| schema drift then `where` | domain by the new name, bounds travel with the rename, the retyped column is cast to the new type (`:859`-`:896`). Edge, see O9 |
| main's F26 `check_elapsed_bounds_are_sim_time` vs `other_where_property` | `elapsed_value_types` and `check_other_where_values` both read `other_where_property`; the F26 bound check is untouched and its tests pass (`test_elapsed.py` run above) |
| main's batch A (`output_target.py`, `init`) | no file shared; `init` proposals unchanged (no `other_where`, no `where` over a corrupter) |
| CLAUDE.md principles 1-10 | no domain branch; no hard-coded table or column list (kinds, properties and domains come from the sidecar; `capacity__holders`, `engine__queue`, `elem__claim`, `state__` / `run__` are contract vocabulary, as `conformance.py` already carries them); no invented config value (`rename_to or {}` and `target.columns or []` are absence of an optional field); `predicate_values.py` imports neither `exporters` nor `corrupters` |

## Findings

### Gate 1: Dead code

- **O1** `src/fabulexa_forge/corrupters/where_checks.py:181` `history_where_domains` is public and called only from `check_where_values` in
  the same module (the spec names it public). small. Proposed: accept; underscore it if the spec's contract is not wanted.
- **O2** `src/fabulexa_forge/corrupters/eligibility.py:94` `is_jitter_eligible` and `:128` `is_mutable_column` are public with callers only
  in the module and in `tests/corrupters/test_selection.py:28`-`:29`. They were public in `validate.py` with outside callers
  (`duplicate_rows.py`, `_units.py`); the move left them with none. small. Proposed: accept (tests pin them) or underscore.

### Gate 2: Consistency / DRY

- **O3** `src/fabulexa_forge/corrupters/impact/interval_rule.py:60` `_STATE_SERIES = "state__"` and `_RUN_SERIES = "run__"` repeat the private
  `_LIFECYCLE_STATE_PREFIX` / `_LIFECYCLE_RUN_PREFIX` of `reader/records_columns.py:50`, `:54`. small. Proposed: export them from
  `records_columns` and import; one name for the series prefixes.
- **O4** Helpers called from one site: `_integer_bounds` (`_sql.py`), `_covers_domain`, `_outside_domain_text` (`predicate_values.py`),
  `_writable_columns` (`where_checks.py`), `_claim_column`, `_series_touches`, `_lifecycle_rows`, `_interval_reach`, `_broken_intervals`
  (`interval_rule.py`). Each splits a long function and carries its docstring; none is an abstraction with a single subclass. small.
  Proposed: accept; inlining would make `interval_rule_drafts` and `check_predicate_over_tables` longer than anything beside them.

### Gate 3: Test names

- **O5** The rules have names now, and three tests still use the old R-numbers: `tests/corrupters/test_engine_written_targets.py:509`
  ("`contract-only` (R8)"), `tests/corrupters/test_declared_impact.py:468` ("breaks only R8"), `tests/corrupters/operations/test_delete_rows.py:287`
  ("dense-index rule (R5)"). small. Proposed: fix in the sprint-end commit (`engine-column-holds-type`, `record-index-dense`).

### Gate 7: Spec <-> codebase

- **O6** (visible change missing from the list) `src/fabulexa_forge/exporters/dimensional/columns.py` `other_where_property` /
  `predicate_values.single_tracked_property`: an `elapsed` whose `other_where` names no `property` is typed and checked as the one property
  its kind tracks, when it tracks exactly one; a one-element `property` list is typed as the scalar (Phase 4's ruling, "same `where`, same rows").
  Effects on a published config of an author: a `value` outside that property's domain is refused at load where the column was all NULL;
  `'05'` now selects `5`; a start bound of `value` over that sole numeric property is measured where it was refused. The spec's F25 test
  list says "with no `property` ... accepted as today" and Breaking Change 3 says "names one `property`". Neither published recipe is refused
  (`derived-elapsed` and `-interval` name no `property`; their recipe tests pass; I did not establish how many properties their kind tracks). small. Proposed: amend Breaking Change 3 and
  "Visible to authors" and the for-fold note; no code change.
- **O7** (visible change missing from the list) the rewrite of `cast_predicate_element` is shared by every export mode's `where`
  (source, dimensional, streaming, playback through `type_predicate`) and by `corrupt`: an integer past its type's width, a non-ASCII digit,
  NUL text, a BOOLEAN with a space around it and a DECIMAL past its precision are now refused at load with the usual "does not cast" text; each
  failed in DuckDB during the run (or silently misread) before. A DECIMAL element is now decided by an in-memory DuckDB per element. Clean
  exports of valid configs do not move. small. Proposed: add one line to "Visible"; accept the per-element connection (author-sized lists).
- **O8** Phase 3's finding is still open: two fixtures break contract rules as written (`history_series`: NULL `prop__capacity__queue` and its
  `ref_index__`; `build_interval_timelines`: 12 holds whose owner has no row). Phase 4's time box went to the three Phase 2 findings and the
  doc figures. small. Proposed: sprint C's kit (it meets the interval rule on nhs), or one commit now; no test depends on the broken shape.
- **O9** Edge in Claim 22, as the spec decided it: after a `schema_drift` drops `prop__ward` and renames `prop__code` onto it, a `where` over
  `prop__ward` is held to `ward`'s enum (`test_where_checks.py:797`, id `dropped-and-its-name-reused`), and the message names `patient.ward`. A valid
  value of the renamed `code` outside `ward`'s enum is refused at load. The output bundle declares `ward`'s enum for that column too (the writer
  copies `enum_domains`), so the check agrees with the bundle, not with where the values came from. small. Proposed: accept; note in the fold.
- **O10** Canonical docs and skills that Phase 4 left stale (the fold's list, but `corrupters.md` was edited this sprint and now disagrees
  with itself): `docs/architecture/corrupters.md:82`, `:1630`-`:1687` (version 3), `:108`, `:829`, `:863`, `:1647` (R1-R8), `:175`-`:184`
  (equality `where`), `:676`, `:899`, `:1855`, `:2190` (the erasure guard and the C8 clause), `:2674` ("27 corrupt recipes", `CAPABILITIES.md` now says
  28), `.claude/skills/corrupt-config/SKILL.md:25` ("27 recipes"), `docs/migrations/corrupted-bundle-exports.md`. medium (many places, none code).
  Proposed: the fold after sprint C, as planned; fix the "27" in `corrupters.md` now since the same file's other line was edited.
- **O11** The recipe header's "In an export" paragraph (`outage-across-series/config.yaml`: `versions.csv` has 8 rows, the 2024-01-03 updates of
  Alice and Alpha are gone) is asserted by the demo only, not by a test; `expect.yaml` pins the defects. small. Proposed: accept (the corpus's
  other recipes do the same).
- **O12** `src/fabulexa_forge/_sql.py` BOOLEAN literal comment is wrapped mid-sentence ("mirrored here so" on its own line). small, cosmetic.

## What I read and what I did not

Read whole: every `src/` file of the diff (the diffs of the large pre-existing modules `_sql.py`, `columns.py`, `validation.py`, `conformance.py`,
`config/models.py`, `selection_spine.py` whole as diffs), `predicate_values.py`, `where_checks.py`, `eligibility.py`, `interval_rule.py`,
`contract_rules.py`, both docs diffs, the recipe and its demo head, the spec and evidence.
Read in the deciding parts only: `tests/corrupters/test_where_checks.py` (1163 lines: read `:150`-`:410`, `:770`-`:900`), `test_where_forms.py`,
`test_empty_bundle.py`, `test_queue_column_break.py`, `test_interval_rule.py` (`:1`-`:200`), `test_elapsed.py` (`:700`-`:930`),
`test_manifest_models.py` and `test_contract_rules_declared.py` (test lists and the checker's imports). Not read: `_contract_checker.py`,
`_intervals.py`, `tests/_support/drip.py`, `typed_world.py`, `test_oracle_statements.py`, `test_resolve.py`, `test_contract_rules.py`, the demos of
Phases 1-3, the 145 goldens (by script only). No mutant run: the evidence's mutants are the ones Phase 2 and 3
reviews ran.

## Second pass: the files the first pass did not read whole

Read whole: `tests/corrupters/` `test_where_checks.py`, `test_where_forms.py`, `test_empty_bundle.py`, `test_manifest_models.py`,
`test_contract_rules_declared.py`, `_contract_checker.py`, `_intervals.py`; `impact/` `test_interval_rule.py`, `test_oracle_statements.py`,
`test_resolve.py`, `test_contract_rules.py`; `tests/exporters/test_queue_column_break.py` (current version); `test_elapsed.py` (the diff,
whole, with its fixtures `typed_bundle`, `declared_bundle`, `_write_one_tracked_emit`); `tests/test_sql.py` (the diff); `tests/_support/typed_world.py`,
`drip.py`; the demos of Phases 1-3.

Run: the 12 test modules above, `-n 4`, shuffled: 982 passed (`test_empty_bundle.py` apart: 53 passed). `ruff check` and `ruff format --check` on
all 19 files: clean. `pre-commit` was not run, because the brief is read-only and its hooks rewrite files; the two ruff hooks it
would apply pass. One mutant on a copy of `src` (proven imported): `contract_rules.py:182` `sim_time > ?` to `>= ?`: 29 tests fail across
`test_contract_rules.py` and `test_contract_rules_declared.py`. The interval cases `run_over_before_the_join` and `run_over_at_the_join`
(`test_interval_rule.py:149-151`) are the spec's asked-for mutant cases and are asserted both ways (a run over and a run going on).

**Blockers: none.**

**The checker.** `_contract_checker.py` imports only `_sql.quote_identifier`, `open_emit` and the golden line writer, nothing from
`corrupters.impact`. It is two-sided: `_assert_checker_agrees` compares `declared_rules == checked_rules` as dicts (a missing and an extra
rule both fail), and `test_run_declares_its_rules` states the expected impact and rules outright as well. Its ninth rule follows § 3: run
number from the latest `run__L` row at or before the join, 1 or more, an integer; the end is the earlier of the first terminal `state__L`
row at or after the run's row and the first later greater run; the record clause is the holder's `deactivated_at`; open breaks at or before
`slice_at`, closed breaks past the end; no lifecycle, no run or no end leaves the run clause out. The other eight match the doc's table.

**Spec Tests bullets with no test in these files:** none. Claim 15 and the parse bullet live in `tests/reader/test_conformance_structural.py`
and `tests/config/test_corrupt_config.py` (not mine), the member-stripped bullet in `test_manifest_build.py:214`.

**Observations**
- O13 `tests/corrupters/impact/test_contract_rules.py:1`: the docstring says "the eight rules"; the module resolves nine (`test_tied_sim_time_breaks`
  expects `INTERVAL_WITHIN_HOLDER` at `:83`). small, stale text.
- O14 `docs/sprints/corrupter-grammar/demos/phase_3_contract_rules.py:127`: the "conformant" ward bundle has no `records__ward` row, so both holders
  break `membership-owner-exists` (probed with `broken_subjects`: two subjects). `validate` passes it; the demo's "none" and the
  `record-index-dense`-only verdicts hold only because the act touches no ward row. It also repeats `build_run_intervals`' ward/patient/care
  declarations (about 40 lines). small, demo only. Proposed: add a ward records row, or say in the docstring that the bundle is conformant to
  `validate` only.
- O15 `tests/exporters/dimensional/test_elapsed.py` `test_other_where_value_compares_as_the_propertys_type` docstring: one line is longer than 88 columns
  (ruff does not flag docstrings here). small, cosmetic.
- O16 `tests/_support/typed_world.py:119` `tracked_but` hard-lists `owner`, `state__sale`, `run__sale` beside `TRACKED_PROPERTIES`; a new tracked
  property of the gadget is missed silently where the tests that use it expect "all but". small.
- O17 `tests/corrupters/test_where_checks.py:1073-1126`: four small hand-built sidecars of the published worlds stand for nhs, retail, ride-sharing and
  security-logs; a config naming a new property fails the test loudly, so the cost is upkeep, not a hole. small.
- No sprint, phase or claim reference was added by this diff in a test; the ones met (`_intervals.py` "Decision 20", "claim 33/34",
  `test_oracle_statements.py` "Claim 5", `test_manifest_models.py` "Claim 12/29", `test_sql.py` "Claim 2") are older than the sprint's diff.
