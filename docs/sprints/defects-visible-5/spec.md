# Sprint: defects-visible-5 (S5 sprint 5, tape's-end authority)

## Purpose

A records cell that a corrupt run nulled or mutated, or a `history` tail it dropped,
shows in every mode that rebuilds tracked values from `history`: every snapshot at or
past `slice_at` reads each records row's own cells; every output whose consumer
materializes state from changes closes with a reconciliation where the two statements
disagree (a streaming `r` for a live row, a tier-1 `r` for every row, an SCD-2 closing
version per records row); every snapshot before `slice_at` still reads `history`.
A student who exports a corrupted bundle finds the defect in the data. A grader finds
it where the doc's visibility table says. Clean exports do not move by a byte.

Design: `docs/architecture/pending/defects-visible-in-every-mode.md` (cited as "the
doc"): § Mechanism 3 (snapshots, reconciliation, ordering, the algebra, incremental),
§ Drips over a corrupted bundle, § Interface Contracts › Derivations, Decisions 7–10,
12, 23, Claims 15–19 and the S5 parts of 2, 20 and 24. Cut:
`docs/sprints/defects-visible-in-every-mode-cut.md` (sprint 5's row, § Gates, § What
sprint 5 leaves for the real-emit check). This spec states contracts, phases and tests;
it does not repeat the doc's prose.

## Scope

**Capabilities touched:**
- derivations: state-at (both entry points) reads records cells past `slice_at`; the
  truncated presenter is the identity presentation at `T >= slice_at`; one disagreement
  relation; row-state-events `reconcile` (`r`, event class 3); versioned-intervals
  `reconcile_at` (closing version per records row); the translated-site order written
  once (scheduled vault finding)
- base: the series-less fill removed; cell sites past `slice_at`
- source: state tables at a horizon past `slice_at` read cells (cell sites)
- playback: tier-1 `r` for every records row; `snapshot(T >= slice_at)` reads cells;
  the algebra's ⊕ for `r` and its new condition
- streaming: whole-tape `r` for live records rows, ordinary `seq`, both formats
- dimensional: SCD-2 closing versions per records row; drip windows past `slice_at`
- incremental: windows past `slice_at` read cells and carry closing versions; earlier
  windows reconcile nothing
- the real-emit kit (out of repo) and Decision 12's peaks

**Not included:** the real-emit check itself (control's, Claim 23); the canonical-doc
fold (follows this sprint; notes in `~/.claude/handoffs/s5-design/for-fold/sprint-5.md`);
the security-logs dimensional peak (control: the §5 performance round; reported only);
any config key or `init` proposal.

## Breaking Changes

Internal signatures only. No author-facing key, no published field, no clean output
changes (Claim 1, the unedited clean-identity goldens and the published compare prove
it at every phase end).

- `build_row_state_events_sql` and `build_copy_ranked_row_state_events_sql` gain a
  required keyword `reconcile: TapeEndReconciliation | None`; `None` is byte-identical
  to today's text, so the fold SQL goldens do not move. Every caller states it.
- `build_versioned_intervals_sql` gains a required keyword `reconcile_at: int | None`;
  `None` is byte-identical to today's text. Under a bound the relation gains
  `row_ordinal` after `tie_ordinal`.
- `build_scd2_sql` gains `reconcile_at: int | None`; its untracked columns join on
  `(record_id, row_ordinal)` and its merge partitions by `(record_id, row_ordinal)`.
- `TruncatedTape` gains `tape_end: int | None`.
- `least_key_relation_sql` moves from `exporters/election.py` to the new
  `derivations/translated_order.py`; callers import it there (no re-export).
- `PlaybackEvent.op` and the tier-1 event row's `op` admit `"r"` (a value, not a
  field: the field set is unchanged, Decision 18).
- Corrupted and contract-dishonest bundles change output, as the doc rules: tracked
  columns at the tape's end show their cells; streams, tier-1 plays and SCD-2
  dimensions close with reconciliations. Test fixtures whose records cells disagree
  with their own `history` (contract-dishonest, the doc's § Solution "Conformant") are
  re-based so each test keeps its intent (sprint decision 11).

## Success Criteria

- [ ] Claim 15: at the tape's end (no horizon, or an exclusive horizon past
      `slice_at`) source state, base and playback `snapshot` render a tracked column's
      records cell (a `null_cells` and a `mutate_cells` defect; a series-less renamed
      column); before `slice_at` they render the `history` as-of value.
- [ ] Claim 16: a records row whose cells disagree with its as-of state at `slice_at`
      yields exactly one `r` at `slice_at` (`event_class` 3) in tier-1 playback, and in
      streaming unless the stream delivered the row's `d`; its after-image is the row's
      cells; it holds an ordinary `seq`; two copies whose tracked cells differ get
      their `r` events in one fixed order on every run.
- [ ] Claim 17: an SCD-2 dimension shows a closing version from `slice_at` for every
      records row whose cells disagree on the dimension's tracked columns, each copy
      separately; after a post-slice `history` row it closes there; a
      `history_interval` fact shows none.
- [ ] Claim 18: the algebra holds on the spanning fixture corrupted by one run of each
      records-cell, `history`, phantom and tie operation; it fails on an inverted
      interval, a duplicated row and a `history` row past `slice_at`, each declared.
- [ ] Claim 19: a drip of a corrupted bundle equals its one-shot export in source, base
      and dimensional; only a window whose end horizon passes `slice_at` reads tracked
      cells or carries a closing version.
- [ ] Claim 20 (S5): base exports a marked duplicated census-less bundle and a bundle
      whose tracked column `schema_drift` renamed, one row per records row, with the
      fill removed.
- [ ] Claim 24 (S5): a drip of a marked bundle whose closing version repeats a window
      key delivers that table as a snapshot with one `window-key-duplicate` notice and
      drains to the one-shot; unmarked refuses.
- [ ] Claim 2 (S5): on Claim 1's inputs no `r` and no closing version; on every clean
      published world the reconciliation relation holds zero records rows.
- [ ] Claim 1 held: `tests/integration/test_clean_identity.py` and its goldens unedited
      and green; the published compare 22/22 at every phase end.
- [ ] Decision 12's peaks within the trigger, or the named remedy built with a memory
      test, or control's decision.
- [ ] The real-emit kit: every script self-tested on a synthetic emit with a mutant
      killed; COMMANDS.md names each item's command, expected result and bound.
- [ ] Both scheduled vault findings resolved with their commits.

## Contracts

Signatures and docstrings only. The doc's § Interface Contracts › Derivations is the
semantic source; where this spec refines it, the sprint decision is named.

### Phase 1: snapshots at the tape's end, the disagreement relation, tier-1 `r`

```python
# src/fabulexa_forge/derivations/state_at.py — signatures unchanged; contracts gain:

def build_state_at_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    horizon_ns: int,
    *,
    ordered: bool,
    record_identity: tuple[str, ...],
) -> str:
    """... (today's contract), plus the tape's-end rule (doc § Mechanism 3,
    Snapshots): when `horizon_ns` exceeds the sole branch's `slice_at` (read
    from `sidecar`), every selected history-tracked property reads the row's
    own records cell (cast to codec VARCHAR, as an untracked one does; an
    any-kind pair verbatim) and composes no `history` join. At a horizon at or
    below `slice_at` the text is byte-identical to today's. Reading the bound
    from the sidecar is safe under a truncation: a horizon past a truncation
    at T < slice_at never arises (horizon <= T + 1 <= slice_at), and at
    T >= slice_at the presentation is the identity (sprint decision 4)."""


def build_state_at_end_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    *,
    record_identity: tuple[str, ...],
    index_cells: bool,
) -> str:
    """... (today's contract), except: every selected property, tracked or
    not, reads the row's own records cell. No `history` join remains, so a
    tracked column with no series (renamed by `schema_drift`) reads its cell,
    and a duplicated record's copies each read their own. Composed over a
    truncated tape at T < slice_at it reads the presenter's cells, which are
    the `history` as-of values at T by construction, so the equivalence with
    `build_state_at_sql` at a horizon past every instant of the composed
    relations still holds."""
```

```python
# src/fabulexa_forge/derivations/truncated_tape.py

def build_truncated_records_sql(
    sidecar: Sidecar,
    fork_path: str,
    kind: str,
    at_sim_time: int,
) -> str:
    """... (today's contract), plus: at `at_sim_time` >= the sole branch's
    `slice_at` (read from the physical `sidecar` this builder receives), each
    tracked `prop__<p>`, its `ref_kind__<p>` and every `ref_index__<p>` are the
    row's own cells verbatim, with no `history` join and no re-derivation (the
    identity presentation the module docstring already promises, now on every
    bundle). Below `slice_at` the text is byte-identical to today's except that
    each `ref_index__<p>` takes the shared translated order
    (`build_translation_relations`)."""


@dataclass(frozen=True)
class TruncatedTape:
    """... (today's fields), plus:

    tape_end: the sole branch's `slice_at` when `at_sim_time` >= it (the
        presentation is the identity: a compile under it reads the bundle's
        own tape's end, so it renders cell sites and reconciles there); None
        below it (the presented cells are `history`-derived and nothing
        reconciles). Computed by `open_truncated_tape` from the physical
        sidecar; no compile under the tape reads a slice bound from the
        presented sidecar (the stated invariant)."""
```

```python
# src/fabulexa_forge/derivations/translated_order.py (new) — the scheduled finding

def least_key_relation_sql(
    relation_sql: str,
    surface: Literal["record_index", "presentation_id"],
) -> str:
    """Moved verbatim from exporters/election.py (same contract): one row per
    record_id over an identity relation, carrying its least key."""


def build_translation_relations(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    surface: Literal["record_index", "presentation_id"],
    horizon_relation_sql: str,
) -> tuple[str, ...]:
    """The translated-site order's relations for one target kind, in order.

    The one definition of steps 1-3 of the doc's translated-site order
    (§ Mechanism 1), shared by the truncated presenter's `ref_index__`
    re-derivation and the shared edge render: (1) the least key over
    `horizon_relation_sql` (the caller's identity relation at its horizon);
    (2) the least key over the emit's own `main."records__<kind>"` (a record
    created after the horizon: its own key; schema-qualified so it reads the
    tape's end beneath any truncation shadow); (3) the recorded orphan keys of
    `kind` in `surface` (`build_orphan_key_relation_sql`) when it has any.
    Steps 4-5 (the id verbatim, NULL) are the caller's: they depend on the
    column type, which only the edge render knows.

    Args:
        sidecar: The open emit's sidecar (its recorded orphan keys).
        fork_path: The sole branch.
        kind: The target kind.
        surface: The target's surface.
        horizon_relation_sql: A SELECT projecting (record_id, <surface>) at the
            caller's horizon.

    Returns:
        The step relations' SELECTs, each projecting (record_id, <surface>)
        one row per record_id.

    Raises:
        SidecarStructureError: As `build_orphan_key_relation_sql`.
    """
```

```python
# src/fabulexa_forge/derivations/tape_end.py (new)

def build_tape_end_disagreement_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    tracked_properties: Sequence[str],
    slice_at: int,
) -> str:
    """The records rows of `kind` whose cells disagree with `history` at slice_at.

    The one reconciliation predicate (doc § Mechanism 3, Reconciliation;
    Decision 10), shared by both folds. One row per records row of `kind` on
    `fork_path`, keyed `(record_id, row_ordinal)` by the fold spine's numbering
    (`build_records_row_ordinal_sql`: 1 on every row whose record_id is
    unique), whose cell disagrees on any of `tracked_properties` with that
    property's as-of value at `slice_at` inclusive (the as-of rule's winner:
    the latest instant's least non-NULL value in VARCHAR order, NULL when every
    row there is NULL; NULL when the record has no row at or before
    `slice_at`): `TRY_CAST(asof AS <declared type>) IS DISTINCT FROM cell`, or
    `asof` non-NULL and the cast fails; an any-kind pair compares
    `(ref_kind__<p>, prop__<p>)` with the split history value. `history` rows
    stamped after `slice_at` are not read. An empty `tracked_properties` yields
    no row. No ORDER BY.

    The as-of values are one grouped aggregate over the kind's `history` rows
    of `tracked_properties` at or before `slice_at` (per `(record_id,
    property)`: the latest instant, then its least value), pivoted to one row
    per record_id: the form the design probe measured (Decision 12). Not one
    as-of join per property: the planning prototype built it that way and
    `tests/exporters/streaming/test_golden_output.py::test_goldens_hold_under_memory_limit[10MiB]`
    ran out of memory (sprint decision 15). It reads `history` unqualified
    (the presented relation), so under a truncation at or past `slice_at` (the
    only one a caller reconciles, decision 5) it reads the identity
    presentation.

    Args:
        sidecar: The open emit's sidecar (declared types, history_tracked).
        fork_path: The sole branch.
        kind: The records kind.
        tracked_properties: The history-tracked properties compared, bare
            names (row-state-events: every tracked property of the kind;
            versioned-intervals: the versioned ones).
        slice_at: The tape's end, passed by a caller holding the physical
            sidecar.

    Returns:
        A SELECT of `record_id`, `row_ordinal`.

    Raises:
        ExportError: A name in `tracked_properties` is not a history-tracked
            property of `kind`, or its declared type is not a recognized SQL
            type.
    """
```

```python
# src/fabulexa_forge/derivations/row_state_events.py

EVENT_CLASS_RECONCILE: int = 3
"""event_class of a closing reconciliation (op 'r') at the tape's end; sorts
after a delete (2) at the same instant."""


@dataclass(frozen=True)
class TapeEndReconciliation:
    """A fold's closing reconciliation at the tape's end (doc § Mechanism 3).

    Attributes:
        slice_at: The tape's end (the sole branch's slice_at), from the
            caller's physical sidecar.
        live_rows_only: True reconciles only records rows with a NULL
            deactivated_at (streaming: the stream delivered every other row's
            `d`, and a snapshot read sees only live rows); False reconciles
            every records row, deactivated included (tier-1 playback).
    """

    slice_at: int
    live_rows_only: bool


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
    reconcile: TapeEndReconciliation | None,
) -> str:
    """... (today's contract), plus the doc's reconciliation:

    When `reconcile` is given, each records row in its population that
    `build_tape_end_disagreement_sql` (over every history-tracked property of
    the kind, projected or not) names yields one event: op 'r', event_class
    EVENT_CLASS_RECONCILE, event_sim_time `reconcile.slice_at`, tie_ordinal 1,
    the row's own row_ordinal. Its after-image is the row's records cells for
    every projected property (tracked and untracked, cast to codec VARCHAR;
    an any-kind pair verbatim), with identity columns as on any event. The
    event set never depends on `properties` or `record_identity`, so the
    playback count fold (empty projection, full change scope) counts the same
    `r` events the answer fold plays. In the fold's order an `r` sorts after a
    `d` at the same instant and before any event stamped after `slice_at`;
    copies of a repeated record order by row_ordinal, which numbers rows over
    their full content, tracked cells included, so two copies whose `r`
    after-images differ never tie (sprint decision 6). `None` composes none
    and is byte-identical to the fold before this parameter.

    Args:
        ... (today's), plus
        reconcile: The closing reconciliation, or None (the source event log:
            an audit log records writes, not out-of-band state).

    Raises:
        ... (today's), plus ExportError as build_tape_end_disagreement_sql.
    """


def build_copy_ranked_row_state_events_sql(...,  # today's parameters
    reconcile: TapeEndReconciliation | None,
) -> str:
    """... (today's contract); `reconcile` passed through to the fold."""
```

```python
# src/fabulexa_forge/playback/events.py — PlaybackEvent fields unchanged

class PlaybackEvent:
    op: Literal["c", "u", "d", "r", "join", "leave"]
    """... 'r' is a closing reconciliation at slice_at (a whole-tape play
    reconciles every records row whose cells disagree with its replayed
    state, deactivated included). Every fold tier 1 reads (the answer fold,
    the copy-ranked fold, the count fold) passes
    TapeEndReconciliation(slice_at, live_rows_only=False)."""
```

Base (`exporters/base/renders.py`): `_seriesless_fill_exprs` and its call are deleted;
`_reference_render` treats a horizon past `slice_at` as the tape's end (cell sites:
`<p>_key` reads the `ref_index__<p>` cell), exactly as horizon None. Source
(`exporters/source/engine.py`): the horizon compile passes
`cell_sites=tape.tape_end is not None`. Streaming (`exporters/streaming/engine.py`)
passes `reconcile=None` in this phase (its population lands in Phase 2). The source
event log (`exporters/source/events.py`) passes `reconcile=None` for good.

