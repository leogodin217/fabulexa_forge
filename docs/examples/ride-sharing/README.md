# ride-sharing — one week of rider match-wait

One region, one week from 2026-01-05: twelve riders request 1,407 trips
through the day, and a fleet of six drivers picks them up. Every driver
shares one dispatch queue, so at the morning and evening rush, when all six
are busy, a trip waits for a driver; 840 trips waited, from two seconds to 75
minutes.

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
| `dimensional.yaml` | The analytics star: `dim_rider`, `dim_zone`, `dim_driver`, `dim_date`, `fact_trip`, `fact_trip_state` (the trip's journey), `fact_match_wait` (one row per wait), `fact_driver_assignment` and `fact_driver_busy` (the fleet's busy timeline) | How long riders wait for a driver, and when; the waits read against supply |
| `source.yaml` | The platform's app database: `trips`, `riders`, `zones`, `drivers`, `trip_parties` (who rode, from where, with whom), `driver_assignments`, `dispatch_queues`, `dispatch_queue_waits` and the `versions` audit log | A normalized schema: the trip's links live in a link table, the wait in the queue's |
| `base.yaml` | The answer key: one table per kind, every column, the same ids as `source.yaml` (`trips`, `riders`, `zones`, `drivers`, `trip_assignments`, `dispatch_queues`, `engine__pairing`) | Checking a student's answer row by row |
| `stream.yaml` | The live feed: `rides.trip` (status and state changes) and `rides.driver` (busy flips) | A CDC feed of a normalized schema carries no link table |
| `demo.yaml` | The mixer preset beside `stream.yaml`: two strips, no joins | Demand against supply, live |

`expected-empty.yaml` is the zero-row gate's allowlist: base's
`engine__pairing` is the one table any config writes empty (this world
declares no match). Each config's header records what it keeps, what it
drops and why, with counts from the emit.

## Running them

From the repo root; output paths are yours. A `.duckdb` target must not exist
yet, and a stream's output directory must.

```bash
uv run fabulexa-forge export docs/examples/ride-sharing/bundle docs/examples/ride-sharing/dimensional.yaml out/warehouse.duckdb --fmt duckdb
uv run fabulexa-forge export docs/examples/ride-sharing/bundle docs/examples/ride-sharing/source.yaml      out/appdb.duckdb     --fmt duckdb
uv run fabulexa-forge export docs/examples/ride-sharing/bundle docs/examples/ride-sharing/base.yaml        out/answers.duckdb   --fmt duckdb
mkdir -p out/feed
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
-- 840 waits, 25.1 minutes
```

The journey gives the same answer: the rows of `fact_trip_state` where
`fact_trip_state.state` is `matching` are the same 840 waits at the same
instants, one the queue's record of the wait and one the trip's.

```sql
-- on the dimensional.yaml export
select count(*) as waits,
       round(avg(epoch(exited_at - entered_at)) / 60, 1) as mean_wait_minutes
from fact_trip_state
where state = 'matching';
-- 840 waits, 25.1 minutes
```

When do they wait? Demand peaks at the morning and evening rush, the waits
pile up there, and the morning's are the longest.

```sql
-- on the dimensional.yaml export
select hour(queued_at) as hour_of_day,
       count(*) as waits,
       round(avg(epoch(matched_at - queued_at)) / 60, 1) as mean_wait_minutes
from fact_match_wait
group by 1
order by 1;
-- 07:00 98 waits (12.4 min), 08:00 188 (26.3), 09:00 177 (47.4),
-- 10:00 28 (37.7), 11:00 5 (14.5), 16:00 65 (9.2), 17:00 116 (17.9),
-- 18:00 141 (17.8), 19:00 22 (11.3); none in any other hour
```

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
-- 0
```

In the app database the same wait is one subtraction on the queue's table:

```sql
-- on the source.yaml export
select count(*) as waits,
       round(avg(epoch(left_at - joined_at)) / 60, 1) as mean_wait_minutes
from dispatch_queue_waits;
-- 840 waits, 25.1 minutes
```

`dispatch_queue_waits.trip_id` joins `trips.id`, and
`drivers.dispatch_queue_id` joins `dispatch_queues.id`: the one queue, `fifo`,
pooling every driver in region `metro`.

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
-- 0 status changes to matching; 840 state changes to matching
```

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
