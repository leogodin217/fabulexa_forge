---
status: draft
---

# Reader, conformance and fixtures over declared record types

The reader, the conformance suite and the test-fixture builder speak the
vendored contract's declared-record-types shape: one records table per declared
type and per engine kind, the `types` / `lifecycles` / `engine_kinds`
registries, the origin and any-kind-reference columns, `join_index`, and
conformance C1–C13 plus C15–C20. The four-kind input (sub-types, the
`record_roles` object, the sub-type column partition, partitioned presentation
keys) is gone from the contract, so every forge surface that consumed it is
deleted, in every mode. Tests that cannot pass until their mode is ported are
carried by one checked ledger of strict expected failures.

---

## Problem

The repo vendors a contract whose emits forge cannot read.

**The reader is built around four kinds.** `Sidecar.from_raw` parses
`record_roles`, `sub_type_columns` and partitioned `presentation_keys`, which
the vendored schema now refuses. `Sidecar.subtype_values(kind)` derives a
kind's sub-types from an `enum_domains[kind]["<kind>_type"]` entry — but under
the vendored contract `<type>_type` is an ordinary author property name, so the
oracle would invent sub-types out of an author's data. The reader parses none
of `types`, `lifecycles`, `engine_kinds`; `ColumnSpec` and `TableSpec` carry
none of `engine_written`, `engine_owned`, `references_kinds`,
`references_kind_column`, `ids_of_kind_in`; the records-column taxonomy calls
`origin`, `origin_number` and `ref_kind__<name>` unclassified, so every
conformant emit is loud at every call site. The version gate admits only the
previous format.

**Conformance checks a contract that no longer exists.** C12 checks the actor
role object; C14 checks the sub-type column partition. C17 (reference
resolution), C18 (lifecycle state), C19 (origin and links) and C20 (join order)
are not implemented. C3, C4, C5, C6, C7, C9, C11, C13 and C15 changed meaning —
C9, for example, now admits a pinned id with no row, and C5's records prefix
gained `origin` and `origin_number`.

**No test can build an emit.** Every fixture sidecar passes through
`write_emit`, which schema-validates against the vendored contract; the schema
requires `types`, so construction fails:

```
jsonschema.exceptions.ValidationError: 'types' is a required property
```

On the branch tip 2,692 of 6,461 collected tests fail or error, across every
test area, the reader's own included. And the fixture side is only half
contained: `write_emit` writes `base.json`, while fixture modules across the
tree write their own DDL, insert rows positionally and hand-count `rows`.
The vendored contract inserts `origin` and `origin_number` at records positions
8 and 9, so every positional insert in the tree is wrong whatever else changes.

**The sub-type axis runs through every mode.** `subtype_values` is read by key
election, the population and selection spines, the dimensional, source, base
and streaming planners and `init` engines, and the playback seam. The config
grammar carries `sub_types` on source tables, source event sources and both
stream shapes, `sub_type` on base rename entries, and a per-sub-type mapping
form on the `keys` election block. Removing the reader surface without
removing its consumers leaves the
package failing mypy strict; keeping the reader surface alive for them is a
compatibility shim.

## Solution

The reader exposes the vendored contract as it is: three typed registries, the
new column and table attributes, a records-column taxonomy that classifies the
new identity columns, a flat presentation-keys view, and the version gate at
the vendored version. Conformance implements C1–C13 and C15–C20 as the contract
states them. Every consumer of a removed input is deleted with it — the
sub-type axis leaves the reader, the config grammar, key election, every mode's
planner and `init`, and the playback API in one change — leaving each mode on
the whole-kind path it already has. One fixture builder writes both files of a
fixture emit from type declarations, deriving shape and never values. A ledger
of strict expected failures carries every test that fails on the branch until
the doc that ports its area removes it.

```
base.json ─► version gate ─► structural floor (tables, branches, registries) ─► Sidecar
                                                    ├─ types() / lifecycles() / engine_kinds() / role_of()
                                                    ├─ ColumnSpec + engine_written, references_kinds, …
                                                    ├─ TableSpec + engine_owned, engine_written
                                                    ├─ presentation_keys()  (flat, one claim per kind)
                                                    └─ documentation()      (+ origin / ref_kind__ / join_index strings)
records_column_role ─► identity ∋ origin, origin_number, ref_kind__<name>
run.duckdb ─► Emit ─► validate ─► C1 … C13, C15 … C20   (19 results; C14 vacant)

tests: TypeDecl / LifecycleDecl / EngineKindDecl + named rows ─► write_emit ─► base.json + run.duckdb
       port ledger ─► strict xfail per listed test id, stale ids refused
```

## Affected Subsystems

- **Reader.** Gate at the vendored version. The structural floor extends to the
  three registries. `Sidecar` gains `types()`, `lifecycles()`, `engine_kinds()`
  and `role_of()`; loses `record_roles()`, `sub_type_columns()` and
  `subtype_values()`. `ColumnSpec`, `TableSpec` and `BranchEntry` carry the new
  attributes verbatim. The presentation-keys view becomes flat — one claim per
  kind — and its coherence clauses follow the vendored coupling table; the
  union-safety algebra (`union_safe`, `combined_claim`) is deleted because the
  contract no longer states it and its only consumers combined sub-type
  populations. The row census drops `sub_type_rows`. The taxonomy classifies
  `origin`, `origin_number` and `ref_kind__<name>` as identity; the
  structural-temporal surface answers `origin` and `origin_number` as set once.
  The documentation view's pinned structural strings follow the contract's
  block. The slice-only predicate loses its sub-typed-discriminator carve-out.
