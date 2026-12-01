# Sprint Review: ledger-and-fixture-builder

**Date:** 2026-12-01
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

Re-review after the blocker fix loop (HEAD 23451a3). Diff base 5381a44; commits 7cb4b1a (phase 1), cf91a09 (phase 2), 504816d and 23451a3 (review cleanup). **7-B1 is resolved** by `tests/_support/test_sidecar_builder.py::test_format_15_emit_spanning_declarations_writes_agreeing_files`: it builds, through `write_emit` alone, an `order` type with a `fulfilment` lifecycle, unit capacity (`capacity__units`, `membership__order__capacity__holders`), a `made_by` origin with parent link, and an `engine__queue` kind whose columns come from `any_kind_reference_columns`; it validates against the vendored schema and calls the new `_assert_files_agree` (DuckDB tables == sidecar tables; per table columns and types in order, row count, no constraints), plus per-table rows [1,1,1]. The helper is sound and is also used by the minimal-emit test. Nearly all code is test-support under `tests/_support/`; `port_ledger.py` and `sidecar_builder.py` are treated as the source.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 1 | Only src change is the literal; no TODO/Future/print; ~16 one-call decomposition helpers in the builder |
| 2. Consistency / DRY | observations | 1 | Three near-identical `_db_*` connect/fetch/close helpers in the builder's test file |
| 3. Test names | clean | 0 | Names, docstrings and bodies agree (ledger tests and builder tests read in full) |
| 4. Test value | clean | 0 | No weak-assertion shapes; exact-value asserts; multiplication already parametrized (SC4 gap is under Gate 7) |
| 5. Coverage | observations | 1 | port_ledger.py 100%; sidecar_builder.py 99% (2 missed lines: 779, 858), one an error path |
| 6. Type-ignore density | clean | 0 | No `type: ignore` added this sprint |
| 7. Spec <-> codebase | observations | 4 | 7-B1 resolved; 4 observations remain |
| 8. Workspace | clean | 0 | `git status --porcelain` empty at start and end of the review |
| 9. Pre-commit | observations | 1 | `pre-commit run --all-files` passes; mypy on the builder file (outside the hook) fails |
| 10. Demos | clean | 0 | Both demos exit 0 and print identical output on two runs; both end SUCCESS |

Gates run (re-review: targeted runs 121 passed; port_ledger.py 100%, sidecar_builder.py 99% unchanged; pre-commit --all-files passes; both demos exit 0 and are identical across two runs; workspace clean; the full `make check` below is from the first review, the only change since is one added passing test): `make check` under the gate lock: 3809 passed, 18 skipped, 2704 xfailed, 1 warning, exit 0. Second full run, `--randomly-seed=2929`, under the lock: same totals, green. Targeted `tests/_support/test_port_ledger.py` + `test_sidecar_builder.py`: 120 passed. Ledger: 2706 entries in 17 areas, each list sorted, no `fixture-builder` area, both Kafka ids present under `integration`.

## Findings

### Gate 1: Dead code

- **obs 1.1**: `tests/_support/sidecar_builder.py` splits `write_emit` into ~16 helpers each called from one site (`_origin_entry` 719, `_type_entry` 733, `_state_entry` 756, `_lifecycle_entry` 770, `_state_domain` 783, `_lifecycle_props` 560, `_units_props` 580, `_booking_props` 609, `_parent_link_props` 617, `_apply_overrides` 635, `_check_declarations` 879, `_check_references` 908, `_check_rows` 931, `_enum_domains` 961, `_write_database` 996, `_derive_tables` 1026). They are named, docstringed steps that keep `write_emit` readable, not duplicates; recorded per the skill's single-call rule, not blocked. Severity: observation.

### Gate 2: Consistency / DRY

- **obs 2.1**: `tests/_support/test_sidecar_builder.py:157-183` defines `_db_columns`, `_db_rows`, `_db_tables`, each a `duckdb.connect(read_only=True)` / query / `close` of the same shape. The spec points at `tests/_support/duckdb_introspect.py` for the catalog; that sibling exposes only `constraint_types`, so the helpers grew beside it. Severity: observation.

### Gate 5: Coverage

- **obs 5.1**: `tests/_support/sidecar_builder.py:858` (a type listing an undeclared lifecycle; `ValueError` in `_lifecycle_subjects`) is an uncovered error condition; `:779` (`LifecycleDecl.description` written into the entry) is an uncovered branch. Neither is in the spec's net list. Severity: observation.

### Gate 7: Spec <-> codebase

