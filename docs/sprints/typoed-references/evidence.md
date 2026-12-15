# Evidence: typoed-references

## Gates

| Phase | Commit | `make check` | Minutes | Fix cycles |
|---|---|---|---|---|
| 1 | this one | 11,881 passed, 14 skipped | 6m19s; before it 7m04s, 1 failed (a test record id `v1` read as a version literal), no review fix cycle | 0 |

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
| Invariants 2 and 3 over 200 chained pairs | `tests/corrupters/test_chained_orphans.py:479` |
| Parse and load | `tests/config/test_corrupt_config.py`, `test_mistype_reference_*`; `tests/corrupters/test_validate_config.py`, the same and `_reference_refusal` |

Mutant (Phase 1): pin kept, fold change dropped -> `test_tier1_replay_equals_the_snapshot[anchor-end]`, replayed `due` `...12:00:00+00` != snapshot `...08:00:00-04`.

Mutants (Phase 2, by the reviewer, each killed): pins dropped from the held ids; the index cursor reset to 0; deleted ids dropped from the recorded keys; the sentinel's
held-index check removed; `mint_record_index` not skipping; the route filter inverted; the seeded order fixed; earlier orphans' indexes dropped. One survived and was
closed: the last resort scanning from the greatest live index for every orphan -> `12502500 lookups for 5000 orphans, 125250 for a tenth`.

## Findings

| # | Finding | Size | Decision |
|---|---|---|---|
| 1 | A nested zoned history text with one unreadable element (`[garbage, <instant>]`) prints NULL for that element: DuckDB reads the container with NULL in the bad slot, the reader's one definition of unreadable. `history_value_text`'s docstring says "else the text itself" for it and no test pins it | small | cleanup (Phase 5): docstring and one test case |
| 2 | `history_point`'s same-instant ties sort by the printed text, `history_interval`'s by the stored one. A tie needs a corrupted bundle, and the order stays total and deterministic | small | will not fix: no contract names the tie order |
| 3 | A short text key grows by one character per misspelling once its exchanges are spent (200 misspellings of one host: keys up to 200 characters). The design's "candidates never run out" | small | will not fix: as designed; a long id's exchanges come first |
| 4 | A phantom clones its original's presentation key, so deleting either records an orphan key the other still holds. Older than this sprint (`insert_rows` + `delete_rows`); invariant 2's "names none when it is recorded" does not hold there | small | will not fix: a duplicated business key is the phantom's declared lesson; the fold words the invariant |
| 5 | A `DATE` or `TIMESTAMP` presentation key can slip to the year 20240 (`20240-01-06`), which DuckDB reads as a date. Probed: base and source to CSV and DuckDB and a stream all carry it, no crash | small | will not fix: legal for the type, as designed |
| 6 | `orphaned`'s docstring in `corrupters/impact/drafts.py` named delete and dangle only | small | fixed in Phase 2 |
