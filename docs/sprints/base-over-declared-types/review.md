# Sprint Review: base-over-declared-types

**Date:** 2026-12-03
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

Diff base: 63c874c (plan commit); phases 650a354, afe9fc6, 88abb56.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 3 | unused `_REF_KIND_PREFIX`; membership branch of `column_target_kinds` has no production caller yet; duplicated `ref_index__` literal |
| 2. Consistency / DRY | observations | 1 | six helpers each called from exactly one site |
| 3. Test names | clean | 0 | every new test name and docstring read against its body; claims named match assertions |
| 4. Test value | observations | 1 | one config test repeats an assertion of an existing one |
| 5. Coverage | observations | 2 | 291 passed; plan 99%, renders 100%; one new error-ish branch uncovered; tools/qa unmeasured in-process |
| 6. Type-ignore density | clean | 0 | zero `type: ignore` added in tests |
| 7. Spec <-> codebase | observations | 3 | architecture/recipe docs still describe retired grammar and notice; spec contract text not amended for Decision 11; unspecced scd2 quoting |
| 8. Workspace | clean | 0 | `git status --porcelain` empty before and after demos |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0, all hooks Passed |
| 10. Demos | observations | 1 | phase 3 demo output differs between runs only by a temp-dir path |

Config-boundary review (primary focus): no violation. `BaseConfig.exclude` has no default
beyond absence detection (`None`), `exclude_shape` raises on empty/blank/duplicate,
`_apply_exclude` raises `BaseExcludeUnresolved`. `elections.get(t, "record_id")` in
`tools/qa/trace_domain.py` is the election default (mode-definitional), in a QA tool.
The rendered-type rule and Decision 11 (verbatim id under VARCHAR, NULL otherwise) match
`renders.py::_render_reference_value`.

## Findings

### Gate 1: Dead code

- **finding 1** (observation): `_REF_KIND_PREFIX` is defined and never referenced
  (`src/fabulexa_forge/exporters/base/plan.py:107`; find_references returns only the
  definition). Delete it.
- **finding 2** (observation): the membership branch of `column_target_kinds`
  (`src/fabulexa_forge/derivations/reference_resolution.py`, the `member__<f>__id` arm) has
  only test callers; the sole production caller (`plan._resolve_reference_keys`) reads
  records columns. Spec-prescribed (sprint 3 consumes it), so scaffolding by design, but at
  sprint end-state it is a symbol arm with no production path.
- **finding 3** (observation): `renders.py` builds `f"ref_index__{rk.property_name}"` inline
  (`src/fabulexa_forge/exporters/base/renders.py`, in `build_base_render_sql`) while plan.py
  now owns `_REF_INDEX_PREFIX`; the two spellings can drift.

### Gate 2: Consistency / DRY

- **finding 1** (observation): helpers with exactly one call site (find_references):
  `plan._surface_type` (plan.py:429, caller :462), `plan._omitted_domain`,
  `renders._origin_relation_sql` (renders.py:194, caller :318), `renders._edge_key_expr`
  (:399, caller :612), `trace_domain.base_verbatim_column` (trace_domain.py:244, caller
  :360), `trace_domain.any_kind_surface_elected` (:253, caller :369). Spec 7c: the spec named
  several of these; inlining is the skill's remedy. Not a duplicate of an existing helper.

### Gate 4: Test value

- **finding 1** (observation): `tests/config/test_base_config.py::test_exclude_list_parses`
  asserts what `test_mode_base_with_exclude_and_rename_parses` already asserts
  (`config.base.exclude == ["scheduler"]`).

### Gate 5: Coverage

- **finding 1** (observation): `src/fabulexa_forge/derivations/reference_resolution.py:189`
  (`column_target_kinds`: `if column is None: return None`) is uncovered; every parametrized
  case names an existing column. The absent-column path is untested.
- **finding 2** (observation): `tools/qa/trace_domain.py` (199 stmts) and
  `tools/qa/scd2_windows.py` show 0% in-process because the gates run as subprocesses; the
  sprint's trace rules are decided by `tests/qa/test_trace_domain.py` outcomes, not measured.
  Run: `gate uv run pytest tests/exporters/base tests/config/test_base_config.py
  tests/derivations/test_reference_resolution.py tests/qa --cov=...` -> 291 passed;
  base/plan.py 99% (1221 pre-existing), base/renders.py 100%, base/engine.py 98%.

### Gate 7: Spec <-> codebase

- **finding 1** (observation): docs still describe retired behavior:
  `docs/architecture/notices.md:46` and `:79`, `docs/architecture/base.md:230` and `:433`
  (`reference-key-target-absent`); `docs/recipes/README.md:396` shows the old
  `base: {exclude: {kinds: [...]}}` form for the `base-exclude-kind` recipe, whose config was
  changed this sprint. Spec success criterion greps `src/` only; the recipe README is the
  primary author-facing doc.
- **finding 2** (observation): spec Contracts section (`spec.md` renders.py bullet "a row
  naming a kind outside the targets renders its id verbatim") was not amended; only Decision
  11 records the NULL-under-non-VARCHAR ruling. Implementation follows Decision 11
  (`renders.py::_render_reference_value`, `undeclared = verbatim if rk.rendered_type ==
  "VARCHAR" else "NULL"`); the contract text contradicts it.
- **finding 3** (observation): `tools/qa/scd2_windows.py` quoting of table identifiers is not
  in the spec's contracts; recorded only in the phase-3 note. Behavior-preserving and
  needed for the reserved kind name `order`.
- Spec-vs-implementation contracts otherwise match: `column_target_kinds`, `exclude_shape`,
  `ReferenceKey` shape, `_apply_exclude`, rename/render domains, `ORIGIN_COLUMNS`, column
  order, `export_to_duckdb`/`run_gates_command` signatures, trace rules. Notes decisions
  (all three phases) agree with the code.

### Gate 10: Demos

- **finding 1** (observation): `phase_3_base_gates.py` run twice: exit 0 both times, same
  matrix and SUCCESS line; only the line "gate detail JSON/logs were under /tmp/tmp.XXXX/"
  differs (temp path printed by `run_gates.sh`). Phases 1 and 2 byte-identical.

## Recommendation

**APPROVED-WITH-NOTES** — no blockers; 12 observations recorded. Mergeable.
