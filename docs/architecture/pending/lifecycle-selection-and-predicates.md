---
status: draft
---

# Lifecycle selection and predicates

One selection grammar for every export mode. A declared output unit (a source table, a
source events source, a stream, a dimensional table) selects its rows with one `where`
mapping and, on a unit over records, one `state` mapping that names a lifecycle and the
states it admits. Every predicate value takes one grammar: a value, a list of values
that may name `null` (`[null]` selects NULL), or the complement `{not_in: …}`. Every value an emit declares a domain for is
checked against that declaration, and a value outside it is refused in every mode. On
top of that grammar the design adds two things the format-15 port removed: several
output tables (or topics) cut from one record type by lifecycle state, in source,
streaming and playback; and one dimensional fact over several lifecycles of one type,
which restores nhs's single `fact_pathway_state`. It also fixes a wrong result on clean
emits: a dimensional `via: membership` foreign key repeats a fact row when its owner holds
one member in several membership rows. Last, and at low priority, a dimensional foreign
key can now be read from a history row's value, so a tracked reference's past values
join their dimension.

Vocabulary used throughout (repo-local terms first glossed here):

- **unit**: one declared output a mode renders — a source `tables` entry (a *state* table
  over records or a *junction* table over a membership table), a source `events.sources`
  entry, a streaming `streams` entry (a *kind stream* or a *membership stream*), or a
  dimensional `tables` entry.
- **subject kind**: the records kind a unit's selection reads — the unit's kind, or the
  owner kind of a unit over a membership table.
- **table render / event render**: a unit that renders rows as of one instant (a source
  state or junction table, a dimensional table) versus one that renders a sequence of
  change events (a stream, a source events source).
- **horizon**: the instant a table render presents — the tape's end for a one-shot
  export, a window's cutoff under the incremental driver, T under playback's `state(T)`.
- **the fold**: the shared row-state-events derivation that turns a kind's records and
  `history` rows into `c` / `u` / `d` events with after-images; streams and the source
  event log both read it.
- **S1, S2, S3, S4, S10**: rulings on forge's decision sheet for design-sized findings —
  S1 the state split and the lifecycle union, S2 `join_index` in source and streaming, S3
  the predicate refusal and NULL / negation, S4 the corrupter grammar (designed after this),
  S10 the history-value foreign key.
- **creation-constant**: a column whose value is fixed when the record is created
  (`temporal_class: constant` properties, `origin`, `origin_number`, the kind column of a
  constant any-kind reference).

---

## Problem

Six findings, one root: forge's row selection is a set of per-mode rules that grew apart,
and none of them knows what a lifecycle is.

**1. A record type cannot be split by lifecycle state outside dimensional.** Source and
streaming refuse a `where` key on any column that is not creation-constant. A lifecycle's
state column `prop__state__<L>` is always tracked, so this is refused:

```yaml
# source.yaml — refused today: SourceWhereNotConstant
tables:
  - {name: patients_in_ed, kind: patient, where: {prop__state__ed_attendance: [arrived, triaged]}}
  - {name: patients_admitted, kind: patient, where: {prop__state__inpatient_spell: specialty_care}}
```

The refusal is deliberate: a tracked column's value differs between the horizon and the
tape's end, and in a stream it differs at every event, so "which rows match" has no single
answer until someone says which instant the predicate reads. Nobody has said, so an author
cannot cut `patient` into the operational tables or topics a real hospital system keeps.
Dimensional can filter a records-grain table on `prop__state__<L>`, but it reads the column
as one more tracked value and checks nothing against the lifecycle registry.

**2. A dimensional table follows one lifecycle.** A `history_interval` grain reads one
property, so nhs's patients, who run nine pathway lifecycles, ship nine
`fact_<lifecycle>_state` tables where format 12 shipped one `fact_pathway_state`.
complex_queries names `fact_pathway_state` 94 times; a student comparing pathways writes a
nine-way `UNION ALL`. The nine tables also lack the lifecycle's run (its episode number),
so a journey row cannot be joined to the decisions of the same episode.

**3. A source junction cannot be split by role.** A source junction's `where` reads only
the owner's columns, so one trip-binding collection cannot become a driver-assignment table
and a rider table. Dimensional's membership `where` reads element fields; source's and
streaming's do not.

**4. Predicates have no NULL and no negation, and a typo selects nothing.** No mode can say
"state is NULL" (the lifecycle never started) or "every state except discharged". A value
outside a column's declared domain draws a `predicate-value-outside-domain` notice and the
table ships empty:

```yaml
filter: {prop__decision_type: ed_arival}   # typo: a notice, an empty table, exit 0
```

**5. A `via: membership` foreign key duplicates fact rows on clean emits.** An owner can
hold one member in several membership rows (it left and rejoined, or the collection held
two identical elements at once; the contract allows both). The membership edge yields one
row per membership row, so the fact row is repeated once per row, every copy carrying the
same foreign-key value. That breaks the fact's grain on a conformant emit.

**6. A tracked reference's past values cannot join their dimension.** A history row of a
tracked reference holds the target's `record_id` (or `<kind>:<id>` for an any-kind
reference); a dimension is keyed on its elected surface (`record_index`, a domain key).
ride-sharing-marketplace ships no driver-zone-over-time fact because `from: value` yields an
engine id no dimension carries.

---

## Solution

One selection grammar, read by every mode, with two parts:

- **`where`** — value predicates keyed by column name. The key's spelling says which side
  of the unit it reads: a records column of the subject kind (`prop__<p>`, `origin`,
  `origin_number`, `ref_kind__<p>`), or a column of the membership row on a membership unit
  (`elem__<f>`, `member__<f>__kind`, `member__<f>__id`), or, on a dimensional history or
  journey grain, a column of that grain's own row. Dimensional's `filter` (records grain)
  and `value` (history_point) are renamed `where`, so the word is the same on every unit of
  every mode.
- **`state`** — the lifecycle selector, on every unit over records. Keyed by lifecycle
  name, valued by a predicate over that lifecycle's states. It is checked against the
  sidecar's lifecycle registry: the lifecycle must be one the subject kind runs, every
  value one of its states. Its reading is fixed: **a unit holds a record while the record's
  state is admitted** — at the horizon for a table render; at each event's instant for an
  event render, where entering the admitted states is the record's `c` on that unit and
  leaving them is its `d`. So a stream split by state, materialized up to T, holds exactly
  the live rows of the same split's source table at T.

Every predicate value has one grammar — `v`, `[a, b]`, a list containing `null` (`[null]`,
`[a, null]`), or `{not_in: <any of those>}` — where `not_in` is the exact complement: it selects every row
the inner value does not, NULL rows included unless `null` is in the inner value. Every
value of a column with a declared domain (an `enum_domains` list, a lifecycle's states, an
origin id list, a reference's `references_kinds`, a numeric `min` / `max`) is checked
against it at load, and a value outside it is refused (`PredicateValueOutsideDomain`) in
every mode.

Dimensional gains a **`journey` grain**: one row per interval of constant (state, run) of
one record in one of several named lifecycles, with the lifecycle and the run as columns.
nhs's `fact_pathway_state` is one table again. A dimensional foreign key gains
**`via: value`**: on a history grain over a reference property, the row's value is the
reference the edge resolves. The membership edge yields one row per (owner, member), so an
owner holding one member in several rows no longer repeats the fact row.

```yaml
# source.yaml — one record type, three operational tables, one audit stream per table
tables:
  - {name: ed_patients,       kind: patient, state: {ed_attendance: [arrived, triaged, assessed, diagnosed]}}
  - {name: inpatients,        kind: patient, state: {inpatient_spell: {not_in: [inpatient_discharged, deceased, null]}}}
  - {name: trip_drivers,      membership: {kind: trip, property: roles__bound}, where: {elem__role_name: driver}}

# stream.yaml — the same split as topics; a move is a d on one topic and a c on the other
streams:
  - {name: ed_patients, kind: patient, state: {ed_attendance: [arrived, triaged, assessed, diagnosed]}}

# dimensional.yaml — one journey fact over nine lifecycles
- name: fact_pathway_state
  role: fact
  source: {grain: journey, kind: patient, lifecycles: [patient_intake, ed_attendance, inpatient_spell,
           outpatient_pathway, diagnostic_request, cancer_pathway, surgical_pathway,
           post_discharge_followup, fft_survey]}
  key: [patient_id, pathway_type, episode_number, entered_sim_time]
  columns:
    - {name: patient_id, fk: {to: dim_patient, via: reference}}
    - {name: pathway_type, from: lifecycle}
    - {name: episode_number, from: run}
    - {name: state, from: state}
    - {name: entered_sim_time, from: sim_time}
    - {name: entered_at, derived: {timestamp: {source: sim_time}}}
    - {name: exited_at, derived: {timestamp: {source: lead_sim_time}}}
```

```
                 ┌──────────── one grammar (config) ─────────────┐
 unit ── where:  {column: PredicateValue}   key spelling = side    │
      └─ state:  {lifecycle: PredicateValue over its states}      │
                 └──────────────────────────┬──────────────────────┘
        load: key gates (per mode) · domain check (shared) · registry check (shared)
                                            │
            ┌───────────────────────────────┼────────────────────────────────┐
     table renders                    event renders                     dimensional
  (source state/junction,        (stream, source events source)    records: state at horizon
   dimensional records)          state-selection intervals ×        journey grain: (state, run)
  selected at the horizon        the fold → c on enter, d on exit   intervals over N lifecycles
```

---

## Affected Subsystems

- **Config grammar.** `PredicateValue` grows null list elements (`[null]`, `[a, null]`) and the
  `{not_in: …}` form. Every unit over records gains an optional `state` mapping. The
  dimensional `SourceDecl` renames `filter` and `value` to `where` and admits `where` on
  every grain, keyed by the grain's own row columns; it gains the `journey` grain and its
  `lifecycles` field. `FkClause.via` gains `value`. Source and streaming membership units'
  `where` admits element and member columns.
- **Rendering authority.** The one function that renders a config predicate renders the new
  forms: `IS NULL`, a list with `null`, and the complement. It still takes a column, a value
  and a type, and no sidecar.
- **Selection spine and the shared value checks.** The declared-domain resolver covers the
  new column kinds (lifecycle states, `member__<f>__kind`, a roles collection's
  `elem__lifecycle`, numeric `min` / `max`). The outside-domain notice becomes an error; the
  value checks (domain, castability) are shared and raise one error each, named the same in
  every mode. The spine composes element-column entries on membership units beside the
  owner lookup.
- **Derivations.** A new state-selection derivation turns a lifecycle's `history` series
  into per-record **selection intervals** (the spans during which a record's state is
  admitted), at a horizon or over the whole tape. The row-state-events fold gains a
  selection-aware entry point that classifies each event against those intervals. The
  versioned-intervals derivation is composed over each lifecycle's (state, run) pair for the
  journey grain. The membership-edge derivation yields one row per (owner, member).
- **Source exporter.** State and junction tables, and events sources over records, accept
  `state`. The event log renders entering as `create` and leaving as `destroy`. The
  events-source disjointness gate decides `state` entries too. Junction and membership
  events sources accept element-column keys.
- **Streaming exporter.** Kind streams accept `state` with enter/exit events; membership
  streams accept element-column keys. Stream playback (the bounded, seekable stream head)
  inherits both; its seek snapshot at T holds the records selected at T.
- **Dimensional exporter.** Records grain: `state` at the horizon; `prop__state__<L>` is no
  longer a `where` key. New journey grain. `via: value` foreign keys. The membership grain's
  `where` admits the owner's creation-constant columns. `init` proposes one journey fact per
  type over all its lifecycles instead of one per lifecycle.
- **Playback.** Tier 1 (atom selections) is unchanged. Tier 2 (shaped `window` / `state`)
  and stream playback bind a config and inherit the grammar with no seam-side handling.
- **Published examples.** Every dimensional config's `filter:` / `value:` becomes `where:`.
  nhs's nine journey facts become one `fact_pathway_state`. The fan-out fix moves no
  published row: no published records-grain edge reads an owner holding one member twice
  (§ 9 counted zero).
- **The export manifest's config echo.** The manifest of a dimensional, source or base
  export (one-shot or windowed) carries the validated config as `config` (a full dump of
  the config models, `null` fields included); a stream writes no manifest. The model
  changes show there on every dimensional and source export, whatever the config uses: a
  dimensional table's `source` loses its `filter` and `value` keys and gains `state` and
  `lifecycles`; every source `tables` and `events.sources` entry gains `state` (junction
  and membership entries too: one model serves both forms, and a membership form refuses a
  set `state`); a predicate value written `{not_in: …}` dumps as that mapping. A base
  export's echo does not move (its config carries no unit). Nothing else in a manifest
  changes for a config that uses no new form.

---

## What Doesn't Change

- **Base mode** takes no row predicate (its contract is every records kind, one flat
  table).
- **The corrupter's selector.** `Target.where` stays exact-match. S4 designs the corrupter
  grammar and may adopt this one (§ What S4 can reuse); nothing here changes `corrupt`.
- **Playback tier 1.** Atoms remain table identity; splitting a kind is a shape's job.
- **Conjunction only.** Entries over distinct keys are AND-joined; there is no disjunction
  across keys and no nesting beyond `not_in`.
- **A generic tracked `where` stays refused in source and streaming.** Only a lifecycle's
  state gets the time-varying reading, through `state`. A tracked author enum (`status`)
  cannot split a stream (Decision 6 says what would change that).
- **The key gates.** A source or streaming `where` key over the subject's records still
  names a creation-constant column; the owner side of a membership unit, in every mode, too.
  Dimensional's records grain still accepts any non-`slice_only` records column except a
  lifecycle state column.
- **Distinct-member fan-out.** A `via: membership` foreign key whose `where` admits several
  different members still repeats the fact row once per member — the author's narrowing, as
  today. Only repeats of one member collapse.
- **`history_interval` over `state__<L>`** stays a legal grain (a generic tracked-property
  interval). It is not the journey grain and does not split runs.
- **Delivery classes** under the incremental driver: a state table is a snapshot, an event
  log appends, a dimensional records table filtered on a time-varying column is a snapshot.
  A `state` selector makes no new class.
- **Determinism, the one rendering authority, the elected-key surfaces, `seq` and `id`
  numbering rules, the anchor and every render election.**
- **Clean output with no named cause.** A config that uses none of the new forms, no
  `via: membership` edge over a repeated member, and no renamed field exports byte-identical
  data tables, event logs, streams, readmes and dictionaries. The renames change config
  text, not data. The one named cause that touches every dimensional and source export is
  the manifest's `config` echo (§ Affected Subsystems): the compare expects exactly those
  keys to move, in every dimensional and source manifest, and nothing else.

---
## Semantics

### 1. The predicate value grammar

One value type, `PredicateValue`, on every predicate surface of every mode: each `where`
entry, each `state` entry, `fk.where`, `derived.elapsed.other_where`.

| Value as written | Selects rows whose column value | Rendered condition |
|---|---|---|
| `v` (a scalar string) | equals `v` | `"c" = lit(v)` |
| `null` alone (also an empty value, `key:`) | refused at parse time: "write `[null]` to select NULL" | — |
| `[a, b]` | equals one of the elements | `"c" IN (lit(a), lit(b))` |
| `[a, null]` | equals `a` or is NULL | `("c" IN (lit(a)) OR "c" IS NULL)` |
| `[null]` | is NULL | `"c" IS NULL` |
| `{not_in: X}`, X any accepted form above | is not selected by X — NULL rows included unless X contains `null` | `(<X's condition>) IS NOT TRUE` |

- **`not_in` is the exact complement.** For every column and every positive value X, each
  row is selected by exactly one of X and `{not_in: X}`. So a unit split by X and a unit
  split by `{not_in: X}` cover every row once, NULL rows included. SQL's `NOT IN` silently
  drops NULL rows; this grammar does not, and an author who wants them out writes `null`
  into the inner value: `{not_in: [discharged, null]}`. The complement is of the rows, not
  of a declared domain: on a corrupted bundle a value outside the column's declared domain
  (a `mutate_cells` defect) is selected by `{not_in: X}`, so a split by X and by its
  complement still places the defective row in exactly one unit, where it shows.
- **NULL is written as a list element.** `null` appears only inside a list: `[null]`,
  `[a, null]`, `{not_in: [null]}`. A bare `null` — which is also what YAML makes of a key
  written with no value, or of a value commented out (`prop__staff_type:  # nurse`) — is
  refused at parse time, so a half-edited predicate never silently selects the NULL rows
  (Decision 8).
- **Well-formedness (parse time, carried by the type):** a list is non-empty and has no
  repeated element (`null` counts once); `{not_in: …}` has exactly the one key and its inner
  value is a scalar or a list (never a bare `null`, never another `not_in`, never an empty
  list).
- **Element typing:** each non-null element is cast to the column's sidecar-declared type,
  at load, in every mode (dimensional included, which today casts only at render time). An
  element the type cannot cast is refused, `PredicateValueUncastable`. The history grains'
  `value` key is the one column whose check type and render type differ: castability and
  the domain read the history property's own declaration (its records column's type,
  `enum_domains`, `min` / `max`), and the condition still renders against `history.value`
  as `VARCHAR` (the contract's type for it), exactly as `value:` renders today — so a
  `where: {value: …}` exports the bytes `value:` did. On `history_interval` it renders
  against the interval's value, which the versioned-intervals derivation carries as the
  same `VARCHAR` text, before the mode's cast. A journey grain's `run` casts as
  `BIGINT`; its `lifecycle` and `state` as `VARCHAR`.
- **Rendering stays form-determined.** The rendered condition depends on the value's form
  (scalar, `null`, list, `not_in`), never on a list's length or on the column. One function
  renders every form; no surface renders a config predicate itself.
- **Composition is unchanged:** entries over distinct keys AND-join, in config key order.
  `where` and `state` on one unit AND-join with each other.

### 2. Keys: what each unit's `where` may name

A `where` key is a column name, and its spelling says which side it reads. The admissible
keys depend on the unit's shape, the same way in every mode:

| Unit shape | Key spelling | Reads | Gate |
|---|---|---|---|
| over records (source state table, source records events source, kind stream, dimensional records grain) | `prop__<p>`, `origin`, `origin_number`, `ref_kind__<p>` | the subject's records row | source, streaming: creation-constant only. Dimensional records grain: any non-`slice_only` column (unchanged breadth), except `prop__state__<L>` |
| over a membership table (source junction, source membership events source, membership stream, dimensional membership grain) | `prop__<p>`, `origin`, `origin_number`, `ref_kind__<p>` | the **owner**'s records row, through the selection spine's parent lookup | creation-constant only, in every mode |
| same | `elem__<f>`, `member__<f>__kind`, `member__<f>__id` | the membership row itself | admitted in every mode: a membership row's element and member values are fixed for the row's life, so they read the same at every horizon and every event |
| dimensional `history_point` | `value` | the history row's value | admitted (was the `value:` field, `history_point` only) |
| dimensional `history_interval` | `value` | the value held over the interval | admitted (new). The intervals are formed over the whole series first and narrowed after, so a kept interval ends at the series' next change whatever its value: `where: {value: v}` is the time spent in `v` |
| dimensional `journey` grain | `lifecycle`, `state`, `run` | the journey row's columns | admitted; as on `history_interval`, narrowing follows interval formation |

| Key | Result |
|---|---|
| `prop__state__<L>` on any unit | Refused, `StateColumnAsWhereKey`: "select lifecycle L's state with `state: {L: …}`". The state column is read only through the selector, so it is always checked against the lifecycle registry and always read the same way |
| A structural membership column (`fork_path`, `record_id`, `join_index`, `joined_sim_time`, `left_sim_time`) | Refused with the mode's existing unresolved-key error |
| An identity or lifecycle column of the records side, a bare property name, an unknown name | Refused with the mode's existing unresolved-key error (unchanged) |
| A records-side key on a membership unit that is not creation-constant | Refused with the mode's existing not-constant error (source, streaming), and in dimensional with `MembershipOwnerWhereNotConstant` |

The key gates stay each mode's (their error names are the mode's own); the value checks
(§ 4) are shared and named once.

