# Sprint: typoed-references (S4 cut, sprint C)

## Purpose

An author misspells foreign keys the way people and systems do (two characters swapped, the wrong case, a stray space), and a student finds each
one in every export mode as a key that joins nothing. Every id a corrupt run orphans, by any operation, has a recorded key.

**Design:** `docs/architecture/pending/corrupter-grammar-and-declared-types.md` ("the doc"), § 1, § 2, § Interface Contracts, § Validation Rules, § What the
real-emit kit must learn, Decisions 1-7, 22, 23, Claims 27-38. It holds the semantics; this spec holds contracts, phases and tests and does not repeat it.
The doc is closed to review. Where § Sprint decisions below says more, it wins.
**Cut:** `docs/sprints/corrupter-grammar-and-declared-types-cut.md`. Sprints A (PR #111) and B (PR #115) are merged; what they changed underneath is in
`docs/sprints/declared-types/evidence.md` and `docs/sprints/corrupter-grammar/evidence.md` and `review.md`.
**Tier: standard.** One operation, one key rule and one reading rule inside existing layers; no new layer, reader contract, storage or manifest version.

## Scope

**Capabilities touched:**
- corrupters: `mistype_reference` (the thirteenth operation) and its slipped orphan key; orphan keys on a reference's history values; phantoms and dangles that avoid
  every recorded orphan; `placement: correlated`'s `value` checked at load
- derivations, streaming, playback, dimensional, source: a zoned value in the anchor's zone everywhere (F29, control's ruling); an any-kind history value without a colon
- examples: one operation in security-logs' `corrupt.yaml`, one recipe; `tools/every_operation.py`; the real-emit kit (a patch, outside the repo)

**Not included:** canonical docs and the authoring skills (the fold after this sprint; notes go to `~/.claude/handoffs/s4-design/for-fold/typoed-references.md`);
F28 (a list in a CSV, S6); the committed merge-gate configs and matrix (records of a past run).

## Step 0: merge main (10 min)

`git merge origin/main` before Phase 1. Expected: S7 sprint A (`title-and-references`), which makes `title` required in every `ExportConfig`. From then on every export config
this sprint writes in a test, demo or recipe header carries a title. If it has not landed, start without it and merge at the next phase boundary, then run its codemod
(`tools/codemods/add_export_title.py`) over this sprint's new files. Stream and corrupt configs take no title.

## Files shared with the sessions beside this one

| File | S7 sprint A (`title-and-references`, building) | This sprint |
|---|---|---|
| `src/fabulexa_forge/config/models.py` | `ExportConfig.title` | `MistypeReference`, the operation union, `Correlated.value`'s docstring |
| `tests/qa/test_merge_gate.py` | its reference gate (Phase 3) | the coverage count 12 -> 13 |
| `tests/exporters/source/test_unresolved_references.py`, `tests/exporters/base/test_any_kind_references.py`, `tests/incremental/test_corrupted_drip.py`, `tests/integration/test_host_time_zone.py` | titles, by codemod | not edited; read as patterns. New files are used instead |
| `real-emit/selftest.sh`, `real-emit/selftest_emits.py` (the kit, outside the repo) | titles, as `~/.claude/handoffs/title-and-references/kits.patch` | Phase 4's patch, made **on top of** that one; control applies S7's first |

S7 A touches no file of `corrupters/`, `derivations/`, `playback/`, `exporters/streaming/` or `reader/`, nor `dimensional/fk.py`, `scd.py`, `grains.py`.
**S6** (one JSON key dropped, and F28) went from planning to design on 2026-12-15, so nothing of it builds beside this sprint. Its likely ground that this sprint also edits:
`config/models.py`, `_sql.py`, `exporters/streaming/engine.py`, `derivations/properties.py`.

## Breaking Changes

1. **A zoned value's text.** Streams and tier-1 playback print a `TIMESTAMP WITH TIME ZONE` value in the resolved anchor's zone, where they printed UTC. A *tracked* zoned
   property also changes in the source event log's `changes` and in a history fact's `value`: both printed the producer's text. The instant is unchanged. No published world has such a column.
2. **A stream's `where` on a zoned column** reads an element without an offset in the anchor's zone, as an export's `where` does. It read UTC.
3. **Configs accepted today and refused now, `corrupt`:** a `placement: correlated` whose `value` its column's type cannot hold, or that is outside its declared domain.
   **Published configs refused: none.** Read against the sidecars at planning: nhs (`pathway_type: emergency`), retail (`segment: budget`), ride-sharing-marketplace (`loyalty_band: new`) and
   the recipes `mnar-correlated-nulls` and `mutate-typo-mnar-placement` (`status: discharged`) all name a declared value.
4. **An any-kind history value without a colon** (only a corrupted bundle holds one) is read as an id, not as NULL.
5. **A phantom's `record_index`** is the next free one above the kind's highest, not above the largest recorded orphan's. Same result for every run that has no slipped key.

## Success Criteria

- [ ] Claims 27-37, each with a deciding test; Claim 38 for security-logs' packaged corrupt by one real kit run, nhs by the nightly
- [ ] F29: one synthetic zoned value has one offset in every output of one run
- [ ] A misspelt placement value refused at load with the closest declared value
- [ ] Goldens move exactly as § Predicted moves; no clean published export, manifest, stream or notice moves
- [ ] The kit's self-test passes on the sprint tree with the patch, every new mutant killed

## Contracts

### Phase 1: zoned values

