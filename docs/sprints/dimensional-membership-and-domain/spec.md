# Sprint: dimensional-membership-and-domain

Sprint 1 of 3 of Doc 2's cut (`docs/sprints/dimensional-over-declared-types-cut.md`,
row 1, claims marked S1). Design: `docs/architecture/pending/dimensional-over-declared-types.md`
(cited as "the doc"). The input contract is `contract/base-format.md` (cited as "the
contract").

## Purpose

The dimensional mode reads membership tables by what the sidecar declares (owner kind,
property, member kinds) and keys the membership grain on the contract's `join_index`;
a predicate value outside its declared domain raises `predicate-value-outside-domain`
in every mode that checks one; and the mode's tests whose subject the doc does not
change run again, on emits built from declarations. An author can key a membership
table on `[owner, join_index]`, gets a static refusal for a membership edge that can
never land, and reads a notice that says what is actually wrong with a filter value.

## Scope

**Capabilities touched:**
- dimensional: membership grain order and identity (`join_index`); one membership-table
  locator for grains and edges; the static member-kind check; the domain notice over
  `enum_domains`, `origin`, `ref_kind__<name>` and the `history_point` `value`; the
  contract-added columns' presentation, tested (not: reference edges, FK closure,
  SCD-2 / windowing changes, `init` — sprints 2 and 3)
- derivations: `build_membership_edge_sql` over a located table entry (not: the
  reference graph, the truncated tape — sprint 2)
- source, streaming: the selection spine emits `predicate-value-outside-domain` with
  "outside the declared domain" wording (not: their coverage, which their ports own)
- conformance: the C12 `engine_written` clause on booking membership tables gets its
  test (no conformance code changes)
- test-infrastructure: the spanning dimensional fixture; 195 `dimensional` ledger ids,
  seven derivations ids, the dimensional cli export ids and three exporters ids
  rebuilt on `write_emit`

