# ride-sharing — one week of rider match-wait

One region, one week from 2026-01-05: twelve riders each request their own
trips through the day, 1,454 in all, and a fleet of six drivers picks them
up. Every driver shares one dispatch queue, so at the morning and evening
rush, when all six are busy, a trip waits for a driver; 914 trips waited,
from eight seconds to 98 minutes.

Five configs read the same emit. The warehouse (`dimensional.yaml`) and the
app database (`source.yaml`) show that wait; the answer key (`base.yaml`)
carries the queue (`dispatch_queues`) but no waits, and the live feed and its
mixer preset cannot show them (below). Open `dimensional.yaml` first: its
header is the world's census and its tables are the lesson.

## The bundle

Every command reads one emit (`run.duckdb` + `base.json`, with `ATLAS.md`
beside them) from `docs/examples/ride-sharing/bundle`. The bundle is not
committed. Build it with the simulation repo's
`tools/regen_example_bundles.sh ride-sharing`, or point the commands at any
ride-sharing emit.

## The configs

| Config | Shape | What it teaches |
|---|---|---|
| `dimensional.yaml` | The analytics star: `dim_rider`, `dim_zone`, `dim_driver`, `dim_date`, `fact_trip` (with its rider), `fact_trip_state` (the trip's journey), `fact_match_wait` (one row per wait), `fact_driver_assignment` and `fact_driver_busy` (the fleet's busy timeline) | How long riders wait for a driver, and when; the waits read against supply; each rider's own chain of trips |
| `source.yaml` | The platform's app database: `trips` (with `rider_id`), `riders`, `zones`, `drivers`, `trip_parties` (from where, with whom), `driver_assignments`, `dispatch_queues`, `dispatch_queue_waits` and the `versions` audit log | A normalized schema: the trip's own rider is a column, its pickup zone and driver live in a link table, the wait in the queue's |
| `base.yaml` | The answer key: one table per kind, every column but `origin` and `origin_number` (see `docs/architecture/origin-columns.md`), the same ids as `source.yaml` (`trips`, `riders`, `zones`, `drivers`, `pickup_assignments`, `dispatch_queues`, `engine__pairing`) | Checking a student's answer row by row |
| `stream.yaml` | The live feed: `rides.trip` (its rider, status and state changes) and `rides.driver` (busy flips) | A CDC feed of a normalized schema carries a record's own fields but no link table |
| `demo.yaml` | The mixer preset beside `stream.yaml`: two strips, no joins | Demand against supply, live |

`expected-empty.yaml` is the zero-row gate's allowlist: base's
`engine__pairing` is the one table any config writes empty (this world
declares no match). Each config's header records what it keeps, what it
drops and why, with counts from the emit.

## Running them

From the repo root; output paths are yours. A run creates the directories it
needs and never writes over an earlier one: remove the files or tables the
refusal names, or write to a new path.

```bash
uv run fabulexa-forge export docs/examples/ride-sharing/bundle docs/examples/ride-sharing/dimensional.yaml out/warehouse.duckdb --fmt duckdb
uv run fabulexa-forge export docs/examples/ride-sharing/bundle docs/examples/ride-sharing/source.yaml      out/appdb.duckdb     --fmt duckdb
uv run fabulexa-forge export docs/examples/ride-sharing/bundle docs/examples/ride-sharing/base.yaml        out/answers.duckdb   --fmt duckdb
uv run fabulexa-forge stream docs/examples/ride-sharing/bundle docs/examples/ride-sharing/stream.yaml --fmt jsonl --sink file --out out/feed --fast
make mixer-demo EXAMPLE=ride-sharing    # the live board; see dev/demo/README.md
```

Timestamps render as wallclock through the emit's own anchor
(2026-01-05T00:00 UTC); no `rebase:` is needed.

## The lesson: how long do riders wait?

In the warehouse, `fact_match_wait` holds one row per trip that found every
driver busy, from `fact_match_wait.queued_at` to `fact_match_wait.matched_at`:

```sql
-- on the dimensional.yaml export
select count(*) as waits,
       round(avg(epoch(matched_at - queued_at)) / 60, 1) as mean_wait_minutes
from fact_match_wait;
```

Result:

| waits | mean_wait_minutes |
|---:|---:|
| 914 | 21.9 |

The journey gives the same answer: the rows of `fact_trip_state` where
`fact_trip_state.state` is `matching` are the same 914 waits at the same
instants, one the queue's record of the wait and one the trip's.

```sql
-- on the dimensional.yaml export
select count(*) as waits,
       round(avg(epoch(exited_at - entered_at)) / 60, 1) as mean_wait_minutes
from fact_trip_state
where state = 'matching';
```

Result:

| waits | mean_wait_minutes |
|---:|---:|
| 914 | 21.9 |