```python
# src/fabulexa_forge/_sql.py
def holds_zoned_instant(sql_type: str) -> bool:
    """
    Whether DuckDB prints a value of this type in the session's time zone.

    Args:
        sql_type: A declared type.

    Returns:
        True for TIMESTAMP WITH TIME ZONE / TIMESTAMPTZ in any case, alone or nested (`TIMESTAMPTZ[]`, a STRUCT field). False for every
        other type, TIME WITH TIME ZONE included (it carries its own offset), and for a quoted field or enum name that spells one.
    """

# src/fabulexa_forge/derivations/properties.py
def history_value_text(text_expr: str, sql_type: str) -> str:
    """
    A `history` text as an output prints it.

    Args:
        text_expr: SQL of the stored text (VARCHAR).
        sql_type: The property column's declared type.

    Returns:
        `text_expr` unchanged unless `holds_zoned_instant(sql_type)`; then a VARCHAR expression: the typed value's text in the session's zone
        where the type can read the text, else the text itself. NULL text gives NULL.

    Raises:
        SidecarStructureError: `sql_type` is not a type name.
    """

def fold_property_exprs(col, tracked_value_expr):
    """As today; a tracked fixed-kind or scalar value passes through `history_value_text`. The one change feeds the streams, tier-1 events and
    snapshots, and the source event log."""
```

- `exporters/dimensional/grains.py`: both history grains expose `value` through `history_value_text`; the `where: {value}` condition still reads the typed value.
- `exporters/streaming/engine.py`: `resolve_streams` pins the session zone (`pin_session_timezone`) whenever an anchor resolves, before any check or read;
  `_check_stream_render_anchor` keeps its refusal only.
- `playback/head.py`: `open_playback` pins it whenever `anchor` is not None, after the selection resolves. With None nothing is pinned: the session keeps the zone it has (UTC on a freshly opened emit).
- `reader/emit.py`: `pin_session_timezone`'s docstring lists its callers and says that an open emit has one zone: the last anchor pinned on it.

### Phase 2: the operation and its key

```python
# src/fabulexa_forge/config/models.py
ReferenceMutationSpec, class MistypeReference        # the doc's § Config models, word for word; `requires_columns` as DangleReference has it

# src/fabulexa_forge/corrupters/state.py
OrphanRoute: TypeAlias = Literal["dangled", "mistyped", "history"]

class CorruptState:
    orphan_routes: dict[tuple[str, str], OrphanRoute]
    """(kind, record_id) -> which rule made the orphan. Same keys as `minted_orphans`, which now holds every orphan this run made but a deletion's."""

    def mint_record_index(self, table_name: str, held: frozenset[int]) -> int:
        """
        The next `record_index` above the table's high-water mark that `held` does not hold; the mark moves to it.

        Args:
            table_name: The records table receiving one phantom row.
            held: Every index an orphan of the kind has, this run's and earlier runs'.

        Returns:
            The minted index.

        Raises:
            CorruptError: As today, no mark was captured for the table.
        """
# `floor_record_index_marks` and its call in engine.py are deleted.

# src/fabulexa_forge/corrupters/orphan_slips.py  (new)
class MistypedId            # the doc's § Functions, word for word
def slip_orphan_key(...)    # the doc's § Functions, word for word; the caller records the route

def id_candidates(record_id: str, mutation: ReferenceMutationSpec, seed: float) -> Iterator[str]:
    """
    The misspellings of one id, best first (the doc's § 1, the `mutation` table).

    Args:
        record_id: The id; it names a live record.
        mutation: The operation's mutation.
        seed: The unit's draw in [0, 1).

    Yields:
        Under `typo`, endless: each exchange of two adjacent characters that changes the id, positions scanned from the seeded start, then the id with
        its last character struck again, and again. Under `case` and `whitespace`, one candidate, which may equal the id.
    """

def held_ids_among(
    state: CorruptState, kind: str, candidates: Collection[str], sidecar: Sidecar
) -> set[str]:
    """
    The candidates a misspelt id toward `kind` may not take.

    Args:
        state: The working set at the operation's start.
        kind: The target kind; its records table is in the working set.
        candidates: The ids to look up.
        sidecar: The source's sidecar: pins and earlier runs' orphans.

    Returns:
        Those that name a live record, a record this run deleted, a pinned record, an earlier run's orphan, or an orphan this run made by another route than
        `mistyped`. One statement.
    """

# src/fabulexa_forge/corrupters/operations/mistype_reference.py  (new)
def resolving_cells(state: CorruptState, population: TablePopulation, column: str, col_spec: ColumnSpec) -> pyarrow.BooleanArray:
    """
    Whether each population row's reference cell is one `mistype_reference` may draw.

    Args:
        state: The working set at the operation's start.
        population: The resolved table's population.
        column: The reference column.
        col_spec: Its current ColumnSpec.

    Returns:
        One boolean per row, in population order, held in Arrow: the id is non-NULL, its kind is known and has a records table, and the id names a live
        record of it. One statement per target kind the column names.
    """

class MistypeReferenceCorrupter:
    """Corrupter for `kind: mistype_reference`: rewrites a resolving reference's id to a misspelling that names no record, and its `ref_index__` sibling to the orphan's
    recorded index. One draw per selected unit after the unit draw, whatever the mutation. `corrupters/operations/__init__.py` registers it."""

# changed behaviour
# dangle_reference._mint_orphan_key: n is also refused when its id, its index -(n+1) or its presentation key is one of an earlier run's orphans' or of an orphan this run
#   made by the routes "mistyped" or "history". The run's own dangles toward one kind still share one sentinel.
# insert_rows._taken_ids: an orphan this run made is taken too; the phantom's index comes from `mint_record_index` with every recorded orphan's index of the kind.
# validate._eligible_columns_for_operation takes MistypeReference; the value-operation hint names it (the doc's § Against the bundle).
# manifest.DefectRecord.orphan_key, sidecar.OrphanKey: docstrings per the doc's § Manifest. `defect_manifest.schema.json` is regenerated (description text only).
```