- **Conformance.** `validate` returns nineteen results, C1–C13 then C15–C20. C1
  validates the unmodified vendored schema (the unknown-top-level carve-out
  retires: the schema's top level is now open). C12 is rewritten as the
  structural registry check; C14 is deleted; C17–C20 are new; C3–C7, C9, C11,
  C13 and C15 follow the vendored procedure. C11 and C13 lose their
  no-flags skip guard.
- **Configuration grammar.** `RenameEntry.sub_type` (base), `SourceTableDecl.sub_types`,
  `SourceEventSourceDecl.sub_types`, `KindStream.sub_types` and
  `MembershipStream.sub_types` are removed. A config that still carries one is
  refused at load as an unknown key. The `keys` block's value narrows to a
  surface name on both `ExportConfig` and `StreamConfig`; the per-sub-type
  mapping form is refused at load by the value's type.
- **Key election.** Populations are kinds. The sub-type population domain, the
  mixed-identity and union-safety gates across one kind's populations
  (`ElectionMixedIdentity`, `ElectionUnionUnsafe`, the edge union check), the
  per-row population resolution through the records-spine discriminator, and
  the per-sub-type election-menu proposals are deleted. A kind-targeted edge
  column into one kind is single-surface; the type rule for a column spanning
  kinds (a junction member column) stays, over each member kind's one elected
  surface. Left uncalled with them and deleted: the synthesized key spaces
  (`ElectedPopulation.key_space` and the `record_id` / `record_index`
  constants that fed `union_safe`), the population spine
  (`build_population_spine_sql`, and the spine parameter of the elected-key
  uniqueness check), and the sub-type-subset uniqueness guards in source and
  base, whose only subject was a subset of one kind — base's whole-kind
  self-identity guard stays. One rule lived inside the edge union check without
  being a union rule: `ElectionPresentationUndeclared`, which refuses electing
  or publishing `presentation_id` on a kind with no `presentation_keys` claim
  (a dimensional FK's `target_key: presentation_id`, a stream publishing a
  non-elected `presentation_id`). It is kept and runs on every kind target —
  today it runs only on sub-typed targets, so a flat target was never checked.
- **Exporters (dimensional, source, base, streaming).** Every sub-type fan-out
  — dimensional per-sub-type dimension stubs and population splits, source and
  base `sub_types` population selection, the streaming `route_table` leaf set
  to a sub-type value (Debezium's `source.table` under
  `table_identity: source_table`, and the per-leaf value schemas playback
  renders from it) and owner sub-type selection, every `init` engine's
  sub-type proposal — is deleted; the `route_table` leaf is the kind. Each
  mode keeps its whole-kind path, which a kind with no sub-types already
  takes. Dimensional `init` proposes a table for every key of `types()` and
  `engine_kinds()`, in name order (it read `record_roles.kinds()`), with its
  role from `Sidecar.role_of(kind)`; its flat-fact
  `SELECT DISTINCT prop__<kind>_type` fan-out is a discriminator rule and is
  deleted. No mode is changed to present a new column: the
  columns the contract adds pass through each mode's existing dispatch for
  their role — engine-written `prop__` columns as payload, `origin`,
  `origin_number` and `ref_kind__<name>` as identity, `join_index` as
  whatever the mode's membership handling does with a column it does not
  name — unvetted, until that mode's port settles their presentation.
- **Playback.** `RecordAtom.sub_type`, `MembershipAtom.owner_sub_type`,
  `RecordAtomSelection.sub_types` and `MembershipAtomSelection.owner_sub_types`
  are removed, with the per-event sub-type stamp. An atom is one kind. This is
  a breaking change to the playback API.
- **Derivations.** The truncated tape builds its `Sidecar` from the registries
  verbatim — they are fixed for the run, so truncation never changes them — and
  no longer passes the removed registries. Its records relation carries
  `origin` and `origin_number` verbatim, beside `fork_path`, `record_id` and
  `record_index`: both are set once at creation, so every row the tape keeps
  holds at T the value it holds at the slice.
- **Corrupters.** The "undeclared actor sub-type" impact is deleted with the
  `record_roles` it read. The base-emit writer renders every table and column
  attribute the reader's descriptors carry, so a corrupted emit keeps
  `engine_owned`, `engine_written`, `references_kinds`,
  `references_kind_column` and `ids_of_kind_in` — without them every
  corrupted emit would fail C1, since the schema requires `engine_owned` on
  every records and membership entry.
- **Test infrastructure.** The fixture builder owns both files of a fixture
  emit and derives their shape from declarations. A port ledger carries the
  branch's expected failures.

## What Doesn't Change

- **The reader's posture.** Open is light (gate, then structural floor, never
  conformance); the sidecar drives all discovery; descriptors carry declared
  values verbatim and one accessor narrows each enum-valued member; the reader
  reads, conformance judges.
- **`Emit`, the two query surfaces, the faithful-read SQL builders, the
  session-zone pin.** Their contracts are unchanged.
- **C2, C8, C10, C16 and the codec.** Their clauses are unchanged by the
  vendored procedure. `to_csv_text` keeps its four types.
- **Conformance posture.** A failure is a `CheckResult`, never an exception;
  checks are exhaustive where the contract samples (C6, C13's genesis clause);
  messages are deterministic.
- **What modes present.** No mode is changed to present anything. A column
  the contract adds reaches a mode's output only through that mode's existing
  dispatch for its role (§ Affected Subsystems → Exporters), unvetted — no
  hold-back gate filters it, because every such gate would be deleted by the
  port that decides the column's presentation. Deciding how lifecycle state,
  capacity and booking columns, parent links, `origin`, `origin_number`,
  `ref_kind__<name>` and `join_index` present, and presenting the any-kind
  reference graph, several tables from one type split by state, and the
  reshaped defect-locator grammar, are each their mode's port.
- **The derivations layer's folds.** The truncated tape's `ref_kind__<name>`
  columns (reconstructed at T for a tracked any-kind reference, verbatim
  otherwise), its `ref_index__<name>` re-derivation for any-kind references,
  and the reference pathfinder's any-kind edges are the derivations port.
  Until it lands, the truncated tape's column-list agreement holds for every
  records table except one carrying an any-kind reference — an engine kind's
  only — and opening the tape over an emit with such a table fails; the
  tests that reach it are ledgered under the derivations area.
- **The corrupter operations and the defect manifest grammar.** Their
  adaptation to the registries, to `engine__` kind names and to the new
  semantic clauses (C17–C20 as breakable guarantees) is the corrupters port.
  The base-emit writer's attribute carriage is not: it is § Semantics →
  Corrupted-emit attribute carriage.
- **Example configs, recipes, dataset packs and the dataset manifest.** They
  are rewritten when the ports finish, against fresh emits.

## Semantics

### Version gate and structural floor

The gate admits exactly `SUPPORTED_BASE_FORMAT_VERSION`, now the vendored
contract's version. The ordering guarantees are unchanged: gate before floor;
a malformed version is a structure error.

The floor extends to the registries, by the floor's existing rule — the keys
without which a frozen descriptor cannot be constructed:

| Member | Floor requirement | Above the floor (C1 / C12) |
|---|---|---|
| `types`, `lifecycles`, `engine_kinds` | present; each a JSON object; each entry a JSON object | registry names matching the author pattern; cross-registry consistency |
| a `types` entry | `key` string; `role` string; `lifecycles` and `collections` arrays of strings; `origins` object of objects; `capacity` null or object | `role` in the enum; `origins` non-empty; `capacity` shape and its conditional `queue` |
| an origin entry | `form` string; `position` integer | `form` in the enum; `parent` / `link` / `step` conditional presence |
| a `capacity` object | `form` string; `queue`, when present, an object with `discipline` and `on_full` strings | enums; `queue` present exactly for `units` |
| a `lifecycles` entry | `key`, `subject`, `initial_state` strings; `states` array of objects | the initial state is one of the states; names distinct |
| a state | `name` string; `terminal` and `occupies` booleans | `deactivates_record` present exactly on terminal states |
| an `engine_kinds` entry | `role`, `description` strings; `machinery` boolean; `collections` array of strings | `machinery` is `false`; `role` in the enum |
| a branch | the existing floor (`fork_path`, `parent`, `slice_at`) | `replication` present and matching its pattern |
| a column / table | the existing floor | every new attribute; mis-typed optional attributes parse as absent, as today |

A sidecar below the floor raises `SidecarStructureError` naming the registry,
entry and member. An optional registry member that is present but
mis-typed — an origin entry's `name`, `parent`, `link`, `step` or `copies`, a
queue's `shared_by`, a state's `deactivates_record`, any `description` —
parses as absent, as a column's does; C1 reports it. Enum-valued members (`role`, `form`, a capacity `form`,
`discipline`, `on_full`, `engine_written`) are carried verbatim as strings:
C1 must be able to see an out-of-enum value, so the parse never rejects or
coerces one.

### Registries

