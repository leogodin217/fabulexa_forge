# Review: qa-hygiene

Whole-diff review by a fresh reviewer: APPROVED, no blocker. Phase reviews: three, all approved, no fix cycle.

## Observations, all left as they are

| Observation | Why it stays |
|---|---|
| The fence rule of `tools/qa/readme_sql.py` and of `exporters/companion/readme.py` differ on rare input: a fence indented four or more spaces, a line holding U+2028 | The tool may not import the package; no committed page has either |
| `_indent` and `_markdown_lines` in `companion/readme.py` have one caller each | Each holds a documented Markdown rule |
| No test exports a membership-grain fact over a doubled record | The corrupt-config skill states it; the code decides it: `owner_selected_sql` narrows, never joins |

## Delivery check

| Criterion | Decided by |
|---|---|
| 1. a wrong printed digit is a finding with row, column, both values | `tests/qa/test_readme_sql.py`: `test_same_value`, `test_result_difference`, `test_a_wrong_result_is_a_finding_on_its_caption` |
| 2. every published query states its answer, refused in CI without a bundle | `tests/recipes/test_example_configs.py`: R8 over every world, and its three negative tests |
| 3. the matrix compares the corrupted results | `tests/qa/test_merge_gate.py`: `test_a_corrupt_row_compares_the_corrupted_results`, `test_a_wrong_corrupted_result_makes_the_corrupt_row_not_clean` |
| 4. all 25 results pass on real exports | `evidence.md`, by hand; each matrix run repeats it |
| 5. an open fence hides no later section; no published README moves | `tests/exporters/companion/test_readme.py`; `evidence.md` for the published texts |
| 6. `docs/qa/merge-gate/` from one run of today's tools | The run of 2026-12-16 after `typoed-references`: 53 of 53 rows clean; `domain-reading.md`'s opening names what moved each of the 12 moved profiles |
