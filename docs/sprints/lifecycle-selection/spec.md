# Sprint: lifecycle-selection (S1 cut, sprint 2: the lifecycle selector and the journey grain)

## Purpose

An author cuts one record type into several output units by lifecycle state, in every
mode, with one checked selector: `state: {ed_attendance: [arrived, triaged]}` on a source
state table, a source events source, a kind stream or a dimensional records table. A unit
holds a record while its state is admitted: a table at its horizon, a stream or event log
with a `c` / `create` when the record enters and a `d` / `destroy` when it leaves, so a
split stream materialized to T equals the split table at T. Dimensional gains the
`journey` grain (one row per (record, lifecycle, state, run) interval over several
lifecycles), `init` proposes one journey fact per lifecycle-bearing type, and nhs ships one
`fact_pathway_state` again in place of its nine journey tables.

Design: `docs/architecture/pending/lifecycle-selection-and-predicates.md` ("the doc"). The
cut: `docs/sprints/lifecycle-selection-and-predicates-cut.md`. Sprint 1
(`predicates-and-fan-out`, PR #105) landed the predicate grammar, the shared value checks
and the rendering authority this sprint builds on. This spec gives contracts, phases and
tests; the doc gives the semantics and the reasons. Do not restate the doc; cite its
sections.

## Scope

**Capabilities touched:**
- config grammar: `state: {lifecycle: PredicateValue}` on source `tables` and
  `events.sources` entries over records, kind streams and the dimensional records grain;
  its parse-time refusal everywhere else; the dimensional `journey` grain and its
  `lifecycles` field.
- selection spine: `lifecycle_state_domain`, `check_state_selection` (the shared `state`
  check: `StateLifecycleUnknown`, `PredicateValueOutsideDomain` over a lifecycle's
  states, `PredicateSelectsNothing`); `StateColumnAsWhereKey` in every mode's key gate.
- derivations: the state-selection derivation (selected at a horizon; selection
  intervals over the tape), the selection-aware fold (enter, exit, sub-event order, ties,
  `r`), the journey relation.
- source: state tables at the horizon; events sources over records with enter =
  `create`, exit = `destroy`; the events-source gate decides `state` entries.
- streaming and playback: kind streams with enter / exit; stream playback's `seek(T)`
  snapshot holds the records selected at T.
- dimensional: records grain `state` at the horizon (windowing reading, FK closure, the
  absent-column rule); the journey grain (columns, declared values, `where`, key
  stability, delivery class); `init`'s one journey fact per type.
- published: nhs's `fact_pathway_state` replaces its nine journey facts (config, README,
  README overlay); the export-config skill's text this sprint makes wrong.

**Not included:** `via: value` (sprint 3); the corrupter's `Target.where` (S4);
canonical architecture docs and `docs/CAPABILITIES.md` (the fold after sprint 3); recipes
for `state` and the journey grain (finding F1, below); `state` on membership units
(doc Decision 6).

## Breaking Changes

- **`prop__state__<L>` as a `where` key is refused in every mode** with
  `StateColumnAsWhereKey` naming the `state` form (Claim 10). Source and streaming refused
  it before as not creation-constant (`SourceWhereNotConstant` /
  `StreamWhereNotConstant`); the dimensional records grain accepted it. No published
  config or recipe uses it; four test files and the spanning dimensional fixture config
  move to `state:` with the same reading.
- **`init --mode dimensional`** proposes one `fact_<T>_journey` per lifecycle-bearing type
  over all its lifecycles (doc § 8, Decision 15) where it proposed one `fact_<T>_<L>`
  `history_interval` fact per lifecycle.
- **nhs's nine `fact_<lifecycle>_state` tables are gone**, replaced by
  `fact_pathway_state` (decisions 13 and 14; ruling, not reopened). A consumer of the nine
  tables reads `WHERE pathway_type = '<lifecycle>'`; their 123,848 NULL-state creation
  intervals are not journey rows (`history_interval` over `state__<L>` still has them).
- **The manifest's `config` echo** (doc Decision 26): every source manifest's `tables`
  and `events.sources` entries gain `state`; every dimensional manifest's table `source`
  gains `state` and `lifecycles`. A drip cursor's config `fingerprint` moves with it (the
  sprint-1 for-fold note). Streams write no manifest; base does not move.

## Success Criteria

- [ ] `state` parses on the four unit kinds over records and is refused at parse on
      every other unit; its keys and values are checked against the lifecycle registry in
      every mode (Claims 9, 11); `prop__state__<L>` as a `where` key is refused in every
      mode (Claim 10).
- [ ] A source state table and a dimensional records table hold the records selected at
      their horizon: the tape's end, a window's cutoff, playback's T (Claims 13, 14);
      a foreign key into a state-selected dimension is NULL for an unselected target
      (Claim 15); a dropped state column on a marked bundle empties the unit with the
      notice (Claim 34).
- [ ] A state-split kind stream and a source events source render enter and exit per doc
      § 6, ties and `r` included, and are prefix-stable (Claims 16, 18, 21, 29, 30);
      materializing the stream to T equals the source split table at T, at every T, on
      clean and corrupted fixtures (Claim 17); `seek(T)` holds the records selected at T
      (Claim 19); the events gate decides `state` entries by the form rule (Claim 20).
- [ ] The journey grain yields doc § 8's rows, columns and declared values; its run
      joins the decisions of the same episode; `init` proposes it gate-clean (Claims 22,
      24, 25, 33).
- [ ] nhs's `fact_pathway_state` holds 187,301 rows with a unique key on the real emit
      (Claim 23), and its README SQL runs on the real export.
- [ ] Sprint-end compare: only the predicted moves (§ Sprint end); every published export
      peaks under 4 GiB; wall and peak within 50% of the timing log's median (Claims 1,
      28); the security-logs state-split stream materializes to the source split tables
      at three cutoffs and the tape's end (Claim 17 on real data).
- [ ] Every claim of this sprint maps to a deciding test (evidence.md); CI green.

## Contracts

