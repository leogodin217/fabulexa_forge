# Config Row Predicates

Every declared output unit of the dimensional, source and streaming modes selects its
rows with one grammar. A **unit** is one output a config declares: a source `tables`
entry, a source `events.sources` entry, a streaming `streams` entry, or a dimensional
`tables` entry. A unit's `where` maps column names to **predicate values**, and a unit
over records also takes `state`, which maps a lifecycle's name to a predicate value over
its states ([`state-selection.md`](state-selection.md)). A predicate value is a value, a
list of values that may name `null`, or the complement `{not_in: …}`; entries over
distinct keys are AND-joined. This doc owns that grammar: the value forms and their
meaning, which side of a unit each `where` key reads, the literal typing, the one
compile path every surface routes through, and the operator set the grammar stops at.
The checks a value meets at load (castability, the declared domain) belong to
[`selection-spine.md`](selection-spine.md).

**Source:** [`render_predicate_condition`](../../src/fabulexa_forge/_sql.py) (the
rendering authority) and
[`PredicateValue`](../../src/fabulexa_forge/config/models.py) (the value type carrying
the well-formedness rule). Tests:
[`tests/test_sql.py`](../../tests/test_sql.py) for rendering,
[`tests/config/test_predicate_value.py`](../../tests/config/test_predicate_value.py)
for the parse rule,
[`tests/exporters/test_predicate_modes.py`](../../tests/exporters/test_predicate_modes.py)
for the one meaning in every mode, and
[`tests/exporters/dimensional/test_where_per_grain.py`](../../tests/exporters/dimensional/test_where_per_grain.py)
and [`tests/exporters/test_role_split.py`](../../tests/exporters/test_role_split.py)
for the keys.

## Boundary

- **In:** one predicate entry — a column name, its value, and the column's DuckDB type
  as the sidecar declares it. Plain values only: the authority takes no config object
  and no `Sidecar`, so the derivations layer can compose it without importing the
  exporters.
- **Out:** one SQL condition, safe to AND-join with its siblings.
- **Refusals:** `ExportError` when the column's type is not one the shared typed-literal
  renderer recognizes. Malformed values never reach the authority: they are parse-time
  failures.
- Resolving a predicate column's type belongs to the relation builder that knows the
  table; the authority receives the type as an argument and never reads a sidecar.

## Semantics

### The predicate surfaces

| Surface | Mode | Key reads |
|---|---|---|
| `tables[].source.where` | dimensional | the grain's own row (§ Keys) |
| `tables[].source.state` | dimensional, `records` grain | a lifecycle's state ([`state-selection.md`](state-selection.md)) |
| `fk.where` | dimensional | the membership row a `via: membership` edge resolves through |
| `derived.elapsed.other_where` | dimensional | the counterpart row of an elapsed correlation |
| `tables[].where`, `events.sources[].where` | source | the unit's records row, or its membership row and owner |
| `tables[].state`, `events.sources[].state` | source, over records | a lifecycle's state |
| `streams[].where` | streaming, both stream shapes | as source |
| `streams[].state` | streaming, kind streams | a lifecycle's state |

### The predicate value

| Value as written | Selects the rows whose column value | Rendered condition |
|---|---|---|
| `v` (a scalar) | equals `v` | `"c" = lit(v)` |
| `[a, b]` | equals one of the elements | `"c" IN (lit(a), lit(b))` |
| `[null]` | is NULL | `"c" IS NULL` |
| `[a, null]` | equals `a` or is NULL | `("c" IN (lit(a)) OR "c" IS NULL)` |
| `{not_in: X}`, X any form above | is not selected by X, NULL rows included unless X lists `null` | `(<X's condition>) IS NOT TRUE` |
| `null` alone, or a key with no value | refused at parse time | — |

**`not_in` is the exact complement.** For every column and every positive value X, each
row is selected by exactly one of X and `{not_in: X}`, so two units split that way cover
every row once, NULL rows included. SQL's `NOT IN` drops NULL rows silently; this
grammar keeps them, and an author who wants them out names `null` in the exclusion:
`{not_in: [discharged, null]}`. The complement is of the rows, not of a declared domain:
on a corrupted bundle, a value a defect put outside the column's declared domain is
selected by `{not_in: X}`, so the defective row lands in exactly one unit of the split,
where it shows.

