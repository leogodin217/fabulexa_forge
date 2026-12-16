# Sprint-end review: typoed-references

Two reviewers over `git diff origin/main` at 19fa6611 (all five phases, main afc564c9 merged): one read `src`, the other tests, tools, published files and did the delivery check.
**Verdict: APPROVED-WITH-NOTES from both. Blockers: none.** Delivery: every claim and Tests bullet has a deciding test (evidence.md); Claim 38's real runs are in evidence.md.

## Observations

| # | Where | Observation | Size | Decision |
|---|---|---|---|---|
| 1 | `corrupters/operations/mistype_reference.py` | It imported the shared edge-write code from its sibling `dangle_reference.py` | small | fixed: moved beside the operations' shared code |
| 2 | `corrupters/operations/_units.py` | Four docstrings named two of their three users | small | fixed |
| 3 | `derivations/properties.py`, `corrupters/operations/_history_references.py` | The any-kind history text is split once in SQL and once in Python; they agree, but only a docstring tied them | small | fixed: one test runs both over the same texts |
| 4 | `docs/recipes/README.md` | "one doctor in the wrong case" reads as one defect, where two patients name that doctor | small | fixed |
| 5 | `evidence.md` | Stale line numbers | small | fixed |
| 6 | `corrupters/operations/mistype_reference.py`, `_eligible_cells` | It reads every cell of its columns as a Python scalar, as `dangle_reference` does: time, not memory | small | will not fix: the whole `corrupt` over 438,499 rows takes 8.8 s |
| 7 | `exporters/dimensional/grains.py` | A history fact's `value` passes through a replacement that changes nothing for a type without a zoned instant | small | will not fix: no effect on a value, and a second branch to keep |
| 8 | `_history_references.py` | `state.tables[f"records__{kind}"]` has no guard | small | will not fix: C3 refuses a source that names such a kind before any operation runs |
| 9 | the recipe's header | Its "In an export" values are not asserted by a test; run by hand, all held | small | will not fix: no recipe header's export values are; the phase 4 demo asserts them |
| 10 | `corrupters/operations/mispoint_reference.py` | It built inline the same pool of reference cells as the function moved in row 1 | small | fixed |
