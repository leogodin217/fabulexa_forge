# Selection Spine

The mode-neutral row-selection device. A declared unit selects rows by value (`where`)
and by lifecycle state (`state`), and this module holds what every mode does the same way
with those selections: the **value check** each predicate value meets at load against the
emit's own declarations, the **form rule** that decides whether two selections can admit
one row, and the **spine** itself, a `record_id`-producing SELECT over a kind's records
that a unit narrows through. The spine serves both directions of one read: a
records-backed unit narrowing its own rows, and a membership unit reaching its **owner**
through the parent lookup, since a membership row carries no owner attribute.

**Source:** [`exporters/selection_spine.py`](../../src/fabulexa_forge/exporters/selection_spine.py);
the value check is the mode-neutral
[`predicate_values.py`](../../src/fabulexa_forge/predicate_values.py), which the corrupters
import too.
Tests: [`tests/exporters/test_predicate_checks.py`](../../tests/exporters/test_predicate_checks.py)
and [`tests/exporters/test_predicate_modes.py`](../../tests/exporters/test_predicate_modes.py)
(the value check),
[`tests/exporters/test_state_checks.py`](../../tests/exporters/test_state_checks.py)
(the `state` check),
[`tests/exporters/source/test_events_gate_forms.py`](../../tests/exporters/source/test_events_gate_forms.py)
(the form rule),
[`tests/exporters/source/test_where_plan.py`](../../tests/exporters/source/test_where_plan.py)
and [`tests/exporters/streaming/test_selection.py`](../../tests/exporters/streaming/test_selection.py)
(the spine in its two first consumers).

## Boundary

- **In:** a `Sidecar`, the sole `fork_path`, the subject kind (the kind whose records row
  a selection reads: the unit's kind, or a membership unit's owner kind), and the
  caller's predicate entries. A resolved entry (`WhereEntry`) carries the key as written,
  the side it reads (`owner` or `membership`), its column, the column's sidecar-declared
  DuckDB type, the config value verbatim and the value's typed form.
- **Out:** SQL text — one `SELECT "record_id" …`, or `None` when no owner entry
  restricts; one condition per membership-side entry; a membership events unit's kept
  row keys — and, from the checks, typed forms or a refusal. The module executes nothing
  and opens no connection.
- **Key gates are the caller's; value checks are shared.** Which columns are addressable
  differs by mode, so each mode gates its own keys and names its own refusals. What a
  value may be does not, so one function checks it and one error name reports it in
  every mode. Two refusals about keys are shared because they read the lifecycle
  registry alone: a state column as a `where` key, and an unknown lifecycle.
- **Forbidden imports.** It imports the reader, the value check, the shared SQL utilities and `errors` —
  never `exporters.source.*`, `exporters.streaming.*` or `exporters.dimensional.*`. The
  modes import this module; none reaches another through it.

## Semantics

### The value check

`check_predicate_value` is the one check of every predicate value in every mode:
`where`, `state`, `fk.where` and `other_where`. A corrupter's `target.where` reads one column
of several tables, so it goes through `check_predicate_over_tables`, the same check over each
([`corrupters.md`](corrupters.md) § Validation Rules). It runs at load, before any SQL, reads
the sidecar's declarations and never the rows, and reads the same declarations on a
corrupted bundle as on a clean one (`corrupt` forwards the registries verbatim). It casts
every non-null element to the column's declared type, checks it against the column's
**declared domain**, and returns the value's typed form.

