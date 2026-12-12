# Sprint: defects-visible-1 — `duplicate_rows`, a total row order, and clean identity

## Purpose

A corrupted bundle carrying `duplicate_rows` exports in every mode with one output row
per bundle row of its grain: base no longer crashes, dimensional no longer multiplies
rows, and a drip of a marked bundle delivers instead of refusing. Clean exports gain a
total row order and a byte-identity test that every later S5 sprint keeps green.

A student exporting a duplicated bundle sees exactly the copies the corrupter made: two
grain rows for a duplicated anchor, none extra for a duplicated target, each copy's own
reference.

Design: `docs/architecture/pending/defects-visible-in-every-mode.md` ("the doc"),
§ Mechanism 4, § Drips over a corrupted bundle, Decisions 14 and 20. The cut:
`docs/sprints/defects-visible-in-every-mode-cut.md` (sprint 1 of 5). Do not duplicate
the doc's prose; cite it.

## Scope

**Capabilities touched:**
- dimensional: total grain row order (history-point, membership, records); reference
  path per anchor records row; membership edge per row key; lookup least value
- base: the series-less fill's minimal form (one value per record)
- incremental: the marked-bundle `window-key-duplicate` fallback (dimensional drips and
  tier-2 dimensional shapes)
- verification: the clean-identity golden test and the published-world identity kit

**Not included:** orphan keys (sprint 2); the shared edge render, `resolved_index` /
`resolved_exists`, identity relations one per `record_id` and the guard-as-notice
(sprint 3); ties and `tie_ordinal` (sprint 4); records-cell snapshots, reconciliation
and removal of base's fill (sprint 5).

## Breaking Changes

- `build_reference_path_sql` gains `sidecar` (first) and a required keyword
  `per_anchor_row`. Every caller (fk, lookup, the point-in-time FK, three tests)
  changes in Phase 3.
- `check_window_key_unique` is replaced by `resolve_upsert_delivery` (Phase 4). Its
  only callers are the dimensional engine and `test_windowing.py`.
- Dimensional output order: a history-point table orders by `(record_id, sim_time,
  value)`; a membership table by `(record_id, join_index, …)`; a records table by
  `(record_id, row_ordinal)`. On a clean emit only history-point output changes, and
  only where today's order was not deterministic.
- Corrupted-bundle output (by design): dimensional row counts on duplicated bundles,
  base's tape's-end export of a duplicated census-less bundle (was a crash), and a
  marked drip's snapshot delivery with a notice (was a refusal).

No config key, `init` proposal or clean output value changes.

## Success Criteria

- [ ] Two runs of a dimensional export are byte-identical, on a synthetic emit whose
  history rows tie on `record_id` (mutant killed) and on nhs (two real runs under
  `gate --exclusive`, compared byte for byte).
- [ ] `tests/integration/test_clean_identity.py` passes on the final tree with its
  goldens unedited since Phase 2.
- [ ] The published-world baseline is captured twice with identical digests, and the
  sprint-end compare matches it for all nine worlds; every export peaks under 4 GiB with
  THP recorded.
- [ ] Claims 20 (minimal), 21 (`record_id` part), 24 (duplicated record), 26 and
  Claim 2's `window-key-duplicate` part each have a deciding test that kills a mutant.
- [ ] None of the probe's 47 failing tests is touched (they are sprints 4 and 5's).
- [ ] Sprint-end `gate make check` green on the final committed tree.

## Operating rules for every phase (put these in every agent prompt)

- Read `~/.claude/handoffs/forge-control/RULES.md` § Safety, § Evidence and § Known
  traps.
- The orchestrator's phase-end gate is `state.yaml`'s `gates.tests`: the union of this
  sprint's area suites (about 10 min), so every phase is held to every area the sprint
  touches; Phase 3 adds `make check` (`phases.3.extra_gates`). Each phase's **Gate**
  line below is what its implementer runs while working.
- Area suites run shuffled: never `-p no:randomly`. Name the suites and their minutes
  in the phase note. A phase that adds or renames a test file also runs
  `uv run pytest tests/test_version_literal_hygiene.py`.
