---
status: draft
---

# Dimensional over declared record types

The dimensional exporter ported to the vendored contract's declared record types:
reference edges that follow every reference the emit declares (any-kind references
included), foreign keys that close over the rows of the dimension they point at,
membership facts keyed on join order, predicate values checked against the declared
domains, the contract-added columns given a settled presentation, type-2 tables
versioned only on the tracked columns they output, and an `init` that
proposes from the type, lifecycle, origin and engine-kind registries. The tests of
the mode are rebuilt over the declaration fixture builder, which empties the
`dimensional` area of the port ledger.

---

## Problem

The reader now answers from the `types`, `lifecycles` and `engine_kinds` registries
and the four-kind vocabulary is gone from the mode's code, but the mode still reads
the emit the way it did when every reference was fixed, every membership row was
identified by its element values, and a kind's sub-types split it. Five things are
wrong or missing.

**1. A foreign key into a filtered dimension dangles.** Splitting one type into
several tables is a records `filter` on any column (the only way left, now that
sub-types are gone). The edge into such a dimension resolves over the whole type, so
a fact whose target falls outside the filter renders a key the dimension does not
carry, against Principle #4:

```yaml
- name: dim_staff_courier
  role: dim
  scd: type1
  source: {grain: records, kind: courier, filter: {origin: listed}}
  key: [courier_key]
  columns:
    - {name: courier_key, from: record_index}
- name: fact_order
  role: fact
  source: {grain: records, kind: order}
  key: [order_id]
  columns:
    - {name: order_id, from: record_id}
    - {name: courier_key, fk: {to: dim_staff_courier, via: reference}}
    # an order carried by an agency courier gets that courier's record_index,
    # which dim_staff_courier does not hold
```

The only closure the mode had restricted the edge's identity relation to a sub-type
filter's population; it covered only sub-typed kinds and was deleted with them.

**2. Any-kind references are not edges.** The reference graph is built from fixed
`references` annotations only. An engine kind's any-kind reference — the subject of
an `engine__decision`, the target of a pairing, the record an occurrence covers —
carries `references_kinds` and a per-row `ref_kind__<name>` instead, so the
pathfinder cannot see it. A decision fact cannot reach the dimension of the record it
decided about: an `fk` from an `engine__decision` table to the subject's dimension is
refused by `ReferencePathResolvable` because no path exists.

**3. Membership rows are identified by their element values.** The membership
grain orders rows by `record_id`, `joined_sim_time`, then every `elem__` column (a
reference field's `member__<f>__kind` / `member__<f>__id` are not in the order, so two
rows of one owner joining at one instant with equal `elem__` values tie), and has no
stable identity a key can name. The contract now numbers each owning
record's rows densely in join order (`join_index`), the same at every slice, and
names `(fork_path, record_id, join_index)` the row key.

