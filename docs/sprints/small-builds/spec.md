# Sprint: small-builds

Three of the four small builds the owner ruled on 2026-12-11 (forge decision sheet,
vault `forge-decision-sheet-for-the-finish-plan-twelve-rulings-on-design-sized-findings`):
S2's `join_index` in the membership feeds, S8's engine kinds in `init --mode source`,
S9's corrupt configs in dataset packs. The fourth, S5, proved design-sized at planning
and is proposed to control for `/arch-design` (Decision 1); it is not in this sprint.

## Purpose

A consumer replaying a membership feed (a queue's waiters, a bed's holders) gets the
engine's own join order and each membership row's key; an author's first `init --mode
source` extract carries the world's decision log, bookings and queues; and a dataset
pack carries its data-quality lesson (`corrupt.yaml`) beside its export configs.

## Scope

**Capabilities touched:**
- streaming: membership-events streams publish `join_index` and order same-instant ties
  by it (JSONL, Debezium, the stream-shaped playback head and the mixer inherit it)
- source: the event log's membership sources carry `join_index` in `changes` and number
  same-instant ties by it; `init --mode source` proposes every engine kind's table
  active
- playback: tier-1 membership answers order by `join_index` before the field tail
- derivations: the membership-events and membership-state-at folds always carry and
  order by `join_index` (the `with_join_index` keyword is removed)
- dataset distribution: the pack builder packs a corrupt config

**Not included:**
- **S5** (every declared defect visible per export mode; an unresolved reference as its
  raw id): proposed for `/arch-design` (Decision 1). S4 waits on it.
- **The queue-state export** (stage 5): deferred until a world has priority waits
  (owner, S2). This sprint builds only the join-order part.
- **Mixer presets in packs**: will not do (owner, S9; the preset belongs to loom).
- **A pack's folder README**: S7's (batch B decision 8). Packs still ship none.
- **Junction proposals in `init --mode source`** stay commented (Decision 9).
- **`init --mode dimensional`** keeps engine kinds commented (Decision 11).
- **Publishing a pack** or authoring a manifest entry: §7's release (the catalog is
  empty; nothing is uploaded).

## Breaking Changes

- `build_membership_events_sql` and membership-events `fold_row_column_names` lose the
  `with_join_index` keyword: the fold always carries `join_index`. Internal API; the
  three callers (source, streaming, playback) and the derivations tests move with it.
- A membership-events stream's event payload gains a `join_index` entry (JSONL `after`,
  Debezium `after` and value schema). A consumer that pins the payload's key set sees one
  more key. Same-owner, same-instant membership events change relative order on an emit
  where the element-value order differs from the join order (`seq` renumbers there).
- A source event log's membership `create` / `destroy` rows gain a `join_index` entry
  first in `changes`; same-instant ties renumber `id`. An author drops it with the
  source's `ignore: [join_index]`.
- Playback tier-1 membership answers and `snapshot` order `join_index` before the field
  tail.
- `init --mode source` proposes engine-kind tables active under new names; an author who
  re-runs `init` gets a different proposal. Committed configs are unaffected.

## Success Criteria

- [ ] A membership stream's every event carries `join_index` (digit-form codec text),
      and two joins of one owner at one instant come in `join_index` order even when
      their element values sort the other way (JSONL, Debezium, stream playback).
- [ ] A source event log's membership `create` / `destroy` carries
      `"join_index": [null, "<n>"]` / `["<n>", null]` first in `changes`, `ignore` and
      `rename` address it, and `id` numbers same-instant ties in join order.
- [ ] Playback tier-1 `events` and `snapshot` order membership ties by `join_index`
      before the field tail.
- [ ] `init --mode source` on the spanning fixture proposes `decision`, `pairing`,
      `queue` active state tables, a `versions` source for each engine kind with a tracked
      property under its short `item_type`, and parses, plans and exports clean unedited.
- [ ] On a synthetic corrupted emit, a defect on `records__engine__decision` shows in the
      unedited source proposal's `decision` table.
- [ ] saas-billing's `corrupted-source` merge-gate row, re-run once, reports how many of
      the 12 operations now reach the export (was 3).
- [ ] The pack builder packs a `corrupt.yaml` through `load_corrupt_config`; its loader
      refusal is a build refusal.
- [ ] Each canonical doc an author or consumer reads states the new behaviour (per-phase
      Docs lists).

## Contracts

### Phase 1 — `src/fabulexa_forge/derivations/membership_events.py`

```python
def fold_row_column_names(
    sidecar: "Sidecar",
    owner_kind: str,
    property_name: str,
    fields: Sequence[str],
) -> list[str]:
    """The membership-events fold's row column names, in emission order.

    MEMBERSHIP_EVENT_COLUMNS (the four fixed prefix columns), then 'join_index',
    then resolve_membership_columns' payload columns after its leading 'record_id'
    — the single column-name list matching build_membership_events_sql's SELECT
    order. Shared by every caller that destructures a fold row by name (the source
    event log, the streaming engine, the playback seam).

    Args:
        sidecar: The open emit's sidecar.
        owner_kind: The membership table's owner kind.
        property_name: The membership property name.
        fields: The selected element-schema field names (bare).

    Returns:
        'record_id', 'event_sim_time', 'event_class', 'op', 'join_index', then one or
        two payload columns per selected field in element-schema declaration order.

    Raises:
        TableNotFoundError: No membership entry for (owner_kind, property_name).
        ExportError: A selected field resolves to no elem__/member__ column.
    """