**NULL is a member of the set, written `null` inside a list.** A bare `null` is what YAML
makes of a key written with no value and of a value commented out
(`prop__staff_type:  # nurse`), so it is refused, with the message "write `[null]` to
select NULL". A half-edited predicate therefore never selects the NULL rows unnoticed.

**Elements are text.** A scalar or list element is written as a YAML string, whatever the
column's type: a number is quoted (`origin_number: '3'`), and the cast to the column's
type is forge's (§ Literal typing).

**Composition.** Entries over distinct keys AND-join, in the config's key order, and
`where` and `state` on one unit AND-join with each other. A mapping key appears once and
its value carries the alternatives.

### Keys: which side a `where` key reads

A key is a column name, and its spelling says which side of the unit it reads:

| Unit | Key | Reads | Admitted |
|---|---|---|---|
| over records: a source state table or records events source, a kind stream, the dimensional `records` grain | `prop__<p>`, `origin`, `origin_number`, `ref_kind__<p>` | the subject's records row | source and streaming: creation-constant columns only. Dimensional: any records column but a `slice_only` one |
| over a membership table: a source junction or membership events source, a membership stream, the dimensional `membership` grain | `prop__<p>`, `origin`, `origin_number`, `ref_kind__<p>` | the **owner's** records row, through the parent lookup ([`selection-spine.md`](selection-spine.md)) | creation-constant columns only, in every mode |
| the same | `elem__<f>`, `member__<f>__kind`, `member__<f>__id` | the membership row itself | always: an element or member value is fixed for the row's life, so it reads the same at every horizon and every event |
| dimensional `history_point`, `history_interval` | `value` (the only key) | the history row's value; the value held over the interval | always |
| dimensional `journey` | `lifecycle`, `state`, `run` | the journey row's own columns | always |

A **creation-constant** column is one fixed when the record is created: a
`temporal_class: constant` property, `origin`, `origin_number`, or the kind column beside
a `constant` any-kind reference.

| Key | Result |
|---|---|
| `prop__state__<L>`, the state column of a lifecycle the subject kind runs, on any unit and in `other_where` | `StateColumnAsWhereKey`, naming the `state: {L: …}` to write. A lifecycle's state is read only through `state`, so it is always checked against the lifecycle registry and always has one reading over time |
| A structural membership column (`fork_path`, `record_id`, `join_index`, `joined_sim_time`, `left_sim_time`), a bare property name, an unknown name; and, behind a creation-constant gate, an identity or lifecycle-mechanism column of the records row | The mode's unresolved-key error |
| A records-side key that is not creation-constant, where the gate asks for one | The mode's own error: `SourceWhereNotConstant`, `StreamWhereNotConstant`, `MembershipOwnerWhereNotConstant` (dimensional) |

On the interval grains (`history_interval`, `journey`) the intervals are formed over the
whole series first and narrowed after. A kept interval therefore ends at the series' next
change, whatever that change is, and `where: {value: v}` is the time spent in `v`.

`fk.where` takes the membership row's columns only, since its edge already starts at the
owner. `other_where` takes the grain table's columns and must name at least one.

### Rendering

Every condition compiled from a config predicate value, `state` entries included, is
rendered by `render_predicate_condition`. No surface renders `=`, `IN`, `IS NULL` or a
complement over a config predicate itself, and there is no second implementation of the
forms to drift. The choice reads only the value's **form**, never a list's length and
never the column: a one-element list renders `IN`. Element order is preserved in the
rendered list; two configs differing only in element order render different SQL text and
identical output. The predicate column is quoted through the shared identifier helper,
so a name carrying a quote cannot break out of the identifier position.

The invariant is scoped to *config* predicates. Engine-internal scoping conditions
(`fork_path`, `kind`, `property`) keep their own raw-literal rendering, and semi-join
`IN (SELECT …)` constructs are not config row predicates.

### Literal typing

Each non-null element is cast independently to the predicate column's DuckDB type as the
sidecar declares it, through the one shared typed-literal renderer. Every mode evaluates
the same cast at load and refuses an element the type cannot hold
(`PredicateValueUncastable`, [`selection-spine.md`](selection-spine.md) § The value
check), so no rendered `CAST` fails in the middle of an export.

