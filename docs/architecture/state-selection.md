# Lifecycle State Selection

A real application keeps one kind of record in several places by where it is in its
life: active orders and archived orders, the patients in the emergency department and
the patients on a ward, a topic per queue. `state` is the selector that cuts one record
type that way. It maps a lifecycle's name to the states a unit admits, on every declared
unit over records in every mode, and it has one reading: **a unit holds a record while
the record's state is admitted.** A table holds the records admitted at the instant the
table presents; a stream or an audit log shows a record arriving when it enters the
admitted states and leaving when it leaves them. This doc owns that reading, its event
vocabulary and the agreement between the two.

```yaml
# source.yaml: one record type, two operational tables
tables:
  - {name: ed_patients, kind: patient, state: {ed_attendance: [arrived, triaged, assessed, diagnosed]}}
  - {name: inpatients,  kind: patient, state: {inpatient_spell: {not_in: [inpatient_discharged, deceased, null]}}}

# stream.yaml: the same cut as a topic
streams:
  - {name: ed_patients, kind: patient, properties: [], state: {ed_attendance: [arrived, triaged, assessed, diagnosed]}}
```

**Source:** [`derivations/state_selection.py`](../../src/fabulexa_forge/derivations/state_selection.py)
(the records selected at a horizon, and the admission condition),
[`derivations/row_state_events.py`](../../src/fabulexa_forge/derivations/row_state_events.py)
(the classified event fold) and
[`exporters/selection_spine.py`](../../src/fabulexa_forge/exporters/selection_spine.py)
(`check_state_selection`). Tests:
[`tests/derivations/test_state_selection_fold.py`](../../tests/derivations/test_state_selection_fold.py),
[`tests/exporters/source/test_state_tables.py`](../../tests/exporters/source/test_state_tables.py),
[`tests/exporters/source/test_state_events_sources.py`](../../tests/exporters/source/test_state_events_sources.py),
[`tests/exporters/streaming/test_state_split_streams.py`](../../tests/exporters/streaming/test_state_split_streams.py),
[`tests/exporters/dimensional/test_records_state.py`](../../tests/exporters/dimensional/test_records_state.py),
[`tests/playback/test_stream_seek_state.py`](../../tests/playback/test_stream_seek_state.py).

## Boundary

- **In:** a unit's `state` mapping, checked at load against the lifecycle registry
  ([`selection-spine.md`](selection-spine.md) § The value check), and the emit's
  `state__<L>` `history` series, `prop__state__<L>` records cells, and creation and
  deactivation instants.
- **Out:** for a **table render** (a source state table, the dimensional `records`
  grain), the record ids selected at its horizon. For an **event render** (a kind stream,
  a source records events source), the unit's `c` / `u` / `d` / `r` events, classified by
  the selection.
- **Where it is admitted:** source state tables and records events sources, kind streams,
  and the dimensional `records` grain. A membership unit, and any other dimensional
  grain, refuses `state` at parse time and names its own surface: `where` over element
  fields, `where: {value: …}` on a history grain, `where: {state: …}` on the `journey`
  grain.

## Semantics

### When a record is selected

A record is **selected** at an instant when, for every entry `L: X` of the unit's
`state`, the value X admits the record's state in lifecycle L as of that instant. Several
lifecycles AND-join. The state as of an instant is the last value of the `state__<L>`
series at or before it, the as-of winner where a corrupted bundle ties
([`derivations.md`](derivations.md) § Same-instant ties). Where the render reads records
cells (below), it is the cell. A lifecycle the record has never started has a NULL state,
so `[null]` selects the records that never started it, and `{not_in: X}` selects them too
unless X lists `null`. The admission test is the predicate value rendered by the one
rendering authority over the state as `VARCHAR`, so every value form means what it means
in `where` ([`row-predicates.md`](row-predicates.md)).

### A table holds the records selected at its horizon

The **horizon** is the instant a table presents: the tape's end for a one-shot export, a
window's cutoff under the incremental driver, T under playback's `state(T)`. At or past
the emit's `slice_at` the state is read from the records cells, before it from `history`,
as for every tracked column.

| Unit | Rows |
|---|---|
| source state table | The selected records of the kind, one row each, rendered as on any state table. A selected record deactivated at or before the horizon renders with `active = false`, as any soft-deleted row does |
| dimensional `records` grain (type-1 dim, fact) | The selected records |
| dimensional `records` grain, `scd: type2` | The selection picks *which records*; every version of a selected record renders |