### Phase 3: history values that stop resolving

```python
# src/fabulexa_forge/derivations/properties.py
def split_any_kind_history_value(value_expr: str, sole_kind: str | None) -> tuple[str, str]:
    """
    Split a tracked any-kind reference's history value into kind and id.

    Args:
        value_expr: A VARCHAR SQL expression holding the history value.
        sole_kind: The column's declared target when it declares exactly one, else None.

    Returns:
        (kind_expr, id_expr), VARCHAR. With a colon: the text before and after the first one. Without: `sole_kind` (NULL when None) and the whole text.
        Both NULL for a NULL value.
    """

# src/fabulexa_forge/corrupters/operations/_history_references.py  (new)
def read_reference_text(text: str, col: ColumnSpec) -> tuple[str | None, str]:
    """
    The (kind, id) a reference property's history text names, as the exports read it.

    Args:
        text: The stored text.
        col: The property's `prop__<p>` column in the source's sidecar; it is a reference.

    Returns:
        The target kind and the id. The kind is None when the column cannot name the kind the text gives, or when an any-kind text has no colon and
        the column declares several kinds.
    """

@dataclass(frozen=True)
class HistoryRewrite:
    """One `history.value` cell of a reference property this operation rewrote."""
    draft: int
    """Index into the operation's drafts."""
    column: ColumnSpec
    old_text: str
    new_text: str
    seed: float

def record_history_orphans(
    state: CorruptState, rewrites: Sequence[HistoryRewrite], mutation: MutationSpec, sidecar: Sidecar
) -> Mapping[int, tuple[str, str]]:
    """
    Record the orphans one `mutate_cells` on `history.value` made (the doc's § 2).

    Args:
        state: The working set; new keys go to `minted_orphans` under the route "history".
        rewrites: The operation's rewritten reference values, in canonical unit order.
        mutation: The operation's mutation.
        sidecar: The source's sidecar.

    Returns:
        Draft index -> the (kind, id) it orphans, for each rewrite whose new text names a kind with a records table and no live record of it. The caller
        sets `DefectDraft.orphaned`. A fixed number of statements per target kind.
    """
# engine._attach_orphan_keys also reads the source's earlier keys, so a value that lands on an earlier run's orphan carries that key.
```

Callers of the split pass `sole_kind` from the column's `references_kinds`: `fold_property_exprs`, `tape_end`, `truncated_tape`, `dimensional/fk.py`, `dimensional/scd.py`. `_disagreement_predicate`
loses its no-colon clause: the id is never NULL beside a non-NULL value.

### Phase 5: the placement value

```python
# src/fabulexa_forge/corrupters/where_checks.py
def check_placement_value(
    placement: Correlated,
    specs: Sequence[TableSpec],
    where: Mapping[str, PredicateValue] | None,
    sidecar: Sidecar,
    written: frozenset[tuple[str, str]],
    location: str,
) -> None:
    """
    Check a correlated placement's `value` at load, as a `target.where` entry on its column is checked. Reads no row.

    Args:
        placement: The placement.
        specs: The resolved tables as the config's earlier operations leave them.
        where: The operation's `target.where`: over `history` its `kind` and `property` entries give the value's property.
        sidecar: The source's sidecar.
        written: As `check_where_values` takes it.
        location: `operations[<i>].placement.value`.

    Raises:
        CorruptValidationError: The shared value check refuses it, with its text.
        SidecarStructureError: The column's declared type is not a type name.
    """
```

`selection._correlated_weights` renders its condition with the renderer `build_predicate_clause` uses, the typed `history` value included, so what is checked is what is weighed. No golden has
a correlated placement over `history`.

## Phases

Every phase: agents run the tests of the files they touched plus `pre-commit run --files ...`; one review reads every file of the diff and cites each claim's deciding test by file and
line; then the gate once: `PYTEST_ADDOPTS=--maxfail=3 ~/.claude/handoffs/control2/gate make check` (4.8-7.5 min in sprint B). It proves that nothing in the repo broke and that every golden is as
the phase says; a claim is proven by its own test. After a fix: `uv run pytest --lf -q`, then the gate once. Start it when the review's fixes are in. A third fix cycle in a phase stops and reports.
Record in `docs/sprints/typoed-references/evidence.md`: gate minutes and count, fix cycles, claims with tests, findings with size. Visible changes go to the for-fold file.

### Phase 1: one zone for a zoned value (50 min)

**Claims:** F29. **Steps:** none (single implementer). **Goldens:** none moves.
**Demo:** one synthetic emit in America/New_York with a constant and a tracked zoned property: base CSV, event log, history fact, stream, tier-1 events and snapshot, one offset in all.

| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/_sql.py` |
| Modify | `src/fabulexa_forge/derivations/properties.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/grains.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `src/fabulexa_forge/playback/head.py` |
| Modify | `src/fabulexa_forge/reader/emit.py` |
| Modify | `tests/test_sql.py` |
| Modify | `tests/derivations/test_history_value.py` |
| Create | `tests/exporters/test_zoned_values.py` |
| Create | `docs/sprints/typoed-references/demos/phase_1_zones.py` |

Start from the planning probe `~/.claude/handoffs/s4-design/spikes/plan-c/zones.py` (its emit and its printed outputs, today's and the prototype's).

