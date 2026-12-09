# Sprint: playback-selection-surface

Doc 7, sprint 2 of 3 (`docs/sprints/playback-over-declared-types-cut.md`). Design:
`docs/architecture/pending/playback-over-declared-types.md` ("the doc"). Its § What tier 1
shows, § The marked-bundle rule for atom selections, § Snapshot instance axis, § Canonical
order and copies, § Interface Contracts and § Validation Rules are this sprint's semantics
and are not repeated here. Sprint 1's spec (`docs/sprints/bounded-tier-one/spec.md`) is the
read path this sprint presents on.

## Purpose

Tier 1 shows what base format 15 holds and plays a corrupted bundle as well as it can. A
loom board or a student's script sees each record's creation order and cause, the kind an
any-kind reference names, and the `join_index` that tells two stays of one patient in one
bed apart; a snapshot honours the plan's `record_ids`; a bundle `corrupt` marked opens with
notices instead of a `PlaybackError`.

## Scope

**Capabilities touched:**
- notices: the channel moves whole from `fabulexa_forge.exporters.notices` to the
  mode-neutral `fabulexa_forge.notices`; `fabulexa_forge.playback` re-exports `Notice`
  and `NoticeSink`;
- derivations: the fold keywords `record_identity` (row-state-events, state-at, the
  column-order producer, the fold-row name list, the copy-ranked fold), `with_join_index`
  (membership-events and its name list) and `ordered` plus an always-carried `join_index`
  (membership-state-at);
- playback tier 1: the required notice sink and the marked-bundle rule; keyword-only
  selections; membership tables through `Sidecar.membership_table`; the identity domain
  widened to `record_index` / `origin` / `origin_number`, all published by default; the
  any-kind pair in the event after-image; `join_index` typed on `PlaybackEvent`, in
  membership payloads and in `membership_state`; `record_state` in contract identity
  order; `snapshot`'s instance axis;
- tests: tier-1 goldens re-captured once, the diff exactly the named additions.

**Not included** (sprint 3): `build_source_horizon_specs` and shaped `state(T)` over a
source shape; conformant inline test emits; the real-emit kit. The stream head's seek
snapshot keeps its after-image-tail copy order (Sprint decision 4).

## Breaking Changes

Each goes to `~/.claude/handoffs/playback/for-fold/` as a note in the phase that lands it
(the fold turns the notes into the loom migration note). The report's "Visible to authors
and consumers" lists each with before and after.

- **Phase 1.** `fabulexa_forge.exporters.notices` is gone; import `fabulexa_forge.notices`
  (or `Notice` / `NoticeSink` from `fabulexa_forge.playback`). No repository outside forge
  imports it.
- **Phase 2.** The folds in `fabulexa_forge.derivations` take new required keywords; every
  caller states them. Not a loom surface. No output changes anywhere.
- **Phase 3.** `open_playback(emit, selection, anchor, notice_sink)`: the sink is
  required. `RecordAtomSelection`, `MembershipAtomSelection`, `PlaybackSelection` are
  keyword-only (a positional call is a `TypeError`). On a marked bundle an absent named
  property or field is omitted with a `column-absent-from-corrupted-bundle` notice instead
  of a `PlaybackError`. A property named like an identity surface selects the kind's
  `prop__<name>` when it exists. A membership pair resolves through the sidecar's entry,
  never a composed name. Unchanged on a conformant, unmarked emit: every answer.
- **Phase 4.** On every emit: `PlaybackEvent` gains `join_index` (after `presentation_id`);
  record `after` maps and `record_state` gain `record_index`, `origin`, `origin_number`;
  record `after` maps gain `ref_kind__<p>` beside a selected any-kind `prop__<p>`;
  membership `after` maps gain `join_index` (after `record_id`); `membership_state` gains
  `join_index` (after `joined_sim_time`) as its last order component; `record_state` on a
  minting kind moves `presentation_id` from after `deactivated_at` to second; `snapshot`
  keeps only the selection's `record_ids` / `owner_record_ids`. `identity` accepts
  `record_index`, `origin`, `origin_number`.

## Success Criteria

- [ ] No import of `fabulexa_forge.exporters.notices` anywhere in the repo; tier 1
      imports no `exporters` module (`test_playback_package_imports_no_exporters_or_config`).
- [ ] The stream goldens, `test_duplicated_record_events.py` and the fold-SQL goldens
      (`tests/derivations/golden/fold_sql/`) byte-identical across phases 1 and 2.
- [ ] `tests/playback/golden/` unchanged through phase 3; re-captured once in phase 4, the
      diff exactly the named additions (the phase-4 demo proves it); unchanged after.
- [ ] A marked bundle opens with one notice per absent name at the stated sites; the
      unmarked copy raises today's `PlaybackError`; identity, kinds and pairs stay strict.
- [ ] Claims 8, 10, 11, 13, 15, 16, 17 and the sprint-2 parts of 1, 12, 14, 21 each map
      to a deciding test (file and line) in the delivery check.
- [ ] Tier 1 re-measured on security-logs (phase 5): every peak under 4 GiB, THP recorded,
      against sprint 1's phase-6 figures.
- [ ] No positional atom selection under `tests`; the sprint-end `gate make check` is as
      green as the ledger says.

## Contracts

### Phase 1: the notice channel (`src/fabulexa_forge/notices.py`)

`src/fabulexa_forge/exporters/notices.py` moves to `src/fabulexa_forge/notices.py` by
`git mv`, whole: every name, docstring and behaviour unchanged except the module docstring's
location sentence. No module re-exports it from the old path. `fabulexa_forge.playback`
adds `Notice` and `NoticeSink` to its imports and `__all__` (the owning module's own
objects). `tests/exporters/test_notices.py` moves to `tests/test_notices.py`.

### Phase 2: the fold keywords (`src/fabulexa_forge/derivations/`)

The doc's § Interface Contracts fold signatures are the contract, with these precisions:

