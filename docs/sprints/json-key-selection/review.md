# Sprint Review: json-key-selection (S6)

**Date:** 2026-12-16
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)
**Diff:** `git diff 24c07968` plus the three uncommitted files (`_arrow_cells.py`, `writers/csv.py`, `tests/test_arrow_cells.py`)
**Owner overrides applied:** no coverage run, no demo runs, no whole suite, no `make check`, no real emit. `pre-commit run --all-files` run once.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 3 | A redundant `OBJECT` guard in the unseen-key query; an untested `RecursionError` branch; one-use helpers |
| 2. Consistency / DRY | observations | 2 | The five-site `render_json_keys_expr(...keep, round or {}...)` call; three copies of the source-type gate table (pre-existing) |
| 3. Test names | clean | 0 | Every cited test opened; each does what its name says |
| 4. Test value | observations | 4 | Claim 10's manifest spelling has no direct assertion; two mutants survive; parse and non-VARCHAR refusals are asserted in several layers |
| 5. Coverage | not run | - | Owner override |
| 6. Type-ignore density | clean | 0 | The diff adds no `# type: ignore` |
| 7. Spec - codebase | observations | 5 | `CAPABILITIES.md` still says `json_precision` (deliberate, spec line 566); old sprint demos call a changed signature; stale `.test_durations` ids; "leaf map" wording; a false message for a 4,300-digit integer |
| 8. Workspace | clean | 0 | Only the three sprint files are modified; nothing untracked |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0, every hook Passed |
| 10. Demos | not run | - | Owner override |

No blocker. The claim-18 time is measured at the sprint end, not here.

## What was read

Read in full, as diffs against `24c07968`: every changed file under `src/` (`_sql.py`, `_arrow_cells.py`, `config/models.py`, `errors.py`, `notices.py`, `reader/emit.py`, `derivations/{properties,row_state_events,tape_end,versioned_intervals}.py`, `exporters/json_keys.py`, `exporters/query_spec.py`, `exporters/{source,base,dimensional,streaming,companion}/*`, `playback/*`, `writers/csv.py`), `tools/qa/label_free.py`, `.claude/skills/export-config/SKILL.md`, `docs/examples/{security-logs,saas-billing}/*`, `docs/recipes/README.md`, `examples/recipes/source/source-json-keys/*`.

Tests read in full: `tests/_support/json_keys_twin.py`, `tests/exporters/test_json_keys_{twin,modes,notice}.py`, `tests/incremental/test_json_keys_drip.py`, `tests/derivations/test_kept_change_instants.py`, `tests/exporters/companion/test_json_keys_docs.py`, `tests/config/test_json_keys.py`, the `tests/test_sql.py` diff, the `tests/writers/test_csv.py`, `tests/test_arrow_cells.py`, `tests/compare/test_typed_columns.py`, `tests/reader/test_open_emit.py` and `tests/recipes/*` diffs, `tests/qa/test_label_free.py` (the new tests and `test_context_passes_only_when_published_by_key`).

Read by name and by grep only (mechanical `json_precision` -> `json_keys` respells, the `kept_keys={}` argument added to fold call sites): `tests/exporters/{source,base,streaming,dimensional}/test_*` respells, `tests/derivations/test_*` one-line edits, `tests/config/test_models.py` (diff read), `tests/config/test_stream_config.py`, `tests/exporters/{base,source}/_*_{emits,fixtures}.py`, `tests/integration/golden/*` (hash diff only), `docs/sprints/json-key-selection/demos/*` (not in the reading list).

Scratch probes (no repo file touched): `published_json_text` and `kept_json_text` on escapes, surrogates, duplicate keys, deep nesting, exponents, whitespace, BOM, empty and invalid text; DuckDB 1.3.2 `json_keys` on escaped, non-ASCII and non-object text.

## Delivery table

