# Sprint history-value-fk: review

| Review | Verdict | Outcome |
|---|---|---|
| Phase 1, first | APPROVED, not counted | three files of the diff unread; re-run |
| Phase 1, re-run | REVISIONS NEEDED | 1 medium: the incremental path missed `FkValueNotReference`; fixed |
| Phase 1, after fix cycle 1 | APPROVED | |
| Phase 2 | APPROVED | 3 small observations |
| Phase 3 | APPROVED | |
| Sprint, whole diff at 7aa5a3e | APPROVED, no blockers | two small test gaps, closed in 2e9d337; one older medium finding |
| Sprint-end tests and docs (2e9d337, 1542cba) | APPROVED | numbers re-queried independently |

Not reviewed by an agent: the two README sentences of 2d2d636 (prose; checked by the recipe suite and `readme_sql.py`).

## Sprint review at 7aa5a3e

- Success criteria: all delivered; the byte compare, the README's SQL on the real export and the peaks were left to
  the sprint-end runs (evidence.md), which passed.
- Every reader of `fk.via` handles `value`: config/models.py (membership-field refusal), exporters/dimensional/fk.py
  (dispatch, slice-only), windowing.py; validation.py's absence check returns early for it; the companion files,
  tools/qa and `init` never read `via`.
- Probes, one-shot and drained: two value edges on one table, `path` forms, a value edge in `key`, a deleted zone under
  three surfaces, any-kind references. All correct.
- Coverage: no changed line uncovered.

Findings and their disposition: evidence.md § Findings.
