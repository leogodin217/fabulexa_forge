# Sprint Review: security-logs-and-saas-billing

**Date:** 2026-12-07
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

Diff reviewed: `git diff 0f99456..HEAD` (commits f25ed52, 06431c3, e9992c9, e858442).
Tier 1 (CLAUDE.md, spec.md, changed files, their tests) and tier 2 (sibling
`tools/qa/*.py`, `exporters/dimensional/`, `tests/qa/`, `tests/exporters/dimensional/`)
loaded. Sprint notes for the three phase commits read.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 1 | No scaffolding/TODO/pass; every sprint-added src symbol has a production caller; one 2-element constant used once |
| 2. Consistency / DRY | observations | 2 open, 1 fixed | `init` active-edge strings duplicate the candidate strings; `label_free` quotes identifiers unescaped where `scd2_windows` has `_quote`; single-call helpers |
| 3. Test names | clean | 0 | Names match bodies; the spec's named tests all exist and assert what they claim |
| 4. Test value | observations | 2 | Three plant-a-defect tests are near-identical; real-emit mutant evidence not re-runnable here |
| 5. Coverage | observations | 2 | init.py 99% (line 280 now uncovered); tools/qa invisible to coverage |
| 6. Type-ignore density | clean | 0 | 0 `type: ignore` added |
| 7. Spec <-> codebase | observations | 3 open, 1 fixed | Contracts match; 3 orchestrator-recorded deviations judged; spec-time misses |
| 8. Workspace | clean | 0 | `git status --porcelain` empty before and after the demo runs |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0, all 8 hooks passed |
| 10. Demos | clean | 0 | All three demos exit 0 and are byte-identical across two runs |

No blockers.

## Findings

### Gate 1: Dead code

- **1.1 (observation)** `tools/qa/label_free.py:_TEXT_TYPES` is a two-element tuple
  constant used once, as a bound SQL parameter in `text_columns`. Inline it, per the
  "1- or 2-element constants used once" rule.
- Checked and clean: no `# Future:` / `# TODO:` / bare `pass` in `src/`; the only
  sprint-added src symbol, `_active_fact_edges` (init.py), is called by
  `_records_stub`, which is reached from `generate_init_config`; no inert renames in
  the diff.

### Gate 2: Consistency / DRY

- **2.1 (observation)** `src/fabulexa_forge/exporters/dimensional/init.py:_active_fact_edges`
  spells the fk entry `{name: <p>_id, fk: {to: ..., via: reference, path: [...]}}`
  and the `{name: <p>_id, correlation: ...}` entry as f-strings that duplicate the
  ones in `_reference_candidates` (L262-278). The two will drift if the candidate
  shape changes. The spec said "the same entries"; a shared entry builder would
  make that true by construction.
- **2.2 (FIXED; deciding test `tests/qa/test_label_free.py:334`, `test_column_name_with_a_quote_is_scanned`)** `tools/qa/label_free.py:column_hits` interpolates
  `"{column}"` / `"{table}"` into SQL with no escaping, while the sibling
  `tools/qa/scd2_windows.py` quotes identifiers through `_quote`. The values come from
  `duckdb_columns()` of the dataset under test, so it is not an injection path, but
  a column name containing `"` would break the query and exit 3 as "target could
  not be read".
- **2.3 (observation)** Helpers called from one site: `label_free.py` `scan_target`,
  `text_columns`, `column_hits`, `file_hits`; `scd2_windows.py` `_window_bound`,
  `_type2_table`, `unchecked_reason`. Sibling scripts (`zero_rows.load_allowlist`)
  decompose the same way and the scripts are standalone by design, so recorded, not
  blocking. Per-script `ungated` / `_ungated` / `UNGATED_EXIT` duplication across
  `tools/qa` is deliberate (data-only scripts import nothing from each other) and not
  flagged.

### Gate 4: Test value

