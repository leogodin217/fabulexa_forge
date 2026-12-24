# Conformance (C1–C13, C15–C26)

**Status:** Implemented. Code is the contract — see
[`conformance.py`](../../src/fabulexa_forge/reader/conformance.py),
[`_schema.py`](../../src/fabulexa_forge/reader/_schema.py),
[`cli.py`](../../src/fabulexa_forge/cli.py), and
[`tests/reader/`](../../tests/reader/). Public API:
[`reader/__init__.py`](../../src/fabulexa_forge/reader/__init__.py) —
`validate`, `run_check`, `CheckResult`, `ConformanceReport`.

`validate(emit)` assesses whether a base-layer emit conforms to the base-format
contract, running the contract's twenty-five checks — C1–C13 and C15–C26; the contract
defines no C14 — against an opened [`Emit`](reader.md). It reimplements the
conformance procedure independently of the producer's reference conformance checker
— reading the **vendored** JSON Schema and querying the already-open DuckDB
connection — so that passing the producer's reference checker and passing this one
are independent facts that must agree. `validate` is the one place in the export
package that *distrusts* the emit. The CLI verb `fabulexa-forge validate <emit_dir>`
runs it and exits non-zero on any failing check. It depends on nothing outside the
vendored `contract/`.

```
open_emit(emit_dir) ─► Emit ─► validate(emit) ─► ConformanceReport (C1..C13, C15..C26)
                                                       │
   contract/base-format.schema.json (vendored, C1) ───┤
   sidecar alone (C3, C4, C5, C12, C13 structural, C15) ┤
   run.duckdb catalog + data (Emit.query, the rest) ──┘
```

---

## Surface

| Module | Owns |
|---|---|
| [`conformance.py`](../../src/fabulexa_forge/reader/conformance.py) | `validate`, `run_check`, `CheckResult`, `ConformanceReport`, the twenty-five checks, the pinned spec (PS) column lists, the `to_csv_text` codec, identifier quoting; and the **shared rule surface** (§ The rule surface the corrupter shares) |
| [`_schema.py`](../../src/fabulexa_forge/reader/_schema.py) | Loads the vendored JSON Schema from package data (the C1 input); reads only the vendored `contract/`, no other tree |
| [`cli.py`](../../src/fabulexa_forge/cli.py) | `fabulexa-forge validate` — the thin verb over `open_emit` → `validate` → report → exit code |

### The rule surface the corrupter shares

The corrupter's impact oracles ([`corrupters.md`](corrupters.md) § The impact model)
declare the checks a defect breaks by evaluating each check's predicate exactly as
`validate` does, so they read the clauses and contract names from here rather than
keep a second copy that could drift. That set is public and is this module's surface,
not its internals; renaming one is a change to both consumers:

- the clause functions `check_c3_column` and `check_c12_type`, and the helpers
  `records_by_kind`, `normalize_type`, `reference_groups`, `run_sql` and
  `engine_column_contract` (the engine-written columns' contract types and which of
  them are never NULL: one copy, read by C12, C24 and their oracles);