- **7-B1 (RESOLVED)**: success criterion 4 now covered by `test_format_15_emit_spanning_declarations_writes_agreeing_files` (see header).
- **obs 7.1 (known item a; spec-time miss)**: `tests/test_contract_vendored.py::test_schema_covers_supported_version` is ledgered (`tests/port_ledger.yaml:213`) although spec line 196 says it passes at 15. With `--runxfail` it fails: `_MINIMAL_SIDECAR` (branches without `replication`, no registries) no longer validates against the 15 schema. The implementer's decision is right and the spec claim is wrong. Severity: observation.
- **obs 7.2 (known item b)**: `tests/_support/port_ledger.py:162` skips `check_stale` as a whole under `--lf`, so the missing-file refusal is skipped too, whereas the spec's contract text says only the stale-id check is skipped and lists the missing file as a separate Raises clause. The doc's table groups both as "stale id", so the implementation is consistent with the doc and defensible, but a missing file is detectable under `--lf`. No test pins either behavior. Severity: observation.
- **obs 7.3 (known item c)**: Phase 2 ledgered 22 tests outside `tests/_support/` (reader 7, dimensional 3, source 1, streaming 3, derivations 6, datasets 1, cli 1) that call `write_emit` in the old shape. The spec says every existing caller fails inside a ledgered test and lists the ledger as modified, but never says entries would be added; the implementer recorded it as a decision. Consistent with the spec's intent. Severity: observation.
- **obs 7.4 (known item e; builder read line by line, plus one stale docstring)**: No contract divergence found. Signatures, dataclass fields and docstrings of `StateDecl`, `LifecycleDecl`, `OriginDecl`, `TypeDecl`, `EngineKindDecl`, `Defect`, `reference_columns`, `any_kind_reference_columns` and `write_emit` match the doc. Derived attributes match the spec bullets (parent link `immutable`, never `required`; `run__` required; `capacity__queue` references `engine__queue` with an `engine_written` sibling; engine kind `engine_owned: true`, no `engine_written`; default branch carries `replication: ""`; `machinery: false` is contract-fixed). Independence holds: the only `fabulexa_forge` import is `SUPPORTED_BASE_FORMAT_VERSION`; the schema is read from `contract/` by the module's own path. Defect semantics are right (sidecar transform on a deepcopy, DDL from the untouched tables, schema validated before either file is written, `schema_valid=False` skips only schema validation). Config boundary: nothing to flag; the `extra` / `branches` / `base_format_version` defaults are the doc's own internal-helper contract, and each construction net raises a named `ValueError`. One stale item: `tests/_support/slice_emit.py` docstring says it rewrites the sidecar "through `write_emit`" while still using the old call shape; the spec leaves that caller to its port. Severity: observation.
- **7c**: no spec-time duplicate found. `prop_column`, `enum_options` and the key-space constructors are kept as the spec says; the new helpers have no equivalent among the `tests/_support/` siblings.

#### Claim -> test map

Phase 1 (`tests/_support/test_port_ledger.py::`):

| Claim | Test |
|---|---|
| Listed failing test reports xfailed, reason "awaits the <area> port", exit 0 | `test_listed_failing_test_reports_xfailed_with_area_reason` |
| Fixture raising in setup reports xfailed | `test_listed_test_failing_in_setup_reports_xfailed` |
| Listed passing test fails the run with XPASS(strict) | `test_listed_passing_test_fails_the_run_strictly` |
| Listed id, file missing: collection error naming the id | `test_listed_id_in_missing_file_is_a_usage_error` |
| Listed id in file collected whole (directory and file path), no such test: error naming the id | `test_listed_id_missing_from_whole_file_is_a_usage_error[tests]`, `[tests/test_a.py]` |
| File narrowed by node id to another test: no error, narrowed test runs | `test_listed_id_in_file_narrowed_by_node_id_has_no_effect` |
| File not collected: no error | `test_listed_id_in_uncollected_file_has_no_effect` |
| `-k`, `-m`, `--deselect` excluding a listed test: no error, exit 0 | `test_filters_excluding_a_listed_test_never_make_it_stale` (3 params) |
| `--lf`: still marked xfail; stale id raises no error | `test_last_failed_still_marks_and_skips_the_stale_check` |
| Id listed twice; ledger not an area->list mapping: usage error | `test_id_listed_twice_is_a_usage_error`, `test_ledger_not_an_area_to_list_mapping_is_a_usage_error` (also `test_missing_ledger_file_is_a_usage_error`) |
| Unlisted failing test still fails the run | `test_unlisted_failing_test_still_fails_the_run` |
| Existing tests: whole suite under the seeded ledger | `make check` green (3809 passed, 2704 xfailed) |
| Five `test_contract_vendored.py` tests deleted, not ledgered | verified by diff (no test needed) |
| `--lf` with a missing-file id (known item b) | GAP: no test pins it (observation 7.2) |

Phase 2 (`tests/_support/test_sidecar_builder.py::`):

