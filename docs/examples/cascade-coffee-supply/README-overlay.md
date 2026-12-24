## overview

Cascade Coffee Supply sells coffee equipment, parts and cups to about 600
cafés, roasters, bakeries, hotels and offices across Oregon and southwest
Washington. It installs and repairs the machines it sells, helps when something goes
wrong, sends its bills on account, and has a staff of sixty or so. This warehouse holds fifteen months of that, from 2025-10-01 to
the end of 2026: every order, bill, payment, support case, technician's job,
shift and payslip, in one place, about the same customers and the same people.

The business, its people and its customers are invented. The cities are real.

### Start with seven tables

There are 56 tables here, and nobody needs 56 tables on the first day. Seven
of them are a complete, tidy star, and everything a first course in SQL asks
for can be asked of them:

| Table | One row for each |
|---|---|
| `dim_account` | customer |
| `dim_city`, `dim_territory` | city, and the sales territory it is in |
| `dim_product`, `dim_product_category` | thing in the catalog, and the section it is in |
| `dim_order` | order, with its amount |
| `fact_order_line` | product on an order: how many, at what price |

The first line of each query names the file it runs on: `dimensional.yaml` is this warehouse.

A first question, on one table. How many customers are there of each kind?

```sql
-- on the dimensional.yaml export
SELECT account_type, count(*) AS customers
FROM dim_account
GROUP BY account_type
ORDER BY customers DESC;
```

Result:

| account_type | customers |
|---|---:|
| café | 367 |
| bakery-café | 93 |
| hotel-restaurant | 59 |
| roaster | 51 |
| office-campus | 37 |

A second, on three. Every customer is in a city and every city in a
territory:

```sql
-- on the dimensional.yaml export
SELECT t.name AS territory, count(*) AS customers
FROM dim_account a
JOIN dim_city c ON c.city_id = a.city_id
JOIN dim_territory t ON t.territory_id = c.territory_id
GROUP BY t.name
ORDER BY customers DESC;
```

Result:

| territory | customers |
|---|---:|
| Metro | 301 |
| Valley | 149 |
| Central & South | 105 |
| Coast & Gorge | 52 |

And one order as it stands on paper. Amounts are whole
cents, so divide by 100 for dollars:

```sql
-- on the dimensional.yaml export
SELECT l.line_number, p.name AS product, l.quantity,
       l.unit_price_cents / 100 AS price, l.line_amount_cents / 100 AS amount
FROM fact_order_line l
JOIN dim_product p ON p.product_id = l.product_id
WHERE l.order_id = 'SO-222767'
ORDER BY l.line_number;
```

Result:

| line_number | product | quantity | price | amount |
|---:|---|---:|---:|---:|
| 1 | Paper hot cup, 12 oz, case of 1,000 | 2 | 88 | 176 |
| 2 | Four-cup carrier, case of 300 | 3 | 57 | 171 |
| 3 | Sanitizer tablets, 150 count | 1 | 12 | 12 |

When these feel easy, take the next level.

### Five levels

Each level adds tables to the ones before it. A table you know may have a key
to one you have not met: leave that column alone until its level comes.

| Level | What you practice | Tables it adds | Columns to leave for later |
|---|---|---|---|
| 1 First queries | `SELECT`, filters, simple joins, sums | the seven above | in `dim_order` and `dim_account`: the keys to people, quotes and sites |
| 2 The sales floor | joins over many tables, window functions, funnels | `dim_employee`, `dim_contact`, `dim_opportunity`, `dim_quote`, `fact_opportunity_stage` | `equipment_id` in `dim_opportunity`, `conversation_id` in `dim_quote` |
| 3 The sales mart | dimensional modeling, slowly changing dimensions, a calendar | `dim_date`, `dim_product_price`, `dim_account_terms`, `fact_account_owner`, `dim_policy` | |
| 4 Processes | what a plain star does not hold: accumulating snapshots, events, bridges | orders on their way: `fact_order_status`, `fact_credit_hold`, `fact_shipment`, `fact_shipment_status`, `fact_return`. Money: `dim_invoice`, `fact_invoice_line`, `fact_invoice_status`, `dim_payment`, `fact_payment_application`, `fact_credit_note`, `fact_statement`, `fact_reminder`, `fact_account_standing`. Support: `dim_support_case`, `fact_case_event`, `fact_case_status`, `fact_case_assignment`, `dim_conversation` | in `dim_support_case`: the keys to machines, jobs and technicians. Cases about an order have an `order_id`; leave the others |
| 5 The whole company | joins across departments, calendars, capacity | machines and jobs: `dim_equipment`, `fact_equipment_status`, `dim_service_plan`, `dim_work_order`, `fact_work_order_status`, `fact_visit`, `fact_part_used`, `fact_job_assignment`, `dim_truck`, `dim_place`. People: `fact_warehouse_task`, `fact_absence`, `fact_shift_cover`, `fact_overtime`, `fact_payslip`, `fact_vacancy`, `dim_shift_pattern`, `fact_shift`, `fact_roster_assignment`, `fact_finance_run` | |

