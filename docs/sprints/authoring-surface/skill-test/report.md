# Skill test: export-config against the ride-sharing emit

Emit: `/home/leo/.cache/forge-control/emits/5f64ab82/ride-sharing/bundle` (base format 15, runtime anchor 2026-01-05T00:00:00 UTC). My only guide was `.claude/skills/export-config/SKILL.md`.

The export exits 0 and all five QA gates pass.

Files in `docs/sprints/authoring-surface/skill-test/`:

| File | What it is |
|---|---|
| `config.yaml` | The final export config (mode dimensional). Its header holds the decision log. |
| `gates.txt` | The `tools/qa/run_gates.sh --dataset` matrix for the final dataset: 5/5 PASS |
| `final-export.log` | The measured final export: stdout, `/usr/bin/time -v`, exit code, THP setting |
| `analyst-queries.txt` | Every analyst and integrity query below, exactly as run, with its output |
| `init-candidate.yaml` | The output of `fabulexa-forge init --mode dimensional`, kept for comparison |
| `out/rs.duckdb` (+ `rs-dimensional-manifest.json`, `rs-dimensional-readme.md`) | The dataset |

There is no `expected-empty.yaml`. No table in the dataset is empty, so the zero-row gate needs no allowlist.

(Written by the orchestrator from the blind agent's text: the harness refused the agent's own write of this file. Content as the agent returned it.)

## What I built

| Table | Grain (source) | Key | Rows |
|---|---|---|---|
| `dim_rider` | one per rider (records `rider`) | `rider_id` (presentation_id) | 12 |
| `dim_zone` | one per pickup zone (records `zone`) | `zone_id` (presentation_id) | 5 |
| `dim_driver` | one per driver (records `driver`), Type 1 | `driver_id` (presentation_id) | 6 |
| `dim_dispatch_queue` | the one shared fleet queue (records `engine__queue`) | `dispatch_queue_id` (record_index) | 1 |
| `dim_trip` | a thin shared trip key plus outcome (records `trip`) | `trip_id` (presentation_id) | 1407 |
| `dim_date` | the generated calendar, 2026-01-05 to 2026-01-11 | `date_key` | 7 |
| `fact_trip` | one per trip request (records `trip`). FKs `rider_id`, `pickup_zone_id` and `driver_id` come through `trip.roles__bound`, narrowed by `elem__role_name`. Also carries `requested_at`, `requested_date_key`, `ended_at`, `outcome`. | `trip_id` | 1407 |
| `fact_trip_state` | one per lifecycle state interval (history_interval on `trip.state__trip`) | `trip_id, entered_sim_time` | 6260 |
| `fact_trip_match` | one per matched trip (history_point where `state__trip = en_route`). `wait_to_match_seconds` is the elapsed time since `requested`. | `trip_id` | 1407 |
| `fact_match_wait` | one per trip that queued (membership `engine__queue.waiters`), from `queued_at` to `matched_at` | `dispatch_queue_id, join_index` | 840 |
| `fact_driver_assignment` | one per driver hold (membership `driver.capacity__holders`), from `assigned_at` to `released_at` | `driver_id, join_index` | 1407 |

Every FK uses the same name as its target's key column, except `pickup_zone_id`. It points at `dim_zone.zone_id` and is named for its role.

Not shipped (the reasons are also in the config header):
- **`engine__decision`** (2814 rows): its rider and pickup bindings duplicate `roles__bound`.
- **`engine__pairing`** (0 rows) and **`trip.roles__output`** (0 rows): nothing in this model reads them.
- **`driver.capacity__allocated`** (1140 rows / 6 records = 190x): a utilisation timeline, not a driver attribute.
- **`surge_tier` and `entered__trip`**: both are `slice_only`, which dimensional refuses.
- **`capacity__queue` and `capacity__retiring`** on driver: left off `dim_driver`.

### How each analyst question maps

