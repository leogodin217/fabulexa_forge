# Evidence: declared-types

One block per phase: gates with minutes, claims with deciding tests, mutants with the assertion that killed them, findings with
sizes. Every mutant ran on a copy of `src`, the copy proven to be the one imported.

## Phase 1: the name check, the one cast, literals

Gate: union 10,341 passed, 6m29s, shuffled; hygiene pair and the splice scan 27 passed. Review: 2 rounds (1 fix cycle, a docstring).
After the gate only that docstring changed; `tests/exporters/dimensional` re-ran green (949).

| Claim | Deciding tests | Mutants -> assertion |
|---|---|---|
| 1 | `tests/test_sql.py`: admits a type and DuckDB's print of it; a non-type name is refused by name; an admitted expression is refused by DuckDB; 4,000 seeded samples change no statement | no quote rule, no balance check, no top-level comma rule -> `True is False`; cast without the check -> DID NOT RAISE |
| 2 | `tests/test_declared_type_splices.py` (the exemption list must match exactly) | a splice planted in `scd.py` -> an extra item |
| 3 | `tests/exporters/test_declared_types.py`: stream, source window, type-2, drip to the one-shot | old allow-list in the cast -> exit `1 == 0`; tape-end compare reads NULL -> 4 extra `r` events; version cast NULL -> NULL values |
| 4 | same module: scalar, list, null, `not_in` in 3 modes; `2024-13-01` refused at its path; overlap of spellings; `value_map` keys | the element as written -> `False is True`; `where` as text -> `[] == ['g0', 'g1']`; `value_map` key as text -> `None` |

Decisions: a bare `DECIMAL` element stays evaluated in Python; the in-memory cast session is fixed to UTC so a zoned type's text is
the same on every machine; a type DuckDB does not know makes a predicate element uncastable.

## Phase 2: one read of a history value

Gate: union 10,457 passed, 6m50s, shuffled; hygiene pair and the splice scan 27 passed. Review: approved in round 1.

| Claim | Deciding tests | Mutants -> assertion |
|---|---|---|
| 5 | `tests/exporters/test_unreadable_history_values.py`: six types by every place; tier-1 events and snapshot; the journey run; both `elapsed` bounds | a strict CAST in base, type-2, the truncated tape, the journey, each elapsed bound -> exit `1 == 0` |
| 6 | same module: elections in the log, a stream, base, type-2 and a drip; a readable overflow still fails; base's 32.535 is 32.54. `tests/derivations/test_history_value.py` | `election_or_text` always renders, log or stream rendered only -> value mismatch; base election not NULLed -> exit 1; reads the typed value -> 32.53 vs 32.54; overflow to NULL -> `0 == 1` |
| 8 | same module: the NULL version, then the closing one; two texts are two versions | type-2 merge on typed values; no closing version -> version list mismatch |
| 9 | same module: source, base and dimensional drips drain to the one-shot | (Claim 5's mutants) |

Also pinned: an any-kind value with no colon is a tape-end disagreement (mutant: clause dropped -> `[] == ['q02']`). One equivalent
mutant survives: a strict inner read in a stream's decimal, never evaluated on unreadable text.

## Phase 3: the notice

Gate: union 10,538 passed, 7m16s, shuffled (seed 1058751804), after a red gate on the same code (1 failed, 10,537 passed, 6m47s: F15); hygiene pair and the splice scan 27 passed. Review: 2 rounds (1 fix cycle: a defaulted parameter whose
absence hit an assert). A gate started before the fix was stopped and re-run on the fixed tree.

| Claim | Deciding tests | Mutants -> assertion |
|---|---|---|
| 7 | `tests/exporters/test_history_value_notice.py`: the count equals the delivered table's NULLs less the NULL and absent ones (base, source and type-1 at a horizon and in drips, type-2, tier-2 `state`, a fact's `elapsed` end); selections; duplicated records; a join's fan-out; the end horizon once; none at the tape's end or on a clean world; order; one scan; the text on stderr. `tests/derivations/test_unreadable_history.py` | `where`/`state` ignored -> an extra notice; sites sorted by name, or reported before the references -> order differs; fan-out ignored, distinct records counted -> 2 != 3; start horizon reported too -> doubled; a scan per site -> 12 != 1; a scan without sites -> 1 != 0; NULL counted as unreadable -> an extra notice |

33 mutants, 32 killed. The survivor is equivalent: a type-2 closing version reads the typed cell, so it is never unreadable.
Measured by the source step on a synthetic emit: the scan takes about 17 ms over 1.19 million `history` rows.

## Phase 4: typed carriage in the writers, the seam and `compare`

