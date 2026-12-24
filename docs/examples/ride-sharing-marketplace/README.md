# ride-sharing-marketplace — thirty days of a two-sided market

Three city zones, thirty days from 2026-01-09: each zone makes its own
riders and drivers, 2,454 riders request 6,949 trips and 2,040 drivers log on
to carry them, and 6,374 matches tie one rider to one driver for one trip.
Nothing about wait, match success or surge is written into the data: each
emerges from the moment-to-moment balance of riders waiting and drivers free
in each zone, which the zones publish as two pressure signals and answer
with two multipliers on their own signups and log-ons.

Six configs read the same data. The warehouse (`dimensional.yaml`) holds the
matches and every timeline that explains them; the app database
(`source.yaml`) and the live feed (`stream.yaml`) speak the platform's words
(`riders`, `drivers`, `zones`, `matches`); the answer key (`base.yaml`) adds
the columns they leave out; `corrupt.yaml` breaks the data the way a real
platform's arrives.
Open `dimensional.yaml` first: its header is the world's census and its
tables are the lesson.

## The bundle

Every command reads one emit (`run.duckdb` + `base.json`, with `ATLAS.md`
beside them) from `docs/examples/ride-sharing-marketplace/bundle`. The
bundle is not committed. Download the published pack and put its bundle
there, from the repo root:

```bash
uv run fabulexa-forge datasets get ride-sharing-marketplace --dir out/ride-sharing-marketplace
mv out/ride-sharing-marketplace/bundle docs/examples/ride-sharing-marketplace/bundle
```

The pack also holds the warehouse, app database, answer key and live feed
configs, and `get` prints commands that run on it where it is. `demo.yaml`,
`corrupt.yaml` and this README stay in the repository.

## The configs

