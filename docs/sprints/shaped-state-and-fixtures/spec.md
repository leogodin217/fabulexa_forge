# Sprint: shaped-state-and-fixtures

Doc 7, sprint 3 of 3, the last (`docs/sprints/playback-over-declared-types-cut.md`).
Design: `docs/architecture/pending/playback-over-declared-types.md` ("the doc"). Its
§ Shaped `state(T)` over a source shape, § Interface Contracts (`build_source_horizon_specs`),
decision 4, decision 15, decision 26, claims 18–20 and 22, and § The real-emit check are
this sprint's semantics and are not repeated here. Sprints 1 and 2 (`bounded-tier-one`,
`playback-selection-surface`, accepted as `base-format-15-29` and `base-format-15-30`)
handed on: the moved notice channel (`fabulexa_forge.notices`), the required tier-1 sink,
the conflicting-copy spanning variant, sprint 1's measurement kit
(`~/.claude/handoffs/playback/measure/`) and its self-test pattern.

## Purpose

A loom board or a student's script that asks a source-shaped head for its tables as of T
gets them on security-logs and nhs instead of a DuckDB out-of-memory error, with the same
rows as before and the `elected-key-duplicate` notice `window()` already gives; every
emit a playback test plays is conformant or names the checks it breaks; and control
receives a self-tested kit for the real-emit check.

## Scope

**Capabilities touched:**
- source exporter: one horizon-compile entry point, `build_source_horizon_specs`; the
  windowed compile (`build_windowed_source_query_specs`, called by the incremental driver
  and shaped `window()`) becomes its caller, with its SQL unchanged;
- playback tier 2: `ShapedPlayback.state(T)` over a source shape runs that entry point
  with the log kept from instant 0 (the materialized log wrap and the elected-key check);
- test support: a conformance sweep over every emit the fixture builder writes during a
  covered test, with a marker for an emit whose defect is the test's subject;
- tests: playback's inline emits and the four reconstruction files' emits conformant;
  the triage reviewer's three weak shaped tests made able to fail;
- outside the repo: the real-emit kit under `~/.claude/handoffs/playback/real-emit/`.

**Not included:** the real-emit check's runs, report and peak table (control's, from the
kit, after this sprint); the nhs example configs that do not load
(`docs/examples/nhs/source.yaml`: plan section 5's); the streaming adapter
(`tests/exporters/streaming/_helpers.py`) stays seedless (the doc's decision 15); the
reader's C8 strictness on a zero-row trunk (Sprint decision 11; a finding for control).

## Breaking Changes

None for an author. One for a library caller, the notice the doc names (claim 19):

- **Phase 1.** `ShapedPlayback.state(T)` over a source shape now delivers
  `elected-key-duplicate` notices after its plan notices, where `window()` ending at
  `T + 1` gives them (a conflicting copy under an elected key). Before, `state` gave none.
  Every table's rows are unchanged. No signature changes on any surface loom calls.
  `build_source_horizon_specs` is a new library function; `build_windowed_source_query_specs`
  keeps its signature and output. The phase writes its note in
  `~/.claude/handoffs/playback/for-fold/shaped-state-and-fixtures-p1.md`.

Phases 2–5 change nothing loom, a student or an author sees (tests, test support and the
kit outside the repo); each still writes a `for-fold/` note saying "none visible" and why.

## Success Criteria

- [ ] `state(T)` over a source shape equals the plain compile (today's path, restated in
      the test as a reference) table for table and row for row, on the spanning fixture
      (conformant and conflicting-copy), the bed world's `source-event-log` recipe and the
      state-test emit, at every listed T; its log is the full export's leading prefix, `id`
      included (claim 18).
- [ ] On the conflicting-copy spanning emit with `keys: {customer: record_index}`, each
      `state(T)` ask gives exactly one `elected-key-duplicate`, and its notice list equals
      `window(max(0, T − 20), T + 1)`'s at every listed T; the conformant emit gives none
      (claim 19).
- [ ] Every windowed source spec (`table_name`, `sql`, `write_mode`, `keys`, `provenance`,
      `kind_values`, `event_log`, `author_descriptions`, `author_table_description`) is
      field-for-field the baseline's on the phase-1 digest's fixtures and windows; the
      source and incremental suites and the full `make check` pass (claim 20).
- [ ] The SQL `state(T)` runs for a source shape's log peaks at most 7.5× the one-shot
      log's on the wide synthetic emit (one thread); it fails at the baseline (probed:
      65.06×) and passes after (probed: 5.27×).
- [ ] `state` at `slice_at / 2` and at `slice_at` on security-logs and nhs peaks under
      4 GiB and runs under 60 s, through `gate --exclusive`, THP recorded, beside the
      probe's figures (security-logs 2.03 / 3.36 GiB; nhs 1.10 at ½, no `slice_at`
      figure).
- [ ] Every emit `write_emit` writes during a test under `tests/playback/` or in the four
      reconstruction files passes C1–C20, or is an emit whose defect is the test's subject
      and fails exactly the checks the test's `nonconformant_emit` marker names (claim 22).
- [ ] `tests/playback/golden/`, `tests/exporters/streaming/golden/` and
      `tests/derivations/golden/` are byte-identical to the baseline at every phase end.
- [ ] The three weak shaped tests each fail under a named mutant.
- [ ] The real-emit kit's self-test passes with every mutant killed; `COMMANDS.md` gives
      each item's command, expected result and bound.

## Contracts

### Phase 1: the source horizon compile (`src/fabulexa_forge/exporters/source/engine.py`)

