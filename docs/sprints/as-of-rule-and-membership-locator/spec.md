# Sprint: as-of-rule-and-membership-locator

Sprint 1 of Doc 4's cut (`docs/sprints/shared-surfaces-and-windowed-export-cut.md`).
Design: `docs/architecture/pending/shared-surfaces-and-windowed-export.md` § The as-of
rule, § Membership tables through the reader, § The membership derivations' tests,
§ Tests and the port ledger; Decisions 4–9, 17, 20; claims 1–24 (cited below as "the
doc"). The doc holds the semantics; this spec holds the contracts, phases and tests.

## Purpose

Every reconstruction of a records row reads a property's value at an instant by one
as-of rule, and every membership read finds its table through the reader's sidecar
entry. An author sees it on a corrupted emit: a dimensional type-2 table built from a
`history` with an injected `NULL` now carries that `NULL` in the version it starts,
and base, the windowed exports and the source event log give a tied property the same
value, the least one, whatever order the rows were written in.

## Scope

**Capabilities touched:**
- derivations: as-of-tie-order, shared-tracked-carry, scd2-versions-on-the-carry,
  records-filter-rename, membership-through-the-locator
- reader: membership-relation-through-the-locator, documentation-table-entry,
  records-kind-from-table-removed
- companion: dictionary-family-and-kind-from-the-entry
- test-infrastructure: scd2-tests-on-conformant-emits,
  membership-scaffold-on-real-collections

**Not included:** the recipe world, the horizon suite, the small test-side corrections
and the `incremental`, `exporters`, `writers` and `recipes` ledger entries (sprint 2);
Decision 21's diagnosis (sprint 2); streaming's, playback's and the corrupter
manifest's own name composition (their ports, the doc's § Forward constraints
introduced); `join_index` in the membership derivations' output (Decision 8: not
added).

## Breaking Changes

- **The as-of rule on a non-conformant emit.** On tied or `NULL`-after-creation
  `history` rows, state-at, the truncated records presenter and the SCD-2 version
  reconstruction answer per the doc's as-of rule (least tied value, `NULL` carried).
  On a conformant emit no value changes (Claim 11).
- **`discriminator_filter` becomes `records_filter`** on
  `build_records_relation_sql` and `build_versioned_intervals_sql` (Decision 20).
  Keyword callers (dimensional's `scd.py`, `grains.py`, `populations.py`, and the
  tests) are renamed; positional callers are unaffected. Values unchanged.
- **An absent membership pair's error** is the locator's `TableNotFoundError`, naming
  `(owner, property)` instead of a composed table name, from every membership
  derivation and the reader's membership relation.
- **`records_kind_from_table` is removed** from `fabulexa_forge.reader` (its last
  caller, the dictionary, reads the entry).
- **Test-internal.** The derivations' membership scaffold in
  `tests/derivations/_fixtures.py` builds the two real collections instead of mapping
  format-13 ones; `membership_collection` and its old-collection mapping go.

## Decisions

The doc's decisions hold the design. Planning decisions (numbered for the control
report):

1. **Two sprints, as the doc proposes.** The code confirms it: every `src/` change the
   doc makes is in derivations, the reader or the companion, so sprint 1 takes them all
   and sprint 2 is test-side but for a possible Decision 21 fix.
2. **The companion entry lookup (Decision 7, claims 14, 15) rides sprint 1** with the
   locator: one theme, a table known by its sidecar entry. Claim 15's byte-identity is
   shown over the recipe fixture as sprint 1 finds it (it holds
   `membership__engine__queue__waiters` since the triage), by phase 4's demo run once
   from the worktree and once from the main checkout (the baseline code), digests
   equal. Doc fix made in the cut commit.