**Tests** (America/New_York, one constant and one tracked `TIMESTAMPTZ`, a summer and a winter instant):
- Every output of § Predicted moves' zone table, each cell stated outright. Within one run, a stream's `c`, `u` and closing `r`, the event log's `changes`, a type-2 version and a history fact carry one offset per instant.
- The zone does not depend on another column's `instant` election: the two streams of the vault finding give one text for `seen`.
- Tier 1: with an anchor, replaying the events gives the snapshot's text, at a middle position and at the end (a pin without the fold change breaks this: the mutant to ask for). With None, UTC, as today.
- A stream's `where: {seen: '<wall clock without offset>'}` selects the rows the same `where` selects in a source export.
- An unreadable stored text of the tracked property prints as itself in the stream, the log and tier 1, and is NULL in base at a horizon, as today.
- `holds_zoned_instant`: the two spellings, lower case, `[]`, a `STRUCT` field, a `MAP`; false for `TIMETZ`, `TIMESTAMP`, a quoted field and an `ENUM` member that spell the name.
- A clean fold over plain types has the SQL text it has today (`tests/derivations/golden/fold_sql` unchanged in this phase).

### Phase 2: `mistype_reference` and its key (80 min)

**Claims:** 27, 28, 29, 30, 31, 32, 36, 37 (corrupt half).
**Demo:** the typed world, owners keyed by UUID: three mutations, each with its id, index and key beside the owner's own.
**Steps:** `source -> author`. **Goldens:** none moves; new cases are added.

| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/config/models.py` |
| Create | `src/fabulexa_forge/corrupters/orphan_slips.py` |
| Create | `src/fabulexa_forge/corrupters/operations/mistype_reference.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/__init__.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/dangle_reference.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/insert_rows.py` |
| Modify | `src/fabulexa_forge/corrupters/state.py` |
| Modify | `src/fabulexa_forge/corrupters/engine.py` |
| Modify | `src/fabulexa_forge/corrupters/validate.py` |
| Modify | `src/fabulexa_forge/corrupters/manifest.py` |
| Modify | `src/fabulexa_forge/corrupters/defect_manifest.schema.json` |
| Modify | `src/fabulexa_forge/reader/sidecar.py` |
| Modify | `tests/config/test_corrupt_config.py` |
| Modify | `tests/corrupters/_golden_cases.py` |
| Modify | `tests/corrupters/test_scale.py` |
| Modify | `tests/corrupters/test_typed_columns.py` |
| Modify | `tests/corrupters/test_validate_config.py` |
| Modify | `tests/corrupters/test_chained_orphans.py` |
| Modify | `tests/corrupters/operations/test_insert_rows.py` |
| Create | `tests/corrupters/test_orphan_slips.py` |
| Create | `tests/corrupters/operations/test_mistype_reference.py` |
| Create | `docs/sprints/typoed-references/demos/phase_2_mistype.py` |

The source step starts from the prototype `~/.claude/handoffs/s4-design/spikes/mistype.py` and the index model `spikes/review1/index_rule.py`. It reads decisions 4-9.

**Tests:**
- 27: every mistyped id differs from the original and is none of: live, deleted by this run, pinned, an earlier run's orphan, a sentinel of this run, for each; two `mistype_reference`
  operations may meet on one id and then share its key. A cell whose id resolves to nothing, is NULL, or whose kind has no table is never drawn.
- 28: `ref_index__<p>` equals the recorded index in `base.json` and `defects.json`; `ref_kind__<p>` and `history` are byte-equal to the source's. One 64-character target drawn 59 times gives 59 distinct
  indexes, the last ones consecutive from the greatest live index up; 5,000 orphans toward 10 targets finish inside `test_scale.py`'s cost bound (decision 7).
- 29: casefold, or strip, of each new id gives the original; an all-digit id under `case` is a no-mutation unit: not counted, no defect, its draw spent.
- 30: presentation keys over `VARCHAR`, `BIGINT`, `UBIGINT`, `TINYINT`, `UUID` and `DATE`: legal for the type, held by no record; `case: upper` over a `UUID` takes an exchange, not the same UUID; a `TINYINT` kind with every value taken
  and a NULL target key record none.
- 31: two cells reaching one orphan share one key; over a run of mistypes, dangles and deletes no two orphans of a kind share an id, index or key; a dangle moves past a slipped negative key and a slipped index.
- 32: impacts C17, C17 with C6 (tracked), C10 (member), C17 with C18 (a decision's subject), resolved by the oracles.
- 36: a phantom after a mistype, in the same run and in a chained one, takes neither an orphan's id nor its index; its index is the next free one (a slipped index of 119,999 does not move it).
- 37: two runs are byte-identical; a unit spends one draw after the unit draw under each mutation.
- A seeded property test: 200 chained pairs of runs of random reference, delete and insert operations over the typed world hold the doc's invariants 2 and 3, read from the output bundle in plain Python.
- Parse: no `columns`, no `mutation`, a mutation of another kind (the message names the three). Load: a `columns` entry matching no reference column; the value-operation hint's new text.
- Golden cases added: `typo` on an untracked and on a tracked reference, `case` on an any-kind one, `whitespace` on a member id, and one run composing mistype, dangle and insert.

### Phase 3: every orphan shows its key (90 min)

One cause: an id that stops resolving is read and rendered alike wherever it was broken. **Claims:** 33, 34, 35, 37 (notices).
**Demo:** one mistyped tracked reference and one mutated reference history value, through a source drip of three windows, a type-2 table, base at a slice, a stream and a tier-1 play.
**Steps:** `source -> author -> author`. **Goldens:** two SQL goldens move (§ Predicted moves).

| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/derivations/properties.py` |
| Modify | `src/fabulexa_forge/derivations/row_state_events.py` |
| Modify | `src/fabulexa_forge/derivations/state_at.py` |
| Modify | `src/fabulexa_forge/derivations/tape_end.py` |
| Modify | `src/fabulexa_forge/derivations/truncated_tape.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/fk.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/scd.py` |
| Create | `src/fabulexa_forge/corrupters/operations/_history_references.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/mutate_cells.py` |
| Modify | `src/fabulexa_forge/corrupters/engine.py` |
| Modify | `tests/derivations/test_history_value.py` |
| Modify | `tests/derivations/test_any_kind_pair.py` |
| Modify | `tests/derivations/test_truncated_records.py` |
| Modify | `tests/derivations/golden/fold_sql/spanning/row_state_events__engine__queue.sql` |
| Modify | `tests/derivations/golden/fold_sql/spanning/state_at__engine__queue.sql` |
| Create | `tests/corrupters/test_history_orphans.py` |
| Create | `tests/exporters/test_mistyped_references.py` |
| Create | `tests/incremental/test_mistyped_drip.py` |
| Create | `tests/playback/test_mistyped_playback.py` |
| Create | `docs/sprints/typoed-references/demos/phase_3_every_mode.py` |

