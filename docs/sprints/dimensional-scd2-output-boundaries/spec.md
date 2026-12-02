# Sprint: dimensional-scd2-output-boundaries

Sprint 5 of Doc 2's cut (`docs/sprints/dimensional-over-declared-types-cut.md`).
Design: `docs/architecture/pending/dimensional-over-declared-types.md` § SCD-2 version
boundaries, Decisions 26–31, claims 72–76 (cited below as "the doc").

## Purpose

An `scd: type2` table gets a new version only when a tracked column it outputs
changes, so a consumer of a dimension on a type that runs a lifecycle reads one row
per real change of its columns, not one per lifecycle step: on a security-logs-shaped
builder emit, `init`'s `dim_host` falls from 63.00 to 3.00 versions per host. An
author writes nothing new; the one config this refuses is a type-2 table that outputs
no tracked column at all.

## Scope

**Capabilities touched:**
- dimensional: scd2-boundaries-over-projected-tracked-columns,
  scd2-refuses-table-without-projected-tracked-column,
  scd2-merge-repeated-any-kind-id
- test-infrastructure: scd2-boundary-builder-emits

**Not included:**
- The versioned-intervals derivation (`derivations/versioned_intervals.py`): unchanged;
  it already takes the tracked set as an argument (the doc, Decision 8).
- The `history_interval` grain: it composes the derivation over its one property.
- The QA gates (`tools/qa/`): unchanged (the doc, Decision 30).
- `init`: unchanged; its type-2 rule (Decision 25) already reads the proposed columns.
- The spanning fixture: unchanged (the doc, Decision 31).
- Merging versions whose *rendered* values collide: Invariant 13 stands (Decision 29).

## Breaking Changes

- **What a consumer reads.** A type-2 table no longer holds versions that start at a
  change of a tracked column it does not project. Every remaining version differs
  from the one before in the source value of at least one projected tracked column.
  `valid_from` values that remain are unchanged; `valid_to` of a version now ends at
  the next remaining version.
- **What an author writes (one corner).** A type-2 table that projects no tracked
  column, which loads today when its kind has any tracked column, is refused by
  `Scd2NeedsHistory`. Under the old rule each of its versions repeated the one before
  in every output column but the window. Remedy (in the message): project a tracked
  column, or declare `scd: type1`.
- **Messages.** `Scd2NeedsHistory` splits its combined message into two: a missing
  `valid_from` key column, and no projected tracked column (below).
- **Internal.** `_collect_tracked_props` is replaced by `projected_tracked_props`.

## Decisions

The doc's Decisions 26–31 hold the design. Planning decisions:

1. **One phase per mechanism.** Phase 1 changes the boundary set and the refusal
   together, because they are atomic: once boundaries are the projected set, a table
   projecting none has an empty set, which the refusal must catch, and the six tests
   that use that shape go red until migrated. The any-kind merge is independent of
   both and lands in phase 2 with its own emit.
2. **The claim emits live in one helper module beside `_spanning.py`**
   (`tests/exporters/dimensional/_scd2_emits.py`), so the tests and both demos read
   the same emits. Built through `write_emit` only (claim 67).
3. **"Before" is measured, not exported.** After phase 1 the exporter cannot produce
   the old version count; claim 72's "63" is decided by composing
   `build_versioned_intervals_sql` over the kind's whole tracked set (read from the
   sidecar) on the same emit, beside the export's 3.
4. **`test_build_scd2_sql_no_tracked_props_yields_empty_filter` is deleted.** It calls
   `build_scd2_sql` directly on a table that validation now refuses, to test a branch
   that cannot be reached (Trust internal code). Its subject moves to claim 75's
   validation test.
5. **The six incidental tests gain a projected tracked column**, the least edit that
   keeps each test's subject (date keys, provenance stamps, FK closure, a rendering):
   project one tracked `prop__` column of the kind they already build with `from:`.
   An assertion that enumerates the table's columns or rows is updated to match; an
   assertion about the test's own subject is not changed.

## Success Criteria