Questions to try, two for each level. None of the answers is on this page.

1. Which ten products brought in the most money? Which customers never
   placed an order?
2. Of the opportunities that got a quote, how many were won, by representative?
   How long does each stage take?
3. What did each customer's tier say on the day of each order? Who looked
   after a given customer on a given day?
4. How many days pass from an order to its last box, its bill and its last
   payment? How many cases got their first answer within the target that stood
   when they were opened?
5. How many repairs were done in one visit? In which weeks did the technicians
   miss the most shifts, and what did it do to the jobs?

### How the tables are named

- A `dim_` table has one row for a **thing**: a customer, a product, and also
  an order, a bill, a case or a job, as it stands at the end of the data. The
  facts point at it by its key. Many warehouses would call orders, invoices,
  payments and quotes facts; here they are dimensions because a `dim_` table
  has one row a thing, and each of them is one thing whose status changes,
  with its lines, steps and payments in the facts that point at it.
- A `fact_` table has one row for something that **happened** to those things:
  a line, a payment to a bill, a visit, a shift.
- `dim_product_price`, `dim_account_terms` and `dim_policy` keep **versions**: one row for each
  stretch in which nothing changed, `valid_from` to `valid_to`.
- A table ending in `_status` or `_stage` is a **process**: one row for each
  step of each order, case or job, `began_at` to `ended_at`.
- `_cents` is money in whole cents. `_at`, `_from` and `_to` are Portland
  local time, without a zone, so the difference of two of them is an hour off
  when a change of the clock falls between: for 3,676 of the 18,392 bills,
  `dim_invoice.due_at` less `issued_at` is an hour more or less than the
  customer's terms (30 days reads 29 days 23 hours across November's change).
  `_date_key` joins `dim_date.date_key`. `_ns` is a length of time in
  nanoseconds.

### Reading a process

An order goes through ten steps or more, over weeks or months. Here is one that
went in two boxes, because part of it was out of stock:

```sql
-- on the dimensional.yaml export
SELECT status,
       strftime(began_at, '%Y-%m-%d %H:%M') AS began,
       round(epoch(ended_at - began_at) / 3600, 1) AS hours
FROM fact_order_status
WHERE order_id = 'SO-222767'
ORDER BY began_at;
```

Result:

| status | began | hours |
|---|---|---:|
| added_up | 2026-02-09 07:24 | 0 |
| credit_checked | 2026-02-09 07:25 | 0.4 |
| picking | 2026-02-09 07:49 | 0.4 |
| picked | 2026-02-09 08:14 | 0.1 |
| being_packed | 2026-02-09 08:20 | 0.3 |
| packed | 2026-02-09 08:36 | 0 |
| awaiting_stock | 2026-02-09 08:37 | 195.9 |
| released_to_warehouse | 2026-02-17 12:29 | 0.6 |
| picking | 2026-02-17 13:08 | 0.5 |
| being_packed | 2026-02-17 13:35 | 0.2 |
| packed | 2026-02-17 13:48 | 18.9 |
| out_for_delivery | 2026-02-18 08:41 | 3.2 |
| delivered | 2026-02-18 11:54 | 2.6 |
| invoiced | 2026-02-18 14:28 | 37.8 |
| awaiting_payment | 2026-02-20 04:13 | 486.5 |
| paid | 2026-03-12 10:41 | NULL |

The last status never ends, so its hours are empty. `picking`, `being_packed` and
`packed` come twice: take the first or the last on purpose, never by chance.