- Heavy runs (`make check`, multi-directory pytest over 3 min) go through
  `~/.claude/handoffs/control2/gate <command>`. Real-emit runs use
  `~/.claude/handoffs/control2/gate --exclusive <command>`, one at a time, under
  `/usr/bin/time -v`, with `cat /sys/kernel/mm/transparent_hugepage/enabled` recorded
  beside every peak. Emits come only from `~/.cache/forge-control/emits/4a284c048/`.
  Never `flock` the lock files; never call the plain gate inside `--exclusive`.
- A background gate reports make's or pytest's own exit code; read pytest's summary
  line before any commit. Single scripts run under `timeout 300`; a longer bound needs
  its reason in `~/.claude/handoffs/forge-control/status/<session>.md` first.
- A check that reads a real emit first passes on a synthetic emit of the same shape,
  with a mutant killed by an assertion.
- A mutant check edits a copy, or restores the file and proves it with `cmp`.
- Parallel agents get disjoint file lists. Kill by PID, never `pkill -f`. rm only a
  literal path or `"${VAR:?}"` set in the same command, never chained.
- Never a bare base-format version literal in a test or source file; compare with
  `SUPPORTED_BASE_FORMAT_VERSION`.
- Do not edit any of the probe's 47 failing tests (the cut lists them).
- **Phase review.** The reviewer lists every file of the phase diff it read and, for
  each claim of the phase, cites the deciding test by file and line. An approval
  without both is re-run, not counted.
- **For-fold notes.** Each phase that changes what an author writes or a consumer
  reads writes `~/.claude/handoffs/s5-design/for-fold/sprint-1.md` (rewrite, one
  section per phase): the change, the rule, and the doc section it folds into.

## Claims → deciding tests

| Claim (doc) | Part in this sprint | Phase | Deciding test |
|---|---|---|---|
| Control ruling: total row order | dimensional history-point and membership grains total on any bundle; nhs run-to-run identical | 1 | `tests/exporters/dimensional/test_grain_order.py`; Phase 2's double capture (nhs dimensional) |
| 1 | the clean-identity test over the spanning fixture and its rejoin variant, every mode | 2 | `tests/integration/test_clean_identity.py` |
| 2 | no `window-key-duplicate` on Claim 1's inputs | 2, 4 | `test_clean_identity.py` (notice sequences); `tests/exporters/dimensional/test_window_key_fallback.py` |
| 20 | base exports a duplicated census-less bundle and a `schema_drift`-renamed tracked column at the tape's end, one row per records row | 3 | `tests/exporters/base/test_duplicate_rows.py` |
| 21 | one extra row per duplicated anchor; none per duplicated target; least lookup value over conflicting copies; each copy's own reference under `record_id` (duplicate then dangle) | 3 | `tests/exporters/dimensional/test_duplicate_rows.py`; `tests/derivations/test_reference_resolution.py` |
| 26 | `via: membership` FK one fact row per membership row key on a duplicated membership row; least member id over disagreeing copies; clean rejoin fan-out unchanged | 3 | `tests/exporters/dimensional/test_duplicate_rows.py`; `test_reference_resolution.py` |
| 24 | a drip of a marked bundle with a duplicated record: snapshot delivery, one notice per affected window, final state equals the one-shot; unmarked still refuses | 4 | `tests/exporters/dimensional/test_window_key_fallback.py` |
| 22 | each test above kills a mutant restoring today's behaviour | 1–4 | the phase notes name each mutant and its failing assertion |

## Contracts

### Phase 1 — grain order (`exporters/dimensional/grains.py`)

`build_history_point_sql` and `build_membership_sql` keep their signatures. Their
`ORDER BY` becomes total on any bundle, so two rows that tie on every sort key render
identical output rows:

- history-point: `"_grain"."record_id", "_grain"."sim_time"`, then the value in the
  doc's tie order (`CAST(value AS VARCHAR)` descending, NULLS FIRST). On a conformant
  emit `(record_id, sim_time)` is unique within the grain's one property.
- membership: `"_grain"."record_id", "_grain"."join_index"`, then every remaining
  membership column of the grain relation in sidecar order, ascending, NULLS FIRST
  (copies of a repeated key can differ after a later operation).

