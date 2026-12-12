# defects-visible-2 — evidence

## Phase 1 — the reader's orphan keys and the chained-run carry

Mutants were run by a scratch runner outside the repo
(`/tmp/claude-1000/s/529453901183/scratchpad/mut/run.py`): it copies the source file,
applies one string replacement, runs the deciding test, restores the copy and proves
the restore with `filecmp.cmp(..., shallow=False)` (every run printed
`restored, cmp equal: True`).

| Claim part (Claim 7 / 6 unless noted) | Deciding test (file:line) | Mutant | Failing assertion under the mutant |
|---|---|---|---|
| an entry's `orphan_keys` parses into `CorruptionMark.orphan_keys` (int for `BIGINT`, str for `VARCHAR`, absent -> None) | `tests/reader/test_forge_corruption.py:195` `test_orphan_keys_parse_with_typed_presentation` | M1: member ignored, as today (`_parse_orphan_keys` always returns None) | `assert None == (OrphanKey(kind='bed', ...), ...)` |
| `Sidecar.orphan_keys` is the union over entries by `(kind, record_id)` | `tests/reader/test_forge_corruption.py:208` `test_sidecar_orphan_keys_is_the_union_over_entries` | M2: union keeps the last entry only (`forge_corruption[-1:]`) | `assert {('thing', 't...} == {('bed', 'b9'...}` — right contains `('bed', 'b9')` |
| an entry without the member reads None and an empty union; `[]` reads `()` | `tests/reader/test_forge_corruption.py:220` `test_entry_without_member_reads_none_and_empty_list_reads_empty` | M3: absent member refused | `SidecarStructureError: forge_corruption entry 0 lacks orphan_keys` |
| one `(kind, record_id)` with two `record_index` values, across two entries and within one, refuses at `forge_corruption` and `orphan_keys` | `tests/reader/test_forge_corruption.py:253` `test_conflicting_keys_refuse` (4 cases) | M4: last-wins dict (`_check_orphan_conflicts` not called) | 4 failed: `Failed: DID NOT RAISE SidecarStructureError` |
| `corrupt_emit` over a conflicting (otherwise conformant) source refuses before writing `out_dir` | `tests/reader/test_forge_corruption.py:352` `test_corrupt_over_conflicting_source_refuses_before_writing` | M4b: as M4 | `Failed: DID NOT RAISE SidecarStructureError` |
| an identical repeat reads | `tests/reader/test_forge_corruption.py:231` `test_identical_repeat_reads` | M13: every repeat refuses (`earlier is not key`) | `SidecarStructureError: forge_corruption entry 1 orphan_keys records kind 'bed' id 'b9' ...` |
| each malformed shape refuses with the entry index in the message (13 parametrized shapes) | `tests/reader/test_forge_corruption.py:338` `test_malformed_orphan_keys_refuse_naming_the_entry` | M5: the bool check dropped (`isinstance(presentation_id, int)`) | `[presentation-bool-for-integer]`: `DID NOT RAISE` |
| | same | M6: the kind check dropped | `[undeclared-kind]`: `DID NOT RAISE` |
| | same | M7: the presentation-type check dropped | `[presentation-str-for-integer]`: `DID NOT RAISE` |
| | same | M8: the unknown-member check dropped | `[unknown-member]`: `DID NOT RAISE` |
| the writer renders `orphan_keys` (`presentation_id` omitted when None, `()` as `[]`, None as no member) | `tests/corrupters/test_base_writer.py:216` `test_marks_render_orphan_keys` | M9: the writer's two-field rebuild, as today | `assert [... no orphan_keys ...] == [..., {'orphan_keys': []}, ...]` |
| a chained corrupt writes the source's entry unchanged first (with keys, `[]`, and without the member) | `tests/corrupters/test_corruption_mark.py:141` `test_chained_run_carries_the_earlier_entry_unchanged` (3 cases) | M9 | `[with-keys]`, `[empty]` fail: `Right contains 1 more item: {'orphan_keys': [...]}`; `[without-member]` passes under M9 (it is the case M9 cannot break) |
| a chained `insert_rows` over every parcel, after a real `delete_rows` of `p03` (index 2) recorded in the marker, mints every phantom index above 2 | `tests/corrupters/test_chained_orphans.py:87` `test_phantom_indexes_lie_above_an_earlier_orphans` | M10: `floor_record_index_marks` a no-op | `assert 2 > 2` (phantoms `{'0p1': 2, 'p20': 3}`) |
| no phantom takes an earlier orphan's id (`p10`, a transposition of donor `p01`) over seeds where the unmarked source's phantom is `p10` | `tests/corrupters/test_chained_orphans.py:114` `test_no_phantom_takes_an_earlier_orphans_id` | M11: `_taken_ids` ignores `orphan_keys` | `assert 'p10' not in {'0p1', 'p10'}` |
| `is_integer_type` / `is_signed_integer_type` over every integer family, `VARCHAR`, `DOUBLE`, `UUID` | `tests/test_sql.py:977` `test_integer_type_predicates` | M12: an unsigned family counted as signed (`_INTEGER_TYPES`) | 5 failed: `assert True is False` where `True = is_signed_integer_type('UTINYINT')` (and the four other unsigned families) |