```python
def build_source_horizon_specs(
    emit: "Emit",
    config: "ExportConfig",
    anchor: "EffectiveAnchor",
    election: Election,
    at_sim_time: int,
    log_from_sim_time: int,
    notice_sink: "NoticeSink",
    *,
    tables: "Collection[str] | None",
) -> list[QuerySpec]:
    """The source mode's compile at one inclusive position, optionally a selection.

    The one horizon compile both the windowed export (`window()`, the incremental
    driver) and shaped `state(T)` run. Requires the single branch
    (`require_single_branch`). Opens one truncated tape, at `at_sim_time`
    (`open_truncated_tape`), and no other. Builds the whole-config plan once against
    the tape's sidecar view (`Emit.with_sidecar`), so its plan notices reach
    `notice_sink` once per call; the plan is the mode's unit of validation, and
    `tables` decides only which units' specs are returned. Compiles the plan
    (`build_source_query_specs`) with every base read shadowed by the tape's relations
    (`shadow_base_relations`):
    - a `state` or `junction` unit's spec is its full-export render under the plain
      wrap, which derives only the relations the unit reads;
    - the event log's spec is `build_event_log_window_sql(..., log_from_sim_time)`:
      the log numbered over every row the tape at `at_sim_time` gives and kept from
      `log_from_sim_time`, each kept row with its whole-tape `id`, under the
      materialized wrap (its arms read a source kind's truncated records relation at
      many sites; a plain CTE would re-derive it at each).
    Then runs the elected-key check (`check_source_elected_keys`) once over the plan's
    selected units against the tape's `base_relations`, so its `elected-key-duplicate`
    notices follow the plan notices. Every returned spec carries `write_mode='create'`;
    a caller that delivers windows sets its own write modes.

    Args:
        emit: The open physical emit.
        config: The export config (mode: source).
        anchor: The resolved wallclock anchor.
        election: The resolved key-election view.
        at_sim_time: The inclusive position the tape is truncated at (ns). Any int:
            at or past the branch's `slice_at` the tape is the whole emit in value;
            below its first event instant (a negative value included) the tape is
            empty, so every state and junction table and the log are empty. A
            window [0, 0) compiles at -1.
        log_from_sim_time: The event log keeps the rows whose `event_sim_time` is at
            or after this instant; 0 keeps every row (shaped `state`), a window's
            `start_ns` keeps the window's events (the windowed compile).
        notice_sink: Receiver for the plan notices, then the elected-key notices,
            each once.
        tables: The output table names to return (set semantics), or None for every
            unit. Each must be an output table of the plan (both callers validate
            first); an unknown name fails an `assert`.

    Returns:
        One QuerySpec per selected unit, plan order, the event log last.

    Raises:
        ExportError: The single-branch guard, or a source business rule for the plan
            at this position.
        TemporalClassUnavailableError: A consulted column's temporal pair is
            unavailable (non-conformant emit).
        RunDatabaseError: The elected-key check's aggregate fails (propagated).
    """
```

```python
def build_windowed_source_query_specs(
    emit: "Emit",
    config: "ExportConfig",
    anchor: "EffectiveAnchor",
    election: Election,
    window: "Window",
    notice_sink: "NoticeSink",
    *,
    tables: "Collection[str] | None",
) -> list[QuerySpec]:
    """The source mode's windowed compile: the horizon compile at the window's end.

    Signature unchanged. Returns
    `build_source_horizon_specs(emit, config, anchor, election, window.end_ns - 1,
    window.start_ns, notice_sink, tables=tables)` with `write_mode` set per spec:
    'append' on the spec whose `event_log` is True (the plan's event-log unit, the
    one construction site that sets it), 'replace' on every other spec — the
    delivery classes `source_window_delivery` reports at `tables()`. Every spec's
    SQL, order and fields, and the notices and their order, are identical to the
    baseline's (claim 20). `_compile_at` is gone (folded into the horizon compile).

    Raises:
        As `build_source_horizon_specs`.
    """
```

### Phase 1: shaped `state(T)` over a source shape (`src/fabulexa_forge/playback/shaped.py`)

```python
class ShapedPlayback:
    def state(
        self,
        at_sim_time: int,
        tables: "Collection[str] | None" = None,
    ) -> tuple[ShapedTable, ...]:
        """Signature, gates, delivery ('snapshot' on every table), the calendar and
        supplement handling, and the dimensional path unchanged.

        Over a source shape, the selected declared tables are the source mode's
        horizon compile at T with the log kept from instant 0:
        `build_source_horizon_specs(emit, config, anchor, election, at_sim_time, 0,
        notice_sink, tables=<the selected declared names, or None>)`, each spec
        materialized as `ShapedTable(name, 'snapshot', ...)`. Each table equals the
        previous `state(T)`'s, row for row (the doc's § Why the tables equal today's);
        the ask now delivers the plan notices, then one `elected-key-duplicate` per
        affected unit and key, exactly as `window(..., T + 1)` over the same selection
        does. A source shape's `state` never refuses for data.
        """
```

`_compile_state_specs` keeps only the dimensional branch's job (a source shape no longer
reaches it, so it is renamed or inlined as the implementer finds clearest; its docstring
loses the stale sentence that the elected-key guard "executes against the truncated
view"). `_rewrite_specs_base_relations` is deleted, with its `apply_base_relations` import:
its one caller is gone. The module docstring's account of `state()` over a source shape is
rewritten to name the horizon compile. `tests/exporters/test_base_relations.py`'s one use
of `_rewrite_specs_base_relations` rewrites through `shadow_base_relations` over each spec,
the same wrap, its assertions unchanged.

### Phase 3: the conformance sweep (`tests/_support/`)

```python
# tests/_support/conformance_sweep.py — a pytest plugin, registered in
# tests/conftest.py's pytest_plugins beside _support.port_ledger.

def record_written_emit(dest: Path) -> None:
    """Note an emit the fixture builder has just written.

    Called by `write_emit` as its last statement (`sidecar_builder.write_emit`'s only
    change). Records `dest.resolve()` with the node id of the test whose setup or
    call is running (pytest's `PYTEST_CURRENT_TEST`), so an emit a module- or
    session-scoped fixture writes is attributed to the first test whose setup
    builds it. Outside a test (an import-time build, a script) it records nothing.

    Args:
        dest: The emit directory `write_emit` wrote.
    """


def pytest_configure(config: pytest.Config) -> None:
    """Register the two markers.

    - `conformant_emits`: every emit `write_emit` writes for a test carrying it is
      validated after the test body passes.
    - `nonconformant_emit(checks=frozenset[str], reason=str)`: the test's subject is
      an emit with a defect; both keyword arguments are required (a missing one is a
      usage error that fails the test).
    """


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Generator[None, object, object]:
    """After the body of a `conformant_emits` test passes, validate its emits.

    For each emit recorded for `item` (its setup's and its call's, the module- and
    session-scoped ones it built included) that still holds `run.duckdb` and
    `base.json`, takes `failing_checks` (`_support.conformant`), after the body ran
    (a hand-edit the body made is seen). The test fails with an `AssertionError`
    naming each emit and its failing checks with their messages when:
    - an emit fails a check and the test carries no `nonconformant_emit` marker;
    - with the marker, an emit fails a set other than exactly `checks`;
    - with the marker, no recorded emit fails exactly `checks` (a stale marker).
    An emit with no failing check always passes. A body that failed is reported as
    it failed; no validation runs. Emits not written by `write_emit` (a `corrupt`
    output, a sliced or copied emit) are not recorded and not swept.
    """
```

Coverage: `tests/playback/conftest.py` (new) adds `conformant_emits` to every item it
collects whose path is under its own directory; each of the four reconstruction files
(phase 4) sets `pytestmark = pytest.mark.conformant_emits`.

### Phase 3: playback's data builder writes the capacity block's seeds (`tests/playback/_data_fixtures.py`)