The records grain's order changes in Phase 3. History-interval and SCD-2 ties are
sprint 4's (`tie_ordinal`).

### Phase 2 — clean identity (tests and an out-of-repo kit; no `src/` change)

`tests/_support/spanning.py` gains:

```python
def write_spanning_rejoin(dest: Path) -> None:
    """The spanning fixture with one clean rejoin: courier r01's
    `capacity__holders` holds order o01 in two rows (join_index 1, leaving at 60;
    join_index 2, rejoining at 70), so a `via: membership` FK over r01 fans out by
    one row, as it does today on a conformant emit (contract § Join order). Every
    other row is `write_spanning(dest, None)`'s. Passes C1-C20 and keeps the
    contract's § history statements (no tie, nothing past slice_at).

    Args:
        dest: The emit directory to write (`run.duckdb` + `base.json`).
    """
```

`tests/integration/test_clean_identity.py` runs every case below on each input
(`write_spanning(dest, None)`, `write_spanning_rejoin(dest)`) through the CLI's own
functions or the playback library, and compares each input's record against
`tests/integration/golden/clean_identity/<input>.json` with
`_support.golden.assert_matches_golden`. A case records its exit code, its notice lines
(the work root replaced by `<work>`), and each output file's SHA-256; a playback case
records the SHA-256 of its events rendered one JSON line each. Cases:

- source, dimensional and streaming: each mode's `init` proposal, exported back;
  streaming in JSONL and in Debezium;
- base at the tape's end and at `slice_at: 50`;
- one incremental drip to completion per mode (source, base, dimensional) over at
  least two windows;
