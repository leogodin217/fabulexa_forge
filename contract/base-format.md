# Base Format

The on-disk shape of one **base-layer emit** — a standalone, self-describing dataset (`run.duckdb` + `base.json`) that looks like production data. The base layer is the canonical machine-readable rendering; downstream tools consume a base-layer emit and either reshape it (exporters: dimensional warehouses, DW staging, denormalized views) or inject data-quality problems (corrupters, which produce new base-layer emits with intentionally broken semantic conformance).

**Purpose.** Define the contract precisely enough that any producer or consumer — in any language, in any repo — can implement this format without depending on any package other than DuckDB itself.

**Status.** Reference producer is the Fabulexa publishing step. The conformance procedure (C1–C13 and C15–C26; C14 is vacant) is verified by the producer's own conformance suite and by a standalone reference checker, `check_published_conformance.py`, shipped in the producer's repository (not alongside this document).

**Audience.** Producers (the Fabulexa publishing step, or any base-layer producer, in any repo or language), consumers (exporters, corrupters, analyst tooling, third-party tools).

---

## Contract surface

The contract is **two artifacts per emit**, not a Python package:

```
<emit_dir>/
  run.duckdb        ← base-layer tables (described by base.json)
  base.json         ← sidecar manifest enumerating tables and columns
```

| Artifact | Defined by | Consumed by |
|---|---|---|
| `run.duckdb` | DuckDB's own format | DuckDB (any version supporting the schema written) |
| `base.json` | `base-format.schema.json` (sibling of this doc) | Any reader of any kind |

**`BASE_FORMAT_VERSION = 20`** — lives in the sidecar JSON, not in any Python package. No code imports needed to learn the version.

---

## Required tables

Three table categories. The set of tables is fixed by the scenario and the emit's schemas, never by the rows: every emit, at every slice, has every table below, empty ones included (zero rows, present in the DuckDB and in the sidecar).

| Category | Table name(s) | Cardinality | Rows scope |
|---|---|---|---|
| `fixed` | `history` | exactly one | one row per change event per history-tracked property per record |
| `records` | `records__<kind>` | one per type the scenario declares, and one per engine kind the sidecar's `engine_kinds` block lists | one row per `(fork_path, record_id)` reflecting end-of-slice state; may be zero |
| `membership` | `membership__<kind>__<property>` | one per collection-struct property of every kind with a records table | one row per membership interval; may be zero |

**Table names are composed, never parsed.** A records table's name is `records__` plus its sidecar `record_kind`; a membership table's is `membership__` plus `record_kind`, `__` and `property`. A kind name (`engine__queue`) or a property name (`capacity__holders`) may itself contain `__`, so a consumer reads the kind and property from the sidecar entry, never by splitting the table name.

**Table order.** Tables are created, and listed in the sidecar's `tables`, in this order: `history`, the records tables by kind name, then the membership tables by kind name and, within one kind, in the order of its collection properties in the kind's schema.

Tables MUST NOT exist beyond these three categories. Readers gate on the sidecar's format version.

---

## Fixed-category column lists

### `history`

Six required columns, in this order:

| # | Column | Type | Meaning |
|---|---|---|---|
| 1 | `fork_path` | VARCHAR | branch this row is attributed to (canonical) |
| 2 | `kind` | VARCHAR | record kind whose property changed |
| 3 | `record_id` | VARCHAR | id of the record whose property changed (kind is column 2) |
| 4 | `property` | VARCHAR | name of the property that changed |
| 5 | `sim_time` | BIGINT | simulation time the change took effect |
| 6 | `value` | VARCHAR | new value at `sim_time`, text-encoded by the codec |

`history.value` is always VARCHAR. Consumers cast on read. See *Recommended type mapping* for codec rules; a tracked any-kind reference's value is `<kind>:<id>` (§ References).

`history.property` is the property's name, an engine-written name included (§ Engine-written columns), so `prop__` plus `history.property` is always the property's `records__<kind>` column.