`build_data_emit` keeps its signature and appends, to the history rows it passes to
`write_positional_emit`, the creation seeds of the capacity block the adapter declares on
each collection owner: one `history` row per owner record per tracked capacity column at
the record's own `created_sim_time`, with the block's declared creation value. Seeds of
author-declared tracked properties stay scenario data in each test (the creation value is
the scenario's choice). `_scenario.build_full_scenario` drops any explicit capacity seed
the builder now writes (no duplicate `history` row).

## Phases

Every phase: pre-commit on the touched files; the phase gate below; a review that lists
each file of the diff it read and cites, for each claim of the phase, the deciding test by
file and line. Source files are read in full: phase 1's read set is `engine.py` (427
lines) and `shaped.py` (958); phase 3's is `conformance_sweep.py`, `sidecar_builder.py`'s
`write_emit` (the one changed function, with every function it calls on the changed
path), `_data_fixtures.py`, `_scenario.py` and `tests/playback/conftest.py`. A test file
over about 500 lines may be read as its diff hunks plus every function they touch, and the
review says so. An approval without that list is re-run, not counted. Report gate minutes
in the phase note. Every phase writes its note in `~/.claude/handoffs/playback/for-fold/`
(`shaped-state-and-fixtures-p<N>.md`): before and after for each change visible to loom, a
student or an author, or "none visible" and why. Every phase that adds or renames a test
file runs `tests/test_version_literal_hygiene.py` with its area suites.

Every agent prompt carries the RULES traps and agent rules:
- never a bare base-format version literal in a test or source file (compare against
  `SUPPORTED_BASE_FORMAT_VERSION`); record ids like `"v1"` / `"v2"` trip the hygiene test
  too;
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
- never write ~/projects/leos_claude_starter or ~/projects/fabulexa_composite; never
  write the real bundles under `~/.cache/forge-control/emits/` (read-only inputs).

`tests/playback/golden/`, `tests/exporters/streaming/golden/`,
`tests/exporters/streaming/test_duplicated_record_events.py` and
`tests/derivations/golden/` are byte-identical to `baseline_sha` at every phase end
(`git diff <baseline_sha> -- <paths>` empty). The golden fixtures (the golden scenario,
the spanning fixture, the bed world) are already conformant, so no rebuild moves a golden;
a golden that changes is a defect in the phase, never a regenerated expectation. If one
must move, the phase stops and names each moved line and its cause before going on.

