# Sprint: windowed-peaks-under-bound

## Purpose

Bring every window of the windowed dimensional, source and base drips under the
4 GiB working bound on both real emits, with output identical to today's, so the
streaming port's real-emit check runs on a windowed compile whose memory is
understood. An author's `export --next` drip delivers exactly what it delivers
today, at a peak near its one-shot export's.

Spec source: `docs/architecture/incremental.md` § Forward constraints, first item
("Windowed peaks exceed their one-shot exports"), with `source.md` § Incremental
composition and Decision 21's diagnosis
(`~/.claude/handoffs/shared-surfaces-and-windowed-export/real-emit/diagnosis/REPORT.md`).
No pending design doc.

## The finding (measured at composite `5f64ab82`, default thread cap, each invocation alone)

Per-window peaks: `~/.cache/forge-control/real-emit-doc4/<case>/peaks.tsv` (read-only).

| Case | One-shot | Windows | Over 4 GiB |
|---|---|---|---|
| security-logs source (13 weekly) | 2.88 | 2.29–5.16 | windows 10–13 (4.45, 4.64, 4.58, 5.16) |
| security-logs dimensional (13 weekly) | 1.04 | 3.07–3.84, from window 1 | none |
| nhs dimensional (36 monthly) | 0.53 | 1.57–3.87 | none |
| nhs source (36 monthly) | 1.58 | 1.58–2.66 | none |
| security-logs base / nhs base | 1.41 / 1.34 | 1.22–1.60 / 0.74–1.60 | none |

- **Source.** The event log's `append` delta is `end EXCEPT ALL start` over two
  whole-tape logs (`build_windowed_source_query_specs` → `compose_window_delta_sql`).
  Decision 21 already removed the per-read re-derivation (the materialized wrap);
  what remains is two log builds plus their difference in one query, and it grows
  with the tape.
- **Dimensional.** 3–7× the one-shot already at window 1 (one week of tape, empty
  start horizon), not tracking tape length: a construct of the horizon compile, not
  scale. Not yet diagnosed — Phase 1 does that before any change.
- **Base.** Under the bound and not a horizon compile (state-at fold); no change
  planned, re-measured because the retirement trigger names it.

## Scope

**Capabilities touched:**
- incremental: windowed dimensional compile memory (diagnosed, construct removed);
  windowed source event-log delivery built at one horizon.
- playback: `window()` for a source shape inherits the one-horizon event-log
  compile (same function); no playback code changes.

