# Section 1 reconciled: forge's format-15 asks against what shipped

The base-format-15 port plan (a vault plan, kept outside this repo: "Forge: base format
15, from four kinds to declared record types") opens with **section 1, "Forge's asks
and where they landed"**. It records what forge asked composite for in base format 15,
what composite gave, which forge capabilities lost their input, and the rulings that
changed what authors write. It was written on 2026-11-30, before any port doc was
designed. The merge gate (the plan's section 6) requires it to match what shipped.
This report checks each of its rows against the tree.

## What this means

- **Section 1 holds. 48 of its 49 rows are confirmed, 1 is changed and none is
  missing.** Every ask forge relied on landed and is used. Every capability section 1
  said to drop is gone from `src/`. Every ruling it lists is in the canonical docs.
- **The one changed row is about which doc did the work, not about what forge does.**
  Section 1 gave the any-kind reference pathfinder and the truncated tape's any-kind
  carriage to "the derivations doc". No such doc was written. The pathfinder shipped
  in Doc 2 (dimensional) and the tape carriage in Docs 2 and 3. The capability is
  intact.
- **Section 1 records none of the 37 capabilities that Docs 2-7, section 5 and this
  sprint's real run dropped, redesigned or added.** They are in the second table
  below, which is the input to control's edit of the vault plan. The three with the
  widest reach:
  1. `defects.json` version 2 and `corrupt`'s self-check. Workshop's answer key format
     changes, and `corrupt` now refuses, with exit 1, any output that breaks a check it
     did not declare (Doc 6).
  2. The playback seam's new signature. `open_playback` requires a notice sink, the
     selections are keyword-only, and every answer gains identity columns. Loom must
     change code before it re-pins (Doc 7).
  3. SCD-2 version boundaries. A type-2 dimension now versions only on the tracked
     columns it outputs, and `init` proposes no lifecycle columns on a `dim_<T>`
     stub. Every type-2 dimensional warehouse has fewer, truer versions (Doc 2).
- **Three statements in the vault plan are out of date** (§ Drift inside the vault
  plan). Section 1's "section 7" now means "a finding after the merge". The plan's
  Doc 7 text says Doc 4 deleted playback's `sub_types`, but Doc 1 did. Streaming's
  name composition has no forward constraint, although `reader.md` says it has one.
- **The real run changes no verdict.** Phase 3's matrix ran every mode and corrupter
  over the seven named worlds: 53 rows, all clean, every peak under 4 GiB. It produced
  seven findings, each handled during the run. Their fixes add rows 32 to 37 to the
  second table. None of them touches a section 1 row: section 1 has no row on
  companion artifacts, the README, the manifest or the documentation channel. One
  finding goes to control as a vault finding instead: the scd2 and refs gates pass a
  source or base export without checking anything (§ The real run's findings).

## Terms

- **Doc 1 to Doc 7**: the port's seven design docs, built one at a time. Each one
  went through design, review, sprints and a **fold**, the step that merges a pending
  design into the canonical docs under `docs/architecture/`. Doc 1 covers the reader
  and conformance, Doc 2 dimensional, Doc 3 source and base, Doc 4 shared surfaces and
  windowed export, Doc 5 streaming and the mixer, Doc 6 the corrupters and Doc 7
  playback. Their fold commits are `15dfdd8`, `ce3d641`, `e09eb5e`, `9a796ed`,
  `c6245ab`, `38a9c33` and `0f97bc9`.
- **Section 5**: the plan's stage that rewrote every example, recipe and dataset pack
  (sprints `authoring-surface` to `marketplace-and-the-pack`; triage
  `docs/sprints/section5-triage.md`).
- **The sub-type axis**: format 13's split of a record kind into sub-types by a
  `<kind>_type` column. Format 15 has no such axis; a type is its own table.
- **The port ledger**: a list of tests expected to fail until their mode was ported.
  It emptied in section 5, and this sprint deleted it (Phase 1).
- **Composite**: the separate project that produces the bundles forge reads (a
  `run.duckdb` and its `base.json` sidecar). Forge's only coupling to it is the
  vendored contract in `contract/`. "Composite `5f64ab82`" names the composite commit
  that built the real emits.
- **Loom** and **workshop**: downstream consumers of forge. Loom replays a bundle as a
  live board through forge's playback library (`open_playback`). Workshop reads
  `defects.json` as the answer key for data-quality exercises.
- **C1 to C20**: the contract's conformance checks, run by `fabulexa-forge validate`
  (there is no C14). The ones this report names most often: C3, every declared table
  present; C9, a pinned id has at most one row; C12, the sidecar's registries are
  consistent; C16, a value lies in its declared domain; C17, every reference resolves
  to one target row; C18, lifecycle state is consistent; C19, origin and link columns
  agree with the type's declared origins; C20, `join_index` is dense per owner.
- **Decision N**: a numbered decision in the design doc or sprint spec that the row
  names. Decisions 25 to 28 are Doc 2's rulings on `init`'s lifecycle stubs and SCD-2
  versioning, recorded in `docs/sprints/dimensional-over-declared-types-cut.md`.
  Decision 33 is Doc 3's one-row-per-`record_id` identity join, added to Doc 3's
  design in `b4710d1` and described in `docs/architecture/source.md` § Rationale.
- **Verdicts**: **confirmed** means section 1's row is true of the tree as it stands,
  including any open choice the row left to a later doc, now settled as the row
  allowed. **Changed** means the tree differs from what the row says; the row cites the
  doc, section and commit that changed it. **Missing** means the row promised
  something the tree does not have.

## How each row was checked

Each row was read against the canonical docs (`docs/architecture/*.md`),
`docs/CAPABILITIES.md`, the sprint specs and triage reports under `docs/sprints/`, and
`docs/migrations/loom-base-format-15.md`. A row that says something was deleted was
checked by a text search of `src/` and `docs/architecture/`, which must find nothing.
A commit is cited where the change can be dated to one: a fold, or the sprint phase
that made the change.

The vault plan does not give its rows identifiers, so each row below quotes its key
text as written in section 1: a table row's first cell, or a bullet's bold lead (or,
without one, the bullet's text up to its first colon). The demo
`docs/sprints/merge-gate/demos/phase_4_reconciled.py` checks that each section 1 row
appears here exactly once with one verdict.

## Verdicts

### Landed, used now

| Section 1 row | Verdict | What shipped | Where |
|---|---|---|---|
| A flat role per type; retire the actor role object, `sub_type_columns`, the `<kind>_type` discriminator, C12's actor clause and C14 | confirmed | The reader takes each type's role from `types[].role` through `Sidecar.role_of`. The sub-type oracle and `subtype_values` are gone from `src/`. Conformance runs C1-C13 and C15-C20, and asking for C14 raises `ValueError`. | `docs/architecture/conformance.md` § The checks; `docs/architecture/dimensional.md` § `init` inference contract; `2b99983`, fold `15dfdd8` |
| Lifecycle presence per type; state as a tracked column; terminal state kept; restart counts | confirmed | Every mode carries `prop__state__<L>` and `prop__run__<L>` as tracked payload. `prop__entered__<L>` is `slice_only` by default, and every mode omits or refuses it. C18 checks the columns. | `docs/architecture/slice-only.md`; `docs/architecture/corrupters.md` § Engine kinds and engine-written columns; folds `15dfdd8`, `ce3d641` |
| Origin metadata naming the parent-link column, a per-row origin stamp, a sibling ordinal, `copied_from` | confirmed | Each mode doc made the choice section 1 left open: every mode carries `origin` and `origin_number`, and none reads the `copies` map. Dimensional projects them (`origin_number` is key-eligible), source selects and filters on them, base carries them, playback's tier 1 publishes them and streaming's `where` addresses them. C19 checks them. | `docs/architecture/dimensional.md` § Contract-added columns; `docs/architecture/playback.md` § The atom selection surface; `ce3d641`, `e09eb5e`, `0f97bc9` |
| `references` + `ref_index__` as the one edge mechanism for author references; dense, slice-stable `record_index`; the same type and id across forks is the same individual | confirmed | `ref_index__<name>` and `record_index` are identity columns in the reader's taxonomy. C17 requires a reference's `record_index` to equal its `ref_index__`. Forge is trunk-only, so nothing joins across branches. | `docs/architecture/reader.md` § The records-column taxonomy; `docs/architecture/conformance.md` § The checks; `15dfdd8` |
| Any-kind references on engine kinds (proposal A), with declared targets, an identity-class kind column and publish closure | changed | The reader, C17 and the history codec landed in Doc 1, as section 1 says. The rest did not go to "the derivations doc", because no such doc was written. The reference pathfinder became Doc 2's `(column, kind)` reference graph with `PathHop` hints, behind dimensional's foreign keys and `lookup`. The truncated tape's any-kind carriage landed in Doc 2 sprint 2 (`dimensional-reference-edges`) and Doc 3 sprint 1 (`any-kind-folds-and-trail`), which put the `ref_kind__<p>` split into state-at and row-state-events. | `docs/architecture/dimensional.md` § Foreign keys — the labeled-edge pathfind, `ce3d641`; `docs/architecture/derivations.md` § The row-state-events derivation, `e09eb5e` |
| Reference resolution owned by conformance, classed semantic so corrupters can still break references | confirmed | C17 is semantic. Corrupters declare it: section 1's "new impact code" is the check id `C17` in `defects.json` version 2, which replaced version 1's `beyond-c1-c12` sentinel with check ids. `dangle_reference` and `mispoint_reference` break any-kind references too. | `docs/architecture/corrupters.md` § The impact vocabulary; `38a9c33` |
| `join_index` on membership tables, the same at every slice (proposal B) | confirmed | C20 checks it. Source carries it as a `junction` column, playback's tier 1 publishes it, and a duplicated membership row declares C20. Queue-state export is not built; `docs/architecture/README.md` § Status lists it as planned. Section 1's "section 7" now means a finding after the merge (§ Drift inside the vault plan). | `docs/architecture/source.md` § The `junction` render; `docs/architecture/README.md` § Status; `e09eb5e`, `0f97bc9` |
| Every declared type has a table, possibly empty; membership tables fixed by the scenario; the collection list checkable from the sidecar | confirmed | C3 requires every declared table, with or without rows. Base configs ship empty engine kinds as empty tables. Each named world's `expected-empty.yaml` names the tables that are empty by design, so the zero-row QA gate can pass them. The real run found one more: saas-billing's emit has no `engine__pairing` rows, and its bare base config ships every kind, so the base row failed the zero-row gate until the world's `expected-empty.yaml` gained a `base:` entry. That is a fact about the world, not a capability change. | `docs/architecture/conformance.md` § The checks; `docs/examples/nhs/expected-empty.yaml`; `docs/examples/saas-billing/expected-empty.yaml`; `15dfdd8`, `9fcd41d`, `6c97e59` |
| Engine-written and engine-owned markers, so no consumer matches on names | confirmed | The reader classifies engine-written columns from the sidecar's markers. Engine kinds are ordinary record kinds named `engine__<name>`, and corrupters target them by those names. | `docs/architecture/reader.md` § The records-column taxonomy; `docs/architecture/corrupters.md` § Engine kinds and engine-written columns; `15dfdd8`, `38a9c33` |
| Author names forbid `__`; table names composed, never parsed | confirmed | Locators in `defects.json` name a table verbatim from the source sidecar and are checked against it (`KnownLocatorTable`), never parsed (Doc 6). Still open: streaming's routing, `init` and engine compose `records__<kind>` themselves. `reader.md` says streaming's doc carries this as a forward constraint, but it does not (§ Drift inside the vault plan). | `docs/architecture/reader.md` § Faithful-read SQL builders; `docs/architecture/corrupters.md` § Locators, `RowRef`, and `impact`; `9a796ed`, `38a9c33` |
| Published `engine_kinds[].role` never null | confirmed | `Sidecar.role_of` refuses a role outside the enum, with no inference fallback, and dimensional `init` relies on it. | `docs/architecture/dimensional.md` § Invariants; `15dfdd8` |
| No hidden column in a published emit | confirmed | C15 is structural and reads the sidecar only. | `docs/architecture/conformance.md` § The checks |
| C12 structural; C9 semantic | confirmed | Conformance classes them that way. A corrupter breaks C12 only through a declared `schema_drift` column act. | `docs/architecture/conformance.md` § The checks; `docs/architecture/corrupters.md` § Structural breaks |
| Freeze list: `history.kind` meaning, creation seed, `record_index` | confirmed | C13 checks the genesis row (the creation seed) of every `history_tracked` column, whatever its class. C5 checks the records layout from the sidecar's column lists, through the reader's records-column taxonomy, never from a fixed name list. | `docs/architecture/conformance.md` § C5 — the records layout, § C13 — temporal-class consistency |
| The full sanitised spec before freeze | confirmed | The spec is vendored at `contract/` and re-synced only by the procedure in `contract/README.md`. | `contract/README.md` |

### Landed with a change forge must act on

| Section 1 row | Verdict | What shipped | Where |
|---|---|---|---|
| C9 now admits a pinned id with no row | confirmed | Doc 6 changed the rule as section 1 required: a deletion never declares C9. Workshop's answer key follows through `defects.json` version 2. | `docs/architecture/corrupters.md` § `delete_rows`; `38a9c33` |
| `prop__entered__<L>` is untracked but advances `last_mutation_sim_time`. | confirmed | The mode docs decided, as section 1 left them to. Source renders `updated_at` as the recorded trail (the history-recorded value). Playback presents `last_mutation_sim_time` as the recorded trail. Dimensional reads the physical value, and base omits the column. | `docs/architecture/playback.md` § Shaped state (tier 2): the truncated tape; `docs/architecture/incremental.md`; `docs/architecture/base.md`; `e09eb5e`, `0f97bc9` |

### Not given, by decision

| Section 1 row | Verdict | What shipped | Where |
|---|---|---|---|
| A declared in-effect predicate | confirmed | `active` means existence only. Dimensional's records `filter` splits by `state__<L>`, checked against the lifecycle's declared states. Source and streaming `where` admit only constant-class columns, so neither splits by state. Playback splits only in a shape above the seam. Splits by state in source, streaming and playback are not built; section 1's "section 7" now means a finding. | `docs/architecture/row-predicates.md`; `docs/architecture/source.md` § Row selection; `ce3d641`, `e09eb5e` |

### Not in format 15, still open

| Section 1 row | Verdict | What shipped | Where |
|---|---|---|---|
| `branches[].forked_at` | confirmed | It is absent from the vendored contract and from `src/`. Forge stays on base format 15 through the merge (owner, 2026-12-07), so `forked_at` arrives with the later catch-up plan, not with a re-vendor in this one. | `contract/base-format.schema.json` |

### Settled while designing Doc 1

| Section 1 row | Verdict | What shipped | Where |
|---|---|---|---|
| The type name `engine` is reserved by the schema | confirmed | C1 validates the sidecar against the unmodified vendored schema, which carries the reservation. | `docs/architecture/conformance.md` § C1 validates the unmodified vendored schema; `15dfdd8` |
| `enum_domains` covers `engine__waiter.supply_type` and `engine__queue.serves` | confirmed | `Sidecar.enum_domains()` serves engine-table domains. An out-of-domain value on `records__engine__queue.prop__serves` declares C16. | `docs/architecture/reader.md`; `docs/architecture/corrupters.md` § Engine kinds and engine-written columns |
| The union-safety algebra is gone from the contract. | confirmed | `union_safe`, `combined_claim` and the election gates that used them are gone from `src/` and the docs. | `2b99983`, `15dfdd8` |
| `record_index`-class presentation keys are no longer branch-stable | confirmed | The reader's coherence clause couples a `record_index` key space to `branch` / `false` / `true`. | `docs/architecture/reader.md` § The presentation-keys registry is strict on read; `15dfdd8` |
| `origin`, `origin_number` and `ref_kind__<name>` are identity columns | confirmed | They are in the reader's identity family. The taxonomy gained no new role. | `docs/architecture/reader.md` § The records-column taxonomy; `15dfdd8` |
| C1's unknown-top-level carve-out retires | confirmed | The schema's top level is open, and C1 has no carve-out. | `docs/architecture/conformance.md` § C1 validates the unmodified vendored schema |

### Requests that were not format changes

| Section 1 row | Verdict | What shipped | Where |
|---|---|---|---|
| Draft review before freeze | confirmed | History only; nothing in the tree depends on it. | none |
| Two early emits (a tiny world and NHS) | confirmed | They were superseded as section 1 says: the fixture builder in `tests/_support/` made every test emit, and the payoff slice ran on security-logs. | `tests/_support/`; payoff slice `d63a5be` |
| A reference-resolution check on format-13 main | confirmed | Moot. C17 runs in `fabulexa-forge validate`. | `docs/architecture/conformance.md` § The checks |

### The capabilities whose input is gone

Section 1 gave every row in this table to Doc 1. Doc 1 deleted the sub-type axis in
`reader-over-registries` (phases 3 and 4: `2b99983`, `107b4cd`). A text search of
`src/` and `docs/architecture/` finds none of the names these rows retire.

| Section 1 row | Verdict | What shipped | Where |
|---|---|---|---|
| Sidecar parsing of the removed fields | confirmed | The reader parses `types`, `lifecycles` and `engine_kinds`. `record_roles`, `sub_type_columns` and `machinery_kinds` appear only in the vendored contract, which refuses them. | `docs/architecture/reader.md`; `107b4cd` |
| The sub-type lookup `subtype_values` (38 callers in `src/`) | confirmed | It is deleted, not left dormant. | `2b99983` |
| C12 (roles, actor sub-types) | confirmed | Redesigned as registry consistency, a structural check. | `docs/architecture/conformance.md` § C12 — registry consistency; `15dfdd8` |
| C14 (sub-type column split) | confirmed | Dropped. The report carries no C14 placeholder. | `docs/architecture/conformance.md` § The checks |
| The slice-only exemption for `prop__<kind>_type` | confirmed | Dropped. | `docs/architecture/slice-only.md` |
| Truncated-tape sidecar copy | confirmed | Adapted with the reader in Doc 1; `107b4cd` removed `record_roles` from `derivations/`. | `107b4cd` |
| Dimensional `init`'s dimension or fact proposal | confirmed | Redesigned to read `types[].role` and `engine_kinds[].role` through `Sidecar.role_of`. | `docs/architecture/dimensional.md` § `init` inference contract; `2b99983` |
| Dimensional split of one kind into per-sub-type tables | confirmed | Dropped. Several tables from one type is the records `filter`, state included. Section 5 renamed the recipe `dim-type1-subtype-split` to `dim-type1-filter-split`. | `examples/recipes/dim-type1-filter-split/`; `60e8b77` |
| `sub_types` population selectors in source and base; base per-sub-type tables and `RenameEntry.sub_type` | confirmed | Dropped; one population per type. A split by state is not built. | `2b99983` |
| Streaming: a topic per sub-type, `sub_types` on streams and owners, `init` column trimming | confirmed | Dropped; one topic per kind. | `2b99983` |
| Playback `sub_types` and `owner_sub_types` selection | confirmed | Dropped in Doc 1 (`2b99983`), not Doc 4 as the vault plan's Doc 7 text says. The loom migration note lists the change. | `docs/migrations/loom-base-format-15.md` § Calls loom changes; `2b99983` |
| `presentation_id` election per sub-type | confirmed | The partitioned path is gone; election per type stays. | `docs/architecture/key-election.md`; `2b99983` |
| Corrupter impact "undeclared actor sub-type" | confirmed | Dropped in Doc 1. Doc 6 then deleted every version-1 impact rule. | `2b99983`; `38a9c33` |

### Fixes, not lost inputs

| Section 1 row | Verdict | What shipped | Where |
|---|---|---|---|
| Version gate pinned to 13 (`__init__.py:13`) | confirmed | `SUPPORTED_BASE_FORMAT_VERSION` holds the supported format's literal, and the reader refuses every other version. | `src/fabulexa_forge/__init__.py`; `7cb4b1a` |
| The `defects.json` table-name check (`corrupters/manifest_build.py:36-38`) rejects any `__` inside a kind or property, so `records__engine__waiter` and `membership__<type>__capacity__holders` fail as malformed | confirmed | The locator grammar was reworked, as section 1 said: locators are checked against the source sidecar's table registry, and the manifest moved to version 2. | `docs/architecture/corrupters.md` § Locators, `RowRef`, and `impact`, § `defects.json` version 2: what a consumer reads; `38a9c33` |

### Rulings from Docs 2 and 3

| Section 1 row | Verdict | What shipped | Where |
|---|---|---|---|
| Dimensional refuses a tracked `ref_index__`/`ref_kind__` on a versioned dimension, and a `slice_only` reference anywhere | confirmed | `Scd2TrackedSiblingRefused`; the slice-only refusal applies everywhere. | `docs/architecture/dimensional.md` § SCD-2 wide reconstruction (the versioned-intervals primitive); `ce3d641` |
| Dimensional refuses a type-2 table that outputs no tracked column | confirmed | `Scd2NeedsHistory`, whose message points to `scd: type1`. | `docs/architecture/dimensional.md` § SCD-2 wide reconstruction (the versioned-intervals primitive); `ce3d641` |
| Notice `discriminator-value-unobserved` renamed `predicate-value-outside-domain` | confirmed | One notice for an out-of-domain value in every mode; the old name is gone from `src/` and the docs. | `docs/architecture/row-predicates.md`; `ce3d641` |
| Source's elected-key uniqueness check is a notice (`elected-key-duplicate`), not a failure | confirmed | A notice in source, and since Doc 7 also in playback's shaped `state(T)`. | `docs/architecture/source.md` § Identity and key election; `e09eb5e` |
| Every identity join is one row per `record_id`; a conflicting key renders the least key | confirmed | Decision 33. | `docs/architecture/source.md` § Rationale; `e09eb5e` |
| Base's `exclude` is one list of kinds | confirmed | Section 5 rewrote `docs/examples/nhs/base.yaml` and `docs/examples/ride-sharing/base.yaml`. The nhs config has no `exclude` at all, because format 15 has no `queue` kind to hide. | `docs/architecture/base.md`; `docs/sprints/section5-triage.md` § Ruling 3; `83bacda`, `4be66b2` |

Section 1 also has two paragraphs outside its tables. The five sub-type recipes and
the reader helper `distinct_prop_values` it lists as dropped are gone. It says
`custom-stream-name` stays, ledgered for section 5. It stayed: Doc 5 rewrote it over
the bed world (`examples/recipes/streaming/custom-stream-name/`, `9384328`), and the
ledger is empty.

## Not in section 1: capabilities dropped or redesigned in Docs 2-7 and section 5

Section 1's last table lists the rulings of Docs 2 and 3 only. This table holds every
capability that Docs 2-7 and section 5 dropped or redesigned and that section 1 does
not record; rows 32 to 37 come from this sprint's real run. The table lists only
changes an author, a student or a consumer (loom, workshop) can see, and leaves out
internal signature changes. Sources: each sprint spec's Breaking
Changes section, the triage reports' "Visible to authors and consumers" lists, the
folded docs, and the loom migration note.

| # | Capability | Before, then now | Doc | Where |
|---|---|---|---|---|
| 1 | `init`'s `dim_<T>` lifecycle stubs | Proposed the type's lifecycle columns and versioned on every tracked column. Now they propose none of them, and are type-2 only when a proposed column is tracked (Decision 25; the payoff slice had `dim_host` at 756,968 versions for 121 hosts). | 2 | `docs/architecture/dimensional.md` § `init` inference contract; `ce3d641` |
| 2 | SCD-2 version boundaries | A version started at any tracked column's change. Now it starts only at a change of a tracked column the table projects (Decision 26), and versions merge where a tracked any-kind reference's id repeats (Decision 28). | 2 | `docs/architecture/dimensional.md` § SCD-2 wide reconstruction (the versioned-intervals primitive); `ce3d641` |
| 3 | Membership grain | Rows are now identified by `(record_id, join_index)`, and one locator finds membership tables for grains and edges. | 2 | `docs/architecture/dimensional.md` § Membership-grain facts (multi-pick); `ce3d641` |
| 4 | Foreign-key closure | An FK into a dimension narrowed by `filter` could dangle. Now FK closure runs over the destination population for every FK form. | 2 | `docs/architecture/dimensional.md` § Foreign keys — the labeled-edge pathfind; `ce3d641` |
| 5 | Base's absent-target branch | Base had a branch and a notice for an absent reference target. Both are deleted: keys run over declared targets, and an excluded target kind keeps its key. | 3 | `docs/architecture/base.md` § Record-index key columns; `e09eb5e` |
| 6 | Source `updated_at` and `SourceHistoryTrackedRequired` | The refusal is deleted, and `updated_at` renders the recorded trail. | 3 | `docs/architecture/source.md`; `e09eb5e` |
| 7 | Source `where` | Now keyed on source column names (`prop__<p>`, `origin`, `origin_number`, `ref_kind__<p>`), with the widened domain notice. | 3 | `docs/architecture/source.md` § Row selection; `e09eb5e` |
| 8 | `init --mode source` | Rebuilt from the registries. It proposes types only and comments out every world's event log (`engine__decision`), unlike streaming `init`. Section 5's triage flagged this for a vault finding. | 3 | `docs/architecture/source.md` § `init --mode source` inference contract; `docs/sprints/section5-triage.md` § For a vault finding |
| 9 | Table names inside the shared surfaces | Code no longer derives a kind from a table name: `records_kind_from_table` is removed, and every membership read goes through `Sidecar.membership_table`. | 4 | `docs/architecture/reader.md` § Faithful-read SQL builders; `9a796ed` |
| 10 | DuckDB memory | Every mode's DuckDB connection now runs under a 3 GiB limit with spill to disk, overridable by `FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT`. `corrupt` honours the same variables. | 5, 6 | `docs/architecture/reader.md`; `c6245ab` |
| 11 | Stream `where` on a bare property name | Refused (`StreamWhereColumnUnresolved`); the key is written `prop__<p>`, and `origin`, `origin_number` and `ref_kind__<p>` become addressable. | 5 | `docs/architecture/streaming.md` § Row selection; `c6245ab` |
| 12 | Any-kind reference in a stream | Publishes `<p>` then `<p>_kind`. The Debezium value schema gains `<p>_kind`. | 5 | `docs/architecture/streaming.md` § The Debezium format; `c6245ab` |
| 13 | `init --mode streaming` | Proposes every records kind, engine kinds included, ordered by name. Membership names are placeholders, and the Debezium hint becomes a commented skeleton. | 5 | `docs/architecture/streaming.md` § `init --mode streaming`; `c6245ab` |
| 14 | The seven stream recipes | Their streams, topics and output columns were rewritten. | 5 | `docs/sprints/stream-recipes-and-fixtures/spec.md` § Breaking Changes |
| 15 | Mixer and stream on a corrupted emit | The mixer can stop mid-run on `ElectedKeyDuplicate`. A database error in a `where` surfaces at the first pull. Repeated events come out in one order. | 5 | `docs/architecture/streaming.md` § Bounded reading; `c6245ab` |
| 16 | `defects.json` | Version 2: impacts are check ids or `contract-only` / `none`, and `beyond-c1-c12` is gone. Breaking for workshop. | 6 | `docs/architecture/corrupters.md` § `defects.json` version 2: what a consumer reads; `38a9c33` |
| 17 | `corrupt`'s self-check | `corrupt` exits 1 (`CorruptError`) when its output fails a check no defect declares, and writes no `defects.json`. Principle 3 was restated to allow declared structural breaks (C3, C12). | 6 | `docs/architecture/corrupters.md` § The self-check and the agreement harness; `38a9c33` |
| 18 | The marked bundle | `base.json` gains a `forge_corruption` list, and its `row_census` is recomputed. A config that raised a missing-column error on a marked bundle now exports with notices. | 6 | `docs/architecture/corrupters.md` § The marked bundle; `38a9c33` |
| 19 | Any-kind references as corrupter targets | They leave the payload classes: `mutate_cells`, `duplicate_rows` jitter and conflict, `insert_rows` resample and `schema_drift` refuse them, while `dangle_reference` and `mispoint_reference` accept them. `null_cells` writes all three encodings NULL. | 6 | `docs/architecture/corrupters.md` § Reference edges: one edge, two or three encodings; `38a9c33` |
| 20 | Out-of-domain and enum-domained columns | An out-of-domain value declares C16, not C12. `schema_drift` on an enum-domained `prop__*` is accepted; it was refused as the old discriminator. | 6 | `docs/architecture/corrupters.md` § What each operation breaks, and the impact it declares; `38a9c33` |
| 21 | Engine kinds and engine-written collections as targets | Now targetable, with names from the sidecar (`records__engine__queue`, `membership__engine__queue__waiters`). | 6 | `docs/architecture/corrupters.md` § Engine kinds and engine-written columns; `38a9c33` |
| 22 | A duplicated record in events | It used to appear n² times when the projection read a current-value column. It now appears once per copy, n·(1 + U + D) events, in streams, source event logs and playback. | 6 | `docs/sprints/fold-bed-world-recipes/spec.md` § Breaking Changes; `38a9c33` |
| 23 | The 27 corrupt recipes | Rewritten over the bed world. | 6 | `docs/sprints/fold-bed-world-recipes/spec.md`; `38a9c33` |
| 24 | `open_playback` and the selections | The notice sink is required; `RecordAtomSelection`, `MembershipAtomSelection` and `PlaybackSelection` are keyword-only. The notice channel moved to `fabulexa_forge.notices`. Breaking for loom. | 7 | `docs/migrations/loom-base-format-15.md` § Calls loom changes; `0f97bc9` |
| 25 | Playback on a marked bundle | An absent selected column is a `column-absent-from-corrupted-bundle` notice, not a `PlaybackError`. | 7 | `docs/architecture/playback.md` § The atom selection surface; `0f97bc9` |
| 26 | Tier-1 answers | Gain `record_index`, `origin`, `origin_number`, `ref_kind__<p>` and `join_index`. `presentation_id` moves to second in `record_state`. `snapshot` honours `record_ids`. A duplicated record's copies replay in one order (`copy_rank`). Shaped `state(T)` over a source shape answers at real scale and gives `elected-key-duplicate`. | 7 | `docs/architecture/playback.md` § Bounded reading (tier 1); `docs/migrations/loom-base-format-15.md` § Columns, per answer; `0f97bc9` |
| 27 | Recipes and examples | Every named world's configs were rewritten with domain table names. `dim-type1-subtype-split` became `dim-type1-filter-split`. The format-9 `examples/*/bundle` folders were removed. | section 5 | `docs/sprints/section5-triage.md` § Visible to authors and consumers; `60e8b77` |
| 28 | Source tables' `ignore:` | A new column denylist. `init --mode source` writes it for a reference into a table it comments out. | section 5 | `docs/architecture/source.md`; `10121b6` |
| 29 | security-logs' student products | The source and stream outputs lose `session_type`, `session_number` and `details`, which labeled every attack event. Source and stream are the unlabeled tier, and the dimensional warehouse is labeled. | section 5 | `docs/sprints/section5-triage.md` § Ruling 2; `06431c3` |
| 30 | The QA surface and dimensional `init`'s fact edges | `tools/qa/scd2_windows.py` takes the config and the dataset, and a declared type-2 table it cannot check exits 3 (UNGATED). The `init --mode dimensional` fact stub carries a constant fixed reference edge active. | section 5 | `docs/sprints/security-logs-and-saas-billing/spec.md` § Breaking Changes; `f25ed52`, `e858442` |
| 31 | The dataset pack | A new release, `datasets-v11`, at the supported format, with `security-logs` new. The airline-ops asset is not carried forward. complex_queries must re-vendor and re-grade. | section 5 | `docs/sprints/section5-triage.md` § Visible to authors and consumers; `ba6fd2a` |
| 32 | Determinism gate on an anchorless emit | `tools/qa/run_gates.sh --dataset` and `tools/qa/determinism.sh` take optional `--base-date` and `--timezone` and pass them to the re-export. Before, the determinism gate on an emit with no `runtime` anchor (parent-child) could only read FAIL, because a source re-export needs both values. An author-visible QA-tool ability, added. | merge-gate | `docs/PROCESS.md`; `tools/qa/run_gates.sh`; `36473eb` |
| 33 | security-logs' unlabeled tier and its published asset | The source extract's `versions` audit still exposed the session lifecycles and the destination intent. `labels.yaml` gained 37 tokens taken from `base.json` (the four destination-pick states, and the `state__`, `run__` and `entered__` columns of each lifecycle). The host audit in `source.yaml` changed from `ignore:` to `only: [name, ip_address, zone, subnet]`. The `datasets-v11` security-logs asset was replaced twice, once for this fix and once for the README fix in row 34. The current sha256 begins `375fa639`. The catalog description was reworded so it no longer gives the attacker count or origin. Consumers who downloaded the asset earlier have different bytes. | merge-gate | `docs/examples/security-logs/source.yaml`; `docs/examples/security-logs/labels.yaml`; `src/fabulexa_forge/datasets/manifest.yaml`; `6c97e59`, `4acd475`, `e1ffa2a` |
| 34 | The readme overlay's `## scenario` slot | New author surface. The slot's text replaces the emit's `scenario_description` in the README and in the manifest. An empty slot withholds it: the manifest then carries `null` and a new optional top-level `scenario_description_origin: readme_overlay`. Without the slot, nothing changes. The manifest format version does not bump, under a newly stated rule: an optional key written only when its feature is used is not a format-version event. security-logs' unlabeled hunt README uses the slot, because it had embedded the emit's scenario text. | merge-gate | `docs/architecture/companion-artifacts.md` § The overlay grammar, § The manifest; `docs/examples/security-logs/README-hunt.md`; `e1ffa2a` |
| 35 | A per-source gloss on the event log's labels | New author surface. An optional `description:` on a source events source overrides the gloss its label gets in the README. It is opt-in and does not enter the incremental fingerprint. This amends the documentation channel's boundary, which had made that gloss kind-level only. Consumer-visible side effect: the config copy in the nhs, retail, ride-sharing and marketplace source manifests gains `"description": null`. | merge-gate | `docs/architecture/documentation-channel.md` § Boundaries; `docs/architecture/source.md`; `e1ffa2a` |
| 36 | Label check over the README and manifest | `tools/qa/label_free.py` takes `--readme` and `--manifest` and checks them against a new `prose_tokens:` list in `labels.yaml` (security-logs: approach, attacker, four external). The merge-gate matrix's label cell reads them when a world declares `prose_tokens`. A QA-tool ability, added. | merge-gate | `tools/qa/label_free.py`; `docs/examples/security-logs/labels.yaml`; `e1ffa2a` |
| 37 | `init --mode dimensional`'s proposal ending | The proposal ends with exactly one newline. It used to end with an extra blank line, as parent-child's committed config showed. Author-visible output only. | merge-gate | `src/fabulexa_forge/exporters/dimensional/init.py`; `e1ffa2a` |

## This sprint's own changes

Merge-gate (`docs/sprints/merge-gate/spec.md`) changes no section 1 row. It adds one
drop and a few additions:

- **The port ledger is deleted** (`7aefec6`). A test can no longer be marked a strict
  expected failure through it. `docs/PROCESS.md` keeps the step and names `d3cb499` as
  the commit to restore it from for a later port.
- `tools/qa/run_gates.sh` and `tools/qa/determinism.sh` take optional `--base-date` and
  `--timezone`, so an emit with no `runtime` anchor (parent-child) gets a determinism
  re-export (`36473eb`; second-table row 32).
- `docs/examples/security-logs/labels.yaml` gains a top-level `unlabeled:` list, and
  the matrix label-checks the configs it names (`36473eb`).
- `tools/merge_gate.py`, `tools/every_operation.py` and `tools/qa/profile.py` run the
  merge gate's matrix (`6439d05`). The every-operation generator's choice of landing
  targets came from the real run (`4acd475`).
- The security-logs leak fix: a wider `labels.yaml`, a narrower host audit in
  `source.yaml`, and the `datasets-v11` asset restamped (`6c97e59`, `4acd475`;
  second-table row 33).
- The security-logs README and manifest fix and the two new author surfaces it needed:
  the overlay's `## scenario` slot and a per-source `description:` gloss. Also the
  label check over prose and the one-newline `init` ending (`e1ffa2a`; second-table
  rows 34 to 37).

## Drift inside the vault plan

These are for control's edit. They are about the plan's own text, not the tree.

- **"Section 7"** in the rows on `join_index` and the in-effect predicate, and in the
  capability rows that defer a split by state. On 2026-12-07 the owner stopped the
  plan after section 6, so those items are findings after the merge.
- **The Doc 7 subsection** says Doc 4 deleted the `sub_types` / `owner_sub_types`
  fields loom passes. Doc 1 deleted them (`2b99983`, `reader-over-registries` phase 3),
  as section 1's capability table says.
- **Streaming's name composition.** `docs/architecture/reader.md` § Faithful-read SQL
  builders says streaming's routing, `init` and engine compose or match names under a
  forward constraint in streaming's doc. `docs/architecture/streaming.md` § Forward
  constraints has no such entry. The vault finding filed at the Doc 7 fold covers this;
  it is still open.

## The real run's findings

Phase 3 ran `tools/merge_gate.py` over the seven named worlds at composite `5f64ab82`.
The final matrix, `docs/qa/merge-gate/matrix.md`, has 53 rows and none is not clean.
There were five runs. Run 1 (`36473eb`) exited 1 on one row. Run 2, the full matrix on
`6c97e59`, exited 0. Runs 3 to 5 re-ran the rows that each later fix touched, and each
exited 0. The rows were every world's `corrupted-source`, all of security-logs, and
parent-child's dimensional row. The final table is committed in `e1ffa2a`. Its highest
peak is 3.172 GiB (saas-billing's every-operation corrupt), and its longest step is
nhs's dimensional gates at 142.5 s. Seven findings came up along the way. None changes
a verdict above; they add rows 32 to 37 to the second table.

| Finding | How it was handled | Effect on this report |
|---|---|---|
| saas-billing's base row failed the zero-row gate in run 1 | The emit's own census counts 0 rows in `records__engine__pairing`. The world's `expected-empty.yaml` gained a `base:` entry quoting the census (`6c97e59`). | Confirms the row "Every declared type has a table, possibly empty". A declared type with no rows is a table, and the world says so. No capability change. |
| The determinism gate could not re-export an anchorless emit | Found on a synthetic emit before the run. `run_gates.sh --dataset` and `determinism.sh` gained optional `--base-date` and `--timezone` (`36473eb`). | Adds second-table row 32: a QA-tool ability authors can use. |
| security-logs' unlabeled tier leaked ground truth through the source extract's `versions` audit (session lifecycles, destination intent) | Control ruled a fix in this sprint. `labels.yaml` was widened by 37 tokens, the host audit narrowed to `only: [name, ip_address, zone, subnet]`, and the `datasets-v11` asset replaced and restamped (`6c97e59`, `4acd475`). | Adds second-table row 33: a change to a published dataset. Section 1 has no row on example content. |
| security-logs' unlabeled hunt README and manifest embedded the emit's scenario description and type glosses that name the external approach hosts | Control ruled a fix in this sprint. Two new author surfaces were added, the overlay's `## scenario` slot and a per-source `description:` gloss, and security-logs' hunt README uses both. `label_free.py` gained a prose check, the asset was replaced again and the catalog description was reworded (`e1ffa2a`). | Adds second-table rows 34 to 36 and updates row 33. Section 1 has no row on companion artifacts or the documentation channel, so no verdict changes. |
| `init --mode dimensional`'s proposal ended with an extra blank line (parent-child's committed config) | It now ends with exactly one newline (`e1ffa2a`). | Adds second-table row 37. |
| The scd2 and refs gates check only what a dimensional config declares (`scd: type2` tables, `fk:` columns) | On source and base rows they pass with nothing to check. The matrix now shows those cells as `PASS(none-declared)`. | No section 1 row claims that source or base exports are checked by those gates. Section 1's reference rows are about conformance (C17) and dimensional's pathfind, and both were exercised: `validate` is clean on every world, and the refs gate checked every dimensional row. This goes to control as a vault finding, because the gates cannot tell a PASS that checked something from one that checked nothing. No verdict change and no second-table row. |
| The every-operation generator's coverage | Coverage is now counted from `defects.json`, and the generator picks a target where each operation can actually land (`4acd475`). Twelve of 12 operations landed on five worlds. ride-sharing-marketplace landed 11 of 11; `distort_intervals` has nothing eligible there. On parent-child 9 of 11 landed, because `freeze_series` and `shift_sim_time` land nothing on its history. | The generator is a merge-gate tool, not a forge capability. Every operation landed somewhere, and each corrupted bundle exported cleanly. This supports the corrupter rows (C9, the `defects.json` fix, second-table rows 16-23) without changing them. |

## Decisions

1. **Section 1's bulleted lists count as table rows.** The spec names nine groups. Six
   of them are bullet lists in the vault plan, not markdown tables, so all 49 rows are
   reconciled. A bullet's key is its bold lead, or its text up to the first colon.
2. **An open choice section 1 left to a later doc is confirmed when that doc settled
   it within the row's terms.** Examples are whether exports carry `origin`, and which
   value source and playback present. `changed` is kept for cases where the tree
   contradicts the row. So the C17 "new impact code" is confirmed: it shipped as the
   check id `C17`.
3. **The second table excludes internal signature changes.** Only changes an author, a
   student or a consumer sees are listed, because control's vault edit records
   decisions about capabilities, not refactors.