def build_membership_events_sql(
    sidecar: "Sidecar",
    fork_path: str,
    owner_kind: str,
    property_name: str,
    fields: Sequence[str],
    *,
    ordered: bool,
) -> str:
    """Build the membership join/leave event stream for one membership table.

    Unpivots each interval of the table Sidecar.membership_table(owner_kind,
    property_name) locates (filtered to fork_path) into a join at joined_sim_time
    and, when left_sim_time is non-null, a leave at left_sim_time. Columns are
    fold_row_column_names' for the same arguments: join_index (BIGINT, never cast)
    first after op, the owner record_id and every element-field column
    CAST(... AS VARCHAR). Under `ordered`, ORDER BY (event_sim_time, event_class,
    record_id, join_index, then the selected-field columns in
    resolve_membership_columns order, each NULLS FIRST, a reference field by
    member__<f>__kind then member__<f>__id). (record_id, join_index) is the
    contract's row key, so on a conformant emit the order is total before the
    field tail and two joins of one owner at one instant come in the engine's join
    order (contract § Membership-category tables, Join order; C20); the tail only
    orders a corrupted emit's repeated join_index. Reads only the membership table
    and the sidecar.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from require_single_branch.
        owner_kind: The membership table's owner kind.
        property_name: The owner's membership property.
        fields: The selected element fields.
        ordered: True returns the statement with its declared ORDER BY; False the
            same statement without it, for a caller that states the order at its
            own outermost SELECT. Required: every caller states it.

    Returns:
        The membership event SELECT.

    Raises:
        TableNotFoundError: No membership entry for (owner_kind, property_name).
        ExportError: A selected field does not resolve to elem__/member__ columns.
    """
```

### Phase 1 — `src/fabulexa_forge/derivations/membership_state_at.py`

```python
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
    """Build the canonical membership containment SELECT at one horizon.

    Unchanged but for the declared order, which becomes (joined_sim_time,
    record_id, join_index, <field tail>): join_index, with record_id the row's key,
    orders one owner's members by the engine's join order; the field tail (each
    CAST(... AS VARCHAR) NULLS FIRST) only orders a corrupted emit's repeated
    join_index. Matches build_membership_events_sql, so both halves of a playback
    seek (snapshot, then events) agree on one order.

    Args, Returns, Raises: as today.
    """
