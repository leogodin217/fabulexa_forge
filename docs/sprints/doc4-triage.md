# Doc 4 step-0 triage: shared surfaces and windowed export

Triage run before Doc 4's `/arch-design`. Doc 4 covers the derivations residue,
incremental, companion, the shared exporter modules, writers, and the `export`,
`init` and readme-overlay CLI tests, plus the dimensional, source and base recipes.
The triage branch `triage/doc4` (from 47f1f53) moved these areas' fixture builders
onto the declaration builder, removed the ledger entries that now pass, and
classified every in-scope test that still fails. It changes nothing in `src/`.

## Result

| | Before | After |
|---|---|---|
| In-scope files under `--runxfail` | 328 passed, 400 failed, 288 errors | 891 passed, **120 failed**, 10 skipped |
| Port ledger (whole tree) | 1,420 entries | 835 entries |
| `make check` (whole tree) | — | 6,172 passed, 824 xfailed, 0 failed |

- Before the migration, 688 of the 689 in-scope failures stopped at
  `write_emit(tables=...)`.
- 585 ledgered tests now pass and are off the ledger.
  - 574 are in scope.
  - 11 are outside it, freed by the same shared fixtures: playback
    `test_shaped_date_dimension` (9) and integration `test_corrupt_base` (2).
- The `companion` area is now empty and has been removed from the ledger.
- No test that was passing before the migration fails now.

**No remaining failure needs a change to `src/`.** All 120 fail on test-side
data: names, configs or expected values written for format 13.

## Fixture modules moved

Each builder was rewritten in place: same function name, same signature, same
scenario. Its docstring lists what the contract forced to change.

- `tests/_support/slice_emit.py`
- `tests/recipes/_recipe_fixture.py`
- `tests/exporters/_emit_fixtures.py`
- `tests/exporters/companion/_fixtures.py`
- `tests/derivations/_fixtures.py`, which now also holds the shared membership
  scaffold
- The test-local builders in these files:
  - derivations: `test_membership_events`, `test_membership_state_at`,
    `test_versioned_intervals`, `test_truncated_tape`
  - incremental: `test_driver`, `test_supplements`, `test_companion_artifacts`
  - writers: `test_duckdb_window`
  - CLI: `test_cli_export`, `test_cli_init`
  - exporters: `test_notices`, `test_keys_init`
- Tests that called old `_base_fixtures` / `_source_fixtures` builders now import
  the `_base_emits` / `_source_emits` versions. Every one of those builders
  already had a ported version.

## Decisions

1. **The same mapping rules for every four-kind shape.**
   - Each old kind keeps its name as a declared type with a `listed` origin.
   - A sub-type discriminator stays a plain constant `prop__` column.
   - Authors can no longer declare collections (contract, membership
     elements). An old author collection is mapped to the nearest
     engine-written one:
     - an owner's member set becomes `capacity__holders` on a unit-capacity
       owner, with the old role carried in `elem__claim`;
     - a queue becomes the engine kind `engine__queue`, collection `waiters`.
   - A journey `state` series becomes a type with one lifecycle.

   Reason: this keeps each scenario's ids, times and values. Where a test still
   names the old kind or collection, the failure is left for the port to fix;
   the fixture does not paper over it.
2. **`slice_emit` writes the carried sidecar itself instead of calling
   `write_emit`.** Reason: a slice changes only `rows` and `slice_at`. It has no
   declarations to replay, and the source sidecar was already written by the
   builder.
3. **The recipe fixture's `slice_at` moves from 1000 to 3·DAY.** Reason:
   format-15 C9 requires the pinned `p001` to exist by the slice. The recipe
   `base-slice-at` sets its own `slice_at`, so it is unaffected.
4. **Three builders in `_emit_fixtures.py` with no callers are deleted:**
   `build_two_branch_emit`, `build_change_log_emit` and `build_no_runtime_emit`.
   Reason: they are dead code.
5. **The derivation membership fixtures stay non-conformant for now.** They have
   no owner records rows and no creation-seed history rows, which `open_emit`
   does not check. Scheduled for Doc 4 sprint 1, where those tests' collection
   names are rewritten anyway.

## Shapes that no longer exist (noted, not invented)

- **History-only kinds:** `journey_instance` `state` with no records table, and
  `audit_event`.
  - `_emit_fixtures` now gives `journey_instance` a records row.
  - `audit_event` lived only in the deleted `build_change_log_emit`.
  - The incremental driver and supplements emits keep `e001` `state` history
    rows that name no records column. The builder and reader accept these.
- **A provenance column on `history`** (`prov__source`). It was only in the
  deleted builder.