- **Trip volumes:** `fact_trip` joined to `dim_date` (by day) and `dim_zone` (zone and zone type). Use `hour(requested_at)` for time of day, and `outcome` for completed vs cancelled.
- **Wait to match:**
  - `fact_trip_match.wait_to_match_seconds` covers every trip, queued or not.
  - `fact_match_wait` covers only the trips that had to queue because every driver was busy.
  - `fact_trip_state` gives time spent in each state.
- **Driver utilisation:** sum the busy intervals in `fact_driver_assignment` per `dim_driver`, over the 7-day span of `dim_date` (or `trip_capacity` times the horizon).
- **Rider behaviour:** `fact_trip` by `dim_rider`: trip counts, no-show rate (`outcome = 'cancelled'`), loyalty tier.

## Counts, with the query that produced each

### From the sidecar and the emit (before writing YAML)

Every query against `run.duckdb` went through `gate --exclusive` under `timeout 300`.

| Count | Source |
|---|---|
| Records: trip 1407, rider 12, driver 6, zone 5, engine__queue 1, engine__decision 2814, engine__pairing 0 | The skill's step-1 census report (`row_census.table_rows`) |
| Memberships: trip.roles__bound 4221, engine__decision.bindings 2814, driver.capacity__holders 1407, engine__queue.waiters 840, trip.roles__output 0 | Same report |
| History: trip.state__trip 6260/1407 = 4.4x, trip.status 5420/1407 = 3.9x, trip.run__trip 1407/1407 = 1.0x, driver.capacity__allocated 1140/6 = 190.0x, driver.capacity__queue and capacity__units 6/6 = 1.0x | Same report (`history_series`) |
| roles__bound by role: rider 1407, driver 1407, pickup_zone 1407. One per trip each; only driver bindings close (1407 with `left_sim_time`). | `select elem__role_name, member__bound__kind, elem__lifecycle, count(*), count(distinct record_id), count(left_sim_time) from membership__trip__roles__bound group by all` |
| Decision bindings: rider 1407, pickup_zone 1407 | `select elem__role_name, member__bound__kind, count(*) from membership__engine__decision__bindings group by all` |
| Decisions: rider_assigned 1407, pickup_assigned 1407 | `select prop__decision_type, count(*) from records__engine__decision group by 1` |
| Final trip status: completed 1199, cancelled 208 (`status` = `state__trip` on every row) | `select prop__status, prop__state__trip, count(*) from records__trip group by all order by 3 desc` |
| `status` history: requested 1407, en_route 1407, on_trip 1199, completed 1199, cancelled 208, and no `matching`. `state__trip` history: the same values plus matching 840. | `select property, value, count(*) from history where kind='trip' and property in ('status','state__trip') group by all order by 1,3 desc` |
| surge_tier: `elevated` on all 1407 trips | `select prop__surge_tier, count(*) from records__trip group by 1` |
| Queue: 1 record, discipline fifo, on_full queue, region metro | `select * from records__engine__queue` |
| Drivers: 6, each `capacity__units` 1, region metro, presentation_id 1-6 | `select record_id, presentation_id, record_index, prop__name, prop__region, prop__capacity__units from records__driver` |
| Queue waits: 840 rows, 840 closed, 840 distinct trips | `select count(*), count(left_sim_time), count(distinct member__subject__id) from membership__engine__queue__waiters` |
| Driver holds: 1407 rows, 1407 closed, 1407 distinct trips | The same query on `membership__driver__capacity__holders` |
| Time span: sim_time 0 to 604250968952367 ns (about 6.99 days) | `select min(sim_time), max(sim_time) from history` |

### From the output (all in `analyst-queries.txt`, run against `out/rs.duckdb`)