Area-suite minutes, shuffled, on the parent tree (main checkout at `baseline_sha`,
measured by the planner): `tests/exporters/source tests/incremental` 2.6 (827 tests);
`tests/exporters/dimensional` 0.9 (727); `tests/derivations` 1.2 (448);
`tests/playback` 2.4 (456); full `make check` about 23 (sprint 2's last).

### Phase 1: The source horizon compile

**Delivers:** claims 18, 19 and 20, and the memory fix's synthetic evidence.
`build_source_horizon_specs`; the windowed compile on it, SQL unchanged; shaped
`state(T)` over a source shape on it; the two weak shaped-state tests that live in
`test_shaped_state.py` made able to fail.

**Steps:** `source → author (1 file) → author (1 file)`.
1. **source** — first, before any `src` edit, run the demo's `--capture` on the
   unmodified tree to write `demos/phase_1_windowed_baseline.json` (every windowed source
   spec's fields for the digest's fixtures and windows, below), and run
   `test_state_log_peak_stays_near_its_one_shot` (written first, in this step) at the
   baseline to record its failing figure. Then the two contracts above, the shaped
   change, the `test_base_relations.py` rewrite and the demo.
2. **author** — `tests/exporters/source/test_horizon_compile.py`.
3. **author** — `tests/playback/test_shaped_state.py` (claims 18, 19, the two weak tests).
   Steps 2 and 3 have disjoint files and may run in parallel.

**Contracts:** `build_source_horizon_specs`, `build_windowed_source_query_specs`,
`ShapedPlayback.state` (source path).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/source/engine.py` |
| Modify | `src/fabulexa_forge/playback/shaped.py` |
| Modify | `tests/exporters/test_base_relations.py` |
| Create | `tests/exporters/source/test_horizon_compile.py` |
| Modify | `tests/playback/test_shaped_state.py` |
| Create | `docs/sprints/shaped-state-and-fixtures/demos/phase_1_horizon_compile.py` |
| Create | `docs/sprints/shaped-state-and-fixtures/demos/phase_1_windowed_baseline.json` |

**Tests** (`tests/exporters/source/test_horizon_compile.py`, new):
- At T inside the tape with `log_from_sim_time = 0`: the log spec's rows are the one-shot
  export's log rows through T, row for row, `id` included and dense 1..n; every spec
  carries `write_mode='create'`; the log is last.
- `log_from_sim_time = S`: the log rows are exactly the `log_from_sim_time = 0` log's rows
  whose `event_sim_time ≥ S`, each with the same `id`; an event at S is kept.
- A negative `at_sim_time` and one below the first event instant: every table and the log
  have zero rows, typed; the only notices are the plan's.
- One call opens exactly one truncated tape, at `at_sim_time` (spy on
  `open_truncated_tape`, as `test_windowed_compile_opens_the_end_horizon_only` does).
- The conflicting-copy spanning emit with `keys: {customer: record_index}`: the
  `elected-key-duplicate` notice comes after every plan notice, once per call; with
  `tables` naming only units that render no `customer` surface, no elected-key notice.
- The windowed compile equals the horizon compile at `(end_ns − 1, start_ns)` field for
  field except `write_mode`, which is 'append' on the log and 'replace' elsewhere, for
  windows including `[0, 0)` and one ending past `slice_at`.

**Tests** (`tests/playback/test_shaped_state.py`):
- **Claim 18.** `state(T)` over a source shape equals a reference restated in the test
  (the previous path: `open_truncated_tape` at T, `build_source_plan` over
  `emit.with_sidecar(tape.sidecar)`, `build_source_query_specs`, `apply_base_relations`
  of each spec) table for table, row for row: spanning conformant at T ∈ {0, 5, 20, 30,
  50, 60, 99, 100, 150}; spanning conflicting-copy at {0, 20, 50, 100}; the bed world's
  `source-event-log` recipe at {0, 49, 50} and its `slice_at` (empty log at the first
  three); the state-test emit's source shapes at {0, 5, 12, 15, 100}. The spanning source
  shape is the one `tests/exporters/source/test_spanning_export.py` exports (every table
  and an event log over every kind). The log is the one-shot export's leading prefix,
  `id` included (`test_state_event_log_is_the_full_exports_exact_leading_prefix_id_included`
  stays).
- **Claim 19.** On the conflicting-copy spanning emit with `keys: {customer:
  record_index}`, at T ∈ {0, 5, 30, 50, 99, 100, 150}: each `state(T)` ask delivers
  exactly one `elected-key-duplicate`, and the ask's notice list (code and message, in
  order) equals `window(max(0, T − 20), T + 1)`'s over the same selection. On the
  conformant spanning emit, `state(T)` delivers no `elected-key-duplicate`. Mutant
  (killed): the horizon compile without its `check_source_elected_keys` call.
- **Memory.** `test_state_log_peak_stays_near_its_one_shot`: on the wide emit
  (`write_wide_fold_emit`, 40 records, 12 tracked properties, 20 changes each, seed 7, as
  `test_windowed_log_peak_stays_near_its_one_shot`), the SQL `state(199)` executes for the
  log (captured by spying on the head's `emit.query_arrow`), measured with
  `measure_query_peak` on one thread, is at most 7.5× the one-shot log spec's. The
  docstring records the baseline figure (probed by the planner: 1,424,1xx,xxx /
  21,889,024 = 65.06; the step records the exact bytes) and the after figure (probed
  5.27). Mutant (killed): the horizon compile's log under the plain wrap
  (`materialized=False`).
- **Weak test 1.** `test_state_re_emits_compile_notices_to_the_bound_sink`: over a shape
  whose compile gives a notice on every ask (the state-test emit's source shape:
  `capacity__retiring` is slice_only, so `slice-only-column-omitted`), the notices of
  the second ask equal the first ask's, both non-empty (`received[a:b] ==
  received[b:c]`, `b > a`). Its `>=` assertions go. Mutant (killed): `state` delivering
  its plan notices on the first ask only.
- **Weak test 2.** `test_declared_but_empty_at_t_0`: asserts what its name says — at a T
  where a declared table has no rows yet, `state(T)` still answers it as a typed zero-row
  table with the full export's columns. If no table of the state-test emit's dimensional
  shape is empty at any T ≥ 0, the test moves to a shape and emit where one is (the fk-hop
  emit, whose target is created at 50, or a table over a kind created after 0) and is
  renamed for the T it uses. Mutant (killed): `state` dropping zero-row tables.
- Every existing `test_shaped_state.py` test passes unchanged in its assertions
  (bridging theorem, interior-T oracle, per-class consequences, fk hop).

**Demo:** `phase_1_horizon_compile.py`: `--capture PATH` writes the windowed digest; with
no flag it recomputes the digest and prints `windowed specs identical: N of N` against
`phase_1_windowed_baseline.json` (exit 1 on any difference), then on the spanning
fixtures prints, per T, `state == reference` per table and the `elected-key-duplicate`
counts of `state(T)` and `window(T − 20, T + 1)`, then the wide emit's state-log peak
ratio. The digest's fixtures and windows: the spanning source shape over windows
`[0, 0)`, `[0, 20)`, `[20, 50)`, `[50, 100)`, `[100, 10_000)` and the whole tape, with
`tables=None` and one two-table selection; the bed world's `source-event-log` recipe over
its daily windows; the state-test emit's two source shapes over `[0, 12)` and `[12, 101)`.
A reviewer can re-run `--capture` from the main checkout (still at `baseline_sha`) and
diff.

**Gate:** `uv run pytest tests/exporters/source tests/incremental tests/playback
tests/exporters/test_base_relations.py tests/test_version_literal_hygiene.py -q` (about
5 min) while developing, then `~/.claude/handoffs/control2/gate make
check` (the horizon compile is a shared surface: the incremental driver calls it; about
23 min). Goldens unchanged.

### Phase 2: Shaped state measured on security-logs and nhs

**Delivers:** the memory answer (Sprint decision 13) on the finished code, before the
fixture phases; and the kit's item-4 `state` script, self-tested.

**Steps, in order (real runs only after the self-test passes):**
1. Under `~/.claude/handoffs/playback/real-emit/` (created here; phase 5 completes it):
   `kit.py` (shared: opens every DuckDB connection with `threads=4` and
   `memory_limit='3GiB'`, the defaults stated, never inherited; computes horizons so
   `T + 1` is an event instant, Sprint decision 14) and `item4_state.py <bundle> <shape>
   <T|half|slice_at>`: `open_shaped_playback`, one `state(T)` ask over every table, every
   table materialized; one JSON line with per-table row counts, the log's row count, the
   notice codes and counts, and a sha256 of every table. Check: the log's rows are the
   one-shot export's leading prefix, `id` included (one-shot read from a full export the
   script runs in the same process, after the measured ask).
   `configs/` holds the shapes: security-logs `docs/examples/security-logs/source.yaml`
   (read from the worktree), nhs Doc 5's `init --mode source` proposal copied from
   `~/.claude/handoffs/streaming-mixer-and-stream-playback/real-emit-runs/configs/nhs/source-init.yaml`
   with a header naming that source (the nhs example `source.yaml` does not load: plan
   section 5's).
2. `selftest.sh` (phase 2's part): `item4_state.py` on the synthetic spanning emit with
   its source shape at `half` and `slice_at`, against the in-repo answer; the horizon
   chooser asserting `T + 1` is an event instant; mutants killed: (a) the leading-prefix
   check comparing ids only, (b) the horizon chooser returning an event instant as T.
   Every synthetic peak recorded.
3. The four real runs, once each, through sprint 1's `measure/run.sh` (`gate --exclusive`,
   `/usr/bin/time -v`, `timeout 300`, THP recorded; `--forge` this worktree,
   `--wall-bound 60`, `--results ~/.claude/handoffs/playback/real-emit/results.tsv`):
   `s3-sl-state-half`, `s3-sl-state-slice`, `s3-nhs-state-half`, `s3-nhs-state-slice`.
4. The phase note: each peak, wall, THP and check verdict beside the probe's figure.
   A peak at or over 4 GiB goes to control with the table and options before any later
   phase depends on it (it is an escalation: it would reopen decision 4); a time over
   60 s is reported to control with its cause.

**Demo:** `phase_2_state_real_emit.py`: runs `selftest.sh`'s phase-2 part and prints its
verdicts, then the four `s3-` lines of the kit's `results.tsv` beside the probe's figures.

**Files:**
| Action | File |
|--------|------|
| Create | `docs/sprints/shaped-state-and-fixtures/demos/phase_2_state_real_emit.py` |

**Gate:** the self-test with its mutants killed (a few minutes), then the four runs once
each (about 1 min of runs, plus the full one-shot export inside each `slice_at` run). No
repo code change.

### Phase 3: The conformance sweep and playback's emits

**Delivers:** claim 22 for `tests/playback`: the sweep, the builder's capacity seeds,
every inline emit conformant or marked; the third weak shaped test; the dangling
citations in `test_selection.py`.

**Steps:** `source → migrate (fan-out, 7 files) → migrate (fan-out, 5 files)`.
1. **source** — `tests/_support/conformance_sweep.py`, `write_emit`'s one call,
   `tests/conftest.py` registration, `tests/playback/conftest.py`, the sweep's own test,
   `_data_fixtures.py`'s capacity seeds, `_scenario.py`, `_shaped_fixtures.py` (weak test
   3's fixture change), the demo. After this step most `tests/playback` files fail the
   sweep; that is expected.
2. **migrate (fan-out)** — rebuild each file's inline emits on conformant data:
   `test_events.py`, `test_stream_head.py`, `test_stream_seek.py`, `test_selection.py`,
   `test_shaped_selection.py`, `test_shaped_supplements.py`, `test_snapshot.py`. Change:
   "every emit this file writes passes C1–C20 under the sweep: author tracked properties
   get their creation seed at the record's `created_sim_time` (scenario data, a value the
   test's meaning fixes); a records cell of a tracked property equals its latest
   pre-slice `history` value (C6); a zero-row emit gains one record per declared kind,
   seeds included (C8, Sprint decision 11); an emit whose defect is the test's subject
   keeps it under `@pytest.mark.nonconformant_emit(checks=..., reason=...)`". An
   expectation that moves because the data now carries seeds or the latest value (for
   example a capacity column's `c` after-image from `null` to `"1"`) is updated and named
   in the file's report with its cause; a test's assertion never weakens.
   `test_selection.py` also repoints its three "stream-playback sprint spec § Seam-side
   placement" citations (near lines 866, 887 and 907) to
   `docs/architecture/stream-playback.md` § Boundary.
3. **migrate (fan-out)** — mark the negative emits:
   `test_copy_order.py`, `test_tier1_queries.py`, `test_shaped_state.py`,
   `test_shaped_corrupted_bundle.py`, `test_shaped_window.py`. Change: "a test whose emit
   is deliberately non-conformant (a repeated `record_id`, the truncated-tape oracle, an
   unmarked corrupted copy) carries `nonconformant_emit` naming exactly the checks it
   breaks, its reason the defect the test is about; any other emit it writes is
   conformant". `test_shaped_window.py` also fixes weak test 3 against step 1's fixture
   change.

**Contracts:** the sweep plugin and markers; `build_data_emit`'s seeds.

**Files:**
| Action | File |
|--------|------|
| Create | `tests/_support/conformance_sweep.py` |
| Create | `tests/_support/test_conformance_sweep.py` |
| Modify | `tests/_support/sidecar_builder.py` |
| Modify | `tests/conftest.py` |
| Create | `tests/playback/conftest.py` |
| Modify | `tests/playback/_data_fixtures.py` |
| Modify | `tests/playback/_scenario.py` |
| Modify | `tests/playback/_shaped_fixtures.py` |
| Modify | `tests/playback/test_events.py` |
| Modify | `tests/playback/test_stream_head.py` |
| Modify | `tests/playback/test_stream_seek.py` |
| Modify | `tests/playback/test_selection.py` |
| Modify | `tests/playback/test_shaped_selection.py` |
| Modify | `tests/playback/test_shaped_supplements.py` |
| Modify | `tests/playback/test_snapshot.py` |
| Modify | `tests/playback/test_copy_order.py` |
| Modify | `tests/playback/test_tier1_queries.py` |
| Modify | `tests/playback/test_shaped_state.py` |
| Modify | `tests/playback/test_shaped_corrupted_bundle.py` |
| Modify | `tests/playback/test_shaped_window.py` |
| Create | `docs/sprints/shaped-state-and-fixtures/demos/phase_3_conformance_sweep.py` |

**Tests** (`tests/_support/test_conformance_sweep.py`, new, through `pytester` as
`tests/_support/test_port_ledger.py` does):
- A `conformant_emits` test writing a conformant emit (the spanning fixture) passes.
- One writing a seedless emit fails, and the failure names `C11` and `C13` and the emit.
  Mutant (killed): the hook not installed (the run passes).
- `nonconformant_emit(checks={"C2", "C17"}, reason=...)` on the conflicting-copy spanning
  emit passes; with `checks={"C2"}` it fails (a set other than exactly the named one);
  on a conformant emit it fails (stale marker); a marker missing `reason` fails.
- A module-scoped fixture emit is validated once, with the first test that builds it.
- A failing body is reported as its own failure, with no sweep message.
- A test without `conformant_emits` writing a seedless emit passes (the sweep is opt-in).
- An emit edited by the body after `write_emit` is judged as edited.

**Tests** (rebuilt files): every test in the 12 migrated files passes under the sweep; the
list of moved expectations, each with its cause, is in the phase note. **Weak test 3**
(`test_records_fact_windows_on_last_mutation_sim_time`): the shaped test emit's shipment
gets a `last_mutation_sim_time` distinct from its `created_sim_time` (the comment's 1,
backed by a conformant change at 1), and the test asserts the row lands in the window
holding that instant and not in the one holding its creation. Mutant (killed): windowing
`fact_shipment` on `created_sim_time`. Every other shaped test whose expectation moves
with the fixture is named.

**Demo:** `phase_3_conformance_sweep.py`: builds a conformant and a seedless emit in a
temp dir, prints the sweep's verdict on each through `failing_checks`, then runs
`uv run pytest tests/playback -q` and prints its summary line and the count of
`nonconformant_emit` markers with their check sets.

**Gate:** `uv run pytest tests/playback tests/_support tests/test_version_literal_hygiene.py
-q` (about 3 min plus the sweep's cost, which the phase reports) while developing,
then `~/.claude/handoffs/control2/gate make check` (`tests/_support` and the fixture
builder are shared surfaces; about 23 min plus the sweep's cost on `tests/playback`).
Goldens unchanged.

### Phase 4: The four reconstruction files conformant

**Delivers:** claim 22's last part: `tests/derivations/test_state_at.py`,
`tests/derivations/test_state_at_end.py`, `tests/derivations/test_truncated_records.py`
and `tests/exporters/dimensional/test_windowing.py` (`docs/architecture/playback.md`
§ Forward constraints' seedless-emits constraint) run under the sweep on conformant emits.

**Steps:** `source → migrate (fan-out, 4 files)`.
1. **source** — `tests/derivations/_fold_emits.py` gains
   `creation_seeds(kind: str, records: Sequence[tuple[str, int]], values: Mapping[str,
   str | None]) -> list[dict[str, object]]`: one `history` row per `(record_id,
   created_sim_time)` per named tracked property, at the record's own
   `created_sim_time`, with the creation value the caller gives (scenario data, the
   doc's decision 15). `test_state_at.py` and `test_state_at_end.py` both need it (their
   `fold_type` declares `status` tracked and most of their emits carry no row for it at
   creation). `write_fold_emit` itself writes nothing new, so its other importers
   (`tests/derivations/test_fold_identity.py`, `test_fold_keywords.py`,
   `test_fold_row_grain.py`, `test_row_state_events.py`,
   `tests/exporters/dimensional/test_windowed_compile.py`,
   `tests/exporters/source/test_windowed_event_log.py`,
   `tests/playback/test_bounded_read.py`, `test_identity_surfaces.py`) see no change.
   Then the demo.
2. **migrate (fan-out)** — the four files: each sets `pytestmark =
   pytest.mark.conformant_emits` and rebuilds its emits as phase 3's step 2 says (seeds
   as scenario data; C6 records cells; a zero-row emit gains its rows; the C7 partial
   reference group in `test_truncated_records.py` made whole). An emit whose defect is the
   test's subject (the duplicated spanning target, C2/C17; a history value that does not
   cast, if the test is about that) keeps it under `nonconformant_emit`, named. Moved
   expectations named with causes.

**Files:**
| Action | File |
|--------|------|
| Modify | `tests/derivations/_fold_emits.py` |
| Modify | `tests/derivations/test_state_at.py` |
| Modify | `tests/derivations/test_state_at_end.py` |
| Modify | `tests/derivations/test_truncated_records.py` |
| Modify | `tests/exporters/dimensional/test_windowing.py` |
| Create | `docs/sprints/shaped-state-and-fixtures/demos/phase_4_reconstruction_files.py` |

**Tests:** every test in the four files passes under the sweep (probe at baseline: 55 of
63 emits non-conformant: `test_state_at.py` 20 of 22 — C11/C13 seeds, C6, C8;
`test_state_at_end.py` 14 of 14; `test_truncated_records.py` 15 of 20 — C13/C17/C6/C7,
and 2 deliberate C2/C17; `test_windowing.py` 6 of 7 — zero-row C8, one C13 that is the
test's subject: `test_key_on_property_without_temporal_attributes_refused` strips the
temporal pair on purpose). Every importer of `_fold_emits.py` passes.

**Demo:** `phase_4_reconstruction_files.py`: runs the four files and prints their summary
line and each `nonconformant_emit` marker with its checks and reason.

**Gate:** `uv run pytest tests/derivations tests/exporters/dimensional
tests/exporters/source tests/playback tests/test_version_literal_hygiene.py -q` (about
6 min; `_fold_emits.py` reaches all four). No shared surface (`tests/_support` and the fixture
builder are unchanged here); the sprint-end `make check` follows.

### Phase 5: The real-emit kit

**Delivers:** the kit control runs the real-emit check from (the cut's § What sprint 3
leaves), every script self-tested on a synthetic emit of the same shape with a killed
mutant, and `COMMANDS.md`. No real-emit run in this phase beyond the shape-load check.

**Steps:**
1. Scripts under `~/.claude/handoffs/playback/real-emit/`, beside phase 2's `kit.py` and
   `item4_state.py`, each one JSON line per call, each DuckDB connection capped
   (`threads=4`, `memory_limit='3GiB'`); peaks through sprint 1's `measure/run.sh`
   (`--results` the kit's own `results.tsv`):
   - item 1 `item1_events.py <bundle> <atom>`: `events(None, None)` over one record atom,
     one membership atom, or `host` + `host.roles__bound`; checks: event count = the
     fold's row count (an SQL count over the bundle, independent of forge's fold; joins
     plus non-`NULL` leaves for a membership); `seq` 1..n gapless (reuse `measure/checks.py`);
   - item 2 `item2_seek.py <bundle> <selection> <T|quarter|half|three_quarters>`:
     `seek(T)` (snapshot, then the whole tail) and `snapshot(T)`; check: tail's first
     `seq` = 1 + the SQL count of events ≤ T;
   - item 3 `item3_algebra.py <bundle> <selection> <T1> <T2>`: `snapshot(T2) =
     snapshot(T1) ⊕ events(T1 + 1, T2 + 1)`, records and memberships, `leave` matched on
     `(record_id, join_index)`;
   - item 4 `item4_window.py <bundle> <shape> <T>`: `window(T − slice_at/10, T)`, every
     table; `item4_state.py` from phase 2; shapes in `configs/`: security-logs
     `source.yaml` and `dimensional.yaml`, nhs Doc 5's `source-init.yaml` and
     `dimensional-init.yaml` (each with a header naming where it came from);
   - item 5 `item5_marked.py <bundle> <corrupted_bundle>`: `configs/item5-schema-drift.yaml`
     (a `schema_drift` dropping `host.prop__zone`, a constant author property, and
     `host.roles__bound`'s `elem__run`); opens the selection naming both on the corrupted
     bundle (counts each notice by code and site), on the clean bundle (no notice), and on
     a copy of the corrupted bundle with `forge_corruption` removed from its `base.json`
     (expects `PlaybackError`); the copy is made under the kit's scratch, never in place;
   - item 6 `item6_copies.py <bundle> <copies_bundle>`: `configs/item6-copies.yaml` (the
     probe's `sl-copies.yaml`: Doc 6's duplicates-only host config, a mutation-mode
     `duplicate_rows` on `prop__name` (`typo`) and a `mutate_cells` on `prop__breadth`);
     `events` over `host` twice and `snapshot(T)` twice: byte-identical runs; n·(1 + U +
     D) per duplicated host (reuse `measure/expect.py`); copies at one instant in
     after-image order with consecutive `seq` (`measure/checks.py`'s `CopyOrder`); hosts
     whose copies differ only in `prop__breadth` give identical events;
   - item 7 `item7_determinism.py`: item 1's `host` events, item 2's `seek(slice_at/2)`
     and item 4's `state(slice_at/2)` on both shapes, run twice, hashes equal;
   - `check_shapes.py`: loads each `configs/` shape with `load_export_config` and opens it
     with `open_shaped_playback` over its bundle (sidecar-only; no row read), once,
     through `gate --exclusive`; expected: security-logs source 8 tables, dimensional 18;
     nhs source 11, dimensional 19 (the planner's probe on `baseline_sha`).
2. `selftest.sh`: every script on a synthetic emit of the same shape (the spanning fixture
   for tier-1 items and item 4's source shape; the spanning conflicting-copy variant and
   the bed world corrupted by `corrupt` for items 5 and 6, as sprint 1's `measure/`
   self-test does), each with at least one mutant killed: item 1 the SQL count counting
   `NULL` leaves; item 2 the seek-tail count with `<` for `≤` (at a T where it differs);
   item 3 a `leave` matched on payload instead of `(record_id, join_index)` (fed the
   spanning fixture's equal-row pair or a hand-made tape); item 4 window's start bound off
   by one; item 5 the notice counter ignoring the site label; item 6 the copy check
   accepting descending order; item 7 a hash over the event count only. Prints `N PASS,
   M KILLED`, `SELFTEST OK`, rc 0.
3. `COMMANDS.md`: for each item 1–7 and `state(slice_at)`, the command (with the run
   labels and horizons control uses), the expected result, and the bound (peak < 4 GiB at
   four threads and the 3 GiB limit, THP recorded; time 30 s / 5 s / 60 s as the doc's §
   Real-emit bounds says); the bundles' paths; how to make items 5's and 6's corrupted
   bundles (`fabulexa-forge corrupt` into the kit's scratch, through `gate --exclusive`);
   the horizons (computed by `kit.py` so `T + 1` is an event instant, printed by
   `kit.py horizons <bundle>`); the item 4 shape provenance; the self-test's expected
   output.

**Demo:** `phase_5_real_emit_kit.py`: runs `selftest.sh` and prints its verdict lines,
then `check_shapes.py`'s line per shape, then `COMMANDS.md`'s item list.

**Files:**
| Action | File |
|--------|------|
| Create | `docs/sprints/shaped-state-and-fixtures/demos/phase_5_real_emit_kit.py` |

**Gate:** the kit's self-test with every mutant killed; `check_shapes.py` once through
`gate --exclusive`. No repo code change.

## What Doesn't Change

- Shaped `window()` for both modes, shaped `state(T)` over a dimensional shape, `tables()`
  and every shaped gate and `PlaybackError` message: unchanged. The dimensional engine
  and `apply_base_relations` (dimensional's own path) are untouched.
- The incremental driver (`incremental/driver.py`): it keeps calling
  `build_windowed_source_query_specs`, whose output is unchanged; the source full export
  (`export_source`, `build_source_query_specs`, `build_event_log_sql`,
  `build_event_log_window_sql`, `check_source_elected_keys`, `source_window_delivery`):
  unchanged.
- Tier 1 (`open_playback` and every module but `shaped.py`), the stream head, its seek and
  render, `fabulexa-forge stream`: no `src` change.
- The truncated tape builders, the derivations folds, the reader (its C8 included).
- The streaming adapter `tests/exporters/streaming/_helpers.py` stays seedless; the stream
  goldens and `tests/derivations/golden/` stay byte-identical.
- `tests/_support/` beyond phase 3's plugin, its test and `write_emit`'s one call; the
  sweep is opt-in, so no suite outside `tests/playback` and the four files changes
  behaviour.
- The port ledger: no `playback` key; no entry added or removed (a test the sprint makes
  pass that was ledgered would be read, removed and named; none is expected).

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/exporters/source/engine.py` | P1: `build_source_horizon_specs`; the windowed compile on it; `_compile_at` folded in |
| `src/fabulexa_forge/playback/shaped.py` | P1: source `state(T)` on the horizon compile; `_rewrite_specs_base_relations` deleted; docstrings |
| `tests/exporters/test_base_relations.py` | P1: `shadow_base_relations` in place of the deleted helper |
| `tests/exporters/source/test_horizon_compile.py` | P1: the horizon compile's contract |
| `tests/playback/test_shaped_state.py` | P1: claims 18, 19, the memory test, weak tests 1–2; P3: negative marker on the oracle |
| `docs/sprints/shaped-state-and-fixtures/demos/phase_1_*` | P1: demo and the baseline windowed digest |
| `docs/sprints/shaped-state-and-fixtures/demos/phase_2_state_real_emit.py` | P2: demo |
| `tests/_support/conformance_sweep.py`, `tests/_support/test_conformance_sweep.py` | P3: the sweep and its test |
| `tests/_support/sidecar_builder.py` | P3: `write_emit` records its emit |
| `tests/conftest.py`, `tests/playback/conftest.py` | P3: plugin registration; playback's coverage |
| `tests/playback/{_data_fixtures,_scenario,_shaped_fixtures}.py` | P3: capacity seeds; weak test 3's fixture |
| `tests/playback/{test_events,test_stream_head,test_stream_seek,test_selection,test_shaped_selection,test_shaped_supplements,test_snapshot}.py` | P3: conformant inline emits; `test_selection` citations |
| `tests/playback/{test_copy_order,test_tier1_queries,test_shaped_corrupted_bundle,test_shaped_window}.py` | P3: negative markers; weak test 3 |
| `docs/sprints/shaped-state-and-fixtures/demos/phase_3_conformance_sweep.py` | P3: demo |
| `tests/derivations/{_fold_emits,test_state_at,test_state_at_end,test_truncated_records}.py`, `tests/exporters/dimensional/test_windowing.py` | P4: conformant emits under the sweep |
| `docs/sprints/shaped-state-and-fixtures/demos/phase_4_reconstruction_files.py` | P4: demo |
| `docs/sprints/shaped-state-and-fixtures/demos/phase_5_real_emit_kit.py` | P5: demo (the kit is outside the repo) |

## Sprint end

`~/.claude/handoffs/control2/gate make check` once on the final committed tree (the
port-ledger check and the acceptance gate; about 23 min plus the sweep's cost). Report
anything it caught that a phase gate missed, and every phase's gate minutes (for TRIAL.md).
`git diff <baseline_sha> -- tests/playback/golden tests/exporters/streaming/golden
tests/derivations/golden tests/exporters/streaming/test_duplicated_record_events.py` is
empty. The delivery check maps claims 18, 19, 20 and claim 22's sprint-3 part to their
deciding tests by file and line, or lists a gap; the memory answer to phase 2's
`results.tsv` lines; the kit to its self-test output. The for-fold notes name every change
visible to loom, a student or an author. Delete the sprint's scratch (outside the kit).

## Sprint decisions

Recorded by RULES § Deciding: options, why the others lost, what would change the call.

1. **The horizon compile is `build_source_horizon_specs`; the windowed compile is a thin
   caller that keeps its signature.** `_compile_at`'s body becomes the entry point with
   `(at_sim_time, log_from_sim_time)` in place of a `Window`; the elected-key check and the
   `tables` filter move in with it; `build_windowed_source_query_specs` calls it at
   `(end_ns − 1, start_ns)` and sets the write modes. Options: (a) shaped `state` calls
   `build_windowed_source_query_specs` with `Window(0, T + 1)`, as the probe's prototype
   did: lost, because `state` would build a window it does not have, carry a
   window's `index` and `label`, and undo the window's write modes, and the doc's entry
   point would not exist; (b) drop the windowed function and have the driver and shaped
   `window()` call the horizon compile and set write modes themselves: lost, because two
   callers would restate one delivery rule and the driver would change for no gain.
   *Would change the call:* a third windowed caller with different delivery classes.
2. **The windowed caller reads the write mode off `QuerySpec.event_log`.** The horizon
   compile returns specs, not plan units, so `source_window_delivery(unit)` is not at hand.
   `event_log` is set at exactly one site, the plan's event-log unit, so the mapping is the
   same fact. Options: return `(unit, spec)` pairs (lost: widens the entry point's return
   for one caller); change `source_window_delivery` to take a spec (lost: `tables()` has
   units at open and compiles nothing). *Would change the call:* a second append-class
   source unit.
3. **Claim 18 is decided against a reference restated in the test, not goldens.** The
   previous path is five calls (tape, plan over the view, compile, plain rewrite), so the
   test keeps it as an oracle and compares at many T on four emits, every run. Options:
   capture today's `state(T)` tables as goldens before the change (lost: freezes a mid-term
   surface into files, covers only the T captured, and is weaker than a live oracle on
   every fixture); rely on the bridging theorem and the interior-T oracle alone (lost:
   they do not pin interior-T equality to the previous answer). *Would change the call:*
   the reference becoming too slow on fixtures (it is the path that took 1.4 GB on the wide
   emit; the claim-18 fixtures are small).
4. **Claim 20 is decided by SQL identity, captured at the baseline.** The windowed
   compile's specs are compared field for field (SQL text included) with a digest the
   source step writes before touching `src`; identical SQL is identical output on every
   emit. Options: hash the incremental driver's drips on fixtures (lost: weaker than SQL
   identity and slower; the source and incremental suites and the full check already run
   the drips); a delegation test only (lost: tautological after the refactor). *Would
   change the call:* a change that needs different windowed SQL, which this sprint does
   not make.