**Not included:** any change to what a window delivers; the one-shot compiles; the
base mode's per-window fold; the truncated-tape builders' row semantics; the
architecture docs (updated after the sprint — see What Doesn't Change).

## Breaking Changes

- **Source windowed compile opens one horizon.** The start horizon is no longer
  compiled for the event log, so a source drip whose event log is selected emits its
  plan notices **once** per window instead of twice. Delivered rows, ids, order and
  every output byte are unchanged. `test_drip_notice_sequence_is_unchanged` is
  rewritten to the new literal (intent-changing, Phase 2). Decision 4 below.
- **Source event-log windowed spec reads the tape once.** The spec's SQL is one
  materialized wrap, not two; `test_only_the_event_log_materializes_its_tape_relations`
  changes its count from 2 to 1.
- Phase 1 may change dimensional windowed specs' SQL text (never their rows); any
  test pinning that text is named in the phase report.

## Success Criteria

- [ ] Phase 1 names the dominant stage of the dimensional windows (stage sampler,
      share of peak, default cap and one thread, both emits) before any source edit;
      diagnosis written to the sprint handoff dir.
- [ ] The diagnosed dimensional construct is removed by a contained change; the
      dimensional windowed specs deliver rows identical to the pre-change
      composition at every window (new identity test).
- [ ] The source event log's windowed spec is the end-horizon log narrowed to the
      window's events, ids numbered over the end horizon's whole log; rows identical
      to `end EXCEPT ALL start` at every window (new identity test) and to the
      sliced one-shot difference (existing oracle test).
- [ ] One memory test per changed compile: red on the baseline tree, green after,
      stable in CI (DuckDB `SYSTEM_PEAK_BUFFER_MEMORY` on one thread, as a ratio).
- [ ] `tests/incremental` (horizon acceptance suite included), `tests/recipes`,
      `tests/playback` and `make check` exactly as green as `tests/port_ledger.yaml`
      says; any ledger entry the change flips to passing is removed, and named.
- [ ] Retirement trigger: re-measured on the final tree under `gate --exclusive`,
      every window of the dimensional, source and base drips on both emits is under
      4 GiB, and each case's drained warehouse still equals its one-shot
      (`run_case.sh` items 2–4).

## Operating rules for every phase (put these in every agent prompt)

- Read `~/.claude/handoffs/forge-control/RULES.md` § Safety and § Known traps.
- **Real-emit runs** (sampler, isolation, re-measure — anything reading
  `~/.cache/forge-control/emits/5f64ab82/*`): every invocation through
  `~/.claude/handoffs/control2/gate --exclusive <command>`, one at a time, under
  `/usr/bin/time -v`, `FABULEXA_FORGE_DUCKDB_THREADS` unset unless the one-thread
  variant is the point. **Other heavy runs** (`make check`, multi-directory
  pytest): the plain `~/.claude/handoffs/control2/gate <command>`. Never `flock`
  the lock files; never call the plain gate from inside `--exclusive` (it deadlocks
  on the held locks).
- Never a bare base-format version literal in a test or source file
  (`test_version_literal_hygiene`); compare against `SUPPORTED_BASE_FORMAT_VERSION`.
- rm: a literal path typed out, or `"${VAR:?}"` of a variable set in the same
  command; never a command substitution, a path read from a file, or chained.
- Scratch (sampler, isolation SQL, run outputs) lives under
  `~/.claude/handoffs/windowed-peaks-under-bound/`, never in the repo.
  `~/.claude/handoffs/shared-surfaces-and-windowed-export/` and
  `~/.cache/forge-control/real-emit-doc4/` are read-only.
- A background gate's exit code is make's; read pytest's summary line before any
  commit.
- **Stop rule.** If no contained change brings a case under 4 GiB, or the
  dimensional diagnosis names a construct with no contained, output-identical fix,
  stop and report to control with the evidence and options. Do not widen scope.
- **Phase review.** The reviewer lists every file of the phase diff it read and,
  for each claim of the phase (table below), cites the deciding test by file and
  line. An approval without both is re-run, not counted.

## Claims → deciding tests

| # | Claim | Deciding test |
|---|---|---|
| 1 | Dimensional windowed specs deliver the pre-change rows at every window | `tests/exporters/dimensional/test_windowed_compile.py` identity test (new, Phase 1); `tests/incremental/test_horizon_acceptance.py` (existing) |
| 2 | Dimensional windowed peak no longer carries the diagnosed construct | `tests/exporters/dimensional/test_windowed_compile.py` memory test (new, Phase 1) |
| 3 | Source window = end-horizon log's events at or after `start_ns`, whole-tape ids, identical to `end EXCEPT ALL start` | `tests/exporters/source/test_windowed_event_log.py` identity test (new, Phase 2); `test_each_window_delivers_the_one_shot_difference_at_its_cutoffs` (existing) |
| 4 | Source windowed event-log peak is one log build, not two | `tests/exporters/source/test_windowed_event_log.py` memory test (new, Phase 2) |
| 5 | Source windowed compile opens one horizon; plan notices once per window | `test_drip_notice_sequence_is_unchanged` (rewritten literal, Phase 2) and the materialized-count test (count 1) |
| 6 | Drained warehouse equals the one-shot (both modes) | existing `test_drained_warehouse_equals_the_one_shot_export`, `tests/incremental/test_driver.py`, horizon acceptance suite |
| 7 | Ledger outcomes unchanged (or flipped entries removed) | `make check` under the port ledger |
| 8 | Every window of 6 drips under 4 GiB on the final tree | Local real-emit re-measure (Phase 2 tail), `peaks.tsv` per case in the handoff dir — not CI |

## Contracts

### Phase 1 — dimensional (shape fixed by the diagnosis)

The fix is not pre-designed: Phase 1's diagnosis decides it. The contract is the
envelope it must stay inside.

- **May change:** `exporters/dimensional/engine.py::_build_windowed_query_specs`
  (how horizon specs are wrapped, composed and guarded) and
  `exporters/base_relations.py::shadow_base_relations` (how the wrap binds its
  relations). Any other file only if the diagnosis names its construct, and then
  listed in the phase report with the reason.
- **Must not change:** the rows, column order, row order, types or `write_mode` /
  `upsert_key` of any windowed spec; `build_query_specs`'s one-shot path
  (`window is None`); `WindowKeyDuplicate`'s verdict; notice sequence; the
  truncated-tape builders' rows (`derivations/truncated_tape.py`).
- **Prefer** the least new mechanism (the Decision 21 precedent: a binding choice on
  the existing wrap) over a new composer.

The leading hypotheses, for the diagnosis to confirm or refute by stage share:
(a) the inlined shadow wrap re-derives the truncated records presenter at each of a
fact's tape reads (Decision 21's construct, never materialized for dimensional);
(b) `check_window_key_unique` executes the end-horizon query as a separate full
query per `upsert` table; (c) the per-horizon fk guards (`_guard_fk_columns`, the
elected-key leg guard); (d) the `end EXCEPT ALL start` composition itself (cannot
dominate window 1, whose start horizon is empty).