| Count | Query |
|---|---|
| Trips by outcome: completed 1199, cancelled 208 | `select outcome, count(*) from fact_trip group by 1 order by 2 desc` |
| Trips by day: Mon 208, Tue 185, Wed 188, Thu 214, Fri 194, Sat 203, Sun 215 | `select d.date, d.day_name, count(*) trips from fact_trip f join dim_date d on f.requested_date_key=d.date_key group by 1,2 order by 1` |
| Trips by zone: Riverside (residential) 307, Uptown (residential) 287, Downtown (commercial) 274, University (campus) 271, Airport (transit) 268 | `select z.zone_name, z.zone_type, count(*) from fact_trip f join dim_zone z on f.pickup_zone_id=z.zone_id group by 1,2 order by 3 desc` |
| Trips by hour: 07h 171, 08h 191, 09h 180, 16h 157, 17h 153, 18h 154. Every other hour is between 2 and 40. | `select hour(requested_at) h, count(*) from fact_trip group by 1 order by 1` |
| Wait to match, all 1407 trips: mean 923.5 s, median 437.8 s, p90 2695.3 s, max 4518.2 s | `select count(*), round(avg(wait_to_match_seconds),1), round(median(wait_to_match_seconds),1), round(quantile_cont(wait_to_match_seconds,0.9),1), round(max(wait_to_match_seconds),1) from fact_trip_match` |
| Queued trips: 840. Time in queue: mean 1508.5 s, median 1269.9 s, max 4486.5 s | `select count(*), round(avg(epoch(matched_at)-epoch(queued_at)),1), round(median(epoch(matched_at)-epoch(queued_at)),1), round(max(epoch(matched_at)-epoch(queued_at)),1) from fact_match_wait` |
| Trips that never queued: 567, mean wait to match 22.4 s. Trips that queued: 840, mean 1531.8 s. | `select (w.trip_id is not null) queued, count(*), round(avg(m.wait_to_match_seconds),1) from fact_trip_match m left join fact_match_wait w using (trip_id) group by 1 order by 1` |
| Time in state: requested 1407 rows, mean 23.0 s; matching 840, 1508.5 s; en_route 1407, 266.5 s; on_trip 1199, 912.1 s; completed 1199 and cancelled 208 stay open | `select trip_state, count(*), round(avg(epoch(left_at)-epoch(entered_at)),1) avg_s from fact_trip_state group by 1 order by 2 desc` |
| Driver utilisation (busy share of 7 days): Driver-1 340 trips, 101.75 h, 60.6%; Driver-2 284, 80.28 h, 47.8%; Driver-3 243, 66.43 h, 39.5%; Driver-4 196, 56.61 h, 33.7%; Driver-5 179, 52.61 h, 31.3%; Driver-6 165, 50.28 h, 29.9% | `select d.driver_name, count(*) trips, round(sum(epoch(a.released_at)-epoch(a.assigned_at))/3600,2) busy_h, round(100*sum(epoch(a.released_at)-epoch(a.assigned_at))/(7*86400),1) util_pct_of_week from fact_driver_assignment a join dim_driver d using (driver_id) group by 1 order by 1` |
| Riders (trips / no-shows / no-show %): Jordan gold 142/17/12.0; Gale gold 130/34/26.2; Lee bronze 128/17/13.3; Drew bronze 125/20/16.0; Erin silver 120/15/12.5; Casey gold 118/13/11.0; Kit silver 113/15/13.3; Hana silver 112/23/20.5; Idris bronze 109/13/11.9; Ava gold 108/10/9.3; Blair silver 107/20/18.7; Finn bronze 95/11/11.6 | `select r.rider_name, r.loyalty_tier, count(*) trips, sum(case when f.outcome='cancelled' then 1 else 0 end) no_shows, round(100.0*sum(case when f.outcome='cancelled' then 1 else 0 end)/count(*),1) no_show_pct from fact_trip f join dim_rider r using (rider_id) group by 1,2 order by 3 desc` |
| By loyalty tier: bronze 4 riders, 457 trips, 13.3% no-show; gold 4, 498, 14.9%; silver 4, 452, 16.2% | `select r.loyalty_tier, count(distinct r.rider_id) riders, count(*) trips, round(100.0*avg(case when f.outcome='cancelled' then 1 else 0 end),1) no_show_pct from fact_trip f join dim_rider r using (rider_id) group by 1 order by 1` |
| No orphan FKs on fact_trip to rider, zone or driver | `select count(*) from fact_trip f left join dim_rider r using (rider_id) where r.rider_id is null`, plus the same for `dim_zone` (on `pickup_zone_id = zone_id`) and `dim_driver` |
| No orphan `trip_id` in fact_trip, fact_trip_state, fact_match_wait or fact_driver_assignment against dim_trip; no orphan `requested_date_key` against dim_date | `select count(*) from <fact> f left join dim_trip d using (trip_id) where d.trip_id is null` and the dim_date equivalent. Run during profiling on the dataset before the final rebuild; only descriptions changed after that. |
| 0 driver mismatches between fact_driver_assignment and fact_trip | `select count(*) from fact_driver_assignment f join fact_trip t using (trip_id) where f.driver_id <> t.driver_id` |
| 0 matched_at mismatches between fact_match_wait and fact_trip_match | `select count(*) from fact_match_wait w join fact_trip_match m using (trip_id) where w.matched_at <> m.matched_at` |
| 0 rows where the driver assignment starts at a different time from the match; on all 1407 trips the driver is released exactly when the trip ends | `select count(*) from fact_driver_assignment a join fact_trip_match m using (trip_id) where a.assigned_at<>m.matched_at` and `select count(*), sum(case when f.ended_at = a.released_at then 1 else 0 end) from fact_trip f join fact_driver_assignment a using (trip_id)` (profiling run) |
| Keys are unique: fact_trip 1407/1407, fact_trip_state 6260/6260, fact_trip_match 1407/1407, fact_match_wait 840/840, fact_driver_assignment 1407/1407 | `select count(*), count(distinct <key>) from <table>` (profiling run) |
| The step-5 profile finds no column more than 30% NULL. `fact_trip_state.left_at` is NULL on the 1407 terminal intervals (22%), which is expected for open intervals. | The skill's step-5 profile script |

