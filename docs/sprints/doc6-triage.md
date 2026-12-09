# Doc 6 step-0 triage: the corrupters

This triage ran before Doc 6's `/arch-design`. Doc 6 covers:

- `src/fabulexa_forge/corrupters/`: the engine, selection, the operations, the
  manifest, the base writer and `validate`;
- `fabulexa-forge corrupt`;
- the 27 corrupt recipes under `examples/recipes/corrupt/`;
- the author guide `.claude/skills/corrupt-config/SKILL.md`.

The branch `triage/doc6` (from c6245ab) moved the corrupter fixtures onto the
declaration builder and removed the ledger entries that now pass. It then
classified every in-scope test that still fails, probed the forward constraints
on synthetic emits and measured one corruption of the real emit. It changes
nothing in `src/`.

## Result

| | Before | After |
|---|---|---|
| In-scope files under `--runxfail` | 722 passed, 94 failed, 59 errors | 808 passed, **67 failed** |
| Port ledger (whole tree) | 320 entries | 234 entries |
| In-scope ledger entries | 153 (+4 demo presets, section 5's) | 67 (+4) |
| `make check` (whole tree, on aa4b30d) | — | 7,106 passed, 230 xfailed, 18 skipped, 0 failed |

- Before the migration, 118 of the 153 in-scope failures stopped at
  `write_emit(tables=...)` in `build_history_series` and
  `build_membership_intervals`. Another 30 stopped at `base.json` not found:
  test-local wrappers call the ported `build_spanning` without creating the
  directory it writes into. The other 5 were renamed spanning variants (4) and the
  datasets pack (1).
- 86 ledgered tests now pass and are off the ledger, all in scope (listed under
  "Ledger entries removed"). No test outside the scope changed state: the whole-tree
  `make check` passed with exactly the remaining 234 entries (230 xfailed, 4 skipped).
- Every in-scope ledger entry that remains fails. No test that passed before the
  migration fails now.

**Five causes need a change to `src/`** (causes 4, 5, 6, 7 and 9 below). Causes 5
and 6 are hidden behind test-side renames today, and cause 4 hides 45 more
failures. They were found by probing: the probe applied the renames in a scratch
copy and ran again. Cause 9 is a measured performance defect, not a test failure.

## Fixture modules moved

- `tests/reader/_fixtures_build.py`: `build_history_series` and
  `build_membership_intervals` now write through `write_emit` from type and
  engine-kind declarations. Same names, signatures and scenarios (every id, time
  and value). The literal column lists, DDL helpers and `_populate_*` writers they
  used are deleted; nothing else called them. The section comment above the two
  builders lists what the contract forced (decision 1).
- Test-local wrappers create the emit directory before calling `build_spanning`:
  `test_engine._spanning_emit`, `test_agreement._run_and_agreement_sets`, the six
  `test_cli_corrupt` tests and `test_corrupt_source`.
- `tests/corrupters/_helpers.py` is not rewritten (decision 3).
- The corrupt recipes still run on `build_membership_intervals`; they move to the
  bed world in Doc 6 (§ The corrupt recipes over the bed world).

## Decisions

1. **The corrupter fixtures follow the Doc 4/5 mapping rules, with one new rule for
   a second author collection.**
   - `actor` and `doctor` become listed-origin dimension types.
   - The author collection `actor.appointments` becomes `actor`'s
     `capacity__holders`. That makes `actor` a unit-capacity type: one unit, none
     allocated, not retiring, and a declared fifo queue, which the schema requires
     of every unit-capacity type. No queue row exists (`capacity__queue` is NULL),
     and a zero-row `engine__queue` is declared because `capacity__queue`
     references it. The element columns (`elem__slot`, `member__doctor__*`) carry
     over verbatim.
   - **`actor.oncall` moves whole to its own zero-record unit-capacity type
     `oncall`.** A type's collections are the engine's, and `actor`'s
     `capacity__holders` is taken. The oncall owners (a002–a008) never had a
     records row, so only the owning kind's name changes; every interval, element
     value and member reference is kept.
   - Options considered:
     - an occupying lifecycle on `actor`, giving `presence__claims` and the roles
       collections. It lost because it adds lifecycle seed series to `history`,
       which shifts every family-C population, and C18 constrains the roles
       elements.
     - `engine__queue.waiters`. It lost because those rows are engine-owned and
       tell a queue story the intervals do not have.
   - What would change the call: Doc 6 moving the `distort_intervals` tests onto
     the bed world (decision 4 of the design list), after which `oncall` goes.
2. **The corrupter fixtures write creation seeds and pass conformance.** The
   corrupter refuses a non-conformant source, and `TestHistorySeries` asserts
   conformance. So the capacity block's three tracked columns get seed rows on
   a001 at its creation (10). This departs from the Doc 5 adapter's decision 4
   (no seeds) for the same reason Doc 5 gave: the tests decide.
3. **`tests/corrupters/_helpers.py` is inventoried, not rewritten.**
   - It writes no emit. It builds in-memory `TableSpec` / `Sidecar` values that
     each operation test shapes for itself. Its `sidecar()` passes empty `types`,
     `lifecycles` and `engine_kinds` registries.
   - 17 test files use it, about 550 tests, all passing. 13 of those files carry
     about 170 references to format-13 author collections (`membership__patient__visits`,
     `membership__actor__oncall` and four more), and 3 carry about 27
     `_type`-suffixed column references. `column_spec` cannot express `engine_written`,
     `references_kinds` or `ids_of_kind_in`.
   - Options considered:
     - Rewrite every spec onto declarations now. It lost: it turns about 550 green
       tests red on table names that each operation's port renames anyway, and it
       invents a collection mapping per test.
     - Add a declaration-backed `declared_sidecar()` now. It lost: with no caller
       it is dead scaffolding (Principle 8).
     - Inventory now and port with the operations (chosen). The port adds the
       declaration-backed constructor when the first operation reads a registry,
       and moves each file over in that operation's phase. It is estimated below.
   - What would change the call: control ruling that the brief's step 1 requires
     the rewrite in triage. **This defers part of the brief's step 1, so it is
     raised with control (escalation kind 4).**
4. **Tests whose configs name the old spanning kinds are left failing, not
   re-pointed.** 19 tests run `records__actor` / `records__doctor` configs on
   `build_spanning`, which the reader port rebuilt as `ward` / `patient`. The
   probe pointed them at `build_history_series` (the old spanning scenario's
   superset): all but two then pass once the locator defect is lifted. Choosing
   each test's fixture (history series, bed world or spanning) is the port's call.
5. **The gap probes, the fold measurement and the profile are scratch, not
   committed tests.** The design decides what each constraint's test asserts. The
   probes show what today's code does.
6. **The real-emit config was cut after the first run.** `drop_events` at
   `rate: 0.01` (about 9,000 events) ran 842 s, CPU-bound with a 2.23 GB peak, and
   was stopped by PID. A profile on a 60k-row synthetic emit puts the time in a
   per-defect scan of the whole `history` table (cause 9), about 7 h at that
   amount. The second run uses `count: 50`. Both runs are recorded.
7. **The `datasets` entry stays ledgered, under section 5.**
   `test_shipped_manifest_version_agreement` fails because the shipped dataset
   manifest (`src/fabulexa_forge/datasets/manifest.yaml`) lists `saas-billing`,
   `nhs` and the other packs at `base_format_version: 13`. No pack runs `corrupt`.
   It clears when section 5 publishes format-15 packs.
8. **The counting script was proven before its real run.** On the synthetic
   security-logs-shaped emit it asserts four `c` events on every duplicated host.
   The mutant (the same duplicated ids against the clean emit) fails that
   assertion.

## Shapes that no longer exist or the contract does not allow (noted, not invented)

- **Author collections.** `actor.appointments` and `actor.oncall` are now
  engine-written `capacity__holders` collections (decision 1). Five recipes, 17
  agreement tests, 6 engine tests and 2 `distort_intervals` tests name the old
  tables (cause 1).
- **`prop__<kind>_type` as a sub-type discriminator.** `prop__actor_type` stays a
  plain enum-domained constant column, the shape `_is_enum_discriminator` still
  treats as a discriminator (forward constraint 1).
- **A `history` row past `slice_at`.** `history_series` keeps `name`
  "Alice-future" at 150 with `slice_at` 100: the scenario uses it for the C6
  pre-slice gate. The contract bounds `history` by `sim_time <= slice_at`
  (`contract/base-format.md` § `history`, Row order). No conformance check reads
  the bound. The recipe `clock-skew-and-collisions` collides onto that row.
- **Zero-width membership intervals.** `membership_intervals` keeps five rows with
  `left_sim_time = joined_sim_time` (a002 and a003's first rows, a005 and a008's
  two rows): the scenario uses them as "in no population". The contract says a
  member that joins and leaves within one instant has no row (§ Membership-category
  tables, Join order). Conformance passes them.
- **The C14 sub-type check.** The harness comment on
  `failing_checks_in_manifest_vocabulary` still explains the vocabulary by a
  "sidecar-only sub-type check" C14, which format 15 does not have.

## Remaining failures by root cause

| # | Cause | Count | Example | Where it raises or asserts | Kind |
|---|---|---|---|---|---|
| 1 | Configs name the format-13 author collections `membership__actor__appointments` and `membership__actor__oncall`, now `membership__actor__capacity__holders` and `membership__oncall__capacity__holders`. | 39: agreement 17, recipes 14 (7 recipes × 2 gates), engine 6, `distort_intervals` 2 | `test_agreement.py::test_mispoint_reference_containment_holds[mispoint_constrained]` | `corrupters/validate.py:860` `CorruptValidationError` (table not in this emit); `reader/emit.py:424` catalog error | mechanical, but causes 4, 6 and 9 sit behind it |
| 2 | Configs and assertions written for the old spanning kinds (`records__actor`, `records__doctor`) run on the ported `build_spanning` (`ward`, `patient`, engine kinds). | 19: engine 12, agreement 4, CLI 2, integration 1 | `test_engine.py::test_corrupt_emit_end_to_end` | `corrupters/validate.py:860`; `reader/emit.py:390`; `test_engine.py:316`; `test_cli_corrupt.py:69`, `:100` (rc 1) | mechanical (choose each test's fixture); causes 4 and 5 sit behind it |
| 3 | `test_refuses_non_conformant_source` names spanning variants that were renamed (`c4_wrong_history_type`, `c5_prop_missing`, `c7_half_null_member`, `schema_mismatch`). | 4 | `test_engine.py::test_refuses_non_conformant_source[c5_prop_missing]` | `test_engine.py:185` `KeyError` | mechanical (pick the current variants, e.g. `c4_history_column_type`) |
| 4 | **The `defects.json` locator grammar rejects `__` inside a kind or property.** `manifest_build._TABLE_NAME_RE` matches `records__<id>` and `membership__<id>__<id>` with single-underscore identifiers. Every format-15 membership table (`…__capacity__holders`, `…__roles__bound`, `membership__engine__…`) and every engine-kind records table fails. So no corruption of a membership table or an engine kind can write its manifest. | 2 now; **45 more** once cause 1 and 2 are renamed (probe) | `test_corrupt_recipes.py::test_corrupt_recipe_run_and_assert[target-glob-and-record-kind]` | `corrupters/manifest_build.py:73` `CorruptError: malformed locator table 'membership__actor__capacity__holders'` | **code port** (forward constraint 7) |
| 5 | **Impacts never name C17–C20.** Duplicating a referenced record fails C17; the manifest declares `beyond-c1-c12`. | 0 now; 1 behind cause 2 (probe) | `test_engine.py::test_corrupt_emit_end_to_end` once re-pointed | `test_engine.py:124` (`{…, 'C17'} <= {…}`) | **code port** (forward constraint 2) |
| 6 | **`distort_intervals` counts `join_index` as an element field.** § Member timelines defines element fields as "all columns other than `fork_path`, `record_id`, `joined_sim_time`, `left_sim_time`", so each row becomes its own timeline and `overlap` finds no pair. | 0 now; 3 behind cause 1 (probe) | `test_distort_intervals.py::test_fixture_is_c1_c12_conformant_and_yields_documented_populations` | `test_distort_intervals.py:489` (9 timelines, expected 7); recipe `interval-overlap-and-gap` (`overlapping_interval` 0, expected 2) | **code port** (no forward constraint names it) |
| 7 | **`delete_rows` declares C9 for a pinned id with zero surviving rows.** Format-15 C9 admits a listed id with no row. | 1 | `test_corrupt_recipes.py::test_corrupt_recipe_agreement_set_equality[hard-deleted-parents]` | `test_corrupt_recipes.py:168` (validate `{C6, C10, C13}`, manifest `{C6, C9, C10, C13}`) | **code port** (plan section 1) and a recipe premise |
| 8 | The recipe `mutate-out-of-domain` expects `C12` beside `C16`, from format 13, when an out-of-domain value on a sub-type discriminator broke C12 (`actor_subtype_undeclared`, deleted in 2b99983). The code declares `C16` alone. | 1 | `test_corrupt_recipes.py::test_corrupt_recipe_run_and_assert[mutate-out-of-domain]` | `recipes/_harness.py:605` | mechanical expectation, tied to forward constraint 1 |
| 9 | Not a test failure: **`corrupt` is O(defects × `history` rows).** `_impact.resolve_c6_anchor` and `_history_has_genesis_row` scan the whole working `history` table in Python for each defect. | 0 (measured) | 600 dropped events on a 60k-row emit: 108 s, 99% in those two functions | `corrupters/operations/_impact.py:670`, `:932` | **code port** (performance, measured) |
| 10 | The shipped dataset manifest lists v13 packs. | 1 | `test_manifest_hygiene.py::test_shipped_manifest_version_agreement` | `test_manifest_hygiene.py:76` | section 5's format-15 pack, not Doc 6 |

Total: 67 (39 + 19 + 4 + 2 + 1 + 1 + 1).

**Behind the renames.** In a scratch copy, causes 1 and 2 were renamed (the two
collections to their new names, the spanning-kind tests onto
`build_history_series`) and the locator regex was loosened. 56 of the 67 then
pass. The 11 left are causes 3, 5, 6 (2), 7 and 8, and three expectations that
follow from decision 1:

- `test_class_targeted_config_corrupts_every_resolved_table` now also resolves
  `records__engine__queue` (the zero-row engine kind decision 1 declares). Should a
  `category: records` selector pool engine kinds? That is a design question
  (item 3).
- `target-glob-and-record-kind` pools 2 member references, not 11: `record_kind:
  actor` no longer includes the oncall rows.
- `interval-overlap-and-gap`: cause 6.

## Forward constraints

Every constraint in `corrupters.md` § Forward constraints, matched to the causes
and to what the probes showed on today's code.

1. **The `prop__<kind>_type` drift exclusion.** Confirmed, no failing test.
   `schema_drift` refuses `drop: [prop__actor_type]` ("not a drift-eligible payload
   column") because `prop__actor_type` is enum-domained. The test that encodes
   the exclusion passes
   (`test_validate_config.py::test_drift_columns_non_structural_rejects_enum_domains_discriminator`);
   the port rewrites it to assert the opposite. Cause 8 is a related trace of the
   retired sub-type axis.
2. **Operations and the manifest over the registries, `engine__` names and
   C17–C20.** Confirmed. Probes on `history_series`:

   | Operation | Validate fails | Manifest declares |
   |---|---|---|
   | `duplicate_rows` on a referenced record (d001) | C17 | `beyond-c1-c12` |
   | `dangle_reference` on a records reference (`prop__doctor_id`) | C17 | `beyond-c1-c12` |
   | `delete_rows` of a referenced record (d001) | C6, C10, **C17** | C6, C10 |
   | `duplicate_rows` on a membership row | C20 (repeated `join_index`) | `beyond-c1-c12` |
   | `schema_drift` rename of engine-written `prop__capacity__units` | C11, **C12**, C13 | C11, C13 |
   | `null_cells` on engine-written `prop__capacity__units` | C6 | C6 |
   | `duplicate_rows` on `generated` records (real emit, § Measurement) | C17, **C19** (shared `origin_number`) | `beyond-c1-c12` |

   - Cause 4 is the `engine__` half: no operation on an engine kind or any
     membership table can write its manifest.
   - Cause 5 is its one failing test.
   - **The agreement gate cannot see C17–C20.** `failing_checks_in_manifest_vocabulary`
     (`tests/recipes/_harness.py:57`) intersects validate's failures with C1–C13
     and C16. So every containment and set-equality test passes while C17 and C20
     go undeclared. For example `rowset_containment_holds[delete_referenced_doctor_c10]`
     passes, while the probe shows that deletion fails C17. The port widens the
     vocabulary with the manifest.
3. **The `history_series` fixture.** Retired: ported (decision 1), its five
   `TestHistorySeries` checks pass and are off the ledger. Its shape still carries
   the post-slice row and, in `membership_intervals`, the zero-width rows (§ Shapes).
4. **Identity columns outside corruption.** Holds in code; no failing test.
   - Every operation refuses `origin`, `origin_number`, `record_index` and
     `join_index`: `schema_drift` rename or drop, `null_cells` and `mutate_cells`
     sentinel.
   - `insert_rows` gives a phantom the next dense `record_index` and `origin`
     `listed`.
   - What is left is the invariant's text: invariant 26 names only `record_index`
     and `ref_index__*`. It should also name `origin`, `origin_number`,
     `ref_kind__*` and `join_index`, with negative tests for each.
   - Related, and not under this constraint: `distort_intervals` *reads*
     `join_index` as an element value (cause 6).
5. **The row-state-events fold squares a duplicated records row.** Confirmed on
   the bed world, with `records__team` t001 duplicated (n = 2), through the CLI:

   | | Clean | Duplicated |
   |---|---|---|
   | stream, `properties: [name]` | `c` 1, `u` 2 | **`c` 4, `u` 4** |
   | stream, `properties: []` | `c` 1, `u` 2 | `c` 2, `u` 2 |
   | source event log (`events` over `team`) | `create` 1, `update` 2 | **`create` 4**, `update` 2 |

   Source's event log squares too, so the fix serves stream, source and playback.
   The real-emit size is under § Measurement.
6. **`row_census` is copied unchanged.** Confirmed: after `duplicate_rows` on
   `records__doctor`, the output census says 3 rows while `tables[].rows` and the
   table hold 4. No test. The real emit carries a census.
7. **Conformance does not detect four defects, and accepts a second fixed table.**
   What today's operations inject and which contract text each breaks, as far as
   the triage can see. Ruling on them is the design's job.

   | Defect | Injected by | Validate | Declared | Contract text it breaks |
   |---|---|---|---|---|
   | Tied `history` rows | `shift_sim_time` `collide`; `duplicate_rows` on `history` | passes | `beyond-c1-c12` | § `history`: "`sim_time` is strictly increasing within a series" and "Consecutive rows in a series always differ in `value`" |
   | A NULL write after creation | `null_cells` on an untracked or constant `prop__` cell | passes | `beyond-c1-c12` | § `history`, NULL is layer-scoped: "an illegal property value — producers reject NULL creation fills and NULL writes". Weak: a records NULL also reads as "property absent" (§ Records, columns 10..), which a never-supplied property legitimately is. On a tracked column C6 catches it. |
   | An exact duplicate row | `duplicate_rows` exact, on records or `history` | passes (records unreferenced and unpinned; `history`) | `beyond-c1-c12` | Records: "one row per `(fork_path, record_id)`" (§ Required tables) and "`record_index` is dense … none repeated" (§ Dense record index). `history`: the strictly-increasing rule. **A membership duplicate is no longer invisible: it fails C20** (and is declared `beyond-c1-c12`, constraint 2). |
   | A zero-width membership interval | no shipped operation (`gap` keeps `left' ≥ joined + 1`, `overlap` and `left_before_join` are strict). The `membership_intervals` fixture carries five. | passes | — | § Membership-category tables, Join order: "A member that joins and leaves within one instant has no row" |
   | A second `fixed` table | no operation (tables are never added) | schema and C3 accept it (probe: an `audit_log` fixed table passes all 19 checks) | — | § Required tables: `fixed` is "exactly one", `history`; "Tables MUST NOT exist beyond these three categories" |

   None of these is a C-procedure clause, and `conformance.md` § Boundaries says
   a checker for them "would be a separate checker, not an extension of
   `validate`". So the likely ruling is to declare them under a renamed
   "beyond" sentinel, not to add checks. The design decides.
8. **The manifest names membership tables by pattern.** Confirmed and wider than
   the constraint says: cause 4 rejects engine-kind records tables too
   (`records__engine__decision`), not only ambiguous membership names.
9. **The corrupt recipes inherit `member__doctor__id`.** Confirmed: five recipes
   (`null-and-dangle`, `target-glob-and-record-kind`, `half-null-pair`,
   `point-in-time-dangle`, `mispoint-reference`) plus `mutate-sentinel-and-case`
   (`elem__slot`) name the remapped collection; `interval-overlap-and-gap` and
   `inverted-intervals` name the oncall one (cause 1).

**From the plan's section 1:**

- **C9 for a pinned id with zero surviving rows.** Cause 7, one failing test
  (`hard-deleted-parents`).
- **The "undeclared actor sub-type" impact.** Already gone:
  `actor_subtype_undeclared` and its uses in `duplicate_rows.py` and
  `mutate_cells.py` were deleted in 2b99983 (reader-over-registries, Phase 3).
  Its one trace is cause 8, the recipe that still expects the C12 it declared.

**Constraints with no failing test:** 1 (drift exclusion), 4 (identity columns),
5 (fold), 6 (`row_census`) and 7 (conformance gap). The sub-type impact is
already deleted. **Causes
that match no constraint:** 6 (`distort_intervals` reads `join_index`), 9
(`corrupt`'s per-defect `history` scan) and 10 (datasets, section 5).

## The corrupt recipes over the bed world

What each of the 27 needs from the bed world (`tests/recipes/_recipe_fixture.py`).
The bed world has `patient` (tracked `status`; `name`, `dob`; references `doctor`
and two `staff`), `doctor` (one row), `staff` (`staff_type`), `admission`, `team`
(tracked `status` and `shift`; unit capacity), `bed` (unit capacity), and
`engine__queue` with waiters on q002. Its pin is `patient` p001, `slice_at` is 3
days, and its enum domains are `patient.status`, `team.status`, `team.shift` and
`engine__queue.serves`.

| Recipe | Today | Needs from the bed world |
|---|---|---|
| `category-null-cells` | `category: records`, `prop__name` | as is: `patient`, `doctor`, `staff`, `team` carry `prop__name` |
| `entity-scoped-placement` | same, entity-scoped placement | as is |
| `mnar-correlated-nulls` | `records__actor.prop__name`, correlated on `prop__status` | `records__patient` (status correlation) |
| `mutate-typo-mnar-placement` | typo on actor name, correlated on status | `records__patient` |
| `mutate-string-dirt` | doctor name, actor status | `records__doctor.prop__name`, `records__patient.prop__status` |
| `mutate-sentinel-and-case` | doctor name; `elem__slot` on appointments | `elem__claim` on `membership__bed__capacity__holders` or `elem__priority` on the queue waiters |
| `mutate-out-of-domain` | `prop__actor_type` (C12 + C16) | an enum column: `patient.status`, `team.shift`, or `engine__queue.serves` (an engine kind). Decide whether a lifecycle state column (C16 + C18) is in scope. Drop C12. |
| `mutate-numeric-scale` | `prop__wait_minutes` (BIGINT) | **no author numeric property**; only engine-written `capacity__units` / `allocated`. Extend the bed world, or rule engine-written columns eligible. |
| `duplicate-rows-near-duplicate` | jitter on `prop__wait_minutes` | **same gap** (jitter needs a numeric `prop__` / `elem__`) |
| `schema-drift-retype-and-drop` | retype `prop__wait_minutes` BIGINT→DOUBLE, drop `prop__status` | **same numeric gap** for the retype; drop `patient.prop__status` |
| `drift-and-duplicates` | duplicate a001, rename `prop__name` | duplicate a patient, rename `prop__name` |
| `split-brain-duplicates` | duplicate with typo on actor name | `records__patient` |
| `phantom-ghost-records` | `insert_rows` on doctor | `records__doctor` (one row; resample donors are thin) or `staff` |
| `hard-deleted-parents` | delete doctor d001 (C10 via appointments), bystander actor, delete pinned a001 (C9) | delete d001 (referenced by both patients' `prop__doctor_id`: **C17, not C10**). Deleting pinned p001 no longer trips C9 (cause 7); it trips C10 through the bed holders and waiters. **The recipe's premise changes.** |
| `null-and-dangle` | null actor name; dangle `member__doctor__id` | null `patient.prop__name`; dangle `member__subject__id` on a holders or waiters table |
| `half-null-pair` | null `member__doctor__id` only | `member__subject__id` (C7 half-null) |
| `mispoint-reference` | mispoint `member__doctor__id` | `member__subject__id` (two patients or two staff as donors) |
| `point-in-time-dangle` | `created_after_reference` donor (d003 at 50) | the queue waiters: p001 joins q002 at 1 day, donor p002 is created at 2 days. The bed and team holders have no later-created donor. |
| `target-glob-and-record-kind` | `record_kind: actor` pools records and both collections; `glob: "*doctor*"` | `record_kind: engine__queue` (records and waiters, an `__` kind) or `bed` / `team`; the glob still lands on `records__doctor` |
| `interval-overlap-and-gap` | `overlap` then `gap` on oncall | **no re-joining member**: `overlap` needs two intervals of one member with equal elements. Extend the waiters (p001 waits twice), or teach `gap` alone. |
| `inverted-intervals` | `left_before_join` on oncall | closed intervals exist: bed holders b001, waiters p001, team holders t002 |
| `event-outage-window` | `drop_events` on `name` | `history` `status` (no tracked `name`) |
| `frozen-status-series` | freeze `status` | `patient` p001 status (3 events) or `team` t001 |
| `mutate-history-value` | case on `name`@90 | `status`@2 days (p001) |
| `mutate-resample` | resample `name`@90 | `status` (donor values: pending, active, discharged) |
| `shift-sim-time-swap` | swap `name`@90 | `status` or `shift` |
| `clock-skew-and-collisions` | offset `status`@40, collide `name`@150 (post-slice) | **no post-slice row**, and the contract allows none. Collide two in-slice `status` events (p001). |

Bed-world extensions the design must decide: an author numeric property
(three recipes), a re-joining waiter (one), and whether engine-written columns are
corruption targets.

## Measurement (security-logs at composite 5f64ab82)

The emit has `history` 903,617 rows, `records__engine__decision` 438,499, the two
big membership tables about 326k each, 121 hosts, 117 accounts, and a
`row_census`. `account.prop__owner` references `host`. Every command ran first on
a synthetic security-logs-shaped emit from the builder, then once on the real emit
through `gate --exclusive`, at the default thread cap and the 3 GiB
memory-limit default. THP was `always [madvise] never` for every figure.

The config (`corrupt_seclogs.yaml`, seed 7):

- `duplicate_rows` on `records__host`, count 12 (the host stream reads it);
- `delete_rows` on `records__account`, count 3;
- `drop_events` on `history`, first at `rate: 0.01`, then at `count: 50`
  (decision 6).

It touches no engine kind and no membership table: cause 4 would refuse those at
manifest time.

| Run | Peak RSS | Wall | Result |
|---|---|---|---|
| `corrupt`, `drop_events` at 1% (about 9,000 events) | **2.23 GB (2,226,240 kB), still rising** | stopped at 842 s | CPU-bound on one core. Profile: cause 9, about 7 h estimated |
| `corrupt`, `drop_events` count 50 | **2.27 GB (2,269,616 kB)** | 113 s | rc 0; 65 defects (12 `duplicate_row`, 3 `deleted_row`, 50 `dropped_event`) |
| `validate` on the output | 0.55 GB | 1.6 s | fails C6, C10, **C17, C19** |
| `init --mode source` on the output | 0.09 GB | 0.3 s | rc 0 |
| source export of that proposal (`--fmt duckdb`) | **3.00 GB (2,996,232 kB)** | 4.7 s | rc 0 |
| `stream` of `host` with `properties: [name]` (`--fast`, file sink) | 0.57 GB | 6.8 s | 823,089 events, 211 MB |

What the real run shows:

- **Manifest and `validate` disagree on real data.**
  - The manifest declares C6, C9, C10 and `beyond-c1-c12`.
  - `validate` fails C6, C10, C17 and C19:
    - **C17** comes from accounts whose `prop__owner` now resolves to two host rows;
    - **C19** comes from duplicated `generated` hosts sharing an `origin_number`.
      This is a fifth undeclared code beside constraint 2's C17 and C20.
  - **C9** is declared on one deleted pinned account and does not fail (cause 7).
- **`row_census` is stale on real data:** `records__host` 121 against 133 written;
  `history` 903,617 against 903,567.
- **The fold on real data:** every duplicated host has 4 `c` events, every
  other host 1. The 12 duplicated hosts carry 132,242 `u` events, twice their
  clean count. The stream holds **66,145 events (8.0%) beyond carrying each row
  once** for 10% of hosts duplicated. The counting script was proven on the
  synthetic emit first, with a killed mutant (decision 8).
- **Memory:** every run peaks under 4 GiB. `corrupt` holds about 2.3 GB for an
  emit whose `run.duckdb` is 57 MB, because it materializes the working set as
  Arrow. The source export peaks at 3.0 GB, under 4 GiB but near the 3 GiB
  DuckDB limit (its peak is not a corrupter cost; source's own sprint measured it).
  The 1% run was still rising when stopped.

## What the design must decide (`/arch-design` starts here)

1. **The defect-manifest locator and version.**
   - Locators name tables from the sidecar, never by pattern (cause 4,
     constraint 8). Does a membership locator carry the table name or the
     `(owner kind, property)` pair, and does a records locator carry the kind?
   - Bump the manifest version.
   - The `ImpactCode` vocabulary gains C17–C20. Does the `beyond-c1-c12` sentinel
     get a new name (it now spans C1–C20)?
   - Widen the agreement harness's vocabulary with it.
2. **Impacts over C17–C20 and C12** (constraint 2, cause 5).
   - Write a declared-impact rule for each row of the constraint-2 table: C17 for
     a dangled, deleted or duplicated reference target; C19 for a duplicated
     non-listed record; C20 for a membership duplicate and any
     `distort_intervals` rewrite that reorders joins.
   - Decide whether engine-written columns are corruption targets at all:
     - `capacity__*`, `state__<L>`, `run__<L>`, parent links;
     - out-of-domain on a lifecycle state column breaks C16 and C18;
     - a rename breaks C12.
   - Or exclude them like identity columns.
   - `ImpactCode`'s `C12` either gets its declaring operation or leaves.
3. **Selectors over engine kinds.** Does `category: records`, `record_kind` or a
   glob pool `records__engine__*` and `membership__engine__*`? The class-targeted
   test now resolves `records__engine__queue`.
4. **`distort_intervals` member timelines read identity correctly** (cause 6).
   - `join_index` is identity, not an element field.
   - Each mode either keeps C20 or declares it.
   - Decide whether its tests move to the bed world with a re-joining member.
     That would retire the `oncall` type (decision 1).
5. **The conformance-gap rulings** (constraint 7). Rule each of the five rows
   against its contract text. The likely outcome is "beyond the procedure,
   declared so", with no new `validate` check (see constraint 7's note). If the
   ruling adds checks, that is a reader change shared by every consumer; take it
   first.
6. **Small code ports.**
   - Remove `_is_enum_discriminator` (constraint 1, cause 8).
   - Drop C9 for a pinned id with no surviving row (cause 7).
    - Re-derive `row_census` from the written tables (constraint 6).
   - Restate invariant 26 over every identity column, with negative tests
     (constraint 4).
7. **The fold carries each records row once** (constraint 5). A
   `derivations/row_state_events.py` change: a shared surface, served by stream,
   source's event log and playback. Also state the event count a `duplicate_rows`
   defect produces downstream.
8. **`corrupt` at real scale** (cause 9 and § Measurement).
   - Make impact resolution set-based: one pass over `history` per operation,
     not one per defect.
   - Re-measure peak memory: the whole working set is held as Arrow.
   - Real-emit check: the security-logs corruption under 4 GiB, with a
     time bound.
9. **The mechanical port.**
   - The 67 ledgered tests (causes 1–3, 8).
   - The 17 `_helpers`-based files onto declaration-backed sidecars (decision 3).
   - The 27 recipes over the bed world with its extensions (§ The corrupt recipes
     over the bed world).
   - The corrupt-config skill.

## Estimate

| Work | Kind | Cut |
|---|---|---|
| Manifest locator from the sidecar, version bump, vocabulary C17–C20 and sentinel, harness widening (item 1) | code port with design | 1.5 h |
| Impact rules over C17–C20 and C12; engine-written eligibility; selectors over engine kinds (items 2, 3) | code port with design, the largest | 3.0 h |
| Conformance-gap rulings, documented (item 5; +1 h if `validate` gains checks) | design | 0.75 h |
| `distort_intervals` timelines and C20 (item 4) | code port | 0.75 h |
| Small code ports (item 6) | code port | 1.25 h |
| Fold carries each row once (item 7) | code port, shared surface | 1.25 h |
| `corrupt` set-based impact resolution and the real-emit check (item 8) | code port, the main risk | 2.0 h |
| The 67 ledgered tests (causes 1–3, 8) | mechanical | 2.0 h |
| The 17 `_helpers` files onto declarations (decision 3) | mechanical | 3.0 h |
| The 27 recipes over the bed world, its extensions, the skill | mechanical with design choices | 3.0 h |
| **Total cut** | | **18.5 h** |

- Calibration: Doc 5's sprints took 8.5 h against a 9.5 h cut (0.89); Doc 4's
  took about 4 h against 6.5 h (0.62). At 0.62–0.89 the sprint time is
  **11.5–16.5 h, about 14 h at the midpoint**. Doc 5 added 25% after the
  real-emit check; with that, about 17 h.
- Active wall time at 1.6–1.9×: **about 22–30 h.**
- The main risks are item 8 (the real run did not finish at 1% `drop_events`)
  and items 2–3 (C17–C20 impacts and engine-written eligibility, which have no
  precedent).
- The remaining 234 ledger entries:
  - Doc 6: 67 (corrupters 45, CLI 2, recipes 18, integration 1, all in scope)
    plus the datasets entry (section 5);
  - Doc 7, playback: 163;
  - section 5: demo presets 4 and datasets 1.

## Split

**Split Doc 6 in two. Do not move conformance detection to its own doc.**

- **Doc 6, the defect model over format 15**: design items 1–8 and the mechanical
  port of the 67 ledgered tests and the `_helpers` files. Cut about 15.5 h, three
  sprints:
  1. **The manifest and the agreement gate.** Items 1 and 5, the harness
     vocabulary, and causes 3 and 8. A widened gate shows every undeclared
     C17–C20 break before the impact rules change.
  2. **Impacts and operations.** Items 2, 3, 4 and 6, and causes 1, 2 and 7, with
     each operation's `_helpers` file moving in its phase.
  3. **Scale and the fold.** Items 7 and 8 with the real-emit check. Item 7 is
     a shared surface, so this sprint gates on the full `make check`.
- **Doc 6R, the corrupt recipes and the author guide**: the 27 recipes over the
  bed world, its extensions (a numeric author property, a re-joining waiter),
  the expect files and the corrupt-config skill. Cut about 3 h, one sprint.
  - It depends on Doc 6's manifest grammar: every expect file asserts
    `defects.json`.
  - Its questions are about teaching, not engine semantics: what each recipe
    teaches over beds, patients and queues.

Why the split: Doc 6's questions (locators, impact codes, eligibility, scale) are
all about the defect model and share `_impact.py` and the manifest. The recipe
questions are the same kind Doc 5's sprint 3 answered, and they need the
finished grammar. One doc would mean a design covering both, with the recipes
waiting on every other item.

Why conformance detection stays inside Doc 6: its likely ruling (constraint 7)
is "beyond the contract's procedure, declared so". That is a manifest-vocabulary
decision, cheapest made beside item 1. A separate doc pays for a design, review
and fold to produce one table. If the ruling instead adds `validate` checks, take
that work first in Doc 6's sprint 1. It is a reader change, and the impact rules
depend on it.

## Ledger entries removed (86)

- `tests/corrupters/test_history_series_fixture.py` (5): the whole `TestHistorySeries` class.
- `tests/corrupters/test_agreement.py` (22): `containment_holds[class_targeted_null]`,
  `drop_pure_beyond_c1_c12_validate_fully_passes`, `family_c_containment_holds[…]`
  (4: `drop_pure_beyond_c1_c12`, `family_c_heal`, `freeze_flips_c6`,
  `schema_drift_then_freeze_skip_gated`), `family_c_heal_demonstrates_sound_overapproximation`,
  `freeze_flips_c6_exactly`, `heal_duplicate_then_delete_some_copies_demonstrates_sound_overapproximation`,
  `insert_rows_declares_c13_genesis_gap`, `mutate_cells_containment_holds[…]` (3),
  `mutate_history_c6_exactly`, `mutate_pure_beyond_c1_c12_validate_fully_passes`,
  `mutate_records_c6_c16_exactly`, `rowset_containment_holds[…]` (5:
  `delete_pinned_actor_c6_c9`, `delete_referenced_doctor_c10`, `duplicate_mutation_c6_c9`,
  `heal_duplicate_then_delete_some_copies`, `insert_rows_c13`),
  `schema_drift_then_freeze_skip_gates_freeze_defects`. Note: the containment
  ones pass partly because the gate cannot see C17–C20 (constraint 2).
- `tests/corrupters/test_engine.py` (19): the operation-composition tests on
  `history_series` (delete/insert/duplicate/mutate/schema-drift chains, C9 on
  duplicated pinned copies, the business-rule and populated-out-dir refusals).
- `tests/test_cli_corrupt.py` (4): bad config, business-rule failure,
  populated out dir, the no-manifest-flag parser surface.
- `tests/recipes/test_corrupt_recipes.py` (36): run-and-assert for 18 recipes and
  set-equality for 18. Those 18 recipes touch only `records__actor`,
  `records__doctor` and `history`.

## Gates

| Run | Command | Minutes | Result |
|---|---|---|---|
| Baseline, in scope | `uv run pytest <5 in-scope paths> --runxfail` (shuffled) | 0.9 | 722 passed, 94 failed, 59 errors |
| After the migration, in scope | same | 1.8 | 808 passed, 67 failed |
| Area suites on aa4b30d (shuffled, with the ledger) | `tests/corrupters` 1.4, `tests/recipes` 0.6, `tests/test_cli_corrupt.py` 0.03, `tests/integration/test_corrupt_source.py` 0.02, `tests/reader` 2.0, `tests/datasets` 0.03 | 4.1 | all pass |
| Full gate after the shared-surface change | `~/.claude/handoffs/control2/gate make check` on aa4b30d | 10.8 | rc 0; 7,106 passed, 230 xfailed, 18 skipped |
| Final ledger check | `~/.claude/handoffs/control2/gate make check` on 08fdbe0 (the report commit; the commit after it edits only this report's text) | 10.8 | rc 0; 7,106 passed, 230 xfailed, 18 skipped |

For TRIAL.md: the full `make check` caught nothing the area suites missed.

## Visible to authors and consumers

Forecasts for the design, not decisions:

- **A corrupt-config author.**
  - Membership targets become engine-written collections named from the sidecar
    (`membership__bed__capacity__holders`, `membership__engine__queue__waiters`),
    and engine kinds become targetable (`records__engine__queue`). There are no
    author collections to target.
  - `category`, `record_kind` and glob selectors may start pooling engine-kind
    tables.
  - `prop__<kind>_type` columns become ordinary drift targets.
  - Engine-written columns (`capacity__*`, `state__<L>`) are either refused or
    declare C12 / C18.
  - Impacts gain C17–C20, and the "beyond" sentinel may be renamed.
  - Deleting a pinned row no longer declares C9.
  - An out-of-domain value no longer declares C12.
- **The corrupt-config skill.**
  - Every recipe it points to is rewritten over the bed world (beds, patients,
    staff, teams, queue waiters); three need bed-world extensions.
  - Its impact vocabulary, locator description and "nearest recipe by operation"
    table change.
  - `hard-deleted-parents` teaches C17 and C10, not C9.
  - `clock-skew-and-collisions` loses its post-slice collision.
- **Workshop (reads `defects.json` as data-quality ground truth; no grader code
  exists yet).**
  - The manifest version bumps.
  - `location.table` comes from the sidecar and may become an `(owner kind,
    property)` pair for membership.
  - `impact` gains C17–C20, and the sentinel may be renamed.
  - Defects whose breaks were undeclared (C17 on dangled, deleted or duplicated
    references; C19 on duplicated generated records; C20 on membership
    duplicates) start declaring them, so an answer
    key built today would under-report.
- **A student reading a corrupted emit.**
  - `base.json`'s `row_census` will describe the corrupted rows, not the source's.
  - A duplicated record will appear once per copy in streams, source event logs
    and playback, whatever the projection. Today it appears n² times when the
    projection carries a current-value property.
  - `validate` on a corrupted emit will agree with `defects.json` on C17–C20.
    Today a corrupted security-logs emit fails C17 and C19 that its manifest does
    not name.
  - `corrupt` on a full-size emit becomes practical (today 1% `drop_events` on
    security-logs does not finish).
