# ride-sharing-marketplace — thirty days of a two-sided market

Three city zones, thirty days from 2026-01-09: 2,369 riders request 6,786
trips and 2,162 drivers log on to carry them, and 6,233 matches tie one rider
to one driver for one trip. Nothing about wait, match success or surge is
written into the data: each emerges from the moment-to-moment balance of
riders seeking and drivers free in each zone, which the zones publish as two
pressure signals.

Six configs read the same emit. The warehouse (`dimensional.yaml`) holds the
matches and every timeline that explains them; the app database
(`source.yaml`) and the live feed (`stream.yaml`) speak the platform's words
(`riders`, `drivers`, `zones`, `matches`); the answer key (`base.yaml`) hides
nothing; `corrupt.yaml` breaks the data the way a real platform's arrives.
Open `dimensional.yaml` first: its header is the world's census and its
tables are the lesson.

## The bundle

Every command reads one emit (`run.duckdb` + `base.json`, with `ATLAS.md`
beside them) from `docs/examples/ride-sharing-marketplace/bundle`. The bundle
is not committed. Build it with the simulation repo's
`tools/regen_example_bundles.sh ride-sharing-marketplace`, or point the
commands at any ride-sharing-marketplace emit.

## The configs

| Config | Shape | What it teaches |
|---|---|---|
| `dimensional.yaml` | The analytics star: `dim_rider`, `dim_driver`, `dim_zone`, `dim_date`, `fact_match`, the two journeys (`fact_rider_journey`, `fact_driver_journey`), the two surge signals (`fact_zone_demand_pressure`, `fact_zone_supply_pressure`) and `fact_rider_loyalty` | Wait and match success by zone and hour, surge, supply deserts, loyalty churn |
| `source.yaml` | The platform's app database: `riders`, `drivers`, `zones`, `matches` and the `versions` audit log | The state tables hold only the horizon; every timeline is in the audit log |
| `base.yaml` | The answer key: one table per kind, every column, the same ids as `source.yaml` (`riders`, `drivers`, `zones`, `matches`, and the empty `engine__decision`) | Checking a student's answer row by row |
| `stream.yaml` | The live feed: `marketplace.rider`, `marketplace.driver`, `marketplace.zone` and `marketplace.match` | The app database going live, in the same words |
| `demo.yaml` | The mixer preset beside `stream.yaml` | Demand against supply against the surge signal, live |
| `corrupt.yaml` | Missing rider data, double-recorded matches, a telemetry outage | Finding the defects a clean emit never has |

`expected-empty.yaml` is the zero-row gate's allowlist: base's
`engine__decision` is the one table any config writes empty (this world makes
no decisions). Each config's header records what it keeps, what it drops and
why, with counts from the emit.

## Running them

From the repo root; output paths are yours. A `.duckdb` target must not exist
yet, and a stream's output directory must.

```bash
uv run fabulexa-forge export docs/examples/ride-sharing-marketplace/bundle docs/examples/ride-sharing-marketplace/dimensional.yaml out/warehouse.duckdb --fmt duckdb
uv run fabulexa-forge export docs/examples/ride-sharing-marketplace/bundle docs/examples/ride-sharing-marketplace/source.yaml      out/appdb.duckdb     --fmt duckdb
uv run fabulexa-forge export docs/examples/ride-sharing-marketplace/bundle docs/examples/ride-sharing-marketplace/base.yaml        out/answers.duckdb   --fmt duckdb
mkdir -p out/feed
uv run fabulexa-forge stream docs/examples/ride-sharing-marketplace/bundle docs/examples/ride-sharing-marketplace/stream.yaml --fmt jsonl --sink file --out out/feed --fast
make mixer-demo EXAMPLE=ride-sharing-marketplace    # the live board; see dev/demo/README.md
uv run fabulexa-forge corrupt docs/examples/ride-sharing-marketplace/bundle --config docs/examples/ride-sharing-marketplace/corrupt.yaml --out out/corrupt
uv run fabulexa-forge export out/corrupt docs/examples/ride-sharing-marketplace/dimensional.yaml out/messy.duckdb --fmt duckdb
```

Timestamps render as wallclock through the emit's own anchor
(2026-01-09T00:00 UTC); no `rebase:` is needed.

## Lesson one: how long do riders wait, and who gets a driver?