- **4.1 (observation)** `tests/qa/test_scd2_windows.py`: `test_planted_overlap_fails`,
  `test_inverted_window_fails` and `test_two_open_versions_fail` repeat the same
  skeleton (plant one UPDATE on p001's first version, run, assert exit 1 plus one
  count). They differ in their UPDATE statement and the asserted key, so they are
  a parametrization candidate, but the assertions differ enough that the group is
  borderline.
- **4.2 (observation)** The spec's mutants (init `_active_fact_edges` returning no
  active lines; `label_free` without the JSON-quoted match) were not re-run: a mutant
  edit of tracked `src/` or `tools/` is outside this review's write scope. The
  deciding tests (`test_unedited_proposal_facts_join_their_dimensions`,
  `test_json_context_state_is_a_hit`) assert exact values (0 orphans per edge,
  the exact `hits` list), so they should kill those mutants by inspection.
- No `len(x) > 0`, `is not None`-only or chained-`==` assertions were added.

### Gate 5: Coverage

Commands: `uv run pytest tests/exporters/dimensional/test_init.py tests/test_cli_init.py
--cov=src/fabulexa_forge/exporters/dimensional --cov-report=term-missing -q` (80 passed);
`uv run pytest tests/qa -q --cov=tools/qa` (47 passed).

- **5.1 (observation)** `init.py` is at 99%; the one missed line is 280
  (`lines.append(_candidate_line(*correlation))`, the fixed-reference-to-a-fact-role
  candidate branch in `_reference_candidates`). The sprint rewrote
  `test_fixed_reference_to_a_fact_offers_a_correlation_candidate` into an
  active-correlation test, so nothing now reaches this branch (reachable by a tracked
  fixed reference to a fact-role type, or one into a fact-role engine kind). Add a
  case to `write_edges_emit`.
- **5.2 (observation)** Coverage cannot see `tools/qa/*.py`: the tests run them as
  subprocesses and coverage reports `No data was collected` (0% on all five
  scripts, sibling scripts included). Untested paths found by reading:
  `scd2_windows.py` the "no valid_from window column" `ValueError`, the empty
  entity key and absent-column branches of `unchecked_reason`, the sentinel
  (non-NULL) open convention; `label_free.py` the unreadable-dataset exit 3 and a
  non-JSON stream line.
- Not-new-file check: `label_free.py` and `test_*` are new; their behavior is
  covered by subprocess tests for every exit code except those listed in 5.2.

### Gate 7: Spec <-> codebase

Contracts: `Type2Table`, `load_type2_tables`, `check_table`, `main`, `_active_fact_edges`,
`load_labels`, `scan_dataset`, `scan_stream`, `main` match the spec's signatures and
types. The config boundary holds: `scd2_windows` and `label_free` read every
declaration from the config / labels file and refuse (exit 3) rather than infer; `init`
only proposes. The `windows.get("valid_to")` / `window.get("as")` reads in
`scd2_windows.py` are optionality of declared fields, not an invented value.

Phase deviations recorded by the orchestrator:

- **(a) security-logs `stream.yaml` omits the spec's bindings: FINE.** `StreamConfig`
  has one `content`; bindings are a collection and cannot ride beside the
  state-changes topics. The header states this and where bindings live
  (`event_entities`). This is a spec-time miss (7c): the spec asked for something
  the model cannot express. Observation 7.1.
- **(b) `scan_stream` extended to the JSON-quoted match: FINE (implementation better
  than spec text).** Decision 5 and the dataset contract say JSON-quoted; the spec's
  `scan_stream` Contract wording said only "string leaf or object key equals". The
  code applies one rule to both targets (`string_hits`), the docstring says so, and
  `test_stream_json_text_leaf_is_a_hit` pins it. Spec text should be updated.
  Observation 7.2.
