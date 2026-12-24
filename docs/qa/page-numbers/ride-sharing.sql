-- What ride-sharing's pages say, each sentence with the query that says it.
-- Read by tools/qa/page_numbers.py, whose docstring gives the form.

CREATE VIEW waits AS
SELECT *, epoch(matched_at - queued_at) / 60 AS minutes, hour(queued_at) AS hour
FROM dimensional.fact_match_wait;

-- Each status of a trip with the one after it.
CREATE VIEW steps AS
SELECT *, lead(status) OVER w AS next_status, lead(entered_at) OVER w AS next_at
FROM dimensional.fact_trip_state WINDOW w AS (PARTITION BY trip_id ORDER BY entered_at);

CREATE VIEW riding AS
SELECT rider_id, count(*) AS trips FROM dimensional.fact_trip GROUP BY 1;

-- How many drivers were on a trip when each trip looked for one.
CREATE VIEW looking AS
SELECT s.trip_id, s.next_status = 'matching' AS waited, (
    SELECT count(*) FROM dimensional.fact_driver_assignment d
    WHERE d.assigned_at < s.next_at AND (d.released_at IS NULL OR d.released_at > s.next_at)
  ) AS busy_drivers
FROM steps s WHERE status = 'requested';

-- The hours that hold the rush: more than three times the median hour's requests.
CREATE VIEW hours AS
SELECT hour(requested_at) AS hour, count(*) AS requests,
  count(*) > 3 * median(count(*)) OVER () AS rush
FROM dimensional.fact_trip GROUP BY 1;

-- ---- the service, its size and its week --------------------------------------

-- @ README.md
-- > {one week of rider match-wait}
SELECT date_diff('day', min(requested_at)::DATE, max(requested_at)::DATE) = 6 FROM dimensional.fact_trip;

-- @ README.md
-- > {One region, one week} from {}: {} registered riders each request their own trips through the
--   day, {} in all, and a fleet of {} drivers picks them up. {Most riders never ride that week}: {}
--   of them made a trip.
SELECT
  (SELECT count(DISTINCT region) = 1 FROM dimensional.dim_driver)
    AND date_diff('day', min(requested_at)::DATE, max(requested_at)::DATE) = 6,
  min(requested_at)::DATE,
  (SELECT count(*) FROM dimensional.dim_rider), count(*),
  (SELECT count(*) FROM dimensional.dim_driver),
  count(DISTINCT rider_id) < 0.5 * (SELECT count(*) FROM dimensional.dim_rider),
  count(DISTINCT rider_id)
FROM dimensional.fact_trip;

-- @ README.md
-- > {Every driver shares one dispatch queue}, so {at the morning and evening rush, when all six are
--   busy, a trip waits for a driver}; {} trips waited, from {about a second} to {} minutes.
SELECT
  (SELECT count(DISTINCT dispatch_queue_id) = 1 AND count(dispatch_queue_id) = 6 FROM source.drivers),
  (SELECT bool_and(busy_drivers = 6) FROM looking WHERE waited)
    AND (SELECT avg(rush::INT) > 0.9 FROM waits JOIN hours USING (hour)),
  count(*), min(minutes) * 60 BETWEEN 0.5 AND 2, max(minutes)
FROM waits;

-- @ README-overview.md
-- > {A small ride-hailing service in one city over one week, from Monday 5 January 2026}
SELECT min(requested_at)::DATE = DATE '2026-01-05' AND dayname(min(requested_at)) = 'Monday'
  AND date_diff('day', min(requested_at)::DATE, max(requested_at)::DATE) = 6
FROM dimensional.fact_trip;

-- @ README-overview.md
-- > {A free driver is sent within a minute or two}. When {every driver is busy}, the trip waits its
--   turn in {a single line, first come, first served}.
SELECT
  (SELECT max(epoch(next_at - entered_at)) < 120 FROM steps
    WHERE status = 'requested' AND next_status = 'en_route'),
  (SELECT bool_and(busy_drivers = 6) FROM looking WHERE waited),
  (SELECT count(DISTINCT dispatch_queue_id) = 1 FROM source.dispatch_queue_waits)
    AND (SELECT count(*) = 0 FROM waits a JOIN waits b
      ON a.sequence_number < b.sequence_number AND a.matched_at > b.matched_at);