A wait can also end without a driver, three ways: the rider gives up (their
patience runs out), the trip is turned away, or it leaves the line on its own (a
transition of its own, such as a cancellation, or the trip's record ends). The
wait's row then closes at that instant all the same, so `matched_at` is when the
trip left the queue, not proof of a match. The trip's next state tells which: in
`fact_trip_state`, the row whose `fact_trip_state.entered_at` is the wait's end is
`en_route` after a match, and anything else is a wait that ended without one.
In this world none did: the drivers' capacity holds number 1,454, one per
trip (the decision log of [`dimensional.yaml`](dimensional.yaml)), so every one
of the 914 waits ended in a match and `matched_at` is its instant.

When do they wait? Demand peaks at the morning and evening rush, the waits
pile up there, and they grow longest late in each rush, as the queue backs
up.

```sql
-- on the dimensional.yaml export
select hour(queued_at) as hour_of_day,
       count(*) as waits,
       round(avg(epoch(matched_at - queued_at)) / 60, 1) as mean_wait_minutes
from fact_match_wait
group by 1
order by 1;
```

Result:

| hour_of_day | waits | mean_wait_minutes |
|---:|---:|---:|
| 7 | 93 | 8.1 |
| 8 | 135 | 17.7 |
| 9 | 197 | 32.1 |
| 10 | 29 | 32.0 |
| 11 | 7 | 33.6 |
| 12 | 1 | 13.5 |
| 16 | 102 | 9.4 |
| 17 | 165 | 19.0 |
| 18 | 161 | 29.6 |
| 19 | 24 | 21.9 |

No trip waited in any other hour.

Read them against supply: `fact_driver_busy.busy` is `'1'` over each interval
a driver carried a trip, and `fact_driver_assignment` is each trip a driver
carried. The queue is first-in, first-out: `fact_match_wait.join_index` is the
queue's join order, and ordering the waits by `matched_at` gives the same
order.

```sql
-- on the dimensional.yaml export
select count(*) as out_of_order
from (select join_index,
             row_number() over (order by matched_at) - 1 as matched_order
      from fact_match_wait)
where join_index <> matched_order;
```

Result:

| out_of_order |
|---:|
| 0 |

In the app database the same wait is one subtraction on the queue's table:

```sql
-- on the source.yaml export
select count(*) as waits,
       round(avg(epoch(left_at - joined_at)) / 60, 1) as mean_wait_minutes
from dispatch_queue_waits;
```

Result:

| waits | mean_wait_minutes |
|---:|---:|
| 914 | 21.9 |

`dispatch_queue_waits.trip_id` joins `trips.id`, and
`drivers.dispatch_queue_id` joins `dispatch_queues.id`: the one queue, `fifo`,
pooling every driver in region `metro`.

## Each rider's own trips

A trip is made by its rider: each rider's requests arrive on that rider's
own schedule, so the trip record carries its rider (`fact_trip.rider_id`).
A trip is keyed by `fact_trip.trip_id` alone (`fact_trip.trip_number` is the
same trip in request order).

Exercise: find each rider's third trip. Number every rider's trips in the
order they were requested, starting again for each rider, and keep the third.
Which riders made their third request on the first day?

Who rides, and who waits? Each loyalty tier is four riders:

```sql
-- on the dimensional.yaml export
select r.loyalty,
       count(*) as trips,
       count(w.trip_id) as waits,
       round(avg(epoch(w.matched_at - w.queued_at)) / 60, 1) as mean_wait_minutes
from fact_trip t
join dim_rider r using (rider_id)
left join fact_match_wait w using (trip_id)
group by 1
order by 1;
```

Result:

| loyalty | trips | waits | mean_wait_minutes |
|---|---:|---:|---:|
| bronze | 461 | 288 | 22.4 |
| gold | 498 | 322 | 22.8 |
| silver | 495 | 304 | 20.5 |

The queue serves every tier alike: loyalty is carried on the rider, and no
rule of this world reads it. In the app database the same link is
`trips.rider_id`, joining `riders.id`.

## The trap: the status column hides the wait

`trips.status` is the app's status, and it never says `matching`: a trip goes
from `requested` straight to `en_route`. A student who measures the wait from
the status audit trail finds no wait at all:

```sql
-- on the source.yaml export
select count(*) filter (where json_extract_string(changes, '$.status[1]') = 'matching') as status_matching,
       count(*) filter (where json_extract_string(changes, '$.state[1]') = 'matching') as state_matching
from versions
where item_type = 'trip';
```

Result:

| status_matching | state_matching |
|---:|---:|
| 0 | 914 |

`trips.state` is the trip lifecycle's state, and its changes in `versions`
enter `matching` at exactly each wait's `dispatch_queue_waits.joined_at`. The
live feed is the same: on `rides.trip` the wait shows only as a `state`
change, and a consumer watching `status` sees none.

## What the configs cannot show

- Queue length as a recorded series: the queue tracks no length. Count the
  overlapping waits at an instant instead.
- A waiting trip's position: `fact_match_wait.join_index` is the join order,
  not a place in line.
- Priority: this queue is first-in, first-out and every waiting trip has
  priority 0.
- The waits in the live feed: they are the queue's membership, and a
  state-changes feed carries none (`stream.yaml`'s header says why).
- Why a wait ended, beyond a driver freeing up: no reason is recorded.

## Pointers

- `docs/examples/ride-sharing/bundle/ATLAS.md`: the world's own description
  of its types, lifecycle and streams.
- `docs/architecture/`: `source.md`, `streaming.md`, `dimensional.md` and
  `base.md` for each mode's semantics.
