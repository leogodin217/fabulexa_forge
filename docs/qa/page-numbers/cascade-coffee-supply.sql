-- What cascade-coffee-supply's pages say, each sentence with the query that says it.
-- Read by tools/qa/page_numbers.py, whose docstring gives the form.

-- One row for each key an update of the log changes, with its old and new value.
CREATE TEMP TABLE edits AS
SELECT item_type, item_id, occurred_at, key,
  json_extract_string(changes, '$."' || key || '"[0]') AS old,
  json_extract_string(changes, '$."' || key || '"[1]') AS new
FROM (SELECT *, unnest(json_keys(changes)) AS key FROM source.versions WHERE event = 'update');

-- When a customer adds a line to an order after placing it, and when picking first began.
CREATE VIEW grown AS
SELECT o.id, o.placed_at, e.last_added, e.first_goods, p.first_picked
FROM source.orders o
JOIN (SELECT item_id, max(occurred_at) AS last_added,
    arg_min(amount_before, occurred_at) AS first_goods
  FROM (SELECT item_id, occurred_at, (changes ->> '$.amount_cents[0]')::BIGINT AS amount_before
    FROM source.versions
    WHERE item_type = 'order' AND event = 'update' AND json_exists(changes, '$.line_count')
      AND (changes ->> '$.line_count[1]')::INT > (changes ->> '$.line_count[0]')::INT)
  GROUP BY item_id) e ON e.item_id = o.id
LEFT JOIN (SELECT order_id, min(began_at) AS first_picked FROM dimensional.fact_order_status
  WHERE status = 'picking' GROUP BY order_id) p ON p.order_id = o.id;

-- The minimum for free delivery on the day of each order.
CREATE VIEW order_minimum AS
SELECT o.*, p.free_delivery_minimum_cents AS minimum
FROM dimensional.dim_order o JOIN dimensional.dim_policy p
  ON p.name = 'Sales policy' AND p.valid_from <= o.placed_at
  AND (o.placed_at < p.valid_to OR p.valid_to IS NULL);

-- The periods in which nobody looked after a customer, with who did before.
CREATE VIEW nobody AS
SELECT w.*, a.status AS account_status, e.left_at AS rep_left_at
FROM (SELECT *, lag(employee_id) OVER (PARTITION BY account_id ORDER BY owned_from) AS before
  FROM dimensional.fact_account_owner) w
JOIN dimensional.dim_account a USING (account_id)
LEFT JOIN dimensional.dim_employee e ON e.employee_id = w.before
WHERE w.employee_id IS NULL;

-- The shifts of each seat somebody worked: its holder, unless they were missing with nobody in
-- their place.
CREATE VIEW worked AS
SELECT p.team, s.starts_at, s.ends_at
FROM dimensional.fact_shift s
JOIN dimensional.dim_shift_pattern p USING (shift_pattern_id)
JOIN dimensional.fact_roster_assignment r USING (shift_pattern_id)
WHERE s.starts_at >= r.assigned_at AND (r.status = 'active' OR s.starts_at < r.last_changed_at)
  AND NOT EXISTS (FROM dimensional.fact_shift_cover c
    WHERE c.absent_employee_id = r.employee_id AND c.shift_began_at = s.starts_at
      AND c.stand_in_employee_id IS NULL);

-- The visits of each job.
CREATE VIEW calls AS
SELECT work_order_id, count(*) AS visits, bool_or(outcome = 'done') AS mended,
  bool_or(outcome = 'beyond_repair') AS given_up
FROM dimensional.fact_visit GROUP BY work_order_id;

-- ---- The company and the size of it ------------------------------------------------------------

-- @ README.md, README-overlay.md, README-overview.md
-- > {about 600} cafés, roasters, bakeries, hotels and offices
SELECT count(*) BETWEEN 570 AND 630
  AND count(DISTINCT account_type) = 5
FROM dimensional.dim_account;

-- @ README.md
-- > in Oregon and the {south-west of Washington}
SELECT bool_and(state = 'OR' OR name = 'Vancouver') AND bool_or(state = 'WA')
FROM dimensional.dim_city;

-- @ README-overlay.md
-- > offices {across Oregon and southwest Washington}
SELECT bool_and(state = 'OR' OR name = 'Vancouver') AND bool_or(state = 'WA')
FROM dimensional.dim_city;

-- @ README-overview.md
-- > hotels and offices {in Oregon and southwest Washington}
SELECT bool_and(state = 'OR' OR name = 'Vancouver') AND bool_or(state = 'WA')
FROM dimensional.dim_city;

-- @ README-overlay.md
-- > has a staff of {sixty or so}
-- Counted at both ends of the data.
SELECT count(*) FILTER (WHERE hired_at < '2025-10-01') BETWEEN 57 AND 63
  AND count(*) FILTER (WHERE left_at IS NULL) BETWEEN 57 AND 63
FROM dimensional.dim_employee;

-- @ README-overlay.md
-- > This warehouse holds {} months of that, from {} to the end of {}
SELECT date_diff('month', min(placed_at), max(placed_at) + INTERVAL 1 DAY),
  min(placed_at)::DATE, year(max(placed_at))
FROM dimensional.dim_order
HAVING max(placed_at)::DATE = DATE '2026-12-31';

-- @ README-overview.md
-- > The copy holds {} months, from {} to the end of {}
SELECT date_diff('month', min(occurred_at), max(occurred_at) + INTERVAL 1 DAY),
  min(occurred_at)::DATE, year(max(occurred_at))
FROM source.versions
HAVING max(occurred_at)::DATE = DATE '2026-12-31';

-- @ README.md
-- > a wholesaler's whole company, {} months
SELECT date_diff('month', min(occurred_at), max(occurred_at) + INTERVAL 1 DAY)
FROM source.versions;

-- @ README-records.md
-- > as they stand at the end of {}
SELECT year(max(updated_at)) FROM base.orders
HAVING max(updated_at)::DATE = DATE '2026-12-31';

-- @ README.md
-- > From {} to the end of {} its {} departments share one set of customers, machines and staff:
--   {} orders, {} bills, {} support cases, {} technicians' jobs and {} shifts. In that time
--   {} people work there.
SELECT min(o.placed_at)::DATE, year(max(o.placed_at)),
  (SELECT count(DISTINCT department) FROM dimensional.dim_employee),
  count(*),
  (SELECT count(*) FROM dimensional.dim_invoice),
  (SELECT count(*) FROM dimensional.dim_support_case),
  (SELECT count(*) FROM dimensional.dim_work_order),
  (SELECT count(*) FROM dimensional.fact_shift),
  (SELECT count(*) FROM dimensional.dim_employee)
FROM dimensional.dim_order o;

-- @ README.md
-- > joins across {} departments
SELECT count(DISTINCT department) FROM dimensional.dim_employee;

-- @ README.md
-- > The warehouse, {} tables in five levels.
SELECT count(*) FROM duckdb_tables() WHERE database_name = 'dimensional';

-- @ README-overlay.md
-- > There are {} tables here, and nobody needs {} tables on the first day.
SELECT count(*), count(*) FROM duckdb_tables() WHERE database_name = 'dimensional';

-- @ README.md
-- > {} tables at their current state, {} tables of who had what in hand, and the `versions`
--   audit log
SELECT
  count(*) FILTER (WHERE table_name <> 'versions' AND NOT in_hand),
  count(*) FILTER (WHERE in_hand)
FROM (SELECT table_name, table_name IN ('case_assignments', 'job_assignments', 'order_picks',
    'order_packs') AS in_hand
  FROM duckdb_tables() WHERE database_name = 'source');

-- @ README.md
-- > The flat records: {} tables under the app database's names and ids
SELECT count(*) FROM duckdb_tables() WHERE database_name = 'base';

-- @ README.md
-- > {no export writes an empty table}
SELECT (SELECT min(estimated_size) FROM duckdb_tables()
  WHERE database_name IN ('dimensional', 'source', 'base')) > 0;

-- @ README-overlay.md
-- > {Every customer is in a city and every city in a territory}
SELECT (SELECT count(*) FROM dimensional.dim_account
    JOIN dimensional.dim_city c USING (city_id) JOIN dimensional.dim_territory t
      ON t.territory_id = c.territory_id)
  = (SELECT count(*) FROM dimensional.dim_account)
  AND (SELECT count(*) FROM dimensional.dim_city JOIN dimensional.dim_territory
    USING (territory_id)) = (SELECT count(*) FROM dimensional.dim_city);

-- @ README-overlay.md
-- > `dim_product_price`, `dim_account_terms` and `dim_policy` keep **versions**: {one row for
--   each stretch in which nothing changed}
-- Each version begins as the one before ends, and differs from it.
SELECT (SELECT bool_and(gone IS NULL OR (gone = valid_from AND old_price <> list_price_cents))
    FROM (SELECT *, lag(valid_to) OVER w AS gone, lag(list_price_cents) OVER w AS old_price
      FROM dimensional.dim_product_price WINDOW w AS (PARTITION BY product_id ORDER BY valid_from)))
  AND (SELECT bool_and(gone IS NULL OR (gone = valid_from
      AND (old_tier, old_limit) <> (tier, credit_limit_cents)))
    FROM (SELECT *, lag(valid_to) OVER w AS gone, lag(tier) OVER w AS old_tier,
        lag(credit_limit_cents) OVER w AS old_limit
      FROM dimensional.dim_account_terms WINDOW w AS (PARTITION BY account_id ORDER BY valid_from)))
  AND (SELECT count(*) FROM (SELECT DISTINCT * EXCLUDE (valid_from, valid_to)
      FROM dimensional.dim_policy)) = (SELECT count(*) FROM dimensional.dim_policy);

-- @ README-overlay.md
-- > An order goes through {ten steps or more}, {over weeks or months}.
-- The orders that got as far as paid: one in ten takes more than two months.
SELECT avg((steps >= 10)::INT) > 0.95,
  quantile_cont(days, 0.1) > 14 AND quantile_cont(days, 0.9) > 60
FROM (SELECT order_id, count(*) AS steps, epoch(max(s.began_at) - min(s.began_at)) / 86400 AS days
  FROM dimensional.fact_order_status s JOIN dimensional.dim_order o USING (order_id)
  WHERE o.status = 'paid' GROUP BY order_id);

-- @ README-overlay.md
-- > Here is one that went in {} boxes, {because part of it was out of stock}
SELECT count(*), (SELECT bool_or(back_ordered) AND bool_or(NOT back_ordered)
  FROM dimensional.fact_order_line WHERE order_id = 'SO-222767')
FROM dimensional.fact_shipment WHERE order_id = 'SO-222767';

-- @ README-overlay.md
-- > {The last status never ends}, so its hours are empty.
SELECT count(*) FILTER (WHERE ended_at IS NULL) = 1 AND arg_max(ended_at IS NULL, began_at)
FROM dimensional.fact_order_status WHERE order_id = 'SO-222767';

-- @ README-overlay.md
-- > A repair crosses {} departments, {support and field service}.
-- Who worked on the cases that led to a repair, and on the repairs.
WITH hands AS (
  SELECT DISTINCT e.department FROM (
    SELECT employee_id FROM dimensional.fact_case_event JOIN dimensional.dim_work_order w
      USING (case_id)
    UNION SELECT employee_id FROM dimensional.fact_job_assignment
      JOIN dimensional.dim_work_order USING (work_order_id) WHERE job_type = 'repair'
    UNION SELECT dispatcher_id FROM dimensional.dim_work_order WHERE job_type = 'repair'
  ) JOIN dimensional.dim_employee e USING (employee_id)
)
SELECT count(*), list_sort(list(department)) = ['Customer support', 'Field service'] FROM hands;

-- ---- Values that are emptied -------------------------------------------------------------------