-- @ README-overview.md
-- > {The driver then goes to the rider, and the trip ends when it is completed, or cancelled because
--   the rider did not show up}. {Requests pile up in the morning and evening rush, and that is when
--   trips wait}.
SELECT
  (SELECT bool_and(status = 'en_route') FROM steps WHERE next_status = 'cancelled')
    AND (SELECT bool_and(status = 'on_trip') FROM steps WHERE next_status = 'completed')
    AND (SELECT bool_and(next_status IS NULL) FROM steps WHERE status IN ('completed', 'cancelled')),
  (SELECT list(hour ORDER BY hour) = [7, 8, 9, 16, 17, 18] FROM hours WHERE rush)
    AND (SELECT avg(rush::INT) > 0.9 FROM waits JOIN hours USING (hour));

-- @ README-overview.md
-- > There are {} riders, {} drivers and {} pickup zones. {Most riders take no trip in the week}: {}
--   of them ride, {most of them once}. The week holds {} trips, of which {} were completed and {}
--   were cancelled; {the rest were still under way when the data ends}.
SELECT
  (SELECT count(*) FROM dimensional.dim_rider), (SELECT count(*) FROM dimensional.dim_driver),
  (SELECT count(*) FROM dimensional.dim_zone),
  (SELECT count(*) FROM riding) < 0.5 * (SELECT count(*) FROM dimensional.dim_rider),
  (SELECT count(*) FROM riding), (SELECT avg((trips = 1)::INT) > 0.5 FROM riding),
  count(*), count(*) FILTER (WHERE status = 'completed'),
  count(*) FILTER (WHERE status = 'cancelled'),
  bool_and((ended_at IS NULL) = (status NOT IN ('completed', 'cancelled')))
    AND count(*) FILTER (WHERE ended_at IS NULL) > 0
FROM dimensional.fact_trip;