```

### Phase 1 — behaviour of the three consumers (private code; stated, not signed)

- **Streaming** (`exporters/streaming/engine.py`, `debezium.py`; `playback/stream_render.py`
  renders the same bytes): a membership event's after-image carries `join_index`,
  digit-form codec text like every other after-image value (streaming.md § the one
  codec), placed after the owner identity entries and before the element fields (the
  contract's column positions). It is published on every membership stream, not
  selectable through `fields`; per-stream `rename` renames it under its contract
  column name (`rename: {join_index: queue_position}`), and an output-key collision
  (an element field named `join_index`) is the existing collision refusal of the
  stream's naming authority, resolved by `rename`. The stream's order key moves to
  `(event_sim_time, event_class, record_id, join_index, <field tail>)` for membership
  streams. `build_debezium_value_schema` declares the field as a string field at the
  same position, so the schema equals the event's keys.
- **Source event log** (`exporters/source/plan.py`, `exporters/source/events.py`): a
  membership source's audited set gains `join_index`, in the default set and first
  (the membership table declares it before every element column), addressable by
  `only`, `ignore` and `rename` like an element field, its output key colliding by the
  existing `changes`-key rules. A join renders `[null, "<n>"]`, a leave `["<n>", null]`
  (never NULL, so never omitted). The log's total order puts a membership source's
  `join_index` where a records source's row ordinal stands, before the field tail.
- **Playback tier 1** (`playback/events.py`, `playback/snapshot.py`): the fold carries
  `join_index` as today; the membership event order and the snapshot order become the
  folds' new order. `PlaybackEvent.join_index` is unchanged.

### Phase 2 — `src/fabulexa_forge/exporters/source/init.py`

```python
def generate_source_init_config(emit: "Emit", notice_sink: "NoticeSink") -> str:
    """A commented candidate `mode: source` config, a pure function of (emit, code
    version), proposed from the registries, never from table names.

    `source.tables`: each type in type-name order, then each engine kind in name
    order, gets one active `state` table. A type's table is named for the type; an
    engine kind's for its kind name with the contract's engine namespace removed
    (`engine__decision` -> `decision`: every engine kind's name is `engine__` plus
    its name, contract § Records-category tables), headed by its registry
    description and, on a zero-row kind, the no-rows comment types already get. A
    proposed name equal to an earlier active proposal's (an engine kind whose short
    name equals a type's, or the `versions` stub's) is emitted commented with the
    collision comment. Each collection keeps its commented junction stub, name left
    for the author.

    `source.events` (`versions`): one active source per kind — types, then engine
    kinds — carrying a class-tracked property; an engine kind's source carries
    `item_type: <its short name>`, so the log's item_type and the table the author
    dereferences it against are one name. Untracked kinds and membership sources stay
    commented alternatives. The stub is commented, as today, when no kind carries a
    tracked property or the name collides.

    A reference whose every target kind has no active table (reachable only when a
    collision comments an engine kind's table) keeps today's `ignore:` entries and
    comments on the type's table and its `versions` source. `keys`, the slice_only
    notices and the documentation annotations are unchanged. The active part,
    unedited, parses, plans and exports clean on a conformant emit.

    Args:
        emit: The open emit.
        notice_sink: Receiver for the 'slice-only-column-omitted' notices.

    Returns:
        The proposal's YAML text.

    Raises:
        TemporalClassUnavailableError: A consulted column's temporal pair is
            unavailable (non-conformant emit).
    """
```

### Phase 3 — `tools/build_dataset_pack.py`

```python
def _load_packed_config(
    dataset_name: str, config_name: str, config_path: Path
) -> "ExportConfig | StreamConfig | CorruptConfig":
    """Load one configs entry through the loader its top-level shape names.

    A top-level `mode` key means load_export_config, `streams` load_stream_config,
    `operations` load_corrupt_config (the corrupt grammar's required list); the
    document is then re-loaded through that loader for its own diagnostics.

    Args:
        dataset_name: The manifest entry's name, for the error prefix.
        config_name: The configs entry's filename, for the error prefix.
        config_path: The config file's path.

    Returns:
        The validated ExportConfig, StreamConfig or CorruptConfig.

    Raises:
        PackBuildError: The document has none of `mode`, `streams`, `operations`
            ("neither an export, a stream nor a corrupt config"), or the chosen
            loader refuses it (its own diagnostic, prefixed
            "dataset '{name}': config '{cfg}': ").
    """
```

`_packed_config_members` packs a corrupt config as its own member and nothing else (a
corrupt config names no file); its docstring names the third loader.

## Phases

Order: S2 first (the only shared-surface change and the largest; its full `make check`
runs early), then S8 (its real run reads the final source code, S2 included), then S9.

### Phase 1: Membership feeds carry the engine's join order

**Delivers:** S2's join-order part. The membership folds always carry and order by
`join_index`; streaming, the source event log and playback publish and follow it.
**Demo:** a synthetic emit whose owner gains two members at one instant with element
values sorting against join order: the JSONL stream, the Debezium value schema, the
source log's `changes` and `id`s, and playback tier-1 `events` each show `join_index`
and the join order.
**Contracts:** Phase 1 contracts above.
**Steps:** `source → author (3 files)`. Atomic: the keyword removal and the payload change
turn every un-migrated assertion red, so the source step also migrates the four
derivations test files, regenerates the goldens and fixes every existing test its change
turns red in the phase's area suites. Planning measured that set as small: with
streaming's fold flipped to carry `join_index`, all 1,460 streaming and playback tests
still passed (5.7 min), because the stream payload is keyed through the stream's naming
resolver, not pinned key by key. The author step writes the three new test files.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/derivations/membership_events.py` |
| Modify | `src/fabulexa_forge/derivations/membership_state_at.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/debezium.py` |
| Modify | `src/fabulexa_forge/playback/stream_render.py` |
| Modify | `src/fabulexa_forge/playback/events.py` |
| Modify | `src/fabulexa_forge/playback/snapshot.py` |
| Modify | `src/fabulexa_forge/exporters/source/plan.py` |
| Modify | `src/fabulexa_forge/exporters/source/events.py` |
| Modify | `tests/derivations/test_fold_keywords.py` |
| Modify | `tests/derivations/test_fold_sql_golden.py` |
| Modify | `tests/derivations/test_membership_events.py` |
| Modify | `tests/derivations/test_membership_state_at.py` |
| Create | `tests/derivations/test_membership_join_order.py` |
| Create | `tests/exporters/streaming/test_membership_join_index.py` |
| Create | `tests/exporters/source/test_event_log_join_index.py` |
| Create | `docs/sprints/small-builds/demos/phase_1_join_order.py` |