Demo: `uv run python docs/sprints/defects-visible-2/demos/phase_1_marker_orphan_keys.py`
prints `Sidecar.orphan_keys` = `{('parcel', 'p03'): OrphanKey(kind='parcel',
record_id='p03', record_index=2, presentation_id=None)}`, chained phantoms
`{'0p1': 3, 'p20': 4}`, the first `forge_corruption` entry carried with its
`orphan_keys`, the conflict refusal text, and an entry without the member reading
`None` / `{}`; ends `SUCCESS`.

### Gate lines

- `~/.claude/handoffs/control2/gate uv run pytest tests/reader tests/corrupters tests/test_sql.py -q`
  (shuffled, pytest-randomly default): `2813 passed in 711.33s (0:11:51)`, exit 0 —
  11.9 min. Started before two edits that followed: a refactor of
  `floor_record_index_marks`' loop (same behaviour) and docstring reflows, and the
  conflicting-source test's move to a conformant spanning source. After them, the
  touched test files were re-run: `uv run pytest tests/reader/test_forge_corruption.py
  tests/corrupters/test_chained_orphans.py tests/corrupters/test_corruption_mark.py
  tests/corrupters/test_base_writer.py tests/test_sql.py
  tests/test_version_literal_hygiene.py -q`: `216 passed in 36.20s` (0.6 min).
- `uv run pytest tests/test_version_literal_hygiene.py`: `2 passed in 0.32s`.
- Phase-end `~/.claude/handoffs/control2/gate make check` (orchestrator, on the Phase 1 tree,
  shuffled): exit 0, `9361 passed, 14 skipped, 1 warning in 1736.86s (0:28:56)`, 28.9 min.

## Phase 2 — corrupt runs record orphan keys

### Claim rows

Mutants were run by a scratch runner outside the repo
(`/tmp/claude-1000/s/529453901183/scratchpad/p2/mut.py`): it copies the file, applies
one string replacement (asserted to match exactly once), runs the deciding test with
`PYTHONDONTWRITEBYTECODE=1`, restores the copy and proves the restore with
`filecmp.cmp(..., shallow=False)` (every run printed `restored, cmp equal: True`).
Bytecode writes are off because a same-length mutant (M11) restored within one second
left a stale `spanning.cpython-313.pyc` on a first attempt; that pyc was deleted and
every mutant re-run. 18 mutants run (M14 added by the review fix), 18 killed.

