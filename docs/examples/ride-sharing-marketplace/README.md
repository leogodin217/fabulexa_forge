# ride-sharing-marketplace — thirty days of a two-sided market

Three city zones, thirty days from 2026-01-09: each zone makes its own
riders and drivers, 2,421 riders request 7,045 trips and 2,073 drivers log on
to carry them, and 6,520 matches tie one rider to one driver for one trip.
Nothing about wait, match success or surge is written into the data: each
emerges from the moment-to-moment balance of riders seeking and drivers free
in each zone, which the zones publish as two pressure signals and answer
with two pulls on their own signups and log-ons.

Six configs read the same data. The warehouse (`dimensional.yaml`) holds the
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
| `dimensional.yaml` | The analytics star: `dim_rider`, `dim_driver`, `dim_zone` (with each zone's shares), `dim_date`, `fact_match`, the two journeys (`fact_rider_journey`, `fact_driver_journey`), where each driver was (`fact_driver_zone`), the two surge signals (`fact_zone_demand_pressure`, `fact_zone_supply_pressure`), the surge's two pulls (`fact_zone_rider_pull`, `fact_zone_driver_pull`) and `fact_rider_loyalty` | Wait and match success by zone and hour, surge and its response, supply deserts and where their drivers go, loyalty churn |
| `source.yaml` | The platform's app database: `riders`, `drivers`, `zones`, `matches` and the `versions` audit log | The state tables show each row as it stood at the end of the data; every timeline is in the audit log |
| `base.yaml` | The answer key: one table per kind, every column, the same ids as `source.yaml` (`riders`, `drivers`, `zones`, `matches`, and the empty `engine__decision`) | Checking a student's answer row by row |
| `stream.yaml` | The live feed: `marketplace.rider`, `marketplace.driver`, `marketplace.zone` and `marketplace.match` | The app database going live, in the same words |
| `demo.yaml` | The mixer preset beside `stream.yaml` | Demand against supply against the surge signal, live |
| `corrupt.yaml` | Missing rider data, double-recorded matches, a telemetry outage | Finding the defects clean data never has |

`expected-empty.yaml` is the zero-row gate's allowlist: base's
`engine__decision` is the one table any config writes empty (this world makes
no decisions). Each config's header records what it keeps, what it drops and
why, with counts from the emit.

## Running them

From the repo root; output paths are yours. A run creates the directories it
needs and never writes over an earlier one: remove the files or tables the
refusal names, or write to a new path.

```bash
uv run fabulexa-forge export docs/examples/ride-sharing-marketplace/bundle docs/examples/ride-sharing-marketplace/dimensional.yaml out/warehouse.duckdb --fmt duckdb
uv run fabulexa-forge export docs/examples/ride-sharing-marketplace/bundle docs/examples/ride-sharing-marketplace/source.yaml      out/appdb.duckdb     --fmt duckdb
uv run fabulexa-forge export docs/examples/ride-sharing-marketplace/bundle docs/examples/ride-sharing-marketplace/base.yaml        out/answers.duckdb   --fmt duckdb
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
-- Downtown  3,003 requests, 2,868 matched (95.5%), 0.6 min mean wait
-- Midtown   2,436 requests, 2,260 matched (92.8%), 0.7 min
-- Riverside 1,606 requests, 1,392 matched (86.7%), 1.0 min
```

Riverside is the supply desert: it has the fewest drivers based in it (554
of 2,073, by `dim_driver.base_zone_id`), and each trip moves its driver on to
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
-- the evening peak is the busiest: 17:00 439 requests, 18:00 432,
-- 19:00 484, 20:00 471 (each 94 to 96% matched); the small hours match
-- least: 04:00 196 requests, 83.7% matched, 1.0 min mean wait
```

`fact_match` is the same 6,520 matches from the other side: one row per
match, with `fact_match.rider_id`, `fact_match.driver_id`,
`fact_match.pickup_zone_id`, `fact_match.matched_at` and
`fact_match.released_at`. The 525 requests that never matched are the 525
abandoned requests (`waiting` then `penalty`); none is still waiting at the
end of the data.

## Lesson two: surge, from the two pressures

Each zone publishes a demand signal (its pending riders through a transfer
curve) and a supply signal (its free drivers through the same curve), each
1.0 when neutral. `fact_zone_demand_pressure` and `fact_zone_supply_pressure`
hold one row per interval a value held. Local surge is the one read against
the other: where demand pressure outruns supply pressure, the zone surges.
Both values are text (the history's), so cast them. An interval still open at
the end of the data has no `exited_at`; the queries here count it up to that
instant, 2026-02-08:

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
-- Downtown 31 intervals, 33.0 surge hours, peak 2.5
-- Midtown 54, 59.0 hours, peak 2.5
-- Riverside 62, 68.0 hours, peak 2.0
```

The zone that surges most is the zone that matches least: Riverside's riders
outrun its drivers about twice as long as Downtown's.

The market answers. Each zone makes its own riders and drivers at its share
of the city's rates (`dim_zone.rider_share`, `dim_zone.driver_share`), and
surge scales both: `fact_zone_rider_pull.rider_pull` drops below 1.0 to damp
a surging zone's signups and `fact_zone_driver_pull.driver_pull` rises above
1.0 to pull drivers in. The two pulls move together, so the hours a zone's
driver pull is lifted are the hours its rider pull is damped. Set the shares
each zone made against the shares it was given:

```sql
-- on the dimensional.yaml export
select zone_name,
       rider_share,
       round(riders / sum(riders) over (), 3) as rider_share_made,
       driver_share,
       round(drivers / sum(drivers) over (), 3) as driver_share_made,
       pulled_hours
from dim_zone
join (select pickup_zone_id as zone_id, count(*) as riders from dim_rider group by 1) using (zone_id)
join (select base_zone_id as zone_id, count(*) as drivers from dim_driver group by 1) using (zone_id)
join (select zone_id,
             round(sum(epoch(coalesce(exited_at, timestamp '2026-02-08') - entered_at))
                   filter (where cast(driver_pull as double) > 1) / 3600, 1) as pulled_hours
      from fact_zone_driver_pull
      group by 1) using (zone_id)
order by zone_name;
-- Downtown  0.4 riders 0.418, 0.4 drivers 0.378, pulled 50.0 hours
-- Midtown   0.35 riders 0.345, 0.35 drivers 0.355, pulled 112.0 hours
-- Riverside 0.25 riders 0.238, 0.25 drivers 0.267, pulled 152.0 hours
```

Riverside, pulled longest, made fewer riders and more drivers than its
share; Downtown, pulled least, the reverse.

Where do the deserts come from? A trip leaves its driver in the rider's
drop-off zone, and not every driver goes straight home. `fact_driver_zone`
has one row per stay of a driver in a zone: `fact_driver_zone.zone_id` is
where the driver was, `dim_driver.base_zone_id` is where it is based. Add up
the hours both ways to see which zones the drivers drain into. A driver's
last stay has no `fact_driver_zone.exited_at`, even after the driver logs
off, so end it at the driver's `offline` row, or, for a driver still online,
at the end of the data (`2026-02-08`):

```sql
-- on the dimensional.yaml export
select zone_name,
       round(sum(hours) filter (where dim_zone.zone_id = stay_zone_id), 1) as hours_in_zone,
       round(sum(hours) filter (where dim_zone.zone_id = base_zone_id), 1) as hours_of_drivers_based_there
from (select fact_driver_zone.zone_id as stay_zone_id,
             base_zone_id,
             epoch(coalesce(fact_driver_zone.exited_at, logged_off_at, timestamp '2026-02-08')
                   - fact_driver_zone.entered_at) / 3600 as hours
      from fact_driver_zone
      join dim_driver using (driver_id)
      left join (select driver_id, entered_at as logged_off_at
                 from fact_driver_journey
                 where state = 'offline') using (driver_id))
join dim_zone on dim_zone.zone_id in (stay_zone_id, base_zone_id)
group by zone_name
order by zone_name;
-- Downtown  3,440.7 hours in the zone, 2,664.3 hours of drivers based there
-- Midtown   2,314.6, 2,690.8
-- Riverside 1,699.4, 2,099.6
```

Trips drain drivers into Downtown. Riverside, the zone that matches least,
loses a fifth of its own drivers' hours. Drivers also pick up riders where
they end up: on 1,820 of the 6,520 matches the driver was away from its base
(`fact_match.pickup_zone_id`, the zone rider and driver were both in, is not
the driver's `dim_driver.base_zone_id`).

## Lesson three: who rides again?

Every request that resolves ends in `idle`, whatever its outcome (one is
still in flight at the end of the data): a completed ride goes through
`tally` (the band may climb a tier), a bad outcome through `penalty` (the
band drops a tier). From `idle` the rider rides again (a new `requesting`
row) or stays idle, and the band it holds keys the chance.
An idle row still open at the end of the data is a rider that has not come
back:

```sql
-- on the dimensional.yaml export
select fact_rider_loyalty.loyalty_band,
       count(*) as idles,
       count(fact_rider_journey.exited_at) as rode_again,
       round(100.0 * count(fact_rider_journey.exited_at) / count(*), 1) as rode_again_pct
from fact_rider_journey
join fact_rider_loyalty
  on fact_rider_loyalty.rider_id = fact_rider_journey.rider_id
 and fact_rider_journey.entered_at >= fact_rider_loyalty.entered_at
 and (fact_rider_loyalty.exited_at is null
      or fact_rider_journey.entered_at < fact_rider_loyalty.exited_at)
where fact_rider_journey.state = 'idle'
group by 1
order by 1;
-- gold 1,100 idles, 999 rode again (90.8%); new 4,213, 2,305 (54.7%);
-- silver 1,731, 1,320 (76.3%)
```

A bad outcome costs twice: the ride, and a tier of the band that brings the
rider back. No rider is ever deactivated; a rider who stops riding simply
stays `idle`.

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
-- enroute 1,954 (declined), waiting 525 (abandoned), arrived 465 (no-show)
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
-- 0 status changes to waiting; 805 journey steps into waiting; 7,045 requests
```

The live feed is the same: `marketplace.rider` carries the status and not the
journey, so the feed shows when a request resolved but not when it began.

## The corrupted extract

`corrupt.yaml` writes a corrupted emit and `defects.json`, its answer key: 585
defects in three families. Export the corrupted emit with any config; the
queries below run on both exports and the comments give both answers.

**Missing payment cards, not at random.** 96 riders lose their card, drawn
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
-- corrupted: new 90 of 1,908, silver 5 of 411, gold 1 of 102
```

121 riders lose their `dim_rider.app_user_agent`, uniformly.

**Double-recorded matches.** 13 matches are written twice. Every reference
`fact_match` resolves joins on the doubled id, so each shows as 32 rows:

```sql
-- on the dimensional.yaml export
select count(*) as match_rows, count(distinct match_id) as matches
from fact_match;
-- clean: 6,520 rows, 6,520 matches; corrupted: 6,923 rows, 6,520 matches
```

**A telemetry outage.** Every rider journey step written in two windows
(2026-01-30 18:41 to 20:38, the evening peak; 2026-02-01 13:19 to 15:19) is
lost: 355 steps. `fact_rider_journey` has 36,768 rows instead of 37,123, and
on those two days `fact_rider_journey.entered_date_key` counts 1,079 and
1,214 steps instead of 1,314 and 1,334.

`defects.json` lists every defect with the record it hit and the conformance
checks it breaks (by class: missing_value 217, duplicate_row 13,
dropped_event 355). Hand it out as the answer key, or withhold it as the
exercise.

## What the configs cannot show

- Why a driver declined or a rider gave up: no reason is recorded.
- A price: the pressures are the surge's inputs, not a fare.

## Pointers

- `docs/examples/ride-sharing-marketplace/bundle/ATLAS.md`: the world's own
  description of its types, lifecycles and streams.
- `docs/architecture/`: `source.md`, `streaming.md`, `dimensional.md`,
  `base.md` and `corrupters.md` for each mode's semantics.