## Final export

`~/.claude/handoffs/control2/gate --exclusive /usr/bin/time -v timeout 300 uv run fabulexa-forge export <emit> config.yaml out/rs.duckdb --fmt duckdb`

- Exit code: **0**
- Wall time: **0:00.47**
- Peak RSS: **176168 KiB = 0.17 GiB**
- THP (`/sys/kernel/mm/transparent_hugepage/enabled`): `always [madvise] never`, so madvise

Gates were run through `gate --exclusive` and the script exited 0 (matrix in `gates.txt`):

| Gate | Result |
|---|---|
| scd2 | PASS |
| refs | PASS |
| trace | PASS |
| zero | PASS |
| determinism | PASS |

## Where the skill let me down

1. **It points at a curated example I was not allowed to read.**
   - *Skill (L99):* "`docs/examples/<world>/` | Curated full-world configs with a header decision log. | Read as a model of *reasoning*, never copy their claims". L483-484 says the same: "The curated configs under `docs/examples/` open with a header recording what was dropped, split, renamed, and why. Adopt the convention."
   - *What happened:* for this world that is `docs/examples/ride-sharing/`, which I was barred from. I did not open it.
   - *What I did:* wrote the decision log from the skill's prose alone.
   - *The skill should have:* carried a short worked decision log inline, or named a recipe that has one, so the convention can be learned without reading another world's config.

2. **cclsp hover does not show what the skill says it shows.**
   - *Skill (L96):* "cclsp only: `find_definition` / `get_hover` on the class ... Attribute docstrings carry field meaning; `@model_validator` docstrings carry the rules." L265-268: "cclsp `find_definition` / `get_hover` on its class and read its attribute and `@model_validator` docstrings".
   - *What happened:* `get_hover` on `FkClause` returned only "A dimension foreign key resolved by a labeled-edge pathfind.", with no attributes and no validators. My first `find_workspace_symbols` call timed out (`LSP request timeout: workspace/symbol (30000ms)`) and worked on retry.
   - *What I did:* used `find_workspace_symbols` to get the class's line, then read that range of `models.py` (`FkClause` at L335, `ElapsedSpec` / `DerivedSpec` at L647-752).
   - *The skill should have said:* hover gives only the class docstring. Find the class's line, then read the class body from there. A first-call timeout means the index is still warming up, so retry.