Dimensional's `fk.where` (membership edge) keeps its element-column keys and gains the
`member__<f>__…` spellings; `other_where` keeps its records-column keys. Both take the full
value grammar.

### 3. The `state` selector

`state` is a mapping from lifecycle name to a `PredicateValue` over that lifecycle's
states. It is admitted on every unit over records — a source state table, a source records
events source, a kind stream, a dimensional records-grain table — and nowhere else.

| Condition | Result |
|---|---|
| A key names a lifecycle the subject kind runs (`types[kind].lifecycles`) | Accepted |
| A key names no lifecycle of the subject kind, or the kind is an engine kind | `StateLifecycleUnknown`, naming the kind's lifecycles (or "runs no lifecycle") and the closest match when one is close |
| A value element is not a state of L | `PredicateValueOutsideDomain` (§ 4), naming L's states |
| `null` as a list element (`[null]`, `[a, null]`, inside `not_in`) | Accepted: the record has never started L (run 0), the contract's NULL state |
| `{not_in: X}` whose X covers every state of L and `null` | `PredicateSelectsNothing`: the selection is empty by declaration (on a corrupted bundle it would hold only rows whose state a defect put outside L's states; an author after those writes a `where`-free audit, not a split) |
| `state` on a membership unit, a dimensional `history_point`, `history_interval`, `membership` or `journey` grain | `StateSelectorNotAdmitted`, naming the unit's own predicate surface (`where` over `elem__` fields; the journey grain's `where` over `state`) |
| Several lifecycles in one `state` | AND-joined: the record is selected while every entry admits its state |

**The reading.** A record is *selected* at instant t when, for every entry `L: X`, X admits
the record's state in L as of t (its last `history` value of `state__<L>` at or before t, or
the records cell where the mode reads cells — § 5). "Last" is the as-of winner of the
series' tie order (derivations.md § The tie order), the same value every snapshot and the
fold's last sub-event at t read; only a corrupted bundle has a tie. The admission test is the
`state` value rendered through the one rendering authority over that as-of state, so
`not_in` is the exact complement here too (§ 1). A unit holds a record exactly while it
is selected. The **selection intervals** of a record are the maximal spans during which it
is selected; they are a pure function of the lifecycle series the `state` names and the
record's creation and deactivation instants.

| Unit | What `state` selects |
|---|---|
| Table render (source state table, dimensional records grain) | The records selected **at the horizon** |
| Event render (kind stream, source records events source) | Each event of a record while it is selected, plus an **enter** event where a selection interval opens after creation and an **exit** event where one closes before deactivation (§ 6) |

### 4. The domain check

Every predicate element of a column with a declared domain is checked against that
declaration at load, in every mode, and an element outside it is refused. The check reads
the sidecar's declarations only, never the rows: a declared value no row holds is legal,
and its unit is simply empty — one config serves a family of emits.

| Column | Declared domain | Source of the declaration |
|---|---|---|
| a lifecycle `L` in `state` | L's states | `lifecycles[L].states` (the same list as `enum_domains[kind]["state__<L>"]`) |
| `prop__<p>` with an `enum_domains[kind][p]` entry | its values | `enum_domains` |
| numeric `prop__<p>` with `min` and / or `max` | the closed range | the column's `min` / `max` |
| `origin` | a type's origin ids; `engine` on an engine kind | `types[kind].origins` |
| `ref_kind__<p>` | `<p>`'s `references_kinds` (empty: nothing but NULL is in it) | the sibling column's entry |
| `member__<f>__kind` | its `references_kinds` | the membership column's entry |
| `elem__lifecycle` of a `roles__bound` / `roles__output` table owned by type T | T's lifecycles | `types[T].lifecycles`; the contract binds the column to that list (C18) as it binds `origin` to the origin ids |
| journey grain `lifecycle` | the grain's `lifecycles` list | the config, itself registry-checked |
| journey grain `state` | the union of the listed lifecycles' states | `lifecycles[*].states` |
| history grain `value` | the property's own: `enum_domains[kind][property]`, or its numeric `min` / `max` | the property's records column entry and `enum_domains` |
| any other column (`origin_number`, `member__<f>__id`, another `elem__<f>` — `elem__role_name` included, `run`, a payload without either declaration) | none: the castability check alone | — |

- **Role names have no declared domain.** The contract declares no list of a roles
  collection's role names, so `where: {elem__role_name: drivr}` still passes the check and
  selects no row. The junction-by-role split this design adds therefore keeps the silent
  typo S3 closes everywhere else. Closing it needs a sidecar declaration of each roles
  collection's role names: a composite ask (§ Findings), not a forge rule. When the
  contract carries it, the domain table gains the row and nothing else changes.
- **NULL is never out of domain.** `null` is checked by no domain, for every column. The
  sidecar's `nullable: false` is DuckDB column nullability (the producer writes none
  today; the contract defaults it to `true`), and `required` promises a value at creation,
  not forever; neither is a value domain. A `[null]` over a column declared
  `nullable: false` selects no row on a conformant emit, but on a corrupted bundle it is
  exactly the predicate that finds injected NULLs (`null_cells`), and the value check reads
  the same declarations on every bundle.
- **Elements inside `not_in` are checked too.** A typo in an exclusion would otherwise
  exclude nothing and ship every row; that is worse than an empty table.
- **One error, every mode.** `PredicateValueOutsideDomain` replaces the
  `predicate-value-outside-domain` notice. Its message names the config location, the
  element, what the domain is, its values, and a close match:

```
PredicateValueOutsideDomain: source.tables[ed_patients].state.ed_attendance:
  'arived' is not a state of lifecycle 'ed_attendance' (type patient).
  Its states: arrived, triaged, assessed, diagnosed, discharged_home, admitted.
  Did you mean 'arrived'?

PredicateValueOutsideDomain: dimensional.tables[fact_ed_arrival].source.where.prop__decision_type:
  'ed_arival' is not a declared value of engine__decision.decision_type.
  Declared values: ed_arrival, triage, ed_assessment, …
  Did you mean 'ed_arrival'?

PredicateValueOutsideDomain: streams[big_orders].where.prop__quantity:
  '-1' is below the declared minimum 0 of order.quantity.
```

  The close match is the best `difflib` match at its default cutoff over the declared
  values, so it is deterministic. A domain longer than 40 values lists its first 40 in
  declared order and says how many more there are.
- **The location** is the config path the author wrote (`source.tables[<name>]…`,
  `streams[<name>]…`, `dimensional.tables[<name>]…`), so one rule reads the same in every
  mode.

### 5. Table renders under `state`

| Unit | Rows |
|---|---|
| Source state table | The records of the kind selected at the horizon, with every other state-table semantic unchanged (projection, elections, soft-delete pair). A record selected at the horizon whose deactivation lies at or before it renders with `active = false`, as any soft-deleted row does |
| Dimensional records grain (`dim` type 1, `dim` type 2, `fact`) | The records selected at the horizon. For a type-2 dimension, the selection picks *which records*; every version of a selected record renders, as a `where` on a tracked column does today |