| Question | Answered by |
|---|---|
| Which types does the scenario declare, and how is each read? | `Sidecar.types()` — `{name: TypeEntry}` in name order |
| Which lifecycles exist, what states, which type runs each? | `Sidecar.lifecycles()` — `{name: LifecycleEntry}` in name order; `{}` when none |
| Which engine kinds does this emit carry? | `Sidecar.engine_kinds()` — `{name: EngineKindEntry}` in name order; `{}` when none |
| Is kind K a dimension or a fact? | `Sidecar.role_of(K)` — `types[K].role` for a type, `engine_kinds[K].role` for an engine kind |
| Which origin entry made a row? | `TypeEntry.origins[row.origin]` — the row's `origin` value is the key, never parsed |
| Which order do a type's parent-link columns take? | `OriginEntry.position` ascending — the origin-id key order of `origins` carries no meaning |
| Is a table or column engine-written? | `TableSpec.engine_owned`, `TableSpec.engine_written`, `ColumnSpec.engine_written` — never a name match |
| What kinds can an any-kind reference or member reference name? | `ColumnSpec.references_kinds` (sorted, possibly empty); the per-row kind column is `ColumnSpec.references_kind_column` |
| Which records table do a membership element's ids belong to? | `ColumnSpec.ids_of_kind_in` names the owning kind's `prop__` column whose value is that kind |
| Is this branch paired with a branch of another emit? | `BranchEntry.replication` |

`role_of` is the one narrowing point for a role, as `temporal_class` is for a
class:

| Condition | Result |
|---|---|
| K is a key of `types` | `types[K].role`, narrowed to `Role` |
| K is a key of `engine_kinds` | `engine_kinds[K].role`, narrowed |
| K is a key of both | the `types` answer; C3 fails the emit |
| K is in neither | `KeyError` naming K |
| the declared role is outside `{"dimension", "fact"}` | `RegistryValueError` naming K and the value, directing the caller to `fabulexa-forge validate` |

Registry descriptors are slice-stable by the contract's "fixed for the run"
rule: a type with zero rows still has its entry, a lifecycle no row has started
still has its states. No accessor narrows a registry to observed rows.

### Records-column taxonomy and the structural-temporal surface

| Column name | Role |
|---|---|
| `fork_path`, `record_id`, `record_index`, `origin`, `origin_number` | `identity` |
| `ref_index__<name>`, `ref_kind__<name>` (prefix match) | `identity` |
| `presentation_id` | `presentation` |
| `created_sim_time`, `active`, `deactivated_at`, `last_mutation_sim_time` | `lifecycle` |
| `prop__<name>` (prefix match) — engine-written columns included | `payload` |
| anything else | no role (`None`), loud at every call site |

This follows the contract, which classes `record_index`, `origin`,
`origin_number`, `ref_kind__<name>` and `ref_index__<name>` as identity columns.
No new role exists, so every existing dispatch site keeps its exhaustive
handling; a mode that presents only `record_id` among identity columns drops
the new ones, which is a faithful reshape and not a presentation decision.

The mutability half of the structural-temporal surface adds `origin` and
`origin_number` to the set-once structural columns. `ref_kind__<name>` resolves
through its sibling `prop__<name>`'s sidecar answer, as `ref_index__<name>`
does. The instant vocabulary is unchanged; `join_index` carries no instant.

### Presentation keys

The block is flat: one `key` claim per kind whose records table carries
`presentation_id`. The view stays strict on read and lazy. Its coherence
clauses:

| Clause | Rule |
|---|---|
| Kind membership (both directions) | a kind appears iff its `records__<kind>` table carries `presentation_id` |
| Entry shape | each entry is exactly `{"key": …}`, and the claim carries `unique_within`, `branch_stable`, `slice_stable` and `key_space` |
| Scalar–key-space coupling | `counter` → `emit` / `false` / `false`; `record_index` → `branch` / `false` / `true`; `uuid` and `record_id` → `branch` / `true` / `true` |
| Key-space shape | `prefix`, `width` and `start` present iff the class is digit-rendered (`counter`, `record_index`); `gaps` only on a digit-rendered class |

An incoherent present block raises `PresentationKeysInvalidError` naming the
kind and clause; absence is "no claims". The rollup clause, the sub-type domain
clause and the union-safety algebra are deleted.

### Documentation view

The pinned structural strings are the contract's block verbatim: the records
family gains `origin`, `origin_number` and `ref_kind__<name>`, the membership
family gains `join_index`. `ref_kind__<name>` binds `<name>` exactly as
`ref_index__<name>` does. A lifecycle state's gloss is
`enum_options(type, "state__<L>")` — the state column is an ordinary
closed-domain column, so no lifecycle-specific documentation surface exists.

### Slice-only policy

`slice_only` membership is the column's declared class alone. The carve-out
exempting a sub-typed discriminator (`prop__<K>_type` with non-empty
`subtype_values`) is deleted with the discriminator: a `prop__<type>_type`
column is an ordinary author column and is refused like any other `slice_only`
column. Every reader of the carve-out moves to the plain predicate: the
truncated tape, dimensional lookup and slice-only filter-key validation, base
planning, streaming `init` and playback selection. Every engine-written column carries its class in the sidecar; a
lifecycle's `entered__<L>` column is mutable and untracked, so its class is
`slice_only` and every surface refuses it, per the standing decision.

### Conformance

`validate(emit)` returns nineteen `CheckResult`s in order C1–C13, C15–C20.
`run_check(emit, "C14")` raises `ValueError` as for any unknown id; there is no
C14 placeholder result. Every check below is exhaustive.