3. **Rebuild before change, scoped to the replaced mechanism.** Phase 1 moves the
   versioned-intervals and dimensional SCD-2 tests onto conformant emits: a probe run
   found 44 of their 70 emits fail C11/C13 (no creation seeds) or C6. Seeds are
   written per test as scenario data; neither `write_emit` nor the shared `_build_emit`
   changes (`_build_emit` also serves the record-index, presentation-key and
   truncated-tape tests). The state-at, state-at end, truncated-records,
   row-state-events and dimensional windowing tests (82 non-conformant emits, already on
   the builder since Doc 3) stay as they are: the change gives them a tie-order term and
   an extraction that leave untied rows' answers alone. Listed for control. Doc fix
   made in the cut commit.
4. **`build_tracked_carry_sql` lives in `derivations/properties.py`** beside
   `build_history_asof_join`, the shared as-of builders in one module, and like it is
   not exported from `derivations/__init__.py` (both callers are inside derivations).
5. **The tied-emit test is a new file, `tests/derivations/test_as_of_rule.py`.** Its
   SCD-2 reader is `build_versioned_intervals_sql`, which every type-2 table and the
   history-interval grain compose verbatim (`test_scd2_sql_embeds_versioned_intervals_derivation`).
6. **The membership scaffold is rewritten in place** in `tests/derivations/_fixtures.py`
   (one module, its three consumers unchanged in their imports' shape), and its own
   C1–C20 test (Claim 16) lives in `test_membership_events.py`.
7. **The membership tests are rebuilt before the locator changes** (phase 3 before
   phase 4): a composed name finds the same table on a conformant emit, so the rebuilt
   tests pass on the old code and guard phase 4.
8. **Contracts come from the doc's § Interface Contracts**, which already gives every
   changed signature and docstring; no architect pass.

## Success Criteria

- [ ] Claims 1–24 each decided by a named test; the delivery check maps each to file
      and line (Claim 15's byte-identity: phase 4's demo digests from both checkouts).
- [ ] On the tied emit, built in either insertion order, the truncated presenter,
      state-at (horizon + 1), row-state-events and the SCD-2 version give r1 `a` = the
      least tied value at *t1*, `b` = the non-`NULL` value, `a` = `NULL` at *t2*.
- [ ] `test_scd.py`, `test_scd2_source_filter.py`, `test_scd2_renderings.py` and
      `test_grains.py` are unedited after phase 1 and pass at sprint end.
- [ ] No `discriminator_filter` and no `records_kind_from_table` in `src/` or `tests/`;
      no `membership__` name composed in `src/fabulexa_forge/derivations` or
      `src/fabulexa_forge/reader/relations.py`.
- [ ] The 44 `derivations` ledger ids are gone and the `derivations:` key is removed.
- [ ] `make check` green through the gate script, ledger exact (no XPASS, no stale id).

## Contracts

### `src/fabulexa_forge/derivations/properties.py`

```python
def build_history_asof_join(
    fork_path: str,
    kind: str,
    prop: str,
    alias: str,
    bound_ns: int | None,
    *,
    inclusive: bool,
) -> tuple[str, str]:
    """Build a LEFT JOIN resolving one property's as-of history value.

    The as-of rule: the value of the record's latest history row for
    (kind, prop) at or before the bound (inclusive=True) or strictly before it
    (inclusive=False), every row when bound_ns is None. NULL is carried as
    NULL. Rows tied on record and instant resolve to the least value in
    VARCHAR order, a non-NULL value beating NULL; the answer never depends on
    row order in the emit. A windowed rank (sim_time DESC, then value ASC
    NULLS LAST), one probe per record; shared by both state-at entry points
    and the truncated records presenter. The history read stays
    schema-qualified and binds physical, as today.

    Args / Returns: as today.
    """


def build_tracked_carry_sql(
    fork_path: str,
    kind: str,
    tracked_props: Sequence[str],
    probes_cte: str,
    probe_time_column: str,
    probe_columns: Sequence[str],
) -> str:
    """Carry each tracked property's as-of value onto every probe row.

    The one window carry behind row-state-events' tracked after-image and the
    SCD-2 version reconstruction (extracted from row_state_events'
    _build_fold_cte). The kind's history rows for tracked_props are
    interleaved with the probe rows per record_id and ordered by time, a
    history row sorting before a probe at the same instant (the bound is
    inclusive) and tied history rows sorting so the carried value is the
    least; each property's value is carried under that one window, wrapped
    so a NULL history value is a real carry. One sort however many
    properties. Exactly one output row per probe row. Reads "history"
    unqualified, so under the base_relations shadow wrap it reads the
    truncated presentation, as its callers do today.

    Args:
        fork_path: The sole branch fork_path.
        kind: The record kind.
        tracked_props: The history-tracked properties to carry (bare names),
            in output order; may be empty (the probes pass through alone).
        probes_cte: The name of a CTE in the enclosing WITH holding the probe
            rows; it has a record_id column.
        probe_time_column: The probe CTE's sim-time column (ns) each probe is
            read at.
        probe_columns: The probe CTE's columns passed through, in order,
            record_id and probe_time_column included.

    Returns:
        A SELECT body: probe_columns, then one VARCHAR column "_v<i>" per
        tracked_props[i] holding its as-of value at the probe's time.
    """
```

### `src/fabulexa_forge/derivations/row_state_events.py`

`build_row_state_events_sql` and every column producer are unchanged in signature and
output. `_build_fold_cte` composes `build_tracked_carry_sql` over the `_events` CTE
(probe time `event_sim_time`, probe columns `record_id`, `event_sim_time`,
`event_class`) instead of building the window itself; no second copy of the carry
remains in the module.

### `src/fabulexa_forge/derivations/versioned_intervals.py`

```python
def build_versioned_intervals_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    tracked_properties: frozenset[str],
    records_filter: Mapping[str, str | list[str]],
) -> str:
    """Build the canonical versioned-intervals SELECT for a kind over history.

    One row per (record_id, version_start). Version boundaries are the union
    of the tracked properties' change points, set-deduplicated on (record_id,
    sim_time) and, when records_filter is non-empty, restricted to the
    record_ids it selects (a semi-join on the reader records relation).
    version_end is the next boundary (NULL on a record's last version). Each
    tracked property's value at version_start is read by the as-of rule
    through build_tracked_carry_sql (probes: the versioned rows, probe time
    version_start): the latest row at or before version_start, NULL carried
    as NULL, same-instant ties to the least value. No ASOF JOIN remains.
    Projected as prop__<p>, codec VARCHAR, in sidecar column order. A
    duplicated history or records row adds no version row. Ordered by
    (record_id, version_start).

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from require_single_branch.
        kind: The record kind whose history is reconstructed.
        tracked_properties: The history-tracked properties forming version
            boundaries; non-empty, pre-validated by the mode.
        records_filter: Column -> required value or list of alternatives
            restricting the record set (the dimensional source.filter); an
            empty mapping applies no restriction. Passed explicitly; no default.

    Returns:
        A complete SELECT: record_id, version_start, version_end, then
        prop__<p> per tracked property.

    Raises:
        TableNotFoundError: records__<kind> is not in the sidecar.
        ExportError: A records_filter column's sidecar type is not one the
            shared typed-literal renderer recognizes (from the reader records
            relation).
    """
```

`_build_prop_asof_join` is deleted with its last caller.

### `src/fabulexa_forge/reader/relations.py`

```python
def build_records_relation_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    records_filter: Mapping[str, str | list[str]],
) -> str:
    """Build a faithful SELECT over records__<kind>.

    Unchanged but for the parameter's name (Decision 20): filtered to
    fork_path and to records_filter, each entry rendered by
    render_predicate_condition against the column's sidecar type, all
    entries AND-joined; the kind's full sidecar column list; no ORDER BY.

    Args:
        records_filter: Column -> required value or list of alternatives;
            an empty mapping selects all rows.
        (others as today)

    Returns / Raises: as today.
    """


def build_membership_relation_sql(
    sidecar: "Sidecar",
    fork_path: str,
    owner_kind: str,
    property_name: str,
    where_predicate: Mapping[str, str | list[str]],
) -> str:
    """Build a faithful SELECT over the membership table for (owner_kind, property).

    The table is the entry Sidecar.membership_table(owner_kind,
    property_name) returns; its name and columns are read from the entry,
    never composed. Otherwise unchanged: filtered to fork_path and the
    predicate over elem__ columns, the table's full sidecar column list, no
    ORDER BY.

    Raises:
        TableNotFoundError: No membership entry for (owner_kind,
            property_name), with the locator's message.
        ExportError: A predicate column's sidecar type is not one the shared
            typed-literal renderer recognizes (unchanged).
    """
```

### `src/fabulexa_forge/reader/documentation.py`

```python
class Documentation:
    def table_entry(self, table_name: str) -> TableSpec:
        """One declared table's sidecar entry, verbatim.

        The companion reads a table's family from `category` ("records",
        "membership" or "fixed"; in format 15 the one fixed table is
        `history`) and a records table's kind from `record_kind`. Read from
        the sidecar entry, never from the table name.

        Args:
            table_name: A table the sidecar declares.

        Returns:
            The entry, as `Sidecar.table(table_name)` returns it.

        Raises:
            TableNotFoundError: table_name is not declared by the sidecar.
        """
```

### `src/fabulexa_forge/reader/records_columns.py`, `reader/__init__.py`

`records_kind_from_table` is deleted and dropped from the reader's exports.

### `src/fabulexa_forge/exporters/companion/dictionary.py`

The structural-rewrite lookup takes a provenance source table's family from
`doc.table_entry(source_table).category` per the doc's Decision 7 table (`records` →
records, `membership` → membership, `fixed` named `history` → history, any other
`fixed` → none). `resolve_column_enum_options` takes the kind from the entry's
`record_kind` when its `category` is `records`, and returns `()` for any other entry.
The `records__` prefix strip and the `membership__` prefix test go, with
`_MEMBERSHIP_TABLE_PREFIX`. Signatures of the public resolvers are unchanged.

