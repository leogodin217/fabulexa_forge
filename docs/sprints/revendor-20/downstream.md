# What downstream meets

Source text for phase 7 and for part 2. Each section names who gets it; the Tales section is a note kept for later.

## Loom: `docs/migrations/loom-base-format-20.md` (phase 7)

Loom's first half is on its branch `loom-port`, pinned at `5bb1fa2d`. The guide stands beside `loom-base-format-19.md` and says only what the second half meets.

- **Pin and packs.** Forge refuses a format-19 pack. No pack exists for format 20 until the dataset release, so loom main moves with that release, as planned.
- **No call on the playback surface changes** beyond the one the 19 note gives (a shaped head resolves its own supplements).
- **An empty value can come later in a series.** `events` and `window` deliver an update whose value is null, and `state` and `snapshot` show the cell empty from then on.
  Loom must not read null as "no change", nor keep the last value on a board. Only columns marked `may_be_emptied` have it; only Cascade does. Debezium value fields are optional already.
- **A tracked reference can become empty.** A strip keyed or joined on it needs a place for "nobody".
- **The answer key is version 5.** `contract_rules` and `contract-only` are gone; `impact` holds C3 to C26 codes or `none`. A loom check that pins version 4 fails. The headless run over a corrupted tape still ends at `slice_at`.
- **The fixture builder.** `build_fixture_emit.py` uses forge's `tests/_support/sidecar_builder.py`: `key` is gone from both declarations, `LifecycleDecl.roles` is new,
  a binding row that names an undeclared role is refused, a holder or waiter field is named `subject`, and C21 to C26 now judge the fixture.
- **Values that read differently.** `origin` of a made row is `made_by:<lifecycle>.<state>.<step>`; streams and named entries show names. Compare it, never parse it.
- **Identity.** People and products in retail and ride-sharing-marketplace have new names, so a board text or test naming one is stale. Ids and counts are the same.
  (To be rewritten once the emits are made again: composite is fixing what renamed them.)

## Readers of `defects.json`: `docs/migrations/defects-json-5.md` (phase 7)

| Version 4 | Version 5 |
|---|---|
| `impact: ["contract-only"]`, `contract_rules: ["history-time-increases"]` | `impact: ["C22"]` |
| `history-value-changes` / `history-within-slice` | C22 / C21 |
| `one-row-per-record`, `record-index-dense` | C23 |
| `declared-value-holds` | C24 |
| `engine-column-holds-type` | C12 for a retyped column, C24 for an emptied cell |
| `membership-owner-exists` / `interval-within-holder` | C10 / C26 |
| `none` | `none`: the only entry `validate` cannot see |

With it: counts by impact change for the same config and seed though the same rows are written; `corrupt` refuses a source it accepted before
(it fails a check; the rule was always that a source must pass, and is now enforced in full); a config that selects `origin: made_by:<type>.<step>` needs the new id.

## Tales: a note for whoever ports it

Porting tales is outside plan `finish`; no item of it does this work. The note stands so that the port starts from what this sprint learned.

Tales opens the run's own emit, not the published one, and accepts versions 4 to 7. So it meets 8 to 20 at once, and the contract to read is composite's
`docs/architecture/base-format.md`, § Format versioning. Read there: 7 to 8 (JSON cells), 9 to 10 (holders), 12 to 13, and above all 14 to 15, which renames nearly everything. From 15 on:

- Kinds are the author's types plus `engine__<name>`. A lifecycle's state is a column, `prop__state__<L>`, with `prop__run__<L>` and `prop__entered__<L>`; there is no separate table for it.
- `firings` stays in the run's own emit. A firing without a subject has subject kind `engine__scenario`. A `rate_per` arrival's subject is the parent.
- An any-kind reference's `history.value` is `<kind>:<id>`.
- **New at 20:** a role is declared (`lifecycles[L].roles`: name, kind, collection), so a bible can list who may stand in each role without reading rows. The run's own emit keeps `key` on types and lifecycles.
- **An emptied value.** `as_of`, `just_before`, `property_at` and `state_at` are right as they are: they take the last row, null included. `verify.totality` reports every null row as a
  violation: hold it to columns with `required`, or leave out columns with `may_be_emptied`. `property_at` can return null, which its signature denies. For a scene, null means "nobody" or "no reason", not "unknown".
- **The origin id of a made row names its creating step**, so "why does this record exist" is readable without the firing.
- C21 to C26 hold on these emits. A check of tales' own that repeats one can go.

## What a learner sees of an emptied value (part 2 writes it; item C3 uses it)

Moved to [`../format-20-examples/emptied-values.md`](../format-20-examples/emptied-values.md), where part 2 reads it.
