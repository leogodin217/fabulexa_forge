---
status: draft
---

# Corrupter grammar and declared types

Six changes that finish the corrupter and the way forge carries column types:

1. a **typo'd reference id**: a new operation, `mistype_reference`;
2. a **name for every contract rule** a defect breaks, the holder-interval guarantee included;
3. **one rule for producer-declared column types**, in every export and in the corrupt writer;
4. the corrupter's `where` takes the **predicate grammar** every export mode uses;
5. `validate`'s **C8** asks what the contract asks, so a run may erase every row;
6. the **C3 break** is tested in every export mode.

`defects.json` moves to version 4. The base format does not change.

Terms used throughout. A **marked** bundle is one `corrupt` wrote: its `base.json` carries a
top-level `forge_corruption` list, one entry per run. An **orphan** is an id that names no record.
An **orphan key** is the set of keys recorded for an orphan (`record_index`, and `presentation_id`
where the kind has one); each run writes its orphans' keys into its `forge_corruption` entry and onto
the defect in `defects.json`. A reference column renders one of three **key styles** (surfaces), chosen
per kind by the export config: `record_id` (text), `record_index` (integer) or `presentation_id` (the
producer's business key, any scalar type). A **cell site** renders a reference from its own records
row at the tape's end; every other place is a **translated site**, which looks the id up: the target's
key, then the recorded orphan key, then the id itself in a text column, then NULL with a
`reference-unrenderable` notice.

## Problem

**1. No operation can misspell a foreign key.** The commonest real reference defect is an id that looks
almost right and matches nothing: `PAT_000123` keyed as `PTA_000123`, or lower-cased, or padded with a
space. `dangle_reference` writes an obvious sentinel (`__dangling__0`), `mispoint_reference` a real but
wrong record, and every value operation refuses reference columns. There is also a side door with no
label: `mutate_cells` on `history.value` does reach a reference property's history rows. Today a `typo`
there writes an id that names no record, records no orphan key, and shows as NULL in every integer key
column:

```
mutate_cells {kind: typo} on history.value, property owner  →  'own01' becomes 'onw01'
defects.json                                                →  typo_value, no orphan_key
base at slice_at between two changes, owner_key             →  NULL + reference-unrenderable
```

**2. One broken contract guarantee is declared as "nothing broken".** The contract says no
`capacity__holders` or queue `waiters` interval outlives its holder or the lifecycle run that took it. No
conformance check reads that rule, and the corrupter's list of unchecked contract rules omits it, so a
defect that breaks it declares `none`: "legal and wrong". The other eight unchecked rules share one
label, `contract-only`, which does not say which rule broke.

**3. Producer-declared types have no single rule.** The contract lets a producer declare any DuckDB type.
Forge handles such a type five different ways. Observed on a synthetic emit with tracked `BIGINT`,
`DOUBLE`, `DATE`, `UUID`, `BOOLEAN` and `HUGEINT` properties and a `UUID` `presentation_id`:

| Where | Today |
|---|---|
| clean emit, tracked `DATE` or `UUID` property: streaming, a source window, a type-2 table projecting it | refused: `unrecognized SQL type 'DATE'` |
| clean emit, `where` on a `DATE` or `UUID` column | refused, same reason |
| clean emit, base or dimensional export to DuckDB | exit 0, but `UUID` is delivered as `VARCHAR` and `HUGEINT` as `DECIMAL(38,0)` |
| `corrupt`, any operation | the same columns are written back as `VARCHAR` / `DECIMAL(38,0)`, declared and physical |
| `corrupt`, `null_cells` on a tracked `UUID` column | refused as "a forge defect": the column, now text, enters the round-trip check C6 and fails it undeclared |
| `corrupt`, `sentinel` on a `UUID` column | raw `ArrowTypeError` |
| history value `n/a` on a tracked `BIGINT`, `DOUBLE`, `DATE`, `BOOLEAN` or `HUGEINT`: base at an earlier `slice_at` | crash: `Conversion Error` |
| history value `n/a` on a tracked `BIGINT`: a type-2 table projecting it | crash: `Conversion Error` |
| the same value in a drip window | NULL, silently |

**4. `where` in a corrupt config matches one exact value.** One feed outage over nhs's nine patient
journeys needs nine operations, each with its own draw, so it is not one outage.

**5. `validate` fails an emit with no rows.** C8 demands a row for every declared branch. The contract
constrains only the `fork_path` values present, and states that an emit with no rows anywhere is legal.
`corrupt` carries a guard that refuses to erase every row for this reason alone.

**6. The C3 break has no exporter test.** Renaming or dropping `engine__queue.prop__serves` is the one
drift that breaks C3, and no export mode is tested on it.

## Solution

```yaml
seed: 12
operations:
  # 1. a foreign key keyed with two characters swapped
  - kind: mistype_reference
    name: miskeyed_patient
    target: {table: records__engine__booking, columns: [prop__subject]}
    amount: {count: 20}
    mutation: {kind: typo}

  # 4. one outage over several journeys: one operation, one draw
  - kind: drop_events
    name: adt_feed_outage
    target:
      table: history
      where:
        kind: patient
        property: [state__ed_attendance, state__inpatient_spell, state__surgical_pathway]
    amount: {count: 500}
    placement: {kind: clustered_temporal, column: sim_time, clusters: 2, width: 86400000000000}
```

```json
{"class": "mistyped_reference", "impact": ["C17"], "rule": "miskeyed_patient",
 "location": {"kind": "cell", "table": "records__engine__booking", "column": "prop__subject", "row": {"…": "…"}},
 "orphan_key": {"kind": "patient", "record_id": "…", "record_index": 177, "presentation_id": "PTA_000018"}}
{"class": "missing_value", "impact": ["contract-only"], "contract_rules": ["interval-within-holder"], "…": "…"}
```

The typo'd id is an orphan like any other, so the rendering rules above carry it into every mode with no
change to any exporter. What is new is its **key**: the target's own key with the same kind of slip, not a
sentinel. Types get one rule with three parts: a name check, a direction (text to type may fail, type to
type may not), and a carriage that never loses a type between two DuckDB databases.

## Affected Subsystems

- **Corrupters.** One operation more (thirteen). `target.where` takes predicate values and is checked at
  load. Orphan keys are also recorded for a reference's history value that a value operation makes
  unresolvable. The contract-rule oracle gains a ninth rule, answers for every defect, and its answer is
  written by name. `defects.json` is version 4. The working set keeps every declared type. The
  total-erasure guard is removed.
- **Reader.** The type-name gate admits every DuckDB type and stays injection-proof. A typed columnar read
  carries each column with its DuckDB type. C8 loses its "every branch has a row" direction.
- **Derivations.** A `history` value becomes a typed value in one place, which also says when it could not.
- **Exporters (dimensional, base, source) and playback.** Every cast of a `history` value goes through
  that place. A new notice, `history-value-uncastable`, counts what could not be read.
- **Streaming.** Streams of a kind with a tracked `DATE`, `UUID` or other unlisted type run instead of
  refusing. Every field is text, so nothing else changes.
- **Writers.** A DuckDB export column has the type the compiled query gives it.
- **Playback seam.** A returned Arrow column whose type Arrow cannot hold names that type in its field metadata.
- **Selection spine.** The shared predicate value check gains a consumer, the corrupter, and accepts
  columns of any declared scalar type.

## What Doesn't Change

- **Clean output of every published world**, byte for byte. Their columns are `VARCHAR`, `BIGINT`,
  `DOUBLE` and `BOOLEAN` only (read from all nine sidecars), types every path below handles as today.
- The rendering of references: cell sites, the translated order, the uniqueness guard, `init`.
- `dangle_reference` and `mispoint_reference`: their populations, sentinels, donors and classes.
- The twelve existing operations' draws. A config that does not use the new forms keeps its
  `config_fingerprint`, its selected units and its `defect_id`s.
- The base format, its conformance list and the vendored contract.
- Author-chosen formats stay strict: a `date_parse` format or a `json_precision` path over a corrupted
  string fails loudly, as those elections define. The type rule covers types a *producer* declares.
- Author-written type names (`schema_drift.retype_to`, supplement columns) keep their allow-list.
- `placement: correlated`'s `value` stays one value.
- Base exports no membership table and gains no predicate.

## Semantics

### 1. `mistype_reference`

**What it selects.** One unit is one reference cell: a records reference (fixed, any-kind or
engine-written) or a membership member id. `target.columns` is required and matches reference columns
only; `amount` and `placement` behave as they do for `dangle_reference`. A cell is in the population when:

| Filter | Otherwise |
|---|---|
| its id is non-NULL | not selectable |
| its kind is known (the fixed target, the row's `ref_kind__<p>`, or the pair's `member__<f>__kind`) | not selectable |
| the target kind's records table is in the bundle | not selectable |
| its id names a live record of that kind | not selectable: there is no right answer left to misspell |

**What it writes to the id.** `mutation` is required and is one of three transforms `mutate_cells` already
defines:

| `mutation` | New id | Class |
|---|---|---|
| `{kind: typo}` | the first acceptable candidate: each exchange of two adjacent characters, positions scanned from a seeded start, then the id with its last character struck again, and again | `mistyped_reference` |
| `{kind: case, form: upper \| lower \| title \| swap}` | the id in that case | `case_drift_reference` |
| `{kind: whitespace, where: leading \| trailing}` | the id with one space added | `whitespace_pad_reference` |

A candidate is **acceptable** when it differs from the id and is absent from the kind's **held ids**: the
live records, the ids this run deleted, the pinned ids, and every orphan an earlier run recorded or this run
minted by another route (a dangle's sentinel). Meeting an orphan an earlier `mistype_reference` unit made is
fine: both cells then name the same orphan and share its key. A typo therefore never resolves by accident.
`case` and `whitespace` have one candidate each; when it is not acceptable (an all-digit id has no case) the
unit is a no-mutation unit: nothing written, no defect, not counted, its draw still spent.

**What it writes beside the id.** A records reference is one edge in two or three columns, and the operation
writes the edge: the id, and `ref_index__<p>` with the orphan's recorded index. `ref_kind__<p>` is kept. A
member pair has no index column; only the id is written. `history` is never touched, so a tracked reference's
trail keeps the right id and the round-trip check catches the cell.

**The orphan key is a slip of the target's own key.** For the first unit that makes an orphan, each key is
derived from the record the id named before:

| Key | Value |
|---|---|
| `record_index` | the target's index with two adjacent digits exchanged, else with its last digit struck again until the number is acceptable (17 → 71, or 177 when 71 is a live index); 0 takes 10, 100, … |
| `presentation_id`, text type | the same `mutation` applied to the target's key when that gives an acceptable value (`PAT_000018` → `pat_000018` under `case: lower`), else the `typo` candidates |
| `presentation_id`, any other type | the `typo` candidates of the key's text, keeping the first that DuckDB reads as the column's type. A `UUID` with two hex digits exchanged is still a `UUID`, so a UUID-keyed export shows a UUID that joins nothing |
| `presentation_id`, when no candidate is acceptable, or the target's is NULL | none recorded |

Acceptable here means: absent from the kind's live values, and from every key recorded for another orphan of
the kind, this run's and earlier runs', **compared as typed values**. Upper-casing a UUID gives the same
UUID, so it is not acceptable. One orphan `(kind, id)` has one key for the whole run, whichever unit made it
first in canonical unit order.

**Where a student sees it**, with target `patient` `PAT_000018`, index 17, 120 patients:

| Key style elected for the kind | Cell site and translated site | What it teaches |
|---|---|---|
| `record_id` | the misspelt id | the anti-join finds it; the nearest real id, or `TRIM` / `UPPER`, repairs it |
| `record_index` | 177 | an integer key has no spelling: only the orphan check finds it, and only the key or the source system repairs it |
| `presentation_id`, text | `PTA_000018` | as `record_id`, in the business key |
| `presentation_id`, other type | a legal value of that type that joins nothing | a valid format is not a valid key |
| `presentation_id`, none recorded | NULL, counted by `reference-unrenderable` | the column cannot hold it |

| Mode | Form |
|---|---|
| source | state and junction tables: the key style's value. Event log: a member id's join and leave entries; a records reference does not show there, because the log records writes and `history` was not touched |
| dimensional | the foreign key column: a dangling key, found by the standard orphan check. A type-2 table over a tracked reference gains a closing version carrying it |
| base | `prop__<p>` the key style's value, `<p>_key` the recorded index, at the tape's end; at an earlier horizon a tracked reference shows its clean trail |
| streaming | every after-image of an untracked reference; a closing `r` event for a tracked one; a member field on join and leave |
| playback | the raw id, as tier 1 shows every reference |

These are the rows `dangle_reference` already has; no mode gains a rule.

**What it declares.** The impact oracles decide, as for every operation. On a conformant source with no
earlier operation: a records reference C17, with C6 when tracked; a member id C10; a decision's or waiter's
`subject` C17 and C18.

**Later operations.** A phantom's id avoids every recorded orphan of its kind, and a phantom's index skips
any index an orphan of the kind holds, so inserting rows never repairs a typo. `null_cells`,
`mispoint_reference` and `dangle_reference` may hit a mistyped cell later and heal or replace the defect; the
earlier declaration stands, as everywhere.

### 2. A reference's history value that stops resolving

`mutate_cells` on `history.value` keeps working on reference properties. When the row's property is a
reference and the new value names no record of its kind, the run now records an orphan key for it and the
defect carries `orphan_key`:

| Row's property | New value | Result |
|---|---|---|
| a fixed reference | names a live record (`resample`, or a typo that lands on one) | no orphan; as today |
| a fixed reference | names none | orphan of the target kind; keys slipped from the record the old value named, or from that orphan's recorded keys when the old value was already an orphan |
| an any-kind reference, `<kind>:<id>` | kind part is one the column can name, id part names none | as above, for that kind |
| an any-kind reference | kind part is no such kind (`oredr:o03`) | no kind, so no key: a text column shows the value, any other column NULL with `reference-unrenderable` |
| not a reference | any | as today |

The class, locator and impact of these defects do not change. With this rule every orphan a corrupt run makes,
by any operation, has a recorded key, except where the kind itself is unreadable.

### 3. Contract rules by name

**The ninth rule.** It applies to each row of a type's `capacity__holders` table and of `engine__queue`'s
`waiters` table whose member pair names a live record of a declared type, the **holder**. Its interval ends
at `left_sim_time`, or is still open when that is NULL. The rule is broken when either holds:

| Clause | Broken when |
|---|---|
| the record | the holder has a `deactivated_at` and the interval is open or ends after it |
| the run | the interval is open or ends after the **terminal entry of its run** |

The run is the one the contract identifies: the claim column (`elem__claim` on a holder,
`elem__on_acquired_rule` on a waiter) holds a transition id `<lifecycle>:<state>:<transition>`; the run's
terminal entry is the first row of the holder's `state__<lifecycle>` series after `joined_sim_time` whose
value is a terminal state of that lifecycle. When the claim names no lifecycle of the holder's type, or no
terminal entry exists, the run clause is not evaluated.

A defect takes part in the rule when it writes the row's timing, member or claim cells, adds or removes the
row, writes or removes the holder's records row, or adds, removes or rewrites a row of that state series. So
the rule covers more than `distort_intervals`:

| Operation | Breaks it when |
|---|---|
| `distort_intervals` `overlap` | the pair's two intervals belong to different runs of one member: the first now ends inside the second run |
| `distort_intervals` `gap`, `left_before_join` | never: both end the interval no later than before |
| `null_cells` on `left_sim_time` | the interval's holder or run has ended |
| `mispoint_reference` on the member id | the new holder was deactivated before the interval ends |
| `shift_sim_time`, `mutate_cells` on the state series | a terminal entry now lies before the interval's end |

**The names.** Each rule has one name, forge's own, stated as the rule that should hold:

| Name | The contract's rule |
|---|---|
| `history-time-increases` | a series' `sim_time` strictly increases |
| `history-value-changes` | consecutive rows of a series differ in value |
| `history-within-slice` | `history` ends at `slice_at` |
| `one-row-per-record` | one records row per `(fork_path, record_id)` |
| `record-index-dense` | `record_index` runs 0..n−1 in creation order |
| `declared-value-holds` | a value satisfies its column's `required`, `min` and `max` |
| `membership-owner-exists` | a membership row's owner has a records row |
| `engine-column-holds-type` | an engine-written column keeps its contract type and is never NULL where the contract says so |
| `interval-within-holder` | a holders or waiters interval ends no later than its holder and its run |

**Where they are written.** A defect that breaks at least one carries `contract_rules`: their names, in the
table's order. A defect that breaks none has no such member. `impact` is computed exactly as before:

| Checks broken | Contract rules broken | `impact` | `contract_rules` |
|---|---|---|---|
| some | none | the codes | absent |
| some | some | the codes | the names |
| none | some | `["contract-only"]` | the names |
| none | none | `["none"]` | absent |

A grader reads `impact` first, for whether `validate` catches the defect, then `contract_rules` for what else a
careful reader of the contract could cite. When composite gives the interval guarantee a check number, the
defect declares that code in `impact`, `interval-within-holder` leaves the list, and the manifest version
moves again.

### 4. Declared types: one rule

> A column type the producer declared reaches SQL only through the one cast function. Text from `history`
> becomes that type by a cast that may fail, and a failure is NULL plus a counted notice. A value already
> stored in that type is never allowed to change type on its way to an output.

**The name check.** `is_declared_type_name` admits a string when it is made only of words, unsigned integers,
double-quoted identifiers, single-quoted strings, commas, round and square brackets and spaces; starts with a
word; has balanced brackets; and has no comma outside brackets. This admits `UUID`, `DECIMAL(18,3)`,
`TIMESTAMP WITH TIME ZONE`, `INTEGER[]`, `STRUCT(a INTEGER, "b c" VARCHAR[])` and `ENUM('a', 'it''s')`. It
refuses `BIGINT) FROM x --`, `BIGINT; …` and comments. A string that passes cannot close the cast's bracket,
so whatever it says, DuckDB's parser reads it as a type or refuses it. A refusal is `SidecarStructureError`
naming the type. There are two checks in forge, one per author of the name: this one for the producer's types,
the existing allow-list for types a config author writes.

**Text to type.** Wherever a `history` value is rendered in a column of the property's declared type, it is
read with `TRY_CAST`:

| The place holds | An unreadable value renders | Counted |
|---|---|---|
| a typed column: base at a horizon, a source state table in a window, a type-2 version, the truncated tape behind drips and shaped playback | NULL | `history-value-uncastable` |
| text: the event log's `changes`, a streamed field, a history-grain fact's `value`, tier-1 playback, an election rendered inside any of these | the text itself | no |
| a value rendering over a typed column (`decimal`, `value_map`, `timestamp`) | as the rendering treats NULL | once, for the column |

"Unreadable" means `TRY_CAST` gives NULL for a non-NULL text. A value DuckDB reads leniently (`' 7'` as 7) is
readable and renders as DuckDB reads it. Type-2 version boundaries are taken from the text, as today, so two
different unreadable values give two versions, each NULL. At the tape's end snapshots read the records cells,
so the NULL is replaced there, and a type-2 table shows the closing version that restores the cell.

**The notice.** One per output column that renders at least one such NULL, in table then column order, with
the `reference-unrenderable` notices and at the same moment, on any bundle:

```
table 'dim_team' column 'headcount': 2 reconstructed value(s) of team.headcount are not a BIGINT,
so they render NULL. The event log, a stream and a history-grain fact carry the text
```

The count is taken over the relation that reconstructs the property (the state at the horizon, or the
versions), before the table's own row selection. It runs only for a kind and property whose `history` holds an
unreadable value: one scan of `history` per compile finds them. That scan took 12 ms over security-logs'
903,617 rows (14 typed tracked properties, THP `always [madvise] never`), so a clean export pays only that.

**Type to type.** A column leaves DuckDB through Arrow and enters another DuckDB in three places: the export
writers, the corrupter, and a playback consumer that loads the Arrow tables the seam hands it. Arrow has no equal for some types: `UUID`, `JSON` and `ENUM` come back as
`VARCHAR`, `HUGEINT` as `DECIMAL(38,0)`, and `BIT` and `TIME WITH TIME ZONE` come back with different
*values*. The carriage rule:

| A column's type | Carried as | Written as |
|---|---|---|
| returns from Arrow as the same DuckDB type | itself | itself |
| does not | its DuckDB text | cast back to the type |

Forge decides by asking DuckDB, once per distinct type per process, with a typed NULL; it holds no list of
types. Nine types that Arrow loses were tried, nested ones included (`UUID[]`, `STRUCT(a UUID, b VARCHAR)`,
`MAP(VARCHAR, HUGEINT)`), and each came back with its type and values. A query with no such column runs
unchanged.

| Site | Result |
|---|---|
| a DuckDB export column | has the type the compiled query gives it: `UUID` stays `UUID` |
| an export manifest's column type | the same type |
| a CSV export column of such a type | its DuckDB text |
| an Arrow table the playback seam returns (tier-1 snapshots, shaped `state` and `window`) | a text-carried column is a string field whose metadata entry `duckdb_type` names its type. A consumer that loads it into DuckDB casts it to match forge's own export; one that ignores the entry reads text, as it reads a `UUID` today. Every other field is as today, with no entry |
| `corrupt`'s output, every column | its working declared type: the source's, or what a `schema_drift` retyped it to |
| an operation over a text-carried column | compares, orders and casts it as its declared type. A `sentinel` is cast to the type, then carried as text. Type gates read the declared type, so `typo` stays ineligible on a `UUID` |

**Author literals on typed columns.** A predicate element or a `value_map` key over a producer-typed column is
cast to that type through the same function. So `where` on a `DATE` or `UUID` column works in every mode; an
element the type cannot hold is still refused at load.

### 5. The corrupter's `where`

Each entry's value is the predicate value every export mode takes, rendered by the same function:

| Written | Selects rows whose column |
|---|---|
| `status: active` | equals it |
| `property: [state__ed_attendance, state__inpatient_spell]` | equals one of them |
| `left_sim_time: [null]` | is NULL |
| `origin: {not_in: [listed]}` | is anything else, NULL rows included; `{not_in: [listed, null]}` leaves them out |
| `status:` (nothing) | refused at parse: write `[null]` |

Entries over several keys are joined with AND. A list is one population with one draw, so `amount: {count: 500}`
over nine journeys is 500 events in all, and each defect still names its own row.

**Keys.** A key is a column of the resolved table, exact, never a pattern; a resolved table without it
contributes no unit; a key in no resolved table is refused. A key never reaches through to another row: over
`membership__bed__capacity__holders`, `prop__ward` is an absent column, not the owner's ward. `prop__state__<L>`
is an ordinary key here, and there is no `state` entry: the corrupter selects rows of the bundle as they
stand, with no horizon to read a state at.

**Checks at load**, before any row is read. Each element is cast to the column's current type and checked
against its declared domain:

| Table | Key | Domain |
|---|---|---|
| `history` | `kind` | the bundle's kinds |
| `history` | `property` | the history-tracked properties of the kinds the `kind` entry selects, or of every kind when there is none |
| `history` | `value` | the property's own, when `kind` and `property` select exactly one property; else none |
| records, membership | any | what the export modes check: enum values, `min` / `max`, origins, reference kinds, a lifecycle's states for `prop__state__<L>`; none for other columns |

| Condition | Result |
|---|---|
| an element does not cast in some resolved table that has the key | refused, naming the table |
| an element is outside the domain in every resolved table that has the key | refused, listing the declared values and the closest |
| an element is inside it in one table and outside in another | accepted: it selects nothing in the other |
| a `not_in` that covers a closed domain and `null` in every such table | refused: it selects nothing |
| a column an earlier operation of the same config can write arbitrary values into (`mutate_cells`, or `duplicate_rows` with `jitter` or `mutation`, matching that column) | cast only: the value an earlier operation wrote can still be selected |
| a column an earlier `schema_drift` renamed or retyped | checked as it stands after the drift; a renamed column has no enum domain |
| a declared value no row holds | accepted; an empty population is a no-op, as today |

A refusal is `CorruptValidationError`, its location written as
`operations[<i>].target.where.<key>`, with the same text the export modes print:

```
operations[3].target.where.property:
  'state__inpatient_spel' is not a history-tracked property of patient.
  Declared values: state__patient_intake, run__patient_intake, state__ed_attendance, …
  Did you mean 'state__inpatient_spell'?
```

### 6. C8 and the empty bundle

The contract's C8 has three clauses: exactly one branch; that branch's start agrees with its parent and lies
no later than its slice; every `fork_path` in the data is that branch's. `validate` keeps these and drops a
fourth of its own, that the branch must have a row.

| Emit | C8 |
|---|---|
| no row in any table | passes |
| a row whose `fork_path` the sidecar does not declare | fails, as today |
| two branches | fails, as today |

`corrupt` therefore no longer needs its guard. Deleting every record, every membership row and every event is
now an ordinary run: exit 0, a bundle of empty tables, one defect per removed row with the impact its oracle
finds. On the bed world and on the conformance fixture that bundle passed `validate`, and source, dimensional,
base and streaming each exported it at exit 0. It is what a truncated load looks like. A source emit with no
rows is also a legal input to `corrupt`; every operation that samples is then a no-op.

### 7. The C3 break, in every mode

C3 reads `prop__serves` only because a waiters column declares that its ids belong to the kind `prop__serves`
names. A bundle without that waiters column does not break C3 when the column drifts: on the bed world the
same drift declares `none`. The tests therefore run on the conformance fixture, where it declares C3.

| Drift of `engine__queue.prop__serves` | Every mode (source, dimensional, base, streaming, tier-1 playback, a drip) |
|---|---|
| renamed | exit 0. An output that takes all columns carries the new name. A config that names the old one gets `column-absent-from-corrupted-bundle` and loses that column only |
| dropped | exit 0. The column is absent; the same notice where a config names it |
| the same config on an unmarked copy of the bundle | refused, as any absent column is |

On that fixture `corrupt` declared C3 for both drifts and source, dimensional, base and streaming exited 0,
streaming with the notice for the column its config names. This design adds the proof, not a behaviour.

### Invariants

1. **Every orphan has a key.** On a bundle `corrupt` made, each id that names no record has a recorded orphan
   key for its kind, unless its kind cell or kind text names no declared kind.
2. **One key per orphan; none names a live row at the end of the operation that made it.** After every run each
   `ref_index__` cell that names an orphan equals its recorded `record_index`.
3. **A mistyped id never resolves** at the end of its operation, under any key style.
4. **Every broken rule is named.** A defect's `impact` and `contract_rules` together list every check and every
   listed contract rule it breaks when its operation ends.
5. **Types survive.** A declared type is equal before and after `corrupt`, except in a column a `schema_drift`
   names; a DuckDB export column has its query's type.
6. **No `history` value can crash an export through its type.**
7. **One predicate grammar**: one value type, one renderer, one value check, in exports and corrupter alike.
8. **Deterministic.** Every choice above is a function of the bundle, the config and the seed. A `mistype_reference`
   unit spends exactly one draw after the unit draw, for every mutation kind.
9. **Bounded.** `mistype_reference` issues a number of statements fixed per target kind and candidate round,
   never per unit, and holds Python objects for drawn units only.

## Configuration

| Field | Type | Required | Description |
|---|---|---|---|
| `operations[].kind` | `mistype_reference` | yes | the new operation |
| `target.columns` | list | yes | reference columns, exact or patterns |
| `amount` | `{rate}` or `{count}` | yes | as every sampling operation |
| `placement` | a placement | no | as `dangle_reference` |
| `mutation` | `{kind: typo}`, `{kind: case, form: …}` or `{kind: whitespace, where: …}` | yes | how the id is misspelt; no default |
| `target.where.<column>` | a value, a list that may name `null`, or `{not_in: …}` | no | on every operation |

## Interface Contracts

### Config models

```python
ReferenceMutationSpec: TypeAlias = Annotated[
    MutationTypo | MutationCase | MutationWhitespace, Field(discriminator="kind")
]
"""The mutation kinds a reference id takes: those that leave a recognisable id."""


class MistypeReference(StrictBaseModel):
    """Referential dirt: rewrite sampled reference ids to almost-right ids that name no record."""

    kind: Literal["mistype_reference"]
    name: str | None = None
    target: Target
    amount: Amount
    placement: Placement | None = None
    mutation: ReferenceMutationSpec


class Target(StrictBaseModel):
    """Unchanged but for `where`."""

    where: dict[str, PredicateValue] | None = None
```

### Manifest

```python
class ContractRule(StrEnum):
    """Forge's names for the contract rules no conformance check reads (§ 3), in table order."""


class DefectRecord(StrictBaseModel):
    """As version 3, plus:"""

    contract_rules: tuple[ContractRule, ...] | None = None
    """The contract rules this defect breaks, in ContractRule order, without repeats; None, and then
    omitted from the JSON, when it breaks none. Not part of defect_id, canonical order or counts."""
```

`DEFECT_MANIFEST_VERSION` is 4. `orphan_key`'s contract widens from two classes to one sentence: it is
present on every defect that orphans an id.

### Functions

```python
def is_declared_type_name(sql_type: str) -> bool:
    """
    Whether a producer-declared type string can be spliced into a cast.

    Args:
        sql_type: The type string from the sidecar or from DuckDB's catalog.

    Returns:
        True when the string is a word followed by words, integers, quoted names, quoted strings,
        commas and balanced brackets only, with no comma outside brackets.
    """


def read_history_value(text_expr: str, sql_type: str) -> HistoryValue:
    """
    A reconstructed `history` value in its property's declared type.

    The one place `history` text becomes a typed value: base, source state, type-2 versions, the truncated
    tape and the tape's-end comparison all read through it.

    Args:
        text_expr: SQL of the reconstructed text (VARCHAR); an any-kind reference's id part.
        sql_type: The property column's declared type.

    Returns:
        HistoryValue(expr, unreadable): the TRY_CAST, and a predicate true where the text is non-NULL and
        the cast is NULL (the literal FALSE under a VARCHAR type).

    Raises:
        SidecarStructureError: `sql_type` fails is_declared_type_name.
    """


def unreadable_properties(emit: Emit, fork_path: str) -> frozenset[tuple[str, str]]:
    """
    The (kind, property) pairs whose `history` holds a value their declared type cannot read.

    Args:
        emit: The open emit.
        fork_path: The sole branch.

    Returns:
        The pairs; empty on a conformant emit of the recommended types. One scan of `history`, none when
        no tracked property has a non-VARCHAR type.

    Raises:
        SidecarStructureError: A tracked column's type fails is_declared_type_name.
        RunDatabaseError: The scan fails.
    """


class Emit:
    def query_typed(self, sql: str, parameters: tuple[object, ...]) -> CarriedTable:
        """
        Run a SELECT and carry its result with each column's DuckDB type.

        Args:
            sql: A read-only SELECT.
            parameters: Positional bind parameters.

        Returns:
            CarriedTable(data, types): the Arrow table in result order, columns Arrow cannot type carried as
            DuckDB text, and each column's (name, DuckDB type) in order. `restoring_select(relation)` on it
            gives the SELECT that yields the original types from `data` registered under that name.

        Raises:
            RunDatabaseError: The statement fails.
            SidecarStructureError: A text-carried column's type fails is_declared_type_name.
        """


def slip_orphan_key(
    state: CorruptState,
    kind: str,
    orphans: Sequence[MistypedId],
    earlier: Mapping[tuple[str, str], OrphanKey],
) -> tuple[OrphanKey, ...]:
    """
    Record the key of each id an operation made unresolvable by changing its text (§ 1, § 2).

    Args:
        state: The working set at the operation's start; `state.minted_orphans` gains each new key.
        kind: The target kind.
        orphans: Per orphan, in canonical unit order: its new id, the id it replaced, the mutation and the
            unit's seed.
        earlier: The source sidecar's recorded orphan keys.

    Returns:
        One OrphanKey per entry, in order; entries naming one id share one key.

    Raises:
        CorruptError: A replaced id names neither a live record nor a recorded orphan (an engine fault).
    """


def contract_rules_broken(scope: ResolutionScope) -> Mapping[int, tuple[ContractRule, ...]]:
    """
    Every contract rule each draft of one operation breaks.

    Args:
        scope: The operation's resolution scope.

    Returns:
        Draft index to rule names in ContractRule order; a draft that breaks none is absent. A fixed number
        of statements per touched table and rule, whatever the draft count.
    """
```

## Validation Rules

### Parse time

| Condition | Result |
|---|---|
| `mistype_reference` without `target.columns` or without `mutation` | `ConfigError` |
| `mutation` of any other kind | `ConfigError` naming the three |
| a `where` value that is a bare `null`, empty, repeats an element or nests `not_in` | `ConfigError`, at the entry |

### Against the bundle

| Rule | Checks | Message |
|---|---|---|
| `ReferenceColumns` | every `columns` entry of `mistype_reference` matches a reference column | `operation[<i>]: columns entry '<c>' matches no eligible column in any resolved table` |
| `WhereValuesHold` | § 5's casts and domains | the shared value-check text under `operations[<i>].target.where.<key>` |
| value operations refuse references | as today; the hint gains the new operation | `… a value operation never rewrites a reference id (dangle_reference, mispoint_reference or mistype_reference breaks a reference, null_cells removes one)` |
| total erasure | removed | — |

## Decisions

1. **A new operation, `mistype_reference`.** *Lost:* a mode of `dangle_reference` (its promise is a sentinel
   that is absent by construction; here absence is searched for, and the key is slipped, not minted); opening
   `mutate_cells` to references (it writes one cell, an edge is two or three, and eight of its eleven kinds
   would be wrong on an id). The name follows its two siblings. *Would change it:* nothing foreseen.
2. **Three mutations: typo, case, whitespace.** They are the three dirts whose repair differs: nearest match,
   normalise, trim. *Lost:* typo alone (the two cheapest real defects stay unteachable); `truncate` (no lesson
   the typo lacks; one union member if asked); an id from another kind (a fixed reference would just dangle).
3. **One class per mutation.** The class is what a grader filters on, and the repair depends on it.
   `mutate_cells` set the precedent. *Lost:* one class, which would send the grader to the config.
4. **The orphan key is a slip of the target's key, not a negative sentinel.** In an integer-keyed warehouse a
   mistyped key is a plausible number; `-1` would make it a dangle, found by eye. *Lost:* keeping the old
   index (the integer join still finds the right record, so the defect is invisible in integer-keyed modes);
   a typo that may land on a live index (the edge would name two different records). *Would change it:* a wish
   for typos that resolve wrongly, which is what `mispoint_reference` is for.
5. **Only resolving references are mistyped.** Misspelling a sentinel teaches nothing and has no key to slip.
6. **`mutate_cells` keeps reaching reference history values and records their orphans.** *Lost:* refusing those
   rows (removes an ability); leaving them (a declared defect shows as an unexplained NULL).
7. **The manifest does not record the id that was replaced.** No defect records a before-value; the clean
   bundle has it at the defect's locator. *Would change it:* a grader that must work without the clean bundle.
8. **Contract rules are named in their own member, all nine of them.** *Lost:* a forge name inside `impact`
   (breaks "codes or exactly one sentinel" and mixes two vocabularies); naming only the interval rule (a reader
   would ask which rule every other `contract-only` breaks, and the answer already exists inside forge).
9. **Rules are evaluated for every defect, not only those no check catches.** An interval defect that also
   trips a check would otherwise leave the guarantee undeclared.
10. **The interval rule reads the run from the claim column.** *Lost:* the record clause alone (`overlap` breaks
    only the run clause); any lifecycle's terminal entry (wrong for a holder that runs several). The clause was
    run over clean nhs: 15,895 intervals, none breaks it.
11. **An unreadable value is NULL with a notice in a typed column, and itself in text.** This is what the
    reference rule already does, so a reader learns one rule. *Lost:* widening the column to text (a clean and a
    corrupted export would differ in schema); refusing (exports nothing); silence (today's drips: a NULL nobody
    can explain).
12. **The name check is structural, not a list of types and not the present word pattern.** The word pattern would
    refuse `INTEGER[]` and `STRUCT(…)`, which base exports today, so applying it everywhere would remove an
    ability. *Lost:* asking DuckDB to parse the name (that is itself the splice).
13. **Types Arrow loses travel as text.** *Lost:* DuckDB's lossless Arrow setting. It was tried: it turns every
    `BOOLEAN` into an extension type the operations cannot write back to, so `duplicate_rows` and `insert_rows`
    fail on the ordinary spanning fixture, and it still loses `ENUM`. *Would change it:* moving the working set into DuckDB.
14. **The export writers follow the same rule.** Fixing only the corrupter would leave a corrupted bundle typed
    better than its own export.
15. **`where` takes lists and `not_in`, no name patterns.** Nine names are explicit and each is checked; a pattern
    would be a second grammar for one key and hides a misspelling. *Would change it:* a world where the list
    outgrows a screen.
16. **No `state` entry in `target`.** In the exports `state` exists to fix *when* a state is read. Rows of a
    bundle have one state. Refusing `prop__state__<L>` as a key would remove an ability for symmetry alone.
17. **Keys stay on the resolved table's own row.** Reading a membership table's owner would silently widen
    `record_kind` configs that work today.
18. **Domains bind until an operation of the same config writes the column.** *Lost:* always (an author could not
    select what the previous operation wrote); never (typos stay silent no-ops).
19. **The erasure guard goes, with no softer replacement.** Its only reason was the extra C8 clause. *Lost:* keeping
    it as a warning: an author who asks for `rate: 1.0` everywhere has said what they want.
20. **The playback seam names a lost type in field metadata.** Its consumer loads the Arrow itself and compares the
    result with forge's DuckDB export, so the two must be able to agree. *Lost:* handing out DuckDB's extension types
    (the Decision 13 problem, moved to the consumer); saying nothing (the comparison fails on the first world that
    declares a `UUID`).
21. **nhs's packaged corrupt config moves its outage to all nine journeys.** That outage is the lesson the grammar
    was asked for. Its counts are re-measured when it changes.

## Evidence

All behaviour above was spiked on synthetic fixture emits built with forge's own builder. Two read-only probes
ran once each on real emits (composite `4a284c048`) under the exclusive gate, after the same command on a
synthetic one; THP was `always [madvise] never` for both.

| Question | Result |
|---|---|
| Does a slipped key need exporter changes? | No. A prototype over `VARCHAR`, `BIGINT` and `UUID` presentation keys: `corrupt` passed its self-check declaring C6 and C17; source, base and dimensional rendered the id, the index and the slipped key under the three key styles |
| What does a typo on a reference's history value do today? | No orphan key; NULL and `reference-unrenderable` in integer columns |
| Where does an unreadable value crash? | Base at a horizon, for each of the five typed properties tried, and a type-2 table over the `BIGINT` one (the fixture's other properties stop earlier, at the `DATE` refusal). Never base at the tape's end or a history-grain fact. A source window renders NULL with no notice |
| Does text carriage hold through `corrupt`? | Ten runs over typed columns (null, three sentinels, resample, duplicate, delete, insert, dangle, history typo): every declared type kept. On the spanning fixture `base.json` and `defects.json` are byte-identical with and without it |
| Is the interval rule silent on clean data? | nhs: 12,979 + 2,864 holders and 52 waiters, 0 broken; peak 120 MB. No pair in nhs is eligible for `overlap`, so `distort_intervals` breaks the rule there for no row; opening or mis-pointing an interval does |
| What does finding unreadable values cost? | security-logs: 12 ms in one scan of 903,617 rows; peak 87 MB |
| Is an empty bundle exportable? | With C8 as the contract states it and no guard: `validate` passes, and source, dimensional, base and streaming exit 0, on both fixtures |
| Which fixture shows the C3 break? | The conformance fixture (C3). The bed world declares `none` |

Not yet run: tier-1 playback and drips over the mistyped id, streaming's closing `r` for it, and any full suite.
The sprints below own them.

**What the real-emit kit must learn.** It checks every declared defect in every mode on nhs and security-logs:

- `defects.json` version 4, and that `contract_rules` is present exactly when § 3 says;
- the visible form of the three new classes: `dangling_reference`'s places, with the slipped key;
- orphan keys on `mutate_cells` defects over reference history rows;
- NULL as the visible form of an unreadable `history` value in a typed column, with its notice;
- its every-operation config: 13 of 13 operations, one list-valued `where`, one `not_in`.

Each addition comes with a mutant its self-test kills.

## Sprint cut

Estimates follow the three selection-grammar sprints (1 h, 4.2 h and 5.5 h measured) and 4.3–5.2 min per phase
gate. Each sprint ends with a cleanup phase of 15–20 %.

| Sprint | Phases | Claims | Estimate | Heavy runs at its end |
|---|---|---|---|---|
| **A. Declared types** | name check and literals; `history` reads and the notice, all sites; typed carriage in writers; carriage in `corrupt`; cleanup | 1–14 | 4.5 h | the published-world compare (22 runs, about 3 min): it claims clean output unchanged, peaks included; one `corrupt` of security-logs |
| **B. Corrupter grammar** | C8, the guard and the C3 tests; `where`; contract rules and manifest version 4; nhs example and a recipe; cleanup | 15–26 | 4 h | security-logs every-operation `corrupt` against its 120 s bound, since the rule oracle now reads every defect; nhs packaged `corrupt` for the new outage counts |
| **C. Typo'd references** | the operation and its key; reference history values and phantom avoidance; every mode's rendering tests; recipe, every-operation tool and kit; cleanup | 27–38 | 5 h | the real-emit kit on nhs and security-logs, every-operation and packaged runs, clean half and determinism (about 45 gated steps per world) |

Order: A first, because C's slipped keys rely on its carriage for typed presentation keys. B and C both touch
the manifest; B moves the version with the full version-4 contract, so C adds classes only. A and B both touch
the corrupt engine, in separate places (how it reads the source, and the guard it drops), so run them one after
the other.

**Predicted moves.** Clean exports and the seam's tables: none on a published world. Corrupted bundles: `defects.json` in every corrupted golden moves by
version, and by `contract_rules` where § 3 gives one; `base.json` and `run.duckdb` of existing configs do not
move unless the config mutates a reference's history value (its `orphan_keys`). Exports of such a bundle change
NULL to the recorded key.

## Claims

Declared types (sprint A)

1. The name check admits every type string DuckDB prints for the types in § 4 and refuses each injection string
   listed there.
2. No SQL splices a producer-declared type except through the one cast function.
3. On a clean emit with tracked `DATE` and `UUID` properties, streaming, a source window, a drip and a type-2
   table export at exit 0 with the right values and no reconciliation event or closing version.
4. A `where` on a `DATE` and on a `UUID` column selects the right rows in every mode; an element the type cannot
   hold is refused at load.
5. An unreadable `history` value never fails an export, in any mode, for each of `BIGINT`, `DOUBLE`, `DATE`,
   `UUID`, `BOOLEAN` and `HUGEINT`.
6. It renders NULL in base at a horizon, a source window, a type-2 version and a drip window, and its own text in
   the event log, a stream, a history-grain fact and tier-1 playback.
7. `history-value-uncastable` fires once per such column with the right count, in table then column order, and
   never on a conformant emit.
8. A type-2 table over such a property shows the NULL version and the closing version that restores the cell.
9. A drip over such a bundle drains to its one-shot export.
10. A DuckDB export keeps `UUID`, `HUGEINT`, `BIT`, `TIME WITH TIME ZONE`, `JSON` and `ENUM` columns' types and
    values; its manifest names the same types; row order is unchanged. A shaped `state` loaded into DuckDB with each
    `duckdb_type` entry applied equals that export, and no field carries the entry on a published world.
11. `corrupt` writes every column in its source type, declared and physical, for each operation kind over typed
    columns, and passes its self-check.
12. A `sentinel` over a `UUID` and a `HUGEINT` column writes the value; an unrepresentable one is refused by name.
13. On the published worlds every clean export is byte-identical and no peak passes 4 GiB, THP recorded.
14. A corrupt run over a bundle without Arrow-lossy types writes byte-identical `base.json` and `defects.json`.

Corrupter grammar (sprint B)

15. A zero-row emit passes every check; a row with an undeclared `fork_path` and a second branch still fail C8.
16. A run that erases every row exits 0, declares one defect per removed row, and its bundle exports in every mode.
17. Renaming and dropping `prop__serves` on the conformance fixture declares C3 and exports at exit 0 in source,
    dimensional, base, streaming, tier-1 playback and a drip, with the absent-column notice where a config names it.
18. The same configs refuse on an unmarked copy of that bundle.
19. Each predicate form selects in `corrupt` exactly the rows it selects in an export over the same column.
20. One operation listing several properties draws once over their union, and each defect names its own row.
21. A misspelt `kind`, `property`, enum value or state is refused at load with the closest declared value.
22. A value an earlier operation of the config wrote can be selected; an out-of-domain value on an untouched column
    cannot.
23. A config that uses only single values keeps its fingerprint, its selected units and its `defect_id`s.
24. `contract_rules` is present exactly on defects that break a listed rule, beside codes too, as an independent
    test-side checker finds; `impact` is unchanged for every existing configuration.
25. `interval-within-holder` is declared for an `overlap` across two runs, for an opened interval whose run or
    holder ended and for a mis-pointed member; not for `gap` or `left_before_join`, nor on a clean emit.
26. `defects.json` is version 4 and its published schema matches its models; corrupting security-logs with every
    operation stays within 120 s.

Typo'd references (sprint C)

27. Every mistyped id differs from the original and names no record, deleted id, pin or other orphan.
28. `ref_index__<p>` equals the recorded index, which is no live index; `ref_kind__<p>` and `history` are untouched.
29. `case` and `whitespace` keep the id recognisable: it equals the original once both are case-folded, or trimmed.
30. A text presentation key takes the same mutation; an integer, `UUID` or `DATE` key is a legal value of its type
    that no record holds; where none exists, none is recorded.
31. Two cells that reach one orphan id share one key, in `base.json` and `defects.json` alike.
32. A records reference declares C17, with C6 when tracked; a member id declares C10.
33. Under each key style each mode renders what § 1's tables say, cell sites and translated sites agreeing on the
    key.
34. A tracked mistyped reference closes with an `r` event in streams and tier-1 playback and a closing version in a
    type-2 table.
35. A mutated reference history value that names no record carries `orphan_key` and renders that key in integer and
    presentation columns at every horizon; one that names a live record carries none.
36. A phantom inserted later takes neither a recorded orphan's id nor its index.
37. Two runs of one config are byte-identical, notices included.
38. On nhs and security-logs the kit finds every declared defect in every mode or under a named scope limit, and
    nothing on the clean bundles; no peak passes 4 GiB, THP recorded.
