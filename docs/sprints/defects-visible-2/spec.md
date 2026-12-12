# Sprint: defects-visible-2 — orphan keys

## Purpose

Every id that `corrupt` orphans now carries the keys it had or stands for: `delete_rows`
keeps a deleted record's own `record_index` and `presentation_id`, and
`dangle_reference` mints a sentinel whose index and presentation key are absent by
construction. Those keys are written into the run's `forge_corruption` entry in
`base.json`, carried through chained runs, exposed by the reader as
`Sidecar.orphan_keys`, and named on each orphaning defect in `defects.json` version 3.

A grader holding `defects.json` knows, for every dangling or deleted reference, the exact
integer or presentation key a student should find in a foreign-key column. Sprint 3's
exports render those keys; this sprint makes them exist and keeps them consistent with
the `ref_index__` cells the corrupter already writes.

Design: `docs/architecture/pending/defects-visible-in-every-mode.md` ("the doc"),
§ Mechanism 1 (Orphan keys, The mint, Where they are recorded, Consistency guarantee,
Chained runs), § What `defects.json` promises a grader, § Interface Contracts › Reader
and corrupter, § Validation Rules, Decisions 3, 15, 21 and 22, Claim 7. The cut:
`docs/sprints/defects-visible-in-every-mode-cut.md` (sprint 2 of 5). Cite the doc; do
not copy its prose.

## Scope

**Capabilities touched:**
- corrupters: `delete_rows` and `dangle_reference` record orphan keys; the mint's
  absence domain (presentation column and this run's deleted presentation keys);
  the base-emit writer's `orphan_keys` member and its carry of earlier entries; the
  chained run's id universe and `record_index` high-water mark over earlier orphans;
  `defects.json` version 3 (`orphan_key`, schema regenerated)
- reader: `OrphanKey`, `CorruptionMark.orphan_keys`, `Sidecar.orphan_keys`, the
  malformed / conflicting marker refusal
- verification: the spanning presentation variant (one `BIGINT` and one `VARCHAR`
  `presentation_id` kind) that sprint 3 reads for Claims 5 and 6's presentation halves

**Not included:** every export-side rendering of an orphan key, the shared edge render,
the truncated presenter's order and `reference-unrenderable` (sprint 3); ties (sprint
4); tape's-end authority (sprint 5). No exporter output changes in this sprint.

## Breaking Changes

- `CorruptionMark` gains a required `orphan_keys` field. Every construction site
  (engine, four test modules) passes it in Phase 1.
- `Sidecar.forge_corruption` refuses (`SidecarStructureError`) a malformed or
  conflicting `orphan_keys` member, at every read: `corrupt` of such a source, and every
  export that reads the marker. An entry without the member still reads (Decision 21).
- `CorruptState.deleted_record_ids` is replaced by `deleted_records` (Phase 2); its
  three test readers migrate.