A report about orders wants the opposite shape: one row an order and a column
a milestone, some empty until the day comes. That is an accumulating snapshot,
and it is yours to build:

```sql
-- on the dimensional.yaml export
SELECT o.order_id,
       strftime(o.placed_at, '%m-%d') AS placed,
       strftime(min(s.began_at) FILTER (WHERE s.status = 'picking'), '%m-%d') AS first_picked,
       strftime(max(s.began_at) FILTER (WHERE s.status = 'out_for_delivery'), '%m-%d') AS last_box_left,
       strftime(max(s.began_at) FILTER (WHERE s.status = 'delivered'), '%m-%d') AS all_there,
       strftime(max(s.began_at) FILTER (WHERE s.status = 'paid'), '%m-%d') AS paid
FROM dim_order o
JOIN fact_order_status s ON s.order_id = o.order_id
WHERE o.order_id IN ('SO-222766', 'SO-222767', 'SO-222768')
GROUP BY o.order_id, o.placed_at
ORDER BY o.order_id;
```

Result:

| order_id | placed | first_picked | last_box_left | all_there | paid |
|---|---|---|---|---|---|
| SO-222766 | 02-09 | 02-09 | 02-09 | 02-10 | 02-24 |
| SO-222767 | 02-09 | 02-09 | 02-18 | 02-18 | 03-12 |
| SO-222768 | 02-09 | 02-09 | 02-09 | 02-10 | 04-07 |

The funnel, the bills, the cases, the jobs, the machines and the boxes have the same
kind of table, and it reads the same way.

A repair crosses two departments, support and field service. This follows one from
the customer's call to the part that was fitted:

```sql
-- on the dimensional.yaml export
SELECT c.case_id, a.name AS customer, m.name AS machine, v.visit_number AS visit,
       e.name AS technician, v.outcome, p.name AS part
FROM dim_support_case c
JOIN dim_account a ON a.account_id = c.account_id
JOIN dim_equipment q ON q.equipment_id = c.equipment_id
JOIN dim_product m ON m.product_id = q.product_id
JOIN dim_work_order w ON w.case_id = c.case_id
JOIN fact_visit v ON v.work_order_id = w.work_order_id
JOIN dim_employee e ON e.employee_id = v.technician_id
LEFT JOIN fact_part_used u ON u.work_order_id = w.work_order_id AND v.outcome = 'done'
LEFT JOIN dim_product p ON p.product_id = u.product_id
WHERE c.case_id = 'CS-031381'
ORDER BY v.visit_number;
```

Result:

| case_id | customer | machine | visit | technician | outcome | part |
|---|---|---|---:|---|---|---|
| CS-031381 | Basalt & Bean | Dunmere Works two-group | 1 | Carmen Villasenor | part_needed | NULL |
| CS-031381 | Basalt & Bean | Dunmere Works two-group | 2 | Nate Ostrander | done | Group head gasket, 8.5 mm |

### When a value is emptied

Most columns here fill up and stay filled. Two facts of this company end, and the
data says so by emptying the value again. A third is empty from the start, on an
order placed while its customer has no representative:

- **A customer without a representative.** When a representative leaves, their
  customers have nobody until a colleague takes them over, usually some two and a
  half days, over a weekend. Once an account is closed, nobody looks after it any more.
- **An order without a representative.** An order placed in those days names
  nobody in `dim_order.sales_rep_id`, and stays that way.
- **A hold that is over.** `dim_order.hold_reason` says why an order is held, and
  only while it is held.

An empty cell of these is an answer: *nobody*, *not held*. It is not a value
somebody forgot, and functions made to skip gaps give wrong answers here. In
`fact_account_owner` such a period has a row of its own:

```sql
-- on the dimensional.yaml export
SELECT o.account_id, e.name AS representative,
       strftime(o.owned_from, '%Y-%m-%d %H:%M') AS owned_from,
       strftime(o.owned_to, '%Y-%m-%d %H:%M') AS owned_to
FROM fact_account_owner o
LEFT JOIN dim_employee e ON e.employee_id = o.employee_id
WHERE o.account_id = 'C-1559'
ORDER BY o.owned_from;
```

Result:

