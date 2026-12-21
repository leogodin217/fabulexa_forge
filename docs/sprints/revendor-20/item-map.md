# Every item, and where it goes

P1 to P8 are phases of this sprint; E1 to E4 those of [`format-20-examples`](../format-20-examples/spec.md).

## The eight items of the contract-checks spec

| # | Item | Where |
|---|---|---|
| 1 | Copy both files; version 20 | P1 |
| 2 | `roles` on the reader's model | P1 |
| 3 | C21 to C26; new clauses of C3, C10, C12, C18; C1's engine-kind list | C1 in P1; C3, C10, C12, C18 in P2; C21 to C23 in P3; C24, C25 in P4; C26 in P5 |
| 4 | Role names in the `where` value check; `init` proposes role-bound edges | E1 |
| 5 | The nine private rule names become check numbers | P2 to P5; the names go in P6 |
| 6 | New breaks without a name today | C25, C24 on history: P4; C21: P3. `schema_drift` cannot reach a `presentation_id`, and no operation writes a membership or creation instant past the slice |
| 7 | Test emits | engine kinds: built in PR #130. `subject`, never-NULL columns, `firings`: P1, P2, P4 |
| 8 | Goldens, docs, skill, migration note | goldens each phase; docs P7; note P7 |

## The later sections of the list

| Item | Where |
|---|---|
| C10 strict; C12 and C18 hold every role | P2 |
| The DuckDB NULL fault | P2, decision 4. `null_cells` cannot make such a file (measured); a bundle edited by hand can |
| No `key` on `types` and `lifecycles` | P1. More than the list says: the published entry is closed, so the member is refused, not optional |
| `origin` ids are names | No code. A `where: {origin: made_by:<type>.<step>}` is refused after this with the new ids listed: loom note, author note (P7) |
| `copies` roots, `now` | No code: `OriginEntry.copies` is text. Its docstring says `made_by` only, corrected in P1 |
| Sum-filled columns, mapped copies | Nothing to do: description text only |
| `enum_domains` for `engine__service.name`; more option lists | No code. More `where` values are checked, more columns can take `out_of_domain`, the dictionary prints more lists: E3, allowed moves |
| `context` keys may be `null` | No code expected: forge carries `context` as JSON text. A null key under `json_keys.keep` was never run; E2 tests it |
| No ±inf; 64-bit integers | Nothing to do: values narrow |
| Shipping's new columns | No committed config. Nothing to do |
| Fewer booking settle firings; earlier bookings | Nothing to do: `firings` is not published |
| `required` on links and three engine columns; C12's clause | builder P1, clause P2 |
| Corrupter answers of `required` | the codes in P2 and P4 |
| An exporter may declare NOT NULL | Not done: a choice nobody asked for |
| C26's two clauses for waits | P5, at once with C26 |
| `exited` also means "left by its own transition" | P7 (`bundle.md`), E2 (export-config skill). No forge page says "the record ended" |
| Unit queues: three ways a wait ends without a hold | E2: export-config skill and the ride-sharing and nhs wait pages |
| `history.value` NULL in a later row; C22, C24, C12 | P1 (reader), P2, P3, P4 |
| The as-of recipe | Vendored with the contract in P1. Forge's pages copy no such SQL (searched: `ASOF`, `arg_max`, `max_by`); the traps go into E2 |
| `reader/documentation.py`'s sentence | P1 |
| Seven sentences in forge's docs | P7 |
| Planted or real NULL | P7 (`corrupters.md`, `defect-visibility.md`) |
| `via: reference` after an emptying | E2 |
| Projection's `locale_source`, run manifest versions, fork-spec line | Nothing to do: forge reads none of them |
| nhs milestone rows; engine kind names | Built in PR #130 |

## What the contract diff has and the list lacks

| Finding | Where |
|---|---|
| `corrupt`'s writer must forward `may_be_emptied`, or `corrupt` over Cascade refuses its own output | P1 |
| `corrupt` refuses more sources, since broken rules now fail checks | decision 5, for control |
| A creation row holding NULL that `shift_sim_time` moves behind another row breaks C22 | P3 |
| `prop__entered__<L>` is payload to `mutate_cells`, so C21 is reachable on records | P3 |
| `schema_drift` retyping a bounded column to text breaks C24 | P4 |
| Pushdown off costs 36 % of `validate` on Cascade, not 0.2 s | decision 4 |
| `prop__capacity__queue` belongs to every unit-capacity type, not to gated ones | Forge already does so |
| The engine-kind list is in the schema too; the builder reads the sentence | P1: a test that both lists agree |
| `$id` of the schema; the vendoring README | Nothing to do |
