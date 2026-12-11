## overview

The billing scenario for the inherited-complex-query teaching track: five
years (2026–2030) of a B2B SaaS vendor. The warehouse carries every billing
**input** the simulation emits — plan terms, the per-SKU rate ladder,
negotiated commercial terms per account, promotions, credits, seats and
usage — and none of the **outcomes**: there is no invoice table, no commit
balance, no applied-credit residue. Those are the reference query's job, and
the spec below is what that query implements.

The exercises themselves — a clean reference query and an inherited one per
tier, the pinned conventions, and a grader that needs only the DuckDB CLI —
live in [fabulexa_complex_queries](https://github.com/leogodin217/fabulexa_complex_queries),
which also publishes this warehouse as a ready-made DuckDB file so the track
can be run without forge.

At a glance: 533 companies (83 enterprise, 189 professional, 261 starter;
284 cancel during the run), 10,132 seats, 425,794 usage sessions, 370
credits, 7 SKUs, 10 rate bands, 5 spring promotions. The company is the
account: `dim_account`, `dim_account_terms` and `fact_account_engagement`
key it by `account_id`, `dim_company` and `fact_credit` by `company_id`, and
both carry the same `CMP-` id.

### Billing spec — the reference query's stage order

One invoice per account per calendar month. Stages run in this order; each
consumes the previous stage's output.

1. **Billable seats** — seats whose `dim_user_status` interval overlaps the
   month in the `active` state, prorated by seat-days over the month's days.
   `provisioned` and `offboarded` days are not billed. A seat inside a usage
   session, or winding down after its company's cancellation, stays
   `active` in this table (those are on `fact_seat_lifecycle_interval` as
   `using` and `offboarding`).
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
   included units: `dim_account_terms.allowance_override` when present,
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
   subscribes to (`dim_account.addon_sso` → SSO, `SKU-005`;
   `addon_support` → Premium Support, `SKU-006`).
9. **Commit drawdown** — for an enterprise account with `term_commit` > 0,
   usage charges draw the commit down across the term's months (a term is
   the interval between consecutive `dim_account_terms` versions whose
   `term_commit` changed); charges above the commit bill as overage; the
   unused balance expires at term end.
10. **Credits** — open `fact_credit` rows (issued before month end, not yet
    expired: `issued_at` + `dim_plan_terms.credit_validity_days`) apply
    FIFO by `issued_at`; a partially consumed credit carries its remainder
    forward. Credits reduce the invoice, never below zero.