3. **The models' docstrings contradict the recipes, and the skill says the model wins.**
   - *Skill (L637-638):* "**Code Is Truth.** If a recipe and the model disagree, the model wins and the recipe is a drift bug."
   - *What happened:*
     - `FkClause.to` is documented as "The kind whose dimension row this FK resolves to". Every recipe, and the skill's own examples, write an output table name (`to: dim_patient`). The exporter treats it as a table name; its error names the table `fact_trip`.
     - `ElapsedSpec.correlate_on` is documented as "The output column that links this row to its counterpart event row". The recipe passes the base column `record_id`, and so does my working config, which has no output column by that name.
   - *What I did:* followed the recipes, which worked. Following the model would have been wrong.
   - *The skill should have said:* trust the model's types and validators; docstring prose can lag, so when it conflicts with a recipe that a test runs, test it. Both docstrings should be flagged as drift.

4. **It never says an fk can only point at a dimension.**
   - *Skill:* the examples at L396-429 and L438-470 only show fks into dims. No rule is stated anywhere.
   - *What happened:* I wrote `fk: {to: fact_trip, via: reference}` on `fact_trip_state`. Export failed with exit 1: `ERROR: FK target 'fact_trip' on 'fact_trip_state.trip_id' is not a declared dimension`.
   - *What I did:* added a thin `dim_trip` (key plus outcome) and pointed every trip FK at it. That is the `fact-identity-via-thin-dim` recipe's pattern, which the skill never names.
   - *The skill should have said:* an fk's `to:` must be a `role: dim` table. When a fact-role type (here `trip`) is joined from other facts, give it a thin records-grain dim and point every fact at it. Link that recipe.

5. **It barely explains `keys:`.**
   - *Skill (L113-116):* "The `keys:` block elects, per population, which identity surface (`record_id`, `record_index`, `presentation_id`) presents as its exported key, resolved against the sidecar's `presentation_keys` at export time." L97 (init): "its keys are bare `id`".
   - *What happened:* the skill never says an election renders only through fk edges and dim key columns. A plain `from: record_id` or `from: member__<f>__id` keeps the raw 64-hex engine id while the dim key carries the elected value. I learned that from the thin-dim recipe's comments. The skill also never mentions that `init` writes a `keys:` block electing `record_index` for every population, engine kinds included, while its `fact_trip` stub keys on `{name: id, from: record_id}`. Those two don't match.
   - *What I did:* elected `presentation_id` for driver, rider, zone and trip (1-based, matching the `Driver-N` names) and `record_index` for `engine__queue`. Every cross-table identity goes through an fk or a dim key.
   - *The skill should have said:* state the rendering rule (the election reaches fk and dim key columns, never a plain `from:`). Say that `init` proposes `record_index` everywhere and the author must choose deliberately. Say that a fact keyed on `from: record_id` will not join anything keyed on the election.

6. **Its membership-fact example keys the owner in a way that breaks joins once a key is elected.**
   - *Skill (L459-464):* the `fact_bed_stay` example: `key: [bed_id, join_index]` with `- {name: bed_id, from: record_id}`. L441-442: "Key it on the contract's row key, the owner plus `join_index`."
   - *What happened:* with `driver: presentation_id` elected, `driver_id` taken `from: record_id` would hold a hash that never joins `dim_driver.driver_id`. The `engine__queue` owner of the waits fact would ship as a raw 64-hex id.
   - *What I did:* used `fk: {to: dim_driver, via: reference}` on the membership grain's owner column, a form neither the skill nor any recipe shows. It worked: 1407 rows, no mismatches with fact_trip. For the queue I added `dim_dispatch_queue` (elected `record_index`) and `fk: {to: dim_dispatch_queue, via: reference}`.
   - *The skill should have said:* when the owner kind has an election (or is an engine kind), take the owner column as an `fk ... via: reference` to the owner's dim, not `from: record_id`. Give an example of presenting an engine-kind owner's key.