- **At the tape's end the horizon reads the records cells** (`prop__state__<L>`), as the
  modes already do for every tracked column in a one-shot export; before the emit's
  `slice_at` a windowed or playback horizon reads the `history` as-of value. On a conformant
  emit the two agree (C6).
- **Incremental windows:** both units are delivered as snapshots (a source state table
  always is; a dimensional records table with a time-varying selection already is), so a
  record moves from one split table to another between windows exactly when its state
  does.
- **Foreign keys into a state-selected dimension** close over the records selected at the
  horizon, as they close over a dimension filtered on a tracked column today: a fact whose
  target is not selected at the horizon carries NULL. A dimensional records table with a
  `state` selector is horizon-variant for the windowing reading (the delivery classifier
  and the key-stability check), exactly as a tracked `where` key is.
- **Junctions.** A junction cannot take `state` (§ 3). Its owner-side `where` stays
  creation-constant; an author pairing a state-split table with its associations selects
  the association rows by element field, or by a constant owner column.

### 6. Event renders under `state`: enter, exit, and in-between

For a record and an instant t, compare *selected just before t* (after every event before
t) with *selected at t* (after t's net change). The unit renders, in the stream's `op` and
the source log's `event`:

| What happens to the record at t | Before t | At t | Stream | Source event log |
|---|---|---|---|---|
| created | — | selected | `c` | `create` |
| created | — | not selected | nothing | nothing |
| a change, not a deactivation | not selected | selected | `c` (enter), the after-image at t | `create`, `[null, value]` for every audited non-NULL value |
| same | selected | not selected | `d` (exit) | `destroy`, `[value, null]` for every audited non-NULL value before t |
| same | selected | selected | `u` exactly when the fold emits a `u` for the unit's change scope at t | `update`, as today |
| same | not selected | not selected | nothing | nothing |
| deactivated (with or without a state change at t) | — | selected at t | `d` | `update` with the deactivation changeset (the soft delete, as today) |
| deactivated, and the state change at t leaves the admitted states | selected | not selected | one `d` | one `destroy` |
| deactivated, and the state change at t enters the admitted states | not selected | selected | `c` then `d`, consecutive `seq` | `create` then the deactivation `update`, consecutive `id` |
| deactivated, not selected before or at t | not selected | not selected | nothing | nothing |

- **Enter and exit always fire**, whatever `only` / `ignore` say: they are the unit's row
  appearing and disappearing, like `c` and `d`, not a payload change. A `u` inside the
  selection follows the change scope as today: a state change from one admitted state to
  another fires a `u` only when `state__<L>` is in the change scope. The selected
  lifecycles' state series are read for the classification whatever the projection and the
  change scope; a state column appears in the after-image only when the unit projects it.
- **Order within one instant** is the fold's sub-event order (derivations.md § The tie
  order); one instant has more than one sub-event only on a corrupted bundle. Inside one
  sub-event, an enter precedes a deactivation's `d` (the enter-and-deactivate row above).
  So a tie that leaves and re-enters at one instant renders `d` then `c`, and a tie that
  enters and leaves renders `c` then `d`: the last event at t always agrees with the
  selection at t.
- **The after-image** of an enter event is the fold's after-image at t (the as-of values of
  the projected properties); an exit is a `d` with the stream's existing tombstone
  semantics, the same as a deactivation's. A consumer tells an exit from a deactivation by
  the record's appearance on a sibling unit, as it would in a real system's change feed.
- **A record that leaves and comes back** gets a new `c` (or `create`) at each re-entry.
- **Materialization agrees with the table render.** Applying a split stream's events up to
  T (upsert on `c` / `u`, delete on `d`) yields exactly the live records (`active = true`)
  of the same split's source state table at horizon T, at every T: both read the same as-of
  winner, and an event at t depends only on the series up to t. At the tape's end the table
  reads the records cells; the `r` classification (§ 11) keeps the two equal there. The
  spike checked the conformant case on a synthetic fixture under six selection forms and on
  two real emits (Evidence); the tie and `r` cases are the sprint's fixture tests.
- **Prefix stability.** Whether an event at t is an enter, an exit, a `u` or nothing depends
  only on the lifecycle series up to t. So the log over a tape truncated at a cutoff is
  still a prefix of the log over the whole tape: an event keeps its `id` in every window,
  and a stream keeps its `seq` under every entry point.
- **Stream playback.** `seek(T)`'s snapshot half holds the records selected at T, each with
  its image at T; its event half continues with the events after T, classified as above.
  The concatenation equals the unseeked stream (the existing entry-point invariance, kept).
- **Membership events sources and membership streams** take element-column keys and no
  `state` (§ 2, § 3); a membership row's element values never change, so their `join` /
  `leave` events need no enter or exit.

**The events-source disjointness gate** (two source events sources auditing one item space
must not both audit one item at one instant) gains one establishing shape, and one rule
now decides every entry. Two sources are disjoint when they share a `where` column, **or**
(records sources) a `state` lifecycle, whose two entries are disjoint. An entry reads as
its typed elements (each non-null element cast to the column's type, a lifecycle's states
as `VARCHAR`; `null` a member when listed) and whether it is a `not_in`:

| Entry A | Entry B | Disjoint exactly when |
|---|---|---|
| positive | positive | their elements share none (NULL included: `[a, null]` and `[b, null]` overlap) |
| positive | `{not_in: Y}` | every element of A is an element of Y |
| `{not_in: X}` | `{not_in: Y}` | never |

The rule reads the forms alone, so it is exact on every column, open domain or closed, and
on every bundle: two `not_in`s both admit every value outside both lists (on a closed
domain, a value a defect put outside it), and a value and its own complement are always
disjoint. On scalars and lists without `null`, the only forms today, it is today's
typed-set comparison, so no published config's verdict changes. Two such sources may
both audit one record over its life, never at one instant: a move is a `destroy` in one
and a `create` in the other at the same instant, the two writes a real application makes.

### 7. What each split reading teaches

When a record moves between states, a split table could hold (a) the record while it is in
the admitted states, (b) every record that ever entered them, or (c) the time it spent in
them.

- **(a) While it is in them — chosen.** A student meets the operational pattern real
  systems use: `active_orders` and `archived_orders`, a ward's current patients, an open
  tickets queue. Rows move; a nightly extract shows a patient in `ed_patients` one night
  and in `inpatients` the next; a change feed shows the move as a delete on one topic and
  an insert on another, and the student learns to reconcile them. Every mode agrees: the
  stream materializes to the table.
- **(b) Every record that ever entered — rejected.** A `discharged_patients` table holding
  patients who are back in ED renders a current-state row under a name that contradicts it.
  No operational system keeps such a table; it teaches nothing true and duplicates records
  across tables.
- **(c) The time spent in them — a different shape, not a split.** It is a history table,
  one row per interval. The dimensional journey grain renders it (§ 8), and narrowing a
  journey to some states is a `where: {state: …}` on that grain. In source and streaming a
  record's state history is already in the event log and in a stream's after-images
  (`only: [state__<L>]` makes a pure transition feed).

### 8. The journey grain

`{grain: journey, kind: T, lifecycles: [L1, …, Ln]}` — one row per interval during which a
record of type T holds one (state, run) pair of one listed lifecycle with run ≥ 1.

| Condition | Rows |
|---|---|
| A record never starts Li | No Li rows. The run-0 span (state NULL) is not a journey; `history_interval` over `state__<Li>` keeps it for an author who wants it |
| Li starts at t | A row from t in the first state, run 1 |
| A transition to a different state at t | The current row ends at t; a row in the new state opens at t, same run |
| A transition re-entering the same state | No row boundary (no `history` row) |
| Li reaches a terminal state | A row in the terminal state, open until Li starts again (or the horizon) |
| Li starts again at t (run k → k+1) | The run-k row ends at t; a row of run k+1 opens at t, even when the state value equals the one held |
| Li finishes and starts again at one instant | `history` holds one net value per instant: the run-k+1 row opens at t; the run-k terminal row, being zero-length, has no `history` row and so no journey row |
| The record is deactivated while Li runs | The last row stays open (`lead_sim_time` NULL), as every interval grain treats the last interval |

**Columns** (the grain's projectable surface; every one traces to `history` or to the
config's lifecycle names):

| Column | Type | Value | Horizon-invariant | Declared values (dictionary, manifest `enum_options`) |
|---|---|---|---|---|
| `fork_path` | VARCHAR | the sole branch | yes | — |
| `record_id` | VARCHAR | the record | yes | — |
| `lifecycle` | VARCHAR | the lifecycle's name (the property `state__<L>` names it) | yes | the grain's `lifecycles`, in registry order, each glossed with `lifecycles[L].description` |
| `state` | VARCHAR | the state held over the interval | yes | the listed lifecycles' states, each name once, in (registry order of lifecycle, declared order of state) first-occurrence order; a name's gloss is its description (the reader's `enum_options` for `state__<L>`) when every listed lifecycle declaring that name gives the same one, else none |
| `run` | BIGINT | the lifecycle's run over the interval (`run__<L>` cast from `history`'s VARCHAR) | yes | — |
| `sim_time` | BIGINT | interval start | yes | — |
| `lead_sim_time` | BIGINT | interval end; NULL on a series' last interval | no: it moves with the horizon, as `history_interval`'s does | — |

A projected column with no author `description` takes the grain's structural description
(the Value column above, in the consumer's voice), as the history grains' structural
columns do. The horizon-invariance column is the windowing module's reading for these
channels: `KeyColumnsStable` admits any of the invariant ones in a `key`, and the delivery
classifier reads them as it reads `history_interval`'s.

- **Composition.** Per listed lifecycle, the versioned-intervals derivation over the two
  tracked properties `state__<L>` and `run__<L>`, narrowed to run ≥ 1 and labelled with L.
  The table compiles to one ordered part per lifecycle (`QuerySpec.parts`), in registry
  order, and is their concatenation: every executor — the writers, the incremental
  driver and its window delta, shaped playback, the `reference-unrenderable` count, the
  date-range guard — runs the parts one at a time and appends, because one query
  unioning the arms makes DuckDB build every arm's interval operators at once (nhs's
  nine-lifecycle journey peaked about six times one lifecycle's). An `fk` into a
  journey-grain dimension is refused (`FkIntoJourneyTable`): its population would put
  every arm back into the referring table's one query (measured 7.3x one lifecycle's
  peak), and a journey row is an interval, not the record an fk names — point the fk at
  the kind's records dimension. `derived: timestamp` and `date_ref` accept `sim_time` and
  `lead_sim_time`, as on `history_interval`.
- **Foreign keys** anchor on the record (`record_id`, kind T), as on the history grains:
  `via: reference` paths start from T.
- **`where`** on the grain reads its own columns (`lifecycle`, `state`, `run`), each
  domain-checked (§ 4). `where: {state: {not_in: [discharged_home, admitted]}}` keeps the
  open ED intervals.
- **Order** is lifecycle-major, deterministic and independent of the config's list
  order: the lifecycle's position in `types[T].lifecycles`, then `record_id`, then `run`,
  then the raw entered `sim_time`; then `lead_sim_time` ascending with `NULL`s last and
  `state` ascending with `NULL`s first, so a corrupted bundle's same-instant tie (§ 11)
  reads its zero-length interval first and rows tying on every key are identical. Each
  lifecycle's part carries the order after its first key; the parts concatenate in
  registry order. A windowed delta is ordered part by part, each by every output column.
- **The natural key** is (`record_id`, `lifecycle`, `run`, `sim_time`): unique on a
  conformant emit, because `history` keeps one net value per property per instant, so no
  two intervals of one lifecycle series start at one instant — a same-instant leave and
  re-enter nets to no change and makes no row. The spike measured it unique on nhs
  (187,301 rows) and security-logs (756,953 rows). A key built on a rendered wall clock
  (`entered_at`) is not guaranteed unique: a `derived: timestamp` truncates to the
  microsecond and repeats across a DST fall-back (incremental.md § the `upsert` rule says
  to key on the raw instant). Published configs and `init` key on `sim_time`.
- **On a corrupted bundle** the key can repeat: a tie adds a zero-length interval at the
  winner's start (§ 11), and at the tape's end a duplicated records row carries its
  record's intervals once per row (the versioned-intervals closing-version rule). That is a
  declared defect, exported with the existing marked-bundle key posture (defect-visibility.md
  § A marked bundle exports).
- **Episodes join.** A decision (`engine__decision`) and a role binding carry the lifecycle
  and run they were made in (contract § Lifecycle columns), so (record, lifecycle, run) on a
  journey row joins the decisions and bindings of the same episode. That is format 12's
  `episode_id`, as a composite natural key; forge invents no surrogate. One exception is
  the contract's: a run that began and ended inside one instant has no `history` row, so
  its decisions join no journey row.
- **Incremental delivery** is the class `history_interval` has: both grains are intervals
  of `history` series whose last row's end moves with the horizon.
- **`init`** proposes one journey fact per type that runs a lifecycle, named
  `fact_<T>_journey`, over all its lifecycles in registry order, with columns `<T>_id`
  (an `fk` to `dim_<T>` when T is a dimension, else `from: record_id`), `lifecycle`,
  `run`, `state`, `entered_sim_time` (`from: sim_time`), `entered_at`, `left_at`, keyed
  `[<T>_id, lifecycle, run, entered_sim_time]`. It replaces today's one journey fact per
  lifecycle; a name collision is written commented out, as today.
- **nhs.** The nine `fact_<lifecycle>_state` tables are replaced by one
  `fact_pathway_state`: format 12's name and its columns `patient_id`, `pathway_type`,
  `state`, `entered_at`, `entered_date_key`, `exited_at`, `exited_date_key`, with format
  12's single `episode_id` becoming `(patient_id, pathway_type, episode_number)` and one
  column added, `entered_sim_time`, which the key uses: `[patient_id, pathway_type,
  episode_number, entered_sim_time]`. It holds 187,301 rows: the nine tables' rows with a
  state. The nine tables' 123,848 NULL-state creation intervals are dropped by the grain's
  definition — the named cause of the row change. A care fact joins a journey row on
  `(patient_id, episode_number)` plus the lifecycle its decision types imply; the one care
  fact whose decision type spans lifecycles, `fact_waiting_list_deterioration`, carries it
  as `pathway`. A consumer reading format 12's `episode_id` (complex_queries groups and
  joins on it) rewrites it to the three columns.

