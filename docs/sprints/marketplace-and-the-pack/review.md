# Sprint Review: marketplace-and-the-pack

**Date:** 2026-12-09
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)
**Diff base:** f93feb5 (`git merge-base HEAD base-format-15`); commits 2c1f2a6, 9965a88, 3d57778, ba6fd2a.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | clean | 0 | No `src/` Python changed (only `datasets/manifest.yaml`); no TODO/Future/FIXME in the diff; the one `x = y` hit (`overlay = None`, phase_3 demo:195) is reassigned in the `export` branch. |
| 2. Consistency / DRY | observations | 3 | Single-site helpers and a duplicated topic loop in the guard; demo 2 re-lists the five rules. |
| 3. Test names | observations | 1 | `test_no_topic_is_an_engine_kind_name` no longer names what it checks (spec-mandated name kept). |
| 4. Test value | clean | 0 | Positive guard is one parametrization (5 rules x 7 worlds); 8 negatives pin exact violation strings; topic negative is parametrized over 4 words with an exact list; no weak-assertion shapes. |
| 5. Coverage | observations | 1 | kind_vocabulary.py 100%, test_demo_presets.py 100%, test_example_configs.py 96% (7 lines are error branches). |
| 6. Type-ignore density | clean | 0 | 0 `type: ignore` added. |
| 7. Spec <-> codebase | observations | 3 | Criteria 1-9 hold; 10 pending. One pre-existing builder defect for control, two small doc scope notes. |
| 8. Workspace | clean | 0 | `git status --porcelain` empty before this file was written; bundles are gitignored. |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` once: every hook Passed, exit 0. |
| 10. Demos | clean | 0 | All four demos twice: exit 0 each run, stdout byte-identical (cmp) per demo. |

## Findings

### Gate 2: Consistency / DRY

- **O1 (observation)**: `tests/recipes/test_example_configs.py` helpers called from exactly one site: `stream_configs` (:113), `export_output_names` (:140, in R2), `expected_empty_base_kinds` (:184, in R4), `base_engine_kind_names` (:193, in R4), `_rename_entry` (:280, one test). `export_configs` and `stream_configs` differ only in the shape key and loader. Each reads clearly as a named step; CLAUDE.md's "Premature helpers" row applies mildly.
- **O2 (observation)**: R2's topic loop (`test_example_configs.py:167-171`) and `topic_vocabulary_violations` (`test_demo_presets.py:130-139`) are the same loop (topic -> last dotted segment -> `kind_vocabulary_violation`) written twice. Decision 16 unified the rule, not the loop; the phase 2 note says this was chosen on purpose (topic test takes a `StreamConfig`).
- **O3 (observation)**: demo glue: `phase_2_names_and_guard.py:225-231` re-lists the five rule functions although `RULES` (`test_example_configs.py:255`) is importable; `phase_3_packs.py:222` reads another module's private `_TABLE_PATTERN`; phase 2's `source_declared` (:154) is a near copy of the prior demo's (documented in the phase 2 note: that one assumes a `rename` on every table). Demo `.py` docstrings/comments also say "format 13" (phase_1_marketplace.py:148 and :220); the hygiene test's regexes do not match it and `test_demo_presets.py`/`kind_vocabulary.py` already do the same, so this is precedent, not a violation.

### Gate 3: Test names

- **O4 (observation)**: `tests/recipes/test_demo_presets.py:144` `test_no_topic_is_an_engine_kind_name` now refuses `queue`, `id`, `decision`, `pairing` and the format-13 names too. The name is kept because the spec (phase 2, decision 17) names it; the docstring is accurate. A rename would make the name true.

### Gate 5: Coverage

- **O5 (observation)**: `uv run pytest tests/recipes/test_example_configs.py tests/recipes/test_demo_presets.py --cov=tests/_support --cov=tests/recipes --cov-report=term-missing`: 67 passed; `test_example_configs.py` misses lines 100 (non-mapping YAML in `config_shapes`), 188 (no `expected-empty.yaml`), 236-237 (dimensional world with no pinned span: the spec's "a dimensional world without a pin is a violation"), 240-241 (dimensional config with no `date_dimension`), 244 (`from` after span start). Rule R5 has one negative (`to` one day short) as the spec asks; its other three violation branches, including the spec-stated one, have none. No new file is under 85%.

### Gate 7: Spec <-> codebase

Success criteria, each with its deciding evidence:
1. Marketplace dimensional/source/base: export, 5/5 gates, peaks 0.23-0.49 GiB, corrupt exit 0, defects.json read, corrupted dimensional export exit 0: commit 2c1f2a6 message, "Real-emit runs" (both steps).
2. Names, keys, `base:` keys, `dim_date`: `phase_1_marketplace.py` run (exit 0, parts (c)-(e)); source.yaml:125-266, base.yaml:97-251, expected-empty.yaml:30, dimensional.yaml:134-136.
3. nhs / security-logs base names, no old-name text: `phase_2_names_and_guard.py` part (a) (exit 0); old-name sweep in 9965a88's message; base.yaml of both read in full.
4. Guard + topic widening with a negative per rule and per word: `test_example_configs.py:295-415`, `test_demo_presets.py:152-170`; both pass (67 passed).
5. "history-tracked": `git diff` of retail README:138, retail corrupt.yaml:31, corrupt-config SKILL.md:214.
6. Packs: build twice identical and member lists, `phase_3_packs.py` run twice (exit 0, identical); every export 5/5 and under 4 GiB (max 2.879 GiB), label_free exit 0 on source export and stream: 3d57778's message tables.
7. After upload: manifest.yaml entries (url datasets-v11, sha256, size, version 15 via `SUPPORTED_BASE_FORMAT_VERSION`) re-proved by `phase_4_release.py` rebuild equality (exit 0, run twice); `test_manifest_hygiene.py` + `test_port_ledger.py` + `test_version_literal_hygiene.py` 30 passed; the real `datasets get` plus all 9 printed commands exit 0, non-empty stdout: ba6fd2a's message.
8. `.github/workflows/datasets.yml` has no `head_ref` (diff; `phase_4_release.py` part (e)).
9. README names/SQL recorded: 2c1f2a6 ("README check": 42 dotted tokens, 7 SQL blocks) and 3d57778 (security-logs README on the three exports).
10. Sprint-end `make check` has NOT run yet; the orchestrator runs it after this review. Not assessed here.

- **O6 (observation, for control)**: the security-logs archive holds `README-evaluate.md` twice (the `EXPECTED_MEMBERS` list in `phase_3_packs.py:93-102` encodes it; extraction writes it once; `datasets get` on the real release succeeded). Pre-existing builder behaviour with two configs naming one file; the builder is out of scope (spec "Not included") and 3d57778's notes record it. Not a mechanical fix here.
- **O7 (observation)**: scope notes against the spec's "Nothing else" for CLAUDE.md: the "Read the sidecar" bullet (CLAUDE.md:45) was reworded to drop "provenance columns and future-version fields", and CAPABILITIES.md:79 names "the security-logs and nhs emits" for the 4 GiB claim. Both are accurate (contract has no provenance group; CAPABILITIES.md:413-416 and architecture README:406 name the same two emits); the CLAUDE.md conformance range (C1-C13 and C15-C20, no C14) matches `contract/base-format.md:7`. Listed because the spec did not name them.
- **O8 (observation)**: `phase_3_packs.py` and `phase_4_release.py` need the three gitignored `docs/examples/<name>/bundle` copies, so they cannot run on a clean checkout. The spec states this ("Needs the three bundles"); noted for whoever re-runs the demos.

7c (impl -> spec): the spec prescribes no new helper that duplicates an existing one (no `src/` change; the guard follows `test_manifest_hygiene.py`'s negative-test pattern; the vocabulary has one home). No spec-time miss found.

Config boundary: nothing in the sprint's code is author-config defaulting. `document.get("base") or {}` (`test_example_configs.py:190`) reads the QA data file `expected-empty.yaml`, not an export/corrupt config; `rename = table.rename or {}` is in demo code. Not flagged. Shipped example files carry no sprint, phase, decision or ruling numbers (grep over `docs/examples` for sprint/phase/ruling/decision-N found only `stage 2, 5, 7` data in saas-billing's overlay and the words "engine__decision" in census lines). No bare base-format version literal in the sprint's `.py`/`.md` additions (the hygiene test passes; `datasets-v11` is a release tag in a demo constant, the integer lives in `manifest.yaml`).

## Recommendation

**APPROVED-WITH-NOTES** — no blockers; 8 observations (O1-O8). Mergeable once the orchestrator's sprint-end `make check` (criterion 10) passes.

## Notes: files read and how

- Skill `.claude/skills/review-sprint/SKILL.md` (all 515 lines, in ranges 1-260 and 260-515); `docs/sprints/marketplace-and-the-pack/spec.md` (all 729 lines, ranges 1-250, 250-729 via mdnav outline); `state.yaml` in full; the four commit notes and full commit messages of 2c1f2a6 and 9965a88, evidence greps of 3d57778 and ba6fd2a.
- Read in full: `tests/_support/kind_vocabulary.py`, `tests/recipes/test_example_configs.py` (415 lines), the four demos, marketplace `dimensional.yaml`, `source.yaml`, `base.yaml`, `corrupt.yaml`, `expected-empty.yaml`, `README.md` (261 lines, ranges 1-261), nhs `base.yaml`, security-logs `base.yaml`, `README.md`, `README-hunt.md`, `README-evaluate.md`.
- Read as diff hunks (every hunk, the whole change): `tests/recipes/test_demo_presets.py` (170 lines), `tests/test_cli_datasets.py`, `tests/datasets/test_manifest.py`, `tests/port_ledger.yaml`, `src/fabulexa_forge/datasets/manifest.yaml`, `.github/workflows/datasets.yml`, security-logs `source.yaml` and `dimensional.yaml` (the overlay line and header text only changed; the rest of those files was not re-read), retail README and `corrupt.yaml`, both skills' diffs (not the whole 1,158- and 335-line skills), and the diffs of PROCESS.md, CLAUDE.md, CAPABILITIES.md and architecture README.
- Tier 2: listed `tests/recipes/`, `tests/_support/`, `tests/datasets/`; read the head of `tests/datasets/test_manifest_hygiene.py` and `tests/test_version_literal_hygiene.py`; checked `contract/base-format.md` lines for C14/C20/firings; Makefile `EXAMPLE` target. The prior sprint's demos (`retail-and-ride-sharing/demos/*`) were not read in full: their reuse was judged from the four demos' call sites and by running all four.
- Runs: coverage command above (67 passed); `pre-commit run --all-files` once (exit 0); the four demos twice each with `cmp` of stdout (identical); hygiene/ledger/manifest tests (30 passed). No export or stream of a real emit was run by this review; those results are cited from the commit messages.
