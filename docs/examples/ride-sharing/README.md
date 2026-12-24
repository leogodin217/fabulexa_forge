# ride-sharing — one week of rider match-wait

One region, one week from 2026-01-05: 10,000 registered riders each request
their own trips through the day, 1,531 in all, and a fleet of six drivers
picks them up. Most riders never ride that week: 1,406 of them made a trip.
Every driver shares one dispatch queue, so at the morning and evening rush,
when all six are busy, a trip waits for a driver; 1,028 trips waited, from
about a second to 79 minutes.

Five configs read the same emit. The warehouse (`dimensional.yaml`) and the
app database (`source.yaml`) show that wait; the answer key (`base.yaml`)
carries the queue (`dispatch_queues`) but no waits, and the live feed and its
mixer preset cannot show them (below). Open `dimensional.yaml` first: its
header is the world's census and its tables are the lesson.

## The bundle

Every command reads one emit (`run.duckdb` + `base.json`, with `ATLAS.md`
beside them) from `docs/examples/ride-sharing/bundle`. The bundle is not
committed. Download the published pack and put its bundle there, from the
repo root:

```bash
uv run fabulexa-forge datasets get ride-sharing --dir out/ride-sharing
mv out/ride-sharing/bundle docs/examples/ride-sharing/bundle
```

The pack also holds the warehouse, app database, answer key and live feed
configs, and `get` prints commands that run on it where it is. `demo.yaml`
and this README stay in the repository.

## The configs

| Config | Shape | What it teaches |
|---|---|---|
| `dimensional.yaml` | The analytics star: `dim_rider`, `dim_zone`, `dim_driver`, `dim_trip`, `dim_date`, `fact_trip` (with its rider), `fact_trip_state` (the trip's timeline), `fact_match_wait` (one row per wait), `fact_driver_assignment` and `fact_driver_busy` (the fleet's busy timeline) | How long riders wait for a driver, and when; the waits read against supply; each rider's own chain of trips |
| `source.yaml` | The platform's app database: `trips` (with `rider_id`), `riders`, `zones`, `drivers`, `trip_pickup_zones` (from where), `trip_drivers` (with whom), `driver_assignments`, `dispatch_queues`, `dispatch_queue_waits` and the `versions` audit log | A normalized schema: the trip's own rider is a column, its pickup zone and driver live in link tables, the wait in the queue's |
| `base.yaml` | The answer key: one table per kind, every column of the same table in `source.yaml` and more, the same ids (`trips`, `riders`, `zones`, `drivers`, `pickup_assignments`, `dispatch_queues`, `engine__pairing`) | Checking a student's answer row by row |
| `stream.yaml` | The live feed: `rides.trip` (its rider and status changes) and `rides.driver` (busy flips) | A CDC feed of a normalized schema carries a record's own fields but no link table |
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
| 1028 | 28.2 |

The trip's timeline gives the same answer: the rows of `fact_trip_state` where
`fact_trip_state.status` is `matching` are the same 1,028 waits at the same
instants, one the queue's record of the wait and one the trip's.

```sql
-- on the dimensional.yaml export
select count(*) as waits,
       round(avg(epoch(exited_at - entered_at)) / 60, 1) as mean_wait_minutes
from fact_trip_state
where status = 'matching';
```

Result:

| waits | mean_wait_minutes |
|---:|---:|
| 1028 | 28.2 |