**Long-form SCD-2.** `history` is the *long-form* rendering of SCD-2 property history: one row per change event, ordered by `sim_time` within each `(fork_path, kind, record_id, property)` series. The validity interval is **implicit** — a row's value holds over `[sim_time, next row's sim_time)` for the same series, and the final row of a series holds from its `sim_time` through the slice boundary. There are deliberately **no `valid_from` / `valid_to` columns**: a consumer asking what a value was at time T never needs to materialize an interval — see § Consumer derivations → *Point-in-time value reconstruction* (one record) and → *Bulk as-of join* (set-valued). `sim_time` is strictly increasing within a series, so the implicit interval is well-formed. Consecutive rows in a series always differ in `value`: the producer treats a value-unchanged write as a no-op, so rows are change events, never write echoes.

**End-of-instant collapse is lossy for series reads.** Rows record the *net* change per instant: a property that changes and returns to its prior value within one instant emits no row, and a value held for zero duration (entered and left at the same instant) never appears in the series at all. A `history` series can therefore go silent while activity continues — a contended unit-capacity row's `capacity__allocated` series may end hours before the record's last real transition, because each later release immediately re-granted the freed slot at the same instant. Point-in-time reads stay exact; reading a series as "one row per underlying transition" undercounts silently. For occupancy-over-time and event counting, membership tables are the faithful source — see § Consumer derivations → *Occupancy and event counting over time*.

**Creation-seed guarantee (unconditional).** Every type-2 (`history_tracked: true`) property of every record is seeded with a `history` row at the record's `created_sim_time` carrying its creation value — **including properties absent at creation, which seed with a NULL `value`**. Creation is the genesis change event (undefined → initial value), so the *one row per change event* model covers it with no exception.

The seed is unconditional: there is no carve-out. A type-2 property with **zero** `history` rows for a record that exists is a **contract violation** (flag-without-rows is forbidden), not a signal that the creation value was NULL. Consequently:

- A record's creation after-image (t0) is recoverable from `history` alone — no `records__<kind>` join and no zero-rows inference.
- "State at T" for any type-2 column is a single ordered lookup over `history` (§ Consumer derivations → Point-in-time value reconstruction), or an as-of join for the set-valued form.

NULL is a legal `history` value. A never-supplied tracked property reads NULL in its genesis row *and* in its `records__` cell, so the cross-table round-trip C6 compares NULL to NULL. A NULL row that is not the first of its series says that the property was emptied at that instant: it holds no value from then until the series' next row. Only a column with `may_be_emptied` has one (§ Emptied values); a `required` column, an engine-written column and a parent link never do. **A row with NULL is a fact, not a gap in the data**: § Consumer derivations → *Point-in-time value reconstruction* names three SQL forms that lose it.

Collection-struct (set-valued) properties are the one exception to the whole scheme: they emit no `history` rows at all — the `membership__<K>__<p>` table is their sole representation — so they stay outside the input sets of C6, C11, and C13.

**Row order.** Ordered by `sim_time` within each `(fork_path, kind, record_id, property)` series, bounded by `sim_time <= slice_at`. No producer-local sort.

---

## Records-category tables

For each kind *K* the emit carries (§ Required tables) — a type or an engine kind — one table named `records__K`. Columns, in order:

| Position | Column | Type | Meaning |
|---|---|---|---|
| 1 | `fork_path` | VARCHAR | branch this row is attributed to (canonical) |
| 2 | `record_id` | VARCHAR | id of the record (kind is in the table name); opaque |
| 2a *(optional)* | `presentation_id` | sidecar-declared scalar | presentation surrogate-identity column; present iff a non-`inherit` `presentation_id` strategy minted it. `history_tracked: false`. See § Column temporal semantics. |
| 3 | `created_sim_time` | BIGINT | `sim_time` at which the record was created. Non-NULL on every row; set once at creation and never changed by a later property write or deactivation |
| 4 | `active` | BOOLEAN | whether the record is active at the slice boundary |
| 5 | `deactivated_at` | BIGINT (nullable) | `sim_time` the record was deactivated; NULL iff `active` |
| 6 | `last_mutation_sim_time` | BIGINT | `sim_time` of the record's most recent content change — any property write or deactivation |
| 7 | `record_index` | BIGINT | never NULL; 0-based `(fork_path, kind)` creation-order index — see § Dense record index |
| 8 | `origin` | VARCHAR | never NULL; the origin id of the entry that made the row — see § The origin columns |
| 9 | `origin_number` | BIGINT (nullable) | the row's number within its cause — see § The origin columns |
| 10 .. | `prop__<name>`, each followed by its reference identity columns | per-property type (see below); `ref_kind__<name>` VARCHAR; `ref_index__<name>` BIGINT | current value of property `<name>` at the slice; NULL iff the property is absent on this record. A reference's identity columns are NULL together with it (§ References). |

"Never NULL" is a statement about the values: the DuckDB catalog declares no column `NOT NULL`, and the sidecar renders no nullability.

**Value columns.** One `prop__<name>` per *scalar* property of kind *K* the emit carries, in the kind's schema order — a property the author hid has no column, and a collection-struct property (one with an element schema) contributes no column; it is materialized as a membership table instead (§ Membership-category tables). A fixed reference's `prop__<name>` is followed by its `ref_index__<name>`; an any-kind reference's by `ref_kind__<name>` and then `ref_index__<name>`. Each property's identity columns immediately follow its own `prop__<name>`, so the families interleave; they are not separate blocks.

**Schema order.** A type's schema order is: for each lifecycle the type runs, in the order of the scenario's `lifecycles:` block, its `state__<L>`, `run__<L>`, `entered__<L>`; then the capacity block or the booking block when the type declares one; then its parent links, in origin-entry order, each link once; then the author's properties the emit carries, in declared order; then its engine-written collections, which have no column (`roles__bound`, `roles__output`, `capacity__holders`, `booking__free_list`, `booking__supply_modulations`, `presence__claims`). An engine kind's schema order is its own, and the sidecar's column list for its table gives it; a collection may sit among its scalars (`engine__waiter`) and has no column there.

**Optional `presentation_id` column.** When a non-`inherit` `presentation_id` strategy minted a surrogate for the kind, `presentation_id` occupies the slot immediately after `record_id`; the lifecycle columns (positions 3–6), `record_index`, `origin`, `origin_number` and the value columns then shift down by one position. It is the only structural column whose presence is optional and whose type is producer-determined: the sidecar is authoritative for its (scalar) type, and C2's sidecar↔catalog cross-check guarantees agreement, so the spec pins its name and position but not its type. It is permitted in this slot and **nowhere else** — a `presentation_id` at any other position fails C5 (it displaces a pinned lifecycle column, or lands in the `prop__` block as a non-`prop__` column), so widening this one slot does not weaken the positional check. An `inherit`-strategy kind mirrors `record_id` and adds no column.

**Per-property column type.** Determined by the property's declared Python type per the *Recommended type mapping* table below. Producers MAY use a different mapping if they adhere to the round-trip rules in *Conformance*; the sidecar always reflects the actual type written.

**Reference properties.** A reference renders `prop__<name>` as a single `VARCHAR` column carrying the id portion of the referenced record id (the id only, not the kind), never the text of a pair. For a fixed reference the kind is the same on every row and is exposed via the sidecar's `references` field on the column entry; for an any-kind reference it varies per row and rides the sibling `ref_kind__<name>` column. Producers MUST use this id-only form so downstream tools can equality-join against `records__<kind>.record_id` without parsing tuple reprs. Every reference additionally carries a `ref_index__<name>` `BIGINT` column resolving the same target through `record_index` rather than `record_id` — see § Dense record index and § References.

**`active` is record existence, never domain in-effect state.** `active` is the lifecycle tombstone: FALSE iff the producer deactivated the record before the slice boundary, with `deactivated_at` carrying the instant. It says nothing about whether the thing the record models is currently "on". Supply makes the difference sharp — a unit-capacity row closed by a windowed capacity cut still reads `active = TRUE` at every slice: the closure is a `capacity__units` → 0 span in its `history`, not a deactivation. "Was this record's thing on at T?" is a derivation over the record's own data, not a column read — see § Consumer derivations → *Supply drain and utilisation*.

**On drained supply, `deactivated_at` is the drain end, not the configured retirement instant.** A unit-capacity row retired while holders were in service drains passively: the retirement cuts `capacity__units` to zero, in-service holders keep their slots, and the tombstone lands when the last holder releases. `deactivated_at` therefore reads the drain *completion* — the configured decommission instant may precede it by the whole notice period. The configured instant is still in the emit: it is the `sim_time` of the retirement's `capacity__units` → 0 `history` row whenever the retirement moved the value. Rows of a type with no capacity end at their configured instant exactly; only drained supply carries this offset. See § Consumer derivations → *Supply drain and utilisation*.

**No holders or waiters interval outlives its holder or its run.** A `capacity__holders` or `engine__queue` `waiters` interval naming a record closes no later than that record's `deactivated_at`, and no later than the terminal entry of the lifecycle run whose seize took the hold or queued the wait: the engine releases and withdraws them at either end (C26).

**No wait outlives its state.** A `waiters` interval also closes no later than the first `history` row of its record, after it joined, that leaves the state whose seize queued it (`<L>:<S>` of its claim): a `state__<L>` row of another value, or a `run__<L>` row. A place in line ends when the record moves on, whatever moved it; a hold does not, and is kept across states until it is released. An `engine__waiter` row stops being `waiting` no later than its subject's `deactivated_at` and, when it names a `book_rule`, no later than its subject leaves that rule's state. A waiter a cut made names no `book_rule` and is held to its subject alone: the appointment it replaces may stand from an earlier stay. A state left and entered again in one instant leaves no `history` row, and no clause sees it (C26).

How a wait ended, read from the emit:

| Question | Booking line | Unit queue |
|---|---|---|
| Who left for another reason | the waiter's `status` `exited` | the waiters interval closes and no holders interval of the same record and claim opens; the record entered the state of the transition it took |
| What the reason was | the record's next state, from `history` | the same |

### Dense record index

`record_index` exists because `record_id` is opaque — creation order cannot be recovered by comparing or sorting id strings (the **Row order** paragraph below) — and a time-sliced emit would otherwise leave that order unrecoverable. `record_index` materializes creation order as a stable, dense integer that survives slicing, so a consumer gets direct positional access to creation order without re-deriving it.

`record_index`, `origin`, `origin_number`, `ref_kind__<name>` and `ref_index__<name>` are **identity columns**, like `record_id` and `fork_path`: they carry no `temporal_class` and no `history_tracked` attribute in the sidecar, have no `history` series, and are excluded from the value-column population the same way both those columns are. A `ref_kind__<name>` or `ref_index__<name>` changes only with its sibling `prop__<name>`. C13's structural clause checks that none of `origin`, `origin_number`, `ref_kind__<name>` and `ref_index__<name>` carries either attribute.

`record_index` is the 0-based ordinal of a record in creation order within its `(fork_path, kind)` — equivalently, the position of its `record_id` in the records table's guaranteed row order (the **Row order** paragraph below), so a consumer can verify it directly. A record keeps the same `record_index` in every emit of its branch: an emit sliced at an earlier `sim_time` drops a creation-order suffix, leaving the remaining indices a dense prefix of the same enumeration, and deactivation never renumbers. `record_index` numbers the records of one branch: the record at a given index can differ between branches, and one more record of the kind made on a branch moves the index of every later one there, so `record_index` and `ref_index__<name>` are not keys across branches (§ Branch enumeration and runtime anchor). `ref_index__<name>` renders the referenced record's `record_index` at the emitted slice.

**`record_index` is dense: no gaps.** For a given `(fork_path, kind)`, `record_index` values exactly cover `0 .. tables[].rows - 1` for that kind's `records__<kind>` table — every integer in range is assigned to exactly one row, none skipped, none repeated. A consumer MAY allocate an array of length `rows` and index it directly by `record_index`.

**`ref_index__<name>` carries no `references` annotation of its own** — the sibling `prop__<name>` column's sidecar entry is authoritative for the target kind (§ References). A consumer resolves the join as `ref_index__<name>` = `records__<kind>.record_index` on the same `fork_path`, where `<kind>` is the sibling's `references` or, for an any-kind reference, the row's `ref_kind__<name>` — exactly as `prop__<name>` itself joins against `records__<kind>.record_id`. C17 verifies both on every row: each non-NULL reference resolves to exactly one row of its target table on the same `fork_path`, whatever that row's `active`, and that row's `record_index` is the `ref_index__<name>` value.

**`created_sim_time` is the record's immutable creation time.** Position 3 carries the `sim_time` at which the record was created and is set exactly once. It is unaffected by every later content event — a property write and a deactivation both leave it unchanged — and is non-NULL on every row, including write-once fact records (`history_tracked: false`). Consumers MAY use it to bound a record's lifetime from below.

**`last_mutation_sim_time` bounds every content change to its record.** Position 6 advances on *every* content event for the record — creation, each property write, and deactivation. A deactivation flip is a content change, **not** exempt: a record whose only post-creation event is deactivation carries `last_mutation_sim_time == deactivated_at`. Producers MUST uphold this so consumers MAY treat the column as a high-water mark over the record's whole lifecycle, deactivation included. This is binding.

**Row order.** Creation order within kind, lexicographic on kind across kinds — the order in which the producer created each record, preserved by insertion-order iteration. Rows come in creation order, **not** in `record_id` order. Consumers MUST NOT rely on any sort derived from `record_id` — every id is an opaque digest, and lexicographic order over ids carries no semantic meaning.

### Engine-written columns

On a type, a property whose name contains `__` is engine-written, and so is every parent link; no author name contains `__` (an author name matches `[a-z][a-z0-9]*(_[a-z0-9]+)*`). An engine-written property renders by the one rule — `prop__` plus its name — and its sidecar column entry carries `engine_written`, so no consumer matches on a name. `engine_written` takes one of eight values: `lifecycle_state`, `lifecycle_run`, `lifecycle_entered`, `parent_link`, `capacity`, `booking_supply`, `roles`, `presence`. A column's value is one of the first six, and a reference's `ref_index__<name>` carries its sibling's; a membership table entry's is one of `capacity`, `booking_supply`, `roles`, `presence` (§ Membership-category tables). No column or table of an engine kind carries it, whatever its name.

| `engine_written` | Column | Type | On | Values and tracking |
|---|---|---|---|---|
| `lifecycle_state` | `prop__state__<L>` | VARCHAR | a type that runs lifecycle L | nullable; always tracked |
| `lifecycle_run` | `prop__run__<L>` | BIGINT | the same | never NULL; always tracked |
| `lifecycle_entered` | `prop__entered__<L>` | BIGINT | the same | nullable; untracked |
| `parent_link` | `prop__<link>` | VARCHAR | a type with a `made_by` or `rate_per` origin entry | never NULL when `required`, else nullable; immutable; untracked |
| `parent_link` | `ref_index__<link>` | BIGINT | the same | NULL together with its sibling |
| `capacity` | `prop__capacity__units` | BIGINT | a type that declares unit capacity | never NULL; always tracked |
| `capacity` | `prop__capacity__allocated` | BIGINT | the same | never NULL; tracked |
| `capacity` | `prop__capacity__retiring` | BOOLEAN | the same | never NULL; untracked |
| `capacity` | `prop__capacity__open` | BOOLEAN | a unit-capacity type that declares `open_when` | never NULL; tracked; `false` at creation |
| `capacity` | `prop__capacity__queue` | VARCHAR | a type that declares unit capacity | never NULL; a fixed reference to `engine__queue`; always tracked |
| `capacity` | `ref_index__capacity__queue` | BIGINT | the same | never NULL |
| `booking_supply` | `prop__booking__slot_interval` | BIGINT | a type that declares booking capacity | never NULL; untracked |
| `booking_supply` | `prop__booking__horizon` | BIGINT | the same | never NULL; untracked |
| `booking_supply` | `prop__booking__min_lead` | BIGINT | the same | nullable; untracked |
| `booking_supply` | `prop__booking__discipline` | VARCHAR | the same | never NULL; untracked |
| `booking_supply` | `prop__booking__window` | VARCHAR | the same | nullable; untracked |
| `booking_supply` | `prop__booking__next_opening` | BIGINT | the same | never NULL; tracked |
| `booking_supply` | `prop__booking__retiring` | BOOLEAN | the same | never NULL; untracked |

"Always tracked" columns are history-tracked in every emit; every other column's tracking above is the default, which a scenario may change. The sidecar's `history_tracked` and `temporal_class` are authoritative for the emit (§ Column temporal semantics). "Never NULL" and the sidecar's `required` are one: a `prop__` column above carries `required` exactly when its row marks it never NULL (C12). `capacity__queue` is written in the row's creation instant and the two `retiring` flags are filled at creation with an explicit `false`. Of the lifecycle three, only `run__<L>` is `required` and none is `immutable`. A parent link is `immutable`, class `constant`, and `required` exactly when every origin entry of its type declares it. In a forked run that covers the entries of every branch: a branch may add a stream of the type whose rows hold NULL there, and the link is then not `required`.

Engine-written collections render as membership tables whose sidecar entries carry `engine_written`: `roles` on `roles__bound` and `roles__output`, `capacity` on `capacity__holders`, `booking_supply` on `booking__free_list` and `booking__supply_modulations`, `presence` on `presence__claims`.

### The origin columns

Every row states, by its origin id, which origin entry made it.

| Origin form | `origin` value | `origin_number` |
|---|---|---|
| `listed` | `listed` | NULL |
| `generated` | `generated`, or `generated:<entry name>` for a named entry | the row's ordinal in its entry, from 0 |
| `arrives` | `arrives:<stream name>` | the arrival's number on its stream, from 0 |
| `made_by` | `made_by:<lifecycle>.<state>.<step>`, the entry's `step` | the creating record's visit number at the step's creation site for that parent, from 0 |
| `rate_per` | `rate_per:<stream name>` | the row's number among its parent's arrivals on the stream, from 0 (the parent's visit number at the stream's creation site) |
| a row of an engine kind | `engine` | the number in the record's cause when another record created it; NULL when the engine declared the record by name |

- A consumer never parses an `origin` value: on a type's table it is a key of the sidecar's `types[<type>].origins`, unique in the type. It is built from the names the scenario gave when the run was made.
- `(fork_path, origin, origin_number)`, with the link value added for a `made_by` or `rate_per` entry, is a key over the rows of one type's table whose `origin_number` is not NULL. C19 checks it, together with: `origin` is a key of the type's `origins`; each link column is non-NULL exactly on the rows of the entry that declares it; `origin_number` is NULL exactly on a listed row. On an engine kind's table C19 checks only that `origin` is `engine`; `origin_number` there is informative.
- `origin_number` is part of the record's cause. It is not dense: a number whose row was not made (a failed pick, or a condition that was false) is skipped.

### Lifecycle columns

One block of three columns per lifecycle L the type runs (§ Engine-written columns). The columns at the slice, and the `history` rows of the two tracked ones:

| Condition | `prop__state__<L>` | `prop__run__<L>` | `prop__entered__<L>` | `history` (state and run) |
|---|---|---|---|---|
| L has never started for this row | NULL | 0 | NULL | the creation rows: NULL for the state, 0 for the run. A row started at its creation instant carries the net values at the end of that instant instead (its first state and 1, unless it moved on within the instant). |
| L starts | its first state | previous + 1 | the instant | one row for the state, one for the run |
| A transition enters a different state | that state | the same | the instant | one row for the state |
| A transition re-enters the state it left | the same | the same | the instant | none |
| L reaches a terminal state | that state, kept | the same | the instant | one row for the state |
| A finished L starts again | its first state | previous + 1 | the instant | one row each, where the value differs from the row before |
| L finishes and starts again at one instant | its first state | previous + 1 | the instant | the state series shows the net value at that instant; the run series shows the increment |
| The row ends while L is mid-run | the last state entered, kept | the same | the same | none |

- A state value is the state's name. State names are data: renaming a state changes the values.
- The `run` value on an `engine__decision` row and the `elem__run` value of a role binding equal the `run__<L>` value the record held when the decision or binding was made. Where `history` has a row with that run value, the decision or binding joins to it; it has none for a run that began and ended inside one instant before L started again, because `history` keeps one net value per instant (§ `history`).
- C18 checks the block against its lifecycle (§ Conformance procedure).

### References

| Reference | Columns | Sidecar attributes on `prop__<name>` |
|---|---|---|
| Declared by an author, or a parent link | `prop__<name>` (id), `ref_index__<name>` | `references: <type>` |
| Fixed, to an engine kind | `prop__<name>` (id), `ref_index__<name>` | `references: engine__<name>` |
| Any-kind | `prop__<name>` (id), `ref_kind__<name>` (VARCHAR), `ref_index__<name>` | `references_kind_column: "ref_kind__<name>"` and `references_kinds: [<kind>, ...]` |

- `references`, each `references_kinds` entry, each `ref_kind__` value, `history.kind` and a table's `record_kind` are kind names: a type's name or an engine kind's name.
- `references` always equals the `record_kind` of exactly one records table. The join is `prop__<name> = records__<references>.record_id` and `ref_index__<name> = records__<references>.record_index` on the same `fork_path`. A table of a type never has a `ref_kind__` column: an author's references are fixed.
- For an any-kind reference the join target is the records table whose `record_kind` equals the row's `ref_kind__<name>` value. The three columns are NULL together.
- `references_kinds` lists every kind the column's values can name, sorted, and each has a records table in the emit. It is empty when no rule can make such a row or fill the column (a pairing's `requester` in a world with no matching), on a required column too. A reader builds its graph of references from `references` and `references_kinds` alone, never from the data.
- A membership reference field states its target kind per row, in `member__<f>__kind`; that column's sidecar entry carries `references_kinds` in the same form (§ Membership-category tables).
- A reference resolves whatever the target row's `active` value (C17).
- In `history.value` a tracked fixed reference is the id text. A tracked any-kind reference is `<kind>:<id>`, split at the first colon: a kind never contains one and an id is hexadecimal. So for it alone `history.value` is not byte-equal to `prop__<name>`: the type mapping's byte symmetry and the cross-table round-trip hold with `ref_kind__<name>`, `:` and `prop__<name>` in its place (C6). No property renders as the text of a pair.
- The history-tracked any-kind references are `engine__occurrence.covered_by` and an `engine__queue.shared__<p>` property (column `prop__shared__<p>`) whose source property is a tracked reference. `engine__booking.rebooked_to` is untracked and written after creation only by a rebooking, so its class is `slice_only` in a run that can rebook and `constant` otherwise. Every other any-kind reference is set at creation and never written again, so its class is `constant`.

### Engine tables

An engine kind's records table has the structural columns above, then its value columns in its own schema order. Its sidecar entry has `engine_owned: true`, and its rows' `origin` is `engine`. The engine kinds an emit can carry are `engine__booking`, `engine__waiter`, `engine__queue`, `engine__pairing`, `engine__decision`, `engine__timetable_version`, `engine__service`, `engine__occurrence`, `engine__enrollment` and `engine__commitment`; the sidecar's `engine_kinds` block lists those this emit has, and its table entries list each one's columns.

A column or element field that holds a rule id — `attend_rule`, `book_rule`, `on_renege`, `wake_rule`, `advance_rule`; a holder's `elem__claim` and a queue waiter's `elem__on_acquired_rule` (the seize's `on_acquired` transition id); either's `elem__on_preempted_rule`; a presence claim's `elem__claim` (`<lifecycle>:<state>:occupy`) — holds it in composed form: a transition is `<lifecycle>:<state>:<transition>`.

---

## Membership-category tables

A **collection-struct property** is a history-tracked `tuple` property whose value is a tuple of fixed-shape referencing structs — a queue, a holder set, or any time-varying collection of structured memberships. It is declared by an **element schema** on the property (a fixed-shape struct definition for its members). Such a property is **not** rendered as a `prop__<name>` column or `history` rows; it is materialized as one membership table.

For each collection-struct property *p* on each kind *K* the emit carries (§ Required tables), one table named `membership__<K>__<p>`, present in every emit even when it has no rows. A row is one **membership interval** — a contiguous span during which one struct element was present in the collection. Columns, in order:

| Position | Column | Type | Meaning |
|---|---|---|---|
| 1 | `fork_path` | VARCHAR | branch this row is attributed to (canonical) |
| 2 | `record_id` | VARCHAR | id of the owning record; the kind is the table entry's `record_kind` |
| 3 | `joined_sim_time` | BIGINT | `sim_time` the element joined the collection |
| 4 | `left_sim_time` | BIGINT (nullable) | `sim_time` the element left; NULL = still present at the slice boundary |
| 5 | `join_index` | BIGINT | never NULL; the row's position in join order within its `(fork_path, record_id)` group — see **Join order** below |
| 6 .. | element-field columns | per field | one or two columns per element-schema field, below |

Element-field columns follow the fixed prefix in element-schema declaration order:

- A **non-reference** field *f* → one column `elem__<f>`, typed by the *Recommended type mapping* for the field's Python type (the scalar rows of that table, including `bytes` → `BLOB`). A nullable field maps `None` → SQL `NULL`.
- A **reference** field *f* → two columns `member__<f>__kind` (VARCHAR) and `member__<f>__id` (VARCHAR) — the split of the member's record id (kind and id). The pair names a row of the records table whose `record_kind` is the `member__<f>__kind` value: it is equality-joinable against that table's `record_id` on the same `fork_path`. The `member__<f>__kind` column's sidecar entry carries `references_kinds`, every kind its values can name (§ References).
- A non-reference field that holds record ids as text carries `ids_of_kind_in` in its sidecar entry: `elem__eligible` on `membership__engine__queue__waiters` holds the comma-separated ids of the capacity rows a queued request may be promoted onto, or NULL for any row the queue serves, and its entry carries `ids_of_kind_in: "prop__serves"` and `references_kinds`. Each id is a `record_id` of the records table whose `record_kind` is the owning queue row's `prop__serves` value.

Element fields have no `enum_domains` entries: that registry is keyed by kind and property only.

The owning kind and property are not columns: the sidecar entry carries `record_kind` and `property` explicitly — mirroring how `records__K` omits a `kind` column — and a consumer reads them there, never from the table name (§ Required tables).

**Which collections.** A type's engine-written collections (§ Records-category tables → Schema order) render as `membership__<type>__roles__bound` and `membership__<type>__roles__output` on every type a lifecycle runs on, `…__capacity__holders` on a unit-capacity type, `…__booking__free_list` and `…__booking__supply_modulations` on a booking-capacity type, and `…__presence__claims` on a type with an occupying state. The engine kinds' collections are `membership__engine__queue__waiters`, `membership__engine__decision__bindings` (one `elem__<field>` per field of the scenario's `context_schema`, in name order, after the fixed fields) and `membership__engine__waiter__priority_map`. The sidecar lists each table's element columns, with a description where one was declared.

**Join order.** `join_index` numbers the rows of one owning record's collection from 0, densely, in join order: by `joined_sim_time`, then by position in the collection the engine left at that instant. A collection's order is the engine's own: a queue's waiters and a capacity row's holders are kept in the order they were added. An element changed in place is a leave and a join at its position, so it can come ahead of a member appended earlier in that instant. Among identical elements, those that continue from the instant before are matched to the earliest positions of that value; the rest are the joiners, in position order. When one of several identical elements leaves, the open row with the lowest `join_index` closes. A member that joins and leaves within one instant has no row; `join_index` numbers the rows that exist. A row keeps its `join_index` at every slice. C20 checks that the numbers run from 0 with no gap or repeat and that `joined_sim_time` does not decrease as they rise.

**Row key.** `(fork_path, record_id, join_index)` identifies one row of a membership table. Like `record_index`, `join_index` is not a key across branches.

**Row order.** Rows are grouped by the producer's deterministic `(branch, owning record)` traversal order — the same traversal that orders `records__K`. Within one `(branch, record)` group, rows are in `join_index` order.

**NULL semantics.** `left_sim_time` is NULL exactly when the element is still present at the slice boundary. An `elem__<f>` column is NULL exactly when that struct slot's value was `None`. A reference field's `(member__<f>__kind, member__<f>__id)` pair is all-NULL-together or all-non-NULL-together — a reference is never half-present (C7).

**Member kind is per-row, not fixed.** Because `member__<f>__kind` is a column, one membership table may reference records of more than one kind; the format neither assumes nor requires a single member kind per collection. `<K>` in the table name is the kind that *owns* the property, not the member kind.

---

## Structural column descriptions

The structural columns of the fixed and category tables mean the same thing in every emit, so their documentation lives here — in the contract, once — never in the sidecar. A sidecar's `columns[].description` / `unit` attributes carry only per-run documentation (author-declared and producer-supplied property docs, element-field docs); the sidecar entries for the columns below deliberately carry neither attribute. A consumer generating a data dictionary or any other documentation artifact MAY embed the strings below verbatim.

The block is keyed by table family (`history`; `records` = every `records__<kind>` table; `membership` = every `membership__<K>__<p>` table), then by column. `<name>` and `<kind>` stand for the sibling property and kind the column instance is minted for. Every simulation-time value is in nanoseconds (`unit: "ns"`).

```json
{
  "history": {
    "fork_path": {"description": "Branch this row is attributed to (canonical @-joined branch path)."},
    "kind": {"description": "Kind of the record whose property changed."},
    "record_id": {"description": "Id of the record whose property changed. Opaque; equality-join against records__<kind>.record_id."},
    "property": {"description": "Name of the property that changed."},
    "sim_time": {"description": "Simulation time the change took effect; the value holds until the series' next row.", "unit": "ns"},
    "value": {"description": "Value in effect from sim_time onward, text-encoded. NULL from an instant at which the property holds no value: in a creation-seed row when it had none at creation, in a later row when it was emptied."}
  },
  "records": {
    "fork_path": {"description": "Branch this row is attributed to (canonical @-joined branch path)."},
    "record_id": {"description": "Opaque identifier of the record within its branch and kind. Not ordered by creation; use record_index for creation order."},
    "presentation_id": {"description": "Presentation surrogate identity minted for this kind; present only when the sidecar declares it."},
    "created_sim_time": {"description": "Simulation time the record was created. Set once; never changed by later writes or deactivation.", "unit": "ns"},
    "active": {"description": "Record-existence flag: FALSE iff the record was deactivated before the slice boundary. Lifecycle only — not the domain's on/off state."},
    "deactivated_at": {"description": "Simulation time the record was deactivated; NULL while active.", "unit": "ns"},
    "last_mutation_sim_time": {"description": "Simulation time of the record's most recent content change: creation, any property write, or deactivation.", "unit": "ns"},
    "record_index": {"description": "Dense 0-based creation-order ordinal of the record within its (fork_path, kind). Stable across emits of the same branch; direct positional key for creation order."},
    "origin": {"description": "Id of the origin entry that made the row: a key of types[<kind>].origins, or engine on an engine kind's row. Opaque; constant for the row."},
    "origin_number": {"description": "The row's number within its cause, from 0, not dense; NULL for a listed row or a record the engine declared by name. Constant for the row."},
    "ref_kind__<name>": {"description": "Kind of the record referenced by the sibling prop__<name> column, one of its references_kinds; NULL together with it."},
    "ref_index__<name>": {"description": "Creation-order index of the record referenced by the sibling prop__<name> column, resolved at the emitted slice; NULL together with it."}
  },
  "membership": {
    "fork_path": {"description": "Branch this row is attributed to (canonical @-joined branch path)."},
    "record_id": {"description": "Id of the record that owns the collection; its kind is the table entry's record_kind."},
    "joined_sim_time": {"description": "Simulation time the element entered the collection.", "unit": "ns"},
    "left_sim_time": {"description": "Simulation time the element left the collection; NULL while still present at the slice boundary.", "unit": "ns"},
    "join_index": {"description": "Dense 0-based position of this row among the rows of its owning record's collection on this branch, in join order: by join instant, then by position in the collection the engine left at that instant. The same at every slice of the branch."}
  }
}
```

`prop__<name>`, `elem__<f>`, and `member__<f>__kind` / `member__<f>__id` columns are not in this block: their meaning is per-scenario and travels in the sidecar (`columns[].description` / `unit`).

---

## Consumer derivations (non-binding)

Recipes that consumers frequently derive from membership tables. These are derivable by ordinary SQL; the base format stores facts, not computed analytics.

### Point-in-time membership lookup

To find the OWNER record that held a given MEMBER at simulation time T:

```sql
-- Who held member <member_id> at time T?
SELECT h."record_id"   -- the owner's record_id
FROM "membership__<K>__<p>" h
WHERE h."member__<f>__id" = '<member_id>'
  AND h."member__<f>__kind" = '<member_kind>'
  AND h."joined_sim_time" <= <T>
  AND <T> < COALESCE(h."left_sim_time", 9223372036854775807)