### `src/fabulexa_forge/derivations/membership_events.py`, `membership_state_at.py`, `truncated_tape.py`

`resolve_membership_columns`, `build_membership_events_sql`,
`build_membership_state_at_sql` and `build_truncated_membership_sql` keep their
signatures and outputs; each resolves its table through
`Sidecar.membership_table(owner_kind, property_name)` (the doc's contract for
`resolve_membership_columns` gives the docstring) and raises `TableNotFoundError` for
an absent pair through the locator; the first two still raise `ExportError` for an
unresolvable field.

### `src/fabulexa_forge/exporters/dimensional/scd.py`, `grains.py`, `populations.py`

Keyword arguments and local names `discriminator_filter` become `records_filter`;
behavior and values unchanged.

## Phases

Review protocol for every phase: the reviewer lists each file of the phase diff it
read, and for each claim of the phase cites the deciding test by file and line. An
approval without both lists is re-run, not counted (RULES § Known traps).

Rules for every implementer and reviewer prompt (RULES):
- Never write a bare base-format version literal in a test or source file; compare
  against `SUPPORTED_BASE_FORMAT_VERSION` or the vendored contract.
- A gate's exit code is the command's own (make's, never a trailing echo's); read
  pytest's summary line before any commit. XPASS(strict) and stale ledger ids are red.
