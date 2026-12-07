# Doc 7 step-0 triage: playback

This triage ran before Doc 7's `/arch-design`. Doc 7 is the last port of base format 15.
It covers `src/fabulexa_forge/playback/`:

- tier 1: the selection surface, `events`, `snapshot` and `seek`;
- tier 2: shaped `window` and `state`;
- the stream head and render surface, which Doc 5 already ported.

Playback is forge's library seam and loom's only dependency on forge, so Doc 7 is the
port that loom meets.

The branch `triage/doc7` (from 38a9c33) moved the playback fixtures onto the declaration
builder and removed the ledger entries that now pass. It then classified every in-scope
test that still fails, probed the forward constraints on synthetic emits, consulted loom
(read only) and measured the playback calls on the two real emits. It changes nothing in
`src/`.

## Result

| | Before | After |
|---|---|---|
| In-scope files under `--runxfail` (shuffled) | 38 passed, 126 failed, 37 errors | 160 passed, **41 failed** |
| Port ledger (whole tree) | 168 entries | 46 entries |
| In-scope ledger entries | 163 (+4 demo presets, +1 datasets: section 5's) | 41 (+4, +1) |
| `make check` (whole tree, on 4ac0986) | — | rc 0; 8,590 passed, 42 xfailed (the 41 playback entries and the datasets entry), 19 skipped (the 4 demo presets among them) |

- Before the migration, 121 of the 163 failures stopped at `write_emit(tables=...)` in
  `_fixtures.py` and `_shaped_fixtures.py`. The other 42 stopped because playback could
  not find `membership__patient__team` or `membership__widget__tags`. Those were
  format-13 author collections; the fixtures had already been remapped to
  `capacity__holders` by Doc 5's adapter, but the selections still named the old
  collections.
- 122 ledgered tests now pass and are off the ledger, all in scope (§ Ledger entries
  removed). A reviewer read all 122: each still asserts what its name claims on the moved
  fixtures, and none passes vacuously (§ Ledger entries removed).
- The 41 that remain have **one mechanical cause and two expectation changes behind it**
  (§ Remaining failures). With the selections renamed in a scratch copy, 36 of the 41
  pass. No remaining failure needs a `src/` change.
- **Every forward constraint was confirmed by a probe, and none has a failing test.**
  The causes that need `src/` work were found by probing (§ Forward constraints) and by
  measuring (§ Measurement). They are not visible in the ledger at all.
- The four `test_demo_presets.py` entries and the `datasets` entry are section 5's and
  stay ledgered. The demo-preset tests skip in this worktree, which has no example
  bundles.

## Fixture modules moved

- **`tests/playback/_fixtures.py`** (the sidecar-only selection scenario) now writes a
  zero-row emit from type declarations through `write_emit`. The scenario is unchanged:
  `patient` (constant `name`, tracked `status`, slice_only `notes`), `widget` (constant
  `label`, tracked `count`, slice_only `internal`) and `device` (mints `presentation_id`).
  The two author collections become their owners' `capacity__holders` (decision 1).
- **`tests/playback/_shaped_fixtures.py`** (the tier-2 emits) now writes its three emits
  through `write_emit`, with named rows built by `_support/emit_rows`.
  - The literal column lists, the DDL helper and the hand-written `INSERT`s are deleted.
  - The emits are `build_shaped_test_emit`, `build_state_test_emit` and
    `build_fk_hop_test_emit`.
  - `state_test_table_specs` is replaced by `write_state_test_emit`, which takes rows.
    The interior-T oracle in `test_shaped_state.py` (`_materialize_truncated_emit`) now
    writes its truncated relations through it (decision 3).
  - All three emits pass all 19 conformance checks.
- **`tests/playback/_scenario.py`** (the tier-1 golden scenario) already wrote through
  Doc 5's positional adapter (`tests/exporters/streaming/_helpers.write_positional_emit`).
  Two changes:
  - `full_selection()` now names `capacity__holders`, the collection the adapter maps
    `team` and `tags` to.
  - Each record's capacity block gets its creation seeds, so the emit passes conformance
    (decision 2).
- **`tests/playback/_data_fixtures.py`** is unchanged. It is a thin pass-through to the
  same adapter. Every emit a test builds through it inline (`test_events.py`,
  `test_snapshot.py`, the stream tests) is still seedless where it carries a collection
  (forward constraint 7).
- The out-of-scope playback stream tests (`test_stream_head.py`, `test_stream_render.py`,
  `test_stream_seek.py`, `test_shaped_corrupted_bundle.py`; 68 tests) share `_scenario`.
  All of them still pass.

### Which fixture should carry which playback scenario

- **The tier-1 golden scenario stays its own fixture.** It encodes the canonical-order
  edges: an owner's create coincident with its join, and a leave coincident with the
  owner's delete (p1 at 25). The bed world has neither, because no owner is deleted
  there. But "a patient's capacity holders" reads oddly. The port should recast its two
  collections onto types whose holders make sense, keeping every time and edge.
- **The format-15 surfaces belong on the conformance spanning fixture**
  (`tests/_support/spanning.py`). It already carries what playback has never been tested
  on:
  - lifecycles, a tracked any-kind reference (`engine__queue.head`) and engine kinds;
  - booking collections and roles collections;
  - the named `DUPLICATED_K01_ROW` and `CONFLICTING_K01_ROW` defects.
  Every probe below except the marked bundle ran on it. The port's tests for forward
  constraints 2, 4 and 5 should use it.
- **The bed world should carry what a student meets**: a playback example or demo over
  beds, patients and queue waiters. That is the scenario loom should show. It needs no
  change for the marked-bundle tests either (probe F corrupts it).
- **The shaped fixtures stay as they are.** They exist to put one table in each class
  `tables()` must classify, and they now do so on conformant emits.

## Decisions

1. **The playback fixtures follow the Doc 4–6 mapping rules.**
   - Each kind becomes a listed-origin declared type, and `record_index` becomes dense
     per kind.
   - An author collection becomes its owner's `capacity__holders` on a unit-capacity
     type (a fifo queue, no queue row), with a zero-row `engine__queue` declared because
     `capacity__queue` references it. The element columns carry over verbatim.
   - `member__lead__kind` must declare its kinds, and the old scenario named none. It
     declares `patient`, the owner kind.
   - Options considered:
     - The engine kind's `waiters`. It lost: the owner would have to become an
       `engine__queue` record, which changes the scenario's ids.
     - A separate zero-record owner type, as Doc 6 did for `oncall`. It lost: here the
       owners have records rows (w1, p1, p2) that the scenarios read.
   - What would change the call: the port recasting the tier-1 scenario's collections
     (§ Which fixture), or moving tier-1 tests to the spanning fixture.
   - The rule's side effect is visible in three expectations (cause 2):
     - the owner gains engine-written capacity columns;
     - `capacity__retiring` is slice_only, so a source export of it draws a
       `slice-only-column-omitted` notice;
     - dense `record_index` moves `t2` from 2 to 1.
2. **Every fixture emit the triage writes is conformant, seeds included.** The shaped
   emits and the golden scenario carry creation seeds for every tracked column, including
   the capacity block's three. The tier-2 tests compare a reconstruction against a full
   export, and on a seedless emit a tracked capacity column reconstructs to NULL while its
   records value is 1.
   - This departs from Doc 5's adapter decision 4 (no seeds). It follows forward
     constraint 7's direction: seeds written as scenario data.
   - The seeds are written in `_scenario` and not in the adapter, which is a shared
     surface owned by the stream tests.
   - What would change the call: the port deciding that the adapter itself writes seeds,
     after which `_scenario`'s explicit seeds go.
3. **The interior-T oracle expresses the truncated tape through the builder's `Defect`
   hook.** The truncated tape drops slice_only columns, and the remapped `widget` now has
   one: `capacity__retiring`.
   - `write_state_test_emit(truncated=True)` writes the truncated rows and drops that
     column from the sidecar and the database, through a named `Defect`. A truncated tape
     is not a conformant emit, so the defect hook is the builder's own way to say so.
   - Options considered:
     - Keep writing the oracle's DuckDB by hand. It lost: it bypasses the one
       fixture-emit authority.
     - Fill the dropped column with the physical value. It lost: that is a value the
       truncated tape does not carry, so the oracle would differ from `state(T)` by
       construction.
4. **Test bodies that name `team` / `tags` are left failing, not renamed** (cause 1).
   - Doc 6's triage did the same with its renamed collections.
   - The rename touches the same lines as forward constraint 3 (the 26 positional
     selections), which the port rewrites anyway.
   - The port also decides how a collection is named in a selection (design item 4).
   - The probe applied the rename in place, recorded what it showed, and restored the
     four files with `git checkout`.
5. **The probes and the measurement scripts are scratch, not committed tests.** The
   design decides what each constraint's test asserts. The probes show what today's code
   does.
6. **The real-emit runs used a 6 GiB RSS watchdog that kills by PID.**
   - A scaled synthetic emit (121 records, 100k history rows, 40 properties) cost about
     7 KB per tier-1 event. That projected 6–7 GB for security-logs `host`, and the host
     is shared (15 GB).
   - `systemd-run -p MemoryMax` is not enforced in this WSL, so the cap is a watchdog
     (`cap.py`). It reads the peak from `wait4`'s `ru_maxrss` and was proven by a kill
     at a 300 MB cap on the synthetic emit.
   - No real run reached the cap. The projection was high: the real `host` after-image
     is narrower than the synthetic.
7. **nhs tier 2 ran over Doc 5's `init --mode source` proposal**
   (`~/.claude/handoffs/streaming-mixer-and-stream-playback/real-emit-runs/configs/nhs/source-init.yaml`).
   The published `docs/examples/nhs/source.yaml` still declares the deleted
   `sub_types` key on five tables, so it does not load (cause 9). That run failed at
   config load before reading data, so the second nhs run is the first real reading, not
   a repeat.
8. **The `state(T)` out-of-memory failure on security-logs was diagnosed on a scaled
   synthetic emit, not re-run** (RULES § Evidence). The scaled synthetic emit
   (363k `history` rows, 40 properties) did not reproduce the failure: its `state`
   peaked at 1.09 GiB.
   - So one diagnostic real run per emit asked `state(T)` table by table, in one process
     (`diag_state.py`, run on the spanning fixture first). It named the table on both
     emits: the source event log.
   - That run is a different check from the failed whole-shape run, not a repeat of it.
   - Options considered:
     - Stop at "`state` fails". It lost: the design would start without knowing whether
       reconstruction or the log is at fault.
     - Re-run the whole-shape call with a higher DuckDB limit. It lost: that repeats the
       check and hides the failure behind a raised limit.
   - What would change the call: control ruling a diagnostic run a repeat.

## Remaining failures by root cause

| # | Cause | Count | Example | Where it raises or asserts | Kind |
|---|---|---|---|---|---|
| 1 | Test bodies name the format-13 author collections `team` / `tags` (`MembershipAtomSelection("patient", "team", …)`, `membership_state("patient", "team")`, `_membership()`'s default, the `"widget.parts"` item type). Their tables are now `membership__<owner>__capacity__holders`. | 37: events 17, consistency 8, selection 5, snapshot 6, shaped state 1 | `test_events.py::TestCanonicalOrder::test_full_cross_family_order` | `playback/selection.py:134` `PlaybackError: no membership table for 'patient'.'team'`; `playback/snapshot.py:68` "not in the head's selection"; `test_shaped_state.py:282` | mechanical (with forward constraint 3's rewrite) |
| 2 | Expectations written before an owner carried engine-written columns: the full property set now includes `capacity__units` / `allocated` / `queue`, the record-state column list gains them, and the source export of the remapped `widget` notices `capacity__retiring` (slice_only). | 3 | `test_selection.py::test_properties_none_resolves_full_selectable_set_in_declaration_order` | `test_selection.py:434`; `test_snapshot.py:48` (column order); `test_shaped_selection.py:185` `sink.notices == []` | mechanical expectation, but it rides design item 5 (are engine-written columns in the default set?) |
| 3 | Dense `record_index`: `t2` is 1, not 2. | 1 | `test_shaped_state.py::test_fk_hop_outside_declared_sources_resolves_truncated` | `test_shaped_state.py:420` `[1] == [2]` | mechanical expectation |

Total: 41 (37 + 3 + 1).

**Behind the rename.** With cause 1 renamed in place, 36 of the 41 pass. The five left are
causes 2 and 3 and the `"widget.parts"` item-type literal, which is cause 1 in an expected
value. No code port hides behind the ledger.

**Causes found by probing and measuring.** None of these has a failing test. Each needs
`src/`.

| # | Cause | Evidence | Where | Kind | Forward constraint |
|---|---|---|---|---|---|
| 4 | **Tier-1 `events` and `seek` read the whole tape into Python.** Every selected atom's fold result is read whole (`emit.query`) and held as Python tuples and dicts before the first event is yielded. `record_ids`, the bounds and `seek`'s tail filter in Python afterwards, because `seq` is counted from the tape start. Memory is O(events × after-image width). | security-logs `events(host)` **3.75 GiB**, `seek` **3.71 GiB** (the stream head's seek: 2.79 GiB); synthetic: about 7 KB per event at 40 properties | `playback/events.py:189` and `:314` (`emit.query`), `:398` (the merge over materialized lists) | **code port** (memory, measured) | none |
| 5 | **Shaped `state(T)` over a source shape does not finish on either real emit.** DuckDB runs out of memory at the 3 GiB limit. Asked table by table, every state table reconstructs in under 1 GiB; the source event log (`versions`) fails on both emits. | security-logs: `RunDatabaseError` after 23.7 s, peak 3.76 GiB; nhs: the same after 11.7 s, 3.28 GiB. `window` over the same shapes: 1.91 and 1.06 GiB | `playback/shaped.py:829` (`query_arrow` per table) | **code port** (memory, measured) | none |
| 6 | **The order among a record's conflicting copies is nondeterministic.** Two copies of k01 differing in `segment`: 30 runs of the same `events()` gave 2 distinct orders. The `c` events at 0 and the `u` events at 40 swap between copies, while `seq` stays the same. This breaks the determinism invariant on a corrupted bundle. | probe E2 (spanning + a conflicting-segment defect) | merge key `playback/events.py:214` `(t, class, family, kind, record_id)` over the fold's tied order | **code port** | 2 |
| 7 | **Playback's own selections raise on a marked bundle.** After a `schema_drift` drop of `patient.prop__status` and of `elem__claim` on bed holders, `properties=("status", …)` raises `PlaybackError: kind 'patient' has no property 'status'` and `fields=("claim",)` raises. `None` selections work and expose the renamed `prop__full_name`. | probe F (bed world, `corrupt` CLI) | `playback/selection.py:167`, `:243` | **code port** | 1 |
| 8 | **The any-kind pair splits between the halves.** `snapshot().record_state("engine__queue")` carries `prop__head` and `ref_kind__head` (`k02`, `customer`). The event after-image carries `prop__head: 'o03'` with no kind, so the event stream cannot say which kind q02's head names. | probe B | `playback/events.py:104` (after-image keeps `prop__` only) | **design** | 4 |
| 9 | **Shaped `state(T)` over a source shape skips the elected-key check.** A conflicting copy with `keys: {customer: record_index}`: `window()` draws `elected-key-duplicate`, while `state(100)` and `state(20)` draw nothing over the same data. | probe H | `playback/shaped.py:405` (`_compile_state_specs`, connection-free compile then rewrite) | **design**, then small code | 4 |
| 10 | **`snapshot` ignores the instance axis**, for records and memberships alike. `record_ids={o01}` gives a snapshot of o01, o03 and o02 with an event tail of o01 only. `owner_record_ids={r02}` gives a membership snapshot of r01's rows. | probe D | `playback/snapshot.py:128`, `:166` | **code port** | 5 |
| 11 | **The published nhs source example does not load.** `docs/examples/nhs/source.yaml` declares `sub_types` on five tables, a key Doc 4 deleted. | real run | `docs/examples/nhs/source.yaml` | section 5's examples (not playback) | none |

## Forward constraints

Every constraint in `playback.md` § Forward constraints, plus the ones other docs name for
Doc 7, matched to the causes and to what the probes showed on today's code.

1. **Playback over a marked bundle.** Confirmed (cause 7), no failing test.
   - Playback's own selections raise `PlaybackError` where the rule asks for omission and
     a `column-absent-from-corrupted-bundle` notice.
   - Shaped playback and the stream head follow the rule already, through shared code
     (`test_shaped_corrupted_bundle.py` passes).
   - `None` selections are already correct: they resolve over the bundle's own sidecar.
2. **Playback's order among a record's copies.** Confirmed (cause 6), no failing test.
   - Identical copies give identical events, so their tie is invisible.
   - Conflicting copies reorder between runs.
   - The fold now carries each row once (Doc 6): duplicated k01 gives 2 `c` and 2 `u`
     events, not 4.
   - Playback does not pair consecutive events (no before-image). So
     `with_row_ordinal=True` is needed only if the design adds a change payload.
3. **Positional atom selections in the tests.** Confirmed, no failing test of its own:
   20 positional constructions in `test_events.py` and 6 in `test_snapshot.py`. Loom's
   `tests/test_forge.py` builds one positionally too (§ Loom's surface). Cause 1 sits on
   the same lines.
4. **The any-kind pair from both folds.** Confirmed in both halves, no failing test.
   - The presentation half is cause 8.
   - The elected-key half is cause 9. It contradicts a docstring:
     `_compile_state_specs` says the source plan's guard "executes against the truncated
     view". The probe shows no notice on `state`. The doc's constraint is right and the
     docstring is stale.
5. **`snapshot` ignores `record_ids`.** Confirmed (cause 10), and wider than the
   constraint says: `owner_record_ids` is ignored too.
6. **Playback composes a membership table name.** Confirmed in code
   (`playback/selection.py:130`). On a conformant emit there is no behavioural gap: the
   composed name equals the sidecar's for all nine of the spanning fixture's membership
   tables, including `membership__engine__queue__waiters`. The port moves it onto
   `Sidecar.membership_table` as hygiene. No test can fail on it.
7. **The point-in-time reconstruction tests run on seedless emits.** Confirmed, no failing
   test. The four named files pass (123 tests).
   - **Wider than the constraint says:** every playback emit built inline through
     `_data_fixtures.build_data_emit` with a collection is seedless too. Doc 5's adapter
     writes no capacity seeds, so these emits fail C11 and C13. That covers most of
     `test_events.py` and `test_snapshot.py`, and the stream tests.
   - The triage made `_scenario` and the shaped fixtures conformant (decision 2).

**From other docs:**

- `structural-breaks-downstream` decision 13: shaped playback and the stream CLI follow the
  marked-bundle rule through shared code. "Playback's own selections stay Doc 7's" is
  constraint 1.
- `fold-bed-world-recipes` decision 3: "Streaming keeps its repeat tail; playback inherits
  the tie (Doc 7)", and the call would change if Doc 7 needs a pairing. That is
  constraint 2, and playback needs no pairing today.
- `bounded-stream-engine` (Doc 5): playback events and snapshot pass `ordered=True` and
  "change in nothing else". That still holds.

**Constraints with no failing test:** all seven. **Causes that match no constraint:** 4
(tier-1 memory), 5 (`state(T)` out of memory on security-logs) and 11 (the nhs example,
section 5's).

**Format-15 surfaces no constraint names.** These come from probe A (tier 1 over every atom
of the spanning fixture). Today's code handles each without error; the design must rule on
what playback shows (design item 5):

- **Engine kinds and engine collections are ordinary atoms.**
  - `RecordAtomSelection(kind="engine__queue")` and `("engine__decision")` work.
  - So do the collections `engine__queue.waiters`, `engine__pairing.pairs`,
    `roles__bound` / `roles__output` and `booking__*`.
- **Engine-written properties are in the default (`None`) set.**
  - Included: `state__<L>`, `run__<L>`, `capacity__units` / `allocated` / `queue` and
    `booking__next_opening`.
  - slice_only ones are excluded: `entered__<L>`, `capacity__retiring`, the booking
    constants.
  - `properties` names them bare, so a student reads `state__fulfilment` and
    `capacity__units`.
- **Identity columns are not exposed.**
  - `record_state` and the after-image carry no `origin`, `origin_number` or
    `record_index`.
  - Membership events and `membership_state` carry no `join_index`. In format 15,
    `(owner, join_index)` identifies an interval.
  - Without `join_index` a consumer cannot pair a `leave` with its `join` when one owner
    holds a member twice. The bed world's t002 holds s001 twice.
- `membership_state` carries no `left_sim_time`. That is by design (containment at T).

## Loom's surface

From `/consult loom` (read only). Loom pins forge at **`11a9791`** (Datasets v7). That rev
is base format 12, 261 commits behind `38a9c33`. Only `src/fabulexa_loom/forge/` imports
forge, and loom's `tests/test_boundaries.py:12` enforces it.

| Forge name | Where loom uses it | What loom reads |
|---|---|---|
| `open_emit`, `Emit` | `open.py:188,190,202` | `.sidecar.branches()` (exactly one) → `.slice_at`; `.sidecar.runtime()`; `.close()` |
| `resolve_effective_anchor`, `EffectiveAnchor` | `open.py:194,204,210` | `(runtime, None, naive, zone)`; `.start_instant`, `.timezone` |
| `open_playback`, `PlaybackSelection` | `open.py:107`; `tests/integration/test_nhs_board.py:76` | keywords `records=`, `memberships=` |
| `RecordAtomSelection` | `open.py:253`; `test_nhs_board.py:78` | keywords `kind`, **`sub_types`**, `properties`, `record_ids`, `identity`; one positional call `("actor", (), None, None)` in a test |
| `MembershipAtomSelection` | `open.py:269` | keywords `owner_kind`, **`owner_sub_types`**, `property_name`, `fields`, `owner_record_ids` |
| `Playback.snapshot` | `heads.py:188-191` | `.record_state(kind)`, `.membership_state(owner_kind, property_name)`. `events`, `seek`, `PlaybackEvent` and `PlaybackPosition` are unused |
| `load_export_config`, `load_supplements` | `open.py:149,157` | `.mode`, `.dimensional.tables[].name` / `.key` |
| `open_shaped_playback` | `open.py:166`; `heads.py:120-140` | `tables()` → `.name`, `.window_delivery`; `window` / `state(tables=)` → `ShapedTable.name`, `.table` |
| `load_stream_config`, `open_stream_playback` | `open.py:123,126`; `heads.py:80,88` | `topics()`, `events(None, None)` |
| `StreamEvent` | `core/tick.py:224,229`; `recording.py:256` | `topic`, `event_sim_time`, `seq` |
| `resolve_stream_render`, `StreamRender` | `open.py:129`; `heads.py:53-60` | `render_bytes`, `render_key_bytes`, `timestamp_ms` (jsonl, debezium) |
| `PlaybackError` | `open.py:117` | caught; every other exception is caught as `Exception` and becomes a plan error |
| notices | `open.py:227`; `cli.py:103` | `.code`, `.message`, printed only; no code checks a code |
| `fabulexa_forge.datasets` | `tapes.py:23,43,91` | `get_dataset`, `load_manifest`, `.datasets`, `.name`, `.sha256` |
| CLI | `test_accept.py:108`, `test_supplements.py:115`, `Makefile:64` | `export --fmt duckdb …`, `compare --tables`, `datasets get` |

- Loom passes shaped and atom results through without reading their columns
  (`core/seam.py:33-35`). The one exception is a test asserting `record_id`, `sub_type`
  and `created_sim_time_ts` on the actor snapshot (`tests/test_forge.py:208-211`).
- Postgres landing maps types generically but fails on nested types
  (`connectors/postgres.py:96`).
- Loom hard-codes `kind: actor` in `dev/demo/nhs-board.yaml:115`, `tests/test_forge.py:81,198`
  and `test_nhs_board.py:78`. It also expects the message "unknown kind" in
  `tests/test_forge.py:223`.
- Loom never parses `base.json` and does not read `defects.json`.
- Its test data are the published dataset packs (nhs, ride-sharing, saas-billing) at base
  format 12.
- `replay` refuses a recording made over an older pack hash (`recording.py:222`).

**Loom already breaks against `base-format-15` before Doc 7 changes anything.**

- Doc 4 (2b99983, reader-over-registries Phase 3) deleted `sub_types` and
  `owner_sub_types` from the atom selections. Loom passes both as keywords, so
  `open_playback` cannot be called from loom's code on any `base-format-15` forge.
- The four-kind vocabulary (`actor`, `sub_type`) is gone from every format-15 emit.
- Loom's datasets are format 12, and forge refuses any version but the supported one.

So Doc 7 does not introduce loom's break: it is the last change before loom re-pins. The
design should treat the re-pin as one migration and write it down for loom.

**Forecast breaks for the design, by what loom touches:**

- **Signatures.**
  - `RecordAtomSelection` / `MembershipAtomSelection` already lost their sub-type fields.
  - If the port makes them keyword-only or adds fields (forward constraint 3), loom's one
    positional test call breaks. Its keyword calls do not.
- **Return shapes and column names.**
  - `record_state` gains engine-written `prop__state__<L>`, `prop__run__<L>` and
    `prop__capacity__*` columns, plus `ref_kind__<name>` after any-kind properties.
  - Loom lands these generically; none is nested, so Postgres is safe.
  - Loom's actor snapshot test asserts `sub_type`, which no format-15 emit has.
  - If the design adds `join_index` (or `origin`) to membership state and events, that is
    another landed column.
- **The any-kind pair.**
  - Loom reads snapshots, which already carry `ref_kind__`.
  - If the event after-image gains the kind, loom is unaffected (it does not use
    `events`), but a student's stream does change.
- **Error classes.** Selecting an absent column on a marked bundle stops raising
  `PlaybackError` and becomes a notice (constraint 1). Loom catches `PlaybackError` for
  plan errors and prints notices, so a typo on a marked bundle moves from a plan error to
  a printed notice.
  - "unknown kind" stays.
  - A resolved shaped `state()` that currently fails out of memory raises
    `RunDatabaseError`, which loom catches only as `Exception`.
- **Notices.** Loom prints them. Two will be new to a loom user:
  - `column-absent-from-corrupted-bundle` from atom selections;
  - `slice-only-column-omitted` for engine-written slice_only columns of a source shape.
- **Memory.** Loom reads snapshots and shaped tables, not `events`, so cause 4 does not
  reach it today. Cause 5 does: a loom board with a source shape over security-logs
  cannot take a `state()` seek.

## Ledger before and after

- Before: 168 entries, all in `playback` (163), `recipes` (4 demo presets) and `datasets`
  (1).
- After: 46 entries, in `playback` (41), `recipes` (4) and `datasets` (1).
- The 41 by file: `test_events.py` 17, `test_consistency.py` 8, `test_selection.py` 7,
  `test_snapshot.py` 6, `test_shaped_state.py` 2, `test_shaped_selection.py` 1.

## Ledger entries removed (122)

All in scope; a reviewer re-read each one (its notes follow the list).

- `tests/playback/test_selection.py` (30): the record-side and identity resolution, the
  slice_only refusal, uniqueness, empty-selection and instance-set rules.
- `tests/playback/test_shaped_state.py` (19): bounds, the bridging theorem at T_slice, the
  interior-T oracle (now on the builder), the truncated fk hop's projection, SCD-2 and
  history-interval reconstruction, junction `left_at` masking.
- `tests/playback/test_shaped_window.py` (16), `test_shaped_selection.py` (16),
  `test_shaped_supplements.py` (15), `test_shaped_open.py` (12),
  `test_shaped_date_dimension.py` (3): the tier-2 classification, window, selection,
  supplement and generated-calendar tests.
- `tests/playback/test_snapshot.py` (11): boundary semantics, `_ts` siblings, seek's two
  halves, typed zero-row tables on the record side.

The reviewer verified all 122 as meaningful on the moved fixtures. It noted four things,
none caused by the migration and none fixed here:

- `test_atoms_unique_duplicate_membership` passes only because the uniqueness check runs
  before table resolution. Its `_membership()` default still names `team` (cause 1).
- `test_state_re_emits_compile_notices_to_the_bound_sink` has `>=` assertions that cannot
  fail (`test_shaped_state.py:504-505`).
- `test_declared_but_empty_at_t_0` asserts every table non-empty, against its name
  (`test_shaped_state.py:445`).
- `test_records_fact_windows_on_last_mutation_sim_time`'s comment says
  `last_mutation_sim_time` is 1. The fixture wrote 0 before the migration and still does.

## Measurement (composite 5f64ab82)

Every call ran first on synthetic builder emits, then once on each real emit through
`gate --exclusive`. The real runs used the default thread cap and the 3 GiB DuckDB
memory-limit default, under a 6 GiB RSS watchdog that kills by PID (decision 6); no run
reached it.

- **THP:** `always [madvise] never` for every figure.
- **Horizon:** T is `slice_at / 2`. The window is `[T − slice_at / 10, T)`.
- **Kinds:** tier 1 selects one kind with `properties=None`: security-logs `host` (121
  records, 903,293 of the emit's 903,617 `history` rows) and nhs `patient` (15,313
  records, 691,777 of 743,708).
- **Shapes:** tier 2 uses the published `docs/examples/security-logs/source.yaml` and,
  for nhs, Doc 5's format-15 `init --mode source` proposal (decision 7).
- **Scripts:** `measure.py` (one call per process), `cap.py` (the peak from `wait4`) and
  `diag_state.py` (`state(T)` table by table in one process). They are kept under
  `~/.cache/forge-control/doc7-triage/` with every log.
- These are peak readings, not output checks, so no mutant applies (RULES § Evidence).

| Call | security-logs | nhs |
|---|---|---|
| `events(kind)`, whole tape | 756,968 events; **3.75 GiB** (3,931,624 kB); 14.1 s | 189,420 events; 1.67 GiB (1,754,524 kB); 4.4 s |
| `snapshot(T).record_state(kind)` | 121 rows × 42 columns; 0.37 GiB (391,812 kB); 0.5 s | 7,486 × 52; 0.33 GiB (344,672 kB); 0.6 s |
| `seek(T)`: its snapshot, then its whole event tail | tail 372,263 events; **3.71 GiB** (3,886,068 kB); 13.6 s | tail 101,051; 1.54 GiB (1,611,012 kB); 4.5 s |
| shaped `window(T − s/10, T)`, every table | 8 tables (`security_events` 222,852 rows, `versions` 78,792); 1.91 GiB (2,003,324 kB); 4.0 s | 11 tables (`patient` 7,486, `versions` 22,019); 1.06 GiB (1,109,156 kB); 1.9 s |
| shaped `state(T)`, every table | **fails: `RunDatabaseError`, DuckDB out of memory at 3.0 GiB**; 3.76 GiB (3,939,376 kB); 23.7 s | **fails the same way**; 3.28 GiB (3,440,276 kB); 11.7 s |
| shaped `state(T)` table by table (diagnosis) | 7 tables at ≤ 0.94 GiB; **`versions` fails** after 25 s (3.69 GiB) | 10 tables at ≤ 0.48 GiB; **`versions` fails** after 11 s (3.26 GiB) |
| the published `docs/examples/nhs/source.yaml` | — | does not load: `sub_types` on five tables (cause 11); 0.09 GiB |

**Synthetic runs before the real ones** (the same script):

| Emit | events | snapshot | seek | window | state |
|---|---|---|---|---|---|
| spanning fixture (`customer`, a source shape over customers, orders, holders and an event log) | 0.10 GiB | 0.12 | 0.13 | 0.16 | 0.23 |
| scaled `host`, 121 records, 100,551 `history` rows, 2 properties | 0.24 GiB (0.6 s) | 0.13 | 0.26 | 0.23 | 0.32 |
| the same at 40 properties | 0.76 GiB (1.8 s) | — | 0.78 | — | — |
| scaled `host`, 363,121 rows, 40 properties | 2.73 GiB (7.4 s) | — | — | 0.98 | 1.09 (`versions` alone 1.10) |

What the runs show:

- **Tier-1 `events` and `seek` scale with the tape, not the batch (cause 4).**
  - security-logs `events(host)` peaks at 3.75 GiB, under the 4 GiB bound by 0.25 GiB.
    `seek` peaks at 3.71 GiB, 1.33 times the stream head's seek over the same emit
    (2.79 GiB, Doc 5). The stream head batches; tier 1 holds every event of the tape as a
    Python object before yielding one.
  - The synthetic emits put it at about 5–7 KB per event, depending on after-image width.
  - Any wider kind, or a selection of two kinds, would pass 4 GiB.
- **Shaped `state(T)` over a source shape does not work on either real emit (cause 5).**
  - The culprit is the source event log compiled over the truncated tape. Every state
    table reconstructs in under 1 GiB.
  - The same log over the whole physical tape is cheaper. A one-shot export of the same
    security-logs shape, an event log of 753,252 rows, peaks at 2.79 GB
    (`derivations.md`); nhs's whole proposal exported at 1.35 GiB (Doc 5). `state(T)`'s
    log at mid-tape covers about half those rows and exhausts 3 GiB.
  - **The synthetic emits do not reproduce it.** A 363k-row single-property log
    reconstructs at 1.10 GiB. The real logs carry many tracked properties per kind,
    lifecycles and any-kind references.
  - `window` over the same shapes works (1.91 and 1.06 GiB): its log is a slice.
- **Snapshots are cheap** (under 0.4 GiB). `record_state` is one state-at query, read as
  Arrow.
- **Every completed run peaks under 4 GiB.** The two `state(T)` runs fail rather than
  exceed it, because the DuckDB limit stops them.

## What the design must decide (`/arch-design` starts here)

1. **Tier 1 at real scale** (cause 4).
   - `events` and `seek` must read in bounded memory: stream each atom's fold in batches
     (`Emit.query_batches`, as the stream head does) and merge lazily.
   - Keep `seq` entry-point-invariant without holding the skipped prefix: count it in
     SQL, or stream past it without building events.
   - Apply `record_ids` / `owner_record_ids` as SQL row selection, not a Python filter.
   - The stream head already solves the same problem (`iter_resolved_stream_events`).
     Decide whether tier 1 reuses its merge or keeps its own.
   - Real-emit check: security-logs `events(host)` and `seek` well under 4 GiB
     (today 3.75 / 3.71), with a ratio test on a scaled synthetic emit first.
2. **Shaped `state(T)` at real scale** (cause 5). It fails on both real emits; `window`
   over the same shapes does not. The table-by-table run names the
   source event log compiled over the truncated tape (`versions` on both emits). The
   synthetic emits do not reproduce it.
   - Reproduce it first on a synthetic emit shaped like the real log: many tracked
     properties per kind, lifecycles, an any-kind reference.
   - Then decide how `state(T)` builds the log. A passing test already asserts that the
     log at T is exactly the full export's leading prefix
     (`test_state_event_log_is_the_full_exports_exact_leading_prefix_id_included`). So
     the log could compile against the physical tape bounded at T, not over the
     truncated relations.
   - Real-emit check: `state(T)` over both shapes, under 4 GiB.
3. **A total order among a record's copies** (cause 6, constraint 2).
   - Give conflicting copies a deterministic order. Options are streaming's repeat tail
     (order by the after-image) or the fold's row ordinal (`with_row_ordinal`).
   - Prove it with a repeat test on the spanning fixture's conflicting-copy defect.
   - State what `seq` means for a duplicated record.
4. **Playback's own selections on a marked bundle** (cause 7, constraint 1).
   - An absent property or field is omitted, with one
     `column-absent-from-corrupted-bundle` notice.
   - Tier 1 has no notice sink today, so `open_playback` gains one. That is a signature
     change loom sees.
   - Decide whether `PlaybackError` stays for unmarked bundles, as every mode keeps its
     error.
5. **What tier 1 shows over format 15** (cause 8, constraint 4's presentation half, and
   § Format-15 surfaces):
   - **the any-kind pair:** does the after-image gain `ref_kind__<name>`, to match the
     snapshot? The fold keeps `prop__` only, so this may be a derivations change, a
     shared surface;
   - **engine-written properties in the default set:** today `state__<L>`, `run__<L>`,
     `capacity__*` and `booking__next_opening` ride `properties=None`. Keep them, or
     select author properties by default?
   - **identity:** expose `origin` / `origin_number` beside `record_id` and
     `presentation_id`? Expose `join_index` on membership events and state, so a `leave`
     pairs with its `join` when an owner holds a member twice?
   - **collections by name:** a membership atom names `capacity__holders`, `waiters` or
     `roles__bound`, all engine vocabulary. Ask what that teaches a student in loom.
   - **engine kinds as atoms:** they work today. Confirm they stay selectable.
6. **The instance axis and the locator** (cause 10, constraints 5 and 6).
   - `snapshot` applies `record_ids` and `owner_record_ids` as row selection.
   - Membership tables are found through `Sidecar.membership_table`.
7. **Shaped `state(T)`'s elected-key check** (cause 9, constraint 4's second half).
   - Run the source guard (the `elected-key-duplicate` notice) on `state`, as `window`
     does, or record why a reconstruction at T should not.
   - Correct `_compile_state_specs`' docstring either way.
8. **The mechanical port.**
   - The 41 ledgered tests (causes 1–3), with the 26 positional selections rewritten by
     keyword (constraint 3).
   - Recast the tier-1 golden scenario's two collections onto types whose holders read
     naturally.
   - Rebuild the seedless emits on conformant ones (constraint 7):
     - the four named files;
     - every `build_data_emit` emit with a collection, through seeds in the adapter or
       the scenario.
   - The new constraint tests on the spanning fixture.
   - `playback.md` and `stream-playback.md`, plus a loom migration note (§ Loom's
     surface).

## Estimate

| Work | Kind | Cut |
|---|---|---|
| Tier 1 in bounded memory: batched folds, lazy merge, `seq` from SQL, instance axis in SQL; ratio test and real-emit check (item 1) | code port, the main risk | 3.0 h |
| Shaped `state(T)`'s event log over the truncated tape at real scale, with a real-emit check (item 2) | code port with design, the second risk | 2.0 h |
| A total order among copies (item 3) | code port | 1.0 h |
| The marked-bundle rule for atom selections, and a notice sink on `open_playback` (item 4) | code port, loom-visible | 1.5 h |
| What tier 1 shows over format 15: the any-kind pair, the default property set, identity, `join_index` (item 5) | design, then code and tests on the spanning fixture | 2.5 h |
| `snapshot`'s instance axis and the locator (item 6) | code port | 0.75 h |
| `state(T)`'s elected-key notice (item 7) | small code | 0.75 h |
| The 41 ledgered tests, positional selections, scenario recast (item 8) | mechanical | 1.5 h |
| Conformant rebuilds of the seedless emits (item 8) | mechanical | 2.0 h |
| `playback.md`, `stream-playback.md`, the loom migration note | docs | 1.0 h |
| **Total cut** | | **16.0 h** |

- **Calibration.** Doc 6's five sprints took 26.9 h against a 24.5 h cut (1.10), with
  planners re-estimating some upward. Earlier docs ran under their cuts: Doc 5 at 0.89,
  Doc 4 at 0.62.
- At Doc 6's ratio, the sprint time is **about 17.5 h**; at 0.62–1.10 it is 10–17.5 h.
  Doc 6 is the closest precedent: same rules (v2), real-emit checks and a shared surface.
- Add 25% if either memory item needs a second design pass after its real-emit check, as
  Doc 5 did: **about 22 h**.
- Active wall time at 1.6–1.9×: **about 28–33 h** (35–42 h with the 25%).
- **The main risks are items 1 and 2**, both measured, not hypothetical: `events` and
  `seek` sit at 3.75 GiB on security-logs, and `state(T)` over a source shape fails on
  both real emits.
- Item 5 has no precedent: no format-15 port has yet decided what a player shows a
  student.

## Split

**Keep Doc 7 as one doc, in three sprints. Do not split tier 1 from tier 2, and do not
give the selection surface its own doc.**

1. **The selection surface over format 15.** Items 4, 5 and 6, causes 1–3 with the
   positional rewrite, and the scenario recast. Cut about 6 h. This sprint fixes what
   loom and a student read (columns, notices, the `open_playback` signature) before any
   performance work moves the code under it.
2. **Tier 1 at scale and in order.** Items 1 and 3, with the real-emit check. Cut about
   4 h.
3. **Tier 2 at scale.** Items 2 and 7, the seedless rebuilds, the docs and the loom
   migration note, with the real-emit check. Cut about 6 h.
   - Item 2 may touch `derivations/truncated_tape.py`, which incremental's horizon
     compile shares. If it does, this sprint gates on the full `make check` for every
     phase.

**Why not split tier 1 from tier 2.**

- Tier 2 alone is items 2 and 7: one memory finding and one notice. A separate doc would
  pay for a design, a review and a fold for about 3 h of work.
- Its memory question is the same kind as tier 1's: playback reading in bounded memory at
  real scale. One design should answer both, and decide where tier 1 shares the stream
  head's batched merge.

**Why the selection surface is not its own doc.**

- Every selection decision (the default property set, identity, `join_index`, the
  any-kind pair, the marked-bundle omission) changes what `events` and `snapshot`
  return. Designing it apart from tier 1 would decide outputs with no owner of their
  producer.
- Sprint 1 gives it its own checkpoint without a second design.

**What would change the call.** If item 2's diagnosis shows that the truncated tape itself
must be redesigned (its views, or how the source event log compiles over them), split
that into its own doc. The truncated tape is a derivations surface shared with the
incremental driver and dimensional windowing, and its design questions are not
playback's. Sprint 3's first phase would find out.

## Gates

| Run | Command | Minutes | Result |
|---|---|---|---|
| Baseline, in scope | `uv run pytest <10 in-scope files> --runxfail` (shuffled) | 0.3 | 38 passed, 126 failed, 37 errors |
| After the migration, in scope | same | 0.3 | 160 passed, 41 failed |
| Rename probe, in scope (scratch, restored) | same, with cause 1 renamed in place | 0.3 | 196 passed, 5 failed |
| Out-of-scope playback stream tests (share `_scenario`) | `test_stream_head.py`, `test_stream_render.py`, `test_stream_seek.py`, `test_shaped_corrupted_bundle.py` | 0.1 | 68 passed |
| The seedless-constraint files (not changed) | `test_state_at.py`, `test_state_at_end.py`, `test_truncated_records.py`, `test_windowing.py` | 0.1 | 123 passed |
| Area suite on adb37ed, with the ledger (shuffled) | `uv run pytest tests/playback` | 0.5 | 228 passed, 41 xfailed |
| Final ledger check | `~/.claude/handoffs/control2/gate make check` on 4ac0986 (the report commit) | 20.8 | rc 0; 8,590 passed, 42 xfailed (the 41 playback entries and the datasets entry), 19 skipped (the 4 demo presets among them) |

- No fixture change reaches `tests/derivations`, and nothing under `tests/_support` or
  the builder changed. So no shared-surface gate was needed before the final one.
- The full `make check` ran once, on the report commit. The commit after it edits only
  this report's text, to record the result.
- For TRIAL.md: the full `make check` caught nothing the area suites missed. It took 20.8 min, about twice Doc 6's 10.8 min, over 8,651 collected tests against Doc 6's 7,354.

## Visible to authors and consumers

Forecasts for the design, not decisions:

- **Loom.**
  - Loom cannot call `open_playback` on any `base-format-15` forge today. Doc 4 deleted
    the `sub_types` / `owner_sub_types` fields loom passes. Doc 7 is the last playback
    change before loom re-pins, so the design should ship one loom migration note
    covering Docs 4–7.
  - `open_playback` likely gains a notice sink (design item 4): a signature change.
  - Atom selections may become keyword-only (forward constraint 3). Loom's one positional
    call is in a test.
  - `record_state` gains engine-written columns (`prop__state__<L>`, `prop__run__<L>`,
    `prop__capacity__*`, `prop__booking__next_opening`) and `ref_kind__<name>` after
    any-kind properties. If the design so decides, it also gains `origin` /
    `origin_number`, and membership state and events gain `join_index`. Loom lands all
    of these generically, and none is nested.
  - Loom's demos and tests select `kind: actor` and assert `sub_type`. Neither exists in
    a format-15 emit; the nhs world's kinds are `patient`, `consultant`, the booking
    clinics and `engine__*`.
  - On a marked bundle, an atom selection naming an absent column moves from a
    `PlaybackError` (a loom plan error) to a printed
    `column-absent-from-corrupted-bundle` notice.
  - A shaped `state()` seek over a source shape on security-logs or nhs fails today
    (`RunDatabaseError`, which loom catches as a generic error). The port should make it
    work.
- **A student using loom.**
  - The boards' columns and Kafka payloads change with the emit:
    - lifecycle `state` / `run` columns appear;
    - collections are named by the engine (`capacity__holders`, `waiters`,
      `roles__bound`);
    - an any-kind reference shows its kind in snapshots, and in events too if the design
      so decides.
  - A corrupted bundle plays with the missing column omitted and a notice printed,
    instead of refusing to open.
  - Replaying a duplicated record gives the same event order every run. Today it can
    change between runs.
  - Recordings made over the format-12 packs no longer replay (`recording.py:222`), once
    the packs are republished (section 5).
- **An author of a stream config.** Nothing changes from Doc 7. The stream head and
  render surface are Doc 5's, and their configs are unchanged.
- **An author of a shape config** (dimensional or source, played by shaped playback).
  - No grammar change is forecast.
  - `state(T)` over a source shape with an `events` block becomes usable on real emits
    (cause 5). It may start drawing the `elected-key-duplicate` notice that `window`
    already draws (design item 7).
  - Engine-written slice_only columns (`capacity__retiring`, `entered__<L>`) already
    draw `slice-only-column-omitted` on every source shape that takes a kind's full
    column set (44 notices on security-logs' example).
- **Published examples.** `docs/examples/nhs/source.yaml` does not load on format 15
  (`sub_types`). It is section 5's to republish, but anyone pointing playback at it today
  gets a validation error.