- [ ] Claims 72–76 each decided by a named test (delivery check maps them).
- [ ] On the security-logs-shaped emit (120 records, 60 lifecycle flips, 2 property
      changes), `init`'s type-2 stub exported unedited holds 3.00 versions per record;
      the kind's whole tracked set composes 63.00 on the same emit.
- [ ] `make check` green through the gate script, ledger exact (no XPASS, no stale id).
- [ ] `tests/qa/` green: all five gates PASS on `init`'s proposal; a type-2 table still
      holds more than one version of some record.
- [ ] No `_collect_tracked_props` reference remains (`find_references`).

## Contracts

### `src/fabulexa_forge/exporters/dimensional/scd.py`

```python
def projected_tracked_props(
    table_decl: "TableDecl",
    sidecar: "Sidecar",
    source_table_name: str,
) -> frozenset[str]:
    """The history-tracked properties an scd: type2 table projects: its version boundaries.

    `<p>` is in the set when some column of `table_decl` carries `prop__<p>` as its
    single source (`resolve_carried_source_column`: `from`, a `derived` value
    rendering, an instant- or parse-shape `date_ref`) and the sidecar marks
    `prop__<p>` of `source_table_name` `history_tracked: true`. A `filter` key, a
    bound-shape `date_ref`, `derived: scd_window` and `null` project nothing. A
    tracked column of the kind that no column carries is not in the set, so it sets
    no version boundary (the doc, Decision 26). Replaces `_collect_tracked_props`.
    Reads the sidecar only; never reads data.

    Args:
        table_decl: The `scd: type2` records-grain table.
        sidecar: The open emit's sidecar.
        source_table_name: The table's resolved `records__<kind>` name.

    Returns:
        Property names without the `prop__` prefix; empty when the table projects no
        tracked column (refused earlier by `check_scd2_needs_history`).

    Raises:
        TableNotFoundError: `source_table_name` is not in the sidecar.
    """
    ...


def build_scd2_sql(
    table_decl: "TableDecl",
    source_table_name: str,
    sidecar: "Sidecar",
    anchor: "EffectiveAnchor | None",
    fork_path: str,
) -> str:
    """Build the SELECT SQL for an scd: type2 records grain.

    Unchanged signature. Behavior changes:

    - The versioned-intervals derivation is composed over
      `projected_tracked_props(table_decl, sidecar, source_table_name)`, not over
      every tracked column of the kind; the same set is handed to
      `build_scd2_column_expr_flag` as `tracked_props` (each column's tracked/static
      class is unchanged, since a column's own source is in the set exactly when it
      is tracked). Precondition: the set is non-empty (`check_scd2_needs_history`).
    - When a projected tracked property's sidecar column carries
      `references_kind_column` (a tracked any-kind reference), the versioned relation
      passes through a merge before the columns are projected (the doc, Decision 28):
      a version row whose presented source value of every projected tracked property
      equals the previous version row's of the same `record_id` (`IS NOT DISTINCT
      FROM`, ordered by `version_start`) is dropped, and each remaining row's
      `version_end` is the next remaining row's `version_start` of the same record
      (`NULL` on the last). The presented value is the id portion
      (`split_any_kind_history_value`) for an any-kind reference and the history
      value (codec `VARCHAR`) otherwise — source values, never a rendering
      (Decision 29). Without a projected any-kind reference no merge is composed.
    - Ordering is unchanged: `(record_id, version_start)`.

    Args:
        table_decl: The output table declaration (scd: type2, grain: records).
        source_table_name: The resolved records__<kind> DuckDB table name.
        sidecar: The open emit's sidecar.
        anchor: The resolved EffectiveAnchor, or None.
        fork_path: The sole branch fork_path.

    Returns:
        A complete, deterministic SELECT composing the derivation (merged where
        above) and the reader records relation.

    Raises:
        ExportError: A column's declared-type read finds source_table_name missing
            from the sidecar (build_scd2_column_expr_flag).
    """
    ...
```