**4. Predicate values are checked against the wrong thing.** A records `filter`
value missing from `enum_domains` raises a `discriminator-value-unobserved` notice
that says the value was not *observed*. The registry is declared intent, fixed for
the run, and a value outside it can appear in no row (C16). The notice's premise and
its wording are both wrong, the domain of `origin` (the type's origin ids) is not
consulted, and a `history_point` `value` on a lifecycle state is not checked at all.

**5. `init` proposes the old shape.** It names an engine kind's stub
`fact_engine__decision` — the base layer's vocabulary in an export table name; offers
FK candidates only on fact stubs and only for fixed references, each named for its
target kind; offers membership candidates for every `elem__` column instead of the
reference fields; proposes no columns beyond the key for a type-1 dimension or a
fact; and has nothing to say about a
type's lifecycles or origins, which the registries now declare.

Two forward constraints recorded against this mode bind the port: the filtered-dim
dangling reference (item 1), and the contract-added columns (`origin`,
`origin_number`, `ref_kind__<name>`, `join_index`, the engine-written lifecycle,
capacity, booking and parent-link columns) reaching tables only through the mode's
existing dispatch, with their presentation undecided.

## Solution

Keep the engine — it already composes relations over generic kinds and needs no
redesign of its compile — and redesign the five surfaces that still read the old
shape, each from what the contract declares. Reference edges become `(column, kind)`
hops built from `references` and `references_kinds`, so an any-kind reference is one
edge per declared target kind, joined on its `ref_kind__` value. Every FK resolves
over the **population** of the dimension it names: the record ids that dimension's
grain relation holds, so a target outside a filter resolves to `NULL`, never to a key
the dimension lacks. The membership grain's identity is `(record_id, join_index)`.
Predicate values are checked against the declared domain (`enum_domains`, and a
type's origin ids for `origin`). `init` proposes one active stub per type, a
journey fact per lifecycle, and a commented stub per engine kind whose name the
author supplies; candidates follow the target's declared role.

```
registries (types · lifecycles · engine_kinds · enum_domains)  ─▶ init proposal
sidecar columns (references · references_kinds · ref_kind__)   ─▶ reference graph of (column, kind) hops
                                                                     │
config table ─▶ grain relation ─▶ population (distinct record_id) ──┐│
                                                                    ▼▼
fact row ─▶ edge resolves target record_id ─▶ admitted iff in destination population ─▶ elected surface
```

**Decision 1 (Checkpoint 1: direction).** The port is a redesign of the five
surfaces above plus a settled presentation of every contract-added column, not a
rewrite of the compile. Reason: after the reader port the compile speaks only kinds,
properties and composed relations; what still encodes the old world is the reference
graph, FK closure, membership identity, domain checking and `init`. Rewriting the
compile would move nothing the contract changed.

## Affected Subsystems

- **Dimensional exporter — foreign keys.** Every FK form (reference, membership on a
  records or history grain, membership on a membership grain, point-in-time
  membership) admits a resolved target only when it lies in the destination
  dimension's population; otherwise the column is `NULL`. The narrowing is applied
  to the resolved `record_id`, before the elected identity surface is projected, so
  `record_index` and `presentation_id` edges close the same way. The elected-key
  guard is unchanged (Decision 22).
- **Dimensional exporter — reference edges and `lookup`.** `via: reference` FKs and
  `lookup` columns traverse any-kind references. The `path` hint (and `lookup.path`,
  and the point-in-time `member_path`) accepts an object entry `{column, kind}` that
  names which declared target an any-kind hop takes.
- **Dimensional exporter — membership.** Membership tables are found by their
  sidecar entry's `record_kind` and `property`, never by matching a table-name prefix;
  a membership grain's own source table is located the same way.
  A membership edge's member kind (the destination kind, or for the point-in-time
  form the `member_path`'s terminal kind) is checked against the `references_kinds`
  declared on `member__<f>__kind`, statically. The membership grain is ordered and
  identified by `(record_id, join_index)`.
- **Dimensional exporter — domain notice.** `discriminator-value-unobserved` is
  replaced by `predicate-value-outside-domain`, grounded on the declared domain,
  covering `origin`, `ref_kind__<name>` and the `history_point` `value`. It stays a
  notice. The source plan and the streaming eager pass, which emit the same code
  through the selection spine, emit the new code too (Decision 18).
- **Dimensional exporter — SCD-2 surface.** A tracked any-kind reference read per
  version presents the id portion of its history value; a `ref_index__` or
  `ref_kind__` column whose sibling property is tracked is refused on a type-2 table
  (`Scd2TrackedSiblingRefused`). A type-2 table's version boundaries are the change
  instants of the tracked columns it projects, not of every tracked column of its
  kind; a version whose projected values equal the one before merges into it; a
  type-2 table projecting no tracked column is refused (§ SCD-2 version boundaries).
- **Dimensional exporter — windowing reading.** `ref_kind__<name>` and
  `ref_index__<name>` follow their sibling property's class (a `slice_only` sibling
  refuses them); an FK into a narrowed
  population varies unless that population is fixed at creation. `KeyColumnsStable`
  and the delivery classifier read the change through the one variance reading.
- **Derivations — truncated tape.** The truncated records relation, which every
  horizon of a windowed compile (and a shaped playback ask) reads in place of each
  records table, carries any-kind references: it projects `ref_kind__<name>`,
  re-derives an any-kind `ref_index__<name>` by the row's kind, and splits a tracked
  any-kind history value (§ Any-kind references on the truncated tape). This retires
  `derivations.md`'s forward constraint "Any-kind references on the truncated tape"
  (which also names the pathfinder's any-kind edges, Decision 2) at this port's fold.
- **Dimensional `init`.** The proposal engine is rebuilt from the registries (§
  `init` proposal).
- **Config grammar.** `FkClause.path`, `FkClause.member_path` and the `lookup` `path`
  accept `str | PathHop` entries. Nothing else in the grammar changes.
- **Derivations — reference resolution.** The reference graph is a graph of
  `ReferenceHop`s (column, target kind, kind column), built from `references` and
  `references_kinds`; path finding, hint resolution and the reference-path relation
  take hops. The dimensional mode is this resident's only consumer, so the change is
  this port's.
- **Notices registry.** One code retired (`discriminator-value-unobserved`), one added
  (`predicate-value-outside-domain`), emitted by dimensional validation, the source
  plan and the streaming eager pass.
- **QA gates.** The refs and trace gates lose their per-sub-type election branches
  (the grammar they mirrored is gone); the trace gate's history domain for a tracked
  any-kind reference compares the id portion (the text after the first `:` of the
  history value; the records half of the domain and a history grain's verbatim
  `value` are unchanged). The trace gate already reads the bundle's `base.json`
  beside `run.duckdb` on its base- and source-mode paths (for reference targets and
  the anchor); it now reads it on every path, recognising such a reference by the
  `prop__<name>` entry's `references_kinds`, as the contract says a reader builds
  its references, and its tracking by that entry's `history_tracked`. The five
  gates then run on a
  dimensional dataset exported from an emit of the vendored contract.
- **Test fixtures and the port ledger.** The mode's tests are rebuilt over the
  declaration fixture builder; a spanning dimensional fixture adds a booking-capacity
  type, which carries the conformance test of C12's `engine_written` clause on
  booking membership tables that the conformance sprint left without input.

## What Doesn't Change

- The compile: two-tier model, grain set (`records`, `history_point`,
  `history_interval`, `membership`), column modes, SCD-2 reconstruction (save the
  set of tracked columns its boundaries read, § SCD-2 version boundaries),
  representation step, anchor and temporal elections, value elections, supplements,
  the date dimension, writers, companion artifacts, determinism and ordering rules
  outside the membership grain.
- Role and grain stay author-declared; the export path never reads the declared role.
- Key election: the `keys` block, `target_key`, inheritance, the dim-key agreement
  check, the `ElectedKeyDuplicate` guard (Decision 22).
- `lookup`'s temporal-safety gate (`constant` along the whole path) and its refusal on
  type-2 tables.
- The slice-only posture: `entered__<L>`, `capacity__retiring` and the untracked
  booking columns stay refused wherever a config reads them, by their declared class.
- History grains project `history.value` verbatim. For a tracked any-kind reference
  that is the contract's `<kind>:<id>` history form, on both history grains alike.
- `copies` on an origin entry is not read: the copied values are already in their
  columns. `ids_of_kind_in` (`elem__eligible`) is not resolved: the column projects
  its text verbatim, as any element field does.
- Trunk-only. The single-branch guard and its message are unchanged.
- Other modes, corrupters, playback and the incremental driver's own contracts, save
  the notice code source and streaming share with this mode (Decision 18). Source
  and streaming keep their own predicate coverage (`where` keys with an
  `enum_domains` entry); extending it is their ports'. The incremental driver and the
  shaped playback head compile this mode, so they inherit its FK closure, membership
  identity and the truncated tape's any-kind carriage through the compile; their own
  ledgered tests stay with their ports.
- Section 7 items stay there: refusing a value outside a declared domain, a NULL or
  negation predicate, and several tables from one type in the other modes.

## Semantics

### Reference edges

The reference graph is built from the sidecar alone, never from the data. Each
records column `prop__<name>` that declares a target contributes hops:

| Column declares | Hops it contributes | Join of one hop from row `a` to `records__<k>` row `t` |
|---|---|---|
| `references: k` (an author reference, a parent link, or a fixed reference to an engine kind) | one hop to `k` | `t.record_id = a.prop__<name>` |
| `references_kind_column: ref_kind__<name>`, `references_kinds: [k1, k2, …]` | one hop to each `ki` | `t.record_id = a.prop__<name>` and `a.ref_kind__<name> = 'ki'` |
| `references_kinds: []` | none | — |
| neither | none | — |

Every hop joins on `record_id` within one records table, so a path stays fan-out
free: an anchor resolves to at most one target. A row whose any-kind column names a
different kind than the hop's resolves `NULL` on that hop, as a membership edge's row
of another member kind does.

Path finding enumerates non-cyclic hop sequences (a kind is visited at most once per
path) from the anchor kind to the destination kind. Two paths differ when any hop
differs in column or in kind.

| Condition | Result |
|---|---|
| Anchor kind equals destination kind | the zero-hop path |
| Exactly one path, no hint | that path |
| Several paths, no hint | `ReferencePathResolvable` refuses, naming the candidates |
| No path | `ReferencePathResolvable` refuses |
| A hint is given | the hint's path, validated hop by hop (below); search is not run |

A hint entry is a column name or a `PathHop` object `{column, kind}`:

| Hint entry | On a fixed reference column | On an any-kind reference column |
|---|---|---|
| `prop__<name>` (string) | the hop to its `references` | accepted only as the **last** entry of an `fk via: reference` `path` or a `lookup` `path`; the hop's kind is the destination kind (the dim's source kind, or `to`), which must be in `references_kinds` |
| `{column: prop__<name>, kind: k}` | refused: a fixed reference has one target and one spelling | the hop to `k`; `k` must be in `references_kinds` |
| a string any-kind entry that is not last, or any string any-kind entry in a `member_path` | — | refused: the hop's kind is not determined; use the object form |
| a column that is not a reference on the current kind | refused | refused |

**Decision 2: any-kind references are edges, in this port.** The contract declares
every target an any-kind column can name (`references_kinds`) and the per-row kind
(`ref_kind__<name>`), so the edge is decidable from the sidecar and joins exactly like
a membership edge narrowed by member kind. The plan placed the reference pathfinder
with the derivations doc, but the dimensional mode is its only consumer and the
payoff slice needs an engine-kind fact joined to its subject's dimension; carrying it
here keeps this doc standalone.

The slice-only hop check, `lookup`'s constancy gate and the windowing reading
advance along a path by each hop's target kind. A hop's `ref_kind__` column is an
identity column that changes only with its sibling, so the class read for a hop is
the `prop__` column's.

### Foreign keys close over the destination population

The **population** of a declared table is the set of `record_id`s its grain relation
holds, read through the same composed relations as the table itself. It reads base
tables by their names, as every compiled read does, so under a truncated-tape
compile the compile's name-shadowing wrap substitutes the truncated relations into
it exactly as into the table:

| Destination grain | Population |
|---|---|
| `records`, no `filter` | every record of the kind — the whole records table |
| `records` with `filter` (any `scd`) | the record ids the filtered records relation selects |
| `history_point` | the distinct `record_id`s of the filtered history relation (`kind`, `property`, `value`) |
| `history_interval` | the distinct `record_id`s with a history row for the grain's property |
| `membership` | the distinct owner `record_id`s of the membership relation under `source.where` |

| Condition | FK value |
|---|---|
| The edge resolves no target (NULL reference, no binding, kind mismatch on a hop) | `NULL` |
| The edge resolves a target in the destination's population | the target's elected surface (`record_id`, `record_index` or `presentation_id`) |
| The edge resolves a target outside the destination's population | `NULL` |
| The destination is an unfiltered `records` grain | no narrowing is composed: the population is the whole kind, so the edge is unchanged |

The rule holds for every FK form: `via: reference`, `via: membership` on a records or
history grain, `via: membership` on a membership grain (the binding's member), and
the point-in-time `as_of` form (the resolved owner). It is applied to the resolved
`record_id`, before the elected surface is projected. A filtered records grain's
population is the slice state, so an edge closes over the rows the dimension
actually holds. Two dimensions over one type with different filters each close their
own edges.

**Invariant introduced.** On every table of every dimensional export — full,
windowed, or a shaped playback ask — every non-`NULL` FK value equals the value of
the elected-surface key column (the dimension's `key` column projecting `record_id`,
`record_index` or `presentation_id`) on at least one row of its destination
dimension at the same horizon; on a type-2 or history-grain dimension several rows
carry it. This is Principle #4 for the mode, now with no exception for filtered
dimensions.

**Decision 22: the elected-key guard is unchanged.** The narrowing applies to the
resolved `record_id`, so the identity relation the render then joins is still the
destination kind's whole relation, which is what `ElectedKeyDuplicate` checks today.
A narrowed edge looks up a subset of the same `record_id`s in that relation, so a
guard that passes for the kind passes for every narrowed edge into it; checking a
narrowed copy as well would add a relation per edge and could never fail differently.

**Decision 3 (the filtered-dim constraint): narrow the edge.** Refusing an FK into a
filtered dimension would leave every table split from one type unjoinable, and a
records `filter` is the only way to split a type (composite owner decision 3, recorded
in the plan). Narrowing adds no grammar, gives the warehouse's usual reading of a
role-playing dimension (a fact row whose target is not in that dimension has no key
in it), and closes Principle #4 for every grain, not only filtered records.

**Decision 4: the population is the destination's own grain relation.** One rule for
every grain, read through the relations the destination already composes. A
history- or membership-grain dimension does not hold every record of its kind either,
so narrowing only `filter` would leave those edges dangling.

### Any-kind references on the truncated tape

A windowed compile runs every horizon over the truncated tape, which replaces each
records table with its reconstruction at the horizon T. Today that reconstruction
knows only fixed references. It carries an any-kind reference `prop__<name>` and its
identity columns as follows:

| Sibling `prop__<name>` class | `prop__<name>` at T | `ref_kind__<name>` at T | `ref_index__<name>` at T |
|---|---|---|---|
| `constant` | verbatim | verbatim | re-derived (below) from the verbatim pair |
| `slice_only` | dropped, as any `slice_only` column | verbatim (every read of it is refused: § Contract-added columns) | re-derived from the verbatim pair, as for a fixed reference today (every read of it is refused likewise) |
| `tracked` | the as-of history value's text after its first colon, cast to the column type | the as-of history value's text before its first colon | re-derived from the split pair |

A `NULL` as-of value gives `NULL` in all three, and so does a value with no colon
(a corrupted one: the split is total, as the cast of a tracked value is).
`ref_index__<name>` is re-derived
against the truncated spine of the kind the row's `ref_kind__<name>` names: the
`record_index` of the row of `records__<k>` (created at or before T, on the sole
branch) whose `record_id` is the `prop__<name>` value, where `k` is the row's kind
value and ranges over the column's `references_kinds`; `NULL` when no such row exists
or the kind value is `NULL`. An empty `references_kinds` gives a typed `NULL`. Every
kind a reference names, fixed or any-kind, has a records table at every slice
(contract § Required tables, § References), so the re-derivation always joins; the
format-13 branch that projected a typed `NULL` for a fixed reference whose target
table was absent is retired with this change, as is the recorded trail's branch for
an emit with no `history` table. The
truncated sidecar view is unchanged: it already drops only `slice_only` `prop__`
columns.

**Decision 17: the truncated tape's any-kind carriage lands in this port.** The plan
placed it with the derivations doc, but the mode's own windowed compile reads the
tape for every records table: without it, any emit carrying an any-kind reference
(every emit with an `engine__decision`) cannot be exported windowed, the windowing
tests this port moves off the ledger cannot run on the spanning fixture, and the FK
closure invariant cannot hold at a horizon. The reason is Decision 2's: the
dimensional compile is the consumer that needs it first. Shaped playback, which reads
the same tape, inherits it.

### Membership grain identity and order

| Aspect | Rule |
|---|---|
| Row identity | `(record_id, join_index)` — the contract's row key on the sole branch |
| Total `ORDER BY` | `record_id`, then `join_index` |
| `from: join_index` | projects the contract column; it is an identity column, so no temporal class is read |
| `join_index` in a `key` | horizon-invariant: a row keeps its `join_index` at every slice |

**Decision 5: the membership grain is keyed on `join_index`.** Element columns no
longer participate in ordering: `join_index` alone orders one owner's rows, densely
and in join order, and the contract keeps it the same at every slice, so it is both
the deterministic tie-break and a key an author can declare.

### Locating membership tables and checking member kinds

A membership edge locates its table by the sidecar entry whose `category` is
`membership`, whose `record_kind` is the **owner kind** and whose `property` is the
edge's `property` (or the kind's sole collection when `property` is absent). A
reference field `<f>` is a membership column `member__<f>__kind` that carries
`references_kinds`, paired with `member__<f>__id`. The owner and the **member kind**
the edge needs depend on its form:

| Edge form | Owner kind | Member kind |
|---|---|---|
| `via: membership` on a records or history grain | the anchor kind | the destination kind (the dim's source kind) |
| `via: membership` on a membership grain | the anchor kind (the grain's owner) | the destination kind |
| point-in-time (`as_of`) | the destination kind | the terminal kind of `member_path` (the anchor kind when `member_path` is empty) |

A membership grain's source (`{grain: membership, kind, property}`) locates its
table by the same rule, with `kind` as the owner kind, so the grain and every edge
read one locator.

| Condition | Result |
|---|---|
| `property` given, no entry for `(kind, property)` | `MembershipEdgeResolvable` refuses |
| `property` absent, the kind owns exactly one collection | that collection |
| `property` absent, the kind owns several (every lifecycle-bearing type owns `roles__bound` and `roles__output`) | refused, naming the collections |
| `member_field` absent, exactly one reference field | that field |
| `member_field` absent, several or none | refused |
| The member kind is not in `member__<f>__kind`'s `references_kinds` | refused: the edge can never land — decided from the sidecar, no data read |

### Domain notice

A predicate value whose column carries a declared closed domain is checked against
it. The domain is read, never the rows. A records `filter` key names a column of
the records table verbatim, as the filtered relation renders it, so `origin` is the
contract's `origin` column even on a type whose author property `origin` renders as
`prop__origin`:

| Predicate surface | Column | Declared domain |
|---|---|---|
| records `filter` key `prop__<p>` | the kind's property `p` | `enum_domains[kind][p]`, when present |
| records `filter` key `origin`, kind a type | `origin` | the keys of `types[kind].origins` |
| records `filter` key `origin`, kind an engine kind | `origin` | the single value `engine` |
| records `filter` key `ref_kind__<name>` | `ref_kind__<name>` | the sibling `prop__<name>`'s `references_kinds` (an empty list is a declared, empty domain) |
| `history_point` `value` | the source's `property` | `enum_domains[kind][property]`, when present |
| any other surface or column | — | not checked |

| Condition | Result |
|---|---|
| Every element is in the domain | nothing |
| A scalar outside the domain, or a list no element of which is in it | one `predicate-value-outside-domain` notice per element: the table will be empty |
| A list partly outside the domain | one notice per outside element: that element contributes no rows |
| The column has no declared domain | nothing |

Notices follow config element order. A value inside the domain that no row holds
raises nothing: the domain is intent, and the run may simply not have produced it.

**Decision 6: stay a notice.** A value outside a declared domain can only yield
empty output, so refusing it is the better end state — and the plan lists exactly
that as a section-7 enhancement, to land across the modes together (source and
streaming have their own out-of-domain notices through the selection spine).
Refusing in one mode now would make the modes disagree. This port fixes the premise
and the coverage, not the severity.

**Decision 12 (control ruling): the notice code is renamed.** `discriminator-value-unobserved`
is retired and `predicate-value-outside-domain` replaces it in the notices registry
(the CLI prints a notice's message, not its code). Its old name described sub-types and
observed values, neither of which the check reads any more; a consumer matching the old
code matches the new one.

**Decision 18: the rename reaches every emitter of the code.** The source plan and
the streaming eager pass emit the same code through the selection spine, for a `where`
element outside its column's `enum_domains` entry. Retiring the code from the registry
while they still emit it would leave an unregistered code, so the spine emits
`predicate-value-outside-domain` too, and its two-case wording says "outside the
declared domain" where it said "unobserved". Its coverage (which keys it checks) is
unchanged; widening it is the source and streaming ports'.

**Decision 19: a `ref_kind__<name>` filter key is domain-checked.** Its
`references_kinds` is a declared closed domain like `origin`'s, and splitting an
engine kind's rows by the kind of record they name is a natural filter; checking it
reuses the same notice with no new mechanism.

### Contract-added columns

How each contract-added column reaches a dimensional table. Every one is on the
grain's projectable surface because the sidecar declares it there; this table is
their settled presentation.

| Column | Presentation |
|---|---|
| `origin` | projectable (`from:`), filterable (records `filter`, domain-checked), relabelled by `derived: value_map`. Never parsed. `init` proposes it on a type with more than one origin entry |
| `origin_number` | projectable; key-eligible (set once) |
| `record_index` | projectable; key-eligible; the proposed dim key |
| `ref_kind__<name>` | projectable, filterable (domain-checked); key-eligible iff its sibling property is `constant`; on a type-2 table refused when its sibling is tracked; refused wherever read (`from:`, a `derived` or `date_ref` source, a filter key, a `key`) when its sibling is `slice_only` (Decision 20) |
| `ref_index__<name>` | projectable; key-eligible iff its sibling property is `constant`; on a type-2 table refused when its sibling is tracked; refused wherever read when its sibling is `slice_only` (Decision 20) |
| `join_index` | membership grain: projectable, key-eligible, the order |
| `prop__state__<L>`, `prop__run__<L>` | payload, always tracked: SCD-2 versions on a dimension, current value on a records fact, the property of a `history_interval` journey fact |
| `prop__entered__<L>` | payload; refused wherever read while its class is `slice_only` (the default) |
| `prop__<link>` (parent link) | a fixed reference: an FK or `lookup` edge to the parent type (`constant`, so `lookup` may traverse it) |
| capacity and booking `prop__` columns | payload, by their declared pair; `prop__capacity__queue` is a fixed reference to `engine__queue` |
| membership tables of engine-written collections | ordinary membership grains and edges |

**Decision 7: no new column modes for the contract-added columns.** Each presents
through an existing mode (projection, filter, reference edge, payload). An origin
label or a lifecycle-state dimension would each be a new value source or a new
grammar for something `value_map` and `filter` already express.

**Decision 20: `ref_kind__<name>` and `ref_index__<name>` take their sibling's
class.** An identity column has no class of its own, and the contract says it changes
only with its sibling. A `slice_only` sibling (`engine__booking.rebooked_to` in a run
that can rebook, or any author reference written after creation without a trail)
changes without a trail, so its identity columns do too: `SliceOnlyColumnRefused`
refuses every read of `ref_kind__<name>` or `ref_index__<name>` whose sibling is
`slice_only`, by the same message with the sibling named. Either column is
horizon-invariant only when its sibling is `constant`. The windowing reading and
`lookup`'s hop constancy read the sibling's class the same way.

**Decision 20 extended (control ruling): `ref_index__<name>` included.** Today a
`ref_index__<name>` whose sibling is `slice_only` is neither refused nor read as
varying (the windowing reading counts any untracked sibling as invariant). The
contract forbids presenting a `slice_only` value as a point-in-time value, so the
port removes that read: a config projecting, filtering on or keying on such a
`ref_index__<name>` is refused at load.

### SCD-2 per-version reads of references

| Column on an `scd: type2` table | Per-version value |
|---|---|
| tracked fixed reference `prop__<name>` | the history value: the target id, as today |
| tracked any-kind reference `prop__<name>` | the id portion of the history value — the text after its first colon, `NULL` for a value with no colon — so a version row carries the same form as the records column (source-class-blind rendering); the split is the truncated tape's, one shared helper |
| `ref_index__<name>` or `ref_kind__<name>` whose sibling is tracked | refused (`Scd2TrackedSiblingRefused`): history carries no per-version value for it, and a per-record read would stamp the slice value on every version |
| `ref_index__<name>` or `ref_kind__<name>` whose sibling is untracked | per record, as any untracked source |

**Decision 8.** The id split is a representation step over the versioned relation,
not a change to the derivation, so both history grains keep presenting
`history.value` verbatim and the derivation keeps one output for every consumer.

**Decision 13 (control ruling): projecting the identity sibling of a tracked
reference on a versioned dimension is refused at load.** Today a type-2 table may
project `ref_index__<name>` of a tracked reference, read per record, so every version
row carries the slice value — a wrong value on every version but the last. The
contract makes this common, since `capacity__queue` is always tracked. The rule
`Scd2TrackedSiblingRefused` raises `ExportError` when the config is validated
against the emit, before any SQL is emitted or any data read, naming the table, the
column and the tracked property. The remedy the message states: project
`prop__<name>` on the type-2 table, which carries the reference per version; or read
the sibling on a type-1 dimension or a records fact, where it is the slice value
alongside the slice value of its property. Refusing was chosen over rebuilding the
sibling per version, which would need a record-index join the mode does not
otherwise make.

### SCD-2 version boundaries

A type-2 table's versions of a record start at the change instants of the tracked
columns the table **projects**, and nowhere else. A tracked column is projected when
some column of the table carries it as its single source
(`resolve_carried_source_column`: `from`, a `derived` value rendering, an instant- or
parse-shape `date_ref`). A `filter` key, a bound-shape `date_ref`,
`derived: scd_window` and `null` project nothing. A tracked column of the kind that
the table does not project (a lifecycle's `state__<L>` or `run__<L>`, an author
property left out, a capacity column) starts no version. The versioned-intervals
derivation is unchanged: the mode hands it the projected set (`projected_tracked_props`)
instead of the kind's whole tracked set.

The rule this replaces drew boundaries from every tracked column of the kind
(`dimensional.md` § SCD-2 wide reconstruction; `scd.py` `_collect_tracked_props`). On
format 15 every lifecycle column is tracked, so a type-2 table on a type that runs a
lifecycle got a version at each lifecycle change, identical to the one before in every
column it outputs except the window.

**Decision 26 (control ruling, before the fold): a type-2 table versions on the
tracked columns it outputs.** Its version boundaries are the change instants of its
projected tracked columns, after the any-kind split (Decision 13's per-version read)
and the identity-sibling rules (Decisions 13 and 20). Nothing an export author writes
changes meaning, except Decision 27's corner; what a consumer reads changes: fewer
versions, none repeating the one before. No export ability is removed. Evidence,
measured with forge's derivation over builder emits, before (the kind's tracked set)
and after (the projected set):

| Emit | Type-2 table (projected tracked columns) | Kind's tracked columns | Versions per record before | After |
|---|---|---|---|---|
| Security-logs-shaped builder emit: 120 hosts of a dimension type, lifecycle `posture` flipping 60 times, tracked author property `os_version` changing twice between flips | `init`'s `dim_host` (`os_version`) | `os_version`, `state__posture`, `run__posture` | 63.00 (7,200 versions repeat the one before in `os_version`) | 3.00 |
| Spanning fixture | `init`'s `dim_courier` (`capacity__allocated`, `capacity__units`) | those and `capacity__queue` | 2.00 | 2.00 |
| Spanning fixture | `init`'s `dim_depot` (`booking__next_opening`) | the same | 2.00 | 2.00 |
| Spanning fixture | an author's `dim_customer` over `state__loyalty` | that and `run__loyalty` | 1.50 | 1.50 |
| Spanning fixture | an author's type-2 table over `engine__queue`'s any-kind `head` | the same | 2.00 | 2.00 |

The payoff slice's `dim_host` (756,968 versions for 121 hosts on composite
`d03cd379`, Decision 25) was this mechanism at scale. The spanning fixture does not
move: none of its tracked columns changes at an instant of its own outside a table's
projected set (Decision 31).

Each knock-on effect, probed against the code:

| Surface | Under the rule |
|---|---|
| Repeated versions | Within one property's series consecutive `history` rows always differ in value (the contract: a value-unchanged write is a no-op), so every boundary changes at least one projected column's history value. The one presentation that can hide such a change is a tracked any-kind reference's id portion (Decision 28). |
| Tracked any-kind reference (Decision 13's per-version split) | Merged where the id portion repeats (Decision 28). |
| Identity siblings (Decisions 13, 20) | A `ref_index__` or `ref_kind__` whose sibling is tracked is refused on a type-2 table, so it is never projected; one whose sibling is untracked reads per record and sets no boundary. Unchanged. |
| Value renderings | Invariant 13 stands (Decision 29). |
| A table projecting no tracked column | Refused (Decision 27). |
| FK into a type-2 dimension | Its population is the destination's filtered records relation (`fk_destination_population_sql`), not its versions, so it is unchanged. The creation seed (every tracked property of every record has a `history` row at `created_sim_time`) gives every record at least one version under any non-empty projected set, so the dimension carries every key its population admits. Claims 16 and 21 stand. |
| Windowing: `valid_from` in a key, delivery class | A version starts at a change instant of a projected column at or before the horizon, fixed once on the tape, and the merge reads only the version before; so the versions at horizon T are a prefix of those at every later horizon, each with the same `valid_from`. `KeyColumnsStable` still admits `valid_from` and refuses `valid_to`; a type-2 table stays `upsert`, its `valid_to` closing later (claim 76). |
| Incremental driver | A drip begun before this change and resumed after it is refused by the drip fingerprint, which covers the code version; no target mixes the two rules. |
| Truncated tape at a horizon | The compile reads `history` through the shadow wrap truncated at T; the derivation reads it unchanged, so the rule holds at T as at the slice. |
| SCD-2 QA gate (`tools/qa/scd2_windows.py`) | Unchanged; its checks still hold (Decision 30). |
| Trace gate | Unchanged: it checks each output value against the source domain and counts no versions; a merged version's id is the id portion of a history value, so claim 70 stands. |
| `history_interval` grain | Unchanged: it composes the derivation over its one property. |
| `init` | Unchanged. A type-2 stub's tracked-column comment states that property's own versions per record, which under the rule is what the column contributes; Decision 25's figures stand (the table above). |
| Other modes | None reads `_collect_tracked_props`, the versioned-intervals derivation or SCD-2 versions (by reference search): source, base, streaming and playback have no type-2 surface, and the incremental driver and the shaped playback head reach versions only by compiling this mode. |

**Decision 27: a type-2 table that projects no tracked column is refused at load.**
`Scd2NeedsHistory` checks the projected set instead of the kind's. Under Decision 26
such a table has no version boundaries; under the old rule each of its versions
repeated the one before in every output column but the window, the defect itself.
Tightening the existing rule adds no mechanism. The message's remedy is to project a
tracked column or declare `scd: type1`, which carries the same columns once per
record. The alternative, one version per record from its creation, is a type-1 table
with a window and needs a creation-instant read the mode does not otherwise make. Six
tests used this shape incidentally (a type-2 table of static columns, in tests of date
keys, provenance stamps, FK closure and one rendering); they gain a projected tracked
column. A config that loads today and declares such a table is refused after this
change: the one case where what an author writes changes, and only for a table whose
whole output was the defect.

**Decision 28: a version whose projected values all equal the one before merges into
it.** The contract makes `record_id` unique only within a kind, so a tracked any-kind
reference can change from `order:x1` to `customer:x1`: a real history change whose
presented id (Decision 8's split) does not change, giving two consecutive versions
identical in every output column. Where a projected tracked column is an any-kind
reference, the mode merges: a version whose presented source value of every projected
tracked column (the id portion for an any-kind reference, the history value otherwise)
equals the previous version's of the same record (`NULL` equal to `NULL`) is dropped,
and each remaining version ends where the next remaining one starts. Like the id
split, the merge is a representation step over the versioned relation, not a change to
the derivation (Decision 8). It is composed only where an any-kind reference is
projected: for every other tracked column the contract already makes consecutive
history values differ, so the merge would drop nothing.

**Decision 29: sameness is judged on source values; Invariant 13 stands.** The ruling's
"consecutive versions identical in every output column do not occur" is read over the
columns other than the window (which differ by construction) and on source values. A
rendering that maps two source values to one output (`value_map` of two states to one
label, `decimal` rounding 4.801 and 4.804 to 4.80) still emits both versions, as
`dimensional.md` Invariant 13 requires: merging on rendered values would make version
structure, and so `valid_from`, depend on a rendering election. The ruling's cause,
columns a table does not output, is removed whole; a lossy rendering on a versioned
column is the author's choice and stays visible.

**Decision 30: the SCD-2 QA gate is unchanged.** Its checks (inverted, overlapping and
open-row failures, gap warnings) hold under the rule: versions stay contiguous with one
open version per record. It looks for no repeated version, and passed the slice's
756,968-version `dim_host`; from the data alone it cannot tell an exporter's repeat
from a lossy rendering's (Decision 29), so claims 72–76 are decided by tests, not by
the gate.

**Decision 31: the claims are decided on test-local builder emits; the spanning
fixture is unchanged.** The spanning fixture cannot witness the rule (the measure
above), and extending it would reach every test that reads it. Two `write_emit` emits
in a helper beside it carry the claims: a security-logs-shaped one (a dimension type
with a tracked author property and a lifecycle changing between that property's
changes), and one whose tracked any-kind reference keeps its id across a change of
kind.

Where the old rule is written, edited at the fold: `dimensional.md` § SCD-2 wide
reconstruction (its first paragraph's "any **history-tracked** column of the record"
and "over the dim's kind and its tracked properties"), § Validation Rules
`Scd2NeedsHistory`, and Invariant 13 (the merge of Decision 28 reads source values,
never a rendering); `derivations.md` § the versioned-intervals derivation, the
consumer table's "More than one" row (the union is over the tracked properties a
type-2 table projects). The code's own statements of it (`scd.py`'s module docstring,
`build_scd2_sql`, `check_scd2_needs_history`) change with the code.

### Windowing reading

| Column form | Horizon-invariant when |
|---|---|
| `from: ref_kind__<name>` or `from: ref_index__<name>` | its sibling `prop__<name>` is `constant` (a tracked sibling varies; a `slice_only` sibling is refused before this reading, Decision 20). Replaces today's `ref_index__` reading, which counted any untracked sibling, and any type-2 read, as invariant |
| `from: origin` / `origin_number` / `record_index` | always (set once) |
| `from: join_index` on a membership grain | always |
| `fk` into a destination whose population is the whole kind | as before |
| `fk` into a narrowed `records` destination whose every `filter` key is horizon-invariant by this same column reading (so a key on `active` or a tracked property varies; `origin` does not) | as before (membership in the population is fixed at creation) |
| `fk` into any other narrowed destination | varies: "the target may enter the destination's population later" |

`KeyColumnsStable` and `window_delivery_class` read these through the one variance
reading, so a table keyed on a varying FK is refused at load and an unkeyed one is
delivered `upsert`.

### `init` proposal

`init` stays a pure function of `(emit, code version)` that writes a commented
candidate config. Its proposal, from the registries:

**Order.** The `keys` block (unchanged), then one entry per type in name order —
the type's stub followed by its journey facts in the type's lifecycle order — then
one commented stub per engine kind in name order.

**Names.**

| Stub | Proposed name |
|---|---|
| type `T`, role `dimension` | `dim_<T>` |
| type `T`, role `fact` | `fact_<T>` |
| journey fact of `T` over lifecycle `L` | `fact_<T>_<L>` |
| engine kind `K` | none — the stub is commented out and its `name` left for the author, with `K`'s description beside it |
| a proposed name equal to an earlier stub's | the later stub is written commented out, with a note that its name collides |

**Decision 9: engine kinds are commented stubs.** An engine kind's name is the
base layer's machinery vocabulary, and the plan names export tables from the domain,
never from that vocabulary. The registry gives no domain name for an engine kind, so
`init` proposes its full shape (role, source, key, columns, candidates) and leaves
the name to the author, who reads the description beside it.

**Decision 14 (control ruling): `init` writes no active engine-kind table.** Accepted
as the end state: no export ability changes (an author uncomments and names the
stub), and the proposal's active part carries only names the emit's own types give.

**Stubs.**

| Kind | Stub |
|---|---|
| role `dimension`, ≥ 1 tracked proposed column | `role: dim`, `scd: type2`, records grain, `key: [id, valid_from]`, `id` from `record_index`, the proposed columns, `valid_from` / `valid_to` |
| role `dimension`, no tracked proposed column | `role: dim`, `scd: type1`, records grain, `key: [id]`, `id` from `record_index`, the proposed columns |
| role `fact` | `role: fact`, records grain, `key: [id]`, `id` from `record_id`, the proposed columns |
| type running lifecycle `L` | a journey fact: `role: fact`, `grain: history_interval`, `kind: T`, `property: state__<L>`; columns: `<T>_id` (an `fk` to `dim_<T>` via `reference` when `T` is a dimension, else `from: record_id`), `state` from `value`, `entered_sim_time` from `sim_time`, `entered_at` and `left_at` as `derived: timestamp` of `sim_time` and `lead_sim_time`; `key: [<T>_id, entered_sim_time]` |

A dimension stub is type-2 exactly when one of the columns it proposes is tracked.
Its type's lifecycle columns are not among them (Decision 25), and reference columns
are offered as candidates, so a dimension whose only tracked columns are lifecycle or
reference columns is proposed `scd: type1` and carries its candidates.

A journey fact holds every interval of the state series verbatim. A record whose
lifecycle did not start at its creation instant has a first interval with `state`
`NULL`, from creation until the lifecycle starts (the contract's creation row); it is
kept, as the history grain keeps every row. Kept by design, faithful to the emit: the
recipes section 5 writes teach `WHERE state IS NOT NULL` for a query over the
lifecycle's states.

**Decision 25 (control ruling, after the payoff slice): a dimension stub proposes no
lifecycle columns.** On a `dim_<T>` stub, `init` does not propose `T`'s lifecycle
columns (`state__<L>`, `run__<L>`, `entered__<L>`: the columns the sidecar marks
`engine_written` `lifecycle_state`, `lifecycle_run` and `lifecycle_entered`); the
journey facts carry each lifecycle's states over time. Evidence: on composite
`d03cd379`'s security-logs emit, the earlier rule (type-2 whenever any column is
tracked, so every lifecycle-bearing dimension) proposed `dim_host` as 756,968 versions
for 121 hosts, and the export peaked at 7.5 GB of memory; the author's edited config
keeps `dim_host` type-1. On the spanning fixture the rule turns `dim_customer` from
type-2 at 1.50 versions per record to type-1 at 1.00, and leaves `dim_courier` and
`dim_depot` type-2 at 2.00 (their tracked capacity and booking columns are proposed).
No export ability is removed: an author who wants a lifecycle's state on the
dimension adds the column, read at the slice on a type-1 table or versioned on a
type-2 one. A fact stub (`fact_<T>`) keeps its lifecycle columns: a fact is never
type-2, so they cost one value per record.

**Decision 21: the journey fact's record column is `<T>_id`, in both forms.** The
name comes from the type, the author's domain word, and stays the same whether the
column is an `fk` or the record id, so an author who changes a type's role keeps
the column name.

**Proposed columns.** On every records stub, the payload and presentation columns of
the kind in sidecar order — its `prop__` columns and presentation-property columns —
less: `slice_only` columns (one `slice-only-column-omitted` notice each, as today),
reference columns (a `prop__` column carrying `references` or `references_kinds`),
which are offered as candidates instead (below), and, on a dimension stub, the type's
lifecycle columns (Decision 25). Identity columns (`record_index`,
`origin_number`, `ref_kind__<name>`, `ref_index__<name>`) are never proposed, save
`record_index` as the dim key and `origin` by the rule below. On a type with more than one origin entry,
`{name: origin, from: origin}` is proposed, its comment listing each origin id with its
form and name. On a type-2 stub a tracked column's comment carries its
versions-per-record evidence, as today.

**Candidates (comments, never active).** On each records stub that is not type-2,
one candidate per reference edge of the kind:

| Edge | Candidate |
|---|---|
| fixed reference `prop__<p>` to a dimension-role kind | `{name: <p>_id, fk: {to: <target's stub name>, via: reference, path: [prop__<p>]}}` |
| fixed reference `prop__<p>` to a fact-role kind | `{name: <p>_id, correlation: prop__<p>}` |
| any-kind reference `prop__<p>` | one `fk` candidate per dimension-role kind in `references_kinds`, named `<p>_<kind>_id` with the target's stub name and `path: [{column: prop__<p>, kind: <kind>}]` (the explicit hop resolves the target whatever other paths reach it); and, when any listed kind is fact-role, one `{name: <p>_id, correlation: prop__<p>}` followed by `{name: <p>_kind, from: ref_kind__<p>}` |
| membership reference field `<f>` of a collection `<c>` the kind owns | one `fk via: membership` candidate per dimension-role kind in `member__<f>__kind`'s `references_kinds`, with `property: <c>` and `member_field: <f>` |

A target's stub name is `dim_<T>` for a type and, for an engine kind `K`, the
placeholder `<name of the K table>` (literally, with `K` the kind's name), since that
stub's name is the author's. Candidates are named from the property (the author's domain
word), never from the target kind alone.

**Decision 10: candidates follow the target's declared role.** A reference to a
fact-role kind cannot be an `fk` (`FkTargetIsDim`), so offering one proposes an
error; the degenerate correlation key is the warehouse's shape for it.

**Gate-clean by construction.** The active part of the proposal — every type stub and
every journey fact, with no edit — loads and exports without error on a conformant
emit: every active column reads a declared column of its grain, no active column is
a mode a type-2 table refuses (no edge candidate is active, and no identity sibling
is proposed), the journey fact's `fk` is the zero-hop edge to a stub `init` itself
proposed, and every key column is horizon-invariant.

### Tests and the port ledger

The mode's tests are rebuilt over the declaration fixture builder (`write_emit` from
`TypeDecl` / `LifecycleDecl` / `EngineKindDecl`); no dimensional test builds an emit
by hand, that is, writes a `run.duckdb` table or a `base.json` other than through
`write_emit`. A column-SQL unit test that evaluates one expression over a scratch
in-memory table builds no emit and keeps its table (`test_columns.py`);
`test_elapsed.py`, which writes a `run.duckdb` by hand in the four-kind vocabulary,
is rebuilt. A test whose subject is a deleted capability is deleted, never
ledgered. One spanning dimensional fixture gives every rule above live input: a
dimension type with a lifecycle and two origin entries; a fact type with a lifecycle
and a fixed reference to the dimension; a made-by child type with a parent link; a
unit-capacity type (queue and holders); a booking-capacity type; an engine kind with
an any-kind reference to two types; a membership table with two rows joining at one
instant.

The port removes every `dimensional` entry of the port ledger, and every entry in
another area whose test passes because of this port — at least the reference
resolver's own tests and the truncated-records tests the any-kind carriage makes
pass (derivations area), the dimensional subjects of the CLI `init` and `export`
tests (cli area), and the three dimensional domain-notice tests of
`tests/exporters/test_notices.py` (exporters area, `test_discriminator_*`), which
assert the retired code; that file's window-threading test is the incremental
driver's and stays. A `dimensional` entry whose subject is another mode's (the base-
and source-mode cases of `test_provenance.py`; the incremental-driver and
shaped-playback threading cases of `test_election_fk.py`) is rebuilt on the builder
like the rest; if it still fails for its own mode's reason, its id moves to that
mode's area of the ledger, so the `dimensional` area empties without anything being
silenced. Decision 18's rename also edits the one active test outside this
area that asserts the old wording,
`tests/exporters/streaming/test_selection.py::test_two_case_wording_never_an_error`.
The ledgered source, streaming and playback tests that mention the old code fail on
the pre-builder fixture API, not on the code, so they stay ledgered and their ports
rebuild them against the new code. The booking-capacity type also gives the
conformance check C12 its untested clause (`engine_written` on booking membership
tables), whose test this port adds.

**Decision 11: the port takes every test its change makes pass.** A strict ledger
fails the run on a listed test that passes, so a sprint that changes the resolver or
`init` must remove those entries whatever their area; rebuilding the resolver's and
the CLI's dimensional tests here keeps them asserting this doc's contracts rather
than the old ones. Tests of the incremental driver, playback and companion artifacts
that compile this mode stay with their own ports.

### Payoff slice

Plan section 4 follows this port's sprints: the mode run end to end on one fresh emit
from composite. Nothing beyond this doc is needed.

**Decision 15 (control ruling): the slice's emit.** The emit is produced from
composite main at commit `d03cd379`, which emits the vendored contract's format. It
is written under a scratch directory and never committed; the slice's exports are
scratch too.

**Decision 16 (control ruling): the slice's config is the first rewritten example.**
The edited config the slice exports with is committed as
`docs/examples/<world>/dimensional.yaml` for whichever world the slice uses,
replacing that world's current dimensional config. It is the first example config
written in the new shape; the world's committed bundle and exports beside it are
left as they are, and section 5 reviews the config with the rest of the examples.

**Decision 23: the slice's world is `security-logs`.** At `d03cd379` it is the one
example world on which every outcome below is observable: `host` is a dimension type
with two origin entries (`generated`, `listed`) and lifecycles, so it can be split by
`origin` or by a state; `account.owner` is a fixed reference to `host`, so an FK into
the split dimension is `NULL` on some rows and a key on others; and the decision
subject names `host`, so the any-kind edge reaches a dimension in one hop. Shipping's
decision subjects are fact types only, and retail has no fixed reference into its
multi-origin type. Forge already carries `docs/examples/security-logs/dimensional.yaml`
for Decision 16 to replace. The world has no fact-role type, so the slice's facts are
journey and engine-kind facts.

**Decision 24: the slice's zero-row allowlist is committed beside its config.**
`run_gates.sh` applies an allowlist only when given `--expected-empty`, and no example
carries one yet. The slice writes `docs/examples/security-logs/expected-empty.yaml`
(mode → `{table: reason}`, the gate's format) and passes it, so outcome 4's empty
tables are named with their reasons where section 5 will review them.

The run should show:

1. `fabulexa-forge validate` passes every check on the emit.
2. `fabulexa-forge init` writes a proposal whose active part exports unedited, with
   no table named for the base layer's vocabulary.
3. After the author names the engine-kind tables they keep and adds one filtered
   dimension (a split by `origin` or by a lifecycle state) with an FK into it,
   `export` to DuckDB and to CSV succeeds and is identical on a second run: CSV
   byte-identical, DuckDB content-identical (a DuckDB file differs in bytes between
   two writes of the same tables even with no forge code involved; the determinism
   gate judges content).
4. `tools/qa/run_gates.sh --dataset … --config … --bundle … --expected-empty
   docs/examples/security-logs/expected-empty.yaml` reports PASS on all five gates
   (scd2, refs, trace, zero-row, determinism) for the DuckDB dataset; the zero-row
   gate admits exactly the tables the allowlist names (Decision 24). The gates read
   the DuckDB output only; the CSV export is covered by outcome 3's CSV byte-identity.
5. A profile reads sensibly for the domain: one dimension per dimension type, a
   journey fact per lifecycle whose non-`NULL` states are the declared states, the
   decision fact joined to `dim_host` through the any-kind `prop__subject` edge
   (non-`NULL` on every decision whose subject is a `host`), and the filtered
   dimension's FK `NULL` exactly on rows whose target lies outside its filter.
6. The config it exported with is committed at
   `docs/examples/security-logs/dimensional.yaml`, with its allowlist beside it.

## Configuration

The grammar gains one entry shape. Everything else is today's grammar used over the
contract's columns.

```yaml
mode: dimensional
keys:
  customer: record_index
  courier: record_index
dimensional:
  tables:
    - name: dim_customer
      role: dim
      scd: type2
      source: {grain: records, kind: customer}
      key: [customer_key, valid_from]
      columns:
        - {name: customer_key, from: record_index}
        - {name: segment, from: prop__segment}
        - {name: loyalty_state, from: prop__state__loyalty}   # lifecycle state, versioned
        - {name: valid_from, derived: {scd_window: valid_from}}
        - {name: valid_to, derived: {scd_window: valid_to}}

    # one type split by origin; edges into each close over its own rows
    - name: dim_staff_courier
      role: dim
      scd: type1
      source: {grain: records, kind: courier, filter: {origin: listed}}
      key: [courier_key]
      columns:
        - {name: courier_key, from: record_index}
    - name: dim_agency_courier
      role: dim
      scd: type1
      source: {grain: records, kind: courier, filter: {origin: "arrives:agency"}}
      key: [courier_key]
      columns:
        - {name: courier_key, from: record_index}

    - name: fact_order
      role: fact
      source: {grain: records, kind: order}
      key: [order_id]
      columns:
        - {name: order_id, from: record_id}
        - {name: customer_key, fk: {to: dim_customer, via: reference}}
        - {name: staff_courier_key, fk: {to: dim_staff_courier, via: reference}}   # NULL for agency couriers
        - {name: agency_courier_key, fk: {to: dim_agency_courier, via: reference}} # NULL for staff couriers
        - {name: channel, derived: {value_map: {from: origin, map: {"arrives:web": web, "arrives:phone": phone}}}}

    # the lifecycle journey: one row per state interval
    - name: fact_order_fulfilment
      role: fact
      source: {grain: history_interval, kind: order, property: state__fulfilment}
      key: [order_id, entered_sim_time]
      columns:
        - {name: order_id, from: record_id}
        - {name: state, from: value}
        - {name: entered_sim_time, from: sim_time}
        - {name: entered_at, derived: {timestamp: {source: sim_time}}}
        - {name: left_at, derived: {timestamp: {source: lead_sim_time}}}

    # an engine kind, named for the domain; its any-kind subject is an edge
    - name: fact_dispatch_decision
      role: fact
      source: {grain: records, kind: engine__decision, filter: {prop__lifecycle: fulfilment}}
      key: [decision_id]
      columns:
        - {name: decision_id, from: record_id}
        - {name: order_id, correlation: prop__subject}
        - {name: customer_key,
           fk: {to: dim_customer, via: reference,
                path: [{column: prop__subject, kind: order}, prop__customer]}}
```

| Field | Type | Required | Description |
|---|---|---|---|
| `fk.path[]`, `lookup.path[]`, `fk.member_path[]` | `str \| PathHop` | — (the lists keep their own optionality) | One hop: a reference column name, or `{column, kind}` naming the declared target an any-kind hop takes |
| `PathHop.column` | str | Yes | An any-kind reference column (`prop__<name>`) on the hop's current kind |
| `PathHop.kind` | str | Yes | A kind in that column's `references_kinds` |

## Interface Contracts

### Config Models

```python
class PathHop(StrictBaseModel):
    """One hop of a reference path along an any-kind reference, naming its target.

    A fixed reference column is written as a bare string; only an any-kind
    reference column takes this form, because its target kind varies per row
    and a path must say which declared target the hop follows.
    """

    column: str
    """The any-kind reference column (`prop__<name>`) on the hop's current kind."""

    kind: str
    """The kind the hop lands on; one of the column's declared `references_kinds`."""


# FkClause.path: list[str | PathHop] | None
# FkClause.member_path: list[str | PathHop] | None
# LookupClause.path: list[str | PathHop] | None
```

### Runtime Types

```python
@dataclass(frozen=True)
class ReferenceHop:
    """One edge of the reference graph: a records column leading to one kind.

    Attributes:
        source_kind: The kind whose records table carries `column`.
        column: The `prop__<name>` reference column's sidecar entry.
        target_kind: The kind the hop lands on.
        kind_column: The row's per-row kind column (`ref_kind__<name>`) for an
            any-kind reference, whose value must equal `target_kind` for the hop
            to resolve; None for a fixed reference.
    """

    source_kind: str
    column: ColumnSpec
    target_kind: str
    kind_column: str | None
```

### Functions — derivations (reference resolution)

```python
def build_reference_graph(sidecar: "Sidecar") -> Mapping[str, tuple[ReferenceHop, ...]]:
    """The emit's reference graph, from declared column attributes alone.

    One hop per `references` column, and one hop per kind listed in an any-kind
    column's `references_kinds` (none for an empty list). Never reads data.

    Args:
        sidecar: The open emit's sidecar.

    Returns:
        Source kind -> its hops, in sidecar column order and, within one any-kind
        column, in `references_kinds` order. A kind with no reference column is
        absent.

    Raises:
        Nothing.
    """


def find_reference_paths(
    from_kind: str,
    to_kind: str,
    graph: Mapping[str, tuple[ReferenceHop, ...]],
) -> list[tuple[ReferenceHop, ...]]:
    """Every non-cyclic hop sequence from `from_kind` to `to_kind`.

    A kind is visited at most once per path. Two paths differ when any hop
    differs in column or in target kind.

    Args:
        from_kind: The anchor kind.
        to_kind: The destination kind.
        graph: From `build_reference_graph`.

    Returns:
        `[()]` (the zero-hop path) when the kinds are equal; otherwise every path,
        in breadth-first order; empty when none exists.

    Raises:
        Nothing.
    """


class HopHint(Protocol):
    """An object hint entry: the structural shape of the config's `PathHop`.

    Derivations never import config, so the hint is typed by shape; `PathHop`
    satisfies it without conversion.
    """

    @property
    def column(self) -> str: ...

    @property
    def kind(self) -> str: ...


def resolve_path_hint(
    path_hint: "Sequence[str | HopHint]",
    from_kind: str,
    destination_kind: str | None,
    sidecar: "Sidecar",
    context_label: str,
) -> tuple[ReferenceHop, ...]:
    """Resolve an author path hint to hops, validating each against the sidecar.

    A string entry naming a fixed reference column hops to its `references`. A
    string entry naming an any-kind column is admitted only as the last entry and
    only when `destination_kind` is given; it hops to `destination_kind`, which
    must be in the column's `references_kinds`. An object entry (`PathHop`) names
    an any-kind column and one of its `references_kinds`.

    Args:
        path_hint: The ordered hint entries.
        from_kind: The anchor kind.
        destination_kind: The kind the path must end on (an fk's destination
            dim's source kind, or a lookup's `to`); None for a `member_path`,
            whose terminal kind the hint alone determines.
        sidecar: The open emit's sidecar.
        context_label: `table.column`, for error messages.

    Returns:
        The hops, in hint order.

    Raises:
        ExportError: An entry is not a reference column on its current kind; a
            `PathHop` names a fixed reference; a `PathHop.kind` or a final string
            hop's destination is not in the column's `references_kinds`; a string
            any-kind entry is not last or has no destination to fix its kind; the
            path ends on a kind other than `destination_kind`.
    """


def build_reference_path_sql(
    fork_path: str,
    anchor_kind: str,
    hops: "Sequence[ReferenceHop]",
    terminal_projection: str,
) -> str:
    """The reference-path relation: one resolved value per anchor record.

    Chains one LEFT JOIN per hop, each keyed on the target's `record_id` and, for
    an any-kind hop, on the previous row's kind column equalling the hop's target
    kind. Fan-out-free; an anchor whose chain breaks resolves NULL. The zero-hop
    case projects off the anchor's own row. Each hop carries its column and
    kind column, so no sidecar read is needed.

    Args:
        fork_path: The sole branch.
        anchor_kind: The kind the chain starts from.
        hops: The resolved hops; empty for the zero-hop case.
        terminal_projection: 'record_id' (fk) or 'prop__<property>' (lookup).

    Returns:
        A complete SELECT producing (record_id, resolved), no ORDER BY.

    Raises:
        ExportError: `terminal_projection` is neither form.
    """


def build_membership_edge_sql(
    fork_path: str,
    membership: "TableSpec",
    member_field: str,
    member_kind: str,
    where_predicate: "Mapping[str, str | list[str]]",
) -> str:
    """The membership-edge relation over a located membership table.

    Replaces the `(owner_kind, property_name)` form: the table is the entry
    `find_membership_table` returned, its name and column types read from it.
    Otherwise as today: owner `record_id` and `member__<f>__id` as `resolved`,
    narrowed to `member__<f>__kind = member_kind` and the where predicate; not
    fan-out-free.

    Args:
        fork_path: The sole branch.
        membership: The located membership table entry.
        member_field: The reference field `<f>`.
        member_kind: The member kind to narrow on.
        where_predicate: Element column -> value or list of alternatives.

    Returns:
        A complete SELECT producing (record_id, resolved).

    Raises:
        ExportError: `member__<f>__id` or a predicate column is absent from the
            entry, or a predicate column's type is not one the typed-literal
            renderer recognizes.
    """


def build_truncated_records_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    at_sim_time: int,
) -> str:
    """records__<kind> reconstructed as of T, any-kind references carried.

    Unchanged for every column but an any-kind reference's three: `ref_kind__`
    verbatim beside a constant or slice_only sibling; a tracked sibling's
    as-of history value split at its first colon into `ref_kind__` (before)
    and `prop__` (after, TRY_CAST to the column type); an any-kind
    `ref_index__` re-derived against the truncated spine of the kind the
    row's `ref_kind__` names, over the column's `references_kinds` (typed
    NULL for an empty list) (§ Any-kind references on the truncated tape).

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        kind: The record kind to reconstruct.
        at_sim_time: The inclusive truncation position T (ns); >= 0.

    Returns:
        A complete SELECT with the records table's column shape minus its
        slice_only `prop__` columns.

    Raises:
        TableNotFoundError: records__<kind> is not in the sidecar.
        ExportError: A prop__ column declares an unrecognized SQL type.
    """
```

### Functions — dimensional

```python
def fk_destination_population_sql(
    sidecar: "Sidecar",
    fork_path: str,
    destination: "TableDecl",
) -> str | None:
    """The population an FK into `destination` closes over.

    The distinct `record_id`s of the destination's grain relation, composed
    through the same reader relations as the destination table's own compile
    and reading base tables by name, so the compile's name-shadowing wrap
    substitutes truncated relations into it as into every compiled read
    (§ Foreign keys close over the destination population).

    Args:
        sidecar: The open emit's sidecar (the tape's sidecar view under a
            truncated-tape compile).
        fork_path: The sole branch.
        destination: The fk's destination dim declaration.

    Returns:
        A SELECT producing one column, `record_id`, distinct; or None when the
        destination is an unfiltered records grain, whose population is the whole
        kind and needs no narrowing.

    Raises:
        ExportError: A predicate column's type is not one the typed-literal
            renderer recognizes (propagated from the composed reader builder).
    """


def find_membership_table(
    sidecar: "Sidecar",
    owner_kind: str,
    property_name: str | None,
    context_label: str,
) -> "TableSpec":
    """The membership table an edge or grain over `owner_kind` reads.

    Selected by the sidecar entry's `category`, `record_kind` and `property`,
    never by table-name matching.

    Args:
        sidecar: The open emit's sidecar.
        owner_kind: The owning kind.
        property_name: The collection property, or None to take the kind's sole
            collection.
        context_label: `table.column`, for error messages.

    Returns:
        The membership table's entry.

    Raises:
        ExportError: MembershipEdgeResolvable — no entry for the pair; or
            `property_name` is None and the kind owns no collection or several
            (the error lists them).
    """


def check_member_kind_declared(
    membership: "TableSpec",
    member_field: str,
    member_kind: str,
    context_label: str,
) -> None:
    """Refuse a membership edge whose member kind can never be a member.

    Args:
        membership: The edge's membership table entry.
        member_field: The reference field `<f>`.
        member_kind: The kind the edge needs as member (§ Locating membership
            tables): the fk destination dim's source kind, or for the
            point-in-time form the terminal kind of `member_path` (the anchor
            kind when it is empty).
        context_label: `table.column`, for error messages.

    Raises:
        ExportError: MembershipEdgeResolvable — `member_kind` is not in the
            `references_kinds` of `member__<f>__kind`.
    """


def declared_domain(
    sidecar: "Sidecar", kind: str, column: str
) -> tuple[str, ...] | None:
    """The declared closed domain of one column of `records__<kind>`.

    `origin`: the type's origin ids (`("engine",)` for an engine kind).
    `ref_kind__<name>`: the sibling `prop__<name>`'s `references_kinds` (an
    empty tuple when the list is empty). A property column `prop__<p>`:
    `enum_domains[kind][p]`. Any other column, matched verbatim: None.

    Args:
        sidecar: The open emit's sidecar.
        kind: The records kind.
        column: The column as the config names it.

    Returns:
        The domain's values in declared order, or None when the column declares
        none.

    Raises:
        Nothing.
    """


def check_predicate_values_declared(
    source: "SourceDecl",
    sidecar: "Sidecar",
    notice_sink: "NoticeSink",
) -> None:
    """Notice each predicate value outside its column's declared domain.

    Covers a records `filter` (every key with a declared domain) and a
    `history_point` `value` (the source property's domain). One
    `predicate-value-outside-domain` notice per outside element, in config
    element order; the wording says the table will be empty when no element is
    in the domain, and that the element contributes no rows otherwise.

    Args:
        source: The table's grain source.
        sidecar: The open emit's sidecar.
        notice_sink: Receiver for the notices.

    Raises:
        Nothing. Never affects output or exit code.
    """


def generate_init_config(emit: "Emit", notice_sink: "NoticeSink") -> str:
    """A commented candidate dimensional config, proposed from the registries.

    The `keys` block; one stub per type in name order (role from `role_of`,
    `scd` from the presence of a tracked proposed column), each followed by one
    `history_interval` journey fact per lifecycle the type runs, named
    `fact_<type>_<lifecycle>` and keyed on its `<type>_id` column and
    `entered_sim_time`; then one commented stub per engine kind in name
    order, its `name` left to the author beside the kind's description. Stubs
    propose the kind's payload and presentation columns less `slice_only` columns
    (one 'slice-only-column-omitted' notice each), reference columns, identity
    columns and, on a dimension stub, the type's lifecycle columns; `origin`
    is proposed on a type with more than one origin entry. Reference edges and
    membership reference fields are offered as comment candidates: `fk` to a
    dimension-role target, `correlation` to a fact-role one. A proposed name equal
    to an earlier stub's is written commented out with a collision note. The
    active part loads and exports without error on a conformant emit. A pure
    function of (emit, code version).

    Args:
        emit: The open emit.
        notice_sink: Receiver for proposal notices.

    Returns:
        The candidate config as YAML text with comments.

    Raises:
        RegistryValueError: A kind's declared role is outside the enum.
        PresentationKeysInvalidError: The `presentation_keys` block is incoherent.
        TemporalClassUnavailableError: A consulted column's pair is unavailable.
    """


def projected_tracked_props(
    table_decl: "TableDecl",
    sidecar: "Sidecar",
    source_table_name: str,
) -> frozenset[str]:
    """The history-tracked properties a type-2 table projects: its version boundaries.

    `<p>` is in the set when some column of `table_decl` carries `prop__<p>` as
    its single source (`resolve_carried_source_column`) and the sidecar marks
    `prop__<p>` of `source_table_name` `history_tracked: true`. Replaces
    `_collect_tracked_props`; read by `build_scd2_sql` and
    `check_scd2_needs_history` (§ SCD-2 version boundaries). Reads the sidecar
    only.

    Args:
        table_decl: The `scd: type2` records-grain table.
        sidecar: The open emit's sidecar.
        source_table_name: The table's `records__<kind>` name.

    Returns:
        Property names without the `prop__` prefix; empty when the table
        projects no tracked column.

    Raises:
        TableNotFoundError: `source_table_name` is not in the sidecar.
    """
```

`build_scd2_sql` (changed): boundaries are `projected_tracked_props`; where one of
them is a tracked any-kind reference it composes Decision 28's merge over the
versioned relation. `check_scd2_needs_history` (changed): refuses a table whose
`projected_tracked_props` is empty (Decision 27).

## Validation Rules

### Parse-Time (Pydantic)

| Check | Error |
|---|---|
| A `PathHop` carries exactly `column` and `kind`, both non-empty strings | unknown or missing field (`StrictBaseModel`) |
| A `path` / `member_path` entry is a string or a `PathHop` | type error naming the entry |
| Existing shape rules (`path` only on `via: reference`, `member_path` requires `as_of`, a `lookup` `path` requires `to`) | unchanged |

### Business Rules

New or changed rules; every other rule of the mode is unchanged.

| Rule | Checks | Error Message |
|---|---|---|
| `ReferencePathResolvable` | Over the hop graph: exactly one path from the anchor kind to the destination kind, or a hint that `resolve_path_hint` accepts | `"no reference path for '{table}.{column}': {reason}"`; ambiguity names the candidate paths, each hop as `prop__<x>` or `prop__<x>→<kind>` |
| `LookupColumnSafety` | As today, over the hop graph; constancy read on each hop's `prop__` column | unchanged |
| `MembershipEdgeResolvable` | The table is found by `(record_kind, property)` with the edge form's owner kind; `member_field` resolves among the reference fields; the edge form's member kind (§ Locating membership tables) is in `member__<f>__kind`'s `references_kinds` | `"membership FK '{table}.{column}' is unresolvable: kind '{kind}' is not a declared member kind of '{membership_table}.member__{f}__kind' ({declared})"` and the existing messages |
| `PredicateValueDeclared` (notice, replaces `DiscriminatorValueObserved`) | § Domain notice; the selection spine's source and streaming checks emit the same code (Decision 18) | notice `predicate-value-outside-domain`: `"table '{table}': {column} value '{value}' is outside the declared domain of '{kind}'; the table will be empty"` / `"…; it contributes no rows"` |
| `Scd2TrackedSiblingRefused` | A column on an `scd: type2` table any of whose value reads is `ref_index__<name>` or `ref_kind__<name>` whose sibling `prop__<name>` is history-tracked. The reads are those of `SliceOnlyColumnRefused`'s surface that a type-2 table admits: `from`, the `derived` value renderings (`value_map`, `timestamp`, `date_parse`, `decimal`, `json_precision`) and `date_ref`; `correlation`, `derived: elapsed` and `derived: ordinal` never reach it, because `Scd2ColumnModeSupported` refuses them on a type-2 table first. Raises `ExportError` at validation, before any SQL; runs in the per-column loop after `Scd2ColumnModeSupported` | `"column '{name}' on table '{table}': {source} is the identity sibling of tracked property '{prop}' and has no per-version value on an scd: type2 table; project '{prop}' here, or read {source} on a type-1 dimension or a records fact"` |
| `Scd2NeedsHistory` | As today (the emit carries `history_tracked`; a `valid_from` `derived: scd_window` column is in `key`), and the table projects at least one tracked column (`projected_tracked_props` non-empty), not merely its kind (Decision 27). Raises `ExportError` at validation, before any SQL | `"scd type2 table '{table}' projects no history-tracked column, so it has no versions to keep; project a tracked column here, or declare scd: type1"`; a missing key column: `"scd type2 table '{table}' needs a valid_from scd_window column in its key"` |
| `SliceOnlyColumnRefused` | As today, and also refuses every read of `ref_kind__<name>` or `ref_index__<name>` (a value source or a filter key; a `key` entry names an output column, refused through that column's own value read) whose sibling `prop__<name>` is `slice_only` (Decision 20) | today's message, naming the identity column and its `slice_only` sibling |
| `KeyColumnsStable` | The windowing reading above (`ref_kind__` and `ref_index__` by their sibling's class, `join_index`, set-once identity columns, FKs into narrowed populations) | unchanged form: names the table, column and varying source |

## Claims

Every rule above that a test can decide.

**Reference edges (§ Reference edges)**

1. The reference graph has one hop per `references` column and one per kind in an any-kind column's `references_kinds`, none for an empty list, built from the sidecar with no data read.
2. A hop over an any-kind column resolves only where the row's `ref_kind__<name>` equals the hop's kind; a row naming another kind resolves `NULL`.
3. The reference-path relation is fan-out-free over any-kind hops: one row per anchor record.
4. Path finding returns the zero-hop path for equal kinds, and every non-cyclic path otherwise, paths differing by column or kind.
5. A `via: reference` FK from `engine__decision` through its any-kind subject to a type's dimension resolves the subject's key, and `NULL` for a subject of another kind.
6. Two paths through one any-kind column to the destination (via two target kinds) are refused as ambiguous without a hint, naming both.
7. A string hint entry naming an any-kind column is accepted as the last entry of an fk or lookup path when the destination kind is in its `references_kinds`, and refused when it is not.
8. A string any-kind entry that is not last, or in a `member_path`, is refused; the `PathHop` form for the same hop is accepted.
9. A `PathHop` naming a fixed reference column, or a kind outside the column's `references_kinds`, is refused.
10. A `PathHop` with a missing or extra field is refused at load.
11. A `lookup` across a `constant` any-kind hop resolves the terminal property; across a `tracked` one it is refused naming the column.
12. The slice-only hop check advances by each hop's target kind, so a `slice_only` column on the kind reached through an any-kind hop is refused.
13. On a `made_by` child type, an `fk via: reference` to the parent type's dimension resolves the parent's key through the parent-link column, and a `lookup` of a `constant` parent property across that link resolves the parent's value.

**FK closure (§ Foreign keys close over the destination population; § Any-kind references on the truncated tape)**

14. An FK into a records dimension filtered on `origin` is `NULL` on every row whose target is outside the filter, and the target's key otherwise.
15. An FK into a records dimension filtered on a lifecycle state closes over the records whose slice state passes the filter.
16. An FK into an `scd: type2` dimension with a `filter` closes over the filtered records.
17. An FK into a `history_point`, `history_interval` or `membership` grain dimension closes over that grain's distinct record ids.
18. An FK into an unfiltered records dimension composes no narrowing (the compiled SQL equals the unnarrowed edge's).
19. The closure holds for `via: membership` on a records grain, on a membership grain, and for the point-in-time `as_of` form.
20. The closure holds for every elected surface: a `record_index` or `presentation_id` FK is `NULL` where the `record_id` FK would be.
21. In every export of the spanning fixture's config, every non-`NULL` FK value is a key value of its destination dimension (full export, DuckDB and CSV).
22. Under a compile over the truncated tape at a horizon, every non-`NULL` FK value is a key of the destination's rows at that horizon, through a fixed and through an any-kind edge.
23. The elected-key guard checks the destination kind's whole identity relation for an FK into a filtered dimension, as for an unfiltered one (Decision 22): an emit whose elected key is duplicated only on records outside the dimension's `filter` still raises `ElectedKeyDuplicate` on that FK.
24. The truncated records relation of a kind with an any-kind reference projects `ref_kind__<name>` verbatim beside a `constant` sibling, and its `ref_index__<name>` is the `record_index` of the target in the kind the row names, `NULL` when that target has no row on the truncated spine (created after T: non-conformant input, which the re-derivation answers totally).
25. Beside a tracked any-kind reference, the truncated relation at T splits the as-of history value: `ref_kind__` the text before the first colon, `prop__` the text after; all three `NULL` for a `NULL` value or a value with no colon.
26. A windowed export of the spanning fixture (which carries an any-kind reference) over at least two windows completes without error, and at each horizon the engine kind's truncated records relation carries `ref_kind__<name>`.

**Membership (§ Membership grain identity and order; § Locating membership tables)**

27. A membership grain table is ordered by `record_id`, then `join_index`; two rows joining at one instant keep their `join_index` order.
28. `from: join_index` projects the contract column; a membership table keyed on `[owner, join_index]` loads.
29. A membership table, for an edge and for a membership grain's source alike, is found by its entry's `record_kind` and `property`, never its name: a type named `engine` with a collection resolves its own table, not an `engine__<k>` kind's (the vendored schema forbids the type name `engine`, so this example is expressible only on a schema-invalid emit; its test uses one, and the property it tests is location by sidecar entry, not by name). A membership `fk` with no `property` on a kind owning several collections is refused, listing them (a membership grain's source always names `property`; parse refuses it otherwise).
30. A membership edge whose member kind is not in `member__<f>__kind`'s `references_kinds` is refused at validation, reading no data.
31. A point-in-time (`as_of`) membership FK locates its table under the destination kind and checks the `member_path`'s terminal kind as the member: a valid one loads, and one whose terminal kind is not a declared member kind is refused.
32. A reference field is identified by its `member__<f>__kind` column's `references_kinds`; several fields with no `member_field` are refused.

**Domain notice (§ Domain notice)**

33. A records `filter` value outside `enum_domains[kind][p]` raises one `predicate-value-outside-domain` notice per outside element, in config order.
34. A filter on `prop__state__<L>` is checked against the lifecycle's declared states.
35. A filter on `origin` is checked against the type's origin ids; on an engine kind against `engine`. On a type with an author property `origin`, the key `origin` is the contract column and `prop__origin` the property.
36. A filter on `ref_kind__<name>` is checked against the sibling's `references_kinds`.
37. A `history_point` `value` outside its property's domain raises the notice.
38. A scalar or wholly-outside list says the table will be empty; a partly-outside list says the element contributes no rows.
39. A value inside the domain that no row holds raises nothing; a column with no declared domain is not checked.
40. The notice never changes output or exit code; its code is `predicate-value-outside-domain`, and `discriminator-value-unobserved` is no longer emitted (by dimensional, source or streaming) or registered.

**SCD-2 and windowing (§ SCD-2 per-version reads; § Windowing reading)**

41. On a type-2 table, a tracked any-kind reference reads per version as the id portion of its history value, equal to its records-column form on the current version.
42. On a type-2 table, a column reading `ref_index__<p>` or `ref_kind__<p>` (through `from`, a `derived` value rendering such as `value_map`, or `date_ref`) with a tracked sibling raises `ExportError` (`Scd2TrackedSiblingRefused`) before any SQL, naming the table, the column and the sibling and stating the remedy; with an untracked sibling it reads per record.
43. `ref_kind__<p>` or `ref_index__<p>` in a `key` is admitted when its sibling is `constant` and refused when its sibling is tracked.
44. `from:` or a filter key naming `ref_kind__<p>` or `ref_index__<p>` is refused by `SliceOnlyColumnRefused` when its sibling is `slice_only`, naming both columns, and so is a `key` column reading one; on a fixed reference as on an any-kind one.
45. `origin`, `origin_number` and `record_index` in a records `key` are admitted; `join_index` in a membership `key` is admitted.
46. An FK into a records dimension filtered on `constant` columns or `origin` is horizon-invariant; into one filtered on a tracked column or on `active`, or into a non-records grain dimension, it varies — refused in a `key`, and its table delivered `upsert`.

**Contract-added columns (§ Contract-added columns)**

47. `origin`, `origin_number`, `ref_kind__<p>` project through `from:` with their contract values.
48. `derived: value_map` over `origin` relabels each origin id and maps unmapped ids to `NULL`.
49. A `history_interval` fact over `state__<L>` yields one row per state interval, `value` the state name (`NULL` on the interval before a lifecycle that did not start at creation), `lead_sim_time` `NULL` on each record's last interval.
50. A config reading `prop__entered__<L>` under its default class is refused by `SliceOnlyColumnRefused`.
51. A history grain over a tracked any-kind reference projects `value` as `<kind>:<id>` verbatim.

**`init` (§ `init` proposal)**

52. Stubs come in order: the `keys` block, each type in name order followed by its journey facts in lifecycle order, then each engine kind in name order.
53. A type's stub is `dim_<T>` or `fact_<T>` by its declared role; a `dim_<T>` stub is type-2 exactly when a column it proposes is tracked, so a dimension whose only tracked columns are lifecycle or reference columns is type-1 (Decision 25).
54. Each lifecycle `L` of type `T` yields an active `fact_<T>_<L>` journey fact over `state__<L>`, keyed `[<T>_id, entered_sim_time]`, its `<T>_id` column an `fk` to `dim_<T>` when `T` is a dimension and `from: record_id` otherwise.
55. Each engine kind yields a commented-out stub with no active name, its description beside it.
56. No active table name contains `engine__` or any `__`.
57. Every records stub proposes its kind's payload and presentation columns except `slice_only` columns (one notice each) and reference columns, and proposes no `ref_kind__`, `ref_index__` or `origin_number` column; a `dim_<T>` stub proposes none of its type's lifecycle columns, and a `fact_<T>` stub keeps them.
58. A type with more than one origin entry gets `{name: origin, from: origin}`, its comment listing each origin id with form and name; a single-origin type does not.
59. A fixed reference to a dimension-role kind gets an `fk` candidate named `<p>_id` with `path: [prop__<p>]`; to a fact-role kind a `correlation` candidate.
60. An any-kind reference gets one `fk` candidate per dimension-role kind in `references_kinds`, named `<p>_<kind>_id`, and a `correlation` plus `ref_kind__` candidate when any listed kind is fact-role.
61. A membership reference field gets one `fk via: membership` candidate per dimension-role member kind, with `property` and `member_field`; `elem__` columns get none.
62. A type-2 stub carries no edge candidates.
63. A proposed name equal to an earlier stub's makes the later stub commented out with a collision note.
64. The active part of `init`'s output on the spanning fixture loads and exports to DuckDB and CSV without error.
65. `init` output is identical across two runs on one emit.

**Tests, ledger, QA gates (§ Tests and the port ledger)**

66. The `dimensional` area of the port ledger is empty, and every ledger entry the port makes pass is removed.
67. No test under `tests/exporters/dimensional/`, and no dimensional case of the CLI `init` / `export` tests, builds an emit other than through `write_emit`: none writes a `run.duckdb` table or a `base.json` by hand (a scratch in-memory table that one column expression is evaluated against is not an emit).
68. C12's `engine_written` clause on a booking-capacity type's membership tables is exercised by a positive fixture and fails on a negative variant: removing the field fails C1 and C12 (the vendored schema requires it); changing it fails C12 only.
69. The refs gate passes on a dimensional dataset whose FK points into a filtered dimension, and fails on a dataset with a dangling FK.
70. The trace gate passes on a type-2 dimension that versions a tracked any-kind reference, recognising it from the bundle sidecar's `references_kinds` on that `prop__<name>` entry, and fails when a version row carries an id the history never held.
71. The refs and trace gates read a dimension's elected surface from the config's `keys` entry for its kind alone: on a dataset whose config elects `record_index` for a kind, refs passes and trace reads `record_index` keys.

**SCD-2 version boundaries (§ SCD-2 version boundaries)**

72. On a type-2 table, a record's versions start at exactly the distinct change instants of the tracked columns the table projects (through `from`, a `derived` value rendering, or an instant- or parse-shape `date_ref`); a change of a tracked column of the kind that the table does not project (a lifecycle's `state__<L>` or `run__<L>`, an author property) starts no version. On the security-logs-shaped emit, `init`'s type-2 stub, exported unedited, holds 3 versions per record where the kind's whole tracked set gives 63.
73. When a tracked any-kind reference projected on a type-2 table changes kind but keeps its id, and no other projected tracked column changes at that instant, no version starts there: the version before runs to the next version's `valid_from`, or stays open.
74. No two consecutive versions of one record on a type-2 table carry the same source value in every projected tracked column (on both claim emits of Decision 31); two versions whose rendered values collide still both emit.
75. A type-2 table that projects no tracked column is refused by `Scd2NeedsHistory` before any SQL, naming the table and stating the remedy, also when its kind has tracked columns.
76. Compiled over the truncated tape at a horizon T, a type-2 table holds exactly the full export's versions that start at or before T, each with the same `valid_from`, the last one open, on both claim emits (the merge included).