| Column | Declared domain | Declaration read |
|---|---|---|
| `prop__<p>` with an `enum_domains` entry | its values | `enum_domains[kind][p]` |
| numeric `prop__<p>` with `min` and / or `max`, no enum entry | the closed range | the column's `min` / `max` |
| `origin` | the type's origin ids, in position order; the single value `engine` on an engine kind | `types[kind].origins` |
| `ref_kind__<p>` | the kinds `<p>` can reference; an empty list is a declared, empty domain | the sibling column's `references_kinds` |
| `member__<f>__kind` | the kinds the field can reference | the column's `references_kinds` |
| `elem__lifecycle` of a roles collection (`roles__bound`, `roles__output`) | the owner type's lifecycles | `types[T].lifecycles` |
| a lifecycle L in `state` | L's states | `lifecycles[L].states` |
| `value` of `history` rows of one property: a history grain's, or an `elapsed`'s `other_where` that leaves one property | that property's own domain (its enum entry, or its range) | as `prop__<p>` |
| a journey grain's `lifecycle` / `state` | the grain's `lifecycles`; the union of their states | the config, itself checked against the registry |
| any other column (`origin_number`, `member__<f>__id`, another `elem__<f>`, a journey's `run`, a payload with neither declaration) | none: the cast alone | — |

| Outcome | Result |
|---|---|
| An element the type cannot hold, a number outside its type's range or with more digits than its precision included | `PredicateValueUncastable` |
| An element outside the domain, inside a `not_in` too | `PredicateValueOutsideDomain` |
| A `not_in` whose inner value covers every value of a closed domain and `null` | `PredicateSelectsNothing`: the unit would be empty by declaration |
| `null`, on any column | Accepted. `[null]` over a column declared `nullable: false` selects nothing on a conformant emit and finds injected NULLs on a corrupted one |
| A declared value no row holds | Accepted; the unit is simply empty. One config serves a family of emits |

A refusal names the config path the author wrote (`source.tables[<name>].where.<key>`,
`source.events.sources[<i>].state.<L>`, `streams[<name>].where.<key>`,
`dimensional.tables[<name>].source.where.<key>`), the element, what the domain is, its
declared values and the close match. The values are listed in declared order, at most 40,
with the remainder counted; the close match is `difflib`'s best at its default cutoff, so
one input always gives one message:

```
source.tables[ed_patients].state.ed_attendance:
  'arived' is not a state of lifecycle 'ed_attendance' (type patient).
  Declared values: arrived, triaged, assessed, diagnosed, discharged_home, admitted.
  Did you mean 'arrived'?
```

**The `state` check.** `check_state_selection` resolves each `state` key against the
subject kind's lifecycles and checks its value over the lifecycle's states as `VARCHAR`.
A key the kind does not run, or any key on an engine kind, is `StateLifecycleUnknown`,
naming the kind's lifecycles (or that it runs none) and the close match.
`refuse_state_column_where_key` refuses `prop__state__<L>` as a `where` key
(`StateColumnAsWhereKey`); every mode calls it before its creation-constant gate and its
absent-column rule, so the author is pointed at `state` first.

### The form rule: when two entries are disjoint

Source's event log must never audit one item twice at one instant, so it asks whether two
selections can admit the same record ([`source.md`](source.md) § The event log).
`predicates_disjoint` answers for two entries on one column, or one lifecycle, from their
typed forms: the typed elements (`null` a member when listed) and whether the entry is a
`not_in`.

| Entry A | Entry B | Disjoint exactly when |
|---|---|---|
| positive | positive | they share no element, `null` included: `[a, null]` and `[b, null]` overlap |
| positive | `{not_in: Y}` | every element of A is an element of Y |
| `{not_in: X}` | `{not_in: Y}` | never |

Elements compare as typed values, never as written strings: `'5'` and `'05'` on a
`BIGINT` are one value. The rule consults no domain and no row, so it is exact on an open
domain and a closed one, and on every bundle: two `not_in`s both admit a value outside
both lists, which a corrupted bundle can hold even over a closed domain. Rows are never
selected through a typed form; every render compiles the config value itself through the
rendering authority ([`row-predicates.md`](row-predicates.md)).

### The spine relation

`build_selection_spine_sql` composes the kind's records relation and filters it by the
conjunction of the caller's owner-side entries — one `render_predicate_condition` per
entry, AND-joined. With no owner-side entry the result is `None`, the caller's signal
that every row is in scope, and the reason an unnarrowed export composes no join at all
rather than a tautological one.

The relation is **fan-out-free**: a semi-join against it can only remove rows, never
multiply them. This is what lets a membership unit narrow by owner without changing its
own cardinality.

The relation is **horizon-free**: it reads current records cells only. That is sound
because the gates of its callers admit only creation-constant columns on this side, whose
value is identical at every horizon. So the satisfying set is one set for the whole tape:
the same rows under a full export, under every incremental window, and at every event
time. A selection over a lifecycle's state is not horizon-free and does not pass through
the spine; [`state-selection.md`](state-selection.md) says how it is read.

### The parent lookup

A membership unit's rows carry no owner attributes. Its owner-side entries evaluate
against the owner: the caller passes the **owner** kind, and the spine's `record_id`
column is the owner id the membership rows' owner column joins to. It is the identical
relation a records-backed narrowing composes, read from the membership side. Source
junctions and membership events sources, membership streams and the dimensional
`membership` grain (its foreign-key population included) all read owners this way.

The lookup is for selection only. No owner attribute is projected into the unit's
columns, and the membership surface — interval columns, element fields, member pairs — is
untouched by it.

### The membership row's own columns

A membership unit's element and member entries (`elem__<f>`, `member__<f>__kind`,
`member__<f>__id`) read the membership row itself. A table narrows its rows by
`membership_row_conditions`. A membership events unit narrows its events by the row key
`(record_id, join_index)` of the rows those conditions keep
(`build_membership_row_selection_sql`), and a join and its leave share that key, so the
pair is kept or dropped together. Owner-side and membership-side entries AND-join.

