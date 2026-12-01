# Doc 1 cut: reader, conformance and fixtures over declared record types

Design: `docs/architecture/pending/reader-over-declared-types.md` (cited below as
"the doc"). Three sprints, in order; each is accepted and tagged before the next
is planned. Every sprint's phases are held to `make check` (lint, mypy strict over
`src`, the whole suite with the port ledger in force), run under the shared gate
lock.

## Sprints

| # | Sprint | Delivers | Depends on | Estimate |
|---|---|---|---|---|
| 1 | `ledger-and-fixture-builder` | The version literal at 15; the port ledger (hook + seeded ledger), so both CI test jobs go green; the fixture builder that writes both files of a format-15 emit from declarations | — | 8 h |
| 2 | `reader-over-registries` | The sub-type axis deleted from config, election, every mode, playback and the reader; the reader over the three registries (floor, descriptors, `role_of`, taxonomy, flat presentation keys, documentation, slice-only); dimensional `init` on `role_of`; the truncated tape's `Sidecar` from the registries; the spanning positive fixture; the old C12 (role registry) and C14 deleted with the `record_roles` / `sub_type_columns` inputs they read, so `validate` returns C1–C11, C13, C15, C16 until sprint 3; the reader area of the ledger emptied, and any mode test its floor change newly fails added under that mode's area | 1 | 16 h |
| 3 | `conformance-c1-c20` | `validate` as C1–C13, C15–C20; the spanning fixture's negative variants; the corrupter writer's attribute carriage; the truncated tape's `origin` / `origin_number` carriage; the conformance area of the ledger emptied | 2 | 12 h |

Why this order: the ledger must exist before anything moves, so every later gate
can be green; the builder imports nothing from the reader, so it can land before
the reader changes; the sub-type deletion and the reader's registry reshape share
`src` consumers and land in one sprint because a half-removed reader surface
fails mypy strict; conformance reads the new descriptors and needs the spanning
fixture, so it comes last.

## Claims

Every rule the doc states that a test can decide, with the sprint that decides it.
Rules decided by a gate rather than a test are under § Gates.

**Fixture builder (§ The fixture builder; § Interface Contracts → Fixture builder)**

