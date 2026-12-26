-- What saas-billing's pages say, each sentence with the query that says it.
-- Read by tools/qa/page_numbers.py, whose docstring gives the form.
-- Billing rules of the overlay (what is billed, in which order) are the exercise's own
-- convention; what they say the data holds is queried.

CREATE VIEW sessions AS
SELECT e.*, u.account_id, (e.context ->> '$.volume')::DOUBLE AS volume
FROM dimensional.fact_usage_event e JOIN dimensional.dim_user u USING (user_id);

-- Each company's cancelling and cancelled versions, side by side.
CREATE VIEW cancellations AS
SELECT company_id,
  min(valid_from) FILTER (WHERE status = 'cancelling') AS cancelling_at,
  min(valid_from) FILTER (WHERE status = 'cancelled') AS cancelled_at
FROM dimensional.dim_company GROUP BY 1 HAVING cancelling_at IS NOT NULL;

CREATE VIEW seats AS
SELECT s.*, u.account_id, u.created_at
FROM dimensional.dim_user_status s JOIN dimensional.dim_user u USING (user_id);

-- Both status histories, one shape.
CREATE VIEW versions AS
SELECT company_id AS id, status, valid_from, valid_to FROM dimensional.dim_company
UNION ALL SELECT user_id, status, valid_from, valid_to FROM dimensional.dim_user_status;

-- Each version of the terms with the one before it.
CREATE VIEW terms AS
SELECT t.*, a.plan,
  row_number() OVER w AS version,
  lag(seat_price) OVER w AS seat_price_before,
  lag(pct_of_list_rate) OVER w AS pct_before,
  lag(committed_spend_usd) OVER w AS commit_before,
  lag(included_units_per_seat_override) OVER w AS override_before
FROM dimensional.dim_account_terms t JOIN dimensional.dim_account a USING (account_id)
WINDOW w AS (PARTITION BY account_id ORDER BY valid_from);

CREATE VIEW reviews AS
SELECT company_id, started_at FROM dimensional.fact_company_status_history
WHERE state = 'reviewed';

-- Each company's usage charge of a month, by stages 3 to 7 of the page, under both readings of the
-- price: the negotiated percentage as of month end, and as of each session. Bands, allowance and
-- seats are those of month end in both; the bands fill in the order of use.
CREATE TABLE usage_charges AS
WITH free AS (
  SELECT DISTINCT s.usage_event_id
  FROM sessions s JOIN dimensional.dim_account a USING (account_id)
  JOIN dimensional.dim_plan_terms p USING (plan)
  LEFT JOIN dimensional.dim_promotion o ON o.sku_id = s.sku_id
    AND s.occurred_at >= o.starts_at AND s.occurred_at < o.ends_at
  WHERE o.sku_id IS NOT NULL OR s.occurred_at < a.created_at + to_days(p.trial_days::INT)
), used AS (
  SELECT account_id, sku_id, date_trunc('month', occurred_at) AS month, occurred_at, volume,
    sum(volume) OVER (PARTITION BY account_id, sku_id, date_trunc('month', occurred_at)
      ORDER BY occurred_at, usage_event_id) AS upto
  FROM sessions ANTI JOIN free USING (usage_event_id)
), months AS (
  SELECT DISTINCT account_id, month, month + INTERVAL 1 MONTH AS next_month FROM used
), seat_months AS (
  SELECT m.account_id, m.month,
    sum(date_diff('day', greatest(s.valid_from, m.month),
      least(coalesce(s.valid_to, m.next_month), m.next_month)))
      / any_value(date_diff('day', m.month, m.next_month)) AS billable
  FROM months m JOIN seats s USING (account_id)
  WHERE s.status = 'active' AND s.valid_from < m.next_month
    AND coalesce(s.valid_to > m.month, true)
  GROUP BY m.account_id, m.month
), at_end AS (
  SELECT m.account_id, m.month, t.pct_of_list_rate AS pct,
    coalesce(b.billable, 0)
      * coalesce(t.included_units_per_seat_override, p.included_units_per_seat) AS allowance
  FROM months m JOIN terms t ON t.account_id = m.account_id AND t.valid_from < m.next_month
    AND coalesce(t.valid_to >= m.next_month, true)
  JOIN dimensional.dim_plan_terms p USING (plan)
  LEFT JOIN seat_months b ON b.account_id = m.account_id AND b.month = m.month
), own AS (
  SELECT m.account_id, m.month, c.sku_id, greatest(c.from_units - 1, 0) AS above,
    c.to_units, c.rate, c.pct_of_list
  FROM months m JOIN dimensional.custom_tier c ON c.account_id = m.account_id
    AND c.effective_from < m.next_month
    AND coalesce(c.effective_to >= m.next_month - INTERVAL 1 DAY, true)
), standard AS (
  SELECT m.account_id, m.month, k.sku_id, coalesce(r.from_units, 0) AS above,
    r.to_units, coalesce(r.rate, k.standard_rate) AS rate, NULL AS pct_of_list
  FROM months m CROSS JOIN dimensional.dim_sku k
  LEFT JOIN dimensional.dim_rate_tier r ON r.sku_id = k.sku_id
    AND r.effective_from < m.next_month AND coalesce(r.effective_to >= m.next_month, true)
  WHERE k.billing_model = 'metered'
), bands AS (
  FROM own UNION ALL FROM standard ANTI JOIN own USING (account_id, month, sku_id)
), billed AS (
  SELECT u.*, e.pct, greatest(0, upto - if(sku_id = 'SKU-001', allowance, 0)) AS last_unit,
    greatest(0, upto - volume - if(sku_id = 'SKU-001', allowance, 0)) AS first_unit
  FROM used u JOIN at_end e USING (account_id, month)
), rated AS (
  SELECT u.account_id, u.month, u.occurred_at, u.pct, b.rate,
    k.standard_rate * b.pct_of_list AS own_price,
    greatest(0, least(last_unit, coalesce(b.to_units, last_unit)) - greatest(first_unit, b.above))
      AS units
  FROM billed u JOIN bands b USING (account_id, month, sku_id)
  JOIN dimensional.dim_sku k USING (sku_id)
)
SELECT u.account_id, u.month,
  round(sum(units * coalesce(own_price, rate * pct) / 100), 2) AS at_month_end,
  round(sum(units * coalesce(own_price, rate * t.pct_of_list_rate) / 100), 2) AS at_use
FROM rated u ASOF JOIN terms t ON t.account_id = u.account_id AND u.occurred_at >= t.valid_from
GROUP BY u.account_id, u.month;

-- ---- the vendor at a glance -------------------------------------------------

-- @ README.md
-- > a B2B SaaS vendor's billing inputs, {} years
SELECT date_diff('day', min(created_at), (SELECT max(occurred_at) FROM sessions)) / 365.25
FROM dimensional.dim_account;

-- @ README.md
-- > A B2B SaaS vendor from {} to {}. {} companies sign up ({} enterprise, {} professional, {}
--   starter)
SELECT year(min(created_at)), (SELECT year(max(occurred_at)) FROM sessions), count(*),
  count(*) FILTER (WHERE plan = 'enterprise'), count(*) FILTER (WHERE plan = 'professional'),
  count(*) FILTER (WHERE plan = 'starter')
FROM dimensional.dim_account;

-- @ README-overlay.md
-- > {} years ({}–{}) of a B2B SaaS vendor.
SELECT date_diff('day', min(created_at), (SELECT max(occurred_at) FROM sessions)) / 365.25,
  year(min(created_at)), (SELECT year(max(occurred_at)) FROM sessions)
FROM dimensional.dim_account;

-- @ README.md
-- > a repeating renewal review that {sometimes issues a credit} and, for {} of them, cancellation:
--   {a company that cancels runs to the end of that month and is cancelled on the 1st} ({} are still
--   cancelling when the data ends, {at the last instant of 2030}).
SELECT
  (SELECT count(*) FROM dimensional.fact_credit) / (SELECT count(*) FROM reviews) BETWEEN 0.05 AND 0.4,
  count(*),
  bool_and(cancelled_at = date_trunc('month', cancelling_at) + INTERVAL 1 MONTH),
  count(*) FILTER (WHERE cancelled_at IS NULL),
  (SELECT max(occurred_at) BETWEEN TIMESTAMP '2030-12-31 23:00' AND TIMESTAMP '2030-12-31 23:59:59.999999'
    FROM sessions)
FROM cancellations;

-- @ README.md
-- > {Each company draws its own seats while its subscription runs}, {} users over {} companies
SELECT
  (SELECT bool_and(u.created_at >= a.created_at
      AND (c.cancelled_at IS NULL OR u.created_at < c.cancelled_at))
    FROM dimensional.dim_user u JOIN dimensional.dim_account a USING (account_id)
    LEFT JOIN cancellations c ON c.company_id = a.company_id),
  count(*), count(DISTINCT account_id)
FROM dimensional.dim_user;

-- The middle idle interval lasts about a week.
-- @ README.md
-- > each seat cycles between {idle weeks} and usage sessions ({} of them) {until its company is
--   cancelled, when every seat closes at once}.
SELECT
  (SELECT median(epoch(ended_at - started_at)) / 86400 BETWEEN 5 AND 14
    FROM dimensional.fact_user_status_history WHERE state = 'active'),
  (SELECT count(*) FROM dimensional.fact_usage_event),
  (SELECT count(*) = count(c.cancelled_at) AND bool_and(s.started_at = c.cancelled_at)
      AND count(*) = (SELECT count(*) FROM dimensional.dim_user u JOIN cancellations d
        ON d.company_id = u.account_id AND d.cancelled_at IS NOT NULL)
    FROM dimensional.fact_user_status_history s JOIN dimensional.dim_user USING (user_id)
    LEFT JOIN cancellations c ON c.company_id = account_id WHERE s.state = 'offboarded');

