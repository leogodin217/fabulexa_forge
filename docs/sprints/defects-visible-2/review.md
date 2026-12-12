# Sprint Review: defects-visible-2

**Date:** 2026-12-12
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

Diff base: acfd7bf (plan commit); sprint commits 9905904 (P1), 8b61c2f (P2), 8019919 (P3).
323 files changed; the 290 `tests/corrupters/golden/` files were accepted through the
structural checkers quoted in `evidence.md`, not read one by one.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 1 | No scaffolding, TODOs or inert renames; several sprint helpers have a single call site |
| 2. Consistency / DRY | observations | 3 | `presentation_type` (`_shapes.py`) and `_presentation_types` (`sidecar.py`) repeat one lookup; a third inline VARCHAR check; new type splices skip the `_sql` type gate |
| 3. Test names | clean | 0 | Names, docstrings and bodies agree in every changed test file (read in full for `test_orphan_keys.py`, `test_chained_orphans.py`, the P3 manifest tests, the reader tests) |
| 4. Test value | observations | 2 | Strong exact-value assertions, no type-ignores; one P1 test now overlaps an end-to-end P2 test; `_spanning` duplicated across two test modules |
| 5. Coverage | observations | 1 | Gate exit 0, 2838 passed; the unsigned / non-integer presentation-type branch (spec decision 5) is never executed |
| 6. Type-ignore density | clean | 0 | 0 `type: ignore` markers added |
| 7. Spec <-> codebase | observations | 3 | Contracts match; three recorded deviations judged; `exclude_none` observation judged |
| 8. Workspace | clean | 0 | `git status --porcelain` empty at start (review.md is the only file this review writes) |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0 (ruff, ruff format, mypy strict, understand --check all Passed) |
| 10. Demos | clean | 0 | All three demos exit 0; two runs per demo identical modulo temp paths |

## Findings

### Gate 1: Dead code

- **O1.1 (observation)** Sprint-added helpers called from exactly one site: `_render_orphan_key` (only `_render_mark`) and `_render_mark` (`base_writer.py`), `_orphan_key_models` and `_attach_orphan_keys` (`engine.py`, one call each), `_orphaned_pair` (`delete_rows.py`), `_held_presentation_mints` (`dangle_reference.py`), `_surviving_ids` (`state.py`, only `run_orphan_keys`), `_parse_orphan_keys` and `_check_orphan_conflicts` (`sidecar.py`). CLAUDE.md lists "premature helpers called once" and the skill says inline. Each carries a docstring and names a real step, so inlining would mostly trade readability; the user decides. (`_presentation_types`, `_is_varchar_type`, `presentation_type` have two call sites each and are fine.)
- Scans: no `# TODO:` / `# Future:` added; the `pass$` hits in src are all pre-existing; the inert-rename grep matched only loop counters; every sprint-added public symbol (`is_integer_type`, `is_signed_integer_type`, `OrphanKey`, `presentation_type`, `minted_orphans`, `orphan_keys`) has a production caller (found via `find_references`).

### Gate 2: Consistency / DRY

