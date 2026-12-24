-- What retail's pages say, each sentence with the query that says it.
-- Read by tools/qa/page_numbers.py, whose docstring gives the form.

-- One row per visit, ordinary or for the Black Friday deals.
CREATE VIEW visits AS
SELECT session_key, visit_type,
  any_value(customer_id) AS customer_id,
  min(occurred_at) AS started_at,
  count(*) FILTER (WHERE action_type = 'product_view') AS product_views,
  count(*) FILTER (WHERE action_type = 'add_to_cart') AS cart_adds,
  count(*) FILTER (WHERE action_type = 'purchase') AS purchase_rows,
  bool_or(action_type = 'begin_checkout') AS checked_out,
  bool_or(action_type = 'purchase') AS bought
FROM dimensional.fact_customer_action GROUP BY session_key, visit_type;

CREATE VIEW channels AS
SELECT acquisition_source AS channel,
  avg((product_views > 0)::INT) FILTER (WHERE visit_type = 'shopping_session') AS viewed,
  avg(product_views) FILTER (WHERE visit_type = 'shopping_session') AS views_per_visit,
  avg((cart_adds > 0)::INT) FILTER (WHERE visit_type = 'shopping_session') AS carted,
  avg(bought::INT) FILTER (WHERE visit_type = 'shopping_session') AS bought,
  avg(bought::INT) AS bought_with_deals
FROM visits JOIN dimensional.dim_customer USING (customer_id) GROUP BY 1;

-- The degraded versions, those less than a week apart in one incident.
CREATE VIEW degraded AS
SELECT *, count(*) FILTER (WHERE opens) OVER (ORDER BY valid_from) AS incident
FROM (
  SELECT *, coalesce(valid_from - lag(valid_to) OVER (ORDER BY valid_from)
    > INTERVAL 7 DAY, true) AS opens
  FROM dimensional.dim_storefront WHERE status = 'degraded'
);

CREATE VIEW incidents AS
SELECT incident, count(*) AS degraded_versions, min(valid_from) AS began,
  max(valid_to) AS ended
FROM degraded GROUP BY 1;

CREATE VIEW checkouts AS
SELECT status, session_key IN (SELECT session_key FROM visits WHERE bought) AS bought
FROM dimensional.fact_customer_action
JOIN dimensional.dim_storefront
  ON occurred_at >= valid_from AND (occurred_at < valid_to OR valid_to IS NULL)
WHERE action_type = 'begin_checkout';

CREATE VIEW black_fridays AS
SELECT valid_from::DATE AS day FROM dimensional.dim_storefront WHERE is_deal_day;

CREATE VIEW defects AS
SELECT defect ->> 'rule' AS rule, defect ->> 'class' AS class,
  defect -> 'impact' AS impact,
  defect ->> '$.location.table' AS table_name,
  defect -> '$.location.row' AS hit_row,
  -- keys: fork_path, record_id on a record; fork_path, kind, record_id, property, sim_time
  -- on a history event
  defect ->> '$.location.row.keys[1][1]' AS record_id,
  defect ->> '$.location.row.keys[3][1]' AS property,
  (defect ->> '$.location.row.keys[4][1]')::BIGINT AS sim_time
FROM corrupt.defects;

-- Customers with what the corrupted copy blanks on each.
CREATE VIEW blanked AS
SELECT c.record_id, prop__segment AS segment,
  EXISTS (FROM defects d WHERE d.record_id = c.record_id
    AND rule = 'mnar_missing_phone_budget_segment') AS no_phone,
  EXISTS (FROM defects d WHERE d.record_id = c.record_id
    AND rule = 'missing_street_address') AS no_address
FROM bundle.records__customer c;