**Not included:** everything the cut gives sprints 2 and 3: `test_fk.py`,
`test_lookup.py`, `test_windowing.py`, the reference-graph tests of
`test_reference_resolution.py`, `test_truncated_records.py`, `test_cli_init.py`. The
notices registry (`docs/architecture/notices.md`) and every other architecture doc
change at the doc's fold. The ledgered source, streaming and playback tests that
mention the old code stay ledgered (the doc's § Tests and the port ledger).

## Breaking Changes

- The notice code `discriminator-value-unobserved` is gone; `predicate-value-outside-domain`
  replaces it, from the dimensional mode, the source plan and the streaming eager pass
  (the CLI prints a notice's message, not its code). A consumer matching the old code
  must match the new one.
- A dimensional records `filter` on `origin`, on `ref_kind__<name>`, or a
  `history_point` `value`, can now raise that notice (it was never checked). It never
  changes output or the exit code.
- A membership grain's rows are ordered by `record_id`, then `join_index` (were:
  `record_id`, `joined_sim_time`, then every `elem__` column). Output row order of
  membership-grain tables changes; row sets do not.
- A membership edge whose member kind is not declared in `member__<f>__kind`'s
  `references_kinds` is refused at compile, before any data is read (it rendered an
  all-`NULL` column).
- A reference field is found by its `member__<f>__kind` column's `references_kinds`,
  not by a `member__<f>__id` name suffix.
- `build_membership_edge_sql` takes the located `TableSpec` instead of
  `(sidecar, owner_kind, property_name)`. `check_discriminator_value_observed` is
  replaced by `check_predicate_values_declared`; `check_where_values_observed` is
  renamed `check_where_values_declared`. Internal callers are updated; there are no
  shims.

## Success Criteria

- [ ] The spanning dimensional fixture passes `validate` with every check green, and
      its booking negative variant fails exactly C12 (gate test
      `tests/exporters/dimensional/test_spanning_fixture.py`).
- [ ] Claims 27–40, 47–51 and 68 each mapped to a test in the delivery check.
- [ ] `git grep -n 'discriminator-value-unobserved' -- src` is empty from phase 3 on.
- [ ] `tests/port_ledger.yaml`'s `dimensional` area lists ids only in `test_fk.py`,
      `test_lookup.py` and `test_windowing.py` (89 ids); the seven
      `build_membership_edge_sql` derivations ids, the dimensional cli export ids and
      the three `test_notices.py` `test_discriminator_*` ids are gone (or moved to
      their own mode's area under the rule below, each listed in the phase report).
- [ ] No test file this sprint rebuilds builds an emit other than through `write_emit`
      (claim 67's rule, for this sprint's files; `test_elapsed.py` included).
- [ ] `flock ~/.claude/handoffs/control2/gate.lock make check` green at every phase.

## Gates (every phase)

Run in order from the worktree; any non-zero exit is red.

1. `uv run pytest tests/exporters/dimensional/test_spanning_fixture.py -q -p no:randomly`
   — the spanning dimensional fixture is conformant (all nineteen checks) and the C12
   booking clause holds on it and fails on its variant. Created in phase 1.
2. `flock ~/.claude/handoffs/control2/gate.lock make check` — lint, mypy strict over
   `src`, the whole suite with the ledger in force (exactly CI's job).

**Read the gate before any commit:** make's own exit code (never a trailing `echo`'s)
and pytest's final summary line. Non-zero exit, any XPASS(strict), a stale-id
collection error, or a failed/error count is red; nothing commits on red, fixes
included; a fix commits only after a fresh gate on the fixed tree. Record the summary
line in the phase report. Every heavy run (full `make check`, full `uv run pytest`)
runs under the gate lock, with `run_in_background` (composite can hold the lock for
10+ minutes). Targeted pytest of a few files needs no lock.

## Rules for every agent of this sprint

- **Ledger edits.** A test rebuilt so it passes has its id removed from
  `tests/port_ledger.yaml`; a test deleted or renamed has its old id removed (a stale
  id fails collection). Fan-out `migrate` agents never edit the ledger; the phase's
  closing `author` step does, for every file the phase migrated.
- **Another mode's test in a dimensional file.** The base- and source-mode cases of
  `test_provenance.py` and the incremental-driver and shaped-playback cases of
  `test_election_fk.py` are rebuilt like the rest. If one still fails for its own
  mode's reason (not a fixture or dimensional reason), move its id to that mode's area
  (`base`, `source`, `incremental`, `playback`) and list it in the phase report.
- **XPASS elsewhere.** A ledgered test in another area that starts passing because of
  this sprint is removed from the ledger and listed in the phase report (the doc's
  Decision 11).
- **Fixture rule.** Every emit is built with `_support.sidecar_builder.write_emit`
  from `TypeDecl` / `LifecycleDecl` / `EngineKindDecl` / `OriginDecl` declarations. No
  test writes a `run.duckdb` table or a `base.json` by hand; `_emit_fixtures.py`'s
  `_create_ddl` / `_table_spec` / `build_test_emit` are not used by any file this
  sprint rebuilds (`_emit_fixtures.py` itself stays: other areas import it). A test
  whose subject is a deleted capability (sub-types, observed-value premise) is
  deleted, never ledgered; a rebuilt test keeps its intent, renamed from the
  four-kind vocabulary to the declared types where its name carried it.
- **Version literal.** Never write a bare base-format version literal (e.g. `15`) in
  a test or source file; compare against `SUPPORTED_BASE_FORMAT_VERSION` or the
  vendored contract. `test_version_literal_hygiene` refuses it.
- **rm.** Only a literal path typed out, or `"${VAR:?}"` of a variable set in the
  same command; never a command substitution, a path read from a file, or chained
  after another command.
- **Gate lock.** Every `make check`, full `uv run pytest` or full export run goes
  under `flock ~/.claude/handoffs/control2/gate.lock`. Never write
  `~/projects/leos_claude_starter` or anything under `~/projects/fabulexa_composite`.

## Contracts

### Test fixture — `tests/exporters/dimensional/_spanning.py`

```python
def write_dimensional_spanning(dest: Path, defect: Defect | None) -> None:
    """Write the spanning dimensional fixture into dest, through write_emit only.

    One emit giving every dimensional rule of the doc live input (the doc's
    § Tests and the port ledger), with the inputs sprints 2 and 3 read too:

    - `customer`: dimension type; origins `listed` (listed) and
      `arrives:signup` (arrives); lifecycle `loyalty`, at least one record
      changing state; author property `segment` (constant, with an author
      `enum_domains` entry); records from both origins.
    - `courier`: dimension type; origins `listed` and `arrives:agency`;
      unit capacity with its queue (`engine__queue`) and holders; a
      `capacity__holders` membership with two rows of one owner joining at
      one instant (distinct `join_index`, element values ordered against
      `join_index`, so the old element order and the new order disagree).
    - `depot`: dimension type with booking capacity (its booking
      collections present, engine_written as the contract gives them).
    - `order`: fact type; origins `arrives:web` and `arrives:phone`;
      lifecycle `fulfilment` with a terminal state; constant fixed references
      `customer` -> customer and `courier` -> courier, naming couriers of
      both origins; one order created before its lifecycle starts (its
      first state interval has state NULL).
    - `parcel`: fact type; a `made_by` origin from `order` with its parent
      link (a constant fixed reference to a fact-role kind).
    - `engine__decision`: an engine kind with a constant any-kind reference
      `subject` whose `references_kinds` are `customer` and `order`, with rows
      naming each kind.
    - `engine__queue`: role dimension, with a tracked any-kind reference
      whose history names two kinds over the run.
    - a membership reference field whose `member__<f>__kind` lists a
      dimension-role kind; a `runtime` anchor; history over at least three
      distinct sim times; the trunk branch sliced at the run's end.

    Record ids, names and the rows that witness each input are listed in the
    module docstring, so later sprints' tests can name them. Deterministic:
    building twice writes byte-identical base.json and identical row sets.

    Args:
        dest: An existing, empty directory.
        defect: The one named defect of a negative variant, or None for the
            positive fixture; passed to write_emit verbatim.

    Raises:
        ValueError: From write_emit, if the declarations break a builder net
            (a fixture bug).
    """
```

### Derivations — `derivations/reference_resolution.py`

```python
def build_membership_edge_sql(
    fork_path: str,
    membership: "TableSpec",
    member_field: str,
    member_kind: str,
    where_predicate: "Mapping[str, str | list[str]]",
) -> str:
    """The membership-edge relation over a located membership table.

    Replaces the `(sidecar, owner_kind, property_name)` form: the table is the
    entry `find_membership_table` returned; its name and column types are read
    from it. Otherwise as today: owner `record_id` and `member__<f>__id` as
    `resolved`, narrowed to `member__<f>__kind = member_kind` and the where
    predicate; not fan-out-free.

    Args:
        fork_path: The sole branch.
        membership: The located membership table entry.
        member_field: The reference field `<f>`.
        member_kind: The member kind to narrow on.
        where_predicate: Element column -> value or list of alternatives.

    Returns:
        A complete SELECT producing (record_id, resolved).

    Raises:
        ExportError: `member__<f>__id` or a predicate column is absent from the
            entry, or a predicate column's type is not one the typed-literal
            renderer recognizes.
    """
```

### Dimensional — `exporters/dimensional/fk.py`

```python
def find_membership_table(
    sidecar: "Sidecar",
    owner_kind: str,
    property_name: str | None,
    context_label: str,
) -> "TableSpec":
    """The membership table an edge or grain over `owner_kind` reads.

    Selected by the sidecar entry's `category` ("membership"), `record_kind`
    (== owner_kind) and `property` (== property_name), never by table-name
    matching. Replaces `_find_membership_table`. The membership grain's
    source and every membership FK form call it; the owner kind is the
    edge form's (the doc's § Locating membership tables: the anchor kind for
    `via: membership` on a records, history or membership grain; the
    destination kind for the point-in-time `as_of` form).

    Args:
        sidecar: The open emit's sidecar.
        owner_kind: The owning kind.
        property_name: The collection property, or None to take the kind's sole
            collection.
        context_label: `table.column` (or `table` for a grain), for messages.

    Returns:
        The membership table's entry.

    Raises:
        ExportError: MembershipEdgeResolvable — no entry for the pair; or
            `property_name` is None and the kind owns no collection or several
            (the message lists them).
    """


def check_member_kind_declared(
    membership: "TableSpec",
    member_field: str,
    member_kind: str,
    context_label: str,
) -> None:
    """Refuse a membership edge whose member kind can never be a member.

    Called by every membership FK form after the member field resolves,
    before any SQL is built; reads only the sidecar entry.

    Args:
        membership: The edge's membership table entry.
        member_field: The reference field `<f>`.
        member_kind: The kind the edge needs as member: the fk destination
            dim's source kind, or for the point-in-time form the terminal kind
            of `member_path` (the anchor kind when it is empty).
        context_label: `table.column`, for error messages.

    Raises:
        ExportError: MembershipEdgeResolvable — `member_kind` is not in the
            `references_kinds` of `member__<f>__kind`; message
            "membership FK '{table}.{column}' is unresolvable: kind '{kind}' is
            not a declared member kind of '{membership_table}.member__{f}__kind'
            ({declared})".
    """
```

Behavioral change, no signature change: the private member-field resolver identifies
a reference field `<f>` as a `member__<f>__kind` column that carries
`references_kinds` (paired with `member__<f>__id`), never by a name suffix; with no
`member_field`, exactly one such field resolves and several or none are refused
(MembershipEdgeResolvable, as today's messages).

### Dimensional — `exporters/dimensional/grains.py`

Behavioral change: `build_membership_sql` locates its source table through
`find_membership_table(sidecar, source.kind, source.property, table_decl.name)` (an
absent pair is MembershipEdgeResolvable, not a raw TableNotFoundError) and orders its
rows by `"record_id"`, then `"join_index"`; no `joined_sim_time` or `elem__` column
participates in the order. `_membership_order_by_columns` returns `['"join_index"']`
for a located table or is inlined, whichever leaves fewer helpers. The reader's
`build_membership_relation_sql` is unchanged (the contract fixes the table name as
`membership__<K>__<p>`, so the located entry and the composed relation name agree).

### Dimensional — `exporters/dimensional/validation.py`

```python
def declared_domain(
    sidecar: "Sidecar", kind: str, column: str
) -> tuple[str, ...] | None:
    """The declared closed domain of one column of `records__<kind>`.

    `origin`: the type's origin ids in position order (`("engine",)` for an
    engine kind). `ref_kind__<name>`: the sibling `prop__<name>`'s
    `references_kinds` (an empty tuple when the list is empty). A property
    column `prop__<p>`: `enum_domains[kind][p]`. Any other column, matched
    verbatim: None. Reads the registries and sidecar only, never rows.

    Args:
        sidecar: The open emit's sidecar.
        kind: The records kind.
        column: The column as the config names it.

    Returns:
        The domain's values in declared order, or None when the column declares
        none.

    Raises:
        Nothing.
    """


def check_predicate_values_declared(
    source: "SourceDecl",
    sidecar: "Sidecar",
    notice_sink: "NoticeSink",
) -> None:
    """Notice each predicate value outside its column's declared domain.

    Replaces `check_discriminator_value_observed` (rule `PredicateValueDeclared`).
    Covers a records `filter` (every key `declared_domain` answers for) and a
    `history_point` `value` (the domain of `prop__<property>` on the source
    kind). One `predicate-value-outside-domain` notice per outside element,
    in config element order: "table '{table}': {column} value '{value}' is
    outside the declared domain of '{kind}'; the table will be empty" when no
    element is in the domain, "...; it contributes no rows" for an outside
    element of a list that has one inside. A value inside the domain that no
    row holds raises nothing.

    Args:
        source: The table's grain source.
        sidecar: The open emit's sidecar.
        notice_sink: Receiver for the notices.

    Raises:
        Nothing. Never affects output or exit code.
    """
```

The table name the message needs is passed the way today's check gets it (its
caller, `validate_table`); if that requires the `TableDecl` rather than the
`SourceDecl`, the implementer takes the `TableDecl` and records the signature change
in the phase report.

### Selection spine — `exporters/selection_spine.py`

```python
def check_where_values_declared(
    sidecar: "Sidecar",
    entries: "tuple[WhereEntry, ...]",
    subject_kind: str,
    notice_sink: "NoticeSink",
    message: Callable[[str, str, bool], str],
) -> None:
    """Emit `predicate-value-outside-domain` per `where` element outside its
    column's `enum_domains` entry (renamed from `check_where_values_observed`;
    coverage unchanged: a column with no entry is unchecked). Never an error.

    Args:
        sidecar: The open emit's sidecar.
        entries: The unit's resolved `where` entries.
        subject_kind: The `enum_domains` key.
        notice_sink: Receiver for the notices.
        message: Renders one notice's text from `(key, element,
            wholly_outside)`.
    """
```

The source plan's and the streaming selection's message renderers are renamed from
"unobserved" to "outside domain" (`_where_value_outside_domain_message`,
`_where_outside_domain_message`) and their wording says "outside the declared domain"
where it said "unobserved"; their two-case structure is unchanged.

## Phases

### Phase 1: The spanning dimensional fixture

**Delivers:** `write_dimensional_spanning`; its conformance test, including C12's
booking clause (claim 68); the contract-added columns' presentation tested on it
(claims 47–51).
**Demo:** builds the fixture in a temp dir, runs `validate` and prints every check
green; builds the booking variant and prints that exactly C12 fails; exports
(DuckDB, in a temp dir) a small config over the fixture with `origin` projected and
relabelled by `value_map`, an `order` journey fact over `state__fulfilment`, and a
history-point table over the tracked any-kind reference, and prints those rows.
**Contracts:** `write_dimensional_spanning`.
**Steps:** `source → author (2 files)`.

**Files:**
| Action | File |
|--------|------|
| Create | `tests/exporters/dimensional/_spanning.py` |
| Create | `tests/exporters/dimensional/test_spanning_fixture.py` |
| Create | `tests/exporters/dimensional/test_contract_columns.py` |
| Create | `docs/sprints/dimensional-membership-and-domain/demos/phase_1_spanning_fixture.py` |

**Tests:**
- `test_spanning_fixture.py`: the fixture passes every check `validate` returns
  (nineteen, C1–C13, C15–C20); building twice gives byte-identical `base.json` and
  identical row sets; each input the docstring lists has its witness rows (one
  assertion per input: two origins on `customer` and `courier`, the booking
  collections on `depot`, the holders pair at one instant, the delayed lifecycle
  start, decision rows naming both kinds, the tracked any-kind history naming two
  kinds).
- Claim 68: the positive fixture's booking membership tables carry the contract's
  `engine_written` and pass C12; a `Defect` removing `engine_written` on a booking
  membership table fails C1 and C12 (the vendored schema requires the field), and one
  changing it fails C12 only.
- Claim 47: `from: origin`, `from: origin_number`, `from: ref_kind__subject` (on the
  decision kind, constant sibling) project the contract values row for row.
- Claim 48: `derived: value_map` over `origin` relabels each origin id; an unmapped id
  renders `NULL`.
- Claim 49: a `history_interval` fact over `state__fulfilment` yields one row per
  state interval, `value` the state name, `NULL` on the interval before the delayed
  lifecycle start, `lead_sim_time` `NULL` on each record's last interval.
- Claim 50: a config reading `prop__entered__fulfilment` (default `slice_only`) is
  refused by `SliceOnlyColumnRefused`.
- Claim 51: a `history_point` / `history_interval` table over the tracked any-kind
  reference projects `value` as `<kind>:<id>` verbatim.
- Existing tests that must still pass: `tests/reader/`, `tests/_support/`.

### Phase 2: Membership identity and the one locator

**Delivers:** `find_membership_table`, `check_member_kind_declared`, the
reference-field rule, `build_membership_edge_sql` over a `TableSpec`, the membership
grain ordered and keyed by `join_index` (claims 27–32); `test_grains.py` and the
membership-edge tests of `test_reference_resolution.py` rebuilt.
**Demo:** on the spanning fixture: a membership-grain table over
`courier.capacity__holders` keyed `[courier_id, join_index]` prints the two
same-instant rows in `join_index` order; a membership FK whose destination kind is
not a declared member kind prints its MembershipEdgeResolvable message, with no data
read; a membership FK with no `property` on a lifecycle-bearing type prints the
refusal listing `roles__bound` and `roles__output`.
**Contracts:** `find_membership_table`, `check_member_kind_declared`,
`build_membership_edge_sql`, `build_membership_sql` (behavioral).
**Steps:** `source → author (3 files) → author (1 file)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/derivations/reference_resolution.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/fk.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/grains.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/validation.py` |
| Create | `tests/exporters/dimensional/test_membership_edges.py` |
| Modify | `tests/derivations/test_reference_resolution.py` |
| Modify | `tests/exporters/dimensional/test_grains_failfast.py` |
| Modify | `tests/exporters/dimensional/test_grains.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/dimensional-membership-and-domain/demos/phase_2_membership.py` |

**Tests:**
- Claim 27: a membership grain over the holders pair orders `record_id`, then
  `join_index`; the two same-instant rows keep `join_index` order where element order
  would reverse them; the compiled SQL's ORDER BY names no `elem__` column.
- Claim 28: `from: join_index` projects the contract column; a membership table keyed
  `[owner, join_index]` loads and exports.
- Claim 29: a type named `engine` owning a collection resolves its own membership
  table, not an `engine__<k>` kind's, for a membership grain's source and for a
  membership FK alike; a membership FK with no `property` on a kind owning several
  collections is refused, listing them; a membership grain with no `property` is
  refused at parse. The vendored schema forbids the type name `engine`, so the test
  uses a schema-invalid emit; the property tested is location by sidecar entry, not
  by name.
- Claim 30: a `via: membership` FK (records grain, and membership grain) whose
  destination kind is not in `member__<f>__kind`'s `references_kinds` raises
  MembershipEdgeResolvable with the doc's message, before any query executes.
- Claim 31: a point-in-time (`as_of`) membership FK locates its table under the
  destination kind; a `member_path` whose terminal kind is a declared member kind
  loads; one whose terminal kind is not is refused.
- Claim 32: a membership table with two reference fields and no `member_field` is
  refused; with `member_field` it resolves; a `member__<f>__id` with no
  `member__<f>__kind` carrying `references_kinds` is not a reference field.
- `test_reference_resolution.py`: the seven `build_membership_edge_sql` tests
  rebuilt on the builder over a `TableSpec` (narrowing by kind, where predicate
  scalar / list / BIGINT cast, not fan-out-free, missing member field); a missing
  table is now `find_membership_table`'s case and is tested there. The file's other
  ten ledgered tests stay ledgered for sprint 2.
- `test_grains.py`: all 27 ledgered tests rebuilt; the membership-order and
  query-spec-order tests assert the `join_index` order; the records-filter tests
  named for sub-types are renamed for the declared types (same intent: a filter on a
  records column selects its rows).
- `test_grains_failfast.py`: updated for the new order helper.

### Phase 3: The domain notice, everywhere it is emitted

**Delivers:** `declared_domain`, `check_predicate_values_declared`,
`check_where_values_declared` and the renamed source and streaming renderers (claims
33–40); `test_validation.py`, `test_election_fk.py`, `test_selection.py` and the
three dimensional tests of `test_notices.py` rebuilt; the one active streaming test
asserting the old wording edited.
**Demo:** on the spanning fixture, a config with a filter on `prop__segment`, on
`origin`, on `prop__state__loyalty`, on `ref_kind__subject` and a `history_point`
`value`, each with one value outside its domain (one scalar, one wholly-outside list,
one partly-outside list) prints each `predicate-value-outside-domain` notice in
config order and shows the export's exit status and table row counts unchanged by
the notices.
**Contracts:** `declared_domain`, `check_predicate_values_declared`,
`check_where_values_declared`.
**Steps:** `source → author (1 file) → author (2 files) → migrate (1 file) → author (2 files)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/dimensional/validation.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/engine.py` |
| Modify | `src/fabulexa_forge/exporters/selection_spine.py` |
| Modify | `src/fabulexa_forge/exporters/source/plan.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/selection.py` |
| Modify | `tests/exporters/dimensional/test_validation.py` |
| Modify | `tests/exporters/test_notices.py` |
| Modify | `tests/exporters/streaming/test_selection.py` |
| Modify | `tests/exporters/dimensional/test_election_fk.py` |
| Modify | `tests/exporters/dimensional/test_selection.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/dimensional-membership-and-domain/demos/phase_3_domain_notice.py` |

**Tests:**
- Claim 33: a records `filter` on `prop__<p>` with values outside
  `enum_domains[kind][p]` raises one notice per outside element, in config order.
- Claim 34: a filter on `prop__state__<L>` is checked against the lifecycle's
  declared states.
- Claim 35: a filter on `origin` is checked against the type's origin ids, on an
  engine kind against `engine`; on a type with an author property `origin`, the key
  `origin` is the contract column (checked against origin ids) and `prop__origin` the
  property (checked against its `enum_domains` entry).
- Claim 36: a filter on `ref_kind__<name>` is checked against the sibling's
  `references_kinds`; an empty list is a declared, empty domain.
- Claim 37: a `history_point` `value` outside its property's domain raises the notice.
- Claim 38: a scalar and a wholly-outside list say "the table will be empty"; a
  partly-outside list says "it contributes no rows" for each outside element.
- Claim 39: a value inside the domain that no row holds raises nothing; a column with
  no declared domain is not checked.
- Claim 40: the notice changes neither output nor exit code (one export with and one
  without the outside value); every notice the dimensional check, the source plan's
  check and the streaming eager pass emit has code `predicate-value-outside-domain`
  (the active streaming test and the rebuilt `test_notices.py` tests); none emits
  `discriminator-value-unobserved`.
- `test_validation.py`: the 23 ledgered tests rebuilt on the builder; its three active
  `test_discriminator_*` tests and the ledgered
  `test_discriminator_value_observed_emits_notice` rewritten as claims 33–39 above
  (intent change: declared domain, not observed values); tests of the sub-type
  premise deleted.
- `test_notices.py`: the three `test_discriminator_*` tests rebuilt on the builder
  against the new code and wording; `test_export_window_threads_sink_to_dimensional_compile`
  stays ledgered (incremental driver).
- `tests/exporters/streaming/test_selection.py::TestOutOfDomainNotices::test_two_case_wording_never_an_error`:
  asserts the new code and "outside the declared domain" wording.
- `test_election_fk.py` (migrate, 8 ledgered): star fixtures on the builder, intent
  unchanged; the other-mode rule applies to its incremental and playback cases.
- `test_selection.py` (15 ledgered, after `test_election_fk.py`, whose star fixture it
  imports): rebuilt on the builder; its notice assertions use the new code; the
  dimension filtered on "an unobserved discriminator value" becomes a filter value
  outside a declared domain.

### Phase 4: Compile tests on the builder

**Delivers:** every remaining dimensional test file whose subject the doc does not
change rebuilt on `write_emit`, `test_elapsed.py` included (claim 67, this sprint's
files), and the dimensional full-export cases of `test_cli_export.py`.
**Demo:** runs `fabulexa-forge export` on the spanning fixture with a config using a
type-2 dimension with `scd_window` and `date_ref`, a supplement and a rebase, to CSV
and to DuckDB in temp dirs, twice each, and prints that each pair is byte-identical
(DuckDB compared table by table).
**Contracts:** none (no source change).
**Steps:** `author (1 file) → migrate (fan-out, 10 files) → author (1 file)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `tests/test_cli_export.py` |
| Modify | `tests/exporters/dimensional/test_date_ref.py` |
| Modify | `tests/exporters/dimensional/test_export_date_dimension.py` |
| Modify | `tests/exporters/dimensional/test_export_dimensional.py` |
| Modify | `tests/exporters/dimensional/test_export_supplements.py` |
| Modify | `tests/exporters/dimensional/test_provenance.py` |
| Modify | `tests/exporters/dimensional/test_rebasing.py` |
| Modify | `tests/exporters/dimensional/test_scd.py` |
| Modify | `tests/exporters/dimensional/test_scd2_renderings.py` |
| Modify | `tests/exporters/dimensional/test_scd2_source_filter.py` |
| Modify | `tests/exporters/dimensional/test_elapsed.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/dimensional-membership-and-domain/demos/phase_4_compile_on_builder.py` |

**Tests:**
- `test_cli_export.py`: the 18 ledgered `mode: dimensional` full-export cases (no
  `--next`, `--from` / `--to` or range flag) rebuilt on the builder:
  `test_cmd_export_bogus_timezone_rejected`, `..._cli_overrides_config_rebase`,
  `..._csv_success`, `..._does_not_pin_when_anchor_is_none`, `..._duckdb_success`,
  `..._empty_rebase_block_config_error`, `..._export_error_surfaces`,
  `..._full_export_with_supplements_csv`, `..._full_export_with_supplements_duckdb`,
  `..._pins_session_when_anchor_resolves`, `..._rebase_flags_exit_zero`,
  `..._rebase_flags_shift_timestamp`, `..._supplement_file_missing_exits_1_no_output`,
  `..._supplement_source_is_output_exits_1_target_empty`,
  `..._tz_aware_base_date_rejected`, `test_main_export_dispatches`,
  `test_main_malformed_base_date_argparse_error`,
  `test_no_incremental_flags_full_export_unchanged`. Its base, source and incremental
  cases stay ledgered unless they XPASS (then the XPASS rule).
- Each migrated dimensional file: every ledgered test passes on the builder with its
  intent unchanged (ids per the ledger: `test_date_ref` 16, `test_export_date_dimension`
  11, `test_export_dimensional` 9, `test_export_supplements` 15, `test_provenance` 28,
  `test_rebasing` 6, `test_scd` 22, `test_scd2_renderings` 11, `test_scd2_source_filter`
  4); `test_scd2_source_filter`'s "without filter keeps all subtypes" case is renamed
  for the declared types (an unfiltered type-2 dimension keeps every record).
- `test_elapsed.py` (active, 22 tests): its hand-written `run.duckdb` replaced by a
  `write_emit` emit with a declared engine kind in place of `tick_decision`; every
  test still passes.
- Closing step: remove every migrated file's ids from the ledger; apply the
  other-mode rule to `test_provenance.py`'s four base/source cases.

## What Doesn't Change

- The reference graph, path hints, `lookup`, `build_reference_path_sql`,
  `_path_hint_to_cols` and the slice-only hop check: sprint 2.
- FK closure: no FK form narrows to a destination population in this sprint; the
  membership FK forms change only in how they locate their table and check the member
  kind.
- `truncated_tape.py`, `scd.py`, `windowing.py`, `lookup.py`, `init.py`,
  `populations.py`: untouched.
- The reader, including `build_membership_relation_sql` and its name composition, and
  conformance code: untouched (claim 68 adds a test, not a check).
- Source and streaming predicate coverage: only the code, the renderer names and the
  wording change (the doc's Decision 18).
- `tests/exporters/_emit_fixtures.py`: kept for the areas that still import it.
- `tests/exporters/dimensional/test_columns.py`: its scratch in-memory tables are not
  emits (the doc's claim 67 as fixed in planning).
- The point-in-time FK's tie-break order (`joined_sim_time DESC, record_id ASC`).

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/derivations/reference_resolution.py` | `build_membership_edge_sql` over a located `TableSpec` |
| `src/fabulexa_forge/exporters/dimensional/fk.py` | `find_membership_table` (replaces `_find_membership_table`), `check_member_kind_declared`, reference field by `references_kinds`; every membership FK form uses both |
| `src/fabulexa_forge/exporters/dimensional/grains.py` | Membership grain located through `find_membership_table`, ordered `record_id`, `join_index` |
| `src/fabulexa_forge/exporters/dimensional/validation.py` | Membership source via the locator; `declared_domain`, `check_predicate_values_declared` (replaces `check_discriminator_value_observed`) |
| `src/fabulexa_forge/exporters/dimensional/engine.py` | Call site and docstring of the domain check |
| `src/fabulexa_forge/exporters/selection_spine.py` | `check_where_values_declared` (renamed), new code |
| `src/fabulexa_forge/exporters/source/plan.py` | Renderer renamed, "outside the declared domain" wording |
| `src/fabulexa_forge/exporters/streaming/selection.py` | Renderer renamed, "outside the declared domain" wording |
| `tests/exporters/dimensional/_spanning.py` | New: the spanning dimensional fixture |
| `tests/exporters/dimensional/test_spanning_fixture.py` | New: fixture conformance, C12 booking clause |
| `tests/exporters/dimensional/test_contract_columns.py` | New: claims 47–51 |
| `tests/exporters/dimensional/test_membership_edges.py` | New: claims 29–32 |
| `tests/derivations/test_reference_resolution.py` | Membership-edge tests rebuilt |
| `tests/exporters/dimensional/test_grains.py`, `test_grains_failfast.py` | Rebuilt; `join_index` order |
| `tests/exporters/dimensional/test_validation.py` | Rebuilt; domain-notice tests rewritten |
| `tests/exporters/test_notices.py` | Three dimensional notice tests rebuilt |
| `tests/exporters/streaming/test_selection.py` | One assertion: new code and wording |
| `tests/exporters/dimensional/test_election_fk.py`, `test_selection.py` | Rebuilt on the builder |
| `tests/test_cli_export.py` | Dimensional full-export cases rebuilt |
| `tests/exporters/dimensional/test_date_ref.py`, `test_export_date_dimension.py`, `test_export_dimensional.py`, `test_export_supplements.py`, `test_provenance.py`, `test_rebasing.py`, `test_scd.py`, `test_scd2_renderings.py`, `test_scd2_source_filter.py`, `test_elapsed.py` | Rebuilt on the builder |
| `tests/port_ledger.yaml` | This sprint's ids removed (or moved by the other-mode rule) |
| `docs/sprints/dimensional-membership-and-domain/demos/phase_{1..4}_*.py` | Demos |
