# Sprint Review: dimensional-init-and-gates

**Date:** 2026-12-02
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | clean | 0 | No scaffolding/TODO; every added public symbol (`reference_fields`, `spanning_dimensional_config_text`, tools helpers) has a production or test caller |
| 2. Consistency / DRY | observations | 2 | single-site helper; trivial wrapper |
| 3. Test names | clean | 0 | Names checked against bodies in test_init, test_cli_init, tests/qa |
| 4. Test value | observations | 1 | chained-compare assertion |
| 5. Coverage | observations | 1 | init.py 99%; line 230 uncovered |
| 6. Type-ignore density | clean | 0 | 2 `arg-type` ignores moved, not added; no bare format-version literal found |
| 7. Spec <-> codebase | clean | 0 | Contracts match; decisions in notes consistent with code |
| 8. Workspace | clean | 0 | `git status --porcelain` empty before review.md |
| 9. Pre-commit | clean | 0 | All hooks pass on changed files |
| 10. Demos | observations | 1 | phase 2 output differs by temp path |

## Findings

### Gate 2: Consistency / DRY
- **observation**: `_type_stub_name` has one call site (init.py:454, called init.py:526); inline candidate.
- **observation**: `resolve_elections` is now `dict(cfg.get("keys") or {})` (tools/qa/trace_domain.py:114), a trivial wrapper.

### Gate 4: Test value
- **observation**: `assert len(found) == sum(...) > 0` (tests/exporters/dimensional/test_init.py:638) is a chained compare; split into two exact assertions.

### Gate 5: Coverage
- **observation**: init.py:230 (engine-kind `<name of the K table>` target placeholder) is never exercised by the targeted tests. init.py 99% (184 stmts, 1 miss). New tests/qa files all execute (89 passed, 2 xfailed). tools/qa run as subprocesses, not measured.

### Gate 10: Demos
- **observation**: phase_2_qa_gates.py prints a random mktemp path (line 11 of output) so two runs differ byte-wise; all gate results identical. phase_1 identical.

## Recommendation

**APPROVED-WITH-NOTES** (no blockers).