| Claim | Test |
|---|---|
| Minimal emit: both files, schema-valid, DDL = sidecar, rows count, `surface`, default trunk | `test_minimal_emit_writes_agreeing_valid_files` |
| Records column order (two lifecycles, units, two `made_by` out of id order, fixed reference) | `test_records_columns_follow_contract_schema_order` |
| `presentation_id` at slot 3 | `test_presentation_id_takes_slot_three` |
| Booking block, seven columns, default pairs, `booking_supply` | `test_booking_capacity_renders_booking_block` |
| Each row of the default temporal-pair table | `test_default_temporal_pair_as_written` (10 params), `test_booking_capacity_renders_booking_block`, `test_engine_written_reference_sibling_carries_engine_written` |
| `temporal_overrides`: replaced; refused for state/run/units/queue, tracked parent link, unknown, author property, implication | `test_temporal_overrides_replace_overridable_pairs`, `test_temporal_overrides_refused` (8 params) |
| Engine kind records columns, `engine_owned`, `description`, no `engine_written` | `test_engine_kind_records_table` |
| `any_kind_reference_columns` shape; both constructors refuse broken pair | `test_any_kind_reference_columns`, `test_reference_columns`, `test_reference_constructors_refuse_broken_implication` |
| Registries (types, lifecycles, engine_kinds; sorted keys) | `test_registries` |
| Type collections in schema order, membership tables | `test_type_collections_and_membership_tables[units]`, `[booking]` |
| `enum_domains` merge; derived pair refused | `test_enum_domains_derived_and_merged`, `test_enum_domains_supplied_derived_pair_refused` |
| Row values stored exactly as given | `test_row_values_stored_exactly_as_given` |
| Nets (missing/unknown column, undeclared table, name pattern, lifecycle by none/two, out-of-order, `made_by` parent, reference target, `element_columns` keys, reserved `extra`) | `test_net_missing_column`, `test_net_unknown_column`, `test_net_undeclared_table`, `test_net_name_outside_author_pattern`, `test_net_lifecycle_listed_by_no_type`, `test_net_lifecycle_listed_by_two_types`, `test_net_type_lifecycles_out_of_order`, `test_net_made_by_parent_undeclared`, `test_net_reference_target_undeclared`, `test_net_element_columns_keys_differ`, `test_net_reserved_extra_member` (7 params) |
| `Defect`: sidecar before, database after, `schema_valid=False` skips schema only, breaking defect raises | `test_defect_sidecar_transform_applied_before_writing`, `test_defect_database_transform_applied_after_writing`, `test_defect_schema_valid_false_skips_schema_validation`, `test_defect_schema_valid_false_keeps_construction_nets`, `test_defect_schema_breaking_without_declaration_raises` |
| Version-gate form | `test_version_gate_fixture_writes_sentinel` |
| `prop_column` / `identity_column`: refusals, eight accepted names, a refused one | `test_prop_column_refuses_broken_implication`, `test_identity_column_accepts_identity_names` (8), `test_identity_column_refuses_other_names` |
| Independence (AST) | `test_builder_imports_only_the_version_literal_from_the_package` |
| Old builder ids removed from ledger; `fixture-builder` area gone | verified in `tests/port_ledger.yaml`; no test |

Success criteria:

| Criterion | Evidence |
|---|---|
| `make check` green with ledger | exit 0, 3809 passed / 2704 xfailed |
| Second seed green | `--randomly-seed=2929`: green, same totals |
| Every ledger rule (claims 17-22) has a passing pytester test | the Phase 1 rows above (one GAP: `--lf` + missing file) |
| One test builds lifecycle + unit capacity + `made_by` + any-kind engine kind, both files agree | `test_format_15_emit_spanning_declarations_writes_agreeing_files` |
| Builder imports only the version literal | `test_builder_imports_only_the_version_literal_from_the_package` |
| No `fixture-builder` area | confirmed |

GAP count: 1 (`--lf` + missing file, an observation).

### Gate 9: Pre-commit

- **obs 9.1 (known item d)**: `pre-commit run --all-files` passes every hook. `uv run mypy tests/_support/sidecar_builder.py` reports `tests/_support/sidecar_builder.py:1137: error: "object" has no attribute "name"  [attr-defined]` (`{decl.name for decl in (*types, *engine_kinds)}`: the tuple joins `TypeDecl` and `EngineKindDecl`, which mypy infers as `object`). The hook runs mypy over `src` only and the language server reports no diagnostics, so no gate breaks; it is a latent typing error in an otherwise annotated file. Severity: observation.

## Recommendation

**APPROVED-WITH-NOTES** — no blockers. Eight observations (1.1, 2.1, 5.1, 7.1, 7.2, 7.3, 7.4, 9.1).