**Tests:**
- 35, `test_history_orphans.py`, one case per row of the doc's two § 2 tables: a fixed reference to a live record (no key) and to none; an any-kind value with a nameable kind, an unnameable one, and
  no colon over one kind and over several; an id this run or an earlier one recorded, or deleted (that key, nothing new, the bundle opens); an old value that named nothing (next free index, no
  presentation key). Every mutation kind a `history` value takes runs to exit 0.
- 35, rendered: the recorded key in the integer and the presentation column of base at every distinct history instant and in a source window; the raw text in a text column and NULL with `reference-unrenderable` in any
  other one where there is no kind. `via: value`: NULL without a notice for another kind.
- 33, `test_mistyped_references.py`: {`record_id`, `record_index`, `presentation_id` as `VARCHAR`, `BIGINT`, `UUID`, and none recorded} x {untracked, tracked, any-kind, member} x {source state table and junction, event log, dimensional
  foreign key, base value and `<p>_key`, stream}: the value the doc's § 1 tables give, stated outright; the cell site equals the translated site. A type-2 table and a membership fact included.
- 34: a tracked reference closes with one `r` in a stream and in tier 1, none when the record was deleted first, and with one closing version in a type-2 table; source, base and dimensional drips turn in the window whose end
  passes `slice_at` and drain to the one-shot export. Tier 1 carries the raw id in events, snapshot and closing `r`.
- 37: the notices of two runs of each mode are equal, text and order.
- An any-kind value without a colon equals its cell when both name the sole kind's same record: no `r`, no closing version (decision 10).

### Phase 4: published configs, the tool and the kit (70 min)

**Claims:** 38's preparation. **Demo:** the recipe on the bed world: two patients, one misspelt doctor, one shared key.
**Steps:** `source -> author` (the repo's files, then the kit's copy). **Goldens:** none moves.

| Action | File |
|--------|------|
| Modify | `docs/examples/security-logs/corrupt.yaml` |
| Modify | `docs/recipes/README.md` |
| Create | `examples/recipes/corrupt/mistyped-reference/config.yaml` |
| Create | `examples/recipes/corrupt/mistyped-reference/expect.yaml` |
| Modify | `tools/every_operation.py` |
| Modify | `tests/qa/test_every_operation.py` |
| Modify | `tests/qa/test_merge_gate.py` |
| Create | `docs/sprints/typoed-references/demos/phase_4_recipe.py` |

- **security-logs:** one operation `case_drifted_decision_subject` (`mistype_reference`, `records__engine__decision.prop__subject`, `rate: 0.01`, `{kind: case, form: upper}`), placed just before `schema_drift`. It teaches a collector that upper-cases host
  ids: the exports key hosts by number, so the student finds source hosts that join nothing and are not `-1`, the same wrong number for the same host each time. The header takes § Predicted moves' counts.
- **Recipe `mistyped-reference`** (bed world): `typo` on `patient.prop__primary_staff_id`, `case: upper` on `patient.prop__doctor_id` (both patients name d001, so two defects share one orphan and one key). Its header shows `keys: {doctor: record_id}` beside
  the default integer key: the same typo with a spelling and without one. Index row; 29 recipes (the fold corrects the count in `CAPABILITIES.md` and `corrupters.md`).
- **`tools/every_operation.py`:** thirteen operations, `mistype_reference` (`typo`) after `mispoint_reference`, landing units counted over resolving cells. `drop_events` takes `where: {property: [<a>, <b>]}`, the two tracked properties with the most `history` rows, and
  `freeze_series` `where: {property: {not_in: [<a>]}}` where another property has a series it can freeze (no `where` otherwise). `test_merge_gate.py` expects 13/13.
- **The kit** (`~/.claude/handoffs/s5-design/real-emit/`, never edited in place: the nightly reads it every night). Copy it to the scratchpad, apply S7's `kits.patch` if control has not yet, add what the doc's § What the real-emit kit must learn lists: the three classes; `contract_rules` present exactly when
  the doc's § 3 says; `orphan_key` on a `mutate_cells` defect over a reference's history value, and its absence where there is no kind; NULL with its notice for an unreadable typed value; the no-colon reading; tier-1 and stream text of a zoned value; 13/13. Each addition has a self-test
  input and a mutant killed. `GATE= timeout 900 ./selftest.sh <sprint tree>` on the copy. Deliver `~/.claude/handoffs/s4c/kit.patch` (`diff -ruN`), applied once to a fresh copy and proven by `cmp`, with a README of three lines: what it needs first, the apply command, the expected last line.