A request is a `requesting` row of `fact_rider_journey`. If a free driver is
in the rider's zone, the next step is `enroute` (matched); if not, the rider
is `waiting`, and the step after that is `enroute` or, when the rider gives
up, `penalty`. Skipping the `waiting` rows, the step after each request is
its outcome, and its `fact_rider_journey.entered_at` is when the request
resolved. `dim_rider.pickup_zone_id` says which zone the rider hails from:

```sql
-- on the dimensional.yaml export
select zone_name,
       count(*) as requests,
       count(*) filter (where outcome = 'enroute') as matched,
       round(100.0 * count(*) filter (where outcome = 'enroute') / count(*), 1) as match_pct,
       round(avg(epoch(resolved_at - entered_at)) filter (where outcome = 'enroute') / 60, 1) as mean_wait_minutes
from (select rider_id, state as step, entered_at,
             lead(state) over (partition by rider_id order by entered_at) as outcome,
             lead(entered_at) over (partition by rider_id order by entered_at) as resolved_at
      from fact_rider_journey
      where state <> 'waiting')
join dim_rider using (rider_id)
join dim_zone on dim_zone.zone_id = dim_rider.pickup_zone_id
where step = 'requesting'
group by zone_name
order by zone_name;
-- Downtown  2,881 requests, 2,814 matched (97.7%), 0.5 min mean wait
-- Midtown   2,370 requests, 2,133 matched (90.0%), 0.7 min
-- Riverside 1,535 requests, 1,286 matched (83.8%), 1.0 min
```

Riverside is the supply desert: it has the fewest drivers based in it (570
of 2,162, by `dim_driver.base_zone_id`), and each trip moves its driver on to
the rider's drop-off zone. By hour of day the same query, grouped on
`hour(entered_at)` instead of the zone, shows the rush:

```sql
-- on the dimensional.yaml export
select hour(entered_at) as hour_of_day,
       count(*) as requests,
       round(100.0 * count(*) filter (where outcome = 'enroute') / count(*), 1) as match_pct,
       round(avg(epoch(resolved_at - entered_at)) filter (where outcome = 'enroute') / 60, 1) as mean_wait_minutes
from (select rider_id, state as step, entered_at,
             lead(state) over (partition by rider_id order by entered_at) as outcome,
             lead(entered_at) over (partition by rider_id order by entered_at) as resolved_at
      from fact_rider_journey
      where state <> 'waiting')
where step = 'requesting'
group by 1
order by 1;
-- the evening peak is the busiest: 17:00 392 requests, 18:00 482,
-- 19:00 444, 20:00 480 (each 91 to 96% matched); the small hours match
-- least: 05:00 209 requests, 83.7% matched, 1.1 min mean wait
```

`fact_match` is the same 6,233 matches from the other side: one row per
match, with `fact_match.rider_id`, `fact_match.driver_id`,
`fact_match.pickup_zone_id`, `fact_match.matched_at` and
`fact_match.released_at`. The 553 requests that never matched are 552 riders
who gave up (`waiting` then `penalty`) and one still waiting at the horizon.

## Lesson two: surge, from the two pressures