| Check | Class | Asserts (forge notes) |
|---|---|---|
| C1 | structural | `base.json` validates against the unmodified vendored schema. The schema's top level is open, so an unknown top-level member validates; no warning is recorded |
| C2 | structural | unchanged |
| C3 | structural | `history` exists; no `firings`; no name is a key of both `types` and `engine_kinds`; every records and membership entry's `record_kind` is a kind, and `engine_owned` equals membership of `engine_kinds`; name composition; every kind has its records table and exactly its `collections` as membership tables; every `references` and `references_kinds` entry is a kind; `references_kind_column` names `ref_kind__<n>`, the next column; `ids_of_kind_in` names a column of the owning kind's records table |
| C4 | structural | `history` columns 1–6 and no others; every membership table begins `(fork_path, record_id, joined_sim_time, left_sim_time, join_index)` with the pinned types |
| C5 | structural | `(fork_path, record_id)`; optional `presentation_id` at 3; the lifecycle prefix; then `record_index` BIGINT, `origin` VARCHAR, `origin_number` BIGINT; then `prop__<n>` columns each followed by its identity columns — `ref_kind__<n>` VARCHAR then `ref_index__<n>` BIGINT for an entry carrying `references_kind_column`, an optional `ref_index__<n>` otherwise; no `created_by_*` / `deactivated_by_*` name |
| C6 | semantic | every series round-trips (exhaustive). A fixed reference compares as today. An any-kind reference compares `history.value` against `ref_kind__<n>` + `":"` + `prop__<n>` as text |
| C7 | semantic | `deactivated_at` NULL iff `active`; `(prop__<n>, ref_index__<n>)` together per fixed reference with a sibling; `(prop__<n>, ref_kind__<n>, ref_index__<n>)` together per any-kind reference; member reference pairs together |
| C8 | structural | unchanged |
| C9 | semantic | per pinned `(type, label, id)`: `records__<type>` exists (absence fails); at most one row on the branch carries the id; a row that does has `created_sim_time ≤ slice_at`. Zero rows conforms |
| C10 | semantic | unchanged |
| C11 | semantic | forward: every `(kind, property)` in `history` maps to a records table of that kind and a `prop__` column flagged `true` — a history kind with no records table fails; converse unchanged. No skip guard |
| C12 | structural | the vendored registry-consistency procedure, read from the sidecar alone: types, their lifecycle columns, origin positions and links, capacity and booking blocks, collections and their `engine_written`, no stray `engine_written` or `__` property; lifecycles; engine kinds (no `engine_written` on their tables or columns). The contract's "`role` null iff `machinery`" clause is not run: the floor refuses a non-string `role` at open, and C1 and C15 hold `machinery` to `false`, so the clause has no input it could fail |
| C13 | structural + semantic | the pairing, enum and implications on every records `prop__` column; neither attribute on `origin`, `origin_number`, `ref_kind__<n>`, `ref_index__<n>` or membership `join_index`; the genesis row for every record of every tracked column (exhaustive). No skip guard |
| C15 | structural | `surface == "published"`; no `projection`; no `rule_docs`; every `engine_kinds` entry `machinery: false`; no column entry carries `hidden` |
| C16 | semantic | unchanged |
| C17 | semantic | the vendored reference-resolution procedure: every non-NULL fixed or any-kind reference resolves to exactly one row of its target table on the same `fork_path`, whatever `active`, whose `record_index` equals `ref_index__<n>` where the column has that sibling (C5 makes a fixed reference's `ref_index__<n>` optional); an any-kind row's kind is in `references_kinds`; `ids_of_kind_in` element ids resolve; every `member__<f>__kind` value is in its `references_kinds` |
| C18 | semantic | the vendored lifecycle procedure over records, `history` state rows, `roles__bound` / `roles__output` runs, and `engine__decision` / `engine__waiter` lifecycle references |
| C19 | semantic | every type row's `origin` is a key of its type's `origins`; link columns non-NULL exactly on the declaring entry's rows; `origin_number` NULL exactly on listed rows; `(origin, origin_number[, link])` unique per entry on the branch; engine rows carry `origin == "engine"` |
| C20 | semantic | per membership table, branch and owner: `join_index` is `0..n-1` without gap or repeat, and `joined_sim_time` does not decrease as it rises |

The class column is the contract's; it is documentation for the corrupters
port (which semantic clauses a defect may break) and introduces no field on
`CheckResult`.

Data-reading checks keep the existing catalog-probe rule: an object the sidecar
names but the catalog lacks is a C2 failure plus a recorded skip, never a raise.
C9's "`records__<type>` exists" is the one require-exists exception, as today.
C18's `engine__decision` / `engine__waiter` clauses range over those tables'
rows; an emit without them satisfies the clauses vacuously, with no skip. A
sidecar entry for either table that lacks a column those clauses read
(`prop__lifecycle`, `prop__run`, `prop__subject`, `ref_kind__subject`) fails
C18, naming the table and column.

A decision or waiter row in C18's range whose subject cannot carry the
comparison fails C18 for that row, naming the table, the row's `record_id` and
the reason; the run bound is not evaluated for it:

| Row condition | C18 result |
|---|---|
| `ref_kind__subject` is not a key of `types` (an engine kind, or NULL) | fail — "subject is not a type" |
| no row of `records__<ref_kind__subject>` on the row's `fork_path` has `record_id == prop__subject` | fail — "subject row absent"; C17 fails the same row, by intent |
| `prop__lifecycle` is not in `types[ref_kind__subject].lifecycles` | fail — "lifecycle not run by subject" |
| otherwise | `1 <= prop__run <= ` the subject row's `prop__run__<prop__lifecycle>` |

### Removing the sub-type axis

**Rule.** A surface whose input the vendored contract removed is deleted, with
its config fields, its errors, its notices and its tests. A surface left
uncalled by the deletion is deleted too. A consumer of a replaced reader
surface moves to the replacement with the same meaning. Nothing is stubbed,
renamed into dormancy or kept for a later port.

| Surface | Deleted | Remains |
|---|---|---|
| Reader | `record_roles()`, `RecordRoles`, `sub_type_columns()`, `SubTypeColumns`, `subtype_values()`, the partitioned presentation-keys types and methods, `union_safe`, `combined_claim`, `BranchCensus.sub_type_rows`, the discriminator carve-out | `role_of()` and the registries |
| Conformance | C12 (role registry), C14 | C12 (registry consistency) |
| Config grammar | `RenameEntry.sub_type`; `sub_types` on `SourceTableDecl`, `SourceEventSourceDecl`, `KindStream`, `MembershipStream`; the `keys` mapping form `<kind>: {<sub_type>: <surface>}` and its flat-kind load error | every other field; `keys` as `<kind>: <surface>` |
| Key election | the `(kind, sub_type)` population domain, the mixed-identity and union-safety gates, per-row population resolution through the discriminator, per-sub-type menu lines, the synthesized key spaces and the population spine | one population per kind; the elected surface per kind; the cross-kind junction member type rule; `ElectionPresentationUndeclared`, run on every kind target |
| Dimensional | per-sub-type stubs and population splits in `init`; the sub-type fan-out; `record_roles` reads | whole-kind stubs; role from `role_of`; `source.filter` on any column (several tables from one type) |
| Source / base | `sub_types` population selection and its gates; the discriminator `IN` filter; `RenameEntry.sub_type` and the `rename_no_sub_type` validator that only ever refused it (base never split a kind into tables) | one population and one base table per kind; the constant-gated `where` |
| Streaming | the sub-type `route_table` leaf, owner sub-type selection, `init` column trimming by sub-type, and `init`'s `topic_illegal` status (only a sub-type name could fail the topic grammar) | one stream per declared population, its `route_table` leaf the kind; `where` |
| Playback | `sub_type` / `owner_sub_type` on atoms, `sub_types` / `owner_sub_types` on selections, the per-event sub-type stamp | one atom per kind; record-id and property selection |
| Derivations | the removed registries in the truncated tape's `Sidecar` | the registries, carried verbatim; `origin` and `origin_number` verbatim in the truncated records relation |
| Corrupters | the "undeclared actor sub-type" impact | every other impact; the base-emit writer, carrying the new attributes |

**The atom.** The binding sub-type atom decision defined the atom as `(kind,
sub_type)`, degenerating to `(kind)` when no discriminator exists. Under the
vendored contract no discriminator exists, so the atom is the kind — a declared
type or an engine kind. That decision is superseded: the atom is the kind;
splitting a kind into several output tables is an author filter on its columns.

### Corrupted-emit attribute carriage

The corrupter base-emit writer copies the sidecar's top level verbatim — the
three registries, `enum_domains`, `pinned_ids`, `presentation_keys` and
scenario prose pass through untouched — and renders `tables[]` from the
reader's table and column descriptors. It renders every attribute those
descriptors carry: each table entry's `engine_owned` and `engine_written`, and
each column entry's `engine_written`, `references_kinds`,
`references_kind_column` and `ids_of_kind_in` beside the attributes it renders
today. A descriptor member that is `None` renders no key. The rule is the
writer's existing one, extended to the new members: a descriptor attribute
present in the input is present in the output.

| Input entry | Written entry |
|---|---|
| records or membership table, `engine_owned: false` / `true` | the same `engine_owned` |
| author-type membership table with `engine_written` | the same `engine_written` |
| column with any of the four new attributes | each present attribute, verbatim; `references_kinds` in its sorted order |
| a column `schema_drift` renames, retypes or drops | the writer's existing handling of that column's entry; the new attributes ride with it exactly as its other attributes do |

The registries are fixed for the run, and no corrupter adds, removes or renames
a kind or a table, so the copied registries stay consistent with the rendered
tables: a corrupted emit passes C1, C3 and C12 whenever its input did and its
operations leave column names and types alone. Which semantic clauses each
operation breaks under C17–C20 — and how the defect manifest names them — is
the corrupters port.

### The fixture builder

One builder writes both files of a fixture emit. A test declares types, engine
kinds and lifecycles, and supplies rows by column name; the builder derives the
shape and writes `base.json` and `run.duckdb` together.

**It derives shape, never values.**

| Derived by the builder | Written by the test |
|---|---|
| each type's records column list in the contract's schema order: the structural prefix, each lifecycle's `state` / `run` / `entered` block, the capacity or booking block, parent links (with `ref_index__`) by origin `position`, the author properties with their identity siblings | every row value, structural ones included: `record_index`, `origin`, `origin_number`, `ref_index__`, `ref_kind__`, lifecycle and capacity values |
| each engine kind's structural prefix; its value columns are declared directly | every `history` row, creation-seed rows included |
| `engine_written`, `references`, `references_kinds`, `references_kind_column` and the temporal pair on every derived column — the pair from the default table below | any override of an engine-written column's temporal pair the contract lets a scenario change |
| the `types`, `lifecycles` and `engine_kinds` entries, with a type's `collections` derived from lifecycles, capacity form and occupying states, and an engine kind's taken from its `element_columns` keys in the order written | each membership table's element columns, and its rows |
| each lifecycle's `enum_domains["<type>"]["state__<L>"]` entry | every other `enum_domains` entry (merged per kind with the derived ones), `pinned_ids`, `runtime`, `presentation_keys`, scenario prose |
| table order, sorted keys, DDL from the declared types, every table's `rows` count, `surface: "published"` | branches (defaulting to the single trunk entry) |

**Lifecycle order.** The `lifecycles` argument is the scenario's `lifecycles:`
block, in its order. A type's lifecycle columns, and its `types[T].lifecycles`,
follow that order restricted to the type; `TypeDecl.lifecycles` must list the
same names in the same relative order, or construction refuses it.

**Default temporal pair.** The contract fixes the tracking of some
engine-written columns and leaves the rest a default whose class depends on
whether anything in the run writes the column after creation — a fact about the
run, not the column. The builder pins one default per column, choosing
`slice_only` wherever the contract does not state the column is never written
after creation (the contract's honest direction: under-claim `constant`, never
over-claim it):

| Engine-written column | `history_tracked` | `temporal_class` | Overridable |
|---|---|---|---|
| `state__<L>`, `run__<L>` | `true` | `tracked` | no — always tracked |
| `entered__<L>` | `false` | `slice_only` | yes |
| a parent link `<link>` | `false` | `constant` | yes, within `constant` — the contract pins it immutable |
| `capacity__units`, `capacity__queue` | `true` | `tracked` | no — always tracked |
| `capacity__allocated` | `true` | `tracked` | yes |
| `capacity__retiring` | `false` | `slice_only` | yes |
| `booking__next_opening` | `true` | `tracked` | yes |
| `booking__slot_interval`, `booking__horizon`, `booking__min_lead`, `booking__discipline`, `booking__window`, `booking__retiring` | `false` | `slice_only` | yes |

An override replaces the pair for one property and must satisfy the
contract's implications (`tracked` ⇒ `true`; `slice_only` ⇒ `false`).

Values are never derived because a test asserts on them: a fixture whose
`record_index` or seed rows were computed by the builder hides the values under
test and makes the builder a second producer forge must keep correct.

**Construction nets.** At construction the builder refuses, naming the item:
a row that omits a column of its table or names an unknown one; a row for an
undeclared table; a type or lifecycle name outside the author pattern; a
lifecycle not listed by exactly one type; an origin whose parent is not a
declared type; a reference whose target is not a declared kind; a type's
`element_columns` whose keys differ from its derived collections; a
`TypeDecl.lifecycles` out of the `lifecycles` argument's relative order; a
`temporal_overrides` key that is not an engine-written property of the type,
that names a column the default table marks not overridable, that gives a
parent link a class other than `constant`, or whose pair violates the
implications; an `extra` member the builder
derives or takes as its own argument (`base_format_version`, `surface`,
`branches`, `tables`, `types`, `lifecycles`, `engine_kinds`); an `extra`
`enum_domains` entry for a `(type, property)` pair the builder derives. A
deliberately inconsistent sidecar is a `Defect`, never an `extra`. The written
sidecar is validated against the vendored schema. Catalog agreement (C2) and
the records layout (C5) hold by construction.

**Independence.** The builder imports from the package under test only
`SUPPORTED_BASE_FORMAT_VERSION`. It reads the vendored schema from `contract/`
directly and derives schema order from its own reading of the contract — never
from the reader's taxonomy or a conformance check. Its column constructors
check names by that same reading: the identity names are `fork_path`,
`record_id`, `record_index`, `origin`, `origin_number`, `ref_kind__<name>`,
`ref_index__<name>` and membership `join_index`, and `TemporalClass` is the
builder's own literal type. A positive fixture passing
conformance is then two independent readings of the contract agreeing, not a
check validating itself.

**Negative fixtures.** A negative fixture is a consistent declaration plus one
named `Defect`: a transform of the sidecar before it is written, a transform of
the database after it is written, or both. The defect declares whether the
resulting sidecar still validates; a defect that breaks the schema skips
schema validation, and only that. Literal writes remain only for malformed
specimens below the reader's floor (invalid JSON, a missing registry).

**The spanning fixture** exercises every new clause with live input: a
dimension type and a fact type; a lifecycle with a terminal, a non-terminal and
an occupying state, one record never started and one re-started; a type with a
`made_by` origin, its parent link and a `copies` map, beside `listed`,
`generated` and `arrives` entries; a unit-capacity type with its queue and
holders; an engine kind with a fixed reference and an any-kind tracked
reference; an `engine__decision` row naming a type's lifecycle run through
an any-kind `subject`; `roles__bound` and `roles__output` rows; an engine
membership element column carrying `ids_of_kind_in` (the queue's
`elem__eligible`, over its `prop__serves`); a membership table with rows
joining at one instant; `pinned_ids` including a listed id with no row;
`presentation_keys` for one kind. Without the decision, role and
`ids_of_kind_in` rows, C18's role and decision clauses and C17's
`ids_of_kind_in` clause would have no live input.
Negative variants each break one clause, and expect exactly that clause unless
the contract couples two, in which case the expectation names both.

### The port ledger

One checked-in ledger lists, by area, the test node ids expected to fail until
that area is ported. A collection hook marks each listed test as a strict
expected failure.

| Condition | Result |
|---|---|
| a listed test fails or errors (setup included) | reported as an expected failure |
| a listed test passes | the run fails (strict): the port that fixed it removes the entry |
| a listed id's file does not exist, or the file was collected whole and yielded no such id | the session fails at collection, naming the stale id |
| a listed id's file was not collected (it yielded no item), or was narrowed to some of its tests by node id | no effect |
| a listed test is filtered out by keyword, marker or `--deselect` | no effect |
| last-failed selection (`--lf`) is active | listed tests that are collected are still marked; the stale-id check is not run |
| a test module cannot be imported | a collection error; a module is never ledgered whole, and every module stays importable |
| a test exercises a deleted capability | deleted with the capability, never ledgered |

Staleness is judged on the collection as it stands before keyword, marker and
`--deselect` filtering, so those filters never make an id stale. Last-failed
selection is different: pytest narrows a file to its previously failed tests,
and empties a file with none, while collecting it — before any
collection-modify hook sees the items — and it records a strict expected
failure as skipped, never as failed. Under `--lf` the hook therefore cannot
tell a stale id from a narrowed one, so the stale-id check is suspended for
that session. A file is collected whole when it was named by path or found
under a named directory, not narrowed by node id.

The ledger is seeded once, from a full run when the version gate moves, plus
the Kafka rig's run against a broker (the rig skips without one, so where no
broker runs locally its failures are read from CI's Kafka job); every failure
at that moment is listed under its area. This design's later sprints may add
an entry for a test outside the reader, conformance and fixture-builder areas
that their reader change newly fails — a mode test that builds a format-13
`Sidecar` by hand passes at the gate move and fails once the floor requires the
registries — and each such sprint names the entries it adds. Otherwise, after
seeding, an entry is added only by a design that states why. Areas are test areas, one per test
directory, so every failing test has one: reader (`tests/reader/` and the
non-CLI root modules), conformance (`tests/reader/test_conformance_*`),
fixture-builder (`tests/_support/`), dimensional, source, base, streaming and
companion (`tests/exporters/<mode>/`), exporters (the shared modules directly
under `tests/exporters/`: election, keys, notices, query spec, supplements),
playback, derivations, incremental, corrupters, writers, cli (`tests/test_cli*`),
recipes, datasets, integration, and config, compare and qa (none failing at the
seed). This design empties the reader, conformance and fixture-builder areas.
One move is not a port: the checks on the `history_series` fixture
(`TestHistorySeries`, five ids) leave the conformance area for the corrupters
area, in a corrupters test module, because that fixture's only consumers are
corrupters and recipes tests and its format-15 shape is the corrupters port's
to design.

### Invariants

Kept: determinism; version-gating with one literal; integrity preservation;
sidecar-authoritative discovery; total records-column classification; one owner
of the structural-temporal facts; presentation-key claims verbatim and
coherent-or-refused; documentation from one authority; conformance
independence and never-raising.

Introduced:

1. **Registries are verbatim and slice-stable.** The registry descriptors carry
   the sidecar's entries exactly; no accessor infers, narrows to rows, or
   re-derives from names.
2. **Role is read, never inferred.** A kind's role comes from `role_of` alone;
   no surface derives it from table shape, name or data.
3. **No sub-type surface.** No reader, config, election, mode or playback
   surface accepts, derives or emits a sub-type.
4. **Fixtures derive shape, never values,** and the fixture builder never
   imports the code it is used to test, beyond the version literal.
5. **The ledger lists only failing tests.** Strictness and the stale-id check
   keep it exact in both directions.

## Configuration

Authors lose every sub-type field; a config carrying one fails at load as an
unknown key. Where a config split one kind by sub-type, the vendored contract
gives each former sub-type its own declared type, so the split becomes one
declaration per type.

```yaml
# Refused at load: SourceTableDecl has no field `sub_types`
tables:
  - name: staff
    kind: actor
    sub_types: [doctor, nurse]

# Each former sub-type is a declared type with its own records table
tables:
  - name: doctors
    kind: doctor
  - name: nurses
    kind: nurse
```

| Field | Change |
|---|---|
| `RenameEntry.sub_type` (base) | removed |
| `SourceTableDecl.sub_types`, `SourceEventSourceDecl.sub_types` (source) | removed |
| `KindStream.sub_types`, `MembershipStream.sub_types` (streaming) | removed |
| `keys` on `ExportConfig` and `StreamConfig` | value narrows from `KeySurface \| dict[str, KeySurface]` to `KeySurface` |

```yaml
# Refused at load: a keys value is a surface name, not a mapping
keys:
  staff: {doctor: record_index, nurse: presentation_id}

# Each former sub-type is a declared type, elected on its own
keys:
  doctor: record_index
  nurse: presentation_id
```

Union of several types into one table is not offered by this design.

## Interface Contracts

### Reader runtime types

```python
Role = Literal["dimension", "fact"]


@dataclass(frozen=True)
class OriginEntry:
    """One origin entry of a type, keyed in `TypeEntry.origins` by its origin id.

    Attributes:
        origin_id: The entry's id — the value of the `origin` column on its rows.
            Opaque: never parsed.
        form: Declared form, verbatim ("listed", "generated", "arrives", "made_by").
        position: The entry's index in the type's origin list; parent-link columns
            follow ascending `position`.
        name: The stream's or named generated entry's name; None otherwise.
        parent: The parent type name on a made_by entry; None otherwise.
        link: The link property a made_by entry fills; None otherwise.
        step: The creating step (`<lifecycle>.<state>.<step>`) on a made_by
            entry; None otherwise.
        copies: Property name -> source as the author wrote it; empty when the
            entry copies nothing.
    """

    origin_id: str
    form: str
    position: int
    name: str | None
    parent: str | None
    link: str | None
    step: str | None
    copies: Mapping[str, str]


@dataclass(frozen=True)
class QueueSpec:
    """The queue of a unit-capacity type, verbatim.

    Attributes:
        discipline: Declared discipline ("fifo", "priority", "preempt").
        on_full: Declared full-queue behaviour ("queue", "reject", "reroute", "retry").
        shared_by: The type sharing this queue, or None.
    """

    discipline: str
    on_full: str
    shared_by: str | None


@dataclass(frozen=True)
class CapacitySpec:
    """A type's declared capacity.

    Attributes:
        form: "units" or "booking", verbatim.
        queue: The queue for form "units"; None for "booking".
    """

    form: str
    queue: QueueSpec | None


@dataclass(frozen=True)
class TypeEntry:
    """One declared type, as `types[<name>]` carries it.

    Attributes:
        name: The type name — the `record_kind` of its tables.
        key: The type's stable key. Not a kind name.
        role: Declared role, verbatim; narrowed by `Sidecar.role_of`.
        description: The author's description, or None.
        lifecycles: Lifecycle names in listed order; () for none.
        collections: Collection property names in schema order; () for none.
        origins: Origin id -> entry, in the sidecar's (origin-id) key order.
        capacity: The declared capacity, or None.
    """

    name: str
    key: str
    role: str
    description: str | None
    lifecycles: tuple[str, ...]
    collections: tuple[str, ...]
    origins: Mapping[str, OriginEntry]
    capacity: CapacitySpec | None


@dataclass(frozen=True)
class StateEntry:
    """One state of a lifecycle.

    Attributes:
        name: The state name — the value its state column holds.
        terminal: Whether the state is terminal.
        occupies: Whether the state declares occupies.
        deactivates_record: On a terminal state, whether entering it deactivates
            the record; None on a non-terminal state.
        description: The author's description, or None.
    """

    name: str
    terminal: bool
    occupies: bool
    deactivates_record: bool | None
    description: str | None


@dataclass(frozen=True)
class LifecycleEntry:
    """One declared lifecycle, as `lifecycles[<name>]` carries it.

    Attributes:
        name: The lifecycle name — the `<L>` of its subject's state columns.
        key: The lifecycle's stable key.
        subject: The type that runs it.
        initial_state: The state a run starts in.
        states: Every state, in declared order.
        description: The author's description, or None.
    """

    name: str
    key: str
    subject: str
    initial_state: str
    states: tuple[StateEntry, ...]
    description: str | None


@dataclass(frozen=True)
class EngineKindEntry:
    """One engine kind with a records table in this emit.

    Attributes:
        name: The kind name (`engine__<name>`).
        role: Declared role, verbatim; narrowed by `Sidecar.role_of`.
        machinery: Declared verbatim; C15 holds it to False.
        collections: Collection property names; () for none.
        description: The kind's table description.
    """

    name: str
    role: str
    machinery: bool
    collections: tuple[str, ...]
    description: str


@dataclass(frozen=True)
class KeyClaim:
    """The `key` claim of one kind's `presentation_keys` entry.

    Attributes:
        unique_within: "emit" or "branch", verbatim.
        branch_stable: The declared branch-stability claim.
        slice_stable: The declared slice-stability claim.
        key_space: The declaration's key-space identity.
    """

    unique_within: str
    branch_stable: bool
    slice_stable: bool
    key_space: KeySpace
```

`ColumnSpec` gains, each verbatim and `None` when absent: `engine_written: str
| None`, `references_kind_column: str | None`, `references_kinds: tuple[str,
...] | None`, `ids_of_kind_in: str | None`. `TableSpec` gains `engine_owned:
bool | None` and `engine_written: str | None`. `BranchEntry` gains
`replication: str | None` (populated by presence; C1 requires it).
`BranchCensus` loses `sub_type_rows`.

### Reader functions

```python
class Sidecar:
    def types(self) -> Mapping[str, TypeEntry]:
        """
        Every declared type, by name.

        Returns:
            Type name -> entry, in name order. Includes types whose records
            table has no rows.
        """

    def lifecycles(self) -> Mapping[str, LifecycleEntry]:
        """
        Every declared lifecycle, by name.

        Returns:
            Lifecycle name -> entry, in name order; empty when the scenario
            declares none.
        """

    def engine_kinds(self) -> Mapping[str, EngineKindEntry]:
        """
        Every engine kind with a records table in this emit.

        Returns:
            Kind name -> entry, in name order; empty when the emit carries none.
        """

    def role_of(self, kind: str) -> Role:
        """
        The warehouse role of a kind's rows.

        Reads `types[kind].role` for a type and `engine_kinds[kind].role` for an
        engine kind — the one narrowing point for a declared role.

        Args:
            kind: A type name or engine kind name.

        Returns:
            "dimension" or "fact".

        Raises:
            KeyError: `kind` is in neither registry.
            RegistryValueError: The declared role is outside the enum; the
                message names the kind and value and points at
                `fabulexa-forge validate`.
        """


class PresentationKeys:
    def kinds(self) -> tuple[str, ...]:
        """
        Kinds carrying a presentation_id claim.

        Returns:
            Kind names in the block's (lexicographic) order.
        """

    def key(self, kind: str) -> KeyClaim:
        """
        The claim of one kind's minting declaration.

        Args:
            kind: A kind in `kinds()`.

        Returns:
            The kind's claim, verbatim.

        Raises:
            KeyError: `kind` carries no presentation_id claim.
        """


def is_slice_only(sidecar: Sidecar, kind: str, column: str) -> bool:
    """
    Whether a records column's declared class is slice_only.

    Replaces the carve-out-bearing predicate: no column is exempt.

    Args:
        sidecar: The emit's sidecar.
        kind: The records table's kind.
        column: A `prop__` column of `records__<kind>`.

    Returns:
        True iff `Sidecar.temporal_class` answers "slice_only".

    Raises:
        TableNotFoundError: No `records__<kind>` table.
        ColumnNotFoundError: No such column.
        TemporalClassUnavailableError: The column declares no usable class.
    """
```

`RegistryValueError` is a `ReaderError`. `Sidecar.from_raw` raises
`SidecarStructureError` for a registry below the floor. `records_column_role`,
`records_structural_column_is_mutable` and the documentation view keep their
signatures; their answers change as § Semantics states.

### Conformance

```python
def validate(emit: Emit) -> ConformanceReport:
    """
    Run the vendored conformance procedure against an open emit.

    Args:
        emit: An emit opened by `open_emit`.

    Returns:
        A report of nineteen CheckResults, C1 to C13 then C15 to C20.

    Raises:
        RunDatabaseError: The DuckDB file cannot be queried.
    """


def run_check(emit: Emit, check_id: str) -> CheckResult:
    """
    Run one named check, self-contained.

    Args:
        emit: An open emit.
        check_id: One of "C1".."C13", "C15".."C20".

    Returns:
        That check's result.

    Raises:
        ValueError: `check_id` is not a defined check ("C14" included).
        RunDatabaseError: The DuckDB file cannot be queried.
    """
```

### Fixture builder

```python
TemporalClass = Literal["constant", "tracked", "slice_only"]  # the builder's own; never the reader's


@dataclass(frozen=True)
class StateDecl:
    """A lifecycle state to declare."""

    name: str
    terminal: bool = False
    occupies: bool = False
    deactivates_record: bool | None = None
    description: str | None = None


@dataclass(frozen=True)
class LifecycleDecl:
    """A lifecycle to declare; its subject is the one type that lists it."""

    name: str
    initial_state: str
    states: tuple[StateDecl, ...]
    key: str | None = None  # defaults to `name`
    description: str | None = None


@dataclass(frozen=True)
class OriginDecl:
    """An origin entry. `origin_id` is a value the test writes, as it writes each row's `origin`."""

    origin_id: str
    form: Literal["listed", "generated", "arrives", "made_by"]
    name: str | None = None
    parent: str | None = None
    link: str | None = None
    step: str | None = None
    copies: Mapping[str, str] | None = None


@dataclass(frozen=True)
class TypeDecl:
    """A declared type; the builder derives its records columns, registry entry and collections."""

    name: str
    role: Literal["dimension", "fact"]
    origins: tuple[OriginDecl, ...]  # in position order
    key: str | None = None  # defaults to `name`
    properties: tuple[dict[str, object], ...] = ()  # prop_column / reference_columns entries
    lifecycles: tuple[str, ...] = ()  # same relative order as write_emit's `lifecycles`
    capacity: Literal["units", "booking"] | None = None
    queue: Mapping[str, str] | None = None
    presentation_id_type: str | None = None
    # collection name -> element columns; keys equal the derived collections
    element_columns: Mapping[str, tuple[dict[str, object], ...]] = field(default_factory=dict)
    # engine-written property name (e.g. "entered__case_handling") ->
    # (history_tracked, temporal_class); replaces the default pair
    temporal_overrides: Mapping[str, tuple[bool, TemporalClass]] = field(default_factory=dict)
    description: str | None = None


@dataclass(frozen=True)
class EngineKindDecl:
    """An engine kind; value columns are declared directly in its own schema order."""

    name: str
    role: Literal["dimension", "fact"]
    description: str
    columns: tuple[dict[str, object], ...]
    # collection name -> element columns; the keys, in the order written, are the kind's collections
    element_columns: Mapping[str, tuple[dict[str, object], ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class Defect:
    """One named defect a negative fixture applies to an otherwise consistent emit."""

    name: str
    sidecar: Callable[[dict[str, object]], dict[str, object]] | None = None
    database: Callable[[duckdb.DuckDBPyConnection], None] | None = None
    schema_valid: bool = True


def reference_columns(
    name: str,
    target: str,
    *,
    history_tracked: bool,
    temporal_class: TemporalClass,
    description: str | None = None,
) -> tuple[dict[str, object], dict[str, object]]:
    """
    The `prop__<name>` and `ref_index__<name>` entries of a fixed reference.

    Args:
        name: The property name.
        target: The referenced kind.
        history_tracked: The SCD flag.
        temporal_class: The declared class; validated against the flag.
        description: Optional column prose.

    Returns:
        The two column entries, in contract order.

    Raises:
        ValueError: The temporal pair violates the contract's implications.
    """


def any_kind_reference_columns(
    name: str,
    kinds: Sequence[str],
    *,
    history_tracked: bool,
    temporal_class: TemporalClass,
) -> tuple[dict[str, object], dict[str, object], dict[str, object]]:
    """
    The `prop__<name>`, `ref_kind__<name>` and `ref_index__<name>` entries of an
    any-kind reference (engine kinds only).

    Args:
        name: The property name.
        kinds: Every kind the column can name; written sorted.
        history_tracked: The SCD flag.
        temporal_class: The declared class.

    Returns:
        The three column entries, in contract order.

    Raises:
        ValueError: The temporal pair violates the contract's implications.
    """


def write_emit(
    dest: Path,
    *,
    types: Sequence[TypeDecl],
    lifecycles: Sequence[LifecycleDecl] = (),
    engine_kinds: Sequence[EngineKindDecl] = (),
    rows: Mapping[str, Sequence[Mapping[str, object]]],
    branches: Sequence[Mapping[str, object]] | None = None,
    extra: Mapping[str, object] | None = None,
    defect: Defect | None = None,
    base_format_version: int | None = None,
) -> None:
    """
    Write one fixture emit — base.json and run.duckdb — from declarations.

    The sole writer of a fixture emit. Shape (column lists, registries,
    lifecycle state domains, DDL, table order, row counts) is derived; every
    value is the caller's.

    Args:
        dest: The emit directory.
        types: The declared types.
        lifecycles: The scenario's lifecycles block, in its order; each listed
            by exactly one type. The order fixes each type's lifecycle columns.
        engine_kinds: The engine kinds the emit carries.
        rows: Table name -> rows; each row maps every column of its table to a
            value. "history" carries the history rows. Absent tables are empty.
        branches: The branches list; defaults to the single trunk entry,
            `{"fork_path": "trunk", "parent": None, "slice_at": 0,
            "replication": ""}` (the schema requires `replication`).
        extra: Further top-level blocks (runtime, pinned_ids, author
            enum_domains, presentation_keys, scenario prose), verbatim.
        defect: The one named defect of a negative fixture, applied after the
            consistent emit is derived.
        base_format_version: The version to stamp; None stamps the supported
            version. Only the version-gate fixture passes
            UNSUPPORTED_VERSION_SENTINEL, with a defect declaring schema_valid=False.

    Raises:
        ValueError: A declaration or row fails a construction net; the message
            names the type, table, row or column.
        jsonschema.ValidationError: The written sidecar fails the vendored
            schema and the defect did not declare schema_valid=False.
    """
```

`prop_column` keeps its contract, with `temporal_class` typed by the builder's
own `TemporalClass`. `identity_column` keeps its signature and refuses a name
outside the builder's own identity names (§ The fixture builder →
Independence), never consulting the reader's taxonomy; `join_index` is among
them. A test calling `write_emit` with its former keyword arguments fails at
call time, inside a ledgered test.

