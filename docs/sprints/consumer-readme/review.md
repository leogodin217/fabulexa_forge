# Sprint Review: consumer-readme

**Date:** 2026-12-16
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)
**Diff:** `git diff a159e350` (working tree) plus untracked `docs/sprints/consumer-readme/demos/phase_4_cleanup.py`
**Tier:** standard. Not run (by instruction): coverage, whole suite, `make check`, demos. Pre-commit run once on the four files of the uncommitted phase 4: all hooks passed (mypy strict included). Probes under `/home/leo/.cache/consumer-readme-p3/review/`: a source `--next` CSV export, a DuckDB range, and hostile text through `rendered_readme`.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 2 | `FORGE_TEXT` read only by a test; stale `event_log` words in three tests |
| 2. Consistency / DRY | observations | 1 | literals that duplicate constants |
| 3. Test names | clean | 0 | names match bodies in every file read |
| 4. Test value | observations | 3 | windowed READMEs of dimensional and source never read end to end; determinism same-process; word rule skips `title` |
| 5. Coverage | not run | - | by instruction |
| 6. Type-ignore density | clean | 0 | none added |
| 7. Spec and codebase | observations | 5 | mode sentences vs the contract's docstring; anchors; raw Markdown; "first table" sentence; `.test_durations` |
| 8. Workspace | clean | 0 | `phase_4_cleanup.py` is untracked: the approved phase 4, not yet committed |
| 9. Pre-commit | clean | 0 | four phase 4 files only |
| 10. Demos | not run | - | by instruction |

Config boundary: no defaulted author value, no swallowed config error in the diff. `TableReport.shape` and `upsert_key` have no defaults; `QuerySpec.shape` has none. `selects_rows`, `source_shape` and `dimensional_shape` read the plan, not literals.

Sprint decisions 1-15: followed. 11 (history `value`), 12 (`lists`), 13 (range from the end, no replay line), 14 (partial marks, "joins a or points at b") and 15 (log `selected` when any source is) are in the code and pinned by a test. No disagreement.

Leftovers: no `event_log` flag, no packaged template, no `importlib` template loader, no packaging entry (`pyproject.toml` has only the schema `force-include`). `docs/architecture/companion-artifacts.md:208` still links `companion/templates/`: named for the fold in the spec.

## Findings

### Blockers

None.

### Gate 1: Dead code

- **O1 (small)** `src/fabulexa_forge/exporters/companion/reading_guide.py:252` `FORGE_TEXT`. Only reference outside its definition: `tests/exporters/companion/test_wording.py:390`. It is a hand-kept second list of every constant, and `test_every_text_of_the_reading_guide_is_under_the_guard` (`test_wording.py:366`) already reads the module's own strings with `_module_texts(reading_guide)`. Failing input: add a constant and forget the tuple: the test names it, so the tuple does no work the test cannot do. Fix: the spec requires the name (Contracts), so either accept, or have the guard read `_module_texts` and delete the tuple and `_quote_placeholders`' second use. Spec-time miss: the contract prescribed a production symbol for a test.
- **O2 (small)** Stale `event_log` words after the flag went: `tests/incremental/test_driver.py:2345` (docstring: "forwards `author_table_description` and `event_log` verbatim"; it now forwards `shape`), `tests/exporters/dimensional/test_provenance.py:549` and `tests/exporters/source/test_provenance.py:327` (section header "author_table_description / event_log"). Fix: reword the three; no behaviour moves.

### Gate 2: Consistency / DRY

- **O3 (small)** `reading_guide.py:168` writes `` `dim_date` `` and `:202` writes `_export_meta` and `_export_windows` as literals. `DATE_DIMENSION_TABLE_NAME` (`date_dimension.py`) and the writer's bookkeeping names (`writers/duckdb.py:100,108`) are the sources. Failing input: rename either constant; the README names a table the file lacks and no test fails (`_assert_names_are_in_the_dataset` reads full exports only; the windowed tests compare the text with itself). Fix: format the calendar name from the constant, and add one assertion that a `--next` DuckDB file holds the two tables the note names.

### Gate 4: Test value

- **O4 (small)** Windowed READMEs are read end to end for base only (`tests/incremental/test_companion_artifacts.py`, `test_next_readme_tells_what_the_target_holds_so_far`, `test_range_readme_tells_of_its_own_period`). The dimensional and source upsert, append and change-log delivery lines are pinned on reports and on pure text, not on a real `--next` CSV or range. I ran a source `--next` CSV and a DuckDB range by hand and the lines were right; no test holds that. Fix: one parametrised case over the spanning emit, source and dimensional, asserting the delivery line of one append, one replace and one upsert table.
- **O5 (small)** `tests/exporters/companion/test_readme.py:353` `test_two_renders_are_byte_identical` renders twice in one process, so a set-ordered text would pass. Only the phase 4 demo varies the hash seed. Fix: render in two subprocesses under different `PYTHONHASHSEED`, or accept the demo as the check.
- **O6 (small)** `tests/recipes/test_example_configs.py:385` `check_readme_prose` reads `description` and `descriptions` keys and the overlays, not `title`, which is the README's first line. Failing input: `title: "Simulated shop: data warehouse"` in a published config passes R7. Fix: add `title` to the texts read, with a negative case.

