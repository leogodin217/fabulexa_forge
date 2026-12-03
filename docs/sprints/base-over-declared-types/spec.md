# Sprint: base-over-declared-types

Sprint 2 of Doc 3's cut (`docs/sprints/source-and-base-over-declared-types-cut.md`).
Design: `docs/architecture/pending/source-and-base-over-declared-types.md` ("the doc");
this spec cites its sections and claims by number and does not restate its prose.

## Purpose

Base exports every records kind of a format-15 emit faithfully: each table carries the
contract's `origin` / `origin_number`, an any-kind reference ships as `prop__<p>`,
`ref_kind__<p>` and a per-row `<p>_key` over its declared targets, and `exclude` is one
list of kinds. An author writes `mode: base` (optionally `base: {exclude: [engine__pairing]}`)
and gets one flat table per kind whose every reference is readable, with the five QA
gates passing on the result.

## Scope

**Capabilities touched:**
- derivations: `column_target_kinds` (declared targets of a referencing column)
- base exporter: origin relation, any-kind pair and per-row key (Decision 24), `exclude`
  as one list (Decision 19), the absent-target branch and its notice retired (Decision 18)
- config grammar: `BaseConfig.exclude: list[str] | None`
- QA gates: the trace gate on base's new grammar and columns; the five gates on a base
  export of the spanning fixture
- test infrastructure: every base test rebuilt (the `base` ledger area emptied) and base's
  two CLI export cases

**Not included:** everything source (sprints 3 and 4); the reader's membership locator
and `declared_domain` (sprint 3, their first consumer); the recorded trail's two
symbols with no production caller (`build_recorded_trail_end_sql`,
`RECORDED_TRAIL_COLUMNS`), which sprint 3 consumes; examples and recipes other than the
one recipe config whose grammar this sprint changes (plan section 5).

## Breaking Changes

- `BaseConfig.exclude` changes from `ExcludeDecl` (`{kinds, tables}`) to a list of kind
  names. `base: {exclude: {kinds: [...]}}` no longer parses. The `base-exclude-kind`
  recipe config is updated; `docs/examples/{nhs,ride-sharing}/base.yaml` still use the
  old form and are plan section 5's (their bundles are format 13 and unreadable anyway).
  Dimensional's `exclude` keeps `ExcludeDecl`.
- Every base table gains `origin` and `origin_number` after `deactivated_at` (after
  `presentation_id` when carried).
- An any-kind `prop__<p>` gains `ref_kind__<p>` and `<p>_key` columns.
- `ReferenceKey` reshapes (doc § Runtime Types): `target_kinds`, `kind_column`,
  `per_kind_surfaces` replace `target_kind` / `surface`.
- `NOTICE_REFERENCE_KEY_TARGET_ABSENT` and its notice are deleted.

## Decisions

1. **Rebuild before change.** The 77 ledgered base tests fail only on the retired
   fixture API (doc § Problem 7). Phase 1 rebuilds them on the builder against today's
   code, so the `base` ledger area empties first and Phase 2's change lands on a green
   regression guard. A rebuilt test whose subject is retired (absent target,
   `exclude.tables`) is deleted, not rebuilt.
2. **New scaffold, old one left.** `tests/exporters/base/_base_fixtures.py` stays: the
   ledgered incremental and companion tests import it (doc § Tests and the port
   ledger, fixed in place). Rebuilt base tests and base's two CLI cases use a new
   `tests/exporters/base/_base_emits.py` (write_emit only), as sprint 1 did with
   `derivations/_fixtures.py`.
