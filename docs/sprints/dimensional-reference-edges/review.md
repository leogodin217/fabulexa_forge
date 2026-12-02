# Sprint Review: dimensional-reference-edges

**Date:** 2026-12-02
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)
**Diff base:** 802aa6e (merge-base with base-format-15); HEAD fdb92c2

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 2 | No scaffolding/TODO/dead aliases; two single-call helpers (`_column_hops`, `_render_path`) |
| 2. Consistency / DRY | observations | 3 | Population composition parallels grains.py; `"ref_kind__"` literal in tape; slice-only message names source col for siblings |
| 3. Test names | clean | 0 | Names match bodies; claim ids cited in docstrings |
| 4. Test value | observations | 2 | Claim 17 history_interval case and claim 22 any-kind edge at T=30 pin no NULL / no rows |
| 5. Coverage | observations | 1 | All new files >=85%; one sprint-added error branch uncovered (reference_resolution.py:212-213) |
| 6. Type-ignore density | clean | 0 | 1 added `type: ignore[call-arg]` across the sprint's tests |
| 7. Spec <-> codebase | observations | 3 | Spec says q02 versions "o03, k02" (impl: NULL, o03, k02); spec-time duplication of grain composition; claim-6 third path |
| 8. Workspace | clean | 0 | `git status --porcelain` empty before and after |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0, all hooks Passed, no files modified, under gate lock |
| 10. Demos | clean | 0 | All 4 demos exit 0; byte-identical output across two runs |

Gate evidence: scoped pytest+coverage (tests/exporters/dimensional tests/derivations tests/reader tests/config, under lock): 2613 passed, 183 xfailed, 0 failed, 0 XPASS. `dimensional` key absent from tests/port_ledger.yaml. No bare base-format version literal in the diff. No test silenced outside the ledger (no skip/xfail/skipif added). No new `property or ""`; grains.py asserts.

## Findings

### Gate 1: Dead code
- **1.1** `_column_hops` (derivations/reference_resolution.py:108) has one call site (`build_reference_graph`, :150). Inline candidate. observation
- **1.2** `_render_path` (derivations/reference_resolution.py:340) has one call site (:389). Inline candidate. observation
- Checked: `# Future`/`# TODO` none; `pass$` hits are pre-existing; every sprint-added public symbol has a production caller (`ref_sibling_property` -> windowing/validation; `split_any_kind_history_value` -> tape + scd; `fk_destination_population_sql` -> fk/windowing; `build_reference_graph`/`find_reference_paths` -> `resolve_reference_path`).

### Gate 2: Consistency / DRY
- **2.1** `fk_destination_population_sql` (exporters/dimensional/populations.py ~:105-167) composes the reader relation per grain with the same argument mapping the grain builders use (grains.py `build_history_point_sql` / `build_history_interval_sql` / membership at :423). Two parallel compositions can drift (e.g. a new predicate added to a grain but not the population). Spec-prescribed. observation
- **2.2** derivations/truncated_tape.py:450-454 uses bare literals `"ref_kind__"` / `len("ref_kind__")` although `REF_KIND_PREFIX` exists in reader/records_columns.py (imported by validation.py). Sibling `"ref_index__"`/`"prop__"` literals there are pre-existing style. observation
- **2.3** validation.py:992 `check_slice_only_column_reads` names the identity column (the source read) for a sibling read but the output column for a direct read; the two refusal shapes differ for the same rule. Matches spec Decision 20 text; surfaced item from phase work. observation
- Checked: `_fk_population_variance` (windowing.py:244) single call site but non-trivial; not flagged. `check_scd2_tracked_sibling_refused` recomputes the tracked-name set per column (validation.py:1188), minor.

### Gate 4: Test value
- **4.1** Claim 17, history_interval case (tests/exporters/dimensional/test_fk_closure.py:240-250): population equals the distinct record ids, but both couriers carry the series, so expected is `{o01: r01, o02: r01, o03: r02}` with no NULL; no outside target is shown dropping to NULL for a history_interval destination. The closure is decided there only by the population-equality assert. observation
- **4.2** Claim 22 (tests/exporters/dimensional/test_spanning_fk_closure.py:223-252): at T=30 `fact_decision` is empty, so the any-kind `subject` edge is checked only at the slice; the any-kind edge at a mid-run horizon is vacuous. The assertion `early["fact_decision"]["decision_id"] == []` documents it. observation
- Checked: no `len(x) > 0` weak asserts; the `is not None` hits are narrowing asserts. Parametrization used where bodies repeat. `test_identity_sibling_key_column_refused` differs from the column-read case only by `key=`; acceptable.

### Gate 5: Coverage
- New files: test-only (tests/exporters/dimensional/test_fk_closure.py, test_reference_edges.py, test_spanning_fk_closure.py) and demos; no new src file. Touched src: reference_resolution 96%, truncated_tape 99%, fk 98%, lookup 95%, populations 100%, scd 100%, windowing 93%, validation 98%, records_columns 100%.
- **5.1** derivations/reference_resolution.py:212-213: `_reference_column` branch for a hint kind with no records table is untested (a sprint-added error condition). observation

### Gate 6: Type-ignore density
- One `# type: ignore[call-arg]` added (a SourceDecl construction in a test). Below heuristic. Clean.

### Gate 7: Spec <-> codebase
- **7.1** Claim 41 / Phase 4 demo text: spec says q02's versions are "`o03`, then `k02`". Fixture and impl yield three versions (NULL at mint 10, `o03` at 20, `k02` at 60); impl and test (test_scd.py:1460) are correct, spec text is imprecise. Update spec wording. observation
- **7.2** Contract compliance (7b): signatures of `PathHop`, `ReferenceHop`, `HopHint`, `build_reference_graph`, `find_reference_paths`, `resolve_path_hint`, `resolve_reference_path`, `build_reference_path_sql`, `split_any_kind_history_value`, `fk_destination_population_sql`, `ref_sibling_property`, `check_scd2_tracked_sibling_refused` match the spec. Sprint notes' decisions (accepted by control) are consistent with the code. Accepted-by-control items not re-litigated: `spanning_dimensional_config()` returns ExportConfig; claim 6 lists three paths (the third real: prop__head->customer) and test asserts both spec-named ones.
- **7.3** (7c) Spec-time miss: the spec prescribes a new per-grain population composition (2.1) rather than extracting one shared grain-relation helper both the grain builders and the population use. Calibrate spec process. observation
- Config boundary: no defaulted author-configurable values added. `column.references_kinds or ()` is sidecar-sourced; `source.where` absence is genuine "no predicate"; history-grain `property or ""` removed in favour of asserts (parse-required).

## Recommendation

**APPROVED-WITH-NOTES** -- no blockers; observations above are for the user's per-item decision.