5. **The memory fix gets a DuckDB-metric test on the SQL `state(T)` actually runs.**
   RULES § Evidence asks for a metric test that fails before the fix. The planner probed
   it at the baseline: on the 40-record wide emit, `state(199)`'s log peaks at about
   1,424 MB on one thread (65.06× the one-shot log); the horizon compile's at 115 MB
   (5.27×, the figure the windowed test pins). The test reuses the windowed test's 7.5
   limit and `measure_query_peak`, and captures the SQL from the head rather than
   compiling it itself, so it fails on the old path and on the plain-wrap mutant.
   *Would change the call:* none.
6. **Claim 19 asserts the exact count as well as equality with `window()`.** Both paths
   now run one compile, so "equals `window()`" alone would pass if the check were dropped
   from the shared compile. The test asserts exactly one `elected-key-duplicate` per ask on
   the conflicting copy (the doc's probe figure) and the notice list's equality with
   `window(T − 20, T + 1)`'s.
7. **The fixture sweep observes emits, not builders.** `write_emit` records each emit it
   writes with the running test's node id; a plugin validates them after the body of every
   `conformant_emits` test passes. Options: (a) a parametrized test over named builders,
   the cut's wording: lost, because the failing emits are inline (built in the test body
   with test-specific data) and no builder list reaches them; (b) `assert_conformant` at
   each of the 100+ build sites: lost, because a new test can forget it and the probe found
   exactly such forgotten emits; (c) scanning each test's `tmp_path`: lost, because
   module-scoped fixture emits live elsewhere and attribution breaks under shuffled full
   runs; (d) monkeypatching a builder internal from the plugin: lost to an explicit
   one-line call in `write_emit`, which a reader can find. The sweep is opt-in by marker,
   so suites outside playback and the four files are unaffected. *Would change the call:*
   control wanting the sweep on every suite (then it becomes the default and a ledger of
   non-conformant suites is needed).