-- @ README-traps.md
-- > {Most columns here fill up and stay filled}. {} facts of this company end, and the data says
--   so by emptying the value again. {A third is empty from the start, on an order placed while its
--   customer has no representative}
-- Emptied in the log: these two, and the vacancy a customer waits for, which this warehouse
-- does not carry.
SELECT
  (SELECT count(DISTINCT (item_type, key)) FILTER (WHERE old IS NOT NULL AND new IS NULL)
    < 0.1 * count(DISTINCT (item_type, key)) FROM edits),
  (SELECT count(DISTINCT (item_type, key)) FROM edits
    WHERE old IS NOT NULL AND new IS NULL AND key <> 'awaits_vacancy_id'),
  (SELECT count(*) = 0 FROM edits WHERE item_type = 'order' AND key = 'sales_rep_id')
    AND (SELECT count(*) > 0 AND bool_and(n.account_id IS NOT NULL) FROM dimensional.dim_order o
      LEFT JOIN nobody n ON n.account_id = o.account_id AND n.owned_from <= o.placed_at
        AND (n.owned_to IS NULL OR o.placed_at < n.owned_to)
      WHERE o.sales_rep_id IS NULL AND o.placed_at IS NOT NULL);

-- @ README-traps.md
-- > their customers {have nobody until a colleague takes them over}, usually {some two and a half
--   days}, {over a weekend}. {Once an account is closed, nobody looks after it any more}.
SELECT
  bool_and(before IS NOT NULL AND rep_left_at < owned_to) FILTER (WHERE owned_to IS NOT NULL),
  median(epoch(owned_to - owned_from)) / 86400 BETWEEN 2.25 AND 2.75
    AND avg((epoch(owned_to - owned_from) / 86400 BETWEEN 2 AND 3)::INT)
      FILTER (WHERE owned_to IS NOT NULL) > 0.5,
  avg((dayname(owned_from) = 'Friday' AND owned_to::DATE - owned_from::DATE >= 3)::INT)
    FILTER (WHERE owned_to IS NOT NULL) > 0.9,
  bool_and(account_status = 'account_closed') FILTER (WHERE owned_to IS NULL)
    AND (SELECT bool_and(sales_rep_id IS NULL) FROM dimensional.dim_account
      WHERE status = 'account_closed')
FROM nobody;

-- @ README-traps.md
-- > An order placed in those days {names nobody in `dim_order.sales_rep_id`}, {and stays that way}
SELECT
  bool_and((o.sales_rep_id IS NULL) = (w.employee_id IS NULL)),
  (SELECT count(*) = 0 FROM edits WHERE item_type = 'order' AND key = 'sales_rep_id')
FROM dimensional.dim_order o JOIN dimensional.fact_account_owner w
  ON w.account_id = o.account_id AND w.owned_from <= o.placed_at
  AND (o.placed_at < w.owned_to OR w.owned_to IS NULL);

-- @ README-traps.md
-- > `dim_order.hold_reason` says why an order is held, and {only while it is held}.
SELECT bool_and((hold_reason IS NOT NULL) = (status = 'on_credit_hold'))
FROM dimensional.dim_order;

-- @ README-traps.md
-- > In `fact_account_owner` such a period has a row of its own
SELECT count(*) > 100 FROM nobody;

-- @ README-traps.md
-- > pass over the empty period and {give a representative to customers who have none}
SELECT count(*) > 0 AND bool_and(rep IS NOT NULL)
FROM (SELECT account_id, arg_max(employee_id, owned_from) AS rep
  FROM dimensional.fact_account_owner GROUP BY account_id)
JOIN dimensional.fact_account_owner w USING (account_id)
WHERE w.owned_to IS NULL AND w.employee_id IS NULL;

-- @ README-traps.md
-- > At noon on {Saturday} {} {nobody looked after customer C-1559}.
SELECT dayname(owned_from + INTERVAL 1 DAY) = 'Saturday', (owned_from + INTERVAL 1 DAY)::DATE,
  owned_to > (owned_from + INTERVAL 1 DAY)::DATE + INTERVAL 12 HOUR
FROM nobody WHERE account_id = 'C-1559';

-- @ README-traps.md
-- > `LEAD` runs each representative's time on to the next one's start, {through the days nobody
--   was there}
WITH kept AS (
  SELECT account_id, owned_from, owned_to,
    lead(owned_from) OVER (PARTITION BY account_id ORDER BY owned_from) AS next_from
  FROM dimensional.fact_account_owner WHERE employee_id IS NOT NULL
)
SELECT count(*) = (SELECT count(*) FROM nobody WHERE owned_to IS NOT NULL)
FROM kept WHERE next_from > owned_to;

-- @ README-traps.md
-- > For a closed account that is {nobody}, and {its orders of last year lose theirs too}
SELECT bool_and(a.sales_rep_id IS NULL),
  bool_or(year(o.placed_at) = 2025 AND o.sales_rep_id IS NOT NULL)
FROM dimensional.dim_account a JOIN dimensional.dim_order o USING (account_id)
WHERE a.status = 'account_closed';

-- @ README-traps.md
-- > {It drops the orders without one}, and the lines of the report no longer add up to its total
SELECT (SELECT count(*) FROM dimensional.dim_order JOIN dimensional.dim_employee
    ON employee_id = sales_rep_id) < (SELECT count(*) FROM dimensional.dim_order);

-- @ README-traps.md
-- > `dim_order.hold_reason` is {filled on the orders held now}. {Every hold there ever was is in
--   `fact_credit_hold`}
SELECT
  (SELECT bool_and((o.hold_reason IS NOT NULL) = (h.order_id IS NOT NULL))
    FROM dimensional.dim_order o LEFT JOIN dimensional.fact_credit_hold h
      ON h.order_id = o.order_id AND h.held_to IS NULL),
  (SELECT count(*) FROM dimensional.fact_order_status WHERE status = 'on_credit_hold')
    = (SELECT count(*) FROM dimensional.fact_credit_hold);

-- @ README.md
-- > {a customer whose representative has left has none until a colleague takes over}, and {an
--   order whose hold is over has no reason for it}
SELECT
  (SELECT bool_and(before IS NOT NULL) AND count(*) > 0 FROM nobody WHERE owned_to IS NOT NULL),
  (SELECT count(*) = 0 FROM dimensional.dim_order JOIN dimensional.fact_credit_hold USING (order_id)
    WHERE held_to IS NOT NULL AND hold_reason IS NOT NULL);

-- @ README-records.md
-- > And {} columns are empty because something is over, not because a value is missing: the
--   representative of {a customer nobody looks after}, the reason of {a hold that has ended}, and
--   {the vacancy a customer is no longer waiting for}.
-- Every property of the emit whose value is ever emptied.
WITH emptied AS (
  SELECT DISTINCT kind, property FROM (
    SELECT *, lag(value) OVER (PARTITION BY kind, record_id, property ORDER BY sim_time) AS before
    FROM bundle.history)
  WHERE before IS NOT NULL AND value IS NULL
)
SELECT count(*), bool_or(kind = 'account' AND property = 'account_owner'),
  bool_or(kind = 'order' AND property = 'hold_reason'),
  bool_or(kind = 'account' AND property = 'awaits_hire')
FROM emptied;

-- @ README-overview.md
-- > In the log that is an {update from a value to null}.
SELECT count(*) FILTER (WHERE key = 'hold_reason') > 0
  AND count(*) FILTER (WHERE key = 'sales_rep_id') > 0
FROM edits WHERE old IS NOT NULL AND new IS NULL;

-- @ README-overview.md
-- > **`orders.sales_rep_id` is {who looked after the customer when the order was placed}**, and
--   {empty when nobody did}. {It does not follow the customer to the next representative}.
SELECT bool_and(o.sales_rep_id IS NOT DISTINCT FROM w.employee_id),
  count(*) FILTER (WHERE o.sales_rep_id IS NULL) > 0,
  (SELECT count(*) = 0 FROM edits WHERE item_type = 'order' AND key = 'sales_rep_id')
FROM source.orders o JOIN dimensional.fact_account_owner w
  ON w.account_id = o.account_id AND w.owned_from <= o.placed_at
  AND (o.placed_at < w.owned_to OR w.owned_to IS NULL);

-- ---- The other traps ---------------------------------------------------------------------------

-- @ README-traps.md
-- > **{A step that took no time has no row}.** {An order that finds a picker free is never seen
--   waiting for one}.
SELECT bool_and(ended_at IS NULL OR ended_at > began_at),
  bool_or(status = 'picking' AND before = 'credit_checked')
FROM (SELECT *, lag(status) OVER (PARTITION BY order_id ORDER BY began_at) AS before
  FROM dimensional.fact_order_status);

-- @ README-traps.md
-- > **{} processes in one table.** `fact_invoice_status` follows every bill {} times: the money
--   (`collection`), its age (`aging`) and the reminders (`dunning`). Without `WHERE process = ...`
--   every bill counts {} times
SELECT (SELECT count(DISTINCT process) FROM dimensional.fact_invoice_status), max(n), min(n)
FROM (SELECT count(DISTINCT process) AS n
  FROM dimensional.dim_invoice LEFT JOIN dimensional.fact_invoice_status USING (invoice_id)
  GROUP BY invoice_id);

-- @ README-traps.md
-- > **A step can come more than once.** {A customer who wants something else gets a new quote}
-- No quote is rewritten: a wish that changed is in the quote after the replaced one.
SELECT (SELECT count(*) = 0 FROM edits WHERE item_type = 'quote' AND key IN ('product_id', 'quantity'))
  AND count(*) > 50
FROM (SELECT opportunity_id FROM dimensional.dim_quote
  GROUP BY opportunity_id HAVING count(DISTINCT (product_id, quantity)) > 1);

-- @ README-traps.md
-- > An order that went in {} boxes {was picked and packed twice}
SELECT min(boxes), bool_and(picks = 2 AND packs = 2)
FROM (SELECT order_id, count(*) FILTER (WHERE status = 'picking') AS picks,
    count(*) FILTER (WHERE status = 'packed') AS packs
  FROM dimensional.fact_order_status GROUP BY order_id)
JOIN (SELECT order_id, count(*) AS boxes FROM dimensional.fact_shipment GROUP BY order_id)
  USING (order_id)
WHERE boxes = 2;

-- @ README-traps.md
-- > `dim_account_terms` {repeats the orders of each customer whose tier or limit changed}
SELECT (SELECT count(*) FROM dimensional.dim_order JOIN dimensional.dim_account_terms
    USING (account_id))
  = (SELECT sum(versions) FROM dimensional.dim_order JOIN (
      SELECT account_id, count(*) AS versions FROM dimensional.dim_account_terms GROUP BY 1)
      USING (account_id))
  AND (SELECT max(n) > 1 FROM (SELECT count(*) AS n FROM dimensional.dim_account_terms
    GROUP BY account_id));

-- @ README-traps.md
-- > {One payment covers several bills} and one bill may take {} payments.
SELECT (SELECT max(n) > 1 FROM (SELECT count(*) AS n FROM dimensional.fact_payment_application
    GROUP BY payment_id)),
  (SELECT max(n) FROM (SELECT count(*) AS n FROM dimensional.fact_payment_application
    GROUP BY invoice_id));

-- @ README-traps.md
-- > {An order that was called off has lines and an amount, and no bill}; {one still in the
--   warehouse has none yet}
SELECT
  (SELECT bool_and(i.invoice_id IS NULL AND o.amount_cents > 0
      AND EXISTS (FROM dimensional.fact_order_line l WHERE l.order_id = o.order_id))
    FROM dimensional.dim_order o LEFT JOIN dimensional.dim_invoice i USING (order_id)
    WHERE o.status = 'cancelled_before_pick'),
  (SELECT bool_and(i.invoice_id IS NULL)
    FROM dimensional.dim_order o LEFT JOIN dimensional.dim_invoice i USING (order_id)
    WHERE o.status IN ('on_credit_hold', 'released_to_warehouse', 'picking', 'picked',
      'being_packed', 'packed', 'awaiting_stock'));