- **Windows move rows.** Both units are delivered as snapshots (a source state table
  always is; a dimensional table with a `state` selector is, since its row set can
  shrink), so between two windows a record leaves one split table and appears in its
  sibling when its state changes.
- **A foreign key into a state-selected dimension** closes over the records selected at
  the horizon: a fact whose target is not selected then carries NULL, as for any target a
  dimension's selection leaves out ([`dimensional.md`](dimensional.md) § Foreign keys).

### An event unit shows a record entering and leaving

For a record and an instant *t*, compare whether it was selected just before *t* with
whether it is selected after *t*'s change. The stream renders an `op`, the source event
log an `event`:

| At *t* | Before | After | Stream | Source event log |
|---|---|---|---|---|
| created | — | selected | `c` | `create` |
| created | — | not selected | nothing | nothing |
| changed | not selected | selected | `c` (an **enter**) with the after-image at *t* | `create`, `[null, value]` for every audited non-NULL value |
| changed | selected | not selected | `d` (an **exit**) | `destroy`, `[value, null]` for every audited value non-NULL before *t* |
| changed | selected | selected | `u` when a property of the change scope changed | `update` |
| changed | not selected | not selected | nothing | nothing |
| deactivated | — | selected at *t* | `d`, after the `u` of any in-scope change at *t* | the change's `update`, if any, then the deactivation `update` |
| deactivated, the change at *t* leaving the admitted states | selected | not selected | one `d` | one `destroy` |
| deactivated, the change at *t* entering the admitted states | not selected | selected | `c`, then `d` | `create`, then the deactivation `update` |
| deactivated | not selected | not selected | nothing | nothing |

- **Enter and exit always fire**, whatever `only` / `ignore` say: they are the unit's row
  appearing and disappearing, not a payload change. Between two admitted states a `u`
  follows the change scope, so it fires only when `state__<L>` is in it.
- **The state series is read whatever the unit projects.** `state__<L>` appears in an
  after-image only when the unit selects it.
- **An exit looks like a deactivation.** Both are a `d` with the stream's ordinary
  tombstone. A consumer tells them apart by the record appearing on a sibling topic, as
  it would in a real system's change feed. The source log does tell them apart: an exit
  is a `destroy`, and a deactivation is the soft delete's `update`.
- **A record that comes back** gets a new `c` (or `create`) at each re-entry.
- **The order within one instant** is the fold's: creation, change, deactivation,
  reconciliation. Two source-log rows of one record at one instant carry consecutive
  `id`s only when no other record of the same `item_type` has an event then, since the
  log orders an instant's rows by event class before record.

A move between two units split by disjoint states is an exit on one and an enter on the
other at one instant: the delete and the insert a real application writes when it moves a
row between tables. Two source events sources over one kind are admitted when a common
lifecycle's entries are disjoint by the form rule ([`source.md`](source.md) § The event
log).

### The two renders agree

Applying a split stream's events up to T (upsert on `c`, `u` and `r`, delete on `d`)
yields exactly the live records, `active = true`, of the same split's source state table
at horizon T, at every T up to the tape's end. Both read the same as-of winner, and at
the tape's end both read the records cells, the stream through its closing `r`. Like
every replay-to-snapshot equality of the package it is conditional on the conditions
[`playback.md`](playback.md) § One event-time line, inclusive T declares, a duplicated
records row among them. `seek(T)` on the stream head applies the same reading: its
snapshot phase holds the records selected at T, and snapshot plus later events equals the
unseeked stream ([`stream-playback.md`](stream-playback.md) § Seek).

**Prefix stability.** Whether an event at *t* is an enter, an exit, a `u` or nothing
depends only on the series up to *t*. So a log's `id` and a stream's `seq` for an event
are the same in every window and under every entry point.

### Over a corrupted bundle

- **Selection reads what the bundle states.** A nulled state cell selects as NULL at the
  tape's end and a mutated one as its new value. A value outside the lifecycle's states
  is admitted by a `{not_in: X}` split and by no positive one, so the defective record
  lands in one unit of a split by X and its complement. A `history` defect moves the
  enters and exits.
- **Same-instant ties** expand into sub-events in tie order, each classified against its
  own state. A tie that leaves and re-enters the admitted states renders `d` then `c`,
  one that enters and leaves renders `c` then `d`, and the last event always agrees with
  the selection at that instant.
