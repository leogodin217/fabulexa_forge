# Sprint: forge-fixes

Plan `finish`, fast follow. Standard tier, no plan session. Branch `forge-fixes`, cut from main `460e9e84`.
Two correctness findings from loom's Cascade board, the small findings revendor-20 left, and three problems
the nightly review's trial reproduced. One cause a phase.

## Phase 1: range and `--next` bounds across a clock change

**Cause.** `incremental.windows._instant_to_ns_offset` subtracts two aware datetimes that carry the same
`ZoneInfo` object. Python then subtracts their wall clocks and ignores the offsets, so between Portland's
November and March changes a bound counted from a PDT start lands an hour early: `--to 2025-12-07T00:00:00`
on Cascade ends at 23:00 PST on the 6th. `parse_range` (`--from/--to`) and `derive_window` (`--next`
calendar windows) both use it.

**Search for the same fault** (every place that turns a wall clock into an offset, or subtracts two
datetimes): `render_ts`, Debezium's epoch, `_pinned_timestamptz_offset_sql`, `anchor._localize` and the
reading guide's coverage line already work in UTC or render from it; playback asks, slices and cursors take
nanoseconds, never a wall clock; the generated calendar is a run of dates, with no instant. Only
`_instant_to_ns_offset` subtracts local datetimes.

**Fix.** Subtract the two instants in UTC, in integer microseconds (no float). The same shortcut (Python
returns a datetime unchanged from `astimezone` to its own tzinfo) hid a skipped hour in `_localize_strict`: an
`--from/--to` bound in March's skipped hour was refused as "ambiguous"; it round-trips through UTC now and is
refused as not existing.

**Wall-clock hours that do not map to one instant** (as forge already resolves them, unchanged):
- An author's `--from/--to` bound in an hour that happens twice (01:30 on 2025-11-02 in Portland) is
  ambiguous; one in an hour that never happens (02:30 on 2026-03-08) does not exist. Both are refused
  (`IncrementalRangeInvalid`), as `base_date` is.
- A `--next` boundary is a civil midnight forge derives, not author input: a midnight that happens twice
  takes the first; a midnight in a skipped hour takes the first instant after it (fold 0). Portland never
  meets either; America/Havana changes at midnight and meets both.

**A drip already begun under the old bounds.** Its windows after the November change ended an hour early;
the next window under the new bounds starts an hour later than the last one ended (an hour of rows never
sent), or, for a drip that began in winter and crossed March, an hour earlier (an hour sent twice). So the
drip fingerprint gains the bound rule for an anchored drip: a drip begun before this fix refuses its next
window with `IncrementalFingerprintMismatch`, whose message now names the rule, and the author starts it
again into a fresh target. A sim-time drip (no anchor) converts no wall clock; its fingerprint is unchanged.