1. `write_emit` writes `base.json` and `run.duckdb` together, and the sidecar validates against the vendored schema. — S1
2. A type's records columns come out in the contract's schema order: structural prefix (with `presentation_id` at slot 3 when declared), each lifecycle's `state` / `run` / `entered` block in the `lifecycles` argument's order, the capacity or booking block, parent links with `ref_index__` by origin `position`, then author properties with their identity siblings. — S1
3. An engine kind's records columns are the structural prefix followed by its declared columns, in the order written. — S1
4. Every derived column carries `engine_written`, `references` / `references_kinds` / `references_kind_column` where the contract gives them, and the default temporal pair of the doc's table. — S1
5. A `temporal_overrides` entry replaces one pair; overrides of a non-overridable column, of a parent link to a class other than `constant`, of a property that is not engine-written on the type, or with a pair that breaks the implications, are refused. — S1
6. The `types`, `lifecycles` and `engine_kinds` entries are derived; a type's `collections` follow the contract's schema order from its lifecycles, capacity form and occupying states; an engine kind's collections are its `element_columns` keys in the order written. — S1
7. Each lifecycle's `enum_domains[<type>]["state__<L>"]` is derived and merged per kind with the test's `enum_domains`; an `extra` entry for a derived pair is refused. — S1
8. Membership tables are derived per collection with the five-column prefix ending in `join_index`, `record_kind`, `property`, `engine_owned` and (on a type's collections) `engine_written`. — S1
9. Table order, sorted keys, DDL, every table's `rows`, `surface: "published"` and the default single trunk branch are derived; row values, structural ones included, are written exactly as given. — S1
10. Construction refuses, naming the item: a row omitting or adding a column; a row for an undeclared table; a name outside the author pattern; a lifecycle not listed by exactly one type; a `TypeDecl.lifecycles` out of relative order; a `made_by` parent that is not a declared type; a reference target that is not a declared kind; `element_columns` keys unequal to the derived collections; an `extra` member the builder owns. — S1
11. A `Defect` transforms the sidecar before writing and/or the database after; `schema_valid=False` skips schema validation and nothing else; the version-gate fixture stamps `UNSUPPORTED_VERSION_SENTINEL`. — S1
12. `prop_column`, `reference_columns` and `any_kind_reference_columns` refuse a pair that breaks the implications; `any_kind_reference_columns` writes `references_kinds` sorted; `identity_column` accepts exactly the builder's own identity names (`join_index`, `origin`, `origin_number`, `ref_kind__<n>` included). — S1
13. The builder module imports nothing from `fabulexa_forge` except `SUPPORTED_BASE_FORMAT_VERSION`. — S1
14. The spanning positive fixture builds through the builder and the reader opens it, every registry entry read back verbatim. — S2
15. The spanning positive fixture passes all nineteen checks (C2 and C5 hold by construction). — S3
16. Each negative variant fails exactly its clause, or both clauses where the contract couples two. — S3

**Port ledger (§ The port ledger)**

17. A listed test that fails or errors, setup included, reports as an expected failure whose reason is "awaits the <area> port". — S1
18. A listed test that passes fails the run (strict). — S1
19. A listed id whose file does not exist, or whose file was collected whole without yielding it, fails the session at collection, naming the id. — S1
20. A listed id in a file not collected, or narrowed by node id, has no effect. — S1
21. Keyword, marker and `--deselect` filtering never make an id stale. — S1
22. Under `--lf`, collected listed tests are still marked and the stale-id check is not run. — S1

**Reader (§ Version gate and structural floor; § Registries; § Records-column taxonomy; § Presentation keys; § Documentation view; § Slice-only policy)**

23. The gate admits exactly the vendored version (15) and refuses any other, before the floor; a malformed version is a structure error. — S2
24. A sidecar missing a registry, with a registry or entry that is not an object, or an entry missing a floor member, raises `SidecarStructureError` naming registry, entry and member (one case per row of the doc's floor table). — S2
25. A present but mis-typed optional registry member parses as absent; enum-valued members are carried verbatim, out-of-enum values included. — S2
26. `types()`, `lifecycles()`, `engine_kinds()` return entries in name order, `{}` when none, and include a type whose table has no rows. — S2
27. `role_of` answers per the doc's table: type, engine kind, both (the `types` answer), neither (`KeyError`), out of enum (`RegistryValueError` naming kind and value). — S2
28. `OriginEntry` carries every member verbatim; `TypeEntry.origins` is in origin-id key order while `position` gives the declared order. — S2
29. `ColumnSpec`, `TableSpec` and `BranchEntry` carry the new attributes verbatim and `None` when absent; the row census parses with no `sub_type_rows`. — S2
30. `records_column_role` classes `origin`, `origin_number` and `ref_kind__<n>` as identity and engine-written `prop__` columns as payload; anything else has no role. — S2
31. `origin` and `origin_number` answer as set-once structural columns; `ref_kind__<n>` resolves through its sibling `prop__<n>`. — S2
32. Presentation keys are flat: `kinds()` in block order, `key(kind)` verbatim, `KeyError` for an unclaimed kind; absence is no claims. — S2
33. An incoherent block raises `PresentationKeysInvalidError` naming kind and clause, for each of: kind membership both ways, entry shape, scalar–key-space coupling (`record_index` → `branch` / `false` / `true`), key-space shape. — S2
34. The documentation view's pinned strings cover `origin`, `origin_number`, `ref_kind__<name>` (binding `<name>`) and `join_index`; a state's gloss is `enum_options(type, "state__<L>")`. — S2
35. `is_slice_only` is the declared class alone: a `prop__<type>_type` column and an `entered__<L>` column are refused like any `slice_only` column. — S2

**Removing the sub-type axis (§ Removing the sub-type axis; § Configuration; § Validation Rules)**

36. A config carrying `sub_type` (base rename) or `sub_types` (source table, source event source, kind stream, membership stream) is refused at load as an unknown key. — S2
37. A `keys` value that is a mapping is refused at load on `ExportConfig` and `StreamConfig`, the error naming the kind; a surface name loads. — S2
38. Key election elects one surface per kind, its menu has one line per kind, and a junction member column spanning kinds is typed over each member kind's elected surface. — S2
39. Dimensional `init` proposes each table's role from `role_of`, for a type and for an engine kind. — S2
40. The truncated tape's `Sidecar` carries the three registries verbatim. — S2

**Conformance (§ Conformance)**

41. `validate` returns nineteen results in order C1–C13, C15–C20; `run_check(emit, "C14")` raises `ValueError`. — S3
42. C1 validates against the unmodified schema; an unknown top-level member validates and records no warning. — S3
43. C3 fails on each of its clauses: a name in both registries, a `record_kind` that is no kind, `engine_owned` disagreeing with `engine_kinds`, a missing records table, membership tables other than exactly `collections`, a `references` / `references_kinds` entry that is no kind, a `references_kind_column` not naming the next `ref_kind__<n>`, an `ids_of_kind_in` naming no column of the owner. — S3
44. C4 fails a membership table whose prefix is not `(fork_path, record_id, joined_sim_time, left_sim_time, join_index)` with the pinned types. — S3
45. C5 fails a records table without `record_index`, `origin`, `origin_number` in place, with an any-kind reference's identity columns out of order, or with a `created_by_*` / `deactivated_by_*` column. — S3
46. C6 compares an any-kind tracked reference's `history.value` with `ref_kind__<n>:prop__<n>`. — S3
47. C7 holds the any-kind triple and the fixed pair together. — S3
48. C9: zero rows for a pinned id conforms; two rows fail; a row created after `slice_at` fails; a missing `records__<type>` fails. — S3
49. C11 fails a history kind with no records table and runs with no skip guard. — S3
50. C12 fails on each clause of the vendored registry procedure (types, lifecycle columns, origin positions and links, capacity and booking blocks, collections and `engine_written`, stray `engine_written` or `__` property, lifecycles, engine kinds). — S3
51. C13 fails a temporal attribute on `origin`, `origin_number`, `ref_kind__<n>`, `ref_index__<n>` or `join_index`, and a missing genesis row, with no skip guard. — S3
52. C15 fails `machinery: true` and a `hidden` column. — S3
53. C17 fails an unresolved fixed or any-kind reference, a `ref_index__` mismatch, a kind outside `references_kinds`, an unresolved `ids_of_kind_in` id and an out-of-set `member__<f>__kind`; an inactive target resolves. — S3
54. C18 fails each lifecycle clause; a decision or waiter row fails per the doc's four-row table; a missing clause column fails naming table and column; absent engine tables pass vacuously. — S3
55. C19 fails an unknown `origin`, a link column NULL on its entry's rows or set elsewhere, `origin_number` NULL off a listed row or set on one, a duplicate `(origin, origin_number[, link])`, and an engine row whose `origin` is not `engine`. — S3
56. C20 fails a gap or repeat in `join_index` and a `joined_sim_time` that decreases as it rises. — S3
57. A sidecar-named object missing from the catalog is a C2 failure plus a recorded skip, never a raise; C9's table existence is the one require-exists exception. — S3

**Carriage (§ Corrupted-emit attribute carriage; § Affected Subsystems → Derivations)**

58. The corrupter writer copies the sidecar's top level verbatim and renders each table's `engine_owned` / `engine_written` and each column's `engine_written`, `references_kinds` (sorted), `references_kind_column` and `ids_of_kind_in`; a `None` member renders no key; a `schema_drift`-touched column keeps them. — S3
59. A corrupted emit whose operations leave names and types alone passes C1, C3 and C12 when its input did. — S3
60. The truncated tape's records relation carries `origin` and `origin_number` verbatim. — S3

## Gates

| Gate | Sprints | Proves |
|---|---|---|
| `flock ~/.claude/handoffs/control2/gate.lock make check`, every phase | 1–3 | Lint and mypy strict over `src` are clean (so no half-removed surface survives), and every test passes except the ledgered ones, which fail as expected; strictness plus the stale-id check prove the ledger exact in both directions |
| A second full run with a different `pytest-randomly` seed, at sprint 1's seeding | 1 | The seed is order-stable: no ledgered test passes under another order |
| CI on the pushed commit (control) | 1–3 | The "lint + typecheck + test" and Kafka rig jobs are green; the Kafka job is the only proof for the two ledgered Kafka ids, since no local broker runs |
| The ledger has no `fixture-builder` area at sprint 1's end, no `reader` area at sprint 2's, no `conformance` area at sprint 3's | 1–3 | The doc's "this design empties the reader, conformance and fixture-builder areas" |
| No `sub_type` / `subtype` / `record_roles` / `union_safe` / `combined_claim` identifier left in `src/` or the config grammar | 2 | Invariant 3 (no sub-type surface), which no test can decide by absence |
| Each claim above mapped to a test, or listed as a gap, in the sprint's delivery check | 1–3 | The sprint built what it claims |
