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

Mutant (Phase 1): pin kept, fold change dropped -> `test_tier1_replay_equals_the_snapshot[anchor-end]`, replayed `due` `...12:00:00+00` != snapshot `...08:00:00-04`.

## Findings

| # | Finding | Size | Decision |
|---|---|---|---|
| 1 | A nested zoned history text with one unreadable element (`[garbage, <instant>]`) prints NULL for that element: DuckDB reads the container with NULL in the bad slot, the reader's one definition of unreadable. `history_value_text`'s docstring says "else the text itself" for it and no test pins it | small | cleanup (Phase 5): docstring and one test case |
| 2 | `history_point`'s same-instant ties sort by the printed text, `history_interval`'s by the stored one. A tie needs a corrupted bundle, and the order stays total and deterministic | small | will not fix: no contract names the tie order |