-- @ README-traps.md
-- > They have an amount, but {no order and no lines}
SELECT count(*) > 0 AND bool_and(i.order_id IS NULL AND i.amount_cents > 0)
FROM dimensional.dim_invoice i ANTI JOIN dimensional.fact_invoice_line USING (invoice_id);

-- @ README-traps.md
-- > {A customer whose order is too small for free delivery may add something to it}: {one order
--   in eight} grows this way in {its first hour}, {before anything is picked}.
SELECT bool_and(g.first_goods < m.minimum),
  count(*) / (SELECT count(*) FROM source.orders) BETWEEN 0.115 AND 0.135,
  bool_and(g.last_added - g.placed_at < INTERVAL 1 HOUR),
  bool_and(g.first_picked IS NULL OR g.last_added < g.first_picked)
FROM grown g JOIN order_minimum m ON m.order_id = g.id;

-- @ README-overview.md
-- > {A customer whose goods come to less than the minimum for free delivery may add something},
--   and then `orders.amount_cents` and `orders.line_count` {rise} and
--   `orders.delivery_charge_cents` settles, {all in the first hour and before anything is
--   picked}. {The last amount is the order's}
WITH moves AS (
  SELECT e.*, o.placed_at, p.first_picked FROM edits e JOIN source.orders o ON o.id = e.item_id
  LEFT JOIN (SELECT order_id, min(began_at) AS first_picked FROM dimensional.fact_order_status
    WHERE status = 'picking' GROUP BY order_id) p ON p.order_id = e.item_id
  WHERE e.item_type = 'order' AND e.key IN ('amount_cents', 'line_count', 'delivery_charge_cents')
)
SELECT
  (SELECT bool_and(g.first_goods < m.minimum) FROM grown g JOIN order_minimum m
    ON m.order_id = g.id),
  (SELECT bool_and(new::BIGINT > old::BIGINT) FROM moves WHERE key <> 'delivery_charge_cents'),
  (SELECT bool_and(occurred_at - placed_at < INTERVAL 1 HOUR
    AND (first_picked IS NULL OR occurred_at < first_picked)) FROM moves),
  (SELECT count(*) = 0 FROM (SELECT item_id, arg_max(new::BIGINT, occurred_at) AS last
    FROM moves WHERE key = 'amount_cents' GROUP BY item_id)
    JOIN source.orders o ON o.id = item_id WHERE o.amount_cents <> last);

-- @ README-traps.md
-- > `dim_product` has {} keys to `dim_product_category`, `dim_support_case` {} to `dim_employee`,
--   and `dim_employee` and `dim_place` {point at themselves}.
SELECT
  (SELECT count(*) FROM duckdb_columns() WHERE database_name = 'dimensional'
    AND table_name = 'dim_product' AND column_name LIKE '%category_id'),
  (SELECT count(*) FROM duckdb_columns() WHERE database_name = 'dimensional'
    AND table_name = 'dim_support_case' AND regexp_matches(column_name, '(agent|technician)_id$')),
  (SELECT count(*) = 0 FROM dimensional.dim_employee e ANTI JOIN dimensional.dim_employee m
      ON m.employee_id = e.manager_id WHERE e.manager_id IS NOT NULL)
    AND (SELECT count(*) = 0 FROM dimensional.dim_place p ANTI JOIN dimensional.dim_place i
      ON i.place_id = p.inside_place_id WHERE p.inside_place_id IS NOT NULL);

-- @ README-traps.md
-- > On the last day {orders are on the road}, {bills are open} and {cases wait}. An empty
--   `ended_at` or `valid_to` means "still so on {}"
SELECT
  (SELECT count(*) > 0 FROM dimensional.dim_order WHERE status = 'out_for_delivery'),
  (SELECT count(*) > 0 FROM dimensional.dim_invoice WHERE balance_cents > 0),
  (SELECT count(*) > 0 FROM dimensional.dim_support_case WHERE status LIKE 'waiting%'),
  (SELECT max(began_at)::DATE FROM dimensional.fact_order_status);

-- @ README-traps.md
-- > the clock goes back an hour on {} and {} and forward on {}
-- The nights whose Portland day is not 24 hours long.
WITH days AS (
  SELECT d::DATE AS day, epoch((d + INTERVAL 1 DAY) AT TIME ZONE 'America/Los_Angeles')
    - epoch(d AT TIME ZONE 'America/Los_Angeles') AS seconds
  FROM range(TIMESTAMP '2025-10-01', TIMESTAMP '2027-01-01', INTERVAL 1 DAY) r(d)
)
SELECT min(day) FILTER (WHERE seconds = 90000), max(day) FILTER (WHERE seconds = 90000),
  max(day) FILTER (WHERE seconds = 82800)
FROM days;

-- @ README-traps.md
-- > for {} of the {} bills, `dim_invoice.due_at` less `issued_at` is {an hour more or less than
--   the customer's terms} ({30 days reads 29 days 23 hours across November's change})
SELECT count(*) FILTER (WHERE apart <> 0), count(*), max(abs(apart)) = 3600,
  bool_or(apart = -3600 AND terms = 30 AND issued_at BETWEEN '2026-10-01' AND '2026-11-01')
    AND bool_and(apart = -3600) FILTER (WHERE terms = 30 AND issued_at < '2026-03-01'
      AND issued_at::DATE <= '2025-11-01' AND due_at::DATE > '2025-11-02')
FROM (SELECT b.*, i.terms_days AS terms,
    epoch(b.due_at - b.issued_at) - i.terms_days * 86400 AS apart
  FROM dimensional.dim_invoice b JOIN source.invoices i ON i.id = b.invoice_id);

-- @ README-overview.md
-- > the clock changes on {}, {} and {}
WITH days AS (
  SELECT d::DATE AS day, epoch((d + INTERVAL 1 DAY) AT TIME ZONE 'America/Los_Angeles')
    - epoch(d AT TIME ZONE 'America/Los_Angeles') AS seconds
  FROM range(TIMESTAMP '2025-10-01', TIMESTAMP '2027-01-01', INTERVAL 1 DAY) r(d)
)
SELECT list(day ORDER BY day)[1], list(day ORDER BY day)[2], list(day ORDER BY day)[3]
FROM days WHERE seconds <> 86400;

-- @ README-traps.md
-- > A job with a single row in `fact_visit` {may have ended with the machine beyond repair}, or
--   {may still wait for a part}.
SELECT bool_or(given_up), bool_or(NOT mended AND NOT given_up AND finished_at IS NULL)
FROM calls JOIN dimensional.dim_work_order USING (work_order_id) WHERE visits = 1;

-- @ README-traps.md
-- > {Seats in `fact_shift_cover.shift_line` begin with their team, `field_` for the technicians},
--   and `dim_employee.work_queue` has the team of a person.
SELECT bool_and(starts_with(c.shift_line, e.work_queue || '_'))
  AND bool_and((e.job_title = 'Field technician') = starts_with(c.shift_line, 'field_'))
FROM dimensional.fact_shift_cover c JOIN dimensional.dim_employee e
  ON e.employee_id = c.absent_employee_id;

-- @ README-traps.md
-- > **{A shift that is `held` was not always worked}.**
SELECT count(*) > 0 FROM dimensional.fact_shift s
JOIN dimensional.dim_shift_pattern p USING (shift_pattern_id)
JOIN dimensional.fact_shift_cover c ON c.shift_began_at = s.starts_at
  AND starts_with(p.name, c.shift_line)
WHERE s.status = 'held' AND c.stand_in_employee_id IS NULL;

-- @ README-traps.md
-- > {a seat between two holders has shifts and no person}
SELECT count(*) > 0 FROM dimensional.fact_vacancy v
JOIN dimensional.dim_employee n ON n.employee_id = v.filled_by_employee_id
JOIN dimensional.dim_shift_pattern p ON starts_with(p.name, v.shift_line)
JOIN dimensional.fact_shift s ON s.shift_pattern_id = p.shift_pattern_id
  AND s.starts_at > v.opened_at AND s.ends_at < n.hired_at AND s.status = 'held';

-- @ README-overlay.md
-- > {Every customer pays the list price, or the price on its quote}.
SELECT bool_and(l.unit_price_cents = p.list_price_cents
  OR (l.product_id = q.product_id AND l.unit_price_cents = q.unit_price_cents))
FROM dimensional.fact_order_line l JOIN dimensional.dim_order o USING (order_id)
JOIN dimensional.dim_product_price p ON p.product_id = l.product_id
  AND p.valid_from <= o.placed_at AND (o.placed_at < p.valid_to OR p.valid_to IS NULL)
LEFT JOIN dimensional.dim_quote q ON q.quote_id = o.quote_id;

-- @ README-overlay.md
-- > {Repairs, installations, yearly checks and the renewal of service plans are not billed}
-- Every line of a bill is a line of an order, and the orders with a plan are those that sold it.
SELECT (SELECT count(*) = 0 FROM dimensional.fact_invoice_line b
    ANTI JOIN dimensional.fact_order_line o ON o.order_id = b.order_id
      AND o.line_number = b.line_number AND o.product_id = b.product_id)
  AND (SELECT count(*) = 0 FROM dimensional.fact_order_line l
    JOIN dimensional.dim_product p USING (product_id)
    JOIN dimensional.dim_product_category c USING (product_category_id)
    ANTI JOIN dimensional.dim_service_plan s ON s.order_id = l.order_id
    JOIN dimensional.dim_invoice i ON i.order_id = l.order_id WHERE c.name = 'Service plans');

-- @ README-traps.md
-- > {The same happens with `dim_order.amount_cents` behind a join to `fact_order_line`}: there, {add
--   up `line_amount_cents`}.
SELECT sum(o.amount_cents) > (SELECT sum(amount_cents) FROM dimensional.dim_order),
  sum(l.line_amount_cents) = (SELECT sum(amount_cents) FROM dimensional.dim_order)
FROM dimensional.dim_order o JOIN dimensional.fact_order_line l USING (order_id);

-- @ README-traps.md
-- > a bill that was paid in {} parts {is there twice behind a join to its payments, with its whole
--   `dim_invoice.amount_cents` each time}
SELECT max(n), bool_and(behind_the_join = n * amount_cents)
FROM (SELECT i.invoice_id, i.amount_cents, count(*) AS n, sum(i.amount_cents) AS behind_the_join
  FROM dimensional.dim_invoice i JOIN dimensional.fact_payment_application USING (invoice_id)
  GROUP BY ALL HAVING count(*) > 1);

-- @ README-traps.md
-- > {A bill that was written off owes nothing, though it was never paid in full}.
SELECT bool_and(i.balance_cents = 0 AND i.amount_cents > coalesce(p.cents, 0) + coalesce(c.cents, 0))
  FILTER (WHERE i.status = 'written_off')
FROM dimensional.dim_invoice i
LEFT JOIN (SELECT invoice_id, sum(amount_applied_cents) AS cents
  FROM dimensional.fact_payment_application GROUP BY 1) p USING (invoice_id)
LEFT JOIN (SELECT invoice_id, sum(amount_cents) AS cents
  FROM dimensional.fact_credit_note GROUP BY 1) c USING (invoice_id);

-- @ README-traps.md
-- > on these bills {the amount less what was credited and paid is not the balance}. {On all the
--   others it is}
SELECT bool_and(NOT adds_up) FILTER (WHERE status = 'written_off'),
  bool_and(adds_up) FILTER (WHERE status <> 'written_off')
