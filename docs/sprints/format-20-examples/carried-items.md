# Items carried from part 1

The rows of the `revendor-20` sprint's item map that name a phase of this sprint, moved here when that sprint's folder was removed. Each maps an item of the
format-20 contract changes (the contract-checks spec and the contract diff `base-format-19-freeze..base-format-20-freeze`) to the phase that does it.

| Item | Phase | What |
|---|---|---|
| Role names in the `where` value check; `init` proposes role-bound edges | E1 | Contract-checks spec, item 4 |
| `enum_domains` for `engine__service.name`; more option lists | E3 | No code. More `where` values are checked, more columns can take `out_of_domain`, the dictionary prints more lists: the published pages that quote them, and the allowed moves |
| `context` keys may be `null` | E2 | No code expected: forge carries `context` as JSON text. A null key under `json_keys.keep` was never run; E2 tests it |
| `exited` also means "left by its own transition" | E2 | The export-config skill (`bundle.md` says it since part 1). No forge page says "the record ended" |
| Unit queues: three ways a wait ends without a hold | E2 | The export-config skill and the ride-sharing and nhs wait pages |
| The as-of recipe | E2 | Vendored with the contract in part 1. Forge's pages copy no such SQL (searched: `ASOF`, `arg_max`, `max_by`); the traps of [`emptied-values.md`](emptied-values.md) go in |
| `via: reference` after an emptying | E2 | [`emptied-values.md`](emptied-values.md), the fact-key row |