- Heavy runs (`make check`, a full `uv run pytest`, several test directories) go
  through `~/.claude/handoffs/control2/gate <command>`; never `flock` the lock files
  directly. Pre-commit and targeted pytest of a few files need no gate.
- `rm` only with a literal path typed out, or `"${VAR:?}"` of a variable set in the
  same command; never a command substitution, a path read from a file, or chained
  after another command.
- Never touch `~/projects/fabulexa_composite` or `~/projects/leos_claude_starter`.
- Every emit a test writes goes through `write_emit`; a deliberately non-conformant
  emit names, in its test's docstring, the conformance check it breaks.

### Phase 1: SCD-2 and versioned-intervals tests on conformant emits

**Delivers:** the tests of the reconstruction whose read mechanism phase 2 replaces,
on emits that pass C1–C20, green on the unchanged code (rebuild before change).
**Demo:** a rebuilt SCD-2 emit validates clean and its versioned intervals and type-2
rows print as the tests assert.
**Contracts:** none (test-only; no `src/` file changes).
**Steps:** none (single implementer).

Every emit in the four files passes C1–C20 (`fabulexa_forge.reader.conformance.validate`)
unless its test's subject is the defect (for example
`TestErrors::test_missing_records_table_raises_table_not_found`, C8); such a test keeps
its emit and its docstring names the check. Creation seeds (one `history` row per
tracked property at the record's `created_sim_time`, the property's value then, `NULL`
if absent) are added to each test's own history rows; each test keeps its name,
subject and assertions, and an expected value changes only where a seed itself adds a
version boundary the contract requires, with a comment saying so. `write_emit` and
`tests/derivations/_fixtures.py` do not change.

