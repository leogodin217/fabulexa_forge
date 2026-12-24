# Cascade Coffee Supply: the traps in this data, and their answers

This page is for teachers, and for anybody who uses Cascade's data without exercises.
It holds the places where a query runs, looks right and is wrong, with the right one
where a query helps. Every query runs on the warehouse, the export of `dimensional.yaml`. The README
beside that export describes the tables and leaves this page's answers out, because
finding them is what exercises on this data are for. If somebody gave you such
exercises, do them first.

## When a value is emptied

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
one, and the lines of the report no longer add up to its total. The same join from
`dim_account` drops the customers nobody looks after. Keep a line for them:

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

## Other traps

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

  An order that went in two boxes was picked and packed twice: take the first or the
  last on purpose, never by chance. A table with one row an order and a column a
  milestone (an accumulating snapshot) has to choose for each column:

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
  `fact_order_line`: there, add up `line_amount_cents`. And a bill that was paid in
  two parts is there twice behind a join to its payments, with its whole
  `dim_invoice.amount_cents` each time: add up the payments of each bill first, and join
  then.
- **A bill that was written off owes nothing, though it was never paid in full.**
  `dim_invoice.balance_cents` falls when a payment is posted, a credit note is written or
  the bill is written off. So on these bills the amount less what was credited and paid is
  not the balance. On all the others it is:

  ```sql
  -- on the dimensional.yaml export
  WITH credited AS (
      SELECT invoice_id, sum(amount_cents) AS cents FROM fact_credit_note GROUP BY invoice_id
  ), paid AS (
      SELECT invoice_id, sum(amount_applied_cents) AS cents
      FROM fact_payment_application GROUP BY invoice_id
  ), bills AS (
      SELECT i.status = 'written_off' AS written_off, i.balance_cents,
             i.amount_cents - coalesce(c.cents, 0) - coalesce(p.cents, 0) AS left_over
      FROM dim_invoice i
      LEFT JOIN credited c ON c.invoice_id = i.invoice_id
      LEFT JOIN paid p ON p.invoice_id = i.invoice_id
  )
  SELECT written_off, count(*) AS bills, sum(left_over) / 100 AS not_paid_or_credited,
         sum(balance_cents) / 100 AS balance
  FROM bills
  GROUP BY written_off
  ORDER BY written_off;
  ```

  Result:

  | written_off | bills | not_paid_or_credited | balance |
  |---|---:|---:|---:|
  | false | 18,307 | 1,607,077 | 1,607,077 |
  | true | 85 | 41,033.5 | 0 |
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
  nights comes out an hour short or long: for 3,676 of the 18,392 bills,
  `dim_invoice.due_at` less `issued_at` is an hour more or less than the
  customer's terms (30 days reads 29 days 23 hours across November's change).
- **One visit is not always a finished job.** A job with a single row in
  `fact_visit` may have ended with the machine beyond repair, or may still wait for a
  part. `fact_visit.outcome` says which.
- **A seat says which team.** `fact_shift_cover` has everybody's missed shifts in one table. Seats
  in `fact_shift_cover.shift_line` begin with their team, `field_` for the
  technicians, and `dim_employee.work_queue` has the team of a person.
- **A shift that is `held` was not always worked.** It says the hour came.
  Who was missing is in `fact_shift_cover`; a seat between two holders has shifts
  and no person.