ORDER BY h."joined_sim_time" DESC, h."record_id" ASC
LIMIT 1
```

**Containment predicate:** `joined_sim_time <= T < COALESCE(left_sim_time, +∞)`. The open-interval sentinel `9223372036854775807` (INT64 max) substitutes for `NULL` `left_sim_time`, meaning the element is still present at the slice boundary.

**Determinism:** When a member can logically hold at most one slot at any instant, the `LIMIT 1` with `ORDER BY joined_sim_time DESC, record_id ASC` produces a deterministic result. If the domain permits true concurrent holds, the result is an arbitrary-but-deterministic pick; consumers that need all concurrent holders omit `LIMIT 1`.

**Result NULL:** If no row satisfies the containment predicate, no owner held the member at time T — the result is `NULL`. This is correct; do not substitute a default.

### Point-in-time value reconstruction

To recover a column's value as of simulation time T, **dispatch on the column's `temporal_class`** (§ Column temporal semantics). Reading the class first is what makes the answer trustworthy — the three classes have three different correct answers, and one of them is "refuse".

| `temporal_class` | How to answer "value at T" |
|---|---|
| `constant` | Read `records__<kind>.prop__<name>` directly. The current value is valid at every T ≥ `created_sim_time`. No history query. |
| `tracked` | Ordered lookup over `history` (below), or an as-of join in bulk. Exact for any T. |
| `slice_only` | **Refuse.** The value at T is unknowable; only the value as of this emit's `slice_at` is known. Do not substitute the slice value for an as-of-T value. |

For a `tracked` column — the last recorded value at or before T:

```sql
-- Value of <kind>.<property> for <record_id> at time T, on one branch
SELECT h."value"
FROM "history" h
WHERE h."fork_path" = '<fork_path>'
  AND h."kind"      = '<kind>'
  AND h."record_id" = '<record_id>'
  AND h."property"  = '<property>'
  AND h."sim_time" <= <T>
ORDER BY h."sim_time" DESC
LIMIT 1
```

**No `records__` join, no zero-rows special case.** The unconditional creation seed (§ `history`) guarantees a genesis row at `created_sim_time`, so for any T ≥ `created_sim_time` this query always returns a row. A NULL `value` in the result means the property was genuinely NULL at T — not "no data".

**Three SQL forms skip an emptied value.** A NULL row after a series' first (§ `history`; only in a column with `may_be_emptied`) is the property's value from its instant on. These forms lose it without a word:

| Written | Gives | Write instead |
|---|---|---|
| `arg_max("value", "sim_time")`, `max_by`, `last_value(… IGNORE NULLS)` | the value **before** it was emptied | `arg_max_null`, or `ORDER BY "sim_time" DESC LIMIT 1` (above) |
| `ASOF [LEFT] JOIN` carrying `"value"` itself, on DuckDB 1.3 with fewer than 64 probe rows | the value before it was emptied (1.4 and later are right) | the value carried in a list (§ Bulk as-of join) |
| `WHERE "value" IS NOT NULL` before a window function | the previous value, running on | filter after the window |

**Result empty** iff T < `created_sim_time` — the record did not exist yet. That is a correct answer; do not substitute a default.

`history.value` is VARCHAR; cast on read per § Recommended type mapping.

**The `kind` predicate is load-bearing, not decorative.** A record's identity is the pair `(kind, record_id)`: the format guarantees `record_id` unique only within a kind. Dropping `kind` from this query, or from any join against `history`, relies on a uniqueness across kinds the format does not promise.

### Bulk as-of join

The recipe above answers *one record at one T*. The common question is set-valued — the value of a property for **every** probe row, each at its **own** T (e.g. the status of each patient at the instant each of its decisions fired). The same `temporal_class` dispatch governs: a `constant` column is an ordinary equi-join to `records__<kind>`, a `slice_only` column is refused, and a `tracked` column uses an as-of join:

```sql
-- Value of <kind>.<property> for every probe row, as of that row's own T
SELECT e."record_id", h."held"[1] AS "value"
FROM <probe_table> e
ASOF LEFT JOIN (
  SELECT "record_id", "sim_time", ["value"] AS "held" FROM "history"
  WHERE "fork_path" = '<fork_path>'
    AND "kind"      = '<kind>'
    AND "property"  = '<property>'
) h
  ON h."record_id" = e."<ref_column>"
 AND e."<T_column>" >= h."sim_time"
```

`ASOF` resolves each probe row against the last `history` row at or before that row's own T. It is the set-valued form of the `ORDER BY sim_time DESC LIMIT 1` above. The value rides in a one-element list, `held`: DuckDB 1.3 answers an `ASOF` join of fewer than 64 probe rows with the last non-NULL value, which after an emptying is the value before it, while a list holding NULL is not itself NULL; `held[1]` reads the NULL back.

**Inner vs `LEFT`.** `ASOF LEFT JOIN` keeps probe rows that have no `history` row at or before T (T < `created_sim_time`; `value` is NULL). A plain `ASOF JOIN` drops them. The two differ exactly on the *record did not exist yet* case — choose deliberately, and do not substitute a default for either.

**Do not materialize intervals to do this.** Deriving explicit `[valid_from, valid_to)` intervals with a window function and range-joining them yields the same answer at strictly higher cost, and the resulting range join is a planner hazard: on older DuckDB versions it can degrade catastrophically (observed: an unbounded stall on DuckDB 1.1.3 over a join the as-of form completes in under 0.1s). The as-of join needs no interval columns — which is why the format stores none (§ `history`).

### Decision-time recovery for write-once records

For record kinds whose rows are written exactly once (e.g. `engine__decision`), `last_mutation_sim_time` equals the instant the decision was made. Use it as the T argument in the point-in-time lookup above. This recovers the owner that was holding the member at the exact moment the decision fired — for example, the consultant a patient was assigned to when a clinical decision event occurred.

### Occupancy and event counting over time

`history` is exact for point-in-time reads but is **not** a faithful source for series questions, because of the end-of-instant collapse (§ `history`). Two consumer questions hit this:

**Occupancy / utilisation over time.** A scalar occupancy counter (a unit-capacity row's `capacity__allocated`, say) emits no row when a release and a grant land at the same instant — the value nets to unchanged — so its `history` series can end long before occupancy last changed hands. Derive occupancy from the membership table instead: intervals are reconstructed from the collection's element *set*, so a same-instant swap that leaves the count unchanged still produces its two interval rows. Occupancy at any T is the containment count, and the full series steps only at interval edges:

```sql
-- Occupancy of one owner over time: value changes only at interval edges
WITH edges AS (
  SELECT "joined_sim_time" AS t FROM "membership__<K>__<p>"
  WHERE "fork_path" = '<fork_path>' AND "record_id" = '<record_id>'
  UNION
  SELECT "left_sim_time" FROM "membership__<K>__<p>"
  WHERE "fork_path" = '<fork_path>' AND "record_id" = '<record_id>'
    AND "left_sim_time" IS NOT NULL
)
SELECT e.t AS sim_time,
       (SELECT count(*) FROM "membership__<K>__<p>" m
        WHERE m."fork_path" = '<fork_path>' AND m."record_id" = '<record_id>'
          AND m."joined_sim_time" <= e.t
          AND e.t < COALESCE(m."left_sim_time", 9223372036854775807)) AS occupancy