### Gate 7: Spec and codebase

- **O7 (small)** `reading_guide.py:103-119`, `how_to_read` docstring (`:511-515`) says the text "names no form and no column the export does not hold". The mode sentence does both. Failing input: a dimensional config of one `dim` table and no references prints "Fact tables record what happened ... A column marked "joins" holds the key ...": no fact table, no "joins" mark in that README. `test_how_to_read_explains_the_one_form_present` pins this wording. The doc gives the sentences verbatim, so this is the doc's, reported as the spec asks. Fix: weaken the docstring to "no form paragraph", or word the opening per forms present (a doc change first).
- **O8 (small)** `readme.py:312` links `#{table.name.lower()}`. Table names are accepted as `Dim_A` and `dim_a` together (`ExportConfig` loads), and as `_a_` / `__a__`. Failing input: tables `Dim_A`, `dim_a`: both index rows link `#dim_a`; a renderer numbers the second heading `dim_a-1`, so its row opens the first table. `### __a__` renders as bold `a`, so its link `#__a__` finds nothing. Fix: refuse names that differ only in case at load time, or accept and say so; for `_..._` accept.
- **O9 (small)** `readme.py:331-339` and `:259-265`: a table description (author's or the emit's) and the emit's narrative (the overview when no overlay has one) are carried raw. Column descriptions are protected by `_one_line`; these are not. Failing input: `author_table_description: "Intro\n```\nunclosed"` on a table: the fence swallows every later column of the README (probe output: the fence lines print as written). A `# Heading` line inside the narrative adds a heading. Fix: accept (the test `test_a_table_description_is_a_block_of_its_own` wants paragraphs kept), or refuse a fence in a description at load time.
- **O10 (small)** `reading_guide.py:405-421` names the first history dimension with both bounds in "Pick one version". Failing input: `dim_b` (`since`, `until`) and `dim_c` (`valid_from`, `valid_to`): the text gives `dim_b.until` and `dim_b.since` only; a reader of `dim_c` is told another table's columns. `test_history_paragraph_names_the_first_dimension_with_both_bounds` pins it; the doc says "first". Fix: leave, or say "for example".
- **O11 (trivial)** `.test_durations:4064-4065` lists `test_load_mode_template_falls_back_when_package_data_unreadable[...]`, deleted with the loader. CI weights by it; a stale line is harmless. Fix: `make test-durations` at the next regeneration.

## Recommendation

**APPROVED-WITH-NOTES.** No blockers; eleven observations, all small or trivial. Not run, by instruction: coverage, the suite, demos, mutants.

## Files read

src (all 18 changed files of the diff, in full or by full diff): `exporters/companion/{reading_guide,readme,dictionary,artifacts,manifest}.py`, `exporters/query_spec.py`, `exporters/{dimensional,source}/shapes.py`, `exporters/dimensional/{engine,journey}.py`, `exporters/source/{engine,references}.py`, `exporters/base/{plan,engine}.py`, `exporters/date_dimension.py`, `exporters/supplements.py`, `incremental/driver.py`, `reader/documentation.py`; the three deleted templates by stat.
tools: `tools/merge_gate.py`.
tests read in full: `companion/{test_reading_guide,test_column_line,test_wording}.py`, `exporters/test_consumer_readme.py`, `tests/_support/{word_guard,table_shapes,computed_columns}.py`, `tests/qa/test_merge_gate.py` (diff), `tests/recipes/test_example_configs.py` (diff). Read in part (names, headers and the cases I judged risky): `companion/test_readme.py`, `dimensional/test_shapes.py`, `source/test_shapes.py`. Read by diff only: the remaining 23 of the 35 changed test files, both golden JSONs (hash lines) among them.
docs: all five `README-overview.md`, the nhs/saas-billing/security-logs overlay diffs, the config diffs, `docs/migrations/titles-references-and-readme.md`, `.claude/skills/export-config/SKILL.md` (diff), `docs/architecture/pending/consumer-voice-readme.md` (diff and § 2), the spec. Demos 1-3 not read.

## Resolution (s7b-impl-c, 2026-12-16)

- **Fixed in the cleanup commit, re-reviewed and approved:** O1 (`FORGE_TEXT` deleted; the guard reads the module's own strings), O2, O3, O4,
  O5, O6, O7 (docstrings only), and the delivery check's gaps: a zoned, minute-grain coverage line through an export, and the delivery
  lines of a real `--next` CSV.
- **For control's ruling, since each changes what a consumer reads or what loads:** O7's wording, O8, O9, O10. Proposed: will not fix O7's
  wording, O8 and O10; O9 (an unclosed fence in a table description) medium, with the next sprint that touches the README.
- **Left:** O11, until `make test-durations` next runs. The delivery check's third gap (only exit 0 is compared for claim 32): will not fix.