-- @ README-overview.md
-- > {A rider's name is a first name that many riders share}
SELECT count(*) > 10 * count(DISTINCT rider_name) AND bool_and(rider_name NOT LIKE '% %')
FROM dimensional.dim_rider;

-- The exercise: requests per hour against six drivers, and the waits as the rush goes on.
-- @ README-overview.md
-- > see how long they last, and {how they grow as a rush goes on}.
SELECT bool_and(growing) FROM (
  SELECT list(mean ORDER BY hour) = list_sort(list(mean)) AS growing FROM (
    SELECT hour, avg(minutes) AS mean FROM waits WHERE hour IN (7, 8, 9, 16, 17, 18) GROUP BY 1
  ) GROUP BY hour < 12
);

-- @ README.md
-- > the emit's own anchor ({2026-01-05T00:00} UTC)
SELECT created_at = TIMESTAMP '2026-01-05' FROM base.dispatch_queues;

-- ---- the configs table -------------------------------------------------------

-- @ README.md
-- > carries the queue (`dispatch_queues`) {but no waits}
SELECT count(*) = 0 FROM duckdb_tables() WHERE database_name = 'base' AND table_name LIKE '%wait%';

-- @ README.md
-- > one table per kind, {every column of the same table in `source.yaml` and more}, {the same ids} (
SELECT
  (SELECT list(column_name ORDER BY column_name) = ['dispatch_queue_id'] FROM duckdb_columns() s
    WHERE database_name = 'source' AND column_name <> 'id'
      AND table_name IN ('trips', 'riders', 'zones', 'drivers', 'dispatch_queues')
      AND NOT EXISTS (FROM duckdb_columns() b WHERE b.database_name = 'base'
        AND b.table_name = s.table_name AND b.column_name = s.column_name))
    AND (SELECT count(*) = 1 FROM duckdb_columns() WHERE database_name = 'base'
      AND table_name = 'drivers' AND column_name = 'dispatch_queue_key'),
  (SELECT count(*) = 1531 FROM source.trips s JOIN base.trips b ON b.trip_id = s.id
      AND b.requested_at = s.requested_at)
    AND (SELECT count(*) = 10000 FROM source.riders s JOIN base.riders b ON b.rider_id = s.id
      AND b.name = s.name);

-- @ README.md
-- > base's `engine__pairing` is {the one table any config writes empty}
SELECT list(database_name || '.' || table_name) = ['base.engine__pairing'] FROM duckdb_tables()
WHERE database_name IN ('base', 'source', 'dimensional') AND estimated_size = 0;

-- ---- the lesson --------------------------------------------------------------

-- @ README.md
-- > {one row per trip that found every driver busy}
SELECT (SELECT count(*) = count(DISTINCT trip_id) FROM waits)
  AND (SELECT bool_and(busy_drivers = 6) FROM looking WHERE waited);

-- @ README.md
-- > are the same {} waits {at the same instants}
SELECT count(*), bool_and(s.entered_at = w.queued_at AND s.exited_at = w.matched_at)
  AND count(*) = (SELECT count(*) FROM waits)
FROM steps s LEFT JOIN waits w USING (trip_id) WHERE s.status = 'matching';

-- @ README.md
-- > `en_route` after a match, and {anything else is a wait that ended without one}. {In this world
--   none did}: the drivers' capacity holds number {}, {one per trip}
SELECT
  (SELECT bool_and(d.trip_id IS NOT NULL) FROM steps s LEFT JOIN dimensional.fact_driver_assignment d
    ON d.trip_id = s.trip_id AND d.assigned_at = s.next_at WHERE s.next_status = 'en_route'),
  (SELECT bool_and(next_status = 'en_route') FROM steps WHERE status = 'matching'),
  count(*), count(*) = count(DISTINCT trip_id)
    AND count(*) = (SELECT count(*) FROM dimensional.fact_trip)
FROM dimensional.fact_driver_assignment;

-- @ README.md
-- > so {every one} of the {} waits {ended in a match and `matched_at` is its instant}.
SELECT count(*) = count(d.trip_id), count(*), bool_and(d.assigned_at = w.matched_at)
FROM waits w LEFT JOIN dimensional.fact_driver_assignment d USING (trip_id);

-- @ README.md
-- > {Demand peaks at the morning and evening rush}, {the waits pile up there}, and {they grow longest
--   late in each rush}, as the queue backs up.
SELECT
  (SELECT list(hour ORDER BY hour) = [7, 8, 9, 16, 17, 18] FROM hours WHERE rush),
  (SELECT avg(rush::INT) > 0.9 FROM waits JOIN hours USING (hour)),
  (SELECT arg_max(hour, mean) FILTER (WHERE hour < 14) = 9
      AND arg_max(hour, mean) FILTER (WHERE hour >= 14) = 18
    FROM (SELECT hour, avg(minutes) AS mean FROM waits GROUP BY 1));

-- @ README.md
-- > {No trip waited in any other hour}.
SELECT list(DISTINCT hour ORDER BY hour) = [7, 8, 9, 10, 11, 12, 16, 17, 18, 19, 20] FROM waits;

-- @ README.md
-- > `fact_driver_busy.busy` is {1 over each interval a driver carried a trip}, and
--   `fact_driver_assignment` is {each trip a driver carried}.
SELECT
  (SELECT bool_and(b.busy = 1) FROM dimensional.fact_driver_busy b
    JOIN dimensional.fact_driver_assignment a USING (driver_id)
    WHERE a.assigned_at <= b.entered_at AND (a.released_at IS NULL OR a.released_at > b.entered_at)),
  (SELECT count(*) = count(DISTINCT trip_id) AND count(DISTINCT trip_id) = 1531
    FROM dimensional.fact_driver_assignment JOIN dimensional.fact_trip USING (trip_id, driver_id));

-- @ README.md
-- > {the one queue, `fifo`, pooling every driver in region `metro`}.
SELECT count(*) = 1 AND bool_and(priority_rule = 'fifo' AND q.region = 'metro')
  AND (SELECT bool_and(region = 'metro') FROM source.drivers)
FROM source.dispatch_queues q;

-- ---- each rider's own trips ---------------------------------------------------

-- @ README.md
-- > {its number in request order, the same number as `trips.id` in the app database}.
SELECT (SELECT bool_and(trip_id = place) FROM (SELECT trip_id,
      row_number() OVER (ORDER BY requested_at) AS place FROM dimensional.fact_trip))
  AND (SELECT count(*) = 1531 FROM dimensional.fact_trip t JOIN source.trips s
    ON s.id = t.trip_id AND s.rider_id = t.rider_id AND s.requested_at = t.requested_at);

-- The exercise has an answer: some rider has a third trip.
-- @ README.md
-- > {How many riders have one, and on which day did each make it}?
SELECT count(*) BETWEEN 1 AND 50 FROM riding WHERE trips >= 3;

-- @ README.md
-- > {Most riders never ride}. {`dim_rider` holds every registered rider, and a rider with no trip has
--   no row in `fact_trip`}
SELECT (SELECT count(*) FROM riding) < 0.5 * count(*),
  (SELECT count(*) = 0 FROM dimensional.fact_trip ANTI JOIN dimensional.dim_rider USING (rider_id))
    AND count(*) = (SELECT count(*) FROM source.riders)
FROM dimensional.dim_rider;

-- @ README.md
-- > {over the rider table it is a fraction of a trip, over the riders who rode it is about one}.
SELECT sum(trips) / (SELECT count(*) FROM dimensional.dim_rider) < 0.5 AND avg(trips) BETWEEN 0.9 AND 1.2
FROM riding;

-- @ README.md
-- > An inner join from `fact_trip` to `dim_rider` sees only the {}.
SELECT count(DISTINCT r.rider_id) FROM dimensional.fact_trip JOIN dimensional.dim_rider r USING (rider_id);

-- @ README.md
-- > is {a first name, shared by many riders}: the {} riders carry {} names
SELECT count(*) > 10 * count(DISTINCT rider_name) AND bool_and(rider_name NOT LIKE '% %'),
  count(*), count(DISTINCT rider_name)
FROM dimensional.dim_rider;

-- @ README.md
-- > Each loyalty tier is {about a third of the riders} (bronze {}, silver {}, gold {})
SELECT max(n) - min(n) < 0.05 * sum(n) AND count(*) = 3,
  max(n) FILTER (WHERE loyalty = 'bronze'), max(n) FILTER (WHERE loyalty = 'silver'),
  max(n) FILTER (WHERE loyalty = 'gold')
FROM (SELECT loyalty, count(*) AS n FROM dimensional.dim_rider GROUP BY 1);

-- @ README.md
-- > {The queue serves every tier alike}
SELECT max(mean) - min(mean) < 4 FROM (
  SELECT loyalty, avg(minutes) AS mean FROM waits JOIN dimensional.fact_trip USING (trip_id)
  JOIN dimensional.dim_rider USING (rider_id) GROUP BY 1
);

-- ---- the trap, and what the configs cannot show --------------------------------

-- @ README.md
-- > completed, cancelled, or, for the last {}, {still `on_trip`}. A student who looks for `matching`
--   there {finds nobody waiting}.
SELECT count(*) FILTER (WHERE status NOT IN ('completed', 'cancelled')),
  bool_and(status = 'on_trip') FILTER (WHERE status NOT IN ('completed', 'cancelled')),
  count(*) FILTER (WHERE status = 'matching') = 0
FROM source.trips;

-- @ README.md
-- > The status enters `matching` {at exactly each wait's `dispatch_queue_waits.joined_at`}. {The live
--   feed is the same: on `rides.trip` the wait shows as a `status` change}.
SELECT
  (SELECT count(*) = 1028 FROM source.versions v JOIN source.dispatch_queue_waits w
    ON w.trip_id = v.item_id AND w.joined_at = v.occurred_at
    WHERE v.item_type = 'trip' AND (v.changes ->> '$.status[1]') = 'matching'),
  (SELECT count(*) = 1028 FROM stream."rides.trip" m JOIN source.dispatch_queue_waits w
    ON w.trip_id = (m.key ->> 'trip_id')::BIGINT AND w.joined_at = (m.ts ->> '$')::TIMESTAMPTZ::TIMESTAMP
    WHERE (m.after ->> 'status') = 'matching');

-- @ README.md
-- > this queue is first-in, first-out and {every waiting trip has priority} {}.
SELECT count(DISTINCT elem__priority) = 1, min(elem__priority) FROM bundle.membership__engine__queue__waiters;

-- ---- the configs' descriptions -------------------------------------------------

-- @ dimensional.yaml
-- > and {most riders make none in the week}. {A first name is shared by many riders}
SELECT (SELECT count(*) FROM riding) < 0.5 * count(*), count(*) > 10 * count(DISTINCT rider_name)
FROM dimensional.dim_rider;

-- @ dimensional.yaml, source.yaml, base.yaml
-- > The trip's number in request order, from {}
SELECT min(trip_id) FROM dimensional.fact_trip;

-- @ dimensional.yaml
-- > {completed, cancelled (the rider did not show up), or on_trip for the three still under way}.
SELECT count(*) FILTER (WHERE status = 'on_trip') = 3
  AND bool_and(status IN ('completed', 'cancelled', 'on_trip'))
  AND (SELECT bool_and(status = 'en_route') FROM steps WHERE next_status = 'cancelled')
FROM dimensional.fact_trip;

-- @ dimensional.yaml
-- > When the trip completed or was cancelled; {NULL on a trip still underway at the end of the data}.
SELECT bool_and((ended_at IS NULL) = (status = 'on_trip')) FROM dimensional.fact_trip;

-- @ source.yaml, base.yaml
-- > When the trip completed or was cancelled; {NULL on a trip still under way}.
SELECT bool_and((ended_at IS NULL) = (status = 'on_trip')) FROM source.trips;

-- @ dimensional.yaml
-- > {The rows where status = 'matching' are the waits for a driver}.
SELECT (SELECT count(*) FROM steps WHERE status = 'matching') = count(*) AND bool_and(s.next_at = w.matched_at)
FROM waits w JOIN steps s ON s.trip_id = w.trip_id AND s.entered_at = w.queued_at AND s.status = 'matching';

-- @ dimensional.yaml
-- > The trip's status: {requested, matching, en_route, on_trip, completed or cancelled}.
SELECT list(DISTINCT status ORDER BY status)
  = ['cancelled', 'completed', 'en_route', 'matching', 'on_trip', 'requested']
FROM dimensional.fact_trip_state;

-- @ source.yaml
-- > {requested, matching (waiting for a driver), en_route, on_trip, then completed or cancelled (a
--   rider no-show)}.
SELECT list(DISTINCT status ORDER BY status)
  = ['cancelled', 'completed', 'en_route', 'matching', 'on_trip', 'requested']
FROM dimensional.fact_trip_state;

-- @ dimensional.yaml
-- > The order in which the trip joined the queue, from {}.
SELECT min(sequence_number) FROM waits;

-- @ source.yaml
-- > The queue's join order, from {}.
SELECT min(sequence_number) FROM source.dispatch_queue_waits;

-- @ dimensional.yaml
-- > The assignment's order among this driver's assignments, from {}.
SELECT min(sequence_number) FROM dimensional.fact_driver_assignment;

-- @ source.yaml
-- > The assignment's order among this driver's, from {}.
SELECT min(sequence_number) FROM source.driver_assignments;

-- @ dimensional.yaml
-- > one row per interval over which a driver was {busy (1) or free (0)}.
SELECT list(DISTINCT busy ORDER BY busy) = [0, 1] FROM dimensional.fact_driver_busy;

-- @ dimensional.yaml, source.yaml, base.yaml
-- > {1 busy, 0 free}
SELECT list(DISTINCT busy ORDER BY busy) = [0, 1] FROM source.drivers;

-- @ source.yaml, base.yaml
-- > The driver's number ({Driver-1 is 1})
SELECT bool_and(name = 'Driver-' || id) FROM source.drivers;

-- @ base.yaml
-- > {completed or cancelled, or on_trip on a trip still under way}
SELECT bool_and(status IN ('completed', 'cancelled') OR (status = 'on_trip' AND ended_at IS NULL)) FROM base.trips;

-- @ base.yaml
-- > How many times the trip lifecycle started ({}).
SELECT max(run) FROM base.trips HAVING min(run) = max(run);

-- @ base.yaml
-- > which {never says that a trip is matching}; {equal to status on every trip at the end of the data}.
SELECT (SELECT count(*) = 0 FROM bundle.history WHERE kind = 'trip' AND property = 'status'
    AND value LIKE '%matching%'), bool_and(status = reported_status)
FROM base.trips;

-- @ base.yaml
-- > The kind of record assigned ({trip on every row}).
SELECT bool_and(subject_kind = 'trip') FROM base.pickup_assignments;

-- @ base.yaml
-- > The lifecycle that recorded it ({trip on every row}).
SELECT bool_and(lifecycle = 'trip') FROM base.pickup_assignments;

-- @ base.yaml
-- > The lifecycle's run on the trip ({} {on every row}).
SELECT max(run), min(run) = max(run) FROM base.pickup_assignments;

-- @ base.yaml
-- > {pickup_assigned on every row}.
SELECT bool_and(assignment_type = 'pickup_assigned') FROM base.pickup_assignments;

-- @ base.yaml, source.yaml, dimensional.yaml
-- > {commercial, transit, residential}
SELECT list(DISTINCT zone_type ORDER BY zone_type) = ['campus', 'commercial', 'residential', 'transit']
FROM dimensional.dim_zone;

-- @ base.yaml, source.yaml
-- > Loyalty tier ({gold, silver or bronze}).
SELECT list(DISTINCT loyalty ORDER BY loyalty) = ['bronze', 'gold', 'silver'] FROM source.riders;

-- ---- no claim about the data ----------------------------------------------------

-- @ README.md
-- no query: what the repository holds, or how a queue works in general
-- > Five configs read the same emit
-- > two strips, no joins
-- > A wait can also end without a driver, three ways