FROM (SELECT i.status,
    i.amount_cents - coalesce(p.cents, 0) - coalesce(c.cents, 0) = i.balance_cents AS adds_up
  FROM dimensional.dim_invoice i
  LEFT JOIN (SELECT invoice_id, sum(amount_applied_cents) AS cents
    FROM dimensional.fact_payment_application GROUP BY 1) p USING (invoice_id)
  LEFT JOIN (SELECT invoice_id, sum(amount_cents) AS cents
    FROM dimensional.fact_credit_note GROUP BY 1) c USING (invoice_id));

-- ---- The app database --------------------------------------------------------------------------

-- @ README-overview.md
-- > `versions`: {one row for every change of most things that change}, with the old value and the
--   new.
-- Every table with an updated_at has things that change; the log follows more than half.
SELECT (SELECT count(DISTINCT item_type) FROM source.versions)
  > 0.5 * (SELECT count(*) FROM duckdb_columns()
    WHERE database_name = 'source' AND column_name = 'updated_at')
  AND (SELECT count(*) = 0 FROM (SELECT 1 FROM source.versions
    GROUP BY item_type, item_id, occurred_at HAVING count(*) > 1));

-- @ README-overview.md
-- > `versions.changes` holds {each changed column with its old and its new value, as text}.
SELECT bool_and(json_type(changes, '$.amount_cents[1]') = 'VARCHAR'
  AND json_array_length(changes, '$.amount_cents') = 2)
FROM source.versions WHERE item_type = 'order' AND json_exists(changes, '$.amount_cents');

-- @ README-overview.md
-- > {the ones before it were never billed}
SELECT bool_and(i.amount_cents = o.amount_cents + o.delivery_charge_cents)
FROM source.orders o JOIN source.invoices i ON i.order_id = o.id;

-- @ README-overview.md
-- > **An update that says nothing about a column** {leaves the column out of `versions.changes`}.
SELECT count(*) = 0 FROM edits WHERE old IS NOT DISTINCT FROM new;

-- @ README-overview.md
-- > has {2025-10-01 00:00} in `valid_until`, a place held open: {every quote's `create` row in
--   `versions` carries it}, and {the real date comes with the update that sends the quote}. {No
--   quote in `quotes` is still being written at the end of the data}.
SELECT
  bool_and((changes ->> '$.valid_until[1]') = '2025-10-01 00:00:00') FILTER (WHERE event = 'create'),
  count(*) FILTER (WHERE event = 'create' AND json_exists(changes, '$.valid_until'))
    = (SELECT count(*) FROM source.quotes),
  bool_and((changes ->> '$.valid_until[1]') > '2025-10-02'
      AND (changes ->> '$.status[0]') = 'being_written')
    FILTER (WHERE event = 'update' AND json_exists(changes, '$.valid_until')),
  (SELECT count(*) = 0 FROM source.quotes WHERE status = 'being_written' OR sent_at IS NULL)
FROM source.versions WHERE item_type = 'quote';

-- @ source.yaml, base.yaml
-- > When it runs out: {the time the sales policy gives from its sending}. {The quote stays open to
--   the end of that evening}. {2025-10-01 00:00} while it is being written.
SELECT
  (SELECT bool_and(abs(epoch(q.valid_until - q.sent_at) - p.quote_validity_days * 86400) <= 3600)
    FROM source.quotes q JOIN dimensional.dim_policy p ON p.name = 'Sales policy'
      AND p.valid_from <= q.sent_at AND (q.sent_at < p.valid_to OR p.valid_to IS NULL)),
  (SELECT bool_and(e.occurred_at = date_trunc('day', q.valid_until) + INTERVAL 23 HOUR)
    FROM source.quotes q JOIN edits e ON e.item_type = 'quote' AND e.item_id = q.id::VARCHAR
      AND e.key = 'status' AND e.new = 'run_out'),
  (SELECT bool_and(old = '2025-10-01 00:00:00') AND count(*) = (SELECT count(*) FROM source.quotes)
    FROM edits WHERE item_type = 'quote' AND key = 'valid_until');

-- @ README-overview.md
-- > **{Some tables never change}** once a row is written (`invoice_lines`, `statements`,
--   `credit_notes`, `visits`, `payslips` and the like). {They are not in `versions`}
SELECT
  (SELECT bool_and(updated_at = billed_at) FROM base.invoice_lines)
    AND (SELECT bool_and(updated_at = created_at) FROM base.statements)
    AND (SELECT bool_and(updated_at = created_at) FROM base.credit_notes)
    AND (SELECT bool_and(updated_at = created_at) FROM base.visits)
    AND (SELECT bool_and(updated_at = created_at) FROM base.payslips),
  (SELECT count(*) = 0 FROM source.versions WHERE item_type IN ('invoice_line', 'statement',
    'credit_note', 'visit', 'payslip', 'case_event', 'reminder', 'part_used', 'shift_cover'));

-- @ README-overview.md
-- > {Nor are} `absences`, `overtime`, `conversations`, `conversation_members`, `places`, `rosters`,
--   `roster_places` and `shifts`, {which do change}
SELECT
  (SELECT count(*) = 0 FROM source.versions WHERE item_type IN ('absence', 'overtime',
    'conversation', 'conversation_member', 'place', 'roster', 'roster_place', 'shift')),
  (SELECT bool_or(updated_at > created_at) FROM base.absences)
    AND (SELECT bool_or(updated_at > created_at) FROM base.overtime)
    AND (SELECT bool_or(updated_at > created_at) FROM base.conversations)
    AND (SELECT bool_or(updated_at > joined_at) FROM base.conversation_members)
    AND (SELECT bool_or(updated_at > created_at) FROM base.places)
    AND (SELECT bool_or(updated_at > created_at) FROM base.rosters)
    AND (SELECT bool_or(updated_at > entered_at) FROM base.roster_places)
    AND (SELECT bool_or(updated_at > created_at) FROM base.shifts);

-- @ README-overview.md
-- > **`shifts` holds the finance calendar too**: the paydays, the sending of reminders and the
--   month ends are rows of it, {under the `shift_patterns` that have no `shift_type`}.
SELECT list_sort(list(DISTINCT p.name)) = ['dunning_run', 'month_end_close', 'pay_run']
FROM source.shifts s JOIN source.shift_patterns p ON p.id = s.shift_pattern_id
WHERE p.shift_type IS NULL;

-- @ README-overview.md
-- > is what was copied from the system before this one, on {}. {Everything that names a card was
--   there before that day}.
SELECT min(created_at)::DATE,
  (SELECT bool_and(issued_at < '2025-10-01') FROM source.invoices WHERE site_card_id IS NOT NULL)
    AND (SELECT bool_and(installed_at < '2025-10-01') FROM source.equipment
      WHERE site_card_id IS NOT NULL)
    AND (SELECT bool_and(created_at = '2025-10-01') FROM source.contacts
      WHERE site_card_id IS NOT NULL)
    AND (SELECT bool_and(created_at = '2025-10-01') FROM source.places
      WHERE site_card_id IS NOT NULL)
FROM source.old_site_cards HAVING count(DISTINCT created_at) = 1;

-- @ README-overview.md
-- > The live feed, `cascade.order` and the rest, {has these tables' names, columns and ids, but
--   not `updated_at`}
SELECT count(*) = 1 AND bool_and(key = 'order_id')
FROM (SELECT unnest(json_keys(after)) AS key FROM (FROM stream."cascade.order" LIMIT 1))
WHERE key NOT IN (SELECT column_name FROM duckdb_columns()
  WHERE database_name = 'source' AND table_name = 'orders' AND column_name <> 'updated_at');

