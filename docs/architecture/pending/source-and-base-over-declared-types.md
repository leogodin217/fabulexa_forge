---
status: draft
---

# Source and base over declared record types

The source and base exporters ported to the vendored contract's declared record types.
Every referencing column resolves over the kinds the sidecar declares it can name, so
an any-kind reference presents as an id beside its kind, at every horizon and in every
changeset; the contract-added columns (`origin`, `origin_number`, `ref_kind__<name>`,
`join_index`) each get a settled presentation; source's row selection reads any
creation-constant column, `origin` included, and checks its values against every
declared domain; source runs the elected-key uniqueness check the other modes run, as a
notice rather than a refusal;
source's `updated_at` is the recorded trail in every export; and `init --mode source`
proposes from the type and engine-kind registries. The tests of both modes are rebuilt
over the declaration fixture builder, which empties the `source` and `base` areas of
the port ledger.

---

## Problem

The reader answers from the `types`, `lifecycles` and `engine_kinds` registries and
the sub-type axis is gone from both modes, but source and base still read the emit as
if every reference named one fixed kind, every kind's universe were whatever tables
happen to exist, and the only creation-constant column worth selecting on were an
author property. Seven things are wrong or missing.

**1. An any-kind reference renders wrong or half.** `engine__queue.head` is a tracked
any-kind reference: its `history.value` is `<kind>:<id>` (`order:o03`). The state-at
and row-state-events folds read that text verbatim, so base's flat table carries
`prop__head = 'order:o03'` and source's event log carries
`"head": [null, "order:o03"]` — neither is the id the records table holds. A
constant any-kind reference (`engine__decision.subject`) reads the id, but no
`ref_kind__subject` reaches either mode's output, so a consumer holding
`subject = 'k01'` cannot tell a host from an order. Base emits no index key for an
any-kind reference at all, and source renders its id unelected.

**2. Contract-added columns fall through.** A source `columns: [origin]` passes the
addressability check and projects nothing; `ref_kind__<name>` likewise. A junction
over a membership table projects `join_index` under the output name `_id` (the column
falls through the member-pair name split). Base never carries `origin` or
`origin_number`, the one per-row provenance format 15 adds.

**3. Source cannot split by origin.** Dimensional splits a type by `origin` (the
payoff slice's `dim_fleet_host`); source's `where` admits only `constant` author
properties, and its domain notice checks only `enum_domains`. The domain notice's
source wording has no active test.

**4. Source publishes elected surfaces unchecked.** Base, dimensional and streaming
assert, before any write, that every non-`record_id` identity surface they render is a
bijection on `record_id`. Source composes the same identity relations and checks
nothing, so a duplicated elected `presentation_id` fans its state table out with no
word to the author.

**5. Source's `updated_at` drifts between a full export and a drained warehouse.** At
format 15 `prop__entered__<L>` is untracked but advances `last_mutation_sim_time`.
A full export renders the physical value; every window renders the recorded trail.
After the tape drains, the warehouse's `updated_at` differs from the one-shot export's
on every record whose lifecycle re-entered a state — the horizon-honesty invariant
fails on a conformant emit.

**6. Edge resolution is shaped by what tables exist, not what is declared.** A
junction member's admitted kinds are "every kind with a records table" rather than
`member__<f>__kind`'s `references_kinds`; base keeps an absent-target branch and a
`reference-key-target-absent` notice; source keeps `SourceHistoryTrackedRequired`;
base's `exclude` has two lists that check the same names. At format 15 every declared
target has a records table, every kind has exactly one, and `history_tracked` is
mandatory, so these branches are dead.

**7. `init --mode source` and the tests are four-kind-shaped.** `init` proposes an
active state table for every engine kind and an active junction named `<K>_<p>` for
every membership table — `engine__queue_waiters`, `ward_capacity__holders` — though
every collection is now engine-written. All 340 ledgered tests (263 `source`, 77
`base`) fail on the retired fixture API before reaching the code.

## Solution

Both modes resolve every referencing column through the reference graph's declared
targets and present an any-kind reference as its records-table pair. The two folds
they compose (state-at, row-state-events) split a tracked any-kind history value and
carry `ref_kind__<name>` beside its id, the same presentation the truncated tape
already makes. Source treats the contract's identity labels as opt-in columns and as
row-selection keys checked against the shared declared-domain resolver; base projects
them. Source gains the elected-key check (a notice), the recorded trail for `updated_at`, and an
`init` that proposes only domain-named tables active. One emit-free spanning fixture,
shared with dimensional, drives both modes' rebuilt tests.

```
records__<kind> / history / membership__<K>__<p>   (+ base.json registries)
        │
        ├─ reference graph (derivations) ── declared targets per referencing column
        ├─ membership locator (reader) ──── a collection by (record_kind, property)
        ├─ declared domains (shared) ────── enum_domains · origin ids · references_kinds
        │
        ├─ state-at (any-kind pair) ─────────────┐
        ├─ record-index ── self + edge keys ─────┼─▶ BASE  one flat table per kind
        ├─ records spine ── origin, origin_number┘        (+ ref_kind__, <p>_key per kind)
        │
        ├─ records relation · selection spine ───┐
        ├─ recorded trail ── updated_at ─────────┤
        ├─ row-state-events (any-kind pair) ─────┼─▶ SOURCE  state · junction · event log
        ├─ membership-events ────────────────────┤          (<p>/<p>_kind pairs, join_index)
        └─ identity relations + uniqueness notice┘
```

```yaml
mode: source
keys: {host: record_index}
source:
  kind_labels: {engine__decision: security_event}
  tables:
    - {name: hosts, kind: host, where: {origin: listed}, columns: [origin, prop__name]}
    - {name: fleet_hosts, kind: host, where: {origin: generated}}
    - {name: security_events, kind: engine__decision,
       rename: {record_id: event_id, prop__subject: host_id, ref_kind__subject: subject_type}}
    - {name: event_bindings, membership: {kind: engine__decision, property: bindings},
       rename: {record_id: event_id}}            # carries join_index
  events:
    name: versions
    sources:
      - {kind: host, where: {origin: listed}, item_type: managed_host}
      - {kind: host, where: {origin: generated}, item_type: fleet_host}
```

## Affected Subsystems

- **Reader** — gains the membership locator as a sidecar accessor: a membership table
  is found by its entry's `record_kind` and `property`, never its name, and its
  reference fields are read from `member__<f>__kind` columns carrying
  `references_kinds`. Dimensional's locator delegates to it; behavior there is
  unchanged.
- **Derivations** — state-at (both entry points) and row-state-events carry an
  any-kind reference as the pair `prop__<name>` (the id) and `ref_kind__<name>`
  (its kind), splitting a tracked history value at its first colon; the one
  after-image column-order producer lists the kind column, so every row-state-events
  consumer (source, streaming, playback) receives it. A recorded-trail resident
  (record id → greatest of creation, last tracked history instant, deactivation) with
  a horizoned and an end-of-tape entry point replaces the truncated records builder's
  private copy. The reference graph (today it covers records `prop__` columns with
  `references` only) answers, for any referencing column (records
  `prop__`, any-kind `prop__`, membership `member__<f>__id`), the kinds it can name.
- **Shared exporter layer** — the declared-domain resolver (`enum_domains` for a
  property, origin ids for `origin`, `references_kinds` for `ref_kind__<name>`) moves
  from dimensional into the mode-neutral selection-spine module; the source and
  streaming `where` domain checks use it. The population check reads the kind
  registries.
- **Source exporter** — referencing columns render per-row elected surfaces over their
  declared targets; any-kind references project as `<p>` and `<p>_kind`; `origin` and
  `origin_number` are opt-in columns and `where` keys; `ref_kind__<name>` is a column
  and, beside a constant sibling, a `where` key; `join_index` projects in junctions
  and leads their order; `where` keys are source column names on every unit; create
  and join changesets drop null-to-null entries; `updated_at` is the recorded trail;
  the elected-key check runs before any write and reports a duplicate as a notice;
  a state table's identity column reads its own records row (Decision 33);
  `init` proposes from the registries.
  `SourceHistoryTrackedRequired` retires.
- **Base exporter** — an any-kind reference ships `prop__<p>`, `ref_kind__<p>` and a
  per-row `<p>_key`; `origin` and `origin_number` ship on every table; the
  absent-target branch and its notice retire; `exclude` is one list of kinds.
- **Config grammar** — `base.exclude` becomes a list of kind names; source `where`
  keys on events sources and membership units take source column names (`prop__<p>`,
  `origin`) instead of bare property names; `columns` / `rename` admit `origin`,
  `origin_number`, `ref_kind__<name>` and `join_index`.
- **Dimensional exporter** — imports the moved domain resolver and delegates
  membership location to the reader; no behavior change (its `exclude` keeps
  `ExcludeDecl`).
- **Election module** — the elected-key aggregate becomes `elected_key_counts`;
  `check_elected_key_unique` raises from it, unchanged for its callers.
  `build_identity_translation_sql` (source its only caller) builds its lookup from the
  identity relation alone, one row per `record_id` (Decision 33).
- **Streaming exporter** — its output-name resolution skips the fold's new
  `ref_kind__` columns (Decision 25); its published shape does not change.
- **QA gates** — the trace gate (`tools/qa/trace_domain.py`) reads `base.exclude` as
  the one list of kinds (today it reads `exclude.kinds`, which Decision 19 removes);
  traces base's `origin`, `origin_number` and `ref_kind__<p>` verbatim against the
  records column, a tracked any-kind `ref_kind__<p>`'s domain also taking the kind
  portion of its property's history values (the text before the first colon), as its
  `prop__<p>`'s already takes the id portion, so a sliced export's past kind traces; and
  skips, never guesses, a column rendering an any-kind reference
  when any declared target elects a surface other than `record_id` (the per-row
  surface has no single source column), as it already skips elected renderings. The
  five gates run on a base and a source export of the spanning fixture before the
  real-emit check points them at a composite emit.
- **Tests and the port ledger** — both modes' tests rebuilt over the declaration
  fixture builder; the `source` and `base` areas empty.

## What Doesn't Change

- The source mode's shape: declared state, junction and event-log renders; the
  event log's fixed columns, `id` numbering, ordering, deactivation changeset, update
  suppression, disjointness gate, item-type and label rules; the anchor requirement;
  render elections; `declare_keys` (a junction still declares no key).
- The base mode's shape: one flat table per records kind, the three horizons, the
  self and edge keys from the record-index resident, `slice_only` omission, rename
  and render grammar, `declare_keys`, the absent anchor's raw-ns fallback.
- Membership-events and its column order; the event log does not audit `join_index`.
- Streaming's own presentation of the new columns, its `where` grammar and its
  notice wording; playback's selection; the corrupters; the incremental driver's
  window mechanics; the companion artifacts (the dictionary's name-based
  membership-family lookup stays with the companion port).
- No new mode, render or config block; no split by lifecycle state in source (a
  `where` on a tracked column stays refused; that split is plan section 7).
- Examples and recipes other than the security-logs `source.yaml` and `base.yaml` the
  real-emit check writes (plan section 5 owns the rest).

## Semantics

### Scope and process

**Decision 1: source and base are one doc.** Both compose the same two folds whose
any-kind presentation is wrong (state-at for base, row-state-events for source), both
resolve reference edges per row over declared targets, and both settle the same
contract-added identity columns. Two docs would design the fold change twice or make
the second depend on the first. Base alone is small (77 ledgered tests).

**Decision 2: checkpoint 1 is taken here.** Per the control rules the problem and
direction above are this doc's own approval; nothing in them drops scope, removes an
ability (§ Abilities this doc removes lists none), or contradicts an owner decision.

### Any-kind references in the folds

A column is an **any-kind reference** when its sidecar entry carries
`references_kind_column` (and `references_kinds`). State-at and row-state-events carry
each selected any-kind property as two columns, `prop__<name>` then
`ref_kind__<name>`, adjacent, in the property's sidecar position:

| Sibling class | `prop__<name>` | `ref_kind__<name>` |
|---|---|---|
| untracked (`constant`) | the records value, codec `VARCHAR` | the records `ref_kind__<name>` value |
| tracked | the as-of history value's text after its first colon | the as-of history value's text before its first colon |
| tracked, as-of value `NULL` | `NULL` | `NULL` |
| tracked, as-of value with no colon | `NULL` | `NULL` (total, as every tracked cast is) |
| row-state-events `d` row | `NULL` | `NULL` |

A `slice_only` property is never selected by either mode, so its pair never appears.
The as-of lookback, horizon, genesis fold and event membership are the folds' own and
unchanged: the split reads the one history value the property's lookback already
selects. A fixed reference is unchanged (one column, the id). The after-image
column-order producer lists `ref_kind__<name>` immediately after `prop__<name>` for an
any-kind property, so the fold's SELECT and every consumer keying its after-image
agree by construction; a row-state-events consumer whose port has not decided the
kind column's presentation receives it in the fold relation regardless.

This widens the folds' identity boundary by exactly one column: `ref_kind__<name>`
beside a selected any-kind `prop__<name>` is the only identity column other than
`record_id` (and `presentation_id`) that state-at or row-state-events emits. State-at's
column set is `STATE_AT_COLUMNS`, `presentation_id` when carried, then the selected
`prop__` columns with each any-kind one followed by its kind column. No fold reads or
emits `ref_index__`, `origin` or `origin_number`.

**Consumers not ported yet.** Two shipped consumers read these folds and are not
ported by this doc. Streaming's output-name authority derives every payload key by
stripping `prop__` from a fold column, so a `ref_kind__<name>` column would be
published under a mangled key. **Decision 25: until streaming's port, streaming
skips the fold's `ref_kind__` columns.** Its output-name resolution (the one entry
list its after-image keying, JSONL renderer and Debezium value schema consume) passes
over them, so a stream publishes what it publishes today: the id alone, now split
correctly. Shaped playback's stream render names its payload keys through the same
streaming function, so the skip covers it too. This is one guard, not a presentation; it keeps open
the choice the forward constraint leaves to the streaming port. Playback needs no
change: its record-state table is the state-at relation, so it carries the pair,
and its event after-image keeps only selected `prop__` columns, so it carries the id
alone. Both are recorded under § Forward constraints introduced.

