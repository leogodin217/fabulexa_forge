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
  local time, without a zone. `_date_key` joins `dim_date.date_key`. A length of
  time ends in its unit, `_days` or `_hours`.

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

The last status never ends, so its hours are empty. The funnel, the bills, the cases,
the jobs, the machines and the boxes have the same kind of table, and it reads the same
way.

A report about orders wants the opposite shape: one row an order and a column
a milestone, some empty until the day comes. That is an accumulating snapshot,
and it is yours to build.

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

### What is not here

Repairs, installations, yearly checks and the renewal of service plans are
not billed, and there are no purchases, stock counts, costs or sales tax, so
profit cannot be worked out. Every customer pays the list price, or the price on
its quote. What you can work out is left to you: what a customer owes on a given
day, how long a bill took to be paid, how late a box was. The amounts that are
stored stand on a document: a line, an order, a bill, a payment, a statement's
closing balance, a reminder.

Where this data is easy to misread is not here either: that is on `README-traps.md`, a
page for teachers and for anybody who uses the data without exercises, which lies beside
`dimensional.yaml` in the dataset's download.
