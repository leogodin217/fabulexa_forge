# Sprint Review: declared-types

**Date:** 2026-12-15
**Reviewers:** two fresh agents over the whole diff against 4e0b582 (one for `src/`, one for tests and claims), at 7a2487e. Demos were not
run twice: the owner dropped that check (spec.md § Owner rulings).

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 1 | every added symbol has a production caller; two re-exports in `reader/__init__.py` served tests only |
| 2. Consistency / DRY | observations | 2 | a repeated loop in `dimensional/validation.py`; one-use helpers that name a rule are kept |
| 3. Test names | clean | 0 | the new modules read whole; names and bodies agree |
| 4. Test value | observations | 4 | no vacuous case; helpers copied between test modules; one expected value computed by the source's own function |
| 5. Coverage | clean | 0 | `reader/carriage.py`, `_arrow_cells.py`, `unreadable_history.py`, `history_notice.py`: 100% of lines and branches |
| 6. Type-ignore density | clean | 0 | none added, three removed |
| 7. Spec and codebase | observations | 2 | contracts and decisions 1-16 match; `cast_predicate_element` gained a `zone` (F8), `date_parse_expr` a column label (F23) |
| 8. Workspace | clean | 0 | no stray file |
| 9. Pre-commit | clean | 0 | `make check` at 7a2487e; pre-commit over the changed tests and demos |
| 10. Demos | not run | | owner ruling; each ran once at its phase |

Blockers: none.

## Observations and what was done

| # | Observation | Outcome |
|---|---|---|
| 1 | `check_predicate_value` types every element in UTC and only the state path uses the result; `where` elements are typed again in the anchor's zone | fixed: the load check returns nothing; the state path types its elements through `type_predicate` |
| 2 | `reader/__init__.py` re-exports names no source module imports from it | fixed |
| 3 | `check_other_where_values` repeats a loop without its missing-key guard | fixed by stating the order it relies on: sharing the loop would turn a loud error into a silent skip |
| 4 | a `zip` without `strict` in `compare/engine.py` | fixed |
| 5 | `test_null_text_is_null_and_not_flagged` is parametrized over values it discards | fixed, same count |
| 6 | the expected `compare` family is computed by the source's own function | fixed: literals |
| 7 | helpers copied between test modules, or imported from another test module | fixed: `tests/_support/typed_places.py`; every test keeps its body and count |
| 8 | `writers/duckdb.py` leaves `_arrow_src` registered when a write fails on three of four paths | kept: the connection is closed on every failure; as on main |
| 9 | a temporal column is converted and compared once more in a CSV and in `compare` | kept: 5% of a million-row CSV (17.9 s, 18.8 s), the price of not changing a value silently |
| 10 | `tests/corrupters/test_scale.py` takes 81 s serial | kept: 89 s before the sprint |
| 11 | `test_as_of_value_casts_to_any_declared_type` pins SQL text | kept: the behaviour is decided by the typed-world tests |
| 12 | an `elapsed` start over `value` of a `DATE` property is a raw conversion error (as on main for the exact spelling) | a fast follow after the merge (F26, control's ruling) |
| 13 | a records-grain `elapsed` whose start is an unreadable history value is NULL with no notice (F13) | **will not fix** (control's ruling): the notice counts the end bound only, decision 14 |
| 14 | an `elapsed` `other_where` over `value` is not checked against the property's closed domain (F25) | sprint B (control's ruling) |

## Recommendation

**APPROVED-WITH-NOTES**: no blocker.

## Fast follow: F26 (`elapsed` bounds)

Refused at load (`ElapsedBoundIsSimTime`, `dimensional.md` § Validation Rules), not read: an interval from midnight invents a time of day and a
zone and moves with a rebase; a day count is another measure, with no `unit` for it. Control's ruling: the rule lists the types it accepts (sim
time and the numeric types), so a `UUID` or a type nobody listed is refused too. Over a property whose records column a corrupt run dropped the
text is read as an integer and a text that is none is `NULL`: the conversion error remained there (found in review, fixed).

Two review passes by one fresh agent, no blocker. Left as they are:

- no case of their own for a membership or a journey grain (one load check serves every grain; the reviewer ran the journey by hand);
- an `other_where` naming a `kind` other than the grain's has its `value` read as text, as its condition already was, so a start over it is
  refused even where that kind's property is a number;
- a journey grain's `end_source: value`, a column that grain does not have, is refused as `VARCHAR` (a DuckDB binder error before).