The module docstring's "Tracked/static split rules" gains the boundary rule: boundaries
are the projected tracked properties.

### `src/fabulexa_forge/exporters/dimensional/validation.py`

```python
def check_scd2_needs_history(
    table_decl: "TableDecl",
    source_table_name: str,
    sidecar: "Sidecar",
) -> None:
    """Enforce Scd2NeedsHistory: an scd: type2 table can be versioned.

    Unchanged signature and position. Refuses, in this order:
    1. a flag-absent emit (unchanged message);
    2. no `derived: scd_window` `valid_from` column in `key`:
       "scd type2 table '{table}' needs a valid_from scd_window column in its key";
    3. `projected_tracked_props(table_decl, sidecar, source_table_name)` empty — the
       table projects no tracked column, whatever its kind declares (the doc,
       Decision 27): "scd type2 table '{table}' projects no history-tracked column,
       so it has no versions to keep; project a tracked column here, or declare
       scd: type1".

    Args:
        table_decl: The output table declaration (scd: type2).
        source_table_name: The resolved records__<kind> DuckDB table name.
        sidecar: The open emit's sidecar.

    Raises:
        ExportError: Any of the three refusals above; also when source_table_name
            is not in the sidecar (unchanged message).
    """
    ...
```

### `tests/exporters/dimensional/_scd2_emits.py` (test helper)

```python
def write_lifecycle_dimension_emit(
    dest: Path,
    records: int,
    flips: int,
    changes: int,
) -> None:
    """Write the security-logs-shaped emit (the doc, Decision 31) into `dest`.

    One dimension type `host` (origin `listed`; lifecycle `posture`: `clean`
    initial, `flagged`, `retired` terminal; tracked author property
    `prop__os_version` VARCHAR) with `records` records `h000`..., all created at 0
    under a `runtime` anchor (UTC, 2024-01-01), sim times whole seconds in ns. Each
    record's `state__posture` flips `clean`/`flagged` at 10 s, 20 s, ... `flips`
    times; `os_version` goes `v0` at 0 then `v1`..`v<changes>` at instants 5 s after
    evenly spaced flips, never on a flip instant. The kind's tracked set is
    `os_version`, `state__posture`, `run__posture`; a table projecting only
    `os_version` has `1 + changes` versions per record, the whole set
    `1 + flips + changes`. Through `write_emit` only; the records rows carry each
    record's slice values.
    """
    ...


def write_any_kind_same_id_emit(dest: Path) -> None:
    """Write the emit of claim 73 (the doc, Decision 31) into `dest`. Phase 2.

    Types `customer` (dimension) with records `x1`, `x2` and `order` (fact) with
    record `x1` — one id in two kinds, legal since `record_id` is unique only
    within a kind. A dimension engine kind `engine__queue` (as the spanning
    fixture's) with a tracked any-kind reference `head` over `customer` and
    `order`, and a tracked property `depth` (BIGINT). Two queues, created at 0
    with `head` NULL and `depth` 0: `q01`'s `head` goes `order:x1` at 10 s,
    `customer:x1` at 20 s, `customer:x2` at 30 s, its `depth` never changing;
    `q02`'s `head` follows the same trail and its `depth` changes to 1 at 20 s.
    Projecting `head` and `depth`: `q01` merges its 20 s version (3 versions:
    0, 10 s, 30 s), `q02` keeps it (4 versions). Through `write_emit` only.
    """
    ...
```

## Phases

### Phase 1: Versions over projected tracked columns