**Files:**
| Action | File |
|--------|------|
| Modify | `tests/derivations/test_versioned_intervals.py` |
| Modify | `tests/exporters/dimensional/test_scd.py` |
| Modify | `tests/exporters/dimensional/test_scd2_source_filter.py` |
| Modify | `tests/exporters/dimensional/test_scd2_renderings.py` |
| Create | `docs/sprints/as-of-rule-and-membership-locator/demos/phase_1_conformant_scd2_emits.py` |

**Tests:**
- Each of the 17 versioned-intervals emits, the 22 non-conformant `test_scd.py` emits,
  the 4 `test_scd2_source_filter.py` emits and the one C6 emit of
  `test_scd2_renderings.py` either passes C1–C20 or is a named defect.
- A test per file (or one shared assertion helper per file) validates the file's
  conformant emits, so a later edit cannot silently drop a seed.
- Every existing test in the four files passes on the unchanged `src/`.

### Phase 2: One as-of rule

**Delivers:** the tie order in the single-horizon rank, the shared window carry behind
row-state-events and the SCD-2 versions, `records_filter` along the chain, and the
tied-emit test (claims 1–11).
**Demo:** the tied emit, built in both insertion orders, with the four readers' answers
for r1 and r2 at *t1*, *m* and *t2* printed side by side and checked equal.
**Contracts:** `build_history_asof_join`, `build_tracked_carry_sql`,
`build_versioned_intervals_sql`, `build_records_relation_sql`, row-state-events'
`_build_fold_cte`, dimensional's renamed keyword callers.
**Steps:** `source → author (1 file)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/derivations/properties.py` |
| Modify | `src/fabulexa_forge/derivations/row_state_events.py` |
| Modify | `src/fabulexa_forge/derivations/versioned_intervals.py` |
| Modify | `src/fabulexa_forge/reader/relations.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/scd.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/grains.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/populations.py` |
| Modify | `tests/derivations/test_versioned_intervals.py` |
| Modify | `tests/reader/test_relations.py` |
| Create | `tests/derivations/test_as_of_rule.py` |
| Create | `docs/sprints/as-of-rule-and-membership-locator/demos/phase_2_as_of_rule.py` |

**Tests:**
- `test_as_of_rule.py` (author step), on the doc's tied emit (§ The as-of rule, Test):
  kind with tracked *a*, *b*; r1 seeded at *c*, two non-`NULL` rows tied on *a* at
  *t1*, a `NULL`/non-`NULL` tie on *b* at *t1*, a `NULL` row on *a* at *t2*; r2
  conformant; its docstring says it is deliberately non-conformant and which checks it
  breaks. Built twice, tied rows in opposite insertion orders (a parametrized fixture).
  - Claim 1: truncated presenter at *t1* and state-at at *t1* + 1 give r1 `a` = least
    tied value.
  - Claim 2: `b` = the non-`NULL` value in state-at, truncated presenter,
    row-state-events and the SCD-2 version.
  - Claim 3: r1 `a` = `NULL` at *t2* in all four (state-at at *t2* + 1); the SCD-2
    version starting at *t2* carries `NULL`.
  - Claim 4: at *t1*, *m*, *t2*, state-at at *t* + 1 equals the truncated presenter at
    *t* on `prop__a`, `prop__b` of r1 and r2.
  - Claim 5: each SCD-2 version at a change instant equals the truncated presenter
    there; each record's last version equals state-at's end-of-tape entry point.
  - Claim 6: projection and change scope both {a, b}: row-state-events' after-image on
    each `c`/`u` equals the SCD-2 version starting at that instant.
  - Claim 7: every answer above is identical across the two insertion orders.
  - Claim 8: r2's answers equal r2's on the conformant twin (r1's ties replaced by the
    least value, the *t2* `NULL` row removed).
