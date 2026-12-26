## overview

The billing scenario for the inherited-complex-query teaching track: five
years (2026–2030) of a B2B SaaS vendor. The warehouse carries every billing
**input** this data holds — plan terms, the per-SKU rate ladder,
negotiated commercial terms per account, promotions, credits, seats and
usage — and none of the **outcomes**: there is no invoice table, no commit
balance, no applied-credit residue. Those are the reference query's job, and
the spec below is what that query implements.

The exercises themselves — a clean reference query and an inherited one per
tier, the pinned conventions, and a grader that needs only the DuckDB CLI —
live in [fabulexa_complex_queries](https://github.com/leogodin217/fabulexa_complex_queries),
which also has a ready-made billing warehouse as a DuckDB file, so the track
can be run without forge.

At a glance: 533 companies (83 enterprise, 189 professional, 261 starter;
284 cancel during the run, 274 of them cancelled by its end), 10,281
seats, 432,720 usage sessions, 370
credits, 7 SKUs, 10 rate bands, 5 spring promotions. The company is the
account: `dim_account`, `dim_account_terms` and `fact_account_engagement`
key it by `account_id`, `dim_company` and `fact_credit` by `company_id`, and
both carry the same `CMP-` id.

### Billing spec — the reference query's stage order

One invoice per account per calendar month. Stages run in this order; each
consumes the previous stage's output.

1. **Billable seats** — seats whose `dim_user_status` interval overlaps the
   month in the `active` state, prorated by seat-days over the month's days.
   A seat-day is a calendar day: count from the day of `valid_from` up to, but
   not including, the day of `valid_to`, whatever the time of day. With
   `month_start` and `next_month_start` the first days of the month and of the
   one after, the seat-days are `date_diff('day', greatest(valid_from,
   month_start), least(coalesce(valid_to, next_month_start),
   next_month_start))`. Do not subtract the columns: they are times, and
   `valid_to - valid_from` gives days and hours. A seat active from 15:18 on
   one day to 00:00 two days later has 2 seat-days, and the subtraction holds
   1 whole day.
   `provisioned` and `offboarded` days are not billed. A seat inside a usage
   session stays `active` in this table (that is `using` on
   `fact_user_status_history`), and so does every active seat of a `cancelling`
   company until 00:00 on the 1st, when the company is cancelled and every
   seat is `offboarded` at that instant.
2. **Seat charge** — billable seats × `dim_account_terms.seat_price` as of
   month end.
3. **Usage per account / SKU / month** — the `volume` leaf of
   `fact_usage_event.context` (a JSON payload: `json_extract(context,
   '$.volume')`) summed by the SKU each session bound; only
   `billing_model = metered` SKUs rate.
4. **Promotions** — volume on a SKU during an active `dim_promotion` window
   (`starts_at` ≤ `occurred_at` < `ends_at`) is removed before anything
   else, as is all volume inside the account's free trial (`dim_account.
   created_at` + `dim_plan_terms.trial_days`).
5. **Allowance** — Core (`SKU-001`) volume is netted by billable seats ×
   included units: `dim_account_terms.included_units_per_seat_override` when present,
   else `dim_plan_terms.included_units_per_seat` for the account's plan.
6. **Tiered rating** — the remaining cumulative period volume is walked up
   the ladder band by band. The ladder is `custom_tier` for the account +
   SKU when a row is effective for the month (see that table's notes),
   otherwise `dim_rate_tier` restricted to rows effective at month end. A
   metered SKU with no ladder at all (`Workflow`, `SKU-007`) rates at
   `dim_sku.standard_rate` flat.
7. **Negotiated discount** — the rated amount × `dim_account_terms.
   pct_of_list_rate / 100` as of month end. A `custom_tier` row that
   carries `pct_of_list` instead of `rate` *replaces* this stage for that
   band: it is applied to `dim_sku.standard_rate`, and the account's own
   `pct_of_list_rate` is not applied on top.
8. **Flat add-ons** — `dim_sku.flat_fee` for each `flat` SKU the account
   subscribes to (`dim_account.has_sso_addon` → SSO, `SKU-005`;
   `has_premium_support_addon` → Premium Support, `SKU-006`).
9. **Commit drawdown** — for an enterprise account with `committed_spend_usd` > 0,
   usage charges draw the commit down across the term's months (a term is
   the interval between consecutive `dim_account_terms` versions whose
   `committed_spend_usd` changed, and a month draws on the term in force at its
   end); charges above the commit bill as overage; the unused balance expires at
   term end.
10. **Credits** — open `fact_credit` rows (issued before month end, not yet
    expired: `issued_at` + `dim_plan_terms.credit_validity_days`) apply
    FIFO by `issued_at`; a partially consumed credit carries its remainder
    forward. Credits reduce the invoice, never below zero.

**Conventions.** Month-end attribute values (stage 2, 5, 7) are the
`dim_account_terms` version whose `[valid_from, valid_to)` contains the
last instant of the month. The month an instant belongs to is read through
its `*_date_key` on `dim_date` (the local date in the export's zone, UTC),
and a month's length is the calendar's row count for that month. Volume is
in the SKU's own units. A `dim_rate_tier` band covers volume above its
`from_units` up to and including its `to_units` (the first band starts at 0
and includes it), so each band's `from_units` is the `to_units` of the band
below and a volume of exactly 5,000 belongs to the lower band. `custom_tier`
writes its bounds the other way, inclusive on both ends (`from_units` is one
more than the band below's `to_units`): for whole-number volumes the two
say the same thing, but a `BETWEEN from_units AND to_units` join or a
`from_units - 1` unit count is right on one table and wrong on the other.
No session's volume is a whole number here, so a total could fall between two
`custom_tier` bands, where a `BETWEEN` join finds none; no company's summed
volume for a month does.

### Deliberate ambiguities

The spec above picks one reading. The alternatives are real, and a reviewer
of the inherited query should be able to say which one it implements.

- **Price as of when?** — month end (above) vs the instant of each usage
  event. Standard prices change on the 1st of a month, and for them both
  readings give the same bill. An enterprise company's percentage of the list
  rate changes at a review, which can fall on any day, and then the readings can
  give two bills. (In every figure here both readings take the allowance and the
  bands as of month end, and the second fills the bands in the order of use.)
  `CMP-00079` gets new terms on 2029-09-30 at 20:13: it now pays 78 percent of
  the list rate for usage instead of 87. As of month end, all of September's
  usage is charged at 78 percent: $3,520. At the instant of use, only the
  last 7 of its 538 sessions are: $3,915. Both charges are above the
  company's commit of $1,746, so the $395 between them reaches the invoice.
  In May 2028 it goes the other way: the same company moves from 62 to 89
  percent on the 27th, and the charge is $2,863 as of month end and $2,172
  at the instant of use. There the new commit of $6,717 covers either charge, so
  whoever compares only the invoice totals sees no difference. In the whole
  data the readings differ on 300 monthly usage charges of 62 companies, by
  $20,547 in all. The seat price raises the same question: that September
  evening it falls from $121 to $66.
- **Band bounds and the repriced Analytics band** — `dim_rate_tier` has two
  rows for Analytics band 2: `RT-005` (0.20) retired at 2028-07-01 00:00 and
  `RT-010` (0.22) starting at that same instant. This is a standard price, so
  "effective at month end" and "effective at event time" give the same bill:
  it changed at 00:00 on the 1st, and a session's own instant and the end of its
  month find the same row. A query still has to filter by one of them, or it
  finds both rows.
- **Allowance before or after promotion** — the spec removes promo volume
  first; netting the allowance first is the common mistake, because it
  spends allowance on volume that is free anyway. The order matters when both
  apply to one SKU, and here they never do: all 5 promotions are on Analytics
  and the allowance nets only Core. The free trial, whose volume the same
  stage removes, does reach Core: 131 companies use it during their trial, and
  netting the allowance first overbills some of them.
- **Commit terms** — read off `committed_spend_usd` version boundaries (398 changes
  after the 533 opening values) or off the review cadence itself
  (`fact_company_status_history` rows in state `reviewed`, 2,691 of them); the
  two disagree whenever a review leaves the commit unchanged. Here that
  happens only to companies without a commit (every starter and professional
  company); each review of an enterprise company changes its commit, so for
  the companies that have one both readings give the same terms.

### Known traps

- The metered quantity is not a column. It lives inside the JSON
  `fact_usage_event.context` as `volume`; summing anything else sums
  nothing.
- Renewal reviews never touch `dim_company.status` (onboarding / active /
  cancelling / cancelled only). The review timeline — and each credit's issuing review —
  is on `fact_company_status_history`, states `reviewed` and `credit_issued`.
  That table is the account lifecycle only; the seat lifecycle is
  `fact_user_status_history`.
- Counting `dim_account_terms` versions does not count commit terms: of its
  3,094 versions, 931 open a new `committed_spend_usd` (the 533 opening values
  included); the other 2,163 change only the seat price. Seat price moves
  on every plan, the other three only on enterprise companies.
- There is no cancellation column on the account or its terms. A
  cancellation is two `dim_company` versions, one hop away through
  `dim_account.company_id`: `status` = `cancelling` from the moment the company
  cancels, then `cancelled` from 00:00 on the 1st of the next month. The
  `cancelled` version's `valid_from` is the moment billing stops; a query that
  looks only for `cancelled` misses the 10 companies still `cancelling` at
  the end of the data.
- Cancelling does not stop billing. Through the rest of that month the
  company's seats stay `active` on `dim_user_status`, keep their usage, and
  can still be added; at the instant the company is cancelled every seat
  closes into `offboarded` (3,805 seats). Seats and usage both end with the
  last paid month: no seat is billed after its company's `cancelled`
  version starts, and none winds down after it.
- `dim_account.account_id` and `dim_account.company_id` are the same
  `CMP-` id under two names, and `dim_user.account_id`,
  `dim_account_terms.account_id` and `fact_credit.company_id` all carry it.
  `dim_account` is one row per company; `dim_company` and
  `dim_account_terms` are version histories of the same company. Join an
  account to its status or terms as of a date, never on the id alone, or
  every version fans out.
- A seat's billing start is its status history (`dim_user_status`), not its
  place among its company's seats.
- `Workflow` (`SKU-007`) launched mid-run (2028-06-01) and has no
  `dim_rate_tier` rows. An inner join to the ladder silently drops every
  Workflow session (18,964 of them).
- The Analytics band-2 repricing is a **new row** in `dim_rate_tier` with
  its own `effective_from`, not a change to the old one — filter by
  effective window or you will double-count the band.
- `custom_tier.account_id` is written in the same identity surface the
  warehouse elects for companies (`CMP-#####`). Nothing checks this: a
  ladder row for an id that does not exist joins to zero rows and is never
  reported.
- `dim_date` spans 2025-12-01 to 2031-12-31: the five run years (2026–2030),
  the month before the first company signed up (2026-01-04; the
  anchor month of a month-recursive credit ledger), and the year after the
  run, so a credit's expiry or a term end a year out still keys into the
  calendar. A computed date outside that range has no `date_key`; compare
  such dates as dates or instants rather than keying into the calendar. A
  list of months grouped over all of `dim_date` includes December 2025 and
  all of 2031, which have no billing activity; take the list from the months
  that have data when that matters.
  `fact_company_status_history.ended_date_key` is NULL on an interval still open
  at the extract's end, like `ended_at`.
- `dim_account.size_band` is the customer's **headcount** band (employees),
  not its seat count. Seats are read off `dim_user_status`. Across all
  companies seats do follow the band (9.5 per company on average in `1-50`,
  43.9 in `5000+`), because larger customers are more often on the larger
  plans; within one plan the band says next to nothing about seats.
- A status can change twice in one day: 218 times for a company, 3,763 times
  for a seat. A company onboards and activates, or a seat is provisioned and
  activated, on one day. `CMP-00287` onboards, activates and starts cancelling
  on 2028-10-31, and is cancelled on 2028-11-01. `valid_from` and `valid_to` are
  therefore times, and a version's identity is `(id, valid_from)`. Cut to days,
  they put two versions on one date; `valid_from_date_key` does the same. As of
  an instant, a half-open `[valid_from, valid_to)` join matches exactly one row.
  A bare date in that join means its first moment, 00:00, before that day's
  changes. For the status a day ends with, compare days:
  `valid_from::DATE <= day AND (valid_to IS NULL OR valid_to::DATE > day)`.
- `fact_account_engagement` is a health signal, not a billing input: no
  stage reads it. Its rows are intervals of one score; the score on a day is
  the row whose `[score_from, score_to)` contains it. `engagement_score` is
  a `DOUBLE`; expect NULL on each company's first interval, before its first
  daily roll-up.

## table: custom_tier

The side table finance hands over with the words "this is the contract
now" — kept outside the product, and carrying no foreign-key
guarantee.

**Override rule.** For a company + SKU + month, if `custom_tier` has rows
whose `[effective_from, effective_to]` window contains the month end, the
tiered-rating stage uses those rows and ignores `dim_rate_tier` for that
SKU. SKUs the company has no custom rows for fall back to `dim_rate_tier`
as normal. `effective_to` is inclusive; empty means still in force.

**Two pricing forms.** A row carries exactly one of `rate` (a per-unit
price, replaces the band's `dim_rate_tier.rate`) or `pct_of_list` (a
percentage applied to `dim_sku.standard_rate` for volume in that band,
replacing the company's `pct_of_list_rate` — not stacked with it).

**Selection.** The four companies are the enterprise companies with the
largest total usage volume over the run (the summed `volume` of their
seats' sessions): `CMP-00311` (4.56M units), `CMP-00079` (3.06M),
`CMP-00016` (2.41M), `CMP-00077` (2.04M). Their ladders were authored by
hand — the bands and rates are the author's data — with each
`effective_from` on one of that company's real renewal-review dates.

**Irregularities to expect.**

- `CMP-00079` has two Core ladders in sequence — five bands until
  2028-06-17, four bands from 2028-06-18 — with `ordinal` restarting at 1 in
  the second window. Its Analytics and API ladders have a single open
  window; Storage and Workflow have no custom rows.
- `CMP-00016`'s ladder starts mid-life (2029-01-10; the company signed up
  2026-03-27); earlier months rate on `dim_rate_tier`.
- `CMP-00311`'s Analytics ladder has a **coverage gap**: no band covers
  10,001–12,000 units. The spec does not say what happens to volume in the
  gap; the reference query must choose (and document) a rule.
- `CMP-00077`'s Core ladder is in `pct_of_list` form, and the company also
  carries its own negotiated `pct_of_list_rate` on `dim_account_terms`.
- A negotiated rate card lasts to the end of the paid month. `CMP-00077`
  cancels on 2030-04-05 and is `cancelling` until it is cancelled on
  2030-05-01: its April seats and usage are still billed, and its window runs
  to 2030-04-30, so they rate on its own ladder. `CMP-00311`, `CMP-00079` and `CMP-00016` are open at the end
  of the extract.