- **Fixed tables other than `history`.** The companion minimal emit's
  `clinic_settings` cannot be expressed; `history` is now its only fixed table.
- **Author collections in the recipe world.** `queue.waiters` is now
  `engine__queue` waiters: `q001` loses its name "Triage" and gains
  `prop__serves`. `patient.visits` is now `patient` capacity holders, with
  `d001` held under the claim "morning". That is faithful to the old rows but
  is not a meaningful format-15 story (see design item 1).

## Remaining failures by root cause

| # | Cause | Count | Example | Where it raises or asserts | Kind |
|---|---|---|---|---|---|
| 1 | Membership derivation tests still name format-13 collections and fields (`queue.waiters`, `team.members`, `queue.tasks`, fields `priority` / `ref`). Their row assertions still expect 5-column rows with no `join_index` and no member pair. | 43 (membership_events 21, membership_state_at 16, truncated_tape 6) | `test_membership_events.py::TestResolveMembershipColumns::test_scalar_field_maps_to_elem_col` | `reader/sidecar.py:1431` `TableNotFoundError` | mechanical (test-only) |
| 2 | Recipe configs name format-13 kinds and collections: `queue`, `queue.waiters`, `patient.visits`, `records__queue`. Nine recipes are affected: `fact-fk-via-membership`, `fact-from-membership`, `fact-identity-via-thin-dim`, `source-domain-vocabulary`, `source-junction-from-membership`, `source-log-only`, `base-exclude-kind`, `base-rename-descriptions`, `base-rename-table`. | 63 (horizon 45, determinism 9, recipes 3, base 3, source 3) | `test_horizon_acceptance.py::test_drip_reconciles_to_one_shot[fact-from-membership]` | `dimensional/fk.py:321`, `source/plan.py:403` and `:2373`, `exporters/populations.py:37`, `base/plan.py:285` and `:1085` | mechanical, but needs a recipe-world choice (design item 1) |
| 3 | Recipe `expect.yaml` files predate the remap. Base now emits `engine__queue` where the expect file has `queue`. `patient` gains `capacity__*` columns. | 5 | `test_base_recipes.py::…[base-current-state]` | `recipes/_harness.py:236` and `:251` | mechanical; follows from item 2 |
| 4 | Expected `history` row counts were written for the old fixture. The lifecycle and capacity mapping adds creation-seed rows (7, not 3). | 3 | `writers/test_csv.py::test_write_csv_returns_row_count` | `test_csv.py:67`, `test_duckdb.py:53`, `test_query_spec.py:52` | mechanical |
| 5 | A notice code was renamed and the tests were not updated: `discriminator-value-unobserved` is now `predicate-value-outside-domain`. | 2 | `test_notices.py::test_export_window_threads_sink_to_dimensional_compile` | `test_notices.py:418` and `:523` | mechanical |
| 6 | Incremental source configs use format-13 grammar. One names a membership table `visit_team` that no longer exists. One uses a bare `where` key `amount` where `prop__amount` is needed. | 2 | `test_driver.py::test_source_mode_events_where_narrowed_windowed_ids_match_full_export` | `source/plan.py:1832` and `:1552` | mechanical; the `where` fix was checked and passes |
| 7 | A dimensional config names `actor` / `journey_instance`, but the ported `build_reference_chain_emit` now builds `customer` / `order`. | 1 | `test_base_relations.py::test_dimensional_fk_hop_shadowed_total` | `dimensional/validation.py:235` | mechanical |
| 8 | A truncated-tape test asserts a discriminator carve-out that no longer exists. | 1 | `test_truncated_tape.py::TestBuildTruncatedSidecar::test_drops_non_exempt_slice_only_and_keeps_discriminator` | `test_truncated_tape.py:380` | mechanical rewrite (forward constraint) |

No failure falls under "code reads a composed membership name", "incremental
threads a format-13 value", or "real behavior change needed by format 15".

Five horizon cases are skipped and stay on the ledger: a strict xfail that skips
is never reported as an unexpected pass, so it was not removed.

## Forward constraints

- **derivations: the two ledgered truncated-tape carve-out tests.** Cause 8 is
  one of them.
  - Its sibling, `test_non_subtyped_kind_drops_its_slice_only_columns_too`, now
    passes as written and has left the ledger.
  - Doc 4 still rewrites both against the plain slice-only predicate, and
    renames the sibling: its name refers to a sub-type that no longer exists.
- **derivations: the shared point-in-time reader breaks same-instant ties
  arbitrarily** (`build_history_asof_join`). No failing test exposes it. It is
  a code port plus a new tied-emit test.