### 9. The `via: membership` fan-out

**Root cause.** The membership-edge derivation returns one row per membership row key
(owner, `join_index`) that passes `where`. A records or history grain `LEFT JOIN`s it on
the owner, so an owner with k passing rows yields k fact rows. When the k rows name k
different members that is the author's narrowing (unchanged). When several of them name
**one** member — a member that left and rejoined, or identical elements held at once, both
conformant (contract § Join order) — the copies are identical in every output column the
edge can supply: the foreign-key value is the member, and the member is the same. The
duplication carries no information and breaks the fact's grain on a clean emit.

**Designed behaviour.** The edge yields one row per (owner, resolved member): rows passing
`where` that name the same member collapse to one, ordered among the owner's other members
by its least `join_index` (the first time it joined). Distinct members still fan out, in
that order.

| Owner's rows passing `where` | Fact rows per grain row |
|---|---|
| none | one, FK NULL |
| one | one |
| k rows, one member | one (was k) |
| k rows, m distinct members | m (was k) |
| a repeated `join_index` (corrupted bundle) | its copies first reduce to the least member id, as today; then the rule above |

`join_index` (S2) does not disambiguate: it identifies a membership row, and the foreign
key's grain is the member. The membership grain (the binding is the row) and the
point-in-time `as_of` form are untouched; the first sprint pins with a test that `as_of`
resolves at most one owner per grain row. The rule applies to every table that carries
the edge, dimensions included: a dimension fanned out by a repeated member repeats its key
today.

This reverses one shipped rule on purpose: today the edge's test pins "one member in two
rows is two rows", and defect-visibility.md § Boundaries calls the clean fan-out the
author's to narrow. Neither survives; the test is inverted with its mutant (the edge
without the collapse).

**The predicted move.** Only a records or history grain joins the edge
(`build_membership_fk_expr_on_records`). A membership-grain foreign key reads the grain
row's own `member__<f>__id` (`build_membership_fk_expr_on_membership`), and its binding is
the row, so the fix cannot move it. Of the edges the review listed, nine are on a membership
grain and are not candidates: nhs's seven, retail's `fact_product_comparison.product_id`,
and the bed recipe's `fact_bed_wait.patient_key`. Source and streaming never build the edge.

Explanation. For one grain row, let edge e's owner hold k_e rows passing e's `where` and
m_e distinct members among them (a factor of 1 when there are none). Today the row yields
∏ k_e fact rows; under the fix it yields ∏ m_e. Rows lost = Σ over grain rows of
(∏ k_e − ∏ m_e). With one edge that is the passing rows minus the distinct members. With
several edges, the per-edge sum undercounts: on the probe's fixture, a row holding one
member twice under each of two edges goes from 4 rows to 1 (3 lost), where the sum predicts
2. No row is added, and no foreign-key value changes: the rows the fix keeps are exactly
today's distinct rows.

**Counted (s1-probe, 2026-12-14; the probe is § Evidence's).** "Today" is the export
compiled as shipped. It equals the row count of the published config's export of the same
emit (`fabulexa-forge export`, base format 19, emits at composite 4a284c048) in every row.
"After" is the same compile with decision 16's edge.

| World | Table | FK (edge) | Grain | Rows today | After | Removed |
|---|---|---|---|---|---|---|
| retail | `fact_customer_action` | `product_id` | records | 123,565 | 123,565 | 0 |
| ride-sharing | `fact_trip` | `pickup_zone_id`, `driver_id` | records | 1,454 | 1,454 | 0 |
| saas-billing | `fact_usage_event` | `sku_id` | records | 425,794 | 425,794 | 0 |
| security-logs | `fact_security_event` | `dst_server_id`, `rule_id`, `account_id` | records | 438,499 | 438,499 | 0 |
| recipes (bed world) | `dim_bed` | `stay_patient_fk` | records | 2 | 2 | 0 |
| nhs | `fact_medication_administration` | `medication_id` | membership | 5,844 | 5,844 | 0 (not a candidate) |
| nhs | `fact_diagnostic_test` | `diagnostic_test_id` | membership | 10,641 | 10,641 | 0 (not a candidate) |
| nhs | `fact_procedure` | `procedure_id` | membership | 3,371 | 3,371 | 0 (not a candidate) |
| nhs | `fact_theatre_session` | `theatre_id` | membership | 1,486 | 1,486 | 0 (not a candidate) |
| nhs | `fact_ward_stay` | `patient_id` | membership | 2,864 | 2,864 | 0 (not a candidate) |
| nhs | `fact_consultant_allocation` | `patient_id` | membership | 12,979 | 12,979 | 0 (not a candidate) |
| nhs | `fact_specialty_queue_wait` | `patient_id` | membership | 52 | 52 | 0 (not a candidate) |
| retail | `fact_product_comparison` | `product_id` | membership | 7,882 | 7,882 | 0 (not a candidate) |
| recipes (bed world) | `fact_bed_wait` | `patient_key` | membership | 2 | 2 | 0 (not a candidate) |

**Sprint 1's predicted move is zero rows in every published table and recipe.** On each
candidate table every grain row's owner holds at most one row passing each edge's `where`.
A direct count of the membership tables, without forge's compile, confirms this: zero rows
beyond the first per owner, for each of the seven published records-grain edges. Repeats of
one member do occur in these emits (nhs's ward and consultant holders, and the `roles__bound`
tables of nhs patient, retail customer, saas-billing user and security-logs host). But no
published records-grain edge reads them. So the fan-out is latent in shipped output. The
fix's evidence is the fixture (one member in several rows, distinct members, two edges on
one row), and the sprint-end compare checks that every table, these included, is
byte-identical.

### 10. `via: value` — a tracked reference's past value as a foreign key

On a `history_point` or `history_interval` grain whose `property` is a reference of `kind`
(its column carries `references`, or `references_kinds` for an any-kind reference), an
`fk: {to: D, via: value}` resolves the row's `value` as a reference:

| Property | First hop | Lands when |
|---|---|---|
| fixed reference, `references: K` | the history value is the id of a K record | always, to K |
| any-kind reference | the value `<kind>:<id>` splits at its first colon | the split kind is the hop's kind |
| value NULL (the reference cleared) | none | FK NULL |

From the first hop's kind the edge continues as a `via: reference` path to D's source
kind: zero further hops when that kind is D's, otherwise the reference pathfind with the
usual `path` hint rules (an any-kind first hop takes its kind from `path`'s first entry in
object form, or from D's source kind when no further hop follows). Population closure,
the elected-surface rendering and the dangling-reference rendering are every foreign
key's: a history value is not a records cell, so the site is a translated site. On a
`history_interval` grain the FK is the reference held over the interval, so a driver's
zone over time is `{grain: history_interval, kind: driver, property: zone}` with
`fk: {to: dim_zone, via: value}`.

A type-2 destination is joined by its durable key, as every foreign key into a type-2
dimension is; picking the version valid at the fact's time stays the consumer's join on
the version window. This fits the existing foreign-key grammar cleanly (one new `via`, a
first hop read from a different column), so S10 needs no design of its own.

### 11. Over a corrupted bundle

- **Selection reads what the bundle states.** A nulled state cell selects as NULL at the
  tape's end; a mutated one selects as its new value — a value outside L's states only
  through a `not_in` (§ 1); `history` defects shape the selection intervals before
  `slice_at`.
- **Same-instant ties** in a lifecycle series: the fold already emits one event per tied
  state, in tie order; each is classified against the state its own after-image carries,
  so a tie straddling the admitted states renders as an enter and an exit at one instant,
  in sub-event order (§ 6), and the last event agrees with the as-of winner.
- **The tape's-end reconciliation event** (`r`, where a records cell disagrees with its
  `history` at `slice_at`) is classified against its after-image's state: selected before
  and after, `r`; entering, `c`; leaving, `d`; neither, nothing. So the materialized stream
  still equals the table render at the tape's end, which reads the cells.
- **Duplicated records rows** are classified each on its own row, as the fold treats them.
- **The journey grain** follows the versioned-intervals tie rule: a tie shows as a
  zero-length interval before the winner's, and its natural key repeats (§ 8).
- **An absent column.** On a marked bundle whose `schema_drift` dropped a lifecycle's
  `prop__state__<L>`, a `state` entry on L follows the existing absent-key rule of every
  mode: the unit matches no row and the `column-absent-from-corrupted-bundle` notice names
  it; on an unmarked bundle an absent key column is refused, as an absent `where` key is. One rule for
  `where` and `state`, so a dropped column empties a unit the same way in table and event
  renders.
- **Value checks on a marked bundle** read the bundle's declarations, as on any bundle.
  Corrupters forward the registries (`enum_domains`, `lifecycles`, `types`) verbatim, so a
  domain refusal names a config error on either bundle. A `schema_drift` retype can make an
  element uncastable under the drifted type; it is refused, as source and streaming refuse
  it today (dimensional today fails on the same input at render).
- **Branches.** Every rule reads the sole branch; a multi-branch emit is refused by the
  single-branch guard before any selection, as in every mode.

### 12. Cost

The selection intervals of one `state` entry read one `history` series (`state__<L>`) and
the kind's creation and deactivation instants; enter/exit classification is one window pass
over it. The spike (Evidence) computed the moves of a real lifecycle in 0.05–0.15 s and the
nine-lifecycle nhs union in 0.27 s, 0.41 GiB peak; the eleven-lifecycle security-logs union
in 0.59 s, 0.70 GiB. Those are the derivation's own figures, not a published export's.

Which published exports can move in wall time or peak, and why none is expected near
policy's 50%:

| Change | Published exports it touches | Expected effect |
|---|---|---|
| Domain and castability checks | every config, at load | reads the sidecar only; none |
| Membership edge collapse (§ 9) | the dimensional exports of retail, ride-sharing, saas-billing, security-logs (nhs's edges are all on a membership grain and never build it) | one aggregation over the passing membership rows each edge already scans; the probe measured at most +8% peak and +5% wall on the table (security-logs) |
| Journey grain | nhs dimensional | nine interval queries become one union of nine arms (0.27 s, 0.41 GiB in the spike) |
| `state` selection, enter/exit, stream seek | none published (no published config uses `state`) | measured on a new security-logs split stream against the 4 GiB rule only |

No separate probe is needed before the cut for memory or time. Each sprint-end heavy run
records wall time and peak (THP noted) beside the timing log's rolling median for the
same run; a move past 50% is fixed in the sprint (policy § Performance).

### 13. What S4 can reuse

S4 designs the corrupter's selector. It can take, unchanged:

- `PredicateValue` (scalar, list, a list with `null`, `not_in`) and its parse rules for
  `Target.where` values, which makes "one outage across nine journey properties"
  `where: {kind: patient, property: [state__ed_attendance, …]}`;
- the rendering authority, wherever the corrupter compiles a predicate to SQL;
- `check_predicate_value` with its refusal text, given a `DeclaredDomain` per key, and
  the `TypedPredicate` it returns.

Turning a list or a `not_in` into concrete targets before `defects.json` names them (the
complement taken within a closed domain's values and NULL) is S4's own step; this design
has no caller for such an expansion (Decision 22).

What S4 must decide itself: the domain of each of its own keys (a `Target.where` key such
as `kind` or `property` is a target coordinate whose domain is a registry list — the kinds,
a kind's properties — not a column's declaration, so S4 builds those `DeclaredDomain`s);
whether a pattern form (`state__*`) belongs in the corrupter's grammar (an export selector
has no use for it); and whether a lifecycle-aware shorthand selects a type's state series.

---
## Configuration

### What an author writes, per mode

```yaml
# ---- source.yaml ------------------------------------------------------------
source:
  tables:
    - name: ed_patients                     # state table: patients in ED now
      kind: patient
      state: {ed_attendance: [arrived, triaged, assessed, diagnosed]}
    - name: inpatients
      kind: patient
      where: {origin: {not_in: [listed]}}   # creation-constant key, new value form
      state: {inpatient_spell: {not_in: [inpatient_discharged, deceased, null]}}
    - name: trip_drivers                    # junction split by role (element field)
      membership: {kind: trip, property: roles__bound}
      where: {elem__role_name: driver}
    - name: trip_riders
      membership: {kind: trip, property: roles__bound}
      where: {elem__role_name: rider}
  events:
    name: audit_log
    sources:
      - {kind: patient, item_type: EdPatient,  state: {ed_attendance: [arrived, triaged, assessed, diagnosed]}}
      - {kind: patient, item_type: Inpatient,  state: {ed_attendance: {not_in: [arrived, triaged, assessed, diagnosed]}}}

# ---- stream.yaml ------------------------------------------------------------
streams:
  - name: ed_patients
    kind: patient
    state: {ed_attendance: [arrived, triaged, assessed, diagnosed]}
  - name: patients_never_admitted           # NULL: inpatient_spell never started
    kind: patient
    state: {inpatient_spell: [null]}
  - name: driver_bindings
    membership: {kind: trip, property: roles__bound}
    where: {elem__role_name: driver, member__bound__kind: driver}

# ---- dimensional.yaml -------------------------------------------------------
dimensional:
  tables:
    - name: dim_open_order                  # records grain: state at the horizon
      role: dim
      scd: type1
      source: {grain: records, kind: order, state: {fulfilment: {not_in: [delivered, cancelled]}}}
      key: [order_id]
      columns: [{name: order_id, from: record_index}]
    - name: fact_ed_decision                # `filter` renamed `where`
      role: fact
      source: {grain: records, kind: engine__decision, where: {prop__decision_type: [ed_arrival, triage]}}
      columns: [...]
    - name: fact_discharge                  # `value` renamed `where: {value: …}`
      role: fact
      source: {grain: history_point, kind: patient, property: status, where: {value: discharged}}
      columns: [...]
    - name: fact_pathway_state              # the journey grain
      role: fact
      source:
        grain: journey
        kind: patient
        lifecycles: [patient_intake, ed_attendance, inpatient_spell, outpatient_pathway,
                     diagnostic_request, cancer_pathway, surgical_pathway,
                     post_discharge_followup, fft_survey]
      key: [patient_id, pathway_type, episode_number, entered_sim_time]
      columns:
        - {name: patient_id, fk: {to: dim_patient, via: reference}}
        - {name: pathway_type, from: lifecycle}
        - {name: episode_number, from: run}
        - {name: state, from: state}
        - {name: entered_sim_time, from: sim_time}
        - {name: entered_at, derived: {timestamp: {source: sim_time}}}
        - {name: entered_date_key, date_ref: {source: sim_time}}
        - {name: exited_at, derived: {timestamp: {source: lead_sim_time}}}
        - {name: exited_date_key, date_ref: {source: lead_sim_time}}
    - name: fact_driver_zone                # via: value (S10)
      role: fact
      source: {grain: history_interval, kind: driver, property: zone}
      key: [driver_id, entered_sim_time]
      columns:
        - {name: driver_id, fk: {to: dim_driver, via: reference}}
        - {name: zone_id, fk: {to: dim_zone, via: value}}
        - {name: entered_sim_time, from: sim_time}
        - {name: entered_at, derived: {timestamp: {source: sim_time}}}
        - {name: left_at, derived: {timestamp: {source: lead_sim_time}}}
```

### Fields

| Field | On | Type | Required | Meaning |
|---|---|---|---|---|
| `where` | every unit of source, streaming and dimensional | `{column: PredicateValue}` | no | Row predicate; keys per § 2 |
| `state` | source `tables` / `events.sources` over records, kind streams, dimensional `source` with `grain: records` | `{lifecycle: PredicateValue}` | no | The lifecycle selector (§ 3) |
| `source.grain: journey` | dimensional | literal | — | The journey grain (§ 8) |
| `source.lifecycles` | dimensional, `grain: journey` only | non-empty list of distinct lifecycle names | yes on that grain | The lifecycles the journey spans; each in `types[kind].lifecycles` |
| `fk.via: value` | dimensional, `history_point` / `history_interval` grains | literal | — | The history row's value is the edge's first reference (§ 10) |
| `PredicateValue` | every predicate | `str \| [str \| null, …] \| {not_in: str \| [str \| null, …]}`; a bare `null` is refused | — | § 1 |

**Retired fields.** Dimensional `source.filter` (now `where`) and `source.value` (now
`where: {value: …}`). A config using either fails at load with a message naming the new
spelling; no alias is kept.

### What existing configs keep and what changes

| Config | Result |
|---|---|
| Source and streaming configs (every published one) | Load and export unchanged: every `where` they carry is a scalar or list over a creation-constant column, and every value they name is in its domain (the first sprint checks the published set; a published value outside its domain is a defect in that config, fixed there) |
| Dimensional configs using `filter:` | Rewritten `where:` (mechanical; output unchanged) |
| Dimensional configs using `value:` on `history_point` | Rewritten `where: {value: …}` (mechanical; output unchanged) |
| A dimensional `filter` / `where` key `prop__state__<L>` | Rewritten `state: {L: …}`; no published config has one |
| A config whose predicate value is outside its domain | Refused at load where it shipped an empty unit and a notice |
| Dimensional facts with a `via: membership` FK over an owner holding one member twice | Same config; fewer rows (§ 9); no published config has one |
| nhs `dimensional.yaml` | Nine journey facts replaced by one `fact_pathway_state` |
| `init` output (dimensional) | One `fact_<T>_journey` per lifecycle-bearing type instead of one fact per lifecycle |
| Every dimensional and source export's manifest | The `config` echo's keys move (§ Affected Subsystems); data, readmes and dictionaries do not |

---

## Interface Contracts

Signatures and docstrings only.

### Config grammar

```python
class NotIn(StrictBaseModel):
    """The complement of a positive predicate value.

    `{not_in: X}` selects exactly the rows X does not select, NULL rows included
    unless X contains `null`, so a unit split by X and one split by
    `{not_in: X}` cover every row once. X is a scalar or a non-empty,
    duplicate-free list whose elements are scalars or `null`; it is never a
    bare `null` and never another NotIn.
    """

    not_in: "PositiveValue"
    """The positive value whose rows are excluded."""


PositiveValue: TypeAlias = Annotated[
    str | list[str | None], AfterValidator(_reject_malformed_predicate)
]
"""A scalar (`=`), or a non-empty, duplicate-free list of scalars and at most
one `null` (`IN`, with `OR IS NULL` when `null` is listed; `[null]` alone is
`IS NULL`). A bare `null` is not a PositiveValue: a mapping entry whose value
is `null` (a key written with no value) is refused with "write `[null]` to
select NULL"."""

PredicateValue: TypeAlias = PositiveValue | NotIn
"""Every predicate's value, on every surface of every mode. The well-formedness
rule rides the type: a field declared PredicateValue, or a mapping with
PredicateValue values, rejects a bare null, an empty list, a repeated element
and a nested not_in at the offending entry's path."""

StateSelection: TypeAlias = dict[str, PredicateValue]
"""Lifecycle name -> the states admitted. Entries AND-join. Checked against the
subject kind's lifecycles and each lifecycle's states at plan time."""


class SourceDecl(StrictBaseModel):
    """The grain source binding for one dimensional output table."""

    grain: Literal["records", "history_point", "history_interval", "membership", "journey"]
    """The base-layer grain that drives this table's row set."""
    kind: str
    """The kind whose rows (or whose records' history) the grain reads."""
    property: str | None = None
    """The property scoping a history or membership grain; forbidden on records
    and journey."""
    lifecycles: list[str] | None = None
    """Journey grain only, required there: the non-empty, duplicate-free list of
    lifecycles the journey spans."""
    where: dict[str, PredicateValue] | None = None
    """Row predicate over the grain's row (§ 2 of the design): records columns on
    records; element, member and owner-constant columns on membership; `value`
    on the history grains; `lifecycle` / `state` / `run` on journey."""
    state: StateSelection | None = None
    """Records grain only: the lifecycle selector, read at the horizon."""
```

`SourceTableDecl`, `SourceEventSourceDecl` and `KindStream` gain
`state: StateSelection | None = None`; `MembershipStream` does not. The source models serve
both forms (`kind` or `membership`), so their membership form refuses a set `state` by
validator. `FkClause.via` becomes
`Literal["reference", "membership", "value"]`; `via: value` forbids `where`,
`member_field`, `property`, `as_of` and `member_path`.

### Rendering authority

```python
def render_predicate_condition(
    column: str,
    value: "PredicateValue",
    sql_type: str,
    alias: str | None,
) -> str:
    """Render one config predicate entry as one unparenthesized-safe SQL condition.

    A scalar renders `=`, `[null]` renders `IS NULL`, a list renders `IN` (with
    `OR ... IS NULL` when it lists `null`), and `{not_in: X}` renders
    `(<X's condition>) IS NOT TRUE`, the exact complement; a scalar and a list
    without `null` render exactly as today, so existing SQL text is unchanged. Every non-null element
    is a typed literal of `sql_type` through the shared renderer; the choice of
    form reads only the value's form, never a list's length or the column.

    Args:
        column: The predicate column, quoted by the shared identifier helper.
        value: The config value, well-formed by its type.
        sql_type: The column's sidecar-declared DuckDB type.
        alias: The relation alias to qualify the column with, or None.

    Returns:
        One SQL condition, safe to AND-join with siblings.

    Raises:
        ExportError: `sql_type` is not a type the typed-literal renderer
            recognizes.
    """
```

### Shared value checks (selection spine)

```python
@dataclass(frozen=True)
class DeclaredDomain:
    """What a column's declaration admits, read from the sidecar alone."""

    values: tuple[str, ...] | None
    """The closed value list in declared order, or None when the column has none."""
    minimum: float | None
    """The declared `min`, or None."""
    maximum: float | None
    """The declared `max`, or None."""
    described_as: str
    """How a refusal names it: "a state of lifecycle 'L' (type T)", "a declared
    value of T.p", "an origin id of type T", "a kind 'p' can reference"."""


def declared_domain(sidecar: "Sidecar", table: "TableSpec", column: str) -> DeclaredDomain | None:
    """The declared domain of one column of a records or membership table.

    Covers `prop__<p>` (enum_domains, min/max), `origin`, `ref_kind__<p>`,
    `member__<f>__kind`, and a roles collection's `elem__lifecycle`. Returns
    None for a column with no declaration; NULL is in every domain.

    Args:
        sidecar: The emit's sidecar.
        table: The located table entry the column belongs to.
        column: The column name.

    Returns:
        The domain, or None.
    """


def lifecycle_state_domain(sidecar: "Sidecar", kind: str, lifecycle: str) -> DeclaredDomain:
    """The states a `state` entry may name, from the lifecycle registry.

    Args:
        sidecar: The emit's sidecar.
        kind: The unit's subject kind.
        lifecycle: The `state` key.

    Returns:
        The lifecycle's states in declared order.

    Raises:
        StateLifecycleUnknown: the kind is an engine kind, or `lifecycle` is
            not in `types[kind].lifecycles`; the message lists the kind's
            lifecycles and the closest match.
    """


@dataclass(frozen=True)
class TypedPredicate:
    """A checked predicate value as the disjointness gate reads it: its form only."""

    elements: frozenset[object]
    """The typed non-null elements of the positive value (of a `not_in`'s
    inner value), plus `None` when it lists `null`."""
    complement: bool
    """True for a `not_in`: the entry admits every value not in `elements`,
    a value outside any declared domain included."""


def predicates_disjoint(a: TypedPredicate, b: TypedPredicate) -> bool:
    """Whether no row satisfies both entries, on any bundle (design § 6).

    Two positives: their elements share none. A positive and a `not_in`:
    every element of the positive is in the `not_in`'s. Two `not_in`s:
    never. Reads the forms alone, so it is exact for open and closed
    domains alike; `state` entries and `where` entries take this one rule.

    Args:
        a: One entry, from `check_predicate_value`.
        b: The other entry, on the same column or lifecycle.

    Returns:
        True iff the entries select disjoint rows.
    """


def check_predicate_value(
    value: "PredicateValue", domain: DeclaredDomain | None, sql_type: str, location: str
) -> TypedPredicate:
    """Cast every element and check it against the declared domain.

    The one value check of every mode. Elements inside `not_in` are checked
    as positive ones are; `null` is never checked.

    Args:
        value: The config value.
        domain: The column's declared domain, or None.
        sql_type: The column's sidecar-declared type (`VARCHAR` for a
            lifecycle's states).
        location: The config path the refusal names, as the author wrote it.

    Returns:
        The value's typed form, the disjointness gate's input.

    Raises:
        PredicateValueUncastable: an element does not cast to `sql_type`.
        PredicateValueOutsideDomain: an element is outside `domain`'s values or
            bounds; the message names the element, the domain, its values
            (first 40) and the closest match.
        PredicateSelectsNothing: `value` is a `not_in` whose inner value covers
            every value of a closed `domain` and `null`.
    """
```

Rows are never selected through a `TypedPredicate`: every render compiles the config value
itself through the rendering authority.

### Derivations

```python
def build_state_selection_intervals_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    selection: Mapping[str, "PredicateValue"],
    *,
    reconcile_at: int | None,
) -> str:
    """Per record of `kind`, the maximal spans during which it is selected.

    A record is selected at t when, for every lifecycle in `selection`, its
    state in that lifecycle as of t (the tie-order winner of its `state__<L>`
    history at or before t; NULL = never started) satisfies the entry's
    value, compiled by `render_predicate_condition` over that as-of state as
    VARCHAR, so `not_in` is the exact complement. The relation
    reads `history` and the kind's records relation only, so a caller that
    shadows base tables with a truncated tape gets the selection at that tape.

    Args:
        sidecar: The emit's sidecar.
        fork_path: The sole branch.
        kind: A declared type.
        selection: Lifecycle -> checked `state` value.
        reconcile_at: The tape's-end instant at which the records cells
            override `history` (the one-shot export's tape end), or None.

    Returns:
        A SELECT of (record_id, row_ordinal, selected_from, selected_to):
        selected_to NULL while still selected; a deactivation ends no span
        (the caller renders it). No ORDER BY.
    """


def build_state_selected_at_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    selection: Mapping[str, "PredicateValue"],
    *,
    horizon: int | None,
) -> str:
    """The record ids selected at one horizon: the table renders' semi-join.

    Args:
        sidecar: The emit's sidecar.
        fork_path: The sole branch.
        kind: A declared type.
        selection: Lifecycle -> checked `state` value, compiled through
            the rendering authority.
        horizon: The instant; None reads the records cells (the tape's end).

    Returns:
        A SELECT of distinct `record_id`; fan-out-free.
    """