7. **`fabulexa-forge` as written in the skill is not on PATH.**
   - *Skill (L287):* "`fabulexa-forge export /tmp/recipe-emit my-config.yaml /tmp/out.duckdb --fmt duckdb`". L288 is the matching `fabulexa-forge stream ...` line. L610-611: "`/usr/bin/time -v fabulexa-forge export <emit_dir> my-config.yaml /tmp/out.duckdb \ --fmt duckdb 2>&1 | grep "Maximum resident"`".
   - *What happened:* `fabulexa-forge --help` gives `/bin/bash: line 1: fabulexa-forge: command not found`. Every other command in the skill uses `uv run`.
   - *What I did:* ran `uv run fabulexa-forge ...` throughout.
   - *The skill should have said:* `uv run fabulexa-forge ...` everywhere. The memory command should not pipe to `grep`, because that drops the export's exit code. Write the output to a log and read both the exit code and "Maximum resident set size".

8. **Re-running onto the same output fails, but the workflow tells you to re-run.**
   - *Skill (L287):* the same fixed `/tmp/out.duckdb` target on every run. L332: "Fix and re-run from step 4."
   - *What happened:* the second export to the same `.duckdb` failed with exit 1: `ERROR: failed to write table 'dim_rider' to docs/sprints/authoring-surface/skill-test/out/rs.duckdb: Catalog Error: Table with name "dim_rider" already exists!`
   - *What I did:* deleted the output file before every run.
   - *The skill should have said:* the duckdb target must not already exist; remove it first or write a fresh path each time. It should also say the export writes `<stem>-dimensional-manifest.json` and `<stem>-dimensional-readme.md` next to the dataset.

9. **"A queue's waiters are the waits" is misleading for a wait-to-match question.**
   - *Skill (L44-45):* "an engine kind marked `dimension` can hold the fact your consumer most wants in its collection (a queue's waiters are the waits)". L438-440: "A collection is a fact at membership grain. One row per interval: who waited (`engine__queue.waiters`)".
   - *What happened:* the waiters collection holds only the 840 trips that arrived when every driver was busy. The other 567 trips were matched at once (mean 22.4 s), never queued and never entered `matching`. Waiters alone give a mean wait of 1508.5 s. The real wait to match across all trips is 923.5 s mean, 437.8 s median.
   - *What I did:* kept `fact_match_wait` for the queued subset and added `fact_trip_match`. It is a `history_point` grain on `state__trip = en_route` with an `elapsed` column counting from `requested` (the `derived-elapsed` recipe). The skill never mentions `elapsed` for wait questions.
   - *The skill should have said:* a queue's waiters are the *conditional* wait, only those who queued. For the unconditional wait from request to service, use `elapsed` on the lifecycle history, or `history_interval` time in state. Check by comparing the waiter count to the subject's record count.

10. **"When it mirrors the states" needs a census check.**
    - *Skill (L398-399):* "a `history_interval` fact over `state__<L>` (or over the author's own status property when it mirrors the states)".
    - *What happened:* `prop__status`'s description reads "Trip lifecycle stage — requested, matching, en_route, on_trip, completed, or cancelled". Its history never records `matching`: 5420 rows against 6260 for `state__trip`. A timeline built on `status` would have silently lost all 840 queue intervals.
    - *What I did:* built `fact_trip_state` on `state__trip`, after checking both series' value counts in `history`.
    - *The skill should have said:* a status property mirrors the lifecycle only if its history row count, and its values, match `state__<L>`'s. Compare the two census lines, and run the value query on `history`, before choosing.

11. **The step-1 reports hide the columns I needed most.**
    - *Skill (L159-162):* "Every value column of every records and membership table". The script at L173 skips any column not starting with `("prop__", "elem__", "member__")`.
    - *What happened:* `created_sim_time`, `deactivated_at`, `presentation_id` and `record_index` never appear. They became `requested_at`, `ended_at` and every key. The skill never lists what a records grain exposes besides `prop__*`, and never says `derived: timestamp` accepts `created_sim_time` / `deactivated_at` (it does).
    - *What I did:* listed every column of every table with a one-line script of my own over `base.json`.
    - *The skill should have said:* print the non-prop columns too, or list the records-grain surface (`record_id`, `presentation_id`, `record_index`, `created_sim_time`, `deactivated_at`, `active`, `origin`) and which of them work as timestamp sources.