-- @ README-overview.md
-- > `ts` is the last change the topic carries, and {can be earlier than the table's `updated_at`}
SELECT bool_and(sent <= a.updated_at) AND bool_or(sent < a.updated_at)
FROM (SELECT (key ->> 'account_id') AS id,
    max((ts ->> '$')::TIMESTAMPTZ AT TIME ZONE 'America/Los_Angeles') AS sent
  FROM stream."cascade.account" GROUP BY 1)
JOIN source.accounts a USING (id);

-- ---- The texts of the configs: customers, sales and orders -------------------------------------

-- @ dimensional.yaml
-- > One sales and service territory: {} cities and the towns around them, {with its own
--   representatives and technicians}.
SELECT max(n), min(n) = max(n) AND bool_and(reps > 0 AND technicians > 0)
FROM (SELECT t.territory_id,
    (SELECT count(*) FROM dimensional.dim_city c WHERE c.territory_id = t.territory_id) AS n,
    count(*) FILTER (WHERE e.job_title = 'Account representative') AS reps,
    count(*) FILTER (WHERE e.job_title = 'Field technician') AS technicians
  FROM dimensional.dim_territory t LEFT JOIN dimensional.dim_employee e USING (territory_id)
  GROUP BY 1);

-- @ dimensional.yaml
-- > The customer number, C- and {} digits.
SELECT max(length(account_id)) - 2 FROM dimensional.dim_account
HAVING bool_and(regexp_full_match(account_id, 'C-[0-9]+')) AND min(length(account_id)) = max(length(account_id));

-- @ dimensional.yaml
-- > The order number, SO- and {} digits.
SELECT max(length(order_id)) - 3 FROM dimensional.dim_order
HAVING bool_and(regexp_full_match(order_id, 'SO-[0-9]+')) AND min(length(order_id)) = max(length(order_id));

-- @ dimensional.yaml
-- > The staff number, E- and {} digits.
SELECT max(length(employee_id)) - 2 FROM dimensional.dim_employee
HAVING bool_and(regexp_full_match(employee_id, 'E-[0-9]+')) AND min(length(employee_id)) = max(length(employee_id));

-- @ dimensional.yaml
-- > The bill's number, INV- and {} digits.
SELECT max(length(invoice_id)) - 4 FROM dimensional.dim_invoice
HAVING bool_and(regexp_full_match(invoice_id, 'INV-[0-9]+')) AND min(length(invoice_id)) = max(length(invoice_id));

-- @ dimensional.yaml
-- > The case number, CS- and {} digits.
SELECT max(length(case_id)) - 3 FROM dimensional.dim_support_case
HAVING bool_and(regexp_full_match(case_id, 'CS-[0-9]+')) AND min(length(case_id)) = max(length(case_id));

-- @ README-records.md
-- > `C-1001` for a customer and `SO-218301` for an order; {everything else has a running number}
SELECT (SELECT min(id) FROM base.accounts) = 'C-1001'
  AND (SELECT min(id) FROM base.orders) = 'SO-218301'
  AND count(*) FILTER (WHERE data_type = 'VARCHAR') = 5
  AND count(*) FILTER (WHERE data_type = 'BIGINT') = count(*) - 5
FROM duckdb_columns() WHERE database_name = 'base' AND column_name = 'id';

-- @ dimensional.yaml
-- > `fact_account_standing` has {every status it went through}.
SELECT count(*) = 0 FROM dimensional.dim_account a ANTI JOIN dimensional.fact_account_standing s
  ON s.account_id = a.account_id AND s.status = a.status AND s.ended_at IS NULL;

-- @ dimensional.yaml
-- > When the account was opened; {for most customers, years before the first order in this data}.
SELECT count(*) FILTER (WHERE opened_at < (SELECT min(placed_at) FROM dimensional.dim_order)
  - INTERVAL 2 YEAR) > 0.5 * count(*) FROM dimensional.dim_account;

-- @ dimensional.yaml
-- > Empty on a customer nobody looks after: {an account that is closed, or one whose
--   representative has left and nobody has taken over yet}.
SELECT bool_and((a.sales_rep_id IS NULL) = (w.employee_id IS NULL))
  AND bool_and(a.sales_rep_id IS NOT NULL OR a.status = 'account_closed' OR n.before IS NOT NULL)
FROM dimensional.dim_account a
JOIN dimensional.fact_account_owner w ON w.account_id = a.account_id AND w.owned_to IS NULL
LEFT JOIN nobody n ON n.account_id = a.account_id AND n.owned_to IS NULL;

-- @ dimensional.yaml
-- > The opportunity that won the customer; {empty on customers from before} {}.
SELECT bool_and((won_by_opportunity_id IS NULL) = (opened_at < '2025-10-01')),
  (SELECT min(created_at)::DATE FROM source.old_site_cards)
FROM dimensional.dim_account;

-- @ dimensional.yaml, source.yaml, base.yaml
-- > The kind of machine a part is for, or a service plan covers; {empty on a few generic parts and
--   on everything else}.
SELECT count(*) FILTER (WHERE c.name IN ('Parts and spares', 'Service plans')
    AND p.fits_category_id IS NULL) BETWEEN 1 AND 6
  AND bool_and(p.maker = 'Generic') FILTER (WHERE c.name = 'Parts and spares'
    AND p.fits_category_id IS NULL)
  AND bool_and(p.fits_category_id IS NULL) FILTER (WHERE c.name NOT IN ('Parts and spares',
    'Service plans'))
  AND bool_and(p.fits_category_id IS NOT NULL) FILTER (WHERE c.name = 'Service plans')
FROM dimensional.dim_product p JOIN dimensional.dim_product_category c USING (product_category_id);

-- @ dimensional.yaml
-- > and {every status it went through on `fact_order_status`}.
SELECT count(*) = 0 FROM dimensional.dim_order o ANTI JOIN dimensional.fact_order_status s
  ON s.order_id = o.order_id AND s.status = o.status AND s.ended_at IS NULL;

-- @ dimensional.yaml
-- > The goods on it, in cents: {the sum of its lines}.
SELECT bool_and(o.amount_cents = l.goods) FROM dimensional.dim_order o
JOIN (SELECT order_id, sum(line_amount_cents) AS goods FROM dimensional.fact_order_line GROUP BY 1) l
  USING (order_id);

-- @ dimensional.yaml
-- > What was charged for delivery, in cents, {when the goods came to less than the free-delivery
--   minimum}; {} otherwise.
SELECT bool_and((delivery_charge_cents > 0) = (amount_cents < minimum)),
  max(delivery_charge_cents) FILTER (WHERE amount_cents >= minimum)
FROM order_minimum;

-- @ dimensional.yaml
-- > Empty on {every other order, those that were held once and went on included}: {`fact_credit_hold`
--   has every hold there ever was}.
SELECT
  (SELECT bool_and((hold_reason IS NULL) = (status <> 'on_credit_hold'))
    AND bool_or(hold_reason IS NULL AND order_id IN (FROM (SELECT order_id
      FROM dimensional.fact_credit_hold))) FROM dimensional.dim_order),
  (SELECT count(*) FROM dimensional.fact_order_status WHERE status = 'on_credit_hold')
    = (SELECT count(*) FROM dimensional.fact_credit_hold);

-- @ dimensional.yaml
-- > Empty when nobody did: {theirs had left, and no colleague had taken the customer over yet}.
SELECT count(*) = (SELECT count(*) FROM dimensional.dim_order WHERE sales_rep_id IS NULL)
FROM dimensional.dim_order o JOIN nobody n ON n.account_id = o.account_id
  AND o.placed_at >= n.owned_from AND o.placed_at < n.owned_to AND n.rep_left_at < o.placed_at
WHERE o.sales_rep_id IS NULL;

-- @ dimensional.yaml, source.yaml, base.yaml
-- > {the catalog's when it was ordered}, or {the quote's on the product a quote offered}.
SELECT
  bool_and(l.unit_price_cents = p.list_price_cents) FILTER (WHERE q.product_id IS DISTINCT FROM l.product_id),
  bool_and(l.unit_price_cents = q.unit_price_cents) FILTER (WHERE q.product_id = l.product_id)
FROM dimensional.fact_order_line l JOIN dimensional.dim_order o USING (order_id)
JOIN dimensional.dim_product_price p ON p.product_id = l.product_id
  AND p.valid_from <= o.placed_at AND (o.placed_at < p.valid_to OR p.valid_to IS NULL)
LEFT JOIN dimensional.dim_quote q ON q.quote_id = o.quote_id;

-- @ dimensional.yaml
-- > Whom they report to: a key to this same table. {Empty for the general manager}.
SELECT bool_and((manager_id IS NULL) = (job_title = 'General manager')) FROM dimensional.dim_employee;

-- @ dimensional.yaml
-- > Their seat on the roster. {`dim_shift_pattern` has the shifts of each seat}.
SELECT count(*) = 0 FROM dimensional.dim_employee e ANTI JOIN dimensional.dim_shift_pattern p
  ON p.name = e.shift_line OR starts_with(p.name, e.shift_line || '_')
WHERE e.shift_line IS NOT NULL;

-- @ dimensional.yaml
-- > Their pay for {} weeks, in cents.
SELECT median(epoch(next - paid_at)) / 604800
FROM (SELECT paid_at, lead(paid_at) OVER (ORDER BY paid_at) AS next
  FROM (SELECT DISTINCT paid_at FROM dimensional.fact_payslip));

-- @ dimensional.yaml
-- > One chance of a sale, from the first call or message to {a yes, a no or silence}.
--   {`fact_opportunity_stage` has every stage it went through}.
SELECT count(*) FILTER (WHERE status = 'won') > 0 AND count(*) FILTER (WHERE status = 'lost') > 0
    AND count(*) FILTER (WHERE status = 'went_quiet') > 0,
  (SELECT count(*) = 0 FROM dimensional.dim_opportunity o
    ANTI JOIN dimensional.fact_opportunity_stage s
      ON s.opportunity_id = o.opportunity_id AND s.status = o.status AND s.ended_at IS NULL)
FROM dimensional.dim_opportunity;

-- @ dimensional.yaml
-- > A business that was not a customer has one {only from the day its account was opened, so it is
--   empty where nothing came of it}.
SELECT bool_and((account_id IS NOT NULL) = (status IN ('won', 'signing_up')))
FROM dimensional.dim_opportunity WHERE raised_by_account_id IS NULL;

-- @ dimensional.yaml, source.yaml, base.yaml
-- > {empty when it is about something else, and until they have talked}.
SELECT bool_and((equipment_id IS NOT NULL)
  = (interest_type = 'service_plan' AND contact_id IS NOT NULL))
FROM dimensional.dim_opportunity;

-- @ dimensional.yaml, source.yaml, base.yaml
-- > {the list price of what they want}, or {the amount of the quote once there is one for it}.
--   {Empty until they have talked}.
-- The list price as it was when they said so: one of the product's prices.
WITH wanted AS (
  SELECT o.*, q.amount_cents, q.quote_id IS NOT NULL AS quoted,
    o.expected_value_cents IN (SELECT p.list_price_cents * o.quantity
      FROM dimensional.dim_product_price p WHERE p.product_id = o.product_id) AS at_list
  FROM dimensional.dim_opportunity o LEFT JOIN dimensional.dim_quote q
    ON q.quote_id = o.latest_quote_id AND q.product_id = o.product_id AND q.quantity = o.quantity
)
SELECT bool_and(at_list) FILTER (WHERE NOT quoted AND contact_id IS NOT NULL),
  bool_and(expected_value_cents = amount_cents) FILTER (WHERE quoted),
  bool_and((expected_value_cents IS NULL) = (contact_id IS NULL))
FROM wanted;

-- @ dimensional.yaml
-- > The latest quote; {empty where none was written}.
SELECT bool_and(o.latest_quote_id IS NOT DISTINCT FROM q.latest)
FROM dimensional.dim_opportunity o LEFT JOIN (SELECT opportunity_id,
  arg_max(quote_id, written_at) AS latest FROM dimensional.dim_quote GROUP BY 1) q
  USING (opportunity_id);

-- @ dimensional.yaml
-- > on a business that was not one, {empty unless this is the quote it signed}.
SELECT bool_and((q.account_id IS NOT NULL) = (q.status IN ('ordered', 'accepted')))
FROM dimensional.dim_quote q JOIN dimensional.dim_opportunity o USING (opportunity_id)
WHERE o.raised_by_account_id IS NULL;

-- @ dimensional.yaml
-- > A stage can come more than once: {a customer who wants something else sends the opportunity
--   back}.
SELECT count(*) > 50 FROM (SELECT *,
    lag(status) OVER (PARTITION BY opportunity_id ORDER BY began_at) AS before
  FROM dimensional.fact_opportunity_stage)
WHERE before = 'quote_sent' AND status = 'rep_qualifying';

-- @ dimensional.yaml
-- > When the next status began. {Empty while it lasts: nothing came after it before the data ends}.
WITH steps AS (
  SELECT ended_at, lead(began_at) OVER (PARTITION BY opportunity_id ORDER BY began_at) AS next
    FROM dimensional.fact_opportunity_stage
  UNION ALL SELECT ended_at, lead(began_at) OVER (PARTITION BY order_id ORDER BY began_at)
    FROM dimensional.fact_order_status
  UNION ALL SELECT ended_at, lead(began_at) OVER (PARTITION BY order_id, shipment_number
    ORDER BY began_at) FROM dimensional.fact_shipment_status
  UNION ALL SELECT ended_at, lead(began_at) OVER (PARTITION BY invoice_id, process ORDER BY began_at)
    FROM dimensional.fact_invoice_status
  UNION ALL SELECT ended_at, lead(began_at) OVER (PARTITION BY account_id ORDER BY began_at)
    FROM dimensional.fact_account_standing
  UNION ALL SELECT ended_at, lead(began_at) OVER (PARTITION BY case_id ORDER BY began_at)
    FROM dimensional.fact_case_status
  UNION ALL SELECT ended_at, lead(began_at) OVER (PARTITION BY equipment_id ORDER BY began_at)
    FROM dimensional.fact_equipment_status
  UNION ALL SELECT ended_at, lead(began_at) OVER (PARTITION BY work_order_id ORDER BY began_at)
    FROM dimensional.fact_work_order_status
)
SELECT bool_and(ended_at IS NOT DISTINCT FROM next) FROM steps;

-- @ dimensional.yaml
-- > {A product whose price never changed has one row}.
SELECT bool_and(n = 1 + coalesce(changed, 0)) AND min(n) = 1
FROM (SELECT product_id, count(*) AS n FROM dimensional.dim_product_price GROUP BY 1)
LEFT JOIN (SELECT item_id::BIGINT AS product_id, count(*) AS changed FROM edits
  WHERE item_type = 'product' AND key = 'list_price_cents' GROUP BY 1) USING (product_id);

-- @ dimensional.yaml
-- > {the first price of every product begins with the data}.
SELECT bool_and(first = '2025-10-01') FROM (SELECT min(valid_from) AS first
  FROM dimensional.dim_product_price GROUP BY product_id);

-- @ dimensional.yaml
-- > One version of a customer's tier and credit limit, for as long as both stood. {Most customers
--   have one row}.
SELECT count(*) FILTER (WHERE n = 1) > 0.5 * count(*)
FROM (SELECT count(*) AS n FROM dimensional.dim_account_terms GROUP BY account_id);

-- @ dimensional.yaml
-- > When this version began: {the start of the data, or the day the account was opened}.
SELECT bool_and(first = greatest(opened_at, TIMESTAMP '2025-10-01'))
FROM (SELECT account_id, min(valid_from) AS first FROM dimensional.dim_account_terms GROUP BY 1)
JOIN dimensional.dim_account USING (account_id);

-- @ dimensional.yaml
-- > A period with no employee_id {is one in which nobody did}: {between a representative who left and
--   the colleague who took over}, or {after the account was closed}.
SELECT (SELECT count(*) = 0 FROM nobody n JOIN dimensional.dim_order o
    ON o.account_id = n.account_id AND o.placed_at >= n.owned_from
    AND (o.placed_at < n.owned_to OR n.owned_to IS NULL) WHERE o.sales_rep_id IS NOT NULL),
  bool_and(rep_left_at < owned_to) FILTER (WHERE owned_to IS NOT NULL),
  bool_and(owned_from = (SELECT s.began_at FROM dimensional.fact_account_standing s
    WHERE s.account_id = n.account_id AND s.status = 'account_closed'))
    FILTER (WHERE owned_to IS NULL)
