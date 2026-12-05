# Sprint: stream-presentation

Doc 5 sprint 2 of 3 (cut: `docs/sprints/streaming-mixer-and-stream-playback-cut.md`).
Design: `docs/architecture/pending/streaming-mixer-and-stream-playback.md`, cited as "the
doc". The doc is the WHY; read the decision named in each phase before implementing it
(§ Engine-written columns, § The any-kind reference pair, § Membership tables through
the reader, § `init --mode streaming`: Decisions 12–19). Do not re-decide it. This
sprint's own decisions are in § Decisions below.

## Purpose

A stream presents what format 15 added the way the source mode already does: an any-kind
reference publishes as `<p>` / `<p>_kind`, `where` keys are base column names, every
membership table is found through the reader's locator, and `init` proposes every records
kind as an active stream named by its kind, so an author's unedited proposal streams
clean and a hand-written config carries its predicates between modes unchanged.

## Scope

**Capabilities touched:**
- streaming presentation: the any-kind pair `<p>` / `<p>_kind` with per-row translation
  through the named kind's elected surface (Decision 15); engine-written columns as
  ordinary payload, tested (Decision 12); no provenance or `join_index` published
  (Decision 14, unchanged behaviour, nothing to build)
- streaming selection: `where` keyed by base column names (`prop__<p>`, `origin`,
  `origin_number`, `ref_kind__<p>`) through one key rule shared with source
  (Decision 13; this sprint's Decision 2)
- streaming validation: membership tables located through `Sidecar.membership_table`,
  reference fields through the reader's `membership_reference_fields` (Decision 16)
- `init --mode streaming`: types then engine kinds, each an active stream named by its
  kind; membership alternatives commented out under placeholder names; `[]` for empty
  lists; the collision guard and `<K>_<p>` auto-name deleted (Decisions 17–19); a
  commented `debezium:` skeleton naming the source identity the author must add
  (this sprint's Decision 5, sprint 1 finding F5)
- port ledger: the 29 `streaming` entries leave; the `streaming` area is empty

**Not included:** the seven stream recipes over the bed world, the conformant
row-state-events emits and the recipe ledger entries (sprint 3; `membership-owner-where`
stays ledgered and keeps its bare key until then). The real-emit check (claims 40–48)
is control's. The mixer's feed close (a sprint 1 decision held for the fold).

## Breaking Changes

- A streaming `where` keyed by a bare property name is refused
  (`StreamWhereColumnUnresolved`); the same selection is written `prop__<p>`. `origin`,
  `origin_number` and `ref_kind__<p>` become addressable. The refusal messages take the
  doc's wording (§ Validation Rules → Business Rules).
- A stream selecting an any-kind property publishes `<p>` then `<p>_kind`; under a
  non-`record_id` election `<p>` renders the elected surface of the kind its row names.
  The Debezium value schema gains the `<p>_kind` field.
- An absent membership collection's message becomes
  `"stream '{name}': membership '{K}.{p}' has no membership table in this emit"`.
- `init --mode streaming` output changes: kind order (types by name, then engine kinds by
  name, instead of sidecar table order), membership names become placeholders, empty lists
  are `[]`, collision NOTE lines disappear, the trailing Debezium hint becomes a commented
  skeleton.
- `exporters.streaming.routing.membership_reference_fields` is deleted (the reader's
  function replaces it). Source's private `_is_where_key` moves to
  `exporters.selection_spine.is_where_key`.
- Unchanged: every golden output (`tests/exporters/streaming/golden/`,
  `tests/derivations/golden/`), JSONL/Debezium bytes for any config without an any-kind
  property, `seq`, `lsn`, topic sets.

## Decisions

Recorded per RULES § Deciding: options, why the others lost, what would change the call.

1. **Rebuild before change takes 25 of the 29 ledgered tests in phase 1; the other 4 move
   with `init` in phase 4.** The 23 presentation, election and value-election tests and
   2 `init` annotation tests fail only on format-13 collection names, a zero-row table's
   missing member kinds, or descriptions the streaming adapter does not pass through
   (triage causes 1, 4, 5); their asserted behaviour survives this sprint, so they are
   rebuilt green on today's code first. The other four assert what phase 4 changes: the
   `<K>_<p>` name (`test_membership_table_proposes_commented_stream_with_bare_fields`),
   wholesale-uncomment streams clean (`…_uncommented_wholesale_streams_clean`), the
   empty-list refusal (`test_documented_proposal_streams_clean`, cause 6, cannot pass
   before Decision 19), and the collision guard (`…_underscore_ambiguity_collision`,
   deleted with it). Options: all 29 in phase 1 (four would be rewritten twice, or bent
   to today's defects); all 29 in the phase that changes them (the presentation phases
   would have no prior evidence). *Would change the call:* one of the 25 failing on
   today's code after its rename, which would show its behaviour does change here.
2. **One where-key rule for source and streaming, in `exporters/selection_spine.py`.**
   `is_where_key` (which records columns may key a `where`) and `where_gate_column`
   (which column's class gates it) move beside `declared_domain`, which already resolves
   the domains of the same four key forms for both modes. Each mode keeps its own error
   classes and wording. Options: streaming copies source's predicate (two copies of the
   rule Decision 13 exists to make one; they drift); promote source's whole
   `_gate_where_key` with error-class parameters (entangles per-mode messages, the reason
   `selection.py` already gives for not sharing the resolver). *Would change the call:*
   the modes needing different key sets, which Decision 13 rules out.
3. **Phase 2 gates on the full `make check`.** `selection_spine.py` is imported by
   dimensional, source and streaming; it is this repo's analog of RULES' shared
   `exporters/_shared` surface, and the phase edits source. *Would change the call:*
   nothing in the phase touching the module (then the area suites suffice).
4. **A row whose any-kind reference names a kind with no records table publishes `<p>`
   verbatim and `<p>_kind` through the vocabulary's identity fall-through.** The doc
   gives the dangling-id fallback; an unknown kind (only on a corrupted emit) is the same
   case one level up. Options: raise (stops a stream on a value the fixed-reference path
   surfaces). Verbatim matches `kind_reference_targets`' exclusion of absent targets and
   `apply_kind_vocabulary`'s total mapping: a defect surfaces, never masked.
5. **F5: the unedited proposal streams in JSONL; for Debezium it names what the author
   must add, as a commented skeleton that refuses until filled.** `init` replaces its
   trailing hint (`e.g. debezium: {table_identity: source_table, ...}`, which shows an
   optional key and omits the required `source`) with a commented block:
   ```yaml
   # debezium:   # required by --fmt debezium: the source identity your consumers see
   #   source:   # yours to name; forge cannot derive it from the emit
   #     connector:
   #     name:
   #     db:
   #     schema:
   #     version:
   ```
   Uncommented unedited, each empty key loads as null and the loader refuses it by name;
   filled, `--fmt debezium` streams. The unedited `--fmt debezium` run keeps today's
   refusal, whose message already names `source` and its five keys
   (`playback/stream_render.py`, `_DEBEZIUM_REQUIRES_CONFIG_MSG`). What it teaches: the
   masquerade identity is the author's, here is its exact shape, and it will not run on
   a placeholder. Options: an active `debezium:` block with values (invention: no
   sidecar value says which database consumers think they read; Principle 7); a forge
   default identity when the block is absent (removes `DebeziumSourceIdentity`'s
   no-default rule and puts a forge-invented connector on every consumer's wire); keep
   today's hint (it teaches the wrong key); prose only (names the keys but not the
   shape). Not escalated: an author writing Debezium must already write this block; the
   proposal only shows its shape (kind 3 does not apply). *Would change the call:* a
   contract or sidecar field naming the source system, from which `init` could source
   the identity; or an owner ruling that the identity is mode-definitional.
   The fold carries it into the doc: `~/.claude/handoffs/streaming-mixer-and-stream-playback/for-fold/decision_init_debezium_skeleton.md`.
6. **`stream-where`'s key form moves in this sprint, not sprint 3** (a cut correction,
   edited in place in the cut). Phase 2 breaks the bare-key grammar; `stream-where`
   passes today and is not ledgered, so leaving it for sprint 3 would turn this sprint's
   ledger check red or ledger a test this sprint broke. Only its `where` key and the
   comment lines that quote a key change; its expect file does not.
   `membership-owner-where` stays ledgered and is rewritten whole in sprint 3.
7. **`test_fold_kind_columns.py` is replaced by `test_any_kind_pair.py`.** Its three
   tests assert the skip Decision 15 retires; the new file decides claims 19–23 on the
   same spanning fixture. Rewriting in place would leave a file named for a mechanism
   that no longer exists.
8. **Claim 29 is decided wholly in phase 3**, `init`'s `entered__<L>` omission included:
   `init`'s slice-only filter is unchanged by phase 4, so one test file holds the claim.

## Success Criteria

- [ ] `where: {prop__<p>|origin|origin_number|ref_kind__<p>: …}` selects exactly the
      satisfying records on kind and membership streams; every other key is refused as
      the doc's tables state (claims 24–26).
- [ ] An any-kind property publishes `<p>` / `<p>_kind`, translated per row, in JSONL,
      Debezium and seek `r` images (claims 19–23).
- [ ] Streaming composes no membership table name; membership streams over
      `capacity__holders` and `engine__queue.waiters` validate and stream (claims 27, 28).
- [ ] Engine-written columns publish under their property names (claim 29).
- [ ] The unedited `init` proposal over the recipe world and the spanning fixture streams
      JSONL with exit 0; its shape is the doc's (claims 30–34); the Debezium skeleton
      refuses until filled and then streams (Decision 5).
- [ ] The 29 `streaming` entries leave the ledger and the `streaming:` key is gone.
- [ ] No golden output changes; `_golden_scenarios.py` differs from the baseline only in
      its `where:` lines.

## Contracts

Signatures and docstrings only. Private helpers not listed are the implementer's.

### Shared selection rule (`src/fabulexa_forge/exporters/selection_spine.py`)

```python
def is_where_key(key: str) -> bool:
    """Whether a records column may key a `where` entry, by name alone.

    `origin`, `origin_number`, a `ref_kind__<p>` column, or a payload
    `prop__<p>` column (engine-written lifecycle, capacity, booking and
    parent-link `prop__` columns included). Identity (`record_id`,
    `record_index`, `ref_index__<p>`), presentation, lifecycle-mechanism and
    structural columns are not keys. The one rule source and streaming share:
    source's `_gate_where_key` and streaming's `where` resolution both call it
    (the doc, Decision 13). Moved from `exporters/source/plan.py`
    (`_is_where_key`), unchanged in behaviour.

    Args:
        key: A column name of the subject kind's records table.

    Returns:
        True iff the column may key a `where` entry, before its class gate.
    """


def where_gate_column(key: str) -> str | None:
    """The column whose temporal class gates a `where` key.

    `prop__<p>` gates itself; `ref_kind__<p>` is gated by its sibling
    `prop__<p>` (`reader.records_columns.ref_sibling_property`); `origin` and
    `origin_number` are set once at creation and are ungated.

    Args:
        key: A key `is_where_key` admits.

    Returns:
        The gating column's name, or None for `origin` / `origin_number`.
    """
```

`exporters/source/plan.py`: `_is_where_key` is deleted; `_gate_where_key` calls
`is_where_key` and `where_gate_column`. Source's messages and behaviour are unchanged.

### Streaming selection (`src/fabulexa_forge/exporters/streaming/selection.py`)

```python
def resolve_stream_selection(
    sidecar: "Sidecar",
    fork_path: str,
    stream: "KindStream | MembershipStream",
    notice_sink: "NoticeSink",
) -> str | None:
    """Resolve one stream's `where` to its selection-spine SQL.

    Each key is a base column name of the subject kind (the owner kind on a
    membership stream) that `is_where_key` admits and that the subject kind's
    records table carries: `prop__<p>` of class constant, `origin`,
    `origin_number`, or `ref_kind__<p>` beside a constant any-kind `<p>`. The
    entry's `source_column` is the key itself. Each element is cast to the
    column's sidecar type at resolution time (`origin` and `ref_kind__<p>`
    VARCHAR, `origin_number` BIGINT). An element outside the column's
    declared domain (`declared_domain`: a type's origin ids, `("engine",)`
    for an engine kind, `references_kinds`, `enum_domains`) draws one
    `predicate-value-outside-domain` notice, keys in config order, elements in
    declared order; never an error. Reads the sidecar only.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch's fork_path.
        stream: One declared stream.
        notice_sink: Receiver for the out-of-domain notices.

    Returns:
        The spine's `SELECT "record_id" …`, or None when the stream declares
        no `where`.

    Raises:
        StreamWhereColumnUnresolved: A key is not a column of the subject
            kind's records table, or `is_where_key` refuses it (a bare property
            name, `<p>_kind`, `record_id`, an element field, any other
            structural column). Message: "stream '{name}': where key '{key}'
            is not a records column of kind '{kind}' that row selection can
            read".
        StreamWhereNotConstant: The gating column's class is tracked or
            slice_only. Message: "stream '{name}': where key '{key}' is not
            creation-constant ({class})".
        StreamWhereValueUncastable: An element does not cast to the column's
            sidecar type.
    """
```

### Membership locator (`src/fabulexa_forge/exporters/streaming/engine.py`, `routing.py`)

`_validate_membership_stream(sidecar, stream)` — behaviour change: the table is
`sidecar.membership_table(stream.membership.kind, stream.membership.property)`; a
`TableNotFoundError` becomes `ExportError("stream '{name}': membership '{K}.{p}' has no
membership table in this emit")`. Field resolution and the `render` gates read the
located entry's columns. No table name is composed.

The eager pass's per-stream reference fields are
`frozenset(reader.sidecar.membership_reference_fields(<located entry>)) & set(stream.fields)`.
`routing.membership_reference_fields` is deleted.

`routing.membership_route_attributes` is unchanged: its `route_table` leaf `<K>__<p>` is a
presentation value, not a lookup (the doc, Decision 16).

### The any-kind pair (`presentation.py`, `routing.py`, `engine.py`)

```python
def resolve_stream_output_columns(
    sidecar: "Sidecar",
    kind: str,
    properties: "Sequence[str]",
    rename: "Mapping[str, str] | None",
    identity: IdentityProjection,
) -> list[OutputEntry]:
    """Resolve a kind-shaped stream's after-image entries.

    The single naming authority. Order: published identity surfaces in
    sidecar column order, then the selected properties in the column-order
    producer's order. An any-kind `prop__<p>` yields a payload entry `<p>` (or
    its rename target `<r>`), and the `ref_kind__<p>` the fold carries right
    after it yields a payload entry `<p>_kind` (or `<r>_kind`), adjacent.
    Every output key, the kind columns included, is claimed through the one
    collision check. A `rename` key `<p>_kind` names no selected property
    (unless an author property of that name is selected) and is refused.

    Args:
        sidecar: The typed sidecar.
        kind: The stream's records kind, bare.
        properties: The stream's declared projection, bare names.
        rename: The stream's rename map, or None.
        identity: The stream's resolved, gated identity projection.

    Returns:
        Ordered OutputEntry list, the one list the after-image keying, the
        JSONL renderer, and the Debezium value schema all consume.

    Raises:
        StreamRenameUnresolvable: A rename key names neither a selected
            property nor a published surface.
        StreamOutputNameCollision: Two output keys collide (an author property
            `<p>_kind` selected beside any-kind `<p>` included), or one
            collides with a published identity key.
    """


def kind_any_kind_references(
    sidecar: "Sidecar",
    kind: str,
    properties: "Sequence[str]",
) -> tuple[str, ...]:
    """Selected any-kind reference properties of a kind (in `routing.py`).

    A property is any-kind when its `prop__<p>` column carries
    `references_kinds` and its records table carries `ref_kind__<p>`.

    Args:
        sidecar: The open emit's sidecar.
        kind: The kind owning the properties.
        properties: The stream's selected bare property names.

    Returns:
        The any-kind subset of `properties`, in `properties` order.
    """
```

Engine, per row, on both the live phase (`c` / `u`) and the seek snapshot phase (`r`),
before `_apply_output_columns`: for each selected any-kind `<p>` with both
`prop__<p>` and `ref_kind__<p>` non-null, `prop__<p>` is translated through the elected
surface of the kind the row names (`_resolve_target_identity`, identity index cached as
today; a kind with no records table or an id with no index entry renders verbatim,
Decision 4), and then `ref_kind__<p>` is mapped through the config-level kind vocabulary
(`apply_kind_vocabulary`; a per-stream `kind_label` never applies). Both `NULL` stay
`null`; a `d` event's after-image stays `null`.

### `init` (`src/fabulexa_forge/exporters/streaming/init.py`)

```python
def generate_stream_init_config(emit: "Emit", notice_sink: "NoticeSink") -> str:
    """Generate a commented candidate StreamConfig YAML from an emit's registries.

    A pure function of (emit, code version). Every records kind is one active
    kind stream named by its kind: types in type-name order
    (`Sidecar.types()`), then engine kinds in name order
    (`Sidecar.engine_kinds()`), each with its records table's description as
    a comment and every non-slice_only property block-listed with its
    documentation, or `properties: []`; a kind with no tracked property among
    those proposed carries the lifecycle-only advisory comment. Then the
    `keys` menu, unchanged. Then the trailing comment naming the never-proposed
    blocks, with `debezium:` written as a commented skeleton whose `source`
    keys (connector, name, db, schema, version) are left empty. Then a fully
    commented `content: membership-events` alternative with one entry per
    collection, owners in the active order above, each owner's collections in
    the order `Sidecar.membership_tables(owner)` returns them, each entry
    `name: <name this stream>`, `membership: {kind, property}`, and every
    element field of the located entry block-listed with its documentation, or
    `fields: []`. No name is composed from a kind and a property; no proposal
    is classified for collisions. The active part, unedited, parses into a
    valid StreamConfig and streams clean in JSONL on a conformant emit.

    Args:
        emit: An open, version-gated emit.
        notice_sink: Receives one 'slice-only-column-omitted' notice per
            omitted column (one for an omitted any-kind pair).

    Returns:
        The candidate config YAML.

    Raises:
        StreamInitNothingToStream: The emit carries no records kind.
        ReaderError: Sidecar access failures surface unchanged.
    """
```

Deleted: `_classify_units`, `_UnitStatus`, every collision branch and NOTE line, the
`<K>_<p>` auto-name, and `_membership_fields`' by-name table lookup (fields come from the
located entry's columns).

### Config docstrings (`src/fabulexa_forge/config/models.py`)

`KindStream.where` and `MembershipStream.where` state the four base-column key forms
(phase 2). `KindStream.properties`, `KindStream.rename` and `StreamConfig.kind_labels`
state the any-kind pair (phase 3). No validator changes.

## Phases

Every phase: pre-commit on the touched files; the gate named in the phase; a review
that lists each file of the diff it read and cites, for each claim of the phase, the
deciding test by file and line (an approval without that list is re-run, not counted).
Report gate minutes in the phase note. Area suites run in pytest-randomly's shuffled
order; never pass `-p no:randomly`. Every agent prompt carries the RULES traps: never a
bare base-format version literal in a test or source file (compare against
`SUPPORTED_BASE_FORMAT_VERSION`); read pytest's summary line, not a trailing echo; a
DuckDB cursor does not inherit its connection's time zone (set it on the cursor); `rm`
only on a literal path or `"${VAR:?}"` set in the same command, never a command
substitution or a path read from a file, never chained after another command; single
tests and scripts that could loop run under `timeout 300`; the full `make check` only
through `~/.claude/handoffs/control2/gate make check`; kill by PID, never `pkill -f`;
never write `~/projects/leos_claude_starter` or touch `~/projects/fabulexa_composite`.
No real-emit run and no memory measurement is planned; if one becomes necessary it first
gets a synthetic-emit test with a killed mutant, and its one real run goes through
`~/.claude/handoffs/control2/gate --exclusive`.

Evidence is synthetic: the spanning fixture (`tests/_support/spanning.py`, any-kind
`engine__decision.subject` over `customer`/`order`, tracked any-kind
`engine__queue.head`, `courier.capacity__holders`, `engine__queue.waiters`, lifecycle,
capacity, booking and parent-link columns) and the recipe world
(`tests/recipes/_recipe_fixture.py`), both built through `write_emit`. The streaming
tests' adapter stays seedless (the doc, Decision 22).

Area-suite minutes measured at the baseline (`2ffe5aa`, shuffled):
`tests/exporters/streaming` 0.8, `tests/playback` 0.3, `tests/exporters/source` 0.8,
`tests/exporters/dimensional` 0.7, `tests/test_cli_stream.py tests/test_cli_init.py
tests/recipes` 0.3, `tests/config` under 0.1; full `make check` about 10 (sprint 1's
end: 9.7).

### Phase 1: The ledgered presentation tests on format-15 collections

**Delivers:** Rebuild before change (Decision 1). 25 of the 29 ledgered streaming tests
rebuilt on today's code and off the ledger: `test_presentation.py` 10,
`test_value_election_stream.py` 9, `test_election_stream.py` 4, `test_init.py` 2
(`test_table_description_annotates_stream_stub`,
`test_membership_alternative_annotates_reference_field`). No `src/` change.

**Demo:** Streams a membership stream over `engine__queue.waiters` under a
`record_index` election and a `render` map on the rebuilt fixtures with today's engine,
and prints the owner rekey, the member-field translation and the rendered join/leave
values.

**Contracts:** none (test-side).

**Steps:** `author (shared fixtures) → migrate (fan-out, 4 files) → author (ledger)`

- *Shared fixtures* (`_helpers.py`, `_election_fixtures.py`): format-13 collections move
  to format 15 (triage cause 1): a type's collection becomes `capacity__holders` with
  member field `subject` (the fixture's `person.waiters` / `person.team`), a queue's
  becomes `engine__queue.waiters`; a zero-row membership table declares its member kinds
  (cause 5); the adapter passes kind and collection descriptions through the builder's
  declarations (cause 4), as scenario data.
- *Migration:* each file's configs and expected values follow the fixture renames
  (owner kind, collection, member field, output keys); intent preserved. A test whose
  rename does not make it pass on today's code is reported, not bent (cut decision 1).
  Verify with `--runxfail` before touching the ledger.
- *Ledger:* the 25 entries leave `tests/port_ledger.yaml`; the 4 `init` entries named in
  Decision 1 stay.

**Files:**
| Action | File |
|--------|------|
| Modify | `tests/exporters/streaming/_helpers.py` |
| Modify | `tests/exporters/streaming/_election_fixtures.py` |
| Modify | `tests/exporters/streaming/test_presentation.py` |
| Modify | `tests/exporters/streaming/test_value_election_stream.py` |
| Modify | `tests/exporters/streaming/test_election_stream.py` |
| Modify | `tests/exporters/streaming/test_init.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/stream-presentation/demos/phase_1_rebuilt_presentation.py` |

**Tests:**
- The 25 rebuilt tests pass with `--runxfail`, then without it once their entries are gone:
  `TestResolveMembershipOutputColumns` (9) and
  `TestDebeziumSchemaMatchesResolver::test_membership_value_schema_fields_equal_event_plus_resolver_output_keys`;
  `TestMembershipStreamRenderValidation` (5), `TestMembershipStreamRenderEvents` (3),
  `TestMembershipStreamInstantRenderEvents` (1); `TestMembershipOwnerMultiSurfaceProjection`
  (1), `TestMembershipOwnerRekeyAndMemberFieldTranslation` (2),
  `TestMembershipOwnerRenameAddressesElectedSurface` (1); the two `init` annotation tests.
- The 4 remaining `init` entries still fail as expected (strict xfail).
- Every other test in `tests/exporters/streaming` still passes; the goldens are untouched.

**Gate:** `uv run pytest tests/exporters/streaming -q` (about 0.8 min) and pre-commit.

### Phase 2: `where` on base column names and the membership locator

**Delivers:** Decision 13 (with this sprint's Decision 2) and Decision 16 in the eager
pass: `where` keys are base column names on both stream shapes; membership tables and
reference fields come from the reader; streaming composes no membership table name
outside `init` (phase 4 removes `init`'s two sites). Every streaming `where` in the tests,
the golden configs, playback's stream tests and `stream-where` moves to `prop__<p>`
(Decision 6).

**Demo:** On the spanning fixture: `where: {prop__segment: retail}` on `customer`,
`{origin: arrives:web}` on `order`, `{ref_kind__subject: order}` on `engine__decision`,
and `{prop__name: …}` on a `courier.capacity__holders` stream each print their selected
events; a bare `segment` key, `subject_kind` and `record_id` each print their refusal;
`{ref_kind__subject: patient}` prints its notice.

**Contracts:** `is_where_key`, `where_gate_column` (selection_spine; source's gate calls
them); `resolve_stream_selection`; `_validate_membership_stream` and the reference-field
lookup; `routing.membership_reference_fields` deleted; `KindStream.where` /
`MembershipStream.where` docstrings.

**Steps:** `source → migrate (fan-out, 7 files) → author (2 files)`

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/selection_spine.py` |
| Modify | `src/fabulexa_forge/exporters/source/plan.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/selection.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/routing.py` |
| Modify | `src/fabulexa_forge/config/models.py` |
| Modify | `examples/recipes/streaming/stream-where/config.yaml` |
| Modify | `tests/exporters/streaming/_golden_scenarios.py` |
| Modify | `tests/exporters/streaming/test_bounded_engine.py` |
| Modify | `tests/exporters/streaming/test_notice_sink.py` |
| Modify | `tests/exporters/streaming/test_engine.py` |
| Modify | `tests/playback/test_stream_head.py` |
| Modify | `tests/playback/test_stream_render.py` |
| Modify | `tests/playback/test_stream_seek.py` |
| Modify | `tests/exporters/streaming/test_selection.py` |
| Create | `tests/exporters/streaming/test_membership_locator.py` |
| Create | `docs/sprints/stream-presentation/demos/phase_2_where_and_locator.py` |

- *Source step:* the contracts above, plus `examples/recipes/streaming/stream-where/config.yaml`
  (`where: {prop__name: Alice}`, and the header comments that quote a key; its expect
  file is unchanged) and the demo.
- *Migrate step* (`_golden_scenarios.py`, `test_bounded_engine.py`, `test_notice_sink.py`,
  `test_engine.py`, `tests/playback/test_stream_head.py`, `test_stream_render.py`,
  `test_stream_seek.py`): each bare `where` key becomes `prop__<p>`; `test_engine.py`'s
  absent-membership assertion takes the new message. In `_golden_scenarios.py` only the
  `where:` lines change (`site` → `prop__site`, `zone` → `prop__zone`).
- *Author step:* `test_selection.py` moves its keys and flips the assertions Decision 13
  inverts (a bare key is now refused), and adds claims 24–26;
  `test_membership_locator.py` decides claims 27–28.

**Tests:**
- Claim 24: on the spanning fixture, `where` on `prop__<p>`, `origin`, `origin_number` and
  `ref_kind__subject` each select exactly the satisfying records' events on a kind
  stream, and a constant `prop__<p>` and `origin` on a `courier.capacity__holders`
  stream's owner.
- Claim 25: a bare-property key, `subject_kind`, an element-field key (`claim`) and
  `record_id` each raise `StreamWhereColumnUnresolved` with the doc's message;
  `ref_kind__head` (tracked `head`) and a tracked `prop__<p>` raise
  `StreamWhereNotConstant`; `prop__entered__loyalty` (slice_only) raises
  `StreamWhereNotConstant`.
- Claim 26: `origin` outside the type's origin ids and `ref_kind__subject: patient` each
  draw exactly one `predicate-value-outside-domain` notice and no error; `origin_number:
  "x"` raises `StreamWhereValueUncastable`.
- Claim 27: a stream over `courier.capacity__holders` and one over
  `engine__queue.waiters` validate and stream; `engine__queue.nosuch` raises
  `ExportError` with "membership 'engine__queue.nosuch' has no membership table in this
  emit".
- Claim 28: with a `Defect` that renames `membership__courier__capacity__holders` to a
  name outside the naming rule in both the sidecar and the database, the holders stream
  still validates and its events equal the unrenamed fixture's (no name is composed); a
  spy over `fabulexa_forge.reader.sidecar.membership_reference_fields` sees the stream's
  located entry. If `open_emit`'s structural parse refuses the renamed name, record that
  and decide the first half with a spy asserting every streaming membership lookup goes
  through `Sidecar.membership_table`.
- Source's suite passes unchanged (`tests/exporters/source/test_where_plan.py` decides
  source's half of the shared rule).
- The golden outputs are byte-identical (`test_golden_output.py`, unchanged).
- `test_stream_recipe_run_and_assert[stream-where]` passes with its unchanged expect.

**Gate:** `~/.claude/handoffs/control2/gate make check` (Decision 3; about 10 min),
after the area suites pass ungated (`uv run pytest tests/exporters/streaming
tests/exporters/source tests/playback tests/recipes/test_stream_recipes.py -q`, about 2
min), and pre-commit.

### Phase 3: The any-kind pair and engine-written columns

**Delivers:** Decision 15: an any-kind property publishes `<p>` / `<p>_kind`, translated
per row, in live and seek images, JSONL and Debezium; `kind_labels` reaches `<p>_kind`.
Decision 12's claim 29 tested. `test_fold_kind_columns.py` replaced (Decision 7).

**Demo:** On the spanning fixture under `keys: {uniform: record_index}` and
`kind_labels: {customer: client}`: an `engine__decision` stream with `properties:
[subject]` prints x01's `{"subject": "0", "subject_kind": "client"}` and x02's
`{"subject": "1", "subject_kind": "order"}`; the Debezium value schema's field list;
a seek `r` image of `engine__queue` q02 carrying `head` / `head_kind`; a `customer`
stream's `state__loyalty` / `run__loyalty` payload.

**Contracts:** `resolve_stream_output_columns`, `kind_any_kind_references`, the engine's
per-row pair translation; `KindStream.properties`, `KindStream.rename`,
`StreamConfig.kind_labels` docstrings.

**Steps:** `source → author (2 files)`

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/streaming/presentation.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/routing.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `src/fabulexa_forge/config/models.py` |
| Delete | `tests/exporters/streaming/test_fold_kind_columns.py` |
| Create | `tests/exporters/streaming/test_any_kind_pair.py` |
| Create | `tests/exporters/streaming/test_engine_written_columns.py` |
| Create | `docs/sprints/stream-presentation/demos/phase_3_any_kind_pair.py` |

**Tests** (spanning fixture unless stated):
- Claim 19: `engine__decision` with `properties: [subject]` publishes `subject` then
  `subject_kind`, adjacent, in the JSONL after-image and in the Debezium value schema's
  field list (file sink and `resolve_stream_render`'s schema); `engine__queue` q01, whose
  `head` is `NULL`, publishes both `null`.
- Claim 20: under `keys: {uniform: record_index}`, x01's `subject` is k01's record_index
  (`"0"`) and x02's is o03's (`"1"`) in one stream; under the default election both are
  the base ids.
- Claim 21: `kind_labels: {customer: client}` makes x01's `subject_kind` `client`; a
  per-stream `kind_label` leaves `subject_kind` `customer`.
- Claim 22: `rename: {subject: about}` yields `about` / `about_kind`; `rename:
  {subject_kind: x}` raises `StreamRenameUnresolvable`; on a builder emit whose kind
  carries a property `subject_kind` beside any-kind `subject`, selecting both raises
  `StreamOutputNameCollision` (if the contract's grammar makes that pair unreachable on
  a conformant emit, the emit is a named `Defect` and the test's docstring says so).
- Claim 23 (pair half): `seek` on `engine__queue` at `T = 40` gives q02's `r` image with
  `head` / `head_kind` equal to the pair of q02's latest `c`/`u` image at or before 40,
  translated under a `record_index` election.
- Decision 4: a `Defect` that rewrites x02's `ref_kind__subject` to a kind with no records
  table publishes `subject` as the base id and `subject_kind` verbatim, and raises nothing.
- Claim 29: a `customer` stream selecting `state__loyalty` and `run__loyalty`, a `courier`
  stream selecting its capacity columns, a `depot` stream selecting
  `booking__next_opening` and a `parcel` stream selecting its parent link publish each
  under its property name; `properties: [entered__loyalty]` raises
  `StreamPropertySliceOnly`; `init` omits `entered__loyalty` with one
  `slice-only-column-omitted` notice (Decision 8).
- The golden outputs are byte-identical (no golden config selects an any-kind property).
- `tests/playback` stream tests pass (render and seek consume the same entries).

**Gate:** `uv run pytest tests/exporters/streaming tests/playback tests/test_cli_stream.py
tests/recipes/test_stream_recipes.py tests/config -q` (about 1.5 min) and pre-commit.

### Phase 4: `init` per Decisions 17–19, the Debezium skeleton, and the search gates

**Delivers:** `init --mode streaming` as the doc's Decision 17 table states, with
Decision 18's deletions, Decision 19's `[]`, Decision 16's locator for its two sites, and
this sprint's Decision 5. The last 4 `streaming` ledger entries leave and the
`streaming:` key is removed. The sprint's search and golden gates run here.

**Demo:** Runs `init --mode streaming` over the recipe world and over the spanning
fixture, prints each proposal, streams each unedited in JSONL (exit 0), shows
`--fmt debezium` refusing the unedited proposal with the `source` keys named, shows the
uncommented-but-empty skeleton refused at load, and streams the filled skeleton in
Debezium (exit 0).

**Contracts:** `generate_stream_init_config`.

**Steps:** `source → author (2 files)`

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/streaming/init.py` |
| Modify | `tests/exporters/streaming/test_init.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/stream-presentation/demos/phase_4_init.py` |

- *Author step:* `test_init.py` is rewritten to the new proposal: the 3 remaining ledgered
  tests rewritten to claims 30–32, `test_membership_underscore_ambiguity_collision` and
  every other collision test deleted with the guard (Decision 18), tests asserting sidecar
  table order moved to the new order, claims 33–34 and Decision 5 added. The ledger loses
  its last 4 `streaming` entries and the `streaming:` key.

**Tests:**
- Claim 30: the unedited proposal over the recipe world and over the spanning fixture
  loads and streams JSONL through the CLI with exit 0.
- Claim 31: a type with no properties is proposed `properties: []` and a collection with
  no element fields `fields: []` (spanning `engine__pairing`); uncommenting the membership
  alternative and replacing each placeholder name with a legal name yields a config that
  loads and streams with exit 0.
- Claim 32: the active streams are exactly the records kinds, each `name` equal to its
  `kind`, types in type-name order then engine kinds in name order; no active stream is
  commented out; uncommenting the alternative without naming its entries is refused by
  the loader on the placeholder.
- Claim 33: each collection appears once in the alternative, owners in the active order,
  each owner's collections in `Sidecar.membership_tables` order, `name: <name this
  stream>`; no line names `<K>_<p>`; the table's and each field's documentation are the
  located entry's.
- Claim 34: a slice-only any-kind property (a builder emit; a named `Defect` if the
  contract makes it unreachable on a conformant emit) draws one notice and neither `<p>`
  nor `<p>_kind` is proposed.
- Decision 5: the unedited proposal under `--fmt debezium` exits non-zero with the message
  naming `source` and its five keys; uncommenting the `debezium:` skeleton unedited is
  refused at load naming `connector`; filling its five keys streams Debezium with exit 0.
- `tests/test_cli_init.py`'s streaming dispatch tests pass unchanged.

**Gate:** `uv run pytest tests/exporters/streaming tests/test_cli_init.py
tests/test_cli_stream.py tests/playback -q` (about 1.3 min), pre-commit, and the sprint's
search and golden gates, each with an empty result:
- No `streaming` ledger area (claim 38's sprint-2 part):
  `grep -nE '^streaming:' tests/port_ledger.yaml`
- No membership table name composed under streaming (claim 28):
  `grep -rnE "membership__[{\"']" src/fabulexa_forge/exporters/streaming --include='*.py'`
- No `<K>_<p>` auto-name and no collision guard in `init` (Decision 18):
  `grep -niE "collision|collide|_UnitStatus|_classify_units|owner_kind\}_\{" src/fabulexa_forge/exporters/streaming/init.py`
- No golden output changed (cut § Gates):
  `git diff 2ffe5aa --stat -- tests/exporters/streaming/golden tests/derivations/golden`
- The golden configs changed only in `where` keys (every added or removed line is a
  `where:` line):
  `git diff -U0 2ffe5aa -- tests/exporters/streaming/_golden_scenarios.py | grep -E '^[-+] ' | grep -vE '^[-+] +where: \{'`

## What Doesn't Change

- The global merge key, `seq`, Debezium's `lsn` and `ts_ms`, topic sets, declared-but-empty
  topics, pacing, the Kafka sink, the file sink, the bounded engine's reads, order and
  stop (sprint 1). The goldens are the check.
- `membership_route_attributes` and the Debezium `route_table` leaf `<K>__<p>`.
- Membership streams publish no `join_index`; same-instant order by field values
  (Decision 14).
- Membership member pairs (`<f>_kind` / `<f>_id`), their translation and their
  vocabulary.
- The notice code and its two-case wording, the eager pass's gate identities, the
  election and identity-projection gates, `kind_label`, `resolve_stream_kind_vocabulary`.
- The folds and their builders (`derivations/`), the reader (`reader/`), the fixture
  builder (`tests/_support/`): new fixtures use them, never change them.
- Source's `where` behaviour and messages (phase 2 moves its predicate, nothing else);
  dimensional's predicates.
- The mixer, stream playback's contract, `playback/stream_render.py` (its Debezium
  refusal already names the `source` keys).
- `init`'s `keys` menu, its lifecycle-only advisory, its slice-only filter and its
  annotations.
- `examples/recipes/streaming/` other than `stream-where`; `docs/examples/*/stream.yaml`
  (no `where`, no any-kind selection that changes); `dev/demo/config.yaml`.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/exporters/selection_spine.py` | `is_where_key`, `where_gate_column` (2) |
| `src/fabulexa_forge/exporters/source/plan.py` | `_gate_where_key` calls the shared rule; `_is_where_key` deleted (2) |
| `src/fabulexa_forge/exporters/streaming/selection.py` | base-column `where` keys (2) |
| `src/fabulexa_forge/exporters/streaming/engine.py` | membership locator and reader reference fields (2); per-row pair translation, live and seek (3) |
| `src/fabulexa_forge/exporters/streaming/routing.py` | `membership_reference_fields` deleted (2); `kind_any_kind_references` (3) |
| `src/fabulexa_forge/exporters/streaming/presentation.py` | the pair's output entries (3) |
| `src/fabulexa_forge/exporters/streaming/init.py` | Decisions 16–19, the Debezium skeleton (4) |
| `src/fabulexa_forge/config/models.py` | `where` docstrings (2); `properties` / `rename` / `kind_labels` docstrings (3) |
| `examples/recipes/streaming/stream-where/config.yaml` | `prop__name` key (2) |
| `tests/exporters/streaming/_helpers.py`, `_election_fixtures.py` | format-15 collections, member kinds, descriptions (1) |
| `tests/exporters/streaming/test_presentation.py`, `test_value_election_stream.py`, `test_election_stream.py` | rebuilt (1) |
| `tests/exporters/streaming/test_init.py` | 2 rebuilt (1); rewritten to Decisions 17–19 and 5 (4) |
| `tests/exporters/streaming/_golden_scenarios.py` | `where` keys only (2) |
| `tests/exporters/streaming/test_bounded_engine.py`, `test_notice_sink.py`, `test_engine.py` | `where` keys, locator message (2) |
| `tests/playback/test_stream_head.py`, `test_stream_render.py`, `test_stream_seek.py` | `where` keys (2) |
| `tests/exporters/streaming/test_selection.py` | key forms, inverted refusals, claims 24–26 (2) |
| `tests/exporters/streaming/test_membership_locator.py` | new, claims 27–28 (2) |
| `tests/exporters/streaming/test_fold_kind_columns.py` | deleted (3) |
| `tests/exporters/streaming/test_any_kind_pair.py` | new, claims 19–23 (3) |
| `tests/exporters/streaming/test_engine_written_columns.py` | new, claim 29 (3) |
| `tests/port_ledger.yaml` | 25 entries (1); 4 entries and the `streaming:` key (4) |
| `docs/sprints/stream-presentation/demos/phase_{1..4}_*.py` | one demo per phase |

## Sprint end

`~/.claude/handoffs/control2/gate make check` once on the final committed tree (the
port-ledger check: 328 ledgered entries expected, none in `streaming`); report anything
it caught that a phase gate missed, and every phase's gate minutes. The phase 4 search
and golden gates hold on the final tree. The delivery check maps claims 19–22, 23 (pair
half), 24–34, 38 (sprint-2 part) and Decision 5 each to its deciding test by file and
line, or lists it as a gap.