- **The closing `r`** at `slice_at` is classified against the records cells it carries:
  selected before and after, `r`; entering, `c`; leaving, `d`; neither, nothing.
- **A duplicated records row.** An event render classifies each copy on its own row. A
  table render selects records, not rows, so where copies disagree on a state cell, one
  admitted copy keeps every copy.
- **A dropped state column** makes the unit match no row with the absent-column notice,
  as an absent `where` key does ([`selection-spine.md`](selection-spine.md) § A column a
  corrupted bundle lacks).

## Invariants

1. **One reading.** A unit holds a record exactly while the record is selected, in every
   mode; a table and an event stream of one split agree at every horizon.
2. **Enter and exit are payload-independent.** They fire under every projection and every
   change scope.
3. **Prefix-stable.** No event's classification depends on state later than the event.
4. **Registry-checked.** No unit selects on a lifecycle its kind does not run, or on a
   state the lifecycle does not declare.
5. **A unit without `state` is untouched.** The fold with no selection is the
   unclassified fold, SQL text included.

## Validation Rules

| Error | When | Condition |
|---|---|---|
| `ValueError` | parse | `state` on a membership unit or on a dimensional grain other than `records`; an empty `state` mapping or key; a malformed value ([`row-predicates.md`](row-predicates.md)) |
| `StateLifecycleUnknown` | load | A `state` key is not a lifecycle of the unit's kind, or the kind is an engine kind |
| `PredicateValueOutsideDomain` | load | A value is not one of the lifecycle's states |
| `PredicateSelectsNothing` | load | A `not_in` covers every state and `null` |
| `StateColumnAsWhereKey` | load | A `where` key names the state column instead |

## Rationale

- **While it is in them, not ever entered, and not the time spent.** A
  `discharged_patients` table that kept everyone ever discharged would hold patients who
  are back in the emergency department, a current row under a name that contradicts it,
  and no operational system keeps one. The time spent in a state is a history table, one
  row per interval: the dimensional `journey` grain renders it
  ([`dimensional.md`](dimensional.md) § The journey grain). "While it is in them" is the
  operational pattern a student will meet, and the only reading under which a table and a
  change feed of one split agree.
- **Enter and exit, not the record's own events.** Rendering an entering record as a `u`
  and dropping a leaving one silently would leave a consumer that upserts by key holding
  rows that left long ago. A change feed shows a moved row as a delete on one table and
  an insert on the other.
- **A selector, not a `where` key.** Every other tracked column leaves "which rows match"
  without one answer, because its value at the horizon, at an event and at the tape's end
  differ. A lifecycle has a registry to check values against and a meaning for *moving*,
  so it gets a declared reading over time, and one spelling: the state column is refused
  as a `where` key.
- **No `state` on membership units.** A junction could select by its owner's state at a
  horizon, but an event render would have to emit `join` and `leave` events at instants
  no binding changed. Junctions split by role, or by a constant column of the owner.

## Boundaries

- **A tracked author enum does not split a unit.** An order `status` that is not a
  lifecycle has no registry and no `state` entry.
- **Base mode takes no selector.**
- **The `journey` grain's `state` is a column, not this selector.** It narrows intervals
  after they are formed.
- **Tier-1 playback selects atoms,** whole tables; splitting a kind is a shape's or a
  stream's job.

## Cost

The admission test adds one window pass over the events the fold already reads, and one
`history` series per selected lifecycle. On the security-logs emit, two topics splitting
`host` by one lifecycle's states (43,272 enters and as many exits of the admitted side,
843,512 events in all) stream at 0.97 GiB peak in 8.7 s (THP `madvise`) and agree with
the same split's source tables at four horizons, with zero mismatches.

## Related

| Document | Why |
|---|---|
| [`row-predicates.md`](row-predicates.md) | The value grammar `state` shares with `where` |
| [`selection-spine.md`](selection-spine.md) | The registry and domain check, and the form rule for disjoint entries |
| [`derivations.md`](derivations.md) | The state-selection derivation and the classified fold |
| [`source.md`](source.md) · [`streaming.md`](streaming.md) · [`dimensional.md`](dimensional.md) | The units that take `state` |
| [`stream-playback.md`](stream-playback.md) · [`playback.md`](playback.md) · [`incremental.md`](incremental.md) | The seeks, asks and windows the reading holds under |
| [`../migrations/lifecycle-selection.md`](../migrations/lifecycle-selection.md) | What a downstream consumer reads differently: nhs's journey table, moves on split streams, manifests and drip cursors |
