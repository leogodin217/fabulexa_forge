# Base Reader

**Status:** Implemented. Code is the contract — see
[`emit.py`](../../src/fabulexa_forge/reader/emit.py),
[`sidecar.py`](../../src/fabulexa_forge/reader/sidecar.py),
[`errors.py`](../../src/fabulexa_forge/reader/errors.py), and
[`tests/reader/`](../../tests/reader/). Public API:
[`reader/__init__.py`](../../src/fabulexa_forge/reader/__init__.py).

The foundation every exporter and corrupter reads through. `open_emit(emit_dir)`
opens a base-layer emit (`run.duckdb` + `base.json`), version-gates it to the
supported `base_format_version`, parses the sidecar into typed handles, and opens the single
sanctioned read-only query surface over `run.duckdb`. It depends on nothing outside
the vendored [`contract/`](../../contract/base-format.md) — that is the only
coupling. The sidecar declares the scenario's record types, lifecycles and engine
kinds in three registries, and every records table belongs to exactly one kind — a
declared type or an engine kind. The reader exposes those registries verbatim, so a
kind's warehouse role, its origins and its lifecycle states are read, never inferred
from names or data. Conformance assessment (C1–C13, C15–C26) is a separate surface
that reads through this one — see [`conformance.md`](conformance.md).

```
open_emit(emit_dir)
   ├─ base.json  ─► JSON parse ─► version gate (== SUPPORTED_BASE_FORMAT_VERSION) ─► structural floor ─► Sidecar
   └─ run.duckdb ─► read-only DuckDB connection
                                                        └─► Emit (Sidecar + Emit.query)
```

---

## Surface

| Module | Owns |
|---|---|
| [`emit.py`](../../src/fabulexa_forge/reader/emit.py) | `open_emit`, the `Emit` handle (`query` row-tuples and `probe`, its non-consuming form, and `probe_author_query`, that for an author's text; `query_batches` batched on a per-answer cursor; `query_typed` columnar and `query_typed_batches`, its batched form on the emit's connection; `register_staged`; `close`, context manager), the read-only DuckDB open under the thread cap, memory limit and spill directory; `configured_connection`, any other DuckDB database opened under the same three settings; `run_database_error`, the one translation of a DuckDB failure (§ DuckDB resources) |
| [`sidecar.py`](../../src/fabulexa_forge/reader/sidecar.py) | `Sidecar` and its frozen descriptors `ColumnSpec` / `TableSpec` / `BranchEntry` / `RuntimeAnchor`; the three registry views — `Sidecar.types()` (`TypeEntry` / `OriginEntry` / `CapacitySpec` / `QueueSpec`), `Sidecar.lifecycles()` (`LifecycleEntry` / `StateEntry`), `Sidecar.engine_kinds()` (`EngineKindEntry`) — and `Sidecar.role_of()`, the one narrowing point for a kind's `Role`; the typed `PresentationKeys` view (`KeyClaim` / `KeySpace`) + `Sidecar.presentation_keys()`; the advisory row census (`BranchCensus` / `SeriesCensus`); the corruption marks (`CorruptionMark`, `Sidecar.forge_corruption`) and the orphan keys they record (`OrphanKey`, `Sidecar.orphan_keys`); the per-column temporal pair — the `history_tracked` flag + `history_tracked_available()`, the `TemporalClass` literal, and the `Sidecar.temporal_class()` accessor (the single narrowing point); the version gate + structural floor (`Sidecar.from_raw`), registries included |
| [`records_columns.py`](../../src/fabulexa_forge/reader/records_columns.py) | The records-column taxonomy — `records_column_role`, `ref_index_sibling`, `REF_INDEX_PREFIX`, `REF_KIND_PREFIX`: the one classifier every records-column consumer reads through (§ The records-column taxonomy); the one presentation-type lookup, `presentation_id_type` (§ The records-column taxonomy). The structural-temporal surface — `StructuralInstant`, `structural_instant_columns`, `records_structural_column_is_mutable`: the one answer to which structural columns carry a sim-time instant and which may change after creation (§ The structural-temporal surface) |
| [`slice_only.py`](../../src/fabulexa_forge/reader/slice_only.py) | `is_slice_only` — the declared-class predicate every mode's `slice_only` policy reads ([`slice-only.md`](slice-only.md)) |
| [`relations.py`](../../src/fabulexa_forge/reader/relations.py) | The faithful-read SQL builders (`build_records_relation_sql`, `build_history_relation_sql`, `build_membership_relation_sql`) — the reader's compose-time surface, the sole faithful namer of base tables; `build_orphan_key_relation_sql`, a kind's recorded orphan keys as a relation (§ The corruption marks) |
| [`carriage.py`](../../src/fabulexa_forge/reader/carriage.py) | The one place a column's type leaves DuckDB: `carry_query` / `CarriedTable`, its batched form `carry_query_batches` / `CarriedBatches`, `survives_arrow`, `typed_relation` ([`declared-types.md`](declared-types.md) § Carriage) |
| [`staging.py`](../../src/fabulexa_forge/reader/staging.py) | Staged relations — `StagedRelation`, `staged_relation`, `staged_reference` and the per-connection `StagingStore` every statement on the emit's connection runs under (§ Three read surfaces) |
| [`documentation.py`](../../src/fabulexa_forge/reader/documentation.py) | The documentation view — `Documentation` / `ColumnDoc` / `EnumOption`, the contract-pinned structural-column strings, `Sidecar.documentation()` construction (§ The documentation view) |
| [`errors.py`](../../src/fabulexa_forge/reader/errors.py) | The reader error hierarchy — operational/structural failures only |

## Boundary

- **Input.** A directory holding `run.duckdb` + `base.json` at the supported
  `base_format_version`. Extra entries in the directory are ignored — the gate checks the two required
  artifacts are present, not that they are the directory's only contents (an emit may
  sit inside a bundle alongside sibling files).
- **Output.** An open `Emit`: a typed `Sidecar` plus a read-only DuckDB connection.
  The caller closes it via `Emit.close()` or a `with` block.
- **Forbidden imports.** No dependency on the bundle's producer. The vendored
  `contract/` is the only coupling.
- **Non-mutation.** `run.duckdb` is opened read-only and `base.json` is never
  written. Reading an emit mutates nothing on disk beside it: DuckDB's spill files go
  to a per-process temporary directory, never next to the emit (§ DuckDB resources).
- **Session-zone pin.** The one piece of mutable connection state the reader
  owns: the time zone of the open connection, UTC until an anchor-resolving
  caller pins the anchor's (§ The session-zone
  pin). It is in-memory connection state, not a disk write — it does not
  breach non-mutation.

## Semantics

### Opening is light: gate, then structural floor — not conformance

`open_emit` performs the version gate and a structural parse only; it does **not**
run conformance. The split is load-bearing: a non-conformant emit must still *open*
so that `validate` can report which check it fails. A sidecar can open successfully
and still be non-conformant — an empty `columns` array or a phantom `prop__` column
opens cleanly and is diagnosed by C1/C2/C5. This is the room the negative fixtures
need.

A table's `category` is the one *value* the floor admits against a closed set
rather than deferring to conformance (§ The structural-temporal surface).