def build_row_state_events_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    change_scope: frozenset[str],
    *,
    ordered: bool,
    with_row_ordinal: bool,
    record_identity: tuple[str, ...],
    reconcile: "TapeEndReconciliation | None",
    selection: Mapping[str, "PredicateValue"] | None,
) -> str:
    """The row-state-events fold, optionally classified against a state selection.

    With `selection` None the fold is exactly today's. With a selection, each
    records row's events are classified against its record's selection
    intervals: an event inside a span keeps its op; a span opening after
    creation adds a `c` at its start carrying the after-image there; a span
    closing before deactivation adds a `d` at its end; events outside every
    span are dropped. Events at one instant follow the sub-event order;
    inside one sub-event an enter precedes a deactivation's `d`. The
    selected lifecycles' `state__<L>` series are read for the classification
    whatever `properties` and `change_scope` say, and projected only when in
    `properties`; a `u` caused only by an out-of-scope change is not emitted.
    A closing `r` is classified against its after-image.

    Args:
        selection: Lifecycle -> checked `state` value, or None for no
            selection.
        (Every other argument as today.)

    Returns:
        The fold SELECT, with the same columns as today.
    """


def build_membership_edge_sql(
    fork_path: str,
    membership: "TableSpec",
    member_field: str,
    member_kind: str,
    where_predicate: Mapping[str, "PredicateValue"],
) -> str:
    """The membership-edge relation: one row per (owner, resolved member).

    Rows narrow to `member__<field>__kind = member_kind` and `where_predicate`.
    A repeated join_index (a corrupted bundle) first reduces to the least
    member id among its passing copies. Rows naming one member then collapse
    to one, carrying that member's least join_index as the edge's order. An
    owner bound to several distinct members still yields one row each.

    Returns:
        A SELECT of (record_id, join_index, resolved), unique on
        (record_id, resolved). No ORDER BY.

    Raises:
        ExportError: `member__<f>__id` or a predicate column is absent, or a
            predicate column's type is not recognized.
    """


def build_journey_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    lifecycles: tuple[str, ...],
    *,
    reconcile_at: int | None,
) -> str:
    """The journey relation: one row per (record, lifecycle, constant (state, run)) interval with run >= 1.

    Per lifecycle, the versioned-intervals derivation over `state__<L>` and
    `run__<L>`, narrowed to run >= 1 and labelled with the lifecycle's name;
    the arms are unioned.

    Args:
        lifecycles: Lifecycles of `kind`, in registry order.
        reconcile_at: As the versioned-intervals derivation takes it.

    Returns:
        A SELECT of (fork_path, record_id, lifecycle, state, run, sim_time,
        lead_sim_time). No ORDER BY.
    """
```

### Dimensional foreign key

```python
def build_value_fk_expr(
    sidecar: "Sidecar",
    table: "TableDecl",
    column: "ColumnDecl",
    tables_by_name: Mapping[str, "TableDecl"],
) -> "FkExpr":
    """A `via: value` foreign key: the history row's value is the first reference.

    The grain is history_point or history_interval over a reference property.
    The value resolves as a fixed reference's id, or an any-kind `<kind>:<id>`
    split at its first colon; the edge continues as a reference path to the
    destination's source kind and renders through the destination's elected
    surface at a translated site, closed over the destination population.

    Returns:
        The FK's join relation and projected expression, as every FK form.

    Raises:
        ConfigError (FkValueNotReference): the grain's property is not a
            reference, or the grain is not a history grain.
        ConfigError (ReferencePathResolvable): no path, or several without a
            `path` hint, from the value's kind to the destination's kind.
    """
```

---

## Validation Rules

Parse time (Pydantic):

| Condition | Result |
|---|---|
| A bare `null` (a key with no value included), `{not_in: null}`, an empty list, a repeated element (two `null`s included), `{not_in: []}`, `{not_in: {not_in: …}}`, or a `not_in` mapping with another key | `ValueError` at the offending entry's path; a bare `null` reads "write `[null]` to select NULL" |
| `state` on a membership unit, or on a dimensional source whose grain is not `records` | `ValueError`: "`state` selects records; on a membership unit select with `where` over element fields" (or the journey grain's `where`) |
| `grain: journey` without `lifecycles`, or with `property`; `lifecycles` on another grain; `lifecycles` empty or repeating a name | `ValueError` |
| Dimensional `filter` or `value` | `ValueError`: "renamed: write `where: {…}`" / "`where: {value: …}`" |
| `via: value` with `where`, `member_field`, `property`, `as_of` or `member_path` | `ValueError` |

Plan time (against the sidecar), every mode:

| Error | Condition |
|---|---|
| `PredicateValueUncastable` | An element does not cast to its column's declared type (replaces `SourceWhereValueUncastable` and the streaming twin; new in dimensional) |
| `PredicateValueOutsideDomain` | An element is outside its column's declared domain (§ 4); replaces the `predicate-value-outside-domain` notice |
| `PredicateSelectsNothing` | A `not_in` over a closed domain excludes every value and NULL |
| `StateLifecycleUnknown` | A `state` key is not a lifecycle of the subject kind |
| `StateColumnAsWhereKey` | A `where` key is `prop__state__<L>` |
| Absent key column (marked bundle) | A `where` or `state` key whose column a `schema_drift` dropped: the unit matches no row, with the `column-absent-from-corrupted-bundle` notice, in every mode (unchanged rule, now also covering `state`) |
| `MembershipOwnerWhereNotConstant` | Dimensional membership grain: an owner-side key that is not creation-constant |
| `FkValueNotReference` | `via: value` on a non-history grain or over a property that is not a reference |
| `JourneyLifecycleUnknown` | A journey `lifecycles` entry is not in `types[kind].lifecycles`, or `kind` is not a type |
| `FkIntoJourneyTable` | An `fk` names a journey-grain dimension (§ 8, Composition) |
| `SourceEventSourceOverlap` (extended) | Two events sources of one item space are disjoint through neither a common `where` column nor (records sources) a common `state` lifecycle, by the form rule of § 6 |
| Existing per-mode key errors | Unchanged names; they now also cover element-column keys on membership units and structural membership columns |

---
## Decisions

Each decision states the options, why the others lost, and what would change the call.
The test for a grammar or a default is what it teaches an author and a student.

1. **One grammar: `where` plus `state` on every unit, the key's spelling naming its side.**
   Options: keep per-mode grammars and add the missing pieces to each; one nested
   `select:` block with explicit axes (lifecycle, states, role, side, predicate); `where`
   plus `state`. The per-mode route is how the six findings arose. The nested block
   re-spells what a column key already says — a role is an element field's value, a side is
   a column prefix — and gives authors a second level to learn for no new meaning. `where`
   is already the word three modes use; `state` adds the one thing a column cannot carry,
   a registry-checked lifecycle with a declared reading over time. *Would change:* a
   selection axis that is neither a column value nor a lifecycle state.

2. **Dimensional `filter` and `value` are renamed `where`.** Options: keep two words for
   one concept (a student moving from dimensional to source meets `filter` and `where` for
   the same act); keep the old names as aliases (a shim, which the principles forbid);
   rename. Renamed: one word, one meaning, in every mode, at the cost of a mechanical edit
   to every dimensional config. *Would change:* nothing foreseeable; this is the one change
   brought to control (§ For control).

3. **A lifecycle's state is selected only through `state`.** Options: admit tracked
   columns in `where` everywhere with an as-of reading; a `state` selector, with
   `prop__state__<L>` refused as a key; a selector with the column key kept legal in
   dimensional. A general tracked `where` would answer the horizon question for every
   tracked column at once, including numbers and references where "the record moved"
   means little, and no finding asks for it (Principle 8). Keeping both spellings in
   dimensional gives one fact two spellings, one of them unchecked against the registry.
   *Would change:* an author who needs to split a stream or a source table by a tracked
   author enum (an order `status` that is not a lifecycle): extend this reading to `where`
   keys over tracked closed-domain columns.

4. **A split unit holds a record while its state is admitted.** Options and what each
   teaches are § 7: while it is in them (chosen: the operational pattern, and every mode
   agrees), every record that ever entered (a table whose name contradicts its rows), the
   time spent in them (a history shape — the journey grain). *Would change:* a consumer
   that needs ever-entered sets; that is a query over the journey fact.

5. **Entering is a `c` (`create`), leaving is a `d` (`destroy`) on the unit.** Options:
   keep the record's own ops (an entering record shows as `u`, a leaving one disappears
   silently); enter/exit ops. The first makes a topic accumulate records that left, so its
   materialization disagrees with the table and a consumer upserting by key holds stale
   rows forever. Enter/exit is what a real change feed shows when an application moves a
   row between tables, and it makes materialization equal the table (§ 6). Deactivation
   keeps its existing rendering in each mode (stream `d`, log soft-delete `update`), so an
   unsplit unit is unchanged. *Would change:* a consumer for which `c` must mean the
   record's creation; it reads an unsplit stream.

6. **`state` is admitted on units over records only.** Options: also on membership units
   (select association rows by their owner's current state). A table render could do it at
   the horizon cheaply, but an event render would have to render `join` and `leave` events
   at instants no binding changed, to make association rows appear and disappear with their
   owner — reshaping close to the edge of Principle 3 — and no finding asks for it. Junctions
   split by element field (role, lifecycle, run) or by a constant owner column. *Would
   change:* an author who needs a state-split table's associations as their own split table.

7. **`not_in` is the exact complement, NULL rows included.** Options: SQL's `NOT IN`
   (silently drops NULL rows); the complement. The complement makes a split by X and by
   `{not_in: X}` cover every row once — exactly what a split needs, and what today's doc
   records as a gap ("a NULL-bearing partition column's rows land in no predicated unit").
   An author excludes NULL by saying so. A student who carries the rule to SQL meets the
   difference; the error text and recipes say it plainly. *Would change:* evidence that
   students mis-transfer it; then the form is renamed rather than its meaning changed.

8. **NULL is YAML `null` as a list element; a bare `null` is refused.** *DISAGREEMENT
   (review round 1) with the designer's "bare `null`, alone or in a list".* Options: bare
   `null` alone or in a list (the designer's); `{is_null: true}` / `{set: false}`
   (composite's presence atom); `null` only inside a list (`[null]`, `[a, null]`,
   `{not_in: [null]}`). YAML gives one value, `None`, to `key: null`, `key: ~`, a key with
   no value and a value commented out (`prop__staff_type:  # nurse`), so a bare `null`
   cannot tell a deliberate NULL predicate from a half-edited one, and the half-edited one
   silently selects the NULL rows — usually an empty unit at exit 0, the failure class S3
   exists to close. The designer named this trap and deferred it to "evidence from
   authoring sessions"; the evidence would arrive as wrong datasets nobody notices, so the
   trap is closed now. `[null]` cannot be written by accident, keeps NULL a value inside
   the one grammar (a set of admitted values, one of which may be NULL), and costs two
   brackets. The explicit atom lost because it opens a second sub-grammar for one value.
   What it teaches: a predicate value is a set of values, and NULL is a member you name.
   *Would change:* a YAML loader that tells an empty value from an explicit `null`; then a
   written-out `null` could be admitted alone.

9. **The negation is spelled `not_in`.** Options: `not:` wrapping any value; `not_equals` +
   `not_in` (composite's two operators); `not_in` for every form. Composite's scenario
   conditions, which the same authors write, use `not_in` for a list; one negation key over
   every positive form keeps forge's operator-free positive forms intact. *Would change:* a
   second negated form, which this grammar has no need for.

10. **An out-of-domain value is refused in every mode, with one error.** The owner ruled the
    refusal (S3). Decided here: the domain covers numeric `min` / `max`, `member__<f>__kind`
    and a roles collection's `elem__lifecycle` as well as the enum, origin, `ref_kind__` and
    lifecycle-state declarations; `null` is never refused; elements inside `not_in` are
    checked; the message lists the domain and a close match. A `not_in` that excludes a whole
    closed domain and NULL is refused as selecting nothing. *Would change:* a published emit
    family whose declarations differ across members (the registry is fixed per run, so a
    config spanning runs could name a value one run lacks); then that config names only
    shared values.

11. **The value checks are shared and named once; the key gates stay each mode's.** The
    selection spine's rule was "the gates are the caller's". Values are now checked against
    the same declarations by the same rule in every mode, so one function raises one error
    name; keys differ by mode (source and streaming gate on creation-constancy, dimensional
    does not), so their errors keep the modes' names. *Would change:* the modes' key gates
    converging; then the key errors merge too.

12. **The journey grain is a new grain.** Options: a config-level union of
    `history_interval` tables; `history_interval` with a list of properties; a `journey`
    grain over lifecycles. The union of tables cannot add the run or drop never-started
    spans consistently, and it is presentation over tables the author must still declare;
    a property list treats a lifecycle's state and run, which are a pair, as unrelated
    columns. A grain over lifecycles names the concept, carries the run, and is checked
    against the registry. *Would change:* nothing in sight.

13. **The journey grain holds run ≥ 1 only.** Options: keep the run-0 (NULL-state) spans as
    `history_interval` does. On nhs those spans are 123,848 of 311,149 rows: every patient
    contributes one per lifecycle it never ran. A journey is the time a lifecycle runs;
    every consumer query would otherwise repeat `WHERE state IS NOT NULL`. A student loses
    one thing: the span from a record's creation to its first start, as a row. It is the
    record's creation instant (a records-grain dimension's `created_sim_time`) to the first
    journey row's `sim_time`, and the run-0 span stays available through
    `history_interval`. Format 12's `fact_pathway_state` held no NULL-state rows either.
    *Would change:* a consumer measuring time-to-first-start that cannot reach the record's
    creation instant.

