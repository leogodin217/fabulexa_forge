# Sprint: cascade-exports

Plan `finish`, item C3. Standard tier. Branch `cascade-exports`, from `revendor-20` at 79cd759b; it lands after that sprint.
No source change, no golden moves: new files under `docs/examples/cascade-coffee-supply/`, plus the world's pinned dates in
`tests/recipes/test_example_configs.py`.

The data is the published copy of the pinned run (`~/.cache/forge-control/emits/a05360ac1/cascade-coffee-supply/bundle`, base
format 20, 100 tables, 3,412,287 rows). The world's own build papers are its answer key: nothing in a file here says when
something out of the ordinary happened, or what a policy change did.

## The learner, and what each shape teaches

One person moving from a first `SELECT` to change streams, on one company.

| Shape | Who opens it | What it teaches that the others do not |
|---|---|---|
| `dimensional.yaml` | Everybody, from the first query | A star that works (orders, products, customers), then the shapes a plain star does not hold: a funnel, an order that gathers dates over months, a case worked by several people, a job that needs a person and a truck, a roster. All five levels of the course in one file |
| `source.yaml` | Data engineers | The systems of the company: tables at their current state and one audit log, to be modelled into the warehouse above |
| `stream.yaml` | Change data capture | The same systems going live, with the source tables' names and ids |
| `base.yaml` | Teachers and checkers | Every record and every column, in the source tables' words |

## Decisions

1. **One warehouse serves every level.** The page lists the tables of each level and says which columns point ahead of it. Lost:
   one config a level (five files that say the same thing and drift), and row filters for a level (a learner's `WHERE` does it).
   What would change it: a dataset pack that must ship a level alone.
2. **A document that other tables point at is a `dim_`: order, bill, payment, opportunity, quote, case, job, machine.** Forge lets a
   foreign key point only at a table of role `dim`. Lost: a fact and a thin dimension for each (eight more tables that repeat a key);
   raw record ids between facts (64 hex digits, and not the `SO-` number the learner sees). The rule taught: a `dim_` has one row a
   thing, a `fact_` one row for something that happened to it.
3. **Business keys where the business has them**: order number and line number, bill and line, job and visit number, customer and
   instant. Each was tested unique on the data. Numbers: `C-`, `E-`, `SO-`, `INV-`, `CS-`; other things have their `record_index`.
4. **A process is a status table**: one row per order (case, job, bill, ...) and status, from the instant it began to the instant it
   ended. The accumulating snapshot is the learner's to build from it. Key: the thing and the instant; no two states of one thing
   begin at one instant, in local time too.
5. **Slowly changing versions** only where something changes seldom: price of a product, tier and credit limit of an account, the
   policies. Current state stays in `dim_product` and `dim_account`, so that a beginner's join never multiplies rows. The account's
   representative is a table of intervals, as a version table cannot carry a foreign key.
6. **Engine tables.** Holders of people become `fact_case_assignment`, `fact_job_assignment`, `fact_warehouse_task`; services,
   occurrences and enrollments become shifts, rosters and the finance calendar. Queues and their waiters stay out: the wait is in the
   status tables, for everybody and not only for those who queued. Bound roles and presence stay out: every one repeats a column or
   a hold. The truck's holders repeat the job's.
7. **Out of the warehouse, in the source or base:** the prospect list, the old site cards, applicants, who was in which conversation,
   outside causes (base only), and `origin` everywhere (owner, 2026-12-19).
8. **No measure a learner can calculate** (owner, 2026-12-21): a customer's running balance, an order's total and a bill's total are
   not in the warehouse. A statement's closing balance, a reminder's amount due and a bill's open balance stand on documents and stay.
9. **Money comes from the bill lines.** Order totals, line quantities and prices, bill totals, due dates, payment amounts, quote prices
   and promised delivery times are written once, after the record is made, and the emit does not track them: forge exports such
   a column in no mode (`docs/architecture/slice-only.md`). `fact_invoice_line` has the same quantity and price for all 62,786
   billed lines; `fact_invoice_balance` opens with the bill's amount on all 18,368 bills; a payment is the sum of its applications on all
   12,873. Missing: quantity and price of the 398 lines never billed (113 orders), the back-order mark, due and promised times. The fix
   belongs to the world, which would mark them tracked; asked of control. When it lands: add the columns, and the beginner's
   seven tables take `fact_order_line` in place of `fact_invoice_line`.

## The warehouse, by level

| Level | Tables (grain is the key) |
|---|---|
| 1 First queries | `dim_territory`, `dim_city`, `dim_account`, `dim_product_category`, `dim_product`, `dim_order`, `fact_invoice_line` (bill, line); then `fact_order_line` (order, line) |
| 2 Sales floor | `dim_employee`, `dim_contact`, `dim_opportunity`, `dim_quote`, `fact_opportunity_stage` (opportunity, instant) |
| 3 Sales mart | `dim_date`, `dim_product_price` and `dim_account_terms` and `dim_policy` (thing, version), `fact_account_owner` (account, instant) |
| 4 Processes | `fact_order_status`, `fact_shipment` (order, box), `fact_shipment_status`, `fact_return`, `dim_invoice`, `fact_invoice_status`, `fact_invoice_balance`, `dim_payment`, `fact_payment_application` (payment, bill), `fact_credit_note`, `fact_statement` (account, instant), `fact_reminder` (bill, level), `fact_account_standing`, `dim_support_case`, `fact_case_event`, `fact_case_status`, `fact_case_assignment`, `dim_conversation` |
| 5 The whole company | `dim_equipment`, `fact_equipment_status`, `dim_service_plan`, `dim_work_order`, `fact_work_order_status`, `fact_visit` (job, visit), `fact_part_used`, `fact_job_assignment`, `dim_truck`, `dim_place`, `fact_warehouse_task`, `fact_absence`, `fact_shift_cover`, `fact_overtime`, `fact_payslip`, `fact_vacancy`, `dim_shift_pattern`, `fact_shift`, `fact_roster_assignment`, `fact_finance_run` |

## Phases

Each ends with `make check` through the gate and a commit.

1. **Warehouse and page**: `dimensional.yaml`, `README-overlay.md`, `README.md`, `expected-empty.yaml`; the world's dates in the example guard.
2. **App database and answer key**: `source.yaml`, `base.yaml`, `README-overview.md`.
3. **Live feed**: `stream.yaml`; the ids and column words of feed and database compared.
4. **Close**: wall and peak of each export, the QA gates, `readme_sql`, the fresh agent's ten questions, and what it leads to.

## Tests

- The example guard (`tests/recipes/test_example_configs.py`) covers the world as soon as its folder exists: configs load, names, calendar,
  READMEs, results printed under every query.
- On the real exports: the five QA gates, `readme_sql.py`, no answer-key word in any output, and source, feed and base compared row for
  row on keys and column words. These need the bundle, so they run here and in the nightly, not in `make check`.

Not here: a corrupt config, a mixer preset, a pack, a catalog entry.