**Decision 3: this doc owns the fold change.** Source and base are the first modes to
present an any-kind reference from these folds; without the split neither exports a
correct value, so neither stands alone without it (the precedent: Doc 2 took the
truncated tape's any-kind carriage). The split is the truncated records builder's
rule, so the three relations that reconstruct a records row agree.

### Referencing columns resolve over declared targets

The kinds a referencing column can name — its **declared targets** — come from the
reference graph, never from which tables exist or from data:

| Column | Declared targets |
|---|---|
| records `prop__<p>` with `references: k` | `(k)` |
| records `prop__<p>` with `references_kinds: [k1, …]` | that list, in its order (possibly empty) |
| membership `member__<f>__id` | its `member__<f>__kind` column's `references_kinds` |
| junction owner column `record_id` | the table entry's `record_kind` |

Every declared target has a records table (contract), so no "target absent" outcome
exists. A referencing column renders, per row, the elected surface of the kind that
row names: the single target for a fixed reference and the owner column; the row's
kind column (`ref_kind__<p>`, `member__<f>__kind`) otherwise. One **rendered-type
rule** covers every referencing column and the event log's `item_id`:

| Elected surfaces of the declared targets | Column type |
|---|---|
| one target, or every target's surface of one type | that type (`VARCHAR` for `record_id`, `BIGINT` for `record_index`, the declared `presentation_id` type) |
| targets whose surface types differ | `VARCHAR`, a `record_index` digit-rendered |
| no target (`references_kinds: []`) | `VARCHAR`; every value renders verbatim (no surface to translate to). On a conformant emit every value is `NULL`, since no rule can fill the column |

A row whose kind column names a kind outside the declared targets (a corrupted cell)
renders its id verbatim, untranslated, when the column is `VARCHAR` — the label
render's identity fall-through applied to identity — and `NULL` when the column's
plan-fixed type cannot hold it (its key is `NULL` and its kind column still names
the undeclared kind); the render never errors on it. The no-target row is the same
rule: with no declared target, every non-`NULL` value names a kind outside the set.

**Decision 4: declared targets, one type rule.** The junction member's old admitted
set (every kind with a table) was a format-13 workaround for an undeclared member
kind; format 15 declares it. With declared targets a member field of one kind gets
that kind's surface type instead of a forced `VARCHAR`, and the any-kind records
reference reuses the junction's per-row mechanism instead of a second one.

### Source: presenting the contract-added columns

The state render's **default set** (absent `columns`) and its **projectable set**
(what `columns` may name) now differ by exactly the opt-in identity labels:

| Base column | Default set | Projectable | Output name | Notes |
|---|---|---|---|---|
| `record_id` / elected surface | yes | identity, election-governed | `id` | unchanged |
| `presentation_id` | yes (unless elected) | yes | `presentation_id` | unchanged |
| lifecycle columns | yes | yes | `created_at`, `updated_at`, `active`, `deactivated_at` | `updated_at` is the recorded trail (§ updated_at) |
| `origin` | no | yes | `origin` | verbatim; never parsed |
| `origin_number` | no | yes | `origin_number` | verbatim `BIGINT` |
| `prop__<p>` | yes | yes | `<p>` | engine-written columns verbatim (`state__triage`) |
| `ref_kind__<p>` (any-kind sibling) | yes, with its sibling | yes | `<p>_kind` | values through `kind_labels`; class is its sibling's |
| `fork_path`, `ref_index__<p>`, `record_index` (unelected) | no | no — `SourceColumnNotAddressable` | — | unchanged |

`columns`, when present, lists exactly the columns that project (identity always
projects); it may name any projectable column, so naming `origin` adds it. Projected
columns keep records-table order whatever the `columns` order. `<p>` and `<p>_kind`
select and rename independently, as the junction member pair does; omitting
`<p>_kind` is a legal restricted extract. A `columns` / `rename` / `where` entry naming
`ref_kind__<p>` whose sibling is `slice_only` is refused under the sibling's rule
(`SourceSliceOnlyRead`, or `SourceWhereNotConstant` for `where`); a `slice_only`
any-kind property is omitted with its kind column under one notice.

**Decision 5: an any-kind reference is a polymorphic pair in source.** `<p>` carries
the id (a fixed reference's own output name) and `<p>_kind` the target kind — the
`commentable_id` / `commentable_type` idiom the junction member pair already follows.
The id alone is ambiguous across kinds, so the pair is in the default set.

**Decision 6: `origin` and `origin_number` are opt-in.** Identity columns are never
auto-projected by a publishing layer that states what it publishes; on a one-origin
type `origin` is the same value on every row. Naming them in `columns` projects them,
which settles the forward constraint that a `columns` entry naming one "is accepted
but projects nothing". `init` comments a multi-origin type's origin ids instead of
writing a `columns` list (§ `init --mode source`).

The **junction render** adds `join_index`:

| Membership column | Output | Notes |
|---|---|---|
| `record_id` | `<K>_id`, owner's elected surface | unchanged |
| `joined_sim_time` / `left_sim_time` | `joined_at` / `left_at` | unchanged |
| `join_index` | `join_index`, `BIGINT` | default set; selectable, omittable, renameable (key `join_index`); not a `render` key |
| `elem__<f>` | `<f>` | unchanged; an `ids_of_kind_in` field projects its text verbatim |
| `member__<f>__kind` / `member__<f>__id` | `<f>_kind` / `<f>_id` | declared targets (Decision 4) |

The junction orders by `(record_id, join_index)`, then the previous tail as a
tie-break that only a corrupted emit's repeated `join_index` reaches. That tail is
`joined_sim_time`, then every other non-structural column in table order, each
`VARCHAR`-compared, `NULLS FIRST` (element fields, member pairs and, today,
`join_index` itself, which as text sorts `10` before `2`).

**Decision 7: `join_index` projects under its own name.** It is the row's position in
its owner's join order, set once; no app idiom names that exactly (`position` in an
ordered association moves when a member leaves), so the contract's name is the honest
default and `rename` relabels it. It is the junction's row key with the owner, which
is why it leads the order. The event log does not audit it: `(item_type, item_id)`
names the owner's collection and the changeset carries what joined or left. When one
of several identical members leaves, the contract has the producer close the open row
with the lowest `join_index`, and membership-events emits each row's own leave, so a
replay stays deterministic without it. A declared junction key over `(owner, join_index)` is not
added here (plan section 7's queue-state work is its consumer).

**Decision 8: engine-written columns present under their property names.**
`state__<L>`, `run__<L>`, `entered__<L>`, capacity and booking columns, and parent
links are payload: they project as `<p>` (never colliding with an author name, which
contains no `__`), audit by their class, and render by their declared type.
`entered__<L>` is an instant but stays a raw `BIGINT` unless the author elects
`{instant: …}`; its default class is `slice_only`, so it is usually omitted with a
notice.

### Source: row selection

A `where` key names a **records column of the unit's subject kind** (the declared kind,
or the owner kind on a membership unit) by its source name, on every unit — tables,
junctions and events sources alike:

| Key | Result |
|---|---|
| `prop__<p>`, `temporal_class: constant` | accepted |
| `prop__<p>`, `tracked` or `slice_only` | `SourceWhereNotConstant` (message by class) |
| `origin`, `origin_number` | accepted (set once at creation) |
| `ref_kind__<p>` whose sibling is `constant` | accepted |
| `ref_kind__<p>` whose sibling is `tracked` or `slice_only` | `SourceWhereNotConstant`, naming both columns |
| `record_id`, `presentation_id`, `record_index`, `created_sim_time`, `active`, `deactivated_at`, `last_mutation_sim_time`, `fork_path`, `ref_index__<p>` | `SourceWhereColumnUnresolved` (identity and lifecycle columns are not row-selection keys) |
| `elem__<f>`, `member__…`, a bare property name, or any name not on the subject kind's records table | `SourceWhereColumnUnresolved` |

Each element is cast at plan time to the column's declared type
(`SourceWhereValueUncastable` as before); `origin`, `ref_kind__<p>` are `VARCHAR`,
`origin_number` `BIGINT`. The disjointness gate compares typed values on any common
key, so two events sources split by `origin` are disjoint. Every accepted key is
horizon-invariant, so row membership stays window-invariant by construction.

**Domain notice.** A `where` element outside its column's declared domain draws one
`predicate-value-outside-domain` notice per element, in config element order, never an
error. The two wordings are unchanged: a scalar or a wholly-outside list says the unit
renders no rows, and each outside element of a partly-outside list says it contributes
no rows:

| Key | Declared domain |
|---|---|
| `prop__<p>` | `enum_domains[kind][p]` when present (a lifecycle state column's states) |
| `origin`, kind a type | the type's origin ids |
| `origin`, kind an engine kind | `engine` |
| `ref_kind__<p>` | the sibling's `references_kinds` (empty = declared and empty: every element is outside) |
| `origin_number`, or a `prop__` with no `enum_domains` entry | not checked |

The resolver is the one dimensional uses, moved to the shared selection-spine module;
source, dimensional and streaming read the same answer.

**Decision 9: `where` keys are source column names everywhere.** A bare key on an
events source cannot tell an author property named `origin` from the `origin` column;
the source name can. The membership unit's old rule ("a bare key naming both an owner
property and an element field resolves to the owner") disappears with the ambiguity.
`only` / `ignore` / events `rename` keep bare property names: they address the
changeset vocabulary, not the records spine.

**Decision 10: the domain resolver moves to the shared layer.** Source cannot import
dimensional; a second resolver would drift. Moving it settles the forward constraint
that widens source's domain check to origin ids and `references_kinds`, and the
source wording gets active tests in this port.

### Source: the event log

**Any-kind entries.** An audited any-kind property expands in place to two `changes`
entries, `<p>` (the id, in the per-row target's elected surface) then `<p>_kind`
(through `kind_labels`), each `[old, new]`; the halves render independently, as a
membership pair's do, but appear and drop together. **Decision 27: the pair is one
audited property for change detection.** An `update` carries both entries when
either raw half differs, and neither when both are equal. A `create`, join or leave
omits both when both are `NULL`; C7 keeps them `NULL` together. Taken half by half,
a change of kind with the same id text would carry only `<p>_kind`, while `<p>`'s
rendered value (the new kind's elected surface) silently changed. A replay would
then pair the new kind with the old kind's surface. A source `rename` of `<p>` renames the pair (`<r>`, `<r>_kind`);
`only` / `ignore` address `<p>`. A records source's changes-key collision check
includes `<p>_kind`.

**Null-to-null entries are dropped.** An entry records a value that changed:

| Event | Entry for an audited property (field) | When omitted |
|---|---|---|
| `create` | `[null, value]` | `value` is `NULL` |
| `update` | `[old, new]` for each differing property | unchanged rule |
| membership `create` (join) | `[null, value]` | `value` is `NULL` |
| membership `destroy` (leave) | `[value, null]` | `value` is `NULL` |
| deactivation `update` | the fixed pair | never |

A `create` whose every audited value is `NULL` still emits, with `changes = {}`.
Omission is decided on raw values before rendering, like update suppression, so the
event set and `id` numbering are unaffected. A record whose lifecycle starts after
creation therefore shows no `state__<L>` entry at `create` and `[null, <first state>]`
at its start; its `run__<L>` shows `[null, "0"]` at `create`.

**Decision 11: an audit entry is a change.** `[null, null]` records nothing (the
ActiveRecord audit idiom omits unset attributes from a create), and at format 15 every
never-started lifecycle and every `NULL` engine column put one in every create.
Replaying the log reads an absent key at create as `NULL`, so nothing is lost.

### Source: `updated_at` is the recorded trail

`updated_at` renders, in every export and every window, the **recorded trail**: the
greatest of the record's `created_sim_time`, its latest `history` instant at or before
the horizon (every tracked column of the kind), and `deactivated_at` when at or before
the horizon. The trail is one row per `record_id`: on a row-duplicated emit each
component is the greatest over the record's rows, so joining it onto a state table or
the truncated records relation never multiplies rows (Decision 30); on a conformant
emit, one row per record, this is the per-row value. The full export composes the
trail's end-of-tape entry point over the physical tables; a windowed compile composes
it over the truncated tape's relations, which yields the trail at the cutoff. `last_mutation_sim_time` itself is not read by
the state render; a `columns` / `rename` entry naming it addresses `updated_at` as
before.

The two entry points bind their tables in opposite ways, because they are composed
in opposite places. Both read `records__<kind>` (for `created_sim_time` and
`deactivated_at`) and `history`, filtered to the branch and to `history.kind = <kind>`.
The end-of-tape entry point reads both by bare name. Under the truncated tape's
shadow wrap the names bind the truncated relations, which is what bounds the trail at
the cutoff. The horizoned entry point is the one the truncated records presenter
composes *inside* the truncated `records__<kind>` relation. It therefore reads
`main."records__<kind>"` and `main."history"` schema-qualified and bounds both by its
own inclusive `T`, as the presenter's other reads do; a bare-name read there would
bind the presenter's own relation and form a cycle.

**Decision 12 (control ruling, option (a) accepted): the trail, not the physical value.** The physical value exceeds the
trail only through writes the history does not record, which at format 15 are writes
to `slice_only` columns (`entered__<L>` by default) — columns source omits. The trail
is the high-water mark over everything the export can show, and it makes the drained
warehouse equal the full export by construction rather than by a producer condition
the reference producer no longer holds. One resident computes it for the truncated
records builder and for source.

### Source: the elected-key uniqueness notice

Before any writer runs, the source export checks, for every kind whose elected
surface is not `record_id` and which some rendered column carries — a state table's
identity, a referencing column's declared target, a junction owner or member target,
the event log's `item_id` or a `changes` reference — that the kind's identity relation
has `rows = COUNT(DISTINCT record_id) = COUNT(DISTINCT value)` with no `NULL` value.
The **identity relation** counted is the kind's record-index relation (surface
`record_index`) or presentation-key relation (surface `presentation_id`) at its
end-of-tape entry point, projecting `(record_id, <surface>)`: every source render that
translates identity reads exactly that relation — the lookup a referencing column or
`item_id` joins is built from it alone, and a state table's identity column is its own
records row's surface column (Decision 33) — and no source render composes identity
at any other horizon. Each
`(kind, surface)` is checked once per invocation, however many columns render it, at
the end of tape for a full export and at the window's end horizon (the truncated tape)
for a windowed compile; a creation-constant surface unique on a horizon's rows is
unique on any earlier horizon's. A relation that fails the equality draws one `elected-key-duplicate`
[notice](../notices.md) and the export proceeds: every table keeps the emit's rows as
they are, each records row rendering its own key, and a referencing column naming a
record whose copies carry more than one key renders that record's least key
(Decision 33):

| Condition | Result |
|---|---|
| Every checked relation passes | No notice; output unchanged |
| A relation fails (a value shared by two records, two rows of one record with different values, or a `NULL` value) | One `elected-key-duplicate` notice per `(kind, surface)` per invocation, naming the kind, the surface, every output table and column that renders it, and the counts (relation rows, distinct `record_id`s, distinct non-`NULL` values, `NULL` values); exit status unchanged; every table's rows are the emit's; a record with more than one key (rows > distinct `record_id`s) renders its least key in referencing columns, and the notice says so |
| Several relations fail | One notice each, in `(kind, surface)` name order, after the plan's notices and before any data is written |
| A conformant emit | Never fires: the contract makes every identity surface a bijection on `record_id` |

The connection-free compile (`build_source_query_specs`, which the playback seam
rewrites) does not run the check; the two entry points that hold the emit do —
`export_source` and the windowed compile (`build_windowed_source_query_specs`), so
every caller of the windowed compile (the incremental driver, shaped playback's
`window()`) gets the same notices, once per invocation. (Plan notices differ: the
windowed compile builds the plan at every horizon it opens, so they appear twice
when the event log opens the start horizon.)
Shaped playback's `state(T)` over a source shape compiles through the connection-free
compile and rewrites its base relations afterwards, so it runs no check.

**Decision 31: shaped playback's `state(T)` runs no elected-key check.** Adding one
would give the playback seam its own copy of the check over its rewritten relations;
the playback port owns how a playback head reports a corrupted elected key (§ Forward
constraints introduced). Nothing is removed: no source path checks today.

**Windowed scope.** A windowed compile checks the relations the units it *returns*
render. When `tables` selects units, a kind only an unselected unit renders is not
checked, and each notice names only selected tables. The check runs once, at the end
horizon, after every horizon compile of the invocation (the end compile and, when the
event log is selected, the start compile), so its notices follow all their plan
notices.

**Notice text.** One message per failing relation:
`elected key '<surface>' of kind '<kind>' is not one-to-one with record_id (rows=<n>,
distinct record_id=<n>, distinct <surface>=<n>, NULL <surface>=<n>); rendered by
<table>.<column>[, …]; the export proceeds with the emit's rows as they are`, followed,
when rows exceed distinct record_id (some record carries more than one key), by `; a
reference to a record with more than one <surface> renders its least <surface>`. The
rendering list is in output order: tables in declared order, the event log last; a
table's columns in output order; output names after `rename`. The event log
contributes at most `<log>.item_id` and then `<log>.changes`, the latter once however
many `changes` keys carry the kind.

**Decision 29: the check counts the kind's identity relation, not each joined
wrapper.** The lookup a referencing column joins projects
`(record_id, elected_value)`, a `VARCHAR` carrier built from the identity relation
alone (Decision 33); counting it would need a second counted-column name and would
check one relation several times under different SQL. The identity relation is the one
every base, dimensional and streaming guard already counts, so `elected_key_counts`
keeps their `(record_id, <surface>)` shape.

**Decision 32: the event log is named by its two columns.** `changes` is one JSON
column; naming each key would make the notice list the audited set, which the author
already wrote.

**Decision 26: one count, two outcomes.** The shared guard's aggregate is factored
out into `elected_key_counts`, which returns the four counts. `check_elected_key_unique`
raises `ElectedKeyDuplicate` from them, unchanged for base, dimensional and streaming,
and source renders the notice from the same counts. Catching the error and parsing its
message would couple source to wording; a second aggregate would let the two checks
drift.

**Decision 28: the check covers what the invocation writes.** The notice names output
tables, and a playback or `--tables` invocation writes only its selected units, so the
check ranges over those. Running it after every compile keeps the order rule ("after
the plan's notices, before any data") true for the two-horizon windowed compile.

**Decision 13 (control ruling): source checks elected keys and reports, never
refuses.** Election makes the surface the output's join identity, so the author must
be told when a corrupted emit breaks it; that settles the forward constraint that
source runs no check. It is a notice, not `ElectedKeyDuplicate`, because
corrupt → source is a documented teaching pipeline: the dirty source dump lands a
corrupter's defects on purpose, with `defects.json` as the answer key, and refusing
would take that dump away whenever a defect reaches an elected key. A `duplicate_rows`
defect never does: the identity relations are `DISTINCT` over `(record_id,
<surface>)` and `duplicate_rows` changes only `prop__` / `elem__` / `member__`
columns, so a record's copies agree on the key. The check fires on a `presentation_id`
nulled by `null_cells` (whose column class includes it) or on a hand-edited emit.
Base, dimensional and streaming keep their refusal; their outputs make no such
promise. Nothing is removed (§ Abilities this doc removes).

**Decision 33 (control ruling, option (a)): every relation source joins for identity is
one row per `record_id`.** The probe of today's code showed source's output multiplying
rows on a corrupted emit. On the spanning fixture with `keys: {customer:
record_index}`, one exact extra copy of customer k01's records row took `orders` from
3 rows to 5 (and the event log from 7 to 9), though no order row was duplicated: the
lookup a referencing column joins was built over the records spine, one row per
records row. When that copy's `record_index` differed (0 and 7), `customers` itself
went from 3 rows to 5, each copy joining both identity rows. Base, which joins the
`DISTINCT` record-index relation directly, kept `order` at 3. So, in source:

- The `record_id` → elected-key lookup (`build_identity_translation_sql`) is built from
  the identity relation alone — the record-index or presentation-key relation grouped
  by `record_id`, its value the least key (`MIN` over the typed surface before the
  `VARCHAR` cast, `NULL`s ignored; `NULL` only when the record has no non-`NULL` key).
  A `record_id` surface reads the records spine's distinct `record_id`s. The lookup is
  one row per `record_id` on any emit, so no referencing column, junction owner or
  member column, `item_id` or `changes` reference multiplies a row.
- A state table's identity column takes each records row's own surface column
  (`record_index` or `presentation_id`) instead of joining, so its rows are the emit's
  rows, each with the key it carries.
- A record whose copies conflict on the key renders its least key in every referencing
  column, and the notice says so (§ Notice text).

On a conformant emit the output is unchanged: the identity relation is a bijection, so
the lookup's value and a row's own column equal the joined value. The least key is a
value the emit carries, so nothing is fabricated; no ability is removed.

### Source: references and the closure question

**Decision 14: source references are not closed over declared tables.** A source
reference column names a kind, not a table: with a kind split across tables by `where`
there is no one destination to close over, and an undeclared kind has none at all.
The column carries the target record's identity whether or not a declared table holds
that record — the existing restricted-extract posture, which the reshape itself never
creates (every value is a records value of the emit). Doc 2's closure is the answer
for a declared foreign key to a named table, which source does not have.

### Never-started lifecycles and empty kinds

| Situation | Source | Base |
|---|---|---|
| A lifecycle never started on a record | state table: `state__<L>` `NULL`, `run__<L>` `0`; log: no `state__<L>` entry at `create` (Decision 11) | `prop__state__<L>` `NULL`, `prop__run__<L>` `0` at every horizon before its start |
| A type or engine kind with zero rows | every table declared over it is emitted empty; an events source over it contributes no rows | its flat table is emitted empty |
| `init` over a zero-row kind | its stub is proposed as for any kind, with a comment stating it has no rows in this emit | — |

**Decision 15: empty kinds keep their tables.** The table set is fixed by the scenario
in every emit and every slice, and an incremental run must not grow a table mid-run;
dropping a zero-row kind would make the output's shape depend on rows. The QA zero-row
gate's per-example allowlist names such tables with a reason; `init`'s comment lets the
author drop a stub before exporting.

**Decision 16: never-started lifecycles are faithful.** The `NULL` state is the
contract's value for a record whose lifecycle has not started; neither mode filters
it (source cannot: a state column is tracked). Decision 11 keeps it out of changesets.

### Base

**Columns.** A kind's flat table carries, in order: the self key `<kind>_key`; the
prefix it carries today (identity, `created_sim_time`, `active`, `deactivated_at`,
then `presentation_id` when carried); `origin`; `origin_number`; then each surviving property
in sidecar order, a fixed reference followed by `<p>_key`, an any-kind reference by
`ref_kind__<p>` then `<p>_key`.

| Column | Source | Horizon |
|---|---|---|
| `origin`, `origin_number` | the **origin relation**: the distinct `(record_id, origin, origin_number)` of the kind's records rows on the branch, `LEFT JOIN` on `record_id` (one row per record, Decision 30) | creation-constant: identical at every horizon at which the row exists |
| `ref_kind__<p>` | state-at's any-kind pair | the value relation's horizon |
| `<p>_key` (any-kind) | the record-index relation of the kind the row's `ref_kind__<p>` names, over the property's declared targets, at the value relation's horizon | same |
| `<p>_key`, empty `references_kinds` | a typed `NULL` `BIGINT` | — |

The any-kind key resolves exactly like a fixed one — `NULL` for no reference, for a
target created at or after the horizon, or for an id no row of the named kind holds;
creation-time filtering only; one-to-one per spine row — and the id-space value column
follows the per-row target kind's election under the rendered-type rule. Base keeps
contract column names except `id`, the keys and the table name, so `origin`,
`origin_number` and `ref_kind__<p>` are verbatim and renameable (rename keys `origin`,
`origin_number`, `ref_kind__<p>`, `ref_index__<p>` for every surviving reference). A
`slice_only` any-kind property is omitted with its kind and key columns under its one
notice. A never-started lifecycle reconstructs `NULL` / `0` (§ Never-started
lifecycles). `origin`, `origin_number` and `ref_kind__<p>` are carried columns, so each
carries the provenance `(records__<kind>, <column>)` under its output name, as every
carried column does; the keys, `<p>_key` included, carry none (they are computed).

**Decision 24: an any-kind value column is dropped only when every declared target
elects `record_index`.** A fixed reference drops `prop__<p>` when its target elects
`record_index`, because the value would repeat `<p>_key`. An any-kind reference applies
the same test across its declared targets. When `references_kinds` is non-empty and
every target elects `record_index`, `prop__<p>` is dropped and `ref_kind__<p>` and
`<p>_key` still ship; the kind column is what makes the key readable. Otherwise
`prop__<p>` ships, typed by the rendered-type rule, each row in its own target's
surface (a `record_index` row digit-rendered when the types differ). An empty
`references_kinds` ships `prop__<p>` verbatim. As a fixed key does, the any-kind key
joins every declared target's record-index relation whether or not `exclude` drops
that target's table.

**Decision 17: base carries `origin` and `origin_number`.** Base is the faithful flat
landing of what a record carries; `origin` is its declared cause and the only per-row
provenance the format adds, and with `origin_number` it forms the contract's natural
key for non-listed rows. They are read by a join onto the origin relation rather than
by widening state-at, whose tuple other consumers read; a creation-constant column
needs no horizon. Invariant "two residents are the whole engine" becomes "state-at for
every reconstructed value, record-index for every key, the origin relation for the
creation-constant labels".

**Decision 30: every relation these modes newly join is one row per `record_id`.** The
record-index relation is `DISTINCT` so that a row-duplicated corrupted emit (the
`duplicate_rows` corrupter) cannot fan a key join out; the two relations this doc adds
to joins keep that property. The origin relation is `DISTINCT` over identity columns,
so a duplicated row's copies agree and collapse, by the same reasoning as the
record-index relation's: the contract puts `origin` and `origin_number` outside the
value-column population, so no cell operation should rewrite one copy (recorded for
the corrupter port under § Forward constraints introduced).
The recorded trail groups by `record_id`, each component the greatest over the
record's rows (§ Source: `updated_at` is the recorded trail). Without it a record
duplicated once would land four times in base's table and in source's state table,
which contradicts both base's row-count invariant and Decision 13's "rows as the emit
carries them". Decision 33 extends the rule to source's identity lookup and state-table
identity, which this doc does not add but which multiplied rows the same way.

**Decision 18: dead branches retire.** The absent-target branch and the
`reference-key-target-absent` notice (every declared target has a records table) and
source's `SourceHistoryTrackedRequired`, raised today by the plan and by `init` (the
version gate admits only emits on which `history_tracked` is mandatory; a missing
attribute is a C13 breach that `validate` reports, and the reader's `temporal_class`
accessor still answers from `temporal_class` alone) are deleted, not left dormant.

**Decision 19: `base.exclude` is one list of kinds.** Kinds and tables are one-to-one,
so the `kinds` and `tables` lists checked the same names; `exclude: [<kind>, …]`
replaces both (`BaseExcludeUnresolved` names an entry that is not a kind). Only
base's field changes: dimensional's `exclude` keeps its two lists, which there name
different things (a kind, and a sidecar table a declared table sources).

### `init --mode source`

`generate_source_init_config` reads the registries, never table names:

| Proposal | Content |
|---|---|
| `keys` | the cross-mode `keys` proposal, unchanged |
| one state table per type, in type-name order | active; `name: <type>`, `kind: <type>`; a comment with the type's description; on a multi-origin type a comment listing each origin id with its form and name and noting that `columns` and `where` can read `origin`; on a zero-row type a comment saying so |
| one state table per engine kind, in name order | commented out; `name` left for the author; the kind's registry description beside it |
| one junction per collection, owners in the order above (types, then engine kinds), each owner's collections in registry order (`TypeEntry.collections` / `EngineKindEntry.collections`), each located through the reader's membership locator | commented out; `name` left for the author; the table's description beside it (every collection is engine-written) |
| `events` stub `versions` | one active source per type with a `tracked` column; types with none, engine kinds, and membership sources as commented-out entries; fully commented when no type has a tracked column |
| a name equal to an earlier active proposal's | the later one commented with a collision note (unchanged rule); active table names are distinct type names, so the reachable case is the `versions` events stub beside a type named `versions` |
| `slice_only` columns | never proposed; one notice each (unchanged) |

No active table name carries the base layer's machinery vocabulary: every active
`tables` entry is named for a type the scenario named, and the active `versions` events
stub keeps its mode-definitional name. `init` proposes no `where` and no `columns`. The active
part, unedited, plans and exports clean on a conformant emit.

**Decision 20: `init` mirrors dimensional's registry proposal.** Engine kinds and
engine-written collections have no domain name for `init` to propose, so they are
offered commented with the name left to the author, as dimensional's `init` does for
engine kinds (dimensional offers a collection only as a commented `via: membership`
FK candidate, having no junction unit).
This changes only the proposal; no export ability changes.

### Determinism and memory

The modes stay pure functions of `(emit, config, code version)`, with determinism
judged per writer: **CSV output is byte-identical** across runs; **DuckDB output is
content-identical** — the same tables, column names and types, and rows in the same
order — not file-byte-identical (a DuckDB file differs in bytes between two writes of
the same tables). The notice sequence is identical.

**Decision 21: memory is measured, not designed for.** Per the plan's third principle
no performance mechanism is designed here. The real-emit check records each export's
peak resident memory on the world's widest table (security-logs' `host`, whose
lifecycle columns drive the event log's after-image width); above 4 GB on the shared
15 GB box it is a finding for control, naming the table and the render.

### Tests and the port ledger

Both modes' tests are rebuilt over the declaration fixture builder; no source or base
test writes a `run.duckdb` or `base.json` other than through `write_emit`. A test whose
subject is a retired capability (the absent-target notice, `SourceHistoryTrackedRequired`,
`exclude.tables`, bare `where` keys on events sources, member admitted sets over the
kind universe) is deleted, never ledgered. Dimensional's spanning fixture moves to a
shared test-support location and is the acceptance input for both modes: it carries a
dimension type with a lifecycle and two origins, a fact type whose lifecycle starts
after creation, a made-by child with a parent link, unit and booking capacity
(`join_index` disagreeing with element order), an engine kind with a constant any-kind
reference, an engine kind with a tracked any-kind reference, and a waiters collection.
It is extended, not forked, by what this doc needs and it lacks: a zero-row engine
kind that owns a collection (so a junction and a membership events source over it
exist), and a `slice_only` column written after creation so `last_mutation_sim_time`
exceeds the trail.

**Decision 22: the port takes every test its change makes pass, and rebuilds the
tests of the folds it changes.** The strict ledger fails the run on a listed test
that passes, so the sprints remove every `source` and `base` entry, and every entry
in another area whose test passes because of this work. This doc changes state-at
(both entry points) and row-state-events, and every existing test of those two folds
is ledgered under `derivations` on the retired fixture API. Those tests are rebuilt on
the builder here and their entries removed: they are the regression guard for the
folds' unchanged behavior. The record-index resident does not change, and its entries
and every other `derivations` entry stay for the derivations port unless they pass.
The retired scaffold the fold tests share (`tests/derivations/_fixtures.py`) is also
imported by the record-index and presentation-key tests, which stay ledgered, so the
rebuilt fold tests move to a builder scaffold of their own and the old one is left for
the derivations port.
Base's retired scaffold (`tests/exporters/base/_base_fixtures.py`) is in the same
position: the ledgered incremental driver and companion tests
(`tests/incremental/test_driver.py`, `tests/incremental/test_companion_artifacts.py`,
`tests/exporters/test_companion_integration.py`) import it, so the rebuilt base tests
and base's CLI cases move to a builder scaffold of their own and the old one is left
for those ports.
Source's retired scaffold (`tests/exporters/source/_source_fixtures.py`) is in the same
position: the ledgered incremental driver, companion, CLI export and init, streaming
`init` and base-relations tests import it, so the rebuilt source tests move to a
builder scaffold of their own (`tests/exporters/source/_source_emits.py`) and the old
one is left for those ports.
The election module's ledgered tests of `build_identity_translation_sql` and
`check_elected_key_unique` (`tests/exporters/test_election.py`, under `exporters`) are
rebuilt on the builder by the source port, which changes both functions, and their
entries removed.
The truncated records presenter's existing tests already run on the builder and guard
the recorded-trail extraction. A source or base entry whose subject is another
area's (incremental threading, playback shaped state, companion provenance, recipes,
the CLI) is rebuilt on the builder like the rest; if it still fails for its own area's
reason its id moves to that area, so the two areas empty without anything silenced.

### Real-emit check

The cut's last sprint (or control) runs it once, in the spirit of the payoff slice, on
composite `d03cd379`'s `security-logs` **published** emit, produced as the payoff slice
produced it: a private clone at that commit in scratch, the world regenerated,
projected and published (`substrate publish`) under
`~/.claude/handoffs/control2/gate --exclusive`, never touching composite's checkout,
never committed. The published emit matters: the unpublished one also carries
`records__engine__event` and an empty `records__engine__stream`, which would put a
second zero-row table in base. The committed `docs/examples/security-logs/bundle/` is
format 12 and is not this emit.

**Decision 23: the check's world and configs.** `security-logs` carries everything
this doc changes: a two-origin dimension type (`host`: listed and generated), an
any-kind reference from the event engine kind (`engine__decision.subject`, every value
a host), a collection with `join_index` (`bindings`), lifecycle-heavy types with
never-started lifecycles, and a zero-row engine kind (`engine__pairing`). The check
writes `docs/examples/security-logs/source.yaml` and `base.yaml` from scratch in the
new grammar (replacing the pre-format-15 files, which still use `sub_types` and
four-kind table names) and adds `source:` and `base:` entries to
`expected-empty.yaml`. `base.yaml` excludes no kind, so `engine__pairing` ships empty
and the zero-row gate's allowlist is exercised (the `exclude` in § Configuration is
illustrative).

It must show:

1. `fabulexa-forge validate` passes every check on the emit.
2. `init --mode source`'s proposal exports unedited to DuckDB; every active `tables`
   entry is named for a type (the `versions` event log keeps its mode-definitional
   name).
3. `source.yaml` — domain-named state tables, `host` split by `origin` into two tables
   with two disjoint events sources, the decision kind as an event table carrying the
   `subject` / `subject` kind pair, the `bindings` junction with `join_index` — and
   `base.yaml` each export to DuckDB and CSV twice: CSV byte-identical, DuckDB
   content-identical.
4. `tools/qa/run_gates.sh --dataset … --config … --bundle … --expected-empty …` PASSes
   all five gates for both DuckDB datasets; the zero-row gate admits exactly the
   allowlisted tables (base's `engine__pairing`, with its reason).
5. A profile reads sensibly: per-table rows and null rates; the two host tables
   partition the hosts; every decision's `subject` renders the host's elected surface
   with its kind column the host label; base's `subject_key` is non-`NULL` on every
   decision row; each junction's `(owner, join_index)` is unique; the log's `id` runs
   `1..N`; no `create` changeset carries a `[null, null]` entry (host creates hold
   never-started state columns, so the rule is exercised); `updated_at` is never
   earlier than `created_at`; no `elected-key-duplicate` notice is emitted. The world
   declares no `presentation_id`, so only `record_index` relations are checked here;
   `subject_key` non-`NULL` and `(owner, join_index)` unique hold on any conformant
   emit (C17, C20), so they check forge's reshape, not the emit.
6. Each export's peak resident memory (`/usr/bin/time -v`) is reported with its widest
   table; at most 4 GB, or a finding for control (Decision 21).

## Configuration

### Source

```yaml
mode: source
keys: {host: record_index, account: record_index}
source:
  kind_labels: {engine__decision: security_event}
  tables:
    - name: managed_hosts
      kind: host
      where: {origin: listed}                 # origin id; domain-checked
      columns: [origin, prop__name, prop__zone]
    - name: fleet_hosts
      kind: host
      where: {origin: generated}
    - name: accounts
      kind: account
      rename: {prop__owner: owner_host_id}
    - name: security_events
      kind: engine__decision
      columns: [created_sim_time, prop__decision_type, prop__subject, ref_kind__subject]
      rename: {created_sim_time: occurred_at, prop__subject: host_id, ref_kind__subject: subject_type}
    - name: event_bindings
      membership: {kind: engine__decision, property: bindings}
      rename: {record_id: event_id, join_index: binding_order}
  events:
    name: versions
    sources:
      - {kind: host, where: {origin: listed}, item_type: managed_host}
      - {kind: host, where: {origin: generated}, item_type: fleet_host, ignore: [run__dispatch]}
      - {kind: account, where: {prop__account_type: service}}   # source column name on an events source
```

| Field | Change | Description |
|---|---|---|
| `tables[].where` / `events.sources[].where` keys | changed on events sources and membership units | A source column name of the subject kind's records table: a `constant` `prop__<p>`, `origin`, `origin_number`, or a `ref_kind__<p>` beside a `constant` sibling |
| `tables[].columns` | widened | Exactly the projected columns; may name `origin`, `origin_number`, `ref_kind__<p>`, and on a junction `join_index` |
| `tables[].rename` keys | widened | Also `origin`, `origin_number`, `ref_kind__<p>`, `join_index` |
| `tables[].descriptions` keys | widened | Follow the projected set, as today: a projected `origin`, `origin_number`, `ref_kind__<p>` or `join_index` may carry a description |
| `tables[].render` keys | unchanged | `origin`, `origin_number`, `ref_kind__<p>` and `join_index` are outside the render key domain: a projected one raises `RenderKeyResolves`, an unprojected one `SourceColumnUnresolved` (as today for any unprojected key) |
| `kind_labels` keys | clarified | Any kind of the emit (a type or an engine kind) |

### Base

```yaml
mode: base
base:
  exclude: [engine__pairing]                  # one list of kind names
  rename:
    - table: records__engine__decision
      name: decision
      columns: {ref_kind__subject: subject_kind, ref_index__subject: subject_key, origin: cause}
```

| Field | Type | Required | Description |
|---|---|---|---|
| `base.exclude` | `list[str]` | No | Kind names whose tables are not exported; non-empty, distinct when present |
| `base.rename[].columns` keys | — | — | Also `origin`, `origin_number`, `ref_kind__<p>`, and `ref_index__<p>` for an any-kind reference |
| `base.rename[].descriptions` keys | — | — | Keyed like `columns`, so the same new columns are admitted |

## Interface Contracts

### Config Models

```python
class BaseConfig(StrictBaseModel):
    """The base-mode section: presentation escape hatches plus an optional point-in-time slice."""

    exclude: list[str] | None = None
    """Kind names whose flat tables are not exported. Absent -> every kind."""
    rename: list[RenameEntry] | None = None
    render: list[BaseRenderDecl] | None = None
    slice_at: int | None = None
    declare_keys: bool | None = None
```

`BaseConfig.exclude` changes type. `ExcludeDecl` stays: it is `DimensionalConfig.exclude`'s
type, and dimensional's `exclude.kinds` / `exclude.tables` and their not-sourced checks
(`check_excluded_kind_not_sourced` / `check_excluded_table_not_sourced`, raising
`ExportError`) do not change. `SourceTableDecl.where` and `SourceEventSourceDecl.where`
keep their type (`dict[str, PredicateValue] | None`); their docstrings state the
source-column key form. `SourceConfig.kind_labels` keeps its type; its docstring
states "kind name (a type or an engine kind) -> domain label".

### Runtime Types

```python
@dataclass(frozen=True)
class SourceEdgeSurface:
    """One referencing source column's resolved target elections.

    `per_kind_surfaces` pairs each declared target of the column (the
    reference graph's answer: a fixed reference's one kind, an any-kind
    column's `references_kinds`, a member field's `member__<f>__kind`
    `references_kinds`, a junction owner's `record_kind`) with that kind's
    elected surface. `kind_column` (new) names the per-row kind column
    (`ref_kind__<p>` or `member__<f>__kind`) of every any-kind `prop__` and
    member id column, whatever its number of declared targets (one target
    included: a row naming another kind must still be told apart, § the
    undeclared-kind row); None for a fixed reference and the junction owner
    column. `rendered_type` is the rendered-type rule's verdict."""

    source_column: str
    per_kind_surfaces: "tuple[tuple[str, KeySurface], ...]"
    kind_column: str | None
    rendered_type: str


@dataclass(frozen=True)
class ReferenceKey:
    """One surviving base reference property's index-space edge.

    `target_kinds` replaces the single `target_kind`: the property's declared
    targets (one for a fixed reference; the `references_kinds` list, possibly
    empty, for an any-kind one). `kind_column` is `ref_kind__<p>` for an
    any-kind reference, None otherwise. `per_kind_surfaces` replaces the single
    `surface`: each target's elected surface, which the id-space value column
    renders per row. An empty `target_kinds` renders a typed NULL key.
    `value_column_shipped` is False only when `target_kinds` is non-empty and
    every target elects record_index (Decision 24)."""

    property_name: str
    target_kinds: tuple[str, ...]
    kind_column: str | None
    per_kind_surfaces: "tuple[tuple[str, KeySurface], ...]"
    value_column_shipped: bool
    rendered_type: str
```

### Functions — reader

```python
class Sidecar:
    def membership_tables(self, owner_kind: str) -> tuple["TableSpec", ...]:
        """Every membership table entry whose `record_kind` is `owner_kind`, in
        sidecar order, selected by entry fields, never by name.

        Args:
            owner_kind: A kind name (a type or an engine kind).

        Returns:
            The entries; empty when the kind owns no collection or is unknown.
        """

    def membership_table(self, owner_kind: str, property_name: str) -> "TableSpec":
        """The membership table entry for `(owner_kind, property_name)`.

        Args:
            owner_kind: The owning kind.
            property_name: The collection property (may contain `__`).

        Returns:
            The entry whose `category` is membership, `record_kind` is
            `owner_kind` and `property` is `property_name`.

        Raises:
            TableNotFoundError: No such entry.
        """


def membership_reference_fields(table: "TableSpec") -> tuple[str, ...]:
    """The reference fields of a membership table, in column order.

    A field `<f>` is a `member__<f>__kind` column carrying `references_kinds`
    whose `member__<f>__id` sibling is present.

    Args:
        table: A membership table entry.

    Returns:
        The field names `<f>`.
    """
```

### Functions — derivations

```python
def build_state_at_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    horizon_ns: int,
) -> str:
    """One row per record of `kind` created before `horizon_ns`, as of it.

    Columns: STATE_AT_COLUMNS, `presentation_id` when carried, then per
    selected property in sidecar order
    `prop__<p>` (codec VARCHAR) — followed, for an any-kind reference, by
    `ref_kind__<p>`: for a tracked one the as-of history value split at its
    first colon (kind before, id after; both NULL for a NULL value or one with
    no colon), for an untracked one the records pair verbatim.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        kind: The records kind.
        properties: Selected bare property names.
        horizon_ns: Exclusive horizon.

    Returns:
        A SELECT ordered (created_sim_time, record_id).

    Raises:
        TableNotFoundError: `records__<kind>` is not in the sidecar.
        ExportError: A selected property has no `prop__` column on the kind.
    """


def build_state_at_end_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
) -> str:
    """The structural end-of-tape entry point of state-at: no horizon
    predicate; the same columns, any-kind pair included, and order.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        kind: The records kind.
        properties: Selected bare property names.

    Returns:
        A SELECT ordered (created_sim_time, record_id).

    Raises:
        TableNotFoundError: `records__<kind>` is not in the sidecar.
        ExportError: A selected property has no `prop__` column on the kind.
    """


def resolve_stream_columns(
    sidecar: "Sidecar", kind: str, properties: frozenset[str]
) -> list[str]:
    """The one after-image column-order producer: `record_id`,
    `presentation_id` when carried, then per projected property in sidecar
    order `prop__<p>`, followed by `ref_kind__<p>` for an any-kind reference.

    Args:
        sidecar: The open emit's sidecar.
        kind: The records kind.
        properties: The projection scope, bare names.

    Returns:
        The ordered column names.

    Raises:
        ExportError: A property has no `prop__` column on the kind.
    """


RECORDED_TRAIL_COLUMNS: tuple[str, ...] = ("record_id", "recorded_trail")


def build_recorded_trail_at_sql(fork_path: str, kind: str, at_sim_time: int) -> str:
    """The recorded trail at an inclusive position T: per record created at or
    before T, greatest(created_sim_time, its latest `history` sim_time <= T,
    deactivated_at when <= T), grouped by record_id (each component the
    greatest over the record's rows), so one row per record_id even on a
    row-duplicated emit. A join relation with no ORDER BY. Reads
    `main."records__<kind>"` and `main."history"` schema-qualified (it is
    composed inside the truncated records presenter, under the shadow wrap).

    Args:
        fork_path: The sole branch.
        kind: The records kind.
        at_sim_time: Inclusive position T (ns).

    Returns:
        A SELECT of RECORDED_TRAIL_COLUMNS.
    """


def build_recorded_trail_end_sql(fork_path: str, kind: str) -> str:
    """The recorded trail at the tape's end: structural, no horizon predicate;
    one row per record_id, grouped as the horizoned entry point is.
    Reads `records__<kind>` and `history` by bare name, so composed under the
    truncated tape's shadow wrap it is the trail at the truncation.

    Args:
        fork_path: The sole branch.
        kind: The records kind.

    Returns:
        A SELECT of RECORDED_TRAIL_COLUMNS.
    """


def column_target_kinds(
    sidecar: "Sidecar", table_name: str, column_name: str
) -> tuple[str, ...] | None:
    """The declared targets of a referencing column, from sidecar attributes
    alone: `(references,)` for a fixed reference `prop__`; the
    `references_kinds` list for an any-kind `prop__`; for a membership
    `member__<f>__id`, its `member__<f>__kind` sibling's `references_kinds`.

    Args:
        sidecar: The open emit's sidecar.
        table_name: A records or membership table.
        column_name: A column of it.

    Returns:
        The kinds in declared order (possibly empty), or None when the column
        is not a referencing column.

    Raises:
        TableNotFoundError: The table is not in the sidecar.
    """
```

### Functions — shared exporter layer

```python
def declared_domain(
    sidecar: "Sidecar", kind: str, column: str
) -> tuple[str, ...] | None:
    """The declared closed domain of one column of `records__<kind>`.

    `origin`: the type's origin ids in position order (`("engine",)` for an
    engine kind). `ref_kind__<name>`: the sibling `prop__<name>`'s
    `references_kinds`. `prop__<p>`: `enum_domains[kind][p]`. Any other
    column: None. Reads the registries only, never rows. Moved from the
    dimensional mode; dimensional, source and streaming share it.

    Args:
        sidecar: The open emit's sidecar.
        kind: The records kind.
        column: The column's source name.

    Returns:
        The domain in declared order, or None when none is declared.
    """


def check_where_values_declared(
    sidecar: "Sidecar",
    entries: "tuple[WhereEntry, ...]",
    subject_kind: str,
    notice_sink: "NoticeSink",
    message: Callable[[str, str, bool], str],
) -> None:
    """Emit `predicate-value-outside-domain` per `where` element outside its
    column's declared domain (`declared_domain` over `entry.source_column`);
    a column with none is unchecked. Never an error.

    Args:
        sidecar: The open emit's sidecar.
        entries: The unit's resolved `where` entries.
        subject_kind: The subject kind.
        notice_sink: Receiver for the notices.
        message: Renders one notice from `(key, element, wholly_outside)`.
    """


@dataclass(frozen=True)
class ElectedKeyCounts:
    """The four counts of one composed identity relation."""

    rows: int
    distinct_record_ids: int
    distinct_values: int
    null_values: int

    @property
    def is_bijection(self) -> bool:
        """rows == distinct_record_ids == distinct_values and null_values == 0."""


def elected_key_counts(
    emit: "Emit",
    relation_sql: str,
    surface: Literal["record_index", "presentation_id"],
) -> ElectedKeyCounts:
    """The one aggregate query of the elected-key check, over a composed
    identity relation verbatim: a record-index or presentation-key relation
    projecting `(record_id, <surface>)`, never the `(record_id,
    elected_value)` translation relation (Decision 29). Lives in the
    mode-neutral election module beside `check_elected_key_unique`, which
    now raises `ElectedKeyDuplicate` from these counts when `is_bijection` is
    false, with its message unchanged.

    Args:
        emit: The open emit.
        relation_sql: The identity relation, already composed for the
            invocation's horizon (shadow-wrapped over the truncated tape
            under a windowed compile).
        surface: The elected surface; also the counted column's name.

    Returns:
        The four counts.

    Raises:
        RunDatabaseError: The aggregate fails to execute.
    """


def build_identity_translation_sql(
    sidecar: "Sidecar", fork_path: str, kind: str, surface: "KeySurface"
) -> str:
    """One kind's record_id -> elected-key lookup, one row per record_id on
    any emit (signature unchanged; Decision 33).

    Built from the identity relation alone: for `record_index` /
    `presentation_id`, the end-of-tape record-index / presentation-key
    relation grouped by record_id, `elected_value` the least key (MIN over
    the typed surface, NULLs ignored) cast to VARCHAR; for `record_id`, the
    distinct record ids of the kind's records spine. No longer joins the
    records spine row by row.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        kind: The target kind.
        surface: The kind's gated elected surface.

    Returns:
        A SELECT of `(record_id, elected_value)`, composable as a subquery.

    Raises:
        TableNotFoundError: `records__<kind>` is absent (propagated).
    """


def check_kind_declared(sidecar: "Sidecar", owner: str, kind: str) -> None:
    """Refuse a config population address naming no kind of the emit (a key of
    `types` or `engine_kinds`).

    Args:
        sidecar: The open emit's sidecar.
        owner: The declaring unit's message label.
        kind: The addressed kind.

    Raises:
        SourceTableKindUnknown: `kind` is in neither registry.
    """
```

`WhereEntry.source_column` is any records column of the subject kind the gate admits
(`prop__<p>`, `origin`, `origin_number`, `ref_kind__<p>`).

### Functions — source

```python
def build_source_plan(
    emit: "Emit",
    config: "ExportConfig",
    anchor: "EffectiveAnchor",
    election: "Election",
    notices: "NoticeSink",
) -> "SourcePlan":
    """Resolve the declared tables and event log against the open emit.

    Resolves each declaration to its kind (registries) or membership table
    (reader locator); classifies every column; resolves `columns` / `rename`
    including the opt-in identity labels and any-kind pairs; resolves each
    referencing column over its declared targets; gates and types `where`
    keys and emits domain notices; resolves audited sets with any-kind pair
    expansion; runs the disjointness, item-type, collision and reserved-name
    checks. Reads the sidecar only.

    Args:
        emit: The open emit.
        config: The export config (mode: source).
        anchor: The resolved wallclock anchor.
        election: The resolved key-election view.
        notices: Sink for omissions and domain notices.

    Returns:
        The resolved plan.

    Raises:
        SourceTableKindUnknown, SourceTableMembershipUnknown, SourceColumnUnresolved,
        SourceColumnNotAddressable, SourceSliceOnlyRead, SourceWhereColumnUnresolved,
        SourceWhereNotConstant, SourceWhereValueUncastable, SourceEventSourceOverlap,
        SourceUnclassifiedColumn, SourceKindLabelUnknown, SourceKindLabelCollision,
        SourceItemTypeCollision, SourceNameCollision, ElectionKindConflict,
        TemporalClassUnavailableError, PresentationKeysInvalidError: as their
            rules state (§ Validation Rules).
        ExportError: reserved output names; the single-branch guard.
    """


def export_source(
    emit: "Emit",
    config: "ExportConfig",
    out: "Path",
    fmt: Literal["csv", "duckdb"],
    anchor: "EffectiveAnchor | None",
    notice_sink: "NoticeSink",
    overlay: "ReadmeOverlay | None",
) -> "ExportReport":
    """Plan, compile, check, write (signature unchanged).

    After compiling and before any writer runs, checks the elected key once
    per (kind, surface) the compiled tables render with a non-record_id
    surface (`elected_key_counts` over the kind's end-of-tape identity
    relation, Decision 29), emitting one `elected-key-duplicate` notice per
    failing relation; the export proceeds either way. Order: plan notices,
    overlay validation, the elected-key notices, the
    `keys-not-declarable-csv` notice, then data.

    Args:
        emit: The open emit.
        config: The export config (mode: source).
        out: Output directory (csv) or file (duckdb).
        fmt: The writer.
        anchor: The resolved anchor; None is refused.
        notice_sink: Notice sink.
        overlay: The companion README overlay, or None.

    Returns:
        The export report (output table name -> row count, companion data).

    Raises:
        SourceAnchorRequired: No anchor resolved.
        ExportError: Any plan-time rule of build_source_plan.
    """


def generate_source_init_config(emit: "Emit", notice_sink: "NoticeSink") -> str:
    """A commented candidate `mode: source` config, a pure function of
    (emit, code version): the keys proposal; an active state table per type
    (name = the type), commented stubs for engine kinds and every junction
    with names left for the author; the `versions` events stub with an
    active source per type carrying a tracked column. Multi-origin and
    zero-row types are annotated. The active part plans and exports clean.

    Args:
        emit: The open emit.
        notice_sink: Sink for `slice-only-column-omitted` notices.

    Returns:
        The YAML text.

    Raises:
        PresentationKeysInvalidError: The presentation_keys block is incoherent.
        TemporalClassUnavailableError: A consulted column's temporal pair is
            unavailable (non-conformant emit).
    """
```

The windowed source compile keeps its signature; under it every referencing-column
and identity relation, the recorded trail, and the elected-key check compose over the truncated
tape at the end horizon. The check runs after every horizon compile of the invocation,
over the units `tables` selects (Decision 28), and its notices reach `notice_sink`.

### Functions — base

```python
def build_base_plan(
    sidecar: "Sidecar",
    config: "BaseConfig | None",
    notice_sink: "NoticeSink",
    *,
    election: "Election | None" = None,
    anchor: "EffectiveAnchor | None" = None,
) -> "BasePlan":
    """The time-agnostic base plan (signature unchanged): one flat table per
    non-excluded kind, in sidecar order, with `origin` / `origin_number`,
    any-kind pairs and one key per surviving reference over its declared
    targets.

    Args:
        sidecar: The open emit's sidecar.
        config: The base section, or None for a bare dump.
        notice_sink: Sink for `slice-only-column-omitted` notices.
        election: The resolved key-election view (None = every kind record_id).
        anchor: The resolved anchor, for the temporal-render anchor rule.

    Returns:
        The plan.

    Raises:
        BaseExcludeUnresolved: An `exclude` entry names no kind.
        BaseRenameUnresolved, BaseRenameSliceOnly, BaseNameCollision,
        RenderKeyResolves, DateParseSourceColumn, DecimalSourceIsDouble,
        InstantSourceIsBigint, JsonPrecisionSourceIsVarchar,
        TemporalRenderRequiresAnchor: as their rules state.
        ExportError: reserved output names. (The single-branch guard runs in
            base's engine, not here.)
    """


def build_base_render_sql(
    sidecar: "Sidecar",
    fork_path: str,
    spec: "BaseTableSpec",
    anchor: "EffectiveAnchor | None",
    horizon_ns: int | None,
) -> str:
    """One flat table at one horizon: state-at (any-kind pairs included), the
    origin relation for `origin` / `origin_number` (distinct per record_id),
    and the record-index
    relation per key — the self key, a fixed edge's target, and for an
    any-kind edge the relation of the kind each row names over the declared
    targets — all at the same horizon (None = end of tape).

    Signature unchanged.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        spec: The table spec.
        anchor: Wallclock anchor or None (raw ns).
        horizon_ns: Exclusive horizon, or None for the tape's end.

    Returns:
        A SELECT ordered (created_sim_time, record_id).
    """
```

`NOTICE_REFERENCE_KEY_TARGET_ABSENT` and `SourceHistoryTrackedRequired` are deleted.
The reader's `history_tracked_available` stays (dimensional still calls it); source's
two calls, in the plan and in `init`, go with `SourceHistoryTrackedRequired`.

## Validation Rules

### Parse-Time (Pydantic)

| Validator | Rejects |
|---|---|
| `BaseConfig.exclude_shape` | A present `exclude` that is empty, holds an empty string, or repeats a name |
| `BaseConfig.at_least_one_field` | Unchanged (an empty `base: {}`) |
| `SourceTableDecl.table_shape` / `SourceEventSourceDecl.source_shape` | Unchanged; a `where` key's form is a business rule, not a parse rule |

### Business Rules

| Rule | Checks | Error / notice |
|---|---|---|
| `SourceTableKindUnknown` | A declared `kind`, events source kind, or membership owner is a key of `types` or `engine_kinds` | `"{owner}: kind '{kind}' not in this emit"` |
| `SourceTableMembershipUnknown` | `membership: {kind, property}` resolves through the reader locator | `"{owner}: no membership table for ({kind}, {property})"` |
| `SourceWhereColumnUnresolved` | A `where` key is a records column of the subject kind and not an identity or lifecycle column other than `origin` / `origin_number` / `ref_kind__<p>` | `"{owner}: where key '{key}' is not a records column of kind '{kind}' that row selection can read"` |
| `SourceWhereNotConstant` | A `prop__<p>` key is `constant`; a `ref_kind__<p>` key's sibling is `constant` | by class, as before; a `ref_kind__` key names its sibling and the sibling's class |
| `SourceWhereValueUncastable` | Each element casts to the key column's declared type | unchanged |
| `predicate-value-outside-domain` (notice) | Each element inside the key's declared domain (§ Source: row selection) | unchanged wording, per element |
| `SourceColumnUnresolved` | `columns` / `rename` keys name the table's projectable set (now with `origin`, `origin_number`, `ref_kind__<p>`, `join_index`) | unchanged |
| `SourceSliceOnlyRead` | No `columns` / `rename` / `only` / `ignore` entry names a `slice_only` column or a `ref_kind__<p>` beside one | names the entry and both columns for a kind column |
| `SourceNameCollision` | Output names unique, `<p>_kind` included; a records source's changes keys unique after any-kind expansion | unchanged |
| `elected-key-duplicate` (notice, source only) | Before any write: every rendered `(kind, non-record_id surface)` identity relation (record-index or presentation-key, end of tape) has rows = distinct record ids = distinct values, no NULL value (`elected_key_counts`), once per invocation; a failure is reported, never refused, every table keeps the emit's rows and a record with more than one key renders its least in referencing columns (Decision 33); a windowed compile checks the selected units after every horizon compile; shaped playback's `state(T)` runs no check | the § Source: the elected-key uniqueness notice text: kind, surface, the four counts, the rendering tables and columns |
| `BaseExcludeUnresolved` | Every `exclude` entry is a records kind | `"exclude names '{name}', which base does not emit"` |
| `BaseRenameUnresolved` | `columns` keys name a column the kind's table carries, `origin`, `origin_number`, `ref_kind__<p>` and every surviving reference's `ref_index__<p>` included | unchanged |
| `BaseRenameSliceOnly` | No rename key names a `slice_only` column or its `ref_kind__` / `ref_index__` shadow | unchanged |
| Retired | `SourceHistoryTrackedRequired`; `reference-key-target-absent` | — |

## Abilities this doc removes

None (control rulings, 2026-12-02). The two candidates the first draft listed are
settled: source reports a corrupted elected key as a notice and still exports the
dirty dump (Decision 13), and `updated_at` is the recorded trail in every export
(Decision 12, control accepted option (a): the physical value exceeds the trail only
through writes to `slice_only` columns, which source omits, and the trail makes the
drained warehouse equal the one-shot export).

Proposal-only changes that remove no export ability: `init` no longer proposes engine
kinds or junctions active (Decision 20). Consumer-visible changes that remove nothing:
create and join changesets drop `[null, null]` entries (Decision 11); a member field's
column type follows its declared targets (Decision 4); `where` keys on events sources
and membership units take source column names (Decision 9); `base.exclude` is one list
(Decision 19); an any-kind reference gains its kind column in both modes (Decision 5,
§ Base).

## Forward constraints introduced

- **Streaming receives the any-kind pair from row-state-events.** Decision 3 makes the
  fold carry `ref_kind__<name>` after an any-kind `prop__<name>` and corrects a tracked
  one's id text; the one after-image column-order producer lists the kind column, so
  streaming's after-image keying and value schema carry it for an any-kind property
  until streaming decides its presentation. Until then streaming's output-name
  resolution skips the fold's `ref_kind__` columns (Decision 25), so a stream publishes
  the id alone, as today. Whether a stream publishes the kind column, projects it away,
  or presents the pair some other way is the streaming port's decision (control
  ruling). *Retirement trigger:* the streaming port's fold.
- **Playback receives the any-kind pair from both folds.** Playback's record-state table
  is the state-at relation, so it carries `ref_kind__<name>` after an any-kind
  `prop__<name>`. Its event after-image keeps selected `prop__` columns only, so it
  carries the corrected id without its kind. How playback presents the pair (and
  whether its after-image gains the kind) is the playback port's decision, and so is
  whether shaped playback's `state(T)` over a source shape runs the elected-key check
  (Decision 31: today it does not; `window()` does, through the windowed compile).
  *Retirement trigger:* the playback port's fold.
- **Streaming locates membership tables by name.** Streaming's routing
  (`exporters/streaming/routing.py`) finds a collection as `membership__<owner>__<prop>`.
  This doc gives the reader its entry-field locator (`Sidecar.membership_table`) and
  moves source and dimensional onto it; the streaming port moves streaming's routing
  onto it, so no mode reads a membership table's owner or property from its name.
  *Retirement trigger:* the streaming port's fold.
- **Identity columns stay outside corruption.** Base's origin relation and the
  record-index relation collapse a duplicated row by `DISTINCT` over identity columns
  (Decision 30), which holds only while no corrupter operation rewrites `origin` or
  `origin_number` on one copy of a row. Today none does: the cell operations' column
  classes are `prop__` / `elem__` / `member__` (plus `presentation_id`,
  `deactivated_at` and `left_sim_time` for `null_cells`), and the corrupters doc's
  identity column list and the reader's records-column classes already include
  `origin` and `origin_number`. But invariant 26 (`corrupters.md`) names only
  `record_index` and `ref_index__`; the corrupter port states it over every identity
  column the contract lists. *Retirement trigger:* the corrupter port's
  fold.

## Notes for this doc's fold

- The incremental doc (§ horizon economy: "the source plan-time uniqueness guard runs
  against the physical tape …") and the playback doc (shaped playback's data guards:
  "a source plan's data-dependent rules") describe a source uniqueness guard that has
  never existed. At the fold they are rewritten to this doc's rule: source's elected-key
  check runs in `export_source` and the windowed compile and reports by notice, so a
  source shape has no data-level refusal (control ruling).

## Claims

Every rule above that a test can decide.

**Folds (§ Any-kind references in the folds)**

1. State-at (horizoned and end-of-tape) carries `ref_kind__<p>` immediately after `prop__<p>` for every selected any-kind property, and no kind column for a fixed reference.
2. For a tracked any-kind property, state-at's `prop__<p>` is the as-of history value's text after its first colon and `ref_kind__<p>` the text before; on the spanning fixture `engine__queue` q02 reads (`o03`, `order`) at horizon 40 and (`k02`, `customer`) at the tape's end.
3. A `NULL` as-of value (spanning q01's `head`) and a history value with no colon (a builder emit whose `head` history row holds `o03`) each give `NULL` in both columns of the pair.
4. For a constant any-kind property, state-at carries the records `prop__<p>` and `ref_kind__<p>` verbatim at every horizon.
5. Row-state-events carries the pair in every `c` / `u` after-image with the same split, and `NULL` in both on a `d` row: on the spanning fixture q02's `u` at 20 carries (`o03`, `order`) and its `u` at 60 (`k02`, `customer`), and no q02 row carries `<kind>:<id>` text.
6. `resolve_stream_columns` lists `ref_kind__<p>` after `prop__<p>` for an any-kind property, and the row-state-events fold's SELECT columns equal `fold_row_column_names` (the fixed prefix, then that list after `record_id`).
7. The recorded trail's end-of-tape entry point equals greatest(created, last history instant, deactivated_at) per record; composed over the truncated tape at T it equals the horizoned entry point at T and the truncated records relation's `last_mutation_sim_time`; the truncated records presenter composes the horizoned entry point under the shadow wrap without a relation cycle (it reads the physical tables).
8. A kind stream over spanning `engine__queue` publishes `head` as the id alone (`o03`, then `k02`) and no payload key derived from `ref_kind__head`, in JSONL and in the Debezium value schema (Decision 25).

**Declared targets (§ Referencing columns resolve over declared targets)**

9. `column_target_kinds` returns `(references,)` for a fixed reference, the `references_kinds` list (empty included) for an any-kind one, the `member__<f>__kind` list for a member id column, and None for a non-referencing column, reading no data.
10. A junction member column whose declared targets elect one surface type renders that type; mixed surface types render `VARCHAR` with `record_index` digit-rendered.
11. A referencing column with no declared target renders `VARCHAR`, each value verbatim (`NULL` on a conformant emit).
12. A row naming a kind outside the declared targets renders its id verbatim when the column is `VARCHAR` and `NULL` when the column's plan-fixed type cannot hold it, and does not error.
13. The event log's `item_id` follows the same rendered-type rule.

**Source columns (§ Source: presenting the contract-added columns)**

14. Absent `columns`, a state table projects no `origin` or `origin_number`; `columns: [origin, origin_number]` projects both verbatim, in records order.
15. An any-kind reference projects as `<p>` then `<p>_kind` by default; `<p>` renders the per-row target's elected surface; `<p>_kind` renders through `kind_labels`.
16. `<p>` and `<p>_kind` select and rename independently (keys `prop__<p>`, `ref_kind__<p>`); omitting `<p>_kind` is legal.
17. A `columns` / `rename` entry naming `ref_kind__<p>` beside a `slice_only` sibling raises `SourceSliceOnlyRead`; a `slice_only` any-kind property is omitted with its kind column under one notice.
18. `fork_path`, `ref_index__<p>` and an unelected `record_index` in `columns` raise `SourceColumnNotAddressable`.
19. Engine-written columns project under their property names (`state__<L>`, `run__<L>`, `capacity__units`), typed as declared; `entered__<L>` (`slice_only`) is omitted with a notice.
20. A junction projects `join_index` as `BIGINT` under `join_index`; it is selectable, omittable and renameable; a `render` key naming a projected `join_index` raises `RenderKeyResolves`.
21. A junction is ordered by owner `record_id` then `join_index`, compared as a number: on a builder emit whose owner has eleven members joining at one instant (`join_index` 0–10), the member at `join_index` 2 comes out before the one at 10, which the old `VARCHAR` tie-break inverts; on the spanning fixture r01's holders come out o02 then o01, against element order (an illustration only: today's tie-break, which sorts `join_index` before `elem__claim`, gives the same order).
22. The event log audits no `join_index`.

**Source row selection (§ Source: row selection)**

23. `where: {origin: listed}` on a state table selects exactly the listed rows; the same key on an events source and on a junction (over the owner) selects the same records.
24. `where` on `origin_number` and on `ref_kind__<p>` beside a constant sibling are accepted and select by value.
25. `where` on a `tracked` `prop__`, and on `ref_kind__<p>` beside a tracked sibling, raises `SourceWhereNotConstant`, the latter naming both columns.
26. `where` on a bare property name, an `elem__` field, `record_id`, `created_sim_time` or `active` raises `SourceWhereColumnUnresolved`.
27. Two events sources of one kind split by `origin: listed` / `origin: generated` are disjoint; two sharing an origin value raise `SourceEventSourceOverlap`.
28. An `origin` element outside the type's origin ids draws one `predicate-value-outside-domain` notice in source's wording; on an engine kind every element other than `engine` does.
29. A `ref_kind__<p>` element outside `references_kinds` draws the notice; an empty `references_kinds` makes every element outside.
30. A constant `prop__<p>` element outside its `enum_domains` entry draws the notice; a constant property with no entry is unchecked.
31. A partly-outside list draws the weaker wording per outside element; a declared value no row holds draws nothing; no domain notice changes output or exit code.
32. Dimensional's and source's domain checks call one `declared_domain`; dimensional's domain-notice tests pass unchanged.

**Source event log (§ Source: the event log)**

33. An audited any-kind property expands to `<p>` then `<p>_kind`, each `[old, new]`; a tracked one's halves are split ids and kinds, never `<kind>:<id>` text.
34. A source `rename` of an any-kind property renames both entries; `only` / `ignore` address the bare name.
35. An `update` whose any-kind value changes kind but keeps its id text carries both `<p>` and `<p>_kind`; an update that changes neither half carries neither (Decision 27).
36. A `create` carries no entry whose new value is `NULL`; a never-started lifecycle's `state__<L>` first appears as `[null, <first state>]` on the update at its start.
37. A membership join omits `NULL` fields; a leave omits fields whose old value is `NULL`.
38. A `create` whose audited values are all `NULL` emits with `changes = {}`; the deactivation changeset is unchanged.
39. Dropping null entries changes neither the event set nor `id` numbering (same `id`s with and without a null-valued audited property).

**`updated_at` (§ Source: updated_at is the recorded trail)**

40. On a record whose `slice_only` write advanced `last_mutation_sim_time` past its last history instant, the full export's `updated_at` is the recorded trail, not the physical value.
41. The windowed compile's `updated_at` at the final window equals the full export's on every record.
42. Both recorded-trail entry points return one row per `record_id` on an emit with a duplicated records row; a source state table over that emit carries the duplicated record exactly as many times as the emit's rows do (Decision 30).

**Elected-key notice (§ Source: the elected-key uniqueness notice)**

43. With `presentation_id` elected and one value shared by two records of the kind, `export_source` emits one `elected-key-duplicate` notice naming the kind, the surface, the rendering table and column, and the four counts; it exits successfully and writes both rows.
44. A duplicated record row whose elected values differ, and a `NULL` elected value, each draw the notice; on the spanning fixture with elections and no defect, no `elected-key-duplicate` notice is emitted.
45. The check covers a kind reached only as a referencing column's target (not a declared table) and the event log's `item_id` kind; a kind under `record_id` is not checked (a duplicated row of such a kind draws no notice); `build_source_query_specs` runs no check.
46. A windowed compile runs the check at its end horizon, after every horizon compile's plan notices; a windowed invocation that selects the event log (two horizon compiles) emits each failing relation's notice exactly once, and two invocations emit it once each; with several failing relations the notices come in `(kind, surface)` order before any table is written.
47. Under a `tables` selection the check covers only relations the selected units render, and each notice names only selected tables.
48. The notice text follows § Source: the elected-key uniqueness notice; base, dimensional and streaming still raise `ElectedKeyDuplicate` with its message unchanged, from the same `elected_key_counts`.
49. The check counts the kind's end-of-tape record-index or presentation-key relation: a kind rendered both as a state table's identity and through a referencing column draws one notice, not two, and the counts equal those `check_elected_key_unique` reports over the same relation (Decision 29).
50. When the event log renders a failing kind, the notice's rendering list ends with `<log>.item_id` and/or `<log>.changes`, the latter once (Decision 32).
51. Shaped playback's `window()` over a source shape emits the notice; its `state(T)` emits none (Decision 31).
52. Lookup one row per record (Decision 33): on the spanning fixture with `keys: {customer: record_index}` and one exact extra copy of customer k01's records row, `build_identity_translation_sql` for `customer` returns one row per `record_id`, a source `orders` state table keeps the emit's 3 rows, an events source over `order` keeps the clean emit's event count, and `customers` carries k01 twice, as the emit does.
53. Conflicting-key record (Decision 33): when that copy's `record_index` is 7 (k01's rows carry 0 and 7), the notice fires with `rows=3, distinct record_id=2, distinct record_index=3, NULL record_index=0` and ends with the least-key sentence; `customers` keeps the emit's 3 rows, k01's two rows showing 0 and 7; `orders` keeps 3 rows and every order referencing k01 shows 0.