-- @ README.md
-- > The catalogue is {} SKUs, a {}-band rate ladder, {} plan tiers and {} {spring} promotions;
--   renewal reviews issue {} credits.
SELECT
  (SELECT count(*) FROM dimensional.dim_sku), (SELECT count(*) FROM dimensional.dim_rate_tier),
  (SELECT count(*) FROM dimensional.dim_plan_terms), count(*),
  bool_and(month(starts_at) = 3 AND name LIKE 'Spring%'),
  (SELECT count(*) FROM dimensional.fact_credit)
FROM dimensional.dim_promotion;

-- @ README-overlay.md
-- > At a glance: {} companies ({} enterprise, {} professional, {} starter; {} cancel during the run,
--   {} of them cancelled by its end), {} seats, {} usage sessions, {} credits, {} SKUs, {} rate
--   bands, {} {spring} promotions.
SELECT
  (SELECT count(*) FROM dimensional.dim_account),
  (SELECT count(*) FROM dimensional.dim_account WHERE plan = 'enterprise'),
  (SELECT count(*) FROM dimensional.dim_account WHERE plan = 'professional'),
  (SELECT count(*) FROM dimensional.dim_account WHERE plan = 'starter'),
  (SELECT count(*) FROM cancellations), (SELECT count(cancelled_at) FROM cancellations),
  (SELECT count(*) FROM dimensional.dim_user), (SELECT count(*) FROM dimensional.fact_usage_event),
  (SELECT count(*) FROM dimensional.fact_credit), (SELECT count(*) FROM dimensional.dim_sku),
  (SELECT count(*) FROM dimensional.dim_rate_tier), (SELECT count(*) FROM dimensional.dim_promotion),
  (SELECT bool_and(month(starts_at) = 3 AND name LIKE 'Spring%') FROM dimensional.dim_promotion);

-- @ README.md
-- > The warehouse carries every billing input and {none of the outcomes: no invoice, commit balance
--   or applied credit is stored}
SELECT count(*) = 0 FROM duckdb_columns()
WHERE database_name = 'dimensional'
  AND regexp_matches(table_name || ' ' || column_name, 'invoice|balance|applied|consumed|billed');

-- @ README-overlay.md
-- > and {none of the **outcomes**: there is no invoice table, no commit balance, no applied-credit
--   residue}.
SELECT count(*) = 0 FROM duckdb_columns()
WHERE database_name = 'dimensional'
  AND regexp_matches(table_name || ' ' || column_name, 'invoice|balance|applied|consumed|billed');

-- @ README-overlay.md
-- > by `company_id`, and {both carry the same `CMP-` id}.
SELECT bool_and(account_id = company_id AND account_id LIKE 'CMP-%') FROM dimensional.dim_account;

-- @ README.md
-- > {The dimensional export writes no empty table};
SELECT min(estimated_size) > 0 FROM duckdb_tables() WHERE database_name = 'dimensional';

-- @ README.md
-- > The supplement `custom_tier`, {} rows: negotiated price ladders for {} {enterprise} companies
SELECT count(*), count(DISTINCT account_id), bool_and(plan = 'enterprise')
FROM dimensional.custom_tier LEFT JOIN dimensional.dim_account USING (account_id);

-- @ README.md
-- > the emit's own anchor ({2026-01-01T00:00} UTC)
SELECT min(launched_at) = TIMESTAMP '2026-01-01' FROM dimensional.dim_sku;

-- The months from the emit's anchor to the last session.
-- @ README.md
-- > after {} runs it equals the full export
SELECT date_diff('month', (SELECT min(launched_at) FROM dimensional.dim_sku), max(occurred_at)) + 1
FROM sessions;

-- @ README.md
-- > `dim_date` spans {} to {}: {the month before the first company signs up and the year after the
--   run}, so {a month-recursive credit ledger has an anchor month and a credit's expiry still keys
--   into the calendar}.
SELECT min(date), max(date),
  min(date) = (SELECT date_trunc('month', min(created_at)) - INTERVAL 1 MONTH FROM dimensional.dim_account)
    AND year(max(date)) = (SELECT year(max(occurred_at)) + 1 FROM sessions),
  (SELECT max(issued_at::DATE + credit_validity_days::INT) FROM dimensional.fact_credit
    JOIN dimensional.dim_account USING (company_id) JOIN dimensional.dim_plan_terms USING (plan))
    <= max(date)
FROM dimensional.dim_date;

-- ---- the billing spec: what it says the data holds --------------------------

-- @ README-overlay.md
-- > {A seat inside a usage session stays `active` in this table} (that is `using` on
--   `fact_user_status_history`), and {so does every active seat of a `cancelling` company until 00:00
--   on the 1st, when the company is cancelled and every seat is `offboarded` at that instant}.
SELECT
  (SELECT count(*) > 0 AND count(*) = count(s.user_id)
    FROM dimensional.fact_user_status_history h LEFT JOIN seats s
      ON s.user_id = h.user_id AND s.status = 'active' AND h.started_at >= s.valid_from
      AND (s.valid_to IS NULL OR h.started_at < s.valid_to)
    WHERE h.state = 'using'),
  (SELECT bool_and(valid_to IS NOT DISTINCT FROM cancelled_at) FROM seats
    JOIN cancellations ON company_id = account_id WHERE status = 'active')
  AND (SELECT bool_and(h.started_at = c.cancelled_at AND day(h.started_at) = 1)
    FROM dimensional.fact_user_status_history h JOIN dimensional.dim_user USING (user_id)
    LEFT JOIN cancellations c ON c.company_id = account_id WHERE h.state = 'offboarded')
  AND (SELECT count(*) = 0 FROM dimensional.dim_user u JOIN cancellations c
      ON c.company_id = u.account_id AND c.cancelled_at IS NOT NULL
    WHERE NOT EXISTS (FROM seats s WHERE s.user_id = u.user_id AND s.status = 'offboarded'));

-- @ README-overlay.md
-- > A seat active from {15:18 on one day to 00:00 two days later} has {} seat-days, and {the
--   subtraction holds} {} {whole day}.
WITH seat AS (SELECT TIMESTAMP '2026-01-04 15:18' AS valid_from, TIMESTAMP '2026-01-06' AS valid_to)
SELECT true, date_diff('day', valid_from, valid_to), true, date_part('day', valid_to - valid_from), true
FROM seat;

-- @ README-overlay.md
-- > {summed by the SKU each session bound; only `billing_model = metered` SKUs rate}.
SELECT count(*) = count(k.sku_id) AND bool_and(k.billing_model = 'metered')
FROM dimensional.fact_usage_event e LEFT JOIN dimensional.dim_sku k USING (sku_id);

