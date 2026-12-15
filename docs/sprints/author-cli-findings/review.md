# Sprint Review: author-cli-findings

**Date:** 2026-12-15
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)
**Diff:** `git diff 9f27864 -- . ':!docs/sprints'` (working tree; Phase 4 uncommitted) plus the untracked `demos/phase_4_cleanup.py`.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | clean | 0 | every new public symbol has a production caller; no scaffolding, TODO, print or type-ignore added |
| 2. Consistency / DRY | observations | 1 | the `<topic>.jsonl` name is built in three places |
| 3. Test names | clean | 0 | names match bodies |
| 4. Test value | observations | 1 | one `len(...) > 0` beside an exact count |
| 5. Coverage (by reading) | observations | 2 | two error paths of `output_target.py` unexercised |
| 6. Type-ignore density | clean | 0 | none added |
| 7. Spec <-> codebase | observations | 4 | CLI hides the undo note; spec out of date on one contract; unlisted doc edits; skill advice |
| 8. Workspace | clean | 0 | only the intended untracked demo |
| 9. Pre-commit | clean | 0 | `pre-commit run --files <diff files>` exit 0 (ruff, format, mypy strict, bundles) |
| 10. Demos (read, not run) | clean | 0 | four demos read; each checks what it prints |

**No blockers.** Tests run (all green): `test_clean_identity`, `test_output_target`, `incremental/test_driver`,
`streaming/test_driver`, `streaming/test_init`, `dimensional/test_init`, `test_cli_init` (266 passed);
`test_cli_export`, `test_cli_stream`, `test_cli_corrupted_bundle`, `exporters/companion`, `test_companion_integration`,
`incremental/test_companion_artifacts`, `test_export_supplements`, `dimensional/test_corrupted_bundle`, `test_query_spec`,
`test_export_dimensional`, `test_version_literal_hygiene` (376 passed); `tests/qa/test_merge_gate.py` (42 passed).

## Delivery check