Plus any existing test the change turns red (fixed in the source step, each named in the
phase note) and the regenerated goldens under
`tests/derivations/golden/`, `tests/exporters/streaming/golden/` and
`tests/playback/golden/` (regenerated through `tests/_support/golden.py`'s switch; every
golden diff read and named in the phase note as join_index added or a tie reordered).

**Tests (new):**
- Fold, synthetic emit (`sidecar_builder.write_emit`): one owner, two joins at one
  instant, `join_index` 0 holding element value `b` and 1 holding `a`: membership-events
  rows come `join_index` 0 then 1; membership-state-at rows likewise. Mutant: the field
  tail ahead of `join_index` in either ORDER BY → assertion fails (recorded).
- Fold: `fold_row_column_names` has `join_index` fifth for no fields, a scalar field and
  a reference field; the SELECT's columns equal it.
- Fold, corrupted emit: two rows repeating one `(record_id, join_index)` order by the
  field tail, deterministically across two runs.
- Streaming JSONL: every membership event's `after` has `join_index` as digit text,
  after the owner identity entries and before the fields; the same-instant pair comes in
  join order; `rename: {join_index: queue_position}` renames it; an element field named
  `join_index` without a rename is refused by the naming authority, and renaming either
  resolves it. Mutant: the payload without `join_index` → fails.
- Debezium: the membership value schema's fields equal the event's `after` keys,
  `join_index` a string field at its position; the stream-playback render's bytes equal
  the driver's for the same events.
- Source log: membership `create` / `destroy` `changes` begin with `join_index`;
  `ignore: [join_index]` drops it, `only: [join_index]` keeps only it, `rename:
  {join_index: position}` renames it; an element field whose output key is
  `join_index` collides as today; the same-instant pair's `id`s follow join order.
  Mutant: order by fields before `join_index` → fails.
- Playback tier 1: `events` and `snapshot` over the same-instant pair answer in join
  order; `seek` (snapshot then events) agrees with one `events` pass.

**Existing tests that must still pass:** `tests/derivations`, `tests/exporters/streaming`
(mixer included), `tests/exporters/source`, `tests/playback`, `tests/test_cli_stream.py`,
`tests/test_version_literal_hygiene.py` (new files added).

**Docs (in the phase; required by RULES):** `derivations.md` (membership-events: keyword
gone, order; membership-state-at order; § Rationale "Identity and `join_index` are
opt-in"), `streaming.md` (membership payload, the one-codec paragraph, the order key,
Debezium value schema, § Forward constraints: the join-order item retired with the
pointer to this ruling, § Boundaries "Provenance and join order on the wire"),
`stream-playback.md` where it states the membership payload, `source.md` (§ The event
log: membership `changes` rows and the "does not audit `join_index`" paragraph;
§ Ordering and determinism's event-log key), `playback.md` (the three order
statements and "`join_index` is always published, and last"),
`docs/migrations/loom-base-format-19.md` (what loom reads: the payload key and the
order), `CAPABILITIES.md` (§ Queue-state export: join order shipped in the feeds, the
export deferred until a world has priority waits; streaming and source entries),
`docs/architecture/README.md` § Status and `CLAUDE.md`'s phase table row 5 (the
export stays planned; the join-order part shipped).

### Phase 2: Source init proposes every engine kind active