### Phase 2 — source event log at one horizon

```python
def build_event_log_window_sql(
    sidecar: "Sidecar",
    fork_path: str,
    log: "SourceEventLogPlan",
    anchor: "EffectiveAnchor",
    from_sim_time: int,
) -> str:
    """The event log's rows whose event instant is at or after `from_sim_time`.

    The same render as `build_event_log_sql` over the same arms, the same
    `ROW_NUMBER` order key and the same `EVENT_LOG_COLUMNS` projection; `id` is
    numbered over every row the log emits for the tape before the narrowing, so a
    kept row carries the id the whole log gives it. Narrowed on the numbered
    relation's `event_sim_time` (`>= from_sim_time`), which is not projected.
    Ordered by `id`.

    Over the truncated tape at a window's end cutoff with `from_sim_time =
    start_ns`, this is exactly `end EXCEPT ALL start` for the window: the log over
    the tape at a cutoff is a prefix of the log over a longer tape (source.md §
    Incremental composition, `id` under incremental), so the start horizon's log is
    the end horizon's rows with `event_sim_time < start_ns`. `build_event_log_sql`
    and this function share one private builder of the numbered relation; neither
    duplicates the arms.

    Args:
        sidecar: The plan's sidecar.
        fork_path: The sole branch.
        log: The resolved event-log unit.
        anchor: The resolved wallclock anchor.
        from_sim_time: The window's `start_ns` (0 keeps every row).

    Returns:
        The render SELECT, `EVENT_LOG_COLUMNS` in order, ordered by `id`.
    """
```

`build_event_log_sql` keeps its signature and output (no call-site migration).

`build_windowed_source_query_specs` (behavior change, same signature): opens the
truncated tape at `window.end_ns - 1` only — never the start horizon. The plan
builds once per call, so its notices reach the sink once. A `state` / `junction`
unit's spec is unchanged (end-horizon query, inlined wrap, `replace`). The event
log's spec is `build_event_log_window_sql(..., from_sim_time=window.start_ns)` over
the end plan, wrapped by `shadow_base_relations(..., materialized=True)`,
`write_mode='append'`. `tables` decides only which units' specs are returned. The
elected-key check runs once after the compile, unchanged. The source engine no
longer imports `compose_window_delta_sql` (dimensional still uses it).