| Criterion | Deciding test (file:line) | Confirmed |
|---|---|---|
| C1 directories created | `tests/test_cli_export.py:1675` (3 modes x csv/duckdb, `not/there`); `tests/exporters/streaming/test_driver.py:212`; `tests/test_cli_stream.py:299` | yes |
| C2 refuse, name, nothing changes | `tests/test_cli_export.py:1675` (names file/table, bytes equal); `:1714` (csv refused before the compile, compile patched to fail); `tests/exporters/test_output_target.py:178` (case, view), `:217` (not DuckDB), `:366` (lone csv); stream `streaming/test_driver.py:219` (head forbidden) | yes |
| C2b two configs, one `.duckdb` | `test_output_target.py:313` (dimensional+dimensional, dimensional+source). I scripted all nine ordered mode pairs: both succeed, four tables, both re-runs refused, bytes unchanged | yes |
| C3 failed export leaves nothing | full: `test_output_target.py:427` (3 modes x 2 formats x second-table/manifest, author file untouched, re-run works), `:450` (author's empty `.duckdb` kept), `:469` (first config intact); range: `incremental/test_driver.py:939` (duckdb), `:978` (csv) | yes |
| C4 `--next` continues, creates parent | `incremental/test_driver.py:1027` (windows 0 then 1) | yes |
| C5 stdout pure JSON, counts on stderr | `tests/test_cli_stream.py:233` (jsonl/debezium x paced/unpaced); file `:297`; kafka `:1210`; `test_cli_corrupted_bundle.py` | yes |
| C6 live topic only for a kind with rows | `streaming/test_init.py:455`, `:481` (uncommented streams an empty topic), `:497` (all empty raises), `:837` (all collections empty), `tests/test_cli_init.py` (exit 1, no output) | yes |
| C7 Type 2 only when a column can change | `dimensional/test_init.py:622` (supply only), `:643` (constant), `:576` (author-tracked), `:1265`, `:1477` (candidates export on both SCD types) | yes |
| C8 unedited proposal loads and runs | `dimensional/test_init.py:1457`; `streaming/test_init.py:478`, `:684`, `:849`, `:878` (each withheld entry uncommented) | yes |
| C9 computed columns described | `tests/exporters/test_companion_integration.py:407` (README == manifest), `:424` (unit rule), `:449` (author wins, unit stays), `:465`; windows `tests/incremental/test_companion_artifacts.py:442` | yes |
| C10 only predicted files move | scripted compare of the two goldens (below); template paragraph `companion/test_readme.py:1062` | yes (published worlds are the nightly's) |

**C10, goldens by script.** Both JSONs changed in exactly the same cases and files: `init-dimensional`
(dimensional.yaml), `init-streaming` (streaming.yaml), `export-dimensional` (dim_courier.csv, dim_depot.csv, README,
manifest), `export-dimensional-grains` (README, manifest), `drip-dimensional` (README, manifest), `stream-jsonl` and
`stream-debezium` (`engine__pairing.jsonl` removed, nothing else). Every other key of every case equals main's, and no
source, base or stream data file moved: § Predicted moves, row for row. The three published-world rows (six READMEs, three
manifests) cannot be shown by the repo's tests; the nightly decides them.

## Correctness across phases

Read, plus scripts against `tests/_support`:

| Path | State after a failure | Result |
|---|---|---|
| full csv | every file of the run unlinked (entry proved none existed); created directories stay | ok, tested |
| full duckdb, new file | tables dropped, `.duckdb` removed iff run-created and empty, README/manifest put back | ok, tested |
| full duckdb, existing file | only the run's tables dropped; other tables, README, manifest as before; author's empty file kept | ok, tested |
| range duckdb | same as full; `IncrementalRangeTargetExists` still first | ok, tested |
| range csv | staging removed on write/rename failure; after the rename `rmtree(out)` (out is the run's: refused if present at entry) | ok, tested |
| `--next` | never refuses, never undoes; duckdb parent created | as spec |
| file stream | keeps delivered files, as decided; empty topics are created only at the end | as spec, documented |

A run deletes nothing it did not create, except the pre-existing `shutil.rmtree` of a stale sibling `.tmp_<label>` in the
range and `--next` CSV paths (unchanged by this sprint). A zero-byte `.duckdb` is refused ("not a valid DuckDB database file");
DuckDB refuses it for writing too, so no regression. A dangling-link `.duckdb` target is written through, as before.

Mutants, each restored and proved with `cmp`: (1) CSV-range undo list emptied: 2 tests fail. (2) early
`refuse_blocked_directories` removed: 3 tests fail. (3) `created=not lexists(out)` -> `True`: 2 tests fail. All killed.

## Findings

### Gate 2: Consistency / DRY

- **O1** `src/fabulexa_forge/exporters/streaming/driver.py:137`, `:255`, `:363` build `out / f"{topic}.jsonl"` independently.
  The refusal and the writer must agree on this name; one helper would pin it. small, mechanical. observation.

### Gate 4: Test value

- **O2** `tests/test_cli_stream.py:260` `assert len(messages) > 0` sits beside an exact count check, so adds nothing.
  small, mechanical. observation.

### Gate 5: Coverage (read, not measured)

- **O3** `src/fabulexa_forge/exporters/output_target.py:311` (`_read_if_present` raising `ExportRuntimeError` when a README or
  manifest beside a `.duckdb` is unreadable, e.g. a directory) has no test. small, mechanical. observation.
- **O4** The undo-failure note is tested only for csv (`test_output_target.py:291`); the duckdb undo steps (`_drop_tables`,
  `_restore_file`) are never made to fail. small, mechanical. observation.

### Gate 7: Spec <-> codebase

- **O5** `src/fabulexa_forge/exporters/output_target.py:210` adds an undo failure to the body's error with `add_note`, but every
  CLI handler prints `ERROR: {exc}` (`cli.py:405`, `:461`, `:662`, ...), which drops `__notes__`. When an undo fails the author sees
  the original error only, not that files or tables remain; the next run's refusal then names them. The docs say a failed full
  export "leaves nothing of its own". Spec-mandated, so not a blocker, but the note never reaches an author. small to medium,
  not mechanical (a decision: print notes in the handlers, or fold the failure into the message). observation.
- **O6** Spec-time: `refuse_existing_outputs` is specified as `refuse_existing_files(full_export_files(...))`; the code adds
  `refuse_blocked_directories` first (Phase 4's early refusal of a regular file). Better than spec; update the spec text.
  small, mechanical. observation.
- **O7** The diff edits docs the spec does not list: `reader.md`, `writers.md` and others (`query_arrow` -> `query_typed`, true:
  `Emit.query_typed` exists) and `CAPABILITIES.md` (`validate` row C1-C13 and C15-C20, true). `corrupters.md` still says
  `query_arrow` (sprint B's file). small, not mechanical (belongs to whoever owns those files). observation.
- **O8** `.claude/skills/export-config/SKILL.md:415` tells the author to delete "the CSV directory" before a re-run. A CSV
  directory may be shared with another mode (the sprint's own rule), and a `.duckdb` may hold another config's tables; deleting
  either removes more than the run being repeated. The refusal message names the files, which is the better advice. small,
  mechanical. observation.

## Config boundary

No author-configurable value is defaulted, `or`-ed or `.get`-ed in the diff. `_NAMED_IN_REFUSAL = 5` and the refusal wording are
forge's own output. Sidecar values (`TableSpec.rows`, `temporal_class`, `engine_written`) are read, not shadowed. Computed-column
text is forge-authored, mode-definitional per the spec.

## Truth of printed and documented sentences

Checked against behaviour: the refusal messages, the README/SKILL/architecture target-rule paragraphs, the stdout-counts text,
the `init` notes (including `elem__role_name`, which the nhs example uses as a `where`), the two example comments rewritten in
`nhs/dimensional.yaml` and `ride-sharing/dimensional.yaml` (nhs has exactly one `scd: type2`), and the example README commands
(no two write the same path). All true, except the omission in O5 and the advice in O8.

## Files read

All files of the diff were read: source (22), tests (about 28), docs and skill (about 22), `tools/merge_gate.py`, the two goldens
by script (every case, every file). Also read: `output_target.py` in full, `streaming/driver.py`, `incremental/driver.py`
(`export_window`, `_windowed_output_paths`), `companion/artifacts.py`, `companion/dictionary.py` (`resolve_column_doc`,
`_ns_unit_survives`), `config/models.py` (`OrdinalSpec`, `ElapsedSpec`), `writers/duckdb.py` (key DDL),
`tools/run_all_exports.sh`, `tools/qa/determinism.sh`, the four demos, `tests/_support/computed_columns.py`. The long doc
paragraphs that restate one rule (`companion-artifacts.md`, `streaming.md`, `incremental.md`, `CAPABILITIES.md`) were read as a
diff, not in full.

## Re-review of the fixes (O1-O6, O8)

Read the changes to `cli.py`, `output_target.py`, `streaming/driver.py`, `incremental/driver.py`, the three test files, the
architecture doc, the spec, the skill and five example READMEs. Re-ran `test_cli_export`, `test_cli_stream`,
`test_output_target`, `incremental/test_driver`, `streaming/test_driver`: 258 passed. `cmd_corrupt` and `_cmd_corrupt` are
untouched (no `corrupt` line in the `cli.py` diff). No mutants: each new assertion pins its own text.

| Obs | Resolution | Deciding test or evidence |
|---|---|---|
| O1 | RESOLVED | `_topic_file` is the one name rule, used by the refusal and both writers (`streaming/driver.py`); `streaming/test_driver.py:219` |
| O2 | RESOLVED | the `len(messages) > 0` line is gone; exact count at `tests/test_cli_stream.py:260` |
| O3 | RESOLVED | `test_output_target.py` `test_fresh_output_target_refuses_an_unreadable_companion` (README and manifest as a directory) |
| O4 | RESOLVED | `test_output_target.py:312` (duckdb undo failing: note names the tables, README still restored) |
| O5 | RESOLVED | `test_cli_export.py:1765` (csv and duckdb: error line, then one note line naming what was left; stdout empty) |
| O6 | RESOLVED | spec and `companion-artifacts.md:142` now name `refuse_blocked_directories` |
| O7 | OPEN | another session owns `corrupters.md` |
| O8 | RESOLVED | SKILL.md:413-418 and the five READMEs now say to remove the named files or tables, never the whole directory or `.duckdb` |

**O5 checks.** `_print_export_error` prints `ERROR: {exc}` exactly as before, then one line per note; an error with no
`__notes__` prints nothing more (`getattr(..., ())`). The only `add_note` in `src` is the undo-failure one, so no other
exception reaches that print with a note; notes are collapsed to one line. The handler is used by `cmd_export` only: `init`,
`stream`, `corrupt` and the rest print as before. Truth of the note per case: csv names each file the unlink failed on; csv
range names "files in the directory <out>" (`rmtree` failed); duckdb and duckdb range name "tables in <out> (<names>)" and, for
a README or manifest that could not be put back, "its own version of <path>", which is what the run wrote there. Tested for
csv and duckdb full exports only; the range cases rest on reading.

### New findings

- **N1** `src/fabulexa_forge/exporters/output_target.py:~265` (small, observation, mechanical): the duckdb step covers both the
  table drop and the removal of the run-created empty file. If only that `unlink` fails, the note says it "may have left tables in
  <out>" although the file is empty; the appended failure text names the real cause, so it misleads little.
- **N2** (small, observation, mechanical): the csv-range and duckdb-range notes have no test.

## Recommendation

**APPROVED-WITH-NOTES.** No blockers. O7 stays open (not this sprint's file); N1 and N2 are new, small.

## Dispositions

- O1 to O6 and O8: fixed in Phase 4's commit.
- O7 (small): `corrupters.md` and `reader.md`'s corrupters row name `Emit.query_arrow`, which no longer exists. Those passages
  belong to S4 sprint B, which is changing them; passed to control.
- N1 (small): will not fix. The undo failed, the note says "may have left", and its text names the real cause.
- N2 (small): will not fix. Both ranges raise the note through `undo_on_failure`, which the full-export tests decide for both formats.