A wait can also end without a driver, three ways: the rider gives up (their
patience runs out), the trip is turned away, or it leaves the line on its own (a
transition of its own, such as a cancellation, or the trip's record ends). The
wait's row then closes at that instant all the same, so `matched_at` is when the
trip left the queue, not proof of a match. The trip's next status tells which: in
`fact_trip_state`, the row whose `fact_trip_state.entered_at` is the wait's end is
`en_route` after a match, and anything else is a wait that ended without one.
In this world none did: the drivers' capacity holds number 1,531, one per
trip (the decision log of [`dimensional.yaml`](dimensional.yaml)), so every one
of the 1,028 waits ended in a match and `matched_at` is its instant.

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
| 7 | 137 | 12.5 |
| 8 | 191 | 29.7 |
| 9 | 172 | 44.0 |
| 10 | 28 | 32.9 |
| 11 | 15 | 8.4 |
| 12 | 1 | 1.9 |
| 16 | 119 | 9.2 |
| 17 | 169 | 25.7 |
| 18 | 165 | 40.6 |
| 19 | 21 | 31.1 |
| 20 | 10 | 16.7 |

No trip waited in any other hour.

Read them against supply: `fact_driver_busy.busy` is 1 over each interval
a driver carried a trip, and `fact_driver_assignment` is each trip a driver
carried. The queue is first-in, first-out: `fact_match_wait.sequence_number` is the
queue's join order, and ordering the waits by `matched_at` gives the same
order.

```sql
-- on the dimensional.yaml export
select count(*) as out_of_order
from (select sequence_number,
             row_number() over (order by matched_at) - 1 as matched_order
      from fact_match_wait)
where sequence_number <> matched_order;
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
| 1028 | 28.2 |

`dispatch_queue_waits.trip_id` joins `trips.id`, and
`drivers.dispatch_queue_id` joins `dispatch_queues.id`: the one queue, `fifo`,
pooling every driver in region `metro`.

## Each rider's own trips

A trip is made by its rider: each rider's requests arrive on that rider's
own schedule, so the trip record carries its rider (`fact_trip.rider_id`).
A trip is keyed by `fact_trip.trip_id` alone: its number in request order, the
same number as `trips.id` in the app database. `dim_trip` is there to carry
that number to the other trip facts, which join it on `dim_trip.trip_id`.

Exercise: find each rider's third trip. Number every rider's trips in the
order they were requested, starting again for each rider, and keep the third.
How many riders have one, and on which day did each make it?

Most riders never ride. `dim_rider` holds every registered rider, and a rider
with no trip has no row in `fact_trip`, so an average per rider depends on
which riders it counts: over the rider table it is a fraction of a trip, over
the riders who rode it is about one.

```sql
-- on the dimensional.yaml export
select count(*) as riders,
       count(*) filter (where trips > 0) as riders_with_trips,
       round(avg(trips), 2) as trips_per_rider,
       round(avg(trips) filter (where trips > 0), 2) as trips_per_rider_who_rode
from (select r.rider_id, count(t.trip_id) as trips
      from dim_rider r
      left join fact_trip t using (rider_id)
      group by 1);
```

Result:

| riders | riders_with_trips | trips_per_rider | trips_per_rider_who_rode |
|---:|---:|---:|---:|
| 10000 | 1406 | 0.15 | 1.09 |

An inner join from `fact_trip` to `dim_rider` sees only the 1,406. And
`dim_rider.rider_name` is a first name, shared by many riders: the 10,000
riders carry 647 names, so count or join riders by `dim_rider.rider_id`,
never by name.

```sql
-- on the dimensional.yaml export
select count(*) as riders, count(distinct rider_name) as first_names
from dim_rider;
```

Result:

| riders | first_names |
|---:|---:|
| 10000 | 647 |

Who rides, and who waits? Each loyalty tier is about a third of the riders
(bronze 3,432, silver 3,331, gold 3,237), and this query counts trips, not
riders: a rider with no trip is not in it.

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
| bronze | 509 | 336 | 28.1 |
| gold | 529 | 360 | 26.9 |
| silver | 493 | 332 | 29.5 |

The queue serves every tier alike: loyalty is carried on the rider, and no
rule of this world reads it. In the app database the same link is
`trips.rider_id`, joining `riders.id`.

## The trap: a trip's row hides the wait

`trips.status` is where the trip stands at the end of the data: completed,
cancelled, or, for the last three, still `on_trip`. A student who looks for `matching` there finds
nobody waiting. The wait is in the status's changes, in `versions`:

```sql
-- on the source.yaml export
select (select count(*) from trips where status = 'matching') as matching_in_trips,
       count(*) filter (where json_extract_string(changes, '$.status[1]') = 'matching') as matching_in_versions
from versions
where item_type = 'trip';
```

Result:

| matching_in_trips | matching_in_versions |
|---:|---:|
| 0 | 1028 |

The status enters `matching` at exactly each wait's
`dispatch_queue_waits.joined_at`. The live feed is the same: on `rides.trip`
the wait shows as a `status` change.

## What the configs cannot show

- Queue length as a recorded series: the queue tracks no length. Count the
  overlapping waits at an instant instead.
- A waiting trip's position: `fact_match_wait.sequence_number` is the join order,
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