3. **The three plan-test files stay on in-memory sidecars.** `test_plan.py`,
   `test_election_plan.py` and `test_value_election_plan.py` (77 tests, unledgered,
   green) build a `Sidecar` from a dict and never write an emit, so claim 76 ("no test
   builds an emit except through `write_emit`") does not reach them. They are migrated
   in place: their records helpers gain `origin` / `origin_number`, and any-kind cases
   declare `references_kinds` / `references_kind_column`. Rewriting them on emits would
   double the sprint for no claim.
4. **The rendered-type rule stays private to base.** Base is its only caller this
   sprint; sprint 3 decides whether source shares it. No new shared module.
5. **The origin relation is a private helper of base's render**, not a derivation:
   base is its only reader (Decision 17 reads it by join, not by widening state-at).
6. **The recipe config is updated, not ledgered.** `examples/recipes/base/base-exclude-kind/config.yaml`
   moves to `exclude: [queue]`, because its config-load test passes today and would
   otherwise go red for this sprint's own grammar change. Its ledgered run test stays
   under `recipes`.
7. **Claims split by file.** Builder-only cases (elections over targets, empty
   `references_kinds`, an undeclared kind cell, an excluded target) go in a new
   `test_any_kind_references.py`; spanning-fixture cases (origin columns, the duplicated
   row, the tracked head, a never-started lifecycle, determinism) go in a new
   `test_spanning_export.py`.
8. **Final-phase checks are gate commands, not tests**: no `base:` key in the ledger,
   and no `reference-key-target-absent` under `src/` (the cut's § Gates).
9. **`tests/qa` runs every phase** (it is inside `make check`, and the targeted gate
   lists it). The base run joins it in Phase 3.
10. **A tracked `ref_kind__<p>` traces against history's kind portion too.** The doc
    said "verbatim against the records column", which falsely fails a sliced or
    windowed base export (q02's kind at 40 is `order`; its records cell is
    `customer`). Fixed in the doc; one gate rule, mirroring the id-portion rule
    `prop__<p>` already has.
11. Undeclared-kind row under a non-VARCHAR any-kind column renders NULL; type stays
    plan-fixed (control ruling, Option 3); claim 63 read by surface type.

## Success Criteria

- [ ] `tests/port_ledger.yaml` has no `base:` key; the cli ids
      `test_cmd_export_base_mode_duckdb_success` and
      `test_cmd_export_base_mode_from_to_supported` are gone; `make check` is green
- [ ] `grep -rn reference-key-target-absent src/` finds nothing
- [ ] Claims 9, 54 (base), 55 (base), 56–66, 67 (base), 75 (base), 78, 79 (base) each
      decided by a named test (map below)
- [ ] `run_gates.sh` passes all five gates on a DuckDB base export of the spanning
      fixture with `engine__pairing` allowlisted under `base:`

## Claims -> phase map

| Claim | Phase | Deciding test (file) |
|---|---|---|
| 54 (base half: zero-row kind's table emitted empty) | 1 | `test_engine.py::test_export_base_zero_row_kind_still_emitted`, rebuilt over spanning's `engine__pairing` |
| 9 | 2 | `tests/derivations/test_reference_resolution.py` |
| 55 (base half) | 2 | `test_spanning_export.py` (o03 `state__fulfilment` NULL, `run__fulfilment` 0 before 50) |
| 56, 57 | 2 | `test_spanning_export.py` |
| 58, 60, 61, 62, 63 (render), 64 | 2 | `test_any_kind_references.py` |
| 59 | 2 | `test_any_kind_references.py` (key NULL before the target's creation, builder emit) and `test_spanning_export.py` (q02 head at 40 and the tape's end) |
| 63 (plan: `value_column_shipped`), 65, 66 | 2 | `test_plan.py` (66's parse half also `tests/config/test_base_config.py`) |
| 67 (base half) | 2 (code), 3 (gate) | absent-target tests deleted; the `src/` search gate |
| 75 (base half) | 2 | `test_spanning_export.py` |
| 78 | 3 | `tests/qa/test_trace_domain.py` |
| 79 (base half) | 3 | `tests/qa/test_run_gates.py` |
| 76 (base part: area empty) | 1, gated in 3 | the ledger gate |

## Contracts

Signatures and semantics are the doc's; this section names where each lands.

### `src/fabulexa_forge/derivations/reference_resolution.py`

`column_target_kinds(sidecar, table_name, column_name) -> tuple[str, ...] | None` —
doc § Functions — derivations, verbatim. Reads only sidecar attributes: a records
`prop__` column with `references` -> `(references,)`; with `references_kind_column`
-> `references_kinds` in order (empty included); a membership `member__<f>__id` -> its
`member__<f>__kind` sibling's `references_kinds`; any other column -> None. Raises
`TableNotFoundError` for an absent table. Base's `_resolve_reference_keys` is its
caller.

### `src/fabulexa_forge/config/models.py`

`BaseConfig.exclude: list[str] | None` (doc § Config Models) with a
`@model_validator` `exclude_shape`: a present list that is empty, holds an empty
string, or repeats a name raises `ValueError`. Docstring: "Kind names whose flat tables
are not exported. Absent -> every kind." `ExcludeDecl` and `DimensionalConfig.exclude`
unchanged.

### `src/fabulexa_forge/errors.py`

`BaseExcludeUnresolved` docstring: "A `base.exclude` entry names no records kind."
Message unchanged: `exclude names '{name}', which base does not emit`.

### `src/fabulexa_forge/exporters/base/plan.py`

- `ReferenceKey` — the doc's § Runtime Types shape: `property_name`, `target_kinds`,
  `kind_column`, `per_kind_surfaces`, `value_column_shipped`, `rendered_type`. One entry
  per surviving reference property (fixed or any-kind), including an empty
  `references_kinds`; no entry is ever skipped for a missing target.
- `value_column_shipped`: False only when `target_kinds` is non-empty and every target
  elects `record_index` (Decision 24).
- `rendered_type` (the rendered-type rule, doc § Referencing columns): one target, or
  every target's surface of one type -> that type (`VARCHAR` for `record_id`, `BIGINT`
  for `record_index`, the target's declared `presentation_id` type); differing types ->
  `VARCHAR`; no target -> `VARCHAR`.
- `_apply_exclude(kinds, exclude: list[str] | None)` — one list; an entry naming no
  records kind raises `BaseExcludeUnresolved`.
- The rename/render key domain and `_output_columns` gain `origin`, `origin_number`
  (every table), `ref_kind__<p>` for every surviving any-kind reference, and
  `ref_index__<p>` for every surviving reference; a `slice_only` any-kind property's
  `ref_kind__<p>` / `ref_index__<p>` raise `BaseRenameSliceOnly`.
- `BaseTableSpec.provenance` gains `origin`, `origin_number` and each `ref_kind__<p>`
  as carried `(records__<kind>, <column>)` columns under their output names; keys stay
  without provenance (doc § Base, fixed in place).
- Deleted: `NOTICE_REFERENCE_KEY_TARGET_ABSENT`, `_reference_key_target_absent_notice`,
  `_known_records_tables`, and every docstring mention of the notice.
- `build_base_plan` — doc § Functions — base; signature unchanged.

### `src/fabulexa_forge/exporters/base/renders.py`

`build_base_render_sql` — doc § Functions — base; signature unchanged. Column order
(doc § Base, Columns): self key; the identity/lifecycle prefix; `presentation_id` when
carried; `origin`; `origin_number`; then per surviving property in sidecar order:
`prop__<p>` (omitted when `value_column_shipped` is False), then for an any-kind
reference `ref_kind__<p>`, then for any reference `<p>_key`.
- `origin` / `origin_number`: a `LEFT JOIN` on `record_id` onto the distinct
  `(record_id, origin, origin_number)` of `records__<kind>` on the branch (Decision 30:
  one row per record; the join adds no rows), cast to their sidecar types.
- `ref_kind__<p>`: state-at's any-kind kind column (sprint 1), cast to its sidecar type.
- Any-kind `<p>_key`: the `record_index` of the record whose id is the row's
  `prop__<p>` in the record-index relation (at the render's horizon) of the kind the
  row's `ref_kind__<p>` names, over the declared targets only; `NULL` when the kind is
  outside the targets or the id has no row created before the horizon; never fans out
  the spine. Empty `target_kinds` -> `CAST(NULL AS BIGINT)`. Targets dropped by
  `exclude` still resolve.
- Any-kind `prop__<p>` value: per row, the named target's elected surface — the id
  verbatim under `record_id`, the joined `presentation_id` under `presentation_id`, the
  key digit-rendered under `record_index` — cast to `rendered_type`; a row naming a
  kind outside the targets renders its id verbatim when the column is VARCHAR and
  NULL when the plan-fixed type cannot hold it (Decision 11).
- A fixed reference renders as today, read through the reshaped `ReferenceKey` (its
  one target).

### Test support — `tests/exporters/base/_base_emits.py` (new)

The builder scaffold of the rebuilt base tests, written through
`_support.sidecar_builder.write_emit` only (defects through `Defect`). It provides
`DAY_NS` and the same eight builders, by the same names and returning the emit
directory, as `_base_fixtures.py`: `build_base_test_emit`,
`build_base_render_election_emit`, `build_base_value_election_emit`,
`build_corrupted_presentation_id_patient_emit`, `build_reference_edge_emit`,
`build_duplicated_target_emit`, `build_base_keys_emit`, `build_multi_kind_base_emit`.
Each keeps its old scenario (record ids, sim times, values, presentation keys) over
declared types; where format 15 forces a difference (registries, origins,
`record_index` as an identity column, every reference target declared) the module
docstring says so. A builder whose only purpose was a retired subject is dropped with
its tests. Phase 2 adds the builders its new tests need (any-kind references over two
types with elections, an empty `references_kinds`, an undeclared-kind cell defect).

### Test support — `tests/qa/_gate_runs.py`

`export_to_duckdb(bundle, config_text, root)` names its config and dataset files from
the config's `mode` (`<mode>.yaml`, `<mode>.duckdb`) instead of the fixed
`dimensional.*`; `run_gates_command(bundle, config, dataset, label, expected_empty)`
gains a required `expected_empty: Path | None` passed as `--expected-empty` when not
None (existing callers pass None).

### `tools/qa/trace_domain.py`

- The excluded-kind set reads `<mode>.exclude` as a list of kinds (base); source has no
  `exclude`.
- Base auto maps trace `origin`, `origin_number` and `ref_kind__<p>` verbatim against
  the same-named records column; a tracked any-kind `ref_kind__<p>`'s domain also
  takes the kind portion (before the first colon) of property `<p>`'s history values,
  mirroring the id portion its `prop__<p>` already takes.
- An any-kind `prop__<p>` output column (sidecar `references_kinds`) is skipped when
  any declared target elects a surface other than `record_id` under the config's
  `keys:`, and traced against the records column (id portion of history, as today)
  when all keep `record_id`.
- Module docstring updated for the three rules.

## Phases

### Phase 1: The base tests rebuilt on the builder

**Delivers:** `_base_emits.py`; every ledgered base test and base's two CLI cases
rebuilt on it against today's code, green; all 77 `base` ids and the two cli ids
removed from the ledger (the `base:` key gone). Behavior unchanged.
**Demo:** builds `build_base_test_emit` and the spanning fixture, exports base to DuckDB
through `cmd_export`, prints each table's row count (`patient: 3 rows`;
`engine__pairing` 0 rows), and asserts `tests/port_ledger.yaml` has no `base:` key.
**Contracts:** Test support — `_base_emits.py`.
**Steps:** `author (scaffold + test_renders.py + ledger) → migrate (fan-out, 6 files)`

**Files:**
| Action | File |
|--------|------|
| Create | `tests/exporters/base/_base_emits.py` |
| Modify | `tests/exporters/base/test_renders.py` |
| Modify | `tests/exporters/base/test_engine.py` |
| Modify | `tests/exporters/base/test_reference_keys.py` |
| Modify | `tests/exporters/base/test_provenance.py` |
| Modify | `tests/exporters/base/test_election_renders.py` |
| Modify | `tests/exporters/base/test_value_election_renders.py` |
| Modify | `tests/test_cli_export.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/base-over-declared-types/demos/phase_1_base_tests_on_builder.py` |

**Tests:**
- Every test of the six files keeps its name, subject and assertions, built on
  `_base_emits.py`; a test whose subject is retired is deleted and listed in the phase
  report.
- `test_export_base_zero_row_kind_still_emitted` runs over the spanning fixture's
  `engine__pairing` (claim 54, base half).
- `test_cmd_export_base_mode_duckdb_success` (`patient: 3 rows`) and
  `test_cmd_export_base_mode_from_to_supported` build their emit with `_base_emits`;
  no other test of `test_cli_export.py` changes, and its `_base_fixtures` import goes.
- A rebuilt test that fails on today's code for a base reason: stop and report, do not
  re-ledger. One that fails for another area's reason moves to that area's list.
- Unchanged and green: `test_plan.py`, `test_election_plan.py`,
  `test_value_election_plan.py`, the one unledgered `test_provenance.py` case.

### Phase 2: Base over declared targets

**Delivers:** `column_target_kinds`; the `exclude` list grammar; `origin` /
`origin_number`; the any-kind pair, key and per-row value; the absent-target branch
and notice deleted; every base test migrated to the new shape; the claim tests.
**Demo:** exports the spanning fixture in base mode with `exclude: [engine__pairing]`
and no `keys:` block (`record_id` everywhere), prints
`engine__queue` (q02: `head` `k02`, `ref_kind__head` `customer`, `head_key` 1) and
`engine__decision` (x01: `customer` / k01 / key 0; x02: `order` / o03 / key 1) and
`customer`'s `origin` / `origin_number`, asserts them, and asserts the
`engine__pairing` table is absent; also prints `column_target_kinds` for
`engine__decision.prop__subject`, `order.prop__customer`, a member id column and
`order.created_sim_time`.
**Contracts:** `column_target_kinds`; `BaseConfig.exclude`; `BaseExcludeUnresolved`;
`plan.py`; `renders.py`.
**Steps:** `source → migrate (fan-out, 7 files) → author (plan tests, 2 files) → author (claim tests, 2 new files)`

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/derivations/reference_resolution.py` |
| Modify | `src/fabulexa_forge/config/models.py` |
| Modify | `src/fabulexa_forge/errors.py` |
| Modify | `src/fabulexa_forge/exporters/base/plan.py` |
| Modify | `src/fabulexa_forge/exporters/base/renders.py` |
| Modify | `examples/recipes/base/base-exclude-kind/config.yaml` |
| Modify | `tests/derivations/test_reference_resolution.py` |
| Modify | `tests/config/test_base_config.py` |
| Modify | `tests/exporters/base/_base_emits.py` |
| Modify | `tests/exporters/base/test_value_election_plan.py` |
| Modify | `tests/exporters/base/test_renders.py` |
| Modify | `tests/exporters/base/test_reference_keys.py` |
| Modify | `tests/exporters/base/test_engine.py` |
| Modify | `tests/exporters/base/test_provenance.py` |
| Modify | `tests/exporters/base/test_election_renders.py` |
| Modify | `tests/exporters/base/test_value_election_renders.py` |
| Modify | `tests/exporters/base/test_plan.py` |
| Modify | `tests/exporters/base/test_election_plan.py` |
| Create | `tests/exporters/base/test_any_kind_references.py` |
| Create | `tests/exporters/base/test_spanning_export.py` |
| Create | `docs/sprints/base-over-declared-types/demos/phase_2_base_over_declared_targets.py` |

**Tests:**
- `test_reference_resolution.py` (claim 9): `column_target_kinds` on the graph emit
  returns `('order',)` for `customer.prop__favourite`, `('customer', 'order')` for
  `engine__decision.prop__subject`, `()` for `prop__idle`, the member kind list for a
  `member__<f>__id`, None for `record_id` and for a non-reference `prop__`; raises
  `TableNotFoundError` for an absent table.
- `test_base_config.py` (claim 66 parse half): `exclude: [scheduler]` parses to a list;
  an `exclude` mapping, an empty list, an empty string and a repeated name each raise;
  the existing exclude tests move to the list grammar.
- Migrate (intent preserved): column-set, column-order and provenance assertions gain
  `origin` / `origin_number`; `ReferenceKey` field reads move to `target_kinds` /
  `per_kind_surfaces`.
- `test_plan.py` (claims 63 plan half, 65, 66, 67): `exclude: [doctor]` drops a kind;
  an unknown entry raises `BaseExcludeUnresolved`; rename accepts `origin`,
  `origin_number`, `ref_kind__<p>` and an any-kind `ref_index__<p>`; a `slice_only`
  any-kind property's `ref_kind__` / `ref_index__` key raises `BaseRenameSliceOnly`;
  `value_column_shipped` is False only when every declared target elects
  `record_index`; an empty `references_kinds` yields a `ReferenceKey` with
  `target_kinds == ()`; the three absent-target tests and `exclude.tables` tests are
  deleted. Dimensional's `exclude: {kinds, tables}` cases stay where they are, untouched.
- `test_election_plan.py`: `test_reference_to_absent_target_skips_gate_renders_verbatim`
  deleted; the rest migrated.
- `test_any_kind_references.py`: (58) `prop__<p>`, `ref_kind__<p>`, `<p>_key` in that
  order, the key the named record's `record_index`; (59) under `slice_at` before the
  target's creation the key is NULL and the id stays; (60) empty `references_kinds` ->
  BIGINT NULL key, `prop__<p>` verbatim; (61) a cell naming an undeclared kind -> NULL
  key, id kept; (62) `prop__<p>` follows each row's target election, the key unchanged;
  (63) every target `record_index` -> `prop__<p>` absent, kind and key shipped; mixed ->
  `VARCHAR` with `record_index` rows digit-rendered; an excluded target still resolves;
  (64) row count equals state-at's.
- `test_spanning_export.py`: (56) `origin`, `origin_number` right after
  `deactivated_at`, equal to the records values, at the tape's end and under
  `slice_at`; (57) with `DUPLICATED_K01_ROW`, `customer` carries k01 as many times as
  state-at does; (59) `engine__queue` q02 reads (`o03`, `order`, o03's key) at
  `slice_at` 40 and (`k02`, `customer`, k02's key) at the tape's end; (55) o03's
  `prop__state__fulfilment` NULL and `prop__run__fulfilment` 0 under `slice_at` 40;
  (75) two CSV exports byte-identical, two DuckDB exports content-identical (tables,
  columns, types, ordered rows), full and windowed, with identical notice sequences.

### Phase 3: The QA gates on a base export

**Delivers:** the trace gate on base's grammar and columns; the five gates passing on a
DuckDB base export of the spanning fixture; the sprint's closing checks.
**Demo:** writes the spanning fixture, exports the test's gated config (`mode: base`)
to DuckDB, runs `run_gates.sh` with `engine__pairing` allowlisted under `base:`,
prints the matrix, and asserts five PASS cells.
**Contracts:** `tools/qa/trace_domain.py`; `tests/qa/_gate_runs.py`.
**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Modify | `tools/qa/trace_domain.py` |
| Modify | `tests/qa/_gate_runs.py` |
| Modify | `tests/qa/test_trace_domain.py` |
| Modify | `tests/qa/test_run_gates.py` |
| Create | `docs/sprints/base-over-declared-types/demos/phase_3_base_gates.py` |

**Tests:**
- `test_trace_domain.py` (claim 78): a base export with `exclude: [engine__pairing]`
  passes and the report traces no `engine__pairing` table; `origin`, `origin_number`,
  `ref_kind__subject` and `ref_kind__head` are traced and pass; a base export at
  `slice_at: 40` (q02's `ref_kind__head` `order`, which the records column does not
  hold) passes; one fabricated
  `ref_kind__subject` cell fails (exit 1); under `keys: {customer: record_index}`,
  `prop__subject` is skipped (a target elects a non-`record_id` surface); with no
  election `prop__subject` is traced and passes.
- `test_run_gates.py` (claim 79 base half): a `base` run — the spanning fixture
  exported with `mode: base`, gated with an expected-empty allowlist
  `{base: {engine__pairing: "..."}}` — exits 0 with five PASS cells beside the two
  dimensional runs.
- Existing `tests/qa` cases unchanged and green.

**Phase gate (in addition to the sprint gates), all read before the commit:**
- `! grep -q '^base:' tests/port_ledger.yaml` (the `base` area is empty)
- `! grep -q 'test_cmd_export_base_mode_' tests/port_ledger.yaml`
- `! grep -rq 'reference-key-target-absent' src/` (claim 67, base half)

## What Doesn't Change

- State-at, row-state-events, the record-index and presentation-key residents, the
  recorded trail (sprint 1's; `build_recorded_trail_end_sql` and
  `RECORDED_TRAIL_COLUMNS` keep no production caller until sprint 3).
- Base's three horizons, self key, fixed-edge keys, `slice_only` omission notice,
  render elections, `declare_keys`, `resolve_base_table_keys`, the self-identity guard
  in `engine.py`, and the raw-ns fallback without an anchor.
- Dimensional's `exclude` (`ExcludeDecl`, `check_excluded_kind_not_sourced`,
  `check_excluded_table_not_sourced`), its tests, and the dimensional QA runs.
- Source, streaming, playback, corrupters, incremental, companion: no source change.
  Their ledgered tests stay ledgered; any that starts passing because of this sprint is
  removed from the ledger in the phase that makes it pass (Decision 22).
- `tests/exporters/base/_base_fixtures.py` (left for the incremental and companion
  ports), `tests/derivations/_fixtures.py`, `tests/_support/spanning.py`.
- `docs/examples/**` and every recipe but `base-exclude-kind`'s `config.yaml`.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/derivations/reference_resolution.py` | `column_target_kinds` |
| `src/fabulexa_forge/config/models.py` | `BaseConfig.exclude` a list of kinds, `exclude_shape` |
| `src/fabulexa_forge/errors.py` | `BaseExcludeUnresolved` docstring |
| `src/fabulexa_forge/exporters/base/plan.py` | `ReferenceKey` over declared targets; origin columns; one-list exclude; absent-target branch and notice deleted |
| `src/fabulexa_forge/exporters/base/renders.py` | origin join; any-kind pair, per-row key and value |
| `examples/recipes/base/base-exclude-kind/config.yaml` | `exclude: [queue]` |
| `tools/qa/trace_domain.py` | list exclude; verbatim origin / kind columns; any-kind skip rule |
| `tests/exporters/base/_base_emits.py` | new builder scaffold |
| `tests/exporters/base/test_*.py` (9 files) | rebuilt on the scaffold, migrated to the new shape |
| `tests/exporters/base/test_any_kind_references.py` | new: claims 58–64 |
| `tests/exporters/base/test_spanning_export.py` | new: claims 55–57, 59, 75 |
| `tests/derivations/test_reference_resolution.py` | claim 9 |
| `tests/config/test_base_config.py` | exclude list grammar |
| `tests/test_cli_export.py` | two base cases on the scaffold |
| `tests/qa/_gate_runs.py`, `test_trace_domain.py`, `test_run_gates.py` | base run and trace cases |
| `tests/port_ledger.yaml` | `base` area and two cli ids removed |