FROM nobody n;

-- @ dimensional.yaml
-- > Empty is an answer here, not a gap in the data: {nobody looked after the customer}.
SELECT bool_and(o.sales_rep_id IS NULL) FROM nobody n JOIN dimensional.dim_order o
  ON o.account_id = n.account_id AND o.placed_at >= n.owned_from
  AND (o.placed_at < n.owned_to OR n.owned_to IS NULL);

-- @ dimensional.yaml
-- > {} policies share the table, so {a column is empty on the policies it does not belong to}.
SELECT count(DISTINCT policy_id),
  bool_and((independent_terms_days IS NOT NULL) = (name = 'Credit policy')
    AND (parts_index IS NOT NULL) = (name = 'Price book')
    AND (low_resolution_days IS NOT NULL) = (name = 'Support policy')
    AND (quote_validity_days IS NOT NULL) = (name = 'Sales policy')
    AND (field_shift_hours IS NOT NULL) = (name = 'Dispatch policy'))
FROM dimensional.dim_policy;

-- @ dimensional.yaml
-- > {the first version of every policy begins with the data}.
SELECT bool_and(first = '2025-10-01') FROM (SELECT min(valid_from) AS first
  FROM dimensional.dim_policy GROUP BY policy_id);

-- @ dimensional.yaml
-- > {Orders of at least this amount, in cents, are delivered free}.
SELECT bool_and(delivery_charge_cents = 0) FROM order_minimum WHERE amount_cents >= minimum;

-- @ dimensional.yaml
-- > {the whole way of every order, one row a step}.
SELECT count(DISTINCT s.order_id) = (SELECT count(*) FROM dimensional.dim_order)
  AND bool_and(s.first = o.placed_at)
FROM (SELECT order_id, min(began_at) AS first FROM dimensional.fact_order_status GROUP BY 1) s
JOIN dimensional.dim_order o USING (order_id);

-- @ dimensional.yaml
-- > {One that took no time has no row}: {an order that found a picker free never shows as waiting
--   for one}.
SELECT bool_and(ended_at IS NULL OR ended_at > began_at),
  bool_or(status = 'picking' AND before = 'credit_checked')
FROM (SELECT *, lag(status) OVER (PARTITION BY order_id ORDER BY began_at) AS before
  FROM dimensional.fact_order_status);

-- @ dimensional.yaml
-- > `dim_order.hold_reason` has a reason {only while the hold lasts}, so the holds that are over are
--   here and not there. {An order that was never held has no row}.
SELECT
  (SELECT count(*) = 0 FROM dimensional.dim_order JOIN dimensional.fact_credit_hold USING (order_id)
    WHERE held_to IS NOT NULL AND hold_reason IS NOT NULL),
  (SELECT count(*) = 0 FROM dimensional.fact_credit_hold h ANTI JOIN
    (SELECT order_id FROM dimensional.fact_order_status WHERE status = 'on_credit_hold') s
    ON s.order_id = h.order_id);

-- @ dimensional.yaml
-- > Why it was held: {overdue} (an old bill was not paid) or {over_limit}
SELECT bool_or(reason = 'overdue'), bool_or(reason = 'over_limit') AND count(DISTINCT reason) = 2
FROM dimensional.fact_credit_hold;

-- ---- Boxes, bills and payments -----------------------------------------------------------------

-- @ dimensional.yaml
-- > An order with lines out of stock {goes in two}, and {a lost one is sent again}.
-- The orders with goods in stock and goods out of stock, once their last box is packed.
SELECT
  (SELECT bool_and(regular = 2) FROM (
    SELECT order_id, count(*) - count(*) FILTER (WHERE replacement_sent) AS regular
    FROM dimensional.fact_shipment JOIN dimensional.dim_order o USING (order_id)
    WHERE o.status <> 'awaiting_stock' AND order_id IN (SELECT order_id
      FROM dimensional.fact_order_line GROUP BY 1
      HAVING bool_or(back_ordered) AND bool_or(NOT back_ordered))
    GROUP BY 1)),
  (SELECT bool_and(EXISTS (FROM dimensional.fact_shipment n
    WHERE n.order_id = b.order_id AND n.shipment_number > b.shipment_number))
    FROM dimensional.fact_shipment b WHERE b.status = 'lost_by_carrier');

-- @ dimensional.yaml, source.yaml, base.yaml
-- > Whether this box was lost and another was sent in its place; {true on the lost box, not on the
--   one that replaced it}.
SELECT bool_and(replacement_sent = (status = 'lost_by_carrier')) FROM dimensional.fact_shipment;

-- @ dimensional.yaml
-- > Its place among the order's shipments, from {}.
SELECT min(shipment_number) FROM dimensional.fact_shipment;

-- @ dimensional.yaml
-- > {`fact_credit_note` has the money, under the same invoice_id}.
SELECT bool_and((n.credit_note_id IS NOT NULL) = (r.status = 'credited'))
FROM dimensional.fact_return r LEFT JOIN dimensional.fact_credit_note n
  ON n.invoice_id = r.invoice_id AND n.reason = r.reason;

-- A box sent in place of a lost one leaves after the bill, so orders with a lost box are left out.
-- @ dimensional.yaml
-- > for an order, {raised as its last box leaves}, or carried over from {before} {} as one sum,
--   {without lines}.
SELECT
  (SELECT bool_and(i.issued_at = b.left_at) FROM dimensional.dim_invoice i
    JOIN (SELECT order_id, max(leaves) AS left_at FROM (
        SELECT order_id, shipment_number, min(began_at) AS leaves
        FROM dimensional.fact_shipment_status WHERE status <> 'packed' GROUP BY 1, 2)
      GROUP BY 1) b USING (order_id)
    WHERE order_id NOT IN (SELECT order_id FROM dimensional.fact_shipment WHERE replacement_sent)),
  (SELECT bool_and(issued_at < '2025-10-01') FROM dimensional.dim_invoice WHERE order_id IS NULL),
  (SELECT min(created_at)::DATE FROM source.old_site_cards),
  (SELECT count(*) = 0 FROM dimensional.dim_invoice JOIN dimensional.fact_invoice_line l
    USING (invoice_id) WHERE dim_invoice.order_id IS NULL);

-- @ dimensional.yaml
-- > {Repairs, yearly checks and the renewal of plans are on none}.
-- Every line of a bill is a line of an order; no job has a line of its own.
SELECT count(*) = 0 FROM dimensional.fact_invoice_line b ANTI JOIN dimensional.fact_order_line o
  ON o.order_id = b.order_id AND o.line_number = b.line_number AND o.product_id = b.product_id;

-- @ dimensional.yaml
-- > The order it bills; {empty on a bill carried over from before} {}.
SELECT bool_and((order_id IS NULL) = (issued_at < '2025-10-01')),
  (SELECT min(created_at)::DATE FROM source.old_site_cards)
FROM dimensional.dim_invoice;

-- @ dimensional.yaml, source.yaml, base.yaml
-- > Which {}-day step of lateness it was in ({}, {}, {}, ...), the last night the bill was looked
--   at. {It stands still once nothing is owed, so a paid bill keeps its last step}
WITH steps AS (SELECT DISTINCT aging_bucket_days AS step FROM dimensional.dim_invoice)
SELECT (SELECT max(step - before) FROM (SELECT step, lag(step) OVER (ORDER BY step) AS before
    FROM steps)),
  (SELECT min(step) FROM steps),
  (SELECT list(step ORDER BY step)[2] FROM steps),
  (SELECT list(step ORDER BY step)[3] FROM steps),
  (SELECT bool_or(aging_bucket_days > 0) FROM dimensional.dim_invoice WHERE status = 'paid');

-- @ dimensional.yaml
-- > An order is on one bill and {a line keeps its number, so order_id and line_number find the same
--   line in `fact_order_line`}. Bills carried over from {before} {} {have no lines}.
SELECT
  (SELECT count(*) = 0 FROM dimensional.fact_invoice_line b ANTI JOIN dimensional.fact_order_line o
    ON o.order_id = b.order_id AND o.line_number = b.line_number AND o.product_id = b.product_id
      AND o.quantity = b.quantity AND o.unit_price_cents = b.unit_price_cents)
    AND (SELECT max(n) = 1 FROM (SELECT count(*) AS n FROM dimensional.dim_invoice
      WHERE order_id IS NOT NULL GROUP BY order_id)),
  (SELECT max(issued_at) < '2025-10-01' FROM dimensional.dim_invoice WHERE order_id IS NULL),
  (SELECT min(created_at)::DATE FROM source.old_site_cards),
  (SELECT count(*) = 0 FROM dimensional.dim_invoice i JOIN dimensional.fact_invoice_line l
    USING (invoice_id) WHERE i.order_id IS NULL);

-- @ dimensional.yaml
-- > One status of one bill in one of {} processes that run side by side: collection (the money),
--   aging (in its terms or past due) and dunning (the reminders).
SELECT count(DISTINCT process) FROM dimensional.fact_invoice_status;

-- @ dimensional.yaml
-- > Which of the {} processes the row belongs to.
SELECT count(DISTINCT process) FROM dimensional.fact_invoice_status;

-- A bill carried over past its date turned as it was entered.
-- @ dimensional.yaml
-- > {aging turns past_due in the night of the due date}.
SELECT bool_and(s.began_at >= i.due_at AND s.began_at < i.due_at::DATE + INTERVAL 1 DAY
  AND hour(s.began_at) = 23)
FROM dimensional.fact_invoice_status s JOIN dimensional.dim_invoice i USING (invoice_id)
WHERE s.process = 'aging' AND s.status = 'past_due' AND i.order_id IS NOT NULL;

-- @ dimensional.yaml
-- > What a customer owed on one billing day, sent {once a month on its own day of the month}.
-- A day the month does not have falls on its last.
SELECT bool_and(day(s.period_to) = least(day(a.first_statement_at), day(last_day(s.period_to))))
  AND count(*) = count(DISTINCT (s.account_id, date_trunc('month', s.period_to)))
FROM source.statements s JOIN source.accounts a ON a.id = s.account_id;

-- @ source.yaml, base.yaml
-- > The date of its first statement, or for a customer won since {the day its account was opened};
--   {statements fall on the same day of the month, or on the last day of a shorter one}.
SELECT
  (SELECT bool_and(first_statement_at = opened_at) FROM source.accounts
    WHERE won_by_opportunity_id IS NOT NULL),
  (SELECT bool_and(day(s.period_to) = least(day(a.first_statement_at), day(last_day(s.period_to))))
      AND bool_or(day(s.period_to) <> day(a.first_statement_at))
    FROM source.statements s JOIN source.accounts a ON a.id = s.account_id);

-- @ source.yaml, base.yaml, dimensional.yaml
-- > {When the statement before it was cut}. On a customer's first statement here: {when the last one
--   of the old books was cut, before 2025-10-01, or when the account was opened if that was later}.
WITH cut AS (
  SELECT s.*, a.opened_at,
    lag(period_to) OVER (PARTITION BY account_id ORDER BY period_to) AS before
  FROM source.statements s JOIN source.accounts a ON a.id = s.account_id
)
SELECT bool_and(period_from = before) FILTER (WHERE before IS NOT NULL),
  bool_and((period_from < TIMESTAMP '2025-10-01') <> (period_from = opened_at
    AND opened_at >= TIMESTAMP '2025-10-01')) FILTER (WHERE before IS NULL)
FROM cut;

