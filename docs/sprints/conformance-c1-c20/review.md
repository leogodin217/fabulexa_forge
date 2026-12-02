# Sprint Review: conformance-c1-c20

**Date:** 2026-12-01
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 1 | No Future/TODO markers; every new public symbol has a production caller; three tiny single-use helpers in conformance.py |
| 2. Consistency / DRY | observations | 1 | Single-use helper cluster; no duplicate of a pre-existing helper found |
| 3. Test names | clean | 0 | Names match bodies; variant tests are parametrized over the variant registry |
| 4. Test value | clean | 0 | No weak-assertion shapes in the diff; negative tests parametrize over data-held variants |
| 5. Coverage | observations | 1 | conformance.py 95%, base_writer.py 98%, records_columns.py 94%, truncated_tape.py 69% (pre-existing gaps); 1531 passed, 303 xfailed |
| 6. Type-ignore density | clean | 0 | Zero `type: ignore` added in tests or src |
| 7. Spec <-> codebase | observations | 1 | validate/run_check/_build_table_entry/_VERBATIM_IDENTITY_COLUMNS match spec; one known, scheduled item recorded |
| 8. Workspace | clean | 0 | `git status --porcelain` empty (before and after demos) |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exits clean (ruff, ruff format, mypy strict, understand --check) |
| 10. Demos | clean | 0 | Phases 1-3 each run twice; output byte-identical; each ends SUCCESS |

## Findings

### Gate 1: Dead code

- **obs 1**: `_property_name` (src/fabulexa_forge/reader/conformance.py:1811), `_occupies` (:1827) and `_is_identity_attribute_free_column` (:2237) are each called from exactly one site. They carry docstrings and name a concept, but CLAUDE.md's Premature-helpers row says inline. Severity: observation.

### Gate 2: Consistency / DRY

- **obs 2**: conformance.py is now ~3800 lines holding 19 checks plus about 50 single-caller `_check_cNN_*` pieces. This is the existing private-check pattern (spec Decision 9), so not a blocker, but the module is the largest in the package and a split by check family is a future option. Severity: observation.

### Gate 5: Coverage

- **obs 3**: Uncovered lines in conformance.py (371-372, 399, 439, 513, 577, 801-805, 1007-1016, 1055-1087, 1122-1127, 1209, 1214, 1252, 1405, 1473-1477, 1573-1577, 1608-1612, 1681-1695, 1782, 1801, 2129, 2306-2310, 2348-2352, 2415, 2422, 2876-2902, 3060, 3240, 3346-3350, 3422-3426) are chiefly the "catalog lacks table/column -> skip" branches, including the new C13/C17/C18 ones (2306-2310, 2348-2352, 2894-2902, 3346-3350, 3422-3426). Every new file is above 85%, but the spec's skip contract is not pinned for these. truncated_tape.py's 69% gaps are pre-existing, outside the sprint's changed lines. Severity: observation.

### Gate 7: Spec <-> codebase

- **obs 4 (known, already decided)**: `corrupters/validate.py::_is_enum_discriminator` still treats `prop__<kind>_type` as a discriminator; scheduled to the corrupters port by control. Not a sprint blocker.
- Port-ledger entries remaining in tests/port_ledger.yaml are strict xfails by design; Decision 7's two `TestBuildTruncatedSidecar` slice-only tests remain ledgered as the spec states.
- Config boundary: no author-config defaults introduced. `_PS_*` constants are the sanctioned pinned-spec restatement used only to check; `_hidden_columns` reads the raw sidecar from emit for the C15 clause, as Decision 1 of phase 1 records.

## Blockers

None.

## Recommendation

**APPROVED-WITH-NOTES** — no blockers; 4 observations (one is the known, scheduled `_is_enum_discriminator` item).