| account_id | representative | owned_from | owned_to |
|---|---|---|---|
| C-1559 | Marcus Tillery | 2026-07-08 10:10 | 2026-09-11 23:30 |
| C-1559 | NULL | 2026-09-11 23:30 | 2026-09-14 09:59 |
| C-1559 | Heather Stroud | 2026-09-14 09:59 | 2026-11-16 10:42 |
| C-1559 | Piotr Zielonka | 2026-11-16 10:42 | NULL |

Six ways to get it wrong, each with the query that gets it right.

**1. "The latest value" that skips empty ones.** `arg_max`, `max_by` and
`last_value(... IGNORE NULLS)` pass over the empty period and give a representative
to customers who have none. The row whose period holds the instant is right:

```sql
-- on the dimensional.yaml export
WITH skips AS (
    SELECT account_id, arg_max(employee_id, owned_from) AS employee_id
    FROM fact_account_owner
    GROUP BY account_id
), holds AS (
    SELECT account_id, employee_id
    FROM fact_account_owner
    WHERE owned_to IS NULL
)
SELECT 'arg_max' AS query, count(*) FILTER (WHERE employee_id IS NULL) AS without_a_representative FROM skips
UNION ALL
SELECT 'the period that has not ended', count(*) FILTER (WHERE employee_id IS NULL) FROM holds;
```

Result:

| query | without_a_representative |
|---|---:|
| arg_max | 0 |
| the period that has not ended | 10 |

**2. An `ASOF` join, on an older DuckDB.** At noon on Saturday 2026-09-12 nobody
looked after customer C-1559. DuckDB 1.3 answers with the old representative when the table
on the left is small; DuckDB 1.4 is right. A join on both ends of the
period is right on every version and in every database:

```sql
-- on the dimensional.yaml export
WITH asked AS (
    SELECT 'C-1559' AS account_id, TIMESTAMP '2026-09-12 12:00:00' AS asked_at
)
SELECT a.account_id, o.owned_from IS NOT NULL AS period_found, o.employee_id
FROM asked a
LEFT JOIN fact_account_owner o
       ON o.account_id = a.account_id
      AND o.owned_from <= a.asked_at
      AND (a.asked_at < o.owned_to OR o.owned_to IS NULL);
```

Result:

| account_id | period_found | employee_id |
|---|---|---|
| C-1559 | true | NULL |

**3. Dropping the empty rows before a window function.** Without them, `LEAD`
runs each representative's time on to the next one's start, through the days
nobody was there. Let the window see every row, or use `owned_to`, and filter
afterwards:

```sql
-- on the dimensional.yaml export
WITH dropped AS (
    SELECT account_id, owned_from,
           lead(owned_from) OVER (PARTITION BY account_id ORDER BY owned_from) AS next_from
    FROM fact_account_owner
    WHERE employee_id IS NOT NULL
)
SELECT count(*) AS periods_too_long,
       round(sum(epoch(d.next_from - o.owned_to)) / 86400) AS days_too_many
FROM dropped d
JOIN fact_account_owner o USING (account_id, owned_from)
WHERE d.next_from > o.owned_to;
```

Result:

| periods_too_long | days_too_many |
|---:|---:|
| 134 | 392 |

**4. Going through the customer for the representative of an order.**
`dim_account.sales_rep_id` is who looks after the customer now. For a closed account that is
nobody, and its orders of last year lose theirs too. The order has its own:

```sql
-- on the dimensional.yaml export
SELECT count(*) FILTER (WHERE a.sales_rep_id IS NULL) AS nobody_by_the_customer,
       count(*) FILTER (WHERE o.sales_rep_id IS NULL) AS nobody_by_the_order,
       count(*) FILTER (WHERE a.sales_rep_id <> o.sales_rep_id) AS somebody_else
FROM dim_order o
JOIN dim_account a ON a.account_id = o.account_id;
```

Result:

| nobody_by_the_customer | nobody_by_the_order | somebody_else |
|---:|---:|---:|
| 227 | 20 | 2,586 |

**5. An inner join to the representative.** It drops the orders without
one, and the lines of the report no longer add up to its total. Keep a line for
them:

```sql
-- on the dimensional.yaml export
SELECT coalesce(e.name, 'nobody') AS representative, count(*) AS orders
FROM dim_order o
LEFT JOIN dim_employee e ON e.employee_id = o.sales_rep_id
GROUP BY ALL
ORDER BY orders
LIMIT 3;
```

Result:

| representative | orders |
|---|---:|
| Tobias Renner | 4 |
| nobody | 20 |
| Luis Carranza | 82 |

**6. Asking today's column about the past.** `dim_order.hold_reason` is filled on
the orders held now. Every hold there ever was is in `fact_credit_hold`:

```sql
-- on the dimensional.yaml export
SELECT (SELECT count(*) FROM dim_order WHERE hold_reason IS NOT NULL) AS held_now,
       (SELECT count(*) FROM fact_credit_hold) AS holds,
       (SELECT count(*) FROM fact_credit_hold WHERE held_to IS NOT NULL) AS over_again;
```

Result:

| held_now | holds | over_again |
|---:|---:|---:|
| 5 | 345 | 340 |

If you were given a copy of this data with mistakes planted in it, an empty
cell may be either: an answer, or a value somebody lost. The period tables tell
most of them apart, and the list of planted mistakes the rest.

### Other traps

- **A step that took no time has no row.** An order that finds a picker free is
  never seen waiting for one. The average of the waits that have a row is the
  average of those who waited; count the others as zero:

  ```sql
  -- on the dimensional.yaml export
  WITH waits AS (
      SELECT order_id, sum(epoch(ended_at - began_at)) / 3600 AS hours
      FROM fact_order_status
      WHERE status = 'released_to_warehouse' AND ended_at IS NOT NULL
      GROUP BY order_id
  ), picked AS (
      SELECT DISTINCT order_id FROM fact_order_status WHERE status = 'picking'
  )
  SELECT count(*) AS picked_orders, count(w.hours) AS with_a_wait,
         round(avg(w.hours), 1) AS average_of_the_waits,
         round(avg(coalesce(w.hours, 0)), 1) AS average_of_the_orders
  FROM picked p LEFT JOIN waits w USING (order_id);
  ```

  Result:

  | picked_orders | with_a_wait | average_of_the_waits | average_of_the_orders |
  |---:|---:|---:|---:|
  | 18,162 | 10,912 | 5.7 | 3.4 |
- **Three processes in one table.** `fact_invoice_status` follows every bill
  three times: the money (`collection`), its age (`aging`) and the reminders
  (`dunning`). Without `WHERE process = ...` every bill counts three times:

  ```sql
  -- on the dimensional.yaml export
  SELECT process, count(*) AS status_rows, count(DISTINCT invoice_id) AS bills
  FROM fact_invoice_status
  GROUP BY process
  ORDER BY process;
  ```

  Result:

  | process | status_rows | bills |
  |---|---:|---:|
  | aging | 42,394 | 18,392 |
  | collection | 90,553 | 18,392 |
  | dunning | 61,458 | 18,392 |
- **A step can come more than once.** A customer who wants something else gets a
  new quote, so the funnel counts opportunities, not rows:

  ```sql
  -- on the dimensional.yaml export
  SELECT count(*) AS quotes_sent, count(DISTINCT opportunity_id) AS opportunities
  FROM fact_opportunity_stage
  WHERE status = 'quote_sent';
  ```

  Result:

  | quotes_sent | opportunities |
  |---:|---:|
  | 1,238 | 1,008 |
- **A key to a version table finds every version.** Joined on `account_id`
  alone, `dim_account_terms` repeats the orders of each customer whose tier or limit
  changed. Take the version of the day:

  ```sql
  -- on the dimensional.yaml export
  SELECT count(*) AS orders,
         (SELECT count(*) FROM dim_order JOIN dim_account_terms USING (account_id)) AS on_the_key_alone,
         count(t.tier) AS with_the_version_of_the_day
  FROM dim_order o
  LEFT JOIN dim_account_terms t
         ON t.account_id = o.account_id
        AND t.valid_from <= o.placed_at
        AND (o.placed_at < t.valid_to OR t.valid_to IS NULL);
  ```

  Result:

  | orders | on_the_key_alone | with_the_version_of_the_day |
  |---:|---:|---:|
  | 18,243 | 20,310 | 18,243 |

  The same goes for `dim_policy`: judge a case or a bill by the policy that stood
  that day, not by the one that stands now. A target in it is a length of time and
  no more: whether nights and weekends count is not written down, so decide, and
  say which you took.