A lifecycle's states, and a journey's `lifecycle` and `state`, are `VARCHAR`; a journey's
`run` is `BIGINT`. The history grains' `value` is the one key whose check type and render
type differ. `history.value` is `VARCHAR` by contract, so the condition renders against
it as `VARCHAR`, the untyped comparison that column needs; castability and the domain
read the history property's own declaration, since `value` holds that property's values.
Raw-literal behavior is a *caller's* type choice, not a mode of the authority: there is
no bypass, no `raw` flag and no second function.

An unrecognized type is refused, naming the type, rather than falling back to a
`VARCHAR` literal, which would quietly match nothing. So a predicate on a `BLOB` column,
or on a producer-custom array or struct column, is an `ExportError`. Parameterized types
are admitted by an **anchored** grammar (digits-only arguments, nothing after the closing
paren), never by prefix, so a sidecar-supplied type string cannot close the `CAST` and
append SQL.

### The unknowable-past gate

The `slice_only` refusal ([`slice-only.md`](slice-only.md)) reads a predicate column's
class, never its value, so the value's form is irrelevant to it. Dimensional's
`records`-grain keys and `other_where` keys fall inside its population. A creation-constant
gate is stricter and subsumes it: such a key must be `constant`, so `slice_only` and
`tracked` keys alike are refused with a message naming the class. Element and member
columns, and `history.value`, carry no `temporal_class` and are outside the population.

The creation-constant gate is what makes a unit's rows the same at every horizon under a
mode that reconstructs state at one, and the same at every instant under a mode that
replays the tape. `state` is the one selector that reads a changing value, with a reading
over time of its own ([`state-selection.md`](state-selection.md)).

## Invariants

1. **One rendering authority.** Every condition compiled from a config predicate value,
   on every surface of every mode, is rendered by `render_predicate_condition`.
2. **The complement is exact.** For every column and positive value X, each row is
   selected by exactly one of X and `{not_in: X}`, a NULL row by `{not_in: X}` exactly
   when X does not list `null`.
3. **One well-formedness rule, carried by the type.** The parse rules are attached to
   `PredicateValue`, not to the models that use it, so every field declared with that
   type carries them, as the value type of a mapping included, where they apply per entry.
4. **A predicate value is never empty and never a bare `null`**, so no surface renders a
   degenerate `IN ()` and no surface reads a missing value as a NULL test.
5. **Typing is sidecar-resolved and total.** Every element is cast to the predicate
   column's declared type; a type the shared renderer does not recognize is refused.
6. **Rendering is form-determined.** The condition's shape reads only the value's form.

## Validation Rules

Parse-time, carried by `PredicateValue`
([`config/models.py`](../../src/fabulexa_forge/config/models.py)), reported at the
offending entry's path:

| Condition | Result |
|---|---|
| A bare `null` (a key with no value included), inside `not_in` too | `ValueError`: "write `[null]` to select NULL" |
| An empty list, `{not_in: []}` | `ValueError` — an empty predicate selects nothing; omit the entry or the table |
| A repeated element, two `null`s included | `ValueError`, naming the repeated element |
| `{not_in: {not_in: …}}`, or a `not_in` mapping with another key | `ValueError` |
| `other_where` is an empty mapping | `ValueError` — the required predicate mapping must name at least one entry |
| Dimensional `source.filter` or `source.value` | `ValueError` naming the spelling to write: `where: {…}`, `where: {value: …}` |
| A history grain's `where` with a key other than `value`; a journey grain's with one outside `lifecycle`, `state`, `run` | `ValueError` |

Load-time, against the sidecar: the value check every mode shares
(`PredicateValueUncastable`, `PredicateValueOutsideDomain`, `PredicateSelectsNothing`)
and the state-column refusal are [`selection-spine.md`](selection-spine.md)'s; which
columns a key may name is each mode's ([`dimensional.md`](dimensional.md),
[`source.md`](source.md), [`streaming.md`](streaming.md) § Validation Rules).

## Rationale

- **One word and one grammar in every mode.** A student who has narrowed a source table
  can narrow a stream or a fact. A key's spelling already says which side it reads (a
  role is an element field's value, a side is a column prefix), so a nested selection
  block with explicit axes would re-spell what the key says and add a level to learn. A
  mode adding a predicate surface adds a *gate* on which columns are addressable, never
  a second value grammar.