- **(c) ride-sharing scd2 real-emit check ran on a scratch copy of the skill-test
  config with `dim_driver` Type 2: OBSERVATION, not a blocker.** The committed
  `docs/sprints/authoring-surface/skill-test/config.yaml` declares `scd: type1` for
  its tables, so the spec's Decision 9 premise ("the 1,140-row `dim_driver`, the
  finding's own case, checked by the new gate") does not hold for the committed
  file. The gate code path was exercised, but on a config nobody ships. Spec-time
  miss: the premise was not verified against the file. Observation 7.3.
- **7.4 (FIXED; deciding test `tests/qa/test_scd2_windows.py:317`, `test_malformed_type2_declaration_is_ungated`)** Config robustness: `load_type2_tables` indexes
  `dimensional["tables"]`, `decl["columns"]`, `decl["key"]`, `column["name"]` and
  `window["bound"]` directly. A config the exporter would have rejected raises
  `KeyError`, which `main` does not catch (it catches `OSError`, `YAMLError`,
  `ValueError`), so the script dies with a traceback and exit 1, which the
  harness reads as a data defect rather than UNGATED (3). Narrow in practice
  (configs are validated by the exporter first), but it contradicts the script's
  own "cannot check is exit 3" posture.

Pack content checked against the spec's "What each file says":
- `labels.yaml`: 22 tokens (11 lifecycle names, 11 approach-only states), `external`
  dropped and the collision named with its columns in the header, as the spec
  allowed.
- `source.yaml` / demo: today's source projects `prop__lifecycle`, `prop__run`,
  `prop__context`; the new one projects none (demo (c) asserts it).
- `stream.yaml`: domain stream names, no lifecycle, run, context or `host_role`;
  header with counts and a list of what is not streamed and why.
- `corrupt.yaml` loads; the demo prints its 21 operations.
- saas-billing: all twelve known names plus `custom_tier` kept, header mapping table
  with verdict and census count per name, `Renamed: none. Dropped: none.`;
  `custom_tier.csv` header equals the supplement's declared columns;
  `expected-empty.yaml` is `dimensional: {}` with a census-based header (Decision 7).
- parent-child: `base.yaml` has no `exclude`, no `rebase:`, header explains raw
  sim-time BIGINT and the engine kinds; `expected-empty.yaml` lists
  `engine__decision` and `engine__pairing`; the header correctly notes base ships no
  membership tables.

### Gate 9 and 10 evidence

- `pre-commit run --all-files`: exit 0 (trailing whitespace, EOF, yaml, toml, ruff
  x2, mypy strict, understand bundles all Passed).
- Demos run twice with `timeout 300 uv run python`; outputs diffed under
  `/tmp/claude-1000/s/212579968313/scratchpad/review/` (`phase_*.1.out` vs
  `phase_*.2.out`): identical for all three, each ends `SUCCESS`.

### Re-review after cleanup (7.4, 2.2)

- **2.2 closed.** `label_free.py` now builds its SQL through a local `_quote`
  (doubling `"`); the new test creates a table `a"b` with a column `say "hi"` and
  asserts the exact hit (exit 1) and a clean twin (exit 0). The local `_quote`
  duplicates `scd2_windows._quote`, which is deliberate for data-only scripts
  (same stance as `ungated`); not a new finding.
- **7.4 closed.** `scd2_windows.py` validates `dimensional.tables`, `name`, `columns`,
  column `name`, `scd_window`/`bound` and `key` through one `_field` helper and raises
  `ValueError`, which `main` already turns into exit 3 with the missing key named. The
  test removes `key` and asserts exit 3, `gated: false` and "missing `key`".
- No new blockers. `pre-commit run --files` on the four changed files: exit 0
  (ruff, ruff format, mypy passed; yaml/toml/bundles skipped, no files).

## Recommendation

**APPROVED-WITH-NOTES** — no blockers; 10 open observations (1.1, 2.1, 2.3, 4.1-4.2,
5.1-5.2, 7.1-7.3); 2.2 and 7.4 fixed. Fix-vs-accept is the user's call.