- playback tier 1 (whole-tape events and `snapshot` at 50 and at the tape's end) and
  tier 2 (a source and a dimensional shape at one window).

Goldens are captured once, on Phase 1's committed tree, and never edited after Phase 2
in any S5 sprint.

**Published-world identity kit** at `~/.claude/handoffs/s5-design/clean-identity/`
(outside the repo; it reads machine-local emits):

- `clean_identity.py capture|compare --emit-root R --world W --config C --out DIR`:
  exports one example config of one world (`docs/examples/<W>/<C>`; source,
  dimensional and base via `export --fmt csv`, a stream config via
  `stream --fmt jsonl --sink file --fast`), writes or compares
  `baseline/<W>-<stem>.json` (exit code, notice lines, per-file SHA-256), and prints
  one line with the peak RSS and the THP setting. `compare` exits 1 on any difference.
- `run_all.sh capture|compare`: every (world, config) of the nine worlds in
  `~/.cache/forge-control/emits/4a284c048/`, skipping `corrupt.yaml`, `demo.yaml`,
  `labels.yaml` and `expected-empty.yaml`; each invocation is its own
  `gate --exclusive timeout 300 …`, so no single run exceeds the bound.
- `selftest.sh`: on a synthetic emit and a small config, `capture` then `compare`
  passes; one flipped byte in one output makes `compare` exit 1 (the mutant: a
  comparator that ignores content).
- `COMMANDS.md`: each command, its expected result and bound.

### Phase 3 — duplicates

```python
# derivations/row_state_events.py
def build_records_row_ordinal_sql(
    sidecar: Sidecar,
    fork_path: str,
    kind: str,
    records_filter: Mapping[str, str | list[str]],
) -> str:
    """Every records row of `kind`, carrying the fold spine's row ordinal.

    The ordinal is the one `_build_rows_cte` numbers: 1 on a row whose
    record_id is unique on the branch; on the rows of a repeated record_id,
    row_number() over their full content in sidecar column order, ascending,
    NULLS FIRST. It is numbered over every row of the kind on `fork_path`
    before `records_filter` narrows, so a filter never renumbers a copy. Both
    builders render the numbering through one private helper, and
    `_build_rows_cte`'s SQL text is unchanged (the fold SQL goldens stay
    unedited). Narrowing follows `build_records_relation_sql`'s semantics,
    including a marked bundle's absent filter key matching no row. Reads
    `records__<kind>` by name, so a truncated-tape shadow substitutes into it.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        kind: The records kind.
        records_filter: The records-row restriction; empty applies none.

    Returns:
        A SELECT of every records__<kind> column in sidecar order, then
        ROW_ORDINAL_COLUMN. No ORDER BY.

    Raises:
        TableNotFoundError: records__<kind> is absent.
        ExportError: As build_records_relation_sql for a filter key.
    """


# derivations/reference_resolution.py
def build_reference_path_sql(
    sidecar: Sidecar,
    fork_path: str,
    anchor_kind: str,
    hops: Sequence[ReferenceHop],
    terminal_projection: str,
    *,
    per_anchor_row: bool,
) -> str:
    """The reference-path relation: one row per anchor records row, or per record_id.

    The doc's § Interface Contracts › build_reference_path_sql, without
    `resolved_index` / `resolved_exists` (sprint 3). Every hop's target kind
    is read one row per record_id: the copy whose next-hop reference cell
    (for an any-kind next hop, its kind cell then its id cell) or, on the last
    hop, whose terminal value is least in VARCHAR order, NULLS LAST, so a NULL
    is read only when every copy is NULL. With `per_anchor_row` the anchor is
    `build_records_row_ordinal_sql(sidecar, fork_path, anchor_kind, {})`, one
    row per records row, and each row's first hop reads that row's own cells;
    without it the anchor is read one row per record_id by the same least rule.
    A `record_id` terminal is the id the last reference column names on the
    row that holds it, whether or not a target row exists. A zero-hop path
    projects the anchor row's own terminal (per row, or least per record_id).
    On a bundle with no repeated record_id the relation equals today's.

    Args:
        sidecar: The open emit's sidecar (the anchor's content columns).
        fork_path: The sole branch.
        anchor_kind: The kind the chain starts from.
        hops: The resolved hops; empty for the zero-hop case.
        terminal_projection: 'record_id' (fk) or 'prop__<property>' (lookup).
        per_anchor_row: True on a records grain over `anchor_kind` (the caller
            joins on `(record_id, row_ordinal)`); False elsewhere (on
            `record_id`).

    Returns:
        A SELECT of (record_id[, row_ordinal], resolved); `row_ordinal` only
        under `per_anchor_row`. No ORDER BY.

    Raises:
        ExportError: `terminal_projection` is neither 'record_id' nor
            'prop__<p>'.
    """


def build_membership_edge_sql(
    fork_path: str,
    membership: TableSpec,
    member_field: str,
    member_kind: str,
    where_predicate: Mapping[str, str | list[str]],
) -> str:
    """The membership-edge relation: one row per membership row key (owner, join_index).

    The doc's § Interface Contracts › build_membership_edge_sql, verbatim:
    narrowed to `member__<f>__kind` = `member_kind` and `where_predicate`,
    one row per `(record_id, join_index)` that passes, the least member id in
    VARCHAR order among that key's passing copies. Signature unchanged; the
    projection adds the row key's `join_index` (Sprint decision 6).

    Returns:
        A SELECT of (record_id, join_index, resolved). No ORDER BY.

    Raises:
        ExportError: `member__<f>__id` or a predicate column is absent, or a
            predicate column's type is not renderable (unchanged).
    """
```

- **Records grain** (`grains.py` `build_records_sql`, signature unchanged): its grain
  relation is `build_records_row_ordinal_sql(sidecar, fork_path, kind, filter)`; every
  reference-path FK, lookup and point-in-time member path on it passes
  `per_anchor_row=True` and joins on `(record_id, row_ordinal)`; its `ORDER BY` is
  `(record_id, row_ordinal)`, then each `via: membership` FK edge's `join_index` in
  column order (`fk.membership_edge_order_keys`), so a fan-out reads in the
  membership's join order and the order is total with any number of fan-out FKs;
  `row_ordinal` and `join_index` are never output columns. History and
  membership grains pass `per_anchor_row=False`.
- **Base** (`exporters/base/renders.py`): the marked-bundle series-less fill reads one
  value per record, `MIN(CAST(cell AS VARCHAR))` over the record's rows (the least
  non-NULL, the tie rule), so no correlated subquery answers with two rows. Every other
  base expression is unchanged. Sprint 5 removes the fill.