- **documentation-channel: the dictionary finds membership tables by name.**
  No failing test exposes it.
  - In format 15 every membership table's name starts with `membership__`, so
    the name check gives the same answer as reading the sidecar entry.
  - The port reads the family from the entry, as the contract requires. It is
    a small code port and needs no new fixture.
- **Midpoint review: locate membership tables through the reader.** No failing
  test exposes it. Derivations compose `membership__<record_kind>__<property>`,
  and the contract allows composing; it forbids only parsing a name apart. The
  composed name resolves `membership__engine__queue__waiters` correctly. The
  design confirms that no site parses a name, then closes the item.
- **Contract fact at 5f64ab82: `elem__deactivation_time` may lie past the
  stop.** No test, and no code reads it. It is a check for the design.
- **`incremental.md` and `writers.md` have no forward constraints.** Causes 2
  and 6 match nothing in them.

## The horizon acceptance suite

**It exposes no windowed defect in dimensional, source or base.**

- 155 cases pass, 45 fail and 5 are skipped. Every failure is cause 2: the
  config is refused at load or compile, before any window runs.
- The incremental driver's own drip-equals-full tests pass for all three modes,
  including the `where`-narrowed source drip once its key is fixed.

The caveat: the 45 failing cases cover exactly the membership recipes, which are
where windowing is most delicate. Their windowed behaviour stays unverified until
cause 2 is fixed. Doc 4's sprint that rewrites those recipes therefore carries
the remaining horizon risk.

## What the design must decide (`/arch-design` starts here)

1. **The recipe world in format 15.**
   - Which engine-written collections the membership recipes teach:
     `fact-from-membership`, `fact-fk-via-membership`,
     `source-junction-from-membership` and `source-log-only` (and later the
     stream recipes in Doc 5). Candidates are `capacity__holders` on a
     unit-capacity type and `engine__queue.waiters`.
   - Whether `queue` stays a recipe-visible dimension, now as the engine kind
     `engine__queue`.
   - How base names engine-kind tables. Base is kind-shaped by definition, so
     `engine__queue` is legal.

   This replaces the faithful but meaningless `patient.visits` holders.
2. **The least-value tie rule in `build_history_asof_join`.** The rule is
   already chosen in `derivations.md`. The design names the test: a tied emit
   on which `state_at`, the truncated records presenter and row-state-events
   agree.
3. **Membership families from the sidecar entry.** The companion dictionary's
   `_structural_family` reads the entry. The design records that derivations
   compose names and never parse them.
4. **The truncated-tape carve-out rewrites.** Both tests go against the plain
   slice-only predicate.
5. **The derivation membership tests' scenario.** They test the derivation API
   over (kind, property) on a real collection: `engine__queue.waiters` and
   `capacity__holders`. That brings the fixtures into conformance (owner rows,
   seeds) and their row assertions onto the 5 + member columns.
6. **The `elem__deactivation_time`-past-stop fact.** Check it against the
   interval readers and record the answer, whatever forge's vendored contract
   version is at the pin.

## Estimate

| Work | Kind | Cut |
|---|---|---|
| Derivations: rename the membership tests to real collections, rewrite the row assertions, make the fixtures conform (causes 1 and 8, design items 4 and 5) | mechanical | 2.0 h |
| Derivations code ports: tie rule plus its test; dictionary family from the entry; confirm composing over parsing (design items 2 and 3) | code port | 1.0 h |
| Recipe world: choose the collections, rewrite 9 configs and 5 expects, re-run horizons and determinism (causes 2 and 3, design item 1) | mechanical, with a small design choice | 2.0 h |
| Small test fixes (causes 4–7) | mechanical | 0.5 h |
| Real-emit incremental check at 5f64ab82, security-logs and nhs, peak memory | QA | 0.5 h |
| **Total cut** | | **6.0 h** |

- Sprint hours: 6.0 × 0.8 ≈ **4.8 h**. With the usual +25% after the real-emit
  check, **about 6 h**.
- Active wall time at 1.6–1.9×: **about 8–11 h.**
- This is at the low end of the midpoint forecast (5–8 h sprint, 9–14 h wall).
- The ledger now reflects real work. The remaining 835 entries are mostly
  streaming (252), playback (233) and corrupters (91), plus the stream and
  corrupt recipes and CLI tests. They are the next triages' inputs.

## Split

**Do not split Doc 4 into 4a and 4b.**

- The design content is six small items. Four of them are already decided in
  forward constraints.
- Nothing in incremental, companion, writers or the CLI needs a design decision.

Run Doc 4 as one doc with two sprints:

1. **Derivations:** design items 2–5 and causes 1 and 8.
2. **Recipes and shared mechanical fixes:** design item 1 and causes 2–7, then
   the horizon re-run and the real-emit check.