-- dim_storefront as an export of the corrupted copy builds it: the host's history less the
-- lost events, one version per change.
CREATE VIEW storefront_after_outage AS
WITH kept AS (
  SELECT sim_time, property, value FROM bundle.history h
  WHERE kind = 'infrastructure' AND property IN ('status', 'error_rate', 'deal_day')
    AND NOT EXISTS (FROM defects d WHERE d.rule = 'storefront_monitoring_outage'
      AND d.property = h.property AND d.sim_time = h.sim_time)
), instants AS (
  SELECT sim_time,
    any_value(value) FILTER (WHERE property = 'status') AS status,
    any_value(value) FILTER (WHERE property = 'error_rate') AS error_rate,
    any_value(value) FILTER (WHERE property = 'deal_day') AS deal_day
  FROM kept GROUP BY 1
), filled AS (
  SELECT sim_time,
    last_value(status IGNORE NULLS) OVER o AS status,
    last_value(error_rate IGNORE NULLS) OVER o AS error_rate,
    last_value(deal_day IGNORE NULLS) OVER o AS deal_day
  FROM instants WINDOW o AS (ORDER BY sim_time)
), changed AS (
  SELECT * FROM filled
  QUALIFY row(status, error_rate, deal_day) IS DISTINCT FROM
    lag(row(status, error_rate, deal_day)) OVER (ORDER BY sim_time)
)
SELECT replace(status, '"', '') AS status,
  TIMESTAMP '2022-03-01' + to_microseconds(sim_time // 1000) AS valid_from,
  lead(TIMESTAMP '2022-03-01' + to_microseconds(sim_time // 1000)) OVER (ORDER BY sim_time)
    AS valid_to
FROM changed;

-- ---- the shop, its size and its span ----------------------------------------

-- @ README-overview.md
-- > from {March 2022} to {the end of 2024}: its customers, its products
SELECT date_trunc('month', min(occurred_at)) = DATE '2022-03-01',
  max(occurred_at)::DATE = DATE '2024-12-31'
FROM source.customer_actions;

-- The data ends at the midnight after the last action.
-- @ README.md
-- > sells consumer electronics online from {} to {}. {} customers arrive over the {} years and
--   make {} ordinary visits
SELECT
  (SELECT min(valid_from)::DATE FROM dimensional.dim_storefront),
  (SELECT (max(occurred_at) + INTERVAL 1 HOUR)::DATE FROM source.customer_actions),
  (SELECT count(*) FROM source.customers),
  (SELECT date_diff('day', min(occurred_at), max(occurred_at)) / 365.25
    FROM source.customer_actions),
  (SELECT count(*) FROM visits WHERE visit_type = 'shopping_session');

-- @ README.md
-- > TechMart's clickstream, {} years
SELECT date_diff('day', min(occurred_at), max(occurred_at)) / 365.25
FROM source.customer_actions;

-- @ README.md
-- > the emit's own anchor ({2022-03-01T00:00} UTC)
SELECT min(created_at) = TIMESTAMP '2022-03-01' FROM base.storefront_hosts;

-- @ README-overview.md
-- > There are {} customers and {} products, {some of them withdrawn along the way}.
SELECT (SELECT count(*) FROM source.customers), count(*),
  count(retired_at) BETWEEN 2 AND 0.2 * count(*)
FROM source.products;

-- Five deal visits begin on the day after.
-- @ README-overview.md
-- > The customers made {} ordinary visits, and {} of those ended in a purchase; {around the
--   three Black Fridays} they made {} deal visits, and {} of those ended in a purchase.
SELECT
  count(*) FILTER (WHERE visit_type = 'shopping_session'),
  count(*) FILTER (WHERE visit_type = 'shopping_session' AND bought),
  count(DISTINCT day) = 3
    AND bool_and(started_at < day + INTERVAL 2 DAY) FILTER (WHERE visit_type = 'deal_visit'),
  count(*) FILTER (WHERE visit_type = 'deal_visit'),
  count(*) FILTER (WHERE visit_type = 'deal_visit' AND bought)
FROM visits ASOF LEFT JOIN black_fridays ON started_at >= day;

-- @ README.md
-- > each visit funnels {from landing through product views, cart adds and comparisons to checkout
--   and purchase}, and {} of them end in an order.
SELECT
  (SELECT bool_and(first_action = 'visit' AND (NOT bought OR checkout < purchase)
      AND (checkout IS NULL OR last_browse < checkout)) FROM (
    SELECT arg_min(action_type, action_id) AS first_action,
      bool_or(action_type = 'purchase') AS bought,
      min(action_id) FILTER (WHERE action_type = 'begin_checkout') AS checkout,
      min(action_id) FILTER (WHERE action_type = 'purchase') AS purchase,
      max(action_id) FILTER (WHERE action_type IN
        ('product_view', 'add_to_cart', 'product_comparison')) AS last_browse
    FROM dimensional.fact_customer_action GROUP BY session_key)),
  (SELECT count(*) FROM visits WHERE visit_type = 'shopping_session' AND bought);

-- @ README-overview.md
-- > {A customer may visit once or come back many times}.
SELECT min(n) = 1 AND max(n) > 10
FROM (SELECT count(*) AS n FROM visits GROUP BY customer_id);

-- @ README-overview.md
-- > checking out and buying. {Most end before that}.
SELECT count(*) FILTER (WHERE NOT bought) > 0.9 * count(*) FROM visits;

-- A customer is signed up a day after the first visit, so those who came on the last day are
-- still waiting.
-- @ README-overview.md
-- > {After a first visit every customer is put on a deals email list}, and {each Black Friday
--   some of those on it come back for the deals}
SELECT
  (SELECT bool_and(c.deals_list_count = 1 AND
      (c.deals_list_state <> 'signing_up' OR first_visit > TIMESTAMP '2024-12-31'))
    FROM base.customers c JOIN (
      SELECT customer_id, min(started_at) AS first_visit FROM visits GROUP BY 1
    ) USING (customer_id)),
  (SELECT count(*) = 3 AND min(n) > 100 FROM (
    SELECT day, count(*) AS n FROM visits JOIN black_fridays ON started_at::DATE = day
    WHERE visit_type = 'deal_visit' GROUP BY 1));

-- @ README.md
-- > {Every shopper joins a deals email list after a first visit}, and {each Black Friday some of
--   those on it come back for the deals}: {} deal visits, {} of them ending in an order.
SELECT
  (SELECT bool_and(c.deals_list_count = 1 AND
      (c.deals_list_state <> 'signing_up' OR first_visit > TIMESTAMP '2024-12-31'))
    FROM base.customers c JOIN (
      SELECT customer_id, min(started_at) AS first_visit FROM visits GROUP BY 1
    ) USING (customer_id)),
  (SELECT count(*) = 3 AND min(n) > 100 FROM (
    SELECT day, count(*) AS n FROM visits JOIN black_fridays ON started_at::DATE = day
    WHERE visit_type = 'deal_visit' GROUP BY 1)),
  (SELECT count(*) FROM visits WHERE visit_type = 'deal_visit'),
  (SELECT count(*) FROM visits WHERE visit_type = 'deal_visit' AND bought);

-- @ README-overview.md
-- > The shop runs on {a single web server}. {} times that server {struggles for days at a
--   stretch, going in and out of trouble}, and while it is in trouble {far fewer checkouts are
--   completed}.
SELECT
  (SELECT count(*) = 1 FROM source.storefront_hosts),
  (SELECT count(*) FROM incidents),
  (SELECT bool_and(ended - began > INTERVAL 4 DAY AND degraded_versions > 3) FROM incidents),
  (SELECT avg(bought::INT) FILTER (WHERE status = 'degraded')
    < 0.5 * avg(bought::INT) FILTER (WHERE status = 'healthy') FROM checkouts);

-- @ README.md
-- > {One storefront host} serves the shop, and {} incidents degrade it; while it is degraded,
--   {checkout completion collapses}.
SELECT
  (SELECT count(*) = 1 FROM source.storefront_hosts),
  (SELECT count(*) FROM incidents),
  (SELECT avg(bought::INT) FILTER (WHERE status = 'degraded')
    < 0.5 * avg(bought::INT) FILTER (WHERE status = 'healthy') FROM checkouts);

-- The three months with the lowest share are months of an incident, and each month of an
-- incident is below the share of the months without one.
-- @ README-overview.md
-- > {month by month: what share of them buy, and when does that share drop}?
WITH months AS (
  SELECT date_trunc('month', started_at) AS month, avg(bought::INT) AS share,
    count(*) AS reached, count(*) FILTER (WHERE bought) AS buying
  FROM visits WHERE checked_out AND visit_type = 'shopping_session' GROUP BY 1
), marked AS (
  SELECT *, month IN (SELECT date_trunc('month', began) FROM incidents) AS hit FROM months
)
SELECT
  (SELECT bool_and(hit) FROM (FROM marked ORDER BY share LIMIT 3))
  AND max(share) FILTER (WHERE hit)
    < sum(buying) FILTER (WHERE NOT hit) / sum(reached) FILTER (WHERE NOT hit)
FROM marked;

-- @ README-overview.md
-- > {One purchase can cover several products} and {is recorded once for each time a product was
--   put in the cart}
SELECT max(purchase_rows) > 2, bool_and(purchase_rows = cart_adds) FROM visits WHERE bought;

-- @ README-overview.md
-- > {on Black Friday they are most of the day's visits}.
SELECT count(*) = 3 AND min(share) > 0.5 FROM (
  SELECT avg((visit_type = 'deal_visit')::INT) AS share
  FROM visits JOIN black_fridays ON started_at::DATE = day GROUP BY day
);

-- ---- the configs table ------------------------------------------------------

-- @ README.md
-- > the answer key (`base.yaml`) {adds columns they leave out};
SELECT bool_and(n_base > n_source) FROM (
  SELECT table_name,
    count(*) FILTER (WHERE database_name = 'base') AS n_base,
    count(*) FILTER (WHERE database_name = 'source') AS n_source
  FROM duckdb_columns() WHERE database_name IN ('base', 'source') GROUP BY 1
  HAVING n_base > 0 AND n_source > 0
);

-- Each source column but `id` stands in base's table of the same name.
-- @ README.md
-- > The answer key: one table per kind, {every column of the same table in `source.yaml` and
--   more}, {the same ids} (
SELECT
  (SELECT count(*) = 0 FROM duckdb_columns() s
    WHERE database_name = 'source' AND column_name <> 'id'
      AND table_name IN ('customers', 'products', 'storefront_hosts', 'customer_actions')
      AND NOT EXISTS (FROM duckdb_columns() b WHERE b.database_name = 'base'
        AND b.table_name = s.table_name AND b.column_name = s.column_name)),
  (SELECT count(*) = 0 FROM (
    (SELECT id FROM source.customers UNION ALL SELECT id FROM source.products
      UNION ALL SELECT id FROM source.storefront_hosts
      UNION ALL SELECT id::VARCHAR FROM source.customer_actions)
    EXCEPT ALL
    (SELECT customer_id FROM base.customers UNION ALL SELECT product_id FROM base.products
      UNION ALL SELECT storefront_host_id FROM base.storefront_hosts
      UNION ALL SELECT action_id::VARCHAR FROM base.customer_actions)));

-- @ README.md
-- > `customer_action_products` ({which product each action touched})
SELECT count(*) = 0 FROM source.customer_actions a
WHERE action_type NOT IN ('visit', 'begin_checkout')
  AND id NOT IN (SELECT action_id FROM source.customer_action_products);

-- @ README.md
-- > A clickstream as it arrives, {one event per action}
SELECT count(*) = count(DISTINCT key ->> 'action_id')
  AND count(*) = (SELECT count(*) FROM source.customer_actions)
FROM stream."retail.customer_action";

-- @ README.md
-- > base's `engine__pairing` is {the one table any config writes empty} (
SELECT count(*) = 1 AND bool_and(database_name = 'base' AND table_name = 'engine__pairing')
FROM duckdb_tables()
WHERE database_name IN ('base', 'source', 'dimensional') AND estimated_size = 0;

-- VIP visits rise by half or more on the month before; everyone else's do not rise.
-- @ README.md
-- > {the October 2024 VIP push}, Black Friday and its deal visits
SELECT count(*) FILTER (WHERE vip AND october) >= 1.5 * count(*) FILTER (WHERE vip AND NOT october)
  AND count(*) FILTER (WHERE NOT vip AND october) <= count(*) FILTER (WHERE NOT vip AND NOT october)
FROM (
  SELECT loyalty_tier = 'vip' AS vip, month(started_at) = 10 AS october
  FROM visits JOIN dimensional.dim_customer USING (customer_id)
  WHERE started_at >= DATE '2024-09-01' AND started_at < DATE '2024-11-01'
);

-- ---- lesson 1: the funnel ---------------------------------------------------

-- @ README.md
-- > Social shoppers {deep-link past the product pages} and {cart eagerly} ({}% of their visits
--   cart something, against {}% of organic visits), and {they convert best}. {Organic shoppers
--   browse first} and {are choosier}.
SELECT
  max(viewed) FILTER (WHERE channel = 'social') < 0.5 * min(viewed) FILTER (WHERE channel <> 'social'),
  arg_max(channel, carted) = 'social',
  100 * max(carted) FILTER (WHERE channel = 'social'),
  100 * max(carted) FILTER (WHERE channel = 'organic'),
  arg_max(channel, bought) = 'social',
  arg_max(channel, viewed) = 'organic' AND arg_max(channel, views_per_visit) = 'organic',
  arg_min(channel, carted) = 'organic'
FROM channels;

-- @ README.md
-- > Without the filter the {} deal visits join in: they buy {twice as often} ({} of {}, {}%,
--   against {}%), so {every channel's rate rises a little}
SELECT
  count(*) FILTER (WHERE visit_type = 'deal_visit'),
  avg(bought::INT) FILTER (WHERE visit_type = 'deal_visit')
    / avg(bought::INT) FILTER (WHERE visit_type = 'shopping_session') BETWEEN 1.9 AND 2.1,
  count(*) FILTER (WHERE visit_type = 'deal_visit' AND bought),
  count(*) FILTER (WHERE visit_type = 'deal_visit'),
  100 * avg(bought::INT) FILTER (WHERE visit_type = 'deal_visit'),
  100 * avg(bought::INT) FILTER (WHERE visit_type = 'shopping_session'),
  (SELECT min(bought_with_deals - bought) > 0 AND max(bought_with_deals - bought) < 0.005
    FROM channels)
FROM visits;

-- ---- lesson 2: checkout during an incident ----------------------------------

-- @ README.md
-- > ({NULL on the version open at the end of the data}). The {} degraded versions fall into {}
--   incidents: {during each, the host goes in and out of trouble}.
SELECT
  (SELECT count(*) = 1 AND bool_and(valid_from = (SELECT max(valid_from) FROM dimensional.dim_storefront))
    FROM dimensional.dim_storefront WHERE valid_to IS NULL),
  sum(degraded_versions), count(*), min(degraded_versions) > 3
FROM incidents;

-- @ README.md
-- > {No deal visit falls in an incident}, so both kinds of visit are counted here.
SELECT count(*) = 0 FROM dimensional.fact_customer_action JOIN incidents
  ON occurred_at BETWEEN began AND ended
WHERE visit_type = 'deal_visit';

-- @ README.md
-- > `dim_storefront.is_deal_day`, {true from midnight to midnight on each Black Friday}: {} of its
--   {} versions are the deals starting and stopping, not the host's health.
-- Black Friday is the day after the fourth Thursday of November.
SELECT
  (SELECT list(valid_from ORDER BY valid_from) = ['2022-11-25', '2023-11-24', '2024-11-29']::TIMESTAMP[]
      AND bool_and(valid_to = valid_from + INTERVAL 1 DAY AND dayname(valid_from) = 'Friday'
        AND day(valid_from) BETWEEN 23 AND 29)
    FROM dimensional.dim_storefront WHERE is_deal_day),
  count(*) FILTER (WHERE is_deal_day <> was), count(*)
FROM (SELECT is_deal_day, lag(is_deal_day) OVER (ORDER BY valid_from) AS was
  FROM dimensional.dim_storefront);

-- @ README.md
-- > In the shop database {the same timeline is the `versions` rows whose `item_type` is
--   `storefront_host`}; {`storefront_hosts.status` is only the health at the end of the data}.
SELECT
  (SELECT list(occurred_at ORDER BY occurred_at) FROM source.versions
    WHERE item_type = 'storefront_host')
    = (SELECT list(valid_from ORDER BY valid_from) FROM dimensional.dim_storefront),
  (SELECT status FROM source.storefront_hosts)
    = (SELECT status FROM dimensional.dim_storefront WHERE valid_to IS NULL);

-- ---- the corrupted extract --------------------------------------------------

-- @ README.md
-- > lists {} defects, {each with the record it hit and the checks it breaks}, in {} families.
SELECT count(*), bool_and(hit_row IS NOT NULL AND json_array_length(impact) > 0),
  count(DISTINCT class)
FROM defects;

-- @ README.md
-- > {} phones are blank, drawn with a budget-segment shopper {weighted four times any other}, so
--   {}% of budget shoppers have no phone against {}% of the rest; {} street addresses are blank,
--   {uniformly}.
SELECT
  count(*) FILTER (WHERE no_phone),
  avg(no_phone::INT) FILTER (WHERE segment = 'budget')
    / avg(no_phone::INT) FILTER (WHERE segment <> 'budget') BETWEEN 3 AND 5,
  100 * avg(no_phone::INT) FILTER (WHERE segment = 'budget'),
  100 * avg(no_phone::INT) FILTER (WHERE segment <> 'budget'),
  count(*) FILTER (WHERE no_address),
  avg(no_address::INT) FILTER (WHERE segment = 'budget')
    / avg(no_address::INT) FILTER (WHERE segment <> 'budget') BETWEEN 0.7 AND 1.4
FROM blanked;

-- The defects are in the records; the history base reads still holds what each customer had.
-- @ README.md
-- > {The answer key exported from the corrupted copy shows neither}: base carries each
--   history-tracked column's latest history value, and {the phone and address were recorded there
--   when the customer arrived}.
SELECT
  (SELECT bool_and(table_name = 'records__customer') FROM defects WHERE class = 'missing_value')
    AND (SELECT count(*) = 0 FROM defects WHERE table_name = 'history'
      AND property IN ('phone', 'street_address')),
  (SELECT count(*) = 2 * (SELECT count(*) FROM bundle.records__customer)
      AND bool_and(h.sim_time = c.created_sim_time)
    FROM bundle.history h JOIN bundle.records__customer c USING (record_id)
    WHERE h.kind = 'customer' AND h.property IN ('phone', 'street_address'));

-- @ README.md
-- > Double-fired actions: {} actions are {written twice}, so each shows as {} rows with the same
--   action id.
SELECT count(DISTINCT record_id),
  count(*) = count(DISTINCT record_id) AND bool_and(table_name = 'records__engine__decision'),
  1 + count(*) / count(DISTINCT record_id)
FROM defects WHERE class = 'duplicate_row';

-- The lost events start with the incident, are all the host's health events up to the last of
-- them, and fit in two days.
-- @ README.md
-- > A monitoring outage: {two days at the onset of the May 2024 incident}, {} health events lost
--   from history.
SELECT
  max(sim_time) - min(sim_time) <= 2 * 86400000000000
    AND count(*) = (SELECT count(*) FROM bundle.history h WHERE kind = 'infrastructure'
      AND h.sim_time BETWEEN (SELECT min(sim_time) FROM defects WHERE class = 'dropped_event')
        AND (SELECT max(sim_time) FROM defects WHERE class = 'dropped_event'))
    AND (SELECT date_trunc('month', began) = DATE '2024-05-01' FROM incidents
      ORDER BY abs(epoch(began - (TIMESTAMP '2022-03-01' + to_microseconds(min(sim_time) // 1000)))) LIMIT 1),
  count(*)
FROM defects WHERE class = 'dropped_event';

-- @ README.md
-- > `dim_storefront` drops from {} versions to {}, the incident starts on {} at {} instead of {}
--   at {}, and
SELECT
  (SELECT count(*) FROM dimensional.dim_storefront),
  (SELECT count(*) FROM storefront_after_outage),
  strftime(lost.began, '%Y-%m-%d'), strftime(lost.began, '%H:%M'),
  strftime(clean.began, '%Y-%m-%d'), strftime(clean.began, '%H:%M')
FROM
  (SELECT min(valid_from) AS began FROM storefront_after_outage
    WHERE status = 'degraded' AND valid_from >= DATE '2024-05-01') lost,
  (SELECT began FROM incidents WHERE date_trunc('month', began) = DATE '2024-05-01') clean;

-- @ README.md
-- > degraded checkouts fall from {} to {}:
SELECT
  (SELECT count(*) FROM checkouts WHERE status = 'degraded'),
  (SELECT count(*) FROM dimensional.fact_customer_action JOIN storefront_after_outage
    ON occurred_at >= valid_from AND (occurred_at < valid_to OR valid_to IS NULL)
    WHERE action_type = 'begin_checkout' AND status = 'degraded');

-- ---- traps ------------------------------------------------------------------

-- @ README.md
-- > {A purchase row is one product line, not one order}: count distinct
--   `fact_customer_action.session_key` for orders ({}, deal visits included), rows for lines ({}).
SELECT count(product_id) = count(*) AND count(*) > count(DISTINCT session_key),
  count(DISTINCT session_key), count(*)
FROM dimensional.fact_customer_action WHERE action_type = 'purchase';

-- @ README.md
-- > on {2024-11-29} the warehouse holds {} visits against {} to {} on each of the {} days before
--   it, but {} of them are deal visits and ordinary traffic that day is {}.
WITH days AS (
  SELECT started_at::DATE AS day, count(*) AS n,
    count(*) FILTER (WHERE visit_type = 'deal_visit') AS deal
  FROM visits WHERE started_at::DATE BETWEEN DATE '2024-11-24' AND DATE '2024-11-29' GROUP BY 1
)
SELECT max(day) IN (FROM black_fridays), max(n) FILTER (WHERE day = DATE '2024-11-29'),
  min(n) FILTER (WHERE day < DATE '2024-11-29'), max(n) FILTER (WHERE day < DATE '2024-11-29'),
  count(*) FILTER (WHERE day < DATE '2024-11-29'),
  max(deal), max(n - deal) FILTER (WHERE day = DATE '2024-11-29')
FROM days;

-- @ README.md
-- > Of the ordinary visits that reach the checkout, the share that buys is lowest in {} {incident
--   months}, but {the fourth lowest}, {June 2023} ({} of {} checkouts, {}%), {has no incident}, and
--   {October 2022, which has one}, does not stand out: {}%, against {}% {the month before}. A month
--   holds few checkouts, and only {} of October's {} came while the host was degraded.
WITH months AS (
  SELECT date_trunc('month', started_at)::DATE AS month, count(*) AS reached,
    count(*) FILTER (WHERE bought) AS buying, 100 * avg(bought::INT) AS share,
    rank() OVER (ORDER BY avg(bought::INT)) AS place,
    month IN (SELECT date_trunc('month', began) FROM incidents) AS hit
  FROM visits WHERE checked_out AND visit_type = 'shopping_session' GROUP BY 1
), june AS (FROM months WHERE month = DATE '2023-06-01'),
october AS (FROM months WHERE month = DATE '2022-10-01'),
september AS (FROM months WHERE month = DATE '2022-09-01')
SELECT (SELECT min(place) - 1 FROM months WHERE NOT hit),
  (SELECT bool_and(hit) FROM months WHERE place <= 3),
  june.place = 4, june.place = (SELECT min(place) FROM months WHERE NOT hit),
  june.buying, june.reached, june.share, NOT june.hit, october.hit,
  october.share, september.share, NOT september.hit,
  (SELECT count(*) FROM dimensional.fact_customer_action JOIN dimensional.dim_storefront
      ON occurred_at >= valid_from AND occurred_at < valid_to
    WHERE action_type = 'begin_checkout' AND status = 'degraded'
      AND date_trunc('month', occurred_at) = october.month),
  october.reached
FROM june, october, september;

-- @ README.md
-- > counts a customer's visits of one `visit_type`: a first deal visit is {} again. {Count a
--   customer's visits as distinct `session_key`, not the largest `session_number`}.
SELECT
  (SELECT max(first_number) FROM (SELECT min(session_number) AS first_number
    FROM dimensional.fact_customer_action WHERE visit_type = 'deal_visit' GROUP BY customer_id)),
  count(*) FILTER (WHERE of_both AND largest < counted) = count(*) FILTER (WHERE of_both)
    AND bool_and(largest = counted) FILTER (WHERE NOT of_both)
FROM (
  SELECT count(DISTINCT visit_type) = 2 AS of_both, max(session_number) AS largest,
    count(DISTINCT session_key) AS counted
  FROM dimensional.fact_customer_action GROUP BY customer_id
);

-- @ README.md
-- > `fact_customer_action.product_id` is {NULL on a comparison}: its {} products are in
--   `fact_product_comparison`, {one row per side}.
SELECT
  (SELECT count(product_id) = 0 FROM dimensional.fact_customer_action
    WHERE action_type = 'product_comparison'),
  (SELECT count(*) / count(DISTINCT action_id) FROM dimensional.fact_product_comparison),
  (SELECT count(*) = count(DISTINCT (action_id, position))
      AND count(DISTINCT action_id) = (SELECT count(*) FROM dimensional.fact_customer_action
        WHERE action_type = 'product_comparison')
    FROM dimensional.fact_product_comparison);

-- @ README.md
-- > `dim_storefront` has {} rows for {one host}
SELECT count(*), count(DISTINCT storefront_id) = 1 FROM dimensional.dim_storefront;

-- @ README.md
-- > `dim_customer.purchase_session_count` is {the count at the end of the data, not at the time of
--   an action}.
SELECT bool_and(purchase_session_count = coalesce(n, 0))
FROM dimensional.dim_customer LEFT JOIN (
  SELECT customer_id, count(*) AS n FROM visits WHERE bought GROUP BY 1
) USING (customer_id);

-- @ README.md
-- > `retail.customer_action` {names its customer in `customer_id` and carries its `visit_type`}
SELECT bool_and(c.id IS NOT NULL AND json_exists(after, '$.visit_type'))
FROM stream."retail.customer_action" LEFT JOIN source.customers c ON c.id = (after ->> 'customer_id');

-- @ README.md
-- > and {a `retail.customer` update is a `purchase_session_count` increment, nothing else}.
SELECT bool_and((after ->> 'purchase_session_count')::INT = before_count + 1 AND rest = before_rest)
FROM (
  SELECT op ->> '$' AS op, after,
    json_merge_patch(after, '{"purchase_session_count": null}')::VARCHAR AS rest,
    lag((after ->> 'purchase_session_count')::INT) OVER o AS before_count,
    lag(json_merge_patch(after, '{"purchase_session_count": null}')::VARCHAR) OVER o AS before_rest
  FROM stream."retail.customer" WINDOW o AS (PARTITION BY key ->> 'customer_id' ORDER BY seq::BIGINT)
) WHERE op = 'u';

-- ---- what the configs say of tables and columns -----------------------------

-- @ dimensional.yaml
-- > counted at the end of the data ({}).
SELECT (max(occurred_at) + INTERVAL 1 HOUR)::DATE FROM source.customer_actions;

-- @ dimensional.yaml, source.yaml
-- > The channel the customer arrived through: {organic, paid_search, social or referral}.
SELECT list(DISTINCT acquisition_source ORDER BY acquisition_source)
  = ['organic', 'paid_search', 'referral', 'social']
FROM source.customers;

-- @ dimensional.yaml
-- > {regular or vip}.
SELECT list(DISTINCT loyalty_tier ORDER BY loyalty_tier) = ['regular', 'vip']
FROM dimensional.dim_customer;

-- @ base.yaml, source.yaml
-- > Loyalty tier, {regular or vip}.
SELECT list(DISTINCT loyalty_tier ORDER BY loyalty_tier) = ['regular', 'vip'] FROM base.customers;

-- @ dimensional.yaml
-- > Willingness-to-buy band: {budget, mainstream or premium}.
SELECT list(DISTINCT price_segment ORDER BY price_segment) = ['budget', 'mainstream', 'premium']
FROM dimensional.dim_customer;

-- @ base.yaml, source.yaml
-- > Willingness-to-buy band, {budget, mainstream or premium}.
SELECT list(DISTINCT price_segment ORDER BY price_segment) = ['budget', 'mainstream', 'premium']
FROM base.customers;

-- @ dimensional.yaml, source.yaml
-- > {The customer's age in years when they first arrived at the shop}.
SELECT bool_and(age_at_signup = date_part('year', age(created_at::DATE::TIMESTAMP, birth_date)))
FROM source.customers;

-- @ dimensional.yaml, base.yaml, source.yaml
-- > {When the customer first arrived at the shop}.
SELECT bool_and(created_at = first_visit) FROM source.customers JOIN (
  SELECT customer_id AS id, min(started_at) AS first_visit FROM visits GROUP BY 1
) USING (id);

-- @ dimensional.yaml, base.yaml, source.yaml
-- > {The weight with which shoppers view, compare, cart and buy the product}.
-- The more popular a product, the more often a day on sale brings each of the four.
SELECT count(*) = 4 AND min(r) > 0.7 FROM (
  SELECT action_type, corr(n / days_on_sale, popularity_weight) AS r
  FROM (
    SELECT a.action_type, p.id, p.popularity_weight, count(*) AS n,
      1 + date_diff('day', p.added_at, coalesce(p.retired_at, TIMESTAMP '2025-01-01')) AS days_on_sale
    FROM source.customer_action_products x JOIN source.customer_actions a ON a.id = x.action_id
    JOIN source.products p ON p.id = x.product_id GROUP BY ALL
  ) GROUP BY 1
);

-- @ dimensional.yaml, base.yaml, source.yaml
-- > When the product left the catalogue; {NULL on a product still sold at the end of the data}.
SELECT bool_and((p.retired_at IS NULL) = b.active)
  AND (SELECT count(*) = 0 FROM source.customer_action_products x
    JOIN source.customer_actions a ON a.id = x.action_id
    JOIN source.products q ON q.id = x.product_id WHERE a.occurred_at >= q.retired_at)
FROM source.products p JOIN base.products b ON b.product_id = p.id;

-- @ dimensional.yaml
-- > {One row per catalogue product, retired ones included}.
SELECT count(*) = count(DISTINCT product_id) AND count(retired_at) > 0 FROM dimensional.dim_product;

-- @ dimensional.yaml
-- > The degraded versions fall into {} incidents.
SELECT count(*) FROM incidents;

-- @ dimensional.yaml
-- > {healthy or degraded}.
SELECT list(DISTINCT status ORDER BY status) = ['degraded', 'healthy']
FROM dimensional.dim_storefront;

-- @ dimensional.yaml
-- > {True while the store runs its Black Friday deals (each Black Friday, from midnight to
--   midnight), false otherwise}.
SELECT count(*) FILTER (WHERE is_deal_day) = 3 AND count(is_deal_day) = count(*)
  AND bool_and(valid_to = valid_from + INTERVAL 1 DAY AND dayname(valid_from) = 'Friday'
    AND month(valid_from) = 11 AND day(valid_from) BETWEEN 23 AND 29) FILTER (WHERE is_deal_day)
FROM dimensional.dim_storefront;

-- @ dimensional.yaml
-- > One row per side-by-side comparison a customer made: {the product_comparison actions of
--   fact_customer_action, under the same action_id}.
SELECT count(*) = count(f.action_id) AND count(*) = count(c.action_id)
FROM dimensional.dim_product_comparison c
FULL JOIN (FROM dimensional.fact_customer_action WHERE action_type = 'product_comparison') f
  ON f.action_id = c.action_id AND f.occurred_at = c.compared_at;

-- @ dimensional.yaml
-- > The comparison action's number; {the same value as fact_customer_action.action_id}.
SELECT bool_and(f.occurred_at = c.compared_at AND f.action_type = 'product_comparison')
FROM dimensional.dim_product_comparison c
LEFT JOIN dimensional.fact_customer_action f USING (action_id);

-- @ dimensional.yaml, base.yaml, source.yaml
-- > {one row per customer action, from the visit through views, cart adds, comparisons and checkout
--   to each product line bought}.
SELECT count(*) = count(DISTINCT id) AND count(DISTINCT action_type) = 6 FROM source.customer_actions;

-- @ dimensional.yaml
-- > The action's number {in time order}, from {}; {the same number as customer_actions.id in the app
--   database}.
SELECT
  (SELECT bool_and(occurred_at >= before) FROM (SELECT occurred_at,
    lag(occurred_at, 1, occurred_at) OVER (ORDER BY action_id) AS before
    FROM dimensional.fact_customer_action)),
  min(f.action_id),
  count(*) = count(s.id) AND count(*) = count(f.action_id)
FROM dimensional.fact_customer_action f FULL JOIN source.customer_actions s
  ON s.id = f.action_id AND s.occurred_at = f.occurred_at AND s.customer_id = f.customer_id;

-- @ base.yaml, source.yaml
-- > The action's number {in time order}, from {};
SELECT bool_and(occurred_at >= before), min(id) FROM (
  SELECT id, occurred_at, lag(occurred_at, 1, occurred_at) OVER (ORDER BY id) AS before
  FROM source.customer_actions
);

-- @ dimensional.yaml, base.yaml, source.yaml
-- > The visit the action belongs to; {every action of one session carries the same key}.
-- A key has one opening visit action, one customer, one type and one number, and no visit of a
-- customer has two keys.
SELECT bool_and(openings = 1 AND customers = 1 AND numbers = 1)
  AND count(*) = (SELECT count(DISTINCT (customer_id, visit_type, session_number))
    FROM source.customer_actions)
FROM (
  SELECT count(*) FILTER (WHERE action_type = 'visit') AS openings,
    count(DISTINCT customer_id) AS customers,
    count(DISTINCT (visit_type, session_number)) AS numbers
  FROM source.customer_actions GROUP BY session_key
);

-- Five deal visits begin on the day after.
-- @ dimensional.yaml, base.yaml, source.yaml
-- > {shopping_session for an ordinary visit; deal_visit for a Black Friday visit by a shopper who
--   came back for the deals email}.
SELECT list(DISTINCT visit_type ORDER BY visit_type) = ['deal_visit', 'shopping_session']
  AND avg((started_at::DATE = day)::INT) FILTER (WHERE visit_type = 'deal_visit') > 0.99
  AND bool_and(started_at < day + INTERVAL 2 DAY) FILTER (WHERE visit_type = 'deal_visit')
  AND (SELECT count(*) = 0 FROM visits d WHERE visit_type = 'deal_visit' AND NOT EXISTS (
    FROM visits e WHERE e.customer_id = d.customer_id AND e.started_at < d.started_at))
FROM visits ASOF LEFT JOIN black_fridays ON started_at >= day;

-- @ dimensional.yaml, base.yaml, source.yaml
-- > The customer's count of visits of this visit_type at this action: {} on the first shopping
--   visit, and {} again on the first deal visit. {Count all of a customer's visits as distinct
--   session_key}.
WITH numbered AS (
  SELECT f.customer_id, f.visit_type, any_value(f.session_number) AS number,
    row_number() OVER (PARTITION BY f.customer_id, f.visit_type ORDER BY min(f.occurred_at)) AS place
  FROM dimensional.fact_customer_action f GROUP BY f.session_key, f.customer_id, f.visit_type
)
SELECT max(number) FILTER (WHERE place = 1 AND visit_type = 'shopping_session'),
  max(number) FILTER (WHERE place = 1 AND visit_type = 'deal_visit'),
  bool_and(number = place)
FROM numbered;

-- @ dimensional.yaml
-- > {visit, product_view, add_to_cart, product_comparison, begin_checkout or purchase}.
SELECT list(DISTINCT action_type ORDER BY action_type) = ['add_to_cart', 'begin_checkout',
  'product_comparison', 'product_view', 'purchase', 'visit']
FROM dimensional.fact_customer_action;

-- @ base.yaml, source.yaml
-- > {visit, product_view, add_to_cart, product_comparison, begin_checkout or purchase}.
SELECT list(DISTINCT action_type ORDER BY action_type) = ['add_to_cart', 'begin_checkout',
  'product_comparison', 'product_view', 'purchase', 'visit']
FROM base.customer_actions;

-- @ dimensional.yaml
-- > {NULL on a visit, a checkout and a comparison} (fact_product_comparison holds its {} products).
SELECT
  bool_and((product_id IS NULL)
    = (action_type IN ('visit', 'begin_checkout', 'product_comparison'))),
  (SELECT count(*) / count(DISTINCT action_id) FROM dimensional.fact_product_comparison)
FROM dimensional.fact_customer_action;

-- @ dimensional.yaml, base.yaml, source.yaml
-- > The action's details as JSON: {the funnel stage, quantity on add_to_cart, discount_pct on
--   purchase}.
SELECT bool_and(json_keys(details) = CASE action_type
  WHEN 'add_to_cart' THEN ['stage', 'quantity']
  WHEN 'purchase' THEN ['stage', 'discount_pct'] ELSE ['stage'] END)
FROM source.customer_actions;

-- @ dimensional.yaml
-- > One row per product in a side-by-side comparison: {} rows per product_comparison action.
SELECT max(n) FROM (
  SELECT count(p.action_id) AS n FROM dimensional.fact_customer_action f
  LEFT JOIN dimensional.fact_product_comparison p USING (action_id)
  WHERE f.action_type = 'product_comparison' GROUP BY f.action_id
) HAVING min(n) = max(n);

-- @ dimensional.yaml
-- > Which side of the comparison: {} or {}.
SELECT min(position), max(position) FROM dimensional.fact_product_comparison;

-- @ source.yaml
-- > {Each increment is a versions row}.
SELECT count(*) = (SELECT sum(purchase_session_count) FROM source.customers)
  AND bool_and(json_keys(changes) = ['purchase_session_count'])
FROM source.versions WHERE item_type = 'customer' AND event = 'update';

-- @ source.yaml
-- > {healthy or degraded at the end of the data}; its changes in versions fall into {} incidents.
SELECT (SELECT status IN ('healthy', 'degraded') FROM source.storefront_hosts),
  count(*) FILTER (WHERE status = 'degraded'
    AND (before IS NULL OR occurred_at - before > INTERVAL 7 DAY))
FROM (
  SELECT occurred_at, changes ->> '$.status[1]' AS status,
    lag(occurred_at) OVER (ORDER BY occurred_at) AS before
  FROM source.versions
  WHERE item_type = 'storefront_host' AND event = 'update' AND json_exists(changes, '$.status')
);

-- @ source.yaml
-- > Whether the Black Friday deals are running at the end of the data ({false}); {its changes in
--   versions mark each Black Friday, midnight to midnight}.
SELECT (SELECT NOT is_deal_day FROM source.storefront_hosts),
  list(occurred_at ORDER BY occurred_at) = ['2022-11-25', '2022-11-26', '2023-11-24', '2023-11-25',
    '2024-11-29', '2024-11-30']::TIMESTAMP[]
FROM source.versions
WHERE item_type = 'storefront_host' AND event = 'update' AND json_exists(changes, '$.is_deal_day');

-- @ source.yaml
-- > One product an action touched: {the product viewed, carted or bought, or one of the two
--   compared}.
SELECT bool_and(products = CASE action_type WHEN 'product_comparison' THEN 2
  WHEN 'visit' THEN 0 WHEN 'begin_checkout' THEN 0 ELSE 1 END)
FROM (
  SELECT a.action_type, count(p.product_id) AS products
  FROM source.customer_actions a LEFT JOIN source.customer_action_products p ON p.action_id = a.id
  GROUP BY a.id, a.action_type
);

-- @ source.yaml
-- > The product's place among the action's, from {}: {} and {} on a comparison, {} elsewhere.
SELECT min(position),
  min(position) FILTER (WHERE compared), max(position) FILTER (WHERE compared),
  max(position) FILTER (WHERE NOT compared)
FROM (
  SELECT position, action_type = 'product_comparison' AS compared
  FROM source.customer_action_products JOIN source.customer_actions a ON a.id = action_id
);

-- @ base.yaml
-- > Integer key of this customer; {every customer_key joins it}.
SELECT count(*) = count(c.customer_key) AND bool_and(c.customer_id = a.customer_id)
FROM base.customer_actions a LEFT JOIN base.customers c USING (customer_key);

-- @ base.yaml
-- > The last step of the customer's last shopping session: {browse_stop, consider_stop,
--   checkout_stop or session_complete}.
SELECT list(DISTINCT session_state ORDER BY session_state)
  = ['browse_stop', 'checkout_stop', 'consider_stop', 'session_complete']
FROM base.customers;

-- @ base.yaml
-- > {How many shopping sessions (ordinary visits) the customer started}; {deal visits are counted in
--   deal_visit_count}.
SELECT bool_and(session_count = ordinary), bool_and(deal_visit_count = deal)
FROM base.customers JOIN (
  SELECT customer_id, count(*) FILTER (WHERE visit_type = 'shopping_session') AS ordinary,
    count(*) FILTER (WHERE visit_type = 'deal_visit') AS deal
  FROM visits GROUP BY 1
) USING (customer_id);

-- @ base.yaml
-- > {signing_up (arrived on the last day), subscribed or dropped}.
SELECT list(DISTINCT deals_list_state ORDER BY deals_list_state)
    = ['dropped', 'signing_up', 'subscribed']
  AND bool_and((deals_list_state = 'signing_up') = (created_at >= TIMESTAMP '2024-12-31'))
FROM base.customers;

-- @ base.yaml
-- > {empty for a customer who never made one}.
SELECT bool_and((deal_visit_state IS NULL) = (deal_visit_count = 0)) FROM base.customers;

-- @ base.yaml
-- > {Sessions in which the customer bought, at the end of the data}.
SELECT bool_and(purchase_session_count = coalesce(n, 0)) FROM base.customers LEFT JOIN (
  SELECT customer_id, count(*) AS n FROM visits WHERE bought GROUP BY 1
) USING (customer_id);

-- @ base.yaml
-- > The health lifecycle's last state; {equal to status at every change}.
SELECT count(*) = count(s.sim_time) AND count(*) = count(h.sim_time) AND bool_and(s.value = h.value)
FROM (FROM bundle.history WHERE property = 'status' AND kind = 'infrastructure') s
FULL JOIN (FROM bundle.history WHERE property = 'state__storefront_health') h USING (sim_time);

-- @ base.yaml
-- > How many times the health lifecycle started ({}).
SELECT health_run FROM base.storefront_hosts;

-- @ base.yaml
-- > {healthy or degraded at the end of the data}.
SELECT bool_and(status IN ('healthy', 'degraded')) FROM base.storefront_hosts;

-- @ base.yaml
-- > Whether the Black Friday deals are running at the end of the data ({false}).
SELECT NOT is_deal_day FROM base.storefront_hosts;

-- @ base.yaml
-- > The kind of record that acted ({customer on every row}).
SELECT bool_and(subject_kind = 'customer') FROM base.customer_actions;

-- ---- no claim about the data ------------------------------------------------

-- @ README.md
-- no query: counts and names of what the repository holds, or how to run it
-- > Six configs read the same data.
-- > Every command reads one emit
-- > Each config's header records what it keeps, what it drops and why
-- > never writes over an earlier one: remove the files or tables the
-- > no `rebase:` is needed.
-- > and every export config reads it:
-- > `defects.json` names every defect
-- > double-fired actions, a storefront
-- > for each mode's semantics
-- > Lesson 1: funnel conversion by channel
-- > Lesson 2: checkout completion during an incident
-- > Lesson 2's

-- @ README.md
-- no query: the name of the family, not a count
-- > Double-fired actions:

-- @ README.md
-- no query: what to do, not what the data holds
-- > so a funnel counts distinct visits at each step.
-- > Join each checkout to the version open at its
-- > only names the visit: group by it, do not parse it.

-- @ README-overview.md
-- no query: what to do, or what the tables are about
-- > and what each customer did on the site.
-- > Count how many reach each step

-- @ base.yaml
-- no query: the export's title
-- > every record

-- @ source.yaml
-- no query: which columns join; the reference checks of the export hold it
-- > join target of every customer_id.