FROM edges e
ORDER BY e.t
```

**Event counting.** Count membership intervals — one row per interval — never `history` rows. Counting `history` rows undercounts twice over: a change that reverts within one instant emits no row, and a state entered and left at the same instant leaves no scalar-series row at all (a row whose lifecycle starts in a queueing state at its creation instant and is promoted at that same instant shows the *next* state as its genesis `state__<L>` value). Where a membership table models the phenomenon (holders for service events, waiters for queueing), `count(*)` over its rows counts events exactly, and probing for a member answers "did this record ever X":

```sql
-- Did member <member_id> ever wait? Probe the membership table, not history.
SELECT EXISTS (
  SELECT 1 FROM "membership__<K>__<p>"
  WHERE "fork_path" = '<fork_path>'
    AND "member__<f>__kind" = '<member_kind>'
    AND "member__<f>__id"   = '<member_id>'
)
```

### Supply drain and utilisation

**Over-allocation is legal.** On a unit-capacity row, `capacity__units` and `capacity__allocated` are independent properties, and no capacity movement preempts in-service holders. A capacity cut below current allocation — including a retirement's cut to zero — leaves holders draining passively, so `capacity__allocated > capacity__units`, and `capacity__units = 0` with `capacity__allocated > 0`, are intended states, not integrity violations. Consequently:

- **Guard the utilisation divide.** `capacity__allocated / capacity__units` divides by zero during a drain or a windowed zero-capacity cut, and legitimately exceeds 1.0 while over-allocated. Compute `prop__capacity__allocated / NULLIF(prop__capacity__units, 0)` and read NULL as "closed to new work", not as missing data.
- **The drain interval is derivable.** Drain start = the `sim_time` of the retirement's `capacity__units` → 0 `history` row whenever the retirement moved the value; drain end = the record's `deactivated_at` (§ Records-category tables — on drained supply it is the drain end, not the configured instant). A `capacity__units` → 0 row *without* a later deactivation is a temporary closure (a windowed capacity cut), not a retirement.
- **The retiring flags are untracked.** `capacity__retiring` (unit capacity) and `booking__retiring` (booking capacity) are class `slice_only` wherever a retirement can write the flag and `constant` otherwise, and answer "was this record draining at this emit's `slice_at`", never "was it draining at T" — per the temporal-class dispatch above, refuse the as-of read and use the drain interval instead. Each is an explicit `false` from creation on every row of its block, never NULL, so `= false` is a safe live-supply predicate at the emit's `slice_at`.

---

## The sidecar: `base.json`

Authoritative description of what the producer wrote. Consumers MUST read the sidecar to discover table list and column shape; consumers MUST NOT hard-code column lists from this spec because the spec is the *minimum*: a table's value columns follow the scenario, and a records table may carry presentation columns beside them.

### Schema

The sidecar's JSON Schema is `base-format.schema.json`, beside this doc. Conformance (C1): `base.json` MUST validate against the schema for the corresponding `base_format_version`.

**The registries and table entries are closed; the top level and the column object are open.** Each registry object — a `types` entry, an origin entry, a `capacity` object and its `queue`, a `lifecycles` entry, a state, an `engine_kinds` entry — and each `tables[]` entry admit no member the schema does not list (`additionalProperties: false`), so a member added to one is a new format version. The names of `lifecycles` match the author name pattern, because they form column names (`prop__state__<L>`). `engine_owned` is required on every records and membership table entry and forbidden on `history`; it is `true` exactly when `record_kind` is an `engine__` name. The top level and the column object permit unknown members (`additionalProperties: true`); a reader encountering one MAY warn but MUST NOT fail. The schema refuses a sidecar carrying `projection` or `rule_docs`, a `firings` table entry, a column entry carrying `hidden`, more than one branch, or a `surface` other than `"published"`.

### Shape

```json
{
  "base_format_version": 20,
  "branches": [
    {"fork_path": "trunk", "parent": null, "forked_at": null, "replication": "", "slice_at": 1728000000000000}
  ],
  "engine_kinds": {
    "engine__booking": {"collections": [], "description": "...", "machinery": false, "role": "fact"},
    "engine__queue": {"collections": ["waiters"], "description": "...", "machinery": false, "role": "dimension"}
  },
  "enum_domains": {
    "support_case": {
      "state__case_handling": [
        {"description": "Logged, not yet picked up.", "value": "case_opened"},
        {"value": "resolving"},
        {"value": "closed"}
      ]
    }
  },
  "lifecycles": {
    "case_handling": {
      "description": "How a case is worked from opening to closure.",
      "initial_state": "case_opened",
      "roles": {
        "faulty_unit": {"collection": "roles__bound", "kind": "equipment_unit"}
      },
      "states": [
        {"description": "Logged, not yet picked up.", "name": "case_opened", "occupies": false, "terminal": false},
        {"name": "resolving", "occupies": false, "terminal": false},
        {"deactivates_record": true, "name": "closed", "occupies": false, "terminal": true}
      ],
      "subject": "support_case"
    }
  },
  "row_census": {
    "trunk": {
      "history_series": {"support_case": {"state__case_handling": {"records": 21, "rows": 63}}},
      "table_rows": {"history": 2839, "membership__support_case__roles__bound": 57, "records__support_case": 21, ...}
    }
  },
  "runtime": {
    "start_datetime": "2024-01-01T00:00:00+00:00",
    "timezone": "Europe/London"
  },
  "scenario_description": "Retail order fulfillment with inventory-driven backorders.",
  "scenario_name": "Retail Fulfillment",
  "surface": "published",
  "tables": [
    {
      "category": "fixed",
      "columns": [...],
      "name": "history",
      "rows": 2839
    },
    {
      "category": "records",
      "columns": [
        ...,
        {"name": "origin", "type": "VARCHAR"},
        {"name": "origin_number", "type": "BIGINT"},
        {"engine_written": "lifecycle_state", "history_tracked": true, "name": "prop__state__case_handling",
         "temporal_class": "tracked", "type": "VARCHAR"},
        ...,
        {"engine_written": "parent_link", "history_tracked": false, "immutable": true,
         "name": "prop__about_order", "references": "order", "temporal_class": "constant", "type": "VARCHAR"},
        {"engine_written": "parent_link", "name": "ref_index__about_order", "type": "BIGINT"},
        ...
      ],
      "description": "A customer-service case about an order or a unit.",
      "engine_owned": false,
      "name": "records__support_case",
      "record_kind": "support_case",
      "rows": 21
    },
    {
      "category": "membership",
      "columns": [...],
      "description": "...",
      "engine_owned": false,
      "engine_written": "roles",
      "name": "membership__support_case__roles__bound",
      "property": "roles__bound",
      "record_kind": "support_case",
      "rows": 57
    },
    ...
  ],
  "types": {
    "equipment_unit": {...},
    "order": {...},
    "support_case": {
      "capacity": null,
      "collections": ["roles__bound", "roles__output"],
      "description": "A customer-service case about an order or a unit.",
      "lifecycles": ["case_handling"],
      "origins": {
        "made_by:unit_life.fault_reported.open_case": {
          "copies": {"account": "parent.owned_by", "priority": "parent.condition"},
          "form": "made_by", "link": "about_unit", "parent": "equipment_unit", "position": 1,
          "step": "unit_life.fault_reported.open_case"
        },
        "made_by:order_fulfilment.delivery_failed.open_case": {
          "copies": {"account": "parent.account"},
          "form": "made_by", "link": "about_order", "parent": "order", "position": 0,
          "step": "order_fulfilment.delivery_failed.open_case"
        }
      },
      "role": "fact"
    }
  }
}
```

Every object's keys are written in sorted order, at every level; arrays keep their order. The field shapes are pinned in [`base-format.schema.json`](base-format.schema.json).

### Field semantics

| Field | Type | Required | Meaning |
|---|---|---|---|
| `base_format_version` | integer | yes | Format version. Current value: `20`. |
| `surface` | string | yes | Positive discriminator naming what this emit is. Always `"published"` in an emit conformant with this document. See § The `surface` field. |
| `scenario_description` | string | optional | The scenario's declared narrative, forwarded verbatim from the source emit. Present only when the source scenario declared one; omitted entirely otherwise. See § Scenario narrative. |
| `scenario_name` | string | optional | The scenario's declared display label, forwarded verbatim from the source emit. Present only when the source scenario declared one; omitted entirely otherwise. See § Scenario narrative. |
| `branches` | array | yes | Exactly one entry — an emit covers a single branch. See § Branch enumeration and runtime anchor. |
| `branches[].fork_path` | string | yes | Canonical `@`-joined fork path of the single branch. |
| `branches[].parent` | string \| null | yes | Parent fork path (the `@`-joined prefix), or `null` for a root branch; the named parent need not be present in the emit. |
| `branches[].forked_at` | integer \| null | yes | The `sim_time` this branch forked from its parent at, the instant it starts at; `null` exactly for a root branch. Never later than `slice_at`. See § Branch enumeration and runtime anchor. |
| `branches[].slice_at` | integer | yes | The `sim_time` this branch was sliced at in this emit. |
| `branches[].replication` | string | yes | The branch's effective replication label: its own, or its nearest labelled ancestor's. `""` for the empty label, which the trunk always has. Matches `^[A-Za-z0-9_-]*$`. See § Branch enumeration and runtime anchor. |
| `branches[].origins` | object | optional | This branch's own `while` and `scale_by` of each `rate_per` origin entry whose values on this branch differ from the scenario's: `{<type>: {<origin id>: {"while", "scale_by"}}}`. Never present in a published emit: the values are written into the origin entry under `types[T].origins`, which then holds the values this branch ran with. |
| `runtime` | object | optional | Run-level wallclock anchor. Present only when the scenario declared a `runtime:` calendar block; omitted entirely otherwise. |
| `runtime.timezone` | string | yes (within `runtime`) | IANA timezone string. |
| `runtime.start_datetime` | string | yes (within `runtime`) | Tz-aware ISO-8601 datetime for `sim_time = 0`. |
| `pinned_ids` | object | optional | Listed-row identity surface, nested `{<type>: {<label>: <id-string>}}`: every listed row of the run, by its type and label, rows with a dated launch included. Present only when the run has a listed row; omitted entirely otherwise. Each `<id-string>` is the id portion of the row's record id (an opaque digest fixed at run initialization, not an ordinal), equality-joinable against `records__<type>.record_id`. See § Pin identity surface. |
| `enum_domains` | object | optional | Closed-domain registry, nested `{<kind>: {<property>: [{"value": <option>, "description"?: <text>}, ...]}}`, keyed by type or engine kind name, for the kinds with a records table in the emit. Present only when one of them has a closed domain; omitted entirely otherwise. A lifecycle's state column has an entry (`state__<L>` under its subject type). Keys at both nesting levels are sorted lexicographically; value objects keep their declared order. The authoritative list of allowed values for each closed-domain string property, with an optional gloss per value. See § Closed-domain registry. |
| `types` | object | yes | Every declared type, by name: its warehouse `role`, `lifecycles`, `collections`, `origins` and `capacity`, and its `description` when the author gave one. See § Type and lifecycle registries. |
| `lifecycles` | object | yes | Every declared lifecycle, by name: its `subject` type, `initial_state`, `states` and `roles`, and its `description` when the author gave one. `{}` when the scenario declares none. See § Type and lifecycle registries. |
| `engine_kinds` | object | yes | Every engine kind with a `records__<kind>` table in this emit, keyed by kind name: `{<kind>: {"role", "machinery", "collections", "description"}}` — the kind's warehouse role (`"dimension"` or `"fact"`), `machinery` (always `false`), its collection properties, and its table description (the same text as its records table's). Always present; `{}` when the emit carries no such table. See § Type and lifecycle registries. |
| `presentation_keys` | object | optional | Per-kind `presentation_id` key declarations, nested `{<kind>: {"key": <claims>}}` — one entry per kind whose `records__<kind>` table carries a `presentation_id` column, carrying its minting declaration's key claims and key-space identity. Present only when ≥ 1 `presentation_id` column is minted; omitted entirely otherwise. Kind keys sorted lexicographically. See § The `presentation_keys` block. |
| `tables` | array | yes | Tables present in `run.duckdb`, in the same order as DuckDB's catalog. |
| `tables[].name` | string | yes | DuckDB table name. |
| `tables[].category` | enum | yes | `"fixed"`, `"records"`, or `"membership"`. |
| `tables[].record_kind` | string | only when `category` in `{"records", "membership"}` | Kind name, a type's or an engine kind's. For a `membership` table, the kind that *owns* the collection-struct property, not the member kind (the member kind is the per-row `member__<f>__kind` column). The table's name is composed from it (`records__` + `record_kind`), never parsed for it. |
| `tables[].property` | string | only when `category=="membership"` | The collection-struct property name (`roles__bound`, `capacity__holders`). A property name may itself contain `__`, so it is read from here, never from the table name. |
| `tables[].engine_owned` | boolean | on records and membership entries; absent on `history` | `true` exactly when `record_kind` is an engine kind. |
| `tables[].engine_written` | enum | on the membership entry of every collection of a type (the engine writes them all); absent elsewhere | `"roles"`, `"capacity"`, `"booking_supply"` or `"presence"`: the engine block that writes the collection. See § Engine-written columns. |
| `tables[].description` | string | optional | Table prose: an engine kind's `engine_kinds` entry `description`, or a type's `types` entry `description` (the author's description of the type) for its `records` table, or the collection-struct property's documentation for a `membership` table. Absent on a type's `records` table when the author gave no description, and on the fixed `history` table. See § Table descriptions. |
| `tables[].columns` | array | yes | Columns in DuckDB-catalog order. |
| `tables[].columns[].name` | string | yes | Column name. |
| `tables[].columns[].type` | string | yes | DuckDB type literal (e.g. `"BIGINT"`, `"VARCHAR"`). |
| `tables[].columns[].nullable` | boolean | optional, default `true` | DuckDB column nullability. The producer does not write it: its catalog declares no `NOT NULL` (§ Records-category tables). |
| `tables[].columns[].references` | string | optional | Kind a fixed reference column points at. Present on the `prop__<name>` column of a property that references one kind (one `VARCHAR` carrying the id portion of a record id); equality-joinable against `records__<references>.record_id`. Omitted for all other columns. Mutually exclusive with `references_kind_column`. See § References. |
| `tables[].columns[].references_kind_column` | string | optional | On the `prop__<name>` column of an any-kind reference: the name of the `ref_kind__<name>` column beside it, which holds each row's target kind. |
| `tables[].columns[].references_kinds` | array of strings | with `references_kind_column`, with `ids_of_kind_in`, and on every `member__<f>__kind` column; absent elsewhere | Every kind the column's values can name, sorted; may be empty. Fixed for the run. See § References. |
| `tables[].columns[].ids_of_kind_in` | string | optional | On a membership element column that holds record ids as comma-separated text: the `prop__` column of the owning kind's records table whose value names the kind those ids belong to. |
| `tables[].columns[].engine_written` | enum | optional | `"lifecycle_state"`, `"lifecycle_run"`, `"lifecycle_entered"`, `"parent_link"`, `"capacity"` or `"booking_supply"`: the engine block that writes the column. On a type's `prop__<name>` column and, for a reference, its `ref_index__<name>`; absent on author columns and on every column of an engine kind. See § Engine-written columns. |
| `tables[].columns[].history_tracked` | boolean | optional | SCD class of a value-carrying column: `true` = type-2 (priors recoverable from the `history` table), `false` = type-1 (current value only). Present on every records-category `prop__<name>` column and on presentation-property columns; omitted on structural, identity (`record_index`, `origin`, `origin_number`, `ref_kind__<name>`, `ref_index__<name>`), fixed-table, membership, and `presentation_id` columns. See § Column temporal semantics. |
| `tables[].columns[].temporal_class` | enum | optional | Point-in-time semantics of a value-carrying column: `"constant"`, `"tracked"`, or `"slice_only"`. Answers *"can I ask what this column's value was at time T?"*. Carried on **exactly** the columns that carry `history_tracked` — a column carries one iff it carries the other. See § Column temporal semantics. |
| `tables[].columns[].min` | number | optional | Lower bound of the declared value domain, enforced on every write by the producer. Present only when the property declares that bound; `min` and `max` are independently omitted. See § Column value declarations. |
| `tables[].columns[].max` | number | optional | Upper bound of the declared value domain, enforced on every write by the producer. Present only when the property declares that bound. See § Column value declarations. |
| `tables[].columns[].immutable` | boolean | optional | `true` when nothing may write the property after record creation. Absent on a value column means the property is mutable. See § Column value declarations. |
| `tables[].columns[].required` | boolean | optional | `true` when every record of the kind carries a value from the instant it is made and ever after. Absent means that kind-wide guarantee does not hold. See § Column value declarations. |
| `tables[].columns[].may_be_emptied` | boolean | optional | `true` when the run may empty the property after it was filled: a `history` row of the property after a series' first may hold NULL. Absent means none does. See § Emptied values. |
| `tables[].columns[].description` | string | optional | Business meaning of the property or element field this column renders (author- or engine-declared), forwarded verbatim from the source emit. Present only when the property/field is documented with a non-empty description; omitted entirely otherwise. See § Author-declared column documentation. |
| `tables[].columns[].unit` | string | optional | Unit of measure of the value (`"rides"`, `"GBP"`, `"minutes"`), author- or engine-declared, forwarded verbatim from the source emit. `"ns"` on every column with `time`; a property or context field its author marks declares no unit of its own. Otherwise present only when documented with a non-empty unit, and omitted entirely when not. See § Author-declared column documentation. |
| `tables[].columns[].time` | enum | optional | `"instant"` or `"duration"`: the column holds a moment or a length of time, in whole nanoseconds. On a `prop__<name>` or `elem__<name>` column, always beside `unit: "ns"`. Omitted when nothing says which; absence says neither. See § Author-declared column documentation. |
| `row_census` | object | optional | Row counts describing the rows of the file this sidecar sits in, keyed by `fork_path` — one key, matching the single `branches[]` entry. Keys sorted lexicographically at every nesting level. Advisory: no conformance check ranges over its contents. See § The `row_census` block. |
| `tables[].rows` | integer | yes | Row count of the table. |

The fields above are the shape at the current format version. The top level and the column object are open: a reader encountering an unknown member there MAY warn but MUST NOT fail. The registries and table entries are closed (§ Schema). See § Format versioning for which additions are version-compatible vs. require a bumped version.

**Descriptions.** An author's `description` is carried verbatim, and an empty one is absent (the member is omitted): on a type, to `types[].description` and its records table entry; on a property, to its column entry; on a lifecycle, to `lifecycles[].description`; on a state, to its state entry and to its value object in the state column's `enum_domains` entry; a `made_by` entry's link description, to the link's column entry. They are the only place the meaning of a lifecycle state is recorded.

### The `surface` field

`surface` is the required positive discriminator naming what step produced
this emit. An emit conformant with this document always carries `surface:
"published"` — the output of the Fabulexa publishing step, the sole
producer this document describes. It is the only top-level field publish
stamps. `row_census` and `history`'s `rows` are recounted over this emit's
own rows, and every other member forwards verbatim from the emit it was
produced from, keeping only the entries of the kinds and columns this emit
carries.

A `"published"` emit carries no `projection` block, no `firings` table, no
`engine_kinds` entry marked `machinery`, no provenance column group, no
column entry carrying `hidden`, and no `rule_docs` block — see § C15.
Surface consistency.

### Scenario narrative

Optional top-level `scenario_description`: the scenario's declared
`description`, forwarded verbatim from the source emit. Omitted entirely
when the source scenario declared none. There is no name-derived fallback.

Optional top-level `scenario_name`: the scenario's declared `name` — a
short display label for titling datasets built from the emit — forwarded
verbatim from the source emit. Omitted entirely when the source scenario
declared none. Never filename-derived, and never a substitute for a
missing `scenario_description` (or vice versa).

### Branch enumeration and runtime anchor

`branches` and `runtime` make a known emit interpretable from `base.json` + `run.duckdb` alone — no package import and no companion file.

**`branches`** has exactly one entry — an emit covers a single branch. `fork_path` is that branch's canonical `@`-joined path; `parent` is the `@`-joined prefix (the path with its last `@`-segment removed) or `null` for a root branch, and the named parent need not be present in the emit (a descendant branch selected at export names a parent that was not carried); `slice_at` is the `sim_time` the branch was sliced at. Every table's `fork_path` equals this branch's `fork_path`.

**`branches[].forked_at`** is the instant a branch starts at: the `sim_time` at which it forked from its parent, `null` on a root branch (the trunk), whose `parent` is `null`. Before that instant the branch's rows are its parent's; from it on they are its own. For a branch forked at a declared instant it is that instant; for a branch forked where a decision was taken (a decision-anchored branch), it is that decision's instant, which no declaration states: a consumer cutting such a branch at its start reads it here. A nested branch's `forked_at` is its own fork instant, later than its parent's. It never exceeds the entry's `slice_at`; an emit sliced at a branch's fork instant has `slice_at == forked_at`.

**`branches[].replication`** says whether this emit's branch is paired with a branch of another emit:

| Two emitted branches | What a consumer may conclude |
|---|---|
| Carry the same `replication` | They are paired. A record with the same kind and id on both is the same individual, with the same draw at each site and visit. The producer's intent is that their rows differ only for records an override reaches, directly or through something the override caused; that is tested on example scenarios, not proven in general. The pairing holds for a run whose branches the producer made from one declaration that gives each label one origin, so two branches of such a run share a label only when they have had the same label at every instant of the run; a run whose branches were not made that way has no such guarantee. |
| Carry different values | They are independent samples from the instant the differing label took effect. History before that instant is shared. Declared records have the same id on both; a difference between the two branches is not the effect of an override alone. |

The label marks branches, not records. No table carries a label column, and no row says under which label its record was made: a record a labelled branch inherited from before its fork keeps its id and its earlier rows there. A consumer decides whether two branches are comparable from `branches`, then joins their rows on kind and id as before.

**Comparing two paired emits.** Join their rows on kind and `record_id`. Do not join on `record_index` or a `ref_index__<name>` column: these number a branch's own records, so one more record made on a branch moves them for every later row there, including rows of records the branch's change never touched. Within one emit they mean what this document says they mean. A difference in one of these columns alone, between two paired emits, is not a difference in what happened to the record.

**`runtime`** is the run's wallclock anchor. `sim_time` is an integer nanosecond offset; converting it to a real datetime requires the run's `timezone` and `start_datetime`:

| Condition | Result |
|-----------|--------|
| Scenario declared a `runtime:` calendar block | `runtime` is present; `timezone` is the IANA string, `start_datetime` is the tz-aware ISO-8601 anchor for `sim_time = 0` |
| Scenario declared no `runtime:` block | `runtime` is omitted entirely; a consumer treats `sim_time` as an uninterpretable integer offset |

`runtime` is a single run-level block; `sim_time = 0` anchors the emit. `start_datetime` is localized in `timezone`; the two are mutually consistent by construction.

### Pin identity surface

`pinned_ids` lets a consumer of a known emit resolve a *listed row's label* —
the name an author gave a row of a type's `listed` origin entry in
`scenario.yaml` — back to the `record_id` the producer derives for it,
without re-running the producer against the archived YAML.

The block is a nested object `{<type>: {<label>: <id-string>}}`:

| Condition | Result |
|-----------|--------|
| Run has no listed row | `pinned_ids` is omitted entirely; an empty `pinned_ids: {}` does not validate (the schema requires at least one type, C1) |
| Run has listed rows | One entry per type that has ≥ 1 listed row; its first-level names are type names. Each per-type object maps `<label>` to the id portion of the row's record id. The id is fixed at run initialization; the record is created then or, for a row with a dated launch, at the launch instant |
| `<id-string>` | The kind-scoped id (`record_id[1]`); the type is implicit in the outer key. Equality-joinable against `records__<type>.record_id` |

Listed-row identity is established at run initialization, so every emit of
the run carries the same `pinned_ids`, whether or not each listed row exists
yet at the slice: a row with a dated launch is listed from the start of the
run and has a row only once the slice reaches its creation instant. The
emitted branch carries at most one row per listed row's id, and none where
its slice comes before the record exists (C9).

Within each per-type object the labels are written in lexicographic label
order. The order carries no meaning beyond being stable: it is not the order
in which the scenario declares the labels, and it is not creation order. A
consumer whose JSON parser does not keep the order of an object's keys cannot
rely on it.

`pinned_ids` is the single pin surface — there is no companion `pinned_label`
column on the `records__<type>` tables. A consumer that wants labels inline
builds a CTE from `pinned_ids` and `LEFT JOIN`s it; the sidecar carries no
analytical column no known consumer needs. The surface is also
static — it reflects the `(type, label)` listed rows an author declared,
fixed at run initialization. Mid-run listing or renaming and emit-time
re-pinning are outside this surface.

### Closed-domain registry

`enum_domains` is the canonical map of allowed values for closed-domain string
properties — the lists declared on a property's `options`, a timetable's
service property included (a `same_as` shares the target's list and texts), and
the producer's closed-domain properties. It is the
contract carrier downstream tools rely on when their behavior
depends on the enumerated value set rather than the values actually observed
in `records__<kind>` tables. A declared option absent from the live row set is
*still* in `enum_domains`; the registry is intent, not observation.

The block is a nested object `{<kind>: {<property>: [{"value": <option>,
"description"?: <text>}, ...]}}` — an ordered array of **value objects**, one
per allowed option. Its first-level names are type names and engine kind
names:

| Condition | Result |
|-----------|--------|
| No kind with a records table in the emit has a closed domain | `enum_domains` is omitted entirely; an empty `enum_domains: {}` does not validate |
| A kind has closed-domain properties | One entry per kind with a records table in the emit that has ≥ 1 closed-domain property on a column the emit carries; each per-kind object maps `<property>` to the ordered list of allowed-value objects |
| A type runs lifecycle `L` | Its entry has `state__<L>`: L's states in declared order, each with the state's description when the author gave one. The state column is a closed-domain column like any other (C16), and C12 holds the list to exactly L's states in order |
| A column of an engine table holds registry names (`engine__waiter.lifecycle`, `engine__decision.lifecycle`, `engine__enrollment.participation_lifecycle`, `engine__waiter.supply_type`, `engine__queue.serves`) | Its list is the lifecycle or type names it can hold, sorted by name, with no description; left out when it would be empty |
| A value carries a gloss | Its object's `description` is present, forwarded verbatim from the source emit; absence is silence — a value with no known single meaning (or none authored) carries only `value` |
| A value's gloss comes from an author option gloss | The text written after the option in the property's `options` mapping is exactly that value object's `description`, uniformly with an engine-authored gloss; a property that shares a list by `same_as` carries the target's texts |

Closed domains are fixed at run initialization and persisted with the run,
so every emit of the same run carries the same registry across `slice_at`
choices. One run-wide registry covers every branch of the
run, so a declared option may have no row on this emit's branch.

### Type and lifecycle registries

`types`, `lifecycles` and `engine_kinds` tell a consumer, per kind, how to
read its tables: whether a kind is a **dimension** (a point-in-time entity) or
a **fact** (an event), what lifecycles a type runs and what their states mean,
and which origin entry made each row. Table shape alone does not reveal this:
a persistent party (a retail `customer`) and a lifecycle-bearing transaction
(an `order`, a ride `trip`, a patient spell) are both physically point-in-time
SCD-2 records, yet one is a dimension and the other a fact. That split is a
business fact the schema cannot derive, so it is author-declared on each type
and carried here. All three are required top-level members. Their objects are
closed (§ Schema); entry shapes are `type_entry`, `origin_entry`, `capacity`,
`lifecycle_entry`, `state_entry` and `engine_kind_entry` in
[`base-format.schema.json`](base-format.schema.json).

**`types`** — every declared type, by name:

| Member | Required | Meaning |
|---|---|---|
| `role` | yes | `"dimension"` or `"fact"`, author-declared on the type. |
| `description` | optional | The author's description, verbatim; absent when the author gave none. |
| `lifecycles` | yes | The type's lifecycle names in listed order, each once; `[]` for a `lifecycle: none` type. |
| `collections` | yes | The type's collection property names, in schema order; `[]` for none. Every one is engine-written: `roles__bound`, `roles__output` exactly when the type has lifecycles; `capacity__holders` for capacity form `units`; `booking__free_list`, `booking__supply_modulations` for form `booking`; `presence__claims` when a state of one of its lifecycles occupies. The type has exactly the membership tables `membership__<type>__<name>` for these names. |
| `origins` | yes, non-empty | Every origin entry of the type, keyed by its origin id — the value the `origin` column holds on the entry's rows (§ The origin columns). |
| `capacity` | yes | `null` for a type that offers none; `{"form": "units", "queue": {"discipline", "on_full", "shared_by"?}, "open_when"?, "on_close"?}`; or `{"form": "booking"}`. `queue` is present exactly for `units`: a unit-capacity type always has a queue. `shared_by` is present for a shared queue: the non-empty list of properties, in declared order, whose values the rows sharing one queue have alike. `open_when` (`{"lifecycle", "states"}`: the gating lifecycle and its listed states in authored order) and `on_close` (`{"in_hand": "finish" | "evict", "waiting": "stay" | "leave"}`) are present together exactly for a gated `units` type, whose rows take work only while a listed state is under way (`prop__capacity__open`). |

An origin entry:

| Member | Present | Meaning |
|---|---|---|
| `form` | always | `"listed"`, `"generated"`, `"arrives"`, `"made_by"` or `"rate_per"`. |
| `position` | always | The entry's index in the type's origin list, from 0. The order of the type's parent-link columns follows it. |
| `name` | on an `arrives` entry, a `rate_per` entry and a named `generated` entry | The stream's name, or the generated entry's name. |
| `parent`, `link` | on a `made_by` or `rate_per` entry only | The parent type and the link property the entry fills (§ Engine-written columns). |
| `step` | on a `made_by` entry only | The creating step, `<lifecycle>.<state>.<step>`. |
| `while` | on a `rate_per` entry only, always | The parent's states in which each parent's chain runs, each `<lifecycle>.<state>`, in authored order; null when the parent type has no lifecycle. |
| `scale_by` | on a `rate_per` entry only, always | The parent properties whose product scales each parent's rate, names only, in authored order; empty when none. |
| `copies` | optional, never empty, never on a `listed` entry | For each property the entry fills by copying (`from:` a path), the source as the author wrote it, keyed by property in name order. A source starts at `self` (the new row), `parent` (a `made_by` or `rate_per` entry), `role.<name>` (a `made_by` entry: the record that role of the creating lifecycle holds), `row.<type>.<label>` (a listed row), or is `now` (the instant the row was made, equal to `created_sim_time`) or `sibling_number`, and may go on through references. A copy translated through a `map` is listed with its source, without the map; a property filled by a sum is not listed. It names only properties whose columns the emit carries, both the property copied to and each step of its source. Omitted when the entry copies nothing. |

**`lifecycles`** — every declared lifecycle, by name (`{}` when the scenario
declares none): its `subject` (the type that runs it), its `initial_state`, optional `description`, its `roles`, and `states` — every
state in declared order, each with `name`, `terminal` and `occupies`
(booleans, on every state; `occupies` is true exactly when the state declares
`occupies`), `deactivates_record` (on terminal states only) and optional
`description`.
The state column's `enum_domains` entry lists the same states in the same
order (§ Closed-domain registry).

`roles`: every role the lifecycle's steps bind, keyed by role name (`{}` for
none). `kind` is the kind of the record the role holds, a type's name or an
engine kind's; `collection` is `roles__bound` or `roles__output`, the
collection of the subject that holds its bindings. A role name is the
`elem__role_name` value of a row of that collection, or of
`membership__engine__decision__bindings`, whose `elem__lifecycle`, or whose
decision's `prop__lifecycle`, is this lifecycle. Two lifecycles may each have a
role of one name, with different kinds. A role no row holds is still listed.

**`engine_kinds`** — every engine kind with a `records__<kind>` table in this
emit, by kind name: its `role` (`"dimension"` or `"fact"`), `machinery`
(always `false`), its `collections`, and its `description` (the same text as
its records table's). All four are required.

A consumer reads role as:

| Kind K | Read as |
|---|---|
| a type | `types[K].role`, for every row of `records__K` |
| an engine kind | `engine_kinds[K].role`, for every row of `records__K` |

The interval reading model is conveyed by a table's `category: membership`, not
by a role: a `membership__<K>__<p>` table is an interval-fact regardless of the
owning kind's role. A generic exporter reads roles from the registries with no
hard-coded kind→role map.

**Ordering.** Every object's keys are written in sorted order: the keys of
`types`, `lifecycles` and `engine_kinds` in name order, and the keys of a
type's `origins` in origin-id order, which is not the declared order of its
origin entries; a reader that needs an entry's place reads `position`. Arrays
(a type's `lifecycles` and `collections`, a lifecycle's `states`) keep their
declared order. The declared order of types is not in the emit.

**Fixed for the run.** The registries, every column's declared attributes
(`references_kinds` included), `enum_domains` and the set of tables are
computed once, when the run is initialised, and are the same whatever the
slice; presentation columns add to the tables' columns,
never to the registries. None of them is read from the rows: `branches`,
`tables[].rows` and `row_census` are the only parts of a sidecar that change
with the slice.

### Table descriptions

A type's own business meaning is the author's description of the type; it
rides `tables[].description` on that type's `records__<type>` table,
verbatim. Every table description forwards verbatim from the source emit.

| Table | Source |
|---|---|
| `records__<kind>`, engine kind (`engine__decision`, `engine__queue`, `engine__booking`, …) | the engine kind's registry description (its `engine_kinds` entry) |
| `records__<type>`, declared type | the type's `description` (its `types` entry's), verbatim, when the author supplied one; otherwise absent |
| `membership__<kind>__<prop>` | the collection-struct property's documentation; absent when it has none |
| the fixed `history` table | absent — its meaning is contract prose, identical in every emit |

A membership table needs no separate entry of its own: a collection-struct
property renders no `prop__` column, so its documentation has no column to
land on and renders instead as its membership table's description.

### Column temporal semantics (`history_tracked`, `temporal_class`)

Two paired per-column attributes, peers of `references` on a sidecar column
object. They answer different questions, and a consumer usually wants the second:

| Attribute | Question it answers |
|---|---|
| `history_tracked` | *Is this column type-2 (priors in `history`) or type-1 (current value only)?* — the SCD class, drives time-series vs. static-attribute modelling. |
| `temporal_class` | *Can I ask what this column's value was at time T — and will the answer be true?* — the point-in-time contract. |

`history_tracked` alone is **not** sufficient to answer the second question, which
is why `temporal_class` exists. A type-1 column may be one that never changes (its
current value is valid at every T) or one that changes without a recorded trail
(its past is unknowable). Those are opposite point-in-time contracts and
`history_tracked: false` conflates them. `temporal_class` splits them:

| Value | Meaning | Point-in-time answer for T ≥ `created_sim_time` |
|---|---|---|
| `constant` | Value never changes after creation. | The current value. Valid at every T. |
| `tracked` | Value may change; **every** change is captured in `history`. | An ordered lookup over `history`, or an as-of join in bulk. Exact. |
| `slice_only` | Value may change; changes are **not** captured. | **Unknowable.** Only the value as of the emit's `slice_at` is known. A consumer MUST NOT present a `slice_only` column as an as-of-T value. |

`slice_only` marks columns whose history is genuinely lost, so a downstream
tool refuses the query instead of silently answering with the slice value.

**Derivation is the producer's, never the author's.** `temporal_class` is derived
from the property's declared schema — whether the property is immutable, whether
anything in the run can write it after creation, and whether it is
history-tracked. It is not author-declarable, so a scenario cannot lie into the
sidecar. The derivation is conservative in the honest direction: it may
under-claim `constant`, never over-claim it.

**Pairing (structural).** A column carries `history_tracked` **iff** it carries
`temporal_class`. The two attributes have exactly the same column population, and
they constrain each other: `tracked` ⇒ `history_tracked: true`; `slice_only` ⇒
`history_tracked: false`. (`constant` admits either — a constant column that is
also history-tracked holds exactly its genesis row.) C13 checks this.

**Which columns carry the pair.** Only *value-carrying* columns — those rendering
a record property's value or a presentation value:

| Column class | `history_tracked` | `temporal_class` |
|---|---|---|
| Record `prop__<name>` column, engine-written columns included | the property's declared SCD class | derived (see above) |
| Presentation-property column (incl. each sub-pick `prop__<name>_<key>`) | `true` | `tracked` if the property's bound source column — directly, or transitively through an earlier sibling it reads — is `tracked`; otherwise `constant`. Never `slice_only`. |
| `presentation_id` | omitted | omitted |
| Structural column (`record_id`, `fork_path`, `active`, lifecycle timestamps) | omitted | omitted |
| Identity column (`record_index`, `origin`, `origin_number`, `ref_kind__<name>`, `ref_index__<name>`) | omitted | omitted |
| Fixed-table column (`history`) | omitted | omitted |
| Membership-table column, `join_index` included | omitted | omitted |

`presentation_id` is an identity mint, minted once per record and never
re-minted; it carries neither attribute (an identity column has no temporal
semantics) — its identity-column analogue is the key declaration
(§ The `presentation_keys` block). A presentation property bound to a `tracked` source is itself
`tracked` — it is re-minted at each change instant of its source, and those mints
are appended to the `history` table. A `slice_only` source is refused as a
presentation property's source, so it never propagates into a presentation
column.

**Every `prop__` column carries both.** An emit carries the pair on *every*
`prop__<name>` column of *every* records-category table, never on some and not
others, and on every presentation-property column; C13 checks it, and neither
C11 nor C13 has a skip for an emit without the pair.

**Run-level stability.** Both attributes are fixed at run initialization and
are branch-stable, so every emit of the same run carries the same pair for a
given column across `slice_at` choices and branches — matching
how `enum_domains` and `pinned_ids` are run-level.

**Reader contract.** A reader reads `temporal_class` directly; it never infers
the class from `history_tracked`, which cannot tell `constant` from
`slice_only`.

Read both from the sidecar: neither is recoverable from raw scenario YAML,
because the bits are partly derived by the producer at run initialization, and
recovering them would require re-running the producer.

### Column value declarations (`min`, `max`, `immutable`, `required`)

Four per-column attributes rendered from the property schema the producer holds.
None is author prose: each is a declaration the producer enforces at every write,
so the sidecar cannot disagree with the rows beside it.

| Attribute | Meaning | Present when |
|---|---|---|
| `min` / `max` | The declared value domain, checked on every write | The property declares that bound; each is independently omitted when unbounded |
| `immutable` | Nothing may write the property after record creation — the write is rejected, not merely unobserved | `true`; absence on a value column means mutable |
| `required` | Every record of the kind carries a value from the instant it is made and ever after | `true`; absence means the kind-wide guarantee does not hold |

**`immutable` is not `temporal_class` restated.** A `constant` temporal class means
the value never changes in *this* emit's run — which a property earns either by
being declared immutable or by the accident that nothing in this scenario happens
to write it. `immutable: true` is the stronger claim: the write is forbidden, in
this run and in anything derived from it. A consumer building a Type-1 attribute
wants the guarantee, not the coincidence.

**`min` / `max` are intent, not observation** — the numeric counterpart of
`enum_domains`, and they take the same posture. A declared bound the live rows
never approach is still the domain. Nothing here is computed from values.

**Which columns carry them.**

| Column class | Carries |
|---|---|
| Value column of a records-category table | Whichever of the four its property declares |
| Identity column (`record_id`, `fork_path`, `record_index`, `origin`, `origin_number`, `ref_kind__<name>`, `ref_index__<name>`) or lifecycle column | None — these are format structures, not properties, and are already outside the value-column population |
| Membership-table `elem__` / `member__` column | None. An author cannot declare a collection-struct property, so every element field is engine-declared |

### Emptied values (`may_be_emptied`)

A per-column attribute of a records-category `prop__<name>` column. Like
`temporal_class` it is the producer's finding, never the author's declaration,
and it is fixed for the run.

| Attribute | Meaning | Present when |
|---|---|---|
| `may_be_emptied` | A `history` row of the property after a series' first may hold NULL: the property was emptied at that instant, and its `records__<kind>` cell is NULL from then until it is filled again | `true`, on a column that some part of the run, on any branch, may empty; absence means no `history` row of the column but a series' first is NULL |

**Where it never stands.** On a `required` column, an engine-written column (a
parent link included), a column whose `temporal_class` is not `tracked`, or a
column of an engine kind's table (C12). A presentation column made from a marked
column carries it too.

**A possibility, not an observation.** Every emit of the run carries the same
mark on a column, whatever its slice or branch filter: an emit sliced before the
first emptying, or of a branch that empties nothing, carries the mark and may
hold no such NULL. Absent, C22 refuses a NULL after a series' first row;
present, the NULL is a value, and § Consumer derivations → *Point-in-time value
reconstruction* names the SQL forms that lose it.

### Extra-data columns (`extra_data`)

One optional per-column boolean, rendered from the property schema's `extra_data`
declaration. `extra_data: true` on a value column is a normative encoding
guarantee: every non-NULL cell is a **JSON object text** — string keys mapping to
scalar values (string, number, boolean, or null), in the producing declaration's
key order. A consumer reads fields with DuckDB's JSON operators
(`prop__<name>->>'key'`, `json_extract(...)`) or any JSON parser; no other parse
is ever needed. Absence of the attribute means the column carries no such
guarantee.

The attribute exists for union-table kinds: many event flavors folded into one
records-category table, common fields as real columns, per-flavor leftovers as
one bag column. The bag's key set varies per row (typically with a discriminator
column such as `prop__decision_type`); the JSON encoding keeps every field
queryable without widening the table. Value types inside the object are
self-describing per JSON; the sidecar does not declare per-key types.

Only value columns of records-category tables may carry the attribute, and it is
mutually exclusive with `references` on the same column.

### Author-declared column documentation (`description`, `unit`, `time`)

Three optional per-column strings carrying what a property means: business
meaning, unit of measure and the sort of time, declared by an author on a property of a type
under `records:` (a `made_by` entry's link description for its link column),
or on a service property of a timetable, or by the engine for the properties it writes. None is derivable from the
schema or the rows; all forward verbatim from the source emit's columns onto
the corresponding column.

| Attribute | Meaning | Declarable on |
|---|---|---|
| `description` | What the property means in the scenario's business domain | Every property |
| `unit` | Unit of measure of the value (`"rides"`, `"GBP"`, `"minutes"`) | Value-typed properties only; a record reference has no unit |
| `time` | Whether the value is a moment or a length of time: `"instant"` or `"duration"` | Whole-number properties only |

`unit` is the soft complement to `min` / `max`: the bounds say the value runs 0–10,
the unit says they are rides rather than pounds. Neither substitutes for the other.

**`time` says what a whole number of nanoseconds measures.** A mark implies the
unit: a column with `time` has `unit: "ns"`, the author's and the engine's alike,
and the JSON Schema refuses one without it (C1).

| Value | The column holds |
|---|---|
| `"instant"` | A moment on the run's clock: nanoseconds since sim time 0, the scale of `created_sim_time`, negative before the start. Added to `runtime.start_datetime` it is a wall-clock moment |
| `"duration"` | A length of time in nanoseconds, never a moment |

A `history.value` of a marked property is the same number as text. **Absence of
`time` says nothing**: the author may not have said, or the emit may be older than
the attribute. A reader must not take an unmarked column with `unit: "ns"` for a
length of time, nor for a moment. The structural columns that hold sim times
(`sim_time`, `created_sim_time`, `joined_sim_time` and the others) carry no
`time`: this contract defines them by name.

This producer marks every `prop__` and `elem__` column its engine writes that
holds a time, with the unit `ns`; a queue's `prop__shared__<p>` column has the mark
and the unit of the property it copies, if that has a mark. An older emit does not
mark them, so a reader may not lean on absence for an engine column either.

The producer writes `time` on `BIGINT` columns only. No conformance check holds
that: a tool that retypes a column on purpose keeps its `time` and its `unit`, as it
keeps its `description`.

**One meaning per column.** Each `(kind, property)` has one declaration, so the
producer holds exactly one `description`, one `unit` and one `time` per column. Author and
engine documentation never target the same `(kind, property)`: the only
properties an author declares on an engine kind are a timetable's service
properties on `engine__service`, whose one text is the author's `description` or,
without one, the producer's; and an engine-written property of a type is the
engine's.

**Element-field columns.** A collection-struct property's element fields carry
the same three attributes on the corresponding membership table columns
(`elem__<name>`, or a reference field's `member__<f>__kind` / `member__<f>__id`
pair), forwarded verbatim.

**Absence is silence, never a default.** A column whose property carries no
declaration in either channel omits the field entirely.

**Meaning does not fork; it does not change on publish either.** Documentation
and the value declarations above are run-level and fixed at run initialization,
so every emit derived from the same run carries the same values for a given
column — the same run-level posture as `enum_domains` and `pinned_ids`. That
is why both sit on the `columns[]` axis while the row census describes one
emit's rows.

### The `presentation_keys` block

Optional top-level registry declaring the key properties of every
`presentation_id` minting declaration — keyed by kind, one `key` entry per
kind that mints. Each entry carries three key-property scalars plus a
derived **key-space identity**. Field shape: `flat_presentation_keys` in
`base-format.schema.json`. Like `temporal_class`, the block is **derived by
the producer from the declared minting strategies, never author-asserted and
never data-consulted** — a kind with zero rows in the emit still has its
entry. It gives a consumer the static facts to key a table on
`presentation_id` without probing data.

**Membership.** A kind K appears in `presentation_keys` **iff** `records__K`
carries a `presentation_id` column. Kind keys are sorted lexicographically.

**Non-NULL totality.** A kind's `key` entry claims every `presentation_id`
cell of its table non-NULL.

**Entry fields.** All claims range over the kind's cells (total non-NULL per
the claim above):

| Field | Value | Consumer may rely on |
|---|---|---|
| `unique_within` | `"emit"` | Values distinct across every row of the table — a table-wide key. Implies branch-scope uniqueness. |
| `unique_within` | `"branch"` | Values distinct among rows sharing a `fork_path`; `(fork_path, presentation_id)` keys the table. |
| `branch_stable` | `true` | The same record carries the same value on every branch where it appears — the cross-branch counterfactual join key. Claimed by the `uuid` and `record_id` classes only. |
| `slice_stable` | `true` | Across emits produced from the same producing run and the same producer configuration, a record keeps its value regardless of slice or branch selection — incremental re-export cannot renumber. |
| `key_space` | object | The declaration's key-space identity. `class` is `"counter"` (per-declaration counter over the emitted row set), `"record_index"` (pure function of the kind's dense per-branch record index), `"uuid"` (per-record draw), or `"record_id"` (record id verbatim). Digit-rendered classes (`counter` / `record_index`) carry the rendering parameters `prefix`, `width`, and `start` (the declared base of the minted series; `1` when the declaration declared none), plus `gaps` (`{"rate": <float>, "max": <int>}`, the declared seeded-gap policy) iff declared. Unprefixed strategies carry `prefix: ""`, `width: 0`; `start` is always written. |

`unique_within` and the stability pair are fully determined by
`key_space.class` (`counter` → `"emit"`/`false`/`false`; `record_index` →
`"branch"`/`false`/`true`; `uuid` and `record_id` →
`"branch"`/`true`/`true`). Both are written anyway: the scalars are the
claims consumers read directly; the key space names how the values are made.
The redundancy is a checkable coupling, not two sources of truth.

A `record_index`-class value is a per-branch ordinal: stable across branches
for records that existed at the fork, per-branch for records made after it.
The cross-branch key is `record_id`, which every `records__<kind>` table
carries; a `uuid`- or `record_id`-class `presentation_id` is the
presentation-side cross-branch key.

**Absence.** A pre-`presentation_keys` emit (base_format_version ≤ 6)
carries no block; readers treat absence as "no claims" and fall back to
out-of-band knowledge, as with every optional registry.

**The block describes the emit as produced.** A tool that intentionally
duplicates or mutates rows downstream may falsify it — the same class of
semantic non-conformance as breaking C6/C7 — which is precisely what makes
the block a useful validation target. C25 checks the claims one emit can show.

### The `row_census` block

An optional top-level field carrying the volume evidence that decides grain. It is
**keyed by `fork_path`** — one key, matching the single `branches[]` entry — whose
value holds three sub-blocks of integer counts derived from the emit's rows. Never
ratios, never floats, never author-asserted.

| Sub-block | Shape | Derivation | Answers |
|---|---|---|---|
| `table_rows` | `{<table>: rows}` | Row count per table, over every table in the emit | The denominator; equals the table's `tables[].rows` |
| `history_series` | `{<kind>: {<property>: {rows, records}}}` | `history` rows and distinct `record_id`s per `(kind, property)` series | Versions-per-record — the grain evidence (400k rows / 31k records ⇒ not a dimension) |

| Condition | Result |
|---|---|
| Block present | Exactly one key, equal to the `branches[]` entry's `fork_path` |
| Kind has no history-tracked properties, or a property has zero history rows | No entry for that series — `history_series` enumerates observed series; absence means zero |
| Collection-struct property | No `history_series` entry (such properties emit no history rows); its volume is its membership table's `table_rows` entry |
| Table with zero rows | `table_rows` entry present with `0`. An emit with no rows anywhere is legal and yields zeros throughout, never an error |
| Object keys | Sorted lexicographically at every nesting level, the `fork_path` key included, matching the sidecar's other registry conventions |
| Determinism | A pure function of the deterministic row multiset, so the sidecar is byte-deterministic with the block present |

**A census of emitted rows, not analytics.** The block describes the artifact — how
many rows landed where — the same class of fact as `tables[].rows`, not a derived
domain measure. The line it never crosses is aggregation over *values*: means,
rates, and distributions of the emitted facts belong to consumers. Counts of rows
and of distinct record identities are metadata about the rendering.

**What the block deliberately omits.** Non-NULL counts per column, distinct
referenced-id counts, and membership fan-out pairs are each a single obvious
aggregate over a DuckDB file the consumer already has open. The counts that do ship
are the ones a consumer needs *before* choosing how to model a table — the grain
evidence that decides whether a kind reads as a dimension or a fact.

**`row_census` describes the rows of the file it sits in.** This definition binds
every producer, an in-place rewriter included, without reaching into what any of
them does internally. A producer that emits the block computed it from its own
rows; a producer unwilling to compute it omits it, which the optional posture makes
legal. It is why a tool that rewrites the rows recomputes the census rather than
inheriting its input's.

**Conformance posture.** C1 validates the sidecar against the schema, which admits
`row_census` as optional. No conformance check validates its contents against data;
the block is advisory, so carrying it creates no checking obligation for a consumer.

### What the sidecar does *not* carry

- **Schema fingerprint of the producing scenario.** Lives upstream in the producer's run metadata, not the sidecar.
- **Suggested consumer-facing names.** The sidecar names the emitted structures, never the warehouse columns a consumer should produce. A shipped suggestion invites transcription of producer nouns into consumer output; `description` supplies the domain vocabulary to name *from* instead.
- **Linkage guidance.** The reference structure (`references`, `ref_index__` columns, membership member pairs) is complete on its own; how a consumer wires those joins is consumer-side.
- **Emit discovery.** A separate index is the surface for *discovering* which emits a distribution contains; `base.json` is self-sufficient for *interpreting* a known emit.
- **Any source-of-truth data.** The sidecar describes what the DuckDB contains; it does not duplicate values that live in the DuckDB itself.

---

## Recommended type mapping (non-binding)

For `prop__<name>` columns and any other place a producer maps a Python value into a DuckDB column. Producers SHOULD follow this mapping; producers MAY deviate if they preserve round-trip equality on the value set actually persisted.

| Property Python type | DuckDB type | Encoding rule |
|---|---|---|
| `int` | `BIGINT` | identity (Python int → DuckDB BIGINT); `history.value` is `str(value)` |
| `float` | `DOUBLE` | identity; `history.value` is `repr(value)` |
| `bool` | `BOOLEAN` | identity; `history.value` is `true` / `false` |
| `str` | `VARCHAR` | identity |
| record id with `references` annotation (a fixed reference) | `VARCHAR` | `value[1]` only (id portion), in the cell and in `history.value`; kind lives in the sidecar's `references` field |
| record id with `references_kinds` (an any-kind reference) | `VARCHAR` | `value[1]` only in the cell, the kind in the sibling `ref_kind__<name>` column; `history.value` is `<kind>:<id>` (§ References) |
| `tuple` with `extra_data` annotation | `VARCHAR` | JSON object text (string keys, scalar values, declaration order); readable with DuckDB's JSON operators (`prop__<name>->>'key'`) |

A property schema admits no bare `tuple` property: a `tuple` property carries a reference, `extra_data` or an element schema. **Collection-struct properties are excluded from this mapping.** A property that declares an element schema is not mapped to a column at all — it is materialized as a `membership__<kind>__<property>` table (§ Membership-category tables) and appears in neither `records__K` nor `history`.

**Why the recommendation is non-binding.** Another producer might prefer DuckDB's native `STRUCT(...)` or list types for structured values. As long as the sidecar accurately describes the column type and a consumer can round-trip values, the contract is honored. The Fabulexa producer follows this mapping verbatim.

**`history.value` is always VARCHAR.** History stores heterogeneously-typed values across kinds and properties; a single VARCHAR column with codec-text encoding is the only practical shape. The codec used here MUST match the producer's scalar-encoding codec to keep `records.prop__<name>` and `history.value` byte-symmetric for the same logical value (see *Cross-table round-trip*).

### Cross-table round-trip

For any record *r* of kind *K* with history-tracked property *p*, the latest pre-slice `history.value` for `(fork_path, K, r.id, p)` MUST round-trip to the same Python value as `records__K.prop__p` for `(fork_path, r.id)`; for an any-kind reference, to `ref_kind__p`, `:` and `prop__p`. Producers using a mapping that preserves this invariant are conformant.

---

## Guarantees a consumer may rely on

What a published emit guarantees, and which conformance clause checks it within one emit. A guarantee that relates two emits has no conformance check: the procedure reads one emit.

| Guarantee | Stated in | Checked by |
|---|---|---|
| One `history` series maps to one records table: `history.kind` is the table's kind | § `history` | C11 |
| Every history-tracked property of every record has a `history` row at the record's creation instant, NULL-valued if the property was absent, engine-written tracked properties included | § `history` → Creation-seed guarantee | C13 (semantic clause, sampled); C11 for at least one row per column of a kind with a record |
| `record_index` is dense per branch and kind and the same at every slice of that branch | § Dense record index | C23 for dense; the same at every slice: no conformance check, it relates two emits |
| Row order within a records table is creation order, never id order | § Dense record index, **Row order** | no conformance check: `record_index` carries the order (C23) |
| A record's id is stable across slices of one branch, and the same kind and id on two branches of one replication label is the same individual | § Branch enumeration and runtime anchor | no conformance check: it relates two emits |
| Every declared type and every engine kind `engine_kinds` lists has a records table, with or without rows | § Required tables | C3 |
| Every reference resolves on the same branch | § References | C17; C10 for membership pairs |
| The fixed records prefix, `origin` and `origin_number` included | § Records-category tables | C5 |
| The set of tables and each table's columns are fixed by the scenario and the presentation columns | § Required tables; § Type and lifecycle registries | C3 for tables, C5 and C12 for columns, within one emit; across emits, no conformance check |
| `join_index` is dense per branch and owning record, rises with `joined_sim_time`, and is the same at every slice | § Membership-category tables | C20 within one emit |
| No row records an instant after its branch's slice | § `history`; § Records-category tables; § Membership-category tables | C21 |
| The instants of one `history` series rise and its neighbouring values differ; a row after a series' first is NULL only in a column with `may_be_emptied` | § `history` | C22 |
| A record has one row per branch in its records table | § Required tables | C23 |
| Declared `min` and `max`, `required` and "never NULL" hold, in `history` too | § Column value declarations; § Engine-written columns | C24 |
| The `presentation_keys` claims hold | § The `presentation_keys` block | C25 for the claims one emit can show |
| No holders or waiters interval outlives its holder or its run | § Records-category tables | C26 |
| No waiters interval or waiting `engine__waiter` row outlives its record's stay in the state that queued it | § Records-category tables | C26 |
| The owner of a membership row has a records row on the same branch | § Membership-category tables | C10 |
| A role binding names a role its lifecycle declares | § Type and lifecycle registries | C18 |
| `last_mutation_sim_time` is the instant of the record's latest change | § Dense record index | no conformance check |

---

## Conformance procedure

A base-layer emit is conformant iff all of the following hold. The procedure is implementable in any language; pseudocode is illustrative. The clauses are C1 to C13 and C15 to C26; C14 is vacant.

**Structural and semantic clauses.** C1 to C5, C8, C12 and C15 are structural: they read the catalog, the sidecar's registries and column lists and, of the rows, only their counts (C2) and `fork_path` values (C8). C6, C7, C9, C10, C11 and C16 to C26 are semantic. C13 has one clause of each class. C6 and C13's semantic clause sample; C17 to C26 are not sampled: one bad row fails.

**A failure is a producer error.** The producer takes the table set and the registries from the scenario and its engine kinds, never from rows. An emit it published that fails a clause is a producer error, not a scenario error. An emit a downstream tool rewrote may fail the semantic clauses by intent.

### C1. Sidecar validates against the JSON Schema

```
load base.json
validate against base-format.schema.json (the schema matching base_format_version)
```

`engine_kinds` admits only the names § Engine tables lists.

The registries and table entries are closed and the top level and the column object open (§ Schema): a sidecar carrying an unknown top-level member or column attribute validates, and a registry entry or table entry carrying one does not. The schema pins `base_format_version` with a `const`, so a sidecar of another format version fails C1. It also holds `branches` to one entry, `surface` to `"published"`, every `engine_kinds` entry's `machinery` to `false`, and refuses a `firings` table entry, a column entry carrying `hidden`, and a `projection` or `rule_docs` block.

### C2. DuckDB catalog matches the sidecar

```
open run.duckdb
for each table T in DuckDB's information_schema.tables:
    require: T.name appears in base.json[tables][*].name
    require: information_schema.columns(T) order and types match base.json[tables][T].columns