| Config | Shape | What it teaches |
|---|---|---|
| `dimensional.yaml` | The analytics star: `dim_rider`, `dim_driver`, `dim_zone` (with each zone's shares), `dim_date`, `fact_match`, the two state histories (`fact_rider_state_history`, `fact_driver_state_history`), where each driver was (`fact_driver_zone`), the two surge signals (`fact_zone_demand_pressure`, `fact_zone_supply_pressure`), the surge's two multipliers (`fact_zone_rider_signup_multiplier`, `fact_zone_driver_logon_multiplier`) and `fact_rider_loyalty` | Wait and match success by zone and hour, surge and its response, supply deserts and where their drivers go, loyalty churn |
| `source.yaml` | The platform's app database: `riders`, `drivers`, `zones`, `matches` and the `versions` audit log | The state tables show each row as it stood at the end of the data; every timeline is in the audit log |
| `base.yaml` | The answer key: one table per kind, every column of the same table in `source.yaml` but `updated_at`, and more, the same ids (`riders`, `drivers`, `zones`, `matches`, and the empty `engine__decision`) | Checking a student's answer row by row |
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

A request is a `requesting` row of `fact_rider_state_history`. If a free driver is
in the rider's zone, the next step is `enroute` (matched); if not, the rider
is `waiting`, and the step after that is `enroute` or, when the rider gives
up, `penalty`. Skipping the `waiting` rows, the step after each request is
its outcome, and its `fact_rider_state_history.entered_at` is when the request
resolved. `dim_rider.pickup_zone_id` says which zone the rider hails from:

```sql
-- on the dimensional.yaml export
select zone_name,
       count(*) as requests,
       count(*) filter (where outcome = 'enroute') as matched,
       round(100.0 * count(*) filter (where outcome = 'enroute') / count(*), 1) as match_pct,
       round(avg(epoch(resolved_at - entered_at)) filter (where outcome = 'enroute') / 60, 1) as mean_wait_minutes
from (select rider_id, dispatch_state as step, entered_at,
             lead(dispatch_state) over (partition by rider_id order by entered_at) as outcome,
             lead(entered_at) over (partition by rider_id order by entered_at) as resolved_at
      from fact_rider_state_history
      where dispatch_state <> 'waiting')
join dim_rider using (rider_id)
join dim_zone on dim_zone.zone_id = dim_rider.pickup_zone_id
where step = 'requesting'
group by zone_name
order by zone_name;
```

Result:

| zone_name | requests | matched | match_pct | mean_wait_minutes |
|---|---:|---:|---:|---:|
| Downtown | 2,969 | 2,843 | 95.8 | 0.6 |
| Midtown | 2,425 | 2,181 | 89.9 | 0.8 |
| Riverside | 1,555 | 1,350 | 86.8 | 0.8 |

Riverside is the supply desert: it has the fewest drivers based in it (544
of 2,040, by `dim_driver.base_zone_id`), and each trip moves its driver on to
the rider's drop-off zone. By hour of day the same query, grouped on
`hour(entered_at)` instead of the zone, shows the rush:

```sql
-- on the dimensional.yaml export
select hour(entered_at) as hour_of_day,
       count(*) as requests,
       round(100.0 * count(*) filter (where outcome = 'enroute') / count(*), 1) as match_pct,
       round(avg(epoch(resolved_at - entered_at)) filter (where outcome = 'enroute') / 60, 1) as mean_wait_minutes
from (select rider_id, dispatch_state as step, entered_at,
             lead(dispatch_state) over (partition by rider_id order by entered_at) as outcome,
             lead(entered_at) over (partition by rider_id order by entered_at) as resolved_at
      from fact_rider_state_history
      where dispatch_state <> 'waiting')
where step = 'requesting'
group by 1
order by 1;
```

Result:

| hour_of_day | requests | match_pct | mean_wait_minutes |
|---:|---:|---:|---:|
| 0 | 227 | 94.7 | 0.7 |
| 1 | 216 | 90.7 | 0.6 |
| 2 | 208 | 82.7 | 0.7 |
| 3 | 204 | 83.8 | 0.8 |
| 4 | 215 | 80.9 | 1.3 |
| 5 | 185 | 77.8 | 1.1 |
| 6 | 243 | 84.0 | 1.3 |
| 7 | 360 | 86.1 | 0.9 |
| 8 | 363 | 94.8 | 0.7 |
| 9 | 378 | 90.5 | 0.7 |
| 10 | 231 | 92.6 | 0.5 |
| 11 | 245 | 96.3 | 0.6 |
| 12 | 221 | 97.7 | 0.4 |
| 13 | 258 | 95.7 | 0.6 |
| 14 | 230 | 90.9 | 0.6 |
| 15 | 224 | 91.5 | 0.9 |
| 16 | 249 | 92.4 | 0.6 |
| 17 | 423 | 91.3 | 0.6 |
| 18 | 463 | 92.2 | 0.8 |
| 19 | 453 | 96.2 | 0.6 |
| 20 | 483 | 96.9 | 0.6 |
| 21 | 310 | 96.5 | 0.6 |
| 22 | 267 | 94.8 | 0.5 |
| 23 | 293 | 94.2 | 0.6 |

The evening peak, from 17:00 to the end of the 20:00 hour, is the busiest, and
91 to 97% of its requests are matched. The small hours match least: at 05:00
only 77.8% of requests find a driver, and from 04:00 to 06:00 a matched
rider waits 1.1 to 1.3 minutes on average, against 0.4 to 0.6 from 10:00 to
14:00.

`fact_match` is the same 6,374 matches from the other side: one row per
match, with `fact_match.rider_id`, `fact_match.driver_id`,
`fact_match.pickup_zone_id`, `fact_match.matched_at` and
`fact_match.released_at`. The 575 requests that never matched are the 575
abandoned requests (`waiting` then `penalty`); none is still waiting at the
end of the data.

## Lesson two: surge, from the two pressures

Each zone publishes a demand signal (its riders still waiting for a driver,
through a transfer curve) and a supply signal (its free drivers through the
same curve), each 1.0 when neutral. `fact_zone_demand_pressure` and
`fact_zone_supply_pressure` hold one row per interval a value held. Read the
one against the other: where demand pressure outruns supply pressure, waiting
riders outnumber free drivers and the zone surges.
Both values are numbers already, so the casts below change nothing. An
interval still open at the end of the data has no `exited_at`; the queries
here count it up to that instant, 2026-02-08:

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
```

Result:

| zone_name | surge_intervals | surge_hours | peak_surge |
|---|---:|---:|---:|
| Downtown | 12 | 13.0 | 3.0 |
| Midtown | 37 | 41.0 | 2.5 |
| Riverside | 40 | 43.0 | 2.5 |

The zone that surges most is the zone that matches least: Riverside's riders
outrun its drivers more than three times as long as Downtown's. That is not
all of the surge. A zone with no free driver surges even when nobody waits,
and then both pressures read 1.0: the multipliers below are at work for 53
hours in Downtown, 115 in Midtown and 139 in Riverside, about three to four
times the hours the pressures show. The pressures say why a zone surges; the
multipliers say when.

The market answers. Each zone makes its own riders and drivers at its share
of the city's rates (`dim_zone.rider_share`, `dim_zone.driver_share`), and
surge scales both: `fact_zone_rider_signup_multiplier.rider_signup_multiplier`
drops below 1.0 to damp a surging zone's signups and
`fact_zone_driver_logon_multiplier.driver_logon_multiplier` rises above 1.0 to
pull drivers in. The two multipliers move together, so the hours a zone's
driver log-ons are lifted are the hours its rider signups are damped. Set the
shares each zone made against the shares it was given:

```sql
-- on the dimensional.yaml export
select zone_name,
       rider_share,
       round(riders / sum(riders) over (), 3) as rider_share_made,
       driver_share,
       round(drivers / sum(drivers) over (), 3) as driver_share_made,
       boosted_hours
from dim_zone
join (select pickup_zone_id as zone_id, count(*) as riders from dim_rider group by 1) using (zone_id)
join (select base_zone_id as zone_id, count(*) as drivers from dim_driver group by 1) using (zone_id)
join (select zone_id,
             round(sum(epoch(coalesce(exited_at, timestamp '2026-02-08') - entered_at))
                   filter (where cast(driver_logon_multiplier as double) > 1) / 3600, 1) as boosted_hours
      from fact_zone_driver_logon_multiplier
      group by 1) using (zone_id)
order by zone_name;
```

Result:

| zone_name | rider_share | rider_share_made | driver_share | driver_share_made | boosted_hours |
|---|---:|---:|---:|---:|---:|
| Downtown | 0.4 | 0.411 | 0.4 | 0.372 | 53.0 |
| Midtown | 0.35 | 0.352 | 0.35 | 0.361 | 115.0 |
| Riverside | 0.25 | 0.237 | 0.25 | 0.267 | 139.0 |

Riverside, boosted longest, made fewer riders and more drivers than its
share; Downtown, boosted least, the reverse.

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
                 from fact_driver_state_history
                 where dispatch_state = 'offline') using (driver_id))
join dim_zone on dim_zone.zone_id in (stay_zone_id, base_zone_id)
group by zone_name
order by zone_name;
```

Result:

| zone_name | hours_in_zone | hours_of_drivers_based_there |
|---|---:|---:|
| Downtown | 3,290.9 | 2,580.5 |
| Midtown | 2,300.3 | 2,746.4 |
| Riverside | 1,711.5 | 1,975.7 |

Trips drain drivers into Downtown, out of both other zones: Midtown has 16%
fewer driver hours than its own drivers log, Riverside, the zone that
matches least, 13% fewer. Drivers also pick up riders where they end up: on
1,720 of the 6,374 matches the driver was away from its base
(`fact_match.pickup_zone_id`, the zone rider and driver were both in, is not
the driver's `dim_driver.base_zone_id`).

## Lesson three: who rides again?

Every request that resolves ends in `idle`, whatever its outcome (two are
still in flight at the end of the data): a completed ride goes through
`completed` (the band may climb a tier), a bad outcome through `penalty` (the
band drops a tier, unless it is still `new`). From `idle` the rider rides
again (a new `requesting` row) or stays idle, and the band it holds keys the
chance. An idle row still open at the end of the data is a rider that has not
come back:

```sql
-- on the dimensional.yaml export
select fact_rider_loyalty.loyalty_band,
       count(*) as idles,
       count(fact_rider_state_history.exited_at) as rode_again,
       round(100.0 * count(fact_rider_state_history.exited_at) / count(*), 1) as rode_again_pct
from fact_rider_state_history
join fact_rider_loyalty
  on fact_rider_loyalty.rider_id = fact_rider_state_history.rider_id
 and fact_rider_state_history.entered_at >= fact_rider_loyalty.entered_at
 and (fact_rider_loyalty.exited_at is null
      or fact_rider_state_history.entered_at < fact_rider_loyalty.exited_at)
where fact_rider_state_history.dispatch_state = 'idle'
group by 1
order by 1;
```

Result:

| loyalty_band | idles | rode_again | rode_again_pct |
|---|---:|---:|---:|
| gold | 997 | 902 | 90.5 |
| new | 4,333 | 2,359 | 54.4 |
| silver | 1,617 | 1,234 | 76.3 |

A bad outcome costs a silver or gold rider twice: the ride, and a tier of the
band that brings the rider back. A `new` rider has no tier to lose. No rider
is ever deactivated; a rider who stops riding simply stays `idle`.

## The traps

**No decisions: the matches are the events.** This world records no
decision; `engine__decision` ships empty in the answer key, and neither the
warehouse nor the app database has an events table. Every event a student
looks for is a match (`fact_match`, `matches`) or a step of a rider's or driver's state history.

**The outcomes are in the state history, not in a status.** The state a rider
leaves into `penalty` names the bad outcome: after `waiting` the rider gave
up, after `enroute` the driver declined, after `arrived` the rider did not
show.

```sql
-- on the dimensional.yaml export
select dispatch_state as left_from, count(*) as bad_outcomes
from (select dispatch_state,
             lead(dispatch_state) over (partition by rider_id order by entered_at) as next_state
      from fact_rider_state_history)
where next_state = 'penalty'
group by dispatch_state
order by bad_outcomes desc;
```

Result:

| left_from | bad_outcomes |
|---|---:|
| enroute | 2,024 |
| waiting | 575 |
| arrived | 452 |

**The status calls the wait `seeking`.** In the app database `riders.status`
is the app's stage; `riders.dispatch_state` is the dispatch system's step.
Both start each request at `requesting`, but the status never says
`waiting`: it reads `seeking` exactly while the step waits, and a request
matched at once goes from `requesting` straight to `matched`. A student who
looks for `waiting` in the status audit trail finds none; one who reads
`seeking` as the atlas's rider state `seeking` (a try that takes no time and
leaves no row) takes the wait for every request's search:

```sql
-- on the source.yaml export
select count(*) filter (where json_extract_string(changes, '$.status[1]') = 'waiting') as status_waiting,
       count(*) filter (where json_extract_string(changes, '$.status[1]') = 'seeking') as status_seeking,
       count(*) filter (where json_extract_string(changes, '$.dispatch_state[1]') = 'waiting') as dispatch_waiting,
       count(*) filter (where json_extract_string(changes, '$.status[1]') = 'requesting') as status_requests,
       count(*) filter (where json_extract_string(changes, '$.dispatch_state[1]') = 'requesting') as requests
from versions
where item_type = 'rider';
```

Result:

| status_waiting | status_seeking | dispatch_waiting | status_requests | requests |
|---:|---:|---:|---:|---:|
| 0 | 872 | 872 | 6,949 | 6,949 |

The live feed is the same: `marketplace.rider` carries the status and not the
dispatch step, so the feed shows when each request began, waited and matched, but
not when the driver reached the pickup: `matched` lasts from the match until
the rider is `on_trip`, `declined` or a `no_show`.

## The corrupted extract

`corrupt.yaml` writes a corrupted emit and `defects.json`, its answer key: 399
defects in three families. Export the corrupted emit with any config; the
queries below run on both exports, and each shows both results.

**Missing payment cards, not at random.** 98 riders lose their card, drawn
with a rider still in the `new` band weighted four times one in silver or
gold, the cohort not yet onboarded. In the clean data no rider is without a
card:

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
```

Result:

| loyalty_band | riders | no_card |
|---|---:|---:|
| new | 1,974 | 0 |
| silver | 385 | 0 |
| gold | 95 | 0 |

Result on the corrupted extract:

| loyalty_band | riders | no_card |
|---|---:|---:|
| new | 1,974 | 90 |
| silver | 385 | 8 |
| gold | 95 | 0 |

122 riders lose their `dim_rider.app_user_agent`, uniformly.

**Double-recorded matches.** 12 matches are written twice, so each shows as two
rows of `fact_match` with the same match id:

```sql
-- on the dimensional.yaml export
select count(*) as match_rows, count(distinct match_id) as matches
from fact_match;
```

Result:

| match_rows | matches |
|---:|---:|
| 6,374 | 6,374 |

Result on the corrupted extract:

| match_rows | matches |
|---:|---:|
| 6,386 | 6,374 |

**A telemetry outage.** Every rider dispatch step written in two windows
(2026-01-31 07:26 to 09:25, the morning peak; 2026-02-02 03:34 to 05:27) is
lost: 167 steps. `fact_rider_state_history` has 36,170 rows instead of 36,337, and
on those two days `fact_rider_state_history.entered_date_key` counts 1,317 and
1,099 steps instead of 1,420 and 1,163.

`defects.json` lists every defect with the record it hit and the conformance
checks it breaks (by class: missing_value 220, duplicate_row 12,
dropped_event 167). Hand it out as the answer key, or withhold it as the
exercise.

## What the configs cannot show

- Why a driver declined or a rider gave up: no reason is recorded.
- A price: the pressures are the surge's inputs, not a fare.

## Pointers

- `docs/examples/ride-sharing-marketplace/bundle/ATLAS.md`: the world's own
  description of its types, lifecycles and streams.
- `docs/architecture/`: `source.md`, `streaming.md`, `dimensional.md`,
  `base.md` and `corrupters.md` for each mode's semantics.