### Port ledger

```python
def pytest_collection_modifyitems(
    session: pytest.Session,
    config: pytest.Config,
    items: list[pytest.Item],
) -> None:
    """
    Mark every ledgered test as a strict expected failure; refuse stale entries.

    Runs before keyword, marker and deselect filtering. Under `--lf`, pytest
    has already narrowed `items` during collection, so the stale-id check is
    skipped and only the marking runs.

    Args:
        session: The pytest session.
        config: The pytest config.
        items: The collected items, marked in place.

    Raises:
        pytest.UsageError: A ledgered id names a file that does not exist, or a
            file collected whole that did not yield that id.
    """
```

The ledger file maps an area name to an ordered list of node ids. The mark's
reason names the area ("awaits the <area> port").

## Validation Rules

### Parse-Time (Pydantic)

The removed fields leave their models; `StrictBaseModel`'s `extra="forbid"`
refuses them as unknown keys. A mapping value under `keys` fails the
`KeySurface` literal, and Pydantic's error names the offending kind's key. The
validator that refused an empty per-kind mapping is deleted, and so is the
plan-time `ElectionSubTypeUnknown` that refused a mapping on a flat kind or
naming an undeclared sub-type: the type now refuses every mapping. No
validator mentions a sub-type.

### Business Rules