- **The complement includes NULL because a split needs it to.** Under SQL's `NOT IN` a
  split by X and by its complement loses the rows whose column is NULL, and nothing
  says so. An author excludes NULL by naming it. A student who carries the rule to SQL
  meets the difference, so the docs state it wherever `not_in` appears.
- **`[null]`, not a bare `null`.** YAML gives one value to a deliberate null and to an
  unfinished line, so a bare `null` cannot tell the two apart, and the unfinished one
  would ship an empty unit at exit 0. An explicit atom (`{is_null: true}`) would open a
  second sub-grammar for one value. `[null]` cannot be written by accident and keeps
  one idea: a predicate value is a set of values, and NULL is a member you name.
- **`not_in` is the one negation.** It matches the operator the producer's own scenario
  conditions use, which the same authors write.
- **Conjunction, equality and set membership only.** No range predicate and no
  disjunction across columns has a case in hand (Principle #8).
- **Duplicates are rejected, not deduplicated.** A repeated element in a hand-written
  list is a typo or a copy-paste error, and naming it is more useful than absorbing it.
- **Element and member columns need no gate.** The gate exists because a records column
  can change; a membership row's element and member values cannot. They are also the only
  way to split one collection by role.
- **The authority takes a type, not a sidecar.** Keeping type resolution with the
  relation builder that knows the table is what lets the derivations layer compose the
  authority while staying pure and anti-weld
  ([`derivations.md`](derivations.md) § The layer contract).

## Forward constraints

- **A wider corrupter selector takes this grammar.** The corrupter's `where` matches one
  exact value, so one outage over nine lifecycles is nine operations (vault finding
  `the-corrupter-s-where-filter-matches-exact-values-only-so-one-outage-over-nine-journeys-needs-nine-operations`).
  A design that widens it reuses `PredicateValue`, the rendering authority and
  `check_predicate_value`, which takes a declared domain the caller builds: a corrupter
  key such as `kind` or `property` has a registry list for a domain, not a column's
  declaration. It decides two things of its own: how a list or a `not_in` becomes the
  concrete targets `defects.json` names, and whether a pattern over property names
  belongs in its grammar. Retirement trigger: that design lands.

## Boundaries

- **The base mode carries no row predicate.** Its contract is "every records kind, one
  flat table".
- **The corrupter's row selector is a separate grammar.** It names rows to *damage* by
  exact match, and an operation's declared impact is computed from what it matched
  ([`corrupters.md`](corrupters.md)).
- **No generic tracked key in source and streaming.** A tracked column's value at the
  horizon, at an event and at the tape's end select different rows. Only a lifecycle's
  state has a declared reading over time, through `state`; a tracked author enum does not
  split a stream.
- **A membership-grain `fk.where` is refused.** When a table's own grain is
  `membership`, a plain `via: membership` foreign key reads the member id off the grain
  row itself; there is no separate edge to narrow, and `source.where` narrows the grain's
  rows. The point-in-time form (`as_of`) correlates its own membership subquery and keeps
  `where`.
- **`init` proposes no predicate value.** A property that would split a kind's rows is
  not mechanically distinguishable from any other enum property, so a proposed value
  would be an invention.
- **Playback has no predicate surface of its own.** Tier 1 selects atoms, whole tables.
  Tier-2 shaped playback and stream playback bind a declared config, so its predicates
  transit verbatim ([`playback.md`](playback.md),
  [`stream-playback.md`](stream-playback.md)).

## Related

| Document | Why |
|---|---|
| [`selection-spine.md`](selection-spine.md) | The value check, the declared domains, the form rule for disjoint entries, and the relation owner keys are read through |
| [`state-selection.md`](state-selection.md) | The `state` selector: its reading at a horizon and over events |
| [`dimensional.md`](dimensional.md) | The dimensional grains the keys read, and the rules over them |
| [`source.md`](source.md) | The creation-constant gate, and the events-source disjointness rule |
| [`streaming.md`](streaming.md) | The same gate over a stream's subject kind |
| [`reader.md`](reader.md) | The faithful-read builders that resolve each predicate column's type and compose the authority |
| [`derivations.md`](derivations.md) | The membership edge, the state selection and the versioned intervals on the predicate's path |
| [`slice-only.md`](slice-only.md) | The per-column unknowable-past refusal over predicate keys |
| [`config-docstrings.md`](config-docstrings.md) | The docstring convention `PredicateValue` and the predicate-bearing models follow |