| Claim | Deciding test (opened) | Result |
|---|---|---|
| 1 | `tests/test_sql.py:1360` `test_keep_shows_the_named_members_in_source_order` (source order, `{}`, repeated kept key, one fixed punctuation); `tests/exporters/test_json_keys_modes.py:164` `test_every_place_shows_the_same_text` (`s6` NULL stays NULL, `s4`/`s5` give `{}`) | decided |
| 2 | `tests/test_sql.py:1360` (ids `number-as-written`, `nested-values-whole`, `escaped-name-matched-decoded-printed-as-written`, `kept-key-twice`) | decided |
| 3 | `tests/exporters/test_json_keys_twin.py:102` `test_twins_export_alike_under_keep` (source, base, dimensional, kind and membership streams, whole files); `:317` `test_no_hidden_write_shows_under_keep` (log, type 2, stream, clean and marked) | decided |
| 4 | `test_json_keys_twin.py:317` (`log_rows` asserts `id` 1..n, `stream_rows` asserts `seq` 1..n, rows equal the hand-written `_LOG` / `_STREAM` / `_VERSIONS`); `:365` `test_each_hidden_write_shows_without_keep` (the same writes are rows without `keep`) | decided |
| 5 | `test_json_keys_twin.py:387` `test_shared_instant_lists_the_payload_only_without_keep` (d1 at 30: `_LOG` row has `port` only; `ROUND_ALONE` has both) | decided |
| 6 | `test_json_keys_twin.py:317` (bundle `clean` d1's last write 88; bundle `cells` d1 differs from `history` only in `stage`); `tests/derivations/test_kept_change_instants.py:193` `test_tape_end_compares_kept_text` | decided |
| 7 | `test_json_keys_twin.py:317` (d1 at 78, 25.7 to 25.9 under `round bytes 0`: `_LOG` `[26, 26]`, `_STREAM` `u`, `_VERSIONS` row) | decided |
| 8 | `test_json_keys_twin.py:508` `test_versions_compare_what_every_reader_shows`; `:527`; `:631` `test_scd2_kept_keys_by_reader` | decided |
| 9 | `tests/test_sql.py:1310` `test_round_alone_replaces_the_number_and_no_other_byte`; `:1483` `test_rounding_error_shows_its_key_and_value_only` (`keep` None); `tests/exporters/source/test_value_election_events.py:296`; `tests/config/test_json_keys.py:196` `test_json_precision_is_an_unknown_key` | decided |
| 10 | `tests/derivations/test_fold_sql_golden.py:127` `test_fold_texts_match_golden` (fold SQL unchanged; only `kept_keys={}` added to the call); `tests/integration/test_clean_identity.py:504` `test_every_case_matches_its_golden` (data files and README hashes unchanged, `dimensional-manifest.json` hash moved) | **partial**: no test asserts that the manifest's only change is `"json_keys": null` for `"json_precision": null`; the golden shows the manifest hash moved, not how |
| 11 | `test_json_keys_modes.py:164` (13 places, two elections) | decided |
| 12 (errors) | `tests/test_sql.py:1408`, `:1423` (`__cause__` and `__context__` None), `:1434`, `:1483`; `test_json_keys_modes.py:177` `test_refused_cell_is_written_nowhere_under_keep` (all five modes) | decided |
| 12 (the check) | `tests/exporters/test_json_keys_notice.py:315` `test_check_passes_over_cells_that_are_not_objects` | decided |
| 13 | `test_json_keys_notice.py:129`, `:159`, `:184`, `:211` (key only in `history` is seen), `:225`, `:236` (every window), `:262` | decided |
| 14 | `tests/exporters/companion/test_json_keys_docs.py:131`, `:157`, `:177` | decided |
| 15 | parse: `tests/config/test_json_keys.py:185` (12 messages x 5 places); plan: `test_json_keys_modes.py:282` (non-VARCHAR, 7 places), `:310` (history grain), `:348` (order shares one rendering), `:364` (conflict) | decided |
| 16 | `test_json_keys_modes.py:248` `test_where_selects_by_the_whole_payload` | decided |
| 17 | `tests/incremental/test_json_keys_drip.py:144`, `:162`, `:187`, `:206` | decided |
| 18 | `tests/test_sql.py:1625` `test_one_call_serves_many_rows_and_equal_payloads_once`; `:1611` `test_nulls_alone_give_nulls` | decided; the 5 s time is the sprint-end measurement |
| 19 | `tests/qa/test_label_free.py:254` `test_context_passes_only_when_published_by_key` (source and stream, exit 0 with `keep`, exit 1 without); `tests/recipes/test_example_configs.py` (63 pass: the shipped security-logs configs load) | decided |
| F1 | `tests/writers/test_csv.py:405` `test_write_csv_nested_form` (16 types, cast back), `:429`, `:444`; `tests/test_arrow_cells.py:115` | decided |
| F2 | `tests/writers/test_csv.py:353` `test_write_csv_blob_form`; `tests/compare/test_typed_columns.py:71` | decided |
| F3 | `tests/writers/test_csv.py:345` `test_write_csv_plain_type_forms` plus the unchanged golden hashes of every published CSV (`test_clean_identity.py:504`) | decided |

## Mutants

Each edited, run under `timeout 300` against the deciding file(s) only, restored from a copy and proven with `cmp` (`RESTORED_OK` every time; `git status` afterwards shows only the three sprint files).

| # | Mutant | Test file(s) | Result |
|---|---|---|---|
| 1 | `properties.py`: first instant no longer always kept (`OR NOT (...` to `OR (...`) | `test_kept_change_instants.py` | killed (`[null-to-object]`) |
| 2 | `tape_end.py`: as-of side compared raw | `test_kept_change_instants.py` | killed (`test_tape_end_compares_kept_text`) |
| 3 | `scd.py`: a property is kept when any reader has `keep` | `test_json_keys_twin.py -k scd2_kept_keys` | killed (`from-and-keep`) |
| 4 | `source/plan.py`: agreement form keeps key order | `test_json_keys_modes.py` | killed (`test_keep_in_another_order_shares_the_log_rendering`) |
| 5 | `json_keys.py`: no `history` union in the unseen-key query | `test_json_keys_notice.py` | killed (`[dimensional]` history) |
| 6 | `scd.py`: merge compares presented, not kept, text | `test_json_keys_twin.py` marked | killed (`copies-type2`) |
| 7 | `label_free.py`: `>` to `>=` in `quoted_forms` | `test_label_free.py` | killed (`[3]` depth) |
| 8 | `base/plan.py`: no kept keys in provenance | `test_json_keys_docs.py` | killed (`base-one-key`) |
| 9 | `reader/emit.py`: trace regex loses its `\Z` anchor | `test_open_emit.py` | killed (`query_batches`) |
| 10 | `source/plan.py`: junction provenance without kept keys | `test_json_keys_docs.py` | killed (`source-two-keys`) |
| 11 | `dictionary.py`: declared values inherited under `keep` | `test_json_keys_docs.py` | killed |
| 12 | `streaming/engine.py`: membership read prefix `prop__` | `test_json_keys_notice.py` | killed (`membership-stream`) |
| 13 | `dimensional/validation.py`: `history_interval` allows `keep` | `test_json_keys_modes.py` | killed |
| 14 | `source/events.py`: log compares raw text | `test_json_keys_twin.py` | killed (`copies-source`) |
| 15 | `writers/csv.py`: nested branch off | `test_csv.py` | killed |
| 16 | `json_keys.py`: `round` keys before `keep` keys | `test_json_keys_notice.py` | killed |
| 17 | `_sql.py`: no check for text after the JSON value | `tests/test_sql.py` (first run with a bad `-k` passed; rerun on the whole file) | killed (`{"a":1} exfiltration`) |
| 18 | `json_keys.py`: no notice dedupe | `test_json_keys_notice.py` | killed |
| 19 | `properties.py`: `max(tie_count)` to `min` | `test_kept_change_instants.py` | killed |
| 20 | `properties.py`: raw arm dropped when kept and raw mix | `test_kept_change_instants.py`, twin | killed |
| 21 | `models.py`: `keep:` with no value read as absent | `test_json_keys.py` | killed |
| 22 | `_sql.py`: `kept_json_text` stops catching `RecursionError` | `test_sql.py`, `test_kept_change_instants.py`, `test_json_keys_twin.py` (436 tests) | **survived** |
| 23 | `json_keys.py`: the `json_type = 'OBJECT'` guard removed from the unseen-key query | `test_json_keys_notice.py -k not_objects` | **survived** (see gate 1: DuckDB 1.3.2 `json_keys` returns `[]` for arrays, strings, `null`, numbers) |

23 run: 21 killed, 2 survived.

## Findings

### Gate 1: Dead code

- **Redundant guard** (small; this sprint): `exporters/json_keys.py` `_unseen_keys` wraps `json_keys("cell")` in `CASE WHEN json_type("cell") = 'OBJECT'`. On the pinned DuckDB, `json_keys` returns `[]` for every valid non-object, so the guard changes nothing (mutant 23 survived). The `json_valid` guard beside it is the one that matters (invalid text fails the query). The docstring presents both as needed.
- **Untested branch** (small; this sprint): `_sql.py` `kept_json_text` catches `RecursionError`; no test nests a payload that deep (mutant 22). It is also a place the two functions differ: `published_json_text` lets a `RecursionError` out, naming no table or column, on a valid but deeply nested object (about 1,000 levels), which `keep` makes newly reachable by a left-out key. Round-alone had the same path before.
- **One-use helpers** (small; this sprint): `_compared_tracked_value_expr` (`scd.py`), `_kept_disagreement_predicate` (`tape_end.py`), `_replace_value_texts` and `_rounded_value_texts` (`_sql.py`), `_unseen_key_notice` (`json_keys.py`), `_kept_keys_description` (`dictionary.py`, tests call it too). Each is documented and short; none hides anything. Listed because the skill asks for it.

### Gate 2: Consistency / DRY

- **Five copies of one call** (small; this sprint): `render_json_keys_expr(expr, x.json_keys.keep, x.json_keys.round or {}, name, table)` in `source/events.py`, `source/renders.py`, `base/renders.py`, `streaming/engine.py` and `dimensional/columns.py`. `round or {}` is not a config-boundary default (an absent `round` means no rounding, which is the author's statement), but the unpacking could live in `_sql.py` once.
- **Three tables of the source-type gate** (small; not caused): `_TYPED_ELECTION_SOURCE_GATES` in `source/plan.py` and `base/plan.py` and `_STREAM_RENDER_SOURCE_GATES` in `streaming/engine.py` carry the same `json_keys` row and the same message. The sprint edited all three.

### Gate 3: Test names

Clean. Every test cited above was opened. `test_one_call_serves_many_rows_and_equal_payloads_once` pins a hundred-fold bound and a once-per-call bound, as named. `test_every_window_repeats_the_same_notices` repeats the multiplied list per window. `test_the_query_in_the_message_finds_the_refused_rows` names the three texts DuckDB reads as JSON and forge does not.

### Gate 4: Test value

- **Claim 10, manifest clause** (medium; this sprint): see the delivery table. The two integration goldens prove the data files and README did not move; nothing asserts the manifest's changed spelling. A manifest that changed in any other way would be accepted by regenerating the hash. A one-assert test on `derived` in a dimensional manifest without `json_keys` would decide it.
- **Surviving mutants** (small): numbers 22 and 23 above.
- **Multiplication** (small; mostly pre-existing): the non-VARCHAR refusal is asserted in `test_value_election_plan.py` (source and base), `test_value_election_stream.py` (two), `test_validation.py` (three) and again, per mode, in `test_json_keys_modes.py:282`; the `round` shape rules are asserted in `tests/config/test_models.py` (`test_json_keys_spec_empty_round_rejects`, `_digits_out_of_range_rejects`) and again in `tests/config/test_json_keys.py:185`. Each layer sees a different function, so none is dead; the repeats are cheap.
- **Twin does not cover whitespace** (small): the twin's payloads are compact JSON, as emits write them. Whitespace and escape handling are decided only by `tests/test_sql.py:1360`. That is the right place; noted so nobody reads the twin as covering it.

### Gate 7: Spec - codebase

- **`docs/CAPABILITIES.md` lines 379, 539-545 still name `json_precision`** (medium to fix, small to read; deliberately deferred): spec line 566 puts `docs/architecture/` and `CAPABILITIES.md` out of scope ("the fold after this sprint"). They tell a reader the feature is a name the config now refuses until that fold lands. `docs/architecture/*.md` (nine files) have the same text.
- **Old sprint demos call a changed signature** (small; this sprint): `docs/sprints/bounded-stream-engine/demos/phase_2_batched_reads.py:59` and `docs/sprints/playback-selection-surface/demos/phase_2_fold_keywords.py:71,128` call `build_row_state_events_sql` without the now-required `kept_keys`. Past sprints' files; they were not run (owner override).
- **`.test_durations` holds 48 ids of the removed `json_precision` tests** (tiny; this sprint).
- **"leaf map" wording** (small; this sprint): the refusal `json_keys.round: leaf map must not be empty` (`config/models.py` `_check_json_keys_round`, pinned in `test_json_keys.py:185`) uses a word no author writes; "json_keys.round names no key" would match the other messages.
- **A valid object with a 4,300-digit integer** (small; not caused, new text): Python's integer limit raises `ValueError` in `raw_decode`, so `published_json_text` reports "requires a JSON object" for it, and the query the message gives does not find the row. Reaches no real emit. Under `keep` the message hides the payload as intended, so there is no leak.

Contract compliance, config boundary: no defaulted author value. `keep`/`round` absence is detected and meaningful (all keys, no rounding), `keep:`/`round:` with no value is refused, `json_precision` is an unknown key.

## Cross-phase probes (all held)

Tried to make a left-out key's value, name or change moment reach data, README, manifest, notice, error text or log, by mode: source state, junction and log (including `only`, state selection and a log property no table emits); base; dimensional type 1, type 2 (kept and raw readers mixed, `from`, `value_map`, `timestamp`, `decimal`, `date_parse`, both `date_ref` shapes), membership and history grains; kind and membership streams (property in scope but not projected, `ignore`, `where`); drip windows; marked bundles (cell differs in a left-out key, ties at creation, at a visible write and at a hidden write, duplicated records). Everything the twin and the mutants reach held; the leak routes that remain are the ones the design lists (`updated_at`, a second reader without `keep`, a `lookup`, `where` values in the manifest, rows tied at one instant).

Scanner probes (`published_json_text`): escaped and surrogate keys match by decoded name and print as written; a repeated kept key prints both; a repeated rounded key is refused with that key's value only; `1E+2` rounds to `100.0`; `-0` and `-0.001` print unsigned; whitespace, BOM, NBSP, trailing comma, raw control character and `NaN` in a left-out value are refused without the text; empty and whitespace-only text are refused; the error carries no `__cause__` or `__context__`. DuckDB's `json_keys` decodes names the same way, so the unseen-key check agrees with the renderer.

## Recommendation

**APPROVED-WITH-NOTES.** No blocker. Observations are the user's call at the ACCEPT/FIX checkpoint; the one worth a decision is claim 10's manifest assertion.

## Resolution (after the review, same commit)

| Finding | Size | Decision |
|---|---|---|
| Claim 10's manifest spelling has no direct assertion | small | fixed: `tests/exporters/test_companion_integration.py` `test_derived_column_without_a_json_election_has_a_null_one` |
| Deep nesting leaves a bare `RecursionError`; `kept_json_text`'s catch untested | small | fixed: refused naming table and column, the text withheld under `keep`; both functions tested |
| A 4,300-digit integer is called "not a JSON object" | small | fixed: read as the number it is |
| Redundant `json_type = 'OBJECT'` guard | small | fixed: removed; the non-object cells test decides DuckDB's empty list |
| "leaf map" wording | small | fixed: "json_keys.round names no key" |
| `render_json_keys_expr(...)` called alike in five places; one-use helpers; three source-type tables; repeated refusal tests | small | will not fix: each call carries its mode's own labels, and the signature is the design's; the helpers are short and named |
| Old demos of two past sprints; `.test_durations` ids | small | will not fix: past sprints' files; a stale name costs shard balance alone |
| `CAPABILITIES.md` and `docs/architecture/` say `json_precision` | medium | the fold after this sprint (`for-fold.md` lists each file) |