**Tests.** `tests/incremental/test_windows.py`: ranges and daily windows across both Portland changes
equal the UTC elapsed time; ambiguous and skipped bounds refused; Havana's midnight boundaries resolved.
A new fixture world, `tests/_support/clock_change_world.py` (rows placed in the last hour before a PST
midnight, in both 01:30s of November and either side of March's skipped hour): `--to 2025-12-07T00:00:00`
holds the 23:30 invoice of the 6th; a monthly drip delivers every row once. `test_fingerprint.py`: a cursor
written under the old fingerprint refuses, naming the rule; a sim-time fingerprint does not change.

**Predicted moves.** A ranged or `--next` export of an anchored world whose window bound lies across a
clock change (none in forge's goldens: the spanning world's anchor is UTC). The cursor file of every anchored drip (its fingerprint): `drip-source` in
`tests/integration/golden/clean_identity/spanning.json` and `spanning-rejoin.json`, and any anchored drip
the nightly runs. No whole export; no data file of a drip that crosses no clock change.

## Phase 2: one rendering on three paths

**Cause, as found.** The finding's ranged export rendered `changes` instants as nanoseconds; its whole
export, of the full config, rendered them as wall clocks. Checked on the clock-change world: with the same
config both paths write `"issued_at":[null,"2025-12-06 23:30:00"]`. A log takes an instant's rendering from
the declared table that elects it (`render: {prop__issued_on: {instant: timestamp}}` on `invoices`); the
finding's ranged run used a config trimmed of `invoices`, so both of its paths would have written
nanoseconds. Not a range-path fault.

**Fix.** None predicted. The guard the brief asks for: the same rows from a whole export, a range and a
drip, compared cell by cell, for source, dimensional and base, on the clock-change world. A difference it
finds is fixed here.

**Tests.** `tests/incremental/test_three_paths.py`: per mode, a drained monthly drip equals the whole
export (DuckDB, every table, every cell); a range across a clock change writes, as CSV text, exactly the
whole export's rows of that range (the appended tables: log, facts) and, ending at the tape's end, its
replaced tables equal the whole export's.

**Predicted moves.** None.

**Found building it.** All three paths agree cell for cell. One difference of another kind: a range or drip orders a
delivered table by its columns in declared order (`compose_window_delta_sql`), a whole export orders a type-2
dimension by record and version start, so where a later version holds a smaller value the two list the same rows in
different orders. Not a rendering difference; changing either order moves every dimensional range and drip. Proposed
as a finding, not fixed here; the test compares rows as multisets and says why.

**Open, for control (not built here).** A log-only config cannot render an instant inside `changes`: the
election lives only on a declared table. Loom's trimmed config met this. Whether a log source should take
its own `render` is a grammar question.

## Phase 3: small, each with its test

a. **The playback seam has no type for an ask it cannot answer.** An ask whose statement fails (DuckDB's
   memory limit) raises `RunDatabaseError`, which loom may not import. Fix: `PlaybackRefused` on the
   seam; every ask (tier-1 `events` / `snapshot` / `seek` and the snapshot/position reads, tier-2 `window` /
   `state`, stream `events` / `seek`) raises it, chained from the reader's or exporter's error, for an ask
   forge cannot answer; `PlaybackError` stays the caller-contract violation. Documented in
   `docs/migrations/loom-base-format-20.md` and `docs/architecture/playback.md`.
b. **C17, C19 and C20 skip an undeclared identity column** (`fork_path`, `record_id`) where decision 7 of
   revendor-20 says they fail on a table with rows. Fix: `_columns_declared` before `_catalog_ready`, as
   C10/C18/C24 do. Test: `TestUndeclaredColumn` gains these checks' identity reads.
c. **Coverage gaps of revendor-20's review (items 5, 6):** `_bound_literal`'s edge branches; C25's oracle
   body and C18's oracle paths. Measured on the whole suite first; a test only where nothing decides the
   branch. Measured (branch coverage over phase 1's gate run, `a051f18f`, 14,524 tests): `_bound_literal`
   missed four branches (a non-finite bound, a float bound on DOUBLE, an integer bound past every double, an
   integer `max` a double rounds up), now decided by `TestC24::test_bound_a_value_meets_as_the_bound_itself`;
   C18's oracles missed one line (a decision entry without `prop__lifecycle` on the bindings emit), now
   `test_c18_decision_entry_lacking_its_lifecycle_declares_once`; C25's oracle body is covered and its one
   missed line, the guard for a keyed kind with no table or no key columns, is unreachable through `corrupt`
   (it refuses a non-conformant source; drift never touches `presentation_id`), so no test.
d. **The nightly review's trial:** `DateDimensionConfig.bounds_are_strings` takes `'86400'` as 1970-01-02
   (fix: a bound is `YYYY-MM-DD` exactly); `_bound_literal` clamps a `max` below every BIGINT to -2^63, so
   -2^63 passes it (fix: clamp the upper side one below); an fk into an author table named `dim_date`
   without a `date_dimension` block: rerun with today's fixture helper, fixed if it still crashes.

**Predicted moves.** None. `validate` verdicts move only on emits that drop an identity column's entry
(none published) or carry a `max` below every BIGINT.

## Gates

Each phase: `flock -o ~/.claude/handoffs/control2/forge-suite.lock ~/.claude/handoffs/control2/gate make
check` (12 workers). Nothing under the gate from 01:20 until the nightly ends. At the end, once, under
`gate --exclusive`: Cascade's first 100 days with main's `source.yaml`, `--from 2025-12-05T00:00:00 --to
2025-12-07T00:00:00`, which must hold the 23:00 batch of the 6th.