Gate: union 10,648 passed, 7m29s, shuffled; hygiene pair and the splice scan 27 passed. Review: 2 rounds counting the fix (1 fix cycle,
one word of a docstring, changed during the gate; `test_grains.py` re-ran green).

| Claim | Deciding tests | Mutants -> assertion |
|---|---|---|
| 10 | `tests/writers/test_typed_columns.py` (create, keyed DDL, append, replace, upsert, 200,000 ordered rows, CSV, manifest), `tests/reader/test_carriage.py`, `tests/playback/test_typed_seam.py` | `SELECT *` in the create, types read from the registered Arrow -> `VARCHAR != UUID`; parts read untyped -> `{}` != the entries; no opaque check, or the top level only -> `True is False`, `b'\xff...'`; no `UNION` refusal, or the top level only -> DID NOT RAISE |
| `compare` | `tests/compare/test_typed_columns.py`, `test_canonical.py` | `family_of` without the types -> `None == 'text'`; without the nested guard -> `'decimal' is None` |

29 mutants, 24 killed. Equivalent, confirmed by the review over nine types and a NULL key: the upsert's delete matching on the text, and
the four inserts reading the text (DuckDB casts the text to the column's type either way).

## Phase 5: carriage in `corrupt`

Gate: union 10,713 passed, 7m07s, shuffled; hygiene pair and the splice scan 27 passed. A first gate was stopped at 6 min (9,351 passed
so far) because the review's findings changed the code. Review: 2 rounds (1 fix cycle: a `TIMESTAMP_NS` sentinel or donor crashed;
`typed_relation`'s documented error). No golden moved. 127 calls in 34 test files migrated by one script.

| Claim | Deciding tests (`tests/corrupters/test_typed_columns.py`) | Mutants -> assertion |
|---|---|---|
| 11 | every operation kind keeps the declared and physical types and every untouched value, each run with defects; `null_cells` on the tracked `UUID`; numeric order, pool and placement over `HUGEINT` | a column rebuilt by name in `_units.py`, in `schema_drift.py` -> exit `1 == 0`; raw registration, a writer without the restoring cast -> 28 failures each; order, pool, equality as text -> `10, 100, 9 != 9, 10, 100`, `g2 != g1` |
| 12 | sentinels written exactly past 64 bits and past 38 digits; `n/a` refused by table, column and type; `TIMESTAMP_NS`, `infinity`, `24:00:00` exact | the integer bound raw, the sentinel by `fetchone`, the pool by `fetchall`, the act's `before` by `as_py` -> another value |
| 14 | `test_golden_output.py` unchanged; no statement on the spanning fixture gains a projection, with a control on the typed world | always projecting -> 50+ projections |
| 5, 6 through `corrupt` | six types, a type-2 table and a stream | (Phase 2's mutants) |
| `typed_relation` | `tests/reader/test_carriage.py`: types, gone after the block and after an exception, bad names | view, rows or name left -> `relations == []`; raw registration -> types |

## Phase 6: one rounding for an elected decimal (F1)

Gate: union 10,744 passed, 7m28s, shuffled; hygiene pair and the splice scan 27 passed. Review: approved in round 1. Built in 18 min, inside the
box. No golden moved. Decision 13.

| Claim | Deciding tests (`tests/exporters/test_decimal_agreement.py`) | Mutants -> assertion |
|---|---|---|
| one number in base, source, dimensional and a stream, at a horizon and at the tape's end; it is the cast of the unrounded column | `test_elected_decimal_is_one_number_in_every_mode`, `test_elected_decimal_is_the_cast_of_the_unrounded_column` | the election reads the text -> `'32.54' != '32.53'` |
| an unreadable value is NULL in base | `test_unreadable_price_is_null_at_a_horizon` | a strict cast -> exit `1 != 0` |
| base's `date_parse` error names its column on both paths | `test_base_date_parse_names_its_column` | `VARCHAR` wrapped in a cast -> a garbled name |

Phase 2's row above states base's 32.54; this phase replaced it with 32.53 (`test_base_decimal_at_a_horizon_rounds_the_double`).

## Phase 7: cleanup

Gate (owner ruling: `make check`): 11,005 passed, 14 skipped, 5m33s, after a green run of 11,004 before the last fix (a test file). Review: 2 rounds (1 fix cycle: the
memory test's failure report crashed; the first review also left the exporter tests unread and was sent back to finish).

| Finding | Outcome | Deciding test |
|---|---|---|
| F3 | fixed: the grain's `where`, the `fk` population and an `elapsed` bound's `other_where` compare the typed value (decision 18). Mutants, the text comparison: `[] == [('g0', '2024-01-05')]`; `{'g0': None} != {'g0': 0.0}` | `test_history_grain_where_compares_the_typed_value`, `test_population_of_a_history_dim_is_its_typed_selection`, `test_other_where_value_compares_as_the_propertys_type` |
| F4 | fixed | `test_build_value_map_expr_output_holding_a_quote_is_escaped` |
| F8 | reproduced both ways (one row logged twice; a disjoint pair refused), fixed | `test_gate_reads_a_zoned_element_in_the_anchors_zone` |
| F15 | fixed: one process per operation, bound unchanged; a copy that scales breaks it (9.86), and the report names the line | `test_operation_peak_does_not_scale_with_population`, `test_a_broken_bound_reports_both_peaks_and_the_largest_lines` |
| F17 | fixed (decision 17); a million-row CSV is byte-identical, 17.9 s before and 18.8 s after | `test_csv_holds_a_temporal_value_python_cannot`, `test_temporal_values_python_cannot_hold_equal_themselves` |
| F18 | fixed | `test_a_file_equals_itself` |
| F21 | fixed: per million cells `TIMESTAMP` 2.69 to 0.98 s, `DATE` 2.18 to 0.67 s | `tests/test_arrow_cells.py` |
| F23 | fixed | `test_render_date_parse_expr_names_the_column_of_a_wrapped_source` |
| F5, F6, F7, F11, F12 | fixed, no behaviour change | |
| F9, F14 | kept: each helper names a rule, and inlined it reads worse | |
| F13 | kept: needs a count of its own for the start and would reverse decision 14 | |

## Sprint end

Owner rulings of 2026-12-15 (spec.md § Owner rulings) changed the sprint-end checks. **Claim 13 (the 22 published exports are
byte-identical, every peak under 4 GiB) was NOT checked in this sprint**: its compare moved to the nightly run. The predictions stand for it:
no published row, manifest or notice moves, phase 6's base rounding included (no published config elects a decimal in base).

**security-logs' packaged `corrupt` on the real emit (Claim 14 on real data), both trees, `gate --exclusive`, THP `madvise`.** Predicted equal,
about 37 s, 3.2 to 3.4 GiB. Script: `~/.claude/handoffs/s4-design/real-emit/corrupt_both.sh`, first run on the spanning fixture (equal), its
comparison failing on each of five planted changes (a cell, a type, a missing row, row order, the manifest).

| Tree | Wall | Peak |
|---|---|---|
| 4e0b582 (main) | 38.60 s | 3,489,148 KiB (3.33 GiB) |
| 7a2487e (sprint) | 38.98 s | 3,352,620 KiB (3.20 GiB) |

`base.json` (103,180 bytes) and `defects.json` (22,185,341 bytes) are byte-identical; 10 tables and 1,986,240 rows equal in types, values
and stored order.

**Final gate**, `make check` on the final tree: 11005 passed, 14 skipped, 12 warnings in 306.72s (0:05:06).

**Whole-diff review:** `review.md`. No blocker; seven small findings fixed, the rest recorded there.

## CI fix cycle (PR #111, shard 6)

`test_csv_holds_a_temporal_value_python_cannot[TIMESTAMPTZ]` expected the text of this machine's zone; CI runs in UTC. The code was wrong, not
only the test: without a pin the session had the host's zone (decision 19). Reproduced through the CLI under `TZ` = UTC, America/New_York and
Asia/Tokyo, on 4e0b582 and on afed935. A first fix missed a nested zoned cell Python cannot hold; its review found it, and the cell's text now
takes the zone the column was read in.

| Claim | Deciding tests | Mutants -> assertion |
|---|---|---|
| a CSV, a sentinel, a retype and a `where` are the same under three host zones | `tests/integration/test_host_time_zone.py` (a process per zone) | the openers without UTC -> all four outputs differ in New York and Tokyo |
| a nested instant's text is in the column's zone | `tests/test_arrow_cells.py::test_nested_instant_s_text_is_in_the_column_s_zone`, and the list column of the test above | the zone not set -> 5 failures |

Probed, with no test of their own: drips, a type-2 drip, a stream and tier-1 playback, with and without a runtime, are identical under UTC and
Asia/Tokyo; before the fix they differed. Gates, `make check`: host zone 11010 passed, 14 skipped, 12 warnings in 298.20s (0:04:58); `TZ=UTC` 11010 passed, 14 skipped, 12 warnings in 314.66s (0:05:14).

## Findings

| Finding | Size | Decision |
|---|---|---|
| F1 base rounds an elected decimal differently | medium | fixed in Phase 6 (decision 13) |
| F2 `is_recognized_sql_type`'s docstring | small | fixed in Phase 1 (the source step rewrote it) |
| F3 a history grain's `where` compares text | medium | fixed in Phase 7 (decision 18) |
| F4 a `value_map` output holding a quote breaks the SQL (`dimensional/columns.py:282`, pre-existing) | small | fixed in Phase 7 |
| F5 `SidecarStructureError`'s docstring (`reader/errors.py:36`) names only the top-level structure | small | fixed in Phase 7 |
| F6 planning references in docstrings (`_sql.py:129`, `source/events.py:495`, pre-existing) | small | fixed in Phase 7 |
| F7 an unused parameter in `test_declared_types.py:418` and its selectors | small | fixed in Phase 7 |
| F8 source's events overlap gate reads a zoned element without an offset in UTC, the selection in the anchor's zone: two such spellings can be refused as overlapping, or accepted, wrongly | small | fixed in Phase 7 |
| F9 `_history_identities` (`base/renders.py`) is a helper used once | small | kept (Phase 7) |
| F10 `elapsed` over a history grain's `value` crashed on an unreadable value (site the doc omits) | small | fixed in Phase 2; declared-type read and notice site in Phase 3 (decision 14) |
| F11 `build_windowed_source_query_specs`' docstring names only two of the notices its sink gets | small | fixed in Phase 7 |
| F12 `test_elapsed.py:478` `_make_table_decl_with` is annotated `object`; three `type: ignore` hide it | small | fixed in Phase 7 |
| F13 a records-grain `elapsed` whose START is an unreadable reconstructed cell renders NULL and is not counted | small | will not fix (control): decision 14 stands |
| F14 a helper with one caller, `_history_backed_column` (`dimensional/columns.py`) | small | kept (Phase 7) |
| F15 the corrupter memory-peak test counts the whole process | small | fixed in Phase 7 |
| F16 `UHUGEINT` and `VARINT` reached a CSV as raw bytes; a lost `UNION` changed member silently | small | fixed in Phase 4 (decision 15) |
| F17 a `TIMESTAMP_NS` with a nanosecond part: pyarrow refuses the Python value, so a CSV may fail (pre-existing) | small | fixed in Phase 7 (decision 17) |
| F18 `compare` of a DuckDB file with itself (one path) says the actual side is neither a DuckDB file nor a CSV directory (`compare/inputs.py`, pre-existing) | small | fixed in Phase 7 |
| F19 a `TIMESTAMPTZ` before about 1900 nested beside a lost type can shift by seconds | small | recorded, will not fix (decision 15) |
| F20 `TIMESTAMP_NS` sentinel and donor values crashed `corrupt` (caused by Phase 5) | small | fixed in Phase 5 (decision 16) |
| F21 `cell_value` costs about 2 s more per million temporal cells a `resample` pool reads (0.3 s for other types) | small | fixed in Phase 7 |
| F22 base's `date_parse` error garbled its column name at a horizon (Phase 2's CASE wrapper) | small | fixed in Phase 6 |
| F23 `date_parse_expr` takes the column name for its error by splitting the source SQL on dots, so a wrapped expression garbles it (`_sql.py`, pre-existing) | small | fixed in Phase 7 |
| F24 a `TIMESTAMPTZ` past year 9999 has a CSV offset of `-05`, not `-05:00` (it crashed before) | small | recorded, will not fix |
| F25 an `elapsed` `other_where` over `value` is not checked against the property's closed domain, as a grain's `where` is | small | sprint B (control) |
| F26 an `elapsed` start over `value` of a `DATE` property is a raw conversion error (pre-existing) | small | fast follow after the merge (control) |
| F27 output depended on the host's zone wherever no anchor pinned the session (partly pre-existing) | medium | fixed in the CI fix cycle (decision 19) |
| F28 a CSV of a nested column Arrow can hold (`TIMESTAMPTZ[]`, a `STRUCT` of dates) is Python's notation, `[datetime.datetime(...)]` (pre-existing) | medium | for control to schedule |
| F29 a stream's `after` and tier-1 playback render a zoned value in UTC, an export in the anchor's zone (pre-existing choice, by host before) | medium | for control to rule |

**F15.** `tests/corrupters/test_scale.py::test_operation_peak_does_not_scale_with_population[insert_rows]` failed one phase 3 gate:
3,779 KiB at 200,000 rows against 23 KiB at 20,000 (bound 1.5). Not this sprint's: no corrupter file changes in the phase, and
measured three times at both sizes `insert_rows` peaks at 22.5-23.6 KiB on phase 3's source and 22.7-24.9 KiB on phase 2's, the other
ten operations level as well. It passed alone, in its file shuffled (seed 602055384), and in the parallel set. The test traces every
Python allocation of its pytest worker while one `apply` runs, so anything else in that process lands in the figure. What allocated the
3.7 MiB is NOT known: the playback, mixer, stream CLI, writer and incremental suites leave no thread alive; the rest were not checked.
Fix: measure each operation in a process of its own, as the cost test in that file already does, and name the largest allocations when
the bound is broken. The bound stays.