14. **nhs replaces its nine journey facts with `fact_pathway_state`; it does not ship both.**
    Both would publish the same facts twice under two names. A per-lifecycle view is
    `WHERE pathway_type = …`. Checked in review: no consumer outside forge reads the nine
    names — complex_queries (18 files, 131 uses) and loom (2 files) read
    `fact_pathway_state`; inside forge the nine names live only in the nhs example's config,
    README, README overlay, `corrupt.yaml` comment and QA profile, all rewritten with the
    config. *Would change:* a consumer that reads the nine names.

15. **`init` proposes one journey fact per lifecycle-bearing type.** The proposal teaches
    the shape the published worlds use; one table per lifecycle taught the nine-table shape
    this design retires.

16. **The membership edge yields one row per (owner, member).** Options: one row per
    membership row (today); one per (owner, member); one per owner (pick one member). The
    first duplicates rows that carry no new information; the third discards distinct
    members that each trace to the emit (Principle 3) and would change rows on every world
    whose `where` admits several members. `join_index` does not disambiguate: it
    identifies a row, and the foreign key's grain is the member. *Would change:* a
    requirement that a records-grain fact never fan out at all; that is a refusal rule for
    distinct members, a separate decision.

17. **S10 fits the foreign-key grammar as `via: value`.** The value of a history row over a
    reference is a reference; the edge's first hop reads it instead of a records cell, and
    everything after is the existing pathfind, closure and surface rendering. No separate
    design is needed. *Would change:* a need to pick the destination's type-2 version
    inside forge; that is an as-of foreign key, its own design.

18. **Membership units take element and member columns as `where` keys in every mode.**
    They are the junction-by-role split, and element values are fixed for a row's life, so
    they read the same at every horizon and every event; no gate is needed.

19. **Playback tier 1 is unchanged.** Atoms are table identity; loom and other callers
    split a kind through a shaped head or stream playback, which inherit the grammar.

20. **The predicate grammar and the fan-out fix land first; the lifecycle selector second;
    `via: value` third.** S3 lands with or before S1 (owner ruling), the fan-out fix is a
    wrong result on clean emits, and the selector's domain checks depend on the grammar.

Decisions 21–28 were taken in review round 1.

21. **A journey key names the raw instant, `sim_time`, not a rendered timestamp.**
    *DISAGREEMENT (review round 1) with the designer's examples, which keyed nhs's
    `fact_pathway_state` and the driver-zone fact on `entered_at`.* Options: key on
    `entered_at` (format 12's choice); key on `sim_time` projected as `entered_sim_time`.
    The design's own uniqueness argument holds on `sim_time` only; a `derived: timestamp`
    truncates to the microsecond and is ambiguous across a DST fall-back, and
    incremental.md already tells authors to key on the raw instant. `init` proposed
    `entered_sim_time` already, so the published example now teaches what `init` does. Cost:
    one more column in `fact_pathway_state` than format 12 had. *Would change:* a rendered
    timestamp guaranteed injective (a rendering with full precision in UTC).

22. **A `state` selection compiles through the rendering authority; the disjointness gate
    reads every entry's form, and nothing expands a value over a domain.** Options for
    selecting rows: the derivations take the finite set of admitted states (the designer's
    contract); they take the value and compile it like every other predicate. The finite
    set is a second renderer of a config predicate, against Claim 2, and it breaks the
    exact complement on a corrupted bundle: a state that `mutate_cells` put outside L's
    states would be selected by neither X nor `{not_in: X}`, so the defect vanishes from
    every split instead of showing in one. For the gate, round 1 kept a finite expansion of
    each `state` value over L's states plus an "outside the domain" element. *DISAGREEMENT
    (review round 2) with that part of round 1's decision.* The new forms reach `where`
    too, where most domains are open and no expansion exists, so the gate needs a rule that
    reads the forms (§ 6) whatever `state` does; that rule gives the expansion's answer on
    a closed domain as well (a positive and a `not_in` are disjoint exactly when the
    positive's elements lie inside the `not_in`'s), so the expansion would decide the same
    question a second way and have no other caller in this design (Principle 8). *Would
    change:* a predicate form whose disjointness depends on the domain, such as a numeric
    range read against `min` / `max`.

23. **The journey grain's `lifecycle` and `state` columns declare their values.** The
    `lifecycle` column lists the grain's lifecycles with their registry descriptions (what
    format 12's `pathway_type` carried); the `state` column lists the listed lifecycles'
    states once each, glossed only where the declaring lifecycles agree. Options: declare
    nothing (a column with a closed domain would ship as free text in the dictionary);
    prefix each state with its lifecycle (`ed_attendance.arrived`, values the column does
    not hold). *Would change:* a sidecar that gives states lifecycle-independent
    descriptions.

24. **`where: {value: …}` is admitted on `history_interval` too, narrowing after the
    intervals are formed.** Options: `history_point` only (today's `value` scope); both
    grains. One rule — every grain takes `where` over its own row — is the point of the
    rename, and the journey grain's `where: {state: …}` already reads "the time spent in";
    narrowing before forming the intervals would stretch a kept interval over the values
    dropped. *Would change:* nothing in sight.

25. **Forge invents no role-name domain.** Options: refuse role names no row holds (a
    domain read from the rows, which § 4 forbids so one config serves an emit family); take
    the names from column descriptions (not a declaration); leave `elem__role_name`
    unchecked and ask composite to declare each roles collection's role names. The last is
    the only one that reads a declaration. *Would change:* the contract carrying the list.

26. **The manifest's config echo moves as a named cause; it is not masked.** Options:
    change the echo to drop `null` fields (itself a change to every manifest, and it hides
    which fields an author left unset); name the move. Named: the echo is the config the
    export ran, and its keys follow the config models. *Would change:* a consumer that
    diffs manifests' `config` across forge versions; none is known.

27. **A `state` entry over a column a corrupter dropped empties the unit, as a `where` key
    does.** Options: read the lifecycle's `history` alone (the series survives the drop);
    the existing absent-key rule. One rule for both selectors keeps table and event renders
    of one unit in agreement, and the notice already names the cause. *Would change:* S5
    revisiting the absent-key rule for every predicate.

28. **`null` is never domain-checked, `nullable: false` included.** `[null]` over a
    column declared NOT NULL selects nothing on a clean emit, but it is how an author finds
    a corrupter's injected NULLs, and the check reads the same declarations on every
    bundle. *Would change:* the contract declaring a value domain that excludes NULL.

### For control

Answered: control ruled the rename on 2026-12-14 (one grammar across modes; no alias or
deprecation path). Kept here for the record. Review round 1 raised no escalation.

One item of escalation kind 3 (it changes what an author writes beyond the findings'
literal asks, though within the brief's "one grammar every mode reads"):

- **Renaming dimensional `filter` and `value` to `where` (Decision 2).** Impact: every
  dimensional config that narrows rows (6 published dimensional configs and recipes carry
  a `filter` or a `value`, rewritten mechanically in sprint 1), the export-config skill,
  `init`'s dimensional proposal. Output unchanged. Options: rename (recommended: one word
  for one act in every mode); keep `filter` / `value` beside source's `where` (two words a
  student must map). The rest of the design does not depend on the answer; if control
  keeps the old names, only Sprint 1 Phase 4 is dropped.

Nothing in this design removes an ability: `prop__state__<L>` as a dimensional key moves to
`state` with the same reading; the nine journey tables become one table holding the same
intervals plus the run; the run-0 spans stay reachable through `history_interval`. (No
mode accepts a `null` predicate today, so refusing a bare `null` removes nothing.)

---

## Evidence

**Spike (2026-12-14), the riskiest decision: enter/exit semantics.** A scratch script (not
in the repo) computed a lifecycle's move events (an enter where the selection flag turns on,
an exit where it turns off, an exit at deactivation while selected) and checked them against
the as-of selection: materializing the moves to instant t must give exactly the records
selected and live at t.

What it compared, exactly: the spike's own move query against the spike's own as-of query,
both over `history` alone, at every instant on the synthetic emit and at 25 sampled instants
on the real ones. It did not run forge's fold (no `u` events, no after-images), did not
read the records cells (so not the tape's-end horizon, where the table render reads cells
and the `r` classification decides), and met no tie (conformant emits have none). It shows
the selection-interval algebra is right; Claim 17 at every T, on the fold, at the tape's
end and over ties, is the sprints' fixture tests (§ Proposed sprint cut).

| Run | Selections | Moves | Mismatches (moves − as-of, as-of − moves) |
|---|---|---|---|
| Synthetic emit from `write_emit` (5 records: a deactivating terminal, a late start, a re-entry, a run restart, a never-started record) | `[waiting, treating]`, `treating`, `{not_in: [waiting]}`, `{not_in: [waiting, null]}`, `null` (written `[null]` since Decision 8), `[discharged, left]`; every instant | 3–11 | 0, 0 in all six |
| Same, mutant: no exit at deactivation | `[discharged, left]` | 3 | 4, 0 (killed) |
| Same, mutant: no previous-flag (every selected change an enter) | `[waiting, treating]` | 10 | 11, 0 (killed) |
| nhs, patient · ed_attendance | the four in-ED states | 17,256 (8,629 / 8,627) in 0.06 s | 0, 0 at 25 sampled instants |
| nhs, patient · inpatient_spell | `{not_in: [inpatient_discharged, deceased, null]}` | 5,709 in 0.05 s | 0, 0 |
| security-logs, host · session_developer | `session_active` | 86,544 in 0.15 s | 0, 0 |
| security-logs, host · approach_anytime | `{not_in: [away, null]}` | 58 | 0, 0 |

**Spike, the journey union.** The (state, run) intervals of every lifecycle of the type,
unioned:

| Emit | Lifecycles | Rows | Rows with run ≥ 1 | Key (record, lifecycle, run, start) unique | Time, peak |
|---|---|---|---|---|---|
| synthetic | 1 | 14 | 12 | yes | — |
| nhs | 9 | 311,149 (= the nine tables' sum) | 187,301 (= the nine tables' rows with a state) | yes | 0.27 s query, 0.41 GiB process peak |
| security-logs | 11 | 758,163 | 756,953 | yes | 0.59 s query, 0.70 GiB process peak |

Real-emit runs went through `gate --exclusive`, one at a time, after the same commands ran
on the synthetic emit; THP `always [madvise] never`; peaks are `/usr/bin/time -v` maximum RSS
of the whole spike process at the default thread cap. The reconciliation check itself (a
quadratic join, spike-only) peaked at 3.0 GiB on security-logs; the move query it verifies
is the cheap part.

**Probe, the fan-out count (s1-probe, 2026-12-14).** A scratch prototype, not in the
repo, compiles each table with forge's `build_query_specs`. It swaps the relation
`build_membership_edge_sql` returns for decision 16's: one row per (owner, resolved
member), keeping the least `join_index` as the order key. It then counts rows. It also
checks that the fix's rows are exactly today's distinct rows (both set differences empty,
so no foreign-key value changes). On a multi-edge table it measures each edge alone.

| Run | Result |
|---|---|
| Synthetic emit from `write_emit`: an owner holding one member twice (a rejoin), one holding two distinct members, one holding three rows of two members, one holding none; a one-edge and a two-edge records-grain fact | one edge 8 → 6, two edges 10 → 6; kept rows are today's distinct rows; t03's members keep first-join order |
| Same, mutant: the edge collapses distinct members too (one row per owner) | 4 and 4, not 6 and 6 (killed); set difference nonzero (killed) |
| Recipe bed world (fixture) | `dim_bed` 2 → 2; `fact_bed_wait` 2 → 2 |

Real emits: base format 19 at composite 4a284c048. Each world ran once under
`gate --exclusive`, after the same commands ran on the synthetic emit. THP was `always
[madvise] never`. Peaks are `/usr/bin/time -v` maximum RSS of each process at the default
thread cap. Every step exited 0.

| World | Published export (wall, peak) | Probe today (wall, peak) | Probe after the fix (wall, peak) | Compare (wall, peak) |
|---|---|---|---|---|
| ride-sharing | 0.67 s, 0.18 GiB | 0.35 s, 0.13 GiB | 0.33 s, 0.13 GiB | 0.58 s, 0.19 GiB |
| retail | 1.10 s, 0.51 GiB | 0.55 s, 0.38 GiB | 0.56 s, 0.39 GiB | 1.84 s, 0.83 GiB |
| nhs | 3.81 s, 0.43 GiB | 0.58 s, 0.27 GiB | 0.58 s, 0.26 GiB | 1.92 s, 0.45 GiB |
| saas-billing | 4.14 s, 1.18 GiB | 0.63 s, 0.71 GiB | 0.66 s, 0.76 GiB | 2.60 s, 1.44 GiB |
| security-logs | 3.24 s, 1.16 GiB | 1.09 s, 0.89 GiB | 1.14 s, 0.96 GiB | 5.79 s, 1.60 GiB |

The fix's edge costs at most +8% peak and +5% wall over today's on the same table
(security-logs). A direct count of the membership tables, without the compile (0.55 s,
0.36 GiB), agrees: zero.

**Every behaviour change is proven on a synthetic fixture emit** in the sprints
(`tests/_support/sidecar_builder.py`); the real-emit runs named in the sprint cut each
follow a synthetic run of the same command.

---

## Proposed sprint cut