- Corrupted output: every corrupt run's `forge_corruption` entry carries `orphan_keys`
  (Phase 2), so every corrupter golden's `base.json` is regenerated; `defects.json`
  moves to version 3 with `orphan_key` on orphaning defects (Phase 3), so every golden
  `defects.json` is regenerated. A chained `insert_rows` gives phantoms indexes above an
  earlier orphan's (it could reuse it). A dangle's sentinel suffix changes only where
  the target kind's `presentation_id` column, or a record this run deleted, already
  holds the would-be mint (the doc § What Doesn't Change).

No config key, `init` proposal, export output or clean output changes. The spanning
fixture and the clean-identity goldens are untouched.

## Success Criteria

- [ ] Claim 7 holds in every part, each part decided by a synthetic-fixture test that
  kills a named mutant (table below); the evidence is in
  `docs/sprints/defects-visible-2/evidence.md`.
- [ ] `defects.json` is version 3; `defect_manifest.schema.json` is regenerated and its
  drift guard passes; `defect_id`, canonical order and `counts` are unchanged for every
  defect (every golden's `defects.json` diff is confined to the version and
  `orphan_key`, proven by a checker that itself kills a mutant).
- [ ] Every golden `base.json` diff is confined to the `orphan_keys` member of the
  run's `forge_corruption` entry (same checker).
- [ ] `write_spanning_presentation` passes C1–C20 and declares one `BIGINT` and one
  `VARCHAR` `presentation_id` kind; `tests/integration/test_clean_identity.py` and its
  goldens are unedited (`git diff 29123ea -- tests/integration` empty).
- [ ] `gate make check` green at every phase end and on the final committed tree; the published-world identity compare matches the sprint-1 baseline for all 22
  (world, config), every peak under 4 GiB with THP recorded.

## Operating rules for every phase (put these in every agent prompt)

- Read `~/.claude/handoffs/forge-control/RULES.md` § Safety, § Evidence and § Known
  traps.
- The orchestrator's phase-end gate is `state.yaml`'s `gates.tests`:
  `~/.claude/handoffs/control2/gate make check` (about 29 min) at every phase end
  (sprint decision 12). Each phase's **Gate** line names the narrower suites its
  implementer runs while working; their minutes go in the phase note (the sprint's
  whole area union measured 16.9 min on the baseline, so a working run of one or two
  directories goes through the plain gate).
- Area suites run shuffled: never `-p no:randomly`. Name the suites and their minutes in
  the phase note. A phase that adds or renames a test file also runs
  `uv run pytest tests/test_version_literal_hygiene.py`.
- Heavy runs (`make check`, multi-directory pytest over 3 min) go through
  `~/.claude/handoffs/control2/gate <command>`. Real-emit runs (only the sprint-end
  identity compare) use `~/.claude/handoffs/control2/gate --exclusive`, one at a time,
  with `cat /sys/kernel/mm/transparent_hugepage/enabled` recorded beside every peak.
  Emits come only from `~/.cache/forge-control/emits/4a284c048/`. Never `flock` the
  lock files.
- A background gate reports make's or pytest's own exit code; read pytest's summary
  line before any commit. Single scripts run under `timeout 300`.
- A mutant check edits a copy, or restores the file and proves it with `cmp`.
- Parallel agents get disjoint file lists. Kill by PID, never `pkill -f`. rm only a
  literal path or `"${VAR:?}"` set in the same command, never chained.
- Never a bare base-format version literal in a test or source file; compare with
  `SUPPORTED_BASE_FORMAT_VERSION`.
- Do not edit the probe's 47 failing tests (the cut lists them), the spanning fixture's
  existing functions, or anything under `tests/integration/`.
- **Golden regeneration.** `FORGE_REGENERATE_GOLDENS=1 uv run pytest
  tests/corrupters/test_golden_output.py` rewrites and fails; then a structural checker
  (a scratch script outside the repo, its path and output quoted in `evidence.md`)
  parses every changed golden's old and new JSON and fails on any difference outside
  the members the phase is allowed to change, and on any change to a case's
  `run.jsonl` (the corrupted data does not move in this sprint: no golden case's target
  holds a would-be mint, so every sentinel stays); the checker is first shown to fail
  on one hand-made out-of-scope change. Then the golden test passes without the
  variable.
- **Evidence file.** Each phase writes its claim → deciding test (file:line) → mutant →
  failing assertion rows, and its gate lines with minutes, to
  `docs/sprints/defects-visible-2/evidence.md` as it goes (one section per phase,
  rewritten, never only in a report).
- **Phase review.** The reviewer lists every file of the phase diff it read and, for
  each claim of the phase, cites the deciding test by file and line. An approval
  without both is re-run, not counted.
- **For-fold notes.** Each phase that changes what an author writes or a consumer reads
  writes `~/.claude/handoffs/s5-design/for-fold/sprint-2.md` (rewrite, one section per
  phase): the change, the rule, and the doc section it folds into
  (`docs/architecture/corrupters.md`, `docs/architecture/reader.md` or the reader
  section that documents `forge_corruption`, and the pending doc where a sprint
  decision below corrects it).

## Claims → deciding tests

| Claim (doc) | Part in this sprint | Phase | Deciding test |
|---|---|---|---|
| 7 | the reader parses `orphan_keys`, exposes the union as `Sidecar.orphan_keys`; an entry without the member records none; a marker recording one `(kind, record_id)` with two keys refuses (`SidecarStructureError`) | 1 | `tests/reader/test_forge_corruption.py` |
| 7 | a chained run keeps the earlier entry's `orphan_keys`, gives no phantom an earlier orphan's id, and mints phantom indexes above the orphan's index | 1 (hand-marked source), 2 (end to end) | `tests/corrupters/test_chained_orphans.py`; `tests/corrupters/test_orphan_keys.py` |
| 7 | each `ref_index__` cell naming an orphan equals the orphan's recorded `record_index`, after runs of every orphaning operation (and the operations that copy or null references) | 2 | `tests/corrupters/test_orphan_keys.py` |
| 7 | a deleted copy whose sibling survives records none; deleting every copy records one entry, least keys | 2 | `test_orphan_keys.py` |
| 6 (recording half) | a dangle records `-(n+1)`, and the minted presentation key under a `VARCHAR` (`__dangling__<n>`) and a `BIGINT` (`-(n+1)`) `presentation_id`; the absence domain moves *n* past a held mint | 2 | `test_orphan_keys.py` |
| 5 (recording half) | a deleted referenced record records its old `record_index` and `presentation_id` | 2 | `test_orphan_keys.py` |
| 7 | every `dangling_reference` and every orphaning records `deleted_row` carries the `orphan_key` its run's entry records, in `defects.json` version 3; no other defect carries one | 3 | `test_orphan_keys.py`; `tests/corrupters/test_manifest_models.py`; `tests/corrupters/test_manifest_build.py` |
| 1 (held) | clean output, notices and exit status unchanged | every phase | `tests/integration/test_clean_identity.py` (unedited), the published-world compare at sprint end |
| 22 | each test above kills a mutant restoring today's behaviour | 1–3 | `evidence.md` names each mutant and its failing assertion |

## Contracts

### Phase 1 — the reader's orphan keys and the chained-run carry

```python
# src/fabulexa_forge/_sql.py

def is_integer_type(sql_type: str) -> bool:
    """Whether `sql_type` is one of DuckDB's integer families (signed or
    unsigned; the existing `_INTEGER_TYPES`).

    Args:
        sql_type: A DuckDB type name as the sidecar declares it.

    Returns:
        True for TINYINT ... UHUGEINT, False for every other type.
    """


def is_signed_integer_type(sql_type: str) -> bool:
    """Whether `sql_type` is a signed DuckDB integer family (TINYINT, SMALLINT,
    INTEGER, BIGINT, HUGEINT): the types that can hold a dangle's negative
    presentation mint (sprint decision 5).

    Args:
        sql_type: A DuckDB type name as the sidecar declares it.

    Returns:
        True for the five signed families, False otherwise.
    """
```

```python
# src/fabulexa_forge/reader/sidecar.py  (exported from fabulexa_forge.reader)

@dataclass(frozen=True)
class OrphanKey:
    """The keys a corrupt run kept for one id it orphaned (the doc § Mechanism 1,
    Orphan keys).

    Attributes:
        kind: The target kind (`record_kind` of its records table).
        record_id: The orphaned id: a deleted record's id or a dangle sentinel.
        record_index: The deleted record's own index (least over removed
            copies), or the dangle's `-(n+1)`.
        presentation_id: The deleted record's own `presentation_id` (least
            non-NULL over removed copies), or the dangle's minted key; an int
            when the kind's `presentation_id` type is an integer type, else a
            str (verbatim for VARCHAR, DuckDB's `CAST(... AS VARCHAR)` text for
            any other scalar type; sprint decision 4); None when the kind
            carries no `presentation_id`, every removed copy's was NULL, or no
            key was minted.
    """

    kind: str
    record_id: str
    record_index: int
    presentation_id: str | int | None


@dataclass(frozen=True)
class CorruptionMark:
    code_version: str
    config_fingerprint: str
    orphan_keys: tuple[OrphanKey, ...] | None
    """The keys that run recorded, in the entry's list order. None when the
    entry carries no `orphan_keys` member (a run by a forge before this sprint,
    which recorded none: the doc's Decision 21); () when the run orphaned
    nothing. The distinction is kept so a chained run carries an older entry
    unchanged (sprint decision 2)."""


def _parse_forge_corruption(
    sidecar_raw: Mapping[str, object],
    presentation_types: Mapping[str, str | None],
) -> tuple[CorruptionMark, ...]:
    """Parse the forge_corruption member, `orphan_keys` included.

    Args:
        sidecar_raw: The whole parsed base.json mapping.
        presentation_types: Every records kind the sidecar declares, mapped to
            its records table's `presentation_id` column type, or None when the
            table carries no `presentation_id`.

    Returns:
        The marks in list order (oldest first); empty when the member is
        absent. An entry's members other than code_version, config_fingerprint
        and orphan_keys are ignored.

    Raises:
        SidecarStructureError: The member is not a list; an entry is not an
            object or lacks a string code_version / config_fingerprint; an
            entry's orphan_keys is present but not a list; an orphan key is not
            an object, carries a member other than kind, record_id,
            record_index and presentation_id (sprint decision 6), lacks kind /
            record_id (strings) or record_index (an int, never a bool), names a
            kind not in `presentation_types`, carries presentation_id for a kind
            whose type is None, or carries a presentation_id that is not an int
            (never a bool) for an integer type or not a str otherwise; or two
            orphan keys, in one entry or in two, record one (kind, record_id)
            with different keys (identical repeats are accepted; sprint
            decision 7). Each message names the entry index.
    """


class Sidecar:
    @property
    def forge_corruption(self) -> tuple[CorruptionMark, ...]:
        """(Unchanged contract, widened parse.) Parsed from `raw` on each
        access with `presentation_types` from the sidecar's records tables.

        Raises:
            SidecarStructureError: as `_parse_forge_corruption`.
        """

    @property
    def orphan_keys(self) -> Mapping[tuple[str, str], OrphanKey]:
        """Every orphan key the bundle's corrupt runs recorded, by
        (kind, record_id): the union over every forge_corruption entry's
        orphan_keys. Empty on an unmarked bundle, on a marked bundle whose runs
        orphaned nothing, and for entries without the member. Parsed on each
        access, as forge_corruption.

        Raises:
            SidecarStructureError: as `_parse_forge_corruption`.
        """
```

```python
# src/fabulexa_forge/corrupters/state.py

class CorruptState:
    def floor_record_index_marks(
        self, orphan_keys: Mapping[tuple[str, str], OrphanKey]
    ) -> None:
        """Raise each `records__<K>` table's record_index high-water mark to at
        least the largest record_index any given orphan of kind K recorded, so
        no phantom takes an earlier orphan's index (the doc § Chained runs).
        A kind with no captured mark (no records table, or no record_index
        column) is skipped. Never lowers a mark.

        Args:
            orphan_keys: The source sidecar's `orphan_keys`.
        """
```

```python
# src/fabulexa_forge/corrupters/engine.py  (behaviour)
# _materialize_state calls state.floor_record_index_marks(emit.sidecar.orphan_keys)
# once, before any operation. corrupt_emit's own mark is
# CorruptionMark(__version__, fingerprint, None) in this phase (Phase 2 passes the
# run's keys); the source marks are carried as parsed.

# src/fabulexa_forge/corrupters/operations/insert_rows.py  (behaviour)
# _taken_ids: K's id universe also holds every record_id that sidecar.orphan_keys
# records for kind K (an earlier run's orphan never becomes a phantom's id).

# src/fabulexa_forge/corrupters/base_writer.py  (behaviour)
# write_base_emit renders each mark as {code_version, config_fingerprint} plus
# "orphan_keys" when mark.orphan_keys is not None: a list, in tuple order, of
# {kind, record_id, record_index} plus "presentation_id" when not None. None ->
# the member is absent; () -> [].
```

### Phase 2 — corrupt runs record orphan keys

```python
# src/fabulexa_forge/corrupters/state.py

@dataclass
class CorruptState:
    deleted_records: dict[str, dict[str, OrphanKey]] = field(default_factory=dict)
    """Replaces deleted_record_ids. kind -> record_id -> the keys of the
    records rows this run's delete_rows removed under that id: record_index the
    least over the removed copies, presentation_id the least non-NULL in the
    column's type order (None when every removed copy's was NULL or the kind
    carries none), rendered per OrphanKey. Written only by delete_rows; read by
    insert_rows' id universe (its keys are the tombstones), the dangle mint's
    absence domain, and run_orphan_keys. Never written to an artifact
    directly."""
    minted_orphans: dict[tuple[str, str], OrphanKey] = field(default_factory=dict)
    """(kind, sentinel) -> the keys dangle_reference minted for it. One entry
    per kind and sentinel; a second dangle operation toward K arriving at the
    same n finds it present (the doc § The mint: one run's dangles toward K
    share one orphan key)."""

    def run_orphan_keys(self) -> tuple[OrphanKey, ...]:
        """This run's orphan keys, sorted by (kind, record_id): every minted
        sentinel, and every deleted (kind, record_id) that names no row of the
        final working `records__<K>` (a deleted copy whose sibling survives
        orphans nothing; the doc § Orphan keys, delete_rows row). Earlier runs'
        orphans are never included (sprint decision 8).

        Returns:
            One OrphanKey per distinct (kind, record_id).
        """
```

```python
# src/fabulexa_forge/corrupters/operations/dangle_reference.py

def _mint_orphan_key(state: "CorruptState", kind: str) -> OrphanKey:
    """The sentinel and keys a dangle toward `kind` writes in this operation
    (the doc § The mint, sprint decision 5).

    n is the smallest non-negative integer such that `__dangling__<n>` is absent
    from the working `records__<kind>` record_id column and, when the kind's
    records table carries `presentation_id` of type VARCHAR or of a signed
    integer type that can represent -(n+1) (TRY_CAST succeeds), its
    presentation mint (`__dangling__<n>`, or -(n+1)) is absent from the working
    presentation_id column and from every presentation_id in
    `state.deleted_records[kind]`. Replaces `_taken_sentinels` and
    `_smallest_absent_sentinel`.

    Args:
        state: The working set at the operation's start.
        kind: The target kind.

    Returns:
        OrphanKey(kind, "__dangling__<n>", -(n+1), the presentation mint or
        None). The caller writes the sentinel and its -(n+1) sibling as today
        and records the key in `state.minted_orphans`.
    """

# src/fabulexa_forge/corrupters/operations/delete_rows.py  (behaviour)
# _record_tombstones becomes the recording of each removed records row's keys
# into state.deleted_records (least record_index, least non-NULL
# presentation_id, merged across operations). Membership removals record nothing.

# src/fabulexa_forge/corrupters/operations/insert_rows.py  (behaviour)
# The tombstones are state.deleted_records[K]'s keys.

# src/fabulexa_forge/corrupters/engine.py  (behaviour)
# The run's mark is CorruptionMark(__version__, fingerprint, state.run_orphan_keys()),
# computed after the last operation and before the working connection closes.
```

```python
# tests/_support/spanning.py

def write_spanning_presentation(
    dest: Path,
    customer_start: int,
    courier_prefix: str,
    courier_width: int,
    courier_start: int,
) -> None:
    """The spanning fixture with presentation_id minted for two kinds:
    `customer` carries a BIGINT presentation_id from a `counter` key space
    (prefix "", width 0, start `customer_start`: k01 the start, k02 the next),
    and `courier` a VARCHAR presentation_id from a `counter` key space
    (prefix `courier_prefix`, width `courier_width`, start `courier_start`:
    r01 the start, r02 the next, rendered). The presentation_keys block
    declares both. Every other row, and the spanning fixture itself, is
    unchanged. Passes C1-C20.

    Sprint 3 reads it with (1001, "CR-", 2, 1). The absence-domain tests pass
    keys that make a record already hold a dangle's mint: customer_start -1
    puts -1 on k01; ("__dangling__", 1, 0) puts "__dangling__0" on r01. If a
    conformance check refuses a parameter choice, the test states the nearest
    conformant choice that still holds the mint, and why.

    Args:
        dest: An existing, empty directory.
        customer_start: The customer counter's start.
        courier_prefix: The courier counter's rendering prefix.
        courier_width: The courier counter's zero-pad width.
        courier_start: The courier counter's start.
    """
```

### Phase 3 — `defects.json` version 3

```python
# src/fabulexa_forge/corrupters/impact/drafts.py

@dataclass(frozen=True)
class DefectDraft:
    orphaned: tuple[str, str] | None = None
    """(kind, record_id) this defect may orphan: set by delete_rows on a
    records row (its kind and id) and by dangle_reference (the target kind and
    the sentinel); None for every other draft. An internal runtime field with a
    benign default, so the ten other operations and their tests construct
    drafts unchanged."""
```

```python
# src/fabulexa_forge/corrupters/manifest.py

DEFECT_MANIFEST_VERSION = 3


class OrphanKeyModel(StrictBaseModel):
    """A defect's orphan key, as defects.json carries it (frozen)."""

    kind: str
    record_id: str
    record_index: int
    presentation_id: str | int | None = None
    """Omitted from the written JSON when None."""


class DefectRecord(StrictBaseModel):
    orphan_key: OrphanKeyModel | None = None
    """Version 3. The keys this defect's id kept: set on every records
    deleted_row whose record_id names no row of the kind after the run and on
    every dangling_reference; None on every other defect (and omitted from the
    written JSON). Not part of defect_id, canonical order or counts. Inherited
    by ManifestDefect (sprint decision 9)."""
```

```python
# src/fabulexa_forge/corrupters/manifest_build.py  (behaviour)
# build_defect_manifest carries each record's orphan_key onto its ManifestDefect;
# defect_id, canonical_sort_key and counts read exactly the fields they read today.
# write_defect_manifest omits None members (orphan_key, presentation_id): the
# manifest's only optional members.

# src/fabulexa_forge/corrupters/engine.py  (behaviour)
# After the last operation: orphans = state.run_orphan_keys(); each resolved record
# whose draft's `orphaned` pair is in orphans gets that orphan_key (as
# OrphanKeyModel); every other record keeps None. The OperationOutcome defects and
# the manifest carry the same records. The run's mark is built from the same tuple.

# src/fabulexa_forge/corrupters/defect_manifest.schema.json
# Regenerated from DefectManifest.model_json_schema(by_alias=True).
```

## Phases

### Phase 1: The reader's orphan keys and the chained-run carry

**Delivers:** `OrphanKey`, `CorruptionMark.orphan_keys`, `Sidecar.orphan_keys`, the
parse with its malformed and conflict refusals; the writer renders and carries
`orphan_keys`; a chained run's id universe and high-water mark cover earlier orphans.
This run's own entry carries no member yet (Phase 2).
**Demo:** corrupts the spanning fixture with `delete_rows` of parcel `p03`
(unreferenced, history-less, index 2), then hand-adds that run's `orphan_keys`
(`{parcel, p03, 2}`) to the output `base.json`, as Phase 2 will write it; prints
`Sidecar.orphan_keys`; runs a chained `insert_rows` over every parcel and prints each
phantom's id and index (none `p03`, all above 2) and the output's `forge_corruption`
(the first entry carried unchanged); then shows the `SidecarStructureError` text for
two entries recording `p03` at 2 and at 5, and an entry without `orphan_keys` reading
as none.
**Contracts:** Phase 1 above.
**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/_sql.py` |
| Modify | `src/fabulexa_forge/reader/sidecar.py` |
| Modify | `src/fabulexa_forge/reader/__init__.py` |
| Modify | `src/fabulexa_forge/corrupters/state.py` |
| Modify | `src/fabulexa_forge/corrupters/engine.py` |
| Modify | `src/fabulexa_forge/corrupters/base_writer.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/insert_rows.py` |
| Modify | `tests/reader/test_forge_corruption.py` |
| Modify | `tests/corrupters/test_corruption_mark.py` |
| Modify | `tests/corrupters/test_base_writer.py` |
| Modify | `tests/corrupters/impact/_working.py` |
| Modify | `tests/test_sql.py` |
| Create | `tests/corrupters/test_chained_orphans.py` |
| Create | `docs/sprints/defects-visible-2/demos/phase_1_marker_orphan_keys.py` |

**Tests** (each names its mutant):
- `test_forge_corruption.py`: an entry's `orphan_keys` parses into
  `CorruptionMark.orphan_keys` (presentation int for a `BIGINT` kind, str for a
  `VARCHAR` kind, absent → None) and `Sidecar.orphan_keys` is the union over two
  entries keyed by `(kind, record_id)` (mutants: the member ignored, as today; the
  union keeps the last entry only); an entry without the member reads `None` and an
  empty union, `[]` reads `()` (mutant: absent refused); one `(kind, record_id)` with
  two `record_index` values across two entries, and within one entry, refuses at both
  `forge_corruption` and `orphan_keys` (mutant: last-wins dict); an identical repeat
  reads; each malformed shape in the contract's Raises refuses with the entry index in
  the message (parametrized; mutants: the bool check, the kind check, the
  presentation-type check, the unknown-member check, each dropped in turn);
  `corrupt_emit` over a conflicting source refuses before writing `out_dir`.
- `test_base_writer.py` / `test_corruption_mark.py`: the writer renders `orphan_keys`
  with `presentation_id` omitted when None, `()` as `[]`, None as no member (mutant: the
  writer's two-field rebuild, as today); a chained corrupt over a source whose entry
  carries `orphan_keys` writes that entry unchanged first, and over a source whose
  entry has no member keeps it absent; existing mark tests migrate to the new field
  with intent kept.
- `test_chained_orphans.py`: a chained `insert_rows` over every parcel of a source
  whose marker records parcel `p03` at index 2 (after a real `delete_rows`) mints every
  phantom index above 2 (mutant: `floor_record_index_marks` a no-op; today's phantom
  takes 2); a source whose marker records an orphan id that is an adjacent
  transposition of a surviving donor's id never yields that id over seeds where
  today's code picks it (mutant: `_taken_ids` ignores `orphan_keys`).
- `tests/test_sql.py`: `is_integer_type` and `is_signed_integer_type` over every
  integer family, `VARCHAR`, `DOUBLE` and `UUID` (mutant: an unsigned family counted
  as signed).
- Existing: everything under the gate below.

**Gate:** while working, `uv run pytest tests/reader tests/corrupters
tests/test_sql.py` shuffled, through the plain gate; at phase end
`~/.claude/handoffs/control2/gate make check` (about 29 min; the reader's sidecar is a
shared surface); `tests/test_version_literal_hygiene.py`.

### Phase 2: Corrupt runs record orphan keys

**Delivers:** `delete_rows` and `dangle_reference` record orphan keys; the mint's
absence domain and presentation mint; every corrupt run writes its entry's
`orphan_keys` (an empty list when it orphans nothing); the spanning presentation
variant; every corrupter golden `base.json` regenerated.
**Demo:** corrupts `write_spanning_presentation(…, 1001, "CR-", 2, 1)` with `delete_rows` of
customer `k02` and courier `r02` (both referenced), `dangle_reference` on
`order.customer` and `order.courier` and on the `waiters` member id, and
`duplicate_rows` then `delete_rows` of one `order` copy; prints the run's
`orphan_keys` and, for each orphan, every `ref_index__` cell that names it beside the
recorded index; then the same dangle on a variant whose courier already holds the
would-be mint, showing *n* move to 1.
**Contracts:** Phase 2 above.
**Steps:** `source → author (1 group, 2 files)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/corrupters/state.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/delete_rows.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/dangle_reference.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/insert_rows.py` |
| Modify | `src/fabulexa_forge/corrupters/engine.py` |
| Modify | `tests/_support/spanning.py` |
| Modify | `tests/corrupters/test_engine.py` |
| Modify | `tests/corrupters/operations/test_delete_rows.py` |
| Modify | `tests/corrupters/operations/test_insert_rows.py` |
| Modify | `tests/corrupters/golden/*/base.json` (regenerated, every case) |
| Modify | `tests/reader/test_fixtures.py` |
| Create | `tests/corrupters/test_orphan_keys.py` |
| Create | `docs/sprints/defects-visible-2/demos/phase_2_recorded_orphans.py` |

**Tests** (each names its mutant):
- Source step: the three `deleted_record_ids` readers migrate to `deleted_records`
  with intent kept; the goldens regenerate under the checker (allowed change: the
  run's entry gains `orphan_keys`; every case that deletes a records row or dangles
  shows a non-empty list, every other case `[]`).
- `test_fixtures.py`: the presentation variant passes C1–C20 and its
  `presentation_keys` block declares `customer` (`BIGINT`) and `courier` (`VARCHAR`).
- `test_orphan_keys.py`, on the spanning fixture and the presentation variant:
  - a deleted referenced `order` records its own index; a deleted `customer` and
    `courier` record their int and str `presentation_id` (mutant: the first copy's
    keys instead of the least, on a conflicting duplicate);
  - `duplicate_rows` then `delete_rows` of one copy records nothing; deleting both
    copies, in two operations, records one entry with the least keys (mutants:
    recording at delete time without the end-of-run survival check; per-operation
    keys without the merge);
  - a dangle records `-1` and, on the variant, `-1` for the `BIGINT` kind and
    `__dangling__0` for the `VARCHAR` kind; on the plain spanning fixture no
    `presentation_id`; two dangle operations toward one kind share one entry (mutant:
    no presentation mint);
  - the absence domain: a variant whose `customer` holds `-1` and one whose `courier`
    holds `__dangling__0` move *n* to 1 for both the id and the key; a run that
    deletes the record holding the would-be mint before dangling also moves *n*
    (mutants: today's record_id-only rule; the column-only rule);
  - the consistency guarantee: after runs of `delete_rows`, `dangle_reference`
    (fixed, any-kind, member id), `duplicate_rows`, `insert_rows`, `null_cells` and
    `mispoint_reference` over the variant, under several seeds, every non-NULL
    reference id that names no row of its kind is in the run's `orphan_keys`, and its
    `ref_index__` cell equals the recorded `record_index`; every recorded id names no
    row (mutant: the dangle records `-(n+2)`);
  - the chained run end to end: `delete_rows` of parcel `p03`, then a chained
    `insert_rows`: the output carries run 1's entry unchanged, no phantom is `p03`,
    every phantom index is above 2;
  - a run that orphans nothing writes `orphan_keys: []` (mutant: None).
- Existing: everything under the gate below; the clean-identity goldens unedited.

**Gate:** while working, `uv run pytest tests/corrupters tests/reader tests/recipes
tests/qa` shuffled, through the plain gate; at phase end
`~/.claude/handoffs/control2/gate make check` (about 29 min);
`tests/test_version_literal_hygiene.py`.

### Phase 3: `defects.json` version 3

**Delivers:** `orphan_key` on every `dangling_reference` and every orphaning records
`deleted_row`; manifest version 3; schema regenerated; every golden `defects.json`
regenerated.
**Demo:** the Phase 2 corruption of the variant; prints `defect_manifest_version`, each
`dangling_reference` and `deleted_row` defect's `orphan_key` beside the run's
`base.json` entry, the deleted duplicate copy's defect without one, and the schema's
`orphan_key` property.
**Contracts:** Phase 3 above.
**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/corrupters/impact/drafts.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/delete_rows.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/dangle_reference.py` |
| Modify | `src/fabulexa_forge/corrupters/engine.py` |
| Modify | `src/fabulexa_forge/corrupters/manifest.py` |
| Modify | `src/fabulexa_forge/corrupters/manifest_build.py` |
| Modify | `src/fabulexa_forge/corrupters/defect_manifest.schema.json` |
| Modify | `tests/corrupters/golden/*/defects.json` (regenerated, every case) |
| Modify | `tests/corrupters/test_manifest_models.py` |
| Modify | `tests/corrupters/test_manifest_build.py` |
| Modify | `tests/corrupters/test_orphan_keys.py` |
| Create | `docs/sprints/defects-visible-2/demos/phase_3_manifest_v3.py` |

**Tests** (each names its mutant):
- `test_manifest_models.py`: `DEFECT_MANIFEST_VERSION` is 3; an `OrphanKeyModel`
  round-trips with and without `presentation_id`; a written manifest omits
  `orphan_key` on a defect without one and reads it back as None (mutant: dumping
  without omitting None, so `"orphan_key": null` appears); the schema drift guard
  passes on the regenerated schema, which names `orphan_key` and does not require it.
- `test_manifest_build.py`: two records equal but for `orphan_key` get the same
  `defect_id`, order and counts (mutant: `orphan_key` in the id payload).
- `test_orphan_keys.py` (extended): every `dangling_reference` defect's `orphan_key`
  equals the run's entry for its sentinel; every records `deleted_row` whose id is
  gone carries its entry; the deleted copy with a surviving sibling, every membership
  `deleted_row` and every other class carry none (mutants: attaching at operation time,
  before the survival check; attaching to every `deleted_row`).
- Goldens regenerate under the checker (allowed change: `defect_manifest_version`
  2 → 3, `orphan_key` added to `dangling_reference` and records `deleted_row` defects;
  every `defect_id` unchanged).
- Existing: everything under the gate below.

**Gate:** while working, `uv run pytest tests/corrupters tests/recipes tests/qa`
shuffled, through the plain gate; at phase end
`~/.claude/handoffs/control2/gate make check` (about 29 min; the manifest schema is a
shared surface); `tests/test_version_literal_hygiene.py`.

### Sprint end

`~/.claude/handoffs/control2/gate make check` on the final committed tree; the kit's
compare, `REPO=/home/leo/projects/worktrees/defects-visible-2
~/.claude/handoffs/s5-design/clean-identity/run_all.sh compare` (each invocation
`gate --exclusive`), every (world, config) matching the baseline, peaks and THP
recorded; `evidence.md` complete; the for-fold note complete; the delivery check maps
each claim above to its test or lists a gap.

## Sprint decisions

1. **Three phases, split where each depends on the one before.** The reader and the
   writer's carry come first (the recording needs `OrphanKey` and a mark that can hold
   it), then the recording, then the manifest that names the recording. Every phase
   ends on `make check` (decision 12). Lost: recording
   and manifest in one phase (one golden regeneration and one `make check` (about 30 min) less, but a
   source change over nine files with two golden sets in one review); one phase (too
   large for one reviewer pass). Would change the call: a manifest that can be built
   without the run's orphan set.
2. **`CorruptionMark.orphan_keys` is `None` for an entry without the member, `()` for
   an empty list, and the writer renders `None` as no member.** A chained run then
   carries an older entry exactly as it was written. Lost: reading an absent member as
   `()` (the carried entry would gain `orphan_keys: []`, stating that the older run
   recorded and orphaned nothing, which it never said); copying raw entries verbatim
   (a second, unvalidated path for the same member). Would change the call: a ruling
   that old entries be upgraded on carry.
3. **Orphan keys are computed at the run's end from what the operations kept.**
   `delete_rows` keeps every removed records row's keys; `dangle_reference` keeps its
   minted key; at the end a deleted id that still names a row (a surviving copy) is
   dropped. This is the doc's "names no row of K after the run" literally: a copy
   deleted in one operation and its sibling in a later one orphan the id, with the
   least keys over both. Lost: recording at delete time (it records a duplicate's copy
   whose sibling survives, or misses the later sibling); an end-of-run anti-join over
   the data (it cannot know a deleted row's old keys).
4. **`presentation_id` in JSON: an integer for an integer type, a string otherwise
   (verbatim for `VARCHAR`, DuckDB's `CAST(… AS VARCHAR)` text for any other scalar
   type).** A grader comparing an integer foreign key with the defect's key compares two
   numbers, and a `UUID` or `DATE` key round-trips through its text form, the form a
   student sees in a CSV. Lost: native JSON for every type (impossible for `UUID`,
   `DATE`, `DECIMAL`); text for every type (an integer key would read as a string,
   teaching that the key is something other than the column's value).
5. **DISAGREEMENT (wording): the presentation mint covers `VARCHAR` and *signed*
   integer types, and only a `-(n+1)` the type can hold.** The doc says "an integer
   type"; an unsigned type cannot hold a negative value, so the doc's mint would be a
   cast error there. A dangle toward a kind whose `presentation_id` is unsigned records
   no presentation key, and the doc's fourth `reference-unrenderable` case reads
   "neither a `VARCHAR` nor a signed integer type". Lost: minting a large positive
   value for unsigned types (not absent by construction: a real key can equal it, the
   collision the mint exists to prevent). The doc's reason for the rule, absence by
   construction, is kept. Would change the call: a contract bound on
   `presentation_id`'s type. Pending-doc fix recorded in the for-fold note.
6. **Orphan-key objects parse strictly; entries stay lenient.** An entry's unknown
   members are still ignored (the marker's forward compatibility, as today); an orphan
   key with a member other than its four refuses. A misspelt `presentaton_id` would
   otherwise drop the key silently, and sprint 3 would render NULL with a notice: the
   hand edit the refusal exists to catch. Lost: lenient objects.
7. **An identical repeat of one `(kind, record_id)` reads; only different keys
   refuse.** The union is a set; the doc refuses conflicts, and a repeated identical
   key is not one. Lost: refusing every repeat (a hand-copied entry is harmless).
8. **Earlier orphans are read from the sidecar, never re-recorded.** `_taken_ids` reads
   `sidecar.orphan_keys`, and `_materialize_state` raises the high-water marks once.
   Lost: seeding this run's `deleted_records` with earlier orphans (they would be
   copied into this run's `orphan_keys`, claiming this run orphaned them, and the
   mint's absence domain would widen beyond the doc's Decision 22).
9. **`orphan_key` lives on `DefectRecord`, is attached by the engine after the last
   operation from the draft's `orphaned` pair, and is omitted from the JSON when
   None.** The doc's contract shows it on `ManifestDefect`, which inherits it. Lost:
   computing it in `build_defect_manifest` (a dangle's sentinel is not in its locator,
   which names the referencing row); `"orphan_key": null` on every defect (the doc says
   absent; an absent member keeps every non-orphaning defect's JSON as in version 2).
   `DefectDraft.orphaned` carries a default because it is an internal runtime field
   set by two of twelve operations (the create-sprint "shrink at source" rule); no
   config or manifest field gains a default the author must supply.
10. **The presentation variant gives `customer` the `BIGINT` key and `courier` the
   `VARCHAR` key.** `customer` is what a member field (`waiters`), a tracked any-kind
   reference (`queue.head`), an any-kind constant (`decision.subject`) and
   `order.customer` name: the translated sites where a non-`VARCHAR` column can show an
   orphan only through its recorded key, which sprint 3 must test. `courier` is named
   by `order.courier` and `queue.courier`, cell sites where a `VARCHAR` key shows the
   minted text. Lost: `courier` integer (its only member field, `engine__pairing`'s
   `partner`, has zero rows, so no integer member-id site would exist). The variant
   takes its key-space start and prefix as parameters so the absence-domain tests can
   make a record hold the would-be mint without editing the database.
11. **Golden regenerations are accepted only through a structural checker.** 145
   corrupter cases change in Phases 2 and 3; reading 290 one-line JSON diffs by eye
   proves nothing. The checker compares old and new parsed JSON and fails on any change
   outside the phase's allowed members, and is shown to fail on one planted
   out-of-scope change first. Lost: committing the regeneration on the golden test's
   pass alone (it passes by construction after regeneration).
12. **Gates: `make check` at every phase end, nothing else.** The sprint's area
   union (every suite that corrupts or reads a marker: reader, corrupters, recipes,
   QA, integration, support, the corrupted-bundle tests of every mode,
   `tests/exporters/test_base_relations.py` per sprint 1's lesson) measured 16.9 min
   on the baseline (3841 passed, 14 skipped), and `make check` (about 29 min) contains
   it. Phases 1 and 3 must run `make check` (shared surfaces), so the union there would
   be 17 redundant minutes each. Lost: the union on every phase plus `make check` on
   1 and 3 (about 109 min of gates, against 87); the union on Phase 2 alone (12 min
   cheaper there, but it needs a per-phase gate override the orchestrator does not
   read, and RULES' tiering is met: no phase gates on less than its areas).

## What Doesn't Change

- Every exporter, derivation, playback and incremental module: no edit. Nothing reads
  `Sidecar.orphan_keys` yet except `insert_rows`' id universe and the engine.
- The spanning fixture's existing functions and `tests/integration/` (the
  clean-identity goldens are never edited).
- What every operation selects, rewrites and declares as impact; `defect_id`, canonical
  order, `counts`; the twelve operations other than `delete_rows`, `dangle_reference`
  and `insert_rows`.
- The sentinel id form `__dangling__<n>` and its `ref_index__` sibling `-(n+1)`; one
  run's dangles toward a kind still share one sentinel (the doc's Decision 22: no
  chained-run mint rule).
- `contract/`, the config grammar, `init` proposals, the CLI surface.
- The probe's 47 failing tests (the cut's table).

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/_sql.py` | `is_integer_type`, `is_signed_integer_type` (P1) |
| `src/fabulexa_forge/reader/sidecar.py` | `OrphanKey`; `CorruptionMark.orphan_keys`; strict `orphan_keys` parse with the conflict refusal; `Sidecar.orphan_keys` (P1) |
| `src/fabulexa_forge/reader/__init__.py` | Export `OrphanKey` (P1) |
| `src/fabulexa_forge/corrupters/state.py` | `floor_record_index_marks` (P1); `deleted_records` replaces `deleted_record_ids`, `minted_orphans`, `run_orphan_keys` (P2) |
| `src/fabulexa_forge/corrupters/engine.py` | Floor the marks at materialize; own mark with `None` (P1), with the run's keys (P2); attach `orphan_key` (P3) |
| `src/fabulexa_forge/corrupters/base_writer.py` | Render and carry `orphan_keys` (P1) |
| `src/fabulexa_forge/corrupters/operations/insert_rows.py` | Id universe over earlier orphans (P1) and `deleted_records` (P2) |
| `src/fabulexa_forge/corrupters/operations/delete_rows.py` | Record removed rows' keys (P2); draft `orphaned` (P3) |
| `src/fabulexa_forge/corrupters/operations/dangle_reference.py` | `_mint_orphan_key` with the absence domain and presentation mint (P2); draft `orphaned` (P3) |
| `src/fabulexa_forge/corrupters/impact/drafts.py` | `DefectDraft.orphaned` (P3) |
| `src/fabulexa_forge/corrupters/manifest.py` | Version 3, `OrphanKeyModel`, `DefectRecord.orphan_key` (P3) |
| `src/fabulexa_forge/corrupters/manifest_build.py` | Carry `orphan_key`; omit None members on write (P3) |
| `src/fabulexa_forge/corrupters/defect_manifest.schema.json` | Regenerated (P3) |
| `tests/_support/spanning.py` | `write_spanning_presentation` (P2) |
| `tests/reader/test_forge_corruption.py` | Parse, union, refusals (P1) |
| `tests/reader/test_fixtures.py` | The presentation variant's conformance (P2) |
| `tests/test_sql.py` | The two integer-type predicates (P1) |
| `tests/corrupters/test_corruption_mark.py`, `test_base_writer.py`, `impact/_working.py` | New mark field; render and carry (P1) |
| `tests/corrupters/test_chained_orphans.py` | Chained id universe and high-water mark (P1) |
| `tests/corrupters/test_engine.py`, `operations/test_delete_rows.py`, `operations/test_insert_rows.py` | `deleted_records` migration (P2) |
| `tests/corrupters/test_orphan_keys.py` | Recording, mint, consistency, chained end to end (P2); manifest attachment (P3) |
| `tests/corrupters/test_manifest_models.py`, `test_manifest_build.py` | Version 3, omission, id independence (P3) |
| `tests/corrupters/golden/*/base.json`, `*/defects.json` | Regenerated under the checker (P2, P3) |
| `docs/sprints/defects-visible-2/demos/phase_{1..3}_*.py` | One demo per phase |