-- Most boxes are there more than a day before.
-- @ source.yaml, base.yaml, dimensional.yaml
-- > When the customer was told it would be there {at the latest}.
SELECT count(*) FILTER (WHERE delivered_at < promised_by - INTERVAL 1 DAY) > count(*) / 2
FROM source.shipments;

-- @ source.yaml, base.yaml, dimensional.yaml
-- > When the work there stopped. {They packed up and drove off some minutes later}.
SELECT bool_and(j.finished_at - v.last_left BETWEEN INTERVAL 1 MINUTE AND INTERVAL 30 MINUTE)
FROM source.work_orders j JOIN (SELECT work_order_id, max(left_at) AS last_left
  FROM source.visits GROUP BY 1) v ON v.work_order_id = j.id
WHERE j.finished_at IS NOT NULL;

-- @ source.yaml, base.yaml
-- > When its last statement was cut, {or its account was opened if it has had none}.
SELECT bool_and(a.last_statement_at = coalesce(s.latest, a.opened_at)) AND bool_or(s.latest IS NULL)
FROM source.accounts a LEFT JOIN (SELECT account_id, max(period_to) AS latest
  FROM source.statements GROUP BY 1) s ON s.account_id = a.id;

-- @ dimensional.yaml, source.yaml, base.yaml
-- > When it was sent: {always during a reminder run of the finance calendar}.
SELECT bool_and(EXISTS (FROM dimensional.fact_finance_run r WHERE r.run_type = 'dunning_run'
  AND m.sent_at BETWEEN r.starts_at AND r.ends_at))
FROM dimensional.fact_reminder m;

-- @ source.yaml, base.yaml
-- > Whether it is {in its terms, past due or no longer owed}.
SELECT list_sort(list(DISTINCT aging_status)) = ['in_terms', 'no_longer_owed', 'past_due']
FROM source.invoices;

-- @ source.yaml, base.yaml
-- > Whether somebody looks after it: {a representative of its own, a colleague minding it, or
--   nobody}.
SELECT bool_or(new = 'owned') AND bool_or(new = 'minded_by_a_colleague')
  AND bool_or(new = 'no_longer_looked_after')
FROM edits WHERE item_type = 'account' AND key = 'owner_status';

-- @ base.yaml
-- > Whether somebody looks after it: {a representative of its own, or nobody}.
SELECT list_sort(list(DISTINCT value)) = ['no_longer_pursued', 'owned', 'owner_gone']
FROM bundle.history WHERE kind = 'opportunity' AND property = 'state__pursuit_owner';

-- ---- Cases, conversations, machines and jobs ---------------------------------------------------

-- @ dimensional.yaml
-- > `fact_case_status` has {every status it went through} and
SELECT count(*) = 0 FROM dimensional.dim_support_case c ANTI JOIN dimensional.fact_case_status s
  ON s.case_id = c.case_id AND s.status = c.status AND s.ended_at IS NULL;

-- @ dimensional.yaml
-- > The order it is about; {empty when it is about a machine}.
SELECT bool_and((order_id IS NULL) = (equipment_id IS NOT NULL)) FROM dimensional.dim_support_case;

-- @ dimensional.yaml
-- > The technician's job it led to, {the latest if there were several}; {empty while there is none}.
SELECT bool_and(c.work_order_id = w.latest) FILTER (WHERE w.latest IS NOT NULL),
  bool_and(c.work_order_id IS NULL) FILTER (WHERE w.latest IS NULL)
FROM dimensional.dim_support_case c LEFT JOIN (SELECT case_id,
    arg_max(work_order_id, logged_at) AS latest FROM dimensional.dim_work_order
    WHERE case_id IS NOT NULL GROUP BY 1) w USING (case_id);

-- @ dimensional.yaml
-- > The technician who rang the customer back {because nobody of the pod was in}; empty on every
--   other case.
SELECT count(*) > 0 AND count(*) FILTER (WHERE EXISTS (FROM worked w WHERE w.team = c.pod
  AND c.opened_at BETWEEN w.starts_at AND w.ends_at)) = 0
FROM dimensional.dim_support_case c WHERE on_call_technician_id IS NOT NULL;

-- @ dimensional.yaml
-- > {A case nobody has got to yet, or that the customer gave up on, may have none}.
SELECT count(*) > 0 AND bool_and(status IN ('case_opened', 'waiting_for_agent', 'customer_gave_up'))
FROM dimensional.dim_support_case ANTI JOIN dimensional.fact_case_event USING (case_id);

-- @ dimensional.yaml
-- > The support case it is about; {empty on every other conversation}.
SELECT bool_and((case_id IS NOT NULL) = (kind IN ('ticket', 'phone_call')))
FROM dimensional.dim_conversation;

-- @ dimensional.yaml
-- > The technician's job it is about; {empty on every other conversation}.
SELECT bool_and((work_order_id IS NOT NULL) = (kind = 'radio')) FROM dimensional.dim_conversation;

-- @ dimensional.yaml
-- > The bill it reminds the customer of; {empty on every other conversation}.
SELECT bool_and((k.invoice_id IS NOT NULL) = (r.conversation_id IS NOT NULL))
FROM dimensional.dim_conversation k LEFT JOIN (SELECT DISTINCT conversation_id
  FROM dimensional.fact_reminder) r USING (conversation_id);

-- @ dimensional.yaml
-- > The quote it carries; {empty on every other conversation}.
SELECT bool_and((k.quote_id IS NOT NULL) = (q.conversation_id IS NOT NULL))
FROM dimensional.dim_conversation k LEFT JOIN dimensional.dim_quote q USING (conversation_id);

-- @ dimensional.yaml
-- > The order that sold it; {empty on machines that stood there before} {}.
SELECT bool_and((order_id IS NULL) = (installed_at < '2025-10-01')),
  (SELECT min(created_at)::DATE FROM source.old_site_cards)
FROM dimensional.dim_equipment;

-- @ dimensional.yaml
-- > The latest service plan on it, {in force or run out}; {empty when there never was one}.
SELECT bool_or(p.status = 'in_force') AND bool_or(p.status = 'run_out'),
  bool_and(e.service_plan_id IS NOT DISTINCT FROM l.latest)
FROM dimensional.dim_equipment e
LEFT JOIN dimensional.dim_service_plan p ON p.service_plan_id = e.service_plan_id
LEFT JOIN (SELECT equipment_id, arg_max(service_plan_id, started_at) AS latest
  FROM dimensional.dim_service_plan GROUP BY 1) l ON l.equipment_id = e.equipment_id;

-- @ dimensional.yaml
-- > A new plan is sold on an order and billed with it; {there is no bill for its renewal}.
-- The bills with a plan on them are the plans' own first orders'.
SELECT count(*) = 0 FROM dimensional.fact_invoice_line l
JOIN dimensional.dim_product p USING (product_id)
JOIN dimensional.dim_product_category c USING (product_category_id)
ANTI JOIN dimensional.dim_service_plan s ON s.order_id = l.order_id
WHERE c.name = 'Service plans';

-- @ dimensional.yaml
-- > The machine it covers; {empty while the customer has none of that kind without a plan}.
-- A plan bought with its machine waits for the machine: at the end of the data none waits.
SELECT bool_or(json_extract_string(changes, '$.equipment_id[1]') IS NULL)
  AND (SELECT count(*) = 0 FROM dimensional.dim_service_plan WHERE equipment_id IS NULL)
FROM source.versions WHERE item_type = 'service_plan' AND event = 'create';

-- @ dimensional.yaml
-- > The order that sold it; {empty on a plan from before} {}.
SELECT bool_and((order_id IS NULL) = (started_at < '2025-10-01')),
  (SELECT min(created_at)::DATE FROM source.old_site_cards)
FROM dimensional.dim_service_plan;

-- @ dimensional.yaml, source.yaml, base.yaml
-- > When cover began. {It comes up for renewal on the same day of the year}.
SELECT count(*) > 0 AND bool_and(strftime(e.occurred_at, '%m-%d') = strftime(p.started_at, '%m-%d'))
FROM edits e JOIN source.service_plans p ON p.id::VARCHAR = e.item_id
WHERE e.item_type = 'service_plan' AND e.key = 'status' AND e.new = 'up_for_renewal';

-- @ dimensional.yaml
-- > or its yearly check, as it stands at the end of the data. {There is no bill for a job}.
SELECT count(*) = 0 FROM dimensional.fact_invoice_line b ANTI JOIN dimensional.fact_order_line o
  ON o.order_id = b.order_id AND o.line_number = b.line_number;

-- @ dimensional.yaml
-- > When the customer was told a technician would be there at the latest. {It moves when a missing
--   part comes in}, so this is the last promise.
-- The first promise is set as the job is written up; it is moved only on a job that waited for a part.
SELECT count(*) > 0 AND bool_and(w.needs_product_id IS NOT NULL)
FROM (SELECT item_id FROM edits WHERE item_type = 'work_order' AND key = 'promised_by'
  GROUP BY 1 HAVING count(*) > 1) e
JOIN dimensional.dim_work_order w ON w.work_order_id::VARCHAR = e.item_id;

-- @ source.yaml, base.yaml
-- > When the customer was told a technician would be there at the latest: {the time the dispatch
--   policy gives, from the day it was written up} or the day a missing part came in. {Over the
--   mountains every job but a priority one is promised as one that can wait}.
WITH first AS (
  SELECT w.priority, c.drive_time_band = 'over_the_mountains' AS far,
    round(epoch(e.promise - w.logged_at) / 86400) AS days,
    CASE WHEN w.priority = 'priority' THEN p.priority_arrival_target_days
      WHEN w.priority = 'normal' AND c.drive_time_band <> 'over_the_mountains'
        THEN p.normal_arrival_target_days
      ELSE p.low_arrival_target_days END AS window_days
  FROM (SELECT item_id, arg_min(new::TIMESTAMP, occurred_at) AS promise FROM edits
    WHERE item_type = 'work_order' AND key = 'promised_by' GROUP BY 1) e
  JOIN dimensional.dim_work_order w ON w.work_order_id::VARCHAR = e.item_id
  JOIN dimensional.dim_equipment q USING (equipment_id)
  JOIN dimensional.dim_place s ON s.place_id = q.site_id
  JOIN dimensional.dim_city c ON c.city_id = s.city_id
  JOIN dimensional.dim_policy p ON p.name = 'Dispatch policy' AND p.valid_from <= w.logged_at
    AND (w.logged_at < p.valid_to OR p.valid_to IS NULL)
)
SELECT bool_and(days = window_days) FILTER (WHERE NOT far),
  bool_and(days = window_days) FILTER (WHERE far) AND count(*) FILTER (WHERE far) > 0
FROM first;

-- @ source.yaml, base.yaml
-- > Whether the box being picked and packed holds {only part of the order, because the rest is out of
--   stock}. {It turns false once that box is packed}; {while the rest is on its way, `status` says
--   awaiting_stock}.
WITH flips AS (
  SELECT f.item_id, f.new, s.old AS from_status, s.new AS to_status
  FROM edits f LEFT JOIN edits s
    ON s.item_type = 'order' AND s.key = 'status' AND s.item_id = f.item_id AND s.occurred_at = f.occurred_at
  WHERE f.item_type = 'order' AND f.key = 'is_partial_shipment'
)
SELECT
  (SELECT bool_and(back_ordered > 0 AND back_ordered < lines) FROM (
    SELECT order_id, count(*) AS lines, count(*) FILTER (WHERE back_ordered) AS back_ordered
    FROM source.order_lines WHERE order_id IN (SELECT item_id FROM flips) GROUP BY 1)),
  bool_and(from_status = 'packed') FILTER (WHERE new = 'false'),
  bool_and(to_status = 'awaiting_stock') FILTER (WHERE new = 'false')
FROM flips;