### Phase 4 — the drip's marked-bundle fallback

```python
# exporters/dimensional/windowing.py
def resolve_upsert_delivery(
    emit: Emit,
    table_decl: TableDecl,
    end_sql: str,
    window: Window,
    notice_sink: NoticeSink,
) -> Literal["upsert", "snapshot"]:
    """WindowKeyDuplicate, with the marked-bundle fallback (doc Decision 20).

    Counts the key values occurring more than once in the end-horizon relation
    (NULL equals NULL, as the writer's IS NOT DISTINCT FROM delete), as
    `check_window_key_unique` did. None: 'upsert'. Some, on an unmarked bundle
    (`emit.sidecar.forge_corruption` empty): raises today's ExportError,
    unchanged. Some, on a marked bundle: delivers one `window-key-duplicate`
    notice naming the window (its half-open sim-time bounds), the table and the
    count, and returns 'snapshot' so this window replaces the table with
    state(h); the next window classifies afresh.

    Args:
        emit: The open physical emit.
        table_decl: The output table declaration (its key).
        end_sql: The end-horizon compiled, wrapped query.
        window: The window being compiled.
        notice_sink: The compile's notice sink.

    Returns:
        The delivery this window uses for the table.

    Raises:
        ExportError: The key repeats and the bundle is unmarked.
    """
```

- The engine's windowed compile calls it for every `upsert` table; a `snapshot` answer
  appends the end spec with `write_mode='replace'`, as a `snapshot`-class table does.
  `check_window_key_unique` is removed.
- `notices.py` gains the code constant `WINDOW_KEY_DUPLICATE = "window-key-duplicate"`;
  the message is the doc's § Notices text with `window <i>` rendered as the window's
  bounds `[<start_ns>, <end_ns>)`.
- Tier-2 dimensional shapes inherit it through the shared compile; their docstrings that
  name WindowKeyDuplicate as a refusal say "on an unmarked bundle".

## Phases

### Phase 1: Total grain order

