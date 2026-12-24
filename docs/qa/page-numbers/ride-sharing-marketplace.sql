-- What ride-sharing-marketplace's pages say, each sentence with the query that says it.
-- Read by tools/qa/page_numbers.py, whose docstring gives the form.

-- Each state of a rider, with the one before it and the two after it.
CREATE TABLE steps AS
SELECT *, lag(dispatch_state) OVER w AS came_from,
  lead(dispatch_state) OVER w AS next_state, lead(entered_at) OVER w AS next_at,
  lead(dispatch_state, 2) OVER w AS second_state, lead(entered_at, 2) OVER w AS second_at
FROM dimensional.fact_rider_state_history WINDOW w AS (PARTITION BY rider_id ORDER BY entered_at);

-- Each request: whether it waited, how it came out, and when.
CREATE TABLE requests AS
SELECT rider_id, zone_id, zone_name, entered_at AS requested_at, hour(entered_at) AS hour,
  next_state = 'waiting' AS waited,
  CASE next_state WHEN 'waiting' THEN second_state ELSE next_state END AS outcome,
  CASE next_state WHEN 'waiting' THEN second_at ELSE next_at END AS resolved_at,
  epoch(resolved_at - requested_at) / 60 AS minutes
FROM steps JOIN dimensional.dim_rider USING (rider_id)
JOIN dimensional.dim_zone ON zone_id = pickup_zone_id
WHERE dispatch_state = 'requesting';

CREATE VIEW by_hour AS
SELECT hour, count(*) AS requests, 100 * avg((outcome = 'enroute')::INT) AS match_pct,
  avg(minutes) FILTER (WHERE outcome = 'enroute') AS wait_minutes
FROM requests GROUP BY 1;

CREATE VIEW by_zone AS
SELECT zone_name, count(*) AS requests, avg((outcome = 'enroute')::INT) AS match_rate,
  (SELECT count(*) FROM dimensional.dim_rider WHERE pickup_zone_id = r.zone_id) AS riders,
  (SELECT count(*) FROM dimensional.dim_driver WHERE base_zone_id = r.zone_id) AS drivers
FROM requests r GROUP BY zone_id, zone_name;

CREATE VIEW ending AS SELECT max(updated_at) AS ends_at FROM source.zones;

-- Each stretch over which none of a zone's pressures and multipliers changed.
CREATE TABLE surge AS
WITH changes AS (
  SELECT zone_id, entered_at AS from_at FROM dimensional.fact_zone_demand_pressure
  UNION SELECT zone_id, entered_at FROM dimensional.fact_zone_supply_pressure
  UNION SELECT zone_id, entered_at FROM dimensional.fact_zone_driver_logon_multiplier
  UNION SELECT zone_id, entered_at FROM dimensional.fact_zone_rider_signup_multiplier
), stretches AS (
  SELECT zone_id, from_at,
    lead(from_at, 1, ends_at) OVER (PARTITION BY zone_id ORDER BY from_at) AS until_at
  FROM changes, ending
)
SELECT c.*, zone_name, demand_pressure AS demand, supply_pressure AS supply,
  rider_signup_multiplier, driver_logon_multiplier,
  epoch(until_at - from_at) / 3600 AS hours
FROM stretches c JOIN dimensional.dim_zone USING (zone_id)
ASOF JOIN dimensional.fact_zone_demand_pressure d ON d.zone_id = c.zone_id AND d.entered_at <= c.from_at
ASOF JOIN dimensional.fact_zone_supply_pressure s ON s.zone_id = c.zone_id AND s.entered_at <= c.from_at
ASOF JOIN dimensional.fact_zone_driver_logon_multiplier p ON p.zone_id = c.zone_id AND p.entered_at <= c.from_at
ASOF JOIN dimensional.fact_zone_rider_signup_multiplier r ON r.zone_id = c.zone_id AND r.entered_at <= c.from_at
WHERE from_at < until_at;

CREATE VIEW surge_hours AS
SELECT zone_name, sum(hours) FILTER (WHERE demand > supply) AS shown,
  sum(hours) FILTER (WHERE driver_logon_multiplier > 1) AS pulled
FROM surge GROUP BY 1;

-- On each full hour of the data: who waits in a zone and who is online there without a trip,
-- counted from the state histories, beside the pressures the zone then took.
CREATE TABLE on_the_hour AS
WITH idle_drivers AS (
  SELECT z.zone_id, greatest(d.entered_at, z.entered_at) AS from_at,
    least(coalesce(d.exited_at, 'infinity'), coalesce(z.exited_at, 'infinity')) AS until_at
  FROM dimensional.fact_driver_state_history d JOIN dimensional.fact_driver_zone z USING (driver_id)
  WHERE d.dispatch_state IN ('available', 'reviewing', 'repositioning')
), waiting AS (
  SELECT pickup_zone_id AS zone_id, entered_at AS from_at, coalesce(next_at, 'infinity') AS until_at
  FROM steps JOIN dimensional.dim_rider USING (rider_id) WHERE dispatch_state = 'waiting'
)
SELECT zone_id, at_hour, demand, supply, rider_signup_multiplier, driver_logon_multiplier,
  (SELECT count(*) FROM waiting w
    WHERE w.zone_id = s.zone_id AND from_at < at_hour AND until_at >= at_hour) AS riders,
  (SELECT count(*) FROM idle_drivers i
    WHERE i.zone_id = s.zone_id AND from_at < at_hour AND until_at >= at_hour) AS drivers
FROM surge s, unnest(generate_series(TIMESTAMP '2026-01-09 01:00', TIMESTAMP '2026-02-07 23:00',
  INTERVAL 1 HOUR)) AS t (at_hour)
WHERE at_hour >= s.from_at AND at_hour < s.until_at;

-- Each stay of a driver in a zone, with the driver's state when it began and its hours online.
CREATE TABLE stays AS
SELECT z.*, base_zone_id, d.dispatch_state AS came_from,
  lag(z.zone_id) OVER (PARTITION BY driver_id ORDER BY z.entered_at) AS last_zone_id,
  epoch(coalesce(z.exited_at, off.entered_at, ends_at) - z.entered_at) / 3600 AS hours
FROM dimensional.fact_driver_zone z JOIN dimensional.dim_driver USING (driver_id)
LEFT JOIN dimensional.fact_driver_state_history d
  ON d.driver_id = z.driver_id AND d.exited_at = z.entered_at
LEFT JOIN dimensional.fact_driver_state_history off
  ON off.driver_id = z.driver_id AND off.dispatch_state = 'offline', ending;

CREATE VIEW zone_hours AS
SELECT zone_name, (SELECT sum(hours) FROM stays WHERE zone_id = z.zone_id) AS spent,
  (SELECT sum(hours) FROM stays WHERE base_zone_id = z.zone_id) AS own
FROM dimensional.dim_zone z;

-- Each completed or failed request at its end: the band the rider held and the band it then took.
CREATE TABLE band_moves AS
SELECT s.rider_id, s.came_from, before.loyalty_band AS band, after.loyalty_band AS next_band,
  s.exited_at IS NOT NULL AS rode_again
FROM steps s
JOIN dimensional.fact_rider_loyalty before ON before.rider_id = s.rider_id
  AND before.entered_at < s.entered_at
  AND (before.exited_at IS NULL OR before.exited_at >= s.entered_at)
JOIN dimensional.fact_rider_loyalty after ON after.rider_id = s.rider_id
  AND after.entered_at <= s.entered_at
  AND (after.exited_at IS NULL OR after.exited_at > s.entered_at)
WHERE s.dispatch_state = 'idle';

-- The rider rows of the app database's audit log.
CREATE TABLE rider_log AS
SELECT item_id AS rider_id, id, event, occurred_at, (changes ->> '$.status[1]') AS status,
  (changes ->> '$.dispatch_state[1]') AS step
FROM source.versions WHERE item_type = 'rider';

-- Each status of a rider with the one after it.
CREATE TABLE statuses AS
SELECT *, lead(status) OVER said AS next_status, lead(occurred_at) OVER said AS next_at
FROM rider_log WHERE status IS NOT NULL WINDOW said AS (PARTITION BY rider_id ORDER BY id);