**Empty kinds and lifecycles (§ Never-started lifecycles and empty kinds)**

54. A state table, junction and events source over a zero-row engine kind emit empty tables and no events; base emits its flat table empty.
55. A never-started lifecycle's record shows `state__<L>` `NULL` and `run__<L>` `0` in source's state table and in base's table.

**Base (§ Base)**

56. Every base table carries `origin` then `origin_number` immediately after `deactivated_at` (after `presentation_id` when carried), equal to the records values at every horizon at which the row exists.
57. On an emit with a duplicated records row, base's table carries that record exactly as many times as state-at does; the origin join adds no rows (Decision 30).
58. An any-kind reference ships `prop__<p>`, `ref_kind__<p>`, `<p>_key` in that order; the key is the `record_index` of the record of the row's named kind.
59. Under `slice_at` before a target's creation the any-kind key is `NULL` and the id stays; a tracked any-kind reference's pair and key reflect the as-of value (spanning `engine__queue.head`).
60. An any-kind reference with empty `references_kinds` ships a typed `NULL` `BIGINT` key.
61. A row whose kind column names an undeclared kind has a `NULL` key and keeps its id when the column is `VARCHAR`; under a non-`VARCHAR` column its value is `NULL`.
62. An any-kind edge's `prop__<p>` follows the per-row target's election under the rendered-type rule; the key column is unaffected by the election.
63. When every declared target of an any-kind reference elects `record_index`, `prop__<p>` is dropped and `ref_kind__<p>` and `<p>_key` ship; when the targets' surface types differ, `prop__<p>` ships `VARCHAR` with `record_index` rows digit-rendered; an excluded target kind still resolves the key (Decision 24).
64. Key resolution preserves the state-at row count for any-kind edges.
65. `rename` accepts `origin`, `origin_number`, `ref_kind__<p>` and an any-kind `ref_index__<p>`; a `slice_only` any-kind property's `ref_kind__` / `ref_index__` in `rename` raises `BaseRenameSliceOnly`.
66. `exclude: [engine__pairing]` drops that table; an entry naming no kind raises `BaseExcludeUnresolved`; an `exclude` mapping or empty list is refused at parse; dimensional's `exclude: {kinds, tables}` parses and behaves as before.
67. No base code path emits `reference-key-target-absent`; no source code path raises `SourceHistoryTrackedRequired`.

