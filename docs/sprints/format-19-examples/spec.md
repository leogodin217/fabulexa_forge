# Sprint: format-19-examples

Sprint 2 of the base format 15 -> 19 re-vendor (plan section 3; scope
`~/.claude/handoffs/fv-scope/SCOPE.md`, accepted by control: decisions D5-D7, § 7 rebuild
plan, § 8 sprint split). Parent `revendor-19` at 41582d6 (the contract at the supported
format and sprint 1 `format-19-reader`, accepted 2026-12-11). Sprint 1 left every forge
surface reading the new format on synthetic fixture emits; no real emit has met it. This
sprint rebuilds the named worlds at composite tag `base-format-19-freeze` (4a284c048),
rewrites the curated examples the data moved, and runs the merge-gate matrix clean.
The branch merges to main after this sprint (control).

## Purpose

Bring every published example back onto real data. An author opening
`docs/examples/<world>/` finds configs, headers and READMEs that state the rebuilt emit's
facts and run clean on it under 4 GiB. A student of the nhs warehouse sees bed occupancy
as the engine models it (a stay with a real end, a ward never over its beds) and, for the
first time, real waits for a bed or a consultant. A student of the saas-billing warehouse
finds complex_queries' twelve names rebuilt from the one `company` type, with
`cancelled` where the extract said `churned`. A reader of the sprint report sees the
format's new surfaces (gated capacity, multi-column shared queues, `rate_per` origins)
exercised on real emits once.

## Scope

**Capabilities touched:**
- QA tooling (new): `tools/qa/emit_facts.py` (an emit's facts page through forge's
  reader) and `tools/qa/readme_sql.py` (a README's SQL blocks run on an export, with
  `-- expect: no rows` assertions and `table.column` name checks), each with a synthetic
  test suite and killed mutants (decisions 2, 3).
- Real emits: the seven named worlds plus saas and shipping, built once each from the
  freeze worktree; validated; profiled.
- Example configs: nhs rewritten around ward capacity holders and the queues (D5,
  decisions 4-6); saas-billing's warehouse rebuilt from `company` (D6, decision 7);
  ride-sharing, ride-sharing-marketplace, retail, security-logs and parent-child
  re-pinned (decision 8). READMEs, overlays, `expected-empty.yaml`, `labels.yaml`,
  `custom_tier.csv` and mixer presets follow their configs.
- Example guard: `tests/recipes/test_example_configs.py`'s calendar-span pins move to the
  rebuilt emits.
- Merge-gate report: `docs/qa/merge-gate/` replaced by the run at 4a284c048, with a new
  domain reading.
- Docs: `docs/PROCESS.md` and the export-config skill (the two tools);
  `docs/CAPABILITIES.md` and `docs/architecture/corrupters.md` (the nhs corrupt figure);
  `docs/architecture/README.md` § Status (the dataset row sprint 1 left saying packs are
  published).

**Not included:**
- Any `src/` change, unless the findings rule (phase 4) makes a mechanical one. The
  shipped dataset catalog stays empty; no pack is built or published (control § 6
  ruling; plan § 7).
- Committed configs for shipping or saas (D7: evidence only).
- Recipes (`docs/recipes/`, fixture-built, untouched by the data move).
- Wiring `readme_sql.py` into the merge-gate matrix (decision 3).
- Re-measuring the format-15 playback, incremental and streaming figures in the
  architecture docs (decision 12).
- The open findings SCOPE § 5 lists (plan § 4).

## Breaking Changes