- `test_versioned_intervals.py` (source step):
  - Claim 9: an exact duplicate of one `history` row, and of one records row, each give
    as many rows as the emit without the duplicate, one per `(record_id, version_start)`.
  - Claim 10: `TestDiscriminatorFilter` becomes `TestRecordsFilter` over
    `records_filter`: non-empty selects only those records' versions; empty restricts
    nothing.
  - `TestAsofShape` is rewritten for the carry: no `ASOF` in the SQL, one window pass
    however many tracked properties; its values test stays.
- `test_relations.py`: the `discriminator_filter` keyword cases renamed, assertions
  unchanged.
- Claim 11: `test_scd.py`, `test_scd2_source_filter.py`, `test_scd2_renderings.py`,
  `test_grains.py` and every other dimensional, source, base, streaming and playback
  test pass with no edit in this phase (the reviewer shows `git diff` of the four
  files against phase 1's commit is empty).
- The row-state-events tests pass unedited (the extraction changes no output).

### Phase 3: Membership derivation tests on real collections

**Delivers:** the membership-events, membership-state-at and truncated-membership tests
on a conformant scaffold over `engine__queue.waiters` and a unit-capacity
`capacity__holders`, the truncated-sidecar carve-out tests on the plain slice-only
predicate, the `derivations` ledger area empty (claims 16–24), on the unchanged code.
**Demo:** the scaffold validates clean; membership events, state-at at one horizon and
the truncated membership at one *T* print for both collections.
**Contracts:** none (test-only).
**Steps:** `author (scaffold + test_membership_events) → author
(test_membership_state_at) → author (test_truncated_tape)`.

The scaffold (`tests/derivations/_fixtures.py`) replaces `membership_collection` and
`build_membership_emit`'s old-collection mapping with builders of the two real
collections (the doc's table § The membership derivations' tests): owner records rows
(an `engine__queue` with `prop__serves`, a unit-capacity listed type with the builder's
default capacity block), the member's type, creation seeds, `join_index` per owner,
member pair `member__subject__kind` / `member__subject__id`, `elem__priority` on
waiters and `elem__claim` on holders. It writes through `write_emit` only. The records
scaffold (`_build_emit` and helpers) stays as it is. Each step removes its own files'
ledger ids; the last removes the empty `derivations:` key.

**Files:**
| Action | File |
|--------|------|
| Modify | `tests/derivations/_fixtures.py` |
| Modify | `tests/derivations/test_membership_events.py` |
| Modify | `tests/derivations/test_membership_state_at.py` |
| Modify | `tests/derivations/test_truncated_tape.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/as-of-rule-and-membership-locator/demos/phase_3_membership_scaffold.py` |

**Tests:**
- Claim 16: the scaffold passes C1–C20 (`test_membership_events.py`).
- Claim 17: events over `engine__queue.waiters`: join at `joined_sim_time`, leave at
  `left_sim_time` for a closed interval, a join only for an open one, a join ordered
  before a leave at one instant.
- Claim 18: a reference field `subject` resolves to the member pair and orders by kind
  then id; a scalar field resolves to its `elem__` column.
- Claim 19: state-at over `capacity__holders` contains an interval exactly when
  `joined_sim_time` < horizon and it is open or `left_sim_time` ≥ horizon; never
  projects `left_sim_time`.
- Claim 20: the truncated membership at *T* drops intervals joined after *T*, masks a
  `left_sim_time` past *T* to `NULL`, keeps one at or before *T*.
- Claim 21: the inverted, zero-width and overlapping-duplicate variants each fail
  exactly the check their docstring names; each builder returns the stated rows on
  them, identical across two runs.
- The old `queue.tasks` second-collection case: the holders table beside the queue's
  waiters, two tables, two owners (the doc's mapping table).
- Claim 22: `test_drops_non_exempt_slice_only_and_keeps_discriminator` is rewritten
  (and renamed for what it checks): a records entry loses every `slice_only` column,
  one with an `enum_domains` entry included, and keeps every other, with
  `last_mutation_sim_time` and the tracked properties.
- Claim 23: `test_non_subtyped_kind_drops_its_slice_only_columns_too` is renamed for
  what it checks and given a unit-capacity type with the default block:
  `capacity__retiring` dropped, `capacity__allocated` kept.
- Claim 24: a records entry with no `slice_only` column and every non-records entry
  pass through unchanged (`test_other_table_entries_unchanged`, rebuilt).
- All 44 ids under `derivations:` in `tests/port_ledger.yaml` are gone, with the key.

### Phase 4: Membership tables and dictionary families from the sidecar entry

**Delivers:** every membership read in scope through `Sidecar.membership_table`;
`Documentation.table_entry` behind the dictionary's family and kind;
`records_kind_from_table` removed (claims 12–15).
**Demo:** the absent-pair error from each membership builder and the relation; the
family and kind the dictionary reads for a records, a membership and the `history`
table; a sha256 digest of each README and manifest rendered over the recipe fixture
(dimensional and source exports with a junction over
`membership__engine__queue__waiters`). The demo resolves `tests/` from the current
directory, so the reviewer runs it from the worktree and from the main checkout
(`/home/leo/projects/fabulexa_forge`, baseline code) and compares digests (Claim 15).
**Contracts:** `build_membership_relation_sql`, `Documentation.table_entry`, the
dictionary's lookups, the four membership derivation builders, `records_kind_from_table`
removed.
**Steps:** `source → author (derivation and relation locator tests) → author (entry and
dictionary tests)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/derivations/membership_events.py` |
| Modify | `src/fabulexa_forge/derivations/membership_state_at.py` |
| Modify | `src/fabulexa_forge/derivations/truncated_tape.py` |
| Modify | `src/fabulexa_forge/reader/relations.py` |
| Modify | `src/fabulexa_forge/reader/documentation.py` |
| Modify | `src/fabulexa_forge/reader/records_columns.py` |
| Modify | `src/fabulexa_forge/reader/__init__.py` |
| Modify | `src/fabulexa_forge/exporters/companion/dictionary.py` |
| Modify | `tests/derivations/test_membership_events.py` |
| Modify | `tests/derivations/test_membership_state_at.py` |
| Modify | `tests/derivations/test_truncated_tape.py` |
| Modify | `tests/reader/test_relations.py` |
| Modify | `tests/reader/test_documentation.py` |
| Modify | `tests/exporters/companion/test_readme.py` |
| Modify | `tests/exporters/companion/test_manifest.py` |
| Create | `docs/sprints/as-of-rule-and-membership-locator/demos/phase_4_entry_locator.py` |

**Tests:**
- Claim 12: the phase 3 tests over `capacity__holders` (a property containing `__`)
  and `engine__queue.waiters` (an engine-kind owner) pass unedited for the three
  derivation builders and the resolver; `test_relations.py` gains the relation over
  both tables, returning their rows.
- Claim 13: each of `resolve_membership_columns`, `build_membership_events_sql`,
  `build_membership_state_at_sql`, `build_truncated_membership_sql` and
  `build_membership_relation_sql` raises `TableNotFoundError` naming the
  `(owner, property)` pair for an absent pair (existing absent-table tests, such as
  `test_raises_table_not_found_when_absent` and
  `test_membership_relation_missing_table_raises`, take the locator's message).
- Claim 14: `Documentation.table_entry` returns the declared entry for a records, a
  membership and the `history` table, and raises `TableNotFoundError` for an
  undeclared name (`test_documentation.py`).
- Claim 15: the membership `record_id` rewrite applies to a junction column over
  `membership__engine__queue__waiters`; the history and records rewrites apply as
  before (existing `test_structural_identity_strings_rewritten_for_export` unedited);
  enum options resolve through `record_kind` (existing closed-domain manifest test
  unedited); the demo's digests match across the two checkouts.
- Every companion, CLI `readme_overlay` and reader test passes.

## What Doesn't Change

- `Sidecar.membership_table`, `Sidecar.table`, `membership_tables`: unchanged; they
  gain callers only.
- Records-table names stay composed (`f"records__{kind}"`): the contract permits
  composing; only parsing goes, and only the dictionary parsed one.
- The membership derivations' output columns: no `join_index` (Decision 8).
- The version spine (`_build_boundaries_cte`, `_build_versioned_cte`): unchanged.
- Row-state-events' events and column order; the carry is extracted, not altered.
- Conformance's own name check (the one composition left in scope).
- Streaming routing, init and engine; playback selection; the corrupter manifest
  locator grammar: their ports'.
- `write_emit`, the records scaffold `_build_emit`, and the source event log's `LAG` /
  JSON stage.
- No config grammar, notice code, error class or output schema.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/derivations/properties.py` | Tie order in `build_history_asof_join`; new `build_tracked_carry_sql` |
| `src/fabulexa_forge/derivations/row_state_events.py` | `_build_fold_cte` composes the shared carry |
| `src/fabulexa_forge/derivations/versioned_intervals.py` | Versions read through the carry; `_build_prop_asof_join` deleted; `records_filter` |
| `src/fabulexa_forge/derivations/membership_events.py` | Table through `Sidecar.membership_table` |
| `src/fabulexa_forge/derivations/membership_state_at.py` | Table through `Sidecar.membership_table` |
| `src/fabulexa_forge/derivations/truncated_tape.py` | Truncated membership table through `Sidecar.membership_table` |
| `src/fabulexa_forge/reader/relations.py` | `records_filter`; membership relation through the locator |
| `src/fabulexa_forge/reader/documentation.py` | `Documentation.table_entry` |
| `src/fabulexa_forge/reader/records_columns.py` | `records_kind_from_table` deleted |
| `src/fabulexa_forge/reader/__init__.py` | Its export dropped |
| `src/fabulexa_forge/exporters/companion/dictionary.py` | Family and kind from the entry; prefix tests gone |
| `src/fabulexa_forge/exporters/dimensional/scd.py`, `grains.py`, `populations.py` | `records_filter` keyword and names |
| `tests/derivations/test_versioned_intervals.py` | Conformant emits (P1); carry shape, claims 9–10, rename (P2) |
| `tests/exporters/dimensional/test_scd.py`, `test_scd2_source_filter.py`, `test_scd2_renderings.py` | Conformant emits (P1) |
| `tests/derivations/test_as_of_rule.py` | New: the tied emit, claims 1–8 |
| `tests/reader/test_relations.py` | Rename (P2); locator cases (P4) |
| `tests/derivations/_fixtures.py` | Membership scaffold over the real collections |
| `tests/derivations/test_membership_events.py`, `test_membership_state_at.py`, `test_truncated_tape.py` | Rebuilt (P3); locator errors (P4) |
| `tests/reader/test_documentation.py` | `table_entry` |
| `tests/exporters/companion/test_readme.py`, `test_manifest.py` | Junction over the waiters table; entry-read cases |
| `tests/port_ledger.yaml` | `derivations` area removed |
| `docs/sprints/as-of-rule-and-membership-locator/demos/phase_{1..4}_*.py` | Phase demos |