- The kit still runs on a corrupted bundle without the new classes (the self-test on the sprint tree with today's inputs).

### Phase 5: the placement value, and cleanup (55 min: 20 + 35)

**Demo:** a misspelt `placement.value` refused with the closest value; the right one weighted.
**Steps:** none (single implementer). **Goldens:** none moves.

| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/config/models.py` |
| Modify | `src/fabulexa_forge/corrupters/where_checks.py` |
| Modify | `src/fabulexa_forge/corrupters/validate.py` |
| Modify | `src/fabulexa_forge/corrupters/selection.py` |
| Modify | `src/fabulexa_forge/corrupters/impact/oracles_references.py` |
| Modify | `src/fabulexa_forge/reader/conformance.py` |
| Modify | `tests/corrupters/test_where_checks.py` |
| Modify | `tests/corrupters/test_selection.py` |
| Create | `docs/sprints/typoed-references/demos/phase_5_placement.py` |

- Placement tests: a misspelt enum value, a number past a bound, an uncastable one, over one table and over several (the union's message), each equal to the `where` refusal after its location, before any row is read; accepted: a value an earlier operation
  or an earlier run may have written, a declared value no row holds; over `history` with one property, `'05'` weighs a `BIGINT` `5` as `where` selects it. The packaged configs and recipes pass (the existing parametrized tests read them).
- Cleanup, ruled by control: `state__` spelled inline at `oracles_references.py:496`, `conformance.py:2146` and `:3278` becomes `lifecycle_state_property`.
- The phase reviews' small findings. Time-boxed at 35 min (10% of the sprint); what does not fit is sized and reported.

### Sprint end (not a code phase), 50 min

1. **One whole-diff review**, split by file list between two reviewers from the start (sprint B's lesson), and the **delivery check**: Claims 27-38, F29 and the placement check, each to its deciding test by file and line, or a gap. Fixes, then `make check` once on the final tree.
2. **Two real runs, after the last change to `src/`**, each once, THP recorded, emits under `~/.cache/forge-control/emits/4a284c048`, output in the scratchpad and deleted afterwards:

   | Run | Why it is allowed | Expected | Stop and report when |
   |---|---|---|---|
   | The patched kit on security-logs' packaged corrupt: `corrupt` with `configs/security-logs/corrupt.yaml` synced from the sprint tree, `export_all.sh`, `run_checks.sh corrupted` (each step takes `gate --exclusive` itself: run them bare) | The check control names; Claim 38. Also the performance risk: the run peaks at 3.29 GiB today and gains an operation over its largest records table | 13 min: corrupt about 45 s and 3.3 GiB; § Predicted moves' counts; 0 MISSING, 0 BAD | over 65 s or 4 GiB; any count off its prediction; any MISSING or BAD |
   | `corrupt` with one `mistype_reference {typo}` at `rate: 0.01` on the same column, then the `source` and `dimensional` exports of it, under one `gate --exclusive` | A predicted risk: about 4,300 orphans inlined in every key join, a shape no published config has | under 2 min; each export within 50% of the packaged corrupted one's wall | an export over 4 GiB or past 50% |

3. `Control session: READY FOR CI <sha>`, naming the kit patch to apply with the merge. No compare, no demo runs, no nhs run: the nightly does those.

**Total: 405 min planned (6.8 h)**: merge 10, phases 50 + 80 + 90 + 70 + 55, end 50. Sprint B planned 340 and took about 180 for its phases and end, so expect **about 4 h**. **One planned handoff, after Phase 3.**

## Claims to phases

| Claim | Phase | Decided by |
|---|---|---|
| F29 | 1 | `tests/exporters/test_zoned_values.py` |
| 27, 29, 30, 32 | 2 | `tests/corrupters/operations/test_mistype_reference.py`, `tests/corrupters/test_orphan_slips.py` |
| 28, 31 | 2 | `tests/corrupters/test_orphan_slips.py`, `test_scale.py` |
| 36 | 2 | `tests/corrupters/test_chained_orphans.py`, `operations/test_insert_rows.py` |
| 33 | 3 | `tests/exporters/test_mistyped_references.py` |
| 34 | 3 | `tests/playback/test_mistyped_playback.py`, `tests/incremental/test_mistyped_drip.py`, `tests/exporters/test_mistyped_references.py` |
| 35 | 3 | `tests/corrupters/test_history_orphans.py`, `tests/exporters/test_mistyped_references.py` |
| 37 | 2, 3 | `test_golden_output.py` (its run twice), `tests/exporters/test_mistyped_references.py` |
| 38 | 4, sprint end; nhs: the nightly | the kit's self-test and the real run |
| placement's value | 5 | `tests/corrupters/test_where_checks.py`, `test_selection.py` |

## Predicted moves

**F29, what a consumer reads.** From the planning probe (`spikes/plan-c/`): an emit in America/New_York, `seen` constant, `due` tracked, both 2024-07-05 12:00 UTC at creation. Run on main, and with the pin and the fold change patched in.

| Output | `seen` today -> then | `due` today -> then |
|---|---|---|
| base, source or dimensional table (CSV) | `2024-07-05 08:00:00.000000-04:00`, unchanged | the same, unchanged |
| a stream's `after` | `2024-07-05 12:00:00+00` -> `2024-07-05 08:00:00-04` | `2024-07-05 12:00:00+00` -> `2024-07-05 08:00:00-04` |
| the same stream with an `instant` election on another column | `... 08:00:00-04`, unchanged | `... 12:00:00+00` -> `... 08:00:00-04` |
| tier-1 events and snapshot, anchor given | `... 12:00:00+00` -> `... 08:00:00-04` | the same move |
| tier-1 with anchor None | `... 12:00:00+00`, unchanged | unchanged |
| the source event log's `changes` | `... 08:00:00-04`, unchanged | `... 12:00:00+00` -> `... 08:00:00-04` |
| a history fact's `value` | - | `... 12:00:00+00` (probed) -> `... 08:00:00-04` (the same function; not in the prototype) |

A winter instant shows `-05`. Published outputs that move: **none** (no table of the nine sidecars has a zoned column; their anchors are all UTC).

**security-logs' packaged corrupt** (by arithmetic from sprint B's measured counts; not run at planning):

| | Today | Then | Cause |
|---|---|---|---|
| defects | 53,025 | **57,409** | 4,384 `case_drift_reference`: 1% of the 438,455 subjects that resolve (438,499 decisions + 4,384 duplicates - 4,428 dangled); each of the 121 subject ids is 64 characters with a letter in it, so every draw lands |
| C17, C18 | 4,908 and 10,578 | **9,292 and 14,962** | each mistyped subject breaks both |
| every other `impact` and `contract_rules` count | - | unchanged | the operation sits after every one that draws; `schema_drift` draws nothing |
| orphan keys | - | one more per host drawn, at most 126 | one spelling per host |
| the bundle | - | `records__engine__decision`: 4,384 rows change `prop__subject` and `ref_index__subject`; `base.json`: the mark | |

**Goldens.** `fold_sql/spanning/row_state_events__engine__queue.sql` and `state_at__engine__queue.sql` move (the split's text; `prop__head` is the one tracked any-kind property in a golden). No `defects.json`, `run.jsonl` or `base.json` of the 145 corrupter goldens moves: a scan at planning found none that rewrites a
reference's history value. No playback, stream, recipe or clean-identity golden moves.
**The nightly.** Moves, with this PR as their cause: the packaged corrupted security-logs bundle and its exports (above); the every-operation bundles of nhs and security-logs and all their exports, in full (a thirteenth operation, two `where`, and later operations drawing from a shifted seed). Clean exports, streams, plays, manifests, notices and timings: none.
**Not moved here:** `docs/qa/merge-gate/` (configs, matrix, domain reading) still says 12/12 until a merge gate runs again.

## Agent rules (every agent prompt carries these)

- Run only the tests of the files you touched, plus pre-commit on them; never a whole suite, never `make check`. The phase gate alone runs it.
- Navigation is cclsp-first (`.claude/worker-protocol.md`); a hook blocks symbol-shaped grep over `.py`. A timeout at server start is indexing: retry.
- Never write a bare base-format version literal in `src` or `tests`; compare against `SUPPORTED_BASE_FORMAT_VERSION`.
- No sprint, phase, claim or decision references in `src` or `tests` comments and docstrings. Correct a docstring you make stale.
- Suites run shuffled; never `-p no:randomly`. Read pytest's own summary line and exit code. Single scripts under `timeout 300`.
- Synthetic fixtures only; real emits are the sprint end's two runs. Never `flock` the gate's lock files. Never edit the kit in `~/.claude/handoffs/s5-design/`.
- Stop your own gated run with plain `kill <pid>`, never `kill -9` and never by pattern. `rm` only a literal path or `"${VAR:?}"` set in the same command, never chained after another command. No git stash, push, tag, or merge but step 0's. Nothing is written in another repo.
- A mutant runs on a copy of `src` (`PYTHONPATH=<copy>/src`, the copy proven to be the one imported), where the reviewer suspects a weak test and for the one Phase 1 asks for.
- A phase review lists each file of the diff it read and cites each claim's deciding test by file and line; without that it is re-run.
- A golden that moves outside § Predicted moves is a defect: stop and report.
- Traps: a DuckDB cursor does not inherit its connection's zone (`query_batches` copies it). `table.set_column` and a bare fetch drop the Arrow field metadata that carries a `UUID`'s type (read through `carry_query`). `tests/test_declared_type_splices.py` refuses a `CAST(... AS {type})` outside
  `cast_to_declared_type`. `write_emit`'s default trunk has `slice_at` 0: state the branch, or every later change is past the tape's end.

## Sprint decisions

1. **A pin alone does not close F29.** A tracked property's events carry the producer's `history` text, which no session zone changes, while its snapshot prints the cell in the session's zone: pinning alone makes a tier-1 replay disagree with its own snapshot. Options: rewrite the text in each mode; in the shared fold.
   Chosen: the fold (`fold_property_exprs`), one function. The source event log reads that fold, so its `changes` move too; today one object there mixes `-04` and `+00`. *Ruled by control, 2026-12-15:* accepted, one rule in every mode. So the history fact's `value`, the one text place outside the fold, follows as well.
2. **Tier 1 takes the anchor it is given.** `open_playback` already has an `anchor` (the vault note says it has none). With None there is no zone to use and the session keeps UTC. *Lost:* reading the sidecar's `runtime` when the caller passed None (the caller asked for raw sim time).
3. **One open emit has one zone.** The pin is the connection's. Two heads with different anchors over one emit share the last pin, as shaped playback's heads do today. *Lost:* a zone per statement (every query surface would carry it, for a case nobody has). *Would change:* a caller that needs two.
4. **The slip rules live in `corrupters/orphan_slips.py`**, beside the engine, not in an operation: two operations use them.
5. **The working set remembers how an orphan was made** (`orphan_routes`). The doc lets a misspelling meet another misspelling's orphan but no sentinel or history value, and a dangle share its own sentinel but avoid the other two. *Lost:* reading the route off the id's prefix (a history value may be set to `__dangling__0`).
6. **A repeated target gives its least index and its least non-NULL presentation key,** as a deleted record's orphan key does. The doc does not say which copy's.
7. **The last resort keeps a cursor per kind.** It only moves up within an operation, because live indexes are fixed there and the held set only grows. Scanning from the greatest live index for every orphan is quadratic.
8. **The two-exchange round is ordered**: the first position in the seeded scan, then the second, both from the unit's start; it runs only for the units the first round left without a key.
9. **Eligibility is a boolean column in Arrow, not a Python set of live ids**: the doc's invariant 9 allows Python objects for drawn units only.
10. **A colonless value that names its cell's own record agrees with it.** Over one declared kind `o03` reads as that kind's o03 (the doc's Decision 23), so the tape's end sees no disagreement and sends no `r`; `validate` still fails C6 and the defect says so. The kit needs it as a named scope limit.
11. **A kind without a records table gets no orphan key.** The doc's rule is "total", but the reader refuses a bundle whose orphan key names such a kind. The value then renders as an unknown kind's does.
12. **security-logs' packaged corrupt gains the operation.** Its header says it injects every operation family, and control's named check reads the new classes there. `case`, not `typo`: nobody types a 64-character hash, but collectors disagree on its case. Placed before `schema_drift`, which draws nothing, so no other operation's draw
    moves. *Lost:* a `typo` at 1% (4,300 different orphans, no lesson); measured once at the sprint end instead. nhs, retail and ride-sharing-marketplace keep their configs: each teaches one story.
13. **The two `where` go into `tools/every_operation.py`,** which the kit and the merge gate both run, not into a kit-only config. `drop_events` and `freeze_series` take them because neither reads the other's rows.
14. **The kit ships as a patch on top of S7's.** Both edit `selftest.sh` and `selftest_emits.py`. If S7's is applied first, this one applies cleanly; if control takes them in the other order, it is rebuilt.
15. **Tests alone are part of Phase 3, not a phase.** Rendering tests without the history-value change would test the same modes twice.
16. **The placement condition reads `history.value` as `where` does.** Checking `'05'` against a `BIGINT` property and then comparing text would weigh nothing, silently: the fault this phase removes.
17. **Five phases.** The zone, the operation, the rendering, the published side and the placement check have different causes; the placement check is too small to stand alone and shares its files with the cleanup.

## What Doesn't Change

- The twelve operations' populations, draws, classes, locators and impacts. `defects.json` stays version 4.
- The rendering of references (`edge_render.py`, `translated_order.py`, the stream's key translation): an orphan with a key needs no new rule there. `init`.
- `corrupt`'s own zone: UTC, for a `where`, a sentinel and a retype (sprint B, decision 4).
- The check oracles and the nine contract rules, but for the `state__` helper.
- Clean output of every published world. The vendored contract. `docs/qa/merge-gate/`.

## Module Changes Summary

| File | Change |
|------|--------|
| `_sql.py` | `holds_zoned_instant` |
| `derivations/properties.py` | `history_value_text` in the fold; the split takes the sole kind |
| `derivations/{row_state_events,state_at,tape_end,truncated_tape}.py`, `dimensional/{fk,scd}.py` | the split's callers and docstrings |
| `dimensional/grains.py` | a history fact's `value` printed in the session's zone |
| `streaming/engine.py`, `playback/head.py`, `reader/emit.py` | the anchor's zone pinned whenever an anchor resolves |
| `config/models.py` | `MistypeReference`; `Correlated.value`'s docstring |
| `corrupters/orphan_slips.py`, `operations/mistype_reference.py`, `operations/_history_references.py` | new |
| `corrupters/state.py`, `engine.py`, `operations/{dangle_reference,insert_rows,mutate_cells}.py` | orphan routes; the index rule; history orphans |
| `corrupters/{validate,where_checks,selection}.py` | the new operation's columns; the placement value |
| `corrupters/manifest.py`, `defect_manifest.schema.json`, `reader/sidecar.py` | docstrings |
| `corrupters/impact/oracles_references.py`, `reader/conformance.py` | `state__` through its helper |
| `tools/every_operation.py`, `docs/examples/security-logs/corrupt.yaml`, the recipe, `docs/recipes/README.md` | the published side |

## Findings at planning

| Finding | Size | Proposed |
|---|---|---|
| A tracked zoned property prints two zones in one event-log entry, and its stream and tier-1 events print the producer's text | medium | Phase 1 (part of F29; ruled) |
| The vault note on F29 says tier-1 playback takes no anchor; it takes an optional one | small | corrected when the finding is closed |
| `placement: correlated` over `history.value` compares text where `where` compares the typed value | small | Phase 5 |
| The doc's "every orphan has a key" meets the reader's refusal of a key for a kind with no records table | small | decision 11; the fold corrects the doc |
| The kit has no check for `case_drift`, `whitespace_pad` and `format_dirt`: such a defect reads UNCLASSIFIED | small | Phase 4's patch, one line each |
| `docs/qa/merge-gate/` records 12/12 operations | small | will not fix here: the next merge-gate run rewrites it |

## Visible to authors and consumers

- Authors of a corrupt config: a thirteenth operation, `mistype_reference`, with `mutation` `typo`, `case` or `whitespace`. A `placement: correlated` value that is misspelt or cannot be held is refused at load with the closest declared value; none of ours is.
- Authors of a stream config: an element without an offset in a `where` on a zoned column reads in the anchor's zone.
- Readers of `defects.json` (loom, workshop, graders): three classes, `mistyped_reference`, `case_drift_reference`, `whitespace_pad_reference`, each with `orphan_key`; `orphan_key` also on a value defect whose history row stops resolving. Version 4 stays.
- Readers of a corrupted bundle's exports: a mistyped key is a plausible number, business key or id that joins nothing. A mutated reference history value shows its recorded key where it was NULL; one without a colon shows its text in a text column.
- Consumers of streams, tier-1 playback, the source event log and history facts: a zoned value prints in the anchor's zone (§ Predicted moves). No published world has one.
- security-logs students: 57,409 defects, 4,384 of them events whose host id was upper-cased. New recipe `mistyped-reference`.
- No `init` proposal, clean published export, manifest or notice changes.
