# Sprint Review: revendor-20

**Date:** 2026-12-22
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)
**Diff:** `eab7af85` against the working tree (phases 1-7 committed, phase 8 uncommitted). Golden data files not read.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 1 | No TODO/Future, no added `pass`, no new src file, `ContractRule` and `contract_rules.py` gone; one stale comment. |
| 2. Consistency / DRY | observations | 3 | Oracles reuse the reader's predicates; a few duplicated constants and a second dense-order statement. |
| 3. Test names | clean | 0 | Sampled, not exhaustive: new tests with order/restore/refusal names read or screened for assertions; pushdown and C23 tests do what they say. |
| 4. Test value | clean | 0 | AST screen found no group of 3+ new tests with identical bodies modulo literals, no duplicate new helpers, no `len > 0` / `is not None` assertions added. |
| 5. Coverage | observations | 2 | Scoped runs only, single process. `reader/conformance.py` 98% (626 passed); corrupters run over `test_declared_codes.py` alone (176 passed). |
| 6. Type-ignore density | clean | 0 | No `type: ignore` or `pyright: ignore` added in src or tests. |
| 7. Spec <-> codebase | observations | 2 | C21-C26, clauses of C3/C10/C12/C18, pushdown handling, sidecar types, builder and version 5 match the spec. |
| 8. Workspace | clean | 0 | Only the phase 8 modified files; no untracked files before this report. |
| 9. Pre-commit | clean | 0 | `--files` over every changed, non-deleted file (not `--all-files`): all hooks passed, tree unchanged. |
| 10. Demos | clean | 0 | None (standard tier; `demo: ""` on every phase). |

## Spec success criteria

- `contract/base-format.md` and `.schema.json` are byte-identical to `docs/contract/` at tag `base-format-20-freeze`: **met**.
- No source, test or page names `contract_rules` / `contract-only` outside `docs/migrations/` and sprint dirs: **met**. The only other hits are the refusal test's inputs in `tests/corrupters/test_manifest_models.py` and a parameter id derived from them in `.test_durations`.
- Agreement with composite's `check_published_conformance.py`, `allowed-moves.toml`, `gate make check`, CI: **not checked here** (no real-emit runs, no whole suite).

## Findings

### Gate 1: Dead code

- `src/fabulexa_forge/corrupters/impact/oracles_rows.py:62` — the `TIMING_COLUMNS` docstring says "the interval rule read[s]" these; `interval_rule.py` no longer imports it and only `c10_clause` uses it. Observation.

### Gate 2: Consistency / DRY

- `src/fabulexa_forge/corrupters/impact/oracles_identity.py:69` — `_PRESENTATION_ID` repeats `_PS_PRESENTATION_ID` in `reader/conformance.py`; `_IDENTITY_READ` (conformance) and `IDENTITY_COLUMNS` (oracles_rows) name the same pair. Observation.
- `src/fabulexa_forge/corrupters/impact/groups.py:28` — `dense_order_sql` (C20, C23 oracles) and `_order_break_reasons` in `reader/conformance.py` are two statements of the same order rule, and only the reader's casts the ordinal with `TRY_CAST`. The C22 and C26 oracles instead run `validate`'s own SQL. The C20 split predates the sprint. Observation.
- `src/fabulexa_forge/reader/conformance.py` `_columns_declared` — it appends on every call, so one undeclared column on a shared records table is reported once per referring table (`_check_c10_rows` for the owner, `_holder_tables` in C26, `_run_bound_sql` in C18). Verdict unaffected; messages repeat. Observation.

### Gate 5: Coverage

- `src/fabulexa_forge/reader/conformance.py:4772-4785` (`_bound_literal`) — a non-finite bound, a fractional bound on DOUBLE, the `OverflowError` path and the upper-bound `nextafter` are not hit by the two reader files. Not checked whether another test file hits them. Observation.
- Corrupter coverage from the single file is not a per-module verdict (69% total; most of it operations it does not drive). New oracle code is mostly 86-100% there; the C25 oracle's body (`oracles_identity.py:350-375`) and parts of the C18 bindings/roles paths in `oracles_references.py` are not hit by this file and were not measured against their own tests. Observation.

### Gate 7: Spec <-> codebase

- `.claude/skills/export-config/SKILL.md:3` still says "against a base-format-19 emit", which this sprint makes false (forge refuses format 19). Phase 7's page list did not name it. Observation.
- `src/fabulexa_forge/reader/conformance.py` `_check_c26` (and `_check_c22`) — with no `history` entry in the sidecar the check passes with neither message nor skip. C3 fails that bundle, so `validate` still fails; `run_check` of C22/C26 alone reads as a clean pass. Observation.
- Known and already recorded: C17/C19/C20 skip on an undeclared identity column (pre-existing, fast follow). Not counted.

Gate 7a (sprint notes on commits) was not loaded.

## Recommendation

**APPROVED-WITH-NOTES** — no blockers; observations recorded above.