**Delivers:** history-point and membership grains with a total `ORDER BY`; nhs
dimensional's run-to-run row order fixed.
**Demo:** a synthetic emit whose history rows for one record are inserted in reverse
`sim_time` order; two dimensional exports byte-identical and ordered by `sim_time`.
**Contracts:** Phase 1 above.
**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/dimensional/grains.py` |
| Create | `tests/exporters/dimensional/test_grain_order.py` |
| Create | `docs/sprints/defects-visible-1/demos/phase_1_grain_order.py` |

**Tests:**
- A history-point table over a record with five history rows written in descending
  `sim_time` order renders them ascending; mutant: `ORDER BY record_id` alone fails it
  (prove with threads > 1 and rows inserted out of order).
- A history-point table over a duplicated history row with different values at one
  instant (a hand-built tie) renders them NULL first, then values descending; equal
  rows are adjacent.
- A membership table over a repeated `(record_id, join_index)` whose copies differ on
  the member id renders them in member-id order; mutant: `(record_id, join_index)`
  alone.
- Two exports of the same emit are byte-identical (CSV).
- Existing: `tests/exporters/dimensional`, `tests/recipes` (expectations whose row order
  was undefined may be re-sorted only when they assert a history-point or membership
  table; each such edit is named in the phase note).

**Gate:** `uv run pytest tests/exporters/dimensional tests/recipes tests/incremental
tests/playback` through the plain gate, shuffled (about 7 min);
`tests/test_version_literal_hygiene.py`.

### Phase 2: Clean identity

**Delivers:** the committed clean-identity golden test; the rejoin variant; the
published-world kit, its self-test, and the baseline captured twice.
**Demo:** runs the clean-identity cases on both inputs and prints, per case, its exit
code, notice count and whether it matches the golden; prints the kit's baseline summary
(worlds, configs, peaks, THP).
**Contracts:** Phase 2 above.
**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Modify | `tests/_support/spanning.py` |
| Create | `tests/integration/test_clean_identity.py` |
| Create | `tests/integration/golden/clean_identity/spanning.json` |
| Create | `tests/integration/golden/clean_identity/spanning-rejoin.json` |
| Create | `docs/sprints/defects-visible-1/demos/phase_2_clean_identity.py` |

**Tests:**
- Every case of both inputs matches its golden; a regeneration run fails by design
  (`_support.golden`).
- The rejoin variant passes C1–C20 (`validate`) and its `via: membership` FK fans r01's
  fact row out by one, as on today's code.
- Mutant: a dimensional history-point order reverted to `record_id` alone, or any
  one-byte change to a source output, fails the test (proved once, recorded in the
  note).
- Kit: `selftest.sh` passes and its flipped-byte mutant fails `compare`.
- Real: `run_all.sh capture` twice (two baselines); the two are identical in every
  digest and notice line. That pair is the brief's two nhs dimensional runs compared
  byte for byte, and the same for every other published export. Peaks and THP recorded
  per export; every peak under 4 GiB.

**Gate:** `uv run pytest tests/integration tests/_support` shuffled (about 3 min);
`tests/test_version_literal_hygiene.py`. No `make check`: the phase adds a fixture
function and tests and changes no `src/` and no existing fixture (sprint decision 4).

### Phase 3: `duplicate_rows` in dimensional and base

**Delivers:** reference path per anchor records row; hop targets and other anchors one
per `record_id`; membership edge per row key; records grain with `row_ordinal`; base's
fill one value per record.
**Demo:** corrupts the spanning fixture with `duplicate_rows` (an `order`, a `customer`
with a conflicting `segment`, a capacity membership row), then `duplicate_rows`
followed by `dangle_reference` on one order copy; exports dimensional (`init` proposal
plus a `customer` lookup) and base; prints each table's rows per grain row and the
dangled copy's FK beside its sibling's.
**Contracts:** Phase 3 above.
**Steps:** `source → author (1 group, 3 files)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/derivations/row_state_events.py` |
| Modify | `src/fabulexa_forge/derivations/reference_resolution.py` |
| Modify | `src/fabulexa_forge/derivations/__init__.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/grains.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/fk.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/lookup.py` |
| Modify | `src/fabulexa_forge/exporters/base/renders.py` |
| Modify | `src/fabulexa_forge/reader/relations.py` (extracts `records_filter_conditions`, shared with the row-ordinal relation; no behavior change) |
| Modify | `tests/derivations/test_reference_resolution.py` |
| Create | `tests/exporters/dimensional/test_duplicate_rows.py` |
| Create | `tests/exporters/base/test_duplicate_rows.py` |
| Create | `docs/sprints/defects-visible-1/demos/phase_3_duplicate_rows.py` |

**Tests** (each names its mutant):
- `test_reference_resolution.py` (source step migrates its three existing calls; author
  step adds): per-anchor-row relation one row per records row with each copy's own
  first-hop id; per-record_id relation one row per `record_id` with the least next-hop
  id; a duplicated hop target adds no row; lookup terminal least over conflicting
  copies; zero-hop per row and per record_id; membership edge one row per
  `(owner, join_index)`, least member id among copies passing `where`, an owner holding
  one member in two rows still two rows.
- `tests/exporters/dimensional/test_duplicate_rows.py`: a duplicated `order` adds
  exactly one row to `fact_order` (today 8 for one duplicate; mutant: anchor read
  without `row_ordinal`); a duplicated `customer` adds no `fact_order` row and is a
  duplicate dimension member in `dim_customer`; a lookup of `segment` over a conflicting
  `customer` duplicate renders the least value; `duplicate_rows` then
  `dangle_reference` on one copy renders that copy's FK as the sentinel and its
  sibling's as the clean id under a `record_id` surface; a duplicated membership row
  adds no row to a `via: membership` fact, while the rejoin variant's fan-out is
  unchanged; a history-point table over a duplicated anchor has no extra row; a clean
  fan-out written in descending `join_index` order renders in join order on a
  4-thread connection (mutant: `ORDER BY (record_id, row_ordinal)` alone).
- `tests/exporters/base/test_duplicate_rows.py`: base at the tape's end exports a
  marked census-less bundle with a duplicated record (two rows, no error; mutant: the
  correlated subquery); likewise with a tracked column renamed by `schema_drift`; a
  conflicting copy's fill renders the least value on both rows.
- Existing: everything under the gate below, with `tests/integration/test_clean_identity.py`
  unedited.

**Gate:** during the steps, `uv run pytest tests/derivations tests/exporters/dimensional
tests/exporters/base tests/integration` shuffled (about 5 min); at phase end
`~/.claude/handoffs/control2/gate make check` (about 27 min; derivations are a shared
surface); `tests/test_version_literal_hygiene.py`.

### Phase 4: The drip's marked-bundle fallback

**Delivers:** `resolve_upsert_delivery`; the `window-key-duplicate` notice; marked
drips of duplicated bundles complete and equal the one-shot.
**Demo:** a marked spanning bundle with a duplicated `order`, dripped in dimensional
with an upsert-keyed records table over at least two windows: prints each window's
deliveries and notices, then compares the drained warehouse with the one-shot export;
then shows the same drip refusing on the bundle with its marker stripped.
**Contracts:** Phase 4 above.
**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/dimensional/windowing.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/engine.py` |
| Modify | `src/fabulexa_forge/notices.py` |
| Modify | `src/fabulexa_forge/playback/shaped.py` |
| Modify | `tests/exporters/dimensional/test_windowing.py` |
| Create | `tests/exporters/dimensional/test_window_key_fallback.py` |
| Create | `docs/sprints/defects-visible-1/demos/phase_4_window_key_fallback.py` |

