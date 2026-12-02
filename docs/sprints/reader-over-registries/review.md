# Sprint Review: reader-over-registries

**Date:** 2026-12-01
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 2 | `distinct_prop_values` orphaned (no production caller); `partition_key` builder helper keeps the deleted type's name. No TODO/Future/pass scaffolding, no inert aliases. |
| 2. Consistency / DRY | clean | 0 | New registry parsers (`_floor_*`, `_optional_*`, `_parse_*`) read as one family with distinct shapes; no duplicate of a pre-existing helper found. |
| 3. Test names | observations | 1 | Ledgered `test_drops_non_exempt_slice_only_and_keeps_discriminator` / `..._non_subtyped_kind_...` keep sub-type names and the deleted carve-out assertion. |
| 4. Test value | observations | 2 | Floor/optional parametrizations have opaque ids (`path54-value54-named54`); claim-38 junction test imports a private function. No weak-assertion multiplication (`is not None` hits are mypy narrowing). |
| 5. Coverage | observations | 1 | Whole-suite 75% (3838 passed, 18 skipped, 2377 xfailed; ledgered areas uncovered by design). No new src file. `reader/sidecar.py` 97%; presentation-key mistype error branches uncovered. |
| 6. Type-ignore density | clean | 0 | 0 `type: ignore` added in tests. |
| 7. Spec <-> codebase | observations | 5 | Spec met in src (no `sub_type`/`record_roles`/`union_safe`/`combined_claim` in `src/`). Docs and one recipe still describe the deleted axis; stale docstrings; ledger addition outside the stated rule; builder edit. |
| 8. Workspace | clean | 0 | `git status --porcelain` empty. |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0 (ruff, mypy strict, bundles check all Passed). |
| 10. Demos | clean | 0 | All four exit 0, twice. Output identical across runs except phase 2's first line (a fresh temp-dir path). |

No bare base-format version literal added in src or tests (diff scanned). No config-boundary violation found: `keys` stays `| None` absence detection, the registry parsers carry optional members as absent and raise on floor breaks, `role_of` raises `KeyError` / `RegistryValueError`, `check_surface_declared` runs on every kind target.

## Findings

### Gate 1: Dead code

- **1.1 (observation)** `src/fabulexa_forge/reader/relations.py:199` `distinct_prop_values` has no production caller: its only user was dimensional `init`'s discriminator fan-out, deleted this sprint. Only tests (`tests/reader/test_relations.py`) and the `reader/__init__.py` re-export reference it, and its docstring (lines 206, 220) still cites the fan-out. Orphaned by the sprint, not added by it; delete with its tests when the owner decides.
- **1.2 (observation)** `tests/_support/sidecar_builder.py:~332` `partition_key` still carries the name of the deleted `PartitionKey` surface while now building a flat `key` claim.

### Gate 3: Test names

- **3.1 (observation)** `tests/derivations/test_truncated_tape.py:409` and `:429` (`test_drops_non_exempt_slice_only_and_keeps_discriminator`, `test_non_subtyped_kind_drops_its_slice_only_columns_too`) are ledgered (`tests/port_ledger.yaml:1617-1618`) and still assert the deleted slice-only carve-out (`prop__widget_type` kept). Sanctioned by the ledger for the derivations port; recorded so the port rewrites the claim rather than un-ledgering it.

### Gate 4: Test value

- **4.1 (observation)** `tests/reader/test_registries.py`: `test_below_the_floor_raises_naming_registry_entry_and_member` (58 cases) and `test_mis_typed_optional_member_parses_as_absent` have auto ids (`path54-value54-named54`), so a failure does not say which floor row broke. Add `ids=`.
- **4.2 (observation)** `tests/exporters/test_election.py:37,266` imports private `exporters.source.plan._resolve_member_field_edge` for claim 38. It is a one-call-site-in-src helper (`plan.py:558`, `:2141`); the test pins an internal. Acceptable only while no public surface exposes the junction member column typing.

### Gate 5: Coverage

- **5.1 (observation)** `src/fabulexa_forge/reader/sidecar.py` presentation-key error branches uncovered: 1010, 1021 (gaps shape/type), 1046, 1051 (key_space not object / class out of enum), 1080, 1085 (prefix/width mistyped, negative start), 1123, 1139 (claim not object, scalars mistyped). Spec claim 33 lists missing-member cases, not mistyped ones, so spec is met; these are real refusal paths with no test.

### Gate 7: Spec <-> codebase

- **7.1 (observation)** Stale docs naming the deleted axis: `docs/architecture/streaming.md:1413` (combined-stream NULL, `sub_type_columns`, per-sub-type streams), `:16,:41,:54,:68,:71-74`; `docs/architecture/key-election.md` (many rows: sub-typed election, `ElectionUnionUnsafe`, `ElectionSubTypeUnknown`); `docs/architecture/conformance.md` C12/C14 rows; `docs/CAPABILITIES.md:157,169,178,245` (`sub_types`); `docs/recipes/README.md:~193,~203` (fixture's `team_type` discriminator, `record_roles`, "stream's `sub_types` may scope it").
- **7.2 (observation)** `examples/recipes/streaming/custom-stream-name/config.yaml:23,27` still declares `sub_types`, so it now fails at load. Its two tests are ledgered (`port_ledger.yaml:2373-2374`); `test_stream_recipe_config_loads[custom-stream-name]` is a ledger addition outside the spec's "only additions allowed" rule (floor change, `test_fixtures` move) and is not among the five recipes the sprint deleted. Five sibling recipes were deleted while this one was left; the recipe is author-facing docs.
- **7.3 (observation)** Stale docstrings: `src/fabulexa_forge/reader/errors.py:63` ("naming the kind (and sub-type)"), `reader/documentation.py:356` ("A sub-typed kind's discriminator is `<kind>_type`"), `reader/relations.py:206,220` (see 1.1).
- **7.4 (observation)** `tests/_support/sidecar_builder.py` was edited (`record_index` claim -> `branch_stable: false`) though the spec's "What Doesn't Change" freezes it; a control decision, and the change follows the contract. Spec note to update.
- **7.5 (observation)** Carried items judged: `seed_mixer_run` in `streaming/mixer/scheduler.py` no longer has a `sidecar` param (removed with its import, beyond the spec's docstring-only scope; the removal is right, callers type-check). Demo prints dimensional init roles as `dim`/`fact` because that is the config `role` enum the proposal writes (`dimensional/init.py:221,324`), not a defect. No script-edit collateral damage found: ruff, mypy, and the suite (0 failed) are clean and the sub-type grep over `src/` is empty.

## Recommendation

**APPROVED-WITH-NOTES** — no blockers; 11 observations recorded above (1.1, 1.2, 3.1, 4.1, 4.2, 5.1, 7.1, 7.2, 7.3, 7.4, 7.5). Mergeable.