The election and mode business rules whose only subject was a sub-type
population are deleted with it:

| Rule | Disposition |
|---|---|
| `ElectionMixedIdentity` | deleted — one population per kind cannot elect two surfaces |
| `ElectionUnionUnsafe` (table and edge forms) | deleted — no combination of populations remains, and the contract no longer states the algebra |
| every rule naming `sub_types`, `owner_sub_types` or a sub-type stamp — `SourceTableSubTypeUnknown`, `SourceSubTypesOnFlatKind` among them | deleted |
| `ElectionSubTypeUnknown`, `ElectionInheritanceAmbiguous` | deleted — no sub-type to name, no sub-type election to inherit |
| `SourceWhereOnDiscriminator`, `StreamWhereOnDiscriminator` | deleted — no column is a discriminator |
| `InitRequiresRecordRoles` (dimensional `init`) | deleted — the floor requires `types`, so every kind's role is present at open |
| `SourceTableKindUnknown` | kept; it moves out of population resolution, which collapses to this kind-existence check |
| `ElectionPresentationUndeclared` | kept; runs on every kind target (§ Affected Subsystems → Key election) |
| `SourceUnclassifiedColumn` | kept; unreachable on a conformant emit, loud on anything else |

### Reader errors

| Condition | Result |
|---|---|
| `base_format_version` not the supported integer | `UnsupportedBaseFormatVersionError` |
| a registry absent, not an object, or an entry missing a floor member | `SidecarStructureError` naming registry, entry and member |
| `role_of` on a kind in neither registry | `KeyError` |
| `role_of` on an out-of-enum declared role | `RegistryValueError` |
| an incoherent present `presentation_keys` block | `PresentationKeysInvalidError` naming kind and clause |