| Claim part (Claim 7 / 6 / 5 as the spec's table) | Deciding test (file:line) | Mutant | Failing assertion under the mutant |
|---|---|---|---|
| the presentation variant passes C1–C20 under both key-space parameter sets the tests use, its `presentation_keys` declares `courier` and `customer`, `presentation_id` `VARCHAR` / `BIGINT` | `tests/reader/test_fixtures.py:235` `TestSpanningPresentation::test_passes_every_check_and_declares_both_kinds` (2 cases) | M11c: customer's type `INTEGER` | 2 failed: `assert {..., 'customer': 'INTEGER'} == {..., 'customer': 'BIGINT'}` |
| | same | M11b: the block drops `courier` | 2 failed: `PresentationKeysInvalidError: kind 'courier': records__courier carries a presentation_id column but no presentation_keys entry` (`assert_conformant` passes it: the kind-membership clause is the reader's `presentation_keys()` refusal, not a C-check) |
| | same | M11: the two kinds' types swapped | 2 failed in the builder: `ConversionException: Could not convert string 'CR-01' to INT64` (a crash, not an assertion; M11c is the assertion kill) |
| (5) deleted referenced `order` o02 records its own index 2; `customer` k02 and `courier` r02 record int `1002` and str `CR-02` | `tests/corrupters/test_orphan_keys.py:257` `test_deleted_referenced_records_record_their_own_keys` | M10: `run_orphan_keys` ignores `deleted_records` (today: deletes record nothing) | `assert () == (OrphanKey(...))` — right contains 3 more items |
| | same | M10b: `_least_keys` records `presentation_id` None | `OrphanKey('courier','r02',1,None) != OrphanKey('courier','r02',1,'CR-02')` |
| (7) least keys over removed copies: one operation removing every copy | `tests/corrupters/test_orphan_keys.py:297` `test_least_keys_over_conflicting_copies` (copy below / above the original) | M1 / M1b (`MIN(p)` -> `FIRST(p)`, integer / text path): **equivalent here** — the working table orders a record's copies by `presentation_id` (the column right after `record_id`), so within one operation the first removed copy is the least; both cases pass under M1 and M1b | — (killed by the next row) |
| (7) deleting both copies in two operations records one entry with the least keys | `tests/corrupters/test_orphan_keys.py:341` `test_copies_deleted_in_two_operations_record_one_least_entry` | M1: first copy instead of least, integer path | `OrphanKey('customer','k02',1,1002) != OrphanKey('customer','k02',1,5)` |
| | same | M1b: same, text path | `OrphanKey('courier','r02',1,'CR-02') != OrphanKey('courier','r02',1,'AA')` |
| | same | M3: per-operation keys without the merge (`earlier = []`) | `OrphanKey('courier','r02',1,'CR-02') != ...'AA'` (and customer 1002 for 5) |
| (7) `duplicate_rows` then `delete_rows` of one copy records nothing | `tests/corrupters/test_orphan_keys.py:322` `test_deleted_copy_whose_sibling_survives_records_nothing` | M2: recording at delete time, no end-of-run survival check | `assert (OrphanKey('order','o01',0,None),) == ()` |
| (6) a dangle records `__dangling__0`, `-1`, and the presentation mint `-1` under `BIGINT`, `__dangling__0` under `VARCHAR`; two dangle operations toward one kind share one entry | `tests/corrupters/test_orphan_keys.py:371` `test_dangle_records_its_mint` | M4: no presentation mint (`minted = None`) | `OrphanKey('courier','__dangling__0',-1,None) != ...'__dangling__0')` |
| | same | M13: each operation mints afresh (the kind's minted ids join the held ids) | left contains one more item `OrphanKey('customer','__dangling__1',-2,-2)` |
| (6) on the plain spanning fixture the dangle records no `presentation_id` | `tests/corrupters/test_orphan_keys.py:391` `test_dangle_without_presentation_id_records_no_key` | M12: a kind without the column still mints `__dangling__<n>` | `SidecarStructureError: forge_corruption entry 0 orphan_keys[0] carries presentation_id, but records__customer has no presentation_id column` |
| (6) absence domain, variant parameters: couriers holding `__dangling__0` and `__dangling__1` move n to 2 | `tests/corrupters/test_orphan_keys.py:403` `test_couriers_holding_the_mints_move_n` | M5: today's record_id-only rule (the presentation clause dropped) | `OrphanKey('courier','__dangling__0',-1,'__dangling__0') != ...'__dangling__2',-3,'__dangling__2')` |
| (6) absence domain, one held mint: k01 holding `-1` and r01 holding `__dangling__0` move n to 1 for the id, the index and the key | `tests/corrupters/test_orphan_keys.py:416` `test_a_held_mint_moves_n_to_one` | M5 | `assert (... presentation_id=-1)) == (... presentation_id=-2))` — `__dangling__0` / -1 where `__dangling__1` / -2 is expected |
| (6) absence domain, deleted holder: the record holding the would-be mint deleted before the dangle still moves n (customer to 1, courier to 2) | `tests/corrupters/test_orphan_keys.py:436` `test_a_deleted_holder_of_the_mint_still_moves_n` | M6: the column-only rule (deleted records' `presentation_id`s dropped from the domain) | `OrphanKey('courier','__dangling__0',-1,'__dangling__0') != ...'__dangling__2',-3,...)` |
| (6) absence domain, deleted source id: a source customer named `__dangling__0` (k02 renamed, the copy C1–C20 clean), deleted before a dangle toward `customer`, moves the mint to `__dangling__1` / `-2`; every orphaning cell agrees with its recorded key | `tests/corrupters/test_orphan_keys.py:478` `test_a_deleted_source_record_named_like_the_mint_moves_n` | M14: the ids this run deleted dropped from the record_id domain (`) \| set(deleted)` -> `)`) | `Right contains one more item: OrphanKey(kind='customer', record_id='__dangling__1', record_index=-2, presentation_id=None)` — the mint reused `__dangling__0` and the deleted record's key (index 1) overwrote it |
| (7) consistency guarantee: after runs of `delete_rows`, `dangle_reference` (fixed, any-kind `subject` / `head`, member id `waiters`), `duplicate_rows`, `insert_rows`, `null_cells`, `mispoint_reference` over the variant, seeds 0–3, every non-NULL reference (records fixed and any-kind columns, membership owner `record_id` and `member__<f>__id`, `history`'s `kind`/`record_id`) naming no row is recorded, its `ref_index__` equals the recorded `record_index`, every recorded id names no row; every seed orphans a cell and each scenario reaches a `ref_index__` cell | `tests/corrupters/test_orphan_keys.py:548` `test_every_orphaning_reference_agrees_with_its_recorded_key` (3 scenarios) | M7: the dangle records `-(n+2)` while writing `-(n+1)` | 3 failed, e.g. `AssertionError: (_ReferenceCell(where='records__engine__queue.prop__head', kind='customer', record_id='__dangling__0', ref_index=-1), OrphanKey(... record_index=-2 ...))`, `assert -1 == -2` |
| (7) chained run end to end: real `delete_rows` of parcel p03 records `(parcel, p03, 2)`; a chained `insert_rows` over every parcel carries run 1's entry unchanged, gives no phantom `p03`, mints every phantom index above 2 | `tests/corrupters/test_orphan_keys.py:566` `test_chained_run_end_to_end` | M9: the engine writes `()` (no orphan keys recorded) | `assert () == (OrphanKey('parcel','p03',2,None),)` |
| a run that orphans nothing writes `orphan_keys: []` | `tests/corrupters/test_orphan_keys.py:597` `test_run_orphaning_nothing_writes_an_empty_list` | M8: the engine's mark carries None (member absent) | `assert None is not None` (the parsed entry's `orphan_keys`) |

### Author-step resolutions

- **The `BIGINT` half of the absence domain.** A conformant `BIGINT` `presentation_id`
  cannot hold a negative value: the contract's only integer key spaces are the
  digit-rendered `counter` / `record_index` classes, whose `start` the schema bounds at
  0 (`uuid` and `record_id` are not integer). So no source fixture can make `customer`
  hold `-1`, and the mint's `-(n+1)` is absent from any conformant integer column by
  construction. The held mint is reached instead the way it can arise in a real run:
  an earlier operation of the same run, `mutate_cells` with a `sentinel` of `-1` on
  k01's `presentation_id` (a `MutableColumns` member), puts `-1` in the working column
  (`test_a_held_mint_moves_n_to_one`), and a following `delete_rows` of k01 carries it
  into `deleted_records` (`test_a_deleted_holder_of_the_mint_still_moves_n`). The same
  route sets r01 to `__dangling__0` for the `VARCHAR` half, so both kinds move n to
  exactly 1 in one test; both kill M5, and the deleted-holder test kills M6 on both
  kinds.
- **The variant's parameters move n to 2, not 1.** `("__dangling__", 1, 0)` is
  contiguous: r01 holds `__dangling__0`, r02 `__dangling__1`, and no counter parameter
  puts exactly one courier on a mint (any width pads both; any prefix renders a digit
  suffix). `test_couriers_holding_the_mints_move_n` asserts the n the parameters imply
  (2, `-3`), which also shows n stepping past two consecutive held mints; the n-to-1
  statement is decided by the in-run route above. With r01 deleted first, r02 still
  holds `__dangling__1` and the deleted r01 holds `__dangling__0`, so n is 2 again; the
  column-only mutant M6 drops to 0.
- **Dangle ids avoid ids this run deleted** (source-step extension; review fix). The
  review found the clause untested and claimed unreachable. It is reachable through
  source data: `record_id` is opaque, so a conformant source can name a record
  `__dangling__0`. Deleting it removes it from the working column; without the clause
  the dangle mints the same id, and since `run_orphan_keys` keeps one entry per
  `(kind, record_id)` the deleted record's key (index 1) overwrites the mint's (`-1`):
  the dangled cells' `ref_index__` then disagrees with the recorded index, breaking the
  consistency guarantee. (Not a duplicate the reader refuses, as the source step
  stated: the mutant run shows one entry, the overwrite.) Options: (a) keep the clause
  and test it through a renamed source record, (b) remove it as speculative. (a)
  chosen: (b) ships a reachable inconsistency in the recorded keys. Decided by
  `test_a_deleted_source_record_named_like_the_mint_moves_n` (its source renames k02
  in every VARCHAR cell, `history`'s encoded `customer:k02` values included, and
  asserts C1–C20 before the run); M14 killed, restore proven with `cmp`
  (`PYTHONDONTWRITEBYTECODE=1`). 18 mutants run, 18 killed.

### Golden regeneration under the structural checker

`FORGE_REGENERATE_GOLDENS=1 uv run pytest tests/corrupters/test_golden_output.py -q`:
`145 failed, 147 passed in 183.72s` (every case's `base.json` rewritten; `git status`
lists 145 `base.json`, no `run.jsonl`, no `defects.json`).

Checker: `/tmp/claude-1000/s/529453901183/scratchpad/golden_checker.py OLD NEW`
(scratch, outside the repo). It parses every case's old and new `base.json`, removes the
run's own (last) `forge_corruption` entry's `orphan_keys` from the new one (failing if
absent, not a list, or already present in the old), and fails on any remaining
difference; it fails on any byte change to `run.jsonl` or `defects.json` and on an
added or removed case. OLD is a copy of the committed goldens taken before
regeneration (`/tmp/claude-1000/s/529453901183/scratchpad/golden_old`).

Planted out-of-scope change first (a copy of the regenerated goldens with
`bed-delete-patient`'s run entry `code_version` set to `9.9.9`):

```
emptiness differs from defects.json's orphaning defects (0): none
FAIL (1):
  bed-delete-patient: base.json differs outside the run's orphan_keys
checker exit: 1
```

On the regeneration:

```
cases: 145
non-empty orphan_keys (22): bed-dangle-clustered(1), bed-dangle-count(2), bed-dangle-membership(1), bed-dangle-queue-reference(1), bed-delete-engine-kind(1), bed-delete-patient(1), cspan-dangle-engine-kind(1), cspan-dangle-patient(2), cspan-delete-ward(1), dspan-dangle-engine-fixed(1), dspan-dangle-order(2), dspan-dangle-parcel(1), dspan-delete-customer(1), hs-composed-canonical-order(1), hs-composed-cross-operation(1), hs-composed-heal(1), hs-dangle-membership(1), hs-dangle-rate(1), hs-delete-count(2), hs-delete-entity-scoped(1), hs-delete-pinned(1), hs-delete-referenced(1)
empty orphan_keys (123)
emptiness differs from defects.json's orphaning defects (0): none
PASS: every change is confined to the run entry's orphan_keys
checker exit: 0
```

Every case with a `dangling_reference` or a records `deleted_row` defect shows a
non-empty list, every other case `[]`. Then
`uv run pytest tests/corrupters/test_golden_output.py -q` without the variable:
`292 passed in 184.39s` (3.1 min).

### Source-step notes for the author step

- `customer_start -1` is refused by the vendored schema (`key_space.start` minimum 0,
  raised by `write_emit`'s schema validation), so a conformant counter cannot put
  `-1` on a `BIGINT` customer key; the author step states its nearest choice.
- `("__dangling__", 1, 0)` puts `__dangling__0` on r01 **and** `__dangling__1` on r02
  (the counter is contiguous), so a courier dangle moves *n* to 2, not 1 (the demo
  shows `__dangling__2`, `-3`). Both variants pass C1–C20 (`(1001, "CR-", 2, 1)` and
  `(1001, "__dangling__", 1, 0)`, checked by a scratch run of `validate`).

### Gate lines

- `uv run pytest tests/corrupters/operations/test_delete_rows.py
  tests/corrupters/operations/test_insert_rows.py
  tests/corrupters/operations/test_dangle_reference.py tests/corrupters/test_engine.py
  tests/corrupters/test_chained_orphans.py`: `109 passed in 87.15s` (1.5 min).
- `uv run pytest tests/test_version_literal_hygiene.py -q`: `2 passed in 0.33s`.
- `~/.claude/handoffs/control2/gate uv run pytest tests/corrupters tests/reader
  tests/recipes tests/qa -q` (shuffled): `2 failed, 3325 passed in 931.79s (0:15:31)`
  (15.5 min). The two failures were `tests/corrupters/test_corruption_mark.py`'s
  Claim-47 tests, whose `_mark_of` expected the run's own mark to carry
  `orphan_keys=None` (Phase 1's state); migrated to `()` (a typo run orphans nothing,
  so its entry records `[]`). Re-run: `uv run pytest tests/corrupters/test_corruption_mark.py`
  `16 passed in 9.72s`.
- Every marked-bundle test outside the area (`tests/test_notices.py`,
  `tests/test_cli_corrupted_bundle.py`, `tests/playback/test_marked_bundle.py`,
  `tests/incremental/test_corrupted_drip.py`, the four modes'
  `test_corrupted_bundle.py`, `tests/exporters/base/test_duplicate_rows.py`) plus
  `test_corruption_mark.py` and `test_version_literal_hygiene.py`, through the gate:
  `263 passed in 54.67s` (0.9 min).
- Author step: `uv run pytest tests/corrupters/test_orphan_keys.py
  tests/reader/test_fixtures.py -q`: `31 passed in 33.87s` (0.6 min);
  `uv run pytest tests/test_version_literal_hygiene.py -q`: `2 passed in 0.32s`.
- Author step: `~/.claude/handoffs/control2/gate uv run pytest tests/corrupters
  tests/reader tests/recipes tests/qa -q` (shuffled): `3344 passed in 963.27s
  (0:16:03)`, exit 0 (16.1 min).
- Fix cycle 1 (M14 test): `uv run pytest tests/corrupters/test_orphan_keys.py
  tests/corrupters/operations` (shuffled): `450 passed`.
- Phase-end `~/.claude/handoffs/control2/gate make check` (orchestrator, on the fixed Phase 2
  tree, shuffled): exit 0, `9379 passed, 14 skipped, 1 warning in 1762.41s (0:29:22)`,
  29.4 min. (A first run on the pre-fix tree was stopped by PID at about 2 min, since
  the fix cycle needed a fresh run.)

## Phase 3 — `defects.json` version 3

### Claim rows

Mutants were run by a scratch runner outside the repo
(`/tmp/claude-1000/s/529453901183/scratchpad/p3/mut/run_mutants.py`): it copies the
file, applies one string replacement (asserted to match exactly once), runs the
deciding test with `PYTHONDONTWRITEBYTECODE=1` and `-p no:cacheprovider`, restores the
copy and proves the restore with `cmp` (every run printed `restored cmp=True`). 8
mutants run, 8 killed.

| Claim part (Claim 7, defects.json half) | Deciding test (file:line) | Mutant | Failing assertion under the mutant |
|---|---|---|---|
| every `dangling_reference` carries the run entry's key for its sentinel, of a kind its column can reference; every records `deleted_row` whose id is gone carries its id's entry (both k01 copies, deleted in two operations, the least key); the deleted o01 copy whose sibling survives, the membership `deleted_row` and every other defect carry none; every entry is carried; the report's `OperationOutcome` defects carry the same keys | `tests/corrupters/test_orphan_keys.py:655` `test_manifest_orphan_keys_equal_the_run_entry` | M3: attaching at operation time, before the survival check (the keys from `minted_orphans` and every `deleted_records` entry, no end-of-run filter) | `assert {'kind': 'order', 'record_id': 'o01', 'record_index': 0} == None` (the o01 copy whose sibling survives) |
| | same | M4: attaching to every `deleted_row` (an unrecorded or membership deletion gets a key) | `assert {'kind': 'membership__engine__queue__waiters', 'record_id': '?', 'record_index': 0} is None` |
| `DEFECT_MANIFEST_VERSION` is 3 and the built manifest is stamped 3 | `tests/corrupters/test_manifest_models.py:361` `test_built_manifest_is_version_three` | M5: the constant stays 2 | `assert 2 == 3` |
| an `OrphanKeyModel` round-trips with an int, a str and no `presentation_id` (None omitted from the dump, int stays int, str stays str) | `tests/corrupters/test_manifest_models.py:372` `test_orphan_key_model_round_trips` (3 cases) | M6: `presentation_id: str \| None` | the `int` case fails at construction: `ValidationError: 1 validation error for OrphanKeyModel presentation_id` (a refusal, not an assertion; the other two cases pass) |
| a written manifest omits `orphan_key` on a defect without one (and a None `presentation_id`), carries no `null`, and reads back None | `tests/corrupters/test_manifest_models.py:390` `test_written_manifest_omits_absent_orphan_keys` | M1: dumping without omitting None | `assert 'null' not in '{"code_vers...` |
| the schema drift guard passes on the regenerated schema | `tests/corrupters/test_manifest_models.py:416` `test_schema_drift_guard` | M7: `orphan_key` without a default (required) | `AssertionError: defect_manifest.schema.json is stale` |
| the checked-in schema names `orphan_key` and does not require it; an orphan key requires kind, record_id, record_index | `tests/corrupters/test_manifest_models.py:442` `test_schema_names_orphan_key_as_optional` | M8: the checked-in schema's `required` gains `orphan_key` | `assert 'orphan_key' not in ['class', 'rule', 'impact', 'location', 'orphan_key', 'defect_id']` |
| two record sets equal but for one record's `orphan_key` get the same `defect_id`s, canonical order and counts; the built defect carries the key | `tests/corrupters/test_manifest_build.py:181` `test_orphan_key_is_outside_identity_order_and_counts` | M2: `orphan_key` in the id payload | `assert ['46b3d0a1051...119e328b9582'] == ['46b3d0a1051...fe1514b79a2b']` |

### Golden regeneration under the structural checker

`FORGE_REGENERATE_GOLDENS=1 uv run pytest tests/corrupters/test_golden_output.py -q`:
`145 failed, 147 passed in 181.75s` (`git status` lists 145 `defects.json`, no
`base.json`, no `run.jsonl`).

Checker: `/tmp/claude-1000/s/529453901183/scratchpad/p3/golden_checker_p3.py OLD NEW`
(scratch, outside the repo; adapted from Phase 2's). OLD is a copy of the committed
(Phase 2) goldens taken before regeneration
(`/tmp/claude-1000/s/529453901183/scratchpad/p3/golden_old`). It fails on an added or
removed case; any byte change to `run.jsonl` or `base.json`; an old version other than
2 or a new one other than 3; any `defects.json` difference outside `defects[]`; a defect
count change; any defect difference other than an added `orphan_key` (so `defect_id`,
order and every other member are unchanged); an `orphan_key` on a defect other than a
`dangling_reference` or a records `deleted_row`; a `dangling_reference` without one; a
records `deleted_row` whose key presence disagrees with its `(kind, record_id)` being in
the run's `base.json` `orphan_keys`, or whose key names another id; a key unequal to the
run entry's; a run-entry key no defect carries.

Planted out-of-scope change first (a copy of the regenerated goldens,
`/tmp/claude-1000/s/529453901183/scratchpad/p3/planted`, with an `orphan_key` added to
`bed-distort-gap`'s first defect, an `interval_gap`):

```
cases: 145
cases with orphan_key defects (23), 32 defects
  ...
FAIL (2):
  bed-distort-gap: defect 0 (interval_gap): orphan_key on a non-orphaning defect
  bed-distort-gap: defect 0 (interval_gap): orphan_key {'kind': 'x', 'record_id': 'y', 'record_index': 0} != run entry None
exit=1
```

On the regeneration:

```
cases: 145
cases with orphan_key defects (22), 31 defects
  bed-dangle-clustered(1), bed-dangle-count(2), bed-dangle-membership(1), bed-dangle-queue-reference(1), bed-delete-engine-kind(1), bed-delete-patient(1), cspan-dangle-engine-kind(2), cspan-dangle-patient(5), cspan-delete-ward(1), dspan-dangle-engine-fixed(1), dspan-dangle-order(3), dspan-dangle-parcel(1), dspan-delete-customer(1), hs-composed-canonical-order(1), hs-composed-cross-operation(1), hs-composed-heal(1), hs-dangle-membership(1), hs-dangle-rate(1), hs-delete-count(2), hs-delete-entity-scoped(1), hs-delete-pinned(1), hs-delete-referenced(1)
PASS: every change is defect_manifest_version 2 -> 3 and orphan_key on orphaning defects; run.jsonl and base.json byte-identical
exit=0
```

The 22 cases are exactly Phase 2's 22 non-empty `orphan_keys` cases (every run-entry
key is carried by a defect; a case with more defects than keys has several dangles
sharing one sentinel). Then the golden test without the variable ran inside the area
gate below.

### Gate lines

- `uv run pytest tests/corrupters/test_manifest_models.py
  tests/corrupters/test_manifest_build.py tests/corrupters/test_orphan_keys.py -q`
  (shuffled, after `ruff format`): `78 passed in 36.13s` (0.6 min).
- `uv run pytest tests/test_version_literal_hygiene.py -q`: `2 passed in 0.32s`.
- `uv run pytest tests/corrupters tests/recipes tests/qa -q` (plain, shuffled; includes
  `test_golden_output.py` without `FORGE_REGENERATE_GOLDENS`): `2342 passed in 824.57s
  (0:13:44)`, exit 0 (13.7 min).
- Demo `docs/sprints/defects-visible-2/demos/phase_3_manifest_v3.py`: exit 0, `SUCCESS`.
- Phase-end `~/.claude/handoffs/control2/gate make check` (orchestrator, on the Phase 3 tree,
  shuffled): exit 0, `9386 passed, 14 skipped, 1 warning in 1789.32s (0:29:49)`, 29.8 min.

## Sprint end

- Sprint-end `make check`: Phase 3's run stands (control's ruling on the plan's lever).
  After 8019919 only `docs/sprints/` changed: `git diff --stat 8019919..HEAD` lists
  `docs/sprints/defects-visible-2/review.md` (and this section). That run: exit 0,
  `9386 passed, 14 skipped, 1 warning in 1789.32s (0:29:49)`.
- `/review-sprint`: APPROVED-WITH-NOTES, 0 blockers, 10 observations
  (`review.md`). Its coverage run, `~/.claude/handoffs/control2/gate uv run pytest
  tests/corrupters tests/reader tests/test_sql.py --cov=... -q` (shuffled): exit 0,
  `2838 passed in 1085.31s (0:18:05)`, TOTAL 99%. `pre-commit run --all-files`: exit 0.
- Demos twice (orchestrator): each of the three exits 0 both runs; outputs identical
  modulo temp paths.
- Published-world identity compare: `REPO=<worktree>
  ~/.claude/handoffs/s5-design/clean-identity/run_all.sh compare` on 8019919, each run
  `gate --exclusive timeout 300`: 22 runs, every line `match`, status 0; peak max
  1.28 GiB (nhs/source), every peak under 4 GiB; THP `always [madvise] never`. Per-run
  lines: `~/.claude/handoffs/s5-design/clean-identity/logs/compare-baseline.txt`.
- `git diff 29123ea -- tests/integration`: empty.