The open sequence and what each step rejects is the [Validation Rules](#validation-rules)
table below. Two ordering guarantees are normative:

- **The version gate precedes the structural parse.** A future-version sidecar may
  carry new required fields the structural parse would choke on; gating first
  guarantees the error a human sees is "unsupported version N", never an opaque
  structural complaint about a field that only exists in a version the reader does
  not support.
- **A malformed `base_format_version` is a structure error, not a version error.**
  `UnsupportedBaseFormatVersionError` is reserved for a well-formed integer version
  the reader does not support; an absent or non-integer version is a malformed
  sidecar (`SidecarStructureError`). "Integer" is the strict test
  `isinstance(v, int) and not isinstance(v, bool)` — a JSON float (`5.0`), a boolean,
  a string, or `null` all route to `SidecarStructureError`. `found_version` is
  therefore always a genuine `int`.

The structural parse has a **floor**: the keys without which a frozen descriptor
cannot be constructed must be present and correctly typed — the required,
non-defaulted fields of `TableSpec` (`name`, `category`, `columns`, `rows`),
`ColumnSpec` (`name`, `type`), and `BranchEntry` (`fork_path`, `parent`,
`forked_at`, `slice_at`). Present-but-schema-invalid sits *above* the floor and opens
(so C1 diagnoses it); below the floor raises before conformance runs. `parent` and
`forked_at` are the two floor fields whose value may be `null` — a root branch
carries both keys with value `null` (→ `None`); an *absent* `parent` or `forked_at`
key is below the floor and raises, so an absent start is never mistaken for a root
branch's null. Whether a null `forked_at` pairs with a null `parent`, and whether
`forked_at` exceeds `slice_at`, is C8's, not the floor's. The floor
does not enforce schema patterns, enums, `const`, `minItems`, or conditional-required
rules — those are C1's job. In particular the category↔`record_kind`/`property`
correspondence is conditional-required, so the floor populates those fields by
presence alone (absent → `None`) and leaves the correspondence to C1 (schema) and C3
(name composition).

The floor extends to the three registries by the same rule. `types`, `lifecycles`
and `engine_kinds` must each be present as a JSON object of JSON-object entries,
and each entry must carry the members a frozen descriptor needs: a type's
`role`, `lifecycles`, `collections`, `origins` (each origin entry's `form` and
`position`) and `capacity` (null, or an object with a `form` and, when present, a
`queue` with `discipline` and `on_full`); a lifecycle's `subject`,
`initial_state`, `states` (each state's `name`, `terminal`, `occupies`) and `roles`
(each role's `kind` and `collection`; an absent `roles` or `kind` is refused by
name); an
engine kind's `role`, `description`, `machinery` and `collections`. A sidecar below
the floor raises `SidecarStructureError` naming the registry, entry and member.
Everything above it — names matching the author pattern, enum membership,
conditional members, cross-registry consistency — is C1's and C12's. An optional
registry member that is present but mis-typed (an origin entry's `name`, `parent`,
`link`, `step` or `copies`; a queue's `shared_by` that is not a list of strings; a
capacity's `open_when` that is not an object; a state's `deactivates_record`;
any `description`) parses as absent, exactly as a column's optional attribute
does. Enum-valued members — `role`, an origin's `form`, a capacity `form`,
`discipline`, `on_full`, `engine_written` — are carried verbatim as strings: C1 must
be able to see an out-of-enum value, so the parse never rejects or coerces one.

### The sidecar drives all discovery

No column or table list is hard-coded from `contract/base-format.md`. Every consumer
learns what exists by reading the `Sidecar`:

| Question | Answered by |
|---|---|
| Which tables exist? | `Sidecar.tables()` (DuckDB-catalog order) |
| What columns, in what order, what DuckDB type? | `TableSpec.columns` → `ColumnSpec.{name,type}` |
| Is a column a foreign key, and to which kind? | `ColumnSpec.references` (the FK target kind, or `None`); an any-kind reference names the kinds it may point at in `ColumnSpec.references_kinds` and its per-row kind column in `ColumnSpec.references_kind_column` |
| Is a table or column written by the engine rather than the author? | `TableSpec.engine_owned`, `TableSpec.engine_written`, `ColumnSpec.engine_written` — never a name match |
| Which records table do a membership element's ids belong to? | `ColumnSpec.ids_of_kind_in` (the owning kind's `prop__` column whose value is that kind) |
| What record kind does a `records__*` / `membership__*` table carry? | `TableSpec.record_kind` |
| What collection-struct property does a `membership__*` table project? | `TableSpec.property` |
| Which membership table holds kind K's collection `p`? | `Sidecar.membership_table(K, p)` (raises `TableNotFoundError` when none); every collection K owns, in sidecar order: `Sidecar.membership_tables(K)` — the **membership locator**, selecting by the entry's `category`, `record_kind` and `property`, never by its name (a property name may itself contain `__`) |
| Which fields of a membership table are references? | `membership_reference_fields(table)` — each `<f>` whose `member__<f>__kind` column carries `references_kinds` and whose `member__<f>__id` sibling is present, in column order |
| Which branches, where each starts, and where sliced? | `Sidecar.branches()` → `BranchEntry.{fork_path,parent,forked_at,slice_at,replication}` (`forked_at` is the sim_time a branch forked from its parent, the instant it starts at; `None` on a root branch) |
| Which kinds exist, and what is each? | `Sidecar.types()`, `Sidecar.engine_kinds()`, `Sidecar.lifecycles()` (§ The declared registries) |
| Is kind K a dimension or a fact? | `Sidecar.role_of(K)` |
| Wallclock anchor for `sim_time`? | `Sidecar.runtime()` (`None` when no `runtime:` block) |
| Author label → record id (an opaque digest fixed at run initialization)? | `Sidecar.pinned_ids()` (`{kind: {label: id}}`; empty when absent) |
| Allowed values for a closed-domain property? | `Sidecar.enum_domains()` (`{kind: {prop: (opt,…)}}`; empty when absent) |
| What is a column's point-in-time class? | `Sidecar.temporal_class(table, column)` — the single narrowing point; raises rather than infers (§ Per-column temporal semantics) |
| What does a table, column, or declared value mean, in domain terms — and what is the run's narrative? | `Sidecar.documentation()` (§ The documentation view) |

Field shapes of the descriptors and accessors are the dataclass and method
definitions in [`sidecar.py`](../../src/fabulexa_forge/reader/sidecar.py) — that is
their authoritative statement, not a restated table here.

### The records-column taxonomy

Every records-category column classifies through one pure, context-free
classifier — `records_column_role` in
[`records_columns.py`](../../src/fabulexa_forge/reader/records_columns.py) —
by name family alone (no sidecar lookup, no table state):

| Column name | Role |
|---|---|
| `fork_path`, `record_id`, `record_index`, `origin`, `origin_number` | `identity` |
| `ref_index__<name>`, `ref_kind__<name>` (prefix match) | `identity` |
| `presentation_id` | `presentation` |
| `created_sim_time`, `active`, `deactivated_at`, `last_mutation_sim_time` | `lifecycle` |
| `prop__<name>` (prefix match) — engine-written columns included | `payload` |
| anything else | **no role** (`None`) |

The identity family is the contract's: `record_index`, `origin`, `origin_number`,
`ref_kind__<name>` and `ref_index__<name>` are all identity columns. Engine-written
columns — a lifecycle's `state__<L>` / `run__<L>` / `entered__<L>`, capacity and
booking columns, parent links — are `prop__` columns and classify as `payload`;
whether a column is engine-written is `ColumnSpec.engine_written`, never a name
rule. No role exists beyond these four, so every dispatch site's exhaustive
handling covers every contract column; a mode that presents only `record_id`
among identity columns drops the others, which is a faithful reshape.

*No role* is a first-class outcome every caller treats loudly: conformance
records a C5 failure ([`conformance.md`](conformance.md) § C5 — the records
layout); an exporter raises a named validation error ([`source.md`](source.md)
§ Validation Rules). No caller may skip, drop, or pass through an unclassified
column. This is the closed-world posture: a new contract column family changes
the taxonomy in one place and turns every unprepared consumer red, instead of
falling through some consumers silently.

The classifier applies to **records-category** tables only. Sibling pairing is
a pure name rule — `ref_index_sibling` maps `prop__<name>` to
`ref_index__<name>`; whether a given `prop__` column *has* a sibling on a given
table is determined by its own sidecar `references` field (annotation present
⇒ sibling required — C5 enforces). Identity columns carry no temporal
attributes and no `references` annotation of their own (see
[`bundle.md`](bundle.md) § The dense record index); `ColumnSpec`'s optional
fields already express them by absence. Signatures and the `ValueError`
contract are the definitions in
[`records_columns.py`](../../src/fabulexa_forge/reader/records_columns.py).

**The presentation type.** `presentation_id_type(table)` is the one lookup of
a records table's `presentation_id` declared type (`None` when the table carries none);
the reader and every corrupter, over its working `TableSpec`, read it there. SQL that casts
to it, as to any type a producer declares, goes through the one cast function
([`declared-types.md`](declared-types.md) § The name check).

### The structural-temporal surface

The sidecar declares every column's name and type, and for `prop__` columns its
temporal pair. It declares nothing about the **structural** columns' temporal
meaning: whether `created_sim_time` carries an instant, whether `deactivated_at`
may change after a record is created. Those facts are pinned by the contract, by
name and position, and are not machine-readable from the emit. The reader owns
them, in the same shape as the records-column taxonomy — pure, name-based, no
sidecar and no DuckDB read, and loud on anything it does not recognise.

The surface answers two questions and no others.

**Which structural columns carry a sim-time instant, and which instant each
names.** The vocabulary is closed and derives from the contract's column
definitions:

| Category | Column | Instant | Nullable |
|---|---|---|---|
| `records` | `created_sim_time` | `created` | no |
| `records` | `deactivated_at` | `closed` | yes |
| `records` | `last_mutation_sim_time` | `last_touched` | no |
| `fixed` | `sim_time` | `changed` | no |
| `membership` | `joined_sim_time` | `joined` | no |
| `membership` | `left_sim_time` | `left` | yes |

A structural column absent from this table carries no instant. A `prop__` column
may hold a time-valued payload, but that is a declared property with a sidecar
type, not a structural instant, and is outside the surface.

**Which records structural columns may change after the record is created** —
the fact the incremental export needs to decide whether a column is safe to read
once and treat as settled. `active`, `deactivated_at`, and
`last_mutation_sim_time` may change; `created_sim_time`, `fork_path`,
`record_id`, `record_index`, `origin`, `origin_number`, and `presentation_id` are
set once.

The mutability domain is closed, and covers the structural half only. A
`prop__<name>` column's mutability is a sidecar question answered by its temporal
pair (§ Per-column temporal semantics); a `ref_index__<name>` or
`ref_kind__<name>` column tracks its sibling `prop__<name>` and resolves through
the sibling's sidecar answer. A membership table's `join_index` carries no
instant. "Structural"
is defined against the taxonomy's families: `identity`, `presentation`, and
`lifecycle`, minus the sibling prefixes. Because the taxonomy classifies
`ref_index__<name>` and `ref_kind__<name>` as `identity`, family alone does not
isolate them, so a caller needing both halves dispatches on family *plus* the
sibling prefix rule — `payload` to the sidecar, an `identity` name matching a
sibling prefix to its sibling's sidecar answer, everything else in `identity` /
`presentation` / `lifecycle` to this surface. Neither half subsumes the other.

The two loud conditions differ in kind, and so do their signals:

- **An unrecognised table category raises.** The category set is closed,
  contract-pinned, and admitted when the sidecar is read, so a value outside it is
  a programming error rather than emit data.
- **A structural name outside the pinned records set raises** when asked for
  mutability. The open name space is the taxonomy's to classify and the caller
  dispatches through it first. A `prop__` or `ref_index__` question belongs to the
  sidecar; a name the contract does not pin has no mutability answer at all, so a
  quiet "immutable" would state a fact the contract does not hold.
- **A structural column carrying no instant is an ordinary answer**, not a raise.
  The column-name space is open — every `prop__<name>` lives in it — so absence is
  a result the caller interprets.

The instant vocabulary is presentation-free: no output name appears in it. Which
real-world name an instant takes in an output is each mode's presentation policy —
source renders operational names, base keeps structural names under its own
minimal default, dimensional is author-verbatim. One set of contract facts carries
three naming policies.

Signatures, the `ValueError` contracts, and the pinned mappings are the
definitions in
[`records_columns.py`](../../src/fabulexa_forge/reader/records_columns.py).

### The declared registries

Three top-level registries say what kinds an emit carries and what each one is.
The reader exposes each as a typed, frozen view, in name order:

| Question | Answered by |
|---|---|
| Which types does the scenario declare, and how is each read? | `Sidecar.types()` — `{name: TypeEntry}`: the type's declared `role`, its lifecycles in listed order, its collections, its `origins`, its `capacity` |
| Which lifecycles exist, with what states, run by which type? | `Sidecar.lifecycles()` — `{name: LifecycleEntry}`: `subject`, `initial_state`, the states in declared order (`terminal`, `occupies`, `deactivates_record`), and the roles its steps bind (`roles` → `RoleEntry`: `name`, `kind`, `collection`, in the sidecar's order); `{}` when none |
| Which engine kinds does this emit carry? | `Sidecar.engine_kinds()` — `{name: EngineKindEntry}` (`engine__<name>`); `{}` when none |
| Is kind K a dimension or a fact? | `Sidecar.role_of(K)` |
| Which origin entry made a row? | `TypeEntry.origins[row.origin]` — the row's `origin` value is the key, opaque and never parsed |
| In which order do a type's parent-link columns appear? | `OriginEntry.position` ascending — the key order of `origins` carries no meaning |
| Which origin forms exist, and which carry a parent link? | `OriginEntry.form`, verbatim: `listed`, `generated`, `arrives`, `made_by`, `rate_per`. A `made_by` or a `rate_per` entry names its `parent` type and the `link` property it fills; `step` is `made_by`'s alone. A `rate_per` entry's `while` and `scale_by` are not parsed — nothing reads them |
| Does a unit-capacity type share one queue across rows, and by what? | `CapacitySpec.queue` → `QueueSpec.shared_by`: a tuple of the properties the sharing rows have alike, in declared order; `None` when unshared |
| Is a unit-capacity type gated (takes work only while a gating state is under way)? | `CapacitySpec.gated`: `True` exactly when the entry carries `open_when` as an object; its records table then carries `prop__capacity__open`. `open_when`'s members and `on_close` are not parsed |
| Is this branch paired with a branch of another emit? | `BranchEntry.replication` |

A **kind** is a key of `types` or of `engine_kinds`, and each kind has exactly one
records table, `records__<kind>`, and one membership table per collection. A kind
is the unit every downstream surface addresses: a population, a stream's subject, a
playback atom. Splitting one kind's rows across several outputs is an author's selection
(`where` on its columns, `state` on its lifecycles), never a partition the reader declares.

**Role is read, never inferred.** `role_of` is the one narrowing point for a
declared role, as `temporal_class` is for a class:

| Condition | Result |
|---|---|
| K is a key of `types` | `types[K].role`, narrowed to `Role` |
| K is a key of `engine_kinds` | `engine_kinds[K].role`, narrowed |
| K is a key of both | the `types` answer; C3 fails the emit |
| K is in neither | `KeyError` naming K |
| the declared role is outside `{"dimension", "fact"}` | `RegistryValueError` (a `ReaderError`) naming K and the value, directing the caller to `fabulexa-forge validate` |

No surface derives a role from table shape, name, or data. The descriptors carry
`role` verbatim as a string — C1 must see an out-of-enum value — and `role_of` is
where a consumer meets the narrowed literal.

**Registries are verbatim and slice-stable.** The contract fixes the registries for
the run: a type with zero rows keeps its entry, a lifecycle no row has started
keeps its states, and a truncated or sliced emit carries the same registries as the
full one. No accessor narrows a registry to observed rows, infers an entry, or
re-derives one from table or column names.

Consumers reach the registries through `emit.sidecar` — there is no `Emit`
passthrough. Field shapes are the dataclass definitions in
[`sidecar.py`](../../src/fabulexa_forge/reader/sidecar.py).

### The presentation-keys registry is strict on read

`Sidecar.presentation_keys()` exposes the optional `presentation_keys` block — one
`key` claim per kind whose records table carries `presentation_id`: the claim's
`unique_within` scope, `branch_stable` / `slice_stable`, and a `key_space`
identity — as a typed `PresentationKeys` view (`kinds()`, `key(kind)` →
`KeyClaim`), or `None` when the sidecar carries no `presentation_keys` key ("no
claims"). The view is a verbatim carry: nothing is inferred, nothing re-derived
from data, entry order is the sidecar's (contract-guaranteed lexicographic).

Unlike the sibling registries, the parse is **strict**: construction (lazy, on
first call) verifies the block's coherence clauses, and a present but incoherent
block raises `PresentationKeysInvalidError` rather than yielding claims a consumer
would key on. Each error names the kind and the violated clause:

| Clause | Rule |
|---|---|
| Kind membership (both directions) | A kind appears in the block **iff** its declared `records__<kind>` table carries a `presentation_id` column |
| Entry shape | Each entry is exactly `{"key": …}`, and the claim carries `unique_within`, `branch_stable`, `slice_stable` and `key_space` |
| Scalar–key-space coupling | `unique_within` and the stability pair equal the values `key_space.class` determines: `counter` → `emit` / `false` / `false`; `record_index` → `branch` / `false` / `true`; `uuid` and `record_id` → `branch` / `true` / `true` |
| Key-space shape | `prefix`, `width` and `start` present iff the class is digit-rendered (`counter`, `record_index`); `gaps` only on a digit-rendered class |

An error is raised only when the block is *present and incoherent*; absence
never raises. Because construction is lazy, a defective block surfaces exactly
on the paths that consult claims — the `declare_keys` capability, key election's
`presentation_id` checks, and dimensional `init` ([`declared-keys.md`](declared-keys.md),
[`key-election.md`](key-election.md)) — never on an export that ignores them. The
method signatures and their `KeyError` contract are the definitions in
[`sidecar.py`](../../src/fabulexa_forge/reader/sidecar.py).

### The row census is advisory evidence, never a guarantee

`Sidecar.row_census` exposes the optional `row_census` block as a `BranchCensus`,
or `None` when the emit carries none. It answers volume questions — rows per
table, and rows and distinct records per `(kind, property)` history series — and
nothing else: the block counts emitted rows and record identities,
never aggregates values. Aggregation over values is a consumer's own work.

The block is keyed by `fork_path`, and the accessor resolves the emit's single
branch (a sanitised emit carries exactly one; C8 asserts it), so no caller passes
a branch it cannot vary. A census keyed by some other branch reads `None` rather
than being reinterpreted as this emit's.

Two properties govern how a consumer may use it. It is **optional**, so every
consumer needs a defined path for `None` — one that says so rather than falling
silent, because silence on an unmeasured emit is indistinguishable from a
measurement that came back fine. And it is **advisory**: no conformance check
ranges over its contents, so a census claim is evidence to present to an author,
never a fact to plan against. That is why the parse is tolerant — a malformed
entry drops that one series and leaves the rest readable, since a block carrying
no checking obligation should not be able to refuse an emit.

The record types are the definitions in
[`sidecar.py`](../../src/fabulexa_forge/reader/sidecar.py); its one consumer today
is dimensional `init`'s versions-per-record evidence ([`dimensional.md`](dimensional.md)).

### The corruption marks

`Sidecar.forge_corruption` answers the bundle's `forge_corruption` top-level member as a
tuple of `CorruptionMark`s (`code_version`, `config_fingerprint`, `orphan_keys`), one per
`corrupt` run that produced the bundle, oldest first; empty when the member is absent. A
bundle is **marked** when the tuple is non-empty — the fact a consumer reads to know it
holds a corrupted bundle ([`corrupters.md`](corrupters.md) § The marked bundle). An
entry's members beyond the three are ignored.

`CorruptionMark.orphan_keys` is the entry's optional `orphan_keys` member: `None` when the
entry has no member (a run that recorded none), `()` for `[]`, else one `OrphanKey`
(`kind`, `record_id`, `record_index`, `presentation_id`) per object — the keys a corrupt
run recorded for an id it orphaned ([`corrupters.md`](corrupters.md) § Orphan keys). `Sidecar.orphan_keys` is the union over every entry, keyed by
`(kind, record_id)`: empty on an unmarked bundle, on a marked bundle whose runs orphaned
nothing, and for entries without the member. An orphan-key object parses strictly. It is
`{kind, record_id, record_index}` plus `presentation_id` when the run kept one, and any
other member refuses; `kind` and `record_id` are strings, `record_index` an integer and
never a boolean, and `kind` names a records kind of the sidecar. `presentation_id`
refuses for a kind whose records table has no `presentation_id` column; it is a JSON
integer (never a boolean) when the column's type is an integer family, signed or
unsigned, and a string otherwise. One `(kind, record_id)` recorded with different keys,
in one entry or in two, refuses naming the later entry; an identical repeat reads.

`build_orphan_key_relation_sql(sidecar, kind, surface)` answers a kind's recorded keys in
one surface as a `VALUES` relation `(record_id, <surface>)` — `record_index` `BIGINT`,
`presentation_id` cast to the kind's declared type through `cast_to_declared_type`, an
orphan without a presentation key omitted under `presentation_id` — or `None` when the
kind has no such key, so the caller composes no join. It reads no table, so it binds the
same inside a truncation shadow. It is the source of the recorded-orphan step of the
translated reference order ([`key-election.md`](key-election.md)).

The member is legal in any emit because the sidecar's top level is open: the contract
lets a reader meeting an unknown top-level member warn but never fail. That is why the
parse is lazy, on each access, never at `from_raw`: `open_emit` and `validate` never
read it, so a malformed member cannot refuse an emit or change a conformance verdict,
and it fails only the call that consumes it — `forge_corruption` and `orphan_keys` alike,
so every read of the marker refuses a malformed one: `corrupt` of such a source (before
`out_dir` is touched) and every export that reads the marker. A malformed member raises
`SidecarStructureError`; every message about an entry begins `forge_corruption entry <i>`:

| Condition | Message |
|---|---|
| the member is not a list (JSON `null` included) | `forge_corruption is not a list` |
| entry *i* is not an object | `forge_corruption entry <i> is not an object` |
| entry *i*'s `code_version` is missing or not a string | `forge_corruption entry <i> member 'code_version' missing or not a string` |
| entry *i*'s `config_fingerprint` is missing or not a string | `forge_corruption entry <i> member 'config_fingerprint' missing or not a string` |
| entry *i*'s `orphan_keys` is not a list of objects, an object carries an unknown member (`… orphan_keys[<j>] carries unknown members [...]`), a member has the wrong type, `kind` names no records kind, or `presentation_id` is present for a kind without the column or in the wrong JSON type | a `forge_corruption entry <i>` message naming the member |
| one `(kind, record_id)` recorded with different keys, in one entry or two | a `forge_corruption entry <i>` message naming the later entry and the pair |

The truncated tape's sidecar shares the emit's parsed `base.json`, so a windowed
compile reads the same marks.

### The documentation view

`Sidecar.documentation()` exposes the emit's five documentation surfaces —
per-column `description` / `unit`, per-table `description`, `enum_domains`
per-value glosses, the run's scenario (`scenario_description` and
`scenario_name`), and the vendored
contract's pinned structural-column strings — as one typed, read-only
`Documentation` view. Construction is lazy and **permissive**, like the
sibling registries and unlike the strict `presentation_keys` accessor:
documentation has no consistency rules to enforce, so nothing is validated,
nothing inferred, and entry order and text are the sidecar's / the contract's
verbatim. Identifier errors surface per query (`TableNotFoundError` /
`ColumnNotFoundError` / `KeyError`) — the reader's identifiers-are-strict
posture.

**One authority per column — never both, never a fallback.** A column is
contract-answered iff the vendored pinned strings carry an entry for its
(family, name): the fixed `history` table's columns, the records-family
structural names (the structural taxonomy's identity / presentation /
lifecycle classes — `origin`, `origin_number` and `ref_kind__<name>`
included), and the membership-family structural names (`join_index`
included). Every other
declared column answers from its own sidecar entry — the `prop__` / `elem__`
/ `member__` families *and* any declared column matching no name family (the
taxonomy's no-role outcome, e.g. a `schema_drift`-renamed payload column read
back through corrupt→export). Sidecar authority for every non-structural
declared column is a total rule, not a silent fall-through: the view answers
a *meaning* question, and the taxonomy's loud no-role posture for data
pass-through is untouched. A per-run column carrying neither `description`
nor `unit` answers `None` — absence is silence, never placeholder prose.
Its `ColumnDoc.time` is the sidecar's mark, `instant` or `duration`; `None` says
neither, and a structural instant (`sim_time`) has none: the contract defines those
by name.

**Placeholder substitution.** A placeholder in a pinned string is substituted
exactly when the concrete column instance binds it: the column name binds
`<name>` (`ref_index__opened_by` renders "…the sibling `prop__opened_by`
column…"; `ref_kind__<name>` binds it the same way), the table name binds `<K>` / `<kind>` for records- and
membership-family strings. The `history` family's placeholders vary per row,
are bound by nothing, and are left verbatim — exactly the contract's
"embed verbatim" license, no more. The pinned strings are a contract-pinned
module literal — the same hardcoding class as the structural-temporal
mappings and the conformance checks' pinned column lists (§ Rationale).

**The structural columns an emit has.** `structural_columns()` answers each pinned
column that a declared table carries, once, by family and in the pinned order, with
its text and unit unbound: a reference's column stands under its template
(`ref_index__<name>`), so the answer names nothing of the world. `in_every_table`
says whether every table of the family has it. The dataset packs' columns page reads
it ([`datasets.md`](datasets.md) § The columns page).

**Table prose and the scenario.** `table_description` answers
`tables[].description` verbatim, `None` when absent; the fixed `history`
table answers `None` by construction — the contract carries its meaning as
contract prose, not sidecar prose. `scenario_description` and
`scenario_name` each answer their top-level field verbatim, `None` when
absent, with no fallback in either direction.

**A declared table's entry.** `table_entry(table_name)` returns the table's sidecar
entry verbatim (as `Sidecar.table` does), raising `TableNotFoundError` for an
undeclared name. It is how a documentation consumer learns a table's family (from
`category`) and a records table's kind (from `record_kind`) — read from the entry,
never from the name.

**Enum glosses share the routing surface's parse floor.**
`enum_options(kind, prop)` answers the ordered declared value objects as
`(value, gloss-or-None)` pairs. Membership and order equal the typed
values-only `enum_domains` surface — one parse floor
([`_enum_domains.py`](../../src/fabulexa_forge/reader/_enum_domains.py))
shared by both views, so the value sequence of `enum_options` is exactly the
typed tuple and the two surfaces can never disagree on the declared value
set. The typed routing surface is values-only; glosses live in the
documentation view alone. A lifecycle's state column is an ordinary
closed-domain column, so its state glosses are `enum_options(type,
"state__<L>")` — no lifecycle-specific documentation surface exists.

`ColumnSpec` carries the contract's eight optional per-column documentation
and value-declaration attributes (`description`, `unit`, `time`, `min`, `max`,
`immutable`, `required`, `extra_data`) and `TableSpec` carries `description`,
all verbatim, absent → `None`; the corrupter's round-trip invariant
quantifies over them ([`corrupters.md`](corrupters.md) § The base-emit
writer). `nullable` — the schema's ninth optional per-column attribute — is
deliberately unmodeled (§ Rationale). Method signatures and field shapes are
the definitions in
[`documentation.py`](../../src/fabulexa_forge/reader/documentation.py) and
[`sidecar.py`](../../src/fabulexa_forge/reader/sidecar.py); the downstream
consumers — the companion data dictionary, `init` annotations, corrupter
forwarding — are [`documentation-channel.md`](documentation-channel.md)'s
contract.

### Typed `prop__` columns and DuckDB read-back

`records__<kind>.prop__<name>` columns are read directly — there is no JSON blob to
expand (the producer writes one typed column per scalar property). `Emit.query`
returns values exactly as the DuckDB Python client yields them, applying no type
transformation. The codec-relevant types read back as:

| DuckDB column type | Python read-back |
|---|---|
| `BIGINT` | `int` |
| `DOUBLE` | `float` |
| `BOOLEAN` | `bool` |
| `VARCHAR` | `str` |
| `BLOB` | `bytes` |

These five are the codec-relevant types — the ones C6's round-trip handles — not an
exhaustive or enforced mapping. The contract lets a producer pick any DuckDB type so
long as C2 holds (`DECIMAL`, `DATE`, `TIMESTAMP`, `HUGEINT`, …); `Emit.query` returns
whatever the DuckDB client yields for such a column, untransformed.

`VARCHAR` carries four logical shapes that are all already text and therefore
byte-symmetric between `records__K.prop__p` and `history.value`: plain strings;
`repr(tuple)` for plain (non-collection-struct) tuple properties; `repr(frozenset)`;
and the id-string of a references-annotated property (`record_id[1]` only — the kind
lives in `ColumnSpec.references`). A consumer that wants a *decoded* value from
`history.value` (always `VARCHAR`) casts per the prop column's DuckDB type —
`int(text)`, `float(text)`, `text == "true"`, identity, or `ast.literal_eval(text)`
for tuple/frozenset. The reader documents this decode contract but exposes raw
`VARCHAR`; materializing decoded values belongs to the dimensional exporter (see
[Boundaries](#boundaries)). The *encode* direction of the codec is a conformance
concern — see [`conformance.md`](conformance.md) § The codec.

### Three read surfaces: row-tuple, batched and columnar

`Emit` exposes three read-only surfaces over the emit's database. `Emit.query`
returns materialized row tuples — what conformance and row-wise consumers need.
`Emit.query_typed` returns a `CarriedTable` (a `pyarrow.Table` and each column's DuckDB
type), the sanctioned **columnar** surface: the column types are DuckDB's own, one Arrow
cannot hold carried as its text ([`declared-types.md`](declared-types.md) § Carriage), so a
zero-row result still carries the typed schema
and a `CAST(NULL AS T)` column arrives as a typed all-NULL column rather than an
untyped object column. The dimensional writers materialize each output table through
`query_typed` — registering a typed Arrow table on a fresh output DB sidesteps the
all-null-object-column `register` failure class.

`Emit.query_typed_batches(sql, parameters, batch_rows)` is the columnar surface a batch
at a time, a context manager: the same columns, types and rows in the same order as
`query_typed`, as typed Arrow record batches of at most `batch_rows` rows, one held at a
time. Unlike `query_batches` it runs on the emit's own connection, which stays busy
until the block exits — no other statement may run on the emit inside it. A statement
that fails, at entry or at any fetch, raises `RunDatabaseError` (from the pull that
failed). The CSV writer reads every part through it ([`writers.md`](writers.md)).

**Staged relations.** A compiled spec may read relations forge materializes on the
emit's own connection: temporary tables, each built from its recipe the first time a
statement reads it, so later statements read the table rather than re-derive the recipe
(a horizon's truncated tables, [`derivations.md`](derivations.md) § The truncated-tape
surface; a range-guarded part, [`date-dimension.md`](date-dimension.md); a warehouse
table asked for whole, [`dimensional.md`](dimensional.md) § Surface). The caller
registers them first (`Emit.register_staged`; a spec carries its own, `QuerySpec.staged`),
and `query`, `probe`, `query_typed` and `query_typed_batches` run under the connection's
`StagingStore`, which builds what a statement reads and refuses, before it runs, a
statement naming a relation not registered. The store holds the two most recently used
horizons; a registration evicts beyond them, and an evicted horizon's tables and
registrations are forgotten. A **single-read** relation is dropped once the first
statement that consumes it completes — on `query_typed_batches`, when the block exits.
`Emit.probe` is `query` without consuming: it builds a single-read relation and keeps
it for the statement that reads it. A relation with neither a horizon nor a single
read is the same at every moment (a calendar or a supplement asked for whole): it is
built once and kept until the emit closes. So what the store holds is bounded by the
held horizons, never by the number of asks or windows. A relation may be **an author's
query** (`author_query`: a query table, [`dimensional.md`](dimensional.md)). It is built on
one thread, since its answer may depend on the order of adding, and with `temp` as the
search path, so that a table of the bundle named in it does not exist
(`staging.author_setting`; a name with the database in front, and DuckDB's own lists, are
still found). What it reads is built before, under the connection's own setting. Threads
and path are put back however the build ends, each by itself, and tried a second time if an
interrupt hits that very statement. An interrupt can still fall just beside it and leave one
of them, which is rare: a path that is left makes every read of the bundle fail, and none
give other rows, until an author's query puts it back or the emit is opened anew.
`Emit.probe_author_query` is
`probe` under the same setting, for a DESCRIBE of an author's text. Pinning
the session zone drops what is built, since a text without an offset may have been
read in the old zone; the next read builds it again. No staging changes what a
statement returns. `query_batches` reads on its own cursor, which cannot see the temporary
tables, and refuses a statement that names one.

`Emit.query_batches(sql, parameters, batch_rows)` is the **batched** surface: the rows
`query` returns for the same statement, in the statement's result order, as an iterator
of non-empty batches of at most `batch_rows` tuples. Each call reads from its own
DuckDB cursor on the emit's database, so several batched answers read concurrently and
the emit's own connection stays free for `query` while they stream. The streaming engine
reads every stream through it ([`streaming.md`](streaming.md) § Bounded reading); an
answer holds one batch, never its whole result.

| Condition | Result |
|---|---|
| `query_batches` called | Nothing executes until the first batch is pulled |
| First pull | A fresh cursor copies the connection's session zone, then executes the statement; the first batch returns |
| Each batch | At most `batch_rows` rows, in result order, values exactly as `query` returns them; no batch is empty |
| Result exhausted | The iterator ends and its cursor is closed |
| Iterator closed or collected before exhaustion | Its cursor is closed |
| Statement fails, at execution or at any fetch | `RunDatabaseError`, raised from the pull that failed |
| The emit is closed while a batched answer is live | The next pull raises `RunDatabaseError` |
| An answer is closed or collected after its emit was closed | Nothing happens and nothing raises |

A cursor runs under the emit connection's session state as it stands at the first
pull. Registered functions resolve on a cursor as they do on the connection; the
session zone does not carry over by itself, so the surface copies it (§ The
session-zone pin). All three surfaces keep the connection encapsulated; none hands out
a raw connection or cursor (`pyarrow` is already a package dependency, imported lazily
like `duckdb`).

### Faithful-read SQL builders

The reader is the **sole faithful namer of base tables**: the compose-time builders in
[`relations.py`](../../src/fabulexa_forge/reader/relations.py) return canonical
`SELECT` strings over a single base table, which a consumer embeds as a subquery and
materializes through `Emit.query` / `Emit.query_typed`. Each is sidecar-driven, takes
only the `Sidecar` (or `Emit`) and plain values — a `fork_path`, a kind, a property, a
predicate mapping — never a mode's config type, and carries **no `ORDER BY`** (the
consumer's representation step imposes order). They reshape nothing: the rows are the
base-table rows that match.

| Builder | Relation | Filtered to |
|---|---|---|
| `build_records_relation_sql` | `records__<kind>`, full sidecar column list | `fork_path` + `records_filter`, a predicate over the kind's columns |
| `build_history_relation_sql` | `history` (the six fixed columns) | `fork_path`, `kind`, `property`, and — when given — a condition over `value` the caller renders ([`row-predicates.md`](row-predicates.md) § Literal typing) |
| `build_membership_relation_sql` | the entry `Sidecar.membership_table(owner_kind, property)` returns — its name read from the entry, never composed — full column list | `fork_path` + a `where` predicate over `elem__` and `member__<f>__kind` / `__id` columns |

Each predicate value is compiled by the one rendering authority
([`row-predicates.md`](row-predicates.md)). The builders own the half the
authority cannot: resolving each predicate column's DuckDB type from the sidecar,
so literals are typed against the column they compare to; a predicate column the table
lacks is a `ColumnNotFoundError`. A column may have any declared type; one that is not a
type name is a `SidecarStructureError` ([`declared-types.md`](declared-types.md)).

A missing table raises `TableNotFoundError` — for the membership relation, the
locator's error naming the `(owner, property)` pair. Field shapes and the exact SQL
are the function definitions in
[`relations.py`](../../src/fabulexa_forge/reader/relations.py).

**Names are composed in one place.** Within the reader, the derivations and the
dimensional, source, base, streaming, playback, companion, incremental and writer
surfaces, no site composes or parses a membership table name, and none parses a
records table name: a membership table is found by the locator, a table's family and
kind by its entry. A records table's name may be composed from its kind
(`records__<kind>`, the contract's naming rule, which C3 checks on every entry). The
one membership composition the reader keeps is conformance's check that each entry's
name equals the contract's naming rule (C3). The defect manifest's locators name a
table verbatim from the source sidecar and are checked against it
(`KnownLocatorTable`), never parsed.

These builders are faithful by construction — they name a base table and return its
rows narrowed only by branch and author predicates. A read that narrows by a
reference-graph fact, reconstructs versions, or resolves a reference is *interpretive*
and lives in the derivations layer ([`derivations.md`](derivations.md)), not here.

### Long-form `history` with implicit intervals

`history` is the long-form SCD-2 rendering the contract defines: one row per change
event, `value` always `VARCHAR`. There are **no** `valid_from` / `valid_to` columns —
the validity interval is implicit. A row's value holds over
`[sim_time, next row's sim_time)` within its `(fork_path, kind, record_id, property)`
series; the last row holds through the slice boundary. The canonical derivation of an
explicit `valid_to` is:

```sql
LEAD(sim_time) OVER (
  PARTITION BY fork_path, kind, record_id, property
  ORDER BY sim_time
)
```

well-formed because `sim_time` strictly increases within a series. The reader exposes
long-form `history` through `Emit.query` and documents this derivation; interval
materialization belongs to the dimensional exporter, the first consumer that needs it
(see [Boundaries](#boundaries)). Membership intervals are the parallel case:
`membership__*` rows carry explicit `joined_sim_time` / `left_sim_time`, so no `LEAD`
is needed there; the reader exposes them as-is.

### Per-column temporal semantics: `history_tracked` and `temporal_class`

Every value-carrying records column declares a pair of temporal attributes
(see [`bundle.md`](bundle.md) § Column temporal classes for what the classes mean):

- `ColumnSpec.history_tracked` — the SCD-class flag (C11): `True` for a type-2
  column (priors recoverable from `history`), `False` for type-1 (current value
  only), `None` when the column declares no flag.
  `Sidecar.history_tracked_available()` reports presence by inspecting any column.
- `ColumnSpec.temporal_class` — the column's declared point-in-time class. The field
  is `str | None`, **deliberately not** enum-typed: the sidecar's declared value is
  carried **verbatim**, neither validated nor coerced at parse. The reader reads,
  conformance judges — C13's enum clause must be able to *see* an out-of-enum
  declared value, and `validate` reads through the reader, so a parse-time rejection
  (or a coerce-to-`None`) would hide the very defect `validate` exists to report.
- `ColumnSpec.may_be_emptied` — `True` when a `history` row of the property after a
  series' first may hold NULL: the property can be emptied and filled again
  ([`bundle.md`](bundle.md) § Column temporal classes). Absent → `None`. The reader
  carries it and judges nothing; C22 admits a late NULL only where it stands, and C12
  holds where it may stand. `corrupt`'s writer forwards it, so a corrupted bundle keeps
  the mark its source carried.

The narrowing from the verbatim string to the typed `TemporalClass` literal
(`"constant" | "tracked" | "slice_only"`) happens in exactly one place:
`Sidecar.temporal_class(table_name, column_name)`. Every surface that needs a class
(the source exporter's audited-set resolution — see [`source.md`](source.md)) resolves
through it, so any holder of a sidecar resolves a class without an open connection.
The accessor raises `TemporalClassUnavailableError` for a column with no usable
class — three cases, distinguished in the message: the column carries neither
temporal attribute (a structural, identity, or membership column — conformant, but
with no temporal semantics to ask about); it declares `history_tracked` but no
`temporal_class` (non-conformant, C13); or it declares a value outside the
three-class enum (non-conformant — C13's enum clause, and C1, since the vendored
schema enum-constrains the value). The non-conformant messages direct the caller to
`fabulexa-forge validate`.

**Never inferred.** A column that declares no class has no class. Deriving a class
from `history_tracked` is precisely the fiction the class attribute exists to
delete — a `history_tracked: false` column may be genuinely constant *or* mutable
with an unknowable past, and only the declared class distinguishes them. A surface
that needs a class refuses rather than guessing.

**No class gate at open.** `open_emit` does not refuse an emit whose `prop__`
columns carry no `temporal_class`, nor one whose declared class is outside the enum;
the sidecar model carries the declared value verbatim. Refusing at open would make
`fabulexa-forge validate` unable to *diagnose* the very emit you would reach for it
with, since validate reads through the reader. The reader reads, conformance judges
(C11, C13), and the modes refuse what they cannot answer honestly.

The dimensional exporter reads the flag to split tracked-vs-static columns purely
from the sidecar; a flag-absent emit is refused at validation rather than
reconstructed by `history`-table inference (see [`dimensional.md`](dimensional.md)
§ SCD-2 wide reconstruction). Signatures and the exact error taxonomy are the
definitions in [`sidecar.py`](../../src/fabulexa_forge/reader/sidecar.py) and
[`errors.py`](../../src/fabulexa_forge/reader/errors.py)
(`TemporalClassUnavailableError`, `ColumnNotFoundError`).

### Determinism and row order

The reader is a pure, read-only function of the emit files (Invariant 1). DuckDB scan
order for an unordered `SELECT` is **not** contractually byte-stable, consistent with
the producer's "binary file determinism not guaranteed". The *logical* order is
pinned by the producer on write (append order, creation order); a consumer that needs
a stable read order specifies `ORDER BY`. The reader adds no nondeterminism and
imposes no implicit ordering.

### The session-zone pin

Every connection the reader opens starts in UTC, and
`pin_session_timezone(emit, anchor)` sets it to the resolved anchor's IANA zone.
Every caller that resolves an anchor calls it, before any relation materializes: the
export driver, the streaming engine's eager pass, and both playback tiers' `open`
([`playback.md`](playback.md)). With no resolved anchor there is no call and the
session stays in UTC, so the machine's own zone never reaches a value. The pin is
connection-scoped, so it covers all three of the reader's query surfaces; it is a pure
function of the resolved anchor (same anchor → same session state → byte-identical
zone-bearing text forms on any machine); and it is set only through the reader — no
export mode's render and no writer touches session state. An open emit has **one zone,
the last anchor pinned on it**: two heads with different anchors over one emit share it.
What prints in that zone is [`declared-types.md`](declared-types.md) § One zone for a
zoned value.

A DuckDB cursor does not inherit its connection's session settings: a cursor opened
after the pin runs under the process's default zone. `query_batches` therefore reads
the connection's `current_setting('TimeZone')` at its first pull and sets it on the new
cursor before executing, so every read of an invocation, batched or not, renders under
the one pinned zone. Without the copy, output would depend on the machine: an `instant`
render at minute grain from an 1880 New York anchor (local mean time, −4:56:02) renders
`1880-01-01 00:00:00` through `query` and `1879-12-31 23:59:58` through an uncopied
cursor under `TZ=UTC`. Every pin happens before any batched answer is pulled — at open,
or in a mode's eager pass — so the copy always sees the invocation's zone.

The pin is the mechanism that makes zone-bearing serialization — the
`TIMESTAMP WITH TIME ZONE` election's CSV text form
([`writers.md`](writers.md)) — independent of the executing machine's
locale and session zone: the anchor zone, never the session zone, governs
every zone-bearing text form the writers produce.

The pin has one sibling of the same species — connection-scoped session
setup that changes no read: at open, the reader calls the shared SQL
utilities' `register_render_functions` to register the two JSON functions
(`forge_json_keys`, which renders, and `forge_json_kept`, which the folds
compare by) on the emit's connection ([`json-keys.md`](json-keys.md)
§ Batched functions). The registration installs capability, not
transformation: each is a pure function of its arguments, no read surface,
sidecar accessor, or query API is election-aware, and neither runs but in a
query a mode compiled from a `json_keys` election. Both take a batch of cells
per call. A function the database already holds is not registered again:
DuckDB shares one function catalog across every connection to a database.

### DuckDB resources

The emit's database opens under three connect settings, each read from the environment
at open and each with a default. They govern where DuckDB works and how much memory it
may hold, never what a read returns: no result depends on them, and every cursor the
batched surface opens runs under them. Two more settings are fixed: DuckDB neither installs nor
loads an extension by itself (`autoinstall_known_extensions`, `autoload_known_extensions`),
which it does by default as soon as a statement names something of one. A result would then
depend on the machine's home folder and its internet connection; as it is, such a statement
fails. The same holds where forge asks DuckDB about a type that a sidecar or a config names.
JSON and time zones are built into DuckDB's Python package and work.

| Setting | Environment variable | Default | Refused at open |
|---|---|---|---|
| `threads` | `FABULEXA_FORGE_DUCKDB_THREADS` | 4 | anything but a positive integer: `RuntimeEnvironmentError` |
| `memory_limit` | `FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT` | `3GiB` | a size string DuckDB refuses: `RuntimeEnvironmentError` |
| `temp_directory` (the spill directory) | `FABULEXA_FORGE_DUCKDB_TEMP_DIR` | `<tempfile.gettempdir()>/fabulexa-forge-duckdb-<pid>`, created on the process's first open and removed at process exit | an empty value, or a directory that cannot be created: `RuntimeEnvironmentError` |

DuckDB's own thread default is the core count, and peak memory grows with threads, so
the cap makes a run's peak a property of the run rather than of the machine. Past the
memory limit, DuckDB spills sort and join state to the spill directory. A query that
cannot finish within the limit even with spill fails with DuckDB's out-of-memory error,
surfaced as `RunDatabaseError` with one sentence appended naming
`FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT`. An overriding spill directory is created if
absent and never removed; the default one is never beside the emit, whose directory may
be read-only and is the author's. DuckDB refuses a second connection to one database
under a different configuration, and refuses to move a spill directory it has used, so
a process keeps one setting of each for its life.

**Other databases under the same settings.** `with configured_connection(database) as
conn:` opens any other DuckDB database for the length of the block — `":memory:"` or a file created or opened read-write — under the
emit connection's settings, built by the one settings builder `open_emit` also
reads, so every reader-opened connection carries the same thread cap, memory limit and
spill directory, and no extension, with the same refusals (`RuntimeEnvironmentError`). Each configured
connection spills into its own `conn-<n>-<random>` subdirectory of the process spill
directory (`n` a per-process counter, the directory created atomically on open and
removed, with the connection closed, when the block ends, under a user-set
`FABULEXA_FORGE_DUCKDB_TEMP_DIR` too — the user's directory itself is left in place).
What the process keeps is bounded by the connections open at once: a registry of the
open connections' subdirectories, and one exit hook, registered on the first open,
that removes those still open at exit; the emit connection spills into the process
spill directory itself. Two configured connections therefore never share spill files,
and two processes sharing one user-set directory never remove each other's. A database
that cannot be created or opened raises `ExportRuntimeError` reading `failed to open
DuckDB database at <path>: ...`. A file the process already holds open under DuckDB's
defaults, a notebook reading the warehouse between two windows, is opened beside that
connection: DuckDB shares one instance per file, so forge's connection runs under the
resources the caller's opened it with and changes none of them. One the caller holds open
read-only or with a configuration of its own is refused. `run_database_error` is the reader's one translation
of a DuckDB failure into `RunDatabaseError`, the out-of-memory sentence included. It drops
the trace of local paths (`At: <path>(<line>)`) DuckDB appends to an error raised in a
registered Python function; the chained exception keeps it. It is public so a configured connection reports running out of memory exactly as the
emit connection does. The DuckDB writer's output file and the incremental cursor's read
of it ([`writers.md`](writers.md)), and the corrupter's working connection and its output
`run.duckdb` ([`corrupters.md`](corrupters.md)), open this way.

The default limit is measured, not derived. Under `3GiB`, every measured run on the
security-logs and nhs emits of composite `5f64ab82` — every export mode one-shot and
windowed, every streaming configuration in both formats, stream playback's seek and the
headless mixer, 212 invocations at the default thread cap — peaked under 4 GiB, the
working bound; the highest was 3.465 GiB, security-logs' source drip, window 13. The
measurement ran on a host with transparent huge pages set to `madvise`; figures taken
before 2026-12-04, in this tree's other docs, were taken with THP `always`, under which
the same compiles peaked between 5 % and 65 % higher.

## Invariants

1. **Determinism.** The reader is a pure, read-only function of the emit files: the
   same emit yields an identical `Sidecar`, identical `Emit.query` results for
   identical SQL, and an identical `ConformanceReport`. It consumes no RNG, no clock,
   no network. Unordered scans are not byte-stable; a stable order is the consumer's
   `ORDER BY`.
2. **Version-gating.** Any `base_format_version` ≠ `SUPPORTED_BASE_FORMAT_VERSION` is
   refused at `open_emit` with `UnsupportedBaseFormatVersionError`. No auto-upgrade,
   no best-effort read, no dual-version support. The supported version appears as a
   literal exactly once —
   [`fabulexa_forge.SUPPORTED_BASE_FORMAT_VERSION`](../../src/fabulexa_forge/__init__.py)
   — and every other site, the test tree included, imports it (see
   [`README.md`](README.md) § Inputs and fixtures for the fixture-side half of this
   invariant).
3. **Integrity-preservation.** The reader opens `run.duckdb` read-only and never
   writes `base.json`; it fabricates nothing and surfaces exactly what the sidecar
   and DuckDB contain. It is the faithful foundation on which the exporter "reshape,
   never fabricate" invariant rests.
4. **Sidecar-authoritative.** Table and column discovery flow exclusively from the
   sidecar. The reader hard-codes no column list from the spec for discovery; the
   only restated spec column lists live in the conformance checks, used solely to
   *validate* (see [`conformance.md`](conformance.md)).
5. **Total records-column classification.** Every records-category column
   classifies through the one taxonomy (`records_column_role`), and *no role*
   is loud everywhere: a recorded failure in conformance, a raised error in
   export planning. No consumer of records columns falls through on an unknown
   name.
6. **Registries are verbatim and slice-stable; role is read, never inferred.**
   The `types`, `lifecycles` and `engine_kinds` descriptors carry the sidecar's
   entries exactly; no accessor infers an entry, narrows one to observed rows, or
   re-derives one from names. A kind's role comes from `Sidecar.role_of` alone, and
   no surface derives it from table shape, name, or data. The kind is the finest
   unit the reader declares: no reader surface accepts, derives, or emits a
   partition of one kind's rows.
7. **One owner of the structural-temporal facts.** Exactly one module answers
   "does this structural column carry an instant, and which one" and "may this
   records structural column change after creation". A mode that needs either
   answer reads it from the reader; a mode holding a private copy is a defect.
8. **The instant vocabulary is presentation-free.** No output name appears in it;
   naming belongs to the mode that renders the column.
9. **Only the contract's three table categories are admitted.** An unrecognised
   `category` is refused when the sidecar is read, so no consumer ever sees one —
   which is what makes an unrecognised category at the structural-temporal surface
   a caller error rather than emit data.
10. **Presentation-key claims are verbatim and coherent-or-refused.** The
    `PresentationKeys` view carries the block exactly as the sidecar declares it —
    nothing inferred, nothing narrowed to surviving rows — and an incoherent
    present block raises `PresentationKeysInvalidError` at the accessor rather
    than yielding a silently-mended view. Absence is "no claims", never an error.
11. **Documentation resolves from one authority, verbatim.** Every
    `Documentation` answer traces to exactly one source — the vendored
    contract strings for structural columns, the sidecar for every other
    declared column — with no fallback across authorities and no inference
    from names, types, or rows; the only transformation is
    instance-placeholder substitution, which binds names the contract says
    the instance binds.
12. **The session zone is the reader's alone to set.** It is UTC from the open until
    an anchor-resolving caller pins the anchor's zone, and only through the reader;
    no render and no writer touches session state. The pin is a pure
    function of the resolved anchor, and it reaches every cursor the batched
    surface opens.
13. **Resource settings never reach a result.** The thread cap, the memory limit
    and the spill directory change where and how DuckDB works, never what a read
    returns; a query that cannot finish within the limit fails loudly rather than
    returning less. Nor does what is installed on the machine: a statement that needs a
    DuckDB extension fails everywhere.
14. **Orphan keys are one key per id.** `Sidecar.orphan_keys` maps each
    `(kind, record_id)` to exactly one `OrphanKey`, the union over every
    `forge_corruption` entry; a marker that records one pair with two keys refuses
    at every read, never resolves to either.

## Validation Rules

`open_emit` rejects at open time, in this order:

| Step | Condition | Result |
|---|---|---|
| 1. Locate | `emit_dir`, `run.duckdb`, or `base.json` missing | `EmitNotFoundError` |
| 2. JSON parse | `base.json` is not valid JSON | `SidecarParseError` |
| 3. Version gate | `base_format_version` is a present integer ≠ `SUPPORTED_BASE_FORMAT_VERSION` | `UnsupportedBaseFormatVersionError(found_version=…)` — no auto-upgrade |
| 4. Structural floor | `base_format_version` absent or non-integer; or a required floor field absent/mis-typed (branches a non-empty list; tables a list; each table has `name`/`category`/`columns`/`rows`; each column object has `name`/`type`; each branch has `fork_path`/`parent`/`forked_at`/`slice_at`, `parent` present and `str` or `null`, `forked_at` present and an integer or `null`); or a table's `category` is outside `{fixed, records, membership}`; or a registry (`types` / `lifecycles` / `engine_kinds`) is absent, not an object, or has an entry missing a floor member (§ Opening is light) | `SidecarStructureError` naming the table, branch, or registry entry and member |
| 5. Open DuckDB | an environment setting is refused (§ DuckDB resources) | `RuntimeEnvironmentError` |
| | `run.duckdb` present but not a readable DuckDB database | `RunDatabaseError` |
| else | all of the above pass | an open `Emit` |

The reader error hierarchy is operational/structural only; the definitions and the
`found_version` payload live in
[`errors.py`](../../src/fabulexa_forge/reader/errors.py). Conformance *failures* are
never reader errors — they are failing `CheckResult`s (see
[`conformance.md`](conformance.md)).

Rules that run after open time:

| Call | Condition | Result |
|---|---|---|
| `Sidecar.forge_corruption`, `Sidecar.orphan_keys` (each access) | the member is present and malformed, an entry's `orphan_keys` is malformed, or two records of one `(kind, record_id)` carry different keys | `SidecarStructureError` (§ The corruption marks) |
| `cast_to_declared_type`, `build_orphan_key_relation_sql`, `Emit.query_typed` | a declared type is not a type name, or cannot be carried out of DuckDB | `SidecarStructureError` ([`declared-types.md`](declared-types.md)) |
| `Sidecar.presentation_keys()` (lazy, first call) | a present block violates a coherence clause | `PresentationKeysInvalidError` (a `ReaderError`) naming the kind and clause (§ The presentation-keys registry is strict on read) |
| `Sidecar.role_of(kind)` | `kind` is in neither registry | `KeyError` |
| `Sidecar.role_of(kind)` | the declared role is outside `{"dimension", "fact"}` | `RegistryValueError` (a `ReaderError`) |

A defective block, role or corruption mark therefore fails the call that consumes it,
never the open.

The structural floor extends to the documentation attributes permissively: a
mis-typed optional attribute (a non-string `description`, a boolean `min`)
parses as absent (`None`) — schema conformance is C1's job, and the floor
stays a floor. A mis-shaped `enum_domains` gloss likewise parses as
gloss-absent, while a malformed value object drops whole under the typed
surface's floor — one floor, two views, so the documentation view never
answers a value the routing surface dropped.

## Rationale

- **Open-light, validate-heavy.** Coupling "open" to "conform" would make a malformed
  emit un-openable, so `validate` could never *report* what is wrong — it could only
  fail to construct. Splitting them lets the negative fixtures open and be diagnosed,
  and lets a caller open a known-good emit without paying for a full conformance pass
  every time.
- **Version-gate before structural parse.** A newer-version sidecar may add required
  fields the current parse rejects. Gating first guarantees the human-facing error is
  "unsupported version N", the actionable message, not an opaque structural complaint
  about a field that exists only in an unsupported version.
- **The class is carried verbatim and narrowed in one place.** Typing
  `ColumnSpec.temporal_class` to the enum — or rejecting an out-of-enum value at
  parse — would make a C13-non-conformant emit unreadable, and `validate` reads
  through the reader. Carrying the declared string verbatim and narrowing it only in
  `Sidecar.temporal_class()` keeps diagnosis possible while giving every consumer a
  single typed resolution point with a uniform refusal
  (`TemporalClassUnavailableError`) instead of scattered `history_tracked`-based
  guesses.
- **One query primitive, not a query builder.** The dimensional and source exporters
  need real SQL — `LEAD` window functions for implicit intervals, equality joins on
  references. A constrained builder would be torn down immediately. `Emit.query`
  keeps the connection encapsulated (the reader is the sole opener) while admitting
  the SQL those exporters require; the reader-first discipline is enforced by
  convention (names derive from the sidecar), not by sandboxing. Identifier quoting on
  interpolated names lives in the conformance checks (see [`conformance.md`](conformance.md)
  § Identifiers vs values).
- **Columnar reads are a reader method, not a writer's raw connection.** The DuckDB
  writer's Arrow path needs typed Arrow tables from the input, and reader-first forbids
  a writer opening `run.duckdb` itself; `Emit` deliberately exposes no raw-connection
  accessor. So columnar input reads are `Emit.query_typed`, alongside the row-tuple
  `query`, while output writing is writer-side. Keeping Arrow purely writer-side is
  impossible under reader-first — the writer would have no sanctioned way to read the
  input columnar.
- **Batched reads are a reader method, each on its own cursor.** Every read of
  `run.duckdb` goes through the one reader, so the bounded read the streaming engine
  needs is a reader surface, not an engine-side cursor. A cursor per answer is what
  lets stream playback keep its promise that outstanding answers pull independently,
  and what lets the engine query identity indexes on the connection while its streams
  read: one shared cursor would invalidate each answer's result at the next statement.
  A batched read streams — in a synthetic probe, an unordered three-million-row read
  peaked at 108 MB against 3.7 GB through `fetchall`; an ordered read keeps DuckDB's own sort state,
  which the memory limit bounds.
- **The batched columnar read runs on the emit's connection, not a cursor.** A writer's
  part may read staged relations, temporary tables only the emit's connection sees; a
  cursor of its own could not read them. The writer runs one part at a time and nothing
  else on the emit meanwhile, so holding the connection for the length of the read costs
  it nothing the per-answer cursor would give back.
- **The zone is copied per cursor, not pinned globally.** One statement at the first
  pull keeps the zone a property of the invocation. A `SET GLOBAL` pin would reach every
  other connection the process holds on the same database.
- **A memory limit with spill, chosen by measurement.** DuckDB's own default reports no
  effective limit on this host's connections (1638.3 PiB), so without one a query's
  sort and join state grows until the process does. A limit makes DuckDB spill instead,
  and output does not depend on where its state lives. The default is the highest rung
  of a ladder down from 3 GiB under which every measured run of every mode peaked under the 4 GiB working bound
  with Python's side included; it is an environment setting beside the thread cap
  because, like the cap, it is a property of the host a run executes on.
- **One owner for facts the sidecar does not carry.** The contract's structural
  temporal facts are real and fixed, but invisible to the emit, so every consumer
  needing one would otherwise encode it at the point of use — and independent
  encodings of "which records structural columns hold an instant" drift apart, each
  narrowing for a local reason no other site knows about. The failure is not
  hypothetical: a records-grain fact could not render its own birth instant, because
  the timestamp allowlist admitted only `last_mutation_sim_time` while the raw
  projection surface admitted all three, so the two surfaces disagreed. For a
  short-lived record — created, then deactivated, with no writes between — that
  reachable instant is the *close* time on every row, leaving the natural event time
  with no expression and no effective-dated join against an SCD-2 dimension. One
  reader-owned answer is what keeps the surfaces from diverging again.
- **The instant is a contract fact; the name is presentation.** Which instant a
  column carries is pinned by the contract and belongs in the reader. Which
  real-world name that instant takes in an output is a mode's policy, and belongs to
  the mode. Splitting them is what lets three different naming policies rest on one
  set of facts instead of three privately-maintained ones.
- **Naming a column list in code is correct for a pinned prefix.** The prohibition
  on hard-coding column lists exists because the *variable tail* of a table is
  producer-extensible; it has no force against the structural prefix, which the
  contract pins by name and position and conformance checks. The structural-temporal
  mappings and the table-category set restate the vendored schema deliberately, and
  are the same hardcoding class as the conformance checks' pinned column lists.
- **Category is the one value narrowed at parse.** The sidecar reader's posture is
  otherwise permissive — parse structurally, diagnose values in `validate` — and this
  one field departs from it. The structural-temporal surface raises on an
  unrecognised category as a *caller* error, and that signal is honest only if no
  emit-supplied category can reach a consumer unvalidated. The narrowing moves the
  diagnosis of an out-of-set category from a C1 `CheckResult` to the structural
  floor; it does not remove it, and it matches the observable behavior of a *missing*
  category.
- **Strict on read where no conformance check owns the diagnosis.** The sibling
  registry views (`types`, `lifecycles`, `engine_kinds`) parse leniently above
  the floor because C1 and C12 own their diagnosis; no check owns the
  `presentation_keys` block's coherence rules — conformance is the published
  procedure, reimplemented verbatim, and forge invents no check of its own — and
  a silently-mended block would feed wrong
  keys to a consumer building a merge or join key on them. So the accessor
  refuses instead, placing enforcement at the moment claims are about to be
  used: a defective block fails exactly the claim-consuming paths and no others.
- **The documentation view is permissive where `presentation_keys` is
  strict.** Strictness exists to refuse claims a consumer would key on;
  documentation has no consistency rules and no consumer keys on it, so a
  lenient verbatim carry (the sibling-registry posture) is the honest read,
  and identifier strictness per query is the only refusal that means
  anything.
- **`nullable` is deliberately unmodeled.** The schema's eighth optional
  per-column attribute is not documentation: it restates the written catalog
  (C2's territory), the schema licenses its omission, and a corrupter may
  legitimately change a column's effective nullability. Because the reader
  does not model it, the corrupter writer's round-trip invariant — quantified
  over the attributes the reader models — regenerates columns without it,
  correctly describing what was written.
- **Exposing `pinned_ids` / `enum_domains` / `runtime` as typed accessors.** These are
  the reader's named deliverables, and `pinned_ids` is a conformance input (C9 reads
  it). Fixing them as typed accessors gives exporters a stable reader surface to build
  against. Rebasing math off `runtime` is a downstream consumer's work.
- **The kind is the atom.** The contract gives every distinct record shape its own
  declared type with its own records table, so a kind's rows share one column
  list, one role, and one set of origins. A partition inside a kind — reading a
  `prop__<type>_type` column as a discriminator, say — would be a second type
  system forge invented over author data; a `<type>_type` column is an ordinary
  author property. Splitting one kind across several outputs is an author's
  selection, which every mode's `where` and `state` already express.
- **Registries are exposed, not summarised.** A consumer needing a type's origins,
  its lifecycle states, or an engine kind's collections reads the declared entry,
  because each is a contract fact a mode would otherwise reconstruct from column
  names — exactly the inference the sidecar-authoritative rule forbids. Exposing
  `role` verbatim and narrowing it only in `role_of` follows the `temporal_class`
  pattern for the same reason: C1 must see an out-of-enum value, and every
  consumer still meets one typed answer with a uniform refusal.

## Boundaries

What the reader deliberately does not own:

- **Branch reshaping.** The reader exposes every branch via `Sidecar.branches()` and
  imposes no branch restriction at open time; it never selects, slices, or pairs
  branches. Choosing which branch's rows an exporter emits is a reshaping concern that
  belongs to the per-branch consumer. The contracted single-branch invariant is
  enforced downstream of the open: `validate`'s C8 asserts exactly one branch (see
  [`conformance.md`](conformance.md) § The checks) and the derivations layer's
  `require_single_branch` guard enforces it at derivation time. `open_emit` is
  branch-agnostic: a multi-branch emit opens rather than failing to construct, so C8
  can diagnose it.
- **Interval materialization and value decode.** The reader exposes long-form
  `history` and documents the `LEAD` derivation and the per-type decode contract; it
  never materializes `valid_to` columns or decoded Python values. Interval
  reconstruction is the versioned-intervals derivation
  ([`derivations.md`](derivations.md)), which the dimensional mode composes; decode
  helpers land with the consumer that needs decoded values.
- **Output writers.** Reading the emit is the reader's: `Emit.query` (row tuples) and
  `Emit.query_typed` (columnar Arrow) are both reader surfaces, since reader-first
  forbids a writer opening `run.duckdb` itself. *Writing* output — CSV / DuckDB /
  Parquet files — is a writer concern; the reader produces no output artifact.
- **Timestamp rebasing.** The reader exposes `RuntimeAnchor`; mapping `sim_time`
  through the anchor to wallclock is a downstream exporter concern.
- **Conformance assessment.** The reader *opens*; assessing whether an emit conforms
  (C1–C13, C15–C26) is [`conformance.md`](conformance.md)'s surface, which reads through the
  `Emit` this reader produces.
- **Presentation-column detection.** The reader classifies columns by contract
  family, never by origin. The emit carries no marker distinguishing a
  producer-minted column from an author-declared one, and no inference recovers one
  reliably, so the reader offers no such distinction for a consumer to lean on.
- **Record-kind archetypes.** The reader says which instant a structural column
  carries, never which instant a given output *should* mean. Whether a fact's event
  time is its creation or its close is the author's modelling decision (Principle
  #7); classifying kinds into archetypes to guess it would invent a mapping the
  author must specify.
- **Key declaration policy.** The reader exposes the claims;
  whether and how an export turns them into declared constraints — the
  `declare_keys` capability, its per-table resolution rules, and the writer
  materialization — is [`declared-keys.md`](declared-keys.md)'s contract. The
  reader validates claims against the sidecar's own registries, never against
  data.
- **Class policy.** The reader *resolves* a column's class; what a consumer does with
  it is that consumer's contract. The audited-set resolution that consults the class
  is the source exporter's ([`source.md`](source.md)); a policy that refuses or omits a
  `slice_only` column from an export, or a point-in-time fold that leans on the
  genesis guarantee, belongs to the mode or derivation that owns the output shape.

## Related

| Document | Why |
|---|---|
| [`declared-types.md`](declared-types.md) | The rule for producer-declared types: the cast, carriage out of DuckDB, and what prints in the session's zone |
| [`conformance.md`](conformance.md) | The C1–C13, C15–C26 conformance contract that reads through this reader |
| [`bundle.md`](bundle.md) | Consumer-side orientation to the format — the column temporal classes and the genesis guarantee the temporal accessors surface |
| [`source.md`](source.md) | The audited-set resolution — the first consumer of `Sidecar.temporal_class` |
| [`derivations.md`](derivations.md) | The interpretive layer that composes the faithful-read builders — the home for reads that reconstruct versions or resolve references |
| [`row-predicates.md`](row-predicates.md) | The predicate grammar and the rendering authority the builders' predicate conditions compile through |
| [`dimensional.md`](dimensional.md) | The first reshaping consumer — uses `query_typed`, the `history_tracked` flag, and the faithful-read builders |
| [`corrupters.md`](corrupters.md) | The base-emit-writing consumer — materializes every table via `query_typed`, reads column metadata and reference targets from the `Sidecar`, reuses the single-branch guard, opens its working and output databases through `configured_connection`, and reads and extends the corruption marks |
| [`declared-keys.md`](declared-keys.md) | The `declare_keys` capability — the consumer the strict `presentation_keys` accessor exists for |
| [`documentation-channel.md`](documentation-channel.md) | The downstream documentation channel — the inheritance/provenance rules and render sites built on the documentation view |
| [`temporal-elections.md`](temporal-elections.md) | The session-zone pin's consumer — the elected temporal renderings whose zone-bearing serialization the pin makes machine-independent |
| [`value-rendering-elections.md`](value-rendering-elections.md) | The value-election surface whose rendering scalar the reader registers at open — the session-zone pin's sibling species of connection-scoped setup |
| [`../../contract/base-format.md`](../../contract/base-format.md) | The vendored input contract the reader adapts to (sidecar shape, table categories, type mapping) |
| [`../CAPABILITIES.md`](../CAPABILITIES.md) | Feature inventory and status |
| [`README.md`](README.md) | Design index, package layout, staged roadmap |
| [`../../CLAUDE.md`](../../CLAUDE.md) | Principles, the isolation boundary, vocabulary |