**Tests:**
- A marked bundle with a duplicated record: each window whose end state repeats the key
  delivers the table as `replace` with exactly one `window-key-duplicate` notice naming
  the table, the window and the count; later windows return to `upsert`; the drained
  DuckDB warehouse equals the one-shot export (mutant: the refusal kept).
- The same bundle unmarked: `ExportError` with today's message (mutant: the fallback on
  every bundle).
- A clean drip of the spanning fixture draws no `window-key-duplicate` notice (Claim 2's
  part; also held by the clean-identity goldens).
- A tier-2 dimensional shape over the marked bundle delivers the notice through
  `window()`.
- `test_windowing.py`: its three `check_window_key_unique` uses migrate to
  `resolve_upsert_delivery` with intent kept.

**Gate:** `uv run pytest tests/exporters/dimensional tests/incremental tests/playback
tests/test_notices.py tests/integration` through the plain gate, shuffled (about 6 min);
`tests/test_version_literal_hygiene.py`.

### Sprint end

`~/.claude/handoffs/control2/gate make check` on the final committed tree; the kit's
`run_all.sh compare` (each invocation `gate --exclusive`), every world matching the
baseline, peaks and THP recorded; the for-fold note complete; the delivery check maps
each claim above to its test or lists a gap.

## Sprint decisions

1. **The row ordinal is the fold spine's, made public, not a new numbering.** The doc
   keys the per-row path by "the fold spine's numbering"; one helper renders it for the
   fold, the path and the records grain, so sprint 5's SCD-2 join on
   `(record_id, row_ordinal)` agrees by construction. Lost: `copy_rank` (one more sort
   per join, the doc's Decision 14); a second numbering in dimensional (two rules that
   must agree). Would change the call: a contract field that numbers records rows.
2. **`build_reference_path_sql` takes `sidecar`.** The per-row anchor numbers rows over
   their full content, which needs the column list; the doc's contract omits it. Lost:
   ordering by the whole row without naming columns (it would not equal the fold's
   numbering). Pending-doc fix recorded.
3. **The `window-key-duplicate` notice names the window by its bounds.** The compile
   has no window index; the bounds are what a student can match to the drip's output.
   Lost: threading an index from the driver through every compile for one message.
4. **Phase 2 gates on its own suites, not `make check`.** It adds a fixture function
   and tests and changes no `src/` and no existing fixture; Phase 3's `make check`
   follows on a tree that includes it. Would change the call: an edit to an existing
   fixture or to `sidecar_builder.py`.
