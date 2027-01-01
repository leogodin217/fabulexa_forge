# Where References Point

Every file-writing export states, for each of its columns whose value names a row of
another table, or that a query table's author links to another table's column, where that
value points: the output table, the column it equals, the rows the statement speaks of,
and whether a value may have no row there. Each mode's plan
knows its own edges, so the plan is what states them: a resolver per mode reads the
finished plan, the engine stamps the answer on every compiled table, and the README
("joins"), the manifest (`columns[].references`) and the calendar's range guard read that
one answer. This doc owns the meaning of an entry, how each mode resolves its entries,
what a range export changes, and the gate that tests the claim on the exported rows.

**Source:** `ColumnReference` and `ReferenceCondition` in
[`exporters/query_spec.py`](../../src/fabulexa_forge/exporters/query_spec.py); the
resolvers in
[`exporters/source/references.py`](../../src/fabulexa_forge/exporters/source/references.py),
[`exporters/base/references.py`](../../src/fabulexa_forge/exporters/base/references.py)
and
[`exporters/dimensional/references.py`](../../src/fabulexa_forge/exporters/dimensional/references.py);
`mark_range_partials` in
[`incremental/driver.py`](../../src/fabulexa_forge/incremental/driver.py); the gate,
[`tools/qa/refs_resolve.py`](../../tools/qa/refs_resolve.py). Tests: one
`test_references.py` per mode under [`tests/exporters/`](../../tests/exporters/);
[`tests/exporters/test_references_on_rows.py`](../../tests/exporters/test_references_on_rows.py),
which proves every entry of every `init` proposal and export recipe on the rows it
speaks of (a full export, after each `--next` window, a range); and
[`tests/qa/test_refs_resolve.py`](../../tests/qa/test_refs_resolve.py).

## Boundary

- **In:** the finished plan alone. Source reads each unit's resolved edges, delivered
  columns, kind labels and selection, and the event log's sources; base its reference
  keys and each table's renames; dimensional the resolved table declarations and the key
  election.
- **Out:** per output table, a map from output column to its references, with no entry
  for a column that has none to state. It travels on `QuerySpec.references` and
  `TableReport.references`.
- **Never read:** rows, SQL, or the materialized schema. An entry is what the config
  says, not what the data shows.
- **No refusal.** The resolvers run on a plan that has passed its checks. A reference
  that cannot be stated is left out, never refused.

## Semantics

### What an entry says

A column has a list of entries, each one place its value may point:

| Part | Meaning |
|---|---|
| `table` | an output table of the same export |
| `column` | the column of that table the value equals; `null` when the table delivers none |
| `when` | `null`, or a delivered column of the referencing table and the text it prints: the entry speaks only of the rows holding it |
| `partial` | `true` when a value may have no row there even in an export of clean data |

In an export of clean data, every non-`NULL` value in the rows an entry speaks of has a
row in `table`, unless `partial` is true. An export of a corrupted bundle states the same
entries, apart from tables and columns the corruption removed, and its rows may break
them: finding that is the exercise.

Entries come in declared target order, then output table order; the change log's in
source order, then output table order. A column's entries are distinct.

### Source

| Column | Entries |
|---|---|
| A fixed reference to kind K | one per state table of K, for every row |
| An any-kind reference whose kind column the table delivers | one per declared target kind and state table of that kind, `when` the kind column prints that kind (its label under `kind_labels`) |
| An any-kind reference whose kind column is not delivered, one declared target | as a fixed reference |
| The same, several declared targets | none |
| An any-kind reference that declares no target | none: every value is `NULL` |
| A junction's owner column | as a fixed reference to the owner's kind |
| A junction's member id | as an any-kind reference |
| The change log's `item_id` | per item type, the state tables that hold its items (below), `when` `item_type` is that item type |

`column` is the target's identity column, which every state table delivers in the key
style each reference to its kind uses. An entry is `partial` when its target table
selects rows with `where` or `state`. A target kind with no state table in the export
adds no entry.

**The change log.** A log that splits one kind into two item types usually sits beside
two tables split the same way, so an item type points at the table that holds its items:

| The item type is logged by | Entries |
|---|---|
| one records source, and some state table of its kind selects the same records: the same `where` and `state` entries, in any order, none on either side included | each such table and no other; `partial` only under `state`, since an item that left the selection stays in the log and leaves the table |
| anything else: several sources, a membership source, no table selecting alike | every state table of the kind (for a membership source the owner's), each `partial` when it selects rows |

"In any order" covers the entries, not the values inside one entry's list: `[a, b]`
against `[b, a]` does not count as the same selection, and falls to the second row.

### Base

A reference's id column points at the target table's id column, and its number column at
the target's number column. A type that elects its number ships no id column: a fixed
reference to it carries the number alone, and an any-kind reference's id column points at
that type's number column. An any-kind reference's entries carry `when` on its kind column;
one that declares no target has none, and an excluded kind adds no entry.
`partial` is always false in the plan: a base table is whole in every delivery.

### Dimensional

An `fk` column has one entry: its dimension, and the dimension's column carrying the
identity the `fk` renders ([`key-election.md`](key-election.md)), one in the dimension's
`key` preferred. `column` is `null` when the dimension projects no such column, which an
explicit `target_key` allows. It is never `partial` in the plan: an `fk` to a record the
dimension leaves out is already `NULL`. An `fk` whose dimension the compile does not
deliver has no entry. A `date_ref` column points at `dim_date.date_key`, and a column is a
calendar key exactly when one of its references names that table **and** that column: without
a `date_dimension` block, `dim_date` is a name an author may give a table of their own.
A `correlation` column has no entry, since forge does not resolve it.

Dimensional references are stamped after the whole compile is resolved, because a
dimension may be declared after the fact that names it, and because the key column must
come from the dimension as delivered.

### Windowed exports

| Delivery | Entries |
|---|---|
| `--next` | the full export's. The target holds everything delivered so far, and a value names a row delivered by its own window or an earlier one; under CSV that holds for the folders put together as the README says |
| `--from` / `--to` | the full export's, with `partial` true wherever the target table was delivered by `append` or `upsert`, since it holds only the period's rows. Source state tables, base tables and type-1 dimensions are delivered whole, so in practice this marks keys into dimensions with history |

The `--next` reading relies on the bundle's producer: no reference names a record created
later than the row that holds it. `validate` does not check that, and a bundle that breaks
it is still conformant; there an early window can hold a value with no row under an entry
that is not `partial`, and the value resolves once the later window lands.

### The reference gate

`refs_resolve.py <config.yaml> <dataset.duckdb> [--manifest <manifest.json>]` proves
references on a finished dataset, without importing forge. It runs two checks and keeps
them apart: the config check works each dimensional `fk`'s key column out by itself, and the
manifest check tests what the exporter claims, `dim_date` included.

| Manifest entry | Verdict |
|---|---|
| names a table or a column the dataset lacks, `partial` or not | fails: the manifest claims what is not there |
| has a `column`, `partial` false | every distinct non-`NULL` value in the rows `when` selects has a row in the target; fails on an orphan. Compared as the README tells its reader to join ([`companion-artifacts.md`](companion-artifacts.md)): one type by DuckDB's `=`, two types as text, and on a query table two numbers, or two of a day and a time without a zone, by `=` too. An instant with a zone has the text of the zone in the manifest's `anchor`, on every computer |
| `partial`, or no `column` | counted and reported; its values never fail |

| Exit | When |
|---|---|
| 0 | every edge that can be checked holds; an export whose only entries are `partial` counts, since it declares an edge |
| 1 | a check failed. It outranks an unreadable input |
| 3 | could not gate: the dataset or the manifest is missing or unreadable, the manifest is of a version the gate does not know, lacks the shape that version has, or names a time zone DuckDB does not know |
| 4 | neither the config nor the manifest declares an edge |

`run_gates.sh` always passes the manifest, at the path the companion naming rule gives it,
so a dataset without its manifest reads `UNGATED`. The merge-gate matrix records the gate
on a corrupted bundle's export without counting it
([`../PROCESS.md`](../PROCESS.md)).

## Invariants

1. **A reference is never a guess.** Every entry comes from an edge the plan resolved. An
   edge that would join wrong rows is not stated.
2. **One statement.** The README, the manifest and the range guard read the entries the
   plan stamped; nothing derives them a second time.
3. **A clean entry holds.** In an export of clean data, an entry that is not `partial` has
   a row for every non-`NULL` value it speaks of, under the producer guarantee named in
   § Windowed exports. A clean bundle's references each name an existing record of a declared
   kind (C17), and so does a membership's member (C10); forge renders both ends in one key
   style; a table that selects no rows ships every record of its kind. So a false entry can
   only come from a wrong resolver, which the row tests and the gate would show.
4. **Named as delivered.** `table`, `column` and `when` hold output names and printed
   values, after renames and kind labels.
5. **Pure.** The entries are a function of the plan and, for a range, of each table's
   delivery.

## Rationale

- **A list of objects with a target column, not a table name.** Of the 230 reference
  columns in the 17 published exports, which state 260 entries, 11 of source's 40 and 17 of
  base's 38 have a condition or several tables. A single table name could state none of
  those: the change log, every any-kind column and every kind split over two tables would
  read as "nothing known". One edge list at the manifest's top level would separate an edge
  from its column.
- **`partial` is stated because a loader acts on it.** Where it is `true`, a foreign-key
  constraint would fail. Where it is `false`, one may be declared, but for a query
  table's link: that may lead to a column that is not unique, and a database takes no
  constraint onto one. A range export's keys into a dimension with history name
  versions that are not in the file, so a loader that declared the constraint would fail. A
  general note that a range is incomplete would leave the consumer to work out which tables
  it means, and leaving the entry out would hide a join that works once the range is loaded
  onto the rest.
- **Silence where the kind column is missing.** With number keys, `subject = 0` matches a
  customer and an order alike, so any entry stated there would pair wrong rows. An entry
  with a warning on it would put the trap in the manifest.
- **An item type points at the table that selects alike.** Pointing each item type at every
  table of its kind sends a reader of security-logs' `named_host` changes to `fleet_hosts`,
  which holds none of them, and calls a complete join partial. Proving any two selections
  disjoint would need a predicate solver; equal selections cover what people write. A
  published config whose log and tables split a kind along different lines would reopen this.
- **A resolver module per mode, over the finished plan.** The plan modules stay free of
  companion vocabulary, and each resolver is testable without an export.
- **The gate reads the manifest but not the exporter.** A gate may not trust the exporter's
  code; a claim tested on the rows is not trust. Source and base declare no `fk`, so without
  the manifest the gate has nothing to check on them.
- **The gate refuses a manifest version it does not know.** Its version is its own copy, and
  a test ties it to the exporter's, so a version bump cannot leave every row `UNGATED`
  unnoticed.

## Forward constraints

- **A `--next` window's entries rest on a guarantee no check holds.** That no reference names
  a record created later is the producer's practice, not a conformance rule (§ Windowed
  exports). Work that reads a drip's manifest before the drip is complete, to declare
  constraints window by window for one, must allow for such a value. Retirement trigger: a
  contract version that states the rule, and a conformance check for it.

