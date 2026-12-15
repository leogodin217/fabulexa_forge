# Sprint s1-teaching: review

| Review | Verdict | Outcome |
|---|---|---|
| Phase 1 | APPROVED | |
| Phase 2, first | REVISIONS NEEDED | 1 false comment: an overlapping log config is refused at export, not at load; fixed, and the same claim in `dim-type1-state-split` with it |
| Phase 2, after fix cycle 1 | APPROVED | |
| Phase 3 | APPROVED | |
| Phase 4 | APPROVED | agrees with the one "will not fix" |
| Sprint, whole diff | REVISIONS NEEDED (1 blocker) | the index's opening still said every family runs on the bed world; fixed, with the Corrupters paragraph |
| Sprint, after fix cycle 1 | APPROVED | two small observations, below |

Every approval lists the files read and cites each claim's deciding test (evidence.md).

## Sprint review

| Gate | Severity | Notes |
|---|---|---|
| 1. Dead code | clean | no `.py` under `src` changed; no TODO or Future comment in the diff |
| 2. Consistency / DRY | clean | `WORLD_BUILDERS` is the one routing point; the readme test's render helper replaces a copy |
| 3. Test names | clean | names match bodies; the determinism gate runs twice |
| 4. Test value | observation | exact counts and rows; the index test's message gives a folder's row count (0 or 2) without words |
| 5. Coverage | clean | no source line changed, so not measured |
| 6. Type-ignore density | clean | one, in `slice_emit.py` |
| 7. Spec and codebase | clean | the blocker above was found here; contracts match |
| 8. Workspace | clean | |
| 9. Pre-commit | clean | |
| 10. Demos | clean | four demos, twice, byte-equal output |

Observations left as they are:
- The index rows of the five new recipes do not name their world. § Running a recipe, each config's header and each
  `expect.yaml` do; a name in the row would be a third place to keep.
- The index test's message (gate 4): a count of 0 is a missing row, 2 a repeated one.

## Comments read (Phase 3)

Every non-corrupt recipe comment that mentions `where`, fan-out or element fields, read by the implementer and again by
the reviewer.

| Verdict | Recipes |
|---|---|
| False, corrected | `streaming/membership-owner-where`, `fact-fk-via-membership`, `streaming/stream-where` and `exclude-kinds-tables` ("load time") |
| True | `dim-type1-where-split`, `fact-from-membership`, `fact-identity-via-thin-dim`, `derived-elapsed`, `derived-elapsed-interval`, `source/source-ignore`, `source/source-junction-from-membership`, `source/source-log-only`, `streaming/custom-stream-name`, `streaming/membership-events`, `streaming/membership-identity-only`, and the five new recipes |

Will not fix: `tests/_support/slice_emit.py` leaves `slice_only` columns (`prop__entered__<lifecycle>`) at their
tape's-end value, as its docstring says, so C18 fails on an early slice of the pathway world. No export reads a
`slice_only` column (base, source and the truncated tape drop it; dimensional and streaming refuse it), so the drip
tests that use the helper cannot be wrong for it.