12. **No step shows the role names you need for the `where` clause.**
    - *Skill (L440-445):* "who was bound into which role (`<type>.roles__bound`, narrowed by `elem__role_name`) ... with `where: {elem__role_name: <role>}` on the `fk`". The values script at L244 is framed as `records__<type> prop__<p>`.
    - *What happened:* the reports print the `elem__role_name` column but not its values. Here they are `rider`, `driver` and `pickup_zone` (not `zone`). `init`'s commented FK candidates are named by member kind (`bound_zone_id`), not by role, which hides that the role is `pickup_zone`.
    - *What I did:* ran a grouped count of `elem__role_name` / `member__bound__kind` on `membership__trip__roles__bound` through the gate.
    - *The skill should have said:* before writing a roles fk, run the values script on `membership__<kind>__roles__bound elem__role_name`. Role names are not kind names.

13. **The generated README describes tables in engine terms, and the skill never mentions the fix.**
    - *Skill (L614-617):* "check each table once against the atlas's intent ... and any `readme_overlay` describes what this config builds."
    - *What happened:* the generated readme described `fact_match_wait` as "Membership table of every record currently waiting for a unit governed by this queue". That is wrong for a table of past waits. `fact_driver_assignment` became "Membership table of every record currently holding one or more units of this row". `dim_trip` and `fact_trip` inherited "the transactional fact whose history-tracked status becomes the CDC changelog". FK and `elapsed` columns got no description at all.
    - *What I did:* added per-table and per-column `description:` overrides (the `table-descriptions` recipe) and re-checked the readme.
    - *The skill should have said:* read the generated `<stem>-dimensional-readme.md` as part of step 5, and override any table or column description that is in engine terms or missing with `description:`. Name that recipe.

14. **The empty-kind rule reads as "ship empty tables" in dimensional.**
    - *Skill (L472-477):* "**An empty engine kind or collection is a world fact, not a reason to exclude.** ... Ship the table the shape calls for and allowlist it in `expected-empty.yaml` ... Excluding it hides an honest fact".
    - *What happened:* for a dimensional warehouse, `engine__pairing` (0 rows) and `trip.roles__output` (0 rows) answer no analyst question and nothing references them. The rule's wording pushes toward shipping two empty facts anyway.
    - *What I did:* shipped neither, recorded the census line for each in the decision log, and needed no `expected-empty.yaml`.
    - *The skill should have said:* in dimensional, "the shape calls for" means a table the analyst model needs. Don't add an empty engine kind just to ship it; record it in the decision log. Base is the mode where every kind ships.

15. **Small friction.**
    - **L134:** `print("scenario:", s.get("scenario_name", "-"), ...)` prints `-`, because this sidecar has no `scenario_name` key. Only `scenario_description` exists.
    - **L587-588:** the gate example shows `--expected-empty my-expected-empty.yaml` as if it were required. `run_gates.sh` makes it optional (default: allowlist nothing). The skill should say to leave it out when no table is empty.
    - **L581-592:** the scd2 gate passes without checking anything when there is no Type-2 dim, as here. Worth a line, so a PASS there isn't over-read.
    - **L105:** `date_dimension` is listed but nothing says how to choose the range. I derived it from `runtime.start_datetime` (2026-01-05) plus the history's max sim_time (604250968952367 ns, about 6.99 days). The skill also never says sim_time is in nanoseconds; only the recipes do.
    - **L274-281:** the recipe-fixture build writes to `/tmp/recipe-emit`, outside a session's scratch directory. I skipped the fixture and iterated against the real emit.
    - **L97:** `init` also proposes a journey fact named `fact_trip_trip` (type plus lifecycle name) and a Type-2 `dim_driver` that carries `capacity__allocated` (190x), keyed `[id, valid_from]`. The skill's rules catch both, but it never warns that `init` proposes them.
