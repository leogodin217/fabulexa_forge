# Sprint Review: format-19-examples

**Date:** 2026-12-11
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

Diff base: `eec3a1a` (merge-base with `revendor-19`). No `src/` change; code under review is
`tools/qa/emit_facts.py`, `tools/qa/readme_sql.py`, their two suites, and a comment/docstring
edit in `tests/recipes/test_example_configs.py`. Tier 2 loaded: `tools/qa/qa_sql.py`,
`profile.py`, `scd2_windows.py`, `label_free.py` import line, `tests/qa/*` siblings.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 2 | No TODO/Future/`pass` in `tools/qa`/`tests/qa`; no inert renames. `check_readme` is reached only by tests and the phase-2 demo (main uses `check_readme_on`); `check_readme_on` and `dataset_columns` are public-named but internal. |
| 2. Consistency / DRY | observations | 3 | Five helpers with one call site; `readme_sql` docstring claims a `qa_sql` import that does not exist; stdout/stderr mismatch for the unreadable message between the two tools. |
| 3. Test names | clean | 0 | Every test in both new suites read name, docstring and body; each asserts what it claims (byte-identity, exit codes 0/1/2/3, line numbers, UTC zone via a `TZ=Asia/Tokyo` subprocess). |
| 4. Test value | observations | 1 | No multiplication or weak assertions (exact values throughout). Fence parsing edge cases (unclosed fence, longer closing fence) are line-covered but not asserted. |
| 5. Coverage | clean | 0 | `emit_facts.py` 99% (line 259), `readme_sql.py` 99% (line 286); both are the `__main__` guard. 147 passed shuffled. Other `tools/qa` files show 0% only because their suites run them as subprocesses; none changed this sprint. |
| 6. Type-ignore density | clean | 0 | Zero `type: ignore` added in the diff. |
| 7. Spec <-> codebase | observations | 2 | Contracts match signatures, docstrings, raises and exit codes. Decisions 14/15 are recorded in the spec. Spec-time miss: sibling `qa_sql` prescribed for a tool that never needs it. |
| 8. Workspace | clean | 0 | `git status --porcelain` empty before review (bundles are gitignored under `docs/examples/*/bundle/`). |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files`: all 8 hooks Passed (ruff, ruff-format, mypy strict, understand-check, yaml/toml/whitespace). |
| 10. Demos | clean | 0 | All four demos exit 0 on both runs; stdout identical between runs (diffed). Phase 4 reports 53 rows, 7 worlds, every row clean. Also ran `tests/recipes` + `test_version_literal_hygiene.py`: 453 passed. |

## Findings

### Gate 1: Dead code

- **1.1** `tools/qa/readme_sql.py:225` `check_readme` is spec-mandated but has no production
  caller: `main` (line 269) opens its own connection and calls `check_readme_on` (line 203).
  Callers are `tests/qa/test_readme_sql.py` and the phase-2 demo only. Not a dead chain (the
  contract names it), but the CLI path and the public function duplicate the connect step.
  Observation.
- **1.2** `tools/qa/readme_sql.py:203` `check_readme_on` and `:154` `dataset_columns` carry
  public names but are internal plumbing (the phase-3 demo also reaches the private
  `_split_fences` and `check_prose_tokens`, a known process note). Observation.

### Gate 2: Consistency / DRY

- **2.1** Helpers with exactly one call site: `readme_sql._one_line` (166),
  `_first_non_blank` (125), `_closes` (119); `emit_facts._type_facts` (96),
  `_type_section` (161). CLAUDE.md Over-Engineering lists "premature helpers called once";
  `_type_facts`/`_type_section` are plausibly readability splits. Observation.
- **2.2** `tools/qa/readme_sql.py:16-18` says the script imports "ONLY duckdb, Python stdlib and
  its stdlib-only sibling `qa_sql`", but the file imports no `qa_sql`. Docstring is wrong.
  Observation.
- **2.3** `readme_sql.py:271` prints the unreadable-input message to stdout;
  `emit_facts.py:250` prints its equivalent to stderr (spec requires stderr for emit_facts only).
  The tools sit side by side in `tools/qa/`. Observation.

### Gate 4: Test value

- **4.1** `_split_fences` has a closing rule (at least as many backticks) and an
  unclosed-fence-to-EOF rule; no test pins either. Behaviour is exercised only incidentally.
  Observation.

### Gate 7: Spec <-> codebase

- **7.1** (7c, spec-time miss) The spec prescribed `qa_sql` as `readme_sql`'s sibling import;
  the implementation correctly does not need it (it never quotes an identifier). Calibrate:
  the spec named a dependency without checking a use. Implementation is better than spec.
  Observation.
- **7.2** `emit_facts.collect_emit_facts` (line 136-138) reads `sidecar` after the `with
  open_emit` block exits. It works (the sidecar is in memory) and tests pass, but relies on
  the sidecar outliving the reader's connection. Observation.

## Recommendation

**APPROVED-WITH-NOTES** — no blockers; 8 observations recorded (gate 1: 2, gate 2: 3, gate 4: 1, gate 7: 2).
Config
boundary: the new tools take every input from CLI arguments or the sidecar; no defaulted
author-config value, no swallowed config error (`ReaderError` and `duckdb.Error`/`OSError`
map to documented exit codes, not silence). No `src/` change, no forge import in
`readme_sql.py` (data-only boundary holds).