**Delivers:** `projected_tracked_props`; `build_scd2_sql` composing the derivation
over it; `check_scd2_needs_history` refusing a type-2 table that projects no tracked
column; the security-logs-shaped helper emit; the six incidental tests migrated;
claims 72, 74 (security-logs emit) and 75.
**Demo:** On the security-logs-shaped emit (120, 60, 2), exports `init`'s proposal
unedited to DuckDB and prints `dim_host`'s rows, records and versions per record
(3.00), beside the whole-tracked-set count composed from the derivation (63.00); then
validates a type-2 table over `host` projecting only static columns and prints the
refusal. Succeeds on 3.00 / 63.00 and the refusal naming the table.
**Contracts:** `projected_tracked_props`, `build_scd2_sql` (first bullet),
`check_scd2_needs_history`, `write_lifecycle_dimension_emit`.
**Steps:** `source → migrate (fan-out, 4 files) → author (1 file)` (Decision 1: atomic).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/dimensional/scd.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/validation.py` |
| Create | `tests/exporters/dimensional/_scd2_emits.py` |
| Modify | `tests/exporters/dimensional/test_date_ref.py` |
| Modify | `tests/exporters/dimensional/test_provenance.py` |
| Modify | `tests/exporters/dimensional/test_fk_closure.py` |
| Modify | `tests/exporters/dimensional/test_scd2_renderings.py` |
| Modify | `tests/exporters/dimensional/test_scd.py` |
| Create | `docs/sprints/dimensional-scd2-output-boundaries/demos/phase_1_projected_boundaries.py` |

**Tests:**
- Migrate (intent preserved; Decision 5), each now red with the new refusal:
  `test_date_ref.py::test_scd_window_bound_key_without_sibling_compiles_and_executes`;
  `test_provenance.py::test_references_stamps_bound_shape_date_ref_in_declaration_order`
  and `::test_window_bounds_stamps_bound_shape_date_ref_in_declaration_order`;
  `test_fk_closure.py::test_type2_filtered_dim_closes_over_filtered_records` and
  `::test_unfiltered_records_dim_compiles_unnarrowed_sql[type2]`;
  `test_scd2_renderings.py::test_decimal_source_class_blind_constant_matches_records_grain`.
- Author, `test_scd.py`:
  - Delete `test_build_scd2_sql_no_tracked_props_yields_empty_filter` (Decision 4).
  - `test_scd2_needs_history_raises_no_tracked_column`: match the new message.
  - `test_scd2_needs_history_raises_missing_valid_from_key`: match the new key message.
  - New (claim 75): a kind with tracked columns, a type-2 table projecting only
    static columns and the window → `ExportError` naming the table with the remedy;
    the same table plus one `from: prop__<tracked>` passes.
  - New (claim 72): on `write_lifecycle_dimension_emit(_, 3, 6, 2)`, a type-2 table
    projecting `os_version` holds 3 versions per record, starting at 0 and at the two
    change instants; none starts at a flip instant.
  - New (claim 72): the same emit, a table projecting `state__posture` only versions
    at 0 and each flip (7 per record), and none at an `os_version` change.
  - New (claim 72): `os_version` projected only through `derived: value_map` counts
    as projected: the same 3 versions.
  - New (claim 72, the measure): on `(120, 60, 2)`, `init`'s proposal exported
    unedited gives `dim_host` 3.00 versions per record; the derivation composed over
    the kind's whole tracked set gives 63.00 on the same emit.
  - New (claim 74): on the security-logs emit, no two consecutive versions of one
    record carry the same `os_version` (consecutive rows by `valid_from`).
  - New: `projected_tracked_props` returns `{os_version}` for that table, ignores a
    `filter` key on a tracked column, a bound-shape `date_ref` and `null`.
- Existing that must still pass: the rest of `test_scd.py`,
  `test_scd2_renderings.py::test_decimal_per_version_rendering_and_election_invariant`
  (claim 74's rendering half: collided rendered values still two versions),
  `test_windowing.py`, `test_spanning_fk_closure.py`, `tests/qa/`.

### Phase 2: Merge where an any-kind id repeats, and the horizon

**Delivers:** Decision 28's merge in `build_scd2_sql`; the any-kind same-id emit;
claims 73, 74 (any-kind emit) and 76.
**Demo:** On `write_any_kind_same_id_emit`, exports a type-2 table over
`engine__queue` projecting `head` and `depth` and prints each queue's versions
(`q01` 3 at 0 / 10 s / 30 s with `valid_to` 10 s / 30 s / NULL; `q02` 4); then, on
the security-logs emit, compiles the type-2 table over the truncated tape at two
horizons and prints that each holds the full export's versions starting at or before
it. Succeeds when both match.
**Contracts:** `build_scd2_sql` (second bullet), `write_any_kind_same_id_emit`.
**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/dimensional/scd.py` |
| Modify | `tests/exporters/dimensional/_scd2_emits.py` |
| Modify | `tests/exporters/dimensional/test_scd.py` |
| Create | `docs/sprints/dimensional-scd2-output-boundaries/demos/phase_2_any_kind_merge.py` |