Signatures and docstrings; the doc § Interface Contracts is the fuller statement and
wins on any wording difference. No default parameters on new functions; Pydantic `None`
defaults are absence detection on optional author fields (Principle 7's accepted form).

### Phase 1: `state` on source state tables

```python
# src/fabulexa_forge/config/models.py
StateSelection: TypeAlias = dict[str, PredicateValue]
"""Lifecycle name -> the states admitted (doc § 3). Entries AND-join. Checked
against the subject kind's lifecycles and each lifecycle's states at plan time
(check_state_selection); a mapping value is a PredicateValue, so a bare null,
an empty list, a repeated element and a nested not_in are refused at parse at
the entry's path, as on every predicate."""


class SourceTableDecl(StrictBaseModel):
    # ... existing fields unchanged ...
    state: StateSelection | None = None
    """The lifecycle selector of a state table (`kind` form only): the table
    holds the records selected at its horizon (doc § 5). On the `membership`
    form a set `state` is refused at parse: "`state` selects records; on a
    membership unit select with `where` over element fields" (doc § Validation
    Rules)."""


# src/fabulexa_forge/errors.py
class StateLifecycleUnknown(ExportError):
    """A `state` key is not a lifecycle of the unit's subject kind, or the kind
    is an engine kind (doc § 3). Message names the location, the key, the
    kind's lifecycles in registry order (or "runs no lifecycle") and the
    closest match when one is close (difflib, default cutoff)."""


class StateColumnAsWhereKey(ExportError):
    """A `where` key is `prop__state__<L>` (doc § 2, Claim 10), on any unit of
    any mode. Message: "{location}: select lifecycle '{L}''s state with
    `state: {{{L}: …}}`". Raised before the mode's creation-constant gate, so
    source and streaming name this error, not their not-constant error."""


# src/fabulexa_forge/exporters/selection_spine.py
def lifecycle_state_domain(
    sidecar: "Sidecar", kind: str, lifecycle: str, location: str
) -> DeclaredDomain:
    """The states a `state` entry may name, from the lifecycle registry.

    Args:
        sidecar: The emit's sidecar.
        kind: The unit's subject kind.
        lifecycle: The `state` key.
        location: The config path the refusal names.

    Returns:
        The lifecycle's states in declared order, described as "a state of
        lifecycle 'L' (type T)".

    Raises:
        StateLifecycleUnknown: `kind` is an engine kind, or `lifecycle` is not
            in `types[kind].lifecycles`.
    """


def check_state_selection(
    sidecar: "Sidecar", kind: str, selection: "StateSelection", location: str
) -> Mapping[str, TypedPredicate]:
    """The one `state` check of every mode.

    Each entry's lifecycle is resolved through lifecycle_state_domain and its
    value checked by check_predicate_value over the states as VARCHAR, so
    elements inside not_in are checked, null is never refused, and a not_in
    covering every state and null is PredicateSelectsNothing (Claim 9).

    Args:
        sidecar: The emit's sidecar.
        kind: The unit's subject kind.
        selection: The unit's `state` mapping.
        location: The unit's config path; an entry's refusal names
            `<location>.state.<lifecycle>`.

    Returns:
        Lifecycle -> the entry's typed form (the events gate's input).

    Raises:
        StateLifecycleUnknown, PredicateValueOutsideDomain,
        PredicateSelectsNothing: as named above.
    """


# src/fabulexa_forge/derivations/state_selection.py  (new)
def build_state_selected_at_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    selection: Mapping[str, "PredicateValue"],
    *,
    horizon: int | None,
) -> str:
    """The record ids selected at one horizon: the table renders' semi-join
    (doc § 5).

    A record is selected when, for every entry L: X, X admits its state in L,
    compiled by render_predicate_condition over that state as VARCHAR. With
    `horizon` None the state is the records cell `prop__state__<L>` (the
    tape's end); otherwise the tie-order as-of winner of `state__<L>` in
    `history` at or before `horizon` (NULL when none: never started). Reads
    `history` and `records__<kind>` only, so a caller that shadows base tables
    with a truncated tape gets the selection at that tape.

    Args:
        sidecar: The emit's sidecar.
        fork_path: The sole branch.
        kind: A declared type running every lifecycle in `selection`.
        selection: Lifecycle -> checked `state` value.
        horizon: The instant, or None for the records cells.

    Returns:
        A SELECT of distinct `record_id`; fan-out-free; no ORDER BY.

    Raises:
        ColumnNotFoundError: a `prop__state__<L>` column is absent (the caller
            applies the absent-key rule first on a marked bundle).
    """
```

Behaviour changes (no new public signature): the source plan resolves a state table's
`state` through `check_state_selection` and refuses `prop__state__<L>` keys with
`StateColumnAsWhereKey`; `build_state_render_sql` semi-joins `build_state_selected_at_sql`
at the render's horizon (a one-shot export: the records cells; a window or shaped
playback's `state(T)`: the truncated tape's cells, which are the as-of values); on a
marked bundle whose `prop__state__<L>` was dropped the table matches no row and the
`column-absent-from-corrupted-bundle` notice names it, as for a `where` key (doc § 11).

### Phase 2: `state` on the dimensional records grain

```python
# src/fabulexa_forge/config/models.py
class SourceDecl(StrictBaseModel):
    # ... existing fields unchanged ...
    state: StateSelection | None = None
    """Records grain only: the lifecycle selector, read at the horizon (doc § 5).
    On any other grain a set `state` is refused at parse, naming the grain's
    own predicate surface (`where` over `elem__` fields on membership; the
    journey grain's `where` over `state`, once Phase 5 lands the grain)."""
```

Behaviour changes: dimensional validation checks a records table's `state` through
`check_state_selection` at load and refuses `prop__state__<L>` keys with
`StateColumnAsWhereKey` (in `where`, `other_where` and the FK destination's `where`
wherever sprint 1 runs the value checks); the records grain semi-joins
`build_state_selected_at_sql` at its horizon (every version of a selected record renders
on a type-2 dim); the windowing reading treats a `state` selector as horizon-variant, as a
tracked `where` key (`_source_variance`, `window_delivery_class`, the key-stability
check); `fk_destination_population_sql` closes over the destination's selection at the
horizon, so a fact whose target is not selected carries NULL (Claim 15); the absent-key
rule covers `state` (doc § 11).

### Phase 3: the selection-aware fold, kind streams and stream seek

```python
# src/fabulexa_forge/derivations/state_selection.py
def build_state_selection_intervals_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    selection: Mapping[str, "PredicateValue"],
    *,
    reconcile_at: int | None,
) -> str:
    """Per records row of `kind`, the maximal spans during which it is selected
    (doc § 3, § 6).

    A record is selected at t when every entry admits its tie-order as-of state
    at t (NULL = never started), compiled through render_predicate_condition
    over that state as VARCHAR, so not_in is the exact complement and a state
    a defect put outside L's states is held by a not_in and by no positive
    value (Claim 30). With `reconcile_at` set, the records cells override
    `history` at that instant (the tape's-end reconciliation, doc § 11).
    Reads `history` and `records__<kind>` only.

    Args:
        sidecar: The emit's sidecar.
        fork_path: The sole branch.
        kind: A declared type.
        selection: Lifecycle -> checked `state` value.
        reconcile_at: The tape's-end instant at which the records cells
            override `history`, or None.

    Returns:
        A SELECT of (record_id, row_ordinal, selected_from, selected_to):
        selected_to NULL while still selected; a deactivation ends no span.
        No ORDER BY.
    """


# src/fabulexa_forge/derivations/row_state_events.py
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
    selection: Mapping[str, "PredicateValue"] | None,
) -> str:
    """(Existing docstring kept; this paragraph added.)

    With `selection` None the fold and its SQL text are exactly today's
    (tests/derivations/test_fold_sql_golden.py). With a selection, each
    records row's events are classified against its selection intervals
    (doc § 6's table): an event inside a span keeps its op; a span opening
    after creation adds a 'c' at its start carrying the after-image there; a
    span closing before deactivation adds a 'd' at its end; a deactivation
    inside a span keeps its 'd'; events outside every span are dropped. Enter
    and exit fire whatever `change_scope` says; a 'u' inside a span follows
    the change scope as today. The selected lifecycles' `state__<L>` series
    are read whatever `properties` and `change_scope` say and projected only
    when in `properties`. Within one instant the sub-event order holds, and
    inside one sub-event an enter precedes a deactivation's 'd' (Claim 29).
    A closing 'r' is classified against its after-image: selected before and
    after 'r', entering 'c', leaving 'd', neither nothing (Claim 21).

    Args:
        selection: Lifecycle -> checked `state` value, or None for no
            selection. Required keyword: every caller states it.
        (Every other argument as today.)
    """


def build_copy_ranked_row_state_events_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    change_scope: frozenset[str],
    record_identity: tuple[str, ...],
    *,
    reconcile: TapeEndReconciliation | None,
    selection: Mapping[str, "PredicateValue"] | None,
) -> str:
    """(Existing docstring kept.) `selection` is passed through to the fold;
    the copy rank is the records row's and does not read it."""


# src/fabulexa_forge/config/models.py
class KindStream(StrictBaseModel):
    # ... existing fields unchanged ...
    state: StateSelection | None = None
    """The lifecycle selector: the stream carries a record's events while it is
    selected, a 'c' when it enters and a 'd' when it leaves (doc § 6).
    MembershipStream takes no `state` (an unknown field there, refused)."""


# src/fabulexa_forge/playback/stream.py
class StreamPlayback:
    def seek(self, at_sim_time: int, end: int | None = None) -> "Iterator[StreamEvent]":
        """(Existing docstring kept; this sentence added to the state-changes
        paragraph.) A stream with a `state` selector seeds exactly the records
        selected at T, each with its image at T, and its live phase continues
        with the classified events after T, so snapshot plus later events
        equals the unseeked stream (Claim 19)."""
```