`_compile_at` (private) loses nothing it needs and gains whatever the event-log
spec needs (the window's `start_ns`); the implementer chooses the private shape.

### Test support

```python
def measure_query_peak(
    emit_dir: Path,
    sql: str,
    profile_path: Path,
) -> tuple[int, int]:
    """Run one compiled query on one thread and read DuckDB's peak buffer memory.

    Executes `sql` over a fresh read-only connection to `emit_dir/run.duckdb` with
    `threads=1` and JSON profiling (`SYSTEM_PEAK_BUFFER_MEMORY`) written to
    `profile_path`, with the session settings `open_emit` applies (so anchor
    renders resolve identically) — `measure_fold_peak`'s method, generalised to any
    compiled spec.

    Args:
        emit_dir: The emit directory.
        sql: A complete compiled SELECT (a `QuerySpec.sql`).
        profile_path: Where DuckDB writes the query profile.

    Returns:
        (system_peak_buffer_memory in bytes, the query's row count).
    """
```

## Phases

### Phase 1: Dimensional horizon compile — diagnose, then remove the construct

**Delivers:** the named stage and construct behind the dimensional windows' peak,
and a contained, output-identical change that removes it.

**Order of work (each step's evidence before the next):**
1. **Diagnose, no source edit.** Copy Decision 21's `stage_sampler.py` into
   `~/.claude/handoffs/windowed-peaks-under-bound/diagnosis/` and extend its
   monkeypatched labels to the dimensional horizon compile: per horizon compile
   (end, start), `check_window_key_unique` per table, the fk guards, the date-ref
   range check, and per spec `execute` / `to-arrow` / `warehouse insert`. Never edit
   `src/` to label. Cross-check the sampler peak against `/usr/bin/time -v` (within
   1 %). Run, under `gate --exclusive`, from a warehouse copy taken just before the
   window: security-logs window 1 and window 2 (3.84, the peak), nhs window 1 and
   window 31 (3.87, the peak); default cap and one thread. Isolate the dominant
   stage (`isolate`, `bisect`, variants) to a construct. Write
   `diagnosis/REPORT.md` (Decision 21's layout: baseline, stage tables, named stage
   and construct, the fix, re-measure).
2. **Stop rule check.** If the construct has no contained, output-identical fix
   inside the Phase 1 contract, stop and report to control.
3. **Tests first, on the unchanged tree.** Author the identity test and the memory
   test (below); run them: identity green, memory **red**. Record the memory test's
   failing output and both measured numbers in the phase report.
4. **Fix**, then both tests green, the gates green.
5. **Confirm on the real emits** (`gate --exclusive`): both dimensional drips,
   peaks only (`/usr/bin/time -v` per window, from a fresh warehouse each), table
   before/after in `REPORT.md`. The full six-case re-measure is Phase 2's.

**Demo:** prints the diagnosis's stage table (from the handoff dir's JSON) and
asserts one stage is named with a share in (0, 1]; then, on the recipe emit,
drips a dimensional config by day and prints, per window and table, the windowed
spec's peak buffer memory beside its one-shot's, and asserts every window's rows
equal the pre-change composition (built in the demo from public pieces:
`open_truncated_tape`, `build_query_specs(..., base_relations=...)`,
`compose_window_delta_sql`).

**Contracts:** Phase 1 envelope; `measure_query_peak`.
**Steps:** none (single implementer — tests are written red before the fix, in one context).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/dimensional/engine.py` |
| Modify | `src/fabulexa_forge/exporters/base_relations.py` (only if the fix is the wrap's binding) |
| Create | `tests/_support/query_peak.py` |
| Create | `tests/exporters/dimensional/test_windowed_compile.py` |
| Create | `docs/sprints/windowed-peaks-under-bound/demos/phase_1_dimensional_horizon.py` |

**Tests** (`tests/exporters/dimensional/test_windowed_compile.py`, over the recipe
emit (`tests/recipes/_recipe_fixture.py::build_recipe_emit`, bounded with
`slice_emit` as `test_windowed_event_log.py` does) or a builder emit scaled enough
to separate the memory numbers):
- **Identity, every window:** a day drip's windowed specs from
  `build_query_specs(..., window=w)` for a config with at least one `snapshot`, one
  `upsert` and one `append` table (a type-2 dim, a records fact, a history fact)
  return exactly the rows, in order, of the pre-change composition built in the
  test from public pieces (end/start horizon `build_query_specs` with the tape's
  `base_relations`, inlined wrap, `compose_window_delta_sql` over the declared
  columns) — rows compared as fetched lists, every window including the empty
  first and last.
- **Identity, write metadata:** each spec's `write_mode`, `upsert_key`,
  `table_name` and column list equal the pre-change composition's.
- **Memory (red before, green after):** for the table the diagnosis names (or the
  fixture's equivalent), the windowed spec's `measure_query_peak` at a chosen
  window divided by its one-shot spec's is at most a threshold set between the
  measured before and after ratios, with at least 25 % margin to each; the
  docstring records both measured ratios and the commit they were taken at. Run it
  three times locally before committing; any spread that erodes the margin moves
  the threshold or the fixture, never adds a retry.
- If no fixture separates the ratios with that margin, the memory test is replaced
  by the demo's measurement, justified in the phase report (the brief allows a
  justified local-only measurement) — say so, do not ship a flaky test.
- Existing, unchanged and green: `tests/incremental/` (horizon acceptance suite,
  driver drips = one-shot), `tests/exporters/dimensional/test_windowing.py`,
  `tests/playback/test_shaped_window.py` at its ledger outcomes, `tests/recipes/`.

### Phase 2: Source event log at one horizon, and the retirement re-measure

**Delivers:** the windowed source event log built once per window (the end
horizon, narrowed to the window), every window of all six real-emit drips under
4 GiB on the final tree.

**Order of work:**
1. **Prefix-property audit (read, no edit).** Confirm from `exporters/source/events.py`
   that every value an event-log row carries is fixed by tape at or before its
   `event_sim_time` (arms, lag, update suppression, `item_id` translation, identity
   translation of reference values, elected renders). This is what makes the
   narrowing equal `EXCEPT ALL`. Any arm reading a horizon-variant value is a stop:
   report to control, do not fix around it.
2. **Tests first, on the unchanged tree:** the identity test (green) and the memory
   test (**red**); record the failing output and both numbers.
3. **Change:** `build_event_log_window_sql`; `build_windowed_source_query_specs`
   opens one horizon. Rewrite `test_drip_notice_sequence_is_unchanged`'s literal to
   one notice per window (rename the test to say what it now pins) and the
   materialized count to 1; nothing else in the existing file changes.
4. **Gates green**, including `tests/playback` at its ledger outcomes. If a strict
   ledger entry (e.g. `test_shaped_window.py::test_source_event_log_windows_on_event_sim_time`)
   now passes, remove it from `tests/port_ledger.yaml` and name it in the report.
5. **Re-measure (retirement trigger)** on the final tree: copy the real-emit kit's
   `run_case.sh` into `~/.claude/handoffs/windowed-peaks-under-bound/remeasure/`
   with its `GATE` set to `~/.claude/handoffs/control2/gate --exclusive`, and run
   all six cases (`case`, items 2–6) per the kit's `COMMANDS.md` facts into a fresh
   run dir. Record every case's `peaks.tsv` and compare results in
   `remeasure/REPORT.md` beside the doc-4 numbers. Any window ≥ 4 GiB: stop and
   report to control.

**Demo:** on the recipe emit, drips the embedded source config (event log over a
records source and a membership source, plus a `where`-narrowed state table) by
day; prints per window the delivered log rows beside the sliced one-shot
difference and beside the in-demo `end EXCEPT ALL start` composition (asserting
both equal), the windowed log spec's peak buffer memory beside the one-shot log's,
and the notice count per window (asserting one plan notice per window); then
prints the re-measure table from `remeasure/REPORT.md`'s data if present.

**Contracts:** `build_event_log_window_sql`; `build_windowed_source_query_specs`
behavior change.
**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/source/events.py` |
| Modify | `src/fabulexa_forge/exporters/source/engine.py` |
| Modify | `tests/exporters/source/test_windowed_event_log.py` |
| Modify | `tests/port_ledger.yaml` (only if an entry flips to passing) |
| Create | `docs/sprints/windowed-peaks-under-bound/demos/phase_2_source_one_horizon.py` |

**Tests** (`tests/exporters/source/test_windowed_event_log.py`):
- **Identity vs the old composition, every window:** the windowed log spec's rows
  equal, in order with `id`, the rows of `compose_window_delta_sql` over the
  end- and start-horizon logs built in the test from public pieces
  (`open_truncated_tape`, `build_source_plan`, `build_source_query_specs`,
  `shadow_base_relations(materialized=True)`) — including the empty first window
  and a window with a membership leave whose join landed in an earlier window.
- **Narrowing at the boundary:** an event at exactly `start_ns` is delivered by the
  window starting there and not by the one before; `from_sim_time=0` returns the
  whole log (`build_event_log_window_sql` vs `build_event_log_sql`, same rows).
- **One horizon:** a windowed compile with the event log selected calls
  `open_truncated_tape` once (counting monkeypatch, as
  `tests/playback/test_shaped_supplements.py` does) and emits the plan notice once.
- **Memory (red before, green after):** on a builder emit scaled so the log
  dominates (e.g. `tests/derivations/_fold_emits.py::write_wide_fold_emit`), the
  last window's log spec `measure_query_peak` over the one-shot log spec's is at
  most a threshold between the measured before (~2× expected) and after (~1×)
  ratios with ≥ 25 % margin each side; docstring records both numbers; three local
  runs before commit.
- Rewritten: the notice-sequence literal (one per window); the materialized count
  (1). Unchanged and green: the oracle test, empty-window test, drained = one-shot.
- Existing, unchanged and green: `tests/exporters/source/` (`test_engine.py`,
  `test_events_render.py`, `test_elected_key_notice.py`), `tests/incremental/`,
  `tests/recipes/test_source_recipes.py`, `tests/playback/` at ledger outcomes.

## What Doesn't Change

- `build_query_specs` with `window=None` and `build_source_query_specs` /
  `build_event_log_sql`: the one-shot compiles, byte-identical.
- `derivations/truncated_tape.py`: the tape's rows at every cutoff.
- `exporters/horizon.py::compose_window_delta_sql`: still the dimensional delta.
- The window math, cursor, fingerprint, drained detection, labels, staging and
  writers (`incremental/`), and the base mode's per-window fold (`exporters/base/`).
- `playback/shaped.py`: the shaped head calls the same compiles and inherits the
  change; no edit.
- The architecture docs. After the sprint, control's fold updates
  `incremental.md` (§ Horizon economy, § The two-horizon compile, the retired
  forward constraint), `source.md` § Incremental composition (one horizon, the
  narrowing and its prefix-property argument, the notice count), and
  `playback.md` wherever it says the source start horizon opens.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/exporters/dimensional/engine.py` | Windowed compile drops the diagnosed construct (Phase 1) |
| `src/fabulexa_forge/exporters/base_relations.py` | Only if the Phase 1 fix is the wrap's binding |
| `src/fabulexa_forge/exporters/source/events.py` | `build_event_log_window_sql`; shared numbered-log builder |
| `src/fabulexa_forge/exporters/source/engine.py` | Windowed source compile opens the end horizon only |
| `tests/_support/query_peak.py` | `measure_query_peak` (DuckDB peak buffer memory, one thread) |
| `tests/exporters/dimensional/test_windowed_compile.py` | Dimensional identity + memory tests |
| `tests/exporters/source/test_windowed_event_log.py` | Source identity, boundary, one-horizon, memory tests; notice literal and materialized count rewritten |
| `tests/port_ledger.yaml` | Only an entry the change flips to passing |
| `docs/sprints/windowed-peaks-under-bound/demos/phase_1_dimensional_horizon.py` | Phase 1 demo |
| `docs/sprints/windowed-peaks-under-bound/demos/phase_2_source_one_horizon.py` | Phase 2 demo |
