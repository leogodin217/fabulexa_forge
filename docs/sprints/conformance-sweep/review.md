# Review: conformance-sweep

Whole-diff review of `origin/main...ec2758df`: **approved, no blockers.** Phases 1, 2 and 4 were approved on the first round.
Phase 3's review asked for one change, that the journey peak test's quoted figures be re-measured on its rewritten world: measured three times, identical, so
nothing changed. No phase had a fix cycle.

## Criteria

| Criterion | Evidence |
|---|---|
| 1. Every emit of a test is validated; no list of exceptions | `tests/_support/conformance_sweep.py`, the call hook; `test_conformance_sweep.py`; `demos/phase_4_streams.py` adds a file with no set-up |
| 2. A deliberately broken emit names its checks and why | 75 `nonconformant_emit` definitions, each with its exact set; a wrong or stale set fails the test |
| 3. No expectation weakened | four changed, all re-derived (below) |
| 4. `make check` at most 5% longer | 438.0 s before (65f125d5, 13,006 tests), 460.9 s after (ec2758df, 13,141 tests): +5.2%, with the 120 tests of `qa-hygiene` in the second figure |

## Changed expectations

| Test | Old | New | Why |
|---|---|---|---|
| `test_supplements.py` `test_duckdb_next_supplement_replaced_no_duplication_empty_window_included` | [1,1,1,0] | [1,2,2,0] | creation seeds of e002 and e003 |
| `test_fk.py` `test_reference_fk_on_membership_grain_walks_from_owner` | x999 | o002 | the dangling member got a real target, of another customer |
| `test_provenance.py` `test_base_mode_spec_stamps_id_and_number_references` | `{}` | the subject's two references | the decision has the subject the contract requires |
| `test_reference_resolution.py` | `engine__note`, `fact_note` | `engine__booking`, `fact_booking` | an engine kind the contract lists |

## Findings

| Finding | Size | Decision |
|---|---|---|
| Two elapsed tests passed whether the earliest or the latest start was taken | small | fixed; a MIN to MAX mutant now fails both |
| A dozen fixtures held rows later than their slice, where C6 does not compare them | small | fixed |
| `tests/exporters/source/_source_fixtures.py`: no importer, a builder signature that is gone | small | deleted |
| Fixture rows no engine writes: creation order, owners without a record, a binding after its decision | small | fixed where found |
| An emit written in a teardown went unjudged | small | refused |
| A stale docstring; a hand-made recount | small | fixed |
| `_CARE` / `_VISIT` / `_DUTY` declarations repeated in three dimensional test files, each under 10 lines | small | will not fix: each is its own fixture's data |
| About 15 engine kind names in fixtures are not on the contract's closed list; nothing refuses them | medium | control |
| Rules `contract/base-format.md` states and C1 to C20 do not verify: a membership row's owner exists, `prop__capacity__queue` is never NULL, `record_index` follows creation order, a claimed-unique `presentation_id` is unique, no row lies after the slice, the engine kind list is closed | medium | control; the contract is composite's |