Each zone publishes a demand signal (its pending riders through a transfer
curve) and a supply signal (its free drivers through the same curve), each
1.0 when neutral. `fact_zone_demand_pressure` and `fact_zone_supply_pressure`
hold one row per interval a value held. Local surge is the one read against
the other: where demand pressure outruns supply pressure, the zone surges.
Both values are text (the history's), so cast them:

```sql
-- on the dimensional.yaml export
select zone_name,
       count(*) as surge_intervals,
       round(sum(epoch(least(coalesce(fact_zone_demand_pressure.exited_at, timestamp '2026-02-08'),
                             coalesce(fact_zone_supply_pressure.exited_at, timestamp '2026-02-08'))
                       - greatest(fact_zone_demand_pressure.entered_at,
                                  fact_zone_supply_pressure.entered_at))) / 3600, 1) as surge_hours,
       max(cast(demand_pressure as double) / cast(supply_pressure as double)) as peak_surge
from fact_zone_demand_pressure
join fact_zone_supply_pressure using (zone_id)
join dim_zone using (zone_id)
where fact_zone_demand_pressure.entered_at < coalesce(fact_zone_supply_pressure.exited_at, timestamp '2026-02-08')
  and fact_zone_supply_pressure.entered_at < coalesce(fact_zone_demand_pressure.exited_at, timestamp '2026-02-08')
  and cast(demand_pressure as double) > cast(supply_pressure as double)
group by zone_name
order by zone_name;
-- Downtown 18 intervals, 18.0 surge hours, peak 2.0
-- Midtown 51, 54.0 hours, peak 2.5
-- Riverside 67, 72.0 hours, peak 2.5
```

The zone that surges most is the zone that matches least: Riverside's riders
outrun its drivers four times as long as Downtown's. Read the surge against
`fact_driver_journey` (drivers `repositioning` home) and
`fact_rider_loyalty` (a bad outcome drops a rider's band a tier before the
rider lapses) for where the deserts come from and what they cost.

## The traps

**No decisions: the matches are the events.** This world records no
decision; `engine__decision` ships empty in the answer key, and neither the
warehouse nor the app database has an events table. Every event a student
looks for is a match (`fact_match`, `matches`) or a step of a journey.

**The outcomes are in the journey, not in a status.** The state a rider
leaves into `penalty` names the bad outcome: after `waiting` the rider gave
up, after `enroute` the driver declined, after `arrived` the rider did not
show.

```sql
-- on the dimensional.yaml export
select state as left_from, count(*) as bad_outcomes
from (select state,
             lead(state) over (partition by rider_id order by entered_at) as next_state
      from fact_rider_journey)
where next_state = 'penalty'
group by state
order by bad_outcomes desc;
-- enroute 1,918 (declined), waiting 552 (abandoned), arrived 417 (no-show)
```

**The status column hides the wait.** In the app database `riders.status` is
the app's stage and never says `waiting`; `riders.journey_state` is the
dispatch system's step. A student who reads the wait from the status audit
trail finds none:

```sql
-- on the source.yaml export
select count(*) filter (where json_extract_string(changes, '$.status[1]') = 'waiting') as status_waiting,
       count(*) filter (where json_extract_string(changes, '$.journey_state[1]') = 'waiting') as journey_waiting,
       count(*) filter (where json_extract_string(changes, '$.journey_state[1]') = 'requesting') as requests
from versions
where item_type = 'rider';
-- 0 status changes to waiting; 813 journey steps into waiting; 6,786 requests
```

The live feed is the same: `marketplace.rider` carries the status and not the
journey, so the feed shows when a request resolved but not when it began.

## The corrupted extract

`corrupt.yaml` writes a corrupted emit and `defects.json`, its answer key: 456
defects in three families. Export the corrupted emit with any config; the
queries below run on both exports and the comments give both answers.

**Missing payment cards, not at random.** 94 riders lose their card, drawn
with a rider still in the `new` band weighted four times one in silver or
gold, the cohort not yet onboarded:

```sql
-- on the dimensional.yaml export
select loyalty_band,
       count(*) as riders,
       count(*) filter (where payment_card is null) as no_card
from dim_rider
join fact_rider_loyalty using (rider_id)
where exited_at is null
group by loyalty_band
order by riders desc;
-- clean: no rider without a card
-- corrupted: new 91 of 1,915, silver 3 of 355, gold 0 of 99
```

118 riders lose their `dim_rider.app_user_agent`, uniformly.

**Double-recorded matches.** 12 matches are written twice. Every reference
`fact_match` resolves joins on the doubled id, so each shows as 32 rows:

```sql
-- on the dimensional.yaml export
select count(*) as match_rows, count(distinct match_id) as matches
from fact_match;
-- clean: 6,233 rows, 6,233 matches; corrupted: 6,605 rows, 6,233 matches
```

**A telemetry outage.** Every rider journey step written in two evening
windows (2026-01-30 17:01 to 18:30, 2026-02-01 18:59 to 20:58) is lost: 232
steps. `fact_rider_journey` has 35,375 rows instead of 35,607, and on those
two days `fact_rider_journey.entered_date_key` counts 1,068 and 927 steps
instead of 1,190 and 1,037.

`defects.json` lists every defect with the record it hit and the conformance
checks it breaks (by class: missing_value 212, duplicate_row 12,
dropped_event 232). Hand it out as the answer key, or withhold it as the
exercise.

## What the configs cannot show

- Why a driver declined or a rider gave up: no reason is recorded.
- A price: the pressures are the surge's inputs, not a fare.
- Where a driver was when matched: the warehouse ships no fact over the
  driver's current zone (`dimensional.yaml`'s header says why); the app
  database's `drivers.current_zone_id` and its changes in the audit log do.

## Pointers

- `docs/examples/ride-sharing-marketplace/bundle/ATLAS.md`: the world's own
  description of its types, lifecycles and streams.
- `docs/architecture/`: `source.md`, `streaming.md`, `dimensional.md`,
  `base.md` and `corrupters.md` for each mode's semantics.
