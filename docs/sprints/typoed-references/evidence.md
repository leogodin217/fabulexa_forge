# Evidence: typoed-references

## Gates

| Phase | Commit | `make check` | Minutes | Fix cycles |
|---|---|---|---|---|
| 1 | 51df68ad | 11,881 passed, 14 skipped | 6m19s; before it 7m04s, 1 failed (a test record id `v1` read as a version literal), no review fix cycle | 0 |
| 2 | 57e5f043, gated as 38e4881b (main a159e350 merged, titles) | 12,549 passed, 14 skipped | 6m25s | 1 (two weak tests) |
| 3 | b05fb3e1 | 12,769 passed, 14 skipped | 8m50s | 1 (two missing tests, one dead guard, tier 1's notices) |
| merge | ad66acb7 (main 71d6289d: S7 B and S6) | 13,435 passed, 14 skipped | 9m48s | - |
| 4 | 759a48fe | 13,465 passed, 14 skipped | 11m27s, beside the kit's self-test | 1 (a `where` narrowed below a rate dose; three kit gaps) |
| 5 | this one | 13,497 passed, 14 skipped | 12m3s | 0 |

## Claims to tests

| Claim | Deciding test |
|---|---|
| F29, zone table: base and source cell; type-2 version; history fact; its typed `where: {value}` | `tests/exporters/test_zoned_values.py:238`, `:248`, `:273`, `:283` |
| F29, event log `changes`; stream `c`, `u`, closing `r`; independent of an `instant` election | `tests/exporters/test_zoned_values.py:299`, `:316`, `:341` |
| F29, stream `where` without an offset selects what the source export selects | `tests/exporters/test_zoned_values.py:369` |
| F29, tier 1 with an anchor and with None; replay equals snapshot (middle, end) | `tests/exporters/test_zoned_values.py:406`, `:438` |
| F29, unreadable stored text | `tests/exporters/test_zoned_values.py:461` |
| `holds_zoned_instant` against DuckDB's own printing | `tests/test_sql.py:1560` |
| `history_value_text` | `tests/derivations/test_history_value.py:112`, `:120`, `:155` |
| 27 | `tests/corrupters/operations/test_mistype_reference.py:355`, `:365`, `:397`, `:416`, `:459`, `:516`, `:548` |
| 28 | `tests/corrupters/test_orphan_slips.py:201`, `:278`; `test_scale.py`, the 5,000-orphan test and `test_last_resort_lookups_grow_in_step_with_orphans` |
| 29 | `tests/corrupters/operations/test_mistype_reference.py:251`, `:638` |
| 30 | `tests/corrupters/test_orphan_slips.py:377`, `:410`, `:422`, `:443` |
| 31 | `tests/corrupters/test_orphan_slips.py:457`, `:481`, `:525`, `:560` |
| 32 | `tests/corrupters/operations/test_mistype_reference.py:738` |
| 36 | `tests/corrupters/test_chained_orphans.py:87`, `:106`; `operations/test_insert_rows.py`, `test_minted_record_index_skips_only_the_indexes_orphans_hold` |
| 37, corrupt | `tests/corrupters/operations/test_mistype_reference.py:613`, `:659`; `test_golden_output.py` |
| 33 | `tests/exporters/test_mistyped_references.py:162`, `:196`, `:274`, `:332`, `:372`, `:478`, `:502` |
| 34 | `tests/exporters/test_mistyped_references.py:332`, `:478`, `:520`; `tests/incremental/test_mistyped_drip.py:130`, `:153`, `:170`; `tests/playback/test_mistyped_playback.py:115`, `:130`, `:151`, `:161`, `:188` |
| 35, the key | `tests/corrupters/test_history_orphans.py:346`, `:392`, `:427`, `:458`, `:505`, `:585`, `:604`, `:626`, `:648`, `:672`, `:690` |
| 35, rendered; `via: value` | `tests/corrupters/test_history_orphans.py:798`, `:855`, `:881`, `:936` |
| 37, the notices of two runs in every mode | `tests/exporters/test_mistyped_references.py:604` |
| An orphan keeps the route of the operation that made it | `tests/corrupters/test_history_orphans.py:721`, `:748` |
| A colonless value that names its cell's own record closes nothing | `tests/corrupters/test_history_orphans.py:1028`, `:1052` |
| 38, the tool's thirteen operations and both `where` forms | `tests/qa/test_every_operation.py:389`, `:427`, `:471`, `:507`, `:563`; `tests/qa/test_merge_gate.py:460` |
| 38, the no-fabrication gate reads a corrupted bundle's orphan keys and colonless values | `tests/qa/test_trace_domain.py:380`, `:407`, `:461`, `:477`, `:492`, `:506` |
| 38, the recipe | `tests/recipes/test_corrupt_recipes.py` over `corrupt/mistyped-reference` |
| 38, the kit | its self-test on this tree: 128 mutants killed, none survived (outside the repo) |
| Placement's value, refused as a `where` is | `tests/corrupters/test_where_checks.py:1128`, `:1154`, `:1184` |
| Placement's value, accepted | `tests/corrupters/test_where_checks.py:1202`, `:1209`, `:1224`, `:1237` |
| Placement's value, weighed as a `where` selects | `tests/corrupters/test_where_checks.py:1264`; `tests/corrupters/test_selection.py:991` |
| Invariants 2 and 3 over 200 chained pairs | `tests/corrupters/test_chained_orphans.py:479` |
| Parse and load | `tests/config/test_corrupt_config.py`, `test_mistype_reference_*`; `tests/corrupters/test_validate_config.py`, the same and `_reference_refusal` |

Mutant (Phase 1): pin kept, fold change dropped -> `test_tier1_replay_equals_the_snapshot[anchor-end]`, replayed `due` `...12:00:00+00` != snapshot `...08:00:00-04`.

Mutants (Phase 2, by the reviewer, each killed): pins dropped from the held ids; the index cursor reset to 0; deleted ids dropped from the recorded keys; the sentinel's
held-index check removed; `mint_record_index` not skipping; the route filter inverted; the seeded order fixed; earlier orphans' indexes dropped. One survived and was
closed: the last resort scanning from the greatest live index for every orphan -> `12502500 lookups for 5000 orphans, 125250 for a tenth`.

Mutants (Phase 3, each killed by an assertion): the replaced key taken across kinds; earlier runs' orphans dropped; a kind outside `references_kinds` accepted; the sole kind
taken from several; the sole kind dropped in `tape_end.py`, `fk.py`, `scd.py` and `read_reference_text`; an orphan's route overwritten by a history value (survived first; closed by `:721`).

A failure seen once during Phase 3's review (`test_an_earlier_runs_orphan_keeps_its_key`, `KeyError: 'orphan_key'`) was neither the product nor test order: two reviewers shared one
directory for mutants, and one's run imported the other's "earlier orphans dropped" copy. 25 of 25 shuffled seeds pass, and a chained `corrupt` gives equal `defects.json`, `base.json`
and rows under 12 hash seeds. Every mutant now runs on a copy of its own.

## Findings

| # | Finding | Size | Decision |
|---|---|---|---|
| 1 | A nested zoned history text with one unreadable element (`[garbage, <instant>]`) prints NULL for that element: DuckDB reads the container with NULL in the bad slot, the reader's one definition of unreadable. `history_value_text`'s docstring says "else the text itself" for it and no test pins it | small | fixed in Phase 5 |
| 2 | `history_point`'s same-instant ties sort by the printed text, `history_interval`'s by the stored one. A tie needs a corrupted bundle, and the order stays total and deterministic | small | will not fix: no contract names the tie order |
| 3 | A short text key grows by one character per misspelling once its exchanges are spent (200 misspellings of one host: keys up to 200 characters). The design's "candidates never run out" | small | will not fix: as designed; a long id's exchanges come first |
| 4 | A phantom clones its original's presentation key, so deleting either records an orphan key the other still holds. Older than this sprint (`insert_rows` + `delete_rows`); invariant 2's "names none when it is recorded" does not hold there | small | will not fix: a duplicated business key is the phantom's declared lesson; the fold words the invariant |
| 5 | A `DATE` or `TIMESTAMP` presentation key can slip to the year 20240 (`20240-01-06`), which DuckDB reads as a date. Probed: base and source to CSV and DuckDB and a stream all carry it, no crash | small | will not fix: legal for the type, as designed |
| 6 | `orphaned`'s docstring in `corrupters/impact/drafts.py` named delete and dangle only | small | fixed in Phase 2 |
| 7 | `tools/qa/trace_domain.py` read a recorded orphan key, and an any-kind history value without a colon, as fabricated. The 13-operation merge gate needs both | small | fixed in Phase 4, with tests |
| 8 | `tools/every_operation.py` counts one unit as landing on a rate dose for six older operations, so on a table over 10,000 rows 1 to 99 units inject nothing and the header is silent. Older than the sprint | small | fixed in Phase 5 |
| 9 | `exporters/dimensional/scd.py:353` calls version structure election-invariant; `json_keys.keep` made it false (control, from S6's fold) | small | fixed in Phase 5 |
| 10 | The kit never checked the key on a tracked reference's closing `r` or closing version | small | fixed in the kit patch |