Behaviour changes: the streaming selection resolves a kind stream's `state` through
`check_state_selection` and refuses `prop__state__<L>` keys with `StateColumnAsWhereKey`;
every kind-stream fold read (`_build_stream_fold`, `_kind_stream_fold`, the
`streams_with_events` existence query) passes the stream's selection; the seek snapshot
(`_iter_kind_snapshot_events` over `build_state_at_sql`) semi-joins
`build_state_selected_at_sql` at T; every other fold caller passes `selection=None`
(playback tier 1's atom read, membership streams). The absent-key rule covers `state` on
a kind stream.

### Phase 4: source events sources and the gate

```python
# src/fabulexa_forge/config/models.py
class SourceEventSourceDecl(StrictBaseModel):
    # ... existing fields unchanged ...
    state: StateSelection | None = None
    """The lifecycle selector of a records events source (`kind` form only):
    the source logs a record's events while it is selected, `create` on
    entering and `destroy` on leaving (doc § 6). On the `membership` form a
    set `state` is refused at parse, as on SourceTableDecl."""
```

Behaviour changes: the records arm of the event log reads the fold with the source's
selection; an enter renders `create` with `[null, value]` for every audited non-NULL
value, an exit renders `destroy` with `[value, null]` for every audited non-NULL value
before it, a deactivation while selected keeps the soft-delete `update`, and
enter-then-deactivate at one instant renders `create` then the `update` at consecutive
`id`s (doc § 6's table). `_check_events_source_overlap` establishes disjointness through
a common `where` column **or** a common `state` lifecycle whose two entries are disjoint by
`predicates_disjoint` over `check_state_selection`'s typed forms (Claim 20); the refusal
message names both readings.

### Phase 5: the journey grain and `init`

```python
# src/fabulexa_forge/config/models.py
class SourceDecl(StrictBaseModel):
    grain: Literal["records", "history_point", "history_interval", "membership", "journey"]
    """The base-layer grain that drives this table's row set."""
    lifecycles: list[str] | None = None
    """Journey grain only, required there: the non-empty, duplicate-free list of
    lifecycles the journey spans (doc § 8). Refused at parse on any other grain;
    `grain: journey` refuses `property` and a missing or empty `lifecycles`. The
    journey grain's `where` keys are `lifecycle`, `state` and `run` (any other
    key refused at parse, as on the history grains)."""


# src/fabulexa_forge/errors.py
class JourneyLifecycleUnknown(ExportError):
    """A journey `lifecycles` entry is not in `types[kind].lifecycles`, or
    `kind` is not a declared type. Message names the location, the entry,
    the kind's lifecycles and the closest match."""


# src/fabulexa_forge/derivations/journey.py  (new)
def build_journey_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    lifecycles: tuple[str, ...],
    *,
    reconcile_at: int | None,
) -> str:
    """The journey relation: one row per (record, lifecycle, constant
    (state, run)) interval with run >= 1 (doc § 8, Claim 22).

    Per lifecycle, build_versioned_intervals_sql over `state__<L>` and
    `run__<L>` (run cast to BIGINT), narrowed to run >= 1 and labelled with
    the lifecycle's name; the arms are unioned. A run change opens a row even
    when the state value repeats; a lifecycle a record never started yields
    no row; the tie rule and the tape's-end closing rule are the
    versioned-intervals derivation's (doc § 11).

    Args:
        sidecar: The emit's sidecar.
        fork_path: The sole branch.
        kind: A declared type.
        lifecycles: Lifecycles of `kind`, in registry order.
        reconcile_at: As build_versioned_intervals_sql takes it.

    Returns:
        A SELECT of (fork_path, record_id, lifecycle, state, run, sim_time,
        lead_sim_time). No ORDER BY.
    """
```

Behaviour changes: dimensional validation resolves `lifecycles` against the registry
(`JourneyLifecycleUnknown`), domain-checks `where` on `lifecycle` (the grain's list),
`state` (the union of the listed lifecycles' states) and `run` (castability only), and
gives the grain its projectable surface (`fork_path`, `record_id`, `lifecycle`, `state`,
`run`, `sim_time`, `lead_sim_time`) with the history grains' structural descriptions; the
dictionary and the manifest's `enum_options` carry doc § 8's declared values for
`lifecycle` and `state` (Claim 33); the grain orders by (`record_id`, the lifecycle's
registry position, `sim_time`, `run`) and narrows `where` after interval formation; the
windowing reading classifies every column but `lead_sim_time` horizon-invariant (a `key`
over them passes `KeyColumnsStable`) and delivers the grain as it delivers
`history_interval`; FKs anchor on the record (`via: reference` from `kind`); `derived:
timestamp` and `date_ref` accept `sim_time` and `lead_sim_time`. `init --mode dimensional`
replaces `_journey_fact_stub`'s per-lifecycle stub with one `fact_<T>_journey` per type
that runs a lifecycle, over all of them in registry order, with columns `<T>_id` (an `fk`
to `dim_<T>` when T is a dimension, else `from: record_id`), `lifecycle`, `run`, `state`,
`entered_sim_time` (`from: sim_time`), `entered_at`, `left_at`, keyed
`[<T>_id, lifecycle, run, entered_sim_time]`; a name collision is written commented out.

### Phase 6: nhs and the skill

No code contract. The nhs config's nine journey tables become `fact_pathway_state` as
doc § 8 (nhs) and § Configuration write it: `source: {grain: journey, kind: patient,
lifecycles: [the nine in registry order]}`, key `[patient_id, pathway_type,
episode_number, entered_sim_time]`, columns `patient_id` (fk to `dim_patient`),
`pathway_type` (`from: lifecycle`), `episode_number` (`from: run`), `state`,
`entered_sim_time`, `entered_at`, `entered_date_key`, `exited_at`, `exited_date_key`.

## Phases

Every phase: the implementer and reviewer run `pre-commit run --files <touched>`; the
phase gate (below) runs shuffled (never `-p no:randomly`, not even for a mutant run) and
its pytest summary line is read before any commit; every phase also runs the hygiene pair
`uv run pytest -q tests/test_version_literal_hygiene.py tests/test_retired_format13_names.py`.
Every behaviour change has a fixture test (`tests/_support/sidecar_builder.py`,
`write_emit`; `tests/_support/spanning.py` for the two-lifecycle spanning world) and a
mutant killed by an assertion: the mutant edits a copy, or edits the file and restores
it, proven by `cmp` against the committed file. The phase note records the gate's minutes
and test count, the mutants and their killing assertions (file:line), and the findings
opened and closed, each sized. Each phase appends its visible changes to
`~/.claude/handoffs/s1-design/for-fold/lifecycle-selection.md` (outside the repo).

**The phase gate (every phase, sprint decision 3), about 5 min:**
`~/.claude/handoffs/control2/gate uv run pytest -n 6 -q tests/test_sql.py tests/test_notices.py tests/test_cli_corrupted_bundle.py tests/test_cli_init.py tests/test_cli_mixer.py tests/test_cli_export.py tests/test_cli_stream.py tests/_support tests/config tests/reader tests/derivations tests/exporters tests/playback tests/incremental tests/recipes tests/integration/test_clean_identity.py tests/qa/test_merge_gate.py`.
It is the union of every reader of the surfaces this sprint changes (config models and
their manifest echo, the selection spine, the fold, the dimensional validation), as the
sprint-1 lesson says; only `tests/corrupters` (untouched) and the Kafka rig stay out, and
CI runs both.

**Clean-identity golden moves (sprint decision 2).** `tests/integration/golden/clean_identity/{spanning,spanning-rejoin}.json`
moves in exactly three phases, each re-captured in that phase with the moved entries
named in the phase note and every other entry byte-equal:
- Phase 1: `export-source` and `drip-source` (`source-manifest.json`: every `tables`
  entry gains `state: null`; the drip's `.fabulexa-forge-cursor.json` fingerprint).
- Phase 2: `export-dimensional`, `export-dimensional-grains`, `drip-dimensional`
  (`dimensional-manifest.json`: every table's `source` gains `state: null`; the drip
  cursor's fingerprint).
- Phase 4: `export-source`, `drip-source` again (every `events.sources` entry gains
  `state: null`; the cursor).
- Phase 5: `export-dimensional`, `export-dimensional-grains`, `drip-dimensional` again
  (`source` gains `lifecycles: null`; the cursor) and `init-dimensional`
  (`dimensional.yaml`: the per-lifecycle stubs become `fact_customer_journey` and
  `fact_order_journey`).
Phase 3 moves no golden entry (streams write no manifest; the fold's SQL with
`selection=None` is pinned unchanged). Any other moved entry is a defect fixed in the
phase.

### Phase 1: `state` on source state tables

**Delivers:** `StateSelection` and `SourceTableDecl.state` with the membership-form
refusal; `StateLifecycleUnknown`, `StateColumnAsWhereKey`; `lifecycle_state_domain`,
`check_state_selection`; `build_state_selected_at_sql`; source state tables selected at
their horizon (one-shot, incremental window, shaped playback `state(T)`); the source key
gate's `StateColumnAsWhereKey`; the absent-key rule over `state`.
**Claims:** 9 (S2 part), 10 (source), 11 (source + parse), 13 (source), 14 (source), 34
(source).
**Demo:** a two-lifecycle fixture; `ed_patients` / `inpatients`-style split tables (one
positive, one `{not_in: X}`) export disjoint rows whose union is the kind at the tape's
end; the same at a window cutoff where one record has moved; `arived` refused with the
declared states and "Did you mean 'arrived'?"; `prop__state__<L>` in `where` refused
naming `state`.
**Contracts:** Phase 1 above.
**Steps:** `source → author (1 group)`.
**Estimate:** 55 min.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/config/models.py` |
| Modify | `src/fabulexa_forge/errors.py` |
| Modify | `src/fabulexa_forge/exporters/selection_spine.py` |
| Create | `src/fabulexa_forge/derivations/state_selection.py` |
| Modify | `src/fabulexa_forge/derivations/__init__.py` |
| Modify | `src/fabulexa_forge/exporters/source/plan.py` |
| Modify | `src/fabulexa_forge/exporters/source/renders.py` |
| Modify | `tests/integration/golden/clean_identity/spanning.json` |
| Modify | `tests/integration/golden/clean_identity/spanning-rejoin.json` |
| Create | `tests/config/test_state_selection.py` |
| Create | `tests/derivations/test_state_selected_at.py` |
| Create | `tests/exporters/test_state_checks.py` |
| Create | `tests/exporters/source/test_state_tables.py` |
| Create | `docs/sprints/lifecycle-selection/demos/phase_1_source_state_tables.py` |

**Tests:**
- Parse: `state` on a `kind` table loads; on a `membership` table refused with the doc's
  message at the field's path; a bare `null` entry value refused with "write `[null]`".
- `check_state_selection`: an unknown lifecycle, an engine kind and a lifecycle of
  another type each raise `StateLifecycleUnknown` naming the kind's lifecycles and the
  close match; an element outside L's states raises `PredicateValueOutsideDomain`
  naming L's states (inside `not_in` too); `[null]` accepted; `{not_in: [every state,
  null]}` raises `PredicateSelectsNothing` (Claim 9); mutant: skip the not_in elements —
  killed.
- `StateColumnAsWhereKey` on a source state table and a source junction's owner side,
  before the not-constant error; mutant: the gate after the constant check — killed by
  the error-class assertion. (The source key gate is shared by every source unit; Phase 4
  tests the events source once its `state` lands.)
- `build_state_selected_at_sql` on a `write_emit` fixture (a late start, a re-entry, a
  never-started record, a terminal): at the tape's end (cells) and at three horizons
  (history as-of), for `[a, b]`, `{not_in: [a]}`, `{not_in: [a, null]}`, `[null]`, and
  two lifecycles AND-joined; mutant: read the cells at every horizon — killed.
- Source state tables split by X and `{not_in: X}` hold disjoint rows whose union is the
  kind at the horizon, one-shot (cells), under the incremental driver (a record moving
  between two cutoffs leaves one table and appears in its sibling's later snapshot;
  Claim 14) and under shaped playback `state(T)`; a selected record deactivated at or
  before the horizon renders `active = false`; mutant: select at the tape's end in a
  window — killed.
- Absent column: a marked bundle whose `prop__state__<L>` a `schema_drift` dropped gives
  an empty table and the `column-absent-from-corrupted-bundle` notice naming the unit; an
  unmarked bundle missing the column refuses as an absent `where` key does (Claim 34,
  source table).
- Golden: the spanning goldens re-captured; only Phase 1's named entries moved.
- Existing tests that must still pass: the whole phase gate.

### Phase 2: `state` on the dimensional records grain

**Delivers:** `SourceDecl.state` (records grain only); `StateColumnAsWhereKey` in
dimensional; the records grain at its horizon; windowing reading; FK closure; the
absent-key rule; the four test files that keyed a dimensional `where` on
`prop__state__<L>` moved to `state:`.
**Claims:** 10 (dimensional), 11 (dimensional parse), 13 (dimensional), 14 (dimensional),
15, 34 (dimensional).
**Demo:** a type-1 dim `dim_open_order` with `state: {fulfilment: {not_in: [delivered,
cancelled]}}`, a fact whose FK into it is NULL for a delivered order; the same config
under the incremental driver at two cutoffs (the dim is a snapshot, the order moves out);
`where: {prop__state__fulfilment: …}` refused naming `state`.
**Contracts:** Phase 2 above.
**Steps:** `source → migrate (fan-out, 3 files) → author (1 group)`.
**Estimate:** 50 min.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/config/models.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/validation.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/grains.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/windowing.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/populations.py` |
| Modify | `tests/exporters/dimensional/_spanning.py` |
| Modify | `tests/exporters/dimensional/test_scd.py` |
| Modify | `tests/exporters/dimensional/test_windowing.py` |
| Modify | `tests/exporters/dimensional/test_validation.py` |
| Modify | `tests/exporters/test_state_checks.py` |
| Modify | `tests/integration/golden/clean_identity/spanning.json` |
| Modify | `tests/integration/golden/clean_identity/spanning-rejoin.json` |
| Create | `tests/exporters/dimensional/test_records_state.py` |
| Create | `docs/sprints/lifecycle-selection/demos/phase_2_dimensional_records_state.py` |

**Tests:**
- Migrate (intent kept): `_spanning.py:47` `where: {prop__state__loyalty: gold}`,
  `test_scd.py:1878`, `test_windowing.py:170` and `:562` become `state: {L: v}`; every
  assertion unchanged (the reading at the horizon is the same).
- Author (intent changes): `test_validation.py:937-943` and `:1052` checked a
  `prop__state__<L>` `where` against the declared states; they become a `state` entry's
  `PredicateValueOutsideDomain` and a `prop__state__<L>` key's `StateColumnAsWhereKey`.
- `state` on `history_point`, `history_interval` and `membership` grains refused at parse
  naming the grain's own surface (Claim 11).
- A type-1 dim, a type-2 dim (every version of a selected record renders; mutant: select
  versions, not records — killed) and a fact over records with `state`, at the tape's end
  and at a window cutoff (Claim 13); the windowing reading classifies the table
  horizon-variant and the incremental driver delivers it as a snapshot (Claim 14; mutant:
  `_source_variance` ignores `state` — killed).
- FK closure: a fact's FK into a state-selected dim is NULL for a target unselected at the
  horizon and set for a selected one (Claim 15; mutant: population without the selection —
  killed).
- Absent column on a marked bundle: the table is empty, every FK into it NULL, the notice
  names it (Claim 34, dimensional).
- `tests/exporters/test_state_checks.py` gains the dimensional cases of the cross-mode
  checks (one error per condition in source and dimensional).
- Golden: Phase 2's named entries moved, nothing else.

### Phase 3: the selection-aware fold, kind streams and stream seek

**Delivers:** `build_state_selection_intervals_sql`; the fold's required `selection`
keyword and its classification (enter, exit, sub-event order, ties, `r`, out-of-domain
states) and the copy-ranked wrapper's pass-through; every existing fold call site states
`selection=None` (codemod); `KindStream.state`; streaming's `StateColumnAsWhereKey`; kind
streams with enter / exit; stream playback's seek snapshot at T.
**Claims:** 10 (streaming), 16, 17, 19, 21, 29, 30, 34 (streams).
**Demo:** two topics split by `state` over one lifecycle on the doc's Evidence fixture (a
deactivating terminal, a late start, a re-entry, a run restart, a never-started record):
the `c` / `u` / `d` sequence per topic; materialized at every T equal to the source split
tables at T; `seek(T)` snapshot holds the records selected at T and snapshot plus tail
equals the unseeked topic.
**Contracts:** Phase 3 above.
**Steps:** `source → migrate (codemod, 12 files) → author (2 groups)`.
**Estimate:** 75 min.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/derivations/state_selection.py` |
| Modify | `src/fabulexa_forge/derivations/row_state_events.py` |
| Modify | `src/fabulexa_forge/derivations/__init__.py` |
| Modify | `src/fabulexa_forge/config/models.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/selection.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `src/fabulexa_forge/exporters/source/events.py` |
| Modify | `src/fabulexa_forge/playback/events.py` |
| Modify | `src/fabulexa_forge/playback/stream.py` |
| Modify | `tests/_support/fold_order.py` |
| Modify | `tests/derivations/_fold_emits.py` |
| Modify | `tests/derivations/test_any_kind_pair.py` |
| Modify | `tests/derivations/test_as_of_rule.py` |
| Modify | `tests/derivations/test_copy_rank.py` |
| Modify | `tests/derivations/test_fold_identity.py` |
| Modify | `tests/derivations/test_fold_keywords.py` |
| Modify | `tests/derivations/test_fold_row_grain.py` |
| Modify | `tests/derivations/test_fold_sql_golden.py` |
| Modify | `tests/derivations/test_reconciliation.py` |
| Modify | `tests/derivations/test_row_state_events.py` |
| Modify | `tests/derivations/test_tie_expansion.py` |
| Modify | `tests/exporters/test_state_checks.py` |
| Create | `tests/derivations/test_state_selection_fold.py` |
| Create | `tests/exporters/streaming/test_state_split_streams.py` |
| Create | `tests/playback/test_stream_seek_state.py` |
| Create | `docs/sprints/lifecycle-selection/demos/phase_3_state_split_streams.py` |

(`source/events.py` and `playback/events.py` change only to state `selection=None` at
their fold calls; Phase 4 gives `events.py` its selection.)

**Tests:**
- Codemod (one uniform transform): every `build_row_state_events_sql(...)` and
  `build_copy_ranked_row_state_events_sql(...)` call in the 12 files gains
  `selection=None`; every assertion unchanged; `test_fold_sql_golden.py` passes unedited
  in its golden (Claim 1's in-repo half: the fold's SQL text without a selection).
- Author group A, the derivation and the fold (`test_state_selection_fold.py`): selection
  intervals on the Evidence fixture under the spike's six forms equal the as-of selection
  at every instant (mutants: no exit at deactivation; no previous-flag — both killed);
  doc § 6's table row by row, `c` then `d` at one instant on enter-and-deactivate
  (Claim 16); enter and exit under `only` / `ignore` scopes that exclude `state__<L>` and
  under a projection without it (mutant: classify only in-scope events — killed); a
  corrupted-bundle tie leaving and re-entering renders `d` then `c`, entering and leaving
  `c` then `d` (Claim 29; mutant: enter after the deactivation's `d` — killed); a tape's-end
  `r` renders `r` / `c` / `d` / nothing by the selection before and after (Claim 21); a
  mutated state outside L's states is held by `{not_in: X}` and by no positive split
  (Claim 30); with `selection=None` the fold rows equal today's on the same fixture.
- Author group B, the stream and playback (`test_state_split_streams.py`,
  `test_stream_seek_state.py`): a kind stream with `state` emits the fold's classified
  events (Claim 16 end to end); materializing each split topic to T (upsert on `c` / `u`,
  delete on `d`) equals the live rows of the same split's source state table at T
  (Phase 1's shaped `state(T)`) at every T and at the tape's end, on a clean and on a
  corrupted fixture with a tie and an `r` (Claim 17; mutant: drop the exit `d` — killed);
  the comparison is one helper the sprint-end real-emit checker also runs; `seek(T)`
  holds the records selected at T and snapshot plus tail equals the unseeked stream
  (Claim 19; mutant: the snapshot unselected — killed); `prop__state__<L>` in a stream's
  `where` raises `StateColumnAsWhereKey` (Claim 10 streaming, added to
  `test_state_checks.py`); a marked bundle with the state column dropped gives an empty
  topic and the notice (Claim 34, streams); `state` on a membership stream refused at
  parse.
- Golden: no clean-identity entry moves.

**Planned session boundary:** the implementing session stops after Phase 3's commit,
rewrites its handoff, and a fresh session continues from Phase 4 (sprint 1 needed one
after its third phase; sprint decision 8).

### Phase 4: source events sources and the gate

**Delivers:** `SourceEventSourceDecl.state`; the records arm of the event log over the
selected fold with enter = `create`, exit = `destroy`; the gate's `state` entries.
**Claims:** 18, 20, 34 (events sources).
**Demo:** an `audit_log` with `EdPatient` and `Inpatient` sources split by one lifecycle:
a move between them is a `destroy` in one and a `create` in the other at one instant; the
same log under the incremental driver keeps every `id`; two overlapping `state` sources
refused naming both.
**Contracts:** Phase 4 above.
**Steps:** none (single implementer).
**Estimate:** 45 min.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/config/models.py` |
| Modify | `src/fabulexa_forge/exporters/source/plan.py` |
| Modify | `src/fabulexa_forge/exporters/source/events.py` |
| Modify | `tests/exporters/source/test_events_gate_forms.py` |
| Modify | `tests/exporters/test_state_checks.py` |
| Modify | `tests/integration/golden/clean_identity/spanning.json` |
| Modify | `tests/integration/golden/clean_identity/spanning-rejoin.json` |
| Create | `tests/exporters/source/test_state_events_sources.py` |
| Create | `docs/sprints/lifecycle-selection/demos/phase_4_events_sources.py` |

**Tests:**
- Doc § 6's table in the source log's `event` column with the `[null, value]` /
  `[value, null]` changesets (Claim 18; mutant: exit as `update` — killed);
  enter-then-deactivate at one instant renders `create` then the deactivation `update` at
  consecutive `id`s.
- Prefix stability: the log over the whole tape and the log under the incremental
  driver's windows give every event the same `id`; a stream's `seq` is the same under a
  later entry point (Claim 18's second half; mutant: classify against the tape's-end
  selection — killed).
- Gate: two records sources of one kind split by `[a]` and `{not_in: [a]}` on one
  lifecycle pass; `{not_in: [a]}` with `{not_in: [b]}` and `[a, null]` with `[b, null]`
  are refused; a pair disjoint by a `where` column and overlapping in `state` passes
  (Claim 20; mutant: the gate ignores `state` — killed at the passing pair).
- `state` on a membership events source refused at parse; `prop__state__<L>` in a
  records events source's `where` raises `StateColumnAsWhereKey` (Claim 10, added to
  `tests/exporters/test_state_checks.py`); the absent-key rule on a records events source
  (Claim 34, events sources).
- Golden: Phase 4's named entries moved, nothing else.

### Phase 5: the journey grain and `init`

**Delivers:** `grain: journey`, `SourceDecl.lifecycles`, `JourneyLifecycleUnknown`,
`build_journey_sql`; the grain's columns, declared values, `where`, order, key stability,
delivery class and FK anchor; `init`'s `fact_<T>_journey`.
**Claims:** 22, 24, 25, 33.
**Demo:** a journey fact over the spanning world's two-lifecycle type (or a fixture type
running two lifecycles): its rows with run, the re-entry and run restart rows, no row for
a never-started lifecycle; its dictionary's declared `lifecycle` and `state` values; the
join to `engine__decision` on (record, lifecycle, run); `init`'s proposal exported
unedited.
**Contracts:** Phase 5 above.
**Steps:** `source → author (2 groups)`.
**Estimate:** 55 min.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/config/models.py` |
| Modify | `src/fabulexa_forge/errors.py` |
| Create | `src/fabulexa_forge/derivations/journey.py` |
| Modify | `src/fabulexa_forge/derivations/__init__.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/validation.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/grains.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/windowing.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/columns.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/init.py` |
| Modify | `tests/exporters/dimensional/test_init.py` |
| Modify | `tests/integration/golden/clean_identity/spanning.json` |
| Modify | `tests/integration/golden/clean_identity/spanning-rejoin.json` |
| Create | `tests/derivations/test_journey.py` |
| Create | `tests/exporters/dimensional/test_journey_grain.py` |
| Create | `docs/sprints/lifecycle-selection/demos/phase_5_journey_grain.py` |

(`columns.py` is listed for the structural-description and `derived` / `date_ref` source
channels if they live there; the source step confirms by cclsp and the phase note
records it.)

**Tests:**
- Author group A (`test_journey.py`, the relation): doc § 8's condition table row by
  row on a `write_emit` fixture: never started (no row), start, transition, re-entry of
  the same state (no boundary), terminal open until restart, restart with the same state
  value (a new row; mutant: intervals over `state__<L>` alone — killed), finish-and-restart
  at one instant, deactivation while running (`lead_sim_time` NULL); run ≥ 1 only (mutant:
  keep run 0 — killed); two lifecycles unioned and ordered by registry position whatever
  the config's list order (Claim 22); a corrupted tie gives the zero-length interval of
  doc § 11.
- Author group B (`test_journey_grain.py`, the grain): parse refusals (missing / empty /
  repeated `lifecycles`, `property` on journey, `lifecycles` on another grain, `state` on
  journey, a `where` key other than `lifecycle` / `state` / `run`);
  `JourneyLifecycleUnknown` with the close match; `where: {state: {not_in: […]}}`
  domain-checked over the union of states and narrowing after formation; the dictionary
  and manifest `enum_options` for `lifecycle` (registry order, the lifecycle descriptions)
  and `state` (first-occurrence order; a gloss only where the declaring lifecycles agree;
  mutant: gloss from the first lifecycle always — killed) (Claim 33); a `key` over
  (`record_id`, `lifecycle`, `run`, `sim_time`) passes `KeyColumnsStable` and one with
  `lead_sim_time` is refused; the incremental delivery class equals `history_interval`'s;
  an FK `via: reference` from the record; the journey row's (record, lifecycle, run) joins
  every `engine__decision` row of the same episode whose run has a `history` row
  (Claim 24).
- `init` (`test_init.py`): `test_journey_facts_follow_the_types_lifecycle_order` and its
  neighbours rewritten to one `fact_<T>_journey` per lifecycle-bearing type, its columns,
  key and FK; the unedited proposal exports gate-clean (Claim 25; mutant: one stub per
  lifecycle — killed).
- Golden: Phase 5's named entries moved, nothing else.

### Phase 6: nhs `fact_pathway_state` and the skill

**Delivers:** nhs's `dimensional.yaml` with `fact_pathway_state` in place of the nine
journey facts (header tables, decision log and teaching notes rewritten); the nhs
`README.md` and `README-overlay.md` passages, tables and SQL that name the nine tables or
their NULL-state rows rewritten to `fact_pathway_state` (`pathway_type`,
`episode_number`; the 187,301-row count and the per-lifecycle counts from the config
header); the export-config skill's text this sprint makes wrong (`init`'s per-lifecycle
proposal at line 122 and the lifecycle-timeline rule near line 539) rewritten, plus the
`state` selector and the journey grain where the skill lists grains and selectors.
**Claims:** 23 (fixture half: the config loads and the R1-R6 guard of
`tests/recipes/test_example_configs.py` passes over the rewritten README and overlay;
the real half at sprint end).
**Demo:** load `docs/examples/nhs/dimensional.yaml`; the nine journey tables are gone and
`fact_pathway_state` is declared with its key; the same config's journey table exported
on a fixture emit with a patient type running three lifecycles.
**Contracts:** none (config and docs).
**Steps:** none.
**Estimate:** 25 min.

**Files:**
| Action | File |
|--------|------|
| Modify | `docs/examples/nhs/dimensional.yaml` |
| Modify | `docs/examples/nhs/README.md` |
| Modify | `docs/examples/nhs/README-overlay.md` |
| Modify | `.claude/skills/export-config/SKILL.md` |
| Create | `docs/sprints/lifecycle-selection/demos/phase_6_nhs_pathway_state.py` |

**Tests:**
- `tests/recipes/test_example_configs.py` passes unedited (R1 loads the config; R6 reads
  every `table.column` token of the rewritten README and overlay against it).
- The demo's fixture export of `fact_pathway_state` holds one row per (patient,
  lifecycle, state, run) interval with run ≥ 1 and a unique key.
- Existing tests that must still pass: the whole phase gate.

### Phase 7: Cleanup

**Delivers:** the small findings of the sprint's touched code and its phase reviews,
time-boxed at 70 min (15% of the 7.75 h estimate); each with a fixture test and a mutant
killed when it changes behaviour, clean output byte-identical, no escalation kind. What
does not fit is filed as medium.
Known candidate at planning: `errors.py` `StreamWhereColumnUnresolved`'s docstring quotes
a message the code no longer raises ("is not a payload property of kind…"; the raised
text is "is not a records column of kind '…' that row selection can read"), small,
pre-existing, Phase 3 touches the streaming key gate (finding F2). The phase reviews add
theirs.
**Demo:** each fixed finding's behaviour on a fixture, one block per finding.
**Steps:** none.
**Estimate:** 70 min.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/errors.py` |
| Create | `docs/sprints/lifecycle-selection/demos/phase_7_cleanup.py` |

Further files are those of the findings the reviews name; the phase note lists each with
its commit.

### Sprint end (not a code phase)

Heavy runs, each once, each under `~/.claude/handoffs/control2/gate --exclusive` (the
kit gates each world itself: run it bare), each recording wall, peak and THP
(`cat /sys/kernel/mm/transparent_hugepage/enabled`), each against the timing log's median
for the same run (`cd ~/projects/leos_claude_starter/tools && python3 -m factory timings`,
read only); a move past 50% is fixed in the sprint, under 50% a vault finding with the
numbers. About 90 min with the review.

1. **Sprint review** (`/review-sprint`, then a reviewer agent over the whole diff,
   listing each file it read and citing each claim's deciding test by file and line).
2. **The compare** (Claims 1, 28). Capture at `baseline_sha` 146a515 in a detached
   worktree `~/projects/worktrees/s2-baseline-146a515` (`uv sync --all-extras`):
   `REPO=/home/leo/projects/worktrees/s2-baseline-146a515 ~/.claude/handoffs/s5-design/clean-identity/run_all.sh capture ~/.claude/handoffs/s1-design/compare/s2-baseline`,
   then `REPO=/home/leo/projects/worktrees/lifecycle-selection ~/.claude/handoffs/s5-design/clean-identity/run_all.sh compare ~/.claude/handoffs/s1-design/compare/s2-baseline`.
   **Predicted (22 runs; kit exit 1 by design):**
   - 6 base (nhs, parent-child, retail, ride-sharing, ride-sharing-marketplace,
     security-logs) and 5 stream (nhs, retail, ride-sharing, ride-sharing-marketplace,
     security-logs): `match`.
   - 5 source (nhs, retail, ride-sharing, ride-sharing-marketplace, security-logs):
     `DIFFERS`, `source-manifest.json` the only differing file: every `tables` and
     `events.sources` entry of the echo gains `state: null`. Exit code and notices equal.
   - 5 dimensional (retail, ride-sharing, ride-sharing-marketplace, saas-billing,
     security-logs): `DIFFERS`, `dimensional-manifest.json` the only differing file: every
     table's `source` gains `state: null` and `lifecycles: null`.
   - nhs dimensional: `DIFFERS` by exactly: the nine tables `fact_patient_intake_state`,
     `fact_ed_attendance_state`, `fact_inpatient_spell_state`,
     `fact_outpatient_pathway_state`, `fact_diagnostic_request_state`,
     `fact_cancer_pathway_state`, `fact_surgical_pathway_state`,
     `fact_post_discharge_followup_state`, `fact_fft_survey_state` (311,149 rows) gone;
     `fact_pathway_state` new, 187,301 rows (the nine tables' rows with a state: 34,992,
     43,140, 16,031, 25,262, 27,246, 17,493, 10,074, 8,412, 4,651); the readme and the
     data dictionary lose the nine tables' entries and gain `fact_pathway_state`'s (its
     `pathway_type` and `state` columns with declared values); the manifest's table list,
     row counts and `config` echo (the nine tables' declarations replaced, and every
     table's `source` gains `state` and `lifecycles`). Every other table byte-identical.
   Any other difference is a defect fixed in the sprint.
3. **The manifest echo check** (Decision 26), configs only, no gate, under `timeout 300`:
   extend `~/.claude/handoffs/s1-design/compare/echo_check.py` (sprint 1's) to source
   configs. For each published dimensional and source config and every dimensional and
   source recipe config, dump the validated model's echo in the baseline tree and in the
   sprint tree, apply the predicted move to the baseline dump (source: `state: None` on
   every `tables` and `events.sources` entry; dimensional: `state: None` and
   `lifecycles: None` on every `source`), assert equality. nhs's dimensional echo is
   checked on the baseline config text, which loads in both trees (its nine
   `history_interval` tables stay legal). First on two recipe configs with a mutant (the
   move forgets `events.sources`) killed.
4. **Real-emit runs** (doc § Proposed sprint cut; Claims 17, 23, 28), each first run with
   the same command on a synthetic emit (the spanning world written by
   `tests/_support/spanning.py` to a scratch dir) with a mutant killed, then once on the
   4a284c048 emit. Scripts and scratch configs live in
   `~/.claude/handoffs/s1-design/real-emit/` (outside the repo):
   - **nhs dimensional**: `fabulexa-forge export` of `docs/examples/nhs/dimensional.yaml`
     to a scratch DuckDB; `fact_pathway_state` holds 187,301 rows and (`patient_id`,
     `pathway_type`, `episode_number`, `entered_sim_time`) is unique (Claim 23; synthetic
     mutant: the key without `episode_number` reports a duplicate on the fixture's run
     restart); then on that export `tools/qa/run_gates.sh`, `tools/qa/readme_sql.py` over
     the nhs README and overlay SQL, and `tools/qa/profile.py` to regenerate
     `docs/qa/merge-gate/profiles/nhs/dimensional.md`. Wall and peak against the median
     (7 s, 0.44 GiB).
   - **nhs corrupted**: `fabulexa-forge corrupt` with `docs/examples/nhs/corrupt.yaml`,
     then the dimensional export of the corrupted bundle; its `fact_pathway_state` row
     count against the clean one gives the number `corrupt.yaml`'s comment states
     (sprint decision 9). Exit 0 required.
   - **security-logs state split**: a scratch stream config with two kind streams over
     `host`, `state: {session_developer: [session_active]}` and
     `state: {session_developer: {not_in: [session_active]}}`, and the matching source
     config's two state tables; the stream exported to JSONL; the Phase 3 comparison helper
     materializes each topic at three cutoffs (a quarter, half and three quarters of the
     tape) and at the tape's end and compares with the source split tables at the same
     horizons (shaped playback `state(T)`), zero mismatches (Claim 17; synthetic mutant:
     drop exit events — killed). Peak under 4 GiB; wall and peak beside the
     security-logs stream median (5 s, 0.75 GiB) for reference.
5. **Sprint-end doc commit** from those outputs: `docs/examples/nhs/corrupt.yaml`'s
   comment (`fact_inpatient_spell_state` is 86 rows short → `fact_pathway_state`'s measured
   shortfall), `docs/qa/merge-gate/profiles/nhs/dimensional.md` (regenerated) and the
   journey passages of `docs/qa/merge-gate/domain-reading.md` (lines 80 and 85: the one
   table, no NULL-state rows).
6. **Demos twice**, **evidence.md** (claims to deciding tests, file:line; the compare,
   echo and real-emit results; findings opened and closed), the for-fold note complete,
   then "Control session: READY FOR CI <sha>". CI on the PR (make check in six shards,
   the Kafka rig) is the integration check; no local `make check`.

## Agent rules (every agent prompt carries these)

- Navigation is cclsp-first (`.claude/worker-protocol.md`); never grep a symbol in `.py`.
- Never write a bare base-format version literal in a test or source file; compare
  against `SUPPORTED_BASE_FORMAT_VERSION`.
- A background gate reports make's or pytest's own exit code, never a trailing echo's;
  read pytest's summary line before any commit. Single scripts run under `timeout 300`;
  a timeout is a failure to diagnose.
- Area suites and mutant runs are shuffled; never `-p no:randomly` (sprint 1 had a
  breach in a mutant run).
- Parallel agents get disjoint file lists. Kill by PID, never `pkill -f`. `rm` only a
  literal path or `"${VAR:?}"` set in the same command, never a command substitution,
  never chained after another command.
- Real emits only under `~/.claude/handoffs/control2/gate --exclusive`, only at sprint
  end; `gate make check` is not run locally. Never `flock` the lock files. Real composite
  emits come only from `~/.cache/forge-control/emits/4a284c048` (built at the freeze
  tag); never write in `~/projects/fabulexa_composite` or its worktrees.
- Phase reviews list each file of the diff they read and cite each claim's deciding test
  by file and line; an approval without the list is re-run.
- Mutant checks edit a copy, or edit and restore the file, proven by `cmp`.
- A DuckDB cursor does not inherit its connection's time zone; set it on the cursor.
- Do not push, merge or tag. Do not write in `~/projects/leos_claude_starter`.

## Sprint decisions

1. **Every phase's new derivation lands with its first source caller.** Options: the
   doc's order (grammar alone, then table renders, then the derivation and fold, then
   streams, then events sources); renders first, each phase carrying the derivation it
   reads. The doc's order leaves the fold's `selection` without a caller for a phase and
   `state` parsed on units no mode renders yet. Chosen: Phase 1 brings
   `build_state_selected_at_sql` with source tables, Phase 3 the intervals and the fold
   with kind streams, Phase 5 the journey relation with its grain. Lost: nothing; the
   doc's phases 1-2 and 3-4 are each one phase here, split by mode instead (sprint
   decision 2). *Would change:* a derivation two modes need in one phase.
2. **Each model gains `state` in the phase whose render reads it.** Options: every field
   in Phase 1 (one golden move, but source events sources and kind streams would accept
   a `state` they ignore for two and three phases); per phase. Chosen: per phase, so no
   commit accepts a selector it does not apply. Cost: the clean-identity golden moves in
   Phases 1, 2, 4 and 5, each move predicted per entry above. *Would change:* the golden
   proving costly to re-capture; it is two JSON files and the kit's own re-capture.
3. **One gate set for every phase: the union of every reader's suites** (about 5 min at
   `-n 6`). Options: per-phase area sets (sprint 1's plan, which missed `test_cli_mixer`
   and the clean-identity goldens and cost four fix cycles); the union every phase. Every
   phase here changes a shared surface (the config models and their echo, the spine, the
   fold, dimensional validation), so the union is the honest set. Only
   `tests/corrupters` (no corrupter changes) and the Kafka rig stay out. *Would change:*
   a phase that touches one leaf module.
4. **The fold's `selection` is a required keyword; existing callers migrate by codemod.**
   Options: a `None` default (no migration, but the fold-keywords sprint made the fold's
   keywords required so no caller forgets one); a separate selection-aware wrapper (it
   could not see state changes the change scope drops, doc § 6); a required keyword. The
   12 test files take one uniform transform (`selection=None`), so a codemod. Archived
   sprint demos that call the fold (`docs/sprints/bounded-stream-engine`,
   `playback-selection-surface`) are not migrated (the filed archived-demo finding).
5. **`StateSelectorNotAdmitted` is a parse-time message, not an error class.** The doc's
   § 3 names the condition; its § Validation Rules makes it a parse-time `ValueError`
   (surfaced as a config error at load, at the field's path), like the retired-field and
   bare-null refusals. `StateLifecycleUnknown`, `StateColumnAsWhereKey` and
   `JourneyLifecycleUnknown` are plan-time and get classes beside sprint 1's
   `PredicateValueOutsideDomain`.
6. **`StateColumnAsWhereKey` runs before each mode's creation-constant gate.** Claim 10
   says every mode refuses the key with that error; source and streaming would otherwise
   raise their not-constant error first. Lands with each mode's `state` (Phase 1 source,
   Phase 2 dimensional, Phase 3 streaming), so the message never names a form the mode
   lacks (cut decision 1's reasoning).
7. **Claim 17's comparison is written once.** Phase 3's fixture test and the sprint-end
   security-logs checker call the same comparison (materialize a topic to T; compare with
   the source split table at T from shaped playback `state(T)`), so the real run tests
   the code the fixture proved, not a second implementation.
8. **A planned session boundary after Phase 3.** Sprint 1 needed a context handoff after
   its third phase; Phases 1-3 here read the widest surfaces. The implementing session
   stops at Phase 3's commit with its handoff written.
9. **Numbers that need a real emit are written at sprint end from the heavy runs.** The
   `corrupt.yaml` comment's shortfall, the nhs QA profile and `domain-reading.md`'s
   journey counts come from the nhs runs, not estimates. Phase 6's README and overlay use
   counts already measured (the config header's per-lifecycle rows; 187,301 in the doc);
   their SQL runs on the real export at sprint end (`readme_sql.py`), and a failure is a
   sprint fix.
10. **No recipes this sprint.** The recipe fixture world (`tests/recipes/_recipe_fixture.py`)
    runs no lifecycle; giving it one changes the base recipes' outputs. The cut assigns no
    recipe to this sprint; finding F1 proposes them.
11. **The export-config skill changes in Phase 6, limited to what this sprint makes wrong
    or adds** (cut decision 7's reasoning): `init`'s proposal text, the lifecycle-timeline
    rule, and one entry each for `state` and the journey grain. Canonical architecture
    docs wait for the fold.

12. **The journey grain runs one part per lifecycle, lifecycle-major (control ruling at sprint end).**
    The sprint-end measurement put nhs dimensional's peak at 0.74 GiB against the 0.44 GiB median (+68%):
    one query unioning one arm per lifecycle made DuckDB build every arm at once. Options: (1) stage each
    arm in a writable scratch database through every executor, keeping record-major order; (2) a
    multi-part spec run one part at a time and appended, with the journey grain ordered lifecycle
    (registry order), record_id, run, raw entered sim_time. Option 1 lost: about 3 h of scratch staging
    through every executor to keep an order nobody reads yet (the grain is new this sprint). Per-lifecycle
    nhs tables stay out (ruling 13). Result: 0.41 GiB, 6.91 s on the final tree. An `fk` into a
    journey-grain table is refused (`FkIntoJourneyTable`): its population would rebuild the union, and a
    journey row is an interval, not a record. Would change the call: a consumer that needs record-major
    order, or a DuckDB that schedules union arms by memory.

## What Doesn't Change

- `Target.where` and every corrupter (S4).
- Base mode: no predicate.
- Membership units take no `state` (doc Decision 6); their element-column `where` (sprint
  1) is unchanged.
- The creation-constant gate on every source and streaming `where` key over records, and
  on the owner side of every membership unit.
- `history_interval` over `state__<L>`: a generic tracked-property interval, run-0 spans
  included; not the journey grain.
- Playback tier 1 (atoms are table identity; its fold read passes `selection=None`).
- The fold's SQL text and rows with `selection=None`; every unsplit stream, event log and
  table; delivery classes; `seq` / `id` numbering rules; determinism; elections; the
  rendering authority's SQL for scalars and lists.
- `via: value` (sprint 3).

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/config/models.py` | `StateSelection`; `state` on `SourceTableDecl` (P1), `SourceDecl` (P2), `KindStream` (P3), `SourceEventSourceDecl` (P4); `grain: journey`, `lifecycles` (P5) |
| `src/fabulexa_forge/errors.py` | `StateLifecycleUnknown`, `StateColumnAsWhereKey` (P1); `JourneyLifecycleUnknown` (P5); cleanup docstring (P7) |
| `src/fabulexa_forge/exporters/selection_spine.py` | `lifecycle_state_domain`, `check_state_selection` |
| `src/fabulexa_forge/derivations/state_selection.py` | new: `build_state_selected_at_sql` (P1), `build_state_selection_intervals_sql` (P3) |
| `src/fabulexa_forge/derivations/row_state_events.py` | the fold's `selection` and the copy-ranked wrapper's pass-through |
| `src/fabulexa_forge/derivations/journey.py` | new: `build_journey_sql` |
| `src/fabulexa_forge/derivations/__init__.py` | exports |
| `src/fabulexa_forge/exporters/source/plan.py` | `state` checks, `StateColumnAsWhereKey`, gate `state` entries |
| `src/fabulexa_forge/exporters/source/renders.py` | state table selection at the horizon |
| `src/fabulexa_forge/exporters/source/events.py` | records arm over the selected fold; `create` / `destroy` on enter / exit |
| `src/fabulexa_forge/exporters/streaming/selection.py`, `engine.py` | kind-stream `state`; fold reads pass the selection; seek snapshot selection |
| `src/fabulexa_forge/playback/events.py`, `stream.py` | `selection=None` on the atom read; seek docstring |
| `src/fabulexa_forge/exporters/dimensional/validation.py`, `grains.py`, `windowing.py`, `populations.py`, `columns.py`, `init.py` | records-grain `state`; the journey grain; `init`'s journey fact |
| `docs/examples/nhs/dimensional.yaml`, `README.md`, `README-overlay.md` | `fact_pathway_state` |
| `.claude/skills/export-config/SKILL.md` | `init` text, the lifecycle rule, `state`, the journey grain |
| `tests/integration/golden/clean_identity/*.json` | the predicted echo, cursor and `init` moves (P1, P2, P4, P5) |
| tests (listed per phase) | migrations and new tests |
| `docs/sprints/lifecycle-selection/demos/phase_{1..7}_*.py` | demos |

## Findings at planning

- **F1 (medium): no recipe teaches `state` or the journey grain.** The recipe fixture
  world runs no lifecycle; a recipe for each needs a lifecycle-bearing fixture that leaves
  the existing recipes' outputs unchanged, and recipes are what an author reads first.
  Proposed: scheduled into the S1 fold (after sprint 3), which writes the author-facing
  docs for all three sprints.
- **F2 (small): `StreamWhereColumnUnresolved`'s docstring quotes a stale message**
  (sprint 1's for-fold note; pre-existing). Proposed: Phase 7 (cleanup).

## Visible to authors and consumers

- New `state: {lifecycle: value}` on source state tables, source records events sources,
  kind streams and dimensional records tables; refused on membership units and other
  grains. Values are checked against the lifecycle's states (`PredicateValueOutsideDomain`
  with the states and a close match); an unknown lifecycle is `StateLifecycleUnknown`.
- `prop__state__<L>` as a `where` key is refused in every mode (`StateColumnAsWhereKey`);
  in dimensional it was accepted (no published config used it).
- A state-split stream emits `c` when a record enters the admitted states and `d` when it
  leaves; a state-split events source logs `create` / `destroy` for the same moves; a
  state table holds the records selected at its horizon. Stream playback's `seek(T)` seeds
  the records selected at T.
- The events-source gate accepts two records sources disjoint by a `state` lifecycle.
- Dimensional `grain: journey` with `lifecycles: [...]`: one row per (record, lifecycle,
  state, run) interval with run ≥ 1; columns `lifecycle`, `state`, `run`, `sim_time`,
  `lead_sim_time` (declared values in the dictionary and manifest).
- `init --mode dimensional` proposes one `fact_<T>_journey` per lifecycle-bearing type,
  keyed `[<T>_id, lifecycle, run, entered_sim_time]`, instead of one `fact_<T>_<L>` per
  lifecycle.
- nhs dimensional: the nine `fact_<lifecycle>_state` tables are replaced by
  `fact_pathway_state` (187,301 rows; `pathway_type`, `episode_number`, `state`,
  `entered_sim_time`, `entered_at`, `entered_date_key`, `exited_at`, `exited_date_key`;
  key `[patient_id, pathway_type, episode_number, entered_sim_time]`); the NULL-state
  creation intervals are gone. complex_queries and loom read `fact_pathway_state`; format
  12's `episode_id` is `(patient_id, pathway_type, episode_number)`. nhs README, overlay,
  `corrupt.yaml` comment, QA profile and domain reading follow.
- Every source manifest's `config` echo gains `state` on each `tables` and
  `events.sources` entry; every dimensional manifest's gains `state` and `lifecycles` on
  each table's `source`; a drip cursor's config fingerprint moves with them.
- The export-config skill teaches `state`, the journey grain and the new `init` proposal.
