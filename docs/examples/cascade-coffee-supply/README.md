# cascade-coffee-supply — a wholesaler's whole company, fifteen months

Cascade Coffee Supply of Portland, Oregon sells coffee equipment, parts and
cups to about 600 cafés, roasters, bakeries, hotels and offices in Oregon and
the south-west of Washington, repairs what it sells, and bills on account. From
2025-10-01 to the end of 2026 its seven departments share one set of customers,
machines and staff: 18,243 orders,
18,392 bills, 4,116 support cases, 3,618 technicians' jobs and 20,253 shifts. In that
time 69 people work there. The business and its people are invented; the cities are
real.

It is the world for a course that starts at the first `SELECT` and ends at change
streams, and the first here with processes that run for months: a sales
funnel, order to cash, dispatch.

## The bundle

Every command reads one emit (`run.duckdb` + `base.json`) from
`docs/examples/cascade-coffee-supply/bundle`. The bundle is not committed. It is
the published copy of the world's one pinned run, not a run of your own. Download
the pack and put its bundle there, from the repo root:

```bash
uv run fabulexa-forge datasets get cascade-coffee-supply --dir out/cascade-coffee-supply
mv out/cascade-coffee-supply/bundle docs/examples/cascade-coffee-supply/bundle
```

It has no `ATLAS.md`, on purpose: an atlas would name what the lessons ask you to
find.

## The configs

| Config | Shape | What it teaches |
|---|---|---|
| `dimensional.yaml` | The warehouse, 56 tables in five levels. Seven make a tidy star: `dim_account`, `dim_city`, `dim_territory`, `dim_product`, `dim_product_category`, `dim_order`, `fact_order_line`. The rest holds processes as status tables (`fact_order_status`, `fact_case_status`, ...), bridges (`fact_payment_application`, `fact_part_used`), versions (`dim_product_price`, `dim_account_terms`, `dim_policy`), and people's work and time (`fact_job_assignment`, `fact_shift`, `fact_payslip`, ...) | First queries; funnels and window functions; slowly changing dimensions; accumulating snapshots; joins across seven departments |
| `source.yaml` | The app database: 47 tables at their current state, four tables of who had what in hand, and the `versions` audit log | Modeling: this into that |
| `stream.yaml` | The live feed: `cascade.account`, `cascade.order`, `cascade.order_line`, `cascade.shipment`, `cascade.invoice`, `cascade.payment`, `cascade.payment_application`, `cascade.support_case`, `cascade.work_order` | The app database going live, joined to it by the same names and ids |
| `base.yaml` | The flat records: 48 tables under the app database's names and ids, with the columns its users have no use for | Checking an answer |

`expected-empty.yaml` is the zero-row gate's allowlist: no export writes an
empty table. Each config's header records what it
keeps, what it leaves out and why.

## Running them

From the repo root; output paths are yours. A run never writes over an
earlier one.

```bash
uv run fabulexa-forge export docs/examples/cascade-coffee-supply/bundle docs/examples/cascade-coffee-supply/dimensional.yaml out/cascade.duckdb --fmt duckdb
uv run fabulexa-forge export docs/examples/cascade-coffee-supply/bundle docs/examples/cascade-coffee-supply/source.yaml      out/cascade-app.duckdb --fmt duckdb
uv run fabulexa-forge export docs/examples/cascade-coffee-supply/bundle docs/examples/cascade-coffee-supply/base.yaml        out/cascade-records.duckdb --fmt duckdb
uv run fabulexa-forge stream docs/examples/cascade-coffee-supply/bundle docs/examples/cascade-coffee-supply/stream.yaml --fmt jsonl --sink file --out out/feed --fast
```

Times are Portland's own, with its changes of the clock. Amounts are whole cents.

## Where the lessons live

`README-overlay.md` lands in the warehouse's README and is the page a learner
reads: the seven tables to start with, the five levels and what each adds, and how
to read a process. It says nowhere what a lesson lets a learner find.
`README-overview.md` does the same for the app database, and `README-records.md` for the
flat records.

`README-traps.md` is the page for teachers, and for anybody who uses the data without
lessons: what an emptied value means, and every other place where a query runs and is
wrong, with the right query and its result where one helps. No export writes it; it travels in the
pack beside the configs. Something an exercise lets a learner find belongs there, not in
the overlay and not in a `description` of `dimensional.yaml`: a description says what a
column holds, truly, and stops before the mistake it could lead to.

## Emptied values

It is the first world in which a value can be emptied again: a customer whose
representative has left has none until a colleague takes over, and an order whose hold is over
has no reason for it. Each shape shows it as it is:

| Where | What stands there |
|---|---|
| `fact_account_owner`, `fact_credit_hold` | a period of its own without an employee; a hold with its beginning and end |
| `dim_account.sales_rep_id`, `dim_order.hold_reason` | empty when it is empty at the end of the data |
| `accounts`, `orders` and `versions` | the empty cell; in the log an update from the value to null |
| `cascade.account`, `cascade.order` | an event whose value is null |
