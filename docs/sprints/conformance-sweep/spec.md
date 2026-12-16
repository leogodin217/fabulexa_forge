# Sprint: conformance-sweep (batch C, second part)

## Purpose

Every emit a test writes is one the engine could write, or the test says which check it breaks. Today only `tests/playback` and 13 other files are held
to that, so elsewhere a test can pass on data no real bundle holds. From here on a new test is covered without asking.

**Finding** (vault): test emits outside playback and four derivation files are not checked for conformance.
**Tier: standard** (policy.md, 2026-12-15). Tests and test support only: no file of `src/` changes.
**Why its own sprint:** it does not fit `qa-hygiene` (215 min). It shares no file with it, so the two can be built side by side or in either order.

## What was measured at planning

Two runs of the whole suite on main 71d6289d (13,006 passed), with a plugin outside the repo that validated every emit and failed no test:

| | Emits | Validation, core-seconds | Added to `make check` at 12 workers |
|---|---|---|---|
| Today's opt-in | 468 | 209 | (already paid) |
| Every emit, as the sweep works now | 4,485 | 2,055 | **+154 s, +29%** |
| Every emit, with this sprint's two rules | 5,179 written, about 1,000 validated | 371 | **+14 s, under 3%** |

The machine was shared; seconds on a quiet one are lower, the ratio holds. The two runs wrote different numbers of emits because each worker builds its own
copy of a session fixture. The two rules:
- An emit written with `defect=` says already that it is broken. 1,606 of the emits are such, nearly all the reader's negative fixtures, and cost half the time.
- One worker validates the same emit once. 2,548 emits repeat one it has seen.

**What fails:** 577 tests in 62 files, through 60 writers. The emit of a shared fixture counts for whichever test ran first, so a phase may meet a test or a
file more than its list; it fixes it.

| Suite | Tests that fail | Files | Mostly | Estimate, with gate and review |
|---|---|---|---|---|
| the mechanism | | 2 | | 35 min |
| root files, config, compare, writers, companion, recipes, datasets, integration, qa | 0 | 0 | | 0 |
| reader | 26 | 8 | the subject is the defect; `origin_number` on a listed row | 20 min |
| corrupters, base, source, `_support` | 25 | 10 | markers; the decision kind's four columns | 15 min |
| derivations | 114 | 12 | the decision kind's columns; creation seeds; deliberate ties | 30 min |
| exporters, the files of no one mode | 51 | 4 | one world whose subject is an unreadable value: markers | 15 min |
| incremental | 50 | 2 | two builders whose `history` names no column | 15 min |
| dimensional | 169 | 16 | the decision kind's columns; creation seeds | 70 min |
| streaming | 142 | 10 | creation seeds, test by test; the shared writer cannot add them | 50 min |

Four causes make up nearly all of it: no creation seed (C11, C13); `engine__decision` without the columns the contract requires (C18); a `records` cell that
disagrees with `history` (C6); a reference to no record (C17), which is most often the test's subject.

The plugin, and the failure message of each writer's emits (`msgs.txt`), are in `~/.claude/handoffs/conformance-sweep/planning/`.

## Scope

**Capabilities touched:** the fixture builder and its sweep: on for every test, with named exceptions.

**Not included:** emits that `write_emit` did not write (a `corrupt` output, a sliced or copied emit); the reader's refusal of a zero-row trunk (C8), a
separate finding; `docs/architecture/README.md` § Inputs and fixtures and `playback.md`, which describe the opt-in (the fold; notes to
`~/.claude/handoffs/conformance-sweep/for-fold.md`).

## Step 0: merge main (5 min)

`git merge origin/main`, then `uv sync --all-extras`; again before Phase 4.

## Files shared with the sessions beside this one

S4 C (`typoed-references`) changes none of the 62 files. Two places meet:

| File | S4 C | This sprint | Who adapts |
|---|---|---|---|
| its nine new test and support files (`test_mistyped_*`, `test_orphan_slips.py`, `test_history_orphans.py`, `test_zoned_values.py`, `mistyped_world.py`, `host_world.py`, ...) | creates them | covered as soon as both are on main | whoever merges second: run them, then a seed or a marker. S4 C first: this sprint's Phase 4 |
| `tests/_support/spanning.py` | a history row | not edited; its callers get markers | nobody |