## Boundaries

- **Not a declared constraint.** `references` says where a value points. `primary_key` and
  `unique` are the `declare_keys` surface ([`declared-keys.md`](declared-keys.md)), and no
  DuckDB `FOREIGN KEY` is written.
- **Supplements state none.** Their columns are the author's data
  ([`supplements.md`](supplements.md)).
- **A query table's entries are its author's.** They are the `references` of its config
  entry, not a resolver's answer, and the export checks them on the rows: on a clean
  bundle a value without a row in the target is refused. The target may be any column; where
  several rows hold the value, a join finds them all
  ([`pending/query-tables.md`](pending/query-tables.md)).
- **Streams and playback state none.** A shaped playback compile carries the entries on its
  specs, and playback delivers no manifest.
- **Unresolvable values are another surface.** A value whose row a corruption removed is
  reported by `reference-unrenderable` ([`key-election.md`](key-election.md)), never by an
  entry.

## Related

| Document | Why |
|---|---|
| [`companion-artifacts.md`](companion-artifacts.md) | Where the entries are printed: the README's "joins" and the manifest's `columns[].references` |
| [`key-election.md`](key-election.md) | The key style both ends of a reference render in, and `fk.target_key` |
| [`source.md`](source.md) / [`base.md`](base.md) / [`dimensional.md`](dimensional.md) | The plans the resolvers read |
| [`date-dimension.md`](date-dimension.md) | `date_ref`, and the range guard that finds calendar keys through these entries |
| [`incremental.md`](incremental.md) | The delivery classes a range's `partial` follows |
| [`conformance.md`](conformance.md) | C10 and C17, which make a clean entry hold |
| [`../migrations/titles-references-and-readme.md`](../migrations/titles-references-and-readme.md) | What a consumer of the manifest reads, with an example of each key |