-- Both kinds of volume that go unbilled exist.
-- @ README-overlay.md
-- > {is removed before anything else, as is all volume inside the account's free trial}
SELECT
  (SELECT count(*) > 0 FROM sessions s JOIN dimensional.dim_promotion p ON p.sku_id = s.sku_id
    AND s.occurred_at >= p.starts_at AND s.occurred_at < p.ends_at)
  AND (SELECT count(*) > 0 FROM sessions s JOIN dimensional.dim_account a USING (account_id)
    JOIN dimensional.dim_plan_terms USING (plan)
    WHERE s.occurred_at < a.created_at + to_days(trial_days::INT));

-- @ README-overlay.md
-- > **Allowance** — {Core (`SKU-001`)} volume is netted
SELECT name = 'Core' FROM dimensional.dim_sku WHERE sku_id = 'SKU-001';

-- @ README-overlay.md
-- > {A metered SKU with no ladder at all (`Workflow`, `SKU-007`)} rates at
SELECT list(k.name || ' ' || k.sku_id) = ['Workflow SKU-007'] FROM dimensional.dim_sku k
ANTI JOIN dimensional.dim_rate_tier USING (sku_id) WHERE k.billing_model = 'metered';

-- @ README-overlay.md
-- > `dim_sku.flat_fee` for each `flat` SKU the account subscribes to ({`dim_account.has_sso_addon` →
--   SSO, `SKU-005`; `has_premium_support_addon` → Premium Support, `SKU-006`}).
SELECT list(sku_id || ' ' || name ORDER BY sku_id) = ['SKU-005 SSO', 'SKU-006 Premium Support']
  AND count(flat_fee) = count(*)
FROM dimensional.dim_sku WHERE billing_model = 'flat';

-- @ README-overlay.md
-- > (the first band starts at {} and includes it), so {each band's `from_units` is the `to_units` of
--   the band below} and a volume of exactly {} belongs to the lower band.
SELECT max(b.from_units) FILTER (WHERE b.ordinal = 1),
  bool_and(b.from_units = below.to_units) FILTER (WHERE b.ordinal > 1)
    AND count(DISTINCT below.sku_id) = 3,
  max(b.to_units) FILTER (WHERE b.sku_id = 'SKU-001' AND b.ordinal = 1)
FROM dimensional.dim_rate_tier b LEFT JOIN dimensional.dim_rate_tier below
  ON below.sku_id = b.sku_id AND below.ordinal = b.ordinal - 1;

-- The one band that does not start just above the band below is the gap the page names.
-- @ README-overlay.md
-- > `custom_tier` writes its bounds the other way, {inclusive on both ends (`from_units` is one more
--   than the band below's `to_units`)}:
SELECT count(*) FILTER (WHERE from_units = below + 1) = count(below) - 1
  AND list(account_id || ' ' || ordinal) FILTER (WHERE from_units <> below + 1) = ['CMP-00311 4']
FROM (
  SELECT *, lag(to_units) OVER (PARTITION BY account_id, sku_id, effective_from ORDER BY ordinal) AS below
  FROM dimensional.custom_tier
);

-- @ README-overlay.md
-- > {No session's volume is a whole number here}, so a total could fall between two
--   `custom_tier` bands, where a `BETWEEN` join finds none; {no company's summed volume for a month
--   does}.
SELECT (SELECT bool_and(volume <> floor(volume)) FROM sessions), count(*) = 0
FROM (
  SELECT account_id, sku_id, last_day(occurred_at) AS month_end, sum(volume) AS total
  FROM sessions GROUP BY ALL
) JOIN dimensional.custom_tier USING (account_id, sku_id)
WHERE month_end BETWEEN effective_from AND coalesce(effective_to, month_end)
  AND total > to_units AND total < to_units + 1;

-- ---- deliberate ambiguities -------------------------------------------------

-- @ README-overlay.md
-- > {Standard prices change on the 1st of a month}, and for them both readings give the same
--   bill. {An enterprise company's percentage of the list rate changes at a review}, which can
--   fall on {any day}, and then the readings can give {two} bills.
WITH moved AS (SELECT * FROM terms WHERE pct_of_list_rate <> pct_before)
SELECT (SELECT bool_and(effective_from = date_trunc('month', effective_from)
    AND coalesce(effective_to = date_trunc('month', effective_to), true)) FROM dimensional.dim_rate_tier),
  (SELECT bool_and(plan = 'enterprise') FROM moved) AND (SELECT count(*) = 0 FROM moved ANTI JOIN reviews
    ON reviews.company_id = moved.account_id AND reviews.started_at = moved.valid_from),
  (SELECT count(DISTINCT day(valid_from)) = 31 FROM moved),
  (SELECT count(*) > 0 FROM usage_charges WHERE abs(at_month_end - at_use) >= 0.01);

-- @ README-overlay.md
-- > `CMP-00079` gets new terms on {2029-09-30} at {20:13}: it now pays {} percent of the list rate
--   for usage instead of {}. As of month end, all of September's usage is charged at {} percent:
--   ${}. At the instant of use, only the last {} of its {} sessions are: ${}. {Both charges are
--   above} the company's commit of ${}, so the ${} between them reaches the invoice.
SELECT valid_from::DATE = DATE '2029-09-30', strftime(valid_from, '%H:%M') = '20:13',
  pct_of_list_rate, pct_before, pct_of_list_rate, at_month_end,
  (SELECT count(*) FROM sessions s WHERE s.account_id = t.account_id AND s.occurred_at >= valid_from
    AND s.occurred_at < month + INTERVAL 1 MONTH),
  (SELECT count(*) FROM sessions s WHERE s.account_id = t.account_id
    AND date_trunc('month', s.occurred_at) = month),
  at_use, least(at_month_end, at_use) > committed_spend_usd, committed_spend_usd, at_use - at_month_end
FROM terms t JOIN usage_charges USING (account_id)
WHERE account_id = 'CMP-00079' AND month = DATE '2029-09-01' AND date_trunc('month', valid_from) = month;

-- @ README-overlay.md
-- > In {May 2028} it goes the other way: the same company moves from {} to {} percent {on the 27th},
--   and the charge is ${} as of month end and ${} at the instant of use. There the new commit
--   of ${} {covers either charge},
SELECT month = DATE '2028-05-01', pct_before, pct_of_list_rate, day(valid_from) = 27,
  at_month_end, at_use, committed_spend_usd, greatest(at_month_end, at_use) < committed_spend_usd
FROM terms t JOIN usage_charges USING (account_id)
WHERE account_id = 'CMP-00079' AND month = DATE '2028-05-01' AND date_trunc('month', valid_from) = month;

-- @ README-overlay.md
-- > the readings differ on {} monthly usage charges of {} companies, by ${} in all.
SELECT count(*), count(DISTINCT account_id), sum(abs(at_month_end - at_use))
FROM usage_charges WHERE abs(at_month_end - at_use) >= 0.01;

-- @ README-overlay.md
-- > that September evening it falls from ${} to ${}.
SELECT seat_price_before, seat_price FROM terms
WHERE account_id = 'CMP-00079' AND valid_from::DATE = DATE '2029-09-30';

-- @ README-overlay.md
-- > `dim_rate_tier` has {} rows for Analytics band {}: `RT-005` ({}) retired at {2028-07-01 00:00} and
--   `RT-010` ({}) {starting at that same instant}.
SELECT count(*), min(ordinal), max(rate) FILTER (WHERE rate_tier_id = 'RT-005'),
  max(effective_to) FILTER (WHERE rate_tier_id = 'RT-005') = TIMESTAMP '2028-07-01',
  max(rate) FILTER (WHERE rate_tier_id = 'RT-010'),
  max(effective_from) FILTER (WHERE rate_tier_id = 'RT-010')
    = max(effective_to) FILTER (WHERE rate_tier_id = 'RT-005')
FROM dimensional.dim_rate_tier JOIN dimensional.dim_sku USING (sku_id)
WHERE name = 'Analytics' AND ordinal = (SELECT ordinal FROM dimensional.dim_rate_tier
  WHERE rate_tier_id = 'RT-005');

-- Analytics sessions in the month the price changed, and those whose own instant and month end
-- find different rows of the ladder.
-- @ README-overlay.md
-- > "effective at month end" and "effective at event time" {give the same bill}: {it changed at
--   00:00 on the 1st},
WITH changed AS (
  SELECT sku_id, effective_from AS changed_at FROM dimensional.dim_rate_tier WHERE rate_tier_id = 'RT-010'
)
SELECT count(*) FILTER (WHERE date_trunc('month', occurred_at) = date_trunc('month', changed_at)) > 0
    AND count(*) FILTER (WHERE (occurred_at >= changed_at)
      <> (date_trunc('month', occurred_at) + INTERVAL 1 MONTH > changed_at)) = 0,
  bool_and(changed_at = date_trunc('month', changed_at))
FROM sessions JOIN changed USING (sku_id);

-- @ README-overlay.md
-- > here they never do: {all} {} {promotions are on Analytics and the allowance nets only Core}.
SELECT count(*) = count(*) FILTER (WHERE k.name = 'Analytics'), count(*),
  bool_and(sku_id <> 'SKU-001')
FROM dimensional.dim_promotion p JOIN dimensional.dim_sku k USING (sku_id);

-- The allowance of a month is the seats active in it, by day, times the included units. Netted
-- first, it is spent in the order of use, on trial volume too.
-- @ README-overlay.md
-- > The free trial, whose volume the same stage removes, does reach Core: {} companies use it
--   during their trial, and {netting the allowance first overbills some of them}.
WITH core AS (
  SELECT s.account_id, date_trunc('month', s.occurred_at) AS month, s.occurred_at, s.volume,
    s.occurred_at < a.created_at + to_days(p.trial_days::INT) AS free,
    coalesce(t.included_units_per_seat_override, p.included_units_per_seat) AS included
  FROM sessions s JOIN dimensional.dim_account a USING (account_id)
  JOIN dimensional.dim_plan_terms p USING (plan)
  JOIN terms t ON t.account_id = s.account_id AND t.version = 1
  WHERE s.sku_id = 'SKU-001'
), trial_months AS (
  SELECT DISTINCT account_id, month FROM core WHERE free
), billable AS (
  SELECT m.account_id, m.month, sum(greatest(0, date_diff('day',
    greatest(s.valid_from, m.month),
    least(coalesce(s.valid_to, m.month + INTERVAL 1 MONTH), m.month + INTERVAL 1 MONTH)
  )) / day(last_day(m.month))) AS seats
  FROM trial_months m JOIN seats s ON s.account_id = m.account_id AND s.status = 'active'
  GROUP BY ALL
), running AS (
  SELECT core.*, coalesce(b.seats, 0) * included AS allowance,
    sum(volume) OVER (PARTITION BY core.account_id, core.month ORDER BY occurred_at) AS used
  FROM core JOIN trial_months USING (account_id, month)
  LEFT JOIN billable b USING (account_id, month)
), billed AS (
  SELECT account_id,
    greatest(coalesce(sum(volume) FILTER (WHERE NOT free), 0) - any_value(allowance), 0) AS trial_first,
    coalesce(sum(least(volume, greatest(used - allowance, 0))) FILTER (WHERE NOT free), 0)
      AS allowance_first
  FROM running GROUP BY account_id, month
)
SELECT count(DISTINCT account_id), count(*) FILTER (WHERE allowance_first > trial_first + 1) > 0
FROM billed;

-- @ README-overlay.md
-- > read off `committed_spend_usd` version boundaries ({} changes after the {} opening values) or off
--   the review cadence itself
SELECT count(*) FILTER (WHERE version > 1 AND committed_spend_usd <> commit_before),
  count(*) FILTER (WHERE version = 1)
FROM terms;

-- @ README-overlay.md
-- > (`fact_company_status_history` rows in state `reviewed`, {} of them); {the two disagree whenever
--   a review leaves the commit unchanged}.
SELECT count(*), count(*) FILTER (WHERE t.account_id IS NULL) > 0
FROM reviews r LEFT JOIN terms t ON t.account_id = r.company_id AND t.valid_from = r.started_at
  AND t.committed_spend_usd <> t.commit_before;

-- @ README-overlay.md
-- > Here {that happens only to companies without a commit (every starter and professional company)};
--   {each review of an enterprise company changes its commit}, so for the companies that have one
--   {both readings give the same terms}.
SELECT
  bool_and(now.committed_spend_usd = 0 AND now.plan IN ('starter', 'professional'))
    FILTER (WHERE new.account_id IS NULL)
    AND (SELECT bool_and((committed_spend_usd = 0) = (plan IN ('starter', 'professional'))) FROM terms),
  bool_and(new.account_id IS NOT NULL) FILTER (WHERE now.plan = 'enterprise'),
  count(new.account_id) = (SELECT count(*) FROM terms WHERE committed_spend_usd <> commit_before)
FROM reviews r
JOIN terms now ON now.account_id = r.company_id AND r.started_at >= now.valid_from
  AND (now.valid_to IS NULL OR r.started_at < now.valid_to)
LEFT JOIN terms new ON new.account_id = r.company_id AND new.valid_from = r.started_at
  AND new.committed_spend_usd <> new.commit_before;

-- ---- known traps ------------------------------------------------------------

-- @ README-overlay.md
-- > It lives inside the JSON `fact_usage_event.context` as `volume`; {summing anything else sums
--   nothing}.
-- The volume is the payload's one key, and no other column of the table is a measure.
SELECT (SELECT bool_and(json_keys(context) = ['volume']) FROM dimensional.fact_usage_event)
  AND (SELECT list(column_name ORDER BY column_name) FROM duckdb_columns()
    WHERE database_name = 'dimensional' AND table_name = 'fact_usage_event'
      AND data_type NOT IN ('VARCHAR', 'TIMESTAMP')) = ['occurred_date_key', 'usage_event_id'];

-- @ README.md
-- > The metered volume is not a column: {it is the `volume` key of `fact_usage_event`'s JSON
--   `context`}.
SELECT bool_and(json_keys(context) = ['volume']) FROM dimensional.fact_usage_event;

-- @ README-overlay.md
-- > {Renewal reviews never touch `dim_company.status` (onboarding / active / cancelling / cancelled
--   only)}. The review timeline — and {each credit's issuing review} — is on
--   `fact_company_status_history`, states `reviewed` and `credit_issued`. {That table is the account
--   lifecycle only}
SELECT
  (SELECT list(DISTINCT status ORDER BY status) = ['active', 'cancelled', 'cancelling', 'onboarding']
      AND count(*) = count(DISTINCT (company_id, status)) FROM dimensional.dim_company),
  (SELECT count(*) = count(h.company_id) AND bool_and(h.before = 'reviewed')
    FROM dimensional.fact_credit c LEFT JOIN (
      SELECT *, lag(state) OVER (PARTITION BY company_id ORDER BY started_at) AS before
      FROM dimensional.fact_company_status_history
    ) h ON h.company_id = c.company_id AND h.started_at = c.issued_at AND h.state = 'credit_issued'),
  (SELECT list(DISTINCT state ORDER BY state) = ['active', 'cancelled', 'cancelling',
      'credit_issued', 'onboarding', 'reviewed'] FROM dimensional.fact_company_status_history);

-- @ README.md
-- > {Renewal reviews never change `dim_company`'s status}; {the reviews and credits are states on
--   `fact_company_status_history`}.
SELECT
  (SELECT count(*) = count(DISTINCT (company_id, status))
      AND bool_and(status IN ('onboarding', 'active', 'cancelling', 'cancelled'))
    FROM dimensional.dim_company),
  (SELECT count(DISTINCT state) = 2 FROM dimensional.fact_company_status_history
    WHERE state IN ('reviewed', 'credit_issued'));

-- @ README-overlay.md
-- > of its {} versions, {} open a new `committed_spend_usd` (the {} opening values included); the
--   other {} {change only the seat price}. {Seat price moves on every plan, the other three only on
--   enterprise companies}.
WITH marked AS (
  SELECT *, version = 1 OR committed_spend_usd <> commit_before AS new_commit,
    pct_of_list_rate <> pct_before
      OR included_units_per_seat_override IS DISTINCT FROM override_before AS other_changed
  FROM terms
)
SELECT count(*), count(*) FILTER (WHERE new_commit), count(*) FILTER (WHERE version = 1),
  count(*) FILTER (WHERE NOT new_commit),
  bool_and(NOT other_changed AND seat_price <> seat_price_before) FILTER (WHERE NOT new_commit),
  count(DISTINCT plan) FILTER (WHERE version > 1 AND seat_price <> seat_price_before) = 3
    AND bool_and(plan = 'enterprise') FILTER (WHERE version > 1 AND (new_commit OR other_changed))
FROM marked;

-- @ README-overlay.md
-- > {There is no cancellation column on the account or its terms}. A cancellation is {} `dim_company`
--   versions
SELECT
  (SELECT count(*) = 0 FROM duckdb_columns() WHERE database_name = 'dimensional'
    AND table_name IN ('dim_account', 'dim_account_terms') AND column_name LIKE '%cancel%'),
  (SELECT max(n) FROM (SELECT count(*) AS n FROM dimensional.dim_company
    WHERE status IN ('cancelling', 'cancelled') GROUP BY company_id));

-- @ README-overlay.md
-- > {`status` = `cancelling` from the moment the company cancels, then `cancelled` from 00:00 on the 1st
--   of the next month}. {The `cancelled` version's `valid_from` is the moment billing stops}; a
--   query that looks only for `cancelled` misses the {} companies still `cancelling` at the end of the data.
SELECT
  (SELECT bool_and(cancelled_at = date_trunc('month', cancelling_at) + INTERVAL 1 MONTH) FROM cancellations)
    AND (SELECT bool_and(started_at = date_trunc('month', started_at))
      FROM dimensional.fact_company_status_history WHERE state = 'cancelled')
    AND (SELECT bool_and(started_at = cancelling_at) FROM dimensional.fact_company_status_history
      JOIN cancellations USING (company_id) WHERE state = 'cancelling'),
  (SELECT bool_and(s.valid_to = c.cancelled_at) FROM seats s JOIN cancellations c
      ON c.company_id = s.account_id WHERE s.status = 'active' AND c.cancelled_at IS NOT NULL)
    AND (SELECT count(*) = 0 FROM sessions s JOIN cancellations c ON c.company_id = s.account_id
      WHERE s.occurred_at >= c.cancelled_at),
  count(*) FILTER (WHERE cancelled_at IS NULL)
FROM cancellations;

-- @ README-overlay.md
-- > {Through the rest of that month the company's seats stay `active` on `dim_user_status`}, {keep
--   their usage}, and {can still be added}; at the instant the company is cancelled {every seat closes
--   into `offboarded`} ({} seats).
SELECT
  (SELECT bool_and(valid_to IS NOT DISTINCT FROM cancelled_at) FROM seats
    JOIN cancellations ON company_id = account_id WHERE status = 'active'),
  (SELECT count(*) > 1000 FROM sessions s JOIN cancellations c ON c.company_id = s.account_id
    WHERE s.occurred_at > c.cancelling_at),
  (SELECT count(*) > 50 FROM dimensional.dim_user u JOIN dimensional.fact_company_status_history h
      ON h.company_id = u.account_id AND h.state = 'cancelling' AND u.created_at > h.started_at),
  (SELECT count(*) = (SELECT count(*) FROM seats WHERE status = 'offboarded')
    FROM dimensional.dim_user u JOIN cancellations c ON c.company_id = u.account_id
    WHERE c.cancelled_at IS NOT NULL),
  (SELECT count(*) FROM seats JOIN cancellations ON company_id = account_id
    WHERE status = 'offboarded' AND valid_from = cancelled_at);

-- @ README-overlay.md
-- > {Seats and usage both end with the last paid month: no seat is billed after its company's
--   `cancelled` version starts, and none winds down after it}.
SELECT
  (SELECT count(*) = 0 FROM seats s JOIN cancellations c ON c.company_id = s.account_id
    WHERE c.cancelled_at IS NOT NULL AND s.status <> 'offboarded'
      AND (s.valid_to IS NULL OR s.valid_to > c.cancelled_at))
  AND (SELECT count(*) = 0 FROM sessions s JOIN cancellations c ON c.company_id = s.account_id
    WHERE s.occurred_at >= c.cancelled_at)
  AND (SELECT count(*) = 0 FROM dimensional.fact_user_status_history h
    JOIN dimensional.dim_user USING (user_id) JOIN cancellations c ON c.company_id = account_id
    WHERE h.started_at > c.cancelled_at);

-- @ README-overlay.md
-- > {are the same `CMP-` id under two names, and `dim_user.account_id`, `dim_account_terms.account_id`
--   and `fact_credit.company_id` all carry it}. {`dim_account` is one row per company}; {`dim_company`
--   and `dim_account_terms` are version histories of the same company}.
SELECT bool_and(account_id = company_id)
    AND (SELECT count(*) = 0 FROM (SELECT account_id FROM dimensional.dim_user
      UNION SELECT account_id FROM dimensional.dim_account_terms
      UNION SELECT company_id FROM dimensional.fact_credit)
      ANTI JOIN dimensional.dim_account USING (account_id)),
  count(*) = count(DISTINCT company_id)
    AND count(*) = (SELECT count(DISTINCT company_id) FROM dimensional.dim_company),
  (SELECT count(*) > 2 * count(DISTINCT company_id) FROM dimensional.dim_company)
    AND (SELECT count(*) > 2 * count(DISTINCT account_id) FROM dimensional.dim_account_terms)
FROM dimensional.dim_account;

-- @ README.md
-- > The company is the account: {`account_id` and `company_id` carry the same `CMP-` id}.
--   {`dim_company` and `dim_account_terms` are version histories of that company};
SELECT bool_and(account_id = company_id AND account_id LIKE 'CMP-%'),
  (SELECT count(*) > 2 * count(DISTINCT company_id) FROM dimensional.dim_company)
    AND (SELECT count(*) > 2 * count(DISTINCT account_id) FROM dimensional.dim_account_terms)
FROM dimensional.dim_account;

-- @ README.md
-- > {A seat's place in its company is not a column}. {Number a company's seats in the order they were
--   created}
-- No two seats of a company were created at one instant, so the order is one order.
SELECT
  (SELECT count(*) = 0 FROM duckdb_columns() WHERE database_name = 'dimensional'
    AND table_name IN ('dim_user', 'dim_user_status')
    AND regexp_matches(column_name, 'number|ordinal|seat|position')),
  count(*) = count(DISTINCT (account_id, created_at))
FROM dimensional.dim_user;

-- @ README-overlay.md
-- > `Workflow` (`SKU-007`) {launched mid-run} ({}) and has {no `dim_rate_tier` rows}. {An inner join to
--   the ladder silently drops every Workflow session} ({} of them).
SELECT
  (SELECT launched_at BETWEEN TIMESTAMP '2027-01-01' AND TIMESTAMP '2030-01-01' FROM dimensional.dim_sku
    WHERE name = 'Workflow'),
  (SELECT launched_at::DATE FROM dimensional.dim_sku WHERE sku_id = 'SKU-007' AND name = 'Workflow'),
  (SELECT count(*) = 0 FROM dimensional.dim_rate_tier WHERE sku_id = 'SKU-007'),
  (SELECT count(*) = 0 FROM sessions JOIN dimensional.dim_rate_tier USING (sku_id)
    WHERE sku_id = 'SKU-007'),
  (SELECT count(*) FROM sessions WHERE sku_id = 'SKU-007');

-- @ README.md
-- > {Workflow has no `dim_rate_tier` rows}: {an inner join to the ladder drops all} {} Workflow
--   sessions.
SELECT (SELECT count(*) = 0 FROM dimensional.dim_rate_tier WHERE sku_id = 'SKU-007'),
  count(r.sku_id) = 0, count(DISTINCT usage_event_id)
FROM dimensional.fact_usage_event JOIN dimensional.dim_sku k USING (sku_id)
LEFT JOIN dimensional.dim_rate_tier r USING (sku_id) WHERE k.name = 'Workflow';

-- @ README-overlay.md
-- > {The Analytics band-2 repricing is a **new row** in `dim_rate_tier` with its own
--   `effective_from`}, not a change to the old one — filter by effective window or {you will
--   double-count the band}.
SELECT count(*) = 2 AND count(DISTINCT rate) = 2 AND count(DISTINCT effective_from) = 2,
  count(DISTINCT (from_units, to_units)) = 1
FROM dimensional.dim_rate_tier JOIN dimensional.dim_sku USING (sku_id)
WHERE name = 'Analytics' AND ordinal = 2;

-- @ README-overlay.md
-- > `dim_date` spans {} to {}: the {} run years ({}–{}), {the month before the first company signed
--   up} ({}; the anchor month of a month-recursive credit ledger), and {the year after the run}
SELECT min(date), max(date),
  (SELECT count(DISTINCT year(occurred_at)) FROM sessions),
  (SELECT min(year(occurred_at)) FROM sessions), (SELECT max(year(occurred_at)) FROM sessions),
  min(date) = (SELECT date_trunc('month', min(created_at)) - INTERVAL 1 MONTH FROM dimensional.dim_account),
  (SELECT min(created_at)::DATE FROM dimensional.dim_account),
  year(max(date)) = (SELECT year(max(occurred_at)) + 1 FROM sessions)
FROM dimensional.dim_date;

-- @ README-overlay.md
-- > so {a credit's expiry or a term end a year out still keys into the calendar}.
SELECT max(issued_at::DATE + credit_validity_days::INT) <= (SELECT max(date) FROM dimensional.dim_date)
  AND (SELECT max(valid_from) + INTERVAL 1 YEAR FROM dimensional.dim_account_terms)
    < (SELECT max(date) + 1 FROM dimensional.dim_date)
FROM dimensional.fact_credit JOIN dimensional.dim_account USING (company_id)
JOIN dimensional.dim_plan_terms USING (plan);

-- @ README-overlay.md
-- > {includes December 2025 and all of 2031, which have no billing activity};
SELECT
  (SELECT count(*) = 13 FROM (SELECT DISTINCT year, month FROM dimensional.dim_date
    WHERE (year, month) = (2025, 12) OR year = 2031))
  AND (SELECT count(*) = 0 FROM (
    SELECT occurred_at AS moment FROM dimensional.fact_usage_event
    UNION ALL SELECT issued_at FROM dimensional.fact_credit
    UNION ALL SELECT valid_from FROM dimensional.dim_user_status
    UNION ALL SELECT created_at FROM dimensional.dim_account)
    WHERE year(moment) NOT BETWEEN 2026 AND 2030);

-- @ README-overlay.md
-- > {`fact_company_status_history.ended_date_key` is NULL on an interval still open at the extract's
--   end, like `ended_at`}.
SELECT count(*) FILTER (WHERE ended_at IS NULL) = count(DISTINCT company_id)
  AND bool_and((ended_at IS NULL) = (ended_date_key IS NULL))
FROM dimensional.fact_company_status_history;

-- More than half the companies have more seats, or fewer, than their headcount band.
-- @ README-overlay.md
-- > `dim_account.size_band` is {the customer's **headcount** band (employees), not its seat count}.
SELECT avg((coalesce(n, 0) < split_part(replace(size_band, '+', '-'), '-', 1)::INT
  OR n > try_cast(split_part(size_band, '-', 2) AS INT))::INT) > 0.5
FROM dimensional.dim_account LEFT JOIN (
  SELECT account_id, count(*) AS n FROM dimensional.dim_user GROUP BY 1
) USING (account_id);

-- Rank correlations of band and seats: over all companies, and inside each plan.
-- @ README-overlay.md
-- > {Across all companies seats do follow the band} ({} per company on average in `1-50`, {} in
--   `5000+`), {because larger customers are more often on the larger plans}; {within one plan the
--   band says next to nothing about seats}.
WITH companies AS (
  SELECT plan, size_band, coalesce(n, 0) AS seats,
    split_part(replace(size_band, '+', '-'), '-', 1)::INT AS band,
    CASE plan WHEN 'starter' THEN 1 WHEN 'professional' THEN 2 ELSE 3 END AS plan_size
  FROM dimensional.dim_account LEFT JOIN (
    SELECT account_id, count(*) AS n FROM dimensional.dim_user GROUP BY 1
  ) USING (account_id)
), ranked AS (
  SELECT *, rank() OVER (ORDER BY band) AS band_rank, rank() OVER (ORDER BY seats) AS seat_rank,
    rank() OVER (PARTITION BY plan ORDER BY band) AS band_in_plan,
    rank() OVER (PARTITION BY plan ORDER BY seats) AS seats_in_plan
  FROM companies
)
SELECT corr(band_rank, seat_rank) > 0.25,
  avg(seats) FILTER (WHERE size_band = '1-50'), avg(seats) FILTER (WHERE size_band = '5000+'),
  corr(band_rank, plan_size) > 0.5,
  (SELECT max(abs(c)) < 0.1 FROM (
    SELECT corr(band_in_plan, seats_in_plan) AS c FROM ranked GROUP BY plan))
FROM ranked;

-- Days of one company or seat on which more than one status starts.
-- @ README-overlay.md
-- > A status can change {twice in one day}: {} times for a company, {} times for a seat.
SELECT
  (SELECT count(*) > count(DISTINCT (id, valid_from::DATE)) FROM versions),
  (SELECT count(*) FROM (SELECT 1 FROM dimensional.dim_company
    GROUP BY company_id, valid_from::DATE HAVING count(*) > 1)),
  (SELECT count(*) FROM (SELECT 1 FROM dimensional.dim_user_status
    GROUP BY user_id, valid_from::DATE HAVING count(*) > 1));

-- @ README.md
-- > A status can change {twice in one day}, on `dim_company` ({} times) and on `dim_user_status`
--   ({}). {Their `valid_from` and `valid_to` are times}
SELECT
  (SELECT count(*) > count(DISTINCT (id, valid_from::DATE)) FROM versions),
  (SELECT count(*) FROM (SELECT 1 FROM dimensional.dim_company
    GROUP BY company_id, valid_from::DATE HAVING count(*) > 1)),
  (SELECT count(*) FROM (SELECT 1 FROM dimensional.dim_user_status
    GROUP BY user_id, valid_from::DATE HAVING count(*) > 1)),
  (SELECT count(*) = 4 AND bool_and(data_type = 'TIMESTAMP') FROM duckdb_columns()
    WHERE database_name = 'dimensional' AND table_name IN ('dim_company', 'dim_user_status')
      AND column_name IN ('valid_from', 'valid_to'));

-- Every such day of a seat is the one kind, every one of a company but CMP-00287's too.
-- @ README-overlay.md
-- > {A company onboards and activates, or a seat is provisioned and activated, on one day}.
WITH days AS (
  SELECT 'company' AS who, company_id AS id, list(status ORDER BY valid_from) AS statuses
  FROM dimensional.dim_company GROUP BY company_id, valid_from::DATE HAVING count(*) > 1
  UNION ALL
  SELECT 'seat', user_id, list(status ORDER BY valid_from)
  FROM dimensional.dim_user_status GROUP BY user_id, valid_from::DATE HAVING count(*) > 1
)
SELECT bool_and(statuses = CASE who WHEN 'company' THEN ['onboarding', 'active']
  ELSE ['provisioned', 'active'] END)
FROM days WHERE id <> 'CMP-00287';

-- @ README-overlay.md
-- > {`CMP-00287` onboards, activates and starts cancelling} on {}, and is cancelled on {}.
SELECT list(status ORDER BY valid_from) FILTER (WHERE valid_from::DATE = first_day)
    = ['onboarding', 'active', 'cancelling'],
  min(first_day), min(valid_from::DATE) FILTER (WHERE status = 'cancelled')
FROM (SELECT *, min(valid_from::DATE) OVER () AS first_day FROM dimensional.dim_company
  WHERE company_id = 'CMP-00287');

-- @ README-overlay.md
-- > a version's identity is {`(id, valid_from)`}. {Cut to days, they put two versions on one date;
--   `valid_from_date_key` does the same}.
SELECT (SELECT count(*) = count(DISTINCT (company_id, valid_from)) FROM dimensional.dim_company)
    AND (SELECT count(*) = count(DISTINCT (user_id, valid_from)) FROM dimensional.dim_user_status),
  (SELECT count(*) > count(DISTINCT (company_id, valid_from::DATE))
      AND count(DISTINCT (company_id, valid_from::DATE)) = count(DISTINCT (company_id, valid_from_date_key))
    FROM dimensional.dim_company)
  AND (SELECT count(*) > count(DISTINCT (user_id, valid_from::DATE))
      AND count(DISTINCT (user_id, valid_from::DATE)) = count(DISTINCT (user_id, valid_from_date_key))
    FROM dimensional.dim_user_status);

-- From its first instant on, one version of each company and seat holds.
-- @ README-overlay.md
-- > As of an instant, {a half-open `[valid_from, valid_to)` join matches exactly one row}.
SELECT bool_and(valid_to IS NOT DISTINCT FROM next_from AND (valid_to IS NULL OR valid_from < valid_to))
FROM (SELECT *, lead(valid_from) OVER (PARTITION BY id ORDER BY valid_from) AS next_from FROM versions);

-- On each day a status starts: the day comparison finds that day's last status, and one row; the
-- instant join at 00:00 finds it for no company or seat but those that change at 00:00.
-- @ README-overlay.md
-- > {A bare date in that join means its first moment, 00:00, before that day's changes}. {For the
--   status a day ends with, compare days}:
WITH days AS (
  SELECT id, valid_from::DATE AS day, arg_max(status, valid_from) AS last_status,
    min(valid_from) > valid_from::DATE AS after_midnight
  FROM versions GROUP BY id, valid_from::DATE
), found AS (
  SELECT d.id, d.day, d.last_status, d.after_midnight,
    count(*) FILTER (WHERE v.valid_from::DATE <= d.day AND (v.valid_to IS NULL OR v.valid_to::DATE > d.day)) AS rows_by_day,
    any_value(v.status) FILTER (WHERE v.valid_from::DATE <= d.day
      AND (v.valid_to IS NULL OR v.valid_to::DATE > d.day)) AS by_day,
    any_value(v.status) FILTER (WHERE v.valid_from <= d.day AND (v.valid_to IS NULL OR v.valid_to > d.day))
      AS at_midnight
  FROM days d JOIN versions v USING (id) GROUP BY ALL
)
SELECT bool_and(at_midnight IS DISTINCT FROM last_status) FILTER (WHERE after_midnight),
  bool_and(rows_by_day = 1 AND by_day = last_status)
FROM found;

-- @ README-overlay.md
-- > `engagement_score` is {a `DOUBLE`}; {expect NULL on each company's first interval, before its first
--   daily roll-up}.
SELECT any_value(typeof(engagement_score)) = 'DOUBLE',
  bool_and((engagement_score IS NULL) = (score_from = first_from))
FROM (SELECT *, min(score_from) OVER (PARTITION BY account_id) AS first_from
  FROM dimensional.fact_account_engagement);

-- ---- the published ladder and the custom one ---------------------------------

-- @ README.md
-- > {cumulative volume bands with a per-unit rate and an open-ended top band}.
SELECT count(rate) = count(*) AND bool_and((to_units IS NULL) = (ordinal = top))
FROM (SELECT *, max(ordinal) OVER (PARTITION BY sku_id) AS top FROM dimensional.dim_rate_tier);

-- @ README.md
-- > (Analytics band {} moves {from `RT-005` to `RT-010`} at {}), and {Workflow (`SKU-007`) has no
--   ladder at all}.
SELECT min(ordinal),
  count(*) = 2 AND bool_and(name = 'Analytics') AND count(DISTINCT ordinal) = 1
    AND max(effective_to) FILTER (WHERE rate_tier_id = 'RT-005')
      = max(effective_from) FILTER (WHERE rate_tier_id = 'RT-010'),
  max(effective_from)::DATE,
  (SELECT count(*) = 0 FROM dimensional.dim_rate_tier WHERE sku_id = 'SKU-007')
FROM dimensional.dim_rate_tier JOIN dimensional.dim_sku USING (sku_id)
WHERE rate_tier_id IN ('RT-005', 'RT-010');

-- @ README.md
-- > Its {} companies are {the enterprise companies with the largest summed usage volume
--   (`CMP-00311`, `CMP-00079`, `CMP-00016`, `CMP-00077`)}, and {each ladder opens on one of that
--   company's renewal-review dates}.
SELECT
  (SELECT count(DISTINCT account_id) FROM dimensional.custom_tier),
  (SELECT list(account_id ORDER BY volume DESC) FROM (
    SELECT account_id, sum(volume) AS volume FROM sessions JOIN dimensional.dim_account USING (account_id)
    WHERE plan = 'enterprise' GROUP BY 1 ORDER BY 2 DESC LIMIT 4))
    = ['CMP-00311', 'CMP-00079', 'CMP-00016', 'CMP-00077'],
  (SELECT count(*) = 0 FROM dimensional.custom_tier t WHERE NOT EXISTS (
    FROM reviews r WHERE r.company_id = t.account_id AND r.started_at::DATE = t.effective_from));

-- @ README.md
-- > {A row carries either a per-unit `rate` or a `pct_of_list`}
SELECT bool_and((rate IS NULL) <> (pct_of_list IS NULL)) AND count(rate) > 0 AND count(pct_of_list) > 0
FROM dimensional.custom_tier;

-- @ README-overlay.md
-- > **{} pricing forms.** {A row carries exactly one of `rate`} (a per-unit price, replaces the band's
--   `dim_rate_tier.rate`) or `pct_of_list`
SELECT count(DISTINCT rate IS NULL), bool_and((rate IS NULL) <> (pct_of_list IS NULL))
FROM dimensional.custom_tier;

-- @ README-overlay.md
-- > The {} companies are {the enterprise companies with the largest total usage volume over the run}
--   (the summed `volume` of their seats' sessions): `CMP-00311` ({}M units), `CMP-00079` ({}M),
--   `CMP-00016` ({}M), `CMP-00077` ({}M).
WITH volumes AS (
  SELECT account_id, sum(volume) / 1e6 AS millions,
    row_number() OVER (ORDER BY sum(volume) DESC) AS place
  FROM sessions JOIN dimensional.dim_account USING (account_id) WHERE plan = 'enterprise' GROUP BY 1
)
SELECT (SELECT count(DISTINCT account_id) FROM dimensional.custom_tier),
  bool_and((place <= 4) = (account_id IN (SELECT account_id FROM dimensional.custom_tier))),
  max(millions) FILTER (WHERE account_id = 'CMP-00311'),
  max(millions) FILTER (WHERE account_id = 'CMP-00079'),
  max(millions) FILTER (WHERE account_id = 'CMP-00016'),
  max(millions) FILTER (WHERE account_id = 'CMP-00077')
FROM volumes;

-- @ README-overlay.md
-- > {each `effective_from` on one of that company's real renewal-review dates}.
SELECT count(*) = 0 FROM dimensional.custom_tier t WHERE NOT EXISTS (
  FROM reviews r WHERE r.company_id = t.account_id AND r.started_at::DATE = t.effective_from);

-- @ README-overlay.md
-- > `CMP-00079` has {} Core ladders in sequence — {} bands until {}, {} bands from {} — with `ordinal`
--   restarting at {} in the second window. {Its Analytics and API ladders have a single open window};
--   {Storage and Workflow have no custom rows}.
WITH ladders AS (
  SELECT name, effective_from, effective_to, count(*) AS bands, min(ordinal) AS first_ordinal,
    row_number() OVER (PARTITION BY name ORDER BY effective_from) AS place
  FROM dimensional.custom_tier JOIN dimensional.dim_sku USING (sku_id)
  WHERE account_id = 'CMP-00079' GROUP BY name, effective_from, effective_to
)
SELECT count(*) FILTER (WHERE name = 'Core'),
  max(bands) FILTER (WHERE name = 'Core' AND place = 1),
  max(effective_to) FILTER (WHERE name = 'Core' AND place = 1),
  max(bands) FILTER (WHERE name = 'Core' AND place = 2),
  max(effective_from) FILTER (WHERE name = 'Core' AND place = 2),
  max(first_ordinal) FILTER (WHERE name = 'Core' AND place = 2),
  count(*) FILTER (WHERE name IN ('Analytics', 'API')) = 2
    AND bool_and(effective_to IS NULL) FILTER (WHERE name IN ('Analytics', 'API')),
  bool_and(name NOT IN ('Storage', 'Workflow'))
FROM ladders;

-- @ README-overlay.md
-- > {`CMP-00016`'s ladder starts mid-life} ({}; the company signed up {}); {earlier months rate on
--   `dim_rate_tier`}.
SELECT min(effective_from) > a.created_at + INTERVAL 1 YEAR, min(effective_from), a.created_at::DATE,
  (SELECT count(*) > 0 FROM sessions WHERE account_id = 'CMP-00016' AND sku_id = min(t.sku_id)
    AND occurred_at < min(t.effective_from))
FROM dimensional.custom_tier t JOIN dimensional.dim_account a USING (account_id)
WHERE account_id = 'CMP-00016' GROUP BY a.created_at;

-- The ladder's company uses enough Analytics in a month to reach past the gap.
-- @ README-overlay.md
-- > {`CMP-00311`'s Analytics ladder has a **coverage gap**: no band covers} {}–{} units.
WITH bands AS (
  SELECT lag(to_units) OVER (ORDER BY ordinal) + 1 AS gap_from, from_units - 1 AS gap_to
  FROM dimensional.custom_tier JOIN dimensional.dim_sku USING (sku_id)
  WHERE account_id = 'CMP-00311' AND name = 'Analytics'
)
SELECT count(*) = 1 AND (SELECT max(v) FROM (SELECT sum(volume) AS v FROM sessions
    JOIN dimensional.dim_sku USING (sku_id)
    WHERE account_id = 'CMP-00311' AND name = 'Analytics' AND occurred_at >= DATE '2029-03-05'
    GROUP BY date_trunc('month', occurred_at))) > max(gap_to),
  max(gap_from), max(gap_to)
FROM bands WHERE gap_from <= gap_to;

-- @ README-overlay.md
-- > {`CMP-00077`'s Core ladder is in `pct_of_list` form}, and {the company also carries its own
--   negotiated `pct_of_list_rate`} on `dim_account_terms`.
SELECT count(*) > 0 AND count(pct_of_list) = count(*) AND bool_and(sku_id = 'SKU-001'),
  (SELECT bool_or(pct_of_list_rate < 100) FROM dimensional.dim_account_terms
    WHERE account_id = 'CMP-00077' AND valid_from < DATE '2030-05-01'
      AND (valid_to IS NULL OR valid_to > DATE '2026-11-01'))
FROM dimensional.custom_tier WHERE account_id = 'CMP-00077';

-- @ README-overlay.md
-- > `CMP-00077` cancels on {} and is `cancelling` until it is cancelled on {}: {its April seats and
--   usage are still billed}, and its window runs to {}, so they rate on its own ladder.
SELECT cancelling_at::DATE, cancelled_at::DATE,
  (SELECT count(*) > 0 FROM sessions WHERE account_id = 'CMP-00077'
    AND occurred_at >= DATE '2030-04-05' AND occurred_at < DATE '2030-05-01')
  AND (SELECT count(*) > 0 FROM seats WHERE account_id = 'CMP-00077' AND status = 'active'
    AND valid_from <= DATE '2030-04-05' AND valid_to = DATE '2030-05-01'),
  (SELECT max(effective_to) FROM dimensional.custom_tier WHERE account_id = 'CMP-00077')
FROM cancellations WHERE company_id = 'CMP-00077';

-- @ README-overlay.md
-- > {`CMP-00311`, `CMP-00079` and `CMP-00016` are open at the end of the extract}.
SELECT count(*) = 0
  AND (SELECT count(DISTINCT account_id) = 3 AND bool_and(effective_to IS NULL OR account_id = 'CMP-00079')
    FROM dimensional.custom_tier WHERE account_id <> 'CMP-00077')
FROM cancellations WHERE company_id IN ('CMP-00311', 'CMP-00079', 'CMP-00016');

-- ---- what the config says of tables and columns -----------------------------

-- @ dimensional.yaml
-- > ({onboarding, active, cancelling, cancelled}). {A company that cancels is cancelling until the end
--   of that month, its seats still billed, and cancelled from 00:00 on the 1st}. {Renewal reviews
--   never change it}.
SELECT
  (SELECT list(DISTINCT status ORDER BY status) = ['active', 'cancelled', 'cancelling', 'onboarding']
    FROM dimensional.dim_company),
  (SELECT bool_and(cancelled_at = date_trunc('month', cancelling_at) + INTERVAL 1 MONTH) FROM cancellations)
    AND (SELECT bool_and(valid_to IS NOT DISTINCT FROM cancelled_at) FROM seats
      JOIN cancellations ON company_id = account_id WHERE status = 'active'),
  (SELECT count(*) = count(DISTINCT (company_id, status)) FROM dimensional.dim_company);

-- @ dimensional.yaml
-- > {A company can change status twice in one day}.
SELECT count(*) > count(DISTINCT (company_id, valid_from::DATE)) FROM dimensional.dim_company;

-- @ dimensional.yaml
-- > {A seat can change status twice in one day}.
SELECT count(*) > count(DISTINCT (user_id, valid_from::DATE)) FROM dimensional.dim_user_status;

-- @ dimensional.yaml
-- > {The company itself: the same CMP-##### id as account_id};
SELECT bool_and(company_id = account_id) FROM dimensional.dim_account;

-- @ dimensional.yaml
-- > Plan tier ({starter, professional, enterprise}); joins dim_plan_terms.plan.
SELECT list(DISTINCT plan ORDER BY plan) = ['enterprise', 'professional', 'starter']
FROM dimensional.dim_account;

-- @ dimensional.yaml
-- > Whether the company subscribes to the SSO add-on ({SKU-005}), {yes or no}.
SELECT (SELECT name = 'SSO' FROM dimensional.dim_sku WHERE sku_id = 'SKU-005'),
  bool_and(has_sso_addon IN ('yes', 'no'))
FROM dimensional.dim_account;

-- @ dimensional.yaml
-- > Whether the company subscribes to the Premium Support add-on ({SKU-006}), {yes or no}.
SELECT (SELECT name = 'Premium Support' FROM dimensional.dim_sku WHERE sku_id = 'SKU-006'),
  bool_and(has_premium_support_addon IN ('yes', 'no'))
FROM dimensional.dim_account;

-- @ dimensional.yaml
-- > {seat price, usage discount, committed spend and allowance. A version starts where any of the four
--   changes}.
SELECT bool_and(seat_price <> seat_price_before OR pct_of_list_rate <> pct_before
  OR committed_spend_usd <> commit_before
  OR included_units_per_seat_override IS DISTINCT FROM override_before)
FROM terms WHERE version > 1;

-- @ dimensional.yaml
-- > {} until an {enterprise renewal negotiates a discount}.
SELECT max(pct_of_list_rate) FILTER (WHERE version = 1),
  bool_and(pct_of_list_rate = 100 OR (plan = 'enterprise' AND version > 1))
    AND bool_or(pct_of_list_rate < 100)
FROM terms HAVING min(pct_of_list_rate) FILTER (WHERE version = 1) = 100;

-- @ dimensional.yaml
-- > (USD); {0 means no commitment}. A term starts where this value changes.
SELECT bool_and((committed_spend_usd > 0) = (plan = 'enterprise')) FROM terms;

-- @ dimensional.yaml
-- > {NULL until an enterprise review sets it}
SELECT bool_and((t.included_units_per_seat_override IS NOT NULL) = (plan = 'enterprise' AND version > 1))
  AND bool_and(EXISTS (FROM reviews r WHERE r.company_id = t.account_id AND r.started_at = t.valid_from))
    FILTER (WHERE t.included_units_per_seat_override IS NOT NULL)
FROM terms t;

-- @ dimensional.yaml
-- > how it is billed ({metered or flat}), its list rate per unit of usage and, {when flat, its monthly
--   fee}.
SELECT bool_and(billing_model IN ('metered', 'flat')),
  bool_and((flat_fee IS NOT NULL) = (billing_model = 'flat'))
FROM dimensional.dim_sku;

-- @ dimensional.yaml
-- > {A repriced band is a new row with its own effective window, never an edit of the old one}.
SELECT count(*) FILTER (WHERE n > 1) = 1
  AND bool_and(starts = n AND closed = n - 1)
FROM (
  SELECT count(*) AS n, count(DISTINCT effective_from) AS starts, count(effective_to) AS closed
  FROM dimensional.dim_rate_tier GROUP BY sku_id, ordinal
);

-- @ dimensional.yaml
-- > ({provisioned, active, offboarded}); {a seat in a usage session stays active}, and {so does every
--   active seat of a cancelling company until the instant the company is cancelled, when it is
--   offboarded}.
SELECT
  (SELECT list(DISTINCT status ORDER BY status) = ['active', 'offboarded', 'provisioned'] FROM seats),
  (SELECT count(*) = count(s.user_id) FROM dimensional.fact_user_status_history h LEFT JOIN seats s
      ON s.user_id = h.user_id AND s.status = 'active' AND h.started_at >= s.valid_from
      AND (s.valid_to IS NULL OR h.started_at < s.valid_to)
    WHERE h.state = 'using'),
  (SELECT bool_and(valid_to IS NOT DISTINCT FROM cancelled_at) FROM seats
    JOIN cancellations ON company_id = account_id WHERE status = 'active')
  AND (SELECT bool_and(h.started_at = c.cancelled_at)
    FROM dimensional.fact_user_status_history h JOIN dimensional.dim_user USING (user_id)
    LEFT JOIN cancellations c ON c.company_id = account_id WHERE h.state = 'offboarded');

-- @ dimensional.yaml
-- > The session's id ({dense, in creation order}).
SELECT max(usage_event_id) - min(usage_event_id) + 1 = count(*) AND bool_and(occurred_at >= before)
FROM (SELECT usage_event_id, occurred_at,
  lag(occurred_at, 1, occurred_at) OVER (ORDER BY usage_event_id) AS before
  FROM dimensional.fact_usage_event);

-- @ dimensional.yaml
-- > One credit issued to a company {after a renewal review}: its face value and reason.
SELECT count(*) = count(h.company_id) AND bool_and(h.before = 'reviewed')
FROM dimensional.fact_credit c LEFT JOIN (
  SELECT *, lag(state) OVER (PARTITION BY company_id ORDER BY started_at) AS before
  FROM dimensional.fact_company_status_history
) h ON h.company_id = c.company_id AND h.started_at = c.issued_at AND h.state = 'credit_issued';

-- @ dimensional.yaml
-- > {onboarding, active, reviewed (a renewal review), credit_issued, cancelling (to the end of the
--   month it cancels in), cancelled}.
SELECT list(DISTINCT state ORDER BY state) = ['active', 'cancelled', 'cancelling', 'credit_issued',
    'onboarding', 'reviewed']
  AND bool_and(ended_at IS NULL OR ended_at = date_trunc('month', started_at) + INTERVAL 1 MONTH)
    FILTER (WHERE state = 'cancelling')
FROM dimensional.fact_company_status_history;

-- @ dimensional.yaml
-- > {provisioned, active (idle between sessions), using (inside a session), offboarded (from the
--   instant its company is cancelled)}.
SELECT list(DISTINCT state ORDER BY state) = ['active', 'offboarded', 'provisioned', 'using']
  AND count(*) FILTER (WHERE state = 'using') = (SELECT count(*) FROM dimensional.fact_usage_event)
  AND bool_and(started_at = cancelled_at) FILTER (WHERE state = 'offboarded')
FROM dimensional.fact_user_status_history JOIN dimensional.dim_user USING (user_id)
LEFT JOIN cancellations ON company_id = account_id;

-- The score follows the seats active before the roll-up.
-- @ dimensional.yaml
-- > daily engagement score ({}-{}, {from its count of actively seated users}) held one value.
WITH scored AS (
  SELECT e.engagement_score AS score, count(s.user_id) AS active_seats
  FROM dimensional.fact_account_engagement e LEFT JOIN seats s
    ON s.account_id = e.account_id AND s.status = 'active' AND s.valid_from < e.score_from
    AND (s.valid_to IS NULL OR s.valid_to >= e.score_from)
  WHERE e.engagement_score IS NOT NULL GROUP BY e.account_id, e.score_from, e.engagement_score
)
SELECT min(score), max(score), corr(score, active_seats) > 0.8 FROM scored;

-- @ dimensional.yaml
-- > The published score, {a DOUBLE} (the property's declared type); {NULL on the company's first
--   interval, before the first daily roll-up}.
SELECT any_value(typeof(engagement_score)) = 'DOUBLE',
  bool_and((engagement_score IS NULL) = (score_from = first_from))
FROM (SELECT *, min(score_from) OVER (PARTITION BY account_id) AS first_from
  FROM dimensional.fact_account_engagement);

-- @ dimensional.yaml
-- > {Time a different score replaced it; NULL on the company's last score}.
SELECT bool_and(engagement_score IS DISTINCT FROM next_score OR score_to IS NULL)
  AND bool_and((score_to IS NULL) = (next_from IS NULL))
FROM (SELECT *, lead(engagement_score) OVER w AS next_score, lead(score_from) OVER w AS next_from
  FROM dimensional.fact_account_engagement WINDOW w AS (PARTITION BY account_id ORDER BY score_from));

-- @ dimensional.yaml
-- > for the {} {largest enterprise companies by total usage volume}
SELECT count(*) FILTER (WHERE custom), bool_and(custom = (place <= 4))
FROM (
  SELECT account_id, row_number() OVER (ORDER BY sum(volume) DESC) AS place,
    account_id IN (SELECT account_id FROM dimensional.custom_tier) AS custom
  FROM sessions JOIN dimensional.dim_account USING (account_id) WHERE plan = 'enterprise' GROUP BY 1
);

-- @ dimensional.yaml
-- > restarting at {} in {each window}.
SELECT max(low), bool_and(high - low + 1 = n)
FROM (SELECT min(ordinal) AS low, max(ordinal) AS high, count(*) AS n
  FROM dimensional.custom_tier GROUP BY account_id, sku_id, effective_from);

-- All but the band above CMP-00311's gap.
-- @ dimensional.yaml
-- > Inclusive lower bound of cumulative monthly volume, {one more than the band below's to_units}.
--   {Unlike dim_rate_tier.from_units, which the band starts above}.
SELECT count(*) FILTER (WHERE from_units <> below + 1) = 1 AND count(below) > 10,
  (SELECT count(*) > 0 AND count(b.rate_tier_id) = count(*) FROM dimensional.dim_rate_tier t
    LEFT JOIN dimensional.dim_rate_tier b ON b.sku_id = t.sku_id AND b.ordinal = t.ordinal - 1
      AND b.to_units = t.from_units WHERE t.ordinal > 1)
FROM (SELECT *, lag(to_units) OVER (PARTITION BY account_id, sku_id, effective_from ORDER BY ordinal)
  AS below FROM dimensional.custom_tier);

-- @ dimensional.yaml
-- > Inclusive upper bound; {empty on the open-ended top band}.
SELECT bool_and((to_units IS NULL) = (ordinal = top))
FROM (SELECT *, max(ordinal) OVER (PARTITION BY account_id, sku_id, effective_from) AS top
  FROM dimensional.custom_tier);

-- @ dimensional.yaml
-- > Per-unit price for the band; {empty when the row carries pct_of_list instead}.
SELECT bool_and((rate IS NULL) = (pct_of_list IS NOT NULL)) FROM dimensional.custom_tier;

-- @ dimensional.yaml
-- > First day the row is in force ({one of the company's renewal-review dates}).
SELECT count(*) = 0 FROM dimensional.custom_tier t WHERE NOT EXISTS (
  FROM reviews r WHERE r.company_id = t.account_id AND r.started_at::DATE = t.effective_from);

-- ---- no claim about the data ------------------------------------------------

-- @ README-overlay.md
-- no query: the exercise's own rules, and numbers of its stages
-- > Stages run in this order; each consumes the previous stage's output.
-- > for an enterprise account with `committed_spend_usd` > 0, usage charges draw the commit down
-- > Credits reduce the invoice, never below zero.
-- > Month-end attribute values (stage 2, 5, 7) are
-- > for whole-number volumes the two say the same thing, but a `BETWEEN
-- > not a billing input: no stage reads it.
-- > SKUs the company has no custom rows for fall back to `dim_rate_tier` as normal.

-- @ README-overlay.md
-- no query: what the repositories hold, what a check does, or what to do
-- > a total could fall between two `custom_tier` bands
-- > a grader that needs only the DuckDB CLI
-- > The warehouse carries every billing **input** this data holds
-- > Join an account to its status or terms as of a date, never on the id alone, or every version fans
--   out.
-- > `custom_tier.account_id` is written in the same identity surface
-- > Nothing checks this: a ladder row for an id that does not exist joins to zero rows and is never
--   reported.
-- > A computed date outside that range has no `date_key`
-- > A list of months grouped over all of `dim_date`
-- > carrying no foreign-key guarantee

-- @ README.md
-- no query: what the repository holds, how to run it, or what to do
-- > (the two lifecycles)
-- > one record read three ways
-- > No source, base, stream, mixer or corrupt config is committed for it.
-- > An author-supplied side table that nothing checks
-- > the world declares no match
-- > maps the twelve table names of an earlier billing warehouse
-- > an export never writes over an earlier one
-- > no `rebase:` is needed.
-- > in ten ordered stages from billable seats to credits
-- > claims no reference for them
-- > never on the id alone.
-- > starting again for each company, and the first seat of every company is number 1.
-- > and the next run says it is drained.
-- > a plain subtraction counts hours.
-- > joins to zero rows, and nothing reports it.

-- @ dimensional.yaml
-- no query: which columns join, or what no export checks
-- > join target of every sku_id column
-- > the rate a metered SKU with no dim_rate_tier rows is billed at
-- > How much each invoice consumes
-- > with no reference enforced
-- > nothing checks it exists.