for each table entry E in base.json[tables]:
    require: a corresponding DuckDB table exists
    require: SELECT count(*) FROM E.name == E.rows
```

### C3. Required tables present

```
require: the fixed-category tables are exactly "history"
require: no name is a key of both types and engine_kinds
let kinds = keys of types ∪ keys of engine_kinds
for each records or membership table entry T:
    require: T.record_kind in kinds
    require: T.engine_owned == (T.record_kind in engine_kinds)
require: every records-category table has name == "records__" + record_kind
require: every membership-category table has
         name == "membership__" + record_kind + "__" + property
for each K in kinds:
    require: records__K exists
    require: the properties of K's membership tables == K's collections
for each column entry C of any table:
    require: C.references, when present, is in kinds
    require: every entry of C.references_kinds is in kinds
    if C carries references_kind_column (C is prop__<n>):
        require: it is "ref_kind__<n>", the name of the column after C
    if C carries ids_of_kind_in:
        require: it names a column of the owning kind's records table
```

### C4. Required column lists for fixed tables

```
history columns match the spec exactly: columns 1..6 and no others
every membership table begins (fork_path VARCHAR, record_id VARCHAR,
    joined_sim_time BIGINT, left_sim_time BIGINT, join_index BIGINT)
```

### C5. Required column prefix for records-category tables

```
for each records__K:
    columns 1..2 match (fork_path, record_id) per the spec
    if column 3 is named presentation_id:
        it is the presentation surrogate-identity column (scalar; type per the
            sidecar, not pinned); the lifecycle prefix follows at columns 4..7
    else:
        the lifecycle prefix follows at columns 3..6
    the lifecycle prefix matches
        (created_sim_time, active, deactivated_at, last_mutation_sim_time)
        per the spec, at its (possibly shifted) positions
    the next columns are record_index (BIGINT), origin (VARCHAR),
        origin_number (BIGINT)
    the remaining columns are prop__<name> columns, each followed by its
        reference identity columns —
            an entry carrying references_kind_column (and no references):
                ref_kind__<name> VARCHAR, then ref_index__<name> BIGINT
            an entry carrying references: optionally ref_index__<name> BIGINT
            any other entry: no identity column
    no column is named created_by_* or deactivated_by_*
