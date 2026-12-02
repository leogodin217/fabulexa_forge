# Sprint Review: dimensional-membership-and-domain

**Date:** 2026-12-02
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 1 | No scaffolding/TODO/`pass`; three dead `emit_dir = spanning_dir` aliases in `test_rebasing.py`. Every sprint-added public symbol has a production caller. |
| 2. Consistency / DRY | observations | 2 | Three two-case message renderers (spec-mandated); `PROP_PREFIX` now imported by validation while the spine keeps a local copy. The two-case logic itself is shared once (`notice_values_outside_domain`). |
| 3. Test names | clean | 0 | Names read against bodies for the new files and the claim tests in `test_grains`, `test_validation`, `test_membership_edges`; each pins what it claims. |
| 4. Test value | clean | 0 | Claims 27-40, 47-51, 68 each map to a test with exact-value assertions. The only `is not None`/`isinstance` asserts are type-narrowing before use. No `type: ignore` added. |
| 5. Coverage | observations | 2 | Targeted run: 1135 passed, 1106 xfailed (ledger), exit 0. Sprint-touched modules 87-99% except `source/plan.py` (ledgered tests). Uncovered error branches in `fk.py`. |
| 6. Type-ignore density | clean | 0 | Zero `type: ignore` added in tests. |
| 7. Spec <-> codebase | observations | 4 | Contracts match; documented deviations only (see Findings). Ledger arithmetic matches the spec (89 dimensional ids). |
| 8. Workspace | clean | 0 | `git status --porcelain` empty before and after the gates; no `.bak` files tracked. |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0 (ruff, ruff format, mypy strict src, understand bundles all Passed). |
| 10. Demos | clean | 0 | 4 demos x 2 runs, all exit 0, output byte-identical between runs per demo. |

## Findings

### Gate 1: Dead code
- **obs 1**: `emit_dir = spanning_dir` is a pure alias in three tests of `tests/exporters/dimensional/test_rebasing.py` (the `spanning_dir` fixture can be used directly). Observation.

### Gate 2: Consistency / DRY
- **obs 2**: `_outside_domain_message` (`dimensional/validation.py`), `_where_value_outside_domain_message` (`source/plan.py`) and `_where_outside_domain_message` (`streaming/selection.py`) share the same two-case structure and differ only in nouns; the spec prescribes all three. Observation.
- **obs 3**: `dimensional/validation.py` imports `PROP_PREFIX` from `reader.records_columns` while `selection_spine.py` keeps its own `_PROP_PREFIX` (pre-existing, justified there as mode-neutral). Observation.

### Gate 5: Coverage
- **obs 4**: `exporters/dimensional/fk.py:289-290` (kind owns no collection) and `:395-397` (no reference field on the table) are error branches no test reaches; both are spec'd MembershipEdgeResolvable cases. Observation.
- **obs 5**: `exporters/source/plan.py` ~1543-1548: the renamed "outside the declared domain" renderer wording is not exercised by any active test (the source tests that would hit it stay ledgered per the spec), so the source-mode wording change is unpinned until its port. Observation.

### Gate 7: Spec <-> codebase
- **obs 6**: `check_predicate_values_declared` takes `table_decl: TableDecl`, not the spec's `source: SourceDecl`. The spec allows this ("if that requires the TableDecl ... record the signature change"); recorded only implicitly in commit notes. Observation.
- **obs 7**: Claim 68's removing variant fails {C1, C12}, not C12 only (schema requires `engine_written`); orchestrator Decision 1. Spec text should be corrected. Observation.
- **obs 8**: The spec's Breaking Changes line saying the code appears on stderr is inaccurate (CLI prints the message); orchestrator Decision 3. Also, active-looking ledgered tests (`tests/exporters/test_notices.py::test_export_window_threads_sink_to_dimensional_compile`, `streaming/test_notice_sink.py`, `playback/test_stream_*`) still assert `discriminator-value-unobserved`; they are ledgered by design and will need updating at their port. Observation.
- **obs 9**: `grains.py` still passes `property_name=source.property or ""` to the reader (reader unchanged per spec lines ~296-298, 632). It is not a config-boundary violation: a membership grain without `property` is refused at parse (`test_membership_grain_without_property_refused_at_parse`), so the `""` is unreachable. Claim 29's engine-named-type scenario is tested on a schema-invalid Defect (Decision 2). Observation.

Config boundary: no defaulted or invented author values found in the diff; `fk.where or {}` is pre-existing absence handling. Strict expected failures live only in `tests/port_ledger.yaml`; no skip/xfail marker was added this sprint (existing `pytest.skip` calls in unrelated integration/recipes tests predate it).

## Recommendation

**APPROVED-WITH-NOTES** - no blockers; 9 observations recorded above.
