# retail — TechMart's clickstream, three years

TechMart Electronics sells consumer electronics online from 2022-03-01 to
2025-01-01. 11,447 customers arrive over the three years and make 31,300
ordinary visits; each visit funnels from landing through product views, cart
adds and comparisons to checkout and purchase, and 1,891 of them end in an
order. Every shopper joins a deals email list after a first visit, and each
Black Friday some of those on it come back for the deals: 884 deal visits,
107 of them ending in an order. One storefront host serves the shop, and five
incidents degrade it; while it is degraded, checkout completion collapses.

Six configs read the same data. The warehouse (`dimensional.yaml`) and the
shop database (`source.yaml`) carry the clickstream, the catalogue and the
storefront's health; the answer key (`base.yaml`) adds columns they leave
out; the live feed (`stream.yaml`) and its mixer preset (`demo.yaml`) replay the
clickstream; and `corrupt.yaml` breaks the data the way a real shop's data
arrives. Open `dimensional.yaml` first: its header is the world's census and
its tables are the lessons.

## The bundle

Every command reads one emit (`run.duckdb` + `base.json`, with `ATLAS.md`
beside them) from `docs/examples/retail/bundle`. The bundle is not
committed. Download the published pack and put its bundle there, from the
repo root:

```bash
uv run fabulexa-forge datasets get retail --dir out/retail
mv out/retail/bundle docs/examples/retail/bundle
```

The pack also holds the warehouse, app database, answer key and live feed
configs, and `get` prints commands that run on it where it is. `demo.yaml`,
`corrupt.yaml` and this README stay in the repository.

## The configs