No grammar, behaviour or CLI change. Consumer-visible example changes (each in the
plan report's "Visible to authors and consumers"):
- nhs `fact_ward_stay`: re-sourced from the ward capacity holders; key
  `[ward_id, join_index]`; `assigned_at` kept, `left_at` added; `event_id` gone (the
  ward-assignment decision carries no binding at the tag, so no row of the stay names
  it). A stay joins its spell's `ward_assignment` milestone on `patient_id` and
  `assigned_at = occurred_at` (decision 4).
- nhs gains `dim_specialty_queue` and `fact_specialty_queue_wait` (dimensional),
  `ward_stays`, `specialty_queue_waits` (source; `specialty_queues` joins source) and a
  `ward_stays` topic (stream) (decisions 5, 6).
- nhs README overlay: the "Beds are a label, not a limit" trap and its over-100 %
  occupancy lesson are gone; the occupancy recipe reads `left_at`.
- saas-billing: every table re-sourced from `company`; `account_id` and `company_id`
  both carry the company's `CMP-` id (no `ACC-` id exists); `churned` reads `cancelled`;
  the seat lifecycle gains `offboarding`; `dim_user` gains `seat_number`;
  `custom_tier.csv` is re-derived on the rebuilt emit under `CMP-` keys (decision 7).
- ride-sharing: `rider_assigned` gone from filters and docs; trips gain the `rider`
  parent link as an fk and `rider_trip_number`. ride-sharing-marketplace: `lapsed`
  gone; the rider's `zone` and the driver's `base_zone` are links (fks). parent-child:
  timestamps render from the emit's runtime anchor, no `--base-date` (decision 8).
- Every example header and README count re-pinned to 4a284c048.

## Success Criteria

1. The nine emits (nhs, parent-child, retail, ride-sharing, ride-sharing-marketplace,
   saas-billing, security-logs, saas, shipping) exist under
   `~/.cache/forge-control/emits/4a284c048/<world>/bundle/`, each built once under
   `gate --exclusive` with a README.txt (commit, command, wall, composite peak, THP, emit
   id), each passing composite's `check_base_conformance.py` and `fabulexa-forge
   validate` (exit 0), each at the supported version with one branch whose `forked_at`
   is null.
2. `tools/qa/emit_facts.py` and `tools/qa/readme_sql.py` exist with the contracts below;
   `tests/qa/test_emit_facts.py` and `tests/qa/test_readme_sql.py` pass on synthetic
   inputs; each named mutant (phase 1) is killed by an assertion, recorded in the phase
   commit message. Neither tool met real data before its tests passed.
3. A facts page per emit is committed under `docs/sprints/format-19-examples/facts/`,
   and `facts/break-list.md` records every row of the pre-rewrite matrix that was not
   clean, with its cause.
4. nhs: `fact_ward_stay` is membership grain over `ward.capacity__holders`, keyed
   `[ward_id, join_index]`, with `assigned_at` and `left_at`; on the real export the
   overlay's `-- expect: no rows` blocks return nothing: no ward over its
   `total_beds` at any instant, no stay without its `ward_assignment` milestone, no
   milestone without its stay. `dim_specialty_queue` and `fact_specialty_queue_wait`
   carry the 11 queues and the waits. No nhs file names `spell_ward` bindings or the
   beds trap.
5. saas-billing: the twelve complex_queries names, `custom_tier`, `fact_seat_lifecycle_interval`,
   `fact_account_engagement` and `dim_date` are the config's tables; no saas-billing file
   names `company_hub`, `churned`, `churn_flag` or an `ACC-` id; `custom_tier.csv`'s
   keys are `CMP-` ids of the rebuilt emit; no two tables are one-to-one copies.
6. No file under `docs/examples/` names `rider_assigned`, a marketplace `lapsed`, the
   `5f64ab82` emit, or a `--base-date` need for parent-child. ride-sharing's trip fact
   carries the rider fk; the marketplace's rider and driver dims carry the zone links.
7. Every curated export (dimensional, source, base) of the seven worlds passes the five
   QA gates; every README and overlay SQL block runs on its export (`readme_sql.py`
   exit 0), recorded per world in the phase commit message.
8. The merge-gate matrix over the seven worlds at 4a284c048 exits 0: every row clean,
   every run and gate peak under 4 GiB at the default thread cap with the THP setting
   recorded; it is committed under `docs/qa/merge-gate/` with one domain-reading entry
   per profile.
9. The shipping and saas evidence run (D7) exits with each row's cause recorded; its
   page shows shipping's gated type with a populated `prop__capacity__open` history,
   an `engine__queue` with two `shared__` columns, and saas's `rate_per` origin and
   link; every peak under 4 GiB.
10. `tests/recipes`, `tests/qa` and `tests/test_version_literal_hygiene.py` pass at
    every phase; the sprint-end `~/.claude/handoffs/control2/gate make check` passes on
    the final committed tree.

## Contracts

Two repo-side QA tools. Neither is shipped in the wheel; neither changes `src/`.

### `tools/qa/emit_facts.py` (imports forge's reader only, as `tools/merge_gate.py` does)

```python
@dataclass(frozen=True)
class BranchFacts:
    """One `branches[]` entry: name, parent (None on the trunk), forked_at (None on the
    trunk), slice_at."""

@dataclass(frozen=True)
class TypeFacts:
    """One declared record type: its tracked columns (temporal class `tracked`, schema
    order), its capacity form (`units`, `booking` or None), whether it is gated (its
    capacity declares `open_when`), its queue's `shared_by` tuple (None when it has no
    queue or no sharing), and its origins as (origin id, form, link column or None)."""

@dataclass(frozen=True)
class EmitFacts:
    """Everything the page prints: the emit's base format version, its branches, the
    runtime anchor's start (None when the emit has none), every table with its category
    and row-census rows in sidecar order, the types, and the membership tables with rows."""

def collect_emit_facts(emit_dir: Path) -> EmitFacts:
    """
    Read one emit's facts through `fabulexa_forge.reader.open_emit` and the sidecar view
    it returns. Reads the sidecar only (row census included); never opens `run.duckdb`
    with its own connection.

    Args:
        emit_dir: A directory holding `base.json` and `run.duckdb`.

    Returns:
        The emit's facts, tables and types in sidecar order.

    Raises:
        ReaderError: The emit cannot be opened (missing file, refused version, sidecar
            invalid); propagated from the reader unchanged.
    """

def render_emit_facts(facts: EmitFacts, title: str) -> str:
    """
    Render the facts as one Markdown page: identity (version, branches with parent,
    forked_at and slice_at, runtime start), a table census (name, category, rows) with
    the empty tables listed apart, then one section per type (tracked columns, capacity
    form, gated, shared_by, origins with form and link), then the membership tables
    with rows. Deterministic: the same facts give the same bytes.

    Args:
        facts: The collected facts.
        title: The page's H1 text.

    Returns:
        The page, ending in a newline.
    """

def main(argv: list[str]) -> int:
    """
    `emit_facts.py <emit_dir> --title T --out PAGE.md`. Writes the page.

    Returns:
        0 when the page is written; 2 on a usage error; 3 when the emit cannot be opened
        (the reader's message on stderr). Not a data verdict: the page states facts.
    """
```

### `tools/qa/readme_sql.py` (DATA-ONLY: duckdb, stdlib and its sibling `qa_sql`; never imports `fabulexa_forge`, like `profile.py`)

```python
@dataclass(frozen=True)
class SqlBlock:
    """One fenced ```sql block of a README: its 1-based ordinal, the README line its
    fence opens on, its text, and whether its first non-blank line is exactly
    `-- expect: no rows`."""

@dataclass(frozen=True)
class ReadmeFinding:
    """One failure: the README path, the line, and a one-line cause (`error: <duckdb
    message>`, `expected no rows, got <n>: <first row>`, or `unknown column <t>.<c>`)."""

def extract_sql_blocks(markdown: str) -> list[SqlBlock]:
    """
    Every fenced block whose info string is exactly `sql`, in document order. Other
    fences (```yaml, ```bash, a bare ```) are ignored.

    Args:
        markdown: The README's text.

    Returns:
        The blocks; [] when there are none.
    """

def check_readme(dataset: Path, readme: Path) -> list[ReadmeFinding]:
    """
    Run every SQL block of `readme` on `dataset`, opened read-only, one fresh cursor per
    block with its time zone set to UTC on the cursor. A block that raises is a finding;
    a `-- expect: no rows` block that returns any row is a finding. Then every
    backticked `a.b` token of the README's prose (outside fences) whose `a` names a
    table of the dataset must name a column of that table; a token whose `a` is not a
    table of the dataset is not checked (prose may name sidecar columns).

    Args:
        dataset: An exported DuckDB file.
        readme: A Markdown file (a world README, an overlay, or the companion README an
            export wrote).

    Returns:
        The findings in README order; [] when the README is clean.

    Raises:
        duckdb.Error: The dataset cannot be opened read-only.
        OSError: The README cannot be read.
    """

def main(argv: list[str]) -> int:
    """
    `readme_sql.py --dataset X.duckdb --readme FILE.md [--readme FILE.md ...]`. Prints
    each finding as `<readme>:<line>: <cause>` and a summary line (blocks run, blocks
    with an expectation, tokens checked).

    Returns:
        0 when every README is clean; 1 when any finding exists; 2 on a usage error;
        3 when the dataset or a README cannot be read (NOT a data defect).
    """
```

## Facts the work is written on

Predicted at planning from composite's world goldens at the tag
(`~/projects/worktrees/composite-freeze/tests/goldens/worlds/*.json`, read only;
pre-publish counts, a guide only) against the 5f64ab82 emits' row census, and from the
nhs and saas-billing scenarios at the tag. Phase 1's facts pages replace every number
here; every config header quotes the facts pages or a query on the rebuilt emit, never
this table.

| world | what moved (5f64ab82 -> tag golden) |
|---|---|
| nhs | patients 15,313 -> 15,481; **new `membership__ward__capacity__holders` 2,864**; `engine__queue` 6 -> 11; `membership__engine__queue__waiters` 0 -> 52; decision bindings 23,974 -> 21,342; consultant holders 12,865 -> 12,979; decisions 118,764 -> 119,968 |
| saas-billing | **`records__company_hub` gone**; users 9,749 -> 10,132; credits 406 -> 370; decisions 474,354 -> 425,794; company `roles__bound` 939 -> 370 |
| ride-sharing | trips 1,407 -> 1,454; decisions 2,814 -> 1,454 (`rider_assigned` gone); trip `roles__bound` 4,221 -> 2,908; driver holders 1,407 -> 1,454; waiters 840 -> 914 |
| ride-sharing-marketplace | riders 2,369 -> 2,421; drivers 2,162 -> 2,073; pairings 6,233 -> 6,520; `lapsed` gone; still no decisions or memberships |
| retail | customers 11,400 -> 11,447; decisions 122,886 -> 123,565 |
| security-logs | table rows unchanged; `history` -518 |
| parent-child | rows unchanged; gains a `runtime` block (sim 0 = Mon 2026-01-05 00:00 UTC) |
| saas (D7) | `company_hub` gone; users 10,167; one `engine__stream` row (`rate_per:user_arrivals`) |
| shipping (D7) | `records__employment` is the gated server (93) with `membership__employment__capacity__holders` 4,982; `engine__queue` 6 with `prop__shared__skill` and `prop__shared__facility`; waiters 2,833; orders 2,514 |

**nhs beds (scenario at the tag).** `ward` is a unit-capacity type: a bed is a unit, each
ward's `capacity` equals its `total_beds` (10 wards, 75 beds). The inpatient spell's
`awaiting_bed` state seizes one bed on the least-occupied ward of the patient's specialty
(`bind_role: spell_ward`, priority from `comorbidity_count`); when every such ward is full
the patient waits on the specialty's shared priority queue. `take_bed` routes at once to
`ward_assignment`, whose entry records the `ward_assignment` decision with no binding.
The bed is held to discharge or death, with no transfer: one holder interval per spell
that got a bed. The consultants of a specialty share a queue the same way, so the 11
queues are one per consultant specialty and one per ward specialty. The format-15
consultant holders' columns (the ward's will match): `record_id`, `joined_sim_time`,
`left_sim_time`, `join_index`, `member__subject__kind`, `member__subject__id`,
`elem__claim`, `elem__priority`, `elem__on_preempted_rule`, `elem__slots_held`,
`elem__granted_at`. Waiters carry `elem__acquired_delay` (BIGINT ns) at this format.

**saas-billing at the tag.** `company` (`CMP-`) carries the commercial terms, address,
plan, add-ons and `engagement_score` `company_hub` used to carry; no `ACC-` prefix exists.
`user.company` is a link; users arrive `rate_per:user_arrivals` (per-company numbering).
The company lifecycle ends in `cancelled`; the seat lifecycle gains `offboarding`
(entered when the company is cancelled; the user's `status` stays active through it).

**What complex_queries reads** (`~/projects/fabulexa_complex_queries`, read only):
`fact_ward_stay.event_id`, `.ward_id`, `.assigned_at`, joined to `fact_admitted_care` on
`event_id`, and `dim_ward.total_beds`; on saas-billing, all twelve names, `account_id`
(258 uses), `company_id` (77) and the value `churned` (24). Control tells complex_queries
of the changes; this sprint does not edit that repo.

**Format-15 peaks** (`docs/qa/merge-gate/matrix.tsv`, THP `madvise`): highest per world
nhs 2.17 GiB (corrupt-every-op), saas-billing 3.17 (corrupt-every-op), retail 2.19,
security-logs 2.83, ride-sharing-marketplace 0.83, ride-sharing 0.23, parent-child 0.17.
The whole matrix ran about 640 s of measured steps.

## Phases

### Phase 1: The checks, then the emits

**Delivers:** the two QA tools with their synthetic suites and killed mutants; the nine
emits built, conformance-checked, validated and profiled; the curated configs run
unedited on the rebuilt seven, giving the break list phases 2 and 3 work from.
**Demo:** `phase_1_emits_and_checks.py`, which needs no emit: runs `collect_emit_facts`
on the three `tests/_support/capacity_origin_worlds.py` worlds and asserts the gated
`server` is gated and `desk` is not, the `trip` origin is `rate_per` with link `rider`,
and the shared queue's `shared_by` is `("zone", "skill")`; runs `check_readme` on a tiny
dataset it builds (one clean README, one whose `-- expect: no rows` block returns a row,
one naming an unknown column) and asserts the three outcomes; then asserts the nine
committed facts pages exist, each naming the supported version and a null `forked_at`,
and that `facts/break-list.md` exists. Prints a one-line summary per world.
**Contracts:** `emit_facts.py`, `readme_sql.py` (above).
**Steps:** `source (the two tools, their tests, the mutants, PROCESS.md and the skill, the demo) → source (the builds, validate, facts pages, the pre-rewrite matrix, the break list)`.

**Files:**
| Action | File |
|--------|------|
| Create | `tools/qa/emit_facts.py` |
| Create | `tools/qa/readme_sql.py` |
| Create | `tests/qa/test_emit_facts.py` |
| Create | `tests/qa/test_readme_sql.py` |
| Modify | `docs/PROCESS.md` (§ Adopting a contract version bump: the two tools in the example-rewrite bullets) |
| Modify | `.claude/skills/export-config/SKILL.md` (§ Publishing an example: `readme_sql.py`) |
| Create | `docs/sprints/format-19-examples/facts/<world>.md` (nine, written by `emit_facts.py`) |
| Create | `docs/sprints/format-19-examples/facts/break-list.md` |
| Create | `docs/sprints/format-19-examples/demos/phase_1_emits_and_checks.py` |

**Tests (`tests/qa/test_emit_facts.py`)**, on builder emits only:
- The gated world: `server` reports `gated` true, capacity form `units`, tracked columns
  including `prop__capacity__open`; `desk` reports `gated` false.
- The `rate_per` world: `trip`'s origin reads form `rate_per`, link `prop__rider`.
- The shared-queue world: `nurse` and `doctor` report `shared_by` `("zone", "skill")`;
  `membership__engine__queue__waiters` is listed with 2 rows.
- A trunk emit: one branch, `parent` None, `forked_at` None; a non-root branch emit
  (sprint 1's fixture) reports its `forked_at`.
- An emit whose census has an empty table lists it under the empty tables.
- `render_emit_facts` is byte-identical across two calls; `main` writes the page and
  exits 0; a missing `base.json` exits 3; no argument exits 2.
- Mutants, each killed by one of the tests above and recorded in the commit message:
  gated read as always false; `forked_at` read from `slice_at`; the origin link dropped.

**Tests (`tests/qa/test_readme_sql.py`)**, on DuckDB datasets built in the test:
- `extract_sql_blocks` returns only ```sql fences, in order, with their opening line;
  a ```yaml and a bare fence are ignored; the expectation flag is set only by an exact
  first line `-- expect: no rows`.
- A clean README (a query and an expectation block that returns nothing): no findings,
  exit 0.
- A block with a syntax error: one finding naming its line, exit 1.
- An expectation block that returns two rows: one finding with the count and first row.
- A prose token `fact_x.missing_col` on an existing table: one finding; a token
  `records__x.prop__y` whose table is not in the dataset: no finding.
- A query on a TIMESTAMPTZ column renders in UTC regardless of the process zone (the
  cursor's zone is set).
- An unreadable dataset exits 3; no `--readme` exits 2.
- Mutants, each killed: the expectation ignored; a failing block skipped instead of
  reported; token check applied to fenced text.

**Step 2, the real runs** (each once, in this order, under
`~/.claude/handoffs/control2/gate --exclusive`; the status file names each long run and
its expected end before it starts):
1. `cd ~/projects/worktrees/composite-freeze && uv sync --locked` (creates only the
   gitignored `.venv`); `mkdir -p ~/.cache/forge-control/emits/4a284c048`.
2. Per world, one process each, serially, in the order nhs, parent-child, retail,
   ride-sharing, ride-sharing-marketplace, saas-billing, security-logs, saas, shipping:
   from the freeze worktree,
   `~/.claude/handoffs/control2/gate --exclusive /usr/bin/time -v tools/regen_example_bundles.sh <world> --jobs 1 --copy-published ~/.cache/forge-control/emits/4a284c048`,
   then `~/.claude/handoffs/control2/gate --exclusive uv run python tools/check_base_conformance.py ~/.cache/forge-control/emits/4a284c048/<world>/bundle`.
   Write each emit's README.txt (as the 5f64ab82 ones: commit, command, wall, composite
   peak RSS, THP, emit id, trunk only). Expected: about 4-5 min and 1-2 GB per world
   (nhs took 4:24 at 1.06 GB at format 15); 40-60 min in all.
3. Per world, from the sprint worktree: `~/.claude/handoffs/control2/gate --exclusive
   /usr/bin/time -v uv run fabulexa-forge validate <emit>` (exit 0; expected under 0.7
   GiB), then `uv run python tools/qa/emit_facts.py <emit> --title <world> --out
   docs/sprints/format-19-examples/facts/<world>.md` under the same wrap.
4. Copy each named world's `bundle/` into the worktree's gitignored
   `docs/examples/<world>/bundle/` (saas and shipping are not copied there: decision 10).
5. The pre-rewrite matrix, once: `uv run python tools/merge_gate.py --work
   ~/.cache/forge-control/f19s2/pre-work --report ~/.cache/forge-control/f19s2/pre-report
   --wrap "$HOME/.claude/handoffs/control2/gate --exclusive"` (expected 15-30 min; peaks
   near the format-15 ones). Not committed. `facts/break-list.md` lists each row that is
   not clean with its cause, grouped by world, and marks each cause **data moved**
   (phases 2-3 fix it in the config) or **forge** (the findings rule of phase 4 applies
   now: a forge defect is diagnosed before phase 2 starts).

**Stop rule.** A build, conformance check or `validate` that fails stops the phase:
diagnose (a composite emit fact goes to control as a composite ask; a forge reader
defect follows the findings rule) before anything else runs on that emit.

**Gate (phase 1):** `uv run pytest tests/qa tests/test_version_literal_hygiene.py`
(shuffled; about 5 min) plus pre-commit; the real runs' own exits are their evidence,
recorded in the commit message (per world: build wall and peak, conformance and
validate exits, validate peak with THP).

### Phase 2: nhs and saas-billing

**Delivers:** nhs's six configs, overlay and `expected-empty.yaml` rewritten around the
ward holders and the queues (D5; decisions 4-6); saas-billing's warehouse, overlay,
`expected-empty.yaml` and `custom_tier.csv` rebuilt from `company` (D6; decision 7). Each
export gated, peaked and README-checked once.
**Demo:** `phase_2_nhs_and_saas_billing.py`, which needs no emit:
- loads every nhs and saas-billing config through its loader;
- asserts nhs `fact_ward_stay`'s source is `{grain: membership, kind: ward, property:
  capacity__holders}`, its key `[ward_id, join_index]`, its columns include
  `assigned_at` and `left_at` and not `event_id`; `dim_specialty_queue` and
  `fact_specialty_queue_wait` exist (the latter's source `engine__queue` `waiters`);
  source has `ward_stays`, `specialty_queues`, `specialty_queue_waits`; the stream has a
  `ward_stays` topic;
- asserts no nhs file contains `spell_ward` as a binding filter or "label, not a limit";
- asserts saas-billing's tables are exactly the twelve names, `custom_tier`,
  `fact_seat_lifecycle_interval`, `fact_account_engagement`, `dim_date`; no saas-billing
  file contains `company_hub`, `churned`, `churn_flag` or `ACC-`; every
  `custom_tier.csv` account key starts `CMP-`;
- the bed lessons' twin: builds a small DuckDB dataset with the export's shapes
  (`dim_ward` with `total_beds`, `fact_ward_stay` with `ward_id`, `patient_id`,
  `assigned_at`, `left_at`, `fact_admitted_care` with `patient_id`, `milestone`,
  `occurred_at`), runs `check_readme` with the committed `README-overlay.md` on the
  clean dataset (no findings from the bed blocks), then on two mutants (a third
  concurrent stay on a two-bed ward; a stay with no `ward_assignment` milestone at its
  instant) and asserts each mutant yields a finding from the matching block.
**Contracts:** none new.
**Steps:** `source (nhs: the bed-lesson twin in the demo first, then fact_ward_stay and
its correspondence check, then the rest of nhs) → source (saas-billing)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `docs/examples/nhs/dimensional.yaml` |
| Modify | `docs/examples/nhs/source.yaml` |
| Modify | `docs/examples/nhs/base.yaml` |
| Modify | `docs/examples/nhs/stream.yaml` |
| Modify | `docs/examples/nhs/corrupt.yaml` |
| Modify | `docs/examples/nhs/expected-empty.yaml` |
| Modify | `docs/examples/nhs/README-overlay.md` |
| Modify | `docs/examples/nhs/demo.yaml` (the mixer preset: only if the stream's topic set needs it) |
| Modify | `docs/examples/saas-billing/dimensional.yaml` |
| Modify | `docs/examples/saas-billing/README-overlay.md` |
| Modify | `docs/examples/saas-billing/expected-empty.yaml` |
| Modify | `docs/examples/saas-billing/custom_tier.csv` |
| Modify | `.claude/skills/export-config/SKILL.md`, `.claude/skills/corrupt-config/SKILL.md` (only where wrong or silent) |
| Create | `docs/sprints/format-19-examples/demos/phase_2_nhs_and_saas_billing.py` |

**nhs, in this order.**
1. The demo's bed twin and the overlay's three bed blocks (occupancy against
   `total_beds`, stay-to-milestone, milestone-to-stay), with the demo green on the
   synthetic dataset.
2. `fact_ward_stay` (decision 4) in `dimensional.yaml`, one development export, then
   `readme_sql.py` with the overlay on it. **If any bed block returns rows, stop the
   phase and report to control** (D5's premise fails: the holders do not cover the
   admitted spells one-to-one). Do not work around it.
3. The queues (decision 5): `dim_specialty_queue` over `engine__queue` (queue key,
   `serves`, the shared specialty, discipline) and `fact_specialty_queue_wait`
   (membership grain over `engine__queue` `waiters`: queue fk, `join_index`, patient fk,
   enqueued and left instants, priority, `acquired_delay`, the latter as an elapsed
   interval if the mode renders one on an element column, else the BIGINT nanoseconds
   with the unit in its description). The header says what the waits teach: who waited
   for a bed or a consultant, how long, in which winters.
4. The rest of `dimensional.yaml`: every count re-queried; the complex_queries name table
   updated in place (fact_ward_stay "kept, re-sourced": the holders, `left_at` added,
   `event_id` gone and why; the two new tables listed as new); the decision log's
   engine-queue and bindings lines rewritten; the provenance line names 4a284c048.
5. `source.yaml` (decision 6): `ward_stays` (ward holders), `specialty_queues`
   (`engine__queue`), `specialty_queue_waits` (waiters); the `capacity__queue` reference
   now resolves, so the "ships no table here" comments and their workaround go;
   `stream.yaml` gains the `ward_stays` membership topic and drops its
   `capacity__queue` ignore if the source now ships the queue; `base.yaml` re-pinned
   (`specialty_queues` now 11 rows, consultant and ward queues; the ward's capacity
   columns); `corrupt.yaml` re-sized on the rebuilt emit; `expected-empty.yaml`
   (waiters no longer empty).
6. `README-overlay.md`: the "Beds are a label, not a limit" trap deleted; the occupancy
   recipe rewritten on `left_at` (no stitched discharge); a short "Waiting for a bed or a
   consultant" lesson on `fact_specialty_queue_wait`; counts re-pinned. No sprint, phase,
   decision or ruling numbers.

**saas-billing** (decision 7): every table re-sourced from `company` and `user` under
the same names; `dim_account` the company's commercial view (type 1), `dim_account_terms`
the company's four tracked terms (SCD-2), `fact_account_engagement` the company's
`engagement_score`, `dim_company` the status history (SCD-2, `cancelled`),
`dim_user.account_id` through the `company` link, `dim_user.seat_number` from
`origin_number`, `fact_seat_lifecycle_interval` with `offboarding`; NAME MAPPING and
CURATION DECISIONS rewritten on the rebuilt emit; `custom_tier.csv` re-derived (the four
largest enterprise companies by summed usage `volume`, effective dates on their
renewal-review dates, a cancelled company's ladder ending on its cancellation date),
with the derivation stated in the header; the overlay's churn wording becomes
cancellation; `expected-empty.yaml` re-pinned.

**Tests:** none new (the guard and the demo cover these files).

**Gate (phase 2):**
1. `uv run pytest tests/recipes tests/qa/test_readme_sql.py tests/test_version_literal_hygiene.py`
   (shuffled; about 2 min) plus pre-commit.
2. Real-emit evidence, each once, under `~/.claude/handoffs/control2/gate --exclusive
   /usr/bin/time -v timeout 600 ...`, THP recorded: nhs dimensional, source, base to
   DuckDB and stream to a directory; saas-billing dimensional. Each export through
   `tools/qa/run_gates.sh --dataset <out> --config <cfg> --bundle <emit>
   --expected-empty <world>/expected-empty.yaml` (5/5) and `readme_sql.py` with its
   overlay (exit 0); nhs `corrupt` (exit 0, `defects.json` read against the intent).
   Expected peaks: nhs dimensional about 0.4 GiB, source 1.3, base 0.7, stream 1.1,
   corrupt 1.7; saas-billing dimensional 1.2. Recorded in the commit message.

### Phase 3: The other worlds re-pinned

**Delivers:** ride-sharing, ride-sharing-marketplace, retail, security-logs and
parent-child configs, READMEs and data files re-pinned to the rebuilt emits, with the
lessons the data changed (decision 8); the guard's span pins moved.
**Demo:** `phase_3_repins.py`, which needs no emit: loads every config of the five
worlds; asserts no file of theirs contains `rider_assigned`, `5f64ab82`, or (in the
marketplace) the state `lapsed`; ride-sharing's trip fact has an fk on the `rider`
link; the marketplace's rider and driver dims have zone fks over the links;
parent-child's files no longer tell the reader to pass `--base-date`;
`CALENDAR_SPANS` names 4a284c048; every README token check passes against each world's
declared output names (config-level twin of `readme_sql`'s token rule).
**Contracts:** none.
**Steps:** `source (ride-sharing, ride-sharing-marketplace) → source (retail,
security-logs, parent-child, the guard pins)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `docs/examples/ride-sharing/README.md` |
| Modify | `docs/examples/ride-sharing/base.yaml` |
| Modify | `docs/examples/ride-sharing/demo.yaml` |
| Modify | `docs/examples/ride-sharing/dimensional.yaml` |
| Modify | `docs/examples/ride-sharing/expected-empty.yaml` |
| Modify | `docs/examples/ride-sharing/source.yaml` |
| Modify | `docs/examples/ride-sharing/stream.yaml` |
| Modify | `docs/examples/ride-sharing-marketplace/README.md` |
| Modify | `docs/examples/ride-sharing-marketplace/base.yaml` |
| Modify | `docs/examples/ride-sharing-marketplace/corrupt.yaml` |
| Modify | `docs/examples/ride-sharing-marketplace/demo.yaml` |
| Modify | `docs/examples/ride-sharing-marketplace/dimensional.yaml` |
| Modify | `docs/examples/ride-sharing-marketplace/expected-empty.yaml` |
| Modify | `docs/examples/ride-sharing-marketplace/source.yaml` |
| Modify | `docs/examples/ride-sharing-marketplace/stream.yaml` |
| Modify | `docs/examples/retail/README.md` |
| Modify | `docs/examples/retail/base.yaml` |
| Modify | `docs/examples/retail/corrupt.yaml` |
| Modify | `docs/examples/retail/demo.yaml` |
| Modify | `docs/examples/retail/dimensional.yaml` |
| Modify | `docs/examples/retail/expected-empty.yaml` |
| Modify | `docs/examples/retail/source.yaml` |
| Modify | `docs/examples/retail/stream.yaml` |
| Modify | `docs/examples/security-logs/README.md` |
| Modify | `docs/examples/security-logs/README-evaluate.md` |
| Modify | `docs/examples/security-logs/README-hunt.md` |
| Modify | `docs/examples/security-logs/base.yaml` |
| Modify | `docs/examples/security-logs/corrupt.yaml` |
| Modify | `docs/examples/security-logs/dimensional.yaml` |
| Modify | `docs/examples/security-logs/expected-empty.yaml` |
| Modify | `docs/examples/security-logs/labels.yaml` |
| Modify | `docs/examples/security-logs/source.yaml` |
| Modify | `docs/examples/security-logs/stream.yaml` |
| Modify | `docs/examples/parent-child/base.yaml` |
| Modify | `docs/examples/parent-child/expected-empty.yaml` |
| Modify | `tests/recipes/test_example_configs.py` (`CALENDAR_SPANS` and the R5 docstring line) |
| Create | `docs/sprints/format-19-examples/demos/phase_3_repins.py` |

(A file in these rows is edited only where the rebuilt emit moved something it states;
the phase commit message lists any listed file left unchanged and why.)

Per world: every header count re-queried on the rebuilt emit (facts page or a query on
`run.duckdb` read-only); the provenance line names 4a284c048.
- **ride-sharing:** `rider_assigned` leaves every decision filter, description and count;
  the trip fact gains the rider fk over the `rider` link and `rider_trip_number`
  (`origin_number`, per-rider numbering) in dimensional, source and stream where trips
  ship; the waits (914) and holders re-pinned.
- **ride-sharing-marketplace:** `lapsed` leaves the rider-journey descriptions and the
  loyalty lesson (re-read from the rebuilt ATLAS.md: what ends a rider now); `dim_rider`
  and `dim_driver` (and source's `riders`, `drivers`) carry the zone links as fks; the
  zone market's share and pull properties read from the atlas and shipped where the
  surge lesson needs them; counts re-pinned.
- **retail, security-logs:** counts re-pinned; security-logs' `labels.yaml` tokens
  re-queried on the rebuilt `base.json`.
- **parent-child:** the `--base-date` notes go; the header says timestamps render from
  the runtime anchor (2026-01-05).
- **The guard:** `CALENDAR_SPANS` re-checked against each facts page's runtime start and
  slice; values change only where the emit moved; the comment names 4a284c048.

**Tests:** existing; `test_example_configs.py`'s pin change is the only test edit.

**Gate (phase 3):**
1. `uv run pytest tests/recipes tests/test_version_literal_hygiene.py` (shuffled; about
   2 min) plus pre-commit.
2. Real-emit evidence, each once, as phase 2: dimensional, source, base of ride-sharing,
   the marketplace, retail and security-logs; parent-child base; each through
   `run_gates.sh` (5/5) and `readme_sql.py` with the world's README(s) on the export the
   README describes; the marketplace's and retail's `corrupt` (exit 0). Expected peaks
   under 1.1 GiB (format-15: highest security-logs base 0.99), corrupt under 3 GiB
   (security-logs 2.83 at format 15 is phase 4's). Recorded in the commit message.

### Phase 4: The merge gate, the shipping and saas evidence, the docs

**Delivers:** the merge-gate matrix on the seven worlds at 4a284c048, committed with a
domain reading; the D7 evidence run on shipping and saas; the docs the sprint changed.
**Demo:** `phase_4_matrix.py`: reads the committed `docs/qa/merge-gate/matrix.tsv`;
asserts the seven worlds, each with its rows (validate, dimensional, source, base,
stream, corrupt where curated, corrupt-every-op, corrupted-source), every exit 0, every
run and gate peak under 4 GiB with a THP cell, every counted gate PASS, security-logs'
label cells PASS, a profile per export and stream and a domain-reading entry per
profile; reads `docs/sprints/format-19-examples/evidence/shipping-saas.md` and asserts
it records a gated type with `prop__capacity__open`, two `shared__` columns and a
`rate_per` origin, with peaks under 4 GiB. Prints the matrix summary.
**Contracts:** none.
**Steps:** `source (the D7 run, then the matrix run, then the report commit) → source
(the domain reading and the docs)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `docs/qa/merge-gate/matrix.md` (written by the runner) |
| Modify | `docs/qa/merge-gate/matrix.tsv` (written by the runner) |
| Modify | `docs/qa/merge-gate/domain-reading.md` |
| Create | `docs/sprints/format-19-examples/evidence/shipping-saas.md` |
| Modify | `docs/CAPABILITIES.md` (the nhs corrupt figure, § Corrupters) |
| Modify | `docs/architecture/corrupters.md` (the nhs corrupt figure) |
| Modify | `docs/architecture/README.md` (§ Status: the dataset-distribution row) |
| Create | `docs/sprints/format-19-examples/demos/phase_4_matrix.py` |

(`docs/qa/merge-gate/profiles/` and `configs/` are rewritten by the runner: `git rm -r
docs/qa/merge-gate/profiles docs/qa/merge-gate/configs` before the run, typed literally,
so no 5f64ab82 page survives. An `expected-empty.yaml` changes only under the findings
rule.)

**The D7 run** (once, before the matrix): a scratch examples root
`~/.cache/forge-control/f19s2/d7-examples/` holding `shipping/` and `saas/`, each with a
copy of its `bundle/` and a bare `base.yaml` (`mode: base`, nothing else). Then
`uv run python tools/merge_gate.py --examples ~/.cache/forge-control/f19s2/d7-examples
--work ~/.cache/forge-control/f19s2/d7-work --report ~/.cache/forge-control/f19s2/d7-report
--wrap "$HOME/.claude/handoffs/control2/gate --exclusive"` (validate, the unedited `init`
proposal in dimensional, source and stream, the bare base, corrupt-every-op,
corrupted-source; expected 5-10 min; shipping under 1.5 GiB, saas near saas-billing's
3.2 GiB corrupt-every-op). `evidence/shipping-saas.md` copies the report's table and
cites the two facts pages for the gated type, `prop__capacity__open`'s history rows,
the two `shared__` columns, the waiters' `elem__acquired_delay` and saas's `rate_per`
origin. A row that is not clean is recorded with its cause, not fixed in a committed
config (there is none); a forge defect follows the findings rule. Nothing from this run
is committed outside the sprint folder.

**The matrix** (once): `uv run python tools/merge_gate.py --work
~/.cache/forge-control/f19s2/merge-work --report docs/qa/merge-gate --wrap
"$HOME/.claude/handoffs/control2/gate --exclusive"` in the background (expected 20-40
min; the status file names it and its expected end). Commit the report with the run's
summary in the message.

**Findings rule** (both runs, and phase 1's pre-rewrite matrix for forge causes):
- A table empty because of a world fact (the census counts 0 rows in what it reads)
  gets an `expected-empty.yaml` entry whose reason quotes the census; never an entry to
  quiet a gate.
- A forge defect with a mechanical fix: a synthetic test that fails first, the fix, its
  area suite (or the full `gate make check` if the fix touches the reader, the fixture
  builder, `exporters/_shared` or the fold builders), then `--only` re-runs of the
  affected rows under the same wrap; the report is the re-run's. Name the fix and the
  re-run in the commit message.
- Anything else (a design change, a composite emit fact, an `init` proposal defect that
  needs a decision): stop that row, record it in the report's not-clean list with its
  cause, and bring it to control.

**The domain reading** (fresh context): `domain-reading.md` rewritten for 4a284c048 in
the format-15 page's four headings per profile (names, populations, flags, empty
tables), read against the world's ATLAS.md, facts page, config header and
`expected-empty.yaml`. The nhs entries state the occupancy and correspondence results;
the saas-billing entries state that no two tables are one-to-one copies.

**The docs:** the nhs corrupt figure in `CAPABILITIES.md` § Corrupters and
`corrupters.md` re-pinned from the matrix's nhs `corrupt` row (defects declared, seconds,
peak, THP, emit 4a284c048); `README.md` § Status's dataset row says no pack is published
for the supported format (the catalog's `empty_reason`) instead of naming three packs.

**Tests:** existing suites only, unless the findings rule adds one (then its area suite
joins the gate).

**Gate (phase 4):** `uv run pytest tests/qa tests/recipes/test_example_configs.py
tests/test_version_literal_hygiene.py` (shuffled; about 5 min) plus pre-commit; the
matrix's own exit (0) is the phase's evidence.

### Sprint end

The full `~/.claude/handoffs/control2/gate make check` runs once, on the final committed
tree (about 27 min). Then control's Kafka rig (`make kafka-up`, `gate make kafka-it`,
`make kafka-down`). For TRIAL.md: each phase gate's minutes and anything the sprint-end
run caught that a phase gate missed.

## Gates and agent rules (RULES v2; binding on every agent this sprint runs)

- Area suites run in shuffled order. Never pass `-p no:randomly`, not even while
  debugging. Every phase runs `tests/test_version_literal_hygiene.py`. Name each suite
  and its minutes in the phase note.
- Single tests and one-off scripts run under `timeout 300` (a real-emit export under
  `timeout 600`). A longer bound needs its reason in
  `~/.claude/handoffs/forge-control/status/<session>.md` before the run starts. A timeout
  is a failure to diagnose.
- A background gate reports pytest's or make's own exit code, never a trailing `tee`'s.
  Read pytest's summary line before any commit.
- `make check` and a full pytest go through `~/.claude/handoffs/control2/gate`.
- Every real-emit run goes through `~/.claude/handoffs/control2/gate --exclusive`, one at
  a time: an emit build, a conformance check, `validate`, `emit_facts.py`, an export,
  stream or corrupt run, a gate or `readme_sql.py` run on its output, every development
  export, and every peak measurement.
  - Default four DuckDB threads and the 3 GiB memory limit
    (`FABULEXA_FORGE_DUCKDB_THREADS` and `FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT` unset).
  - The peak from `/usr/bin/time -v`, with `cat /sys/kernel/mm/transparent_hugepage/enabled`
    recorded beside it (`madvise` at planning).
  - Never `flock` the lock files. Area suites, pre-commit and targeted pytest need no
    gate. Each evidence run runs once; its output is its evidence.
- A check that reads a real emit or its export has a synthetic test and a killed mutant
  first: `emit_facts.py` and `readme_sql.py` by their suites (phase 1), the nhs bed
  blocks by phase 2's demo twin, the README token rule by phase 3's demo. None meets real
  data first at its real run.
- Real emits only from `~/projects/worktrees/composite-freeze` (tag
  `base-format-19-freeze`), each built once, into
  `~/.cache/forge-control/emits/4a284c048/`. Never write in `~/projects/fabulexa_composite`
  or its worktrees beyond what the regen script writes (gitignored `bundle/`, `out/`) and
  the `.venv` `uv sync --locked` creates. Copies in `docs/examples/<world>/bundle`
  (gitignored). Outputs go to `~/.cache/forge-control/f19s2/`. Nothing under
  `docs/examples/*/exports` or `docs/examples/*/bundle`, and no archive, is committed.
- Record export-side evidence (peaks, gate results, README checks, every printed
  command) in the phase commit message, never only in scratch.
- Phase reviews list every file of the diff they read and cite each claim's deciding
  test or run by file and line. Configs, READMEs and overlays are read in full. An
  approval without both is re-run.
- Parallel agents in one worktree get disjoint file lists.
- Kill by PID, never `pkill -f`. A mutant check edits a copy, or restores the file and
  proves it with `cmp`.
- `rm` only a literal path, or `"${VAR:?}"` of a variable set in the same command. Write
  `"${S:?}"/"${f:?}"`, never `$S/$f`. Never use a command substitution or a path read
  from a file, and never chain `rm` after another command.
- Never write a bare base-format version literal in a test or source file. Compare
  against `SUPPORTED_BASE_FORMAT_VERSION` (`test_version_literal_hygiene` refuses a bare
  literal; it scans `.md` and `.py` under `docs/`, `docs/examples` prose and this
  sprint's facts pages included: `emit_facts.py` prints the version in a form the
  hygiene patterns allow, e.g. "base format 19", never `base_format_version` beside the
  digit).
- A DuckDB cursor does not inherit its connection's time zone; set it on the cursor.
- Write every rewritten config from the world's `init` proposal and the rebuilt
  `ATLAS.md`, with the skill and with domain table names; the old file may be read for
  the lesson it taught. Query header counts on the rebuilt emit. Where a skill was wrong
  or silent, fix it in the same phase and say so. Keep emit-specific figures out of the
  skills.
- Ask of every changed config or README: what does it teach? Say it in the header.
- Check a premise against the file before writing a claim on it; read a mode's
  § Boundaries before asking it for something (base mode emits no membership tables).
- Shipped example files carry no sprint, phase, decision or ruling numbers.
- Do not push, merge, tag or upload. Never touch `~/projects/leos_claude_starter` or
  `~/projects/fabulexa_complex_queries`. No GitHub CI on sprint branches.

## Decisions

1. **Four phases, as SCOPE § 8 proposes: checks and emits, then nhs and saas-billing,
   then the re-pins, then the merge gate and the docs.**
   - The tools land before the emits so no real-emit check meets real data untested
     (the evidence rule); the pre-rewrite matrix gives phases 2-3 the real break list
     instead of the goldens' guess (sprint 1's probe lesson: plan from runs, not
     predictions).
   - nhs and saas-billing are the two rewrites with consumer-visible design (D5, D6);
     they go first so a D5 stop reaches control before the cheaper re-pins.
   - The matrix runs last, on the final configs; D7 runs in the same phase, since both
     use the merge gate on rebuilt emits and neither changes a committed config.
   - Rejected: building the emits at planning (control ruled the build into the sprint;
     a plan written on emits it built itself would also make the plan's facts the
     sprint's first real run); a fifth docs phase (no natural demo).
   - What would change it: a phase-1 break list that puts a forge defect under every
     world (then a fix phase goes before phase 2, raised with control as a scope change).

2. **`tools/qa/emit_facts.py`, a committed tool through forge's reader, profiles each
   emit on arrival.** Options: (a) a committed tool with tests; (b) ad hoc queries per
   world; (c) `validate` plus `init` output read by hand. (b) is a real-emit check with no
   synthetic twin (the evidence rule refuses it) and is re-typed at every rebuild,
   including §7's. (c) does not show gated types, `shared_by` or origins in one place.
   (a) reads through the reader (Principle 10's spirit, as `merge_gate.py` and
   `every_operation.py` do), is tested on sprint 1's three worlds, and serves D7 and §7.
   What would change it: the reader gaining a printable emit summary (then the tool
   calls it).

3. **`tools/qa/readme_sql.py`, a data-only tool, checks README SQL and names on an
   export; `-- expect: no rows` makes a lesson's invariant checkable.** Earlier sprints
   checked README SQL by hand and recorded it in commit messages; the rule now wants a
   tested check. The expectation marker lets a README teach an invariant as a query
   that returns nothing ("no ward is ever over its beds") and lets the same text be the
   check. Rejected: per-world bespoke checks (untested, re-typed); an expectation
   grammar beyond "no rows" (nothing needs it); wiring it into `merge_gate.py` now (it
   changes the merge evidence's own tool during the run that is that evidence, and a
   world README has no binding to one export; the companion README beside each export
   could bind it later). What would change it: a README SQL regression found after a
   merge, which would argue for the matrix cell in §7.

4. **nhs `fact_ward_stay` (D5 applied): membership grain over `ward.capacity__holders`,
   key `[ward_id, join_index]`; `ward_id`, `join_index`, `patient_id`, `priority`,
   `assigned_at`, `assigned_date_key`, `left_at`; no `event_id`.** It mirrors
   `fact_consultant_allocation`, which is what the same engine fact looks like on the
   consultant. `event_id` cannot be kept: the old source (decision bindings with role
   `spell_ward`) is gone at the tag because the `ward_assignment` decision carries no
   binding, and the holder row names no decision; inventing a link would break
   Principle 3. The README teaches the join that replaces it (`patient_id`,
   `assigned_at = occurred_at` of the spell's `ward_assignment` milestone) and checks it
   both ways with `-- expect: no rows`, which is also D5's correspondence check. Its
   failure stops phase 2 (a recorded decision's premise failing goes to control,
   escalation 1). The loss of `event_id` is forced by D5 and the data, so it is reported
   under "Visible", not escalated. What would change it: the holders table gaining the
   seize's run (then `episode_number` joins the fact).

5. **nhs ships its queues: `dim_specialty_queue` (11 queues: one per consultant
   specialty, one per ward specialty) and `fact_specialty_queue_wait` (the waits,
   with `acquired_delay`).** Options: (a) ship both; (b) ship only the waits; (c) keep
   leaving the queue out. The brief says nhs gains real bed and consultant queues, and
   at format 15 the queue was left out only because no one waited. (b) leaves the waits
   unable to say which resource or specialty they queued for. (c) hides the format's
   first published `acquired_delay`. The names follow base's `specialty_queues`, so one
   word means one thing across modes. 52 waits over three years is thin, but it is the
   real winter boarding signal; the header says so. What would change it: a rebuilt emit
   with 0 waits (then the waits table goes to `expected-empty.yaml` with the census
   line, and the header says why the dim still ships).

6. **nhs source ships `ward_stays`, `specialty_queues` and `specialty_queue_waits`; the
   stream gains a `ward_stays` topic; base is re-pinned only.** The app-database view
   gains the bed board it lacked; the live feed gains bed taken / bed freed events, the
   operational use of occupancy. Waits get no topic (52 events over three years teach
   nothing live). Base emits no membership tables by definition, so it changes only by
   counts. What would change it: a stream preset that needs the waits.

7. **saas-billing (D6 applied): the twelve names re-sourced from `company`; `account_id`
   and `company_id` both carry `CMP-` ids; `dim_user` gains `seat_number`;
   `custom_tier.csv` re-derived.** `dim_company` (status versions) and `dim_account`
   (one row per company, its commercial attributes) are both keyed by the company now
   but are not copies (versions vs entities; different columns), so D6's escalation
   condition does not hold; the header says both name the company. `seat_number`
   (`origin_number`, restarting per company) is the `rate_per` lesson in this world's
   words. The supplement is the author's data, so it is re-derived by the author's
   stated rule on the rebuilt emit, not mapped from old keys. What would change it:
   `dim_account` and `dim_account_terms` becoming one-to-one (no tracked term changes),
   which goes to control as D6's (b).

8. **The other worlds teach what the data now says.** ride-sharing's trips gain the
   rider fk and per-rider trip number (`rate_per`'s lesson); the marketplace's zone
   links become fks; `rider_assigned` and `lapsed` go without replacement; parent-child
   loses its anchor workaround. Recipes stay as they are: they are fixture-built and
   the data move does not reach them.

9. **Facts pages and evidence live in the sprint folder; durable facts live in config
   headers.** The facts pages are the phases' working input and are removed with the
   sprint folder at ACCEPT (git keeps them); every fact an author needs is restated in
   the header that uses it. The D7 page is evidence for control, not a published
   world's documentation. What would change it: §7 wanting the pages as a QA record
   (then it re-runs the tool on its own rebuild).

10. **saas and shipping are not copied into `docs/examples/`.** They have no committed
    configs (D7), and an untracked bundle there would invite a config the plan does not
    publish. They run from a scratch examples root.

11. **The pre-rewrite matrix runs once, uncommitted.** It is the real break list; the
    committed matrix is phase 4's. Each is a different check (old configs vs new), so
    neither repeats the other.

12. **Format-15 measurements of unchanged code stay as recorded.** The playback,
    incremental, streaming and reader docs cite peaks measured on 5f64ab82 for code this
    sprint does not change; they remain true statements of what was measured. Only
    figures that measure a shipped example file this sprint rewrites (the nhs
    `corrupt.yaml` row) are re-pinned. What would change it: a code change in those
    surfaces, or control asking for a re-measure.

13. **The architecture README's dataset row is fixed here.** Sprint 1 emptied the
    catalog but the § Status row still says three packs are published; it is a
    mechanical doc fix in a doc this sprint touches.

14. **Composite conformance on a published emit runs `tools/check_published_conformance.py`,
    not `check_base_conformance.py` (made during phase 1).** The step-2 command (from SCOPE
    § 7) named `check_base_conformance.py`, which checks composite's internal mechanism emit
    and requires a `firings` table; on the published nhs bundle it failed with "base.json
    missing required table 'firings'". The vendored contract names
    `check_published_conformance.py` as the reference checker for a published emit
    (`contract/base-format.md` § Status) and forbids `firings` in one. Options: (a) the
    published checker; (b) escalate and wait; (c) skip composite's check and rely on
    `validate`. (b) waits on a question the contract already answers; (c) drops the
    independent check the spec asked for. nhs was not rebuilt; both runs are in its
    README.txt and `facts/break-list.md`. What would change it: composite stating that
    the mechanism checker is meant to accept published emits.

15. **nhs's stream gains an `nhs.ward` state-changes topic, not a `ward_stays` membership
    topic (re-decides decision 6's means, made during phase 2).** A `StreamConfig` carries
    one `content` axis (`docs/architecture/streaming.md` § the axes table;
    `streaming-mixer.md` § Multi-content runs), so a `membership-events` topic cannot ride
    beside nhs's four state-changes topics. Options: (a) an `nhs.ward` topic whose `u`
    events are `occupied_beds` changes (a bed taken or freed); (b) a second stream config
    with `content: membership-events` for the holders; (c) switch the whole stream to
    membership events. (b) publishes an example the merge-gate matrix never runs (it runs
    `stream.yaml`) and needs its own preset; (c) loses the CDC lesson the stream teaches.
    (a) keeps decision 6's purpose (the live feed shows bed taken and bed freed); which
    patient took the bed stays in source's `ward_stays`, as the header says. Reported to
    control as a disagreement with decision 6's text. What would change it: a stream that
    may carry two content types, or a preset that needs the holders' join/leave events.

## What Doesn't Change

- `src/` (unless the findings rule makes a mechanical fix), `contract/`, and
  `src/fabulexa_forge/datasets/manifest.yaml` (the catalog stays empty).
- `tools/merge_gate.py`, `tools/every_operation.py`, `tools/qa/run_gates.sh`,
  `tools/qa/profile.py` and the other existing QA tools: used as they are.
- `docs/recipes/` and every test outside `tests/qa/test_emit_facts.py`,
  `tests/qa/test_readme_sql.py` and `test_example_configs.py`'s span pins.
- The worlds' table names other than the additions listed (nhs queues and stays; the
  ride-sharing and marketplace fk columns; saas-billing's `seat_number`).
- The format-15 measured figures in playback, incremental, streaming and reader docs
  (decision 12).
- `~/projects/fabulexa_complex_queries` (read only; control tells it).

## Module Changes Summary

| File | Change |
|------|--------|
| `tools/qa/emit_facts.py` | New: an emit's facts page through forge's reader |
| `tools/qa/readme_sql.py` | New: README SQL blocks and `table.column` tokens checked on an export |
| `tests/qa/test_emit_facts.py` | New: the tool on sprint 1's three worlds and a branch fixture |
| `tests/qa/test_readme_sql.py` | New: the tool on in-test DuckDB datasets |
| `docs/PROCESS.md` | The two tools in the example-rewrite steps |
| `.claude/skills/export-config/SKILL.md` | `readme_sql.py` under § Publishing an example; fixes where wrong or silent |
| `.claude/skills/corrupt-config/SKILL.md` | Fixes only where wrong or silent |
| `docs/examples/nhs/*` | Ward stays from holders, queues in dimensional and source, a stream topic, trap removed, counts re-pinned |
| `docs/examples/saas-billing/*` | Warehouse rebuilt from `company`; `cancelled`; supplement re-derived |
| `docs/examples/ride-sharing/*` | `rider_assigned` gone; rider fk and trip number; counts re-pinned |
| `docs/examples/ride-sharing-marketplace/*` | `lapsed` gone; zone links as fks; counts re-pinned |
| `docs/examples/retail/*`, `docs/examples/security-logs/*` | Counts and labels re-pinned |
| `docs/examples/parent-child/*` | Anchor notes; counts re-pinned |
| `tests/recipes/test_example_configs.py` | Calendar spans pinned to 4a284c048 |
| `docs/qa/merge-gate/*` | The matrix, profiles and domain reading at 4a284c048 |
| `docs/CAPABILITIES.md`, `docs/architecture/corrupters.md` | The nhs corrupt figure re-pinned |
| `docs/architecture/README.md` | § Status dataset row: no pack published |
| `docs/sprints/format-19-examples/{facts,evidence,demos}/*` | Facts pages, break list, D7 evidence, four demos |