```python
RECORD_IDENTITY_COLUMNS: Final[tuple[str, ...]] = ("record_index", "origin", "origin_number")
"""The identity columns a record fold may carry and a copy rank may read, in contract
column order. Renames sprint 1's COPY_RANK_IDENTITY_COLUMNS: it is now the domain of the
folds' record_identity keyword as well as of the rank."""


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
) -> str:
    """... (unchanged contract) ...

    record_identity: identity columns to carry from the event's own records row, a
        subset of RECORD_IDENTITY_COLUMNS each declared by records__<kind>; emitted
        after presentation_id and before the prop__ columns, in contract order
        whatever the order given, cast to codec VARCHAR, NULL on a 'd' row, read off
        the "_rows" spine like presentation_id. () carries none and is byte-identical
        to the fold before this parameter (the fold-SQL goldens hold it). The event
        set and its order never depend on it.

    Raises:
        ExportError: record_identity names a column outside RECORD_IDENTITY_COLUMNS,
            or one records__<kind> does not declare.
    """


def resolve_stream_columns(
    sidecar: "Sidecar",
    kind: str,
    properties: frozenset[str],
    record_identity: tuple[str, ...],
) -> list[str]:
    """... (unchanged contract) ... 'record_id', 'presentation_id' when minted, then
    record_identity's columns in contract order, then the prop__ columns (each any-kind
    one followed by ref_kind__<p>). Raises ExportError as build_row_state_events_sql
    for record_identity."""


def fold_row_column_names(
    sidecar: "Sidecar",
    kind: str,
    properties: frozenset[str],
    record_identity: tuple[str, ...],
) -> list[str]:
    """ROW_STATE_EVENT_COLUMNS + resolve_stream_columns(sidecar, kind, properties,
    record_identity)[1:]: the row build_row_state_events_sql emits for the same
    arguments."""


def build_copy_ranked_row_state_events_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    change_scope: frozenset[str],
    record_identity: tuple[str, ...],
) -> str:
    """... (unchanged contract) ... record_identity is both carried by the fold
    (build_row_state_events_sql's keyword) and ranked (build_copy_rank_sql), so the
    rank orders copies exactly as the published after-image tail would. Returns
    fold_row_column_names(sidecar, kind, properties, record_identity), then
    COPY_RANK_COLUMN; unordered."""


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
    """... (unchanged contract) ... record_identity: carried verbatim (raw type, not
    cast) from the row's records row after deactivated_at and presentation_id (when
    minted) and before the prop__ columns, contract order. () is byte-identical to the
    fold before this parameter. Raises ExportError as build_row_state_events_sql."""


def build_membership_events_sql(
    sidecar: "Sidecar",
    fork_path: str,
    owner_kind: str,
    property_name: str,
    fields: "Sequence[str]",
    *,
    ordered: bool,
    with_join_index: bool,
) -> str:
    """... (unchanged contract) ... with_join_index: True carries the row's join_index
    (BIGINT, never cast) as the first column after op, and appends it as the last
    component of the declared ORDER BY; False is byte-identical to the fold before this
    parameter."""


def fold_row_column_names(  # derivations/membership_events.py
    sidecar: "Sidecar",
    owner_kind: str,
    property_name: str,
    fields: "Sequence[str]",
    *,
    with_join_index: bool,
) -> list[str]:
    """MEMBERSHIP_EVENT_COLUMNS, then 'join_index' under with_join_index, then the
    payload columns: the row build_membership_events_sql emits for the same arguments."""


MEMBERSHIP_STATE_AT_COLUMNS: tuple[str, ...] = ("record_id", "joined_sim_time", "join_index")


def build_membership_state_at_sql(
    sidecar: "Sidecar",
    fork_path: str,
    owner_kind: str,
    property_name: str,
    fields: tuple[str, ...],
    horizon_ns: int,
    *,
    ordered: bool,
) -> str:
    """... (unchanged contract) ... columns MEMBERSHIP_STATE_AT_COLUMNS (join_index
    BIGINT, never cast) then the fields; declared order (joined_sim_time, record_id,
    <field tail as VARCHAR NULLS FIRST>, join_index). ordered: True returns the
    statement with that ORDER BY; False omits it, for a caller that filters and orders
    at its own outermost SELECT. Required."""
```