-- The rider steps the corrupted copy lost, at the time they were written.
CREATE TABLE lost AS
SELECT rider_id, TIMESTAMP '2026-01-09' + to_microseconds(written // 1000) AS lost_at
FROM (
  SELECT max(value ->> 1) FILTER (WHERE (value ->> 0) = 'record_id') AS record_id,
    max(value ->> 1) FILTER (WHERE (value ->> 0) = 'sim_time')::BIGINT AS written
  FROM (SELECT defect, row_number() OVER () AS n FROM corrupt.defects
    WHERE (defect ->> 'class') = 'dropped_event'), json_each(defect -> '$.location.row.keys')
  GROUP BY n
) JOIN (SELECT record_id, presentation_id AS rider_id FROM bundle.records__rider) USING (record_id);

CREATE VIEW outages AS
SELECT lost_at::DATE AS day, min(lost_at) AS from_at, max(lost_at) AS until_at, count(*) AS steps
FROM lost GROUP BY 1;

-- ---- the market, its size and its month --------------------------------------

-- @ README-overview.md
-- > A ride-hailing marketplace in {} zones of a city over {} days, from {9 January 2026}
SELECT (SELECT count(*) FROM dimensional.dim_zone), date_diff('day', min(created_at), ends_at),
  min(created_at) = TIMESTAMP '2026-01-09'
FROM base.zones, ending GROUP BY ends_at;

-- @ README.md
-- > {} days of {a two-sided market}
SELECT (SELECT date_diff('day', min(created_at), any_value(ends_at)) FROM base.zones, ending),
  (SELECT count(rider_id) = count(*) AND count(driver_id) = count(*) FROM dimensional.fact_match);

-- @ README.md
-- > {} city zones, {} days from {}: {each zone makes its own riders and drivers}, {} riders request
--   {} trips and {} drivers log on to carry them, and {} matches {tie one rider to one driver for
--   one trip}.
SELECT
  (SELECT count(*) FROM dimensional.dim_zone),
  (SELECT date_diff('day', min(created_at), any_value(ends_at)) FROM base.zones, ending),
  (SELECT min(created_at)::DATE FROM base.zones),
  (SELECT count(*) = 3 AND min(riders) > 0 AND min(drivers) > 0 AND sum(riders) =
    (SELECT count(*) FROM dimensional.dim_rider) FROM by_zone),
  count(DISTINCT rider_id), count(*),
  (SELECT count(DISTINCT driver_id) FROM dimensional.fact_driver_state_history
    WHERE dispatch_state = 'available'),
  (SELECT count(*) FROM dimensional.fact_match),
  (SELECT count(*) = 6374 AND count(DISTINCT m.match_id) = 6374 FROM dimensional.fact_match m
    JOIN requests r ON r.rider_id = m.rider_id AND r.resolved_at = m.matched_at)
FROM requests;

-- @ README-overview.md
-- > There are {} zones, {} riders and {} drivers. The riders asked for {} rides, and {} matches were
--   made.
SELECT (SELECT count(*) FROM dimensional.dim_zone), (SELECT count(*) FROM dimensional.dim_rider),
  (SELECT count(*) FROM dimensional.dim_driver), (SELECT count(*) FROM requests),
  (SELECT count(*) FROM dimensional.fact_match);

-- @ README-overview.md
-- > {A free driver in the same zone is matched to the rider}; {with none free, the rider waits, and may
--   give up}. {A match can also fail, when the driver declines or the rider does not show up}.
SELECT
  (SELECT count(*) = 6374 AND bool_and(z.zone_id = m.pickup_zone_id) FROM dimensional.fact_match m
    JOIN dimensional.fact_driver_zone z ON z.driver_id = m.driver_id AND z.entered_at <= m.matched_at
      AND (z.exited_at IS NULL OR z.exited_at > m.matched_at)),
  count(*) FILTER (WHERE waited AND outcome = 'penalty') > 0
    AND count(*) FILTER (WHERE waited AND outcome = 'enroute') > 0,
  (SELECT list(DISTINCT dispatch_state ORDER BY dispatch_state) = ['arrived', 'enroute', 'waiting']
    FROM steps WHERE next_state = 'penalty')
FROM requests;

-- @ README-overview.md
-- > {Trips take drivers from zone to zone, so a zone can run short of them}.
SELECT count(*) FILTER (WHERE came_from = 'driving' AND zone_id <> last_zone_id) > 1000
  AND (SELECT bool_or(drivers = 0) FROM on_the_hour)
FROM stays;

-- Riders and drivers per hour while a zone surges, against the same zone's same hour of the day
-- when it does not.
-- @ README-overview.md
-- > {When it runs hot, the zone slows its rider sign-ups and draws in more drivers}.
SELECT sum(riders) < 0.6 * sum(calm_riders) AND sum(drivers) > 1.5 * sum(calm_drivers) FROM (
  SELECT *, avg(riders) FILTER (WHERE driver_logon_multiplier = 1) OVER w AS calm_riders,
    avg(drivers) FILTER (WHERE driver_logon_multiplier = 1) OVER w AS calm_drivers
  FROM (
    SELECT zone_id, at_hour, driver_logon_multiplier,
      (SELECT count(*) FROM source.riders WHERE pickup_zone_id = o.zone_id
        AND created_at >= at_hour AND created_at < at_hour + INTERVAL 1 HOUR) AS riders,
      (SELECT count(*) FROM source.drivers WHERE base_zone_id = o.zone_id
        AND created_at >= at_hour AND created_at < at_hour + INTERVAL 1 HOUR) AS drivers
    FROM on_the_hour o
  ) WINDOW w AS (PARTITION BY zone_id, hour(at_hour))
) WHERE driver_logon_multiplier > 1;

-- The exercise has one answer: the zone with the lowest match rate is clear of the next.
-- @ README-overview.md
-- > {in which zone do riders go without most often}?
SELECT list(match_rate ORDER BY match_rate)[2] - min(match_rate) > 0.02
  AND arg_min(zone_name, match_rate) = 'Riverside'
FROM by_zone;

-- @ README-overview.md
-- > {Riders whose rides go well climb from new to silver to gold}, and {a bad experience moves them
--   back down}: {how many end in each band}?
SELECT
  bool_and(came_from = 'completed') FILTER (WHERE [band, next_band] IN (['new', 'silver'], ['silver', 'gold'])),
  bool_and(came_from = 'penalty') FILTER (WHERE [band, next_band] IN (['silver', 'new'], ['gold', 'silver']))
    AND bool_and(band = next_band OR [band, next_band] IN
      (['new', 'silver'], ['silver', 'gold'], ['silver', 'new'], ['gold', 'silver'])),
  (SELECT count(DISTINCT loyalty_band) = 3 FROM source.riders)
FROM band_moves;

-- @ README.md
-- > (`dimensional.yaml`) holds the matches and {every timeline that explains them}
-- Every property whose history changes, but the statuses and running counts, has a table of as many rows.
SELECT list(n ORDER BY n) = (SELECT list(estimated_size ORDER BY estimated_size) FROM duckdb_tables()
  WHERE database_name = 'dimensional' AND table_name LIKE 'fact_%' AND table_name <> 'fact_match')
FROM (
  SELECT count(*) AS n FROM bundle.history
  WHERE property NOT IN ('status', 'ride_count', 'session_rides', 'run__rider_journey')
  GROUP BY kind, property HAVING count(*) > count(DISTINCT record_id)
);

-- @ README.md
-- > the emit's own anchor ({2026-01-09T00:00} UTC)
SELECT min(created_at) = TIMESTAMP '2026-01-09' FROM base.zones;

-- ---- the configs table -------------------------------------------------------

-- @ README.md
-- > {The state tables show each row as it stood at the end of the data}; {every timeline is in the audit
--   log}
SELECT
  (SELECT bool_and(r.status = s.status) AND count(*) = 2454 FROM source.riders r
    JOIN statuses s ON s.rider_id = r.rider_id AND s.next_status IS NULL),
  (SELECT list_sort(list(DISTINCT key)) = ['active', 'current_zone_id', 'deactivated_at', 'demand_pressure',
      'dispatch_state', 'driver_logon_multiplier', 'loyalty_band', 'request_count', 'ride_count', 'rider_signup_multiplier',
      'status', 'supply_pressure']
    FROM (SELECT unnest(json_keys(changes)) AS key FROM source.versions WHERE event = 'update'));

-- The state tables' columns that base lacks; every table of source but its audit log is there.
-- @ README.md
-- > one table per kind, {every column of the same table in `source.yaml` but `updated_at`, and more},
--   {the same ids} (
SELECT
  (SELECT list(DISTINCT column_name) = ['updated_at'] FROM duckdb_columns() s
    WHERE database_name = 'source' AND table_name <> 'versions'
      AND NOT EXISTS (FROM duckdb_columns() b WHERE b.database_name = 'base'
        AND b.table_name = s.table_name AND b.column_name = s.column_name))
    AND (SELECT bool_and(extra) FROM (
      SELECT count(*) FILTER (WHERE database_name = 'base')
        > count(*) FILTER (WHERE database_name = 'source') AS extra
      FROM duckdb_columns() WHERE table_name IN ('riders', 'drivers', 'zones', 'matches')
        AND database_name IN ('base', 'source') GROUP BY table_name)),
  (SELECT count(*) = 2454 FROM source.riders JOIN base.riders USING (rider_id, account_id))
    AND (SELECT count(*) = 2040 FROM source.drivers JOIN base.drivers USING (driver_id, account_id))
    AND (SELECT count(*) = 3 FROM source.zones JOIN base.zones USING (zone_id, name))
    AND (SELECT count(*) = 6374 FROM source.matches
      JOIN base.matches USING (match_id, rider_id, driver_id, matched_at));

-- @ README.md
-- > the answer key (`base.yaml`) {adds the columns they leave out}
SELECT count(*) = 4 FROM duckdb_columns() b WHERE database_name = 'base'
  AND column_name IN ('propensity', 'strategy', 'dest_weight', 'match_type')
  AND NOT EXISTS (FROM duckdb_columns() o WHERE o.database_name IN ('source', 'dimensional')
    AND o.column_name = b.column_name);

-- @ README.md
-- > `engine__decision` is {the one table any config writes empty} ({this world makes no decisions})
SELECT list(database_name || '.' || table_name) = ['base.engine__decision'],
  (SELECT count(*) = 0 FROM bundle.records__engine__decision)
FROM duckdb_tables() WHERE database_name IN ('base', 'source', 'dimensional') AND estimated_size = 0;

-- @ README.md
-- > {This world records no decision}; `engine__decision` {ships empty in the answer key}, and {neither
--   the warehouse nor the app database has an events table}.
SELECT (SELECT count(*) = 0 FROM bundle.records__engine__decision),
  (SELECT count(*) = 0 FROM base.engine__decision),
  (SELECT count(*) = 0 FROM duckdb_tables() WHERE database_name IN ('source', 'dimensional')
    AND (table_name LIKE '%event%' OR table_name LIKE '%decision%'));

-- ---- lesson one: the wait and the match --------------------------------------

-- @ README.md
-- > {If a free driver is in the rider's zone, the next step is `enroute` (matched)}; {if not, the rider
--   is `waiting`}, and {the step after that is `enroute` or, when the rider gives up, `penalty`}.
SELECT bool_and(NOT waited) FILTER (WHERE free > 0), bool_and(waited) FILTER (WHERE free = 0),
  bool_and(outcome IN ('enroute', 'penalty')) FILTER (WHERE waited)
FROM (
  SELECT r.*, (
      SELECT count(*) FROM dimensional.fact_driver_state_history d
      JOIN dimensional.fact_driver_zone z USING (driver_id)
      WHERE d.dispatch_state = 'available' AND z.zone_id = r.zone_id
        AND d.entered_at < s.next_at AND (d.exited_at IS NULL OR d.exited_at >= s.next_at)
        AND z.entered_at < s.next_at AND (z.exited_at IS NULL OR z.exited_at >= s.next_at)
    ) AS free
  FROM requests r JOIN steps s ON s.rider_id = r.rider_id AND s.entered_at = r.requested_at
);

-- @ README.md
-- > {Skipping the `waiting` rows, the step after each request is its outcome}
SELECT bool_and(outcome IN ('enroute', 'penalty')) FROM requests;

-- @ README.md
-- > Riverside is the supply desert: {it has the fewest drivers based in it} ({} of {}, by
--   `dim_driver.base_zone_id`), and {each trip moves its driver on to the rider's drop-off zone}.
SELECT arg_min(zone_name, drivers) = 'Riverside',
  max(drivers) FILTER (WHERE zone_name = 'Riverside'), sum(drivers),
  (SELECT count(*) = count(z.zone_id) AND bool_and(z.zone_id = m.dropoff_zone_id)
    FROM dimensional.fact_match m
    JOIN steps s ON s.rider_id = m.rider_id AND s.entered_at = m.released_at
      AND s.dispatch_state = 'completed'
    LEFT JOIN dimensional.fact_driver_zone z ON z.driver_id = m.driver_id
      AND z.entered_at <= m.released_at AND (z.exited_at IS NULL OR z.exited_at > m.released_at))
FROM by_zone;

-- @ README.md
-- > {The evening peak, from 17:00 to the end of the 20:00 hour, is the busiest}, and {} to {}% of its
--   requests are matched.
SELECT min(requests) FILTER (WHERE hour BETWEEN 17 AND 20)
    > max(requests) FILTER (WHERE hour NOT BETWEEN 17 AND 20),
  min(match_pct) FILTER (WHERE hour BETWEEN 17 AND 20),
  max(match_pct) FILTER (WHERE hour BETWEEN 17 AND 20)
FROM by_hour;

-- @ README.md
-- > {The small hours match least}: {at 05:00} only {}% of requests find a driver, and {from 04:00 to
--   06:00} a matched rider waits {} to {} minutes on average, against {} to {} {from 10:00 to 14:00}.
SELECT list_sort(list(hour ORDER BY match_pct)[:5]) = [2, 3, 4, 5, 6],
  arg_min(hour, match_pct) = 5, min(match_pct),
  list_sort(list(hour ORDER BY wait_minutes DESC)[:3]) = [4, 5, 6],
  min(wait_minutes) FILTER (WHERE hour BETWEEN 4 AND 6),
  max(wait_minutes) FILTER (WHERE hour BETWEEN 4 AND 6),
  min(wait_minutes) FILTER (WHERE hour BETWEEN 10 AND 14),
  max(wait_minutes) FILTER (WHERE hour BETWEEN 10 AND 14),
  max(wait_minutes) FILTER (WHERE hour BETWEEN 10 AND 14) < min(wait_minutes) FILTER (WHERE hour BETWEEN 4 AND 6)
FROM by_hour;

-- @ README.md
-- > `fact_match` is the same {} matches from the other side: {one row per match}
SELECT count(*), count(*) = count(DISTINCT match_id)
  AND count(*) = (SELECT count(*) FROM requests WHERE outcome = 'enroute')
FROM dimensional.fact_match;

-- @ README.md
-- > The {} requests that never matched are the {} abandoned requests ({`waiting` then `penalty`}); {none
--   is still waiting at the end of the data}.
SELECT count(*) - (SELECT count(*) FROM dimensional.fact_match),
  (SELECT count(*) FROM statuses WHERE status = 'abandoned'),
  (SELECT count(*) FROM steps WHERE dispatch_state = 'waiting' AND next_state = 'penalty')
    = count(*) FILTER (WHERE outcome <> 'enroute'),
  (SELECT count(*) = 0 FROM steps WHERE dispatch_state IN ('requesting', 'waiting') AND next_state IS NULL)
FROM requests;

-- ---- lesson two: surge ---------------------------------------------------------

-- @ README.md
-- > {Each zone publishes a demand signal (its riders still waiting for a driver, through a transfer
--   curve)} and {a supply signal (its free drivers through the same curve)}, {each 1.0 when neutral}.
SELECT bool_and(demand = least(1 + 0.5 * riders, 3)), bool_and(supply = least(1 + 0.5 * drivers, 3)),
  min(demand) = 1.0 AND min(supply) = 1.0
FROM on_the_hour;

-- @ README.md
-- > hold {one row per interval a value held}.
SELECT bool_and(value IS DISTINCT FROM last_value) FROM (
  SELECT demand_pressure AS value, lag(demand_pressure) OVER w AS last_value
  FROM dimensional.fact_zone_demand_pressure WINDOW w AS (PARTITION BY zone_id ORDER BY entered_at)
  UNION ALL
  SELECT supply_pressure, lag(supply_pressure) OVER (PARTITION BY zone_id ORDER BY entered_at)
  FROM dimensional.fact_zone_supply_pressure
);

-- @ README.md
-- > {where demand pressure outruns supply pressure, waiting riders outnumber free drivers and the zone
--   surges}.
SELECT bool_and(riders > drivers AND driver_logon_multiplier > 1) FILTER (WHERE demand > supply)
  AND bool_and(riders <= drivers) FILTER (WHERE demand <= supply)
FROM on_the_hour;

-- @ README.md
-- > {Both values are numbers already}, so the casts below change nothing.
SELECT count(*) = 2 AND bool_and(data_type = 'DOUBLE') FROM duckdb_columns()
WHERE database_name = 'dimensional' AND column_name IN ('demand_pressure', 'supply_pressure');

-- @ README.md
-- > the queries here count it up to that instant, {}:
SELECT ends_at::DATE FROM ending;

-- @ README.md
-- > {The zone that surges most is the zone that matches least}: {Riverside's riders outrun its drivers more
--   than three times as long as Downtown's}.
SELECT arg_max(zone_name, shown) = arg_min(zone_name, match_rate)
    AND arg_max(zone_name, pulled) = arg_min(zone_name, match_rate),
  max(shown) FILTER (WHERE zone_name = 'Riverside')
    BETWEEN 3 * max(shown) FILTER (WHERE zone_name = 'Downtown')
      AND 3.5 * max(shown) FILTER (WHERE zone_name = 'Downtown')
FROM surge_hours JOIN by_zone USING (zone_name);

-- @ README.md
-- > {A zone with no free driver surges even when nobody waits, and then both pressures read 1.0}: the
--   multipliers below are at work for {} hours in Downtown, {} in Midtown and {} in Riverside, {about three to four
--   times the hours the pressures show}.
SELECT
  (SELECT bool_and(driver_logon_multiplier > 1) FILTER (WHERE drivers = 0 AND riders = 0)
      AND bool_and(demand = 1 AND supply = 1) FILTER (WHERE drivers = 0 AND riders = 0)
      AND count(*) FILTER (WHERE drivers = 0 AND riders = 0) > 0 FROM on_the_hour),
  max(pulled) FILTER (WHERE zone_name = 'Downtown'), max(pulled) FILTER (WHERE zone_name = 'Midtown'),
  max(pulled) FILTER (WHERE zone_name = 'Riverside'),
  round(min(pulled / shown)) = 3 AND round(max(pulled / shown)) = 4
FROM surge_hours;

-- @ README.md
-- > {The pressures say why a zone surges; the multipliers say when}.
SELECT bool_and((driver_logon_multiplier > 1) = (drivers = 0)) AND count(*) FILTER (WHERE driver_logon_multiplier > 1 AND demand <= supply) > 0
FROM on_the_hour;

-- @ README.md
-- > `fact_zone_rider_signup_multiplier.rider_signup_multiplier` {drops below 1.0 to damp a surging zone's signups} and
--   `fact_zone_driver_logon_multiplier.driver_logon_multiplier` {rises above 1.0 to pull drivers in}. {The two multipliers move together,
--   so the hours a zone's driver log-ons are lifted are the hours its rider signups are damped}.
SELECT min(rider_signup_multiplier) < 1 AND max(rider_signup_multiplier) = 1, max(driver_logon_multiplier) > 1 AND min(driver_logon_multiplier) = 1,
  bool_and((driver_logon_multiplier > 1) = (rider_signup_multiplier < 1))
FROM surge;

-- @ README.md
-- > {Riverside, boosted longest, made fewer riders and more drivers than its share}; {Downtown, boosted
--   least, the reverse}.
SELECT arg_max(zone_name, pulled) = 'Riverside'
    AND bool_and(riders < rider_share AND drivers > driver_share) FILTER (WHERE zone_name = 'Riverside'),
  arg_min(zone_name, pulled) = 'Downtown'
    AND bool_and(riders > rider_share AND drivers < driver_share) FILTER (WHERE zone_name = 'Downtown')
FROM (
  SELECT zone_name, rider_share, driver_share, riders / sum(riders) OVER () AS riders,
    drivers / sum(drivers) OVER () AS drivers
  FROM by_zone JOIN dimensional.dim_zone USING (zone_name)
) JOIN surge_hours USING (zone_name);

-- @ README.md
-- > {A trip leaves its driver in the rider's drop-off zone, and not every driver goes straight home}.
SELECT count(*) FILTER (WHERE next_state = 'repositioning') < 0.5 * count(*) FROM (
  SELECT z.zone_id <> base_zone_id AS away, d.*,
    lag(d.dispatch_state) OVER w AS came_from, lead(d.dispatch_state) OVER w AS next_state
  FROM dimensional.fact_driver_state_history d JOIN dimensional.dim_driver USING (driver_id)
  JOIN dimensional.fact_driver_zone z ON z.driver_id = d.driver_id AND z.entered_at <= d.entered_at
    AND (z.exited_at IS NULL OR z.exited_at > d.entered_at)
  WINDOW w AS (PARTITION BY d.driver_id ORDER BY d.entered_at)
) WHERE dispatch_state = 'available' AND came_from = 'driving' AND away;

-- @ README.md
-- > {A driver's last stay has no `fact_driver_zone.exited_at`, even after the driver logs off}, so end it
--   at the driver's `offline` row, or, for a driver still online, at the end of the data (`{}`)
SELECT
  (SELECT count(*) FILTER (WHERE exited_at IS NULL) = count(DISTINCT driver_id) FROM stays)
    AND (SELECT count(*) > 2000 FROM dimensional.fact_driver_state_history WHERE dispatch_state = 'offline'),
  ends_at::DATE
FROM ending;

-- @ README.md
-- > {Trips drain drivers into Downtown, out of both other zones}: Midtown has {}% fewer driver hours than
--   its own drivers log, Riverside, {the zone that matches least}, {}% fewer.
SELECT bool_and((spent > own) = (zone_name = 'Downtown')),
  max(100 * (1 - spent / own)) FILTER (WHERE zone_name = 'Midtown'),
  (SELECT arg_min(zone_name, match_rate) = 'Riverside' FROM by_zone),
  max(100 * (1 - spent / own)) FILTER (WHERE zone_name = 'Riverside')
FROM zone_hours;

-- @ README.md
-- > on {} of the {} matches the driver was away from its base ({`fact_match.pickup_zone_id`, the zone rider
--   and driver were both in, is not the driver's `dim_driver.base_zone_id`}).
SELECT count(*) FILTER (WHERE pickup_zone_id <> base_zone_id), count(*),
  (SELECT count(*) = 6374 AND bool_and(z.zone_id = m.pickup_zone_id) FROM dimensional.fact_match m
    JOIN dimensional.fact_driver_zone z ON z.driver_id = m.driver_id AND z.entered_at <= m.matched_at
      AND (z.exited_at IS NULL OR z.exited_at > m.matched_at))
FROM dimensional.fact_match JOIN dimensional.dim_driver USING (driver_id);

-- ---- lesson three: loyalty -----------------------------------------------------

-- @ README.md
-- > {Every request that resolves ends in `idle`, whatever its outcome} ({} are still in flight at the end of
--   the data): {a completed ride goes through `completed` (the band may climb a tier)}, {a bad outcome
--   through `penalty` (the band drops a tier, unless it is still `new`)}.
SELECT
  (SELECT bool_and(next_state = 'idle') FROM steps WHERE dispatch_state IN ('completed', 'penalty')),
  (SELECT count(*) FROM steps WHERE next_state IS NULL AND dispatch_state <> 'idle'),
  bool_or(next_band <> band) FILTER (WHERE came_from = 'completed')
    AND bool_and(next_band = band OR [band, next_band] IN (['new', 'silver'], ['silver', 'gold']))
      FILTER (WHERE came_from = 'completed'),
  bool_and(next_band = CASE band WHEN 'gold' THEN 'silver' ELSE 'new' END) FILTER (WHERE came_from = 'penalty')
FROM band_moves;

-- @ README.md
-- > {From `idle` the rider rides again (a new `requesting` row) or stays idle, and the band it holds keys
--   the chance}.
SELECT (SELECT bool_and(next_state = 'requesting' OR next_state IS NULL) FROM steps WHERE dispatch_state = 'idle')
  AND avg(rode_again::INT) FILTER (WHERE next_band = 'gold')
    > avg(rode_again::INT) FILTER (WHERE next_band = 'silver') + 0.1
  AND avg(rode_again::INT) FILTER (WHERE next_band = 'silver')
    > avg(rode_again::INT) FILTER (WHERE next_band = 'new') + 0.1
FROM band_moves;

-- @ README.md
-- > {A bad outcome costs a silver or gold rider twice: the ride, and a tier of the band that brings the rider
--   back}. {A `new` rider has no tier to lose}. {No rider is ever deactivated}; {a rider who stops riding
--   simply stays `idle`}.
SELECT bool_and(next_band <> band) FILTER (WHERE came_from = 'penalty' AND band <> 'new'),
  bool_and(next_band = 'new') FILTER (WHERE came_from = 'penalty' AND band = 'new'),
  (SELECT bool_and(active AND deactivated_at IS NULL) FROM base.riders),
  (SELECT count(*) = 0 FROM steps WHERE dispatch_state = 'idle' AND next_state <> 'requesting')
FROM band_moves;

-- ---- the traps -------------------------------------------------------------------

-- @ README.md
-- > The state a rider leaves into `penalty` names the bad outcome: {after `waiting` the rider gave up},
--   {after `enroute` the driver declined}, {after `arrived` the rider did not show}.
SELECT bool_and(l.status = 'abandoned') FILTER (WHERE s.came_from = 'waiting'),
  bool_and(l.status = 'declined') FILTER (WHERE s.came_from = 'enroute'),
  bool_and(l.status = 'no_show') FILTER (WHERE s.came_from = 'arrived')
FROM steps s LEFT JOIN rider_log l ON l.rider_id = s.rider_id AND l.occurred_at = s.entered_at
WHERE s.dispatch_state = 'penalty';

-- @ README.md
-- > {Both start each request at `requesting`}, but {the status never says `waiting`}: {it reads `seeking`
--   exactly while the step waits}, and {a request matched at once goes from `requesting` straight to
--   `matched`}.
SELECT
  (SELECT bool_and(status = 'requesting' AND step = 'requesting') FROM rider_log
    WHERE status = 'requesting' OR step = 'requesting'),
  (SELECT count(*) = 0 FROM rider_log WHERE status = 'waiting'),
  (SELECT count(*) = count(w.rider_id) AND count(*) = (SELECT count(*) FROM steps WHERE dispatch_state = 'waiting')
    FROM statuses s LEFT JOIN steps w ON w.rider_id = s.rider_id AND w.dispatch_state = 'waiting'
      AND w.entered_at = s.occurred_at AND w.next_at = s.next_at WHERE s.status = 'seeking'),
  (SELECT bool_and(s.next_status = 'matched') FROM statuses s JOIN requests r
    ON r.rider_id = s.rider_id AND r.requested_at = s.occurred_at WHERE s.status = 'requesting' AND NOT r.waited);

-- @ README.md
-- > as the atlas's rider state `seeking` (a try that {takes no time and leaves no row})
SELECT count(*) = 0 FROM steps WHERE dispatch_state = 'seeking';

-- @ README.md
-- > {`marketplace.rider` carries the status and not the dispatch step}, so {the feed shows when each request
--   began, waited and matched}, but {not when the driver reached the pickup}: {`matched` lasts from the match
--   until the rider is `on_trip`, `declined` or a `no_show`}.
SELECT
  (SELECT bool_and(json_exists(after, '$.status') AND NOT json_exists(after, '$.dispatch_state'))
    FROM stream."marketplace.rider"),
  (SELECT count(*) FILTER (WHERE (after ->> 'status') = 'requesting') = (SELECT count(*) FROM requests)
      AND count(*) FILTER (WHERE (after ->> 'status') = 'seeking') = (SELECT count(*) FROM requests WHERE waited)
      AND count(*) FILTER (WHERE (after ->> 'status') = 'matched') = (SELECT count(*) FROM dimensional.fact_match)
    FROM stream."marketplace.rider"),
  (SELECT bool_and(status IS NULL) FROM rider_log WHERE step = 'arrived'),
  (SELECT list(DISTINCT next_status ORDER BY next_status) = ['declined', 'no_show', 'on_trip']
      AND count(*) = (SELECT count(*) FROM dimensional.fact_match) FROM statuses WHERE status = 'matched');

-- ---- the corrupted extract --------------------------------------------------------

-- @ README.md
-- > {} defects in {} families.
SELECT count(*), count(DISTINCT (defect ->> 'class')) FROM corrupt.defects;

-- @ README.md
-- > {} riders lose their card, drawn
SELECT count(DISTINCT (defect -> '$.location.row.keys')::VARCHAR) FROM corrupt.defects
WHERE (defect ->> '$.location.column') = 'prop__payment_card';

-- @ README.md
-- > {In the clean data no rider is without a card}:
SELECT count(*) = count(payment_card) FROM dimensional.dim_rider;

-- @ README.md
-- > {} riders lose their `dim_rider.app_user_agent`, {uniformly}.
-- The share lost among new riders is near the share lost among the others.
SELECT count(*), abs(avg((r.loyalty_band = 'new')::INT)
    - (SELECT avg((loyalty_band = 'new')::INT) FROM source.riders)) < 0.1
FROM (
  SELECT (SELECT value ->> 1 FROM json_each(defect -> '$.location.row.keys')
    WHERE (value ->> 0) = 'record_id') AS record_id
  FROM corrupt.defects WHERE (defect ->> '$.location.column') = 'prop__app_user_agent'
) JOIN bundle.records__rider b USING (record_id) JOIN source.riders r ON r.rider_id = b.presentation_id;

-- @ README.md
-- > {} matches are written {twice}, so {each shows as two rows of `fact_match` with the same match id}:
SELECT count(DISTINCT keys), count(*) = count(DISTINCT keys), bool_and(place = 'records__engine__pairing')
FROM (
  SELECT (defect -> '$.location.row.keys')::VARCHAR AS keys, (defect ->> '$.location.table') AS place
  FROM corrupt.defects WHERE (defect ->> 'class') = 'duplicate_row'
);

-- Every step the clean history holds between a window's first and last lost step is lost.
-- @ README.md
-- > {Every rider dispatch step written in two windows} ({} to {}, {the morning peak}; {} to {}) is lost:
--   {} steps.
SELECT count(*) = 2 AND bool_and(steps = (SELECT count(*) FROM steps s
    WHERE s.entered_at BETWEEN o.from_at AND o.until_at)),
  strftime(min(from_at), '%Y-%m-%d %H:%M'), strftime(arg_min(until_at, day), '%H:%M'),
  (SELECT list_sort(list(hour ORDER BY requests DESC)[:3]) = [7, 8, 9] FROM by_hour WHERE hour < 12),
  strftime(max(from_at), '%Y-%m-%d %H:%M'), strftime(arg_max(until_at, day), '%H:%M'), sum(steps)
FROM outages o;

-- The corrupted copy holds the clean history less the lost steps.
-- @ README.md
-- > `fact_rider_state_history` has {} rows instead of {}, and on those two days
--   `fact_rider_state_history.entered_date_key` counts {} and {} steps instead of {} and {}.
SELECT count(*) - count(l.lost_at), count(*),
  count(*) FILTER (WHERE entered_date_key = 20260131) - count(l.lost_at) FILTER (WHERE entered_date_key = 20260131),
  count(*) FILTER (WHERE entered_date_key = 20260202) - count(l.lost_at) FILTER (WHERE entered_date_key = 20260202),
  count(*) FILTER (WHERE entered_date_key = 20260131), count(*) FILTER (WHERE entered_date_key = 20260202)
FROM dimensional.fact_rider_state_history h LEFT JOIN lost l ON l.rider_id = h.rider_id AND l.lost_at = h.entered_at;

-- @ README.md
-- > on those {} days
SELECT count(*) FROM outages;

-- @ README.md
-- > `defects.json` {lists every defect with the record it hit and the conformance checks it breaks} (by class:
--   missing_value {}, duplicate_row {}, dropped_event {}).
SELECT bool_and(json_array_length(defect -> '$.location.row.keys') > 0 AND json_array_length(defect -> 'impact') > 0),
  count(*) FILTER (WHERE (defect ->> 'class') = 'missing_value'),
  count(*) FILTER (WHERE (defect ->> 'class') = 'duplicate_row'),
  count(*) FILTER (WHERE (defect ->> 'class') = 'dropped_event')
FROM corrupt.defects;

-- @ README.md
-- > Why a driver declined or a rider gave up: {no reason is recorded}.
SELECT count(*) = 0 FROM duckdb_columns() WHERE database_name IN ('source', 'dimensional', 'base', 'bundle')
  AND (column_name LIKE '%reason%' OR column_name LIKE '%cause%');

-- @ README.md
-- > {A price}: the pressures are the surge's inputs, not a fare.
SELECT count(*) = 0 FROM duckdb_columns() WHERE database_name IN ('source', 'dimensional', 'base', 'bundle')
  AND (column_name LIKE '%price%' OR column_name LIKE '%fare%' OR column_name LIKE '%amount%');

-- ---- the configs' descriptions ------------------------------------------------------

-- @ base.yaml, dimensional.yaml, source.yaml
-- > {}-zone ride-hailing marketplace
SELECT count(*) FROM dimensional.dim_zone;

-- @ dimensional.yaml
-- > The zone's reporting label: {Downtown, Midtown or Riverside}.
SELECT list(zone_name ORDER BY zone_name) = ['Downtown', 'Midtown', 'Riverside'] FROM dimensional.dim_zone;

-- @ dimensional.yaml, source.yaml
-- > {Two-letter state code of the zone}.
SELECT bool_and(regexp_full_match(state, '[A-Z]{2}')) FROM source.zones;

-- The riders and drivers each zone made come out near its share.
-- @ dimensional.yaml, source.yaml
-- > {The zone's share of the city's rider signups, before surge damps it}.
SELECT sum(rider_share) = 1 AND max(abs(made - rider_share)) < 0.02 FROM (
  SELECT rider_share, riders / sum(riders) OVER () AS made
  FROM by_zone JOIN dimensional.dim_zone USING (zone_name)
);

-- @ dimensional.yaml, source.yaml
-- > {The zone's share of the city's driver log-ons, before surge lifts it}.
SELECT sum(driver_share) = 1 AND max(abs(made - driver_share)) < 0.03 FROM (
  SELECT driver_share, drivers / sum(drivers) OVER () AS made
  FROM by_zone JOIN dimensional.dim_zone USING (zone_name)
);

-- @ dimensional.yaml
-- > contact, home and payment details, and {the two zones the rider's trips run between}.
SELECT count(*) = count(pickup_zone_id) AND count(*) = count(dropoff_zone_id) FROM dimensional.dim_rider;

-- @ base.yaml
-- > who the rider is, {its two zones}, and where its last request stands.
SELECT count(*) = count(pickup_zone_id) AND count(*) = count(dropoff_zone_id) FROM base.riders;

-- @ dimensional.yaml, source.yaml
-- > The rider's age in years at signup.
SELECT bool_and(date_part('year', age(created_at, date_of_birth)) = age_at_signup) FROM source.riders;

-- @ dimensional.yaml, source.yaml
-- > The driver's age in years at first log-on, when the account was made.
SELECT bool_and(date_part('year', age(created_at, date_of_birth)) = age_at_signup) FROM source.drivers;

-- @ dimensional.yaml, source.yaml
-- > {The zone the rider signed up in and hails every ride from}
SELECT count(*) = 6374 AND bool_and(z.zone_id = r.pickup_zone_id) FROM source.matches m
JOIN source.riders r USING (rider_id)
JOIN dimensional.fact_driver_zone z ON z.driver_id = m.driver_id AND z.entered_at <= m.matched_at
  AND (z.exited_at IS NULL OR z.exited_at > m.matched_at);

-- @ dimensional.yaml, source.yaml
-- > The driver's home zone, {where the driver logs on and repositions back to}
SELECT bool_and(zone_id = base_zone_id) FILTER (WHERE last_zone_id IS NULL OR came_from = 'repositioning')
FROM stays;

-- @ dimensional.yaml, source.yaml
-- > The match's number in creation order, from {}.
SELECT min(match_id) FROM (
  SELECT match_id, match_id = row_number() OVER (ORDER BY matched_at) - 1 AS in_order FROM dimensional.fact_match
) HAVING bool_and(in_order);

-- @ dimensional.yaml
-- > When the match was released: {the trip completed, the driver declined, or the rider did not show}. {NULL
--   on a match still held at the end of the data}.
SELECT
  (SELECT count(*) = count(l.status) AND list_sort(list(DISTINCT l.status)) = ['completed', 'declined', 'no_show']
    FROM dimensional.fact_match m LEFT JOIN rider_log l ON l.rider_id = m.rider_id AND l.occurred_at = m.released_at
      AND l.status IS NOT NULL WHERE m.released_at IS NOT NULL),
  (SELECT bool_and(s.dispatch_state = 'on_trip') AND count(*) = 2 FROM dimensional.fact_match m
    JOIN steps s ON s.rider_id = m.rider_id AND s.next_state IS NULL WHERE m.released_at IS NULL);

-- @ source.yaml
-- > When the match was released: {the trip completed, the driver declined, or the rider did not show}. {NULL
--   while held}.
SELECT count(l.status) = count(m.released_at)
    AND bool_and(l.status IN ('completed', 'declined', 'no_show')) FILTER (WHERE m.released_at IS NOT NULL),
  count(*) FILTER (WHERE m.released_at IS NULL) = (SELECT count(*) FROM source.riders WHERE status = 'on_trip')
FROM source.matches m LEFT JOIN rider_log l
  ON l.rider_id = m.rider_id AND l.occurred_at = m.released_at AND l.status IS NOT NULL;

-- @ base.yaml
-- > When the match was released; NULL on the {} still held.
SELECT count(*) FROM base.matches WHERE released_at IS NULL;

-- @ dimensional.yaml
-- > {requesting and waiting are the wait for a driver}; {the state a trip leaves into penalty names its bad
--   outcome}.
SELECT (SELECT count(*) FROM steps WHERE next_state = 'enroute' AND dispatch_state IN ('requesting', 'waiting'))
    = (SELECT count(*) FROM dimensional.fact_match),
  bool_and(l.status = CASE s.came_from WHEN 'waiting' THEN 'abandoned' WHEN 'enroute' THEN 'declined'
    WHEN 'arrived' THEN 'no_show' END)
FROM steps s LEFT JOIN rider_log l ON l.rider_id = s.rider_id AND l.occurred_at = s.entered_at
WHERE s.dispatch_state = 'penalty';

-- @ dimensional.yaml
-- > {requesting, waiting, enroute, arrived, on_trip, completed, penalty or idle}. {penalty after waiting is an
--   abandoned request, after enroute a driver's decline, after arrived a no-show}; {on_trip then completed
--   is a completed ride}. {Every request that resolves ends in idle} ({} are still in flight at the end of
--   the data): {the rider rides again (a new requesting row) or stays idle}.
SELECT list(DISTINCT dispatch_state ORDER BY dispatch_state)
    = ['arrived', 'completed', 'enroute', 'idle', 'on_trip', 'penalty', 'requesting', 'waiting'],
  bool_and(l.status = CASE s.came_from WHEN 'waiting' THEN 'abandoned' WHEN 'enroute' THEN 'declined'
    WHEN 'arrived' THEN 'no_show' END) FILTER (WHERE s.dispatch_state = 'penalty'),
  bool_and(s.came_from = 'on_trip' AND l.status = 'completed') FILTER (WHERE s.dispatch_state = 'completed'),
  bool_and(s.next_state = 'idle') FILTER (WHERE s.dispatch_state IN ('completed', 'penalty')),
  count(*) FILTER (WHERE s.next_state IS NULL AND s.dispatch_state <> 'idle'),
  bool_and(s.next_state IS NULL OR s.next_state = 'requesting') FILTER (WHERE s.dispatch_state = 'idle')
FROM steps s LEFT JOIN rider_log l
  ON l.rider_id = s.rider_id AND l.occurred_at = s.entered_at AND l.status IS NOT NULL;

-- @ dimensional.yaml
-- > one row per state a driver was in, {from log-on (available) to log-off (offline)}.
SELECT bool_and(dispatch_state = 'available') FILTER (WHERE nth = 1)
  AND bool_and(exited_at IS NULL) FILTER (WHERE dispatch_state = 'offline')
FROM (
  SELECT *, row_number() OVER (PARTITION BY driver_id ORDER BY entered_at) AS nth
  FROM dimensional.fact_driver_state_history
);

-- @ dimensional.yaml
-- > {available (idle supply), reviewing (deciding on a dispatch), driving, repositioning (deadheading home) or
--   offline (logged off for good)}.
SELECT list(DISTINCT dispatch_state ORDER BY dispatch_state)
    = ['available', 'driving', 'offline', 'repositioning', 'reviewing']
FROM dimensional.fact_driver_state_history;

-- @ dimensional.yaml
-- > NULL on the state the driver holds at the end of the data ({offline is always open}).
SELECT bool_and(exited_at IS NULL) FROM dimensional.fact_driver_state_history WHERE dispatch_state = 'offline';

-- @ dimensional.yaml
-- > {A stay begins when the driver logs on at its base zone, ends a trip in another zone or returns to base}.
SELECT bool_and(CASE WHEN last_zone_id IS NULL OR came_from = 'repositioning' THEN zone_id = base_zone_id
  ELSE came_from = 'driving' AND zone_id <> last_zone_id END)
FROM stays;

-- @ dimensional.yaml
-- > {NULL on the driver's last stay, which stays open even after the driver logs off}.
SELECT count(*) FILTER (WHERE exited_at IS NULL) = count(DISTINCT driver_id)
  AND bool_and(exited_at IS NOT NULL OR entered_at = last_entry)
  AND count(*) FILTER (WHERE exited_at IS NULL) > (SELECT count(*) FROM source.drivers WHERE active)
FROM (SELECT *, max(entered_at) OVER (PARTITION BY driver_id) AS last_entry FROM dimensional.fact_driver_zone);

-- @ dimensional.yaml
-- > {How many riders in the zone are waiting for a driver}, as a factor {updated on the hour}: {} with none,
--   {} more for each, {} at most. {A rider with a driver on the way no longer counts}.
SELECT count(*) = 2157 AND bool_and(demand = least(1 + 0.5 * riders, 3)),
  (SELECT bool_and(entered_at = date_trunc('hour', entered_at)) FROM dimensional.fact_zone_demand_pressure),
  max(demand) FILTER (WHERE riders = 0),
  max(demand) FILTER (WHERE riders = 1) - max(demand) FILTER (WHERE riders = 0),
  (SELECT max(demand_pressure) FROM dimensional.fact_zone_demand_pressure),
  (SELECT count(*) > 0 FROM on_the_hour o WHERE demand = 1 AND EXISTS (
    FROM steps s JOIN dimensional.dim_rider r USING (rider_id) WHERE dispatch_state = 'enroute'
      AND r.pickup_zone_id = o.zone_id AND s.entered_at < at_hour AND s.next_at > at_hour))
FROM on_the_hour;

-- @ dimensional.yaml
-- > {How many drivers in the zone are online without a trip}, as a factor {updated on the hour}: {} with none,
--   {} more for each, {} at most.
SELECT count(*) = 2157 AND bool_and(supply = least(1 + 0.5 * drivers, 3)),
  (SELECT bool_and(entered_at = date_trunc('hour', entered_at)) FROM dimensional.fact_zone_supply_pressure),
  max(supply) FILTER (WHERE drivers = 0),
  max(supply) FILTER (WHERE drivers = 1) - max(supply) FILTER (WHERE drivers = 0),
  max(supply) FILTER (WHERE drivers >= 4)
FROM on_the_hour;

-- @ dimensional.yaml
-- > The factor on the zone's rider signups ({} none; {below 1.0 surge is turning riders away}).
SELECT max(rider_signup_multiplier) FILTER (WHERE drivers > 0), max(rider_signup_multiplier) FILTER (WHERE drivers = 0) < 1
FROM on_the_hour;

-- @ dimensional.yaml
-- > The factor on the zone's driver log-ons ({} none; {above 1.0 surge is pulling drivers in}).
SELECT max(driver_logon_multiplier) FILTER (WHERE drivers > 0), min(driver_logon_multiplier) FILTER (WHERE drivers = 0) > 1
FROM on_the_hour;

-- @ dimensional.yaml
-- > {Bands climb on completed rides and drop one tier on each bad outcome (new is the lowest)}.
SELECT bool_and(CASE came_from
    WHEN 'penalty' THEN next_band = CASE band WHEN 'gold' THEN 'silver' ELSE 'new' END
    ELSE next_band = band OR [band, next_band] IN (['new', 'silver'], ['silver', 'gold']) END)
  AND count(*) FILTER (WHERE came_from = 'completed' AND next_band <> band) > 0
FROM band_moves;

-- @ dimensional.yaml
-- > {new, silver or gold}.
SELECT list(DISTINCT loyalty_band ORDER BY loyalty_band) = ['gold', 'new', 'silver'] FROM dimensional.fact_rider_loyalty;

-- @ source.yaml
-- > {new, silver or gold}. {It climbs with completed rides and drops a tier after an abandoned request, a
--   driver's decline or a no-show (new is the lowest)}.
SELECT (SELECT list(DISTINCT loyalty_band ORDER BY loyalty_band) = ['gold', 'new', 'silver'] FROM source.riders),
  bool_and(CASE came_from
    WHEN 'penalty' THEN next_band = CASE band WHEN 'gold' THEN 'silver' ELSE 'new' END
    ELSE next_band = band OR [band, next_band] IN (['new', 'silver'], ['silver', 'gold']) END)
FROM band_moves;

-- @ base.yaml
-- > {new, silver or gold at the end of the data}.
SELECT list(DISTINCT loyalty_band ORDER BY loyalty_band) = ['gold', 'new', 'silver'] FROM base.riders;

-- @ source.yaml
-- > One rider account: who the rider is, the zones its trips run between, and {where its latest request stands}.
SELECT bool_and(r.status = l.status) FROM source.riders r
JOIN statuses l ON l.rider_id = r.rider_id AND l.next_status IS NULL;

-- @ source.yaml
-- > The rider's number in signup order, from {}; {join target of every rider_id}.
SELECT min(rider_id) FILTER (WHERE rider_id = place),
  bool_and(rider_id = place) AND (SELECT count(*) = 0 FROM source.matches ANTI JOIN source.riders USING (rider_id))
FROM (SELECT rider_id, row_number() OVER (ORDER BY created_at) AS place FROM source.riders);

-- @ source.yaml
-- > The driver's number in log-on order, from {}; {join target of every driver_id}.
SELECT min(driver_id) FILTER (WHERE driver_id = place),
  bool_and(driver_id = place) AND (SELECT count(*) = 0 FROM source.matches ANTI JOIN source.drivers USING (driver_id))
FROM (SELECT driver_id, row_number() OVER (ORDER BY created_at) AS place FROM source.drivers);

-- @ source.yaml
-- > When the rider signed up ({and made a first request}).
SELECT count(*) = 2454 AND bool_and(created_at = first_request) FROM source.riders
JOIN (SELECT rider_id, min(requested_at) AS first_request FROM requests GROUP BY 1) USING (rider_id);

-- @ source.yaml
-- > {When this rider row last changed}.
SELECT count(*) = 2454 AND bool_and(updated_at = last_change) FROM source.riders
JOIN (SELECT rider_id, max(occurred_at) AS last_change FROM rider_log GROUP BY 1) USING (rider_id);

-- @ source.yaml
-- > {When this driver row last changed}.
SELECT count(*) = 2040 AND bool_and(updated_at = last_change) FROM source.drivers
JOIN (SELECT item_id AS driver_id, max(occurred_at) AS last_change FROM source.versions
  WHERE item_type = 'driver' GROUP BY 1) USING (driver_id);

-- @ source.yaml
-- > {When a pressure signal or a multiplier last changed}.
SELECT count(*) = 3 AND bool_and(updated_at = last_change) FROM source.zones
JOIN (SELECT item_id AS zone_id, max(occurred_at) AS last_change FROM source.versions
  WHERE item_type = 'zone' GROUP BY 1) USING (zone_id);

-- @ source.yaml
-- > The dispatch system's step for the rider's latest request: {requesting, waiting, enroute, arrived, on_trip,
--   tally (the ride is completed), penalty or idle (the request is over)}. {Its changes in versions show
--   every wait}.
SELECT list(DISTINCT step ORDER BY step)
    = ['arrived', 'enroute', 'idle', 'on_trip', 'penalty', 'requesting', 'tally', 'waiting'],
  count(*) FILTER (WHERE step = 'waiting') = (SELECT count(*) FROM requests WHERE waited)
FROM rider_log;

-- @ source.yaml
-- > {Requests the rider has made}.
SELECT count(*) = 2454 AND bool_and(request_count = n) FROM source.riders
JOIN (SELECT rider_id, count(*) AS n FROM requests GROUP BY 1) USING (rider_id);

-- @ source.yaml
-- > The app's stage for the latest request: {requesting (the request opens), seeking (no driver was free:
--   waiting for one), matched (a driver is on the way or at the pickup), on_trip, then completed, declined,
--   abandoned or no_show}. {It never reads waiting: its seeking is dispatch_state's waiting}.
SELECT list(DISTINCT status ORDER BY status)
    = ['abandoned', 'completed', 'declined', 'matched', 'no_show', 'on_trip', 'requesting', 'seeking'],
  bool_and((status = 'seeking') = (step = 'waiting')) AND bool_and(status <> 'waiting')
FROM rider_log WHERE status IS NOT NULL;

-- @ source.yaml
-- > {Completed rides}; {enough lift the loyalty band}.
SELECT (SELECT bool_and(ride_count = coalesce(n, 0)) FROM source.riders
    LEFT JOIN (SELECT rider_id, count(*) AS n FROM steps WHERE dispatch_state = 'completed' GROUP BY 1)
    USING (rider_id)),
  bool_and(came_from = 'completed') FILTER (WHERE [band, next_band] IN (['new', 'silver'], ['silver', 'gold']))
FROM band_moves;

-- @ source.yaml
-- > {FALSE once the driver has logged off for good}.
SELECT bool_and(active = (status <> 'offline')) FROM source.drivers;

-- @ source.yaml, base.yaml
-- > {When the driver logged off for good; NULL while online}.
SELECT bool_and((deactivated_at IS NULL) = (status <> 'offline')) FROM source.drivers;

-- @ source.yaml
-- > The dispatch system's step: {available (idle supply), reviewing (a dispatch), driving, repositioning
--   (deadheading home) or offline}.
SELECT list(DISTINCT dispatch_state ORDER BY dispatch_state)
    = ['available', 'driving', 'offline', 'repositioning', 'reviewing']
FROM dimensional.fact_driver_state_history;

-- @ source.yaml
-- > The app's stage ({available, driving or offline}).
SELECT list(DISTINCT changes ->> '$.status[1]') FILTER (WHERE (changes ->> '$.status[1]') IS NOT NULL)
    .list_sort() = ['available', 'driving', 'offline']
FROM source.versions WHERE item_type = 'driver';

-- @ source.yaml
-- > {Its changes in versions are the driver's moves}.
SELECT count(*) FILTER (WHERE event = 'update' AND json_exists(changes, '$.current_zone_id'))
    = (SELECT count(*) - count(DISTINCT driver_id) FROM dimensional.fact_driver_zone)
FROM source.versions WHERE item_type = 'driver';

-- @ source.yaml
-- > its share of the city's signups and log-ons, {its two pressure signals} (the inputs of its local surge) and
--   {its two multipliers} (the surge's response).
SELECT count(*) FILTER (WHERE column_name LIKE '%pressure') = 2, count(*) FILTER (WHERE column_name LIKE '%multiplier') = 2
FROM duckdb_columns() WHERE database_name = 'source' AND table_name = 'zones';

-- @ base.yaml
-- > and {its two pressure signals'} and {two multipliers'} last values.
SELECT count(*) FILTER (WHERE column_name LIKE '%pressure') = 2, count(*) FILTER (WHERE column_name LIKE '%multiplier') = 2
FROM duckdb_columns() WHERE database_name = 'base' AND table_name = 'zones';

-- @ source.yaml
-- > The zone's number ({} Downtown, {} Midtown, {} Riverside).
SELECT max(zone_id) FILTER (WHERE name = 'Downtown'), max(zone_id) FILTER (WHERE name = 'Midtown'),
  max(zone_id) FILTER (WHERE name = 'Riverside')
FROM source.zones;

-- @ source.yaml
-- > Surge's factor on the zone's rider signups ({} none, {below 1.0 damped}). {Its changes in versions are the
--   response series}.
SELECT max(rider_signup_multiplier), min(rider_signup_multiplier) < 1,
  (SELECT count(*) FROM source.versions WHERE item_type = 'zone' AND json_exists(changes, '$.rider_signup_multiplier')) = count(*)
FROM dimensional.fact_zone_rider_signup_multiplier;

-- @ source.yaml
-- > Surge's factor on the zone's driver log-ons ({} none, {above 1.0 lifted}).
SELECT min(driver_logon_multiplier), max(driver_logon_multiplier) > 1 FROM dimensional.fact_zone_driver_logon_multiplier;

-- @ source.yaml
-- > {The zone's riders still waiting for a driver}, as a factor ({} with none, {} more for each, {} at most).
--   {Its changes in versions are the demand series}.
SELECT bool_and(demand = least(1 + 0.5 * riders, 3)), max(demand) FILTER (WHERE riders = 0),
  max(demand) FILTER (WHERE riders = 1) - max(demand) FILTER (WHERE riders = 0), max(demand),
  (SELECT count(*) FROM source.versions WHERE item_type = 'zone' AND json_exists(changes, '$.demand_pressure'))
    = (SELECT count(*) FROM dimensional.fact_zone_demand_pressure)
FROM on_the_hour;

-- @ source.yaml
-- > {The zone's available drivers, on the same scale}. {Read against demand_pressure for where waiting riders
--   outnumber free drivers}; {a zone with no available driver surges even when nobody waits and both read
--   1.0}, so {the multipliers show every surge}.
SELECT bool_and(supply = least(1 + 0.5 * drivers, 3)),
  bool_and((demand > supply) = (riders > drivers)),
  bool_and(driver_logon_multiplier > 1 AND demand = 1 AND supply = 1) FILTER (WHERE drivers = 0 AND riders = 0),
  bool_and((driver_logon_multiplier > 1) = (drivers = 0))
FROM on_the_hour;

-- @ base.yaml
-- > (idle, the request over, for all but {} riders at the end of the data).
SELECT count(*) FROM base.riders WHERE dispatch_state <> 'idle';

-- @ base.yaml
-- > The app's stage, or {how the last request ended}.
SELECT bool_and(status IN ('completed', 'declined', 'abandoned', 'no_show')) FILTER (WHERE dispatch_state = 'idle')
FROM base.riders;

-- The share of completed rides that lift a rider still below gold, by class.
-- @ base.yaml
-- > The rider's behaviour class: {how fast it earns loyalty}.
SELECT max(lifted) FILTER (WHERE propensity = 'heavy') > 2 * max(lifted) FILTER (WHERE propensity = 'regular')
  AND max(lifted) FILTER (WHERE propensity = 'regular') > 2 * max(lifted) FILTER (WHERE propensity = 'occasional')
FROM (
  SELECT propensity, avg((next_band <> band)::INT) AS lifted FROM band_moves JOIN base.riders USING (rider_id)
  WHERE came_from = 'completed' AND band <> 'gold' GROUP BY 1
);

-- @ base.yaml
-- > {The generator's input; no app records it}.
SELECT count(*) = 0 FROM duckdb_columns() WHERE database_name IN ('source', 'dimensional')
  AND column_name IN ('propensity', 'strategy', 'dest_weight');

-- @ base.yaml
-- > {The zone's weight in drawing where a trip ends}.
SELECT max(abs(dest_weight - share)) < 0.03 FROM base.zones JOIN (
  SELECT dropoff_zone_id AS zone_id, count(*) / sum(count(*)) OVER () AS share FROM base.riders GROUP BY 1
) USING (zone_id);

-- @ base.yaml
-- > {Integer key of this rider; every rider_key joins it}.
SELECT count(*) = 6374 FROM base.matches JOIN base.riders r USING (rider_key) WHERE matches.rider_id = r.rider_id;

-- @ base.yaml
-- > {Integer key of this driver; every driver_key joins it}.
SELECT count(*) = 6374 FROM base.matches JOIN base.drivers d USING (driver_key) WHERE matches.driver_id = d.driver_id;

-- @ base.yaml
-- > {Integer key of this zone; every zone_key joins it}.
SELECT (SELECT count(*) = 2454 FROM base.riders r JOIN base.zones z ON z.zone_key = r.pickup_zone_key
    AND z.zone_id = r.pickup_zone_id JOIN base.zones d ON d.zone_key = r.dropoff_zone_key)
  AND (SELECT count(*) = 2040 FROM base.drivers r JOIN base.zones z ON z.zone_key = r.base_zone_key
    AND z.zone_id = r.base_zone_id JOIN base.zones c ON c.zone_key = r.current_zone_key);

-- @ base.yaml
-- > How many times the driver journey started ({}).
SELECT max(run) FROM base.drivers HAVING min(run) = max(run);

-- @ base.yaml
-- > Surge's last factor on the zone's rider signups ({} none).
SELECT max(rider_signup_multiplier) FROM dimensional.fact_zone_rider_signup_multiplier;

-- @ base.yaml
-- > Surge's last factor on the zone's driver log-ons ({} none).
SELECT min(driver_logon_multiplier) FROM dimensional.fact_zone_driver_logon_multiplier;

-- @ base.yaml
-- > The demand signal's last value ({} is neutral).
SELECT max(demand) FROM on_the_hour WHERE riders = 0;

-- @ base.yaml
-- > The supply signal's last value ({} is neutral).
SELECT max(supply) FROM on_the_hour WHERE drivers = 0;

-- @ base.yaml
-- > ({rider on every row}).
SELECT bool_and(rider_kind = 'rider') FROM base.matches;

-- @ base.yaml
-- > ({driver on every row}).
SELECT bool_and(driver_kind = 'driver') FROM base.matches;

-- @ base.yaml
-- > ({ride_match on every row}).
SELECT bool_and(match_type = 'ride_match') FROM base.matches;

-- ---- no claim about the data ------------------------------------------------------------

-- @ README.md
-- no query: what the repository holds, or the names of tables and headings
-- > Six configs read the same data
-- > and answer with two multipliers on their own signups and log-ons
-- > as two pressure signals
-- > the two state histories
-- > the two surge signals
-- > the surge's two multipliers
-- > double-recorded matches
-- > Double-recorded matches.
-- > Lesson one: how long do riders wait
-- > Lesson two: surge, from the two pressures
-- > Lesson three: who rides again?

-- @ README.md
-- no query: a setting of corrupt.yaml; the printed results show what it did
-- > weighted four times one in silver or gold