```

The `prop__` block may carry presentation columns no schema declares, so C5 checks the layout above, not the block's names and types against the scenario's declared properties.

`presentation_id` is permitted only at column 3 (immediately after `record_id`).
Anywhere else it displaces a pinned lifecycle column or violates the `prop__`
block, and C5 fails — preserving the strictness of the positional check while
widening exactly one optional slot.

### C6. Cross-table round-trip on history-tracked properties

```
for a sample of (fork_path, K, record_id, property) entries:
    let v_history = decoded latest pre-slice value from history.value
    let v_record  = records__K.prop__property at the same row
    require: v_history == v_record
    # an any-kind reference: history.value == ref_kind__property + ":" + prop__property
```

C6 is sample-based by design; exhaustive checking is the consumer's choice.

C6 iterates `(fork_path, K, record_id, property)` entries drawn from `history`. A collection-struct property emits no `history` rows, so it is absent from C6's input set — a membership table is the sole representation of its property and has no second representation to round-trip against.

### C7. NULL all-or-none on column groups

```
records__K.deactivated_at: NULL iff records__K.active == TRUE
records__K.(prop__<n>, ref_index__<n>), per fixed reference n with a
    ref_index__<n> column: all NULL together or all non-NULL
records__K.(prop__<n>, ref_kind__<n>, ref_index__<n>), per any-kind
    reference n: all NULL together or all non-NULL