**Reader and locator (§ Affected Subsystems)**

68. `Sidecar.membership_table` finds a table by `record_kind` and `property` (a property containing `__` included) and raises `TableNotFoundError` for an absent pair; `membership_tables` lists a kind's collections in sidecar order.
69. Source's `membership:` declaration and dimensional's membership edges resolve through the same accessor; dimensional's locator tests pass unchanged.

**`init` (§ `init --mode source`)**

70. `init --mode source` proposes one active state table per type named for the type, in type-name order, and every engine kind and junction commented with no name.
71. A multi-origin type's stub carries a comment listing its origin ids; a zero-row type's stub says it has no rows.
72. The `versions` stub has one active source per type with a tracked column; engine kinds, types without one, and membership sources are commented.
73. `init` output is a pure function of the emit: two runs are byte-identical.
74. The active proposal, unedited, plans and exports clean on the spanning fixture (DuckDB and CSV).

**Determinism**

75. Two exports of one config (source and base, full and windowed) are byte-identical as CSV and content-identical as DuckDB, with identical notice sequences.

**Ledger (§ Tests and the port ledger)**

76. The `source` and `base` areas of `tests/port_ledger.yaml` are empty, the state-at, state-at end-of-tape and row-state-events entries of the `derivations` area are gone (rebuilt on the builder), and the strict ledger run passes; no source or base test builds an emit except through `write_emit`.

**Real-emit check (§ Real-emit check)**

77. On security-logs' published emit at composite `d03cd379`: `validate` passes; `init --mode source` exports unedited; `source.yaml` and `base.yaml` export deterministically (CSV byte, DuckDB content); the five QA gates pass with the committed allowlist; the profile outcomes of § Real-emit check item 5 hold (no `elected-key-duplicate` notice among them); each export's peak memory is reported and at most 4 GB or raised to control.

**QA gates (§ Affected Subsystems → QA gates)**

78. The trace gate accepts a base config with `exclude: [<kind>]` and traces no table of that kind; it traces base's `origin`, `origin_number` and `ref_kind__<p>` verbatim, a tracked one's past kind (spanning q02's `order` under `slice_at` 40) included; it skips an any-kind reference column some declared target of which elects a non-`record_id` surface, and traces one whose targets all keep `record_id` against the records column.
79. `tools/qa/run_gates.sh` passes all five gates on a DuckDB base export of the spanning fixture (its zero-row engine kind allowlisted) and on a DuckDB source export of it (`init`'s proposal and a config splitting a type by `origin` with an any-kind pair and a junction).