Estimates are at today's speed (local suite about 5 min, CI about 7). Each sprint ends with
a cleanup phase of 15–20% of its estimate. Total about 9.25 h, plus the count probe (about
15 min).

**Before the cut: the fan-out count probe. Done (2026-12-14).** § 9's table gives each
candidate's rows today, after the fix, and removed: zero everywhere. Nine of the review's
listed edges are on a membership grain and cannot move. § Evidence records the runs. These
are Sprint 1's predicted moves. Because none is nonzero, the published-world compare
expects every § 9 table byte-identical.

**Sprint 1 — predicates and the fan-out fix (S3, the junction-by-role split, the fan-out
bug).** About 3 h.

| Phase | Scope | Claims | Estimate |
|---|---|---|---|
| 1 | `PredicateValue` forms (list with `null`, `not_in`), the bare-`null` refusal, the rendering authority, parse rules | 2, 3, 4 | 30 min |
| 2 | Shared value checks: domain refusal (enum, min/max, origin, `ref_kind__`, `member__<f>__kind`, `elem__lifecycle`), castability in every mode, close-match messages; notice retired; `TypedPredicate` and the gate's form rule over `where` entries. First step: every published config's predicate values checked against their emits' domains (a value outside is a defect in that config, fixed here) | 5, 6, 7, 8, 9, 36 | 45 min |
| 3 | Keys: element and member columns on source and streaming membership units; owner-constant keys on the dimensional membership grain; `prop__state__<L>` refused | 10, 12 | 35 min |
| 4 | Dimensional `filter` / `value` → `where`, `where: {value}` on `history_interval`; published configs, recipes, the export-config skill | 31, 32 | 25 min |
| 5 | Membership edge one row per (owner, member), the shipped two-rows test inverted; `as_of` at-most-one pin test | 26 | 25 min |
| 6 | Cleanup | — | 30 min |

Sprint-end heavy runs (the nightly has not yet run green once): the published-world
compare, checking Claims 1 and 35: every § 9 table is byte-identical (the probe counted
zero rows to remove); every dimensional manifest's `config` echo loses the `filter` and
`value` keys and no source or base manifest moves; a published config Phase 2 corrects (a value outside its
domain) moves only the unit it names, by the number the phase note predicts; every other
byte of every published export is unchanged. Wall
time and peak of each published dimensional export (THP recorded) against the timing log's
median (Claim 28).

**Sprint 2 — lifecycle selection and the journey grain (S1).** About 5 h.

| Phase | Scope | Claims | Estimate |
|---|---|---|---|
| 1 | `state` grammar, `StateLifecycleUnknown`, `PredicateSelectsNothing` over a lifecycle's states | 9, 11 | 20 min |
| 2 | Table renders: source state tables, dimensional records grain, horizon reads, windowing reading, FK closure, the absent-column rule | 13, 14, 15, 34 | 35 min |
| 3 | The state-selection derivation and the selection-aware fold (enter, exit, sub-event order, ties, `r`, out-of-domain states) | 16, 21, 29, 30 | 50 min |
| 4 | Kind streams and stream playback's seek; materialization equals the table at every T | 17, 19 | 35 min |
| 5 | Source events sources and the disjointness gate's `state` shape | 18, 20 | 35 min |
| 6 | The journey grain (columns, channels, declared values) and `init` | 22, 24, 25, 33 | 45 min |
| 7 | nhs: `fact_pathway_state` restored; its README, README overlay, `corrupt.yaml` comment and QA profile | 23 | 20 min |
| 8 | Cleanup | — | 45 min |

Sprint-end heavy runs: the published-world compare, checking Claim 1 and the named moves —
nhs's nine journey facts become `fact_pathway_state` (187,301 rows) with its readme and
dictionary entries; every source manifest's `config` echo gains `state` (every `tables`
and `events.sources` entry) and every dimensional one `lifecycles` / `state` (each
table's `source`); streams write no manifest; nothing else in
any world moves, since no other published config uses `state`. Real-emit runs under
`gate --exclusive`, each after the same command on a synthetic emit: the nhs dimensional
export (peak under 4 GiB, wall and peak against the timing log's median; Claims 23, 28)
and a security-logs kind stream split by `session_developer` state (peak under 4 GiB;
materialization equal to the source split table at three cutoffs and at the tape's end;
Claim 17).

**Sprint 3 — `via: value` (S10, low priority).** About 1.25 h: the edge (35 min), a
ride-sharing-marketplace driver-zone fact (20 min), cleanup (15 min). Claim 27. Sprint-end
heavy run: the compare for ride-sharing-marketplace (predicted move: one new table, with
its readme and dictionary entries and its `config` echo; nothing else). Control may drop
the example fact and keep the grammar; then no heavy run is needed beyond CI.

---

## Findings

**Closed when the sprints land:**
`out-of-domain-predicate-values-are-only-a-notice-and-no-mode-has-a-null-or-negation-predicate`,
`source-cannot-split-a-junction-table-by-role-because-its-where-reads-only-the-owner-s-columns`
and
`a-dimensional-via-membership-foreign-key-duplicates-fact-rows-on-clean-emits-where-an-owner-holds-one-member-in-several-rows`
(Sprint 1);
`several-output-tables-from-one-record-type-split-by-lifecycle-state-in-source-streaming-and-playback`
and
`a-dimensional-table-cannot-combine-one-type-s-lifecycle-journeys-so-nhs-ships-nine-journey-tables-where-format-12-had-one`
(Sprint 2);
`a-dimensional-config-cannot-join-a-tracked-reference-s-history-value-to-a-dimension-because-the-value-is-the-target-s-engine-id`
(Sprint 3). `the-corrupter-s-where-filter-matches-exact-values-only-so-one-outage-over-nine-journeys-needs-nine-operations`
stays open for S4 (§ 13 says what it can reuse).

**Opened (review round 1):** one, medium — the contract declares no role names for a roles
collection, so a typo'd `elem__role_name` predicate selects nothing at exit 0 (§ 4).
Proposed disposition: a composite ask (a sidecar declaration of each roles collection's
role names, beside `lifecycles`); forge adds the domain row when the contract carries it.

**Opened and closed (fan-out probe):** two, small, fixed in this doc. First, the review's
candidate list counted nine membership-grain foreign keys, which never join the edge (§ 9).
Second, the per-edge loss formula undercounts a grain row with several fanning edges; the
loss is a product (§ 9).

Two items are sprint work, not findings: Sprint 1 pins that the `as_of`
form resolves at most one owner per grain row; Sprint 1 checks every published predicate
value against its domain before the refusal lands (a value outside it is a defect in that
config, fixed in the sprint).

---

## Claims

1. On a conformant emit, a config using none of the new forms, no renamed field and no
   `via: membership` edge over a repeated member exports byte-identical data tables, event
   logs, streams, readmes and dictionaries, notices aside (the outside-domain notice no
   longer exists), in every mode, the incremental driver and both playback tiers; its
   manifest differs only in the `config` echo's keys named in § Affected Subsystems.
2. Every `PredicateValue` form renders through the one rendering authority: scalar `=`,
   `[null]` `IS NULL`, list `IN`, list with `null` `IN … OR IS NULL`, `{not_in: X}`
   `(X) IS NOT TRUE`; a scalar and a list without `null` render the SQL text they render
   today; no other module renders a config predicate, `state` selections included.
3. For every column and every positive value X, each row is selected by exactly one of X
   and `{not_in: X}`; NULL rows are selected by `{not_in: X}` exactly when X lacks `null`;
   a value outside the column's declared domain (a corrupted bundle's) is selected by
   `{not_in: X}`.
4. A bare `null` (a key with no value included, inside `not_in` too) is refused at parse
   time with "write `[null]` to select NULL"; an empty list, a repeated element (two `null`s
   included), `{not_in: []}` and a nested `not_in` are refused; each at the offending
   entry's path.
5. A predicate element outside its column's declared domain (§ 4 table) is refused with
   `PredicateValueOutsideDomain` in source, streaming and dimensional alike, elements inside
   `not_in` included; `null` is never refused; a declared value no row holds is legal and
   its unit is empty.
6. A numeric element outside its column's `min` / `max` is refused; one inside is not.
7. An uncastable element is refused at load with `PredicateValueUncastable` in every mode,
   dimensional included.
8. The refusal message names the config path, the element, what the domain is, its values
   (at most 40, with the remainder counted) and the closest declared value when one is
   close; the same input gives the same message.
9. A `not_in` over a closed domain that excludes every value and NULL is refused with
   `PredicateSelectsNothing`.
10. `prop__state__<L>` as a `where` key is refused in every mode with
    `StateColumnAsWhereKey`, naming the `state` form.
11. A `state` key that is not a lifecycle of the subject kind is refused with
    `StateLifecycleUnknown`; `state` on a membership unit or a non-records dimensional grain
    is refused at parse time.
12. A source junction, a source membership events source, a membership stream and a
    dimensional membership grain select by `elem__<f>`, `member__<f>__kind` and
    `member__<f>__id`; two junctions over one collection split by `elem__role_name` hold
    disjoint rows whose union is the collection.
13. A source state table and a dimensional records table with `state` hold exactly the
    records selected at their horizon: the records cells at the tape's end, the `history`
    as-of winner at a window's cutoff before `slice_at`.
14. Under the incremental driver, a record whose state changes between two cutoffs leaves
    one state-split table and appears in its sibling in the later window's snapshot.
15. A foreign key into a state-selected dimension is NULL for a target not selected at the
    horizon.
16. A state-split kind stream emits `c` when a record enters the admitted states, `d` when
    it leaves them or is deactivated while in them, `c` then `d` when it enters and is
    deactivated at one instant, and nothing while it is outside; enter and exit fire under
    every `only` / `ignore`, and whatever the projection.
17. Materializing a state-split stream up to T (upsert on `c` / `u`, delete on `d`) yields
    exactly the live records of the same split's source state table at horizon T, at every
    T including the tape's end, on a conformant emit and on a corrupted one (ties, `r`).
18. A state-split source events source logs `create` on entering and `destroy` on leaving,
    the deactivation `update` while in; its `id`s and a stream's `seq`s are the same in every
    window and under every entry point (prefix stability).
19. Stream playback's `seek(T)` snapshot holds exactly the records selected at T, and
    snapshot plus later events equals the unseeked stream.
20. Two records events sources of one kind whose `state` entries on a common lifecycle are
    disjoint by § 6's form rule pass the disjointness gate; sources whose entries on every
    common lifecycle overlap by it (two `not_in`s included), and that share no disjoint
    `where` column, are refused.
21. A tape's-end `r` event on a state-split stream renders as `r`, `c`, `d` or nothing by the
    selection before and after it.
22. The journey grain yields one row per (record, lifecycle, constant (state, run)) interval
    with run ≥ 1, opens a new row at a run change even when the state value repeats, and
    yields no row for a lifecycle a record never started.
23. On nhs, `fact_pathway_state` over the nine lifecycles holds 187,301 rows, the nine
    `fact_<lifecycle>_state` tables' rows with a state, and (patient_id, pathway_type,
    episode_number, entered_sim_time) is unique.
24. A journey row's (record, lifecycle, run) joins the `engine__decision` rows of the same
    episode (subject, lifecycle, run), every decision whose run has a `history` row.
25. `init --mode dimensional` proposes one `fact_<T>_journey` per lifecycle-bearing type over
    all its lifecycles, keyed on `entered_sim_time`, gate-clean unedited.
26. A dimensional `via: membership` foreign key yields one row per grain row when the
    owner's passing rows name one member, and one per distinct member otherwise, ordered by
    each member's first `join_index`, on facts and dimensions alike; a grain row with
    several edges yields ∏ m_e rows where it yielded ∏ k_e (§ 9).
27. A `via: value` foreign key on a `history_interval` over a reference resolves each
    interval's value to the destination dimension's elected key, closed over its population;
    a NULL value gives a NULL key; an any-kind value lands only on its own kind.
28. Every published example export peaks under 4 GiB at the default thread cap after each
    sprint, THP recorded, and no published export's wall time or peak grows past 50% of the
    timing log's median; the nhs dimensional export and a security-logs state-split stream
    are measured at Sprint 2's end.
29. On a corrupted bundle, a same-instant tie that leaves and re-enters the admitted states
    renders `d` then `c`, and one that enters and leaves renders `c` then `d`; the last event
    at an instant agrees with the selection there.
30. A record whose state cell or history a corrupter set outside L's states is held by a
    `{not_in: X}` split and by no positive one.
31. `where: {value: v}` on a `history_interval` keeps the intervals whose value is `v`,
    each ending at the series' next change whatever that value is.
32. `where: {value: …}` on a `history_point` exports the bytes today's `value:` exports;
    its castability and domain read the property's own declaration.
33. The journey grain's `lifecycle` and `state` columns carry the declared values § 8
    states in the dictionary and the manifest; every journey column but `lead_sim_time` is
    admitted in a `key`.
34. On a marked bundle whose `prop__state__<L>` was dropped, a unit with a `state` entry on
    L has no row and the `column-absent-from-corrupted-bundle` notice names it, in every
    mode.
35. The fan-out fix moves no row of any published export or recipe: every § 9 table is
    byte-identical, as the count probe predicted (zero rows to remove).
36. Two events sources of one item space whose entries on a common `where` column are
    disjoint by § 6's form rule pass the gate, and overlapping ones are refused:
    `[a, null]` with `[b, null]` and `{not_in: [a]}` with `[b]` overlap; `[a]` with
    `{not_in: [a, null]}` is disjoint; two `not_in`s never are. On scalars and lists
    without `null` the gate's verdict is today's.