Every caller outside tier 1 passes the off value (`record_identity=()`,
`with_join_index=False`): the streaming engine (live fold, membership fold, seek snapshot,
copy-ranked fold), `streaming/presentation.py`, `source/events.py`, `base/renders.py`.
Tier 1 passes its final arguments from this phase on (Sprint decision 2): both record folds
(plain and copy-ranked) with every `RECORD_IDENTITY_COLUMNS` member the kind declares; the
membership fold with `with_join_index=True`; `record_state`'s state-at with the published
identity among `RECORD_IDENTITY_COLUMNS` (none, while the domain is today's);
`membership_state`'s fold with `ordered=False`, today's columns selected and its order
`(joined_sim_time, record_id, <field tail>, join_index)` stated at tier 1's outermost
`SELECT`. The after-image builders publish by column category (identity column when in the
resolved identity; `prop__<p>` when selected; `ref_kind__<p>` and `join_index` not yet),
so every tier-1 answer is byte-identical in this phase.

### Phase 3: the selection surface (`src/fabulexa_forge/playback/`)

```python
@dataclass(frozen=True, kw_only=True)
class RecordAtomSelection: ...       # fields and docstring as the doc's § Runtime Types;
                                     # identity keeps its existing None default
@dataclass(frozen=True, kw_only=True)
class MembershipAtomSelection: ...   # the doc's § Runtime Types
@dataclass(frozen=True, kw_only=True)
class PlaybackSelection: ...         # the doc's § Runtime Types


def open_playback(
    emit: "Emit",
    selection: "PlaybackSelection",
    anchor: "EffectiveAnchor | None",
    notice_sink: "NoticeSink",
) -> Playback:
    """The doc's § Functions contract. Notices go to notice_sink during resolution,
    atoms in selection order (records, then memberships), names in the order the
    selection gives them; the head keeps no reference to the sink, and no later ask
    emits a notice."""


def resolve_selection(
    sidecar: "Sidecar",
    selection: PlaybackSelection,
    notice_sink: "NoticeSink",
) -> ResolvedSelection:
    """... (unchanged contract) ... plus the marked-bundle rule (doc § The
    marked-bundle rule) through notices.BundleTableSites: a record atom's site
    owner "record atom '<kind>'", table records__<kind>, field "properties"; a
    membership atom's owner "membership atom '<owner>.<property>'", table the
    located entry's name, field "fields"; result OMITTED_FROM_OUTPUT.

    Per named property, in order: duplicate -> PlaybackError; prop__<name> declared
    -> selected (slice_only -> PlaybackError, marked or not); else on a marked bundle
    -> notice, omitted; else a name in the identity domain ->
    PropertiesDisjointFromIdentity; else "kind ... has no property". Per named field:
    present only when field_resolves (both columns of a reference); absent on a marked
    bundle -> notice, omitted; else MembershipFieldsResolvable. The full field set
    (fields=None, and the set the fold is invoked over) is every field that
    field_resolves, in element-schema order. The membership table is
    Sidecar.membership_table(owner_kind, property_name); TableNotFoundError ->
    PlaybackError("no membership table for {owner!r}.{property!r}").

    Raises:
        PlaybackError: as the doc's open_playback; never for an absent name on a
            marked bundle.
        SidecarStructureError: an absent name on a bundle whose forge_corruption
            member is malformed (BundleTableSites.drop, passed through).
    """
```

### Phase 4: what tier 1 shows (`src/fabulexa_forge/playback/`)

- `PlaybackEvent`: the doc's § Runtime Types, `join_index: int | None` after
  `presentation_id` (field order is the golden rendering's key order).
- `_TIER1_IDENTITY_DOMAIN = ("record_id", "presentation_id", *RECORD_IDENTITY_COLUMNS)`.
  A surface is available when the kind's records table declares it (`presentation_id`:
  `has_presentation_id`). `identity=None` resolves to every available surface in contract
  order. Named: IdentityShape, IdentityDomain, IdentitySpine as today; IdentityAvailable
  for every surface: `presentation_id` keeps its message ("the kind mints no
  presentation_id"); another undeclared surface raises
  `"record atom {kind!r}: records__{kind} declares no {surface!r}"` (Sprint decision 7).
- Record `after`: `record_id`, then each published identity surface in contract order,
  then each selected `prop__<p>`, an any-kind one followed by `ref_kind__<p>`; values
  codec `VARCHAR` or `None`; `None` on `d`. The fold, its order, the count and the copy
  rank are phase 2's, unchanged by `identity` or `properties`.
- Membership `after`: `record_id`, `join_index` (decimal string), then the selected
  fields' columns. Typed `join_index` from the fold's `join_index` column on `join` /
  `leave`; `None` on record events. The membership atom's order key ends in `join_index`.
- `record_state(kind)`: the doc's § Functions contract. State-at built `ordered=False`
  with `record_identity` = the published members of `RECORD_IDENTITY_COLUMNS`; tier 1's
  outermost `SELECT` names the columns in contract order (`presentation_id` second when
  published), applies `record_id IN (SELECT unnest(CAST(? AS VARCHAR[])))` with the
  sorted `record_ids` when given, and orders as today (copy tail over the published
  columns when the kind repeats a `record_id`). The post-hoc `presentation_id` drop goes.
- `membership_state(owner, property)`: the doc's § Functions contract; columns
  `record_id, joined_sim_time, join_index`, the selected fields, `joined_sim_time_ts`;
  the owner semi-join as above with `owner_record_ids`; order phase 2's.

## Phases

Every phase: pre-commit on the touched files; the phase gate below; a review that lists
each file of the diff it read and cites, for each claim of the phase, the deciding test by
file and line. Source files are read in full (phases 1 and 2 state their read sets); a
test file over about 500 lines may be read as its diff hunks plus every function they
touch, and the review says so. An approval without that list is re-run, not counted.
Report gate minutes in the phase note. Every phase that lands a change visible to loom, a
student or an author writes its note in `~/.claude/handoffs/playback/for-fold/` (one file
per phase, `playback-selection-surface-p<N>.md`, before and after for each change).

Every agent prompt carries the RULES traps and agent rules:
- never a bare base-format version literal in a test or source file (compare against
  `SUPPORTED_BASE_FORMAT_VERSION`);
- read pytest's own summary line; a background gate reports make's or pytest's exit
  code, never a trailing `tee`'s;
- a DuckDB cursor does not inherit its connection's time zone; set it on the cursor;
- area suites run shuffled (pytest-randomly's default), never `-p no:randomly`, not even
  while debugging;
- single tests and scripts that could loop run under `timeout 300`; a longer bound needs
  its reason in the status file before the run;
- full `make check` only through `~/.claude/handoffs/control2/gate make check`; every
  real-emit run and peak measurement only through
  `~/.claude/handoffs/control2/gate --exclusive`; never `flock` the lock files;
- parallel agents in one worktree get disjoint file lists;
- kill by PID, never `pkill -f`; a mutant check edits a copy, or restores the file and
  proves it with `cmp`;
- `rm` only on a literal path or `"${VAR:?}"` of a variable set in the same command,
  never chained after another command;
- never write ~/projects/leos_claude_starter or ~/projects/fabulexa_composite.

`tests/playback/golden/`, `tests/exporters/streaming/golden/`,
`tests/exporters/streaming/test_duplicated_record_events.py` and
`tests/derivations/golden/fold_sql/` are byte-identical at the end of phases 1, 2 and 3
(`git diff <baseline_sha> -- <paths>` empty). `tests/playback/golden/` changes once, in
phase 4, and not after. A golden that changes anywhere else is a defect in the phase,
never a regenerated expectation.

Area-suite minutes, shuffled, on the parent tree: **the playback suite**
(`uv run pytest tests/playback -q`) 2.2 min (390 tests); `tests/derivations` 1.2;
`tests/exporters/streaming` 1.1; full `make check` about 23 (sprint 1's last:
23.08).

### Phase 1: The notice channel moves

**Delivers:** Doc decision 11's move; claim 21 (notice half). A shared surface (every
mode, `tests/_support`), so the full check.

**Steps:** `source → migrate (codemod, 20 files)`

- *Source*: `git mv src/fabulexa_forge/exporters/notices.py src/fabulexa_forge/notices.py`;
  its module docstring's location sentence; `playback/__init__.py` re-exports `Notice`,
  `NoticeSink` (imports, `__all__`, docstring line); the 21 other `src` importers'
  `fabulexa_forge.exporters.notices` imports and their docstring mentions of
  `exporters.notices` (`playback/shaped.py`, `streaming/selection.py`,
  `exporters/selection_spine.py`); `git mv tests/exporters/test_notices.py
  tests/test_notices.py` with its docstring path; the demo.
- *Migrate (codemod)*: `fabulexa_forge.exporters.notices` → `fabulexa_forge.notices` in
  every test importer (one `sed` over the list, then `ruff check --fix` for import order).

**Review read set:** `src/fabulexa_forge/notices.py`, `tests/test_notices.py`,
`tests/_support/notices.py`, `src/fabulexa_forge/playback/__init__.py` in full; `git diff -M
--stat` shows both moves as renames at ≥ 95 % similarity. The other importers (21 under
`src`, 19 under `tests`) are an import-path substitution, read as the diff and proved by a
check the reviewer runs and quotes: per file, the multiset of removed lines with
`fabulexa_forge.exporters.notices` → `fabulexa_forge.notices` (and docstring
`exporters.notices` → `notices`) substituted equals the multiset of added lines (ruff may
reorder an import block, so order is not compared), and no file outside the list changes.
A file the check flags is read in full.

**Tests:**
- `tests/test_notices.py` (moved): every existing test passes unchanged in body.
- One added test in it: `fabulexa_forge.playback.Notice is fabulexa_forge.notices.Notice`
  and the same for `NoticeSink`; `importlib.import_module("fabulexa_forge.exporters.notices")`
  raises `ModuleNotFoundError`.
- Claim 21: the stream goldens and `test_duplicated_record_events.py` pass unchanged
  (files untouched).

**Demo:** `docs/sprints/playback-selection-surface/demos/phase_1_notice_channel.py`: imports
`Notice`, `NoticeSink`, `column_absent_notice` from `fabulexa_forge.notices`, `Notice` from
`fabulexa_forge.playback`, prints one rendered notice, shows the old path raises
`ModuleNotFoundError`, and prints the AST count of modules importing the old path under
`src` and `tests` (0).

**Files:**
| Action | File |
|--------|------|
| Create | `src/fabulexa_forge/notices.py` (`git mv` from `exporters/notices.py`) |
| Delete | `src/fabulexa_forge/exporters/notices.py` |
| Modify | `src/fabulexa_forge/playback/__init__.py` |
| Modify | `src/fabulexa_forge/cli.py` |
| Modify | `src/fabulexa_forge/exporters/selection_spine.py` |
| Modify | `src/fabulexa_forge/exporters/base/engine.py` |
| Modify | `src/fabulexa_forge/exporters/base/plan.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/engine.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/init.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/validation.py` |
| Modify | `src/fabulexa_forge/exporters/query_spec.py` |
| Modify | `src/fabulexa_forge/exporters/source/elected_keys.py` |
| Modify | `src/fabulexa_forge/exporters/source/engine.py` |
| Modify | `src/fabulexa_forge/exporters/source/init.py` |
| Modify | `src/fabulexa_forge/exporters/source/plan.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/driver.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/init.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/mixer/scheduler.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/selection.py` |
| Modify | `src/fabulexa_forge/incremental/driver.py` |
| Modify | `src/fabulexa_forge/playback/shaped.py` |
| Modify | `src/fabulexa_forge/playback/stream.py` |
| Modify | `src/fabulexa_forge/playback/stream_render.py` |
| Create | `tests/test_notices.py` (`git mv` from `tests/exporters/test_notices.py`) |
| Delete | `tests/exporters/test_notices.py` |
| Modify | `tests/_support/notices.py` |
| Modify | `tests/exporters/base/test_corrupted_bundle.py` |
| Modify | `tests/exporters/base/test_spanning_export.py` |
| Modify | `tests/exporters/dimensional/test_corrupted_bundle.py` |
| Modify | `tests/exporters/dimensional/test_init.py` |
| Modify | `tests/exporters/source/test_corrupted_bundle.py` |
| Modify | `tests/exporters/source/test_elected_key_notice.py` |
| Modify | `tests/exporters/source/test_engine.py` |
| Modify | `tests/exporters/source/test_init.py` |
| Modify | `tests/exporters/source/test_plan.py` |
| Modify | `tests/exporters/source/test_spanning_export.py` |
| Modify | `tests/exporters/source/test_where_plan.py` |
| Modify | `tests/exporters/source/test_windowed_event_log.py` |
| Modify | `tests/exporters/streaming/_helpers.py` |
| Modify | `tests/exporters/streaming/test_bounded_engine.py` |
| Modify | `tests/exporters/streaming/test_corrupted_bundle.py` |
| Modify | `tests/incremental/test_corrupted_drip.py` |
| Modify | `tests/integration/kafka/test_kafka_cli.py` |
| Modify | `tests/playback/test_shaped_date_dimension.py` |
| Modify | `tests/playback/test_shaped_supplements.py` |
| Create | `docs/sprints/playback-selection-surface/demos/phase_1_notice_channel.py` |

**Gate:** `~/.claude/handoffs/control2/gate make check` (about 23 min; shared surface).
Before it, `uv run pytest tests/test_notices.py tests/playback tests/exporters/streaming -q`
shuffled, so a failure is found before the gate slot.

### Phase 2: The fold keywords

**Delivers:** the doc's fold keywords (§ Interface Contracts; Phase 2 contracts above);
claim 21 (fold half); claim 11's fold part. A shared surface (the fold builders), so the
full check.

**Steps:** `source → migrate (codemod, 14 files) → author (1 file)`

- *Source*: the four fold modules and `derivations/__init__.py`; the off values at every
  mode caller; tier 1's final fold arguments and its by-category after-image builders
  (`playback/events.py`), and `playback/snapshot.py`'s state-at and membership-state-at
  calls (Phase 2 contracts); the demo.
- *Migrate (codemod)*: every test call of a changed builder gains the keyword at its
  off value (`record_identity=()` on the record folds, `()` as the new positional
  argument of `resolve_stream_columns` / `fold_row_column_names`, `with_join_index=False`
  on membership-events and its name list, `ordered=True` on membership-state-at). Files in
  state.yaml. `test_membership_state_at.py`'s expected columns and order gain `join_index`
  (its one intent change; the codemod step's agent makes it and says so).
- *Author*: `tests/derivations/test_fold_keywords.py`.

**Review read set:** two reviewers, disjoint. Reviewer A: `derivations/row_state_events.py`,
`state_at.py`, `membership_events.py`, `membership_state_at.py`, `__init__.py`,
`playback/events.py`, `playback/snapshot.py` in full, and `test_fold_keywords.py`.
Reviewer B: `exporters/streaming/engine.py`, `streaming/presentation.py`,
`source/events.py`, `base/renders.py` in full, and the codemod's test diffs. Both cite the
claim-21 evidence: the fold-SQL goldens, the stream goldens and
`test_duplicated_record_events.py` unchanged and passing.

**Tests** (`tests/derivations/test_fold_keywords.py`, on the spanning fixture and the bed
world):
- `record_identity=("origin", "record_index")` on row-state-events: the row's columns
  after `presentation_id` are `record_index, origin, origin_number`-ordered (contract
  order), VARCHAR, equal to the event's records row cast, `NULL` on every `d`; the event
  set and order equal the `()` fold's; `fold_row_column_names` / `resolve_stream_columns`
  name exactly the emitted columns (`cursor.description`).
- The same on state-at: raw types (`BIGINT`, `VARCHAR`, `BIGINT`), after
  `presentation_id` / `deactivated_at`, row set equal to the `()` fold's.
- `ExportError` for a name outside `RECORD_IDENTITY_COLUMNS` and for one the table does
  not declare (a builder `Defect` that drops the column from the sidecar), on both folds.
- The copy-ranked fold over `CONFLICTING_K01_ROW` with `record_identity` = all three
  carries them and ranks k01's `record_index` 7 copy after its 0 copy; with `()` the
  copies tie.
- `with_join_index=True`: `join_index` is the column after `op`, BIGINT, equal to the
  row's; the order ends in it (an owner holding equal rows at one instant, built through
  the builder: the two `join`s ordered by `join_index`); `False` output equals the fold
  before (the fold-SQL golden).
- Membership-state-at: `join_index` third; at T = 30 on the spanning fixture
  `courier.capacity__holders` lists o01 (`join_index` 1) before o02 (0) (doc claim 11,
  third bullet, fold half); `ordered=False` text equals `ordered=True` minus its trailing
  `ORDER BY`.
- Existing: `tests/derivations` and `tests/exporters/streaming` unchanged in outcome; the
  fold-SQL goldens, stream goldens, `test_duplicated_record_events.py` and
  `tests/playback/golden/` byte-identical.

**Demo:** `docs/sprints/playback-selection-surface/demos/phase_2_fold_keywords.py`: on the
spanning fixture prints one `courier` fold row under `()` and under all three identity
columns, the `courier.capacity__holders` events with `with_join_index=True`, and the
membership-state-at rows at 30; prints that the `()` / `False` texts equal the fold-SQL
goldens.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/derivations/row_state_events.py` |
| Modify | `src/fabulexa_forge/derivations/state_at.py` |
| Modify | `src/fabulexa_forge/derivations/membership_events.py` |
| Modify | `src/fabulexa_forge/derivations/membership_state_at.py` |
| Modify | `src/fabulexa_forge/derivations/__init__.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/presentation.py` |
| Modify | `src/fabulexa_forge/exporters/source/events.py` |
| Modify | `src/fabulexa_forge/exporters/base/renders.py` |
| Modify | `src/fabulexa_forge/playback/events.py` |
| Modify | `src/fabulexa_forge/playback/snapshot.py` |
| Modify | `tests/derivations/test_row_state_events.py` |
| Modify | `tests/derivations/test_state_at.py` |
| Modify | `tests/derivations/test_state_at_end.py` |
| Modify | `tests/derivations/test_membership_events.py` |
| Modify | `tests/derivations/test_membership_state_at.py` |
| Modify | `tests/derivations/test_any_kind_pair.py` |
| Modify | `tests/derivations/test_as_of_rule.py` |
| Modify | `tests/derivations/test_copy_rank.py` |
| Modify | `tests/derivations/test_fold_identity.py` |
| Modify | `tests/derivations/test_fold_row_grain.py` |
| Modify | `tests/derivations/test_fold_sql_golden.py` |
| Modify | `tests/derivations/_fold_emits.py` |
| Modify | `tests/exporters/base/test_any_kind_references.py` |
| Modify | `tests/exporters/base/test_renders.py` |
| Create | `tests/derivations/test_fold_keywords.py` |
| Create | `docs/sprints/playback-selection-surface/demos/phase_2_fold_keywords.py` |

**Gate:** `~/.claude/handoffs/control2/gate make check` (about 23 min; shared surface).
Before it, the playback, derivations and streaming suites, shuffled (about 4.5 min), so a
failure is found before the gate slot.

### Phase 3: The selection surface

**Delivers:** claims 15, 16, 17; claim 14's locator part; keyword-only selections; the
sprint-1 nit (`test_shaped_selection.py:186`). No conformant-emit output changes.

**Steps:** `source → migrate (codemod, 6 files) → author (3 files)`

- *Source*: `playback/types.py` (kw_only), `selection.py` (sink, marked-bundle rule,
  `field_resolves` full set, locator, PropertiesDisjointFromIdentity per the Phase 3
  contract), `head.py` (`open_playback`'s sink, docstrings); the demo.
- *Migrate (codemod)*: every `open_playback(e, s, a)` → `open_playback(e, s, a,
  discard_notice_sink)` in the six files of state.yaml, importing `discard_notice_sink`
  from `_support.notices`.
- *Author*: `tests/playback/test_marked_bundle.py` (new); in
  `tests/playback/test_selection.py` its 39 `resolve_selection(sc, s)` calls take
  `discard_notice_sink` (the codemod's transform, here so step files stay disjoint), then
  the locator and rule tests; the tightened assertion in
  `tests/playback/test_shaped_selection.py`.

**Tests:**
- Claim 15 (`test_marked_bundle.py`): the spanning fixture corrupted by one `corrupt` run
  whose config drops `courier.prop__name` (an author constant) and
  `courier.capacity__holders`' `elem__claim` (`schema_drift`, one operation per table;
  `schema_drift` admits an engine-written table's `elem__` columns), built once per module
  through the corrupt helper `tests/exporters/_corrupted_bundles.py` already uses, adding
  no entry to that shared module. `open_playback` naming
  `properties=("name", <one present property>)` and `fields=("claim", "holder")` opens;
  the `RecordingNoticeSink` holds exactly two notices, code
  `column-absent-from-corrupted-bundle`, messages equal to `column_absent_notice(
  "records__courier", "name", "record atom 'courier' (properties)", OMITTED_FROM_OUTPUT)`
  and the membership one (table `membership__courier__capacity__holders`, site
  `membership atom 'courier.capacity__holders' (fields)`), in that order; `events(None,
  None)` and `snapshot(T)` answers omit `prop__name` and `elem__claim` and keep the rest;
  the event set and `seq` equal those of the same selection without the absent names.
  `unmarked_copy` of the bundle: the same selection raises `PlaybackError("kind 'courier'
  has no property 'name'")`. Naming `"origin"` (no `prop__origin`) on the marked bundle
  gives the notice; on the unmarked copy, PropertiesDisjointFromIdentity's message
  (decision 22). `properties=None` on the marked bundle: no notice, the full set the
  bundle declares.
- Decision 23: a hand-made bundle (the builder's `Defect` hook) whose holders table lacks
  `member__holder__id`, marked: naming `holder` gives the notice; `fields=None` omits
  `holder` whole (neither column in the payload); `events(None, None)` plays to the end
  without error.
- Claim 16: on the marked bundle, `identity=("record_id", "presentation_id")` on a
  non-minting kind, an unknown kind and an unknown pair each raise today's
  `PlaybackError`; a present `slice_only` property raises.
- Claim 17: `open_playback(emit, selection, anchor)` raises `TypeError`; on the marked
  bundle, after open, `events`, `snapshot`, `seek` and both halves of a position deliver
  no notice (the recording sink's length stays 2); a positional `RecordAtomSelection(
  "courier", None, None)` raises `TypeError` (and likewise for the other two).
- Claim 14 (`test_selection.py`): every engine-named collection of the spanning fixture
  (`capacity__holders`, `waiters`, `roles__bound`, `roles__output`, `booking__free_list`,
  `booking__supply_modulations`, `pairs`) opens and `events(None, None)` yields its
  `join`s; engine kinds (`engine__queue`, `engine__decision`, `engine__pairing`) open as
  record atoms. `MembershipAtomSelection(owner_kind="courier__capacity",
  property_name="holders", ...)`, whose composed name `membership__courier__capacity__holders`
  is a real table, raises `PlaybackError("no membership table for 'courier__capacity'.'holders'")`
  (the composing code opened it: the mutant this kills). The format-13 names `team` and
  `tags` as `property_name` raise naming the pair. This replaces sprint 1's grep.
- PropertiesDisjointFromIdentity: an entry equal to an identity name with no
  `prop__<name>` refuses with its message on an unmarked bundle.
- `test_shaped_selection.py`: the two `slice-only-column-omitted` notices are asserted as
  the exact list of their two messages, each naming `prop__capacity__retiring` and its
  own owner, in delivery order.
- Existing: the playback suite; `tests/playback/golden/` byte-identical.

**Demo:** `docs/sprints/playback-selection-surface/demos/phase_3_marked_bundle.py`: builds
the claim-15 marked bundle, opens the selection with a printing sink, prints the two
notices and one `courier` event, then shows the unmarked copy's `PlaybackError` and the
`TypeError` of a positional selection.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/playback/types.py` |
| Modify | `src/fabulexa_forge/playback/selection.py` |
| Modify | `src/fabulexa_forge/playback/head.py` |
| Modify | `tests/playback/test_events.py` (codemod) |
| Modify | `tests/playback/test_snapshot.py` (codemod) |
| Modify | `tests/playback/test_consistency.py` (codemod) |
| Modify | `tests/playback/test_copy_order.py` (codemod) |
| Modify | `tests/playback/test_bounded_read.py` (codemod) |
| Modify | `tests/playback/_golden_cases.py` (codemod) |
| Modify | `tests/playback/test_selection.py` (author: its `resolve_selection` calls take the sink, then the new tests) |
| Modify | `tests/playback/test_shaped_selection.py` |
| Create | `tests/playback/test_marked_bundle.py` |
| Create | `docs/sprints/playback-selection-surface/demos/phase_3_marked_bundle.py` |

**Gate:** the playback suite, shuffled (about 2.5 min with the new tests). No shared surface changes.

### Phase 4: What tier 1 shows

**Delivers:** claims 8, 10, 11, 13; claim 1's re-capture; claim 12's sprint-2 part; the
S1 gap (the no-repeat path takes no `copy_rank` join). The one golden re-capture.

**Steps:** `source → migrate (fan-out, 4 files) → author (4 files)`

- *Source*: `types.py` docstrings, `selection.py` (identity domain and availability),
  `events.py` (`PlaybackEvent.join_index`, the after-image builders, the membership
  order's `join_index`), `snapshot.py` (`record_state` / `membership_state` per the
  Phase 4 contracts, the instance axis); then the re-capture,
  `FORGE_REGENERATE_GOLDENS=1 uv run pytest tests/playback/test_tier1_golden.py` once, and
  the demo, which must pass before the step ends.
- *Migrate (fan-out)*: expectations that read the new default output gain the named
  surfaces, intent unchanged: `test_events.py`, `test_snapshot.py`, `test_copy_order.py`,
  `test_bounded_read.py`.
- *Author*: `test_selection.py` (the identity domain tests flip: `record_index` is in the
  domain; availability), `test_consistency.py` (claim 12), and three new files:
  `test_identity_surfaces.py` (claims 8, 10), `test_join_index.py` (claims 11, 13) and
  `test_tier1_queries.py` (the S1 gap and the memory mutants; `test_bounded_read.py` is
  the migrate step's file, so these do not go there).

**Tests:**
- Claim 10 (`test_identity_surfaces.py`): `identity=None` gives `record_id`,
  `record_index`, `origin`, `origin_number` (and `presentation_id` second on the minting
  kind of `_fixtures.py`) in contract order in every `after` map and as `record_state`'s
  leading columns; on the minting kind `record_state.column_names[1] == "presentation_id"`;
  `identity=("record_id", "origin")` narrows both halves to those and leaves every event's
  `seq`, `op`, `record_id`, `event_sim_time` and the row order unchanged; each identity
  rule's message (`origin_number` named and undeclared on a `Defect` bundle →
  the availability message).
- Claim 8: `engine__queue` on the spanning fixture with `properties=("head",)`: each
  non-`d` event's `after` carries `prop__head` then `ref_kind__head`, and at every instant
  T of its events `record_state` at T has the same pair for that record; `ref_kind__head`
  is never selectable alone (`properties=("ref_kind__head",)` raises "has no property").
- Claim 11 (`test_join_index.py`): an owner holding two equal rows open at once, one
  leaving (the builder): ⊕ keyed on `(record_id, payload)` finds two candidate rows for
  the `leave`; keyed on `(record_id, join_index)` it removes exactly one and reproduces
  `snapshot` after the leave. The bed world's `t002` / `s001`: each `leave`'s typed
  `join_index` equals its `join`'s, and the second holding's is 1. Spanning T = 30:
  `membership_state(courier, capacity__holders)` lists o01 (`join_index` 1) before o02
  (0), and the two `join` events come in the same order. `join_index` is `None` on every
  record event and equals `int(after["join_index"])` on every membership event.
- Claim 13: `record_ids={o01}` → `record_state("order")` holds o01 only at every T; with
  `owner_record_ids`, `membership_state` holds those owners only; `seek(T)`'s two halves
  name the same instances; every surviving row equals its unrestricted row.
- Claim 12 (`test_consistency.py`): ⊕ keyed on `(record_id, join_index)` for leaves;
  `snapshot(T2) = snapshot(T1) ⊕ events(T1 + 1, T2 + 1)` for every `(T1, T2)` from the
  event instants of the golden scenario and the spanning fixture, records and memberships,
  with and without an instance restriction.
- S1 gap and memory (`test_tier1_queries.py`, a spy on `Emit.query_batches` /
  `Emit.query`): on a conformant emit no batch statement joins `copy_rank` (mutant: always
  the copy-ranked fold — killed); on `CONFLICTING_K01_ROW` the `courier` statement does;
  the record `seq` count statement carries no `prop__` and no identity column (mutant: the
  count over the answer's fold — killed); the claim-3 ratio test in `test_bounded_read.py`
  still passes with the identity columns.
- Claim 1: `test_tier1_golden.py` passes against the re-captured goldens at batch sizes 1,
  2 and the default; the demo's comparison passes and its mutant is killed.
- Existing: the playback suite.

**Demo:** `docs/sprints/playback-selection-surface/demos/phase_4_golden_diff.py` — the
re-capture proof (Sprint decision 5). For every file under `tests/playback/golden/`, it
reads the baseline's text (`git show <baseline_sha>:<path>`) and the tree's, and:
- event lines: removes the typed `join_index` key (asserting it sits between
  `presentation_id` and `event_sim_time`, `null` exactly on record events); from a record
  `after` removes `record_index`, `origin`, `origin_number` (asserting they follow
  `record_id` / `presentation_id` in that order) and each `ref_kind__<p>` (asserting it
  follows `prop__<p>`); from a membership `after` removes `join_index` (asserting it
  follows `record_id` and equals the typed field's string); then the line must equal the
  baseline line, byte for byte, in the same position;
- record tables: removes the three identity columns from the header and every row
  (asserting their place after `deactivated_at`); membership tables: removes `join_index`
  (asserting its place after `joined_sim_time`); then the table equals the baseline's,
  row order included — except `instance_restricted` snapshots, which must equal the
  baseline's rows filtered to the case's restricted ids, in baseline order;
- no file is added or removed.
It prints, per named addition, the count of lines it touched, then runs itself once more
against an in-memory copy with one non-named value changed and asserts the comparison
fails (the mutant). Exit 0 only if every file passes and the mutant is killed.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/playback/types.py` |
| Modify | `src/fabulexa_forge/playback/selection.py` |
| Modify | `src/fabulexa_forge/playback/events.py` |
| Modify | `src/fabulexa_forge/playback/snapshot.py` |
| Modify | `tests/playback/golden/**` (re-captured once) |
| Modify | `tests/playback/test_events.py` (migrate) |
| Modify | `tests/playback/test_snapshot.py` (migrate) |
| Modify | `tests/playback/test_copy_order.py` (migrate) |
| Modify | `tests/playback/test_bounded_read.py` (migrate) |
| Modify | `tests/playback/test_selection.py` (author) |
| Modify | `tests/playback/test_consistency.py` (author) |
| Create | `tests/playback/test_identity_surfaces.py` |
| Create | `tests/playback/test_join_index.py` |
| Create | `tests/playback/test_tier1_queries.py` |
| Create | `docs/sprints/playback-selection-surface/demos/phase_4_golden_diff.py` |

**Gate:** the playback suite, shuffled (about 2.5 min with the new tests). No shared surface changes.

### Phase 5: Tier 1 re-measured on security-logs

**Delivers:** the memory answer (Sprint decision 6): the record queries gained three
identity columns and the membership query a payload column and a sort component; the
4 GiB rule on the finished presentation, against sprint 1's phase-6 figures.

**Steps, in order (real runs only after the self-test passes):**
1. Sprint 1's kit (`~/.claude/handoffs/playback/measure/`, outside the repo; run.sh's
   `--forge` points at this worktree) gains `events-membership <bundle> <owner>
   <property>` (`open_playback` over one membership atom at `fields=None`,
   `events(None, None)` drained) with checks: `seq` gapless; the event count equals an
   SQL count over the membership table (joins plus non-`NULL` leaves; duckdb directly, not
   forge); every `leave`'s `(record_id, join_index)` matches an earlier `join`.
   `selftest.sh` runs it on the synthetic spanning emit and kills two more mutants: the
   SQL count counting `NULL` leaves; the pairing check ignoring `join_index` (fed a
   hand-made tape by `check_cases.py`). COMMANDS.md gains the section.
2. The real runs, once each through `run.sh` (`gate --exclusive`, four threads, the 3 GiB
   limit, THP recorded): `p7-clean-events` (`events` over `host`, clean bundle; S1
   2.577 GiB / 18.6 s), `p7-copies-events` (`sl-copies`; S1 3.018 / 21.1),
   `p7-clean-seek-half` (S1 1.497 / 10.7), `p7-clean-roles` (`events-membership` over
   `host.roles__bound`, clean bundle; no S1 figure; the probe's `host` + `roles__bound`
   prototype 2.61).
3. The report in the phase note: each peak, wall, THP and check verdict beside its S1
   figure. A peak at or over 4 GiB is a defect diagnosed in this phase (on a synthetic
   emit first), not a re-run; a time over 30 s is reported to control with its cause.

**Demo:** `docs/sprints/playback-selection-surface/demos/phase_5_real_emit.py`: runs the
kit's self-test and prints its verdicts, then the `p7-` lines of `results.tsv` beside the
`p6-` lines.

**Files:**
| Action | File |
|--------|------|
| Create | `docs/sprints/playback-selection-surface/demos/phase_5_real_emit.py` |

**Gate:** the self-test with its eight mutants killed (about 5 min), then the four real
runs once each (about 2 min). No repo code change.

## What Doesn't Change

- The stream head, its seek (the snapshot's after-image-tail copy order included), its
  render surface and `fabulexa-forge stream`: byte-identical. The engine's diff is the
  fold keywords at their off values (phase 2) and the import path (phase 1), nothing else.
- `build_copy_rank_sql`, `build_record_id_repeat_sql`, `build_state_at_end_sql`, the
  truncated tape, shaped playback (`shaped.py`), `stream.py`, `stream_render.py`: only
  their notice import moves.
- Source, base and dimensional output; the incremental driver.
- Tier 1's event set, `seq`, canonical prefix, bounds, `ts`, the copy order, the bounded
  read (`_BATCH_ROWS`, the count, the merge), and every `PlaybackError` message loom
  matches. The `identity` field keeps its `None` default (Sprint decision 8).
- `tests/_support/` beyond phase 1's import line; the fixture builder; `_data_fixtures.py`
  and the seedless inline emits (sprint 3).
- The port ledger: no `playback` key; no entry added.

Checked against the contracts: the only engine contract is the off keyword values; the
seek snapshot keeps its tail; shaped playback's sink type changes only its import path.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/notices.py` | P1: moved from `exporters/notices.py`, unchanged |
| `src/fabulexa_forge/playback/__init__.py` | P1: re-exports `Notice`, `NoticeSink` |
| 21 other `src` importers | P1: import path |
| `src/fabulexa_forge/derivations/{row_state_events,state_at,membership_events,membership_state_at,__init__}.py` | P2: fold keywords; `RECORD_IDENTITY_COLUMNS` |
| `src/fabulexa_forge/exporters/streaming/{engine,presentation}.py`, `source/events.py`, `base/renders.py` | P2: off values |
| `src/fabulexa_forge/playback/events.py` | P2: final fold arguments, by-category after-images; P4: `join_index`, identity, any-kind pair |
| `src/fabulexa_forge/playback/snapshot.py` | P2: fold calls; P4: column order, instance axis, `join_index` |
| `src/fabulexa_forge/playback/{types,selection,head}.py` | P3: kw_only, sink, marked-bundle rule, locator; P4: identity domain |
| `tests/test_notices.py` | P1: moved; re-export test |
| 20 test importers incl. `tests/_support/notices.py` | P1: import path |
| `tests/derivations/*`, `tests/exporters/base/{test_any_kind_references,test_renders}.py` | P2: keyword codemod |
| `tests/derivations/test_fold_keywords.py` | P2: the keywords |
| `tests/playback/*` (open/resolve calls) | P3: sink codemod |
| `tests/playback/test_marked_bundle.py` | P3: claims 15–17 |
| `tests/playback/test_selection.py` | P3: locator (claim 14), rules; P4: identity domain |
| `tests/playback/test_shaped_selection.py` | P3: the notices' owners |
| `tests/playback/golden/**` | P4: re-captured once |
| `tests/playback/{test_identity_surfaces,test_join_index,test_tier1_queries}.py` | P4: claims 8, 10, 11, 13; S1 gap |
| `tests/playback/{test_events,test_snapshot,test_copy_order,test_bounded_read,test_consistency}.py` | P4: new default output; claim 12 |

## Sprint end

`~/.claude/handoffs/control2/gate make check` once on the final committed tree (the
port-ledger check and the acceptance gate; about 23 min). Report anything it caught that
a phase gate missed, and every phase's gate minutes. The searches: no
`fabulexa_forge.exporters.notices` in any `.py` under the repo; tier 1 imports no
`exporters` module (the layer test passes); an AST scan finds no positional argument in
any `RecordAtomSelection` / `MembershipAtomSelection` / `PlaybackSelection` call under
`tests`. `git log <phase-4 commit>.. -- tests/playback/golden` is empty. The delivery check
maps claims 8, 10, 11, 13, 15, 16, 17 and the sprint-2 parts of 1, 12, 14, 21 to their
deciding tests by file and line, or lists a gap; phase 5's figures to `results.tsv`. The
for-fold notes name every change visible to loom, a student or an author.

## Sprint decisions

Cut decisions 3, 6 and 7 bind this sprint (cut decision 6 is already met: sprint 1's
stream-head step moved the repeat check to `build_record_id_repeat_sql`, which both heads
call). Added here:

1. **Two shared phases, then one phase with no output change, then one output phase that
   re-captures the goldens, then the measurement.** Every conformant-emit output change
   (identity, the any-kind pair, `join_index`, the column order, the instance axis) lands
   in phase 4, so the goldens are re-captured once and every earlier phase is held
   byte-identical by them. Options: one phase per surface (lost: each would re-capture, or
   leave the golden test red between phases); the output phase before the selection
   surface (lost: the measurement would then precede a phase that edits the same queries'
   resolver, and phase 3's marked-bundle tests would be written against an output still
   moving). *Would change the call:* a surface that cannot be tested without the new
   output.
2. **Tier 1 passes its final fold arguments from phase 2 on; publication changes in
   phase 4.** Both record folds carry every declared identity column and the membership
   fold carries `join_index` from phase 2; the after-image builders publish by category,
   so phase 2's output is unchanged. Options: pass the off values in phase 2 too (lost:
   the copy-ranked fold carries what it ranks, so tier 1 would have to rank with `()` for
   two phases — sprint 1's identity rank silently off — and phase 4 would re-touch every
   fold call). *Would change the call:* none.
3. **The copy-ranked fold carries the `record_identity` it ranks; one argument.** The
   doc's copy order is the published after-image tail, so the ranked identity must be the
   carried identity; tier 1 passes the same set for both, the stream head `()` for both.
   Options: separate `rank_identity` and `record_identity` (lost: no caller wants them to
   differ, and two arguments invite the drift the rank exists to prevent).
   `COPY_RANK_IDENTITY_COLUMNS` becomes `RECORD_IDENTITY_COLUMNS`, the keyword's domain.
4. **S1-4 revisited: the stream head's seek snapshot keeps its after-image-tail copy
   order.** The revisit's premise does not hold: this sprint's fold keywords give state-at
   `record_identity`, not a row ordinal, so the snapshot still has nothing to join
   `copy_rank` on; moving it needs a fourth keyword (`with_row_ordinal` on state-at) that
   no design covers. And there is nothing to save: the snapshot sorts one row per live
   records row, not per event — 121 `host` rows at `slice_at/2` on security-logs (sprint
   1's kit, `p6-clean-seek-half`, snapshot 0.22 s) — while the seek's peak is in its drain
   and tail, which already order copies by `copy_rank`. The tail is the order `copy_rank`
   reproduces, so output is identical either way. The stream-head figures (2.92 / 2.98
   GiB) do not move: the stream head's only diffs are its off keywords and an import
   path, both byte-identical in output. This settles vault finding
   `the-stream-head-s-seek-snapshot-still-orders-a-duplicated-record-s-copies-by-the-full-after-image-tail-not-copy-rank`
   as will-not-fix. *Would change the call:* a stream over a kind with both a wide
   after-image and a live-record count at T near an event-sort's scale (`engine__decision`
   has 438,499 records on security-logs) measured at or above 4 GiB on a duplicated
   bundle.
5. **The re-capture is proved by comparing to the baseline with exactly the named
   additions removed** (phase 4's demo). Removing the named keys and columns, then
   requiring byte equality line for line and row for row, proves nothing else moved —
   values, key order, row order and event order; the position assertions prove each
   addition sits where the contract puts it; the restricted snapshots are checked as the
   baseline filtered, not as "changed". `presentation_id`'s move never shows in the goldens
   (no golden fixture mints one), so claim 10's test decides it. Options: reviewing the
   diff by eye (lost: 162 files); hashing (lost: says that, not where). *Would change the
   call:* none.
6. **The memory answer: queries grow, so measure.** The record event query carries three
   more `VARCHAR` columns per row (payload, not sort key); the membership query one
   `BIGINT` payload column and one last sort component; state-at three columns over at
   most the live records. The `seq` count fold carries none (doc decision 18). Synthetic
   first (`test_tier1_queries.py`, two killed mutants; the claim-3 ratio test), then
   phase 5's four runs. The stream head's queries do not grow (off values).
7. **An identity surface is available when the kind's records table declares it.**
   `None` publishes the declared surfaces; a named undeclared one raises a new
   IdentityAvailable message (`presentation_id` keeps its own). Format 15 declares all
   three on every records table, so the case arises only on a hand-edited bundle; reading
   the sidecar, not the spec, is the rule, and the alternative is an `ExportError` from
   the fold at the first pull instead of a `PlaybackError` at open. Options: the spec's
   column list as always-available (lost: a hard-coded column list); omit silently (lost:
   a strict site never omits — no corrupter drops an identity column, so absence is a
   caller's or a bundle's error).
8. **`identity` keeps its `None` default.** Doc decision 13 says "no new defaults"; this
   one exists, means absence (every available surface, the path the code takes), and loom
   omits it today. Making it required would change every loom selection for no rule.
   *Would change the call:* the owner ruling defaults out of the seam's dataclasses.
9. **`resolve_selection` takes the sink.** Notices are facts of resolution, delivered as
   found, as every other mode's resolver does; returning a list would give tier 1 a
   second notice protocol.
10. **Claim 14 is decided by a test that kills the composing mutant.** A composed name and
    the locator disagree exactly when an owner or property contains `__`:
    `courier__capacity` / `holders` composes a real table's name. That test, with the
    engine-named collections opening and `team` / `tags` raising, replaces sprint 1's grep,
    which matched the bed world's own `team` kind.
11. **The notice move's review proves the importer diffs mechanically** (phase 1 read
    set) instead of reading 40 files in full: the change is one path substitution, and
    a multiset comparison per file shows exactly that.
12. **Phase 2's review is two reviewers with disjoint read sets** so every source file is
    read in full: the mode callers alone are about 5,000 lines.
