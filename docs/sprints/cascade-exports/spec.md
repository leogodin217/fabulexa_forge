# Sprint: cascade-exports

Plan `finish`, item C3. Standard tier. Branch `cascade-exports`, from `revendor-20` at 79cd759b; it lands after that sprint.
No source change, no golden moves: new files under `docs/examples/cascade-coffee-supply/`, plus the world's pinned dates in
`tests/recipes/test_example_configs.py`.

The data is the published copy of the pinned run: first `~/.cache/forge-control/emits/a05360ac1/cascade-coffee-supply/bundle` (base
format 20, 100 tables, 3,412,287 rows), and since decision 9 the same world with 18 columns tracked, `~/.cache/cascade-tracked/pub`. The world's own build papers are its answer key: nothing in a file here says when
something out of the ordinary happened, or what a policy change did.

## The learner, and what each shape teaches

One person moving from a first `SELECT` to change streams, on one company.

| Shape | Who opens it | What it teaches that the others do not |
|---|---|---|
| `dimensional.yaml` | Everybody, from the first query | A star that works (orders, products, customers), then the shapes a plain star does not hold: a funnel, an order that gathers dates over months, a case worked by several people, a job that needs a person and a truck, a roster. All five levels of the course in one file |
| `source.yaml` | Data engineers | The systems of the company: tables at their current state and one audit log, to be modelled into the warehouse above |
| `stream.yaml` | Change data capture | The same systems going live, with the source tables' names and ids |
| `base.yaml` | Whoever checks an answer, learners too | The flat records at the end of the data, in the source tables' words and ids |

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
   and, in no export at all, outside causes, the incident conversations and `origin` (decision 11).
8. **No measure a learner can calculate** (owner, 2026-12-21): a customer's running balance, days, lateness and counts are not in the
   warehouse. What stands on a document stays: an order's, a bill's and a payment's amount, a statement's closing balance, a reminder's amount due.
9. **The money and the dates written once are tracked.** An order's amount, a line's quantity and price, a bill's amount and due date, a
   payment's amount, a quote's price and a box's promised time were untracked, so no mode could export them
   (`docs/architecture/slice-only.md`). Found here, asked of control, and settled on 2026-12-21: session `cascade-tracked` marks them tracked
   and makes the run again with the same draws. The warehouse ships the settled value, not versions (the steps are a
   customer adding to a small order in its first hour, or a line rewritten in its first seconds); the audit log and the feed carry the steps, and the pages say what they mean.
10. **One word list for source, base and stream**, and the warehouse's words where it has the column. Lost: the emit's own property names
   in base (a checker would translate every column).

11. **Nothing a learner gets names a planted cause** (control at acceptance, on the owner's ruling of 2026-12-19). `base.yaml` is a download
   beside the others, so `origin`, `origin_number` and `outside_cause` leave it, with the two columns that point there. The same check on the
   others found five `incident` conversations in `dim_conversation` and `conversations`, named after the cause and dated: they leave every export with
   their 25 member rows. Base mode can leave out neither a column nor a row, so `base.yaml` is written in source mode. Lost: its `_key`
   columns and the three empty engine tables. What would change it: a way to leave a column and rows out in base mode.

## The warehouse, by level

| Level | Tables (grain is the key) |
|---|---|
| 1 First queries | `dim_territory`, `dim_city`, `dim_account`, `dim_product_category`, `dim_product`, `dim_order`, `fact_order_line` (order, line) |
| 2 Sales floor | `dim_employee`, `dim_contact`, `dim_opportunity`, `dim_quote`, `fact_opportunity_stage` (opportunity, instant) |
| 3 Sales mart | `dim_date`, `dim_product_price` and `dim_account_terms` and `dim_policy` (thing, version), `fact_account_owner` (account, instant) |
| 4 Processes | `fact_order_status`, `fact_credit_hold` (order, instant), `fact_shipment` (order, box), `fact_shipment_status`, `fact_return`, `dim_invoice`, `fact_invoice_line` (bill, line), `fact_invoice_status` (bill, process, instant), `dim_payment`, `fact_payment_application` (payment, bill), `fact_credit_note`, `fact_statement` (account, instant), `fact_reminder` (bill, level), `fact_account_standing`, `dim_support_case`, `fact_case_event`, `fact_case_status`, `fact_case_assignment`, `dim_conversation` |
| 5 The whole company | `dim_equipment`, `fact_equipment_status`, `dim_service_plan`, `dim_work_order`, `fact_work_order_status`, `fact_visit` (job, visit), `fact_part_used`, `fact_job_assignment`, `dim_truck`, `dim_place`, `fact_warehouse_task`, `fact_absence`, `fact_shift_cover`, `fact_overtime`, `fact_payslip`, `fact_vacancy`, `dim_shift_pattern`, `fact_shift`, `fact_roster_assignment`, `fact_finance_run` |

## Phases

Planned as a `make check` and a commit each. Built as one: every phase waited on the run with the money columns, so 1 to 4 share one
`make check` and one commit.

1. **Warehouse and page**: `dimensional.yaml`, `README-overlay.md`, `README.md`, `expected-empty.yaml`; the world's dates in the example guard.
2. **App database and answer key**: `source.yaml`, `base.yaml`, `README-overview.md`, `README-records.md`.
3. **Live feed**: `stream.yaml`; the ids and column words of feed and database compared.
4. **Close**: wall and peak of each export, the QA gates, `readme_sql`, the fresh agent's ten questions, and what it leads to.

## Tests

- The example guard (`tests/recipes/test_example_configs.py`) covers the world as soon as its folder exists: configs load, names, calendar,
  READMEs, results printed under every query.
- On the real exports: the five QA gates, `readme_sql.py`, no answer-key word in any output, and source, feed and base compared row for
  row on keys and column words. These need the bundle, so they run here and in the nightly, not in `make check`.

Not here: a corrupt config, a mixer preset, a pack, a catalog entry.