- **Payments and bills are many to many.** One payment covers several bills
  and one bill may take two payments. `dim_payment.amount_cents` is the whole
  payment, so joined to its bills it counts once for each of them. Behind that
  join, add up `fact_payment_application.amount_applied_cents`:

  ```sql
  -- on the dimensional.yaml export
  SELECT (SELECT sum(amount_cents) FROM dim_payment) / 100 AS paid,
         sum(p.amount_cents) / 100 AS counted_again,
         sum(x.amount_applied_cents) / 100 AS applied
  FROM fact_payment_application x
  JOIN dim_payment p ON p.payment_id = x.payment_id;
  ```

  Result:

  | paid | counted_again | applied |
  |---:|---:|---:|
  | 9,618,597.5 | 19,532,260.5 | 9,618,597.5 |

  The same happens with `dim_order.amount_cents` behind a join to
  `fact_order_line`: there, add up `line_amount_cents`.
- **What was ordered is not what was billed.** An order that was called off has lines
  and an amount, and no bill; one still in the warehouse has none yet:

  ```sql
  -- on the dimensional.yaml export
  SELECT o.status, count(*) AS orders, sum(o.amount_cents) / 100 AS goods
  FROM dim_order o
  WHERE NOT EXISTS (SELECT 1 FROM dim_invoice i WHERE i.order_id = o.order_id)
  GROUP BY o.status
  ORDER BY orders DESC;
  ```

  Result:

  | status | orders | goods |
  |---|---:|---:|
  | cancelled_before_pick | 73 | 38,217 |
  | awaiting_stock | 24 | 14,408.5 |
  | packed | 8 | 3,977 |
  | on_credit_hold | 5 | 3,998.5 |
  | released_to_warehouse | 3 | 1,458 |
- **Bills from before the data begins** were carried over as one sum. They have an
  amount, but no order and no lines, and an inner join to either loses them:

  ```sql
  -- on the dimensional.yaml export
  SELECT order_id IS NULL AS carried_over, count(*) AS bills, sum(amount_cents) / 100 AS amount
  FROM dim_invoice
  GROUP BY 1
  ORDER BY 1;
  ```

  Result:

  | carried_over | bills | amount |
  |---|---:|---:|
  | false | 18,130 | 11,178,725 |
  | true | 262 | 144,786.5 |
- **An amount here is the settled one.** A customer whose order is too small for
  free delivery may add something to it: one order in eight grows this way in its
  first hour, before anything is picked. These tables have what each order came
  to. The systems this warehouse is filled from recorded the steps as well.
- **One table, two meanings.** `dim_product` has two keys to
  `dim_product_category`, `dim_support_case` three to `dim_employee`, and `dim_employee` and `dim_place` point at
  themselves. Join once for each, under its own alias.
- **The data ends in the middle of things.** On the last day orders are on
  the road, bills are open and cases wait. An empty `ended_at` or `valid_to`
  means "still so on 2026-12-31", and a rate over the last weeks counts
  things that had no time to finish.
- **Clocks change.** Times are Portland's, and the clock goes back an hour on
  2025-11-02 and 2026-11-01 and forward on 2026-03-08. A stretch across one of those
  nights comes out an hour short or long.
- **Lengths of time in `dim_policy` are nanoseconds.** An hour is 3,600,000,000,000
  and a day 86,400,000,000,000, so 30 days of terms are
  `independent_terms_ns / 86400000000000`.
- **One visit is not always a finished job.** A job with a single row in
  `fact_visit` may have ended with the machine beyond repair, or may still wait for a
  part. `fact_visit.outcome` says which.
- **A seat says which team.** `fact_shift_cover` has everybody's missed shifts in one table. Seats
  in `fact_shift_cover.shift_line` begin with their team, `field_` for the
  technicians, and `dim_employee.work_queue` has the team of a person.
- **A shift that is `held` was not always worked.** It says the hour came.
  Who was missing is in `fact_shift_cover`; a seat between two holders has shifts
  and no person.

### What is not here

Repairs, installations, yearly checks and the renewal of service plans are
not billed, and there are no purchases, stock counts, costs or sales tax, so
profit cannot be worked out. Every customer pays the list price, or the price on
its quote. What you can work out is left to you: what a customer owes on a given
day, how long a bill took to be paid, how late a box was. The amounts that are
stored stand on a document: a line, an order, a bill, a payment, a statement's
closing balance, a reminder.