| Config | Shape | What it teaches |
|---|---|---|
| `dimensional.yaml` | The analytics star: `dim_customer`, `dim_product`, `dim_storefront` (the host's health and Black Friday deals, one row per version), `dim_date`, `fact_customer_action` (the clickstream, ordinary and deal visits), `dim_product_comparison` (one row per comparison) and `fact_product_comparison` (one row per product compared) | Funnel conversion, incident impact on checkout, the October 2024 VIP push, Black Friday and its deal visits |
| `source.yaml` | The shop's database: `customers`, `products`, `storefront_hosts`, `customer_actions`, `customer_action_products` (which product each action touched) and the `versions` audit log | A normalized schema: an action's products live in a link table |
| `base.yaml` | The answer key: one table per kind, every column of the same table in `source.yaml` and more, the same ids (`customers`, `products`, `storefront_hosts`, `customer_actions`, `engine__pairing`) | Checking a student's answer row by row, the shopping session's state included |
| `stream.yaml` | The live feed: `retail.customer_action` (the clickstream), `retail.customer`, `retail.product` and `retail.storefront_host` (the incident timeline) | A clickstream as it arrives, one event per action |
| `demo.yaml` | The mixer preset beside `stream.yaml`: one join, `retail.customer_action` to `retail.customer` | The enriched clickstream stalls when the customer strip lags |
| `corrupt.yaml` | A corrupted copy of the emit: missing phones and addresses, double-fired actions, a storefront monitoring outage; `defects.json` names every defect | Finding the defects a real extract carries, with the answer key beside it |

`expected-empty.yaml` is the zero-row gate's allowlist: base's
`engine__pairing` is the one table any config writes empty (this world
declares no match). Each config's header records what it keeps, what it
drops and why, with counts from the emit.

## Running them

From the repo root; output paths are yours. A run creates the directories it
needs and never writes over an earlier one: remove the files or tables the
refusal names, or write to a new path. A corrupt output directory must not hold an emit.

```bash
uv run fabulexa-forge export docs/examples/retail/bundle docs/examples/retail/dimensional.yaml out/warehouse.duckdb --fmt duckdb
uv run fabulexa-forge export docs/examples/retail/bundle docs/examples/retail/source.yaml      out/shopdb.duckdb    --fmt duckdb
uv run fabulexa-forge export docs/examples/retail/bundle docs/examples/retail/base.yaml        out/answers.duckdb   --fmt duckdb
uv run fabulexa-forge stream docs/examples/retail/bundle docs/examples/retail/stream.yaml --fmt jsonl --sink file --out out/feed --fast
make mixer-demo EXAMPLE=retail    # the live board; see dev/demo/README.md
```

Timestamps render as wallclock through the emit's own anchor
(2022-03-01T00:00 UTC); no `rebase:` is needed.

## Lesson 1: funnel conversion by channel

`fact_customer_action` holds one row per action, and
`fact_customer_action.session_key` names the visit it belongs to, so a
funnel counts distinct visits at each step. `dim_customer.acquisition_source`
is the channel the customer arrived through. A Black Friday deal visit is a
visit too, with its own funnel: `fact_customer_action.visit_type` is
`deal_visit` on its actions and `shopping_session` on an ordinary visit's.
This funnel counts ordinary visits:

```sql
-- on the dimensional.yaml export
select acquisition_source,
       count(distinct session_key) as sessions,
       count(distinct session_key) filter (where action_type = 'add_to_cart') as carted,
       count(distinct session_key) filter (where action_type = 'begin_checkout') as checked_out,
       count(distinct session_key) filter (where action_type = 'purchase') as bought,
       round(100.0 * bought / sessions, 1) as conversion_pct
from fact_customer_action
join dim_customer using (customer_id)
where visit_type = 'shopping_session'
group by acquisition_source
order by acquisition_source;
```

Result:

| acquisition_source | sessions | carted | checked_out | bought | conversion_pct |
|---|---:|---:|---:|---:|---:|
| organic | 12,754 | 7,494 | 868 | 679 | 5.3 |
| paid_search | 9,343 | 7,145 | 751 | 554 | 5.9 |
| referral | 3,047 | 2,063 | 244 | 184 | 6.0 |
| social | 6,156 | 5,479 | 622 | 474 | 7.7 |

Social shoppers deep-link past the product pages and cart eagerly (89% of
their visits cart something, against 59% of organic visits), and they convert
best. Organic shoppers browse first and are choosier. Without the filter the
884 deal visits join in: they buy twice as often (107 of 884, 12.1%, against
6.0%), so every channel's rate rises a little and the funnel no longer says
how an ordinary visit goes.

## Lesson 2: checkout completion during an incident

`dim_storefront` holds one row per version of the host's health, from
`dim_storefront.valid_from` to `dim_storefront.valid_to` (NULL on the version
open at the end of the data). The 59 degraded versions fall into five
incidents: during each, the host goes in and out of trouble. Join each
checkout to the version open at its `fact_customer_action.occurred_at` and
count the visits that went on to buy:

```sql
-- on the dimensional.yaml export
select status,
       count(*) as checkouts,
       count(*) filter (where session_key in (
           select session_key from fact_customer_action where action_type = 'purchase'
       )) as bought,
       round(100.0 * bought / checkouts, 1) as completion_pct
from fact_customer_action
join dim_storefront
  on occurred_at >= valid_from and (occurred_at < valid_to or valid_to is null)
where action_type = 'begin_checkout'
group by status
order by status;
```

Result:

| status | checkouts | bought | completion_pct |
|---|---:|---:|---:|
| degraded | 91 | 25 | 27.5 |
| healthy | 2,521 | 1,973 | 78.3 |

No deal visit falls in an incident, so both kinds of visit are counted here.
`dim_storefront` also versions `dim_storefront.is_deal_day`, true from midnight
to midnight on each Black Friday: 6 of its 125 versions are the deals
starting and stopping, not the host's health. In the shop database the same
timeline is the `versions` rows whose `item_type` is `storefront_host`;
`storefront_hosts.status` is only the health at the end of the data.

## The corrupted extract

`corrupt.yaml` writes a corrupted copy of the emit, and every export config
reads it:

```bash
uv run fabulexa-forge corrupt docs/examples/retail/bundle --config docs/examples/retail/corrupt.yaml --out out/corrupt
uv run fabulexa-forge export out/corrupt docs/examples/retail/dimensional.yaml out/warehouse-corrupt.duckdb --fmt duckdb
uv run fabulexa-forge validate out/corrupt    # fails C6, C22, C23 and C25, the checks defects.json declares
```

`out/corrupt/defects.json` lists 987 defects, each with the record it hit and
the checks it breaks, in three families.

Missing contact data, missing not at random: 457 phones are blank, drawn with
a budget-segment shopper weighted four times any other, so 7.6% of budget
shoppers have no phone against 2.1% of the rest; 228 street addresses are
blank, uniformly. The shop database shows both in `customers.phone` and
`customers.street_address`; group the gaps by `customers.price_segment`. The
answer key exported from the corrupted copy shows neither: base carries each
history-tracked column's latest history value, and the phone and address were
recorded there when the customer arrived.

Double-fired actions: 257 actions are written twice, so each shows as two rows
with the same action id. Count the rows, and count the action ids:

```sql
-- on the dimensional.yaml export
select count(*) as action_rows, count(distinct action_id) as actions
from fact_customer_action;
```

Result:

| action_rows | actions |
|---:|---:|
| 128,865 | 128,865 |

Result on the corrupted extract:

| action_rows | actions |
|---:|---:|
| 129,122 | 128,865 |

A monitoring outage: two days at the onset of the May 2024 incident, 45
health events lost from history. `dim_storefront` drops from 125 versions to
109, the incident starts on 2024-05-21 at 18:27 instead of 2024-05-20 at
07:45, and Lesson 2's degraded checkouts fall from 91 to 89:

```sql
-- on the dimensional.yaml export
select count(*) as versions,
       count(*) filter (where status = 'degraded') as degraded_versions
from dim_storefront;
```

Result:

| versions | degraded_versions |
|---:|---:|
| 125 | 59 |

Result on the corrupted extract:

| versions | degraded_versions |
|---:|---:|
| 109 | 51 |

Hand `defects.json` to students as the answer key, or withhold it as the
exercise.

## Traps

- A purchase row is one product line, not one order: count distinct
  `fact_customer_action.session_key` for orders (1,998, deal visits
  included), rows for lines (3,303).
- A deal visit is a visit: on 2024-11-29 the warehouse holds 504 visits
  against 43 to 58 on each of the five days before it, but 379 of them are deal
  visits and ordinary traffic that day is 125. Filter on
  `fact_customer_action.visit_type` before reading Black Friday or a funnel.
- A low month is a clue, not proof. Of the ordinary visits that reach the
  checkout, the share that buys is lowest in three incident months, but the
  fourth lowest, June 2023 (32 of 49 checkouts, 65.3%), has no incident, and
  October 2022, which has one, does not stand out: 69.2%, against 69.1% the
  month before. A month holds few checkouts, and only 9 of October's 39 came
  while the host was degraded. Check a drop against the host's health in
  `dim_storefront`.
- `fact_customer_action.session_number` counts a customer's visits of one
  `visit_type`: a first deal visit is 1 again. Count a customer's visits as
  distinct `session_key`, not the largest `session_number`.
- `fact_customer_action.product_id` is NULL on a comparison: its two
  products are in `fact_product_comparison`, one row per side.
  `dim_product_comparison` is there to carry the action's own number, the one
  the app database uses, to those rows.
- `dim_storefront` has 125 rows for one host: join on time, not on
  `dim_storefront.storefront_id` alone.
- `dim_customer.purchase_session_count` is the count at the end of the data, not
  at the time of an action.
- `fact_customer_action.session_key` only names the visit: group by it, do
  not parse it.
- On the live feed, `retail.customer_action` names its customer in
  `customer_id` and carries its `visit_type`, and a `retail.customer` update is
  a `purchase_session_count` increment, nothing else.

## Pointers

- `docs/examples/retail/bundle/ATLAS.md`: the world's own description of its
  types, lifecycles, streams and calendar events.
- `docs/architecture/`: `source.md`, `streaming.md`, `dimensional.md` and
  `base.md` for each mode's semantics; `docs/recipes/README.md` for the
  corrupter recipes.
