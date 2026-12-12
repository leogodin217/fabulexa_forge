# defects-visible-3 evidence: claim → test → mutant

Each phase rewrites its own section as it goes (sprint lesson: written during the
phase, not after). One row per claim part: the deciding test as `file:line` (the line
of the `def`, checked against the file at commit time), the mutant (what it restores
or breaks, where), and the assertion that failed under it. A mutant is run on a copy,
restored, and the restore proved with `cmp`. An equivalent mutant is named as such with
its reason.

Claims: the doc's numbering (`docs/architecture/pending/defects-visible-in-every-mode.md`
§ Claims); "O…" rows are the scheduled vault findings' items.

## Phase 1: Orphan-key plumbing and the scheduled corrupter items

| Claim part | Deciding test | Mutant | Failing assertion |
|---|---|---|---|
| O2.2 `is_varchar_type`: 'VARCHAR', 'varchar', 'VARCHAR(10)' true; 'VARCHAR2', 'UUID', 'BIGINT' false | `tests/test_sql.py:1003` `test_is_varchar_type` | `_sql.is_varchar_type` returns `sql_type.upper().startswith("VARCHAR")` (prefix test without the parenthesis) | `[VARCHAR2-False]`: `assert True is False`, `is_varchar_type('VARCHAR2')` |
| O2.3 `is_declared_type_name` refuses `BIGINT) --`, `UUID; SELECT 1`, `INTEGER[]`, '' | `tests/reader/test_records_columns.py:320` `test_non_type_names_fail_the_anchored_shape` | `records_columns.is_declared_type_name` uses `_DECLARED_TYPE_NAME_RE.match` (unanchored at the end) | `assert True is False` for `'BIGINT) --'`, `'UUID; SELECT 1'`, `'INTEGER[]'` |
| O2.3 `is_declared_type_name` accepts 'BIGINT', 'UBIGINT', 'UUID', 'DATE', 'TIMESTAMP WITH TIME ZONE', 'VARCHAR(12)', 'DECIMAL(18, 3)' | `tests/reader/test_records_columns.py:313` `test_declared_type_names_have_the_shape` | none run: the positive half guards an over-tight grammar; the named mutant (unanchored) only widens | — (passes on the tree) |
| O2.3 `cast_to_declared_type` renders `CAST` / `TRY_CAST` | `tests/reader/test_records_columns.py:331` `test_cast_to_declared_type_renders_cast_or_try_cast` | none named by the spec (rendering pin) | — (passes on the tree) |
| O2.3 `cast_to_declared_type` raises SidecarStructureError on a failing type | `tests/reader/test_records_columns.py:338` `test_cast_to_declared_type_refuses_a_non_type_name` | gate dropped: `if not is_declared_type_name(sql_type):` → `if False:` | `Failed: DID NOT RAISE <class 'SidecarStructureError'>` |
| O2.1 `presentation_id_type`: each presentation kind's type (variant: courier VARCHAR, customer BIGINT; typed: customer UBIGINT / UUID), None for `order` | `tests/reader/test_records_columns.py:364` `test_presentation_id_type_reads_each_kinds_declared_type` | `presentation_id_type` always returns None | all three cases: `assert {} == {'customer': 'UBIGINT'}` (and the presentation / UUID analogues) |
| O2.1 `Sidecar` parsing and the corrupters agree on the typed variants (a deleted UUID key is recorded and parses back) | `tests/corrupters/test_orphan_keys.py:419` `test_uuid_presentation_dangle_records_no_key_and_a_delete_its_text` | covered by the same always-None mutant through the reader's `_presentation_types` and `delete_rows`; deciding row is the one above | — |
| Orphan-key relation, presentation variant: record_index rows (`k02` 1, `__dangling__0` -1; `r02` 1, `__dangling__0` -1) BIGINT; presentation rows typed BIGINT (1002, -1) and VARCHAR (`CR-02`, `__dangling__0`); None for `order` and on the clean source | `tests/reader/test_relations.py:625` `test_orphan_key_relation_reads_back_a_runs_keys` | presentation cast dropped in `relations._presentation_key_literals` (the bare literal, no `cast_to_declared_type`) | `assert ('INTEGER', {...}) == ('BIGINT', {...})`, index 0 `'INTEGER' != 'BIGINT'` |
| Orphan-key relation, UUID variant: k02's key typed UUID | `tests/reader/test_relations.py:669` `test_orphan_key_relation_types_a_uuid_key_and_omits_a_keyless_dangle` | presentation cast dropped (as above) | `assert ('VARCHAR', {...}) == ('UUID', {...})`, index 0 `'VARCHAR' != 'UUID'` |
| Orphan-key relation, UUID variant: no presentation row for the dangle | `tests/reader/test_relations.py:669` (same test) | orphans without a presentation key emitted as NULL rows (`presented = list(keys)`, a None key rendered `CAST(NULL AS <type>)`) | index 1 diff: `{('__dangling__0', 'None'), ('k02', ...)} != {('k02', ...)}`. Not decided by `:625` (every orphan there carries a key; the mutant passes it) |
| Known deviation, recorded for both relation tests | `tests/reader/test_relations.py:669` | — | A corrupt run retypes a UUID `presentation_id` column VARCHAR (pre-existing on baseline fc183a1, filed for control, not fixed here). The UUID typing is therefore decided over a fresh UUID source hand-marked with the corrupt run's own recorded `orphan_keys` (the demo's pattern); the run's own recording is asserted on the corrupt output at `test_orphan_keys.py:419` |
| Typed variant: both types pass C1–C20 and declare only `customer`, with the given type | `tests/reader/test_fixtures.py:266` `TestSpanningPresentationTyped.test_passes_every_check_and_declares_customer_alone` | `write_spanning_presentation_typed` leaves customer's type BIGINT (`presentation_id_type="BIGINT"`) | `[UBIGINT]`: `assert {'customer': 'BIGINT'} == {'customer': 'UBIGINT'}`; `[UUID]`: the write raises `ConversionException: Could not convert string '00000000-…-000000000001' to INT64` |
| O5.1 (corrupter half), UBIGINT: a dangle toward customer records no `presentation_id`, n = 0 | `tests/corrupters/test_orphan_keys.py:406` `test_ubigint_presentation_dangle_records_no_key` | `_presentation_mint` returns `-(n + 1)` for every non-VARCHAR type (type test and TRY_CAST removed) | `assert (OrphanKey(..., presentation_id=-1),) == (OrphanKey(..., presentation_id=None),)` |
| O5.1 (corrupter half), UUID: a dangle records none and a deleted k02 records its UUID text | `tests/corrupters/test_orphan_keys.py:419` `test_uuid_presentation_dangle_records_no_key_and_a_delete_its_text` | same mutant | opening the output raises `SidecarStructureError: forge_corruption entry 0 orphan_keys[0] presentation_id is not a string (records__customer.presentation_id is VARCHAR)` (the recorded -1 against the output's VARCHAR column) |
| O5.1 equivalent mutant | `tests/corrupters/test_orphan_keys.py:406`, `:419` | dropping only `if not is_signed_integer_type(...): return None` in `_presentation_mint` | **Equivalent**: both tests pass (2 passed). TRY_CAST of a negative to UBIGINT is NULL, and TRY_CAST of an integer to UUID is NULL, so the TRY_CAST alone already yields no mint |
| O7.1 seam: a chained dangle avoids an earlier orphan's id (`__dangling__0`) | `tests/corrupters/test_chained_orphans.py:108` `test_chained_dangle_mints_past_an_earlier_orphans_id_and_key` | earlier ids left out of the domain (`held_ids` unions only this run's deletes) | n = 0: opening the output (`test_chained_orphans.py:140`) raises `SidecarStructureError: forge_corruption entry 1 orphan_keys records kind 'courier' id '__dangling__0' with keys (record_index -1, presentation_id '__dangling__0'), conflic[ting]…` |
| O7.1 seam: a chained dangle avoids an earlier orphan's presentation key (`__dangling__1`), records `OrphanKey("courier", "__dangling__2", -3, "__dangling__2")`, the output opens and `orphan_keys` holds both | `tests/corrupters/test_chained_orphans.py:108` (same test) | earlier presentation keys left out (`held_keys` unions only this run's deletes) | n = 1: `assert (OrphanKey(..., '__dangling__1', -2, '__dangling__1'),) == (OrphanKey(..., '__dangling__2', -3, '__dangling__2'),)` |
| O4.2 shared helpers: both corrupter test files import `tests/_support/corrupt_runs.py` (`run_corrupt`, `spanning_dir`, and `add_orphan_keys`, moved from `test_chained_orphans.py` so `test_relations.py` shares it) and keep their tests' intent | `tests/corrupters/test_orphan_keys.py`, `tests/corrupters/test_chained_orphans.py` (imports) | structural, no mutant | the existing tests pass unchanged in intent in the working suites |

Mutant runs: 13 run (11 named + the two relation mutants re-run against `:625`), 11 killing runs, 1 equivalent (O5.1 signed-type test), 1 non-deciding re-run (NULL rows against `:625`, recorded above). Each mutant edited the file in place after a copy to `/tmp/claude-1000/s/880362357127/scratchpad/p1/<mutant>.orig`, ran under `PYTHONDONTWRITEBYTECODE=1 timeout 300 uv run pytest <node>`, was restored from the copy, and `cmp` reported no difference for every one.

## Phase 2: The shared edge render, in base

| Claim part | Deciding test | Mutant | Failing assertion |
|---|---|---|---|

## Phase 3: The elected-key guard as a notice; streaming's identity

| Claim part | Deciding test | Mutant | Failing assertion |
|---|---|---|---|

## Phase 4: Source

| Claim part | Deciding test | Mutant | Failing assertion |
|---|---|---|---|

## Phase 5: Dimensional and the truncated presenter

| Claim part | Deciding test | Mutant | Failing assertion |
|---|---|---|---|

## Sprint end

Gates (command, tree, result, minutes), the published-world compare (runs, exits,
peak max, THP), and each scheduled vault finding with its resolving commit.