8. **An emit whose defect is the test's subject stays, under a marker naming exactly the
   checks it breaks.** The copy-order tests (a repeated `record_id`: C2, C17), the
   truncated-tape oracle (C12), an unmarked corrupted copy (C11), a stripped temporal pair
   (C13) are negative fixtures by design; making them conformant would delete what they
   test. The marker states the checks and the reason; a set that drifts or a marker that
   goes stale fails. This reads claim 22 as "conformant, or a named negative fixture";
   the doc is corrected to say so. Options: exempt any emit written with a builder
   `Defect` (lost: two declaration mechanisms, and `Defect` names a structural change,
   not the conformance checks it breaks). *Would change the call:* none.
9. **The capacity block's creation seeds are written by playback's data builder; author
   properties' seeds by each test.** The doc's decision 15 keeps the streaming adapter
   seedless (its goldens are Doc 5's evidence) and asks for seeds as scenario data. The
   capacity block is declared by the adapter with fixed creation values, so its seeds are
   a fact of the declaration, written once in `build_data_emit` rather than restated in
   every test (most of `test_events.py`'s 18 seedless emits fail only on these). An author
   property's creation value is the scenario's choice, so each test writes it. Options:
   every seed explicit in every test (lost: boilerplate the reader must check against the
   adapter in each test); seeds in the adapter (lost: the doc's decision 15).
   *Would change the call:* the adapter being given seeds for streaming's own reasons.
10. **The three weak shaped tests are the triage reviewer's shaped ones.** Its fourth note
    (`test_atoms_unique_duplicate_membership`) is a selection test that sprint 1's rename
    already reached; it is not reworked here. Weak test 3 needs a fixture change in
    `_shaped_fixtures.py`, a shared playback fixture, so it lands in phase 3 under the
    sweep rather than in phase 1.
11. **A zero-row emit gains its rows rather than an exemption.** The reader's C8 fails a
    trunk with no data row ("declared in sidecar branches but absent from data"); the
    contract's C8 text constrains only the `fork_path` values present. Nine sidecar-only
    test emits hit it. A fixture that mirrors a real emit has rows, and a test that reads
    only the sidecar is unaffected by one, so the emits gain a record per kind; the C8
    strictness goes to control as a finding (the reader is not this sprint's). Options:
    mark them `nonconformant_emit(checks={"C8"})` (lost: it calls a well-formed emit
    defective); relax C8 here (lost: a reader change outside this doc, visible to
    `fabulexa-forge validate` users). *Would change the call:* control ruling the
    validator right, in which case nothing here changes.
12. **Phase order: horizon compile, then its measurement, then fixtures, then the kit.**
    The measurement depends only on phase 1 and is the one result that could escalate, so
    it runs second; the fixture rebuild touches tests sprint 2 rewrote and needs the
    phase-1 test file settled; the kit is outside the repo and last, so its scripts meet
    the finished code. Options: the kit with the measurement (lost: delays the escalation
    signal behind the largest outside-repo work).
13. **The memory answer.** Phase 1 removes the out-of-memory path by construction (the log
    under the materialized wrap, one tape) and proves it on a synthetic metric; phase 2
    measures `state` at ½ and at `slice_at` on both real emits, once each, against the
    probe (security-logs 2.03 / 3.36 GiB; nhs 1.10 at ½). nhs at `slice_at` was never
    measured; the probe's nhs curve (0.86, 1.10, 1.35 GiB at ¼, ½, ¾) puts it near
    1.6 GiB. A breach goes to control with the table and options (decision 4's "would
    change the call").
14. **The kit's horizons put an event instant at `T + 1`.** `kit.py horizons <bundle>`
    takes, for each fraction f of `slice_at`, the largest event instant `e ≤ f·slice_at`
    and returns `T = e − 1`, so the `seq`-offset check can kill a `<` / `≤` mutant (the
    doc's note; the probe's first T missed it). The self-test asserts the property on the
    spanning fixture. Options: fixed fractions (lost: the probe's miss).
15. **The kit's item 4 shapes.** security-logs: the repo's `docs/examples/security-logs/
    {source,dimensional}.yaml`, read from the worktree. nhs: Doc 5's `init` proposals,
    `source-init.yaml` and `dimensional-init.yaml`, copied from
    `~/.claude/handoffs/streaming-mixer-and-stream-playback/real-emit-runs/configs/nhs/`
    with a header naming that source, because the nhs example `source.yaml` does not load
    (`source.tables.5.sub_types`, plan section 5's). The planner opened all four on
    `baseline_sha` (8, 18, 11 and 19 tables); `check_shapes.py` repeats it on the finished
    code.
16. **Every DuckDB connection the kit opens is capped.** Sprint 2's membership check opened
    a second connection at DuckDB's own defaults; the kit's `kit.py` opens every
    connection with `threads=4` and `memory_limit='3GiB'` stated, so a check's own query
    cannot exceed the bound the forge call under test is held to.