- the statement builders of the checks over rows, which an oracle runs on the
  subjects its acts reach: `undeclared_role_sql` (C18's roles), `past_slice_sql`
  (C21), `series_breaks_sql` (C22), `value_breaks_sql` and `history_rule_sql` (C24),
  `presentation_breaks_sql` (C25), `hold_rows_sql`, `holder_records_sql` and
  `hold_breaks_sql` (C26), with the sidecar readings they take: `declared_roles`,
  `reached_instants`, `emptied_properties`, `never_null_columns`,
  `column_never_null`, `bound_misplaced`, `history_value_rules` and `HistoryRule`,
  `presentation_key_entries`, `presentation_key_scope`, `hold_table`, `HoldTable`
  and `hold_lifecycles`;
- the pinned contract names the oracles key on: `PS_RUN_PREFIX`,
  `PS_LIFECYCLE_COLUMNS`, `PS_PARENT_LINK`, `PS_ROLE_COLLECTIONS`,
  `PS_ROLE_LIFECYCLE_COLUMN`, `PS_ROLE_RUN_COLUMN`, `PS_ROLE_NAME_COLUMN`,
  `PS_ROLE_KIND_COLUMN`, `PS_DECISION_BINDINGS`, `PS_LIFECYCLE_ENGINE_KINDS`,
  `PS_ENGINE_LIFECYCLE_COLUMN`, `PS_ENGINE_RUN_COLUMN`, `PS_ENGINE_SUBJECT_COLUMN`,
  `PS_ENGINE_SUBJECT_KIND_COLUMN`, `PS_LISTED_FORM`, `PS_ENGINE_ORIGIN`,
  `PS_WAITER_STATUS`;
- `ROUND_TRIPPABLE_TYPES`, the declared types C6 round-trips (the corrupter's
  type-shape rules read it too).

Every other name in the module stays private: a new oracle that needs one makes it
public here and lists it above.

## Boundary

- **Input.** An `Emit` already opened — and therefore version-gated and above the
  structural floor, registries included — by `open_emit`.
- **Output.** A `ConformanceReport`: exactly twenty-five `CheckResult`s, C1..C13 then
  C15..C26.
- **Reads.** The vendored `contract/base-format.schema.json` (package data) for C1;
  the typed sidecar and its registries for every check; the DuckDB catalog
  (`information_schema`) and row data through `Emit.query` for the data-reading
  checks.
- **Forbidden imports.** The producer's reference conformance checker and codec are
  references read at design time, never dependencies. Matching the producer's checker and codec
  is a conformance requirement, not a code dependency.

## Semantics

### A conformance failure is a `CheckResult`, never an exception

Diagnosing a non-conformant emit is `validate`'s whole job, so a conformance failure
is always a failing `CheckResult` in the report, never a raised error. `validate`
returns exactly twenty-five `CheckResult`s in check order and never raises a
conformance-attributable error; `run_check` obeys the same rule for the single check
it runs. `RunDatabaseError` is reserved for a `run.duckdb` that cannot be read at all
(which `open_emit` already surfaces) and never arises from sidecar↔catalog
disagreement on an already-open connection.

**C2 owns catalog↔sidecar agreement.** Any sidecar-declared table *or column* absent
from `run.duckdb` — or any catalog object the sidecar omits — is a C2 failure. Every
*other* data-reading check first confirms via the DuckDB catalog that each table
**and column** it will read is present; an object a check reads *opportunistically*
but finds absent is excluded from that check's comparison, recorded in its `skips`,
and never queried. The one exception is an object a check *requires*: C9 needs
`records__<type>` to exist for every pinned type (a pin names a type), so its absence
is a C9 *failure*, not a skip. So a missing-but-declared table or column never
reaches a `SELECT`, and a sidecar↔catalog disagreement surfaces as a C2 failure plus
skips, never a raised error. The catalog is read once per `validate` or `run_check` — its
table names and every table's columns, one query each, of `run.duckdb` alone (the tables forge
staged on the connection, `Emit.register_staged`, are not the emit's) — and every check's catalog probe
is served from that snapshot, released when the run returns; the connection is
read-only, so the catalog cannot change under the checks. `CheckResult.passed` is the authoritative verdict;
`messages` and `skips` are diagnostics and never decide pass/fail.

A clause that ranges over the rows of a table the emit does not carry — C18's
`engine__decision` / `engine__waiter` clauses on an emit without those engine kinds
— holds vacuously, with no skip. The catalog-probe skip is for a table the sidecar
*declares* but the catalog lacks.

**A column a check reads that the sidecar does not declare fails that check.** On a
table with rows, a column the contract makes a check read — C10's owner and member
columns, C18's role and decision columns, C26's `elem__claim`, `elem__on_acquired_rule`,
`member__subject__*` and `engine__waiter`'s `prop__subject`, `ref_kind__subject`,
`prop__book_rule` and `prop__requested_at`, the identity columns C17 (a reference's
source and target), C19 (a type's origins) and C20 (a membership's join order) read —
that the sidecar's entry lacks is
a failure of that check, naming table and column; an empty table passes, because no
row breaks anything. A column the sidecar declares and the catalog lacks stays a skip,
because C2 owns it. So a renamed role column fails the check about roles, not passes
it by absence.

### DuckDB's filter pushdown is off for the NULL tests

DuckDB 1.3.2 can answer a NULL test on a stored column wrongly: on a run-length-encoded
`BIGINT` or `DOUBLE` column emptied whole by an `UPDATE`, `IS NULL` finds no row and
`IS NOT NULL` finds all of them, when the test is pushed down as a plain filter.
Equality and range filters, and the values read, stay right. Every check that tests a
stored column for NULL therefore runs with `disabled_optimizers = 'filter_pushdown'`;
C6 and C13 keep pushdown on, because they filter `history` once per property and the
setting would cost them most: C13 tests no stored column for NULL, and C6's NULL tests
sit in the filter above its outer join of `history` to the records table, where DuckDB
pushes none into a scan. `validate` and `run_check` restore the
setting they found, on an error too. `corrupt` cannot write such a file — its writer
creates every table fresh, and a fresh all-NULL column reads right — so the fault is
one of bundles edited by hand.

### Identifiers vs values in introspection SQL

The checks build SQL two ways. A *value* — a table-name string matched against
`information_schema.tables.table_name`, a `fork_path`, a `slice_at` bound — passes
through `Emit.query`'s positional `parameters`, never interpolated. A SQL *identifier*
— the table or column name a data query reads `FROM`/`SELECT`s — cannot be bound (SQL
binds values, not identifiers), so it is interpolated into the statement text as a
DuckDB double-quoted identifier (wrap in `"`, double any internal `"`).

Quoting upholds the never-raises promise: a malformed name is looked up as one literal
identifier, found absent by the catalog probe, and recorded as a skip (or owned by
C2) — it can never reshape the SQL. Quoting is load-bearing, not cosmetic: the schema
constrains *table* names to `^[A-Za-z_][A-Za-z0-9_]*$` (a bare word) but *column*
names only to `minLength: 1`, so a conformant column name may legally carry whitespace
or a quote and must be quoted, never interpolated bare. The read-only connection is the
final backstop: an interpolated statement can only read.

### The codec

`to_csv_text` is the *encode* half of the base-format codec, reimplemented
independently to match the producer's codec byte-for-byte:

| DuckDB column type | `to_csv_text` re-encode |
|---|---|
| `BIGINT` | `str(v)` |
| `DOUBLE` | `repr(v)` |
| `BOOLEAN` | `"true"` / `"false"` (lowercase) |
| `VARCHAR` | `v` (identity) |
| `BLOB` | not text-round-trippable — C6 skips it |

C6 re-encodes the `records__K.prop__p` cell via this codec and compares the resulting
text against the raw `history.value` (always `VARCHAR`). This is a deliberate,
**equivalent** divergence from the contract's C6 pseudocode, which *decodes*
`history.value` and compares Python values: re-encoding the records cell and comparing
text checks the same byte-symmetry property while needing only the encode half of the
codec — a decoder would have no in-package consumer. So C6 always compares raw
`history.value` text against `to_csv_text(records cell)`, never the reverse, and never
decodes either side.

C6 sends the codec only the rows SQL cannot prove agree. Where SQL renders a cell as the
codec does — a `BIGINT` (`CAST(… AS VARCHAR)`), a `BOOLEAN` (`'true'` / `'false'`), a
`VARCHAR` (identity) — and `history.value` is `VARCHAR` in the catalog, the query keeps
only the series with no records row, with exactly one side NULL, or whose two texts
differ, compared as bytes (a `VARCHAR` comparison would honour a column collation the
catalog's `data_type` does not show); the codec then judges each kept row. A `DOUBLE`
(whose text only the codec's `repr` gives), or a `history.value` of another type, sends
every row to the codec. So every message is the codec's, and a verdict never depends
on the SQL filter. C17 does the same: only the reference rows resolving to other than one
target row, or whose target's `record_index` differs from `ref_index__<n>`, leave DuckDB
for the comparison in Python — every row where the column has that sibling and the
target's `record_index` is not `BIGINT`.

The producer codec is never imported; an independent copy that
must *agree* is stronger than a shared import that cannot disagree (see Rationale). The
decode direction is documented as the reader's contract — see [`reader.md`](reader.md)
§ Typed `prop__` columns.

NULL is decoded-value equality's edge case, handled before the codec runs: a
never-supplied tracked property reads NULL in its genesis `history.value` and in its
`records__` cell alike, and a property emptied later in a column marked
`may_be_emptied` reads NULL in its latest `history` row and in its cell alike
(contract § Cross-table round-trip), so latest-pre-slice NULL against a NULL records
cell passes without invoking `to_csv_text` (there is no NULL form to encode). Whether
a later NULL may stand in the series at all is C22's question, not C6's. NULL against a non-NULL cell, or a non-NULL series value against a
NULL cell, is a round-trip mismatch — the decoded values differ.


### C1 validates the unmodified vendored schema

C1 validates `Sidecar.raw` against the vendored JSON Schema exactly as vendored. The
schema's top level and its column object are open, so an unknown top-level member
or an unknown column attribute validates and records nothing; a branch, table, or
registry entry is closed, so an unknown member there fails C1. C1 is where an
out-of-enum registry value (`role`, an origin `form`, a capacity `form`,
`discipline`, `on_full`, `engine_written`), a name off the author pattern, or a
missing conditional member surfaces — the reader carries those values verbatim
precisely so C1 can see them ([`reader.md`](reader.md) § Opening is light). An
engine kind off the contract's list fails C1, and so does a `key` member on a `types`
or `lifecycles` entry: the published entry is closed. The validator is built, and the
vendored schema checked against its metaschema, once per process; a schema that fails
that check is a C1 failure on every run, never cached.

C1's schema check carries a `category` enum clause that no emit reaches: a table
`category` outside `{fixed, records, membership}` refuses at the reader's structural
floor, so such an emit never opens and `validate` surfaces the sidecar-parse refusal
instead of a `CheckResult` — the same observable behavior as a *missing* `category`
([`reader.md`](reader.md) § The structural-temporal surface). The same holds for a
registry below the floor. C1 validates against the vendored schema with those
clauses intact; their diagnosis sits at the structural floor rather than in
conformance.

A corrupted bundle's `forge_corruption` member is legal under the schema's open top
level, and no check reads it: `validate`'s verdict on a marked bundle is the verdict on
its tables and its other sidecar members ([`reader.md`](reader.md) § The corruption
marks).

### The checks

`validate` runs twenty-five checks. The class column is the contract's: a
**structural** check reads shape (mostly the sidecar alone), a **semantic** check
reads data. It is documentation, not a field on `CheckResult`. Every check is
exhaustive. The corrupters break conformance on purpose, structural checks included —
only C3 and C12, from a `schema_drift` column act — and declare every break in
`defects.json`; `corrupt` refuses (exit 1) an output that fails a check it did not
declare ([`corrupters.md`](corrupters.md) § The impact vocabulary).

| Check | Class | What it asserts — and forge's implementation notes |
|---|---|---|
| C1 | structural | `base.json` validates against the unmodified vendored JSON Schema (above) |
| C2 | structural | DuckDB catalog (table set, column order+types, row counts) matches the sidecar: `information_schema` introspection compared to `TableSpec`/`ColumnSpec` **by ordinal position** (name + normalized-literal type — uppercase then collapse internal whitespace; DuckDB type synonyms are **not** reconciled and nullability is **not** compared, both per the contract) and `count(*)` vs `TableSpec.rows`. Existence is checked before count, so a phantom table/column is a C2 failure, not a raised error. Column comparison is cardinality-strict — unequal length names the surplus/missing column, never zip-truncates |
| C3 | structural | Sidecar only. The `fixed` tables are exactly `history`, and no `firings` table exists; no name is a key of both `types` and `engine_kinds`; every records and membership entry's `record_kind` is a kind, and its `engine_owned` equals membership of `engine_kinds`; `records__<kind>` / `membership__<kind>__<property>` name composition matches `record_kind` / `property`; every kind has its records table and exactly its `collections` as membership tables; every `references` and `references_kinds` entry names a kind; `references_kind_column` names `ref_kind__<n>`, the next column; `ids_of_kind_in` names a column of the owning kind's records table |
| C4 | structural | `history` columns 1–6 match the pinned spec exactly (names + types + order) and no others; every membership table begins `(fork_path, record_id, joined_sim_time, left_sim_time, join_index)` with the pinned types |
| C5 | structural | The records layout (§ C5 — the records layout), from the sidecar's column lists, classified through the reader's records-column taxonomy |
| C6 | semantic | History-tracked property round-trip: for every `(fork_path, kind, record_id, property)` series, the latest pre-slice `history.value` decodes to the same value as the records cell at the same `(fork_path, record_id)` — text-compared via `to_csv_text(records cell)` when both are non-NULL; NULL against NULL passes (a never-supplied or an emptied tracked property), NULL against non-NULL (either direction) fails. An any-kind reference compares `history.value` against `ref_kind__<n>` + `":"` + `prop__<n>` as text. "Latest pre-slice" = greatest `sim_time` `≤` `BranchEntry.slice_at` (sidecar-sourced, **not** `MAX(sim_time)`). A prop column outside `{BIGINT,DOUBLE,BOOLEAN,VARCHAR}` is not text-round-trippable → recorded in `skips` |
| C7 | semantic | NULL all-or-none on column groups: `deactivated_at` NULL iff `active`; `(prop__<n>, ref_index__<n>)` together per fixed reference with a sibling; `(prop__<n>, ref_kind__<n>, ref_index__<n>)` together per any-kind reference; each membership reference pair `(member__f__kind, member__f__id)` together |
| C8 | structural | Exactly one branch, and every `fork_path` in the data is that branch's; `parent` is **not** constrained. A branch without a row conforms, so an emit with no row in any table passes. Each branch's start pairs with its parent: `forked_at` is `null` exactly when `parent` is `null` (a root branch has no start, a non-root branch states one), and a non-null `forked_at` is at most `slice_at` (`forked_at == slice_at` passes). These two clauses read only `branches` |
| C9 | semantic | Per pinned `(type, label, id)`: `records__<type>` exists (absence fails — a pin must resolve to a type's table); at most one row on the branch carries the id; a row that does has `created_sim_time ≤ slice_at`. A pinned id with zero rows conforms — a listed record the run never created |
| C10 | semantic | Membership integrity: the owner has a records row on the same `fork_path`, whatever its `active`; `left_sim_time IS NULL OR left_sim_time > joined_sim_time` (strict: a zero-length interval fails); each non-NULL member reference resolves to **some** row in `records__<member_kind>` on the same `fork_path`, by identity (regardless of `active`) |
| C11 | semantic | `history_tracked` validity, **bidirectional**. Forward: every `(kind, property)` in `history` maps to a records table of that kind and a `prop__` column flagged `true` — a history kind with no records table fails. Converse: for each `records__<kind>` with at least one row, each round-trippable `prop__` column flagged `true` has at least one `history` row for `(kind, property)` — zero rows violates the unconditional creation seed ([`bundle.md`](bundle.md) § Column temporal classes); collection-struct properties emit membership tables, not `history` rows, and stay outside the converse. Iterates in sorted order for deterministic messages |
| C12 | structural | Registry consistency, from the sidecar alone (§ C12 — registry consistency) |
| C13 | structural + semantic | Temporal-class consistency: the attribute pairing, the enum, the implications, and the genesis row (§ C13) |
| C15 | structural | Sidecar only, never skips. `surface == "published"`; no `projection` block; no top-level `rule_docs`; every `engine_kinds` entry has `machinery: false`; no column entry carries `hidden`. The other invariants of a published emit (no `firings` table, the records layout) are C3's and C5's |
| C16 | semantic | For each `(kind, property)` in `enum_domains` whose `records__<kind>` table carries `prop__<property>`: every non-NULL value, cast to text, is one of the declared options. A declared option with no live row conforms. Skips when `enum_domains` is absent, or for a registry kind or property the emit's tables do not carry |
| C17 | semantic | Reference resolution: every non-NULL fixed or any-kind reference resolves to exactly one row of its target table on the same `fork_path`, whatever `active`, whose `record_index` equals `ref_index__<n>` where the column has that sibling; an any-kind row's `ref_kind__<n>` is in `references_kinds`; every element id of an `ids_of_kind_in` column resolves in the named kind's records table; every `member__<f>__kind` value is in its `references_kinds` |
| C18 | semantic | Lifecycle state: the vendored lifecycle procedure over each type's lifecycle columns, `history`'s state rows, the `roles__bound` / `roles__output` membership runs and role names, and the lifecycle references and role bindings of `engine__decision` / `engine__waiter` rows (below) |
| C19 | semantic | Origin and links: every type row's `origin` is a key of its type's `origins`; each link column is non-NULL exactly on the rows of the origin entry declaring it; `origin_number` is NULL exactly on the rows the contract lists; `(origin, origin_number[, link])` is unique per entry on the branch; engine-kind rows carry `origin == "engine"` |
| C20 | semantic | Join order: per membership table, branch and owner, `join_index` runs `0..n-1` without gap or repeat, and `joined_sim_time` does not decrease as it rises |
| C21 | semantic | Slice bound: no column that records an instant already reached is after its branch's `slice_at` — `history.sim_time`; a records table's `created_sim_time`, `last_mutation_sim_time`, `deactivated_at` and `entered__<L>` columns; a membership table's `joined_sim_time` and `left_sim_time`. NULL passes |
| C22 | semantic | History series: within each series no two rows share a `sim_time`, each value differs from the one before it, and no row but the first is NULL unless the property's records column carries `may_be_emptied` (§ C22 and C24 — emptied values) |
| C23 | semantic | Record order: per records table and `fork_path`, no two rows share a `record_id`, `record_index` runs `0..n-1`, and `created_sim_time` does not decrease as it rises |
| C24 | semantic | Column values: no NULL in a structural column the contract lists, in a `required` or never-NULL engine-written column, or in the `history` of such a column; every value of a column with `min` or `max`, and every `history` value of it, decodes as its type and lies within them. NaN lies within none; a bound on a column that is neither `BIGINT` nor `DOUBLE` fails |
| C25 | semantic | Presentation keys: the `presentation_keys` kinds are exactly those whose records table has a `presentation_id`; none is NULL; none repeats within its `unique_within` |
| C26 | semantic | Holds and waits: no holders or waiters interval outlives its record or the lifecycle run that took it; no waiters interval outlives its record's stay in the state its claim names; no `engine__waiter` row waits past its subject's end or, with a `prop__book_rule`, past its subject's stay in that rule's state (§ C26 — holds and waits) |

The full algorithms are the check functions in
[`conformance.py`](../../src/fabulexa_forge/reader/conformance.py); the positive and
negative fixtures in [`tests/reader/`](../../tests/reader/) are the worked examples.
`run_check(emit, check_id)` runs a single named check (used by targeted
negative-fixture tests) and is self-contained: a data-reading check run in isolation
performs the same catalog probe `validate` does, recording a `skip` for an
absent-but-probed object rather than raising; the C9 require-exists exception still
applies. `run_check(emit, "C14")` raises `ValueError`, as for any id the contract
does not define; the report carries no C14 placeholder.

### C5 — the records layout

C5 checks the sidecar `ColumnSpec` list's categorized shape, classifying every
column through the reader's records-column taxonomy
([`reader.md`](reader.md) § The records-column taxonomy). The layout, in order:

| Position | Columns |
|---|---|
| 1–2 | `fork_path`, `record_id` |
| 3, optional | `presentation_id` (its type is the sidecar's, not pinned) — shifts the rest by one |
| lifecycle prefix | `created_sim_time`, `active`, `deactivated_at`, `last_mutation_sim_time` |
| identity block | `record_index` `BIGINT`, `origin` `VARCHAR`, `origin_number` `BIGINT` |
| property block | `prop__<n>` columns, each followed by its reference identity columns: `ref_kind__<n>` `VARCHAR` then `ref_index__<n>` `BIGINT` for an entry carrying `references_kind_column`; an optional `ref_index__<n>` `BIGINT` for an entry carrying `references`; nothing otherwise |

C5 fails, naming the table, position, and column, on: a pinned column absent,
misplaced, or mis-typed; a no-role column anywhere; a column in the property block
that is not a `prop__` column or one of its declared identity siblings (a
duplicated lifecycle or identity name *has* a role, so the no-role clause cannot be
its carrier); a `presentation_id` anywhere but position 3; any column named
`created_by_*` or `deactivated_by_*`. The sibling names derive from the `prop__`
column's own name.

C5 never raises (the `CheckResult` rule); the taxonomy's *no role* outcome maps
to a recorded failure. C2 is the **sole** carrier of catalog↔sidecar agreement
— C5's subject is the sidecar list's shape alone; C2's element-wise comparison
covers every column, the identity families included, with no per-family clause.

Nullability is not compared, per the shared C2/C5 stance. This is a deliberate
narrowing of the contract's C5 pseudocode, which writes `BIGINT NOT NULL`: the
sidecar carries no nullability field and neither C2 nor C5 compares catalog
nullability, so a NULL-bearing `record_index` is the producer's defect to
prevent, not forge's to detect. Forge checks name, type, and position.

### C12 — registry consistency

C12 runs the vendored registry-consistency procedure from the sidecar alone; it
reads no data and never skips.

- **Per type.** `role` is in `{dimension, fact}`; `records__<T>` exists; each
  listed lifecycle names T as its `subject`, and T's records table carries that
  lifecycle's `state__<L>` / `run__<L>` / `entered__<L>` columns with their
  `engine_written` values; origin `position`s run `0..n-1`, each once; each linked
  origin's `parent` is a type, its link column references that parent, and the
  link's `prop__` and `ref_index__` columns carry `engine_written: parent_link`;
  the `capacity__` block (form `units`) or the `booking__` block (form `booking`)
  is present with its `engine_written` values, and a gated `units` type (one whose
  capacity carries `open_when`) carries `prop__capacity__open` with its
  `engine_written` value, while an ungated type carries no such column. The clause
  is presence and value, not position: C12 checks no engine column's place in the
  schema, so a gated type's open column is held like every other capacity column; `collections` equals, in order, the
  collections the type's declarations imply (`roles__bound`, `roles__output` for a
  type with lifecycles; the capacity form's collections; `presence__claims` when a
  state of one of its lifecycles occupies), each membership entry carrying its
  `engine_written`. No other column of the type carries `engine_written`, and
  every column whose property name contains `__` is one of the expected
  engine-written columns. An engine-written column has its contract type; an
  engine-written `prop__` column carries `required` exactly when the contract makes
  it never NULL, and a parent link exactly when every origin entry declares it. A
  role collection's `member__bound__kind` lists in `references_kinds` exactly the
  kinds of that collection's roles.
- **Per records column.** `may_be_emptied` stands only on a tracked column of a type
  that carries neither `required` nor `engine_written`.
- **Per lifecycle.** Its `subject` is a type listing it; `initial_state` is one of
  its states; state names are distinct; `deactivates_record` is present exactly on
  terminal states; `enum_domains[subject]["state__<L>"]` lists exactly the state
  names, in order; each role's `kind` is a kind.
- **Per engine kind.** Its `role` is null exactly when it is `machinery`; no table of
  the kind and no column of those tables carries `engine_written`.

The floor refuses a non-string `role` at open, so the role clause fails exactly on a kind
declaring `machinery: true`. Such a kind fails C1, C12 and C15 together, as the
contract's C12 states and the producer's checker fails it.

### C13 — temporal-class consistency

The **structural clauses** run over every records-category `prop__` column:
it carries both `history_tracked` and `temporal_class`; the class is one of the
three declared values; `tracked` implies `history_tracked: true`;
`slice_only` implies `history_tracked: false`. Neither attribute appears on
`origin`, `origin_number`, `ref_kind__<n>`, `ref_index__<n>`, or a membership
table's `join_index`. The vendored schema enum-constrains a *present* class value —
an out-of-enum declaration therefore fails C1 as well — but does not enforce the
pairing; the pairing clauses are C13's alone.

The **semantic clause** asserts the genesis row: for every `prop__` column flagged
`history_tracked: true` (any class) and every record of that kind, `history` carries
a row for `(kind, record_id, property)` at that record's own `created_sim_time`.
`record_id` is part of the match — a rowless record does not pass because a sibling
of the same kind shares its `created_sim_time` (the published pseudocode's
`(kind, property)` shorthand is scoped inside its per-record loop; the full key is
what is matched). Collection-struct properties stay outside the semantic clause's
input set, excluded by the same round-trippable-type gate C6 and C11's converse use
(`{BIGINT, DOUBLE, BOOLEAN, VARCHAR}`); their changes emit membership tables, not
`history` rows. The structural clauses have no `history` side.

C11 and C13 carry no skip guard for an emit without temporal attributes: the
contract puts the pair on every value-carrying column, so such an emit fails C13's
structural clause rather than passing by vacuity. Their only skips are the
catalog-probe skips every data-reading check records.

**Exhaustive where the procedure samples.** The published procedure requires a
sample of up to ten records; C13's genesis clause checks every record — the same
strictness choice C6 makes (the contract permits it: "exhaustive checking is the
consumer's choice"), and an exhaustive pass needs no sample-selection rule, keeping
`validate` deterministic.

### C18 — decision and waiter rows

C18's `engine__decision` / `engine__waiter` clauses range over those tables' rows,
so an emit without those engine kinds satisfies them vacuously. A sidecar entry for
either table that lacks a column the clauses read (`prop__lifecycle`, `prop__run`,
`prop__subject`, `ref_kind__subject`) fails C18, naming the table and column.

**Roles.** A `roles__bound` / `roles__output` row's `elem__role_name` names a role
its `elem__lifecycle` declares, in this collection, of the kind its
`member__bound__kind` holds; an `engine__decision` bindings row's role names a role of
the decision's lifecycle, of the bound kind. The roles come from the sidecar's
`lifecycles[L].roles`, so a bundle states who may stand in each role without its rows
being read.

A decision or waiter row whose subject cannot carry the run comparison fails C18
for that row, naming the table, the row's `record_id` and the reason, and its run
bound is not evaluated:

| Row condition | C18 result |
|---|---|
| `ref_kind__subject` is not a key of `types` (an engine kind, or NULL) | fail — "subject is not a type" |
| no row of `records__<ref_kind__subject>` on the row's `fork_path` has `record_id == prop__subject` | fail — "subject row absent"; C17 fails the same row, by intent |
| `prop__lifecycle` is not in `types[ref_kind__subject].lifecycles` | fail — "lifecycle not run by subject" |
| otherwise | `1 <= prop__run <=` the subject row's `prop__run__<prop__lifecycle>` |

**Run values are read through a cast.** C18 reads every run value — a type's
`prop__run__<L>`, a roles table's `elem__run`, an `engine__decision` or
`engine__waiter` `prop__run` — through `TRY_CAST(... AS BIGINT)`. A non-`NULL` value
that does not cast fails C18 at its row (no run bound can hold for it); a value that
casts is checked as above. On a conformant emit the cast is the identity, so it
changes no verdict. It exists so that `validate` returns a verdict on every bundle
`corrupt` can write: a `schema_drift` retype of an engine-written run column to
`VARCHAR` or `DOUBLE` would otherwise make C18's integer comparison raise, where
Invariant 3 asks for a report.

### C22 and C24 — emptied values

A `history` row after the first whose `value` is NULL says the property was emptied
at that instant. The contract allows it only in a column marked `may_be_emptied`;
C22 fails a late NULL in an unmarked column, naming the series, the instant and the
column. A NULL to value to NULL series passes in a marked column, and so does an emit
sliced before the first emptying. The mark says "may", not "does": a marked column
that is never emptied conforms. C24 holds the other side: no NULL in a `required` or
never-NULL engine-written column, nor in its `history`. C12 keeps the two apart — the
mark never stands on a `required`, untracked or engine-written column.

### C26 — holds and waits

C26 binds an interval to what it depends on. A `holders` or `waiters` interval ends
no later than its record's `deactivated_at` and no later than the end of the lifecycle
run that took it. A `waiters` interval ends no later than the first `history` row of
its record, after it joined, that leaves the state its `elem__on_acquired_rule` names
(another `state__<L>` value, or any `run__<L>` row). An `engine__waiter` row's end
(its first `status` row other than `waiting`, else never) is no later than its
subject's `deactivated_at` when that is at or after `prop__requested_at`, and, with a
`prop__book_rule`, no later than its subject's first leaving of that rule's state after
`prop__requested_at`. Equal instants pass; a state row at the join instant is not
counted; holds are bound to no state.

### Comparison sources

Every check compares a fixed pair of artifacts; naming both sides removes the
ambiguity of "matches the spec". The five sources:

- **VS** — the vendored JSON Schema (`contract/base-format.schema.json`, package data)
- **PS** — the reader's pinned spec: the C4/C5 fixed column lists restated in code,
  the single sanctioned restatement, used only to *check*, never to discover
- **SC** — the typed `Sidecar` (= `base.json`: `TableSpec`/`ColumnSpec`, `branches`,
  the registries, `pinned_ids`, `enum_domains`, `SC.raw`)
- **DB-cat** — the DuckDB catalog (`information_schema`) via `Emit.query`
- **DB-data** — DuckDB row content via `Emit.query`

| Check | Left | Right |
|---|---|---|
| C1 | `SC.raw` | VS |
| C2 | DB-cat | SC tables and columns |
| C3, C12 | SC tables | SC registries |
| C4, C5 | SC columns | PS |
| C6 | DB-data `history.value` | DB-data records cell, codec re-encoded (SC supplies the codec type and `slice_at`) |
| C7, C20, C22, C23 | DB-data | — (row-internal, per-owner and per-series clauses) |
| C8 | DB-data distinct `fork_path` | SC `branches` |
| C9 | SC `pinned_ids` | DB-data records rows |
| C10, C17 | DB-data reference columns | DB-data target records rows |
| C11 | SC `ColumnSpec.history_tracked` | DB-data `history` `(kind, property)` pairs |
| C13 | SC temporal pair | the contract's clauses; DB-data genesis rows |
| C15 | SC top level | the published-surface rule |
| C16 | DB-data enum columns | SC `enum_domains` |
| C18, C19 | DB-data records, `history`, membership, engine rows | SC `types` / `lifecycles` |
| C21 | DB-data instant columns | SC `branches` `slice_at` |
| C24 | DB-data records and `history` values | SC `required`, `min` / `max`, PS structural and engine-written columns |
| C25 | DB-data `presentation_id` | SC `presentation_keys` |
| C26 | DB-data membership intervals, `history`, `engine__waiter` rows | DB-data records rows, SC `lifecycles` |

**C4/C5 read the sidecar, not the catalog.** They check that `base.json`'s declared
fixed/records/membership columns match the contract (PS); C2 separately checks that
the live catalog matches `base.json` (SC). The two compose — catalog → sidecar →
contract — so catalog conformance to the contract is transitive. This is why a
sidecar edited to match a broken DuckDB (a `history` col 1 retyped to `BIGINT`)
passes C2 (catalog == sidecar) but fails C4 (sidecar `BIGINT` ≠ PS `VARCHAR`).

**C5 verifies shape, not scenario declaration order.** A reader holding only the contract has no
scenario or `Schemas` to compare against and must not acquire one (the zero-deps
boundary). The sidecar column list *is* DuckDB-catalog order, and for a records table
the catalog order of `prop__` columns *is* declaration order (the producer's
guarantee). So C5 verifies the categorized shape against the sidecar `ColumnSpec`
list, C2 ties that list to the live catalog, and "declaration order" itself is taken
as the producer's guarantee, not re-derived.

### CLI surface

`fabulexa-forge validate <emit_dir>` is the thin verb: `open_emit` → `validate` → print the
report → exit code.

| Condition | Result |
|---|---|
| All twenty-five checks pass | print per-check PASS summary (with any skips noted); exit 0 |
| Any check fails | print the failing checks + messages (and any skips); exit non-zero |
| `open_emit` raises (missing files, bad JSON, unsupported version, bad structure, unreadable DB) | print the reader error; exit non-zero |

The reader has no educator-facing YAML config — it reads an emit, it does not describe
a scenario. `fabulexa-forge validate` is its only user surface.

## Invariants

1. **Conformance independence.** `validate` reproduces the contract's checks (and
   the `to_csv_text` codec for C6) from the vendored spec alone. Passing the
   producer's reference checker and passing this one are independent facts that must
   agree.
2. **Single coupling.** No dependency on the bundle's producer; the vendored
   `contract/` is the only coupling. The producer's reference conformance checker and
   codec are references read at design time, never imported.
3. **Total and never-raising.** `validate` returns exactly twenty-five `CheckResult`s,
   C1..C13 then C15..C26. A conformance failure is a failing `CheckResult`, never an
   exception; only an operational failure (an unreadable `run.duckdb`) raises
   `RunDatabaseError`. Data-reading checks probe the catalog before querying, so a
   sidecar↔catalog disagreement is a C2 failure plus skips, never a raised error.
4. **Exhaustive and deterministic.** Every check ranges over every row, series, or
   record it names rather than a sample — C6 and C13's genesis clause included — so
   the reader's determinism invariant holds without inventing a sample size or a
   sample-selection rule; messages are deterministic.

## Rationale

- **C8 asserts the contracted single-branch invariant.** The sanitised subset
  mandates exactly one branch, so C8 verifies cardinality (one `branches` entry) on
  top of the `fork_path` values present. `validate` enforces this rather than ignoring it
  because a multi-branch emit is non-conformant to the subset, not merely unsupported.
  The check is independent of the derivations layer's `require_single_branch` guard,
  which enforces the same invariant at derivation time: the two are complementary
  (validate-time vs. derive-time) and neither replaces the other. `open_emit` itself
  is branch-agnostic — a multi-branch emit opens rather than failing to construct, so
  C8 can diagnose it.
- **Reimplement the codec rather than parse `history.value` loosely.** C6's whole
  value is byte-symmetry between `records__K.prop__p` and `history.value`. Re-encoding
  the typed record value with the producer's exact codec (lowercase booleans,
  `repr` floats, `str` ints, identity strings) is the only way to detect a
  producer/consumer codec drift. An independent copy that must *agree* is stronger
  than a shared import that cannot disagree.
- **C12 reads the sidecar alone.** Every C12 clause relates one declaration to
  another — a type to its lifecycles, its origins to its link columns, its
  declarations to its collections. Checking them against data would duplicate C17–C19,
  which own the data side; a sidecar-only C12 also runs, and diagnoses, on an emit
  whose catalog disagrees with its sidecar.

## Boundaries

- **`validate` reimplements the contract's procedure, which is itself narrower than
  the producer's full QA suite.** Those deeper guarantees belong to the producer's
  separate QA tooling, not the bundle conformance contract; a checker for them would be
  a separate checker, not an extension of `validate`. Since C21–C26, the contract's
  statements about rows in order are checks: tied or past-the-slice `history` rows,
  a repeated value, a late NULL in an unmarked column, an exact duplicate row, a gap in
  `record_index`, a zero-length membership interval, an ownerless membership row and a
  fixed table other than `history` each fail one. What the contract states and no
  check reads is that `last_mutation_sim_time` is the instant of the record's latest
  change (contract § Guarantees, "no conformance check"): a defect that breaks only it passes `validate` and is `none` in `defects.json`. Forge
  adds no check beyond the contract's procedure: a forge-only check would make
  "conformant" mean one thing to forge and another to the producer's own checker, and
  `corrupt`'s source gate would refuse emits the producer calls conformant.
- **Pair agreement is checked where the contract checks it.** C7 holds a reference's
  identity columns NULL-together, and C17 resolves each reference to one target row
  whose `record_index` equals its `ref_index__<n>` sibling. Beyond those clauses,
  `validate` invents no check; the corrupter's pair-atomicity rule exists to keep
  forge's own manifest honest, not to police producers
  ([`corrupters.md`](corrupters.md) § Reference edges: one edge, two or three
  encodings).
- **Consumers trust a conformant emit.** The dimensional exporter's
  tracked-vs-static split, the source exporter's audited-set resolution, and every
  mode's role and origin reads *read* the sidecar through the reader on an emit they
  trust to be conformant; C11, C12, C13 and C19 are the checks that warrant that
  trust.
- **Decode direction of the codec.** Conformance needs the *encode* direction only;
  the per-type decode contract is the reader's — see [`reader.md`](reader.md).
- **The pinned structural column lists are literal here.** Elsewhere a consumer
  needing a structural-column fact reads the reader's surface rather than restating
  one ([`reader.md`](reader.md) § The structural-temporal surface). C4's and C5's
  lists are the exception, and must remain so: they *are* the check that the
  contract's structural prefix is present and correctly ordered, so expressing them
  in terms of a shared surface derived from the same contract would make the check
  test itself.

## Related

| Document | Why |
|---|---|
| [`reader.md`](reader.md) | The `Emit`/`Sidecar` surface and registries every check reads through; the structural floor that runs before conformance; the decode-direction codec contract |
| [`../../contract/base-format.md`](../../contract/base-format.md) § Conformance procedure | The vendored conformance procedure this reimplements |
| [`../../contract/base-format.schema.json`](../../contract/base-format.schema.json) | The vendored JSON Schema C1 validates against |
| [`bundle.md`](bundle.md) | Consumer-side orientation — the column temporal classes and the genesis guarantee C11/C13 judge |
| [`corrupters.md`](corrupters.md) | Corrupting on purpose — every break declared against these checks, and `corrupt`'s refusal of an undeclared failure (§ The impact vocabulary) |
| [`README.md`](README.md) § Inputs and fixtures | The spanning and negative fixtures that give every clause live input |
| [`../CAPABILITIES.md`](../CAPABILITIES.md) | Feature inventory and status |
| [`../../CLAUDE.md`](../../CLAUDE.md) | Principles, the isolation boundary, vocabulary |