`reader/conformance.py` (S4 C's Phase 5) renames a constant and changes no check. ff-world-readmes and the docs folds share nothing with this sprint.

## Breaking Changes

Inside the test tree only. The `conformant_emits` marker goes, with its 13 uses and playback's conftest. `record_written_emit` takes the written rows and the defect.

## Success Criteria

1. Every emit `write_emit` writes for a test is validated after the test passes, unless it was written with `defect=`. No list of exceptions is left.
2. A test on a deliberately broken emit names exactly the checks it breaks, and why.
3. No test's expectation is weakened. A count that a seed row moves is re-derived, and the review lists each.
4. `make check` takes at most 5% longer than before the sprint, measured once (§ Sprint end).

## Contracts

```python
# tests/_support/conformance_sweep.py

UNREADABLE: Final[str] = "unreadable"
"""The id a `nonconformant_emit` marker names for an emit the reader refuses to open."""

def record_written_emit(
    dest: Path,
    *,
    rows: Mapping[str, Sequence[Mapping[str, object]]],
    defect: Defect | None,
) -> None:
    """
    Note an emit the fixture builder has just written.

    Records the resolved directory with the running test, whether it was written with a defect, and what identifies its content: the sidecar's bytes
    and the rows given. Also the size and time of change of both files, so a later edit by hand is seen. Outside a test it records nothing.

    Args:
        dest: The emit directory.
        rows: The rows the builder wrote, as it was given them.
        defect: The named defect it applied, or None.
    """

def failing_emits(
    emits: Sequence[WrittenEmit], expected: frozenset[str] | None
) -> dict[Path, frozenset[str]]:
    """
    The emits that fail a check, with the checks each fails.

    An emit written with a defect is left out unless the test carries a marker (`expected` is not None). An emit no longer holding both files is left
    out. An emit the reader refuses to open fails `UNREADABLE`. The verdict on an emit with no defect and no edit since it was written is kept for
    the process, and every later emit of the same content takes it. Validation runs under the environment variables the session started with: a test that
    sets an invalid `FABULEXA_FORGE_DUCKDB_THREADS` is about the variable, and must neither fail the sweep nor leave its verdict to a later test.

    Args:
        emits: The emits recorded for one test.
        expected: The checks its marker names, or None.

    Returns:
        Each failing emit, in the order written, mapped to its failing check ids.
    """
```

- `WrittenEmit` is the record of one emit. `sweep_verdict` and `expected_checks` keep their rules; a stale marker still fails.
- The call hook judges every test, not only marked ones, but those in `_OUTSIDE`: a frozenset of test files, relative to the repo root, that Phases 1 to 3
  shrink and Phase 4 deletes. It holds files, so a new file is covered from the first day.
- An emit that a module- or session-scoped fixture builds belongs to whichever test runs first, so a marker cannot name it. If it is broken on
  purpose, write it with `defect=Defect("<what is wrong>")`, or build it per test.

```python
# tests/_support/sidecar_builder.py
def decision_columns(kinds: Sequence[str]) -> tuple[dict[str, object], ...]:
    """
    The value columns the contract requires of `engine__decision`: the lifecycle, its run, and the any-kind subject with its identity siblings.

    Args:
        kinds: The kinds the subject may name.

    Returns:
        The column entries, constant and untracked, in the contract's order.
    """
```

A matching helper gives a row's cells with every one NULL or given. The spanning world's own declaration uses it. `write_emit` adds nothing by itself: a
seed or a cell is data, and the fixture writes it.

## How a failing emit is fixed (every migrating agent gets this)

1. Read what the test is about. If the defect is not its subject, make the emit conformant:
   - no seed: one `history` row per tracked property and record, at the record's own `created_sim_time`, with its first value;
   - C6: the records cell is `history`'s last value; C7: an id and its index are both set or both NULL;
   - C18: `decision_columns`; C19: `origin_number` is NULL on a listed row; C11 on a missing column: declare the property, or drop the rows if nothing reads them;
   - C17, C10: give the reference its target row.
2. If the defect is the subject (an orphan, a copy of a record, a tie, an unreadable value, a truncated tape, a check's own negative), mark the test
   `nonconformant_emit(checks={...}, reason="...")` with the exact set. In a parametrized test, mark the parameters that are broken.
3. A seed may add an event, a version or a notice. Re-derive the expected value from the new rows and report it. Never loosen an assertion, and never edit
   `src/`. A test that shows a real defect of the product on conformant data is a finding: stop and report it.

## Phases

### Phase 1: on by default, and the suites that are nearly clean (70 min)

**Cause:** coverage is something each suite asks for.
**Delivers:** the new rules; every suite swept but the files Phases 2 to 4 own; reader, corrupters, base, source and `_support` clean.
**Demo:** one conformant, one seedless, one `defect=`, one unreadable emit: the sweep's verdict on each, and one validation for three equal emits.
**Steps:** source → migrate (fan-out, 17 files).

| Action | File |
|--------|------|
| Modify | `tests/_support/conformance_sweep.py` |
| Modify | `tests/_support/test_conformance_sweep.py` |
| Modify | `tests/_support/sidecar_builder.py` |
| Modify | `tests/_support/test_sidecar_builder.py` |
| Modify | `tests/_support/spanning.py` |
| Delete | `tests/playback/conftest.py` |
| Modify | `tests/derivations/{test_truncated_records,test_state_selection_fold,test_journey,test_state_at_end,test_state_at,test_tape_end_snapshots,test_translated_order,test_reconciliation,test_unreadable_history,test_state_selected_at}.py`: the marker line |
| Modify | `tests/exporters/dimensional/{test_closing_versions,test_windowing,test_value_fk}.py`: the marker line |
| Modify | the 17 files of the migrate step (`state.yaml`) |
| Create | `docs/sprints/conformance-sweep/demos/phase_1_default.py` |

**Tests** (through `pytester`, as the file has them):
- An unmarked test that writes a seedless emit fails and names the emit and its checks; in a file of `_OUTSIDE` it passes.
- An emit with `defect=` passes unmarked; with a marker it is judged, exactly.
- An emit the reader refuses: fails unmarked as `unreadable`, passes under `checks={"unreadable"}`.
- Three equal emits, one validation; a different row, a second one; an emit edited by hand after it was written is validated on its own and fails; a defect's
  verdict is never reused.
- A marked emit, a stale marker, a wrong set, a failing body: as today.
- A test that sets an invalid thread count and writes a conformant emit passes, first or after an equal emit (12 reader tests do this today, and an
  earlier form of the two rules judged them by test order).
- `decision_columns`: an emit with it passes C18. The spanning world's bytes do not change, so no golden moves.

### Phase 2: derivations, incremental and the shared exporter files (60 min)

**Cause:** the same gap, in the suites that fold and drip. **Delivers:** 213 tests on conformant or named emits; 17 files out of `_OUTSIDE`.
**Demo:** the suites' files under the sweep, with the count of markers and their checks.
**Steps:** source (the two shared writers, the demo) → migrate (fan-out, 17 files).

| Action | File |
|--------|------|
| Modify | `tests/derivations/_fixtures.py` |
| Modify | `tests/derivations/_fold_emits.py` |
| Modify | `tests/_support/conformance_sweep.py` |
| Modify | the 17 files of the migrate step (`state.yaml`) |
| Create | `docs/sprints/conformance-sweep/demos/phase_2_folds.py` |

**Tests:** the migrated files; `tests/derivations/golden/` unchanged; a new `_OUTSIDE` without the 17 files.

### Phase 3: dimensional (70 min)

**Cause:** the same gap, in the largest suite. **Delivers:** 171 tests; 17 files out (`tests/exporters/test_base_relations.py` goes here: it borrows `test_fk.py`'s writer).
**Demo:** as Phase 2's, for this suite.
**Steps:** migrate (fan-out, 17 files; `test_fk.py` with `test_base_relations.py`, and `test_election_fk.py` with `test_selection.py`, in one agent each).

| Action | File |
|--------|------|
| Modify | `tests/_support/conformance_sweep.py` |
| Modify | the 17 files of the migrate step (`state.yaml`) |
| Create | `docs/sprints/conformance-sweep/demos/phase_3_dimensional.py` |

**Tests:** the migrated files; no golden moves; the review lists every changed expectation with its reason.

### Phase 4: streaming, the end of the list, cleanup (80 min: 50 + 30)

**Cause:** the same gap, in the streams; then nothing is outside. **Delivers:** 142 tests; `_OUTSIDE` deleted; S4 C's new files clean if it has merged.
**Demo:** a new test file with a seedless emit fails with no set-up.
**Steps:** migrate (fan-out, 10 files) → source (`_OUTSIDE` deleted, S4 C's files, the findings).

| Action | File |
|--------|------|
| Modify | `tests/_support/conformance_sweep.py` |
| Modify | `tests/_support/test_conformance_sweep.py` |
| Modify | the 10 files of the migrate step (`state.yaml`) |
| Create | `docs/sprints/conformance-sweep/demos/phase_4_streams.py` |

`write_positional_emit` gains nothing: each of its callers writes its own seeds. A stream's create already stands at `created_sim_time`, so a seed there
folds into it; a test that counts `history` rows re-derives its count.

**Tests:** the migrated files; the test for `_OUTSIDE` goes with it; the whole suite covered. Cleanup, time-boxed at 30 min (11%): the phase reviews' small findings.

### Sprint end (not a code phase), 25 min

1. Merge main if it moved. One whole-diff review that reads every file; the delivery check of the four criteria.
2. The cost: the last gate's pytest time against a run of the baseline commit on the same machine state, once each, under `gate`. Over 5%: report
   with the numbers; over 50% is fixed here (policy.md § Performance).
3. `Control session: READY FOR CI <sha>`.

**Total: 310 min** (5 + 70 + 60 + 70 + 80 + 25). **One planned handoff, after Phase 2.**

## Predicted moves

None outside `tests/`: no export, README, manifest, stream, notice, recipe or golden. A test's expected value moves only where a seed or a target row
was added to its own emit. `.test_durations` is left as it is; shard balance moves by a few seconds.

## Agent rules (every agent prompt carries these)

- Navigation is cclsp-first (`.claude/worker-protocol.md`); a hook blocks symbol-shaped grep over `.py`. A timeout at server start is indexing: retry once.
- § How a failing emit is fixed, in full.
- Run only the files you touched, plus pre-commit on them; never a whole suite or `make check`. The phase gate runs that once, after the review's fixes. After a
  fix: `uv run pytest --lf -q`, then the gate once. Read pytest's summary line before any commit. Suites run shuffled; never `-p no:randomly`.
- Before its edit an agent takes its file out of a local copy of `_OUTSIDE`; the phase's one edit of the real list is the runner's. Two agents never write one file.
- `tests/_support` is under mypy. Never write a bare base-format version literal. No sprint, phase or decision references in `tests`.
- Stop your own gated run with plain `kill <pid>`; never by pattern. `rm` only a literal path or `"${VAR:?}"` set in the same command, never chained after
  another command. Never `flock` the gate's lock files. No push, tag or stash.
- A phase review lists each file of the diff it read, every marker added with its reason, and every expectation changed; without that list it is re-run.

## Sprint decisions

1. **On by default, with a list that shrinks, not one suite opting in at a time.** The finding proposed opt-in per suite and the default last. A list of files gives
   the same steps, covers every new test from Phase 1, and needs no conftest per suite. *Would change it:* a suite that cannot be made clean; none is in sight.
2. **`defect=` is a declaration.** Considered: a marker on each such test too (hundreds, and impossible for session-scoped fixtures). Who then proves what a
   negative fixture breaks? Its own test: for the reader's variants, `test_conformance_structural.py` names each clause.
3. **Verdicts are kept per worker, not shared between workers.** Sharing would save at most another 15 s of core time per worker and needs a lock and a cleanup rule.
4. **`unreadable` is a name a marker can give.** Considered: skipping an emit that does not open. A fixture that is broken by accident would then pass.
5. **Seeds stay the fixture's data.** A builder that adds them would hide the row a test must reason about; the sprint that built the sweep ruled the same.
6. **The sweep is worth its time with the two rules, not without.** +29% on every gate and CI shard would be the price of finding nothing new on most days.

## What Doesn't Change

- `src/`, `contract/`, `tools/`, `docs/examples/`, recipes and every golden.
- The checks themselves and `_support/conformant.py`. `write_emit`'s refusals.
- The tests that already pass under the sweep, but for the marker line.

## Module Changes Summary

| File | Change |
|------|--------|
| `tests/_support/conformance_sweep.py` and its test | every test judged; `defect=` left out; verdicts kept; `unreadable` |
| `tests/_support/sidecar_builder.py` and its test, `spanning.py` | `decision_columns`; the new call |
| `tests/playback/conftest.py` | deleted |
| 13 files with the old marker | the marker line |
| 61 more test files and 2 shared writers | conformant emits, or a named defect |

## Findings at planning

| Finding | Size | Proposed |
|---|---|---|
| Ten fixtures declare `engine__decision` without columns the contract requires | small | Phases 1-3, through `decision_columns` |
| The reader's C8 refuses a zero-row trunk, beyond the contract (named in the vault finding) | filed already | not here; only deliberate extra-branch emits fail C8 now |

## Visible to authors and consumers

None.
