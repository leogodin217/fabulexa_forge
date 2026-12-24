# saas-billing — a B2B SaaS vendor's billing inputs, five years

A B2B SaaS vendor from 2026 to 2030. 533 companies sign up (83 enterprise,
189 professional, 261 starter) and run the account lifecycle: onboarding,
active, a repeating renewal review that sometimes issues a credit and, for
284 of them, cancellation: a company that cancels runs to the end of that
month and is cancelled on the 1st (10 are still cancelling when the data
ends, at the last instant of 2030). Each company draws its own seats while its
subscription runs, 10,281 users over 475 companies, and each seat cycles
between idle weeks and usage sessions (432,720 of them) until its company is
cancelled, when every seat closes at once. The catalogue is 7 SKUs, a 10-band rate ladder, 3
plan tiers and 5 spring promotions; renewal reviews issue 370 credits.

The warehouse carries every billing input and none of the outcomes: no
invoice, commit balance or applied credit is stored, so computing them is
the exercise. This world has one config, `dimensional.yaml`, with one
supplement, `custom_tier.csv`. No source, base, stream, mixer or corrupt
config is committed for it.

## The bundle

The command reads one emit (`run.duckdb` + `base.json`, with `ATLAS.md`
beside them) from `docs/examples/saas-billing/bundle`. The bundle is not
committed. Download the published pack and put its bundle there, from the
repo root:

```bash
uv run fabulexa-forge datasets get saas-billing --dir out/saas-billing
mv out/saas-billing/bundle docs/examples/saas-billing/bundle
```

The pack also holds the config and its supplement, and `get` prints commands
that run on it where it is. This README stays in the repository.

## The configs

| Config | Shape | What it teaches |
|---|---|---|
| `dimensional.yaml` | The billing-input star: `dim_account` (one row per company), `dim_company` (status versions), `dim_account_terms` (negotiated-term versions), `dim_plan_terms`, `dim_sku`, `dim_rate_tier`, `dim_promotion`, `dim_user` and `dim_user_status` (seats and their status versions), `fact_usage_event` (one row per usage session), `fact_credit`, `fact_company_status_history` and `fact_user_status_history` (the two lifecycles), `fact_account_engagement` (the daily health score), `custom_tier` and `dim_date` | Billing from inputs: seats prorated by day, usage rated up a graduated ladder, promotions, allowances, negotiated discounts, commit drawdown and credits; one record read three ways |
| `custom_tier.csv` | The supplement `custom_tier`, 28 rows: negotiated price ladders for four enterprise companies | An author-supplied side table that nothing checks, overriding the published ladder while it is in force |

`expected-empty.yaml` is the zero-row gate's allowlist. The dimensional
export writes no empty table; its `base:` entry (`engine__pairing`, the
world declares no match) covers a bare `mode: base` config, which this world
does not commit. `dimensional.yaml`'s header records what it keeps, what it
leaves out and why, with counts from the emit, and maps the twelve warehouse
names the complex-query track uses onto this export.

## Running it

From the repo root; the output path is yours, and an export never writes
over an earlier one. The config reads `custom_tier.csv` from its own directory.

```bash
uv run fabulexa-forge export docs/examples/saas-billing/bundle docs/examples/saas-billing/dimensional.yaml out/billing.duckdb --fmt duckdb
```

The warehouse also loads month by month. Save a copy of the config beside it as
`monthly.yaml`, with these lines added at its end:

```yaml
incremental:
  period: month
```

Then run this command again and again. It makes a file of its own, not the full
export's, and each run brings that file one month further; after 60 runs it
equals the full export, and the next run says it is drained.

```bash
uv run fabulexa-forge export docs/examples/saas-billing/bundle docs/examples/saas-billing/monthly.yaml out/billing-monthly.duckdb --fmt duckdb --next
```

`--from` and `--to` write one range of dates to a file of its own, and need no
such lines. The facts and the version tables hold the rows the range added or
changed; every other table is whole, as of the range's end (`dim_date` and
`custom_tier` are always complete):

```bash
uv run fabulexa-forge export docs/examples/saas-billing/bundle docs/examples/saas-billing/dimensional.yaml out/march-2028.duckdb --fmt duckdb --from 2028-03-01 --to 2028-04-01
```

Timestamps render as wallclock through the emit's own anchor
(2026-01-01T00:00 UTC); no `rebase:` is needed. `dim_date` spans 2025-12-01
to 2031-12-31: the month before the first company signs up and the year
after the run, so a month-recursive credit ledger has an anchor month and a
credit's expiry still keys into the calendar.

## Where the lessons live

`README-overlay.md` lands in the dimensional export's README. It holds the
billing spec (one invoice per account per month, in ten ordered stages from
billable seats to credits), the deliberate ambiguities a reviewer of an
inherited query should name, the known traps, and the notes on
`custom_tier`. The exercises themselves, with a grader, live in the
fabulexa_complex_queries repo.

The price ladder in brief: `dim_rate_tier` is the graduated per-SKU ladder,
cumulative volume bands with a per-unit rate and an open-ended top band. A
repriced band is a new row with its own effective window (Analytics band 2
moves from `RT-005` to `RT-010` at 2028-07-01), and Workflow (`SKU-007`) has
no ladder at all. `custom_tier` overrides the ladder for a company and SKU
while one of its rows is in force. Its four companies are the enterprise
companies with the largest summed usage volume (`CMP-00311`, `CMP-00079`,
`CMP-00016`, `CMP-00077`), and each ladder opens on one of that company's
renewal-review dates. A row carries either a per-unit `rate` or a
`pct_of_list` that replaces the company's negotiated discount. The bands and
rates are the author's data: forge casts them to their declared types and
claims no reference for them. The overlay lists the ladders' irregularities
(a repriced ladder, a mid-life start, a coverage gap, a cancelled company).

## Traps

- The metered volume is not a column: it is the `volume` key of
  `fact_usage_event`'s JSON `context`.
- The company is the account: `account_id` and `company_id` carry the same
  `CMP-` id. `dim_company` and `dim_account_terms` are version histories of
  that company; join them as of a date, never on the id alone.
- Renewal reviews never change `dim_company`'s status; the reviews and
  credits are states on `fact_company_status_history`.
- A seat's place in its company is not a column. Number a company's seats
  in the order they were created, starting again for each company, and the
  first seat of every company is number 1.
- A status can change twice in one day, on `dim_company` (218 times) and on
  `dim_user_status` (3,763). Their `valid_from` and `valid_to` are times: join
  on them, not on the day. Count the days between them with
  `date_diff('day', valid_from, valid_to)`; a plain subtraction counts hours.
- Workflow has no `dim_rate_tier` rows: an inner join to the ladder drops
  all 18,964 Workflow sessions.
- A `custom_tier` row naming a company that does not exist joins to zero
  rows, and nothing reports it.

## Pointers

- `docs/examples/saas-billing/bundle/ATLAS.md`: the world's own description
  of its types, lifecycles, streams and calendar events.
- `docs/architecture/dimensional.md` for the mode's semantics and
  `docs/architecture/supplements.md` for how a supplement is read and
  carried.
