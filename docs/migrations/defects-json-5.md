# `defects.json` version 5: what a reader of the answer key meets

What a grader, an answer key or any other reader of `defects.json` meets when it pins a
forge built on base format 20. This note is the reader's working view and needs nothing
else; what version 4 itself added is in
[`typed-values-and-defects-json-4.md`](typed-values-and-defects-json-4.md). Each
consumer's re-pin is its own step; nothing here is a forge task.

## One vocabulary

`defect_manifest_version` is 5, and a strict version-4 reader refuses it. The second
vocabulary is gone: no `contract_rules` member and no `contract-only` sentinel. `impact`
is a set of check codes, C3 to C26, or exactly `none`. Format 20's checks C21 to C26, and
the new clauses of C3, C10, C12 and C18, read the rules version 4 named beside the
codes, so each such break now carries the number of the check that finds it, with one
exception: a roles `elem__run`, or an `engine__decision` / `engine__waiter` `prop__run`,
retyped to `VARCHAR` with values that still cast was `contract-only` and is now `none`
(C12 holds the type of `engine_written` columns only, and C18 reads a run through a
cast). A student who
finds a duplicate with `validate` and a grader with the answer key use one word for it:
C23.

| Version 4 | Version 5 |
|---|---|
| `impact: ["contract-only"]`, `contract_rules: ["history-time-increases"]` | `impact: ["C22"]` |
| `history-value-changes` / `history-within-slice` | C22 / C21 |
| `one-row-per-record`, `record-index-dense` | C23 |
| `declared-value-holds` | C24 |
| `engine-column-holds-type` | C12 for a retyped column, C24 for an emptied cell; `none` for a run column retyped to `VARCHAR` whose values still cast (above) |
| `membership-owner-exists` / `interval-within-holder` | C10 / C26 |
| `none` | `none`: the only entry `validate` cannot see |

`impact` is still sorted by check number; `none` never joins a code and sorts after every
code. `defect_id`, `class`, `rule`, the locators and `orphan_key` keep their meaning.

## What else moves

- **Counts by impact change** for the same config and seed, though the same rows are
  written: a defect that was `contract-only` is now counted under its check, and some
  defects gain a code — a duplicate on a keyed kind C25, a wait past its state C26.
- **`corrupt` refuses a source it accepted before.** The rule was always that a source
  must pass `validate`; it is now enforced in full, by every check the contract defines.
  A bundle with one duplicate, one deleted record or one tied event fails a check and is
  refused. Chain defects as operations in one config.
- **A config that selects a made row by its origin** needs the new id:
  `where: {origin: made_by:<type>.<step>}` is refused, listing the new ids, which read
  `made_by:<lifecycle>.<state>.<step>`.
- **A planted NULL and a real one.** `null_cells` touches the records cell only, so on a
  tracked column of a type C6 round-trips (BIGINT, DOUBLE, BOOLEAN, VARCHAR) the bundle
  fails C6 and `defects.json` lists the cell. A real emptying,
  in a column marked `may_be_emptied`, is NULL in the cell and in its history and passes.
  In an export without its bundle, only the answer key tells them apart.