- **O2.1 (observation)** `corrupters/_shapes.py:55 presentation_type(spec)` and `reader/sidecar.py:1420 _presentation_types(tables)` both run `next(col.type for col in ... if col.name == "presentation_id")`; the reader copy predates its use here and the corrupter copy cannot import a private reader helper. Same lookup in two packages, which will drift if the column's name or lookup changes.
- **O2.2 (observation)** `dangle_reference.py:98 _is_varchar_type` is a third spelling of `upper == "VARCHAR" or upper.startswith("VARCHAR(")`, already inline at `_sql.py:158` and `_sql.py:249`. The sprint already put `is_integer_type` into `_sql.py`; the VARCHAR test lives beside it.
- **O2.3 (observation, low)** `delete_rows.py:_least_keys` (`CAST("presentation_id" AS {presentation})`) and `dangle_reference.py:_presentation_mint` (`TRY_CAST(? AS {presentation_type})`) splice a sidecar type string into SQL without `_sql.is_recognized_sql_type`, which its docstring calls the gate "a type name must never be spliced into SQL" without passing. Both run only after the source emit passes C1-C20 (types equal the catalog's, so not attacker-shaped in practice), and the gate would reject the `UUID`/`DATE` types decision 4 wants supported, so this is a seam to know about, not a defect.
- Config boundary: no author-config value is defaulted. `DefectDraft.orphaned = None`, `DefectRecord.orphan_key = None`, `OrphanKeyModel.presentation_id = None` are internal/manifest-output fields (spec decision 9); `CorruptionMark.orphan_keys` has no default; an absent `orphan_keys` member reads as None per the contract's forward-compat rule, and every malformed shape raises.

### Gate 4: Test value

- **O4.1 (observation)** `tests/corrupters/test_chained_orphans.py::test_phantom_indexes_lie_above_an_earlier_orphans` hand-writes `orphan_keys` onto a real `delete_rows` output that, since Phase 2, already records `p03` at 2 itself. It now overlaps `test_orphan_keys.py::test_chained_run_end_to_end` (same source, same assertions) and its hand edit overwrites a value the run wrote. Kept for the P1-era mutant (floor a no-op); harmless but redundant.
- **O4.2 (observation, low)** `_spanning` is defined identically in `test_chained_orphans.py:33` and `test_orphan_keys.py:65` (and `_corrupt` in two signatures).
- Weak-assertion grep hits were three `is not None` narrowings that precede exact-value asserts, and a `("presentation_id" in dumped) is (...)` check that is exact. No group of 3+ bodies differing only by literals (the parametrized ones use `parametrize`). Mutant evidence: 18 mutants run, 18 killed per `evidence.md`.

### Gate 5: Coverage

Command: `~/.claude/handoffs/control2/gate uv run pytest tests/corrupters tests/reader tests/test_sql.py --cov=... -q` (shuffled). **Exit code 0.** Summary line: `2838 passed in 1085.31s (0:18:05)`. TOTAL 99% (5942 stmts, 83 missed).

Changed src files: `_shapes.py` 100%; `base_writer.py` 95% (217-220, 403-404, both pre-existing error arms); `engine.py` 100%; `impact/drafts.py` 100%; `manifest.py` 99% (96); `manifest_build.py` 97% (291-292); `dangle_reference.py` 98% (125, 160); `delete_rows.py` 100%; `insert_rows.py` 100%; `state.py` 99% (218, the pre-existing `mint_record_index` raise); `reader/__init__.py` 100%; `reader/sidecar.py` 97% (650, 711, 725, 770, 774, 861, 880, 884, 888, 1751-1757, 2019, none inside the sprint's orphan-key parse). `_sql.py`: coverage printed "module was never imported" for the path form given, so no per-file figure; the sprint's two predicates are exercised by `tests/test_sql.py::test_integer_type_predicates` (all 13 types).

- **O5.1 (observation)** `dangle_reference.py:125` (`return None`: a `presentation_id` type that is neither VARCHAR nor signed integer mints no key) and `:160` (`return set()`) are sprint-added and never run. This is spec decision 5's own distinct behaviour (unsigned or `UUID` types record no presentation key, and `reference-unrenderable` sprint 3 depends on it); no test pins it, and the integer-width overflow arm (`TRY_CAST` returns NULL, e.g. `TINYINT`) shows covered by line but no assertion names it. A test on a variant with an `UBIGINT`/`UUID` `presentation_id` would decide it.

### Gate 7: Spec <-> codebase

7a-7b: every Phase 1-3 contract signature, field and Raises clause matches the spec (checked `OrphanKey`, `CorruptionMark`, `_parse_forge_corruption`, `Sidecar.orphan_keys`, `floor_record_index_marks`, `run_orphan_keys`, `_mint_orphan_key`, `DefectDraft.orphaned`, `OrphanKeyModel`, `DefectRecord.orphan_key`, version 3). The implementation is better than spec on two docstring points (`_render_mark` None vs `()` stated at the writer).

- **O7.1 (observation)** Recorded deviation, mint avoids ids this run deleted (`dangle_reference.py:_mint_orphan_key`, test M14). Judged **right**: a conformant source can name a record `__dangling__0`; without the clause its deleted key overwrites the mint's in `run_orphan_keys` and `ref_index__` cells disagree with the recorded index, breaking the sprint's central guarantee. Extends the doc's rule, so the doc and spec should say so (the for-fold note). Open seam, not probed to a conclusion: the same collision across runs (earlier run's recorded orphan named `__dangling__0`, chained dangle) is not in the mint's domain, since decision 8 reads earlier orphans only from the sidecar for `insert_rows`; the reader's conflict refusal would turn it into a refusal rather than a silent mismatch. A first attempt to reproduce it failed earlier at source conformance (a dangle or referenced deletion makes the output nonconformant, so only an unreferenced deleted record can chain), so reach is narrow.
- **O7.2 (observation)** Recorded deviation, the BIGINT absence half placed by an in-run `mutate_cells`. Judged **acceptable**: the vendored schema bounds `key_space.start` at 0, so a conformant source cannot hold `-1`; the in-run route is the way it can arise, and tests kill M5/M6 through it. This is a spec-time miss (7c): the spec's fixture parameters (`customer_start -1`) were unsatisfiable against the contract and the same sentence (`demo ... n moving to 1`) was unsatisfiable on the courier side because the counter is contiguous (demo shows `__dangling__2`, `-3`, n=2). Both are honestly recorded in `evidence.md`; the spec process should check fixture parameters against the schema.
- **O7.3 (observation)** The Phase 3 reviewer's `exclude_none` note, judged independently: **valid but not a blocker.** `manifest_build.py:282` applies `exclude_none=True` to the whole manifest, not to the two optional members. Today the schema has exactly two nullable members (`orphan_key`, `OrphanKeyModel.presentation_id`; the schema holds two `"type": "null"` entries), so output is exactly as spec'd and `test_written_manifest_omits_absent_orphan_keys` asserts no `null` anywhere. A later optional field whose None is meaningful (rather than absent) would be dropped silently, and nothing fails because the schema drift guard only follows the model. Sibling `datasets/manifest.py:81` uses the same call, so it matches repo habit. The `write_defect_manifest` docstring states the rule, which is the mitigation today.

## Recommendation

**APPROVED-WITH-NOTES** — no blockers; 10 observations (O1.1, O2.1, O2.2, O2.3, O4.1, O4.2, O5.1, O7.1, O7.2, O7.3). Mergeable; fix-vs-accept is the user's call per item.
