# Sprint Review: format-20-examples

**Date:** 2026-12-22
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)
**Diff:** `0d7aa9dc..e793b10d`

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | clean | 0 | No new TODO/Future/pass or inert alias; `_role_candidates` and `_role_name_domain` have production callers. |
| 2. Consistency / DRY | observations | 2 | Role column constants restate `reader/conformance.py`; two identical test builders. |
| 3. Test names | clean | 0 | New and changed tests read against their names and docstrings. |
| 4. Test value | clean | 0 | Exact-value assertions; deciding tests listed below. No `Mutant:` line added. |
| 5. Coverage | observations | 1 | 485 targeted tests pass; predicate_values 94%, init 98%, reading_guide 98%. |
| 6. Type-ignore density | clean | 0 | None added. |
| 7. Spec and codebase | observations | 5 | Contracts match; items below. |
| 8. Workspace | clean | 0 | Clean before this file was written. |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` passed every hook. |
| 10. Demos | clean | 0 | none (standard tier) |

## Deciding tests

| Check | Deciding test | Wrong result it catches |
|---|---|---|
| Role-name domain on a roles collection | `test_predicate_checks.py` `_DOMAIN_COLUMNS` `role`, `role-output`; `test_message_names_values_and_close_match` | A misspelt role accepted; a role of the other collection accepted; wrong message |
| Each name once; decision bindings | `test_role_name_domain_lists_a_name_two_lifecycles_declare_once`, `test_misspelt_binding_role_refused_with_close_match` | Repeated names; bindings without a domain |
| Refusal in every mode and in a corrupt `where` | `test_predicate_modes.py` `test_misspelt_role_refused_in_every_mode`, `..._in_a_corrupt_where`, `test_declared_role_no_row_holds_selects_an_empty_unit` | A silently empty table; a declared role with no rows refused |
| `init` role candidates | `test_init.py` `test_one_role_candidate_per_declared_dimension_role`, `test_uncommented_role_candidates_load_and_multiply_no_row` | Fact-kind role proposed, missing `elem__lifecycle`, unloadable or fanning candidate |
| README "leaves some records out" line | `test_a_selecting_table_the_author_describes_leaves_the_line_out`, `test_a_table_that_selects_rows_says_so` | Line printed on a described table, or lost on an undescribed one |
| Null key under `json_keys.keep` | `test_keep_carries_a_null_key_of_a_decision_context` | Null key dropped or rewritten |
| Page queries | `tests/recipes/test_page_queries.py` | A printed query that fails or returns another result, clean or corrupted |

The DuckDB 1.3 `ASOF` claim has no test; checked by hand here (1.3.2 returns `w001` across a later NULL row).

## Findings

### Gate 2: Consistency / DRY

- **2.1 (observation)** `src/fabulexa_forge/predicate_values.py:53-59` adds `ELEM_LIFECYCLE_COLUMN`, `ELEM_ROLE_NAME_COLUMN` and `_DECISION_BINDINGS`. `src/fabulexa_forge/reader/conformance.py:236-245` already exports the same three values (`PS_ROLE_LIFECYCLE_COLUMN`, `PS_ROLE_NAME_COLUMN`, `PS_DECISION_BINDINGS`), and the corrupter oracles import them.
- **2.2 (observation)** `tests/exporters/test_predicate_checks.py` `_one_state` and `tests/exporters/dimensional/test_init.py` `_role_lifecycle` have the same body.

### Gate 5: Coverage

- **5.1 (observation)** `predicate_values.py:545`, the "None on any other table" branch of `_role_name_domain` (stated in the spec's contract), is not run by the targeted tests.

### Gate 7: Spec and codebase

- **7.1 (observation)** Two lifecycles sharing a role name give two candidates both named `<role>_id` (`exporters/dimensional/init.py`, `_role_candidates`), as the spec prescribes. Uncommenting both is refused at load (`config/models.py:1207`), and the candidate comment does not say to rename one. The test uncomments one lifecycle at a time. The same happens, without `elem__lifecycle`, when two lifecycles use one name in `roles__bound` and `roles__output`.
- **7.2 (observation)** A role candidate is bound by role, not by run. A record that binds the same role again (a second run) still repeats its row. `docs/architecture/dimensional.md` § Edge candidates says the bound edge "does not repeat a record bound to several"; neither it nor the candidate comment mentions reruns, and the fixture has one run per record.
- **7.3 (observation)** `docs/architecture/companion-artifacts.md` § Table shapes now says both that the change log states that records are left out when any source is filtered, "otherwise it would hide that records are missing", and that the line is left out where the author describes the table. A described change log with one filtered source now does what the first sentence warns about. The published `versions` log has no description and keeps the line; the other published selecting tables have descriptions that name their records.
- **7.4 (observation)** Spec phase 3 lists "every printed result, name and description that quotes a person or product" for retail and ride-sharing-marketplace. No such edit is in the diff and the notes do not say why. `matrix.md` `readme=PASS` covers the printed results only; names quoted in prose or YAML comments have no check. Not verified here (no real-emit run).
- **7.5 (observation)** The per-check counts in `docs/examples/security-logs/corrupt.yaml` (C6 101 through C23 4405, 12,370 with none) have no deciding test or committed artifact; `matrix.md` confirms only the total, 57,409. Not verified here (no real-emit run).

### Judgements asked for

- **Value-text override not built:** right. It is a new author config key in two modes, outside the spec's Scope and larger than a "small finding". It stays filed.
- **Cascade files** (`stream.yaml` comment, `README-overview.md`): the spec excludes them, but the allowed-moves file records the added item. No finding.
- **Times and peaks still naming `4a284c048`:** deliberately left to the performance plan. No finding.
- **Data files:** the diff changes no config table, column, key or row in `docs/examples/`.

## Recommendation

**APPROVED-WITH-NOTES**: no blockers, 8 observations.