### A column a corrupted bundle lacks

On a marked bundle, a `where` key or a `state` entry whose column a `schema_drift` dropped
makes the unit match no row, with one `column-absent-from-corrupted-bundle`
[notice](notices.md), in every mode. `matching_no_row_sql` is the compiled form: the
unit's columns, no row. On an unmarked bundle the mode refuses the name.

## Invariants

1. **One value check.** Every predicate value of every mode is checked by
   `check_predicate_value` against declarations read from the sidecar alone, and a
   refusal has one name in every mode.
2. **`null` is in every domain.**
3. **The form rule reads forms alone.** Its verdict never depends on a domain or a row.
4. **Fan-out-free.** The spine never multiplies the composing unit's rows.
5. **Horizon-free.** The spine reads current records cells only, and its callers' gates
   admit only creation-constant columns, so the satisfying set is identical at every
   horizon and in every window.
6. **No no-op composition.** When no entry restricts, the caller composes no join.
7. **One rendering authority.** The module renders no condition of its own over a config
   predicate.
8. **Mode-neutral.** No `Source*`, `Stream*` or dimensional error is raised here.

## Rationale

- **An out-of-domain value is refused, not reported.** The domain is fixed for the run
  and a value outside it can appear in no clean row, so the value is a typo or a stale
  name, and a notice beside an empty table at exit 0 is how a typo ships. All modes
  refuse alike, so one config value means one thing. A declared value that no row holds is
  different: the run may simply not have produced it.
- **Elements inside `not_in` are checked too.** A typo in an exclusion excludes nothing
  and ships every row, which is worse than an empty table.
- **The check reads declarations, never rows.** One config serves a family of emits, and
  a check over rows would refuse it on the member that did not produce a value.
- **The form rule, not a domain expansion.** Most `where` columns have open domains,
  where no expansion exists, and on a closed domain the form rule gives the expansion's
  answer. One rule decides every entry.
- **One relation, not one per mode.** Every mode needs the identical fan-out-free,
  horizon-free owner lookup resting on the identical gate guarantees. A per-mode sibling
  would be a second place for the horizon argument to drift, and the argument is the
  whole reason the lookup is safe.
- **Key gates stay per mode.** Source and streaming gate on creation-constancy over every
  records key, dimensional's `records` grain does not, and each names its errors in its
  author's vocabulary. The small duplication of the gate walk is the price of that.
- **`None` rather than a tautology.** Returning a `WHERE TRUE` spine would make every
  export pay a join to express "no selection".

## Forward constraints

- **A role name has no declared domain.** The contract lists no role names for a roles
  collection, so `where: {elem__role_name: drivr}` passes the value check and selects no
  row at exit 0, the one silent typo this check leaves open on the split it is most
  written for. Reading the names from rows is not an option (§ Rationale), and forge
  invents no list. Retirement trigger: the contract declares each roles collection's role
  names (vault finding
  `the-contract-does-not-list-a-roles-collection-s-role-names-so-a-consumer-cannot-check-a-role-name-predicate`,
  composite's); the domain table then gains one row and nothing else changes.

## Boundaries

- **It executes nothing.** It returns SQL text; the caller composes it.
- **The spine carries no horizon parameter.** Its horizon-invariance is established by
  the callers' gates. A selection over a value that changes owes its own answer to the
  as-of-which-instant question, as `state` does.
- **It is not the predicate grammar.** The value forms, their well-formedness and their
  rendering belong to [`row-predicates.md`](row-predicates.md).

## Related

| Document | Why |
|---|---|
| [`row-predicates.md`](row-predicates.md) | The value grammar, the keys of each unit, and the one rendering authority |
| [`state-selection.md`](state-selection.md) | What `state` selects, at a horizon and over events |
| [`source.md`](source.md) | The creation-constant gate, the owner lookup, and the events-source disjointness gate that reads the form rule |
| [`streaming.md`](streaming.md) | The same gate per stream, owner-scoped for a membership stream |
| [`dimensional.md`](dimensional.md) | The per-grain value checks, and the `membership` grain's owner keys |
| [`notices.md`](notices.md) | The absent-column notice |
| [`reader.md`](reader.md) | The records and membership relations the module composes |
| [`slice-only.md`](slice-only.md) | The unknowable-past policy the callers' constant gate subsumes |