**Delivers:** S8. The unedited source proposal carries the world's decision log,
bookings, queues and waiters as state tables, and an engine kind with a tracked property
in `versions`.
**Demo:** the spanning fixture's proposal excerpt (the three engine-kind tables, the
`versions` sources), its unedited export's table list with row counts equal to the
census, and a `null_cells` defect on `records__engine__decision` visible in the exported
`decision` table.
**Contracts:** `generate_source_init_config` (Phase 2 contract).
**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/source/init.py` |
| Modify | `tests/exporters/source/test_init.py` |
| Modify | `tests/test_cli_init.py` |
| Create | `tests/integration/test_corrupt_source_init.py` |
| Create | `docs/sprints/small-builds/demos/phase_2_engine_kinds_in_source_init.py` |

`docs/qa/merge-gate/matrix.md`, `matrix.tsv`, `configs/saas-billing/*`,
`profiles/saas-billing/*` and `domain-reading.md` are rewritten by the real run below
(a QA report, not an architecture doc).

**Tests:**
- Spanning fixture: active `- name: decision` / `kind: engine__decision`, `pairing`
  (with the no-rows comment), `queue`, each headed by its registry description, after
  the types in name order; the junction stubs unchanged and commented.
- Spanning fixture: `versions` has an active `- kind: engine__queue` with
  `item_type: queue` (its tracked `head`), and every other engine kind active or a
  commented alternative exactly as the sidecar's temporal classes say (read them from
  the fixture, do not assume); `courier`'s `ignore:` lines into `engine__queue` are
  gone.
- Collision (synthetic emit with a type `decision` and `engine__decision`): the
  engine-kind stub is commented with the collision comment, and a type's reference
  into `engine__decision` keeps its `ignore:` entries on the table and the `versions`
  source.
- Self-gating: the unedited spanning proposal loads, plans and exports clean; `decision`
  has `records__engine__decision`'s row count; the log's `engine__queue` rows carry
  item_type `queue`.
- Corrupt-then-source (the synthetic twin of the saas-billing run): a `null_cells`
  operation on one `records__engine__decision` cell, then the unedited proposal's source
  export shows that cell NULL in `decision` and nowhere else changed. Mutant: engine
  kinds proposed commented again → fails (recorded).
- `tests/test_cli_init.py`: the CLI's source proposal for its fixture (with the
  fact-role engine kind `engine__zone`) carries the active `zone` table.

**Real runs (once each, `~/.claude/handoffs/control2/gate --exclusive`; the synthetic
twin above passes first):**
1. saas-billing merge-gate rows `source`, `corrupt-every-op`, `corrupted-source` via
   `tools/merge_gate.py --only` with `--wrap "$HOME/.claude/handoffs/control2/gate
   --exclusive"` and `--report docs/qa/merge-gate`, the format-19 bundle copied from
   `~/.cache/forge-control/emits/4a284c048/saas-billing/bundle` into the worktree's
   gitignored `docs/examples/saas-billing/bundle` (never committed; the checked-in copy
   is an older format). Read `defects.json` against the clean and corrupted source
   exports, as `domain-reading.md` does, and record how many of the 12 operations reach
   the export (was 3). Rewrite domain-reading.md's saas-billing source and
   corrupted-source entries and the "Unedited `init` proposals" finding from the run;
   say there that parent-child's init rows predate this change (the §7 matrix refresh
   re-runs them).
2. security-logs: the unedited `init --mode source` proposal exported once with
   `/usr/bin/time -v`, THP recorded, to re-measure the figure source.md § Ordering and
   determinism states (2.80 GiB at planning time); it must stay under 4 GiB. A peak
   over 4 GiB stops the phase and goes to control.

**Existing tests that must still pass:** `tests/exporters/source`, `tests/integration`,
`tests/test_cli_init.py`, `tests/qa`, `tests/test_version_literal_hygiene.py`.

**Docs:** `source.md` (§ `init --mode source` inference contract table and prose, the
"reference into a commented-out table" example, § Rationale "`init` mirrors
dimensional's registry proposal" rewritten as why source now differs, the "`init`
ignores an unshipped reference" bullet, the memory figure), `CAPABILITIES.md` (source
`init` entry), `.claude/skills/export-config/SKILL.md` (the `init --mode source`
bullet), the `domain-reading.md` rewrite above.

### Phase 3: Dataset packs carry corrupt configs

**Delivers:** S9. A manifest entry may list a corrupt config; the builder loads it
through the corrupt loader and packs it.
**Demo:** a pack built from a scratch dataset directory (a synthetic emit, an export
config and a `corrupt.yaml`) through the builder's own entry point; the archive's
member list; `fabulexa-forge corrupt` run on the extracted pack's bundle with the
extracted `corrupt.yaml`, exit 0, `defects.json` written.
**Contracts:** `_load_packed_config` (Phase 3 contract).
**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Modify | `tools/build_dataset_pack.py` |
| Modify | `tests/datasets/test_pack_builder.py` |
| Create | `docs/sprints/small-builds/demos/phase_3_corrupt_in_pack.py` |

**Tests:**
- An entry listing `corrupt.yaml` packs it at the archive root; the archive is
  byte-identical across two builds; the extracted file loads through
  `load_corrupt_config`.
- A `corrupt.yaml` its loader refuses (an empty `operations` list) is a build refusal
  carrying the loader's diagnostic under the `dataset '<name>': config '<cfg>': `
  prefix.
- A document with none of `mode`, `streams`, `operations` is refused with the new
  message. Mutant: the `operations` branch removed → the packing test fails (recorded).

**Existing tests that must still pass:** `tests/datasets`, `tests/test_cli_datasets.py`,
`tests/test_version_literal_hygiene.py`.

**Docs:** `datasets.md` (§ Pack layout, § Pack builder "Every packed config loads
through its loader", and a line that a corrupt config's next-step command is authored
in the entry like any other; § Boundaries unchanged), `CAPABILITIES.md` § Dataset
distribution (already says "corrupt"; check it is now true and says nothing about
presets).

### Sprint end

The full `~/.claude/handoffs/control2/gate make check` runs once on the final committed
tree (about 28 min), then control's Kafka rig (`make kafka-up`, `gate make kafka-it`,
`make kafka-down`) — S2 changes the stream payload the Kafka tests read. For TRIAL.md:
each phase gate's minutes and anything the sprint-end run caught that a phase gate
missed.

## Gates and agent rules (RULES v2; binding on every agent this sprint runs)

- Phase 1 changes a shared surface (the derivations folds): its gate is the full
  `~/.claude/handoffs/control2/gate make check`. Phases 2 and 3 gate on their area suites
  (state.yaml `phases.<N>.gate`). Name each suite and its minutes in the phase note.
- Area suites run in shuffled order. Never pass `-p no:randomly`. Every phase runs
  `tests/test_version_literal_hygiene.py` (each adds test files).
- Single tests and one-off scripts run under `timeout 300`; a real-emit export under
  `timeout 900`. A timeout is a failure to diagnose.
- A background gate reports pytest's or make's own exit code, never a trailing `tee`'s.
  Read pytest's summary line before any commit.
- Every real-emit run goes through `~/.claude/handoffs/control2/gate --exclusive`, one at
  a time, default four DuckDB threads and the 3 GiB limit (`FABULEXA_FORGE_DUCKDB_*`
  unset), peak from `/usr/bin/time -v` with `cat /sys/kernel/mm/transparent_hugepage/enabled`
  beside it. Never `flock` the lock files. Each real run runs once; its output is its
  evidence, recorded in the phase commit message.
- Real emits only from `~/.cache/forge-control/emits/4a284c048/` (built from the freeze
  worktree); never write in `~/projects/fabulexa_composite` or its worktrees. Nothing
  under `docs/examples/*/bundle` or `docs/examples/*/exports` is committed.
- Every behaviour change has a synthetic-emit test with a named mutant killed by an
  assertion (`tests/_support/sidecar_builder.py`, `write_emit`, or the spanning
  fixture). A mutant check edits a copy, or restores the file and proves it with `cmp`.
- Phase reviews list every file of the diff they read and cite each claim's deciding test
  by file and line. Docs are read in full where changed. An approval without both is
  re-run.
- Parallel agents in one worktree get disjoint file lists.
- Kill by PID, never `pkill -f`.
- `rm` only a literal path, or `"${VAR:?}"` of a variable set in the same command. Never a
  command substitution or a path read from a file, never chained after another command.
- Never write a bare base-format version literal in a test or source file; compare
  against `SUPPORTED_BASE_FORMAT_VERSION`.
- A DuckDB cursor does not inherit its connection's time zone; set it on the cursor.
- Code navigation is cclsp-first for named symbols.
- Do not push, merge, tag or upload. Never touch `~/projects/leos_claude_starter`.

## Decisions

1. **S5 is design-sized; it goes to `/arch-design`, not this sprint** (escalation kind
   4, proposed to control). A synthetic probe (spanning fixture, every operation,
   source / dimensional / base / streaming / playback; scripts and reports kept at
   `~/.claude/handoffs/small-builds/s5probe/`) found four distinct mechanisms, not one
   rendering rule:
   - an unresolved reference renders NULL in source (`edge_translation_join`; junction
     member ids, log payloads), dimensional FKs (`build_reference_fk_expr`, the
     membership FK) and base's `<p>_key` under `record_index` (a join; `prop__<p>` is
     dropped there). The raw value differs by surface: the id under `record_id`, the
     bundle's own `ref_index__<p>` under `record_index` (stale after `delete_rows`,
     negative after `dangle_reference`) but only for a records reference's current
     value, none for a membership member or a history value or `presentation_id`.
     Dimensional deliberately keeps a warehouse free of dangling FKs even on a marked
     bundle (dimensional.md § Over a corrupted bundle), so the ruling reverses a
     recorded posture there, across multi-hop and point-in-time paths;
   - a same-instant collision is hidden in every mode through the one carry builder
     (`build_tracked_carry_sql`, used by row-state-events and versioned-intervals,
     whose recorded rule resolves a tie to the least value) and base's
     `build_history_asof_join`;
   - a `null_cells` / `mutate_cells` defect on a tracked column shows in source's state
     table and dimensional's records grain only: the log, streaming, playback and base
     rebuild tracked values from `history`. Which authority each mode reads at the
     tape's end is a design question, not a rendering fix;
   - `duplicate_rows`: base at the tape's end crashes (DuckDB "More than one row
     returned by a subquery", `_seriesless_fill_exprs`), and dimensional turns one
     duplicated record into seven extra rows (cause unconfirmed).
   One design covers all four with one rule per mode. Options considered: plan the
   raw-id half now (lost: the surfaces' raw values and dimensional's posture are design
   decisions, and the other three mechanisms would be designed apart from it); plan
   everything as phases (lost: three mechanisms with recorded contrary rules in shared
   folds, sized M–L, would be invented by implementers). What would change the call:
   control ruling the record_index / presentation_id rendering and the tape's-end
   authority, which would shrink the design to a short spec.
2. **The folds always carry `join_index`; the keyword is removed.** Every consumer now
   publishes or orders by it, so a keyword selecting "without" would be a dead option.
   Lost: keeping the keyword with every caller passing True (an option nobody takes).
3. **Order: `join_index` right after `record_id`, the field tail after it.**
   `(record_id, join_index)` is the row key, so the tail never decides on a conformant
   emit; it stays to keep a corrupted emit's repeated key deterministic. Lost:
   `join_index` last (today's tie-break-only placement — that is the field-value order
   the ruling replaces). Applied to membership-events and membership-state-at alike so a
   playback seek's two halves agree.
4. **A stream always publishes `join_index`; it is renameable, not selectable.** It is
   the membership row's key with the owner: without it a consumer cannot pair a leave
   with its join when an owner holds equal members twice, or replay the queue's order —
   the reason the ruling exists. Playback already publishes it always. Lost: an opt-in
   entry in `fields` (a feed whose own key is optional teaches that join order is
   optional) and a typed JSON number (the stream's one codec ships every value as text;
   a number would be the first exception).
5. **The source log carries `join_index` as a `changes` entry, default-in and
   addressable.** `changes` is where a membership row says what joined or left; the
   membership table declares `join_index` before its element columns, so it is first by
   the existing declaration-order rule. Addressable by `only` / `ignore` / `rename`
   like the junction table's own `join_index` column (selectable, omittable,
   renameable). Lost: a new fixed log column (NULL on every records row of a
   polymorphic log) and leaving it out (the log's `id` would follow an order its rows
   cannot show).
6. **The queue-state export stays deferred** (owner, S2). The finding records that
   the join-order part shipped here and the export waits for a world with priority
   waits.
7. **Every engine kind's table is active, not only decisions and bookings.** The
   finding asks to align source with streaming, which streams every engine kind; a
   first extract of a ride-sharing or nhs world without its queue and waiter tables
   hides the very queueing a student looks for. Lost: a named list (`decision`,
   `booking`) — kind names hard-coded in domain-agnostic code; and selection by the
   registry `role` — source init reads no role (source.md), and `role` says warehouse
   shape, not whether an app database holds the table.
8. **An engine kind's table is named for its kind without the engine namespace**
   (`decision`, `booking`, `queue`, `waiter`, `pairing`), and its `versions` source
   carries the same name as `item_type`. Source init's rule that no active name carries
   the base layer's machinery vocabulary stays true; the names read like the type
   tables beside them, and the log's `(item_type, item_id)` dereferences against the
   table of that name. The namespace is contract-defined (`engine_owned` ⇔ an
   `engine__` name), so this composes nothing from a table name. No type on any named
   world at 4a284c048 shares a short name with an engine kind; a collision uses the
   existing collision rule. Lost: the kind name verbatim (`engine__decision`: streaming
   does this for topics, but an app-database table named for the producer's
   vocabulary teaches the base layer, not the domain) and a placeholder name (the
   unedited proposal would not export, breaking init's self-gating bar).
9. **Collections stay commented junction stubs.** The ruling covers the decision and
   booking tables; a junction's name and whether an extract wants it (a decision's
   bindings, a type's roles) remain the author's call. saas-billing's
   `distort_intervals` defects therefore still do not reach its unedited source
   export. What would change the call: a ruling that a first extract carries bindings.
10. **An engine kind with a tracked property gets an active `versions` source**, by the
    same rule as a type: one rule over every records kind the proposal ships. Lost:
    tables active but their history commented (half an extract).
11. **`init --mode dimensional` keeps engine kinds commented.** Its stubs need a
    `dim_` / `fact_` role name and a grain per kind; the ruling is about source. The two
    inits now differ on purpose; source.md § Rationale says why.
12. **The unshipped-reference `ignore:` mechanism stays.** It is reachable when a name
    collision comments an engine kind's table; deleting it would ship a reference into
    a table the proposal comments out in that case.
13. **S8's acceptance re-runs only saas-billing's three rows and re-measures
    security-logs' init peak.** The brief asks for saas-billing's reach; the init
    source export gains the decision table, so the documented init peak (security-logs,
    the widest emit) is re-measured once. parent-child's init rows are left to the §7
    matrix refresh (named in domain-reading.md).
14. **The builder recognises a corrupt config by its `operations` key; `get` needs no
    code.** `operations` is the corrupt grammar's required list (an export config has
    `mode`, a stream config `streams`). Next-step commands are authored per manifest
    entry, so a corrupt command is authored with the entry at §7's release; the catalog
    is empty today. Folder READMEs stay out of packs (S7).
15. **Phase order S2, S8, S9.** S2 is the one shared-surface change and the largest, so
    its full `make check` runs first; S8's real run then reads the final source code.

## What Doesn't Change

- `exporters/source/renders.py`, `edge_translation_join` and every reference rendering:
  S5's design owns them.
- `derivations/row_state_events.py`, `properties.py` (`build_tracked_carry_sql`),
  `versioned_intervals.py`, base's renders: S5's design.
- The junction render's `join_index` column (already default, selectable, renameable).
- The dimensional exporter and `init --mode dimensional`; `init --mode streaming`.
- `tools/every_operation.py`, `tools/merge_gate.py`: run, not changed.
- The dataset manifest (`manifest.yaml` stays empty with its `empty_reason`) and
  `datasets get`.
- Curated example configs under `docs/examples/`.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/derivations/membership_events.py` | `with_join_index` removed; join_index always carried; order by it before the field tail |
| `src/fabulexa_forge/derivations/membership_state_at.py` | Declared order `(joined_sim_time, record_id, join_index, <tail>)` |
| `src/fabulexa_forge/exporters/streaming/engine.py` | Membership after-image carries join_index; order key; naming authority |
| `src/fabulexa_forge/exporters/streaming/debezium.py` | Membership value schema declares join_index |
| `src/fabulexa_forge/playback/stream_render.py` | Stream-head render and schema follow the payload |
| `src/fabulexa_forge/playback/events.py` | Tier-1 membership order follows the fold |
| `src/fabulexa_forge/playback/snapshot.py` | Snapshot membership order follows the fold |
| `src/fabulexa_forge/exporters/source/plan.py` | Membership audited set gains addressable join_index |
| `src/fabulexa_forge/exporters/source/events.py` | Membership `changes` entry and log order |
| `src/fabulexa_forge/exporters/source/init.py` | Engine kinds active, short names, versions sources |
| `tools/build_dataset_pack.py` | Corrupt configs load and pack |
| `tests/derivations/*` (4 modified, 1 created) | Keyword removal; join order |
| `tests/exporters/streaming/test_membership_join_index.py` | New: stream payload and order |
| `tests/exporters/source/test_event_log_join_index.py` | New: log entry and order |
| existing tests the change turns red | Expected payloads and orders gain join_index (named in the phase note) |
| goldens under `tests/*/golden/` | Regenerated, each diff named |
| `tests/exporters/source/test_init.py`, `tests/test_cli_init.py` | Engine kinds active |
| `tests/integration/test_corrupt_source_init.py` | New: corrupt-then-unedited-source reach |
| `tests/datasets/test_pack_builder.py` | Corrupt config packing |
| `docs/sprints/small-builds/demos/phase_{1,2,3}_*.py` | Phase demos |