**Tests (`test_scd.py`):**
- Claim 73: on the any-kind emit, the type-2 table over `head` and `depth` gives
  `q01` versions at 0, 10 s, 30 s (`valid_to` 10 s, 30 s, NULL) with `head`
  `NULL`, `x1`, `x2`; `q02` versions at 0, 10 s, 20 s, 30 s.
- Claim 73: projecting `head` alone merges the 20 s version on both queues.
- Claim 74: on the any-kind emit, no two consecutive versions of one record carry the
  same (`head`, `depth`).
- No merge without an any-kind reference: on the security-logs emit the compiled SQL
  of a table projecting `os_version` composes no merge (and its rows equal phase 1's).
- Claim 76: for each claim emit and each of two horizons (one between changes, one
  just after a merged instant on the any-kind emit), the type-2 table compiled over
  the truncated tape at T (as `test_spanning_fk_closure.py`'s claim 22 test compiles)
  holds exactly the full export's versions with `valid_from` ≤ T, the same
  `valid_from`s, and `valid_to` NULL on each record's last.
- Existing that must still pass: claim 41's per-version any-kind id test (spanning
  `head`), `test_trace_domain.py` (claim 70), everything phase 1 lists.

## What Doesn't Change

- `derivations/versioned_intervals.py` and its tests: the derivation keeps its
  signature and output; only its caller's argument changes (Decision 8).
- `build_scd2_column_expr_flag`: signature and per-column behavior unchanged.
- `grains.py` (`history_interval` composes the derivation over one property).
- `windowing.py`: `valid_from` stays horizon-invariant, `valid_to` varies, type-2 stays
  `upsert`; the reading needs no change (the doc's knock-on table).
- `populations.py`: an FK into a type-2 dimension closes over its records relation.
- `init.py`: its type-2 decision and per-column evidence comments.
- `tools/qa/` (Decision 30), the companion README template, the spanning fixture
  (Decision 31), `tests/port_ledger.yaml` (no ledgered test passes; the probe ran).
- `Scd2TrackedSiblingRefused`, `Scd2ColumnModeSupported`: unchanged and run as before.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/exporters/dimensional/scd.py` | `projected_tracked_props` replaces `_collect_tracked_props`; derivation over it (P1); any-kind merge (P2) |
| `src/fabulexa_forge/exporters/dimensional/validation.py` | `check_scd2_needs_history` reads the projected set; split messages (P1) |
| `tests/exporters/dimensional/_scd2_emits.py` | New: security-logs-shaped emit (P1); any-kind same-id emit (P2) |
| `tests/exporters/dimensional/test_scd.py` | Claims 72, 74, 75 (P1); 73, 74, 76 (P2); one test deleted, two messages updated |
| `tests/exporters/dimensional/test_date_ref.py` | One type-2 table gains a projected tracked column |
| `tests/exporters/dimensional/test_provenance.py` | Two type-2 tables gain a projected tracked column |
| `tests/exporters/dimensional/test_fk_closure.py` | Two type-2 tables gain a projected tracked column |
| `tests/exporters/dimensional/test_scd2_renderings.py` | One type-2 table gains a projected tracked column |
| `docs/sprints/dimensional-scd2-output-boundaries/demos/phase_1_projected_boundaries.py` | Phase 1 demo |
| `docs/sprints/dimensional-scd2-output-boundaries/demos/phase_2_any_kind_merge.py` | Phase 2 demo |