### Phase 2: streaming reconciliation

`exporters/streaming/engine.py`: both folds (`_build_stream_fold` and the copy-ranked
`_kind_stream_fold`) pass `TapeEndReconciliation(slice_at, live_rows_only=True)` from
the physical sidecar. No renderer changes: `types.py`, `jsonl.py` and `debezium.py`
already render `op "r"` (Debezium `before: null`, `source.snapshot: "true"`,
`lsn` = the event's own `seq`); their docstrings stop calling `r` seek-only.

### Phase 3: closing versions in SCD-2

```python
# src/fabulexa_forge/derivations/versioned_intervals.py

def build_versioned_intervals_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    tracked_properties: frozenset[str],
    records_filter: Mapping[str, str | list[str]],
    *,
    reconcile_at: int | None,
) -> str:
    """... (today's contract), plus the doc's closing version (Decision 23):

    With `reconcile_at`, the relation is per records row: every records row of
    the kind (after `records_filter`, numbered before it,
    `build_records_row_ordinal_sql`) carries its record's versions, keyed
    `(record_id, row_ordinal)`. A row that `build_tape_end_disagreement_sql`
    names over `tracked_properties` at `reconcile_at` gets a closing version:
    a boundary at `reconcile_at` ranked after every `history` row there,
    carrying the row's cells (codec VARCHAR) for every tracked property. The
    version current at `reconcile_at` ends there; a version already starting
    at `reconcile_at` is followed at its next tie_ordinal; the closing version
    runs to the next boundary (a post-slice `history` row) else NULL. A record
    with no `history` row for `tracked_properties` (an `insert_rows` phantom)
    has no version, so a disagreeing phantom gets the closing version alone.
    `None` is byte-identical to today's text (no row_ordinal column).

    Returns:
        VERSIONED_INTERVAL_COLUMNS, then `row_ordinal` when `reconcile_at` is
        given, then one prop__<p> per tracked property in sidecar order;
        ordered (record_id, version_start, tie_ordinal), row_ordinal after
        tie_ordinal when present.
    """
```

```python
# src/fabulexa_forge/exporters/dimensional/scd.py

def build_scd2_sql(
    table_decl: "TableDecl",
    source_table_name: str,
    sidecar: "Sidecar",
    anchor: "EffectiveAnchor | None",
    fork_path: str,
    *,
    reconcile_at: int | None,
) -> str:
    """... (today's contract), except: the versions come from
    build_versioned_intervals_sql(..., reconcile_at=reconcile_at); static
    columns LEFT JOIN `build_records_row_ordinal_sql` on (record_id,
    row_ordinal) (the same rows as today's record_id join on every bundle,
    since today's join repeats every version per copy); the merge partitions
    by (record_id, row_ordinal); rows order (record_id, version_start,
    tie_ordinal, row_ordinal). `build_one_version_sql` carries row_ordinal
    from the same relation. `reconcile_at` is the one-shot's physical
    slice_at, or a drip window's / tier-2 state's `TruncatedTape.tape_end`
    (None below slice_at: no closing version in an earlier window).
    `history_interval` grains pass None."""
```

The dimensional compile (`exporters/dimensional/engine.py`, `windowing.py` as needed,
`playback/shaped.py`) threads `reconcile_at` from where the tape is known to
`build_scd2_sql`: the one-shot passes `require_single_branch`'s branch `slice_at` from
the physical sidecar; `_compile_horizon` and tier-2 `state` pass `tape.tape_end`.

## Phases

Every phase:
- writes its claim → deciding test (file:line, the line of the `def`) → mutant →
  failing assertion rows to `docs/sprints/defects-visible-5/evidence.md` as it goes,
  and at phase end runs the name-and-def citation check over **every** row of
  evidence.md, earlier phases' included (lesson: a later phase's test edit shifted an
  earlier phase's citations two sprints running);
- runs its working suites shuffled (never `-p no:randomly`) and names them with minutes
  in the phase note; its area union includes `tests/exporters/test_base_relations.py`
  whenever it changes derivations or the reader;
- runs the two `gates.tests` commands at phase end: `~/.claude/handoffs/control2/gate
  make check` (reading pytest's summary line before the commit) and the published
  compare (`REPO=/home/leo/projects/worktrees/defects-visible-5
  ~/.claude/handoffs/s5-design/clean-identity/run_all.sh compare`, 22 runs, each its
  own `gate --exclusive`, about 3 minutes, THP recorded). The phase note records the
  match column **and** the wall and peak columns against sprint 4's final compare (the
  block `repo=…@067f16e` in `clean-identity/logs/compare-baseline.txt`): over 50% is
  fixed in the phase (policy), 20–50% named with numbers;
- runs `tests/test_version_literal_hygiene.py` when it adds a test file;
- keeps `tests/integration/test_clean_identity.py` and its goldens unedited, the
  spanning fixture unchanged, and the fold SQL goldens
  (`tests/derivations/golden/fold_sql/`) and fold-identity goldens unedited (every
  new keyword's `None` is byte-identical);
- writes its visible changes to `~/.claude/handoffs/s5-design/for-fold/sprint-5.md`.

**Phase review (every phase).** The reviewer prompt itself must require, and an
approval without them is re-run, not counted: (1) the list of every file of the diff
the reviewer read; (2) for each claim of the phase, the deciding test cited by file and
line *as opened in the test file*, not as quoted in evidence.md — the reviewer opens
every cited test; (3) one mutant per claim re-run, or its evidence row checked against
the code; (4) a check that every changed test's intent matches the spec (a flipped or
re-based expectation cites the doc's rule or sprint decision 11). Every agent prompt
carries RULES § Safety and Known traps: `rm` only a literal path or `"${VAR:?}"` set in
the same command; kill by PID a tool returned, never `pkill -f`; long runs through
`~/.claude/handoffs/control2/gate`, real-emit runs one at a time under
`gate --exclusive`; single tests and scripts under `timeout 300`; never a bare
base-format version literal; never `-p no:randomly`; a background gate reports
pytest's or make's own exit code.

### Phase 1: Tape's-end snapshots and tier-1 reconciliation

**Delivers:** state-at reads cells past `slice_at` (both entry points); the truncated
presenter is the identity at `T >= slice_at` and `TruncatedTape.tape_end`; the
translated order written once (`derivations/translated_order.py`, used by the presenter
and the edge render); the disagreement relation (`derivations/tape_end.py`);
row-state-events `reconcile` (`r`, class 3); tier-1 playback plays every `r` and
`PlaybackEvent.op` admits it; base's fill removed and its cell sites past `slice_at`;
source's horizon compile renders cell sites past `slice_at`; the replay model's ⊕ for
`r` and the algebra's new condition; the five measured flips (each citing its rule).
**Demo:** the spanning fixture corrupted by `null_cells` on `records__order`
`prop__state__fulfilment` (o01) and by `drop_events` on o01's last `state__fulfilment`
row (`delivered`@60): base at the tape's end shows o01's NULL cell and, on the second
bundle, `delivered`; base at `slice_at: 50` shows `dispatched` on both; tier-1 events
end with one `r` for o01 at 100 carrying the cell; `snapshot(100)` equals the replay of
every event; on the clean fixture no `r` appears.
**Contracts:** Phase 1 above.
**Steps:** `source (derivations) → source (consumers) → migrate (codemod) → author
(derivations) → author (consumers)`. Tier-1 `r` lands with the snapshot rule: `r`
without it breaks the algebra on every `history` defect (the probe's and the planning
prototype's 6 failures), and the snapshot rule without `r` leaves `snapshot(T >=
slice_at)` disagreeing with the replay on every records-cell defect (no existing test
snapshots that late, so nothing would catch it).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/derivations/state_at.py` |
| Modify | `src/fabulexa_forge/derivations/truncated_tape.py` |
| Create | `src/fabulexa_forge/derivations/translated_order.py` |
| Create | `src/fabulexa_forge/derivations/tape_end.py` |
| Modify | `src/fabulexa_forge/derivations/row_state_events.py` |
| Modify | `src/fabulexa_forge/derivations/__init__.py` |
| Modify | `src/fabulexa_forge/exporters/edge_render.py` |
| Modify | `src/fabulexa_forge/exporters/election.py` |
| Modify | `src/fabulexa_forge/exporters/base/renders.py` |
| Modify | `src/fabulexa_forge/exporters/source/engine.py` |
| Modify | `src/fabulexa_forge/exporters/source/events.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `src/fabulexa_forge/playback/events.py` |
| Modify | `tests/_support/corrupt_runs.py` |
| Modify | `tests/_support/fold_order.py` |
| Modify | `tests/derivations/_fold_emits.py` |
| Modify | `tests/derivations/test_any_kind_pair.py` |
| Modify | `tests/derivations/test_as_of_rule.py` |
| Modify | `tests/derivations/test_copy_rank.py` |
| Modify | `tests/derivations/test_fold_identity.py` |
| Modify | `tests/derivations/test_fold_keywords.py` |
| Modify | `tests/derivations/test_fold_row_grain.py` |
| Modify | `tests/derivations/test_fold_sql_golden.py` |
| Modify | `tests/derivations/test_row_state_events.py` |
| Modify | `tests/derivations/test_tie_expansion.py` |
| Modify | `docs/sprints/bounded-stream-engine/demos/phase_2_batched_reads.py` |
| Modify | `docs/sprints/fold-bed-world-recipes/demos/phase_2_fold_row_grain.py` |
| Modify | `docs/sprints/playback-selection-surface/demos/phase_2_fold_keywords.py` |
| Modify | `tests/playback/_golden_cases.py` |
| Modify | `tests/playback/test_corrupted_tape_consistency.py` |
| Modify | `tests/derivations/test_state_at_end.py` |
| Modify | `tests/exporters/base/test_corrupted_bundle.py` |
| Modify | `tests/exporters/base/test_duplicate_rows.py` |
| Modify | `tests/incremental/test_corrupted_drip.py` |
| Modify | `tests/playback/test_copy_order.py` |
| Create | `tests/derivations/test_translated_order.py` |
| Create | `tests/derivations/test_tape_end_snapshots.py` |
| Create | `tests/derivations/test_reconciliation.py` |
| Create | `tests/exporters/base/test_tape_end_cells.py` |
| Create | `tests/exporters/source/test_tape_end_cells.py` |
| Create | `tests/playback/test_reconciliation.py` |
| Create | `docs/sprints/defects-visible-5/demos/phase_1_tape_end_snapshots.py` |

Callers that gain the required `reconcile=None` keyword (the migrate step's codemod
slice): every call of `build_row_state_events_sql` /
`build_copy_ranked_row_state_events_sql` in `tests/` and in the sprint demos under
`docs/sprints/*/demos/` (find_references at planning: `tests/_support/fold_order.py`,
`tests/derivations/_fold_emits.py`, `test_any_kind_pair.py`, `test_as_of_rule.py`,
`test_copy_rank.py`, `test_fold_identity.py`, `test_fold_keywords.py`,
`test_fold_row_grain.py`, `test_fold_sql_golden.py`, `test_row_state_events.py`,
`test_tie_expansion.py`; the demos of bounded-stream-engine, fold-bed-world-recipes
and playback-selection-surface). Each of them states `reconcile=None`; the derivation
tests of `r` itself are new (author step).

Measured (sprint decision 12): with the snapshot rule alone, 3 of 4,356 tests in the
Phase 1 and 2 working suites fail, each a flip the doc rules (author step, each citing
its rule):
- `tests/derivations/test_state_at_end.py::TestPropertyReconstruction::test_tracked_prop_latest_recorded_value`:
  its fixture's cell (`c`) disagrees with the latest `history` (`gamma`); the tape's end
  now reads the cell (§ Mechanism 3, Snapshots). Flip to the cell and say so; the
  "latest of several rows, no bound" intent moves to the `build_state_at_sql` horizon
  tests, which still read `history`.
- `tests/exporters/base/test_corrupted_bundle.py::test_unmarked_loyalty_rename_leaves_the_renamed_column_null`:
  a series-less tracked column reads its cell at the tape's end on any bundle, the
  special case made general (§ Mechanism 3: "That is the special case base handles
  today, now the general rule"). Flip: the renamed column carries its cells.
- `tests/exporters/base/test_duplicate_rows.py::test_conflicting_copy_fill_renders_the_least_value_on_both_rows`:
  sprint 1's minimal fill read the least value on both copies; with the fill removed
  each copy renders its own cell (Decision 14, Claim 20). Flip.

With tier-1 `r` added (the second planning prototype), 8 more fail in Phase 1's suites:
- `tests/playback/test_corrupted_tape_consistency.py::test_algebra_breaks_exactly_where_c10_is_declared`
  `[spanning|golden_scenario]-[drop_events|freeze_series|swap]` (6): the replay model
  has no `r`; with ⊕ for `r` (replace the row's values, keep its lifecycle) in
  `_golden_cases.apply_event` the algebra holds again, as the doc says. Not flips: the
  test's assertion stands, the model gains the rule.
- `tests/playback/test_copy_order.py::test_k01_events_come_in_the_stated_order[tracked_cell]`
  and `::test_tracked_cell_copy_gives_the_exact_copys_events` (2): the copy that differs
  on a tracked cell now ends with its own `r` (each copy reconciles with its own cells,
  § Mechanism 4 "What copies share"). Flip: the expected events gain that `r`.

**Tests (each kills the named mutant):**
- Claim 15, state-at (`test_tape_end_snapshots.py`, spanning corrupted by
  `null_cells` and by `mutate_cells` on o01 `state__fulfilment`): `build_state_at_end_sql`
  and `build_state_at_sql` at `slice_at + 1` render the corrupted cell; at `slice_at`
  (exclusive, `<= slice_at`) and at 50 the `history` as-of. A tracked column renamed by
  `schema_drift` reads its cell at the end and NULL at 50. Mutants: the end entry point
  keeps its `history` join; the horizoned rule at `>= slice_at` (off by one: the
  horizon `slice_at` would read cells).
- Presenter: at `T = slice_at` and `T > slice_at` a corrupted tracked cell and a
  hand-mismatched `ref_index__` cell present verbatim; at `T = slice_at - 1` the
  `history` as-of and the translated index; `open_truncated_tape(...).tape_end` is
  `slice_at` at `T >= slice_at` and None below. Mutants: identity only at
  `T > slice_at`; `ref_index__` still re-derived at `T >= slice_at`.
- Translated order (`test_translated_order.py`, the scheduled finding): the shared
  function's three relations in order on a fixture with a deleted target, a dangle
  and a record created after the horizon; the presenter's `ref_index__` and the edge
  render's `record_index` rendering agree row for row on that fixture at one horizon.
  Mutant: steps 1 and 2 swapped in `build_translation_relations` (both callers' tests
  fail).
- Disagreement relation (`test_reconciliation.py`): on the spanning fixture
  corrupted by `null_cells` and by `mutate_cells` it names exactly the corrupted row;
  a `drop_events` of o01's tail names o01; an uncastable history value (a hand-edited
  BIGINT series) disagrees; a post-slice row is not read; an any-kind pair compares
  kind and id; the clean spanning and rejoin fixtures name none (Claim 2 S5). Mutants:
  text comparison instead of typed (Decision 10); the uncastable clause dropped;
  exclusive bound at `slice_at`; history read without the `slice_at` bound.
- Fold `r` (`test_reconciliation.py`): one `r` at `slice_at`, class 3, tie 1, the
  row's cells as after-image, ordered after a `d` at the same instant (a small
  `write_emit` fixture whose deactivation lands at `slice_at`); the same `r` set under
  every projection (empty included) and identity; `live_rows_only` drops a deactivated
  row's `r` (the golden scenario's deactivated `room`, a corrupted tracked cell);
  `None` byte-identical to the fold before this sprint (string equality with the
  captured golden). Mutants: disagreement over the projected properties only; after-
  image from the carry instead of the cells; `live_rows_only` ignored.
- Copy order at `r` (sprint decision 6): a duplicated o01 whose copies differ on a
  tracked cell (exact `duplicate_rows`, then `null_cells` on one copy) gives two `r`
  in one order across two runs and a reversed physical records order. Mutant: the
  ORDER BY without row_ordinal.
- Claim 16, tier 1 (`tests/playback/test_reconciliation.py`): exactly one `r` per
  disagreeing records row, deactivated included, ordinary `seq`, `snapshot(slice_at)`
  equals the replay; a bounded head's `seq` counts the `r` before its bound (count fold
  reconciles); `PlaybackEvent` field set unchanged. Mutants: count fold without
  `reconcile`; the tier-1 fold without it.
- Claim 18 (`test_corrupted_tape_consistency.py`, extended): the replay model's ⊕
  for `r` (replace values, keep lifecycle) in `_golden_cases.apply_event`; the algebra
  holds on spanning and the golden scenario corrupted by each `history` operation
  (`drop_events`, `freeze_series`, collide, swap), by `null_cells` and `mutate_cells`
  on a tracked records cell, and by `insert_rows`; it breaks exactly where the manifest
  declares C10, a duplicated record, or a `shifted_event_time` defect past
  `slice_at`: an `offset` of o01's *non-latest* `dispatched`@30 by +80 (to 110), so the
  as-of at 100 (`delivered`) agrees with the cell, no `r` fires, and the post-slice `u`
  leaves the replay at `dispatched` while every snapshot past 100 reads the cell
  `delivered` (planning check: shifting the *latest* row past 100 does not break the
  algebra, because the `r` at 100 restores the same value the post-slice `u` replays).
  Mutants: ⊕ for `r` that also resets lifecycle; the post-slice condition not declared
  (the case fails).
- Claim 15, base (`tests/exporters/base/test_tape_end_cells.py`): base at the tape's
  end, at `slice_at: T` with `T >= slice_at`, and in a window past `slice_at` renders
  the corrupted cell; at `slice_at: 50` the as-of; `<p>_key` reads the `ref_index__`
  cell past `slice_at` (hand-mismatched cell, unmarked). Mutants: `_reference_render`
  cell site only at horizon None; state-at end with its `history` join.
- Claim 20 (S5): the sprint-1 duplicated census-less bundle and the drifted tracked
  column export at the tape's end, one row per records row, the drifted column its
  cell, with no fill function left (`test_duplicate_rows.py`,
  `test_corrupted_bundle.py` updated to cite the tape's-end rule). Mutant: the drifted
  column read through `history` (renders NULL).
- Claim 15, source (`tests/exporters/source/test_tape_end_cells.py`): a source
  state table in a window whose end passes `slice_at` and a tier-2 `state(T >=
  slice_at)` render the corrupted tracked cell and the `ref_index__` cell
  (hand-mismatched); before `slice_at` the as-of. Mutant: `cell_sites=False` at
  `T >= slice_at`.
- Claim 19 (source, base; `tests/incremental/test_corrupted_drip.py`): a drip of the
  `null_cells` bundle equals the one-shot in source and base; only the window past
  `slice_at` shows the cell. Mutant: the presenter's identity off.
- Claim 1, 2 (held): clean identity goldens; the fold SQL goldens byte-identical.

**Working suites:** `uv run pytest tests/derivations tests/exporters/base
tests/exporters/source tests/playback tests/incremental tests/integration
tests/exporters/test_base_relations.py tests/exporters/test_edge_render.py
tests/test_version_literal_hygiene.py` (about 12 minutes).

### Phase 2: Streaming reconciliation

**Delivers:** whole-tape streams close with an `r` for every live records row whose
cells disagree (both folds, ordinary `seq`, both formats, the mixer feed); streaming
seek and bounded heads agree with the whole tape; contract-dishonest streaming
fixtures re-based (sprint decision 11).
**Demo:** the spanning fixture corrupted by `mutate_cells` on k01 `state__loyalty`
streamed to JSONL and Debezium: the last event is `op "r"` for k01 at 100 with the
mutated value, an ordinary `seq`; Debezium `before: null`, `source.snapshot: "true"`,
`lsn` = its `seq`; a seek at 100 shows the same value in its seek `r`; the clean
fixture streams byte-identically.
**Contracts:** Phase 2 above.
**Steps:** `source → migrate (fan-out, 4 files) → author`.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/types.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/jsonl.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/debezium.py` |
| Modify | `tests/exporters/streaming/test_engine.py` |
| Modify | `tests/exporters/streaming/test_change_scope.py` |
| Modify | `tests/exporters/streaming/test_driver.py` |
| Modify | `tests/exporters/streaming/test_mixer.py` |
| Create | `tests/exporters/streaming/test_reconciliation.py` |
| Create | `docs/sprints/defects-visible-5/demos/phase_2_stream_reconciliation.py` |

Measured (sprint decision 12, the second planning prototype: the fold's `r` for live
rows in streaming over the snapshot rule): 25 tests fail in Phase 2's suites.
- 24 run on contract-dishonest fixtures (sprint decision 11; each file's own emit
  builder is re-based, causes confirmed per file at planning):
  - `test_engine.py` (11: `TestStreamNameInterleave` 3, `TestResolvedBoundedIteration`,
    `TestSeq`, `TestLayerAOnlyRouting`, `TestStreamPropertySliceOnly`, `TestFoldColOrder`,
    `TestOverlappingStreamMultiplicity`, `TestPayloadIndependentEventSet`,
    `TestStateChangesRegression`): `_build_single_kind_emit` / `_build_two_kind_emit`
    write tracked cells that disagree with their `history` (r1 `a` against `c`@30) or
    have no `history` at all;
  - `test_change_scope.py` (6): `_build_emit` cells `a0`/`l0` against latest `a2`/`l2`,
    r2's cells with no `history`;
  - `test_driver.py` (5, Debezium and JSONL deliveries): `_build_emit` `slice_at` 9999
    under day-scale `history` (cells agree; the `history` is past the tape's end);
  - `test_mixer.py` (2): `_build_two_kind_emit` tracked cells with no `history` row.
- 1 is a memory guard that the source must satisfy, not a re-base:
  `test_golden_output.py::test_goldens_hold_under_memory_limit[10MiB]` ran out of memory
  with the prototype's one as-of join per property; the contract's single aggregate
  (the probe's form, which passed it) is required (sprint decision 15).
Every other file that uses `_helpers.write_positional_emit` passed, so the shared
helper stays as it is.

**Tests (each kills the named mutant):**
- Claim 16, streaming (`test_reconciliation.py`): one `r` per disagreeing live
  records row at `slice_at`, its after-image the cells, ordinary consecutive `seq`
  after every event at or before `slice_at`; none for the golden scenario's
  deactivated `room` whose tracked cell is corrupted (tier 1 has it, Phase 1); a
  projection that excludes the corrupted property still gets the `r`, its projected
  image unchanged; a duplicated record whose copies differ on a tracked cell streams
  two `r` in one order across two runs (copy-ranked fold). Mutants: `live_rows_only`
  False in streaming; the copy-ranked fold without `reconcile`.
- Formats: JSONL `op "r"` with the full after-image; Debezium `before: null`,
  `source.snapshot: "true"`, `lsn` = the event's `seq`. Mutant: none needed in the
  renderers (unchanged); the test pins the whole-tape `r` envelope against the seek
  `r` envelope's shape.
- Seek and bounded heads: a seek at `T >= slice_at` reads the cell in its seek `r`
  (Phase 1's state-at), and its `seq` N counts the whole-tape `r` at or before T; a
  bounded head ending at `slice_at + 1` includes the `r`. Mutant: the bounded fold
  without `reconcile`.
- Claim 2 (S5) streaming: the clean spanning fixture's stream has no `r` (the
  clean-identity goldens; an explicit assertion in `test_reconciliation.py`).
- Re-based tests keep their intent (each change names the dishonest fixture's cell
  or `slice_at` and sprint decision 11).

**Working suites:** `uv run pytest tests/exporters/streaming tests/playback
tests/derivations tests/test_cli_stream.py tests/test_cli_mixer.py tests/integration
tests/test_version_literal_hygiene.py` (about 11 minutes).

### Phase 3: Closing versions in SCD-2

**Delivers:** versioned-intervals `reconcile_at` per records row; SCD-2 closing
versions per records row (static join and merge per `(record_id, row_ordinal)`); the
dimensional compile threads the bound (one-shot `slice_at`, drip window and tier-2
`tape.tape_end`); `history_interval` unchanged; dimensional drips equal the one-shot;
the closing version through the `window-key-duplicate` fallback.
**Demo:** the spanning fixture corrupted by `mutate_cells` on k01 `state__loyalty`
exported dimensionally with an SCD-2 customer dimension: k01's `gold` version from 40
closes at 100 and a closing version carries the mutated value from 100; a
`history_interval` fact over the property shows no closing interval; a drip whose last
window passes 100 drains to the one-shot; the clean fixture exports byte-identically.
**Contracts:** Phase 3 above.
**Steps:** `source → author`.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/derivations/versioned_intervals.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/scd.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/grains.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/engine.py` |
| Modify | `src/fabulexa_forge/playback/shaped.py` |
| Modify | `tests/_support/fold_order.py` |
| Modify | `tests/derivations/test_versioned_intervals.py` |
| Modify | `tests/derivations/test_as_of_rule.py` |
| Modify | `tests/derivations/test_tie_expansion.py` |
| Modify | `tests/derivations/test_reconciliation.py` |
| Modify | `tests/exporters/dimensional/test_scd.py` |
| Modify | `tests/exporters/dimensional/test_date_ref.py` |
| Modify | `tests/exporters/dimensional/test_window_key_fallback.py` |
| Create | `tests/exporters/dimensional/test_closing_versions.py` |
| Create | `docs/sprints/defects-visible-5/demos/phase_3_closing_versions.py` |

**Tests (each kills the named mutant):**
- Versions (`tests/derivations/test_reconciliation.py`): the k01 mutate gives
  k01's last version ending at 100 and a closing version from 100 with the cell; a
  version already starting at 100 is followed at its next tie_ordinal; a post-slice
  `history` row ends the closing version there (an `offset` of o01's latest
  `delivered`@60 by +50: the as-of at 100 is `dispatched`, the cell `delivered`, so the
  closing version runs from 100 to 110, where the post-slice version starts); a phantom
  (`insert_rows`) gets the closing version alone; a duplicated k01 whose copies differ
  gets a closing version on the differing copy only; `None` byte-identical; the clean
  spanning and rejoin fixtures carry none (Claim 2 S5). Mutants: closing version
  compared with "the last version" (Decision 23's lost option); per record_id instead
  of per row; ranked before history rows at `slice_at`.
- Claim 17 (`test_closing_versions.py`): the SCD-2 dimension shows the closing version
  per records row; untracked columns are each copy's own (the `(record_id,
  row_ordinal)` join); the merge never merges across copies; a `history_interval`
  fact shows no closing interval. Mutants: static join on record_id (copies'
  untracked columns cross); merge partitioned by record_id; `history_interval` passed
  the bound.
- Claim 19 (dimensional, `test_closing_versions.py`, through the dimensional
  engine's drip): a drip equals the one-shot; windows ending at or before
  `slice_at` carry no closing version, including over an uncastable non-latest history
  value (sprint decision 5's corner: `mutate_cells` on a BIGINT series' middle value
  by hand), and the window past `slice_at` carries it. Mutant: `_compile_horizon`
  passes the physical `slice_at` instead of `tape.tape_end`.
- Claim 24 (S5, `test_window_key_fallback.py`): a marked bundle whose closing version
  lands where a version starts (the key `(id, valid_from)` repeats) delivers that
  window's table as a snapshot with one `window-key-duplicate` notice and drains to the
  one-shot; unmarked refuses with `WindowKeyDuplicate`. Mutant: fallback forced off.
- Tier-2 dimensional `state(T)`: no closing version below `slice_at`, the closing
  version at `T >= slice_at`. Mutant: shaped passes None at every T.
- Re-based (sprint decision 11): `test_date_ref.py`
  `test_scd_window_same_local_date_versions_share_valid_from_key` (cells `pending`
  against latest `active`: the cell is re-based to `active`); `test_scd.py`'s pinned
  SQL substrings and the three dishonest-fixture tests the planning prototype names,
  each with its reason.

**Working suites:** `uv run pytest tests/exporters/dimensional tests/derivations
tests/incremental tests/playback tests/exporters/test_base_relations.py
tests/integration tests/test_version_literal_hygiene.py` (about 12 minutes).

### Sprint end

Not a code phase (its artifacts live outside the repo, as sprint 4's peak kit did).
P3's `gate make check` stands as the sprint-end check when only `docs/sprints/` changes
after it (control's ruling); any `src/` or `tests/` change after P3 re-runs it.

1. **Decision 12's peaks** (`~/.claude/handoffs/s5-design/peaks/`, COMMANDS.md).
   Before the first run, the status file names the drip bound and its reason ("nhs drip
   ~194 s against the kit's 300 s bound; reconciliation is the measured grower; drip
   runs `timeout 600`"). The kit gains a per-export timeout (`DRIP_TIMEOUT`, default
   300; set 600), its selftest re-run first (`SELFTEST PASS`, the `min` mutant killed).
   Start figure: `logs/end-f61c5eb.txt` (sprint decision 9). End:
   `./peaks.sh <worktree> end-<P3 sha>` (24 gated runs, about 25 minutes), then
   `./peaks.sh compare end-f61c5eb end-<sha>` and `compare base-9bf4ee2 end-<sha>`
   (security-logs dimensional: report its median for the §5 round, no fix). Past the
   trigger: the doc's named remedy (compose the disagreement relation only on a marked
   bundle) with a memory test that fails before and passes after, a fresh make check
   and compare; or control's decision.
2. **The real-emit kit** (`~/.claude/handoffs/s5-design/real-emit/`), sprint
   decision 10: configs, the every-operation corrupt command, the visibility checker,
   the replay-vs-snapshot checker, the orphan-key checker, the reconciliation count,
   the determinism and peak runners, each self-tested on a synthetic emit with a mutant
   killed; COMMANDS.md with each item's command, expected result and bound. Item 3's
   clean half: the reconciliation count over all nine published worlds, zero rows
   (Claim 2 S5), one `gate --exclusive` run.
3. `/review-sprint`; the published compare on the final tree; demos twice;
   evidence.md § Sprint end (including the citation check over every row); the two
   vault findings resolved with their commits; for-fold notes; the report.

## Sprint decisions

1. **Three code phases at the true dependencies, the real-emit kit and peaks at the
   sprint end.** Phase 1 carries every snapshot change and tier-1's `r` together:
   tier-1 `r` without the snapshot rule breaks the algebra on every `history` defect
   (6 failures, measured twice), and the snapshot rule without `r` leaves
   `snapshot(T >= slice_at)` disagreeing with the replay on every records-cell defect
   (unmeasured only because no existing test snapshots that late). Streaming's `r`
   (Phase 2) is atomic with its 24 fixture re-bases and its memory guard; SCD-2
   (Phase 3) is independent of streaming and needs Phase 1's disagreement relation
   and `tape_end`. Lost: snapshots alone in Phase 1 (measured small, 3 flips, but its
   commit would hold a known tier-1 inconsistency); a phase per mode (the snapshot
   rule moves base, source, tier 1 and the presenter through one function); a kit
   phase (its files are out of repo, no demo, and Phase 3's make check would re-run on
   an identical tree). Would change: a Phase 1 step overflowing its window (the
   consumers step then splits, tier 1 kept with the fold).
2. **State-at at the tape's end reads the raw cell, not "the history text where the
   statements agree".** Measured at planning: over all nine published worlds
   (1,088,393 tracked records cells, 1,490 of them DOUBLE) and the spanning fixture and its
   rejoin variant, `CAST(cell AS VARCHAR)` equals the as-of `history` text in every
   cell, so clean output does not move (codec probe, `gate --exclusive`, THP
   madvise). The raw cell drops the end path's `history` joins (cheaper) and is the
   doc's rule. Lost: history text on agreement and the cell on disagreement (keeps the
   joins, adds a CASE, and buys nothing on any measured emit). Would change: a
   conformant emit whose codec text differs from DuckDB's cast (the clean-identity
   compare would show it).
3. **The presenter at `T >= slice_at` is the identity for tracked cells and every
   `ref_index__`** (verbatim cells, no history join, no re-derivation); `active`,
   `deactivated_at`, the recorded trail and the `slice_only` drop are unchanged. This
   makes the module's "identity presentation in value" true on every bundle, which
   tier-2 bridging needs (a shape at `T >= slice_at` equals its mode's tape's-end
   export). Lost: identity only for tracked cells (the drip window past `slice_at`
   would render translated keys where the one-shot renders cells).
4. **Where the slice bound comes from.** State-at reads it from the sidecar it is
   given (safe under any truncation: a horizon past a truncation below `slice_at`
   never arises, and at or past it the presentation is the identity). The folds take
   it from the caller (`TapeEndReconciliation.slice_at`, `reconcile_at`), and a
   compile under a truncated tape takes it from `TruncatedTape.tape_end`, None below
   `slice_at`. Lost: the folds reading the presented sidecar's bound, which the
   truncated sidecar passes through verbatim (the stated invariant "no compile path
   under state reads a slice bound") — see decision 5 for what that would break.
5. **No reconciliation under a truncation below `slice_at` (refines the doc's
   § Incremental).** The doc argues an earlier window reconciles nothing because the
   presenter derives its cells from `history`, so the statements agree "by
   construction". Two things break that if the fold took the bound from the presented
   sidecar (which passes the physical `slice_at` through): (a) the shared as-of join
   (`build_history_asof_join`) reads `main."history"`, the physical table beneath the
   shadow, so it would compare the presenter's cells at T with the physical as-of at
   `slice_at` and reconcile every row whose value changed between T and `slice_at`, in
   every early window; (b) even over the presented history, a non-latest value the
   declared type cannot read (`mutate_cells` on `history.value` of a non-VARCHAR
   property, e.g. `format_dirt`) presents as a NULL cell, which Decision 10's
   "uncastable counts as distinct" reconciles inside a window that ends before
   `slice_at`, and a later window drops that version again (drip ≠ one-shot, Claim 19).
   Passing `tape.tape_end` (None below `slice_at`) makes the doc's statement true by
   construction. Lost: reading the bound from the presented sidecar (both failures);
   dropping Decision 10's uncastable clause (fixes (b) only, and loses the `r` a
   streaming consumer needs when `history` holds an unreadable value and the cell is
   NULL; a disagreement with the doc). Would change: nothing short of a presenter whose
   cells are not `history`-derived below `slice_at`.
6. **The copy order at `r` is the existing order; no after-image key is added.** The
   doc adds an after-image tie-break because "the copy order reads no tracked cell".
   Since sprints 1 and 4 the fold and the heads order copies by `row_ordinal` (and
   `copy_rank` before it in heads), and `row_ordinal` numbers a repeated record's rows
   over their full content in sidecar order, tracked cells included. So two copies
   whose `r` images differ never tie, and identical copies are interchangeable: the
   doc's clause is satisfied with no extra key. Lost: the extra key (a second sort
   over the same columns). Would change: a copy order that drops `row_ordinal`. The
   test pins the order across runs and a reversed physical order.
7. **Streaming's population is a fold parameter (`live_rows_only`), not an engine
   filter.** The fold's spine already holds each row's `deactivated_at`; the plain
   stream fold does not project `row_ordinal`, so an engine-side filter would need a
   second spine read and a changed positional row, and a Python-side filter fails for
   seek and bounded heads (the `d` lies before the head). Refines the doc's
   `reconcile: bool` into `TapeEndReconciliation | None`. Lost: the engine filter.
   Would change: a third consumer needing a third population.
8. **The translated order is shared, not cross-checked (the scheduled finding).**
   `derivations/translated_order.py` defines steps 1–3 once; the presenter (derivations)
   and the edge render (exporters, which may import derivations) both call it, each
   passing its own step-1 relation, and `least_key_relation_sql` moves there. Lost: a
   cross-check test over two copies (it detects drift after it happens; sharing makes
   it impossible). Would change: a presenter whose step 1 cannot be expressed as a
   relation (it can: the spine at T).
9. **The start peak figure is sprint 4's end log.** `git diff --stat f61c5eb 3066f99
   -- src tests pyproject.toml uv.lock` is empty, so `logs/end-f61c5eb.txt` (measured
   2026-12-13 02:41, THP madvise) measures the start tree's code. Saves 24 gated runs.
   Would change: an end median within 5 points of the 20% trigger (then the start is
   re-measured back to back to rule out host drift), or control asking for a fresh
   start run.
10. **The real-emit kit** (out of repo, `~/.claude/handoffs/s5-design/real-emit/`):
    - `configs/<world>/`: every example config (`source`, `dimensional`, `base`,
      `stream`) plus `base-slice.yaml` (base at one `slice_at` chosen between two
      declared `history` defects, written by `pick_slice.py` from `defects.json`);
    - `corrupt.sh <world>`: `tools/every_operation.py` then `corrupt`, plus the world's
      packed `corrupt.yaml`;
    - `export_all.sh <bundle> <out>`: every mode (source, dimensional, base end and
      slice, stream JSONL) and a whole-tape tier-1 play (`tier1_play.py`, the library);
    - `visibility.py`: per declared defect, the visible form its class has in the doc's
      visibility table, per mode; each (defect, mode) found or listed against a scope
      limit; counts `reference-unrenderable` notices;
    - `orphan_keys.py`: every integer- or presentation-surface column referencing an
      orphan carries exactly the defect's `orphan_key`;
    - `replay_snapshot.py`: a whole-tape tier-1 replay to the end equals
      `snapshot(slice_at)` except where the manifest declares an algebra condition;
    - `reconcile_count.py`: the shipped disagreement relation's row count per kind
      (Claim 2 S5 on clean worlds; nonzero exactly on the defects' rows corrupted);
    - `clean_absences.py`: rule 4 of the doc's grader promise on a clean export, and an
      empty `Sidecar.orphan_keys`;
    - `determinism.sh`, `peaks.sh` (wrapping the peaks kit);
    - `selftest.sh`: every checker on the synthetic spanning emit corrupted by an
      every-operation config, each with its mutant (`visibility.py` that skips one
      class, `orphan_keys.py` that accepts any integer, `replay_snapshot.py` that
      ignores `r`, `reconcile_count.py` comparing text, `clean_absences.py` that skips
      `r`), each `KILLED`.
    Lost: in-repo tools (the checkers read machine-local emits and are control's; the
    cut puts them out of repo). Would change: control asking to keep them in `tools/qa/`.
11. **Contract-dishonest fixtures are re-based to contract-honest, keeping each test's
    intent.** A fixture whose records cells disagree with its own `history`, or whose
    `history` lies past its `slice_at`, is not a conformant emit (the doc's
    § Solution); the new rules change its output. Each such test's emit builder is
    re-based in its own file: cells set to the latest `history` value at or before
    `slice_at` (NULL for a tracked column with no row), or `slice_at` moved past the
    last `history` row, whichever keeps the test's assertions about what it tests. A
    test whose intent *is* a disagreement asserts the new rule instead and cites the
    doc. Lost: re-basing the shared `write_positional_emit` default (it would move
    after-images in files that do not fail); leaving the fixtures and editing
    expectations (pins dishonest output as truth). Would change: a shared helper the
    planning prototype shows failing everywhere it is used.
12. **The migrate lists were measured at planning** (sprint-4 lesson), not taken from
    the design probe's list (it predates sprints 1–4 and ran without the snapshot
    rule). Two scratch pytest plugins on the planning tree
    (`/tmp/claude-1000/s/698688228809/scratchpad/snapproto/`, nothing in the repo):
    `s5snap` (state-at cells past `slice_at`, the presenter's identity, the fill
    removed) over the Phase 1–2 suites, 4,356 tests: 3 failures; `s5recon` (+ the
    fold's `r`, live rows in streaming, every row in tier 1) over streaming, playback,
    integration and the two stream CLIs, 1,565 tests: 33 failures (8 tier 1, 24
    streaming fixtures, 1 memory guard). Each is listed in its phase with its cause.
    Phase 3's list is the design probe's (`test_scd.py` 4, `test_date_ref.py` 1,
    measured on 9bf4ee2): a per-row SCD-2 prototype needs Phase 1's relation, and both
    files are in Phase 3's author step, which re-measures. Every positional reader and
    every test pinning a fold row, column list or ORDER BY was enumerated with
    find_references (Phase 1's codemod list; Phase 3's `build_versioned_intervals_sql`
    and `build_scd2_sql` callers).
13. **SCD-2 rows of a duplicated record order `(record_id, version_start, tie_ordinal,
    row_ordinal)`**: the copies of one version stay adjacent and the order becomes total
    (today copies tie on the first three keys). Lost: each copy's chain contiguous
    (`row_ordinal` second): it reorders every duplicated SCD-2 table sprints 1 and 4
    pinned, for no lesson a `GROUP BY id, valid_from` does not already teach.
14. **Every phase review lists each diff file read and opens every cited test**
    (control's lesson), and every phase end runs the citation check over all of
    evidence.md.
15. **The disagreement relation is one grouped aggregate, not one as-of join per
    property.** The planning prototype composed `build_history_asof_join` per tracked
    property (the state-at idiom) and the existing streaming memory guard
    (`test_goldens_hold_under_memory_limit[10MiB]`) ran out of memory; the design
    probe's aggregate form passed it and is the form Decision 12 measured on nhs
    (+10% streaming). The aggregate keeps the as-of rule's winner (latest instant,
    least non-NULL value), pinned by a test against state-at's on a tie. Lost: the
    per-property joins (fail the guard); reading the as-of through the fold's carry
    (widens every fold's carried columns to every tracked property; the probe
    measured no gain). Would change: Decision 12's trigger firing on the aggregate
    (then the doc's remedy: compose it only on a marked bundle).

## What Doesn't Change

- `tests/integration/test_clean_identity.py`, its goldens, the spanning fixture, the
  fold SQL goldens and the fold-identity goldens (every new keyword's `None` is
  byte-identical; a re-capture that changes them is a defect).
- The as-of winner before `slice_at`; untracked columns at every horizon; lifecycle
  columns (`created_sim_time`, `active`, `deactivated_at`, the recorded trail).
- The seek phase's `r` events, their numbering outside `seq` and their population.
- The source event log, dimensional `history_point` / `history_interval` facts and
  journey facts: no reconciliation (doc Decision 8).
- Membership events and membership snapshots.
- `PlaybackEvent`'s and `StreamEvent`'s field sets; JSONL and Debezium renderers'
  code (docstrings only).
- The tie rules (sprint 4), the reference rendering (sprint 3), orphan keys (sprint 2),
  the duplicate rules (sprint 1), apart from the translated order's single home.
- Config grammar, `init` proposals, notice texts.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/derivations/state_at.py` | cells past `slice_at` (both entry points) |
| `src/fabulexa_forge/derivations/truncated_tape.py` | identity at `T >= slice_at`; `tape_end`; shared translated order |
| `src/fabulexa_forge/derivations/translated_order.py` | new: `least_key_relation_sql` (moved), `build_translation_relations` |
| `src/fabulexa_forge/derivations/tape_end.py` | new: `build_tape_end_disagreement_sql` |
| `src/fabulexa_forge/derivations/row_state_events.py` | `reconcile`, `EVENT_CLASS_RECONCILE`, `TapeEndReconciliation` |
| `src/fabulexa_forge/derivations/versioned_intervals.py` | `reconcile_at`, per-row closing versions (P3) |
| `src/fabulexa_forge/derivations/__init__.py` | exports |
| `src/fabulexa_forge/exporters/edge_render.py` | steps 1–3 from `build_translation_relations` |
| `src/fabulexa_forge/exporters/election.py` | `least_key_relation_sql` moved out |
| `src/fabulexa_forge/exporters/base/renders.py` | fill removed; cell sites past `slice_at` |
| `src/fabulexa_forge/exporters/source/engine.py` | horizon compile cell sites at `tape.tape_end` |
| `src/fabulexa_forge/exporters/source/events.py` | `reconcile=None` |
| `src/fabulexa_forge/exporters/streaming/engine.py` | `reconcile` (None in P1; live rows in P2) |
| `src/fabulexa_forge/exporters/streaming/{types,jsonl,debezium}.py` | docstrings: whole-tape `r` |
| `src/fabulexa_forge/playback/events.py` | tier-1 `r`; `op` Literals |
| `src/fabulexa_forge/exporters/dimensional/{scd,grains,engine}.py` | closing versions; `reconcile_at` threaded |
| `src/fabulexa_forge/playback/shaped.py` | tier-2 dimensional `tape.tape_end` |
| `tests/...` | per phase Files tables |
| `docs/sprints/defects-visible-5/demos/phase_{1,2,3}_*.py` | demos |

## Visible to authors and consumers

On corrupted or contract-dishonest bundles only; no clean output, config key, `init`
proposal or notice text changes.

- **Tracked columns at the tape's end show their records cells** in base (one-shot,
  `slice_at: T` at or past the tape's end, windows past it), source state at a horizon
  past `slice_at`, tier-2 state and tier-1 `snapshot(T >= slice_at)`; before
  `slice_at` they show `history`. Teaches: the two statements of the bundle and where
  each is authoritative; a nulled cell is visible where state is read, a dropped tail
  is visible at any horizon after the drop.
- **`r` events**: a stream ends with an `op "r"` for every live records row whose cells
  disagree with what its events replayed; a tier-1 play has one for every such row,
  deactivated included; Debezium renders it as a snapshot read. Teaches: a consumer
  that materializes from changes and then diffs against the source finds exactly
  these rows (C6's failures); a late out-of-band correction looks like this.
- **SCD-2 closing versions**: a version from `slice_at` carrying the cells, per records
  row, closing the version current there. Teaches: a dimension rebuilt from the change
  history disagrees with the source table's current row; the closing version is the
  "late correction", found with `valid_from = <slice_at>`.
- **Base's fill removed**: no change a student sees beyond the rule above (the fill's
  marked-bundle special case is now the general rule).
- **Debezium/JSONL**: an `r` can now appear in a whole-tape stream with an ordinary
  `seq` (docstrings updated); consumers that assumed `r` only at a seek boundary must
  treat it as a snapshot read.