**Conventions.** Month-end attribute values (stage 2, 5, 7) are the
`dim_account_terms` version whose `[valid_from, valid_to)` contains the
last instant of the month. The month an instant belongs to is read through
its `*_date_key` on `dim_date` (the local date in the export's zone, UTC),
and a month's length is the calendar's row count for that month. Volume is
in the SKU's own units; the ladder bounds are inclusive on both ends.

### Deliberate ambiguities

The spec above picks one reading. The alternatives are real, and a reviewer
of the inherited query should be able to say which one it implements.

- **Price as of when?** — month end (above) vs the instant of each usage
  event. They differ whenever terms change mid-month.
- **Band bounds and the repriced Analytics band** — `dim_rate_tier` has two
  rows for Analytics band 2: `RT-005` (0.20) retired at 2028-07-01 00:00 and
  `RT-010` (0.22) starting at that same instant. "Effective at month end"
  and "effective at event time" give different rates for the changeover
  month.
- **Allowance before or after promotion** — the spec removes promo volume
  first; netting the allowance first is the common mistake.
- **Commit terms** — read off `term_commit` version boundaries (396 changes
  after the 533 opening values) or off the review cadence itself
  (`fact_lifecycle_interval` rows in state `reviewed`, 2,686 of them); the
  two disagree whenever a review leaves the commit unchanged.

### Known traps

- The metered quantity is not a column. It lives inside the JSON
  `fact_usage_event.context` as `volume`; summing anything else sums
  nothing.
- Renewal reviews never touch `dim_company.status` (onboarding / active /
  cancelled only). The review timeline — and each credit's issuing review —
  is on `fact_lifecycle_interval`, states `reviewed` and `credit_issued`.
  That table is the account lifecycle only; the seat lifecycle is
  `fact_seat_lifecycle_interval`.
- Counting `dim_account_terms` versions does not count commit terms: of its
  3,089 versions, 929 open a new `term_commit` (the 533 opening values
  included); the other 2,160 change only the seat price. Seat price moves
  on every plan, the other three only on enterprise companies.
- There is no cancellation column on the account or its terms. A
  cancellation is the `dim_company` version whose `status` is `cancelled`,
  one hop away through `dim_account.company_id`; its `valid_from` is the
  cancellation date.
- Cancellation does not stop seat billing at once. A cancelled company's
  seats enter `offboarding` on `fact_seat_lifecycle_interval` (3,830 of
  them; 42 still there at the extract's end) and keep the `active` status
  on `dim_user_status` until each is `offboarded`, so they stay billable
  through the wind-down.
- `dim_account.account_id` and `dim_account.company_id` are the same
  `CMP-` id under two names, and `dim_user.account_id`,
  `dim_account_terms.account_id` and `fact_credit.company_id` all carry it.
  `dim_account` is one row per company; `dim_company` and
  `dim_account_terms` are version histories of the same company. Join an
  account to its status or terms as of a date, never on the id alone, or
  every version fans out.
- `dim_user.seat_number` is the seat's place in its own company's arrival
  order, 0 for the first and restarting at 0 in every company. It is not a
  user key: 473 seats are number 0. A seat's billing start is its status
  history, not its number.
- `Workflow` (`SKU-007`) launched mid-run (2028-06-01) and has no
  `dim_rate_tier` rows. An inner join to the ladder silently drops every
  Workflow session (18,640 of them).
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
  month spine grouped over all of `dim_date` includes December 2025 and all
  of 2031, which have no billing activity; take the spine from the months
  that have data when that matters.
  `fact_lifecycle_interval.ended_date_key` is NULL on an interval still open
  at the extract's end, like `ended_at`.
- `dim_account.size_band` is the customer's **headcount** band (employees),
  not its seat count. Seats are read off `dim_user_status`; a segmentation
  by `size_band` will not track billable seats and is not meant to.
- `(company_id, valid_from)` is **not unique** on `dim_company` (218
  repeated days), nor `(user_id, valid_from)` on `dim_user_status` (3,699):
  their version windows are date-grained, and a same-day status change
  (onboard-and-activate on one day, offboard on the activation day) puts two
  versions on the same date — the earlier one zero-length
  (`valid_from = valid_to`), so a half-open `[valid_from, valid_to)` as-of
  join still matches exactly one row. `CMP-00287` onboards, activates and
  is cancelled on 2028-10-31: three versions on one day, two of them
  zero-length.
  The version's identity is
  `(id, valid_from, status)`; deduping on id + date drops real history.
- `fact_account_engagement` is a health signal, not a billing input: no
  stage reads it. Its rows are intervals of one score; the score on a day is
  the row whose `[score_from, score_to)` contains it. `engagement_score` is
  text (the history value verbatim): cast it before comparing or averaging,
  and expect NULL on each company's first interval, before its first daily
  roll-up.

## table: custom_tier

The side table finance hands over with the words "this is the contract
now" — not produced by the simulation, and carrying no foreign-key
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
seats' sessions): `CMP-00311` (4.54M units), `CMP-00079` (3.06M),
`CMP-00016` (2.40M), `CMP-00077` (1.96M). Their ladders were authored by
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
- `CMP-00077` was cancelled; its window closes on the cancellation date
  (2030-04-05). `CMP-00311`, `CMP-00079` and `CMP-00016` are open at the end
  of the extract.