membership__K__p.(member__<f>__kind, member__<f>__id), per reference field f:
    all NULL together or all non-NULL
```

`left_sim_time` and any nullable `elem__<f>` column are individually nullable, not column groups; C7 does not constrain them — their NULL semantics are fixed by § Membership-category tables.

### C8. Branch enumeration matches table data

```
require: branches has exactly one entry
require: for each entry e in branches:
    e.forked_at is null  iff  e.parent is null
    e.forked_at is null  or   e.forked_at <= e.slice_at
require: every fork_path value in every table == branches[0].fork_path
```

An emit carries exactly one branch: `branches` has one entry and every row in every table carries that one `fork_path`. The check reduces to: every `fork_path` value present in the data equals the sole `branches[].fork_path`. A branch's `parent` field may name a fork path not present in the emit; C8 constrains `fork_path` values only, not `parent` values. A branch's `forked_at` is `null` on a root branch and on no other, and a branch is never sliced before it starts.

### C9. Pin surface consistency

```
if base.json[pinned_ids] is present:
    for each (type, label, id_string) in pinned_ids:
        require: records__<type> exists in run.duckdb
        require: at most one row has
                 fork_path == the branch's fork_path AND record_id == <id_string>
        require: a row that has it carries
                 created_sim_time <= the branch's slice_at
```

A no-op when `pinned_ids` is absent. Its first-level names are type names
(the schema holds them to the author name pattern). `pinned_ids` is run-level:
it lists each listed row from run initialization, whether or not the row's
record exists yet at the slice. A listed row with a dated launch has its id
fixed at run initialization and its record created at the launch instant, so
an emit sliced before the launch lists the id with no row, and conforms. A
listed row's id has exactly one row once its record exists at the slice, but
that cannot be told from a single branch — the emit carries nothing that says
when a listed row's record is created — so C9 holds the emit to at most one
row carrying the id, that row created at or before the branch's `slice_at`;
whether a listed row with no row in the table should have one cannot be told
from one branch. C9 is exhaustive over `pinned_ids` entries — unlike C6, which
samples — because the pin surface is run-level identity metadata bounded by
the author's listed rows, small enough that a full pass costs nothing
meaningful at any plausible scale.

### C10. Membership table integrity

```
for each membership__K__p and each row:
    require: a row of records__K has the same fork_path and record_id   # the owner
    require: left_sim_time IS NULL OR left_sim_time > joined_sim_time
    for each reference field f whose (member__<f>__kind, member__<f>__id)
        pair is non-NULL:
        require: a row exists in records__<member__f__kind> with matching
                 fork_path and record_id == member__f__id
```

C10 resolves references against record *identity*: **any** row for that `record_id` on that `fork_path` satisfies it, regardless of the row's `active` value. A membership interval may outlive the referenced record's active SCD-2 row, so C10 does not require `active == TRUE`.

The owner's row satisfies it whatever its `active` value. A member that joins and leaves within one instant has no row, so an interval is never empty.

### C11. Column SCD class consistency

```
for each distinct (kind, property) in history (columns 2, 4):
    let col = the prop__<property> column on records__<kind>
    require: col is present in the sidecar with history_tracked == true
for each records__<kind> with >= 1 row:
    for each prop__<property> column flagged history_tracked == true:
        require: history has >= 1 row for (kind, property)
```

A property appears in `history` only if it is type-2, so every `(kind, property)` observed in the history table maps to a `prop__<property>` column the sidecar flags `history_tracked: true`. The first clause also holds every `history` row to a kind and a column the emit carries.

C11 is bidirectional: because the creation seed is unconditional (§ `history` → Creation-seed guarantee), a flagged column on a kind with at least one record MUST have history rows. Zero rows is a violation, not a "created NULL, never changed" inference. Collection-struct properties emit membership tables, not history rows, and stay outside C11's input set (mirroring C6). C11 reads `history_tracked` from each records `prop__` column; C13 fails a column that lacks it.

### C12. Registry consistency

```
for each type T in types:
    require: types[T].role in {"dimension", "fact"}
    require: records__T exists
    for each L in types[T].lifecycles:
        require: lifecycles[L] exists with subject == T
        records__T carries prop__state__<L>, prop__run__<L>, prop__entered__<L>,
            engine_written lifecycle_state, lifecycle_run, lifecycle_entered
    require: the position values of types[T].origins are 0..n-1, each once
    for each origin entry O with a link:
        require: O.parent is a key of types
        require: records__T carries prop__<O.link> with references == O.parent
        prop__<O.link> and ref_index__<O.link> carry engine_written parent_link
    if types[T].capacity.form == "units":   records__T carries the capacity__
        column block, engine_written capacity, with prop__capacity__open
        exactly when types[T].capacity carries open_when
    if types[T].capacity.form == "booking": records__T carries the booking__
        column block, engine_written booking_supply
    require: types[T].collections == in this order:
        roles__bound, roles__output        when T has lifecycles
        capacity__holders                  for form units
        booking__free_list, booking__supply_modulations   for form booking
        presence__claims                   when a state of a lifecycle of T occupies
    each of those collections' membership entry carries its engine_written
        (roles, capacity, booking_supply, presence)
    require: no other column of records__T carries engine_written, and every
        column whose property name contains "__" is one of those above
    every engine_written column of records__T has the type § Engine-written
        columns gives it
    require: each engine_written prop__ column of records__T other than a
        parent link carries required exactly when § Engine-written columns
        marks it "never NULL"
    for each parent link K of T:
        require: prop__<K> carries required exactly when every entry of
            types[T].origins declares the link K
for each records table, each column C whose entry carries may_be_emptied:
    require: the table's record_kind is a key of types, C.temporal_class is
             "tracked", and C carries neither required nor engine_written
for each lifecycle L in lifecycles:
    require: L.subject is a type whose lifecycles names L
    require: L.initial_state is one of L's states
    require: L's state names are distinct
    require: deactivates_record is present on exactly L's terminal states
    require: enum_domains[L.subject]["state__<L>"] lists exactly L's state
             names, in order
    for each role R of L.roles:
        require: R.kind is a key of types or engine_kinds
for each type T with lifecycles, each c of roles__bound, roles__output:
    require: references_kinds of member__bound__kind on membership__T__c ==
             the kinds, sorted, each once, of the roles of T's lifecycles
             whose collection is c
for each entry E of engine_kinds:
    require: (E.role is null) == E.machinery
    require: no table of the kind and no column of those tables carries
             engine_written
```

The column blocks and their `engine_written` values are § Engine-written columns. With `machinery` always `false`, the `engine_kinds` clause holds every engine kind to a role. C12 is structural: it reads only the sidecar.

### C13. Temporal-class consistency

```
for each records-category prop__<name> column:
    require: history_tracked and temporal_class are both present
    require: temporal_class in {"constant", "tracked", "slice_only"}
    require: temporal_class == "tracked"     implies history_tracked == true
    require: temporal_class == "slice_only"  implies history_tracked == false
for each records-category origin, origin_number, ref_kind__<name> and
    ref_index__<name> column, and each membership join_index column:
    require: it carries neither history_tracked nor temporal_class
for each prop__<property> column with history_tracked == true (any class):
    for a sample of up to 10 records of that kind:
        require: history has a row for (kind, property) at the record's
                 own created_sim_time            # the genesis row
```

The structural clauses enforce the attribute pairing on every records `prop__` column, and its absence on `origin`, `origin_number`, `ref_kind__<name>`, `ref_index__<name>` and membership `join_index` (§ Column temporal semantics, § Dense record index). The semantic clause enforces the unconditional creation seed (§ `history`): a `history_tracked: true` column MUST have a genesis row at each record's `created_sim_time`, whatever its class — a `constant`-class tracked column holds exactly that one row. Sampling mirrors C6's regime.

C13 reads only `records__<kind>`, `history`, and the sidecar, so it applies **in full to every emit** — nothing in it is narrowed. Collection-struct properties emit membership tables rather than history rows and stay outside C13's input set (mirroring C6 and C11).

### C15. Surface consistency

```
require: base.json[surface] == "published"
require: base.json[projection] is absent
require: base.json[rule_docs] is absent
for each entry E of engine_kinds:
    require: E.machinery is false
for each column entry C of any table:
    require: C carries no hidden
```

A published emit's `surface` MUST be `"published"`, and it MUST carry no
`projection` block, no top-level `rule_docs` block, no `engine_kinds` entry
marked `machinery` and no column entry carrying `hidden`. The other
invariants of a published emit — no `firings` table, no provenance column
group — are C3 and C5; C15 checks what those do not.

### C16. Domain closure

```
if enum_domains absent: skip
for each (kind, property) in enum_domains with a records__<kind> table
    carrying prop__<property>:
    require: every non-NULL value in records__<kind>.prop__<property>
             is one of the entry's declared "value"s
```

The inverse of the registry's intent-not-observation stance: a declared
option with no live row is conformant; a live value outside the declared
list is the violation. A registry kind with no records table in the emit is
skipped, as is a registry property whose column the table does not carry. A
lifecycle's state column is a registered closed-domain column, so a state
value outside its lifecycle fails C16 and C18 both, by intent.

### C17. Reference resolution

```
for each records table R and each prop__<n> column C carrying references
    or references_kind_column:
    for each row r of R with r.prop__<n> not NULL:
        let K = C.references, or r.ref_kind__<n>
        if C is any-kind: require: K in C.references_kinds
        require: a records table with record_kind K exists
        require: exactly one of its rows has fork_path == r.fork_path and
                 record_id == r.prop__<n>, whatever its active value
        require: that row's record_index == r.ref_index__<n>
for each membership element column E carrying ids_of_kind_in:
    for each row m with m.E not NULL:
        let K = the value of E.ids_of_kind_in on m's owning row
        require: K in E.references_kinds
        require: a records table with record_kind K exists
        require: each comma-separated id in m.E is the record_id of a row
                 of records__K with fork_path == m.fork_path
for each membership member__<f>__kind column:
    require: every non-NULL value is in the column's references_kinds
```

C17 is exhaustive. It resolves against record identity, like C10: an ended
record's row satisfies it. § References states the join rule a consumer
follows.

### C18. Lifecycle state

```
for each type T, each lifecycle L in types[T].lifecycles, each row of records__T:
    require: prop__run__<L> >= 0
    require: prop__state__<L> IS NULL  exactly when  prop__run__<L> == 0
    require: prop__entered__<L> IS NULL  exactly when  prop__run__<L> == 0
    require: a non-NULL prop__state__<L> is a state name of L
for each history row with kind T, property state__<L> and a non-NULL value:
    require: the value is a state name of L
for each row of membership__T__roles__bound and membership__T__roles__output:
    require: elem__lifecycle is in types[T].lifecycles
    require: 1 <= elem__run <= the owning row's prop__run__<elem__lifecycle>
    let R = lifecycles[elem__lifecycle].roles[elem__role_name]
    require: R exists, R.collection is this table's property and
             R.kind == member__bound__kind
for each row w of records__engine__decision, and each row w of
    records__engine__waiter whose prop__lifecycle is not NULL:
    require: w.prop__lifecycle is in types[w.ref_kind__subject].lifecycles
    require: 1 <= w.prop__run <= prop__run__<w.prop__lifecycle> of the row
             w.prop__subject names on w.fork_path