5. **The clean-identity goldens are digests plus notice lines, not full outputs.** A
   mismatch names the case and file; the outputs regenerate from the fixture in
   seconds. Lost: committed outputs (hundreds of KB per S5 sprint to review).
6. **A records grain's fan-out reads in the membership's join order.** A
   `via: membership` FK (no `as_of`) joins the edge one row per `(owner, join_index)`,
   so `(record_id, row_ordinal)` ties across an owner's rows; the edge projects
   `join_index` and the grain orders by each edge's, in column order — total with any
   number of fan-out FKs (within one grain row each edge-row combination differs on
   them), and the order a student can read off the membership. Lost: the resolved
   member id (a rejoin's two rows tie, identical output but no meaning); every output
   column (total in effect, teaches nothing). The clean-identity goldens are byte-
   identical under it. Pending-doc fix: the edge's projection gains `join_index`.
   Would change the call: an edge relation that collapses an owner's rows, or a
   contract field that orders membership rows other than `join_index`.

## What Doesn't Change

- Source, streaming and playback tier-1 code: no edit (their duplicate behaviour is
  already one row or event per copy; the doc § Mechanism 4).
- `exporters/election.py`, `derivations/record_index.py`,
  `derivations/presentation_key.py` and every elected-key guard: identity relations
  move to one row per `record_id` in sprint 3.
- `build_versioned_intervals_sql`, `build_tracked_carry_sql`, the row-state-events fold
  text and the fold SQL goldens (`tests/derivations/golden`).
- Base's fill stays (minimal form); removing it is sprint 5's.
- The dimensional destination-population closure, the fk-into-omitted-table omission on
  a marked bundle, and every refusal other than WindowKeyDuplicate on a marked bundle.
- The probe's 47 failing tests (the cut's table): not edited in this sprint.
- `contract/`, the config grammar and `init` proposals.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/exporters/dimensional/grains.py` | Total ORDER BY for history-point and membership (P1); records grain over the row-ordinal relation, per-row joins and `(record_id, row_ordinal)` order (P3) |
| `src/fabulexa_forge/derivations/row_state_events.py` | `build_records_row_ordinal_sql`; one numbering helper shared with `_build_rows_cte` (text unchanged) |
| `src/fabulexa_forge/derivations/reference_resolution.py` | `build_reference_path_sql` per anchor row / per record_id with least-copy reads; membership edge per `(owner, join_index)` |
| `src/fabulexa_forge/derivations/__init__.py` | Export `build_records_row_ordinal_sql` |
| `src/fabulexa_forge/exporters/dimensional/fk.py` | Pass `sidecar` and `per_anchor_row`; join on `(record_id, row_ordinal)` on a records grain |
| `src/fabulexa_forge/exporters/dimensional/lookup.py` | Same as fk |
| `src/fabulexa_forge/exporters/base/renders.py` | Series-less fill: one value per record |
| `src/fabulexa_forge/exporters/dimensional/windowing.py` | `resolve_upsert_delivery` replaces `check_window_key_unique` |
| `src/fabulexa_forge/exporters/dimensional/engine.py` | Snapshot delivery on a marked duplicate key |
| `src/fabulexa_forge/notices.py` | `WINDOW_KEY_DUPLICATE` code |
| `src/fabulexa_forge/playback/shaped.py` | Docstrings: the refusal is unmarked-only |
| `tests/_support/spanning.py` | `write_spanning_rejoin` |
| `tests/integration/test_clean_identity.py` + `golden/clean_identity/*.json` | Claim 1's golden test |
| `tests/exporters/dimensional/test_grain_order.py` | Total order |
| `tests/derivations/test_reference_resolution.py` | Migrated calls; per-row and least-copy cases; membership edge key |
| `tests/exporters/dimensional/test_duplicate_rows.py` | Claims 21, 26 |
| `tests/exporters/base/test_duplicate_rows.py` | Claim 20 |
| `tests/exporters/dimensional/test_windowing.py` | Migrated to `resolve_upsert_delivery` |
| `tests/exporters/dimensional/test_window_key_fallback.py` | Claim 24 (duplicated record), Claim 2's part |
| `docs/sprints/defects-visible-1/demos/phase_{1..4}_*.py` | One demo per phase |