-- @ dimensional.yaml
-- > {those of the machine's own territory, or of the next one when they cannot get to it in time}
SELECT bool_and(w.assigned_team IN (t.field_team, t.next_team))
FROM dimensional.dim_work_order w JOIN dimensional.dim_equipment q USING (equipment_id)
JOIN dimensional.dim_place s ON s.place_id = q.site_id
JOIN dimensional.dim_city c ON c.city_id = s.city_id
JOIN source.territories t ON t.id = c.territory_id;

-- @ dimensional.yaml
-- > {empty when nobody was on the desk}, and {until a technician sets out}.
SELECT bool_and(NOT EXISTS (FROM dimensional.fact_work_order_status s JOIN worked d
    ON d.team = 'dispatch_desk' AND s.began_at BETWEEN d.starts_at AND d.ends_at
    WHERE s.work_order_id = w.work_order_id AND s.status = 'truck_en_route')),
  (SELECT count(*) > 0 AND bool_and(o.dispatcher_id IS NULL) FROM dimensional.dim_work_order o
    WHERE NOT EXISTS (FROM dimensional.fact_work_order_status s
      WHERE s.work_order_id = o.work_order_id AND s.status = 'truck_en_route'))
FROM dimensional.dim_work_order w WHERE dispatcher_id IS NULL;

-- @ dimensional.yaml
-- > The part that was not on the truck and had to be ordered for a second visit; {empty when there
--   was none}.
SELECT bool_and((w.needs_product_id IS NOT NULL) = coalesce(v.short, false))
FROM dimensional.dim_work_order w LEFT JOIN (SELECT work_order_id,
  bool_or(outcome = 'part_needed') AS short FROM dimensional.fact_visit GROUP BY 1) v
  USING (work_order_id);

-- @ dimensional.yaml
-- > {Most jobs take one}; {a job that lacked a part, or was cut short, takes another}.
SELECT (SELECT count(*) FILTER (WHERE visits = 1) > 0.8 * count(*) FROM calls),
  (SELECT bool_and(v.outcome IN ('part_needed', 'cut_short')) FROM dimensional.fact_visit v
    JOIN calls c USING (work_order_id) WHERE v.visit_number < c.visits);

-- @ dimensional.yaml
-- > the bridge between jobs and products. {There is no bill for it}.
SELECT count(*) = 0 FROM dimensional.fact_invoice_line b ANTI JOIN dimensional.fact_order_line o
  ON o.order_id = b.order_id AND o.line_number = b.line_number AND o.product_id = b.product_id;

-- @ dimensional.yaml
-- > The place it is in now: a key to this same table. {Empty on a place that stands on its own}.
SELECT bool_and((inside_place_id IS NULL) = (kind IN ('site', 'road', 'campus', 'depot')))
FROM dimensional.dim_place;

-- @ dimensional.yaml
-- > empty on {Cascade's own, the carrier's and the roads}, and on {a business's that is not a
--   customer}.
SELECT bool_and(account_id IS NULL) FILTER (WHERE operator IN ('Cascade Coffee Supply',
    'The parcel carrier', 'Nobody')),
  bool_and((account_id IS NULL) = (operator NOT IN (SELECT name FROM dimensional.dim_account)))
FROM dimensional.dim_place;

-- @ source.yaml, base.yaml
-- > The truck as a place people and parts can be in; {that place's inside_place_id in places says
--   where the truck is}.
SELECT bool_and(p.kind = 'truck' AND i.id IS NOT NULL) FROM source.trucks t
JOIN source.places p ON p.id = t.place_id LEFT JOIN source.places i ON i.id = p.inside_place_id;

-- ---- People and time ---------------------------------------------------------------------------

-- @ dimensional.yaml
-- > {A box that is packed twice}, or an order in {} boxes, {has more than one of each}.
SELECT count(*) FILTER (WHERE packs > boxes) > 0,
  mode(boxes) FILTER (WHERE boxes > 1),
  bool_and(packs > 1 AND picks > 1) FILTER (WHERE boxes > 1)
FROM (SELECT order_id, count(*) FILTER (WHERE task = 'pack') AS packs,
    count(*) FILTER (WHERE task = 'pick') AS picks
  FROM dimensional.fact_warehouse_task GROUP BY 1)
JOIN (SELECT order_id, count(*) AS boxes FROM dimensional.fact_shipment GROUP BY 1) USING (order_id);

-- @ dimensional.yaml
-- > {Only orders}: cases and jobs in hand have tables of their own.
SELECT count(order_id) = count(*) FROM dimensional.fact_warehouse_task;

-- @ dimensional.yaml
-- > {Only jobs}: cases and orders in hand have tables of their own.
SELECT count(work_order_id) = count(*) FROM dimensional.fact_job_assignment;

-- @ dimensional.yaml
-- > Who came in; {empty when nobody did}.
SELECT bool_and((stand_in_employee_id IS NOT NULL) = (outcome = 'covered'))
FROM dimensional.fact_shift_cover;

-- @ dimensional.yaml
-- > One person's pay for one {}-week pay period.
SELECT median(epoch(next - paid_at)) / 604800
FROM (SELECT paid_at, lead(paid_at) OVER (ORDER BY paid_at) AS next
  FROM (SELECT DISTINCT paid_at FROM dimensional.fact_payslip));

-- @ dimensional.yaml, source.yaml, base.yaml
-- > {Ordinary pay for the period}
-- Two weeks' pay of the person; no payslip is without it.
SELECT bool_and(base_pay_cents > 0 AND base_pay_cents = biweekly_pay_cents)
FROM dimensional.fact_payslip JOIN dimensional.dim_employee USING (employee_id);

-- @ dimensional.yaml
-- > Extra for overtime, in cents, {at a flat rate for every hour begun}.
-- What has been paid and what is still due, over the hours begun: one rate for everybody.
SELECT count(DISTINCT rate) = 1 AND (SELECT bool_and(hours_paid
    = ceil(epoch(ended_at - began_at) / 3600)) FROM dimensional.fact_overtime)
FROM (SELECT (coalesce(p.paid, 0) + e.overtime_pay_due_cents) / o.hours AS rate
  FROM (SELECT employee_id, sum(hours_paid) AS hours FROM dimensional.fact_overtime GROUP BY 1) o
  JOIN source.employees e ON e.id = o.employee_id
  LEFT JOIN (SELECT employee_id, sum(overtime_pay_cents) AS paid FROM dimensional.fact_payslip
    GROUP BY 1) p ON p.employee_id = o.employee_id);

-- @ dimensional.yaml
-- > {A roster that was drawn up anew has a row for each version, under the same name}.
SELECT bool_and(n = versions) AND max(versions) > 1
FROM (SELECT roster, name, count(DISTINCT roster_version) AS n
  FROM dimensional.dim_shift_pattern GROUP BY ALL)
JOIN (SELECT roster, count(DISTINCT roster_version) AS versions
  FROM dimensional.dim_shift_pattern GROUP BY 1) USING (roster);

-- @ dimensional.yaml
-- > Not unique: {a seat has one row in each version of its roster}.
SELECT count(*) = count(DISTINCT (name, roster_version))
  AND count(*) > count(DISTINCT name)
FROM dimensional.dim_shift_pattern;

-- @ dimensional.yaml
-- > {held once its time has come}, whether anybody worked it or not; {scheduled on the shifts after
--   the data ends}. {No shift here was cancelled}.
SELECT bool_and(starts_at < '2027-01-01') FILTER (WHERE status = 'held'),
  bool_and(starts_at >= '2027-01-01') FILTER (WHERE status = 'scheduled'),
  bool_and(status IN ('held', 'scheduled'))
FROM dimensional.fact_shift;

-- @ source.yaml, base.yaml
-- > {The day it is no longer in force}.
SELECT bool_and(in_force_to = next) FROM (SELECT in_force_to,
  lead(in_force_from) OVER (PARTITION BY name ORDER BY in_force_from) AS next FROM source.rosters)
WHERE next IS NOT NULL;

-- @ base.yaml
-- > When the account came into these books: {} {for every customer from before}; {opened_at has the
--   real date}.
SELECT min(opened_in_books_at)::DATE,
  bool_and((opened_in_books_at = '2025-10-01') = (won_by_opportunity_id IS NULL)),
  bool_and(opened_at < opened_in_books_at) FILTER (WHERE won_by_opportunity_id IS NULL)
FROM base.accounts;

-- @ base.yaml
-- > The order that was being taken down; {the same as `order_id`}.
SELECT bool_and(written_for_order_id = order_id) FROM base.order_lines;

-- @ base.yaml
-- > The customer whose payment run it was; {the same as `account_id`}.
SELECT bool_and(sent_by_account_id = account_id) FROM base.payments;

-- @ base.yaml
-- > The conversation that began with them in it, {the same as `conversation_id`; empty if they
--   joined in some other way}.
SELECT bool_and(opened_with_conversation_id = conversation_id
    OR opened_with_conversation_id IS NULL)
  AND bool_or(opened_with_conversation_id IS NULL)
FROM base.conversation_members;

-- @ base.yaml
-- > When {the latest shift of their seat} was to begin; {empty until there is one}.
WITH latest AS (
  SELECT r.employee_id, max(s.starts_at) AS starts_at
  FROM dimensional.fact_roster_assignment r JOIN dimensional.fact_shift s USING (shift_pattern_id)
  WHERE s.status = 'held' AND s.starts_at >= r.assigned_at
    AND (r.status = 'active' OR s.starts_at < r.last_changed_at)
  GROUP BY 1
)
SELECT bool_and(e.shift_began_at = l.starts_at) FILTER (WHERE l.starts_at IS NOT NULL),
  bool_and(e.shift_began_at IS NULL) FILTER (WHERE l.starts_at IS NULL)
FROM base.employees e LEFT JOIN latest l ON l.employee_id = e.id;

-- @ base.yaml
-- > Who runs it, where that is written down; {empty on every row here}.
SELECT (SELECT count(operator_id) FROM base.shifts)
  + (SELECT count(operator_id) FROM base.shift_patterns) = 0;

-- @ base.yaml
-- > Who took it over; {empty on every row here}: {shift_covers has who stood in}.
SELECT count(covered_by_id) = 0,
  (SELECT count(stand_in_employee_id) > 0 FROM base.shift_covers)
FROM base.shifts;

-- @ base.yaml
-- > In which order the work is taken: {the most urgent first (priority) or as it came (fifo)}.
SELECT list_sort(list(DISTINCT discipline)) = ['fifo', 'priority'] FROM base.work_queues;

-- @ README.md
-- no query: how the pages divide the tables and the course, not what the data holds
-- > in five levels. Seven make a tidy star
-- > the seven tables to start with, the five levels and what each adds

-- @ README-overlay.md
-- no query: how the page divides the tables and the course, not what the data holds
-- > Start with seven tables
-- > Seven of them are a complete, tidy star
-- > A second, on three.
-- > Five levels
-- > 1 First queries
-- > the seven above
-- > 2 The sales floor
-- > 3 The sales mart
-- > 4 Processes
-- > 5 The whole company
-- > Questions to try, two for each level. None of the answers is on this page.
-- > Which ten products brought in the most money? Which customers never placed an order?

-- @ README-traps.md
-- no query: how the page counts and names its traps, not what the data holds
-- > Six ways to get it wrong
-- > 1. "The latest value" that skips empty ones.
-- > 2. An `ASOF` join, on an older DuckDB.
-- > 3. Dropping the empty rows before a window function.
-- > 4. Going through the customer for the representative of an order.
-- > 5. An inner join to the representative.
-- > 6. Asking today's column about the past.
-- > One table, two meanings.

-- @ README-traps.md
-- no query: what DuckDB's versions answer, which no export shows
-- > DuckDB 1.3 answers with the old representative when the table on the left is small; DuckDB 1.4
--   is right. A join on both ends of the period is right on every version and in every database

-- @ README-overlay.md
-- no query: a dollar is a hundred cents
-- > Amounts are whole cents, so divide by 100 for dollars