for each row b of membership__engine__decision__bindings:
    let R = lifecycles[prop__lifecycle of b's decision].roles[b.elem__role_name]
    require: R exists and R.kind == b.member__bound__kind
```

C18 is exhaustive. § Lifecycle columns states what the columns hold, and
§ Type and lifecycle registries what a role declares.

### C19. Origin and links

```
for each type T and each row r of records__T:
    let O = types[T].origins[r.origin]
    require: O exists                  # origin is a key of the type's origins
    for each link column prop__<link> of T:
        require: r.prop__<link> is non-NULL  exactly when  O declares that link
    require: r.origin_number IS NULL  exactly when  O.form == "listed"
for each origin entry O of T, among the rows of one fork_path with
    origin == O's id and origin_number not NULL:
    require: no two share origin_number and, when O declares a link, the
             link value
for each engine-owned records table:
    require: origin == "engine" on every row; origin_number is not constrained
```

C19 is exhaustive. § The origin columns states what the columns hold.

### C20. Join order

```
for each membership table, within one fork_path and owning record_id:
    require: join_index runs from 0 to n-1 with no gap and no repeat
    require: joined_sim_time does not decrease as join_index rises
```

C20 is exhaustive. § Membership-category tables states the join order.

### C21. Slice bound

```
for each row, with S the slice_at of its branch:
    history:      require: sim_time <= S
    records__K:   require: created_sim_time <= S and last_mutation_sim_time <= S
                  require: deactivated_at IS NULL OR deactivated_at <= S
                  for each column with engine_written lifecycle_entered:
                      require: it IS NULL OR it <= S
    membership:   require: joined_sim_time <= S
                  require: left_sim_time IS NULL OR left_sim_time <= S
```

C21 is exhaustive. These are the columns that record an instant already
reached. A value column may name a later one (a booking's slot, a supply row's
next opening), so C21 does not read the others.

### C22. History series

```
for each series (fork_path, kind, record_id, property) of history, in sim_time order:
    require: no two rows share a sim_time
    require: each row's value differs from the value of the row before it
    require: value IS NULL on no row but the first, unless the property's
             records column carries may_be_emptied
```

C22 is exhaustive. § `history` states the series.

### C23. Record order

```
for each records__K, within one fork_path:
    require: no two rows share a record_id
    require: record_index runs from 0 to n-1 with no gap and no repeat
    require: created_sim_time does not decrease as record_index rises
```

C23 is exhaustive. Records made at one instant have the order the producer made
them in, which the emit does not otherwise show; C23 holds them to distinct
numbers only. It does not read the stored order of the rows.

### C24. Column values

```
require: no NULL in
    history:      fork_path, kind, record_id, property, sim_time
    records__K:   fork_path, record_id, created_sim_time, active,
                  last_mutation_sim_time, record_index, origin;
                  every column § Engine-written columns marks "never NULL";
                  every column whose entry carries required
    membership:   fork_path, record_id, joined_sim_time, join_index
for each history-tracked records column C that carries required, or that
        § Engine-written columns marks "never NULL":
    require: no history.value of C's property is NULL
for each records column C whose entry carries min or max:
    require: every non-NULL value of C is within them
    if C.history_tracked:
        require: every non-NULL history.value of C's property, decoded, is too
```

C24 is exhaustive. It also reads `history` because a declared bound is checked
on every write. A `history.value` that does not decode as C's type fails. A
`min` or `max` on a column whose type is not BIGINT or DOUBLE fails. NaN is
within no bound: in a DOUBLE column whose entry carries `min` or `max`, it fails.

### C25. Presentation keys

```
require: the keys of presentation_keys (none when absent) are exactly the kinds
         whose records table has a presentation_id column
for each kind K in presentation_keys, with E = its key entry:
    require: no presentation_id of records__K IS NULL
    if E.unique_within == "emit":    require: no two rows share a presentation_id
    if E.unique_within == "branch":  require: no two rows of one fork_path do
```

C25 is exhaustive. `slice_stable` relates two emits and has no check.

### C26. Holder intervals

```
for each row m of a membership__T__capacity__holders or
    membership__engine__queue__waiters table, with H the row its
    member__subject__kind and member__subject__id name:
    let end(m) = left_sim_time, or later than any instant when NULL
    if H.deactivated_at IS NOT NULL: require: end(m) <= H.deactivated_at
    let L = the text before the first ":" of m's claim: elem__claim on a
            holder, elem__on_acquired_rule on a waiter
    if L is a lifecycle of H's type:
        let r = H's latest run__<L> history row with sim_time <= joined_sim_time
        if r exists and r.value >= 1:
            let x = the earliest history row of H at or after r.sim_time that is
                a state__<L> row whose value is a terminal state of L, or
                a run__<L> row whose value is greater than r.value
            if x exists: require: end(m) <= x.sim_time
    if m is a waiters row, with claim "<L>:<S>:…", joined at j:
        let x = the earliest history row of H with sim_time > j that is a
            state__<L> row whose value is not S, or a run__<L> row
        if x exists: require: end(m) <= x.sim_time
for each records__engine__waiter row w, with H the row its ref_kind__subject
    and prop__subject name, j = w.prop__requested_at, and end(w) = the
    sim_time of w's earliest status history row whose value is not
    'waiting', or later than any instant when there is none:
    if H.deactivated_at IS NOT NULL and H.deactivated_at >= j:
        require: end(w) <= H.deactivated_at
    if w.prop__book_rule is "<L>:<S>:…":
        let x be as for a waiters row, of H after j
        if x exists: require: end(w) <= x.sim_time
```

C26 is exhaustive. The greater run number is needed because `history` keeps one
net value per instant: a lifecycle that finishes and starts again in one instant
shows no terminal state. Run values compare as integers.
The state and run clauses count only history rows strictly after the join
instant, because history rows have no order within an instant: a row at the
join instant may come before the join or after it. So a record that leaves the
state at the very instant it joined is not seen by C26, and a valid leave and
re-entry in one instant does not fail it.

A reference Python conformance check, `check_published_conformance.py`, ships in the producer's repository and runs C1 to C13 and C15 to C26 against any `(emit_dir,)` argument. It checks exactly the format described by this document. Implementations in other languages that pass the same clauses are equally conformant.

---

## Format versioning

| Field | Lives on | Bumps when |
|---|---|---|
| `base_format_version` | `base.json` | Required tables change, fixed-table column lists change, sidecar schema changes |

**Current version = 20.** This document defines v20. A version bump implies one of:
- The required-tables set changed (added/removed/renamed tables)
- A fixed-table required-column list changed
- The sidecar schema gained a new *required* top-level field
- A change to an existing field's semantics
- Any other on-disk-shape change a prior-version reader cannot handle correctly

The `branches` field is the new *required* top-level field that forced the `1 → 2` bump; `runtime` shipped under the same bump as an optional field.

The `2 → 3` bump is forced by the `membership` table category: a new table category, the removal of `prop__<name>` columns for collection-struct properties, the new required `property` sidecar field on membership entries, and the amended conformance procedure (C3/C5/C6/C7 and the new C10) are each changes a v2 reader cannot interpret correctly.

The `3 → 4` bump is forced by the `created_sim_time` lifecycle column inserted at position 3 of the fixed prefix of every `records__<kind>` table: a records-prefix column-list change that shifts `active`, `deactivated_at`, `last_mutation_sim_time`, and the entire `prop__` block down one position, plus the amended C5 (the lifecycle prefix is now four columns) — a v3 reader keying on the prior positions cannot interpret a v4 table correctly.

The `10 → 11` bump carries the `eligible` slot appended to the `queue.waiters` element struct (`elem__eligible`, nullable VARCHAR: the comma-separated server ids a queued waiter may be promoted onto; NULL = any server on its queue). A reader pairing waiter intervals to holder intervals by element position, or validating the waiters element list against v10's six fields, would misread a v11 table.

The `11 → 12` bump is forced by a grammar change to an existing column's value: `records__waiter.prop__priority_source` carries a conditions path (`actor.acuity`) where v11 stored a bare property name (`acuity`) — the sourced-priority `from:` form is one path grammar across every consumer, and a v11 reader splitting the value as a property name misreads a v12 cell. The `membership__actor__presence` table (the presence slot: one `(elem__claim, elem__priority, elem__status)` interval per claim or wait on an actor, no reference field) ships under the same bump as a new membership-category table and would alone have been version-compatible.

Adding a *new optional* column group is **not** a version bump as long as prior-version readers continue to read prior-version sidecars correctly — column presence is already self-describing.

The same rule applies to **new optional top-level sidecar fields**. Their presence is self-describing — a reader gating on `base_format_version` ignores unknown top-level fields per § Field semantics ("MAY warn but MUST NOT fail"). Adding such a field is a version-compatible extension, not a bump. A bump is required only when a prior-version reader could mis-interpret the sidecar. The schema makes this path real: its top level permits unknown fields (`additionalProperties: true`), so the new field ships as a schema *revision* within the same version — the revised schema defines the field, and a reader holding a prior revision still validates the sidecar. The registries and table entries are closed (§ Schema), so a member added to one of them is a bump.

It applies equally to a **new optional attribute on a column object** (`references`, `history_tracked`): presence is self-describing, the column object's `required` set (`["name", "type"]`) is unaffected, and a prior-version reader ignores the attribute. Adding one is a version-compatible extension, not a bump. The column object is likewise open in the schema (`additionalProperties: true`).

The emit self-description surface rides both paths at v7: `min`, `max`, `immutable`, `required`, `description`, and `unit` as optional column attributes, and `row_census` as an optional top-level field. No conformance check ranges over the contents of `immutable`, `description`, `unit` or `row_census`, so a reader that ignores them loses nothing it had.

The `4 → 5` bump is therefore **not** forced by the `temporal_class` column attribute — under the rule above that attribute alone would have been version-compatible. It is forced by the **strengthened normative guarantee** that ships with it: the creation seed became unconditional, so a consumer must be able to distinguish

- **v4** — zero `history` rows on a type-2 column *may* mean "created NULL, never changed" (the old carve-out), from
- **v5** — zero `history` rows on a type-2 column of an extant record is a **violation** (C11's new converse clause).

A v4 reader applying v4's inference to a v5 emit is not wrong-but-safe; a v5 reader applying v5's guarantee to a v4 emit will report false violations. The two readings are incompatible, which is what a bump is for.

**Absent-field semantics for v4 emits:** temporal class is *unknown*. A reader falls back to `history_tracked` inference and inherits its documented false-negative tail.

The `5 → 6` bump is forced by two new required columns on every `records__<kind>` table: `record_index` (position 7, every kind) and `ref_index__<name>` (immediately following each reference-typed property's `prop__<name>` column) — a fixed records-prefix and interleaved-block shape a v5 reader keying on the prior positions cannot interpret correctly, and C5's amended positional check. Both are identity columns (§ Dense record index): neither carries `temporal_class` nor `history_tracked`.

The `6 → 7` bump is forced by moving the `presentation_id` key claims from the column descriptor to the top-level `presentation_keys` block: v6's optional column attributes `unique_within` / `branch_stable` / `slice_stable` do not exist at v7 — an existing field's semantics changed. The block alone would have been a version-compatible optional extension, but a same-version reader looking for key claims on the column descriptor would silently conclude "no claim" for a kind whose claims moved to the block.

The `7 → 8` bump is likewise **not** forced by the `extra_data` column attribute — under the optional-attribute rule that alone would have been version-compatible. It is forced by the **cell-encoding change** that ships with it: a column whose property declares `extra_data` now stores JSON object text where a v7 producer stored the plain-`tuple` `repr()` encoding. A v7 reader applying `ast.literal_eval` to a v8 cell fails to parse; a v8 reader applying JSON to a v7 cell fails the same way. The two readings are incompatible, which is what a bump is for.

The `8 → 9` bump is forced by two changes together: `surface` becomes a new
*required* top-level field (a required-field addition always bumps), and
`enum_domains`' option arrays reshape from bare strings to value objects
(`{"value": ..., "description"?: ...}`) — an existing field's element shape
changing incompatibly, since a v8 reader iterating the array expecting
strings misreads every entry. `scenario_description` and `tables[].description`
ride the same bump as optional additions; alone, each would have been
version-compatible.

The `9 → 10` bump is forced by the `holders` element schema gaining two new
fields (`claim`, `granted_at`) interleaved between the existing fields —
`membership__resource__holders` gains the `elem__claim` (VARCHAR) and
`elem__granted_at` (BIGINT) columns and the surrounding `elem__<name>` columns
shift position, a positional-shape change a v9 reader keying on the prior
column order cannot interpret correctly.

The `12 → 13` bump is forced by a semantics change to an existing normative
rule: sequence-shaped minting declarations carry optional `start` / `gaps`
texture, and the union-safety algebra's `record_index` × `record_index` row
conditions on all four rendering parameters (`prefix`, `width`, `start`,
`gaps`) instead of `prefix` and `width` alone. A v12 reader applying the
prior identical-`prefix`-and-`width` rule to entries with differing texture
would wrongly conclude union safety — an incompatible reading, which is
what a bump is for. The `key_space` texture fields themselves (`start`
always written for digit-rendered classes, `gaps` iff declared) ride the
bump as schema additions; table row content is otherwise unchanged in
shape.

The `13 → 14` bump carries the `replication` field on every `branches` entry
(§ Branch enumeration and runtime anchor) — the schema lists it in each
entry's `required` set, so a sidecar written without it does not validate as
v14.

The `14 → 15` bump changes the kinds, the records columns and the sidecar's
registries; each change below would mislead a v14 reader:

- the records tables are the scenario's declared types and the run's engine
  kinds, each present with or without rows; each engine kind's table carries
  its `engine__` name (`records__engine__booking`, …);
- a lifecycle's state, run count and entry time are columns of the type's own
  records table (`prop__state__<L>`, `prop__run__<L>`, `prop__entered__<L>`);
  the records prefix gains `origin` and `origin_number`; supply columns sit in
  their type's `capacity__` and `booking__` blocks (§ Engine-written columns);
- an engine kind's reference to another record may be any-kind: its column
  entry carries `references_kind_column`, a `ref_kind__<name>` column sits
  beside it, and its `history.value` is `<kind>:<id>` (§ References); each
  membership table carries `join_index`;
- `history.kind` holds type and engine kind names;
- the sidecar carries the required `types`, `lifecycles` and `engine_kinds`
  registries, closed (§ Type and lifecycle registries), the table attributes
  `engine_owned` and `engine_written`, and the column attributes
  `engine_written`, `references_kind_column`, `references_kinds` and
  `ids_of_kind_in`; it carries no `record_roles`, `machinery_kinds` or
  `sub_type_columns` (the schema refuses them), no `sub_type_rows` in
  `row_census` and no partitioned `presentation_keys` entry;
- a published emit has no hidden column and no `history` row of a kind or a
  property whose column it does not carry;
- C3 to C7, C11, C13 and C15 are amended, C12 is rewritten, C14 is vacant
  and C17 to C20 are new.

The `15 → 16` bump adds the `rate_per` origin form; each change below would
mislead a v15 reader:

- the closed origin entry (§ Type and lifecycle registries) gains the form
  `rate_per` and two members, `while` and `scale_by`, present on a `rate_per`
  entry only, always; a `rate_per` entry carries `name`, `parent` and `link`;
- a `rate_per` row's `origin` is `rate_per:` and the stream (its key up to v19,
  its name from v20) and its parent link
  joins the C19 key (§ The origin columns);
- a `rate_per` arrival firing's subject is the parent whose chain fired, and a
  `rate_per` stream makes no `engine__stream` record.

The `16 → 17` bump carries the `acquired_delay` slot appended to the
`queue.waiters` element struct (`elem__acquired_delay`, BIGINT, unit
nanoseconds: the `acquired_delay` the queued seize drew when it joined the
queue, 0 when the seize declares none). A promoted waiter's holder interval
opens at the grant and its acquire follows by this delay. A reader validating
the waiters element list against v16's seven fields would misread a v17
table.

The `17 → 18` bump lets a type's capacity depend on its own lifecycle (capacity
on any record); each change below would mislead a v17 reader:

- the closed `types[T].capacity` entry (§ Type and lifecycle registries)
  gains `open_when` (`{"lifecycle", "states"}`) and `on_close`
  (`{"in_hand", "waiting"}`), present exactly for a gated `units` type;
- `queue.shared_by` is a non-empty list of property names, where v17 held one
  string;
- a gated type's records table carries `prop__capacity__open` (BOOLEAN,
  engine-written `capacity`) after `prop__capacity__retiring`, and C12 holds
  it there exactly for a gated type.

The `18 → 19` bump adds `forked_at` to every `branches[]` entry (§ Branch
enumeration and runtime anchor): the instant the branch forked from its
parent, `null` on a root branch. The branch entry is closed and the schema
lists the member in its `required` set, so a v18 sidecar does not validate
as v19 and a v19 sidecar does not validate as v18; C8 gains the clause that
`forked_at` is `null` exactly when `parent` is and never exceeds `slice_at`.

The `19 → 20` bump adds `roles` to every `lifecycles` entry (§ Type and
lifecycle registries). The entry is closed and the member required, so neither
version's sidecar validates as the other. C21 to C26 are new; C1, C3, C10, C12
and C18 gain clauses. Every rule they check was already stated, except the one
C12 gains on `required`: a parent link that every origin entry of its type
fills, and the engine-written columns that are never NULL, now carry it. An `origin`
value is built from names where it was built from keys, and a `made_by` row's is
its creating step's address (§ The origin columns), so two steps of one name in
two states no longer share one. A `types` or `lifecycles` entry no longer carries a
`key`.

A reader MUST gate on `base_format_version` and refuse to interpret an unknown version. No auto-upgrade: the conformance checker refuses another version at C1, the schema pinning the field with a `const`. An emit of an older format is not converted: its run is run again.

The format version is independent of any producer or packaging version — it evolves on its own cadence.

---

## Reading an emit

A base-layer emit is a directory holding exactly two files: `run.duckdb` and its `base.json` sidecar. The pair is self-sufficient — a consumer needs nothing else to interpret the emit.

A consumer's read path is:
1. Open `base.json` to learn what tables and columns exist.
2. Open `run.duckdb` and query.

`base.json` is the authority on per-table contents; `run.duckdb` carries the data.

---

## Related

| Document | Why |
|---|---|
| [`base-format.schema.json`](base-format.schema.json) | JSON Schema for `base.json` (machine-readable contract). |
